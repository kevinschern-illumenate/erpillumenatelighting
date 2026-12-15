import test from 'node:test';
import assert from 'node:assert/strict';
import { CORE_SCHEMA, dump, load } from 'js-yaml';

const parse = text => load(text, { schema: CORE_SCHEMA });
const stringify = value => dump(value, { schema: CORE_SCHEMA, noRefs: true });
import * as cs from '../src/changeset-model.js';
import { applyReplace, findReplace, renameConflicts, renameRecords, textReplacer } from '../src/rename-model.js';
import { allowedOptions, cleanRecipe, expandPattern, generateRows, presetsFor, recipeErrors, wanted } from '../src/generator-model.js';
import { cleanRows, rowProblems, rowsFromText } from '../src/media-model.js';
import * as files from '../src/file-model.js';

const TEMPLATE = 'ilL-Fixture-Template';
const schema = {
  doctypes: {
    Item: { autoname: 'field:item_code', istable: 0, fields: [
      { fieldname: 'item_code', label: 'Item Code', fieldtype: 'Data', reqd: 1 },
      { fieldname: 'item_name', label: 'Item Name', fieldtype: 'Data' },
      { fieldname: 'is_stock_item', label: 'Is Stock Item', fieldtype: 'Check', default: '1' },
    ] },
    'ilL-Spec-Profile': { autoname: 'field:item', istable: 0, fields: [
      { fieldname: 'item', label: 'Item', fieldtype: 'Link', options: 'Item', reqd: 1 },
      { fieldname: 'family', label: 'Family', fieldtype: 'Data' },
    ] },
    [TEMPLATE]: { autoname: 'field:template_code', istable: 0, fields: [
      { fieldname: 'template_code', label: 'Template Code', fieldtype: 'Data', reqd: 1 },
      { fieldname: 'template_name', label: 'Template Name', fieldtype: 'Data' },
      { fieldname: 'default_profile_family', label: 'Family', fieldtype: 'Data' },
      { fieldname: 'profile', label: 'Profile', fieldtype: 'Link', options: 'ilL-Spec-Profile' },
      { fieldname: 'allowed_options', label: 'Allowed Options', fieldtype: 'Table', options: 'ilL-Child-Template-Allowed-Option' },
    ] },
    'ilL-Child-Template-Allowed-Option': { istable: 1, fields: [
      { fieldname: 'option_type', fieldtype: 'Select' },
      { fieldname: 'finish', fieldtype: 'Link', options: 'ilL-Attribute-Finish' },
      { fieldname: 'is_active', fieldtype: 'Check' },
    ] },
    'ilL-Attribute-Finish': { autoname: 'field:finish_name', istable: 0, fields: [
      { fieldname: 'finish_name', fieldtype: 'Data' }, { fieldname: 'code', fieldtype: 'Data' },
    ] },
    'ilL-Rel-Map': { autoname: 'format:{fixture_template}-{finish}', istable: 0, fields: [
      { fieldname: 'fixture_template', fieldtype: 'Link', options: TEMPLATE },
      { fieldname: 'finish', fieldtype: 'Link', options: 'ilL-Attribute-Finish' },
    ] },
    'ilL-Rel-Uses-Map': { autoname: 'hash', istable: 0, fields: [
      { fieldname: 'map', fieldtype: 'Link', options: 'ilL-Rel-Map' },
    ] },
  },
};

function workspace() {
  let state = cs.emptyState();
  ({ state } = cs.addNew(state, TEMPLATE, schema, { template_code: 'CA01', template_name: 'CA01 Channel', default_profile_family: 'CA01', profile: 'CH-CA01',
    allowed_options: [{ option_type: 'Finish', finish: 'Black', is_active: 1 }, { option_type: 'Finish', finish: 'White', is_active: 1 }, { option_type: 'Finish', finish: 'Silver', is_active: 0 }] }));
  ({ state } = cs.addNew(state, 'ilL-Spec-Profile', schema, { item: 'CH-CA01', family: 'CA01' }));
  ({ state } = cs.addNew(state, 'ilL-Rel-Map', schema, { fixture_template: 'CA01', finish: 'Black' }));
  ({ state } = cs.addNew(state, 'ilL-Rel-Uses-Map', schema, { map: 'CA01-Black' }));
  ({ state } = cs.addExisting(state, 'Item', [{ name: 'CH-CA01-OLD', modified: 'x', record: { item_code: 'CH-CA01-OLD', item_name: 'Old CA01 part' } }]));
  return state;
}

test('rename: a new record keeps its links, and format-named records follow', () => {
  const { state, renamed } = renameRecords(workspace(), schema, [{ doctype: TEMPLATE, from: 'CA01', to: 'CA02' }]);
  const byType = doctype => state.records.find(entry => entry.doctype === doctype).values;
  assert.equal(byType(TEMPLATE).template_code, 'CA02');
  assert.equal(byType('ilL-Rel-Map').fixture_template, 'CA02');
  // The map's name was CA01-Black, now CA02-Black; the record linking it follows.
  assert.equal(byType('ilL-Rel-Uses-Map').map, 'CA02-Black');
  assert.ok(renamed.some(item => item.doctype === 'ilL-Rel-Map' && item.from === 'CA01-Black' && item.to === 'CA02-Black'));
});

