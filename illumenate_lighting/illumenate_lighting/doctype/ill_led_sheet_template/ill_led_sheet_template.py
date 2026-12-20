# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from illumenate_lighting.illumenate_lighting import template_link, template_listing
from illumenate_lighting.illumenate_lighting.web_listing import apply_product_status


class ilLLEDSheetTemplate(Document):
	def on_update(self):
		if not template_link.on_template_update(self):
			template_listing.push_to_product(self)

	def on_trash(self):
		template_link.on_template_trash(self)

	def validate(self):
		apply_product_status(self)
		template_link.validate_template(self)
		template_listing.refresh_template(self)
		from illumenate_lighting.illumenate_lighting.api.environment_codes import sync_sheet_template

		# Environment codes come from the rating (Dry 20 / Damp 54 / Wet 67), not per template.
		sync_sheet_template(self)
		self._validate_allowed_specs()
		self._check_offer()

	def _validate_allowed_specs(self):
		if not self.allowed_specs:
			return
		for row in self.allowed_specs:
			if not row.spec:
				continue
			spec_series = frappe.db.get_value("ilL-Spec-LED-Sheet", row.spec, "sku_series_code")
			if spec_series and self.sku_series_code and spec_series != self.sku_series_code:
				frappe.throw(
					f"Row {row.idx}: LED Sheet Spec '{row.spec}' has series '{spec_series}' "
					f"but this template uses '{self.sku_series_code}'"
				)

	def _check_offer(self):
		"""Refuse options buyers cannot tell apart; flag choices that cannot be configured."""
		flags = frappe.flags
		if not self.is_active or any(
			flags.get(f) for f in ("in_install", "in_migrate", "in_import", "in_patch")
		):
			return
		from frappe.utils import escape_html

		from illumenate_lighting.illumenate_lighting.api.led_sheet_configurator import template_offer_problems

		try:
			problems = template_offer_problems(self)
		except Exception:
			# The check advises; a catalog it cannot read must not stop the template being saved.
			frappe.log_error(title=f"LED Sheet template check failed: {self.name}"[:140])
			return
		if problems["errors"]:
			frappe.throw("<br>".join(escape_html(text) for text in problems["errors"]))
		if problems["warnings"]:
			frappe.msgprint(
				"<br>".join(escape_html(text) for text in problems["warnings"]),
				title="LED Sheet configurator check",
				indicator="orange",
			)
