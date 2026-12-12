// The bulk media manifest (PDR R16): rows naming a product, an image role and a file. The server
// (api/media_manifest.py) checks and attaches them after the changeset's records; these helpers keep
// the rows tidy in the browser.
import { parseTSV } from './grid-model.js';

export const ROLES = ['hero', 'featured', 'dimensions', 'series_family', 'gallery'];
export const COLUMNS = [
  { key: 'product_slug', label: 'Product (slug)' },
  { key: 'role', label: 'Role' },
  { key: 'file_url_or_zip_path', label: 'File (URL or path in the ZIP)' },
  { key: 'alt_text', label: 'Alt text' },
  { key: 'display_order', label: 'Order' },
  { key: 'is_primary', label: 'Primary' },
  { key: 'replace', label: 'Replace' },
];
export const MAX_ROWS = 200;

export function emptyMedia() {
  return { rows: [], zip: null };
}

export const blankRow = () => ({ product_slug: '', role: 'gallery', file_url_or_zip_path: '' });

/** Rows from pasted spreadsheet text. A first row naming the columns is used as the header. */
export function rowsFromText(text) {
  const matrix = parseTSV(text).filter(cells => cells.some(cell => String(cell).trim()));
  if (!matrix.length) return [];
  const keys = COLUMNS.map(column => column.key);
  const header = matrix[0].map(cell => String(cell).trim().toLowerCase().replace(/[^a-z_]+/g, '_'));
  const named = header.includes('product_slug');
  const order = named ? header : keys;
  return matrix.slice(named ? 1 : 0).map(cells => {
    const row = {};
    order.forEach((key, i) => {
      const value = String(cells[i] ?? '').trim();
      if (keys.includes(key) && value) row[key] = value;
    });
    return row;
  }).filter(row => Object.keys(row).length);
}

/** Readable problems per row index (the server checks again): Map(index → [messages]). */
export function rowProblems(rows) {
  const problems = new Map();
  rows.forEach((row, i) => {
    const list = [];
    if (!String(row.product_slug || '').trim()) list.push('Name the product');
    if (!ROLES.includes(String(row.role || '').trim().toLowerCase().replace(/[- ]/g, '_'))) list.push(`Role must be one of ${ROLES.join(', ')}`);
    if (!String(row.file_url_or_zip_path || '').trim()) list.push('Choose a file');
    if (list.length) problems.set(i, list);
  });
  return problems;
}

/** The rows to save: empty rows dropped, values trimmed. */
export function cleanRows(rows) {
  return rows.map(row => Object.fromEntries(Object.entries(row).map(([key, value]) => [key, typeof value === 'string' ? value.trim() : value])
    .filter(([, value]) => value !== '' && value !== undefined && value !== null)))
    .filter(row => Object.keys(row).some(key => key !== 'role'));
}
