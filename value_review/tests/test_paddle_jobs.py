"""Tests of making a parsing run with Paddle beside MinerU (107-paddle-specification.md, AC-D07 to AC-D09; ADR-049),
with fake services."""
import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review.service.app import create_app  # noqa: E402
from value_review.service.config import Config  # noqa: E402
from value_review.tests.fake_parser import FakeParser, packed, parsed  # noqa: E402
from value_review.tests.test_service import Base  # noqa: E402
from value_review.tests.text_pdf import make_text_pdf  # noqa: E402

JOBS = '/api/v1/parsing-jobs'


class PaddleRuns(Base):
    def setUp(self):
        super().setUp()
        self.mineru, self.paddle = FakeParser(), FakeParser('paddleocr-vl')
        self.addCleanup(self.mineru.close)
        self.addCleanup(self.paddle.close)
        self.root = Path(self.tmp.name) / 'ws'
        papers = self.root / 'papers' / 'tensile'
        papers.mkdir(parents=True)
        for n in ('2', '3'):
            make_text_pdf(papers / f'{n}.pdf', [[f'Paper {n}', 'Table 1. Tensile results']])
        self.ws = self.app({'VALUE_REVIEW_PARSER_URL': self.mineru.url, 'VALUE_REVIEW_PADDLE_URL': self.paddle.url})

    def app(self, env):
        with mock.patch.dict(os.environ, env):
            app = create_app(Config(data=self.data, run_dir=self.run, pdf_dir=self.pdfs, workspace=self.root), web_dir=None)
        client = TestClient(app, base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        return client

    def start(self, status=202, client=None, **body):
        r = (client or self.ws).post(JOBS, json={'set': 'tensile', 'name': 'paddle today', **body})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()['job'] if status == 202 else r.json()['error']['code']

    def finish(self):
        for _ in range(400):
            job = self.ws.get(JOBS).json()['job']
            if not job['running']:
                return job
            self.wait_a_little()
        self.fail('the job did not end')

    def wait_a_little(self):
        import time
        time.sleep(.05)

    def test_both_services_are_shown(self):
        services = self.ws.get(JOBS).json()['services']
        self.assertEqual((services['paddle']['parser'], services['paddle']['tiers']), ('paddleocr-vl', ['vl-1.8']))
        self.assertEqual(services['mineru']['tiers'], ['flash', 'basic', 'standard', 'advanced'])

    def test_a_paddle_run(self):   # AC-D07, AC-D09
        job = self.start(parser='paddle', papers=['2'])
        self.assertEqual((job['parser'], job['tier']), ('paddle', 'vl-1.8'))
        job = self.finish()
        self.assertEqual((job['done'], job['failed'], job['problem']), (1, {}, None))
        self.assertEqual((self.paddle.asked, self.mineru.asked), (['vl-1.8'], []))
        folder = self.root / 'parsed' / 'tensile' / 'paddle today'
        run = json.loads((folder / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual((run['parser'], run['variant'], run['version']), ('paddleocr-vl', 'vl-1.8', '1.8+paddleocr-3.8.0+s10'))
        manifest = json.loads((folder / '2' / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(sorted(manifest['files']), ['images/page_0_image_1.jpg', 'lines.json', 'markdown.md', 'middle.json', 'tables.json', 'text.json', 'text_trace.json'])
        self.assertEqual(json.loads((folder / '2' / 'tables.json').read_text(encoding='utf-8'))['schema'], 'paddle-tables/1')
        detail = self.ws.get('/api/v1/parsing/tensile/paddle today/papers/2').json()
        self.assertEqual(detail['table_check'], {'tables': 0, 'readers': [], 'corrected': 0, 'checked': 0, 'removed_rows': 0,
                                                 'marked': 0, 'marked_cells': []})
        self.assertEqual(detail['text_check'], {'checked': 0, 'marked': 0, 'without_source': 0, 'marked_blocks': []})
        # papers added later go to Paddle without saying it (BR-D07)
        self.start(papers=['3'])
        self.assertEqual(self.finish()['done'], 1)
        self.assertEqual(self.paddle.asked, ['vl-1.8', 'vl-1.8'])

    def test_a_paddle_run_takes_no_other_parser(self):   # AC-D08
        self.start(parser='paddle', papers=['2'])
        self.finish()
        self.assertEqual(self.start(409, parser='mineru', papers=['3']), 'other_version')
        self.assertFalse((self.root / 'parsed' / 'tensile' / 'paddle today' / '3').exists())

    def test_a_run_made_with_the_earlier_text_check_takes_no_paper_of_this_one(self):   # AC-D17, BR-P08
        self.paddle.version = '1.8+paddleocr-3.8.0'
        self.start(parser='paddle', papers=['2'])
        self.finish()
        self.paddle.version = '1.8+paddleocr-3.8.0+s10'
        self.assertEqual(self.start(409, papers=['3']), 'other_version')

    def test_a_mineru_run_takes_no_paddle(self):
        self.start(parser='mineru', tier='flash', papers=['2'])
        self.finish()
        self.assertEqual(self.start(409, parser='paddle', papers=['3']), 'other_version')

    def test_the_table_check_of_a_paper(self):   # BR-D06
        # chandra answered its health check but failed on the page: it took part in no table
        report = {'schema': 'paddle-tables/1', 'readers': {'teleocr': 'XingChen-AGI/TeleOCR', 'mineru': 'm', 'chandra': 'c'},
                  'tables': [{'page': 3, 'block': 7, 'source': 'pdf', 'readers': ['teleocr', 'mineru'], 'readers_failed': ['chandra'], 'removed_rows': [0], 'cells': [
                      {'row': 1, 'col': 2, 'paddle': '5l0', 'final': '510', 'state': 'corrected', 'by': 'vote', 'reason': 'r'},
                      {'row': 2, 'col': 2, 'paddle': '61O', 'final': '61O', 'state': 'marked', 'by': None, 'reason': 'figure not in the PDF text: 61'},
                      {'row': 3, 'col': 1, 'paddle': 'x', 'final': 'x', 'state': 'checked', 'by': 'unanimity', 'reason': ''}]}]}
        pdf = (self.root / 'papers' / 'tensile' / '2.pdf').read_bytes()
        files = parsed(pdf, 'paddleocr-vl', '1.8+paddleocr-3.8.0+s10')
        files['tables.json'] = json.dumps(report)
        self.paddle.zip_for[hashlib.sha256(pdf).hexdigest()] = packed(files)
        self.start(parser='paddle', papers=['2'])
        self.finish()
        check = self.ws.get('/api/v1/parsing/tensile/paddle today/papers/2').json()['table_check']
        self.assertEqual(check, {'tables': 1, 'readers': ['mineru', 'teleocr'], 'corrected': 1, 'checked': 1, 'removed_rows': 1, 'marked': 1,
                                 'marked_cells': [{'page': 3, 'row': 2, 'col': 2, 'text': '61O', 'reason': 'figure not in the PDF text: 61'}]})

    def test_the_text_check_of_a_paper(self):   # BR-D11: the marked blocks, least sure first
        report = {'schema': 'paddle-text/2', 'checked': 40, 'blocks': [
            {'page': 1, 'block': 2, 'bbox': [0, 0, 1, .1], 'type': 'text', 'source': 'pdf', 'codes': ['LET'], 'reason': 'letters differ', 'text': 'a', 'confidence': .91},
            {'page': 2, 'block': 0, 'bbox': [0, 0, 1, .1], 'type': 'header', 'source': 'none', 'codes': ['SF'], 'reason': 'no second source for this block', 'text': 'b', 'confidence': None},
            {'page': 3, 'block': 4, 'bbox': [0, 0, 1, .1], 'type': 'text', 'source': 'pdf', 'codes': ['CIF'], 'reason': 'figures differ', 'text': 'c', 'confidence': .12}]}
        pdf = (self.root / 'papers' / 'tensile' / '2.pdf').read_bytes()
        files = parsed(pdf, 'paddleocr-vl', '1.8+paddleocr-3.8.0+s10')
        files['text.json'] = json.dumps(report)
        self.paddle.zip_for[hashlib.sha256(pdf).hexdigest()] = packed(files)
        self.start(parser='paddle', papers=['2'])
        self.finish()
        check = self.ws.get('/api/v1/parsing/tensile/paddle today/papers/2').json()['text_check']
        self.assertEqual((check['checked'], check['marked'], check['without_source']), (40, 3, 1))
        self.assertEqual([(b['page'], b['confidence']) for b in check['marked_blocks']], [(3, .12), (1, .91), (2, None)])
        self.assertIsNone(self.ws.get('/api/v1/parsing/tensile/paddle today/papers/2').json()['table_check'])   # this answer had none

    def test_tiers_belong_to_their_parser(self):
        self.assertEqual(self.start(409, parser='paddle', tier='flash'), 'other_tier')
        self.assertEqual(self.start(409, parser='mineru', tier='vl-1.8'), 'other_tier')

    def test_paddle_not_set_or_not_ready(self):
        alone = self.app({'VALUE_REVIEW_PARSER_URL': self.mineru.url, 'VALUE_REVIEW_PADDLE_URL': ''})
        self.assertEqual(self.start(409, client=alone, parser='paddle'), 'parser_not_ready')
        self.paddle.tiers = []   # the model is not answering
        self.assertEqual(self.start(409, parser='paddle'), 'tier_not_ready')


if __name__ == '__main__':
    unittest.main()
