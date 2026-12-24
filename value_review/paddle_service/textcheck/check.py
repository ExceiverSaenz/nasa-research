"""The normalizations of the text check (107, BR-D11), the PDF text of a block, and the check of formulas.

Running text is decided by ``detect``; the modules it uses take from here how a text is normalized, which letters look
alike and what the PDF has in a box. Formulas keep their own rule (``check_formulas``), because S10 was not measured on
them: their letters and figures are compared without order with the PDF's characters, else with the spotting reading.

Ported from the measured run (detector/detector.py with config_final.json); the functions keep their measured names.
A change here must be measured again; see 110-s10-integration-report.md.
"""

import collections
import difflib
import html
import re
import unicodedata

from .pdf import text_of

SETTINGS = {
    "backend": "pymupdf",
    "fuente_B": True,
    "CIF": True,
    "LET": True,
    "POS": True,
    "POS_INV": False,
    "ACE": True,
    "ACE_B": False,
    "EST": True,
    "COH": False,
    "SEQ": True,
    "N_MAYUS": False,
    "N_LIG": True,
    "N_SIMB": True,
    "N_FUENTE": True,
    "N_FUENTE_ESTRICTO": False,
    "N_COMILLAS": True,
    "N_LOOK": True,
    "N_HYPE": True,
    "N_GUION": True,
    "N_BORDE": True,
    "N_RESORT": False,
    "N_SCI": False,
    "alin": "difflib",
    "latex": "propio",
    "margen": 0.004,
}  # config_final.json of the measured run

GREEK = {
    r"\chi": "χ",
    r"\tau": "τ",
    r"\delta": "δ",
    r"\varepsilon": "ε",
    r"\epsilon": "ε",
    r"\sigma": "σ",
    r"\Delta": "Δ",
    r"\Sigma": "Σ",
    r"\alpha": "α",
    r"\mu": "μ",
    r"\prime": "′",
    r"\pm": "±",
    r"\times": "×",
    r"\leq": "≤",
    r"\geq": "≥",
    r"\le": "≤",
    r"\ge": "≥",
    r"\sim": "~",
    r"\approx": "≈",
    r"\cdot": "·",
    r"\%": "%",
    r"\circ": "°",
    r"\theta": "θ",
    r"\phi": "φ",
    r"\varphi": "φ",
    r"\rho": "ρ",
    r"\lambda": "λ",
    r"\nu": "ν",
    r"\gamma": "γ",
    r"\beta": "β",
    r"\eta": "η",
    r"\omega": "ω",
    r"\Omega": "Ω",
    r"\pi": "π",
    r"\psi": "ψ",
    r"\kappa": "κ",
    r"\xi": "ξ",
    r"\infty": "∞",
    r"\partial": "∂",
    r"\sqrt": "√",
    r"\int": "∫",
    r"\sum": "∑",
    r"\rightarrow": "→",
    r"\to": "→",
    r"\neq": "≠",
    r"\propto": "∝",
    r"\ln": "ln",
    r"\log": "log",
    r"\exp": "exp",
    r"\sin": "sin",
    r"\cos": "cos",
    r"\tan": "tan",
    r"\max": "max",
    r"\min": "min",
    r"\AA": "Å",
    r"\langle": "⟨",
    r"\rangle": "⟩",
    r"\cdots": "⋯",
    r"\ldots": "…",
    r"\dots": "…",
    r"\left": "",
    r"\right": "",
    r"\,": " ",
    r"\;": " ",
    r"\!": "",
    r"\quad": " ",
    r"\mathrm": "",
    r"\mathbf": "",
    r"\mathit": "",
    r"\text": "",
    r"\operatorname": "",
    r"\displaystyle": "",
    r"\big": "",
    r"\Big": "",
    r"\tag": "",
}
LOOK = {
    "σ": "s",
    "Σ": "S",
    "Δ": "D",
    "ε": "e",
    "α": "a",
    "χ": "c",
    "τ": "t",
    "μ": "m",
    "ρ": "r",
    "ν": "v",
    "θ": "q",
    "φ": "f",
    "γ": "g",
    "β": "b",
    "η": "h",
    "ω": "w",
    "π": "p",
    "λ": "l",
    "δ": "d",
    "κ": "k",
    "ψ": "y",
    "ξ": "x",
    "Ω": "W",
    "′": "'",
    "·": ".",
    "×": "x",
}
SUP = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+", strict=False))
SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉", "0123456789", strict=False))
LIG = "ﬀﬁﬂﬃﬄﬅﬆ"
SIMB = str.maketrans(
    {
        "◦": "°",
        "∘": "°",
        "º": "°",
        "˚": "°",
        "‚": ",",
        "…": "...",
        "\u00a0": " ",
        "∼": "~",
        "⁄": "/",
        "∕": "/",
        "ϵ": "ε",
        "ϕ": "φ",
        "−": "-",
    }
)
MODSUP = dict(
    zip(
        "ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂ",
        "abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUVW",
        strict=False,
    )
)
SPACING = {
    "ˇ": "\u030c",
    "´": "\u0301",
    "¨": "\u0308",
    "`": "\u0300",
    "˜": "\u0303",
    "ˆ": "\u0302",
    "¸": "\u0327",
}
DASH = re.escape("-‐‑‒–—―−")


