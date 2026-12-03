# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Evaluate one Quotation or Sales Order: explode, read supply, allocate, shape.

The response shape is shared by the desk Availability tab and, later, the portal:
``{"as_of", "basis", "availability", "scope", "summary", "lines", "shortages",
"warnings"}``.
"""

import frappe
from frappe.utils import getdate, now_datetime

import illumenate_lighting.illumenate_lighting.api.availability.engine as engine
import illumenate_lighting.illumenate_lighting.api.availability.scope as scope
import illumenate_lighting.illumenate_lighting.api.availability.structure as structure
import illumenate_lighting.illumenate_lighting.api.availability.supply as supply

SETTINGS = scope.SETTINGS
DEFAULT_BUILD_DAYS = 3


def build_days():
	try:
		value = frappe.db.get_single_value(SETTINGS, "availability_build_days")
	except Exception:
		return DEFAULT_BUILD_DAYS
	if value in (None, ""):
		return DEFAULT_BUILD_DAYS
	try:
		return max(0, int(value))
	except (TypeError, ValueError):
		return DEFAULT_BUILD_DAYS


def _codes(lines):
	"""(component codes, built codes): leaves and make-from parts vs nodes with children."""
	leaves, built = set(), set()

	def visit(node):
		if node.get("children"):
			if node.get("item_code"):
				built.add(node["item_code"])
			for child in node["children"]:
				visit(child)
			return
		leaves.add(node["item_code"])
		for part in node.get("make_from") or []:
			leaves.add(part["item_code"])

	for line in lines:
		if line.get("tree"):
			visit(line["tree"])
	return leaves, built


def _priority(doc):
	if doc.doctype == "Sales Order":
		fallback = getdate(doc.get("delivery_date")) if doc.get("delivery_date") else None

		def key(line):
			when = line.get("delivery_date") or fallback
			return (getdate(when) if when else getdate("9999-12-31"), line.get("idx") or 0)

		return key
	return lambda line: line.get("idx") or 0


def _mine_or_open(rows_by_item, this_order):
	"""Drop supply earmarked for another order; it is promised to that customer."""
	out = {}
	for item, rows in rows_by_item.items():
		kept = [r for r in rows if r.get("for_this_order") or not r.get("sales_order")]
		if kept:
			out[item] = kept
	return out


def _unknown(doc, lines, reason):
	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"as_of": str(now_datetime()),
		"basis": "free",
		"availability": "unknown",
		"reason": reason,
		"scope": None,
		"summary": engine.summarise([{"status": "unknown"} for _line in lines]),
		"lines": [
			{
				"key": line["key"],
				"rows": line.get("rows"),
				"idx": line.get("idx"),
				"item_code": line.get("item_code"),
				"item_name": line.get("item_name"),
				"qty": line.get("qty"),
				"kind": line.get("kind"),
				"status": "unknown",
				"components": [],
			}
			for line in lines
		],
		"shortages": [],
		"warnings": [],
	}


def evaluate(doc, today=None):
	"""Availability for ``doc`` on the free-stock basis (PDR 5.5)."""
	lines, catalog = structure.explode(doc)
	try:
		warehouses = scope.stock_warehouses()
		finished_warehouses = scope.finished_goods_warehouses()
	except scope.StockScopeUnavailable:
		return _unknown(doc, lines, "scope")

	this_order = doc.name if doc.doctype == "Sales Order" and doc.docstatus == 1 else None
	leaves, built = _codes(lines)
	own = supply.own_reservations(doc, warehouses) if this_order else {}
	stock_bins = supply.bins(leaves | built, warehouses)
	finished_bins = supply.bins(built, finished_warehouses) if built and finished_warehouses else {}
	free = supply.free_stock(stock_bins, own)
	today = getdate(today) if today else getdate()
	pools = engine.Pools(
		free=free,
		finished=supply.free_stock(finished_bins),
		incoming=_mine_or_open(supply.incoming(leaves, this_order), this_order),
		requested=_mine_or_open(supply.requested(leaves, this_order), this_order),
		in_production=_mine_or_open(supply.in_production(leaves | built, this_order), this_order),
		today=today,
	)
	ordered = sorted(lines, key=_priority(doc))
	result = engine.evaluate(ordered, pools, build_days=build_days(), today=today)

	by_key = {line["key"]: line for line in lines}
	for line in result["lines"]:
		source = by_key.get(line["key"]) or {}
		line["rows"] = source.get("rows")
		line["uom"] = source.get("uom")
		for row in line["components"]:
			bin_row = stock_bins.get(row["item_code"])
			row["on_hand"] = engine.rnd(bin_row["actual"]) if bin_row else 0.0
			row["free"] = engine.rnd(free.get(row["item_code"], 0.0))
	result["lines"].sort(key=lambda line: line.get("idx") or 0)

	warnings, seen = [], set()
	for line in result["lines"]:
		for note in line.get("notes", []) + line.get("warnings", []):
			key = (note.get("code"), note.get("item_code") or note.get("bom"), line.get("idx"))
			if note.get("code") == "untracked_component":
				key = (note["code"], note["item_code"])
			if key in seen:
				continue
			seen.add(key)
			warnings.append(
				{**note, "line": line.get("idx"), "item_name": _name(catalog, note.get("item_code"))}
			)

	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"as_of": str(now_datetime()),
		"basis": "free",
		"availability": "known",
		"scope": {"warehouses": warehouses, "finished_goods_warehouses": finished_warehouses},
		**result,
		"warnings": warnings,
	}


def _name(catalog, code):
	if not code:
		return None
	return (catalog.items.get(code) or {}).get("item_name") or code
