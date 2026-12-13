// Standard sets (speed PDR B1-B3): apply a set to records, save a record's rows as a set, and show
// how far a record has drifted from its sets.
// Loaded on first use.
import { useEffect, useMemo, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { label as entryLabel } from './changeset-model.js';
import { TABLE_TYPES } from './grid-model.js';
import { doctypeOf, identity } from './schema-model.js';
import { closestSets, defaultKeys, driftText, familyOf, planSet, setFromRecords, setFromTable, setKeys, usesFamily } from './set-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const short = doctype => String(doctype || '').replace(/^ilL-/, '');
const nameOf = (entry, schema) => (entry.kind === 'existing' ? entry.rename || entry.name : identity(entry.doctype, entry.values, schema));
const cellText = value => (value === undefined || value === null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value));

// Sets per DocType, their bodies and the rows bound to a record, kept for a minute so stepping
// through records stays quick. Saving a set forgets them.
const TTL = 60_000;
const cache = new Map();
const cached = (key, load) => {
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < TTL) return hit.promise;
  const promise = load();
  promise.catch(() => cache.delete(key));
  cache.set(key, { at: Date.now(), promise });
  return promise;
};
async function setsFor(api, doctype) {
  const list = await cached(`list\n${doctype}`, () => api.recipeList({ kind: 'Set', doctype }));
  return Promise.all(list.map(async row => ({ name: row.name, label: row.recipe_name,
    body: (await cached(`body\n${row.name}`, () => api.recipe(row.name))).body || {} })));
}

/** Relationship rows bound to `names`: the site's, as changed or deactivated in the workspace, plus new ones. */
function boundRows(remote, body, names, entries) {
  const open = new Map(entries.filter(entry => entry.kind === 'existing' && entry.doctype === body.doctype).map(entry => [entry.name, entry]));
  const kept = remote.flatMap(row => {
    const entry = open.get(row.name);
    if (!entry) return [row];
    return entry.deactivate ? [] : [{ ...row, ...entry.values, name: row.name }];
  });
  const local = entries.filter(entry => entry.kind === 'new' && entry.doctype === body.doctype && names.includes(entry.values?.[body.bind])).map(entry => entry.values);
  return [...kept, ...local];
}
const rowText = (set, row) => setKeys(set).map(key => cellText(row[key])).filter(Boolean).join(' · ') || cellText(row.name);

function SetRows({ set }) {
  const columns = [...new Set([...setKeys(set), ...(set.rows || []).flatMap(row => Object.keys(row))])];
  return <div className="sheet-scroll"><table className="pick-table">
    <thead><tr>{columns.map(column => <th key={column}>{column}</th>)}</tr></thead>
    <tbody>{(set.rows || []).map((row, i) => <tr key={i}>{columns.map(column => <td key={column}>{cellText(row[column])}</td>)}</tr>)}</tbody>
  </table></div>;
}

