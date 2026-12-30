"""Comparable forms of a table cell's text, and the grid of a table (107; ADR-049).

Every reading is brought to one notation before it is compared: LaTeX `$…$` with `_{}` and `^{}`, Greek letters as
letters, Unicode sub- and superscript digits as marks. The rules here are the ones measured on the 61 tables; a change
to them changes what the check corrects.
"""
import difflib
import html
import re
import unicodedata

GREEK = {
    r'\chi': 'χ', r'\tau': 'τ', r'\delta': 'δ', r'\varepsilon': 'ε', r'\epsilon': 'ε', r'\sigma': 'σ', r'\Delta': 'Δ',
    r'\alpha': 'α', r'\mu': 'μ', r'\prime': '′', r'\pm': '±', r'\times': '×', r'\leq': '≤', r'\geq': '≥', r'\le': '≤',
    r'\ge': '≥', r'\sim': '~', r'\approx': '≈', r'\cdot': '·', r'\%': '%', r'\circ': '°', r'\theta': 'θ', r'\phi': 'φ',
    r'\rho': 'ρ', r'\lambda': 'λ', r'\nu': 'ν', r'\gamma': 'γ', r'\beta': 'β', r'\eta': 'η', r'\omega': 'ω', r'\pi': 'π',
    r'\psi': 'ψ', r'\kappa': 'κ', r'\xi': 'ξ',
}
LOOKALIKE = {
    'σ': 's', 'Δ': 'd', 'ε': 'e', '′': '0', 'α': 'a', "'": '0', 'χ': 'c', 'τ': 't', 'μ': 'm', 'µ': 'm', 'ρ': 'r', 'ν': 'v',
    'θ': 'q', 'φ': 'f', 'γ': 'g', 'β': 'b', 'η': 'h', 'ω': 'w', 'π': 'p', 'λ': 'l', 'δ': 'd', 'κ': 'k', 'ψ': 'y', 'ξ': 'x',
}
SUP = dict(zip('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺', '0123456789-+', strict=True))
SUB = dict(zip('₀₁₂₃₄₅₆₇₈₉', '0123456789', strict=True))
TOK = re.compile(r"(?:[^\W_]|[\u0301\u0307′∗]|[_^]\{[^{}]*\}|-(?=[^\W_])|(?<=\d)[.,](?=\d))+")
CELL = re.compile(r'<t[dh]([^>]*)>(.*?)</t[dh]>', flags=re.S)
ROW = re.compile(r'<tr[^>]*>(.*?)</tr>', flags=re.S)


def norm(t):
    t = html.unescape(t).replace('−', '-').replace('–', '-').replace('µ', 'μ').replace('’', "'").replace('\\sqrt', '√')
    # Greek first: '\\mu\\text{m}' would otherwise become '\\mum' and lose the μ.
    for k in sorted(GREEK, key=len, reverse=True):
        t = re.sub(re.escape(k) + r'(?![a-zA-Z])', GREEK[k], t)
    t = re.sub(r'\\(?:text|mathrm|mathit|mathbf|operatorname)\s*\{([^{}]*)\}', r'\1', t)
    t = re.sub(r'\\(acute|dot)\{([^{}]*)\}', lambda m: m.group(2) + ('\u0301' if m.group(1) == 'acute' else '\u0307'), t)
    t = t.replace('$', '')
    t = re.sub('[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+', lambda m: '^{' + ''.join(SUP[c] for c in m.group()) + '}', t)
    t = re.sub('[₀₁₂₃₄₅₆₇₈₉]+', lambda m: '_{' + ''.join(SUB[c] for c in m.group()) + '}', t)
    t = unicodedata.normalize('NFC', ''.join(unicodedata.normalize('NFKC', c) if c in 'ﬀﬁﬂﬃﬄ' else c for c in t))
    t = t.replace("'", '′').replace('έ', 'ε\u0301').replace('*', '∗').replace('\\', '')
    t = re.sub(r'([_^])([^{\s])', r'\1{\2}', t)
    t = re.sub(r'\{([^{}]*)\}\{([^{}]*)\}', r'{\1\2}', t)
    t = re.sub(r'(?<![_^])\{([^{}]*)\}', r'\1', t)
    t = re.sub(r'([_^])\{\s*\}', '', t)
    t = re.sub(r'\s*([_^{}])\s*', r'\1', t)
    t = re.sub(r'\s+(?=[′∗])', '', t).replace('^{′}', '′').replace('^{∗}', '∗')
    t = re.sub(r'′(_\{[^{}]*\})', r'\1′', t)
    return re.sub(r'\s+', ' ', t).strip()


def skel(t):
    return re.sub(r'[_^{}]', '', t)


def plain(t):
    return ''.join(LOOKALIKE.get(c, c) for c in skel(t)).replace('\u0301', '').replace('\u0307', '').lower()


def squash(t):
    return re.sub(r'[\s\-‐-―]', '', plain(t))


def nums(t):
    return re.findall(r'\d+(?:[.,]\d+)*(?:[eE]-?\d+)?', skel(t))


def symtoks(t):
    return [m for m in TOK.findall(t) if re.search(r'[^\W\d_]', skel(m)) and not re.fullmatch(r'\d*[eE]-?\d+', skel(m))]


def accents(t):
    return [c for c in unicodedata.normalize('NFD', t) if c in '\u0301\u0307']


def marks(t):
    return re.findall(r'[_^]\{[^{}]*\}', t)


