// Find & replace and renames that keep links (PDR R15), over the Studio's workspace.
// Ported from the Catalog Builder's rename-model.js. Differences: records are workspace entries, and
// only *new* records can be renamed here (an existing ERPNext record is renamed from the inspector, D6), but
// links in every record, new or existing, follow a renamed new record.
// Everything is pure and returns new state objects, so undo keeps snapshots.
import { TABLE_TYPES } from './grid-model.js';
import { doctypeOf, editableField, identity, naming } from './schema-model.js';

const LINKS = new Set(['Link', 'Dynamic Link']);
const TEXT_TYPES = new Set(['Data', 'Link', 'Dynamic Link', 'Small Text', 'Text', 'Long Text', 'Text Editor']);
const MAX_PASSES = 20;
const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const key = (doctype, name) => JSON.stringify([doctype, name]);

/** The field holding a new record's typed name, or null when ERPNext builds the name. */
export function namingField(doctype, schema) {
  const rule = naming(doctype, schema);
  return rule.kind === 'field' ? rule.field : rule.kind === 'prompt' ? 'name' : null;
}

/** A replacer for text, or null when nothing is searched. Throws on an invalid or empty-matching pattern. */
export function textReplacer({ find = '', replace = '', regex = false, matchCase = false, wholeValue = false }) {
  if (!find) return null;
  const source = regex ? find : find.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = new RegExp(wholeValue ? `^(?:${source})$` : source, matchCase ? 'g' : 'gi');
  if (pattern.test('')) throw new Error('The search matches empty text; make it more specific.');
  return text => {
    pattern.lastIndex = 0;
    if (!pattern.test(text)) return null;
    pattern.lastIndex = 0;
    return regex ? text.replace(pattern, replace) : text.replace(pattern, () => replace);
  };
}

/** Rewrite links in a row and its child rows that point at renamed records. */
function rewriteLinks(doctype, row, schema, renames, skip = null) {
  let next = row;
  for (const field of doctypeOf(schema, doctype)?.fields || []) {
    const value = row[field.fieldname];
    if (value === undefined || value === null || value === '' || field.fieldname === skip) continue;
    if (TABLE_TYPES.has(field.fieldtype)) {
      if (!Array.isArray(value)) continue;
      let children = value;
      value.forEach((child, i) => {
        if (!isRecord(child)) return;
        const updated = rewriteLinks(field.options, child, schema, renames);
        if (updated === child) return;
        if (children === value) children = [...value];
        children[i] = updated;
      });
      if (children !== value) next = { ...next, [field.fieldname]: children };
    } else if (LINKS.has(field.fieldtype)) {
      const target = field.fieldtype === 'Link' ? field.options : row[field.options];
      const to = renames.get(key(target, String(value)));
      if (to !== undefined && to !== value) next = { ...next, [field.fieldname]: to };
    }
  }
  return next;
}

const names = (state, schema) => new Map(state.records.filter(entry => entry.kind === 'new' && entry.values)
  .map(entry => [entry.key, identity(entry.doctype, entry.values, schema)]));

/**
 * Rename new records ([{doctype, from, to}]) and point every link to them at the new name,
 * including records whose names are built from those links (they are renamed in turn).
 * Returns { state, renamed: [{doctype, from, to}] }.
 */
export function renameRecords(state, schema, renames) {
  let records = state.records;
  const done = new Map();
  let pending = new Map(renames.filter(item => item.from && item.to && item.from !== item.to).map(item => [key(item.doctype, item.from), item.to]));
  for (let pass = 0; pending.size && pass < MAX_PASSES; pass += 1) {
    const before = names({ records }, schema);
    records = records.map(entry => {
      if (!entry.values) return entry;
      const field = entry.kind === 'new' ? namingField(entry.doctype, schema) : null;
      const own = field ? pending.get(key(entry.doctype, identity(entry.doctype, entry.values, schema))) : undefined;
      let values = own !== undefined ? { ...entry.values, [field]: own } : entry.values;
      values = rewriteLinks(entry.doctype, values, schema, pending, own !== undefined ? field : null);
      return values === entry.values ? entry : { ...entry, values };
    });
    pending.forEach((to, id) => done.set(id, to));
    // Records named from links (format names, specs named by their Item) changed name; follow them.
    const after = names({ records }, schema);
    const cascade = new Map();
    for (const [entryKey, name] of before) {
      const now = after.get(entryKey);
      const doctype = records.find(entry => entry.key === entryKey)?.doctype;
      const id = key(doctype, name);
      if (name && now && now !== name && !done.has(id)) cascade.set(id, now);
    }
    pending = cascade;
  }
  const renamed = [...done].map(([id, to]) => { const [doctype, from] = JSON.parse(id); return { doctype, from, to }; });
  return { state: { ...state, records }, renamed };
}

