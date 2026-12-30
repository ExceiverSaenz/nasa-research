"""The differences between Paddle's text and another reading of the same block (107, BR-D11).

Ported from the frozen S10 detector (kdd2/detector2.py with the switches that S10 uses). Everything that S10 measured is
fixed here: which look-alikes are the same letter, which differences are exempt and which mark the block. A change must be
measured again; see 110-s10-integration-report.md.
"""
import collections
import difflib
import functools
import re
import unicodedata
from typing import NamedTuple

from . import check as base

SETTINGS = base.SETTINGS | {'N_MAYUS': True}   # config_base.json of the second iteration: a change of case is exempt
SAME = {'ɵ': 'θ', '™': 'TM', '℃': '°C', '¼': '1/4', '½': '1/2', '¾': '3/4', 'ŉ': "'n", '•': '·', '\\underline': '', '\\(': '$', '\\)': '$'}
DOT_ABOVE = '\u0307'
PRIMES = set("'’‘′`´")
MATH_LETTERS = re.compile('[\U0001d400-\U0001d7ff]')
BEFORE_A_SIGN = ' ([=<>~≈,;:'
AROUND = 4   # letters on each side that a second reading must share to confirm a symbol the PDF cannot give


class Event(NamedTuple):
    """One difference, in positions of the folded letters: Paddle [i1, i2), the other reading [j1, j2)."""
    rule: str              # LET letters, CIF figures, ACE accents, POS sub- or superscript, MENOS a lost minus sign
    i1: int
    i2: int
    j1: int
    j2: int
    exempt: str | None     # why it does not mark the block
    symbol: bool = False   # only a glyph the PDF cannot give explains it: a second reading may confirm Paddle


def _equivalent(t):
    for a, b in SAME.items():
        t = t.replace(a, b)
    t = MATH_LETTERS.sub(lambda m: unicodedata.normalize('NFKC', m.group()), t)
    return re.sub('˙\\s?([A-Za-z])', lambda m: m.group(1) + DOT_ABOVE, t)


def _index_word(w):
    if '/' in w or w.count('_') > 1 or '@' in w:   # an address, not an index
        return w
    return re.sub(r'(?<=[^\W_])_([^\W_]{1,3})(?![^\W_])', r'$_{\1}$', w)


def _indices(t):
    """A bare underscore between a letter and 1 to 3 characters, outside $…$, is a subscript."""
    return ''.join(x if i % 2 else re.sub(r'\S+', lambda m: _index_word(m.group()), x)
                   for i, x in enumerate(re.split(r'(\$[^$]*\$)', t)))


@functools.lru_cache(maxsize=4096)
def prepare(text, source=False, mineru=False):
    """The common form of a text. ``source``: characters of the PDF; ``mineru``: MinerU's LaTeX, where ~ is a space."""
    if mineru:
        text = text.replace('\\(', '$').replace('\\)', '$').replace('\\leqslant', '≤').replace('\\geqslant', '≥')
        text = re.sub(r'(?<!\\)~', ' ', text.replace('\\mathfrak', '\\mathrm'))
    return base.norm(_indices(_equivalent(text)), SETTINGS, source)


def fold(text):
    """``(letters, states, dropped)`` of a prepared text: the letters compared, the state of each (n, b or p), and what
    was dropped before each position (quotes, dashes with their state, and 'sign' for a dash that can be a minus)."""
    letters, states, dropped = [], [], collections.defaultdict(set)
    before = ' '
    for c, state in base.chars_states(text):
        printed, c = c, base.LOOK.get(c, c)
        if c.isspace():
            before = ' '
            continue
        previous, before = before, printed
        if c in base.IGN:
            here = dropped[len(letters)]
            if printed in base.DASHSET:
                here |= {'-', ('-', state)}
                if previous in BEFORE_A_SIGN:
                    here.add('sign')
            else:
                here.add('"')
            continue
        letters.append(c)
        states.append(state)
    return ''.join(letters), states, dropped


@functools.lru_cache(maxsize=4096)
def opcodes(a, b):
    """The alignment of two folded texts. Kept, because every reading that arrives compares the same texts again."""
    return tuple(base.opcodes(a, b, SETTINGS))


