"""The assistant of Extraction (the prompt) and Normalize (the rule of a feature): OP-X08, OP-N04 (ADR-045).

One call to the chosen model per message: it receives what it needs to know, the text as the expert has it now and the
conversation, and answers with a reply and the changes it proposes. Nothing is applied or stored here: the browser shows
each change, the expert applies or ignores it, and saves the text as a version like any other edit. The conversation
lives in the browser. The cost counts for the key (BR-X10).
"""
import json

from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .extraction import models, work

MAX_MESSAGES = 40
IDS_HEADING = '## Field ids'   # what with_field_ids adds at the end of a prompt; the assistant never changes it

HOW_TO_ANSWER = '''# How to answer

- `reply`: what you say to the expert, short and plain, in the language of their last message.
- `changes`: the changes you propose to the text. The expert applies or ignores each one, so each must make sense alone. \
Leave it empty when you only answer a question or need to ask one.
- Prefer small changes. `replace` changes one part: copy `from` exactly from the text, long enough to appear only once. \
`add` puts a new line at the end. Use `rewrite`, alone, when the text is empty or most of it must change.
- Write the text in the language it is in now; when it is empty, in English.
- Do what the expert asked and nothing else. Never say that a change is done: you only propose it.'''


class Message(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role: str = Field(pattern='^(expert|assistant)$')
    text: str = Field(min_length=1, max_length=20000)


def conversation(text, messages):
    """The end of every request: the text as it is now and the conversation, oldest first."""
    said = json.dumps([m.model_dump() for m in messages], ensure_ascii=False, indent=1)
    return f'# The text now\n\n<text>\n{text}\n</text>\n\n# The conversation\n\nAnswer the last message.\n\n{said}\n\n{HOW_TO_ANSWER}\n'


def editable(text):
    """The part of the text the assistant may change: all but the list of field ids."""
    return text.split(IDS_HEADING, 1)[0]


def usable(changes, text):
    """(the proposed changes that can be applied to the text, how many were left out): a ``from`` that is not in the
    text exactly once, or a change that changes nothing, cannot be applied. A rewrite stands alone."""
    head = editable(text)
    out = []
    for c in changes:
        if c['kind'] == 'rewrite':
            new = editable(c['to']).strip()
            good = bool(new) and new != head.strip()
            c = {'kind': 'rewrite', 'from': '', 'to': new}
        elif c['kind'] == 'add':
            good = bool(c['to'].strip())
            c = {'kind': 'add', 'from': '', 'to': c['to'].strip('\n')}
        else:
            good = bool(c['from'].strip()) and head.count(c['from']) == 1 and c['from'] != c['to'] and IDS_HEADING not in c['to']
        if good:
            out.append(c)
    whole = next((c for c in out if c['kind'] == 'rewrite'), None)
    out = [whole] if whole else out
    return out, len(changes) - len(out)


def ask(ctx, model, key_id, request, text):
    """One answer of the assistant, with the retries and the spending of every other call. ``ctx`` is Extraction's."""
    def call(provider, name, key, timeout):
        return models.complete(provider, name, key, request, 'assistant-answer', timeout, 'answer')
    try:
        answer, _attempts = work.attempt(ctx, {'model': model, 'key_id': key_id}, call)
    except models.ModelError as error:
        raise ApiError(502, error.code, error.message) from None
    changes, left_out = usable(answer.data['changes'], text)
    return {'reply': answer.data['reply'].strip(), 'changes': changes, 'left_out': left_out,
            'usd': answer.usd, 'seconds': answer.seconds}


def check_messages(messages):
    if messages[-1].role != 'expert' or not messages[-1].text.strip():
        raise ApiError(400, 'invalid_request', 'The last message must be the expert’s',
                       {'pointers': [{'pointer': '/body/messages', 'message': 'Write a message.'}]})
