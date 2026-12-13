import test from 'node:test';
import assert from 'node:assert/strict';
import { applyPlan, combinations, fill, initialValues, missingInputs, pickFields, planCounts, planDoctypes, runSteps, stepsProblems } from '../src/steps-model.js';
import { emptyState } from '../src/changeset-model.js';

const schema = { doctypes: {
  Tpl: { autoname: 'field:template_code', fields: [{ fieldname: 'template_code', fieldtype: 'Data' }, { fieldname: 'template_name', fieldtype: 'Data' }, { fieldname: 'price', fieldtype: 'Currency' }, { fieldname: 'is_active', fieldtype: 'Check', default: '1' }] },
  Elig: { autoname: 'format:{fixture_template}-{driver_spec}', fields: [{ fieldname: 'fixture_template', fieldtype: 'Link' }, { fieldname: 'driver_spec', fieldtype: 'Link' }] },
  Profile: { autoname: 'field:family', fields: [{ fieldname: 'family', fieldtype: 'Data' }, { fieldname: 'series', fieldtype: 'Data' }] },
} };
const db = {
  Profile: { RA01: { family: 'RA01', series: 'Radiant' } },
  Tpl: { 'ILL-RA01-SW': { template_code: 'ILL-RA01-SW', template_name: 'Old', allowed_options: [{ name: 'a1', option_type: 'Finish', finish: 'BK' }], is_active: 1 },
    'ILL-RA01-DW': { template_code: 'ILL-RA01-DW', is_active: 1 } },
  Elig: { 'ILL-RA01-SW-PS-30': { fixture_template: 'ILL-RA01-SW', driver_spec: 'PS-30' } },
};
const sets = { 'Universal Dimming': { shape: 'records', doctype: 'Elig', bind: 'fixture_template', for: 'Tpl', keys: ['driver_spec'], rows: [{ driver_spec: 'PS-30' }, { driver_spec: 'PS-60' }] } };
const io = {
  schema,
  entries: [],
  load: async (doctype, names) => names.map(name => (db[doctype]?.[name] ? { name, modified: 'm', record: structuredClone(db[doctype][name]) } : { name, error: 'not found' })),
  loadWhere: async (doctype, filters) => Object.entries(db[doctype] || {}).filter(([, record]) => filters.every(([field, op, value]) => (op === 'like' ? String(record[field]).startsWith(String(value).replace(/%$/, '')) : record[field] === value)))
    .map(([name, record]) => ({ name, modified: 'm', record: structuredClone(record) })),
  relatedRows: async (doctype, field, names) => Object.values(db[doctype] || {}).filter(row => names.includes(row[field])),
  findSet: async name => sets[name] || null,
};

const packages = {
  schema_version: 3,
  inputs: {
    family: { type: 'pick', doctype: 'Profile', label: 'Profile family' },
    packages: { type: 'choice', many: true, options: [{ value: 'SW', label: 'Static White' }, { value: 'TW', label: 'Tunable White' }], default: ['SW', 'TW'] },
    price: { type: 'number', label: 'MSRP per ft' },
    drivers: { type: 'set', default: 'Universal Dimming' },
    website: { type: 'yes_no', default: false },
  },
  steps: [
    { create: { doctype: 'Tpl', for_each: 'packages', values: { template_code: 'ILL-{family}-{packages}', template_name: '{family.series} {packages.label}', price: '{price}' } } },
    { apply_set: { set: '{drivers}', to: 'created.Tpl' } },
    { create: { doctype: 'Webflow', values: { name: '{family}' } }, when: 'website' },
  ],
  after: ['Generate Spec'],
};

test('patterns keep types when whole and join lists inside text', () => {
  const scope = { n: 4, list: ['A', 'B'], pick: { name: 'RA01', series: 'Radiant' } };
  assert.equal(fill('{n}', scope), 4);
  assert.deepEqual(fill('{list}', scope), ['A', 'B']);
  assert.equal(fill('x-{list}-{n}', scope), 'x-A, B-4');
  assert.equal(fill('{pick}/{pick.series}', scope), 'RA01/Radiant');
  assert.equal(fill('{unknown}', scope), '{unknown}');
  assert.deepEqual(fill({ a: ['{n}'] }, scope), { a: [4] });
  assert.deepEqual(combinations(['a', 'b'], { a: [1, 2], b: 'x' }), [{ a: 1, b: 'x' }, { a: 2, b: 'x' }]);
});

test('inputs start from defaults and the site, and report what is missing', () => {
  const values = initialValues(packages.inputs, { price: 12.5 });
  assert.deepEqual(values, { family: '', packages: ['SW', 'TW'], price: 12.5, drivers: 'Universal Dimming', website: false });
  assert.deepEqual(missingInputs(packages.inputs, values), ['Profile family']);
  assert.deepEqual(pickFields(packages), { family: ['series'] });
  assert.deepEqual(planDoctypes(packages), ['Tpl', 'Webflow']);
  assert.deepEqual(stepsProblems(packages), []);
  assert.deepEqual(stepsProblems({ inputs: { x: { type: 'nope' } }, steps: [{ create: {}, open: {} }] }), [
    'Input x: type is one of text, number, pick, choice, set, yes_no', 'Step 1: one of create, open, find, set, add_rows, apply_set, copy_table, deactivate']);
});

