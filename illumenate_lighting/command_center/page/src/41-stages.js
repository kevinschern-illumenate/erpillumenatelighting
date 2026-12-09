  /* ---------------- pipeline stages from the dealer portal (gateway action "stages") ----------------
     Design (projects, fixture schedules, drawing requests) → Quotes (quote requests, offers) →
     Sales orders (order requests) → … → Service (customer account requests). The fixture schedule's
     status is the spine, so each schedule shows on exactly one stage (furthest along wins). */
  const PL = { data: null, err: null, busy: false, at: 0 };
  const PL_VIEWS = ['pipeline', 'design', 'quotes', 'orders', 'service', 'inbox'];
  const plIsView = () => PL_VIEWS.includes(String(S.view).split('/')[0]) || String(S.view).startsWith('so-');
  const QR_ACTIVE = ['REQUESTED', 'UNDER_REVIEW', 'INFORMATION_NEEDED', 'ISSUED'];
  const DR_OPEN = ['Draft', 'Submitted', 'In Progress', 'Waiting on Customer'];
  const OI_OPEN = ['SUBMITTED', 'UNDER_REVIEW', 'INFORMATION_NEEDED', 'CHANGES_PROPOSED'];
  const AR_OPEN = ['Pending', 'Information needed'];
  // portal states are UPPER_CASE: show them as words, colour them by meaning (not by free text)
  const stLabel = s => { s = String(s || ''); return /^[A-Z_]+$/.test(s) ? s.charAt(0) + s.slice(1).toLowerCase().replace(/_/g, ' ') : s; };
  const ST_KIND = { DRAFT: 'mute', READY: 'info', QUOTED: 'info', ORDER_REQUESTED: 'info', ORDERED: 'good', ISSUE: 'bad', CLOSED: 'mute',
    REQUESTED: 'warn', UNDER_REVIEW: 'warn', INFORMATION_NEEDED: 'info', ISSUED: 'info', ACCEPTED: 'good', DECLINED: 'bad', REVISION_REQUESTED: 'warn', SUPERSEDED: 'mute', CANCELLED: 'mute',
    SUBMITTED: 'warn', CHANGES_PROPOSED: 'info', APPROVED: 'good', REJECTED: 'bad', WITHDRAWN: 'mute', COMPLETED: 'good',
    Draft: 'mute', Submitted: 'warn', 'In Progress': 'warn', 'Waiting on Customer': 'info', Completed: 'good', Closed: 'mute', Cancelled: 'mute',
    Pending: 'warn', 'Information needed': 'info', Approved: 'good', Rejected: 'bad', Resolved: 'good', CHANGES_REQUESTED: 'warn' };
  const stBadge = s => badge(stLabel(s), ST_KIND[s] || 'mute');
  const ageBd = d => d ? bdaysJS(String(d).slice(0, 10)) : 0;
  const ageB = (d, open = true) => { const n = ageBd(d); return open && n > 2 ? badge(n + 'd', 'bad') : `<span class="small">${n}d</span>`; };
  const plCanEdit = () => !!((PL.data && PL.data.can_edit) || (WB.cfg && WB.cfg.can_edit));
  const by = (rows, k) => { const o = {}; (rows || []).forEach(r => { const v = r[k]; if (v) (o[v] = o[v] || []).push(r); }); return o; };

  async function plLoad(force) {
    if (PL.busy || (!force && (PL.data || PL.err))) return;
    PL.busy = true;
    try { PL.data = plPrep(await gw('stages')); PL.err = null; } catch (e) { PL.err = e.message; }
    PL.busy = false; PL.at = Date.now();
    if (D && plIsView() && !$('#ccsheet2').classList.contains('on')) render();
  }
  function plPrep(x) {
    x.projBy = {}; x.projects.forEach(p => { x.projBy[p.name] = p; });
    x.schedBy = {}; x.schedules.forEach(s => { x.schedBy[s.name] = s; });
    x.reqBySched = by(x.doc_requests, 'fixture_schedule'); x.reqBySO = by(x.doc_requests, 'sales_order');
    x.revByReq = by(x.reviews, 'request');
    x.qrBySched = by(x.quote_requests, 'schedule'); x.qrBy = {}; x.quote_requests.forEach(q => { x.qrBy[q.name] = q; });
    x.offBySched = by(x.offers, 'schedule'); x.offByQR = by(x.offers, 'quote_request');
    x.oiBySched = by(x.intakes, 'schedule'); x.oiBySO = by(x.intakes, 'sales_order');
    x.tkBy = {}; x.tickets.forEach(t => { x.tkBy[t.name] = t; });
    x.tkBySched = by(x.tickets, 'ill_fixture_schedule');
    return x;
  }
  const tkL = t => (PL.data && PL.data.tkBy[t.name]) || {};
  const projName = n => { const p = PL.data && PL.data.projBy[n]; return p ? p.project_name || n : n; };
  const schedName = s => s ? (s.schedule_name || s.name) : '';
  const schedLink = n => { if (!n) return ''; const s = PL.data && PL.data.schedBy[n]; return `<a href="#design/${encodeURIComponent(n)}">${esc(s ? schedName(s) : n)}</a>`; };
  const userSel = (name, cur, blank = 'Unassigned') => `<select name="${name}"><option value="">${esc(blank)}</option>${TEAM.map(u => `<option value="${esc(u.name)}" ${u.name === cur ? 'selected' : ''}>${esc(u.full_name || u.name)}</option>`).join('')}</select>`;

  // which stage a schedule sits on right now (furthest along wins; earlier items show as chips)
  function schedStage(s) {
    const x = PL.data;
    if (s.status === 'CLOSED') return 'closed';
    if (['ORDER_REQUESTED', 'ORDERED'].includes(s.status) || s.sales_order || (x.oiBySched[s.name] || []).some(o => o.state !== 'WITHDRAWN' && o.state !== 'REJECTED')) return 'orders';
    if (s.status === 'QUOTED' || (x.qrBySched[s.name] || []).some(q => QR_ACTIVE.includes(q.state)) || (x.offBySched[s.name] || []).some(o => o.state === 'ISSUED' || o.state === 'ACCEPTED')) return 'quotes';
    return 'design';
  }
  const openReqs = n => ((PL.data.reqBySched[n] || []).filter(r => DR_OPEN.includes(r.status)));
  const lastReview = reqs => reqs.flatMap(r => PL.data.revByReq[r.name] || []).sort((a, b) => String(b.reviewed_on || b.creation).localeCompare(String(a.reviewed_on || a.creation)))[0];
  function designCol(s) {
    const all = PL.data.reqBySched[s.name] || [], open = openReqs(s.name);
    if (open.some(r => r.status !== 'Waiting on Customer')) return 'drawing';
    if (open.length) return 'waiting';
    const rv = lastReview(all), done = all.filter(r => r.status === 'Completed');
    if (s.status === 'ISSUE' || (rv && rv.decision === 'CHANGES_REQUESTED') || (done.length && !rv)) return 'review';
    return s.status === 'READY' ? 'ready' : 'drafting';
  }
  const slaBadge = r => { if (!r.sla_deadline || !DR_OPEN.includes(r.status)) return ''; const d = String(r.sla_deadline).slice(0, 10);
    return d < TODAY ? badge('SLA ' + fmtd(d), 'bad') : `<span class="small">SLA ${fmtd(d)}</span>`; };
  const tkCountPill = list => { const o = (list || []).filter(t => !DONE_TK.includes(t.status)); return (list || []).length ? `<span class="pill">✉ ${list.length} ticket${list.length > 1 ? 's' : ''}${o.length ? ' · ' + o.length + ' open' : ''}</span>` : ''; };
  // pipeline boards are a fixed height: each column scrolls on its own and has its own search box.
  // The search text is kept per view + column (PLQ) so it survives re-renders.
  const PLQ = {};
  const plCol = (title, sub, cards, k) => { const key = String(S.view).split('/')[0] + '|' + title;
    return `<div class="bcol"><div class="lane-h"><span><span class="dot ${k}"></span> ${title}</span><span class="ct" data-n="${cards.length}">${cards.length}</span></div>${sub ? `<div class="small" style="margin:-4px 0 8px">${sub}</div>` : ''}${cards.length ? `<input type="search" class="bcol-q" placeholder="Search ${cards.length} card${cards.length > 1 ? 's' : ''}…" aria-label="Search ${esc(title)}" data-plq="${esc(key)}" value="${esc(PLQ[key] || '')}">` : ''}<div class="bcol-list">${cards.join('') || '<div class="drop-hint">Nothing here</div>'}${cards.length ? '<div class="drop-hint bcol-none" hidden>No matches</div>' : ''}</div></div>`; };
  const plBoard = (cols, n) => `<div class="board pl" style="grid-template-columns:repeat(${n || cols.length},minmax(230px,1fr))">${cols.join('')}</div>`;
  // every word typed must appear somewhere on the card (case-insensitive)
  function plFilter(inp) {
    const col = inp.closest('.bcol'), words = inp.value.toLowerCase().split(/\s+/).filter(Boolean), cards = [...col.querySelectorAll('.bcol-list > .tcard')];
    let shown = 0; cards.forEach(c => { const hit = words.every(w => c.textContent.toLowerCase().includes(w)); c.hidden = !hit; if (hit) shown++; });
    const ct = col.querySelector('.lane-h .ct'); ct.textContent = words.length ? `${shown}/${ct.dataset.n}` : ct.dataset.n;
    col.querySelector('.bcol-none').hidden = shown > 0;
  }
  const plNote = () => PL.busy && !PL.data ? '<div class="card empty"><span class="cc-spin"></span> Loading portal requests from ERPNext…</div>'
    : PL.err ? `<div class="callout"><div>Portal requests couldn't load from the Command Center gateway (${esc(PL.err)}). Showing what the older data feed has.</div></div>` : '';
  const sec = (title, sub, right = '') => `<div class="card-h" style="margin:28px 0 12px"><div><h2 style="font-size:17px">${title}</h2>${sub ? `<div class="sub">${sub}</div>` : ''}</div>${right}</div>`;
  // the older feed's request lane (used only when the gateway can't answer)
  const reqFallback = type => { const rs = (D.reqs || []).filter(r => r.type === type && rowOK(r)).sort((a, b) => b.open - a.open || b.age - a.age);
    return `<div class="lanes"><div class="lane"><div class="lane-h"><span>${esc(type)}s</span>${badge(rs.filter(r => r.open).length + ' open', 'info')}</div>
      ${rs.map(r => `<div class="kcard ${r.open ? '' : 'closed'}"><div class="r">${link(r.dt, r.name)}${r.open && r.age > 2 ? badge(r.age + 'd', 'bad') : `<span class="calc">${r.age}d</span>`}</div>
        <div style="margin-top:4px">${cust(r.customer)}</div><div class="m">${esc(r.state)}${r.detail ? ' · ' + esc(r.detail) : ''}</div>
        <div class="r" style="margin-top:8px">${r.owner ? avatar(r.owner) : '<span class="calc">Unassigned</span>'}<span class="calc">${fmtd(r.created)}</span></div></div>`).join('') || '<div class="empty">None</div>'}</div></div>`; };

  // generic help desk ticket card + 3-column board (Design, Quotes)
  const tkCard = t => { const td = D.byRef['HD Ticket|' + t.name] || [], l = tkL(t), q = (t.quotation || l.ill_quotation) && D.qByName[t.quotation || l.ill_quotation];
    return `<div class="tcard"><div class="r"><span class="badge ${t.type === 'Design' ? 'info' : 'mute'}">${esc(t.type === 'Quotation' ? 'Quote' : (t.type || 'Untyped'))}</span>${t.status === 'Open' && t.age > 2 ? badge(t.age + 'd', 'bad') : t.status === 'Replied' && t.idle > 10 ? badge(t.idle + 'd quiet', 'warn') : `<span class="small">${t.age}d</span>`}</div>
      <div class="tt" style="margin-top:8px"><a href="#" data-tksheet="${esc(t.name)}">${esc(t.subject || t.name)}</a></div><div class="m">${esc(t.raised_by || '')}</div>
      ${l.ill_fixture_schedule ? `<div class="qchip">Schedule ${schedLink(l.ill_fixture_schedule)}</div>` : ''}
      ${q ? `<div class="qchip">${link('quotation', q.name, short(q.name).replace('ilL-SAL-QTN-', ''))} · ${money(q.base_net_total)} · ${esc(q.docstatus === 0 ? 'Draft' : q.status)}</div>` : (t.type === 'Quotation' && LOGGED && !DONE_TK.includes(t.status) ? `<button class="cc-btn soft" style="margin-top:8px" data-linkq="${esc(t.name)}">Link quotation</button>` : '')}
      ${td.length ? `<div class="tdl">${td.slice(0, 3).map(x => `<div>☐ <a target="_blank" rel="noopener" href="${x.url}">${esc(x.title)}</a></div>`).join('')}${td.length > 3 ? `<div class="calc">+${td.length - 3} more</div>` : ''}</div>` : ''}
      <div class="r" style="margin-top:10px">${avs(t.assignedL)}<span class="small">${fmtd(t.created)}</span></div></div>`; };
  function tkBoard(list) {
    const since = addDays(TODAY, -30), tks = list.filter(t => rowOK(t) && (!DONE_TK.includes(t.status) || (t.modified || t.created) >= since));
    return plBoard([
      plCol('Our move', 'Open: needs a reply', tks.filter(t => t.status === 'Open').sort((a, b) => b.age - a.age).map(tkCard), 'bad'),
      plCol('Waiting on customer', 'Replied: follow up if quiet for 10+ days', tks.filter(t => t.status === 'Replied').sort((a, b) => b.idle - a.idle).map(tkCard), 'warn'),
      plCol('Done (last 30 days)', 'Resolved or closed', tks.filter(t => DONE_TK.includes(t.status)).map(tkCard), 'good')]);
  }

  // record actions shared by the lanes: reassign, details (Workbench sheet), to-do, open in ERPNext
  const recActs = (dt, name, opts = {}) => `<div class="pl-acts">${opts.assign && plCanEdit() ? `<button class="cc-btn soft" data-plassign="${esc(dt)}|${esc(name)}">Reassign</button>` : ''}<button class="cc-btn soft" data-pldetail="${esc(dt)}|${esc(name)}">Details</button>${LOGGED ? `<button class="cc-btn soft" data-pltodo="${esc(dt)}|${esc(name)}">+ To-do</button>` : ''}<a class="cc-btn soft" target="_blank" rel="noopener" href="${docUrl(dt, name)}" style="text-decoration:none">↗</a></div>`;
  function plReassign(dt, name) {
    const rows = PL.data ? [].concat(PL.data.doc_requests, PL.data.quote_requests) : [], r = rows.find(x => x.name === name) || {};
    sheet('Reassign ' + esc(wbLabel(dt).toLowerCase()), esc(name), fld('Assigned to', userSel('who', r.assigned_to)) + '<p class="small">Saved on the request in ERPNext, with a “Command Center:” note on its timeline.</p>', async el => {
      const v = val(el, 'who') || null; if ((v || null) === (r.assigned_to || null)) throw new Error('pick someone else');
      await gw('save', { dt, name, values: { assigned_to: v } }); toast(`${esc(name)} ${v ? 'assigned to ' + esc(SHORT[v] || v) : 'unassigned'}`); PL.data = null;
    }, 'Save');
  }
  function refTodo(dt, name) {
    sheet('Add a to-do', `${esc(wbLabel(dt))} ${esc(name)}`, `${fld('To-do', '<input type="text" name="tt" placeholder="What needs to happen?">')}<div class="cc-field"><span>Owners</span>${ownerChips()}</div>
      <div class="cc-row2">${fld('Due', '<input type="date" name="td">')}${fld('Priority', sel('tp', ['Medium', 'High', 'Low'], 'Medium'))}</div>${fld('Notes', '<textarea name="tn" rows="2"></textarea>')}`, async el => {
      const title = val(el, 'tt').trim(), own = checked(el); if (!title || !own.length) throw new Error('add a title and at least one owner');
      const doc = { doctype: 'ToDo', status: 'Open', priority: val(el, 'tp'), assigned_by: USER, reference_type: dt, reference_name: name,
        description: `<p><b>${esc(title)}</b></p>${val(el, 'tn').trim() ? `<p>${esc(val(el, 'tn').trim())}</p>` : ''}<p>[ad-hoc] Owners: ${own.join(', ')}</p>` };
      if (val(el, 'td')) doc.date = val(el, 'td');
      toast(todoToast('Saved to ERPNext', await addTodos(doc, own)));
    }, 'Add to-do');
  }
  async function plDetail(dt, name) { if (!WB.cfg) { try { WB.cfg = await gw('config'); } catch (e) { toast('Could not open: ' + esc(e.message)); return; } } if (!WB.cfg.doctypes[dt]) { window.open(docUrl(dt, name), '_blank'); return; } wbOpen(dt, name); }
  function bindStages() {
    root.querySelectorAll('[data-plassign]').forEach(b => b.onclick = e => { e.preventDefault(); const [dt, n] = b.dataset.plassign.split('|'); plReassign(dt, n); });
    root.querySelectorAll('[data-pldetail]').forEach(b => b.onclick = e => { e.preventDefault(); const [dt, n] = b.dataset.pldetail.split('|'); plDetail(dt, n); });
    root.querySelectorAll('[data-pltodo]').forEach(b => b.onclick = e => { e.preventDefault(); const [dt, n] = b.dataset.pltodo.split('|'); refTodo(dt, n); });
    root.querySelectorAll('[data-tksheet]').forEach(b => b.onclick = e => { e.preventDefault(); tkSheet(b.dataset.tksheet); });
    root.querySelectorAll('[data-plq]').forEach(el => { el.oninput = () => { PLQ[el.dataset.plq] = el.value; plFilter(el); };
      el.onfocus = () => { PLQ._f = el.dataset.plq; }; el.onblur = () => { if (PLQ._f === el.dataset.plq) PLQ._f = null; };
      if (el.value) plFilter(el);
      if (PLQ._f === el.dataset.plq) { el.focus(); const n = el.value.length; el.setSelectionRange(n, n); } });  // keep typing through a background refresh
    root.querySelectorAll('[data-ibf]').forEach(el => el.onchange = () => { IB[el.dataset.ibf] = el.value; render(); });
    root.querySelectorAll('[data-ibmode]').forEach(b => b.onclick = () => { IB.mode = b.dataset.ibmode; render(); });
    root.querySelectorAll('[data-ibroute]').forEach(f => f.onsubmit = e => { e.preventDefault(); ibRoute(f); });
  }

  /* ---- Design ---- */
  const drRow = r => { const open = DR_OPEN.includes(r.status), s = r.fixture_schedule && PL.data.schedBy[r.fixture_schedule];
    return `<tr><td>${link('ill-document-request', r.name)}<div class="m">${esc(r.request_type || 'Request')}${r.fixture_or_product_text ? ' · ' + esc(r.fixture_or_product_text) : ''}</div></td>
      <td>${cust(r.requester_customer || r.owner_customer)}</td>
      <td>${r.fixture_schedule ? schedLink(r.fixture_schedule) : ''}${r.sales_order ? `<div class="m">Order <a href="#so-${encodeURIComponent(r.sales_order)}">${esc(short(r.sales_order))}</a></div>` : ''}${r.project ? `<div class="m">${esc(projName(r.project))}</div>` : (s && s.ill_project ? `<div class="m">${esc(projName(s.ill_project))}</div>` : '')}</td>
      <td>${stBadge(r.status)}${r.priority && r.priority !== 'Normal' ? ' ' + badge(r.priority, 'bad') : ''}${r.required_for_manufacturing ? '<div class="m">Needed for manufacturing</div>' : ''}</td>
      <td>${r.assigned_to ? avatar(r.assigned_to) + ' <span class="small">' + esc(SHORT[r.assigned_to] || r.assigned_to) + '</span>' : '<span class="calc">Unassigned</span>'}</td>
      <td style="white-space:nowrap">${slaBadge(r) || (r.requested_due_date ? '<span class="small">Due ' + fmtd(r.requested_due_date) + '</span>' : '')}</td><td class="num">${ageB(r.creation, open)}</td>
      <td class="num">${recActs('ilL-Document-Request', r.name, { assign: open })}</td></tr>`; };
  const DR_HEAD = ['Request', 'Dealer', 'Schedule / project', 'Status', 'Assigned', 'SLA / due', '#Age', ''];
  function schedCard(s) {
    const x = PL.data, p = x.projBy[s.ill_project] || {}, open = openReqs(s.name), r = open[0] || (x.reqBySched[s.name] || [])[0], tks = x.tkBySched[s.name] || [];
    const parties = [['Architect', p.architect], ['Lighting designer', p.lighting_designer], ['GC', p.general_contractor]].filter(a => a[1]).map(a => a[0] + ': ' + esc(a[1])).join(' · ');
    const rv = lastReview(x.reqBySched[s.name] || []);
    return `<a class="tcard" style="display:block;color:inherit;text-decoration:none" href="#design/${encodeURIComponent(s.name)}">
      <div class="r">${stBadge(s.status)}${r && DR_OPEN.includes(r.status) ? ageB(r.creation) : `<span class="small">${fmtd(s.modified)}</span>`}</div>
      <div class="tt" style="margin-top:8px">${esc(schedName(s))}</div>
      <div class="m">${s.ill_project ? '<b style="font-weight:500;color:var(--ink2)">' + esc(p.project_name || s.ill_project) + '</b> · ' : ''}${esc(s.customer || p.customer || '')}</div>
      ${parties ? `<div class="m">${parties}</div>` : ''}${p.location ? `<div class="m">${esc(String(p.location).slice(0, 80))}</div>` : ''}
      <div class="m">v${esc(s.version || 1)}${s.is_locked ? ' · 🔒 locked' : ''} · ${s.lines || 0} line${s.lines === 1 ? '' : 's'}</div>
      ${r ? `<div class="qchip">Drawing ${esc(r.name)} · ${esc(stLabel(r.status))}${r.sla_deadline && DR_OPEN.includes(r.status) && String(r.sla_deadline).slice(0, 10) < TODAY ? ' · <b style="color:var(--badt)">past SLA</b>' : ''}</div>` : ''}
      ${rv ? `<div class="m" style="margin-top:6px">Review ${esc(rv.revision || '')}: ${stBadge(rv.decision)}</div>` : ''}
      <div class="r" style="margin-top:10px">${r && r.assigned_to ? avatar(r.assigned_to) : '<span class="calc">No drawing owner</span>'}${tkCountPill(tks)}</div></a>`;
  }
  V.design = m => {
    const head = header('Design', 'Fixture schedules, projects and drawing requests from the dealer portal. A schedule moves on to Quotes once the dealer asks for a quote.');
    if (!PL.data) return head + (plNote() || '<div class="card empty">Loading…</div>') + (PL.err ? reqFallback('Drawing Request') + sec('Design tickets', 'Design-type help desk tickets from sales@') + tkBoard(D.tk.filter(t => t.type === 'Design')) : '');
    const x = PL.data, sch = x.schedules.filter(s => schedStage(s) === 'design' && rowOK({ s, p: x.projBy[s.ill_project] }));
    const cols = { drafting: [], ready: [], drawing: [], waiting: [], review: [] }; sch.forEach(s => cols[designCol(s)].push(s));
    const openDR = x.doc_requests.filter(r => DR_OPEN.includes(r.status)), general = x.doc_requests.filter(r => !r.sales_order && rowOK(r));
    const pastSLA = openDR.filter(r => r.sla_deadline && String(r.sla_deadline).slice(0, 10) < TODAY && r.status !== 'Waiting on Customer');
    const designTk = D.tk.filter(t => t.type === 'Design');
    return head + plNote() + `<div class="grid" style="margin-bottom:20px">
        ${stat('Active projects', x.projects.filter(p => p.status === 'ACTIVE').length, `${x.projects.filter(p => p.status === 'ON_HOLD').length} on hold`).replace('card stat', 'card stat s3')}
        ${stat('Schedules in design', sch.length, `${cols.drafting.length} drafting · ${cols.ready.length} ready for quote`).replace('card stat', 'card stat s3')}
        ${stat('Open drawing requests', openDR.length, `${openDR.filter(r => r.status === 'Waiting on Customer').length} waiting on customer`).replace('card stat', 'card stat s3')}
        ${stat('Drawings past SLA', pastSLA.length, 'Submitted or in progress', pastSLA.length ? 'bad' : '').replace('card stat', 'card stat s3')}
      </div>
      ${plBoard([
        plCol('Drafting', 'Dealer is building the schedule', cols.drafting.map(schedCard), 'mute'),
        plCol('Ready for quote', 'Ready, no quote request yet', cols.ready.map(schedCard), 'info'),
        plCol('Drawing in progress', 'Open drawing request on our side', cols.drawing.map(schedCard), 'bad'),
        plCol('Waiting on customer', 'We asked the dealer for something', cols.waiting.map(schedCard), 'warn'),
        plCol('Review', 'Changes requested, issue, or just delivered', cols.review.map(schedCard), 'good')], 5)}
      ${sec('Drawing & document requests', `General requests from the portal. ${x.doc_requests.length - general.length ? `${x.doc_requests.filter(r => r.sales_order).length} tied to sales orders are on <a href="#orders">Sales orders</a>. ` : ''}Red age = open more than 2 business days.`)}
      <div class="grid">${tableCard('Open and recent requests', 'Open first, oldest first', DR_HEAD, general.sort((a, b) => (DR_OPEN.includes(b.status) - DR_OPEN.includes(a.status)) || String(a.creation).localeCompare(String(b.creation))).map(drRow))}</div>
      ${sec('Design tickets', 'Design-type help desk tickets from sales@')}${tkBoard(designTk)}`;
  };

  /* ---- Design drill-down: #design/<schedule> ---- */
  const DS = { name: null, doc: null, err: null, busy: false };
  async function dsLoad(name) {
    if (DS.busy) return; DS.busy = true; DS.err = null;
    try { DS.doc = (await gw('get', { dt: 'ilL-Project-Fixture-Schedule', name })).doc; DS.name = name; } catch (e) { DS.err = e.message; DS.name = name; DS.doc = null; }
    DS.busy = false; if (String(S.view).startsWith('design/')) render();
  }
  V.designSched = (m, id) => {
    const back = `<a href="#design" class="small" style="display:inline-block;margin-bottom:10px">← Design</a>`;
    if (DS.name !== id && !DS.busy) { DS.doc = null; setTimeout(() => dsLoad(id)); }
    const x = PL.data, s = (x && x.schedBy[id]) || DS.doc;
    if (!s) return back + header(esc(id), DS.err ? 'Couldn\'t load this schedule: ' + esc(DS.err) : 'Loading…');
    const p = (x && x.projBy[s.ill_project]) || {}, reqs = (x && x.reqBySched[id]) || [], qrs = (x && x.qrBySched[id]) || [], offs = (x && x.offBySched[id]) || [], ois = (x && x.oiBySched[id]) || [], tks = (x && x.tkBySched[id]) || [];
    const stage = x ? schedStage(s) : 'design', lines = (DS.name === id && DS.doc && DS.doc.lines) || [];
    const reviews = reqs.flatMap(r => (x.revByReq[r.name] || []).map(v => ({ ...v, req: r.name })));
    const kv = (k, v) => v ? `<div class="wb-kv"><span>${k}</span><b>${v}</b></div>` : '';
    return back + header(esc(schedName(s)), `${esc(s.name)} · ${cust(s.customer || p.customer)} · ${stBadge(s.status)} · v${esc(s.version || 1)}${s.is_locked ? ' · 🔒 locked' : ''}`,
      `<div class="toolbar">${stage !== 'design' && stage !== 'closed' ? `<a class="cc-btn soft" href="#${stage}" style="text-decoration:none">Now on ${esc(STAGES.find(z => z.k === stage).n)} →</a>` : ''}${LOGGED ? `<button class="cc-btn soft" data-pltodo="ilL-Project-Fixture-Schedule|${esc(id)}">+ To-do</button>` : ''}<button class="cc-btn soft" data-pldetail="ilL-Project-Fixture-Schedule|${esc(id)}">Details</button><a class="cc-btn soft" target="_blank" rel="noopener" href="${docUrl('ilL-Project-Fixture-Schedule', id)}" style="text-decoration:none">Open in ERPNext</a></div>`) + `
      <div class="grid">
        ${card('Project', s.ill_project ? link('ill-project', s.ill_project, p.project_name || s.ill_project) : 'No project', `<div class="wb-kvs">${kv('Dealer', cust(p.customer || s.customer))}${kv('Status', p.status ? stBadge(p.status) : '')}${kv('Architect', esc(p.architect || ''))}${kv('Lighting designer', esc(p.lighting_designer || ''))}${kv('General contractor', esc(p.general_contractor || ''))}${kv('Location', esc(p.location || ''))}${kv('Start', p.estimated_start_date ? fmtd(p.estimated_start_date) : '')}${kv('ERPNext project', p.erp_project ? link('project', p.erp_project) : '')}</div>`, 's4')}
        ${card('Where it is', 'Earlier and later steps for this schedule', `<div class="small" style="line-height:1.9">
          Drawing requests: ${reqs.map(r => `${link('ill-document-request', r.name)} ${stBadge(r.status)}`).join(' ') || '—'}<br>
          Quote requests: ${qrs.map(q => `${link('ill-quote-request', q.name)} ${stBadge(q.state)}`).join(' ') || '—'}<br>
          Offers: ${offs.map(o => `${link('ill-quote-offer', o.name)} ${stBadge(o.state)}${o.quotation ? ' ' + link('quotation', o.quotation, short(o.quotation).replace('ilL-SAL-QTN-', '')) : ''}`).join(' ') || '—'}<br>
          Order requests: ${ois.map(o => `${link('ill-order-intake', o.name)} ${stBadge(o.state)}`).join(' ') || '—'}<br>
          Sales order: ${s.sales_order ? `<a href="#so-${encodeURIComponent(s.sales_order)}">${esc(short(s.sales_order))}</a>` : '—'}<br>
          Tickets: ${tks.map(t => `<a href="#" data-tksheet="${esc(t.name)}">${esc(t.name)}</a> ${esc(t.status || '')}`).join(', ') || '—'}</div>`, 's4')}
        ${card('Drawing reviews', 'Dealer decisions on delivered drawings', reviews.length ? reviews.map(v => `<div class="todo-r"><span>${stBadge(v.decision)}</span><span>${esc(v.req)} rev ${esc(v.revision || '')}${v.note ? ' · ' + esc(v.note) : ''}</span><span class="small">${fmtd(v.reviewed_on || v.creation)}</span></div>`).join('') : '<div class="empty" style="padding:8px">No reviews yet</div>', 's4')}
        ${tableCard('Fixture schedule lines', DS.busy ? 'Loading…' : `${lines.length} line${lines.length === 1 ? '' : 's'} · read-only here`, ['Line', '#Qty', 'Location', 'Product', 'Configured', 'Status'],
          lines.map(l => `<tr><td>${esc(l.line_id || l.idx)}</td><td class="num">${esc(l.qty)}</td><td>${esc(l.location || '')}</td><td>${esc(l.manufacturer_type || '')}${l.manufacturer_name ? '<div class="m">' + esc(l.manufacturer_name) + (l.fixture_model_number ? ' ' + esc(l.fixture_model_number) : '') + '</div>' : ''}</td>
            <td>${esc(l.ill_item_code || l.configured_fixture || l.configured_tape_neon || l.configured_led_sheet || l.accessory_item || '')}</td><td>${l.configuration_status ? badge(l.configuration_status, wbKind(l.configuration_status)) : ''}</td></tr>`), '', 's12')}
        ${x ? tableCard('Drawing & document requests', '', DR_HEAD, reqs.map(drRow), '', 's12') : ''}
      </div>`;
  };

  /* ---- Quotes: quote requests → offers → quotations ---- */
  function qrCard(q) {
    const x = PL.data, off = (x.offByQR[q.name] || []).sort((a, b) => String(b.creation).localeCompare(String(a.creation)))[0], qn = (off && off.quotation) || q.latest_offer, qt = qn && D.qByName[qn];
    const wait = q.state === 'ISSUED' || q.state === 'INFORMATION_NEEDED';
    return `<div class="tcard"><div class="r">${stBadge(q.state)}${ageB(q.modified || q.creation, !wait)}</div>
      <div class="tt" style="margin-top:8px">${link('ill-quote-request', q.name)} · ${esc(q.customer || '')}</div>
      ${q.schedule ? `<div class="m">Schedule ${schedLink(q.schedule)}${q.project ? ' · ' + esc(projName(q.project)) : ''}</div>` : ''}
      ${qn ? `<div class="qchip">${link('quotation', qn, short(qn).replace('ilL-SAL-QTN-', ''))}${qt ? ' · ' + money(qt.base_net_total) : ''}${off && off.valid_until ? ' · valid to ' + fmtd(off.valid_until) : ''}</div>` : ''}
      ${q.due_date ? `<div class="m" style="margin-top:6px">Due ${String(q.due_date).slice(0, 10) < TODAY && !wait ? badge(fmtd(q.due_date), 'bad') : fmtd(q.due_date)}</div>` : ''}
      <div class="r" style="margin-top:10px">${q.assigned_to ? avatar(q.assigned_to) : '<span class="calc">Unassigned</span>'}</div>${recActs('ilL-Quote-Request', q.name, { assign: QR_ACTIVE.includes(q.state) })}</div>`;
  }
  function offerCard(o) {
    const x = PL.data, oi = (o.schedule && (x.oiBySched[o.schedule] || [])[0]) || (o.sales_order && (x.oiBySO[o.sales_order] || [])[0]), qt = o.quotation && D.qByName[o.quotation];
    return `<div class="tcard"><div class="r">${stBadge(o.state)}<span class="small">${fmtd(o.responded_on || o.modified)}</span></div>
      <div class="tt" style="margin-top:8px">${link('ill-quote-offer', o.name)} · ${esc(o.customer || '')}</div>
      ${o.schedule ? `<div class="m">Schedule ${schedLink(o.schedule)}</div>` : ''}${o.response_note ? `<div class="m">“${esc(String(o.response_note).slice(0, 140))}”</div>` : ''}
      ${o.quotation ? `<div class="qchip">${link('quotation', o.quotation, short(o.quotation).replace('ilL-SAL-QTN-', ''))}${qt ? ' · ' + money(qt.base_net_total) : ''}</div>` : ''}
      ${o.state === 'ACCEPTED' ? `<div class="qchip" style="background:var(--goodb,#ecfdf3);color:var(--goodt,#067647)">Continues in <a href="#orders">Sales orders</a>${oi ? ' · ' + esc(oi.name) + ' ' + esc(stLabel(oi.state)) : o.sales_order ? ' · ' + esc(short(o.sales_order)) : ''}</div>` : ''}</div>`;
  }
  function quoteLanes() {
    if (!PL.data) return plNote() + (PL.err ? reqFallback('Quote Request') : '');
    const x = PL.data, qr = x.quote_requests.filter(q => QR_ACTIVE.includes(q.state) && rowOK(q)), st = s => qr.filter(q => q.state === s).sort((a, b) => String(a.creation).localeCompare(String(b.creation)));
    const since = addDays(TODAY, -30), outc = x.offers.filter(o => ['ACCEPTED', 'DECLINED', 'REVISION_REQUESTED'].includes(o.state) && String(o.responded_on || o.modified) >= since && rowOK(o));
    return plBoard([
      plCol('Requested', 'New from the portal', st('REQUESTED').map(qrCard), 'bad'),
      plCol('Under review', 'We\'re pricing it', st('UNDER_REVIEW').map(qrCard), 'warn'),
      plCol('Information needed', 'Waiting on the dealer', st('INFORMATION_NEEDED').map(qrCard), 'info'),
      plCol('Issued', 'Quote out, waiting on the dealer', st('ISSUED').map(qrCard), 'info'),
      plCol('Dealer responded', 'Accepted, declined or revision asked (30 days)', outc.sort((a, b) => String(b.responded_on || b.modified).localeCompare(String(a.responded_on || a.modified))).map(offerCard), 'good')], 5);
  }

  /* ---- Sales orders: order requests (intake) + drawing requests tied to orders ---- */
  function oiCard(o) {
    const s = o.sales_order && D.ship.find(z => z.so === o.sales_order), wait = o.state === 'INFORMATION_NEEDED' || o.state === 'CHANGES_PROPOSED';
    return `<div class="tcard"><div class="r">${stBadge(o.state)}${ageB(o.creation, OI_OPEN.includes(o.state) && !wait)}</div>
      <div class="tt" style="margin-top:8px">${link('ill-order-intake', o.name)} · ${esc(o.customer || '')}</div>
      ${o.schedule ? `<div class="m">Schedule ${schedLink(o.schedule)}</div>` : ''}${o.customer_message ? `<div class="m">“${esc(String(o.customer_message).slice(0, 140))}”</div>` : ''}
      ${o.sales_order ? `<div class="qchip">Order ${s ? `<a href="#so-${encodeURIComponent(o.sales_order)}">${esc(short(o.sales_order))}</a> · ${money(s.value)}` : link('sales-order', o.sales_order, short(o.sales_order))}</div>` : ''}
      ${o.due_date ? `<div class="m" style="margin-top:6px">Due ${fmtd(o.due_date)}</div>` : ''}
      <div class="r" style="margin-top:10px">${o.assigned_to ? avatar(o.assigned_to) : '<span class="calc">Unassigned</span>'}</div>${recActs('ilL-Order-Intake', o.name)}</div>`;
  }
  function orderLanes() {
    if (!PL.data) return plNote() + (PL.err ? reqFallback('Sales Order Request') : '');
    const x = PL.data, oi = x.intakes.filter(rowOK), st = s => oi.filter(o => o.state === s).sort((a, b) => String(a.creation).localeCompare(String(b.creation)));
    const soDR = x.doc_requests.filter(r => r.sales_order && rowOK(r));
    return sec('Order requests', 'Dealers asking to turn a quoted schedule into an order (portal intake). Approved ones show for 30 days.') + plBoard([
      plCol('Submitted', 'New from the portal', st('SUBMITTED').map(oiCard), 'bad'),
      plCol('Under review', '', st('UNDER_REVIEW').map(oiCard), 'warn'),
      plCol('Information needed', 'Waiting on the dealer', st('INFORMATION_NEEDED').map(oiCard), 'info'),
      plCol('Changes proposed', 'Waiting on the dealer to accept', st('CHANGES_PROPOSED').map(oiCard), 'info'),
      plCol('Approved', 'Last 30 days', st('APPROVED').map(oiCard), 'good')], 5)
      + (soDR.length ? `<div class="grid" style="margin-top:20px">${tableCard('Drawing requests tied to sales orders', 'Manufacturing sign-off and other drawings for orders', DR_HEAD, soDR.sort((a, b) => (DR_OPEN.includes(b.status) - DR_OPEN.includes(a.status)) || String(a.creation).localeCompare(String(b.creation))).map(drRow))}</div>` : '');
  }

  /* ---- Service: customer account requests ---- */
  function arCard(a) {
    return `<div class="tcard"><div class="r"><span class="badge info">${esc(a.request_type || 'Request')}</span>${ageB(a.creation, a.state === 'Pending')}</div>
      <div class="tt" style="margin-top:8px">${a.customer ? cust(a.customer) : esc(a.requested_by || '—')}</div><div class="m">${esc(a.requested_by || '')} · ${stBadge(a.state)}</div>
      ${a.staff_note ? `<div class="m">${esc(String(a.staff_note).slice(0, 140))}</div>` : ''}
      <div class="r" style="margin-top:10px">${a.assigned_to ? avatar(a.assigned_to) : '<span class="calc">Unassigned</span>'}</div>${recActs('ilL-Account-Request', a.name)}</div>`;
  }
  function accountLanes() {
    if (!PL.data) return plNote() + (PL.err ? reqFallback('Account Request') : '');
    const ar = PL.data.account_requests.filter(rowOK), st = s => ar.filter(a => s.includes(a.state)).sort((a, b) => String(a.creation).localeCompare(String(b.creation)));
    return sec('Customer requests', 'Dealer applications, address, contact and profile changes from the portal. Red age = pending more than 2 business days.') + plBoard([
      plCol('Pending', 'Our move', st(['Pending']).map(arCard), 'bad'),
      plCol('Information needed', 'Waiting on the dealer', st(['Information needed']).map(arCard), 'warn'),
      plCol('Done (last 30 days)', 'Approved, rejected or resolved', st(['Approved', 'Rejected', 'Resolved']).map(arCard), 'good')]);
  }

