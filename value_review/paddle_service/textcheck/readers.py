"""The clients of the readings that the text check asks for (107, BR-D11; 108): MinerU, docTR and Jev, by URL. Failures are
handled here, with no person: one more try, the rule for partial pages, and a service that keeps failing, or that does not
answer in time, is left alone for the rest of the paper. A service that is loading its model (503) is waited for. What still fails is given as None, and the engine leaves in doubt what depended on it.
"""
import base64
import functools
import logging
import time

import cv2
import httpx

from .facts import DOCTR, FAILED, MINERU, NOT_TEXT

log = logging.getLogger('uvicorn.error')
ENOUGH = 200         # letters and digits from which a page is checked for a partial reading
PART = .5            # a reading with less than this share of Paddle's text is partial
GROUP = 8            # texts per request to Jev, as measured
PAGES = 8            # pages per request, so that a slow one does not lose the others
GIVE_UP = 3          # requests in a row that fail before a service is left alone for this paper
CROP_DPI = 300
LOADING = 180        # seconds that a service still loading its model is waited for, in a paper
PAUSE = 5            # seconds between two tries of a service that is loading
ALL_MINUTES = 20     # for all the readings of a paper: the app stops waiting for the paper at 60 (its default)


class Down(Exception):
    """The service is not set, or was left alone for this paper."""


def letters(text):
    return sum(c.isalnum() for c in text or '')


def letters_by_page(rows):
    """{page: letters and digits of Paddle's running text}. ``rows`` as in ``facts.blocks_of``."""
    out = {}
    for r in rows:
        if r['label'] not in NOT_TEXT:
            out[r['page']] = out.get(r['page'], 0) + letters(r['text'])
    return out


def read(rows):
    """Letters and digits of a page of a reader. MinerU's tables count: Paddle's text can be in one."""
    return sum(letters(r.get('text') or r.get('html')) for r in rows)


def short(expected, rows):
    """A partial reading: the page has text enough and the reader gave under half of it."""
    return expected >= ENOUGH and read(rows) < PART * expected


@functools.cache
def _http():
    """One client for every request: making one loads the certificates again, which takes longer than most answers."""
    return httpx.Client()


class _Service:
    """``end``: when, on the clock of ``time.monotonic``, the time for the readings of this paper is over."""
    def __init__(self, url, minutes, end):
        self.url, self.seconds, self.end = (url or '').rstrip('/'), minutes * 60, end
        self.failures, self.loading = 0, LOADING

    def _send(self, path, request):
        """The answer, once the service has loaded its model."""
        while True:
            left = self.end - time.monotonic()
            if left <= 0:
                log.warning('%s was not asked: the time for the readings of this paper is over', path)
                raise Down
            answer = _http().post(self.url + path, timeout=httpx.Timeout(min(self.seconds, left), connect=min(10, left)), **request)
            if answer.status_code != 503:
                return answer
            if self.loading <= 0:
                self.failures = GIVE_UP
                return answer
            self.loading -= PAUSE
            time.sleep(PAUSE)

    def post(self, path, tries=2, **request):
        """The JSON answer. One more try when it fails; raises when both fail."""
        for left in reversed(range(tries)):
            if not self.url or self.failures >= GIVE_UP:
                raise Down
            try:
                answer = self._send(path, request)
                answer.raise_for_status()
                got = answer.json()
            except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
                # one that does not answer in time would take as long again: it is left alone at once
                self.failures = GIVE_UP if isinstance(error, httpx.ReadTimeout) else self.failures + 1
                log.warning('%s failed (%s)', path, type(error).__name__)
                if not left:
                    raise
            else:
                self.failures = 0
                return got
        raise Down


class Readers:
    """The readers of one paper. ``expected``: Paddle's letters per page; ``images``: ``page_image.Pages``."""
    def __init__(self, pdf, images, expected, urls, minutes=10):
        self._pdf, self._images, self._expected = pdf, images, expected
        end = time.monotonic() + ALL_MINUTES * 60
        self._pages = {name: _Service(urls.get(name), minutes, end) for name in (MINERU, DOCTR)}
        self._jev = _Service(urls.get('jev'), minutes, end)

    def pages(self, name, numbers):
        service, out = self._pages[name], {}
        for k in range(0, len(numbers), PAGES):
            out |= self._ask(service, numbers[k:k + PAGES], 1)
        for n in numbers:   # missing or partial pages once more, alone; the longer reading is kept
            if out.get(n) is None or short(self._expected.get(n, 0), out[n]):
                again = self._ask(service, [n], 1).get(n)
                out[n] = max((r for r in (out.get(n), again) if r is not None), key=read, default=None)
                if out[n] is not None and short(self._expected.get(n, 0), out[n]):
                    out[n] = None
        return out

    def _ask(self, service, numbers, tries):
        try:
            got = service.post('/blocks', tries, params={'pages': ','.join(map(str, numbers))}, content=self._pdf,
                               headers={'Content-Type': 'application/pdf'})
            return {n: _rows(got['pages'].get(str(n))) for n in numbers}
        except (Down, httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def scores(self, questions):
        """Jev's score of each question: None when it gives none, FAILED when it could not be asked."""
        out = []
        for k in range(0, len(questions), GROUP):
            group = questions[k:k + GROUP]
            try:
                items = [{'case_id': str(i), 'image': self._crop(q), 'ocr_text': q.text, 'category': 'text'} for i, q in enumerate(group)]
                got = self._jev.post('/v1/rm/score', json={'input_form': 'ternary', 'items': items})
                by_case = {r['case_id']: _score(r) for r in got['results']}
            except (Down, httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError, AttributeError, cv2.error):
                out += [FAILED] * len(group)
            else:   # a case that the answer leaves out was not read
                out += [by_case.get(str(i), FAILED) for i in range(len(group))]
        return out

    def _crop(self, question):
        done, png = cv2.imencode('.png', self._images[question.page].crop(question.box, CROP_DPI))
        if not done:
            raise ValueError('a crop could not be written')
        return base64.b64encode(png.tobytes()).decode()


def _score(result):
    """Jev answers 200 also for a text that it could not score, with 0 or -1 and the cause in ``verdict``. Only a text that
    cannot be drawn (precheck_reject) has no score; any other cause is a failure, which leaves the block in doubt."""
    value, verdict = result.get('prob_yes'), result.get('verdict', 'scored')
    if verdict == 'precheck_reject':
        return None
    if verdict != 'scored' or isinstance(value, (int, float)) and value < 0:
        return FAILED
    return float(value) if isinstance(value, (int, float)) and 0 <= value <= 1 else None


def _rows(rows):
    """A page of an answer: None unless it is a list of boxes from 0 to 1 with their text."""
    if not isinstance(rows, list):
        return None
    for r in rows:
        if len(r['bbox']) != 4 or not all(isinstance(v, (int, float)) for v in r['bbox']):
            return None
        r.setdefault('type', 'text')
    return rows
