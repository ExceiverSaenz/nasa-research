import React, { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api.js';

// The text of a parsed paper: as a page with its images, tables and formulas, or as it is in the file (BR-P06, BR-P15).
export default function ParsedText({ set, run, paper, text, truncated, raw, onRaw }) {
  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <span id="md-l" style={{ fontWeight: 600 }}>markdown.md</span>
        <div role="group" aria-label="Show the text as" className="c-chips">
          <button type="button" className="c-chip" aria-pressed={!raw} onClick={() => onRaw(false)}>Preview</button>
          <button type="button" className="c-chip" aria-pressed={raw} onClick={() => onRaw(true)}>Markdown</button>
        </div>
      </div>
      {raw ? <pre className="pa-md" tabIndex={0} role="region" aria-labelledby="md-l">{text}</pre>
        : <Preview set={set} run={run} paper={paper} text={text} />}
      {truncated && <span className="c-muted" style={{ fontSize: 13 }}>Only the first part is shown. The file in the workspace is complete.</span>}
    </div>
  );
}

function Preview({ set, run, paper, text }) {
  const box = useRef(null);
  const [state, setState] = useState('loading');
  useEffect(() => {
    let on = true;
    Promise.all([import('../lib/markdown.js'), import('dompurify'), import('katex'), import('katex/dist/katex.min.css')]).then(([md, purify, katex]) => {
      if (!on) return;
      box.current.replaceChildren(md.toPreview(text, (name) => api.parsedImageUrl(set, run, paper, name), purify.default, katex.default));
      setState('ready');
    }).catch(() => on && setState('failed'));
    return () => { on = false; };
  }, [set, run, paper, text]);
  return (
    <>
      {state === 'loading' && <p className="c-muted" role="status">Drawing the preview…</p>}
      {state === 'failed' && <p className="c-error" role="alert">The preview could not be drawn. Choose Markdown to read the text.</p>}
      <div ref={box} className="pa-page" tabIndex={0} role="region" aria-labelledby="md-l" hidden={state !== 'ready'} />
    </>
  );
}
