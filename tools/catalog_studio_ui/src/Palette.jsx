// The command palette (speed PDR K1) and the keyboard shortcuts sheet (K3). Loaded on first use.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Dialog } from './Dialog.jsx';
import { matchCommands, SHORTCUTS } from './palette-model.js';

/**
 * `commands`: [{ id, label, group, keywords, hint, disabled, run }]. Recipes and sets are read from
 * the site when the palette opens and turned into commands by `fromRecipes(rows)`.
 */
export function Palette({ api, commands, fromRecipes, onClose }) {
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const [recipes, setRecipes] = useState([]);
  const list = useRef(null);
  useEffect(() => {
    let live = true;
    api.recipeList().then(rows => { if (live) setRecipes(fromRecipes(rows)); }, () => {});
    return () => { live = false; };
  }, [api]); // eslint-disable-line react-hooks/exhaustive-deps
  const all = useMemo(() => [...commands, ...recipes], [commands, recipes]);
  const shown = useMemo(() => matchCommands(all, query), [all, query]);
  useEffect(() => { setCursor(0); }, [query]);
  useEffect(() => { list.current?.querySelector('.is-cursor')?.scrollIntoView?.({ block: 'nearest' }); }, [cursor]);
  const run = command => {
    if (!command || command.disabled) return;
    onClose();
    command.run();
  };
  const onKey = event => {
    if (event.key === 'ArrowDown') { event.preventDefault(); setCursor(at => Math.min(at + 1, shown.length - 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setCursor(at => Math.max(at - 1, 0)); }
    else if (event.key === 'Enter') { event.preventDefault(); run(shown[cursor]); }
  };
  return <Dialog title="Commands" wide={false} onClose={onClose}>
    <input type="search" className="palette-input" autoFocus aria-label="Type a command, recipe, set or record" placeholder="Type a tool, recipe, set, DocType or record…"
      value={query} onChange={event => setQuery(event.target.value)} onKeyDown={onKey}
      role="combobox" aria-expanded="true" aria-controls="palette-list" aria-activedescendant={shown[cursor] ? `cmd-${cursor}` : undefined} />
    <ul className="palette-list" id="palette-list" role="listbox" aria-label="Commands" ref={list}>
      {shown.map((command, i) => <li key={command.id} id={`cmd-${i}`} role="option" aria-selected={i === cursor} aria-disabled={command.disabled || undefined}
        className={`palette-item${i === cursor ? ' is-cursor' : ''}${command.disabled ? ' is-disabled' : ''}`}
        onMouseEnter={() => setCursor(i)} onClick={() => run(command)}>
        <span className="palette-label">{command.label}</span>
        <span className="muted small">{command.disabled && command.why ? command.why : command.hint || command.group}</span>
      </li>)}
      {!shown.length && <li className="muted palette-none">Nothing matches “{query}”.</li>}
    </ul>
  </Dialog>;
}

/** K3: every keyboard shortcut on one sheet. */
export function ShortcutsSheet({ onClose }) {
  return <Dialog title="Keyboard shortcuts" wide={false} onClose={onClose}>
    {SHORTCUTS.map(([group, rows]) => <section key={group}>
      <h3>{group}</h3>
      <table className="shortcuts"><tbody>{rows.map(([keys, what]) => <tr key={keys}><th scope="row"><kbd>{keys}</kbd></th><td>{what}</td></tr>)}</tbody></table>
    </section>)}
    <p className="muted small">On a Mac, Cmd stands for Ctrl.</p>
  </Dialog>;
}
