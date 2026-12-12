// The Studio's editor state and the changeset operations it saves (PDR 6.1, 7.2).
//
// The state is a list of entries, one per record in the workspace:
//   { key, doctype, kind: 'existing' | 'new', name, modified, base, values, deactivate, rename? }
// plus `bulk`: "Set field where…" changes, [{ key, doctype, filters, set, expected }], which the
// server expands into one update per matching record.
// `base` is the record as loaded from ERPNext (existing records only) and `values` is the record as
// edited. Operations are derived from the difference, so reverting a cell is just setting it back.
// Everything here is pure and returns new objects, so undo can keep snapshots.
import { TABLE_TYPES } from './grid-model.js';
import { blankValues, deactivateField, doctypeOf, identity } from './schema-model.js';

export const UI_VERSION = 1;

export function emptyState() {
  return { seq: 0, records: [], bulk: [] };
}

const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0);

/** Compare values the way ops.norm does: empty is empty, 4 == 4.0, true == 1. */
export function norm(value) {
  if (isEmpty(value)) return null;
  if (typeof value === 'boolean') return value ? 1 : 0;
  if (Array.isArray(value)) return value.map(row => (isRecord(row) ? normRow(row) : norm(row)));
  if (isRecord(value)) return normRow(value);
  return value;
}

function normRow(row) {
  const out = {};
  for (const key of Object.keys(row).sort()) {
    const value = norm(row[key]);
    if (value !== null) out[key] = value;
  }
  return out;
}

export const same = (a, b) => JSON.stringify(norm(a)) === JSON.stringify(norm(b));

/** Set or clear (on '', null or undefined) one field, returning a new record. */
export function setValue(record, field, value) {
  const next = { ...(isRecord(record) ? record : {}) };
  if (value === '' || value === undefined || value === null) delete next[field]; else next[field] = value;
  return next;
}

/** A record without empty values, as a create operation sends it. Child rows are cleaned too. */
export function clean(record) {
  const out = {};
  for (const [key, value] of Object.entries(record || {})) {
    if (isEmpty(value)) continue;
    out[key] = Array.isArray(value) ? value.map(row => (isRecord(row) ? clean(row) : row)) : value;
  }
  return out;
}

function nextKey(state) {
  const seq = state.seq + 1;
  return { seq, key: `r${seq}` };
}

export function find(state, key) {
  return state.records.find(entry => entry.key === key) || null;
}

export function findExisting(state, doctype, name) {
  return state.records.find(entry => entry.kind === 'existing' && entry.doctype === doctype && entry.name === name) || null;
}

/**
 * Add records loaded by api.load ({name, modified, record} or {name, error}) as existing entries.
 * Records already in the workspace are left as they are. Returns { state, added, skipped, failed }.
 */
export function addExisting(state, doctype, loaded) {
  let next = state;
  const added = [];
  const skipped = [];
  const failed = [];
  for (const row of loaded || []) {
    if (row.error) { failed.push({ doctype, name: row.name, error: row.error }); continue; }
    const present = findExisting(next, doctype, row.name);
    if (present) { skipped.push(present.key); continue; }
    const { seq, key } = nextKey(next);
    const record = structuredClone(row.record || {});
    next = { ...next, seq, records: [...next.records, {
      key, doctype, kind: 'existing', name: row.name, modified: row.modified || null,
      base: record, values: structuredClone(record), deactivate: false,
    }] };
    added.push(key);
  }
  return { state: next, added, skipped, failed };
}

/** Add a new record with the DocType's static defaults plus `values`. Returns { state, key }. */
export function addNew(state, doctype, schema, values = {}) {
  const { seq, key } = nextKey(state);
  const entry = { key, doctype, kind: 'new', name: null, modified: null, base: null,
    values: { ...blankValues(doctype, schema), ...values }, deactivate: false };
  return { state: { ...state, seq, records: [...state.records, entry] }, key };
}

function update(state, key, change) {
  return { ...state, records: state.records.map(entry => (entry.key === key ? change(entry) : entry)) };
}

