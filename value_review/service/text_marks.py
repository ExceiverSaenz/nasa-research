"""The blocks of running text that Paddle's text check marked, on the values of Review that come from them
(107-paddle-specification.md, BR-D11 and BR-D12; ADR-049).

A Paddle parsing run keeps, per paper, ``text.json`` with the marked blocks: their page, box, Paddle's text, why they were
marked and how sure Paddle was of its reading. A value comes from a marked block when one of its evidence is on the
block's page, its box (if it has one) is inside the block, and the block's text holds the value. Only files are read.
"""
from . import table_marks
from .parsing import TEXT_SCHEMAS
from .table_marks import NUMBER, _inside, _object, _plain

CODE = 'text:block_unchecked'


def marked_blocks(workspace, results_dir, paper):
    """[{page, bbox, type, source, reason, text, confidence}] of the paper's marked text blocks; [] when the extraction did
    not read a Paddle run, or the run or its file is not there."""
    here = table_marks.paper_folder(workspace, results_dir, paper)
    data = _object(here / 'text.json') if here is not None else {}
    if data.get('schema') not in TEXT_SCHEMAS or not isinstance(data.get('blocks'), list):
        return []
    out = []
    for b in data['blocks']:
        if not isinstance(b, dict) or not isinstance(b.get('page'), int) or not isinstance(b.get('text'), str):
            continue
        bbox = b.get('bbox')
        ok = isinstance(bbox, list) and len(bbox) == 4 and all(isinstance(v, (int, float)) for v in bbox)
        conf = b.get('confidence')
        out.append({'page': b['page'], 'bbox': bbox if ok else None, 'type': str(b.get('type') or ''),
                    'source': str(b.get('source') or ''), 'reason': b.get('reason') if isinstance(b.get('reason'), str) else '',
                    'text': b['text'], 'confidence': conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None})
    return out


def _holds(text, value):
    """The block's text holds the value: the same characters (no LaTeX marks, spaces or case), or all its figures in order."""
    v, t = _plain(value), _plain(text)
    if not v or not t:
        return False
    if v in t:
        return True
    numbers = NUMBER.findall(v)
    if not numbers:
        return False
    found, i = NUMBER.findall(t), 0
    for n in found:   # the value's figures, in order, among the block's
        if i < len(numbers) and n == numbers[i]:
            i += 1
    return i == len(numbers)


def on_values(original, blocks):
    """{observation_id: [{page, type, source, reason, confidence}]}: the marked blocks each model value may come from."""
    out = {}
    for o in original.get('observations') or []:
        found = []
        for e in o.get('evidence') or []:
            for b in blocks:
                if b['page'] != e.get('page') or not _inside(e.get('bbox'), b['bbox']) or not _holds(b['text'], o.get('value')):
                    continue
                block = {k: b[k] for k in ('page', 'type', 'source', 'reason', 'confidence')}
                if block not in found:
                    found.append(block)
        if found:
            out[o['observation_id']] = found
    return out
