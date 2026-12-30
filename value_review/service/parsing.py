"""Parsing runs (102-parsing-interface-contract.md; ADR-039, ADR-040): what ``parsed/<set>/<run>/`` of the workspace holds.

This module only reads; ``parsing_jobs`` writes the runs the tool makes (ADR-042). No parser is imported. A paper is ``<n>/`` with ``markdown.md`` and ``middle.json`` (MinerU's own ``native/markdown.md`` is accepted
too); ``run.json`` and ``manifest.json`` are optional, and what they would say is then shown as unknown, never guessed.
"""
import hashlib
import json
import re
from bisect import bisect_left
from functools import lru_cache
from pathlib import Path

from fastapi.responses import FileResponse

from . import boxes
from .errors import ApiError
from .workspace import PAPERS, RESULTS, _folders, _order, _pdfs

PARSED = 'parsed'
DELETED = '.deleted'   # parsed/.deleted/<set>/: the runs deleted from the page; a name with a dot is never listed
MADE_BY = 'tensile-data-review'   # run.json of a run the tool made: only those take more papers (BR-P08)
MAX_MARKDOWN = 400_000   # characters sent to the page; a longer text is cut and says so
PICTURES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp', '.gif': 'image/gif'}   # no SVG: it can hold scripts
FIGURES = ('image', 'chart')
FURNITURE = ('header', 'footer', 'page_number', 'page_footnote', 'aside_text')   # not in the text, or not in its order
MARK_WINDOW = 20_000   # letters and digits ahead in which a block is looked for, so one wrong match cannot skip pages
TEXT_SCHEMAS = ('paddle-text/1', 'paddle-text/2')   # text.json; 2: the check with several readings (107, BR-D11)
NOT_READY = {
    'missing': 'This paper is not in the parsing run.',
    'incomplete': 'The parsing run has no text for this paper.',
    'stale': 'The PDF changed after it was parsed, so its text is out of date. Parse it again.',
    'no_pdf': 'The PDF of this paper is not in the paper set.',
}


