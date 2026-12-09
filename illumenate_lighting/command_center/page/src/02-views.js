  /* ---------------- views ---------------- */
  const V = {};
  const drv = docs => { const wos = docs.filter(x => x.src === 'Work Order'), sos = docs.filter(x => x.src !== 'Work Order');
    return sos.map(x => link('sales-order', x.doc, short(x.doc)) + (x.draft ? ' <span class="calc">(draft)</span>' : '')).join('<br>') +
      (wos.length ? (sos.length ? '<br>' : '') + (wos.length === 1 ? link('work-order', wos[0].doc) : `<span title="${esc(wos.map(w => w.doc).join(', '))}">${link('work-order', wos[0].doc, wos.length + ' work orders')}</span>`) : ''); };
  // the older feed's shortage list: the Purchasing page before v8, and its fallback when the board can't load
  V.purchOld = (m, bare) => {
    const rows = D.purch.filter(rowOK), firm = rows.filter(r => r.short_firm > 0), maybe = rows.filter(r => r.short_firm <= 0);
    const byGroup = {}; firm.forEach(r => { byGroup[r.group || 'Other'] = (byGroup[r.group || 'Other'] || 0) + 1; });
    const tr = (r, q) => `<tr><td>${link('item', r.item)}<div class="m">${esc(r.group || '')}${r.lead_src !== 'item' && r.lead ? ` · lead time: ${esc(r.lead_src)}` : ''}</div></td>
      <td class="num"><b>${+q.toFixed(2)}</b><div class="m">${+r.on_hand.toFixed(1)} on hand · ${+r.on_order.toFixed(1)} on order</div></td>
      <td>${r.supplier ? link('supplier', r.supplier) : badge('No supplier', 'warn')}<div class="m">${r.lead ? r.lead + '-day lead' : 'No lead time'}</div></td>
      <td>${r.order_by ? (r.late ? badge('Late · ' + fmtd(r.order_by), 'bad') : fmtd(r.order_by)) : '—'}<div class="m">Needed ${fmtd(r.need_by)}</div></td>
      <td style="white-space:nowrap">${[r.draft_po && link('purchase-order', r.draft_po, 'PO ' + r.draft_po.split('-').pop()), r.mr && link('material-request', r.mr, 'MR ' + r.mr.replace(/^MAT-MR-\d{4}-/, ''))].filter(Boolean).join('<br>') || '<span class="calc">None</span>'}</td>
      <td style="white-space:nowrap">${drv(r.docs)}</td>
      <td class="num">${!r.draft_po && !r.mr && !r.manufactured ? (LOGGED ? `<button class="cc-btn soft" data-mr="${esc(r.item)}">Draft MR</button>` : `<a class="calc" href="/login?redirect-to=/command-center">Log in</a>`) : ''}</td></tr>`;
    const head = ['Item', '#Short', 'Supplier', 'Order by', 'Draft PO / MR', 'Driven by', ''];
    return (bare ? '' : header('Purchasing', 'What we need to order, worked back from each order\'s required date using lead times.')) + `
      <div class="callout"><div>ERPNext doesn't reflect the shop floor yet: work orders stay in Draft, and no item has a reorder level or default supplier. <b>Check this list with Ryan before ordering.</b> Where an item has no lead time, the category default is used (extrusions 10 days, tape/neon/sheet 35, power and controls 28). For power supplies, check the shelf for universal units first.</div></div>
      <div class="grid" style="margin-bottom:20px">
        ${stat('Lines short', firm.length, 'Against submitted orders').replace('card stat', 'card stat s3')}
        ${stat('Past order-by date', m.late.length, 'Should already be ordered', m.late.length ? 'bad' : '').replace('card stat', 'card stat s3')}
        ${stat('No draft PO or MR', firm.filter(r => !r.draft_po && !r.mr).length, 'Not started yet').replace('card stat', 'card stat s3')}
        ${stat('No supplier on file', firm.filter(r => !r.supplier).length, 'Needs a supplier set').replace('card stat', 'card stat s3')}
        ${card('Short lines by category', '', hbars(Object.entries(byGroup).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ label: k, value: v })), { lw: '170px' }), 's12')}
      </div>
      <div class="grid">${tableCard('What to order', 'Short = open demand from submitted orders and active work orders, minus stock on hand and on order. Draft MR creates an unsubmitted Material Request for Stores - ilL.', head, firm.map(r => tr(r, r.short_firm)))}
      <div class="card flush s12"><details class="more"><summary>Only short if the draft sales orders go ahead (${maybe.length})</summary><div class="tw" style="border-top:1px solid var(--line)"><table><thead><tr>${head.map(h => `<th>${h.replace('#', '')}</th>`).join('')}</tr></thead><tbody>${maybe.map(r => tr(r, r.short_all)).join('')}</tbody></table></div></details></div></div>`;
  };
