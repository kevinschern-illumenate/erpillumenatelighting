// Tier 1 validation (PDR 6.4): checks the browser can make on every keystroke, from the live
// schema alone. The server (tier 2, run after each autosave) has the final word; these only make
// the obvious mistakes visible at once.
import { NUMERIC_TYPES, TABLE_TYPES } from './grid-model.js';
import { changedFields, status } from './changeset-model.js';
import { doctypeOf, identity, naming } from './schema-model.js';
import { typeFindings } from './type-rules.js';

const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0);

function valueProblem(field, value) {
  if (isEmpty(value)) return '';
  if (NUMERIC_TYPES.has(field.fieldtype)) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return `Enter a number, not "${value}"`;
    if (field.fieldtype === 'Int' && !Number.isInteger(value)) return 'Enter a whole number';
  }
  if (field.fieldtype === 'Select') {
    const choices = String(field.options || '').split('\n').filter(Boolean);
    if (choices.length && !choices.includes(String(value))) return `Choose one of: ${choices.slice(0, 8).join(', ')}${choices.length > 8 ? '…' : ''}`;
  }
  if (field.fieldtype === 'Check' && ![0, 1, true, false].includes(value)) return 'Use a tick (1) or no tick (0)';
  if (field.length && typeof value === 'string' && value.length > field.length) return `At most ${field.length} characters`;
  return '';
}

function rowFindings(doctype, row, schema, prefix, all, push) {
  for (const field of doctypeOf(schema, doctype)?.fields || []) {
    if (field.hidden && !all) continue;
    const value = row?.[field.fieldname];
    const path = `${prefix}${field.fieldname}`;
    if (TABLE_TYPES.has(field.fieldtype)) {
      if (field.reqd && isEmpty(value)) push(path, `${field.label || field.fieldname} needs at least one row`);
      (Array.isArray(value) ? value : []).forEach((child, i) => rowFindings(field.options, child, schema, `${path}[${i}].`, true, push));
      continue;
    }
    if (field.reqd && isEmpty(value) && !field.read_only) push(path, `${field.label || field.fieldname} is required`);
    const problem = valueProblem(field, value);
    if (problem) push(path, problem);
  }
}

/**
 * [{key, field, message, level}] for the workspace. `field` is a path: "fieldname" or
 * "table[2].fieldname". Existing records are only checked on the fields they change.
 */
export function localFindings(state, schema) {
  const out = [];
  const names = new Map();
  for (const entry of state.records) {
    if (!doctypeOf(schema, entry.doctype) || !entry.values) continue;
    const kind = status(entry);
    if (kind === 'existing' || kind === 'deactivating') continue;
    const found = [];
    const push = (field, message, level = 'error') => found.push({ key: entry.key, field, message, level });
    rowFindings(entry.doctype, entry.values, schema, '', false, push);
    if (kind === 'modified') {
      const changed = new Set(changedFields(entry));
      out.push(...found.filter(item => changed.has(item.field.split(/[[.]/, 1)[0])));
      for (const field of changed) {
        const meta = doctypeOf(schema, entry.doctype).fields.find(item => item.fieldname === field);
        if (meta && (meta.read_only || meta.no_write_access)) out.push({ key: entry.key, field, message: 'This field is read-only for you; ERPNext will not save it', level: 'error' });
      }
      continue;
    }
    out.push(...found);
    const rule = naming(entry.doctype, schema);
    const name = identity(entry.doctype, entry.values, schema);
    if (rule.kind === 'prompt' && !name) out.push({ key: entry.key, field: 'name', message: 'Give the record a name', level: 'error' });
    if (name) {
      const id = `${entry.doctype}\u0000${name.toLowerCase()}`;
      if (names.has(id)) {
        const field = rule.kind === 'field' ? rule.field : 'name';
        out.push({ key: entry.key, field, message: `${name} is already in this changeset`, level: 'error' });
        out.push({ key: names.get(id), field, message: `${name} is also added by another row`, level: 'error' });
      } else names.set(id, entry.key);
    }
  }
  return [...out, ...typeFindings(state, schema)];
}
