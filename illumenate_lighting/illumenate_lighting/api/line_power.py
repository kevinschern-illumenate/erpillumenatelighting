# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Spec and load under LED Tape / COB / Neon / Sheet and configured rows (Quotation, Sales Order).

A row ordering a catalog tape, neon or sheet Item (not a configured build) carries its
spec's input voltage, W/ft (or W/sq ft) and max run, the row's length (or area) worked
out from its quantity and UOM, and the resulting load in watts. The print formats show
these under the item; the desk shows them in the row, a Load (W) column and a panel
under the Items grid.

Specs are found by Item: ``ilL-Spec-LED Tape`` is named by its Item, and
``ilL-Spec-LED-Sheet`` links one. A variant never borrows its template's spec: one
template covers outputs from 0.8 to 14.4 W/ft, so its values would misstate the load.
The Item's *current* group decides whether a missing spec is worth a note; the group
copied onto old rows is not trusted (sheets once sat in "LED Tape").

A row ordering a configured build (fixture, tape/neon, LED sheet or group) carries the
build's input voltage, W/ft or W/sq ft, max run and length, and a load of qty x the
build's watts, read from the build and its tape or sheet spec (``resolve_builds``). The
spec link points at the build.

These are derived values: schedule sync, build links and commercial lineage ignore
them, and ``ill_total_watts`` (configured builds) is left alone.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint

from illumenate_lighting.illumenate_lighting.api.line_power_math import (
	FAMILY_SHEET,
	FAMILY_TAPE,
	LP_FIELDS,
	MM_PER_FT,
	compute_configured,
	compute_row,
	document_total_watts,
)

TAPE_SPEC = "ilL-Spec-LED Tape"
SHEET_SPEC = "ilL-Spec-LED-Sheet"
LED_GROUPS = ("LED Tape", "COB Tape", "LED Neon", "LED Sheet")
CHILD_DOCTYPES = {"Quotation": "Quotation Item", "Sales Order": "Sales Order Item"}
# A row carrying any of these orders a configured build, which has its own watts.
CONFIGURED_FIELDS = (
	"ill_configured_fixture",
	"ill_configured_tape_neon",
	"ill_configured_led_sheet",
	"ill_configured_group",
	"ill_configured_product",
)
ROW_INPUTS = ("item_code", "qty", "uom", "conversion_factor", "stock_uom", "is_alternative")
FIXTURE = "ilL-Configured-Fixture"
TAPE_NEON = "ilL-Configured-Tape-Neon"
LED_SHEET = "ilL-Configured-LED-Sheet"
GROUP = "ilL-Configured-Group"
TAPE_OFFERING = "ilL-Rel-Tape Offering"
# Row link → build doctype, most specific first: a group row may also name a member.
BUILD_LINKS = (
	("ill_configured_group", GROUP),
	("ill_configured_led_sheet", LED_SHEET),
	("ill_configured_tape_neon", TAPE_NEON),
	("ill_configured_fixture", FIXTURE),
)
# Build fields read, when the doctype has them (older sites may lack some).
BUILD_FIELDS = {
	FIXTURE: (
		"name",
		"total_watts",
		"tape_offering",
		"manufacturable_overall_length_mm",
		"max_run_ft_effective",
		"override_max_run_ft_enabled",
		"override_max_run_ft",
		# Parallel tape strips sealed on a multi-strip build: its W/ft is tape W/ft x strips.
		"tape_strip_count",
	),
	TAPE_NEON: (
		"name",
		"total_watts",
		"watts_per_foot",
		"tape_spec",
		"tape_offering",
		"manufacturable_length_mm",
		"override_max_run_ft_enabled",
		"override_max_run_ft",
	),
	LED_SHEET: ("name", "total_system_watts", "total_coverage_sqft", "sheet_spec"),
	GROUP: ("name", "build_snapshot_json"),
}
CONFIGURED_ROW_INPUTS = ("ill_total_watts", "ill_configured_product_doctype")
TAPE_FIELDS = (
	"name",
	"input_voltage",
	"watts_per_foot",
	"voltage_drop_max_run_length_ft",
	"max_run_single_feed_ft",
	"max_run_double_feed_ft",
)
SHEET_FIELDS = (
	"name",
	"item",
	"input_voltage",
	"sheet_area_sqft",
	"sheet_width_ft",
	"sheet_height_ft",
	"watts_per_sqft",
	"total_sheet_watts",
	"max_sqft_per_100w",
	"max_panels_per_feed",
)
MAX_PREVIEW_ROWS = 500
# Frappe creates these columns NOT NULL; the backfill writes 0 where a value is unset.
NUMERIC_FIELDTYPES = ("Check", "Int", "Currency", "Float", "Percent")
MAX_LOGGED_PARENTS = 50


