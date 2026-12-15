// The review list shown before Apply (PDR 6.2 "diff review"): what each record will become.
import { TABLE_TYPES } from './grid-model.js';
import { changedFields, label, status, tableChange } from './changeset-model.js';
import { deactivateField, doctypeOf } from './schema-model.js';

const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0);

/** A short, readable form of a value for the review list. */
export function show(value) {
  if (isEmpty(value)) return '—';
  if (Array.isArray(value)) return `${value.length} row${value.length === 1 ? '' : 's'}`;
  if (typeof value === 'object') return JSON.stringify(value);
  const text = String(value);
  return text.length > 120 ? `${text.slice(0, 117)}…` : text;
}

function fieldLabel(schema, doctype, fieldname) {
  const field = doctypeOf(schema, doctype)?.fields.find(item => item.fieldname === fieldname);
  return field?.label || (fieldname === 'name' ? 'Record name' : fieldname);
}

function tableSummary(before, after) {
  const { added, removed, changed } = tableChange(before || [], after || []);
  const parts = [];
  if (added) parts.push(`${added} added`);
  if (changed) parts.push(`${changed} changed`);
  if (removed) parts.push(`${removed} removed`);
  return parts.join(', ') || 'reordered';
}

/**
 * [{doctype, items: [{key, label, status, changes: [{field, label, before, after}]}]}] for every
 * changed record, grouped by DocType in workspace order.
 */
export function review(state, schema) {
  const groups = new Map();
  for (const entry of state.records) {
    const kind = status(entry);
    if (kind === 'existing') continue;
    const tables = new Set((doctypeOf(schema, entry.doctype)?.fields || [])
      .filter(field => TABLE_TYPES.has(field.fieldtype)).map(field => field.fieldname));
    const changes = [];
    if (kind === 'new') {
      for (const [field, value] of Object.entries(entry.values || {})) {
        if (isEmpty(value)) continue;
        changes.push({ field, label: fieldLabel(schema, entry.doctype, field), before: '', after: show(value) });
      }
    } else {
      for (const field of changedFields(entry)) {
        const before = entry.base?.[field];
        const after = entry.values?.[field];
        changes.push(tables.has(field)
          ? { field, label: fieldLabel(schema, entry.doctype, field), before: show(before), after: tableSummary(before, after) }
          : { field, label: fieldLabel(schema, entry.doctype, field), before: show(before), after: show(after) });
      }
      if (entry.rename) changes.unshift({ field: 'name', label: 'Record name', before: entry.name, after: entry.rename });
      if (kind === 'deactivating') {
        const off = deactivateField(entry.doctype, schema);
        if (off && !changes.some(change => change.field === off.fieldname)) {
          changes.push({ field: off.fieldname, label: fieldLabel(schema, entry.doctype, off.fieldname),
            before: show(entry.base?.[off.fieldname]), after: show(off.value) });
        }
      }
    }
    if (!groups.has(entry.doctype)) groups.set(entry.doctype, { doctype: entry.doctype, items: [] });
    groups.get(entry.doctype).items.push({ key: entry.key, label: label(entry, schema), status: kind, changes });
  }
  return [...groups.values()];
}
