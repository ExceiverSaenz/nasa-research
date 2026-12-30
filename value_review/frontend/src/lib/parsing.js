// Texts of the Parsing tab (102-parsing-interface-contract.md). Pure functions.
export const STATE = {
  ok: { text: 'Parsed', dot: '#17703A' },
  stale: { text: 'Out of date', dot: '#B7791F' },
  missing: { text: 'Pending', dot: '#9AA3B2' },
  incomplete: { text: 'No text file', dot: '#B42318' },
  no_pdf: { text: 'No PDF', dot: '#B42318' },
};

const PARSERS = { mineru: 'MinerU', docling: 'Docling', 'paddleocr-vl': 'PaddleOCR-VL' };
// The tiers of MinerU 4 (ADR-044), as New parsing offers them: the most careful one first.
export const TIERS = [
  ['advanced', 'Advanced', 'The most careful and the slowest. A language model also reads the page layout, and describes images and charts. Check any number it reads from a chart.'],
  ['standard', 'Standard', 'A language model reads formulas, scans and the tables that the text of the PDF does not give.'],
  ['basic', 'Basic', 'Small models only. Faster; tables with shared cells may come out wrong.'],
  ['flash', 'Flash', 'The fastest, for a quick look. Takes the text of the PDF, or reads the page when it is a scan.'],
];
// PaddleOCR-VL 1.8 with the table check (107-paddle-specification.md, ADR-049).
export const PADDLE_TIERS = [
  ['vl-1.8', 'VL 1.8', 'PaddleOCR-VL 1.8 reads every page. Each table is checked against the text of the PDF and, where the service has them, three other table readers; a cell they agree on is corrected, and what could not be checked is kept in tables.json, marked.'],
];
// The parsers New parsing offers: the key of POST /parsing-jobs, the name, the `parser` of run.json, the tiers.
export const CHOICES = [['mineru', 'MinerU', 'mineru', TIERS], ['paddle', 'PaddleOCR-VL', 'paddleocr-vl', PADDLE_TIERS]];
export const choiceOf = (key) => CHOICES.find(([id]) => id === key) || CHOICES[0];
// The key of the parser that made a run (run.json `parser`); MinerU for runs that do not say.
export const parserKeyOf = (run) => (CHOICES.find(([, , name]) => name === (run.parser || '').toLowerCase()) || CHOICES[0])[0];
// The tier New parsing starts with: the one of Settings when the service can run it, else the most careful one it can run.
export const firstTier = (service, wanted, tiers = TIERS) => (service.tiers.includes(wanted) ? wanted : (tiers.find(([id]) => service.tiers.includes(id)) || tiers[0])[0]);

export const parserOf = (run) => (run.parser ? [PARSERS[run.parser.toLowerCase()] || run.parser, run.variant].filter(Boolean).join(' · ') : 'Unknown parser');
export const pathOf = (run) => `parsed\\${run.set}\\${run.name}\\`;
export const dateOf = (run) => (run.created_at || '').slice(0, 10) || '—';

// The run's status in one line: what needs attention first.
export function statusOf(run) {
  if (run.problem) return { text: 'No paper set', dot: '#B42318' };
  const parts = [[run.stale, 'out of date', '#B7791F'], [run.incomplete, 'without text', '#B42318'], [run.no_pdf, 'without PDF', '#B42318'],
    [run.missing, 'pending', '#9AA3B2']].filter(([n]) => n);
  if (!parts.length) return run.parsed ? { text: 'Complete', dot: '#17703A' } : { text: 'Empty', dot: '#9AA3B2' };
  return { text: parts.map(([n, t]) => `${n} ${t}`).join(', '), dot: parts[0][2] };
}

