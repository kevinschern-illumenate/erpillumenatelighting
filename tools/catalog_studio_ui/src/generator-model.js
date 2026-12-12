// Generate rows from option matrices (PDR R15), ported from the Catalog Builder's generator-model.js.
// Every combination of the axes' values becomes a new record whose fields come from patterns like
// "EC-{template.default_profile_family}-{style.code}". A token names an axis; dotted fields read the
// value's record and follow its links, so {pair.endcap_color.code} reads a Finish Endcap Color
// record, then its Endcap Color's code. Records come from `lookup(doctype, name)`: the workspace
// first, then records the Studio loaded from ERPNext for the patterns (see `wanted`).
import { coerceCell } from './grid-model.js';
import { blankValues, columns, doctypeOf, identity, naming } from './schema-model.js';

export const MAX_COMBINATIONS = 2000;
export const TOKEN = /^[A-Za-z_]\w*$/;
const isRecord = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const LINK_TYPES = new Set(['Link', 'Dynamic Link']);

/** Columns a pattern can fill: editable top-level fields. */
export function patternColumns(doctype, schema) {
  return columns(doctype, schema).filter(column => column.kind === 'field' && !column.readOnly);
}

function tokenValue(path, binding, context, misses) {
  const [token, ...fields] = path.split('.');
  if (!Object.hasOwn(binding, token)) return { unknown: token };
  let { value, doctype } = binding[token];
  for (const field of fields) {
    const record = doctype ? context.lookup(doctype, value) : null;
    if (doctype && record === undefined) misses?.push({ doctype, name: value });
    const raw = record?.[field];
    if (raw === undefined || raw === null || raw === '') return { missing: path };
    const meta = doctypeOf(context.schema, doctype)?.fields.find(item => item.fieldname === field);
    doctype = meta?.fieldtype === 'Link' ? meta.options : meta?.fieldtype === 'Dynamic Link' ? record[meta.options] : null;
    value = String(raw);
  }
  return { value };
}

/** Fill a pattern's {tokens}. Returns { text, missing: [paths], unknown: [tokens] }. */
export function expandPattern(pattern, binding, context, misses = null) {
  const missing = [];
  const unknown = [];
  const text = String(pattern).replace(/\{([^{}]+)\}/g, (_, path) => {
    const result = tokenValue(path.trim(), binding, context, misses);
    if (result.unknown) unknown.push(result.unknown);
    if (result.missing) missing.push(result.missing);
    return result.value ?? '';
  });
  return { text, missing, unknown };
}

/** Problems with a recipe's axes, as text; an empty list means it can generate. */
export function recipeErrors(recipe) {
  const errors = [];
  const tokens = new Set();
  for (const axis of recipe.axes) {
    if (!TOKEN.test(axis.token || '')) errors.push(`Name each axis with letters, digits or _ (not "${axis.token || ''}")`);
    else if (tokens.has(axis.token)) errors.push(`Two axes are named ${axis.token}`);
    tokens.add(axis.token);
  }
  const total = recipe.axes.reduce((product, axis) => product * axis.values.length, 1);
  if (total > MAX_COMBINATIONS) errors.push(`${total} combinations is more than ${MAX_COMBINATIONS}; narrow the axes`);
  return errors;
}

function* combinations(axes) {
  if (!axes.length) { yield []; return; }
  const [first, ...rest] = axes;
  for (const value of first.values) for (const tail of combinations(rest)) yield [value, ...tail];
}

const bind = (axes, values) => Object.fromEntries(axes.map((axis, i) => [axis.token, { value: values[i], doctype: axis.doctype || null }]));

/**
 * Records the patterns read that `lookup` does not have yet: [{doctype, name}], to load from ERPNext
 * before generating. Following links needs one more round per dotted level.
 */
