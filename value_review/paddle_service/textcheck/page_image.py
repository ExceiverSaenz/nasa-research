"""What the printed page says about Paddle's characters (107, BR-D11): where each one is, and a minus sign printed before a
figure that Paddle did not write.

Ported from the frozen S10 detector (kdd3/regiones.py and kdd3/geometria.py). The PDF's text only places the characters;
on a scan the spotting line boxes and an alignment of ink with letters do. Boxes are in pixels at 200 DPI.
"""
import functools

import cv2
import fitz
import numpy as np

from .compare import fold, folded, locate, opcodes, prepare

DPI = 200
WORST_FIT = .45                                # an alignment that costs more per letter is not used
STROKE_WIDE, STROKE_THIN, STROKE_GAP = .22, .28, .75   # a minus sign, in heights of the figure after it
SMALL = set('aceimnorsuvwxzεσαμκνπτυωι')
DEEP = set('gjpqyβγμηρφψχςξζ,;()[]{}|/§Q')


class Pages:
    """The pages of a PyMuPDF document, numbered from 1. Only the last few images are kept in memory."""
    def __init__(self, doc, keep=4):
        self._doc = doc
        self.at = functools.lru_cache(maxsize=keep)(self._render)

    def __getitem__(self, number):
        return Page(self, number)

    def _render(self, number, dpi):
        """The grey image and its connected components: x0, y0, x1, y1, area, label."""
        p = self._doc[number - 1].get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        grey = np.frombuffer(p.samples, np.uint8).reshape(p.height, p.stride)[:, :p.width].copy()
        limit = min(200, max(110, cv2.threshold(grey, 0, 255, cv2.THRESH_OTSU)[0] + 25))
        _, labels, st, _ = cv2.connectedComponentsWithStats((grey < limit).astype(np.uint8), connectivity=8)
        parts = np.column_stack([st[:, 0], st[:, 1], st[:, 0] + st[:, 2], st[:, 1] + st[:, 3], st[:, 4], np.arange(len(st))])
        return grey, parts[1:], labels


class Page:
    def __init__(self, pages, number):
        self._pages, self.number = pages, number

    def _at(self, dpi):
        return self._pages.at(self.number, dpi)

    def grey(self, dpi=DPI):
        return self._at(dpi)[0]

    def parts(self, dpi=DPI):
        return self._at(dpi)[1]

    def crop(self, box, dpi=300):
        """The image of a box given in pixels at 200 DPI, without the ink of the lines above and below."""
        grey, parts, labels = self._at(dpi)
        H, W = grey.shape
        h, w = H / dpi * DPI, W / dpi * DPI
        x0, y0, x1, y1 = (int(round(v * s)) for v, s in zip((box[0] / w, box[1] / h, box[2] / w, box[3] / h), (W, H, W, H), strict=True))
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        out = grey[y0:y1, x0:x1].copy()
        k = parts[(parts[:, 0] < x1) & (parts[:, 2] > x0) & (parts[:, 1] < y1) & (parts[:, 3] > y0)]
        inside = np.minimum(k[:, 3], y1) - np.maximum(k[:, 1], y0)
        others = k[(inside < .5 * (k[:, 3] - k[:, 1])) & ((k[:, 1] < y0) | (k[:, 3] > y1))]
        out[np.isin(labels[y0:y1, x0:x1], others[:, 5])] = 255
        return out


@functools.lru_cache(maxsize=None)
def _advance(c):
    return (fitz.get_text_length(c, 'tiro', 1) or .5) if ord(c) < 256 else .5


def _shape(c):
    """x: a small letter; d: one that goes below the line; H: as tall as a capital; ?: unknown."""
    if c in SMALL:
        return 'x'
    if c in DEEP:
        return 'd'
    return 'H' if c.isdigit() or c.isupper() or c in 'bdfhklt' else '?'


def _clusters(parts):
    """The components stacked over each other (i, j, =, accents) joined into glyphs: [x0, y0, x1, y1]."""
    out = []
    for q in parts[np.argsort(parts[:, 0])].tolist():   # plain numbers: much faster than NumPy's one by one
        if out and min(out[-1][2], q[2]) - max(out[-1][0], q[0]) >= .6 * min(out[-1][2] - out[-1][0], q[2] - q[0]):
            z = out[-1]
            z[:] = [min(z[0], q[0]), min(z[1], q[1]), max(z[2], q[2]), max(z[3], q[3])]
        else:
            out.append(list(q[:4]))
    return out


