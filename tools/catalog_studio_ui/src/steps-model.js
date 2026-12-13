// Recipes 2 (speed PDR C1-C3): typed inputs and steps, run in the browser on the changeset.
//
// A recipe of kind Steps holds (format 3):
//   { schema_version: 3, job, inputs: { name: { type, label, default, many, doctype, filters, options, required } },
//     steps: [ { create | open | find | set | add_rows | apply_set | copy_table | deactivate: {...},
//                when?: input, unless?: input } ], after: [text] }
//
// Patterns: "{input}", "{input.field}" (also "{a.table.field}") and "{input|slug}" (lower, upper)
// fill from the inputs and from records a step named with `as` (inside a for_each, the current item).
// A value that is exactly "{input}" keeps its type (a number or a list). Picked records are loaded once.
// docs/CATALOG_STUDIO_RECIPES_FORMAT_3.md describes every step. Running a recipe makes a plan of ordinary
// changes (open, create, edit, deactivate); nothing reaches ERPNext before Review & apply.
import { addExisting, addNew, edit, findExisting, setDeactivate } from './changeset-model.js';
import { identity } from './schema-model.js';
import { planSet, setKeys } from './set-model.js';
import { copyTable, stripIdentity } from './sheet-model.js';

export const INPUT_TYPES = ['text', 'number', 'pick', 'choice', 'set', 'yes_no'];
const STEP_KINDS = ['create', 'open', 'find', 'set', 'add_rows', 'apply_set', 'copy_table', 'deactivate'];
// {name}, {name.field.field}, {name|pipe} and {name|pipe:arg} (arg: a number or an input's name).
const WHOLE = /^\{([A-Za-z_]\w*)((?:\.\w+)*)(?:\|(\w+)(?::([\w.-]+))?)?\}$/;
const PART = /\{([A-Za-z_]\w*)((?:\.\w+)*)(?:\|(\w+)(?::([\w.-]+))?)?\}/g;
const isEmpty = value => value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length);
const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const list = value => (Array.isArray(value) ? value : isEmpty(value) ? [] : [value]);
const LOAD_LIMIT = 200; // api.load reads at most this many records a call
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const PIPES = {
  slug: value => String(value).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, ''),
  lower: value => String(value).toLowerCase(),
  upper: value => String(value).toUpperCase(),
  // A number raised (or, below zero, lowered) by a percent, to the cent: {record.msrp|percent:pct}.
  percent: (value, by) => (Number.isFinite(Number(value)) && Number.isFinite(Number(by)) ? Math.round(Number(value) * (100 + Number(by))) / 100 : value),
  times: (value, by) => (Number.isFinite(Number(value)) && Number.isFinite(Number(by)) ? Math.round(Number(value) * Number(by) * 100) / 100 : value),
};
const pipeArg = (arg, scope) => (arg === undefined ? undefined : /^-?\d+(\.\d+)?$/.test(arg) ? Number(arg) : scalar(arg.split('.').reduce((value, key) => (isRecord(value) ? value[key] : undefined), scope)));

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
  const blank = value => isEmpty(value) || (Array.isArray(value) && value.every(item => isEmpty(typeof item === 'string' ? item.trim() : item)));
  return Object.entries(inputs).filter(([name, input]) => input.type !== 'yes_no' && input.required !== false && blank(values[name]))
    .map(([name, input]) => input.label || name);
}

/**
 * A changeset title from a recipe and its inputs (K4): "LED packages for an existing profile: RA07,
 * 4 packages". The first two filled inputs, in the order the recipe declares them; a list of more
 * than two reads as a count.
 */
export function suggestTitle(name, inputs = {}, values = {}) {
  const parts = [];
  for (const [key, input] of Object.entries(inputs)) {
    if (parts.length === 2 || input.type === 'yes_no' || input.type === 'set') continue;
    const value = values[key];
    const list = (Array.isArray(value) ? value : [value]).filter(item => item !== undefined && item !== null && String(item).trim() !== '');
    if (!list.length) continue;
    const labels = input.type === 'choice' ? list.map(item => choices(input).find(option => option.value === item)?.label ?? item) : list;
    const noun = String(input.label || key).toLowerCase();
    parts.push(labels.length > 2 ? `${labels.length} ${noun}` : labels.join(', '));
  }
  return `${name}${parts.length ? `: ${parts.join(', ')}` : ''}`.slice(0, 140);
}

