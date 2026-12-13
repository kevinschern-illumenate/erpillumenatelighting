// Speed PDR S7: match files to records by name (G1) and fill a column from a pattern (D5, H3).
import test from 'node:test';
import assert from 'node:assert/strict';
import { deflateRawSync } from 'node:zlib';
import { coversDoctype, DEFAULT_RULES_TEXT, matchFiles, parseRules, readZip, savedRules, saveRules } from '../src/match-model.js';
import { fillColumns, fillPlan, unknownTokens } from '../src/fill-model.js';

const FIXTURE = 'ilL-Fixture-Template';
const KIT = 'ilL-Extrusion-Kit-Template';
const PRODUCT = 'ilL-Webflow-Product';
const templateFields = [
  { fieldname: 'template_code', label: 'Template Code', fieldtype: 'Data', reqd: 1 },
  { fieldname: 'template_name', label: 'Template Name', fieldtype: 'Data' },
  { fieldname: 'series', label: 'Series', fieldtype: 'Link', options: 'ilL-Attribute-Series' },
  { fieldname: 'sublabel', label: 'Sublabel', fieldtype: 'Data' },
  { fieldname: 'default_profile_family', label: 'Profile Family', fieldtype: 'Data' },
  { fieldname: 'hero_image', label: 'Hero Image', fieldtype: 'Attach Image' },
  { fieldname: 'dimensions_image', label: 'Dimensions Image', fieldtype: 'Attach Image' },
  { fieldname: 'spec_sheet', label: 'Spec Sheet', fieldtype: 'Attach' },
  { fieldname: 'spec_sheet_public_url', label: 'Public URL', fieldtype: 'Data', read_only: 1 },
  { fieldname: 'warranty_years', label: 'Warranty', fieldtype: 'Int' },
];
const schema = { doctypes: {
  [FIXTURE]: { autoname: 'field:template_code', fields: templateFields },
  [KIT]: { autoname: 'field:template_code', fields: templateFields },
  Item: { autoname: 'field:item_code', fields: [
    { fieldname: 'item_code', label: 'Item Code', fieldtype: 'Data' },
    { fieldname: 'image', label: 'Image', fieldtype: 'Attach Image' },
  ] },
  [PRODUCT]: { autoname: 'field:product_slug', fields: [
    { fieldname: 'product_slug', label: 'Slug', fieldtype: 'Data' },
    { fieldname: 'product_name', label: 'Product Name', fieldtype: 'Data' },
    { fieldname: 'series', label: 'Series', fieldtype: 'Link', options: 'ilL-Attribute-Series' },
    { fieldname: 'sublabel', label: 'Sublabel', fieldtype: 'Data' },
    { fieldname: 'featured_image', label: 'Featured Image', fieldtype: 'Attach Image' },
  ] },
} };
const existing = (key, doctype, name, values = {}) => ({ key, doctype, kind: 'existing', name, values: { ...values } });
const entries = [
  existing('t1', FIXTURE, 'ILL-RA01-SW', { template_code: 'ILL-RA01-SW' }),
  existing('t2', KIT, 'KIT-RA01', { template_code: 'KIT-RA01' }),
  existing('t3', FIXTURE, 'ILL-BN03-SW', { template_code: 'ILL-BN03-SW', hero_image: '/files/old.png' }),
  existing('i1', 'Item', 'CH-RA01-BK', { item_code: 'CH-RA01-BK' }),
  { key: 'n1', doctype: PRODUCT, kind: 'new', name: null, values: { product_slug: 'ra01-surface', product_name: 'RA01' } },
];
const rules = parseRules(DEFAULT_RULES_TEXT).rules;

test('rules read from text, one per line, and name their problems', () => {
  assert.equal(rules.length, 5);
  assert.deepEqual(rules[0], { pattern: '{family}_LIT*', doctype: '*-Template', field: 'hero_image', line: 1 });
  const { rules: some, problems } = parseRules('# comment\n{name}.* -> Item.image\nno arrow here\nRA01.png → Item.image');
  assert.equal(some.length, 2);
  assert.deepEqual(problems, ['Line 3: write it as  pattern → DocType.field', 'Line 4: the pattern needs a {name}, {family} or {field} to tell records apart']);
  assert.ok(coversDoctype('*-Template', KIT));
  assert.ok(!coversDoctype('*-Template', 'Item'));
});

test('files match records by family code, name and field, loosely on case and separators', () => {
  const files = ['shoot/RA01_LIT.png', 'Spec Dims_ILL-RA01.png', 'ra01 spec sheet.pdf', 'ILL-RA01-SW_Spec Sheet.pdf',
    'ch_ra01_bk.JPG', 'ra01-surface.webp', 'BN03_LIT.png', 'RA01_LIT.pdf', 'notes.txt'];
  const { assignments, unmatched, skipped } = matchFiles(files, entries, rules, schema);
  const got = assignments.map(row => `${row.file} → ${row.name}.${row.field}`).sort();
  assert.deepEqual(got, [
    'ILL-RA01-SW_Spec Sheet.pdf → ILL-RA01-SW.spec_sheet',
    'ILL-RA01-SW_Spec Sheet.pdf → KIT-RA01.spec_sheet',
    'Spec Dims_ILL-RA01.png → ILL-RA01-SW.dimensions_image',
    'Spec Dims_ILL-RA01.png → KIT-RA01.dimensions_image',
    'ch_ra01_bk.JPG → CH-RA01-BK.image',
    'ra01-surface.webp → ra01-surface.featured_image',
    'shoot/RA01_LIT.png → ILL-RA01-SW.hero_image',
    'shoot/RA01_LIT.png → KIT-RA01.hero_image',
  ]);
  assert.deepEqual(unmatched, ['notes.txt']);
  const reasons = Object.fromEntries(skipped.map(row => [row.file, row.reason]));
  assert.match(reasons['BN03_LIT.png'], /already has a file in hero_image/);
  assert.match(reasons['RA01_LIT.pdf'], /takes images only/);
  assert.match(reasons['ra01 spec sheet.pdf'], /already gets ILL-RA01-SW_Spec Sheet\.pdf/, 'one file a field, first by name');
  const replaced = matchFiles(['BN03_LIT.png'], entries, rules, schema, { replace: true });
  assert.equal(replaced.assignments[0].previous, '/files/old.png');
});

