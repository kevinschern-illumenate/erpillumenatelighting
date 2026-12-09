  /* ---------------- v11 phase 6: inline edit, waiting-on tracker, warehouse TV ----------------
     Inline edit: click a dotted value (ship dates, hold reason, floor notes) to change it in place.
     Saves through the gateway's `save` action, which only lets submitted orders change the fields
     ERPNext marks "allow on submit" (AFTER_SUBMIT in cc_gateway.py), and writes the audit comment.
     Waiting on (#waiting): every "Waiting on someone" mark, oldest follow-up first; System Managers
     can switch to the whole team. TV (#tv/mfg, #tv/exec): full screen, large type, rotating panels,
     dollar figures only when ilL-Command-Center-Settings → Show dollar figures on TV is on. */
  const ieCan = () => LOGGED && (plCanEdit() || (ROLES.size > 0 && hasRole('Command Center Editor')) || !!(PB.data && PB.data.can_adjust));
  const IE_AFTER = [];   // (dt, name, field, value) => void, run after a save
  // a value that can be edited in place; `shown` is the HTML for the read-only view
  function ie(dt, name, field, value, shown, type = 'text', label = '') {
    if (!ieCan()) return shown;
    return `<span class="ie" tabindex="0" role="button" title="Click to change${label ? ' ' + esc(label) : ''}" data-ie="${esc(dt)}|${esc(name)}|${esc(field)}|${esc(type)}" data-iev="${esc(value == null ? '' : value)}">${shown}<svg class="ie-pen" viewBox="0 0 20 20" width="12" height="12" aria-hidden="true"><path d="M4 16l3-1 9-9-2-2-9 9z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg></span>`;
  }
  function ieStart(span) {
    if (span.querySelector('input,textarea')) return;
    const [dt, name, field, type] = span.dataset.ie.split('|'), old = span.dataset.iev, before = span.innerHTML;
    const box = type === 'long' ? document.createElement('textarea') : document.createElement('input');
    if (type === 'date') box.type = 'date'; else if (type !== 'long') box.type = 'text';
    if (type === 'long') box.rows = 2; box.value = old; box.className = 'ie-in'; box.setAttribute('aria-label', field.replace(/^ill_/, '').replace(/_/g, ' '));
    span.innerHTML = ''; span.appendChild(box); span.classList.add('on'); box.focus();
    let done = false;
    const stop = () => { done = true; span.classList.remove('on'); };
    const cancel = () => { if (done) return; stop(); span.innerHTML = before; };
    const save = async () => {
      if (done) return; const v = box.value.trim();
      if (v === old) return cancel();
      stop(); span.classList.add('busy'); span.textContent = v || '—';
      try {
        await gw('save', { dt, name, values: { [field]: v || null } });
        span.dataset.iev = v; toast(`Saved ${esc(short(name))}`);
        IE_AFTER.forEach(f => { try { f(dt, name, field, v); } catch (e) { } });
      } catch (e) { span.innerHTML = before; toast('Could not save: ' + esc(e.message)); }
      finally { span.classList.remove('busy'); }
    };
    box.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancel(); }
      else if (e.key === 'Enter' && (type !== 'long' || e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
    });
    box.addEventListener('blur', () => { setTimeout(() => { if (!done) save(); }, 0); });
    box.addEventListener('click', e => e.stopPropagation());
  }
  root.addEventListener('click', e => { const s = e.target.closest && e.target.closest('.ie[data-ie]'); if (s && !e.target.closest('a')) { e.preventDefault(); ieStart(s); } });
  root.addEventListener('keydown', e => { const s = e.target.closest && e.target.closest('.ie[data-ie]'); if (s && e.target === s && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); ieStart(s); } });
  // the production board and Order 360 keep their copies in step
  IE_AFTER.push((dt, name, field, v) => {
    if (dt !== 'Sales Order') return;
    if (PB.data) (PB.data.queue || []).concat(PB.data.wfp || []).forEach(r => { if (r.so !== name) return; if (field === 'ill_estimated_ship_date' && v) { r.esd = v; r.esd_is_ship_date = true; } if (field === 'ill_floor_notes') r.notes = v; });
    const c = O3.cache[name]; if (c && c.data && c.data.order) c.data.order[field] = v;
  });
  // the editable order fields under Order 360 (only the ones this site has come back from order_360)
  const O3_EDIT = [['ill_estimated_ship_date', 'Estimated ship', 'date'], ['ill_likely_ship_date', 'Likely ship', 'date'], ['ill_hold_reason', 'Hold reason', 'text'], ['ill_floor_notes', 'Floor notes', 'long']];
  function o3Edits(o) {
    const have = O3_EDIT.filter(([f]) => f in o); if (!have.length) return '';
    return `<div class="o3-edit">${have.map(([f, n, t]) => `<div class="o3-f"><span class="small">${esc(n)}</span><div>${ie('Sales Order', o.name, f, o[f] || '', o[f] ? (t === 'date' ? esc(fmtd(o[f])) : esc(o[f])) : '<span class="calc">—</span>', t, n)}</div></div>`).join('')}</div>`;
  }

  /* waiting-on tracker */
  const WT = { data: null, err: null, busy: false, team: false, at: 0 };
  ICON.waiting = 'M6 3h8M6 17h8M7 3c0 4 6 4 6 7s-6 3-6 7M13 3c0 4-6 4-6 7s6 3 6 7';
  SIDE_EXTRA.push([0, 1, ['waiting', 'Waiting on', 'waiting'], false]);
  async function wtFetch() {
    if (WT.busy) return; WT.busy = true;
    try { WT.data = await call(MD_API + 'waiting', { team: WT.team ? 1 : 0 }); WT.err = null; WT.at = Date.now(); }
    catch (e) { WT.err = e.message; }
    finally { WT.busy = false; }
    const od = WT.data ? WT.data.items.filter(i => i.overdue && (!WT.team || i.user === USER)).length : 0;
    SIDE_COUNT.waiting = [od || null, od ? 'warn' : null];
    if (S.view === 'waiting') { const r = $('#wtroot'); if (r) { keepPlace(r, () => { r.innerHTML = WT.body(); }); WT.bind(); } if (SHELL && D) shellNav(S.view, CUR_M || M()); }
  }
  WT.body = () => {
    const X = WT.data;
    if (!X) return WT.err ? `<div class="err">Couldn't load: ${esc(WT.err)}</div>` : '<div class="cc-loading"><span class="cc-spin"></span>Loading…</div>';
    const rows = X.items.filter(rowOK);
    const seg = X.can_team ? `<div class="seg no-print" style="margin-bottom:14px"><button data-wtteam="0" class="${WT.team ? '' : 'on'}">Mine</button><button data-wtteam="1" class="${WT.team ? 'on' : ''}">Whole team</button></div>` : '';
    const body = rows.length ? `<table class="wt-t"><thead><tr><th>Follow up</th><th>What</th><th>Waiting on</th>${X.team ? '<th>Who</th>' : ''}<th>Since</th><th></th></tr></thead><tbody>${rows.map(r => `<tr class="${r.overdue ? 'wt-due' : ''}">
        <td>${r.overdue ? badge(r.follow_up < X.today ? 'Overdue · ' + fmtd(r.follow_up) : 'Today', 'bad') : fmtd(r.follow_up)}</td>
        <td><a target="_blank" rel="noopener" href="${esc(r.url)}">${esc(r.title)}</a>${r.note ? `<div class="m">${esc(r.note)}</div>` : ''}</td><td>${esc(r.waiting_on || '—')}</td>${X.team ? `<td>${avatar(r.user)} <span class="small">${esc(SHORT[r.user] || r.user)}</span></td>` : ''}
        <td class="small">${fmtd(r.since)}</td><td class="num no-print">${r.user === USER ? `<button type="button" class="cc-btn soft" data-wtback="${esc(r.id)}">Back to my list</button>` : ''}</td></tr>`).join('')}</tbody></table>`
      : `<div class="empty">${X.team ? 'Nobody is waiting on anything.' : 'Nothing waiting. On My Desk, use Later ▾ → Waiting on someone… on any row.'}</div>`;
    return seg + `<div class="card flush">${body}</div>`;
  };
  WT.bind = () => {
    const r = $('#wtroot'); if (!r) return;
    r.querySelectorAll('[data-wtteam]').forEach(b => b.onclick = () => { WT.team = b.dataset.wtteam === '1'; WT.data = null; r.innerHTML = WT.body(); wtFetch(); });
    r.querySelectorAll('[data-wtback]').forEach(b => b.onclick = async () => { b.disabled = true; try { await call(MD_API + 'set_state', { item_id: b.dataset.wtback, state: 'clear' }); toast('Back on your list'); MD.at = 0; wtFetch(); } catch (e) { toast('Could not move it back: ' + esc(e.message)); b.disabled = false; } });
  };
  V.waiting = () => header('Waiting on', 'Everything you parked with "Waiting on someone". It comes back to My Desk on the follow-up date; overdue follow-ups are on top.', '') + `<div id="wtroot">${WT.body()}</div>`;
  WT.mount = () => { WT.bind(); if (!WT.data || Date.now() - WT.at > 60000) wtFetch(); };

  /* warehouse TV */
  const TV = { i: 0, timer: 0, data: null, at: 0, busy: false, kind: 'mfg' };
  const tvMoney = () => !!BOOT.tv_money && !!(TV.data && TV.data.money);
  const tvBig = (n, label, tone) => `<div class="tv-k ${tone || ''}"><div class="tv-n">${n}</div><div class="tv-l">${esc(label)}</div></div>`;
  function tvPanels() {
    const X = TV.data;
    if (TV.kind === 'exec') {
      const m = CUR_M || (D ? M() : null), out = [];
      if (m) { let sum = {}; try { sum = stageSum(m); } catch (e) { }
        out.push(['Pipeline', `<div class="tv-ks">${['design', 'quotes', 'orders', 'purch', 'mfg', 'ship'].filter(k => sum[k]).map(k => { let v = []; try { v = sum[k](); } catch (e) { } return tvBig(esc(v[0]), (STAGES.find(s => s.k === k) || {}).n || k, v[2]); }).join('')}</div>`]);
        out.push(['Service', `<div class="tv-ks">${tvBig(m.tOpen.length, 'open tickets', m.tOld.length ? 'warn' : 'good')}${tvBig(m.tOld.length, 'older than 2 days', m.tOld.length > 3 ? 'bad' : m.tOld.length ? 'warn' : 'good')}${tvBig(m.overdue.length, 'overdue tasks', m.overdue.length ? 'warn' : 'good')}</div>`]); }
      if (X && X.goal && tvMoney()) out.push(['Month goal', `<div class="tv-ks">${tvBig(money(X.goal.shipped_mtd), 'shipped this month', '')}${tvBig(money(X.goal.gap), 'to goal', X.goal.gap > 0 ? 'warn' : 'good')}${tvBig(money(X.goal.needed_per_day), 'needed per day', '')}</div>
        <div class="tv-bar"><span style="width:${Math.min(100, X.goal.month_goal ? X.goal.shipped_mtd / X.goal.month_goal * 100 : 0).toFixed(1)}%"></span></div>`]);
      return out;
    }
    if (!X) return [];
    const due = X.due || {}, cap = X.capacity || {}, sh = X.shipped || {};
    const late = r => r.esd && r.esd < X.today, q = (X.queue || []).slice().sort((a, b) => String(a.esd || '9').localeCompare(String(b.esd || '9')));
    const row = r => `<tr class="${late(r) ? 'tv-late' : ''}"><td class="tv-so">${esc(short(r.so))}</td><td>${esc(r.customer || '')}</td><td>${r.esd ? (late(r) ? 'LATE · ' : '') + esc(fmtd(r.esd)) : '—'}</td><td>${esc((PB_ST[r.status] || [r.status_label || ''])[0])}</td><td class="num">${pbNum(r.points)}</td></tr>`;
    return [
      ['Today on the floor', `<div class="tv-ks">${tvBig((due.past_due || {}).count || 0, 'past due', (due.past_due || {}).count ? 'bad' : 'good')}${tvBig((due.today || {}).count || 0, 'due today', (due.today || {}).count ? 'warn' : 'good')}${tvBig(pbNum(cap.left_today, 0), 'points left today', '')}${tvBig(pbNum(cap.days_to_complete, 1), 'days to clear the queue', cap.days_to_complete > 5 ? 'warn' : '')}${tvBig((sh.today || {}).count || 0, 'shipped today', 'good')}${tvBig(sh.on_time_pct == null ? '—' : Math.round(sh.on_time_pct * 100) + '%', 'on time this month', sh.on_time_pct < 0.9 ? 'warn' : 'good')}</div>
        ${tvMoney() ? `<div class="tv-money">Shipped today ${money((sh.today || {}).amount)} · month to date ${money((sh.mtd || {}).amount)}</div>` : ''}`],
      ['Build queue', `<table class="tv-t"><thead><tr><th>Order</th><th>Customer</th><th>Ship</th><th>Stage</th><th class="num">Points</th></tr></thead><tbody>${q.slice(0, 10).map(row).join('') || '<tr><td colspan="5">Queue is clear</td></tr>'}</tbody></table>${q.length > 10 ? `<div class="tv-more">+ ${q.length - 10} more</div>` : ''}`],
      ['Waiting for parts', (X.wfp || []).length ? `<table class="tv-t"><thead><tr><th>Order</th><th>Customer</th><th>Ship</th><th>Short</th></tr></thead><tbody>${X.wfp.slice(0, 10).map(r => `<tr class="${r.going_to_miss ? 'tv-late' : ''}"><td class="tv-so">${esc(short(r.so))}</td><td>${esc(r.customer || '')}</td><td>${esc(fmtd(r.esd))}</td><td>${(r.short_items || []).slice(0, 3).map(s => esc(s.item) + ' × ' + pbNum(s.qty, 2)).join(', ')}</td></tr>`).join('')}</tbody></table>` : '<div class="tv-clear">Nothing waiting for parts</div>'],
      ['Shipped', (sh.rows || []).length ? `<table class="tv-t"><thead><tr><th>Order</th><th>Customer</th><th>Shipped</th><th></th></tr></thead><tbody>${sh.rows.slice(0, 10).map(r => `<tr><td class="tv-so">${esc(short(r.so))}</td><td>${esc(r.customer || '')}</td><td>${esc(fmtd(r.shipped))}</td><td>${r.on_time ? '<span class="tv-ok">On time</span>' : '<span class="tv-bad">Late</span>'}</td></tr>`).join('')}</tbody></table>` : '<div class="tv-clear">Nothing shipped yet this month</div>'],
    ];
  }
  async function tvFetch() {
    if (TV.busy) return; TV.busy = true;
    try { TV.data = await call(PB_API, {}); PB.data = PB.data || TV.data; TV.at = Date.now(); TV.err = null; } catch (e) { TV.err = e.message; }
    TV.busy = false; tvDraw();
  }
  function tvDraw() {
    const el = $('#tvroot'); if (!el) return;
    const P = tvPanels();
    if (!P.length) { el.innerHTML = `<div class="tv-clear">${TV.err ? 'Could not load: ' + esc(TV.err) : 'Loading…'}</div>`; return; }
    TV.i = TV.i % P.length; const [title, body] = P[TV.i];
    el.innerHTML = `<div class="tv-h"><h1>${esc(title)}</h1><div class="tv-clock">${new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })}</div></div><div class="tv-b">${body}</div>
      <div class="tv-f"><span class="tv-dots">${P.map((_, i) => `<span class="${i === TV.i ? 'on' : ''}"></span>`).join('')}</span><span>${TV.at ? 'Updated ' + new Date(TV.at).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) : ''}</span>
      <span class="no-print"><button type="button" class="cc-btn ghost" data-tvfull>Full screen</button> <a class="cc-btn ghost" href="#${TV.kind === 'exec' ? 'exec' : 'mfg'}">Exit TV</a></span></div>`;
    const fb = el.querySelector('[data-tvfull]'); if (fb) fb.onclick = () => { const d = document.documentElement; if (d.requestFullscreen) d.requestFullscreen().catch(() => {}); };
  }
  V.tv = v => { TV.kind = v === 'tv/exec' ? 'exec' : 'mfg'; return `<div id="tvroot" class="tv-root"></div>`; };
  TV.mount = () => {
    clearInterval(TV.timer); tvDraw();
    if (!TV.data || Date.now() - TV.at > 60000) tvFetch();
    const secs = Math.max(5, +BOOT.tv_rotate || 20); let n = 0;
    TV.timer = setInterval(() => {
      if (!String(S.view).startsWith('tv/')) { clearInterval(TV.timer); return; }
      n += 1; TV.i += 1; tvDraw();
      if (n * secs >= 60) { n = 0; tvFetch(); }
    }, secs * 1000);
  };
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && String(S.view).startsWith('tv/') && !overlayOpen()) location.hash = S.view === 'tv/exec' ? 'exec' : 'mfg'; });
