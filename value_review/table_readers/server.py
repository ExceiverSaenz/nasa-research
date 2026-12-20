"""A table reader service (108-paddle-service-contract.md; ADR-049): one page image in, the tables one model read out.

    GET  /health   {reader, model, version, ready, busy}
    POST /tables   the body is the page as PNG, rendered at 200 DPI; the answer is {tables: [{bbox, html}]}
                   with bbox from 0 to 1 of the page, origin at the top left

READER chooses the model: teleocr, mineru or chandra. Each image installs only its own; each runs the model the way the
measured run did (detector/tablas_job): TeleOCR through its own `do_parse`, MinerU2.5-Pro through `mineru-vl-utils`
with the vLLM engine, Chandra 2 through its own client and a vLLM server inside the same container.
It keeps no file and has no password: publish it on a private network only.
"""
import importlib.metadata
import io
import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from PIL import Image

READER = os.environ.get('READER', '')
MAX_IMAGE_BYTES = 40 * 1024 * 1024
MODELS = {'teleocr': 'XingChen-AGI/TeleOCR', 'mineru': 'opendatalab/MinerU2.5-Pro-2605-1.2B',
          'chandra': 'datalab-to/chandra-ocr-2'}
PACKAGES = {'teleocr': 'TeleOCR', 'mineru': 'mineru-vl-utils', 'chandra': 'chandra-ocr'}

app = FastAPI(openapi_url=None)
one_at_a_time = threading.Lock()
ready = threading.Event()
log = logging.getLogger('uvicorn.error')
_engine = {}


def drop_caption_row(h):
    """Chandra writes the table's title as a first full-width row: it is not part of the table."""
    rows = re.findall(r'<tr[^>]*>.*?</tr>', h, flags=re.S)
    if rows:
        cells = re.findall(r'<t[dh]([^>]*)>(.*?)</t[dh]>', rows[0], flags=re.S)
        if len(cells) == 1 and re.match(r'\s*(Table|Tab\.)', re.sub(r'<[^>]+>', '', cells[0][1])):
            h = h.replace(rows[0], '', 1)
    return h


def load():
    if READER == 'mineru':
        from mineru_vl_utils import MinerUClient
        from vllm import LLM
        try:
            from mineru_vl_utils import MinerULogitsProcessor
            processors = [MinerULogitsProcessor]
        except ImportError:
            processors = None
        llm = LLM(model=MODELS['mineru'], logits_processors=processors,
                  gpu_memory_utilization=float(os.environ.get('GPU_MEMORY_UTILIZATION', '0.85')))
        _engine['client'] = MinerUClient(backend='vllm-engine', vllm_llm=llm, image_analysis=False)
    elif READER == 'teleocr':
        import TeleOCR.config as config
        config.update([f'model_path={MODELS["teleocr"]}', 'BACKEND=vllm-engine', 'LAYOUT_MODE=Detection',
                       f'GPU_MEMORY_UTILIZATION={os.environ.get("GPU_MEMORY_UTILIZATION", "0.85")}'])
        read(Image.new('RGB', (850, 1100), 'white'))   # the model loads on the first page
    elif READER == 'chandra':
        import httpx
        base = os.environ.get('VLLM_API_BASE', 'http://127.0.0.1:8000/v1')
        while True:   # the vLLM server in the same container takes minutes to load the model
            try:
                if httpx.get(f'{base}/models', timeout=10).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(5)
    ready.set()


def read(image):
    """[(bbox, html)] of the tables in one page image."""
    if READER == 'mineru':
        blocks = _engine['client'].two_step_extract(image)
        return [(json.loads(b['bbox']) if isinstance(b['bbox'], str) else list(b['bbox']), b.get('content') or '')
                for b in blocks if b.get('type') == 'table']
    if READER == 'teleocr':
        from TeleOCR.engine import do_parse
        from TeleOCR.tools.read_file import read_fn
        with tempfile.TemporaryDirectory() as folder:
            png = Path(folder) / 'page.png'
            image.save(png)
            do_parse(str(Path(folder) / 'out'), ['page'], [read_fn(png)], valid_page_ids=[None])
            middle = json.loads((Path(folder) / 'out' / 'page' / 'page_middle.json').read_text(encoding='utf-8'))
        out = []
        for page in middle['pdf_info']:
            W, H = page['page_size']
            for b in page.get('para_blocks', []):
                if b.get('type') == 'table':
                    html = ''.join(sp.get('html', '') for bb in b.get('blocks', []) for ln in bb.get('lines', [])
                                   for sp in ln.get('spans', []) if sp.get('type') == 'table')
                    x0, y0, x1, y1 = b['bbox']
                    out.append(([x0 / W, y0 / H, x1 / W, y1 / H], html))
        return out
    if READER == 'chandra':
        from chandra.model.schema import BatchInputItem
        from chandra.model.vllm import generate_vllm
        raw = generate_vllm([BatchInputItem(image=image, prompt_type='ocr_layout')])[0].raw
        return [([int(v) / 1000 for v in m.group(1).split()], drop_caption_row(m.group(2)))
                for m in re.finditer(r'<div data-bbox="([\d ]+)" data-label="Table">(.*?)</div>', raw, flags=re.S)]
    raise RuntimeError(f'Unknown READER {READER!r}')


def tables(png):
    with one_at_a_time:
        image = Image.open(io.BytesIO(png)).convert('RGB')
        return [dict(bbox=[round(float(v), 5) for v in box[:4]], html=html) for box, html in read(image)]


def _start():
    try:
        load()
    except Exception:
        log.exception('The reader could not load its model')


if READER in MODELS:
    threading.Thread(target=_start, name='load', daemon=True).start()


@app.get('/health')
def health():
    try:
        version = importlib.metadata.version(PACKAGES[READER])
    except (KeyError, importlib.metadata.PackageNotFoundError):
        version = None
    return {'reader': READER, 'model': MODELS.get(READER), 'version': version, 'ready': ready.is_set(),
            'busy': one_at_a_time.locked()}


@app.post('/tables')
async def post_tables(request: Request):
    if int(request.headers.get('content-length') or 0) > MAX_IMAGE_BYTES:
        return JSONResponse({'message': 'The image is too large.'}, 413)
    png = await request.body()
    if not png.startswith(b'\x89PNG'):
        return JSONResponse({'message': 'This is not a PNG.'}, 400)
    if not ready.is_set():
        return JSONResponse({'message': 'The model is still loading.'}, 503)
    try:
        return {'tables': await run_in_threadpool(tables, png)}
    except Exception as error:
        log.exception('A page could not be read')
        return JSONResponse({'message': f'The reader failed ({type(error).__name__}).'}, 500)
