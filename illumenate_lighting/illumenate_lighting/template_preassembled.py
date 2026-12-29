# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Pre-Assembled fixture templates (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP1-WP2).

A vendor builds these fixtures in set lengths, so an ilL-Fixture-Template whose Build Type is
Pre-Assembled describes each orderable SKU as a Stock Variant row: its length, output, CCT,
finish (and optional lens, mounting and environment), watts, lumens, max run, MSRP and the
purchased Item. It has no tape offerings, and it is never configured by the linear configurator
engine.

Everything the spec sheet and the website read is still calculated on save, from the active
variants instead of from tape offerings: Output Options, Delivered Lumens, the Stock Lengths
table (``wattage_specs``), the configurator steps and the specification rows. Built In-House
templates never reach this module: every caller checks ``is_pre_assembled`` first.

Delivered Lumens and the Output step use each output's nominal lm/ft (decided with Reigine,
2026-12-18): a length's lm/ft is its delivered lumens / its length in feet; an output's lm/ft is
the average over its stock lengths, rounded to the nearest 10. The exact lumens of each length
are in the Stock Lengths table.
"""

import math

import frappe

BUILD_TYPE = "build_type"
BUILT_IN_HOUSE = "Built In-House"
PRE_ASSEMBLED = "Pre-Assembled"
VARIANTS = "stock_variants"
INTEGRAL = "Integral (Line Voltage)"
REMOTE = "Remote (Low Voltage)"
DEALER_STATUSES = ("Active", "Active + Live")
# Our part numbers for vendor-built fixtures start with this (owner, 2026-12-28); the SKU Series Code
# holds it. ILL- is for fixtures we assemble from tape and extrusions.
PART_NUMBER_PREFIX = "LIN-"
NOT_REACHED = "\u2014"
STOCK_LENGTHS_SECTION = "Specifications"
# The usable load of a 100W supply, as everywhere else (template_output_options._per_100w).
SUPPLY_USABLE_WATTS = 80.0

# Configurator steps: the fixture flow's step numbers and labels for the steps a stock fixture
# has (template_calculations.populate_configurator_options), so the spec sheet treats them as it
# treats every fixture's. No feed steps: a vendor fixture comes with its own leads.
# (step, option type, label, variant field, attribute doctype)
STEPS = (
	(1, "Environment Rating", "Dry/Wet", "environment_rating", "ilL-Attribute-Environment Rating"),
	(2, "CCT", "CCT", "cct", "ilL-Attribute-CCT"),
	(3, "Lens Appearance", "Lens", "lens_appearance", "ilL-Attribute-Lens Appearance"),
	(4, "Output Level", "Output", "output_level", "ilL-Attribute-Output Level"),
	(5, "Mounting Method", "Mounting", "mounting_method", "ilL-Attribute-Mounting Method"),
	(6, "Finish", "Finish", "finish", "ilL-Attribute-Finish"),
	(7, "Length", "Length", "length_code", None),
)
# Variant axes whose values must be among the template's active Allowed Options.
OPTION_AXES = {
	"finish": "Finish",
	"lens_appearance": "Lens Appearance",
	"mounting_method": "Mounting Method",
	"environment_rating": "Environment Rating",
}
# What tells two active variants apart: the configurator's choices.
AXES = (
	"length_code",
	"output_level",
	"cct",
	"finish",
	"lens_appearance",
	"mounting_method",
	"environment_rating",
)


# ---------------------------------------------------------------- reading the template


def is_pre_assembled(template):
	"""Whether ``template`` (a document or a dict) is a Pre-Assembled fixture template."""
	if template is None:
		return False
	return (template.get(BUILD_TYPE) or "") == PRE_ASSEMBLED


def _inactive(row):
	return row.get("is_active") in (0, "0", False)


def active_variants(template):
	"""The template's active Stock Variant rows, in row order."""
	return [row for row in template.get(VARIANTS) or [] if not _inactive(row)]


def _number(value):
	try:
		return float(value) if value not in (None, "") else None
	except (TypeError, ValueError):
		return None


def length_feet(row):
	inches = _number(row.get("nominal_length_in"))
	return inches / 12.0 if inches else None


