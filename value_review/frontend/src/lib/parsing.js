// Texts of the Parsing tab (102-parsing-interface-contract.md). Pure functions.
export const STATE = {
  ok: { text: 'Parsed', dot: '#17703A' },
  stale: { text: 'Out of date', dot: '#B7791F' },
  missing: { text: 'Pending', dot: '#9AA3B2' },
  incomplete: { text: 'No text file', dot: '#B42318' },
  no_pdf: { text: 'No PDF', dot: '#B42318' },
};

const PARSERS = { mineru: 'MinerU', docling: 'Docling' };
// The tiers of MinerU 4 (ADR-044), as New parsing offers them: the most careful one first.
export const TIERS = [
  ['advanced', 'Advanced', 'The most careful and the slowest. A language model also reads the page layout, and describes images and charts. Check any number it reads from a chart.'],
  ['standard', 'Standard', 'A language model reads formulas, scans and the tables that the text of the PDF does not give.'],
  ['basic', 'Basic', 'Small models only. Faster; tables with shared cells may come out wrong.'],
  ['flash', 'Flash', 'The fastest, for a quick look. Takes the text of the PDF, or reads the page when it is a scan.'],
];
// The tier New parsing starts with: the one of Settings when the service can run it, else the most careful one it can run.
export const firstTier = (service, wanted) => (service.tiers.includes(wanted) ? wanted : (TIERS.find(([id]) => service.tiers.includes(id)) || TIERS[0])[0]);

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

// The MinerU service in one line (GET /parsing-jobs).
export function serviceText(service) {
  if (!service.configured) return 'No MinerU service is set, so this tool cannot parse. Runs made elsewhere can be copied in.';
  if (!service.ready) return 'The MinerU service is not answering. It may be starting, or it is not installed (README, Parsing with MinerU).';
  const where = !service.device || service.device === 'cpu' ? 'without a GPU, so it is slow' : `on ${service.device}`;
  const missing = TIERS.filter(([id]) => !service.tiers.includes(id)).map(([, name]) => name);
  return `${parserOf(service)} ${service.version} is ready ${where}.${missing.length ? ` ${missing.join(' and ')} cannot run now: the language model they need is not running.` : ''}`;
}

// The job in one line: what is being parsed, or how the last one ended.
export function jobText(job) {
  const failed = Object.keys(job.failed).length;
  const tail = failed ? ` · ${failed} failed` : '';
  if (job.running) return `Parsing paper ${job.paper} · ${job.done} of ${job.total} done${tail}${job.stopping ? ' · stopping after this paper' : ''}`;
  return `${job.problem || (job.done + failed < job.total ? 'Stopped' : 'Finished')} · ${job.done} of ${job.total} papers parsed${tail}`;
}

// A free name for a new run: "mineru 2026-12-12", then "mineru 2026-12-12 (2)".
export function newRunName(runs, set, today) {
  const taken = new Set(runs.filter((r) => r.set === set).map((r) => r.name.toLowerCase()));
  for (let i = 1; ; i += 1) {
    const name = `mineru ${today}${i > 1 ? ` (${i})` : ''}`;
    if (!taken.has(name)) return name;
  }
}

// What Review says on a paper whose values come from text read with Flash (BR-R10), or null. `tier`: OP-02's input_tier.
export const flashNotice = (tier) => (tier === 'flash'
  ? 'These values come from text read with Flash, the fastest way of Parsing. It can have wrong characters, mostly in scanned papers. Compare each value with the page.'
  : null);
