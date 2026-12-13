// The modal frame every Studio dialog uses. It lives on its own so lazy-loaded dialogs share it
// with the main bundle (speed PDR SD5).
export function Dialog({ label, title, wide = true, busy = false, onClose, children, footer, tools }) {
  return <div className="dialog-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <div className={`dialog${wide ? ' dialog-wide' : ''}`} role="dialog" aria-modal="true" aria-label={label || title}
      onKeyDown={event => event.key === 'Escape' && !busy && onClose()}>
      <header><h2>{title}</h2><button type="button" className="icon" aria-label="Close" disabled={busy} onClick={onClose}>×</button></header>
      {tools && <div className="dialog-tools">{tools}</div>}
      <div className="dialog-body">{children}</div>
      {footer && <footer>{footer}</footer>}
    </div>
  </div>;
}
