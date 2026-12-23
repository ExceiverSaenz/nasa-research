"""From the PDFs to the CSV with MinerU's Flash tier: Parsing, Extraction, Review, Normalize and Results together.

The parser is the local fake, but it answers with what the real Flash gave for two invented papers (data/flash/). The
model is the local fake provider. Paper 2 has text, 5 is a scan and 20 is never parsed.
"""
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review import schemas  # noqa: E402
from value_review.domain.state import empty_state  # noqa: E402
from value_review.service import boxes, parsing  # noqa: E402
from value_review.service.app import create_app  # noqa: E402
from value_review.service.config import Config  # noqa: E402
from value_review.tests.fake_parser import FakeParser  # noqa: E402
from value_review.tests.test_extraction_runs import API, SONNET, ExtractionBase  # noqa: E402

DATA = Path(__file__).parent / 'data' / 'flash'
YS, UTS = 'yield_strength', 'ultimate_tensile_strength'
AT = '2026-12-13T10:00:00Z'


def value(field, record, text, unit, page, quote):
    return {'field_id': field, 'record_ids': [record], 'value': text, 'unit': unit, 'page': page, 'quote': quote, 'flags': [], 'notes': ''}


def answer(records, *values):
    return {'records': [{'record_id': r, 'label': r, 'condition': ''} for r in records], 'values': list(values),
            'completion': {'status': 'complete', 'notes': ''}}


TEXT_ANSWER = answer(['SS-J', 'SS-Mini'],
                     value(YS, 'SS-J', '710', 'MPa', 1, 'Yield strength 710 MPa was measured on the first specimen'),
                     value(UTS, 'SS-J', '845', 'MPa', 2, 'SS-J 0.50 710 845 18.2'),
                     value(YS, 'SS-Mini', '655', 'MPa', 2, 'SS-Mini 0.25 655 790 14.7'),
                     value(UTS, 'SS-Mini', '791.5', 'MPa', 2, 'these words are on no page'))
SCAN_ANSWER = answer(['Alloy_A'], value(YS, 'Alloy_A', '257.5', 'MPa', 1, 'Alloy_A   0.1   257.5  340.5'))


class FlashOutput(unittest.TestCase):
    """What the code does with the real text and layout of Flash, with no service."""
    def parsed(self, name):
        with zipfile.ZipFile(DATA / f'{name}.zip') as archive:
            return archive.read('markdown.md').decode('utf-8'), json.loads(archive.read('middle.json'))

    def places(self, name):
        text, layout = self.parsed(name)
        return boxes.Places(layout, boxes.lines_of(str(DATA / f'{name}.pdf'), layout), parsing.block_strings)

    def test_every_page_is_marked_where_it_begins(self):   # WB-01, BB-04
        text, layout = self.parsed('text')
        marked, n = parsing.mark_pages(text, layout)
        self.assertEqual(n, 4)
        pages = re.split(r'<!-- page \d -->\s', marked)
        self.assertEqual(pages[0], '')
        self.assertTrue(pages[1].startswith('# Tensile tests of an invented'))
        self.assertTrue(pages[2].startswith('Table 1. Tensile results'))
        self.assertTrue(pages[3].startswith('![](images/page_2_image_1.jpg)'))   # and its caption after it
        self.assertIn('Fig. 1. Stress and strain curve', pages[3])
        self.assertTrue(pages[4].startswith('Table 2. Tensile results'))
        marked, n = parsing.mark_pages(*self.parsed('scan'))
        self.assertEqual((n, marked[:24]), (1, '<!-- page 1 -->\nTable 2.'))

    def test_a_row_of_a_table_has_a_box(self):   # WB-04, BB-05
        places = self.places('text')
        box, quality = places.find(2, '| SS-Mini | 0.25 | 655 | 790 | 14.7 |')
        self.assertEqual(quality, 'lines')
        self.assertLess(box[3] - box[1], 0.03)   # that row, not the table
        self.assertIsNone(places.find(2, 'SS-Mini 0.25 655 790 99.9'))
        scan = self.places('scan')   # the picture has no lines: the box is the whole table
        _text, layout = self.parsed('scan')
        table = next(b for b in layout['pages'][0]['blocks'] if b['type'] == 'table')
        self.assertEqual(scan.find(1, 'Alloy_A 0.1 257.5 340.5'), (table['bbox'], 'block'))

    def test_a_less_than_sign_is_not_a_tag(self):
        text = 'the fit for strains 0.015 < e < 0.06 gives R<sup>2</sup> > 0.99 in every case'
        layout = {'pages': [{'page_idx': 0, 'blocks': [{'type': 'text', 'bbox': [0, 0, 1, 1], 'content': text}]}]}
        lines = {'pages': [{'page': 1, 'blocks': [{'index': 0, 'bbox': [0, 0, 1, 1], 'lines': []}]}]}
        self.assertEqual(boxes.Places(layout, lines, parsing.block_strings).find(1, 'strains 0.015 < e < 0.06 gives R2'), ([0, 0, 1, 1], 'block'))


