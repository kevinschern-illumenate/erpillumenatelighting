// The live schema (catalog_studio/meta.py) as the grid and inspector use it: columns, naming,
// defaults and the field that takes a record out of use. Pure, so it is tested with node:test.
import { TABLE_TYPES } from './grid-model.js';

export const LINK_TYPES = new Set(['Link', 'Dynamic Link']);

export function doctypeOf(schema, doctype) {
  return schema?.doctypes?.[doctype] || null;
}

export function fieldOf(schema, doctype, fieldname) {
  return doctypeOf(schema, doctype)?.fields.find(field => field.fieldname === fieldname) || null;
}

/** How records of a DocType get their name: { kind: field|prompt|format|auto, field?, pattern? }. */
export function naming(doctype, schema) {
  const rule = String(doctypeOf(schema, doctype)?.autoname || '').trim();
  if (rule.startsWith('field:')) return { kind: 'field', field: rule.slice(6).trim() };
  if (rule.toLowerCase() === 'prompt') return { kind: 'prompt' };
  if (rule.startsWith('format:')) return { kind: 'format', pattern: rule.slice(7) };
  return { kind: 'auto', rule };
}

/** True when people may type a value into this field. */
export function editableField(field) {
  return Boolean(field) && !field.read_only && !field.no_write_access;
}

/**
 * Grid columns for a DocType: the naming column first, then every visible field. Hidden fields are
 * left out; read-only fields are shown (as text) only when `withReadOnly` is set.
 */
export function columns(doctype, schema, { withReadOnly = false } = {}) {
  const meta = doctypeOf(schema, doctype);
  if (!meta) return [];
  const rule = naming(doctype, schema);
  const result = [];
  if (!meta.istable) {
    if (rule.kind === 'prompt') {
      result.push({ key: 'name', label: 'Record name', fieldtype: 'Data', kind: 'name', pinned: true, reqd: true });
    } else if (rule.kind !== 'field') {
      result.push({ key: '__name', label: 'Record name', fieldtype: 'Data', kind: 'computed', pinned: true,
        description: rule.kind === 'format' ? `Built from ${rule.pattern}` : 'Set by ERPNext when the record is created' });
    }
  }
  for (const field of meta.fields) {
    if (field.hidden) continue;
    if (!editableField(field) && !withReadOnly) continue;
    const column = {
      key: field.fieldname, label: field.label || field.fieldname, fieldtype: field.fieldtype, options: field.options,
      kind: TABLE_TYPES.has(field.fieldtype) ? 'table' : 'field', reqd: Boolean(field.reqd),
      readOnly: !editableField(field), description: plainText(field.description),
    };
    if (!meta.istable && rule.kind === 'field' && field.fieldname === rule.field) result.unshift({ ...column, pinned: true });
    else result.push(column);
  }
  return result;
}

export function plainText(html) {
  return html ? String(html).replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim() : '';
}

/**
 * Static defaults for a new record (dynamic ones such as Today are set by ERPNext on save). Fields
 * the user cannot edit are left out: ERPNext gives them their default itself, and sending one is
 * refused as a field the user has no permission to set (Item's Restrict to Companies, permlevel 1).
 */
export function blankValues(doctype, schema) {
  const values = {};
  for (const field of doctypeOf(schema, doctype)?.fields || []) {
    if (!editableField(field)) continue;
    if (field.default === undefined || field.default === null || field.default === '' || field.default_dynamic) continue;
    if (TABLE_TYPES.has(field.fieldtype)) continue;
    values[field.fieldname] = ['Check', 'Int'].includes(field.fieldtype) ? Number(field.default) || 0
      : ['Float', 'Currency', 'Percent'].includes(field.fieldtype) ? Number(field.default) || 0 : field.default;
  }
  return values;
}

/** The name a new record will get, when it can be known before saving; '' otherwise. */
export function identity(doctype, values, schema) {
  const rule = naming(doctype, schema);
  if (rule.kind === 'field') return text(values?.[rule.field]);
  if (rule.kind === 'prompt') return text(values?.name);
  if (rule.kind === 'format') {
    let missing = false;
    const name = rule.pattern.replace(/\{([^}]+)\}/g, (_, key) => {
      if (/^#+$/.test(key) || /^(YY|YYYY|MM|DD|FY)$/.test(key)) { missing = true; return ''; }
      const value = text(values?.[key]);
      if (!value) missing = true;
      return value;
    });
    return missing ? '' : name;
  }
  return '';
}

const text = value => (value === undefined || value === null ? '' : String(value).trim());

/** (fieldname, value) that takes a record out of use, as ops.deactivate_field does; or null. */
export function deactivateField(doctype, schema) {
  const checks = new Set((doctypeOf(schema, doctype)?.fields || []).filter(field => field.fieldtype === 'Check').map(field => field.fieldname));
  for (const [fieldname, value] of [['is_active', 0], ['disabled', 1], ['enabled', 0]]) {
    if (checks.has(fieldname)) return { fieldname, value };
  }
  return null;
}

/** Values that give a new record of `doctype` the name `name`, or null when ERPNext names it. */
export function namedValues(doctype, name, schema) {
  const rule = naming(doctype, schema);
  if (rule.kind === 'field') return { [rule.field]: name };
  if (rule.kind === 'prompt') return { name };
  return null;
}

/** The Desk URL of a record. */
export function deskUrl(doctype, name) {
  return `/app/${doctype.toLowerCase().replace(/[^a-z0-9]+/g, '-')}/${encodeURIComponent(name)}`;
}

/** Child DocTypes a parent's table fields use, recursively. */
export function childDoctypes(doctype, schema, seen = new Set()) {
  for (const field of doctypeOf(schema, doctype)?.fields || []) {
    if (TABLE_TYPES.has(field.fieldtype) && field.options && !seen.has(field.options)) {
      seen.add(field.options);
      childDoctypes(field.options, schema, seen);
    }
  }
  return seen;
}
