"""A local fake of the MinerU service (106-mineru-service-contract.md), or of the Paddle service (108) with
``FakeParser('paddleocr-vl')``, for the tests: no model and no GPU.

Every page becomes one text block over the whole page, with the lines of the PDF's text layer. ``fail`` gives a message
for a PDF (by the sha256 of its bytes), ``zip_for`` another answer, and ``hold`` keeps the next answers waiting.
"""
import hashlib
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pypdfium2 as pdfium

from value_review.service.boxes import PDFIUM


def packed(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


def parsed(pdf, name='mineru', version='4.0.12'):
    with PDFIUM:
        doc = pdfium.PdfDocument(pdf)
        texts = [page.get_textpage().get_text_range().replace('\r', '') for page in doc]
        doc.close()
    pages = [{'page_idx': i, 'blocks': [{'type': 'text', 'bbox': [0, 0, 1, 1], 'content': [{'type': 'text', 'content': t}]}]}
             for i, t in enumerate(texts)]
    return {'markdown.md': '# A parsed paper\n\n' + '\n\n'.join(texts) + '\n\n![](images/page_0_image_1.jpg)\n',
            'middle.json': json.dumps({'metadata': {'producer': {'name': name, 'version': version}}, 'pages': pages}),
            'images/page_0_image_1.jpg': b'not really a picture'}


PADDLE_TABLES = json.dumps({'schema': 'paddle-tables/1', 'readers': {'teleocr': None, 'mineru': None, 'chandra': None}, 'tables': []})
PADDLE_TEXT = json.dumps({'schema': 'paddle-text/2', 'checked': 0, 'blocks': []})
PADDLE_TRACE = json.dumps({'schema': 'paddle-text-trace/1', 'detector': 'S10', 'blocks': []})


class FakeParser:
    def __init__(self, name='mineru'):
        self.name, self.fail, self.zip_for, self.received = name, {}, {}, []
        paddle = name == 'paddleocr-vl'
        self.version = '1.8+paddleocr-3.8.0+s10' if paddle else '4.0.12'
        self.tiers = ['vl-1.8'] if paddle else ['flash', 'basic', 'standard', 'advanced']   # what it can run now
        self.asked = []   # the tier of each PDF
        self.hold = threading.Event()
        self.hold.set()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, body, kind='application/json'):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer(200, {'parser': fake.name, 'version': fake.version, 'tiers': fake.tiers, 'device': 'Test GPU', 'busy': False})

            def do_POST(self):
                pdf = self.rfile.read(int(self.headers['Content-Length']))
                sha = hashlib.sha256(pdf).hexdigest()
                fake.received.append(sha)
                fake.asked.append(self.path.partition('tier=')[2])
                fake.hold.wait(20)
                if sha in fake.fail:
                    self.answer(500, {'message': fake.fail[sha]})
                else:
                    files = parsed(pdf, fake.name, fake.version)
                    if fake.name == 'paddleocr-vl':
                        files['tables.json'] = PADDLE_TABLES
                        files['text.json'] = PADDLE_TEXT
                        files['text_trace.json'] = PADDLE_TRACE
                    self.answer(200, fake.zip_for.get(sha) or packed(files), 'application/zip')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.hold.set()
        self.server.shutdown()
        self.server.server_close()
