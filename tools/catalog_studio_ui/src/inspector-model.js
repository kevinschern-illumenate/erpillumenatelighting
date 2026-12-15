// How the Inspector lays out a record's fields (tablet PDR 4.3): Desk sections, the
// find-a-field box, the filter chips and the two-column pairing. Pure, so tested without a browser.
import { TABLE_TYPES } from './grid-model.js';

export const FIRST_SECTION = 'Main';
export const CHIPS = [
  { key: 'all', label: 'All' },
  { key: 'filled', label: 'Filled' },
  { key: 'changed', label: 'Changed' },
  { key: 'required', label: 'Required' },
  { key: 'problems', label: 'Problems' },
];
// Field types short enough to sit two to a row when the Inspector is wide.
const SHORT = new Set(['Int', 'Float', 'Currency', 'Percent', 'Check', 'Select', 'Date', 'Datetime', 'Time',
  'Link', 'Dynamic Link', 'Data', 'Color', 'Rating', 'Duration']);
export const TWO_COLUMNS_AT = 560;

/** A field's section key: "Tab › Section", or the section alone when it opens its tab. */
export function sectionOf(field) {
  const section = field.section || field.tab || '';
  if (!section) return FIRST_SECTION;
  return field.tab && field.section && field.tab !== field.section ? `${field.tab} › ${field.section}` : section;
}

/** [{ key, fields }] in form order; a schema without section labels gives one group. */
export function groupSections(fields) {
  const groups = [];
  const byKey = new Map();
  for (const field of fields) {
    const key = sectionOf(field);
    if (!byKey.has(key)) { const group = { key, fields: [] }; byKey.set(key, group); groups.push(group); }
    byKey.get(key).fields.push(field);
  }
  return groups;
}

const hasValue = value => !(value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length));

/** Whether a field passes the chip and the find text. `facts` = { changed: Set, problems: Set }. */
export function fieldMatches(field, { chip = 'all', needle = '', values = {}, facts }) {
  if (needle) {
    const text = `${field.label || ''} ${field.fieldname} ${field.description || ''}`.toLowerCase();
    if (!text.includes(needle)) return false;
  }
  if (chip === 'filled') return hasValue(values[field.fieldname]);
  if (chip === 'changed') return facts.changed.has(field.fieldname);
  if (chip === 'required') return Boolean(field.reqd);
  if (chip === 'problems') return facts.problems.has(field.fieldname);
  return true;
}

/** Counts per chip, for the labels: { all, filled, changed, required, problems }. */
export function chipCounts(fields, values, facts) {
  const counts = Object.fromEntries(CHIPS.map(chip => [chip.key, 0]));
  for (const field of fields) {
    for (const chip of CHIPS) if (fieldMatches(field, { chip: chip.key, values, facts })) counts[chip.key] += 1;
  }
  return counts;
}

export const isShort = field => SHORT.has(field.fieldtype) && !TABLE_TYPES.has(field.fieldtype);
