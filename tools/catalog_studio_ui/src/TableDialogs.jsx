// Child-table tools (speed PDR A2-A4): copy a table from another record, pick linked rows from a
// filtered list, and edit one table across many records as a single sheet. Loaded on first use.
import { useEffect, useMemo, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { SheetTable } from './SheetTable.jsx';
import { FieldInput } from './FieldInput.jsx';
import { acrossEdits, sharedFields } from './views-model.js';
import { jsonColumnType, readJsonList, writeJsonList } from './cells-model.js';
import { label as entryLabel } from './changeset-model.js';
import { TABLE_TYPES } from './grid-model.js';
import { doctypeOf, editableField } from './schema-model.js';
import { RECORD, copyTable, filtersFrom, flatten, pickRows, pickableLinks, sheetColumns, unflatten } from './sheet-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const rowsOf = (entry, table) => (Array.isArray(entry?.values?.[table]) ? entry.values[table] : []);

function tableField(doctype, table, schema) {
  return doctypeOf(schema, doctype)?.fields.find(field => field.fieldname === table) || null;
}

function columnsFor(child) {
  return sheetColumns((child?.fields || []).filter(item => !item.hidden && !TABLE_TYPES.has(item.fieldtype)))
    .map(column => ({ ...column, readOnly: column.readOnly || !editableField(child.fields.find(item => item.fieldname === column.key)) }));
}

/**
 * Copy a table from another record (A3): a record in this changeset, or one loaded from ERPNext by
 * name. Replace overwrites the targets' rows; Append adds only rows they do not already have.
 */
export function CopyTableDialog({ api, doctype, table, targets, entries, schema, onApply, onClose }) {
  const field = tableField(doctype, table, schema);
  const label = field?.label || table;
  const sources = entries.filter(entry => entry.doctype === doctype && rowsOf(entry, table).length
    && !(targets.length === 1 && entry.key === targets[0]));
  const [source, setSource] = useState(sources[0]?.key || '');
  const [mode, setMode] = useState('replace');
  const [remote, setRemote] = useState('');
  const [loaded, setLoaded] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const fetchRemote = async () => {
    setBusy(true); setError('');
    try {
      const result = await api.load(doctype, [remote.trim()]);
      const found = result.records?.[0];
      if (!found || found.error) throw new Error(found?.error || `${remote} was not found`);
      setLoaded({ name: found.name, rows: Array.isArray(found.record?.[table]) ? found.record[table] : [] });
      setSource('');
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  };
  const rows = loaded && !source ? loaded.rows : rowsOf(entries.find(entry => entry.key === source), table);
  const sourceName = loaded && !source ? loaded.name : source;
  const receiving = targets.filter(key => key !== sourceName);
  const apply = () => {
    const edits = receiving.map(key => {
      const entry = entries.find(item => item.key === key);
      return { key, field: table, value: copyTable(rows, rowsOf(entry, table), mode) };
    });
    onApply(edits, `Copy ${label} to ${plural(edits.length, 'record')}`);
  };

  return <Dialog title={`Copy ${label} from…`} wide={false} busy={busy} onClose={onClose}
    footer={<>
      <span className="muted small">{rows.length ? `${plural(rows.length, 'row')} → ${plural(receiving.length, 'record')}` : 'Choose a record with rows'}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!rows.length || !receiving.length} onClick={apply}>Copy rows</button>
    </>}>
    <label className="stack">Record in this changeset
      <select aria-label="Copy from record" value={source} onChange={event => setSource(event.target.value)}>
        <option value="">{loaded ? `${loaded.name} (from ERPNext)` : '—'}</option>
        {sources.map(entry => <option key={entry.key} value={entry.key}>{entryLabel(entry, schema)} · {plural(rowsOf(entry, table).length, 'row')}</option>)}
      </select></label>
    <div className="bulk-row">
      <input aria-label="Record name in ERPNext" placeholder={`Or a ${doctype} name in ERPNext`} value={remote}
        onChange={event => setRemote(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && remote.trim()) fetchRemote(); }} />
      <button type="button" disabled={!remote.trim() || busy} onClick={fetchRemote}>Load</button>
    </div>
    {error && <p className="msg-error">{error}</p>}
    <fieldset className="choice">
      <legend>How</legend>
      <label><input type="radio" name="copy-mode" checked={mode === 'replace'} onChange={() => setMode('replace')} /> Replace the rows</label>
      <label><input type="radio" name="copy-mode" checked={mode === 'append'} onChange={() => setMode('append')} /> Add the rows it doesn't have</label>
    </fieldset>
    {targets.length > 1 && <p className="muted small">Copies to the {plural(receiving.length, 'checked record')}.</p>}
  </Dialog>;
}

