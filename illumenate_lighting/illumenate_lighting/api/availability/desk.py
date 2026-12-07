# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Desk endpoint for the Availability section on Quotation and Sales Order."""

import frappe
from frappe import _
from frappe.utils import now_datetime

import illumenate_lighting.illumenate_lighting.api.availability.document as document
import illumenate_lighting.illumenate_lighting.api.availability.supply as supply

DOCTYPES = ("Quotation", "Sales Order")
LABELS = {
	"in_stock": "ship from stock",
	"buildable": "ready to build",
	"in_production": "in production",
	"incoming": "waiting on parts",
	"requested": "requested",
	"short": "no supply",
	"untracked": "not stocked",
	"unknown": "unknown",
}


def default_basis(doc):
	"""Open Sales Orders default to the queue (what is kept on the order); the rest to free."""
	return "queue" if doc.doctype == "Sales Order" and supply.reserving(doc) else "free"


@frappe.whitelist()
def get_document_availability(doctype: str, name: str, basis: str | None = None) -> dict:
	"""Availability of a saved Quotation or Sales Order.

	``basis`` is ``free`` (this document alone) or ``queue`` (after every open order
	due earlier). Only the queue result is kept on a Sales Order, so the stored status,
	the report and the 15-minute refresh all agree.
	"""
	if doctype not in DOCTYPES:
		frappe.throw(_("Availability is only checked for Quotations and Sales Orders."))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	basis = basis or default_basis(doc)
	result = document.evaluate(doc, basis=basis)
	result["default_basis"] = default_basis(doc)
	if basis == "queue" and supply.reserving(doc):
		persist(doc, result)
	return result


def refresh_open_orders():
	"""Evaluate every open Sales Order on the queue basis and keep the results.

	Run by ``order_stage.refresh_all`` (every 15 minutes, and after receipts, stock
	entries, Work Order, Purchase Order and Material Request changes).
	"""
	if not frappe.get_meta("Sales Order").has_field("ill_avail_summary"):
		return 0
	results = document.evaluate_open_orders()
	for doc, result in results.values():
		persist(doc, result)
	return len(results)


def summary_text(summary):
	"""``"10 lines · 8 ready to build · 2 waiting on parts (ETA 2026-12-18)"``."""
	parts = [f"{summary.get('lines', 0)} lines"]
	ready = (summary.get("in_stock") or 0) + (summary.get("buildable") or 0)
	if ready:
		parts.append(f"{ready} ready")
	for status in ("in_production", "incoming", "requested", "short", "unknown"):
		if summary.get(status):
			parts.append(f"{summary[status]} {LABELS[status]}")
	text = " · ".join(parts)
	if summary.get("parts_eta"):
		text += f" (parts ETA {summary['parts_eta']})"
	return text[:140]


def persist(doc, result):
	"""Keep the last result on a submitted Sales Order for lists, reports and the portal.

	Written with ``update_modified=False`` (as order stage does), so checking
	availability never creates a new version or a save conflict.
	"""
	if result.get("availability") != "known":
		status_by_row = {row.name: ("unknown", None) for row in doc.get("items") or []}
	else:
		status_by_row = {}
		for line in result["lines"]:
			for row_name in line.get("rows") or [line["key"]]:
				status_by_row[row_name] = (line["status"], line.get("eta"))
	meta = frappe.get_meta("Sales Order Item")
	if meta.has_field("ill_avail_status"):
		for row in doc.get("items") or []:
			status, eta = status_by_row.get(row.name, ("", None))
			if (row.get("ill_avail_status") or "") != status or str(row.get("ill_avail_eta") or "") != str(
				eta or ""
			):
				frappe.db.set_value(
					"Sales Order Item",
					row.name,
					{"ill_avail_status": status, "ill_avail_eta": eta},
					update_modified=False,
				)
	if frappe.get_meta("Sales Order").has_field("ill_avail_summary"):
		summary = result.get("summary") or {}
		frappe.db.set_value(
			"Sales Order",
			doc.name,
			{
				"ill_avail_summary": summary_text(summary)
				if result.get("availability") == "known"
				else "unknown",
				"ill_parts_eta": summary.get("parts_eta"),
				"ill_avail_checked_on": now_datetime(),
			},
			update_modified=False,
		)
