# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Output Options on the fixture template (owner, 2026-11-18).

For each fixture output level (lm/ft) and each lens the template has: the fixture wattage
(W/ft) and max run length of the tape that makes that output through that lens. The tape is
picked the same way as for Delivered Lumens (``template_delivered_lumens``): each allowed tape's
Lumens per Foot x the lens Transmission goes to the nearest per-foot fixture level, the nearer
tape winning a level. Its wattage is the tape spec's Watts per Foot (the highest, when several
tape specs have that lumen output) and its max run length the tape spec's Max Run Length (the
shortest). Max Footage per 100W is 80 / that wattage, rounded up.

Lenses with the same numbers at every level share a row group: a lens on its own is "White
Lens", also when its louvered versions ("White Lens / Hex Louver") share its numbers; a group of
several is "Other Lenses" (or their names, when no other group is named). A lens that does not reach a level shows a dash. One row per lens group and level,
rebuilt on every save; the spec sheet lays it out with the levels as columns.

Tape/Neon templates (owner, 2026-11-19, LED Neon): no lens, so one group with no name. The
columns are the template's own Output Level options, and each takes the allowed tape spec whose
Lumens per Foot is nearest that output (the highest wattage and shortest run when several are).
"""

import math
import re

import frappe

from illumenate_lighting.illumenate_lighting.template_delivered_lumens import (
	NOT_REACHED,
	per_foot,
	template_lenses,
)

FIELD = "output_options"
DOCTYPE = "ilL-Fixture-Template"
TAPE_NEON = "ilL-Tape-Neon-Template"


def _watts(value):
	return f"{float(value):.1f}W" if value else NOT_REACHED


def _run(value):
	return f"{float(value):g}ft" if value else NOT_REACHED


def _base_lens(name):
	"""Pure: "White Lens / Hex Louver" -> "White", as the spec sheet's lens highlighting names it."""
	return re.sub(r"\s+Lens$", "", name.split("/")[0].strip())


def _per_100w(watts):
	"""Max footage on a 100W supply: 80W (the supply's usable load) / watts per foot, rounded up,
	as the old Max Footage per 100W Supply row (owner, 2026-11-18)."""
	return f"{math.ceil(round(80.0 / float(watts), 6))}ft" if watts else NOT_REACHED


def table(lenses, tapes, levels):
	"""Pure: the rows.

	``lenses``: [(lens name, transmission fraction)] in display order. ``tapes``: [(lumens per
	foot, lens name the offering is limited to or None, watts per foot, max run length ft)].
	``levels``: [{name, value}] per-foot fixture levels. Returns [{"lens_group",
	"output_level", "fixture_wattage", "max_run_length"}] by group, then level value; only
	levels some lens reaches.
	"""
	levels = sorted((level for level in levels if level.get("value")), key=lambda level: level["value"])
	if not levels or not lenses:
		return []
	cells = {}  # (lens name, level name) -> (distance, lumens)
	for lens_name, transmission in lenses:
		for lumens, only_lens, _watts_ft, _run_ft in tapes:
			if not lumens or (only_lens and only_lens != lens_name):
				continue
			delivered = float(lumens) * transmission
			level = min(levels, key=lambda level: abs(level["value"] - delivered))
			distance = abs(level["value"] - delivered)
			key = (lens_name, level["name"])
			if key not in cells or distance < cells[key][0]:
				cells[key] = (distance, float(lumens))
	reached = [level for level in levels if any((lens, level["name"]) in cells for lens, _t in lenses)]

	def numbers(lens_name, level):
		cell = cells.get((lens_name, level["name"]))
		if not cell:
			return (None, None)
		matching = [
			(w, r)
			for lumens, only_lens, w, r in tapes
			if lumens and float(lumens) == cell[1] and (not only_lens or only_lens == lens_name)
		]
		watts = max((w for w, _r in matching if w), default=None)
		run = min((r for _w, r in matching if r), default=None)
		return (watts, run)

	values = {lens: tuple(numbers(lens, level) for level in reached) for lens, _t in lenses}
	groups = []  # [(names, values)]
	for lens, _t in lenses:
		for names, group_values in groups:
			if group_values == values[lens]:
				names.append(lens)
				break
		else:
			groups.append(([lens], values[lens]))
	# Each group's lenses by their base lens; in full when another group has that base lens too.
	bases = [{_base_lens(name) for name in names} for names, _v in groups]

	def shown(index, names):
		others = set().union(*(b for i, b in enumerate(bases) if i != index))
		return list(dict.fromkeys(n if _base_lens(n) in others else _base_lens(n) for n in names))

	groups = [(shown(index, names), group_values) for index, (names, group_values) in enumerate(groups)]
	singles = [group for group in groups if len(group[0]) == 1]
	several = [group for group in groups if len(group[0]) > 1]

	def label(names):
		if len(names) == 1:
			return names[0] if "/" in names[0] else f"{names[0]} Lens"
		if singles and len(several) == 1:
			return "Other Lenses"
		return " & ".join(names) + " Lenses"

	rows = []
	for names, group_values in singles + several:
		for level, (watts, run) in zip(reached, group_values, strict=True):
			rows.append(
				{
					"lens_group": label(names),
					"output_level": level["name"],
					"fixture_wattage": _watts(watts),
					"max_run_length": _run(run),
					"max_footage_100w": _per_100w(watts),
				}
			)
	return rows


