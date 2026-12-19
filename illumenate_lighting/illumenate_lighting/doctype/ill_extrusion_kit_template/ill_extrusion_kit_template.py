# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from illumenate_lighting.illumenate_lighting import template_link, template_listing
from illumenate_lighting.illumenate_lighting.web_listing import apply_product_status

# Tape template categories a kit can hold (CAD catalog plan WP2).
COMPATIBLE_TAPE_CATEGORIES = ("LED Tape", "COB Tape")
# Only tapes in these statuses are added by the width calculation (owner, 2026-12-16).
LISTED_TAPE_STATUSES = ("Active", "Active + Live")
KIT = "ilL-Extrusion-Kit-Template"
TAPE = "ilL-Tape-Neon-Template"
PRODUCT = "ilL-Webflow-Product"


def published_products(names) -> set:
	"""The Webflow Products among names whose Webflow Status is Published."""
	names = [name for name in names if name]
	if not names:
		return set()
	return set(
		frappe.get_all(PRODUCT, filters={"name": ["in", names], "webflow_status": "Published"}, pluck="name")
	)


def tape_fits(category, status, width_mm, size_mm, published) -> bool:
	"""A tape fits a kit when it is LED/COB, Active or Active + Live, its Webflow Product is
	Published (owner, 2026-12-17), and it is no wider than the kit's tape size."""
	return bool(
		category in COMPATIBLE_TAPE_CATEGORIES
		and status in LISTED_TAPE_STATUSES
		and published
		and (width_mm or 0) > 0
		and (size_mm or 0) > 0
		and width_mm <= size_mm
	)


def fitting_tapes(size_mm) -> list[str]:
	"""Tape templates that fit a kit whose Tape compatibility size is size_mm."""
	if not size_mm or size_mm <= 0:
		return []
	tapes = frappe.get_all(
		TAPE,
		filters=[
			["product_category", "in", COMPATIBLE_TAPE_CATEGORIES],
			["product_status", "in", LISTED_TAPE_STATUSES],
			["tape_width_mm", ">", 0],
			["tape_width_mm", "<=", size_mm],
		],
		fields=["name", "webflow_product"],
		order_by="name asc",
	)
	published = published_products([tape.webflow_product for tape in tapes])
	return [tape.name for tape in tapes if tape.webflow_product in published]


def refresh_kits_for_tape(tape):
	"""Re-save the kits whose calculated compatible tapes change because this tape changed.

	Called from the tape template's on_update. Never blocks the tape save:
	a kit that cannot be saved is reported.
	"""
	listed, manual = set(), set()
	for row in frappe.get_all(
		"ilL-Child-Kit-Compatible-Tape",
		filters={"parenttype": KIT, "tape_template": tape.name},
		fields=["parent", "calculated"],
	):
		(listed if row.calculated else manual).add(row.parent)
	kits = frappe.get_all(KIT, fields=["name", "tape_compatibility_size_mm"])
	published = bool(published_products([tape.webflow_product]))
	stale = [
		kit.name
		for kit in kits
		if (
			kit.name not in manual
			and tape_fits(
				tape.product_category,
				tape.product_status,
				tape.tape_width_mm,
				kit.tape_compatibility_size_mm,
				published,
			)
		)
		!= (kit.name in listed)
	]
	failed = []
	for name in stale:
		frappe.db.savepoint("kit_tape_refresh")
		try:
			frappe.get_doc(KIT, name).save(ignore_permissions=True)
		except Exception as error:
			frappe.db.rollback(save_point="kit_tape_refresh")
			frappe.log_error(title=f"Kit tape refresh failed: {tape.name} -> {name}")
			failed.append(f"{name}: {error}")
	if failed:
		frappe.msgprint(
			_("These extrusion kits could not update their compatible tapes:<br>{0}").format(
				"<br>".join(failed)
			),
			indicator="orange",
			title=_("Compatible Tapes"),
		)


def save_tape_products(tapes):
	"""Re-save the Webflow Products of these tape templates, so their calculated kit rows
	follow (owner, 2026-12-19). Never blocks the save that called it: a failure is reported."""
	failed = []
	for tape in sorted({tape for tape in tapes if tape}):
		product = frappe.db.get_value(TAPE, tape, "webflow_product")
		if not product or not frappe.db.exists(PRODUCT, product):
			continue
		frappe.db.savepoint("tape_kit_refresh")
		try:
			frappe.get_doc(PRODUCT, product).save(ignore_permissions=True)
		except Exception as error:
			frappe.db.rollback(save_point="tape_kit_refresh")
			frappe.log_error(title=f"Tape kit refresh failed: {product}")
			failed.append(f"{product}: {error}")
	if failed:
		frappe.msgprint(
			_("These tape products could not update their compatible kits:<br>{0}").format(
				"<br>".join(failed)
			),
			indicator="orange",
			title=_("Compatible Products"),
		)