/** The options of a choice input as { value, label, ...extra }. */
export function choices(input) {
  return (input.options || []).map(option => (option && typeof option === 'object' ? { ...option, label: option.label ?? option.value } : { value: option, label: String(option) }));
}

// A record's name, or a choice's value.
const scalar = value => (isRecord(value) ? value.name ?? value.value ?? '' : value);
function lookup(scope, name, path, pipe, arg) {
  if (!(name in scope)) return undefined;
  let value = scope[name];
  const fields = path ? path.split('.').filter(Boolean) : [];
  if (!fields.length) value = Array.isArray(value) ? value.map(scalar) : scalar(value);
  for (const field of fields) {
    const one = item => (isRecord(item) ? item[field] ?? null : null);
    value = Array.isArray(value) ? value.flatMap(item => list(one(item))) : one(value);
  }
  // {input|fill}: an input that is itself a pattern ("{record.series} {record.sublabel}").
  if (pipe === 'fill') return isEmpty(value) ? value : fill(value, scope);
  const run = PIPES[pipe];
  if (!run || isEmpty(value)) return value;
  const by = pipeArg(arg, scope);
  return Array.isArray(value) ? value.map(item => run(item, by)) : run(value, by);
}

/** A pattern filled from `scope`. Unknown names stay as written. */
export function fill(pattern, scope) {
  if (typeof pattern !== 'string') {
    if (Array.isArray(pattern)) return pattern.map(item => fill(item, scope));
    if (isRecord(pattern)) return Object.fromEntries(Object.entries(pattern).map(([key, value]) => [key, fill(value, scope)]));
    return pattern;
  }
  const whole = WHOLE.exec(pattern);
  if (whole) {
    const value = lookup(scope, whole[1], whole[2], whole[3], whole[4]);
    return value === undefined ? pattern : value;
  }
  return pattern.replace(PART, (text, name, path, pipe, arg) => {
    const value = lookup(scope, name, path, pipe, arg);
    if (value === undefined) return text;
    return Array.isArray(value) ? value.join(', ') : String(value ?? '');
  });
}

/** Every combination of the `for_each` inputs: [{ name: item }]. */
export function combinations(names, scope) {
  return list(names).reduce((rows, name) => rows.flatMap(row => list(scope[name]).map(item => ({ ...row, [name]: item }))), [{}]);
}

/** Pick inputs whose records the steps read ({family.series}, copy: family): { input: [fields] }. */
export function pickFields(body) {
  const picks = new Set(Object.entries(body.inputs || {}).filter(([, input]) => input.type === 'pick').map(([name]) => name));
  const found = {};
  JSON.stringify(body.steps || []).replace(PART, (text, name, path) => {
    const field = path.split('.').filter(Boolean)[0];
    if (field && picks.has(name)) (found[name] ||= new Set()).add(field);
    return text;
  });
  for (const step of body.steps || []) {
    const copy = step?.create?.copy;
    const from = typeof copy === 'string' ? copy : copy?.from;
    if (from && picks.has(from)) found[from] ||= new Set();
  }
  return Object.fromEntries(Object.entries(found).map(([name, fields]) => [name, [...fields]]));
}

/** Rows for a table: plain rows, a whole "{pattern}", or { for_each, row } expanded per combination. */
function expandRows(spec, scope) {
  const out = [];
  for (const item of Array.isArray(spec) ? spec : [spec]) {
    if (isRecord(item) && 'row' in item && 'for_each' in item) {
      for (const combo of combinations(item.for_each, scope)) out.push(fill(item.row, { ...scope, ...combo }));
    } else {
      out.push(...list(fill(item, scope)));
    }
  }
  // The same row twice (a loop over records that repeat a value) is kept once.
  const seen = new Set();
  return out.filter(isRecord).map(row => stripIdentity(structuredClone(row))).filter(row => {
    const key = JSON.stringify(row);
    return seen.has(key) ? false : seen.add(key);
  });
}

