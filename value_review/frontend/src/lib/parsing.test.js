import test from 'node:test';
import assert from 'node:assert/strict';
import { dateOf, noteOf, parserOf, sizeOf, statusOf } from './parsing.js';
import { parseRoute, parsingHash, sectionOf } from './routes.js';

const run = { set: 'tensile', name: 'm', parser: 'mineru', variant: 'pipeline', created_at: null, parsed: 2, stale: 0, missing: 0, incomplete: 0, no_pdf: 0, problem: null };

test('parsing: the status of a run says first what needs attention', () => {
  assert.equal(statusOf(run).text, 'Complete');
  assert.equal(statusOf({ ...run, parsed: 0 }).text, 'Empty');
  assert.equal(statusOf({ ...run, missing: 3, stale: 1 }).text, '1 out of date, 3 not parsed');
  assert.equal(statusOf({ ...run, problem: 'x' }).text, 'No paper set');
});

test('parsing: what is not known is said, not guessed', () => {
  assert.equal(parserOf(run), 'MinerU · pipeline');
  assert.equal(parserOf({ ...run, parser: null }), 'Unknown parser');
  assert.equal(dateOf(run), '—');
  assert.match(noteOf(run, { paper: '2', state: 'ok', verified: false }).text, /no manifest\.json/);
  assert.equal(noteOf(run, { paper: '2', state: 'ok', verified: true }), null);
  assert.equal(sizeOf(2048), '2 KB');
});

test('parsing: routes keep names with spaces, accents and slashes apart', () => {
  assert.deepEqual(parseRoute('#/parsing'), { view: 'parsing', set: null, run: null });
  const hash = parsingHash('acero ñ', 'mineru dec');
  assert.deepEqual(parseRoute(hash), { view: 'parsing', set: 'acero ñ', run: 'mineru dec' });
  assert.equal(sectionOf(parseRoute(hash)), 'parsing');
  assert.deepEqual(parseRoute('#/parsing/a/%E0%A4%A'), { view: 'parsing', set: null, run: null });   // a broken address: the list
});