/**
 * Pick rows (A4): search the linked DocType with filters, tick results, and add one row per pick.
 * Records the table already links to are marked and skipped.
 */
export function PickRowsDialog({ api, doctype, table, targetKey, entries, schema, ensureSchema, doctypes, onApply, onClose }) {
  const field = tableField(doctype, table, schema);
  const child = doctypeOf(schema, field?.options);
  const links = pickableLinks(child?.fields).filter(link => doctypes.includes(link.options));
  const [linkField, setLinkField] = useState(links[0]?.fieldname || '');
  const link = links.find(item => item.fieldname === linkField);
  const target = link?.options;
  const [targetMeta, setTargetMeta] = useState(null);
  const [txt, setTxt] = useState('');
  const [conditions, setConditions] = useState([{ field: '', values: '' }]);
  const [results, setResults] = useState({ rows: [], more: false, page: 0, fields: [] });
  const [picked, setPicked] = useState(() => new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const entry = entries.find(item => item.key === targetKey);
  const have = useMemo(() => new Set(rowsOf(entry, table).map(row => row?.[linkField]).filter(Boolean)), [entry, table, linkField]);

  useEffect(() => {
    if (!target) return;
    let live = true;
    ensureSchema([target]).then(next => { if (live) setTargetMeta(doctypeOf(next, target)); }, () => {});
    return () => { live = false; };
  }, [target, ensureSchema]);
  const filterable = (targetMeta?.fields || []).filter(item => !TABLE_TYPES.has(item.fieldtype) && !['Section Break', 'Column Break', 'Tab Break', 'HTML', 'Button'].includes(item.fieldtype));

  const find = async (page = 0) => {
    if (!target) return;
    setBusy(true); setError('');
    try {
      const data = await api.search(target, { txt, filters: filtersFrom(conditions), page, pageLength: 100 });
      setResults(previous => ({ rows: page ? [...previous.rows, ...data.rows] : data.rows, more: data.more, page, fields: data.fields || [] }));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  };
  useEffect(() => { setResults({ rows: [], more: false, page: 0, fields: [] }); setPicked(new Set()); if (target) find(0); }, [target]); // eslint-disable-line react-hooks/exhaustive-deps

  const fresh = results.rows.filter(row => !have.has(row.name));
  const toggle = name => setPicked(previous => { const next = new Set(previous); if (next.has(name)) next.delete(name); else next.add(name); return next; });
  const allPicked = fresh.length > 0 && fresh.every(row => picked.has(row.name));
  const apply = () => {
    const { rows, added, skipped } = pickRows(rowsOf(entry, table), linkField, [...picked]);
    onApply([{ key: targetKey, field: table, value: rows }], `Pick ${plural(added, 'row')} into ${field?.label || table}`, skipped);
  };
  const setCondition = (i, change) => setConditions(list => list.map((item, at) => (at === i ? { ...item, ...change } : item)));

  if (!links.length) {
    return <Dialog title="Pick rows" wide={false} onClose={onClose} footer={<button type="button" onClick={onClose}>Close</button>}>
      <p className="muted">This table has no link the Studio can search.</p>
    </Dialog>;
  }
  return <Dialog title={`Pick rows into ${field?.label || table}`} busy={busy && !results.rows.length} onClose={onClose}
    footer={<>
      <span className="muted small">{picked.size ? `${plural(picked.size, 'row')} to add` : 'Tick the records to add'}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!picked.size} onClick={apply}>Add {plural(picked.size, 'row')}</button>
    </>}>
    <form className="pick-form" onSubmit={event => { event.preventDefault(); find(0); }}>
      {links.length > 1 && <label>Rows link to <select aria-label="Link column" value={linkField} onChange={event => setLinkField(event.target.value)}>
        {links.map(item => <option key={item.fieldname} value={item.fieldname}>{item.label || item.fieldname} → {item.options}</option>)}
      </select></label>}
      <input type="search" aria-label={`Search ${target}`} placeholder={`Search ${target}`} value={txt} onChange={event => setTxt(event.target.value)} />
      {conditions.map((condition, i) => <span key={i} className="pick-filter">
        <select aria-label={`Filter ${i + 1} field`} value={condition.field} onChange={event => setCondition(i, { field: event.target.value })}>
          <option value="">Filter by…</option>
          {filterable.map(item => <option key={item.fieldname} value={item.fieldname}>{item.label || item.fieldname}</option>)}
        </select>
        <input aria-label={`Filter ${i + 1} values`} placeholder="value, or a, b, c" value={condition.values} onChange={event => setCondition(i, { values: event.target.value })} />
      </span>)}
      <button type="button" className="link" onClick={() => setConditions(list => [...list, { field: '', values: '' }])}>+ Filter</button>
      <button type="submit" disabled={busy}>Find</button>
    </form>
    {error && <p className="msg-error">{error}</p>}
    <table className="pick-table">
      <thead><tr>
        <th><input type="checkbox" aria-label="Pick all shown" checked={allPicked} disabled={!fresh.length}
          onChange={() => setPicked(previous => { const next = new Set(previous); for (const row of fresh) { if (allPicked) next.delete(row.name); else next.add(row.name); } return next; })} /></th>
        <th>{target}</th>{results.fields.map(name => <th key={name}>{name}</th>)}
      </tr></thead>
      <tbody>{results.rows.map(row => {
        const already = have.has(row.name);
        return <tr key={row.name} className={already ? 'is-present' : ''}>
          <td><input type="checkbox" aria-label={`Pick ${row.name}`} disabled={already} checked={already || picked.has(row.name)} onChange={() => toggle(row.name)} /></td>
          <td>{row.name}{already && <span className="muted small"> · already in the table</span>}</td>
          {results.fields.map(name => <td key={name} className="muted">{String(row[name] ?? '')}</td>)}
        </tr>;
      })}</tbody>
    </table>
    {!results.rows.length && !busy && <p className="muted">Nothing found.</p>}
    {results.more && <button type="button" disabled={busy} onClick={() => find(results.page + 1)}>Load more</button>}
  </Dialog>;
}

/**
 * One table across many records (A2): every row of `table` from the chosen records in one sheet,
 * with the record as the first column. Paste, fill down and add rows as in any table; Apply puts
 * each row back on its record.
 */
export function TableAcrossDialog({ doctype, table, keys, entries, schema, onApply, onClose }) {
  const field = tableField(doctype, table, schema);
  const child = doctypeOf(schema, field?.options);
  const chosen = useMemo(() => keys.map(key => entries.find(entry => entry.key === key)).filter(Boolean), [keys, entries]);
  const [rows, setRows] = useState(() => flatten(chosen, table));
  const cols = useMemo(() => columnsFor(child), [child]);
  const names = useMemo(() => new Map(chosen.map(entry => [entry.key, entryLabel(entry, schema)])), [chosen, schema]);
  const edits = useMemo(() => unflatten(chosen, table, rows), [chosen, table, rows]);
  const lead = useMemo(() => ({
    header: doctype.replace(/^ilL-/, ''),
    render: (row, i) => <select aria-label={`Record of row ${i + 1}`} value={row[RECORD] || ''}
      onChange={event => setRows(list => list.map((item, at) => (at === i ? { ...item, [RECORD]: event.target.value } : item)))}>
      {!row[RECORD] && <option value="">(as above)</option>}
      {chosen.map(entry => <option key={entry.key} value={entry.key}>{names.get(entry.key)}</option>)}
    </select>,
  }), [chosen, names, doctype]);

  return <Dialog title={`${field?.label || table} across ${plural(chosen.length, 'record')}`} onClose={onClose}
    footer={<>
      <span className="muted small">{edits.length ? `${plural(edits.length, 'record')} will change` : 'No changes yet'}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!edits.length} onClick={() => onApply(edits, `Edit ${field?.label || table} across ${plural(edits.length, 'record')}`)}>
        Apply to {plural(edits.length, 'record')}</button>
    </>}>
    {!child ? <p className="muted">The {field?.options || table} table is not in the schema.</p>
      : <SheetTable rows={rows} cols={cols} onChange={setRows} label={field?.label || table} lead={lead} layoutKey={field?.options}
        blank={i => ({ [RECORD]: (rows[i] || rows[rows.length - 1])?.[RECORD] || chosen[0]?.key })} />}
    <p className="muted small">New rows take the record of the row next to them. Change a row's record in the first column.</p>
  </Dialog>;
}

