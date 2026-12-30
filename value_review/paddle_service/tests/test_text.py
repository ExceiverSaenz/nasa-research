"""Tests of the text check (107-paddle-specification.md, BR-D11, AC-D11 to AC-D17) and of the confidence that orders
what to check first. No model: the model's log-probabilities are given. Needs PyMuPDF.

Run from value_review/: python -B -m unittest discover -s paddle_service/tests -t .
"""
import ast
import math
import re
import unittest
from pathlib import Path
from unittest import mock

import fitz

from paddle_service import document
from paddle_service.textcheck.facts import FAILED

W, H = 600, 800   # Paddle's page image, in pixels


def pdf(*lines):
    """A one-page PDF with a visible text layer, one line per (text, y)."""
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    for t, y in lines:
        page.insert_text((60, y), t, fontsize=11)
    return doc


def block(label, text, y0, y1):
    return {'block_label': label, 'block_content': text, 'block_bbox': [50, y0, 560, y1]}


def pages(*blocks):
    return [{'page_index': 0, 'width': W, 'height': H, 'parsing_res_list': list(blocks)}]


SAME = 'The specimens were machined from the plate.'
LINE = 'The yield strength was 510 MPa after Hishinuma et al.'


def spotting(*lines):
    """The spotting pass of the page: one line per (text, y0, y1)."""
    return [{'page_index': 0, 'width': W, 'height': H, 'spotting_res': {
        'rec_polys': [[[55, y0], [550, y0], [550, y1], [55, y1]] for _, y0, y1 in lines], 'rec_texts': [t for t, _, _ in lines]}}]


class Given:
    """The readers of a paper, with their answers given. ``pages``: {reader: lines or None}; ``jev``: {text: score}, or None
    when it does not answer."""
    def __init__(self, pages=None, jev=None):
        self.answers, self.jev, self.asked = pages or {}, jev, []

    def __call__(self, images, expected):
        return self

    def pages(self, name, numbers):
        self.asked.append(name)
        return {n: self.answers.get(name) for n in numbers}

    def scores(self, questions):
        self.asked.append('jev')
        return [FAILED if self.jev is None else self.jev(q.text) for q in questions]


def reading(*lines):
    return [{'type': 'text', 'bbox': [60 / W, y0 / H, 550 / W, y1 / H], 'text': t} for t, y0, y1 in lines]


def scan(*lines):
    """A page with the text only as a picture."""
    doc = fitz.open()
    doc.new_page(width=W, height=H).insert_image(fitz.Rect(0, 0, W, H), stream=pdf(*lines)[0].get_pixmap(dpi=200).tobytes('png'))
    return doc


WRONG = 'The yield strength was 5l0 MPa after Hishinum et al.'


