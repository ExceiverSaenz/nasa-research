import test from 'node:test';
import assert from 'node:assert/strict';
import { inputLabel, inputOptions, paperStatus, unreadText } from '../extraction/text.js';

test('extraction input: the PDF first, then the parsing runs of the set, and a lost one is still shown', () => {
  const set = { pdfs: 3, parsing: [{ name: 'mineru dec', ready: 2, stale: 1 }] };
  assert.deepEqual(inputOptions('pdf', set).map((o) => o.name), ['The whole PDF', 'Parsed text · mineru dec (2 of 3 papers ready)']);
  assert.deepEqual(inputOptions('parsed/old', null).map((o) => o.name), ['The whole PDF', 'Parsed text · old (not found)']);
  assert.equal(inputLabel('parsed/a b'), 'Parsed text · a b');
});

test('extraction input: papers that cannot be read say why', () => {
  assert.equal(paperStatus({ status: 'not_parsed', error: 'This paper is not in the parsing run.' }).s, 'Not parsed');
  assert.equal(paperStatus({ status: 'not_parsed', error: 'The PDF changed after it was parsed, so its text is out of date.' }).s, 'Text out of date');
  assert.match(unreadText([{ paper: '8' }]), /^Paper 8 will not be extracted/);
  assert.match(unreadText([{ paper: '8' }, { paper: '9' }]), /^2 papers will not .*: 8, 9\.$/);
});
