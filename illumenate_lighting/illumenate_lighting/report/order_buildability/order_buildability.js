// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

// Open Sales Order lines with their kept Availability status (api/availability).
(function () {
	const STATUS = {
		in_stock: ['green', __('Ship from stock')],
		buildable: ['green', __('Ready to build')],
		in_production: ['blue', __('In production')],
		incoming: ['orange', __('Waiting on parts')],
		requested: ['orange', __('Requested, not ordered')],
		short: ['red', __('No supply')],
		untracked: ['gray', __('Not stocked')],
		unknown: ['gray', __('Unknown')],
		'': ['gray', __('Not checked yet')]
	};

	frappe.query_reports['Order Buildability'] = {
		filters: [
			{
				fieldname: 'status',
				label: __('Availability'),
				fieldtype: 'Select',
				options: ['', ...Object.keys(STATUS).filter(Boolean)].join('\n')
			},
			{ fieldname: 'hide_ready', label: __('Hide ready lines'), fieldtype: 'Check', default: 1 },
			{ fieldname: 'customer', label: __('Customer'), fieldtype: 'Link', options: 'Customer' },
			{ fieldname: 'from_date', label: __('Ship by from'), fieldtype: 'Date' },
			{ fieldname: 'to_date', label: __('Ship by to'), fieldtype: 'Date' }
		],
		formatter(value, row, column, data, default_formatter) {
			if (column.fieldname === 'status' && data) {
				const [color, label] = STATUS[data.status || ''] || ['gray', data.status];
				return `<span class="indicator-pill ${color}">${frappe.utils.escape_html(label)}</span>`;
			}
			return default_formatter(value, row, column, data);
		}
	};
})();
