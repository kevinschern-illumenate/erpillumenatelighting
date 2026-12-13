import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FieldInput } from './FieldInput.jsx';
import { Menu, MenuItem, MenuSeparator } from './Layout.jsx';
import { parseTSV, rangeBounds, toTSV } from './grid-model.js';
import { clearRange, copyRange, duplicateRows, fillDown, insertRows, moveRow, pasteRows, removeRows } from './sheet-model.js';
import { setValue } from './changeset-model.js';
import { keepLocked } from './cells-model.js';
import {
  clampWidth, defaultSheetWidth, duplicateTicked, mergeView, moveRows, readSheetWidths, rowMatches, setColumn, tickRange, writeSheetWidths,
} from './sheet-view-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const FILTER_FROM = 8;
const TICK_W = 34;
const NUM_W = 44;
const LEAD_W = 170;
const ACTIONS_W = 40;
const storage = () => { try { return window.localStorage; } catch { return null; } };

const SheetRow = memo(function SheetRow({ row, i, r, total, cols, lead, readOnly, tickable, ticked, locked, range, messages, label, onCell, onRow, onFocusCell, onTick }) {
  const [left, right] = range;
  const reason = locked ? locked(row) : '';
  return <tr className={`${row.name ? '' : 'row-new'}${reason ? ' is-calculated' : ''}${ticked ? ' is-ticked' : ''}`} title={reason || undefined}>
    {tickable && <td className="sheet-tick">
      <input type="checkbox" aria-label={`Tick ${label} row ${i + 1}`} checked={ticked} disabled={Boolean(reason)}
        onChange={event => onTick(i, event.nativeEvent.shiftKey)} />
    </td>}
    <td className="sheet-num">
      <button type="button" className="link" tabIndex={-1} aria-label={`Open ${label} row ${i + 1}`} title="Open this row: every field at full width"
        onClick={() => onRow('open', i)}>{i + 1}</button>
    </td>
    {lead && <td className="sheet-lead">{lead.render(row, i)}</td>}
    {cols.map((column, c) => {
      const found = messages?.filter(message => message.field === column.key) || [];
      return <td key={column.key} data-r={r} data-c={c} className={`${found.length ? 'has-error' : ''}${c >= left && c <= right ? ' in-range' : ''}`}
        title={found.map(message => message.message).join('\n') || undefined} onFocus={() => onFocusCell(r, c)}>
        <FieldInput field={{ ...column, fieldname: column.key }} value={row[column.key]} row={row} compact readOnly={readOnly || column.readOnly || Boolean(reason)}
          label={`${column.label}, ${label} row ${i + 1}`} onChange={value => onCell(i, column.key, value)} />
      </td>;
    })}
    {!readOnly && <td className="sheet-actions">
      <Menu label="⋯" ariaLabel={`Row ${i + 1} actions`} className="row-menu">
        <MenuItem onClick={() => onRow('open', i)}>Open row</MenuItem>
        {!reason && <>
          <MenuSeparator />
          <MenuItem onClick={() => onRow('above', i)}>Insert row above</MenuItem>
          <MenuItem onClick={() => onRow('below', i)}>Insert row below</MenuItem>
          <MenuItem onClick={() => onRow('duplicate', i)}>Duplicate row</MenuItem>
          <MenuSeparator />
          <MenuItem disabled={i === 0} onClick={() => onRow('up', i)}>Move up</MenuItem>
          <MenuItem disabled={i === total - 1} onClick={() => onRow('down', i)}>Move down</MenuItem>
          <MenuSeparator />
          <MenuItem onClick={() => onRow('remove', i)}>Remove row</MenuItem>
        </>}
      </Menu>
    </td>}
  </tr>;
});

const NO_RANGE = [-1, -2];

