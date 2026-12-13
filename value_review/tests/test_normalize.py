"""Tests of Normalize (90-normalize-specification.md, 92-normalize-interface-contract.md): AC-N01 to AC-N13, against the
local fake provider (no real key, no real call)."""
import hashlib
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from value_review import schemas  # noqa: E402
from value_review.domain import normalize as nz  # noqa: E402
from value_review.domain.state import empty_state  # noqa: E402
from value_review.ingest import ingest_run  # noqa: E402
from value_review.service import sources as pairs  # noqa: E402
from value_review.tests.test_extraction_runs import SONNET, ExtractionBase  # noqa: E402

API = '/api/v1/normalize'
SID = pairs.DEFAULT_ID
YS = 'yield_strength'


def digest(folder):
    """sha256 of every file under a folder (Review's files must never change, AC-N13)."""
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob('*')) if p.is_file()}


class Pure(unittest.TestCase):
    """BR-N02, BR-N05, BR-N07: the reviewed input, formats, patterns, the draft and Outdated."""
    FIELD = {'field_id': YS, 'label': 'Yield strength', 'type': 'number', 'unit': 'MPa', 'allowed': []}

    def values(self, *pairs_):
        return [{'id': f'p~o{i}', 'paper': 'p', 'value': v, 'unit': u} for i, (v, u) in enumerate(pairs_)]

    def test_reviewed_values_leave_out_rejected_and_empty(self):   # BR-N02
        version = {'n': 2, 'values': [
            {'observation_id': 'o1', 'feature_id': YS, 'record_ids': ['r1'], 'record_labels': ['SS-J'], 'value': '710', 'unit': 'MPa', 'status': 'accepted'},
            {'observation_id': 'o2', 'feature_id': YS, 'record_ids': ['r1'], 'record_labels': ['SS-J'], 'value': '1', 'unit': 'MPa', 'status': 'rejected'},
            {'observation_id': 'o3', 'feature_id': YS, 'record_ids': ['r1'], 'record_labels': ['SS-J'], 'value': ' ', 'unit': '', 'status': 'pending'}]}
        got = nz.reviewed_values({'7': version, '8': None})
        self.assertEqual([(v['id'], v['version_n']) for v in got], [('7~o1', 2)])

    def test_formats_and_patterns(self):   # BR-N05, AC-N03
        vals = self.values(('710 ± 25', 'MPa'), ('455', 'MPa'), ('103', 'ksi'), ('600–650', 'MPa'), ('> 700', 'MPa'), ('about 0.7', 'GPa'))
        self.assertEqual([(f['name'], f['n']) for f in nz.formats(self.FIELD, vals)], [('MPa', 4), ('GPa', 1), ('ksi', 1)])
        found = {p['key']: p['example'] for p in nz.patterns(self.FIELD, vals)}
        self.assertEqual(found, {'pm': '710 ± 25 MPa', 'plain': '455 MPa', 'unit': '103 ksi', 'range': '600–650 MPa',
                                 'ineq': '> 700 MPa', 'words': 'about 0.7 GPa'})

    def test_the_assistant_sees_the_feature_its_values_and_the_rule(self):   # AC-N03, ADR-045
        from value_review.service.assistant import Message
        from value_review.service.normalize import MAX_VALUES_SHOWN, assistant_request
        rule = {'text': 'Copy it.', 'context': 'Room temperature.', 'output_fields': [{'label': 'Value', 'on': True}, {'label': 'Note', 'on': False}],
                'examples': [{'raw': '1', 'out': '1.0'}], 'decimals': '1'}
        vals = self.values(('710 ± 25', 'MPa'), ('710 ± 25', 'MPa'), ('103', 'ksi'), *((str(i), 'MPa') for i in range(200, 200 + MAX_VALUES_SHOWN)))
        text = assistant_request('System.', self.FIELD, rule, vals, [Message(role='expert', text='Convert ksi')])
        for part in ('System.', 'Target unit: MPa', '- Value ± uncertainty · 2 values, for example 710 ± 25 MPa', '- 710 ± 25 MPa · 2 values',
                     '- … and 2 more different values', 'Context: Room temperature.', 'Output fields: Value\n', 'Decimals: 1', '1 → 1.0',
                     '<text>\nCopy it.\n</text>', 'Convert ksi'):
            self.assertIn(part, text)
        self.assertNotIn('Allowed values', text)

    def test_a_category_says_whether_new_values_are_accepted(self):
        from value_review.service.normalize import build_prompt
        cat = {'label': 'Group', 'type': 'category', 'unit': '', 'allowed': ['SS316', 'RPVS']}
        rule = {'text': 'Map it.', 'context': '', 'output_fields': [], 'follow_examples': False, 'examples': [], 'decimals': 'paper'}
        self.assertIn('A new value is accepted', build_prompt('S.', cat, rule, []))
        self.assertIn('Only these values', build_prompt('S.', {**cat, 'allow_new': False}, rule, []))

    def test_categories_and_text(self):
        cat = {'field_id': 'g', 'label': 'Group', 'type': 'category', 'unit': '', 'allowed': ['SS316', 'RPVS']}
        vals = self.values(('ss316', ''), ('JFMS', ''), ('JFMS', ''))
        self.assertEqual([(f['name'], f['n']) for f in nz.formats(cat, vals)], [('JFMS', 2), ('ss316', 1)])
        self.assertEqual([(p['key'], p['n']) for p in nz.patterns(cat, vals)], [('other', 2), ('allowed', 1)])
        self.assertEqual(nz.patterns({**cat, 'type': 'text'}, vals), [])

    def test_tidy_spacing_and_capital_letters(self):   # BR-N12
        text = {'type': 'text', 'allowed': []}
        vals = self.values(('SS316', ''), ('ss316', ''), ('SS316', ''), ('Hot  rolled', ''), ('Co', ''))
        self.assertEqual([v for v, _u in nz.tidy(text, vals).values()], ['SS316', 'SS316', 'SS316', 'Hot rolled', 'Co'])
        self.assertEqual(nz.tidy_changes(text, vals), {'n': 2, 'changes': [{'from': 'ss316', 'to': 'SS316', 'n': 1}, {'from': 'Hot  rolled', 'to': 'Hot rolled', 'n': 1}]})
        self.assertEqual(nz.tidy_changes({**text, 'type': 'number', 'schema_type': 'text'}, vals)['n'], 2)   # names with digits, as_reviewed
        cat = {'type': 'category', 'allowed': ['Hot Rolled']}   # an allowed value wins over the most frequent spelling
        self.assertEqual({v for v, _u in nz.tidy(cat, self.values(('hot rolled', ''), ('hot rolled', ''), ('other', ''))).values()}, {'Hot Rolled', 'other'})
        self.assertEqual(list(nz.tidy(self.FIELD, self.values(('710  ± 25', 'MPa'), ('1', 'mPa'))).values()), [('710 ± 25', 'MPa'), ('1', 'mPa')])

    def test_the_rounding_of_the_rule_reaches_the_request(self):   # BR-N04, BR-N06
        from value_review.service.normalize import build_prompt
        field = {'label': 'Strain Rate', 'type': 'number', 'unit': '1/s'}
        rule = {'text': 'Copy it.', 'context': '', 'output_fields': [{'label': 'Value', 'on': True}], 'follow_examples': False,
                'examples': [], 'decimals': 'paper'}
        values = [{'id': 'a', 'value': '1', 'unit': ''}]
        self.assertNotIn('Round the value', build_prompt('System.', field, rule, values))
        self.assertIn('Round the value to 1 decimal.', build_prompt('System.', field, {**rule, 'decimals': '1'}, values))
        self.assertIn('Round the value to 0 decimals.', build_prompt('System.', field, {**rule, 'decimals': '0'}, values))

    def test_outdated_and_missing_answers(self):   # BR-N07, BR-N06
        s = {'paper': '7', 'version_n': 1, 'rule_version': 2}
        self.assertFalse(nz.is_outdated(s, {'7': 1}, 2))
        self.assertTrue(nz.is_outdated(s, {'7': 2}, 2))
        self.assertTrue(nz.is_outdated(s, {'7': 1}, 3))
        batch = [{'id': 'a', 'value': '1'}, {'id': 'b', 'value': 'x'}]
        got = nz.answer_by_id(batch, {'results': [{'id': 'a', 'case': 'Plain value', 'fields': [], 'unit': 'MPa', 'display': '1 MPa', 'flag': False,
                                                   'note': ''}, {'id': 'zzz', 'case': 'Plain value', 'fields': [], 'unit': None, 'display': '',
                                                                 'flag': False, 'note': ''}]})
        self.assertEqual(sorted(got), ['a', 'b'])
        self.assertEqual((got['b']['case'], got['b']['flag'], got['b']['display']), ('Not normalized', True, 'x'))


