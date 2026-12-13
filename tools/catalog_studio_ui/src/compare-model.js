// Grid sort and group (speed PDR D1), outbound links for Open related (D3), and Compare / Make like
// (CM1, CM2). Pure functions over grid entries ({key, kind, name, values}), tested with node:test.
import { TABLE_TYPES } from './grid-model.js';
import { same } from './changeset-model.js';
import { doctypeOf, editableField, naming } from './schema-model.js';
import { stripIdentity } from './sheet-model.js';

const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

/** A cell as sortable text or number: tables sort by their row count. */
export function sortValue(value) {
  if (Array.isArray(value)) return value.length;
  if (typeof value === 'number' || typeof value === 'boolean') return Number(value);
  return isEmpty(value) ? '' : String(value);
}

/**
 * Row indices in display order. `sort` is {key, dir: 'asc'|'desc'} or null; `group` is a column key
 * or ''. Groups keep the order of their first appearance under the sort, or their own value order
 * when there is no sort. Empty values go last either way; ties keep the entries' order.
 */
export function sortOrder(indices, valueOf, sort, group = '') {
  const keyed = indices.map((index, at) => ({ index, at }));
  const compare = (key, dir) => (a, b) => {
    const x = sortValue(valueOf(a.index, key));
    const y = sortValue(valueOf(b.index, key));
    if (x === '' || y === '') return x === y ? 0 : x === '' ? 1 : -1;
    const order = typeof x === 'number' && typeof y === 'number' ? x - y : collator.compare(String(x), String(y));
    return dir === 'desc' ? -order : order;
  };
  const steps = [];
  if (group) steps.push(compare(group, sort?.key === group ? sort.dir : 'asc'));
  if (sort?.key && sort.key !== group) steps.push(compare(sort.key, sort.dir));
  if (!steps.length) return indices;
  keyed.sort((a, b) => {
    for (const step of steps) {
      const result = step(a, b);
      if (result) return result;
    }
    return a.at - b.at;
  });
  return keyed.map(item => item.index);
}

/** Group header positions for an ordered list: [{at, label, count}] where `at` is the first row. */
export function groupRuns(order, valueOf, group) {
  if (!group) return [];
  const runs = [];
  order.forEach((index, at) => {
    const value = valueOf(index, group);
    const label = Array.isArray(value) ? `${value.length} rows` : isEmpty(value) ? '(empty)' : String(value);
    if (runs.at(-1)?.label === label) runs.at(-1).count += 1;
    else runs.push({ at, label, count: 1 });
  });
  return runs;
}

/**
 * Records `entries` link to through Link fields, on the record or in its tables (D3, outward):
 * [{doctype, label, names}] with each DocType once and its names sorted.
 */
export function outboundLinks(doctype, entries, schema) {
  const found = new Map();
  const add = (target, label, name) => {
    if (!target || isEmpty(name) || typeof name !== 'string') return;
    if (!found.has(target)) found.set(target, { doctype: target, labels: new Set(), names: new Set() });
    found.get(target).labels.add(label);
    found.get(target).names.add(name);
  };
  const fields = doctypeOf(schema, doctype)?.fields || [];
  for (const entry of entries) {
    const values = entry.values || {};
    for (const field of fields) {
      if (field.fieldtype === 'Link') add(field.options, field.label || field.fieldname, values[field.fieldname]);
      else if (field.fieldtype === 'Dynamic Link') add(values[field.options], field.label || field.fieldname, values[field.fieldname]);
      else if (TABLE_TYPES.has(field.fieldtype) && Array.isArray(values[field.fieldname])) {
        const childFields = doctypeOf(schema, field.options)?.fields || [];
        for (const row of values[field.fieldname]) {
          for (const child of childFields) {
            const label = `${field.label || field.fieldname} / ${child.label || child.fieldname}`;
            if (child.fieldtype === 'Link') add(child.options, label, row?.[child.fieldname]);
            else if (child.fieldtype === 'Dynamic Link') add(row?.[child.options], label, row?.[child.fieldname]);
          }
        }
      }
    }
  }
  return [...found.values()].map(item => ({ doctype: item.doctype, label: [...item.labels].join(', '), names: [...item.names].sort(collator.compare) }))
    .sort((a, b) => b.names.length - a.names.length || a.doctype.localeCompare(b.doctype));
}

