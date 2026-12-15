// Phase 3 power features (PDR §8): bulk "Set field where…", revert, sharing and comments, the
// "also edited in" hint and background-run progress.
import { useEffect, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { TABLE_TYPES } from './grid-model.js';
import { doctypeOf } from './schema-model.js';
import { OPERATORS, typedValue } from './bulk-model.js';

const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

/** Bulk "Set field where…": change a field on every record a filter matches, without opening them. */
export function BulkDialog({ api, doctypes, schema, ensureSchema, initialDoctype, onAdd, onClose }) {
  const [doctype, setDoctype] = useState(initialDoctype && doctypes.includes(initialDoctype) ? initialDoctype : '');
  const [filters, setFilters] = useState([{ field: '', operator: '=', value: '' }]);
  const [sets, setSets] = useState([{ field: '', value: '' }]);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (doctype) ensureSchema([doctype]).catch(failure => setError(failure.message)); }, [doctype, ensureSchema]);
  const meta = doctype ? doctypeOf(schema, doctype) : null;
  const fields = (meta?.fields || []).filter(field => !TABLE_TYPES.has(field.fieldtype));
  const byName = Object.fromEntries(fields.map(field => [field.fieldname, field]));
  const writable = fields.filter(field => !field.read_only && !field.no_write_access);
  const shapedFilters = filters.filter(row => row.field).map(row => [row.field, row.operator, typedValue(byName[row.field], row.operator, row.value)]);
  const shapedSet = Object.fromEntries(sets.filter(row => row.field).map(row => [row.field, typedValue(byName[row.field], '=', row.value)]));
  const ready = doctype && shapedFilters.length && Object.keys(shapedSet).length;
  const changed = fn => (...args) => { setPreview(null); fn(...args); };
  const editFilter = changed((i, key, value) => setFilters(rows => rows.map((row, at) => (at === i ? { ...row, [key]: value } : row))));
  const editSet = changed((i, key, value) => setSets(rows => rows.map((row, at) => (at === i ? { ...row, [key]: value } : row))));
  async function check() {
    setBusy(true);
    setError('');
    try {
      setPreview(await api.wherePreview(doctype, shapedFilters, Object.keys(shapedSet)));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  const footer = <>
    <span className="muted small">Nothing changes until you apply the changeset. Records you also edit by hand keep your edits.</span>
    <span className="grid-tools-gap" />
    <button type="button" disabled={!ready || busy} onClick={check}>{busy ? 'Counting…' : 'Preview matches'}</button>
    <button type="button" className="primary" disabled={!preview || !preview.count || preview.more}
      onClick={() => onAdd({ doctype, filters: shapedFilters, set: shapedSet, expected: preview.count })}>
      {preview ? `Add: set on ${plural(preview.count, 'record')}` : 'Add to changeset'}</button>
  </>;
  return <Dialog title="Set field where…" onClose={onClose} busy={busy} footer={footer}>
    <div className="form-grid">
      <label><span>DocType</span>
        <select value={doctype} onChange={changed(event => { setDoctype(event.target.value); setFilters([{ field: '', operator: '=', value: '' }]); setSets([{ field: '', value: '' }]); })}>
          <option value="">Choose…</option>
          {doctypes.map(name => <option key={name} value={name}>{name}</option>)}
        </select></label>
    </div>
    {meta && <>
      <h3>Where</h3>
      {filters.map((row, i) => <div className="bulk-row" key={i}>
        <select aria-label={`Filter ${i + 1} field`} value={row.field} onChange={event => editFilter(i, 'field', event.target.value)}>
          <option value="">Field…</option><option value="name">Record name</option>
          {fields.map(field => <option key={field.fieldname} value={field.fieldname}>{field.label || field.fieldname}</option>)}
        </select>
        <select aria-label={`Filter ${i + 1} operator`} value={row.operator} onChange={event => editFilter(i, 'operator', event.target.value)}>
          {OPERATORS.map(operator => <option key={operator} value={operator}>{operator}</option>)}
        </select>
        {row.operator === 'is'
          ? <select aria-label={`Filter ${i + 1} value`} value={row.value || 'set'} onChange={event => editFilter(i, 'value', event.target.value)}><option value="set">set</option><option value="not set">not set</option></select>
          : <input aria-label={`Filter ${i + 1} value`} value={row.value} placeholder={row.operator.includes('in') ? 'A, B, C' : row.operator.includes('like') ? '%text%' : 'value'}
            onChange={event => editFilter(i, 'value', event.target.value)} />}
        {filters.length > 1 && <button type="button" className="icon" aria-label={`Remove filter ${i + 1}`} onClick={changed(() => setFilters(rows => rows.filter((_, at) => at !== i)))}>×</button>}
      </div>)}
      <button type="button" className="link" onClick={changed(() => setFilters(rows => [...rows, { field: '', operator: '=', value: '' }]))}>+ and…</button>
      <h3>Set</h3>
      {sets.map((row, i) => <div className="bulk-row" key={i}>
        <select aria-label={`Set ${i + 1} field`} value={row.field} onChange={event => editSet(i, 'field', event.target.value)}>
          <option value="">Field…</option>
          {writable.map(field => <option key={field.fieldname} value={field.fieldname}>{field.label || field.fieldname}</option>)}
        </select>
        <span>to</span>
        {byName[row.field]?.fieldtype === 'Check'
          ? <select aria-label={`Set ${i + 1} value`} value={row.value === '' ? '0' : row.value} onChange={event => editSet(i, 'value', event.target.value)}><option value="1">Yes</option><option value="0">No</option></select>
          : <input aria-label={`Set ${i + 1} value`} value={row.value} placeholder="empty clears it" onChange={event => editSet(i, 'value', event.target.value)} />}
        {sets.length > 1 && <button type="button" className="icon" aria-label={`Remove field ${i + 1}`} onClick={changed(() => setSets(rows => rows.filter((_, at) => at !== i)))}>×</button>}
      </div>)}
      <button type="button" className="link" onClick={changed(() => setSets(rows => [...rows, { field: '', value: '' }]))}>+ another field</button>
    </>}
    {error && <p className="msg-error" role="alert">{error}</p>}
    {preview && <div className="bulk-preview" role="status">
      <p><strong>{preview.more ? `More than ${preview.limit} records match: narrow the filter` : `${plural(preview.count, 'record')} match`}</strong>
        {preview.count > preview.sample.length && !preview.more ? <span className="muted"> · the first {preview.sample.length}:</span> : null}</p>
      {preview.sample.length > 0 && <table className="pick-table">
        <thead><tr><th>Record</th>{Object.keys(shapedSet).map(field => <th key={field}>{byName[field]?.label || field} now</th>)}</tr></thead>
        <tbody>{preview.sample.map(row => <tr key={row.name}><td>{row.name}</td>{Object.keys(shapedSet).map(field => <td key={field}>{String(row[field] ?? '—')}</td>)}</tr>)}</tbody>
      </table>}
    </div>}
  </Dialog>;
}

/** Revert an applied changeset (R18): makes the inverse as a new changeset to review and apply. */
export function RevertDialog({ api, changeset, onOpen, onClose }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function go() {
    setBusy(true);
    setError('');
    try {
      const made = await api.revert(changeset.name);
      onOpen(made);
    } catch (failure) { setError(failure.message); setBusy(false); }
  }
  return <Dialog title={`Revert ${changeset.title || changeset.name}`} wide={false} busy={busy} onClose={onClose} footer={<>
    <span className="grid-tools-gap" />
    <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
    <button type="button" className="primary" onClick={go} disabled={busy}>{busy ? 'Building…' : 'Create the revert changeset'}</button>
  </>}>
    <p>This makes a new changeset that undoes {changeset.name}: changed fields go back to what they were, renamed records get their old names, and records it created are deactivated (nothing is deleted).</p>
    <p>You review it like any other changeset, then apply it. Records changed again since show as conflicts for you to decide.</p>
    <p className="muted"><strong>Revert restores ERPNext records only.</strong> Attached media files, website publishes and emails sent since are not undone.</p>
    {error && <p className="msg-error" role="alert">{error}</p>}
  </Dialog>;
}

/** Who can see a changeset, assigning it, and comments (R21, D8). */
export function ShareDialog({ api, name, onClose }) {
  const [info, setInfo] = useState(null);
  const [comments, setComments] = useState([]);
  const [user, setUser] = useState('');
  const [write, setWrite] = useState(true);
  const [assign, setAssign] = useState(false);
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const fail = failure => setError(failure.message);
  useEffect(() => {
    api.sharing(name).then(setInfo, fail);
    api.comments(name).then(setComments, fail);
  }, [api, name]);
  const people = new Map((info?.publishers || []).map(row => [row.user, row.full_name]));
  const shared = new Set((info?.shares || []).map(row => row.user));
  const act = promise => { setError(''); promise.then(setInfo, fail); };
  return <Dialog title="Share and discuss" onClose={onClose}>
    {error && <p className="msg-error" role="alert">{error}</p>}
    {!info && !error && <p className="muted">Loading…</p>}
    {info && <section>
      <p className="muted small">Changesets are private to their owner ({info.owner}) until shared. Whoever can edit it can apply it.</p>
      {info.shares.length > 0 ? <ul className="share-list">{info.shares.map(row => <li key={row.user}>
        <b>{people.get(row.user) || row.user}</b> <span className="muted small">{row.write ? 'can edit' : 'can view'}{info.assigned_to === row.user ? ' · assigned' : ''}</span>
        {info.can_share && <button type="button" className="link" onClick={() => act(api.unshare(name, row.user))}>Remove</button>}
      </li>)}</ul> : <p className="muted">Not shared with anyone.</p>}
      {info.can_share && <div className="bulk-row">
        <select aria-label="Publisher" value={user} onChange={event => setUser(event.target.value)}>
          <option value="">Share with…</option>
          {info.publishers.filter(row => !shared.has(row.user)).map(row => <option key={row.user} value={row.user}>{row.full_name}</option>)}
        </select>
        <label className="grid-toggle"><input type="checkbox" checked={write || assign} disabled={assign} onChange={event => setWrite(event.target.checked)} /> can edit</label>
        <label className="grid-toggle"><input type="checkbox" checked={assign} onChange={event => setAssign(event.target.checked)} /> assign to them</label>
        <button type="button" className="primary" disabled={!user} onClick={() => { act(api.share(name, user, { write, assign })); setUser(''); }}>Share</button>
      </div>}
    </section>}
    <h3>Comments</h3>
    {comments.length ? <ul className="comments">{comments.map(row => <li key={row.name}>
      <div className="muted small"><b>{row.by}</b> · {String(row.at).slice(0, 16)}</div><p>{row.text}</p></li>)}</ul>
      : <p className="muted">No comments yet.</p>}
    <textarea aria-label="Comment" rows={3} value={text} onChange={event => setText(event.target.value)} placeholder="Ask a question or leave a note for whoever applies this" />
    <button type="button" disabled={!text.trim()} onClick={() => api.comment(name, text).then(rows => { setComments(rows); setText(''); }, fail)}>Comment</button>
  </Dialog>;
}

/** "Also edited in CS-2026-00012 (Drivers) by Jane": other open changesets that change this record. */
export function AlsoEdited({ items }) {
  if (!items?.length) return null;
  return <p className="also-edited" role="note">Also edited in {items.map((row, i) => <span key={row.name}>{i ? ', ' : ''}
    <b>{row.name}</b>{row.title ? ` (${row.title})` : ''} by {row.owner}</span>)}. Whichever applies second shows conflicts on fields both change.</p>;
}

/** Progress of a background Dry Run or Apply (R20). */
export function Progress({ job }) {
  if (!job) return null;
  const total = Number(job.total) || 0;
  const done = Math.min(Number(job.done) || 0, total || Infinity);
  const stage = { queued: 'Waiting for a worker', shape: 'Starting', validate: 'Checking', execute: job.mode === 'Apply' ? 'Applying' : 'Trying', done: 'Finishing' }[job.stage] || job.stage;
  return <div className="progress" role="status">
    <span>{job.mode} in the background · {stage}{total ? ` · ${done} of ${plural(total, 'record')}` : '…'}</span>
    <progress max={total || 1} value={job.stage === 'execute' ? done : 0} />
  </div>;
}
