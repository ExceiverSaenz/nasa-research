"""Making a parsing run (104-parse-interface-contract.md; ADR-042, ADR-049): the PDFs of a set go one by one to a
parser service, MinerU or Paddle, and each answer becomes ``parsed/<set>/<run>/<n>/``.

No parser is imported: each runs in its own container, here or on a server, at ``VALUE_REVIEW_PARSER_URL`` (MinerU) or
``VALUE_REVIEW_PADDLE_URL`` (Paddle, which also checks its tables, 107). A paper's
folder appears complete or not at all, and one that exists is never changed. So the folders say what is done: after a
restart the run is continued by parsing the papers that are not there.
"""
import hashlib
import io
import json
import os
import re
import shutil
import threading
import zipfile
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Response
from pydantic import BaseModel, ConfigDict, Field

from ..storage import StorageError, atomic_write_bytes
from . import boxes, parsing
from .errors import ApiError
from .workspace import MAX_PDF_BYTES, PAPERS, _order, _pdfs, _safe

MAX_NAME = 80
BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f]|[. ]$')   # Windows cannot hold these names
IMAGE = re.compile(r'images/[A-Za-z0-9_-][A-Za-z0-9._-]{0,150}')
MAX_UNPACKED = 500 * 1024 * 1024
TIERS = ('flash', 'basic', 'standard', 'advanced')   # MinerU 4, from the fastest to the most careful; a run's `variant`
PADDLE_TIERS = ('vl-1.8',)   # PaddleOCR-VL 1.8 with the table check (107)
# Each parser: its service's variable, its name in words, the `parser` its service and run.json give, its tiers.
PARSERS = {'mineru': dict(env='VALUE_REVIEW_PARSER_URL', label='MinerU', name='mineru', tiers=TIERS),
           'paddle': dict(env='VALUE_REVIEW_PADDLE_URL', label='PaddleOCR-VL', name='paddleocr-vl', tiers=PADDLE_TIERS)}
FILES = ('markdown.md', 'middle.json', 'tables.json', 'text.json', 'text_trace.json')   # the last three: only from Paddle


class ParseError(Exception):
    """Why one paper was not parsed, in words for the reader. ``stops``: the next paper would fail the same way."""
    def __init__(self, message, stops=False):
        super().__init__(message)
        self.stops = stops


def _json(value):
    return (json.dumps(value, ensure_ascii=False, indent=1) + '\n').encode('utf-8')


def write_run(root, set_name, run_name, parser, created_at):
    """The folder of a new run with its ``run.json``. ``parser``: {parser, variant, version}."""
    folder = Path(root) / parsing.PARSED / set_name / run_name
    folder.mkdir(parents=True)
    atomic_write_bytes(folder / 'run.json', _json({**{k: parser.get(k) for k in ('parser', 'variant', 'version')},
                                                   'created_at': created_at, 'made_by': parsing.MADE_BY}))
    return folder


def write_paper(folder, paper, pdf, files, parser, parsed_at):
    """``<folder>/<paper>/`` from the PDF's bytes and the parser's ``files`` ({name: bytes}), with the line boxes and the
    manifest. Written under another name and renamed at the end. Raises ParseError when the files are not a paper."""
    try:
        layout = json.loads(files['middle.json'].decode('utf-8'))
        if not isinstance(layout.get('pages'), list) or 'markdown.md' not in files:
            raise ValueError
        lines = boxes.lines_of(pdf, layout)
    except (KeyError, ValueError, AttributeError, UnicodeDecodeError, RuntimeError):
        raise ParseError('The parser service did not answer with a parsed paper.') from None
    final, partial = Path(folder) / paper, Path(folder) / f'.{paper}.partial'
    shutil.rmtree(partial, ignore_errors=True)
    files = {**files, 'lines.json': _json(lines)}
    manifest = {'pdf_sha256': hashlib.sha256(pdf).hexdigest(), **{k: parser.get(k) for k in ('parser', 'variant', 'version')},
                'parsed_at': parsed_at, 'files': {n: hashlib.sha256(files[n]).hexdigest() for n in sorted(files)}}
    for name, data in {**files, 'manifest.json': _json(manifest)}.items():
        path = partial / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if final.exists():   # never replaced, whatever is in it
        shutil.rmtree(partial, ignore_errors=True)
        raise ParseError('This paper already has a folder in the run.')
    partial.rename(final)


