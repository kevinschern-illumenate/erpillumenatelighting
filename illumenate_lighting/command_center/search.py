"""Command bar search (Ctrl/Cmd+K) and the Order 360 page for the Command Center.

``search(q)`` looks across the records people jump to most (orders, quotes, customers, suppliers,
purchase and work orders, items, tickets, projects, invoices) and returns a few hits per kind.
Every lookup goes through ``frappe.get_list``, so a person only finds what they can read, and a
doctype that is not installed (Helpdesk) or a field that is missing on this site is skipped.

``order_360(name)`` gathers everything around one sales order: delivery notes, invoices with what is
still owed, payments, purchase orders and work orders made for it, and the latest comments. The page
shows it under the order, and on its own for an order that is no longer open.
"""

import re
from urllib.parse import quote

import frappe
from frappe.utils import cint, flt

PER_KIND = 5
MAX_Q = 80

# doctype, fields matched besides the name, title field, subtitle fields, page inside the Command Center
SOURCES = (
	("Sales Order", ("customer", "po_no"), "customer", ("status", "delivery_date"), "#so-{}"),
	("Quotation", ("party_name", "customer_name"), "customer_name", ("status", "transaction_date"), None),
	("Customer", ("customer_name",), "customer_name", ("customer_group",), None),
	("Purchase Order", ("supplier",), "supplier", ("status", "schedule_date"), None),
	("Supplier", ("supplier_name",), "supplier_name", ("supplier_group",), None),
	("Work Order", ("production_item", "sales_order"), "production_item", ("status", "sales_order"), None),
	("Material Request", ("title",), "title", ("material_request_type", "status"), None),
	("Item", ("item_name",), "item_name", ("item_group",), None),
	("HD Ticket", ("subject", "raised_by"), "subject", ("status", "raised_by"), "/helpdesk/tickets/{}"),
	("Project", ("project_name",), "project_name", ("status",), "#p-{}"),
	("Sales Invoice", ("customer",), "customer", ("status", "due_date"), None),
	("Delivery Note", ("customer",), "customer", ("status", "posting_date"), None),
)


def slug(doctype):
	return doctype.lower().replace(" ", "-")


def desk_url(doctype, name):
	return f"/app/{slug(doctype)}/{quote(str(name), safe='')}"


def _installed(doctype):
	try:
		return bool(frappe.db.exists("DocType", doctype))
	except Exception:
		return False


def _fields(doctype, names):
	meta = frappe.get_meta(doctype)
	return [f for f in names if f and meta.has_field(f)]


def _clean(q):
	q = " ".join(str(q or "").split())[:MAX_Q]
	return q.replace("%", "").replace("_", "\\_")


def hit(doctype, row, title_f, subs, page):
	name = row.get("name")
	title = row.get(title_f) if title_f else None
	sub = " · ".join(str(row.get(f)) for f in subs if row.get(f))
	return {
		"dt": doctype,
		"name": name,
		"title": str(title or name),
		"sub": sub,
		"href": page.format(name) if page else desk_url(doctype, name),
		"inside": bool(page and page.startswith("#")),
	}


@frappe.whitelist()
def search(q=None):
	"""A few hits per kind of record for the command bar. Needs two characters or more."""
	q = _clean(q)
	if len(q) < 2:
		return {"q": q, "hits": []}
	like = f"%{q}%"
	hits = []
	for doctype, match, title_f, subs, page in SOURCES:
		if not _installed(doctype) or not frappe.has_permission(doctype, "read"):
			continue
		match_f = _fields(doctype, match)
		title_f2 = title_f if _fields(doctype, [title_f]) else None
		sub_f = _fields(doctype, subs)
		or_filters = [[doctype, "name", "like", like]] + [[doctype, f, "like", like] for f in match_f]
		fields = list(dict.fromkeys(["name", *([title_f2] if title_f2 else []), *sub_f]))
		try:
			rows = frappe.get_list(
				doctype,
				fields=fields,
				or_filters=or_filters,
				order_by="modified desc",
				limit_page_length=PER_KIND,
			)
		except Exception:
			continue
		hits.extend(hit(doctype, r, title_f2, sub_f, page) for r in rows)
	return {"q": q, "hits": hits}


