"""Extracting one paper, shared by tests and launches: the model call with the run's retries, the cost added to the
key's spending, and the answer mapped to a result (BR-X04, BR-X10). Nothing here writes a result file."""
import hashlib
import time
from pathlib import Path

from ...storage import StorageError
from ...storage.prompts import PromptStore
from .. import parsing
from ..errors import ApiError
from ..workspace import PAPERS
from . import models, results

PAPER_FILE = '{paper}.pdf'
PDF = 'pdf'   # the input of a run that reads the whole PDF; otherwise "parsed/<parsing run>" (BR-W11)

# What goes with the saved prompt when the model reads parsed text (BR-X14). The prompt may have been written for the PDF.
TEXT_RULES = '''

# How this paper is given

The paper is the text above, between `<paper>` and `</paper>`, parsed from its PDF into Markdown. Read it wherever this \
prompt says "PDF" or "attached paper".

- Tables are HTML. Copy values and quotes as a reader sees them, without HTML tags or Markdown signs.
- Figures are not included: do not give values that can only be read from a figure.
- {pages}
'''
WITH_MARKS = ('`<!-- page N -->` marks where page N of the PDF begins. In `page` give the N of the last mark before the '
              'quote, and never copy a mark into a quote.')
NO_MARKS = 'The text does not say where pages begin: give 0 in `page`.'


def pdf_path(ctx, run, paper):
    return Path(ctx.config.workspace) / PAPERS / run['set'] / PAPER_FILE.format(paper=paper)


def parsed_run(run):
    """The name of the parsing run this extraction reads, or None when it reads the PDFs."""
    value = run.get('input') or PDF
    return None if value == PDF else value.removeprefix(f'{parsing.PARSED}/')


def parsed_folder(ctx, run):
    name = parsed_run(run)
    return parsing.find_run(ctx.config.workspace, run['set'], name) if name and ctx.config.workspace else None


def not_ready(ctx, run):
    """``{paper: reason}`` of the papers this run cannot read: none when it reads the PDFs (BR-X14)."""
    if not parsed_run(run):
        return {}
    folder = parsed_folder(ctx, run)
    states = parsing.paper_states(ctx.config.workspace, run['set'], folder) if folder else {}
    return {p: parsing.NOT_READY[states.get(p, 'missing')] for p in set_papers(ctx, run) if states.get(p) != 'ok'}


def parsed_text(ctx, run, paper):
    """``(text, pages marked)`` of one paper of the run's parsing run. Raises ModelError when it cannot be used."""
    folder = parsed_folder(ctx, run)
    if folder is None:
        raise models.ModelError('parsing_not_found', 'The parsing run is not in the workspace.', False)
    try:
        text, marked, state = parsing.paper_text(ctx.config.workspace, run['set'], folder, paper)
    except OSError:
        raise models.ModelError('not_parsed', 'The parsed text of this paper could not be read.', False) from None
    if text is None:
        raise models.ModelError('not_parsed', parsing.NOT_READY[state], False)
    if not text.strip():
        raise models.ModelError('not_parsed', 'The parsed text of this paper is empty.', False)
    return text, marked


def set_papers(ctx, run):
    """Paper ids of the run's set (PDF stems), in numeric order."""
    folder = Path(ctx.config.workspace) / PAPERS / run['set'] if ctx.config.workspace else None
    try:
        stems = [p.stem for p in folder.glob('*.pdf')] if folder else []
    except OSError:
        stems = []
    return sorted(stems, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else 0, s))


def current_prompt(ctx, run):
    """(number, text) of the prompt the run would use now: the launched version for a launched run."""
    store = PromptStore(ctx.runs.run_dir(run['id']))
    if run['prompt_version']:
        data, _problem = store.read_version(run['prompt_version'])
        return (run['prompt_version'], data['text']) if data else (0, '')
    k, latest, _n, _problems = store.current()
    return (k, latest['text']) if latest else (0, '')


def require_ready(ctx, run):
    """409 with the first reason the run cannot be tested or launched (BR-X07), or no saved prompt."""
    blocked = ctx.blocked(run)
    if blocked:
        raise ApiError(409, blocked[0]['code'], blocked[0]['message'], {'blocked': blocked})
    if not current_prompt(ctx, run)[0]:
        raise ApiError(409, 'no_prompt', 'Save the prompt first.')


def key_text(ctx, key_id):
    try:
        entry = next((k for k in ctx.secrets.read()['keys'] if k['id'] == key_id), None)
    except StorageError:
        entry = None
    if entry is None:
        raise models.ModelError('key_not_found', 'This API key was removed.', False)
    return entry['key']


def attempt(ctx, run, call, should_stop=lambda: False):
    """(answer, attempts) of ``call(provider, model, key, timeout)`` with the run's model and key, trying again on
    failures that may pass (Settings: retries, time limit per paper). Each attempt that the provider billed adds to the
    key's spending. Raises ModelError after the last."""
    everything = ctx.settings_now()
    settings = everything['extraction']
    provider, model = run['model'].split(':', 1)
    attempts, last = 0, None
    for turn in range(1 + settings['retries']):
        if should_stop() and turn:
            break
        attempts += 1
        try:
            answer = call(provider, model, key_text(ctx, run['key_id']), settings['minutes'] * 60)
        except models.ModelError as error:
            last = error
            if not error.retry:
                break
            time.sleep(min(2 ** turn, 30) * ctx.backoff)
            continue
        answer.usd = models.cost(provider, model, answer, everything['model_prices'])
        if answer.usd:
            ctx.spending.add(run['key_id'], ctx.month(), answer.usd)
        return answer, attempts
    raise last or models.ModelError('stopped', 'Stopped before the paper was extracted.', False)


def extract_one(ctx, run, prompt, paper, should_stop=lambda: False):
    """(answer, result, attempts) for one paper, with the retries and spending of ``attempt``."""
    if parsed_run(run):
        text, marked = parsed_text(ctx, run, paper)
        places = parsing.paper_places(ctx.config.workspace, run['set'], parsed_folder(ctx, run), paper)
        full = prompt + TEXT_RULES.format(pages=WITH_MARKS if marked else NO_MARKS)

        def call(provider, model, key, timeout):
            return models.extract_text(provider, model, key, full, f'<paper>\n{text}\n</paper>', timeout)
    else:
        text, places = None, None

        def call(provider, model, key, timeout):
            return models.extract(provider, model, key, prompt, pdf_path(ctx, run, paper), timeout)
    answer, attempts = attempt(ctx, run, call, should_stop)
    if text is not None:
        answer.text_sha256 = hashlib.sha256(text.encode('utf-8')).hexdigest()
    result = results.to_result(answer.data, run, paper, pdf_path(ctx, run, paper), run['set'], places)
    return answer, result, attempts