def unpack(data):
    """The files of the service's zip. Only the known names are taken, so no name can leave the paper's folder."""
    out, total = {}, 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for item in archive.infolist():
                if item.filename in FILES or IMAGE.fullmatch(item.filename):
                    total += item.file_size
                    if total > MAX_UNPACKED:
                        raise ParseError('The answer of the parser service is too large.')
                    out[item.filename] = archive.read(item)
    except (zipfile.BadZipFile, OSError):
        raise ParseError('The parser service did not answer with a parsed paper.') from None
    return out


class Service:
    """A parser's service at ``url``, or none. ``label`` names it in messages; ``tiers`` are the ones it may offer."""
    def __init__(self, url, label='MinerU', tiers=TIERS):
        self.url = (url or '').rstrip('/') or None
        self.label, self.tiers = label, tiers
        self._client, self._making = None, threading.Lock()

    def client(self):
        """One client for every call. An http address needs no certificates, and reading them can take seconds. No connection
        is kept open, so a service that restarted is not called on an old one."""
        with self._making:
            if self._client is None:
                self._client = httpx.Client(trust_env=False, verify=not self.url.startswith('http://'), limits=httpx.Limits(max_keepalive_connections=0))
            return self._client

    def look(self):
        """``{configured, ready, parser, version, device, tiers}``; quick, for the page."""
        out = {'configured': self.url is not None, 'ready': False, 'parser': None, 'version': None, 'device': None, 'tiers': []}
        if self.url:
            try:
                got = self.client().get(f'{self.url}/health', timeout=4).raise_for_status().json()
                out.update({k: got[k] for k in ('parser', 'version', 'device')}, tiers=[t for t in self.tiers if t in got['tiers']], ready=True)
            except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError):
                pass
        return out

    def parse(self, pdf, tier, minutes):
        try:
            answer = self.client().post(f'{self.url}/parse', params={'tier': tier}, content=pdf, headers={'Content-Type': 'application/pdf'},
                                        timeout=httpx.Timeout(minutes * 60, connect=10))
        except httpx.TimeoutException:
            raise ParseError(f'{self.label} did not finish this paper in {minutes} {"minute" if minutes == 1 else "minutes"}. The limit is in Settings.') from None
        except httpx.HTTPError:
            raise ParseError(f'The {self.label} service stopped answering.', stops=True) from None
        if answer.status_code != 200:
            try:
                message = str(answer.json()['message'])[:300]
            except (ValueError, KeyError, TypeError):
                message = f'The {self.label} service answered {answer.status_code}.'
            raise ParseError(message, stops=answer.status_code == 503)   # 503: the language model went away
        return unpack(answer.content)


class ParseIn(BaseModel):
    model_config = ConfigDict(extra='forbid', populate_by_name=True)
    set_name: str = Field(alias='set')
    name: str
    parser: Literal[tuple(PARSERS)] | None = None   # None: the run's own, or MinerU for a new run
    tier: Literal[TIERS + PADDLE_TIERS] | None = None   # None: the run's own, or the parser's default for a new run
    papers: list[str] | None = Field(default=None, min_length=1, max_length=5000)   # None: every PDF of the set not in the run


