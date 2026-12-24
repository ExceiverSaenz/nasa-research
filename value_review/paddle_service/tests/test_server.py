"""One PDF through the whole Paddle service with its model replaced: what the zip has, with the reading services answering
or not (108, AC-D15, AC-D16). No Paddle and no GPU.

Run from value_review/: python -B -m unittest discover -s paddle_service/tests -t .
"""
import importlib
import io
import json
import sys
import types
import unittest
import zipfile
from unittest import mock

import fitz
from fastapi.testclient import TestClient

from paddle_service.tests.test_readers import service

W, H = 1700, 2200   # 612 x 792 points at 200 DPI
GOOD = 'The specimens were machined from the plate along the rolling direction.'
PRINTED = 'The yield strength was 510 MPa after irradiation at room temperature.'
READ = PRINTED.replace('510', '570')


def points(box):
    return [v / W if i % 2 == 0 else v / H for i, v in enumerate(box)]


BOXES = [(180, 250, 1300, 300), (180, 550, 1300, 600)]


class Result:
    def __init__(self, res):
        self.json = {'res': res}

    def __getitem__(self, key):
        return [types.SimpleNamespace(label=b['block_label'], content=b['block_content']) for b in self.json['res'][key]]


class Pipe:
    """PaddleOCRVL as the service uses it."""
    def __init__(self, spotting_fails=False):
        self.spotting_fails = spotting_fails

    def predict(self, source, **how):
        if how.get('prompt_label') != 'spotting':
            return [Result({'page_index': 0, 'width': W, 'height': H, 'parsing_res_list': [
                {'block_label': 'text', 'block_content': t, 'block_bbox': list(b), 'group_id': i} for i, (t, b) in enumerate(zip((GOOD, READ), BOXES, strict=True))]})]
        if self.spotting_fails:
            raise RuntimeError('no memory')
        return [Result({'page_index': None, 'width': W, 'height': H, 'spotting_res': {
            'rec_polys': [[[b[0] + 5, b[1] + 5], [b[2], b[1] + 5], [b[2], b[3] - 5], [b[0] + 5, b[3] - 5]] for b in BOXES], 'rec_texts': [GOOD, PRINTED]}})]

    def restructure_pages(self, res, **_):
        return [types.SimpleNamespace(markdown={'markdown_texts': f'{GOOD}\n\n{READ}', 'markdown_images': {}})]


def paper():
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((68, 103), GOOD, fontsize=11)
    page.insert_text((68, 211), PRINTED, fontsize=11)
    return doc.tobytes()


def server(**urls):
    """The service's module, freshly loaded with these variables."""
    env = {f'PADDLE_{k.upper()}_URL': urls.get(k, '') for k in ('model', 'teleocr', 'mineru_vl', 'chandra', 'mineru', 'doctr', 'jev')}
    with mock.patch.dict('os.environ', env), mock.patch('importlib.metadata.version', return_value='3.8.0'), mock.patch('threading.Thread'):
        sys.modules.pop('paddle_service.server', None)
        module = importlib.import_module('paddle_service.server')
    module.state['model'] = True
    return module


def parse(module, pipe=None):
    module._pipe.append(pipe or Pipe())
    answer = TestClient(module.app).post('/parse?tier=vl-1.8', content=paper())
    if answer.status_code != 200:
        raise AssertionError(answer.text)
    with zipfile.ZipFile(io.BytesIO(answer.content)) as z:
        return {n: z.read(n).decode() for n in z.namelist()}


class Whole(unittest.TestCase):
    def test_a_paper_with_its_readings(self):
        def answer(path, pages, body):
            if path == '/blocks':
                return 200, {'pages': {str(n): [{'type': 'text', 'bbox': points(b), 'text': t} for b, t in zip(BOXES, (GOOD, PRINTED), strict=True)] for n in pages}}
            return 200, {'results': [{'case_id': i['case_id'], 'prob_yes': .02 if '570' in i['ocr_text'] else .98} for i in json.loads(body)['items']]}
        with service(answer) as (url, seen):
            files = parse(server(mineru=url, doctr=url, jev=url))
        self.assertEqual(sorted(files), ['markdown.md', 'middle.json', 'tables.json', 'text.json', 'text_trace.json'])
        self.assertIn(READ, files['markdown.md'])   # Paddle's text, never changed
        self.assertEqual([b['content'] for b in json.loads(files['middle.json'])['pages'][0]['blocks']], [GOOD, READ])
        self.assertEqual(json.loads(files['middle.json'])['metadata']['producer']['version'], '1.8+paddleocr-3.8.0+s10')
        text, trace = json.loads(files['text.json']), json.loads(files['text_trace.json'])
        self.assertEqual([(b['block'], b['codes'], b['reason'], b['text']) for b in text['blocks']],
                         [(1, ['CIF'], 'figures differ from the PDF text: "7" / "1"', READ)])
        self.assertEqual([(t['doubt'], bool(t['needed'])) for t in trace['blocks']], [(False, False), (True, True)])
        self.assertTrue(seen)

    def test_a_paper_with_every_service_down_and_no_spotting(self):
        for urls in ({}, {k: 'http://127.0.0.1:9' for k in ('mineru', 'doctr', 'jev')}):
            files = parse(server(**urls), Pipe(spotting_fails=True))
            text = json.loads(files['text.json'])
            self.assertEqual([b['block'] for b in text['blocks']], [1])
            self.assertIn('NC', text['blocks'][0]['codes'])
            self.assertIn(READ, files['markdown.md'])

    def test_health_says_which_readings_can_be_asked(self):
        module = server(jev='http://jev')
        module.state['text_readers']['jev'] = True
        with mock.patch.dict(sys.modules, {'paddle': types.SimpleNamespace(device=types.SimpleNamespace(get_device=lambda: 'cpu'))}):
            got = TestClient(module.app).get('/health').json()
        self.assertEqual(got['text_readers'], {'mineru': {'configured': False, 'ready': False}, 'doctr': {'configured': False, 'ready': False},
                                               'jev': {'configured': True, 'ready': True}})
        answers = {'http://m/health': {'tiers': ['flash', 'advanced']}, 'http://d/health': {'ready': False}, 'http://j/healthz': {}}
        with mock.patch.object(module.httpx, 'get', side_effect=lambda u, timeout: types.SimpleNamespace(status_code=200, json=lambda: answers[u])):
            self.assertEqual([module.text_reader_ready(n, u) for n, u in (('mineru', 'http://m'), ('doctr', 'http://d'), ('jev', 'http://j'))], [True, False, True])


if __name__ == '__main__':
    unittest.main()
