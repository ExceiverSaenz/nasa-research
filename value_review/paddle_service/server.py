"""The Paddle service (108-paddle-service-contract.md; ADR-049): one PDF in, PaddleOCR-VL 1.8's output with its tables
checked out. It keeps nothing.

    GET  /health              who it is, the tier it can run now, and which table readers answer
    POST /parse?tier=vl-1.8   the body is a PDF; the answer is a zip with markdown.md, middle.json, images/, tables.json,
                              text.json and text_trace.json

The model runs behind `paddleocr genai_server` at PADDLE_MODEL_URL; the table readers at PADDLE_TELEOCR_URL,
PADDLE_MINERU_VL_URL and PADDLE_CHANDRA_URL (table_readers/); the readings of the text check at PADDLE_MINERU_URL,
PADDLE_DOCTR_URL and PADDLE_JEV_URL (text_readers/). It is the only program that imports Paddle and PyMuPDF.
It has no password: publish it on a private network only.
"""
import importlib.metadata
import base64
import io
import json
import logging
import os
import tempfile
import threading
import time
import zipfile
from pathlib import Path

DPI = 200
os.environ.setdefault('PADDLE_PDX_PDF_RENDER_SCALE', str(DPI / 72))   # the pages Paddle reads, as measured

import fitz  # noqa: E402
import httpx  # noqa: E402
import numpy as np  # noqa: E402
import pypdfium2  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

from paddle_service import document  # noqa: E402
from paddle_service.textcheck.readers import Readers  # noqa: E402

NAME, TIER = 'paddleocr-vl', 'vl-1.8'
VERSION = '1.8+paddleocr-' + importlib.metadata.version('paddleocr') + '+s10'   # s10: the text check (107, BR-D11)
MAX_PDF_BYTES = 100 * 1024 * 1024
MODEL_URL = os.environ.get('PADDLE_MODEL_URL', '').rstrip('/')
READERS = {'teleocr': os.environ.get('PADDLE_TELEOCR_URL', ''), 'mineru': os.environ.get('PADDLE_MINERU_VL_URL', ''),
           'chandra': os.environ.get('PADDLE_CHANDRA_URL', '')}
READERS = {k: v.rstrip('/') for k, v in READERS.items() if v.strip()}
TEXT_READERS = {'mineru': os.environ.get('PADDLE_MINERU_URL', ''), 'doctr': os.environ.get('PADDLE_DOCTR_URL', ''),
                'jev': os.environ.get('PADDLE_JEV_URL', '')}
TEXT_READERS = {k: v.strip().rstrip('/') for k, v in TEXT_READERS.items() if v.strip()}
READER_MINUTES = float(os.environ.get('PADDLE_READER_MINUTES', '10'))
SETTINGS = dict(use_layout_detection=True, use_layout_deform=True, use_chart_recognition=True, use_seal_recognition=True,
                temperature=0.0, max_new_tokens=8192)
SPOT = dict(use_layout_detection=False, prompt_label='spotting', temperature=0.0, max_new_tokens=12000)
SPOT_AGAIN = SPOT | dict(max_new_tokens=8000)   # one page, with its pictures painted white, as measured

app = FastAPI(openapi_url=None)
one_at_a_time = threading.Lock()
state = {'model': False, 'model_id': None, 'readers': {k: None for k in READERS}, 'text_readers': {k: False for k in TEXT_READERS}}
log = logging.getLogger('uvicorn.error')
_pipe = []


def pipeline():
    if not _pipe:
        from paddleocr import PaddleOCRVL
        _pipe.append(PaddleOCRVL(pipeline_version='v1.8', vl_rec_backend='vllm-server', vl_rec_server_url=f'{MODEL_URL}/v1',
                                 use_layout_deform=True, use_chart_recognition=True, use_seal_recognition=True))
    return _pipe[0]


def watch():
    """Asks the model and the readers every few seconds, beside the requests."""
    while True:
        try:
            got = httpx.get(f'{MODEL_URL}/v1/models', timeout=5) if MODEL_URL else None
            state['model'] = got is not None and got.status_code == 200
            state['model_id'] = got.json()['data'][0]['id'] if state['model'] else None
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, IndexError):
            state['model'], state['model_id'] = False, None
        for name, url in READERS.items():
            try:
                got = httpx.get(f'{url}/health', timeout=5).json()
                state['readers'][name] = got.get('model') if got.get('ready') else None
            except (httpx.HTTPError, httpx.InvalidURL, ValueError, AttributeError):
                state['readers'][name] = None
        for name, url in TEXT_READERS.items():
            state['text_readers'][name] = text_reader_ready(name, url)
        time.sleep(5)


def text_reader_ready(name, url):
    """Only for /health: the text check asks a reader whatever this says, and goes on without it when it fails."""
    try:
        got = httpx.get(url + ('/healthz' if name == 'jev' else '/health'), timeout=5)
        if name == 'jev' or got.status_code != 200:
            return got.status_code == 200
        return 'advanced' in got.json()['tiers'] if name == 'mineru' else bool(got.json()['ready'])
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError):
        return False


def post_reader(url, png):
    answer = httpx.post(f'{url}/tables', content=png, headers={'Content-Type': 'image/png'},
                        timeout=httpx.Timeout(READER_MINUTES * 60, connect=10))
    answer.raise_for_status()
    return [(t['bbox'], t['html']) for t in answer.json()['tables']]


