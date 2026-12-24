"""Paddle's answer for one PDF turned into what the review service reads (108): the table check on every table,
`middle.json` in the MinerU 4 form, the images of the Markdown and `tables.json`. Nothing here imports Paddle, so it is
tested without a GPU.

`pages` are Paddle's pages as JSON (`r.json['res']`): {page_index, width, height, parsing_res_list: [{block_label,
block_bbox, block_content, …}]}; `spotting` are the pages of the spotting pass: {page_index, width, height,
spotting_res: {rec_polys, rec_texts}}.
"""
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor

from .tables import check, rules, triage
from .tables.text import norm
from .textcheck import check as formulas, detect, engine, facts, pdf as pdf_text, readers as text_readers
from .textcheck.page_image import Pages

TYPES = {'doc_title': 'title', 'paragraph_title': 'title', 'text': 'text', 'abstract': 'text', 'content': 'text',
         'reference': 'text', 'reference_content': 'text', 'algorithm': 'text', 'vertical_text': 'text',
         'table': 'table', 'image': 'image', 'chart': 'chart', 'seal': 'image', 'header_image': 'image',
         'footer_image': 'image', 'header': 'header', 'footer': 'footer', 'number': 'page_number',
         'footnote': 'page_footnote', 'vision_footnote': 'page_footnote', 'aside_text': 'aside_text',
         'display_formula': 'equation', 'formula': 'equation', 'inline_formula': 'equation'}
CAPTIONS = ('figure_title', 'table_title', 'chart_title')
VISUAL = {'image', 'chart', 'seal', 'header_image', 'footer_image'}   # what the model reads there can be invented
log = logging.getLogger('uvicorn.error')
IMAGE_NAME = re.compile(r'[^A-Za-z0-9._-]')


def page_number(page, position):
    return (page.get('page_index') if page.get('page_index') is not None else position) + 1


def box(b, w, h):
    return [round(max(0.0, min(1.0, v / s)), 5) for v, s in zip(b, (w, h, w, h), strict=True)]


def spot_lines(spotting):
    """{page: [{text, bbox}]} of the spotting pass, boxes from 0 to 1."""
    out = {}
    for n, p in enumerate(spotting):
        s = p.get('spotting_res') or {}
        lines = out.setdefault(page_number(p, n), [])
        for poly, txt in zip(s.get('rec_polys', []), s.get('rec_texts', []), strict=False):
            xs, ys = [q[0] for q in poly], [q[1] for q in poly]
            lines.append(dict(text=txt, bbox=box([min(xs), min(ys), max(xs), max(ys)], p['width'], p['height'])))
    return out


def _blocks(pages):
    for n, p in enumerate(pages):
        for j, b in enumerate(p['parsing_res_list']):
            yield n, j, page_number(p, n), b, box(b['block_bbox'], p['width'], p['height'])


def check_tables(pages, spotting, pdf, read_pages, readers):
    """Runs the table check on every table. `pdf` is the PyMuPDF document; `read_pages(page_numbers)` gives
    {reader: {page: [(bbox, html)] or None}} (None: that reader failed on that page); `readers` is {reader: model or
    None}. Gives {(page position, block position): corrected html} and the content of tables.json."""
    spots = spot_lines(spotting)
    texts = {}
    for _, _, pg, b, _ in _blocks(pages):
        if b['block_label'] != 'table':
            texts.setdefault(pg, []).append('' if b['block_label'] in VISUAL else (b.get('block_content') or ''))
    paper = rules.paper_context(texts, [p.get_text() for p in pdf])
    tables = [(n, j, pg, b, bb) for n, j, pg, b, bb in _blocks(pages) if b['block_label'] == 'table' and b.get('block_content')]
    read = read_pages(sorted({pg for _, _, pg, _, _ in tables})) if tables else {}
    corrected, report = {}, []
    for n, j, pg, b, bb in tables:
        captions = [norm(x.get('block_content') or '') for _, _, q, x, _ in _blocks(pages)
                    if q == pg and x['block_label'] in ('figure_title', 'table_title', 'text') and x.get('block_content')]
        tri = triage.classify_table(b['block_content'], pdf[pg - 1], bb, spots.get(pg, []), captions)
        on_page = {m: got[pg] for m, got in read.items() if got.get(pg) is not None}
        html, rep, _ = check.check_table(b['block_content'], pg, tri, check.match_readers(bb, on_page), paper)
        failed = sorted(m for m, got in read.items() if got.get(pg) is None)
        report.append(dict(page=pg, block=j, bbox=bb, **rep, readers_failed=failed))
        if html != b['block_content']:
            corrected[(n, j)] = html
    return corrected, {'schema': 'paddle-tables/1', 'readers': readers, 'tables': report}


