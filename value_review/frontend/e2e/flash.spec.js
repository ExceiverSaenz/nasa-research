// The notice of Review on papers whose text was read with Flash (BR-R10): shown only for them, and it blocks nothing.
// The runs are made through the API; the parser and the model are the local fakes.
import { test, expect } from './fixtures.js';

test.use({ withWorkspace: true });

const json = (body, headers = {}) => ({ method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) });
const NOTICE = /These values come from text read with Flash/;

async function extraction(server, name, input) {
  const run = await server.api('/extraction/runs', json({ name, set: 'tensile', schema_id: 'tensile-properties', schema_version: 1,
    model: 'anthropic:claude-opus-5-5', input }));
  await server.api(`/extraction/runs/${run.id}/prompt/versions`, json({ text: 'Extract it.' }, { 'If-Match': '"0"' }));
  expect((await server.api(`/extraction/runs/${run.id}/launch`, json({ papers: ['8'] }))).queued).toEqual(['8']);
  await expect.poll(async () => (await server.api(`/extraction/runs/${run.id}`)).counts.done, { timeout: 30000 }).toBe(1);
  const runs = (await server.api('/workspace')).sets.flatMap((s) => s.runs);
  return runs.find((r) => r.name === run.folder).source_id;
}

test('Review says when the text was read with Flash, and the paper can be submitted', async ({ page, server }) => {   // IT-07, BB-07, BB-08, AC-R11
  await server.api('/keys', json({ provider: 'anthropic', key: 'test-key-anthropic-0001', name: 'Lab' }));
  await server.api('/models', { ...json({ enabled: ['anthropic:claude-opus-5-5'], default: 'anthropic:claude-opus-5-5' }), method: 'PUT' });
  await server.api('/schemas');   // the first schema, "Tensile properties" v1
  await server.api('/parsing-jobs', json({ set: 'tensile', name: 'quick', tier: 'flash', papers: ['8'] }));
  await expect.poll(async () => (await server.api('/parsing-jobs')).job.done, { timeout: 20000 }).toBe(1);
  await expect.poll(async () => (await server.api('/parsing-jobs')).job.running).toBe(false);
  const flash = await extraction(server, 'From Flash', 'parsed/quick');
  const pdf = await extraction(server, 'From the PDF', 'pdf');

  for (const [source, shown] of [[flash, 1], [pdf, 0]]) {
    await page.goto(`/#/review/${source}/paper/8`);
    await page.reload();
    await expect(page.getByRole('button', { name: 'Finish paper' })).toBeVisible();
    await expect(page.getByRole('status').filter({ hasText: NOTICE })).toHaveCount(shown);
    await page.getByRole('button', { name: 'Finish paper' }).click();
    const summary = page.getByRole('dialog');
    await summary.getByRole('button', { name: 'Submit paper' }).click();
    await expect(summary).toContainText('Submitted.');
    expect((await server.api(`/sources/${source}/papers/8`)).version).toBe(1);
  }
});