def length_label(inches):
	"""Pure: 48 -> "4ft (48in)"; 30 -> "30in". Configurator options and Stock Lengths columns."""
	inches = float(inches)
	if inches % 12 == 0:
		return f"{inches / 12:g}ft ({inches:g}in)"
	return f"{inches:g}in"


def spec_length_label(inches):
	"""Pure: 48 -> "48in (4ft)"; 30 -> "30in". The Stock Length specification row."""
	inches = float(inches)
	if inches % 12 == 0:
		return f"{inches:g}in ({inches / 12:g}ft)"
	return f"{inches:g}in"


def watts_per_foot(row):
	watts, feet = _number(row.get("fixture_watts")), length_feet(row)
	return watts / feet if watts and feet else None


def lumens_per_foot(row):
	lumens, feet = _number(row.get("delivered_lumens")), length_feet(row)
	return lumens / feet if lumens and feet else None


def run_feet(row):
	"""The longest run one feed takes, in feet: Max Run Length, else Max Fixtures x the length."""
	run = _number(row.get("max_run_ft"))
	if run:
		return run
	quantity, feet = _number(row.get("max_run_qty")), length_feet(row)
	return quantity * feet if quantity and feet else None


def nominal(values):
	"""Pure: the average of ``values`` rounded half up to the nearest 10 (407 -> 410)."""
	values = [float(v) for v in values if v]
	if not values:
		return None
	return int(math.floor(sum(values) / len(values) / 10 + 0.5) * 10)


def default_variant(variants):
	"""The active default variant, else the first one."""
	return next((row for row in variants if row.get("is_default")), variants[0] if variants else None)


def template_lens(template):
	"""The template's Lens Appearance when it offers exactly one, else None."""
	lenses = list(
		dict.fromkeys(
			row.get("lens_appearance")
			for row in template.get("allowed_options") or []
			if row.get("option_type") == "Lens Appearance"
			and row.get("lens_appearance")
			and not _inactive(row)
		)
	)
	return lenses[0] if len(lenses) == 1 else None


def variant_lens(template, row):
	return row.get("lens_appearance") or template_lens(template)


# ---------------------------------------------------------------- validation (WP1)


def validate(template):
	"""The template controller's checks. Built In-House templates only may not carry variants."""
	if not is_pre_assembled(template):
		if template.get(VARIANTS):
			frappe.throw(
				"Stock Variants are only used when Build Type is Pre-Assembled. Set Build Type to "
				"Pre-Assembled, or clear the Stock Variants table."
			)
		return
	if any(row.get("tape_offering") for row in template.get("allowed_tape_offerings") or []):
		frappe.throw(
			"A Pre-Assembled template takes no Allowed Tape Offerings: its light output comes from its "
			"Stock Variants. Clear the Allowed Tape Offerings table."
		)
	if not template.get("power_mode"):
		frappe.throw("Choose the Power of this Pre-Assembled fixture (Integral or Remote).")
	rows = template.get(VARIANTS) or []
	_check_codes(rows)
	variants = [row for row in rows if not _inactive(row)]
	for row in variants:
		_check_row(row)
	_check_lengths(variants)
	_check_allowed_axes(template, variants)
	_check_axes_set_alike(variants)
	_check_unique_axes(variants)
	_check_default(rows, variants)
	_check_items(template, rows, variants)


def _check_codes(rows):
	seen = {}
	for row in rows:
		code = str(row.get("variant_code") or "").strip()
		if not code:
			frappe.throw(f"Stock Variants row {row.idx}: Variant Code is required.")
		key = code.upper()
		if key in seen:
			frappe.throw(
				f"Stock Variants row {row.idx}: Variant Code {code} is already used in row {seen[key]}."
			)
		seen[key] = row.idx