def key(t):
    """The form two readings are compared in: no spaces, no `$`, commas only between digits."""
    k = unicodedata.normalize('NFD', norm(t or '')).replace('\\%', '%').replace('µ', 'μ').replace('−', '-').replace('–', '-')
    k = re.sub(r'\s+', '', k).replace('$', '')
    return re.sub(r',(?!\d)|(?<!\d),', '', k)


def sim(a, b):
    a, b = squash(norm(a or '')), squash(norm(b or ''))
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(a=a, b=b, autojunk=False).ratio()


def tex(h):
    """A reader's HTML in Paddle's notation: `$…$` with `_{}` and `^{}`."""
    h = re.sub(r'\\\(\s*(.*?)\s*\\\)', r'$\1$', h, flags=re.S)
    h = re.sub(r'<math[^>]*>(.*?)</math>', r'$\1$', h, flags=re.S)
    h = re.sub(r'<sub>(.*?)</sub>', r'$_{\1}$', h, flags=re.S)
    h = re.sub(r'<sup>(.*?)</sup>', r'$^{\1}$', h, flags=re.S)
    return re.sub(r'([_^])([A-Za-z0-9])(?![A-Za-z0-9{])', r'\1{\2}', h)   # e_U -> e_{U}


def cell_text(inner):
    return re.sub(r'<[^>]+>', '', inner).strip()


def parse_cells(h):
    """Rows of (text, colspan), in the order of the HTML."""
    return [[(cell_text(m.group(2)), int((re.search(r'colspan="?(\d+)', m.group(1)) or [0, 1])[1])) for m in CELL.finditer(tr)]
            for tr in ROW.findall(h)]


def grid(h):
    """The table as anchors and a grid. Anchor (row, col) counts the `<tr>` and the cells inside it, as parse_cells does;
    the grid maps every (r, c) position, rowspan and colspan expanded, to its anchor."""
    rows, g, anchors = ROW.findall(h or ''), {}, {}
    for ri, tr in enumerate(rows):
        c = 0
        for ci, m in enumerate(re.finditer(r'<t[dh]([^>]*)>(.*?)</t[dh]>', tr, flags=re.S)):
            while (ri, c) in g:
                c += 1
            cs = int((re.search(r'colspan=["\']?(\d+)', m.group(1)) or [0, 1])[1])
            rs = int((re.search(r'rowspan=["\']?(\d+)', m.group(1)) or [0, 1])[1])
            anchors[(ri, ci)] = dict(texto=cell_text(m.group(2)), r=ri, c=c, rs=rs, cs=cs)
            for dr in range(rs):
                for dc in range(cs):
                    g[(ri + dr, c + dc)] = (ri, ci)
            c += cs
    return dict(anchors=anchors, g=g, nr=len(rows), nc=1 + max((c for _, c in g), default=-1))


def at(G, r, c):
    a = G['g'].get((r, c))
    return G['anchors'][a]['texto'] if a else None


def _dp_align(n, m, score, threshold):
    """Monotonic alignment of n and m items that maximizes summed similarity; pairs below threshold are not matched."""
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            options = [(best[i - 1][j], 'u'), (best[i][j - 1], 'l')]
            if score[i - 1][j - 1] >= threshold:
                options.append((best[i - 1][j - 1] + score[i - 1][j - 1], 'd'))
            best[i][j], back[i][j] = max(options)
    i, j, pairs = n, m, {}
    while i > 0 and j > 0:
        if back[i][j] == 'd':
            pairs[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif back[i][j] == 'u':
            i -= 1
        else:
            j -= 1
    return pairs


def align(P, Q):
    """Each anchor of Paddle's grid P mapped to the text at the matching place of a reader's grid Q (None when the
    reader has no such cell), and Paddle's rows mapped to the reader's."""
    def row_text(G, r):
        return ' '.join(at(G, r, c) or '' for c in range(G['nc']))
    score = [[sim(row_text(P, i), row_text(Q, j)) for j in range(Q['nr'])] for i in range(P['nr'])]
    rows = _dp_align(P['nr'], Q['nr'], score, .45)
    pairs = list(rows.items())
    cols_score = [[(sum(sim(at(P, i, a), at(Q, j, b)) for i, j in pairs) / len(pairs)) if pairs else 0
                   for b in range(Q['nc'])] for a in range(P['nc'])]
    cols = _dp_align(P['nc'], Q['nc'], cols_score, .3)
    out = {}
    for anchor, a in P['anchors'].items():
        r, c = rows.get(a['r']), cols.get(a['c'])
        out[anchor] = at(Q, r, c) if r is not None and c is not None else None
    return out, rows


def set_cells(h, texts, removed=()):
    """The HTML with some cells' contents replaced, {(row, col): text}, and some rows removed."""
    out, last = [], 0
    for ri, tr in enumerate(ROW.finditer(h)):
        out.append(h[last:tr.start()])
        last = tr.end()
        if ri in removed:
            continue
        body, prev, parts = tr.group(1), 0, []
        for ci, td in enumerate(CELL.finditer(body)):
            if (ri, ci) in texts:
                parts += [body[prev:td.start(2)], html.escape(html.unescape(texts[(ri, ci)]), quote=False)]
                prev = td.end(2)
        parts.append(body[prev:])
        out.append(tr.group(0)[:tr.start(1) - tr.start()] + ''.join(parts) + tr.group(0)[tr.end(1) - tr.start():])
    out.append(h[last:])
    return ''.join(out)
