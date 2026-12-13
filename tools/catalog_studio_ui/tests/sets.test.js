import test from 'node:test';
import assert from 'node:assert/strict';
import { closestSets, defaultKeys, driftText, familyOf, familySegment, planSet, setDrift, setFromRecords, setFromTable, setKeys, usesFamily } from '../src/set-model.js';

const driverList = { shape: 'records', doctype: 'Elig', bind: 'fixture_template', type_field: 'template_type', for: 'Tpl', keys: ['driver_spec'],
  rows: [{ driver_spec: 'PS-30', is_allowed: 1 }, { driver_spec: 'PS-60', is_allowed: 1 }] };
const endcaps = { shape: 'records', doctype: 'Endcap', bind: 'fixture_template', for: 'Tpl', keys: ['endcap_style', 'endcap_color'],
  tokens: { family: { segment: 1 } }, rows: [{ endcap_style: 'Solid', endcap_color: 'BK', endcap_item: 'EC-{family}-BK-NO' }] };

test('a records set creates bound rows and skips the ones a target has', () => {
  const plan = planSet(driverList, [{ key: 'k1', name: 'ILL-A-SW' }, { key: 'k2', name: 'ILL-B-SW' }, { key: 'k3', name: '' }],
    { existing: [{ fixture_template: 'ILL-A-SW', driver_spec: 'PS-30' }] });
  assert.deepEqual(plan.creates, [
    { doctype: 'Elig', values: { driver_spec: 'PS-60', is_allowed: 1, fixture_template: 'ILL-A-SW', template_type: 'Tpl' } },
    { doctype: 'Elig', values: { driver_spec: 'PS-30', is_allowed: 1, fixture_template: 'ILL-B-SW', template_type: 'Tpl' } },
    { doctype: 'Elig', values: { driver_spec: 'PS-60', is_allowed: 1, fixture_template: 'ILL-B-SW', template_type: 'Tpl' } },
  ]);
  assert.equal(plan.skipped, 1);
  assert.deepEqual(plan.unnamed, ['k3']);
});

test('{family} comes from each name, or one code for all', () => {
  assert.equal(familyOf(endcaps, 'ILL-BN01-DW'), 'BN01');
  assert.ok(usesFamily(endcaps));
  assert.ok(!usesFamily(driverList));
  const own = planSet(endcaps, [{ key: 'k', name: 'ILL-BN01-DW' }]);
  assert.equal(own.creates[0].values.endcap_item, 'EC-BN01-BK-NO');
  const given = planSet(endcaps, [{ key: 'k', name: 'ILL-BN01-DW' }], { family: 'RA01' });
  assert.equal(given.creates[0].values.endcap_item, 'EC-RA01-BK-NO');
  const none = planSet(endcaps, [{ key: 'k', name: 'SHORT' }]);
  assert.deepEqual(none.missingFamily, ['SHORT']);
  assert.equal(none.creates.length, 0);
});

test('a table set appends the rows a record does not have', () => {
  const certs = { shape: 'table', doctype: 'Tpl', table: 'certifications', for: 'Tpl', keys: ['certification'], rows: [{ certification: 'Dry' }, { certification: 'Damp' }] };
  const plan = planSet(certs, [{ key: 'k', name: 'T1', rows: [{ name: 'c1', certification: 'Dry' }] }, { key: 'k2', name: 'T2', rows: [{ certification: 'Dry' }, { certification: 'Damp' }] }]);
  assert.deepEqual(plan.edits, [{ key: 'k', field: 'certifications', value: [{ name: 'c1', certification: 'Dry' }, { certification: 'Damp' }] }]);
  assert.equal(plan.skipped, 3);
});

test('keys default to every field the rows use', () => {
  assert.deepEqual(setKeys({ rows: [{ a: 1 }, { b: 2 }] }), ['a', 'b']);
  assert.deepEqual(defaultKeys([{ fieldname: 'fixture_template', fieldtype: 'Dynamic Link', reqd: 1 }, { fieldname: 'driver_spec', fieldtype: 'Link', reqd: 1 }, { fieldname: 'note', fieldtype: 'Data' }], ['fixture_template']), ['driver_spec']);
  assert.deepEqual(defaultKeys([{ fieldname: 'certification', fieldtype: 'Link' }, { fieldname: 'badge', fieldtype: 'Attach Image' }]), ['certification']);
});

