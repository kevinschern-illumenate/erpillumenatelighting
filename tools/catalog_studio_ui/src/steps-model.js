// Recipes 2 (speed PDR C1-C3): typed inputs and steps, run in the browser on the changeset.
//
// A recipe of kind Steps holds (format 3):
//   { schema_version: 3, job, inputs: { name: { type, label, default, many, doctype, filters, options, for } },
//     steps: [ { create | open | set | apply_set | copy_table | deactivate: {...}, when?: input } ], after: [text] }
//
// Patterns: "{input}" and "{input.field}" fill from the inputs (inside a create's for_each, the
// current item). A value that is exactly "{input}" keeps its type (a number or a list). Picked
// records' fields ({family.series}) are loaded once. Running a recipe makes a plan of ordinary
// changes (open, create, edit, deactivate); nothing reaches ERPNext before Review & apply.
import { addExisting, addNew, edit, findExisting, setDeactivate } from './changeset-model.js';
import { identity } from './schema-model.js';
import { planSet, setKeys } from './set-model.js';
import { copyTable, stripIdentity } from './sheet-model.js';

export const INPUT_TYPES = ['text', 'number', 'pick', 'choice', 'set', 'yes_no'];
const STEP_KINDS = ['create', 'open', 'set', 'apply_set', 'copy_table', 'deactivate'];
const WHOLE = /^\{([A-Za-z_][\w]*)(?:\.([\w]+))?\}$/;
const PART = /\{([A-Za-z_][\w]*)(?:\.([\w]+))?\}/g;
const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
const list = value => (Array.isArray(value) ? value : isEmpty(value) ? [] : [value]);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** Problems with a Steps body, as messages. */
export function stepsProblems(body) {
  const problems = [];
  if (!body || typeof body !== 'object') return ['A recipe body is a JSON object'];
  for (const [name, input] of Object.entries(body.inputs || {})) {
    if (!INPUT_TYPES.includes(input?.type)) problems.push(`Input ${name}: type is one of ${INPUT_TYPES.join(', ')}`);
    if (input?.type === 'pick' && !input.doctype) problems.push(`Input ${name}: a pick needs a DocType`);
  }
  if (!Array.isArray(body.steps) || !body.steps.length) problems.push('A Steps recipe needs at least one step');
  (body.steps || []).forEach((step, i) => {
    const kinds = STEP_KINDS.filter(kind => step && kind in step);
    if (kinds.length !== 1) problems.push(`Step ${i + 1}: one of ${STEP_KINDS.join(', ')}`);
  });
  return problems;
}

/** Starting values for the inputs: the recipe's defaults, then the site's (`siteDefaults`). */
export function initialValues(inputs = {}, siteDefaults = {}) {
  const values = {};
  for (const [name, input] of Object.entries(inputs)) {
    const fromSite = siteDefaults[name];
    const literal = input.default && typeof input.default === 'object' && !Array.isArray(input.default) ? undefined : input.default;
    let value = fromSite !== undefined ? fromSite : literal;
    if (input.type === 'yes_no') value = Boolean(value);
    else if (input.many) value = list(value);
    else if (value === undefined) value = '';
    values[name] = value;
  }
  return values;
}

/** Required inputs still empty, as labels. */
export function missingInputs(inputs = {}, values = {}) {
  return Object.entries(inputs).filter(([name, input]) => input.type !== 'yes_no' && input.required !== false && isEmpty(values[name]))
    .map(([name, input]) => input.label || name);
}

/** The options of a choice input as { value, label }. */
export function choices(input) {
  return (input.options || []).map(option => (option && typeof option === 'object' ? { value: option.value, label: option.label ?? option.value } : { value: option, label: String(option) }));
}

const scalar = value => (value && typeof value === 'object' && !Array.isArray(value) ? value.value ?? value.name ?? '' : value);
function lookup(scope, name, field) {
  if (!(name in scope)) return undefined;
  const value = scope[name];
  if (!field) return Array.isArray(value) ? value.map(scalar) : scalar(value);
  const one = item => (item && typeof item === 'object' ? item[field] : undefined);
  return Array.isArray(value) ? value.map(one) : one(value);
}

