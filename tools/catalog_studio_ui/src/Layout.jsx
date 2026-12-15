import { useEffect, useRef, useState } from 'react';
import { clampInspector, FONT_STEPS } from './layout-model.js';

/**
 * A button that opens a menu below it. Choosing an item closes it; controls marked
 * `data-keep` (the text size buttons) leave it open. Tapping outside or Escape closes it.
 */
export function Menu({ label, ariaLabel, className = '', children }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = event => { if (!box.current?.contains(event.target)) setOpen(false); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [open]);
  return <div className={`menu ${className}`} ref={box} onKeyDown={event => { if (event.key === 'Escape') setOpen(false); }}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
    <button type="button" aria-haspopup="menu" aria-expanded={open} aria-label={ariaLabel} title={ariaLabel} onClick={() => setOpen(!open)}>{label}</button>
    {open && <ul className="menu-list" role="menu" onClick={event => {
      const target = event.target.closest('button, a');
      if (target && !target.closest('[data-keep]')) setOpen(false);
    }}>{children}</ul>}
  </div>;
}

export function MenuItem({ onClick, disabled = false, children, title }) {
  return <li><button type="button" role="menuitem" disabled={disabled} title={title} onClick={onClick}>{children}</button></li>;
}

export const MenuSeparator = () => <li className="menu-sep" role="separator" />;

/** Aa: four text sizes for the whole Studio, remembered on this device (tablet PDR 4.4). */
export function TextSize({ size, onChange }) {
  return <li className="text-size" role="group" aria-label="Text size" data-keep>
    <span className="muted">Text size</span>
    <span className="segmented">{FONT_STEPS.map(step => <button key={step.size} type="button" aria-pressed={size === step.size}
      className={size === step.size ? 'is-active' : ''} title={`${step.label} (${step.size} px)`} aria-label={`${step.label} text`}
      style={{ fontSize: `${step.size}px` }} onClick={() => onChange(step.size)}>A</button>)}</span>
  </li>;
}

/**
 * The handle between the grid and the Inspector: drag (mouse, pen or touch), arrow keys
 * (20 px a press) or double-click to reset. `onDrag` follows the pointer; `onResize` is the end.
 */
export function Splitter({ width, total, onDrag, onResize, onReset }) {
  const start = useRef(null);
  const last = useRef(width);
  const move = event => {
    if (!start.current) return;
    last.current = clampInspector(start.current.width + (start.current.x - event.clientX), total);
    onDrag(last.current);
  };
  const end = () => {
    if (!start.current) return;
    start.current = null;
    onResize(last.current);
  };
  return <div className="splitter" role="separator" aria-orientation="vertical" aria-label="Resize the inspector"
    aria-valuenow={width} tabIndex={0} title="Drag to resize; double-click to reset"
    onPointerDown={event => {
      event.preventDefault();
      event.currentTarget.setPointerCapture?.(event.pointerId);
      start.current = { x: event.clientX, width };
      last.current = width;
    }}
    onPointerMove={move} onPointerUp={end} onPointerCancel={end} onDoubleClick={onReset}
    onKeyDown={event => {
      if (event.key === 'ArrowLeft') { event.preventDefault(); onResize(clampInspector(width + 20, total)); }
      if (event.key === 'ArrowRight') { event.preventDefault(); onResize(clampInspector(width - 20, total)); }
    }} />;
}

/** The Explorer as an overlay with a scrim (medium and narrow layouts). */
export function Drawer({ onClose, children }) {
  useEffect(() => {
    const onKey = event => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return <div className="drawer-scrim" role="presentation" onPointerDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="drawer" role="dialog" aria-modal="true" aria-label="DocTypes">{children}</div>
  </div>;
}
