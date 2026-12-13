// Frappe `depends_on` conditions, read without running them as code (tablet PDR 4.3.5, TD4).
// A small parser handles the forms catalog DocTypes use: a bare fieldname, or `eval:` with
// doc.field, literals, arrays, == != === !== < > <= >=, && || !, parentheses, in_list(list, value)
// and [..].includes(value). Anything else is "unknown" (null), and an unknown condition shows the
// field: a field Desk would show is never hidden.

class Unknown extends Error {}

const TOKEN = /\s*(?:(===|!==|==|!=|<=|>=|&&|\|\||[()[\],.!<>])|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(-?\d+(?:\.\d+)?)|([A-Za-z_$][\w$]*))/y;

function tokenize(text) {
  const tokens = [];
  TOKEN.lastIndex = 0;
  let at = 0;
  while (at < text.length) {
    if (/^\s*$/.test(text.slice(at))) break;
    TOKEN.lastIndex = at;
    const match = TOKEN.exec(text);
    if (!match) throw new Unknown(text);
    at = TOKEN.lastIndex;
    if (match[1]) tokens.push({ op: match[1] });
    else if (match[2]) tokens.push({ value: match[2].slice(1, -1).replace(/\\(.)/g, '$1') });
    else if (match[3]) tokens.push({ value: Number(match[3]) });
    else tokens.push({ name: match[4] });
  }
  return tokens;
}

function looseEqual(a, b) {
  if (a === b) return true;
  if (a === null || a === undefined || b === null || b === undefined) return (a ?? null) === (b ?? null);
  if (typeof a === 'number' || typeof b === 'number') return Number(a) === Number(b);
  if (typeof a === 'boolean' || typeof b === 'boolean') return Number(a) === Number(b);
  return String(a) === String(b);
}

function parse(tokens, doc) {
  let at = 0;
  const peek = () => tokens[at];
  const isOp = op => peek()?.op === op;
  const take = op => { if (!isOp(op)) throw new Unknown(op); at += 1; };

  function list(close) {
    const items = [];
    while (!isOp(close)) {
      items.push(or());
      if (!isOp(close)) take(',');
    }
    take(close);
    return items;
  }
  function primary() {
    const token = peek();
    if (!token) throw new Unknown('end');
    at += 1;
    if ('value' in token) return token.value;
    if (token.op === '(') { const value = or(); take(')'); return value; }
    if (token.op === '[') return list(']');
    if (token.name === 'true') return true;
    if (token.name === 'false') return false;
    if (token.name === 'null' || token.name === 'undefined') return null;
    if (token.name === 'doc') {
      let value = doc;
      while (isOp('.') && tokens[at + 1]?.name && tokens[at + 2]?.op !== '(') {
        at += 1;
        const key = peek().name;
        at += 1;
        value = value === null || value === undefined ? undefined : value[key];
      }
      return value;
    }
    if (token.name === 'in_list') {
      take('(');
      const [items, value] = list(')');
      if (!Array.isArray(items)) throw new Unknown('in_list');
      return items.some(item => looseEqual(item, value));
    }
    throw new Unknown(token.name || token.op);
  }
  function member() {
    let value = primary();
    while (isOp('.')) {
      at += 1;
      const name = peek()?.name;
      at += 1;
      if (name === 'includes' && isOp('(')) {
        take('(');
        const [needle] = list(')');
        if (!Array.isArray(value) && typeof value !== 'string') throw new Unknown('includes');
        value = Array.isArray(value) ? value.some(item => looseEqual(item, needle)) : value.includes(String(needle ?? ''));
      } else if (name === 'length') {
        value = value?.length ?? 0;
      } else throw new Unknown(name);
    }
    return value;
  }
  function not() {
    if (isOp('!')) { at += 1; return !not(); }
    return member();
  }
  function compare() {
    const left = not();
    const op = peek()?.op;
    if (!['==', '!=', '===', '!==', '<', '>', '<=', '>='].includes(op)) return left;
    at += 1;
    const right = not();
    if (op === '==' || op === '===') return op === '===' ? left === right : looseEqual(left, right);
    if (op === '!=' || op === '!==') return op === '!==' ? left !== right : !looseEqual(left, right);
    const [a, b] = [Number(left ?? 0), Number(right ?? 0)];
    return op === '<' ? a < b : op === '>' ? a > b : op === '<=' ? a <= b : a >= b;
  }
  function and() {
    let value = compare();
    while (isOp('&&')) { at += 1; const right = compare(); value = value && right; }
    return value;
  }
  function or() {
    let value = and();
    while (isOp('||')) { at += 1; const right = and(); value = value || right; }
    return value;
  }
  const value = or();
  if (at !== tokens.length) throw new Unknown('trailing');
  return value;
}

const truthy = value => (Array.isArray(value) ? value.length > 0 : Boolean(value) && value !== '0');

/** true or false when the condition can be read, null when it can't (callers then show the field). */
export function evaluateCondition(expression, doc = {}) {
  const text = String(expression || '').trim();
  if (!text) return true;
  try {
    if (/^eval:/i.test(text)) return truthy(parse(tokenize(text.slice(5)), doc || {}));
    if (/^[A-Za-z_][\w]*$/.test(text)) return truthy(doc?.[text]);
    return null;
  } catch (error) {
    if (error instanceof Unknown) return null;
    throw error;
  }
}

/** Whether Desk would show `field` for this record: hidden only when its condition is surely false. */
export const conditionMet = (field, doc) => !field.depends_on || evaluateCondition(field.depends_on, doc) !== false;
