# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Stock and incoming supply from ERPNext, batched: one query per source.

Every quantity is in the Item's stock UOM:

- ``bins``: on hand and each ERPNext reservation, summed over the scope warehouses.
- ``incoming``: open Purchase Order lines, dated by the one ETA rule (``eta.eta``).
- ``requested``: open Purchase Material Request lines not yet on a PO.
- ``in_production``: submitted Work Orders still to produce.
- ``own_reservations``: what this Sales Order itself holds in the Bin reservations,
  so a submitted order does not compete with itself.
"""

import frappe

from illumenate_lighting.illumenate_lighting.api.availability.eta import eta as eta_for

CLOSED_PO = ("Closed", "Completed", "Cancelled", "On Hold")
CLOSED_MR = ("Stopped", "Cancelled")
OPEN_WO = ("Not Started", "In Process")
RESERVATION_COLUMNS = (
	"reserved_qty",
	"reserved_qty_for_production",
	"reserved_qty_for_production_plan",
	"reserved_qty_for_sub_contract",
)


def _num(value):
	try:
		return float(value or 0)
	except (TypeError, ValueError):
		return 0.0


def _placeholders(values):
	return ", ".join(["%s"] * len(values))


def bins(items, warehouses):
	"""``{item: {"actual", "reserved"}}`` over ``warehouses`` (reserved = all columns)."""
	items, warehouses = sorted(set(items)), list(warehouses or [])
	if not items or not warehouses:
		return {}
	reserved = " + ".join(f"IFNULL({c}, 0)" for c in RESERVATION_COLUMNS)
	rows = frappe.db.sql(
		f"""SELECT item_code, SUM(actual_qty) AS actual, SUM({reserved}) AS reserved
		      FROM `tabBin`
		     WHERE item_code IN ({_placeholders(items)})
		       AND warehouse IN ({_placeholders(warehouses)})
		     GROUP BY item_code""",
		tuple(items) + tuple(warehouses),
		as_dict=True,
	)
	return {r.item_code: {"actual": _num(r.actual), "reserved": _num(r.reserved)} for r in rows}


def free_stock(bin_rows, own=None):
	"""Free = on hand - reservations, with this document's own reservations added back."""
	own = own or {}
	free = {}
	for item, row in bin_rows.items():
		reserved = max(0.0, row["reserved"])
		back = min(_num(own.get(item)), reserved)
		free[item] = max(0.0, row["actual"] - reserved + back)
	return free


def _has_field(doctype, fieldname):
	try:
		return bool(frappe.get_meta(doctype).has_field(fieldname))
	except Exception:
		return False


def incoming(items, this_order=None):
	"""Open purchase order quantities: ``{item: [row]}`` with ETA and earmark."""
	items = sorted(set(items))
	if not items:
		return {}
	line_eta = _has_field("Purchase Order Item", "ill_eta")
	header_eta = _has_field("Purchase Order", "ill_eta")
	rows = frappe.db.sql(
		f"""SELECT poi.parent, poi.item_code, poi.qty, poi.received_qty, poi.stock_qty,
		           poi.schedule_date, poi.sales_order{", poi.ill_eta" if line_eta else ""},
		           po.schedule_date AS po_schedule_date, po.transaction_date, po.supplier
		           {", po.ill_eta AS po_ill_eta" if header_eta else ""}
		      FROM `tabPurchase Order Item` poi
		      JOIN `tabPurchase Order` po ON po.name = poi.parent
		     WHERE po.docstatus = 1
		       AND po.status NOT IN ({_placeholders(CLOSED_PO)})
		       AND poi.item_code IN ({_placeholders(items)})
		       AND poi.received_qty < poi.qty""",
		CLOSED_PO + tuple(items),
		as_dict=True,
	)
	out = {}
	for r in rows:
		qty = _num(r.qty)
		if qty <= 0:
			continue
		open_share = (qty - _num(r.received_qty)) / qty
		pending = (_num(r.stock_qty) or qty) * open_share
		if pending <= 0:
			continue
		when, source = eta_for(
			{"ill_eta": r.get("ill_eta"), "schedule_date": r.schedule_date},
			{
				"ill_eta": r.get("po_ill_eta"),
				"schedule_date": r.po_schedule_date,
				"transaction_date": r.transaction_date,
			},
			None,
		)
		out.setdefault(r.item_code, []).append(
			{
				"doctype": "Purchase Order",
				"name": r.parent,
				"qty": pending,
				"eta": when,
				"eta_source": source,
				"for_this_order": bool(this_order and r.sales_order == this_order),
				"sales_order": r.sales_order or None,
			}
		)
	return out


