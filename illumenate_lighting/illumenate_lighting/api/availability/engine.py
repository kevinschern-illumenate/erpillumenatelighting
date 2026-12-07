# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Allocation and verdicts for component availability. Pure Python: no Frappe.

Inputs are plain dicts so the rules are unit-tested without a site.

A **line** is ``{"key", "idx", "item_code", "qty", "kind", "label", "tree"}``. ``tree``
is the root node of the line's demand. A **node** is::

    {"item_code", "item_name", "qty", "uom", "stock": bool, "children": [node],
     "make_from": [node] | None, "label", "source", "source_ref"}

- ``qty`` is the whole line's need in the Item's stock UOM.
- A node with children is something we build (a configured Item, a bundle, a kit).
  Its finished stock is used first; only the rest is exploded into its children.
- A node without children is a component taken from free stock. ``make_from`` lists
  the per-unit BOM of a sub-assembly (e.g. black profile painted from silver). It is
  only used when the component itself runs short.
- ``stock`` False means the Item does not keep stock ("not tracked").

Supply is ``{item: [row]}`` per kind, each row ``{"doctype", "name", "qty", "eta",
"eta_source", "for_this_order", "overdue"}``. Rows are claimed in priority order:

1. purchase orders earmarked for this document, by ETA
2. other purchase orders, by ETA
3. work orders
4. earmarked material requests
5. other material requests

Each row is claimed once across the whole document, the same claim-walk as
``production_board.allocate``.

Statuses:

- Component: ``available``, ``incoming``, ``in_production``, ``requested``,
  ``short``, ``untracked``.
- Line: ``in_stock``, ``buildable``, ``in_production``, ``incoming``, ``requested``,
  ``short``, ``untracked`` (nothing on the line keeps stock), ``unknown``, plus ``units_ready`` (how many units can be built or shipped
  now).
