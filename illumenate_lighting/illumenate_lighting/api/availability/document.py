# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Evaluate one Quotation or Sales Order: explode, read supply, allocate, shape.

The response shape is shared by the desk Availability tab and, later, the portal:
``{"as_of", "basis", "availability", "scope", "summary", "lines", "shortages",
"warnings"}``.
"""

from datetime import date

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


BASES = ("free", "queue")
FAR = date.max


def open_orders(exclude=None):
	"""Submitted Sales Orders ERPNext still reserves stock for, earliest delivery first."""
	names = frappe.get_all(
		"Sales Order",
		filters={
			"docstatus": 1,
			"status": ["not in", list(supply.NOT_RESERVING)],
			"per_delivered": ["<", 100],
		},
		pluck="name",
		order_by="delivery_date asc, transaction_date asc, name asc",
		limit_page_length=0,
	)
	return [frappe.get_doc("Sales Order", name) for name in names if name != exclude]


def _order_of(doc):
	"""The Sales Order whose earmarked supply this document may claim."""
	return doc.name if doc.doctype == "Sales Order" and doc.docstatus == 1 else None


def _line_key(doc, rank, basis):
	"""Priority of a document's lines: due date, then document, then row.

	On the queue basis only orders ERPNext reserves for are placed by due date; quotes,
	drafts and held orders come after every open order.
	"""
	dated = doc.doctype == "Sales Order" and (basis == "free" or supply.reserving(doc))
	fallback = doc.get("delivery_date")

	def key(line):
		when = (line.get("delivery_date") or fallback) if dated else None
		return (getdate(when) if when else FAR, rank, line.get("idx") or 0)

	return key


def _unknown(doc, lines, reason, basis="free"):
	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"as_of": str(now_datetime()),
		"basis": basis,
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


def evaluate(doc, today=None, basis="free"):
	"""Availability for ``doc``.

	- ``free``: this document alone against free stock (PDR 5.5). The default.
	- ``queue``: every open Sales Order is allocated first by due date, so stock
	  promised to orders due earlier is not counted twice (PDR "after open orders").
	"""
	if basis not in BASES:
		frappe.throw(frappe._("Unknown availability basis {0}").format(basis))
	docs = [doc]
	if basis == "queue":
		ahead = open_orders(exclude=doc.name)
		docs = [*ahead, doc]
	return evaluate_many(docs, today=today, basis=basis)[doc.name]


def evaluate_open_orders(today=None):
	"""Queue-basis results for every open Sales Order: ``{name: (doc, result)}``."""
	docs = open_orders()
	results = evaluate_many(docs, today=today, basis="queue") if docs else {}
	return {doc.name: (doc, results[doc.name]) for doc in docs}


def evaluate_many(docs, today=None, basis="free"):
	"""Allocate the lines of ``docs`` over one shared set of pools.

	Returns ``{doc.name: result}``. Lines are allocated by due date (see
	``_line_key``), each claiming supply earmarked for its own order first.
	"""
	catalog = structure.Catalog()
	exploded = []
	for rank, doc in enumerate(docs):
		lines, _catalog = structure.explode(doc, catalog)
		order = _order_of(doc)
		key = _line_key(doc, rank, basis)
		for line in lines:
			line["order"] = order
			line["_doc"] = doc.name
			line["_sort"] = key(line)
		exploded.append((doc, lines))
	try:
		warehouses = scope.stock_warehouses()
		finished_warehouses = scope.finished_goods_warehouses()
	except scope.StockScopeUnavailable:
		return {doc.name: _unknown(doc, lines, "scope", basis) for doc, lines in exploded}

	all_lines = [line for _doc, lines in exploded for line in lines]
	leaves, built = _codes(all_lines)
	own = supply.own_reservations_for(docs, warehouses)
	stock_bins = supply.bins(leaves | built, warehouses)
	finished_bins = supply.bins(built, finished_warehouses) if built and finished_warehouses else {}
	free = supply.free_stock(stock_bins, own)
	today = getdate(today) if today else getdate()
	pools = engine.Pools(
		free=free,
		finished=supply.free_stock(finished_bins),
		incoming=supply.incoming(leaves),
		requested=supply.requested(leaves),
		in_production=supply.in_production(leaves | built),
		today=today,
	)
	allocated = {}
	position = {}
	for number, line in enumerate(sorted(all_lines, key=lambda line: line["_sort"])):
		result = engine.allocate_line(line, pools)
		result["rows"] = line.get("rows")
		result["uom"] = line.get("uom")
		for row in result["components"]:
			bin_row = stock_bins.get(row["item_code"])
			row["on_hand"] = engine.rnd(bin_row["actual"]) if bin_row else 0.0
			row["free"] = engine.rnd(free.get(row["item_code"], 0.0))
		allocated.setdefault(line["_doc"], []).append(result)
		position.setdefault(line["_doc"], []).append(number)

	days = build_days()
	scope_info = {"warehouses": warehouses, "finished_goods_warehouses": finished_warehouses}
	out = {}
	for doc, _lines in exploded:
		results = sorted(allocated.get(doc.name, []), key=lambda line: line.get("idx") or 0)
		first = min(position.get(doc.name) or [len(all_lines)])
		ahead = sorted({d for d, numbers in position.items() if d != doc.name and min(numbers) < first})
		out[doc.name] = {
			"doctype": doc.doctype,
			"name": doc.name,
			"as_of": str(now_datetime()),
			"basis": basis,
			"availability": "known",
			"scope": scope_info,
			"ahead": ahead if basis == "queue" else [],
			"lines": results,
			"shortages": engine.shortages(results),
			"summary": engine.summarise(results, build_days=days, today=today),
			"warnings": _warnings(results, catalog),
		}
	return out


def _warnings(lines, catalog):
	warnings, seen = [], set()
	for line in lines:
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
	return warnings


def _name(catalog, code):
	if not code:
		return None
	return (catalog.items.get(code) or {}).get("item_name") or code
