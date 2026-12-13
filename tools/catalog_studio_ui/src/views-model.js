// Saved grid views, the frozen column, and one field set across DocTypes (speed PDR D4, D6, D7).
// Pure, so the rules are tested without a browser.

export const MAX_VIEWS = 12;
const DIRS = new Set(['asc', 'desc']);
const SKIP_TYPES = new Set(['Table', 'Table MultiSelect', 'Attach', 'Attach Image', 'Code', 'JSON', 'Text Editor', 'HTML Editor', 'Markdown Editor']);
const text = (value, max) => (typeof value === 'string' ? value.slice(0, max) : '');

/** A stored view, cleaned: anything unreadable falls back to "no setting". */
export function cleanView(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const name = text(raw.name, 60).trim();
  if (!name) return null;
  const columns = Array.isArray(raw.columns) ? [...new Set(raw.columns.filter(key => typeof key === 'string'))].slice(0, 300) : null;
  const sort = raw.sort && typeof raw.sort.key === 'string' && DIRS.has(raw.sort.dir) ? { key: raw.sort.key, dir: raw.sort.dir } : null;
  return {
    name,
    columns: columns && columns.length ? columns : null,
    frozen: text(raw.frozen, 140) || null,
    sort,
    group: text(raw.group, 140),
    filter: text(raw.filter, 200),
  };
}

/** Every DocType's views, cleaned (layout prefs). */
export function cleanViews(raw) {
  const out = {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  for (const [doctype, list] of Object.entries(raw)) {
    if (!Array.isArray(list)) continue;
    const views = list.map(cleanView).filter(Boolean).slice(0, MAX_VIEWS);
    if (views.length) out[doctype] = views;
  }
  return out;
}

/** Add a view, or replace the one of the same name (any case). The newest is last. */
export function saveView(list, view) {
  const clean = cleanView(view);
  if (!clean) return list || [];
  const kept = (list || []).filter(item => item.name.toLowerCase() !== clean.name.toLowerCase());
  return [...kept, clean].slice(-MAX_VIEWS);
}

export const dropView = (list, name) => (list || []).filter(item => item.name !== name);

/**
 * The view of what the grid shows now. `shown` is the keys of the columns on screen; when they
 * are every column the view keeps no column list, so fields added to the DocType later show too.
 */
export function viewFrom(name, { all, shown, frozen, sort, group, filter }) {
  const loose = all.filter(column => !column.pinned).map(column => column.key);
  const kept = shown.filter(key => loose.includes(key));
  return cleanView({ name, columns: kept.length === loose.length ? null : kept, frozen, sort, group, filter });
}

/** The key of the column that stays put on the left: the chosen one, else the DocType's own. */
export function frozenKey(all, frozen) {
  if (frozen && all.some(column => column.key === frozen && column.kind !== 'table')) return frozen;
  return all.find(column => column.pinned)?.key || '';
}

/**
 * The columns with the chosen frozen column first and pinned (D7). Without a choice the
 * DocType's own columns come back unchanged, so the grid's memos keep their identity.
 */
export function arrangeColumns(all, frozen) {
  const key = frozenKey(all, frozen);
  const own = all.find(column => column.pinned)?.key || '';
  if (key === own) return all;
  const at = all.find(column => column.key === key);
  return [{ ...at, pinned: true }, ...all.filter(column => column.key !== key).map(column => (column.pinned ? { ...column, pinned: false } : column))];
}

/** True when a view still fits: its sort, group and columns name columns the DocType has. */
export function viewFits(view, all) {
  const keys = new Set(all.map(column => column.key));
  return !view.columns || view.columns.some(key => keys.has(key));
}

// ---- D6: one field set across DocTypes

/**
 * The fields that two or more of `doctypes` share by fieldname and type, that a person may set:
 * [{fieldname, label, fieldtype, options, doctypes}]. Read-only, table and long fields are left out.
 */
export function sharedFields(schema, doctypes) {
  const found = new Map();
  for (const doctype of doctypes) {
    const meta = schema?.doctypes?.[doctype];
    if (!meta || meta.istable) continue;
    for (const field of meta.fields || []) {
      if (field.read_only || field.no_write_access || SKIP_TYPES.has(field.fieldtype) || !field.fieldname) continue;
      const sign = `${field.fieldname}\n${field.fieldtype}\n${field.fieldtype === 'Select' || field.fieldtype === 'Link' ? field.options || '' : ''}`;
      if (!found.has(sign)) found.set(sign, { fieldname: field.fieldname, label: field.label || field.fieldname, fieldtype: field.fieldtype, options: field.options, doctypes: [] });
      found.get(sign).doctypes.push(doctype);
    }
  }
  return [...found.values()].filter(item => item.doctypes.length > 1)
    .sort((a, b) => b.doctypes.length - a.doctypes.length || a.label.localeCompare(b.label));
}

/**
 * The edits that set `fieldname` to `value` on the open records of `doctypes`:
 * {edits, same, byDoctype}. Records already holding the value are counted, not edited.
 */
export function acrossEdits(entries, fieldname, value, doctypes) {
  const chosen = new Set(doctypes);
  const edits = [];
  const byDoctype = {};
  let same = 0;
  for (const entry of entries) {
    if (!entry.values || !chosen.has(entry.doctype)) continue;
    if (String(entry.values[fieldname] ?? '') === String(value ?? '')) { same += 1; continue; }
    edits.push({ key: entry.key, field: fieldname, value });
    byDoctype[entry.doctype] = (byDoctype[entry.doctype] || 0) + 1;
  }
  return { edits, same, byDoctype };
}

// ---- D5: "=pattern" typed in a cell

/** The pattern typed into a cell as "=…", or '' when the text is not one. "==" keeps a literal "=". */
export function cellPattern(value) {
  if (typeof value !== 'string' || !value.startsWith('=') || value.startsWith('==')) return '';
  const pattern = value.slice(1).trim();
  return pattern.includes('{') ? pattern : '';
}