/** A pattern filled from `scope`. Unknown names stay as written. */
export function fill(pattern, scope) {
  if (typeof pattern !== 'string') {
    if (Array.isArray(pattern)) return pattern.map(item => fill(item, scope));
    if (pattern && typeof pattern === 'object') return Object.fromEntries(Object.entries(pattern).map(([key, value]) => [key, fill(value, scope)]));
    return pattern;
  }
  const whole = WHOLE.exec(pattern);
  if (whole) {
    const value = lookup(scope, whole[1], whole[2]);
    return value === undefined ? pattern : value;
  }
  return pattern.replace(PART, (text, name, field) => {
    const value = lookup(scope, name, field);
    if (value === undefined) return text;
    return Array.isArray(value) ? value.join(', ') : String(value ?? '');
  });
}

/** Every combination of the `for_each` inputs: [{ name: item }]. */
export function combinations(names, scope) {
  return list(names).reduce((rows, name) => rows.flatMap(row => list(scope[name]).map(item => ({ ...row, [name]: item }))), [{}]);
}

/** Pick inputs whose records' fields a pattern reads ({family.series}): { input: [fields] }. */
export function pickFields(body) {
  const picks = new Set(Object.entries(body.inputs || {}).filter(([, input]) => input.type === 'pick').map(([name]) => name));
  const found = {};
  JSON.stringify(body.steps || []).replace(PART, (text, name, field) => {
    if (field && picks.has(name)) (found[name] ||= new Set()).add(field);
    return text;
  });
  return Object.fromEntries(Object.entries(found).map(([name, fields]) => [name, [...fields]]));
}

/**
 * Run a Steps recipe. `io` supplies the site:
 *   load(doctype, names) and loadWhere(doctype, filters) -> [{ name, modified, record }],
 *   relatedRows(doctype, field, names, fields) -> rows, findSet(nameOrLabel) -> set body,
 *   schema (with every DocType the steps touch), entries (the workspace).
 * Returns a plan: { opened: { doctype: [loaded] }, creates: [{ doctype, values }],
 * edits: [{ doctype, name, field, value }], deactivate: [{ doctype, name }], notes: [text] }.
 */
