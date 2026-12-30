"""Tests of the table check (107-paddle-specification.md, AC-D02 to AC-D06) and of the conversion to what the review
service reads (108). No model: the readers' answers are given. Needs PyMuPDF.

Run from value_review/: python -B -m unittest discover -s paddle_service/tests -t .
"""
import json
import unittest

import fitz

from paddle_service import document
from paddle_service.tables import check, rules, text, triage

PAPER = rules.paper_context({1: ['The yield strength Rp0.2 and the tensile strength Rm were measured.']}, [])


def table(*rows):
    return '<table>' + ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>' for r in rows) + '</table>'


HEAD = ('Steel', 'Rm, MPa', 'A, %')
PADDLE = table(HEAD, ('S235', '420', '28'), ('S355', '5l0', '22'), ('S460', '610', '19'))   # 5l0: an l read for a 1
RIGHT = table(HEAD, ('S235', '420', '28'), ('S355', '510', '22'), ('S460', '610', '19'))


def marked(*cells, source='pdf'):
    """A triage that checked every cell and marks some."""
    G = text.grid(PADDLE)
    return source, {k: dict(verdict='check' if k in cells else 'keep', reason='figure not in the PDF text' if k in cells else '', fix=None)
                    for k in G['anchors']}


def states(report):
    return {(c['row'], c['col']): (c['state'], c['by'], c['final']) for c in report['cells']}


