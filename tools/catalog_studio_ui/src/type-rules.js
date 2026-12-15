// Tier 1 rules by product type (speed PDR I1) and the Item variant guard (I2): the causes of most
// failed checks in production (§2.5), caught as you type. They read only the workspace: a rule that
// needs a record that isn't open is left to the server's check (tier 2, item_rules.py and the
// DocTypes' own validation), which has the final word.
import { changedFields, status } from './changeset-model.js';
import { doctypeOf, identity } from './schema-model.js';

const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0);

/**
 * Fields a product type needs before it can be published, though the form does not require them.
 * Warnings on new records: they don't block Apply.
 */
export const TYPE_RULES = [
  { doctype: 'ilL-Extrusion-Kit-Template', field: 'hero_image', message: 'Add the Hero Image: the kit page and spec sheet show it' },
  { doctype: 'ilL-Webflow-Product', field: 'sublabel', when: ['product_type', ['Fixture Template', 'Extrusion Kit', 'LED Tape', 'COB Tape', 'LED Neon']],
    message: 'Add the Sublabel: the website shows it under the product name' },
];

const TAPE_TEMPLATE = 'ilL-Tape-Neon-Template';
const TAPE_SPEC = 'ilL-Spec-LED Tape';
/** Tape spec categories a tape or neon template accepts, as configuration_contract.spec_categories_for. */
export const specCategoriesFor = category => (category === 'COB Tape' ? ['COB Tape', 'LED Tape'] : [category]);

// Item fields whose change re-checks the variant rules on an update (item_rules.FIELDS).
const ITEM_FIELDS = new Set(['has_variants', 'variant_of', 'attributes', 'stock_uom']);
const valueKey = value => (typeof value === 'number' || /^-?\d+(\.\d+)?$/.test(String(value).trim()) ? String(Number(value)) : String(value ?? '').trim());

function nameOf(entry, schema) {
  return entry.kind === 'existing' ? entry.name : identity(entry.doctype, entry.values, schema);
}

/** Records of `doctype` in the workspace by name. */
function byName(state, doctype, schema) {
  const map = new Map();
  for (const entry of state.records) if (entry.doctype === doctype && entry.values) map.set(nameOf(entry, schema), entry);
  return map;
}

function attributeRows(values) {
  return (Array.isArray(values?.attributes) ? values.attributes : []).filter(row => row && row.attribute);
}

/** The Item variant guard (I2), the same rules and words as item_rules.findings. */
function itemFindings(state, schema, push) {
  if (!doctypeOf(schema, 'Item')) return;
  const items = byName(state, 'Item', schema);
  const seen = new Map();
  for (const entry of state.records) {
    if (entry.doctype !== 'Item' || !entry.values) continue;
    const kind = status(entry);
    if (kind === 'existing' || kind === 'deactivating') continue;
    if (kind !== 'new' && !changedFields(entry).some(field => ITEM_FIELDS.has(field))) continue;
    const values = entry.values;
    const rows = attributeRows(values);
    const add = (field, message) => push(entry.key, field, message);
    if (values.has_variants) {
      if (!rows.length) add('attributes', 'Please specify at least one attribute in the Attributes table: a template Item (Has Variants) needs its variant attributes');
      if (values.variant_of) add('variant_of', 'A template Item (Has Variants) cannot also be a variant');
      continue;
    }
    if (!values.variant_of) continue;
    const template = items.get(values.variant_of)?.values;
    if (!rows.length) {
      const expected = attributeRows(template).map(row => row.attribute);
      add('attributes', `Attribute table is mandatory for a variant: add ${expected.length ? expected.join(', ') : 'its attributes'}`);
    }
    if (!template) continue; // The server checks against the template on the site.
    if (!template.has_variants) { add('variant_of', `${values.variant_of} is not a template Item: tick Has Variants on it first`); continue; }
    const expected = attributeRows(template).map(row => row.attribute);
    if (rows.length) {
      const names = rows.map(row => row.attribute);
      const missing = expected.filter(name => !names.includes(name));
      const extra = names.filter(name => !expected.includes(name));
      if (missing.length) add('attributes', `Add a value for ${missing.join(', ')}, as on template ${values.variant_of}`);
      if (extra.length) add('attributes', `${extra.join(', ')} is not an attribute of template ${values.variant_of}`);
      rows.forEach((row, i) => { if (isEmpty(row.attribute_value)) add(`attributes[${i}].attribute_value`, `${row.attribute} needs a value`); });
      if (!missing.length && !extra.length && rows.every(row => !isEmpty(row.attribute_value))) {
        const combo = `${values.variant_of}\u0000${rows.map(row => `${row.attribute}=${valueKey(row.attribute_value)}`).sort().join('\u0000')}`;
        if (seen.has(combo)) add('attributes', `Item variant ${seen.get(combo)} exists with same attributes`);
        else seen.set(combo, nameOf(entry, schema) || 'another row');
      }
    }
    if (values.stock_uom && template.stock_uom && values.stock_uom !== template.stock_uom) {
      add('stock_uom', `Default Unit of Measure for Variant '${values.stock_uom}' must be same as in Template '${template.stock_uom}'`);
    }
  }
}

/** [{key, field, message, level}] from the product-type rules and the Item variant guard. */
export function typeFindings(state, schema) {
  const out = [];
  const push = (key, field, message, level = 'error') => out.push({ key, field, message, level });
  for (const entry of state.records) {
    if (!entry.values || status(entry) !== 'new') continue;
    for (const rule of TYPE_RULES) {
      if (rule.doctype !== entry.doctype) continue;
      if (!doctypeOf(schema, entry.doctype)?.fields.some(field => field.fieldname === rule.field)) continue;
      if (rule.when && !rule.when[1].includes(entry.values[rule.when[0]])) continue;
      if (isEmpty(entry.values[rule.field])) push(entry.key, rule.field, rule.message, 'warning');
    }
  }
  // A tape or neon template's specs must be of its category (the template's own validation).
  const specs = byName(state, TAPE_SPEC, schema);
  for (const entry of state.records) {
    if (entry.doctype !== TAPE_TEMPLATE || !entry.values || ['existing', 'deactivating'].includes(status(entry))) continue;
    const category = entry.values.product_category;
    if (!category) continue;
    const accepted = specCategoriesFor(category);
    (entry.values.allowed_tape_specs || []).forEach((row, i) => {
      const spec = specs.get(row?.tape_spec)?.values;
      if (spec?.product_category && !accepted.includes(spec.product_category)) {
        push(entry.key, `allowed_tape_specs[${i}].tape_spec`, `Tape Spec '${row.tape_spec}' has product category '${spec.product_category}' but this template is for '${category}'`);
      }
    });
  }
  itemFindings(state, schema, push);
  return out;
}