/** A column heading with a handle that resizes it: drag (mouse, pen or finger), arrow keys, double-click resets. */
function SheetHead({ column, width, onResize, onReset }) {
  const start = useRef(null);
  return <th scope="col" title={column.label}>
    <span className="sheet-head-label">{column.label}{column.reqd ? <span className="reqd">*</span> : null}</span>
    <span className="col-resize" role="separator" aria-orientation="vertical" tabIndex={0} aria-label={`Resize ${column.label} column`}
      aria-valuenow={width} aria-valuemin={48} title="Drag to resize; double-click resets"
      onPointerDown={event => { event.preventDefault(); event.currentTarget.setPointerCapture?.(event.pointerId); start.current = { x: event.clientX, width }; }}
      onPointerMove={event => { if (start.current) onResize(column.key, start.current.width + event.clientX - start.current.x, false); }}
      onPointerUp={event => { if (start.current) onResize(column.key, start.current.width + event.clientX - start.current.x, true); start.current = null; }}
      onPointerCancel={() => { start.current = null; }}
      onDoubleClick={() => onReset(column.key)}
      onKeyDown={event => {
        const step = event.shiftKey ? 60 : 20;
        if (event.key === 'ArrowRight') { event.preventDefault(); onResize(column.key, width + step, true); }
        if (event.key === 'ArrowLeft') { event.preventDefault(); onResize(column.key, width - step, true); }
      }} />
  </th>;
}

/** One row with every field at full width (the whole row, on a narrow screen too), with ‹ › to the next. */
function RowCard({ list, at, order, cols, lead, readOnly, locked, label, onCell, onRow, onMove, onClose }) {
  const row = list[at];
  const box = useRef(null);
  useEffect(() => { box.current?.querySelector('input, select, textarea, button')?.focus({ preventScroll: true }); }, [at]);
  if (!row) return null;
  const reason = locked ? locked(row) : '';
  const position = order.indexOf(at);
  return <div className="sheet-card-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="sheet-card" role="dialog" aria-modal="true" aria-label={`${label} row ${at + 1}`} ref={box}
      onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); onClose(); } }}>
      <header>
        <button type="button" className="icon" aria-label="Previous row" disabled={position <= 0} onClick={() => onMove(order[position - 1])}>‹</button>
        <h3>{label} · row {at + 1} <span className="muted small">of {list.length}</span></h3>
        <button type="button" className="icon" aria-label="Next row" disabled={position < 0 || position >= order.length - 1} onClick={() => onMove(order[position + 1])}>›</button>
        <button type="button" className="icon" aria-label="Close row" onClick={onClose}>×</button>
      </header>
      {reason && <p className="muted small">{reason}</p>}
      <div className="sheet-card-fields">
        {lead && <label className="stack"><span>{lead.header}</span>{lead.render(row, at)}</label>}
        {cols.map(column => <label key={column.key} className="stack">
          <span>{column.label}{column.reqd ? <span className="reqd">*</span> : null}</span>
          <FieldInput field={{ ...column, fieldname: column.key }} value={row[column.key]} row={row} readOnly={readOnly || column.readOnly || Boolean(reason)}
            label={`${column.label}, ${label} row ${at + 1}`} onChange={value => onCell(at, column.key, value)} />
        </label>)}
      </div>
      {!readOnly && !reason && <footer>
        <button type="button" onClick={() => onRow('duplicate', at)}>Duplicate row</button>
        <button type="button" onClick={() => { onRow('remove', at); onClose(); }}>Remove row</button>
        <span className="grid-tools-gap" />
        <button type="button" className="primary" onClick={onClose}>Done</button>
      </footer>}
    </div>
  </div>;
}

/**
 * A child table edited like the grid (speed PDR A1): click or tab into a cell, Shift+↑/↓ or
 * Shift+click to select a block, paste from Excel (rows past the end are added), Ctrl/Cmd+C copies
 * a block, Ctrl/Cmd+D fills down, Delete clears, Enter moves down. Each row's ⋯ inserts, duplicates,
 * moves or removes it. `lead` adds a first column (the record, when one table spans many records).
 * `issues` are [{ index, field, message }].
 *
 * For long tables and small screens: tick rows to remove, duplicate, move or set a column on them
 * at once; filter the rows; resize columns (kept per `layoutKey` on this device); open a row to see
 * every field at full width; or show the whole table full screen.
 */
