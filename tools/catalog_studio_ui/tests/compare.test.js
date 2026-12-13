// Speed PDR S5: grid sort and group (D1), outbound links (D3), compare and make like (CM1, CM2),
// sibling hints (CM3).
import test from 'node:test';
import assert from 'node:assert/strict';
import { compareRecords, groupRuns, makeLike, outboundLinks, siblingHints, sortOrder } from '../src/compare-model.js';

const TEMPLATE = 'ilL-Fixture-Template';
const schema = { doctypes: {
  [TEMPLATE]: { autoname: 'field:template_code', istable: 0, fields: [
    { fieldname: 'template_code', label: 'Template Code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'series', label: 'Series', fieldtype: 'Link', options: 'ilL-Attribute-Series' },
    { fieldname: 'default_profile_family', label: 'Profile Family', fieldtype: 'Data' },
    { fieldname: 'base_price_msrp', label: 'Base Price', fieldtype: 'Currency' },
    { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check' },
    { fieldname: 'computed', label: 'Computed', fieldtype: 'Data', read_only: 1 },
    { fieldname: 'details', label: 'Details', fieldtype: 'Section Break' },
    { fieldname: 'allowed_options', label: 'Allowed Options', fieldtype: 'Table', options: 'ilL-Child-Template-Allowed-Option' },
    { fieldname: 'webflow_product', label: 'Webflow Product', fieldtype: 'Link', options: 'ilL-Webflow-Product' },
  ] },
  'ilL-Child-Template-Allowed-Option': { istable: 1, fields: [
    { fieldname: 'option_type', label: 'Option Type', fieldtype: 'Select', options: 'Finish\nMounting' },
    { fieldname: 'finish', label: 'Finish', fieldtype: 'Link', options: 'ilL-Attribute-Finish' },
    { fieldname: 'is_default', label: 'Default', fieldtype: 'Check' },
  ] },
} };
const entry = (key, values, kind = 'existing') => ({ key, kind, name: kind === 'existing' ? values.template_code : undefined, values });
const rows = [
  entry('a', { template_code: 'ILL-RA01-SW', series: 'RA', base_price_msrp: 120, is_active: 1, allowed_options: [{ name: 'x1', idx: 1, option_type: 'Finish', finish: 'BK' }] }),
  entry('b', { template_code: 'ILL-RA02-SW', series: 'RA', base_price_msrp: 90, is_active: 1, allowed_options: [{ name: 'y1', idx: 1, option_type: 'Finish', finish: 'BK' }] }),
  entry('c', { template_code: 'ILL-RA10-SW', series: 'RB', base_price_msrp: 100, is_active: 0, allowed_options: [] }),
  entry('d', { template_code: 'ILL-RA03-SW', series: '', is_active: 1 }),
];
const valueOf = (i, key) => rows[i].values[key];

test('sort orders numbers as numbers and text naturally, with empty values last both ways', () => {
  const all = [0, 1, 2, 3];
  assert.deepEqual(sortOrder(all, valueOf, { key: 'base_price_msrp', dir: 'asc' }), [1, 2, 0, 3]);
  assert.deepEqual(sortOrder(all, valueOf, { key: 'base_price_msrp', dir: 'desc' }), [0, 2, 1, 3]);
  assert.deepEqual(sortOrder(all, valueOf, { key: 'template_code', dir: 'asc' }), [0, 1, 3, 2], 'RA03 before RA10');
  assert.deepEqual(sortOrder(all, valueOf, null), all, 'no sort keeps the order');
  assert.deepEqual(sortOrder(all, valueOf, { key: 'allowed_options', dir: 'desc' }), [0, 1, 2, 3], 'tables sort by row count');
});

test('group by keeps each group together, sorted inside by the sort', () => {
  const all = [0, 1, 2, 3];
  const order = sortOrder(all, valueOf, { key: 'base_price_msrp', dir: 'asc' }, 'series');
  assert.deepEqual(order, [1, 0, 2, 3]);
  assert.deepEqual(groupRuns(order, valueOf, 'series'), [{ at: 0, label: 'RA', count: 2 }, { at: 2, label: 'RB', count: 1 }, { at: 3, label: '(empty)', count: 1 }]);
  assert.deepEqual(groupRuns(order, valueOf, ''), []);
});

test('outbound links gather Link fields on the record and in its tables, by DocType', () => {
  const links = outboundLinks(TEMPLATE, rows, schema);
  assert.deepEqual(links.find(item => item.doctype === 'ilL-Attribute-Series'), { doctype: 'ilL-Attribute-Series', label: 'Series', names: ['RA', 'RB'] });
  assert.deepEqual(links.find(item => item.doctype === 'ilL-Attribute-Finish'), { doctype: 'ilL-Attribute-Finish', label: 'Allowed Options / Finish', names: ['BK'] });
  assert.equal(links.some(item => item.doctype === 'ilL-Webflow-Product'), false, 'empty links are left out');
});

test('compare marks differing fields and compares tables without row names', () => {
  const result = compareRecords(TEMPLATE, rows.slice(0, 2), schema);
  const by = Object.fromEntries(result.map(row => [row.key, row]));
  assert.equal(by.allowed_options.differs, false, 'the same rows under different names are the same');
  assert.equal(by.base_price_msrp.differs, true);
  assert.equal(by.series.differs, false);
  assert.equal(by.template_code.copyable, false, 'the naming field is not copied');
  assert.equal(by.computed.copyable, false, 'read-only fields are not copied');
  assert.equal(by.details, undefined, 'layout fields are left out');
  assert.deepEqual(by.allowed_options.values[0], [{ option_type: 'Finish', finish: 'BK' }]);
});

test('make like copies the ticked fields from the source and skips values already equal', () => {
  const { edits, changed } = makeLike(TEMPLATE, rows.slice(0, 3), 'a', ['base_price_msrp', 'allowed_options', 'series', 'template_code'], schema);
  assert.equal(changed, 2);
  assert.deepEqual(edits.map(edit => `${edit.key}.${edit.field}`), ['b.base_price_msrp', 'c.series', 'c.base_price_msrp', 'c.allowed_options']);
  assert.deepEqual(edits.at(-1).value, [{ option_type: 'Finish', finish: 'BK' }], 'copied rows are new rows');
  assert.equal(rows[0].values.allowed_options[0].name, 'x1', 'the source is not changed');
  assert.deepEqual(makeLike(TEMPLATE, rows, 'zzz', ['series'], schema), { edits: [], changed: 0 });
});

test('sibling hints name the sibling with the most rows when most siblings have rows', () => {
  const siblings = rows.slice(0, 2).map(item => ({ name: item.name, values: item.values }));
  siblings[1].values = { ...siblings[1].values, allowed_options: [{ option_type: 'Finish', finish: 'BK' }, { option_type: 'Finish', finish: 'WH' }] };
  const hints = siblingHints(TEMPLATE, rows[2].values, siblings, schema);
  assert.deepEqual(hints, [{ table: 'allowed_options', label: 'Allowed Options', from: 'ILL-RA02-SW', rows: 2, of: 2, having: 2 }]);
  assert.deepEqual(siblingHints(TEMPLATE, rows[0].values, siblings, schema), [], 'a record with rows gets no hint');
  assert.deepEqual(siblingHints(TEMPLATE, rows[2].values, [], schema), []);
  const few = [...siblings, { name: 'X', values: {} }, { name: 'Y', values: {} }, { name: 'Z', values: {} }];
  assert.deepEqual(siblingHints(TEMPLATE, rows[2].values, few, schema), [], 'no hint when most siblings are empty too');
});