def _align(glyphs, letters, em):
    """``({letter: glyph}, cost per letter)`` of the ink of one line and its letters; ``em``: pixels per em."""
    n, m = len(glyphs), len(letters)
    w = [_advance(c) * em for c in letters]
    wide, tall = [g[2] - g[0] for g in glyphs], [g[3] - g[1] for g in glyphs]
    far = max(3, .55 * em)   # a width this far from the letter's costs the most

    # what each step costs, worked out before the search because the search asks for them many times
    joined = [[(b, .25 * (b - 1), .95 * sum(w[j:j + b])) for b in (2, 3, 4) if j + b <= m] for j in range(m)]
    low = [t < .3 * em for t in tall]
    alone = [.35 if x < .45 * em and flat else .9 for x, flat in zip(wide, low, strict=True)]
    pairs = [glyphs[i + 1][2] - glyphs[i][0] for i in range(n - 1)]
    one, half = [.88 * x for x in w], [.9 * x for x in w]
    solid = [c.isalnum() for c in letters]

    cost = [[1e9] * (m + 5) for _ in range(n + 3)]
    back = [[None] * (m + 5) for _ in range(n + 3)]
    cost[0][0] = 0
    band = 14 + abs(n - m)
    for i in range(n + 1):
        middle = i * m // max(1, n)
        here, below, second = cost[i], cost[i + 1], cost[i + 2]
        for j in range(max(0, middle - band), min(m, middle + band) + 1):
            now = here[j]
            if now >= 1e9:
                continue
            if i < n:
                c = now + alone[i]
                if c < below[j]:
                    below[j], back[i + 1][j] = c, (1, 0)
                if j < m:
                    x = wide[i]
                    c = now + (min(1, abs(x - one[j]) / far) + (.7 if low[i] and solid[j] else 0))
                    if c < below[j + 1]:
                        below[j + 1], back[i + 1][j + 1] = c, (1, 1)
                    for b, more, width in joined[j]:
                        c = now + (more + min(1, abs(x - width) / far))
                        if c < below[j + b]:
                            below[j + b], back[i + 1][j + b] = c, (1, b)
                    if i + 1 < n:
                        c = now + (.4 + min(1, abs(pairs[i] - half[j]) / far))
                        if c < second[j + 1]:
                            second[j + 1], back[i + 2][j + 1] = c, (2, 1)
            if j < m:
                c = now + .9
                if c < here[j + 1]:
                    here[j + 1], back[i][j + 1] = c, (0, 1)
    if cost[n][m] >= 1e9:
        return {}, 9
    out, i, j = {}, n, m
    while (i, j) != (0, 0):
        a, b = back[i][j]
        i, j = i - a, j - b
        if a == b == 1:
            out[j] = i
    return out, cost[n][m] / max(1, m)


def _places_from_pdf(part, a, page):
    grey, c = page.grey(), page.parts()
    H, W = grey.shape
    s = folded(part.pdf, source=True)
    places = locate(s, part.chars)
    ops = [('equal', 0, len(a), 0, len(s))] if a == s else opcodes(a, s)
    x0, y0, x1, y1 = part.box
    k = c[(c[:, 2] > x0 * W - 6) & (c[:, 0] < x1 * W + 6) & (c[:, 3] > y0 * H - 6) & (c[:, 1] < y1 * H + 6)]
    at, points = [], []
    for tag, i1, i2, j1, _ in ops:
        for t in range(i2 - i1 if tag == 'equal' else 0):
            if places[j1 + t]:
                at.append(i1 + t)
                points.append(places[j1 + t])
    if not len(k) or not at:
        return {}
    k = k[k[:, 3] - k[:, 1] >= 5]
    out = {}
    for z in range(0, len(at), 500):   # many letters at a time, each against every component of the block
        px, py = (np.array(points[z:z + 500]) * (W, H)).T[:, :, None]
        near = (k[:, 0] >= px - 3) & (k[:, 0] <= px + 7) & (k[:, 1] <= py + 7) & (k[:, 3] >= py - 7)
        off = np.where(near, abs(k[:, 0] - px) + .5 * abs((k[:, 1] + k[:, 3]) / 2 - py), np.inf)
        if len(k):
            best = off.argmin(axis=1)
            for i, row, found in zip(at[z:z + 500], k[best, :4].tolist(), near.any(axis=1), strict=True):
                if found:
                    out[i] = tuple(row)
    return out


