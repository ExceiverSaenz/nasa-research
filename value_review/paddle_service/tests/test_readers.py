"""The clients of the text check's readings against a server that fails in every way (107, BR-D13, AC-D15), and the
operations of the services that give them (108). No model.

Run from value_review/: python -B -m unittest discover -s paddle_service/tests -t .
"""
import collections
import contextlib
import json
import sys
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import fitz
from fastapi.testclient import TestClient

from paddle_service.textcheck import readers
from paddle_service.textcheck.facts import DOCTR, FAILED, MINERU
from paddle_service.textcheck.page_image import Pages
from paddle_service.textcheck.regions import Question

LONG = 'letters and figures ' * 20   # 340 letters


def rows(text):
    return [{'type': 'text', 'bbox': [.1, .1, .9, .2], 'text': text}]


@contextlib.contextmanager
def service(answer):
    """A server whose ``answer(path, pages, body)`` gives (status, JSON or bytes); yields (url, requests seen)."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            where = urlsplit(self.path)
            pages = [int(n) for n in parse_qs(where.query).get('pages', [''])[0].split(',') if n]
            seen.append(pages or json.loads(body))
            status, got = answer(where.path, pages, body)
            data = got if isinstance(got, bytes) else json.dumps(got).encode()
            with contextlib.suppress(OSError):   # the client may have left
                self.send_response(status)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', seen
    finally:
        server.shutdown()
        server.server_close()


def client(url, expected=None, minutes=1, name=MINERU):
    doc = fitz.open()
    doc.new_page(width=200, height=200)
    return readers.Readers(b'%PDF-', Pages(doc), expected or {}, {name: url}, minutes)


class PageReaders(unittest.TestCase):
    def test_pages_are_asked_together_and_only_once(self):
        with service(lambda _, pages, __: (200, {'pages': {str(n): rows(LONG) for n in pages}})) as (url, seen):
            got = client(url, {n: 340 for n in range(1, 11)}).pages(MINERU, list(range(1, 11)))
        self.assertEqual((sorted(got), seen), (list(range(1, 11)), [[1, 2, 3, 4, 5, 6, 7, 8], [9, 10]]))
        self.assertEqual(got[3], rows(LONG))

    def test_a_partial_page_is_read_once_more_and_the_longer_reading_is_kept(self):
        times = collections.Counter()

        def answer(_, pages, __):
            times.update(pages)
            return 200, {'pages': {str(n): rows(LONG if n == 1 and times[n] == 2 else 'little') for n in pages}}
        with service(answer) as (url, _):
            got = client(url, {1: 340, 2: 340, 3: 50}).pages(MINERU, [1, 2, 3])
        self.assertEqual(got, {1: rows(LONG), 2: None, 3: rows('little')})   # 2 stays partial: a failure; 3 has little text
        self.assertEqual(times, {1: 2, 2: 2, 3: 1})

    def test_one_bad_page_does_not_lose_the_others(self):
        with service(lambda _, pages, __: (500, {}) if 2 in pages else (200, {'pages': {str(n): rows('a') for n in pages}})) as (url, _):
            self.assertEqual(client(url).pages(MINERU, [1, 2, 3]), {1: rows('a'), 2: None, 3: rows('a')})

    def test_a_service_that_keeps_failing_is_left_alone(self):
        with service(lambda *_: (500, {})) as (url, seen):
            c = client(url)
            self.assertEqual(c.pages(MINERU, list(range(1, 21))), dict.fromkeys(range(1, 21)))
            self.assertEqual(len(seen), readers.GIVE_UP)
            c.pages(MINERU, [1])
            self.assertEqual(len(seen), readers.GIVE_UP)

    def test_a_service_that_is_not_set_not_there_slow_or_answers_nonsense(self):
        for url in ('', 'http://127.0.0.1:9', 'nonsense'):
            self.assertEqual(client(url, name=DOCTR).pages(DOCTR, [1]), {1: None})
        for wrong in (b'<html>', [], {'pages': []}, {'pages': {}}, {'pages': {'1': None}}, {'pages': {'1': 'x'}}, {'pages': {'1': [{'bbox': [1]}]}}, {'pages': {'1': ['x']}}):
            with service(lambda *_, wrong=wrong: (200, wrong)) as (url, _):
                self.assertEqual(client(url).pages(MINERU, [1]), {1: None}, wrong)

    def test_a_service_that_does_not_answer_in_time_is_asked_once(self):
        def hangs(*_):
            time.sleep(1)
            return 200, {}
        with service(hangs) as (url, seen):
            c = client(url, minutes=.2 / 60)
            self.assertEqual(c.pages(MINERU, list(range(1, 11))), dict.fromkeys(range(1, 11)))
            self.assertEqual(len(seen), 1)

    def test_the_readings_of_a_paper_have_a_time_limit_together(self):
        with service(lambda _, pages, __: (200, {'pages': {str(n): rows('a') for n in pages}})) as (url, seen), mock.patch.object(readers, 'ALL_MINUTES', 0):
            self.assertEqual(client(url).pages(MINERU, [1]), {1: None})
            self.assertEqual(seen, [])

    def test_a_service_that_is_loading_is_waited_for_but_not_for_ever(self):
        ready = []

        def loads(_, pages, __):
            ready.append(1)
            return (200, {'pages': {str(n): rows('a') for n in pages}}) if len(ready) > 5 else (503, {})
        with mock.patch.object(readers, 'PAUSE', .01):
            with service(loads) as (url, _):
                self.assertEqual(client(url).pages(MINERU, [1]), {1: rows('a')})
            with service(lambda *_: (503, {})) as (url, seen), mock.patch.object(readers, 'LOADING', .05):
                c = client(url)
                self.assertEqual(c.pages(MINERU, [1, 2]), {1: None, 2: None})
                asked = len(seen)
                self.assertEqual((c.pages(MINERU, [3]), len(seen)), ({3: None}, asked))
                self.assertLess(asked, 10)

    def test_a_service_that_is_slow_is_a_failure(self):
        def slow(*_):
            time.sleep(1)
            return 200, {'pages': {'1': rows('a')}}
        with service(slow) as (url, _):
            self.assertEqual(client(url, minutes=.2 / 60).pages(MINERU, [1]), {1: None})


class Jev(unittest.TestCase):
    ASKED = [Question(1, (10.0, 10.0, 100.0, 40.0), f'text {i}') for i in range(10)]

    def test_scores_in_groups_of_eight_with_the_crop_and_the_text(self):
        def answer(path, _, body):
            items = json.loads(body)['items']
            return 200, {'results': [{'case_id': i['case_id'], 'prob_yes': None if i['ocr_text'] == 'text 9' else .5} for i in reversed(items)]}
        with service(answer) as (url, seen):
            self.assertEqual(client(url, name='jev').scores(self.ASKED), [.5] * 9 + [None])
        self.assertEqual([len(s['items']) for s in seen], [8, 2])
        self.assertEqual((seen[0]['input_form'], sorted(seen[0]['items'][0])), ('ternary', ['case_id', 'category', 'image', 'ocr_text']))

    def test_what_does_not_answer_is_a_failure_not_a_score(self):
        with service(lambda *_: (500, {})) as (url, _):
            self.assertEqual(client(url, name='jev').scores(self.ASKED), [FAILED] * 10)
        said = [('scored', .9), ('precheck_reject', 0.0), ('render_error', 0.0), ('encode_error', -1.0), ('forward_error', -1.0)]
        with service(lambda *_: (200, {'results': [{'case_id': str(i), 'verdict': v, 'prob_yes': p} for i, (v, p) in enumerate(said)]})) as (url, _):
            self.assertEqual(client(url, name='jev').scores(self.ASKED[:5]), [.9, None, FAILED, FAILED, FAILED])
        with service(lambda *_: (200, {'results': [{'case_id': '0', 'prob_yes': .9}]})) as (url, _):
            self.assertEqual(client(url, name='jev').scores(self.ASKED[:2]), [.9, FAILED])
        self.assertEqual(client('', name='jev').scores(self.ASKED[:1]), [FAILED])


class Services(unittest.TestCase):
    """The /blocks operation of the MinerU service and of docTR, with their libraries replaced."""
    def setUp(self):
        doc = fitz.open()
        for _ in range(3):
            doc.new_page(width=200, height=200)
        self.pdf = doc.tobytes()

    def refuses(self, http):
        self.assertEqual(http.post('/blocks?pages=1', content=b'no').status_code, 400)
        self.assertEqual(http.post('/blocks?pages=a', content=self.pdf).status_code, 400)

    def test_mineru(self):
        made, alone = [], []

        class Document:
            page_count = 3

            def __init__(self, data):
                self.data = data
                alone.append(sys.modules['parser_service.server'].one_at_a_time.locked())

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def classify(self):
                return 'ocr'

        class Parser:
            def __init__(self, **how):
                made.append(how)

            def parse(self, path, page_range=''):
                made.append(page_range)
                return self

            def save(self, writer):
                block = {'type': 'text', 'bbox': [0, 0, 1, 1], 'content': ['at ', {'type': 'inline_equation', 'content': 'T_{c}'}, {'type': 'text', 'content': ' K'}]}
                writer.write('markdown.md', b'x')
                writer.write_string('model_output.json', json.dumps({'page_index_map': [0, 2], 'pages': [[block], [{'type': 'image', 'bbox': [0, 0, 1, 1], 'content': 'x'}, {'type': 'text'}]]}))
        names = {n: types.ModuleType(n) for n in ('mineru', 'mineru.model', 'mineru.model.runtime', 'mineru.model.runtime.device', 'mineru.parser',
                                                  'mineru.parser.mineru_parser', 'mineru.parser.writer', 'docvortex', 'docvortex.document', 'docvortex.document.pdf')}
        names['mineru.model.runtime.device'].get_device = lambda: 'cpu'
        names['mineru.parser.mineru_parser'].MinerUParser = Parser
        names['mineru.parser.writer'].DataWriter = type('DataWriter', (), {})
        names['docvortex.document.pdf'].PDFDocument = Document
        with mock.patch.dict(sys.modules, names), mock.patch('importlib.metadata.version', return_value='4.0.12'), \
                mock.patch.dict('os.environ', {'MINERU_MODEL_VLM_ENGINE': 'vllm', 'MINERU_MODEL_VLM_SERVER_URL': ''}):
            sys.modules.pop('parser_service.server', None)
            from parser_service import server
            http = TestClient(server.app)
            got = http.post('/blocks?pages=3,1,9', content=self.pdf).json()
            self.assertIn('advanced', http.get('/health').json()['tiers'])
            self.refuses(http)
        sys.modules.pop('parser_service.server', None)
        self.assertEqual(made, [{'tier': 'advanced', 'parse_mode': 'ocr', 'image_analysis': False}, '1,3'])   # the mode of the whole PDF
        self.assertEqual(alone, [True])   # PDFium is not thread-safe
        self.assertEqual(got['pages'], {'1': [{'type': 'text', 'bbox': [0, 0, 1, 1], 'text': 'at \\(T_{c}\\) K'}], '3': [{'type': 'image', 'bbox': [0, 0, 1, 1], 'text': ''}]})

    def test_doctr(self):
        word = types.SimpleNamespace
        line = word(geometry=((.1, .2), (.9, .25)), words=[word(value='two'), word(value='words')])
        calls = []

        def model(images):
            calls.append(images[0].shape)
            if len(calls) == 2:
                raise RuntimeError('no memory')
            return word(pages=[word(blocks=[word(lines=[line])])])
        with mock.patch('importlib.metadata.version', return_value='1.2.0'), mock.patch('threading.Thread'):
            sys.modules.pop('text_readers.doctr_server', None)
            from text_readers import doctr_server as server
        with mock.patch.dict(sys.modules, {'torch': None}), mock.patch.object(server.os, '_exit') as ends, self.assertLogs(server.log):
            server.load()
        ends.assert_called_once_with(1)   # Compose starts it again
        http = TestClient(server.app)
        self.assertEqual(http.post('/blocks?pages=1', content=self.pdf).status_code, 503)
        server._model.append(model)
        got = http.post('/blocks?pages=1,2,7', content=self.pdf).json()
        self.assertEqual(got, {'version': '1.2.0', 'pages': {'1': [{'bbox': [.1, .2, .9, .25], 'text': 'two words'}], '2': None}})
        self.assertEqual(calls[0], (834, 834, 3))   # 300 DPI
        self.refuses(http)


if __name__ == '__main__':
    unittest.main()