class TextCheck(unittest.TestCase):
    def test_a_block_with_other_letters_or_figures_is_marked_and_nothing_is_changed(self):
        blocks = pages(block('text', SAME, 85, 105), block('text', WRONG, 185, 205))
        got, trace = document.check_text(blocks, spotting((SAME, 88, 104), (LINE, 188, 204)), pdf((SAME, 100), (LINE, 200)),
                                         Given({'mineru': reading((SAME, 88, 104), (LINE, 188, 204)), 'doctr': reading((LINE, 188, 204))}, lambda t: .1))
        self.assertEqual((got['schema'], got['checked'], len(got['blocks'])), ('paddle-text/2', 2, 1))
        b = got['blocks'][0]
        self.assertEqual((b['page'], b['block'], b['source'], b['type']), (1, 1, 'pdf', 'text'))
        self.assertEqual(b['codes'], ['CIF', 'LET'])
        self.assertIn('figures differ from the PDF text: "l" / "1"', b['reason'])
        self.assertEqual(b['text'], WRONG)   # Paddle's text, kept as it is
        self.assertIsNone(b['confidence'])
        self.assertEqual(b['bbox'], [round(50 / W, 5), round(185 / H, 5), round(560 / W, 5), round(205 / H, 5)])
        self.assertEqual(blocks[0]['parsing_res_list'][1]['block_content'], WRONG)
        self.assertEqual([(t['block'], t['doubt']) for t in trace['blocks']], [(0, False), (1, True)])
        self.assertEqual(trace['blocks'][0]['needed'], [])   # nothing was asked for the block that reads the same

    def test_jev_silences_a_difference_only_when_it_is_sure_and_prefers_no_other_reading(self):
        def check(jev):
            readers = Given({'mineru': reading((LINE, 188, 204)), 'doctr': reading((LINE, 188, 204))}, jev)
            got, trace = document.check_text(pages(block('text', LINE.replace('510', '570'), 185, 205)), spotting((LINE, 188, 204)), pdf((LINE, 200)), readers)
            return bool(got['blocks']), trace['blocks'][0]
        self.assertEqual(check(lambda t: .99 if '570' in t else .2)[0], False)
        self.assertEqual(check(lambda t: .94 if '570' in t else .2)[0], True)
        self.assertEqual(check(lambda t: .96 if '570' in t else .97)[0], True)
        _, trace = check(lambda t: .99 if '570' in t else .2)
        self.assertEqual((trace['stopped'], trace['rules'], trace['jev'][0]['score']), ('Jev silenced the mark', ['CIF'], .99))

    def test_a_scan_is_compared_with_the_other_readings(self):
        page = scan((SAME, 100), (LINE, 200))
        blocks = pages(block('text', SAME, 85, 105), block('text', WRONG, 185, 205), block('paragraph_title', '2. Materials and methods', 300, 320),
                       block('image', '', 400, 600))
        both = reading((SAME, 88, 104), (LINE, 188, 204))
        got, trace = document.check_text(blocks, spotting((SAME, 88, 104), (LINE, 188, 204)), page, Given({'mineru': both, 'doctr': both}, lambda t: .1))
        self.assertEqual(got['checked'], 3)   # the picture is not text
        self.assertEqual([(b['block'], b['source']) for b in got['blocks']], [(1, 'mineru'), (2, 'none')])   # no reading has the title
        last = trace['blocks'][2]
        self.assertEqual((last['doubt'], last['rules'], last['source'], last['stopped']), (True, ['SF'], 'none', 'marked: nothing left to ask could change it'))
        self.assertEqual(got['blocks'][1]['reason'], 'no second source for this block')
        got, _ = document.check_text(blocks, spotting((SAME, 88, 104), (LINE, 188, 204)), page, Given({'doctr': both}, lambda t: .1))
        self.assertIn(2, [b['block'] for b in got['blocks']])   # nor when a reading failed

    def test_a_block_that_paddle_left_empty_is_marked_when_the_page_has_text(self):
        both = reading((SAME, 88, 104), (LINE, 188, 204))
        for page in (pdf((SAME, 100), (LINE, 200)), scan((SAME, 100), (LINE, 200))):
            for readers in (Given({'mineru': both, 'doctr': both}, lambda t: .99), Given()):
                got, trace = document.check_text(pages(block('text', SAME, 85, 105), block('text', '', 185, 205)), spotting((SAME, 88, 104), (LINE, 188, 204)), page, readers)
                b = next(b for b in got['blocks'] if b['block'] == 1)
                self.assertEqual((b['codes'], b['reason'], trace['blocks'][1]['needed']), (['EST'], 'structure: empty block', []))

    def test_an_alternative_that_jev_could_not_score_leaves_the_block_marked(self):
        readers = Given({'mineru': reading((LINE, 188, 204)), 'doctr': reading((LINE, 188, 204))}, lambda t: .96 if '570' in t else FAILED)
        got, trace = document.check_text(pages(block('text', LINE.replace('510', '570'), 185, 205)), spotting((LINE, 188, 204)), pdf((LINE, 200)), readers)
        self.assertEqual((len(got['blocks']), trace['blocks'][0]['failed']), (1, ['jev']))

    def test_a_minus_sign_that_paddle_lost_is_seen_on_the_page(self):
        printed = 'The tests were done at a temperature of -196 degrees in liquid nitrogen.'
        doc = fitz.open()
        page = doc.new_page(width=W, height=H)
        page.insert_text((60, 100), printed.replace('-196', '  196'), fontsize=11)
        x = 60 + fitz.get_text_length(printed.split('-')[0] + '  ', fontsize=11)
        page.draw_line((x - 6, 96.2), (x - 1.2, 96.2), width=.8)   # printed as a line, so the PDF's characters do not have it
        got, _ = document.check_text(pages(block('text', printed.replace('-196', '196'), 85, 105)), [], doc, Given())
        self.assertEqual([b['codes'] for b in got['blocks']], [['MENOS']])
        self.assertEqual(got['blocks'][0]['reason'], 'a minus sign is printed that the text does not have')

    def test_with_every_service_down_the_paper_ends_and_what_needed_them_stays_marked(self):
        blocks = pages(block('text', SAME, 85, 105), block('text', WRONG, 185, 205))
        for page in (pdf((SAME, 100), (LINE, 200)), scan((SAME, 100), (LINE, 200))):
            for readers in (None, Given()):
                got, trace = document.check_text(blocks, spotting((SAME, 88, 104), (LINE, 188, 204)), page, readers)
                self.assertIn(1, [b['block'] for b in got['blocks']])
                self.assertEqual(len(trace['blocks']), 2)
                for t in trace['blocks']:
                    self.assertTrue(t['doubt'] or not t['failed'] or t['stopped'].startswith('accepted'))
                b = next(b for b in got['blocks'] if b['block'] == 1)
                self.assertIn('NC', b['codes'])
                self.assertIn('no answer from', b['reason'])

    def test_a_partial_spotting_page_is_read_again_without_its_pictures(self):
        text = ' '.join([SAME] * 6)   # more than 200 letters
        blocks = pages(block('text', text, 85, 105), block('image', '', 400, 600))
        asked = []

        def again(page, boxes):
            asked.append((page, boxes))
            return document.spot_lines(spotting((text, 88, 104)))[1]
        both = reading((text, 88, 104))
        got, trace = document.check_text(blocks, spotting(('The', 88, 104)), scan((text[:80], 100)), Given({'mineru': both, 'doctr': both}, lambda t: .1), again)
        self.assertEqual(asked, [(1, [document.box([50, 400, 560, 600], W, H)])])
        self.assertEqual((got['blocks'], 'spotting' in trace['blocks'][0]['readings']), ([], True))

        def fails(page, boxes):
            raise RuntimeError('no memory')
        got, trace = document.check_text(blocks, spotting(('The', 88, 104)), scan((text[:80], 100)), Given(), fails)
        self.assertIn('spotting', trace['blocks'][0]['failed'])
        self.assertEqual(len(got['blocks']), 1)

    def test_an_error_inside_the_check_marks_only_its_page(self):
        blocks = pages(block('text', SAME, 85, 105)) + pages(block('text', SAME, 85, 105))
        blocks[1]['page_index'] = 1
        doc = pdf((SAME, 100))
        doc.insert_pdf(pdf((SAME, 100)))
        real = document.detect.check

        def breaks(some, *rest):
            if any(b.page == 2 for b in some):
                raise ValueError('a page nobody expected')
            return real(some, *rest)
        with mock.patch.object(document.detect, 'check', side_effect=breaks), self.assertLogs(document.log):
            got, trace = document.check_text(blocks, spotting((SAME, 88, 104)), doc, Given())
        self.assertEqual([(b['page'], b['codes'], b['text']) for b in got['blocks']], [(2, ['NC'], SAME)])
        self.assertEqual([t['doubt'] for t in trace['blocks']], [False, True])

    def test_an_empty_continuation_box_is_left_out_and_formulas_keep_their_rule(self):
        first, second = block('text', SAME, 85, 105) | {'group_id': 4}, block('text', '', 185, 205) | {'group_id': 4}
        formula = block('display_formula', 'E = 210', 285, 305)
        got, trace = document.check_text(pages(first, second, formula), [], pdf((SAME, 100), (LINE, 200), ('E = 270', 300)), Given())
        self.assertEqual([t['block'] for t in trace['blocks']], [0, 2])
        self.assertEqual([(b['block'], b['codes'], b['source']) for b in got['blocks']], [(2, ['CIF'], 'pdf')])

    def test_reasons_of_formulas_in_the_words_of_the_app(self):
        self.assertEqual(document.reason_words('CIF: 5; LET: x', 'A'), 'figures differ from the PDF text: 5; letters differ from the PDF text: x')
        self.assertEqual(document.reason_words('EST: bloque vacío', 'B'), 'structure: empty block')


