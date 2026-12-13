"""Where the text of a PDF is on its pages (ADR-042): every box is ``[left, top, right, bottom]``, normalised to the page
as it is shown (its CropBox and rotation), with the origin at the top left.

``lines_of`` gives the box of every line inside every layout block of a parsed paper, from the text layer of the PDF. A
scanned page has no text layer: its blocks have no lines, and the block's own box is what is known.
"""
import ctypes
import re
import threading
import unicodedata

import pypdfium2 as pdfium
import pypdfium2.raw as raw

PDFIUM = threading.Lock()   # pdfium is not thread-safe: one search at a time
SCHEMA = 'tensile-lines/1'
UNIT = 1_000_000
SAME_LINE = 0.3   # part of the lower of two heights that must overlap for two characters to be on the same line


def frame(page):
    """The function that takes a point of the PDF to the page as it is shown, both axes 0 to 1 (not cut to the page)."""
    x, y = ctypes.c_int(), ctypes.c_int()

    def at(px, py):
        raw.FPDF_PageToDevice(page.raw, 0, 0, UNIT, UNIT, 0, px, py, x, y)
        return x.value / UNIT, y.value / UNIT
    (ox, oy), (ax, ay), (bx, by) = at(0, 0), at(1000, 0), at(0, 1000)   # the change is affine: three points give it
    ax, ay, bx, by = (ax - ox) / 1000, (ay - oy) / 1000, (bx - ox) / 1000, (by - oy) / 1000
    return lambda px, py: (ox + ax * px + bx * py, oy + ay * px + by * py)


def shown_box(to_page, box):
    """A PDF box ``(left, bottom, right, top)`` on the page as it is shown."""
    (x0, y0), (x1, y1) = to_page(box[0], box[1]), to_page(box[2], box[3])
    return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


def union(boxes):
    """The box around all ``boxes``, cut to the page and rounded."""
    sides = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    return [round(min(1.0, max(0.0, v)), 4) for v in sides]


HYPHENS = ('\x02', '\xad', '\ufffe')   # what pdfium gives for a hyphen that breaks a word at the end of a line


def _whole(text):
    """``text`` with the two halves of each character beyond 16 bits put together; a half alone becomes a question sign."""
    return text.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')


def _characters(page):
    """``[(character, box)]`` of a page in reading order; a character without a box (a space) has None."""
    to_page = frame(page)
    textpage = page.get_textpage()
    try:
        out = []
        for i in range(textpage.count_chars()):
            ch = chr(raw.FPDFText_GetUnicode(textpage.raw, i))
            ch = '-' if ch in HYPHENS else ch if ch.isspace() or ord(ch) >= 32 else ''
            box = textpage.get_charbox(i)
            out.append((ch, shown_box(to_page, box) if not ch.isspace() and (box[2] > box[0] or box[3] > box[1]) else None))
        return out
    finally:
        textpage.close()


