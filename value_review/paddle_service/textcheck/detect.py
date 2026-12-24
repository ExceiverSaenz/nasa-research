"""The check of running text of a whole paper (107, BR-D11): which readings each page needs, in the frozen order, and the
decision on every block with the reasons. Nothing in Paddle's text is changed, and nobody is asked: what cannot be
checked stays in doubt.

``readers`` gives the readings (``readers.Readers`` in the service, saved ones in the tests):
    pages(name, numbers)   {page: MinerU's blocks or docTR's lines, or None when that page failed}
    scores(questions)      Jev's score of each ``regions.Question``: None when it gives none, FAILED when it did not answer
"""
import collections

from . import engine, regions
from .facts import DOCTR, FAILED, MINERU, READERS, SPOTTING, facts_of, give, jev_sites, reading_events

NAMES = {MINERU: 'MinerU', SPOTTING: 'the spotting pass', DOCTR: 'docTR', engine.JEV: 'Jev'}


class _Block:
    def __init__(self, block):
        self.block, self.facts, self.possible, self.useful = block, None, frozenset(), frozenset()
        self.jev = None          # None: not asked; True or False: Jev silences it; FAILED
        self.asked = []          # the readings that this block needed
        self.scores = []         # Jev's answers, for the trace

    @property
    def open(self):
        return len(self.possible) != 1

    def study(self):
        self.possible, self.useful = engine.study(self.facts, self.jev if isinstance(self.jev, bool) else None)


class _Page:
    def __init__(self, number, blocks, image):
        self.number, self.blocks, self.image = number, [_Block(b) for b in blocks], image
        self.state = dict.fromkeys(READERS)   # None: not asked; True: arrived; FAILED

    def refresh(self):
        at_hand = [r for r, s in self.state.items() if s is True]
        failed = [r for r, s in self.state.items() if s == FAILED]
        for b in self.blocks:
            if b.facts is None or b.open:   # a decided block does not change with more readings
                b.facts = facts_of(b.block, at_hand, failed, self.image)
                b.jev = b.jev if b.jev == FAILED else None   # another reading may bring another alternative
                b.study()

    def arrive(self, reader, reading):
        self.state[reader] = FAILED if reading is None else True
        if reading is not None:
            for b in self.blocks:
                give(b.block, reader, reading)
        self.refresh()

    def ready_for_jev(self, b):
        """The differences are known and, on a scan, the line boxes too."""
        if b.facts.open_symbol and None in self.state.values():
            return False
        return b.facts.pdf or self.state[MINERU] is not None and self.state[SPOTTING] is not None

    def wants(self, name):
        if name == engine.JEV:
            return [b for b in self.blocks if b.open and engine.JEV in b.useful and b.jev is None and self.ready_for_jev(b)]
        return [b for b in self.blocks if b.open and name in b.useful] if self.state[name] is None else []

    def next(self):
        """``(reading, the blocks that need it)``, or None when nothing left can change a decision."""
        for name in engine.ORDER:
            wanting = self.wants(name)
            if wanting:
                return name, wanting
        return None


def _ask_jev(work, readers, known):
    """Runs the questions of many blocks together. ``work``: [(page, block)]; ``known``: the scores already given."""
    running = []
    for page, b in work:
        g = regions.silences(jev_sites(b.block, page.image))
        try:
            running.append((b, g, next(g)))
        except StopIteration as end:
            b.jev = end.value
    while running:
        new = list(dict.fromkeys(q for _, _, qs in running for q in qs if q not in known))
        if new:
            known.update(zip(new, readers.scores(new), strict=True))
        after = []
        for b, g, qs in running:
            scores = [known[q] for q in qs]
            if FAILED in scores:   # in doubt, never accepted
                b.jev = FAILED
                continue
            b.scores += [(q, s) for q, s in zip(qs, scores, strict=True) if (q, s) not in b.scores]
            try:
                after.append((b, g, g.send(scores)))
            except StopIteration as end:
                b.jev = end.value
        running = after
    for _, b in work:
        b.study()