class NothingOfTheExperiment(unittest.TestCase):
    def test_the_detector_opens_only_its_model_and_names_no_label_or_paper(self):
        folder = Path(document.__file__).parent / 'textcheck'
        for path in sorted(folder.glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                    and isinstance(n.body[0], ast.Expr)}
            words = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
            for w in words:
                self.assertIsNone(re.search(r'kdd|raw_results|veredicto|decisiones|\.csv|\.pkl|\.jsonl|by_block|unidades', w), (path.name, w))
            opened = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, 'attr', getattr(n.func, 'id', '')) in ('open', 'read_bytes', 'read_text', 'load')]
            self.assertEqual(len(opened), path.name == 'engine.py', path.name)


class Confidence(unittest.TestCase):
    TOKENS = [['<|assistant|>', -0.2], ['Hish', -0.01], ['inum', -1.2], [',', -0.1], [' T', -0.001], ['.', -0.002]]

    def test_the_least_sure_word_is_its_least_sure_token(self):
        self.assertAlmostEqual(document.lowest_word('Hishinum, T.', self.TOKENS), math.exp(-1.2))
        self.assertIsNone(document.lowest_word('Hishinum', []))

    def test_the_answer_is_the_tail_of_the_prompt(self):
        prompt = [None] + [{'7': {'decoded_token': t, 'logprob': lp}} for t, lp in self.TOKENS]
        self.assertEqual(document.answer_tokens(prompt, 'Hishinum, T.'), self.TOKENS[1:])

    def test_the_request_asks_the_block_s_instruction_with_paddle_s_text_as_the_answer(self):
        r = document.scoring_request('m', 'data:image/png;base64,AA', 'display_formula', 'E = mc^2')
        self.assertEqual(r['messages'][0]['content'][1]['text'], 'Formula Recognition:')
        self.assertEqual(r['messages'][1], {'role': 'assistant', 'content': 'E = mc^2'})
        self.assertTrue(r['continue_final_message'] and r['prompt_logprobs'] == 0 and not r['add_generation_prompt'])
        self.assertEqual(document.scoring_request('m', 'x', 'text', 'a')['messages'][0]['content'][1]['text'], 'OCR:')

    def test_a_block_the_model_could_not_score_keeps_no_confidence(self):
        report = {'blocks': [{'text': 'Hishinum, T.'}, {'text': 'Other'}, {'text': ' '}]}

        def ask(b):
            if b['text'] == 'Other':
                raise OSError('the model did not answer')
            return self.TOKENS
        for b in report['blocks']:
            b['confidence'] = None
        document.score_blocks(report, ask)
        self.assertEqual([b['confidence'] for b in report['blocks']], [round(math.exp(-1.2), 4), None, None])


if __name__ == '__main__':
    unittest.main()
