"""Tests of making a parsing run (103-parse-specification.md, AC-P09 to AC-P16) with a fake MinerU service, and of the
line boxes (service/boxes.py; BR-X15)."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

import pypdfium2 as pdfium
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review.service import boxes, parsing, parsing_jobs  # noqa: E402
from value_review.service.app import create_app  # noqa: E402
from value_review.service.config import Config  # noqa: E402
from value_review.service.extraction import results  # noqa: E402
from value_review.tests.fake_parser import FakeParser, packed, parsed  # noqa: E402
from value_review.tests.test_service import Base  # noqa: E402
from value_review.tests.text_pdf import make_text_pdf  # noqa: E402

JOBS = '/api/v1/parsing-jobs'
PAGES = [['Table 2. Tensile results', 'Yield strength was measured as', '710 MPa at room temperature'], ['Discussion']]


class Making(Base):
    def setUp(self):
        super().setUp()
        self.fake = FakeParser()
        self.addCleanup(self.fake.close)
        self.root = Path(self.tmp.name) / 'ws'
        self.papers = self.root / 'papers' / 'tensile'
        self.papers.mkdir(parents=True)
        for n in ('2', '3', '10'):
            make_text_pdf(self.papers / f'{n}.pdf', [[f'Paper {n}', *PAGES[0]], PAGES[1]])
        self.folder = self.root / 'parsed' / 'tensile' / 'mineru today'
        self.ws = self.app(self.fake.url)

    def app(self, url):
        with mock.patch.dict(os.environ, {'VALUE_REVIEW_PARSER_URL': url}):
            app = create_app(Config(data=self.data, run_dir=self.run, pdf_dir=self.pdfs, workspace=self.root), web_dir=None)
        client = TestClient(app, base_url='http://127.0.0.1')
        self.addCleanup(client.close)
        return client

    def sha(self, n):
        return hashlib.sha256((self.papers / f'{n}.pdf').read_bytes()).hexdigest()

    def start(self, status=202, client=None, **body):
        r = (client or self.ws).post(JOBS, json={'set': 'tensile', 'name': 'mineru today', **body})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()['job'] if status == 202 else r.json()['error']['code']

    def finish(self):
        next(t for t in parsing_jobs.threading.enumerate() if t.name == 'parsing').join(30)
        return self.ws.get(JOBS).json()['job']

    def wait(self):
        self.fake.hold.set()
        return self.finish()

    def test_first_workflow(self):   # AC-P09, AC-P10
        mineru = {'configured': True, 'ready': True, 'parser': 'mineru', 'version': '4.0.12', 'device': 'Test GPU',
                  'tiers': ['flash', 'basic', 'standard', 'advanced']}
        paddle = {'configured': False, 'ready': False, 'parser': None, 'version': None, 'device': None, 'tiers': []}
        self.assertEqual(self.ws.get(JOBS).json(), {'job': None, 'service': mineru, 'services': {'mineru': mineru, 'paddle': paddle}})
        self.fake.hold.clear()
        job = self.start()
        self.assertEqual((job['running'], job['total'], job['done'], job['paper']), (True, 3, 0, '2'))
        self.assertEqual(self.start(409, name='another'), 'parsing_running')
        job = self.wait()
        self.assertEqual((job['running'], job['done'], job['failed'], job['problem']), (False, 3, {}, None))
        run = self.ws.get('/api/v1/parsing/tensile/mineru today').json()
        self.assertEqual((run['parser'], run['variant'], run['version'], run['made_here'], run['parsed'], run['unverified']),
                         ('mineru', 'advanced', '4.0.12', True, 3, 0))
        self.assertEqual([p['state'] for p in run['papers']], ['ok'] * 3)
        here = self.folder / '2'
        self.assertEqual({p.relative_to(here).as_posix() for p in here.rglob('*') if p.is_file()},
                         {'markdown.md', 'middle.json', 'lines.json', 'manifest.json', 'images/page_0_image_1.jpg'})
        manifest = json.loads((here / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual((manifest['pdf_sha256'], manifest['version']), (self.sha('2'), '4.0.12'))
        self.assertEqual(manifest['files']['lines.json'], hashlib.sha256((here / 'lines.json').read_bytes()).hexdigest())
        lines = json.loads((here / 'lines.json').read_text(encoding='utf-8'))
        self.assertEqual([li['text'] for li in lines['pages'][0]['blocks'][0]['lines']], ['Paper 2', *PAGES[0]])
        self.assertEqual(self.start(409), 'nothing_to_parse')

    def test_a_paper_that_fails_and_parsing_what_is_missing(self):   # AC-P11, AC-P12
        self.fake.fail[self.sha('3')] = 'The GPU ran out of memory.'
        self.fake.zip_for[self.sha('10')] = packed({'markdown.md': 'text only'})
        self.start()
        job = self.finish()
        self.assertEqual((job['done'], job['failed']), (1, {'3': 'The GPU ran out of memory.',
                                                           '10': 'The parser service did not answer with a parsed paper.'}))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ['2', 'run.json'])   # nothing half made
        before = (self.folder / '2' / 'manifest.json').read_bytes()
        self.fake.fail.clear()
        self.fake.zip_for.clear()
        self.assertEqual(self.start()['total'], 2)   # only the papers not there
        self.assertEqual(self.finish()['done'], 2)
        self.assertEqual((self.folder / '2' / 'manifest.json').read_bytes(), before)

    def test_stopping_keeps_what_is_done(self):   # AC-P13
        self.fake.hold.clear()
        self.start()
        self.assertTrue(self.ws.post(f'{JOBS}/stop').json()['job']['stopping'])
        job = self.wait()
        self.assertEqual((job['running'], job['done'], job['total']), (False, 1, 3))
        self.assertTrue((self.folder / '2' / 'markdown.md').is_file())
        self.assertFalse((self.folder / '3').exists())

    def test_the_service_goes_away(self):   # AC-P14
        self.fake.hold.clear()
        self.start()
        with mock.patch.object(parsing_jobs.Service, 'parse', side_effect=parsing_jobs.ParseError('The MinerU service stopped answering.', stops=True)):
            job = self.wait()
        self.assertEqual(job['problem'], 'The MinerU service stopped answering.')
        self.assertLess(len(self.fake.received), 3)

    def test_without_a_service(self):   # AC-P14
        for url, configured in (('', False), ('http://127.0.0.1:9', True), ('not a url', True)):
            client = self.app(url)
            service = client.get(JOBS).json()['service']
            self.assertEqual((service['configured'], service['ready']), (configured, False), url)
            self.assertEqual(self.start(409, client), 'parser_not_ready')
        self.assertFalse(self.folder.exists())

    def test_what_is_refused(self):   # AC-P15
        for name in ('', ' ', '..', '.x', 'a/b', 'a\\b', 'a:b', 'x' * 81, 'end.'):
            self.assertEqual(self.start(400, name=name), 'invalid_name', name)
        self.assertEqual(self.start(404, set='other'), 'set_not_found')
        self.assertEqual(self.start(404, set='..'), 'set_not_found')
        self.assertEqual(self.start(404, papers=['2', '77']), 'paper_not_found')
        self.folder.mkdir(parents=True)
        self.assertEqual(self.start(409), 'name_taken')   # copied in by hand: never written to
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.fake.received, [])

    def test_one_version_per_run(self):   # AC-P15
        self.start(papers=['2'])
        self.finish()
        self.fake.version = '5.0.0'
        self.assertEqual(self.start(409), 'other_version')

    def test_the_tier_of_a_run(self):   # AC-P19, AC-P20
        self.assertEqual(self.start(name='first')['tier'], 'advanced')   # not said: the most careful one
        self.finish()
        self.start(tier='basic', papers=['2'])
        self.finish()
        self.assertEqual(self.fake.asked, ['advanced'] * 3 + ['basic'])
        self.assertEqual(json.loads((self.folder / 'run.json').read_text(encoding='utf-8'))['variant'], 'basic')
        self.assertEqual(self.start(409, tier='standard'), 'other_tier')
        self.assertEqual(self.ws.post(JOBS, json={'set': 'tensile', 'name': 'x', 'tier': 'best'}).status_code, 400)
        self.fake.tiers = ['flash', 'basic']   # the language model is not there
        self.assertEqual(self.start(409, name='third'), 'tier_not_ready')
        self.assertFalse((self.folder.parent / 'third').exists())   # no other tier is used instead
        self.start(papers=['3'])   # a run keeps its tier, whatever is asked for new runs
        self.finish()
        self.assertEqual(self.fake.asked[-1], 'basic')
        self.assertEqual(json.loads((self.folder / '3' / 'manifest.json').read_text(encoding='utf-8'))['variant'], 'basic')

    def test_the_tier_and_the_time_limit_of_settings(self):   # AC-T13
        self.ws.put('/api/v1/settings', json={'parsing': {'tier': 'basic', 'minutes': 7}})
        with mock.patch.object(parsing_jobs.Service, 'parse', autospec=True, side_effect=parsing_jobs.ParseError('no')) as parse:
            self.assertEqual(self.start(papers=['2'])['tier'], 'basic')
            self.finish()
        self.assertEqual(parse.call_args.args[2:], ('basic', 7))

    def test_only_the_papers_chosen(self):   # AC-P21
        self.assertEqual(self.ws.get('/api/v1/parsing-sets/tensile').json()['papers'], [{'paper': n, 'title': None} for n in ('2', '3', '10')])
        self.assertEqual(self.ws.get('/api/v1/parsing-sets/other').status_code, 404)
        self.assertEqual(self.ws.post(JOBS, json={'set': 'tensile', 'name': 'x', 'papers': []}).status_code, 400)
        self.assertEqual(self.start(papers=['10', '2'])['total'], 2)
        self.assertEqual(self.finish()['done'], 2)
        papers = self.ws.get('/api/v1/parsing/tensile/mineru today').json()['papers']
        self.assertEqual({p['paper']: p['state'] for p in papers}, {'2': 'ok', '3': 'missing', '10': 'ok'})
        self.assertEqual([p['title'] for p in self.ws.get('/api/v1/parsing-sets/tensile').json()['papers']], ['A parsed paper', None, 'A parsed paper'])

    def test_deleting_a_run(self):   # AC-P22, AC-P23
        def delete(name='mineru today', status=204):
            r = self.ws.delete(f'/api/v1/parsing/tensile/{name}')
            self.assertEqual(r.status_code, status, r.text)
            return None if status == 204 else r.json()['error']['code']
        self.assertEqual(delete(status=404), 'parsing_not_found')
        self.fake.hold.clear()
        self.start(papers=['2'])
        self.assertEqual(delete(status=409), 'parsing_running')
        self.wait()
        text = (self.folder / '2' / 'markdown.md').read_bytes()
        pdfs = {p.name: p.read_bytes() for p in self.papers.iterdir()}
        with mock.patch.object(self.ws.app.state.extraction, 'reading', return_value=nullcontext(['first try'])):
            self.assertEqual(delete(status=409), 'parsing_in_use')
        for _ in range(2):   # twice with the same name: both are kept
            delete()
            self.assertFalse(self.folder.exists())
            self.assertEqual(self.ws.get('/api/v1/parsing').json()['runs'], [])
            self.assertIsNone(self.ws.get(JOBS).json()['job'])
            self.start(papers=['2'])
            self.finish()
        kept = sorted((self.root / 'parsed' / '.deleted' / 'tensile').iterdir())
        self.assertEqual([(k / '2' / 'markdown.md').read_bytes() for k in kept], [text, text])
        self.assertEqual({p.name: p.read_bytes() for p in self.papers.iterdir()}, pdfs)
        self.assertEqual(delete('.deleted', 404), 'parsing_not_found')

    def test_the_name_of_a_deleted_run_that_an_extraction_read(self):   # AC-P23
        made = self.root / 'results' / 'tensile' / 'one'
        made.mkdir(parents=True)
        (made / 'run.json').write_text('{"input": "parsed/mineru today"}', encoding='utf-8')
        self.assertEqual(self.start(409), 'name_taken')
        self.assertFalse(self.folder.exists())

    def test_names_in_the_zip_cannot_leave_the_folder(self):   # AC-P16
        files = parsed((self.papers / '2.pdf').read_bytes())
        bad = {'../evil.txt': b'x', '/evil.txt': b'x', 'images/../../evil.txt': b'x', 'images/a/b.jpg': b'x', 'C:/evil.txt': b'x', 'manifest.json': b'{}'}
        self.assertEqual(set(parsing_jobs.unpack(packed({**files, **bad}))), set(files))
        with self.assertRaises(parsing_jobs.ParseError):
            parsing_jobs.unpack(b'not a zip')

    def test_a_folder_that_exists_is_never_replaced(self):   # BR-P08
        (self.folder / '2').mkdir(parents=True)
        (self.folder / '2' / 'mine.txt').write_text('mine', encoding='utf-8')
        pdf = (self.papers / '2.pdf').read_bytes()
        files = {k: v if isinstance(v, bytes) else v.encode() for k, v in parsed(pdf).items()}
        with self.assertRaises(parsing_jobs.ParseError):
            parsing_jobs.write_paper(self.folder, '2', pdf, files, {}, '2026-12-12T00:00:00Z')
        self.assertEqual([p.name for p in self.folder.iterdir()], ['2'])
        self.assertEqual([p.name for p in (self.folder / '2').iterdir()], ['mine.txt'])


class Lines(unittest.TestCase):
    """Boxes of lines, and the quotes found with them (BR-X15, AC-X23, AC-X24)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pdf = self.root / 'papers' / 's' / '1.pdf'
        self.pdf.parent.mkdir(parents=True)
        make_text_pdf(self.pdf, PAGES)
        self.layout = {'pages': [{'page_idx': 0, 'blocks': [
            {'type': 'table', 'bbox': [0.5, 0.5, 0.9, 0.9], 'content': [{'content': '<tr><td>SS-J</td><td>0.136</td><td>0.249</td></tr>'}]},
            {'type': 'text', 'bbox': [0.05, 0.05, 0.95, 0.4], 'content': [{'type': 'text', 'content': 'Yield strength'}]}]}]}

    def places(self, saved=True):
        folder = self.root / 'run'
        (folder / '1').mkdir(parents=True, exist_ok=True)
        (folder / '1' / 'middle.json').write_text(json.dumps(self.layout), encoding='utf-8')
        if saved:
            (folder / '1' / 'lines.json').write_text(json.dumps(boxes.lines_of(str(self.pdf), self.layout)), encoding='utf-8')
        return parsing.paper_places(self.root, 's', folder, '1')

    def locate(self, quote, places, value='\u2020'):
        with results.PDFIUM:
            text = results.PdfText(self.pdf, places)
            try:
                return text.locate(1, quote, value)
            finally:
                text.close()

    def test_a_line_is_where_the_pdf_shows_it(self):
        found = boxes.lines_of(str(self.pdf), self.layout)['pages'][0]['blocks']
        self.assertEqual(found[0]['lines'], [])   # no text of the PDF is inside the table's box
        self.assertEqual([li['text'] for li in found[1]['lines']], PAGES[0])
        x0, y0, x1, y1 = found[1]['lines'][0]['bbox']
        self.assertAlmostEqual(x0, 72 / 612, delta=0.005)
        self.assertTrue(60 / 792 < y0 < 65 / 792 and 71 / 792 < y1 < 76 / 792, (y0, y1))

    def test_a_cropped_or_rotated_page_keeps_the_boxes_on_the_text(self):
        plain = boxes.lines_of(str(self.pdf), self.layout)['pages'][0]['blocks'][1]['lines'][0]['bbox']
        doc = pdfium.PdfDocument(str(self.pdf))
        doc[0].set_mediabox(0, 92, 612, 792)
        doc[0].set_cropbox(0, 92, 612, 792)   # the bottom 92 points are not shown
        doc.save(str(self.root / 'crop.pdf'))
        doc[0].set_rotation(90)
        doc.save(str(self.root / 'turned.pdf'))
        doc.close()
        everything = {'pages': [{'page_idx': 0, 'blocks': [{'type': 'text', 'bbox': [0, 0, 1, 1]}]}]}
        crop = boxes.lines_of(str(self.root / 'crop.pdf'), everything)['pages'][0]['blocks'][0]['lines'][0]['bbox']
        self.assertAlmostEqual(crop[1], plain[1] * 792 / 700, delta=0.001)
        turned = boxes.lines_of(str(self.root / 'turned.pdf'), everything)['pages'][0]['blocks'][0]['lines']
        self.assertAlmostEqual(max(li['bbox'][2] for li in turned), 1 - crop[1], delta=0.001)   # the top is now at the right
        with results.PDFIUM:
            text = results.PdfText(self.root / 'crop.pdf')
            box = text.find(1, 'Table 2')
            text.close()
        self.assertAlmostEqual(box[1], crop[1], delta=0.001)   # the plain search follows the same rule

    def test_quotes(self):   # AC-X23
        places = self.places()
        self.assertEqual(self.locate('Yield strength', places)[2], 'exact')
        self.assertEqual(self.locate('measured–as 710 MPa', None)[2], 'not_found')
        page, box, quality = self.locate('measured–as 710 MPa', places)   # other signs, and over two lines
        lines = [li['bbox'] for li in boxes.lines_of(str(self.pdf), self.layout)['pages'][0]['blocks'][1]['lines']]
        self.assertEqual((page, quality, box), (1, 'lines', boxes.union(lines[1:3])))
        self.assertEqual(self.locate('SS-J 0.136 0.249', places), (1, [0.5, 0.5, 0.9, 0.9], 'block'))   # its table
        self.assertEqual(self.locate('0.13', places)[2], 'not_found')   # too short to be sure
        self.assertEqual(self.locate('never in this paper', places)[2], 'not_found')

    def test_a_run_copied_in_without_lines(self):   # AC-X24
        self.assertEqual(self.locate('measured–as 710 MPa', self.places(saved=False))[2], 'lines')
        self.assertFalse((self.root / 'run' / '1' / 'lines.json').exists())
        (self.root / 'run' / '1' / 'lines.json').write_text('{"schema": "tensile-lines/1", "pages": 3}', encoding='utf-8')
        self.assertIsNone(parsing.paper_places(self.root, 's', self.root / 'run', '1'))   # broken: the plain search is left


if __name__ == '__main__':
    unittest.main()
