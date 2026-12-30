import React, { useEffect, useState } from 'react';
import { api } from '../lib/api.js';
import { STATE, dateOf, noteOf, parserKeyOf, parserOf, pathOf, servicesOf, sizeOf, tableCheckText, textCheckText, confidenceText } from '../lib/parsing.js';
import { parsingHash } from '../lib/routes.js';
import AppHeader from './AppHeader.jsx';
import ParsedText from './ParsedText.jsx';
import { DeleteParsingDialog, ParsingJobStrip, PendingDialog, useParsingJob } from './ParsingJob.jsx';

const COLS = '52px minmax(160px, 1fr) 52px 56px 60px 120px';
const num = (n) => (n === null || n === undefined ? '—' : n);

// One parsing run (canvas Parsing.dc.html, "run"): its papers, and the text of the one picked. Papers
// missing from a run made here can be parsed; one already in the run is never parsed again (BR-P08).
export default function ParsingRun({ set, name }) {
  const [run, setRun] = useState(null);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');
  const [sel, setSel] = useState(null);
  const [dialog, setDialog] = useState(null);   // 'pending' or 'delete'
  const [raw, setRaw] = useState(false);   // the text as it is in the file; kept when another paper is picked

  const reload = () => api.parsingRun(set, name).then(setRun).catch((e) => setError(e.message));
  const { state: at, look } = useParsingJob(reload);
  const job = at && at.job && at.job.set === set && at.job.name === name ? at.job : null;
  const busy = Boolean(at && at.job && at.job.running);
  const own = at && run ? servicesOf(at)[parserKeyOf(run)] : null;   // the service of the run's parser (BR-D07)

  useEffect(() => {
    document.title = `${name} · Parsing · Tensile Data Review`;
    api.parsingRun(set, name).then((r) => {
      setRun(r);
      const first = r.papers.find((p) => p.state === 'stale') || r.papers.find((p) => p.state === 'ok') || r.papers[0];
      setSel(first ? first.paper : null);
    }).catch((e) => setError(e.message));
  }, [set, name]);

  const filters = run ? [['all', 'All', run.papers.length], ['stale', 'Out of date', run.stale], ['missing', 'Pending', run.missing],
    ['incomplete', 'No text file', run.incomplete], ['no_pdf', 'No PDF', run.no_pdf]].filter(([k, , n]) => n || ['all', 'stale', 'missing'].includes(k)) : [];
  const shown = run ? run.papers.filter((p) => filter === 'all' || p.state === filter) : [];
  const cur = run && run.papers.find((p) => p.paper === sel);

  return (
    <div>
      <AppHeader section="parsing" />
      <main className="c-page">
        <div className="c-head">
          <nav aria-label="Breadcrumb" className="c-crumbs"><a href={parsingHash()}>Parsing</a><span aria-hidden="true">›</span><span aria-current="page">{name}</span></nav>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px 16px', flexWrap: 'wrap' }}>
            <h1 className="c-h1" style={{ flex: '1 1 260px', overflowWrap: 'anywhere' }}>{name}</h1>
            {run && <button type="button" className="c-btn danger" disabled={Boolean(job && job.running)} onClick={() => setDialog('delete')}>Delete run</button>}
          </div>
          {run && <p className="c-lead wide">{parserOf(run)} · {run.version || 'unknown version'} · paper set {run.set}{run.created_at ? ` · ${dateOf(run)}` : ''} · <span className="c-mono">{pathOf(run)}</span></p>}
        </div>
        {error && <div className="c-error" role="alert">{error}</div>}
        {!run && !error && <p className="c-note" role="status">Reading the run…</p>}
        {run && <>
          {run.problem && <div className="c-error" role="alert">{run.problem}</div>}
          {job && <ParsingJobStrip job={job} look={look} linked={false} />}
          {run.made_here && run.missing > 0 && !(job && job.running) && <div className="pa-strip">
            <span className="c-muted" style={{ flex: '1 1 260px' }}>{run.missing} {run.missing === 1 ? 'paper is' : 'papers are'} pending.</span>
            <button type="button" className="c-btn primary" disabled={!own || !own.ready || busy} onClick={() => setDialog('pending')}>Choose papers to parse</button>
          </div>}
          <div className="c-tiles">
            {[['Parsed', run.parsed, `of ${run.pdfs} PDFs in the set`],
              ['Out of date', run.stale, run.unverified ? `${run.unverified} cannot be checked: no manifest.json` : 'The PDF changed after parsing'],
              ['Pending', run.missing, 'PDFs not parsed in this run'],
              ['Used by', run.used_by.length, run.used_by.join(', ') || 'No extraction reads it yet']].map(([k, v, n]) => (
              <div key={k} className="c-tile"><span className="k">{k}</span><span className="v">{v}</span><span className="n">{n}</span></div>
            ))}
          </div>
          <div style={{ display: 'flex', gap: 20, alignItems: 'flex-start', flexWrap: 'wrap' }}>
            <section className="c-card" aria-label="Papers" style={{ flex: '1 1 560px', minWidth: 0 }}>
              <div className="c-toolbar"><div role="group" aria-label="Show" className="c-chips">
                {filters.map(([k, label, n]) => <button key={k} type="button" className="c-chip" aria-pressed={filter === k} onClick={() => setFilter(k)}>{label} {n}</button>)}
              </div></div>
              <div className="no-scrollbar" role="region" aria-label="Papers list" tabIndex={0} style={{ overflow: 'auto', maxHeight: 'max(420px, calc(100vh - 240px))' }}><div style={{ minWidth: 600 }}>
                <div className="c-grid-head" style={{ gridTemplateColumns: COLS, gap: 12, position: 'sticky', top: 0, zIndex: 2, background: '#FFFFFF' }}>
                  <span>Paper</span><span>Title</span><span>Pages</span><span>Tables</span><span>Figures</span><span>Status</span>
                </div>
                {shown.length === 0 && <div className="c-empty">No papers here.</div>}
                {shown.map((p) => (
                  <button key={p.paper} type="button" className="c-row" aria-pressed={p.paper === sel} onClick={() => setSel(p.paper)}
                    style={{ gridTemplateColumns: COLS, gap: 12, background: p.paper === sel ? '#E6EEFB' : undefined }}>
                    <span className="c-mono">{p.paper}</span>
                    <span className="c-ell" title={p.title || undefined} style={{ fontWeight: p.paper === sel ? 600 : 400, color: p.title ? undefined : '#4A5568' }}>{p.title || '—'}</span>
                    <span className="c-mono c-muted">{num(p.pages)}</span><span className="c-mono c-muted">{num(p.tables)}</span><span className="c-mono c-muted">{num(p.figures)}</span>
                    <span className="c-status"><span className="c-dot" aria-hidden="true" style={{ background: STATE[p.state].dot }} />{STATE[p.state].text}</span>
                  </button>
                ))}
              </div></div>
            </section>
            {cur && <PaperPanel key={`${cur.paper} ${cur.state}`} run={run} paper={cur} raw={raw} onRaw={setRaw} />}
          </div>
          <p className="c-note">A paper in a run is never parsed again, so what an extraction read stays as it was. To parse a changed PDF, make a new run.</p>
          {dialog === 'pending' && <PendingDialog run={run} onClose={() => setDialog(null)} onStarted={() => { setDialog(null); look(); }} />}
          {dialog === 'delete' && <DeleteParsingDialog run={run} onClose={() => setDialog(null)} onDeleted={() => { window.location.hash = parsingHash(); }} />}
        </>}
      </main>
    </div>
  );
}

