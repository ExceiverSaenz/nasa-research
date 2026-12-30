"""The S10 decision and its stopping rule (107, BR-D11). A reading is asked for only while some value that the missing
readings could still take would change the decision; a reading that failed stays unknown, so it can only leave a block in
doubt, never accept it.

Ported from the frozen S10 detector (kdd4/congelado/aplicar.py and kdd5/motor.py). ``model.json`` is the frozen
candidatas.json, byte by byte; the service does not start with another one.

Two cases are marked here without asking the model, which accepted them because it has nothing to compare (110): a block
that Paddle left empty where the page has text, and a text that neither the PDF, MinerU nor the spotting pass has.
"""
import collections
import functools
import hashlib
import itertools
import json
from bisect import bisect_left, bisect_right
from pathlib import Path

from .facts import DOCTR, MINERU, READERS, SPOTTING

MODEL_SHA256 = 'f8f434906b5423daec3708b9bc6e61ca96c9556ee73ee9dbe6983a571b1c6967'
JEV = 'jev'
ORDER = (JEV, MINERU, DOCTR)   # orden.json, principal|B: the spotting pass is already done when this check starts
SHARES = sorted({a / b for b in range(1, 5) for a in range(b + 1)})   # of 1 to 4 readings, how many differ
NO_MARK = frozenset()
SEEN, UNSEEN, POSITION = frozenset({(False, True)}), frozenset({(False, False)}), frozenset({(True, True)})
DIFFERS = (None, 0, 1)
SILENT = {MINERU: (False, NO_MARK, None, None, False), SPOTTING: (False, NO_MARK, None, False, False), DOCTR: (None,)}


def read_model():
    data = Path(__file__).with_name('model.json').read_bytes()
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise RuntimeError('model.json is not the frozen S10 model')
    return json.loads(data)


def score(model, mark, distance, differ):
    """The frozen logistic: a mark, the distance to MinerU and the share of readings that differ (None: missing)."""
    values, total = {'marca': float(mark), 'd_mineru': distance, 'discrepan': differ}, model['constante']
    for name, p in model['variables'].items():
        v, missing = values[name], values[name] is None
        z = 0.
        if not missing:
            n = p['acumulado']
            rank = (n[bisect_left(p['valores'], v)] + n[bisect_right(p['valores'], v)]) / 2 / n[-1]
            z = (rank - p['media']) / p['desv']
        terms = [z] + ([z * z] if p['cuadrado'] else []) + ([float(missing)] if p['falta'] else [])
        total += sum(a * b for a, b in zip(terms, p['coef'], strict=True))
    return total


def decision_table(model):
    """The logistic as a finite table: {(mark, distance None, 0 or above 0, share)}: above 0 every distance decides the
    same, which is checked here."""
    distances = [x for x in model['variables']['d_mineru']['valores'] if x > 0]
    distances += [(a + b) / 2 for a, b in zip([0, *distances], distances, strict=False)] + [1e-9, 1., 2.]

    def marks(mark, d, share):
        return score(model, mark, d, share) >= model['umbral'] - 1e-9
    out = {}
    for mark, share in itertools.product((False, True), (None, *SHARES)):
        above = {marks(mark, d, share) for d in distances}
        if len(above) > 1 and share is not None:
            raise RuntimeError('the frozen model does not decide the same for every distance above 0')
        out.update({(mark, None, share): marks(mark, None, share), (mark, 0, share): marks(mark, 0., share), (mark, 1, share): max(above)})
    return out


TABLE = decision_table(read_model())


def decide(marks, structure, no_source, minus_image, minus_text, distance, differ, silenced):
    """The decision, True: in doubt. A position mark, a lost minus sign or a text with no source always marks; Jev can only
    silence."""
    position, seen = any(p for p, _ in marks), any(s for _, s in marks)
    minus = minus_image or minus_text and not (seen or structure or no_source)
    known = [x for x in differ if x is not None]
    mark = bool(marks) or structure or no_source or minus
    share = sum(known) / len(known) if known else None
    silenced = silenced and marks and not position and all(s for _, s in marks)
    return bool((TABLE[mark, distance, share] or position or no_source) and not silenced or minus)


def _could_say(reader, pdf, figure):
    """Every value that a missing reading could take."""
    if reader == DOCTR:
        return [(x,) for x in DIFFERS]
    if reader == SPOTTING:
        if pdf:
            return [(True, NO_MARK, x, False, False) for x in DIFFERS]
        return [(True, e, x, t, m) for e in (NO_MARK, SEEN, UNSEEN) for x in DIFFERS for t in (False, True)
                for m in ((False, True) if figure else (False,))] + [SILENT[SPOTTING]]
    if pdf:
        return ([(True, NO_MARK, d, x, False) for d in (0, 1) for x in (0, 1)] + [SILENT[MINERU]]
                + [(True, NO_MARK, None, x, False) for x in DIFFERS])
    return [(True, e, d, x, t) for e in (NO_MARK, SEEN, UNSEEN, POSITION) for d in (None, 0, 1) for x in DIFFERS
            for t in (False, True)] + [SILENT[MINERU]]


@functools.lru_cache(maxsize=200_000)
def study(facts, silenced=None):
    """``(decisions still possible, readings that can change them)``. ``silenced``: whether Jev silences the block with the
    readings at hand; None while it is not known (not asked, or it failed)."""
    if facts.lost:
        return frozenset({True}), frozenset()
    if facts.unknown_structure:
        return frozenset({False, True}), frozenset()
    missing = [r for r, v in zip(READERS, facts.readings, strict=True) if v is None]
    says = [[v] if v is not None else _could_say(r, facts.pdf, facts.figure) for r, v in zip(READERS, facts.readings, strict=True)]
    confirms = [(False, True) if facts.open_symbol and r in missing else (False,) for r in READERS]
    if silenced is None:
        jev = (False, True)
    else:   # a reading still to come may bring another alternative for Jev
        jev = (False,) if not silenced else (False, True) if missing else (True,)
    results = {}
    for mineru, spotting, doctr in itertools.product(*says):
        differ = (facts.pdf_differs, spotting[2], doctr[0], mineru[3])
        for confirmed in itertools.product(*confirms):
            marks = facts.marks | (SEEN if facts.open_symbol and not any(confirmed) else NO_MARK)
            no_source = False
            if facts.pdf:
                minus_text = facts.minus_text
            elif mineru[0]:
                marks, minus_text = marks | mineru[1], mineru[4]
            else:
                marks, minus_text = marks | spotting[1], spotting[3]
                no_source = not spotting[0] and not facts.numbering
            for s in jev:
                key = ((mineru, confirmed[0]), (spotting, confirmed[1]), (doctr, confirmed[2]), s)
                results[key] = decide(marks, facts.structure, no_source, facts.minus_image or spotting[4], minus_text, mineru[2], differ, s)
    possible = frozenset(results.values())
    if len(possible) == 1:
        return possible, frozenset()

    def matters(keep):
        groups = collections.defaultdict(set)
        for key, value in results.items():
            groups[keep(key)].add(value)
        return any(len(v) > 1 for v in groups.values())
    useful = {r for i, r in enumerate(READERS) if r in missing and matters(lambda k, i=i: k[:i] + k[i + 1:])}
    if len(jev) > 1 and matters(lambda k: k[:3]):
        useful.add(JEV)
        useful |= set(missing)   # they may add an alternative, and Jev needs its differences and boxes
    return possible, frozenset(useful)
