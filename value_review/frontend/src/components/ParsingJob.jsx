import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api.js';
import { TIERS, firstTier, jobText, newRunName, parserOf, serviceText } from '../lib/parsing.js';
import { parsingHash } from '../lib/routes.js';
import { Dialog } from './Dialogs.jsx';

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

// "New parsing": which set and under which name. The run is a new folder of the workspace.
export function NewParsingDialog({ runs, service, onClose, onStarted }) {
  const [sets, setSets] = useState(null);
  const [set, setSet] = useState('');
  const [name, setName] = useState('');
  const [picked, setPicked] = useState(null);
  const tier = picked || firstTier(service);   // the default follows what can run, until the expert picks one
  const [typed, setTyped] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const today = new Date().toLocaleDateString('sv-SE');   // YYYY-MM-DD, local
  const pick = (value) => { setSet(value); setError(''); if (!typed) setName(newRunName(runs, value, today)); };
  useEffect(() => {
    api.workspace().then((w) => {
      const found = w.sets.filter((s) => s.pdfs > 0);
      setSets(found);
      if (found.length) pick(found[0].name);
    }).catch((e) => setError(e.message));
  }, []);
  const start = () => {
    if (busy || !set) return;
    setBusy(true);
    api.startParsing({ set, name, tier }).then(onStarted).catch((e) => { setError(e.message); setBusy(false); });
  };
  const cur = (sets || []).find((s) => s.name === set);
  return (
    <Dialog id="np-t" title="New parsing" okLabel={busy ? 'Starting…' : 'Parse'} error={error} onCancel={onClose} onOk={start}
      intro={`${parserOf(service)} reads every PDF of the set and saves its text, tables, figures and the box of each line. The PDFs are not changed.`}>
      <label className="c-dlabel">Paper set<select className="c-din" value={set} onChange={(e) => pick(e.target.value)} autoFocus>
        {(sets || []).map((s) => <option key={s.name} value={s.name}>{s.name} · {s.pdfs} {s.pdfs === 1 ? 'PDF' : 'PDFs'}</option>)}
      </select></label>
      {sets && sets.length === 0 && <span className="c-muted">No paper set has PDFs. Upload them in Papers first.</span>}
      <label className="c-dlabel">Tier<select className="c-din" value={tier} aria-describedby="np-tier" onChange={(e) => { setPicked(e.target.value); setError(''); }}>
        {TIERS.map(([id, label]) => <option key={id} value={id} disabled={!service.tiers.includes(id)}>{label}{service.tiers.includes(id) ? '' : ' · not available now'}</option>)}
      </select></label>
      <span id="np-tier" className="c-muted">{TIERS.find(([id]) => id === tier)[2]}</span>
      <label className="c-dlabel">Name of the run<input className="c-din" value={name} maxLength={80} autoComplete="off" onChange={(e) => { setName(e.target.value); setTyped(true); setError(''); }} /></label>
      {cur && <span className="c-muted" style={{ overflowWrap: 'anywhere' }}>Saved in <span className="c-mono">parsed\{set}\{name.trim()}\</span>. {serviceText(service)}</span>}
    </Dialog>
  );
}
