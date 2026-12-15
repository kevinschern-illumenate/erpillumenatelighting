// An in-memory stand-in for catalog_studio/api.py, close enough to drive the real bundle in a
// browser: records with `modified`, changesets with revisions, and runs that check required fields,
// detect conflicts the way ops.conflicts does, and apply all-or-nothing.
import { readFileSync } from 'node:fs';

const LIBRARY = JSON.parse(readFileSync(new URL('../../../illumenate_lighting/illumenate_lighting/catalog_studio/builtin/library.json', import.meta.url), 'utf8'));
const DRIVER = 'ilL-Spec-Driver';
const CHILD = 'ilL-Child-Driver-Input-Protocol';
const TEMPLATE = 'ilL-Fixture-Template';
const ALLOWED = 'ilL-Child-Template-Allowed-Driver';
const ELIGIBLE = 'ilL-Rel-Driver-Eligibility';

export const SCHEMA = {
  [DRIVER]: { autoname: 'field:item', istable: 0, title_field: '', fields: [
    { fieldname: 'item', label: 'Driver Item', fieldtype: 'Link', options: 'Item', reqd: 1, in_list_view: 1 },
    { fieldname: 'input_voltage_min', label: 'Input Voltage Min', fieldtype: 'Int', description: 'Minimum input voltage (e.g., 100)', section: 'Electrical' },
    { fieldname: 'max_wattage', label: 'Max Wattage', fieldtype: 'Float', section: 'Electrical' },
    { fieldname: 'dimming', label: 'Dimming', fieldtype: 'Select', options: '\n0-10V\nDALI', section: 'Controls' },
    { fieldname: 'dali_address', label: 'DALI Address', fieldtype: 'Data', depends_on: "eval:doc.dimming=='DALI'", section: 'Controls' },
    { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check', default: '1', section: 'Controls' },
    { fieldname: 'input_protocols', label: 'Input Protocols', fieldtype: 'Table', options: CHILD, section: 'Controls' },
  ] },
  [CHILD]: { autoname: '', istable: 1, fields: [{ fieldname: 'protocol', label: 'Protocol', fieldtype: 'Data', reqd: 1 }] },
  UOM: { autoname: 'prompt', istable: 0, fields: [{ fieldname: 'uom_name', label: 'UOM Name', fieldtype: 'Data', reqd: 1 }, { fieldname: 'enabled', label: 'Enabled', fieldtype: 'Check', default: '1' }] },
  Item: { autoname: 'field:item_code', istable: 0, allow_rename: 1, fields: [{ fieldname: 'item_code', label: 'Item Code', fieldtype: 'Data', reqd: 1 }, { fieldname: 'item_name', label: 'Item Name', fieldtype: 'Data' },
    { fieldname: 'image', label: 'Image', fieldtype: 'Attach Image' }, { fieldname: 'disabled', label: 'Disabled', fieldtype: 'Check' }] },
  [TEMPLATE]: { autoname: 'field:template_code', istable: 0, fields: [{ fieldname: 'template_code', label: 'Template Code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'template_name', label: 'Template Name', fieldtype: 'Data' }, { fieldname: 'driver', label: 'Driver', fieldtype: 'Link', options: DRIVER }, { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check', default: '1' },
    { fieldname: 'notes', label: 'Notes', fieldtype: 'Small Text' },
    { fieldname: 'allowed_drivers', label: 'Allowed Drivers', fieldtype: 'Table', options: ALLOWED }] },
  [ELIGIBLE]: { autoname: 'format:{template_type}-{fixture_template}-{driver_spec}', istable: 0, fields: [
    { fieldname: 'template_type', label: 'Template Type', fieldtype: 'Select', options: `${TEMPLATE}\nilL-Tape-Neon-Template`, reqd: 1 },
    { fieldname: 'fixture_template', label: 'Fixture Template', fieldtype: 'Dynamic Link', options: 'template_type', reqd: 1 },
    { fieldname: 'driver_spec', label: 'Driver Spec', fieldtype: 'Link', options: DRIVER, reqd: 1 },
    { fieldname: 'is_allowed', label: 'Is Allowed', fieldtype: 'Check', default: '1' }, { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check', default: '1' }] },
  [ALLOWED]: { autoname: '', istable: 1, fields: [{ fieldname: 'driver', label: 'Driver', fieldtype: 'Link', options: DRIVER, reqd: 1 }, { fieldname: 'note', label: 'Note', fieldtype: 'Data' },
    { fieldname: 'values_json', label: 'Values JSON', fieldtype: 'Long Text' }] },
};
const GROUPS = { [DRIVER]: 'Specs', UOM: 'Items', Item: 'Items', [TEMPLATE]: 'Templates', [ELIGIBLE]: 'Relationships' };
const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
const norm = value => JSON.stringify(isEmpty(value) ? null : value);
const OFF = { [DRIVER]: ['is_active', 0], [TEMPLATE]: ['is_active', 0], Item: ['disabled', 1], UOM: ['enabled', 0], [ELIGIBLE]: ['is_active', 0] };

/** The few filter operators the browser flows use, as frappe.get_list reads them. */
function matches(name, record, filters) {
  return filters.every(([field, operator, value]) => {
    const actual = field === 'name' ? name : record[field];
    if (operator === '=') return String(actual ?? '') === String(value);
    if (operator === '!=') return String(actual ?? '') !== String(value);
    if (operator === 'in') return value.map(String).includes(String(actual));
    if (operator === 'like') return new RegExp(`^${String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/%/g, '.*')}$`, 'i').test(String(actual ?? ''));
    if (operator === 'is') return value === 'set' ? !isEmpty(actual) : isEmpty(actual);
    return true;
  });
}

export function createMockErp() {
  let clock = 1;
  const stamp = () => `2026-12-12 10:00:${String(clock++).padStart(2, '0')}.000000`;
  const db = {
    [DRIVER]: {
      'PS-60': { modified: stamp(), record: { item: 'PS-60', input_voltage_min: 100, max_wattage: 60, is_active: 1, input_protocols: [{ name: 'c1', protocol: '0-10V' }] } },
      'PS-100': { modified: stamp(), record: { item: 'PS-100', input_voltage_min: 100, max_wattage: 96, is_active: 1 } },
      'PS-150': { modified: stamp(), record: { item: 'PS-150', input_voltage_min: 120, max_wattage: 150, is_active: 1 } },
    },
    Item: { 'PS-60': { modified: stamp(), record: { item_code: 'PS-60' } }, 'PS-100': { modified: stamp(), record: { item_code: 'PS-100' } },
      'PS-150': { modified: stamp(), record: { item_code: 'PS-150' } }, 'DRV-NEW': { modified: stamp(), record: { item_code: 'DRV-NEW' } } },
    UOM: {},
    [TEMPLATE]: { 'TPL-60': { modified: stamp(), record: { template_code: 'TPL-60', template_name: 'TPL-60 Channel', driver: 'PS-60', is_active: 1 } } },
    [ELIGIBLE]: { [`${TEMPLATE}-TPL-60-PS-60`]: { modified: stamp(), record: { template_type: TEMPLATE, fixture_template: 'TPL-60', driver_spec: 'PS-60', is_allowed: 1, is_active: 1 } } },
  };
  const recipes = {
    'RCP-00001': { name: 'RCP-00001', recipe_name: 'Driver kit', kind: 'Records', builtin: 1, shared: 1, product_type: 'Drivers', record_count: 2, code: 'KIT', series: 'KIT', product_name: '', prefix: '', can_write: false,
      body: { records: { Item: [{ item_code: 'KIT-ITEM' }], [DRIVER]: [{ item: 'KIT-ITEM', max_wattage: 30 }] }, external_links: {} } },
    'RCP-00002': { name: 'RCP-00002', recipe_name: 'Driver list 1: PS-100, PS-150, PS-60', kind: 'Set', builtin: 1, shared: 1, product_type: 'Driver list', record_count: 3,
      target_doctype: TEMPLATE, description: 'Seeded from production: the 3 rows 80 records share. Rename it to say what it is.', can_write: false,
      body: { shape: 'records', doctype: ELIGIBLE, bind: 'fixture_template', type_field: 'template_type', for: TEMPLATE, keys: ['driver_spec'],
        rows: [{ driver_spec: 'PS-100', is_allowed: 1 }, { driver_spec: 'PS-150', is_allowed: 1 }, { driver_spec: 'PS-60', is_allowed: 1 }] } },
    'RCP-00003': { name: 'RCP-00003', recipe_name: 'Templates for a driver', kind: 'Steps', builtin: 1, shared: 1, product_type: 'Extend', record_count: 4,
      target_doctype: TEMPLATE, description: 'One template per package, the standard driver list, and the driver set to DALI.', can_write: false,
      body: { schema_version: 3, job: 'Extend',
        inputs: {
          code: { type: 'text', label: 'Code' },
          driver: { type: 'pick', doctype: DRIVER, label: 'Driver' },
          watts: { type: 'number', label: 'Watts', default: { from: { doctype: DRIVER, field: 'max_wattage', filters: [['item', '=', '{driver}']] } } },
          packages: { type: 'choice', many: true, label: 'Packages', options: [{ value: 'SW', label: 'Static White' }, { value: 'TW', label: 'Tunable White' }], default: ['SW', 'TW'] },
          drivers: { type: 'set', label: 'Driver list', for: TEMPLATE, default: 'Driver list 1: PS-100, PS-150, PS-60' },
        },
        steps: [
          { create: { doctype: TEMPLATE, for_each: 'packages', values: { template_code: 'TPL-{code}-{packages}', template_name: '{code} {packages.label} {watts}W', driver: '{driver}' } } },
          { apply_set: { set: '{drivers}', to: `created.${TEMPLATE}` } },
          { open: { doctype: DRIVER, names: '{driver}' } },
          { set: { to: `opened.${DRIVER}`, values: { dimming: 'DALI' } } },
        ],
        after: ['Generate Spec for each template'] } },
  };
  // Speed PDR S4: a recipe from the library, exactly as the patch loads it.
  const swap = LIBRARY.find(item => item.id === 'M2');
  recipes['RCP-00004'] = { name: 'RCP-00004', recipe_name: swap.label, kind: 'Steps', builtin: 1, shared: 1, product_type: 'Maintenance', record_count: swap.body.steps.length,
    target_doctype: ELIGIBLE, description: swap.description, can_write: false, body: swap.body };
  let recipeSeq = 4;
  const changesets = {};
  const receipts = [];
  let seq = 0;
  const calls = [];

  const count = (cs, kind) => cs.ops.filter(op => op.op === kind).length;
  const summary = cs => ({ name: cs.name, title: cs.title, status: cs.status, revision: cs.revision, op_count: cs.ops.length,
    create_count: count(cs, 'create'), update_count: count(cs, 'update'), deactivate_count: count(cs, 'deactivate'), rename_count: count(cs, 'rename'), bulk_count: count(cs, 'update_where'),
    owner: cs.owner || 'studio@example.com', modified: stamp(), last_receipt: cs.last_receipt || null, reverts: cs.reverts || null, reverted_by: cs.reverted_by || null, assigned_to: cs.assigned_to || null });
  const detail = cs => ({ ...summary(cs), ops: cs.ops, ui: cs.ui, media: cs.media || { rows: [], zip: null }, validation: cs.validation || null,
    can_write: ['Draft', 'Failed'].includes(cs.status), can_share: true, revert_notes: '' });
  const shares = {};
  const comments = {};
  /** Bulk changes become one update per matching record, as engine._expand does. */
  const expand = cs => cs.ops.flatMap(op => (op.op !== 'update_where' ? [op]
    : Object.keys(db[op.doctype]).filter(name => matches(name, db[op.doctype][name].record, op.filters)).sort()
      .map(name => ({ id: `${op.id}:${name}`, op: 'update', doctype: op.doctype, name, set: op.set, base: {}, where: op.id }))));
  const recipeSummary = ({ body, ...row }) => row;
  const renameKit = (text, code) => String(text).replace(/KIT/g, code);

  function check(cs) {
    const findings = [];
    const conflicts = {};
    const newItems = new Set(cs.ops.filter(op => op.op === 'create' && op.doctype === 'Item').map(op => op.values.item_code));
    for (const op of expand(cs)) {
      const meta = SCHEMA[op.doctype];
      if (op.op === 'create') {
        for (const field of meta.fields) if (field.reqd && isEmpty(op.values[field.fieldname])) findings.push({ op: op.id, field: field.fieldname, message: `${field.label} is required`, level: 'error' });
        const name = meta.autoname.startsWith('field:') ? op.values[meta.autoname.slice(6)] : op.values.name;
        if (name && db[op.doctype][name]) findings.push({ op: op.id, field: '', message: `${op.doctype} ${name} already exists in ERPNext; open it to edit it instead`, level: 'error' });
        if (op.doctype === DRIVER && op.values.item && !db.Item[op.values.item] && !newItems.has(op.values.item)) findings.push({ op: op.id, field: 'item', message: `Item ${op.values.item} not found: add it to this changeset or pick an existing one`, level: 'error' });
        continue;
      }
      const live = db[op.doctype][op.name];
      if (!live) { findings.push({ op: op.id, field: '', message: `${op.doctype} ${op.name} no longer exists, or you can't read it`, level: 'error' }); continue; }
      if (op.op === 'rename' && db[op.doctype][op.new_name]) findings.push({ op: op.id, field: '', message: `${op.doctype} ${op.new_name} already exists in ERPNext`, level: 'error' });
      if (op.op !== 'update' || op.where || live.modified === op.base_modified) continue;
      for (const [field, mine] of Object.entries(op.set || {})) {
        const theirs = live.record[field];
        if (![norm(op.base?.[field]), norm(mine)].includes(norm(theirs))) {
          (conflicts[op.id] ||= {})[field] = { base: op.base?.[field] ?? null, theirs: theirs ?? null, mine };
          findings.push({ op: op.id, field, message: 'Changed in ERPNext since you opened it: choose a value', level: 'error' });
        }
      }
    }
    return { findings, conflicts };
  }

  function apply(cs) {
    const results = [];
    const before = [];
    const renamed = {};
    const ops = expand(cs);
    for (const op of [...ops.filter(item => item.op === 'rename'), ...ops.filter(item => item.op !== 'rename')]) {
      if (op.op === 'create') {
        const meta = SCHEMA[op.doctype];
        const name = meta.autoname.startsWith('field:') ? op.values[meta.autoname.slice(6)] : op.values.name;
        db[op.doctype][name] = { modified: stamp(), record: structuredClone(op.values) };
        before.push({ id: op.id, op: 'create', doctype: op.doctype, name, modified_after: db[op.doctype][name].modified });
        results.push({ id: op.id, op: op.op, doctype: op.doctype, name, status: 'created', message: '', warnings: [] });
      } else if (op.op === 'rename') {
        db[op.doctype][op.new_name] = db[op.doctype][op.name];
        delete db[op.doctype][op.name];
        renamed[`${op.doctype}\n${op.name}`] = op.new_name;
        before.push({ id: op.id, op: 'rename', doctype: op.doctype, name: op.new_name, old_name: op.name });
        results.push({ id: op.id, op: op.op, doctype: op.doctype, name: op.new_name, old_name: op.name, status: 'renamed', message: '', warnings: [] });
      } else {
        const name = renamed[`${op.doctype}\n${op.name}`] || op.name;
        const live = db[op.doctype][name];
        const [offField, offValue] = OFF[op.doctype];
        const changes = op.op === 'deactivate' ? { [offField]: offValue } : op.set || {};
        const values = Object.fromEntries(Object.keys(changes).map(field => [field, live.record[field] ?? null]));
        for (const [field, value] of Object.entries(changes)) { if (isEmpty(value)) delete live.record[field]; else live.record[field] = value; }
        for (const [field, table] of Object.entries(op.tables || {})) live.record[field] = table.rows.map((row, i) => ({ name: row.name || `new${i}`, ...row }));
        live.modified = stamp();
        before.push({ id: op.id, op: op.op, doctype: op.doctype, name, values, tables: {}, modified_after: live.modified, after: { values: changes, tables: {} } });
        results.push({ id: op.id, op: op.op, doctype: op.doctype, name, status: op.op === 'deactivate' ? 'deactivated' : 'updated', message: '', warnings: [], ...(op.where ? { where: op.where } : {}) });
      }
    }
    cs.before = before;
    return results;
  }

  /** The inverse operations of an applied changeset, as revert.inverse builds them. */
  function inverse(cs) {
    let n = 0;
    const id = () => `r${++n}`;
    return (cs.before || []).flatMap(image => {
      if (image.op === 'create') return OFF[image.doctype] ? [{ id: id(), op: 'deactivate', doctype: image.doctype, name: image.name, base_modified: image.modified_after }] : [];
      if (image.op === 'rename') return [{ id: id(), op: 'rename', doctype: image.doctype, name: image.name, new_name: image.old_name }];
      const after = image.op === 'deactivate' ? Object.fromEntries([OFF[image.doctype]]) : image.after.values;
      return [{ id: id(), op: 'update', doctype: image.doctype, name: image.name, base_modified: image.modified_after,
        set: Object.fromEntries(Object.entries(image.values).map(([field, value]) => [field, value ?? ''])), base: after }];
    });
  }

  function run({ name, mode, revision }) {
    const cs = changesets[name];
    const base = { mode, changeset: name, revision: cs.revision, receipt: null, errors: [], findings: [], conflicts: {}, results: [], summary: { ops: cs.ops.length, created: 0, updated: 0, deactivated: 0, checked: 0, unchanged: 0, errors: 0, skipped: 0, warnings: 0, duration_ms: 3 } };
    if (cs.status === 'Applied') return { ...base, ok: false, status: 'Refused', stage: 'shape', errors: ['This changeset was already applied. Start a new one.'] };
    if (revision !== undefined && revision !== cs.revision) return { ...base, ok: false, status: 'Refused', stage: 'shape', errors: ['The changeset changed since you opened it. Reload, then run it again.'] };
    const { findings, conflicts } = check(cs);
    let response;
    if (findings.some(item => item.level === 'error')) response = { ...base, ok: false, status: 'Failed', stage: 'validate', findings, conflicts, summary: { ...base.summary, errors: findings.length } };
    else if (mode === 'Apply') {
      const results = apply(cs);
      const count = status => results.filter(row => row.status === status).length;
      response = { ...base, ok: true, status: 'Applied', stage: 'execute', results, summary: { ...base.summary, ops: results.length, created: count('created'), updated: count('updated'), deactivated: count('deactivated'), renamed: count('renamed') } };
      cs.status = 'Applied';
      if (cs.reverts) Object.assign(changesets[cs.reverts], { status: 'Reverted', reverted_by: cs.name });
    } else {
      response = { ...base, ok: true, status: 'Passed', stage: 'execute', results: expand(cs).map(op => ({ id: op.id, op: op.op, doctype: op.doctype, name: op.name || '', status: 'checked', message: '', warnings: [], ...(op.where ? { where: op.where } : {}) })) };
    }
    if (mode !== 'Validate') {
      response.receipt = `CIMP-${String(receipts.length + 1).padStart(4, '0')}`;
      receipts.push({ name: response.receipt, mode, status: response.status, changeset: name, created_count: response.summary.created, updated_count: response.summary.updated, deactivated_count: response.summary.deactivated, creation: stamp() });
      cs.last_receipt = response.receipt;
    }
    cs.validation = { revision: cs.revision, mode, status: response.status, at: stamp(), findings: response.findings, conflicts: response.conflicts, results: response.results, errors: response.errors };
    return response;
  }

  // The readiness worklist: three reports, one of which fails. The AutoCAD gap on TPL-60 goes away
  // once its Notes are filled in, so a refresh after Apply drops it.
  const READINESS = [
    { key: 'cad', label: 'AutoCAD', report: 'CAD Catalog Readiness', description: 'What AutoCAD cannot draw or check yet', url: '/app/query-report/CAD Catalog Readiness', default: true },
    { key: 'products', label: 'Products', report: 'Product Readiness', description: 'Active Webflow Products', url: '/app/product-readiness', default: true },
    { key: 'spec_sheet', label: 'Spec sheet', report: 'Spec Sheet Readiness', description: 'What stops Generate Spec', url: '/app/query-report/Spec Sheet Readiness', default: false },
  ];
  const gapRow = (source, severity, doctype, name, problem, extra = {}) => ({ source, severity, doctype, name, label: name, family: '', field: null, problem, fix: '',
    access: 'studio', openable: true, focus: null, field_label: '', ...extra });
  const readinessRows = source => {
    if (source === 'cad') {
      return [
        ...(isEmpty(db[TEMPLATE]['TPL-60']?.record.notes) ? [gapRow('cad', 'error', TEMPLATE, 'TPL-60', 'No notes for the drafter',
          { label: 'TPL-60 Channel', family: 'Linear Fixture', field: 'notes', focus: 'notes', field_label: 'Notes', fix: 'Write them' })] : []),
        gapRow('cad', 'warning', DRIVER, 'PS-150', 'No output count', { family: 'Driver', field: 'max_wattage', focus: 'max_wattage', field_label: 'Max Wattage' }),
        gapRow('cad', 'error', 'Item', 'GONE-1', 'Not in the catalog', { family: 'Control', access: 'missing', openable: false }),
      ];
    }
    if (source === 'spec_sheet') return [gapRow('spec_sheet', 'error', TEMPLATE, 'TPL-60', 'Hero Image is missing', { label: 'TPL-60 Channel', field: 'hero_image', field_label: 'hero_image' })];
    throw new Error('This report could not be read: timeout');
  };

  const handlers = {
    readiness_sources: () => READINESS,
    readiness: ({ source }) => {
      try {
        return { source, rows: readinessRows(source), generated_at: stamp(), took_ms: 5, error: null, cached: false };
      } catch (error) {
        return { source, rows: [], generated_at: null, took_ms: 5, error: error.message, cached: false };
      }
    },
    doctypes: () => Object.keys(GROUPS).map(doctype => ({ doctype, group: GROUPS[doctype], count: Object.keys(db[doctype]).length, can_create: true, can_write: true })),
    schema: ({ doctypes }) => {
      const wanted = JSON.parse(doctypes);
      const out = {};
      const skipped = [];
      for (const doctype of wanted) {
        if (!GROUPS[doctype]) { skipped.push(doctype); continue; }
        out[doctype] = SCHEMA[doctype];
        for (const field of SCHEMA[doctype].fields) if (field.fieldtype === 'Table') out[field.options] = SCHEMA[field.options];
      }
      return { schema_version: 3, source: 'live', doctypes: out, skipped };
    },
    search: ({ doctype, txt = '', filters, page = '0', page_length: pageLength = '20' }) => {
      if (!GROUPS[doctype]) throw Object.assign(new Error('Choose a catalog DocType'), { status: 417 });
      const where = filters ? JSON.parse(filters) : [];
      const names = Object.keys(db[doctype]).filter(name => name.toLowerCase().includes(txt.toLowerCase()) && matches(name, db[doctype][name].record, where)).sort();
      const start = Number(page) * Number(pageLength);
      const rows = names.slice(start, start + Number(pageLength)).map(name => ({ name, modified: db[doctype][name].modified, max_wattage: db[doctype][name].record.max_wattage }));
      return { doctype, fields: doctype === DRIVER ? ['item', 'max_wattage'] : [], rows, more: names.length > start + Number(pageLength) };
    },
    omnisearch: ({ txt = '' }) => Object.keys(GROUPS).flatMap(doctype => Object.keys(db[doctype]).filter(name => name.toLowerCase().includes(txt.toLowerCase()))
      .map(name => ({ doctype, group: GROUPS[doctype], name }))),
    recipe_inputs: ({ name, values = {} }) => Object.fromEntries(Object.entries(recipes[name].body.inputs || {}).filter(([, input]) => input.default?.from).flatMap(([key, input]) => {
      const { doctype, field, filters = [] } = input.default.from;
      const filled = filters.map(([f, op, v]) => [f, op, String(v).replace(/\{(\w+)\}/g, (_, token) => values[token] ?? `{${token}}`)]);
      if (filled.some(([, , v]) => /\{\w+\}/.test(v) || v === '')) return [];
      const found = Object.entries(db[doctype]).filter(([n, row]) => matches(n, row.record, filled)).map(([, row]) => row.record[field]);
      return [[key, input.many ? found : found[0] ?? '']];
    })),
    load: ({ doctype, names, filters }) => ({ doctype, truncated: false, records: (names || Object.keys(db[doctype]).filter(name => matches(name, db[doctype][name].record, filters || []))).map(name => (db[doctype][name]
      ? { name, modified: db[doctype][name].modified, record: structuredClone(db[doctype][name].record) } : { name, error: `${doctype} ${name} not found` })) }),
    references: ({ name }) => [{ doctype: 'ilL-Fixture-Template', field: 'driver', label: 'Allowed Drivers / Driver', count: 2, more: false, names: [`TPL-A-${name}`, `TPL-B-${name}`] }],
    changesets: () => Object.values(changesets).map(summary),
    changeset: ({ name }) => detail(changesets[name]),
    create_changeset: ({ title, ops = [], ui, media_rows: media }) => {
      seq += 1;
      const name = `CS-2026-${String(seq).padStart(5, '0')}`;
      changesets[name] = { name, title: title || `${ops.length} change${ops.length === 1 ? '' : 's'}`, status: 'Draft', revision: 1, ops, ui, media };
      return detail(changesets[name]);
    },
    save_changeset: ({ name, base_revision: revision, ops, ui, title, media_rows: media }) => {
      const cs = changesets[name];
      if (revision !== cs.revision) return { ok: false, stale: true, revision: cs.revision, modified_by: 'someone@example.com' };
      if (ops !== undefined) cs.ops = ops;
      if (ui !== undefined) cs.ui = ui;
      if (title !== undefined) cs.title = title;
      if (media !== undefined) cs.media = media;
      cs.revision += 1;
      cs.status = 'Draft';
      return { ok: true, ...summary(cs) };
    },
    discard_changeset: ({ name }) => { delete changesets[name]; return { ok: true }; },
    run: body => {
      const cs = changesets[body.name];
      if (['Dry Run', 'Apply'].includes(body.mode) && (Number(body.background) || expand(cs).length > 150)) {
        cs.job = { state: 'queued', mode: body.mode, revision: body.revision, done: 0, total: expand(cs).length, stage: 'queued', polls: 0 };
        if (body.mode === 'Apply') cs.status = 'Applying';
        return { ok: true, queued: true, status: 'Queued', mode: body.mode, changeset: cs.name, revision: cs.revision, job: cs.job, errors: [], findings: [], conflicts: {}, results: [], summary: {} };
      }
      return run(body);
    },
    run_status: ({ name }) => {
      const cs = changesets[name];
      const job = cs.job;
      if (!job) return { name, status: cs.status, job: null, stale: false, response: null };
      job.polls += 1;
      if (job.polls < 3) Object.assign(job, { state: 'running', stage: 'execute', done: Math.min(job.total, job.polls) });
      else if (!job.response) {
        if (cs.status === 'Applying') cs.status = 'Draft';
        job.response = run({ name, mode: job.mode, revision: job.revision });
        Object.assign(job, { state: 'done', done: job.total });
      }
      const { response, ...rest } = job;
      return { name, status: cs.status, job: rest, stale: false, response: job.state === 'done' ? response : null };
    },
    revert: ({ name }) => {
      const open = Object.values(changesets).find(cs => cs.reverts === name && cs.status === 'Draft');
      if (open) return { ...detail(open), existing: true, notes: [] };
      seq += 1;
      const made = `CS-2026-${String(seq).padStart(5, '0')}`;
      changesets[made] = { name: made, title: `Revert ${name}: ${changesets[name].title}`, status: 'Draft', revision: 1, ops: inverse(changesets[name]), ui: {}, reverts: name };
      return { ...detail(changesets[made]), existing: false, notes: [], data_only: 'Revert restores ERPNext records only.' };
    },
    where_preview: ({ doctype, filters, fields }) => {
      const names = Object.keys(db[doctype]).filter(name => matches(name, db[doctype][name].record, filters)).sort();
      return { doctype, count: names.length, more: false, limit: 5000,
        sample: names.slice(0, 20).map(name => ({ name, ...Object.fromEntries(fields.map(field => [field, db[doctype][name].record[field] ?? null])) })) };
    },
    sharing: ({ name }) => ({ owner: 'studio@example.com', assigned_to: changesets[name].assigned_to || null, can_share: true,
      shares: Object.entries(shares[name] || {}).map(([user, write]) => ({ user, write })),
      publishers: [{ user: 'pat@example.com', full_name: 'Pat Publisher' }, { user: 'sam@example.com', full_name: 'Sam Specs' }] }),
    share: ({ name, user, write, assign }) => {
      (shares[name] ||= {})[user] = Boolean(Number(write) || Number(assign));
      if (Number(assign)) changesets[name].assigned_to = user;
      return handlers.sharing({ name });
    },
    unshare: ({ name, user }) => { delete (shares[name] || {})[user]; return handlers.sharing({ name }); },
    comments: ({ name }) => comments[name] || [],
    comment: ({ name, text }) => {
      (comments[name] ||= []).push({ name: `C${(comments[name] || []).length + 1}`, by: 'Studio User', email: 'studio@example.com', text: text.trim(), at: stamp() });
      return comments[name];
    },
    overlaps: ({ name }) => {
      const keys = cs => new Set(cs.ops.filter(op => ['update', 'deactivate', 'rename'].includes(op.op)).map(op => `${op.doctype}\n${op.name}`));
      const mine = keys(changesets[name]);
      const records = new Map();
      for (const other of Object.values(changesets)) {
        if (other.name === name || !['Draft', 'Failed', 'Applying'].includes(other.status)) continue;
        for (const key of keys(other)) {
          if (!mine.has(key)) continue;
          if (!records.has(key)) records.set(key, []);
          records.get(key).push({ name: other.name, title: other.owner ? '' : other.title, owner: other.owner || 'Studio User', visible: !other.owner, modified: stamp() });
        }
      }
      return { records: [...records].map(([key, list]) => ({ doctype: key.split('\n')[0], name: key.split('\n')[1], changesets: list })) };
    },
    history: () => [...receipts].reverse(),
    impact: ({ name }) => ({ products: (changesets[name]?.ops || []).some(op => op.doctype === TEMPLATE || op.name === 'PS-60')
      ? [{ name: 'tpl-60-channel', product_name: 'TPL-60 Channel', slug: 'tpl-60-channel', active: true, published: true, sync_status: 'Synced', because: ['ilL-Spec-Driver PS-60'] }] : [] }),
    recipe_list: ({ kind, doctype }) => Object.values(recipes).filter(row => (!kind || row.kind === kind) && (!doctype || row.target_doctype === doctype)).map(recipeSummary),
    recipe: ({ name }) => recipes[name],
    set_sources: ({ doctype }) => (doctype === TEMPLATE ? [{ doctype: ELIGIBLE, bind: 'fixture_template', type_field: 'template_type' }] : []),
    related: ({ doctype, names }) => Object.entries(SCHEMA).filter(([, meta]) => !meta.istable).flatMap(([parent, meta]) => meta.fields.flatMap(df => {
      const hits = test => Object.entries(db[parent] || {}).filter(([name, row]) => !(parent === doctype && names.includes(name)) && test(row.record)).map(([name]) => name);
      let found = [];
      if (df.fieldtype === 'Link' && df.options === doctype) found = hits(record => names.includes(record[df.fieldname]));
      else if (df.fieldtype === 'Dynamic Link') found = hits(record => record[df.options] === doctype && names.includes(record[df.fieldname]));
      else if (df.fieldtype === 'Table') {
        const links = (SCHEMA[df.options]?.fields || []).filter(child => child.fieldtype === 'Link' && child.options === doctype);
        return links.map(child => ({ child, found: hits(record => (record[df.fieldname] || []).some(row => names.includes(row[child.fieldname]))) }))
          .filter(item => item.found.length).map(({ child, found: rows }) => ({ doctype: parent, field: child.fieldname, label: `${df.label} / ${child.label}`, count: rows.length, more: false, names: rows }));
      }
      return found.length ? [{ doctype: parent, field: df.fieldname, label: df.label, count: found.length, more: false, names: found }] : [];
    })),
    follow_up: ({ action, doctype, names = [] }) => ({ done: names.filter(name => db[doctype]?.[name]), failed: names.filter(name => !db[doctype]?.[name]).map(name => ({ name, error: 'not found' })), action }),
    retire_impact: ({ templates = [], item_pattern: pattern = '' }) => ({
      items: pattern ? Object.keys(db.Item).filter(name => name.includes(pattern)) : [], more_items: false,
      uses: templates.length ? [{ doctype: 'Quotation', count: 1, more: false, names: ['SAL-QTN-2026-00001'] }] : [] }),
    files: ({ txt = '', images = '0' }) => [{ file_name: 'PS-60_LIT.png', file_url: '/files/PS-60_LIT.png', file_size: 2048, modified: stamp() },
      { file_name: 'PS-60 Spec.pdf', file_url: '/files/PS-60 Spec.pdf', file_size: 4096, modified: stamp() }]
      .filter(row => row.file_name.toLowerCase().includes(String(txt).toLowerCase()) && (images !== '1' || row.file_url.endsWith('.png'))),
    related_rows: ({ doctype, field, names }) => ({ truncated: false, rows: Object.entries(db[doctype] || {})
      .filter(([, row]) => names.includes(row.record[field])).map(([name, row]) => ({ name, ...row.record })) }),
    recipe_run: ({ name, code, series }) => {
      if (!String(series || '').trim()) throw Object.assign(new Error('Enter the new series'), { status: 417 });
      const recipe = recipes[name];
      const records = Object.entries(recipe.body.records).flatMap(([doctype, rows]) => rows.map(values => ({ doctype,
        values: Object.fromEntries(Object.entries(values).map(([key, value]) => [key, typeof value === 'string' ? renameKit(value, code) : value])) })));
      return { records, reused: [], skipped: [], missing: [], truncated: false, source: { code: recipe.code } };
    },
    save_recipe: ({ recipe_name: recipeName, kind, body, changeset, family, code = '', series = '' }) => {
      recipeSeq += 1;
      const name = `RCP-${String(recipeSeq).padStart(5, '0')}`;
      // A family (C4): the root record only, in this mock.
      const made = changeset ? { records: changesets[changeset].ops.filter(op => op.op === 'create').reduce((out, op) => ({ ...out, [op.doctype]: [...(out[op.doctype] || []), op.values] }), {}) }
        : family ? { records: { [family.doctype]: [structuredClone(db[family.doctype][family.name].record)] } } : body;
      recipes[name] = { name, recipe_name: recipeName, kind, builtin: 0, shared: 0, can_write: true, record_count: Object.values(made.records || {}).flat().length,
        target_doctype: kind === 'Rows' ? made.doctype : kind === 'Set' ? made.for : '', product_type: '', code, series, product_name: '', prefix: '', version: 1, use_count: 0, body: made };
      return recipeSummary(recipes[name]);
    },
    delete_recipe: ({ name }) => { delete recipes[name]; return { ok: true }; },
    family: ({ doctype, name }) => ({ nodes: [{ doctype, name, via: 'root' }, { doctype: DRIVER, name: db[doctype][name].record.driver, via: 'link' }], unreadable: 0, truncated: false }),
    clone_plan: ({ doctype, name, rules = [], modes = {} }) => {
      const rename = text => rules.reduce((out, rule) => out.split(rule.find).join(rule.replace), text);
      const driver = db[doctype][name].record.driver;
      const driverMode = modes[`${DRIVER}\n${driver}`] || 'copy';
      const nodes = [{ doctype, name, via: 'root', new_name: rename(name), mode: 'copy', modes: ['copy', 'link'], reason: 'Family root' },
        { doctype: DRIVER, name: driver, via: 'link', new_name: rename(driver), mode: driverMode, modes: ['copy', 'link'], reason: 'Renamed by the rules' }];
      const records = [{ doctype, source: name, values: { ...db[doctype][name].record, template_code: rename(name), template_name: rename(db[doctype][name].record.template_name), driver: driverMode === 'copy' ? rename(driver) : driver } }];
      if (driverMode === 'copy') records.push({ doctype: DRIVER, source: driver, values: { ...structuredClone(db[DRIVER][driver].record), item: rename(driver) } });
      return { nodes, records, cleared: [], truncated: false };
    },
  };

  return {
    db, changesets, calls, stamp,
    /** Handle /api/method/...catalog_studio.api.<method>; returns [status, body]. */
    handle(method, query, body) {
      calls.push({ method, query, body });
      const handler = handlers[method];
      if (!handler) return [404, { exc_type: 'DoesNotExistError' }];
      try {
        return [200, { message: handler({ ...query, ...(body || {}) }) }];
      } catch (error) {
        return [error.status || 500, { _server_messages: JSON.stringify([JSON.stringify({ message: error.message })]) }];
      }
    },
  };
}
