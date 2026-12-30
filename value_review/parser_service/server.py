"""The MinerU service (106-mineru-service-contract.md; ADR-042): one PDF in, MinerU's output out. It keeps nothing.

    GET  /health               who it is, whether it runs on a GPU, and the tiers it can run now
    POST /parse?tier=advanced  the body is a PDF; the answer is a zip with markdown.md, middle.json and images/
    POST /blocks?pages=1,4     the body is a PDF; the answer is the text blocks of those pages, read with Advanced, for
                               the text check of the Paddle service (107, BR-D11)

The tiers standard and advanced also need the language model, a llama.cpp server at MINERU_MODEL_VLM_SERVER_URL (ADR-044),
or the vLLM engine inside this program (MINERU_MODEL_VLM_ENGINE=vllm; text_readers/Dockerfile).

It is the only program that imports MinerU. The review service talks to it over HTTP, so it can run beside the app or on
a server with a GPU. It has no password: publish it on a private network only.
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
import zipfile
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from mineru.model.runtime.device import get_device
from mineru.parser.mineru_parser import MinerUParser
from mineru.parser.writer import DataWriter

MAX_PDF_BYTES = 100 * 1024 * 1024
SMALL = ('flash', 'basic')           # the small models in this image are enough
WITH_MODEL = ('standard', 'advanced')   # these also ask the language model
ENGINE_INSIDE = os.environ.get('MINERU_MODEL_VLM_ENGINE') == 'vllm'   # the language model runs in this program
MODEL_URL = os.environ.get('MINERU_MODEL_VLM_SERVER_URL', '').rstrip('/')
ENGINE_MEMORY = os.environ.get('MINERU_ENGINE_GPU_MEMORY', '')   # the part of the GPU, from 0 to 1, that engine may take
NAMES = {'markdown.md': 'markdown.md', 'middle_json.json': 'middle.json'}

app = FastAPI(openapi_url=None)
one_at_a_time = threading.Lock()
model_ready = threading.Event()
log = logging.getLogger('uvicorn.error')


def limit_engine(share):
    """MinerU sets vLLM's share of the GPU by itself; other services on the same GPU need theirs."""
    from vllm.engine.arg_utils import EngineArgs
    made = EngineArgs.__post_init__

    def limited(self, *args, **kwargs):
        self.gpu_memory_utilization = share
        return made(self, *args, **kwargs)
    EngineArgs.__post_init__ = limited


if ENGINE_INSIDE and ENGINE_MEMORY:
    limit_engine(float(ENGINE_MEMORY))


