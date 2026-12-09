  /* ---------------- production board (manufacturing) ----------------
     The warehouse "Schedule Wizard", live: order queue with build points, capacity burn-down,
     waiting for parts, shipped and on-time. Data: illumenate_lighting...production_board.get_board
     (app endpoint, read-only). Weights and capacity: ilL-Production-Settings. */
  const PB_API = 'illumenate_lighting.illumenate_lighting.api.production_board.get_board';
  const PB_SET_API = 'illumenate_lighting.illumenate_lighting.api.production_board.set_build_counts';
  const PB = { data: null, err: null, busy: false, at: 0, filter: 'all', sort: 'esd', tab: 'flow' };
  const PB_ST = { 1: ['Pend-Prod', 'info'], 2: ['In-Prod', 'good'], 3: ['Pend-Ship', 'good'], 5: ['Held', 'bad'], 7: ['Paint', 'warn'], 9: ['Waiting for parts', 'warn'] };
  const PB_RUNS = [['runs_2c', '2C'], ['runs_3c', '3C'], ['runs_4c', '4C'], ['runs_5c', '5C'], ['runs_6c', '6C'], ['loose', 'Loose'], ['wet', 'WR'], ['fmc', 'FMC'], ['assembly', 'Assy']];
  const pbMoney = v => v == null ? '<span class="calc">—</span>' : money(v);
  const pbPct = (v, flag) => v == null ? '<span class="calc">—</span>' : `<span class="${flag != null && v > flag ? 'pb-hi' : ''}">${(v * 100).toFixed(1)}%</span>`;
  const pbNum = (v, d = 1) => v == null ? '—' : (+v).toLocaleString('en-US', { maximumFractionDigits: d });
  const pbN = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  const pbCount = v => v ? pbNum(v, 2) : '<span class="calc">·</span>';
  const pbEsd = r => { if (!r.esd) return '<span class="calc">—</span>'; const k = r.esd < PB.data.today ? 'pb-late' : r.esd === PB.data.today ? 'pb-today' : '';
    return `<span class="${k}" title="${r.esd_is_ship_date ? 'Estimated ship date' : 'No ship date set: delivery date'}">${fmtd(r.esd)}${r.esd_is_ship_date ? '' : '*'}</span>`; };
  const pbWarn = r => r.warnings && r.warnings.length ? ` <span class="badge warn" title="${esc(r.warnings.join('\n'))}">!</span>` : '';
  /* Build lines with no work order yet (the order may have others): same wording as the warehouse flow. */
  const pbNeedsWo = r => { const m = r.missing_work_orders || []; return m.length ? `<div class="m">Needs a work order: ${m.slice(0, 2).map(n => `${esc(n.item_name || n.item)} × ${pbNum(n.qty, 2)}`).join('; ')}${m.length > 2 ? `; + ${m.length - 2} more` : ''}</div>` : ''; };
  PB.queueRows = () => {
    const X = PB.data, flag = X.settings.commission_flag_pct;
    let rows = X.queue.filter(r => (PB.filter === 'all' || String(r.status) === PB.filter) && rowOK(r));
    const by = { esd: (a, b) => String(a.esd || '9').localeCompare(String(b.esd || '9')), worth: (a, b) => (b.worth || 0) - (a.worth || 0), points: (a, b) => b.points - a.points };
    rows = rows.slice().sort(by[PB.sort] || by.esd);
    return rows.map(r => `<tr class="${r.past_due ? 'pb-row-late' : ''}"><td>${link('sales-order', r.so, short(r.so))}${pbWarn(r)}<div class="m">${esc(r.customer || '')}</div></td>
      <td class="num">${pbMoney(r.amount)}</td><td class="num">${pbPct(r.com_pct, flag)}</td><td>${ie('Sales Order', r.so, 'ill_estimated_ship_date', r.esd_is_ship_date ? r.esd : '', pbEsd(r), 'date', 'estimated ship date')}</td><td>${badge(PB_ST[r.status][0], PB_ST[r.status][1])}${pbNeedsWo(r)}</td>
      ${PB_RUNS.map(([k]) => pbCountCell(r, k)).join('')}
      <td class="num"><b>${pbNum(r.points)}</b>${pbAdjusted(r) ? `<div class="pb-adjm" title="${esc(r.adjust_note || 'Adjusted by hand')}">adjusted</div>` : ''}</td><td class="num">${pbNum(r.hours)}</td><td class="num">${r.worth == null ? '<span class="calc">—</span>' : money(r.worth)}</td><td class="pb-notes">${ie('Sales Order', r.so, 'ill_floor_notes', r.notes || '', esc(r.notes) || '<span class="calc">—</span>', 'long', 'floor notes')}</td>
      ${X.can_adjust ? `<td class="no-print"><button class="cc-btn soft pb-adjb" data-pbadj="${esc(r.so)}" title="Correct the 2C–6C runs and adders for this order">Edit</button></td>` : ''}</tr>`);
  };
  /* Floor corrections: the counted totals come from the pinned builds; the order stores the difference. */
  const pbAdjusted = r => r.adjustments && Object.keys(r.adjustments).length > 0;
  const pbCounted = (r, k) => Math.max((r.counts[k] || 0) - ((r.adjustments || {})[k] || 0), 0);
  const pbCountCell = (r, k) => {
    const d = (r.adjustments || {})[k];
    if (!d) return `<td class="num">${pbCount(r.counts[k])}</td>`;
    return `<td class="num pb-adjc" title="Counted from the build: ${pbNum(pbCounted(r, k), 2)}. Adjusted ${d > 0 ? '+' : ''}${pbNum(d, 2)}${r.adjust_note ? ': ' + esc(r.adjust_note) : ''}">${pbCount(r.counts[k])}</td>`;
  };
  function pbAdjust(so) {
    const r = PB.data && PB.data.queue.find(x => x.so === so); if (!r) return;
    const inputs = PB_RUNS.map(([k, n]) => fld(`${n} <span class="calc">counted ${pbNum(pbCounted(r, k), 2)}</span>`,
      `<input type="number" name="pbc_${k}" min="0" step="any" inputmode="decimal" value="${+(r.counts[k] || 0)}">`)).join('');
    sheet('Edit build counts', `${link('sales-order', r.so, short(r.so))} · ${esc(r.customer || '')}`,
      `<p class="small">Set the order's totals when the configured fixtures don't show all of the work. Runs are by conductor count; WR, FMC, Assy and Loose are the adders. The difference from what the builds count is saved on the sales order, kept through recounts, and noted on its timeline.</p>
      <div class="pb-adjg">${inputs}</div>
      ${fld('Why', `<textarea name="pbnote" rows="2" maxlength="500" placeholder="e.g. Field splice adds a 3C run">${esc(r.adjust_note || '')}</textarea>`)}
      ${pbAdjusted(r) ? '<label class="small" style="display:flex;gap:6px;align-items:center;margin-bottom:10px"><input type="checkbox" name="pbreset"> Clear every adjustment and go back to the counted totals</label>' : ''}`,
      async el => {
        const reset = el.querySelector('[name=pbreset]') && el.querySelector('[name=pbreset]').checked;
        const counts = {}; PB_RUNS.forEach(([k]) => { const v = val(el, 'pbc_' + k); if (v !== '') counts[k] = +v; });
        if (!reset && Object.values(counts).some(v => !(v >= 0))) throw new Error('counts must be zero or more');
        const res = await call(PB_SET_API, { sales_order: r.so, counts: JSON.stringify(counts), note: val(el, 'pbnote'), reset: reset ? 1 : 0 });
        Object.assign(r, { counts: res.counts, adjustments: res.adjustments, adjust_note: res.adjust_note, points: res.points, hours: res.hours });
        PB.at = 0; toast(`${esc(short(r.so))}: build points now ${pbNum(res.points)}`);
      }, 'Save counts');
  }
  // Flow (v9) leads; the rest are the Schedule Wizard workbook's views, kept for reporting.
  const PB_TABS = [['flow', 'Flow'], ['labels', 'Labels'], ['reels', 'Reel count'], ['board', 'Schedule board'], ['mrs', 'Material requests'], ['inbound', 'Run rate & daily $'], ['report', 'Monthly report'], ['releases', 'Releases & holds'], ['prowc', 'Proforma & will call'], ['paint', 'Paint']];
  const PB_MR_LANES = [['draft', 'Draft', 'mute'], ['needs_wo', 'Needs work order', 'warn'], ['building', 'Building', 'info'], ['done', 'Done (30 days)', 'good']];
  const pbMrOpen = X => (X.material_requests || []).filter(r => r.lane !== 'done');
  const pbMonth = m => new Date(m + 'T12:00').toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
  const pbSo = r => `${link('sales-order', r.so, short(r.so))}<div class="m">${esc(r.customer || '')}</div>`;
  try { const t = localStorage.getItem('cc.mfg.tab.' + USER); if (t && PB_TABS.some(x => x[0] === t)) PB.tab = t; } catch (e) { }
  // Labels and Reel count only show when their flag is on and the user may use them (pbTabOn, labels section below)
  const PB_REPORTS = ['board', 'inbound', 'report', 'releases', 'prowc', 'paint'];
  const pbTabs = () => { const X = PB.data, mrN = X ? pbMrOpen(X).length : 0, mrLate = X ? pbMrOpen(X).some(r => r.late) : false, lbN = LB.total;
    const label = (k, n) => `${n}${k === 'mrs' && mrN ? ` <span class="badge ${mrLate ? 'bad' : 'info'}">${mrN}</span>` : ''}${k === 'labels' && lbN ? ` <span class="badge info">${lbN}</span>` : ''}`;
    if (SHELL) {   // new layout: the working tabs, then the workbook views in one "Reports" menu
      const vis = PB_TABS.filter(([k]) => pbTabOn(k) || PB.tab === k), main = vis.filter(([k]) => !PB_REPORTS.includes(k)), rep = vis.filter(([k]) => PB_REPORTS.includes(k));
      const curRep = rep.find(([k]) => k === PB.tab);
      return `<div class="seg pb-tabs no-print">${main.map(([k, n]) => `<button data-pbt="${k}" class="${PB.tab === k ? 'on' : ''}">${label(k, n)}</button>`).join('')}${rep.length ? `<details class="ql-menu pb-rep"><summary class="${curRep ? 'on' : ''}">${curRep ? 'Report: ' + esc(curRep[1]) : 'Reports'} ▾</summary><div class="ql-pop">${rep.map(([k, n]) => `<button type="button" data-pbt="${k}" class="${PB.tab === k ? 'on' : ''}">${esc(n)}</button>`).join('')}</div></details>` : ''}</div>`;
    }
    return `<div class="seg pb-tabs no-print">${PB_TABS.filter(([k]) => pbTabOn(k) || PB.tab === k).map(([k, n]) => `${k === 'board' ? '<span class="pb-tabsep" title="The Schedule Wizard workbook\'s views, kept for reporting">Reports</span>' : ''}<button data-pbt="${k}" class="${PB.tab === k ? 'on' : ''}">${n}${k === 'mrs' && mrN ? ` <span class="badge ${mrLate ? 'bad' : 'info'}">${mrN}</span>` : ''}${k === 'labels' && lbN ? ` <span class="badge info">${lbN}</span>` : ''}</button>`).join('')}</div>`; };
  const pbTabBind = () => root.querySelectorAll('[data-pbt]').forEach(b => b.onclick = () => { PB.tab = b.dataset.pbt; try { localStorage.setItem('cc.mfg.tab.' + USER, PB.tab); } catch (e) { } $('#pbroot').innerHTML = PB.body(); PB.bind(); });
  const pbTabsRedraw = () => { const t = $('#pbroot .pb-tabs'); if (t) { t.outerHTML = pbTabs(); pbTabBind(); } };
  PB.body = () => {
    const X = PB.data; PB.after = null;
    const tabs = pbTabs();
    if (PB.tab === 'flow') return tabs + `<div id="flroot">${FL.body()}</div>`;
    if (PB.tab === 'labels') return tabs + `<div id="lbroot">${LB.body()}</div>`;
    if (PB.tab === 'reels') return tabs + `<div id="rlroot">${RL.body()}</div>`;
    if (!X) return tabs + (PB.err ? `<div class="err">Couldn't load the production board: ${esc(PB.err)}</div>` : '<div class="empty">Loading the production board…</div>');
    const money0 = X.money || PB.tab === 'mrs' ? '' : '<p class="small">Dollar figures need the Command Center Finance or Manufacturing Manager role.</p>';
    return tabs + money0 + (({ mrs: PB.mrs, inbound: PB.inbound, report: PB.report, releases: PB.releases, prowc: PB.prowc, paint: PB.paint })[PB.tab] || PB.board)(X);
  };
  /* Manufacture-type Material Requests (the Purchasing desk only shows Purchase ones). Lanes follow their work orders. */
  PB.mrs = X => {
    const rows = (X.material_requests || []).filter(rowOK), open = pbMrOpen(X);
    const cardFn = r => `<div class="tcard"><div class="r">${link('material-request', r.name, r.name.replace(/^MAT-MR-\d{4}-/, 'MR '))}${r.schedule_date ? (r.late ? badge('Needed ' + fmtd(r.schedule_date), 'bad') : `<span class="small">Needed ${fmtd(r.schedule_date)}</span>`) : ''}</div>
      <div class="m" style="margin-top:6px">${r.items.slice(0, 3).map(i => `${esc(i.item_name || i.item)} × ${pbNum(i.qty, 2)}`).join('<br>')}${r.items.length > 3 ? `<br>+ ${r.items.length - 3} more` : ''}</div>
      ${r.sales_orders.map(so => `<div class="qchip">For ${link('sales-order', so, short(so))}</div>`).join('')}
      ${r.work_orders.map(w => `<span class="qchip" title="${esc(w.status)} · ${pbNum(w.produced_qty, 2)} of ${pbNum(w.qty, 2)} made">WO ${link('work-order', w.name, String(w.name).split('-').slice(-1)[0])} · ${esc(w.status)}</span>`).join('')}
      ${r.docstatus === 0 ? '<div class="small" style="margin-top:6px">Draft: submit in ERPNext</div>' : r.lane === 'needs_wo' ? `<div class="small" style="margin-top:6px"><a target="_blank" rel="noopener" href="${docUrl('material-request', r.name)}">Open to create a work order</a></div>` : ''}</div>`;
    const cols = PB_MR_LANES.map(([k, n, tone]) => { const cs = rows.filter(r => r.lane === k);
      return `<div class="bcol"><div class="lane-h"><span><span class="dot ${tone}"></span> ${esc(n)}</span><span class="ct">${cs.length}</span></div>${cs.map(cardFn).join('') || '<div class="drop-hint">Nothing here</div>'}</div>`; });
    return `<div class="ex-kpis pb-kpis">${stat('Open requests', open.length, 'Manufacture-type material requests')}${stat('Need a work order', open.filter(r => r.lane === 'needs_wo').length, 'Submitted, no work order yet', open.some(r => r.lane === 'needs_wo') ? 'warn' : '')}${stat('Past needed date', open.filter(r => r.late).length, 'Not finished by the required date', open.some(r => r.late) ? 'bad' : '')}</div>
      <div class="toolbar no-print" style="margin-bottom:12px"><a class="cc-btn soft" style="text-decoration:none" target="_blank" rel="noopener" href="/app/material-request/new?material_request_type=Manufacture">+ New manufacture request</a><a class="cc-btn soft" style="text-decoration:none" target="_blank" rel="noopener" href="/app/material-request?material_request_type=Manufacture">All in ERPNext</a></div>
      <div class="board pu-board" style="grid-template-columns:repeat(${PB_MR_LANES.length},minmax(220px,1fr))">${cols.join('')}</div>`;
  };
  PB.inbound = X => {
    const I = X.inbound, Dd = X.daily, flag = X.settings.commission_flag_pct;
    const days = I.days.slice().reverse();
    const kpis = [
      stat('Received today', pbMoney(I.today_amount), I.today ? pbN(I.today.count, 'order') + (I.today.rush ? ` · ${I.today.rush} rush` : '') : 'Not a workday'),
      stat('Average per day this month', pbMoney(I.month_avg_amount), 'Workdays before today'),
      stat('Average per day, last 30 workdays', pbMoney(I.avg_30_amount), 'Used for the run-rate estimate'),
      stat('Received this month', pbMoney(I.month_received_amount), ''),
      stat('Shipped per day this month', pbMoney(Dd.average_amount), Dd.needed_amount != null ? `Need ${money(Dd.needed_amount)}/day to reach the goal` : 'Days with shipments'),
    ];
    const rows = I.days.map(r => `<tr><td>${fmtd(r.date)}</td><td class="num">${r.count}</td><td class="num">${pbMoney(r.amount)}</td><td class="num">${pbPct(r.com_pct, flag)}</td><td class="num">${r.zero || ''}</td><td class="num">${r.same_day || ''}</td><td class="num">${r.next_day || ''}</td><td class="num">${r.rush || ''}</td></tr>`);
    const drows = Dd.days.map(r => `<tr><td>${fmtd(r.date)}</td><td class="num">${r.count || ''}</td><td class="num">${r.date > X.today ? '<span class="calc">—</span>' : pbMoney(r.amount)}</td></tr>`);
    PB.after = () => {
      if (!X.money) return;
      vbars($('#pbinb'), days.map(r => fmtd(r.date)), [{ name: 'Received', color: '#2a78d6', values: days.map(r => r.amount) }], { target: X.goal.needed_per_day || 0, targetLabel: X.goal.needed_per_day ? 'Needed per day' : '', fmt: kfmt, h: 220 });
      const past = Dd.days.filter(r => r.date <= X.today);
      vbars($('#pbdaily'), past.map(r => fmtd(r.date)), [{ name: 'Shipped', color: '#12b76a', values: past.map(r => r.amount) }], { target: Dd.needed_amount || 0, targetLabel: Dd.needed_amount ? 'Needed per day' : '', fmt: kfmt, h: 220 });
    };
    return `<div class="ex-kpis pb-kpis">${kpis.join('')}</div><div class="grid">
      ${card('Orders received per workday', 'Run rate: submitted sales orders by order date, last 30 workdays.', X.money ? '<div class="chart" id="pbinb"></div>' : '<div class="empty">Needs the finance role</div>', 's12')}
      ${tableCard('Inbound by day', 'Same day = ship date is the day received. Next day = the next workday. Rush = ship date within 3 workdays.', ['Received', '#Orders', '#$', '#Com %', '#$0 orders', '#Same day', '#Next day', '#Rush'], rows, '', 's7')}
      ${card('Daily dollars', 'Shipped (delivery notes) per workday this month.', (X.money ? '<div class="chart" id="pbdaily"></div>' : '') + `<div class="tw"><table><thead><tr><th>Day</th><th class="num">Shipments</th><th class="num">$</th></tr></thead><tbody>${drows.join('')}</tbody></table></div>`, 's5')}
    </div>`;
  };
  PB.report = X => {
    const R = X.reporting, flag = X.settings.commission_flag_pct;
    const line = (label, key, fmt, note) => `<tr><td>${label}${note ? `<div class="m">${note}</div>` : ''}</td>${R.map(m => `<td class="num">${fmt(m[key], m)}</td>`).join('')}</tr>`;
    const pct = v => v == null ? '<span class="calc">—</span>' : `<b class="${v < 1 ? 'pb-hi' : 'pb-ok'}">${Math.round(v * 100)}%</b>`;
    const body = [
      line('Goal', 'goal_amount', v => v ? pbMoney(v) : '<span class="calc">not set</span>'),
      line('Shipped', 'shipped_amount', pbMoney, 'Delivery notes this month'),
      line('Scheduled / available to ship', 'scheduled_amount', pbMoney, 'Open orders by ship date (WFP by part ETA), incl. hold for ship'),
      line('Estimated run rate', 'run_rate_amount', (v, m) => pbMoney(v) + `<div class="m">${m.workdays} workdays</div>`, '30-day average received per day × workdays left'),
      line('At risk', 'at_risk_amount', pbMoney, 'Waiting for parts and going to miss, plus held orders'),
      line('Expected releases', 'release_amount', pbMoney, 'Hold for release / confirmation by likely ship date'),
      line('<b>Projection</b>', 'projected_amount', v => `<b>${pbMoney(v)}</b>`),
      line('Projection without at-risk', 'projected_safe_amount', pbMoney),
      line('Projection vs goal', 'goal_pct', pct),
      line('Avg commission (known orders)', 'com_pct', v => pbPct(v, flag)),
    ];
    return `<div class="grid"><div class="card flush s12"><div class="card-h"><div><h2>Monthly report</h2><div class="sub">This month and the next two against the shipping goal (goals are set in Weights &amp; capacity).</div></div></div>
      <div class="tw"><table class="pb-rep"><thead><tr><th></th>${R.map(m => `<th class="num">${pbMonth(m.month)}</th>`).join('')}</tr></thead><tbody>${body.join('')}</tbody></table></div></div></div>`;
  };
  PB.releases = X => {
    const Rl = X.releases, H = X.ship_holds, flag = X.settings.commission_flag_pct;
    const mcards = Rl.months.map(m => stat(pbMonth(m.month), pbMoney(m.amount), `${pbN(m.count, 'release')}${X.money ? ' · com ' + pbPct(m.com_pct, flag) : ''}`));
    const rrows = Rl.rows.filter(rowOK).sort((a, b) => String(a.likely_ship || '9').localeCompare(String(b.likely_ship || '9'))).map(r => `<tr><td>${pbSo(r)}</td><td class="num">${pbMoney(r.amount)}</td><td class="num">${pbPct(r.com_pct, flag)}</td><td>${r.likely_ship ? fmtd(r.likely_ship) : badge('No date', 'warn')}</td><td>${esc(r.hold_reason.replace('Hold for ', ''))}</td>
      <td class="num">${pbNum(r.release_points)}</td><td class="num">${pbNum(r.release_days, 2)}</td><td class="pb-notes">${esc(r.notes)}</td></tr>`);
    const hrows = H.rows.filter(rowOK).map(r => `<tr><td>${pbSo(r)}</td><td class="num">${pbMoney(r.amount)}</td><td class="num">${pbPct(r.com_pct, flag)}</td><td>${pbEsd(r)}</td><td class="num">${r.days_until == null ? '—' : r.days_until}</td><td class="num">${pbNum(r.points)}</td><td class="pb-notes">${esc(r.notes)}</td></tr>`);
    return `<div class="ex-kpis pb-kpis">${mcards.join('')}${stat('Release workload', pbNum(Rl.points) + ' <span class="small">pts</span>', `${pbNum(Rl.days, 2)} days at today's capacity (release weights)`)}</div>
      <div class="grid">
      ${tableCard('Expected releases', `Hold for release / confirmation. Set Hold Reason and Likely Ship Date on the sales order.${Rl.no_date ? ` ${Rl.no_date} without a likely ship date.` : ''}`, ['Sales order', '#$', '#Com %', 'Likely ship', 'Hold', '#Release pts', '#Days', 'Notes'], rrows)}
      <div class="ex-kpis pb-kpis s12" style="margin:0">${stat('Hold for ship', pbMoney(H.total_amount), pbN(H.rows.length, 'order'))}${stat('Through next month', pbMoney(H.through_next_month_amount), 'Ship date by end of next month')}${stat('Within a week', pbMoney(H.week_amount), 'Ship date in 7 days or less')}</div>
      ${tableCard('Hold for ship', 'Built or buildable; the customer asked us to hold it until the ship date.', ['Sales order', '#$', '#Com %', 'Ship date', '#Days away', '#Points', 'Notes'], hrows)}
      </div>`;
  };
  PB.prowc = X => {
    const P = X.prowc, flag = X.settings.commission_flag_pct;
    const sc = (n, o) => [stat(n + ' open', pbMoney(o.open_amount), pbN(o.open_count, 'order')), stat(n + ' completed this month', pbMoney(o.completed_amount), `${pbN(o.completed_count, 'order')}${X.money ? ' · com ' + pbPct(o.com_pct, flag) : ''}`)];
    const orows = P.rows.filter(rowOK).map(r => `<tr><td>${pbSo(r)}</td><td>${esc(r.prowc)}</td><td class="num">${pbMoney(r.amount)}</td><td class="num">${pbPct(r.com_pct, flag)}</td><td>${pbEsd(r)}</td><td>${badge(PB_ST[r.status][0], PB_ST[r.status][1])}</td><td class="pb-notes">${esc(r.notes)}</td></tr>`);
    const crows = P.completed.filter(rowOK).map(s => `<tr><td>${s.so ? link('sales-order', s.so, short(s.so)) : ''}<div class="m">${esc(s.customer || '')}</div></td><td>${esc(s.prowc)}</td><td class="num">${pbMoney(s.amount)}</td><td class="num">${pbPct(s.com_pct, flag)}</td><td>${fmtd(s.shipped)}</td><td>${link('delivery-note', s.delivery_note)}</td></tr>`);
    return `<div class="ex-kpis pb-kpis">${[...sc('Proforma', P.proforma), ...sc('Will call', P.will_call)].join('')}</div><div class="grid">
      ${tableCard('Open proforma and will-call orders', 'Set Proforma / Will Call on the sales order.', ['Sales order', 'Type', '#$', '#Com %', 'Ship date', 'Status', 'Notes'], orows)}
      ${tableCard('Completed this month', 'Shipped or picked up (delivery notes).', ['Sales order', 'Type', '#$', '#Com %', 'Completed', 'Delivery note'], crows)}</div>`;
  };
  PB.paint = X => {
    const P = X.paint;
    const rows = P.rows.filter(rowOK).map(r => {
      const jobs = r.paint || [];
      return `<tr><td>${pbSo(r)}</td><td class="num">${pbMoney(r.amount)}</td><td>${pbEsd(r)}</td><td>${[...new Set(jobs.map(j => j.po))].map(po => link('purchase-order', po)).join('<br>') || '<span class="calc">Marked by hand</span>'}</td>
        <td>${jobs[0] && jobs[0].sent ? fmtd(jobs[0].sent) : '—'}</td><td>${jobs.length ? fmtd(jobs.map(j => j.due_back).filter(Boolean).sort().pop()) : '—'}</td>
        <td>${jobs.slice(0, 4).map(j => `${esc(j.item_name || j.item)} <span class="calc">${pbNum(j.qty, 2)}</span>`).join('<br>')}</td><td class="pb-notes">${esc(r.notes)}</td></tr>`;
    });
    return `<div class="ex-kpis pb-kpis">${stat('At paint', pbMoney(P.total_amount), pbN(P.rows.length, 'order'))}${stat('Due back this month', pbMoney(P.month_amount), pbN(P.month_count, 'order'))}</div>
      ${P.supplier_group ? '' : '<p class="small">Set the Paint / Finishing Supplier Group in Weights &amp; capacity to pick up paint purchase orders automatically. Until then only orders marked Paint by hand show here.</p>'}
      <div class="grid">${tableCard('Out for paint', 'Open purchase orders to the paint supplier group, linked to the sales order.', ['Sales order', '#$', 'Ship date', 'PO', 'Sent', 'Due back', 'Items', 'Notes'], rows)}</div>`;
  };
  PB.board = X => {
    const flag = X.settings.commission_flag_pct, p = X.pipeline, c = X.capacity, g = X.goal, sh = X.shipped, d = X.due;
    const pipe = [['pend_prod', 'Pend-Prod'], ['in_prod', 'In-Prod'], ['pend_ship', 'Pend-Ship'], ['wfp', 'Waiting for parts'], ['paint', 'Paint'], ['held', 'Held']]
      .map(([k, n]) => stat(n, X.money ? money(p[k].amount) : p[k].count, `${pbN(p[k].count, 'order')} · ${pbNum(p[k].points)} pts${X.money ? ' · avg com ' + pbPct(p[k].com_pct, flag) : ''}`));
    const nextLbl = new Date(d.next_day.date + 'T12:00').getDay() === 1 ? 'Due Monday' : 'Due tomorrow';
    const dueCards = [['Past due', d.past_due, 'bad'], ['Due today', d.today, 'warn'], [nextLbl, d.next_day, ''], ['Due this week', d.this_week, '']]
      .map(([n, v, k]) => stat(n, v.count, X.money ? money(v.amount) : '', v.count ? k : ''));
    const ship = [
      stat('Shipped today', X.money ? money(sh.today.amount) : sh.today.count, `${pbN(sh.today.count, 'shipment')}${X.money ? ' · com ' + pbPct(sh.today.com_pct, flag) : ''}`),
      stat('Shipped this month', X.money ? money(sh.mtd.amount) : sh.mtd.count, `${pbN(sh.mtd.count, 'shipment')}${X.money ? ' · com ' + pbPct(sh.mtd.com_pct, flag) : ''}`),
      stat('Available to ship', X.money ? money(g.available_to_ship) : '—', 'Open orders slated this month (not held)'),
      g.month_goal ? stat('Gap to goal', money(g.gap), `Goal ${money(g.month_goal)} · need ${money(g.needed_per_day)}/day over ${g.shipping_days_left} days`, g.gap > 0 ? 'bad' : 'good')
        : stat('Shipping days left', g.shipping_days_left, X.money ? 'Set a monthly goal in Production Settings' : ''),
      stat('On-time this month', sh.on_time_pct == null ? '—' : Math.round(sh.on_time_pct * 100) + '%', 'Shipped by the estimated ship date, or not warehouse fault', sh.on_time_pct != null && sh.on_time_pct < 0.95 ? 'bad' : ''),
    ];
    const capBody = `<div class="pb-cap">
      <div><div class="small">Workload</div><div class="pb-big">${pbNum(c.workload)} <span class="small">pts</span></div><div class="small">${pbNum(c.whse_points)} in-house (${pbNum(c.in_prod_points)} in production) + ${pbNum(c.wfp_month_points)} waiting for parts due this month</div></div>
      <div><div class="small">Capacity per day</div><div class="pb-big">${pbNum(c.capacity_per_day)}</div><div class="small">${pbNum(X.settings.points_per_person_day)} pts × ${pbNum(X.settings.headcount, 2)} people · ${pbNum(c.left_today)} left today</div></div>
      <div><div class="small">Days to complete</div><div class="pb-big">${pbNum(c.days_to_complete, 2)}</div></div>
      <div><div class="small">Date clear</div><div class="pb-big">${c.date_clear ? fmtd(c.date_clear) : 'Over ' + c.burndown.length + ' workdays'}</div></div></div>`;
    const tabs = [['all', 'All'], ['1', 'Pend-Prod'], ['2', 'In-Prod'], ['3', 'Pend-Ship'], ['7', 'Paint'], ['5', 'Held']]
      .map(([k, n]) => `<button data-pbf="${k}" class="${PB.filter === k ? 'on' : ''}">${n}</button>`).join('');
    const sorts = `<select id="pbsort">${[['esd', 'Ship date'], ['worth', '$ per point'], ['points', 'Points']].map(([k, n]) => `<option value="${k}" ${PB.sort === k ? 'selected' : ''}>Sort: ${n}</option>`).join('')}</select>`;
    const qHead = ['Sales order', '#$', '#Com %', 'Ship date', 'Status', ...PB_RUNS.map(([, n]) => '#' + n), '#Points', '#Hrs', '#$ / pt', 'Notes', ...(X.can_adjust ? [''] : [])];
    const wfpRows = X.wfp.filter(rowOK).map(r => `<tr class="${r.going_to_miss ? 'pb-row-late' : ''}"><td>${link('sales-order', r.so, short(r.so))}<div class="m">${esc(r.customer || '')}</div></td><td class="num">${pbMoney(r.amount)}</td><td>${pbEsd(r)}</td>
      <td>${r.eta ? fmtd(r.eta) : badge('No PO', 'bad')}</td><td>${r.going_to_miss ? badge('Going to miss', 'bad') : badge('OK', 'good')}</td><td>${r.this_month ? 'Yes' : 'No'}</td>
      <td class="num">${pbNum(r.points)}</td><td>${r.short_items.slice(0, 4).map(s => `${link('item', s.item)} <span class="calc">${pbNum(s.qty, 2)}${r.no_po_items.includes(s.item) ? ', no PO' : ''}</span>`).join('<br>')}${r.short_items.length > 4 ? `<div class="calc">+${r.short_items.length - 4} more</div>` : ''}</td><td class="pb-notes">${esc(r.notes)}</td></tr>`);
    const shipRows = sh.rows.filter(rowOK).map(s => `<tr><td>${link('delivery-note', s.delivery_note)}</td><td>${s.so ? link('sales-order', s.so, short(s.so)) : ''}<div class="m">${esc(s.customer || '')}</div></td><td class="num">${pbMoney(s.amount)}</td><td class="num">${pbPct(s.com_pct, flag)}</td>
      <td>${fmtd(s.esd)}</td><td>${fmtd(s.shipped)}</td><td>${s.on_time ? badge('On time', 'good') : s.not_warehouse_fault ? badge('Late, not warehouse', 'warn') : badge('Late', 'bad')}</td><td class="pb-notes">${esc(s.late_reason || '')}</td></tr>`);
    const weekly = hbars(sh.weekly.map(w => ({ label: 'Week of ' + fmtd(w.week_of), value: w.on_time_pct == null ? 0 : w.on_time_pct * 100, color: w.on_time_pct != null && w.on_time_pct < 0.95 ? '#eb6834' : '#12b76a', title: pbN(w.shipments, 'shipment') })), { max: 100, fmt: v => Math.round(v) + '%', lw: '130px' });
    PB.after = () => {
      const b = X.capacity.burndown;
      vbars($('#pbburn'), b.map(r => fmtd(r.date)), [{ name: 'Points left', color: '#2a78d6', values: b.map(r => r.remaining) }], { target: X.capacity.capacity_per_day, targetLabel: '1 day of capacity', fmt: v => Math.round(v), h: 220 });
    };
    return `<div class="ex-kpis pb-kpis">${pipe.join('')}</div>
      <div class="ex-kpis pb-kpis">${ship.join('')}</div>
      <div class="ex-kpis pb-kpis">${dueCards.join('')}</div>
      <div class="grid">
        ${card('Capacity', 'Pend-Prod + In-Prod points, plus waiting-for-parts orders whose parts arrive this month', capBody, 's12')}
        ${card('Burn-down', 'Points left at the end of each workday (holidays skipped). The dashed line is one day of capacity.', '<div class="chart" id="pbburn"></div>', 's12')}
        <div class="card flush s12"><div class="card-h"><div><h2>Order queue</h2><div class="sub">Open sales orders by status. Points = runs by conductor count + wet, FMC, assembly and loose adders. * = no ship date set, delivery date shown.</div></div>
          <div class="toolbar"><div class="seg">${tabs}</div>${sorts}</div></div>
          <div class="tw"><table class="pb-q"><thead><tr>${qHead.map(h => `<th class="${h.startsWith('#') ? 'num' : ''}">${h.replace(/^#/, '')}</th>`).join('')}</tr></thead><tbody>${PB.queueRows().join('') || `<tr><td colspan="${qHead.length}" class="empty">Nothing here right now</td></tr>`}</tbody></table></div></div>
        ${tableCard('Waiting for parts', 'Material is handed to orders in ship-date order; ETA is when open purchase orders cover what is still short.', ['Sales order', '#$', 'Ship date', 'ETA', 'Going to miss?', 'This month?', '#Points', 'Short items', 'Notes'], wfpRows)}
        ${tableCard('Shipped this month', 'Delivery notes. On time = shipped on or before the estimated ship date.', ['Delivery note', 'Sales order', '#$', '#Com %', 'Ship date', 'Shipped', 'On time?', 'Why late'], shipRows, '', 's8')}
        ${card('On-time by week', '', weekly, 's4')}
      </div>`;
  };
  async function pbFetch(manual) {
    if (PB.busy) return; PB.busy = true; PB.err = null;
    try { PB.data = await call(PB_API, {}); PB.at = Date.now(); if (manual) toast('Production board refreshed'); }
    catch (e) { PB.err = e.message; }
    PB.busy = false;
    if (S.view === 'mfg') { const r = $('#pbroot'); if (r) { keepPlace(r, () => { r.innerHTML = PB.body(); }); PB.bind(); } }
  }
  PB.bind = () => {
    root.querySelectorAll('[data-pbf]').forEach(b => b.onclick = () => { PB.filter = b.dataset.pbf; $('#pbroot').innerHTML = PB.body(); PB.bind(); });
    pbTabBind();
    root.querySelectorAll('[data-pbadj]').forEach(b => b.onclick = () => pbAdjust(b.dataset.pbadj));
    const s = $('#pbsort'); if (s) s.onchange = () => { PB.sort = s.value; $('#pbroot').innerHTML = PB.body(); PB.bind(); };
    if (PB.data && PB.after) { PB.after(); }
    if (PB.tab === 'flow') FL.mount(); else flCfg();
    if (PB.tab === 'labels') LB.bind(); if (PB.tab === 'reels') RL.mount();
    lbPeek();   // cheap: learns the Labels / Reel count flags and the queued count for the badge
  };
  PB.mount = () => {
    const r = $('#pbrefresh'); if (r) r.onclick = () => { if (PB.tab === 'flow') { FL.at = 0; flFetch(true); pbFetch(); } else if (PB.tab === 'labels') lbFetch(true); else if (PB.tab === 'reels') rlFetch(true); else pbFetch(true); };
    PB.bind();
    if (!PB.busy && (!PB.data || Date.now() - PB.at > 120000)) pbFetch();
  };
