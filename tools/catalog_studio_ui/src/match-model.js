// Match files to records by name (speed PDR G1). A rule names a file pattern, the DocTypes it
// applies to and the Attach field it fills:
//
//   {family}_LIT*            → *-Template.hero_image
//   {item_code}.*            → Item.image
//
// In a pattern, {name} is the record's name, {family} its family code (RA01 in ILL-RA01-SW) and any
// other {field} that field's value; * stands for any text. Case, and the difference between "-",
// "_" and " ", are ignored. Pure, so it is tested with node:test.
import { familyCode } from './lifecycle-model.js';
import { doctypeOf, editableField, identity } from './schema-model.js';

export const RULES_KEY = 'illumenate-catalog-studio-file-rules-v1';
export const DEFAULT_RULES_TEXT = [
  '{family}_LIT* → *-Template.hero_image',
  'Spec Dims*{family}* → *-Template.dimensions_image',
  '*{family}*Spec Sheet*.pdf → *-Template.spec_sheet',
  '{name}.* → Item.image',
  '{product_slug}.* → ilL-Webflow-Product.featured_image',
].join('\n');

export const IMAGE_FILE = /\.(png|jpe?g|gif|webp|svg|avif)$/i;
const ATTACH = new Set(['Attach', 'Attach Image']);
const TOKEN = /\{([A-Za-z_]\w*)\}/g;
const ARROW = /\s*(?:→|->)\s*/;
const SEPARATOR = '[-_ ]';
const escape = text => text.replace(/[.+^${}()|[\]\\?]/g, '\\$&');
// Literal text where "-", "_" and " " stand for each other.
const loose = text => escape(text).replace(/[-_ ]/g, SEPARATOR);
const baseName = path => String(path || '').split(/[\\/]/).pop();

/** Rules from text, one per line: `pattern → DocType.field`. Returns { rules, problems }. */
export function parseRules(text) {
  const rules = [];
  const problems = [];
  String(text || '').split('\n').forEach((raw, i) => {
    const line = raw.trim();
    if (!line || line.startsWith('#')) return;
    const parts = line.split(ARROW);
    const target = /^(.+)\.([a-z_][a-z0-9_]*)$/i.exec(parts[1]?.trim() || '');
    if (parts.length !== 2 || !parts[0] || !target) {
      problems.push(`Line ${i + 1}: write it as  pattern → DocType.field`);
      return;
    }
    if (!TOKEN.test(parts[0])) problems.push(`Line ${i + 1}: the pattern needs a {name}, {family} or {field} to tell records apart`);
    TOKEN.lastIndex = 0;
    rules.push({ pattern: parts[0], doctype: target[1].trim(), field: target[2], line: i + 1 });
  });
  return { rules, problems };
}

/** True when a rule's DocType (which may hold *) covers `doctype`. */
export function coversDoctype(glob, doctype) {
  return new RegExp(`^${glob.split('*').map(escape).join('.*')}$`, 'i').test(doctype);
}

/** A token's value on a record: '' when it has none. */
function tokenValue(token, entry, schema) {
  const name = entry.name || identity(entry.doctype, entry.values, schema);
  if (token === 'name') return name;
  if (token === 'family') return familyCode(name) || familyCode(entry.values?.default_profile_family) || '';
  const value = entry.values?.[token];
  return value === undefined || value === null || typeof value === 'object' ? '' : String(value).trim();
}

/** The regular expression for a rule on one record, or null when the record lacks a token. */
export function ruleRegex(pattern, entry, schema) {
  let missing = false;
  const source = pattern.split(TOKEN).map((part, i) => {
    if (i % 2) {
      const value = tokenValue(part, entry, schema);
      if (!value) missing = true;
      return loose(value);
    }
    return part.split('*').map(loose).join('.*');
  }).join('');
  return missing ? null : new RegExp(`^${source}$`, 'i');
}

/** Why a field can't take a file, or '' when it can. */
function fieldProblem(schema, doctype, fieldname, file) {
  const field = doctypeOf(schema, doctype)?.fields.find(item => item.fieldname === fieldname);
  if (!field) return `${doctype} has no ${fieldname} field`;
  if (!ATTACH.has(field.fieldtype)) return `${field.label || fieldname} is not a file field`;
  if (!editableField(field)) return `${field.label || fieldname} can't be changed here`;
  if (field.fieldtype === 'Attach Image' && !IMAGE_FILE.test(file)) return `${field.label || fieldname} takes images only`;
  return '';
}