SOURCES = {'A': 'pdf', 'B': 'spotting', 'C': 'none'}
# the detector's reasons, measured in Spanish, in the words of the app
WORDS = (('subíndice en el PDF', 'subscript in the PDF'), ('supíndice en el PDF', 'superscript in the PDF'),
         ('sub/sup cambiado', 'sub- and superscript swapped'), ('EST: bloque vacío', 'EST: empty block'),
         ('EST: texto repetido en el bloque', 'EST: text repeated in block'))
CODES = {'LET': 'letters differ from the {}: ', 'CIF': 'figures differ from the {}: ', 'ACE': 'accent differs from the {}: ',
         'POS': 'position: ', 'EST': 'structure: '}
WORD = re.compile(r'\S+')


def reason_words(reason, source):
    for old, new in WORDS:
        reason = reason.replace(old, new)
    for code, words in CODES.items():
        reason = reason.replace(f'{code}: ', words.format('PDF text' if source == 'A' else 'spotting reading'))
    return reason.replace('«', '"').replace('»', '"')


def lowest_word(text, tokens):
    """The probability of the least probable word of `text`, given the log-probabilities of its tokens as the model
    read them ([[token, logprob]], the tail of the prompt): a word's probability is that of its least probable token
    (C_PADDLE, measured on 2026-12-20). None when no word has a token."""
    acc = ''.join(t or '' for t, _ in tokens)
    off, pos, spans = len(acc) - len(text), 0, []
    for t, lp in tokens:
        s, e = pos - off, pos + len(t or '') - off
        pos += len(t or '')
        if lp is not None:
            spans.append((s, e, lp))
    low = None
    for m in WORD.finditer(text):
        lps = [lp for s, e, lp in spans if s < m.end() and e > m.start()]
        if lps:
            p = math.exp(min(lps))
            low = p if low is None else min(low, p)
    return low


PROMPTS = {'display_formula': 'Formula Recognition:', 'formula': 'Formula Recognition:'}   # else 'OCR:', as PaddleX asks


def scoring_request(model, image_url, label, text):
    """The chat request that has the model read `text` as its answer to the block's image, and give the log-probability
    of each of its tokens (vLLM `prompt_logprobs`), as measured."""
    user = {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': image_url}},
                                        {'type': 'text', 'text': PROMPTS.get(label, 'OCR:')}]}
    return {'model': model, 'messages': [user, {'role': 'assistant', 'content': text}], 'max_tokens': 1,
            'add_generation_prompt': False, 'continue_final_message': True, 'prompt_logprobs': 0}


def answer_tokens(prompt_logprobs, text):
    """[[token, logprob]] of the answer: the tail of the prompt whose decoded tokens cover `text`."""
    toks = []
    for e in prompt_logprobs or []:
        if e:
            v = next(iter(e.values()))
            toks.append([v.get('decoded_token'), v.get('logprob')])
    acc, n = '', 0
    for t, _ in reversed(toks):
        if len(acc) >= len(text):
            break
        acc = (t or '') + acc
        n += 1
    return toks[len(toks) - n:]