# ═══════════════════════════════════════════════════════════════════════
# SPEC RESOLUTION
# ═══════════════════════════════════════════════════════════════════════


def _tape_spec(record) -> dict:
	return {
		"family": FAMILY_TAPE,
		"spec_doctype": TAPE_SPEC,
		"spec_name": record.get("name"),
		"input_voltage": record.get("input_voltage"),
		"watts_per_foot": record.get("watts_per_foot"),
		# The configurator's run limit; single-feed max where that is unset.
		"max_run_ft": record.get("voltage_drop_max_run_length_ft") or record.get("max_run_single_feed_ft"),
		"max_run_double_ft": record.get("max_run_double_feed_ft"),
	}


def _sheet_spec(record) -> dict:
	spec = {key: record.get(key) for key in SHEET_FIELDS if key not in ("name", "item")}
	spec.update(
		{
			"family": FAMILY_SHEET,
			"spec_doctype": SHEET_SPEC,
			"spec_name": record.get("name"),
		}
	)
	return spec


def resolve_specs(item_codes) -> dict[str, dict]:
	"""``{item_code: {"spec": dict | None, "tape_like": bool, "stock_uom": str}}``.

	Three queries for any number of Items: the Items, their tape specs, their sheet specs.
	"""
	codes = sorted({code for code in item_codes or [] if code})
	if not codes:
		return {}
	items = {
		row.get("name"): row
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", codes]},
			fields=["name", "item_group", "stock_uom"],
		)
	}
	tape = {
		row.get("name"): row
		for row in frappe.get_all(TAPE_SPEC, filters={"name": ["in", codes]}, fields=list(TAPE_FIELDS))
	}
	sheet: dict = {}
	for row in frappe.get_all(
		SHEET_SPEC,
		filters={"item": ["in", codes]},
		fields=list(SHEET_FIELDS),
		order_by="is_active desc, modified desc",
	):
		sheet.setdefault(row.get("item"), row)

	resolved = {}
	for code in codes:
		item = items.get(code) or {}
		spec = None
		if code in sheet:
			spec = _sheet_spec(sheet[code])
		elif code in tape:
			spec = _tape_spec(tape[code])
		resolved[code] = {
			"spec": spec,
			"tape_like": item.get("item_group") in LED_GROUPS,
			"stock_uom": item.get("stock_uom"),
		}
	return resolved


# ═══════════════════════════════════════════════════════════════════════
# CONFIGURED BUILDS
# ═══════════════════════════════════════════════════════════════════════


def build_link(row) -> tuple[str, str] | None:
	"""``(doctype, name)`` of the configured build a (non-supply) row orders, or ``None``."""
	if not row.get("item_code") or cint(row.get("ill_is_power_supply_line")):
		return None
	for field, doctype in BUILD_LINKS:
		if row.get(field):
			return doctype, row.get(field)
	doctype = row.get("ill_configured_product_doctype")
	if row.get("ill_configured_product") and doctype in BUILD_FIELDS:
		return doctype, row.get("ill_configured_product")
	return None


def _fields(doctype, wanted) -> list[str]:
	try:
		meta = frappe.get_meta(doctype)
		return [field for field in wanted if field == "name" or meta.has_field(field)]
	except Exception:
		return ["name"]


def _by_name(doctype, names, wanted) -> dict:
	names = sorted({name for name in names if name})
	if not names:
		return {}
	return {
		row.get("name"): row
		for row in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=_fields(doctype, wanted))
	}


def _max_run(build, spec_max_run=None):
	if cint(build.get("override_max_run_ft_enabled")) and build.get("override_max_run_ft"):
		return build.get("override_max_run_ft")
	return build.get("max_run_ft_effective") or spec_max_run


