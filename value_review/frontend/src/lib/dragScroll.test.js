import { test } from 'node:test';
import assert from 'node:assert/strict';
import { dragScroll } from './dragScroll.js';

const box = (top = 100) => ({ scrollTop: top, captured: null, setPointerCapture(id) { this.captured = id; }, releasePointerCapture() { this.captured = null; } });
const ev = (target, y, extra = {}) => ({ pointerType: 'mouse', button: 0, pointerId: 1, clientY: y, currentTarget: target, preventDefault() { this.stopped = true; }, stopPropagation() {}, ...extra });

test('dragging up scrolls the box down, and the click that follows is swallowed', async () => {
  const d = dragScroll(), el = box(100);
  d.down(ev(el, 200));
  d.move(ev(el, 150));
  assert.equal(el.scrollTop, 150);          // the content follows the pointer
  assert.equal(el.captured, 1);
  d.move(ev(el, 250));
  assert.equal(el.scrollTop, 50);
  d.up(ev(el, 250));
  assert.equal(el.captured, null);
  const click = ev(el, 250);
  d.clickCapture(click);
  assert.equal(click.stopped, true);
  await new Promise((r) => setTimeout(r, 5));
  const later = ev(el, 250);
  d.clickCapture(later);
  assert.equal(later.stopped, undefined);   // a later click goes through
});

test('a plain click, a tiny move, touch and other buttons do not scroll', () => {
  const d = dragScroll(), el = box(100);
  d.down(ev(el, 200)); d.move(ev(el, 202)); d.up(ev(el, 202));
  assert.equal(el.scrollTop, 100);
  const click = ev(el, 202);
  d.clickCapture(click);
  assert.equal(click.stopped, undefined);   // the link under the pointer opens
  d.down(ev(el, 200, { pointerType: 'touch' })); d.move(ev(el, 100, { pointerType: 'touch' }));
  d.down(ev(el, 200, { button: 2 })); d.move(ev(el, 100));
  assert.equal(el.scrollTop, 100);
  d.down(ev(el, 200)); d.cancel(); d.move(ev(el, 100));
  assert.equal(el.scrollTop, 100);
});
