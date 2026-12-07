# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Dealer-safe availability on the portal (PDR 5.9, WP 7.6).

Gated by ilL-Production-Settings > Availability > "Show Build Availability on Portal"
(``availability_portal_enabled``). The schedule stock result keeps every existing key;
this module only adds:

- per line: ``status``, ``eta`` (Monday of the week) and ``eta_label``;
- per short component and per schedule shortage: ``status`` and ``eta_label``;
- on the result: ``parts_eta_label`` when every waiting line has a date.

Dealers never see a supplier, a Purchase Order or Material Request name, an earmark, or
another customer's demand. Supply earmarked for a Sales Order is not offered to a
schedule at all. Dates get the portal buffer and are rounded to the week.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import flt, getdate

import illumenate_lighting.illumenate_lighting.api.availability.engine as engine
import illumenate_lighting.illumenate_lighting.api.availability.scope as scope
import illumenate_lighting.illumenate_lighting.api.availability.supply as supply

DEFAULT_BUFFER_DAYS = 5
DATED = ("incoming", "in_production")
# Keys this module may add; the privacy test checks nothing else appears.
ADDED_KEYS = ("status", "eta", "eta_label", "parts_eta_label")


def _setting(field, default=None):
	try:
		return frappe.db.get_single_value(scope.SETTINGS, field)
	except Exception:
		return default


def enabled():
	"""True only when the portal switch is explicitly on."""
	return _setting("availability_portal_enabled") in (1, "1", True)


def buffer_days():
	value = _setting("availability_portal_eta_buffer_days")
	try:
		return max(0, int(value)) if value not in (None, "") else DEFAULT_BUFFER_DAYS
	except (TypeError, ValueError):
		return DEFAULT_BUFFER_DAYS


def week_of(eta, buffer, today):
	"""Monday of the week the parts should be here, after the buffer, never in the past."""
	when = engine.as_date(eta)
	if not when:
		return None
	when = max(when + timedelta(days=buffer), engine.as_date(today))
	return when - timedelta(days=when.weekday())


def eta_label(status, week):
	if status in DATED and week:
		return _("Parts expected week of {0}").format(f"{week:%b} {week.day}")
	if status in DATED or status == "requested":
		return _("Parts requested; we will confirm the date")
	if status == "short":
		return _("Parts not yet on order; we will confirm the lead time")
	return None


def _open_to_all(rows_by_item):
	"""Supply not earmarked for any Sales Order: the only supply a schedule may count on."""
	out = {}
	for item, rows in (rows_by_item or {}).items():
		kept = [r for r in rows if not r.get("sales_order")]
		if kept:
			out[item] = kept
	return out


def annotate_schedule(line_specs, stock_map, result, today=None):
	"""Add dealer status and week-rounded ETAs to ``batch_stock_for_schedule_lines`` output.

	``stock_map`` is the free stock the existing result was built from, so the two agree
	on what is in stock; the engine only adds which open supply covers the rest.
	"""
	codes = sorted({c[1] for spec in line_specs for c in spec.get("components") or []})
	if not codes:
		return result
	stock_flags = {
		row.name: row.is_stock_item
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", codes]},
			fields=["name", "is_stock_item"],
			limit_page_length=0,
		)
	}
	today = getdate(today) if today else getdate()
	pools = engine.Pools(
		free=stock_map,
		incoming=_open_to_all(supply.incoming(codes)),
		requested=_open_to_all(supply.requested(codes)),
		today=today,
	)
	buffer = buffer_days()
	by_item = {}
	waiting_weeks = []
	undated = False
	for spec in line_specs:
		line = (result.get("lines") or {}).get(spec["key"])
		components = spec.get("components") or []
		if not line or not components or line.get("availability") == "unknown":
			continue
		qty = flt(spec.get("qty")) or 1
		children = [
			{
				"item_code": item,
				"item_name": item,
				"qty": flt(per_unit) * qty,
				"uom": uom,
				"stock": bool(stock_flags.get(item, 1)),
			}
			for _type, item, per_unit, uom in components
		]
		allocated = engine.allocate_line(
			{"key": spec["key"], "qty": qty, "tree": {"item_code": None, "qty": 1, "children": children}},
			pools,
		)
		status = allocated["status"]
		week = week_of(allocated["eta"], buffer, today)
		line["status"] = status
		line["eta"] = week.isoformat() if week else None
		line["eta_label"] = eta_label(status, week)
		if status in (*DATED, "requested", "short"):
			if week and status in DATED:
				waiting_weeks.append(week)
			else:
				undated = True
		# Component rows come back in the same order as the line's ``items`` (a zero-qty
		# component has no row, so a count mismatch skips the per-component labels).
		entries = line.get("items") or []
		pairs = zip(entries, allocated["components"], strict=False)
		if len(entries) != len(allocated["components"]):
			pairs = ()
		for entry, row in pairs:
			if entry.get("is_sufficient") or row["status"] in ("available", "untracked"):
				continue
			row_week = week_of(
				max((c["eta"] for c in row["cover"] if c.get("eta")), default=None), buffer, today
			)
			entry["status"] = row["status"]
			entry["eta_label"] = eta_label(row["status"], row_week)
			worst = by_item.get(row["item_code"])
			if worst is None or engine.COMPONENT_RANK[row["status"]] < engine.COMPONENT_RANK[worst[0]]:
				by_item[row["item_code"]] = (row["status"], row_week)
			elif worst[0] == row["status"] and row_week and (not worst[1] or row_week > worst[1]):
				by_item[row["item_code"]] = (row["status"], row_week)
	for shortage in result.get("shortages") or []:
		found = by_item.get(shortage.get("item_code"))
		if found:
			shortage["status"] = found[0]
			shortage["eta_label"] = eta_label(*found)
	if waiting_weeks and not undated:
		result["parts_eta_label"] = eta_label("incoming", max(waiting_weeks))
	return result
