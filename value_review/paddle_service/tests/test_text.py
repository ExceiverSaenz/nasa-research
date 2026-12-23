"""Tests of the text check (107-paddle-specification.md, BR-D11, AC-D11 to AC-D13) and of the confidence that orders
what to check first. No model: the model's log-probabilities are given. Needs PyMuPDF.

Run from value_review/: python -B -m unittest discover -s paddle_service/tests -t .
"""
import math
import unittest

import fitz

from paddle_service import document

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


class TextCheck(unittest.TestCase):
    def test_a_block_with_other_letters_or_figures_is_marked_and_nothing_is_changed(self):
        doc = pdf((SAME, 100), (LINE, 200))
        got = document.check_text(pages(block('text', SAME, 85, 105), block('text', 'The yield strength was 5l0 MPa after Hishinum et al.', 185, 205)), [], doc)
        self.assertEqual(got['schema'], 'paddle-text/1')
        self.assertEqual(got['checked'], 2)
        self.assertEqual(len(got['blocks']), 1)
        b = got['blocks'][0]
        self.assertEqual((b['page'], b['block'], b['source'], b['type']), (1, 1, 'pdf', 'text'))
        self.assertEqual(b['codes'], ['CIF', 'LET'])
        self.assertIn('differ from the PDF text', b['reason'])
        self.assertEqual(b['text'], 'The yield strength was 5l0 MPa after Hishinum et al.')   # Paddle's text, kept as it is
        self.assertIsNone(b['confidence'])
        self.assertEqual(b['bbox'], [round(50 / W, 5), round(185 / H, 5), round(560 / W, 5), round(205 / H, 5)])

    def test_a_scan_is_compared_with_the_spotting_reading_and_a_block_without_any_is_marked(self):
        doc = fitz.open()
        doc.new_page(width=W, height=H)   # no text layer
        spotting = [{'page_index': 0, 'width': W, 'height': H,
                     'spotting_res': {'rec_polys': [[[55, 88], [550, 88], [550, 104], [55, 104]]], 'rec_texts': [SAME]}}]
        got = document.check_text(pages(block('text', SAME, 85, 105), block('paragraph_title', '2. Materials and methods', 300, 320),
                                        block('image', '', 400, 600)), spotting, doc)
        self.assertEqual(got['checked'], 2)   # the picture is not text
        self.assertEqual([(b['block'], b['source'], b['codes']) for b in got['blocks']], [(1, 'none', ['SF'])])
        self.assertEqual(got['blocks'][0]['reason'], 'no second source for this block')

    def test_reasons_in_the_words_of_the_app(self):
        self.assertEqual(document.reason_words('LET: «Gokashio» / «Gokasho»; POS: 3 subíndice en el PDF (mm3)', 'A'),
                         'letters differ from the PDF text: "Gokashio" / "Gokasho"; position: 3 subscript in the PDF (mm3)')
        self.assertEqual(document.reason_words('CIF: «5l0» / «510»', 'B'), 'figures differ from the spotting reading: "5l0" / "510"')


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
