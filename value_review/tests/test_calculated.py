"""Tests of the calculated fields of Normalize (90-normalize-specification.md BR-N13, AC-N16; ADR-047)."""
import json
import unittest
from unittest import mock

from value_review.domain import calculated as calc
from value_review.domain import normalize as nz
from value_review.ingest.seed_schema import SEED_ID
from value_review.tests.test_normalize import API, SID, YS, Service

FIELD = {'field_id': 'ratio', 'formula': 'Length ÷ Width', 'inputs': ['l', 'w']}
L, W = {'field_id': 'l', 'label': 'Length', 'unit': 'mm'}, {'field_id': 'w', 'label': 'Width', 'unit': 'mm'}


def v(text, unit='mm', status='ok', kept=False, qualifier=''):
    return {'text': text, 'unit': unit, 'status': status, 'kept': kept, 'qualifier': qualifier}


def ratio(length, width, formula='Length ÷ Width', sides=(L, W)):
    """The cell of one record that has both inputs."""
    found = {'l': {'7': {('r1',): length}}, 'w': {'7': {('r1',): width}}}
    return calc.cells({**FIELD, 'formula': formula}, list(sides), found)['7', 'r1']


class Pure(unittest.TestCase):
    def test_only_plain_numbers_are_read(self):
        for text, value in (('1.5', '1.5'), ('−3', '-3'), ('1 × 10⁻³', '0.001'), ('1 x 10-3', '0.001'), ('10⁻³', '0.001'), ('5e-4', '0.0005'), ('2 × 10^3', '2000')):
            self.assertEqual(calc.shown(calc.number(text)), value, text)
        for text in ('710 ± 25', '600–650', '10-12', '> 5', '1,234', '1 × 103', 'RT', ''):
            self.assertIsNone(calc.number(text), text)

    def test_the_four_operators(self):
        a = [v('10')], [v('4')]
        self.assertEqual(ratio(*a), {'value': '2.5', 'unit': ''})
        self.assertEqual(ratio(*a, formula='Length × Width'), {'value': '40', 'unit': 'mm²'})
        self.assertEqual(ratio(*a, formula='Length + Width'), {'value': '14', 'unit': 'mm'})
        self.assertEqual(ratio(*a, formula='Length − Width'), {'value': '6', 'unit': 'mm'})
        self.assertEqual(ratio([v('10')], [v('3')])['value'], '3.33333')
        self.assertEqual(ratio([v('0.1')], [v('0.2')], formula='Length + Width')['value'], '0.3')

    def test_units(self):
        mpa, pct = {**L, 'unit': 'MPa'}, {**W, 'unit': '%'}
        self.assertEqual(ratio([v('500', 'MPa')], [v('10', '%')], sides=(mpa, pct)), {'value': '50', 'unit': 'MPa/%'})
        self.assertEqual(ratio([v('500', 'MPa')], [v('10', '%')], formula='Length − Width', sides=(mpa, pct)),
                         {'why': 'The units are different (MPa and %).'})
        self.assertEqual(ratio([v('1', 'cm')], [v('4')]), {'why': 'Length is in cm, not in mm.'})
        self.assertEqual(ratio([v('10', '', kept=True)], [v('4')]), {'why': 'Length has no unit.'})
        self.assertEqual(ratio([v('10', '')], [v('4')])['value'], '2.5')   # normalized to the unit of the schema
        self.assertTrue(calc.same_unit('°C', 'C') and calc.same_unit('µm', 'um') and not calc.same_unit('mPa', 'MPa'))

    def test_what_is_not_calculated_says_why(self):
        ok = [v('4')]
        for length, why in (([v('10', status='pending')], 'Length is not validated yet.'), ([v('10', status='outdated')], 'Length is outdated.'),
                            ([v('10', status='rejected')], 'Length was rejected.'), ([], 'Length has no value.'),
                            ([v('10'), v('12')], 'Length has more than one value.'), ([v('10 ± 1')], 'Length is not a single number.'),
                            ([v('10', qualifier='>')], 'Length is not a single number.')):
            self.assertEqual(ratio(length, ok), {'why': why})
        self.assertEqual(ratio([v('10'), v('10.0')], ok)['value'], '2.5')   # the same value twice
        self.assertEqual(ratio([v('10')], [v('0')]), {'why': 'It would divide by zero.'})
        self.assertEqual(ratio([v('10')], ok, formula='Length per Width'), {'why': 'Choose its two fields and the operator in Schema.'})

    def test_a_name_can_hold_an_operator(self):
        self.assertEqual(calc.operator('Cr + Ni ÷ Width', ['Cr + Ni', 'Width']), '÷')
        self.assertIsNone(calc.operator('A ÷ B ÷ C', []))

    def test_a_value_given_for_a_group_of_records(self):
        found = {'l': {'7': {('r1',): [v('10')], ('r2',): [v('20')]}}, 'w': {'7': {('r1', 'r2', 'r3'): [v('4')]}, '8': {('r1',): [v('4')]}}}
        got = calc.cells(FIELD, [L, W], found)
        self.assertEqual({k: x.get('value') or x['why'] for k, x in got.items()},
                         {('7', 'r1'): '2.5', ('7', 'r2'): '5', ('7', 'r3'): 'Length has no value.', ('8', 'r1'): 'Length has no value.'})   # nothing across papers
        both = {'l': {'7': {('r1', 'r2'): [v('10')]}}, 'w': {'7': {('r2', 'r3'): [v('4')], ('r1', 'r2', 'r3'): [v('5')]}}}
        self.assertEqual({k: x.get('value') or x['why'] for k, x in calc.cells(FIELD, [L, W], both).items()},
                         {('7', 'r1'): '2', ('7', 'r2'): '2.5', ('7', 'r3'): 'Length has no value.'})   # the smallest group wins


