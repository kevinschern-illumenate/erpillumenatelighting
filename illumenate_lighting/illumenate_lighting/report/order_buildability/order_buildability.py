# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Open Sales Order lines with their Availability status (PDR WP 7.4).

Reads only the fields kept by ``availability.desk.persist`` (the queue basis, refreshed
every 15 minutes and after receipts, stock entries, Work Order, Purchase Order and
Material Request changes), so it costs one query. Open a Sales Order for the parts
behind a status.
"""

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.api.availability.engine import LINE_STATUSES
from illumenate_lighting.illumenate_lighting.api.availability.supply import NOT_RESERVING

READY = ("in_stock", "buildable")
WAITING = ("in_production", "incoming", "requested")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = get_data(filters)
	return get_columns(), data, None, None, get_summary(data)


def get_columns():
	return [
		{
			"label": _("Sales Order"),
			"fieldname": "sales_order",
			"fieldtype": "Link",
			"options": "Sales Order",
			"width": 200,
		},
		{
			"label": _("Customer"),
			"fieldname": "customer",
			"fieldtype": "Link",
			"options": "Customer",
			"width": 170,
		},
		{"label": _("Ship By"), "fieldname": "delivery_date", "fieldtype": "Date", "width": 100},
		{"label": _("#"), "fieldname": "idx", "fieldtype": "Int", "width": 45},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 220},
		{"label": _("Item Name"), "fieldname": "item_name", "fieldtype": "Data", "width": 200},
		{"label": _("Qty"), "fieldname": "pending_qty", "fieldtype": "Float", "width": 80},
		{"label": _("Availability"), "fieldname": "status", "fieldtype": "Data", "width": 130},
		{"label": _("Parts ETA"), "fieldname": "eta", "fieldtype": "Date", "width": 100},
		{"label": _("Order Summary"), "fieldname": "summary", "fieldtype": "Data", "width": 280},
		{"label": _("Checked"), "fieldname": "checked_on", "fieldtype": "Datetime", "width": 150},
	]


def conditions(filters):
	clauses = [
		"so.docstatus = 1",
		"so.status NOT IN %(not_reserving)s",
		"IFNULL(soi.delivered_qty, 0) < soi.qty",
	]
	values = {"not_reserving": tuple(NOT_RESERVING)}
	if filters.get("status"):
		clauses.append("IFNULL(soi.ill_avail_status, '') = %(status)s")
		values["status"] = filters.status
	elif filters.get("hide_ready"):
		clauses.append("IFNULL(soi.ill_avail_status, '') NOT IN %(ready)s")
		values["ready"] = READY
	if filters.get("customer"):
		clauses.append("so.customer = %(customer)s")
		values["customer"] = filters.customer
	if filters.get("from_date"):
		clauses.append("IFNULL(soi.delivery_date, so.delivery_date) >= %(from_date)s")
		values["from_date"] = filters.from_date
	if filters.get("to_date"):
		clauses.append("IFNULL(soi.delivery_date, so.delivery_date) <= %(to_date)s")
		values["to_date"] = filters.to_date
	return " AND ".join(clauses), values


def get_data(filters):
	where, values = conditions(filters)
	return frappe.db.sql(
		f"""SELECT so.name AS sales_order, so.customer,
		           IFNULL(soi.delivery_date, so.delivery_date) AS delivery_date,
		           soi.idx, soi.item_code, soi.item_name,
		           soi.qty - IFNULL(soi.delivered_qty, 0) AS pending_qty,
		           IFNULL(soi.ill_avail_status, '') AS status, soi.ill_avail_eta AS eta,
		           so.ill_avail_summary AS summary, so.ill_avail_checked_on AS checked_on
		      FROM `tabSales Order Item` soi
		      JOIN `tabSales Order` so ON so.name = soi.parent
		     WHERE {where}
		  ORDER BY IFNULL(soi.delivery_date, so.delivery_date) ASC, so.name ASC, soi.idx ASC""",
		values,
		as_dict=True,
	)


def get_summary(data):
	"""Line counts: ready, waiting on parts, no supply, not yet checked."""
	counts = {status: 0 for status in LINE_STATUSES}
	unchecked = 0
	for row in data:
		if row.get("status") in counts:
			counts[row["status"]] += 1
		else:
			unchecked += 1
	return [
		{
			"label": _("Ready"),
			"value": sum(counts[s] for s in READY),
			"indicator": "Green",
			"datatype": "Int",
		},
		{
			"label": _("Waiting on parts"),
			"value": sum(counts[s] for s in WAITING),
			"indicator": "Orange",
			"datatype": "Int",
		},
		{"label": _("No supply"), "value": counts["short"], "indicator": "Red", "datatype": "Int"},
		{
			"label": _("Unknown / not checked"),
			"value": counts["unknown"] + counts["untracked"] + unchecked,
			"indicator": "Gray",
			"datatype": "Int",
		},
	]
