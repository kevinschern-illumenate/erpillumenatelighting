// Standard sets (speed PDR B1, B2): apply a saved list of rows to many records, or save one record's
// rows as a set. Pure; the server's catalog_studio/sets.py describes the body and seeds the first sets.
import { stripIdentity } from './sheet-model.js';

const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
const same = (a, b) => (isEmpty(a) && isEmpty(b)) || String(a ?? '') === String(b ?? '');
const TOKEN = /\{family\}/g;

/** The keys that tell one row of the set from another: the set's own, or every field of its rows. */
export function setKeys(set) {
  if (Array.isArray(set.keys) && set.keys.length) return set.keys;
  return [...new Set((set.rows || []).flatMap(row => Object.keys(row)))];
}

/** {family} for a target, from segment `segment` of its name split on "-" (ILL-BN01-DW gives BN01). */
export function familyOf(set, name) {
  const segment = set.tokens?.family?.segment;
  if (segment === undefined || segment === null) return '';
  return String(name || '').split('-')[segment] || '';
}

export const usesFamily = set => JSON.stringify(set.rows || []).includes('{family}');

/** A set row for one target: {family} filled in. */
export function fillRow(row, family) {
  return Object.fromEntries(Object.entries(row).map(([key, value]) => [key, typeof value === 'string' ? value.replace(TOKEN, family) : value]));
}

const matches = (row, other, keys) => keys.every(key => same(row[key], other[key]));

/**
 * What applying `set` to `targets` ([{ key, name, rows? }]) adds.
 * - records sets: `existing` is the relationship rows the targets already have (from ERPNext and the
 *   changeset); returns `creates` ([{ doctype, values }]).
 * - table sets: each target's `rows` is its table; returns `edits` ([{ key, field, value }]).
 * `family` overrides {family} for every target; otherwise it comes from each target's name.
 * Rows a target already has (same keys) are skipped; targets without a name are reported.
 * With `exact` (Bring in line, B3) rows the set does not have are taken out too: table rows are
 * dropped and active relationship records come back in `removes` ([{ doctype, name }]) to deactivate.
 */
export function planSet(set, targets, { existing = [], family = '', exact = false } = {}) {
  const keys = setKeys(set);
  const creates = [];
  const edits = [];
  const removes = [];
  const unnamed = [];
  const missingFamily = [];
  let skipped = 0;
  for (const target of targets) {
    if (!target.name) { unnamed.push(target.key); continue; }
    const token = family || familyOf(set, target.name);
    if (usesFamily(set) && !token) { missingFamily.push(target.name); continue; }
    const rows = (set.rows || []).map(row => fillRow(row, token));
    if (set.shape === 'table') {
      const current = Array.isArray(target.rows) ? target.rows : [];
      const added = rows.filter(row => !current.some(other => matches(row, other, keys)));
      const kept = exact ? current.filter(other => rows.some(row => matches(row, other, keys))) : current;
      skipped += rows.length - added.length;
      if (added.length || kept.length < current.length) edits.push({ key: target.key, field: set.table, value: [...kept, ...added.map(row => structuredClone(row))] });
    } else {
      const have = existing.filter(row => row[set.bind] === target.name && isActive(row));
      for (const row of rows) {
        if (have.some(other => matches(row, other, keys))) { skipped += 1; continue; }
        const values = { ...row, [set.bind]: target.name };
        if (set.type_field) values[set.type_field] = set.for;
        creates.push({ doctype: set.doctype, values });
      }
      if (exact) {
        for (const other of have) if (other.name && !rows.some(row => matches(row, other, keys))) removes.push({ doctype: set.doctype, name: other.name });
      }
    }
  }
  return { creates, edits, removes, skipped, unnamed, missingFamily };
}

// A relationship record that is still in use (no Is Active field counts as active).
const isActive = row => row.is_active === undefined || row.is_active === null || Number(row.is_active) === 1;

/**
 * How a target's rows differ from a set (B3): { missing: [set rows it lacks], extra: [its rows the
 * set lacks] }. `rows` is the target's table (table sets) or its active relationship rows.
 */
