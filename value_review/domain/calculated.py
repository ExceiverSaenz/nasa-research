"""Calculated fields (90-normalize-specification.md BR-N13, ADR-047): the value of "A ÷ B" for one record, from the
validated or kept values of A and B. Nothing is sent to a model, no unit is converted and nothing is guessed: what
cannot be calculated says why. Nothing here reads or writes a file.
"""
import re
from decimal import Context, Decimal, InvalidOperation

OPERATORS = ('÷', '×', '+', '−')   # the ones of the Schema editor, written between two names
DIGITS = 6                         # significant digits of a product or a quotient; sums are exact
SUPER = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺', '0123456789-+')
NUMBER = re.compile(r'([-+]?\d+(?:\.\d+)?|[-+]?\.\d+)(?:[eE]([-+]?\d{1,3}))?')
POWER = re.compile(r'(?:([-+]?\d+(?:\.\d+)?)\s*[×x*·]\s*)?10\s*(?:\^\s*\(?([-+]?\d{1,3})\)?|([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})|((?<=[×x*·]10)-\d{1,3}))')


class NotCalculated(Exception):
    """Why a value cannot be calculated, as the expert reads it."""


def number(text):
    """The number ``text`` is, or None when it is anything else: a range, "± 25", "> 5", words, or a decimal comma, which
    could also be thousands."""
    text = re.sub(r'\s*([×x*·])\s*', r'\1', text.strip().replace('−', '-'))
    m = NUMBER.fullmatch(text)
    if m:
        return Decimal(m[1]).scaleb(int(m[2] or 0))
    m = POWER.fullmatch(text)
    if m:
        exponent = m[2] or (m[3] or '').translate(SUPER) or m[4]
        return Decimal(m[1] or 1).scaleb(int(exponent))
    return None


def shown(value):
    """A number as it is exported: no exponent unless it is very large or very small."""
    value = value.normalize()
    if value == 0:
        return '0'
    return f'{value:f}' if -7 <= value.adjusted() < 15 else f'{value:e}'.replace('e+', 'e')


def operator(formula, names=()):
    """The operator of a formula ("Gauge length ÷ Width"), or None. ``names`` are taken out first, because a name can
    hold one ("Cr + Ni")."""
    for name in sorted(names, key=len, reverse=True):
        formula = formula.replace(name, '', 1)
    found = [op for op in OPERATORS if op in formula]
    return found[0] if len(found) == 1 and formula.count(found[0]) == 1 else None


def same_unit(a, b):
    """The same unit written in another way (°C, C; μm, um). Capitals count: mPa is not MPa."""
    squash = lambda u: re.sub(r'[\s.°]', '', u).replace('µ', 'u').replace('μ', 'u')   # noqa: E731
    return squash(a) == squash(b)


def _group(unit):
    return f'({unit})' if re.search(r'[\s/·×*]', unit) else unit


def apply(op, a, b):
    """(number, unit) of ``a`` op ``b``, each a (number, unit)."""
    (x, ux), (y, uy) = a, b
    if op in '+−':
        if not same_unit(ux, uy):
            raise NotCalculated(f'The units are different ({ux or "none"} and {uy or "none"})')
        return (x + y if op == '+' else x - y), ux
    rounded = Context(prec=DIGITS)
    if op == '×':
        unit = (f'{_group(ux)}²' if same_unit(ux, uy) else f'{_group(ux)}·{_group(uy)}') if ux and uy else ux or uy
        return rounded.multiply(x, y), unit
    if y == 0:
        raise NotCalculated('It would divide by zero')
    unit = '' if same_unit(ux, uy) else f'{_group(ux) or "1"}/{_group(uy)}' if uy else ux
    return rounded.divide(x, y), unit


def nearest(found, ids):
    """(values, whether they are of these records): the values given for exactly ``ids``, else those given for the fewest
    records that include them, as a width reported once for every specimen of a paper."""
    if found.get(ids):
        return found[ids], True
    wider = [k for k in found if ids and set(ids) < set(k)]
    few = min((len(k) for k in wider), default=0)
    return [v for k in wider if len(k) == few for v in found[k]], False


def one(values, label, unit):
    """The (number, unit) an input has. ``values``: [{text, unit, qualifier, status, kept}]; ``unit``: the field's unit in
    the schema."""
    usable = [v for v in values if v['status'] != 'rejected']
    if not usable:
        raise NotCalculated(f'{label} was rejected' if values else f'{label} has no value')
    for status, why in (('outdated', 'is outdated'), ('pending', 'is not validated yet')):
        if any(v['status'] == status for v in usable):
            raise NotCalculated(f'{label} {why}')
    got = []
    for v in usable:
        has = v['unit'].strip()
        text = v['text'].strip()
        if has and text.endswith(has):
            text = text[:-len(has)]
        n = None if v['qualifier'] else number(text)
        if n is None:
            raise NotCalculated(f'{label} is not a single number')
        if unit and not has and v['kept']:
            raise NotCalculated(f'{label} has no unit')
        if unit and has and not same_unit(has, unit):
            raise NotCalculated(f'{label} is in {has}, not in {unit}')
        got.append((n, unit or has))
    if any(g[0] != got[0][0] or not same_unit(g[1], got[0][1]) for g in got):
        raise NotCalculated(f'{label} has more than one value')
    return got[0]


def cells(field, inputs, found):
    """{(paper, record ids): {value, unit} or {why}} of one calculated field.

    ``field['input_names']``: the names in its formula, when they are not the inputs' labels.
    ``inputs``: its two fields as {field_id, label, unit}. ``found``: {field_id: {paper: {record ids: values}}}. A record
    gets a value when one of the inputs was given for it and the other for it or for a group of records that has it."""
    out = {}
    op = operator(field['formula'], field.get('input_names') or [i['label'] for i in inputs])
    sides = [found.get(i['field_id'], {}) for i in inputs]
    for paper, ids in dict.fromkeys((p, k) for side in sides for p, keys in side.items() for k in keys):
        here = [side.get(paper, {}) for side in sides]
        got = [nearest(h, ids) for h in here]
        if any(not values and any(set(k) < set(ids) for k in h if k) for (values, _), h in zip(got, here, strict=True)):
            continue   # the other input is given record by record: each of those records has its own value
        try:
            if len(inputs) != 2 or op is None:
                raise NotCalculated('Choose its two fields and the operator in Schema')
            number_, unit = apply(op, *(one(values, i['label'], i['unit']) for (values, _), i in zip(got, inputs, strict=True)))
            out[paper, ids] = {'value': shown(number_), 'unit': unit}
        except NotCalculated as why:
            out[paper, ids] = {'why': f'{why}.'}
        except InvalidOperation:
            out[paper, ids] = {'why': 'The numbers are too large.'}
    return out