export async function runSteps(body, values, io) {
  const scope = { ...values };
  for (const [name, input] of Object.entries(body.inputs || {})) {
    if (input.type === 'choice') {
      const byValue = new Map(choices(input).map(option => [option.value, option]));
      scope[name] = Array.isArray(values[name]) ? values[name].map(item => byValue.get(item) || item) : byValue.get(values[name]) || values[name];
    }
  }
  // Picked records' fields, for {input.field}.
  for (const [name, fields] of Object.entries(pickFields(body))) {
    const input = body.inputs[name];
    const names = list(values[name]).filter(Boolean);
    if (!names.length || !fields.length) continue;
    const loaded = await io.load(input.doctype, names);
    const byName = new Map(loaded.filter(row => !row.error).map(row => [row.name, { ...row.record, name: row.name, value: row.name }]));
    scope[name] = Array.isArray(values[name]) ? names.map(item => byName.get(item) || item) : byName.get(names[0]) || names[0];
  }

  const plan = { opened: {}, creates: [], edits: [], deactivate: [], notes: [] };
  const created = {}; // doctype or `as` -> [create]
  const opened = {}; // doctype or `as` -> [{ doctype, name, values }]
  const schema = io.schema;
  const nameOf = row => identity(row.doctype, row.values, schema);
  const remember = (store, keys, item) => { for (const key of keys.filter(Boolean)) (store[key] ||= []).push(item); };
  const targetsOf = ref => {
    const [kind, ...rest] = String(fill(ref, scope)).split('.');
    const key = rest.join('.');
    if (kind === 'created') return { created: created[key] || [], opened: [] };
    if (kind === 'opened') return { created: [], opened: opened[key] || [] };
    return { created: created[kind] || [], opened: opened[kind] || [] };
  };
  const editOpened = (target, field, value) => {
    if (JSON.stringify(target.values?.[field] ?? null) === JSON.stringify(value ?? null)) return;
    target.values = { ...target.values, [field]: value };
    plan.edits = plan.edits.filter(item => !(item.doctype === target.doctype && item.name === target.name && item.field === field));
    plan.edits.push({ doctype: target.doctype, name: target.name, field, value });
  };

  for (const [index, step] of (body.steps || []).entries()) {
    if (step.when && !scope[step.when]) continue;
    const kind = STEP_KINDS.find(name => name in step);
    const spec = step[kind] || {};
    const where = `Step ${index + 1} (${kind})`;
    if (kind === 'create') {
      for (const combo of combinations(spec.for_each, scope)) {
        const local = { ...scope, ...combo };
        const row = { doctype: spec.doctype, values: fill(spec.values || {}, local) };
        for (const [table, rows] of Object.entries(spec.tables || {})) row.values[table] = fill(rows, local);
        if (spec.copy_tables_from) {
          const from = fill(spec.copy_tables_from.name, local);
          const [source] = from ? await io.load(spec.copy_tables_from.doctype || spec.doctype, [from]) : [];
          if (!source || source.error) plan.notes.push(`${where}: ${from || 'no record'} to copy tables from was not found`);
          else for (const table of spec.copy_tables_from.tables || []) row.values[table] = (source.record[table] || []).map(item => stripIdentity(structuredClone(item)));
        }
        for (const [field, value] of Object.entries(row.values)) if (isEmpty(value)) delete row.values[field];
        plan.creates.push(row);
        remember(created, [spec.doctype, spec.as], row);
      }
    } else if (kind === 'open') {
      const names = list(fill(spec.names, scope)).filter(Boolean);
      const loaded = spec.filters ? await io.loadWhere(spec.doctype, fill(spec.filters, scope)) : names.length ? await io.load(spec.doctype, names) : [];
      const good = loaded.filter(row => !row.error);
      if (loaded.length > good.length) plan.notes.push(`${where}: ${plural(loaded.length - good.length, 'record')} could not be opened`);
      if (!good.length) plan.notes.push(`${where}: no ${spec.doctype} records matched`);
      plan.opened[spec.doctype] = [...(plan.opened[spec.doctype] || []), ...good.filter(row => !(plan.opened[spec.doctype] || []).some(other => other.name === row.name))];
      for (const row of good) {
        const local = io.entries?.find(entry => entry.kind === 'existing' && entry.doctype === spec.doctype && entry.name === row.name);
        remember(opened, [spec.doctype, spec.as], { doctype: spec.doctype, name: row.name, values: local ? local.values : row.record });
      }
    } else if (kind === 'set') {
      const targets = targetsOf(spec.to);
      for (const row of targets.created) {
        row.values = { ...row.values, ...fill(spec.values || {}, { ...scope, record: row.values }) };
      }
      for (const target of targets.opened) {
        for (const [field, value] of Object.entries(fill(spec.values || {}, { ...scope, record: target.values }))) editOpened(target, field, value);
      }
      if (!targets.created.length && !targets.opened.length) plan.notes.push(`${where}: nothing to change`);
    } else if (kind === 'apply_set') {
      const wanted = fill(spec.set, scope);
      const set = wanted ? await io.findSet(wanted) : null;
      if (!set) { plan.notes.push(`${where}: no set named ${wanted || '(empty)'}`); continue; }
      const targets = targetsOf(spec.to);
      const family = spec.family ? String(fill(spec.family, scope)) : '';
      const all = [...targets.created.map((row, i) => ({ key: `c${i}`, name: nameOf(row), rows: row.values[set.table], row })),
        ...targets.opened.map((target, i) => ({ key: `o${i}`, name: target.name, rows: target.values?.[set.table], target }))];
      let existing = [];
      if (set.shape === 'records' && targets.opened.length) {
        existing = await io.relatedRows(set.doctype, set.bind, targets.opened.map(target => target.name), setKeys(set));
      }
      existing = [...existing, ...plan.creates.filter(row => row.doctype === set.doctype).map(row => row.values)];
      const result = planSet(set, all, { existing, family });
      for (const create of result.creates) { plan.creates.push(create); remember(created, [create.doctype], create); }
      for (const change of result.edits) {
        const target = all.find(item => item.key === change.key);
        if (target.row) target.row.values = { ...target.row.values, [change.field]: change.value };
        else editOpened(target.target, change.field, change.value);
      }
      if (result.unnamed.length) plan.notes.push(`${where}: ${plural(result.unnamed.length, 'record')} without a name yet were skipped`);
      if (result.missingFamily.length) plan.notes.push(`${where}: no family code for ${result.missingFamily.join(', ')}`);
      if (result.skipped) plan.notes.push(`${where}: ${plural(result.skipped, 'row')} already there`);
    } else if (kind === 'copy_table') {
      const from = fill(spec.from?.name, scope);
      const [source] = from ? await io.load(spec.from.doctype, [from]) : [];
      if (!source || source.error) { plan.notes.push(`${where}: ${from || 'no record'} to copy from was not found`); continue; }
      const rows = source.record[spec.table] || [];
      const targets = targetsOf(spec.to);
      for (const row of targets.created) row.values = { ...row.values, [spec.table]: copyTable(rows, row.values[spec.table], spec.mode || 'replace') };
      for (const target of targets.opened) editOpened(target, spec.table, copyTable(rows, target.values?.[spec.table], spec.mode || 'replace'));
    } else if (kind === 'deactivate') {
      for (const target of targetsOf(spec.to).opened) {
        if (!plan.deactivate.some(item => item.doctype === target.doctype && item.name === target.name)) plan.deactivate.push({ doctype: target.doctype, name: target.name });
      }
    }
  }
  return plan;
}

