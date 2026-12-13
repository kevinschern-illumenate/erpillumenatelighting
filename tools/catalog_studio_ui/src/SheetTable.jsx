import { memo, useRef, useState } from 'react';
import { FieldInput } from './FieldInput.jsx';
import { Menu, MenuItem, MenuSeparator } from './Layout.jsx';
import { parseTSV, rangeBounds, toTSV } from './grid-model.js';
import { clearRange, copyRange, duplicateRows, fillDown, insertRows, moveRow, pasteRows, removeRows } from './sheet-model.js';
import { setValue } from './changeset-model.js';
import { keepLocked } from './cells-model.js';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

const SheetRow = memo(function SheetRow({ row, i, total, cols, lead, readOnly, locked, range, messages, label, onCell, onRow, onFocusCell }) {
  const [left, right] = range;
  const reason = locked ? locked(row) : '';
  return <tr className={`${row.name ? '' : 'row-new'}${reason ? ' is-calculated' : ''}`} title={reason || undefined}>
    <td className="muted sheet-num">{i + 1}</td>
    {lead && <td className="sheet-lead">{lead.render(row, i)}</td>}
    {cols.map((column, c) => {
      const path = `${column.key}`;
      const found = messages?.filter(message => message.field === path) || [];
      return <td key={column.key} data-r={i} data-c={c} className={`${found.length ? 'has-error' : ''}${c >= left && c <= right ? ' in-range' : ''}`}
        title={found.map(message => message.message).join('\n') || undefined} onFocus={event => onFocusCell(i, c, event)}>
        <FieldInput field={{ ...column, fieldname: column.key }} value={row[column.key]} row={row} compact readOnly={readOnly || column.readOnly || Boolean(reason)}
          label={`${column.label}, ${label} row ${i + 1}`} onChange={value => onCell(i, column.key, value)} />
      </td>;
    })}
    {!readOnly && reason && <td className="sheet-actions"><span className="muted small" aria-label={reason}>calc</span></td>}
    {!readOnly && !reason && <td className="sheet-actions">
      <Menu label="⋯" ariaLabel={`Row ${i + 1} actions`} className="row-menu">
        <MenuItem onClick={() => onRow('above', i)}>Insert row above</MenuItem>
        <MenuItem onClick={() => onRow('below', i)}>Insert row below</MenuItem>
        <MenuItem onClick={() => onRow('duplicate', i)}>Duplicate row</MenuItem>
        <MenuSeparator />
        <MenuItem disabled={i === 0} onClick={() => onRow('up', i)}>Move up</MenuItem>
        <MenuItem disabled={i === total - 1} onClick={() => onRow('down', i)}>Move down</MenuItem>
        <MenuSeparator />
        <MenuItem onClick={() => onRow('remove', i)}>Remove row</MenuItem>
      </Menu>
    </td>}
  </tr>;
});

const NO_RANGE = [-1, -2];

/**
 * A child table edited like the grid (speed PDR A1): click or tab into a cell, Shift+↑/↓ or
 * Shift+click to select a block, paste from Excel (rows past the end are added), Ctrl/Cmd+C copies
 * a block, Ctrl/Cmd+D fills down, Delete clears, Enter moves down. Each row's ⋯ inserts, duplicates,
 * moves or removes it. `lead` adds a first column (the record, when one table spans many records).
 * `issues` are [{ index, field, message }].
 */
