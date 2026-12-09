  /* ---------------- My Desk (v11, phase 4): every person's home page ----------------
     Data: command_center.my_desk.get (their to-dos, assigned tickets and requests, and the lanes their
     roles own), with their Done / Snooze / Waiting marks applied on the server. */
  const MD_API = 'illumenate_lighting.command_center.my_desk.';
  const MD = { data: null, err: null, busy: false, at: 0, filter: 'all', pending: {}, sel: new Set() };
  const MD_AREA_ICON = { 'To-dos': 'work', Tickets: 'inbox', Sales: 'orders', Design: 'design', Purchasing: 'purch', Manufacturing: 'mfg', Accounts: 'finance' };
  SIDE_EXTRA.push([0, 0, ['desk', 'My Desk', 'desk'], true]);
  async function mdFetch(refresh) {
    if (MD.busy) return; MD.busy = true; if (refresh) MD.err = null;
    try { MD.data = await call(MD_API + 'get', { refresh: refresh ? 1 : 0 }); MD.err = null; MD.at = Date.now(); }
    catch (e) { MD.err = e.message; }
    finally { MD.busy = false; }
    mdRedraw();
  }
  function mdRedraw() {
    const r = $('#mdroot'); if (!r || S.view !== 'desk') return;
    keepPlace(r, () => { r.innerHTML = MD.body(); }); MD.bind();
    SIDE_COUNT.desk = MD.data ? [MD.data.brief.late || null, MD.data.brief.late ? 'bad' : null] : SIDE_COUNT.desk;
    if (SHELL && D) shellNav(S.view, CUR_M || M());
  }
  const mdHello = () => { const h = +new Date().toLocaleString('en-US', { hour: 'numeric', hour12: false, timeZone: 'America/Los_Angeles' }); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; };
  const mdFlag = f => f === 'late' ? badge('Late', 'bad') : f === 'today' ? badge('Today', 'warn') : f === 'follow up' ? badge('Follow up', 'info') : '';
  MD.brief = X => {
    if (BOOT.brief === false) return '';
    const b = X.brief || {}, bits = [];
    bits.push(`<span class="md-b ${b.late ? 'bad' : ''}"><b>${b.late || 0}</b> late</span>`);
    bits.push(`<span class="md-b ${b.today ? 'warn' : ''}"><b>${b.today || 0}</b> due today</span>`);
    if (b.follow_up) bits.push(`<span class="md-b info"><b>${b.follow_up}</b> to follow up</span>`);
    if (b.tickets) bits.push(`<span class="md-b"><b>${b.tickets}</b> ticket${b.tickets === 1 ? '' : 's'}</span>`);
    bits.push(`<span class="md-b"><b>${b.open || 0}</b> on your list</span>`);
    if (b.shipped) bits.push(`<span class="md-b good">Shipped ${fmtd(b.shipped.date)}: <b>${money(b.shipped.amount)}</b> · ${b.shipped.count} delivery note${b.shipped.count === 1 ? '' : 's'}</span>`);
    const lead = b.late ? `Start with the ${b.late} late item${b.late === 1 ? '' : 's'}.` : b.today ? `${b.today} thing${b.today === 1 ? '' : 's'} due today.` : 'Nothing late. A good day to get ahead.';
    return `<div class="card md-brief"><div class="md-brief-h"><div><div class="small">Daily brief · ${esc(new Date(X.today + 'T12:00').toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' }))}</div>
      <h2>${mdHello()}${X.first_name ? ', ' + esc(X.first_name) : ''}</h2><p>${esc(lead)}</p></div></div><div class="md-bits">${bits.join('')}</div></div>`;
  };
  MD.row = it => {
    const pend = MD.pending[it.id];
    const meta = [it.dt === 'ToDo' ? (it.ref ? `<a href="${esc(it.ref.url)}" data-mdopen="${esc(it.ref.dt)}|${esc(it.ref.name)}">${esc(it.ref.dt)} ${esc(it.ref.name)}</a>` : '') : esc(it.dt),
      it.party ? esc(it.party) : '', it.date ? fmtd(it.date) : '', it.amount != null ? money(it.amount) : '', it.why ? `<span class="calc">${esc(it.why)}</span>` : ''].filter(Boolean).join('<span class="kd-sep"> · </span>');
    const open = it.dt === 'ToDo' ? `<a href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.title)}</a>` : `<a href="${esc(it.url)}" data-mdopen="${esc(it.dt)}|${esc(it.name)}">${esc(it.title)}</a>`;
    return `<li class="md-item ${pend ? 'md-pend' : ''} ${MD.sel.has(it.id) ? 'md-on' : ''}" data-mdid="${esc(it.id)}"><input type="checkbox" class="md-sel no-print" data-mdsel="${esc(it.id)}" ${MD.sel.has(it.id) ? 'checked' : ''} aria-label="Select ${esc(it.title)}"><div class="md-b1">${open} ${mdFlag(it.flag)}${it.priority === 'High' ? ' ' + badge('High', 'warn') : ''}${it.waiting_on ? ` <span class="calc">was waiting on ${esc(it.waiting_on)}</span>` : ''}<div class="md-meta">${meta}</div></div>
      <div class="md-acts no-print">${pend ? `<button type="button" class="cc-btn soft" data-mdundo="${esc(it.id)}">Undo</button>` : `<button type="button" class="cc-btn soft md-done" data-mddone="${esc(it.id)}" title="${it.dt === 'ToDo' ? 'Close the to-do' : 'Hide until the record changes'}">✓ Done</button>
      <details class="ql-menu md-snooze"><summary class="cc-btn soft" title="Snooze">Later ▾</summary><div class="ql-pop"><button type="button" data-mdsnooze="1">Tomorrow</button><button type="button" data-mdsnooze="week">Next Monday</button><button type="button" data-mdsnooze="7">In a week</button><button type="button" data-mdwait>Waiting on someone…</button></div></details>`}</div></li>`;
  };
  MD.body = () => {
    const X = MD.data;
    if (!X) return MD.err ? `<div class="err">Couldn't load your desk: ${esc(MD.err)} <button type="button" class="cc-btn soft" data-mdretry>Try again</button></div>` : '<div class="cc-loading"><span class="cc-spin"></span>Loading your desk…</div>';
    const items = X.items.filter(rowOK), f = MD.filter;
    const shown = items.filter(i => f === 'all' || (f === 'late' ? i.flag === 'late' : f === 'today' ? i.flag === 'today' || i.flag === 'follow up' : i.area === f));
    const chip = (k, n, c) => `<button data-mdf="${esc(k)}" class="${f === k ? 'on' : ''}">${esc(n)}${c != null ? ` <span class="calc">${c}</span>` : ''}</button>`;
    const filters = `<div class="seg md-filter no-print">${chip('all', 'All', items.length)}${chip('late', 'Late', items.filter(i => i.flag === 'late').length)}${chip('today', 'Today', items.filter(i => i.flag === 'today' || i.flag === 'follow up').length)}${X.areas.map(a => chip(a, a, items.filter(i => i.area === a).length)).join('')}</div>`;
    const groups = X.areas.map(a => [a, shown.filter(i => i.area === a)]).filter(([, l]) => l.length);
    const list = groups.length ? groups.map(([a, l]) => `<section class="card flush md-group"><div class="card-h"><div><h3>${icon(MD_AREA_ICON[a] || 'more')} ${esc(a)}</h3></div><span class="kd-group-n">${l.length}</span></div><ul class="md-items">${l.map(MD.row).join('')}</ul></section>`).join('')
      : `<div class="card"><div class="empty">${f === 'all' ? 'Your list is clear. New to-dos, assignments and anything your roles own will show up here.' : 'Nothing here with this filter.'}</div></div>`;
    const waiting = X.waiting.length ? `<ul class="md-items">${X.waiting.map(w => `<li class="md-item"><div class="md-b1"><a href="${esc(w.url)}" data-mdopen="${esc(w.dt)}|${esc(w.name)}">${esc(w.title)}</a><div class="md-meta">${w.waiting_on ? 'On ' + esc(w.waiting_on) + ' · ' : ''}follow up ${fmtd(w.follow_up)}${w.note ? ' · ' + esc(w.note) : ''}</div></div><div class="md-acts"><button type="button" class="cc-btn soft" data-mdclear="${esc(w.id)}">Back to list</button></div></li>`).join('')}</ul>`
      : '<div class="empty">Nothing waiting. Use Later ▾ → Waiting on someone… on any row.</div>';
    MD.sel.forEach(id => { if (!items.some(i => i.id === id)) MD.sel.delete(id); });
    const n = MD.sel.size, bulk = n ? `<div class="md-bulk no-print" role="toolbar" aria-label="Selected rows"><b>${n} selected</b><button type="button" class="cc-btn soft" data-mdbulk="done">✓ Done</button><button type="button" class="cc-btn soft" data-mdbulk="1">Tomorrow</button><button type="button" class="cc-btn soft" data-mdbulk="week">Next Monday</button><button type="button" class="cc-btn soft" data-mdbulk="7">In a week</button><button type="button" class="cc-btn soft" data-mdbulk="wait">Waiting on…</button><button type="button" class="cc-btn soft" data-mdbulk="none">Clear</button></div>`
      : `<div class="md-bulk md-bulk-hint no-print"><button type="button" class="cc-btn soft" data-mdbulk="all">Select all ${shown.length}</button><span class="small">Tick rows to mark several at once</span></div>`;
    return MD.brief(X) + `<form class="md-add no-print" id="mdadd" autocomplete="off"><input type="text" id="mdaddt" maxlength="280" placeholder="Add a to-do: “Call Acme re SO-68552 tomorrow #sales”" aria-label="Add a to-do"><button class="cc-btn primary" type="submit">Add</button></form>` +
      filters + `<div class="grid md-grid"><div class="s8 md-col">${shown.length ? bulk : ''}${list}</div><div class="s4 md-col">
        <section class="card flush"><div class="card-h"><div><h3>Waiting on others</h3><p class="small">Back on your list on the follow-up date</p></div><span class="kd-group-n">${X.waiting.length}</span></div>${waiting}</section>
        <section class="card md-tips no-print"><h3>Shortcuts</h3><div class="kk"><span><kbd>j</kbd> <kbd>k</kbd></span><span>Move through rows</span></div><div class="kk"><span><kbd>Enter</kbd></span><span>Open the row</span></div><div class="kk"><span><kbd>g</kbd> <kbd>d</kbd></span><span>Back to My Desk</span></div><div class="kk"><span><kbd>?</kbd></span><span>All shortcuts</span></div>
        <p class="small">Updated ${X.built_at ? esc(String(X.built_at).slice(11, 16)) : ''}${X.cached ? ' (cached)' : ''} · <a href="#desk" data-mdrefresh>Refresh</a></p></section></div></div>`;
  };
  const mdSet = (id, state, extra) => call(MD_API + 'set_state', Object.assign({ item_id: id, state }, extra || {}));
  const nextMonday = () => { const t = new Date(TODAY + 'T12:00'); t.setDate(t.getDate() + ((8 - t.getDay()) % 7 || 7)); return t.toISOString().slice(0, 10); };
  function mdDone(id) {
    const it = MD.data.items.find(i => i.id === id); if (!it) return;
    MD.pending[id] = setTimeout(async () => {
      delete MD.pending[id];
      try { await mdSet(id, 'done', { modified: it.modified }); MD.data.items = MD.data.items.filter(i => i.id !== id); toast(it.dt === 'ToDo' ? 'To-do closed in ERPNext' : 'Done: it comes back if the record changes'); }
      catch (e) { toast('Could not mark done: ' + esc(e.message)); }
      mdRedraw();
    }, 5000);
    mdRedraw();
  }
  function mdUndo(id) { clearTimeout(MD.pending[id]); delete MD.pending[id]; mdRedraw(); }
  async function mdSnooze(id, until) {
    try { const r = await mdSet(id, 'snooze', { until }); MD.data.items = MD.data.items.filter(i => i.id !== id); toast(`Snoozed until ${fmtd(r.until)}`); mdRedraw(); }
    catch (e) { toast('Could not snooze: ' + esc(e.message)); }
  }
  function mdWait(id) {
    const it = MD.data.items.find(i => i.id === id); if (!it) return;
    sheet('Waiting on someone', esc(it.title), `<label class="cc-field"><span>Waiting on</span><input type="text" name="on" maxlength="140" placeholder="Who or what: a vendor, a dealer, Jay…"></label>
      <div class="cc-row2"><label class="cc-field"><span>Follow up on</span><input type="date" name="until" value="${addDays(TODAY, 3)}"></label></div>
      <label class="cc-field"><span>Note</span><textarea name="note" rows="2" maxlength="1000"></textarea></label>`, async el => {
      const v = n => el.querySelector(`[name="${n}"]`).value;
      await mdSet(id, 'wait', { waiting_on: v('on'), until: v('until'), note: v('note') });
      MD.at = 0; mdFetch(true);
    }, 'Move to Waiting');
  }
  // bulk bar: one call to my_desk.bulk; rows that fail stay on the list and are named in the toast
  async function mdBulk(k) {
    const X = MD.data; if (!X) return;
    if (k === 'none') { MD.sel.clear(); return mdRedraw(); }
    if (k === 'all') { const f = MD.filter; X.items.filter(rowOK).filter(i => f === 'all' || (f === 'late' ? i.flag === 'late' : f === 'today' ? i.flag === 'today' || i.flag === 'follow up' : i.area === f)).forEach(i => MD.sel.add(i.id)); return mdRedraw(); }
    const ids = [...MD.sel];
    const run = async extra => {
      const res = await call(MD_API + 'bulk', Object.assign({ item_ids: ids }, extra));
      const ok = new Set(res.done || []); X.items = X.items.filter(i => !ok.has(i.id)); MD.sel.clear();
      (res.failed || []).forEach(f => MD.sel.add(f.id));
      toast(`${ok.size} updated${res.failed && res.failed.length ? ` · ${res.failed.length} could not be: ${esc(res.failed.map(f => f.id.split(':')[1] + ' (' + f.error + ')').join(', '))}` : ''}`);
      if (extra.state === 'wait') { MD.at = 0; mdFetch(true); } else mdRedraw();
    };
    if (k === 'wait') {
      return sheet('Waiting on someone', `${ids.length} rows`, `<label class="cc-field"><span>Waiting on</span><input type="text" name="on" maxlength="140" placeholder="Who or what: a vendor, a dealer, Jay…"></label>
        <div class="cc-row2"><label class="cc-field"><span>Follow up on</span><input type="date" name="until" value="${addDays(TODAY, 3)}"></label></div>`, async el => {
        const v = n => el.querySelector(`[name="${n}"]`).value;
        await run({ state: 'wait', until: v('until'), waiting_on: v('on') });
      }, 'Move to Waiting');
    }
    const bar = $('#mdroot .md-bulk'); if (bar) bar.querySelectorAll('button').forEach(b => { b.disabled = true; });
    try { await run(k === 'done' ? { state: 'done' } : { state: 'snooze', until: k === 'week' ? nextMonday() : addDays(TODAY, +k) }); }
    catch (e) { toast('Could not update: ' + esc(e.message)); mdRedraw(); }
  }
  MD.bind = () => {
    const r = $('#mdroot'); if (!r) return;
    r.querySelectorAll('[data-mdsel]').forEach(c => c.onchange = () => { if (c.checked) MD.sel.add(c.dataset.mdsel); else MD.sel.delete(c.dataset.mdsel); mdRedraw(); });
    r.querySelectorAll('[data-mdbulk]').forEach(b => b.onclick = () => mdBulk(b.dataset.mdbulk));
    r.querySelectorAll('[data-mdf]').forEach(b => b.onclick = () => { MD.filter = b.dataset.mdf; mdRedraw(); });
    r.querySelectorAll('[data-mddone]').forEach(b => b.onclick = () => mdDone(b.dataset.mddone));
    r.querySelectorAll('[data-mdundo]').forEach(b => b.onclick = () => mdUndo(b.dataset.mdundo));
    r.querySelectorAll('[data-mdsnooze]').forEach(b => b.onclick = () => { const id = b.closest('[data-mdid]').dataset.mdid, v = b.dataset.mdsnooze; mdSnooze(id, v === 'week' ? nextMonday() : addDays(TODAY, +v)); });
    r.querySelectorAll('[data-mdwait]').forEach(b => b.onclick = () => { b.closest('details').open = false; mdWait(b.closest('[data-mdid]').dataset.mdid); });
    r.querySelectorAll('[data-mdclear]').forEach(b => b.onclick = async () => { b.disabled = true; try { await mdSet(b.dataset.mdclear, 'clear'); mdFetch(true); } catch (e) { toast('Could not move it back: ' + esc(e.message)); b.disabled = false; } });
    r.querySelectorAll('[data-mdopen]').forEach(a => a.onclick = e => { if (e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); const [dt, name] = a.dataset.mdopen.split('|'); plDetail(dt, name); });
    r.querySelectorAll('[data-mdretry],[data-mdrefresh]').forEach(b => b.onclick = e => { e.preventDefault(); mdFetch(true); });
    const form = $('#mdadd'); if (form) form.onsubmit = async e => {
      e.preventDefault(); const inp = $('#mdaddt'), text = inp.value.trim(); if (!text) return;
      inp.disabled = true;
      try { const res = await call(MD_API + 'quick_add', { text }); inp.value = ''; toast(`To-do added${res.date ? ' for ' + fmtd(res.date) : ''}${res.ref ? ' · linked to ' + esc(res.ref[1]) : ''}`); await mdFetch(true); }
      catch (err) { toast('Could not add: ' + esc(err.message)); }
      finally { inp.disabled = false; const i2 = $('#mdaddt'); if (i2) i2.focus(); }
    };
  };
  V.desk = () => header(`My Desk`, 'Everything on your plate: your to-dos, what is assigned to you, and the work your roles own. Done hides a record until it changes; Later snoozes it.',
    `<button class="cc-btn soft" data-mdrefresh>Refresh</button>`) + `<div id="mdroot">${MD.body()}</div>`;
  MD.mount = () => { MD.bind(); const r = $('#ccmain [data-mdrefresh]'); if (r) r.onclick = () => mdFetch(true); if (!MD.data || Date.now() - MD.at > 120000) mdFetch(false); };
  setInterval(() => { if (S.view === 'desk' && !document.hidden && !Object.keys(MD.pending).length) mdFetch(false); }, 3 * 60 * 1000);