def _places_from_lines(part, a, page):
    grey, c = page.grey(), page.parts()
    H, W = grey.shape
    lines = [(b, folded(t)) for b, t in part.lines]
    t = ''.join(x for _, x in lines)
    out = {}
    if not t:
        return out
    at = {}
    for _, i1, i2, j1, j2 in ([('equal', 0, len(a), 0, len(t))] if a == t else opcodes(a, t)):
        for r in range(i1, i2):
            at[r] = j1 + (r - i1) * (j2 - j1) // max(1, i2 - i1)
    middle = (c[:, 1] + c[:, 3]) / 2   # only the ink around these lines, or a page full of specks costs too much
    c = c[(c[:, 4] >= 3) & (middle > min(b[1] for b, _ in lines) * H - 1) & (middle < max(b[3] for b, _ in lines) * H + 1)]
    middles = (c[:, 1] + c[:, 3]) / 2
    done = 0
    for b, x in lines:
        here = [r for r in range(len(a)) if done <= at[r] < done + len(x)]
        done += len(x)
        if len(here) < 4:
            continue
        x0, y0, x1, y1 = b[0] * W, b[1] * H, b[2] * W, b[3] * H
        k = c[(c[:, 0] > x0 - 8) & (c[:, 2] < x1 + 8) & (middles > y0 - 1) & (middles < y1 + 1) & (c[:, 3] - c[:, 1] < 1.6 * (y1 - y0))]
        if len(k) < 4:
            continue
        glyphs = _clusters(k)
        em = np.median([z[3] - z[1] for z in glyphs if z[3] - z[1] > 5] or [12]) / .55
        match, cost = _align(glyphs, ''.join(a[r] for r in here), em)
        if cost <= WORST_FIT:
            for r, z in match.items():
                out[here[r]] = tuple(glyphs[z])
    return out


def places(part, page):
    """{position in Paddle's folded letters: (x0, y0, x1, y1)} of the letters found on the page. Kept in the block, which
    forgets them when its lines change (``facts.give``)."""
    if part.places is None:
        part.places = _find_places(part, folded(part.paddle), page)
    return part.places


def _find_places(part, a, page):
    return _places_from_pdf(part, a, page) if part.source == 'A' else _places_from_lines(part, a, page)


def _line_height(i, at, a):
    """The height of a capital in the line around a letter, or None when too few letters are known."""
    y = (at[i][1] + at[i][3]) / 2
    near = [j for j in range(i - 14, i + 15) if j in at and j != i and abs((at[j][1] + at[j][3]) / 2 - y) < 14 and _shape(a[j]) in 'xH']
    return np.median([(at[j][3] - at[j][1]) / (1 if _shape(a[j]) == 'H' else .69) for j in near]) if len(near) >= 5 else None


def lost_minus(part, page, at):
    """A short stroke is printed before a figure, and Paddle has no dash there."""
    a, _, dropped = fold(prepare(part.paddle))
    H, W = page.grey().shape
    x0, y0, x1, y1 = part.box
    c = page.parts()
    c = c[(c[:, 2] > x0 * W - 20) & (c[:, 0] < x1 * W + 20) & (c[:, 3] > y0 * H - 20) & (c[:, 1] < y1 * H + 20)]
    for i, (x0, y0, _, y1) in at.items():
        if not a[i].isdigit() or any('-' in dropped[j] for j in (i - 1, i, i + 1) if j in dropped) or i and a[i - 1] in '=≈±÷<>≤≥+~_∼':
            continue
        line = _line_height(i, at, a)
        if line is None or line < 9:
            continue
        h = y1 - y0
        near = c[(c[:, 2] <= x0 + 1) & (c[:, 2] >= x0 - STROKE_GAP * h - 1) & (c[:, 1] > y0 + .2 * h) & (c[:, 3] < y1 - .12 * h)]
        for z in near:
            wide, thin = z[2] - z[0], z[3] - z[1]
            if not (max(4, STROKE_WIDE * h) <= wide < 1.7 * h and thin <= max(2, STROKE_THIN * h) and wide >= 2 * thin and z[4] >= .6 * wide * thin):
                continue
            over = c[(c[:, 0] < z[2]) & (c[:, 2] > z[0]) & (c[:, 1] < y1 + 3) & (c[:, 3] > y0 - 3) & (c[:, 5] != z[5])]
            middle = (c[:, 0] + c[:, 2]) / 2
            between = c[(middle > z[2]) & (middle < x0) & (c[:, 1] < y1) & (c[:, 3] > y0) & (c[:, 3] - c[:, 1] > .5 * h)]
            if not len(over) and not len(between):
                return True
    return False