class Jobs:
    """One job at a time, because a parser service parses one paper at a time. Its progress is kept in memory only.
    ``services`` is {parser: Service}; ``service`` is MinerU's, as before."""
    def __init__(self, config, settings_now, clock, services, reading):
        self.config, self.settings_now, self.clock, self.reading = config, settings_now, clock, reading
        self.services = services if isinstance(services, dict) else {'mineru': services}
        self.service = self.services['mineru']
        self.lock = threading.Lock()
        self.job, self.thread = None, None

    def view(self):
        with self.lock:
            return None if self.job is None else {**self.job, 'failed': dict(self.job['failed'])}

    def _update(self, **values):
        with self.lock:
            self.job.update(values)

    def start(self, body):
        if self.config.workspace is None:
            raise ApiError(409, 'workspace_not_set', 'No workspace folder is set.')
        root, set_name, name = Path(self.config.workspace), body.set_name, body.name.strip()
        if not _safe(set_name) or not (root / PAPERS / set_name).is_dir():
            raise ApiError(404, 'set_not_found', 'This paper set is not in the workspace.')
        if not _safe(name) or len(name) > MAX_NAME or BAD_NAME.search(name):
            raise ApiError(400, 'invalid_name', 'The run needs a name that a folder can have: not a slash, nor a dot at the start.')
        group = root / parsing.PARSED / set_name
        before = next((p for p in (group.iterdir() if group.is_dir() else ()) if p.name.casefold() == name.casefold()), None)
        own = (next((k for k, p in PARSERS.items() if p['name'] == parsing._object(before / 'run.json').get('parser')), 'mineru')
               if before else None)
        key = body.parser or own or 'mineru'
        service = self.services.get(key) or Service(None, PARSERS[key]['label'], PARSERS[key]['tiers'])
        parser = service.look()   # outside the lock: it can wait seconds for the service
        if not parser['ready']:
            raise ApiError(409, 'parser_not_ready', f'The {service.label} service is not answering.' if parser['configured'] else f'No {service.label} service is set.')
        with self.lock:
            if self.job and self.job['running']:
                raise ApiError(409, 'parsing_running', f'{self.job["set"]}\\{self.job["name"]} is being parsed. Wait for it, or stop it.')
            group = root / parsing.PARSED / set_name
            taken = next((p for p in (group.iterdir() if group.is_dir() else ()) if p.name.casefold() == name.casefold()), None)
            if taken and parsing._object(taken / 'run.json').get('made_by') != parsing.MADE_BY:
                raise ApiError(409, 'name_taken', 'A run with this name was copied into the workspace. Choose another name.')
            made = parsing._object(taken / 'run.json') if taken else {}
            mine = next((k for k, p in PARSERS.items() if p['name'] == made.get('parser')), 'mineru') if taken else None
            if taken and key != mine:
                raise ApiError(409, 'other_version', f'This run was made with {PARSERS[mine]["label"]}. Make a new run for {PARSERS[key]["label"]}.')
            if taken and any(made.get(k) != parser[k] for k in ('parser', 'version')):
                raise ApiError(409, 'other_version', f'This run was made with {service.label} {made.get("version")}, and the service has {parser["version"]}. Make a new run.')
            default = self.settings_now()['parsing']['tier'] if key == 'mineru' else PARSERS[key]['tiers'][0]
            tier = made.get('variant') if taken else body.tier or default
            if body.tier not in (None, tier):
                raise ApiError(409, 'other_tier', f'This run was made with the tier {tier}. Make a new run for {body.tier}.')
            if tier not in parser['tiers']:
                if tier not in PARSERS[key]['tiers']:
                    raise ApiError(409, 'other_tier', f'{service.label} has no tier {tier}.')
                raise ApiError(409, 'tier_not_ready', f'The {service.label} service cannot run the tier {tier} now: the model it needs is not answering.')
            if not taken and parsing._used_by(root, set_name, name):   # the extraction would seem to have read the new run
                raise ApiError(409, 'name_taken', 'An extraction read a run with this name that is no longer here. Choose another name.')
            parser = {**parser, 'variant': tier}
            pdfs = _pdfs(root / PAPERS / set_name)
            wanted = pdfs if body.papers is None else set(body.papers)
            if wanted - pdfs:
                raise ApiError(404, 'paper_not_found', f'Not in the paper set: {", ".join(sorted(wanted - pdfs, key=_order)[:10])}')
            queue = [p for p in sorted(wanted, key=_order) if p.isdigit() and not (taken and (taken / p).exists())]
            if not queue:
                raise ApiError(409, 'nothing_to_parse', 'Every paper is already in this run.')
            try:
                folder = taken or write_run(root, set_name, name, parser, self.clock())
            except (StorageError, OSError) as error:
                raise ApiError(500, 'storage_error', f'Could not make the run: {getattr(error, "strerror", None) or type(error).__name__}.') from None
            self.job = {'set': set_name, 'name': folder.name, 'running': True, 'stopping': False, 'total': len(queue), 'done': 0,
                        'paper': queue[0], 'parser': key, 'tier': tier, 'failed': {}, 'started_at': self.clock(), 'ended_at': None, 'problem': None}
            self.thread = threading.Thread(target=self._work, args=(folder, queue, parser, service), name='parsing', daemon=True)
            self.thread.start()
        return self.view()

    def stop(self):
        """No more papers are sent; the one at the service is finished and kept."""
        with self.lock:
            if self.job and self.job['running']:
                self.job['stopping'] = True
        return self.view()

    def delete(self, set_name, name):
        """Moves a run to ``parsed/.deleted/<set>/`` (BR-P18). ``reading`` tells which extractions are reading it,
        and lets none start until the folder has moved."""
        root = self.config.workspace
        with self.reading(set_name, name) as reading, self.lock:
            folder = parsing.find_run(root, set_name, name) if root is not None else None
            if folder is None:
                raise ApiError(404, 'parsing_not_found', 'This parsing run is not in the workspace.')
            mine = self.job is not None and (self.job['set'], self.job['name']) == (set_name, name)
            if mine and self.job['running']:
                raise ApiError(409, 'parsing_running', 'This run is being parsed. Stop it before deleting it.')
            if reading:
                raise ApiError(409, 'parsing_in_use', f'{", ".join(reading)} is extracting from this run. Wait for it, or cancel it, before deleting.')
            bin_folder = Path(root) / parsing.PARSED / parsing.DELETED / set_name
            stamp = self.clock().replace(':', '').replace('-', '')
            try:
                bin_folder.mkdir(parents=True, exist_ok=True)
                taken = {p.name for p in bin_folder.iterdir()}
                target = next(t for t in (f'{name} {stamp}{f" ({i})" if i else ""}' for i in range(len(taken) + 1)) if t not in taken)
                folder.rename(bin_folder / target)
            except OSError as error:
                raise ApiError(500, 'storage_error', f'Could not delete the run: {error.strerror or type(error).__name__}. Close its files if they are open.') from None
            if mine:
                self.job = None

    def _work(self, folder, queue, parser, service):
        problem = None
        try:
            for paper in queue:
                if self.view()['stopping']:
                    break
                self._update(paper=paper)
                try:
                    pdf = (Path(self.config.workspace) / PAPERS / self.job['set'] / f'{paper}.pdf').read_bytes()
                    if len(pdf) > MAX_PDF_BYTES:
                        raise ParseError('The PDF is too large.')
                    write_paper(folder, paper, pdf, service.parse(pdf, parser['variant'], self.settings_now()['parsing']['minutes']), parser, self.clock())
                except (ParseError, StorageError, OSError) as error:
                    message = str(error) if isinstance(error, ParseError) else f'Could not read or write its files: {getattr(error, "strerror", None) or type(error).__name__}.'
                    if getattr(error, 'stops', False):
                        problem = message
                        break
                    with self.lock:
                        self.job['failed'][paper] = message
                else:
                    self._update(done=self.job['done'] + 1)
        except Exception as error:
            problem = f'Parsing stopped by an unexpected error ({type(error).__name__}).'
            raise
        finally:
            self._update(running=False, paper=None, ended_at=self.clock(), problem=problem)