class Check(unittest.TestCase):
    def test_two_of_three_readers_correct_a_marked_cell(self):
        html, rep, _ = check.check_table(PADDLE, 1, marked((2, 1)), {'teleocr': RIGHT, 'mineru': RIGHT, 'chandra': PADDLE}, PAPER)
        self.assertEqual(states(rep)[(2, 1)], ('corrected', 'vote', '510'))
        self.assertEqual(html, RIGHT)

    def test_only_marked_cells_are_voted(self):
        other = RIGHT.replace('610', '611')
        html, rep, _ = check.check_table(PADDLE, 1, marked((2, 1)), {'teleocr': other, 'mineru': other, 'chandra': other}, PAPER)
        self.assertIn('610', html)

    def test_two_readers_that_disagree_change_nothing(self):   # AC-D04
        html, rep, _ = check.check_table(PADDLE, 1, marked((2, 1)), {'teleocr': RIGHT, 'mineru': RIGHT.replace('510', '570')}, PAPER)
        self.assertEqual(states(rep)[(2, 1)][:2], ('marked', None))
        self.assertEqual(html, PADDLE)

    def test_two_readers_that_agree_correct(self):   # BR-D05
        html, rep, _ = check.check_table(PADDLE, 1, marked((2, 1)), {'teleocr': RIGHT, 'chandra': RIGHT}, PAPER)
        self.assertEqual(rep['readers'], ['teleocr', 'chandra'])
        self.assertEqual(states(rep)[(2, 1)][:2], ('corrected', 'vote'))

    def test_one_reader_is_no_vote(self):   # AC-D03, BR-D05
        for readers in ({}, {'mineru': RIGHT}):
            html, rep, _ = check.check_table(PADDLE, 1, marked((2, 1)), readers, PAPER)
            self.assertEqual((states(rep)[(2, 1)][:2], html), (('marked', None), PADDLE))

    def test_unanimity_checks_a_cell(self):
        html, rep, _ = check.check_table(PADDLE, 1, marked((1, 1)), {m: PADDLE for m in ('teleocr', 'mineru', 'chandra')}, PAPER)
        self.assertEqual(states(rep)[(1, 1)][:2], ('checked', 'unanimity'))

    def test_dropping_a_subscript_is_not_a_correction(self):   # AC-D06
        paddle = PADDLE.replace('Rm, MPa', '$R_{m}$, MPa')
        tri = ('pdf', {k: dict(verdict='check' if k == (0, 1) else 'keep', reason='', fix=None) for k in text.grid(paddle)['anchors']})
        html, rep, _ = check.check_table(paddle, 1, tri, {m: PADDLE for m in ('teleocr', 'mineru', 'chandra')}, PAPER)
        self.assertEqual(states(rep)[(0, 1)][:2], ('marked', None))
        self.assertIn('$R_{m}$', html)

    def test_a_row_most_readers_do_not_have_is_removed(self):
        caption = '<tr><td colspan="3">Table 1. Tensile properties of the steels tested at room temperature</td></tr>'
        paddle = PADDLE.replace('<table>', '<table>' + caption)
        tri = ('pdf', {k: dict(verdict='check' if k == (0, 0) else 'keep', reason='', fix=None) for k in text.grid(paddle)['anchors']})
        html, rep, _ = check.check_table(paddle, 1, tri, {m: PADDLE for m in ('teleocr', 'mineru', 'chandra')}, PAPER)
        self.assertEqual(rep['removed_rows'], [0])
        self.assertEqual(html, PADDLE)

    def test_rules_choose_when_there_is_no_majority(self):
        head = ('', 'Rm, MPa')
        paddle = table(head, ('Min', '400'), ('0.25', '450'), ('Max', '430'))   # R1: Max below the quartile
        one = table(head, ('Min', '400'), ('0.25', '450'), ('Max', '480'))
        two = table(head, ('Min', '400'), ('0.25', '450'), ('Max', '430'))
        tri = ('pdf', {k: dict(verdict='keep', reason='', fix=None) for k in text.grid(paddle)['anchors']})
        html, rep, _ = check.check_table(paddle, 1, tri, {'teleocr': one, 'mineru': two, 'chandra': paddle}, PAPER)
        self.assertEqual(states(rep)[(3, 1)], ('corrected', 'rules', '480'))

    def test_the_pdf_fix_is_written_with_its_marks(self):   # AC-D02
        paddle = table(('Steel', 'A0, %'), ('S235', '28'), ('S355', '22'))
        tri = ('pdf', {(0, 0): dict(verdict='keep', reason='', fix=None),
                       (0, 1): dict(verdict='fix', reason='sub- or superscript in the PDF: A0 → A_{0}', fix=('A0', 'A_{0}')),
                       **{k: dict(verdict='keep', reason='', fix=None) for k in [(1, 0), (1, 1), (2, 0), (2, 1)]}})
        html, rep, _ = check.check_table(paddle, 1, tri, {}, rules.paper_context({1: ['The elongation A_{0}, in %']}, []))
        self.assertEqual(states(rep)[(0, 1)][:2], ('corrected', 'pdf'))
        self.assertIn('<td>$A_{0}$, %</td>', html)

    def test_a_pdf_fix_that_a_rule_still_flags_stays_marked(self):
        paddle = table(('Steel', 'A0, %'), ('S235', '28'), ('S355', '22'))
        tri = ('pdf', {(0, 0): dict(verdict='keep', reason='', fix=None),
                       (0, 1): dict(verdict='fix', reason='sub- or superscript in the PDF: A0 → A_{0}', fix=('A0', 'A_{0}')),
                       **{k: dict(verdict='keep', reason='', fix=None) for k in [(1, 0), (1, 1), (2, 0), (2, 1)]}})
        html, rep, _ = check.check_table(paddle, 1, tri, {}, rules.paper_context({1: ['nothing about it']}, []))   # R7: A_{0} not in the paper
        self.assertEqual(states(rep)[(0, 1)], ('marked', None, '$A_{0}$, %'))
        self.assertIn('rule R7', next(c['reason'] for c in rep['cells'] if (c['row'], c['col']) == (0, 1)))
        self.assertIn('<td>$A_{0}$, %</td>', html)


class Text(unittest.TestCase):
    def test_readers_notation(self):
        self.assertEqual(text.tex('<td>R<sub>m</sub></td><td>\\(A_g\\)</td>'), '<td>R$_{m}$</td><td>$A_{g}$</td>')
        self.assertEqual(text.key('$R_{m}$ , MPa'), text.key('R$_{m}$, MPa'))

    def test_set_cells_escapes_once(self):
        h = table(('a &lt; b', 'x'))
        self.assertEqual(text.set_cells(h, {(0, 1): 'c &lt; d'}), table(('a &lt; b', 'c &lt; d')))


