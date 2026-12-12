// An in-memory stand-in for catalog_studio/api.py, close enough to drive the real bundle in a
// browser: records with `modified`, changesets with revisions, and runs that check required fields,
// detect conflicts the way ops.conflicts does, and apply all-or-nothing.
const DRIVER = 'ilL-Spec-Driver';
const CHILD = 'ilL-Child-Driver-Input-Protocol';
const TEMPLATE = 'ilL-Fixture-Template';

export const SCHEMA = {
  [DRIVER]: { autoname: 'field:item', istable: 0, title_field: '', fields: [
    { fieldname: 'item', label: 'Driver Item', fieldtype: 'Link', options: 'Item', reqd: 1, in_list_view: 1 },
    { fieldname: 'input_voltage_min', label: 'Input Voltage Min', fieldtype: 'Int', description: 'Minimum input voltage (e.g., 100)' },
    { fieldname: 'max_wattage', label: 'Max Wattage', fieldtype: 'Float' },
    { fieldname: 'dimming', label: 'Dimming', fieldtype: 'Select', options: '\n0-10V\nDALI' },
    { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check', default: '1' },
    { fieldname: 'input_protocols', label: 'Input Protocols', fieldtype: 'Table', options: CHILD },
  ] },
  [CHILD]: { autoname: '', istable: 1, fields: [{ fieldname: 'protocol', label: 'Protocol', fieldtype: 'Data', reqd: 1 }] },
  UOM: { autoname: 'prompt', istable: 0, fields: [{ fieldname: 'uom_name', label: 'UOM Name', fieldtype: 'Data', reqd: 1 }, { fieldname: 'enabled', label: 'Enabled', fieldtype: 'Check', default: '1' }] },
  Item: { autoname: 'field:item_code', istable: 0, fields: [{ fieldname: 'item_code', label: 'Item Code', fieldtype: 'Data', reqd: 1 }, { fieldname: 'item_name', label: 'Item Name', fieldtype: 'Data' },
    { fieldname: 'image', label: 'Image', fieldtype: 'Attach Image' }, { fieldname: 'disabled', label: 'Disabled', fieldtype: 'Check' }] },
  [TEMPLATE]: { autoname: 'field:template_code', istable: 0, fields: [{ fieldname: 'template_code', label: 'Template Code', fieldtype: 'Data', reqd: 1 },
    { fieldname: 'template_name', label: 'Template Name', fieldtype: 'Data' }, { fieldname: 'driver', label: 'Driver', fieldtype: 'Link', options: DRIVER }, { fieldname: 'is_active', label: 'Is Active', fieldtype: 'Check', default: '1' }] },
};
const GROUPS = { [DRIVER]: 'Specs', UOM: 'Items', Item: 'Items', [TEMPLATE]: 'Templates' };
const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
const norm = value => JSON.stringify(isEmpty(value) ? null : value);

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
  };
  const recipes = {
    'RCP-00001': { name: 'RCP-00001', recipe_name: 'Driver kit', kind: 'Records', builtin: 1, shared: 1, product_type: 'Drivers', record_count: 2, code: 'KIT', series: 'KIT', product_name: '', prefix: '', can_write: false,
      body: { records: { Item: [{ item_code: 'KIT-ITEM' }], [DRIVER]: [{ item: 'KIT-ITEM', max_wattage: 30 }] }, external_links: {} } },
  };
  let recipeSeq = 1;
  const changesets = {};
  const receipts = [];
  let seq = 0;
  const calls = [];

  const summary = cs => ({ name: cs.name, title: cs.title, status: cs.status, revision: cs.revision, op_count: cs.ops.length,
    create_count: cs.ops.filter(op => op.op === 'create').length, update_count: cs.ops.filter(op => op.op === 'update').length,
    deactivate_count: cs.ops.filter(op => op.op === 'deactivate').length, owner: 'studio@example.com', modified: stamp(), last_receipt: cs.last_receipt || null });
  const detail = cs => ({ ...summary(cs), ops: cs.ops, ui: cs.ui, media: cs.media || { rows: [], zip: null }, validation: cs.validation || null, can_write: ['Draft', 'Failed'].includes(cs.status) });
  const recipeSummary = ({ body, ...row }) => row;
  const renameKit = (text, code) => String(text).replace(/KIT/g, code);

  function check(cs) {
    const findings = [];
    const conflicts = {};
    const newItems = new Set(cs.ops.filter(op => op.op === 'create' && op.doctype === 'Item').map(op => op.values.item_code));
    for (const op of cs.ops) {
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
      if (op.op !== 'update' || live.modified === op.base_modified) continue;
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
    for (const op of cs.ops) {
      if (op.op === 'create') {
        const meta = SCHEMA[op.doctype];
        const name = meta.autoname.startsWith('field:') ? op.values[meta.autoname.slice(6)] : op.values.name;
        db[op.doctype][name] = { modified: stamp(), record: structuredClone(op.values) };
        results.push({ id: op.id, op: op.op, doctype: op.doctype, name, status: 'created', message: '', warnings: [] });
      } else {
        const live = db[op.doctype][op.name];
        for (const [field, value] of Object.entries(op.set || {})) { if (isEmpty(value)) delete live.record[field]; else live.record[field] = value; }
        for (const [field, table] of Object.entries(op.tables || {})) live.record[field] = table.rows.map((row, i) => ({ name: row.name || `new${i}`, ...row }));
        if (op.op === 'deactivate') live.record.is_active = 0;
        live.modified = stamp();
        results.push({ id: op.id, op: op.op, doctype: op.doctype, name: op.name, status: op.op === 'deactivate' ? 'deactivated' : 'updated', message: '', warnings: [] });
      }
    }
    return results;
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
      response = { ...base, ok: true, status: 'Applied', stage: 'execute', results, summary: { ...base.summary, created: count('created'), updated: count('updated'), deactivated: count('deactivated') } };
      cs.status = 'Applied';
    } else {
      response = { ...base, ok: true, status: 'Passed', stage: 'execute', results: cs.ops.map(op => ({ id: op.id, op: op.op, doctype: op.doctype, name: op.name || '', status: 'checked', message: '', warnings: [] })) };
    }
    if (mode !== 'Validate') {
      response.receipt = `CIMP-${String(receipts.length + 1).padStart(4, '0')}`;
      receipts.push({ name: response.receipt, mode, status: response.status, changeset: name, created_count: response.summary.created, updated_count: response.summary.updated, deactivated_count: response.summary.deactivated, creation: stamp() });
      cs.last_receipt = response.receipt;
    }
    cs.validation = { revision: cs.revision, mode, status: response.status, at: stamp(), findings: response.findings, conflicts: response.conflicts, results: response.results, errors: response.errors };
    return response;
  }

  const handlers = {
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
    search: ({ doctype, txt = '', page = '0', page_length: pageLength = '20' }) => {
      if (!GROUPS[doctype]) throw Object.assign(new Error('Choose a catalog DocType'), { status: 417 });
      const names = Object.keys(db[doctype]).filter(name => name.toLowerCase().includes(txt.toLowerCase())).sort();
      const start = Number(page) * Number(pageLength);
      const rows = names.slice(start, start + Number(pageLength)).map(name => ({ name, modified: db[doctype][name].modified, max_wattage: db[doctype][name].record.max_wattage }));
      return { doctype, fields: doctype === DRIVER ? ['item', 'max_wattage'] : [], rows, more: names.length > start + Number(pageLength) };
    },
    omnisearch: ({ txt = '' }) => Object.keys(GROUPS).flatMap(doctype => Object.keys(db[doctype]).filter(name => name.toLowerCase().includes(txt.toLowerCase()))
      .map(name => ({ doctype, group: GROUPS[doctype], name }))),
    load: ({ doctype, names }) => ({ doctype, truncated: false, records: names.map(name => (db[doctype][name]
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
    run,
    history: () => [...receipts].reverse(),
    impact: ({ name }) => ({ products: (changesets[name]?.ops || []).some(op => op.doctype === TEMPLATE || op.name === 'PS-60')
      ? [{ name: 'tpl-60-channel', product_name: 'TPL-60 Channel', slug: 'tpl-60-channel', active: true, published: true, sync_status: 'Synced', because: ['ilL-Spec-Driver PS-60'] }] : [] }),
    recipe_list: ({ kind, doctype }) => Object.values(recipes).filter(row => (!kind || row.kind === kind) && (!doctype || row.target_doctype === doctype)).map(recipeSummary),
    recipe: ({ name }) => recipes[name],
    recipe_run: ({ name, code, series }) => {
      if (!String(series || '').trim()) throw Object.assign(new Error('Enter the new series'), { status: 417 });
      const recipe = recipes[name];
      const records = Object.entries(recipe.body.records).flatMap(([doctype, rows]) => rows.map(values => ({ doctype,
        values: Object.fromEntries(Object.entries(values).map(([key, value]) => [key, typeof value === 'string' ? renameKit(value, code) : value])) })));
      return { records, reused: [], skipped: [], missing: [], truncated: false, source: { code: recipe.code } };
    },
    save_recipe: ({ recipe_name: recipeName, kind, body, changeset }) => {
      recipeSeq += 1;
      const name = `RCP-${String(recipeSeq).padStart(5, '0')}`;
      const made = changeset ? { records: changesets[changeset].ops.filter(op => op.op === 'create').reduce((out, op) => ({ ...out, [op.doctype]: [...(out[op.doctype] || []), op.values] }), {}) } : body;
      recipes[name] = { name, recipe_name: recipeName, kind, builtin: 0, shared: 0, can_write: true, record_count: Object.values(made.records || {}).flat().length,
        target_doctype: kind === 'Rows' ? made.doctype : '', product_type: '', code: '', series: '', product_name: '', prefix: '', body: made };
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
