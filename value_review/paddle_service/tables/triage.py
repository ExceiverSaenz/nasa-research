"""Step 1 of the table check (BR-D03): each cell of Paddle's table compared with the PDF's own characters, or, on a
scanned page, with Paddle's spotting reading of the same region.

Verdicts per cell: `keep` (found as it is), `fix` (the PDF marks a sub- or superscript Paddle wrote on the line; the
fix comes from the PDF), `check` (figures or letters the second source does not have), `unverified` (no second source).
"""
import collections
import difflib
import re
import statistics

import fitz  # PyMuPDF: the characters with their size and baseline (AGPL, accepted for this service)

from .text import accents, marks, norm, nums, parse_cells, plain, skel, squash, symtoks

SOURCE_PDF, SOURCE_SPOTTING, SOURCE_NONE = 'pdf', 'spotting', 'none'


def mark(line):
    """One PDF line as text, with `_{}` and `^{}` where a smaller glyph sits below or above the baseline."""
    chars = [(c['c'], s['size'], c['origin']) for s in line['spans'] for c in s['chars']]
    ink = [x for x in chars if x[0].strip()]   # spaces carry no position
    if not ink:
        return ''
    d = line['dir']
    vertical = abs(d[1]) > abs(d[0])
    main = max(size for _, size, _ in ink)
    across = (lambda o: o[0]) if vertical else (lambda o: o[1])
    sign = -d[1] if vertical else 1          # positive = below the baseline
    base = statistics.median([across(o) for _, size, o in ink if size >= .9 * main])
    txt, state = '', 'n'
    for ch, size, o in chars:
        if not ch.strip():
            if state == 'n' and not txt.endswith(' '):
                txt += ' '
            continue
        off = (across(o) - base) * sign / main
        st = 'b' if size < .85 * main and off > .08 else 'p' if size < .85 * main and off < -.15 else 'n'
        if st != state:
            if state != 'n':
                txt += '}'
            if st != 'n':
                txt = txt.rstrip() + ('_{' if st == 'b' else '^{')
            state = st
        txt += ch
    if state != 'n':
        txt += '}'
    return txt.strip()


def region(page, bbox):
    r = page.rect
    return fitz.Rect(bbox[0] * r.width, bbox[1] * r.height, bbox[2] * r.width, bbox[3] * r.height) * page.derotation_matrix


def _latin_pos_fix(cell_tok, pdf_tok):
    """True when the PDF only adds sub/superscript marks to Latin letters or digits that Paddle wrote on the line."""
    if skel(cell_tok) != skel(pdf_tok) or marks(cell_tok) or not marks(pdf_tok):
        return False
    return all(re.fullmatch(r'[A-Za-z0-9.,\-]+', m[2:-1]) for m in marks(pdf_tok))


def _second_reading(page, bbox, spot_lines):
    """The lines of the second source inside the table, and a stream of them to look strings up in."""
    r = region(page, bbox)
    visible = sum(len(s['chars']) for s in page.get_texttrace() if s['type'] == 0 and fitz.Rect(s['bbox']).intersects(r))
    if visible > 20:
        raw = page.get_text('rawdict', clip=r)['blocks']
        lines = [norm(t) for blk in raw for ln in blk.get('lines', []) if (t := mark(ln))]
        # the characters again, sorted by line and x: some PDFs store a cell's characters out of order
        ch = sorted(((c['origin'][1], c['origin'][0], c['c']) for blk in raw for ln in blk.get('lines', [])
                     for sp in ln['spans'] for c in sp['chars']), key=lambda z: (round(z[0] / 4), z[1]))
        return SOURCE_PDF, lines, '|' + squash(norm(''.join(z[2] for z in ch)))
    box = fitz.Rect(*bbox)
    lines = [norm(x['text']) for x in spot_lines
             if fitz.Rect(*x['bbox']).intersects(box)
             and fitz.Rect(*x['bbox']).intersect(box).get_area() > .5 * fitz.Rect(*x['bbox']).get_area()]
    return SOURCE_SPOTTING, lines, ''


