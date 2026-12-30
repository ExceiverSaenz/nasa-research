"""Marked text blocks of a Paddle parsing run on Review's values (107-paddle-specification.md, BR-D12)."""
import json
import tempfile
import unittest
from pathlib import Path

from value_review.service import text_marks

BLOCKS = [{'page': 3, 'block': 2, 'bbox': [0.1, 0.2, 0.9, 0.4], 'type': 'text', 'source': 'pdf', 'codes': ['CIF'],
           'reason': 'figures differ from the PDF text: "5l0" / "510"', 'text': 'The yield strength was 5l0 MPa and the elongation 28 %.',
           'confidence': 0.31},
          {'page': 3, 'block': 5, 'bbox': [0.1, 0.6, 0.9, 0.7], 'type': 'text', 'source': 'none', 'codes': ['SF'],
           'reason': 'no second source for this block', 'text': 'Specimens of $A_{0} = 25$ mm were tested.', 'confidence': None}]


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
        (paper / 'text.json').write_text(json.dumps({'schema': 'paddle-text/1', 'checked': 9, 'blocks': BLOCKS}), encoding='utf-8')
        (self.results / 'run.json').write_text(json.dumps({'set': 'tensile', 'input': 'parsed/paddle today'}), encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_marked_blocks_of_the_run_the_extraction_read(self):
        blocks = text_marks.marked_blocks(self.root, self.results, '2')
        self.assertEqual([(b['page'], b['confidence']) for b in blocks], [(3, 0.31), (3, None)])
        self.assertEqual(text_marks.marked_blocks(self.root, self.results, '5'), [])   # a paper without the file
        (self.results / 'run.json').write_text(json.dumps({'set': 'tensile', 'input': 'pdf'}), encoding='utf-8')
        self.assertEqual(text_marks.marked_blocks(self.root, self.results, '2'), [])   # the extraction read the PDF

    def test_both_forms_of_the_file_are_read_and_no_other(self):   # AC-D17
        path = self.root / 'parsed' / 'tensile' / 'paddle today' / '2' / 'text.json'
        for schema, found in (('paddle-text/1', 2), ('paddle-text/2', 2), ('paddle-text/3', 0)):
            path.write_text(json.dumps({'schema': schema, 'checked': 9, 'blocks': BLOCKS}), encoding='utf-8')
            self.assertEqual(len(text_marks.marked_blocks(self.root, self.results, '2')), found)

    def test_a_value_matches_a_block_by_page_box_and_text(self):
        blocks = text_marks.marked_blocks(self.root, self.results, '2')
        original = {'observations': [
            value('a', '5l0', 3, [0.3, 0.25, 0.4, 0.27]),   # as the block reads
            value('b', '28', 3),                            # a value of the same block, no box: the page decides
            value('c', '25', 3, [0.3, 0.62, 0.4, 0.64]),    # A_0 = 25 in the block with no second source
            value('d', '510', 3, [0.3, 0.25, 0.4, 0.27]),   # what the block should read, not what it read
            value('e', '5l0', 4),                           # another page
            value('f', '28', 3, [0.3, 0.85, 0.4, 0.87]),    # outside both blocks
        ]}
        marks = text_marks.on_values(original, blocks)
        self.assertEqual(sorted(marks), ['a', 'b', 'c'])
        self.assertEqual(marks['a'], [{'page': 3, 'type': 'text', 'source': 'pdf', 'reason': BLOCKS[0]['reason'], 'confidence': 0.31}])
        self.assertEqual(marks['c'][0]['source'], 'none')

    def test_a_value_is_held_by_its_characters_or_its_figures_in_order(self):
        self.assertTrue(text_marks._holds('Rp0.2 was 235 ± 4 MPa', '235±4'))
        self.assertTrue(text_marks._holds('from 410 to 455 MPa', '410–455'))
        self.assertFalse(text_marks._holds('from 410 to 455 MPa', '455–410'))
        self.assertFalse(text_marks._holds('was 510 MPa', ''))


if __name__ == '__main__':
    unittest.main()