def _check_row(row):
	if not (_number(row.get("nominal_length_in")) or 0) > 0:
		frappe.throw(f"Stock Variants row {row.idx}: Nominal Length must be more than 0.")
	if not str(row.get("length_code") or "").strip():
		frappe.throw(f"Stock Variants row {row.idx}: Length Code is required.")
	if not (_number(row.get("fixture_watts")) or 0) > 0:
		frappe.throw(f"Stock Variants row {row.idx}: Fixture Watts must be more than 0.")
	if not row.get("output_level") or not row.get("cct"):
		frappe.throw(f"Stock Variants row {row.idx}: Output Level and CCT are required.")
	if not ((_number(row.get("max_run_qty")) or 0) > 0 or (_number(row.get("max_run_ft")) or 0) > 0):
		frappe.throw(f"Stock Variants row {row.idx}: set Max Fixtures per Run or Max Run Length.")


def _check_lengths(variants):
	"""One Length Code per nominal length, and one nominal length per code."""
	length_of, code_of = {}, {}
	for row in variants:
		code = str(row.get("length_code")).strip()
		inches = _number(row.get("nominal_length_in"))
		if code in length_of and length_of[code] != inches:
			frappe.throw(
				f"Stock Variants row {row.idx}: Length Code {code} is already used for "
				f"{length_of[code]:g} in. Use one code per nominal length."
			)
		if inches in code_of and code_of[inches] != code:
			frappe.throw(
				f"Stock Variants row {row.idx}: {inches:g} in already has Length Code {code_of[inches]}."
			)
		length_of[code], code_of[inches] = inches, code


def _check_allowed_axes(template, variants):
	allowed = {}
	for option in template.get("allowed_options") or []:
		option_type = option.get("option_type")
		for field, axis_type in OPTION_AXES.items():
			if option_type == axis_type and option.get(field) and not _inactive(option):
				allowed.setdefault(field, set()).add(option.get(field))
	for row in variants:
		for field, axis_type in OPTION_AXES.items():
			value = row.get(field)
			if value and value not in allowed.get(field, ()):
				frappe.throw(
					f"Stock Variants row {row.idx}: {value} is not an active {axis_type} in Allowed "
					"Options. Add it there first."
				)


def _check_axes_set_alike(variants):
	"""An optional axis (finish, lens, mounting, environment) is set on every active variant or
	on none: a dealer who picks a finish can never be matched to a variant that has none."""
	for field, axis_type in OPTION_AXES.items():
		blank = [row for row in variants if not row.get(field)]
		if blank and len(blank) < len(variants):
			frappe.throw(
				f"Stock Variants row {blank[0].idx}: {axis_type} is blank, but other active variants "
				f"set one. Set {axis_type} on every active variant, or on none."
			)


def axis_key(row):
	return tuple(str(row.get(field) or "").strip() for field in AXES)


def _check_unique_axes(variants):
	seen = {}
	for row in variants:
		key = axis_key(row)
		if key in seen:
			frappe.throw(
				f"Stock Variants row {row.idx}: the same length, output, CCT and options as row "
				f"{seen[key]}. Active variants must differ in at least one of them."
			)
		seen[key] = row.idx


def _check_default(rows, variants):
	defaults = [row for row in variants if row.get("is_default")]
	if len(defaults) > 1:
		frappe.throw(
			"Only one active Stock Variant may be the default (rows "
			+ ", ".join(str(row.idx) for row in defaults)
			+ ")."
		)
	for row in rows:
		if _inactive(row) and row.get("is_default"):
			row.is_default = 0
	if variants and not defaults:
		variants[0].is_default = 1


