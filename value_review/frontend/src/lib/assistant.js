// The conversation with the assistant of Extraction (a prompt) and Normalize (a rule), ADR-045. Pure functions: a chat
// is [{id, role 'user'|'ai', text, prop?}]; a proposal is {kind add|replace|rewrite, from, to, st open|added|ignored}.
const IDS = '## Field ids';   // the end of a prompt, written by the tool: nothing is added after it
const KEEP = 20;              // messages sent with each question
const LONG = 4000;

const tell = (c) => {
  const p = c.prop;
  if (!p) return c.text;
  const what = p.kind === 'replace' ? `Replace “${p.from}” with “${p.to}”` : `${p.kind === 'add' ? 'Add' : 'New text'}: ${p.to}`;
  const said = { added: 'the expert applied it', ignored: 'the expert ignored it' }[p.st] || 'not decided yet';
  return `${c.text ? `${c.text}\n` : ''}[Proposed change, ${said}] ${what.length > LONG ? `${what.slice(0, LONG)}…` : what}`;
};

// What the service receives: the latest messages, the assistant's with its proposals and what the expert did with them.
export const toMessages = (chat) => chat.map((c) => ({ role: c.role === 'ai' ? 'assistant' : 'expert', text: tell(c) })).filter((m) => m.text.trim()).slice(-KEEP);

export const say = (chat, role, text, prop) => chat.concat([{ id: chat.length + 1, role, text, ...(prop ? { prop } : {}) }]);

// The answer as messages: the reply with the first change, then one message for each other change.
export function addAnswer(chat, answer) {
  const left = answer.left_out;
  const note = left ? `${answer.reply ? '\n' : ''}(${left === 1 ? 'One proposed change was' : `${left} proposed changes were`} left out: the text to change was not found. Ask again in other words.)` : '';
  const props = answer.changes.map((c) => ({ ...c, st: 'open' }));
  let out = say(chat, 'ai', `${answer.reply}${note}` || (props.length ? 'I propose this change:' : 'I have no change to propose.'), props[0]);
  props.slice(1).forEach((p) => { out = say(out, 'ai', '', p); });
  return out;
}

// The text with a proposal applied, or null when the part to change is no longer there exactly once.
export function applyChange(text, p) {
  if (p.kind === 'rewrite') return p.to;
  const at = text.indexOf(IDS);
  const head = at < 0 ? text : text.slice(0, at);
  const tail = at < 0 ? '' : text.slice(at);
  if (p.kind === 'add') return `${head.trim() ? `${head.replace(/\s+$/, '')}\n` : ''}${p.to}${tail ? `\n\n${tail}` : ''}`;
  const i = head.indexOf(p.from);
  if (i < 0 || head.indexOf(p.from, i + 1) >= 0) return null;
  return head.slice(0, i) + p.to + head.slice(i + p.from.length) + tail;
}

export const decide = (chat, id, st) => chat.map((c) => (c.id === id ? { ...c, prop: { ...c.prop, st } } : c));

export const costText = (usd) => (usd == null ? '' : ` It cost about $${Math.max(usd, 0.01).toFixed(2)}.`);

// What the boards show of each message. `on` = {accept(id), ignore(id)}; `what` is "prompt" or "rule".
export const chatRows = (chat, what, on) => chat.map((c) => {
  const ai = c.role === 'ai', p = c.prop, open = !!p && p.st === 'open';
  return {
    who: ai ? 'Assistant' : 'You', align: ai ? 'flex-start' : 'flex-end', text: c.text, hasText: !!c.text,
    look: ai ? 'background:#FFFFFF;border:1px solid #E3E8EF' : 'background:#E6EEFB;color:#071B3F',
    hasProp: !!p, isReplace: !!p && p.kind === 'replace', propFrom: p ? p.from : '', propText: p ? (p.to || '(remove this part)') : '',
    propLabel: !p ? '' : { add: 'Proposed line', replace: 'Proposed change', rewrite: `Proposed ${what}` }[p.kind],
    propOpen: open, propDone: !!p && !open, propState: !p || open ? '' : (p.st === 'added' ? `Applied to the ${what}. Save it to keep it.` : 'Ignored.'),
    accept: () => on.accept(c.id), ignore: () => on.ignore(c.id),
  };
});
export const onEnter = (send) => (e) => { if (e.key === 'Enter' && !e.nativeEvent?.isComposing) { e.preventDefault(); send(); } };