/** Counts for the preview (C3): [{ doctype, create, change, deactivate }] and a sentence. */
export function planCounts(plan) {
  const rows = new Map();
  const row = doctype => rows.get(doctype) || rows.set(doctype, { doctype, create: 0, change: 0, deactivate: 0 }).get(doctype);
  for (const create of plan.creates) row(create.doctype).create += 1;
  const changed = new Set(plan.edits.map(item => `${item.doctype}\n${item.name}`));
  for (const key of changed) row(key.split('\n')[0]).change += 1;
  for (const item of plan.deactivate) row(item.doctype).deactivate += 1;
  const list = [...rows.values()];
  const part = (field, verb) => {
    const items = list.filter(item => item[field]).map(item => `${item[field]} ${item.doctype.replace(/^ilL-/, '')}`);
    return items.length ? `${verb} ${items.join(', ')}` : '';
  };
  const sentence = [part('create', 'creates'), part('change', 'changes'), part('deactivate', 'deactivates')].filter(Boolean).join('; ');
  return { rows: list, sentence: sentence || 'changes nothing' };
}

/** The workspace after a plan: records opened, then edits, deactivations and new records. */
export function applyPlan(state, schema, plan) {
  let next = state;
  for (const [doctype, loaded] of Object.entries(plan.opened || {})) next = addExisting(next, doctype, loaded).state;
  const byKey = [];
  for (const item of plan.edits || []) {
    const entry = findExisting(next, item.doctype, item.name);
    if (entry) byKey.push({ key: entry.key, field: item.field, value: item.value });
  }
  if (byKey.length) next = edit(next, byKey);
  for (const item of plan.deactivate || []) {
    const entry = findExisting(next, item.doctype, item.name);
    if (entry) next = setDeactivate(next, entry.key, true);
  }
  for (const create of plan.creates || []) next = addNew(next, create.doctype, schema, create.values).state;
  return next;
}

/** Every DocType a plan touches. */
export function planDoctypes(body) {
  const found = new Set();
  for (const step of body.steps || []) {
    for (const spec of Object.values(step)) {
      if (spec && typeof spec === 'object' && typeof spec.doctype === 'string') found.add(spec.doctype);
      if (spec?.from?.doctype) found.add(spec.from.doctype);
    }
  }
  return [...found];
}