def _check_items(template, rows, variants):
	used = {}
	missing = []
	for row in rows:
		item = row.get("item")
		if not item:
			row.supplier_part_no = None
			if not _inactive(row):
				missing.append(f"row {row.idx}: no Item")
			continue
		if not _inactive(row):
			if item in used:
				frappe.throw(
					f"Stock Variants row {row.idx}: Item {item} is already used in row {used[item]}."
				)
			used[item] = row.idx
			data = (
				frappe.db.get_value(
					"Item", item, ["disabled", "is_purchase_item", "is_sales_item"], as_dict=True
				)
				or {}
			)
			if not data.get("is_purchase_item") or not data.get("is_sales_item"):
				frappe.throw(
					f"Stock Variants row {row.idx}: Item {item} must be both a purchase item and a sales "
					"item: Pre-Assembled fixtures are bought from the vendor and sold to dealers. Tick Is "
					"Purchase Item and Is Sales Item on the Item."
				)
			if data.get("disabled"):
				missing.append(f"row {row.idx}: Item {item} is disabled")
		row.supplier_part_no = (
			frappe.db.get_value(
				"Item Supplier",
				{"parent": item, "parenttype": "Item"},
				"supplier_part_no",
				order_by="idx asc",
			)
			or None
		)
	for row in variants:
		if not (_number(row.get("msrp")) or 0) > 0:
			missing.append(f"row {row.idx}: no MSRP")
	if not missing and variants:
		return
	if not variants:
		missing = ["no active Stock Variants"]
	text = "Pre-Assembled fixture: " + "; ".join(missing) + "."
	if template.get("product_status") in DEALER_STATUSES:
		frappe.throw(
			text
			+ " Dealers can order this template, so every active Stock Variant needs an Item and an MSRP."
		)
	frappe.msgprint(text, indicator="orange", alert=True)


def sync_selling_prices(template):
	"""Make each active variant's Item priced at its MSRP on Standard Selling (WP5).

	Quotes and orders price a Pre-Assembled line like any catalog Item, from Standard Selling
	(and the customer's pricing rules on top), so that rate must be the variant's MSRP. Run after
	the template is saved; a price that cannot be written is logged and never blocks the save.
	Returns the Items whose price changed.
	"""
	if not is_pre_assembled(template):
		return []
	from illumenate_lighting.illumenate_lighting.api.manufacturing_generator import (
		DEFAULT_SELLING_PRICE_LIST,
		_existing_selling_price,
		_write_selling_price,
	)

	changed = []
	for row in active_variants(template):
		item, msrp = row.get("item"), _number(row.get("msrp"))
		if not item or not msrp or msrp <= 0:
			continue
		try:
			existing = _existing_selling_price(item, DEFAULT_SELLING_PRICE_LIST)
			if (
				existing
				and _number(existing.get("price_list_rate")) == msrp
				and not existing.get("valid_from")
			):
				continue
			_write_selling_price(item, msrp, DEFAULT_SELLING_PRICE_LIST, existing)
			changed.append(item)
		except Exception:
			frappe.log_error(title=f"Pre-Assembled price sync failed: {template.get('name')} {item}")
	return changed


# ---------------------------------------------------------------- attribute data


def _levels(names):
	"""{output level: {"value", "label", "code"}} for ``names``."""
	levels = {}
	for name in dict.fromkeys(n for n in names if n):
		data = (
			frappe.db.get_value(
				"ilL-Attribute-Output Level", name, ["output_level_name", "value", "sku_code"], as_dict=True
			)
			or {}
		)
		levels[name] = {
			"value": _number(data.get("value")) or 0,
			"label": data.get("output_level_name") or name,
			"code": data.get("sku_code") or "",
		}
	return levels


def _by_output(variants, levels):
	"""[(output level, [variants])] in output value order (then name)."""
	groups = {}
	for row in variants:
		groups.setdefault(row.get("output_level"), []).append(row)
	return sorted(groups.items(), key=lambda item: (levels.get(item[0], {}).get("value", 0), item[0] or ""))


# ---------------------------------------------------------------- Output Options (WP2)


def _watts_text(values):
	values = sorted({round(v, 1) for v in values if v})
	if not values:
		return NOT_REACHED
	if len(values) == 1:
		return f"{values[0]:.1f}W"
	return f"{values[0]:.1f}\u2013{values[-1]:.1f}W"


