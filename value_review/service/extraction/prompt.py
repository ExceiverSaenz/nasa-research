"""A run's prompt: writing it and its saved versions, OP-X03 (72-extraction-interface-contract.md; BR-X02, ADR-037).

"Write the prompt" makes one call to the run's model: it receives the extraction System prompt, which tells it how to
write extraction prompts, and the run's schema version. The text it returns, followed by the list of field ids, is what
the extraction model later receives with each PDF; the System prompt itself is never sent to the extraction model. The
expert edits the text and saves versions; a run keeps the version it was launched with. A saved prompt written for
another schema version is flagged (``stale_schema``) and nothing is rewritten by itself. The assistant (OP-X08, ADR-045) proposes
changes to the text; the expert applies them.
"""
from fastapi import Request, Response
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel, ConfigDict, Field

from ...storage import StorageError
from ...storage.prompts import KEEP, PromptStore
from .. import assistant
from ..errors import ApiError
from . import models, work

# What the writer must know about the model that will read its prompt (schemas/extraction-answer.schema.json).
ANSWER_SHAPE = ('records (`record_id`, `label`, `condition`), one per specimen or test condition; values (`field_id`, '
                '`record_ids`, `value`, `unit`, `page`, `quote`, `flags`, `notes`), where page 1 is the first page of '
                'the PDF and the quote is copied exactly from that page; and `completion` (`status` complete or partial, '
                '`notes`).')

TYPE_TEXT = {'number': 'number', 'category': 'category', 'text': 'text', 'calculated': 'calculated'}


class PromptIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=200000)
    note: str = Field(default='', max_length=200)
    system_prompt_version: int | None = Field(default=None, ge=1)


class ChatIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=200000)   # the prompt as the expert has it now, saved or not
    messages: list[assistant.Message] = Field(min_length=1, max_length=assistant.MAX_MESSAGES)


def field_line(f):
    """One field as the model reads it: name, id, type details and description."""
    bits = [TYPE_TEXT.get(f['type'], f['type'])]
    if f.get('unit'):
        bits.append(f'unit {f["unit"]}')
    if f.get('allowed'):
        bits.append(('one or more of: ' if f.get('multiple') else 'one of: ') + ', '.join(f['allowed']))
        bits.append('if none fits, give the paper’s own word as a new value' if f.get('allow_new', True) else
                    'only these values, written exactly so; if none fits, leave the field out and say it in `completion.notes`')
    line = f'- **{f["name"]}** (`{f["field_id"]}`) · {"; ".join(bits)}'
    return line + (f'. {f["description"].strip()}' if f.get('description', '').strip() else '')


# How the paper reaches the model that will read the prompt (BR-X14).
AS_PDF = 'the PDF of one paper'
AS_TEXT = ('the text of one paper, parsed from its PDF into Markdown (tables as HTML, figures left out, and a mark where each '
           'PDF page begins)')


def writer_request(system_text, schema_name, version, content, paper=AS_PDF):
    """What the run's model receives to write the prompt (AC-X03): the extraction System prompt, every field of the
    schema version in schema order, and what the prompt it writes must fit."""
    out = [system_text.strip(), '', *schema_lines(schema_name, version, content)]
    out += ['', '## What the prompt you write is used for', '', *used_for(paper),
            '- Put the finished prompt, in Markdown, in `prompt`. Do not extract anything yourself.']
    return '\n'.join(out) + '\n'


def schema_lines(schema_name, version, content):
    """The schema version as the model reads it, every field in schema order."""
    out = ['# Schema', '', f'"{schema_name}" (version {version})']
    if content.get('description', '').strip():
        out += ['', content['description'].strip()]
    out += ['', '## Fields']
    skipped = []
    for g in content['groups']:
        fields = [f for f in g['fields'] if f['type'] != 'calculated']
        skipped += [f['name'] for f in g['fields'] if f['type'] == 'calculated']
        if fields:
            out += ['', f'### {g["name"]}', ''] + [field_line(f) for f in fields]
    if skipped:
        out += ['', f'The prompt must not ask for these calculated fields; they are computed later: {", ".join(skipped)}.']
    return out


def used_for(paper):
    """What the prompt must fit: the model that reads it, and the structure of that model's answer."""
    return [f'- It is sent to the other model with {paper}. That model sees nothing else of this message, so '
            'the prompt must be complete on its own.',
            '- Name every field with its id, exactly as written above, and keep what to do when no allowed value fits.',
            f'- The other model answers in a fixed structure: {ANSWER_SHAPE}']


