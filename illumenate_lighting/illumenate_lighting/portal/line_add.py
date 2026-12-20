"""Append one new line to a schedule document (extracted verbatim from ``api.portal.add_schedule_line``).

This is the single-line validator shared by "Add line" and the schedule import (plan 3.4). It
returns an error message, or None once the line is appended; the caller saves the schedule.

An OTHER line may name a library fixture type (``fixture_type_ref``, ``portal.fixture_types``): its
empty other-manufacturer fields are filled from the type, the line records the type and version, and
without an uploaded spec sheet the type's spec sheet becomes the line's primary document.
"""

import json
import uuid

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.api.configuration_contract import TAPE_NEON_CATEGORIES
from illumenate_lighting.illumenate_lighting.utils import parse_positive_int


def _pre_assembled_template(line_data):
	"""For a line naming a Pre-Assembled fixture template: the template when it is active, else "".
	None for every other line."""
	manufacturer = line_data.get("manufacturer_type", "ILLUMENATE")
	template = line_data.get("fixture_template")
	if manufacturer not in ("ILLUMENATE", "ACCESSORY"):
		return None
	if not template and line_data.get("product_type") != "Pre-Assembled Linear":
		return None
	values = (
		frappe.db.get_value("ilL-Fixture-Template", template, ["is_active", "build_type"], as_dict=True)
		if template
		else None
	)
	marked = line_data.get("product_type") == "Pre-Assembled Linear"
	if not isinstance(values, dict) or values.get("build_type") != "Pre-Assembled":
		# Any other fixture template (or one not found) is not intercepted here, unless the line
		# itself asks for a Pre-Assembled fixture.
		return "" if marked else None
	return template if values.get("is_active") else ""


def _stock_fixture_item(line):
	"""Write ``line`` as a configured Pre-Assembled fixture when its Item is an active Stock
	Variant's; otherwise leave it the plain accessory line it is."""
	if not line.get("accessory_item"):
		return
	from illumenate_lighting.illumenate_lighting.api.stock_fixture_configurator import configuration_for_item

	result = configuration_for_item(line.accessory_item)
	if not result:
		return
	from illumenate_lighting.illumenate_lighting.portal.stock_fixture_configuration import write_line

	write_line(line, result)


