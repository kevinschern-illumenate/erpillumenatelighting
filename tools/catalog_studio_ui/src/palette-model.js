// The command palette (speed PDR K1) and the Explorer's pinned and recent DocTypes (K2).

const words = text => String(text || '').toLowerCase().split(/[\s·→:/,()-]+/).filter(Boolean);

/**
 * Commands matching what was typed: every typed word must start a word of the label or keywords.
 * Labels that start with the query come first, then shorter labels. At most `limit`.
 */
export function matchCommands(commands, query, limit = 60) {
  const wanted = words(query);
  if (!wanted.length) return commands.filter(command => !command.hidden).slice(0, limit);
  const scored = [];
  for (const command of commands) {
    const have = words(`${command.label} ${command.keywords || ''} ${command.group || ''}`);
    if (!wanted.every(word => have.some(other => other.startsWith(word)))) continue;
    const label = String(command.label).toLowerCase();
    const score = (label.startsWith(String(query).trim().toLowerCase()) ? 0 : 1) * 1000 + label.length;
    scored.push([score, command]);
  }
  return scored.sort((a, b) => a[0] - b[0]).slice(0, limit).map(([, command]) => command);
}

/** A DocType put first in the recent list (at most `max`). Returns the same list when unchanged. */
export function pushRecent(list = [], doctype, max = 5) {
  if (!doctype || list[0] === doctype) return list;
  return [doctype, ...list.filter(item => item !== doctype)].slice(0, max);
}

/** Pin or unpin a DocType. */
export function togglePin(list = [], doctype) {
  return list.includes(doctype) ? list.filter(item => item !== doctype) : [...list, doctype];
}

/** Whether a key press happened while typing in a field (so `?` types a question mark). */
export const typing = target => Boolean(target?.closest?.('input, textarea, select, [contenteditable="true"]'));

/** The keyboard shortcuts sheet (K3). */
export const SHORTCUTS = [
  ['Anywhere', [
    ['Ctrl/Cmd+K', 'Commands: run a tool, recipe or set, or jump to a record'],
    ['Ctrl/Cmd+Z', 'Undo'], ['Ctrl/Cmd+Y or Ctrl/Cmd+Shift+Z', 'Redo'], ['Ctrl/Cmd+S', 'Save now'],
    ['Ctrl/Cmd+↑ / ↓', 'Previous or next record'], ['?', 'This sheet'], ['Esc', 'Close a dialog'],
  ]],
  ['Grid and tables', [
    ['Arrows, Enter, Tab', 'Move between cells'], ['Shift+click, Shift+arrows', 'Select a block'],
    ['Ctrl/Cmd+C / V', 'Copy and paste blocks (from Excel or Google Sheets too)'], ['Ctrl/Cmd+D', 'Fill down'],
    ['Delete', 'Clear the selected cells'], ['Ctrl/Cmd+Shift+D', 'Duplicate the selected rows as new records'],
    ['=pattern Enter', 'Typed in a cell: fill the column from a pattern, for example =CH-{family}-BK (text with no {field} is kept as typed)'],
  ]],
];