# The configurator's default load cap per leader / driver output (MAX_WATTS_PER_RUN).
MAX_WATTS_PER_CIRCUIT = 85.0


def multi_strip_tape(tape, strip_count, strip_mode, watts_override=None):
	"""Pure: a tape row as the fixture sees it with ``strip_count`` parallel strips.

	Lumens and W/ft are fixture values (x strips; the offering's W/ft override first).
	Max run: Separate Feeds keeps the tape's own limit; Single Feed is also held to the
	watt cap of one leader carrying every strip.
	"""
	from illumenate_lighting.illumenate_lighting.api import tape_strips

	lumens, only_lens, watts, run = tape
	per_strip = float(watts_override or watts or 0)
	if lumens:
		lumens = float(lumens) * strip_count
	fixture_watts = round(tape_strips.fixture_watts_per_ft(per_strip, strip_count), 2) if per_strip else watts
	limits = [float(run)] if run else []
	if strip_mode == tape_strips.SINGLE_FEED and per_strip:
		limits.append(tape_strips.watt_cap_run_ft(MAX_WATTS_PER_CIRCUIT, per_strip, strip_count, strip_mode))
	return (lumens, only_lens, fixture_watts, round(min(limits), 1) if limits else run)


def rows_for(template):
	"""The template's Output Options rows, read from its options, tape offerings and levels."""
	lenses, _missing = template_lenses(template)
	from illumenate_lighting.illumenate_lighting.api import tape_strips
	from illumenate_lighting.illumenate_lighting.api.item_availability import allowed_tape_offering_rows

	strip_count, strip_mode = tape_strips.strip_setup(template)
	tapes = []
	for row in allowed_tape_offering_rows(template):
		if not row.get("tape_offering"):
			continue
		tape_spec = frappe.db.get_value("ilL-Rel-Tape Offering", row.tape_offering, "tape_spec")
		spec = (
			frappe.db.get_value(
				"ilL-Spec-LED Tape",
				tape_spec,
				["lumens_per_foot", "watts_per_foot", "voltage_drop_max_run_length_ft"],
				as_dict=True,
			)
			if tape_spec
			else None
		) or {}
		tape = (
			spec.get("lumens_per_foot"),
			row.get("lens_appearance") or None,
			spec.get("watts_per_foot"),
			spec.get("voltage_drop_max_run_length_ft"),
		)
		if strip_count > 1:
			override = frappe.db.get_value("ilL-Rel-Tape Offering", row.tape_offering, "watts_per_ft_override")
			tape = multi_strip_tape(tape, strip_count, strip_mode, override)
		tapes.append(tape)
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


def neon_table(outputs, tapes):
	"""Pure: the Tape/Neon rows. ``outputs``: [{name, value}] (the Output Level options).
	``tapes``: [(lumens per foot, watts per foot, max run length ft)]. One row per output, in
	output value order, with an empty lens group; dashes when no tape spec has lumens."""
	rows = []
	measured = [tape for tape in tapes if tape[0]]
	for level in sorted((o for o in outputs if o.get("name")), key=lambda o: o.get("value") or 0):
		watts = run = None
		if measured and level.get("value"):
			nearest = min(abs(float(lumens) - level["value"]) for lumens, _w, _r in measured)
			matching = [(w, r) for lumens, w, r in measured if abs(float(lumens) - level["value"]) == nearest]
			watts = max((w for w, _r in matching if w), default=None)
			run = min((r for _w, r in matching if r), default=None)
		rows.append(
			{
				"lens_group": "",
				"output_level": level["name"],
				"fixture_wattage": _watts(watts),
				"max_run_length": _run(run),
				"max_footage_100w": _per_100w(watts),
			}
		)
	return rows


def neon_rows_for(template):
	"""The Tape/Neon template's rows, read from its Output Level options and allowed tape specs."""
	names = []
	for option in template.get("allowed_options") or []:
		if option.get("option_type") != "Output Level" or not option.get("output_level"):
			continue
		if option.get("is_active") == 0 or option.output_level in names:
			continue
		names.append(option.output_level)
	outputs = [
		{"name": name, "value": frappe.db.get_value("ilL-Attribute-Output Level", name, "value")}
		for name in names
	]
	tapes = []
	for row in template.get("allowed_tape_specs") or []:
		if not row.get("tape_spec"):
			continue
		spec = (
			frappe.db.get_value(
				"ilL-Spec-LED Tape",
				row.tape_spec,
				["lumens_per_foot", "watts_per_foot", "voltage_drop_max_run_length_ft"],
				as_dict=True,
			)
			or {}
		)
		tapes.append(
			(
				spec.get("lumens_per_foot"),
				spec.get("watts_per_foot"),
				spec.get("voltage_drop_max_run_length_ft"),
			)
		)
	return neon_table(outputs, tapes)


def refresh(template):
	"""Rebuild the table. Called from template_listing.refresh_template."""
	meta = getattr(template, "meta", None)
	if template.doctype not in (DOCTYPE, TAPE_NEON) or (meta is not None and not meta.has_field(FIELD)):
		return
	if template.doctype == DOCTYPE:
		from illumenate_lighting.illumenate_lighting import template_preassembled

		if template_preassembled.is_pre_assembled(template):
			template.set(FIELD, template_preassembled.output_options_rows(template))
			return
	template.set(FIELD, rows_for(template) if template.doctype == DOCTYPE else neon_rows_for(template))
