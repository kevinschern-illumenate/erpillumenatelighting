# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Delivered lumens per foot on the fixture template (owner, 2026-11-13).

One row per fixture output level (lm/ft) and lens. Rebuilt on every template save from the
template's own data, like the old Export Spec Sheet CSV (``api/spec_sheet_export.py``) without
the CCT multiplier:

    delivered = tape spec Lumens per Foot x lens Transmission

for each of the template's allowed tape offerings and active Lens Appearance options (owner,
2026-12-22: every lens, each on its own, with the Transmission of its own record; an offering
limited to one lens counts for that lens only). Each value goes to the one fixture output level
(lm/ft, never lm/sqft) nearest to it; when two land on the same level the nearer one wins.
Levels no lens reaches are left out; a lens that does not reach a level shows a dash. A lens
with no Transmission is left out, with a warning.
"""

import math

import frappe

FIELD = "delivered_lumens"
DOCTYPES = ("ilL-Fixture-Template",)
# Only the order of the columns: these lenses first, as sheets have always shown them, then any
# other lens in Allowed Options order.
LENS_ORDER = ("WH", "FR", "CL", "BK")
NOT_REACHED = "\u2014"


def per_foot(level):
	"""Pure: whether an output level is per foot (not an LED sheet's per square foot)."""
	name = str(level.get("output_level_name") or level.get("name") or "").lower().replace(" ", "")
	return "sqft" not in name and "/ft" in name


def table(lenses, tapes, levels):
	"""Pure: the rows.

	``lenses``: [(lens name, transmission fraction)] in column order. ``tapes``: [(lumens per foot,
	lens name the offering is limited to or None)]. ``levels``: [{name, value}] per-foot fixture
	levels. Returns [{"output_level", "lens", "lumens": "127" or a dash}] by level value, then lens.
	"""
	levels = sorted((level for level in levels if level.get("value")), key=lambda level: level["value"])
	if not levels:
		return []
	cells = {}  # (level name, lens name) -> (distance, value)
	for lens_name, transmission in lenses:
		for lumens, only_lens in tapes:
			if not lumens or (only_lens and only_lens != lens_name):
				continue
			delivered = float(lumens) * transmission
			level = min(levels, key=lambda level: abs(level["value"] - delivered))
			distance = abs(level["value"] - delivered)
			key = (level["name"], lens_name)
			if key not in cells or distance < cells[key][0]:
				cells[key] = (distance, round(delivered, 1))
	rows = []
	for level in levels:
		if not any((level["name"], lens_name) in cells for lens_name, _t in lenses):
			continue
		for lens_name, _t in lenses:
			cell = cells.get((level["name"], lens_name))
			# A dash, never 0, where a lens does not reach the output (owner, 2026-11-13). Whole
			# numbers, rounded up; rounded to one decimal first so float noise (56.0000001) does not
			# round up.
			lumens = str(math.ceil(cell[1])) if cell else NOT_REACHED
			rows.append({"output_level": level["name"], "lens": lens_name, "lumens": lumens})
	return rows


def transmission_fraction(value):
	"""Pure: 0.56 or 56 -> 0.56; empty counts as 100%."""
	if not value:
		return 1.0
	value = float(value)
	return value / 100 if value > 1 else value


def lens_records(names):
	"""[{"name", "code", "transmission"}] of the lenses, once each, in column order."""
	records = []
	for name in dict.fromkeys(name for name in names if name):
		record = frappe.db.get_value(
			"ilL-Attribute-Lens Appearance", name, ["code", "transmission"], as_dict=True
		)
		record = record or {}
		code = str(record.get("code") or "").upper()
		records.append({"name": name, "code": code, "transmission": record.get("transmission")})
	last = len(LENS_ORDER)
	return sorted(records, key=lambda r: LENS_ORDER.index(r["code"]) if r["code"] in LENS_ORDER else last)


def template_lenses(template):
	"""([(lens name, transmission fraction)], [names of the lenses with no Transmission]) of the
	template's active Lens Appearance options."""
	records = lens_records(
		option.get("lens_appearance")
		for option in template.get("allowed_options") or []
		if option.get("option_type") == "Lens Appearance" and option.get("is_active") != 0
	)
	lenses = [(r["name"], transmission_fraction(r["transmission"])) for r in records if r["transmission"]]
	return lenses, [r["name"] for r in records if not r["transmission"]]


def rows_for(template):
	"""The template's delivered lumens rows, read from its options, tape offerings and levels."""
	lenses, _missing = template_lenses(template)
	from illumenate_lighting.illumenate_lighting.api.item_availability import allowed_tape_offering_rows
	from illumenate_lighting.illumenate_lighting.api.tape_strips import strip_setup

	# A multi-strip extrusion delivers every strip's light per foot of fixture.
	strips = strip_setup(template)[0]
	tapes = []
	for row in allowed_tape_offering_rows(template):
		if not row.get("tape_offering"):
			continue
		tape_spec = frappe.db.get_value("ilL-Rel-Tape Offering", row.tape_offering, "tape_spec")
		lumens = frappe.db.get_value("ilL-Spec-LED Tape", tape_spec, "lumens_per_foot") if tape_spec else None
		if lumens and strips > 1:
			lumens = float(lumens) * strips
		tapes.append((lumens, row.get("lens_appearance") or None))
	levels = [
		level
		for level in frappe.get_all(
			"ilL-Attribute-Output Level",
			filters={"is_fixture_level": 1},
			fields=["name", "output_level_name", "value"],
		)
		if per_foot(level)
	]
	return table(lenses, tapes, levels)


def refresh(template):
	"""Rebuild the table. Called from template_listing.refresh_template."""
	meta = getattr(template, "meta", None)
	if template.doctype not in DOCTYPES or (meta is not None and not meta.has_field(FIELD)):
		return
	from illumenate_lighting.illumenate_lighting import template_preassembled

	if template_preassembled.is_pre_assembled(template):
		template.set(FIELD, template_preassembled.delivered_lumens_rows(template))
		return
	template.set(FIELD, rows_for(template))
	missing = template_lenses(template)[1]
	if missing:
		frappe.msgprint(
			f"Not in Delivered Lumens and Output Options, because Transmission is empty: {', '.join(missing)}",
			indicator="orange",
			alert=True,
		)
