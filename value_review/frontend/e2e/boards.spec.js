// Normalize on the service (90-normalize-specification.md): the first workflow through the browser. Paper 7 of the
// folder pair "Model A" is submitted once in Review; a rule for Yield strength is drafted, saved and applied by the local
// fake provider (no real call); a value is validated and the results are downloaded as CSV.
import { test, expect } from './fixtures.js';

test.use({ withWorkspace: true });

const send = (body, method = 'POST', headers = {}) => ({ method, headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) });
const EMPTY = { schema: 'value-review-state/1', decisions: {}, column_moves: {}, record_moves: {}, record_edits: {}, added_records: [], added_values: [], boxes: {} };

async function setUp(server) {
  await server.api('/keys', send({ provider: 'anthropic', key: 'test-key-anthropic-0001', name: 'Lab' }));
  await server.api('/models', send({ enabled: ['anthropic:claude-opus-5-5'], default: 'anthropic:claude-opus-5-5' }, 'PUT'));
  const v = await server.api('/sources/default/papers/7/versions', send({ state: EMPTY }, 'POST', { 'If-Match': '"0"' }));
  expect(v.n).toBe(1);
}

test('Normalize: a rule drafted, saved, applied, validated and downloaded', async ({ page, server }) => {   // AC-N01–N05, N10, N11
  await setUp(server);
  await page.goto('/#/normalize');
  await expect(page.getByText('1 of 2')).toBeVisible();                       // the coverage of Model A
  await page.getByRole('button', { name: /Model A/ }).click();
  await expect(page).toHaveURL(/#\/normalize\/default$/);
  await expect(page.getByText('1 of 2 papers', { exact: true })).toBeVisible();

  // the feature, its formats found and its rule
  await page.getByRole('button', { name: /^Yield strength/ }).click();
  await expect(page.getByRole('list', { name: 'Formats found in Yield strength' })).toContainText('MPa');
  await page.getByRole('radio', { name: 'Normalize' }).click();
  await page.getByRole('button', { name: 'Draft the rule with the assistant' }).click();
  await expect(page.getByText('Proposed rule')).toBeVisible({ timeout: 30000 });   // the first call loads the SDK
  await page.getByRole('button', { name: 'Apply to the rule' }).click();
  await expect(page.getByLabel('Rule · in your own words')).toHaveValue(/Value ± uncertainty \(e\.g\. 710 ± 25 MPa\)/);
  await page.getByLabel('Message to the assistant').fill('- Range: keep both bounds.');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText('Proposed line')).toBeVisible();
  await page.getByRole('button', { name: 'Apply to the rule' }).click();
  await expect(page.getByLabel('Rule · in your own words')).toHaveValue(/flag it for me\.\n- Range: keep both bounds\.$/);
  await page.getByLabel('Decimals').selectOption('1');   // Round to 1
  await page.getByRole('button', { name: 'Save rule' }).click();
  await expect(page.getByText('Rule saved as v1.')).toBeVisible();
  expect((await server.api('/normalize/default/rules/yield_strength')).decimals).toBe('1');

  // apply it with the fake model
  await page.getByRole('button', { name: /Run ready rules \(1\)/ }).click();
  const dialog = page.getByRole('dialog', { name: 'Run ready rules' });
  await expect(dialog.getByText(/1 reviewed values · 1 request/)).toBeVisible();
  await dialog.getByRole('button', { name: 'Normalize 1 feature' }).click();
  await expect(page.getByRole('dialog', { name: 'Normalization finished' })).toBeVisible({ timeout: 30000 });
  await page.getByRole('dialog', { name: 'Normalization finished' }).getByRole('link', { name: /Validate/ }).click();

  // validate it
  await expect(page).toHaveURL(/#\/normalize\/default\/validate$/);
  await expect(page.getByRole('heading', { name: 'Yield strength', level: 2 })).toBeVisible();
  await expect(page.getByText('Case: Value ± uncertainty → split into value and uncertainty')).toBeVisible();
  // the list of features scrolls by itself, with no bars, and can be dragged with the mouse
  const features = page.getByRole('navigation', { name: 'Features to validate' });
  expect(await features.evaluate((el) => { const s = getComputedStyle(el); return [s.overflowY, s.scrollbarWidth]; })).toEqual(['auto', 'none']);
  await features.evaluate((el) => { el.style.maxHeight = '90px'; });   // a short list does not overflow: make it
  const at = await features.boundingBox();
  await page.mouse.move(at.x + 120, at.y + 70);
  await page.mouse.down();
  await page.mouse.move(at.x + 120, at.y + 20, { steps: 6 });
  await page.mouse.up();
  expect(await features.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
  await expect(page.getByRole('heading', { name: 'Yield strength', level: 2 })).toBeVisible();   // the drag did not open anything else
  // the values table scrolls by itself too, with no bars
  const valuesTable = page.getByRole('region', { name: 'Values to validate' });
  expect(await valuesTable.evaluate((el) => { const s = getComputedStyle(el); return [s.overflowY, s.maxHeight !== 'none', s.scrollbarWidth]; })).toEqual(['auto', true, 'none']);
  await page.getByRole('button', { name: /^Reject/ }).click();
  await page.getByRole('button', { name: 'Wrong conversion' }).click();
  await expect(page.getByText('Rejected: Wrong conversion.')).toBeVisible();
  await expect(page.getByText('1 of 1 validated')).toBeVisible();   // the list is loaded again: the buttons no longer move
  await page.getByRole('button', { name: /^Accept\b/ }).last().click();
  await expect.poll(async () => (await server.api('/normalize/default/features/yield_strength/values')).cases[0].values[0].status).toBe('accepted');

  // results and the CSV
  await page.getByRole('navigation', { name: 'Normalize steps' }).getByRole('link', { name: 'Results' }).click();
  await expect(page).toHaveURL(/#\/normalize\/default\/results$/);
  await expect(page.getByText('710 · ± 25 MPa')).toBeVisible();
  // the table scrolls by itself, so a long list does not stretch the page
  const table = page.getByRole('region', { name: 'Normalized values table' });
  expect(await table.evaluate((el) => { const s = getComputedStyle(el); return [s.overflowY, s.maxHeight !== 'none', s.scrollbarWidth]; })).toEqual(['auto', true, 'none']);   // scrolls, bars hidden
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download CSV' }).click()]);
  expect(download.suggestedFilename()).toBe('normalized-default.csv');
  const values = await server.api('/normalize/default/features/yield_strength/values');
  expect(values.cases[0].values[0]).toMatchObject({ status: 'accepted', by: 'Expert reviewer', rule_version: 1 });
});

test('Normalize: an extraction with no submitted paper says so', async ({ page }) => {
  await page.goto('/#/normalize/default');
  await expect(page.getByRole('heading', { name: 'Nothing to normalize yet' })).toBeVisible();
});

test('Normalize: rules copied from another extraction are saved here as versions', async ({ page, server }) => {   // AC-N14
  await setUp(server);
  await server.api('/sources/model-b/papers/7/versions', send({ state: EMPTY }, 'POST', { 'If-Match': '"0"' }));
  const rule = (text) => send({ decision: 'norm', text, output_fields: [{ label: 'Value', on: true }] }, 'POST', { 'If-Match': '"0"' });
  await page.goto('/#/normalize/default');
  await page.getByRole('button', { name: 'Copy rules from another extraction…' }).click();
  const dialog = page.getByRole('dialog', { name: 'Copy rules from another extraction' });
  await expect(dialog.getByRole('status')).toHaveText('No other extraction has a saved rule for a feature of this one.');
  await dialog.getByRole('button', { name: 'Close' }).click();

  const fields = (await server.api('/normalize/model-b/features')).features.filter((f) => f.type !== 'calculated').map((f) => f.field_id);
  const second = fields.find((f) => f !== 'yield_strength');
  await server.api('/normalize/model-b/rules/yield_strength/versions', rule('Convert to MPa.'));
  await server.api(`/normalize/model-b/rules/${second}/versions`, rule('Other rule.'));
  await server.api(`/normalize/default/rules/${second}/versions`, rule('Mine.'));
  await page.reload();
  await page.getByRole('button', { name: 'Copy rules from another extraction…' }).click();
  await expect(dialog.getByLabel('Extraction')).toHaveValue('model-b');
  await expect(dialog.getByRole('checkbox', { name: 'Copy Yield strength' })).toBeChecked();
  await expect(dialog.getByRole('checkbox').and(dialog.locator(':not(:checked)'))).toHaveCount(1);   // the one that would replace a rule
  await expect(dialog).toContainText('replaces v1 here');
  await dialog.getByRole('button', { name: 'Copy 1 rule' }).click();
  await expect(page.getByText('1 rule copied from Model B. Check it before you run it.')).toBeVisible();
  await page.getByRole('button', { name: /^Yield strength/ }).click();
  await expect(page.getByLabel('Rule · in your own words')).toHaveValue('Convert to MPa.');
  expect((await server.api('/normalize/default/rules/yield_strength/versions')).versions[0].note).toBe('Copied from Model B, v1');
  expect((await server.api(`/normalize/default/rules/${second}`)).text).toBe('Mine.');
});

test('Normalize: Keep as is can tidy spacing and capital letters', async ({ page, server }) => {   // AC-N15
  await setUp(server);
  await page.goto('/#/normalize/default');
  await page.getByRole('button', { name: /^Yield strength/ }).click();
  await page.getByRole('radio', { name: 'Keep as is' }).click();
  const tidy = page.getByRole('checkbox', { name: 'Only tidy spacing and capital letters' });
  await expect(tidy).not.toBeChecked();
  await expect(page.getByText('No reviewed value needs it now.')).toBeVisible();
  await tidy.check();
  await page.getByRole('button', { name: 'Save decision' }).click();
  await expect(page.getByText('Decision saved as v1.')).toBeVisible();
  await page.reload();
  await page.getByRole('button', { name: /^Yield strength/ }).click();
  await expect(tidy).toBeChecked();
  const rule = await server.api('/normalize/default/rules/yield_strength');
  expect([rule.decision, rule.tidy]).toEqual(['keep', true]);
});

test('Normalize: a calculated field added in Schema shows its formula and its values', async ({ page, server }) => {   // AC-N16
  await setUp(server);
  const { content } = await server.api('/schemas/tensile-properties/versions/1');
  const group = content.groups.find((g) => g.fields.some((f) => f.field_id === 'yield_strength'));
  const ys = group.fields.find((f) => f.field_id === 'yield_strength');
  group.fields.push({ ...ys, field_id: 'f_total', name: 'Strength sum', type: 'calculated', formula: 'Yield strength + Ultimate tensile strength', inputs: ['yield_strength', 'ultimate_tensile_strength'] });
  await server.api('/schemas/tensile-properties/versions', send({ content }, 'POST', { 'If-Match': '"1"' }));
  await page.goto('/#/normalize/default');
  await page.getByRole('button', { name: /^Strength sum/ }).click();
  await expect(page.getByText('Yield strength + Ultimate tensile strength', { exact: true })).toBeVisible();
  await expect(page.getByText('0 records have a calculated value.')).toBeVisible();
  await expect(page.getByText('1 record without it: Yield strength is not a single number.')).toBeVisible();   // 710 ± 25, kept as reviewed
  await page.goto('/#/normalize/default/results');
  await expect(page.getByText('Strength sum · calculated')).toBeVisible();
  await expect(page.getByTitle('Not calculated: Yield strength is not a single number.')).toBeVisible();
});