def ask_model(rendered):
    """`ask` for document.score_blocks: the block's crop of the page as Paddle read it (200 DPI), sent to the model with
    Paddle's text as the answer."""
    pages = {}

    def ask(block):
        pg = block['page']
        if pg not in pages:
            pages[pg] = rendered[pg - 1].render(scale=DPI / 72).to_pil().convert('RGB')
        im = pages[pg]
        x0, y0, x1, y1 = block['bbox']
        crop = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width + .999), int(y1 * im.height + .999)))
        data = io.BytesIO()
        crop.save(data, format='PNG')
        url = 'data:image/png;base64,' + base64.b64encode(data.getvalue()).decode()
        answer = httpx.post(f'{MODEL_URL}/v1/chat/completions', timeout=120,
                            json=document.scoring_request(state['model_id'], url, block['type'], block['text']))
        answer.raise_for_status()
        return document.answer_tokens(answer.json().get('prompt_logprobs'), block['text'])
    return ask


def spot_again(pipe, rendered):
    """`reread` for document.check_text: the spotting pass of one page, with its pictures painted white."""
    def reread(pg, boxes):
        page = np.array(rendered[pg - 1].render(scale=DPI / 72).to_pil().convert('RGB'))[:, :, ::-1].copy()   # BGR, as Paddle reads
        h, w = page.shape[:2]
        for x0, y0, x1, y1 in boxes:
            page[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = 255
        got = [r.json['res'] for r in pipe.predict(page, **SPOT_AGAIN)]
        return document.spot_lines([got[0] | {'page_index': 0}])[1]
    return reread


def spotting_pass(pipe, path):
    """The spotting lines of the whole PDF. When the pass fails the paper goes on: the text check reads again the pages it
    needs, one by one, and what is left without a reading stays marked."""
    try:
        return [r.json['res'] for r in pipe.predict(str(path), **SPOT)]
    except Exception:
        log.exception('The spotting pass failed')
        return []


def parse(pdf):
    with one_at_a_time, tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'paper.pdf'
        path.write_bytes(pdf)
        pipe = pipeline()
        res = list(pipe.predict(str(path), **SETTINGS))
        pages = [r.json['res'] for r in res]
        spotting = spotting_pass(pipe, path)
        rendered = pypdfium2.PdfDocument(pdf)

        def render(pg):
            out = io.BytesIO()
            rendered[pg - 1].render(scale=DPI / 72).to_pil().save(out, format='PNG')
            return out.getvalue()
        readers = {k: state['readers'].get(k) for k in ('teleocr', 'mineru', 'chandra')}
        live = {k: READERS[k] for k, model in readers.items() if model}
        with fitz.open(stream=pdf, filetype='pdf') as doc:
            corrected, report = document.check_tables(pages, spotting, doc, document.ask_readers(live, render, post_reader), readers)
            text_report, text_trace = document.check_text(
                pages, spotting, doc, lambda images, expected: Readers(pdf, images, expected, TEXT_READERS, READER_MINUTES),
                spot_again(pipe, rendered))
        if state['model_id']:
            document.score_blocks(text_report, ask_model(rendered))
        rendered.close()
        for (n, j), html in corrected.items():
            res[n]['parsing_res_list'][j].content = html
        for r in res:   # chart and seal readings can be invented: never in the Markdown
            for b in r['parsing_res_list']:
                if b.label in ('chart', 'seal'):
                    b.content = ''
        merged = pipe.restructure_pages(res, merge_tables=True, relevel_titles=True, concatenate_pages=True)
        markdown = '\n\n'.join(str(m.markdown.get('markdown_texts', '')) for m in merged)
        found = {}
        for m in merged:
            for name, image in (m.markdown.get('markdown_images') or {}).items():
                data = io.BytesIO()
                image.convert('RGB').save(data, format='JPEG', quality=92)
                found[name] = data.getvalue()
        markdown, files = document.images(markdown, found)
        middle = document.middle_json(pages, corrected, NAME, VERSION)
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('markdown.md', markdown)
            archive.writestr('middle.json', json.dumps(middle, ensure_ascii=False))
            archive.writestr('tables.json', json.dumps(report, ensure_ascii=False, indent=1))
            archive.writestr('text.json', json.dumps(text_report, ensure_ascii=False, indent=1))
            archive.writestr('text_trace.json', json.dumps(text_trace, ensure_ascii=False))
            for name, data in files.items():
                archive.writestr(name, data)
        return out.getvalue()


threading.Thread(target=watch, name='watch', daemon=True).start()


@app.get('/health')
def health():
    import paddle
    device = paddle.device.get_device()
    return {'parser': NAME, 'version': VERSION, 'tiers': [TIER] if state['model'] else [], 'device': device,
            'busy': one_at_a_time.locked(),
            'readers': {k: {'configured': k in READERS, 'ready': bool(state['readers'].get(k))} for k in ('teleocr', 'mineru', 'chandra')},
            'text_readers': {k: {'configured': k in TEXT_READERS, 'ready': state['text_readers'].get(k, False)} for k in ('mineru', 'doctr', 'jev')}}


@app.post('/parse')
async def post_parse(request: Request, tier: str):
    if tier != TIER:
        return JSONResponse({'message': 'Unknown tier.'}, 400)
    if int(request.headers.get('content-length') or 0) > MAX_PDF_BYTES:
        return JSONResponse({'message': 'The PDF is too large.'}, 413)
    pdf = await request.body()
    if not pdf.startswith(b'%PDF-'):
        return JSONResponse({'message': 'This is not a PDF.'}, 400)
    if not state['model']:
        return JSONResponse({'message': 'The PaddleOCR-VL model is not answering.'}, 503)
    try:
        return Response(await run_in_threadpool(parse, pdf), media_type='application/zip')
    except Exception as error:
        log.exception('A PDF could not be parsed')
        memory = 'out of memory' in str(error).lower()
        message = 'The GPU ran out of memory.' if memory else f'PaddleOCR-VL failed ({type(error).__name__}).'
        return JSONResponse({'message': message}, 500)