def _object(path):
    """A JSON object, or {} when the file is missing or is not one."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _key(path):
    """(path, mtime, size): a cached answer is used again only while the file is the same."""
    stat = path.stat()
    return str(path), stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=4096)
def _sha_of(path, _mtime, _size):
    with open(path, 'rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def _sha(path):
    try:
        return _sha_of(*_key(path))
    except OSError:
        return None


@lru_cache(maxsize=4096)
def _layout_of(path, _mtime, _size):
    """Pages, tables and figures of a MinerU 4 ``middle.json``, and who made it; nulls when it has another form."""
    out = {'pages': None, 'tables': None, 'figures': None, 'parser': None, 'version': None}
    data = _object(Path(path))
    pages = data.get('pages')
    if isinstance(pages, list):
        kinds = [b.get('type') for p in pages if isinstance(p, dict) for b in (p.get('blocks') or []) if isinstance(b, dict)]
        out.update(pages=len(pages), tables=kinds.count('table'), figures=sum(kinds.count(k) for k in FIGURES))
    meta = data.get('metadata')
    producer = meta.get('producer') if isinstance(meta, dict) else None
    if isinstance(producer, dict):
        out.update(parser=_text(producer.get('name')), version=_text(producer.get('version')))
    return out


def _layout(folder):
    try:
        return _layout_of(*_key(folder / 'middle.json'))
    except OSError:
        return {'pages': None, 'tables': None, 'figures': None, 'parser': None, 'version': None}


def _markdown(folder):
    return next((p for p in (folder / 'markdown.md', folder / 'native' / 'markdown.md') if p.is_file()), None)


def _title(path):
    """The first main heading (``#``) near the start of the text, or the first of any level, as the paper's title."""
    first = None
    try:
        with open(path, encoding='utf-8', errors='replace') as file:
            for _, line in zip(range(200), file, strict=False):
                if line.startswith('#') and line.strip('# \n'):
                    first = first or line.strip('# \n')[:300]
                    if line.startswith('# '):
                        return line.strip('# \n')[:300]
    except OSError:
        pass
    return first


def _state(pdf, folder):
    """``(state, verified)``: verified is False when there is no manifest to compare the PDF with."""
    if folder is None:
        return 'missing', False
    if _markdown(folder) is None:
        return 'incomplete', False
    if not pdf.is_file():
        return 'no_pdf', False
    expected = _text(_object(folder / 'manifest.json').get('pdf_sha256'))
    if expected is None:
        return 'ok', False
    return ('ok' if _sha(pdf) == expected.lower() else 'stale'), True


def _squash(text):
    """Only the letters and digits, in lower case, with the position of each in ``text``."""
    at = [i for i, ch in enumerate(text) if ch.isalnum()]
    return ''.join(text[i].lower()[:1] for i in at), at


def block_strings(content):
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for item in content:
            yield from block_strings(item)
    elif isinstance(content, dict):
        yield from block_strings(content.get('content'))


def _figure_at(text, at, block, done):
    """Where the link of a figure's image is among the letters and digits ``at``, from the number ``done`` on; or None."""
    for part in block['content'] if isinstance(block.get('content'), list) else []:
        image = part.get('image_path') if isinstance(part, dict) else None
        if isinstance(image, str) and image and done < len(at):
            place = text.find(f'![]({image})', at[done - 1] + 1 if done else 0, at[min(done + MARK_WINDOW, len(at) - 1)])
            if place >= 0:
                return bisect_left(at, place)
    return None


def _beginnings(block):
    """The texts a block can begin with in the Markdown. The layout has a table as HTML, and the Markdown may have it in
    another form: then its title, or its cells with no tags, are looked for."""
    parts = block.get('content')
    yield ''.join(block_strings(parts))
    if block.get('type') == 'table' and isinstance(parts, list):
        title = [p for p in parts if isinstance(p, dict) and p.get('type') == 'table_caption']
        yield ''.join(block_strings(title))
        yield re.sub(r'</?(?:table|thead|tbody|tr|td|th)\b[^<>]*>', ' ', ''.join(block_strings([p for p in parts if p not in title])))


def mark_pages(text, layout):
    """``text`` with ``<!-- page N -->`` where each page of the MinerU 4 ``layout`` begins, and how many were placed.
    A page begins at its first block found in the text, in order (a figure, by the link of its image); a page with none (only figures) gets no mark. Nothing
    else of the text changes."""
    squashed, at = _squash(text)
    marks, done = [], 0
    pages = layout.get('pages')
    for i, page in enumerate(pages if isinstance(pages, list) else []):
        first = None
        blocks = page.get('blocks') if isinstance(page, dict) else None
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict) or block.get('type') in FURNITURE:
                continue
            figure = _figure_at(text, at, block, done)   # its letters are often not in the text, so its link is looked for
            if figure is not None:
                first, done = figure if first is None else first, figure + 1
                continue
            hit = -1
            for words in _beginnings(block):
                key = _squash(words)[0][:60]
                if len(key) >= 12:   # a shorter one is not sure of the place
                    hit = squashed.find(key, done, done + MARK_WINDOW)
                if hit >= 0:
                    break
            if hit >= 0:
                first = hit if first is None else first
                done = hit + len(key)
        if first is not None:
            number = page.get('page_idx')
            marks.append((at[first], (number if isinstance(number, int) else i) + 1))
    out, end = [], 0
    for place, number in marks:
        line = text.rfind('\n', 0, place) + 1
        starts = line >= end and not any(ch.isalnum() for ch in text[line:place])   # before "## " or "<"; else inside a paragraph
        place = line if starts else place
        out += [text[end:place], f'<!-- page {number} -->' + ('\n' if starts else ' ')]
        end = place
    return ''.join(out) + text[end:], len(marks)


