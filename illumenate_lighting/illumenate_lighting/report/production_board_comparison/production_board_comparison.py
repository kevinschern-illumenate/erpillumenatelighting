# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Production Board: the current shortage rule next to the availability engine (PDR WP 7.5).

For the parallel run before ilL-Production-Settings > Availability > Production Board
Shortages is switched to "Availability engine". Each open order is shown with the board
status, short parts, parts not on a PO and parts ETA under both rules. Nothing is
written. Stage overrides are left out so the rules themselves are compared.
"""

from datetime import date

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.api import build_points
from illumenate_lighting.illumenate_lighting.api import production_board as pb


def execute(filters=None):
	filters = frappe._dict(filters or {})
	engine_ran, rows = compare()
	if filters.get("only_differences", 1) not in (0, "0"):
		rows = [row for row in rows if row["differs"]]
	message = None
	if not engine_ran:
		message = _(
			"The availability engine could not run (is the stock scope set under Availability in "
			"ilL-Production-Settings?), so only the current rule is shown."
		)
	return get_columns(), rows, message, None, get_summary(rows, engine_ran)


def get_columns():
	def col(label, fieldname, fieldtype="Data", width=140, **extra):
		return {"label": label, "fieldname": fieldname, "fieldtype": fieldtype, "width": width, **extra}

	return [
		col(_("Sales Order"), "sales_order", "Link", 200, options="Sales Order"),
		col(_("Customer"), "customer", width=160),
		col(_("Ship Date"), "esd", "Date", 100),
		col(_("Work Orders"), "work_orders", "Int", 90),
		col(_("Status (current)"), "current_status", width=140),
		col(_("Status (engine)"), "engine_status", width=140),
		col(_("ETA (current)"), "current_eta", "Date", 110),
		col(_("ETA (engine)"), "engine_eta", "Date", 110),
		col(_("Short (current)"), "current_short", width=240),
		col(_("Short (engine)"), "engine_short", width=240),
		col(_("No PO (current)"), "current_no_po", width=180),
		col(_("No PO (engine)"), "engine_no_po", width=180),
		col(_("What differs"), "why", width=200),
	]


def _short_text(gap):
	return ", ".join(f"{item} {qty:g}" for item, qty in sorted(gap["short"].items()))


def compare():
	"""``(engine ran, rows)`` for every open order the board shows, in board order."""
	orders = pb.open_orders()
	names = [o.name for o in orders]
	wos = pb.work_orders_for(names)
	by_order = {}
	for w in wos:
		by_order.setdefault(w.sales_order, []).append(w)

	def esd_of(order):
		return pb.as_date(order.get("ill_estimated_ship_date") or order.get("delivery_date"))

	ranked = sorted(orders, key=lambda o: (esd_of(o) or date.max, o.name))
	current = pb.current_shortages([o.name for o in ranked], wos)
	try:
		engine = pb.engine_shortages()
	except Exception:
		frappe.log_error(title="Production board comparison: engine failed", message=frappe.get_traceback())
		engine = None
	painting = pb.paint_jobs(names, build_points.settings().get("paint_supplier_group"))
	unbuilt = pb.missing_work_orders(names, wos)

	rows = []
	for order in ranked:
		plain = dict(order)
		plain.pop(pb.OVERRIDE_FIELD, None)
		mine = by_order.get(order.name, [])
		paint = bool(painting.get(order.name))
		missing_wo = bool(unbuilt.get(order.name))
		old = current.get(order.name) or pb.EMPTY_GAP
		old_status = pb.order_status(plain, mine, bool(old["short"]), paint, missing_wo)
		row = {
			"sales_order": order.name,
			"customer": order.get("customer_name") or order.get("customer"),
			"esd": esd_of(order),
			"work_orders": len(mine),
			"current_status": pb.LABELS.get(old_status, old_status),
			"current_eta": old["eta"],
			"current_short": _short_text(old),
			"current_no_po": ", ".join(old["no_po"]),
			"differs": False,
			"why": "",
		}
		if engine is not None:
			new = engine.get(order.name) or pb.EMPTY_GAP
			new_status = pb.order_status(plain, mine, bool(new["short"]), paint, missing_wo)
			row.update(
				{
					"engine_status": pb.LABELS.get(new_status, new_status),
					"engine_eta": new["eta"],
					"engine_short": _short_text(new),
					"engine_no_po": ", ".join(new["no_po"]),
				}
			)
			why = []
			if old_status != new_status:
				why.append(_("status"))
			if old["eta"] != new["eta"]:
				why.append(_("ETA"))
			if set(old["short"]) != set(new["short"]):
				why.append(_("short parts"))
			if set(old["no_po"]) != set(new["no_po"]):
				why.append(_("parts not on a PO"))
			row["differs"] = bool(why)
			row["why"] = ", ".join(why)
		rows.append(row)
	return engine is not None, rows


def get_summary(rows, engine_ran):
	if not engine_ran:
		return []
	return [
		{"label": _("Orders listed"), "value": len(rows), "datatype": "Int", "indicator": "Blue"},
		{
			"label": _("Status differs"),
			"value": sum(1 for r in rows if r.get("current_status") != r.get("engine_status")),
			"datatype": "Int",
			"indicator": "Red",
		},
		{
			"label": _("ETA differs"),
			"value": sum(1 for r in rows if r.get("current_eta") != r.get("engine_eta")),
			"datatype": "Int",
			"indicator": "Orange",
		},
	]