def check(blocks, spotting, readers, images):
    """The decision on every block. ``blocks``: ``facts.blocks_of``; ``spotting``: {page: its lines, or None when that page
    failed}; ``images``: ``page_image.Pages``. Gives one entry per block, in order: {block, doubt, codes, reason, source,
    trace}."""
    by_page = collections.defaultdict(list)
    for b in blocks:
        by_page[b.page].append(b)
    pages = []
    for number, here in by_page.items():
        page = _Page(number, here, images[number])
        page.arrive(SPOTTING, spotting.get(number, []))
        pages.append(page)
    known = {}
    while True:
        steps = [(p, *step) for p in pages if (step := p.next())]
        if not steps:
            break
        name = min((s[1] for s in steps), key=engine.ORDER.index)
        steps = [s for s in steps if s[1] == name]
        for _, _, wanting in steps:
            for b in wanting:
                b.asked.append(name)
        if name == engine.JEV:
            _ask_jev([(p, b) for p, _, wanting in steps for b in wanting], readers, known)
            continue
        got = readers.pages(name, [p.number for p, _, _ in steps])
        for p, _, _ in steps:
            p.arrive(name, got.get(p.number))
    result = {(p.number, b.block.number): _entry(p, b) for p in pages for b in p.blocks}
    return [result[b.page, b.number] for b in blocks]


def _entry(page, b):
    failed = [r for r, s in page.state.items() if s == FAILED] + ([engine.JEV] if b.jev == FAILED else [])
    unresolved = b.open
    doubt = unresolved or True in b.possible
    codes, reason, source = _why(page, b, failed if unresolved else [])
    if unresolved:
        stopped = 'a needed reading failed'
    elif b.jev is True and not doubt:
        stopped = 'Jev silenced the mark'
    elif doubt:
        stopped = 'marked: nothing left to ask could change it'
    elif 'SF' in codes:   # the frozen decision: with nothing to compare, its learned part does not reach the threshold
        stopped = 'accepted: no reading has this block'
    else:
        stopped = 'accepted: the readings drop the mark' if codes else 'accepted: no mark'
    trace = {'page': b.block.page, 'block': b.block.number, 'type': b.block.label, 'doubt': doubt, 'rules': codes, 'source': source,
             'readings': [r for r, s in page.state.items() if s is True], 'failed': failed, 'needed': list(dict.fromkeys(b.asked)),
             'jev': [{'text': q.text, 'box': list(q.box), 'score': s} for q, s in b.scores], 'stopped': stopped}
    return {'block': b.block, 'doubt': doubt, 'codes': codes, 'reason': reason, 'source': source, 'trace': trace}


def not_checked(block):
    """The entry of a block whose page broke the check: marked, as any block that could not be decided."""
    trace = {'page': block.page, 'block': block.number, 'type': block.label, 'doubt': True, 'rules': ['NC'], 'source': 'none',
             'readings': [], 'failed': [], 'needed': [], 'jev': [], 'stopped': 'the check of this page failed'}
    return {'block': block, 'doubt': True, 'codes': ['NC'], 'reason': 'not checked: the check of this page failed', 'source': 'none', 'trace': trace}


WORDS = {'LET': 'letters differ', 'CIF': 'figures differ', 'ACE': 'accent differs'}
SOURCES = {'pdf': 'the PDF text', MINERU: "MinerU's reading", SPOTTING: 'the spotting reading'}


def _cut(text, longest=60):
    return text if len(text) <= longest else text[:longest] + '…'


def _why(page, b, failed):
    """``(codes, reason in words, source)`` of a block: every difference that the rules saw, also when the readings then
    dropped the mark."""
    block, facts = b.block, b.facts
    source, events, a, other = reading_events(block)
    codes, why = set(), []
    for e in events:
        codes.add(e.rule)
        if e.rule == 'POS':
            why.append(f'position: "{a[e.i1]}" in "{a[max(0, e.i1 - 6):e.i1 + 4]}" is a sub- or superscript in {SOURCES[source]}')
        elif e.rule in WORDS:
            why.append(f'{WORDS[e.rule]} from {SOURCES[source]}: "{_cut(a[e.i1:e.i2])}" / "{_cut(other[e.j1:e.j2])}"')
    spotting = facts.readings[READERS.index(SPOTTING)]
    if 'MENOS' in codes or facts.minus_image or spotting and spotting[4]:
        codes.add('MENOS')
        why.insert(0, 'a minus sign is printed that the text does not have')
    if facts.structure:
        codes.add('EST')
        why.append('structure: the text is repeated in another block' if block.repeated else 'structure: empty block')
    if failed:
        codes.add('NC')
        why.append('not checked: no answer from ' + ' and '.join(NAMES[r] for r in failed))
    elif source == 'none' and not facts.numbering and None not in page.state.values():
        codes.add('SF')
        why.append('no second source for this block')
    if not codes and (b.open or True in b.possible):
        codes.add('SF')
        why.append('no second source for this block')
    return sorted(codes), '; '.join(why)[:500], source
