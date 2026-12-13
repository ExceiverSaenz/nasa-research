"""Tests of extractions that read a parsing run instead of the PDFs (70-extraction-specification.md, BR-X14, AC-X18 to
AC-X22; ADR-041), against the local fake provider."""
import hashlib
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review import schemas  # noqa: E402
from value_review.service.parsing import mark_pages  # noqa: E402
from value_review.tests.test_extraction_results import LINES  # noqa: E402
from value_review.tests.test_extraction_runs import API, ExtractionBase  # noqa: E402
from value_review.tests.text_pdf import make_text_pdf  # noqa: E402

TEXT = '# Tensile tests of FeCrAl\n\nYield strength 710 MPa at room temperature\n\n## Results of the second page\n\nUltimate strength\n'


def block(kind, text):
    return {'type': kind, 'content': [{'type': 'text', 'content': text}]}


LAYOUT = {'metadata': {'producer': {'name': 'mineru', 'version': '4.0.12'}}, 'pages': [
    {'page_idx': 0, 'blocks': [block('header', 'Results of the second page'), block('doc_title', 'Tensile tests of FeCrAl')]},
    {'page_idx': 1, 'blocks': [block('paragraph_title', 'Results of the second page')]}]}


class MarkPages(unittest.TestCase):
    def test_marks_go_before_the_first_block_of_each_page(self):
        text, n = mark_pages(TEXT, LAYOUT)
        self.assertEqual(n, 2)
        self.assertTrue(text.startswith('<!-- page 1 -->\n# Tensile tests'))
        self.assertIn('\n<!-- page 2 -->\n## Results of the second page', text)   # the header of page 1 is not used
        self.assertEqual(text.replace('<!-- page 1 -->\n', '').replace('<!-- page 2 -->\n', ''), TEXT)

    def test_a_page_that_begins_inside_a_paragraph_and_one_that_is_not_found(self):
        pages = [{'page_idx': 0, 'blocks': [block('text', 'The first part of it')]}, {'page_idx': 1, 'blocks': [{'type': 'image', 'content': []}]},
                 {'page_idx': 2, 'blocks': [block('text', 'and the rest of the paragraph')]}]
        self.assertEqual(mark_pages('The first part of it and the rest of the paragraph', {'pages': pages}),
                         ('<!-- page 1 -->\nThe first part of it <!-- page 3 --> and the rest of the paragraph', 2))

    def test_a_page_that_begins_with_a_figure(self):   # the letters inside a figure are not in the text, its link is
        def figure(n, caption):
            return {'type': 'image', 'content': [{'type': 'image_body', 'image_path': f'images/page_{n}_image_0.jpg', 'content': 'sigma\nl\nw'},
                                                 {'type': 'image_caption', 'content': [{'type': 'text', 'content': caption}]}]}
        text = ('![](images/page_0_image_0.jpg)\n\nFig. 1. The specimen geometries\n\nSome text of the first page\n\n'
                '![](images/page_1_image_0.jpg)\n\nFig. 2. True stress and true strain\n\nSome text of the second page')
        pages = [{'page_idx': n, 'blocks': [figure(n, caption), block('text', words)]} for n, caption, words in (
            (0, 'Fig. 1. The specimen geometries', 'Some text of the first page'), (1, 'Fig. 2. True stress and true strain', 'Some text of the second page'))]
        marked, n = mark_pages(text, {'pages': pages})
        self.assertEqual(n, 2)
        self.assertTrue(marked.startswith('<!-- page 1 -->\n![](images/page_0'))
        self.assertIn('first page\n\n<!-- page 2 -->\n![](images/page_1_image_0.jpg)\n\nFig. 2.', marked)

    def test_other_forms_leave_the_text_as_it_is(self):
        for layout in ({}, {'pages': None}, {'pages': [None, {'blocks': 3}, {'blocks': [None, {'type': 'text', 'content': 5}]}]}):
            self.assertEqual(mark_pages(TEXT, layout), (TEXT, 0))