test('a ZIP is read entry by entry, stored or deflated, without folders or macOS metadata', async () => {
  const files = [['shoot/RA01_LIT.png', 'png bytes', 8], ['readme.txt', 'stored', 0], ['__MACOSX/._RA01_LIT.png', 'x', 0], ['shoot/', '', 0]];
  const local = [];
  const central = [];
  let offset = 0;
  for (const [path, text, method] of files) {
    const name = Buffer.from(path);
    const raw = Buffer.from(text);
    const data = method === 8 ? deflateRawSync(raw) : raw;
    const head = Buffer.alloc(30);
    head.writeUInt32LE(0x04034b50, 0); head.writeUInt16LE(method, 8); head.writeUInt32LE(data.length, 18);
    head.writeUInt32LE(raw.length, 22); head.writeUInt16LE(name.length, 26);
    local.push(head, name, data);
    const entry = Buffer.alloc(46);
    entry.writeUInt32LE(0x02014b50, 0); entry.writeUInt16LE(method, 10); entry.writeUInt32LE(data.length, 20);
    entry.writeUInt32LE(raw.length, 24); entry.writeUInt16LE(name.length, 28); entry.writeUInt32LE(offset, 42);
    central.push(entry, name);
    offset += 30 + name.length + data.length;
  }
  const dir = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(files.length, 8); end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(dir.length, 12); end.writeUInt32LE(offset, 16);
  const zip = Buffer.concat([...local, dir, end]);
  const out = await readZip(zip.buffer.slice(zip.byteOffset, zip.byteOffset + zip.length));
  assert.deepEqual(out.map(row => row.path), ['shoot/RA01_LIT.png', 'readme.txt']);
  assert.equal(await out[0].blob.text(), 'png bytes');
  assert.equal(await out[1].blob.text(), 'stored');
  await assert.rejects(readZip(new ArrayBuffer(40)), /not a ZIP/);
});

test('rules are saved in the browser, and the defaults are not stored', () => {
  const store = new Map();
  const storage = { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value), removeItem: key => store.delete(key) };
  assert.equal(savedRules(storage), DEFAULT_RULES_TEXT);
  saveRules(storage, '{name}.* → Item.image');
  assert.equal(savedRules(storage), '{name}.* → Item.image');
  saveRules(storage, `${DEFAULT_RULES_TEXT}\n`);
  assert.equal(store.size, 0);
});

test('a pattern fills a column per row, follows links and leaves out rows missing a value', () => {
  const products = [
    existing('p1', PRODUCT, 'ra01-surface', { product_slug: 'ra01-surface', series: 'SER-RA', sublabel: 'Surface  Flange', product_name: 'old' }),
    existing('p2', PRODUCT, 'ra01-recessed', { product_slug: 'ra01-recessed', series: 'SER-RA', product_name: 'x' }),
    existing('p3', PRODUCT, 'bn03', { product_slug: 'bn03', series: 'SER-BN', sublabel: 'Pendant', product_name: 'BN03 Pendant' }),
  ];
  const series = { 'SER-RA': { series_name: 'Rhea' } };
  const lookup = (doctype, name) => (doctype === 'ilL-Attribute-Series' ? series[name] : undefined);
  const plan = fillPlan(products, 'product_name', '{series.series_name} {sublabel} {family}', schema, lookup);
  assert.equal(plan.rows[0].after, 'Rhea Surface Flange RA01', 'spaces tidied; {family} from the name');
  assert.deepEqual(plan.rows[1].missing, ['sublabel']);
  assert.deepEqual(plan.misses, [{ doctype: 'ilL-Attribute-Series', name: 'SER-BN' }], 'linked records to load first');
  assert.deepEqual(plan.edits.map(row => row.key), ['p1']);
  const same = fillPlan(products.slice(2), 'product_name', '{family} {sublabel}', schema);
  assert.equal(same.rows[0].same, true, 'BN03 Pendant already reads so');
  assert.deepEqual(fillPlan(products.slice(2), 'product_name', 'BN03 {sublabel}', schema).edits, [], 'unchanged rows are left alone');
  const numbers = fillPlan([existing('t9', FIXTURE, 'ILL-RA01-SW', { template_code: 'ILL-RA01-SW', default_profile_family: '5' })], 'warranty_years', '{default_profile_family}', schema);
  assert.deepEqual(numbers.edits, [{ key: 't9', field: 'warranty_years', value: 5 }]);
  assert.deepEqual(unknownTokens('{sublabel} {nope} {series.series_name} {family}', PRODUCT, schema), ['nope']);
  assert.ok(!fillColumns(FIXTURE, schema).some(column => column.key === 'template_code'), 'the naming field is not filled');
});
