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
    const row = page.getByRole('button', { name: /^mineru dec/ });
    await expect(row).toContainText('2 of 3 PDFs');
    await expect(row).toContainText('1 out of date, 1 pending');
    await row.click();

    await expect(page).toHaveURL(/#\/parsing\/tensile\/mineru%20dec$/);
    const panel = page.getByRole('complementary', { name: 'Paper' });
    await expect(panel).toContainText('Title of paper 8');   // what needs attention opens first
    await expect(panel).toContainText('The PDF changed after this paper was parsed');
    const papers = page.getByRole('region', { name: 'Papers', exact: true });
    await papers.getByRole('button', { name: /Title of paper 7/ }).click();
    await expect(panel.getByRole('region', { name: 'markdown.md' })).toContainText('Yield strength 250 MPa');
    await panel.getByRole('button', { name: 'Markdown', exact: true }).click();
    await expect(panel.getByRole('region', { name: 'markdown.md' })).toContainText('<b>Yield</b> strength 250 MPa');   // as text
    await expect(panel).not.toContainText('The PDF changed');
    await papers.getByRole('button', { name: 'Pending 1' }).click();
    await papers.getByRole('button', { name: /^9/ }).click();
    await expect(panel).toContainText('papers\\tensile\\9.pdf has no folder in this run.');
    await page.getByRole('navigation', { name: 'Breadcrumb' }).getByRole('link', { name: 'Parsing' }).click();
    await expect(page.getByRole('heading', { name: 'Parsing', exact: true })).toBeVisible();
  });

  test('preview: images, tables and formulas are drawn, and nothing in the text can act', async ({ page, server }) => {
    const ws = path.join(server.root, 'workspace');
    const dir = path.join(ws, 'parsed', 'tensile', 'preview', '7');
    fs.mkdirSync(path.join(dir, 'images'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'images', 'a.png'), Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64'));
    fs.writeFileSync(path.join(dir, 'markdown.md'), ['# Title', '![](images/a.png)', '![far](https://example.com/far.png)', 'Strain rate $10 ^ { - 3 }$ and',
      '$$', '\\sigma = C', '$$', '<table><tr><td colspan="2">$L _ { 0 }$ in mm</td></tr></table>', '',
      '<img src=x onerror="window.hacked=1"><script>window.hacked=1</script><form action="/"><input></form>', '',
      '[bad](javascript:alert(1)) [inside](#/settings) [doi](https://doi.org/10.1/x)', '<p style="position:fixed">styled</p>', '<details>\n<summary>line</summary>', '| MPa |\n| --- |\n| ~455 |', '</details>'].join('\n\n').replace('$$\n\n\\sigma = C\n\n$$', '$$\n\\sigma = C\n$$'));
    const asked = [];
    page.on('request', (r) => { if (!r.url().startsWith(server.url)) asked.push(r.url()); });
    await page.goto('/#/parsing/tensile/preview');
    const text = page.getByRole('region', { name: 'markdown.md' });
    await expect(text.getByRole('heading', { name: 'Title' })).toBeVisible();
    await expect.poll(() => text.locator('img').evaluateAll((all) => all.map((i) => i.naturalWidth))).toEqual([1]);
    await expect(text).toContainText('[image: far]');
    await expect(text.locator('.katex')).toHaveCount(3);
    await expect(text.locator('td .katex')).toHaveCount(1);
    await expect(text.locator('details summary')).toContainText('Read from inside the figure, not from the text of the paper (line)');
    await expect(text.getByText('~455')).toBeHidden();   // until it is opened
    await expect(text.locator('script, form, input, [onerror], p[style]')).toHaveCount(0);
    await expect(text.locator('a[href]')).toHaveCount(1);
    expect(await page.evaluate(() => window.hacked)).toBe(undefined);
    expect(asked.filter((u) => !u.startsWith('data:'))).toEqual([]);
  });

  test('the language model starts after MinerU: Advanced becomes the default by itself', async ({ page }) => {
    let loading = true;
    await page.route('**/api/v1/parsing-jobs', async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      if (loading) body.service.tiers = ['flash', 'basic'];
      await route.fulfill({ response, json: body });
    });
    await page.goto('/#/parsing');
    await expect(page.locator('main')).toContainText('Advanced and Standard cannot run now');
    await page.getByRole('button', { name: 'New parsing' }).click();
    const tier = page.getByRole('dialog', { name: 'New parsing' }).getByLabel('Tier');
    await expect(tier).toHaveValue('basic');
    loading = false;
    await expect(tier).toHaveValue('advanced');
    await tier.selectOption('flash');
    await expect(tier).toHaveValue('flash');
  });

  test('a run made here: new parsing, its papers, and a PDF added later', async ({ page, server }) => {
    const ws = path.join(server.root, 'workspace');
    await page.goto('/#/parsing');
    await expect(page.locator('main')).toContainText('MinerU 4.0.12 is ready on Test GPU.');
    await page.getByRole('button', { name: 'New parsing' }).click();
    const dialog = page.getByRole('dialog', { name: 'New parsing' });
    await expect(dialog.getByLabel('Paper set')).toContainText('tensile · 3 PDFs');
    await expect(dialog.getByLabel('Name of the run')).toHaveValue(/^mineru \d{4}-\d\d-\d\d$/);
    await expect(dialog.getByLabel('Tier')).toHaveValue('advanced');
    await dialog.getByLabel('Tier').selectOption('standard');
    await expect(dialog).toContainText('A language model reads formulas');
    await dialog.getByRole('button', { name: 'Parse', exact: true }).click();
    await expect(dialog.getByRole('alert')).toContainText('Choose at least one paper.');
    await dialog.getByRole('checkbox', { name: /^7\.pdf/ }).check();
    await dialog.getByRole('checkbox', { name: /^9\.pdf/ }).check();
    await dialog.getByLabel('Name of the run').fill('a/b');
    await dialog.getByRole('button', { name: 'Parse 2 papers' }).click();
    await expect(dialog.getByRole('alert')).toContainText('needs a name that a folder can have');
    await dialog.getByLabel('Name of the run').fill('first run');
    await dialog.getByRole('button', { name: 'Parse 2 papers' }).click();
    await expect(dialog).toBeHidden();
    const job = page.getByRole('region', { name: 'Parsing in progress' });
    await expect(job).toContainText('Finished · 2 of 2 papers parsed');
    const row = page.getByRole('button', { name: /^first run/ });
    await expect(row).toContainText('MinerU · standard');
    await expect(row).toContainText('1 pending');   // the list was read again by itself
    expect(fs.existsSync(path.join(ws, 'parsed', 'tensile', 'first run', '7', 'lines.json'))).toBe(true);

    fs.copyFileSync(path.join(ws, 'papers', 'tensile', '7.pdf'), path.join(ws, 'papers', 'tensile', '10.pdf'));
    await row.click();
    await expect(page.locator('main')).toContainText('2 papers are pending.');
    const papers = page.getByRole('region', { name: 'Papers', exact: true });
    await expect(papers.getByRole('button', { name: /^8/ })).toContainText('Pending');
    await page.getByRole('button', { name: 'Choose papers to parse' }).click();
    const pending = page.getByRole('dialog', { name: 'Parse pending papers' });
    await expect(pending.getByRole('checkbox')).toHaveCount(2);
    await pending.getByRole('checkbox', { name: /^10\.pdf/ }).check();
    await pending.getByRole('button', { name: 'Parse 1 paper' }).click();
    await expect(page.getByRole('region', { name: 'Parsing in progress' })).toContainText('Finished · 1 of 1 papers parsed');
    await expect(papers.getByRole('button', { name: /^10/ })).toContainText('Parsed');
    await expect(page.locator('main')).toContainText('1 paper is pending.');

    // delete it from its page; then another one from the list
    await page.getByRole('button', { name: 'Delete run' }).click();
    const ask = page.getByRole('dialog', { name: 'Delete “first run”?' });
    await expect(ask).toContainText('The PDFs are not changed.');
    await ask.getByRole('button', { name: 'Cancel' }).click();
    expect(fs.existsSync(path.join(ws, 'parsed', 'tensile', 'first run'))).toBe(true);
    await page.getByRole('button', { name: 'Delete run' }).click();
    await ask.getByRole('button', { name: 'Delete run' }).click();
    await expect(page).toHaveURL(/#\/parsing$/);
    await expect(page.locator('main')).toContainText('No parsing runs yet.');
    fs.mkdirSync(path.join(ws, 'parsed', 'tensile', 'copied', '7'), { recursive: true });
    await page.reload();
    await page.getByRole('button', { name: 'Delete copied of tensile' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Delete run' }).click();
    await expect(page.locator('main')).toContainText('No parsing runs yet.');
    expect(fs.readdirSync(path.join(ws, 'parsed', '.deleted', 'tensile'))).toHaveLength(2);
    expect(fs.existsSync(path.join(ws, 'papers', 'tensile', '7.pdf'))).toBe(true);
  });
});

test('without a workspace the tab says so', async ({ page }) => {
  await page.goto('/#/parsing');
  await expect(page.locator('main')).toContainText('No workspace is set.');
});