test('save as set leaves out the binding and turns the family code into {family}', () => {
  const rows = [{ name: 'X1', fixture_template: 'ILL-BN01-DW', template_type: 'Tpl', endcap_style: 'Solid', endcap_item: 'EC-BN01-BK-NO', power_feed_type: null }];
  const body = setFromRecords({ doctype: 'Endcap', bind: 'fixture_template', type_field: 'template_type' }, { doctype: 'Tpl', name: 'ILL-BN01-DW' }, rows, ['endcap_style']);
  assert.deepEqual(body, { shape: 'records', doctype: 'Endcap', bind: 'fixture_template', type_field: 'template_type', for: 'Tpl', keys: ['endcap_style'],
    rows: [{ endcap_style: 'Solid', endcap_item: 'EC-{family}-BK-NO' }], tokens: { family: { segment: 1 } } });
  assert.equal(familySegment('ILL-BN01-DW', [{ x: 'PS-30W' }]), null);
  assert.deepEqual(setFromTable('Tpl', 'feed_lengths', [{ name: 'f1', parent: 'T', idx: 1, code: '2F', step: 2, label: '' }]),
    { shape: 'table', doctype: 'Tpl', table: 'feed_lengths', for: 'Tpl', keys: [], rows: [{ code: '2F', step: 2 }] });
});

test('bring in line: exact plans take out what the set lacks, and drift says how far off', () => {
  const existing = [
    { name: 'e1', fixture_template: 'ILL-A-SW', driver_spec: 'PS-30', is_active: 1 },
    { name: 'e2', fixture_template: 'ILL-A-SW', driver_spec: 'PS-99', is_active: 1 },
    { name: 'e3', fixture_template: 'ILL-A-SW', driver_spec: 'PS-60', is_active: 0 },
  ];
  const plan = planSet(driverList, [{ key: 'k', name: 'ILL-A-SW' }], { existing, exact: true });
  assert.deepEqual(plan.creates.map(row => row.values.driver_spec), ['PS-60'], 'an inactive row does not count');
  assert.deepEqual(plan.removes, [{ doctype: 'Elig', name: 'e2' }]);
  assert.deepEqual(planSet(driverList, [{ key: 'k', name: 'ILL-A-SW' }], { existing }).removes, [], 'not exact: nothing taken out');
  const drift = setDrift(driverList, 'ILL-A-SW', existing);
  assert.deepEqual([drift.missing.map(row => row.driver_spec), drift.extra.map(row => row.name)], [['PS-60'], ['e2']]);
  assert.equal(driftText(drift), '1 missing, 1 extra');
  assert.equal(driftText(setDrift(driverList, 'X', [{ driver_spec: 'PS-30' }, { driver_spec: 'PS-60' }])), 'matches');
  const certs = { shape: 'table', doctype: 'Tpl', table: 'certifications', keys: ['certification'], rows: [{ certification: 'Dry' }] };
  const table = planSet(certs, [{ key: 'k', name: 'T1', rows: [{ name: 'c1', certification: 'Dry' }, { name: 'c2', certification: 'Wet' }] }], { exact: true });
  assert.deepEqual(table.edits, [{ key: 'k', field: 'certifications', value: [{ name: 'c1', certification: 'Dry' }] }]);
});

test('the drift check shows the closest set for each kind of rows', () => {
  const sets = [
    { name: 'a', label: 'Dim 24V', body: driverList },
    { name: 'b', label: 'Phase', body: { ...driverList, rows: [{ driver_spec: 'PS-30' }] } },
    { name: 'c', label: 'Endcaps', body: endcaps },
    { name: 'd', label: 'Certs', body: { shape: 'table', table: 'certifications', keys: ['certification'], rows: [{ certification: 'Dry' }] } },
  ];
  const rows = { Elig: [{ name: 'e1', driver_spec: 'PS-30' }], Endcap: [], certifications: null };
  const found = closestSets(sets, 'ILL-BN01-SW', body => rows[body.shape === 'table' ? body.table : body.doctype]);
  assert.deepEqual(found.map(item => [item.set.label, driftText(item.drift)]), [['Phase', 'matches'], ['Endcaps', '1 missing']]);
  assert.deepEqual(closestSets([sets[2]], 'SHORT', () => []), [], 'no family code, no drift');
});
