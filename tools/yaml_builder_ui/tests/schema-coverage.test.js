import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { catalogIssues } from '../src/catalog-model.js';

// Every field of every authorable DocType must be accepted by the editor, so a record cloned
// from ERPNext never fails here for a field Check would take. The same rules fill records in
// tools/fixture_builder/tests/test_catalog.py (test_every_current_field_is_authorable).
const schema = JSON.parse(readFileSync(new URL('../src/catalog-schema.json', import.meta.url)));

function sample(field) {
  switch (field.fieldtype) {
    case 'Check': case 'Int': return 1;
    case 'Float': case 'Currency': case 'Percent': return 1.5;
    case 'JSON': return '{}';
    case 'Select': return (field.options || '').split('\n').filter(Boolean).at(-1) ?? `sample ${field.fieldname}`;
    case 'Date': return '2026-01-01';
    case 'Datetime': return '2026-01-01 00:00:00';
    case 'Table': case 'Table MultiSelect': return [fullRecord(field.options)];
    default: return `sample ${field.fieldname}`;
  }
}

const fullRecord = doctype => Object.fromEntries(schema.doctypes[doctype].fields.map(field => [field.fieldname, sample(field)]));

for (const doctype of Object.keys(schema.doctypes).filter(name => !schema.doctypes[name].istable)) {
  test(`${doctype}: a record with every current field filled in passes the editor's field checks`, () => {
    const catalog = { schema_version: 2, product_type: 'fixture', series_name: 'Coverage',
      records: { 'ilL-Fixture-Template': [fullRecord('ilL-Fixture-Template')], [doctype]: [{ name: 'Sample', ...fullRecord(doctype) }] } };
    // Links point at sample names, so only unresolved links may remain.
    assert.deepEqual(catalogIssues(catalog, schema).filter(issue => !/: unresolved /.test(issue)), []);
  });
}
