  /* ---------------- command bar, bell and Order 360 (v11, phase 5) ----------------
     Ctrl/⌘K opens one box that jumps to any page, runs a few actions, and searches ERPNext records
     (command_center.search.search, permission-aware). The bell reads the person's Notification Log.
     Order 360 adds shipping, billing, payments, purchase and work orders and comments under #so-<name>,
     and shows a closed or completed order on its own instead of "Order not open". */
  const CMD_API = 'illumenate_lighting.command_center.search.';
  const NT_API = 'illumenate_lighting.command_center.notifications.';
  async function getJSON(method, args) {
    const qs = new URLSearchParams(args || {}).toString();
    const r = await fetch('/api/method/' + method + (qs ? '?' + qs : ''), { credentials: 'same-origin', headers: { Accept: 'application/json' } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { let msg = r.status + ''; try { msg = JSON.parse(JSON.parse(j._server_messages)[0]).message; } catch (e) { msg = j.exception || msg; } throw new Error(String(msg).replace(/<[^>]+>/g, '')); }
    return j.message;
  }
  const CMD = { q: '', sel: 0, items: [], hits: [], busy: false, seq: 0, t: 0 };
  const CMD_KIND = { 'Sales Order': 'orders', Quotation: 'quotes', 'Purchase Order': 'purch', 'Work Order': 'mfg', 'Material Request': 'purch', 'HD Ticket': 'inbox', Project: 'work', 'Sales Invoice': 'finance', 'Delivery Note': 'ship', Customer: 'desk', Supplier: 'purch', Item: 'catalog' };
  function cmdActions(q) {
    const pages = sideItems().flatMap(([g, items]) => items.map(it => ({ kind: 'page', label: it[1], sub: g, ic: it[2], href: it[0].startsWith('/') ? it[0] : '#' + it[0], ext: it[0].startsWith('/') })));
    const acts = [
      { kind: 'act', label: 'Add task', sub: 'Action', ic: 'work', run: () => { const b = $('#ccadd'); if (b) b.click(); } },
      { kind: 'act', label: 'Refresh from ERPNext', sub: 'Action', ic: 'more', run: () => load(true) },
      { kind: 'page', label: 'Warehouse TV', sub: 'Full-screen floor board', ic: 'mfg', href: '#tv/mfg' },
      { kind: 'page', label: 'Office TV', sub: 'Full-screen pipeline board', ic: 'exec', href: '#tv/exec' },
      { kind: 'act', label: 'Keyboard shortcuts', sub: 'Action', ic: 'more', run: () => keysHelp() },
      { kind: 'act', label: root.classList.contains('dark') ? 'Light theme' : 'Dark theme', sub: 'Action', ic: 'settings', run: () => { pref('dark', !pref('dark')); applyPrefs(); } },
    ];
    const t = q.toLowerCase(), list = pages.concat(acts).filter(x => !t || x.label.toLowerCase().includes(t) || x.sub.toLowerCase().includes(t));
    if (q && LOGGED && typeof MD !== 'undefined') list.push({ kind: 'act', label: `Add “${q}” to My Desk`, sub: 'Quick add · dates like “fri” and refs like SO-1234 work', ic: 'desk', run: () => cmdQuickAdd(q) });
    return list.slice(0, q ? 8 : 30);
  }
  async function cmdQuickAdd(text) {
    try { await call('illumenate_lighting.command_center.my_desk.quick_add', { text }); toast('Added to My Desk'); if (typeof mdFetch === 'function') mdFetch(true); }
    catch (e) { toast('Could not add: ' + esc(e.message)); }
  }
  function cmdOpen() {
    let o = $('#cccmd');
    if (!o) {
      o = document.createElement('div'); o.id = 'cccmd'; o.className = 'cc-cmd'; o.setAttribute('role', 'dialog'); o.setAttribute('aria-label', 'Search and commands');
      o.innerHTML = `<div class="cmd-box"><div class="cmd-in"><svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><circle cx="9" cy="9" r="6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M14 14l4 4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        <input id="cccmdq" type="text" autocomplete="off" spellcheck="false" placeholder="Search orders, quotes, customers, items… or jump to a page" aria-controls="cccmdr"><kbd>Esc</kbd></div>
        <div class="cmd-r" id="cccmdr" role="listbox"></div><div class="cmd-foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span></div></div>`;
      root.appendChild(o);
      o.addEventListener('click', e => { if (e.target === o) cmdClose(); });
      const inp = o.querySelector('#cccmdq');
      inp.addEventListener('input', () => { CMD.q = inp.value.trim(); CMD.sel = 0; CMD.hits = []; cmdDraw(); cmdSearch(); });
      inp.addEventListener('keydown', e => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cmdClose(); }
        else if (e.key === 'ArrowDown') { e.preventDefault(); CMD.sel = Math.min(CMD.items.length - 1, CMD.sel + 1); cmdDraw(); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); CMD.sel = Math.max(0, CMD.sel - 1); cmdDraw(); }
        else if (e.key === 'Enter') { e.preventDefault(); cmdRun(CMD.items[CMD.sel], e.ctrlKey || e.metaKey); }
      });
    }
    CMD.q = ''; CMD.sel = 0; CMD.hits = [];
    const inp = o.querySelector('#cccmdq'); inp.value = '';
    o.classList.add('on'); cmdDraw(); inp.focus();
  }
  function cmdClose() { const o = $('#cccmd'); if (o) o.classList.remove('on'); }
  function cmdSearch() {
    clearTimeout(CMD.t); const q = CMD.q, seq = ++CMD.seq;
    if (q.length < 2 || !LOGGED) { CMD.busy = false; return; }
    CMD.busy = true; cmdDraw();
    CMD.t = setTimeout(async () => {
      try { const r = await getJSON(CMD_API + 'search', { q }); if (seq !== CMD.seq) return; CMD.hits = (r && r.hits) || []; }
      catch (e) { if (seq !== CMD.seq) return; CMD.hits = []; CMD.err = e.message; }
      CMD.busy = false; cmdDraw();
    }, 180);
  }
  function cmdDraw() {
    const r = $('#cccmdr'); if (!r) return;
    const recs = CMD.hits.map(h => ({ kind: 'rec', label: h.title === h.name ? h.name : `${h.name} · ${h.title}`, sub: h.dt + (h.sub ? ' · ' + h.sub : ''), ic: CMD_KIND[h.dt] || 'more', href: h.href, ext: !h.inside }));
    const acts = cmdActions(CMD.q);
    CMD.items = CMD.q ? recs.concat(acts) : acts;
    CMD.sel = Math.min(CMD.sel, Math.max(0, CMD.items.length - 1));
    const sec = (title, list, off) => list.length ? `<div class="cmd-h">${esc(title)}</div>` + list.map((x, i) => `<div class="cmd-i ${off + i === CMD.sel ? 'on' : ''}" role="option" aria-selected="${off + i === CMD.sel}" data-ci="${off + i}">${icon(x.ic)}<span class="cmd-l">${esc(x.label)}</span><span class="cmd-s">${esc(x.sub)}</span>${x.ext ? '<span class="cmd-x">↗</span>' : ''}</div>`).join('') : '';
    const busy = CMD.busy ? '<div class="cmd-h">Searching ERPNext…</div>' : CMD.q.length >= 2 && !recs.length ? '<div class="cmd-h">No records match</div>' : '';
    r.innerHTML = CMD.q ? sec('Records', recs, 0) + busy + sec('Pages and actions', acts, recs.length) : sec('Pages and actions', acts, 0);
    r.querySelectorAll('[data-ci]').forEach(el => { el.onclick = e => cmdRun(CMD.items[+el.dataset.ci], e.ctrlKey || e.metaKey); el.onmousemove = () => { if (CMD.sel !== +el.dataset.ci) { CMD.sel = +el.dataset.ci; cmdDraw(); } }; });
    const on = r.querySelector('.cmd-i.on'); if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest' });
  }
  function cmdRun(x, newTab) {
    if (!x) return; cmdClose();
    if (x.run) return x.run();
    if (x.ext || newTab) window.open(x.href, '_blank', 'noopener'); else location.hash = x.href.replace(/^#/, '');
  }

  /* bell: the person's ERPNext notifications */
  const NT = { data: null, at: 0, busy: false };
  async function ntFetch() {
    if (!LOGGED || NT.busy) return; NT.busy = true;
    try { NT.data = await getJSON(NT_API + 'get'); NT.at = Date.now(); } catch (e) { NT.err = e.message; } finally { NT.busy = false; }
    ntBadge(); ntDraw();
  }
  function ntBadge() { const b = $('#ccbell'); if (!b) return; const n = NT.data ? NT.data.unread : 0; b.querySelector('.bell-n').textContent = n > 99 ? '99+' : n || ''; b.classList.toggle('has', n > 0); b.setAttribute('aria-label', n ? `${n} unread notifications` : 'Notifications'); }
  const ago = at => { const s = (Date.now() - new Date(String(at).replace(' ', 'T')).getTime()) / 1000; return !isFinite(s) ? '' : s < 3600 ? Math.max(1, Math.round(s / 60)) + 'm' : s < 86400 ? Math.round(s / 3600) + 'h' : Math.round(s / 86400) + 'd'; };
  function ntDraw() {
    const p = $('#ccbellpop'); if (!p) return;
    const X = NT.data;
    p.innerHTML = `<div class="nt-h"><b>Notifications</b>${X && X.unread ? '<button type="button" class="cc-btn ghost" data-ntall>Mark all read</button>' : ''}</div>` +
      (!X ? `<div class="nt-e">${NT.err ? 'Could not load: ' + esc(NT.err) : 'Loading…'}</div>` : X.items.length ? X.items.map(n => `<a class="nt-i ${n.read ? '' : 'unread'}" href="${esc(n.href)}" data-nt="${esc(n.name)}"${n.href.startsWith('#') ? '' : ' target="_blank" rel="noopener"'}>
        <span class="nt-s">${esc(n.subject)}</span><span class="nt-m">${esc([n.type, n.from_user && (SHORT[n.from_user] || n.from_user)].filter(Boolean).join(' · '))}<span>${esc(ago(n.at))}</span></span></a>`).join('') : '<div class="nt-e">Nothing new</div>') +
      '<a class="nt-all" target="_blank" rel="noopener" href="/app/notification-log">All notifications in ERPNext</a>';
    p.querySelectorAll('[data-nt]').forEach(a => a.addEventListener('click', () => { const n = X.items.find(i => i.name === a.dataset.nt); if (n && !n.read) { n.read = 1; X.unread = Math.max(0, X.unread - 1); ntBadge(); call(NT_API + 'mark_read', { name: n.name }).catch(() => {}); } $('#ccbellw').open = false; }));
    const all = p.querySelector('[data-ntall]'); if (all) all.onclick = async () => { all.disabled = true; try { await call(NT_API + 'mark_read', {}); X.items.forEach(i => { i.read = 1; }); X.unread = 0; ntBadge(); ntDraw(); } catch (e) { toast('Could not mark read: ' + esc(e.message)); all.disabled = false; } };
  }
  function cmdInit() {
    const acts = $('.cc-actions'); if (!acts) return;
    if (SHELL && !$('#cccmdb')) {
      const b = document.createElement('button'); b.type = 'button'; b.id = 'cccmdb'; b.className = 'cc-btn ghost cmd-b'; b.title = 'Search everything (Ctrl+K)';
      b.innerHTML = `<svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true"><circle cx="9" cy="9" r="6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M14 14l4 4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg><span>Search</span><kbd>${/Mac/.test(navigator.platform || '') ? '⌘' : 'Ctrl'} K</kbd>`;
      b.onclick = cmdOpen; acts.insertBefore(b, acts.firstChild);
    }
    if (LOGGED && !$('#ccbellw')) {
      const d = document.createElement('details'); d.id = 'ccbellw'; d.className = 'ql-menu bell-menu no-print';
      d.innerHTML = `<summary class="cc-btn ghost bell" id="ccbell" aria-label="Notifications" title="Notifications"><svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M5 14V9a5 5 0 0 1 10 0v5l1.5 1.5h-13zM8.5 17.5a1.6 1.6 0 0 0 3 0" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg><span class="bell-n"></span></summary><div class="ql-pop nt-pop" id="ccbellpop"></div>`;
      d.addEventListener('toggle', () => { if (d.open) { ntDraw(); if (Date.now() - NT.at > 30000) ntFetch(); } });
      acts.insertBefore(d, acts.firstChild);
      ntFetch(); setInterval(() => { if (!document.hidden) ntFetch(); }, 180000);
    }
  }

  /* Order 360 */
  const O3 = { cache: {}, busy: {} };
  async function o3Fetch(so) {
    if (O3.busy[so]) return; O3.busy[so] = true;
    try { O3.cache[so] = { at: Date.now(), data: await getJSON(CMD_API + 'order_360', { name: so }) }; }
    catch (e) { O3.cache[so] = { at: Date.now(), err: e.message }; }
    finally { O3.busy[so] = false; }
    o3Draw(so);
  }
  function o3Mount(so) {
    if (!LOGGED) return; const c = O3.cache[so];
    if (c) o3Draw(so);
    if (!c || Date.now() - c.at > 60000) o3Fetch(so);
  }
  const o3Status = (st, ds) => ds === 0 ? badge('Draft', 'warn') : /overdue|unpaid/i.test(st || '') ? badge(st, 'bad') : /paid|completed|delivered|closed|to bill/i.test(st || '') ? badge(st, 'good') : st ? badge(st, 'info') : '';
  function o3Rows(X) {
    const rows = [];
    X.delivery_notes.forEach(d => rows.push([d.posting_date, 'Shipped', link('delivery-note', d.name), o3Status(d.status, d.docstatus), d.grand_total, d.tracking_number || d.lr_no ? 'Tracking ' + esc(d.tracking_number || d.lr_no) : '']));
    X.invoices.forEach(i => rows.push([i.posting_date, 'Invoiced', link('sales-invoice', i.name, short(i.name)), o3Status(i.status, i.docstatus), i.grand_total,
      (i.outstanding_amount > 0.005 ? `${money(i.outstanding_amount)} owed${i.due_date ? ' · due ' + fmtd(i.due_date) : ''}` : 'Paid in full') + (i.custom_qbo_payment_link && i.outstanding_amount > 0.005 ? ` · <a target="_blank" rel="noopener" href="${esc(i.custom_qbo_payment_link)}">Pay link</a>` : '')]));
    X.payments.forEach(p => rows.push([p.posting_date, 'Paid', link('payment-entry', p.name), o3Status(p.docstatus ? 'Received' : '', p.docstatus), p.paid_amount, esc([p.mode_of_payment, p.reference_no].filter(Boolean).join(' · '))]));
    X.purchase_orders.forEach(p => rows.push([p.transaction_date, 'Purchased', link('purchase-order', p.name), o3Status(p.status, p.docstatus), p.grand_total, esc(p.supplier || '') + (p.ill_eta || p.schedule_date ? ' · ETA ' + fmtd(p.ill_eta || p.schedule_date) : '')]));
    X.work_orders.forEach(w => rows.push([w.planned_start_date, 'Building', link('work-order', w.name), o3Status(w.status, w.docstatus), null, `${esc(w.production_item || '')} · ${+(w.produced_qty || 0)} of ${+(w.qty || 0)}`]));
    return rows.sort((a, b) => String(a[0] || '9').localeCompare(String(b[0] || '9')));
  }
  function o3Draw(so) {
    const el = $('#so360'); if (!el || el.dataset.so !== so) return;
    const c = O3.cache[so];
    if (!c) { el.innerHTML = '<div class="card s12"><div class="skel"></div></div>'; return; }
    if (c.err) { el.innerHTML = `<div class="card s12 err">Couldn't load the order history: ${esc(c.err)}</div>`; return; }
    const X = c.data, o = X.order || {}, rows = o3Rows(X), mn = X.money || {};
    const head = el.dataset.alone ? header(esc(short(so)), `${esc(o.customer_name || o.customer || '')} · ${esc(o.status || '')} · ordered ${fmtd(o.transaction_date)} · ${money(o.grand_total)}`,
      `<a class="cc-btn soft" target="_blank" rel="noopener" href="/app/sales-order/${encodeURIComponent(so)}" style="text-decoration:none">Open in ERPNext</a>`) : '';
    const pct = v => Math.round(+v || 0) + '%';
    const chips = `<div class="o3-chips"><span class="md-b"><b>${pct(o.per_delivered)}</b> delivered</span><span class="md-b"><b>${pct(o.per_billed)}</b> billed</span><span class="md-b"><b>${money(mn.paid)}</b> paid</span><span class="md-b ${mn.owed > 0.005 ? 'warn' : ''}"><b>${money(mn.owed)}</b> still owed</span>${o.po_no ? `<span class="md-b">Customer PO <b>${esc(o.po_no)}</b></span>` : ''}</div>`;
    const table = rows.length ? `<table class="o3-t"><thead><tr><th>Date</th><th>Step</th><th>Document</th><th>Status</th><th class="num">Amount</th><th>Detail</th></tr></thead><tbody>${rows.map(r => `<tr><td>${fmtd(r[0])}</td><td>${esc(r[1])}</td><td>${r[2]}</td><td>${r[3]}</td><td class="num">${r[4] == null ? '' : money(r[4])}</td><td class="small">${r[5] || ''}</td></tr>`).join('')}</tbody></table>` : '<div class="empty" style="padding:8px">Nothing shipped, billed or bought for this order yet</div>';
    const notes = X.comments.length ? X.comments.map(n => `<div class="o3-c"><span class="small">${esc(SHORT[n.owner] || n.owner)} · ${esc(fmtd(n.creation))}</span><div>${esc(n.content)}</div></div>`).join('') : '<div class="empty" style="padding:8px">No comments</div>';
    el.innerHTML = head + `<div class="grid">${card('Order 360', 'Shipping, billing, payments, purchasing and building for this order, oldest first', o3Edits(o) + chips + table, 's8')}${card('Comments', 'Latest on the sales order', notes, 's4')}</div>`;
  }
