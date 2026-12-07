"""Availability section on Quotation / Sales Order, and kit identity on their rows.

Component availability PDR (docs/COMPONENT_AVAILABILITY_PDR_2026_12.md):

- ``ill_availability_panel``: an HTML field in an "Availability" section just under
  the Items and the power summary. It is drawn by public/js/availability_panel.js.
- ``ill_kit_key`` / ``ill_kit_template`` / ``ill_kit_qty``: stamped by
  ``extrusion_kit_configurator.create_kit_so_lines``, so the component rows of one
  extrusion kit read back as one kit (5.6). They are copied from Quotation to Sales
  Order by the standard mapping (same field names).
- Sales Order Item ``ill_avail_status`` / ``ill_avail_eta`` and the Sales Order
  summary: the last result, kept for lists, reports and the portal (5.7).
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

PARENTS = ("Quotation", "Sales Order")
CHILDREN = {"Quotation": "Quotation Item", "Sales Order": "Sales Order Item"}
STATUSES = "\nin_stock\nbuildable\nin_production\nincoming\nrequested\nshort\nuntracked\nunknown"


def _row_anchor(doctype):
	meta = frappe.get_meta(doctype)
	for fieldname in ("ill_lp_spec", "ill_schedule_line_id"):
		if meta.has_field(fieldname):
			return fieldname
	ours = {"ill_kit_key", "ill_kit_template", "ill_kit_qty", "ill_avail_status", "ill_avail_eta"}
	return [field.fieldname for field in meta.fields if field.fieldname not in ours][-1]


def _parent_anchor(doctype):
	return "ill_lp_panel" if frappe.get_meta(doctype).has_field("ill_lp_panel") else "items"


def kit_fields(anchor):
	return [
		{
			"fieldname": "ill_kit_key",
			"fieldtype": "Data",
			"label": "Kit Key",
			"insert_after": anchor,
			"read_only": 1,
			"hidden": 1,
			"print_hide": 1,
		},
		{
			"fieldname": "ill_kit_template",
			"fieldtype": "Link",
			"label": "Extrusion Kit",
			"options": "ilL-Extrusion-Kit-Template",
			"insert_after": "ill_kit_key",
			"read_only": 1,
			"print_hide": 1,
		},
		{
			"fieldname": "ill_kit_qty",
			"fieldtype": "Float",
			"label": "Kits",
			"insert_after": "ill_kit_template",
			"read_only": 1,
			"print_hide": 1,
		},
	]


def status_fields():
	return [
		{
			"fieldname": "ill_avail_status",
			"fieldtype": "Select",
			"label": "Availability",
			"options": STATUSES,
			"insert_after": "ill_kit_qty",
			"read_only": 1,
			"allow_on_submit": 1,
			"no_copy": 1,
			"print_hide": 1,
		},
		{
			"fieldname": "ill_avail_eta",
			"fieldtype": "Date",
			"label": "Parts ETA",
			"insert_after": "ill_avail_status",
			"read_only": 1,
			"allow_on_submit": 1,
			"no_copy": 1,
			"print_hide": 1,
		},
	]


def parent_fields(doctype):
	fields = [
		{
			"fieldname": "ill_availability_section",
			"fieldtype": "Section Break",
			"label": "Availability",
			"insert_after": _parent_anchor(doctype),
			"collapsible": 0,
			"print_hide": 1,
		},
		{
			"fieldname": "ill_availability_panel",
			"fieldtype": "HTML",
			"label": "Availability",
			"insert_after": "ill_availability_section",
			"print_hide": 1,
		},
	]
	if doctype == "Sales Order":
		for field in (
			{"fieldname": "ill_avail_summary", "fieldtype": "Data", "label": "Availability Summary"},
			{"fieldname": "ill_parts_eta", "fieldtype": "Date", "label": "Parts ETA"},
			{"fieldname": "ill_avail_checked_on", "fieldtype": "Datetime", "label": "Availability Checked"},
		):
			field.update(
				{
					"insert_after": fields[-1]["fieldname"],
					"read_only": 1,
					"allow_on_submit": 1,
					"no_copy": 1,
					"print_hide": 1,
					"hidden": 1,
				}
			)
			fields.append(field)
	return fields


def execute():
	fields = {}
	for parent in PARENTS:
		fields[parent] = parent_fields(parent)
		child = CHILDREN[parent]
		fields[child] = kit_fields(_row_anchor(child))
		if parent == "Sales Order":
			fields[child] += status_fields()
	create_custom_fields(fields, update=True)
	frappe.clear_cache()