test('a create over a choice list, then a set applied to what it created', async () => {
  const values = { ...initialValues(packages.inputs), family: 'RA01', price: 30 };
  const plan = await runSteps(packages, values, io);
  // ILL-RA01-SW is already on the site: it is left as it is.
  assert.deepEqual(plan.creates.slice(0, 1), [
    { doctype: 'Tpl', values: { template_code: 'ILL-RA01-TW', template_name: 'Radiant Tunable White', price: 30 } },
  ]);
  assert.ok(plan.notes.includes('Step 1 (create): 1 Tpl record already there, skipped'));
  assert.equal(plan.creates.filter(row => row.doctype === 'Elig').length, 2);
  assert.ok(!plan.creates.some(row => row.doctype === 'Webflow'), 'the when: website step was skipped');
  assert.equal(planCounts(plan).sentence, 'creates 1 Tpl, 2 Elig');
  const fresh = await runSteps(packages, { ...values, family: 'RA01' }, { ...io, load: async (doctype, names) => (doctype === 'Tpl' ? names.map(name => ({ name, error: 'not found' })) : io.load(doctype, names)) });
  assert.equal(planCounts(fresh).sentence, 'creates 2 Tpl, 4 Elig');
});

test('open, set, copy a table, apply a set and deactivate on existing records', async () => {
  const body = { inputs: { family: { type: 'text' } }, steps: [
    { open: { doctype: 'Tpl', filters: [['template_code', 'like', 'ILL-{family}-%']], as: 'family' } },
    { set: { to: 'family', values: { template_name: '{family} {record.template_code}' } } },
    { copy_table: { from: { doctype: 'Tpl', name: 'ILL-{family}-SW' }, table: 'allowed_options', to: 'opened.Tpl', mode: 'append' } },
    { apply_set: { set: 'Universal Dimming', to: 'family' } },
    { deactivate: { to: 'opened.Tpl' } },
    { apply_set: { set: 'Missing set', to: 'family' } },
  ] };
  const plan = await runSteps(body, { family: 'RA01' }, io);
  assert.deepEqual(plan.opened.Tpl.map(row => row.name), ['ILL-RA01-SW', 'ILL-RA01-DW']);
  const names = plan.edits.filter(item => item.field === 'template_name').map(item => item.value);
  assert.deepEqual(names, ['RA01 ILL-RA01-SW', 'RA01 ILL-RA01-DW']);
  const dw = plan.edits.find(item => item.name === 'ILL-RA01-DW' && item.field === 'allowed_options');
  assert.deepEqual(dw.value, [{ option_type: 'Finish', finish: 'BK' }]);
  assert.ok(!plan.edits.some(item => item.name === 'ILL-RA01-SW' && item.field === 'allowed_options'), 'SW already has the rows');
  assert.deepEqual(plan.creates.map(row => `${row.values.fixture_template} ${row.values.driver_spec}`), ['ILL-RA01-SW PS-60', 'ILL-RA01-DW PS-30', 'ILL-RA01-DW PS-60']);
  assert.equal(plan.deactivate.length, 2);
  assert.ok(plan.notes.some(note => /1 row already there/.test(note)));
  assert.ok(plan.notes.some(note => /no set named Missing set/.test(note)));
  assert.equal(planCounts(plan).sentence, 'creates 3 Elig; changes 2 Tpl; deactivates 2 Tpl');

  const state = applyPlan(emptyState(), schema, plan);
  const sw = state.records.find(entry => entry.name === 'ILL-RA01-SW');
  assert.equal(sw.values.template_name, 'RA01 ILL-RA01-SW');
  assert.equal(sw.base.template_name, 'Old', 'the loaded record is the base');
  assert.ok(sw.deactivate);
  assert.equal(state.records.filter(entry => entry.kind === 'new').length, 3);
});

test('pipes take an argument, |fill re-fills an input, and many text inputs are lists', async () => {
  const scope = { price: 10, by: 5, kelvin: 2700, code: 'RA{n}', n: '01' };
  assert.equal(fill('{price|percent:10}', scope), 11);
  assert.equal(fill('{price|percent:by}', scope), 10.5);
  assert.equal(fill('{price|percent:-12.5}', scope), 8.75);
  assert.equal(fill('{kelvin|times:0.01}K', scope), '27K');
  assert.equal(fill('{code|fill}', scope), 'RA01');
  const body = { schema_version: 3, inputs: { codes: { type: 'text', many: true, label: 'Codes' } },
    steps: [{ create: { doctype: 'Profile', for_each: 'codes', values: { family: '{codes}', series: 'S' } } }] };
  assert.deepEqual(missingInputs(body.inputs, { codes: ['', ' '] }), ['Codes']);
  const plan = await runSteps(body, { codes: [' ZZ1 ', '', 'ZZ2'] }, io);
  assert.deepEqual(plan.creates.map(row => row.values.family), ['ZZ1', 'ZZ2']);
});
