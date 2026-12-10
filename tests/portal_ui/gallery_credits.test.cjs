const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const formPath = path.join(
  __dirname,
  '../../illumenate_lighting/illumenate_lighting/doctype/ill_webflow_gallery/ill_webflow_gallery.js',
);
const API = 'illumenate_lighting.illumenate_lighting.api.gallery_credits.';

function setup(websites = {}) {
  const events = {};
  const df = {};
  const row = { credit_name: '', website: '' };
  const queries = [];
  const updates = [];
  const frappe = {
    ui: { form: { on(doctype, handlers) { events[doctype] = handlers; } } },
    meta: { get_docfield: () => df },
    async call({ method, args }) {
      assert.equal(method, API + 'credit_website');
      return { message: websites[args.name] || '' };
    },
    model: { async set_value(cdt, cdn, field, value) { row[field] = value; } },
  };
  new Function('frappe', 'window', 'locals', fs.readFileSync(formPath, 'utf8'))(
    frappe, {}, { 'ilL-Child-Gallery-Credit': { r1: row } },
  );
  const frm = {
    set_query: (...args) => queries.push(args),
    fields_dict: { credits: { grid: { update_docfield_property: (...args) => updates.push(args) } } },
  };
  const pick = async name => {
    row.credit_name = name;
    await events['ilL-Child-Gallery-Credit'].credit_name(frm, 'ilL-Child-Gallery-Credit', 'r1');
  };
  return { events, df, row, queries, updates, frm, pick };
}

test('onload wires the suggestions and keeps typed names', () => {
  const { events, df, queries, updates, frm } = setup();
  events['ilL-Webflow-Gallery'].onload(frm);
  assert.equal(queries[0][0], 'credit_name');
  assert.equal(queries[0][1], 'credits');
  assert.deepEqual(queries[0][2](), { query: API + 'credit_name_options' });
  assert.equal(df.ignore_validation, 1);
  assert.deepEqual(updates[0], ['credit_name', 'ignore_validation', 1]);
});

test('website fills when empty and follows a change of name', async () => {
  const { row, pick } = setup({ Acme: 'https://acme.example', Beta: 'https://beta.example' });
  await pick('Acme');
  assert.equal(row.website, 'https://acme.example');
  await pick('Beta');
  assert.equal(row.website, 'https://beta.example');
  await pick('Someone New');
  assert.equal(row.website, '');
});

test('a website typed by hand is never replaced', async () => {
  const { row, pick } = setup({ Acme: 'https://acme.example' });
  row.website = 'https://typed.example';
  await pick('Acme');
  assert.equal(row.website, 'https://typed.example');
});
