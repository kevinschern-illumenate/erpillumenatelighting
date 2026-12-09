// Copyright (c) 2026, ilLumenate Lighting and contributors
// For license information, please see license.txt

frappe.query_reports["Spec Sheet Readiness"] = {
	filters: [
		{
			fieldname: "template_type",
			label: __("Template Type"),
			fieldtype: "Select",
			options: [
				"",
				"ilL-Fixture-Template",
				"ilL-Tape-Neon-Template",
				"ilL-LED-Sheet-Template",
				"ilL-Extrusion-Kit-Template",
				"ilL-Driver-Template",
				"ilL-Controller-Template",
			],
		},
		{
			fieldname: "not_ready_only",
			label: __("Not ready only"),
			fieldtype: "Check",
			default: 1,
		},
		{
			fieldname: "include_inactive",
			label: __("Include inactive templates"),
			fieldtype: "Check",
			default: 0,
		},
	],
};