/** Apply [{key, field, value}] edits in one step (typing, paste, fill down, set field). */
export function edit(state, edits) {
  const byKey = new Map();
  for (const item of edits) {
    if (!byKey.has(item.key)) byKey.set(item.key, []);
    byKey.get(item.key).push(item);
  }
  return { ...state, records: state.records.map(entry => {
    const changes = byKey.get(entry.key);
    if (!changes) return entry;
    let values = entry.values;
    for (const { field, value } of changes) values = setValue(values, field, value);
    return { ...entry, values };
  }) };
}

export function revertField(state, key, field) {
  return update(state, key, entry => (entry.kind === 'existing'
    ? { ...entry, values: setValue(entry.values, field, structuredClone(entry.base?.[field])) } : entry));
}

export function revertRecord(state, key) {
  return update(state, key, ({ rename: _rename, ...entry }) => (entry.kind === 'existing'
    ? { ...entry, values: structuredClone(entry.base || {}), deactivate: false } : entry));
}

/** Rename an existing record to `name` (System Managers, D6); an empty name or the old one undoes it. */
export function setRename(state, key, name) {
  const next = String(name || '').trim();
  return update(state, key, entry => {
    if (entry.kind !== 'existing') return entry;
    const { rename: _old, ...rest } = entry;
    return next && next !== entry.name ? { ...rest, rename: next } : rest;
  });
}

/** Add a "Set field where…" change. Returns { state, key }. */
export function addBulk(state, { doctype, filters, set, expected }) {
  const { seq, key } = nextKey(state);
  return { state: { ...state, seq, bulk: [...(state.bulk || []), { key, doctype, filters, set, expected }] }, key };
}

export function removeBulk(state, key) {
  return { ...state, bulk: (state.bulk || []).filter(item => item.key !== key) };
}

export function setDeactivate(state, key, on) {
  return update(state, key, entry => (entry.kind === 'existing' ? { ...entry, deactivate: Boolean(on) } : entry));
}

export function remove(state, keys) {
  const drop = new Set(Array.isArray(keys) ? keys : [keys]);
  return { ...state, records: state.records.filter(entry => !drop.has(entry.key)) };
}

/** Top-level fields of an existing record whose value differs from what was loaded. */
export function changedFields(entry) {
  if (entry.kind !== 'existing') return [];
  const keys = new Set([...Object.keys(entry.base || {}), ...Object.keys(entry.values || {})]);
  return [...keys].filter(key => !same(entry.base?.[key], entry.values?.[key])).sort();
}

/** 'new' | 'deactivating' | 'modified' | 'renamed' | 'existing'. */
export function status(entry) {
  if (entry.kind === 'new') return 'new';
  if (entry.deactivate) return 'deactivating';
  if (changedFields(entry).length) return 'modified';
  return entry.rename ? 'renamed' : 'existing';
}

export const isChanged = entry => status(entry) !== 'existing';

/** The name to show for a record: its ERPNext name, its future name, or "New <DocType>". */
export function label(entry, schema) {
  if (entry.kind === 'existing') return entry.rename ? `${entry.name} → ${entry.rename}` : entry.name;
  return identity(entry.doctype, entry.values, schema) || `New ${entry.doctype}`;
}

