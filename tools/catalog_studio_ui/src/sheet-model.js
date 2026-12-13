// Spreadsheet editing for child tables (speed PDR A1-A4): pure functions over arrays of row objects,
// so the Inspector's tables, "Edit a table across records" and "Copy table from…" share one model.
import { coerceCell, rangeBounds } from './grid-model.js';
import { setValue } from './changeset-model.js';
import { naming } from './schema-model.js';

// Frappe's bookkeeping on child rows: never copied into a new row.
const IDENTITY = new Set(['name', 'idx', 'parent', 'parentfield', 'parenttype', 'doctype', 'owner', 'creation', 'modified', 'modified_by', 'docstatus']);
const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const text = value => (value === undefined || value === null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value));

/** A child row as a new row: its values without Frappe's name, idx and parent fields. */
export function stripIdentity(row) {
  return Object.fromEntries(Object.entries(isRecord(row) ? row : {}).filter(([key]) => !IDENTITY.has(key)));
}

/** Sheet columns from child DocType fields: { key, label, fieldtype, options, readOnly }. */
export function sheetColumns(fields) {
  return (fields || []).map(field => ({ key: field.fieldname, label: field.label || field.fieldname, fieldtype: field.fieldtype,
    options: field.options, reqd: field.reqd, readOnly: Boolean(field.read_only), kind: 'field' }));
}

/** Paste a TSV matrix at {r, c}. Rows past the end are added. Read-only columns are skipped. */
export function pasteRows(rows, cols, at, matrix, blank = () => ({})) {
  const next = [...rows];
  let changed = 0;
  matrix.forEach((line, dr) => {
    const r = at.r + dr;
    while (next.length <= r) next.push(blank(next.length));
    line.forEach((cell, dc) => {
      const column = cols[at.c + dc];
      if (!column || column.readOnly) return;
      const result = coerceCell(column, cell);
      if (!result.ok) return;
      next[r] = setValue(next[r], column.key, result.value);
      changed += 1;
    });
  });
  return { rows: next, changed };
}

/** The selected cells as text, for the clipboard. */
export function copyRange(rows, cols, selection) {
  const b = rangeBounds(selection);
  if (!b) return [];
  const out = [];
  for (let r = b.top; r <= b.bottom; r += 1) {
    const line = [];
    for (let c = b.left; c <= b.right; c += 1) line.push(text(rows[r]?.[cols[c]?.key]));
    out.push(line);
  }
  return out;
}

/** Copy the first selected row's values down the selection (Ctrl/Cmd+D). */
export function fillDown(rows, cols, selection) {
  const b = rangeBounds(selection);
  if (!b || b.bottom === b.top) return rows;
  return rows.map((row, r) => {
    if (r <= b.top || r > b.bottom) return row;
    let next = row;
    for (let c = b.left; c <= b.right; c += 1) {
      const column = cols[c];
      if (column && !column.readOnly) next = setValue(next, column.key, structuredClone(rows[b.top]?.[column.key]) ?? '');
    }
    return next;
  });
}

/** Clear the selected cells (Delete). */
export function clearRange(rows, cols, selection) {
  const b = rangeBounds(selection);
  if (!b) return rows;
  return rows.map((row, r) => {
    if (r < b.top || r > b.bottom) return row;
    let next = row;
    for (let c = b.left; c <= b.right; c += 1) if (cols[c] && !cols[c].readOnly) next = setValue(next, cols[c].key, '');
    return next;
  });
}

/** `count` blank rows (or copies of `template`) inserted before index `at`. */
export function insertRows(rows, at, count = 1, template = {}) {
  const index = Math.max(0, Math.min(at, rows.length));
  const made = Array.from({ length: Math.max(0, count) }, () => structuredClone(template));
  return [...rows.slice(0, index), ...made, ...rows.slice(index)];
}

/** Each of the rows at `indices` duplicated right after itself, without its name. */
export function duplicateRows(rows, indices) {
  const wanted = new Set(indices);
  return rows.flatMap((row, i) => (wanted.has(i) ? [row, stripIdentity(structuredClone(row))] : [row]));
}

export function removeRows(rows, indices) {
  const gone = new Set(indices);
  return rows.filter((_, i) => !gone.has(i));
}

