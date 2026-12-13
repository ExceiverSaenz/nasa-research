import React, { useEffect, useRef, useState } from 'react';
import AppHeader from './AppHeader.jsx';
import WorkspaceTab from './WorkspaceTab.jsx';
import { loadSettings, refreshProfile } from './useProfile.js';
import { api } from '../lib/api.js';
import { initialsOf } from '../lib/prefs.js';
import { TIERS } from '../lib/parsing.js';
import { settingsHash } from '../lib/routes.js';
import { KINDS, PROVIDERS } from '../data/sampleSettings.js';

const TABS = [['profile', 'Profile'], ['workspace', 'Workspace'], ['models', 'Models and API keys'], ['system-prompt', 'System prompt'],
  ['extraction', 'Extraction'], ['review', 'Review and export']];
const RANGES = { par: [1, 10, 'Between 1 and 10.'], retries: [0, 5, 'Between 0 and 5.'], timeout: [1, 60, 'Between 1 and 60 minutes.'], parseMin: [1, 600, 'Between 1 and 600 minutes.'],
  warn: [0, 100000, 'A number of dollars, 0 or more.'], vSchema: [1, 200, 'Between 1 and 200.'], vPaper: [1, 200, 'Between 1 and 200.'], vRule: [1, 200, 'Between 1 and 200.'] };
const HINTS = { par: 'More papers at once is faster but can hit the provider’s rate limits.', retries: 'Each retry is paid like a new attempt.',
  timeout: 'A paper that takes longer is marked as failed.', warn: 'Shown before you launch a run. Use 0 to never warn.',
  parseMin: 'A long book without a GPU can need an hour. A paper that takes longer is marked as failed.',
  vSchema: 'Kept for each schema: view, compare and restore.', vPaper: 'Each submit in Review saves a version.', vRule: 'Each saved rule in Normalize is a version of its feature.' };
const SYS_KIND = { ext: 'extraction', norm: 'normalization' };   // the service's names (OP-T02)
const dateOf = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

// Lists of short texts, one per line in their box (BR-T08).
const LISTS = { reject: ['reject_reasons', 120], unsure: ['unsure_reasons', 120], norm: ['normalize_reasons', 120], units: ['schema_units', 40] };
const linesOf = (text) => [...new Set(text.split('\n').map((x) => x.trim()).filter(Boolean))];

const USERNAME = /^[a-z0-9._-]{1,40}$/;
const fromSettings = (s) => ({
  user: s.username, display: s.reviewer_name, initials: s.initials || initialsOf(s.reviewer_name), 
  par: String(s.extraction.parallel), retries: String(s.extraction.retries), timeout: String(s.extraction.minutes), warn: String(s.extraction.warn_usd),
  tier: s.parsing.tier, parseMin: String(s.parsing.minutes), ...Object.fromEntries(Object.entries(LISTS).map(([k, [name]]) => [k, s[name].join('\n')])),
  autosave: String(s.autosave_seconds), delim: s.csv_delimiter, enc: s.csv_encoding,
  vSchema: String(s.keep_schema_versions), vPaper: String(s.keep_versions), vRule: String(s.keep_rule_versions),
});