class Zip(DataWriter):
    """MinerU's output files, in memory. The other JSON files say the same in other forms and are left out."""
    def __init__(self):
        self.files = {}

    def write(self, path, data):
        name = NAMES.get(path, path)
        if name in NAMES.values() or name.startswith('images/'):
            self.files[name] = data

    def packed(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, data in self.files.items():
                archive.writestr(name, data)
        return out.getvalue()


def watch_model():
    """Asks the model's server every few seconds, beside the requests: looking for a computer that is not there can take
    longer than the app waits for /health. It answers 503 while it loads the model."""
    while True:
        try:
            ready = httpx.get(f'{MODEL_URL}/health', timeout=5).status_code == 200
        except (httpx.HTTPError, httpx.InvalidURL):
            ready = False
        (model_ready.set if ready else model_ready.clear)()
        time.sleep(3)


def tiers():
    """The tiers that can run now."""
    return [*SMALL, *(WITH_MODEL if ENGINE_INSIDE or model_ready.is_set() else ())]


def parse(pdf, tier):
    with one_at_a_time, tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'paper.pdf'
        path.write_bytes(pdf)
        out = Zip()
        MinerUParser(tier=tier, parse_mode='auto', image_analysis=True).parse(path).save(out)
        json.loads(out.files['middle.json'])
        return out.packed()


class ModelOutput(DataWriter):
    """Keeps only MinerU's own blocks: middle.json joins and splits them, and the text check was measured on these."""
    def __init__(self):
        self.data = None

    def write(self, path, data):
        if path == 'model_output.json':
            self.data = json.loads(data)

    write_string = write


def plain(content):
    """The text of a block's content, with its formulas between \\( and \\)."""
    if content is None or isinstance(content, str):
        return content or ''
    if isinstance(content, dict):
        return plain(content.get('content'))
    return ''.join(f'\\({plain(c)}\\)' if isinstance(c, dict) and 'equation' in str(c.get('type')) else plain(c) for c in content)


def text_blocks(pdf, numbers):
    """{page: [{type, bbox, text}]}. Text or image reading is decided on the whole PDF, not on these pages."""
    from docvortex.document.pdf import PDFDocument
    with one_at_a_time, tempfile.TemporaryDirectory() as folder:   # the first look too: PDFium is not thread-safe
        with PDFDocument(pdf) as document:
            mode, count = document.classify(), document.page_count
        numbers = sorted({n for n in numbers if 1 <= n <= count})
        if not numbers:
            return {}
        path = Path(folder) / 'paper.pdf'
        path.write_bytes(pdf)
        out = ModelOutput()
        MinerUParser(tier='advanced', parse_mode=mode, image_analysis=False).parse(path, page_range=','.join(map(str, numbers))).save(out)
    index = out.data.get('page_index_map') or list(range(len(out.data['pages'])))
    return {n + 1: [{'type': b['type'], 'bbox': b['bbox'], 'text': '' if b['type'] in ('image', 'chart') else plain(b.get('content'))}
                    for b in page if b.get('bbox')] for n, page in zip(index, out.data['pages'], strict=True)}


if MODEL_URL:
    threading.Thread(target=watch_model, name='model', daemon=True).start()


@app.get('/health')
def health():
    device = get_device()
    if device == 'cuda':
        import torch
        device = torch.cuda.get_device_name(0)
    return {'parser': 'mineru', 'version': importlib.metadata.version('mineru'), 'tiers': tiers(),
            'device': device, 'busy': one_at_a_time.locked()}


@app.post('/parse')
async def post_parse(request: Request, tier: str):
    if tier not in (*SMALL, *WITH_MODEL):
        return JSONResponse({'message': 'Unknown tier.'}, 400)
    if int(request.headers.get('content-length') or 0) > MAX_PDF_BYTES:
        return JSONResponse({'message': 'The PDF is too large.'}, 413)
    pdf = await request.body()
    if not pdf.startswith(b'%PDF-'):
        return JSONResponse({'message': 'This is not a PDF.'}, 400)
    if tier not in tiers():
        return JSONResponse({'message': f'The language model that {tier.capitalize()} needs is not answering.'}, 503)
    try:
        return Response(await run_in_threadpool(parse, pdf, tier), media_type='application/zip')
    except Exception as error:
        log.exception('A PDF could not be parsed')
        memory = 'out of memory' in str(error).lower()
        message = 'The GPU ran out of memory.' if memory else f'MinerU failed ({type(error).__name__}).'
        return JSONResponse({'message': message}, 500)


@app.post('/blocks')
async def post_blocks(request: Request, pages: str):
    if not re.fullmatch(r'\d{1,5}(,\d{1,5}){0,199}', pages):
        return JSONResponse({'message': 'pages is a list of page numbers, like 1,4,5.'}, 400)
    if int(request.headers.get('content-length') or 0) > MAX_PDF_BYTES:
        return JSONResponse({'message': 'The PDF is too large.'}, 413)
    pdf = await request.body()
    if not pdf.startswith(b'%PDF-'):
        return JSONResponse({'message': 'This is not a PDF.'}, 400)
    if 'advanced' not in tiers():
        return JSONResponse({'message': 'The language model that Advanced needs is not answering.'}, 503)
    try:
        got = await run_in_threadpool(text_blocks, pdf, [int(n) for n in pages.split(',')])
        return JSONResponse({'version': importlib.metadata.version('mineru'), 'pages': got})
    except Exception as error:
        log.exception('The blocks of a PDF could not be read')
        return JSONResponse({'message': f'MinerU failed ({type(error).__name__}).'}, 500)