"""

from __future__ import annotations

import math
from datetime import date, datetime

EPS = 1e-6

# Worst first: the line takes the worst status of its components.
COMPONENT_RANK = {
	"short": 0,
	"requested": 1,
	"incoming": 2,
	"in_production": 3,
	"available": 4,
	"untracked": 5,
}
LINE_FROM_COMPONENT = {
	"short": "short",
	"requested": "requested",
	"incoming": "incoming",
	"in_production": "in_production",
}
LINE_STATUSES = (
	"in_stock",
	"buildable",
	"in_production",
	"incoming",
	"requested",
	"short",
	"untracked",
	"unknown",
)
SUPPLY_STATUS = {"po": "incoming", "wo": "in_production", "mr": "requested"}


def as_date(value):
	if not value:
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value)[:10])


def iso(value):
	value = as_date(value)
	return value.isoformat() if value else None


def rnd(value):
	return round(float(value or 0), 6)


class Pools:
	"""Free stock, finished stock and claimable supply, consumed as lines are allocated."""

	def __init__(
		self,
		free=None,
		finished=None,
		incoming=None,
		requested=None,
		in_production=None,
		today=None,
		order=None,
	):
		# ``order`` is the Sales Order being allocated. Supply earmarked for it is claimed
		# first; supply earmarked for another order is never claimed. A row may also say
		# ``for_this_order`` directly (single-document callers).
		self.order = order
		self.free = {k: max(0.0, float(v or 0)) for k, v in (free or {}).items()}
		self.finished = {k: max(0.0, float(v or 0)) for k, v in (finished or {}).items()}
		self.today = as_date(today) or date.today()
		self.supply = {}
		for kind, rows_by_item in (("po", incoming), ("wo", in_production), ("mr", requested)):
			for item, rows in (rows_by_item or {}).items():
				for row in rows:
					entry = dict(row)
					entry["kind"] = kind
					entry["left"] = float(row.get("qty") or 0)
					entry["eta"] = as_date(row.get("eta"))
					self.supply.setdefault(item, []).append(entry)

	def mine(self, row):
		"""Supply earmarked for the order being allocated."""
		return bool(row.get("for_this_order") or (self.order and row.get("sales_order") == self.order))

	def foreign(self, row):
		"""Supply earmarked for some other order: promised to that customer."""
		return bool(row.get("sales_order")) and not self.mine(row)

	def _priority(self, row):
		mine = self.mine(row)
		kind_rank = {"po": 0, "wo": 2, "mr": 3}[row["kind"]]
		if row["kind"] == "po" and not mine:
			kind_rank = 1
		if row["kind"] == "mr" and not mine:
			kind_rank = 4
		return (kind_rank, row["eta"] or date.max, row.get("name") or "")

	def take(self, pool, item, qty):
		have = pool.get(item, 0.0)
		took = min(qty, have)
		if took > 0:
			pool[item] = have - took
		return took

	def claim(self, item, qty, only=None):
		"""Claim open supply for ``qty``; returns (covers, uncovered qty).

		``only(pools, row)`` limits which supply rows may be claimed.
		"""
		covers = []
		left = qty
		for row in sorted(self.supply.get(item, []), key=self._priority):
			if left <= EPS:
				break
			if row["left"] <= EPS or self.foreign(row) or (only and not only(self, row)):
				continue
			took = min(left, row["left"])
			row["left"] -= took
			left -= took
			overdue = bool(row["kind"] == "po" and row["eta"] and row["eta"] < self.today)
			covers.append(
				{
					"doctype": row.get("doctype"),
					"name": row.get("name"),
					"kind": row["kind"],
					"status": SUPPLY_STATUS[row["kind"]],
					"qty": rnd(took),
					"eta": iso(row["eta"]),
					"eta_source": row.get("eta_source"),
					"for_this_order": self.mine(row),
					"overdue": overdue,
				}
			)
		return covers, max(0.0, left)


def _component(node, need, path, pools, notes):
	"""Allocate one leaf component; returns its row for the component table."""
	item = node["item_code"]
	row = {
		"item_code": item,
		"item_name": node.get("item_name") or item,
		"uom": node.get("uom"),
		"need": rnd(need),
		"from_stock": 0.0,
		"made_from": None,
		"short": 0.0,
		"cover": [],
		"path": list(path),
		"status": "available",
		"source": node.get("source"),
	}
	if not node.get("stock", True):
		row["status"] = "untracked"
		notes.append({"code": "untracked_component", "item_code": item})
		return row
	# Free stock left when this line's turn came (after earlier lines and orders).
	row["free_then"] = rnd(pools.free.get(item, 0.0))
	took = pools.take(pools.free, item, need)
	row["from_stock"] = rnd(took)
	short = need - took
	if short > EPS and node.get("make_from"):
		made = _make_from(node, short, pools)
		if made:
			row["made_from"] = made
			short -= made["qty"]
	if short > EPS:
		covers, uncovered = pools.claim(item, short)
		row["cover"] = covers
		row["short"] = rnd(short)
		if uncovered > EPS:
			row["status"] = "short"
		else:
			row["status"] = min((c["status"] for c in covers), key=lambda status: COMPONENT_RANK[status])
	return row


def _make_from(node, short, pools):
	"""Cover a short sub-assembly from its own BOM components in free stock."""
	parts = [p for p in node["make_from"] if p.get("stock", True) and float(p.get("qty") or 0) > 0]
	if not parts:
		return None
	units = min(pools.free.get(p["item_code"], 0.0) / float(p["qty"]) for p in parts)
	units = min(short, units)
	# Count-UOM sub-assemblies are made whole; length-UOM ones may be fractional.
	if (node.get("whole") or False) and units != math.floor(units):
		units = math.floor(units)
	if units <= EPS:
		return None
	for p in parts:
		pools.take(pools.free, p["item_code"], units * float(p["qty"]))
	return {
		"qty": rnd(units),
		"items": [{"item_code": p["item_code"], "qty": rnd(units * float(p["qty"]))} for p in parts],
	}


def _started_here(pools, row):
	return row["kind"] == "wo" and pools.mine(row) and row.get("started")


def _walk(node, factor, path, pools, rows, notes, finished, building):
	need = float(node.get("qty") or 0) * factor
	if need <= EPS:
		return
	children = node.get("children") or []
	if not children:
		rows.append(_component(node, need, path, pools, notes))
		return
	label = node.get("label") or node.get("item_code") or node.get("item_name")
	remaining = need
	if node.get("stock") and node.get("item_code"):
		took = pools.take(pools.finished, node["item_code"], remaining)
		took += pools.take(pools.free, node["item_code"], remaining - took)
		if took > EPS:
			finished.append({"item_code": node["item_code"], "qty": rnd(took), "label": label})
			remaining -= took
	if remaining > EPS and node.get("item_code"):
		# A Work Order for this order already has its parts on the bench.
		covers, left = pools.claim(node["item_code"], remaining, only=_started_here)
		if covers:
			building.append({"item_code": node["item_code"], "label": label, "cover": covers})
			remaining = left
	if remaining <= EPS:
		return
	scale = factor * (remaining / need)
	for child in children:
		_walk(child, scale, [*path, label], pools, rows, notes, finished, building)


def _units_ready(line_qty, rows, finished_total_ratio):
	"""Whole units buildable or shippable now (finished stock plus free components)."""
	if line_qty <= EPS:
		return 0
	tracked = [r for r in rows if r["status"] != "untracked" and r["need"] > EPS]
	if not tracked:
		return math.floor(line_qty + EPS)
	ratio = min((r["from_stock"] + ((r["made_from"] or {}).get("qty") or 0)) / r["need"] for r in tracked)
	ratio = min(1.0, ratio)
	# Finished units were taken off before exploding, so the components cover the rest.
	ready = finished_total_ratio * line_qty + ratio * (1 - finished_total_ratio) * line_qty
	return math.floor(ready + EPS)


def allocate_line(line, pools):
	"""Allocate one line against the shared pools; returns the line result."""
	tree = line.get("tree")
	qty = float(line.get("qty") or 0)
	base = {
		"key": line.get("key"),
		"idx": line.get("idx"),
		"item_code": line.get("item_code"),
		"item_name": line.get("item_name"),
		"qty": qty,
		"kind": line.get("kind") or "other",
		"label": line.get("label"),
		"source": (tree or {}).get("source"),
		"source_ref": (tree or {}).get("source_ref"),
		"warnings": list(line.get("warnings") or []),
	}
	if not tree:
		return {
			**base,
			"status": "unknown",
			"units_ready": 0,
			"eta": None,
			"overdue": False,
			"components": [],
			"finished": [],
			"building": [],
			"notes": [],
		}
	if "order" in line:
		pools.order = line["order"]
	rows, notes, finished, building = [], [], [], []
	_walk(tree, 1.0, [], pools, rows, notes, finished, building)
	tree_qty = float(tree.get("qty") or 0)
	finished_ratio = 0.0
	if finished and tree_qty > EPS:
		top = [f for f in finished if f["item_code"] == tree.get("item_code")]
		finished_ratio = min(1.0, sum(f["qty"] for f in top) / tree_qty)

	building_covers = [c for b in building for c in b["cover"]]
	if not rows and not building and finished:
		status = "in_stock"
	elif rows and all(r["status"] == "untracked" for r in rows) and not finished and not building:
		status = "untracked"
	else:
		worst = min((r["status"] for r in rows), key=lambda s: COMPONENT_RANK[s], default="available")
		status = LINE_FROM_COMPONENT.get(worst, "buildable")
		if status == "buildable" and building:
			status = "in_production"
		elif status == "buildable" and not tree.get("children") and not any(r["made_from"] for r in rows):
			# A plain stock line covered by its own free stock ships as is: nothing to build.
			status = "in_stock"
	etas = [as_date(c["eta"]) for r in rows for c in r["cover"] if c.get("eta")]
	etas += [as_date(c["eta"]) for c in building_covers if c.get("eta")]
	eta = None
	if status in ("incoming", "in_production", "requested") and etas:
		eta = max(etas)
	overdue = any(c.get("overdue") for r in rows for c in r["cover"])
	units = qty if status in ("in_stock", "buildable") else _units_ready(qty, rows, finished_ratio)
	return {
		**base,
		"status": status,
		"units_ready": math.floor(units + EPS),
		"eta": iso(eta),
		"overdue": overdue,
		"components": rows,
		"finished": finished,
		"building": building,
		"notes": notes,
	}


def shortages(lines):
	"""Document-wide shortage list: one row per item, shared demand netted once."""
	by_item = {}
	for line in lines:
		for row in line.get("components") or []:
			if row["short"] <= EPS:
				continue
			entry = by_item.setdefault(
				row["item_code"],
				{
					"item_code": row["item_code"],
					"item_name": row["item_name"],
					"uom": row["uom"],
					"short": 0.0,
					"uncovered": 0.0,
					"cover": [],
					"lines": [],
					"status": "available",
				},
			)
			entry["short"] = rnd(entry["short"] + row["short"])
			covered = sum(c["qty"] for c in row["cover"])
			entry["uncovered"] = rnd(entry["uncovered"] + max(0.0, row["short"] - covered))
			entry["cover"].extend(row["cover"])
			if line.get("idx") not in entry["lines"]:
				entry["lines"].append(line.get("idx"))
			if COMPONENT_RANK[row["status"]] < COMPONENT_RANK[entry["status"]]:
				entry["status"] = row["status"]
	out = list(by_item.values())
	out.sort(key=lambda e: (COMPONENT_RANK[e["status"]], e["item_code"]))
	return out


def summarise(lines, build_days=0, today=None):
	"""Counts per status, the parts ETA, and an indicative ship date."""
	counts = {s: 0 for s in LINE_STATUSES}
	for line in lines:
		counts[line["status"]] = counts.get(line["status"], 0) + 1
	waiting = [line for line in lines if line["status"] in ("incoming", "in_production", "requested")]
	blocked = counts["short"] or counts["unknown"]
	parts_eta = None
	if waiting and not blocked:
		dates = [as_date(line["eta"]) for line in waiting]
		parts_eta = None if any(d is None for d in dates) else max(dates)
	today = as_date(today) or date.today()
	est_ship = None
	if not blocked and lines:
		start = max(today, parts_eta) if parts_eta else today
		if not waiting or parts_eta:
			est_ship = add_business_days(start, int(build_days or 0))
	return {
		"lines": len(lines),
		**counts,
		"parts_eta": iso(parts_eta),
		"est_ship": iso(est_ship),
		"overdue": any(line.get("overdue") for line in lines),
	}


def add_business_days(start, days):
	current = as_date(start)
	added = 0
	while added < days:
		current = date.fromordinal(current.toordinal() + 1)
		if current.weekday() < 5:
			added += 1
	return current


def evaluate(lines, pools, build_days=0, today=None):
	"""Allocate every line in the order given; returns lines, shortages and summary."""
	results = [allocate_line(line, pools) for line in lines]
	return {
		"lines": results,
		"shortages": shortages(results),
		"summary": summarise(results, build_days=build_days, today=today or pools.today),
	}
