"""docTR as a reading of the text check (107, BR-D11; 108): the lines of the pages asked for. It keeps nothing.

    GET  /health            {reader, version, ready, busy}
    POST /blocks?pages=1,4  the body is a PDF; the answer is {version, pages: {"1": [{bbox, text}]}}, with bbox from 0 to 1
                            of the page, origin at the top left; a page that fails is null

The models and the 300 DPI are those of the measured run. It has no password: publish it on a private network only.
"""
import importlib.metadata
import logging
import os
import re
import threading

import numpy as np
import pypdfium2
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

MAX_PDF_BYTES = 100 * 1024 * 1024
DPI = 300
VERSION = importlib.metadata.version('python-doctr')

app = FastAPI(openapi_url=None)
one_at_a_time = threading.Lock()
log = logging.getLogger('uvicorn.error')
_model = []


def load():
    try:
        import torch
        from doctr.models import ocr_predictor
        model = ocr_predictor(det_arch='db_resnet50', reco_arch='parseq', pretrained=True)
        _model.append(model.cuda() if torch.cuda.is_available() else model)
    except Exception:   # for example, no GPU memory yet: the program ends, and Compose starts it again
        log.exception('The model could not be loaded')
        os._exit(1)


def lines(page):
    """[{bbox, text}] of a pypdfium2 page."""
    image = np.array(page.render(scale=DPI / 72).to_pil().convert('RGB'))
    return [{'bbox': [round(float(v), 4) for corner in line.geometry for v in corner], 'text': ' '.join(w.value for w in line.words)}
            for block in _model[0]([image]).pages[0].blocks for line in block.lines]


def read(pdf, numbers):
    out = {}
    with one_at_a_time:
        document = pypdfium2.PdfDocument(pdf)
        try:
            for n in sorted({n for n in numbers if 1 <= n <= len(document)}):
                try:
                    out[n] = lines(document[n - 1])
                except Exception:   # the other pages go on
                    log.exception('Page %s could not be read', n)
                    out[n] = None
        finally:
            document.close()
    return out


threading.Thread(target=load, name='load', daemon=True).start()


@app.get('/health')
def health():
    return {'reader': 'doctr', 'version': VERSION, 'ready': bool(_model), 'busy': one_at_a_time.locked()}


@app.post('/blocks')
async def post_blocks(request: Request, pages: str):
    if not re.fullmatch(r'\d{1,5}(,\d{1,5}){0,199}', pages):
        return JSONResponse({'message': 'pages is a list of page numbers, like 1,4,5.'}, 400)
    if int(request.headers.get('content-length') or 0) > MAX_PDF_BYTES:
        return JSONResponse({'message': 'The PDF is too large.'}, 413)
    pdf = await request.body()
    if not pdf.startswith(b'%PDF-'):
        return JSONResponse({'message': 'This is not a PDF.'}, 400)
    if not _model:
        return JSONResponse({'message': 'The model is loading.'}, 503)
    try:
        return JSONResponse({'version': VERSION, 'pages': await run_in_threadpool(read, pdf, [int(n) for n in pages.split(',')])})
    except Exception as error:
        log.exception('A PDF could not be read')
        return JSONResponse({'message': f'docTR failed ({type(error).__name__}).'}, 500)