class Service(ExtractionBase):
    """The first workflow and its failures on the default folder pair, paper 7 submitted once."""
    def setUp(self):
        super().setUp()
        self.c.app.state.extraction.backoff = 0
        self.fake.requests.clear()
        self.fake.failures.clear()
        self.fake.delay = 2.0
        self.fake.normalize = __import__('value_review.tests.fake_provider', fromlist=['x']).normalize_for
        r = self.c.post('/api/v1/sources/default/papers/7/versions', json={'state': empty_state()}, headers={'If-Match': '"0"'})
        assert r.status_code == 201, r.text
        self.review = self.data / 'annotations'

    def feature(self, fid=YS):
        return next(f for f in self.c.get(f'{API}/{SID}/features').json()['features'] if f['field_id'] == fid)

    def save(self, text='Normalize Yield strength to MPa.\n- Value ± uncertainty: split it.', match='"0"', decision='norm', **extra):
        body = {'decision': decision, 'text': text, **extra}
        return self.c.post(f'{API}/{SID}/rules/{YS}/versions', json=body, headers={'If-Match': match})

    def apply(self, **extra):
        return self.c.post(f'{API}/{SID}/apply', json={'model': SONNET, **extra})

    def ask(self, message, text='Copy it.', **extra):
        return self.c.post(f'{API}/{SID}/rules/{YS}/assistant', json={'rule': {'decision': 'norm', 'text': text}, 'model': SONNET,
                                                                      'messages': [{'role': 'expert', 'text': message}], **extra})

    def test_the_assistant_is_refused_or_fails_without_changes(self):   # OP-N04
        self.assertEqual(self.ask('Hi', model='anthropic:other').json()['error']['code'], 'model_unavailable')
        self.assertEqual(self.ask('Hi', messages=[{'role': 'assistant', 'text': 'Hi'}]).status_code, 400)
        self.assertEqual(self.c.post(f'{API}/{SID}/rules/nothing/assistant', json={'rule': {'decision': 'norm'}, 'model': SONNET,
                                     'messages': [{'role': 'expert', 'text': 'Hi'}]}).status_code, 404)
        self.assertEqual([r for r in self.fake.requests if 'prompt' in r], [])
        self.fake.failures.append(401)
        self.assertEqual((self.ask('Hi').status_code, self.ask('replace Copy with Keep').json()['changes']),
                         (502, [{'kind': 'replace', 'from': 'Copy', 'to': 'Keep'}]))

    def idle(self):
        self.assertTrue(self.c.app.state.normalize.wait_idle(20))
        return self.c.get(f'{API}/{SID}/apply').json()

    def test_first_workflow(self):   # AC-N01, N02, N04, N05, N10, N11, N13
        before = digest(self.review / 'versions') | digest(self.data / 'originals')
        row = next(x for x in self.c.get(f'{API}/extractions').json()['extractions'] if x['sid'] == SID)
        self.assertEqual((row['papers'], row['reviewed'], row['schema_ref']['id']), (1, 1, 'tensile-properties'))
        f = self.feature()
        self.assertEqual((f['status'], f['decision'], f['count'], f['formats'][0]['name']), ('none', 'none', 1, 'MPa'))
        chat = self.ask('Draft the rule.', text='')
        self.assertEqual(chat.status_code, 200, chat.text)
        self.assertEqual([(c['kind'], c['to'].splitlines()[1]) for c in chat.json()['changes']],
                         [('rewrite', '- Value ± uncertainty (e.g. 710 ± 25 MPa): split into value and uncertainty.')])
        self.assertIn('- 710 ± 25 MPa · 1 value', self.fake.requests[-1]['prompt'])
        self.assertEqual(self.feature()['status'], 'none')   # nothing saved
        r = self.save()
        self.assertEqual((r.status_code, r.json()['n'], r.headers['etag']), (201, 1, '"1"'))
        self.assertEqual(self.feature()['status'], 'ready')
        est = self.c.get(f'{API}/{SID}/estimate', params={'model': SONNET}).json()
        self.assertEqual((est['values'], est['batches'], est['blocked'], est['price_known']), (1, 1, [], True))
        self.assertEqual(self.apply().status_code, 202)
        st = self.idle()
        self.assertEqual((st['status'], st['features'][YS]['status'], st['features'][YS]['batches_done']), ('complete', 'done', 1))
        self.assertGreater(self.c.app.state.extraction.spending.spent(self.anthropic, self.c.app.state.extraction.month()), 0)
        body = self.c.get(f'{API}/{SID}/features/{YS}/values').json()
        v = body['cases'][0]['values'][0]
        self.assertEqual((body['cases'][0]['case'], v['fields'], v['rule_version'], v['model'], v['status'], v['outdated']),
                         ('Value ± uncertainty', [{'name': 'Value', 'value': '710'}, {'name': 'Uncertainty (±)', 'value': '25'}], 1, SONNET,
                          'to_validate', False))
        stored = json.loads((self.data / 'normalize' / SID / 'values' / f'{YS}.json').read_text(encoding='utf-8'))
        self.assertEqual(schemas.errors('normalized-values', stored), [])
        self.assertEqual(stored['values'][v['id']]['system_prompt_version'], 1)
        prompt = self.fake.requests[-1]['prompt']
        self.assertIn('# Rule\nNormalize Yield strength to MPa.', prompt)
        self.assertIn('"value": "710 ± 25"', prompt)
        # validate: a rejection needs a reason, then results and the CSV hold only validated values
        r = self.c.patch(f'{API}/{SID}/values/{v["id"]}', json={'status': 'rejected'})
        self.assertEqual((r.status_code, r.json()['error']['code']), (422, 'reason_required'))
        r = self.c.patch(f'{API}/{SID}/values/{v["id"]}', json={'status': 'unsure'})
        self.assertEqual(r.json()['by'], 'Expert reviewer')
        self.assertEqual(self.c.get(f'{API}/{SID}/results').json()['left_out']['to_validate'], 1)
        self.assertEqual(self.c.post(f'{API}/{SID}/features/{YS}/accept-case', json={'case': 'Value ± uncertainty'}).json(), {'accepted': 0})
        self.c.patch(f'{API}/{SID}/values/{v["id"]}', json={'status': 'to_validate'})
        self.assertEqual(self.c.post(f'{API}/{SID}/features/{YS}/accept-case', json={'case': 'Value ± uncertainty'}).json(), {'accepted': 1})
        self.assertEqual(self.feature()['status'], 'done')
        res = self.c.get(f'{API}/{SID}/results').json()
        col = next(i for i, c in enumerate(res['columns']) if c['id'] == YS)
        cell = next(r['cells'][col] for r in res['rows'] if r['cells'][col]['status'] != 'empty')
        self.assertEqual((cell, res['left_out']['to_validate']), ({'value': '710 · ± 25 MPa', 'status': 'ok'}, 0))
        self.c.put('/api/v1/settings', json={'csv_delimiter': ';', 'csv_encoding': 'utf8'})
        csv_text = self.c.get(f'{API}/{SID}/results.csv').content.decode('utf-8')
        header = csv_text.splitlines()[0]
        self.assertEqual(header.split(';'), ['paper', 'record', 'Al content', 'Yield strength · Value', 'Yield strength · Uncertainty (±)', 'Yield strength · unit'])
        self.assertNotIn('Lower and upper bound', header)   # empty in every row: left out (BR-N09)
        self.assertNotIn('Qualifier', header)
        self.assertIn(';710;25;MPa', csv_text)
        self.assertTrue(all(len(line.split(';')) == 6 for line in csv_text.splitlines() if line))   # every row has the columns of the header
        self.assertEqual(digest(self.review / 'versions') | digest(self.data / 'originals'), before)   # AC-N13

    def test_rule_versions_conflict_and_restore(self):   # AC-N04
        self.save(text='first')
        self.assertEqual(self.save(text='second', match='"1"').json()['n'], 2)
        r = self.save(text='late', match='"1"')
        self.assertEqual((r.status_code, r.json()['error']['code'], r.json()['error']['details']), (409, 'version_conflict', {'current': 2}))
        r = self.c.post(f'{API}/{SID}/rules/{YS}/versions/1/restore', headers={'If-Match': '"2"'})
        self.assertEqual((r.status_code, r.json()['n'], r.json()['text']), (201, 3, 'first'))
        self.assertEqual([v['n'] for v in self.c.get(f'{API}/{SID}/rules/{YS}/versions').json()['versions']], [3, 2, 1])
        self.c.put('/api/v1/settings', json={'keep_rule_versions': 2})
        self.save(text='fourth', match='"3"')
        self.assertEqual([v['n'] for v in self.c.get(f'{API}/{SID}/rules/{YS}/versions').json()['versions']], [4, 3])

    def test_blocked_and_nothing_to_do(self):   # AC-N06
        self.save()
        self.c.patch(f'/api/v1/keys/{self.anthropic}', json={'monthly_limit_usd': 0})
        r = self.apply()
        self.assertEqual((r.status_code, r.json()['error']['code']), (409, 'key_at_limit'))
        self.assertEqual(self.c.get(f'{API}/{SID}/estimate', params={'model': SONNET}).json()['blocked'][0]['code'], 'key_at_limit')
        self.assertEqual(self.c.get(f'{API}/{SID}/apply').json()['status'], 'idle')
        r = self.c.post(f'{API}/{SID}/apply', json={'model': 'anthropic:not-enabled'})
        self.assertEqual(r.json()['error']['code'], 'model_unavailable')
        self.c.patch(f'/api/v1/keys/{self.anthropic}', json={'monthly_limit_usd': None})
        self.save(text='', match='"1"')
        r = self.apply(features=[YS])
        self.assertEqual((r.status_code, r.json()['error']['code']), (409, 'rule_empty'))

    def test_a_failed_batch_and_retry(self):   # AC-N07
        self.save()
        self.c.put('/api/v1/settings', json={'extraction': {'parallel': 1, 'retries': 1, 'minutes': 10, 'warn_usd': 5}})
        self.fake.failures.extend([500, 500])
        self.apply()
        st = self.idle()
        self.assertEqual((st['features'][YS]['status'], self.feature()['status']), ('failed', 'failed'))
        self.assertIn('error', st['features'][YS]['error'])
        r = self.c.post(f'{API}/{SID}/apply/features/{YS}/retry')
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.idle()['features'][YS]['status'], 'done')

    def test_pause_and_restart_resume(self):   # AC-N08
        self.save()
        self.c.put('/api/v1/settings', json={'extraction': {'parallel': 1, 'retries': 0, 'minutes': 10, 'warn_usd': 5}})
        state = {'status': 'running', 'model': SONNET, 'key_id': self.anthropic, 'started_at': '2026-11-27T10:00:00Z', 'finished_at': None,
                 'usd': 0, 'features': {YS: {'status': 'normalizing', 'values': 1, 'batches': 1, 'batches_done': 0, 'rule_version': 1,
                                             'error': None, 'usd': 0}}}
        path = self.data / 'normalize' / SID / 'apply.json'
        path.write_text(json.dumps(state), encoding='utf-8')
        st = self.c.get(f'{API}/{SID}/apply').json()   # as after a restart: nothing is running in this process
        self.assertEqual((st['status'], st['features'][YS]['status']), ('paused', 'queued'))
        self.assertEqual(self.c.post(f'{API}/{SID}/apply/resume').status_code, 202)
        self.assertEqual(self.idle()['features'][YS]['status'], 'done')
        self.assertEqual(len([r for r in self.fake.requests if r.get('prompt')]), 1)

    def test_outdated_after_a_new_rule_or_a_new_review(self):   # AC-N09
        self.save()
        self.apply()
        self.idle()
        vid = self.c.get(f'{API}/{SID}/features/{YS}/values').json()['cases'][0]['values'][0]['id']
        self.save(text='Another rule.', match='"1"')
        self.assertEqual(self.feature()['status'], 'outdated')
        r = self.c.patch(f'{API}/{SID}/values/{vid}', json={'status': 'accepted'})
        self.assertEqual((r.status_code, r.json()['error']['code']), (409, 'value_outdated'))
        self.assertEqual(self.c.get(f'{API}/{SID}/results').json()['left_out']['outdated'], 1)
        self.assertEqual(self.c.get(f'{API}/{SID}/estimate', params={'model': SONNET}).json()['values'], 1)
        self.apply()
        self.idle()
        self.assertEqual(self.c.patch(f'{API}/{SID}/values/{vid}', json={'status': 'accepted'}).status_code, 200)
        # the paper submitted again in Review: its values are Outdated
        r = self.c.post('/api/v1/sources/default/papers/7/versions', json={'state': empty_state()}, headers={'If-Match': '"1"'})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.feature()['status'], 'outdated')
        self.assertEqual(self.c.get(f'{API}/{SID}/apply').json()['status'], 'complete')

    def test_try_writes_nothing(self):   # AC-N12
        rule = {'decision': 'norm', 'text': 'Split it.'}
        r = self.c.post(f'{API}/{SID}/rules/{YS}/try', json={'rule': rule, 'model': SONNET})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([(x['reviewed'], x['display']) for x in r.json()['results']], [('710 ± 25 MPa', '710 · ± 25 MPa')])
        self.assertFalse((self.data / 'normalize' / SID / 'values').exists())
        self.assertFalse((self.data / 'normalize' / SID / 'rules').exists())

    def test_rules_of_another_extraction(self):   # AC-N14, BR-N11
        self.save(text='Convert to MPa.', examples=[{'raw': '1 ksi', 'out': '6.89 MPa'}])
        pair = self.c.get('/api/v1/settings').json()['sources'][0]
        other = {'name': 'Again', 'run_dir': pair['run_dir'], 'pdf_dir': pair['pdf_dir']}
        r = self.c.put('/api/v1/settings', json={'sources': [pair, other]})
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()['sources'][1]['id']
        self.assertEqual(self.c.get(f'{API}/{SID}/copy-rules').json(), {'extractions': []})   # the other one has no rules
        ingest_run(self.run, self.pdfs, pairs.source_dir(self.data, sid) / 'originals')
        r = self.c.post(f'/api/v1/sources/{sid}/papers/7/versions', json={'state': empty_state()}, headers={'If-Match': '"0"'})
        self.assertEqual(r.status_code, 201, r.text)
        got = self.c.get(f'{API}/{sid}/copy-rules').json()['extractions']
        self.assertEqual([(x['sid'], len(x['rules'])) for x in got], [(SID, 1)])
        rule = got[0]['rules'][0]
        self.assertEqual((rule['field_id'], rule['from_version'], rule['version'], rule['same'], rule['rule']['text'], rule['rule']['examples']),
                         (YS, 1, 0, False, 'Convert to MPa.', [{'raw': '1 ksi', 'out': '6.89 MPa'}]))
        self.assertEqual(self.c.get(f'{API}/{sid}/rules/{YS}').json()['n'], 0)   # looking copies nothing
        r = self.c.post(f'{API}/{sid}/rules/{YS}/versions', json={**rule['rule'], 'note': 'Copied from run, v1'}, headers={'If-Match': '"0"'})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertTrue(self.c.get(f'{API}/{sid}/copy-rules').json()['extractions'][0]['rules'][0]['same'])

    def test_the_reasons_come_from_settings(self):   # BR-T08
        self.c.put('/api/v1/settings', json={'normalize_reasons': ['Wrong unit']})
        self.assertEqual(self.c.get(f'{API}/{SID}/features/{YS}/values').json()['reasons'], ['Wrong unit'])

    def test_a_typed_price_counts_for_the_key(self):   # ADR-046
        self.save()
        model = 'openai:gpt-test-1'
        self.assertIsNone(self.c.get(f'{API}/{SID}/estimate', params={'model': model}).json()['usd'])
        self.c.put('/api/v1/models/price', json={'id': model, 'price': {'input': 100, 'output': 100}})
        self.assertTrue(self.c.get(f'{API}/{SID}/estimate', params={'model': model}).json()['price_known'])
        self.assertEqual(self.ask('- Range: keep both bounds.', model=model).status_code, 200)
        spent = next(k for k in self.c.get('/api/v1/keys').json() if k['id'] == self.openai)['spent_usd']
        self.assertGreater(spent, 0)
        self.c.patch(f'/api/v1/keys/{self.openai}', json={'monthly_limit_usd': spent / 2})
        self.assertEqual(self.apply(model=model).json()['error']['code'], 'key_at_limit')

    def test_keep_as_is_exports_the_reviewed_value(self):   # BR-N09
        self.save(decision='keep', text='')
        self.assertEqual(self.feature()['status'], 'kept')
        res = self.c.get(f'{API}/{SID}/results').json()
        col = next(i for i, c in enumerate(res['columns']) if c['id'] == YS)
        self.assertIn({'value': '710 ± 25 MPa', 'status': 'ok'}, [r['cells'][col] for r in res['rows']])
        self.assertEqual(self.c.get(f'{API}/{SID}/estimate', params={'model': SONNET}).json()['values'], 0)
        self.assertEqual(self.apply().json()['error']['code'], 'nothing_to_normalize')

    def test_each_record_has_its_own_row(self):   # AC-N17, BR-N09
        real = nz.reviewed_values

        def reviewed(versions):
            base = real(versions)[0]
            group = [f'r{i}' for i in (1, 2, 10)]
            given = [('composition_al', '6', '%', group), (YS, '700', 'MPa', ['r1']), (YS, '710', 'MPa', ['r10']), (YS, '720', 'MPa', ['r2'])]
            return [{**base, 'id': f'7~{i}', 'feature_id': fid, 'value': value, 'unit': unit, 'record_ids': ids, 'record_labels': ['SS-J'] * len(ids)}
                    for i, (fid, value, unit, ids) in enumerate(given)]
        with mock.patch.object(nz, 'reviewed_values', reviewed):
            lines = self.c.get(f'{API}/{SID}/results.csv').content.decode('utf-8-sig').splitlines()
            self.assertEqual(lines[1:], ['7,SS-J,6 %,700 MPa', '7,SS-J,6 %,720 MPa', '7,SS-J,6 %,710 MPa'])   # r1, r2, r10: the same name is not one row
            self.c.post(f'{API}/{SID}/rules/composition_al/versions', json={'decision': 'norm', 'text': 'Copy it.'}, headers={'If-Match': '"0"'})
            res = self.c.get(f'{API}/{SID}/results').json()
            self.assertEqual((len(res['rows']), res['left_out']['not_normalized']), (3, 1))   # one value left out, shown in three rows

    def test_a_cell_keeps_the_status_of_each_of_its_values(self):   # BR-N09; found by the review of the PR
        real = nz.reviewed_values

        def reviewed(versions):
            base = real(versions)[0]
            return [{**base, 'id': f'7~{i}', 'feature_id': YS, 'value': value, 'unit': 'MPa', 'record_ids': ids, 'record_labels': ids}
                    for i, (value, ids) in enumerate((('700', ['r1', 'r2']), ('710', ['r1']), ('720', ['r2'])))]
        with mock.patch.object(nz, 'reviewed_values', reviewed):
            self.save()
            self.assertEqual(self.apply().status_code, 202)
            self.idle()
            self.assertEqual(self.c.patch(f'{API}/{SID}/values/7~0', json={'status': 'rejected', 'reason': 'Not a yield strength'}).status_code, 200)
            res = self.c.get(f'{API}/{SID}/results').json()
            self.assertEqual([(c['status'], c['statuses']) for r in res['rows'] for c in r['cells']], [('pending', ['rejected', 'pending'])] * 2)
            self.assertEqual((res['left_out']['rejected'], res['left_out']['to_validate']), (1, 2))
            self.c.patch(f'{API}/{SID}/values/7~1', json={'status': 'accepted'})
            lines = self.c.get(f'{API}/{SID}/results.csv').content.decode('utf-8-sig').splitlines()
            self.assertEqual(lines[1:], ['7,r1,710,MPa', '7,r2,,'])   # only the validated value of a mixed cell

    def test_tidy_is_exported_and_kept_in_the_versions(self):   # AC-N15, BR-N12
        col = lambda: [r['cells'][next(i for i, c in enumerate(res['columns']) if c['id'] == YS)]['value'] for r in res['rows']]   # noqa: E731
        real = nz.reviewed_values
        spaced = lambda versions: [{**v, 'value': v['value'].replace(' ', '  ')} for v in real(versions)]   # noqa: E731
        with mock.patch.object(nz, 'reviewed_values', spaced):
            self.assertEqual(self.feature()['tidy']['changes'], [{'from': '710  ±  25 MPa', 'to': '710 ± 25 MPa', 'n': 1}])
            self.save(decision='keep', text='')
            res = self.c.get(f'{API}/{SID}/results').json()
            self.assertIn('710  ±  25 MPa', col())
            self.assertTrue(self.save(decision='keep', text='', match='"1"', tidy=True).json()['tidy'])
            res = self.c.get(f'{API}/{SID}/results').json()
            self.assertIn('710 ± 25 MPa', col())
            self.assertIn('710 ± 25 MPa', self.c.get(f'{API}/{SID}/results.csv').text)
        path = next((self.data / 'normalize' / SID / 'rules' / YS).glob('v1.json'))   # a rule saved before this setting
        old = json.loads(path.read_text(encoding='utf-8'))
        del old['tidy']
        path.write_text(json.dumps(old), encoding='utf-8')
        self.assertFalse(self.c.get(f'{API}/{SID}/rules/{YS}/versions/1').json()['tidy'])

    def test_unknown_feature_and_source(self):
        self.assertEqual(self.c.get(f'{API}/{SID}/rules/nope').status_code, 404)
        self.assertEqual(self.c.get(f'{API}/nope/features').json()['error']['code'], 'source_not_found')
        time.sleep(0)


if __name__ == '__main__':
    unittest.main()
