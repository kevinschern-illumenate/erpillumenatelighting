"""Seed the Availability warehouses on ilL-Production-Settings (component availability PDR).

Production and staging have "Stores - ilL" and "Finished Goods - ilL", not the
"ilL-Stores" warehouse the portal looked for, so portal stock read "unknown". Seed
those two when the table is empty and they exist; leave any staff choices alone.
"""

import frappe

SETTINGS = "ilL-Production-Settings"
SEED = (("Stores", "Stock"), ("Finished Goods", "Finished Goods"))
COMPANY = "ilLumenate Lighting"


def execute():
	frappe.reload_doc("illumenate_lighting", "doctype", "ill_child_availability_warehouse")
	frappe.reload_doc("illumenate_lighting", "doctype", "ill_production_settings")
	settings = frappe.get_single(SETTINGS)
	if settings.get("availability_warehouses"):
		return
	company = frappe.conf.get("ill_portal_stock_company") or COMPANY
	added = False
	for warehouse_name, role in SEED:
		name = frappe.db.get_value(
			"Warehouse",
			{"warehouse_name": warehouse_name, "company": company, "is_group": 0, "disabled": 0},
			"name",
		)
		if name:
			settings.append("availability_warehouses", {"warehouse": name, "role": role})
			added = True
	if added:
		settings.flags.ignore_mandatory = True
		settings.save(ignore_permissions=True)