/** A record's values to start a copy from: no identity, child rows as new rows, `except` left out. */
function copyValues(source, except = []) {
  const skip = new Set(except);
  const values = {};
  for (const [field, value] of Object.entries(stripIdentity(isRecord(source) ? source : {}))) {
    if (skip.has(field)) continue;
    values[field] = Array.isArray(value) ? value.map(row => (isRecord(row) ? stripIdentity(structuredClone(row)) : row)) : structuredClone(value);
  }
  return values;
}

/** [[from, to]] text replacements, longest first. A pair whose names are empty is left out. */
function replacements(spec, scope) {
  const pairs = [];
  for (const [from, to] of Object.entries(spec || {})) {
    const names = [...from.matchAll(PART)];
    if (names.some(match => isEmpty(lookup(scope, match[1], match[2], match[3])))) continue;
    const a = String(fill(from, scope));
    const b = String(fill(to, scope));
    if (a && a !== b && !a.includes('{')) pairs.push([a, b]);
  }
  return pairs.sort((x, y) => y[0].length - x[0].length);
}

function replaceIn(value, pairs) {
  if (!pairs.length) return value;
  if (typeof value === 'string') {
    const pattern = new RegExp(pairs.map(([from]) => from.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'g');
    const to = new Map(pairs);
    return value.replace(pattern, match => to.get(match));
  }
  if (Array.isArray(value)) return value.map(item => replaceIn(item, pairs));
  if (isRecord(value)) return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, replaceIn(item, pairs)]));
  return value;
}

/**
 * Filters filled from the scope. A filter whose value is empty makes the step find nothing, unless
 * its operator ends in "?" ("in?"): then it is left out, so an empty input means "any".
 */
function filtersFor(filters, scope) {
  const out = [];
  let blank = '';
  for (const row of fill(filters || [], scope)) {
    if (!Array.isArray(row) || row.length < 3) { out.push(row); continue; }
    const at = row.length - 2;
    const optional = String(row[at]).endsWith('?');
    const operator = optional ? String(row[at]).slice(0, -1) : row[at];
    let value = row[at + 1];
    if (/^(not )?in$/i.test(operator)) value = list(value).filter(item => !isEmpty(item));
    if (isEmpty(value)) {
      if (!optional) blank ||= row[at - 1];
      continue;
    }
    out.push([...row.slice(0, at), operator, value]);
  }
  return { filters: out, blank };
}

/**
 * Run a Steps recipe. `io` supplies the site:
 *   load(doctype, names) and loadWhere(doctype, filters) -> [{ name, modified, record }]
 *   (loadWhere's array may carry `truncated`), relatedRows(doctype, field, names, fields) -> rows,
 *   findSet(nameOrLabel) -> set body, schema (with every DocType the steps touch), entries (the workspace).
 * Returns a plan: { opened: { doctype: [loaded] }, creates: [{ doctype, values }],
 * edits: [{ doctype, name, field, value }], deactivate: [{ doctype, name }], notes: [text] }.
 *
 * Steps: create (for_each, values, tables, tables_from, copy, replace, copy_tables_from, skip_names, as),
 * open and find (names or filters, as; find reads records without adding them to the workspace),
 * set, add_rows, apply_set, copy_table, deactivate; each may carry `when` or `unless` (an input).
 * Records a step names with `as` can be looped over (for_each) and read ({as.field}) by later steps.
 */