/**
 * Match `files` (names or paths) to workspace `entries` by `rules`. One file may fill fields on
 * several records (a family's hero image on each of its templates); a field gets one file, the
 * first in name order. Fields that already hold a file are left alone unless `replace` is set.
 *
 * Returns { assignments: [{file, key, doctype, name, field, label, previous}], unmatched: [file],
 * skipped: [{file, reason}] }.
 */
export function matchFiles(files, entries, rules, schema, { replace = false } = {}) {
  const ordered = [...new Set(files)].sort((a, b) => baseName(a).localeCompare(baseName(b), undefined, { numeric: true }));
  const live = entries.filter(entry => entry.values);
  const compiled = [];
  for (const rule of rules) {
    for (const entry of live) {
      if (!coversDoctype(rule.doctype, entry.doctype)) continue;
      const regex = ruleRegex(rule.pattern, entry, schema);
      if (regex) compiled.push({ rule, entry, regex });
    }
  }
  const taken = new Map();
  const assignments = [];
  const skipped = [];
  const unmatched = [];
  for (const file of ordered) {
    const name = baseName(file);
    const hits = compiled.filter(item => item.regex.test(name));
    if (!hits.length) { unmatched.push(file); continue; }
    let used = false;
    const reasons = [];
    for (const { rule, entry } of hits) {
      const problem = fieldProblem(schema, entry.doctype, rule.field, name);
      if (problem) { reasons.push(problem); continue; }
      const slot = `${entry.key}\n${rule.field}`;
      if (taken.has(slot)) { if (taken.get(slot) !== file) reasons.push(`${entry.name || 'a new record'} already gets ${baseName(taken.get(slot))}`); continue; }
      const previous = entry.values[rule.field] || '';
      if (previous && !replace) { reasons.push(`${entry.name || 'a new record'} already has a file in ${rule.field}`); continue; }
      taken.set(slot, file);
      const field = doctypeOf(schema, entry.doctype).fields.find(item => item.fieldname === rule.field);
      assignments.push({ file, key: entry.key, doctype: entry.doctype, name: entry.name || identity(entry.doctype, entry.values, schema) || 'New record',
        field: rule.field, label: field.label || rule.field, previous });
      used = true;
    }
    if (!used) skipped.push({ file, reason: [...new Set(reasons)].join('; ') });
  }
  return { assignments, unmatched, skipped };
}

/**
 * The entries of a ZIP file as [{ path, blob }] (stored and deflated entries; folders and macOS
 * metadata left out). Uses DecompressionStream, so it runs in current browsers and Node.
 */
export async function readZip(buffer) {
  const bytes = new Uint8Array(buffer);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let end = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 65557); i -= 1) {
    if (view.getUint32(i, true) === 0x06054b50) { end = i; break; }
  }
  if (end < 0) throw new Error('This is not a ZIP file');
  const count = view.getUint16(end + 10, true);
  let at = view.getUint32(end + 16, true);
  const out = [];
  const decoder = new TextDecoder();
  for (let n = 0; n < count; n += 1) {
    if (view.getUint32(at, true) !== 0x02014b50) throw new Error('The ZIP file is damaged');
    const method = view.getUint16(at + 10, true);
    const size = view.getUint32(at + 20, true);
    const nameLength = view.getUint16(at + 28, true);
    const extra = view.getUint16(at + 30, true);
    const comment = view.getUint16(at + 32, true);
    const local = view.getUint32(at + 42, true);
    const path = decoder.decode(bytes.subarray(at + 46, at + 46 + nameLength));
    at += 46 + nameLength + extra + comment;
    if (path.endsWith('/') || path.startsWith('__MACOSX/') || baseName(path).startsWith('.')) continue;
    if (method !== 0 && method !== 8) throw new Error(`${path}: this ZIP uses a compression the Studio can't read; zip it again with the standard settings`);
    const start = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true);
    const data = bytes.slice(start, start + size);
    const blob = method === 0 ? new Blob([data])
      : await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).blob();
    out.push({ path, blob });
  }
  return out;
}

/** The rules text saved in this browser, or the defaults. */
export function savedRules(storage) {
  try { return storage?.getItem(RULES_KEY) || DEFAULT_RULES_TEXT; } catch { return DEFAULT_RULES_TEXT; }
}

export function saveRules(storage, text) {
  try {
    if (text.trim() === DEFAULT_RULES_TEXT) storage?.removeItem(RULES_KEY); else storage?.setItem(RULES_KEY, text);
  } catch { /* private browsing: the rules last for this visit */ }
}
