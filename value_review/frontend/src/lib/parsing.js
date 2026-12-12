// Texts of the Parsing tab (102-parsing-interface-contract.md). Pure functions.
export const STATE = {
  ok: { text: 'Parsed', dot: '#17703A' },
  stale: { text: 'Out of date', dot: '#B7791F' },
  missing: { text: 'Not parsed', dot: '#9AA3B2' },
  incomplete: { text: 'No text file', dot: '#B42318' },
  no_pdf: { text: 'No PDF', dot: '#B42318' },
};

const PARSERS = { mineru: 'MinerU', docling: 'Docling' };
export const parserOf = (run) => (run.parser ? [PARSERS[run.parser.toLowerCase()] || run.parser, run.variant].filter(Boolean).join(' · ') : 'Unknown parser');
export const pathOf = (run) => `parsed\\${run.set}\\${run.name}\\`;
export const dateOf = (run) => (run.created_at || '').slice(0, 10) || '—';

// The run's status in one line: what needs attention first.
export function statusOf(run) {
  if (run.problem) return { text: 'No paper set', dot: '#B42318' };
  const parts = [[run.stale, 'out of date', '#B7791F'], [run.incomplete, 'without text', '#B42318'], [run.no_pdf, 'without PDF', '#B42318'],
    [run.missing, 'not parsed', '#9AA3B2']].filter(([n]) => n);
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
  if (paper.state === 'missing') return { warn: false, text: `${pdf} has no folder in this run.` };
  if (paper.state === 'incomplete') return { warn: true, text: `The folder ${paper.paper}\\ has no markdown.md.` };
  if (paper.state === 'no_pdf') return { warn: true, text: `${pdf} is not in the workspace, so this text cannot be compared with its PDF.` };
  if (!paper.verified) return { warn: false, text: 'There is no manifest.json with the sha256 of the PDF, so the tool cannot tell whether the PDF changed after parsing.' };
  return null;
}