def append_line(schedule, line_data, is_sales_staff):
	from illumenate_lighting.illumenate_lighting.api.portal import (
		is_extrusion_kit_group,
		is_power_supply_group,
	)

	library = None
	if line_data.get("fixture_type_ref"):
		from illumenate_lighting.illumenate_lighting.portal.fixture_types import apply_library

		if (line_data.get("manufacturer_type") or "OTHER") != "OTHER":
			return _("A library fixture type is another manufacturer's fixture")
		line_data, library = apply_library(
			{**line_data, "manufacturer_type": "OTHER"}, line_data["fixture_type_ref"]
		)
		if library is None:
			return _("Fixture type {0} is not in your library").format(line_data["fixture_type_ref"])

	line = schedule.append("lines", {})
	line.line_id = line_data.get("line_id")
	line.qty = parse_positive_int(line_data.get("qty", 1), default=1, minimum=1)
	line.location = line_data.get("location")
	line.manufacturer_type = line_data.get("manufacturer_type", "ILLUMENATE")
	line.notes = line_data.get("notes")

	if line.manufacturer_type == "ILLUMENATE":
		line.product_type = line_data.get("product_type")
		line.fixture_template = line_data.get("fixture_template")
		line.tape_neon_template = line_data.get("tape_neon_template")
		if line.tape_neon_template:
			# The series decides LED Tape / COB Tape / LED Neon, whatever the group is called.
			category = frappe.db.get_value("ilL-Tape-Neon-Template", line.tape_neon_template, "product_category")
			if category in TAPE_NEON_CATEGORIES:
				line.product_type = category
		line.led_sheet_template = line_data.get("led_sheet_template")
		line.kit_template = line_data.get("kit_template")
		if line.kit_template or is_extrusion_kit_group(line.product_type):
			# Kit lines are always configured later through the kit configurator.
			if not line.kit_template or not frappe.db.get_value(
				"ilL-Extrusion-Kit-Template", line.kit_template, "is_active"
			):
				return _("Choose an active Extrusion Kit")
			line.product_type = "Extrusion Kit"
			line.configuration_status = "Pending"
		else:
			line.configuration_status = (
				line_data.get("configuration_status", "Pending") if is_sales_staff else "Pending"
			)

	pre_assembled = _pre_assembled_template(line_data)
	if pre_assembled is not None:
		# A Pre-Assembled (vendor-built) fixture: an ACCESSORY line on one of its Stock Variants'
		# Items, picked later in the stock fixture configurator (portal.stock_fixture_configuration).
		if not pre_assembled:
			return _("Choose an active Pre-Assembled fixture")
		for field in ("tape_neon_template", "led_sheet_template", "kit_template", "configured_fixture"):
			line.set(field, None)
		line.manufacturer_type = "ACCESSORY"
		line.product_type = "Pre-Assembled Linear"
		line.fixture_template = pre_assembled
		line.configuration_status = "Pending"
		return None

	if line.manufacturer_type == "ACCESSORY" and (
		line_data.get("driver_template") or is_power_supply_group(line_data.get("accessory_product_type"))
	):
		# Power supply lines pick an ilL-Driver-Template and are configured later in the
		# power supply configurator, which resolves the ilL-Spec-Driver Item.
		line.driver_template = line_data.get("driver_template")
		if not line.driver_template or not frappe.db.get_value(
			"ilL-Driver-Template", line.driver_template, "is_active"
		):
			return _("Choose an active power supply")
		line.accessory_product_type = line_data.get("accessory_product_type")
		line.configuration_status = "Pending"
	elif line.manufacturer_type == "ACCESSORY":
		line.accessory_product_type = line_data.get("accessory_product_type")
		line.accessory_item = line_data.get("accessory_item")
		line.accessory_item_name = line_data.get("accessory_item_name")
		# Store variant attribute selections as JSON for display
		variant_selections = line_data.get("variant_selections")
		if variant_selections:
			if isinstance(variant_selections, str):
				line.variant_selections = variant_selections
			else:
				line.variant_selections = json.dumps(variant_selections)
		# For accessories, set configuration_status to Configured since no config needed
		line.configuration_status = "Configured"
		# A Pre-Assembled fixture's Item picked from its Item Group: the configured fixture line.
		_stock_fixture_item(line)

	if line.manufacturer_type == "OTHER":
		line.manufacturer_name = line_data.get("manufacturer_name")
		line.fixture_model_number = line_data.get("fixture_model_number")
		line.trim_info = line_data.get("trim_info")
		line.housing_model_number = line_data.get("housing_model_number")
		line.driver_model_number = line_data.get("driver_model_number")
		line.lamp_info = line_data.get("lamp_info")
		line.dimming_protocol = line_data.get("dimming_protocol")
		line.input_voltage = line_data.get("input_voltage")
		line.other_finish = line_data.get("other_finish")
		from illumenate_lighting.illumenate_lighting.system_design import dealer_data

		dealer_data.apply(line, line_data)
		from illumenate_lighting.illumenate_lighting.portal.files import finalize_spec

		if line_data.get("spec_sheet"):
			frappe.throw(_("Upload the specification and provide its File ID."))
		if line_data.get("spec_sheet_file_id"):
			line.spec_sheet = finalize_spec(line_data["spec_sheet_file_id"], schedule.name)
		if library is not None:
			from illumenate_lighting.illumenate_lighting.portal.fixture_types import (
				attach_primary,
				library_file,
			)

			line.fixture_type_ref = library["name"]
			line.fixture_type_version = int(library.get("version") or 1)
			file = None if line_data.get("spec_sheet_file_id") else library_file(library)
			if file:
				line.line_key = line.get("line_key") or uuid.uuid4().hex
				attach_primary(schedule.name, line, file)

	return None
