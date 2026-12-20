// The recipe library (speed PDR S4): every built-in Steps recipe runs with its example inputs against
// a site built from the starter catalogs (records copied from production), and the changeset it
// makes passes the tier-1 checks with zero findings.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { applyPlan, initialValues, missingInputs, planCounts, runSteps } from '../src/steps-model.js';
import { emptyState } from '../src/changeset-model.js';
import { localFindings } from '../src/checks.js';
import { identity } from '../src/schema-model.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const builtin = join(root, 'illumenate_lighting', 'illumenate_lighting', 'catalog_studio', 'builtin');
const library = JSON.parse(readFileSync(join(builtin, 'library.json'), 'utf8'));
const starters = JSON.parse(readFileSync(join(builtin, 'starters.json'), 'utf8'));
// The authoring schema from the DocType JSON files, as the server builds it offline.
const schema = JSON.parse(execFileSync(process.env.PYTHON || 'python3', ['-B', '-c',
  'import json; from illumenate_lighting.illumenate_lighting.catalog_authoring.schema import build_schema; print(json.dumps(build_schema()))'],
{ cwd: root, maxBuffer: 64 * 1024 * 1024 }).toString());

// The site: every starter's records, and the attributes and tape offerings they link to.
const db = {};
const put = (doctype, values, name = identity(doctype, values, schema) || values.name) => { (db[doctype] ||= {})[name] = { ...values }; };
for (const starter of starters) for (const [doctype, rows] of Object.entries(starter.catalog.records)) for (const row of rows) put(doctype, doctype === 'Item' ? { disabled: 0, ...row } : row);
const attributes = {
  'ilL-Attribute-CCT': [['2700K', '27K', 2700], ['3000K', '30K', 3000], ['5000K', '50K', 5000], ['1800K-4000K', '1840K', 1800], ['2700K-6500K', '2765K', 2700]]
    .map(([cct_name, code, kelvin]) => ({ cct_name, code, kelvin })),
  'ilL-Attribute-Output Level': [100, 150, 250, 300, 500].map(value => ({ output_level_name: `${value} lm/ft`, value, sku_code: String(value) })),
  'ilL-Attribute-Environment Rating': [['Dry', '20'], ['Damp', '54'], ['Wet', '67'], ['Submersible', '68']].map(([label, code]) => ({ label, code })),
  'ilL-Attribute-Finish': [['Black', 'BK'], ['White', 'WH'], ['Anodized Silver', 'SV'], ['Bronze', 'BZ']].map(([finish_name, code]) => ({ finish_name, code })),
  'ilL-Attribute-Lens Appearance': [['Black', 'BK'], ['Clear', 'CL'], ['Frosted', 'FR'], ['White', 'WH'], ['Opal', 'OP']].map(([label, code]) => ({ label, code })),
  'ilL-Attribute-Endcap Style': [['Feed Through', 'HO'], ['Solid', 'NO']].map(([label, code]) => ({ label, code })),
  'ilL-Attribute-Endcap Color': [['BK', 'Black'], ['WH', 'White'], ['GR', 'Grey'], ['BZ', 'Bronze']].map(([code, display_name]) => ({ code, display_name })),
  'ilL-Attribute-Mounting Method': [['Mounting Clip', 'MC'], ['Pivot Clip', 'PV'], ['Magnet', 'MG']].map(([label, code]) => ({ label, code })),
  'ilL-Attribute-Series': [{ series_name: 'Example Series', code: 'DEMO' }],
  'ilL-Attribute-IP Rating': [{ label: 'IP67', code: '67' }],
  'ilL-Attribute-Feed-Direction': [{ direction_name: 'End', code: 'E' }],
  'ilL-Spec-Driver': [{ name: 'PS-UNIV-24V-100W-IP66' }, { name: 'PS-UNIV-24V-150W-IP66' }],
};
for (const [doctype, rows] of Object.entries(attributes)) for (const row of rows) put(doctype, row);
// Two live products of the series, for the website recipes (W2, W3).
for (const [slug, sublabel] of [['demo-surface', 'Surface Flange'], ['demo-recessed', 'Recessed']]) {
  put('ilL-Webflow-Product', { product_slug: slug, product_name: `Example ${sublabel}`, product_type: 'Fixture Template', series: 'Example Series', sublabel, is_active: 1, web_features: [] });
}
for (const pkg of ['SW', 'TW', 'FS']) {
  for (const [cct, code] of [['2700K', '27K'], ['3000K', '30K']]) {
    for (const output of [100, 300]) {
      put('ilL-Rel-Tape Offering', { tape_spec: `LED-HD-${pkg}-20-${code}-${output}-3M-WH`, cct, cri: '90+', sdcm: '3', led_package: 'ilLumenate Static White', output_level: `${output} lm/ft`, is_active: 1 });
    }
  }
}
// A second profile family, RA09, with only a Static White template and its rows.
put('ilL-Spec-Profile', { ...db['ilL-Spec-Profile']['CH-DEMO-SV'], item: 'CH-RA09-SV', family: 'RA09' });
put('ilL-Fixture-Template', { ...db['ilL-Fixture-Template']['ILL-DEMO-SW'], template_code: 'ILL-RA09-SW', default_profile_family: 'RA09', default_profile_spec: 'CH-RA09-SV' });
for (const doctype of ['ilL-Rel-Driver-Eligibility', 'ilL-Rel-Endcap-Map', 'ilL-Rel-Mounting-Accessory-Map']) {
  for (const row of Object.values(db[doctype])) if (row.fixture_template === 'ILL-DEMO-SW') put(doctype, { ...row, fixture_template: 'ILL-RA09-SW' });
}
// A lens of the DEMO family (the starters' lenses carry the sanitized family DEMOXX), for E5.
put('ilL-Spec-Lens', { ...db['ilL-Spec-Lens']['LNS-DEMOXX-WH-CL'], item: 'LNS-DEMO-WH-CL', family: 'DEMO' });
put('Item', { ...db.Item['LNS-DEMOXX-WH-CL'], item_code: 'LNS-DEMO-WH-CL' });
put('ilL-Rel-Driver-Eligibility', { template_type: 'ilL-Fixture-Template', fixture_template: 'ILL-DEMO-SW', driver_spec: 'PS-UNIV-24V-150W-IP66', is_allowed: 1, is_active: 1 });
// Production templates carry a sublabel, which W1 copies to their Webflow Products (I1).
for (const row of Object.values(db['ilL-Fixture-Template'])) row.sublabel ??= 'Surface Flange';