export async function runSteps(body, values, io) {
  const scope = { ...values };
  const inputs = body.inputs || {};
  for (const [name, input] of Object.entries(inputs)) {
    // Several texts or numbers, one per line on the form.
    if ((input.type === 'text' || input.type === 'number') && input.many) {
      scope[name] = list(values[name]).map(item => String(item).trim()).filter(Boolean).map(item => (input.type === 'number' && Number.isFinite(Number(item)) ? Number(item) : item));
    }
    if (input.type === 'choice') {
      const byValue = new Map(choices(input).map(option => [option.value, option]));
      scope[name] = Array.isArray(values[name]) ? values[name].map(item => byValue.get(item) || item) : byValue.get(values[name]) || values[name];
    }
  }
  // Picked records, for {input.field} and copy.
  for (const name of Object.keys(pickFields(body))) {
    const input = inputs[name];
    const names = list(values[name]).filter(Boolean);
    if (!names.length) continue;
    const loaded = await io.load(input.doctype, names);
    const byName = new Map(loaded.filter(row => !row.error).map(row => [row.name, { ...row.record, name: row.name }]));
    scope[name] = Array.isArray(values[name]) ? names.map(item => byName.get(item) || item) : byName.get(names[0]) || names[0];
  }

  const plan = { opened: {}, creates: [], edits: [], deactivate: [], notes: [] };
  const created = {}; // doctype or `as` -> [create]
  const opened = {}; // doctype or `as` -> [{ doctype, name, values }]
  const found = {}; // `as` -> [{ doctype, name, values }]
  const aliases = new Set();
  const schema = io.schema;
  const cache = new Map();
  const nameOf = row => identity(row.doctype, row.values, schema);
  const remember = (store, keys, item) => { for (const key of keys.filter(Boolean)) (store[key] ||= []).push(item); };
  const targetsOf = ref => {
    const [kind, ...rest] = String(fill(ref, scope)).split('.');
    const key = rest.join('.');
    if (kind === 'created') return { created: created[key] || [], opened: [] };
    if (kind === 'opened') return { created: [], opened: opened[key] || [] };
    return { created: created[kind] || [], opened: opened[kind] || [] };
  };
  // Records named with `as`, as loop items: their values and name.
  const refresh = () => {
    for (const alias of aliases) {
      if (alias in inputs) continue;
      scope[alias] = [...(created[alias] || []).map(row => ({ ...row.values, name: nameOf(row) })),
        ...[...(opened[alias] || []), ...(found[alias] || [])].map(item => ({ ...item.values, name: item.name }))];
    }
  };
  const editOpened = (target, field, value) => {
    if (JSON.stringify(target.values?.[field] ?? null) === JSON.stringify(value ?? null)) return;
    target.values = { ...target.values, [field]: value };
    plan.edits = plan.edits.filter(item => !(item.doctype === target.doctype && item.name === target.name && item.field === field));
    plan.edits.push({ doctype: target.doctype, name: target.name, field, value });
  };
  const where = async (doctype, spec, local, label) => {
    const { filters, blank } = filtersFor(spec, local);
    if (blank) { plan.notes.push(`${label}: nothing to look up while ${blank} is empty`); return []; }
    const key = `${doctype}\n${JSON.stringify(filters)}`;
    if (!cache.has(key)) {
      const rows = await io.loadWhere(doctype, filters);
      if (rows.truncated) plan.notes.push(`${label}: only the first ${rows.length} ${doctype} records were read`);
      cache.set(key, rows);
    }
    return cache.get(key);
  };

  for (const [index, step] of (body.steps || []).entries()) {
    if (step.when && isEmpty(scope[step.when])) continue;
    if (step.when && scope[step.when] === false) continue;
    if (step.unless && !isEmpty(scope[step.unless]) && scope[step.unless] !== false) continue;
    refresh();
    const kind = STEP_KINDS.find(name => name in step);
    const spec = step[kind] || {};
    const label = `Step ${index + 1} (${kind})`;
    if (spec.as) aliases.add(spec.as);
    if (kind === 'create') {
      const planned = new Set(plan.creates.filter(row => row.doctype === spec.doctype).map(row => nameOf(row).toLowerCase()).filter(Boolean));
      let skipped = 0;
      let doubles = 0;
      const pending = [];
      for (const combo of combinations(spec.for_each, scope)) {
        const local = { ...scope, ...combo };
        const copy = typeof spec.copy === 'string' ? { from: spec.copy } : spec.copy;
        const row = { doctype: spec.doctype, values: copy ? copyValues(local[copy.from], copy.except) : {} };
        for (const [field, value] of Object.entries(fill(spec.values || {}, local))) {
          if (copy && isEmpty(value)) continue;
          row.values[field] = Array.isArray(value) && value.some(isRecord) ? expandRows(value, local) : value;
        }
        for (const [table, rows] of Object.entries(spec.tables || {})) row.values[table] = expandRows(rows, local);
        for (const [table, from] of Object.entries(spec.tables_from || {})) {
          const rows = [];
          for (const sub of combinations(from.for_each, local)) {
            const inner = { ...local, ...sub };
            for (const item of await where(from.doctype, from.filters, inner, label)) {
              rows.push(fill(from.values || {}, { ...inner, row: { ...item.record, name: item.name } }));
            }
          }
          if (!rows.length) plan.notes.push(`${label}: no ${from.doctype} records for ${table}`);
          row.values[table] = [...(row.values[table] || []), ...rows];
        }
        if (spec.copy_tables_from) {
          const from = fill(spec.copy_tables_from.name, local);
          const [source] = isEmpty(from) ? [] : await io.load(spec.copy_tables_from.doctype || spec.doctype, [from]);
          if (!isEmpty(from) && (!source || source.error)) plan.notes.push(`${label}: ${from} to copy tables from was not found`);
          else if (source && !source.error) for (const table of spec.copy_tables_from.tables || []) row.values[table] = (source.record[table] || []).map(item => stripIdentity(structuredClone(item)));
        }
        row.values = replaceIn(row.values, replacements(spec.replace, local));
        for (const [field, value] of Object.entries(row.values)) if (isEmpty(value)) delete row.values[field];
        const name = nameOf(row).toLowerCase();
        if (name && list(fill(spec.skip_names, local)).some(item => String(item).toLowerCase() === name)) { skipped += 1; continue; }
        if (name && planned.has(name)) { doubles += 1; continue; }
        if (name) planned.add(name);
        pending.push(row);
      }
      // Records already on the site are left as they are (skip_existing: false turns this off).
      const there = new Set();
      const names = pending.map(nameOf).filter(Boolean);
      if (spec.skip_existing !== false && names.length) {
        for (let i = 0; i < names.length; i += LOAD_LIMIT) {
          for (const row of await io.load(spec.doctype, names.slice(i, i + LOAD_LIMIT))) if (!row.error) there.add(String(row.name).toLowerCase());
        }
      }
      for (const row of pending) {
        if (there.has(nameOf(row).toLowerCase())) { skipped += 1; continue; }
        plan.creates.push(row);
        remember(created, [spec.doctype, spec.as], row);
      }
      if (skipped) plan.notes.push(`${label}: ${plural(skipped, `${spec.doctype} record`)} already there, skipped`);
      if (doubles) plan.notes.push(`${label}: ${plural(doubles, 'repeat')} of the same ${spec.doctype} left out`);
    } else if (kind === 'open' || kind === 'find') {
      const names = [...new Set(list(fill(spec.names, scope)).flat(2).filter(item => !isEmpty(item)).map(String))];
      const loaded = spec.filters ? await where(spec.doctype, spec.filters, scope, label) : names.length ? await io.load(spec.doctype, names) : [];
      const good = loaded.filter(row => !row.error);
      if (loaded.length > good.length) plan.notes.push(`${label}: ${plural(loaded.length - good.length, 'record')} could not be read`);
      if (!good.length && !spec.optional) plan.notes.push(`${label}: no ${spec.doctype} records matched`);
      if (kind === 'open') {
        plan.opened[spec.doctype] = [...(plan.opened[spec.doctype] || []), ...good.filter(row => !(plan.opened[spec.doctype] || []).some(other => other.name === row.name))];
      }
      for (const row of good) {
        const local = io.entries?.find(entry => entry.kind === 'existing' && entry.doctype === spec.doctype && entry.name === row.name);
        const item = { doctype: spec.doctype, name: row.name, values: local ? local.values : row.record };
        if (kind === 'open') remember(opened, [spec.doctype, spec.as], item);
        else remember(found, [spec.as], item);
      }
    } else if (kind === 'set') {
      const targets = targetsOf(spec.to);
      for (const row of targets.created) {
        row.values = { ...row.values, ...fill(spec.values || {}, { ...scope, record: row.values }) };
      }
      for (const target of targets.opened) {
        for (const [field, value] of Object.entries(fill(spec.values || {}, { ...scope, record: target.values }))) editOpened(target, field, value);
      }
      if (!targets.created.length && !targets.opened.length && !spec.optional) plan.notes.push(`${label}: nothing to change`);
    } else if (kind === 'add_rows') {
      const targets = targetsOf(spec.to);
      const added = (current, record) => {
        const local = { ...scope, record };
        const rows = [];
        for (const combo of combinations(spec.for_each, local)) {
          const inner = { ...local, ...combo };
          if (spec.from_table) rows.push(...replaceIn(current.map(row => stripIdentity(structuredClone(row))), replacements(spec.replace, inner)));
          else rows.push(...expandRows(spec.rows || [], inner));
        }
        const next = [...current];
        for (const row of rows) {
          const keys = spec.key || Object.keys(row);
          if (!next.some(other => keys.every(key => String(other?.[key] ?? '') === String(row[key] ?? '')))) next.push(row);
        }
        return next.length > current.length ? next : null;
      };
      for (const row of targets.created) {
        const next = added(row.values[spec.table] || [], row.values);
        if (next) row.values = { ...row.values, [spec.table]: next };
      }
      for (const target of targets.opened) {
        const next = added(target.values?.[spec.table] || [], target.values || {});
        if (next) editOpened(target, spec.table, next);
      }
      if (!targets.created.length && !targets.opened.length && !spec.optional) plan.notes.push(`${label}: nothing to change`);
    } else if (kind === 'apply_set') {
      const wanted = fill(spec.set, scope);
      const set = wanted ? await io.findSet(wanted) : null;
      if (!set) { plan.notes.push(`${label}: no set named ${wanted || '(empty)'}`); continue; }
      const targets = targetsOf(spec.to);
      const family = spec.family ? String(fill(spec.family, scope)) : '';
      const all = [...targets.created.map((row, i) => ({ key: `c${i}`, name: nameOf(row), rows: row.values[set.table], row })),
        ...targets.opened.map((target, i) => ({ key: `o${i}`, name: target.name, rows: target.values?.[set.table], target }))];
      let existing = [];
      if (set.shape === 'records' && targets.opened.length) {
        existing = await io.relatedRows(set.doctype, set.bind, targets.opened.map(target => target.name), [...setKeys(set), 'is_active']);
      }
      existing = [...existing, ...plan.creates.filter(row => row.doctype === set.doctype).map(row => row.values)];
      const result = planSet(set, all, { existing, family, exact: Boolean(spec.exact) });
      for (const create of result.creates) { plan.creates.push(create); remember(created, [create.doctype], create); }
      for (const off of result.removes) if (!plan.deactivate.some(item => item.doctype === off.doctype && item.name === off.name)) plan.deactivate.push(off);
      for (const change of result.edits) {
        const target = all.find(item => item.key === change.key);
        if (target.row) target.row.values = { ...target.row.values, [change.field]: change.value };
        else editOpened(target.target, change.field, change.value);
      }
      if (result.unnamed.length) plan.notes.push(`${label}: ${plural(result.unnamed.length, 'record')} without a name yet were skipped`);
      if (result.missingFamily.length) plan.notes.push(`${label}: no family code for ${result.missingFamily.join(', ')}`);
      if (result.skipped) plan.notes.push(`${label}: ${plural(result.skipped, 'row')} already there`);
    } else if (kind === 'copy_table') {
      const from = fill(spec.from?.name, scope);
      const [source] = from ? await io.load(spec.from.doctype, [from]) : [];
      if (!source || source.error) { plan.notes.push(`${label}: ${from || 'no record'} to copy from was not found`); continue; }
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
