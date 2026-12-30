"""The PDF's own characters, grouped in lines, with sub- and superscripts marked from size and baseline (107, BR-D11).

Ported unchanged from the measured run (detector/extraer.py, PyMuPDF backend). Each page gives its lines in coordinates
of the page as displayed, from 0 to 1: {t: marked text, r: raw text, b: bbox, v: visible chars, n: chars,
ch: [[char, x, y, state, unreliable], ...]}. A change here must be measured again on the 23 papers.
"""

import math
import re
import statistics

import fitz  # PyMuPDF (AGPL, accepted for this service)

# symbol fonts whose Latin-1 code points stand for other glyphs (AdvP4C4E74 '¼' is '=', AdvP4C4E51 ';' is ',')
SYMFONT = re.compile(
    r"AdvP4C4E|AdvPSSym|AdvPSMP|AdvPi\d|AdvSPSMI|AdvCORRES|Symbol|MathPi|CMSY|CMEX|MTSY|MTMI|Euclid|Wingding|Maths_Symbols",
    re.I,
)


PIFONT = re.compile(
    r"AdvPSMP|AdvPi\d|MathPi|AdvP4C4E|AdvPSSym", re.I
)  # Elsevier Pi fonts: Greek stored as Latin (μ as l, σ as r)


def unreliable(c, font):
    """1 when the code point cannot be trusted: control/private-use codes; in a symbol font, codes other than ASCII letters
    and digits, Greek letters or proper Unicode symbols (AdvP4C4E74 stores '=' as '¼'); in a Pi font, also ASCII letters."""
    o = ord(c[0]) if c else 0
    if o < 32 or 0x7F <= o < 0xA0 or 0xE000 <= o < 0xF900:
        return 1
    if not (font and SYMFONT.search(font)):
        return 0
    if 0x370 <= o < 0x400 or o >= 0x2000:
        return 0
    if c.isascii() and c.isalpha():
        return (
            2 if PIFONT.search(font) else 0
        )  # 2: a Pi-font letter, one unknown letter
    return int(not (c.isascii() and c.isdigit()))


def states(chars):
    """chars: [(c, size, x, y)] in display coordinates (y down). Returns one state per char: n normal, b below, p raised."""
    ink = [z for z in chars if z[0].strip()]
    if not ink:
        return ["n"] * len(chars)
    if len(ink) > 1:
        dx, dy = ink[-1][2] - ink[0][2], ink[-1][3] - ink[0][3]
        L = math.hypot(dx, dy) or 1
        dx, dy = dx / L, dy / L
    else:
        dx, dy = 1, 0
    nx, ny = -dy, dx  # normal pointing below the baseline
    main = max(z[1] for z in ink)

    def proj(z):
        return z[2] * nx + z[3] * ny

    base = statistics.median([proj(z) for z in ink if z[1] >= 0.9 * main])
    out = []
    for c, sz, x, y in chars:
        off = (proj((c, sz, x, y)) - base) / main
        out.append(
            "n"
            if not c.strip()
            else "b"
            if sz < 0.85 * main and off > 0.08
            else "p"
            if sz < 0.85 * main and off < -0.15
            else "n"
        )
    return out


def text_of(ch, wild=None):
    """ch: [[c, x, y, state, unreliable], ...] -> text with _{} and ^{} marks; unreliable chars become `wild` when given."""
    txt, state = "", "n"
    for z in ch:
        c, st = z[0], z[3]
        if wild and len(z) > 4 and z[4]:
            c = wild
        if not c.strip():
            if state != "n":
                txt += "}"
                state = "n"
            if not txt.endswith(" "):
                txt += " "
            continue
        if st != state:
            if state != "n":
                txt += "}"
            if st != "n":
                txt = txt.rstrip() + ("_{" if st == "b" else "^{")
            state = st
        txt += c
    if state != "n":
        txt += "}"
    return txt.strip()


def pack(chars, W, H):
    """chars: [(c, size, x, y, visible, unreliable)] in display points -> line dict."""
    xs = [z[2] for z in chars]
    ys = [z[3] for z in chars]
    sz = max(z[1] for z in chars)
    st = states([z[:4] for z in chars])
    ch = [
        [z[0], round(z[2] / W, 4), round((z[3] - z[1] / 3) / H, 4), s_, z[5]]
        for z, s_ in zip(chars, st, strict=False)
    ]
    return dict(
        t=text_of(ch),
        r="".join(z[0] for z in chars).strip(),
        b=[
            round(min(xs) / W, 4),
            round((min(ys) - sz) / H, 4),
            round(max(xs) / W, 4),
            round(max(ys) / H, 4),
        ],
        v=sum(1 for z in chars if z[4] and z[0].strip()),
        n=sum(1 for z in chars if z[0].strip()),
        ch=ch,
    )


def page_lines(p):
    """The lines of one PyMuPDF page (pages_pymupdf of the measured run, for one page)."""
    M = p.rotation_matrix
    W, H = p.rect.width, p.rect.height
    vis = set()
    for s in p.get_texttrace():
        if s["type"] == 0:
            for c in s["chars"]:
                vis.add((round(c[2][0], 1), round(c[2][1], 1)))
    out = []
    for blk in p.get_text("rawdict")["blocks"]:
        for ln in blk.get("lines", []):
            ch = []
            for s in ln["spans"]:
                for c in s["chars"]:
                    o = fitz.Point(c["origin"]) * M
                    ch.append(
                        (
                            c["c"],
                            s["size"],
                            o.x,
                            o.y,
                            (round(c["origin"][0], 1), round(c["origin"][1], 1)) in vis,
                            unreliable(c["c"], s["font"]),
                        )
                    )
            if any(z[0].strip() for z in ch):
                out.append(pack(ch, W, H))
    return out