def output_options_table(variants, lenses, levels, power_mode):
	"""Pure: the Output Options rows.

	``variants``: active variant rows. ``lenses``: [lens or None] per variant, in the same order.
	``levels``: {output level: {"value", "label"}}. One row per lens group and output: the watts
	per foot (one value, or the range over the stock lengths), the shortest max run, and the max
	footage on a 100W supply for Remote fixtures (a dash for Integral ones).
	"""
	groups = {}
	for row, lens in zip(variants, lenses, strict=True):
		groups.setdefault(lens, []).append(row)
	ordered = sorted(groups, key=lambda lens: (lens is None, lens or ""))
	rows = []
	for lens in ordered:
		label = f"{lens} Lens" if lens else "Stock Lengths"
		for output, members in _by_output(groups[lens], levels):
			per_foot = [watts_per_foot(row) for row in members]
			runs = [run for run in (run_feet(row) for row in members) if run]
			heaviest = max((w for w in per_foot if w), default=None)
			rows.append(
				{
					"lens_group": label,
					"output_level": output,
					"fixture_wattage": _watts_text(per_foot),
					"max_run_length": f"{round(min(runs), 1):g}ft" if runs else NOT_REACHED,
					"max_footage_100w": (
						f"{math.ceil(round(SUPPLY_USABLE_WATTS / heaviest, 6))}ft"
						if heaviest and power_mode == REMOTE
						else NOT_REACHED
					),
				}
			)
	return rows


def output_options_rows(template):
	variants = active_variants(template)
	lenses = [variant_lens(template, row) for row in variants]
	levels = _levels(row.get("output_level") for row in variants)
	return output_options_table(variants, lenses, levels, template.get("power_mode"))


# ---------------------------------------------------------------- Delivered Lumens (WP2)


def delivered_lumens_table(variants, lenses, levels, order):
	"""Pure: the Delivered Lumens rows, as ``template_delivered_lumens.table`` returns them.

	``lenses``: [lens or None] per variant. ``order``: the lenses in column order. One row per
	output and lens with the nominal lm/ft (``nominal``); a lens this output does not have shows a
	dash. Variants without lumens, length or lens are left out.
	"""
	measured = [
		(row, lens) for row, lens in zip(variants, lenses, strict=True) if lens and lumens_per_foot(row)
	]
	present = [lens for lens in order if any(lens == name for _r, name in measured)]
	rows = []
	for output, members in _by_output([row for row, _l in measured], levels):
		ids = {id(row) for row in members}
		for lens in present:
			value = nominal(lumens_per_foot(row) for row, name in measured if name == lens and id(row) in ids)
			lumens = str(value) if value else NOT_REACHED
			rows.append({"output_level": output, "lens": lens, "lumens": lumens})
	return rows


def delivered_lumens_rows(template):
	from illumenate_lighting.illumenate_lighting.template_delivered_lumens import lens_records

	variants = active_variants(template)
	lenses = [variant_lens(template, row) for row in variants]
	levels = _levels(row.get("output_level") for row in variants)
	order = [record["name"] for record in lens_records(lenses)]
	return delivered_lumens_table(variants, lenses, levels, order)


# ---------------------------------------------------------------- Stock Lengths (WP2)


def _range(values, text):
	"""Pure: one value, or "low\u2013high" over the distinct values; a dash when there are none."""
	values = sorted(set(v for v in values if v))
	if not values:
		return NOT_REACHED
	if len(values) == 1:
		return text(values[0])
	return f"{text(values[0])}\u2013{text(values[-1])}"


def _run_text(members):
	quantities = [_number(row.get("max_run_qty")) for row in members if _number(row.get("max_run_qty"))]
	if quantities:
		quantity = int(min(quantities))
		feet = length_feet(members[0])
		return f"{quantity} fixtures ({quantity * feet:g} ft)" if feet else f"{quantity} fixtures"
	feet = [_number(row.get("max_run_ft")) for row in members if _number(row.get("max_run_ft"))]
	return f"{min(feet):g} ft" if feet else NOT_REACHED


