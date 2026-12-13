import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Menu, MenuItem, MenuSeparator } from './Layout.jsx';
import { FieldInput, shown } from './FieldInput.jsx';
import { coerceCell, LONG_TEXT_TYPES, NUMERIC_TYPES, parseTSV, rangeBounds, TABLE_TYPES, toTSV } from './grid-model.js';
import { same, status } from './changeset-model.js';
import { columns as schemaColumns, deactivateField, doctypeOf, identity, naming } from './schema-model.js';
import { recordLevel } from './findings-model.js';
import { groupRuns, sortOrder } from './compare-model.js';
import { CALCULATED_TABLES, tablePreview } from './cells-model.js';
import { arrangeColumns, cellPattern, dropView, frozenKey, saveView, viewFrom } from './views-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const hasData = value => !(value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length));
const SORT_MARK = { asc: '▲', desc: '▼' };
const NEXT_SORT = { undefined: 'asc', asc: 'desc', desc: undefined };
const MARK = { new: '+', modified: '●', deactivating: '−', renamed: '↦', existing: '' };

function width(column) {
  if (column.kind === 'computed' || column.pinned) return 210;
  if (column.kind === 'table') return 110;
  if (column.fieldtype === 'Check') return 70;
  if (NUMERIC_TYPES.has(column.fieldtype)) return 110;
  if (LONG_TEXT_TYPES.has(column.fieldtype)) return 260;
  return 170;
}

/** True when this cell of this record takes typing (and pasting). */
export function cellEditable(entry, column, doctype, schema, readOnly) {
  if (readOnly || column.readOnly || column.kind === 'computed' || column.kind === 'table') return false;
  if (entry.kind === 'existing') {
    // Renaming rewrites links site-wide: the inspector's Rename… (D6), not a cell edit.
    if (column.kind === 'name') return false;
    const rule = naming(doctype, schema);
    if (rule.kind === 'field' && rule.field === column.key) return false;
  }
  return true;
}

function cellText(entry, column, doctype, schema) {
  const named = entry.rename ? `${entry.name} → ${entry.rename}` : entry.name;
  if (column.kind === 'computed') return entry.kind === 'existing' ? named : identity(doctype, entry.values, schema);
  if (column.kind === 'name' && entry.kind === 'existing') return named;
  if (entry.rename && column.key === naming(doctype, schema).field) return named;
  return shown(entry.values?.[column.key]);
}

// Rows outside the selection share one range, so the memoized rows below skip re-rendering.
const NO_RANGE = [-1, -2];

const Row = memo(function Row({ entry, number, r, cols, doctype, schema, readOnly, range, active, checked, level, issues, onEdit, onCheck, onSelect, onTable }) {
  const [left, right] = range;
  const kind = status(entry);
  return <tr className={`grid-row row-${kind}${active ? ' is-active' : ''}${checked ? ' is-checked' : ''}${level ? ` has-${level}` : ''}`}
    onFocus={() => onSelect(entry.key)}>
    <th scope="row" className="grid-rowhead">
      <input type="checkbox" tabIndex={-1} aria-label={`Select row ${number}`} checked={checked} onChange={event => onCheck(entry.key, event.nativeEvent.shiftKey)} />
      <button type="button" tabIndex={-1} className={`grid-mark mark-${level || kind}`} title={level === 'conflict' ? 'Changed in ERPNext since you opened it' : kind}
        onClick={() => onSelect(entry.key, null, true)} aria-label={`Show row ${number} in the inspector`}>
        {level === 'conflict' ? '!' : MARK[kind] || number}
      </button>
    </th>
    {cols.map((column, c) => {
      const value = entry.values?.[column.key];
      const editable = cellEditable(entry, column, doctype, schema, readOnly);
      const messages = issues?.cells.get(column.key) || [];
      const conflict = issues?.conflicts?.[column.key];
      const changed = entry.kind === 'existing' && column.kind === 'field' && !same(entry.base?.[column.key], value);
      const classes = ['grid-cell'];
      if (column.pinned) classes.push('is-pinned');
      if (c >= left && c <= right) classes.push('is-selected');
      if (changed) classes.push('is-changed');
      if (conflict) classes.push('has-conflict');
      else if (messages.some(item => item.level === 'error')) classes.push('has-error');
      else if (messages.length) classes.push('has-warning');
      if (!editable) classes.push('is-readonly');
      const tips = [];
      if (changed) tips.push(`Was: ${shown(entry.base?.[column.key]) || '(empty)'}`);
      if (conflict) tips.push(`Changed in ERPNext to: ${shown(conflict.theirs) || '(empty)'}`);
      tips.push(...messages.map(item => item.message));
      let control;
      if (column.kind === 'table') {
        const size = Array.isArray(value) ? value.length : 0;
        // A6: hover shows the first rows; Edit (the click) opens them in the inspector.
        control = <button type="button" className={`grid-table${CALCULATED_TABLES[column.key] ? ' is-calculated' : ''}`} onClick={() => onTable(entry.key, column.key)}
          title={`${tablePreview(value)}\n\n${CALCULATED_TABLES[column.key] || 'Click to edit in the record.'}`}
          aria-label={`${column.label}, row ${number}: ${plural(size, 'row')}`}>{plural(size, 'row')} ▸</button>;
      } else if (!editable) {
        const text = cellText(entry, column, doctype, schema);
        control = <span className="field-text" tabIndex={0} aria-label={`${column.label}, row ${number}`}>
          {column.fieldtype === 'Check' ? (value ? '✓' : '') : text || (column.kind === 'computed' ? 'Set on save' : '')}</span>;
      } else {
        control = <FieldInput field={{ ...column, fieldname: column.key }} value={value} compact row={entry.values}
          label={`${column.label}, row ${number}`} onChange={next => onEdit(entry.key, column.key, next)} />;
      }
      return <td key={column.key} data-r={r} data-c={c} className={classes.join(' ')} title={tips.join('\n') || undefined}>{control}</td>;
    })}
  </tr>;
});