def folded(text, source=False, mineru=False):
    return fold(prepare(text, source, mineru))[0]


def _combining(s):
    return sorted(c for c in unicodedata.normalize('NFD', s) if unicodedata.combining(c))


def _event(op, a, b, dropped_a, dropped_b, kind, accents, confirm):
    tag, i1, i2, j1, j2 = op
    pa, sb = a[i1:i2], b[j1:j2]
    near = (b[j1 - 1:j1] == base.WILD) + (b[j2:j2 + 1] == base.WILD)
    if tag == 'replace' and len(pa) == len(sb) and all(base.base(x) == base.base(y) for x, y in zip(pa, sb, strict=True)):
        rule = 'ACE'
    else:
        rule = 'CIF' if re.search(r'\d', pa + sb) else 'LET'
    exempt, symbol = None, False
    if tag == 'insert' and i1 in (0, len(a)):
        exempt = 'edge'   # text of a neighbour block, not missing in Paddle
    elif base.wild_ok(pa, sb, SETTINGS, near):
        window = a[max(0, i1 - AROUND):i2 + AROUND]
        symbol = True
        exempt = 'confirmed' if any(window in c for c in confirm if c) else None
    elif tag == 'replace' and pa.lower() == sb.lower() and len(pa) >= 3:
        exempt = 'case'
    elif not pa and sb in ('e', '±') and '-' in dropped_a[i1]:
        exempt = 'dash'   # a dash that the PDF stores as e or ±
    elif pa + sb and set(pa + sb) <= PRIMES and (not pa or not sb) and '"' in (dropped_b[j1] if pa else dropped_a[i1]):
        exempt = 'quote'
    elif (rule == 'ACE' or tag == 'replace' and base.base(pa) == base.base(sb)) and _combining(pa) == _combining(sb):
        exempt = 'accent'   # the same accents, stored another way
    if exempt is None and rule == 'ACE' and kind != 'A' and not accents:
        exempt = 'accent in a second reading'
    return Event(rule, i1, i2, j1, j2, exempt, symbol)


def compare(paddle, other, kind, marks=None, accents=False, minus=False, confirm=()):
    """``(events, Paddle's letters, the other's letters)`` of two prepared texts. ``kind`` A: the PDF's characters, else a
    second reading. ``marks``: use the other's sub- and superscripts (by default only the PDF's). ``accents``: a second
    reading's accents count. ``minus``: look for lost minus signs. ``confirm``: folded readings that can confirm Paddle
    where the PDF has a glyph it cannot give."""
    a, states_a, dropped_a = fold(paddle)
    b, states_b, dropped_b = fold(other)
    ops = [('equal', 0, len(a), 0, len(b))] if a == b else opcodes(a, b)
    events = [_event(op, a, b, dropped_a, dropped_b, kind, accents, confirm) for op in ops if op[0] != 'equal']
    same = [(i1 + k, j1 + k) for tag, i1, i2, j1, _ in ops if tag == 'equal' for k in range(i2 - i1)]
    if kind == 'A' if marks is None else marks:
        for i, j in same:
            if states_a[i] != states_b[j] and a[i].isalnum():
                events.append(Event('POS', i, i + 1, j, j + 1, 'only in Paddle' if states_b[j] == 'n' else None))
    if minus:
        for i, j in same:
            if b[j].isdigit() and '-' not in dropped_a[i] and (('-', 'p') in dropped_b[j] and states_b[j] == 'p' or 'sign' in dropped_b[j]):
                events.append(Event('MENOS', i, i + 1, j, j + 1, None))
    return events, a, b


def locate(b, chars):
    """For each position of the PDF's folded text, the ``(x, y)`` of its character, or None (kdd2/detector_traza.py)."""
    raw = ''.join(x if len(x) == 1 else '?' for x in (base.LOOK.get(c[0], c[0]) for c in chars))
    if b == raw:
        return [(c[1], c[2]) for c in chars]
    out = [None] * len(b)
    for i, j, n in difflib.SequenceMatcher(None, b, raw, autojunk=False).get_matching_blocks():
        for k in range(n):
            out[i + k] = (chars[j + k][1], chars[j + k][2])
    return out