const like = (value, pattern) => new RegExp(`^${String(pattern).replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/%/g, '.*')}$`, 'i').test(String(value ?? ''));
function matches(name, record, [field, op, value]) {
  const actual = field === 'name' ? name : record[field];
  if (op === '=') return String(actual ?? '') === String(value);
  if (op === '!=') return String(actual ?? '') !== String(value);
  if (op === 'in') return value.map(String).includes(String(actual));
  if (op === 'like') return like(actual, value);
  if (op === 'is') return value === 'set' ? Boolean(actual) : !actual;
  throw new Error(`The test site has no operator ${op}`);
}
const reads = [];
const io = {
  schema,
  entries: [],
  load: async (doctype, names) => names.map(name => (db[doctype]?.[name] ? { name, modified: 'm', record: structuredClone(db[doctype][name]) } : { name, error: 'not found' })),
  loadWhere: async (doctype, filters) => {
    reads.push({ doctype, filters });
    for (const row of filters) assert.ok(Array.isArray(row) && row.length === 3 && !JSON.stringify(row).includes('{'), `a filled filter: ${JSON.stringify(row)}`);
    return Object.entries(db[doctype] || {}).filter(([name, record]) => filters.every(row => matches(name, record, row)))
      .map(([name, record]) => ({ name, modified: 'm', record: structuredClone(record) }));
  },
  relatedRows: async (doctype, field, names) => Object.entries(db[doctype] || {}).filter(([, row]) => names.includes(row[field])).map(([name, row]) => ({ name, ...row })),
  findSet: async wanted => (/driver/i.test(wanted)
    ? { shape: 'records', doctype: 'ilL-Rel-Driver-Eligibility', bind: 'fixture_template', type_field: 'template_type', for: 'ilL-Fixture-Template', keys: ['driver_spec'], rows: [{ driver_spec: 'PS-UNIV-24V-100W-IP66', is_active: 1 }] }
    : null),
};

async function run(recipe, overrides = {}) {
  const values = { ...initialValues(recipe.body.inputs), ...recipe.example, ...overrides };
  assert.deepEqual(missingInputs(recipe.body.inputs, values), [], `${recipe.id}: the example fills every required input`);
  const plan = await runSteps(recipe.body, values, io);
  const state = applyPlan(emptyState(), schema, plan);
  return { plan, state };
}