/**
 * The records of one DocType as a spreadsheet. Edits go to `onEdit(edits, change)` as
 * [{key, field, value}]; pasted rows past the end become new records through `onAddRows`.
 */
export default function Grid({ doctype, entries, schema, index, readOnly, selectedKey, reveal, onSelect, onEdit, onAddRows, onBulk, onTool = null, mode = 'wide', touch = false, views = [], onViews = null }) {
  const wrap = useRef(null);
  const own = useMemo(() => schemaColumns(doctype, schema), [doctype, schema]);
  // D7: the column that stays on the left is the DocType's own unless a person picks another.
  const [frozen, setFrozen] = useState(null);
  const all = useMemo(() => arrangeColumns(own, frozen), [own, frozen]);
  const [dataOnly, setDataOnly] = useState(() => all.length > 16);
  const [columnFilter, setColumnFilter] = useState('');
  const [rowFilter, setRowFilter] = useState('');
  const [sel, setSel] = useState(null);
  const [checked, setChecked] = useState(() => new Set());
  const [message, setMessage] = useState('');
  const [setter, setSetter] = useState(null);
  const [sort, setSort] = useState(null);
  const [group, setGroup] = useState('');
  // D4: a saved view picks the columns (by key), the frozen column, sort, group and row filter.
  const [keys, setKeys] = useState(null);
  const [viewName, setViewName] = useState('');
  const [viewDraft, setViewDraft] = useState('');
  const lastChecked = useRef(null);
  const dragging = useRef(false);
  const before = useRef(null);

  useEffect(() => {
    setSel(null); setChecked(new Set()); setMessage(''); setSetter(null); setSort(null); setGroup('');
    setKeys(null); setFrozen(null); setViewName(''); setViewDraft('');
  }, [doctype]);
  useEffect(() => {
    const stop = () => { dragging.current = false; };
    window.addEventListener('mouseup', stop);
    return () => window.removeEventListener('mouseup', stop);
  }, []);

  useEffect(() => {
    if (!reveal || !selectedKey) return;
    const r = order.findIndex(i => entries[i].key === selectedKey);
    if (r < 0 && rowFilter) { setRowFilter(''); return; }
    wrap.current?.querySelector(`td[data-r="${r}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [reveal]); // eslint-disable-line react-hooks/exhaustive-deps

  const needle = columnFilter.trim().toLowerCase();
  // The same columns keep the same array, so typing in a cell re-renders only that cell's row.
  const lastCols = useRef([]);
  const cols = useMemo(() => {
    const next = all.filter(column => column.pinned || (
      (!keys || keys.includes(column.key))
      && (!needle || `${column.label} ${column.key}`.toLowerCase().includes(needle))
      && (!dataOnly || column.reqd || entries.some(entry => hasData(entry.values?.[column.key])
        || (entry.kind === 'existing' && !same(entry.base?.[column.key], entry.values?.[column.key]))))));
    const previous = lastCols.current;
    const kept = next.length === previous.length && next.every((column, i) => column === previous[i]) ? previous : next;
    lastCols.current = kept;
    return kept;
  }, [all, needle, dataOnly, entries, keys]);
  const rowNeedle = rowFilter.trim().toLowerCase();
  const valueOf = (i, key) => {
    const entry = entries[i];
    if (key === '__name') return entry?.kind === 'existing' ? entry.name : identity(doctype, entry?.values, schema);
    return key === 'name' && entry?.kind === 'existing' ? entry.name : entry?.values?.[key];
  };
  // Sort and group (D1) rank the rows when they are chosen or rows come and go, not on every
  // keystroke: a row whose sorted value is being typed stays where it is until the next sort.
  const rank = useMemo(() => {
    if (!sort && !group) return null;
    const sorted = sortOrder(entries.map((_, i) => i), valueOf, sort, group);
    return new Map(sorted.map((i, at) => [entries[i].key, at]));
  }, [sort, group, doctype, entries.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const order = useMemo(() => {
    const kept = entries.map((_, i) => i).filter(i => !rowNeedle
      || `${entries[i].name || ''} ${JSON.stringify(entries[i].values)}`.toLowerCase().includes(rowNeedle));
    if (!rank) return kept;
    const at = i => rank.get(entries[i].key) ?? Number.MAX_SAFE_INTEGER;
    return kept.sort((a, b) => at(a) - at(b) || a - b);
  }, [entries, rowNeedle, rank]);
  const runs = useMemo(() => new Map(groupRuns(order, valueOf, group).map(run => [run.at, run])), [order, group]); // eslint-disable-line react-hooks/exhaustive-deps
  const hasLifecycle = useMemo(() => (doctypeOf(schema, doctype)?.fields || []).some(field => ['product_status', 'webflow_status', 'status'].includes(field.fieldname) && field.fieldtype === 'Select')
    || Boolean(deactivateField(doctype, schema)), [doctype, schema]);
  const groupable = all.filter(column => column.kind !== 'table' && !LONG_TEXT_TYPES.has(column.fieldtype));
  const sortBy = key => setSort(previous => {
    const dir = NEXT_SORT[previous?.key === key ? previous.dir : undefined];
    return dir ? { key, dir } : null;
  });
  const clamped = sel && order.length && cols.length ? {
    ar: Math.min(sel.ar, order.length - 1), fr: Math.min(sel.fr, order.length - 1),
    ac: Math.min(sel.ac, cols.length - 1), fc: Math.min(sel.fc, cols.length - 1),
  } : null;
  const bounds = rangeBounds(clamped);
  const selectedRange = useMemo(() => (bounds ? [bounds.left, bounds.right] : NO_RANGE), [bounds?.left, bounds?.right]); // eslint-disable-line react-hooks/exhaustive-deps
  // Each row's findings keep their identity while they are unchanged: a save or a check that
  // finds the same problems must not re-render every row (it made typing stall after autosave).
  const lastIssues = useRef(new Map());
  const rowIssues = useMemo(() => {
    const next = new Map();
    for (const [key, found] of index.byKey) {
      const sign = JSON.stringify([[...found.cells], found.conflicts]);
      const previous = lastIssues.current.get(key);
      next.set(key, previous && previous.sign === sign ? previous : { sign, issues: found });
    }
    lastIssues.current = next;
    return next;
  }, [index]);
  const multi = Boolean(bounds && (bounds.top !== bounds.bottom || bounds.left !== bounds.right));
  const checkedKeys = entries.filter(entry => checked.has(entry.key)).map(entry => entry.key);
  const targetKeys = checkedKeys.length ? checkedKeys : bounds ? order.slice(bounds.top, bounds.bottom + 1).map(i => entries[i].key) : [];

  function focusCell(r, c, select = true) {
    const td = wrap.current?.querySelector(`td[data-r="${r}"][data-c="${c}"]`);
    const control = td?.querySelector('input, select, textarea, button, [tabindex]');
    if (!control) return;
    control.focus({ preventScroll: true });
    if (select && control.select && control.type !== 'checkbox') control.select();
    td.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  function move(r, c, extend = false) {
    if (!order.length || !cols.length) return;
    const row = Math.max(0, Math.min(order.length - 1, r));
    const col = Math.max(0, Math.min(cols.length - 1, c));
    setSel(extend && clamped ? { ...clamped, fr: row, fc: col } : { ar: row, ac: col, fr: row, fc: col });
    focusCell(row, col, !extend);
  }
  const editableAt = (entry, column) => cellEditable(entry, column, doctype, schema, readOnly);

  function applyMatrix(matrix) {
    if (!bounds) return;
    const single = matrix.length === 1 && matrix[0].length === 1;
    const height = single ? bounds.bottom - bounds.top + 1 : matrix.length;
    const widthCount = single ? bounds.right - bounds.left + 1 : Math.max(...matrix.map(line => line.length));
    const edits = [];
    const added = [];
    let skipped = 0;
    for (let r = 0; r < height; r += 1) {
      const at = bounds.top + r;
      const entry = at < order.length ? entries[order[at]] : null;
      if (!entry && (readOnly || rowNeedle)) break;
      const values = {};
      for (let c = 0; c < widthCount; c += 1) {
        const column = cols[bounds.left + c];
        if (!column) break;
        const text = single ? matrix[0][0] : matrix[r][c];
        if (text === undefined) continue;
        if (entry ? !editableAt(entry, column) : (column.kind === 'computed' || column.kind === 'table' || column.readOnly)) { skipped += 1; continue; }
        const { ok, value } = coerceCell(column, text);
        if (!ok) { skipped += 1; continue; }
        if (entry) edits.push({ key: entry.key, field: column.key, value });
        else values[column.key] = value;
      }
      if (!entry) added.push(values);
    }
    if (edits.length) onEdit(edits, { label: 'Paste' });
    if (added.length) onAddRows(added);
    setMessage(`Pasted ${plural(edits.length, 'cell')}${added.length ? ` and ${plural(added.length, 'new row')}` : ''}${skipped ? `; skipped ${skipped} read-only or unfit` : ''}.`);
  }
  function fillDown() {
    if (!bounds) return;
    const from = bounds.top === bounds.bottom ? bounds.top - 1 : bounds.top;
    if (from < 0) return;
    const source = entries[order[from]];
    const edits = [];
    for (let r = from + 1; r <= bounds.bottom; r += 1) {
      const entry = entries[order[r]];
      for (const column of cols.slice(bounds.left, bounds.right + 1)) {
        if (editableAt(entry, column)) edits.push({ key: entry.key, field: column.key, value: structuredClone(source.values?.[column.key]) ?? '' });
      }
    }
    if (edits.length) onEdit(edits, { label: 'Fill down' });
    setMessage(`Filled ${plural(edits.length, 'cell')} down.`);
  }
  function clearSelection() {
    if (!bounds) return;
    const edits = [];
    for (let r = bounds.top; r <= bounds.bottom; r += 1) {
      const entry = entries[order[r]];
      for (const column of cols.slice(bounds.left, bounds.right + 1)) if (editableAt(entry, column)) edits.push({ key: entry.key, field: column.key, value: '' });
    }
    if (edits.length) onEdit(edits, { label: 'Clear cells' });
    setMessage(`Cleared ${plural(edits.length, 'cell')}.`);
  }

  function onKeyDown(event) {
    const td = event.target.closest?.('td[data-r]');
    if (!td || !wrap.current?.contains(td)) return;
    const r = Number(td.dataset.r);
    const c = Number(td.dataset.c);
    const control = event.target;
    const text = control.tagName === 'INPUT' && control.type === 'text';
    const atStart = !text || (control.selectionStart === 0 && control.selectionEnd === 0);
    const atEnd = !text || (control.selectionStart === control.value.length && control.selectionEnd === control.value.length);
    const mod = event.ctrlKey || event.metaKey;
    if (mod && event.shiftKey && event.key.toLowerCase() === 'd') { event.preventDefault(); if (!readOnly && onTool) onTool('duplicate', { keys: targetKeys }); return; }
    if (mod && event.key.toLowerCase() === 'd') { event.preventDefault(); fillDown(); return; }
    if ((event.key === 'Delete' || event.key === 'Backspace') && multi) { event.preventDefault(); clearSelection(); return; }
    if (event.key === 'Escape') { setSel({ ar: r, ac: c, fr: r, fc: c }); return; }
    if (event.key === 'Enter' && !mod && !event.shiftKey && fillFromCell(r, c, control)) { event.preventDefault(); return; }
    const moves = {
      ArrowDown: [1, 0, true], ArrowUp: [-1, 0, true], ArrowLeft: [0, -1, atStart || event.shiftKey], ArrowRight: [0, 1, atEnd || event.shiftKey],
      Enter: [event.shiftKey ? -1 : 1, 0, true],
    }[event.key];
    if (!moves || !moves[2] || mod || event.altKey) return;
    if (control.tagName === 'SELECT' && event.key === 'Enter') return;
    event.preventDefault();
    const extend = event.shiftKey && event.key !== 'Enter';
    const from = extend && clamped ? { r: clamped.fr, c: clamped.fc } : { r, c };
    move(from.r + moves[0], from.c + moves[1], extend);
  }
  // D5: "={series} {sublabel}" typed in a cell opens the pattern fill for this column, with the
  // ticked rows, else the selected rows, else every row shown. The cell keeps its old value.
  function fillFromCell(r, c, control) {
    if (readOnly || !onTool || !['INPUT', 'TEXTAREA'].includes(control.tagName)) return false;
    const pattern = cellPattern(control.value);
    const column = cols[c];
    const entry = entries[order[r]];
    if (!pattern || !entry || column?.kind !== 'field') return false;
    const was = before.current?.key === entry.key && before.current.field === column.key ? before.current.value : entry.base?.[column.key];
    onEdit([{ key: entry.key, field: column.key, value: structuredClone(was) ?? '' }], { label: 'Edit cell', coalesce: `${entry.key}.${column.key}` });
    const rows = checkedKeys.length ? checkedKeys : targetKeys.length > 1 ? targetKeys : shownKeys;
    onTool('fill', { keys: rows, field: column.key, pattern });
    return true;
  }
  function onCellFocus(event) {
    const td = event.target.closest?.('td[data-r]');
    if (!td) return;
    const entry = entries[order[Number(td.dataset.r)]];
    const column = cols[Number(td.dataset.c)];
    if (!entry || !column || (before.current?.key === entry.key && before.current.field === column.key)) return;
    before.current = { key: entry.key, field: column.key, value: structuredClone(entry.values?.[column.key]) };
  }
  function onCopy(event) {
    if (!multi) return;
    event.preventDefault();
    const matrix = [];
    for (let r = bounds.top; r <= bounds.bottom; r += 1) {
      matrix.push(cols.slice(bounds.left, bounds.right + 1).map(column => cellText(entries[order[r]], column, doctype, schema)));
    }
    event.clipboardData.setData('text/plain', toTSV(matrix));
    setMessage(`Copied ${plural(matrix.length * (bounds.right - bounds.left + 1), 'cell')}.`);
  }
  function onPaste(event) {
    const text = event.clipboardData?.getData('text/plain');
    if (text === undefined || !bounds) return;
    const matrix = parseTSV(text);
    if (!multi && matrix.length === 1 && matrix[0].length === 1) return; // An ordinary paste into one cell.
    event.preventDefault();
    applyMatrix(matrix);
  }
  function onMouseDown(event) {
    const td = event.target.closest?.('td[data-r]');
    if (!td) return;
    const r = Number(td.dataset.r);
    const c = Number(td.dataset.c);
    if (event.shiftKey && clamped) { event.preventDefault(); setSel({ ...clamped, fr: r, fc: c }); return; }
    dragging.current = true;
    setSel({ ar: r, ac: c, fr: r, fc: c });
  }
  function onMouseOver(event) {
    if (!dragging.current || !clamped) return;
    const td = event.target.closest?.('td[data-r]');
    if (!td) return;
    const r = Number(td.dataset.r);
    const c = Number(td.dataset.c);
    if (r !== clamped.fr || c !== clamped.fc) setSel({ ...clamped, fr: r, fc: c });
  }
  const latest = useRef(null);
  latest.current = { checked, order, entries };
  const toggleCheck = useCallback((key, shift) => {
    const { checked, order, entries } = latest.current;
    const next = new Set(checked);
    const on = !next.has(key);
    const keys = order.map(i => entries[i].key);
    const span = shift && lastChecked.current && keys.includes(lastChecked.current)
      ? keys.slice(Math.min(keys.indexOf(lastChecked.current), keys.indexOf(key)), Math.max(keys.indexOf(lastChecked.current), keys.indexOf(key)) + 1)
      : [key];
    for (const item of span) (on ? next.add(item) : next.delete(item));
    lastChecked.current = key;
    setChecked(next);
  }, []);
  function selectColumn(c) {
    if (!order.length) return;
    setSel({ ar: 0, ac: c, fr: order.length - 1, fc: c });
    focusCell(0, c, false);
  }
  function applySetter(event) {
    event.preventDefault();
    const column = all.find(item => item.key === setter.field);
    if (!column) return;
    const keys = targetKeys.filter(key => editableAt(entries.find(entry => entry.key === key), column));
    onEdit(keys.map(key => ({ key, field: column.key, value: setter.value ?? '' })), { label: `Set ${column.label}` });
    setMessage(`Set ${column.label} on ${plural(keys.length, 'row')}.`);
    setSetter(null);
  }
  const onCellEdit = useCallback((key, field, value) => onEdit([{ key, field, value }], { label: 'Edit cell', coalesce: `${key}.${field}` }), [onEdit]);
  const onTable = useCallback((key, field) => onSelect(key, field, true), [onSelect]);
  const settable = all.filter(column => column.kind === 'field' && !column.readOnly);

  // Touch screens have no hover tooltips: tapping a cell with a problem, a change or a conflict
  // shows them under it, with Revert and a way to the record (tablet PDR 4.4, F17).
  const [hideTip, setHideTip] = useState(null);
  const [tipAt, setTipAt] = useState(null);
  let tip = null;
  if (touch && clamped && !multi) {
    const entry = entries[order[clamped.ar]];
    const column = cols[clamped.ac];
    if (entry && column && column.kind !== 'table') {
      const found = rowIssues.get(entry.key)?.issues;
      const messages = found?.cells.get(column.key) || [];
      const conflict = found?.conflicts?.[column.key];
      const changed = entry.kind === 'existing' && column.kind === 'field' && !same(entry.base?.[column.key], entry.values?.[column.key]);
      if ((messages.length || conflict || changed) && hideTip !== `${entry.key}.${column.key}`) tip = { entry, column, r: clamped.ar, c: clamped.ac, messages, conflict, changed };
    }
  }
  useLayoutEffect(() => {
    const box = wrap.current;
    const td = tip && box?.querySelector(`td[data-r="${tip.r}"][data-c="${tip.c}"]`);
    if (!td) { setTipAt(null); return; }
    const outer = box.getBoundingClientRect();
    const inner = td.getBoundingClientRect();
    setTipAt({ top: inner.bottom - outer.top + box.scrollTop + 2, left: Math.max(0, inner.left - outer.left + box.scrollLeft) });
  }, [tip?.r, tip?.c, tip?.entry.key, Boolean(tip)]); // eslint-disable-line react-hooks/exhaustive-deps
  const allChecked = order.length > 0 && order.every(i => checked.has(entries[i].key));
  const tables = (doctypeOf(schema, doctype)?.fields || []).filter(field => TABLE_TYPES.has(field.fieldtype) && !field.read_only && !CALCULATED_TABLES[field.fieldname]);
  const shownKeys = order.map(i => entries[i].key);
  const ownFrozen = frozenKey(own, null);
  function applyView(view) {
    setKeys(view.columns); setFrozen(view.frozen); setSort(view.sort); setGroup(view.group); setRowFilter(view.filter);
    setColumnFilter(''); setDataOnly(false); setViewName(view.name); setSel(null);
    setMessage(`Showing the view ${view.name}.`);
  }
  function resetView() {
    setKeys(null); setFrozen(null); setSort(null); setGroup(''); setRowFilter(''); setColumnFilter(''); setViewName('');
    setDataOnly(own.length > 16); setMessage('');
  }
  function storeView(event) {
    event.preventDefault();
    const view = viewFrom(viewDraft, { all, shown: cols.map(column => column.key), frozen, sort, group, filter: rowFilter });
    if (!view || !onViews) return;
    onViews(saveView(views, view));
    setKeys(view.columns); setColumnFilter(''); setDataOnly(false); setViewName(view.name); setViewDraft('');
    setMessage(`Saved the view ${view.name}. Views ▾ brings it back on this device.`);
  }
  const shownCount = cols.filter(column => !column.pinned).length;
  const viewMenu = <Menu label={`${viewName ? `View: ${viewName}` : `Views${frozen ? ' •' : ''}`} ▾`} ariaLabel="Views" className="views-menu">
    {views.map(view => <li key={view.name} className="view-item">
      <button type="button" role="menuitem" aria-current={view.name === viewName ? 'true' : undefined} onClick={() => applyView(view)}>
        {view.name === viewName ? '✓ ' : ''}{view.name}</button>
      {onViews && <button type="button" className="icon" data-keep aria-label={`Delete the view ${view.name}`} title="Delete this view"
        onClick={() => { onViews(dropView(views, view.name)); if (viewName === view.name) setViewName(''); }}>×</button>}
    </li>)}
    {views.length > 0 && <MenuSeparator />}
    {onViews && <li className="menu-form" data-keep>
      <form className="view-save" onSubmit={storeView}>
        <input aria-label="View name" placeholder="Name this view" value={viewDraft} maxLength={60} onChange={event => setViewDraft(event.target.value)} />
        <button type="submit" disabled={!viewDraft.trim()}>Save view</button>
      </form>
      <p className="muted small">Keeps the {plural(shownCount, 'column')} shown, the frozen column, the sort, the grouping and the row filter.</p>
    </li>}
    <li className="menu-form" data-keep>
      <label className="grid-group-by">Frozen column <select aria-label="Frozen column" value={frozenKey(own, frozen)}
        onChange={event => setFrozen(event.target.value === ownFrozen ? null : event.target.value)}>
        {own.filter(column => column.kind !== 'table').map(column => <option key={column.key} value={column.key}>{column.label}</option>)}
      </select></label>
    </li>
    {(keys || frozen || viewName) && <MenuItem onClick={resetView}>Show every column again</MenuItem>}
  </Menu>;
  const groupPicker = <label className="grid-group-by">Group by <select aria-label="Group by" value={group} onChange={event => setGroup(event.target.value)}>
    <option value="">—</option>
    {groupable.map(column => <option key={column.key} value={column.key}>{column.label}</option>)}
  </select></label>;

  return <div className="grid-wrap">
    <div className="grid-tools">
      <input type="search" className="grid-search" placeholder="Filter rows" aria-label="Filter rows" value={rowFilter} onChange={event => setRowFilter(event.target.value)} />
      {mode === 'wide' && !touch ? <>
        <input type="search" className="grid-search" placeholder="Find a column" aria-label="Find a column" value={columnFilter} onChange={event => setColumnFilter(event.target.value)} />
        <label className="grid-toggle"><input type="checkbox" checked={dataOnly} onChange={event => setDataOnly(event.target.checked)} /> Only columns with data</label>
        {groupPicker}
      </> : <Menu label={`Columns${columnFilter || !dataOnly || group || sort ? ' •' : ''} ▾`} ariaLabel="Columns" className="columns-menu">
        <li className="menu-form" data-keep>
          <input type="search" placeholder="Find a column" aria-label="Find a column" value={columnFilter} onChange={event => setColumnFilter(event.target.value)} />
          <label className="grid-toggle"><input type="checkbox" checked={dataOnly} onChange={event => setDataOnly(event.target.checked)} /> Only columns with data</label>
          {groupPicker}
          {sort && <button type="button" className="link" onClick={() => setSort(null)}>Clear the sort ({all.find(column => column.key === sort.key)?.label || sort.key})</button>}
          <p className="muted small">Paste blocks from Excel or Google Sheets; rows past the end become new records.</p>
        </li>
      </Menu>}
      {viewMenu}
      <span className="grid-tools-gap" />
      {!readOnly && <button type="button" onClick={() => onAddRows([{}])}>+ New row</button>}
      {!readOnly && onTool && <Menu label="Rows ▾" ariaLabel="Row tools" className="rows-menu">
        <MenuItem disabled={!targetKeys.length} title="Ctrl/Cmd+Shift+D" onClick={() => onTool('duplicate', { keys: targetKeys })}>
          Duplicate {targetKeys.length ? plural(targetKeys.length, 'row') : 'selected rows'}</MenuItem>
        <MenuItem disabled={!targetKeys.length} onClick={() => onTool('set', { keys: targetKeys })}>
          Apply a set to {targetKeys.length ? plural(targetKeys.length, 'row') : 'selected rows'}…</MenuItem>
        <MenuItem disabled={targetKeys.length < 2 || targetKeys.length > 6} title={targetKeys.length < 2 || targetKeys.length > 6 ? 'Check 2 to 6 rows first' : undefined}
          onClick={() => onTool('compare', { keys: targetKeys })}>
          Compare {targetKeys.length >= 2 && targetKeys.length <= 6 ? plural(targetKeys.length, 'row') : '2 to 6 rows'}…</MenuItem>
        <MenuItem disabled={!shownKeys.length} onClick={() => onTool('related', { keys: targetKeys.length ? targetKeys : shownKeys })}>
          Open related to {targetKeys.length ? plural(targetKeys.length, 'row') : 'these rows'}…</MenuItem>
        <MenuItem disabled={!shownKeys.length} title="Set a column from the row's other fields, like {series} {sublabel}"
          onClick={() => onTool('fill', { keys: targetKeys.length ? targetKeys : shownKeys })}>
          Fill a column from a pattern ({targetKeys.length ? plural(targetKeys.length, 'row') : 'shown rows'})…</MenuItem>
        {hasLifecycle && <MenuItem disabled={!targetKeys.length} onClick={() => onTool('status', { keys: targetKeys })}>
          Change status of {targetKeys.length ? plural(targetKeys.length, 'row') : 'selected rows'}…</MenuItem>}
        <MenuSeparator />
        <MenuItem onClick={() => onAddRows(Array.from({ length: 5 }, () => ({})))}>Add 5 new rows</MenuItem>
        <MenuItem onClick={() => onAddRows(Array.from({ length: 10 }, () => ({})))}>Add 10 new rows</MenuItem>
        {tables.length > 0 && <MenuSeparator />}
        {tables.map(field => <MenuItem key={`across-${field.fieldname}`} disabled={!shownKeys.length}
          onClick={() => onTool('across', { table: field.fieldname, keys: targetKeys.length > 1 ? targetKeys : shownKeys })}>
          Edit {field.label || field.fieldname} across {targetKeys.length > 1 ? plural(targetKeys.length, 'row') : 'rows'}…</MenuItem>)}
        {tables.map(field => <MenuItem key={`copy-${field.fieldname}`} disabled={targetKeys.length < 2}
          title={targetKeys.length < 2 ? 'Check two or more rows first' : undefined}
          onClick={() => onTool('copy', { table: field.fieldname, targets: targetKeys })}>
          Copy {field.label || field.fieldname} from one row to the others…</MenuItem>)}
      </Menu>}
      {!readOnly && <button type="button" disabled={!targetKeys.length} onClick={() => setSetter({ field: settable[0]?.key || '', value: '' })}>Set field{targetKeys.length ? ` (${targetKeys.length})` : ''}…</button>}
      {checkedKeys.length > 0 && !readOnly && <>
        <button type="button" onClick={() => onBulk('revert', checkedKeys)}>Revert</button>
        <button type="button" onClick={() => onBulk('deactivate', checkedKeys)}>Deactivate</button>
        <button type="button" onClick={() => { onBulk('remove', checkedKeys); setChecked(new Set()); }}>Remove from changeset</button>
      </>}
    </div>
    {setter && <form className="grid-setter" onSubmit={applySetter}>
      <label>Field <select value={setter.field} onChange={event => setSetter({ field: event.target.value, value: '' })}>
        {settable.map(column => <option key={column.key} value={column.key}>{column.label}</option>)}
      </select></label>
      {(() => {
        const column = settable.find(item => item.key === setter.field);
        return column ? <label>Value <FieldInput field={{ ...column, fieldname: column.key }} value={setter.value} onChange={value => setSetter({ ...setter, value })} /></label> : null;
      })()}
      <button type="submit" className="primary">Set on {plural(targetKeys.length, 'row')}</button>
      <button type="button" onClick={() => setSetter(null)}>Cancel</button>
    </form>}
    <div className="grid-scroll" ref={wrap} onKeyDown={onKeyDown} onFocus={onCellFocus} onCopy={onCopy} onPaste={onPaste} onMouseDown={onMouseDown} onMouseOver={onMouseOver}>
      <table className="grid" aria-label={`${doctype} records`} aria-rowcount={order.length}>
        <thead><tr>
          <th className="grid-rowhead"><input type="checkbox" aria-label="Select all rows" checked={allChecked}
            onChange={() => setChecked(allChecked ? new Set() : new Set(order.map(i => entries[i].key)))} /></th>
          {cols.map((column, c) => <th key={column.key} style={{ minWidth: width(column), width: width(column) }} className={column.pinned ? 'is-pinned' : ''}
            title={column.description || undefined}>
            <button type="button" tabIndex={-1} onClick={() => selectColumn(c)}>{column.label}{column.reqd ? <span className="reqd">*</span> : null}</button>
            <button type="button" tabIndex={-1} className={`grid-sort${sort?.key === column.key ? ' is-on' : ''}`} onClick={() => sortBy(column.key)}
              aria-label={`Sort by ${column.label}${sort?.key === column.key ? `, now ${sort.dir === 'asc' ? 'ascending' : 'descending'}` : ''}`}
              title={sort?.key === column.key ? (sort.dir === 'asc' ? 'Sorted A→Z; click for Z→A' : 'Sorted Z→A; click to clear') : 'Sort'}>{SORT_MARK[sort?.key === column.key ? sort.dir : ''] || '↕'}</button>
          </th>)}
        </tr></thead>
        <tbody>
          {order.map((i, r) => {
            const entry = entries[i];
            const range = bounds && r >= bounds.top && r <= bounds.bottom ? selectedRange : NO_RANGE;
            const run = runs.get(r);
            const row = <Row key={entry.key} entry={entry} number={i + 1} r={r} cols={cols} doctype={doctype} schema={schema} readOnly={readOnly}
              range={range} active={entry.key === selectedKey} checked={checked.has(entry.key)} level={recordLevel(index, entry.key)}
              issues={rowIssues.get(entry.key)?.issues} onEdit={onCellEdit} onCheck={toggleCheck} onSelect={onSelect}
              onTable={onTable} />;
            return run ? [<tr key={`group-${r}`} className="grid-group"><th colSpan={cols.length + 1} scope="rowgroup">
              {run.label} <span className="muted">· {plural(run.count, 'row')}</span></th></tr>, row] : row;
          })}
        </tbody>
      </table>
      {tip && tipAt && <div className="cell-tip" style={{ top: tipAt.top, left: tipAt.left }} role="note" aria-label={`${tip.column.label} details`}>
        <button type="button" className="icon cell-tip-close" aria-label="Close details" onClick={() => setHideTip(`${tip.entry.key}.${tip.column.key}`)}>×</button>
        {tip.messages.map((item, i) => <p key={i} className={`msg-${item.level}`}>{item.message}</p>)}
        {tip.conflict && <p>Changed in ERPNext to: <code>{shown(tip.conflict.theirs) || '(empty)'}</code></p>}
        {tip.changed && <p>Was: <code>{shown(tip.entry.base?.[tip.column.key]) || '(empty)'}</code>{' '}
          {!readOnly && <button type="button" className="link" onClick={() => onEdit([{ key: tip.entry.key, field: tip.column.key,
            value: structuredClone(tip.entry.base?.[tip.column.key]) ?? '' }], { label: 'Revert cell' })}>Revert</button>}</p>}
        <button type="button" className="link" onClick={() => onSelect(tip.entry.key, tip.column.key, true)}>Show in the record ›</button>
      </div>}
      {!order.length && <p className="grid-empty">{entries.length ? 'No rows match the filter.' : 'No records yet.'}</p>}
    </div>
    {((mode === 'wide' && !touch) || message || multi) && <p className="grid-status" role="status">{message || (multi ? 'Ctrl+C copies, Ctrl+V pastes, Ctrl+D fills down, Delete clears.' : 'Paste blocks from Excel or Google Sheets; rows past the end become new records.')}</p>}
  </div>;
}
