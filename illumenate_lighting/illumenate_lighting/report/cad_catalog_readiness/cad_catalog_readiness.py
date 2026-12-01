# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""What each template in the CAD catalog is still missing before AutoCAD can use all of it (CAD catalog plan WP7).

Builds the catalog as staff see it (every offered status) and lists its gaps with ``system_design.cad_readiness``:
undrawable tape templates, variants without tape width, bend radius or cut increment, linear templates without
a buildable combination, kits AutoCAD cannot build (and why) or without compatible tapes, profiles without width,
thermal limit or outline, incomplete controls, and templates excluded from the catalog. Filling the data in turns
the matching AutoCAD checks on; nothing needs a code change.
"""

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.system_design import cad_catalog, cad_readiness

TEMPLATES = (
	(cad_catalog.TAPE_TEMPLATE, "product_category"),
	(cad_catalog.FIXTURE_TEMPLATE, None),
	(cad_catalog.KIT_TEMPLATE, None),
)
FAMILIES = {cad_catalog.FIXTURE_TEMPLATE: "Linear Fixture", cad_catalog.KIT_TEMPLATE: "Extrusion Kit"}


def excluded_templates():
	"""``[(doctype, name, family)]`` of active templates marked Exclude from CAD catalog."""
	rows = []
	for doctype, family_field in TEMPLATES:
		if not frappe.db.has_column(doctype, "exclude_from_cad"):
			continue
		for row in frappe.get_all(
			doctype,
			filters={"exclude_from_cad": 1, "is_active": 1},
			fields=["name", *([family_field] if family_field else [])],
			order_by="name asc",
		):
			rows.append((doctype, row["name"], row.get(family_field) if family_field else FAMILIES[doctype]))
	return rows


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = cad_catalog.load_data(True, frappe.session.user)
	payload = cad_catalog.build_payload(data)
	rows = cad_readiness.readiness(payload, data, excluded_templates())
	if filters.get("family"):
		rows = [row for row in rows if row["family"] == filters.family]
	if filters.get("severity"):
		rows = [row for row in rows if row["severity"] == filters.severity]
	return get_columns(), rows, None, None, report_summary(rows)


def report_summary(rows):
	counts = {"error": 0, "warning": 0, "info": 0}
	for row in rows:
		counts[row["severity"]] += 1
	return [
		{"value": counts["error"], "label": _("Errors"), "indicator": "Red", "datatype": "Int"},
		{"value": counts["warning"], "label": _("Warnings"), "indicator": "Orange", "datatype": "Int"},
		{"value": counts["info"], "label": _("Notes"), "indicator": "Blue", "datatype": "Int"},
	]


def get_columns():
	return [
		{"label": _("Severity"), "fieldname": "severity", "fieldtype": "Data", "width": 90},
		{"label": _("Family"), "fieldname": "family", "fieldtype": "Data", "width": 120},
		{
			"label": _("Record type"),
			"fieldname": "doctype",
			"fieldtype": "Link",
			"options": "DocType",
			"width": 170,
		},
		{
			"label": _("Template or record"),
			"fieldname": "template",
			"fieldtype": "Dynamic Link",
			"options": "doctype",
			"width": 170,
		},
		{"label": _("Field"), "fieldname": "field", "fieldtype": "Data", "width": 190},
		{"label": _("Problem"), "fieldname": "problem", "fieldtype": "Data", "width": 420},
		{"label": _("Fix"), "fieldname": "fix", "fieldtype": "Data", "width": 380},
	]