def assistant_request(system_text, schema_name, version, content, paper, text, messages):
    """What the run's model receives when the expert writes to the assistant (OP-X08)."""
    out = ['You help an expert improve a prompt. Another model will read that prompt with a scientific paper and extract values '
           'from it. You only propose changes; the expert decides. You have not seen the papers: do not invent what they say.',
           '', '# The rules every extraction prompt follows', '', system_text.strip(), '', *schema_lines(schema_name, version, content),
           '', '## What the prompt is used for', '', *used_for(paper),
           f'- Its last part, "{assistant.IDS_HEADING}", is written by the tool. Do not change it.', '']
    return '\n'.join(out) + '\n' + assistant.conversation(text, messages)


def with_field_ids(text, content):
    """The written prompt followed by the schema's field ids, so every value comes back under an id the tool knows,
    whatever the writer left out."""
    ids = [f'`{f["field_id"]}` {f["name"]}' for g in content['groups'] for f in g['fields'] if f['type'] != 'calculated']
    if not ids:
        return text.strip() + '\n'
    return f'{text.strip()}\n\n## Field ids\n\nIn `field_id` use exactly one of these ids: {"; ".join(ids)}.\n'


def if_match(request):
    raw = request.headers.get('if-match')
    if raw is None:
        raise ApiError(428, 'precondition_required', 'If-Match with the current version is required')
    text = raw.strip()
    text = text[2:] if text.startswith('W/') else text
    try:
        return int(text.strip('"'))
    except ValueError:
        raise ApiError(400, 'invalid_request', 'If-Match must be a version number') from None