function PaperPanel({ run, paper, raw, onRaw }) {
  const [got, setGot] = useState(null);
  const [error, setError] = useState('');
  const here = paper.state !== 'missing';
  useEffect(() => {
    let on = true;   // the answer of a paper no longer shown is dropped
    if (here) api.parsedPaper(run.set, run.name, paper.paper).then((r) => on && setGot(r)).catch((e) => on && setError(e.message));
    return () => { on = false; };
  }, [run.set, run.name, paper.paper, here]);
  const note = noteOf(run, paper, got && got.manifest_sha256);

  return (
    <aside className="c-card" aria-label="Paper" style={{ flex: '1 1 420px', minWidth: 0 }}>
      <div style={{ padding: '16px 20px 12px', borderBottom: '1px solid #E3E8EF' }}>
        <span className="eyebrow" style={{ color: '#4A5568' }}>Paper {paper.paper}</span>
        <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600, color: '#071B3F', overflowWrap: 'anywhere' }}>{paper.title || `${paper.paper}.pdf`}</h2>
      </div>
      <div style={{ padding: '14px 20px 18px', display: 'flex', flexDirection: 'column', gap: 14 }}>
        {note && <div role="status" className={`pa-note${note.warn ? ' warn' : ''}`}>{note.text}</div>}
        {error && <div className="c-error" role="alert">{error}</div>}
        {here && !got && !error && <span className="c-muted">Reading the text…</span>}
        {got && got.table_check && <div role="status" className={`pa-note${got.table_check.marked ? ' warn' : ''}`} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span>{tableCheckText(got.table_check)}</span>
          {got.table_check.marked_cells.length > 0 && <details>
            <summary>Cells to compare with the page</summary>
            <ul style={{ margin: '6px 0 0', paddingLeft: 20, fontSize: 13 }}>
              {got.table_check.marked_cells.map((c) => <li key={`${c.page} ${c.row} ${c.col}`} style={{ overflowWrap: 'anywhere' }}>
                Page {c.page}, row {c.row + 1}, column {c.col + 1}: <span className="c-mono">{c.text || '(empty)'}</span>{c.reason ? <span className="c-muted"> · {c.reason}</span> : null}
              </li>)}
            </ul>
          </details>}
        </div>}
        {got && got.text_check && <div role="status" className={`pa-note${got.text_check.marked ? ' warn' : ''}`} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span>{textCheckText(got.text_check)}</span>
          {got.text_check.marked_blocks.length > 0 && <details>
            <summary>Text blocks to compare with the page, least sure first</summary>
            <ul style={{ margin: '6px 0 0', paddingLeft: 20, fontSize: 13 }}>
              {got.text_check.marked_blocks.map((b, i) => <li key={i} style={{ overflowWrap: 'anywhere' }}>
                Page {b.page}, {b.type || 'block'}{b.reason ? <span className="c-muted"> · {b.reason}</span> : null}{b.confidence !== null ? <span className="c-muted"> · {confidenceText(b.confidence)}</span> : null}
              </li>)}
            </ul>
          </details>}
        </div>}
        {got && got.markdown !== null && <ParsedText set={run.set} run={run.name} paper={paper.paper} text={got.markdown} truncated={got.truncated} raw={raw} onRaw={onRaw} />}
        {got && <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span style={{ fontWeight: 600 }}>Files</span>
          {got.files.map((f) => (
            <div key={f.name} style={{ display: 'flex', gap: 8, fontSize: 13 }}>
              <span className="c-mono" style={{ flex: '1 1 0', minWidth: 0, overflowWrap: 'anywhere' }}>{f.name}{f.name.endsWith('\\') ? ` · ${f.files} files` : ''}</span><span className="c-muted">{sizeOf(f.bytes)}</span>
            </div>
          ))}
          {got.pdf_sha256 && <span className="c-muted" style={{ fontSize: 13, overflowWrap: 'anywhere' }}>sha256 of the PDF: <span className="c-mono">{got.pdf_sha256}</span></span>}
        </div>}
      </div>
    </aside>
  );
}