def _parents(child, field, value, parent_dt):
	"""Names of submitted or draft parents whose child rows point at ``value``."""
	try:
		rows = frappe.get_all(child, filters={field: value, "parenttype": parent_dt}, fields=["parent"], distinct=True)
	except Exception:
		return []
	return [r["parent"] for r in rows]


def _list(doctype, names, fields, order_by="creation asc"):
	if not names or not _installed(doctype) or not frappe.has_permission(doctype, "read"):
		return []
	fields = _fields(doctype, fields)
	return frappe.get_list(
		doctype,
		filters={"name": ["in", names], "docstatus": ["<", 2]},
		fields=["name", "docstatus", *fields],
		order_by=order_by,
	)


def strip_html(text):
	return " ".join(re.sub(r"<[^>]+>", " ", str(text or "")).split())


@frappe.whitelist()
def order_360(name=None):
	"""Everything around one sales order, for the Order 360 page."""
	if not name or not frappe.db.exists("Sales Order", name):
		frappe.throw("Sales order not found")
	frappe.has_permission("Sales Order", "read", doc=name, throw=True)
	head_f = _fields(
		"Sales Order",
		(
			"customer",
			"customer_name",
			"status",
			"transaction_date",
			"delivery_date",
			"grand_total",
			"per_delivered",
			"per_billed",
			"po_no",
			"ill_estimated_ship_date",
			"ill_likely_ship_date",
			"ill_hold_reason",
			"ill_floor_notes",
		),
	)
	head = frappe.db.get_value("Sales Order", name, ["name", "docstatus", *head_f], as_dict=True) or {}

	dns = _list(
		"Delivery Note",
		_parents("Delivery Note Item", "against_sales_order", name, "Delivery Note"),
		("posting_date", "status", "grand_total", "tracking_number", "lr_no"),
	)
	sis = _list(
		"Sales Invoice",
		_parents("Sales Invoice Item", "sales_order", name, "Sales Invoice"),
		("posting_date", "due_date", "status", "grand_total", "outstanding_amount", "custom_qbo_payment_link"),
	)
	pay_names = []
	for ref in [name] + [s["name"] for s in sis]:
		pay_names += _parents("Payment Entry Reference", "reference_name", ref, "Payment Entry")
	pays = _list(
		"Payment Entry",
		list(dict.fromkeys(pay_names)),
		("posting_date", "paid_amount", "mode_of_payment", "reference_no"),
	)
	pos = _list(
		"Purchase Order",
		_parents("Purchase Order Item", "sales_order", name, "Purchase Order"),
		("supplier", "status", "transaction_date", "schedule_date", "ill_eta", "grand_total"),
	)
	wos = []
	if frappe.has_permission("Work Order", "read"):
		wo_f = _fields("Work Order", ("production_item", "qty", "produced_qty", "status", "planned_start_date"))
		wos = frappe.get_list(
			"Work Order",
			filters={"sales_order": name, "docstatus": ["<", 2]},
			fields=["name", "docstatus", *wo_f],
			order_by="creation asc",
		)
	comments = frappe.get_all(
		"Comment",
		filters={"reference_doctype": "Sales Order", "reference_name": name, "comment_type": ["in", ["Comment", "Info"]]},
		fields=["name", "comment_type", "content", "owner", "creation"],
		order_by="creation desc",
		limit_page_length=15,
	)
	billed = sum(flt(s.get("grand_total")) for s in sis if cint(s.get("docstatus")) == 1)
	owed = sum(flt(s.get("outstanding_amount")) for s in sis if cint(s.get("docstatus")) == 1)
	return {
		"order": head,
		"delivery_notes": dns,
		"invoices": sis,
		"payments": pays,
		"purchase_orders": pos,
		"work_orders": wos,
		"comments": [{**c, "content": strip_html(c.get("content"))[:400]} for c in comments],
		"money": {"billed": billed, "owed": owed, "paid": sum(flt(p.get("paid_amount")) for p in pays if cint(p.get("docstatus")) == 1)},
	}
