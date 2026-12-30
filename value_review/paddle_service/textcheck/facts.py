"""What each reading at hand says about one block of Paddle's text (107, BR-D11): the marks of the rules and the signals
that the decision needs. A reading that has not arrived, or failed, says nothing here; ``engine`` keeps it as unknown.

Ported from the frozen S10 detector (kdd2/entradas.py and kdd5/hechos.py), which computed everything with every reading
already done. Here a symbol that only another reading can confirm stays open until that reading arrives.
"""
import collections
import dataclasses
import re
import unicodedata

from . import check as base
from . import page_image, regions
from .compare import SETTINGS, compare, folded, prepare

SPOTTING, MINERU, DOCTR = 'spotting', 'mineru', 'doctr'
READERS = (MINERU, SPOTTING, DOCTR)
NOT_TEXT = base.SKIP | {'table', 'display_formula'}   # formulas keep their own check: S10 was not measured on them
FAILED = 'failed'   # a reading that was asked for and did not come
LONG = 30   # characters from which a repeated text is a structure error


@dataclasses.dataclass
class Block:
    """One block of Paddle, with what the readings gave for its box."""
    page: int
    number: int
    label: str
    box: list
    paddle: str
    source: str = 'C'                 # A: the PDF's visible characters; else no text layer that can be used
    pdf: str = ''
    chars: list = dataclasses.field(default_factory=list)
    numbering: bool = False           # a page number that follows the paper's numbering needs no second source
    repeated: bool = False            # its text is in another block of the page
    texts: dict = dataclasses.field(default_factory=dict)   # {reader: its text for this box}, only of readings at hand
    lines: list = dataclasses.field(default_factory=list)   # the spotting lines inside the box: [(box, text)]
    places: dict | None = None        # where Paddle's letters are on the page, once looked for
    minus: bool | None = None         # a minus sign is printed that Paddle's text does not have, once looked for


@dataclasses.dataclass(frozen=True)
class Facts:
    """What is known of a block. Marks are pairs (it is a position mark, Jev can see it)."""
    pdf: bool
    figure: bool            # Paddle's text has a figure, so a scan can hide a lost minus sign
    structure: bool
    numbering: bool
    minus_image: bool       # seen in the image with the PDF's characters
    minus_text: bool
    marks: frozenset        # certain ones, from the PDF
    open_symbol: bool       # a symbol the PDF cannot give and no reading at hand confirms
    pdf_differs: int | None
    readings: tuple         # (MinerU, spotting, docTR): what each one says, or None while it is unknown
    unknown_structure: bool = False   # Paddle's text is empty and the reading that would show it failed
    lost: bool = False      # Paddle's text is empty and the page has text there


def _same_form(text):
    """The letters and figures of a prepared text, as the share of readings that differ was measured."""
    t = re.sub(base.WILD, '', base.letters(text, base.SETTINGS)) if text else ''
    return t, ''.join(c for c in unicodedata.normalize('NFKD', t).lower() if c.isalnum())


def _differs(paddle, other):
    """0, 1, or None when there is nothing to compare."""
    return int(paddle[1] != other[1]) if paddle[0] and other[0] else None


def _confirming(block):
    return [folded(block.texts[r], mineru=r == MINERU) for r in (SPOTTING, DOCTR, MINERU) if block.texts.get(r)]


def _kinds(events, seen_by_jev=True):
    return frozenset((e.rule == 'POS', seen_by_jev or e.rule != 'ACE') for e in events if e.exempt is None and e.rule != 'MENOS')


def _lost(events):
    return any(e.rule == 'MENOS' for e in events)


def _with_pdf(block):
    """(events against the PDF's characters)"""
    paddle = prepare(block.paddle)
    if not paddle:
        return []
    return compare(paddle, prepare(block.pdf, source=True), 'A', minus=True, confirm=_confirming(block))[0]


