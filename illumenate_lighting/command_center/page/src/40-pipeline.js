  /* ---------------- sales pipeline ---------------- */
  const fmtM = m => new Date(m + '-15T12:00').toLocaleDateString('en-US', { month: 'short' }) + (m.endsWith('-01') ? " '" + m.slice(2, 4) : '');
  const INQ_TYPES = ['Quotation', 'Design'];
  const DONE_TK = ['Resolved', 'Closed'];
  function pipeData(m) {
    const inq = D.tk.filter(t => INQ_TYPES.includes(t.type));
    const inqOpen = inq.filter(t => t.status === 'Open'), inqWait = inq.filter(t => t.status === 'Replied');
    const realQ = D.quotes.filter(q => !/^ZZ /i.test(q.party_name || '') && q.party_name !== 'ilLumenate Lighting');
    const qOut = realQ.filter(q => q.docstatus === 1 && q.status === 'Open'), qDraft = realQ.filter(q => q.docstatus === 0);
    const qExp = qOut.filter(q => q.valid_till && String(q.valid_till).slice(0, 10) <= addDays(TODAY, 7));
    const soVal = D.ship.reduce((a, s) => a + s.value, 0);
    const soShort = D.ship.filter(s => soPurch(s.so).length), soMfg = D.ship.filter(s => soWOs(s.so).length || D.needwo.some(n => n.so === s.so));
    const ready = D.ship.filter(s => s.state === 'Ready');
    return { inq, inqOpen, inqWait, qOut, qDraft, qExp, qVal: qOut.reduce((a, q) => a + (q.base_net_total || 0), 0), soVal, soShort, soMfg, ready,
      corr: D.ship.filter(s => soFlags(s).length) };
  }
  const woSO = {}; // filled in prepPipe
  function prepPipe() {
    D.mfg.forEach(w => { woSO[w.wo] = w.so; });
    D.byRef = {};
    D.T.forEach(t => { if (t.ref) { const k = t.ref.dt + '|' + t.ref.name; (D.byRef[k] = D.byRef[k] || []).push(t); } });
    D.projBySO = {}; D.projects.forEach(p => { if (p.sales_order) (D.projBySO[p.sales_order] = D.projBySO[p.sales_order] || []).push(p); });
    D.tkBySO = {}; D.tkByQ = {};
    D.tk.forEach(t => { if (t.sales_order) (D.tkBySO[t.sales_order] = D.tkBySO[t.sales_order] || []).push(t); if (t.quotation) (D.tkByQ[t.quotation] = D.tkByQ[t.quotation] || []).push(t); });
    D.qByName = {}; D.quotes.forEach(q => { D.qByName[q.name] = q; });
  }
  const soPurch = so => puShort().filter(r => r.short_firm > 0 && (r.docs || []).some(x => x.doc === so || (x.src === 'Work Order' && woSO[x.doc] === so)));
  const soPOs = so => PU.data ? (PU.data.pos || []).filter(p => (p.sales_orders || []).includes(so) && p.lane !== 'done') : [];
  const soWOs = so => D.mfg.filter(w => w.so === so);
  const soTodos = so => (D.byRef['Sales Order|' + so] || []);
  const soTasks = so => (D.projBySO[so] || []).flatMap(p => p.tasks.filter(t => t.status !== 'Completed'));
  function soFlags(s) {
    const f = [];
    if (s.value <= 0) f.push(['Order value ' + money(s.value), 'bad']);
    if (s.status === 'On Hold') f.push(['On hold', 'warn']);
    if (s.delivery && s.delivery < TODAY) f.push(['Past delivery date', 'bad']);
    const old = (s.lines || []).filter(l => l.old); if (old.length) f.push([old.length + ' line(s) on retired part numbers', 'warn']);
    const dup = soWOs(s.so).filter(w => w.flag !== 'Active'); if (dup.length) f.push([dup.length + ' duplicate/stale work order(s)', 'warn']);
    if (s.state === 'Ready' && s.delivery < TODAY) f.push(['May have shipped without a Delivery Note', 'warn']);
    D.changes.filter(c => c.sales_order === s.so && !['COMPLETED', 'REJECTED'].includes(c.state)).forEach(c => f.push([c.request_type + ' request ' + c.state.toLowerCase().replace('_', ' '), 'info']));
    return f;
  }
  function soSteps(s) {
    const pur = soPurch(s.so).length, wos = soWOs(s.so).filter(w => w.flag === 'Active'), nw = D.needwo.filter(n => n.so === s.so).length;
    return [
      ['Ordered', 'good', 'Submitted'],
      ['Materials', pur ? 'bad' : 'good', pur ? pur + ' short' : 'In stock'],
      ['Production', nw ? 'bad' : wos.length ? 'warn' : 'good', nw ? nw + ' need WO' : wos.length ? wos.length + ' WO open' : 'Done / none'],
      ['Shipped', s.delivered >= 100 ? 'good' : s.delivered > 0 ? 'warn' : s.state === 'Ready' ? 'info' : 'mute', s.delivered >= 100 ? 'Delivered' : s.delivered > 0 ? s.delivered + '%' : s.state === 'Ready' ? 'Ready' : 'Not yet'],
      ['Billed', s.status === 'To Deliver' ? 'good' : 'mute', s.status === 'To Deliver' ? 'Invoiced' : 'Not yet'],
    ];
  }
  const miniSteps = s => `<div class="msteps">${soSteps(s).map(([n, k]) => `<span class="ms ${k}" title="${n}"></span>`).join('')}</div>`;
  const bigSteps = s => `<div class="steps">${soSteps(s).map(([n, k, d], i) => `<div class="step ${k}"><div class="sc">${k === 'good' ? '✓' : k === 'bad' ? '!' : i + 1}</div><div><div class="sn">${n}</div><div class="sd">${esc(d || (i ? '' : 'Submitted'))}</div></div></div>`).join('<div class="sl"></div>')}</div>`;

  // per stage: [value, label, tone]; drives the stepper and the sidebar counts
  function stageSum(m) {
    const p = pipeData(m), x = PL.data;
    const svcOpen = D.tk.filter(t => (SVC_TYPES.includes(t.type) || !t.type) && t.status === 'Open');
    const dsn = x ? x.schedules.filter(z => schedStage(z) === 'design') : null, dr = x ? x.doc_requests.filter(r => DR_OPEN.includes(r.status) && !r.sales_order) : null;
    const qr = x ? x.quote_requests.filter(q => q.state === 'REQUESTED' || q.state === 'UNDER_REVIEW') : null, oi = x ? x.intakes.filter(o => o.state === 'SUBMITTED' || o.state === 'UNDER_REVIEW') : null;
    const ar = x ? x.account_requests.filter(a => a.state === 'Pending') : null;
    const SUM = {
      pipeline: () => [`${m.newThis.length}/8`, 'new dealers', m.newThis.length >= 8 * m.pace ? 'good' : 'bad'],
      design: () => x ? [dsn.length, `${dr.length} drawing${dr.length === 1 ? '' : 's'} open`, dr.some(r => ageBd(r.creation) > 2 && r.status !== 'Waiting on Customer') ? 'warn' : 'good'] : ['…', 'loading', 'mute'],
      quotes: () => [(qr ? qr.length : p.inqOpen.length) + p.qOut.length, `${p.qOut.length} quotes out`, (qr || []).some(q => ageBd(q.creation) > 2) || p.inqOpen.some(t => t.age > 2) ? 'warn' : 'good'],
      orders: () => [D.ship.length, oi && oi.length ? `${oi.length} new request${oi.length === 1 ? '' : 's'}` : kfmt(p.soVal) + ' open', p.corr.length || (oi || []).some(o => ageBd(o.creation) > 2) ? 'warn' : 'good'],
      purch: () => { const u = PU.data && PU.data.summary; if (!u) return [m.firm.length, `${m.late.length} late`, m.late.length ? 'bad' : 'good'];
        const late = (u.to_order || {}).late || 0, od = (u.pos || {}).overdue || 0; return [(u.to_order || {}).count || 0, `${late} late · ${od} PO${od === 1 ? '' : 's'} overdue`, late || od ? 'bad' : (u.to_order || {}).count ? 'warn' : 'good']; },
      mfg: () => { const f = FL.data && FL.data.summary; if (!f) return [m.act.length, `${D.needwo.length} lines need WO`, D.needwo.length || m.dup.length ? 'warn' : 'good'];
        return [f.wo_open, `open WOs · ${f.lines_need_wo} line${f.lines_need_wo === 1 ? '' : 's'} need one`, f.lines_need_wo ? 'bad' : f.wo_lanes.draft || f.wo_lanes.waiting_parts ? 'warn' : 'good']; },
      ship: () => [`${p.ready.length}/${D.ship.length}`, `ready · ${m.past.length} past due`, m.past.length ? 'bad' : 'good'],
      service: () => [svcOpen.length + (ar ? ar.length : 0), ar && ar.length ? `${ar.length} account request${ar.length === 1 ? '' : 's'}` : 'tickets our move', svcOpen.some(t => t.age > 2) || (ar || []).some(a => ageBd(a.creation) > 2) ? 'bad' : 'good'],
    };
    return SUM;
  }
  function stepper(m, cur) {
    const SUM = stageSum(m);
    return `<div class="chev">${STAGES.map(st => { const [v, l, k] = SUM[st.k](); return `<a href="#${st.k}" class="cv ${cur === st.k ? 'on' : ''}"><div class="cvn"><span class="dot ${k}"></span>${esc(st.n)}</div><div class="cvv">${esc(v)}</div><div class="cvl">${esc(l)}</div></a>`; }).join('')}</div>`;
  }

  V.pipeline = m => {
    const p = pipeData(m), tr = D.trend.filter(x => x.change != null && rowOK(x)).slice(0, 10);
    const fun = [
      ['design', 'In design', PL.data ? PL.data.schedules.filter(z => schedStage(z) === 'design').length : p.inqOpen.length + p.inqWait.length, PL.data ? 'fixture schedules · ' + PL.data.doc_requests.filter(r => DR_OPEN.includes(r.status)).length + ' drawings open' : 'design & quote tickets open', '#1d6bc8'],
      ['quotes', 'Quote requests', PL.data ? PL.data.quote_requests.filter(q => QR_ACTIVE.includes(q.state) && q.state !== 'ISSUED').length : p.inqOpen.length, 'from the portal, not yet issued', '#2a78d6'],
      ['quotes', 'Quotes out', p.qOut.length, kfmt(p.qVal) + ' waiting on dealers', '#3b84dc'],
      ['orders', 'Sales orders', D.ship.length, kfmt(p.soVal) + ' open', '#4c90e1'],
      ['purch', 'Need materials', p.soShort.length, m.firm.length + ' lines short', '#eb6834'],
      ['mfg', 'In production', p.soMfg.length, m.act.length + ' work orders', '#eda100'],
      ['ship', 'Ready to ship', p.ready.length, m.past.length + ' orders past due', '#12b76a'],
      ['service', 'Service', D.tk.filter(t => (SVC_TYPES.includes(t.type) || !t.type) && t.status === 'Open').length + (PL.data ? PL.data.account_requests.filter(a => AR_OPEN.includes(a.state)).length : 0), 'tickets & customer requests open', '#6250d6'],
      ['finance', 'Invoiced this month', D.fin.mtdN, kfmt(D.fin.mtd), '#067647'],
    ];
    const fmax = Math.max(...fun.map(f => f[2]), 1);
    return header('Sales pipeline', 'From first inquiry to invoice, and how far we are from break-even. Click a stage to dig in.') + `
      <div class="grid">
        <div class="card s8"><div class="card-h"><div><h2>Pipeline right now</h2><div class="sub">Live counts at each stage</div></div></div>
          <div class="funnel">${fun.map(([k, n, v, l, c], i) => `<a class="fr" href="#${k}"><div class="fl"><div class="fn">${n}</div><div class="small">${esc(l)}</div></div>
            <div class="ft"><i style="width:${Math.max(4, v / fmax * 100)}%;background:${c}"></i></div><div class="fv">${v}</div></a>`).join('')}</div></div>
        <div class="card s4"><div class="eyebrow">Break-even this month</div><div class="ring-wrap" style="margin-top:12px">${ring(m.newThis.length, 8, '#2a78d6', 'new dealers', 112)}
          <div><div class="small">On pace by today</div><div style="font-size:20px;font-weight:700">${(8 * m.pace).toFixed(1)}</div><div class="small" style="margin-top:8px">At $3K+ this month</div><div style="font-size:20px;font-weight:700">${m.new3k.length}</div></div></div>
          <div style="margin-top:16px" class="small">Invoiced ${money(D.fin.mtd)} of ${money(D.fin.goal)} target</div>${meter(D.fin.mtd / D.fin.goal, m.pace)}
          <div style="margin-top:14px;display:flex;justify-content:space-between" class="small"><span>SPIF qualifying orders</span><b style="color:var(--ink)">${m.spifQ.length}</b></div>
          <div style="display:flex;justify-content:space-between" class="small"><span>Rep payouts owed</span><b style="color:var(--ink)">$0</b></div>
          <div style="display:flex;justify-content:space-between" class="small"><span>Active dealers (90 days)</span><b style="color:var(--ink)">${D.active90}</b></div>
          <div style="display:flex;justify-content:space-between" class="small"><span>Dealers with no pricing tier</span><b style="color:var(--ink)">${D.tiers['(none)'] || 0}</b></div></div>
        ${card('Existing dealers, last 90 days vs the 90 before', 'Keep current business: change in invoiced amount, largest accounts first', dbars(tr.map(x => ({ html: cust(x.customer), value: x.change, title: `${money(x.prior)} → ${money(x.recent)}` })), v => (v > 0 ? '+' : '') + v + '%'), 's7')}
        ${card('Invoiced by month', 'Against the break-even target', '<div class="chart" id="ch-pipe"></div>', 's5')}
        ${tableCard('New dealers', '“New” = first submitted order or invoice in that month. Goal: 8 a month, each ordering $3K+ a month.', ['Dealer', 'First order', 'Tier', 'Rep', '#Last month', '#This month', '$3K+'],
          D.newd.filter(rowOK).map(x => `<tr><td>${cust(x.customer)}</td><td>${fmtd(x.first)}</td><td>${esc(x.tier || '—')}</td><td>${esc(x.rep || '—')}</td><td class="num">${money(x.last_month)}</td><td class="num">${money(x.this_month)}</td><td>${x.this_month >= 3000 ? badge('Yes', 'good') : badge('Not yet', 'mute')}</td></tr>`), '', 's7')}
        ${tableCard('SPIF candidates', `$3K+ orders since Oct 1. SPIF counts from ${fmtd(D.spif_start)}.`, ['Order', 'Dealer', '#Amount', 'SPIF'],
          D.spif.map(x => `<tr><td>${link('sales-order', x.so, short(x.so))}<div class="m">${fmtd(x.date)} · rep: ${esc(x.rep || 'none')}</div></td><td>${cust(x.customer)}</td><td class="num">${money(x.amount)}</td><td>${x.eligible ? badge('Qualifies', 'good') : badge('Before SPIF', 'mute')}</td></tr>`), '', 's5')}
      </div>`;
  };

  V.quotes = m => {
    const p = pipeData(m);
    const since = addDays(TODAY, -30);
    const tks = p.inq.filter(t => t.type === 'Quotation' && rowOK(t) && (!DONE_TK.includes(t.status) || (t.modified || t.created) >= since));
    const col = (title, sub, list, k) => `<div class="bcol"><div class="lane-h"><span><span class="dot ${k}"></span> ${title}</span><span class="ct">${list.length}</span></div><div class="small" style="margin:-4px 0 10px">${sub}</div>
      ${list.map(t => { const q = t.quotation && D.qByName[t.quotation], td = D.byRef['HD Ticket|' + t.name] || [];
        return `<div class="tcard"><div class="r"><span class="badge mute">Quote</span>${t.status === 'Open' && t.age > 2 ? badge(t.age + 'd', 'bad') : `<span class="small">${t.age}d</span>`}</div>
          <div class="tt" style="margin-top:8px"><a href="#" data-tksheet="${esc(t.name)}">${esc(t.subject || t.name)}</a></div><div class="m">${esc(t.raised_by || '')}</div>
          ${q ? `<div class="qchip">${link('quotation', q.name, short(q.name).replace('ilL-SAL-QTN-', ''))} · ${money(q.base_net_total)} · ${esc(q.docstatus === 0 ? 'Draft' : q.status)}</div>` : (t.type === 'Quotation' ? (LOGGED ? `<button class="cc-btn soft" style="margin-top:8px" data-linkq="${esc(t.name)}">Link quotation</button>` : '<div class="m" style="margin-top:6px">No quotation linked</div>') : '')}
          ${td.length ? `<div class="tdl">${td.slice(0, 3).map(x => `<div>☐ <a target="_blank" rel="noopener" href="${x.url}">${esc(x.title)}</a></div>`).join('')}${td.length > 3 ? `<div class="calc">+${td.length - 3} more</div>` : ''}</div>` : ''}
          <div class="r" style="margin-top:10px">${avs(t.assignedL)}<span class="small">${fmtd(t.created)}</span></div></div>`; }).join('') || '<div class="drop-hint">Nothing here</div>'}</div>`;
    const qrows = p.qOut.concat(S.qdraft ? p.qDraft : []).filter(rowOK).sort((a, b) => String(a.valid_till || '9').localeCompare(String(b.valid_till || '9')));
    const qrq = PL.data ? PL.data.quote_requests.filter(q => q.state === 'REQUESTED' || q.state === 'UNDER_REVIEW') : null, qrw = PL.data ? PL.data.quote_requests.filter(q => q.state === 'INFORMATION_NEEDED') : null;
    const qOpen = tks.filter(t => t.status === 'Open'), qWait = tks.filter(t => t.status === 'Replied');
    return header('Quotes', 'Quote requests from the portal, the offers and quotations we\'ve sent, and quotation tickets from sales@. Schedules arrive here from Design.') + `
      <div class="grid" style="margin-bottom:20px">
        ${qrq ? stat('Quote requests, our move', qrq.length, `${qrq.filter(q => ageBd(q.creation) > 2).length} older than 2 business days · ${qOpen.length} tickets open`, qrq.some(q => ageBd(q.creation) > 2) ? 'bad' : '').replace('card stat', 'card stat s3')
          : stat('Our move', qOpen.length, `${qOpen.filter(t => t.age > 2).length} waiting over 2 business days`, qOpen.some(t => t.age > 2) ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${stat('Waiting on dealer', (qrw ? qrw.length : 0) + qWait.length, `${qrw ? qrw.length + ' requests need info · ' : ''}${qWait.length} tickets replied`).replace('card stat', 'card stat s3')}
        ${stat('Quotes out', p.qOut.length, `${money(p.qVal)} waiting on dealers`).replace('card stat', 'card stat s3')}
        ${stat('Expiring in 7 days', p.qExp.length, `${p.qDraft.length} unsent drafts (last 120 days)`, p.qExp.length ? 'bad' : '').replace('card stat', 'card stat s3')}
      </div>
      ${sec('Quote requests', 'From the portal: requested → under review → issued → the dealer\'s answer. Red age = waiting on us more than 2 business days.')}${quoteLanes()}
      ${sec('Quotation tickets', 'Quote conversations from sales@ (design tickets are on <a href="#design">Design</a>)')}
      <div class="board" style="grid-template-columns:repeat(3,minmax(260px,1fr))">
        ${col('Our move', 'Open: needs a reply or a quote', tks.filter(t => t.status === 'Open').sort((a, b) => b.age - a.age), 'bad')}
        ${col('Waiting on customer', 'Replied: follow up if quiet for 10+ days', tks.filter(t => t.status === 'Replied').sort((a, b) => b.age - a.age), 'warn')}
        ${col('Done (last 30 days)', 'Resolved or closed', tks.filter(t => DONE_TK.includes(t.status)), 'good')}
      </div>
      <div class="grid" style="margin-top:20px">${tableCard('Quotes waiting on dealers', 'Submitted quotations still open, soonest expiry first', ['Quotation', 'Dealer', 'Sent', 'Valid till', '#Value', 'Ticket', 'Status'],
        qrows.map(q => { const vt = q.valid_till && String(q.valid_till).slice(0, 10), tkl = D.tkByQ[q.name] || [];
          return `<tr><td>${link('quotation', q.name, q.name.replace('ilL-SAL-QTN-', ''))}${q.ill_quote_request ? `<div class="m">${link('ill-quote-request', q.ill_quote_request)}</div>` : ''}</td><td>${cust(q.party_name)}</td><td>${fmtd(q.transaction_date)}<div class="m">${bdaysJS(q.transaction_date)} business days ago</div></td>
            <td>${vt ? (vt < TODAY ? badge('Expired ' + fmtd(vt), 'bad') : vt <= addDays(TODAY, 7) ? badge(fmtd(vt), 'warn') : fmtd(vt)) : '—'}</td><td class="num">${money(q.base_net_total)}</td>
            <td>${tkl.map(t => link('hd-ticket', t.name)).join(', ') || '<span class="calc">—</span>'}</td><td>${q.docstatus === 0 ? badge('Draft', 'mute') : badge('Waiting', 'info')}</td></tr>`; }),
        `<label class="cc-switch" style="color:var(--ink2)"><input type="checkbox" data-qdraft ${S.qdraft ? 'checked' : ''}><span style="background:${S.qdraft ? '#f39c12' : '#d0d5dd'}"></span>Include drafts</label>`)}</div>`;
  };
  const bdaysJS = d => { let a = new Date(String(d).slice(0, 10) + 'T12:00'), b = new Date(TODAY + 'T12:00'), n = 0; while (a < b) { a.setDate(a.getDate() + 1); if (a.getDay() % 6) n++; } return n; };


  // ticket board used by Sales orders (order-status tickets + any ticket linked to an order)
  function orderTicketBoard() {
    const since = addDays(TODAY, -30);
    const all = D.tk.filter(t => t.type === 'Sales Order' || t.sales_order);
    const tks = all.filter(t => rowOK(t) && (!DONE_TK.includes(t.status) || (t.modified || t.created) >= since));
    const card = t => { const so = t.sales_order, s = so && D.ship.find(x => x.so === so), td = D.byRef['HD Ticket|' + t.name] || [];
      return `<div class="tcard"><div class="r"><span class="badge ${t.type === 'Sales Order' ? 'info' : 'mute'}">${esc(t.type === 'Sales Order' ? 'Order status' : (t.type || 'Untyped'))}</span>${t.status === 'Open' && t.age > 2 ? badge(t.age + 'd', 'bad') : t.status === 'Replied' && t.idle > 10 ? badge(t.idle + 'd quiet', 'warn') : `<span class="small">${t.age}d</span>`}</div>
        <div class="tt" style="margin-top:8px"><a href="#" data-tksheet="${esc(t.name)}">${esc(t.subject || t.name)}</a></div><div class="m">${esc(t.raised_by || '')}</div>
        ${so ? `<div class="qchip">Order ${s ? `<a href="#so-${encodeURIComponent(so)}">${esc(short(so))}</a> · ${esc(s.status)} · ${money(s.value)}` : link('sales-order', so, short(so)) + ' · not open'}</div>` : (LOGGED && !DONE_TK.includes(t.status) ? `<button class="cc-btn soft" style="margin-top:8px" data-linkso="${esc(t.name)}">Link sales order</button>` : '<div class="m" style="margin-top:6px">No order linked</div>')}
        ${td.length ? `<div class="tdl">${td.slice(0, 3).map(x => `<div>☐ <a target="_blank" rel="noopener" href="${x.url}">${esc(x.title)}</a></div>`).join('')}${td.length > 3 ? `<div class="calc">+${td.length - 3} more</div>` : ''}</div>` : ''}
        <div class="r" style="margin-top:10px">${avs(t.assignedL)}<span class="small">${fmtd(t.created)}</span></div></div>`; };
    const col = (title, sub, list, k) => `<div class="bcol"><div class="lane-h"><span><span class="dot ${k}"></span> ${title}</span><span class="ct">${list.length}</span></div><div class="small" style="margin:-4px 0 10px">${sub}</div>${list.map(card).join('') || '<div class="drop-hint">Nothing here</div>'}</div>`;
    return `<div class="card-h" style="margin:28px 0 12px"><div><h2 style="font-size:17px">Order tickets</h2><div class="sub">Order-status tickets from sales@ and any ticket linked to a sales order (${all.filter(t => t.sales_order).length} linked so far)</div></div></div>
      <div class="board" style="grid-template-columns:repeat(3,minmax(260px,1fr))">
        ${col('Our move', 'Open: needs a reply or an update', tks.filter(t => t.status === 'Open').sort((a, b) => b.age - a.age), 'bad')}
        ${col('Waiting on customer', 'Replied: follow up if quiet for 10+ days', tks.filter(t => t.status === 'Replied').sort((a, b) => b.idle - a.idle), 'warn')}
        ${col('Done (last 30 days)', 'Resolved or closed', tks.filter(t => DONE_TK.includes(t.status)), 'good')}
      </div>`;
  }
  const tkPills = so => { const ts = (D.tkBySO[so] || []); if (!ts.length) return '';
    const open = ts.filter(t => t.status === 'Open').length, wait = ts.filter(t => t.status === 'Replied').length;
    return `<span class="pill" title="${esc(ts.map(t => t.name + ' ' + t.status).join(', '))}"><span class="dot ${open ? 'bad' : wait ? 'warn' : 'good'}"></span>${ts.length} ticket${ts.length > 1 ? 's' : ''}${open ? ' · ' + open + ' open' : wait ? ' · waiting' : ''}</span>`; };

  V.orders = m => {
    const p = pipeData(m), rows = D.ship.filter(rowOK);
    return header('Sales orders', 'Order requests from the portal, then every open order with its progress, to-dos, tasks and anything that needs correcting.') + `
      <div class="grid" style="margin-bottom:20px">
        ${stat('Open orders', D.ship.length, money(p.soVal) + ' total').replace('card stat', 'card stat s3')}
        ${stat('Past delivery date', m.past.length, '', m.past.length ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${stat('Need materials', p.soShort.length, 'Orders with short items').replace('card stat', 'card stat s3')}
        ${stat('Need correcting', p.corr.length, 'Flags below', p.corr.length ? 'bad' : '').replace('card stat', 'card stat s3')}
      </div>
      ${orderLanes()}
      ${sec('Open sales orders', 'Click an order for the full picture')}
      <div class="sol">${rows.map(s => { const fl = soFlags(s), td = soTodos(s.so), tk = soTasks(s.so);
        return `<a class="sorow" href="#so-${encodeURIComponent(s.so)}"><div class="so-a"><div class="so-n">${esc(short(s.so))}</div><div class="small">${esc(s.customer)} · ${esc(s.status)}</div></div>
          <div class="so-b">${miniSteps(s)}<div class="small">${soSteps(s).map(x => x[0] + ': ' + x[2]).slice(1, 4).join(' · ')}</div></div>
          <div class="so-c"><div class="num" style="font-weight:600">${money(s.value)}</div><div class="small">${s.delivery < TODAY ? `<span style="color:var(--badt)">Due ${fmtd(s.delivery)}</span>` : 'Due ' + fmtd(s.delivery)}</div></div>
          <div class="so-d">${tkPills(s.so)}${td.length ? `<span class="pill">☐ ${td.length} to-do${td.length > 1 ? 's' : ''}</span>` : ''}${tk.length ? `<span class="pill">▦ ${tk.length} task${tk.length > 1 ? 's' : ''}</span>` : ''}${fl.slice(0, 2).map(f => badge(f[0], f[1])).join('')}${fl.length > 2 ? `<span class="calc">+${fl.length - 2}</span>` : ''}</div>
          <div class="so-e">›</div></a>`; }).join('') || '<div class="card empty">No open sales orders</div>'}</div>
      ${orderTicketBoard()}
      ${D.drafts.length ? `<div class="grid" style="margin-top:20px">${tableCard('Draft sales orders', 'Not submitted, so they create no demand yet', ['Draft', 'Customer', '#Lines', '#Value', 'Created'], D.drafts.map(x => `<tr><td>${link('sales-order', x.so, short(x.so))}</td><td>${cust(x.customer)}</td><td class="num">${x.lines_n || ''}</td><td class="num">${money(x.value)}</td><td>${fmtd(x.created)}</td></tr>`))}</div>` : ''}
      <div class="grid" style="margin-top:20px">${tableCard('Order change requests', 'Changes, cancellations, reorders and replacements dealers asked for in the portal', ['Request', 'Order', 'Type', 'State', 'Owner', 'Due'],
        D.changes.map(c => `<tr><td>${link('ill-order-change', c.name)}</td><td>${link('sales-order', c.sales_order, short(c.sales_order))}</td><td>${esc(c.request_type)}</td><td>${esc(c.state)}</td><td>${c.assigned_to ? avatar(c.assigned_to) : '—'}</td><td>${fmtd(c.due_date)}</td></tr>`))}</div>`;
  };

  V.so = (m, id) => {
    const s = D.ship.find(x => x.so === id);
    // not open (completed, closed, a draft): Order 360 alone, from the order_360 endpoint
    if (!s) return `<a href="#orders" class="small" style="display:inline-block;margin-bottom:10px">← All sales orders</a>` + (LOGGED ? `<div id="so360" data-so="${esc(id)}" data-alone="1"><div class="card s12"><div class="skel"></div></div></div>` : header('Order not open', `${esc(id)} isn't an open sales order (it may be completed or closed).`, `<a class="cc-btn soft" target="_blank" href="/app/sales-order/${encodeURIComponent(id)}">Open in ERPNext</a>`));
    const pur = soPurch(s.so), wos = soWOs(s.so), nw = D.needwo.filter(n => n.so === s.so), td = soTodos(s.so), tk = soTasks(s.so), fl = soFlags(s), tks = D.tkBySO[s.so] || [];
    const q = s.quotation && D.qByName[s.quotation];
    return `<a href="#orders" class="small" style="display:inline-block;margin-bottom:10px">← All sales orders</a>` + header(esc(short(s.so)), `${cust(s.customer)} · ${esc(s.status)} · due ${fmtd(s.delivery)} · ${money(s.value)}`,
      `<div class="toolbar">${pBtn('+ Add to-do', `data-sotodo="${esc(s.so)}"`, true)}<a class="cc-btn soft" target="_blank" rel="noopener" href="/app/sales-order/${encodeURIComponent(s.so)}" style="text-decoration:none">Open in ERPNext</a></div>`) + `
      <div class="card" style="margin-bottom:20px">${bigSteps(s)}</div>
      <div class="grid">
        ${card('Needs correcting', '', fl.length ? fl.map(f => `<div style="padding:6px 0">${badge(f[0], f[1])}</div>`).join('') : '<div class="empty" style="padding:8px">Nothing flagged</div>', 's4')}
        ${card('To-dos', 'ERPNext ToDos on this order', (td.length ? td.map(x => `<div class="todo-r"><span>${avs(x.owners)}</span><a target="_blank" rel="noopener" href="${x.url}">${esc(x.title)}</a>${x.due ? (x.due < TODAY ? badge(fmtd(x.due), 'bad') : `<span class="small">${fmtd(x.due)}</span>`) : ''}${LOGGED ? `<button class="cc-btn soft" data-done="${x.ids.join(',')}">✓</button>` : ''}</div>`).join('') : '<div class="empty" style="padding:8px">No to-dos</div>'), 's4')}
        ${card('Related', '', `<div class="small" style="line-height:2">Quotation: ${q ? link('quotation', q.name, q.name.replace('ilL-SAL-QTN-', '')) + ' · ' + money(q.base_net_total) : (s.quotation ? link('quotation', s.quotation) : '—')}<br>
          Tickets: ${tks.length ? '' : '—'}${tks.map(t => `<div class="todo-r" style="line-height:1.4"><span>${sdot(t.status === 'Open' ? 'Our move' : t.status === 'Replied' ? 'Waiting' : t.status, t.status === 'Open' ? 'bad' : t.status === 'Replied' ? 'warn' : 'good')}</span>${link('hd-ticket', t.name, t.name + ' · ' + (t.subject || ''))}<span class="small">${t.age}d</span></div>`).join('')}Projects: ${(D.projBySO[s.so] || []).map(p => `<a href="#p-${esc(p.name)}">${esc(p.project_name)}</a>`).join(', ') || '—'}<br>
          Order requests: ${PL.data ? (PL.data.oiBySO[s.so] || []).map(o => `${link('ill-order-intake', o.name)} ${stBadge(o.state)}`).join(' ') || '—' : '…'}<br>
          Drawing requests: ${PL.data ? (PL.data.reqBySO[s.so] || []).map(r => `${link('ill-document-request', r.name)} ${stBadge(r.status)}`).join(' ') || '—' : '…'}<br>
          Tasks open: ${tk.length}</div>${tk.length ? `<div style="margin-top:8px">${tk.slice(0, 5).map(t => `<div class="todo-r"><span>${avs(t.owners)}</span><span>${esc(t.subject)}</span></div>`).join('')}</div>` : ''}`, 's4')}
        ${tableCard('Order lines', `${s.lines.length} lines`, ['Item', '#Qty', '#Delivered', '#Amount', ''], s.lines.map(l => `<tr><td>${link('item', l.item, l.name || l.item)}<div class="m mono">${esc(l.item)}</div></td><td class="num">${l.qty}</td><td class="num">${l.delivered}</td><td class="num">${money(l.amount)}</td><td>${l.old ? badge('Retired code', 'warn') : ''}</td></tr>`), '', 's12')}
        ${tableCard('Purchasing needed for this order', PU.data ? 'Short components, and the purchase orders feeding this order with their ETA' : 'Short components for this order and its work orders', ['Item', '#Short', 'Supplier', 'Order by', 'Draft PO / MR', ''],
          pur.map(r => `<tr><td>${link('item', r.item)}<div class="m">${esc(r.group || '')}</div></td><td class="num"><b>${+r.short_firm.toFixed(2)}</b></td><td>${r.supplier ? link('supplier', r.supplier) : badge('No supplier', 'warn')}</td>
            <td>${r.order_by ? (r.late ? badge('Late · ' + fmtd(r.order_by), 'bad') : fmtd(r.order_by)) : '—'}</td><td>${[r.draft_po && link('purchase-order', r.draft_po), r.mr && link('material-request', r.mr)].filter(Boolean).join('<br>') || '<span class="calc">None</span>'}</td>
            <td class="num">${!r.draft_po && !r.mr && !r.manufactured && LOGGED ? `<button class="cc-btn soft" data-mr="${esc(r.item)}">Draft MR</button>` : ''}</td></tr>`).concat(soPOs(s.so).map(p => `<tr><td colspan="3">${link('purchase-order', p.name)} <span class="small">${esc(p.supplier || '')} · ${esc(p.vendor_status || p.status || '')}</span></td><td colspan="3">${p.eta ? (p.overdue ? badge('ETA ' + fmtd(p.eta) + ' · overdue', 'bad') : p.will_miss ? badge('ETA ' + fmtd(p.eta) + ' · late for this order', 'warn') : 'ETA ' + fmtd(p.eta)) : '<span class="calc">No ETA</span>'}</td></tr>`)), '', 's6')}
        ${tableCard('Manufacturing', `${wos.filter(w => w.flag === 'Active').length} active work orders${nw.length ? ` · ${nw.length} line(s) need one` : ''}`, ['Work order', 'Item', '#Qty', 'Status'],
          wos.map(w => `<tr><td>${link('work-order', w.wo)}</td><td>${esc(w.name || w.item)}</td><td class="num">${w.qty}</td><td>${w.flag === 'Active' ? badge(w.status, w.draft ? 'warn' : 'info') : badge('Duplicate/stale', 'bad')}</td></tr>`).concat(nw.map(n => `<tr><td>${badge('Needs WO', 'bad')}</td><td>${link('item', n.item)}</td><td class="num">${n.qty}</td><td></td></tr>`)), '', 's6')}
      </div>${LOGGED ? `<div id="so360" data-so="${esc(s.so)}" style="margin-top:20px"></div>` : ''}`;
  };

  V.purch_low = () => {
    const inPur = new Set(D.purch.map(r => r.item)), low = D.lowstock.filter(b => !inPur.has(b.item) && rowOK(b));
    return tableCard('General low stock', 'Items whose projected stock is below zero across all demand (not already listed above). No reorder levels are set yet, so this is the only low-stock signal.', ['Item', 'Warehouse', '#On hand', '#Reserved', '#On order', '#Projected', ''],
      low.map(b => `<tr><td>${link('item', b.item)}</td><td>${esc(b.warehouse)}</td><td class="num">${+b.actual.toFixed(1)}</td><td class="num">${+b.reserved.toFixed(1)}</td><td class="num">${+b.ordered.toFixed(1)}</td><td class="num"><b style="color:var(--badt)">${+b.projected.toFixed(1)}</b></td>
        <td class="num">${LOGGED ? `<button class="cc-btn soft" data-mrlow="${esc(b.item)}" data-qty="${Math.ceil(-b.projected)}">Draft MR</button>` : ''}</td></tr>`));
  };


  const SVC_TYPES = ['Service', 'Issue', 'Unspecified'];
  V.service = m => {
    const since = addDays(TODAY, -30);
    const all = D.tk.filter(t => SVC_TYPES.includes(t.type) || !t.type);
    const tks = all.filter(t => rowOK(t) && (!DONE_TK.includes(t.status) || (t.modified || t.created) >= since));
    const open = all.filter(t => t.status === 'Open'), wait = all.filter(t => t.status === 'Replied'), done30 = all.filter(t => DONE_TK.includes(t.status) && (t.modified || t.created) >= since);
    const buckets = [['0–2 days', 0, 2], ['3–5 days', 3, 5], ['6–10 days', 6, 10], ['Over 10 days', 11, 1e9]];
    const ageRows = buckets.map(([l, a, b]) => ({ label: l, value: open.concat(wait).filter(t => t.age >= a && t.age <= b).length, color: b > 10 ? '#eb6834' : '#2a78d6' }));
    const col = (title, sub, list, k) => `<div class="bcol"><div class="lane-h"><span><span class="dot ${k}"></span> ${title}</span><span class="ct">${list.length}</span></div><div class="small" style="margin:-4px 0 10px">${sub}</div>
      ${list.map(t => { const so = t.sales_order, s = so && D.ship.find(x => x.so === so), td = D.byRef['HD Ticket|' + t.name] || [];
        return `<div class="tcard"><div class="r"><span class="badge ${t.type === 'Service' ? 'warn' : 'mute'}">${esc(t.type || 'Untyped')}</span>${t.status === 'Open' && t.age > 2 ? badge(t.age + 'd', 'bad') : t.status === 'Replied' && t.idle > 10 ? badge(t.idle + 'd quiet', 'warn') : `<span class="small">${t.age}d</span>`}</div>
          <div class="tt" style="margin-top:8px"><a href="#" data-tksheet="${esc(t.name)}">${esc(t.subject || t.name)}</a></div><div class="m">${esc(t.raised_by || '')}</div>
          ${so ? `<div class="qchip">Order ${s ? `<a href="#so-${encodeURIComponent(so)}">${esc(short(so))}</a> · ${esc(s.status)}` : link('sales-order', so, short(so))}</div>` : (LOGGED && !DONE_TK.includes(t.status) ? `<button class="cc-btn soft" style="margin-top:8px" data-linkso="${esc(t.name)}">Link sales order</button>` : '')}
          ${td.length ? `<div class="tdl">${td.slice(0, 3).map(x => `<div>☐ <a target="_blank" rel="noopener" href="${x.url}">${esc(x.title)}</a></div>`).join('')}${td.length > 3 ? `<div class="calc">+${td.length - 3} more</div>` : ''}</div>` : ''}
          <div class="r" style="margin-top:10px">${avs(t.assignedL)}<span class="small">${fmtd(t.created)}</span></div></div>`; }).join('') || '<div class="drop-hint">Nothing here</div>'}</div>`;
    const people = {}; open.concat(wait).forEach(t => (t.assignedL.length ? t.assignedL : ['(unassigned)']).forEach(u => { people[u] = (people[u] || 0) + 1; }));
    return header('Service', 'After shipping: customer requests from the portal (dealer applications, address and contact changes) and tech support tickets from sales@.') + `
      ${accountLanes()}
      ${sec('Service tickets', 'What\'s waiting on us, what\'s waiting on the customer, and how old it is')}
      <div class="grid" style="margin-bottom:20px">
        ${stat('Our move', open.length, `${open.filter(t => t.age > 2).length} waiting over 2 business days`, open.some(t => t.age > 2) ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${stat('Waiting on customer', wait.length, `${wait.filter(t => t.idle > 10).length} quiet for 10+ days`).replace('card stat', 'card stat s3')}
        ${stat('Resolved, last 30 days', done30.length, '').replace('card stat', 'card stat s3')}
        ${stat('Linked to an order', all.filter(t => t.sales_order).length, `of ${all.length} service tickets`).replace('card stat', 'card stat s3')}
        ${card('Age of open tickets', 'Open and waiting tickets, by business days since created', hbars(ageRows, { lw: '120px' }), 's6')}
        ${card('Who has them', 'Open and waiting tickets per person', hbars(Object.entries(people).sort((a, b) => b[1] - a[1]).map(([u, v]) => ({ html: u === '(unassigned)' ? '<span class="calc">Unassigned</span>' : `${avatar(u)} ${esc(SHORT[u] || u)}`, value: v })), { lw: '140px' }), 's6')}
      </div>
      <div class="board" style="grid-template-columns:repeat(3,minmax(260px,1fr))">
        ${col('Our move', 'Open: needs a reply or a fix', tks.filter(t => t.status === 'Open').sort((a, b) => b.age - a.age), 'bad')}
        ${col('Waiting on customer', 'Replied: close it if quiet for 10+ days', tks.filter(t => t.status === 'Replied').sort((a, b) => b.idle - a.idle), 'warn')}
        ${col('Done (last 30 days)', 'Resolved or closed', tks.filter(t => DONE_TK.includes(t.status)), 'good')}
      </div>`;
  };
  function linkSO(tid) {
    const t = D.tk.find(x => x.name === tid); if (!t) return;
    const sos = D.ship.map(s => s.so);
    sheet('Link a sales order', `Ticket ${esc(t.name)}: ${esc(t.subject || '')}`, fld('Sales order', `<input type="text" name="lso" list="ccsolist" placeholder="Start typing a dealer or order number"><datalist id="ccsolist">${D.ship.map(s => `<option value="${esc(s.so)}">${esc(s.customer)} · ${money(s.value)} · ${esc(s.status)}</option>`).join('')}</datalist>`) + '<p class="small">Open orders are listed. You can also paste any sales order number.</p>', async el => {
      const v = val(el, 'lso').trim(); if (!v) throw new Error('enter a sales order');
      await gw('save', { dt: 'HD Ticket', name: t.name, values: { ill_sales_order: v } }); toast('Sales order linked to ticket ' + esc(t.name)); PL.stale = true;
    }, 'Link');
  }

  V.work = m => V.projects(m);
  V.rec = m => header('This week & recommendations', 'What the team has to decide or do, and the actions the data points to.') + `<div class="grid">
    ${card('This week', '', `<div class="note">${D.notes['Command Center – This week'] || '<div class="empty">No note yet</div>'}</div>`, 's6', `<span class="calc">${noteLink('Command Center – This week')}</span>`)}
    ${card('Recommendations', '', `<div class="note">${D.notes['Command Center – Recommendations'] || '<div class="empty">No note yet</div>'}</div>`, 's6', `<span class="calc">${noteLink('Command Center – Recommendations')}</span>`)}</div>`;

  function linkQuote(tid) {
    const t = D.tk.find(x => x.name === tid); if (!t) return;
    const qs = D.quotes.filter(q => q.docstatus < 2);
    sheet('Link a quotation', `Ticket ${esc(t.name)}: ${esc(t.subject || '')}`, fld('Quotation', `<input type="text" name="lq" list="ccqlist" placeholder="Start typing a dealer or quote number"><datalist id="ccqlist">${qs.map(q => `<option value="${esc(q.name)}">${esc(q.party_name)} · ${money(q.base_net_total)} · ${esc(q.docstatus === 0 ? 'Draft' : q.status)}</option>`).join('')}</datalist>`), async el => {
      const v = val(el, 'lq').trim(); if (!D.qByName[v]) throw new Error('pick a quotation from the list');
      await gw('save', { dt: 'HD Ticket', name: t.name, values: { ill_quotation: v } }); toast('Quotation linked to ticket ' + esc(t.name)); PL.stale = true;
    }, 'Link');
  }
  function soTodo(so) {
    sheet('Add a to-do for this order', esc(short(so)), `${fld('To-do', '<input type="text" name="tt" placeholder="What needs to happen?">')}<div class="cc-field"><span>Owners</span>${ownerChips()}</div>
      <div class="cc-row2">${fld('Due', '<input type="date" name="td">')}${fld('Priority', sel('tp', ['Medium', 'High', 'Low'], 'Medium'))}</div>${fld('Notes', '<textarea name="tn" rows="2"></textarea>')}`, async el => {
      const title = val(el, 'tt').trim(), own = checked(el); if (!title || !own.length) throw new Error('add a title and at least one owner');
      const doc = { doctype: 'ToDo', status: 'Open', priority: val(el, 'tp'), assigned_by: USER, reference_type: 'Sales Order', reference_name: so,
        description: `<p><b>${esc(title)}</b></p>${val(el, 'tn').trim() ? `<p>${esc(val(el, 'tn').trim())}</p>` : ''}<p>[ad-hoc] Owners: ${own.join(', ')}</p>` };
      if (val(el, 'td')) doc.date = val(el, 'td');
      toast(todoToast('Saved to ERPNext', await addTodos(doc, own)));
    }, 'Add to-do');
  }
  function bindPipe() {
    root.querySelectorAll('[data-linkq]').forEach(b => b.onclick = () => linkQuote(b.dataset.linkq));
    root.querySelectorAll('[data-linkso]').forEach(b => b.onclick = () => linkSO(b.dataset.linkso));
    root.querySelectorAll('[data-sotodo]').forEach(b => b.onclick = () => soTodo(b.dataset.sotodo));
    root.querySelectorAll('[data-qdraft]').forEach(b => b.onchange = () => { S.qdraft = b.checked; render(); });
    const ch = $('#ch-pipe'); if (ch) { const ms = D.monthly; vbars(ch, ms.map(x => fmtM(x.month)), [{ name: 'Invoiced', color: '#2a78d6', values: ms.map(x => x.si) }], { fmt: kfmt, target: D.fin.goal, targetLabel: 'Target ' + kfmt(D.fin.goal), h: 220 }); }
  }