class ReadParsed(ExtractionBase):
    def setUp(self):
        super().setUp()
        for p in ('7', '8', '9'):
            make_text_pdf(self.papers / f'{p}.pdf', LINES)
        self.c.app.state.extraction.backoff = 0
        self.fake.requests.clear()
        self.fake.failures.clear()
        self.parsed = self.root / 'parsed' / 'tensile' / 'mineru dec'
        self.add('7', layout=LAYOUT)
        self.add('8', sha='0' * 64)   # its PDF changed; 9 is not parsed

    def add(self, paper, text=TEXT, layout=None, sha=None):
        folder = self.parsed / paper
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'markdown.md').write_text(text, encoding='utf-8')
        if layout:
            (folder / 'middle.json').write_text(json.dumps(layout), encoding='utf-8')
        if sha:
            (folder / 'manifest.json').write_text(json.dumps({'pdf_sha256': sha}), encoding='utf-8')

    def ready(self, **extra):
        run = self.new_run(**{'input': 'parsed/mineru dec', **extra})
        base = f'{API}/runs/{run["id"]}'
        r = self.c.post(f'{base}/prompt/versions', json={'text': 'Extract it.'}, headers={'If-Match': '"0"'})
        self.assertEqual(r.status_code, 201, r.text)
        return run, base

    def idle(self, base):
        self.assertTrue(self.c.app.state.extraction.launcher.wait_idle(20))
        return self.c.get(base).json()

    def test_first_workflow(self):   # AC-X18, AC-X19, BR-W11
        self.assertEqual(self.c.get(f'{API}/sets').json()['sets'][0]['parsing'], [{'name': 'mineru dec', 'ready': 1, 'stale': 1}])
        run, base = self.ready()
        self.assertEqual((run['input'], run['blocked']), ('parsed/mineru dec', []))
        rows = {p['paper']: (p['status'], p['error']) for p in self.c.get(f'{base}/papers').json()['papers']}
        self.assertEqual(rows['7'], ('no_results', None))
        self.assertEqual((rows['8'][0], rows['9']), ('not_parsed', ('not_parsed', 'This paper is not in the parsing run.')))
        self.assertIn('changed after it was parsed', rows['8'][1])
        self.assertEqual(self.c.post(f'{base}/launch', json={}).json()['queued'], ['7'])   # never from the PDF instead
        self.assertEqual(self.idle(base)['counts'], {'queued': 0, 'extracting': 0, 'done': 1, 'failed': 0})
        sent = [r for r in self.fake.requests if r['path'].endswith('/messages')]
        self.assertEqual((len(sent), sent[0]['pdf_bytes']), (1, 0))
        marked = mark_pages(TEXT, LAYOUT)[0]
        self.assertEqual(sent[0]['paper_text'], f'<paper>\n{marked}\n</paper>')
        self.assertTrue(sent[0]['prompt'].startswith('Extract it.\n'))
        self.assertIn('marks where page N of the PDF begins', sent[0]['prompt'])
        folder = self.root / 'results' / 'tensile' / 'sonnet-test'
        manifest = json.loads((folder / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(schemas.errors('run-manifest', manifest), [])
        self.assertEqual((manifest['input'], manifest['papers']['7']['text_sha256']),
                         ('parsed/mineru dec', hashlib.sha256(marked.encode('utf-8')).hexdigest()))
        result = json.loads((folder / '7-pdf_with_feature_guide.json').read_text(encoding='utf-8'))
        self.assertIsNotNone(result['evidence'][0]['bbox'])   # the quote is still looked for in the PDF
        self.assertIn('read the text in parsed/mineru dec', result['tool_notes'][0])
        self.assertEqual(self.c.get('/api/v1/parsing').json()['runs'][0]['used_by'], ['sonnet-test'])
        r = self.c.post(f'{base}/launch', json={'papers': ['9']})
        self.assertEqual((r.status_code, r.json()['error']['code']), (422, 'nothing_to_extract'))
        self.assertEqual(self.c.patch(base, json={'input': 'pdf'}).json()['error']['code'], 'run_locked')
        self.assertEqual(self.c.post(f'{base}/copy').json()['input'], 'parsed/mineru dec')

    def test_the_pdf_is_the_default_and_runs_made_before_read_it(self):   # BR-W11
        run = self.new_run()
        self.assertEqual(run['input'], 'pdf')
        store = self.c.app.state.extraction.runs
        old, _ = store.read(run['id'])
        old.pop('input')
        store.write(old)
        self.assertEqual(self.c.get(f'{API}/runs/{run["id"]}').json()['input'], 'pdf')
        self.assertEqual({p['status'] for p in self.c.get(f'{API}/runs/{run["id"]}/papers').json()['papers']}, {'no_results'})

    def test_choosing_the_input(self):   # AC-X20
        run = self.new_run()
        base = f'{API}/runs/{run["id"]}'
        self.assertEqual(self.c.patch(base, json={'input': 'parsed/mineru dec'}).json()['input'], 'parsed/mineru dec')
        for value, status in (('parsed/none', 422), ('parsed/../mineru dec', 422), ('parsed/', 400), ('C:/x', 400)):
            self.assertEqual(self.c.patch(base, json={'input': value}).status_code, status, value)
        (self.root / 'papers' / 'steels').mkdir()
        self.assertEqual(self.c.patch(base, json={'set': 'steels'}).json()['input'], 'pdf')   # a parsing run belongs to one set

    def test_what_blocks_it(self):   # AC-X21
        run, base = self.ready()
        (self.parsed / '7' / 'markdown.md').unlink()
        self.assertEqual(self.codes(self.c.get(base).json()), ['nothing_parsed'])
        self.parsed.rename(self.parsed.with_name('renamed'))
        self.assertEqual(self.codes(self.c.get(base).json()), ['parsing_not_found'])
        self.assertEqual(self.c.post(f'{base}/launch', json={}).json()['error']['code'], 'parsing_not_found')

    def test_a_parsing_run_being_read_is_not_deleted(self):   # AC-P22
        _run, base = self.ready()
        ctx = self.c.app.state.extraction
        original, seen = ctx.launcher.next_paper, []

        def try_it(rid):
            seen.append(self.c.delete('/api/v1/parsing/tensile/mineru dec').json()['error']['code'])
            return original(rid)
        ctx.launcher.next_paper = try_it
        self.c.post(f'{base}/launch', json={'papers': ['7']})
        self.assertEqual(self.idle(base)['counts']['done'], 1)
        self.assertEqual(seen[0], 'parsing_in_use')
        self.assertEqual(self.c.delete('/api/v1/parsing/tensile/mineru dec').status_code, 204)   # finished: it can be
        result = self.root / 'results' / 'tensile' / 'sonnet-test' / '7-pdf_with_feature_guide.json'
        self.assertTrue(result.is_file())
        self.assertIn('is not in the workspace', json.dumps(self.c.post(f'{base}/copy').json()['blocked']))

    def test_an_extraction_is_not_launched_while_its_parsing_run_is_deleted(self):   # AC-P22
        _run, base = self.ready()
        launched = []
        launch = threading.Thread(target=lambda: launched.append(self.c.post(f'{base}/launch', json={'papers': ['7']})))
        move = Path.rename

        def slow_move(path, target):   # the extraction is launched between the check and the move
            launch.start()
            launch.join(1)
            self.assertTrue(launch.is_alive())   # it waits for the deletion
            return move(path, target)
        with mock.patch.object(Path, 'rename', slow_move):
            self.assertEqual(self.c.delete('/api/v1/parsing/tensile/mineru dec').status_code, 204)
        launch.join(20)
        self.assertEqual((launched[0].status_code, launched[0].json()['error']['code']), (409, 'parsing_not_found'))
        self.assertEqual(self.c.get(base).json()['status'], 'draft')   # refused with the reason, not started and failed
        self.assertEqual(self.fake.requests, [])

    def test_a_text_lost_while_the_run_waits_fails_that_paper(self):   # BR-X08
        _run, base = self.ready()
        ctx = self.c.app.state.extraction
        original = ctx.launcher.next_paper

        def lose_it(rid):
            paper = original(rid)
            (self.parsed / '7' / 'markdown.md').unlink(missing_ok=True)
            return paper
        ctx.launcher.next_paper = lose_it
        self.c.post(f'{base}/launch', json={'papers': ['7']})
        self.assertEqual(self.idle(base)['counts']['failed'], 1)
        row = next(p for p in self.c.get(f'{base}/papers').json()['papers'] if p['paper'] == '7')
        self.assertEqual((row['status'], row['error']), ('failed', 'The parsing run has no text for this paper.'))
        self.assertEqual(self.fake.requests, [])   # the PDF was not sent instead

    def test_testing_a_paper_without_marks_and_one_not_parsed(self):   # AC-X22
        self.add('9')   # no middle.json
        _run, base = self.ready()
        r = self.c.post(f'{base}/tests', json={'papers': ['7', '8']})
        self.assertEqual((r.status_code, r.json()['error']['code'], r.json()['error']['details']), (422, 'paper_not_parsed', {'papers': ['8']}))
        tid = self.c.post(f'{base}/tests', json={'papers': ['9']}).json()['id']
        for _ in range(200):
            test = self.c.get(f'{API}/tests/{tid}').json()
            if test['status'] == 'done':
                break
            import time
            time.sleep(0.05)
        self.assertEqual(test['papers'][0]['status'], 'done')
        self.assertIn('give 0 in `page`', self.fake.requests[-1]['prompt'])

    def test_the_openai_request_the_writer_and_the_estimate(self):
        _run, base = self.ready(model='openai:gpt-test-1')
        self.c.post(f'{base}/launch', json={})
        self.assertEqual(self.idle(base)['counts']['done'], 1)
        self.assertTrue(self.fake.requests[-1]['paper_text'].startswith('<paper>'))
        _run, base = self.ready(name='Priced')
        self.c.post(f'{base}/prompt/write')
        self.assertIn('with the text of one paper, parsed from its PDF', self.fake.requests[-1]['prompt'])
        parsed = self.c.get(f'{base}/estimate?papers=7').json()['usd']
        self.c.patch(base, json={'input': 'pdf'})
        self.assertLess(parsed, self.c.get(f'{base}/estimate?papers=7').json()['usd'])


if __name__ == '__main__':
    unittest.main()