def norm(t, cfg, fuente=False):
    """Common form for Paddle output (LaTeX, HTML) and for the source text (already marked with _{} ^{})."""
    t = html.unescape(t or "").replace("µ", "μ")
    t = re.sub(
        r"\\(acute|dot|hat|bar|tilde)\s*\{([^{}]*)\}",
        lambda m: (
            m.group(2)
            + {
                "acute": "\u0301",
                "dot": "\u0307",
                "hat": "\u0302",
                "bar": "\u0304",
                "tilde": "\u0303",
            }[m.group(1)]
        ),
        t,
    )
    t = re.sub(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\1/\2", t)
    # a literal underscore or caret (outside $...$ in Paddle, not one of our marks in the source) is a character, not a mark
    if fuente:
        t = re.sub(r"[_^](?!\{)", lambda m: "＿" if m.group() == "_" else "＾", t)
    else:
        t = "".join(
            x if i % 2 else x.replace("_", "＿").replace("^", "＾")
            for i, x in enumerate(re.split(r"(\$[^$]*\$)", t))
        )
    for k in sorted(GREEK, key=len, reverse=True):
        t = re.sub(re.escape(k) + r"(?![a-zA-Z])", GREEK[k], t)
    t = t.replace("$", "").replace("\\", "")
    t = re.sub(
        "[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+", lambda m: "^{" + "".join(SUP[c] for c in m.group()) + "}", t
    )
    t = re.sub(
        "[₀₁₂₃₄₅₆₇₈₉]+", lambda m: "_{" + "".join(SUB[c] for c in m.group()) + "}", t
    )
    if cfg["N_LIG"]:
        t = "".join(unicodedata.normalize("NFKC", c) if c in LIG else c for c in t)
    if cfg["N_SIMB"]:
        t = re.sub("[\u200b-\u200f\u00ad\u2060\ufeff]", "", t.translate(SIMB))
        t = re.sub(
            "[" + "".join(MODSUP) + "]+",
            lambda m: "^{" + "".join(MODSUP[c] for c in m.group()) + "}",
            t,
        )
        t = re.sub(
            "([" + "".join(SPACING) + "])\\s?([A-Za-z])",
            lambda m: m.group(2) + SPACING[m.group(1)],
            t,
        )
    if cfg["N_HYPE"] and fuente:
        t = re.sub(r"(?<=\d)[e±](?=\d)", "-", t)  # dash stored as e or ± between digits
    t = t.replace("'", "′").replace("’", "′").replace("*", "∗")
    t = re.sub(r"([_^])([^{\s])", r"\1{\2}", t)
    t = re.sub(r"\{([^{}]*)\}\{([^{}]*)\}", r"{\1\2}", t)
    t = re.sub(r"(?<![_^])\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"([_^])\{\s*\}", "", t)
    t = re.sub(r"\s*([_^{}])\s*", r"\1", t)
    t = re.sub(r"\s+(?=[′∗])", "", t).replace("^{′}", "′").replace("^{∗}", "∗")
    t = re.sub(r"′(_\{[^{}]*\})", r"\1′", t)
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", t).strip())


def skel(t):
    return re.sub(r"[_^{}]", "", t)


def base(c):
    return "".join(
        x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x)
    )


def chars_states(t):
    """Marked text -> [(char, state)] with state n, b (subscript) or p (superscript)."""
    out, stack, i = [], [], 0
    while i < len(t):
        if t[i] in "_^" and i + 1 < len(t) and t[i + 1] == "{":
            stack.append("b" if t[i] == "_" else "p")
            i += 2
            continue
        if t[i] == "}" and stack:
            stack.pop()
            i += 1
            continue
        if t[i] == "{":
            i += 1
            continue
        out.append((t[i], stack[-1] if stack else "n"))
        i += 1
    return out


DASHSET = set("-‐‑‒–—―−")
IGN = set(' \t"“”„‘′`´') | DASHSET


def letters_states(t, cfg):
    s, st = [], []
    for c, x in chars_states(t):
        if cfg["N_LOOK"]:
            c = LOOK.get(c, c)
        if c.isspace() or (
            cfg["N_GUION"] and c in IGN and (cfg["N_COMILLAS"] or c in DASHSET)
        ):
            continue
        s.append(c)
        st.append(x)
    return "".join(s), st


def letters(t, cfg):
    """String used to compare letters: marks removed, optional look-alike folding, optional dash/quote/space folding."""
    return letters_states(t, cfg)[0]


WILD = "\ufffd"
WILD1 = "\ufffc"


def wild_ok(pa, sb, cfg, near=0):
    """True when the difference can be explained by unverifiable glyphs: each one may stand for up to 3 Paddle characters
    (a ligature, a symbol). `near`: unverifiable glyphs right next to the difference in the source."""
    if not cfg["N_FUENTE"]:
        return False
    if (
        WILD1 in sb and WILD not in sb
    ):  # Pi-font letters: one letter each, never one with a diacritic (ė is not ε)
        return len(pa) == len(sb) and all(
            (y == WILD1 and x.isalpha() and base(x) == x) or x == y
            for x, y in zip(pa, sb, strict=False)
        )
    if WILD in sb or WILD1 in sb:
        return (
            re.fullmatch(
                "".join(".{0,3}" if c in (WILD, WILD1) else re.escape(c) for c in sb),
                pa,
            )
            is not None
        )
    return near > 0 and len(pa) <= 3 * near and not sb


def opcodes(a, b, cfg):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()


TOK = re.compile(
    r"(?:[^\W_]|[\u0301\u0307′∗]|[_^]\{[^{}]*\}|-(?=[^\W_])|(?<=\d)[.,](?=\d))+"
)


class Pagina:
    def __init__(self, cache, page, cfg, spot):
        self.lines = cache.get(str(page), [])
        self.spot = [ln for ln in spot if ln["page"] == page]
        self.cfg = cfg

    def fuente(self, bbox):
        """Returns (kind, text, chars). kind A: visible PDF text; B: spotting reading; C: none."""
        m = self.cfg["margen"]
        x0, y0, x1, y1 = bbox[0] - m, bbox[1] - m, bbox[2] + m, bbox[3] + m
        sel, vis, tot = [], 0, 0
        for ln in self.lines:
            if ln["b"][2] < x0 or ln["b"][0] > x1 or ln["b"][3] < y0 or ln["b"][1] > y1:
                continue
            keep = [c for c in ln["ch"] if x0 <= c[1] <= x1 and y0 <= c[2] <= y1]
            ink = sum(1 for c in keep if c[0].strip())
            if ink:
                sel.append(keep)
                tot += ink
                vis += ink * ln["v"] / max(ln["n"], 1)
        if tot >= 3 and vis >= 0.5 * tot:
            w = WILD if self.cfg["N_FUENTE"] else None
            if w and self.cfg["N_FUENTE_ESTRICTO"]:
                sel = [
                    [
                        [WILD1 if len(c) > 4 and c[4] == 2 else c[0]]
                        + c[1:4]
                        + [
                            0
                            if len(c) > 4 and c[4] == 2
                            else (c[4] if len(c) > 4 else 0)
                        ]
                        for c in k
                    ]
                    for k in sel
                ]
            return (
                "A",
                " ".join(text_of(k, w) for k in sel),
                [
                    [WILD if w and len(c) > 4 and c[4] else c[0]] + c[1:]
                    for k in sel
                    for c in k
                    if c[0].strip()
                ],
            )
        if self.cfg["fuente_B"]:
            sp = []
            for ln in self.spot:
                b = ln["bbox"]
                ix = max(0, min(b[2], bbox[2]) - max(b[0], bbox[0]))
                iy = max(0, min(b[3], bbox[3]) - max(b[1], bbox[1]))
                if ix * iy > 0.5 * (b[2] - b[0]) * (b[3] - b[1]):
                    sp.append(ln["text"])
            if sp:
                return "B", " ".join(sp), []
        return "C", "", []


# ---------------------------------------------------------------- formulas


def compare_formula(P, S, cfg):
    """(codes, details) of a formula and its source, both normalized: letters and figures without order, because the PDF
    does not keep a formula's layout."""
    codes, why = set(), []
    ca = collections.Counter(c for c in letters(P, cfg) if c.isalnum())
    cb = collections.Counter(c for c in letters(S, cfg) if c.isalnum())
    extra = list((ca - cb).elements())
    unknown = letters(S, cfg).count(WILD)
    for c in extra[: max(0, len(extra) - unknown)] + list((cb - ca).elements()):
        code = "CIF" if c.isdigit() else "LET"
        codes.add(code)
        why.append(f"{code}: {c}")
    return codes, why


SKIP = {"image", "chart", "header_image", "footer_image"}  # not recognized text
REASONS = {"SF": "no second source for this block"}


def check_formulas(blocks, lines_of, spot_of, cfg=SETTINGS):
    """`blocks`: [(page, block, label, text, bbox 0-1)] in reading order; `lines_of(page)`: the PDF lines of the page
    (pdf.page_lines); `spot_of(page)`: the spotting lines [{text, bbox}]. Gives one entry per displayed formula:
    {page, block, source: A|B|C, codes, reason} (articulo of the measured run)."""
    pages, res = {}, []
    texts = collections.defaultdict(list)
    for pg, k, _, t, _ in blocks:
        texts[pg].append((k, norm(t or "", cfg)))
    for pg, k, lab, t, bbox in blocks:
        if lab != "display_formula":
            continue
        if pg not in pages:
            pages[pg] = Pagina(
                {str(pg): lines_of(pg)},
                pg,
                cfg,
                [dict(x, page=pg) for x in spot_of(pg)],
            )
        P = norm(t or "", cfg)
        kind, S, _ = pages[pg].fuente(bbox)
        S = norm(S, cfg, fuente=kind == "A")
        codes, why = set(), []
        if kind == "C":
            codes.add("SF")
        elif not P:
            if len(letters(S, cfg)) >= 5:
                codes.add("EST")
                why.append("EST: bloque vacío")
        else:
            codes, why = compare_formula(P, S, cfg)
        if len(P) >= 30:
            for j, other in texts[pg]:
                if j != k and len(other) >= 30 and (P[:60] in other or other[:60] in P):
                    codes.add("EST")
                    why.append(f"EST: texto repetido en el bloque {j}")
                    break
        if "SF" in codes:
            why.append(REASONS["SF"])
        res.append(
            dict(
                page=pg,
                block=k,
                source=kind,
                codes=sorted(codes),
                reason="; ".join(why)[:500],
            )
        )
    return res