export function wanted(recipe, context) {
  if (recipeErrors(recipe).length) return [];
  const misses = [];
  const patterns = Object.values(recipe.fields || {}).filter(pattern => String(pattern ?? '').includes('{'));
  for (const values of combinations(recipe.axes)) {
    const binding = bind(recipe.axes, values);
    for (const pattern of patterns) expandPattern(pattern, binding, context, misses);
  }
  const seen = new Set();
  return misses.filter(({ doctype, name }) => {
    const id = `${doctype}\n${name}`;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

/**
 * One new record per combination of the recipe's axes ({doctype, axes: [{token, doctype, values}],
 * fields: {fieldname: pattern}}), each starting from the DocType's defaults. Each result:
 * { values, name, binding, missing, unknown, status } where status is 'new', 'present' (already in
 * the changeset or opened from ERPNext), 'repeat' (an earlier row has the name) or 'unnamed'.
 */
export function generateRows(recipe, { lookup, present = new Set(), schema }) {
  if (recipeErrors(recipe).length || !doctypeOf(schema, recipe.doctype)) return [];
  const context = { lookup, schema };
  const byKey = new Map(patternColumns(recipe.doctype, schema).map(column => [column.key, column]));
  const patterns = Object.entries(recipe.fields || {}).filter(([field, pattern]) => byKey.has(field) && String(pattern ?? '').trim());
  const rule = naming(recipe.doctype, schema);
  const needsName = rule.kind === 'prompt' || rule.kind === 'field';
  const seen = new Set();
  const results = [];
  for (const values of combinations(recipe.axes)) {
    const binding = bind(recipe.axes, values);
    let record = blankValues(recipe.doctype, schema);
    const missing = [];
    const unknown = [];
    for (const [field, pattern] of patterns) {
      const expanded = expandPattern(pattern, binding, context);
      missing.push(...expanded.missing);
      unknown.push(...expanded.unknown);
      const cell = coerceCell(byKey.get(field), expanded.text);
      if (cell.ok) {
        record = { ...record };
        if (cell.value === '' || cell.value === undefined || cell.value === null) delete record[field]; else record[field] = cell.value;
      }
    }
    const name = identity(recipe.doctype, record, schema);
    const status = needsName && !name ? 'unnamed' : present.has(name) ? 'present' : seen.has(name) ? 'repeat' : 'new';
    if (name) seen.add(name);
    results.push({ values: record, name, binding: Object.fromEntries(recipe.axes.map((axis, i) => [axis.token, values[i]])),
      missing: [...new Set(missing)], unknown: [...new Set(unknown)], status });
  }
  return results;
}

const templateOf = doctype => doctype.endsWith('-Template');

/** Values of one option type allowed by the workspace's templates of `template` DocType. */
export function allowedOptions(entries, schema, template, optionType) {
  const values = [];
  const table = doctypeOf(schema, template)?.fields.find(field => field.fieldname === 'allowed_options');
  const fields = table ? doctypeOf(schema, table.options)?.fields || [] : [];
  const field = fields.find(item => item.fieldtype === 'Link' && item.options === `ilL-Attribute-${optionType}`)
    || fields.find(item => item.fieldtype === 'Dynamic Link');
  for (const entry of entries) {
    if (entry.doctype !== template || !entry.values) continue;
    for (const option of Array.isArray(entry.values.allowed_options) ? entry.values.allowed_options : []) {
      if (!isRecord(option) || option.option_type !== optionType || option.is_active === 0) continue;
      const value = field && option[field.fieldname];
      if (value && !values.includes(value)) values.push(String(value));
    }
  }
  return values;
}

const entryName = (entry, schema) => (entry.kind === 'existing' ? entry.name : identity(entry.doctype, entry.values, schema));
const workspaceNames = (doctype, entries, schema) => [...new Set(entries.filter(entry => entry.doctype === doctype && entry.values)
  .map(entry => entryName(entry, schema)).filter(Boolean))];

/**
 * Starting recipes for a DocType, filled from the workspace: its templates (the first template
 * DocType open), their allowed options and the LED Tape specs open. Items, specs and kit maps share
 * one part-code scheme, so generating each of them for the same options links up.
 * Returns [{ id, label, description, recipe }].
 */
export function presetsFor(doctype, entries, schema, lookup = () => undefined) {
  const template = entries.map(entry => entry.doctype).find(templateOf) || null;
  const templates = { token: 'template', doctype: template, values: template ? workspaceNames(template, entries, schema) : [] };
  const option = (token, type) => ({ token, doctype: `ilL-Attribute-${type}`, values: template ? allowedOptions(entries, schema, template, type) : [] });
  const tapes = { token: 'tape', doctype: 'ilL-Spec-LED Tape', values: workspaceNames('ilL-Spec-LED Tape', entries, schema) };
  const finishes = template ? allowedOptions(entries, schema, template, 'Finish') : [];
  const pairs = { token: 'pair', doctype: 'ilL-Rel-Finish Endcap Color', values: workspaceNames('ilL-Rel-Finish Endcap Color', entries, schema)
    .filter(name => finishes.includes(lookup('ilL-Rel-Finish Endcap Color', name)?.finish)) };
  const kit = template === 'ilL-Extrusion-Kit-Template';
  const colors = kit ? option('color', 'Endcap Color') : pairs;
  const colorCode = kit ? '{color.code}' : '{pair.endcap_color.code}';
  const colorName = kit ? '{color}' : '{pair.endcap_color}';
  const family = '{template.default_profile_family}';
  const profileCode = `CH-${family}-{finish.code}`;
  const lensCode = `LNS-${family}-{lens.code}`;
  const endcapCode = `EC-${family}-${colorCode}-{style.code}`;
  const mountCode = `ACC-${family}-{method.code}`;
  const item = { stock_uom: 'Nos', is_stock_item: '1', is_sales_item: '1', is_purchase_item: '1' };
  const presets = [];
  const add = (id, forType, label, description, axes, fields) => {
    if (forType === doctype && doctypeOf(schema, doctype)) presets.push({ id, label, description, recipe: { doctype, axes, fields } });
  };
  add('endcap-map', 'ilL-Rel-Endcap-Map', 'Endcap map from allowed options', 'One row per template, allowed endcap style, and endcap color of an allowed finish.',
    [templates, option('style', 'Endcap Style'), pairs],
    { fixture_template: '{template}', endcap_style: '{style}', endcap_color: '{pair.endcap_color}', endcap_item: `EC-${family}-{pair.endcap_color.code}-{style.code}`, is_active: '1' });
  add('mounting-map', 'ilL-Rel-Mounting-Accessory-Map', 'Mounting map from allowed mounting methods', 'One row per template and allowed mounting method.',
    [templates, option('method', 'Mounting Method')],
    { template_type: template || '', fixture_template: '{template}', mounting_method: '{method}', accessory_item: mountCode, qty_rule_type: 'PER_FIXTURE', is_active: '1' });
  add('driver-eligibility', 'ilL-Rel-Driver-Eligibility', 'Driver eligibility for chosen drivers', 'One row per template and driver. Add the drivers on the driver axis.',
    [templates, { token: 'driver', doctype: 'ilL-Spec-Driver', values: [] }],
    { template_type: template || '', fixture_template: '{template}', driver_spec: '{driver}', is_allowed: '1', is_active: '1' });
  add('leader-map', 'ilL-Rel-Leader-Cable-Map', 'Leader cable map for tape specs and feed types', "One row per LED Tape spec and allowed power feed type, using each spec's leader cable Item.",
    [tapes, option('feed', 'Power Feed Type')], { tape_spec: '{tape}', power_feed_type: '{feed}', leader_item: '{tape.leader_cable_item}', is_active: '1' });
  add('tape-offering', 'ilL-Rel-Tape Offering', 'Tape offerings by CCT and output', 'One row per LED Tape spec, CCT and output level. Add the CCTs and output levels.',
    [tapes, { token: 'cct', doctype: 'ilL-Attribute-CCT', values: [] }, { token: 'output', doctype: 'ilL-Attribute-Output Level', values: [] }],
    { tape_spec: '{tape}', cct: '{cct}', output_level: '{output}', led_package: '{tape.led_package}' });
  add('profile-items', 'Item', 'Profile Items by finish', "One Item per template and allowed finish, coded from the template's profile family.",
    [templates, option('finish', 'Finish')], { item_code: profileCode, item_name: '{template.template_name} profile, {finish}', ...item });
  add('lens-items', 'Item', 'Lens Items by appearance', 'One Item per template and allowed lens appearance.',
    [templates, option('lens', 'Lens Appearance')], { item_code: lensCode, item_name: '{template.template_name} lens, {lens}', ...item });
  add('endcap-items', 'Item', 'Endcap Items by color and style', 'One Item per template, endcap color and allowed endcap style.',
    [templates, colors, option('style', 'Endcap Style')], { item_code: endcapCode, item_name: `{template.template_name} endcap, ${colorName} {style}`, ...item });
  add('mounting-items', 'Item', 'Mounting Items by method', 'One Item per template and allowed mounting method.',
    [templates, option('method', 'Mounting Method')], { item_code: mountCode, item_name: '{template.template_name} mounting, {method}', ...item });
  add('profile-specs', 'ilL-Spec-Profile', 'Profile specs by finish', 'One profile spec per template and allowed finish, for the profile Items.',
    [templates, option('finish', 'Finish')], { item: profileCode, family, series: '{template.series}', is_active: '1',
      stock_length_mm: kit ? '{template.profile_stock_length_mm}' : '{template.default_profile_stock_len_mm}' });
  add('lens-specs', 'ilL-Spec-Lens', 'Lens specs by appearance', 'One lens spec per template and allowed lens appearance, for the lens Items.',
    [templates, option('lens', 'Lens Appearance')], { item: lensCode, lens_appearance: '{lens}', family, series: '{template.series}', stock_type: 'Stick',
      ...(kit ? { stock_length_mm: '{template.lens_stock_length_mm}' } : {}) });
  add('endcap-specs', 'ilL-Spec-Accessory', 'Endcap specs by color and style', 'One endcap accessory spec per template, endcap color and allowed endcap style.',
    [templates, colors, option('style', 'Endcap Style')], { item: endcapCode, type: 'Endcap', profile_family: family, endcap_style: '{style}' });
  add('mounting-specs', 'ilL-Spec-Accessory', 'Mounting specs by method', 'One mounting accessory spec per template and allowed mounting method.',
    [templates, option('method', 'Mounting Method')], { item: mountCode, type: 'Mounting', profile_family: family, mounting_method: '{method}' });
  if (kit) {
    add('kit-profile-map', 'ilL-Rel-Kit-Profile-Map', 'Kit profile map from allowed finishes', 'One row per kit and allowed finish.',
      [templates, option('finish', 'Finish')], { kit_template: '{template}', finish: '{finish}', profile_spec: profileCode, profile_item: profileCode, is_active: '1' });
    add('kit-lens-map', 'ilL-Rel-Kit-Lens-Map', 'Kit lens map from allowed lens appearances', 'One row per kit and allowed lens appearance.',
      [templates, option('lens', 'Lens Appearance')], { kit_template: '{template}', lens_appearance: '{lens}', lens_spec: lensCode, lens_item: lensCode, is_active: '1' });
    add('kit-endcap-map', 'ilL-Rel-Kit-Endcap-Map', 'Kit endcap map from allowed styles and colors', 'One row per kit, allowed endcap style and allowed endcap color.',
      [templates, option('style', 'Endcap Style'), colors], { kit_template: '{template}', endcap_style: '{style}', endcap_color: colorName, endcap_type: '{style}',
        endcap_item: endcapCode, endcap_spec: endcapCode, is_active: '1' });
    add('kit-mounting-map', 'ilL-Rel-Kit-Mounting-Map', 'Kit mounting map from allowed mounting methods', 'One row per kit and allowed mounting method.',
      [templates, option('method', 'Mounting Method')], { kit_template: '{template}', mounting_method: '{method}', accessory_item: mountCode, accessory_spec: mountCode, is_active: '1' });
  }
  // Templates of one product line usually share a submittal PDF: copy another template's mappings.
  const mappingLink = doctype.endsWith('-Submittal-Mapping') && template
    && doctypeOf(schema, doctype)?.fields.find(field => field.fieldtype === 'Link' && field.options === template);
  if (mappingLink) {
    const fields = Object.fromEntries(patternColumns(doctype, schema).filter(column => column.key !== mappingLink.fieldname)
      .map(column => [column.key, `{source.${column.key}}`]));
    add('copy-mappings', doctype, 'Copy mappings from another template', "One row per template and chosen mapping. Add the source mappings on the source axis.",
      [templates, { token: 'source', doctype, values: [] }], { [mappingLink.fieldname]: '{template}', ...fields });
  }
  return presets;
}

/** A blank recipe for a DocType: one axis and no patterns. */
export function blankRecipe(doctype) {
  return { doctype, axes: [{ token: 'value', doctype: '', values: [] }], fields: {} };
}

/** The recipe body to save: axes keep their values, so it reproduces the same rows. */
export function cleanRecipe(recipe) {
  return {
    doctype: recipe.doctype,
    axes: recipe.axes.map(axis => ({ token: axis.token, ...(axis.doctype ? { doctype: axis.doctype } : {}), values: [...axis.values] })),
    fields: Object.fromEntries(Object.entries(recipe.fields).filter(([, pattern]) => String(pattern ?? '').trim())),
  };
}

/** Link targets an axis can hold: DocTypes the generated DocType's link fields point at, plus itself. */
export function axisDoctypes(doctype, schema) {
  const targets = new Set((doctypeOf(schema, doctype)?.fields || []).filter(field => LINK_TYPES.has(field.fieldtype) && field.fieldtype === 'Link').map(field => field.options));
  return [...targets].filter(Boolean).sort();
}
