// ilLumenate Lighting - Availability section under the Items on Quotation and Sales Order.
//
// ERPNext's dot on a Sales Order row only asks "is this exact Item on the shelf?". For
// groups, bundles, configured builds and kits we build from raw materials, so this panel
// asks api/availability instead: ship from stock, ready to build, waiting on parts (with
// ETA and the PO / MR covering them), or no supply. It is read-only, apart from opening
// ERPNext's own Request for Raw Materials on a submitted Sales Order.
// See docs/COMPONENT_AVAILABILITY_PDR_2026_12.md.

(function () {
	if (window.illumenate_availability_loaded) {
		return;
	}
	window.illumenate_availability_loaded = true;

	const METHOD = 'illumenate_lighting.illumenate_lighting.api.availability.desk.get_document_availability';
	const FIELD = 'ill_availability_panel';
	const LINE = {
		in_stock: ['green', __('Ship from stock')],
		buildable: ['green', __('Ready to build')],
		in_production: ['blue', __('In production')],
		incoming: ['orange', __('Waiting on parts')],
		requested: ['orange', __('Requested, not ordered')],
		short: ['red', __('No supply')],
		untracked: ['gray', __('Not stocked')],
		unknown: ['gray', __('Unknown')]
	};
	const PART = {
		available: ['green', __('Available')],
		incoming: ['orange', __('Incoming')],
		in_production: ['blue', __('In production')],
		requested: ['orange', __('Requested')],
		short: ['red', __('Short')],
		untracked: ['gray', __('Not tracked')]
	};
	const SOURCE = {
		pinned_bom: __('BOM'),
		default_bom: __('default BOM'),
		bundle: __('bundle'),
		snapshot: __('estimated from configuration'),
		kit: __('kit'),
		plain: ''
	};
	const BASIS = {
		free: __('This document only'),
		queue: __('After open orders')
	};
	const SHORT_DOCTYPE = { 'Purchase Order': 'PO', 'Material Request': 'MR', 'Work Order': 'WO' };
	const state = {};

	function esc(value) {
		return frappe.utils.escape_html(value === undefined || value === null ? '' : String(value));
	}

	function num(value) {
		const n = Number(value || 0);
		return String(Math.round(n * 100) / 100);
	}

	function day(value) {
		if (!value) {
			return '';
		}
		return frappe.datetime && frappe.datetime.str_to_user ? frappe.datetime.str_to_user(value) : value;
	}

	function pill(map, status) {
		const [color, label] = map[status] || ['gray', status || ''];
		return `<span class="indicator-pill ${color}">${esc(label)}</span>`;
	}

	function link(doctype, name) {
		const slug = doctype.toLowerCase().replace(/ /g, '-');
		return `<a href="/app/${slug}/${encodeURIComponent(name)}">${esc(name)}</a>`;
	}

	function cover_text(cover) {
		return (cover || []).map(c => {
			const bits = [`${esc(SHORT_DOCTYPE[c.doctype] || c.doctype)} ${link(c.doctype, c.name)}`, esc(num(c.qty))];
			if (c.eta) {
				bits.push(`${__('ETA')} ${esc(day(c.eta))}${c.eta_source ? ` <span class="text-muted">(${esc(c.eta_source)})</span>` : ''}`);
			}
			if (c.for_this_order) {
				bits.push(`<span class="indicator-pill blue">${__('for this order')}</span>`);
			}
			if (c.overdue) {
				bits.push(`<span class="indicator-pill red">${__('overdue')}</span>`);
			}
			return `<div>${bits.join(' · ')}</div>`;
		}).join('');
	}

	function line_note(line) {
		const parts = [];
		const count = (line.components || []).length;
		if (count) {
			parts.push(__('{0} parts', [count]));
		}
		if (SOURCE[line.source]) {
			parts.push(esc(SOURCE[line.source]));
		}
		if ((line.finished || []).length) {
			const qty = line.finished.reduce((total, f) => total + Number(f.qty || 0), 0);
			parts.push(__('{0} from finished stock', [num(qty)]));
		}
		if (!['in_stock', 'buildable', 'untracked', 'unknown'].includes(line.status) && line.units_ready > 0) {
			parts.push(`<b>${__('{0} of {1} ready now', [line.units_ready, num(line.qty)])}</b>`);
		}
		return parts.join(' · ');
	}

	// On the queue basis "free" is what was left when this line's turn came.
	function free_cell(c, queue) {
		if (!queue || c.free_then === undefined || c.free_then === null) {
			return esc(num(c.free));
		}
		const taken = Number(c.free || 0) - Number(c.free_then || 0);
		const note = taken > 0
			? `<div class="text-muted small">${__('{0} to earlier orders', [esc(num(taken))])}</div>` : '';
		return `${esc(num(c.free_then))}${note}`;
	}

	function components_table(line, queue) {
		const rows = (line.components || []).map(c => {
			const made = c.made_from
				? `<div class="text-muted small">${__('{0} can be made from {1}', [esc(num(c.made_from.qty)), c.made_from.items.map(i => esc(i.item_code)).join(', ')])}</div>`
				: '';
			const path = (c.path || []).length > 1
				? `<div class="text-muted small">${c.path.slice(1).map(esc).join(' › ')}</div>` : '';
			const tracked = c.status !== 'untracked';
			return `<tr>
				<td><a href="/app/item/${encodeURIComponent(c.item_code)}">${esc(c.item_code)}</a>
					<div class="text-muted small">${esc(c.item_name)}</div>${path}${made}</td>
				<td class="text-right">${esc(num(c.need))} ${esc(c.uom || '')}</td>
				<td class="text-right">${tracked ? esc(num(c.on_hand)) : '—'}</td>
				<td class="text-right">${tracked ? free_cell(c, queue) : '—'}</td>
				<td class="text-right">${c.short ? `<b>${esc(num(c.short))}</b>` : ''}</td>
				<td>${tracked ? cover_text(c.cover) : `<span class="text-muted">${__('not a stock item')}</span>`}</td>
				<td>${pill(PART, c.status)}</td>
			</tr>`;
		}).join('');
		if (!rows) {
			return `<div class="text-muted small">${__('Nothing to build: covered by finished stock or a Work Order already in production.')}</div>`;
		}
		return `<table class="table table-bordered table-sm ill-av-parts" style="margin: 4px 0 8px; font-size: var(--text-sm, 12px);">
			<thead><tr><th>${__('Component')}</th><th class="text-right">${__('Need')}</th>
			<th class="text-right">${__('On hand')}</th><th class="text-right">${__('Free')}</th>
			<th class="text-right">${__('Short')}</th><th>${__('Covered by')}</th><th>${__('Status')}</th></tr></thead>
			<tbody>${rows}</tbody></table>`;
	}

	function building_text(line) {
		return (line.building || []).map(b => `<div class="text-muted small">${__('Building')}: ${cover_text(b.cover)}</div>`).join('');
	}

	function summary_text(summary) {
		const bits = [__('{0} lines', [summary.lines || 0])];
		const ready = (summary.in_stock || 0) + (summary.buildable || 0);
		if (ready) {
			bits.push(`<span class="text-success">${__('{0} ready', [ready])}</span>`);
		}
		['in_production', 'incoming', 'requested', 'short', 'unknown'].forEach(status => {
			if (summary[status]) {
				bits.push(`${summary[status]} ${esc(LINE[status][1].toLowerCase())}`);
			}
		});
		if (summary.parts_eta) {
			bits.push(__('parts ETA {0}', [esc(day(summary.parts_eta))]));
		}
		if (summary.est_ship) {
			bits.push(__('could ship about {0}', [esc(day(summary.est_ship))]));
		}
		if (summary.overdue) {
			bits.push(`<span class="indicator-pill red">${__('a PO is overdue')}</span>`);
		}
		return bits.join(' · ');
	}

	function warning_text(warning) {
		const item = warning.item_code ? `<a href="/app/item/${encodeURIComponent(warning.item_code)}">${esc(warning.item_code)}</a>` : '';
		switch (warning.code) {
			case 'untracked_component':
				return __('{0} is used in a BOM but is not a stock item, so it can never show as available. Turn on Maintain Stock on the Item to track it.', [item]);
			case 'pinned_bom_other_item':
				return __('Line {0}: its pinned BOM {1} belongs to {2}; the Item\'s default BOM was used instead.', [esc(warning.line), esc(warning.bom), esc(warning.bom_item)]);
			case 'pinned_bom_unusable':
				return __('Line {0}: its pinned BOM {1} is not submitted and active; the Item\'s default BOM was used instead.', [esc(warning.line), esc(warning.bom)]);
			case 'estimated_from_configuration':
				return __('Line {0} has no BOM yet; its parts are estimated from the saved configuration.', [esc(warning.line)]);
			default:
				return esc(warning.code);
		}
	}

	// Pure: availability response → HTML. ``opts.open`` is the set of expanded line keys.
	function render_html(data, opts) {
		opts = opts || {};
		const open = opts.open || {};
		if (!data) {
			return `<div class="text-muted small">${__('Checking availability…')}</div>`;
		}
		const refresh = `<button class="btn btn-xs btn-default ill-av-refresh">${__('Refresh')}</button>`;
		if (data.availability === 'unknown') {
			return `<div class="ill-av-panel">
				<div class="text-muted small" style="margin-bottom: 4px;">${__('Availability')} ${refresh}</div>
				<div class="alert alert-warning small" style="margin: 0;">${__('Stock scope is not configured, so availability is unknown. List the stock warehouses under Availability in {0}.',
					['<a href="/app/ill-production-settings">ilL-Production-Settings</a>'])}</div></div>`;
		}
		const queue = data.basis === 'queue';
		const lines = (data.lines || []).map(line => {
			const expandable = (line.components || []).length > 0 || (line.building || []).length > 0;
			const is_open = !!open[line.key];
			const toggle = expandable
				? `<a class="ill-av-toggle" data-key="${esc(line.key)}" style="cursor: pointer;">${is_open ? '▾' : '▸'}</a>` : '';
			const eta = line.eta ? `${esc(day(line.eta))}${line.overdue ? ` <span class="indicator-pill red">${__('overdue')}</span>` : ''}` : '';
			const head = `<tr class="ill-av-line" data-key="${esc(line.key)}">
				<td>${toggle} ${esc(line.idx)}</td>
				<td>${esc(line.item_code)}<div class="text-muted small">${esc(line.item_name || '')}</div></td>
				<td class="text-right">${esc(num(line.qty))} ${esc(line.uom || '')}</td>
				<td>${pill(LINE, line.status)}</td>
				<td class="small">${line_note(line)}</td>
				<td>${eta}</td>
			</tr>`;
			const body = is_open
				? `<tr class="ill-av-detail"><td></td><td colspan="5">${building_text(line)}${components_table(line, queue)}</td></tr>` : '';
			return head + body;
		}).join('');
		const shortages = (data.shortages || []).map(s => `<tr>
			<td><a href="/app/item/${encodeURIComponent(s.item_code)}">${esc(s.item_code)}</a><div class="text-muted small">${esc(s.item_name || '')}</div></td>
			<td class="text-right">${esc(num(s.short))} ${esc(s.uom || '')}</td>
			<td class="text-right">${s.uncovered ? `<b>${esc(num(s.uncovered))}</b>` : ''}</td>
			<td>${cover_text(s.cover) || `<span class="text-muted">${__('nothing on order')}</span>`}</td>
			<td>${pill(PART, s.status)}</td>
		</tr>`).join('');
		const warnings = (data.warnings || []).map(w => `<li>${warning_text(w)}</li>`).join('');
		const request = opts.can_request && (data.shortages || []).some(s => s.uncovered > 0)
			? `<button class="btn btn-xs btn-primary ill-av-request" style="margin-top: 6px;">${__('Request missing materials')}</button>` : '';
		const scope = ((data.scope || {}).warehouses || []).join(', ');
		const basis = `<select class="form-control input-xs ill-av-basis" style="width: auto; display: inline-block; height: 22px; padding: 0 4px;">
			${Object.keys(BASIS).map(b => `<option value="${b}"${b === (data.basis || 'free') ? ' selected' : ''}>${esc(BASIS[b])}</option>`).join('')}
		</select>`;
		const ahead = queue && (data.ahead || []).length
			? `<div class="text-muted small" style="margin-bottom: 4px;">${__('Checked after {0} open order(s) due earlier: {1}', [data.ahead.length, data.ahead.map(n => link('Sales Order', n)).join(', ')])}</div>`
			: '';
		return `<div class="ill-av-panel" style="margin-top: var(--margin-sm, 8px);">
			<div class="small" style="margin-bottom: 4px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
				<span class="text-muted">${__('Availability')}</span>
				<span>${summary_text(data.summary || {})}</span>
				<span style="margin-left: auto;" class="text-muted">${__('Free stock in {0}, as of {1}', [esc(scope), esc(day((data.as_of || '').slice(0, 10)))])}</span>
				${basis}
				${refresh}
			</div>
			${ahead}
			<table class="table table-bordered table-sm" style="margin-bottom: 0; font-size: var(--text-sm, 12px);">
				<thead><tr><th>#</th><th>${__('Item')}</th><th class="text-right">${__('Qty')}</th>
				<th>${__('Status')}</th><th>${__('Build from')}</th><th>${__('ETA')}</th></tr></thead>
				<tbody>${lines}</tbody>
			</table>
			${shortages ? `<div class="text-muted small" style="margin: 8px 0 4px;">${__('Short across this document (shared parts counted once)')}</div>
			<table class="table table-bordered table-sm" style="margin-bottom: 0; font-size: var(--text-sm, 12px);">
				<thead><tr><th>${__('Component')}</th><th class="text-right">${__('Short')}</th>
				<th class="text-right">${__('Not on order')}</th><th>${__('Covered by')}</th><th>${__('Status')}</th></tr></thead>
				<tbody>${shortages}</tbody></table>` : ''}
			${request}
			${warnings ? `<ul class="text-muted small" style="margin: 8px 0 0; padding-left: 18px;">${warnings}</ul>` : ''}
		</div>`;
	}

	function key_of(frm, basis) {
		return `${frm.doctype}|${frm.doc.name}|${frm.doc.modified}|${basis || ''}`;
	}

	function can_request(frm) {
		return frm.doctype === 'Sales Order' && frm.doc.docstatus === 1
			&& frappe.model.can_create && frappe.model.can_create('Material Request');
	}

	function draw(frm) {
		const field = frm.fields_dict && frm.fields_dict[FIELD];
		if (!field) {
			return;
		}
		const entry = state[frm.doc.name] || {};
		field.$wrapper.html(render_html(entry.data, { open: entry.open, can_request: can_request(frm) }));
		field.$wrapper.off('.ill_av');
		field.$wrapper.on('click.ill_av', '.ill-av-refresh', () => load(frm, true));
		field.$wrapper.on('click.ill_av', '.ill-av-toggle', event => {
			const key = event.currentTarget.getAttribute('data-key');
			entry.open = entry.open || {};
			entry.open[key] = !entry.open[key];
			draw(frm);
		});
		field.$wrapper.on('click.ill_av', '.ill-av-request', () => request_materials(frm));
		field.$wrapper.on('change.ill_av', '.ill-av-basis', event => {
			entry.basis = event.currentTarget.value;
			load(frm, false);
		});
	}

	function load(frm, force) {
		const field = frm.fields_dict && frm.fields_dict[FIELD];
		if (!field) {
			return;
		}
		if (frm.is_new() || frm.doc.__islocal) {
			field.$wrapper.html(`<div class="text-muted small">${__('Save to check availability.')}</div>`);
			return;
		}
		const entry = state[frm.doc.name] = state[frm.doc.name] || {};
		const key = key_of(frm, entry.basis);
		if (!force && entry.key === key && entry.data) {
			draw(frm);
			return;
		}
		if (entry.loading === key && !force) {
			return;
		}
		entry.loading = key;
		if (!entry.data || entry.key !== key) {
			entry.data = null;
		}
		draw(frm);
		const args = { doctype: frm.doctype, name: frm.doc.name };
		if (entry.basis) {
			args.basis = entry.basis;
		}
		frappe.call({ method: METHOD, args }).then(r => {
			entry.loading = null;
			entry.key = key;
			entry.data = (r && r.message) || null;
			draw(frm);
		}, () => {
			entry.loading = null;
			field.$wrapper.html(`<div class="text-muted small">${__('Availability could not be checked.')}</div>`);
		});
	}

	// ERPNext's own Create > Request for Raw Materials (walks lines and packed items,
	// nets projected stock, links every MR row to this Sales Order).
	function request_materials(frm) {
		if (frm.cscript && typeof frm.cscript.make_raw_material_request === 'function') {
			frm.cscript.make_raw_material_request();
		} else {
			frappe.msgprint(__('Use Create > Request for Raw Materials on this Sales Order.'));
		}
	}

	// Sales Order dashboard: the status kept by the 15-minute refresh (queue basis).
	function indicator(doc) {
		if (!doc || doc.docstatus !== 1 || !doc.ill_avail_summary) {
			return null;
		}
		const statuses = (doc.items || []).map(row => row.ill_avail_status).filter(Boolean);
		let color = 'green';
		if (statuses.includes('short')) {
			color = 'red';
		} else if (statuses.some(s => ['incoming', 'requested', 'in_production'].includes(s))) {
			color = 'orange';
		} else if (!statuses.length || statuses.includes('unknown')) {
			color = 'gray';
		}
		return [__('Parts: {0}', [doc.ill_avail_summary]), color];
	}

	function show_indicator(frm) {
		const value = indicator(frm.doc);
		if (value && frm.dashboard && frm.dashboard.add_indicator) {
			frm.dashboard.add_indicator(value[0], value[1]);
		}
	}

	window.illumenate_availability = { render_html, load, indicator, LINE, PART };

	['Quotation', 'Sales Order'].forEach(parent => {
		frappe.ui.form.on(parent, {
			refresh(frm) {
				if (parent === 'Sales Order') {
					show_indicator(frm);
				}
				load(frm, false);
			}
		});
	});
})();
