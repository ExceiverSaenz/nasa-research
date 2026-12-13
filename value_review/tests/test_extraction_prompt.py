"""Tests of a run's prompt (72-extraction-interface-contract.md, OP-X03): AC-X03, AC-X04, BR-X02."""
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review import schemas  # noqa: E402
from value_review.service.extraction.prompt import field_line, with_field_ids, writer_request  # noqa: E402
from value_review.tests.test_extraction_runs import API, SONNET, ExtractionBase  # noqa: E402


CONTENT = {'description': 'Sub-size specimens.', 'groups': [
    {'group_id': 'g_1', 'name': 'Results', 'fields': [
        {'field_id': 'f_ys', 'name': 'Yield strength', 'type': 'number', 'unit': 'MPa', 'allowed': [], 'multiple': False, 'description': 'At 0.2 % offset.'},
        {'field_id': 'f_ratio', 'name': 'Ratio', 'type': 'calculated', 'unit': '', 'allowed': [], 'multiple': False, 'description': ''}]},
    {'group_id': 'g_2', 'name': 'Material', 'fields': [
        {'field_id': 'f_cls', 'name': 'Class', 'type': 'category', 'unit': '', 'allowed': ['steel', 'alloy'], 'multiple': True, 'description': ''}]}]}


class Writer(unittest.TestCase):
    def test_the_request_holds_the_system_prompt_and_every_field_in_order(self):   # AC-X03
        text = writer_request('You write prompts.', 'Tensile', 3, CONTENT)
        self.assertTrue(text.startswith('You write prompts.\n\n# Schema\n\n"Tensile" (version 3)'))
        self.assertIn('Sub-size specimens.', text)
        self.assertLess(text.index('### Results'), text.index('### Material'))
        self.assertIn('- **Yield strength** (`f_ys`) · number; unit MPa. At 0.2 % offset.', text)
        self.assertIn('- **Class** (`f_cls`) · category; one or more of: steel, alloy; if none fits, give the paper’s own word as a new value', text)
        strict = {**CONTENT['groups'][1]['fields'][0], 'allow_new': False}
        self.assertIn('only these values, written exactly so; if none fits, leave the field out', field_line(strict))
        self.assertNotIn('(`f_ratio`)', text)
        self.assertIn('must not ask for these calculated fields; they are computed later: Ratio.', text)
        self.assertIn('Do not extract anything yourself.', text)
        self.assertEqual(field_line({'field_id': 'x', 'name': 'X', 'type': 'text', 'unit': '', 'allowed': [], 'multiple': False, 'description': ' '}),
                         '- **X** (`x`) · text')

    def test_the_field_ids_follow_the_written_prompt(self):
        text = with_field_ids('  Read the paper.\n', CONTENT)
        self.assertEqual(text, 'Read the paper.\n\n## Field ids\n\nIn `field_id` use exactly one of these ids: '
                               '`f_ys` Yield strength; `f_cls` Class.\n')
        self.assertEqual(with_field_ids('Read.', {'groups': []}), 'Read.\n')


