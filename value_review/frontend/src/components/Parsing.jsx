import React, { useEffect, useState } from 'react';
import { api } from '../lib/api.js';
import { CHOICES, dateOf, parserOf, pathOf, serviceText, servicesOf, statusOf } from '../lib/parsing.js';
import { parsingHash } from '../lib/routes.js';
import AppHeader from './AppHeader.jsx';
import { DeleteParsingDialog, NewParsingDialog, ParsingJobStrip, useParsingJob } from './ParsingJob.jsx';

const COLS = 'minmax(200px, 1.8fr) 110px minmax(150px, 1.2fr) 100px 120px minmax(160px, 1.3fr) 120px';
const TREE = `parsed\\<set>\\<run>\\
  run.json            parser, variant, version, date (optional)
  2\\markdown.md       the text of papers\\<set>\\2.pdf
  2\\middle.json       layout blocks
  2\\images\\
  2\\manifest.json     sha256 of the PDF (optional)
  2\\lines.json        box of each line (optional)`;

// Parsing (canvas Parsing.dc.html, the list): the runs of parsed\ in the workspace, made here by the MinerU service
// (ADR-042) or copied in; opening the tab looks at the folder again.
export default function Parsing() {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [set, setSet] = useState(null);   // null: all sets

  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState(null);
  const reload = () => api.parsingRuns().then(setState).catch((e) => setError(e.message));
  const { state: at, look } = useParsingJob(reload);

  useEffect(() => {
    document.title = 'Parsing · Tensile Data Review';
    reload();
  }, []);

  const runs = state ? state.runs : [];
  const sets = [...new Set(runs.map((r) => r.set))];
  const shown = runs.filter((r) => set === null || r.set === set);

  return (
    <div>
      <AppHeader section="parsing" />
      <main className="c-page">
        <div className="c-head">
          <h1 className="c-h1">Parsing</h1>
          <p className="c-lead wide">A parsing run turns the PDFs of a paper set into text, tables and layout blocks. Check here what each run holds, paper by paper. An extraction can read a run instead of the PDFs: choose it in the extraction’s Setup.</p>
        </div>
        {error && <div className="c-error" role="alert">{error}</div>}
        {!state && !error && <p className="c-note" role="status">Looking at the parsing runs…</p>}
        {state && !state.configured && <div className="c-error" role="status">No workspace is set. See Settings, Workspace.</div>}
        {state && state.configured && <>
          <div className="pa-strip">
            <b>Workspace</b><span className="c-mono" style={{ overflowWrap: 'anywhere' }}>{state.shown_root}</span>
            <span className="c-muted" style={{ flex: '1 1 260px' }}>{at ? CHOICES.filter(([id]) => servicesOf(at)[id] && (id === 'mineru' || servicesOf(at)[id].configured))
              .map(([id]) => serviceText(servicesOf(at)[id], id)).join(' ') : 'Looking for the parser services…'}</span>
            <button type="button" className="c-btn primary" disabled={!at || !Object.values(servicesOf(at)).some((s) => s.ready) || Boolean(at.job && at.job.running)} onClick={() => setAdding(true)}>New parsing</button>
          </div>
          {at && at.job && <ParsingJobStrip job={at.job} look={look} />}
          <section className="c-card" aria-label="Parsing runs">
            <div className="c-toolbar">
              <span style={{ flex: '1 1 0', fontWeight: 600, color: '#071B3F' }}>{shown.length} parsing {shown.length === 1 ? 'run' : 'runs'}</span>
              {sets.length > 1 && <div role="group" aria-label="Paper set" className="c-chips">
                {[null, ...sets].map((s) => <button key={s === null ? '/' : s} type="button" className="c-chip" aria-pressed={set === s} onClick={() => setSet(s)}>{s === null ? 'All sets' : s}</button>)}
              </div>}
            </div>
            <div className="c-scroll"><div style={{ minWidth: 1160 }}>
              <div className="c-grid-head" style={{ gridTemplateColumns: COLS, paddingRight: 120 }}>
                <span>Run</span><span>Paper set</span><span>Parser</span><span>Date</span><span>Papers</span><span>Status</span><span>Used by</span>
              </div>
              {shown.length === 0 && <div className="c-empty">No parsing runs yet. Press New parsing, or copy a run into the workspace as shown below.</div>}
              {shown.map((r) => {
                const status = statusOf(r);
                return (
                  <div key={`${r.set}/${r.name}`} className="pa-run">
                    <button type="button" className="c-row" style={{ gridTemplateColumns: COLS }} onClick={() => { window.location.hash = parsingHash(r.set, r.name); }}>
                      <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                        <span className="c-ell" style={{ fontWeight: 500, color: '#0B3D91' }}>{r.name}</span>
                        <span className="c-ell c-mono" style={{ fontSize: 12, color: '#4A5568' }}>{pathOf(r)}</span>
                      </span>
                      <span className="c-ell">{r.set}</span>
                      <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}><span className="c-ell">{parserOf(r)}</span><span style={{ fontSize: 12, color: '#4A5568' }}>{r.version || 'Unknown version'}</span></span>
                      <span className="c-muted">{dateOf(r)}</span>
                      <span className="c-muted">{r.parsed} of {r.pdfs} PDFs</span>
                      <span className="c-status"><span className="c-dot" aria-hidden="true" style={{ background: status.dot }} />{status.text}</span>
                      <span className="c-muted">{r.used_by.length ? `${r.used_by.length} ${r.used_by.length === 1 ? 'extraction' : 'extractions'}` : 'Not used yet'}</span>
                    </button>
                    <span className="pa-run-end"><button type="button" className="c-btn danger" aria-label={`Delete ${r.name} of ${r.set}`} disabled={Boolean(at && at.job && at.job.running && at.job.set === r.set && at.job.name === r.name)} onClick={() => setDeleting(r)}>Delete</button></span>
                  </div>
                );
              })}
            </div></div>
          </section>
          <section className="pa-add" aria-label="Copy in a run">
            <div style={{ flex: '1 1 320px' }}>
              <h2 style={{ margin: '0 0 6px', fontSize: 16, fontWeight: 600, color: '#071B3F' }}>Copy in a run made elsewhere</h2>
              <span className="c-muted">Copy the MinerU output into a new folder under <b>parsed\&lt;set&gt;\</b>, one subfolder per paper, named by the paper’s number. Open this tab again and the run is listed.</span>
            </div>
            <pre>{TREE}</pre>
          </section>
          {deleting && <DeleteParsingDialog run={deleting} onClose={() => setDeleting(null)} onDeleted={() => { setDeleting(null); look(); reload(); }} />}
          {adding && <NewParsingDialog runs={runs} services={servicesOf(at)} onClose={() => setAdding(false)} onStarted={() => { setAdding(false); look(); reload(); }} />}
        </>}
      </main>
    </div>
  );
}
