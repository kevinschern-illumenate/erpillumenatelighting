// What a changeset is made with (speed PDR SD6, C5, C6): recipes and sets by name with counts, bulk
// edits, and cells typed by hand, saved with the editor state. Applying the changeset marks those
// recipes and sets used. `after` keeps each recipe's after-steps for Next steps.

export const emptyUsage = () => ({ recipes: {}, sets: {}, bulk: 0, typed: 0, after: [] });

const count = value => (Number.isFinite(Number(value)) && Number(value) > 0 ? Math.floor(Number(value)) : 0);
const names = value => Object.fromEntries(Object.entries(value && typeof value === 'object' ? value : {})
  .filter(([name, n]) => name && count(n)).map(([name, n]) => [name, count(n)]));

/** Usage read back from a saved editor state. */
export function cleanUsage(value) {
  const usage = value && typeof value === 'object' ? value : {};
  const after = Array.isArray(usage.after) ? usage.after.filter(item => item && typeof item.label === 'string' && Array.isArray(item.steps)) : [];
  return { recipes: names(usage.recipes), sets: names(usage.sets), bulk: count(usage.bulk), typed: count(usage.typed), after };
}

/**
 * One more use: `kind` is 'recipes' or 'sets' (with the recipe's name), or 'bulk' or 'typed'.
 * A recipe's `after` steps ([text]) are kept once per recipe, under its `label`.
 */
export function noteUsage(usage, kind, name = '', { after = [], label = '' } = {}) {
  const next = { ...usage, recipes: { ...usage.recipes }, sets: { ...usage.sets }, after: [...(usage.after || [])] };
  if (kind === 'recipes' || kind === 'sets') {
    if (!name) return usage;
    next[kind][name] = (next[kind][name] || 0) + 1;
  } else if (kind === 'bulk' || kind === 'typed') {
    next[kind] = (next[kind] || 0) + 1;
  } else return usage;
  const steps = (after || []).filter(step => typeof step === 'string' && step.trim());
  if (steps.length && !next.after.some(item => item.name === name)) next.after.push({ name, label: label || name, steps });
  return next;
}

/** "Used 4 times · last 3 Dec 2026" for a recipe summary. */
export function usedText(row, now = new Date()) {
  const n = Number(row?.use_count) || 0;
  if (!n) return '';
  const last = row.last_used ? new Date(String(row.last_used).replace(' ', 'T')) : null;
  const when = last && !Number.isNaN(last.getTime())
    ? last.toLocaleDateString(undefined, { day: 'numeric', month: 'short', ...(last.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) })
    : '';
  return `used ${n === 1 ? 'once' : `${n} times`}${when ? `, last ${when}` : ''}`;
}

/** The library grouped by job, each group most used first, then by name (C6). */
export const JOBS = ['New products', 'Extend a family', 'Standard sets', 'Website', 'Components', 'Maintenance'];
export function groupRecipes(list) {
  const groups = new Map();
  for (const row of list || []) {
    const group = row.builtin ? (JOBS.includes(row.product_type) ? row.product_type : `Built in · ${row.product_type || 'Other'}`) : 'Yours and shared';
    (groups.get(group) || groups.set(group, []).get(group)).push(row);
  }
  const order = group => (group === 'Yours and shared' ? -1 : JOBS.includes(group) ? JOBS.indexOf(group) : JOBS.length);
  return [...groups]
    .sort(([a], [b]) => order(a) - order(b) || a.localeCompare(b))
    .map(([group, rows]) => [group, [...rows].sort((x, y) => (Number(y.use_count) || 0) - (Number(x.use_count) || 0)
      || String(x.recipe_name).localeCompare(String(y.recipe_name), undefined, { numeric: true }))]);
}

/** The family code a template or product is named with (C4): the first part with letters and digits. */
export function guessCode(name) {
  const parts = String(name || '').split('-').filter(Boolean);
  return parts.find(part => /[A-Za-z]/.test(part) && /\d/.test(part)) || (parts.length > 2 ? parts[1] : parts[0]) || '';
}