/**
 * D6: one field set on the open records of several DocTypes at once, like is_active on a
 * family's template, Webflow product and items. Each DocType can be left out.
 */
export function FieldAcrossDialog({ entries, schema, initialField = '', onApply, onClose }) {
  const counts = useMemo(() => {
    const out = {};
    for (const entry of entries) if (entry.values) out[entry.doctype] = (out[entry.doctype] || 0) + 1;
    return out;
  }, [entries]);
  const fields = useMemo(() => sharedFields(schema, Object.keys(counts)), [schema, counts]);
  const [field, setField] = useState(() => (fields.find(item => item.fieldname === initialField) || fields.find(item => item.fieldname === 'is_active') || fields[0])?.fieldname || '');
  const meta = fields.find(item => item.fieldname === field);
  const blank = item => (item?.fieldtype === 'Check' ? 1 : '');
  const [value, setValue] = useState(() => blank(meta));
  const [left, setLeft] = useState(() => new Set());
  const doctypes = (meta?.doctypes || []).filter(doctype => !left.has(doctype));
  const plan = useMemo(() => acrossEdits(entries, field, value, doctypes), [entries, field, value, doctypes.join('\n')]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = next => { setField(next); setValue(blank(fields.find(item => item.fieldname === next))); setLeft(new Set()); };
  const toggle = doctype => setLeft(previous => {
    const next = new Set(previous);
    if (next.has(doctype)) next.delete(doctype); else next.add(doctype);
    return next;
  });
  const label = meta ? `Set ${meta.label} across ${plural(plan.edits.length, 'record')}` : '';

  return <Dialog title="Set a field across DocTypes" onClose={onClose} wide={false}
    footer={<>
      <span className="muted small">{meta ? `${plural(plan.edits.length, 'record')} will change${plan.same ? `; ${plan.same} already set` : ''}` : ''}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!plan.edits.length || value === '' || value === null} onClick={() => onApply(plan.edits, label)}>
        Set on {plural(plan.edits.length, 'record')}</button>
    </>}>
    {!fields.length ? <p className="muted">The open DocTypes share no field a person can set. Open records of two or more DocTypes first.</p> : <>
      <label className="stack">Field <select aria-label="Field" value={field} onChange={event => pick(event.target.value)}>
        {fields.map(item => <option key={item.fieldname} value={item.fieldname}>{item.label} ({item.fieldname}) · {plural(item.doctypes.length, 'DocType')}</option>)}
      </select></label>
      {meta && <label className="stack across-value">Value <FieldInput field={{ ...meta, label: meta.label }} value={value} onChange={setValue} label="Value" /></label>}
      {meta && <fieldset className="across-doctypes">
        <legend>On the open records of</legend>
        {meta.doctypes.map(doctype => <label key={doctype} className="check-row">
          <input type="checkbox" checked={!left.has(doctype)} onChange={() => toggle(doctype)} />
          {' '}{doctype.replace(/^ilL-/, '')} <span className="muted">· {plural(counts[doctype] || 0, 'record')}{plan.byDoctype[doctype] ? `, ${plan.byDoctype[doctype]} to change` : ''}</span>
        </label>)}
      </fieldset>}
      <p className="muted small">Only records open in this changeset change. Ctrl+Z undoes it.</p>
    </>}
  </Dialog>;
}