def stock_length_table(variants, levels):
	"""Pure: the Stock Lengths rows ({section, spec_label, column_label, value}).

	One column per stock length, shortest first. Rows: Overall Length (when an actual length is
	set), then per output its Wattage, Delivered Lumens and Max Run, then Weight. A cell whose
	variants differ (by CCT or finish) shows the range; a max run shows the shortest. Rows with no
	value in any column are left out.
	"""
	lengths = sorted(
		{_number(row.get("nominal_length_in")) for row in variants if _number(row.get("nominal_length_in"))}
	)
	columns = [(inches, length_label(inches)) for inches in lengths]

	def members(rows, inches):
		return [row for row in rows if _number(row.get("nominal_length_in")) == inches]

	labelled = [
		(
			"Overall Length",
			variants,
			lambda rows: _range(
				(_number(row.get("actual_length_mm")) for row in rows),
				lambda mm: f'{mm / 25.4:.2f}" ({mm:g}mm)',
			),
		),
	]
	for output, rows in _by_output(variants, levels):
		name = levels.get(output, {}).get("label") or output
		labelled += [
			(
				f"Wattage ({name})",
				rows,
				lambda rows: _range((_number(r.get("fixture_watts")) for r in rows), lambda w: f"{w:g}W"),
			),
			(
				f"Delivered Lumens ({name})",
				rows,
				lambda rows: _range(
					(_number(r.get("delivered_lumens")) for r in rows), lambda lm: f"{round(lm):d} lm"
				),
			),
			(f"Max Run ({name})", rows, lambda rows: _run_text(rows) if rows else NOT_REACHED),
		]
	labelled.append(
		(
			"Weight",
			variants,
			lambda rows: _range((_number(r.get("weight_kg")) for r in rows), lambda kg: f"{kg:g} kg"),
		)
	)
	table = []
	for label, rows, cell in labelled:
		values = [(column, cell(members(rows, inches))) for inches, column in columns]
		if all(value == NOT_REACHED for _c, value in values):
			continue
		table += [
			{"section": STOCK_LENGTHS_SECTION, "spec_label": label, "column_label": column, "value": value}
			for column, value in values
		]
	return table


def stock_length_rows(template):
	variants = active_variants(template)
	return stock_length_table(variants, _levels(row.get("output_level") for row in variants))


# ---------------------------------------------------------------- configurator steps (WP2)


def _attribute_label(doctype, name):
	if doctype == "ilL-Attribute-CCT":
		data = frappe.db.get_value(doctype, name, ["label", "kelvin"], as_dict=True) or {}
		return data.get("label") or name, _number(data.get("kelvin")) or 0
	return name, 0


def step_values(template, variants, step, code_of, levels=None, default=None):
	"""Pure on its lookups: the options of one configurator ``step`` (a ``STEPS`` entry) among
	``variants``, as [{value, label, code, is_default}].

	Lengths are coded by Length Code, shortest first; outputs and CCTs are in value order. An
	option step the variants leave blank takes the template's active Allowed Options. The
	``default`` variant's value is preselected, and so is a step's only value.
	``code_of(doctype, name)`` returns an attribute's code.
	"""
	_step, option_type, _label, field, doctype = step
	if levels is None:
		levels = _levels(row.get("output_level") for row in variants)
	values = []
	if field == "length_code":
		lengths = {}
		for row in variants:
			code = str(row.get("length_code") or "").strip()
			if code and code not in lengths:
				lengths[code] = _number(row.get("nominal_length_in")) or 0
		for code, inches in sorted(lengths.items(), key=lambda item: item[1]):
			values.append(
				{
					"value": code,
					"label": length_label(inches) if inches else code,
					"code": code,
					"is_default": (bool(default) and code == str(default.get("length_code") or "").strip())
					or len(lengths) == 1,
				}
			)
		return values
	names = list(dict.fromkeys(row.get(field) for row in variants if row.get(field)))
	if not names and field in OPTION_AXES:
		names = list(
			dict.fromkeys(
				option.get(field)
				for option in template.get("allowed_options") or []
				if option.get("option_type") == option_type and option.get(field) and not _inactive(option)
			)
		)
	for name in names:
		if field == "output_level":
			level = levels.get(name) or _levels([name])[name]
			label, order, code = level["label"], level["value"], level["code"]
		else:
			label, order = _attribute_label(doctype, name)
			code = code_of(doctype, name)
		values.append(
			{
				"value": name,
				"label": label,
				"code": code or "",
				"is_default": (bool(default) and name == default.get(field)) or len(names) == 1,
				"_order": order,
			}
		)
	if field in ("output_level", "cct"):
		values.sort(key=lambda value: value["_order"])
	for value in values:
		value.pop("_order", None)
	return values


