import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api.js';
import { CHOICES, TIERS, choiceOf, deleteText, firstTier, jobText, newRunName, parserOf, serviceText } from '../lib/parsing.js';
import { parsingHash } from '../lib/routes.js';
import { Dialog } from './Dialogs.jsx';
import { useSettings } from './useProfile.js';

const EVERY = 2000, WAITING = 4000;   // ms between looks: while a paper is being parsed, and until the service can run every tier

// The parsing job and the MinerU service (104-parse-interface-contract.md): looks again while a job runs or the service
// is starting. `onPaper` is called when a paper is finished or the job ends, so the page can read the folder again.
export function useParsingJob(onPaper) {
  const [state, setState] = useState(null);
  const last = useRef(null);
  const changed = useRef(onPaper);
  changed.current = onPaper;
  const take = useCallback((next) => {
    const mark = next.job && `${next.job.started_at} ${next.job.done} ${Object.keys(next.job.failed).length} ${next.job.running}`;
    if (last.current !== null && last.current !== mark) changed.current();
    last.current = mark || '';
    setState(next);
  }, []);
  const look = useCallback(() => api.parsingJob().then(take).catch(() => {}), [take]);
  useEffect(() => { look(); }, [look]);
  // the language model starts after MinerU, so it looks until every tier can run
  const waiting = !state || (state.service.configured && state.service.tiers.length < TIERS.length);
  const every = state && state.job && state.job.running ? EVERY : waiting ? WAITING : 0;
  useEffect(() => {
    if (!every) return undefined;
    const timer = setInterval(look, every);
    return () => clearInterval(timer);
  }, [every, look]);
  return { state, look };
}

// The running job, or how the last one ended, with the papers that failed and why.
export function ParsingJobStrip({ job, look, linked = true }) {
  const [error, setError] = useState('');
  const stop = () => api.stopParsing().then(look).catch((e) => setError(e.message));
  const failed = Object.entries(job.failed);
  const part = job.total ? Math.round(((job.done + failed.length) / job.total) * 100) : 0;
  return (
    <section className="pa-job" aria-label="Parsing in progress">
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px 16px', flexWrap: 'wrap' }}>
        {linked ? <a href={parsingHash(job.set, job.name)} style={{ fontWeight: 600 }}>{job.set} · {job.name}</a> : <b>{job.name}</b>}
        <span role="status" style={{ flex: '1 1 240px' }}>{jobText(job)}</span>
        {job.running && <button type="button" className="c-btn" disabled={job.stopping} onClick={stop}>{job.stopping ? 'Stopping…' : 'Stop'}</button>}
      </div>
      {job.running && <div className="pa-bar" role="progressbar" aria-label="Papers done" aria-valuemin={0} aria-valuemax={100} aria-valuenow={part}><span style={{ width: `${part}%` }} /></div>}
      {failed.length > 0 && <ul style={{ margin: 0, paddingLeft: 20 }}>{failed.map(([paper, why]) => <li key={paper}>Paper {paper}: {why}</li>)}</ul>}
      {error && <span role="alert" style={{ color: '#B3261E' }}>{error}</span>}
    </section>
  );
}

