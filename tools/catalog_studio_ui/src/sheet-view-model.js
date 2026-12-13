// How a child table is shown and bulk-edited: column widths, the row filter, ticked rows.
// Pure, so the rules are tested without a browser.

import { LONG_TEXT_TYPES, NUMERIC_TYPES } from './grid-model.js';
import { setValue } from './changeset-model.js';
import { stripIdentity } from './sheet-model.js';

export const SHEET_WIDTHS_KEY = 'ill-catalog-studio-sheet-widths';
export const MIN_WIDTH = 48;
export const MAX_WIDTH = 900;
const MAX_TABLES = 120;

/** A column's starting width in px, by field type. */
export function defaultSheetWidth(column) {
  if (column.fieldtype === 'Check') return 72;
  if (NUMERIC_TYPES.has(column.fieldtype)) return 96;
  if (column.fieldtype === 'Link' || column.fieldtype === 'Dynamic Link') return 200;
  if (LONG_TEXT_TYPES.has(column.fieldtype)) return 240;
  if (column.fieldtype === 'Select') return 150;
  return 160;
}

export const clampWidth = width => Math.round(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Number(width) || MIN_WIDTH)));

/** The widths a person set for the table `key` (a child DocType), on this device. */
export function readSheetWidths(storage, key) {
  try {
    const all = JSON.parse(storage?.getItem(SHEET_WIDTHS_KEY) || '{}');
    const raw = all && typeof all === 'object' ? all[key] : null;
    if (!raw || typeof raw !== 'object') return {};
    return Object.fromEntries(Object.entries(raw).filter(([, width]) => Number.isFinite(width)).map(([column, width]) => [column, clampWidth(width)]));
  } catch { return {}; }
}

/** Store one table's widths; an empty set removes it. The most recent tables are kept. */
export function writeSheetWidths(storage, key, widths) {
  try {
    const all = JSON.parse(storage?.getItem(SHEET_WIDTHS_KEY) || '{}') || {};
    delete all[key];
    if (Object.keys(widths || {}).length) all[key] = widths;
    const kept = Object.fromEntries(Object.entries(all).slice(-MAX_TABLES));
    storage?.setItem(SHEET_WIDTHS_KEY, JSON.stringify(kept));
  } catch { /* Private mode or full: widths last for this visit. */ }
}

const text = value => (value === undefined || value === null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value));

/** True when the row shows under the filter. Rows with nothing in them always show, so new rows stay in view. */
export function rowMatches(row, needle, cols) {
  const wanted = String(needle || '').trim().toLowerCase();
  if (!wanted) return true;
  const values = cols.map(column => text(row?.[column.key]));
  if (values.every(value => value === '')) return true;
  return wanted.split(/\s+/).every(word => values.some(value => value.toLowerCase().includes(word)));
}

/**
 * Put a filtered view back into the full list. `shown` are the list indices of the view's rows;
 * `next` is the view after a paste, fill or clear (rows past its end are new and go at the end).
 */
export function mergeView(list, shown, next) {
  const out = [...list];
  shown.forEach((at, k) => { if (k < next.length) out[at] = next[k]; });
  return [...out, ...next.slice(shown.length)];
}

/** The indices from `from` to `to` in `order` (the rows as shown), for Shift+click ticks. */
export function tickRange(order, from, to) {
  const a = order.indexOf(from);
  const b = order.indexOf(to);
  if (a < 0 || b < 0) return [to];
  return order.slice(Math.min(a, b), Math.max(a, b) + 1);
}

/** Set one column on the ticked rows; rows `locked` refuses are left as they are. */
export function setColumn(list, indices, key, value, locked = null) {
  const wanted = new Set(indices);
  return list.map((row, i) => (wanted.has(i) && !(locked && locked(row)) ? setValue(row, key, structuredClone(value)) : row));
}

/** Move the ticked rows to the top or the bottom, keeping their order. */
export function moveRows(list, indices, where) {
  const wanted = new Set(indices);
  const moving = list.filter((_, i) => wanted.has(i));
  const rest = list.filter((_, i) => !wanted.has(i));
  return where === 'top' ? [...moving, ...rest] : [...rest, ...moving];
}

/** Copies of the ticked rows, added after the last of them. */
export function duplicateTicked(list, indices) {
  const wanted = [...new Set(indices)].filter(i => i >= 0 && i < list.length).sort((a, b) => a - b);
  if (!wanted.length) return list;
  const copies = wanted.map(i => stripIdentity(structuredClone(list[i])));
  const after = wanted.at(-1) + 1;
  return [...list.slice(0, after), ...copies, ...list.slice(after)];
}