def configurator_steps(template, existing_is_required, code_of):
	"""The configurator rows (dicts) of a Pre-Assembled template.

	One step per choice the active variants offer, with the fixture flow's numbers
	(``step_values``). ``code_of(doctype, name)`` returns an attribute's code.
	"""
	variants = active_variants(template)
	if not variants:
		return []
	default = default_variant(variants)
	levels = _levels(row.get("output_level") for row in variants)
	steps = []
	for step in STEPS:
		values = step_values(template, variants, step, code_of, levels, default)
		if values:
			steps.append(
				{
					"option_step": step[0],
					"option_type": step[1],
					"option_label": step[2],
					"is_required": existing_is_required.get(step[0], 1),
					"depends_on_step": 0,
					"allowed_values_json": frappe.as_json(values),
				}
			)
	return steps


# ---------------------------------------------------------------- specifications (WP2)


def specification_rows(template):
	"""The calculated specification rows of a Pre-Assembled template, as
	(group, label, value, unit, order, attribute doctype, options) tuples. Every label is one of
	template_calculations.MANAGED_LABELS, so a recalculation replaces it."""
	from illumenate_lighting.illumenate_lighting.api.webflow_export_v2 import controller_temperature_text
	from illumenate_lighting.illumenate_lighting.template_calculations import dimensions_text

	variants = active_variants(template)
	power = template.get("power_mode")
	rows = []

	def add(group, label, value, unit="", order=50, doctype="", options=None):
		if value:
			rows.append((group, label, value, unit, order, doctype, options))

	if power == REMOTE and template.get("input_voltage"):
		add(
			"Electrical",
			"Input Voltage",
			template.get("input_voltage"),
			"",
			90,
			"ilL-Attribute-Output Voltage",
		)
	elif power == INTEGRAL:
		add("Electrical", "Input Voltage", (template.get("line_voltage") or "").strip(), "", 90)
	add(
		"Environmental",
		"Operating Temperature",
		controller_temperature_text(
			template.get("operating_temp_min_c"), template.get("operating_temp_max_c")
		),
		"",
		120,
	)
	cri = sorted({row.get("cri") for row in variants if row.get("cri")})
	add("Optical", "Color Rendering (CRI)", ", ".join(cri), "CRI", 50)

	levels = _levels(row.get("output_level") for row in variants)
	outputs = [name for name, _rows in _by_output(variants, levels)]
	if outputs:
		add(
			"Performance",
			"Output Options",
			", ".join(levels[name]["label"] for name in outputs),
			"lm/ft",
			10,
			"ilL-Attribute-Output Level",
			[
				{
					"attribute_type": "Output Level",
					"attribute_doctype": "ilL-Attribute-Output Level",
					"code": levels[name]["code"],
					"display_label": levels[name]["label"],
				}
				for name in outputs
			],
		)
	ccts = []
	for name in dict.fromkeys(row.get("cct") for row in variants if row.get("cct")):
		data = (
			frappe.db.get_value("ilL-Attribute-CCT", name, ["cct_name", "code", "kelvin"], as_dict=True) or {}
		)
		ccts.append((_number(data.get("kelvin")) or 0, data.get("code") or "", data.get("cct_name") or name))
	ccts.sort(key=lambda cct: cct[0])
	if ccts:
		add(
			"Optical",
			"Light Color (CCT)",
			", ".join(name for _k, _c, name in ccts),
			"",
			40,
			"ilL-Attribute-CCT",
			[
				{
					"attribute_type": "CCT",
					"attribute_doctype": "ilL-Attribute-CCT",
					"code": code,
					"display_label": name,
				}
				for _k, code, name in ccts
			],
		)
	per_foot = sorted({round(w, 1) for w in (watts_per_foot(row) for row in variants) if w})
	add("Electrical", "Watts per Foot", ", ".join(f"{w:g}" for w in per_foot), "W/ft", 20)
	if power == REMOTE and per_foot:
		footage = sorted({math.ceil(round(SUPPLY_USABLE_WATTS / w, 6)) for w in per_foot}, reverse=True)
		add("Electrical", "Max Footage per 100W Supply", ", ".join(f"{v} ft" for v in footage), "", 35)
	runs = sorted({round(r, 1) for r in (run_feet(row) for row in variants) if r}, reverse=True)
	add("Electrical", "Max Run Length", ", ".join(f"{r:g} ft" for r in runs), "", 30)
	lengths = sorted(
		{_number(row.get("nominal_length_in")) for row in variants if _number(row.get("nominal_length_in"))}
	)
	add("Physical", "Stock Length", ", ".join(spec_length_label(inches) for inches in lengths), "", 31)

	for option_type, field, label, order, doctype in (
		("Lens Appearance", "lens_appearance", "Lens Options", 60, "ilL-Attribute-Lens Appearance"),
		("Mounting Method", "mounting_method", "Mounting Options", 70, "ilL-Attribute-Mounting Method"),
		("Finish", "finish", "Finish Options", 80, "ilL-Attribute-Finish"),
	):
		values = {
			option.get(field)
			for option in template.get("allowed_options") or []
			if option.get("option_type") == option_type and option.get(field) and not _inactive(option)
		}
		if field == "finish":
			values = {
				frappe.db.get_value("ilL-Attribute-Finish", value, "finish_name") or value for value in values
			}
		add(
			"Optical" if field == "lens_appearance" else "Physical",
			label,
			", ".join(sorted(values)),
			"",
			order,
			doctype,
		)

	shortest = None
	if lengths:
		first = [row for row in variants if _number(row.get("nominal_length_in")) == lengths[0]]
		actual = [
			_number(row.get("actual_length_mm")) for row in first if _number(row.get("actual_length_mm"))
		]
		shortest = min(actual) if actual else lengths[0] * 25.4
	width, height = _number(template.get("housing_width_mm")), _number(template.get("housing_height_mm"))
	if width and height:
		add("Physical", "Dimensions", dimensions_text(width, height, shortest), "", 95)
	if template.get("dimming_protocol"):
		label = frappe.db.get_value(
			"ilL-Attribute-Dimming Protocol", template.get("dimming_protocol"), "label"
		)
		add(
			"Control",
			"Dimming",
			label or template.get("dimming_protocol"),
			"",
			100,
			"ilL-Attribute-Dimming Protocol",
		)
	if template.get("warranty_years"):
		add("Performance", "Warranty", f"{template.get('warranty_years')} year(s)", "", 150)
	return rows


