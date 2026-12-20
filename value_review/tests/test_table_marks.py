"""Marked table cells of a Paddle parsing run on Review's values (107-paddle-specification.md, BR-D10)."""
import json
import tempfile
import unittest
from pathlib import Path

from value_review.service import table_marks

CELLS = [{'row': 2, 'col': 1, 'paddle': '61O', 'final': '61O', 'state': 'marked', 'by': None, 'reason': 'figure not in the PDF text: 610'},
         {'row': 3, 'col': 1, 'paddle': '$R_{m}$', 'final': '$R_{m}$', 'state': 'marked', 'by': None, 'reason': 'rule R7'},
         {'row': 1, 'col': 1, 'paddle': '5l0', 'final': '510', 'state': 'corrected', 'by': 'vote', 'reason': ''}]


def value(oid, v, page, bbox=None):
    return {'observation_id': oid, 'value': v, 'evidence': [{'page': page, 'bbox': bbox}]}


class Marks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.results = self.root / 'results'
        self.results.mkdir()
        paper = self.root / 'parsed' / 'tensile' / 'paddle today' / '2'
        paper.mkdir(parents=True)
        (paper / 'tables.json').write_text(json.dumps({'schema': 'paddle-tables/1', 'readers': {}, 'tables': [
            {'page': 3, 'block': 7, 'bbox': [0.1, 0.3, 0.9, 0.6], 'source': 'pdf', 'readers': [], 'removed_rows': [], 'cells': CELLS}]}), encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def run_json(self, **kw):
        (self.results / 'run.json').write_text(json.dumps({'set': 'tensile', 'input': 'parsed/paddle today', **kw}), encoding='utf-8')

    def test_only_the_marked_cells_of_the_run_the_extraction_read(self):
        self.run_json()
        tables = table_marks.marked_tables(self.root, self.results, '2')
        self.assertEqual([(c['row'], c['text']) for c in tables[0]['cells']], [(2, '61O'), (3, '$R_{m}$')])
        self.assertEqual(table_marks.marked_tables(self.root, self.results, '5'), [])   # a paper without the file

    def test_nothing_when_the_extraction_read_the_pdf_or_there_is_no_workspace(self):
        self.run_json(input='pdf')
        self.assertEqual(table_marks.marked_tables(self.root, self.results, '2'), [])
        self.run_json()
        self.assertEqual(table_marks.marked_tables(None, self.results, '2'), [])
        (self.results / 'run.json').unlink()   # a folder pair: no run.json
        self.assertEqual(table_marks.marked_tables(self.root, self.results, '2'), [])

    def test_a_value_matches_a_cell_by_page_box_and_reading(self):
        self.run_json()
        tables = table_marks.marked_tables(self.root, self.results, '2')
        original = {'observations': [
            value('a', '61O', 3, [0.4, 0.45, 0.5, 0.47]),   # as the cell reads
            value('b', '610', 3),                            # what the cell should read, not what it read
            value('c', 'R_m', 3, [0.2, 0.5, 0.3, 0.52]),     # the same symbol without LaTeX marks
            value('d', '510', 3, [0.4, 0.4, 0.5, 0.42]),     # a corrected cell is not marked
            value('e', '61O', 4),                            # another page
            value('f', '61O', 3, [0.4, 0.8, 0.5, 0.82]),     # below the table
        ]}
        marks = table_marks.on_values(original, tables)
        self.assertEqual(sorted(marks), ['a', 'c'])
        self.assertEqual(marks['a'], [{'page': 3, 'row': 2, 'col': 1, 'text': '61O', 'reason': 'figure not in the PDF text: 610'}])

    def test_a_value_reading_the_figures_the_cell_should_have(self):
        # "610" is what the paper says; the cell read "61O": the value does not repeat the cell, so it is not flagged
        self.assertFalse(table_marks._same('610', '61O'))
        self.assertTrue(table_marks._same('61.5', '61,5'.replace(',', '.')))
        self.assertTrue(table_marks._same('235 ± 4', '235±4'))


if __name__ == '__main__':
    unittest.main()