def _inside(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _same_line(a, b):
    overlap = min(a['bottom'], b['bottom']) - max(a['top'], b['top'])
    return overlap >= max(0, SAME_LINE * min(a['bottom'] - a['top'], b['bottom'] - b['top']))


def _joined(lines):
    """``lines`` with those put together that turned out to be one: it began with a sign above the letters, as a quote."""
    out = []
    for line in lines:
        if out and _same_line(out[-1], line):
            last = out[-1]
            last.update(text=f'{last["text"]} {line["text"]}' if line['space'] else last['text'] + line['text'],
                        boxes=last['boxes'] + line['boxes'],
                        top=min(last['top'], line['top']), bottom=max(last['bottom'], line['bottom']))
        else:
            out.append(line)
    return out


def _page_lines(characters, boxes):
    """The lines of each block of one page: ``[[{'bbox', 'text'}]]`` in the order of ``boxes``. A character belongs to
    the smallest block around its centre."""
    order = sorted((i for i, b in enumerate(boxes) if b), key=lambda i: (boxes[i][2] - boxes[i][0]) * (boxes[i][3] - boxes[i][1]))
    lines = [[] for _ in boxes]
    space = False
    for ch, box in characters:
        if box is None:
            space = True
            continue
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        here = next((i for i in order if _inside(boxes[i], x, y)), None)
        if here is None:
            continue
        line = lines[here][-1] if lines[here] else None
        if line is None or not _same_line(line, {'top': box[1], 'bottom': box[3]}):
            line = {'text': '', 'boxes': [], 'space': space, 'top': box[1], 'bottom': box[3]}
            lines[here].append(line)
        line['text'] += (' ' if space and line['text'] else '') + ch
        line['boxes'].append(box)
        line['top'], line['bottom'] = min(line['top'], box[1]), max(line['bottom'], box[3])
        space = False
    return [[{'bbox': union(li['boxes']), 'text': _whole(li['text'])} for li in _joined(found)] for found in lines]


def layout_blocks(layout):
    """``[(page number, [(block, bbox or None)])]`` of a MinerU 4 ``middle.json``; what has another form is left out."""
    pages = layout.get('pages')
    out = []
    for i, page in enumerate(pages if isinstance(pages, list) else []):
        if not isinstance(page, dict):
            continue
        number = page.get('page_idx')
        blocks = []
        for block in page.get('blocks') if isinstance(page.get('blocks'), list) else []:
            if isinstance(block, dict):
                box = block.get('bbox')
                good = (isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) for v in box)
                        and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)
                blocks.append((block, box if good else None))
        out.append(((number if type(number) is int else i) + 1, blocks))
    return out


def lines_of(pdf, layout):
    """``lines.json`` of a parsed paper: the blocks of ``layout`` with the lines of the PDF inside each. ``pdf`` is the
    path or the bytes of the PDF that was parsed."""
    pages = []
    with PDFIUM:
        doc = pdfium.PdfDocument(pdf)
        try:
            for number, blocks in layout_blocks(layout):
                if not 1 <= number <= len(doc):
                    continue
                page = doc[number - 1]
                try:
                    found = _page_lines(_characters(page), [box for _block, box in blocks])
                finally:
                    page.close()
                pages.append({'page': number, 'blocks': [
                    {'index': i, 'type': block.get('type'), 'bbox': box, 'lines': lines}
                    for i, ((block, box), lines) in enumerate(zip(blocks, found, strict=True))]})
        finally:
            doc.close()
    return {'schema': SCHEMA, 'source': 'the text layer of the PDF', 'pages': pages}


def squash(text):
    """Only the letters and digits, in one form: spaces, hyphens, ligatures and signs do not count when comparing."""
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text).lower() if ch.isalnum())


class Places:
    """Where the text of one parsed paper is, to find a quote that a plain search in the PDF does not find (BR-X15)."""
    SHORTEST = 6   # letters and digits; a shorter quote could be found anywhere

    def __init__(self, layout, lines, strings):
        """``strings`` gives the texts of a block's content (``parsing.block_strings``)."""
        contents = {number: blocks for number, blocks in layout_blocks(layout)}
        self.pages = {}
        for page in lines['pages']:
            blocks = contents.get(page['page'], [])
            self.pages[page['page']] = [
                (entry['bbox'], [(line['bbox'], squash(line['text'])) for line in entry['lines']],
                 squash(re.sub(r'</?[A-Za-z][^<>]*>', ' ', ''.join(strings(blocks[entry['index']][0].get('content'))))) if entry['index'] < len(blocks) else '')
                for entry in page['blocks']]

    def find(self, page_no, text):
        """``(box, 'lines')``, the lines that hold the text; ``(box, 'block')``, the block that holds it; or None."""
        key = squash(text)
        if len(key) < self.SHORTEST:
            return None
        for _box, lines, _content in self.pages.get(page_no, []):
            start = ''.join(text for _b, text in lines).find(key)
            if start < 0:
                continue
            held, at = [], 0
            for box, text_of in lines:
                if at < start + len(key) and at + len(text_of) > start:
                    held.append(box)
                at += len(text_of)
            return union(held), 'lines'
        return next(((box, 'block') for box, _lines, content in self.pages.get(page_no, []) if box and key in content), None)