// The Settings page (canvas Settings.dc.html, ADR-017): six tabs, each with its own Save. Profile, Extraction and
// Review and export are stored by the service (ADR-018, 42-settings-interface-contract.md); each Save sends only its
// tab's fields. The System prompts and their versions too (ADR-019); API keys and models (ADR-020 to ADR-022): a key is
// tested by the service before it is saved and only its last 4 characters come back. The workspace is read from the service (ADR-023).
export default function SettingsPage({ tab = 'profile' }) {
  const [server, setServer] = useState(null);
  const [f, setF] = useState(null);
  const [saved, setSaved] = useState(null);
  const [toast, setToast] = useState('');
  const [error, setError] = useState('');
  // API keys and models (service)
  const [keys, setKeys] = useState(null);       // [{id, provider, name, last4, url, monthly_limit_usd, spent_usd, default, tested_at}]
  const [models, setModels] = useState(null);   // [{id, provider, name, note, usd_per_paper, available, enabled, default, source}]
  const [add, setAdd] = useState(null);         // the key form: {provider, keyId, name, key, url, cap}
  const [addErr, setAddErr] = useState('');
  const [confirm, setConfirm] = useState('');
  const [keyBusy, setKeyBusy] = useState(false);
  const [newModel, setNewModel] = useState('');
  const [price, setPrice] = useState(null);     // the price form: {id, input, output}
  const modelSaves = useRef({ last: 0, queue: Promise.resolve() });   // ticks are saved one after another
  const loadKeys = () => Promise.all([api.keys(), api.models()]).then(([k, m]) => { setKeys(k); setModels(m.models); });
  // System prompts (service)
  const [sys, setSys] = useState({ ext: null, norm: null });          // {cur, versions} of each kind
  const [sysKind, setSysKind] = useState('ext');
  const [sysTexts, setSysTexts] = useState({ ext: '', norm: '' });    // the text being edited
  const [sysView, setSysView] = useState(null);                       // {n, text} shown read only
  const [sysBusy, setSysBusy] = useState(false);
  const loadSys = (k, keepText = false) => Promise.all([api.systemPrompt(SYS_KIND[k]), api.systemPromptVersions(SYS_KIND[k])]).then(([cur, list]) => {
    setSys((x) => ({ ...x, [k]: { cur, versions: list.versions } }));
    if (!keepText) setSysTexts((x) => ({ ...x, [k]: cur.text || '' }));
    return cur;
  });

  useEffect(() => {
    document.title = 'Settings · Tensile Data Review';
    loadSettings().then((s) => s || api.settings()).then((s) => { const v = fromSettings(s); setServer(s); setF(v); setSaved(v); }).catch((e) => setError(e.message));
    Promise.all(['ext', 'norm'].map((k) => loadSys(k))).catch((e) => setError(e.message));
    loadKeys().catch((e) => setError(e.message));
  }, []);
  const pick = (t) => { setToast(''); window.location.hash = settingsHash(t); };
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));

  if (!f) {
    return (<div><AppHeader section="settings" /><main className="st-page">
      <h1 className="c-h1">Settings</h1>{error ? <div className="c-error" role="alert">{error}</div> : <p className="c-note">Loading the settings…</p>}</main></div>);
  }

  // numeric fields: the hint, or the range when the value is out of it
  const bad = {}, msg = {};
  Object.keys(RANGES).forEach((k) => {
    const [lo, hi, text] = RANGES[k], v = f[k], n = Number(v);
    const ok = String(v).trim() !== '' && !Number.isNaN(n) && n >= lo && n <= hi && (k === 'warn' || Number.isInteger(n));
    bad[k] = !ok; msg[k] = ok ? HINTS[k] : text;
  });
  Object.entries(LISTS).forEach(([k, [, longest]]) => {
    const lines = linesOf(f[k]);
    msg[k] = lines.length > 20 ? 'At most 20.' : lines.some((x) => x.length > longest) ? `At most ${longest} characters each.` : '';
    bad[k] = !!msg[k];
  });
  const dirty = (ks) => ks.some((k) => f[k] !== saved[k]);
  const off = (ks, extra = false) => !dirty(ks) || ks.some((k) => bad[k]) || extra;

  const putServer = async (patch) => {   // fields left out keep their value on the service (BR-T02)
    const s = await api.saveSettings(patch);
    setServer(s);
    refreshProfile();
    return s;
  };
  const run = async (fn) => { setError(''); try { await fn(); } catch (e) { setError(e.message); } };

  const profileKeys = ['user', 'display', 'initials'];
  const userBad = !USERNAME.test(f.user.trim());
  const profileBad = userBad || !f.display.trim() || !/^[A-Za-z]{1,3}$/.test(f.initials.trim());
  const saveProfile = () => run(async () => {
    await putServer({ reviewer_name: f.display.trim(), username: f.user.trim(), initials: f.initials.trim().toUpperCase() });
    setSaved((x) => ({ ...x, user: f.user.trim(), display: f.display.trim(), initials: f.initials.trim() }));
    setToast(`Profile saved. New versions are marked as modified by “${f.display.trim()}”.`);
  });
  const reviewKeys = ['autosave', 'delim', 'enc', 'vSchema', 'vPaper', 'vRule', ...Object.keys(LISTS)];
  const saveReview = () => run(async () => {
    await putServer({ autosave_seconds: Number(f.autosave), csv_delimiter: f.delim, csv_encoding: f.enc,
      keep_schema_versions: Number(f.vSchema), keep_versions: Number(f.vPaper), keep_rule_versions: Number(f.vRule),
      ...Object.fromEntries(Object.entries(LISTS).map(([k, [name]]) => [name, linesOf(f[k])])) });
    const tidy = Object.fromEntries(Object.keys(LISTS).map((k) => [k, linesOf(f[k]).join('\n')]));   // as they were saved
    setF((x) => ({ ...x, ...tidy }));
    setSaved((x) => ({ ...x, ...Object.fromEntries(reviewKeys.map((k) => [k, f[k]])), ...tidy }));
    setToast('Saved. Review and the downloads use these settings.');
  });
  const extKeys = ['par', 'retries', 'timeout', 'warn', 'tier', 'parseMin'];
  const saveExtraction = () => run(async () => {
    await putServer({ extraction: { parallel: Number(f.par), retries: Number(f.retries), minutes: Number(f.timeout), warn_usd: Number(f.warn) },
      parsing: { tier: f.tier, minutes: Number(f.parseMin) } });
    setSaved((x) => ({ ...x, ...Object.fromEntries(extKeys.map((k) => [k, f[k]])) }));
    setToast('Saved. They apply to the next run you launch and the next papers you parse.');
  });
  const low = (k) => Number(f[k]) < Number(saved[k]) && !bad[k];

  const numField = (k, id, label, attrs) => (
    <div className="st-field" style={{ maxWidth: 280 }}>
      <label htmlFor={id} style={{ fontWeight: 600 }}>{label}</label>
      <input id={id} type="number" {...attrs} value={f[k]} onChange={(e) => set(k, e.target.value)} aria-invalid={bad[k]} aria-describedby={`${id}-h`}
        className="st-input" style={bad[k] ? { borderColor: '#B42318' } : undefined} />
      <span id={`${id}-h`} style={{ fontSize: 13, color: bad[k] ? '#B42318' : '#4A5568' }}>{msg[k]}</span>
    </div>
  );
  const listField = (k, id, label) => (
    <div className="st-field">
      <label htmlFor={id} style={{ fontWeight: 600 }}>{label}</label>
      <textarea id={id} rows={Math.min(8, Math.max(3, f[k].split('\n').length))} className="st-textarea" value={f[k]} onChange={(e) => set(k, e.target.value)}
        aria-invalid={bad[k]} aria-describedby={bad[k] ? `${id}-h` : undefined} style={bad[k] ? { borderColor: '#B42318' } : undefined} />
      {bad[k] && <span id={`${id}-h`} style={{ fontSize: 13, color: '#B42318' }}>{msg[k]}</span>}
    </div>
  );
  const saveBtn = (disabled, onClick, label = 'Save') => <button type="button" className="st-save" disabled={disabled} onClick={onClick}>{label}</button>;

  // keys and models (service, OP-K01 to OP-K06)
  const keysOf = (prov) => (keys || []).filter((k) => k.provider === prov);
  const hasKey = (prov) => keysOf(prov).length > 0;
  const testedText = (iso) => (Date.now() - new Date(iso).getTime() < 60000 ? 'Tested just now' : `Tested ${dateOf(iso)}`);
  const keyCall = (call, done) => {
    setKeyBusy(true); setError(''); setToast('');
    return call().then((v) => loadKeys().then(() => done(v))).catch((e) => setError(e.message)).finally(() => setKeyBusy(false));
  };
  const saveKey = () => {
    const a = add, pv = PROVIDERS.find((p) => p.id === a.provider), cap = Number(a.cap);
    const body = { name: a.name.trim(), monthly_limit_usd: a.cap.trim() !== '' && cap > 0 ? cap : null,
      ...(a.key.trim() ? { key: a.key.trim() } : {}), ...(a.provider === 'server' ? { url: a.url.trim() } : {}) };
    setKeyBusy(true); setAddErr(''); setToast('');
    (a.keyId ? api.editKey(a.keyId, body) : api.addKey({ provider: a.provider, ...body }))
      .then((k) => loadKeys().then(() => {
        setAdd(null);
        setToast(a.provider === 'server' && !k.models_found ? 'Server key saved and tested. It listed no models: add one by its name below.' : `${pv.name} key saved and tested. Tick its models below to use them.`);
      }))
      .catch((e) => setAddErr(e.message))
      .finally(() => setKeyBusy(false));
  };
  const removeKey = (k) => {
    const still = keysOf(k.provider).length > 1;
    keyCall(() => api.removeKey(k.id), () => { setConfirm(''); setToast(still ? 'Key removed.' : 'Key removed. Its models are no longer available in Extraction.'); });
  };
  const enabledIds = () => (models || []).filter((m) => m.enabled).map((m) => m.id);
  const defaultId = () => { const d = (models || []).find((m) => m.default); return d ? d.id : null; };
  const manualNames = () => (models || []).filter((m) => m.source === 'manual').map((m) => m.id.slice('server:'.length));
  const putModels = (enabled, def, manual, done) => {
    setError(''); setToast('');
    setModels((ms) => ms.map((m) => ({ ...m, enabled: enabled.includes(m.id), default: m.id === def })));   // shown at once
    const saves = modelSaves.current, n = ++saves.last;
    saves.queue = saves.queue.then(() => api.saveModels({ enabled, default: def, ...(manual ? { manual } : {}) }))
      // only the newest answer is shown: an older one would undo a tick made while it was on its way
      .then((r) => { if (n === saves.last) setModels(r.models); if (done) done(); })
      .catch((e) => { setError(e.message); if (n === saves.last) return loadKeys(); return null; })
      .catch((e) => setError(e.message));
  };
  const toggleModel = (id) => {
    const on = enabledIds(), was = on.includes(id), en = was ? on.filter((x) => x !== id) : on.concat([id]);
    let d = defaultId();
    if (was && d === id) d = en[0] || null;
    if (!was && !d) d = id;
    putModels(en, d);
  };
  const savePrice = (id, value) => {
    setError(''); setToast('');
    // after the ticks on their way, so that no older answer is shown over this one
    const saves = modelSaves.current, n = ++saves.last;
    saves.queue = saves.queue.then(() => api.saveModelPrice(id, value)).then((r) => {
      if (n === saves.last) setModels(r.models);
      setPrice(null);
      setToast(value ? 'Price saved. Estimates, the spending of the key and its monthly limit use it from now on.' : 'Price removed.');
    }).catch((e) => setError(e.message));
  };
  const priceOk = (v) => String(v).trim() !== '' && Number(v) >= 0 && Number(v) <= 100000;
  const addModel = () => {
    const n = newModel.trim(), id = `server:${n}`;
    putModels(enabledIds().concat([id]), defaultId() || id, manualNames().concat([n]), () => { setNewModel(''); setToast('Model added.'); });
  };
  // System prompts (service, OP-T02): a save or a restore is a new version; a stale one is refused (409)
  const sysData = sys[sysKind], sysCur = sysData && sysData.cur, sysList = sysData ? sysData.versions : [];
  const sysTxt = sysTexts[sysKind], sysDirty = !!sysCur && sysTxt !== sysCur.text, sysOff = !sysDirty || !sysTxt.trim() || sysBusy;
  const sysCall = (k, call, done) => {
    setSysBusy(true); setError(''); setToast('');
    call().then((v) => loadSys(k).then(() => done(v)))
      .catch((e) => {
        if (e.code === 'version_conflict') {
          loadSys(k, true);
          setError(`Someone else saved this System prompt as v${e.details.current}. Your text is still here: save again to make it v${e.details.current + 1}.`);
        } else setError(e.message);
      })
      .finally(() => setSysBusy(false));
  };
  const saveSys = () => { const k = sysKind; sysCall(k, () => api.saveSystemPrompt(SYS_KIND[k], sysCur.n, sysTxt), (v) =>
    setToast(`${KINDS[k].label} system prompt saved as v${v.n}. ${k === 'ext' ? 'Prompts written from now on use it; runs already made keep the version they used.' : 'The next normalization uses it; results already made keep the version they used.'}`)); };
  const restoreSys = (num) => { const k = sysKind; sysCall(k, () => api.restoreSystemPrompt(SYS_KIND[k], num, sysCur.n), (v) => {
    setSysView(null); setToast(`v${num} restored as v${v.n}.`);
  }); };
  const viewSys = (num) => api.systemPromptVersion(SYS_KIND[sysKind], num).then((v) => setSysView({ n: v.n, text: v.text })).catch((e) => setError(e.message));
  const viewV = sysView;

  return (
    <div>
      <AppHeader section="settings" />
      <main className="st-page">
        <div className="c-head">
          <h1 className="c-h1" style={{ lineHeight: 1.25 }}>Settings</h1>
          <p className="c-lead" style={{ maxWidth: 'none' }}>Your profile, where the tool works, which models and System prompt Extraction uses, and how Review and export behave.</p>
        </div>
        {toast && (
          <div role="status" className="st-toast"><span style={{ flex: '1 1 0' }}>{toast}</span>
            <button type="button" onClick={() => setToast('')} className="st-toast-x">Close</button></div>
        )}
        {error && <div className="c-error" role="alert">{error}</div>}
        <div role="tablist" aria-label="Settings sections" className="st-tabs">
          {TABS.map(([k, label]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className="st-tab" onClick={() => pick(k)}>{label}</button>)}
        </div>

        {tab === 'profile' && (
          <section aria-label="Profile" className="st-card st-pad" style={{ maxWidth: 640 }}>
            <div><h2 className="st-h2">Profile</h2><span className="st-muted">Who you are in this tool. Your name is saved as “Modified by” on every version you submit.</span></div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
              <span aria-hidden="true" className="st-avatar">{(f.initials || initialsOf(f.display)).toUpperCase()}</span>
              <span style={{ display: 'flex', flexDirection: 'column' }}><span style={{ fontWeight: 600 }}>{f.display}</span><span className="st-muted">{f.user}</span></span>
            </div>
            <div className="st-field"><label htmlFor="pu" style={{ fontWeight: 600 }}>Username</label>
              <input id="pu" className="st-input" value={f.user} maxLength={40} onChange={(e) => set('user', e.target.value)} aria-invalid={userBad}
                aria-describedby={userBad ? 'pu-h' : undefined} style={userBad ? { borderColor: '#B42318' } : undefined} />
              {userBad && <span id="pu-h" style={{ fontSize: 13, color: '#B42318' }}>Lower-case letters, digits, dots, dashes and underscores.</span>}</div>
            <div className="st-field"><label htmlFor="pd" style={{ fontWeight: 600 }}>Display name</label>
              <input id="pd" className="st-input" value={f.display} maxLength={80} onChange={(e) => {
                const nd = e.target.value;
                const auto = initialsOf(f.display) === f.initials.toUpperCase();
                setF((x) => ({ ...x, display: nd, initials: auto ? initialsOf(nd).replace('?', '') : x.initials }));
              }} /></div>
            <div className="st-field" style={{ maxWidth: 160 }}><label htmlFor="pi" style={{ fontWeight: 600 }}>Initials</label>
              <input id="pi" className="st-input" value={f.initials} maxLength={3} style={{ textTransform: 'uppercase' }} aria-describedby="pi-h"
                onChange={(e) => set('initials', e.target.value.toUpperCase().slice(0, 3))} />
              <span id="pi-h" style={{ fontSize: 13, color: '#4A5568' }}>Up to 3 letters, shown in the avatar.</span></div>
            <div>{saveBtn(off(profileKeys, profileBad), saveProfile)}</div>
          </section>
        )}

        {tab === 'workspace' && <WorkspaceTab pairs={server.sources} />}

        {tab === 'models' && <>
          <section aria-label="API keys" className="st-card">
            <div className="st-pad" style={{ borderBottom: '1px solid #E3E8EF', display: 'block' }}>
              <h2 className="st-h2">API keys</h2>
              <span className="st-muted">A key lets Extraction call a provider’s models. Keys are stored only on this computer and are never shown again after saving. A provider can have several keys; one is the default.</span>
            </div>
            {!keys && <p className="c-note" style={{ padding: '16px 24px' }}>Loading the keys…</p>}
            {keys && PROVIDERS.map((p) => {
              const a = add && add.provider === p.id ? add : null;
              const ks = keysOf(p.id);
              const needUrl = p.id === 'server';
              const keyOk = a && (a.keyId ? a.key.trim() === '' || a.key.trim().length >= 8 : a.key.trim().length >= 8);
              const urlOk = !needUrl || (a && /^https?:\/\/\S+/.test(a.url.trim()));
              const urlMsg = a && needUrl && a.url.trim() && !urlOk ? 'The URL must start with http:// or https://.' : '';
              const setA = (k, v) => setAdd((x) => ({ ...x, [k]: v }));
              return (
                <div key={p.id} style={{ padding: '16px 24px', borderBottom: '1px solid #E3E8EF', display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                    <div style={{ flex: '1 1 240px', minWidth: 0, display: 'flex', flexDirection: 'column' }}>
                      <span style={{ fontWeight: 600, fontSize: 16, color: '#071B3F' }}>{p.name}</span><span style={{ fontSize: 13, color: '#4A5568' }}>{p.hint}</span></div>
                    {!a && <button type="button" className="st-outline" onClick={() => { setAddErr(''); setAdd({ provider: p.id, keyId: '', name: '', key: '', url: '', cap: '' }); }}>{ks.length ? 'Add another key' : 'Add key'}</button>}
                  </div>
                  {ks.map((k) => {
                    const pct = k.monthly_limit_usd ? Math.min(100, Math.round((k.spent_usd / k.monthly_limit_usd) * 100)) : 0;
                    return (
                      <div key={k.id} role="group" aria-label={k.name} style={{ border: '1px solid #E3E8EF', borderRadius: 6, padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 8 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                          <div style={{ flex: '1 1 220px', minWidth: 0, display: 'flex', flexDirection: 'column' }}>
                            <span style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600 }}>{k.name}{k.default && <span className="st-tag">Default</span>}</span>
                            <span className="c-mono c-ell" style={{ fontSize: 13, color: '#4A5568' }}>Key ending in {k.last4}{k.url ? ` · ${k.url}` : ''}</span>
                          </div>
                          <span style={{ display: 'flex', alignItems: 'center', gap: 6, color: '#17703A' }}><span aria-hidden="true" className="c-dot" style={{ background: '#17703A' }} />Connected</span>
                          {confirm !== k.id ? <>
                            {!k.default && <button type="button" className="st-linkbtn" disabled={keyBusy} onClick={() => keyCall(() => api.editKey(k.id, { default: true }), () => setToast(`“${k.name}” is now the default ${p.name} key.`))}>Make default</button>}
                            <button type="button" className="st-plain" disabled={keyBusy} onClick={() => keyCall(() => api.testKey(k.id), () => setToast(`“${k.name}” works.`))}>Test</button>
                            <button type="button" className="st-plain" onClick={() => { setAddErr(''); setAdd({ provider: p.id, keyId: k.id, name: k.name, key: '', url: k.url || '', cap: k.monthly_limit_usd ? String(k.monthly_limit_usd) : '' }); }}>Edit</button>
                            <button type="button" className="st-plain" style={{ color: '#B42318' }} onClick={() => setConfirm(k.id)}>Remove</button>
                          </> : <>
                            <span style={{ color: '#B42318' }}>Remove this key?</span>
                            <button type="button" className="st-plain" disabled={keyBusy} style={{ background: '#B42318', borderColor: '#B42318', color: '#FFFFFF', fontWeight: 600 }} onClick={() => removeKey(k)}>Remove</button>
                            <button type="button" className="st-plain" onClick={() => setConfirm('')}>Keep</button>
                          </>}
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                          <span style={{ fontSize: 13, color: '#3B4557' }}>{k.monthly_limit_usd ? `$${k.spent_usd.toFixed(2)} of $${k.monthly_limit_usd} this month` : `$${k.spent_usd.toFixed(2)} this month · no limit`} · counted from the first run</span>
                          {!!k.monthly_limit_usd && <span aria-hidden="true" style={{ flex: '0 1 160px', width: 160, height: 6, borderRadius: 3, background: '#E3E8EF', overflow: 'hidden' }}><span style={{ display: 'block', height: 6, width: `${pct}%`, background: pct >= 80 ? '#B7791F' : '#0B3D91' }} /></span>}
                          <span style={{ fontSize: 13, color: '#4A5568' }}>{testedText(k.tested_at)}</span>
                        </div>
                      </div>
                    );
                  })}
                  {a && (
                    <div style={{ border: '1px solid #0B3D91', borderRadius: 6, background: '#F2F6FC', padding: 14, display: 'flex', flexDirection: 'column', gap: 12 }}>
                      <span style={{ fontWeight: 600, color: '#071B3F' }}>{a.keyId ? 'Edit the key' : `New ${p.name} key`}</span>
                      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                        <div className="st-field" style={{ flex: '1 1 200px', minWidth: 0, gap: 4 }}><label htmlFor={`kn-${p.id}`} className="st-small">Name</label>
                          <input id={`kn-${p.id}`} className="st-input" maxLength={80} value={a.name} onChange={(e) => setA('name', e.target.value)} placeholder="For example: Lab account" /></div>
                        {needUrl && <div className="st-field" style={{ flex: '2 1 260px', minWidth: 0, gap: 4 }}><label htmlFor={`ku-${p.id}`} className="st-small">Server URL</label>
                          <input id={`ku-${p.id}`} className="st-input c-mono" value={a.url} onChange={(e) => setA('url', e.target.value)} placeholder="https://" /></div>}
                      </div>
                      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                        <div className="st-field" style={{ flex: '2 1 280px', minWidth: 0, gap: 4 }}><label htmlFor={`kk-${p.id}`} className="st-small">Key</label>
                          <input id={`kk-${p.id}`} type="password" autoComplete="off" className="st-input c-mono" value={a.key} onChange={(e) => setA('key', e.target.value)} placeholder={a.keyId ? 'Leave empty to keep the current key' : 'Paste the key'} /></div>
                        <div className="st-field" style={{ flex: '1 1 160px', minWidth: 0, gap: 4 }}><label htmlFor={`kc-${p.id}`} className="st-small">Monthly limit ($, optional)</label>
                          <input id={`kc-${p.id}`} type="number" min="0" className="st-input" value={a.cap} onChange={(e) => setA('cap', e.target.value)} placeholder="No limit" /></div>
                      </div>
                      <span style={{ fontSize: 13, color: '#4A5568' }}>When the key reaches its limit, runs that use it are blocked until next month or until you raise it.</span>
                      {urlMsg && <span style={{ fontSize: 13, color: '#B42318' }}>{urlMsg}</span>}
                      {addErr && <span role="alert" style={{ fontSize: 13, color: '#B42318' }}>{addErr}</span>}
                      <div style={{ display: 'flex', gap: 8 }}>
                        {saveBtn(!(keyOk && urlOk) || keyBusy, saveKey, keyBusy ? 'Testing…' : 'Save and test')}
                        <button type="button" className="st-plain" style={{ height: 44 }} onClick={() => setAdd(null)}>Cancel</button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </section>
          <section aria-label="Models" className="st-card">
            <div className="st-pad" style={{ borderBottom: '1px solid #E3E8EF', display: 'block' }}>
              <h2 className="st-h2">Models for Extraction</h2>
              <span className="st-muted">The models you tick are the ones a run can choose in its Setup. A model needs a working key from its provider. The default is what a new run starts with.</span>
            </div>
            <div className="st-mgrid st-mhead"><span>Use</span><span>Model</span><span>Provider</span><span>Price per million tokens</span><span>About per paper</span><span>Default</span></div>
            {(models || []).map((m) => {
              const pn = PROVIDERS.find((p) => p.id === m.provider).name;
              const why = hasKey(m.provider) ? `${m.note} · not listed by your ${pn} key` : `${m.note} · needs a ${pn} key`;
              return (
                <div key={m.id} style={{ borderBottom: '1px solid #EEF1F5', opacity: m.available ? 1 : 0.55 }}>
                <div className="st-mgrid" style={{ minHeight: 52, alignItems: 'center' }}>
                  <input type="checkbox" aria-label={`Use ${m.name}`} checked={m.enabled} disabled={!m.available} onChange={() => toggleModel(m.id)} style={{ width: 18, height: 18, accentColor: '#0B3D91' }} />
                  <span style={{ display: 'flex', flexDirection: 'column' }}><span style={{ fontWeight: 500 }}>{m.name}</span><span style={{ fontSize: 12, color: '#4A5568' }}>{m.available ? m.note : why}</span></span>
                  <span>{pn}</span>
                  <span style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0 8px' }}>
                    {m.usd_per_mtok && <span style={{ display: 'flex', flexDirection: 'column' }}><span className="c-mono">${m.usd_per_mtok.input} in · ${m.usd_per_mtok.output} out</span>
                      {m.price_source === 'settings' && <span style={{ fontSize: 12, color: '#4A5568' }}>Typed here</span>}</span>}
                    <button type="button" className="st-linkbtn" aria-label={`${m.usd_per_mtok ? 'Change' : 'Set'} the price of ${m.name}`} aria-expanded={!!price && price.id === m.id}
                      onClick={() => setPrice(price && price.id === m.id ? null : { id: m.id, input: m.usd_per_mtok ? String(m.usd_per_mtok.input) : '', output: m.usd_per_mtok ? String(m.usd_per_mtok.output) : '' })}>{m.usd_per_mtok ? 'Change' : 'Set price'}</button>
                  </span>
                  <span className="c-mono">{m.usd_per_paper == null ? '—' : `$${m.usd_per_paper.toFixed(2)}`}</span>
                  <span><input type="radio" name="dm" aria-label={`Default model ${m.name}`} checked={m.default} disabled={!m.enabled} onChange={() => putModels(enabledIds(), m.id)} style={{ width: 18, height: 18, accentColor: '#0B3D91' }} /></span>
                </div>
                {price && price.id === m.id && (
                  <form role="group" aria-label={`Price of ${m.name}`} style={{ margin: '0 24px 14px', border: '1px solid #0B3D91', borderRadius: 6, background: '#F2F6FC', padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}
                    onSubmit={(e) => { e.preventDefault(); if (priceOk(price.input) && priceOk(price.output)) savePrice(m.id, { input: Number(price.input), output: Number(price.output) }); }}>
                    <span className="st-muted">Dollars per million tokens, as on the provider’s price page. What was already spent is not counted again.</span>
                    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
                      {[['input', 'Input ($)'], ['output', 'Output ($)']].map(([k, label]) => (
                        <div key={k} className="st-field" style={{ flex: '0 1 140px', minWidth: 0, gap: 4 }}><label htmlFor={`mp-${k}`} className="st-small">{label}</label>
                          <input id={`mp-${k}`} type="number" min="0" max="100000" step="any" autoFocus={k === 'input'} className="st-input" value={price[k]} onChange={(e) => setPrice({ ...price, [k]: e.target.value })} /></div>
                      ))}
                      <button type="submit" className="st-save" disabled={!priceOk(price.input) || !priceOk(price.output)}>Save price</button>
                      {m.price_source === 'settings' && <button type="button" className="st-plain" style={{ height: 44 }} onClick={() => savePrice(m.id, null)}>{m.catalog_price ? `Back to $${m.catalog_price.input} in · $${m.catalog_price.output} out` : 'Remove price'}</button>}
                      <button type="button" className="st-plain" style={{ height: 44 }} onClick={() => setPrice(null)}>Cancel</button>
                    </div>
                  </form>
                )}
                </div>
              );
            })}
            {hasKey('server') && (
              <div style={{ padding: '14px 24px', borderBottom: '1px solid #EEF1F5', display: 'flex', flexDirection: 'column', gap: 8 }}>
                <span className="st-muted">Own server: the models it lists are read when you test the key. If it lists none, add the model by its name.</span>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <label htmlFor="nm" className="sr-only">Model name</label>
                  <input id="nm" className="st-input c-mono" maxLength={200} style={{ flex: '1 1 260px', minWidth: 0 }} value={newModel} onChange={(e) => setNewModel(e.target.value)} placeholder="Model name, as the server expects it" />
                  <button type="button" className="st-outline" style={{ height: 44 }} disabled={!newModel.trim()} onClick={addModel}>Add model</button>
                </div>
              </div>
            )}
            {(hasKey('openai') || hasKey('google')) && <div style={{ padding: '12px 24px', fontSize: 13, color: '#4A5568' }}>The models of OpenAI and Google appear in this list too, read from the account when its key is tested.</div>}
            <div style={{ padding: '12px 24px', fontSize: 13, color: '#4A5568' }}>The cost per paper is an estimate from the pages of a typical paper. Without a price there is no estimate, and the monthly limit of a key cannot count what that model spends.</div>
          </section>
        </>}

        {tab === 'system-prompt' && (
          <section aria-label="System prompts" className="st-card" style={{ maxWidth: 860 }}>
            <div className="st-pad" style={{ borderBottom: '1px solid #E3E8EF', gap: 14 }}>
              <div><h2 className="st-h2">System prompts</h2><span className="st-muted">One general prompt for each task, shared by every run. Anyone can edit them; every save is a new version.</span></div>
              <div role="group" aria-label="Task" style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {['ext', 'norm'].map((k) => <button key={k} type="button" className="c-chip" aria-pressed={sysKind === k} onClick={() => { setSysKind(k); setSysView(null); }}>{KINDS[k].label}</button>)}
              </div>
              <span className="st-muted">{KINDS[sysKind].desc}</span>
              {!sysCur ? <p className="c-note">Loading the System prompt…</p> : <>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px 14px', flexWrap: 'wrap' }}>
                <span style={{ fontWeight: 600, color: '#071B3F' }}>Current: v{sysCur.n}</span><span className="st-muted">{sysCur.saved_by} · {dateOf(sysCur.saved_at)}</span></div>
              <div className="st-field">
                <label htmlFor="sp" className="sr-only">System prompt</label>
                <textarea id="sp" rows={16} value={sysTxt} onChange={(e) => setSysTexts((x) => ({ ...x, [sysKind]: e.target.value }))} className="st-textarea" />
                <span style={{ fontSize: 13, color: '#4A5568' }}>{KINDS[sysKind].help}</span>
              </div>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                {saveBtn(sysOff, saveSys, `Save as v${sysCur.n + 1}`)}
                {sysDirty && <button type="button" className="st-plain" style={{ height: 44, padding: '0 18px' }} onClick={() => setSysTexts((x) => ({ ...x, [sysKind]: sysCur.text }))}>Discard changes</button>}
              </div>
              </>}
            </div>
            <div className="st-pad" style={{ gap: 4 }}>
              <h3 className="st-h3" style={{ margin: '0 0 8px' }}>Versions</h3>
              <div className="st-sgrid st-shead"><span>Version</span><span>Modified by</span><span>Date</span><span>Used by</span><span /></div>
              {sysList.map((v, i) => (
                <div key={v.n} className="st-sgrid" style={{ alignItems: 'center', minHeight: 52, borderBottom: '1px solid #EEF1F5', background: sysView && sysView.n === v.n ? '#F2F6FC' : 'transparent' }}>
                  <span style={{ display: 'flex', flexDirection: 'column' }}><span style={{ fontWeight: 600 }}>v{v.n}{i === 0 && <span className="st-current">Current</span>}</span>
                    {v.note && <span style={{ fontSize: 12, color: '#4A5568' }}>{v.note}</span>}</span>
                  <span>{v.saved_by}</span><span style={{ color: '#3B4557' }}>{dateOf(v.saved_at)}</span><span style={{ color: '#3B4557' }}>{v.used_by ? `${v.used_by} ${v.used_by === 1 ? 'run' : 'runs'}` : 'No runs yet'}</span>
                  <span style={{ display: 'flex', justifyContent: 'flex-end', gap: 4 }}>
                    <button type="button" className="st-linkbtn" onClick={() => viewSys(v.n)}>View</button>
                    {i !== 0 && <button type="button" className="st-linkbtn" disabled={sysBusy} onClick={() => restoreSys(v.n)}>Restore</button>}
                  </span>
                </div>
              ))}
              <span style={{ fontSize: 13, color: '#4A5568', paddingTop: 8 }}>Restoring makes a new version with that text. No version is deleted.</span>
            </div>
            {viewV && (
              <div className="st-pad" style={{ borderTop: '1px solid #E3E8EF', gap: 12, background: '#F7F9FC' }}>
                <h3 className="st-h3">v{viewV.n} · read only</h3>
                <div style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: '#FFFFFF', border: '1px solid #D5DBE5', borderRadius: 6, padding: '12px 14px', lineHeight: 1.5 }}>{viewV.text}</div>
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  {sysCur && viewV.n !== sysCur.n && saveBtn(sysBusy, () => restoreSys(viewV.n), 'Restore this version')}
                  <button type="button" className="st-plain" style={{ height: 44, padding: '0 18px' }} onClick={() => setSysView(null)}>Close</button>
                </div>
              </div>
            )}
          </section>
        )}

        {tab === 'extraction' && (
          <section aria-label="Extraction" className="st-card st-pad" style={{ maxWidth: 640 }}>
            <div><h2 className="st-h2">Extraction runs</h2><span className="st-muted">How runs behave. A run can still be paused or cancelled at any time.</span></div>
            {numField('par', 'xp', 'Papers at the same time', { min: 1, max: 10 })}
            {numField('retries', 'xr', 'Retries when a paper fails', { min: 0, max: 5 })}
            {numField('timeout', 'xt', 'Time limit per paper (minutes)', { min: 1, max: 60 })}
            {numField('warn', 'xw', 'Warn before a run costing more than ($)', { min: 0 })}
            <div style={{ height: 1, background: '#E3E8EF' }} />
            <div><h2 className="st-h2">Parsing</h2><span className="st-muted">What New parsing starts with. You can choose another tier for each run.</span></div>
            <div className="st-field" style={{ maxWidth: 280 }}>
              <label htmlFor="xq" style={{ fontWeight: 600 }}>Tier</label>
              <select id="xq" className="st-input" value={f.tier} onChange={(e) => set('tier', e.target.value)} aria-describedby="xq-h">
                {TIERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select>
              <span id="xq-h" style={{ fontSize: 13, color: '#4A5568' }}>When it cannot run, New parsing starts with the most careful one that can.</span>
            </div>
            {numField('parseMin', 'xm', 'Time limit per parsed paper (minutes)', { min: 1, max: 600 })}
            <div>{saveBtn(off(extKeys), saveExtraction)}</div>
          </section>
        )}

        {tab === 'review' && (
          <section aria-label="Review and export" className="st-card st-pad" style={{ maxWidth: 640 }}>
            <div><h2 className="st-h2">Review</h2><span className="st-muted">Save draft keeps your work for later. Nothing reaches the final data until you submit a paper.</span></div>
            <div className="st-field" style={{ maxWidth: 280 }}>
              <label htmlFor="ra" style={{ fontWeight: 600 }}>Save the draft automatically</label>
              <select id="ra" className="st-input" value={f.autosave} onChange={(e) => set('autosave', e.target.value)} aria-describedby="ra-h">
                {[['0', 'Off'], ['30', 'Every 30 seconds'], ['60', 'Every minute'], ['300', 'Every 5 minutes']].map(([v, t]) => <option key={v} value={v}>{t}</option>)}
              </select>
              <span id="ra-h" style={{ fontSize: 13, color: '#4A5568' }}>Submitting is always manual.</span>
            </div>
            <div style={{ height: 1, background: '#E3E8EF' }} />
            <div><h2 className="st-h2">Quick reasons and units</h2><span className="st-muted">Offered as buttons, one per line. The expert can always type another one. What is already saved does not change.</span></div>
            {listField('reject', 'lr1', 'Review: reasons to reject a value')}
            {listField('unsure', 'lr2', 'Review: reasons to mark a value as unsure')}
            {listField('norm', 'lr3', 'Normalize: reasons to reject a value')}
            {listField('units', 'lr4', 'Schema: suggested units')}
            <div style={{ height: 1, background: '#E3E8EF' }} />
            <div><h2 className="st-h2">CSV export</h2><span className="st-muted">So the file opens correctly in your spreadsheet program.</span></div>
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
              <div className="st-field" style={{ flex: '1 1 200px' }}><label htmlFor="rd" style={{ fontWeight: 600 }}>Separator</label>
                <select id="rd" className="st-input" value={f.delim} onChange={(e) => set('delim', e.target.value)}>
                  {[[',', 'Comma ( , )'], [';', 'Semicolon ( ; )'], ['tab', 'Tab']].map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></div>
              <div className="st-field" style={{ flex: '1 1 200px' }}><label htmlFor="re" style={{ fontWeight: 600 }}>Encoding</label>
                <select id="re" className="st-input" value={f.enc} onChange={(e) => set('enc', e.target.value)}>
                  {[['utf8bom', 'UTF-8 with BOM (Excel)'], ['utf8', 'UTF-8']].map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></div>
            </div>
            <span style={{ fontSize: 13, color: '#4A5568' }}>Values keep their symbols (for example 710 ± 25), so Excel needs “UTF-8 with BOM” to show them.</span>
            <div style={{ height: 1, background: '#E3E8EF' }} />
            <div><h2 className="st-h2">History kept</h2><span className="st-muted">When a new version is saved and the limit is reached, the oldest is deleted.</span></div>
            {numField('vSchema', 'lv1', 'Schema versions', { min: 1, max: 200 })}
            {numField('vPaper', 'lv2', 'Review versions per paper', { min: 1, max: 200 })}
            {numField('vRule', 'lv3', 'Rule versions per feature', { min: 1, max: 200 })}
            {(low('vSchema') || low('vPaper') || low('vRule')) && (
              <div style={{ padding: '10px 12px', borderRadius: 6, background: '#FFF3D6', color: '#5C3D00' }}>Lowering a limit deletes the oldest versions beyond it the next time something is saved. The model’s original output is never deleted.</div>
            )}
            <div>{saveBtn(off(reviewKeys), saveReview)}</div>
          </section>
        )}
      </main>
    </div>
  );
}
