// Media and copy (speed PDR S7): match files to records by name (G1), pick a file already on the
// site (G2), the long-text editor (H2) and fill a column from a pattern (H3, D5). Loaded on first use.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { fillColumns, fillPlan, MAX_PREVIEW, unknownTokens } from './fill-model.js';
import { matchFiles, parseRules, readZip, savedRules, saveRules } from './match-model.js';
import { label as entryLabel } from './changeset-model.js';
import { shown } from './FieldInput.jsx';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const short = doctype => doctype.replace(/^ilL-/, '');
const baseName = path => String(path).split('/').pop();
const size = bytes => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round((bytes || 0) / 1024))} KB`);

/**
 * Match files to records (G1). Files, a folder or ZIPs are matched by the rules to the records open
 * in the workspace; each matched file is uploaded once and fills every field it matched.
 */
export function MatchFilesDialog({ entries, schema, upload, win = window, onApply, onClose }) {
  const [files, setFiles] = useState([]); // [{ path, blob }]
  const [rulesText, setRulesText] = useState(() => savedRules(win.localStorage));
  const [replace, setReplace] = useState(false);
  const [phase, setPhase] = useState({ busy: '', error: '' });
  const { rules, problems } = useMemo(() => parseRules(rulesText), [rulesText]);
  const plan = useMemo(() => matchFiles(files.map(row => row.path), entries, rules, schema, { replace }), [files, entries, rules, schema, replace]);
  const uploads = [...new Set(plan.assignments.map(row => row.file))];

  const add = async list => {
    setPhase({ busy: 'Reading the files…', error: '' });
    const next = [];
    try {
      for (const file of list) {
        const path = file.webkitRelativePath || file.name;
        if (/\.zip$/i.test(file.name)) {
          for (const row of await readZip(await file.arrayBuffer())) next.push({ path: `${file.name}/${row.path}`, blob: row.blob });
        } else next.push({ path, blob: file });
      }
      setFiles(previous => {
        const seen = new Map(previous.map(row => [row.path, row]));
        for (const row of next) seen.set(row.path, row);
        return [...seen.values()];
      });
      setPhase({ busy: '', error: '' });
    } catch (error) { setPhase({ busy: '', error: error.message }); }
  };
  const picker = (label, extra = {}) => <label className="file-button">
    {label}
    <input type="file" multiple aria-label={label} {...extra} onChange={event => { add([...event.target.files]); event.target.value = ''; }} />
  </label>;

  const apply = async () => {
    saveRules(win.localStorage, rulesText);
    const urls = new Map();
    const failed = [];
    const blobs = new Map(files.map(row => [row.path, row.blob]));
    for (const [i, path] of uploads.entries()) {
      setPhase({ busy: `Uploading ${i + 1} of ${uploads.length}: ${baseName(path)}…`, error: '' });
      try {
        const blob = blobs.get(path);
        const file = blob instanceof File ? blob : new File([blob], baseName(path), { type: blob.type });
        urls.set(path, (await upload(file)).file_url);
      } catch (error) { failed.push(`${baseName(path)}: ${error.message}`); }
    }
    const edits = plan.assignments.filter(row => urls.has(row.file)).map(row => ({ key: row.key, field: row.field, value: urls.get(row.file) }));
    if (failed.length) {
      setPhase({ busy: '', error: `${plural(failed.length, 'file')} did not upload: ${failed.slice(0, 3).join('; ')}` });
      if (edits.length) onApply(edits, `Matched files to ${plural(new Set(edits.map(row => row.key)).size, 'record')}`, { keepOpen: true });
      setFiles(previous => previous.filter(row => !urls.has(row.path)));
      return;
    }
    onApply(edits, `Matched ${plural(urls.size, 'file')} to ${plural(new Set(edits.map(row => row.key)).size, 'record')}`);
  };

  const footer = <>
    <span className="muted">{plan.assignments.length ? `${plural(uploads.length, 'file')} to upload, filling ${plural(plan.assignments.length, 'field')}` : ''}</span>
    <button type="button" onClick={onClose} disabled={Boolean(phase.busy)}>Cancel</button>
    <button type="button" className="primary" disabled={!plan.assignments.length || Boolean(phase.busy) || !upload} onClick={apply}>
      {uploads.length ? `Upload ${plural(uploads.length, 'file')} and fill ${plural(plan.assignments.length, 'field')}` : 'Upload and fill'}</button>
  </>;
  return <Dialog title="Match files to records" busy={Boolean(phase.busy)} onClose={onClose} footer={footer}>
    <p className="muted">Files are matched by name to the records open in this changeset. Open the templates, Items or products first, then choose the files.
      Nothing reaches ERPNext before Review &amp; apply.</p>
    <div className="row-tools">
      {picker('Choose files')}
      {picker('Choose a folder', { webkitdirectory: '', directory: '' })}
      {files.length > 0 && <button type="button" onClick={() => setFiles([])}>Clear {plural(files.length, 'file')}</button>}
      <label className="check-label"><input type="checkbox" checked={replace} onChange={event => setReplace(event.target.checked)} /> Replace files already set</label>
    </div>
    <p className="muted small">A ZIP is opened and its files matched one by one.</p>
    <details className="match-rules">
      <summary>Rules ({rules.length})</summary>
      <p className="muted small">One per line: <code>pattern → DocType.field</code>. In a pattern, <code>{'{name}'}</code> is the record's name, <code>{'{family}'}</code> its family code (RA01 in ILL-RA01-SW),
        any other <code>{'{field}'}</code> that field, and <code>*</code> any text. Case and the difference between -, _ and space are ignored. Saved in this browser.</p>
      <textarea aria-label="Rules" rows={6} value={rulesText} onChange={event => setRulesText(event.target.value)} spellCheck={false} />
      {problems.length > 0 && <ul className="messages">{problems.map(text => <li key={text} className="msg-warning">{text}</li>)}</ul>}
    </details>
    {phase.busy && <p role="status">{phase.busy}</p>}
    {phase.error && <p className="msg-error">{phase.error}</p>}
    {plan.assignments.length > 0 && <table className="sheet match-table">
      <thead><tr><th>File</th><th>Record</th><th>Field</th><th /></tr></thead>
      <tbody>{plan.assignments.map(row => <tr key={`${row.file}\n${row.key}\n${row.field}`}>
        <td title={row.file}>{baseName(row.file)}</td>
        <td><span className="muted small">{short(row.doctype)}</span> {row.name}</td>
        <td>{row.label}</td>
        <td className="muted small">{row.previous ? `replaces ${baseName(row.previous)}` : ''}</td>
      </tr>)}</tbody>
    </table>}
    {files.length > 0 && !plan.assignments.length && <p className="msg-warning">No file matched a record. Check the rules, or open the records first.</p>}
    {plan.skipped.length > 0 && <details open><summary>{plural(plan.skipped.length, 'file')} matched but left out</summary>
      <ul className="match-list">{plan.skipped.map(row => <li key={row.file}><b>{baseName(row.file)}</b>: {row.reason}</li>)}</ul></details>}
    {plan.unmatched.length > 0 && <details open={plan.unmatched.length <= 10}><summary>{plural(plan.unmatched.length, 'file')} matched no record</summary>
      <ul className="match-list">{plan.unmatched.map(path => <li key={path}>{baseName(path)}</li>)}</ul></details>}
  </Dialog>;
}

/** Pick a public file already on the site (G2) instead of uploading a copy. Resolves to a file URL. */
export function PickFileDialog({ api, field, onPick, onClose }) {
  const images = field.fieldtype === 'Attach Image';
  const [txt, setTxt] = useState('');
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const timer = useRef(null);
  useEffect(() => {
    clearTimeout(timer.current);
    if (txt.trim().length < 2) { setRows(null); return undefined; }
    let live = true;
    timer.current = setTimeout(() => {
      api.files(txt.trim(), images).then(found => { if (live) { setRows(found); setError(''); } }, failure => { if (live) setError(failure.message); });
    }, 250);
    return () => { live = false; clearTimeout(timer.current); };
  }, [api, txt, images]);
  return <Dialog title={`Use a file already on the site for ${field.label || field.fieldname}`} wide={false} onClose={onClose}
    footer={<button type="button" onClick={onClose}>Cancel</button>}>
    <input type="search" aria-label="Search files by name" placeholder="Part of the file name, e.g. RA01_LIT" autoFocus value={txt} onChange={event => setTxt(event.target.value)} />
    <p className="muted small">Public files only{images ? ', images only' : ''}. The record will point at the same file; nothing is copied.</p>
    {error && <p className="msg-error">{error}</p>}
    {rows && !rows.length && <p className="muted">No file is named like that.</p>}
    {rows && rows.length > 0 && <ul className="file-picks">{rows.map(row => <li key={row.file_url}>
      <button type="button" onClick={() => onPick(row.file_url)}>
        {/\.(png|jpe?g|gif|webp|svg|avif)$/i.test(row.file_url) && <img src={row.file_url} alt="" loading="lazy" />}
        <span>{row.file_name}</span><span className="muted small">{size(row.file_size)}</span>
      </button></li>)}</ul>}
  </Dialog>;
}

/** The long-text editor (H2): room to write, a character count and "Copy from…" another record. */
export function TextDialog({ entry, field, peers, schema, readOnly = false, onSave, onClose }) {
  const [text, setText] = useState(() => shown(entry.values[field.fieldname]));
  const others = peers.filter(peer => peer.key !== entry.key && shown(peer.values?.[field.fieldname]).trim());
  const before = shown(entry.values[field.fieldname]);
  const footer = <>
    <span className="muted">{plural(text.length, 'character')}{text !== before ? ' · changed' : ''}</span>
    <button type="button" onClick={onClose}>{readOnly ? 'Close' : 'Cancel'}</button>
    {!readOnly && <button type="button" className="primary" disabled={text === before} onClick={() => onSave(text)}>Use this text</button>}
  </>;
  return <Dialog title={`${field.label || field.fieldname} · ${entryLabel(entry, schema)}`} onClose={onClose} footer={footer}
    tools={!readOnly && others.length > 0 && <label>Copy from{' '}
      <select aria-label="Copy from" value="" onChange={event => {
        const peer = others.find(item => item.key === event.target.value);
        if (peer) setText(shown(peer.values[field.fieldname]));
      }}>
        <option value="">another {short(entry.doctype)}…</option>
        {others.map(peer => <option key={peer.key} value={peer.key}>{entryLabel(peer, schema)}</option>)}
      </select></label>}>
    <textarea className="long-text" aria-label={field.label || field.fieldname} value={text} readOnly={readOnly} autoFocus
      onChange={event => setText(event.target.value)} />
    {field.fieldtype === 'Text Editor' && <p className="muted small">This field keeps formatting as HTML; tags you type are kept as they are.</p>}
  </Dialog>;
}

/**
 * Fill a column from a pattern (D5, H3): `{series} {sublabel} {package_name}` per row. Linked records
 * the pattern reads ({series.series_name}) are loaded first. Rows where a token is empty are left out.
 */
export function FillDialog({ api, doctype, keys, entries, schema, ensureSchema, lookupLocal, onApply, onClose, initialField = '', initialPattern = '' }) {
  const targets = useMemo(() => {
    const chosen = new Set(keys);
    return entries.filter(entry => entry.doctype === doctype && entry.values && (!keys.length || chosen.has(entry.key)));
  }, [entries, doctype, keys]);
  const columns = useMemo(() => fillColumns(doctype, schema).filter(column => !['Table', 'Table MultiSelect', 'Attach', 'Attach Image', 'Check'].includes(column.fieldtype)), [doctype, schema]);
  const [field, setField] = useState(() => (columns.find(column => column.key === initialField) || columns.find(column => ['product_name', 'short_description', 'template_name', 'display_name'].includes(column.key)) || columns[0])?.key || '');
  const [pattern, setPattern] = useState(initialPattern || '');
  const [loaded, setLoaded] = useState({});
  const [error, setError] = useState('');
  const fetched = useRef(new Set());
  const lookup = useMemo(() => (dt, name) => lookupLocal(dt, name) ?? loaded[`${dt}\n${name}`], [lookupLocal, loaded]);
  const plan = useMemo(() => fillPlan(targets, field, pattern, schema, lookup), [targets, field, pattern, schema, lookup]);
  const unknown = unknownTokens(pattern, doctype, schema);

  useEffect(() => {
    const missing = plan.misses.filter(row => !fetched.current.has(`${row.doctype}\n${row.name}`));
    if (!missing.length) return undefined;
    let live = true;
    const timer = setTimeout(async () => {
      const groups = {};
      for (const row of missing) { fetched.current.add(`${row.doctype}\n${row.name}`); (groups[row.doctype] ||= []).push(row.name); }
      try {
        await ensureSchema(Object.keys(groups));
        const next = {};
        for (const [dt, names] of Object.entries(groups)) {
          const response = await api.load(dt, [...new Set(names)].slice(0, 200));
          for (const row of response.records) if (!row.error) next[`${dt}\n${row.name}`] = row.record;
        }
        if (live) setLoaded(previous => ({ ...previous, ...next }));
      } catch (failure) { if (live) setError(failure.message); }
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [api, plan.misses, ensureSchema]);

  const column = columns.find(item => item.key === field);
  const left = plan.rows.filter(row => row.missing.length).length;
  const footer = <>
    <span className="muted">{pattern ? `${plural(plan.edits.length, 'row')} change${left ? `; ${left} left out` : ''}` : ''}</span>
    <button type="button" onClick={onClose}>Cancel</button>
    <button type="button" className="primary" disabled={!plan.edits.length || unknown.length > 0}
      onClick={() => onApply(plan.edits, `Filled ${column?.label || field} from a pattern`)}>Fill {plural(plan.edits.length, 'row')}</button>
  </>;
  return <Dialog title={`Fill a column from a pattern · ${plural(targets.length, 'row')}`} onClose={onClose} footer={footer}>
    <div className="form-grid">
      <label>Column
        <select aria-label="Column" value={field} onChange={event => setField(event.target.value)}>
          {columns.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}
        </select></label>
      <label>Pattern
        <input type="text" aria-label="Pattern" autoFocus spellCheck={false} placeholder="{series} {sublabel}" value={pattern} onChange={event => setPattern(event.target.value)} /></label>
    </div>
    <p className="muted small">Name any field of the row in braces: <code>{'{sublabel}'}</code>, <code>{'{family}'}</code> (RA01 in ILL-RA01-SW), <code>{'{name}'}</code>,
      or follow a link: <code>{'{series.series_name}'}</code>. Rows where a named field is empty are left out.</p>
    {unknown.length > 0 && <p className="msg-error">{short(doctype)} has no field {unknown.map(token => `{${token}}`).join(', ')}.</p>}
    {error && <p className="msg-error">{error}</p>}
    {pattern && plan.rows.length > 0 && <table className="sheet fill-preview">
      <thead><tr><th>Record</th><th>Now</th><th>Becomes</th></tr></thead>
      <tbody>{plan.rows.slice(0, MAX_PREVIEW).map(row => <tr key={row.key} className={row.missing.length ? 'is-left-out' : row.same ? 'is-same' : ''}>
        <td>{row.name}</td>
        <td className="muted">{shown(row.before) || '—'}</td>
        <td>{row.missing.length ? <span className="msg-warning">Left out: no {row.missing.join(', ')}</span> : row.same ? <span className="muted">unchanged</span> : shown(row.after) || '(empty)'}</td>
      </tr>)}</tbody>
    </table>}
    {pattern && plan.rows.length > MAX_PREVIEW && <p className="muted small">and {plural(plan.rows.length - MAX_PREVIEW, 'more row')}.</p>}
  </Dialog>;
}
