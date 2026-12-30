"""The table cells that Paddle's table check could not confirm, on the values of Review that come from them
(107-paddle-specification.md, BR-D10; ADR-049).

An extraction that read a Paddle parsing run says so in its ``run.json`` (``input: parsed/<run>``). That run keeps, per
paper, ``tables.json`` with the marked cells. A value comes from a marked cell when its evidence is on the cell's page,
its box (if it has one) is inside the table, and it reads as the cell does. Only files are read.
"""
import html
import json
import re
from pathlib import Path

from . import parsing

CODE = 'table:cell_unchecked'
PARSED = 'parsed/'
MARGIN = .01   # a box a little outside the table's box still counts as inside
NUMBER = re.compile(r'\d+(?:[.,]\d+)?')


def _object(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def paper_folder(workspace, results_dir, paper):
    """The folder of ``paper`` in the parsing run the extraction read (``run.json``: ``input: parsed/<run>``), or None."""
    run = _object(Path(results_dir) / 'run.json')
    name, set_name = run.get('input'), run.get('set')
    if workspace is None or not isinstance(name, str) or not name.startswith(PARSED) or not isinstance(set_name, str):
        return None
    folder = parsing.find_run(workspace, set_name, name[len(PARSED):])
    return folder / str(paper) if folder is not None and str(paper).isdigit() else None


def marked_tables(workspace, results_dir, paper):
    """[{page, bbox, cells: [{row, col, text, reason}]}] of the paper's tables with marked cells; [] when the extraction
    did not read a Paddle run, or the run or its file is not there."""
    here = paper_folder(workspace, results_dir, paper)
    data = _object(here / 'tables.json') if here is not None else {}
    if data.get('schema') != 'paddle-tables/1' or not isinstance(data.get('tables'), list):
        return []
    out = []
    for t in data['tables']:
        if not isinstance(t, dict) or not isinstance(t.get('page'), int):
            continue
        cells = [{'row': c.get('row'), 'col': c.get('col'), 'text': c.get('final') if isinstance(c.get('final'), str) else '',
                  'reason': c.get('reason') if isinstance(c.get('reason'), str) else ''}
                 for c in (t.get('cells') or []) if isinstance(c, dict) and c.get('state') == 'marked']
        bbox = t.get('bbox')
        ok = isinstance(bbox, list) and len(bbox) == 4 and all(isinstance(v, (int, float)) for v in bbox)
        if cells:
            out.append({'page': t['page'], 'bbox': bbox if ok else None, 'cells': cells})
    return out


def _plain(text):
    """Text to compare: no LaTeX marks, tags, spaces or case."""
    t = html.unescape(re.sub(r'<[^>]+>', '', str(text or '')))
    t = re.sub(r'\\\(|\\\)|\$|\\(?:text|mathrm)\s*', '', t)
    t = re.sub(r'[_^{}\s]', '', t).replace('−', '-').replace('–', '-')
    return t.lower()


def _same(value, cell):
    v, c = _plain(value), _plain(cell)
    if not v or not c:
        return False
    if v == c:
        return True
    numbers = NUMBER.findall(c)
    return bool(numbers) and NUMBER.findall(v) == numbers


def _inside(box, table):
    if not box or not table:
        return True   # without a box the page decides
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return table[0] - MARGIN <= x <= table[2] + MARGIN and table[1] - MARGIN <= y <= table[3] + MARGIN


def on_values(original, tables):
    """{observation_id: [{page, row, col, text, reason}]}: the marked cells each model value may come from."""
    out = {}
    for o in original.get('observations') or []:
        found = []
        for e in o.get('evidence') or []:
            for t in tables:
                if t['page'] != e.get('page') or not _inside(e.get('bbox'), t['bbox']):
                    continue
                for c in t['cells']:
                    if _same(o.get('value'), c['text']):
                        cell = {'page': t['page'], 'row': c['row'], 'col': c['col'], 'text': c['text'], 'reason': c['reason']}
                        if cell not in found:
                            found.append(cell)
        if found:
            out[o['observation_id']] = found
    return out