test('find & replace: names and text, existing names kept, links follow renames', () => {
  const state = workspace();
  const names = findReplace(state, schema, { find: 'ca01', replace: 'CA02', scope: 'names' });
  assert.deepEqual(names.map(change => change.from).sort(), ['CA01', 'CH-CA01']);
  const text = findReplace(state, schema, { find: 'CA01', replace: 'CA02', scope: 'text', matchCase: true });
  // The profile link and the map's template link follow the renames, so they are not listed as values.
  assert.ok(!text.some(change => change.kind === 'value' && change.path === 'profile'));
  assert.ok(text.some(change => change.kind === 'value' && change.path === 'template_name' && change.to === 'CA02 Channel'));
  assert.ok(!text.some(change => change.record === 'CH-CA01-OLD' && change.path === 'item_code'), 'existing names are not renamed');
  assert.ok(text.some(change => change.record === 'CH-CA01-OLD' && change.path === 'item_name'));
  const { state: next } = applyReplace(state, schema, text);
  const template = next.records.find(entry => entry.doctype === TEMPLATE).values;
  assert.equal(template.template_code, 'CA02');
  assert.equal(template.profile, 'CH-CA02');
  assert.equal(template.template_name, 'CA02 Channel');
  assert.throws(() => textReplacer({ find: 'x*', regex: true }), /empty/);
  assert.equal(textReplacer({ find: 'CA(\\d+)', replace: 'CB$1', regex: true })('CA01'), 'CB01');
  assert.equal(textReplacer({ find: 'CA', wholeValue: true })('CA01'), null);
});

test('rename conflicts: empty, duplicate and taken names', () => {
  const state = workspace();
  const conflicts = renameConflicts(state, schema, [
    { doctype: TEMPLATE, from: 'CA01', to: '' },
    { doctype: 'Item', from: 'X', to: 'CH-CA01-OLD' },
    { doctype: 'ilL-Spec-Profile', from: 'CH-CA01', to: 'P' },
    { doctype: 'ilL-Spec-Profile', from: 'Y', to: 'P' },
  ]);
  assert.match(conflicts.get(0), /empty/);
  assert.match(conflicts.get(1), /already/);
  assert.ok(!conflicts.has(2));
  assert.match(conflicts.get(3), /Another change/);
});

test('generate rows: patterns, record lookups, statuses and wanted records', () => {
  const finishes = { Black: { finish_name: 'Black', code: 'BK' }, White: { finish_name: 'White', code: 'WH' } };
  const templates = { CA01: { template_code: 'CA01', default_profile_family: 'CA01', template_name: 'CA01 Channel' } };
  const lookup = (doctype, name) => (doctype === 'ilL-Attribute-Finish' ? finishes[name] : doctype === TEMPLATE ? templates[name] : undefined);
  const recipe = { doctype: 'Item', axes: [{ token: 'template', doctype: TEMPLATE, values: ['CA01'] }, { token: 'finish', doctype: 'ilL-Attribute-Finish', values: ['Black', 'White', 'Gold'] }],
    fields: { item_code: 'CH-{template.default_profile_family}-{finish.code}', item_name: '{template.template_name}, {finish}', is_stock_item: 'no' } };
  assert.deepEqual(recipeErrors(recipe), []);
  assert.deepEqual(wanted(recipe, { lookup, schema }), [{ doctype: 'ilL-Attribute-Finish', name: 'Gold' }]);
  const rows = generateRows(recipe, { lookup, present: new Set(['CH-CA01-WH']), schema });
  assert.deepEqual(rows.map(row => row.status), ['new', 'present', 'new']);
  assert.deepEqual(rows[0].values, { item_code: 'CH-CA01-BK', item_name: 'CA01 Channel, Black', is_stock_item: 0 });
  assert.deepEqual(rows[2].missing, ['finish.code']);
  assert.equal(rows[2].name, 'CH-CA01-');
  assert.deepEqual(expandPattern('{nope}-{finish}', { finish: { value: 'Black' } }, { lookup, schema }).unknown, ['nope']);
  assert.match(recipeErrors({ axes: [{ token: '1x', values: [] }, { token: 'a', values: [] }, { token: 'a', values: [] }] }).join('|'), /letters.*\|Two axes/);
  const repeat = generateRows({ doctype: 'Item', axes: [{ token: 'v', values: ['a', 'b'] }], fields: { item_code: 'SAME' } }, { lookup, schema });
  assert.deepEqual(repeat.map(row => row.status), ['new', 'repeat']);
  assert.deepEqual(cleanRecipe({ doctype: 'Item', axes: [{ token: 'v', doctype: '', values: ['a'] }], fields: { item_code: 'X', item_name: ' ' } }),
    { doctype: 'Item', axes: [{ token: 'v', values: ['a'] }], fields: { item_code: 'X' } });
});

