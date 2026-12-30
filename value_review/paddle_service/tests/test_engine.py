"""The S10 decision and its stopping rule on every block that was measured (107, AC-D11). ``s10_facts.json`` holds what each
reading said about the 4,856 blocks of one Paddle box (2,899 of Tensile, 1,957 of SiC) and the frozen decision: flags and
counts, no text of the papers. The nine Tensile units of several boxes are compared outside the repository
(110-s10-integration-report.md).

Run from value_review/: python -B -m unittest discover -s paddle_service/tests -t .
"""
import collections
import itertools
import json
import unittest
from pathlib import Path
from unittest import mock

from paddle_service.textcheck import engine
from paddle_service.textcheck.facts import DOCTR, MINERU, READERS, SPOTTING, Facts

ROWS = json.loads(Path(__file__).with_name('s10_facts.json').read_text(encoding='utf-8'))


def marks(pairs):
    return frozenset(map(tuple, pairs))


def known(row, at_hand):
    """The Facts of a block when only these readings have arrived, as facts.facts_of gives them."""
    says = dict(zip(READERS, row['readings'], strict=True))
    at_hand = [r for r in at_hand if says[r] is not None]
    confirmed = [any(r in at_hand for r in by) for by in row['symbols']]
    waiting = len(at_hand) < len(READERS)
    certain = marks(row['marks']) | (engine.NO_MARK if waiting or all(confirmed) else engine.SEEN)
    readings = tuple(tuple(marks(v) if isinstance(v, list) else v for v in says[r]) if r in at_hand else None for r in READERS)
    return Facts(row['pdf'], row['figure'], row['structure'], row['numbering'], row['minus_image'], row['minus_text'], certain,
                 waiting and not all(confirmed), row['pdf_differs'], readings, row['unknown_structure'])


def no_source(row):
    """Neither the PDF, MinerU nor spotting has the text of the block."""
    says = dict(zip(READERS, row['readings'], strict=True))
    return not row['pdf'] and not row['numbering'] and not any(says[r] and says[r][0] for r in (MINERU, SPOTTING))


def run(row, fails=()):
    """One block decided alone in the frozen order, with these readings failing: (in doubt, readings asked)."""
    at_hand, jev, asked = [SPOTTING], None, []
    while True:
        possible, useful = engine.study(known(row, at_hand), jev if isinstance(jev, bool) else None)
        if len(possible) == 1:
            return True in possible, asked
        ready = row['pdf'] and not known(row, at_hand).open_symbol or all(r in asked for r in (MINERU,))
        name = next((r for r in engine.ORDER if r in useful and r not in asked and (r != engine.JEV or ready)), None)
        if name is None:
            return True, asked
        asked.append(name)
        if name in fails:
            continue
        if name == engine.JEV:
            jev = row['silenced']
        else:
            at_hand.append(name)


class Frozen(unittest.TestCase):
    def test_the_metrics_fixture_is_whole(self):
        blocks, doubts = collections.Counter(), collections.Counter()
        for r in ROWS:
            blocks[r['set']] += r['blocks']
            doubts[r['set']] += r['blocks'] * r['doubt']
        self.assertEqual((blocks, doubts), ({'tensile': 2899, 'sic': 1957}, {'tensile': 166, 'sic': 194}))

    def test_every_block_is_decided_as_frozen(self):   # but for the two that no reading has: marked since 2026-12-27 (110)
        self.assertEqual([(r['set'], r['blocks'], r['doubt']) for r in ROWS if run(r)[0] != r['doubt']], [('tensile', 2, False)])
        self.assertEqual([r for r in ROWS if no_source(r) and not run(r)[0]], [])

    def test_asking_everything_decides_the_same(self):
        for r in ROWS:
            possible, _ = engine.study(known(r, READERS), r['silenced'])
            self.assertEqual(len(possible) > 1 or True in possible, r['doubt'] or no_source(r), r)

    def test_a_decision_taken_early_is_the_one_of_all_the_readings(self):
        for r in ROWS:
            final, _ = engine.study(known(r, READERS), r['silenced'])
            for n in range(4):
                for some in itertools.combinations(READERS, n):
                    self.assertLessEqual(final, engine.study(known(r, some))[0], (r, some))

    def test_a_failure_never_accepts_a_block_in_doubt(self):
        for n in (1, 2, 3):
            for fails in itertools.combinations((MINERU, DOCTR, engine.JEV), n):
                self.assertEqual([r for r in ROWS if r['doubt'] and not run(r, fails)[0]], [], fails)

    def test_a_reading_is_asked_only_when_it_can_change_the_decision(self):   # the other 3,520 blocks need none
        self.assertEqual(sum(r['blocks'] for r in ROWS if run(r)[1]), 1336)

    def test_another_model_does_not_start(self):
        with mock.patch.object(engine, 'MODEL_SHA256', '0' * 64), self.assertRaises(RuntimeError):
            engine.read_model()


if __name__ == '__main__':
    unittest.main()