const unresolved = value => JSON.stringify(value).match(/\{[A-Za-z_][\w.|]*\}/);
// What each recipe's example makes, so a change to a recipe shows up here.
const expected = {
  N1: 'creates 9 Item, 2 Spec-Profile, 2 Spec-Lens, 5 Spec-Accessory, 2 Rel-Profile Lens',
  N2: 'creates 2 Fixture-Template, 2 Rel-Driver-Eligibility, 2 Webflow-Product',
  N3: 'creates 1 Extrusion-Kit-Template, 2 Rel-Kit-Profile-Map, 2 Rel-Kit-Lens-Map, 6 Rel-Kit-Endcap-Map, 2 Rel-Kit-Mounting-Map, 1 Webflow-Product',
  N5: 'creates 4 Item, 4 Spec-LED Tape, 4 Rel-Tape Offering, 4 Rel-Leader-Cable-Map, 1 Tape-Neon-Template, 1 Rel-Driver-Eligibility',
  N7: 'creates 4 Item, 4 Spec-LED Tape, 4 Rel-Tape Offering, 4 Rel-Leader-Cable-Map, 1 Tape-Neon-Template, 1 Rel-Driver-Eligibility',
  E1: 'creates 3 Item, 3 Spec-LED Tape, 3 Rel-Tape Offering, 3 Rel-Leader-Cable-Map; changes 1 Tape-Neon-Template',
  E2: 'creates 12 Item, 12 Spec-LED Tape, 12 Rel-Tape Offering, 12 Rel-Leader-Cable-Map; changes 1 Tape-Neon-Template',
  E4: 'creates 1 Item, 1 Spec-Profile, 1 Rel-Profile Lens, 1 Rel-Kit-Profile-Map; changes 4 Fixture-Template, 1 Extrusion-Kit-Template',
  E8: 'creates 10 Item, 3 Spec-Profile, 7 Spec-Accessory, 3 Rel-Profile Lens',
  E9: 'creates 1 Fixture-Template, 5 Rel-Driver-Eligibility, 6 Rel-Endcap-Map, 2 Rel-Mounting-Accessory-Map',
  W1: 'creates 2 Webflow-Product; changes 2 Fixture-Template',
  M1: 'changes 1 Fixture-Template; deactivates 6 Rel-Driver-Eligibility, 6 Rel-Endcap-Map, 2 Rel-Mounting-Accessory-Map, 3 Item',
  M2: 'creates 4 Rel-Driver-Eligibility; deactivates 5 Rel-Driver-Eligibility',
  M6: 'changes 3 Item',
  // Wave 2 (speed PDR S8).
  N4: 'creates 5 Item, 1 Spec-Profile, 1 Spec-Lens, 3 Spec-Accessory, 1 Rel-Profile Lens, 1 Extrusion-Kit-Template, 1 Rel-Kit-Profile-Map, 1 Rel-Kit-Lens-Map, 2 Rel-Kit-Endcap-Map, 1 Rel-Kit-Mounting-Map',
  N6: 'creates 2 Item, 2 Spec-LED Tape, 2 Rel-Tape Offering, 2 Rel-Leader-Cable-Map, 1 Tape-Neon-Template, 1 Rel-Driver-Eligibility',
  N8: 'creates 1 Item, 1 Spec-LED Tape, 1 Rel-Tape Offering, 1 Rel-Leader-Cable-Map, 1 Tape-Neon-Template, 1 Rel-Driver-Eligibility',
  N9: 'creates 3 Item, 3 Spec-Driver, 1 Driver-Template',
  N10: 'creates 1 Item, 1 Spec-Controller, 1 Controller-Template',
  N11: 'creates 2 Item, 2 Spec-LED-Sheet, 1 LED-Sheet-Template',
  // Pre-assembled (vendor) linear fixtures: 2 lengths x 1 output x 2 CCTs x 1 finish.
  N12: 'creates 4 Item, 1 Fixture-Template',
  E3: 'creates 4 Item, 4 Spec-LED Tape, 4 Rel-Tape Offering, 4 Rel-Leader-Cable-Map; changes 1 Tape-Neon-Template',
  E5: 'creates 1 Item, 1 Spec-Lens, 1 Rel-Kit-Lens-Map; changes 3 Rel-Profile Lens, 4 Fixture-Template, 1 Extrusion-Kit-Template',
  E6: 'creates 1 Item, 1 Spec-Accessory, 4 Rel-Mounting-Accessory-Map, 1 Rel-Kit-Mounting-Map; changes 4 Fixture-Template, 1 Extrusion-Kit-Template',
  E7: 'creates 2 Item, 2 Spec-Accessory, 8 Rel-Endcap-Map, 2 Rel-Kit-Endcap-Map',
  W2: 'changes 2 Webflow-Product',
  W3: 'changes 2 Webflow-Product',
  CP1: 'creates 1 Attribute-CCT, 1 Attribute-Output Level, 1 Attribute-Certification',
  CP2: 'creates 1 Item, 1 Spec-Accessory',
  CP3: 'creates 1 Attribute-Series',
  M3: 'changes 5 Fixture-Template',
  M4: 'changes 4 Fixture-Template',
  M5: 'deactivates 9 Rel-Driver-Eligibility',
};

