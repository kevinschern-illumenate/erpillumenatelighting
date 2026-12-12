import { createContext, useContext, useEffect, useId, useRef, useState } from 'react';
import { LONG_TEXT_TYPES, NUMERIC_TYPES, parseNumber } from './grid-model.js';

/**
 * Link suggestions for every Link input: `search(target, txt, signal)` resolves to names (ERPNext
 * records plus new records in the changeset). Provided by the App.
 */
export const LinkContext = createContext({ search: async () => [] });

const shown = value => (value === undefined || value === null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value));

/** Numbers keep what is typed ("1.50", "2.") while focused and store the parsed value. */
function NumberInput({ value, onChange, ...props }) {
  const [draft, setDraft] = useState(null);
  const text = draft && draft.value === value ? draft.text : shown(value);
  return <input {...props} type="text" inputMode="decimal" value={text}
    onChange={event => {
      const parsed = parseNumber(event.target.value);
      setDraft({ text: event.target.value, value: parsed === '' ? undefined : parsed });
      onChange(parsed);
    }}
    onBlur={() => setDraft(null)} />;
}

/** A text input that suggests names of `target` records as you type (debounced, cancellable). */
function LinkInput({ target, value, onChange, ...props }) {
  const { search } = useContext(LinkContext);
  const id = `link${useId().replace(/[^a-zA-Z0-9]/g, '')}`;
  const [options, setOptions] = useState(null);
  const timer = useRef(null);
  const abort = useRef(null);
  const lookup = text => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      abort.current?.abort();
      const controller = new AbortController();
      abort.current = controller;
      search(target, text, controller.signal).then(names => {
        if (!controller.signal.aborted) setOptions(names);
      }).catch(() => {});
    }, 200);
  };
  useEffect(() => () => { clearTimeout(timer.current); abort.current?.abort(); }, []);
  return <>
    <input {...props} type="text" value={shown(value)} list={options ? id : undefined} autoComplete="off"
      onFocus={event => { lookup(event.target.value); props.onFocus?.(event); }}
      onChange={event => { onChange(event.target.value); lookup(event.target.value); }} />
    {options && <datalist id={id}>{options.map(name => <option key={name} value={name} />)}</datalist>}
  </>;
}

/**
 * One field's control. `compact` renders long text as a one-line input (the grid); the inspector
 * gets a textarea. Read-only fields render as text.
 */
export function FieldInput({ field, value, onChange, readOnly = false, compact = false, row = null, label, ...props }) {
  const aria = label || field.label || field.fieldname;
  if (readOnly) {
    return <span className="field-text" aria-label={aria} title={shown(value)} {...props}>{field.fieldtype === 'Check' ? (value ? '✓' : '—') : shown(value) || '—'}</span>;
  }
  if (field.fieldtype === 'Check') {
    return <input {...props} type="checkbox" aria-label={aria} checked={Boolean(value) && value !== '0'}
      onChange={event => onChange(event.target.checked ? 1 : 0)} />;
  }
  if (field.fieldtype === 'Select') {
    const choices = String(field.options || '').split('\n').filter(Boolean);
    const text = shown(value);
    return <select {...props} aria-label={aria} value={text} onChange={event => onChange(event.target.value)}>
      <option value="">—</option>
      {text && !choices.includes(text) && <option value={text}>{text} (not an option)</option>}
      {choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
    </select>;
  }
  if (NUMERIC_TYPES.has(field.fieldtype)) {
    return <NumberInput {...props} aria-label={aria} value={value} onChange={onChange} />;
  }
  if (field.fieldtype === 'Link' || field.fieldtype === 'Dynamic Link') {
    const target = field.fieldtype === 'Link' ? field.options : row?.[field.options];
    if (target) return <LinkInput {...props} aria-label={aria} target={target} value={value} onChange={onChange} />;
  }
  if (LONG_TEXT_TYPES.has(field.fieldtype) && !compact) {
    return <textarea {...props} aria-label={aria} rows={field.fieldtype === 'Small Text' ? 2 : 4} value={shown(value)}
      onChange={event => onChange(event.target.value)} />;
  }
  const type = field.fieldtype === 'Date' ? 'date' : field.fieldtype === 'Color' ? 'text' : 'text';
  return <input {...props} type={type} aria-label={aria} value={shown(value)} onChange={event => onChange(event.target.value)} />;
}

export { shown };