def requested(items, this_order=None):
	"""Open Purchase Material Request quantities not yet ordered: ``{item: [row]}``."""
	items = sorted(set(items))
	if not items:
		return {}
	rows = frappe.db.sql(
		f"""SELECT mri.parent, mri.item_code, mri.stock_qty, mri.qty, mri.ordered_qty,
		           mri.schedule_date, mri.sales_order
		      FROM `tabMaterial Request Item` mri
		      JOIN `tabMaterial Request` mr ON mr.name = mri.parent
		     WHERE mr.docstatus = 1
		       AND mr.material_request_type = 'Purchase'
		       AND mr.status NOT IN ({_placeholders(CLOSED_MR)})
		       AND mri.item_code IN ({_placeholders(items)})""",
		CLOSED_MR + tuple(items),
		as_dict=True,
	)
	out = {}
	for r in rows:
		pending = (_num(r.stock_qty) or _num(r.qty)) - _num(r.ordered_qty)
		if pending <= 1e-9:
			continue
		out.setdefault(r.item_code, []).append(
			{
				"doctype": "Material Request",
				"name": r.parent,
				"qty": pending,
				"eta": r.schedule_date,
				"eta_source": "requested by",
				"for_this_order": bool(this_order and r.sales_order == this_order),
				"sales_order": r.sales_order or None,
			}
		)
	return out


def in_production(items, this_order=None):
	"""Submitted Work Orders still to produce: ``{item: [row]}``.

	``started`` marks Work Orders with material already transferred. Only those cover a
	whole configured Item on this order. Not-started ones keep their parts reserved,
	which ``own_reservations`` adds back.
	"""
	items = sorted(set(items))
	if not items:
		return {}
	rows = frappe.db.sql(
		f"""SELECT name, production_item, qty, produced_qty, status, sales_order,
		           expected_delivery_date, planned_end_date, material_transferred_for_manufacturing
		      FROM `tabWork Order`
		     WHERE docstatus = 1
		       AND status IN ({_placeholders(OPEN_WO)})
		       AND production_item IN ({_placeholders(items)})""",
		OPEN_WO + tuple(items),
		as_dict=True,
	)
	out = {}
	for r in rows:
		pending = _num(r.qty) - _num(r.produced_qty)
		if pending <= 1e-9:
			continue
		out.setdefault(r.production_item, []).append(
			{
				"doctype": "Work Order",
				"name": r.name,
				"qty": pending,
				"eta": r.expected_delivery_date or r.planned_end_date,
				"eta_source": "work order",
				"for_this_order": bool(this_order and r.sales_order == this_order),
				"sales_order": r.sales_order or None,
				"started": r.status == "In Process" or _num(r.material_transferred_for_manufacturing) > 0,
			}
		)
	return out


def own_reservations(sales_order, warehouses=None):
	"""``{item: qty}`` this submitted Sales Order holds in Bin reservations.

	ERPNext reserves undelivered stock lines and packed items in ``reserved_qty``. It
	reserves submitted Work Orders' unissued components in
	``reserved_qty_for_production``. Both belong to this order, so they are added back
	before it is checked.

	A reservation sits on the row's own warehouse. With ``warehouses`` given, only
	reservations in those warehouses count, so a line shipping from another warehouse
	never frees stock that other orders hold in scope.
	"""
	if not sales_order or sales_order.docstatus != 1 or sales_order.status in ("Closed", "Completed"):
		return {}
	own = {}
	in_scope = set(warehouses) if warehouses is not None else None

	def add(item, qty, warehouse=None):
		if in_scope is not None and warehouse not in in_scope:
			return
		if item and qty > 0:
			own[item] = own.get(item, 0.0) + qty

	delivered_share = {}
	for row in sales_order.get("items") or []:
		cf = _num(row.get("conversion_factor")) or 1.0
		stock_qty = _num(row.get("stock_qty")) or _num(row.get("qty")) * cf
		pending = stock_qty - _num(row.get("delivered_qty")) * cf
		qty = _num(row.get("qty"))
		delivered_share[row.get("name")] = (_num(row.get("delivered_qty")) / qty) if qty else 0.0
		add(row.get("item_code"), pending, row.get("warehouse"))
	for packed in sales_order.get("packed_items") or []:
		share = delivered_share.get(packed.get("parent_detail_docname"), 0.0)
		add(packed.get("item_code"), _num(packed.get("qty")) * (1 - share), packed.get("warehouse"))
	rows = frappe.db.sql(
		"""SELECT woi.item_code, woi.required_qty, woi.transferred_qty, woi.source_warehouse
		     FROM `tabWork Order Item` woi
		     JOIN `tabWork Order` wo ON wo.name = woi.parent
		    WHERE wo.docstatus = 1 AND wo.sales_order = %s
		      AND wo.status NOT IN ('Completed', 'Closed', 'Stopped', 'Cancelled')""",
		(sales_order.name,),
		as_dict=True,
	)
	for r in rows:
		add(r.item_code, _num(r.required_qty) - _num(r.transferred_qty), r.get("source_warehouse"))
	return own