export function sizeOf(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const short = (sha) => (sha ? `${sha.slice(0, 8)}…` : '—');

// What to tell about a paper beside its text; null when there is nothing to say.
export function noteOf(run, paper, manifestSha) {
  const pdf = `papers\\${run.set}\\${paper.paper}.pdf`;
  if (paper.state === 'stale') return { warn: true, text: `The PDF changed after this paper was parsed: its sha256 is not the one in manifest.json (${short(manifestSha)}). The text may not match the PDF.` };
  if (paper.state === 'missing') return { warn: false, text: run.made_here ? `${pdf} is pending: it has not been parsed in this run.` : `${pdf} has no folder in this run.` };
  if (paper.state === 'incomplete') return { warn: true, text: `The folder ${paper.paper}\\ has no markdown.md.` };
  if (paper.state === 'no_pdf') return { warn: true, text: `${pdf} is not in the workspace, so this text cannot be compared with its PDF.` };
  if (!paper.verified) return { warn: false, text: 'There is no manifest.json with the sha256 of the PDF, so the tool cannot tell whether the PDF changed after parsing.' };
  return null;
}

// What deleting a run does, for the person who decides (BR-P18).
export function deleteText(run) {
  const n = run.used_by.length;
  return [`${run.parsed} parsed ${run.parsed === 1 ? 'paper' : 'papers'} of ${run.set}. The PDFs are not changed.`,
    n ? `${n} ${n === 1 ? 'extraction' : 'extractions'} read this run: ${run.used_by.join(', ')}. The results stay, but the text they came from will no longer be shown here.` : '',
    `The folder is moved to parsed\\.deleted\\${run.set}\\ in the workspace. To get it back, move it out of there by hand; to free its space, delete it there.`].filter(Boolean);
}

// A parser's service in one line (GET /parsing-jobs). `key`: mineru or paddle.
export function serviceText(service, key = 'mineru') {
  const [, label, , tiers] = choiceOf(key);
  if (!service.configured) return key === 'mineru' ? 'No MinerU service is set, so this tool cannot parse. Runs made elsewhere can be copied in.' : `No ${label} service is set.`;
  if (!service.ready) return `The ${label} service is not answering. It may be starting, or it is not installed (README, Parsing with ${label}).`;
  const where = !service.device || service.device === 'cpu' ? 'without a GPU, so it is slow' : `on ${service.device}`;
  const missing = tiers.filter(([id]) => !service.tiers.includes(id)).map(([, name]) => name);
  const why = key === 'mineru' ? 'the language model they need is not running' : 'its model is not running';
  return `${parserOf(service)} ${service.version} is ready ${where}.${missing.length ? ` ${missing.join(' and ')} cannot run now: ${why}.` : ''}`;
}

// Every parser's service of GET /parsing-jobs, also from a service that gives only MinerU's. MinerU's is `service`.
export const servicesOf = (state) => ({ ...(state.services || {}), mineru: state.service });

// The job in one line: what is being parsed, or how the last one ended.
export function jobText(job) {
  const failed = Object.keys(job.failed).length;
  const tail = failed ? ` · ${failed} failed` : '';
  if (job.running) return `Parsing paper ${job.paper} · ${job.done} of ${job.total} done${tail}${job.stopping ? ' · stopping after this paper' : ''}`;
  return `${job.problem || (job.done + failed < job.total ? 'Stopped' : 'Finished')} · ${job.done} of ${job.total} papers parsed${tail}`;
}

// A free name for a new run: "mineru 2026-12-12", then "mineru 2026-12-12 (2)"; "paddle 2026-12-12" for Paddle.
export function newRunName(runs, set, today, key = 'mineru') {
  const taken = new Set(runs.filter((r) => r.set === set).map((r) => r.name.toLowerCase()));
  for (let i = 1; ; i += 1) {
    const name = `${key} ${today}${i > 1 ? ` (${i})` : ''}`;
    if (!taken.has(name)) return name;
  }
}

// What Review says on a paper whose values come from text read with Flash (BR-R10), or null. `tier`: OP-02's input_tier.
export const flashNotice = (tier) => (tier === 'flash'
  ? 'These values come from text read with Flash, the fastest way of Parsing. It can have wrong characters, mostly in scanned papers. Compare each value with the page.'
  : null);

// What Paddle's text check found on a paper, in one line (OP-P07 `text_check`, 107); null when the paper has none.
export function textCheckText(check) {
  if (!check) return null;
  const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  const all = typeof check.checked === 'number' ? `${n(check.checked, 'text block', 'text blocks')} compared with the PDF text or a second reading of the page. ` : '';
  const none = check.without_source ? ` (${check.without_source} with no second reading)` : '';
  return `${all}${check.marked ? `${n(check.marked, 'block', 'blocks')} could not be confirmed${none}: compare ${check.marked === 1 ? 'it' : 'them'} with the page.` : 'All read the same.'} Nothing in the text was changed.`;
}

// How sure Paddle was of its reading of a block, in words (BR-D11); '' when it was not measured.
export const confidenceText = (c) => (typeof c === 'number' ? `Paddle's least sure word here: ${Math.round(c * 100)} %` : '');

// What Paddle's table check did on a paper, in one line (OP-P07 `table_check`, 107); null when the paper has none.
export function tableCheckText(check) {
  if (!check) return null;
  if (!check.tables) return 'No table was found in this paper.';
  const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  const who = check.readers.length ? `with the PDF text and ${check.readers.length === 1 ? 'one table reader' : `${check.readers.length} table readers`}` : 'with the PDF text only: no table reader answered';
  const done = [check.corrected && n(check.corrected, 'cell corrected', 'cells corrected'), check.checked && n(check.checked, 'cell checked by every reader', 'cells checked by every reader'),
    check.removed_rows && n(check.removed_rows, 'row removed', 'rows removed')].filter(Boolean);
  return `${n(check.tables, 'table', 'tables')} checked ${who}. ${done.length ? `${done.join(', ')}. ` : ''}${check.marked ? `${n(check.marked, 'cell', 'cells')} could not be checked: compare ${check.marked === 1 ? 'it' : 'them'} with the page.` : 'Every cell was checked.'}`;
}
