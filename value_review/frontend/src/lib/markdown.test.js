import test from 'node:test';
import assert from 'node:assert/strict';
import { pictureName, toHtml } from './markdown.js';

test('markdown: formulas are kept whole', () => {
  assert.equal(toHtml('at $L _ { 0 } * a_b$ mm').trim(), '<p>at <span data-tex="L _ { 0 } * a_b"></span> mm</p>');
  assert.match(toHtml('before\n$$\n\\sigma = C <x>\n$$\nafter'), /<p>before<\/p>\s*<span data-tex="\\sigma = C &lt;x&gt;" data-display="1"><\/span><p>after<\/p>/);
  assert.match(toHtml('it costs $5'), /it costs \$5/);
  assert.match(toHtml('$$\nnever closed'), /never closed/);
});

test('markdown: tables of both kinds', () => {
  assert.match(toHtml('| A | B |\n| --- | --- |\n| 1 | r<sub>y</sub> |'), /<td>r<sub>y<\/sub><\/td>/);
  assert.match(toHtml('<table><tr><td colspan="2">x</td></tr></table>'), /<td colspan="2">x/);
});

test('markdown: only pictures of the paper have a name', () => {
  assert.equal(pictureName('images/page_2_chart_2.jpg'), 'page_2_chart_2.jpg');
  assert.equal(pictureName('images/a%20b.jpg'), 'a b.jpg');
  for (const src of ['https://x.org/images/a.jpg', '//x.org/a.jpg', 'images/../a.jpg', '/images/a.jpg', 'data:image/png;base64,AA', 'images/%E0%A4%A', '', null]) assert.equal(pictureName(src), null, src);
});