export function SheetTable({ rows, cols, readOnly = false, onChange, issues = [], label = 'table', lead = null, blank = () => ({}), tools = null, locked = null, layoutKey = '' }) {
  const [sel, setSel] = useState(null);
  const [many, setMany] = useState('5');
  const [filter, setFilter] = useState('');
  const [ticked, setTicked] = useState(() => new Set());
  const [full, setFull] = useState(false);
  const [card, setCard] = useState(null);
  const [setter, setSetter] = useState(null);
  const widthKey = layoutKey || label;
  const [widths, setWidths] = useState(() => readSheetWidths(storage(), widthKey));
  const shift = useRef(false);
  const box = useRef(null);
  const lastTick = useRef(null);
  const list = Array.isArray(rows) ? rows : [];
  const tickable = !readOnly;
  // Rows as shown: their indices in `list`. The selection (data-r) counts shown rows.
  const order = useMemo(() => list.map((_, i) => i).filter(i => rowMatches(list[i], filter, cols)), [list, filter, cols]);
  const view = useMemo(() => order.map(i => list[i]), [order, list]);
  const filtered = order.length !== list.length;
  const b = rangeBounds(sel);
  const multi = b && (b.bottom > b.top || b.right > b.left);
  const byRow = new Map();
  for (const issue of issues) {
    if (!byRow.has(issue.index)) byRow.set(issue.index, []);
    byRow.get(issue.index).push(issue);
  }
  // Ticks name rows by index: when rows come or go, they start over.
  useEffect(() => { setTicked(new Set()); }, [list.length]);
  useEffect(() => { setWidths(readSheetWidths(storage(), widthKey)); }, [widthKey]);
  useEffect(() => {
    if (!full) return undefined;
    const close = event => { if (event.key === 'Escape' && card === null) { event.stopPropagation(); setFull(false); } };
    window.addEventListener('keydown', close, true);
    return () => window.removeEventListener('keydown', close, true);
  }, [full, card]);

  const widthOf = column => widths[column.key] || defaultSheetWidth(column);
  const total = (tickable ? TICK_W : 0) + NUM_W + (lead ? LEAD_W : 0) + cols.reduce((sum, column) => sum + widthOf(column), 0) + (readOnly ? 0 : ACTIONS_W);
  const resize = (key, width, done) => setWidths(previous => {
    const next = { ...previous, [key]: clampWidth(width) };
    if (done) writeSheetWidths(storage(), widthKey, next);
    return next;
  });
  const resetWidth = key => setWidths(previous => {
    const next = { ...previous };
    delete next[key];
    writeSheetWidths(storage(), widthKey, next);
    return next;
  });
  const resetAll = () => { setWidths({}); writeSheetWidths(storage(), widthKey, {}); };

  const commit = (next, at = null) => {
    onChange(next);
    if (at) setSel(at);
  };
  // A paste, fill or clear works on the rows shown and is put back into the whole table.
  const inView = op => keepLocked(list, mergeView(list, order, op(view)), locked);
  const onCell = (i, key, value) => onChange(list.map((row, at) => (at === i ? setValue(row, key, value) : row)));
  const onRow = (action, i) => {
    if (action === 'open') { setCard(i); return; }
    if (action === 'above') commit(insertRows(list, i, 1, blank(i)));
    if (action === 'below') commit(insertRows(list, i + 1, 1, blank(i)));
    if (action === 'duplicate') commit(duplicateRows(list, [i]));
    if (action === 'up') commit(moveRow(list, i, i - 1));
    if (action === 'down') commit(moveRow(list, i, i + 1));
    if (action === 'remove') commit(removeRows(list, [i]), null);
  };
  const onFocusCell = (r, c) => {
    setSel(previous => (shift.current && previous ? { ...previous, fr: r, fc: c } : { ar: r, ac: c, fr: r, fc: c }));
  };
  const latest = useRef(null);
  latest.current = { order, list, locked };
  const onTick = useCallback((i, withShift) => setTicked(previous => {
    const { order: shown, list: all, locked: lock } = latest.current;
    const next = new Set(previous);
    const on = !next.has(i);
    const span = withShift && lastTick.current !== null ? tickRange(shown, lastTick.current, i) : [i];
    for (const at of span) {
      if (on && !(lock && lock(all[at]))) next.add(at);
      else next.delete(at);
    }
    lastTick.current = i;
    return next;
  }), []);
  const tickedList = [...ticked].filter(i => i < list.length).sort((a, b2) => a - b2);
  const tickableShown = order.filter(i => !(locked && locked(list[i])));
  const allTicked = tickableShown.length > 0 && tickableShown.every(i => ticked.has(i));
  const bulk = action => {
    if (!tickedList.length) return;
    if (action === 'remove') commit(removeRows(list, tickedList));
    if (action === 'duplicate') commit(duplicateTicked(list, tickedList));
    if (action === 'top' || action === 'bottom') commit(moveRows(list, tickedList, action));
    setTicked(new Set());
    setSel(null);
  };
  const settable = cols.filter(column => !column.readOnly);
  const applySetter = event => {
    event.preventDefault();
    if (!setter?.key) return;
    commit(setColumn(list, tickedList, setter.key, setter.value ?? '', locked));
    setSetter(null);
  };

  const focusCell = (r, c) => {
    const td = box.current?.querySelector(`td[data-r="${r}"][data-c="${c}"]`);
    td?.querySelector('input, select, textarea, button')?.focus();
  };
  const onKeyDown = event => {
    shift.current = event.shiftKey;
    if (!sel || event.target.closest?.('.sheet-card')) return;
    const mod = event.ctrlKey || event.metaKey;
    const tag = event.target.tagName;
    if (mod && event.key.toLowerCase() === 'd' && !readOnly) { event.preventDefault(); commit(inView(rowsShown => fillDown(rowsShown, cols, sel))); return; }
    if ((event.key === 'Delete' || event.key === 'Backspace') && multi && !readOnly) { event.preventDefault(); commit(inView(rowsShown => clearRange(rowsShown, cols, sel))); return; }
    const vertical = event.key === 'ArrowDown' || event.key === 'ArrowUp' || (event.key === 'Enter' && tag !== 'TEXTAREA' && tag !== 'SELECT' && tag !== 'BUTTON');
    if (vertical && !mod && tag !== 'TEXTAREA') {
      const down = event.key !== 'ArrowUp';
      const r = Math.max(0, Math.min(order.length - 1, sel.fr + (down ? 1 : -1)));
      if (r === sel.fr) return;
      event.preventDefault();
      if (event.shiftKey && event.key !== 'Enter') setSel({ ...sel, fr: r });
      else { setSel({ ar: r, ac: sel.fc, fr: r, fc: sel.fc }); focusCell(r, sel.fc); }
    }
  };
  const onCopy = event => {
    if (!multi) return;
    event.preventDefault();
    event.clipboardData.setData('text/plain', toTSV(copyRange(view, cols, sel)));
  };
  const onPaste = event => {
    if (readOnly || !sel || event.target.closest?.('.sheet-card')) return;
    const text = event.clipboardData?.getData('text/plain') ?? '';
    if (!multi && !/[\t\n]/.test(text.replace(/\n$/, ''))) return; // One value: the cell takes it.
    event.preventDefault();
    let changed = 0;
    const next = inView(rowsShown => {
      const result = pasteRows(rowsShown, cols, { r: b.top, c: b.left }, parseTSV(text), blank);
      changed = result.changed;
      return result.rows;
    });
    if (changed) commit(next);
  };
  const addMany = () => {
    const count = Math.max(1, Math.min(200, Number.parseInt(many, 10) || 1));
    commit(insertRows(list, list.length, count, blank(list.length)));
  };
  const selectedRows = b ? order.slice(b.top, b.bottom + 1) : [];

  return <div className={`sheet${full ? ' is-full' : ''}`} ref={box} onKeyDown={onKeyDown} onKeyUp={event => { shift.current = event.shiftKey; }}
    role={full ? 'dialog' : undefined} aria-modal={full ? 'true' : undefined} aria-label={full ? `${label}, full screen` : undefined}
    onMouseDown={event => { shift.current = event.shiftKey; }} onCopy={onCopy} onPaste={onPaste}>
    <div className="sheet-head">
      {full && <strong className="sheet-title">{label}</strong>}
      {(list.length >= FILTER_FROM || filter) && <input type="search" className="sheet-filter" aria-label={`Filter ${label} rows`} placeholder="Filter rows"
        value={filter} onChange={event => { setFilter(event.target.value); setSel(null); }} />}
      <span className="muted small">{filtered ? `${order.length} of ${plural(list.length, 'row')}` : plural(list.length, 'row')}</span>
      <span className="grid-tools-gap" />
      {Object.keys(widths).length > 0 && <button type="button" className="link small" onClick={resetAll}>Reset column widths</button>}
      <button type="button" className="sheet-full-toggle" aria-pressed={full} onClick={() => { setFull(!full); setCard(null); }}
        title={full ? 'Back to the record (Esc)' : 'Show this table full screen'}>{full ? 'Exit full screen' : '⤢ Full screen'}</button>
    </div>
    {tickedList.length > 0 && <div className="sheet-bulk" role="toolbar" aria-label={`Ticked ${label} rows`}>
      <strong>{plural(tickedList.length, 'row')} ticked</strong>
      <button type="button" onClick={() => bulk('remove')}>Remove {plural(tickedList.length, 'row')}</button>
      <button type="button" onClick={() => bulk('duplicate')}>Duplicate</button>
      <button type="button" onClick={() => bulk('top')}>Move to top</button>
      <button type="button" onClick={() => bulk('bottom')}>Move to bottom</button>
      {settable.length > 0 && <button type="button" onClick={() => setSetter({ key: settable[0].key, value: '' })}>Set a column…</button>}
      <button type="button" className="link" onClick={() => setTicked(new Set())}>Untick all</button>
    </div>}
    {setter && tickedList.length > 0 && <form className="sheet-setter" onSubmit={applySetter}>
      <label>Column <select aria-label="Column to set" value={setter.key} onChange={event => setSetter({ key: event.target.value, value: '' })}>
        {settable.map(column => <option key={column.key} value={column.key}>{column.label}</option>)}
      </select></label>
      {(() => {
        const column = settable.find(item => item.key === setter.key);
        return column ? <label>Value <FieldInput field={{ ...column, fieldname: column.key }} value={setter.value} label="Value to set"
          onChange={value => setSetter({ ...setter, value })} /></label> : null;
      })()}
      <button type="submit" className="primary">Set on {plural(tickedList.length, 'row')}</button>
      <button type="button" onClick={() => setSetter(null)}>Cancel</button>
    </form>}
    <div className="sheet-scroll">
      <table className="sheet-table" aria-label={label} style={{ width: total }}>
        <colgroup>
          {tickable && <col style={{ width: TICK_W }} />}
          <col style={{ width: NUM_W }} />
          {lead && <col style={{ width: LEAD_W }} />}
          {cols.map(column => <col key={column.key} style={{ width: widthOf(column) }} />)}
          {!readOnly && <col style={{ width: ACTIONS_W }} />}
        </colgroup>
        <thead><tr>
          {tickable && <th className="sheet-tick"><input type="checkbox" aria-label={`Tick every ${label} row shown`} checked={allTicked} disabled={!tickableShown.length}
            onChange={() => setTicked(allTicked ? new Set() : new Set(tickableShown))} /></th>}
          <th className="sheet-num">#</th>
          {lead && <th>{lead.header}</th>}
          {cols.map(column => <SheetHead key={column.key} column={column} width={widthOf(column)} onResize={resize} onReset={resetWidth} />)}
          {!readOnly && <th className="sheet-actions" />}
        </tr></thead>
        <tbody>{order.map((i, r) => <SheetRow key={i} row={list[i]} i={i} r={r} total={list.length} cols={cols} lead={lead} readOnly={readOnly}
          tickable={tickable} ticked={ticked.has(i)} locked={locked}
          range={b && r >= b.top && r <= b.bottom ? [b.left, b.right] : NO_RANGE} messages={byRow.get(i)} label={label}
          onCell={onCell} onRow={onRow} onFocusCell={onFocusCell} onTick={onTick} />)}</tbody>
      </table>
    </div>
    {!list.length && <p className="muted">No rows.</p>}
    {list.length > 0 && !order.length && <p className="muted">No rows match the filter.</p>}
    {!readOnly && <div className="sheet-tools">
      <button type="button" onClick={() => commit(insertRows(list, list.length, 1, blank(list.length)))}>+ Add row</button>
      <span className="sheet-many"><input type="number" min="1" max="200" aria-label={`Rows to add to ${label}`} value={many} onChange={event => setMany(event.target.value)} />
        <button type="button" onClick={addMany}>Add rows</button></span>
      {multi && selectedRows.length > 1 && <>
        <button type="button" onClick={() => commit(duplicateRows(list, selectedRows))}>Duplicate {plural(selectedRows.length, 'row')}</button>
        <button type="button" onClick={() => { commit(removeRows(list, selectedRows)); setSel(null); }}>Remove {plural(selectedRows.length, 'row')}</button>
      </>}
      {tools}
      <span className="muted small sheet-hint">{multi ? 'Ctrl/Cmd+C copies, Ctrl/Cmd+D fills down, Delete clears.' : 'Tick rows to change many at once; tap a row number to see the whole row.'}</span>
    </div>}
    {card !== null && <RowCard list={list} at={card} order={order} cols={cols} lead={lead} readOnly={readOnly} locked={locked} label={label}
      onCell={onCell} onRow={onRow} onMove={setCard} onClose={() => setCard(null)} />}
  </div>;
}