# ---------------------------------------------------------------- readiness (WP2)


def readiness_issues(template, include_empty=True):
	"""What a Pre-Assembled template still needs to be ordered and to get its spec sheet, as
	(field, problem) pairs. Empty for a Built In-House template. ``include_empty=False`` leaves
	out "no active Stock Variant", for callers that report it themselves."""
	if not is_pre_assembled(template):
		return []
	issues = []
	variants = active_variants(template)
	if not template.get("power_mode"):
		issues.append(("power_mode", "Choose the Power (Integral or Remote)"))
	if not str(template.get("sku_series_code") or "").upper().startswith(PART_NUMBER_PREFIX):
		issues.append(
			(
				"sku_series_code",
				f"SKU Series Code must start with {PART_NUMBER_PREFIX} (for example LIN-LNC-SW): part numbers are "
				"made from it",
			)
		)
	if not variants and include_empty:
		issues.append((VARIANTS, "Add at least one active Stock Variant"))
	for row in variants:
		if not row.get("item"):
			issues.append(
				(VARIANTS, f"Stock Variant {row.get('variant_code') or row.get('idx')} has no Item")
			)
		if not (_number(row.get("msrp")) or 0) > 0:
			issues.append(
				(VARIANTS, f"Stock Variant {row.get('variant_code') or row.get('idx')} has no MSRP")
			)
	if variants and not any(_number(row.get("delivered_lumens")) for row in variants):
		issues.append((VARIANTS, "No Stock Variant has Delivered Lumens"))
	if variants and not any(variant_lens(template, row) for row in variants):
		issues.append(
			(
				"allowed_options",
				"Give the variants a Lens Appearance, or offer exactly one in Allowed Options",
			)
		)
	if not (_number(template.get("housing_width_mm")) and _number(template.get("housing_height_mm"))):
		issues.append(
			("housing_width_mm", "Housing Width and Height are missing (the Dimensions specification)")
		)
	return issues