class Prompt(ExtractionBase):
    def setUp(self):
        super().setUp()
        self.rid = self.new_run()['id']
        self.base = f'{API}/runs/{self.rid}/prompt'

    def save(self, text, match, **extra):
        return self.c.post(f'{self.base}/versions', json={'text': text, **extra}, headers={'If-Match': match})

    def write(self, rid=None):
        return self.c.post(f'{API}/runs/{rid or self.rid}/prompt/write')

    def calls(self):
        return [r for r in self.fake.requests if 'prompt' in r]

    def test_write_asks_the_runs_model_once_and_saves_nothing(self):   # AC-X03, BR-X02, BR-X10
        self.fake.requests.clear()
        r = self.write()
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        system = self.c.get('/api/v1/system-prompts/extraction').json()['text'].strip()
        content = self.c.get('/api/v1/schemas/tensile-properties/versions/1').json()['content']
        ids = [f['field_id'] for g in content['groups'] for f in g['fields']]

        [call] = self.calls()
        self.assertEqual((call['provider'], call['model'], call['pdf_bytes']), ('anthropic', SONNET.split(':')[1], 0))
        self.assertTrue(call['prompt'].startswith(system))
        positions = [call['prompt'].index(f'(`{i}`)') for i in ids]
        self.assertEqual(positions, sorted(positions))   # schema order
        self.assertTrue(body['text'].startswith('# Extraction prompt (fake)'))
        self.assertNotIn(system.splitlines()[0], body['text'])
        listed = body['text'].split('## Field ids', 1)[1]
        self.assertTrue(all(f'`{i}` ' in listed for i in ids))
        self.assertEqual((body['system_prompt_version'], body['schema_ref'], body['usd']),
                         (1, {'id': 'tensile-properties', 'version': 1}, 0.008))
        ctx = self.c.app.state.extraction
        self.assertEqual(ctx.spending.spent(self.anthropic, ctx.month()), 0.008)
        self.assertFalse((self.data / 'extraction' / 'runs' / self.rid / 'prompt').exists())   # not saved

    def test_the_extraction_model_receives_the_saved_prompt_only(self):   # ADR-037
        body = self.write().json()
        self.assertEqual(self.save(body['text'], '"0"', system_prompt_version=1).status_code, 201)
        self.fake.requests.clear()
        job = self.c.post(f'{API}/runs/{self.rid}/tests', json={'papers': ['7']}).json()
        for _ in range(300):
            job = self.c.get(f'{API}/tests/{job["id"]}').json()
            if job['status'] == 'done':
                break
            time.sleep(0.1)
        self.assertEqual(job['papers'][0]['status'], 'done', job)
        [call] = self.calls()
        self.assertEqual(call['prompt'], body['text'])
        self.assertGreater(call['pdf_bytes'], 0)
        self.assertNotIn('You write extraction prompts', call['prompt'])

    def test_write_is_refused_before_any_call(self):   # BR-X07
        self.c.put('/api/v1/models', json={'enabled': [], 'default': None})
        self.fake.requests.clear()
        r = self.write()
        self.assertEqual((r.status_code, r.json()['error']['code']), (409, 'model_unavailable'))
        store = self.c.app.state.extraction.runs
        run, _ = store.read(self.rid)
        store.write({**run, 'status': 'complete', 'launched_at': '2026-11-26T10:00:00Z', 'prompt_version': 1})
        self.assertEqual(self.write().json()['error']['code'], 'run_locked')
        self.assertEqual(self.calls(), [])

    def test_write_reports_a_provider_failure_and_an_empty_answer(self):
        self.addCleanup(self.fake.failures.clear)
        self.addCleanup(setattr, self.fake, 'write', self.fake.write)
        retries = self.c.get('/api/v1/settings').json()['extraction']['retries']
        self.fake.failures.extend([500] * (1 + retries))
        self.c.app.state.extraction.backoff = 0
        r = self.write()
        self.assertEqual((r.status_code, r.json()['error']['code']), (502, 'provider_error'))
        ctx = self.c.app.state.extraction
        self.assertEqual(ctx.spending.spent(self.anthropic, ctx.month()), 0)
        self.fake.write = lambda _request: {'prompt': '  '}
        r = self.write()
        self.assertEqual((r.status_code, r.json()['error']['code']), (502, 'bad_answer'))

    def ask(self, message, text='Read the paper.\nGive the page.\n\n## Field ids\n\nIn `field_id` use: `a` Give the page.\n', **extra):
        return self.c.post(f'{self.base}/assistant', json={'text': text, 'messages': [{'role': 'expert', 'text': message}], **extra})

    def test_the_assistant_proposes_and_saves_nothing(self):   # OP-X08, AC-X26
        self.fake.requests.clear()
        r = self.ask('replace Give the page. with Give the page and the table.')
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()['changes'], r.json()['left_out'], r.json()['usd']),
                         ([{'kind': 'replace', 'from': 'Give the page.', 'to': 'Give the page and the table.'}], 0, 0.008))
        [call] = self.calls()
        system = self.c.get('/api/v1/system-prompts/extraction').json()['text'].strip()
        for part in (system, '(`yield_strength`)', '<text>\nRead the paper.', 'the PDF of one paper'):
            self.assertIn(part, call['prompt'])
        self.assertEqual(call['model'], SONNET.split(':')[1])
        ctx = self.c.app.state.extraction
        self.assertEqual(ctx.spending.spent(self.anthropic, ctx.month()), 0.008)
        self.assertFalse((self.data / 'extraction' / 'runs' / self.rid / 'prompt').exists())
        r = self.ask('replace In `field_id` use with Use')   # the list of field ids belongs to the tool
        self.assertEqual((r.json()['changes'], r.json()['left_out']), ([], 1))

    def test_a_rewrite_by_the_assistant_keeps_the_field_ids(self):
        self.addCleanup(setattr, self.fake, 'assist', self.fake.assist)
        self.fake.assist = lambda _request: {'reply': '', 'changes': [{'kind': 'add', 'from': '', 'to': 'x'}, {'kind': 'rewrite', 'from': '', 'to': 'Read it.'}]}
        [change] = self.ask('Shorter').json()['changes']
        self.assertTrue(change['to'].startswith('Read it.\n\n## Field ids\n\n'))
        self.assertIn('`yield_strength`', change['to'])

    def test_the_assistant_is_refused_on_a_launched_run_or_without_a_model(self):
        self.assertEqual(self.ask('Hi', messages=[]).status_code, 400)
        self.fake.requests.clear()
        store = self.c.app.state.extraction.runs
        run, _ = store.read(self.rid)
        store.write({**run, 'status': 'complete', 'launched_at': '2026-11-26T10:00:00Z', 'prompt_version': 1})
        self.assertEqual(self.ask('Hi').json()['error']['code'], 'run_locked')
        store.write(run)
        self.c.put('/api/v1/models', json={'enabled': [], 'default': None})
        self.assertEqual(self.ask('Hi').json()['error']['code'], 'model_unavailable')
        self.assertEqual(self.calls(), [])

    def test_versions_restore_conflict_and_export(self):   # AC-X04
        self.assertEqual(self.c.get(self.base).json()['n'], 0)
        r = self.save('First.', '"0"', system_prompt_version=1, note=' mine ')
        self.assertEqual((r.status_code, r.json()['n'], r.json()['note'], r.headers['etag']), (201, 1, 'mine', '"1"'))
        self.assertEqual(self.save('Second.', '"1"').json()['n'], 2)
        r = self.save('Late.', '"1"')
        self.assertEqual((r.status_code, r.json()['error']['code'], r.json()['error']['details']), (409, 'version_conflict', {'current': 2}))
        self.assertEqual(self.c.post(f'{self.base}/versions', json={'text': 'x'}).status_code, 428)
        r = self.c.post(f'{self.base}/versions/1/restore', headers={'If-Match': '"2"'})
        self.assertEqual((r.status_code, r.json()['n'], r.json()['note'], r.json()['system_prompt_version']), (201, 3, 'Restored from v1', 1))
        current = self.c.get(self.base)
        self.assertEqual((current.json()['text'], current.headers['etag'], current.json()['stale_schema']), ('First.', '"3"', False))
        listed = self.c.get(f'{self.base}/versions').json()['versions']
        self.assertEqual([(v['n'], v.get('restored_from')) for v in listed], [(3, 1), (2, None), (1, None)])
        stored = json.loads((self.data / 'extraction' / 'runs' / self.rid / 'prompt' / 'v3.json').read_text(encoding='utf-8'))
        self.assertEqual(schemas.errors('prompt-version', stored), [])
        r = self.c.get(f'{API}/runs/{self.rid}/prompt.md')
        self.assertEqual((r.text, r.headers['content-disposition']), ('First.', 'attachment; filename="sonnet-test-prompt.md"'))
        self.assertEqual(self.c.get(f'{self.base}/versions/9').status_code, 404)

    def test_the_20_latest_are_kept_and_numbers_never_reused(self):   # BR-X02
        for n in range(22):
            self.assertEqual(self.save(f'Text {n}.', f'"{n}"').status_code, 201)
        nums = [v['n'] for v in self.c.get(f'{self.base}/versions').json()['versions']]
        self.assertEqual((nums[0], nums[-1], len(nums)), (22, 3, 20))
        self.assertEqual(self.save('Next.', '"22"').json()['n'], 23)

    def test_a_prompt_for_another_schema_version_is_flagged(self):
        self.save('First.', '"0"')
        store = self.c.app.state.extraction.runs
        run, _ = store.read(self.rid)
        store.write({**run, 'schema_ref': {'id': 'tensile-properties', 'version': 2}})
        self.assertTrue(self.c.get(self.base).json()['stale_schema'])   # nothing rewritten by itself

    def test_empty_text_and_a_locked_run(self):
        self.assertEqual(self.save('  \n', '"0"').status_code, 400)
        self.save('First.', '"0"')
        store = self.c.app.state.extraction.runs
        run, _ = store.read(self.rid)
        store.write({**run, 'status': 'complete', 'launched_at': '2026-11-26T10:00:00Z', 'prompt_version': 1})
        r = self.save('Changed.', '"1"')
        self.assertEqual((r.status_code, r.json()['error']['code']), (409, 'run_locked'))
        self.assertEqual(self.c.get(self.base).json()['text'], 'First.')


if __name__ == '__main__':
    unittest.main()
