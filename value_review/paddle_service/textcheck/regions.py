"""The small regions that Jev is asked about (107, BR-D11): for each difference that marks a block, a crop of the page with
the word around it, Paddle's text of that crop, and the text each other reading would give.

Ported from the frozen S10 detector (kdd3/textos.py and the part of kdd3/jev_regiones.py that S10 uses). Boxes are in
pixels at 200 DPI.
"""
import re
from typing import NamedTuple

import numpy as np

from . import check as base
from .compare import DOT_ABOVE, compare, prepare

LINE, FRAGMENT, WORD, PHRASE, NEAR, LETTER = 'line', 'fragment', 'word', 'phrase', 'near', 'letter'
SIZES = (LINE, FRAGMENT, WORD, PHRASE, NEAR, LETTER)
SURE = .95   # Jev's score from which it is sure
ASKED = (WORD, PHRASE, FRAGMENT, LINE)   # the first size that has a crop and a score is the one used
COMMANDS = {v: k for k, v in base.GREEK.items() if len(v) == 1 and 'Α' <= v <= 'ω'}
PLAIN = {'\ufffd': '', '\ufffc': '', '′': "'", '∗': '*', '＿': r'\_', '＾': r'\^', '~': r'$\sim$'}
VISIBLE = re.compile(r'[^\s$\\{}^_]')


class Question(NamedTuple):
    """One text to compare with one crop."""
    page: int
    box: tuple
    text: str


class Site(NamedTuple):
    """One difference. ``sizes``: [(question of Paddle's text, [(readers, question)])], in the order they are tried.
    ``lines``: when the difference takes several lines, one question for each; ``sizes`` is then empty."""
    sizes: list
    lines: list


def ribbon(text, **how):
    """``(characters with their state, in reading order; the place in them of each folded letter)``."""
    characters, at = [], []
    for c, state in base.chars_states(prepare(text, **how)):
        same = base.LOOK.get(c, c)
        if not (same.isspace() or same in base.IGN):
            at.append(len(characters))
        characters.append((c, state))
    return characters, at


def _dotted(t):
    return re.sub('([^\\W\\d_])' + DOT_ABOVE, lambda m: r'\dot{' + COMMANDS.get(m.group(1), m.group(1)) + '}', t)


def shown(characters):
    """A piece of ribbon as the text sent to Jev, with the same rules for every reading."""
    out, i = [], 0
    q = [(PLAIN.get(c, c), s) for c, s in characters]
    while i < len(q):
        state, j = q[i][1], i
        while j < len(q) and q[j][1] == state:
            j += 1
        t, i = ''.join(c for c, _ in q[i:j]), j
        if state == 'n':
            t = re.sub('[^\\W\\d_]' + DOT_ABOVE, lambda m: '$' + _dotted(m.group()) + '$', t)
            whole = '$' in t
            t = ''.join('$' + COMMANDS[c] + '$' if c in COMMANDS and not whole else c for c in t)
        else:
            t = re.sub('(\\\\dot\\{\\w\\}|.)', lambda m: COMMANDS[m.group()] + ' ' if m.group() in COMMANDS else m.group(), _dotted(t))
            t = f"${'^' if state == 'p' else '_'}{{{t.strip()}}}$"
        out.append(t)
    t = re.sub(r'\s+', ' ', ''.join(out)).strip()
    t = re.sub(r'(?<![A-Za-z])cong(?![A-Za-z])', lambda m: r'$\cong$', t)
    t = re.sub(r'\\_\s?([^\W_](?:,[^\W_](?![^\W_]))*)', lambda m: '$_{' + m.group(1) + '}$', t)
    out, math = [], False   # stray braces outside $…$
    for c in t:
        if c == '$':
            math = not math
        if math or c not in '{}':
            out.append(c)
    return ''.join(out)


