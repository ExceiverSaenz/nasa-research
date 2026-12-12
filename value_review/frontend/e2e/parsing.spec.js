// Parsing (100-parsing-specification.md): the runs of parsed\ are listed and read, paper by paper (AC-P02 to AC-P04),
// and a run is made with the MinerU service (103-parse-specification.md, AC-P09, AC-P12), here a local fake.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { test, expect } from './fixtures.js';

test.describe('with a workspace', () => {
  test.use({ withWorkspace: true });

  test('first workflow: a copied run is listed, opened and read; a changed PDF is out of date', async ({ page, server }) => {
    await page.goto('/#/parsing');
    await expect(page.locator('main')).toContainText('No parsing runs yet.');

    const ws = path.join(server.root, 'workspace');
    const pdf = fs.readFileSync(path.join(ws, 'papers', 'tensile', '7.pdf'));
    const copy = (n, sha) => {
      const dir = path.join(ws, 'parsed', 'tensile', 'mineru dec', n);
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(path.join(dir, 'markdown.md'), `# Title of paper ${n}\n\n<b>Yield</b> strength 250 MPa`);
      fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify({ pdf_sha256: sha }));
    };
    copy('7', createHash('sha256').update(pdf).digest('hex'));
    copy('8', '0'.repeat(64));

    // no reload: going to another section and back shows it
    const tabs = page.getByRole('navigation', { name: 'Sections' });
    await tabs.getByRole('link', { name: 'Schema' }).click();
    await tabs.getByRole('link', { name: 'Parsing' }).click();
    await expect(tabs.getByRole('link', { name: 'Parsing' })).toHaveAttribute('aria-current', 'page');
    const row = page.getByRole('button', { name: /mineru dec/ });
    await expect(row).toContainText('2 of 3 PDFs');
    await expect(row).toContainText('1 out of date, 1 not parsed');
    await row.click();

    await expect(page).toHaveURL(/#\/parsing\/tensile\/mineru%20dec$/);
    const panel = page.getByRole('complementary', { name: 'Paper' });
    await expect(panel).toContainText('Title of paper 8');   // what needs attention opens first
    await expect(panel).toContainText('The PDF changed after this paper was parsed');
    const papers = page.getByRole('region', { name: 'Papers', exact: true });
    await papers.getByRole('button', { name: /Title of paper 7/ }).click();
    await expect(panel.getByRole('region', { name: 'markdown.md' })).toContainText('<b>Yield</b> strength 250 MPa');   // as text
    await expect(panel).not.toContainText('The PDF changed');
    await papers.getByRole('button', { name: 'Not parsed 1' }).click();
    await papers.getByRole('button', { name: /^9/ }).click();
    await expect(panel).toContainText('papers\\tensile\\9.pdf has no folder in this run.');
    await page.getByRole('navigation', { name: 'Breadcrumb' }).getByRole('link', { name: 'Parsing' }).click();
    await expect(page.getByRole('heading', { name: 'Parsing', exact: true })).toBeVisible();
  });

  test('a run made here: new parsing, its papers, and a PDF added later', async ({ page, server }) => {
    const ws = path.join(server.root, 'workspace');
    await page.goto('/#/parsing');
    await expect(page.locator('main')).toContainText('MinerU · basic 4.0.12 is ready on Test GPU.');
    await page.getByRole('button', { name: 'New parsing' }).click();
    const dialog = page.getByRole('dialog', { name: 'New parsing' });
    await expect(dialog.getByLabel('Paper set')).toContainText('tensile · 3 PDFs');
    await expect(dialog.getByLabel('Name of the run')).toHaveValue(/^mineru \d{4}-\d\d-\d\d$/);
    await dialog.getByLabel('Name of the run').fill('a/b');
    await dialog.getByRole('button', { name: 'Parse' }).click();
    await expect(dialog.getByRole('alert')).toContainText('needs a name that a folder can have');
    await dialog.getByLabel('Name of the run').fill('first run');
    await dialog.getByRole('button', { name: 'Parse' }).click();
    await expect(dialog).toBeHidden();
    const job = page.getByRole('region', { name: 'Parsing in progress' });
    await expect(job).toContainText('Finished · 3 of 3 papers parsed');
    const row = page.getByRole('button', { name: /first run/ });
    await expect(row).toContainText('Complete');   // the list was read again by itself
    expect(fs.existsSync(path.join(ws, 'parsed', 'tensile', 'first run', '7', 'lines.json'))).toBe(true);

    fs.copyFileSync(path.join(ws, 'papers', 'tensile', '7.pdf'), path.join(ws, 'papers', 'tensile', '10.pdf'));
    await row.click();
    await expect(page.locator('main')).toContainText('1 PDF is not in this run.');
    await page.getByRole('button', { name: 'Parse it' }).click();
    await expect(page.getByRole('region', { name: 'Parsing in progress' })).toContainText('Finished · 1 of 1 papers parsed');
    await expect(page.getByRole('region', { name: 'Papers', exact: true }).getByRole('button', { name: /^10/ })).toContainText('Parsed');
    await expect(page.locator('main')).not.toContainText('not in this run.');
  });
});

test('without a workspace the tab says so', async ({ page }) => {
  await page.goto('/#/parsing');
  await expect(page.locator('main')).toContainText('No workspace is set.');
});