// The papers to parse, none chosen at first: each can take minutes (BR-P19). `chosen` is a Set of paper numbers.
function PaperPicker({ papers, chosen, onChange }) {
  const toggle = (paper) => { const next = new Set(chosen); if (!next.delete(paper)) next.add(paper); onChange(next); };
  return (
    <fieldset className="pa-pick">
      <legend>Papers to parse</legend>
      <div className="pa-pick-bar">
        <span role="status" style={{ flex: '1 1 0' }}>{chosen.size} of {papers.length} chosen</span>
        <button type="button" className="c-btn link" disabled={chosen.size === papers.length} onClick={() => onChange(new Set(papers.map((p) => p.paper)))}>Choose all</button>
        <button type="button" className="c-btn link" disabled={!chosen.size} onClick={() => onChange(new Set())}>Clear</button>
      </div>
      <div className="pa-pick-list">
        {papers.map((p) => (
          <label key={p.paper}>
            <input type="checkbox" checked={chosen.has(p.paper)} onChange={() => toggle(p.paper)} />
            <span className="c-mono">{p.paper}.pdf</span><span className="c-ell c-muted" title={p.title || undefined}>{p.title || ''}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

const parseLabel = (busy, n) => (busy ? 'Starting…' : n ? `Parse ${n} ${n === 1 ? 'paper' : 'papers'}` : 'Parse');
const NONE = 'Choose at least one paper.';

// The pending papers of a run made here: which of them to parse now, with the tier of the run.
export function PendingDialog({ run, onClose, onStarted }) {
  const pending = run.papers.filter((p) => p.state === 'missing' && /^\d+$/.test(p.paper));
  const [chosen, setChosen] = useState(new Set(pending.length === 1 ? [pending[0].paper] : []));
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const start = () => {
    if (busy) return;
    if (!chosen.size) { setError(NONE); return; }
    setBusy(true);
    api.startParsing({ set: run.set, name: run.name, papers: [...chosen] }).then(onStarted).catch((e) => { setError(e.message); setBusy(false); });
  };
  return (
    <Dialog id="pp-t" title="Parse pending papers" okLabel={parseLabel(busy, chosen.size)} error={error} onCancel={onClose} onOk={start}
      intro={`They are added to ${run.name} with ${parserOf(run)}. The papers already parsed do not change.`}>
      <PaperPicker papers={pending} chosen={chosen} onChange={(next) => { setChosen(next); setError(''); }} />
    </Dialog>
  );
}

// Asks before deleting a run, and deletes it.
export function DeleteParsingDialog({ run, onClose, onDeleted }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const go = () => {
    if (busy) return;
    setBusy(true);
    api.deleteParsing(run.set, run.name).then(onDeleted).catch((e) => { setError(e.message); setBusy(false); });
  };
  return (
    <Dialog id="pd-t" title={`Delete “${run.name}”?`} okLabel={busy ? 'Deleting…' : 'Delete run'} danger error={error} onCancel={onClose} onOk={go}>
      {deleteText(run).map((line) => <span key={line} style={{ overflowWrap: 'anywhere' }}>{line}</span>)}
    </Dialog>
  );
}

// "New parsing": which papers of a set, and under which name. The run is a new folder of the workspace.
// `services`: {mineru, paddle} of GET /parsing-jobs; the parser starts as the first one that answers.
export function NewParsingDialog({ runs, services, onClose, onStarted }) {
  const [sets, setSets] = useState(null);
  const [set, setSet] = useState('');
  const [name, setName] = useState('');
  const [picked, setPicked] = useState(null);
  const offered = CHOICES.filter(([id]) => services[id]);
  const [parser, setParser] = useState((offered.find(([id]) => services[id].ready) || offered[0])[0]);
  const [, , , tiers] = choiceOf(parser);
  const service = services[parser];
  const settings = useSettings();
  const wanted = parser === 'mineru' && settings ? settings.parsing.tier : null;
  const tier = picked || firstTier(service, wanted, tiers);   // the default follows Settings and what can run, until the expert picks one
  const [papers, setPapers] = useState(null);
  const [chosen, setChosen] = useState(new Set());
  const [typed, setTyped] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const today = new Date().toLocaleDateString('sv-SE');   // YYYY-MM-DD, local
  const pick = (value, key = parser) => { setSet(value); setError(''); if (!typed) setName(newRunName(runs, value, today, key)); };
  const choose = (key) => { setParser(key); setPicked(null); setError(''); if (set) pick(set, key); };
  useEffect(() => {
    api.workspace().then((w) => {
      const found = w.sets.filter((s) => s.pdfs > 0);
      setSets(found);
      if (found.length) pick(found[0].name);
    }).catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    let on = true;   // the answer of a set no longer chosen is dropped
    setPapers(null);
    setChosen(new Set());
    if (set) api.setPapers(set).then((found) => on && setPapers(found)).catch((e) => on && setError(e.message));
    return () => { on = false; };
  }, [set]);
  const start = () => {
    if (busy || !set || !papers) return;
    if (!chosen.size) { setError(NONE); return; }
    setBusy(true);
    api.startParsing({ set, name, parser, tier, papers: [...chosen] }).then(onStarted).catch((e) => { setError(e.message); setBusy(false); });
  };
  const cur = (sets || []).find((s) => s.name === set);
  return (
    <Dialog id="np-t" title="New parsing" okLabel={parseLabel(busy, chosen.size)} error={error} onCancel={onClose} onOk={start}
      intro={`${parserOf(service)} reads the PDFs you choose and saves their text, tables, figures and the box of each line. The others stay pending, and you can parse them later. The PDFs are not changed.`}>
      <label className="c-dlabel">Paper set<select className="c-din" value={set} onChange={(e) => pick(e.target.value)} autoFocus>
        {(sets || []).map((s) => <option key={s.name} value={s.name}>{s.name} · {s.pdfs} {s.pdfs === 1 ? 'PDF' : 'PDFs'}</option>)}
      </select></label>
      {sets && sets.length === 0 && <span className="c-muted">No paper set has PDFs. Upload them in Papers first.</span>}
      {papers && papers.length > 0 && <PaperPicker papers={papers} chosen={chosen} onChange={(next) => { setChosen(next); setError(''); }} />}
      {set && !papers && !error && <span className="c-muted">Looking at the papers…</span>}
      {offered.length > 1 && <label className="c-dlabel">Parser<select className="c-din" value={parser} onChange={(e) => choose(e.target.value)}>
        {offered.map(([id, label]) => <option key={id} value={id} disabled={!services[id].ready}>{label}{services[id].ready ? '' : ' · not available now'}</option>)}
      </select></label>}
      <label className="c-dlabel">Tier<select className="c-din" value={tier} aria-describedby="np-tier" onChange={(e) => { setPicked(e.target.value); setError(''); }}>
        {tiers.map(([id, label]) => <option key={id} value={id} disabled={!service.tiers.includes(id)}>{label}{service.tiers.includes(id) ? '' : ' · not available now'}</option>)}
      </select></label>
      <span id="np-tier" className="c-muted">{(tiers.find(([id]) => id === tier) || tiers[0])[2]}</span>
      <label className="c-dlabel">Name of the run<input className="c-din" value={name} maxLength={80} autoComplete="off" onChange={(e) => { setName(e.target.value); setTyped(true); setError(''); }} /></label>
      {cur && <span className="c-muted" style={{ overflowWrap: 'anywhere' }}>Saved in <span className="c-mono">parsed\{set}\{name.trim()}\</span>. {serviceText(service, parser)}</span>}
    </Dialog>
  );
}