test('generate rows: presets read the workspace templates and their active allowed options', () => {
  const state = workspace();
  assert.deepEqual(allowedOptions(state.records, schema, TEMPLATE, 'Finish'), ['Black', 'White']);
  const presets = presetsFor('Item', state.records, schema);
  const profile = presets.find(preset => preset.id === 'profile-items');
  assert.deepEqual(profile.recipe.axes.map(axis => axis.values), [['CA01'], ['Black', 'White']]);
});

test('media rows: pasted text with or without a header, problems and cleaning', () => {
  const plain = rowsFromText('ca01-channel\thero\t/files/a.png\tFront view\n\n');
  assert.deepEqual(plain, [{ product_slug: 'ca01-channel', role: 'hero', file_url_or_zip_path: '/files/a.png', alt_text: 'Front view' }]);
  const headed = rowsFromText('role\tproduct_slug\tfile_url_or_zip_path\ngallery\tca01\timages/1.jpg');
  assert.deepEqual(headed, [{ role: 'gallery', product_slug: 'ca01', file_url_or_zip_path: 'images/1.jpg' }]);
  const problems = rowProblems([{ product_slug: 'x', role: 'Series Family', file_url_or_zip_path: 'a' }, { role: 'cover' }]);
  assert.ok(!problems.has(0));
  assert.equal(problems.get(1).length, 3);
  assert.deepEqual(cleanRows([{ product_slug: ' a ', role: 'hero', alt_text: '' }, { role: 'gallery' }]), [{ product_slug: 'a', role: 'hero' }]);
});

test('files: a changeset round-trips through YAML; catalogs import as creates', () => {
  const ops = [{ id: 'r9', op: 'create', doctype: 'Item', values: { item_code: 'A', valid_from: '2026-01-02', code: '0123' } }, { id: 'r3', op: 'update', doctype: 'Item', name: 'B', set: { item_name: 'b' }, base: { item_name: null } }];
  const text = stringify(files.exportDoc({ title: 'T', ops, media: { rows: [{ product_slug: 'a', role: 'hero', file_url_or_zip_path: '/files/a.png' }] } }));
  const back = files.importDoc(parse(text), doctype => doctype !== 'Secret');
  assert.equal(back.kind, 'studio');
  assert.deepEqual(back.ops.map(op => op.id), ['r1', 'r2']);
  assert.equal(back.ops[1].name, 'B');
  assert.deepEqual(back.ops[0].values, { item_code: 'A', valid_from: '2026-01-02', code: '0123' }, 'dates and codes stay text');
  assert.equal(back.media.rows.length, 1);
  const catalog = files.importDoc({ series_name: 'CA', records: { Item: [{ item_code: 'X' }, 'junk'], Secret: [{ a: 1 }] } }, doctype => doctype !== 'Secret');
  assert.equal(catalog.kind, 'catalog');
  assert.deepEqual(catalog.ops, [{ id: 'r1', op: 'create', doctype: 'Item', values: { item_code: 'X' } }]);
  assert.equal(catalog.skipped.length, 1);
  assert.throws(() => files.importDoc({ studio: 99, ops: [] }), /newer/);
  assert.throws(() => files.importDoc([]), /not a changeset/);
  assert.equal(files.fileName('CA03 kit + tape fixes!'), 'ca03-kit-tape-fixes.yaml');
});

test('files: the old builder drafts, starters and row recipes are found once', () => {
  const store = new Map();
  const storage = { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
  assert.equal(files.hasOldWork(storage), false);
  store.set(files.OLD_DRAFTS, JSON.stringify({ active: 'linear', drafts: {
    linear: { series_name: 'CA01', records: { Item: [{ item_code: 'A' }] }, builder: { recipes: [{ name: 'Profiles', doctype: 'Item', axes: [], fields: {} }, { bad: 1 }] } },
    empty: { records: {} },
  } }));
  store.set(files.OLD_STARTERS, JSON.stringify([{ label: 'Mine', productType: 'linear', code: 'CA01', series: 'CA', catalog: { records: { Item: [{}, {}] } } }, { label: 1 }]));
  const work = files.oldWork(storage);
  assert.deepEqual(work.drafts.map(draft => [draft.id, draft.count]), [['draft:linear', 1]]);
  assert.equal(work.starters.length, 1);
  assert.equal(work.starters[0].count, 2);
  assert.equal(work.recipes.length, 1);
  assert.equal(files.starterRecipe(work.starters[0]).kind, 'Records');
  assert.deepEqual(files.rowsRecipe(work.recipes[0]).body, { doctype: 'Item', axes: [], fields: {} });
  assert.equal(files.hasOldWork(storage), true);
  files.markImported(storage);
  assert.equal(files.hasOldWork(storage), false);
});