test('the library holds the 32 recipes of waves 1 and 2 and the pre-assembled family', () => {
  assert.equal(library.length, 33);
  assert.deepEqual(library.map(recipe => recipe.id).sort(), Object.keys(expected).sort());
});

for (const recipe of library) {
  test(`${recipe.id} ${recipe.label}: its example passes the tier-1 checks`, async () => {
    const { plan, state } = await run(recipe);
    assert.equal(planCounts(plan).sentence, expected[recipe.id], `${recipe.id} notes: ${plan.notes.join(' | ')}`);
    assert.equal(unresolved(plan.creates), null, `${recipe.id}: every pattern in a new record is filled`);
    assert.equal(unresolved(plan.edits), null, `${recipe.id}: every pattern in a change is filled`);
    const findings = localFindings(state, schema).map(item => ({ ...item, text: `${state.records.find(entry => entry.key === item.key)?.doctype} ${item.field}: ${item.message}` }));
    assert.deepEqual(findings.filter(item => item.level === 'error').map(item => item.text), []);
    // Images are uploaded after the records exist (the recipe's after-steps say so): the only warning allowed.
    assert.deepEqual(findings.filter(item => item.level !== 'error' && !item.text.startsWith('ilL-Extrusion-Kit-Template hero_image:')).map(item => item.text), []);
  });
}

test('N2 names, links and allows the tape offerings of each package', async () => {
  const { plan } = await run(library.find(recipe => recipe.id === 'N2'));
  const templates = plan.creates.filter(row => row.doctype === 'ilL-Fixture-Template');
  assert.deepEqual(templates.map(row => [row.values.template_code, row.values.template_name, row.values.webflow_product]), [
    ['ILL-RA09-TW', 'Radiant [SF] Tunable White', 'ill-ra09-tw'], ['ILL-RA09-FS', 'Radiant [SF] Full Spectrum', 'ill-ra09-fs']]);
  const tw = templates[0].values;
  assert.deepEqual(tw.allowed_tape_offerings.map(row => `${row.tape_offering} ${row.environment_rating}`), [
    'LED-HD-TW-20-27K-300-3M-WH-2700K-300 lm/ft Dry', 'LED-HD-TW-20-30K-300-3M-WH-3000K-300 lm/ft Dry',
    'LED-HD-TW-20-27K-300-3M-WH-2700K-300 lm/ft Damp', 'LED-HD-TW-20-30K-300-3M-WH-3000K-300 lm/ft Damp']);
  assert.ok(tw.allowed_options.length > 5, 'options copied from the similar template');
  assert.ok(!tw.allowed_options.some(row => 'name' in row || 'parent' in row), 'copied rows are new rows');
  assert.equal(tw.price_per_ft_msrp, 28.5);
  const product = plan.creates.find(row => row.doctype === 'ilL-Webflow-Product');
  assert.deepEqual([product.values.product_slug, product.values.webflow_status], ['ill-ra09-tw', 'Webflow Draft']);
  // An empty optional input means "any": no outputs, every offering of the package.
  const all = await run(library.find(recipe => recipe.id === 'N2'), { outputs: [], environments: ['Dry'], website: false });
  assert.equal(all.plan.creates[0].values.allowed_tape_offerings.length, 4);
});

test('E1 copies records to the new CCT with codes and names following', async () => {
  const { plan } = await run(library.find(recipe => recipe.id === 'E1'));
  const specs = plan.creates.filter(row => row.doctype === 'ilL-Spec-LED Tape').map(row => row.values.item);
  assert.ok(specs.length && specs.every(item => /-50K-/.test(item) && !/-27K-/.test(item)), specs.join(', '));
  const offers = plan.creates.filter(row => row.doctype === 'ilL-Rel-Tape Offering');
  assert.ok(offers.every(row => row.values.cct === '5000K' && /-50K-/.test(row.values.tape_spec)));
  const edit = plan.edits.find(item => item.field === 'allowed_options');
  assert.ok(edit.value.some(row => row.option_type === 'CCT' && row.cct === '5000K'));
  const tapes = plan.edits.find(item => item.field === 'allowed_tape_specs').value;
  assert.equal(new Set(tapes.map(row => `${row.tape_spec} ${row.environment_rating}`)).size, tapes.length, 'no row twice');
  // Run again with the records in place: nothing new is offered twice.
  const again = await runSteps(library.find(recipe => recipe.id === 'E1').body, { template: 'cob-demo-sw', like: '2700K', ccts: ['2700K'] }, io);
  assert.equal(again.edits.length, 0, 'the copy onto its own CCT changes nothing');
});

