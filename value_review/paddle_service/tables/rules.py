"""Step 2 of the table check (BR-D03): rules of tensile-test tables that flag a cell. Only the five that gave no false
alarm in the 51 correct tables are here; R2, R3, R5 and R6 were measured and left out (107).

Each rule gives the set of anchors (row, col) it flags.
"""
import re

from .text import marks, norm, skel, squash, symtoks

RULES = ('R1', 'R4', 'R7', 'R8', 'R9')
NUMBER = re.compile(r'^\s*([-+]?\d+(?:\.\d+)?)\s*(?:±\s*\d+(?:\.\d+)?)?\s*$')
STAT = {'min': 0, 'minimum': 0, '0.25': 1, '25%': 1, 'q1': 1, '0.50': 2, '0.5': 2, '50%': 2, 'median': 2, '0.75': 3,
        '75%': 3, 'q3': 3, 'max': 4, 'maximum': 4}
KINDS = [('uts', r'\buts\b|ultimate|tensile strength|\brm\b|r_\{m\}'),
         ('ys', r'\bys\b|yield|\brp|r_\{p|σ_\{y|\bσy\b|proof'),
         ('elong', r'elong|\ba_\{g\}|\ba_\{gt\}|^a,?\s*%|\ba\s*\(%\)|e_\{f\}|e_\{u\}'),
         ('z', r'^z\b|reduction of area|\bra\b'),
         ('r', r'^r\b|^r_\{|r-value|lankford'),
         ('E', r'modulus|young|\be\b.*gpa')]
RANGE = {'elong': (0, 100), 'z': (0, 100), 'uts': (1, 3000), 'ys': (1, 3000), 'r': (.1, 5), 'E': (1, 500)}


def number(t):
    m = NUMBER.match(norm(t or '').replace('$', ''))
    return float(m.group(1)) if m else None


class Table:
    """Paddle's grid with some cells' texts replaced and some rows removed."""

    def __init__(self, grid, texts=None, removed=(), page=None):
        self.P, self.texts, self.removed, self.page = grid, texts or {}, set(removed), page

    def text(self, k):
        return None if k[0] in self.removed else self.texts.get(k, self.P['anchors'][k]['texto'])

    def at(self, r, c):
        k = self.P['g'].get((r, c))
        return (k, self.text(k)) if k else (None, None)

    def header_rows(self):
        h = 0
        for r in range(self.P['nr']):
            vals = [t for c in range(self.P['nc']) for _, t in [self.at(r, c)] if t and t.strip()]
            if vals and sum(number(v) is not None for v in vals) >= .5 * len(vals):
                break
            h += 1
        return h

    def column_head(self, c, h):
        return ' '.join(norm(t) for r in range(h) for _, t in [self.at(r, c)] if t).lower()


def paper_context(texts_by_page, pdf_text):
    """What R7 and R8 look in: the skeletons of every symbol and word of the paper's text outside tables and of the
    PDF's text layer, and the paragraphs of each page (for footnotes). `texts_by_page` is {page: [text, …]}."""
    texts = [t for ts in texts_by_page.values() for t in ts] + list(pdf_text)
    known = {skel(t) for x in texts for t in symtoks(norm(x))} | {w for x in texts for w in re.findall(r'[A-Za-z0-9]+', x)}
    return dict(known=known, notes={p: [t for t in ts if t.strip()] for p, ts in texts_by_page.items()})


def flags(tb, paper):
    P, h = tb.P, tb.header_rows()
    nc, nr = P['nc'], P['nr']
    F = {r: set() for r in RULES}
    data = [r for r in range(h, nr) if r not in tb.removed]
    kinds = {}
    for c in range(nc):
        head = tb.column_head(c, h)
        for name, rx in KINDS:
            if re.search(rx, head):
                kinds[c] = name
                break
    # R1 · statistics rows in order: Min ≤ quartiles ≤ Max
    label = {r: STAT.get(norm(tb.at(r, 0)[1] or '').strip().lower().rstrip(':')) for r in data}
    groups, cur = [], []
    for r in data:
        if label[r] is not None:
            cur.append(r)
        else:
            if len(cur) >= 3:
                groups.append(cur)
            cur = []
    if len(cur) >= 3:
        groups.append(cur)
    for g in groups:
        for c in range(1, nc):
            vs = [(label[r], *tb.at(r, c)) for r in g]
            vs = [(lab, k, number(t)) for lab, k, t in vs if k and number(t) is not None]
            for l1, k1, v1 in vs:
                for l2, k2, v2 in vs:
                    if l1 < l2 and v1 > v2:
                        F['R1'] |= {k1, k2}
    # R4 · physical ranges of the column's quantity
    for c, kind in kinds.items():
        lo, hi = RANGE[kind]
        for r in data:
            k, t = tb.at(r, c)
            if k and number(t) is not None and not lo <= number(t) <= hi:
                F['R4'].add(k)
    # R7 · a header symbol with a sub- or superscript appears in the paper's text
    for r in range(h):
        for c in range(nc):
            k, t = tb.at(r, c)
            if not k or not t:
                continue
            for tok in symtoks(norm(t)):
                if marks(tok) and re.search(r'[A-Za-z]', skel(tok)) and skel(tok) not in paper['known']:
                    F['R7'].add(k)
    # R8 · a footnote mark has its note, below the table or in a row of it
    for k in P['anchors']:
        t = norm(tb.text(k) or '')
        m = re.search(r'(?:\^\{([*∗†a-d])\}|([*∗†]))\s*$', t)
        if m:
            mk = (m.group(1) or m.group(2)).replace('∗', '*')
            notes = [norm(x).lstrip('$ ^{').replace('∗', '*') for x in paper['notes'].get(tb.page, []) if x]
            rows = [norm(tb.text(q) or '').lstrip('$ ^{').replace('∗', '*') for q in P['anchors'] if q != k]
            if not any(n.startswith(mk) for n in notes + rows):
                F['R8'].add(k)
    # R9 · the first row is not one wide caption cell
    if nr > 2:
        filled = [(k, t) for c in range(nc) for k, t in [tb.at(0, c)] if t and t.strip()]
        if len({k for k, _ in filled}) == 1:
            k = filled[0][0]
            a = P['anchors'][k]
            if a['cs'] >= max(2, nc // 2) and len(squash(norm(filled[0][1]))) >= 25:
                F['R9'].add(k)
    return F


def flagged(tb, paper):
    return set().union(*flags(tb, paper).values())
