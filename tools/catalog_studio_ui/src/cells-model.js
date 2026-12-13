// Cells that hold more than one value (speed PDR A5, A6, J1): child-table previews, rows and
// tables a controller rebuilds, and JSON lists edited as rows. Pure, so tested without a browser.

/** Tables a template's controller fills on every save: shown, never edited (J1). */
export const CALCULATED_TABLES = {
  compatible_power_supplies: 'Filled from the active, allowed driver eligibility rows: rebuilt when the template is saved.',
};
export const CALCULATED_ROW = 'Calculated from the linked records: rebuilt when the template is saved. Add a row to override it.';

/** Why a child row can't be edited, or '' (rows with is_calculated set). */
export const calculatedRow = row => (row && (row.is_calculated === 1 || row.is_calculated === '1' || row.is_calculated === true) ? CALCULATED_ROW : '');

/** Keep the rows that can't be edited as they were, after a paste, fill or clear in place. */
export function keepLocked(before, after, locked) {
  if (!locked) return after;
  return after.map((row, i) => (before[i] && locked(before[i]) ? before[i] : row));
}

const META = new Set(['name', 'idx', 'doctype', 'parent', 'parentfield', 'parenttype', 'owner', 'creation', 'modified', 'modified_by', 'docstatus', '__key']);

/** A child table's first rows as short lines, for a hover preview in the grid (A6). */
export function tablePreview(rows, max = 5) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return 'No rows';
  const lines = list.slice(0, max).map((row, i) => {
    const values = Object.entries(row || {})
      .filter(([key, value]) => !META.has(key) && value !== null && value !== undefined && value !== '' && typeof value !== 'object')
      .slice(0, 3).map(([, value]) => String(value).slice(0, 40));
    return `${i + 1}. ${values.join(' · ') || '(empty)'}`;
  });
  if (list.length > max) lines.push(`…and ${list.length - max} more`);
  return lines.join('\n');
}

// ---- A5: JSON lists, like allowed_values_json ({value, label, code, is_default})

const FIRST = ['value', 'label', 'code', 'is_default'];
const FLAGS = new Set(['is_default', 'is_active', 'is_required', 'disabled']);

/** True for a field whose cell holds a JSON list: its name ends in _json and it holds text. */
export const isJsonList = field => /_json$/.test(field?.fieldname || '') && ['JSON', 'Long Text', 'Code', 'Text', 'Small Text', 'Data'].includes(field?.fieldtype);

/**
 * The rows and columns of a JSON list: {ok, rows, columns, error}. An empty cell is an empty list.
 * Lists of plain values become one "value" column. Anything else is not ok, with the reason.
 */
export function readJsonList(value) {
  let data = value;
  if (typeof value === 'string') {
    if (!value.trim()) return { ok: true, rows: [], columns: ['value', 'label'], plain: false };
    try { data = JSON.parse(value); } catch (error) { return { ok: false, error: `Not valid JSON: ${error.message}` }; }
  }
  if (data === null || data === undefined) return { ok: true, rows: [], columns: ['value', 'label'], plain: false };
  if (!Array.isArray(data)) return { ok: false, error: 'This holds one JSON object, not a list: edit it as text.' };
  const plain = data.every(item => item === null || typeof item !== 'object');
  if (plain) return { ok: true, plain: true, rows: data.map(item => ({ value: item ?? '' })), columns: ['value'] };
  if (!data.every(item => item && typeof item === 'object' && !Array.isArray(item))) return { ok: false, error: 'This list mixes values and objects: edit it as text.' };
  if (data.some(item => Object.values(item).some(inner => inner && typeof inner === 'object'))) return { ok: false, error: 'Some rows hold nested values: edit it as text.' };
  const seen = [...new Set(data.flatMap(item => Object.keys(item)))];
  const columns = [...FIRST.filter(key => seen.includes(key)), ...seen.filter(key => !FIRST.includes(key))];
  return { ok: true, plain: false, rows: data.map(item => ({ ...item })), columns: columns.length ? columns : ['value', 'label'] };
}

/** The column's field type in the row editor: flags are checkboxes, numbers stay numbers. */
export function jsonColumnType(rows, key) {
  const values = rows.map(row => row[key]).filter(value => value !== undefined && value !== null && value !== '');
  if (FLAGS.has(key) || (values.length && values.every(value => typeof value === 'boolean'))) return 'Check';
  if (values.length && values.every(value => typeof value === 'number')) return 'Float';
  return 'Data';
}

/**
 * Write rows back as the cell held them: a JSON string when it was text (indented like the
 * controller writes it), else the list. Empty rows are left out; booleans stay booleans.
 */
export function writeJsonList(rows, columns, original, plain = false) {
  const booleans = new Set();
  const parsed = readJsonList(original);
  if (parsed.ok) for (const row of parsed.rows) for (const [key, value] of Object.entries(row)) if (typeof value === 'boolean') booleans.add(key);
  const kept = rows.filter(row => columns.some(key => row[key] !== undefined && row[key] !== null && row[key] !== ''));
  const list = plain ? kept.map(row => row.value) : kept.map(row => {
    const out = {};
    for (const key of columns) {
      const value = row[key];
      if (value === undefined) continue;
      out[key] = booleans.has(key) ? Boolean(value) && value !== '0' : value;
    }
    return out;
  });
  if (typeof original === 'string' || original === null || original === undefined) return list.length ? JSON.stringify(list, null, 1) : '';
  return list;
}