/**
 * A5: a JSON list in one cell (allowed_values_json, attribute_options_json) edited as rows:
 * value, label, code, is default, and any other keys the list already has. A cell that isn't a
 * flat list says why and keeps the text editor.
 */
export function JsonListDialog({ field, value, onSave, onClose }) {
  const parsed = useMemo(() => readJsonList(value), [value]);
  const [rows, setRows] = useState(() => (parsed.ok ? parsed.rows : []));
  const [extra, setExtra] = useState('');
  const [columns, setColumns] = useState(() => (parsed.ok ? parsed.columns : []));
  const cols = useMemo(() => columns.map(key => ({ key, label: key.replace(/_/g, ' '), fieldtype: jsonColumnType(parsed.ok ? parsed.rows : [], key) })), [columns, parsed]);
  const name = field.label || field.fieldname;
  const addColumn = event => {
    event.preventDefault();
    const key = extra.trim().toLowerCase().replace(/[^a-z0-9_]+/g, '_');
    if (key && !columns.includes(key)) setColumns([...columns, key]);
    setExtra('');
  };
  return <Dialog title={`${name} as rows`} onClose={onClose}
    footer={<>
      <span className="muted small">{parsed.ok ? `${plural(rows.length, 'row')}; empty rows are left out` : ''}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!parsed.ok} onClick={() => onSave(writeJsonList(rows, columns, value, parsed.plain))}>Use these rows</button>
    </>}>
    {!parsed.ok ? <p className="msg-error">{parsed.error}</p> : <>
      <SheetTable rows={rows} cols={cols} onChange={setRows} label={name} layoutKey={`json:${field.fieldname}`} />
      {!parsed.plain && <form className="view-save json-add" onSubmit={addColumn}>
        <input aria-label="New key" placeholder="Add a key, like sort_order" value={extra} onChange={event => setExtra(event.target.value)} />
        <button type="submit" disabled={!extra.trim()}>Add key</button>
      </form>}
      <p className="muted small">Saved back as JSON in the cell. A Webflow product that calculates its configurator may rebuild this list when it is saved.</p>
    </>}
  </Dialog>;
}
