// Changesets as files (PDR R22) and the one-time import of the old builder's browser drafts (WP 2.6).
//
// Export writes { studio: 1, title, ops, media } as YAML. Import reads that back, or a Catalog Builder
// catalog ({ records: { doctype: [values] } }, the CLI and "Save draft" format), as operations for a
// new changeset. Pure apart from the `storage` passed in, so it is tested with node:test.

export const FILE_VERSION = 1;
export const OLD_DRAFTS = 'illumenate-product-catalog-v2';
export const OLD_STARTERS = 'illumenate-catalog-starters-v1';
export const IMPORTED_FLAG = 'illumenate-catalog-studio-imported-v1';
const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const OPS = new Set(['create', 'update', 'deactivate']);

/** The file for a changeset. */
export function exportDoc({ title, ops, media }) {
  const doc = { studio: FILE_VERSION, title: title || '', exported: new Date().toISOString(), ops };
  if (media?.rows?.length) doc.media = { rows: media.rows, ...(media.zip ? { zip: media.zip } : {}) };
  return doc;
}

/** A file name from a title: "CA03 kit + tape fixes" → "ca03-kit-tape-fixes.yaml". */
export function fileName(title) {
  const slug = String(title || 'changeset').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
  return `${slug || 'changeset'}.yaml`;
}

/** Operations from catalog records ({doctype: [values]}), as creates. Returns { ops, skipped }. */
export function catalogOps(records, known = null) {
  const ops = [];
  const skipped = [];
  let seq = 0;
  for (const [doctype, rows] of Object.entries(isRecord(records) ? records : {})) {
    if (!Array.isArray(rows)) continue;
    if (known && !known(doctype)) { skipped.push(`${doctype}: not a catalog DocType you can edit here`); continue; }
    for (const row of rows) {
      if (!isRecord(row)) continue;
      seq += 1;
      ops.push({ id: `r${seq}`, op: 'create', doctype, values: structuredClone(row) });
    }
  }
  return { ops, skipped };
}

/**
 * What a parsed file holds: { title, ops, media, skipped, kind: 'studio' | 'catalog' }.
 * Throws an Error with a readable message for anything else.
 */
export function importDoc(doc, known = null) {
  if (!isRecord(doc)) throw new Error('This file is not a changeset or a catalog.');
  if (doc.studio !== undefined) {
    if (Number(doc.studio) > FILE_VERSION) throw new Error('This file was written by a newer Catalog Studio. Reload the page and try again.');
    const ops = Array.isArray(doc.ops) ? doc.ops.filter(op => isRecord(op) && OPS.has(op.op) && typeof op.doctype === 'string') : [];
    const skipped = [];
    const kept = ops.filter(op => !known || known(op.doctype) || (skipped.push(`${op.doctype}: not a catalog DocType you can edit here`), false));
    const media = isRecord(doc.media) && Array.isArray(doc.media.rows) ? { rows: doc.media.rows.filter(isRecord), zip: typeof doc.media.zip === 'string' ? doc.media.zip : null } : null;
    // Ids are the workspace's record keys; renumber so they never clash with the editor's own.
    return { kind: 'studio', title: String(doc.title || ''), ops: kept.map((op, i) => ({ ...op, id: `r${i + 1}` })), media, skipped };
  }
  if (isRecord(doc.records)) {
    const { ops, skipped } = catalogOps(doc.records, known);
    const title = doc.series_name ? `${doc.series_name} (from a catalog file)` : 'From a catalog file';
    return { kind: 'catalog', title, ops, media: null, skipped };
  }
  throw new Error('This file has neither changeset operations nor catalog records.');
}

function read(storage, key) {
  try { return JSON.parse(storage?.getItem(key) ?? 'null'); } catch { return null; }
}

const recordCount = catalog => Object.values(catalog?.records || {}).reduce((sum, rows) => sum + (Array.isArray(rows) ? rows.length : 0), 0);

/**
 * The old Catalog Builder's work in this browser: drafts (one per product type), saved starters and
 * the row recipes saved in drafts. Returns { drafts: [{id, label, count, catalog}], starters, recipes }.
 */
export function oldWork(storage) {
  const saved = read(storage, OLD_DRAFTS);
  const drafts = [];
  const recipes = [];
  for (const [type, catalog] of Object.entries(isRecord(saved?.drafts) ? saved.drafts : {})) {
    if (!isRecord(catalog?.records)) continue;
    const count = recordCount(catalog);
    if (count) drafts.push({ id: `draft:${type}`, label: `${catalog.series_name || type} draft (${type})`, count, catalog });
    for (const recipe of Array.isArray(catalog.builder?.recipes) ? catalog.builder.recipes : []) {
      if (isRecord(recipe) && typeof recipe.name === 'string' && Array.isArray(recipe.axes) && isRecord(recipe.fields)) recipes.push(recipe);
    }
  }
  const starters = (Array.isArray(read(storage, OLD_STARTERS)) ? read(storage, OLD_STARTERS) : [])
    .filter(item => isRecord(item) && typeof item.label === 'string' && isRecord(item.catalog?.records))
    .map(item => ({ ...item, count: recordCount(item.catalog) }));
  return { drafts, starters, recipes };
}

/** True when there is old work to offer and it was not imported (or dismissed) before. */
export function hasOldWork(storage) {
  if (read(storage, IMPORTED_FLAG)) return false;
  const work = oldWork(storage);
  return Boolean(work.drafts.length || work.starters.length || work.recipes.length);
}

export function markImported(storage) {
  try { storage?.setItem(IMPORTED_FLAG, JSON.stringify({ at: new Date().toISOString() })); } catch { /* A convenience only. */ }
}

/** save_recipe arguments for an old saved starter (a Records recipe). */
export function starterRecipe(starter) {
  return {
    recipe_name: starter.label, kind: 'Records', description: starter.description || 'Imported from the Catalog Builder.',
    product_type: starter.productType || starter.catalog.product_type || '', code: starter.code || '', series: starter.series || '',
    product_name: starter.name || '', body: { records: starter.catalog.records, external_links: starter.catalog.external_links || {} },
  };
}

/** save_recipe arguments for an old generator recipe (a Rows recipe). */
export function rowsRecipe(recipe) {
  return {
    recipe_name: recipe.name, kind: 'Rows', description: 'Imported from the Catalog Builder.', product_type: '',
    body: { doctype: recipe.doctype, axes: recipe.axes, fields: recipe.fields },
  };
}