def _with_reading(block, reader):
    """Events against a second reading of a scan. MinerU's sub- and superscripts count; spotting has none."""
    text = block.texts.get(reader)
    paddle = prepare(block.paddle)
    if not text or not paddle and reader == SPOTTING:
        return []
    return compare(paddle, prepare(text, mineru=reader == MINERU), 'B', marks=reader == MINERU, accents=True, minus=True)[0]


def facts_of(block, at_hand, failed, page):
    """The ``Facts`` of a block. ``at_hand``: readers whose reading of this page arrived; ``failed``: those that failed."""
    pdf = block.source == 'A'
    paddle = _same_form(base.norm(block.paddle, base.SETTINGS))
    says = {}
    for r in at_hand:
        text = block.texts.get(r) or ''
        differs = _differs(paddle, _same_form(base.norm(text, base.SETTINGS)))
        if r == DOCTR:
            says[r] = (differs,)
        elif r == MINERU:
            other = _same_form(base.norm(text, base.SETTINGS))
            events = [] if pdf else _with_reading(block, r)
            distance = int(paddle[0] != other[0]) if paddle[0] and other[0] else None
            says[r] = (bool(text), _kinds(events, False), distance, differs, _lost(events))
        else:
            events = [] if pdf else _with_reading(block, r)
            minus = not pdf and _minus_in_image(block, page)
            says[r] = (bool(text), _kinds(events, False), differs, _lost(events), minus)
    events = _with_pdf(block) if pdf else []
    symbols = [e for e in events if e.symbol and e.exempt is None]
    waiting = any(r not in at_hand for r in READERS)
    certain = [e for e in events if not (waiting and e.symbol)]
    empty = not prepare(block.paddle)
    source = block.pdf if pdf else block.texts.get(SPOTTING) or ''
    hidden = empty and len(base.letters(base.norm(source, base.SETTINGS, pdf), base.SETTINGS)) >= 5
    return Facts(
        pdf=pdf, figure=bool(re.search(r'\d', block.paddle)), structure=block.repeated or hidden, numbering=block.numbering,
        minus_image=pdf and _minus_in_image(block, page), minus_text=_lost(events), marks=_kinds(certain),
        open_symbol=bool(waiting and symbols),
        pdf_differs=_differs(paddle, _same_form(base.norm(block.pdf, base.SETTINGS, True))) if pdf else None,
        readings=tuple(says.get(r) for r in READERS), unknown_structure=empty and not pdf and SPOTTING in failed,
        lost=hidden)


def _minus_in_image(block, page):
    if block.minus is None:
        block.minus = bool(re.search(r'\d', block.paddle)) and page_image.lost_minus(block, page, page_image.places(block, page))
    return block.minus


def marking_events(block):
    """``[(event, text, how to prepare it)]``: the differences that mark a block and that Jev may silence, with the reading
    that gave each one: the PDF, else MinerU, else spotting."""
    paddle = prepare(block.paddle)
    if block.source == 'A':
        text, how, more = block.pdf, {'source': True}, {'confirm': _confirming(block)}
    elif block.texts.get(MINERU):
        text, how, more = block.texts[MINERU], {'mineru': True}, {'marks': True}
    else:
        text, how, more = block.texts.get(SPOTTING) or '', {}, {}
        if not text or not paddle:
            return []
    if block.source == 'A' and not paddle:
        return []
    events, _, _ = compare(paddle, prepare(text, **how), block.source, **more)
    return [(e, text, how) for e in events if e.exempt is None]


def reading_events(block):
    """``(source, events that are not exempt, Paddle's letters, the source's)``: every difference with the reading that
    the decision compares the block with, for the reasons given."""
    if block.source == 'A':
        source, events = 'pdf', _with_pdf(block)
    else:
        source = next((r for r in (MINERU, SPOTTING) if block.texts.get(r)), 'none')
        events = _with_reading(block, source) if source != 'none' else []
    if not events:
        return source, [], '', ''
    text = block.pdf if source == 'pdf' else block.texts[source]
    return source, [e for e in events if e.exempt is None], folded(block.paddle), folded(text, source == 'pdf', source == MINERU)