def install_prompt(app, ctx, api, read_run, schema_version):
    def store(rid):
        return PromptStore(ctx.runs.run_dir(rid))

    def system_prompt():
        if not ctx.system_prompts.exists('extraction'):
            ctx.system_prompts.seed('extraction', ctx.clock())
        k, latest, _n, _problems = ctx.system_prompts.current('extraction')
        return (k, latest['text']) if latest else (None, '')

    def unlocked(run):
        if run['status'] != 'draft':
            raise ApiError(409, 'run_locked', 'This run has results, so its prompt is read only. Make a copy to change it.')

    def current_view(run, response=None):
        k, latest, _n, problems = store(run['id']).current()
        if response is not None:
            response.headers['ETag'] = f'"{k}"'
        out = {'n': k, 'problems': problems, 'keep': KEEP, 'stale_schema': False}
        if latest:
            out.update({key: latest[key] for key in ('text', 'saved_at', 'saved_by', 'note', 'system_prompt_version', 'schema_ref')})
            out['stale_schema'] = latest['schema_ref'] != run['schema_ref']
        return out

    def ready_to_write(rid):
        """(run, schema content, schema name, System prompt version, its text, how papers are given) for a call to the
        run's model about its prompt, or the reason it cannot be made."""
        run = read_run(rid)
        unlocked(run)
        ref = run['schema_ref']
        content, meta = schema_version(ref['id'], ref['version'])
        if content is None:
            raise ApiError(422, 'schema_not_found', 'This schema version cannot be read. Choose another saved version.')
        blocked = ctx.model_blocked(run['model'], run['key_id'])
        if blocked:
            raise ApiError(409, blocked[0]['code'], blocked[0]['message'], {'blocked': blocked})
        n, system_text = system_prompt()
        if not system_text:
            raise ApiError(500, 'storage_error', 'The extraction System prompt cannot be read. See Settings.')
        return run, content['content'], meta['name'], n, system_text, AS_TEXT if work.parsed_run(run) else AS_PDF

    @app.post(f'{api}/runs/{{rid}}/prompt/write')
    def write_prompt(rid: str):
        """One call to the run's model (BR-X02). Nothing is saved; the cost counts for the key (BR-X10)."""
        run, content, name, n, system_text, paper = ready_to_write(rid)
        ref = run['schema_ref']
        request = writer_request(system_text, name, ref['version'], content, paper)

        def call(provider, model, key, timeout):
            return models.complete(provider, model, key, request, 'prompt-answer', timeout, 'prompt')
        try:
            answer, _attempts = work.attempt(ctx, run, call)
        except models.ModelError as error:
            raise ApiError(502, error.code, error.message) from None
        if not answer.data['prompt'].strip():
            raise ApiError(502, 'bad_answer', 'The model returned an empty prompt. Write it again.')
        return {'text': with_field_ids(answer.data['prompt'], content), 'system_prompt_version': n,
                'schema_ref': ref, 'usd': answer.usd, 'seconds': answer.seconds}

    @app.post(f'{api}/runs/{{rid}}/prompt/assistant')
    def ask_assistant(rid: str, payload: ChatIn):
        """One message to the assistant (OP-X08). Nothing is saved or applied; the cost counts for the key."""
        assistant.check_messages(payload.messages)
        run, content, name, _n, system_text, paper = ready_to_write(rid)
        request = assistant_request(system_text, name, run['schema_ref']['version'], content, paper, payload.text, payload.messages)
        out = assistant.ask(ctx, run['model'], run['key_id'], request, payload.text)
        for c in out['changes']:
            if c['kind'] == 'rewrite':
                c['to'] = with_field_ids(c['to'], content)
        return out

    @app.get(f'{api}/runs/{{rid}}/prompt')
    def get_prompt(rid: str, response: Response):
        return current_view(read_run(rid), response)

    @app.get(f'{api}/runs/{{rid}}/prompt/versions')
    def list_versions(rid: str):
        read_run(rid)
        s, out, problems = store(rid), [], []
        for n in s.version_numbers():
            data, problem = s.read_version(n)
            if data is None:
                problems.append(problem)
                continue
            out.append({key: data[key] for key in ('n', 'saved_at', 'saved_by', 'note', 'system_prompt_version', 'schema_ref')}
                       | ({'restored_from': data['restored_from']} if 'restored_from' in data else {}))
        return {'versions': out, 'keep': KEEP, 'problems': problems}

    def read_version(rid, n):
        data, problem = store(rid).read_version(n) if n >= 1 else (None, None)
        if data is None:
            if problem:
                raise ApiError(500, 'storage_error', f'Version {n} cannot be read', {'problem': problem})
            raise ApiError(404, 'version_not_found', f'The prompt has no version {n}')
        return data

    @app.get(f'{api}/runs/{{rid}}/prompt/versions/{{n}}')
    def get_version(rid: str, n: int):
        read_run(rid)
        return read_version(rid, n)

    def new_version(rid, request, response, text_for):
        expected = if_match(request)
        with ctx.lock:
            run = read_run(rid)
            unlocked(run)
            s = store(rid)
            k, latest, n, _problems = s.current()
            if expected != k:
                raise ApiError(409, 'version_conflict', f'The prompt is at version {k}', {'current': k}, headers={'ETag': f'"{k}"'})
            text, note, system_version, restored_from = text_for(latest)
            version = {'schema': 'value-review-prompt-version/1', 'run_id': rid, 'n': n, 'saved_at': ctx.clock(),
                       'saved_by': ctx.settings_now()['reviewer_name'], 'note': note, 'text': text,
                       'system_prompt_version': system_version, 'schema_ref': run['schema_ref']}
            if restored_from is not None:
                version['restored_from'] = restored_from
            try:
                s.write_version(version)
            except StorageError as error:
                raise ApiError(500, 'storage_error', str(error)) from None
            try:
                s.prune()
            except StorageError:
                pass   # tried again on the next save
        response.headers['ETag'] = f'"{n}"'
        return {key: version[key] for key in ('n', 'saved_at', 'saved_by', 'note', 'system_prompt_version')}

    @app.post(f'{api}/runs/{{rid}}/prompt/versions', status_code=201)
    def save_version(rid: str, payload: PromptIn, request: Request, response: Response):
        if not payload.text.strip():
            raise ApiError(400, 'invalid_request', 'The prompt is empty', {'pointers': [{'pointer': '/body/text', 'message': 'Type the prompt.'}]})

        def text_for(latest):
            system_version = payload.system_prompt_version or (latest['system_prompt_version'] if latest else system_prompt()[0])
            return payload.text, payload.note.strip(), system_version, None
        return new_version(rid, request, response, text_for)

    @app.post(f'{api}/runs/{{rid}}/prompt/versions/{{n}}/restore', status_code=201)
    def restore_version(rid: str, n: int, request: Request, response: Response):
        def text_for(_latest):
            old = read_version(rid, n)
            return old['text'], f'Restored from v{n}', old['system_prompt_version'], n
        return new_version(rid, request, response, text_for)

    @app.get(f'{api}/runs/{{rid}}/prompt.md')
    def export_prompt(rid: str):
        run = read_run(rid)
        view = current_view(run)
        if not view['n']:
            raise ApiError(404, 'no_prompt', 'This run has no saved prompt yet')
        return RawResponse(view['text'].encode('utf-8'), media_type='text/markdown; charset=utf-8',
                           headers={'Content-Disposition': f'attachment; filename="{run["folder"]}-prompt.md"'})
