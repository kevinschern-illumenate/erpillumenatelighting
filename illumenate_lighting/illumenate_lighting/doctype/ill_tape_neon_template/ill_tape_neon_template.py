# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from illumenate_lighting.illumenate_lighting import template_link, template_listing
from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	TAPE_NEON_CATEGORIES,
	spec_categories_for,
)
from illumenate_lighting.illumenate_lighting.doctype.ill_extrusion_kit_template.ill_extrusion_kit_template import (
	COMPATIBLE_TAPE_CATEGORIES,
	refresh_kits_for_tape,
)
from illumenate_lighting.illumenate_lighting.web_listing import apply_product_status


class ilLTapeNeonTemplate(Document):
	"""Template/family for LED Tape, COB Tape and LED Neon products.

	Analogous to ilL-Fixture-Template but for tape and neon product categories.
	Links to tape specs (ilL-Spec-LED Tape) and defines allowed configuration
	options via child tables.
	"""

	def on_update(self):
		if not template_link.on_template_update(self):
			template_listing.push_to_product(self)
		if any(
			self.has_value_changed(f)
			for f in ("tape_width_mm", "product_category", "product_status", "webflow_product")
		):
			refresh_kits_for_tape(self)

	def on_trash(self):
		template_link.on_template_trash(self)

	def validate(self):
		apply_product_status(self)
		template_link.validate_template(self)
		template_listing.refresh_template(self)
		self._validate_product_category()
		self._validate_tape_width()
		self._validate_allowed_specs()

	def _validate_product_category(self):
		if self.product_category not in TAPE_NEON_CATEGORIES:
			frappe.throw("Product Category must be 'LED Tape', 'COB Tape' or 'LED Neon'")

	def _validate_tape_width(self):
		"""LED and COB tape need a width above 0: it decides which kits they fit (owner, 2026-12-19).
		Neon has its own jacket and no width."""
		if self.product_category in COMPATIBLE_TAPE_CATEGORIES and not (self.tape_width_mm or 0) > 0:
			frappe.throw("Tape Width (mm) is required on LED Tape and COB Tape and must be more than 0")

	def _validate_allowed_specs(self):
		"""Ensure linked tape specs match the template's product category.

		A COB Tape template also accepts specs still filed as LED Tape.
		"""
		if not self.allowed_tape_specs:
			return
		accepted = spec_categories_for(self.product_category)
		for row in self.allowed_tape_specs:
			if row.tape_spec:
				spec_category = frappe.db.get_value("ilL-Spec-LED Tape", row.tape_spec, "product_category")
				if spec_category and spec_category not in accepted:
					frappe.throw(
						f"Row {row.idx}: Tape Spec '{row.tape_spec}' has product category "
						f"'{spec_category}' but this template is for '{self.product_category}'"
					)
