import test from 'node:test';
import assert from 'node:assert/strict';
import { PADDLE_TIERS, deleteText, dateOf, jobText, newRunName, noteOf, parserKeyOf, parserOf, firstTier, flashNotice, serviceText, servicesOf, sizeOf, statusOf, tableCheckText, textCheckText, confidenceText } from './parsing.js';
import { parseRoute, parsingHash, sectionOf } from './routes.js';

const run = { set: 'tensile', name: 'm', parser: 'mineru', variant: 'pipeline', created_at: null, parsed: 2, stale: 0, missing: 0, incomplete: 0, no_pdf: 0, problem: null };

test('parsing: the status of a run says first what needs attention', () => {
  assert.equal(statusOf(run).text, 'Complete');
  assert.equal(statusOf({ ...run, parsed: 0 }).text, 'Empty');
  assert.equal(statusOf({ ...run, missing: 3, stale: 1 }).text, '1 out of date, 3 pending');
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

test('parsing: the job and the service in one line', () => {
  const job = { running: true, stopping: false, total: 3, done: 1, paper: '8', failed: {}, problem: null };
  assert.equal(jobText(job), 'Parsing paper 8 · 1 of 3 done');
  assert.equal(jobText({ ...job, stopping: true, failed: { 7: 'x' } }), 'Parsing paper 8 · 1 of 3 done · 1 failed · stopping after this paper');
  assert.equal(jobText({ ...job, running: false }), 'Stopped · 1 of 3 papers parsed');
  assert.equal(jobText({ ...job, running: false, done: 2, failed: { 7: 'x' } }), 'Finished · 2 of 3 papers parsed · 1 failed');
  assert.equal(jobText({ ...job, running: false, problem: 'The service stopped' }), 'The service stopped · 1 of 3 papers parsed');
  const service = { configured: true, ready: true, parser: 'mineru', version: '4.0.12', device: 'cpu', tiers: ['flash', 'basic', 'standard', 'advanced'] };
  assert.equal(serviceText(service), 'MinerU 4.0.12 is ready without a GPU, so it is slow.');
  assert.equal(firstTier(service), 'advanced');
  const small = { ...service, device: 'RTX', tiers: ['flash', 'basic'] };
  assert.equal(serviceText(small), 'MinerU 4.0.12 is ready on RTX. Advanced and Standard cannot run now: the language model they need is not running.');
  assert.equal(firstTier(small), 'basic');
  assert.equal(firstTier(service, 'basic'), 'basic');   // the one of Settings
  assert.equal(firstTier(small, 'standard'), 'basic');   // it cannot run now
  assert.match(serviceText({ configured: false }), /No MinerU service is set/);
  assert.match(serviceText({ configured: true, ready: false }), /not answering/);
});

test('parsing: a new run gets a free name', () => {
  const runs = [{ set: 'a', name: 'MinerU 2026-12-12' }, { set: 'b', name: 'mineru 2026-12-12 (2)' }];
  assert.equal(newRunName(runs, 'a', '2026-12-12'), 'mineru 2026-12-12 (2)');
  assert.equal(newRunName(runs, 'c', '2026-12-12'), 'mineru 2026-12-12');
});

test('deleting a run says what happens to the extractions that read it', () => {
  const gone = { set: 'tensile', parsed: 1, used_by: [] };
  assert.equal(deleteText(gone).length, 2);
  assert.match(deleteText(gone)[0], /^1 parsed paper of tensile\./);
  assert.match(deleteText({ ...gone, used_by: ['a', 'b'] })[1], /^2 extractions read this run: a, b\./);
  assert.ok(deleteText(gone)[1].includes('parsed\\.deleted\\tensile\\'));
});

test('parsing: only text read with Flash has a notice in Review', () => {   // BR-R10
  assert.match(flashNotice('flash'), /Compare each value with the page/);
  for (const tier of ['basic', 'standard', 'advanced', null, undefined]) assert.equal(flashNotice(tier), null);
});

test('parsing: Paddle beside MinerU (ADR-049)', () => {
  assert.equal(parserKeyOf({ parser: 'paddleocr-vl' }), 'paddle');
  assert.equal(parserKeyOf({ parser: 'mineru' }), 'mineru');
  assert.equal(parserKeyOf({}), 'mineru');
  assert.equal(parserOf({ parser: 'paddleocr-vl', variant: 'vl-1.8' }), 'PaddleOCR-VL · vl-1.8');
  assert.equal(newRunName([], 'tensile', '2026-12-19', 'paddle'), 'paddle 2026-12-19');
  assert.equal(firstTier({ tiers: ['vl-1.8'] }, null, PADDLE_TIERS), 'vl-1.8');
  assert.equal(serviceText({ configured: false }, 'paddle'), 'No PaddleOCR-VL service is set.');
  assert.equal(serviceText({ configured: true, ready: true, parser: 'paddleocr-vl', version: '1.8+paddleocr-3.8.0', device: 'gpu:0', tiers: [] }, 'paddle'),
    'PaddleOCR-VL 1.8+paddleocr-3.8.0 is ready on gpu:0. VL 1.8 cannot run now: its model is not running.');
  const mineru = { configured: true };
  assert.deepEqual(servicesOf({ service: mineru }), { mineru });
  assert.deepEqual(servicesOf({ service: mineru, services: { mineru, paddle: mineru } }), { mineru, paddle: mineru });
  assert.deepEqual(servicesOf({ service: mineru, services: { mineru: { configured: false } } }), { mineru });
});

test('parsing: what the table check did, in one line (BR-D06)', () => {
  assert.equal(tableCheckText(null), null);
  assert.equal(tableCheckText({ tables: 0, readers: [], corrected: 0, checked: 0, removed_rows: 0, marked: 0 }), 'No table was found in this paper.');
  assert.equal(tableCheckText({ tables: 2, readers: ['mineru', 'teleocr', 'chandra'], corrected: 3, checked: 1, removed_rows: 1, marked: 2 }),
    '2 tables checked with the PDF text and 3 table readers. 3 cells corrected, 1 cell checked by every reader, 1 row removed. 2 cells could not be checked: compare them with the page.');
  assert.equal(tableCheckText({ tables: 1, readers: [], corrected: 0, checked: 0, removed_rows: 0, marked: 0 }),
    '1 table checked with the PDF text only: no table reader answered. Every cell was checked.');
});

test('parsing: what the text check found, in one line (BR-D11)', () => {
  assert.equal(textCheckText(null), null);
  assert.equal(textCheckText({ checked: 120, marked: 3, without_source: 1, marked_blocks: [] }),
    '120 text blocks compared with the PDF text or a second reading of the page. 3 blocks could not be confirmed (1 with no second reading): compare them with the page. Nothing in the text was changed.');
  assert.equal(textCheckText({ checked: 1, marked: 0, without_source: 0, marked_blocks: [] }),
    '1 text block compared with the PDF text or a second reading of the page. All read the same. Nothing in the text was changed.');
  assert.equal(confidenceText(0.314), "Paddle's least sure word here: 31 %");
  assert.equal(confidenceText(null), '');
});
