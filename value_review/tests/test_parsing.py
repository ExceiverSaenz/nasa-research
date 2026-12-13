"""Tests of the parsing runs (102-parsing-interface-contract.md): AC-P01 to AC-P08, on temporary folders."""
import hashlib
import json
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from value_review.service import parsing
from value_review.service.app import create_app
from value_review.service.config import Config
from value_review.tests.test_service import Base

API = '/api/v1/parsing'
MIDDLE = {'metadata': {'producer': {'name': 'mineru', 'version': '4.0.12'}},
          'pages': [{'page_idx': 0, 'blocks': [{'type': 'table'}, {'type': 'image'}]}, {'page_idx': 1, 'blocks': [{'type': 'chart'}, {'type': 'text'}]}]}


class Parsing(Base):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name) / 'ws'
        self.papers = self.root / 'papers' / 'tensile'
        self.papers.mkdir(parents=True)
        for n in ('2', '3', '10'):
            (self.papers / f'{n}.pdf').write_bytes(b'%PDF-1.4 paper ' + n.encode())
        self.parsed = self.root / 'parsed' / 'tensile' / 'mineru dec'
        self.ws = self.app(self.root)

    def app(self, root):
        return TestClient(create_app(Config(data=self.data, run_dir=self.run, pdf_dir=self.pdfs, workspace=root), web_dir=None),
                          base_url='http://127.0.0.1')

    def parse(self, n, text='# A paper\n\nText.', manifest=True, native=False):
        folder = self.parsed / n
        where = folder / 'native' if native else folder
        where.mkdir(parents=True, exist_ok=True)
        if text is not None:
            (where / 'markdown.md').write_text(text, encoding='utf-8')
        (folder / 'middle.json').write_text(json.dumps(MIDDLE), encoding='utf-8')
        if manifest:
            sha = hashlib.sha256((self.papers / f'{n}.pdf').read_bytes()).hexdigest()
            (folder / 'manifest.json').write_text(json.dumps({'pdf_sha256': sha}), encoding='utf-8')

    def get(self, path=''):
        r = self.ws.get(API + path)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def states(self):
        return {p['paper']: p['state'] for p in self.get('/tensile/mineru dec')['papers']}

    def test_no_workspace_or_no_parsed_folder(self):   # AC-P01
        self.assertEqual(self.client.get(API).json(), {'configured': False, 'shown_root': None, 'runs': []})
        self.assertEqual(self.get()['runs'], [])

    def test_first_workflow(self):   # AC-P02, AC-P03: listed, opened, read
        self.parse('2')
        (self.parsed / 'run.json').write_text(json.dumps({'parser': 'mineru', 'variant': 'pipeline', 'version': '4.0.12', 'created_at': '2026-12-08'}), encoding='utf-8')
        (self.parsed / '2' / 'images').mkdir()
        (self.parsed / '2' / 'images' / 'a.jpg').write_bytes(b'12345')
        run = self.get()['runs'][0]
        self.assertEqual((run['set'], run['name'], run['parser'], run['variant'], run['version'], run['created_at']),
                         ('tensile', 'mineru dec', 'mineru', 'pipeline', '4.0.12', '2026-12-08'))
        self.assertEqual((run['pdfs'], run['parsed'], run['missing'], run['stale'], run['unverified']), (3, 1, 2, 0, 0))
        papers = self.get('/tensile/mineru dec')['papers']
        self.assertEqual([p['paper'] for p in papers], ['2', '3', '10'])
        self.assertEqual(papers[0], {'paper': '2', 'state': 'ok', 'verified': True, 'title': 'A paper', 'pages': 2, 'tables': 1, 'figures': 2})
        self.assertEqual((papers[1]['state'], papers[1]['title'], papers[1]['pages']), ('missing', None, None))
        got = self.get('/tensile/mineru dec/papers/2')
        self.assertEqual((got['markdown'], got['truncated'], got['pdf_sha256']), ('# A paper\n\nText.', False, got['manifest_sha256']))
        self.assertIn({'name': 'images\\', 'files': 1, 'bytes': 5}, got['files'])

    def test_a_changed_pdf_is_out_of_date(self):   # AC-P04, AC-W13
        self.parse('2')
        self.assertEqual(self.states()['2'], 'ok')
        (self.papers / '2.pdf').write_bytes(b'%PDF-1.4 a new edition of the paper')
        self.assertEqual(self.states()['2'], 'stale')
        self.assertEqual(self.get()['runs'][0]['stale'], 1)

    def test_output_as_it_comes_from_colab(self):   # AC-P05: native/markdown.md, no run.json, no manifest
        self.parse('2', manifest=False, native=True)
        run = self.get()['runs'][0]
        self.assertEqual((run['parser'], run['version'], run['variant'], run['created_at'], run['parsed'], run['unverified']),
                         ('mineru', '4.0.12', None, None, 1, 1))
        self.assertEqual(self.get('/tensile/mineru dec/papers/2')['markdown'], '# A paper\n\nText.')

    def test_incomplete_and_orphan_folders(self):   # AC-P06
        self.parse('2', text=None)
        self.parse('3')
        (self.papers / '3.pdf').unlink()
        (self.parsed / 'notes').mkdir()   # not a paper
        self.assertEqual(self.states(), {'2': 'incomplete', '3': 'no_pdf', '10': 'missing'})
        self.assertIsNone(self.get('/tensile/mineru dec/papers/2')['markdown'])

    def test_broken_files_do_not_break_the_page(self):   # AC-P06
        self.parse('2')
        for name in ('middle.json', 'manifest.json'):
            (self.parsed / '2' / name).write_text('[not json', encoding='utf-8')
        (self.parsed / 'run.json').write_text('[]', encoding='utf-8')
        paper = self.get('/tensile/mineru dec')['papers'][0]
        self.assertEqual((paper['state'], paper['verified'], paper['pages']), ('ok', False, None))

    def test_used_by_reads_the_extractions(self):   # AC-P07, BR-W11
        self.parse('2')
        for name, data in (('a', {'input': 'parsed/mineru dec'}), ('b', {'input': 'pdf'}), ('c', {})):
            folder = self.root / 'results' / 'tensile' / name
            folder.mkdir(parents=True)
            (folder / 'run.json').write_text(json.dumps(data), encoding='utf-8')
        self.assertEqual(self.get()['runs'][0]['used_by'], ['a'])

    def test_unknown_names_are_refused(self):   # AC-P08
        self.parse('2')
        for path in ('/tensile/other', '/..%5C..%5Cpapers/x', '/C:/x', '/tensile/mineru dec/papers/3', '/tensile/mineru dec/papers/images'):
            self.assertEqual(self.ws.get(API + path).status_code, 404, path)

    def test_what_a_model_says_of_a_figure_is_not_text_for_extraction(self):   # AC-X25
        self.parse('2')
        text = 'Before.\n\n![](images/c.jpg)\n\n<details>\n<summary>line</summary>\n\n<!-- page 2 -->\n| ~455 |\n</details>\n\nFig. 1. Curves.\n'
        (self.parsed / '2' / 'markdown.md').write_text(text, encoding='utf-8')
        read = parsing.paper_text(self.root, 'tensile', self.parsed, '2')[0]
        self.assertNotIn('455', read)
        (self.parsed / '2' / 'markdown.md').write_text('## Letter to the Editors\n\n# The title\n\n' + text, encoding='utf-8')
        self.assertEqual(self.ws.get(f'{API}/tensile/mineru dec').json()['papers'][0]['title'], 'The title')
        self.assertNotIn('details', read)
        for kept in ('Before.', 'images/c.jpg', '<!-- page 2 -->', 'Fig. 1. Curves.'):
            self.assertIn(kept, read)
        self.assertIn('~455', self.ws.get(f'{API}/tensile/mineru dec/papers/2').json()['markdown'])   # Parsing shows it

    def test_the_images_of_the_text(self):   # AC-P17
        for n, native in (('2', False), ('3', True)):
            self.parse(n, native=native)
            images = (self.parsed / n / 'native' if native else self.parsed / n) / 'images'
            images.mkdir()
            (images / 'a b.jpg').write_bytes(b'a picture')
            (images / 'x.svg').write_text('<svg onload="alert(1)"/>', encoding='utf-8')
            r = self.ws.get(f'{API}/tensile/mineru dec/papers/{n}/images/a b.jpg')
            self.assertEqual((r.status_code, r.content, r.headers['content-type'], r.headers['x-content-type-options']),
                             (200, b'a picture', 'image/jpeg', 'nosniff'))
            for name in ('x.svg', 'none.jpg', '..%5Cmanifest.json', '..%2Fmanifest.json'):
                self.assertEqual(self.ws.get(f'{API}/tensile/mineru dec/papers/{n}/images/{name}').status_code, 404, name)
        self.assertEqual(self.ws.get(f'{API}/tensile/mineru dec/papers/10/images/a b.jpg').status_code, 404)   # not parsed

    def test_nothing_is_written(self):   # BR-P01
        self.parse('2')
        def look():
            return {str(p): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        before = look()
        self.get()
        self.get('/tensile/mineru dec')
        self.get('/tensile/mineru dec/papers/2')
        self.assertEqual(look(), before)


if __name__ == '__main__':
    unittest.main()