export function SheetTable({ rows, cols, readOnly = false, onChange, issues = [], label = 'table', lead = null, blank = () => ({}), tools = null, locked = null }) {
  const [sel, setSel] = useState(null);
  const [many, setMany] = useState('5');
  const shift = useRef(false);
  const box = useRef(null);
  const list = Array.isArray(rows) ? rows : [];
  const b = rangeBounds(sel);
  const multi = b && (b.bottom > b.top || b.right > b.left);
  const byRow = new Map();
  for (const issue of issues) {
    if (!byRow.has(issue.index)) byRow.set(issue.index, []);
    byRow.get(issue.index).push(issue);
  }

  const commit = (next, at = null) => {
    onChange(next);
    if (at) setSel(at);
  };
  const onCell = (i, key, value) => onChange(list.map((row, at) => (at === i ? setValue(row, key, value) : row)));
  const onRow = (action, i) => {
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
  const focusCell = (r, c) => {
    const td = box.current?.querySelector(`td[data-r="${r}"][data-c="${c}"]`);
    td?.querySelector('input, select, textarea, button')?.focus();
  };
  const onKeyDown = event => {
    shift.current = event.shiftKey;
    if (!sel) return;
    const mod = event.ctrlKey || event.metaKey;
    const tag = event.target.tagName;
    if (mod && event.key.toLowerCase() === 'd' && !readOnly) { event.preventDefault(); commit(keepLocked(list, fillDown(list, cols, sel), locked)); return; }
    if ((event.key === 'Delete' || event.key === 'Backspace') && multi && !readOnly) { event.preventDefault(); commit(keepLocked(list, clearRange(list, cols, sel), locked)); return; }
    const vertical = event.key === 'ArrowDown' || event.key === 'ArrowUp' || (event.key === 'Enter' && tag !== 'TEXTAREA' && tag !== 'SELECT' && tag !== 'BUTTON');
    if (vertical && !mod && tag !== 'TEXTAREA') {
      const down = event.key !== 'ArrowUp';
      const r = Math.max(0, Math.min(list.length - 1, sel.fr + (down ? 1 : -1)));
      if (r === sel.fr) return;
      event.preventDefault();
      if (event.shiftKey && event.key !== 'Enter') setSel({ ...sel, fr: r });
      else { setSel({ ar: r, ac: sel.fc, fr: r, fc: sel.fc }); focusCell(r, sel.fc); }
    }
  };
  const onCopy = event => {
    if (!multi) return;
    event.preventDefault();
    event.clipboardData.setData('text/plain', toTSV(copyRange(list, cols, sel)));
  };
  const onPaste = event => {
    if (readOnly || !sel) return;
    const text = event.clipboardData?.getData('text/plain') ?? '';
    if (!multi && !/[\t\n]/.test(text.replace(/\n$/, ''))) return; // One value: the cell takes it.
    event.preventDefault();
    const { rows: next, changed } = pasteRows(list, cols, { r: b.top, c: b.left }, parseTSV(text), blank);
    if (changed) commit(keepLocked(list, next, locked));
  };
  const addMany = () => {
    const count = Math.max(1, Math.min(200, Number.parseInt(many, 10) || 1));
    commit(insertRows(list, list.length, count, blank(list.length)));
  };
  const selectedRows = b ? Array.from({ length: b.bottom - b.top + 1 }, (_, k) => b.top + k) : [];

  return <div className="sheet" ref={box} onKeyDown={onKeyDown} onKeyUp={event => { shift.current = event.shiftKey; }}
    onMouseDown={event => { shift.current = event.shiftKey; }} onCopy={onCopy} onPaste={onPaste}>
    <div className="sheet-scroll">
      <table className="sheet-table" aria-label={label}>
        <thead><tr><th>#</th>{lead && <th>{lead.header}</th>}{cols.map(column => <th key={column.key}>{column.label}{column.reqd ? <span className="reqd">*</span> : null}</th>)}
          {!readOnly && <th />}</tr></thead>
        <tbody>{list.map((row, i) => <SheetRow key={i} row={row} i={i} total={list.length} cols={cols} lead={lead} readOnly={readOnly} locked={locked}
          range={b && i >= b.top && i <= b.bottom ? [b.left, b.right] : NO_RANGE} messages={byRow.get(i)} label={label}
          onCell={onCell} onRow={onRow} onFocusCell={onFocusCell} />)}</tbody>
      </table>
    </div>
    {!list.length && <p className="muted">No rows.</p>}
    {!readOnly && <div className="sheet-tools">
      <button type="button" onClick={() => commit(insertRows(list, list.length, 1, blank(list.length)))}>+ Add row</button>
      <span className="sheet-many"><input type="number" min="1" max="200" aria-label={`Rows to add to ${label}`} value={many} onChange={event => setMany(event.target.value)} />
        <button type="button" onClick={addMany}>Add rows</button></span>
      {multi && selectedRows.length > 1 && <>
        <button type="button" onClick={() => commit(duplicateRows(list, selectedRows))}>Duplicate {plural(selectedRows.length, 'row')}</button>
        <button type="button" onClick={() => { commit(removeRows(list, selectedRows)); setSel(null); }}>Remove {plural(selectedRows.length, 'row')}</button>
      </>}
      {tools}
      <span className="muted small sheet-hint">{multi ? 'Ctrl/Cmd+C copies, Ctrl/Cmd+D fills down, Delete clears.' : 'Paste from Excel; Shift+click selects a block.'}</span>
    </div>}
  </div>;
}