def _group_build(record) -> dict:
	try:
		snapshot = json.loads(record.get("build_snapshot_json") or "{}")
	except (TypeError, ValueError):
		snapshot = {}
	if not isinstance(snapshot, dict):
		snapshot = {}
	return {"input_voltage": snapshot.get("voltage"), "watts_each": snapshot.get("total_watts")}


def resolve_builds(rows) -> dict[tuple[str, str], dict]:
	"""``{(doctype, name): build}`` for the configured builds ``rows`` order.

	A build is what :func:`line_power_math.compute_configured` takes. One query per build
	doctype present, plus the tape offerings and tape / sheet specs they name.
	"""
	wanted: dict[str, set] = {}
	for row in rows or []:
		link = build_link(row)
		if link:
			wanted.setdefault(link[0], set()).add(link[1])
	if not wanted:
		return {}
	records = {doctype: _by_name(doctype, names, BUILD_FIELDS[doctype]) for doctype, names in wanted.items()}

	offerings = _by_name(
		TAPE_OFFERING,
		[
			r.get("tape_offering")
			for doctype in (FIXTURE, TAPE_NEON)
			for r in records.get(doctype, {}).values()
		],
		("name", "tape_spec", "watts_per_ft_override"),
	)
	tape_names = [r.get("tape_spec") for r in records.get(TAPE_NEON, {}).values()]
	tape_names += [r.get("tape_spec") for r in offerings.values()]
	tapes = {name: _tape_spec(r) for name, r in _by_name(TAPE_SPEC, tape_names, TAPE_FIELDS).items()}
	sheets = _by_name(
		SHEET_SPEC,
		[r.get("sheet_spec") for r in records.get(LED_SHEET, {}).values()],
		("name", "input_voltage", "watts_per_sqft"),
	)

	builds = {}
	for doctype, by_name in records.items():
		for name, record in by_name.items():
			if doctype == GROUP:
				build = _group_build(record)
			elif doctype == LED_SHEET:
				spec = sheets.get(record.get("sheet_spec")) or {}
				build = {
					"input_voltage": spec.get("input_voltage"),
					"watts_per_sqft": spec.get("watts_per_sqft"),
					"area_sqft_each": record.get("total_coverage_sqft"),
					"watts_each": record.get("total_system_watts"),
				}
			else:
				offering = offerings.get(record.get("tape_offering")) or {}
				spec = tapes.get(record.get("tape_spec") or offering.get("tape_spec")) or {}
				length_mm = record.get("manufacturable_overall_length_mm") or record.get(
					"manufacturable_length_mm"
				)
				watts_per_ft = (
					record.get("watts_per_foot")
					or offering.get("watts_per_ft_override")
					or spec.get("watts_per_foot")
				)
				strips = cint(record.get("tape_strip_count"))
				if watts_per_ft and strips > 1:
					# Fixture W/ft, so the Rating (W/ft x length) matches the build's W each.
					watts_per_ft = round(float(watts_per_ft) * strips, 4)
				build = {
					"input_voltage": spec.get("input_voltage"),
					"watts_per_ft": watts_per_ft,
					"max_run_ft": _max_run(record, spec.get("max_run_ft")),
					"length_ft_each": (float(length_mm) / MM_PER_FT) if length_mm else None,
					"watts_each": record.get("total_watts"),
				}
			build.update({"doctype": doctype, "name": name})
			builds[(doctype, name)] = build
	return builds


# ═══════════════════════════════════════════════════════════════════════
# ROW STAMPING
# ═══════════════════════════════════════════════════════════════════════


def eligible(row) -> bool:
	"""A catalog row whose spec and load we show (not a configured build, not a supply)."""
	if not row.get("item_code") or cint(row.get("ill_is_power_supply_line")):
		return False
	return not any(row.get(field) for field in CONFIGURED_FIELDS)


def _row_input(row, info) -> dict:
	return {
		"qty": row.get("qty"),
		"uom": row.get("uom"),
		"conversion_factor": row.get("conversion_factor"),
		"stock_uom": row.get("stock_uom") or (info or {}).get("stock_uom"),
	}