class Workflow(ExtractionBase):
    def setUp(self):
        self.parser = FakeParser()
        self.addCleanup(self.parser.close)
        super().setUp()
        for old in self.papers.glob('*.pdf'):
            old.unlink()
        for paper, name in (('2', 'text'), ('5', 'scan'), ('20', 'text')):
            shutil.copy(DATA / f'{name}.pdf', self.papers / f'{paper}.pdf')
            self.parser.zip_for[hashlib.sha256((DATA / f'{name}.pdf').read_bytes()).hexdigest()] = (DATA / f'{name}.zip').read_bytes()
        self.c.app.state.extraction.backoff = 0
        self.fake.requests.clear()
        self.fake.failures.clear()
        self.addCleanup(setattr, self.fake, 'answer', self.fake.answer)
        self.fake.answer = lambda _sha: SCAN_ANSWER if 'Alloy_A   0.1' in self.fake.requests[-1]['paper_text'] else TEXT_ANSWER
        now = self.c.get('/api/v1/settings').json()['extraction']
        r = self.c.put('/api/v1/settings', json={'extraction': {**now, 'parallel': 1, 'retries': 1}})   # one by one, so the fake knows the paper
        self.assertEqual(r.status_code, 200, r.text)

    def app(self, workspace='default'):
        with mock.patch.dict(os.environ, {'VALUE_REVIEW_PARSER_URL': self.parser.url}):
            root = self.root if workspace == 'default' else workspace
            return TestClient(create_app(Config(data=self.data, run_dir=self.run, pdf_dir=self.pdfs, workspace=root), web_dir=None), base_url='http://127.0.0.1')

    def parse(self, papers=('2', '5'), tier='flash', name='quick'):
        r = self.c.post('/api/v1/parsing-jobs', json={'set': 'tensile', 'name': name, 'tier': tier, 'papers': list(papers)})
        self.assertEqual(r.status_code, 202, r.text)
        end = time.monotonic() + 20
        while (job := self.c.get('/api/v1/parsing-jobs').json()['job'])['running']:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        self.assertEqual(job['failed'], {})
        return self.root / 'parsed' / 'tensile' / name

    def draft(self, name='Quick run', **extra):
        run = self.new_run(name=name, **{'input': 'parsed/quick', **extra})
        base = f'{API}/runs/{run["id"]}'
        r = self.c.post(f'{base}/prompt/versions', json={'text': 'Extract it.'}, headers={'If-Match': '"0"'})
        self.assertEqual(r.status_code, 201, r.text)
        return run, base

    def launch(self, base, papers=None):
        r = self.c.post(f'{base}/launch', json={'papers': papers} if papers else {})
        self.assertEqual(r.status_code, 202, r.text)
        self.assertTrue(self.c.app.state.extraction.launcher.wait_idle(30))
        return r.json()['queued']

    def sid(self, folder='quick-run'):
        rows = [r for s in self.c.get('/api/v1/workspace').json()['sets'] for r in s['runs']]
        return next(r['source_id'] for r in rows if r['name'] == folder)

    def open(self, paper, sid=None):
        r = self.c.get(f'/api/v1/sources/{sid or self.sid()}/papers/{paper}')
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def submit(self, paper, decisions, match=0):
        """``decisions``: {(field, value): (status, extra)}."""
        body = self.open(paper)
        state = empty_state()
        for o in body['original']['observations']:
            verdict = decisions.get((o['feature_id'], o['value']))
            if verdict:
                state['decisions'][o['observation_id']] = {'verdict': verdict[0], 'note': '', 'by': 'Expert reviewer', 'at': AT, **verdict[1]}
        self.assertEqual(len(state['decisions']), len(decisions))
        r = self.c.post(f'/api/v1/sources/{self.sid()}/papers/{paper}/versions', json={'state': state}, headers={'If-Match': f'"{match}"'})
        self.assertEqual(r.status_code, 201, r.text)

    def table(self):
        text = self.c.get(f'/api/v1/normalize/{self.sid()}/results.csv').content.decode('utf-8-sig')
        return list(csv.DictReader(io.StringIO(text)))

    def manifest(self, folder='quick-run'):
        data = json.loads((self.root / 'results' / 'tensile' / folder / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(schemas.errors('run-manifest', data), [])
        return data

    def test_from_the_pdf_to_the_csv(self):   # IT-02, BB-01, 03, 04, 05, 07, 09
        folder = self.parse()
        self.assertEqual(self.parser.asked, ['flash', 'flash'])
        self.assertEqual(json.loads((folder / 'run.json').read_text(encoding='utf-8'))['variant'], 'flash')
        states = {p['paper']: p['state'] for p in self.c.get('/api/v1/parsing/tensile/quick').json()['papers']}
        self.assertEqual(states, {'2': 'ok', '5': 'ok', '20': 'missing'})

        _run, base = self.draft()
        self.assertEqual(self.launch(base), ['2', '5'])
        sent = [r for r in self.fake.requests if r.get('paper_text')]
        self.assertEqual([r['pdf_bytes'] for r in sent], [0, 0])
        manifest = self.manifest()
        self.assertEqual((manifest['input'], manifest['input_tier']), ('parsed/quick', 'flash'))
        text = sent[0]['paper_text'].removeprefix('<paper>\n').removesuffix('\n</paper>')
        self.assertEqual(manifest['papers']['2']['text_sha256'], hashlib.sha256(text.encode('utf-8')).hexdigest())

        body = self.open('2')
        self.assertEqual(body['input_tier'], 'flash')
        found = {(o['feature_id'], o['value']): o for o in body['original']['observations']}
        places = {k: [(e['page'], e['location_quality']) for e in o['evidence']] for k, o in found.items()}
        self.assertEqual(places[YS, '710'], [(1, 'exact')])
        self.assertEqual(places[UTS, '845'][0][0], 2)
        self.assertIn(places[UTS, '845'][0][1], ('exact', 'lines'))
        flagged = [k for k, o in found.items() if body['checks'].get(o['observation_id'], {}).get('action')]
        self.assertEqual(flagged, [(UTS, '791.5')])   # only the quote that is on no page: the notice adds no check
        scan = self.open('5')
        self.assertEqual([(e['page'], e['location_quality']) for o in scan['original']['observations'] for e in o['evidence']], [(1, 'block')])

        self.submit('2', {(YS, '710'): ('accepted', {}), (UTS, '845'): ('corrected', {'value': '846', 'unit': 'MPa'}),
                          (YS, '655'): ('accepted', {}), (UTS, '791.5'): ('rejected', {'note': 'Not in the paper'})})
        self.submit('5', {(YS, '257.5'): ('accepted', {})})
        rows = {(r['paper'], r['record']): r for r in self.table()}
        self.assertEqual(sorted(rows), [('2', 'SS-J'), ('2', 'SS-Mini'), ('5', 'Alloy_A')])
        ys, uts = 'Yield strength', 'Ultimate tensile strength'
        self.assertEqual([(r['Yield strength'], r['Ultimate tensile strength']) for r in (rows[k] for k in sorted(rows))],
                         [('710 MPa', '846 MPa'), ('655 MPa', ''), ('257.5 MPa', '')])   # corrected as typed, rejected left out

    def test_a_value_from_a_marked_table_cell(self):   # BR-D10: Paddle's table check could not confirm the cell
        folder = self.parse(('2',))
        _run, base = self.draft()
        self.launch(base)
        cell = {'row': 1, 'col': 1, 'paddle': '710', 'final': '710', 'state': 'marked', 'by': None, 'reason': 'rule R4'}
        (folder / '2' / 'tables.json').write_text(json.dumps({'schema': 'paddle-tables/1', 'readers': {}, 'tables': [
            {'page': 1, 'block': 0, 'bbox': [0, 0, 1, 1], 'source': 'pdf', 'readers': [], 'removed_rows': [], 'cells': [cell]}]}), encoding='utf-8')
        body = self.open('2')
        found = {(o['feature_id'], o['value']): body['checks'].get(o['observation_id']) for o in body['original']['observations']}
        self.assertEqual(found[YS, '710'], {'action': ['table:cell_unchecked'],
                                            'table_cells': [{'page': 1, 'row': 1, 'col': 1, 'text': '710', 'reason': 'rule R4'}]})
        self.assertIsNone(found[YS, '655'])
        listed = next(p for p in self.c.get(f'/api/v1/sources/{self.sid()}/papers').json() if p['paper'] == '2')
        self.assertEqual(listed['needs_check'], 2)   # 710 and the quote on no page
        self.assertEqual(self.c.delete('/api/v1/parsing/tensile/quick').status_code, 204)   # the run is gone: so are its marks
        self.assertNotIn('table_cells', json.dumps(self.open('2')['checks']))

    def test_a_value_from_a_marked_text_block(self):   # BR-D12: Paddle's text check could not confirm the block
        folder = self.parse(('2',))
        _run, base = self.draft()
        self.launch(base)
        block = {'page': 1, 'block': 3, 'bbox': [0, 0, 1, 1], 'type': 'text', 'source': 'pdf', 'codes': ['CIF'],
                 'reason': 'figures differ from the PDF text: "710" / "71O"', 'text': 'The yield strength was 710 MPa.', 'confidence': 0.42}
        (folder / '2' / 'text.json').write_text(json.dumps({'schema': 'paddle-text/1', 'checked': 5, 'blocks': [block]}), encoding='utf-8')
        body = self.open('2')
        found = {(o['feature_id'], o['value']): body['checks'].get(o['observation_id']) for o in body['original']['observations']}
        self.assertEqual(found[YS, '710'], {'action': ['text:block_unchecked'], 'text_blocks': [
            {'page': 1, 'type': 'text', 'source': 'pdf', 'reason': block['reason'], 'confidence': 0.42}]})
        self.assertIsNone(found[YS, '655'])
        self.assertEqual(self.c.delete('/api/v1/parsing/tensile/quick').status_code, 204)   # the run is gone: so are its marks
        self.assertNotIn('text_blocks', json.dumps(self.open('2')['checks']))

    def test_papers_that_cannot_be_read(self):   # IT-03, BB-06, WB-03
        folder = self.parse(('2', '5', '20'))
        (folder / '5' / 'markdown.md').write_text(' \n', encoding='utf-8')
        with open(self.papers / '20.pdf', 'ab') as pdf:
            pdf.write(b'\n% a new edition')
        run, base = self.draft()
        self.assertEqual(self.launch(base), ['2', '5'])   # 20 changed after it was parsed
        rows = {p['paper']: p for p in self.c.get(f'{base}/papers').json()['papers']}
        self.assertEqual([rows[p]['status'] for p in ('2', '5', '20')], ['done', 'failed', 'not_parsed'])
        self.assertIn('is empty', rows['5']['error'])
        self.assertEqual(len([r for r in self.fake.requests if r.get('paper_text') is not None]), 1)
        self.assertEqual([p['paper'] for p in self.c.get(f'/api/v1/sources/{self.sid()}/papers').json()], ['2'])
        self.assertEqual(list(self.manifest()['papers']), ['2'])

    def test_a_failure_of_the_model_and_retry(self):   # IT-04
        self.parse()
        _run, base = self.draft()
        self.fake.failures.extend([500, 500])
        self.launch(base)
        done = self.root / 'results' / 'tensile' / 'quick-run' / '5-pdf_with_feature_guide.json'
        before = done.read_bytes()
        self.assertEqual(list(self.manifest()['papers']), ['5'])
        self.assertEqual(self.c.post(f'{base}/papers/2/retry').status_code, 202)
        self.assertTrue(self.c.app.state.extraction.launcher.wait_idle(30))
        manifest = self.manifest()
        self.assertEqual((sorted(manifest['papers']), manifest['input_tier'], done.read_bytes()), (['2', '5'], 'flash', before))

    def test_the_parsing_run_is_deleted_afterwards(self):   # IT-05, BR-R10
        self.parse(('2',))
        _run, base = self.draft()
        self.launch(base)
        self.submit('2', {(YS, '710'): ('accepted', {})})
        rows, version = self.table(), self.c.get(f'/api/v1/sources/{self.sid()}/papers/2/versions/1').json()
        self.assertEqual(self.c.delete('/api/v1/parsing/tensile/quick').status_code, 204)
        self.assertEqual(self.open('2')['input_tier'], 'flash')
        self.assertEqual((self.table(), self.c.get(f'/api/v1/sources/{self.sid()}/papers/2/versions/1').json()), (rows, version))
        r = self.c.post('/api/v1/parsing-jobs', json={'set': 'tensile', 'name': 'quick', 'tier': 'basic', 'papers': ['2']})
        self.assertEqual((r.status_code, r.json()['error']['code']), (409, 'name_taken'))

    def test_what_else_an_extraction_can_read(self):   # BB-08, WB-06
        self.parse(('2',), tier='basic')
        _run, base = self.draft()
        self.launch(base)
        self.assertEqual(self.open('2')['input_tier'], 'basic')
        path = self.root / 'results' / 'tensile' / 'quick-run' / 'run.json'
        old = json.loads(path.read_text(encoding='utf-8'))   # a run made before the tier was kept
        path.write_text(json.dumps({k: v for k, v in old.items() if k != 'input_tier'}), encoding='utf-8')
        body = self.open('2')
        self.assertEqual((body['input_tier'], body['schema_problem']), (None, None))
        (self.root / 'parsed' / 'tensile' / 'quick' / 'run.json').unlink()   # a parsing run copied in, with no tier
        _run, base = self.draft(name='Copied in')
        self.launch(base)
        self.assertNotIn('input_tier', self.manifest('copied-in'))
        self.fake.answer = lambda _sha: TEXT_ANSWER
        _run, base = self.draft(name='From the PDF', input='pdf')
        self.launch(base, ['2'])
        manifest = self.manifest('from-the-pdf')
        self.assertEqual((manifest['input'], 'input_tier' in manifest, self.open('2', self.sid('from-the-pdf'))['input_tier']), ('pdf', False, None))

    def test_a_paper_corrected_after_its_values_were_validated(self):   # IT-06, BB-10
        self.parse(('2',))
        _run, base = self.draft()
        self.launch(base)
        self.submit('2', {(YS, '710'): ('accepted', {}), (YS, '655'): ('accepted', {})})
        url = f'/api/v1/normalize/{self.sid()}'
        r = self.c.post(f'{url}/rules/{YS}/versions', json={'decision': 'norm', 'text': 'Copy the number.'}, headers={'If-Match': '"0"'})
        self.assertEqual(r.status_code, 201, r.text)

        def numbers():
            return [v for row in self.table() for k, v in row.items() if k.startswith('Yield strength') and re.match(r'\d', v)]

        def apply_and_validate():
            self.assertEqual(self.c.post(f'{url}/apply', json={'model': SONNET}).status_code, 202)
            self.assertTrue(self.c.app.state.normalize.wait_idle(20))
            self.assertEqual(self.c.post(f'{url}/features/{YS}/accept-case', json={'case': 'Plain value'}).json(), {'accepted': 2})

        apply_and_validate()
        self.assertEqual(len(numbers()), 2)
        self.submit('2', {(YS, '710'): ('corrected', {'value': '712', 'unit': 'MPa'}), (YS, '655'): ('accepted', {})}, match=1)
        self.assertEqual(numbers(), [])   # both are outdated
        apply_and_validate()
        self.assertEqual(sorted(re.match(r'\d+', v)[0] for v in numbers()), ['655', '712'])

    def test_what_parsing_refuses(self):   # BB-02
        self.parser.tiers = ['basic']
        for body, code in (({'papers': ['2']}, 'tier_not_ready'), ({'papers': ['6'], 'tier': 'basic'}, 'paper_not_found')):
            r = self.c.post('/api/v1/parsing-jobs', json={'set': 'tensile', 'name': 'x', 'tier': 'flash', **body})
            self.assertEqual(r.json()['error']['code'], code)
        self.assertEqual(self.c.post('/api/v1/parsing-jobs', json={'set': 'tensile', 'name': 'x', 'papers': []}).status_code, 400)
        self.assertFalse((self.root / 'parsed').exists())


if __name__ == '__main__':
    unittest.main()
