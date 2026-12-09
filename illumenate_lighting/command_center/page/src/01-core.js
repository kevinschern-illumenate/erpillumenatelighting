  /* ---------------- data ---------------- */
  function lockScreen(kind) {
    root.classList.add('locked'); $('#ccnav').innerHTML = ''; $('#ccstamp').textContent = 'Restricted';
    $('#ccmain').innerHTML = `<div class="lock"><div class="lock-i">🔒</div><h1>${kind === 'login' ? 'Log in to view the Command Center' : 'You don\'t have access yet'}</h1>
      <p>${kind === 'login' ? 'This page is only visible to selected ilLumenate team members. Log in with your ERPNext account to continue.' : `You're signed in as <b>${esc(USER)}</b>, but this account isn't on the Command Center list. Ask Kevin to add the <b>Command Center Viewer</b> role to your user.`}</p>
      ${kind === 'login' ? '<a class="cc-btn primary" href="/login?redirect-to=/command-center" style="text-decoration:none;display:inline-flex">Log in</a>' : '<a class="cc-btn soft" href="/app" style="text-decoration:none;display:inline-flex">Go to ERPNext</a>'}</div>`;
  }
  async function load(manual) {
    const b = $('#ccrefresh');
    if (manual) { b.disabled = true; b.classList.add('spinning'); }
    try {
      const r = await fetch(API + '?_=' + Date.now(), { credentials: 'same-origin', headers: { Accept: 'application/json' } });
      if (r.status === 403 || (!LOGGED && !r.ok)) { lockScreen('login'); return; }
      if (!r.ok) { let msg = ''; try { const jj = await r.json(); msg = JSON.parse(JSON.parse(jj._server_messages)[0]).message; } catch (e) { }
        if (/access/i.test(msg)) { lockScreen('denied'); return; } throw new Error('ERPNext answered ' + r.status); }
      root.classList.remove('locked');
      // a manual Refresh also re-reads access (catalog tab), so a new role shows without reloading the page
      if (manual) WHO = null;
      D = (await r.json()).message; prep(); PL.stale = true; render(); whoami();
      if (manual) toast('Up to date with ERPNext');
    } catch (e) { $('#ccmain').innerHTML = `<div class="err">Couldn't load data from ERPNext: ${esc(e.message)}. <button type="button" class="cc-btn soft" id="ccretry">Try again</button></div>`; const rb = $('#ccretry'); if (rb) rb.onclick = () => load(true); }
    finally { b.disabled = false; b.classList.remove('spinning'); }
  }
  function prep() {
    TODAY = D.today; D.noteNames = D.note_names || {};
    TEAM = D.users.filter(u => !SYS.test(u.name));
    D.users.forEach(u => { SHORT[u.name] = (u.full_name || u.name).split(' ')[0]; });
    TEAM.forEach((u, i) => { NAMES[u.name] = SHORT[u.name]; COLOR[u.name] = PCOL[i % PCOL.length]; });
    const seen = {}, todos = [];
    D.todos.forEach(x => {
      if (x.reference_type === 'Task') return;
      const raw = x.description || '';
      const m = raw.match(/\[(ad-hoc|email|review|cleanup|meeting)\] Owners:\s*([^<\n]*)/);
      const tag = m ? m[1] : ((x._user_tags || '').replace(/^,/, '') || null);
      const owners = m ? m[2].split(',').map(s => s.trim()).filter(Boolean) : [x.allocated_to];
      const tmp = document.createElement('div'); tmp.innerHTML = raw;
      const p = tmp.querySelector('p'); const title = (p ? p.textContent : tmp.textContent).trim();
      const mail = (raw.match(/href="(https:\/\/mail\.google\.com[^"]+)"/) || [])[1];
      let notes = ''; if (p) { p.remove(); notes = tmp.textContent.replace(/\[(ad-hoc|email|review|cleanup|meeting)\] Owners:.*$/s, '').replace('Email thread (kevins@ inbox): open in Gmail', '').trim(); }
      const nice = title.replace(/^Assignment for (.+?) (ilL-SAL-ORD-)?(\S.*)$/, (_, dt, p, n) => dt + ' ' + n);
      const key = tag ? title : x.name;
      if (seen[key]) { seen[key].ids.push(x.name); return; }
      const row = { id: x.name, ids: [x.name], title: nice || '(no description)', notes, owners, due: x.date, priority: x.priority,
        source: tag === 'email' ? 'kevins@' : tag === 'ad-hoc' ? 'ad hoc' : tag === 'meeting' ? 'meeting' : 'ERPNext', tag, mail: mail ? mail.replace(/&amp;/g, '&') : null,
        url: '/app/todo/' + x.name, ref: x.reference_type ? { dt: x.reference_type, name: x.reference_name } : null, private: tag === 'email', kind: 'todo' };
      seen[key] = row; todos.push(row);
    });
    D.T = todos;
    D.tasks.forEach(t => { t.owners = JSON.parse(t._assign || '[]'); t.exp_end_date = t.exp_end_date ? String(t.exp_end_date).slice(0, 10) : null; });
    D.tk.forEach(t => { t.assignedL = JSON.parse(t.assigned || '[]'); });
    prepProjects(); prepPipe();
  }
  function allTasks() {
    const t = D.T.map(x => ({ ...x, status: x.due && x.due < TODAY ? 'Overdue' : 'Open' }));
    D.tasks.forEach(x => t.push({ id: x.name, ids: [], title: x.subject, owners: x.owners, due: x.exp_end_date, priority: x.priority, source: 'ERPNext', tag: 'project',
      status: x.exp_end_date && x.exp_end_date < TODAY ? 'Overdue' : 'Open', url: '/app/task/' + x.name, ref: { dt: 'Project', name: x.project }, kind: 'task' }));
    D.tk.filter(x => x.status === 'Open').forEach(x => t.push({ id: 'HD-' + x.name, ids: [], title: 'Help desk ' + x.name + ': ' + (x.subject || ''), owners: x.assignedL, due: null,
      priority: x.age > 2 ? 'High' : 'Medium', source: 'sales@ (help desk)', status: x.age > 2 ? 'Overdue' : 'Open', url: '/helpdesk/tickets/' + x.name, kind: 'ticket', age: x.age }));
    return t.filter(x => !(S.meeting && x.private));
  }
  const passes = x => (!S.person || (x.owners || []).includes(S.person)) && (!S.mine || (x.owners || []).includes(USER)) &&
    (!S.source || x.source === S.source) && (!S.status || x.status === S.status) && (!S.q || JSON.stringify(x).toLowerCase().includes(S.q));
  const rowOK = o => !S.q || JSON.stringify(o).toLowerCase().includes(S.q);
  const avatar = e => `<span class="avatar" title="${esc(SHORT[e] || e)}" style="background:${COLOR[e] || '#98a2b3'}">${esc((SHORT[e] || e || '?').slice(0, 1).toUpperCase())}</span>`;
  const avs = list => (list || []).length ? `<span class="avs">${list.map(avatar).join('')}</span>` : '<span class="calc">Unassigned</span>';

  /* ---------------- charts ---------------- */
  function tipOn(el, html, e) { const t = el.querySelector('.tip'), b = el.getBoundingClientRect(); t.innerHTML = html; t.style.display = 'block';
    t.style.left = Math.max(0, Math.min(e.clientX - b.left + 14, b.width - t.offsetWidth - 4)) + 'px'; t.style.top = (e.clientY - b.top - t.offsetHeight - 10) + 'px'; }
  const tipOff = el => el.querySelector('.tip').style.display = 'none';
  const niceStep = max => { const raw = max / 4, p = Math.pow(10, Math.floor(Math.log10(raw || 1))), n = raw / p; return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * p; };
  function vbars(el, cats, series, o = {}) {
    if (!el) return;
    const W = el.clientWidth || 600, H = o.h || 240, pl = 44, pb = 28, pt = 26;
    const max = Math.max(o.target || 0, ...series.flatMap(s => s.values), 1) * 1.1, y = v => pt + (H - pt - pb) * (1 - v / max);
    const gw = (W - pl - 6) / cats.length, gap = 3, bw = Math.min(30, (gw * 0.62 - gap * (series.length - 1)) / series.length);
    let s = ''; const step = niceStep(max);
    for (let v = 0; v <= max; v += step) s += `<line x1="${pl}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="${v ? '#f2f4f7' : '#eaecf0'}"/><text x="${pl - 8}" y="${y(v) + 4}" font-size="11" text-anchor="end" fill="#98a2b3">${o.fmt ? o.fmt(v) : v}</text>`;
    cats.forEach((c, i) => {
      const x0 = pl + i * gw + (gw - (bw * series.length + gap * (series.length - 1))) / 2;
      series.forEach((sr, j) => { const v = Math.max(sr.values[i] || 0, 0), x = x0 + j * (bw + gap), top = y(v), h = H - pb - top, r = Math.min(4, h, bw / 2);
        if (h > 0) s += `<path d="M${x},${H - pb}V${top + r}q0,-${r} ${r},-${r}h${bw - 2 * r}q${r},0 ${r},${r}V${H - pb}Z" fill="${sr.color}" ${o.dim && i !== cats.length - 1 ? 'opacity=".85"' : ''}/>`;
        if (o.labels && v) s += `<text x="${x + bw / 2}" y="${top - 6}" font-size="11" font-weight="600" text-anchor="middle" fill="#475467">${o.fmt ? o.fmt(v) : v}</text>`; });
      s += `<text x="${pl + i * gw + gw / 2}" y="${H - 8}" font-size="11.5" text-anchor="middle" fill="#98a2b3">${esc(c)}</text><rect x="${pl + i * gw}" y="${pt}" width="${gw}" height="${H - pt - pb}" fill="transparent" data-i="${i}"/>`;
    });
    if (o.target) s += `<line x1="${pl}" x2="${W}" y1="${y(o.target)}" y2="${y(o.target)}" stroke="#f39c12" stroke-width="1.5" stroke-dasharray="4 4"/><text x="${W - 2}" y="${y(o.target) - 8}" font-size="11" text-anchor="end" fill="#b54708" font-weight="500">${esc(o.targetLabel || '')}</text>`;
    el.innerHTML = (series.length > 1 ? `<div class="legend" style="margin-bottom:8px">${series.map(sr => `<span><i style="background:${sr.color}"></i>${esc(sr.name)}</span>`).join('')}</div>` : '') + `<svg width="100%" height="${H}" style="display:block">${s}</svg><div class="tip"></div>`;
    el.querySelectorAll('rect[data-i]').forEach(r => { r.onmousemove = e => { const i = +r.dataset.i; tipOn(el, `<b>${esc(cats[i])}</b><br>` + series.map(sr => `${esc(sr.name)}: ${o.fmt ? o.fmt(sr.values[i] || 0) : sr.values[i] || 0}`).join('<br>') + (o.extra ? o.extra(i) : ''), e); }; r.onmouseleave = () => tipOff(el); });
  }
  function hbars(rows, o = {}) {
    const max = o.max || Math.max(...rows.map(r => Math.abs(r.value)), 1);
    if (!rows.length) return '<div class="empty">Nothing to show</div>';
    return `<div style="--lw:${o.lw || '150px'}">${rows.map(r => `<div class="hbar" title="${esc(r.title || '')}"><div class="lb">${r.html || esc(r.label)}</div>
      <div class="tr"><i style="width:${Math.max(2, Math.min(100, Math.abs(r.value) / max * 100))}%;background:${r.color || o.color || '#2a78d6'}"></i></div><div class="vl">${o.fmt ? o.fmt(r.value) : r.value}</div></div>`).join('')}</div>`;
  }
  function dbars(rows, fmt) {
    if (!rows.length) return '<div class="empty">Nothing to show</div>';
    return `<div class="legend" style="margin-bottom:8px"><span><i style="background:#eb6834"></i>Down</span><span><i style="background:#2a78d6"></i>Up</span><span class="calc">Bars are capped at ±100%; labels show the real change</span></div>` +
      rows.map(r => { const w = Math.min(100, Math.abs(r.value)) / 2; return `<div class="hbar" style="--lw:190px" title="${esc(r.title || '')}"><div class="lb">${r.html}</div>
      <div style="position:relative;height:10px;background:var(--line2);border-radius:6px"><div style="position:absolute;left:50%;top:-3px;bottom:-3px;width:1px;background:#d0d5dd"></div>
      <i style="position:absolute;top:0;height:100%;border-radius:6px;${r.value < 0 ? `right:50%;width:${w}%` : `left:50%;width:${w}%`};background:${r.value < 0 ? '#eb6834' : '#2a78d6'}"></i></div>
      <div class="vl" style="color:${r.value <= -40 ? 'var(--badt)' : 'var(--ink2)'}">${fmt(r.value)}</div></div>`; }).join('');
  }
  function ring(val, goal, color, sub, size = 132) {
    const n = typeof val === 'number', pct = n ? Math.min(1, goal ? val / goal : 0) : 0, R = size / 2 - 10, C = 2 * Math.PI * R, c = size / 2;
    return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" style="flex:none"><circle cx="${c}" cy="${c}" r="${R}" fill="none" stroke="#f2f4f7" stroke-width="10"/>
      ${pct ? `<circle cx="${c}" cy="${c}" r="${R}" fill="none" stroke="${color}" stroke-width="10" stroke-linecap="round" stroke-dasharray="${C * pct} ${C}" transform="rotate(-90 ${c} ${c})"/>` : ''}
      <text x="${c}" y="${c + 2}" text-anchor="middle" font-size="${size / 4.6}" font-weight="700" fill="#101828" letter-spacing="-1">${esc(val)}</text><text x="${c}" y="${c + size / 6.5}" text-anchor="middle" font-size="11.5" fill="#98a2b3">${esc(sub)}</text></svg>`;
  }
  const meter = (pct, mark, color) => `<div class="meter"><i style="width:${Math.min(100, Math.max(0, pct * 100))}%;${color ? 'background:' + color : ''}"></i>${mark != null ? `<b style="left:${Math.min(100, mark * 100)}%" title="pace marker"></b>` : ''}</div>`;
  const stat = (eyebrow, v, d, cls = '', extra = '') => `<div class="card stat"><div class="eyebrow">${eyebrow}</div><div class="v ${cls}">${v}</div>${d ? `<div class="d">${d}</div>` : ''}${extra}</div>`;
  const card = (title, sub, body, cls = '', right = '') => `<div class="card ${cls}"><div class="card-h"><div><h2>${title}</h2>${sub ? `<div class="sub">${sub}</div>` : ''}</div>${right}</div>${body}</div>`;
  const tableCard = (title, sub, head, rows, right = '', span = 's12') => `<div class="card flush ${span}"><div class="card-h"><div><h2>${title}</h2>${sub ? `<div class="sub">${sub}</div>` : ''}</div>${right}</div>
    <div class="tw"><table><thead><tr>${head.map(h => `<th class="${h.startsWith('#') ? 'num' : ''}">${h.replace(/^#/, '')}</th>`).join('')}</tr></thead><tbody>${rows.join('') || `<tr><td colspan="${head.length}" class="empty">Nothing here right now</td></tr>`}</tbody></table></div></div>`;

  /* ---------------- metrics ---------------- */
  function M() {
    const day = +TODAY.slice(8, 10), dim = new Date(+TODAY.slice(0, 4), +TODAY.slice(5, 7), 0).getDate(), pace = day / dim;
    const newThis = D.newd.filter(x => x.month === TODAY.slice(0, 7));
    const firm = D.purch.filter(r => r.short_firm > 0), late = firm.filter(r => r.late);
    const past = D.ship.filter(s => s.delivery && s.delivery < TODAY);
    const dup = D.mfg.filter(w => w.flag !== 'Active'), act = D.mfg.filter(w => w.flag === 'Active');
    const openReq = D.reqs.filter(r => r.open), oldReq = openReq.filter(r => r.age > 2);
    const tOpen = D.tk.filter(t => t.status === 'Open'), tOld = tOpen.filter(t => t.age > 2);
    const tasks = allTasks(), overdue = tasks.filter(x => x.status === 'Overdue');
    const ago = n => { const t = new Date(TODAY + 'T12:00'); t.setDate(t.getDate() - n); return t.toISOString().slice(0, 10); };
    const tw = D.tk.filter(t => t.created >= ago(7)), lw = D.tk.filter(t => t.created >= ago(14) && t.created < ago(7));
    const recN = ((D.notes['Command Center – Recommendations'] || '').match(/<li/g) || []).length;
    return { pace, newThis, new3k: newThis.filter(x => x.this_month >= 3000), firm, late, past, dup, act, openReq, oldReq, tOpen, tOld, tasks, overdue, tw, lw, recN,
      spifQ: D.spif.filter(x => x.eligible), goalPace: Math.round(D.fin.goal * pace) };
  }
  function phases(m) {
    const f = D.fin;
    return [
      { k: 'overview', n: 'Overview' },
      { k: 'score', n: 'Break-even', v: `${m.newThis.length}/8`, l: `New dealers this month · ${m.new3k.length} at $3K+`, s: m.newThis.length >= 8 * m.pace ? ['On pace', 'good'] : m.newThis.length >= 4 * m.pace ? ['Behind', 'warn'] : ['Act now', 'bad'], p: m.newThis.length / 8, mark: m.pace },
      (() => { const u = PU.data && PU.data.summary; if (!u) return { k: 'purch', n: 'Purchasing', v: m.firm.length, l: `Lines short · ${m.late.length} past order-by`, s: m.late.length ? ['Act now', 'bad'] : m.firm.length ? ['Watch', 'warn'] : ['Clear', 'good'], c: m.firm.length };
        const n = (u.to_order || {}).count || 0, late = (u.to_order || {}).late || 0, od = (u.pos || {}).overdue || 0;
        return { k: 'purch', n: 'Purchasing', v: n, l: `Lines short · ${late} past order-by · ${od} PO${od === 1 ? '' : 's'} overdue`, s: late || od ? ['Act now', 'bad'] : n ? ['Watch', 'warn'] : ['Clear', 'good'], c: n }; })(),
      { k: 'mfg', n: 'Manufacturing', v: m.act.length, l: `Active work orders · ${m.dup.length} duplicate or stale`, s: m.dup.length ? ['Clean up', 'warn'] : ['OK', 'good'] },
      { k: 'ship', n: 'Shipping', v: `${m.past.length}/${D.ship.length}`, l: 'Open orders past delivery date', s: m.past.length > 2 ? ['Act now', 'bad'] : m.past.length ? ['Watch', 'warn'] : ['On time', 'good'], p: D.ship.length ? 1 - m.past.length / D.ship.length : 1, pc: '#12b76a', c: m.past.length },
      { k: 'req', n: 'Requests', v: m.openReq.length, l: `Open · ${m.oldReq.length} older than 2 business days`, s: m.oldReq.length ? ['Follow up', 'warn'] : ['OK', 'good'], c: m.openReq.length },
      { k: 'inbox', n: 'Inbox', v: m.tw.length, l: `Tickets this week (last week ${m.lw.length}) · ${m.tOld.length} waiting > 2 days`, s: m.tOld.length > 3 ? ['Act now', 'bad'] : m.tOld.length ? ['Watch', 'warn'] : ['OK', 'good'], c: m.tOpen.length },
      { k: 'fin', n: 'Finance', v: kfmt(f.mtd), l: `Invoiced this month · on-pace target ${kfmt(m.goalPace)}`, s: f.mtd >= m.goalPace ? ['On pace', 'good'] : f.mtd >= m.goalPace * 0.6 ? ['Behind', 'warn'] : ['Act now', 'bad'], p: f.mtd / f.goal, mark: m.pace },
      { k: 'tasks', n: 'Tasks', v: m.overdue.length, l: `Overdue of ${m.tasks.length} open tasks`, s: m.overdue.length > 10 ? ['Act now', 'bad'] : m.overdue.length ? ['Watch', 'warn'] : ['Clear', 'good'], c: m.overdue.length },
      { k: 'projects', n: 'Projects', v: D.projects.filter(p => p.tasks && p.tasks.length && p.status === 'Open').length, l: `Active projects · ${D.ptasks.filter(t => t.status !== 'Completed' && t.exp_end_date && String(t.exp_end_date).slice(0, 10) < TODAY).length} overdue tasks`, s: D.ptasks.some(t => t.status !== 'Completed' && t.exp_end_date && String(t.exp_end_date).slice(0, 10) < TODAY) ? ['Behind', 'warn'] : ['On track', 'good'] },
      { k: 'rec', n: 'Recommendations', v: m.recN, l: 'Actions the data suggests', s: ['Review', 'info'] },
    ];
  }
  
  /* ---------------- pipeline config ----------------
     One list drives the stepper, the router, the tab highlight and the quick links: reorder here.
     Mirrors the dealer portal: Design → Quotes → Sales orders → … → Shipping → Service. */
  const STAGES = [
    { k: 'pipeline', n: 'Overview' }, { k: 'design', n: 'Design' }, { k: 'quotes', n: 'Quotes' }, { k: 'orders', n: 'Sales orders' },
    { k: 'purch', n: 'Purchasing' }, { k: 'mfg', n: 'Manufacturing' }, { k: 'ship', n: 'Shipping' }, { k: 'service', n: 'Service' },
  ];
  const PIPE = STAGES.map(x => x.k);
  // retired pages → their new home (old bookmarks and links keep working)
  const REDIRECT = { requests: 'pipeline' };

  /* quick links to the ERPNext doctype pages behind each section */
  const QL = {
    pipeline: [['Customers', '/app/customer'], ['Sales orders', '/app/sales-order'], ['Sales invoices', '/app/sales-invoice'], ['Sales partners (reps)', '/app/sales-partner'], ['Customer groups (tiers)', '/app/customer-group']],
    design: [['Projects', '/app/ill-project'], ['Fixture schedules', '/app/ill-project-fixture-schedule'], ['Drawing requests', '/app/ill-document-request'], ['Drawing reviews', '/app/ill-drawing-review'], ['Help desk', '/helpdesk/tickets']],
    quotes: [['+ New quotation', '/app/quotation/new'], ['Quotations', '/app/quotation'], ['Quote requests', '/app/ill-quote-request'], ['Quote offers', '/app/ill-quote-offer'], ['Help desk', '/helpdesk/tickets']],
    orders: [['+ New sales order', '/app/sales-order/new'], ['Sales orders', '/app/sales-order'], ['Order requests', '/app/ill-order-intake'], ['Order changes', '/app/ill-order-change'], ['Order tickets', '/helpdesk/tickets'], ['Delivery notes', '/app/delivery-note']],
    so: [['Sales orders', '/app/sales-order'], ['+ New delivery note', '/app/delivery-note/new'], ['+ New sales invoice', '/app/sales-invoice/new']],
    purch: [['+ New material request', '/app/material-request/new'], ['+ New purchase order', '/app/purchase-order/new'], ['Material requests', '/app/material-request'], ['RFQs', '/app/request-for-quotation'], ['Supplier quotations', '/app/supplier-quotation'], ['Purchase orders', '/app/purchase-order'], ['Inbound shipments', '/app/ill-inbound-shipment'], ['Purchase receipts', '/app/purchase-receipt'], ['Purchase invoices', '/app/purchase-invoice'], ['Landed cost vouchers', '/app/landed-cost-voucher'], ['Suppliers', '/app/supplier'], ['Customs tariff numbers', '/app/customs-tariff-number'], ['Stock balance', '/app/query-report/Stock%20Balance'], ['Items', '/app/item']],
    mfg: [['+ New work order', '/app/work-order/new'], ['Work orders', '/app/work-order'], ['Material requests (manufacture)', '/app/material-request?material_request_type=Manufacture'], ['BOMs', '/app/bom'], ['Production plans', '/app/production-plan'], ['Stock entries', '/app/stock-entry']],
    ship: [['+ New delivery note', '/app/delivery-note/new'], ['Delivery notes', '/app/delivery-note'], ['Shipments', '/app/shipment'], ['Sales orders to deliver', '/app/sales-order?status=%5B%22in%22%2C%5B%22To%20Deliver%22%2C%22To%20Deliver%20and%20Bill%22%5D%5D']],
    service: [['Help desk', '/helpdesk/tickets'], ['Account requests', '/app/ill-account-request'], ['Knowledge base', '/helpdesk/kb']],
    inbox: [['Help desk', '/helpdesk/tickets'], ['Ticket types (setup)', '/app/hd-ticket-type']],
    finance: [['+ New sales invoice', '/app/sales-invoice/new'], ['Sales invoices', '/app/sales-invoice'], ['Accounts receivable', '/app/query-report/Accounts%20Receivable'], ['Payment entries', '/app/payment-entry'], ['+ New purchase invoice', '/app/purchase-invoice/new'], ['Purchase invoices (bills)', '/app/purchase-invoice'], ['QuickBooks sync log', '/app/ill-qbo-sync-log']],
    work: [['Projects', '/app/project'], ['Tasks', '/app/task'], ['To-dos', '/app/todo?status=Open'], ['Project templates', '/app/project-template']],
    tasks: [['To-dos', '/app/todo?status=Open'], ['Tasks', '/app/task'], ['Projects', '/app/project']],
    project: [['Projects', '/app/project'], ['Tasks', '/app/task']],
    rec: [['Notes', '/app/note'], ['This week note', null], ['Recommendations note', null]],
  };
  let CUR_LINKS = null;
  function qlinks(k) {
    let l = QL[k]; if (!l) return '';
    if (k === 'rec') l = [['All notes', '/app/note'], ['Edit “This week”', '/app/note/' + ((D.noteNames || {})['Command Center – This week'] || '')], ['Edit “Recommendations”', '/app/note/' + ((D.noteNames || {})['Command Center – Recommendations'] || '')]];
    return `<div class="qlinks"><span class="small">In ERPNext:</span>${l.map(([n, u]) => `<a class="ql ${n.startsWith('+') ? 'new' : ''}" target="_blank" rel="noopener" href="${u}">${esc(n)}${n.startsWith('+') ? '' : ' <span>↗</span>'}</a>`).join('')}${LOGGED ? '' : '<span class="calc">ERPNext asks you to log in</span>'}</div>`;
  }

  let CUR_STEP = null, CUR_M = null;
  const header = (title, desc, right = '') => {
    if (SHELL) {   // new layout: one compact header row; the description is a tooltip, the ERPNext links a menu
      const ql = CUR_LINKS ? qlMenu(CUR_LINKS) : ''; CUR_LINKS = null;
      const info = desc ? `<span class="ph-info" tabindex="0" role="note" title="${esc(textOnly(desc))}" aria-label="${esc(textOnly(desc))}">i</span>` : '';
      return `<div class="ph-h shell-h"><div><h1>${title}${info}</h1></div><div class="ph-acts">${right}${ql}</div></div>` +
        (CUR_STEP && S.view === 'pipeline' ? stepper(CUR_M, CUR_STEP) : '') + (WORK_SEG ? workSeg() : '');
    }
    return `<div class="ph-h"><div><h1>${title}</h1>${desc ? `<p>${desc}</p>` : ''}</div>${right}</div>` + (CUR_LINKS ? (() => { const x = qlinks(CUR_LINKS); CUR_LINKS = null; return x; })() : '') + (CUR_STEP ? stepper(CUR_M, CUR_STEP) : '') + (WORK_SEG ? workSeg() : '');
  };
  const noteLink = (t, lbl) => link('note', (D.noteNames || {})[t], lbl || 'Edit in ERPNext');