def pdf_page(lines):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    for i, line in enumerate(lines):
        page.insert_text((60, 100 + 20 * i), line, fontsize=11)
    return doc


class Document(unittest.TestCase):
    def pages(self, html):
        return [{'page_index': 0, 'width': 1200, 'height': 1600, 'parsing_res_list': [
            {'block_label': 'paragraph_title', 'block_bbox': [100, 100, 600, 140], 'block_content': '1. Results'},
            {'block_label': 'table_title', 'block_bbox': [100, 160, 1100, 190], 'block_content': 'Table 1. Tensile results'},
            {'block_label': 'table', 'block_bbox': [100, 170, 1100, 400], 'block_content': html},
            {'block_label': 'chart', 'block_bbox': [100, 500, 1100, 900], 'block_content': 'invented numbers'}]}]

    def test_a_digital_page_with_two_readers_and_one_that_fails(self):   # AC-D05
        doc = pdf_page(['Table 1. Tensile results', 'Steel  Rm, MPa  A, %', 'S235  420  28', 'S355  510  22', 'S460  610  19'])
        asked = []

        def read_pages(numbers):
            asked.append(numbers)
            return {'teleocr': {1: [([0.08, 0.1, 0.92, 0.25], RIGHT)]}, 'mineru': {1: [([0.08, 0.1, 0.92, 0.25], RIGHT)]},
                    'chandra': {1: None}}
        corrected, report = document.check_tables(self.pages(PADDLE), [], doc, read_pages, {'teleocr': 'x', 'mineru': 'y', 'chandra': 'z'})
        self.assertEqual(asked, [[1]])
        t = report['tables'][0]
        self.assertEqual((t['source'], t['readers'], t['readers_failed']), ('pdf', ['teleocr', 'mineru'], ['chandra']))
        self.assertEqual(states(t)[(2, 1)][:2], ('corrected', 'vote'))
        self.assertEqual(corrected, {(0, 2): RIGHT})

    def test_middle_json(self):
        m = document.middle_json(self.pages(PADDLE), {(0, 2): RIGHT}, 'paddleocr-vl', '1.8+paddleocr-3.8.0')
        self.assertEqual(m['metadata']['producer'], {'name': 'paddleocr-vl', 'version': '1.8+paddleocr-3.8.0'})
        blocks = m['pages'][0]['blocks']
        self.assertEqual([b['type'] for b in blocks], ['title', 'table', 'chart'])
        self.assertEqual(blocks[0]['bbox'], [0.08333, 0.0625, 0.5, 0.0875])
        self.assertEqual(blocks[1]['content'][0], {'type': 'table_caption', 'content': [{'type': 'text', 'content': 'Table 1. Tensile results'}]})
        self.assertEqual(blocks[1]['content'][1]['content'], RIGHT)
        self.assertNotIn('invented', json.dumps(m))

    def test_images_go_under_images(self):
        md, files = document.images('![](imgs/img in box 1.jpg)', {'imgs/img in box 1.jpg': b'x'})
        self.assertEqual((md, files), ('![](images/img_in_box_1.jpg)', {'images/img_in_box_1.jpg': b'x'}))

    def test_spotting_lines(self):
        lines = document.spot_lines([{'page_index': None, 'width': 100, 'height': 200,
                                      'spotting_res': {'rec_polys': [[[10, 20], [50, 20], [50, 40], [10, 40]]], 'rec_texts': ['S235']}}])
        self.assertEqual(lines, {1: [{'text': 'S235', 'bbox': [0.1, 0.1, 0.5, 0.2]}]})

    def test_triage_reads_the_pdf_text(self):
        doc = pdf_page(['Steel  Rm, MPa  A, %', 'S235  420  28', 'S355  510  22', 'S460  610  19'])
        source, cells = triage.classify_table(PADDLE, doc[0], [0.05, 0.08, 0.95, 0.3], [], [])
        self.assertEqual(source, 'pdf')
        self.assertEqual(cells[(2, 1)]['verdict'], 'check')
        self.assertEqual(cells[(1, 1)]['verdict'], 'keep')


if __name__ == '__main__':
    unittest.main()
