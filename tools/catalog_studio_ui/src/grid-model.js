// Spreadsheet helpers for the Studio grid: clipboard text and typed cell values. Ported from the
// Catalog Builder (tools/yaml_builder_ui/src/grid-model.js) without its catalog-model dependency.
export const TABLE_TYPES = new Set(['Table', 'Table MultiSelect']);
export const NUMERIC_TYPES = new Set(['Int', 'Float', 'Currency', 'Percent']);
export const LONG_TEXT_TYPES = new Set(['Small Text', 'Text', 'Long Text', 'Text Editor', 'JSON', 'Code', 'HTML Editor', 'Markdown Editor']);
const TRUE_WORDS = new Set(['1', 'true', 'yes', 'y', 'x', '✓', '✔', 'checked', 'on']);
const FALSE_WORDS = new Set(['0', 'false', 'no', 'n', 'unchecked', 'off']);
const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

/** Spreadsheet-compatible TSV: quoted cells may hold tabs, newlines and doubled quotes. */
export function parseTSV(text) {
  const source = String(text ?? '').replace(/\r\n?/g, '\n').replace(/\n$/, '');
  const rows = [[]];
  let cell = '';
  let i = 0;
  while (i <= source.length) {
    if (cell === '' && source[i] === '"' && (i === 0 || source[i - 1] === '\t' || source[i - 1] === '\n')) {
      let end = i + 1;
      let quoted = '';
      while (end < source.length) {
        if (source[end] === '"' && source[end + 1] === '"') { quoted += '"'; end += 2; }
        else if (source[end] === '"') break;
        else quoted += source[end++];
      }
      // A quote that never closes, or is followed by more text, was literal.
      if (end < source.length && [undefined, '\t', '\n'].includes(source[end + 1])) { cell = quoted; i = end + 1; continue; }
    }
    const char = source[i];
    if (char === undefined || char === '\t' || char === '\n') {
      rows.at(-1).push(cell);
      cell = '';
      if (char === '\n') rows.push([]);
    } else cell += char;
    i += 1;
  }
  return rows;
}

export function toTSV(matrix) {
  return matrix.map(row => row.map(value => {
    const text = String(value ?? '');
    return /[\t\n\r"]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }).join('\t')).join('\n');
}

/** Read a typed or pasted number; text that isn't one is kept so validation can flag it. */
export function parseNumber(text) {
  const raw = String(text ?? '').trim();
  if (!raw) return '';
  let cleaned = raw.replace(/^\$/, '').replace(/%$/, '');
  if (/^[-+]?\d{1,3}(,\d{3})+(\.\d*)?$/.test(cleaned)) cleaned = cleaned.replace(/,/g, '');
  return /^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(cleaned) ? Number(cleaned) : raw;
}

/**
 * Convert clipboard or typed text for a column. Returns { ok, value } where '' clears the
 * cell; ok is false when the text can't fill the column (it is then skipped).
 */
export function coerceCell(column, text) {
  const raw = String(text ?? '').replace(/\r/g, '');
  const value = raw.trim();
  if (column.kind === 'computed') return { ok: false };
  if (!value) return { ok: true, value: '' };
  if (column.kind === 'table') {
    try {
      const rows = JSON.parse(value);
      if (Array.isArray(rows) && rows.every(isRecord)) return { ok: true, value: rows };
    } catch { /* Not child rows. */ }
    return { ok: false };
  }
  if (NUMERIC_TYPES.has(column.fieldtype)) return { ok: true, value: parseNumber(value) };
  if (column.fieldtype === 'Check') {
    const word = value.toLowerCase();
    return { ok: true, value: TRUE_WORDS.has(word) ? 1 : FALSE_WORDS.has(word) ? 0 : value };
  }
  if (column.fieldtype === 'Select') {
    const choices = String(column.options || '').split('\n').filter(Boolean);
    // "Feed Through" also picks "Feed-Through" when no other choice reads the same without
    // spacing, punctuation and case.
    const loose = text => text.toLowerCase().replace(/[^a-z0-9]+/g, '');
    const similar = loose(value) ? choices.filter(choice => loose(choice) === loose(value)) : [];
    return { ok: true, value: choices.find(choice => choice === value)
      ?? choices.find(choice => choice.toLowerCase() === value.toLowerCase())
      ?? (similar.length === 1 ? similar[0] : value) };
  }
  if (LONG_TEXT_TYPES.has(column.fieldtype)) return { ok: true, value: raw };
  return { ok: true, value };
}

/** Normalize an anchor/focus selection to inclusive bounds. */
export function rangeBounds(selection) {
  if (!selection) return null;
  return {
    top: Math.min(selection.ar, selection.fr), bottom: Math.max(selection.ar, selection.fr),
    left: Math.min(selection.ac, selection.fc), right: Math.max(selection.ac, selection.fc),
  };
}