/** Child rows without Frappe's bookkeeping, for comparing two records' tables. */
const tableRows = rows => (Array.isArray(rows) ? rows.map(row => stripIdentity(row)) : []);

/**
 * Field-by-field comparison of 2 to 6 records (CM1): [{key, label, kind, fieldtype, values, differs,
 * copyable}]. Tables compare their rows without names and positions' bookkeeping.
 */
export function compareRecords(doctype, entries, schema) {
  const meta = doctypeOf(schema, doctype);
  if (!meta) return [];
  const rule = naming(doctype, schema);
  return meta.fields.filter(field => !field.hidden && !['Section Break', 'Column Break', 'Tab Break', 'HTML', 'Button', 'Heading'].includes(field.fieldtype))
    .map(field => {
      const table = TABLE_TYPES.has(field.fieldtype);
      const values = entries.map(entry => (table ? tableRows(entry.values?.[field.fieldname]) : entry.values?.[field.fieldname]));
      const differs = values.some(value => !same(value, values[0]));
      const named = rule.kind === 'field' && rule.field === field.fieldname;
      return { key: field.fieldname, label: field.label || field.fieldname, kind: table ? 'table' : 'field', fieldtype: field.fieldtype,
        values, differs, copyable: editableField(field) && !named };
    });
}

/**
 * Make like (CM2): edits that copy `fields` from the record `sourceKey` to every other entry. Tables
 * are copied as new rows. Values the target already has are skipped. Returns {edits, changed}.
 */
export function makeLike(doctype, entries, sourceKey, fields, schema) {
  const source = entries.find(entry => entry.key === sourceKey);
  if (!source) return { edits: [], changed: 0 };
  const rows = compareRecords(doctype, entries, schema).filter(row => fields.includes(row.key) && row.copyable);
  const edits = [];
  const touched = new Set();
  for (const entry of entries) {
    if (entry.key === sourceKey) continue;
    for (const row of rows) {
      const from = source.values?.[row.key];
      if (row.kind === 'table') {
        const copy = tableRows(structuredClone(from ?? []));
        if (same(copy, tableRows(entry.values?.[row.key]))) continue;
        edits.push({ key: entry.key, field: row.key, value: copy });
      } else {
        if (same(from, entry.values?.[row.key])) continue;
        edits.push({ key: entry.key, field: row.key, value: structuredClone(from) ?? '' });
      }
      touched.add(entry.key);
    }
  }
  return { edits, changed: touched.size };
}

/**
 * Sibling hint (CM3): table fields that are empty on `values` while siblings have rows. `siblings`
 * is [{name, values}]. Returns [{table, label, from, rows, of}] naming the sibling with the most rows.
 */
export function siblingHints(doctype, values, siblings, schema) {
  if (!siblings.length) return [];
  return (doctypeOf(schema, doctype)?.fields || []).filter(field => TABLE_TYPES.has(field.fieldtype) && editableField(field))
    .flatMap(field => {
      if (!isEmpty(values?.[field.fieldname])) return [];
      const having = siblings.filter(sibling => Array.isArray(sibling.values?.[field.fieldname]) && sibling.values[field.fieldname].length);
      if (!having.length || having.length < siblings.length / 2) return [];
      const best = having.reduce((a, b) => (b.values[field.fieldname].length > a.values[field.fieldname].length ? b : a));
      return [{ table: field.fieldname, label: field.label || field.fieldname, from: best.name, rows: best.values[field.fieldname].length, of: siblings.length, having: having.length }];
    });
}

/** The field that makes records siblings, by DocType (CM3): templates of one profile family. */
export const SIBLING_FIELDS = { 'ilL-Fixture-Template': 'default_profile_family' };