def score_blocks(report, ask):
    """Fills `confidence` of each marked block of text.json: `ask(block)` gives the [[token, logprob]] of Paddle's own
    text read again by the model, or raises. A block that fails keeps null. Only orders what to check first (BR-D11)."""
    for b in report['blocks']:
        if not b['text'].strip():
            continue
        try:
            low = lowest_word(b['text'], ask(b))
        except Exception as error:   # the order is a help: a block without it is still marked
            log.warning('No confidence for block %s of page %s (%s)', b.get('block'), b.get('page'), type(error).__name__)
            continue
        b['confidence'] = None if low is None else round(low, 4)
    return report


def check_text(pages, spotting, pdf, readers=None, reread=None):
    """Runs the text check of BR-D11 on every block that is not a table or a picture: S10 on running text (``textcheck``),
    and the letters and figures of formulas. `pdf` is the PyMuPDF document. `readers(images, expected)` gives the readings
    asked for (textcheck.readers.Readers); `reread(page, boxes)` repeats the spotting pass of a page with the pictures in
    these boxes painted white, and gives its lines; its reading is used here only. Nothing is corrected and nobody is
    asked: what could not be checked stays marked.

    Gives the content of text.json (only the marked blocks, with Paddle's text, so Review can tell which values come from
    them; `confidence` is filled in later by the server) and of text_trace.json (every block, and how it was decided)."""
    spots = spot_lines(spotting)
    rows = [dict(page=pg, block=j, label=b['block_label'], text=b.get('block_content') or '', bbox=bb, group=b.get('group_id'))
            for _, j, pg, b, bb in _blocks(pages)]
    lines = {}

    def lines_of(pg):
        if pg not in lines:
            try:
                lines[pg] = pdf_text.page_lines(pdf[pg - 1])
            except Exception:   # compared with the other readings, as a scan
                log.exception('The PDF text of page %s could not be read', pg)
                lines[pg] = []
        return lines[pg]
    blocks, images = facts.blocks_of(rows, lines_of), Pages(pdf)
    expected = text_readers.letters_by_page(rows)
    asked = readers(images, expected) if readers else text_readers.Readers(b'', images, expected, {})
    read = {pg: _spotting_page(pg, spots.get(pg), expected.get(pg, 0), rows, reread) for pg in sorted({b.page for b in blocks})}
    found = {}
    for r in _checked(blocks, read, asked, images):
        b = r['block']
        found[b.page, b.number] = r['doubt'], r['source'], r['codes'], r['reason'], r['trace']
    for r in formulas.check_formulas([(r['page'], r['block'], r['label'], r['text'], r['bbox']) for r in rows], lines_of, lambda pg: spots.get(pg, [])):
        source, doubt = SOURCES[r['source']], bool(r['codes'])
        trace = {'page': r['page'], 'block': r['block'], 'type': 'display_formula', 'doubt': doubt, 'rules': r['codes'], 'source': source,
                 'readings': [], 'failed': [], 'needed': [], 'jev': [], 'stopped': 'formula: compared with one source'}
        found[r['page'], r['block']] = doubt, source, r['codes'], reason_words(r['reason'], r['source']), trace
    marked, traces = [], []
    for r in rows:
        if (r['page'], r['block']) not in found:
            continue
        doubt, source, codes, reason, trace = found[r['page'], r['block']]
        traces.append(trace)
        if doubt:
            marked.append(dict(page=r['page'], block=r['block'], bbox=r['bbox'], type=r['label'], source=source, codes=codes,
                               reason=reason, text=r['text'], confidence=None))
    return ({'schema': 'paddle-text/2', 'checked': len(traces), 'blocks': marked},
            {'schema': 'paddle-text-trace/1', 'detector': 'S10', 'model_sha256': engine.MODEL_SHA256,
             'order': ['spotting', *engine.ORDER], 'blocks': traces})


def _checked(blocks, read, asked, images):
    """detect.check on all the pages together; when it breaks, page by page, and the blocks of a page that breaks again stay
    marked (BR-D13): an error in the check never loses the paper nor accepts a block."""
    try:
        return detect.check(blocks, read, asked, images)
    except Exception:
        log.exception('The text check failed; it goes on page by page')
    out = []
    for pg in sorted({b.page for b in blocks}):
        here = [b for b in blocks if b.page == pg]
        try:
            out += detect.check(here, read, asked, images)
        except Exception as error:
            log.warning('Page %s could not be checked (%s)', pg, type(error).__name__)
            out += [detect.not_checked(b) for b in here]
    return out


