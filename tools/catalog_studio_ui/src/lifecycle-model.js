// Lifecycle (speed PDR §5.F): Retire family (LC1) and Change status (LC3). Pure functions over the
// workspace state and the live schema, tested with node:test.
import { edit, findExisting, setDeactivate, setRename } from './changeset-model.js';
import { deactivateField, doctypeOf, editableField } from './schema-model.js';

const isTemplate = doctype => doctype.endsWith('-Template');
export const PRODUCT = 'ilL-Webflow-Product';
const DISCONTINUED = 'Discontinued';
// Fields on a Webflow Product that name the template it was made from.
const PRODUCT_TEMPLATE_FIELDS = ['fixture_template', 'tape_neon_template', 'kit_template', 'led_sheet_template', 'driver_template', 'controller_template'];
// Lifecycle fields, by name, in the order the status dialog offers them.
const STATUS_FIELDS = ['product_status', 'webflow_status', 'status'];

const choices = field => String(field?.options || '').split('\n').filter(Boolean);
const fieldOf = (schema, doctype, name) => doctypeOf(schema, doctype)?.fields.find(field => field.fieldname === name) || null;

/** The family code in a template's name: ILL-RA01-SW → RA01, KIT-BN03 → BN03; '' when none. */
export function familyCode(name) {
  const match = /(?:^|[-_ ])([A-Z]{1,4}\d{2,3}[A-Z]?)(?=$|[-_ ])/i.exec(String(name || '').replace(/^zzz_/i, ''));
  return match ? match[1].toUpperCase() : '';
}

/** The templates a retire starts from: the record itself, or the templates its Webflow Product names. */
export function retireRoots(doctype, values, name, schema) {
  if (isTemplate(doctype)) return [{ doctype, name }];
  if (doctype !== PRODUCT) return [];
  return PRODUCT_TEMPLATE_FIELDS.map(key => fieldOf(schema, doctype, key))
    .filter(field => field?.fieldtype === 'Link' && field.options && values?.[field.fieldname])
    .map(field => ({ doctype: field.options, name: String(values[field.fieldname]) }));
}

/**
 * What a retire does to one record already in the workspace: [{field, value}] edits and whether it
 * is deactivated. Templates get Product Status Discontinued (Is Active follows it on save);
 * Webflow Products get Webflow Status Discontinued and are deactivated; the rest are deactivated.
 */
export function retireAction(doctype, schema, values = {}) {
  const edits = [];
  const off = deactivateField(doctype, schema);
  const alreadyOff = off && values?.[off.fieldname] !== undefined && Number(values[off.fieldname]) === Number(off.value);
  let deactivate = Boolean(off) && !alreadyOff;
  const status = fieldOf(schema, doctype, 'product_status');
  if (isTemplate(doctype) && status && choices(status).includes(DISCONTINUED) && editableField(status)) {
    // Is Active follows Product Status on save; a template already out of use is left alone.
    if (!['Archived', DISCONTINUED].includes(values?.product_status)) edits.push({ field: 'product_status', value: DISCONTINUED });
    deactivate = false;
  }
  const webflow = fieldOf(schema, doctype, 'webflow_status');
  if (doctype === PRODUCT && webflow && choices(webflow).includes(DISCONTINUED) && editableField(webflow)
    && !['Archived', DISCONTINUED].includes(values?.webflow_status)) edits.push({ field: 'webflow_status', value: DISCONTINUED });
  return { edits, deactivate };
}

/**
 * Apply a retire plan to a state that holds the plan's records: [{doctype, name}] each retired as
 * retireAction says, and the templates renamed to zzz_<name> when `rename` is set (SD3).
 * Returns {state, retired, renamed, missing}.
 */
export function retire(state, schema, records, { rename = false } = {}) {
  let next = state;
  let retired = 0;
  let renamed = 0;
  const missing = [];
  for (const { doctype, name } of records) {
    const entry = findExisting(next, doctype, name);
    if (!entry) { missing.push(`${doctype} ${name}`); continue; }
    const action = retireAction(doctype, schema, entry.values);
    const renaming = rename && isTemplate(doctype) && doctypeOf(schema, doctype)?.allow_rename && !/^zzz_/i.test(name);
    if (!action.edits.length && !action.deactivate && !renaming) continue;
    if (action.edits.length) next = edit(next, action.edits.map(item => ({ key: entry.key, ...item })));
    if (action.deactivate && !entry.deactivate) next = setDeactivate(next, entry.key, true);
    retired += 1;
    if (renaming) {
      next = setRename(next, entry.key, `zzz_${name}`);
      renamed += 1;
    }
  }
  return { state: next, retired, renamed, missing };
}

/**
 * The lifecycle fields of a DocType for Change status (LC3): [{key, label, options, kind}].
 * Select status fields come first, then the field that takes a record out of use, as Active.
 */
export function lifecycleFields(doctype, schema) {
  const found = STATUS_FIELDS.map(name => fieldOf(schema, doctype, name))
    .filter(field => field && field.fieldtype === 'Select' && editableField(field) && !field.hidden)
    .map(field => ({ key: field.fieldname, label: field.label || field.fieldname, options: choices(field), kind: 'select' }));
  const off = deactivateField(doctype, schema);
  const owned = off && fieldOf(schema, doctype, off.fieldname);
  // Templates' Is Active follows Product Status: offering both would fight on save.
  if (off && editableField(owned) && !found.some(field => field.key === 'product_status')) {
    found.push({ key: off.fieldname, label: 'Active', options: ['Active', 'Inactive'], kind: 'active', off: off.value });
  }
  return found;
}

/** Why a record can't move from `from` to `to` in `field`, or '' when it can. */
export function transitionProblem(field, from, to, values) {
  if (field === 'product_status' && to === 'Active + Live' && !values?.webflow_product) return 'link a Webflow Product first';
  if (field === 'webflow_status' && to === 'Archived') return 'archiving needs an approval: use the product form';
  if (field === 'webflow_status' && from === 'Archived') return 'bringing an archived product back needs an approval: use the product form';
  return '';
}

/**
 * Edits that set `field` to `to` on `entries` (LC3), with the records skipped and why:
 * {edits, deactivate: [keys], reactivate: [keys], skipped: [{key, reason}], same}.
 */
export function statusEdits(doctype, entries, field, to, schema) {
  const target = lifecycleFields(doctype, schema).find(item => item.key === field);
  const result = { edits: [], deactivate: [], reactivate: [], skipped: [], same: 0 };
  if (!target) return result;
  for (const entry of entries) {
    if (target.kind === 'active') {
      const stored = Number(entry.values?.[field] ?? 0) === Number(target.off);
      const pending = entry.kind === 'existing' && entry.deactivate;
      if (to === 'Inactive') {
        if (stored || pending) { result.same += 1; continue; }
        if (entry.kind === 'existing') result.deactivate.push(entry.key);
        else result.edits.push({ key: entry.key, field, value: target.off });
      } else {
        if (!stored && !pending) { result.same += 1; continue; }
        if (pending) result.reactivate.push(entry.key);
        if (stored) result.edits.push({ key: entry.key, field, value: Number(!target.off) });
      }
      continue;
    }
    const from = entry.values?.[field] ?? '';
    if (from === to) { result.same += 1; continue; }
    const problem = transitionProblem(field, entry.kind === 'existing' ? entry.base?.[field] ?? from : from, to, entry.values);
    if (problem) { result.skipped.push({ key: entry.key, reason: problem }); continue; }
    result.edits.push({ key: entry.key, field, value: to });
  }
  return result;
}
