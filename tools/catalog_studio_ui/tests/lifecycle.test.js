// Speed PDR S6: product-type rules (I1), the Item variant guard (I2), the cascade summary (I3),
// Retire family (LC1) and Change status (LC3).
import test from 'node:test';
import assert from 'node:assert/strict';
import { addExisting, addNew, emptyState, toOps } from '../src/changeset-model.js';
import { localFindings } from '../src/checks.js';
import { cascadeGroups } from '../src/findings-model.js';
import { familyCode, lifecycleFields, retire, retireAction, retireRoots, statusEdits, transitionProblem } from '../src/lifecycle-model.js';
import { typeFindings } from '../src/type-rules.js';

const TEMPLATE = 'ilL-Fixture-Template';
const PRODUCT = 'ilL-Webflow-Product';
const ELIGIBLE = 'ilL-Rel-Driver-Eligibility';
const KIT = 'ilL-Extrusion-Kit-Template';
const TAPE = 'ilL-Tape-Neon-Template';
const SPEC = 'ilL-Spec-LED Tape';
const schema = { doctypes: {
  [TEMPLATE]: { autoname: 'field:template_code', allow_rename: 1, fields: [
    { fieldname: 'template_code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'product_status', label: 'Product Status', fieldtype: 'Select', options: 'Draft\nActive\nActive + Live\nInternal Only\nDiscontinued\nArchived' },
    { fieldname: 'is_active', fieldtype: 'Check' },
    { fieldname: 'webflow_product', fieldtype: 'Link', options: PRODUCT },
  ] },
  [PRODUCT]: { autoname: 'field:product_slug', fields: [
    { fieldname: 'product_slug', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'product_type', fieldtype: 'Select', options: 'Fixture Template\nDriver\nExtrusion Kit' },
    { fieldname: 'sublabel', label: 'Sublabel', fieldtype: 'Data' },
    { fieldname: 'webflow_status', label: 'Webflow Status', fieldtype: 'Select', options: 'Webflow Draft\nPublished\nDiscontinued\nArchived' },
    { fieldname: 'is_active', fieldtype: 'Check' },
    { fieldname: 'fixture_template', fieldtype: 'Link', options: TEMPLATE, read_only: 1 },
    { fieldname: 'kit_template', fieldtype: 'Link', options: KIT, read_only: 1 },
  ] },
  [ELIGIBLE]: { autoname: 'hash', fields: [{ fieldname: 'fixture_template', fieldtype: 'Link', options: TEMPLATE }, { fieldname: 'is_active', fieldtype: 'Check' }] },
  [KIT]: { autoname: 'field:kit_code', fields: [{ fieldname: 'kit_code', fieldtype: 'Data', reqd: 1 }, { fieldname: 'hero_image', fieldtype: 'Attach Image' }] },
  [TAPE]: { autoname: 'field:code', fields: [{ fieldname: 'code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'product_category', fieldtype: 'Select', options: 'LED Tape\nCOB Tape\nLED Neon', reqd: 1 },
    { fieldname: 'allowed_tape_specs', fieldtype: 'Table', options: 'ilL-Child-Tape-Neon-Allowed-Spec' }] },
  'ilL-Child-Tape-Neon-Allowed-Spec': { istable: 1, fields: [{ fieldname: 'tape_spec', fieldtype: 'Link', options: SPEC, reqd: 1 }] },
  [SPEC]: { autoname: 'field:spec', fields: [{ fieldname: 'spec', fieldtype: 'Data', reqd: 1 }, { fieldname: 'product_category', fieldtype: 'Select', options: 'LED Tape\nCOB Tape\nLED Neon' }] },
  Item: { autoname: 'field:item_code', fields: [
    { fieldname: 'item_code', fieldtype: 'Data', reqd: 1 }, { fieldname: 'stock_uom', fieldtype: 'Link', options: 'UOM' },
    { fieldname: 'disabled', fieldtype: 'Check' }, { fieldname: 'has_variants', fieldtype: 'Check' }, { fieldname: 'variant_of', fieldtype: 'Link', options: 'Item' },
    { fieldname: 'attributes', fieldtype: 'Table', options: 'Item Variant Attribute' }] },
  'Item Variant Attribute': { istable: 1, fields: [{ fieldname: 'attribute', fieldtype: 'Link', options: 'Item Attribute' }, { fieldname: 'attribute_value', fieldtype: 'Data' }] },
} };

function build(rows) {
  let state = emptyState();
  for (const [doctype, values] of rows) state = addNew(state, doctype, schema, values).state;
  return state;
}
const loaded = (state, doctype, records) => addExisting(state, doctype, records.map(([name, record]) => ({ name, modified: '2026-12-13 10:00:00', record }))).state;
const messages = (found, key) => found.filter(item => !key || item.key === key).map(item => `${item.field}: ${item.message}`);

test('product-type rules warn about the kit hero image and the product sublabel on new records', () => {
  const state = build([[KIT, { kit_code: 'KIT-RA01' }], [PRODUCT, { product_slug: 'ra01', product_type: 'Fixture Template' }], [PRODUCT, { product_slug: 'drv', product_type: 'Driver' }]]);
  const found = typeFindings(state, schema);
  assert.deepEqual(found.map(item => [item.field, item.level]), [['hero_image', 'warning'], ['sublabel', 'warning']], 'a driver product needs no sublabel');
});

test('a tape template may only list specs of its category (COB Tape also takes LED Tape)', () => {
  const state = build([[SPEC, { spec: 'NEON-1', product_category: 'LED Neon' }], [SPEC, { spec: 'TAPE-1', product_category: 'LED Tape' }],
    [TAPE, { code: 'T1', product_category: 'COB Tape', allowed_tape_specs: [{ tape_spec: 'TAPE-1' }, { tape_spec: 'NEON-1' }, { tape_spec: 'ELSEWHERE' }] }]]);
  assert.deepEqual(messages(typeFindings(state, schema)), ["allowed_tape_specs[1].tape_spec: Tape Spec 'NEON-1' has product category 'LED Neon' but this template is for 'COB Tape'"]);
});

test('the Item variant guard catches the rules that failed 36 rows in production', () => {
  const state = build([
    ['Item', { item_code: 'CH-RA01', has_variants: 1, stock_uom: 'Nos', attributes: [{ attribute: 'Finish' }] }],
    ['Item', { item_code: 'CH-RA01-BK', variant_of: 'CH-RA01', stock_uom: 'Foot', attributes: [{ attribute: 'Finish', attribute_value: 'BK' }] }],
    ['Item', { item_code: 'CH-RA01-BK2', variant_of: 'CH-RA01', stock_uom: 'Nos', attributes: [{ attribute: 'Finish', attribute_value: 'BK' }] }],
    ['Item', { item_code: 'CH-RA01-WH', variant_of: 'CH-RA01' }],
    ['Item', { item_code: 'CH-RA01-X', variant_of: 'CH-RA01', attributes: [{ attribute: 'Finish', attribute_value: 'WH' }, { attribute: 'Lens', attribute_value: 'FR' }] }],
    ['Item', { item_code: 'TPL-EMPTY', has_variants: 1 }],
    ['Item', { item_code: 'ON-SITE-1', variant_of: 'NOT-OPEN' }],
  ]);
  const found = messages(typeFindings(state, schema));
  assert.deepEqual(found, [
    "stock_uom: Default Unit of Measure for Variant 'Foot' must be same as in Template 'Nos'",
    'attributes: Item variant CH-RA01-BK exists with same attributes',
    'attributes: Attribute table is mandatory for a variant: add Finish',
    'attributes: Lens is not an attribute of template CH-RA01',
    'attributes: Please specify at least one attribute in the Attributes table: a template Item (Has Variants) needs its variant attributes',
    'attributes: Attribute table is mandatory for a variant: add its attributes',
  ]);
  assert.ok(localFindings(state, schema).some(item => item.message.startsWith('Item variant CH-RA01-BK exists')), 'tier 1 includes the guard');
});

test('the cascade summary counts skipped records under the record that failed first', () => {
  const rows = [
    { doctype: KIT, name: 'KIT-BN03', status: 'error', message: 'Value missing' },
    { doctype: 'Item', name: 'EC-BN03', status: 'skipped', message: `Depends on ${KIT} KIT-BN03, which failed` },
    { doctype: ELIGIBLE, name: 'E1', status: 'skipped', message: 'Depends on Item EC-BN03, which failed' },
    { doctype: ELIGIBLE, name: 'E2', status: 'skipped', message: 'Depends on Item OTHER, which failed' },
    { doctype: 'Item', name: 'OK', status: 'created', message: '' },
  ];
  const { rest, groups } = cascadeGroups(rows, row => `${row.doctype} ${row.name}`, row => row.message);
  assert.deepEqual(rest.map(row => row.name), ['KIT-BN03', 'OK']);
  assert.deepEqual(groups.map(group => [group.root, group.count]), [[`${KIT} KIT-BN03`, 2], ['Item OTHER', 1]]);
});

test('family codes and the templates a product retires', () => {
  assert.equal(familyCode('ILL-RA01-SW'), 'RA01');
  assert.equal(familyCode('KIT-BN03'), 'BN03');
  assert.equal(familyCode('zzz_ILL-MS17-TW'), 'MS17');
  assert.equal(familyCode('Driver'), '');
  assert.deepEqual(retireRoots(PRODUCT, { fixture_template: 'ILL-RA01-SW' }, 'ra01', schema), [{ doctype: TEMPLATE, name: 'ILL-RA01-SW' }]);
  assert.deepEqual(retireRoots(TEMPLATE, {}, 'ILL-RA01-SW', schema), [{ doctype: TEMPLATE, name: 'ILL-RA01-SW' }]);
  assert.deepEqual(retireRoots('Item', {}, 'X', schema), []);
});

test('retire discontinues templates and products, deactivates rows and renames on request', () => {
  let state = loaded(emptyState(), TEMPLATE, [['ILL-RA01-SW', { template_code: 'ILL-RA01-SW', product_status: 'Active + Live', is_active: 1, webflow_product: 'ra01' }],
    ['ILL-RA02-SW', { template_code: 'ILL-RA02-SW', product_status: 'Archived', is_active: 0 }]]);
  state = loaded(state, PRODUCT, [['ra01', { product_slug: 'ra01', webflow_status: 'Published', is_active: 1 }]]);
  state = loaded(state, ELIGIBLE, [['E1', { fixture_template: 'ILL-RA01-SW', is_active: 1 }], ['E2', { fixture_template: 'ILL-RA01-SW', is_active: 0 }]]);
  const records = [[TEMPLATE, 'ILL-RA01-SW'], [TEMPLATE, 'ILL-RA02-SW'], [PRODUCT, 'ra01'], [ELIGIBLE, 'E1'], [ELIGIBLE, 'E2'], [ELIGIBLE, 'GONE']].map(([doctype, name]) => ({ doctype, name }));
  const outcome = retire(state, schema, records, { rename: true });
  assert.equal(outcome.retired, 4);
  assert.equal(outcome.renamed, 2);
  assert.deepEqual(outcome.missing, [`${ELIGIBLE} GONE`]);
  const ops = toOps(outcome.state, schema).map(op => `${op.op} ${op.doctype} ${op.name}${op.set ? ` ${JSON.stringify(op.set)}` : ''}${op.new_name ? ` → ${op.new_name}` : ''}`);
  assert.deepEqual(ops.sort(), [
    `deactivate ${ELIGIBLE} E1`,
    `rename ${TEMPLATE} ILL-RA01-SW → zzz_ILL-RA01-SW`,
    `rename ${TEMPLATE} ILL-RA02-SW → zzz_ILL-RA02-SW`,
    `update ${PRODUCT} ra01 {"webflow_status":"Discontinued","is_active":0}`,
    `update ${TEMPLATE} ILL-RA01-SW {"product_status":"Discontinued"}`,
  ].sort());
  assert.deepEqual(retireAction(PRODUCT, schema, { webflow_status: 'Archived' }).edits, [], 'an archived product keeps its status');
});

test('change status offers the lifecycle fields and leaves out moves that need a product or an approval', () => {
  assert.deepEqual(lifecycleFields(TEMPLATE, schema).map(field => field.key), ['product_status'], 'Is Active follows Product Status');
  assert.deepEqual(lifecycleFields(PRODUCT, schema).map(field => field.key), ['webflow_status', 'is_active']);
  assert.equal(transitionProblem('webflow_status', 'Published', 'Discontinued', {}), '');
  let state = loaded(emptyState(), TEMPLATE, [['A', { template_code: 'A', product_status: 'Active', webflow_product: 'a' }], ['B', { template_code: 'B', product_status: 'Active' }],
    ['C', { template_code: 'C', product_status: 'Active + Live', webflow_product: 'c' }]]);
  const entries = state.records;
  const live = statusEdits(TEMPLATE, entries, 'product_status', 'Active + Live', schema);
  assert.deepEqual(live.edits.map(edit => edit.key), [entries[0].key]);
  assert.deepEqual(live.skipped.map(item => item.reason), ['link a Webflow Product first']);
  assert.equal(live.same, 1);
  state = loaded(emptyState(), PRODUCT, [['p1', { product_slug: 'p1', webflow_status: 'Archived', is_active: 0 }], ['p2', { product_slug: 'p2', webflow_status: 'Published', is_active: 1 }]]);
  const products = state.records;
  const archive = statusEdits(PRODUCT, products, 'webflow_status', 'Discontinued', schema);
  assert.deepEqual(archive.skipped.map(item => item.reason), ['bringing an archived product back needs an approval: use the product form']);
  const inactive = statusEdits(PRODUCT, products, 'is_active', 'Inactive', schema);
  assert.deepEqual([inactive.deactivate, inactive.same], [[products[1].key], 1]);
  const active = statusEdits(PRODUCT, products, 'is_active', 'Active', schema);
  assert.deepEqual(active.edits, [{ key: products[0].key, field: 'is_active', value: 1 }]);
});