/** B1: pick a set for the target DocType and add its rows to every target, skipping rows they have. */
export function ApplySetDialog({ api, doctype, keys, entries, schema, onAddRecords, onEdit, onBringInLine = null, onUsed = null, initialSet = '', onClose }) {
  const [list, setList] = useState(null);
  const [chosen, setChosen] = useState('');
  const [set, setSet] = useState(null);
  const [existing, setExisting] = useState({ rows: [], ready: false });
  const [family, setFamily] = useState('');
  const [exact, setExact] = useState(false);
  const [error, setError] = useState('');
  const targets = useMemo(() => keys.map(key => entries.find(entry => entry.key === key)).filter(Boolean)
    .map(entry => ({ key: entry.key, name: nameOf(entry, schema), entry })), [keys, entries, schema]);

  useEffect(() => {
    api.recipeList({ kind: 'Set', doctype }).then(rows => { setList(rows); const first = rows.find(row => row.name === initialSet) || rows[0]; if (first) setChosen(first.name); }, failure => setError(failure.message));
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
      const remote = names.length ? await api.relatedRows(body.doctype, body.bind, names, [...setKeys(body), 'is_active']) : { rows: [] };
      if (live) setExisting({ rows: boundRows(remote.rows, body, names, entries), ready: true });
    }).catch(failure => { if (live) setError(failure.message); });
    return () => { live = false; };
  }, [api, chosen]); // eslint-disable-line react-hooks/exhaustive-deps

  const plan = set && existing.ready
    ? planSet(set, targets.map(target => ({ ...target, rows: set.shape === 'table' ? target.entry.values?.[set.table] : undefined })), { existing: existing.rows, family: family.trim(), exact })
    : null;
  // Rows added and taken out: kept table rows are the record's own row objects.
  const tally = { adds: plan?.creates.length || 0, drops: plan?.removes.length || 0 };
  for (const edit of plan?.edits || []) {
    const current = targets.find(target => target.key === edit.key)?.entry.values?.[set.table] || [];
    const kept = edit.value.filter(row => current.includes(row)).length;
    tally.adds += edit.value.length - kept;
    tally.drops += current.length - kept;
  }
  const { adds, drops } = tally;
  const summary = list?.find(row => row.name === chosen);
  const apply = () => {
    const label = `${exact ? 'Bring in line with' : 'Apply'} set ${summary?.recipe_name || ''}`.trim();
    onUsed?.(chosen);
    if (exact && onBringInLine) { onBringInLine({ edits: plan.edits, creates: plan.creates, removes: plan.removes }, label); return; }
    if (plan.edits.length) onEdit(plan.edits, { label });
    if (plan.creates.length) onAddRecords(plan.creates, label);
    else onClose();
  };
  const example = set && targets[0]?.name ? familyOf(set, targets[0].name) : '';

  return <Dialog title={`Apply a set to ${plural(targets.length, short(doctype))}`} onClose={onClose}
    footer={<>
      <span className="muted small">{plan ? `${plural(adds, 'row')} to add${drops ? `, ${drops} to take out` : ''}${plan.skipped ? `; ${plan.skipped} already there` : ''}` : ''}</span>
      <button type="button" onClick={onClose}>Cancel</button>
      <button type="button" className="primary" disabled={!plan || !(adds + drops)} onClick={apply}>
        {drops ? `Add ${adds}, take out ${drops}` : `Add ${plural(adds, 'row')}`}</button>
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
      {onBringInLine && <label><input type="checkbox" checked={exact} onChange={event => setExact(event.target.checked)} /> Bring in line: also take out rows the set doesn't have
        {set.shape === 'table' ? ' (they are dropped from the table)' : ' (those records are deactivated)'}</label>}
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
      cache.clear();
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

/**
 * B3: under an open record, the set closest to it for each kind of rows ("Driver eligibility:
 * matches Universal Dimming 24V", or "2 missing, 1 extra against …"), with the differences and
 * Bring in line, which adds what is missing and deactivates or drops the rest.
 */
export function SetDrift({ api, entry, entries, schema, readOnly, onBringInLine, onUsed = null }) {
  const [found, setFound] = useState(null);
  const [shown, setShown] = useState('');
  const name = entry.kind === 'existing' ? entry.rename || entry.name : '';
  const doctype = entry.doctype;
  useEffect(() => {
    setShown('');
    if (!name) { setFound(null); return undefined; }
    let live = true;
    const timer = setTimeout(async () => {
      try {
        const sets = await setsFor(api, doctype);
        const groups = new Map();
        for (const set of sets) {
          if (set.body.shape !== 'records') continue;
          const group = `${set.body.doctype}\n${set.body.bind}`;
          groups.set(group, [...new Set([...(groups.get(group) || []), ...setKeys(set.body)])]);
        }
        const remote = {};
        await Promise.all([...groups].map(async ([group, fields]) => {
          const [related, bind] = group.split('\n');
          remote[group] = (await cached(`rows\n${group}\n${name}`, () => api.relatedRows(related, bind, [name], [...fields, 'is_active']))).rows;
        }));
        if (live) setFound({ key: `${doctype}\n${name}`, sets, remote });
      } catch { if (live) setFound(null); }
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [api, doctype, name]);

  const tables = useMemo(() => new Map((doctypeOf(schema, doctype)?.fields || []).filter(field => TABLE_TYPES.has(field.fieldtype)).map(field => [field.fieldname, field])), [schema, doctype]);
  const results = useMemo(() => {
    if (!found || found.key !== `${doctype}\n${name}`) return [];
    return closestSets(found.sets, name, body => {
      if (body.shape === 'table') return tables.has(body.table) ? entry.values?.[body.table] || [] : null;
      const remote = found.remote[`${body.doctype}\n${body.bind}`];
      return remote ? boundRows(remote, body, [name], entries) : null;
    });
  }, [found, doctype, name, tables, entry, entries]);
  if (!results.length) return null;

  const bring = (set, what) => {
    const body = set.body;
    const existing = body.shape === 'records' ? boundRows(found.remote[`${body.doctype}\n${body.bind}`] || [], body, [name], entries) : [];
    onUsed?.(set.name);
    const plan = planSet(body, [{ key: entry.key, name, rows: body.shape === 'table' ? entry.values?.[body.table] || [] : undefined }], { existing, exact: true });
    onBringInLine({ edits: plan.edits, creates: plan.creates, removes: plan.removes }, `Bring ${what} in line with ${set.label}`);
  };

  return <section className="set-drift" aria-label="Standard sets">
    {results.map(({ group, set, drift }) => {
      const what = set.body.shape === 'table' ? `${tables.get(set.body.table)?.label || set.body.table} table` : `${short(set.body.doctype)} records`;
      const ok = !drift.missing.length && !drift.extra.length;
      const open = shown === group;
      return <div key={group} className={`drift-row${ok ? ' is-ok' : ''}`}>
        <span className="drift-text"><b>{what}</b>: {ok ? <>matches <i>{set.label}</i></> : <>{driftText(drift)} against <i>{set.label}</i></>}</span>
        {!ok && <button type="button" className="link" aria-expanded={open} onClick={() => setShown(open ? '' : group)}>{open ? 'Hide' : 'Show'}</button>}
        {!ok && !readOnly && onBringInLine && <button type="button" onClick={() => bring(set, what)}
          title="Add the rows the set has and take out the rest; review before applying">Bring in line</button>}
        {open && <ul className="drift-list">
          {drift.missing.map((row, i) => <li key={`m${i}`} className="drift-missing">+ {rowText(set.body, row)}</li>)}
          {drift.extra.map((row, i) => <li key={`x${i}`} className="drift-extra">− {rowText(set.body, row)}</li>)}
        </ul>}
      </div>;
    })}
  </section>;
}
