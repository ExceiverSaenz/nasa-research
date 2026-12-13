import test from 'node:test';
import assert from 'node:assert/strict';
import { addAnswer, applyChange, decide, say, toMessages } from './assistant.js';

const PROMPT = 'Read the paper.\nGive the page.\n\n## Field ids\n\nIn `field_id` use exactly one of these ids: `a` Read.\n';

test('a change is applied once, and never to the list of field ids', () => {
  assert.equal(applyChange(PROMPT, { kind: 'replace', from: 'Give the page.', to: 'Give $& the page and the table.' }), PROMPT.replace('Give the page.', () => 'Give $& the page and the table.'));
  assert.equal(applyChange(PROMPT, { kind: 'add', to: 'Tables come first.' }).split('\n').slice(0, 5).join('|'), 'Read the paper.|Give the page.|Tables come first.||## Field ids');
  assert.equal(applyChange(PROMPT, { kind: 'replace', from: 'exactly one', to: 'x' }), null);
  assert.equal(applyChange('a a', { kind: 'replace', from: 'a', to: 'b' }), null);   // twice: which one?
  assert.equal(applyChange('', { kind: 'add', to: '- Range: flag it.' }), '- Range: flag it.');
  assert.equal(applyChange('old', { kind: 'rewrite', to: 'new' }), 'new');
});

test('an answer with several changes is one message each, and the service hears what was decided', () => {
  let chat = say([], 'user', 'Shorter');
  chat = addAnswer(chat, { reply: 'Two ideas.', left_out: 1, changes: [{ kind: 'add', from: '', to: 'One.' }, { kind: 'replace', from: 'x', to: 'y' }] });
  assert.deepEqual(chat.map((c) => [c.id, c.role, !!c.prop]), [[1, 'user', false], [2, 'ai', true], [3, 'ai', true]]);
  assert.match(chat[1].text, /Two ideas\.\n\(One proposed change was left out/);
  chat = decide(decide(chat, 2, 'added'), 3, 'ignored');
  const sent = toMessages(chat);
  assert.deepEqual(sent.map((m) => m.role), ['expert', 'assistant', 'assistant']);
  assert.match(sent[1].text, /the expert applied it\] Add: One\./);
  assert.match(sent[2].text, /^\[Proposed change, the expert ignored it\] Replace “x” with “y”/);
});

test('an answer without a reply or a change still says something', () => {
  assert.equal(addAnswer([], { reply: '', left_out: 0, changes: [] })[0].text, 'I have no change to propose.');
});
