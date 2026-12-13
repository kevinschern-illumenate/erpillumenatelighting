// Standard sets (speed PDR B1, B2): apply a set to records, or save a record's rows as a set.
// Loaded on first use.
import { useEffect, useMemo, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { label as entryLabel } from './changeset-model.js';
import { TABLE_TYPES } from './grid-model.js';
import { doctypeOf, identity } from './schema-model.js';
import { defaultKeys, familyOf, planSet, setFromRecords, setFromTable, setKeys, usesFamily } from './set-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const short = doctype => String(doctype || '').replace(/^ilL-/, '');
const nameOf = (entry, schema) => (entry.kind === 'existing' ? entry.rename || entry.name : identity(entry.doctype, entry.values, schema));
const cellText = value => (value === undefined || value === null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value));

function SetRows({ set }) {
  const columns = [...new Set([...setKeys(set), ...(set.rows || []).flatMap(row => Object.keys(row))])];
  return <div className="sheet-scroll"><table className="pick-table">
    <thead><tr>{columns.map(column => <th key={column}>{column}</th>)}</tr></thead>
    <tbody>{(set.rows || []).map((row, i) => <tr key={i}>{columns.map(column => <td key={column}>{cellText(row[column])}</td>)}</tr>)}</tbody>
  </table></div>;
}

/** B1: pick a set for the target DocType and add its rows to every target, skipping rows they have. */
export function ApplySetDialog({ api, doctype, keys, entries, schema, onAddRecords, onEdit, onClose }) {
  const [list, setList] = useState(null);
  const [chosen, setChosen] = useState('');
  const [set, setSet] = useState(null);
  const [existing, setExisting] = useState({ rows: [], ready: false });
  const [family, setFamily] = useState('');
  const [error, setError] = useState('');
  const targets = useMemo(() => keys.map(key => entries.find(entry => entry.key === key)).filter(Boolean)
    .map(entry => ({ key: entry.key, name: nameOf(entry, schema), entry })), [keys, entries, schema]);

  useEffect(() => {
    api.recipeList({ kind: 'Set', doctype }).then(rows => { setList(rows); if (rows[0]) setChosen(rows[0].name); }, failure => setError(failure.message));
  }, [api, doctype]);
  useEffect(() => {
    if (!chosen) { setSet(null); return undefined; }
    let live = true;
    setSet(null); setExisting({ rows: [], ready: false }); setError('');
    api.recipe(chosen).then(async detail => {
      if (!live) return;
      const body = detail.body || {};
      setSet(body);
      if (body.shape !== 'records') { setExisting({ rows: [], ready: true }); return; }
      const names = targets.map(target => target.name).filter(Boolean);
      const local = entries.filter(entry => entry.doctype === body.doctype && !entry.deactivate && names.includes(entry.values?.[body.bind])).map(entry => entry.values);
      const remote = names.length ? await api.relatedRows(body.doctype, body.bind, names, setKeys(body)) : { rows: [] };
      if (live) setExisting({ rows: [...remote.rows, ...local], ready: true });
    }).catch(failure => { if (live) setError(failure.message); });
    return () => { live = false; };
  }, [api, chosen]); // eslint-disable-line react-hooks/exhaustive-deps

  const plan = set && existing.ready
    ? planSet(set, targets.map(target => ({ ...target, rows: set.shape === 'table' ? target.entry.values?.[set.table] : undefined })), { existing: existing.rows, family: family.trim() })
    : null;
  const adds = plan ? plan.creates.length + plan.edits.reduce((n, edit) => n + edit.value.length - ((targets.find(t => t.key === edit.key)?.entry.values?.[set.table] || []).length), 0) : 0;
  const summary = list?.find(row => row.name === chosen);
  const apply = () => {
    const label = `Apply set ${summary?.recipe_name || ''}`.trim();
    if (plan.edits.length) onEdit(plan.edits, { label });
    if (plan.creates.length) onAddRecords(plan.creates, label);
    else onClose();
  };
  const example = set && targets[0]?.name ? familyOf(set, targets[0].name) : '';

  return <Dialog title={`Apply a set to ${plural(targets.length, short(doctype))}`} onClose={onClose}
    footer={<>
      <span className="muted small">{plan ? `${plural(adds, 'row')} to add${plan.skipped ? `; ${plan.skipped} already there` : ''}` : ''}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!plan || !adds} onClick={apply}>Add {plural(adds, 'row')}</button>
    </>}>
    {error && <p className="msg-error">{error}</p>}
    {list && !list.length && <p className="muted">No sets for {doctype} yet. Open a record with the rows you want and use <b>Save rows as a set…</b></p>}
    {list?.length > 0 && <label className="stack">Set
      <select aria-label="Set" value={chosen} onChange={event => setChosen(event.target.value)}>
        {list.map(row => <option key={row.name} value={row.name}>{row.recipe_name} · {plural(row.record_count || 0, 'row')}{row.builtin ? ' · built-in' : ''}</option>)}
      </select></label>}
    {summary?.description && <p className="muted small">{summary.description}</p>}
    {set && <>
      <p className="muted small">{set.shape === 'table' ? `Adds rows to each record's ${set.table} table.` : `Adds ${short(set.doctype)} records bound by ${set.bind}.`} Rows a record already has are skipped.</p>
      {usesFamily(set) && <label className="stack">Family code for {'{family}'}
        <input aria-label="Family code" value={family} placeholder={example ? `From each name, e.g. ${example}` : 'Enter the family code'} onChange={event => setFamily(event.target.value)} /></label>}
      <SetRows set={set} />
    </>}
    {plan?.unnamed.length > 0 && <p className="msg-warning">{plural(plan.unnamed.length, 'new record')} without a name yet: name them first.</p>}
    {plan?.missingFamily.length > 0 && <p className="msg-warning">No family code for {plan.missingFamily.join(', ')}: enter one above.</p>}
    {set && !existing.ready && <p className="muted">Checking the rows they have…</p>}
  </Dialog>;
}