/** The changeset operations for the workspace, in workspace order (the server orders them). */
export function toOps(state, schema) {
  const ops = [];
  for (const entry of state.records) {
    if (entry.kind === 'new') {
      ops.push({ id: entry.key, op: 'create', doctype: entry.doctype, values: clean(entry.values) });
      continue;
    }
    if (entry.rename) {
      ops.push({ id: `${entry.key}/rename`, op: 'rename', doctype: entry.doctype, name: entry.name, new_name: entry.rename, base_modified: entry.modified || undefined });
    }
    const changed = changedFields(entry);
    const off = entry.deactivate ? deactivateField(entry.doctype, schema) : null;
    if (!changed.length && !off) continue;
    if (!changed.length) {
      ops.push({ id: entry.key, op: 'deactivate', doctype: entry.doctype, name: entry.name, base_modified: entry.modified || undefined });
      continue;
    }
    const tableFields = new Set((doctypeOf(schema, entry.doctype)?.fields || [])
      .filter(field => TABLE_TYPES.has(field.fieldtype)).map(field => field.fieldname));
    const set = {};
    const base = {};
    const tables = {};
    for (const field of changed) {
      if (tableFields.has(field)) {
        tables[field] = { rows: (entry.values[field] || []).map(row => clean(row)), base: entry.base?.[field] || [] };
      } else {
        set[field] = isEmpty(entry.values[field]) ? '' : entry.values[field];
        base[field] = isEmpty(entry.base?.[field]) ? null : entry.base[field];
      }
    }
    if (off && !(off.fieldname in set)) {
      set[off.fieldname] = off.value;
      base[off.fieldname] = entry.base?.[off.fieldname] ?? null;
    }
    const op = { id: entry.key, op: 'update', doctype: entry.doctype, name: entry.name, base_modified: entry.modified || undefined, set, base };
    if (Object.keys(tables).length) op.tables = tables;
    ops.push(op);
  }
  for (const item of state.bulk || []) {
    ops.push({ id: item.key, op: 'update_where', doctype: item.doctype, filters: item.filters, set: item.set,
      ...(Number.isInteger(item.expected) ? { expected: item.expected } : {}) });
  }
  return ops;
}

export function counts(state) {
  const result = { create: 0, update: 0, deactivate: 0, rename: 0, bulk: (state.bulk || []).length, total: 0 };
  for (const entry of state.records) {
    const kind = status(entry);
    if (kind === 'new') result.create += 1;
    else if (kind === 'modified') result.update += 1;
    else if (kind === 'deactivating') result.deactivate += 1;
    if (entry.kind === 'existing' && entry.rename) result.rename += 1;
  }
  result.total = result.create + result.update + result.deactivate + result.rename + result.bulk;
  return result;
}

/** DocTypes in the workspace, in first-seen order, with how many records and changes each has. */
export function doctypeSummary(state) {
  const summary = new Map();
  for (const entry of state.records) {
    if (!summary.has(entry.doctype)) summary.set(entry.doctype, { doctype: entry.doctype, records: 0, changes: 0 });
    const row = summary.get(entry.doctype);
    row.records += 1;
    if (isChanged(entry)) row.changes += 1;
  }
  return [...summary.values()];
}

/**
 * Resolve a conflict on one field. 'theirs' takes ERPNext's newer value; 'mine' keeps the edit.
 * Either way the field's base becomes their value, so the server sees the choice as deliberate.
 */
export function resolveConflict(state, key, field, choice, theirs) {
  return update(state, key, entry => {
    const base = setValue(entry.base, field, structuredClone(theirs));
    const values = choice === 'theirs' ? setValue(entry.values, field, structuredClone(theirs)) : entry.values;
    return { ...entry, base, values };
  });
}

/**
 * Reload an existing record from ERPNext and keep the edits: the live record becomes the base and
 * every field changed in the workspace keeps its edited value.
 */
export function rebase(state, key, live) {
  return update(state, key, entry => {
    const changed = changedFields(entry);
    let values = structuredClone(live.record || {});
    for (const field of changed) values = setValue(values, field, structuredClone(entry.values[field]));
    return { ...entry, base: structuredClone(live.record || {}), values, modified: live.modified || entry.modified };
  });
}

/**
 * The editor state saved with the changeset (ui_json). Unchanged existing records are saved by name
 * only and loaded again when the changeset is opened, which keeps autosaves small.
 */
export function serialize(state, extra = {}) {
  return {
    v: UI_VERSION, seq: state.seq, ...extra, bulk: state.bulk || [],
    records: state.records.map(entry => (entry.kind === 'existing' && !isChanged(entry)
      ? { key: entry.key, doctype: entry.doctype, kind: 'existing', name: entry.name, reload: true }
      : entry)),
  };
}

/**
 * The state from a saved changeset. Returns { state, reload: {doctype: [names]}, ui }, where reload
 * lists the records to fetch again (see adoptLoaded). A changeset saved without editor state (made
 * through the API) is rebuilt from its operations.
 */