@lru_cache(maxsize=256)
def _paged_of(text_key, layout_key):
    text = Path(text_key[0]).read_text(encoding='utf-8', errors='replace')
    return mark_pages(text, _object(Path(layout_key[0])) if layout_key else {})


def find_run(root, set_name, run_name):
    """The folder of a parsing run, or None. Names are matched against the folders that exist, never joined to a path."""
    for group in _folders(Path(root) / PARSED):
        if group.name == set_name:
            return next((folder for folder in _folders(group) if folder.name == run_name), None)
    return None


def tier_of(folder):
    """The tier that made a parsing run, as its ``run.json`` says, or None."""
    return _text(_object(Path(folder) / 'run.json').get('variant'))


def paper_states(root, set_name, folder):
    """The state (BR-P03) of every paper of the set and of the run's own folders."""
    own = {p.name: p for p in _folders(folder) if p.name.isdigit()}
    here = Path(root) / PAPERS / set_name
    return {n: _state(here / f'{n}.pdf', own.get(n))[0] for n in sorted(_pdfs(here) | set(own), key=_order)}


# What MinerU writes of the inside of a figure: with Advanced, a language model's description, whose numbers are
# estimates; with Flash, the letters drawn in it.
OF_FIGURES = re.compile(r'<details>\s*<summary>.*?</details>\n*', re.DOTALL)


def paper_text(root, set_name, folder, paper):
    """``(text, pages marked, state)`` of one paper for Extraction; the text is None unless the state is ``ok``. The
    descriptions of figures are left out: Extraction takes no value from a figure (BR-X14)."""
    here = next((p for p in _folders(folder) if p.name == paper and p.name.isdigit()), None)
    state = _state(Path(root) / PAPERS / set_name / f'{paper}.pdf', here)[0]
    if state != 'ok':
        return None, 0, state
    layout = here / 'middle.json'
    text, marked = _paged_of(_key(_markdown(here)), _key(layout) if layout.is_file() else None)
    return OF_FIGURES.sub(lambda m: ''.join(f'{mark}\n\n' for mark in re.findall(r'<!-- page \d+ -->', m.group())), text), marked, state


def paper_places(root, set_name, folder, paper):
    """``boxes.Places`` of one parsed paper, or None when its layout cannot be read. The lines come from ``lines.json``;
    a run copied in without that file gets them from the PDF, and nothing is written."""
    here = Path(folder) / paper
    layout, lines = _object(here / 'middle.json'), _object(here / 'lines.json')
    try:
        if lines.get('schema') != boxes.SCHEMA:
            lines = boxes.lines_of(str(Path(root) / PAPERS / set_name / f'{paper}.pdf'), layout)
        return boxes.Places(layout, lines, block_strings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):   # RuntimeError: pdfium
        return None


def _used_by(root, set_name, run_name):
    """The extractions whose ``run.json`` says they read this run (BR-W11)."""
    wanted = f'{PARSED}/{run_name}'
    return [f.name for f in _folders(root / RESULTS / set_name) if _object(f / 'run.json').get('input') == wanted]


def set_papers(root, set_name):
    """``[{paper, title}]`` of the numbered PDFs of a set. The title is the one that a parsing run found, if any did."""
    groups = [g for g in _folders(Path(root) / PARSED) if g.name == set_name]
    runs = [f for g in groups for f in _folders(g)]
    out = []
    for n in sorted((p for p in _pdfs(Path(root) / PAPERS / set_name) if p.isdigit()), key=_order):
        texts = (_markdown(f / n) for f in runs)
        out.append({'paper': n, 'title': next((t for t in (_title(p) for p in texts if p) if t), None)})
    return out


