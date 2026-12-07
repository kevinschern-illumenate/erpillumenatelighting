// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

// Parallel run: the Production Board's current shortage rule next to the availability engine.
frappe.query_reports['Production Board Comparison'] = {
	filters: [
		{ fieldname: 'only_differences', label: __('Only orders that differ'), fieldtype: 'Check', default: 1 }
	],
	formatter(value, row, column, data, default_formatter) {
		const html = default_formatter(value, row, column, data);
		if (data && data.differs && ['current_status', 'engine_status', 'why'].includes(column.fieldname)) {
			return `<span style="font-weight: 600;">${html}</span>`;
		}
		return html;
	}
};