def classify_table(html_table, page, bbox, spot_lines, captions):
    """(source, {(row, col): {verdict, reason, fix}}) for every non-empty cell. `page` is the PyMuPDF page, `bbox` the
    table's box from 0 to 1, `spot_lines` the spotting lines of the page ({text, bbox} from 0 to 1), `captions` the
    normalized texts of the page's captions and paragraphs."""
    source, lines, extra = _second_reading(page, bbox, spot_lines)
    stream = ''.join(squash(x) for x in lines) + extra
    ptoks = [t for x in lines for t in symtoks(x)]
    pnums = collections.Counter(n for x in lines for n in nums(x))
    rows = parse_cells(html_table)

    def found(x):
        return pnums[x] > 0 or squash(x) in stream
    allnums = [x for r in rows for t, _ in r for x in nums(norm(t))]
    if source == SOURCE_SPOTTING and allnums and sum(map(found, allnums)) < .5 * len(allnums):
        source, lines = SOURCE_NONE, []    # the spotting pass did not read this region (e.g. a rotated table)
    checked = source != SOURCE_NONE
    digital = source == SOURCE_PDF
    ncols = max((sum(c for _, c in r) for r in rows), default=0)
    notation = collections.defaultdict(set)   # how the same letters are written elsewhere in the table
    for r in rows:
        for txt, _ in r:
            for t in symtoks(norm(txt)):
                notation[skel(t)].add(bool(marks(t)))
    out = {}
    for ri, r in enumerate(rows):
        filled = [t for t, _ in r if t.strip()]
        for ci, (txt, span) in enumerate(r):
            n = norm(txt)
            if not n:
                continue
            verdict, why, fix = ('keep' if checked else 'unverified'), [], None
            missing = [x for x in nums(n) if not found(x)] if checked else []
            if missing:
                verdict = 'check'
                why.append('figure not in the ' + ('PDF text' if digital else 'spotting reading') + ': ' + ' '.join(missing))
            for t in (symtoks(n) if checked else []):
                st = squash(t)
                if st and st not in stream:
                    best = max(ptoks, key=lambda u, t=t: difflib.SequenceMatcher(a=plain(t), b=plain(u)).ratio(), default='')
                    s = difflib.SequenceMatcher(a=plain(t), b=plain(best)).ratio() if best else 0
                    verdict = 'check'
                    why.append(f'other letters: {t} / {best}' if s >= .6 else f'no match: {t}')
                    continue
                if not digital:
                    continue
                same = [u for u in ptoks if skel(u) == skel(t) or plain(u) == plain(t)]
                if accents(t) and same and all(accents(u) and accents(u) != accents(t) for u in same):
                    verdict = 'check'
                    why.append(f'other accent: {t} / {same[0]}')
                    continue
                if not same or t in same:
                    continue
                pos = [u for u in same if _latin_pos_fix(t, u)]
                if pos and verdict != 'check':
                    verdict = 'fix'
                    why.append(f'sub- or superscript in the PDF: {t} → {pos[0]}')
                    fix = fix or (t, pos[0])   # the first, as the measured run applied it
                elif any(skel(u) == skel(t) for u in same) and all(marks(u) != marks(t) for u in same if skel(u) == skel(t)):
                    verdict = 'check'
                    why.append(f'other position: {t} / ' + next(u for u in same if skel(u) == skel(t)))
            for t in symtoks(n):
                if len(notation[skel(t)]) == 2 and not marks(t) and verdict == 'keep' and not digital:
                    verdict = 'check'
                    why.append(f'notation not the same in the table: {t}')
            if (ri == 0 and len(filled) == 1 and span >= max(2, ncols // 2) and len(rows) > 2 and len(squash(n)) >= 25
                    and any(squash(n)[:40] in squash(c) for c in captions)):
                verdict = 'check'
                why.append('first row is one wide cell: maybe the caption read as a row')
            if ri > 0 and len(filled) == 1 and len(rows[ri - 1]) > 1 and len(r) > 1 and re.match(r'[_a-z]', txt.strip()):
                verdict = 'check'
                why.append('a row of one cell that goes on from another: maybe a label split in two')
            out[(ri, ci)] = dict(verdict=verdict, reason='; '.join(why), fix=fix)
    return source, out
