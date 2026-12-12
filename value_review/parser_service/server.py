"""The MinerU service (106-mineru-service-contract.md; ADR-042): one PDF in, MinerU's output out. It keeps nothing.

    GET  /health   who it is, and whether it runs on a GPU
    POST /parse    the body is a PDF; the answer is a zip with markdown.md, middle.json and images/

It is the only program that imports MinerU. The review service talks to it over HTTP, so it can run beside the app or on
a server with a GPU. It has no password: publish it on a private network only.
"""
import importlib.metadata
import io
import json
import logging
import tempfile
import threading
import zipfile
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from mineru.model.runtime.device import get_device
from mineru.parser.mineru_parser import MinerUParser
from mineru.parser.writer import DataWriter

MAX_PDF_BYTES = 100 * 1024 * 1024
TIER = 'basic'   # the small models: layout, OCR, formulas and tables; no language model
NAMES = {'markdown.md': 'markdown.md', 'middle_json.json': 'middle.json'}

app = FastAPI(openapi_url=None)
one_at_a_time = threading.Lock()
log = logging.getLogger('uvicorn.error')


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


def parse(pdf):
    with one_at_a_time, tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'paper.pdf'
        path.write_bytes(pdf)
        out = Zip()
        MinerUParser(tier=TIER, parse_mode='auto', image_analysis=True).parse(path).save(out)
        json.loads(out.files['middle.json'])
        return out.packed()


@app.get('/health')
def health():
    device = get_device()
    if device == 'cuda':
        import torch
        device = torch.cuda.get_device_name(0)
    return {'parser': 'mineru', 'variant': TIER, 'version': importlib.metadata.version('mineru'),
            'device': device, 'busy': one_at_a_time.locked()}


@app.post('/parse')
async def post_parse(request: Request):
    if int(request.headers.get('content-length') or 0) > MAX_PDF_BYTES:
        return JSONResponse({'message': 'The PDF is too large.'}, 413)
    pdf = await request.body()
    if not pdf.startswith(b'%PDF-'):
        return JSONResponse({'message': 'This is not a PDF.'}, 400)
    try:
        return Response(await run_in_threadpool(parse, pdf), media_type='application/zip')
    except Exception as error:
        log.exception('A PDF could not be parsed')
        memory = 'out of memory' in str(error).lower()
        message = 'The GPU ran out of memory.' if memory else f'MinerU failed ({type(error).__name__}).'
        return JSONResponse({'message': message}, 500)