function textFields(doctype, row, schema, keys, visit) {
  for (const field of doctypeOf(schema, doctype)?.fields || []) {
    const value = row[field.fieldname];
    if (TABLE_TYPES.has(field.fieldtype) && Array.isArray(value)) {
      value.forEach((child, i) => isRecord(child) && textFields(field.options, child, schema, [...keys, field.fieldname, i], visit));
    } else if (TEXT_TYPES.has(field.fieldtype) && typeof value === 'string' && value && editableField(field)) {
      visit(field, row, value, [...keys, field.fieldname]);
    }
  }
}

const pathText = keys => keys.reduce((text, part) => (typeof part === 'number' ? `${text}[${part}]` : `${text}${text ? '.' : ''}${part}`), '');

/**
 * Plan a find and replace over the workspace. `scope`: 'names' (names of new records; links follow)
 * or 'text' (names plus every editable text and link value, in new and existing records).
 * `doctypes` limits it. Returns [{ id, kind: 'name'|'value', key, doctype, record, keys, path, label, from, to }].
 */
export function findReplace(state, schema, options) {
  const replacer = textReplacer(options);
  if (!replacer) return [];
  const { scope = 'names', doctypes = null } = options;
  const entries = state.records.filter(entry => entry.values && doctypeOf(schema, entry.doctype) && (!doctypes || doctypes.includes(entry.doctype)));
  const changes = [];
  const renamed = new Set();
  for (const entry of entries) {
    if (entry.kind !== 'new') continue;
    const field = namingField(entry.doctype, schema);
    const name = field ? identity(entry.doctype, entry.values, schema) : '';
    const to = name ? replacer(name) : null;
    if (to === null || to === name) continue;
    renamed.add(key(entry.doctype, name));
    changes.push({ id: `${entry.key}|${field}`, kind: 'name', key: entry.key, doctype: entry.doctype, record: name, keys: [field], path: field, label: 'Name', from: name, to });
  }
  if (scope !== 'text') return changes;
  for (const entry of entries) {
    const field = namingField(entry.doctype, schema);
    const record = entry.kind === 'existing' ? entry.name : identity(entry.doctype, entry.values, schema) || `New ${entry.doctype}`;
    textFields(entry.doctype, entry.values, schema, [], (meta, owner, value, keys) => {
      // Names are renamed above (new records) or kept (existing records: use Rename… in the inspector).
      if (keys.length === 1 && (keys[0] === field || (entry.kind === 'existing' && keys[0] === naming(entry.doctype, schema).field))) return;
      const target = meta.fieldtype === 'Link' ? meta.options : meta.fieldtype === 'Dynamic Link' ? owner[meta.options] : null;
      if (target && renamed.has(key(target, value))) return; // The link follows the rename instead.
      const to = replacer(value);
      if (to === null || to === value) return;
      changes.push({ id: `${entry.key}|${keys.join('.')}`, kind: 'value', key: entry.key, doctype: entry.doctype, record, keys,
        path: pathText(keys), label: meta.label || meta.fieldname, from: value, to });
    });
  }
  return changes;
}

function setIn(value, keys, next) {
  if (!keys.length) return next;
  const [head, ...rest] = keys;
  const copy = Array.isArray(value) ? [...value] : { ...value };
  copy[head] = setIn(value?.[head], rest, next);
  return copy;
}

/** Apply chosen changes: values are written, then names are renamed with their links. */
export function applyReplace(state, schema, changes) {
  const byKey = new Map();
  for (const change of changes) if (change.kind === 'value') (byKey.get(change.key) || byKey.set(change.key, []).get(change.key)).push(change);
  const records = state.records.map(entry => {
    const list = byKey.get(entry.key);
    if (!list) return entry;
    return { ...entry, values: list.reduce((values, change) => setIn(values, change.keys, change.to), entry.values) };
  });
  const renames = changes.filter(change => change.kind === 'name').map(({ doctype, from, to }) => ({ doctype, from, to }));
  return renameRecords({ ...state, records }, schema, renames);
}

/** Renames that would collide: Map(index → reason). */
export function renameConflicts(state, schema, renames) {
  const conflicts = new Map();
  const away = new Set(renames.map(item => key(item.doctype, item.from)));
  const taken = new Set(state.records.filter(entry => entry.values).map(entry => key(entry.doctype,
    entry.kind === 'existing' ? entry.name : identity(entry.doctype, entry.values, schema))));
  const targets = new Set();
  renames.forEach((item, i) => {
    const to = String(item.to ?? '').trim();
    const id = key(item.doctype, to);
    if (!to) conflicts.set(i, 'The new name is empty');
    else if (targets.has(id)) conflicts.set(i, `Another change also renames a ${item.doctype} to ${to}`);
    else if (!away.has(id) && taken.has(id)) conflicts.set(i, `${to} is already a ${item.doctype} in this changeset`);
    targets.add(id);
  });
  return conflicts;
}
