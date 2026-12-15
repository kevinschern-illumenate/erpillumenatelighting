// Bulk "Set field where…" changes (PDR §8): typed filter values, descriptions and grouped results.

const NUMERIC = new Set(['Int', 'Float', 'Currency', 'Percent', 'Check']);
export const OPERATORS = ['=', '!=', 'like', 'not like', 'in', 'not in', '>', '<', '>=', '<=', 'is'];

/** A typed filter or set value from what was typed: numbers for numeric fields, lists for "in". */
export function typedValue(field, operator, text) {
  if (operator === 'is') return text === 'not set' ? 'not set' : 'set';
  if (operator === 'in' || operator === 'not in') {
    return String(text).split(',').map(part => part.trim()).filter(Boolean).map(part => typedValue(field, '=', part));
  }
  if (field && NUMERIC.has(field.fieldtype) && String(text).trim() !== '' && !Number.isNaN(Number(text))) return Number(text);
  return text;
}

/** "item_group = Drivers and disabled = 0", for the review list. */
export function describeFilters(filters = []) {
  return filters.map(([field, operator, value]) => `${field} ${operator} ${Array.isArray(value) ? value.join(', ') : value}`).join(' and ');
}

/** Results of the records a bulk change matched, one line per bulk change. */
export function bulkResults(results = []) {
  const groups = new Map();
  for (const row of results) {
    if (!row.where) continue;
    if (!groups.has(row.where)) groups.set(row.where, { id: row.where, doctype: row.doctype, total: 0, counts: {}, problems: [] });
    const group = groups.get(row.where);
    group.total += 1;
    group.counts[row.status] = (group.counts[row.status] || 0) + 1;
    if (['error', 'skipped', 'conflict'].includes(row.status)) group.problems.push(`${row.name}: ${row.message}`);
  }
  return [...groups.values()];
}