def values_for(row, resolved, builds=None) -> dict:
	"""Every ``ill_lp_*`` value ``row`` should carry (all ``None`` for other rows)."""
	link = build_link(row)
	if link:
		build = (builds or {}).get(link)
		if build is None:
			# Build not found: the row's own copy of its watts still gives a load.
			build = {"doctype": link[0], "name": link[1]}
		if not build.get("watts_each") and row.get("ill_total_watts"):
			build = {**build, "watts_each": row.get("ill_total_watts")}
		return compute_configured(row, build)
	info = resolved.get(row.get("item_code")) if eligible(row) else None
	if not info:
		return compute_row({}, None)
	return compute_row(_row_input(row, info), info["spec"], info["tape_like"])


def _has_field(row, fieldname) -> bool:
	try:
		return bool(row.meta.has_field(fieldname))
	except AttributeError:
		return True


def stamp_rows(rows) -> int:
	"""Set (or clear) every row's ``ill_lp_*`` fields; returns how many rows changed."""
	rows = list(rows or [])
	resolved = resolve_specs([row.get("item_code") for row in rows if eligible(row)])
	builds = resolve_builds(rows)
	changed = 0
	for row in rows:
		values = values_for(row, resolved, builds)
		dirty = False
		for field, value in values.items():
			if (row.get(field) or None) == (value or None) or not _has_field(row, field):
				continue
			row.set(field, value)
			dirty = True
		changed += dirty
	return changed


def _skip_globally() -> bool:
	flags = frappe.flags
	return bool(
		flags.get("in_import") or flags.get("in_migrate") or flags.get("in_install") or flags.get("in_patch")
	)


def stamp_line_power(doc, method=None):
	"""Quotation / Sales Order ``validate`` (and Sales Order ``before_update_after_submit``).

	Runs after schedule sync, which can rescale row quantities. Never blocks a save:
	a failure is logged and the rows keep their previous values.
	"""
	if cint(doc.get("docstatus")) == 2 or _skip_globally():
		return
	try:
		stamp_rows(doc.get("items"))
	except Exception:
		frappe.log_error(title=f"Line power: {doc.doctype} {doc.name}", message=frappe.get_traceback())


# ═══════════════════════════════════════════════════════════════════════
# DESK
# ═══════════════════════════════════════════════════════════════════════


@frappe.whitelist()
def preview(rows):
	"""Values for unsaved rows, so the form shows them before saving. Writes nothing.

	``rows``: ``[{key, item_code, qty, uom, conversion_factor, stock_uom, is_alternative,
	ill_is_power_supply_line, ill_configured_*, ill_total_watts}]``. Returns ``{"rows": {key: values},
	"total_watts": float}``.
	"""
	if not (frappe.has_permission("Quotation", "read") or frappe.has_permission("Sales Order", "read")):
		frappe.throw(_("Not permitted to read Quotations or Sales Orders."), frappe.PermissionError)
	if isinstance(rows, str):
		rows = json.loads(rows or "[]")
	rows = [row for row in rows or [] if isinstance(row, dict)]
	if len(rows) > MAX_PREVIEW_ROWS:
		frappe.throw(_("Too many rows to preview at once ({0}).").format(len(rows)))
	resolved = resolve_specs([row.get("item_code") for row in rows if eligible(row)])
	builds = resolve_builds(rows)
	result, combined = {}, []
	for row in rows:
		values = values_for(row, resolved, builds)
		if row.get("key"):
			result[str(row["key"])] = values
		combined.append({**row, **values})
	return {"rows": result, "total_watts": document_total_watts(combined)}


@frappe.whitelist()
def missing_specs():
	"""Enabled, sellable LED Items with no spec of their own."""
	if "System Manager" not in frappe.get_roles():
		frappe.throw(_("Only a System Manager can list missing specs."), frappe.PermissionError)
	items = frappe.get_all(
		"Item",
		filters={
			"item_group": ["in", list(LED_GROUPS)],
			"disabled": 0,
			"is_sales_item": 1,
			"has_variants": 0,
		},
		fields=["name", "item_name", "item_group", "variant_of"],
		order_by="item_group asc, name asc",
		limit_page_length=0,
	)
	resolved = resolve_specs([item.get("name") for item in items])
	return [item for item in items if not (resolved.get(item.get("name")) or {}).get("spec")]