class InNormalize(Service):
    """A calculated field added to the schema after the papers were reviewed. Service's own tests are not run again."""
    def setUp(self):
        super().setUp()
        self.c.get('/api/v1/schemas')
        store = self.c.app.state.extraction.schema_store
        v1, _ = store.read_version(SEED_ID, 1)
        content = json.loads(json.dumps(v1['content']))
        group = next(g for g in content['groups'] if any(f['field_id'] == YS for f in g['fields']))
        at = next(i for i, f in enumerate(group['fields']) if f['field_id'] == YS)
        group['fields'].insert(at + 1, {**group['fields'][at], 'field_id': 'twice', 'name': 'Twice', 'type': 'calculated', 'unit': '',
                                        'formula': 'Yield strength × Al content', 'inputs': [YS, 'composition_al']})
        store.write_version(SEED_ID, {**v1, 'n': 2, 'content': content})

    def change(self, edit):
        """Save the next schema version after ``edit(fields by id)``."""
        store = self.c.app.state.extraction.schema_store
        last, _ = store.latest(SEED_ID)
        edit({f['field_id']: f for g in last['content']['groups'] for f in g['fields']})
        store.write_version(SEED_ID, {**last, 'n': last['n'] + 1})

    def cell(self, fid):
        res = self.c.get(f'{API}/{SID}/results').json()
        return next(r['cells'] for r in res['rows'] if r['record'] != '—')[next(i for i, c in enumerate(res['columns']) if c['id'] == fid)]

    def test_a_field_that_became_calculated_and_a_renamed_input(self):   # found by the review of the PR
        base = nz.reviewed_values({p: self.c.app.state.normalize.ctx.source(SID).store.latest(p)[0] for p in ('7',)})[0]
        values = [{**base, 'id': f'7~{i}', 'feature_id': fid, 'value': value, 'unit': unit, 'record_labels': ['r']}
                  for i, (fid, value, unit) in enumerate(((YS, '700', 'MPa'), ('composition_al', '2', '%'), ('ultimate_tensile_strength', '999', 'MPa')))]
        self.c.post(f'{API}/{SID}/rules/ultimate_tensile_strength/versions', json={'decision': 'norm', 'text': 'Copy it.'}, headers={'If-Match': '"0"'})
        with mock.patch.object(nz, 'reviewed_values', lambda versions: values):
            self.assertEqual(self.cell('ultimate_tensile_strength')['value'], '999 MPa')
            self.change(lambda f: (f['composition_al'].update(name='Al + traces'), f['twice'].update(formula='Yield strength × Al + traces'),
                                   f['ultimate_tensile_strength'].update(type='calculated', unit='', formula='Yield strength ÷ Al + traces', inputs=[YS, 'composition_al'])))
            self.assertEqual(self.cell('twice')['value'], '1400 MPa·%')
            self.assertEqual(self.cell('ultimate_tensile_strength'), {'value': '350 MPa/%', 'status': 'ok'})   # not the 999 read before
            f = self.feature('ultimate_tensile_strength')
            self.assertEqual((f['decision'], f['status'], f['count'], f['formula']), ('calc', 'calc', 0, 'Yield strength ÷ Al content'))
            self.assertEqual(self.c.get(f'{API}/{SID}/results').json()['left_out']['not_normalized'], 0)

    def test_a_calculated_feature_is_shown_exported_and_never_sent_to_the_model(self):   # AC-N16
        def reviewed(versions):
            base = real(versions)[0]
            return [{**base, 'id': f'7~{i}', 'feature_id': fid, 'value': value, 'unit': unit}
                    for i, (fid, value, unit) in enumerate(((YS, '700', 'MPa'), ('composition_al', two[0], '%')))]
        real, two = nz.reviewed_values, ['2']
        with mock.patch.object(nz, 'reviewed_values', reviewed):
            f = self.feature('twice')
            self.assertEqual((f['decision'], f['status'], f['formula'], f['inputs'], f['calculated']),
                             ('calc', 'calc', 'Yield strength × Al content', [YS, 'composition_al'], {'n': 1, 'missing': []}))
            res = self.c.get(f'{API}/{SID}/results').json()
            at = next(i for i, c in enumerate(res['columns']) if c['id'] == 'twice')
            self.assertEqual((res['columns'][at]['kind'], res['rows'][0]['cells'][at]), ('calc', {'value': '1400 MPa·%', 'status': 'ok'}))
            lines = self.c.get(f'{API}/{SID}/results.csv').content.decode('utf-8-sig').splitlines()
            self.assertIn('Twice,Twice · unit', lines[0])
            self.assertIn(',1400,MPa·%', lines[1])
            two[0] = '1–2'
            res = self.c.get(f'{API}/{SID}/results').json()
            self.assertEqual(res['rows'][0]['cells'][at], {'value': '—', 'status': 'calc', 'note': 'Al content is not a single number.'})
            self.assertEqual(self.feature('twice')['calculated'], {'n': 0, 'missing': [{'why': 'Al content is not a single number.', 'n': 1}]})
            two[0] = '2'
            self.save()   # Yield strength is normalized from now on: it must be validated first
            res = self.c.get(f'{API}/{SID}/results').json()
            self.assertEqual(res['rows'][0]['cells'][at]['note'], 'Yield strength is not validated yet.')
            self.assertEqual(res['left_out']['not_normalized'], 1)
        self.assertEqual([r for r in self.fake.requests if 'prompt' in r], [])


for name in [n for n in dir(Service) if n.startswith('test_')]:   # inherited helpers only
    setattr(InNormalize, name, None)
del Service   # or unittest would run its tests from here too

if __name__ == '__main__':
    unittest.main()
