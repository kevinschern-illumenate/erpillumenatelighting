import { memo, useEffect, useRef, useState } from 'react';
import { FieldInput, shown } from './FieldInput.jsx';
import { missingLink } from './findings-model.js';
import { TABLE_TYPES } from './grid-model.js';
import { changedFields, label as entryLabel, setValue, status } from './changeset-model.js';
import { deactivateField, deskUrl, doctypeOf, editableField, naming, plainText } from './schema-model.js';
import { AlsoEdited } from './Power.jsx';

const STATUS_TEXT = { new: 'New record', modified: 'Modified', deactivating: 'Will be deactivated', renamed: 'Will be renamed', existing: 'Unchanged' };

/** Rename an existing record (System Managers, D6): ERPNext rewrites every link to it on Apply. */
function Rename({ entry, onRename }) {
  const [draft, setDraft] = useState(null);
  if (draft === null) {
    return <p className="muted small">{entry.rename ? <>Will be renamed to <b>{entry.rename}</b>. <button type="button" className="link" onClick={() => onRename(entry.key, '')}>Keep the old name</button></>
      : <button type="button" className="link" onClick={() => setDraft(entry.name)}>Rename…</button>}</p>;
  }
  const done = () => { onRename(entry.key, draft); setDraft(null); };
  return <div className="bulk-row">
    <input aria-label="New name" value={draft} autoFocus onChange={event => setDraft(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') done(); if (event.key === 'Escape') setDraft(null); }} />
    <button type="button" className="primary" disabled={!draft.trim() || draft.trim() === entry.name} onClick={done}>Rename</button>
    <button type="button" onClick={() => setDraft(null)}>Cancel</button>
    <span className="muted small">Every link to {entry.name} follows the new name when you apply.</span>
  </div>;
}

function Messages({ items, onAddMissing, doctypes }) {
  if (!items?.length) return null;
  return <ul className="messages">{items.map((item, i) => {
    const missing = onAddMissing ? missingLink(item.message, doctypes) : null;
    return <li key={i} className={`msg-${item.level}`}>
      {item.path && item.path.includes('[') ? <code>{item.path}</code> : null} {item.message}
      {missing && <> <button type="button" onClick={() => onAddMissing(missing)}>+ Add {missing.doctype} {missing.name}</button></>}</li>;
  })}</ul>;
}

/**
 * A child table as a small editable grid: rows keep their ERPNext `name`, so edits update in place.
 * Memoized: typing in another field (or a save) does not redraw every input of a large table.
 * `onChange` is a fresh closure each render and `issues` a fresh list, so they are compared by
 * `record` and by content instead.
 */
const ChildTable = memo(function ChildTable({ field, rows, schema, readOnly, onChange, issues, highlight }) {
  const child = doctypeOf(schema, field.options);
  const ref = useRef(null);
  useEffect(() => { if (highlight) ref.current?.scrollIntoView({ block: 'nearest' }); }, [highlight]);
  if (!child) return <p className="muted">The {field.options} table is not in the schema.</p>;
  const fields = child.fields.filter(item => !item.hidden && !TABLE_TYPES.has(item.fieldtype));
  const list = Array.isArray(rows) ? rows : [];
  const messages = issues || [];
  const edit = (i, fieldname, value) => onChange(list.map((row, at) => (at === i ? setValue(row, fieldname, value) : row)));
  return <div className={`child-table${highlight ? ' is-highlighted' : ''}`} ref={ref}>
    <table>
      <thead><tr><th>#</th>{fields.map(item => <th key={item.fieldname} title={plainText(item.description) || undefined}>
        {item.label || item.fieldname}{item.reqd ? <span className="reqd">*</span> : null}</th>)}{!readOnly && <th />}</tr></thead>
      <tbody>
        {list.map((row, i) => <tr key={row.name || `new-${i}`} className={row.name ? '' : 'row-new'}>
          <td className="muted">{i + 1}</td>
          {fields.map(item => {
            const path = `${field.fieldname}[${i}].${item.fieldname}`;
            const found = messages.filter(message => message.path === path);
            return <td key={item.fieldname} className={found.length ? 'has-error' : ''} title={found.map(message => message.message).join('\n') || undefined}>
              <FieldInput field={item} value={row[item.fieldname]} row={row} compact readOnly={readOnly || !editableField(item)}
                label={`${item.label || item.fieldname}, row ${i + 1}`} onChange={value => edit(i, item.fieldname, value)} />
            </td>;
          })}
          {!readOnly && <td><button type="button" className="icon" aria-label={`Remove row ${i + 1}`} onClick={() => onChange(list.filter((_, at) => at !== i))}>×</button></td>}
        </tr>)}
      </tbody>
    </table>
    {!list.length && <p className="muted">No rows.</p>}
    {!readOnly && <button type="button" onClick={() => onChange([...list, {}])}>+ Add row</button>}
    <Messages items={messages.filter(message => !/\[\d+\]\./.test(message.path || ''))} />
  </div>;
}, (before, after) => before.record === after.record && before.field === after.field && before.rows === after.rows
  && before.schema === after.schema && before.readOnly === after.readOnly && before.highlight === after.highlight
  && JSON.stringify(before.issues) === JSON.stringify(after.issues));