def jev_sites(block, page):
    """The regions of the block's marks (``regions.site``); every one must be sure to silence the block."""
    events = marking_events(block)
    if not events:
        return []
    text = regions.Text(block, page, page_image.places(block, page))
    readings = {'pdf': (block.pdf, {'source': True})} if block.source == 'A' else {}
    readings |= {r: (block.texts[r], {'mineru': True} if r == MINERU else {}) for r in (SPOTTING, DOCTR, MINERU) if block.texts.get(r)}
    return [regions.site(text, block, e, regions.own_piece(t, how, e), readings) for e, t, how in events]


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _area(b):
    return max(1e-9, (b[2] - b[0]) * (b[3] - b[1]))


def lines_inside(lines, box):
    """The lines of a reading that are mostly inside a box."""
    return [ln for ln in lines if _overlap(ln['bbox'], box) > .5 * (ln['bbox'][2] - ln['bbox'][0]) * (ln['bbox'][3] - ln['bbox'][1])]


def mineru_text(blocks, box):
    """MinerU's text for Paddle's box: its blocks that are mostly inside it; if none, the one that holds most of it."""
    blocks = [b for b in blocks if b['type'] not in ('image', 'chart', 'table')]
    found = [b for b in blocks if _overlap(box, b['bbox']) > .5 * _area(b['bbox'])]
    if not found and blocks:
        best = max(range(len(blocks)), key=lambda i: (_overlap(box, blocks[i]['bbox']) / _area(box), i))
        found = [blocks[best]] if _overlap(box, blocks[best]['bbox']) / _area(box) > .5 else []
    return ' '.join(b.get('text') or '' for b in found)


def give(block, reader, reading):
    """Puts a reader's page in the block: MinerU's blocks or the lines of spotting and docTR."""
    if reader == MINERU:
        block.texts[reader] = mineru_text(reading, block.box)
        return
    lines = lines_inside(reading, block.box)
    block.texts[reader] = ' '.join(ln['text'] for ln in lines)
    if reader == SPOTTING:
        block.lines = [(ln['bbox'], ln['text']) for ln in lines]
        if block.source != 'A':
            block.places = block.minus = None


def blocks_of(rows, lines_of):
    """The blocks to check. ``rows``: [{page, block, label, text, bbox, group}] in reading order, tables and pictures with
    no text; ``lines_of(page)``: the PDF lines of a page (``pdf.page_lines``). A continuation box with no text, whose text
    is in the first box of its group, is not checked."""
    numbers = collections.Counter(int(r['text']) - r['page'] for r in rows if r['label'] == 'number' and re.fullmatch(r'\d+', r['text'].strip()))
    first = numbers.most_common(1)[0][0] if numbers else None
    texts, groups, pages, out = collections.defaultdict(list), set(), {}, []
    for r in rows:
        texts[r['page']].append((r['block'], base.norm(r['text'], base.SETTINGS)))
    for r in rows:
        pg, group = r['page'], (r['page'], r.get('group'))
        text = r['text'].strip()
        if not text and r.get('group') is not None and group in groups:
            continue
        if text:
            groups.add(group)
        if r['label'] in NOT_TEXT:
            continue
        if pg not in pages:
            pages[pg] = base.Pagina({str(pg): lines_of(pg)}, pg, SETTINGS | {'fuente_B': False}, [])
        kind, pdf, chars = pages[pg].fuente(r['bbox'])
        paddle = base.norm(r['text'], base.SETTINGS)
        repeated = len(paddle) >= LONG and r['label'] not in ('header', 'footer', 'number') and any(
            k != r['block'] and len(t) >= LONG and (paddle[:60] in t or t[:60] in paddle) for k, t in texts[pg])
        numbering = r['label'] == 'number' and bool(re.fullmatch(r'\d+', paddle)) and int(paddle) - pg == first
        out.append(Block(pg, r['block'], r['label'], list(r['bbox']), r['text'], kind, pdf, chars, numbering, repeated))
    return out
