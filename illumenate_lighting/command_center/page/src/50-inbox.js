  /* ---------------- Inbox: help desk portal ----------------
     Triage, reassign, link records and change status/priority/type here; replies are written in Helpdesk. */
  const IB = { mode: 'triage', status: 'open', type: '', who: '', linked: '', sort: 'age' };
  const TK_TYPES = () => [...new Set(['Quotation', 'Design', 'Sales Order', 'Service', 'Issue'].concat(D.tk.map(t => t.type).filter(Boolean)))];
  function tkStage(t) {
    const l = tkL(t), s = l.ill_fixture_schedule && PL.data && PL.data.schedBy[l.ill_fixture_schedule];
    if (s) { const st = schedStage(s); if (st !== 'closed') return st; }
    if (t.sales_order || l.ill_sales_order || t.type === 'Sales Order') return 'orders';
    if (t.quotation || l.ill_quotation || t.type === 'Quotation') return 'quotes';
    if (t.type === 'Design' || l.ill_project) return 'design';
    return 'service';
  }
  const tkLinks = t => { const l = tkL(t), out = [];
    if (l.ill_project) out.push(`<span class="pill">Project ${esc(projName(l.ill_project))}</span>`);
    if (l.ill_fixture_schedule) out.push(`<span class="pill">${schedLink(l.ill_fixture_schedule)}</span>`);
    const q = t.quotation || l.ill_quotation; if (q) out.push(`<span class="pill">${link('quotation', q, short(q).replace('ilL-SAL-QTN-', 'Quote '))}</span>`);
    const so = t.sales_order || l.ill_sales_order; if (so) out.push(`<span class="pill"><a href="#so-${encodeURIComponent(so)}">Order ${esc(short(so))}</a></span>`);
    return out.join(' '); };
  // the ticket's own Stage (helpdesk_stage.py): its Sales Order's, else its Quotation's, else Stage Override
  const TK_WAIT_TONE = { Us: 'bad', Customer: 'warn', Vendor: 'warn', Warehouse: 'info' };
  const tkOrderStage = r => r && r.ill_stage ? `<span class="badge ${TK_WAIT_TONE[r.ill_waiting_on] || 'mute'}" title="${esc([r.ill_waiting_on ? 'Waiting on ' + r.ill_waiting_on : '', r.ill_stage_note || ''].filter(Boolean).join(' · '))}">${esc(r.ill_stage)}</span>` : '';
  const tkLinked = t => { const l = tkL(t); return !!(t.quotation || t.sales_order || l.ill_quotation || l.ill_sales_order || l.ill_project || l.ill_fixture_schedule); };
  const replyBtn = t => `<a class="cc-btn ${t.status === 'Open' ? 'primary' : 'soft'}" target="_blank" rel="noopener" href="/helpdesk/tickets/${encodeURIComponent(t.name)}" style="text-decoration:none">Reply in Helpdesk</a>`;
  function ibRows(list) {
    return list.map(t => { const stg = tkStage(t), sn = (STAGES.find(z => z.k === stg) || {}).n;
      return `<tr><td style="max-width:380px"><a href="#" data-tksheet="${esc(t.name)}" style="color:var(--ink);font-weight:500">${esc(t.subject || t.name)}</a><div class="m">${esc(t.name)}${t.raised_by ? ' · ' + esc(t.raised_by) : ''}</div></td>
        <td>${esc(t.type || '—')}${tkL(t).priority ? `<div class="m">${esc(tkL(t).priority)}</div>` : ''}</td><td>${t.status === 'Open' ? sdot('Open', 'warn') : t.status === 'Replied' ? sdot('Replied', 'mute') : sdot(t.status, 'good')}</td>
        <td>${avs(t.assignedL)}</td><td><a class="pill" href="#${stg}">${esc(sn)}</a> ${tkOrderStage(tkL(t))} ${tkLinks(t)}</td>
        <td class="num">${(t.status === 'Open' && t.age > 2) || (t.status === 'Replied' && t.idle > 10) ? badge(t.age + 'd', 'bad') : t.age + 'd'}</td>
        <td class="num" style="white-space:nowrap"><button class="cc-btn soft" data-tksheet="${esc(t.name)}">Manage</button> ${replyBtn(t)}</td></tr>`; });
  }
  const IB_HEAD = ['Ticket', 'Type', 'Status', 'Owners', 'Area · stage / links', '#Age', ''];
  V.inbox = m => {
    const CAT = { Quotation: 'Quotes', Service: 'Tech support', 'Sales Order': 'Order status', Design: 'Design' }, cats = ['Quotes', 'Tech support', 'Order status', 'Design', 'Other'];
    const cnt = arr => cats.map(c => arr.filter(t => (CAT[t.type] || 'Other') === c).length);
    const live = D.tk.filter(t => t.status === 'Open' || t.status === 'Replied');
    const unrouted = live.filter(t => !t.assignedL.length || !t.type), needs = live.filter(t => t.status === 'Open');
    const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`;
    const seg = `<div class="seg">${[['triage', 'All tickets', live.length], ['reply', 'Needs a reply', needs.length], ['routing', 'Routing', unrouted.length]].map(([k, l, n]) => `<button data-ibmode="${k}" class="${IB.mode === k ? 'on' : ''}">${l} <span class="calc">${n}</span></button>`).join('')}</div>`;
    let body;
    if (IB.mode === 'reply') {
      body = tableCard('Needs a reply', 'Open tickets: the customer wrote last (Helpdesk marks a ticket Open when they do). Oldest first. Write the reply in Helpdesk.', IB_HEAD, ibRows(needs.filter(rowOK).sort((a, b) => b.age - a.age)));
    } else if (IB.mode === 'routing') {
      const ed = plCanEdit();
      body = tableCard('Unassigned or untyped', ed ? 'Give each one a type and an owner so nothing sits unowned.' : 'View only: the Command Center Editor role is needed to route tickets.', ['Ticket', 'Status', '#Age', 'Type', 'Owner', ''],
        unrouted.filter(rowOK).sort((a, b) => b.age - a.age).map(t => `<tr><td style="max-width:380px"><a href="#" data-tksheet="${esc(t.name)}" style="color:var(--ink);font-weight:500">${esc(t.subject || t.name)}</a><div class="m">${esc(t.name)}${t.raised_by ? ' · ' + esc(t.raised_by) : ''}</div></td>
          <td>${esc(t.status)}</td><td class="num">${t.age}d</td>
          <td colspan="3">${ed ? `<form class="ib-route" data-ibroute="${esc(t.name)}"><select name="type">${opt('', '— type —', t.type || '')}${TK_TYPES().map(k => opt(k, k, t.type || '')).join('')}</select>${userSel('who', t.assignedL[0], '— owner —')}<button class="cc-btn primary" type="submit">Save</button></form>` : `${esc(t.type || '—')} · ${avs(t.assignedL)}`}</td></tr>`));
    } else {
      let list = D.tk.filter(t => IB.status === 'open' ? (t.status === 'Open' || t.status === 'Replied') : IB.status === 'all' ? true : t.status === IB.status);
      if (IB.type) list = list.filter(t => (t.type || '') === (IB.type === '(none)' ? '' : IB.type));
      if (IB.who) list = list.filter(t => IB.who === '(none)' ? !t.assignedL.length : t.assignedL.includes(IB.who));
      if (IB.linked) list = list.filter(t => IB.linked === 'yes' ? tkLinked(t) : !tkLinked(t));
      list = list.filter(rowOK).sort((a, b) => IB.sort === 'new' ? String(b.created).localeCompare(String(a.created)) : b.age - a.age);
      const tools = `<div class="toolbar ib-f s12">
        <select data-ibf="status">${[['open', 'Open + replied'], ['Open', 'Open'], ['Replied', 'Replied'], ['Resolved', 'Resolved'], ['Closed', 'Closed'], ['all', 'Any status']].map(([v, l]) => opt(v, l, IB.status)).join('')}</select>
        <select data-ibf="type">${opt('', 'All types', IB.type)}${TK_TYPES().map(k => opt(k, k, IB.type)).join('')}${opt('(none)', 'No type', IB.type)}</select>
        <select data-ibf="who">${opt('', 'Anyone', IB.who)}${opt('(none)', 'Unassigned', IB.who)}${TEAM.map(u => opt(u.name, u.full_name || u.name, IB.who)).join('')}</select>
        <select data-ibf="linked">${opt('', 'Linked or not', IB.linked)}${opt('yes', 'Linked to a record', IB.linked)}${opt('no', 'Not linked', IB.linked)}</select>
        <select data-ibf="sort">${opt('age', 'Oldest first', IB.sort)}${opt('new', 'Newest first', IB.sort)}</select></div>`;
      body = tools + tableCard('Tickets', `${list.length} matching. Manage reassigns, links and changes status here; replies are written in Helpdesk.`, IB_HEAD, ibRows(list.slice(0, 200)));
    }
    setTimeout(() => vbars($('#ch-inbox'), cats, [{ name: 'This week', color: '#2a78d6', values: cnt(m.tw) }, { name: 'Last week', color: '#eb6834', values: cnt(m.lw) }], { labels: true, h: 200 }));
    return header('Inbox (sales@)', 'The help desk, managed from here: triage, reassign, link quotes, orders, projects and schedules, change status. Anything that needs a written reply opens in Helpdesk.', seg) + `<div class="grid" style="margin-bottom:20px">
      ${stat('Needs a reply', needs.length, `${m.tOld.length} waiting over 2 business days`, m.tOld.length ? 'bad' : '').replace('card stat', 'card stat s3')}
      ${stat('Waiting on customer', live.length - needs.length, 'Replied').replace('card stat', 'card stat s3')}
      ${stat('Unassigned or untyped', unrouted.length, 'See Routing', unrouted.length ? 'warn' : '').replace('card stat', 'card stat s3')}
      ${stat('Tickets this week', m.tw.length, `Last week ${m.lw.length}`).replace('card stat', 'card stat s3')}
      </div>${PL.err ? plNote() : ''}<div class="grid">${body}${card('Tickets by type', 'Created in the last 7 days vs the 7 before', '<div class="chart" id="ch-inbox"></div>', 's12')}</div>`;
  };
  async function ibRoute(f) {
    const name = f.dataset.ibroute, t = D.tk.find(x => x.name === name); if (!t) return;
    const type = f.elements.type.value, who = f.elements.who.value, b = f.querySelector('button'); b.disabled = true; b.textContent = '…';
    try {
      if (type && type !== (t.type || '')) await gw('save', { dt: 'HD Ticket', name, values: { ticket_type: type } });
      if (who && !t.assignedL.includes(who)) await gw('assign', { dt: 'HD Ticket', name, add: [who], remove: [] });
      toast('Ticket ' + esc(name) + ' routed'); await load();
    } catch (e) { toast('Not saved: ' + esc(e.message)); b.disabled = false; b.textContent = 'Save'; }
  }
  // ticket side sheet: details, owners, links, status/priority/type, recent Command Center changes
  async function tkSheet(name) {
    const t = D.tk.find(x => x.name === name) || { name, assignedL: [] };
    const el = sheet(esc(t.subject || name), esc(name), '<div class="cc-loading"><span class="cc-spin"></span>Loading…</div>', null);
    let g, meta;
    try { [g, meta] = await Promise.all([gw('get', { dt: 'HD Ticket', name }), wbMeta('HD Ticket')]); }
    catch (e) { el.querySelector('#sform').innerHTML = `<p class="cc-msg">Couldn't open ${esc(name)}: ${esc(e.message)}</p><div class="cc-sheet-f">${replyBtn(t)}</div>`; return; }
    const doc = g.doc, wf = {}; (meta.fields || []).forEach(f => { wf[f.fieldname] = f; });
    const ed = g.editable && plCanEdit(), can = k => ed && !!wf[k];
    const owners = t.assignedL.length ? t.assignedL : (() => { try { return JSON.parse(doc._assign || '[]'); } catch (e) { return []; } })();
    const x = PL.data, dl = (id, rows) => `<datalist id="${id}">${rows.join('')}</datalist>`;
    const lists = {
      ill_quotation: dl('tkq', D.quotes.filter(q => q.docstatus < 2).map(q => `<option value="${esc(q.name)}">${esc(q.party_name)} · ${money(q.base_net_total)}</option>`)),
      ill_sales_order: dl('tkso', D.ship.map(s => `<option value="${esc(s.so)}">${esc(s.customer)} · ${money(s.value)}</option>`)),
      ill_project: dl('tkp', (x ? x.projects : []).map(p => `<option value="${esc(p.name)}">${esc(p.project_name || '')} · ${esc(p.customer || '')}</option>`)),
      ill_fixture_schedule: dl('tks', (x ? x.schedules : []).map(s => `<option value="${esc(s.name)}">${esc(schedName(s))} · ${esc(s.customer || '')}</option>`)) };
    const LINKS = [['ill_quotation', 'Quotation', 'tkq', 'quotation'], ['ill_sales_order', 'Sales order', 'tkso', 'sales-order'], ['ill_project', 'Project', 'tkp', 'ill-project'], ['ill_fixture_schedule', 'Fixture schedule', 'tks', 'ill-project-fixture-schedule']];
    const fieldOrRO = (k, label, html) => can(k) ? fld(label, html) : `<div class="wb-kv"><span>${label}</span><b>${esc(doc[k] || '—')}</b></div>`;
    const stg = tkStage({ ...t, type: doc.ticket_type, sales_order: doc.ill_sales_order, quotation: doc.ill_quotation });
    const inner = `<div class="wb-kvs">
        <div class="wb-kv"><span>Requester</span><b>${esc(doc.raised_by || t.raised_by || '—')}</b></div>
        <div class="wb-kv"><span>Opened</span><b>${fmtd(doc.opening_date || doc.creation)} · ${esc(t.age != null ? t.age + ' business days' : '')}</b></div>
        <div class="wb-kv"><span>Area</span><b><a href="#${stg}">${esc((STAGES.find(z => z.k === stg) || {}).n || stg)}</a></b></div>
        ${doc.ill_stage ? `<div class="wb-kv"><span>Stage</span><b>${tkOrderStage(doc)}${doc.ill_stage_note ? ` <span class="m">${esc(doc.ill_stage_note)}</span>` : ''}${doc.ill_stage_source && doc.ill_stage_source !== 'Override' ? `<div class="m">Follows ${esc(doc.ill_stage_source)}</div>` : ''}</b></div>` : ''}
        <div class="wb-kv"><span>Last activity</span><b>${fmtd(doc.modified)}</b></div></div>
      ${ed ? '' : `<p class="wb-note">${plCanEdit() ? 'This ticket is read-only here.' : 'View only. Reassigning, linking and status changes need the Command Center Editor role.'}</p>`}
      <div class="cc-row2">${fieldOrRO('status', 'Status', sel('status', ['Open', 'Replied', 'Paused', 'Resolved', 'Closed'].concat(doc.status && !['Open', 'Replied', 'Paused', 'Resolved', 'Closed'].includes(doc.status) ? [doc.status] : []), doc.status))}
        ${fieldOrRO('priority', 'Priority', `<input type="text" name="priority" list="tkpri" value="${esc(doc.priority || '')}">${dl('tkpri', ['Low', 'Medium', 'High', 'Urgent'].map(p => `<option value="${p}">`))}`)}</div>
      <div class="cc-row2">${fieldOrRO('ticket_type', 'Type', `<input type="text" name="ticket_type" list="tktype" value="${esc(doc.ticket_type || '')}">${dl('tktype', TK_TYPES().map(k => `<option value="${esc(k)}">`))}`)}
        ${fieldOrRO('agent_group', 'Team', `<input type="text" name="agent_group" value="${esc(doc.agent_group || '')}">`)}</div>
      ${(() => { // Stage Override: blank follows the linked order or quote
        const opts = String((wf.ill_stage_override || {}).options || '').split('\n').filter(Boolean), cur = doc.ill_stage_override || '';
        if (!opts.length && !cur) return '';
        if (cur && !opts.includes(cur)) opts.push(cur);
        return fieldOrRO('ill_stage_override', 'Stage override', sel('ill_stage_override', [['', '— follow the order or quote']].concat(opts.map(o => [o, o])), cur)); })()}
      <div class="cc-field"><span>Owners</span>${ed ? ownerChips(owners) : avs(owners)}</div>
      <div class="wb-sec">Linked records</div>
      ${LINKS.map(([k, label, id, sl]) => can(k) ? `<div class="cc-field"><span>${label}${doc[k] ? ` · <a target="_blank" rel="noopener" href="/app/${sl}/${encodeURIComponent(doc[k])}">open ↗</a>` : ''}</span><div style="display:flex;gap:8px"><input type="text" name="${k}" list="${id}" value="${esc(doc[k] || '')}" placeholder="Not linked" style="flex:1">${doc[k] ? `<button type="button" class="cc-btn soft" data-unlink="${k}">Unlink</button>` : ''}</div>${lists[k]}</div>` : `<div class="wb-kv"><span>${label}</span><b>${doc[k] ? link(sl, doc[k]) : '—'}</b></div>`).join('')}
      ${g.audit.length ? `<div class="wb-sec">Recent changes from the Command Center</div><ul class="wb-audit">${g.audit.map(a => `<li><span>${fmtd(a.creation)}</span> ${esc(wbPlain(a.content).replace(/^Command Center:\s*/, ''))}</li>`).join('')}</ul>` : ''}`;
    const sh = sheet(esc(doc.subject || t.subject || name), `${esc(name)} · ${esc(doc.status || '')}`, inner, ed ? async elx => {
      const vals = {};
      ['status', 'priority', 'ticket_type', 'agent_group', 'ill_stage_override', 'ill_quotation', 'ill_sales_order', 'ill_project', 'ill_fixture_schedule'].forEach(k => { if (!can(k)) return; const v = val(elx, k).trim(); if (v !== String(doc[k] || '')) vals[k] = v || null; });
      if (vals.ill_quotation && !D.qByName[vals.ill_quotation]) throw new Error('pick a quotation from the list');
      const own = checked(elx), add = own.filter(u => !owners.includes(u)), rem = owners.filter(u => !own.includes(u));
      if (!Object.keys(vals).length && !add.length && !rem.length) throw new Error('nothing changed');
      if (Object.keys(vals).length) await gw('save', { dt: 'HD Ticket', name, values: vals });
      if (add.length || rem.length) await gw('assign', { dt: 'HD Ticket', name, add, remove: rem });
      toast('Ticket ' + esc(name) + ' updated'); PL.data = null;
    } : null, 'Save changes');
    const f = sh.querySelector('.cc-sheet-f'); if (f) f.insertAdjacentHTML('afterbegin', replyBtn({ name, status: doc.status }) + `<a class="cc-btn soft" target="_blank" rel="noopener" href="/app/hd-ticket/${encodeURIComponent(name)}" style="text-decoration:none">Desk view</a><span style="flex:1"></span>`);
    sh.querySelectorAll('[data-unlink]').forEach(b => b.onclick = () => { const i = sh.querySelector(`[name="${b.dataset.unlink}"]`); i.value = ''; b.remove(); });
  }