def _printed_lines(at, n, spaced):
    """The printed line of each folded letter, None when unknown."""
    first, line, before = [None] * n, 0, None
    for i in sorted(at):
        x0, y0, _, y1 = at[i]
        y = (y0 + y1) / 2
        if before is not None and (x0 < before[0] - 40 or y > before[1] + 22):
            line += 1
        first[i] = line
        before = (x0, y)
    known = [i for i in range(n) if first[i] is not None]
    out = list(first)
    for i in range(n if known else 0):
        if first[i] is not None:
            continue
        p = int(np.searchsorted(known, i))
        a, b = known[p - 1] if p else None, known[p] if p < len(known) else None
        if a is not None and b is not None and first[a] == first[b]:
            out[i] = first[a]
            continue
        with_a = a is not None and not any(spaced[a + 1:i + 1])   # only the line of its own word
        with_b = b is not None and not any(spaced[i + 1:b + 1])
        out[i] = first[a] if with_a and not with_b else first[b] if with_b and not with_a else None
    return out


class Text:
    """Paddle's text of a block with the place of its letters on the page."""
    def __init__(self, part, page, at):
        self.at, self.page, self.number = at, page, part.page
        self.chars, self.pos = ribbon(part.paddle)
        self.n = len(self.pos)
        self.spaced = self._spaces()
        self.line = _printed_lines(at, self.n, self.spaced)
        high = np.median([g[3] - g[1] for g in at.values()]) if at else 0
        missing = [i for i in range(1, self.n) if self._space_missing(i, high)]
        for i in reversed(missing):   # a printed space that Paddle's text does not have
            self.chars.insert(self.pos[i], (' ', 'n'))
            self.pos = self.pos[:i] + [x + 1 for x in self.pos[i:]]
        self.spaced = self._spaces()

    def _spaces(self):
        return [i > 0 and any(c.isspace() for c, _ in self.chars[self.pos[i - 1] + 1:self.pos[i]]) for i in range(self.n)]

    def _space_missing(self, i, high):
        at = self.at
        return (not self.spaced[i] and i in at and i - 1 in at and self.line[i] == self.line[i - 1]
                and self.pos[i] - self.pos[i - 1] == 1 and at[i][0] - at[i - 1][2] > .45 * high
                and self.chars[self.pos[i]][0].isalnum() and self.chars[self.pos[i - 1]][0].isalnum()
                and self._blank(at[i - 1], at[i]))

    def _blank(self, a, b):
        c = self.page.parts()
        return not ((c[:, 0] >= a[2] - 1) & (c[:, 2] <= b[0] + 1) & (c[:, 1] < a[3]) & (c[:, 3] > a[1]) & (c[:, 4] > 8)).any()

    def span(self, i1, i2, size):
        """The folded letters [r1, r2) of the region of this size around a difference; None when it is not on one line."""
        c1, c2 = (i1, i2) if i2 > i1 else (max(0, i1 - 1), min(self.n, i1 + 1))
        c2 = max(c2, c1 + 1)
        if c1 >= self.n:
            return None
        lines = {x for x in self.line[c1:c2] if x is not None}
        if len(lines) != 1:
            if i2 > i1 or not lines or self.line[c1] is None:
                return None
            lines, c2 = {self.line[c1]}, c1 + 1
        line = lines.pop()

        def here(i):
            return 0 <= i < self.n and self.line[i] == line

        def gap(i):
            return 0 < i < self.n and self.spaced[i]

        def to_words(a, b):
            while here(a - 1) and not gap(a):
                a -= 1
            while here(b) and not gap(b):
                b += 1
            return a, b
        a, b = c1, c2
        if size == LINE:
            while here(a - 1):
                a -= 1
            while here(b):
                b += 1
        elif size in (NEAR, FRAGMENT):
            for _ in range(2 if size == NEAR else 12):
                a -= here(a - 1)
                b += here(b)
            if size == FRAGMENT:
                a, b = to_words(a, b)
        elif size in (WORD, PHRASE):
            a, b = to_words(a, b)
            if size == PHRASE:
                if here(a - 1):
                    a, _ = to_words(a - 1, b)
                if here(b):
                    _, b = to_words(a, b + 1)
        return a, b

    def _unfolded(self, i):
        """How many characters that are not compared are printed between letters i-1 and i: (next to i-1, apart, next to i)."""
        a = self.pos[i - 1] + 1 if i else 0
        b = self.pos[i] if i < self.n else len(self.chars)
        words = ''.join(' ' if c.isspace() else c for c, _ in self.chars[a:b]).split(' ')
        if len(words) == 1:
            return len(words[0]), 0, len(words[0])
        return len(words[0]), sum(map(len, words[1:-1])), len(words[-1])

    def _ink_outside(self, i, right):
        """Ink next to this edge that the region's text leaves out. ``right``: i is the right edge."""
        a, m, b = self._unfolded(i)
        if not (m or (b if right else a)):
            return False
        end = self.pos[i] if i < self.n else len(self.chars)
        return not (a == b and m == 0 and a > 0 and self.pos[i - 1] + 1 + a == end)

    def box(self, r1, r2):
        """The box of a region: halfway to the neighbours, and as high as the ink of its line. None when it is not sure."""
        at = self.at
        line = [i for i in at if self.line[i] == self.line[r1]]
        inside = [i for i in line if r1 <= i < r2]
        left = max((i for i in line if i < r1), default=None)
        right = min((i for i in line if i >= r2), default=None)
        if not inside and left is not None and right is not None and left == r1 - 1 and right == r2 and at[right][0] - at[left][2] > 5:
            if r2 - r1 > 4 or self._ink_outside(r1, False) or self._ink_outside(r2, True):
                return None
            return (at[left][2] + 2, min(at[left][1], at[right][1]) - 3, at[right][0] - 2, max(at[left][3], at[right][3]) + 3)
        if len(inside) < max(1, .5 * (r2 - r1)):
            return None
        x0, x1 = min(at[i][0] for i in inside), max(at[i][2] for i in inside)
        high = np.median([at[i][3] - at[i][1] for i in line])
        y0 = min(np.percentile([at[i][1] for i in line], 5), min(at[i][1] for i in inside)) - 3
        y1 = max(np.percentile([at[i][3] for i in line], 95), max(at[i][3] for i in inside)) + 3
        more_left = min(12, max(1, (x0 - at[left][2]) / 2)) if left is not None else 6
        more_right = min(12, max(1, (at[right][0] - x1) / 2)) if right is not None else 6
        first, last = min(inside), max(inside)
        ink = self.page.parts()
        ink = ink[(ink[:, 3] > y0 + 3) & (ink[:, 1] < y1 - 3) & (ink[:, 3] - ink[:, 1] < 2.5 * high) & (ink[:, 4] > 2)]

        def to_left(count):
            return self._follow(ink, high, x0, at[left][2] if left is not None else x0 - 9e3, count, False) + 2

        def to_right(count):
            return self._follow(ink, high, x1, at[right][0] if right is not None else x1 + 9e3, count, True) + 2
        if first > r1:
            if left is not None and left < r1 - 1:
                return None
            more_left = to_left(first - r1)
            if more_left < 3:
                return None
        elif self._unfolded(r1)[2]:
            more_left = to_left(self._unfolded(r1)[2])
        elif left is None or left < r1 - 1 or self._ink_outside(r1, False):
            more_left = 2
        if last < r2 - 1:
            if right is not None and right > r2:
                return None
            more_right = to_right(r2 - 1 - last)
            if more_right < 3:
                return None
        elif self._unfolded(r2)[0]:
            more_right = to_right(self._unfolded(r2)[0])
        elif right is None or right > r2 or self._ink_outside(r2, True):
            more_right = 2
        wide, n = x1 + more_right - x0 + more_left, r2 - r1
        if y1 - y0 < 6 * high and (n < 4 or .22 * high * n < wide < 1.9 * high * n):
            return x0 - more_left, y0, x1 + more_right, y1
        return None

    @staticmethod
    def _follow(ink, high, x, limit, count, right):
        """How far the ink of ``count`` letters without a place goes from x, up to the neighbour."""
        if right:
            spans = sorted((c[0], c[2]) for c in ink if c[0] >= x - 1)
        else:
            spans = sorted((-c[2], -c[0]) for c in ink if c[2] <= x + 1)
            x, limit = -x, -limit
        end = x
        for a, b in spans:
            if b > limit or a - end > 1.1 * high or end - x > count * 1.1 * high:
                break
            end = max(end, b)
        return end - x

    def text(self, r1, r2, i1=None, i2=None, other=None):
        """Paddle's text of a region; with ``other``, the ribbon that takes the place of the folded letters [i1, i2)."""
        chars, pos = self.chars, self.pos
        p, f = pos[r1], pos[r2 - 1] + 1
        while f < len(chars) and (r2 >= self.n or f < pos[r2]) and not chars[f][0].isspace():   # closing quotes and dashes
            f += 1
        while p > 0 and (r1 == 0 or p - 1 > pos[r1 - 1]) and not chars[p - 1][0].isspace():
            p -= 1
        if other is None:
            return shown(chars[p:f])
        if i2 > i1:
            c1, c2 = pos[i1], pos[i2 - 1] + 1
        else:
            c1 = c2 = pos[i1] if i1 < self.n else len(chars)
        c1, c2 = max(p, min(c1, f)), max(p, min(c2, f))
        return shown(chars[p:c1] + other + chars[c2:f])


