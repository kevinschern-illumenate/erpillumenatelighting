// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

frappe.query_reports["CAD Catalog Readiness"] = {
	filters: [
		{
			fieldname: "family",
			label: __("Family"),
			fieldtype: "Select",
			options: ["", "LED Tape", "COB Tape", "LED Neon", "Linear Fixture", "Extrusion Kit", "Profile", "Control"].join("\n"),
		},
		{
			fieldname: "severity",
			label: __("Severity"),
			fieldtype: "Select",
			options: ["", "error", "warning", "info"].join("\n"),
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "severity" && data) {
			const color = { error: "red", warning: "orange", info: "blue" }[data.severity] || "gray";
			return `<span class="indicator-pill ${color}">${value}</span>`;
		}
		return value;
	},
};
