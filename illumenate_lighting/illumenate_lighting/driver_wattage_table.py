# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The wattage table on driver templates (owner, 2026-12-08).

The power supply spec sheet lays its specs out with one column per wattage: the distinct Max
Wattage of the template's active variants' specs (single-output specs only), lowest first. A
column whose variants differ in a value (one per form) prints a line per form, "value (form
code)"; equal values print once. An empty cell is a dash; a row empty in every column and a
section with no rows are left out. One row per section, label and column, rebuilt on save.
"""

import frappe

from illumenate_lighting.illumenate_lighting.template_delivered_lumens import NOT_REACHED

FIELD = "wattage_specs"
DOCTYPE = "ilL-Driver-Template"
FIXTURE = "ilL-Fixture-Template"
SPEC = "ilL-Spec-Driver"
SECTIONS = ("Specifications", "Input", "Output", "Dimming")
DIMMING_PREFIX = "Dimming ("
CURRENT_TYPES = {"VAC": "AC", "VDC": "DC"}


def _g(value):
	return f"{float(value):g}"


def _text_or_number(spec, text_field, number_field, unit=""):
	"""The typed text, else the number with its unit (0.99, 20A)."""
	if text_field and spec.get(text_field):
		return spec.get(text_field)
	return f"{_g(spec.get(number_field))}{unit}" if spec.get(number_field) else None


def _voltage(spec):
	low, high = spec.get("input_voltage_min"), spec.get("input_voltage_max")
	volts = list(dict.fromkeys(_g(v) for v in (low, high) if v))
	if volts:
		text = " - ".join(f"{v}V" for v in volts)
		current = CURRENT_TYPES.get(spec.get("input_voltage_type") or "")
		text = f"{text} {current}" if current else text
	else:
		text = spec.get("input_voltage")
	if text and spec.get("input_frequency"):
		text = f"{text} @ {spec.get('input_frequency')}"
	return text


def _max_input(spec):
	text = _text_or_number(spec, "max_input_current_text", "max_input_a", "A")
	at_v = spec.get("max_input_a_at_v")
	if text and at_v and not spec.get("max_input_current_text"):
		return f"{text} @ {_g(at_v)}V AC"
	return text


def spec_cells(spec, protocol_labels, voltage_labels):
	"""Pure: [(section, label, value)] for one driver spec, in sheet order, rows without a value
	left out. ``protocol_labels``: protocol name -> label; ``voltage_labels``: Output Voltage
	name -> dc_voltage ("24V")."""
	from illumenate_lighting.illumenate_lighting.api.webflow_export_v2 import controller_dimensions_text

	dc_voltage = voltage_labels.get(spec.get("voltage_output")) if spec.get("voltage_output") else None
	cells = [
		("Specifications", "Voltage / Frequency", _voltage(spec)),
		("Specifications", "Power Factor", _text_or_number(spec, "power_factor_text", "power_factor")),
		("Specifications", "Total Harmonic Distortion", spec.get("thd_text")),
		("Specifications", "Efficiency", _text_or_number(spec, "efficiency_text", "efficiency")),
		("Specifications", "Start Up Time", spec.get("start_up_time")),
		("Specifications", "Minimum Load", spec.get("minimum_load")),
		(
			"Specifications",
			"Dimensions",
			controller_dimensions_text(spec.get("width_mm"), spec.get("height_mm"), spec.get("depth_mm")),
		),
		("Input", "Inrush Current", _text_or_number(spec, "inrush_text", "inrush_a", "A")),
		("Input", "Maximum Input Current", _max_input(spec)),
		("Output", "Output Voltage", f"{dc_voltage} DC" if dc_voltage else None),
		("Output", "Maximum Output Current", _text_or_number(spec, None, "max_wattage", "W")),
	]
	for row in spec.get("input_protocols") or []:
		if row.get("protocol") and row.get("dimming_range"):
			label = protocol_labels.get(row.get("protocol")) or row.get("protocol")
			cells.append(("Dimming", f"{DIMMING_PREFIX}{label})", row.get("dimming_range")))
	draw = _text_or_number(spec, None, "dim_current_draw_ma", "mA")
	cells.append(("Dimming", "0-10V Current Draw", draw))
	return [(section, label, value) for section, label, value in cells if value]


def table(columns):
	"""Pure: the rows. ``columns``: [(column label, [(form label, spec_cells), ...])] in column
	order. Returns [{section, spec_label, column_label, value}] by section, then label (first
	seen), then column."""
	labels = {}  # section -> [label] in first-seen order
	values = {}  # (section, label, column) -> {entry index: value}
	for column, forms in columns:
		for index, (_form, cells) in enumerate(forms):
			for section, label, value in cells:
				if label not in labels.setdefault(section, []):
					labels[section].append(label)
				values.setdefault((section, label, column), {})[index] = value
	sections = [s for s in SECTIONS if s in labels] + [s for s in labels if s not in SECTIONS]
	rows = []
	for section in sections:
		for label in labels[section]:
			for column, forms in columns:
				found = values.get((section, label, column))
				if not found:
					value = NOT_REACHED
				else:
					# Distinct (form, value) pairs, first seen first: two specs of one form
					# with different values each get a line; equal pairs print once.
					per_form = list(
						dict.fromkeys(
							(form, found.get(index, NOT_REACHED)) for index, (form, _c) in enumerate(forms)
						)
					)
					if len({v for _f, v in per_form}) == 1:
						value = per_form[0][1]
					else:
						value = "\n".join(f"{v} ({form})" for form, v in per_form)
				rows.append({"section": section, "spec_label": label, "column_label": column, "value": value})
	return rows


def _form_code(template, variant):
	form = variant.get("form")
	if form:
		for option in template.get("allowed_options") or []:
			if (
				option.get("option_type") == "Form"
				and option.get("attribute_link") == form
				and option.get("is_active") != 0
				and option.get("option_code")
			):
				return option.get("option_code")
		code = frappe.db.get_value("ilL-Attribute-Driver-Form", form, "code")
		if code:
			return code
	return variant.get("variant_code")


def rows_for(template):
	"""The template's wattage table, read from its active variants' driver specs."""
	by_wattage = {}  # max_wattage -> {(form label, spec name): spec}
	for variant in template.get("variants") or []:
		if variant.get("is_active") == 0 or not variant.get("driver_spec"):
			continue
		try:
			spec = frappe.get_doc(SPEC, variant.get("driver_spec"))
		except frappe.DoesNotExistError:
			continue
		if (spec.get("outputs_count") or 0) > 1 or not spec.get("max_wattage"):
			continue
		key = (_form_code(template, variant), variant.get("driver_spec"))
		by_wattage.setdefault(float(spec.get("max_wattage")), {}).setdefault(key, spec)
	protocol_labels, voltage_labels = {}, {}
	for forms in by_wattage.values():
		for spec in forms.values():
			for row in spec.get("input_protocols") or []:
				name = row.get("protocol")
				if name and name not in protocol_labels:
					protocol_labels[name] = (
						frappe.db.get_value("ilL-Attribute-Dimming Protocol", name, "label") or name
					)
			name = spec.get("voltage_output")
			if name and name not in voltage_labels:
				voltage_labels[name] = frappe.db.get_value("ilL-Attribute-Output Voltage", name, "dc_voltage")
	return table(
		[
			(
				f"{wattage:g}W",
				[
					(form, spec_cells(spec, protocol_labels, voltage_labels))
					for (form, _name), spec in forms.items()
				],
			)
			for wattage, forms in sorted(by_wattage.items())
		]
	)


def web_rows(rows):
	"""Pure: [(label, value)] for the web listing, one per label: the value once when every
	column has it, else a "column: value" line per column. The Dimming (protocol) rows become
	one Dimming row, a "protocol: range" line each, or "protocol (column): range" per column when
	the columns differ (owner, 2026-12-10)."""
	labels = {}  # label -> [(column, value)]
	for row in rows:
		labels.setdefault(row["spec_label"], []).append((row["column_label"], row["value"]))

	def merged(cells):
		if len({value for _c, value in cells}) == 1:
			return cells[0][1]
		return "\n".join(f"{column}: {value}" for column, value in cells)

	result = []
	dimming = []  # the Dimming row's lines, filled in place
	for label, cells in labels.items():
		if label.startswith(DIMMING_PREFIX) and label.endswith(")"):
			if not dimming:
				result.append(("Dimming", dimming))
			protocol = label[len(DIMMING_PREFIX) : -1]
			if len({value for _c, value in cells}) == 1:
				dimming.append(f"{protocol}: {cells[0][1]}")
			else:
				dimming.extend(f"{protocol} ({column}): {value}" for column, value in cells)
		else:
			result.append((label, merged(cells)))
	return [(label, "\n".join(value) if value is dimming else value) for label, value in result]


def refresh(template):
	"""Rebuild the table. Called from template_listing.refresh_template.

	A Pre-Assembled fixture template keeps its Stock Lengths in the same field
	(``template_preassembled.stock_length_rows``); every other fixture template's stays empty.
	"""
	meta = getattr(template, "meta", None)
	if meta is not None and not meta.has_field(FIELD):
		return
	if template.doctype == FIXTURE:
		from illumenate_lighting.illumenate_lighting import template_preassembled

		preassembled = template_preassembled.is_pre_assembled(template)
		if preassembled or template.get(FIELD):
			template.set(FIELD, template_preassembled.stock_length_rows(template) if preassembled else [])
		return
	if template.doctype != DOCTYPE:
		return
	template.set(FIELD, rows_for(template))