/** B2: save one record's child table, or the relationship records bound to it, as a set. */
export function SaveSetDialog({ api, entry, schema, entries, ensureSchema, onSaved, onClose }) {
  const meta = doctypeOf(schema, entry.doctype);
  const tables = (meta?.fields || []).filter(field => TABLE_TYPES.has(field.fieldtype) && Array.isArray(entry.values?.[field.fieldname]) && entry.values[field.fieldname].length);
  const [relations, setRelations] = useState([]);
  const [source, setSource] = useState(tables[0] ? `table:${tables[0].fieldname}` : '');
  const [rows, setRows] = useState(null);
  const [rowSchema, setRowSchema] = useState(null);
  const [name, setName] = useState('');
  const [shared, setShared] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const target = { doctype: entry.doctype, name: nameOf(entry, schema) };

  useEffect(() => {
    api.setSources(entry.doctype).then(list => {
      setRelations(list);
      if (!tables.length && list[0]) setSource(`rel:${list[0].doctype}:${list[0].bind}`);
    }, () => setRelations([]));
  }, [api, entry.doctype]); // eslint-disable-line react-hooks/exhaustive-deps

  const relation = source.startsWith('rel:') ? relations.find(item => `rel:${item.doctype}:${item.bind}` === source) : null;
  const table = source.startsWith('table:') ? tables.find(field => `table:${field.fieldname}` === source) : null;
  useEffect(() => {
    let live = true;
    setRows(null); setError('');
    if (table) {
      ensureSchema([entry.doctype]).then(next => { if (live) { setRowSchema(doctypeOf(next, table.options)); setRows(entry.values[table.fieldname]); } });
    } else if (relation && target.name) {
      ensureSchema([relation.doctype]).then(async next => {
        const fields = (doctypeOf(next, relation.doctype)?.fields || []).filter(field => !TABLE_TYPES.has(field.fieldtype)).map(field => field.fieldname);
        const remote = entry.kind === 'existing' ? await api.relatedRows(relation.doctype, relation.bind, [target.name], fields) : { rows: [] };
        const local = entries.filter(item => item.doctype === relation.doctype && item.kind === 'new' && item.values?.[relation.bind] === target.name).map(item => item.values);
        if (live) { setRowSchema(doctypeOf(next, relation.doctype)); setRows([...remote.rows, ...local]); }
      }).catch(failure => { if (live) setError(failure.message); });
    }
    return () => { live = false; };
  }, [source, relations]); // eslint-disable-line react-hooks/exhaustive-deps

  const body = useMemo(() => {
    if (!rows?.length) return null;
    if (table) return setFromTable(entry.doctype, table.fieldname, rows, defaultKeys(rowSchema?.fields));
    if (relation) return setFromRecords(relation, target, rows, defaultKeys(rowSchema?.fields, [relation.bind, relation.type_field]));
    return null;
  }, [rows, rowSchema]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    setBusy(true); setError('');
    try {
      const row = await api.saveRecipe({ recipe_name: name.trim(), kind: 'Set', body, shared: shared ? 1 : 0,
        description: `Saved from ${target.name || entryLabel(entry, schema)}.`, product_type: table ? table.label || table.fieldname : short(relation.doctype) });
      onSaved(row);
    } catch (failure) { setError(failure.message); setBusy(false); }
  };

  return <Dialog title="Save rows as a set" busy={busy} onClose={onClose}
    footer={<>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!body || !name.trim() || busy} onClick={save}>Save set</button>
    </>}>
    {error && <p className="msg-error">{error}</p>}
    {!tables.length && !relations.length && <p className="muted">{target.name || 'This record'} has no rows to save yet.</p>}
    <label className="stack">Rows
      <select aria-label="Rows to save" value={source} onChange={event => setSource(event.target.value)}>
        {tables.map(field => <option key={field.fieldname} value={`table:${field.fieldname}`}>{field.label || field.fieldname} table · {plural(entry.values[field.fieldname].length, 'row')}</option>)}
        {relations.map(item => <option key={`${item.doctype}:${item.bind}`} value={`rel:${item.doctype}:${item.bind}`}>{short(item.doctype)} records</option>)}
      </select></label>
    <label className="stack">Name
      <input aria-label="Set name" value={name} placeholder="e.g. Driver list: Universal Dimming 24V" onChange={event => setName(event.target.value)} /></label>
    <label><input type="checkbox" checked={shared} onChange={event => setShared(event.target.checked)} /> Share with every catalog publisher</label>
    {rows && !rows.length && <p className="muted">No rows found.</p>}
    {body && <>
      <p className="muted small">{plural(body.rows.length, 'row')}{body.tokens ? `; the family code ${target.name.split('-')[body.tokens.family.segment]} is saved as {family}` : ''}. Rows are told apart by {setKeys(body).join(', ')}.</p>
      <SetRows set={body} />
    </>}
  </Dialog>;
}