/** Move the row at `from` to `to` (clamped). */
export function moveRow(rows, from, to) {
  const target = Math.max(0, Math.min(to, rows.length - 1));
  if (from === target || from < 0 || from >= rows.length) return rows;
  const next = [...rows];
  const [row] = next.splice(from, 1);
  next.splice(target, 0, row);
  return next;
}

// ------------------------------------------------------------ one table across many records (A2)

export const RECORD = '__record';

/** Every row of `table` from each entry, tagged with its record: [{ __record: key, ...row }]. */
export function flatten(entries, table) {
  return entries.flatMap(entry => (Array.isArray(entry.values?.[table]) ? entry.values[table] : [])
    .map(row => ({ ...row, [RECORD]: entry.key })));
}

/**
 * The edits that put flattened rows back on their records. A row without a record goes to the
 * record of the row above it (or the first record). Records whose rows did not change get no edit.
 */
export function unflatten(entries, table, flat) {
  const keys = entries.map(entry => entry.key);
  const grouped = new Map(keys.map(key => [key, []]));
  let last = keys[0];
  for (const row of flat) {
    const key = grouped.has(row[RECORD]) ? row[RECORD] : last;
    last = key;
    const { [RECORD]: _, ...values } = row;
    grouped.get(key)?.push(values);
  }
  const edits = [];
  for (const entry of entries) {
    const before = Array.isArray(entry.values?.[table]) ? entry.values[table] : [];
    const after = grouped.get(entry.key) || [];
    if (JSON.stringify(before) !== JSON.stringify(after)) edits.push({ key: entry.key, field: table, value: after });
  }
  return edits;
}

// ------------------------------------------------------------ copy and pick (A3, A4)

/** `target`'s table after copying `source` rows: 'replace' or 'append' (skipping rows it has). */
export function copyTable(source, target, mode = 'replace') {
  const copies = (source || []).map(row => stripIdentity(structuredClone(row)));
  if (mode === 'replace') return copies;
  // Fill an empty table only (M4: fill missing feed lengths from a sibling).
  if (mode === 'fill_empty') return (target || []).length ? target : copies;
  const have = new Set((target || []).map(row => JSON.stringify(stripIdentity(row))));
  return [...(target || []), ...copies.filter(row => !have.has(JSON.stringify(row)))];
}

/** Rows linking `field` to each of `names`, appended; names already linked are skipped. */
export function pickRows(rows, field, names, extra = {}) {
  const have = new Set((rows || []).map(row => row?.[field]).filter(Boolean));
  const added = [...new Set(names)].filter(name => !have.has(name)).map(name => ({ ...extra, [field]: name }));
  return { rows: [...(rows || []), ...added], added: added.length, skipped: names.length - added.length };
}

/** The Link fields of a child DocType a "Pick rows" can fill, required ones first. */
export function pickableLinks(fields) {
  return (fields || []).filter(field => field.fieldtype === 'Link' && field.options && !field.read_only)
    .sort((a, b) => (b.reqd ? 1 : 0) - (a.reqd ? 1 : 0));
}

/** Frappe list filters from [{ field, values: 'a, b' }]: one value is "=", several are "in". */
export function filtersFrom(conditions) {
  return (conditions || []).map(({ field, values }) => {
    const list = String(values ?? '').split(',').map(item => item.trim()).filter(Boolean);
    if (!field || !list.length) return null;
    return list.length === 1 ? [field, '=', list[0]] : [field, 'in', list];
  }).filter(Boolean);
}

// ------------------------------------------------------------ duplicate records (D2)

/**
 * Values for a new record copied from `values`: child rows lose their names, a field-named record
 * gets "-COPY" on its name field (so it does not clash), and a prompt name is left for the user.
 */
export function duplicateValues(doctype, values, schema) {
  const copy = {};
  for (const [key, value] of Object.entries(values || {})) {
    if (IDENTITY.has(key)) continue;
    copy[key] = Array.isArray(value) ? value.map(row => stripIdentity(structuredClone(row))) : structuredClone(value);
  }
  const rule = naming(doctype, schema);
  if (rule.kind === 'field' && copy[rule.field]) copy[rule.field] = `${copy[rule.field]}-COPY`;
  return copy;
}