def _look(root, set_name, folder):
    """``(run, papers, folders by paper)`` of one parsing run: the PDFs of the set and the run's own folders."""
    pdfs = _pdfs(root / PAPERS / set_name)
    own = {p.name: p for p in _folders(folder) if p.name.isdigit()}
    papers = []
    for n in sorted(pdfs | set(own), key=_order):
        state, verified = _state(root / PAPERS / set_name / f'{n}.pdf', own.get(n))
        papers.append({'paper': n, 'state': state, 'verified': verified})
    def count(*states):
        return sum(p['state'] in states for p in papers)
    info = _object(folder / 'run.json')
    made = next((got for got in (_layout(own[n]) for n in sorted(own, key=_order)) if got['parser']), {}) if not _text(info.get('parser')) else {}
    run = {'set': set_name, 'name': folder.name,
           'parser': _text(info.get('parser')) or made.get('parser'), 'variant': _text(info.get('variant')),
           'version': _text(info.get('version')) or made.get('version'), 'created_at': _text(info.get('created_at')),
           'pdfs': len(pdfs), 'parsed': count('ok', 'stale'), 'stale': count('stale'), 'missing': count('missing'),
           'incomplete': count('incomplete'), 'no_pdf': count('no_pdf'),
           'unverified': sum(p['state'] == 'ok' and not p['verified'] for p in papers),
           'made_here': info.get('made_by') == MADE_BY, 'used_by': _used_by(root, set_name, folder.name),
           'problem': None if (root / PAPERS / set_name).is_dir() else f'No folder {PAPERS}\\{set_name}\\ for this run.'}
    return run, papers, own


def _files(folder):
    """The files of a paper's folder: those beside each other by name, each subfolder as one line."""
    out = []
    for item in sorted(folder.iterdir(), key=lambda p: (p.is_dir(), p.name.casefold())):
        if item.is_dir():
            inside = [p for p in item.rglob('*') if p.is_file()]
            out.append({'name': f'{item.name}\\', 'files': len(inside), 'bytes': sum(p.stat().st_size for p in inside)})
        else:
            out.append({'name': item.name, 'files': 1, 'bytes': item.stat().st_size})
    return out


MAX_MARKED = 300


def table_check(folder):
    """What Paddle's table check did on a paper (``tables.json``, 108), or None when the paper has none: the readers that
    took part, how many cells were corrected and checked, and the cells still marked (BR-D06)."""
    data = _object(folder / 'tables.json')
    tables = data.get('tables') if data.get('schema') == 'paddle-tables/1' else None
    if not isinstance(tables, list):
        return None
    cells = [(t, c) for t in tables if isinstance(t, dict) for c in (t.get('cells') or []) if isinstance(c, dict)]
    marked = [{'page': t.get('page'), 'row': c.get('row'), 'col': c.get('col'), 'text': _text(c.get('final')), 'reason': _text(c.get('reason'))}
              for t, c in cells if c.get('state') == 'marked']
    # the readers that read some table, not those set: a reader that fails on every page took part in nothing
    readers = {r for t in tables if isinstance(t, dict) and isinstance(t.get('readers'), list) for r in t['readers'] if isinstance(r, str)}
    return {'tables': len(tables), 'readers': sorted(readers),
            'corrected': sum(c.get('state') == 'corrected' for _, c in cells), 'checked': sum(c.get('state') == 'checked' for _, c in cells),
            'removed_rows': sum(len(t.get('removed_rows') or []) for t in tables if isinstance(t, dict)),
            'marked': len(marked), 'marked_cells': marked[:MAX_MARKED]}


def text_check(folder):
    """What Paddle's text check found on a paper (``text.json``, 108), or None when the paper has none: how many blocks it
    compared, by what, and the marked blocks, least sure first (BR-D11)."""
    data = _object(folder / 'text.json')
    blocks = data.get('blocks') if data.get('schema') in TEXT_SCHEMAS else None
    if not isinstance(blocks, list):
        return None
    blocks = [b for b in blocks if isinstance(b, dict)]

    def sure(b):
        c = b.get('confidence')
        return c if isinstance(c, (int, float)) and not isinstance(c, bool) else 2   # without one: last
    marked = [{'page': b.get('page'), 'type': _text(b.get('type')), 'source': _text(b.get('source')), 'reason': _text(b.get('reason')),
               'confidence': None if sure(b) == 2 else sure(b)} for b in sorted(blocks, key=sure)]
    checked = data.get('checked')
    return {'checked': checked if isinstance(checked, int) and not isinstance(checked, bool) else None, 'marked': len(marked),
            'without_source': sum(b['source'] == 'none' for b in marked), 'marked_blocks': marked[:MAX_MARKED]}