function Conflict({ field, conflict, onResolve, readOnly }) {
  return <div className="conflict" role="alert">
    <strong>Changed in ERPNext since you opened it.</strong>
    <div className="conflict-choices">
      <div><span className="muted">ERPNext now</span><code>{shown(conflict.theirs) || '(empty)'}</code>
        {!readOnly && <button type="button" onClick={() => onResolve(field, 'theirs', conflict.theirs)}>Use ERPNext's value</button>}</div>
      <div><span className="muted">Yours</span><code>{shown(conflict.mine) || '(empty)'}</code>
        {!readOnly && <button type="button" className="primary" onClick={() => onResolve(field, 'mine', conflict.theirs)}>Keep mine</button>}</div>
    </div>
  </div>;
}

function UsedBy({ api, doctype, name, onOpen }) {
  const [state, setState] = useState({ phase: 'idle' });
  useEffect(() => { setState({ phase: 'idle' }); }, [doctype, name]);
  const load = () => {
    setState({ phase: 'loading' });
    api.references(doctype, name).then(rows => setState({ phase: 'done', rows }), error => setState({ phase: 'error', message: error.message }));
  };
  if (state.phase === 'idle') return <button type="button" onClick={load}>Find what uses this record</button>;
  if (state.phase === 'loading') return <p className="muted">Looking…</p>;
  if (state.phase === 'error') return <p className="msg-error">{state.message}</p>;
  if (!state.rows.length) return <p className="muted">No catalog record links to {name}.</p>;
  return <ul className="refs">{state.rows.map(row => <li key={`${row.doctype}.${row.label}`}>
    <span><strong>{row.count}{row.more ? '+' : ''}</strong> {row.doctype} <span className="muted">via {row.label}</span></span>
    <span className="ref-names">{row.names.map(other => <button type="button" className="link" key={other} onClick={() => onOpen(row.doctype, [other])}>{other}</button>)}
      {row.count > row.names.length && <button type="button" className="link" onClick={() => onOpen(row.doctype, row.names)}>open these</button>}</span>
  </li>)}</ul>;
}

/**
 * The selected record as a form, with every field and its description, change markers, conflicts,
 * child tables, and the records it links to and is used by.
 */
export default function Inspector({ entry, schema, findings, readOnly, api, focus, authorable, doctypes = [], onEdit, onRevertField, onRevertRecord, onDeactivate, onRemove, onReload, onResolve, onOpen, onAddMissing, onFamily = null, onRename = null, alsoEdited = null }) {
  const [showHidden, setShowHidden] = useState(false);
  if (!entry) {
    return <aside className="inspector is-empty" aria-label="Inspector"><p className="muted">Select a row to see all of its fields, what it links to and what uses it.</p></aside>;
  }
  const meta = doctypeOf(schema, entry.doctype);
  if (!meta || !entry.values) return <aside className="inspector" aria-label="Inspector"><p className="muted">Loading {entry.doctype}…</p></aside>;
  const kind = status(entry);
  const changed = new Set(changedFields(entry));
  const off = deactivateField(entry.doctype, schema);
  const rule = naming(entry.doctype, schema);
  const conflicts = findings?.conflicts || {};
  const fields = meta.fields.filter(field => showHidden || !field.hidden);
  const links = meta.fields.filter(field => field.fieldtype === 'Link' && entry.values[field.fieldname]);
  const editField = (field, value) => onEdit([{ key: entry.key, field, value }], { label: `Edit ${field}`, coalesce: `${entry.key}.${field}` });
  const locked = field => readOnly || !editableField(field) || (entry.kind === 'existing' && rule.kind === 'field' && rule.field === field.fieldname);

  return <aside className="inspector" aria-label="Inspector">
    <header className="inspector-head">
      <div className="muted">{entry.doctype}</div>
      <h2>{entryLabel(entry, schema)}</h2>
      <span className={`chip chip-${kind}`}>{STATUS_TEXT[kind]}</span>
      <div className="inspector-actions">
        {entry.kind === 'existing' && <a href={deskUrl(entry.doctype, entry.name)} target="_blank" rel="noreferrer">Open in Desk ↗</a>}
        {onFamily && <button type="button" onClick={() => onFamily('open')} title="Open the template or product with its specs, Items, maps and attributes">Open family</button>}
        {onFamily && <button type="button" onClick={() => onFamily('clone')} title="Copy the whole family under new names, as new records">Clone family…</button>}
        {entry.kind === 'existing' && !readOnly && <button type="button" onClick={() => onReload(entry.key)} title="Load the latest version from ERPNext and keep your edits on top">Reload from ERPNext</button>}
        {kind !== 'existing' && kind !== 'new' && !readOnly && <button type="button" onClick={() => onRevertRecord(entry.key)}>Revert all changes</button>}
        {entry.kind === 'existing' && off && !readOnly && <button type="button" onClick={() => onDeactivate(entry.key, !entry.deactivate)}>
          {entry.deactivate ? 'Keep active' : 'Deactivate'}</button>}
        {!readOnly && <button type="button" onClick={() => onRemove(entry.key)}>{entry.kind === 'new' ? 'Delete this new row' : kind === 'existing' ? 'Close' : 'Discard changes and close'}</button>}
      </div>
      {entry.kind === 'existing' && !off && <p className="muted small">This DocType has no Is Active, Disabled or Enabled field, so it can't be deactivated here.</p>}
    </header>
    <AlsoEdited items={alsoEdited} />
    <Messages items={findings?.row} doctypes={doctypes} onAddMissing={readOnly ? null : onAddMissing} />
    {entry.kind === 'existing' && (onRename && !readOnly ? <Rename entry={entry} onRename={onRename} />
      : rule.kind === 'field' && <p className="muted small">The name comes from {rule.field}{onRename ? '' : '; a System Manager can rename it'}.</p>)}
    <div className="inspector-fields">
      {rule.kind === 'prompt' && <div className="field">
        <label>Record name<span className="reqd">*</span></label>
        {entry.kind === 'existing' ? <span className="field-text">{entry.name}</span>
          : <input type="text" value={entry.values.name || ''} aria-label="Record name" disabled={readOnly} onChange={event => editField('name', event.target.value)} />}
        <Messages items={findings?.cells.get('name')} />
      </div>}
      {fields.map(field => {
        const value = entry.values[field.fieldname];
        const isTable = TABLE_TYPES.has(field.fieldtype);
        const isChanged = changed.has(field.fieldname);
        const conflict = conflicts[field.fieldname];
        const cell = findings?.cells.get(field.fieldname) || [];
        return <div key={field.fieldname} className={`field${isChanged ? ' is-changed' : ''}${conflict ? ' has-conflict' : ''}${field.hidden ? ' is-hidden' : ''}`}>
          <label htmlFor={`f-${entry.key}-${field.fieldname}`}>{field.label || field.fieldname}{field.reqd ? <span className="reqd">*</span> : null}
            <span className="muted small"> {field.fieldtype}{field.options && field.fieldtype === 'Link' ? ` → ${field.options}` : ''}</span></label>
          {isTable
            ? <ChildTable record={entry.key} field={field} rows={value} schema={schema} readOnly={locked(field)} issues={cell} highlight={focus === field.fieldname}
              onChange={rows => onEdit([{ key: entry.key, field: field.fieldname, value: rows }], { label: `Edit ${field.label}` })} />
            : <FieldInput id={`f-${entry.key}-${field.fieldname}`} field={field} value={value} row={entry.values} readOnly={locked(field)}
              onChange={next => editField(field.fieldname, next)} />}
          {field.description && <p className="field-help">{plainText(field.description)}</p>}
          {isChanged && entry.kind === 'existing' && <p className="field-was">
            Was: <code>{isTable ? `${(entry.base?.[field.fieldname] || []).length} rows` : shown(entry.base?.[field.fieldname]) || '(empty)'}</code>
            {!readOnly && <button type="button" className="link" onClick={() => onRevertField(entry.key, field.fieldname)}>Revert</button>}</p>}
          {conflict && <Conflict field={field.fieldname} conflict={conflict} readOnly={readOnly} onResolve={(fieldname, choice, theirs) => onResolve(entry.key, fieldname, choice, theirs)} />}
          {!isTable && <Messages items={cell} doctypes={doctypes} onAddMissing={readOnly ? null : onAddMissing} />}
        </div>;
      })}
      <label className="grid-toggle"><input type="checkbox" checked={showHidden} onChange={event => setShowHidden(event.target.checked)} /> Show hidden fields</label>
    </div>
    <section className="inspector-section">
      <h3>Links to</h3>
      {links.length ? <ul className="refs">{links.map(field => <li key={field.fieldname}>
        <span className="muted">{field.label || field.fieldname}</span>
        {authorable(field.options)
          ? <button type="button" className="link" onClick={() => onOpen(field.options, [String(entry.values[field.fieldname])])}>{shown(entry.values[field.fieldname])}</button>
          : <span>{shown(entry.values[field.fieldname])}</span>}
      </li>)}</ul> : <p className="muted">No links set.</p>}
    </section>
    {entry.kind === 'existing' && <section className="inspector-section">
      <h3>Used by</h3>
      <UsedBy api={api} doctype={entry.doctype} name={entry.name} onOpen={onOpen} />
    </section>}
    {Object.keys(conflicts).filter(field => !meta.fields.some(item => item.fieldname === field)).map(field =>
      <Conflict key={field} field={field} conflict={conflicts[field]} readOnly={readOnly} onResolve={(fieldname, choice, theirs) => onResolve(entry.key, fieldname, choice, theirs)} />)}
  </aside>;
}

