"""Which output protocol a power supply must have to feed a light engine."""

import frappe


def supply_output_protocol(spec):
	"""None (match on voltage only) for pixel products, else the engine's input protocol.

	A pixel engine's data protocol (SPI, DMX512) comes from the pixel controller; its power
	supply only provides the voltage.
	"""
	package = spec.get("led_package")
	if package and frappe.db.get_value("ilL-Attribute-LED Package", package, "is_pixel"):
		return None
	return spec.get("input_protocol")