test('M2 skips templates that already allow the new driver', async () => {
  const { plan } = await run(library.find(recipe => recipe.id === 'M2'));
  assert.ok(!plan.creates.some(row => row.values.fixture_template === 'ILL-DEMO-SW'));
  assert.ok(plan.notes.some(note => /already there, skipped/.test(note)));
  const only = await run(library.find(recipe => recipe.id === 'M2'), { templates: ['ILL-DEMO-DW'] });
  assert.equal(planCounts(only.plan).sentence, 'creates 1 Rel-Driver-Eligibility; deactivates 1 Rel-Driver-Eligibility');
});

test('M6 turns Items off and back on with a numeric choice', async () => {
  const off = await run(library.find(recipe => recipe.id === 'M6'));
  assert.ok(off.plan.edits.every(item => item.field === 'disabled' && item.value === 1));
  const on = await run(library.find(recipe => recipe.id === 'M6'), { state: 0 });
  assert.equal(on.plan.edits.length, 0, 'they are on already');
});

const recipeOf = id => library.find(recipe => recipe.id === id);
const editOf = (plan, name, field) => plan.edits.find(row => row.name === name && row.field === field)?.value;

test('M3 raises prices by a percent, read from each template', async () => {
  const before = db['ilL-Fixture-Template']['ILL-DEMO-SW'].price_per_ft_msrp;
  const { plan } = await run(recipeOf('M3'));
  assert.equal(editOf(plan, 'ILL-DEMO-SW', 'price_per_ft_msrp'), Math.round(before * 105) / 100);
  const flat = await run(recipeOf('M3'), { percent: '', msrp: 30, package: '-SW' });
  assert.deepEqual(flat.plan.edits.map(row => [row.name, row.value]).sort(), [['ILL-DEMO-SW', 30], ['ILL-RA09-SW', 30]]);
});

test('W2 fills a short-description pattern per product and adds the features once', async () => {
  const { plan } = await run(recipeOf('W2'));
  assert.equal(editOf(plan, 'demo-recessed', 'short_description'), 'Example Recessed: Recessed linear LED, made to length.');
  assert.deepEqual(editOf(plan, 'demo-surface', 'web_features').map(row => row.title), ['Field cuttable', '5 year warranty']);
});

test('M5 adds what the set lacks and deactivates the rest; M4 fills empty tables only', async () => {
  const { plan } = await run(recipeOf('M5'));
  const kept = Object.entries(db['ilL-Rel-Driver-Eligibility']).filter(([, row]) => row.fixture_template === 'ILL-DEMO-SW' && row.driver_spec === 'PS-UNIV-24V-100W-IP66').map(([name]) => name);
  assert.ok(kept.length && !plan.deactivate.some(row => kept.includes(row.name)), 'the row the set has stays');
  db['ilL-Fixture-Template']['ILL-DEMO-TW'].feed_lengths = [{ length_ft: 99 }];
  db['ilL-Fixture-Template']['ILL-DEMO-SW'].feed_lengths ??= [{ length_ft: 2 }];
  const fill = await run(recipeOf('M4'));
  assert.equal(editOf(fill.plan, 'ILL-DEMO-TW', 'feed_lengths'), undefined, 'a filled table is left alone');
  delete db['ilL-Fixture-Template']['ILL-DEMO-TW'].feed_lengths;
});

test('CP1 makes CCT codes from the kelvin, E3 rewrites the environment code', async () => {
  const cct = (await run(recipeOf('CP1'))).plan.creates.find(row => row.doctype === 'ilL-Attribute-CCT').values;
  assert.deepEqual([cct.cct_name, cct.code, cct.kelvin], ['2400K', '24K', 2400]);
  const e3 = (await run(recipeOf('E3'))).plan;
  assert.ok(e3.creates.filter(row => row.doctype === 'Item').every(row => row.values.item_code.includes('-68-')));
  const rows = e3.edits.find(row => row.field === 'allowed_tape_specs').value;
  assert.ok(rows.some(row => row.environment_rating === 'Submersible' && row.tape_spec.includes('-68-')));
});
