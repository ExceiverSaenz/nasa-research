"""The table check of BR-D03, one table at a time: PDF text, rules, vote of the readers, rules choose, unanimity.

Ported from the measured run (detector/e1e2.py `run` with pdf, the precise rules, the three readers, scope = marked
cells, rules choose, format guard; unanimity.py U4). A change here must be measured again on the 61 tables.
"""
import collections
import re

from . import rules as R
from .text import align, grid, key, norm, set_cells, tex

ORDER = ('mineru', 'chandra', 'teleocr')   # whose text is copied when several readers read the same (format only)
READERS = ('teleocr', 'mineru', 'chandra')  # the order candidates are gathered in, as measured
MIN_IOU = .3


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def format_only(old, new):
    """A change that only drops sub- or superscript marks, or turns a decimal comma into a point, is not a correction."""
    def flat(x):
        return re.sub(r'[_^]\{([^{}]*)\}|[_^](\S)', lambda m: m.group(1) or m.group(2), key(x))
    if sorted(flat(old)) == sorted(flat(new)) and key(new).count('_') + key(new).count('^') < key(old).count('_') + key(old).count('^'):
        return True
    return key(re.sub(r'(?<=\d),(?=\d)', '.', old)) == key(new) and key(old) != key(new)


def shown(t):
    """A text in the normalized form written back for Markdown: tokens with marks inside `$…$`."""
    if '$' in t or not re.search(r'[_^]\{', t):
        return t
    return re.sub(r'[^\s,;]*[_^]\{[^{}]*\}[^\s,;]*', lambda m: f'${m.group()}$', t)


def match_readers(bbox, page_tables):
    """{reader: html} of the table each reader read at the same place: the best box overlap, at least MIN_IOU."""
    out = {}
    for name, tables in page_tables.items():
        best = max(tables or [], key=lambda t: iou(t[0], bbox), default=None)
        if best and iou(best[0], bbox) >= MIN_IOU:
            out[name] = best[1]
    return out


def check_table(html_table, page, triage, readers_html, paper):
    """`triage` is (source, {(row, col): {verdict, reason, fix}}) from triage.classify_table; `readers_html` is
    {reader: html} for this table; `paper` is rules.paper_context. Gives the corrected HTML and the table's report."""
    source, verdicts = triage
    P = grid(html_table)
    lect, rows_of = {}, {}
    for name, h in readers_html.items():
        lect[name], rows_of[name] = align(P, grid(tex(h)))
    T0 = {k: a['texto'] for k, a in P['anchors'].items()}
    T1, flag, why, by = dict(T0), set(), collections.defaultdict(list), {}
    # 1 · PDF text
    for k, v in verdicts.items():
        if k not in T1:
            continue
        if v['verdict'] == 'fix' and v['fix']:
            T1[k] = norm(T1[k]).replace(*v['fix'])
            by[k] = 'pdf'
            why[k].append(v['reason'])
        elif v['verdict'] in ('check', 'unverified'):
            flag.add(k)
            why[k].append(v['reason'] or 'no second reading of this table')
    # 2 · rules
    F0 = R.flags(R.Table(P, T1, page=page), paper)
    rflag = set().union(*F0.values())
    for r, ks in F0.items():
        for k in ks:
            why[k].append(f'rule {r}')
    flag |= rflag
    final, removed, changed = dict(T1), set(), {}
    voters = tuple(m for m in READERS if m in lect)
    if len(voters) >= 2:
        need = 2 if len(voters) == 3 else len(voters)
        # 3 · rows that most readers do not have
        for ri in {k[0] for k in flag}:
            if sum(1 for m in voters if ri not in rows_of[m]) >= need:
                removed.add(ri)
        for k in sorted(flag):
            if k[0] in removed:
                continue
            cands = {m: lect[m].get(k) for m in voters if lect[m].get(k) is not None}
            cnt = collections.Counter(key(t) for t in cands.values())
            win = [v for v, n in cnt.items() if n >= need and v != key(final[k])]
            choice, how = None, 'vote'
            if len(win) == 1:
                choice = win[0]
            elif k in rflag and cands:
                # 4 · no majority: the one reading that breaks no rule
                ok = []
                for v in cnt:
                    if v == key(final[k]):
                        continue
                    t = next(t for t in cands.values() if key(t) == v)
                    F2 = R.flags(R.Table(P, {**final, k: t}, removed, page=page), paper)
                    if format_only(final[k], t):
                        continue
                    if not any(k in F2[r] for r in R.RULES):
                        ok.append((cnt[v], v))
                ok.sort(reverse=True)
                if ok and (len(ok) == 1 or ok[0][0] > ok[1][0]):
                    choice, how = ok[0][1], 'rules'
            if choice is None:
                continue
            t = next(cands[m] for m in ORDER if m in cands and key(cands[m]) == choice)
            if format_only(final[k], t):
                continue
            final[k], changed[k], by[k] = t, t, how
    resolved = set(changed) | {k for k in flag if k[0] in removed}
    # 5 · unanimity: Paddle and every reader read the same
    checked = set()
    if len(voters) >= 2:
        for k in flag - resolved:
            if k[0] not in removed and all(lect[m].get(k) is not None and key(lect[m][k]) == key(final[k]) for m in voters):
                checked.add(k)
    texts = {k: (shown(final[k]) if by[k] == 'pdf' else final[k]) for k in by}
    cells = []
    for k in sorted(set(by) | flag):
        if k[0] in removed:
            continue
        if k in checked:
            state, how = 'checked', 'unanimity'
        elif k in flag and k not in resolved:
            state, how = 'marked', None   # a PDF fix that a rule still flags is not checked: it keeps the fix, marked
        elif k in by:
            state, how = 'corrected', by[k]
        else:
            state, how = 'marked', None
        cells.append(dict(row=k[0], col=k[1], paddle=T0[k], final=texts.get(k, final[k]), state=state, by=how,
                          reason='; '.join(x for x in why[k] if x), readings={m: lect[m].get(k) for m in voters}))
    report = dict(source=source, readers=list(voters), removed_rows=sorted(removed), cells=cells)
    return set_cells(html_table, texts, removed), report, dict(final=final, removed=removed, flag=flag, resolved=resolved | checked)