def _spotting_page(pg, first, expected, rows, reread):
    """The spotting lines of a page for the text check. A page that is missing or partial is read once more, and the longer
    reading is kept; None when it is still partial (BR-D13)."""
    if first is not None and not text_readers.short(expected, first):
        return first
    again = None
    if reread:
        try:
            again = reread(pg, [r['bbox'] for r in rows if r['page'] == pg and r['label'] in ('image', 'chart')])
        except Exception as error:   # the paper goes on with what there is
            log.warning('Page %s could not be read again (%s)', pg, type(error).__name__)
    best = max((x for x in (first, again) if x is not None), key=text_readers.read, default=None)
    return None if best is None or text_readers.short(expected, best) else best


def middle_json(pages, corrected, name, version):
    """The subset of MinerU 4's middle.json that the review service reads (105, 108). Captions go into the figure or
    table next to them; chart and seal readings are left out."""
    out = []
    for n, p in enumerate(pages):
        items = list(enumerate(p['parsing_res_list']))
        used, blocks = set(), []
        for i, (j, b) in enumerate(items):
            label = b['block_label']
            if label in CAPTIONS or j in used:
                continue
            bb = box(b['block_bbox'], p['width'], p['height'])
            kind = TYPES.get(label, label)
            if kind in ('table', 'image', 'chart'):
                caption = None
                for k in (i - 1, i + 1):   # the caption just before, else just after
                    if 0 <= k < len(items) and items[k][1]['block_label'] in CAPTIONS and items[k][0] not in used:
                        caption = items[k]
                        break
                part = 'table' if kind == 'table' else 'image'
                body = {'type': f'{part}_body', 'bbox': bb}
                if kind == 'table':
                    body['content'] = corrected.get((n, j), b.get('block_content') or '')
                content = [body]
                if caption:
                    used.add(caption[0])
                    content.insert(0, {'type': f'{part}_caption', 'content': [{'type': 'text', 'content': caption[1].get('block_content') or ''}]})
                blocks.append({'type': kind, 'bbox': bb, 'content': content})
            else:
                blocks.append({'type': kind, 'bbox': bb, 'content': '' if label in VISUAL else (b.get('block_content') or '')})
        for j, b in items:   # captions with no figure or table beside them
            if b['block_label'] in CAPTIONS and j not in used:
                blocks.append({'type': 'text', 'bbox': box(b['block_bbox'], p['width'], p['height']), 'content': b.get('block_content') or ''})
        out.append({'page_idx': page_number(p, n) - 1, 'blocks': blocks})
    return {'metadata': {'producer': {'name': name, 'version': version}}, 'pages': out}


def images(markdown, found):
    """The Markdown with its images under images/, and {name: data}. `found` is {path in the Markdown: bytes}."""
    files = {}
    for path, data in found.items():
        name = 'images/' + (IMAGE_NAME.sub('_', path.rsplit('/', 1)[-1]).lstrip('.') or 'image')[:150]
        files[name] = data
        markdown = markdown.replace(path, name)
    return markdown, files


def ask_readers(urls, render, post):
    """`read_pages` for check_tables: each page rendered once, sent to every reader at the same time. `render(page)`
    gives the PNG; `post(url, png)` gives [(bbox, html)] and raises when the reader fails."""
    def read_pages(numbers):
        pngs = {pg: render(pg) for pg in numbers}
        def one(name):
            got = {}
            for pg, png in pngs.items():
                try:
                    got[pg] = post(urls[name], png)
                except Exception:   # a reader that fails is left out for that page (BR-D05)
                    got[pg] = None
            return name, got
        with ThreadPoolExecutor(max(1, len(urls))) as pool:
            return dict(pool.map(one, list(urls)))
    return read_pages
