// The parsed text of a paper as a page (BR-P15). The text comes from a PDF, so nothing in it is trusted: markdown-it
// gives HTML, DOMPurify keeps only the marks listed here, images come only from the paper's own folder, and KaTeX draws
// the formulas afterwards. Loaded only when a preview is shown (ParsedText.jsx).
import MarkdownIt from 'markdown-it';

const TAGS = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr', 'blockquote', 'ul', 'ol', 'li', 'strong', 'b', 'em', 'i', 's', 'sub', 'sup',
  'small', 'span', 'code', 'pre', 'a', 'img', 'table', 'caption', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'details', 'summary'];
const ATTRS = ['href', 'src', 'alt', 'start', 'rowspan', 'colspan', 'data-tex', 'data-display'];
const INLINE = /\$([^$\n]+)\$/g;

// "$…$" and "$$…$$" are kept whole, before Markdown reads their "_" and "*".
function math(md) {
  const holder = (tex, display) => `<span data-tex="${md.utils.escapeHtml(tex.trim())}"${display ? ' data-display="1"' : ''}></span>`;
  md.inline.ruler.before('escape', 'math', (state, silent) => {
    const { src, pos, posMax } = state;
    if (src[pos] !== '$') return false;
    const mark = src[pos + 1] === '$' ? '$$' : '$';
    const end = src.indexOf(mark, pos + mark.length);
    if (end < 0 || end + mark.length > posMax || !src.slice(pos + mark.length, end).trim()) return false;
    if (!silent) Object.assign(state.push('math', '', 0), { content: src.slice(pos + mark.length, end), meta: mark === '$$' });
    state.pos = end + mark.length;
    return true;
  });
  md.block.ruler.before('fence', 'math_block', (state, start, last, silent) => {
    const line = (n) => state.src.slice(state.bMarks[n] + state.tShift[n], state.eMarks[n]);
    if (line(start).trim() !== '$$') return false;
    let end = start + 1;
    while (end < last && line(end).trim() !== '$$') end += 1;
    if (end >= last) return false;
    if (!silent) {
      state.push('math', '', 0).content = state.getLines(start + 1, end, 0, false);
      state.tokens[state.tokens.length - 1].meta = true;
      state.line = end + 1;
    }
    return true;
  }, { alt: ['paragraph'] });
  md.renderer.rules.math = (tokens, i) => holder(tokens[i].content, tokens[i].meta);
}

const md = new MarkdownIt({ html: true, linkify: false }).use(math);
export const toHtml = (text) => md.render(text);

// The name of a picture of this paper, from "images/name.jpg"; null for any other address.
export function pictureName(src) {
  const found = /^(?:\.\/)?images\/([^/\\?#]+)$/.exec(src || '');
  if (!found) return null;
  try { return decodeURIComponent(found[1]); } catch (e) { return null; }
}

// A fragment ready for the page. `imageUrl(name)` gives the address of one picture.
export function toPreview(text, imageUrl, DOMPurify, katex) {
  const page = DOMPurify.sanitize(toHtml(text), { ALLOWED_TAGS: TAGS, ALLOWED_ATTR: ATTRS, ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false, RETURN_DOM_FRAGMENT: true });
  const doc = page.ownerDocument;
  for (const img of page.querySelectorAll('img')) {
    const name = pictureName(img.getAttribute('src'));
    if (name === null) { img.replaceWith(doc.createTextNode(`[image: ${img.alt || 'not in this paper'}]`)); continue; }   // never asked of another server
    img.alt = img.alt || name;
    img.setAttribute('src', imageUrl(name));
    img.setAttribute('loading', 'lazy');
  }
  for (const a of page.querySelectorAll('a')) {
    if (/^https?:\/\//i.test(a.getAttribute('href') || '')) Object.assign(a, { target: '_blank', rel: 'noopener noreferrer' });
    else a.removeAttribute('href');   // "#…" would leave this page of the tool
  }
  // what MinerU writes of the inside of a figure: with Advanced, a language model's description, whose numbers are estimates
  for (const at of page.querySelectorAll('summary')) at.textContent = `Read from inside the figure, not from the text of the paper (${at.textContent.trim().replaceAll('_', ' ')}). Its numbers may be estimates: check them on the PDF.`;
  const draw = (tex, displayMode) => {
    const at = doc.createElement('span');
    if (displayMode) at.className = 'pa-math';
    katex.render(tex, at, { displayMode, throwOnError: false, strict: 'ignore', trust: false });
    return at;
  };
  for (const at of page.querySelectorAll('[data-tex]')) at.replaceWith(draw(at.getAttribute('data-tex'), at.hasAttribute('data-display')));
  // Markdown does not read inside HTML tables, so their formulas are still text
  for (const cell of page.querySelectorAll('td, th')) {
    const walk = doc.createTreeWalker(cell, 4);   // 4: text
    const texts = [];
    while (walk.nextNode()) if (walk.currentNode.data.includes('$') && !walk.currentNode.parentElement.closest('.katex')) texts.push(walk.currentNode);
    for (const node of texts) {
      const parts = node.data.split(INLINE);   // text, formula, text, …
      if (parts.length > 1) node.replaceWith(...parts.map((part, i) => (i % 2 ? draw(part, false) : doc.createTextNode(part))));
    }
  }
  return page;
}