export function restore(ui, ops = []) {
  const reload = {};
  const want = (doctype, name) => { (reload[doctype] ||= []).includes(name) || reload[doctype].push(name); };
  if (ui && ui.v === UI_VERSION && Array.isArray(ui.records)) {
    const records = [];
    for (const entry of ui.records) {
      if (!entry || typeof entry.key !== 'string' || typeof entry.doctype !== 'string') continue;
      if (entry.reload) { want(entry.doctype, entry.name); records.push({ ...entry, base: null, values: null, pending: true }); continue; }
      records.push({ deactivate: false, ...entry });
    }
    const bulk = Array.isArray(ui.bulk) ? ui.bulk.filter(item => item && typeof item.key === 'string') : [];
    return { state: { seq: Number(ui.seq) || records.length + bulk.length, records, bulk }, reload, ui };
  }
  let state = emptyState();
  for (const op of ops || []) {
    if (op.op === 'update_where') { state = addBulk(state, op).state; continue; }
    const { seq, key } = nextKey(state);
    if (op.op === 'create') {
      state = { ...state, seq, records: [...state.records, { key, doctype: op.doctype, kind: 'new', name: null, modified: null, base: null, values: structuredClone(op.values || {}), deactivate: false }] };
      continue;
    }
    // A rename and an edit of the same record are one entry.
    const prior = state.records.find(entry => entry.kind === 'existing' && entry.doctype === op.doctype && entry.name === op.name);
    if (prior) {
      if (op.op === 'rename') prior.rename = op.new_name;
      else Object.assign(prior, { op, deactivate: op.op === 'deactivate', modified: op.base_modified || prior.modified });
      continue;
    }
    want(op.doctype, op.name);
    const entry = { key, doctype: op.doctype, kind: 'existing', name: op.name, modified: op.base_modified || null, base: null, values: null, deactivate: op.op === 'deactivate', pending: true };
    if (op.op === 'rename') entry.rename = op.new_name; else entry.op = op;
    state = { ...state, seq, records: [...state.records, entry] };
  }
  return { state, reload, ui: null };
}

/**
 * Fill in entries that restore() left pending, from api.load rows. Records saved with their own
 * base keep it; records rebuilt from an operation take the live record with the operation applied.
 * Records that no longer load are dropped and reported in `failed`.
 */
export function adoptLoaded(state, doctype, loaded) {
  const byName = new Map((loaded || []).map(row => [row.name, row]));
  const failed = [];
  const records = [];
  for (const entry of state.records) {
    if (!entry.pending || entry.doctype !== doctype || !byName.has(entry.name)) { records.push(entry); continue; }
    const row = byName.get(entry.name);
    if (row.error) { failed.push({ doctype, name: entry.name, error: row.error }); continue; }
    const live = structuredClone(row.record || {});
    let values = structuredClone(live);
    const base = structuredClone(live);
    const op = entry.op;
    if (op?.op === 'update') {
      for (const [field, value] of Object.entries(op.set || {})) {
        values = setValue(values, field, value);
        if (op.base && field in op.base) base[field] = op.base[field];
      }
      for (const [field, table] of Object.entries(op.tables || {})) {
        values = setValue(values, field, table.rows);
        if (table.base) base[field] = table.base;
      }
    }
    const { pending, op: _op, ...rest } = entry;
    records.push({ ...rest, base, values, modified: op ? entry.modified || row.modified : row.modified });
  }
  return { state: { ...state, records }, failed };
}

/** Rows of child records as the server sends them; used to compare a table cell with its base. */
export function tableChange(before = [], after = []) {
  const names = new Set(before.map(row => row?.name).filter(Boolean));
  const kept = new Set(after.map(row => row?.name).filter(name => name && names.has(name)));
  const added = after.filter(row => !row?.name || !names.has(row.name)).length;
  const removed = before.filter(row => row?.name && !kept.has(row.name)).length;
  const changed = after.filter(row => row?.name && names.has(row.name)
    && !same(row, before.find(other => other.name === row.name))).length;
  return { added, removed, changed };
}