def install_parsing(app, config):
    """GET /parsing, GET /parsing/{set}/{run}, GET /parsing/{set}/{run}/papers/{paper} and its images."""
    def run_folder(set_name, run_name):
        # matched against the folders that exist, so a name from the address is never joined to a path
        folder = find_run(config.workspace, set_name, run_name) if config.workspace is not None else None
        if folder is not None:
            return Path(config.workspace), folder
        raise ApiError(404, 'parsing_not_found', 'This parsing run is not in the workspace.')

    @app.get('/api/v1/parsing')
    def list_parsing():
        root = config.workspace
        shown = None if root is None else config.workspace_shown or str(root)
        runs = [] if root is None else [_look(Path(root), group.name, folder)[0]
                                        for group in _folders(Path(root) / PARSED) for folder in _folders(group)]
        return {'configured': root is not None, 'shown_root': shown, 'runs': runs}

    @app.get('/api/v1/parsing/{set_name}/{run_name}')
    def get_parsing(set_name: str, run_name: str):
        root, folder = run_folder(set_name, run_name)
        run, papers, own = _look(root, set_name, folder)
        for p in papers:
            here = own.get(p['paper'])
            layout = _layout(here) if here else {}
            text = _markdown(here) if here else None
            p.update(title=_title(text) if text else None, **{k: layout.get(k) for k in ('pages', 'tables', 'figures')})
        return {**run, 'papers': papers}

    @app.get('/api/v1/parsing/{set_name}/{run_name}/papers/{paper}')
    def get_parsed_paper(set_name: str, run_name: str, paper: str):
        root, folder = run_folder(set_name, run_name)
        here = next((p for p in _folders(folder) if p.name == paper and p.name.isdigit()), None)
        if here is None:
            raise ApiError(404, 'paper_not_parsed', 'This paper has no folder in this parsing run.')
        pdf = root / PAPERS / set_name / f'{paper}.pdf'
        state, verified = _state(pdf, here)
        path = _markdown(here)
        try:
            text = path.read_text(encoding='utf-8', errors='replace') if path else None
            files = _files(here)
        except OSError as error:
            raise ApiError(500, 'storage_error', f'Could not read this paper: {error.strerror or type(error).__name__}.') from None
        return {'paper': paper, 'state': state, 'verified': verified, 'markdown': None if text is None else text[:MAX_MARKDOWN],
                'truncated': text is not None and len(text) > MAX_MARKDOWN, 'files': files,
                'pdf_sha256': _sha(pdf), 'manifest_sha256': _text(_object(here / 'manifest.json').get('pdf_sha256')),
                'table_check': table_check(here), 'text_check': text_check(here)}

    @app.get('/api/v1/parsing/{set_name}/{run_name}/papers/{paper}/images/{name}')
    def get_parsed_image(set_name: str, run_name: str, paper: str, name: str):
        """An image that the paper's text shows: a picture file of the ``images`` folder beside the text (OP-P07)."""
        _root, folder = run_folder(set_name, run_name)
        here = next((p for p in _folders(folder) if p.name == paper and p.name.isdigit()), None)
        text = _markdown(here) if here else None
        images = text.parent / 'images' if text else None
        found = next((p for p in images.iterdir() if p.name == name and p.is_file()), None) if images and images.is_dir() else None
        if found is None or found.suffix.lower() not in PICTURES:
            raise ApiError(404, 'image_not_found', 'This paper has no such image.')
        return FileResponse(found, media_type=PICTURES[found.suffix.lower()],
                            headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-cache'})