def install_parsing_jobs(app, config, settings_now, clock, reading):
    """GET /parsing-jobs, POST /parsing-jobs, POST /parsing-jobs/stop, GET /parsing-sets/{set} and DELETE /parsing/{set}/{run}.
    ``reading(set, run)``: a context with the names of the extractions that are reading a parsing run; none starts inside it."""
    services = {k: Service(os.environ.get(p['env']), p['label'], p['tiers']) for k, p in PARSERS.items()}
    jobs = Jobs(config, settings_now, clock, services, reading)

    @app.get('/api/v1/parsing-jobs')
    def get_job():
        looks = {k: s.look() for k, s in jobs.services.items()}
        return {'job': jobs.view(), 'service': looks['mineru'], 'services': looks}

    @app.post('/api/v1/parsing-jobs', status_code=202)
    def start_job(body: ParseIn):
        return {'job': jobs.start(body)}

    @app.post('/api/v1/parsing-jobs/stop')
    def stop_job():
        return {'job': jobs.stop()}

    @app.get('/api/v1/parsing-sets/{set_name}')
    def get_set(set_name: str):
        root = config.workspace
        if root is None or not _safe(set_name) or not (Path(root) / PAPERS / set_name).is_dir():
            raise ApiError(404, 'set_not_found', 'This paper set is not in the workspace.')
        return {'set': set_name, 'papers': parsing.set_papers(root, set_name)}

    @app.delete('/api/v1/parsing/{set_name}/{run_name}', status_code=204)
    def delete_parsing(set_name: str, run_name: str):
        jobs.delete(set_name, run_name)
        return Response(status_code=204)
    return jobs
