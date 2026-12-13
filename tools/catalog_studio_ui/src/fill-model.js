// Fill a column from a pattern (speed PDR D5, H3): `{series} {sublabel} {package_name}` or
// `CH-{default_profile_family}-BK`, expanded per row with the Generate rows token engine. A token
// names a field of the row, {name} its name and {family} its family code; a dotted token follows a
// Link ({series.series_name}). Pure, so it is tested with node:test.
import { coerceCell } from './grid-model.js';
import { expandPattern, patternColumns } from './generator-model.js';
import { familyCode } from './lifecycle-model.js';
import { doctypeOf, identity } from './schema-model.js';

export const MAX_PREVIEW = 8;
/** Columns a pattern can fill: editable fields other than the one that names the record. */
export const fillColumns = (doctype, schema) => patternColumns(doctype, schema).filter(column => !column.pinned);

/** The tokens a row offers a pattern: each field's value, with Link fields' target DocType. */
export function rowBinding(entry, schema) {
  const binding = {};
  for (const field of doctypeOf(schema, entry.doctype)?.fields || []) {
    const value = entry.values?.[field.fieldname];
    if (value === undefined || value === null || typeof value === 'object') continue;
    const doctype = field.fieldtype === 'Link' ? field.options : field.fieldtype === 'Dynamic Link' ? entry.values?.[field.options] : null;
    binding[field.fieldname] = { value: String(value), doctype: doctype || null };
  }
  const name = entry.name || identity(entry.doctype, entry.values, schema);
  if (name) binding.name = { value: name, doctype: entry.doctype };
  const family = familyCode(name) || familyCode(entry.values?.default_profile_family);
  if (family) binding.family = { value: family, doctype: null };
  return binding;
}

/** Every {token} a pattern names; known ones come from any field of the DocType. */
export function unknownTokens(pattern, doctype, schema) {
  const known = new Set(['name', 'family', ...(doctypeOf(schema, doctype)?.fields || []).map(field => field.fieldname)]);
  const out = [];
  for (const [, path] of String(pattern || '').matchAll(/\{([^{}]+)\}/g)) {
    const token = path.trim().split('.')[0];
    if (!known.has(token) && !out.includes(token)) out.push(token);
  }
  return out;
}

/**
 * What the pattern gives each row: [{ key, name, before, after, missing, same }]. A row where a token
 * has no value is left out of the edits (`missing` names the tokens). Spaces are tidied.
 * Returns { rows, edits, misses } where misses are linked records to load before filling.
 */
export function fillPlan(entries, field, pattern, schema, lookup = () => undefined) {
  const rows = [];
  const edits = [];
  const misses = [];
  if (!field || !String(pattern || '').trim()) return { rows, edits, misses };
  for (const entry of entries) {
    if (!entry.values) continue;
    const meta = doctypeOf(schema, entry.doctype)?.fields.find(item => item.fieldname === field);
    if (!meta) continue;
    const result = expandPattern(pattern, rowBinding(entry, schema), { lookup, schema }, misses);
    const text = result.text.replace(/[ \t]+/g, ' ').replace(/ ?\n ?/g, '\n').trim();
    const cell = coerceCell({ kind: 'field', fieldtype: meta.fieldtype, options: meta.options }, text);
    const value = cell.ok ? cell.value : '';
    const before = entry.values[field] ?? '';
    const missing = [...new Set([...result.missing, ...result.unknown])];
    const same = String(before) === String(value ?? '');
    rows.push({ key: entry.key, name: entry.name || identity(entry.doctype, entry.values, schema) || 'New record', before, after: value ?? '', missing, same });
    if (!missing.length && !same) edits.push({ key: entry.key, field, value });
  }
  return { rows, edits, misses };
}