def _piece(characters, at, e):
    return characters[at[e.j1]:at[e.j2 - 1] + 1] if e.j2 > e.j1 else []


def _alternatives(part, i1, i2, readings):
    """{reader: (i1, i2, ribbon)}: what each reading has in the place of Paddle's letters [i1, i2)."""
    out, paddle = {}, prepare(part.paddle)
    for name, (text, how) in readings.items():
        events, _, _ = compare(paddle, prepare(text, **how), 'A')
        near = [e for e in events if e.exempt is None and e.i1 <= i2 and e.i2 >= i1
                and (e.i1 < i2 or e.i2 > i1 or i1 == i2 or e.i1 == e.i2) and e.j2 - e.j1 <= 12 and e.i2 - e.i1 <= 12]
        if near:
            e = min(near, key=lambda e: abs(e.i1 - i1) + abs(e.i2 - i2))
            out[name] = (e.i1, e.i2, _piece(*ribbon(text, **how), e))
    return out


def site(text, part, event, own, readings):
    """The questions about one difference. ``own``: the ribbon of the reading that gave the difference; ``readings``:
    {reader: (text, how to prepare it)} of every reading at hand."""
    others = {'own': (event.i1, event.i2, own), **_alternatives(part, event.i1, event.i2, readings)}
    sizes, placed = {}, False
    for size in SIZES:
        span = text.span(event.i1, event.i2, size)
        box = text.box(*span) if span else None
        if not box:
            continue
        placed = True
        if size not in ASKED:
            continue
        box = tuple(round(float(v), 1) for v in box)
        paddle, same = text.text(*span), {}
        for name, (a, b, piece) in others.items():
            t = text.text(*span, a, b, piece)
            if t != paddle:
                same.setdefault(t, []).append(name)
        if VISIBLE.search(paddle):
            sizes[size] = (Question(text.number, box, paddle),
                           [(tuple(names), Question(text.number, box, t)) for t, names in same.items() if VISIBLE.search(t)])
    lines = []
    if not placed and event.i2 > event.i1:   # a difference over several lines: every line that it touches
        for line in sorted({x for x in text.line[event.i1:event.i2] if x is not None}):
            letters = [i for i in range(text.n) if text.line[i] == line]
            span = (letters[0], letters[-1] + 1)
            box = text.box(*span)
            t = text.text(*span) if box else ''
            if VISIBLE.search(t):
                lines.append(Question(text.number, tuple(round(float(v), 1) for v in box), t))
    return Site([sizes[s] for s in ASKED if s in sizes], lines)


def own_piece(text, how, event):
    """The ribbon of a difference in the reading that gave it."""
    return _piece(*ribbon(text, **how), event)


def silences(sites):
    """Whether Jev is sure of Paddle's text in every difference and prefers no other reading. A generator: it yields lists
    of questions, is sent their scores (None: no score), and returns the answer. A block with a difference that has no
    region cannot be silenced, and nothing is asked."""
    if not sites or not all(s.sizes or s.lines for s in sites):
        return False
    for s in sites:
        for mine, others in s.sizes:
            sure, = yield [mine]
            if sure is None:
                continue   # no score for this crop: the next size
            if sure < SURE:
                return False
            for _, question in others:
                score, = yield [question]
                if score is not None and score > sure:
                    return False
            break
        else:
            scores = yield s.lines or []
            if not scores or None in scores or min(scores) < SURE:
                return False
    return True

