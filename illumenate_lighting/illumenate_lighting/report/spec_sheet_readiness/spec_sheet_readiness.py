# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""What every product template still needs before Generate Spec runs (owner, 2026-12-09).

One row per template, across the six template types, from the check Generate Spec runs
(``spec_sheet_check.check``): Missing stops generation, Warnings do not. Read-only.
"""

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.web_listing_schema import TEMPLATE_DOCTYPES


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		{"label": _("Template Type"), "fieldname": "template_type", "fieldtype": "Data", "width": 190},
		{
			"label": _("Template"),
			"fieldname": "template",
			"fieldtype": "Dynamic Link",
			"options": "template_type",
			"width": 170,
		},
		{"label": _("Template Name"), "fieldname": "template_name", "fieldtype": "Data", "width": 200},
		{"label": _("Active"), "fieldname": "is_active", "fieldtype": "Check", "width": 70},
		{"label": _("Product Status"), "fieldname": "product_status", "fieldtype": "Data", "width": 120},
		{"label": _("Ready"), "fieldname": "ready", "fieldtype": "Check", "width": 70},
		{"label": _("Missing"), "fieldname": "missing", "fieldtype": "Data", "width": 400},
		{"label": _("Warnings"), "fieldname": "warnings", "fieldtype": "Data", "width": 260},
		{"label": _("Spec Sheet Page"), "fieldname": "page_url", "fieldtype": "Data", "width": 260},
		{
			"label": _("Spec Sheet Public URL"),
			"fieldname": "spec_sheet_public_url",
			"fieldtype": "Data",
			"width": 300,
		},
	]


def get_data(filters):
	from illumenate_lighting.illumenate_lighting.spec_sheet_check import check

	doctypes = (
		[filters.template_type] if filters.template_type in TEMPLATE_DOCTYPES else list(TEMPLATE_DOCTYPES)
	)
	data = []
	for doctype in doctypes:
		conditions = {} if filters.include_inactive else {"is_active": 1}
		for row in frappe.get_all(
			doctype,
			filters=conditions,
			fields=["name", "template_name", "is_active", "product_status", "spec_sheet_public_url"],
			order_by="name asc",
		):
			result = check(frappe.get_doc(doctype, row.name))
			if filters.not_ready_only and not result["missing"]:
				continue
			data.append(
				{
					"template_type": doctype,
					"template": row.name,
					"template_name": row.template_name,
					"is_active": row.is_active,
					"product_status": row.product_status,
					"ready": 0 if result["missing"] else 1,
					"missing": "; ".join(result["missing"]),
					"warnings": "; ".join(result["warnings"]),
					"page_url": result["page_url"],
					"spec_sheet_public_url": row.spec_sheet_public_url,
				}
			)
	return data
