"""Reading Pre-Assembled fixture schedule lines (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md).

A Pre-Assembled fixture is an ACCESSORY line on a Stock Variant's Item, marked with Product Type
"Pre-Assembled Linear", with its ``fixture_template`` and its validated configuration in
``variant_selections`` (``stock_fixture_configuration.write_line``). These helpers only read a
line, so the packet, submittal and quote code can use them without the save's imports.
"""

import json

FAMILY = "Pre-Assembled Linear"


def stock_fixture_configuration(line):
	"""The validated Pre-Assembled fixture configuration stored on a schedule line, or None."""
	if (
		not line.get("fixture_template")
		or not line.get("accessory_item")
		or not line.get("variant_selections")
	):
		return None
	raw = line.variant_selections
	try:
		stored = json.loads(raw) if isinstance(raw, str) else raw
	except (TypeError, ValueError):
		return None
	if not isinstance(stored, dict) or stored.get("product_category") != FAMILY:
		return None
	# An Item changed on the quote (schedule sync) no longer names the stored variant.
	if stored.get("item_code") and stored.get("item_code") != line.get("accessory_item"):
		return None
	return stored


def is_stock_fixture_line(line):
	"""A Pre-Assembled fixture line, configured or still pending.

	Product Type alone is not enough: the other families' writers clear ``fixture_template``
	(``LINE_PRODUCT_FIELDS``) but not ``product_type``, so a line reconfigured as a power supply
	would otherwise still read as a Pre-Assembled one.
	"""
	return (
		line.get("manufacturer_type") == "ACCESSORY"
		and bool(line.get("fixture_template"))
		and not line.get("driver_template")
		and (line.get("product_type") == FAMILY or bool(stock_fixture_configuration(line)))
	)


#: Selection keys -> the labels the schedule shows (template_preassembled.STEPS order).
SELECTION_LABELS = (
	("environment_rating", "Environment"),
	("cct", "CCT"),
	("lens_appearance", "Lens"),
	("output_level", "Output"),
	("mounting_method", "Mounting"),
	("finish", "Finish"),
	("length_code", "Length"),
)


def selection_labels(stored):
	"""A stored configuration's choices keyed by their labels, e.g. {"Length": "4ft (48in)"}, for display."""
	selections = (stored or {}).get("selections") or {}
	labels = {}
	for key, label in SELECTION_LABELS:
		value = selections.get(key)
		if value in (None, ""):
			continue
		if key == "length_code":
			value = (stored or {}).get("length_label") or value
		labels[label] = str(value)
	return labels


def line_description(template_name, part_number, item_name=None):
	"""What the line is called: the template name, then our part number (never the vendor's)."""
	parts = [template_name, part_number]
	if item_name and item_name not in parts:
		parts.append(item_name)
	return " · ".join(part for part in parts if part)
