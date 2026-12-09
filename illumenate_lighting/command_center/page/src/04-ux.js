  /* ---------------- refresh that keeps your place, URL state, keys, view options (v11, phase 3) ---------------- */

  // Redraw an element without losing the person's place: open <details>, scroll inside tables and
  // lanes, the window scroll and the focused field (with its caret) come back after the new HTML lands.
  function keepPlace(el, draw) {
    if (!el) return draw();
    const key = (d, i) => (d.querySelector('summary') || {}).textContent + '|' + i;
    const open = new Set([...el.querySelectorAll('details')].map((d, i) => d.open ? key(d, i) : null).filter(Boolean));
    const scrolls = [...el.querySelectorAll('.tw, .lanes, .pu-lanes, .side-scroll, [data-keep-scroll]')].map(n => [n.scrollTop, n.scrollLeft]);
    const a = document.activeElement, focus = a && el.contains(a) && (a.id || a.name)
      ? { id: a.id, name: a.name, value: a.value, s: a.selectionStart, e: a.selectionEnd } : null;
    const wy = window.scrollY;
    draw();
    el.querySelectorAll('details').forEach((d, i) => { if (open.has(key(d, i))) d.open = true; });
    el.querySelectorAll('.tw, .lanes, .pu-lanes, .side-scroll, [data-keep-scroll]').forEach((n, i) => { if (scrolls[i]) { n.scrollTop = scrolls[i][0]; n.scrollLeft = scrolls[i][1]; } });
    if (focus) {
      const f = focus.id ? el.querySelector('#' + CSS.escape(focus.id)) : el.querySelector(`[name="${CSS.escape(focus.name)}"]`);
      if (f) { if (f.value !== focus.value && 'value' in f) f.value = focus.value; f.focus({ preventScroll: true }); try { f.setSelectionRange(focus.s, focus.e); } catch (e) { } }
    }
    if (Math.abs(window.scrollY - wy) > 1) window.scrollTo(0, wy);
  }

  // URL state: #purch?tab=pos, #mfg?tab=board, and ?open=<Doctype>:<name> opens a record sheet.
  function routeFromHash() {
    const raw = (location.hash || (SHELL ? '#desk' : '#pipeline')).slice(1), qi = raw.indexOf('?');
    const view = qi < 0 ? raw : raw.slice(0, qi), q = new URLSearchParams(qi < 0 ? '' : raw.slice(qi + 1));
    const tab = q.get('tab');
    if (tab && view === 'purch' && PU_TABS.some(x => x[0] === tab)) PU.tab = tab;
    if (tab && view === 'mfg' && PB_TABS.some(x => x[0] === tab)) PB.tab = tab;
    const open = q.get('open'), i = open ? open.indexOf(':') : -1;
    PENDING_OPEN = i > 0 ? [open.slice(0, i), open.slice(i + 1)] : null;
    return view || (SHELL ? 'desk' : 'pipeline');
  }
  let PENDING_OPEN = null;
  function openPending() {
    if (!PENDING_OPEN || !D) return; const [dt, name] = PENDING_OPEN; PENDING_OPEN = null;
    if (typeof plDetail === 'function') plDetail(dt, name);
  }
  // the address bar follows the tab, so "look at this" can be pasted into chat
  function syncTabUrl() {
    const tab = S.view === 'purch' ? PU.tab : S.view === 'mfg' ? PB.tab : null;
    const want = '#' + S.view + (tab ? '?tab=' + tab : '');
    if (location.hash !== want && (S.view === 'purch' || S.view === 'mfg')) history.replaceState(null, '', want);
  }
  root.addEventListener('click', e => { if (e.target.closest('[data-putab],[data-pbt]')) setTimeout(syncTabUrl, 0); });
  const recordLink = (dt, name) => location.origin + location.pathname + '#' + S.view + '?open=' + encodeURIComponent(dt + ':' + name);

  // "updated 3 min ago": the stamp turns amber after 10 minutes without fresh data
  function stampTick() {
    if (!D || !D.generated) return;
    const at = new Date(D.generated.replace(' ', 'T')), mins = Math.max(0, Math.round((Date.now() - at) / 60000));
    const el = $('#ccstamp'); if (!el) return;
    el.textContent = 'Live from ERPNext · updated ' + (mins < 1 ? 'just now' : mins < 60 ? `${mins} min ago` : at.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }));
    el.title = 'Data as of ' + at.toLocaleString('en-US');
    root.classList.toggle('stale', mins >= 10);
  }
  setInterval(stampTick, 30000);

  // View options: compact rows and dark theme, per person (this browser for now)
  const PREF_KEY = k => `cc.pref.${k}.${USER}`;
  const pref = (k, v) => { try { if (v === undefined) return localStorage.getItem(PREF_KEY(k)) === '1'; localStorage.setItem(PREF_KEY(k), v ? '1' : ''); } catch (e) { } return v; };
  function applyPrefs() { root.classList.toggle('compact', pref('compact')); root.classList.toggle('dark', pref('dark')); }
  function viewMenu() {
    const acts = $('.cc-actions'); if (!acts || $('#ccview')) return;
    const d = document.createElement('details'); d.className = 'ql-menu view-menu'; d.id = 'ccview';
    d.innerHTML = `<summary class="cc-btn ghost" aria-label="View options" title="View options"><svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><path d="M3 5h14M3 10h14M3 15h14" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg><span>View</span></summary>
      <div class="ql-pop"><label class="vm-row"><input type="checkbox" data-pref="compact"> Compact rows</label><label class="vm-row"><input type="checkbox" data-pref="dark"> Dark theme</label>
      <button type="button" data-keys>Keyboard shortcuts <kbd>?</kbd></button>${SHELL ? '<a href="?shell=classic">Switch to the classic layout</a>' : '<a href="?shell=new">Try the new layout</a>'}</div>`;
    acts.insertBefore(d, acts.firstChild);
    d.querySelectorAll('[data-pref]').forEach(c => { c.checked = pref(c.dataset.pref); c.onchange = () => { pref(c.dataset.pref, c.checked); applyPrefs(); }; });
    d.querySelector('[data-keys]').onclick = () => { d.open = false; keysHelp(); };
  }
  window.addEventListener('beforeprint', () => root.classList.remove('dark'));
  window.addEventListener('afterprint', applyPrefs);

  // Keyboard: g + letter goes to a page, / filters this page, j/k move through rows, Enter opens, ? lists them
  const GO = { d: 'desk', p: 'pipeline', q: 'quotes', o: 'orders', u: 'purch', m: 'mfg', s: 'ship', i: 'inbox', a: 'agenda', t: 'work', r: 'review', e: 'exec', f: 'finance', w: 'wb' };
  const GO_NAME = { d: 'My Desk', p: 'Pipeline overview', q: 'Quotes', o: 'Sales orders', u: 'Purchasing', m: 'Manufacturing', s: 'Shipping', i: 'Inbox', a: 'Agenda', t: 'Projects & tasks', r: 'Review', e: 'Executive', f: 'Finance', w: 'Workbench' };
  let gPending = 0, kbRow = -1;
  const typing = () => { const a = document.activeElement; return a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable); };
  const overlayOpen = () => $('#ccmodal').classList.contains('on') || $('#ccsheet2').classList.contains('on') || !!$('#cckeys.on') || !!$('#cccmd.on');
  const kbRows = () => [...root.querySelectorAll('#ccmain tbody tr, #ccmain .lane-card, #ccmain .kd-item, #ccmain .fl-todo, #ccmain [data-puopen], #ccmain .md-item')].filter(r => r.offsetParent !== null || !r.getClientRects || true);
  function kbMove(dir) {
    const rows = kbRows(); if (!rows.length) return;
    root.querySelectorAll('.kb-on').forEach(r => r.classList.remove('kb-on'));
    kbRow = Math.max(0, Math.min(rows.length - 1, kbRow + dir));
    const r = rows[kbRow]; r.classList.add('kb-on'); if (r.scrollIntoView) r.scrollIntoView({ block: 'nearest' });
  }
  function kbOpen(e) {
    const r = root.querySelector('.kb-on'); if (!r) return;
    const t = r.querySelector('a[href], button:not([disabled])') || r; e.preventDefault(); t.click();
  }
  function keysHelp() {
    let k = $('#cckeys');
    if (!k) { k = document.createElement('div'); k.id = 'cckeys'; k.className = 'cc-keys'; k.setAttribute('role', 'dialog'); k.setAttribute('aria-label', 'Keyboard shortcuts'); root.appendChild(k); k.onclick = e => { if (e.target === k) k.classList.remove('on'); }; }
    const row = (keys, what) => `<div class="kk"><span>${keys.map(x => `<kbd>${esc(x)}</kbd>`).join(' ')}</span><span>${esc(what)}</span></div>`;
    k.innerHTML = `<div class="cc-keys-b"><div class="card-h"><div><h3>Keyboard shortcuts</h3></div><button class="cc-x" data-kclose aria-label="Close">×</button></div>
      <div class="kk-cols"><div>${row(['Ctrl', 'K'], 'Search and commands')}${row(['/'], 'Filter this page')}${row(['j'], 'Next row')}${row(['k'], 'Previous row')}${row(['Enter'], 'Open the row')}${row(['Esc'], 'Close')}${row(['?'], 'This list')}</div>
      <div>${Object.keys(GO).filter(x => x !== 'd' || (typeof MD !== 'undefined')).map(x => row(['g', x], GO_NAME[x])).join('')}</div></div></div>`;
    k.querySelector('[data-kclose]').onclick = () => k.classList.remove('on');
    k.classList.add('on');
  }
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { const k = $('#cckeys'); if (k) k.classList.remove('on'); root.classList.remove('side-open'); root.querySelectorAll('details.ql-menu[open]').forEach(d => { d.open = false; }); return; }
    if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); if (typeof cmdOpen === 'function') cmdOpen(); else $('#ccq').focus(); return; }
    if (typing() || overlayOpen() || e.ctrlKey || e.metaKey || e.altKey) return;
    if (gPending && Date.now() - gPending < 1200) { gPending = 0; const to = GO[e.key]; if (to) { e.preventDefault(); location.hash = to; kbRow = -1; } return; }
    if (e.key === 'g') { gPending = Date.now(); return; }
    if (e.key === '/') { e.preventDefault(); $('#ccq').focus(); $('#ccq').select(); return; }
    if (e.key === '?') { e.preventDefault(); keysHelp(); return; }
    if (S.view === 'review') return;   // Review keeps its own arrow keys
    if (e.key === 'j') { e.preventDefault(); kbMove(1); } else if (e.key === 'k') { e.preventDefault(); kbMove(-1); } else if (e.key === 'Enter' && root.querySelector('.kb-on')) kbOpen(e);
  });
  window.addEventListener('hashchange', () => { kbRow = -1; });