def changed_tapes(before, after) -> set:
	"""Tape templates added to or removed from a kit's Compatible Tapes."""

	def tapes(doc):
		return {
			row.tape_template
			for row in (doc.get("compatible_tapes") if doc else None) or []
			if row.tape_template
		}

	return tapes(before) ^ tapes(after)


class ilLExtrusionKitTemplate(Document):
	def on_update(self):
		if not template_link.on_template_update(self):
			template_listing.push_to_product(self)
		# The tapes this kit lists or stops listing show the kit on their products.
		save_tape_products(changed_tapes(self.get_doc_before_save(), self))

	def on_trash(self):
		template_link.on_template_trash(self)

	def validate(self):
		"""Validate kit template data."""
		apply_product_status(self)
		template_link.validate_template(self)
		template_listing.refresh_template(self)
		self._validate_allowed_options()
		self._validate_quantities()
		self._calculate_compatible_tapes()
		self._validate_compatible_tapes()

	def _validate_allowed_options(self):
		"""Ensure at least one option per required type is present."""
		if not self.allowed_options:
			return

		option_types_present = {row.option_type for row in self.allowed_options if row.is_active}

		# Warn if critical option types are missing
		recommended = {"Finish", "Lens Appearance", "Endcap Style", "Endcap Color"}
		missing = recommended - option_types_present
		if missing:
			frappe.msgprint(
				_("Recommended option types not yet configured: {0}").format(", ".join(sorted(missing))),
				indicator="orange",
				title=_("Kit Template Setup"),
			)

	def _validate_quantities(self):
		"""Validate component quantities are sensible."""
		if self.profile_stock_length_mm and self.profile_stock_length_mm <= 0:
			frappe.throw(_("Profile stock length must be positive"))
		if self.lens_stock_length_mm and self.lens_stock_length_mm <= 0:
			frappe.throw(_("Lens stock length must be positive"))
		if (self.solid_endcap_qty or 0) < 0:
			frappe.throw(_("Solid endcap quantity cannot be negative"))
		if (self.feed_through_endcap_qty or 0) < 0:
			frappe.throw(_("Feed-through endcap quantity cannot be negative"))
		if (self.mounting_accessory_qty or 0) < 0:
			frappe.throw(_("Mounting accessory quantity cannot be negative"))

	def _calculate_compatible_tapes(self):
		"""Rebuild the Calculated rows from the tapes that fit; rows added by hand stay as they are."""
		fits = fitting_tapes(self.tape_compatibility_size_mm)
		rows = self.get("compatible_tapes") or []
		manual = {row.tape_template for row in rows if not row.calculated}
		kept = [
			row
			for row in rows
			if not row.calculated or (row.tape_template in fits and row.tape_template not in manual)
		]
		present = {row.tape_template for row in kept}
		self.set("compatible_tapes", kept)
		for name in fits:
			if name not in present:
				self.append("compatible_tapes", {"tape_template": name, "calculated": 1})

	def _validate_compatible_tapes(self):
		"""LED and COB tape only (neon is not built into an extrusion), each once, one default at most."""
		rows = self.get("compatible_tapes") or []
		seen = set()
		for row in rows:
			if row.tape_template in seen:
				frappe.throw(_("Row {0}: {1} is listed twice").format(row.idx, row.tape_template))
			seen.add(row.tape_template)
		categories = (
			dict(
				frappe.get_all(
					"ilL-Tape-Neon-Template",
					filters={"name": ["in", sorted(seen)]},
					fields=["name", "product_category"],
					as_list=True,
				)
			)
			if seen
			else {}
		)
		for row in rows:
			if categories.get(row.tape_template) not in COMPATIBLE_TAPE_CATEGORIES:
				frappe.throw(
					_("Row {0}: {1} is not LED or COB tape; only those go in an extrusion kit").format(
						row.idx, row.tape_template
					)
				)
		if sum(1 for row in rows if row.is_default) > 1:
			frappe.throw(_("Only one compatible tape can be the default"))

	def get_allowed_values(self, option_type: str) -> list[str]:
		"""Return active allowed values for a given option type."""
		values = []
		for row in self.allowed_options:
			if row.option_type == option_type and row.is_active:
				field_map = {
					"Finish": "finish",
					"Lens Appearance": "lens_appearance",
					"Mounting Method": "mounting_method",
					"Endcap Style": "endcap_style",
					"Endcap Color": "endcap_color",
				}
				field = field_map.get(option_type)
				if field and getattr(row, field, None):
					values.append(getattr(row, field))
		return values

	def get_default_value(self, option_type: str) -> str | None:
		"""Return the default value for a given option type, if set."""
		for row in self.allowed_options:
			if row.option_type == option_type and row.is_active and row.is_default:
				field_map = {
					"Finish": "finish",
					"Lens Appearance": "lens_appearance",
					"Mounting Method": "mounting_method",
					"Endcap Style": "endcap_style",
					"Endcap Color": "endcap_color",
				}
				field = field_map.get(option_type)
				if field:
					return getattr(row, field, None)
		return None