export function setDrift(set, name, rows, family = '') {
  const keys = setKeys(set);
  const token = family || familyOf(set, name);
  const wanted = (set.rows || []).map(row => fillRow(row, token));
  const have = (rows || []).filter(row => set.shape === 'table' || isActive(row));
  return {
    missing: wanted.filter(row => !have.some(other => matches(row, other, keys))),
    extra: have.filter(other => !wanted.some(row => matches(row, other, keys))),
  };
}

/**
 * B3: the set closest to a record for each kind of rows sets fill (a child table, or relationship
 * records bound by a field). `sets` is [{ name, label, body }]; `rowsOf(body)` gives the record's rows
 * for that set, or null when they are not known. Sets whose {family} can't be read from the name are
 * left out. Returns [{ group, set, drift, score }], closest first within each group.
 */
export function closestSets(sets, name, rowsOf) {
  const groups = new Map();
  for (const set of sets) {
    const body = set.body || {};
    if (usesFamily(body) && !familyOf(body, name)) continue;
    const rows = rowsOf(body);
    if (!rows) continue;
    const group = body.shape === 'table' ? `table:${body.table}` : `rel:${body.doctype}:${body.bind}`;
    const drift = setDrift(body, name, rows);
    const score = drift.missing.length + drift.extra.length;
    const best = groups.get(group);
    if (!best || score < best.score) groups.set(group, { group, set, drift, score });
  }
  return [...groups.values()];
}

/** A short line for the drift: "matches" or "2 missing, 1 extra". */
export function driftText({ missing, extra }) {
  if (!missing.length && !extra.length) return 'matches';
  return [missing.length && `${missing.length} missing`, extra.length && `${extra.length} extra`].filter(Boolean).join(', ');
}

/** A table set from one record's child table (B2). */
export function setFromTable(doctype, table, rows, keys = []) {
  const clean = (rows || []).map(stripIdentity).map(row => Object.fromEntries(Object.entries(row).filter(([, value]) => !isEmpty(value))));
  return { shape: 'table', doctype, table, for: doctype, keys, rows: clean };
}

const wholePart = part => new RegExp(`(^|[^A-Za-z0-9])${part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?=$|[^A-Za-z0-9])`, 'g');

/** The index of the name segment the rows repeat most (as sets.family_segment does), or null. */
export function familySegment(name, rows) {
  const parts = String(name || '').split('-');
  let best = null;
  let most = 0;
  parts.forEach((part, index) => {
    if (part.length < 3 || parts.filter(other => other === part).length > 1) return;
    const pattern = wholePart(part);
    const hits = rows.reduce((n, row) => n + Object.values(row).filter(value => typeof value === 'string' && (pattern.lastIndex = 0, pattern.test(value))).length, 0);
    if (hits && hits >= most) { best = index; most = hits; }
  });
  return best;
}

/**
 * A records set from relationship rows bound to one record (B2): the binding and its type field are
 * left out, and the record's family code (a name segment the rows repeat) becomes {family}.
 */
export function setFromRecords(source, target, rows, keys = []) {
  const parts = String(target.name || '').split('-');
  const drop = new Set([source.bind, source.type_field].filter(Boolean));
  const clean = (rows || []).map(stripIdentity).map(row => Object.fromEntries(Object.entries(row).filter(([key, value]) => !drop.has(key) && !isEmpty(value))));
  const body = { shape: 'records', doctype: source.doctype, bind: source.bind, for: target.doctype, keys, rows: clean };
  if (source.type_field) body.type_field = source.type_field;
  const segment = familySegment(target.name, clean);
  if (segment !== null) {
    const pattern = wholePart(parts[segment]);
    body.rows = clean.map(row => Object.fromEntries(Object.entries(row).map(([key, value]) => [key, typeof value === 'string' ? value.replace(pattern, '$1{family}') : value])));
    body.tokens = { family: { segment } };
  }
  return body;
}

/** Default keys for a set from its row DocType's fields: required Links and Selects, else every Link. */
export function defaultKeys(fields, leaveOut = []) {
  const skip = new Set(leaveOut);
  const usable = (fields || []).filter(field => !skip.has(field.fieldname));
  const required = usable.filter(field => field.reqd && ['Link', 'Select', 'Data'].includes(field.fieldtype)).map(field => field.fieldname);
  if (required.length) return required;
  return usable.filter(field => field.fieldtype === 'Link').map(field => field.fieldname);
}