# ═══════════════════════════════════════════════════════════════════════
# BACKFILL
# ═══════════════════════════════════════════════════════════════════════


def _candidate_items() -> list[str]:
	"""Items that can carry a spec line: LED groups, plus anything a spec names."""
	codes = set(frappe.get_all("Item", filters={"item_group": ["in", list(LED_GROUPS)]}, pluck="name"))
	codes |= set(frappe.get_all(TAPE_SPEC, pluck="name"))
	codes |= {code for code in frappe.get_all(SHEET_SPEC, pluck="item") if code}
	return sorted(codes)


def _numeric_fields(meta) -> set[str]:
	"""``ill_lp_*`` fields stored as NOT NULL numbers, which take 0 instead of ``None``.

	``doc.save`` does this for a normal save; ``frappe.db.set_value`` writes ``None`` as
	NULL, which those columns refuse.
	"""
	numeric = set()
	for field in LP_FIELDS:
		docfield = meta.get_field(field)
		if docfield and docfield.fieldtype in NUMERIC_FIELDTYPES:
			numeric.add(field)
	return numeric


def _log_failures(failed: list[str], counts: dict, traceback: str | None) -> None:
	"""One Error Log for the whole run, naming up to ``MAX_LOGGED_PARENTS`` documents."""
	shown = failed[:MAX_LOGGED_PARENTS]
	lines = [f"Counts: {counts}", "", f"Documents with failed rows ({len(failed)}):", *shown]
	if len(failed) > len(shown):
		lines.append(f"... and {len(failed) - len(shown)} more")
	lines += ["", "First failure:", traceback or ""]
	frappe.log_error(title="Line power backfill: rows failed", message="\n".join(lines))


def _backfill_rows(child, parent, codes, fields, meta) -> list:
	"""Open rows ordering a catalog LED Item or a configured build, each once."""
	base = {"parenttype": parent, "docstatus": ["<", 2]}
	filters = [{**base, "item_code": ["in", codes]}] if codes else []
	filters += [{**base, field: ["is", "set"]} for field, _doctype in BUILD_LINKS if meta.has_field(field)]
	rows: dict = {}
	for each in filters:
		for row in frappe.get_all(child, filters=each, fields=fields, limit_page_length=0):
			rows.setdefault(row.get("name"), row)
	return list(rows.values())


def backfill() -> dict:
	"""Stamp existing draft and submitted rows in place (``update_modified=False``).

	Returns ``{child doctype: {"stamped": n, "failed": m}}``. Failed rows are left as they
	were and reported in one Error Log at the end.
	"""
	codes = _candidate_items()
	counts = {}
	resolved = resolve_specs(codes)
	failed_parents: dict[str, None] = {}
	first_traceback = None
	for parent, child in CHILD_DOCTYPES.items():
		meta = frappe.get_meta(child)
		if not meta.has_field("ill_lp_watts"):
			counts[child] = "fields missing"
			continue
		numeric = _numeric_fields(meta)
		fields = [
			"name",
			"parent",
			"ill_is_power_supply_line",
			*ROW_INPUTS,
			*CONFIGURED_FIELDS,
			*CONFIGURED_ROW_INPUTS,
		]
		fields = [
			field for field in dict.fromkeys(fields) if field in ("name", "parent") or meta.has_field(field)
		]
		rows = _backfill_rows(child, parent, codes, fields, meta)
		builds = resolve_builds(rows)
		stamped = failed = 0
		for row in rows:
			try:
				values = {
					field: value
					for field, value in values_for(row, resolved, builds).items()
					if meta.has_field(field)
				}
				if not any(value is not None for value in values.values()):
					continue
				values = {
					field: 0 if value is None and field in numeric else value
					for field, value in values.items()
				}
				frappe.db.set_value(child, row.get("name"), values, update_modified=False)
				stamped += 1
			except Exception:
				failed += 1
				failed_parents[f"{parent} {row.get('parent')}"] = None
				first_traceback = first_traceback or frappe.get_traceback()
		counts[child] = {"stamped": stamped, "failed": failed}
	if failed_parents:
		_log_failures(list(failed_parents), counts, first_traceback)
	return counts
