// Findings from the browser (checks.js) and the server (engine.run) indexed by record and cell,
// so the grid, inspector, tabs and changes bar can all read them the same way.

/**
 * {doctype, name} when a finding says a linked record is missing ("Item X not found: add it…").
 * DocType names can hold spaces, so the longest of `doctypes` that starts the message wins.
 */
export function missingLink(message, doctypes = []) {
  const match = /^(.+) not found: add it to this changeset/.exec(String(message || ''));
  if (!match) return null;
  const doctype = [...doctypes].sort((a, b) => b.length - a.length).find(name => match[1].startsWith(`${name} `));
  return doctype ? { doctype, name: match[1].slice(doctype.length + 1) } : null;
}

/** The record key of an operation id: "r3/rename" → "r3". */
export const keyOf = id => String(id || '').split('/', 1)[0];

/** "allowed_options[0].finish" → "allowed_options". */
export const topField = path => String(path || '').split(/[[.]/, 1)[0];

/**
 * Merge local findings with a server run response into
 *   { byKey: Map(key → { cells: Map(field → [{message, level, source}]), row: [...], conflicts: {field: {...}}, result }),
 *     general: [{message, level}], errors, warnings }
 * Server findings name an operation id, which is the record's key.
 */
export function indexFindings(local = [], run = null, keys = null) {
  const byKey = new Map();
  const general = [];
  const slot = key => {
    if (!byKey.has(key)) byKey.set(key, { cells: new Map(), row: [], conflicts: {}, result: null });
    return byKey.get(key);
  };
  const add = (key, field, message, level, source) => {
    if (keys && !keys.has(key)) { general.push({ message, level, source }); return; }
    const target = slot(key);
    const item = { message, level, source, path: field || '' };
    if (!field) { target.row.push(item); return; }
    const top = topField(field);
    if (!target.cells.has(top)) target.cells.set(top, []);
    const list = target.cells.get(top);
    if (!list.some(other => other.message === message && other.path === item.path)) list.push(item);
  };
  for (const item of local) add(item.key, item.field, item.message, item.level || 'error', 'local');
  if (run) {
    for (const message of run.errors || []) general.push({ message, level: 'error', source: 'server' });
    for (const item of run.findings || []) {
      if (item.op) add(keyOf(item.op), item.field, item.message, item.level || 'error', 'server');
      else general.push({ message: item.message, level: item.level || 'error', source: 'server' });
    }
    for (const [id, fields] of Object.entries(run.conflicts || {})) {
      const key = keyOf(id);
      if (keys && !keys.has(key)) continue;
      Object.assign(slot(key).conflicts, fields);
    }
    for (const result of run.results || []) {
      if (result.where) {
        // A record a bulk change matched: only its problems show, on the bulk change.
        if (['error', 'skipped', 'conflict'].includes(result.status) && result.message) add(result.where, '', `${result.name}: ${result.message}`, 'error', 'server');
        continue;
      }
      const key = keyOf(result.id);
      if (keys && !keys.has(key)) continue;
      const target = slot(key);
      if (!target.result || result.op !== 'rename') target.result = result;
      if (['error', 'skipped'].includes(result.status) && result.message) add(key, '', result.message, 'error', 'server');
      if (result.status === 'conflict') Object.assign(target.conflicts, result.conflicts || {});
      for (const warning of result.warnings || []) add(key, '', warning, 'warning', 'server');
    }
  }
  let errors = general.filter(item => item.level === 'error').length;
  let warnings = general.length - errors;
  for (const target of byKey.values()) {
    const all = [...target.row, ...[...target.cells.values()].flat()];
    errors += all.filter(item => item.level === 'error').length + Object.keys(target.conflicts).length;
    warnings += all.filter(item => item.level !== 'error').length;
  }
  return { byKey, general, errors, warnings };
}

/** The worst level on a record: 'error' | 'warning' | 'conflict' | ''. */
export function recordLevel(index, key) {
  const target = index.byKey.get(key);
  if (!target) return '';
  if (Object.keys(target.conflicts).length) return 'conflict';
  const all = [...target.row, ...[...target.cells.values()].flat()];
  if (all.some(item => item.level === 'error')) return 'error';
  return all.length ? 'warning' : '';
}

export function cellFindings(index, key, field) {
  return index.byKey.get(key)?.cells.get(field) || [];
}
