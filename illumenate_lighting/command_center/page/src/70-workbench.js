  /* ---------------- workbench: every stage's doctypes, drill in, edit, add ----------------
     Talks only to the role-gated Server Script "ilL Command Center Gateway" (ill_cc_gateway).
     Nothing is submitted, cancelled or deleted from here. */
  const GW = 'ill_cc_gateway';
  const WB = { cfg: null, cfgErr: null, cfgBusy: false, lists: {}, counts: null, cbusy: false, metas: {}, dt: null,
    area: 'pipeline', icounts: {}, igot: {}, iq: '', from: null, sheet: null };
  try { if (localStorage.getItem('cc.wb.area.' + USER) === 'ill') WB.area = 'ill'; } catch (e) { }
  const gw = (action, args) => call(GW, Object.assign({ action }, args || {}));
  const wbIsView = () => String(S.view || '').split('/')[0] === 'wb';
  // #wb (last area used), #wb/~pipeline, #wb/~ill, #wb/<doctype>[/<status>]
  const wbRoute = v => { const p = String(v || '').split('/'); return p[1] && p[1][0] !== '~' ? decodeURIComponent(p[1]) : null; };
  const wbAreaOf = v => { const p = String(v || '').split('/')[1]; return p === '~ill' ? 'ill' : p === '~pipeline' ? 'pipeline' : null; };
  const wbSecs = info => (info && (info.sections || [info.section])) || [];
  const wbLabel = dt => String(dt).replace(/^ilL-/, '').replace(/-/g, ' ');
  // Plain text from stored HTML: drop tags, then decode entities once (Comment content from the gateway is
  // already escaped, so "->" arrives as "-&gt;"). Callers still esc() the result. A detached <textarea>
  // parses its content as text only: no elements are made, nothing runs or loads.
  const wbDecoder = document.createElement('textarea');
  const wbPlain = v => { const s = String(v == null ? '' : v).replace(/<[^>]+>/g, ' ');
    if (s.includes('&')) { wbDecoder.innerHTML = s; return wbDecoder.value.replace(/\s+/g, ' ').trim(); }
    return s.replace(/\s+/g, ' ').trim(); };
  const wbKind = s => {
    s = String(s || '');
    if (/^inactive$/i.test(s)) return 'mute';
    if (/^active$/i.test(s)) return 'good';
    if (/cancel|reject|lost|expire|stop|overdue|block|fail|spam/i.test(s)) return 'bad';
    if (/complet|paid|closed|resolv|deliver|approv|won|done|ordered|received|submitted/i.test(s)) return 'good';
    if (/draft|open|pend|hold|partly|^to |unpaid|repl|wait|working|new|review/i.test(s)) return 'warn';
    return 'mute';
  };
  const wbCol = { good: 'var(--good,#1baf7a)', warn: 'var(--warn,#eda100)', bad: 'var(--bad,#d93025)', mute: '#98a2b3' };
  const wbL = dt => WB.lists[dt] || (WB.lists[dt] = { rows: [], total: 0, status: '', search: '', order: 'modified desc', loading: false, loaded: false, err: null, mix: null, cols: null });
  // meeting mode hides ToDos made from Kevin's email (same rule as the Tasks page)
  const wbPrivate = (dt, r) => S.meeting && dt === 'ToDo' && /\[email\]/.test(String((r || {}).description || ''));
  const wbListUrl = dt => slug(dt) === 'hd-ticket' ? '/helpdesk/tickets' : '/app/' + slug(dt);

  function wbCell(c, v) {
    if (v == null || v === '') return '<span class="calc">—</span>';
    if (c.fieldname === 'status') return badge(v, wbKind(v));
    if (c.type === 'Currency') return money(Number(v));
    if (c.type === 'Percent') return Math.round(Number(v)) + '%';
    if (c.type === 'Date' || c.type === 'Datetime') return fmtd(v);
    if (c.type === 'Check') return v ? '✓' : '';
    const t = wbPlain(v); return esc(t.length > 70 ? t.slice(0, 70) + '…' : t);
  }

  /* ---- landing: Pipeline (one card per stage) or ilLumenate (one card per app doctype group) ---- */
  const wbAreaSeg = () => `<div class="seg wb-area no-print"><button data-wbarea="pipeline" class="${WB.area !== 'ill' ? 'on' : ''}">Pipeline</button><button data-wbarea="ill" class="${WB.area === 'ill' ? 'on' : ''}">ilLumenate</button></div>`;
  const wbDtBtn = (d, sec, n) => `<button class="wb-dt" data-wbdt="${esc(d)}" data-wbfrom="${esc(sec)}"><span>${esc(wbLabel(d))}</span><span class="ct" data-wbct="${esc(d)}">${n == null ? '…' : n}</span></button>`;
  function wbLanding() {
    const cfg = WB.cfg;
    if (WB.area === 'ill') return wbIllLanding();
    const cards = cfg.sections.filter(s => (s.area || 'pipeline') === 'pipeline').map(s => {
      const dts = Object.keys(cfg.doctypes).filter(d => wbSecs(cfg.doctypes[d]).includes(s.key));
      if (s.locked) return `<div class="card wb-card locked"><div class="wb-card-h"><h3>${esc(s.label)}</h3><span class="badge mute">🔒 Locked</span></div><p class="small">Needs the <b>${esc(s.needs)}</b> role. Ask Kevin.</p></div>`;
      if (!dts.length) return '';
      return `<div class="card wb-card"><div class="wb-card-h"><h3>${esc(s.label)}</h3></div>
        ${dts.map(d => wbDtBtn(d, s.key, WB.counts ? WB.counts[d] : null)).join('')}</div>`;
    }).join('');
    return `<div class="wb-head"><div><h1>Workbench</h1><p>Every doctype behind each stage in one place. Pick one to browse, open, edit or add records.</p></div>
      ${cfg.can_edit ? '<span class="badge good">Editor</span>' : '<span class="badge mute">View only</span>'}</div>${wbAreaSeg()}<div class="wb-grid">${cards}</div>`;
  }
  function wbIllCards() {
    const cfg = WB.cfg, q = WB.iq.toLowerCase();
    const cards = cfg.sections.filter(s => s.area === 'ill').map(s => {
      const all = Object.keys(cfg.doctypes).filter(d => wbSecs(cfg.doctypes[d]).includes(s.key)), dts = all.filter(d => !q || wbLabel(d).toLowerCase().includes(q) || d.toLowerCase().includes(q));
      if (s.locked) return q ? '' : `<div class="card wb-card locked"><div class="wb-card-h"><h3>${esc(s.label)}</h3><span class="badge mute">🔒 Locked</span></div><p class="small">Needs the <b>${esc(s.needs)}</b> role.</p></div>`;
      if (!dts.length) return '';
      return `<div class="card wb-card" data-wbgroup="${esc(s.key)}"><div class="wb-card-h"><h3>${esc(s.label)}</h3><span class="small">${all.length}</span></div>
        ${dts.map(d => wbDtBtn(d, s.key, WB.icounts[d])).join('')}</div>`;
    }).join('');
    const st = (cfg.settings || []).filter(x => !q || x.doctype.toLowerCase().includes(q));
    const set = st.length ? `<div class="card wb-card"><div class="wb-card-h"><h3>Settings</h3><span class="small">opens in ERPNext</span></div>${st.map(x => `<a class="wb-dt" target="_blank" rel="noopener" href="${esc(x.url)}"><span>${esc(wbLabel(x.doctype))}</span><span class="ct">↗</span></a>`).join('')}</div>` : '';
    return (cards + set) || '<div class="empty">No doctype matches.</div>';
  }
  function wbIllLanding() {
    return `<div class="wb-head"><div><h1>Workbench · ilLumenate</h1><p>Every app doctype, grouped like the desk workspace: templates, specs, attributes, maps, configured products, portal, publishing and logs. Templates, specs and maps are created in the Catalog Builder.</p></div>
      ${WB.cfg.can_edit ? '<span class="badge good">Editor</span>' : '<span class="badge mute">View only</span>'}</div>${wbAreaSeg()}
      <div class="wb-bar"><input type="search" id="wbillq" placeholder="Filter doctypes…" value="${esc(WB.iq)}" aria-label="Filter doctypes"></div><div class="wb-grid" id="wbillgrid">${wbIllCards()}</div>`;
  }
  // counts for the ilLumenate landing: one call per group, when its card first comes into view
  function wbICounts(scope) {
    const fetchGroup = async key => {
      if (WB.igot[key]) return; WB.igot[key] = 'busy';
      try { const c = (await gw('counts', { area: 'ill', section: key })).counts || {}; Object.keys(c).forEach(d => { WB.icounts[d] = c[d] == null ? '—' : c[d]; }); WB.igot[key] = 'done'; }
      catch (e) { WB.igot[key] = null; }
      const r = $('#wbroot'); if (r) r.querySelectorAll(`[data-wbgroup="${key}"] [data-wbct]`).forEach(el => { const n = WB.icounts[el.dataset.wbct]; el.textContent = n == null ? '—' : n; });
    };
    const cards = [...(scope || root).querySelectorAll('[data-wbgroup]')].filter(c => !WB.igot[c.dataset.wbgroup]);
    if (!cards.length) return;
    if (typeof IntersectionObserver === 'function') {
      const io = new IntersectionObserver(es => es.forEach(en => { if (en.isIntersecting) { io.unobserve(en.target); fetchGroup(en.target.dataset.wbgroup); } }), { rootMargin: '200px' });
      cards.forEach(c => io.observe(c));
    } else cards.forEach(c => fetchGroup(c.dataset.wbgroup));
  }

  /* ---- list view: header + toolbar (static) and #wbdata (redrawn on every fetch) ---- */
  function wbListShell(dt) {
    const cfg = WB.cfg, info = cfg.doctypes[dt], L = wbL(dt), secs = wbSecs(info);
    const from = WB.from && WB.from.dt === dt && secs.includes(WB.from.sec) ? WB.from.sec : WB.area === 'ill' ? (secs.find(k => /^ill_/.test(k)) || info.section) : info.section;
    const sec = cfg.sections.find(s => s.key === from) || {}, ill = sec.area === 'ill';
    const sib = Object.keys(cfg.doctypes).filter(d => wbSecs(cfg.doctypes[d]).includes(from));
    return `<div class="wb-crumb"><a href="#wb/${ill ? '~ill' : '~pipeline'}">${ill ? 'Workbench · ilLumenate' : 'Workbench'}</a><span>›</span>${esc(sec.label || from)}${info.read_only ? ' ' + badge('Read-only here', 'mute') : ''}</div>
      <div class="wb-head"><div><h1>${esc(wbLabel(dt))}</h1></div>
        <div class="wb-actions"><a class="cc-btn soft" target="_blank" rel="noopener" href="${wbListUrl(dt)}" style="text-decoration:none">Open in ERPNext</a>
        ${info.can_create ? `<button class="cc-btn primary" id="wbnew">+ New ${esc(wbLabel(dt))}${info.create === 'builder' ? ' in Catalog Builder' : ''}</button>` : ''}</div></div>
      ${sib.length > 1 ? `<div class="seg wb-sib">${sib.map(d => `<button data-wbdt="${esc(d)}" data-wbfrom="${esc(from)}" class="${d === dt ? 'on' : ''}">${esc(wbLabel(d))}</button>`).join('')}</div>` : ''}
      <div class="wb-bar"><input type="search" id="wbq" placeholder="Search ${esc(wbLabel(dt))}…" value="${esc(L.search)}">${viewsBar('wb:' + dt)}</div>
      <div id="wbdata"></div>`;
  }
  function wbData() {
    const dt = WB.dt, el = $('#wbdata'); if (!el || !dt || !WB.cfg || !WB.cfg.doctypes[dt]) return;
    const L = wbL(dt), cols = L.cols || WB.cfg.doctypes[dt].columns;
    if (L.err) { el.innerHTML = `<div class="err">Couldn't load ${esc(wbLabel(dt))}: ${esc(L.err)}</div>`; return; }
    if (!L.loaded) { el.innerHTML = '<div class="cc-loading"><span class="cc-spin"></span>Loading…</div>'; return; }
    const rows = L.rows.filter(r => !wbPrivate(dt, r)), has = f => cols.some(c => c.fieldname === f), now = Date.now();
    const sumF = has('outstanding_amount') && dt === 'Sales Invoice' ? 'outstanding_amount' : has('grand_total') ? 'grand_total' : null;
    const tiles = [['Records', L.total]];
    if (sumF) tiles.push([sumF === 'outstanding_amount' ? 'Outstanding' : 'Value', money(rows.reduce((a, r) => a + (Number(r[sumF]) || 0), 0)), rows.length < L.total ? `first ${rows.length} loaded` : '']);
    if (has('status')) tiles.push(['In progress', rows.filter(r => wbKind(r.status) === 'warn').length, rows.length < L.total ? `of ${rows.length} loaded` : '']);
    tiles.push(['Touched this week', rows.filter(r => r.modified && now - new Date(String(r.modified).replace(' ', 'T')).getTime() < 7 * 864e5).length, rows.length < L.total ? `of ${rows.length} loaded` : '']);
    let mix = '';
    if (L.status && !(L.mix && L.mix.length > 1)) mix = `<div class="wb-mix"><div class="wb-chips"><button class="wb-chip" data-wbstatus="">All</button><button class="wb-chip on" data-wbstatus="${esc(L.status)}"><span class="dot ${wbKind(L.status)}"></span>${esc(L.status)}</button></div></div>`;
    if (L.mix && L.mix.length > 1) {
      const tot = L.mix.reduce((a, m) => a + m[1], 0);
      mix = `<div class="wb-mix"><div class="wb-mixbar">${L.mix.map(([s, n]) => `<span title="${esc(s)}: ${n}" style="width:${(n / tot * 100).toFixed(2)}%;background:${wbCol[wbKind(s)]}"></span>`).join('')}</div>
        <div class="wb-chips"><button class="wb-chip ${L.status ? '' : 'on'}" data-wbstatus="">All</button>${L.mix.map(([s, n]) => `<button class="wb-chip ${L.status === s ? 'on' : ''}" data-wbstatus="${esc(s)}"><span class="dot ${wbKind(s)}"></span>${esc(s)} <b>${n}</b></button>`).join('')}</div></div>`;
    }
    const [sf, sd] = L.order.split(' ');
    const head = cols.map(c => `<th data-wbsort="${esc(c.fieldname)}" class="wb-th">${esc(c.label)}${sf === c.fieldname ? (sd === 'asc' ? ' ▲' : ' ▼') : ''}</th>`).join('');
    const body = rows.map(r => `<tr class="wb-row" data-wbopen="${esc(r.name)}">${cols.map((c, i) => `<td${i === 0 ? ' class="wb-first"' : ''}>${wbCell(c, r[c.fieldname])}</td>`).join('')}</tr>`).join('');
    el.innerHTML = `<div class="wb-tiles">${tiles.map(([l, v, s]) => `<div class="wb-tile"><div class="l">${esc(l)}</div><div class="v">${typeof v === 'number' ? v.toLocaleString('en-US') : v}</div>${s ? `<div class="s">${esc(s)}</div>` : ''}</div>`).join('')}</div>
      ${mix}
      <div class="card flush wb-tablewrap">${rows.length ? `<table class="wb-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>` : '<div class="empty">Nothing matches.</div>'}</div>
      <div class="wb-more">${L.rows.length < L.total ? `<button class="cc-btn soft" id="wbmore" ${L.loading ? 'disabled' : ''}>${L.loading ? 'Loading…' : 'Load more'}</button>` : ''}<span class="small">Showing ${rows.length} of ${L.total}${rows.length < L.rows.length ? ` · ${L.rows.length - rows.length} hidden in meeting mode` : ''}</span></div>`;
    el.querySelectorAll('[data-wbstatus]').forEach(b => b.onclick = () => { L.status = b.dataset.wbstatus; wbFetch(dt, false); });
    el.querySelectorAll('[data-wbsort]').forEach(h => h.onclick = () => { const f = h.dataset.wbsort; L.order = f + ' ' + (sf === f && sd === 'desc' ? 'asc' : 'desc'); wbFetch(dt, false); });
    el.querySelectorAll('[data-wbopen]').forEach(r => r.onclick = () => wbOpen(dt, r.dataset.wbopen));
    const m = el.querySelector('#wbmore'); if (m) m.onclick = () => wbFetch(dt, true);
  }
  async function wbFetch(dt, append) {
    const L = wbL(dt); if (L.loading) return;
    L.loading = true; L.err = null; wbData();
    try {
      const res = await gw('list', { dt, filters: L.status ? { status: L.status } : {}, search: L.search, order_by: L.order, limit: 50, start: append ? L.rows.length : 0 });
      L.rows = append ? L.rows.concat(res.rows) : res.rows; L.total = res.total; L.cols = res.columns; L.loaded = true;
      if (!L.status && !L.search && !append && res.columns.some(c => c.fieldname === 'status')) {
        const m = {}; L.rows.forEach(r => { if (r.status) m[r.status] = (m[r.status] || 0) + 1; }); L.mix = Object.keys(m).map(k => [k, m[k]]).sort((a, b) => b[1] - a[1]);
      }
    } catch (e) { L.err = e.message; L.loaded = true; }
    L.loading = false; if (WB.dt === dt && wbIsView()) wbData();
  }

  /* ---- record sheet: summary, line items, edit form, audit ---- */
  const wbInput = (f, cur) => {
    const n = esc(f.fieldname), v = cur == null ? '' : cur, T = f.type;
    if (T === 'Select') { const o = String(f.options || '').split('\n'); return `<select name="${n}">${o.map(x => `<option value="${esc(x)}" ${String(v) === x ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`; }
    if (T === 'Check') return `<input type="checkbox" name="${n}" ${Number(v) ? 'checked' : ''}>`;
    if (T === 'Date') return `<input type="date" name="${n}" value="${esc(String(v).slice(0, 10))}">`;
    if (T === 'Datetime') return `<input type="datetime-local" name="${n}" value="${esc(String(v).slice(0, 16).replace(' ', 'T'))}">`;
    if (['Int', 'Float', 'Currency', 'Percent'].includes(T)) return `<input type="number" step="any" name="${n}" value="${esc(v)}">`;
    if (['Small Text', 'Text', 'Long Text'].includes(T)) return `<textarea name="${n}" rows="3">${esc(v)}</textarea>`;
    if (T === 'Link') return `<input type="text" name="${n}" value="${esc(v)}" list="dl_${n}" data-link="${esc(f.options || '')}" autocomplete="off" placeholder="${esc(f.options || '')}"><datalist id="dl_${n}"></datalist>`;
    return `<input type="text" name="${n}" value="${esc(v)}">`;
  };
  const wbField = (f, cur) => `<label class="cc-field${f.type === 'Check' ? ' wb-check' : ''}"><span>${esc(f.label || f.fieldname)}${f.reqd ? ' <i class="wb-req">*</i>' : ''}</span>${wbInput(f, cur)}</label>`;
  const wbNorm = (f, o) => f.type === 'Check' ? (Number(o) ? 1 : 0) : f.type === 'Date' ? String(o || '').slice(0, 10) : f.type === 'Datetime' ? String(o || '').slice(0, 16).replace('T', ' ') : ['Int', 'Float', 'Currency', 'Percent'].includes(f.type) ? (o == null || o === '' ? '' : Number(o)) : (o == null ? '' : String(o));
  function wbCollect(form, fields, orig) {
    const out = {};
    fields.forEach(f => {
      const el = form.elements[f.fieldname]; if (!el) return;
      let v = f.type === 'Check' ? (el.checked ? 1 : 0) : el.value;
      if (['Int', 'Float', 'Currency', 'Percent'].includes(f.type)) v = v === '' ? null : Number(v);
      if (f.type === 'Datetime') v = v ? String(v).replace('T', ' ') : '';
      if (!orig) { if (!(v === '' || v === null || v === 0 && f.type === 'Check')) out[f.fieldname] = f.type === 'Datetime' && v.length === 16 ? v + ':00' : v; return; }
      if (String(wbNorm(f, v)) !== String(wbNorm(f, orig[f.fieldname]))) out[f.fieldname] = f.type === 'Datetime' && v.length === 16 ? v + ':00' : v;
    });
    return out;
  }
  function wbLinks(form) {
    form.querySelectorAll('input[data-link]').forEach(inp => {
      let t; inp.addEventListener('input', () => { clearTimeout(t); t = setTimeout(async () => {
        const q = inp.value; if (q.length < 1) return;
        try {
          const r = await fetch('/api/method/frappe.desk.search.search_link?doctype=' + encodeURIComponent(inp.dataset.link) + '&txt=' + encodeURIComponent(q) + '&page_length=10', { credentials: 'same-origin', headers: { Accept: 'application/json' } });
          const j = await r.json(), list = j.results || j.message || [];
          form.querySelector('#' + inp.getAttribute('list')).innerHTML = list.map(x => `<option value="${esc(x.value)}">${esc(x.description || '')}</option>`).join('');
        } catch (e) { }
      }, 250); });
    });
  }
  function wbShowSheet(inner, sub, title) {
    const el = $('#ccsheet2');
    el.innerHTML = `<div class="cc-sheet wb-sheet"><div class="cc-sheet-h"><div><h2>${title}</h2>${sub ? `<p>${sub}</p>` : ''}</div><button class="cc-x" data-close aria-label="Close">×</button></div><form id="wbform">${inner}</form></div>`;
    el.classList.add('on'); el.querySelector('[data-close]').onclick = closeSheet; el.onclick = e => { if (e.target === el) closeSheet(); };
    return el;
  }
  async function wbMeta(dt) { return WB.metas[dt] || (WB.metas[dt] = await gw('meta', { dt })); }
  function wbItems(doc) {
    const pref = ['item_code', 'item_name', 'qty', 'uom', 'rate', 'amount']; WB.itemsKey = null;
    for (const k of Object.keys(doc)) {
      const a = doc[k]; if (!Array.isArray(a) || !a.length || typeof a[0] !== 'object' || !('item_code' in a[0])) continue;
      WB.itemsKey = k;
      const cs = pref.filter(c => c in a[0] && !(c === 'item_name' && 'item_code' in a[0] && a[0].item_name === a[0].item_code));
      return `<div class="wb-sec">Line items</div><div class="card flush"><table class="wb-table"><thead><tr>${cs.map(c => `<th>${esc(c.replace('_', ' '))}</th>`).join('')}</tr></thead><tbody>${a.slice(0, 8).map(r => `<tr>${cs.map(c => `<td>${['rate', 'amount'].includes(c) ? money(Number(r[c])) : esc(r[c] == null ? '' : r[c])}</td>`).join('')}</tr>`).join('')}</tbody></table>${a.length > 8 ? `<div class="empty">+ ${a.length - 8} more · open in ERPNext to see all</div>` : ''}</div>`;
    }
    return '';
  }
  // C5: child tables, read-only (the gateway sends the first 25 rows and the child's list columns)
  function wbTables(g, dt, name) {
    const ts = (g.tables || []).filter(t => t.fieldname !== WB.itemsKey); if (!ts.length) return '';
    return `<div class="wb-sec">Child tables (read-only)</div>` + ts.map(t => `<details class="wb-ctab" ${t.count && ts.length < 3 ? 'open' : ''}><summary>${esc(t.label)} <b>${t.count}</b></summary>${t.count ? `<div class="card flush"><table class="wb-table"><thead><tr>${t.columns.map(c => `<th>${esc(c.label)}</th>`).join('') || '<th>Row</th>'}</tr></thead><tbody>${t.rows.map((r, i) => `<tr>${t.columns.map(c => `<td>${wbCell(c, r[c.fieldname])}</td>`).join('') || `<td>${i + 1}</td>`}</tr>`).join('')}</tbody></table>
      ${t.count > t.rows.length ? `<div class="empty">+ ${t.count - t.rows.length} more, <a target="_blank" rel="noopener" href="${docUrl(dt, name)}">open in ERPNext</a></div>` : ''}</div>` : '<div class="small" style="padding:4px 0 8px">No rows</div>'}</details>`).join('')
      + `<p class="small">${g.builder && catOK() ? 'Change these rows in the Catalog Builder (Edit in Catalog Builder below) or in ERPNext.' : 'Change these rows in ERPNext.'}</p>`;
  }
  async function wbOpen(dt, name) {
    WB.sheet = { dt, name };
    const el = wbShowSheet('<div class="cc-loading"><span class="cc-spin"></span>Loading…</div>', '', esc(name));
    try {
      const [g, meta] = await Promise.all([gw('get', { dt, name }), wbMeta(dt)]);
      const doc = g.doc, L = wbL(dt), cols = (L.cols || WB.cfg.doctypes[dt].columns);
      // v9: a submitted document offers only the fields ERPNext lets change after submit (g.after_submit)
      const sub = doc.docstatus === 1, fields = sub ? meta.fields.filter(f => (g.after_submit || []).includes(f.fieldname)) : meta.fields;
      const canEdit = g.editable && fields.length;
      const why = g.read_only ? 'A generated or audit record, so it is read-only here.' : !WB.cfg.can_edit ? 'View only. Ask Kevin for the Command Center Editor role to edit.' : doc.docstatus !== 0 && !canEdit ? 'Submitted or cancelled, so it is read-only here. Open it in ERPNext to amend.' : '';
      const tog = g.status_kind === 'bool' && g.editable ? `<button class="cc-btn soft" type="button" id="wbtoggle" data-on="${doc.is_active ? 1 : 0}">${doc.is_active ? 'Deactivate' : 'Activate'}</button>` : '';
      const bld = g.builder && catOK() ? '<button class="cc-btn soft" type="button" id="wbbuilder">Edit in Catalog Builder</button>' : '';
      const kv = cols.filter(c => c.fieldname !== 'name' && !(c.fieldname === 'status' && doc.status)).map(c => `<div class="wb-kv"><span>${esc(c.label)}</span><b>${wbCell(c, doc[c.fieldname])}</b></div>`).join('');
      const req = sub ? fields : fields.filter(f => f.reqd), opt = sub ? [] : fields.filter(f => !f.reqd);
      const form = canEdit ? `<div class="wb-sec">Edit</div>${sub ? '<p class="wb-note">Submitted: only these fields can change after submit. Open it in ERPNext for anything else.</p>' : ''}${req.map(f => wbField(f, doc[f.fieldname])).join('')}${opt.length ? `<details class="wb-more-f"><summary>${opt.length} more fields</summary>${opt.map(f => wbField(f, doc[f.fieldname])).join('')}</details>` : ''}` : (why ? `<p class="wb-note">${esc(why)}</p>` : '');
      const aud = g.audit.length ? `<div class="wb-sec">Recent changes from the Command Center</div><ul class="wb-audit">${g.audit.map(a => `<li><span>${fmtd(a.creation)}</span> ${esc(wbPlain(a.content).replace(/^Command Center:\s*/, ''))}</li>`).join('')}</ul>` : '';
      const items = wbItems(doc);
      const sh = wbShowSheet(`<div class="wb-kvs">${kv}</div>${items}${wbTables(g, dt, name)}${form}${aud}<p class="cc-msg" id="wbMsg"></p>
        <div class="cc-sheet-f wb-foot"><a class="cc-btn soft" target="_blank" rel="noopener" href="${docUrl(dt, name)}" style="text-decoration:none">Open in ERPNext</a>${bld}${tog}${WB.cfg.can_edit && !agIsView() ? '<button class="cc-btn soft" type="button" id="wbagenda">+ Add to agenda</button>' : ''}<span style="flex:1"></span>${canEdit ? '<button class="cc-btn primary" type="submit" id="wbsave">Save changes</button>' : ''}</div>`,
        `${esc(wbLabel(dt))}${doc.status ? ' · ' + badge(doc.status, wbKind(doc.status)) : ''}${g.read_only ? ' · ' + badge('Read-only here', 'mute') : ''}`, esc(name));
      const f = sh.querySelector('#wbform'); wbLinks(f);
      const ab = sh.querySelector('#wbagenda'); if (ab) ab.onclick = () => agQuick(dt, name, doc, ab);
      const bb = sh.querySelector('#wbbuilder'); if (bb) bb.onclick = () => catOpen({ type: 'open', records: [{ doctype: dt, name }] });
      const tb = sh.querySelector('#wbtoggle'); if (tb) tb.onclick = async () => {
        const on = tb.dataset.on === '1' ? 0 : 1; tb.disabled = true;
        try { await gw('save', { dt, name, values: { is_active: on } }); toast(`${esc(name)} ${on ? 'activated' : 'deactivated'}`); wbFetch(dt, false); wbOpen(dt, name); }
        catch (err) { sh.querySelector('#wbMsg').textContent = 'Not saved: ' + err.message; tb.disabled = false; }
      };
      f.onsubmit = async e => {
        e.preventDefault(); if (!canEdit) return;
        const vals = wbCollect(f, fields, doc), msg = sh.querySelector('#wbMsg'), b = sh.querySelector('#wbsave');
        if (!Object.keys(vals).length) { msg.textContent = 'No changes to save.'; return; }
        b.disabled = true; b.textContent = 'Saving…'; msg.textContent = '';
        try { const r = await gw('save', { dt, name, values: vals }); closeSheet(); toast(`Saved ${esc(name)} · ${r.changed} field${r.changed === 1 ? '' : 's'} updated`); if (agIsView() && AG.cur) agLoad(AG.cur); else if (S.view === 'mfg' || S.view === 'ship') { FL.at = 0; flFetch(); if (S.view === 'mfg') { PB.at = 0; pbFetch(); } } else wbFetch(dt, false); }
        catch (err) { msg.textContent = 'Not saved: ' + err.message; b.disabled = false; b.textContent = 'Save changes'; }
      };
    } catch (e) { wbShowSheet(`<p class="cc-msg">Couldn't open ${esc(name)}: ${esc(e.message)}</p>`, '', esc(name)); }
  }
  async function wbNew(dt) {
    const info = (WB.cfg && WB.cfg.doctypes[dt]) || {};
    if (info.create === 'builder') {
      if (catOK()) { catOpen({ type: 'new', doctype: dt }); toast(`New ${esc(wbLabel(dt))}: opened in the Catalog Builder, so it gets a Check and an import receipt`); return; }
      wbShowSheet(`<div class="wb-banner">${esc(wbLabel(dt))} records are created in the Catalog Builder so every change is checked and logged. It needs the ilL Catalog Publisher role.</div>`, '', 'New ' + esc(wbLabel(dt))); return;
    }
    wbShowSheet('<div class="cc-loading"><span class="cc-spin"></span>Loading…</div>', '', 'New ' + esc(wbLabel(dt)));
    try {
      const meta = await wbMeta(dt), blocked = meta.required_tables.length > 0, prompt = String(meta.autoname || '').toLowerCase() === 'prompt';
      const req = meta.fields.filter(f => f.reqd), opt = meta.fields.filter(f => !f.reqd);
      const sh = wbShowSheet(`${blocked ? `<div class="wb-banner">This needs line items (${esc(meta.required_tables.join(', '))}), which are added in ERPNext. <a target="_blank" rel="noopener" href="/app/${slug(dt)}/new">Create it in ERPNext ›</a></div>` : ''}
        ${blocked ? '' : `${prompt ? '<label class="cc-field"><span>Name <i class="wb-req">*</i></span><input type="text" name="__newname" autocomplete="off"></label>' : ''}${req.map(f => wbField(f, f.default)).join('')}${opt.length ? `<details class="wb-more-f" ${req.length ? '' : 'open'}><summary>${opt.length} more fields</summary>${opt.map(f => wbField(f, f.default)).join('')}</details>` : ''}
        <p class="cc-msg" id="wbMsg"></p><div class="cc-sheet-f"><button class="cc-btn primary" type="submit" id="wbsave">Create draft</button></div>`}`,
        'Saved as a draft in ERPNext. Nothing is submitted.', 'New ' + esc(wbLabel(dt)));
      const f = sh.querySelector('#wbform'); wbLinks(f);
      f.onsubmit = async e => {
        e.preventDefault(); if (blocked) return;
        const msg = sh.querySelector('#wbMsg'), b = sh.querySelector('#wbsave'), vals = wbCollect(f, meta.fields, null);
        const miss = req.filter(r => vals[r.fieldname] === undefined).map(r => r.label || r.fieldname);
        if (prompt) { const nn = String(f.elements.__newname.value || '').trim(); if (!nn) miss.unshift('Name'); else vals.__newname = nn; }
        if (miss.length) { msg.textContent = 'Fill in: ' + miss.join(', '); return; }
        b.disabled = true; b.textContent = 'Creating…'; msg.textContent = '';
        try { const r = await gw('create', { dt, values: vals }); closeSheet(); toast(`Created draft ${esc(r.name)} · <a target="_blank" rel="noopener" href="${docUrl(dt, r.name)}">Open</a>`); WB.counts = null; wbFetch(dt, false); }
        catch (err) { msg.textContent = 'Not created: ' + err.message; b.disabled = false; b.textContent = 'Create draft'; }
      };
    } catch (e) { wbShowSheet(`<p class="cc-msg">Couldn't load the form: ${esc(e.message)}</p>`, '', 'New ' + esc(wbLabel(dt))); }
  }

  /* ---- page glue ---- */
  function wbBody() {
    if (WB.cfgErr) return `<div class="err">Couldn't load the workbench: ${esc(WB.cfgErr)}. If this says the endpoint is missing, the "ilL Command Center Gateway" Server Script hasn't been added yet.</div>`;
    if (!WB.cfg) return '<div class="cc-loading"><span class="cc-spin"></span>Loading workbench…</div>';
    if (WB.dt && !WB.cfg.doctypes[WB.dt]) return `<div class="err">${esc(WB.dt)} isn't available to you here. <a href="#wb">Back to the workbench</a></div>`;
    return WB.dt ? wbListShell(WB.dt) : wbLanding();
  }
  function wbBind() {
    const r = $('#wbroot'); if (!r) return;
    bindSV();
    r.querySelectorAll('[data-wbdt]').forEach(b => b.onclick = () => { WB.from = { dt: b.dataset.wbdt, sec: b.dataset.wbfrom || null }; location.hash = 'wb/' + encodeURIComponent(b.dataset.wbdt); });
    r.querySelectorAll('[data-wbarea]').forEach(b => b.onclick = () => { location.hash = 'wb/~' + b.dataset.wbarea; });
    const iq = r.querySelector('#wbillq'); if (iq) iq.oninput = () => { WB.iq = iq.value.trim(); const g = r.querySelector('#wbillgrid'); if (g) { g.innerHTML = wbIllCards(); g.querySelectorAll('[data-wbdt]').forEach(b => b.onclick = () => { WB.from = { dt: b.dataset.wbdt, sec: b.dataset.wbfrom || null }; location.hash = 'wb/' + encodeURIComponent(b.dataset.wbdt); }); wbICounts(g); } };
    if (!WB.dt && WB.area === 'ill' && WB.cfg) wbICounts(r);
    const n = r.querySelector('#wbnew'); if (n) n.onclick = () => wbNew(WB.dt);
    const q = r.querySelector('#wbq'); if (q) { let t; q.oninput = () => { clearTimeout(t); t = setTimeout(() => { const L = wbL(WB.dt); L.search = q.value.trim(); wbFetch(WB.dt, false); }, 300); }; }
    wbData();
  }
  async function wbCounts() {
    if (WB.cbusy || !WB.cfg) return; WB.cbusy = true; let c = {};
    try { c = (await gw('counts')).counts || {}; Object.keys(c).forEach(k => { if (c[k] == null) c[k] = '—'; }); }
    catch (e) { await Promise.all(Object.keys(WB.cfg.doctypes).filter(d => wbSecs(WB.cfg.doctypes[d]).some(k => !/^ill_/.test(k))).map(async d => { try { c[d] = (await gw('list', { dt: d, limit: 1 })).total; } catch (e2) { c[d] = '—'; } })); }
    WB.counts = c; WB.cbusy = false; if (wbIsView() && !WB.dt) { const r = $('#wbroot'); if (r) { r.innerHTML = wbBody(); wbBind(); } }
  }
  async function wbEnsure() {
    if (!WB.cfg && !WB.cfgBusy) { WB.cfgBusy = true; try { WB.cfg = await gw('config'); WB.cfgErr = null; } catch (e) { WB.cfgErr = e.message; } WB.cfgBusy = false; }
    if (!wbIsView()) return;
    const r = $('#wbroot'); if (r && !r.dataset.drawn) { r.innerHTML = wbBody(); wbBind(); }
    if (!WB.cfg) return;
    if (WB.dt && WB.cfg.doctypes[WB.dt]) { const L = wbL(WB.dt); if (!L.loaded && !L.loading) wbFetch(WB.dt, false); }
    else if (!WB.dt && WB.area !== 'ill' && !WB.counts) wbCounts();
  }
  WB.html = v => {
    WB.dt = wbRoute(v); const pre = String(v || '').split('/')[2], area = wbAreaOf(v);
    if (area) { WB.area = area; try { localStorage.setItem('cc.wb.area.' + USER, area); } catch (e) { } }
    if (WB.dt && pre !== undefined && WB.preApplied !== v) { WB.preApplied = v; const L = wbL(WB.dt), st = decodeURIComponent(pre); if (L.status !== st) { L.status = st; L.loaded = false; L.rows = []; } }
    return `<div id="wbroot" ${WB.cfg || WB.cfgErr ? 'data-drawn="1"' : ''}>${wbBody()}</div>`; };
  WB.mount = () => { wbBind(); wbEnsure(); };

