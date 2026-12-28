# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from illumenate_lighting.illumenate_lighting import template_link, template_listing, template_preassembled
from illumenate_lighting.illumenate_lighting.api import tape_strips
from illumenate_lighting.illumenate_lighting.web_listing import apply_product_status

# Maps each allowed-option type to the Link field that carries its value.
_ALLOWED_OPTION_VALUE_FIELD = {
	"Finish": "finish",
	"Lens Appearance": "lens_appearance",
	"Mounting Method": "mounting_method",
	"Endcap Style": "endcap_style",
	"Power Feed Type": "power_feed_type",
	"Environment Rating": "environment_rating",
	"Feed Direction": "feed_direction",
}


class ilLFixtureTemplate(Document):
	def on_update(self):
		if not template_link.on_template_update(self):
			template_listing.push_to_product(self)
		# Pre-Assembled templates: each Stock Variant's Item sells at its MSRP.
		template_preassembled.sync_selling_prices(self)

	def on_trash(self):
		template_link.on_template_trash(self)

	def validate(self):
		apply_product_status(self)
		template_link.validate_template(self)
		# Pre-Assembled templates: their Stock Variants, before the tables are calculated from them.
		template_preassembled.validate(self)
		template_listing.refresh_template(self)
		self._dedupe_allowed_options()
		self._validate_tape_strips()

	def _validate_tape_strips(self):
		"""Normalise the strip count (blank or 0 = 1) and feed mode; refuse bad values.

		A count above 1 needs a feed mode; a count of 1 clears it. Changing the
		count on a template that open Quotations or Sales Orders already use only
		affects builds made from now on, so warn the author.
		"""
		try:
			count, mode = tape_strips.validate_fields(self.get("tape_strip_count"), self.get("tape_strip_feed_mode"))
		except ValueError as exc:
			frappe.throw(str(exc))
		self.tape_strip_count = count
		self.tape_strip_feed_mode = mode
		if self.is_new():
			return
		before = self.get_doc_before_save()
		if not before:
			return
		if tape_strips.strip_setup(before) == (count, mode):
			return
		open_documents = _open_documents_using(self.name)
		if open_documents:
			frappe.msgprint(
				f"Tape strips changed to {tape_strips.describe(count, mode) or '1 tape strip'}. "
				f"{open_documents} open Quotation or Sales Order line(s) use this template: their saved "
				"builds keep the old strip count; only fixtures configured from now on use the new one.",
				title="Tape strips changed",
				indicator="orange",
			)

	def _dedupe_allowed_options(self):
		"""Remove duplicate ``(option_type, value)`` rows from allowed_options.

		S5: first-match pricing (``configurator_engine`` uses ``matching_rows[0]``)
		is row-order dependent, so duplicate option rows make pricing
		non-deterministic. Keep the first row for each distinct
		``(option_type, value)`` pair and drop the rest.
		"""
		rows = self.get("allowed_options") or []
		if not rows:
			return

		seen = set()
		kept = []
		for row in rows:
			option_type = getattr(row, "option_type", None)
			value_field = _ALLOWED_OPTION_VALUE_FIELD.get(option_type)
			value = getattr(row, value_field, None) if value_field else None
			key = (option_type, value)
			if option_type == "Feed Direction":
				# The same direction may be offered at the start and, separately, at the end.
				key += (getattr(row, "feed_position", None) or "Both",)
			if key in seen:
				continue
			seen.add(key)
			kept.append(row)

		if len(kept) != len(rows):
			self.set("allowed_options", kept)


def _open_documents_using(template):
	"""Open (draft or submitted, not closed) Quotation / Sales Order lines whose build uses ``template``."""
	total = 0
	for parent, child, statuses in (
		("Quotation", "Quotation Item", ("Lost", "Ordered", "Expired", "Cancelled")),
		("Sales Order", "Sales Order Item", ("Completed", "Closed", "Cancelled")),
	):
		try:
			rows = frappe.db.sql(
				f"""
				select count(*) from `tab{child}` child
				join `tab{parent}` parent on parent.name = child.parent
				join `tabilL-Configured-Fixture` build on build.name = child.ill_configured_fixture
				where build.fixture_template = %s and parent.docstatus < 2
					and parent.status not in %s
				""",
				(template, statuses),
			)
		except Exception:
			# The custom link column is missing on a site without the commercial fields.
			continue
		total += int(rows[0][0] if rows else 0)
	return total


# ──────────────────────────────────────────────────────────
# Default section order for auto-populate
# ──────────────────────────────────────────────────────────
SECTION_ORDER_DEFAULTS = {
	"Series": 1,
	"Dry/Wet": 2,
	"CCT": 3,
	"Output": 4,
	"Lens": 5,
	"Mounting": 6,
	"Finish": 7,
	"Start Feed Type": 8,
	"End Feed Type": 9,
}


def _add_rows(doc, section_name, section_order, pairs):
	"""Append option rows for *section_name* if none already exist.

	*pairs* is a list of ``(code, label)`` tuples.  Duplicates (by code)
	are collapsed so each code appears at most once.
	"""
	existing = {
		r.section_name for r in (doc.get("part_number_builder") or [])
	}
	if section_name in existing:
		return

	seen = set()
	option_order = 0
	for code, label in pairs:
		if not code:
			continue
		if code in seen:
			continue
		seen.add(code)
		option_order += 1
		doc.append("part_number_builder", {
			"section_name": section_name,
			"section_order": section_order,
			"option_code": code,
			"option_label": label,
			"option_order": option_order,
		})


def _sync_rows(doc, section_name, section_order, pairs, live_codes):
	"""Bring an existing *section_name* in line with the current attribute codes.

	Unlike ``_add_rows`` this also updates a populated section, for sections whose
	codes are re-assigned on the attribute (Environment Rating moved from I/O to
	20/54/67).  A row whose label matches a pair takes the pair's code; a row
	whose code no attribute uses any more (*live_codes*) is stale and removed;
	any other row is a manual entry and kept.  Pairs not yet shown by label or
	code are appended.  Returns True when the section changed.
	"""
	rows = [r for r in (doc.get("part_number_builder") or []) if r.section_name == section_name]
	if not rows:
		_add_rows(doc, section_name, section_order, pairs)
		return bool(pairs)

	codes_by_label = {label: code for code, label in pairs if code}
	changed = False
	for row in rows:
		code = codes_by_label.get(row.option_label)
		if code and row.option_code != code:
			row.option_code = code
			changed = True
		elif not code and row.option_code not in live_codes:
			doc.remove(row)
			changed = True

	kept = [r for r in doc.get("part_number_builder") if r.section_name == section_name]
	shown = {r.option_label for r in kept} | {r.option_code for r in kept}
	option_order = max((r.option_order or 0 for r in kept), default=0)
	for code, label in pairs:
		if not code or label in shown or code in shown:
			continue
		shown.update((code, label))
		option_order += 1
		doc.append("part_number_builder", {
			"section_name": section_name,
			"section_order": kept[0].section_order if kept else section_order,
			"option_code": code,
			"option_label": label,
			"option_order": option_order,
		})
		changed = True
	return changed


def sync_environment_section(doc):
	"""Re-sync the "Dry/Wet" section to the template's Environment Rating codes."""
	pairs = _options_for_type(
		doc, "Environment Rating", "environment_rating",
		"ilL-Attribute-Environment Rating",
	)
	live_codes = set(frappe.get_all("ilL-Attribute-Environment Rating", pluck="code"))
	return _sync_rows(doc, "Dry/Wet", SECTION_ORDER_DEFAULTS["Dry/Wet"], pairs, live_codes)


def _options_for_type(doc, option_type, link_field, attr_doctype, code_field="code", label_field="label"):
	"""Return ``(code, label)`` pairs from allowed_options of *option_type*."""
	pairs = []
	for opt in (doc.allowed_options or []):
		if getattr(opt, "option_type", None) != option_type:
			continue
		if not getattr(opt, "is_active", True):
			continue
		linked = getattr(opt, link_field, None)
		if not linked:
			continue
		attr_doc = frappe.get_cached_doc(attr_doctype, linked)
		code = getattr(attr_doc, code_field, "") or ""
		label = getattr(attr_doc, label_field, "") or ""
		if code:
			pairs.append((code, label))
	return pairs


@frappe.whitelist()
def populate_part_number_builder(docname):
	"""Auto-fill empty sections of the Part Number Builder child table.

	Only sections that have **no existing rows** are populated — manual
	edits are preserved.  The Dry/Wet section is the exception: its codes
	are re-synced to the current Environment Rating codes (see
	``sync_environment_section``).
	"""
	doc = frappe.get_doc("ilL-Fixture-Template", docname)
	if template_preassembled.is_pre_assembled(doc):
		# Its part number is <SKU Series Code>-<Variant Code> (LIN-...): there is no builder to fill.
		return False

	# ── Series ──
	if doc.series:
		series_doc = frappe.get_cached_doc("ilL-Attribute-Series", doc.series)
		code = getattr(series_doc, "code", "") or ""
		label = getattr(series_doc, "series_name", "") or ""
		if code:
			_add_rows(doc, "Series", SECTION_ORDER_DEFAULTS["Series"], [(code, label)])

	# ── Dry/Wet  (Environment Rating) ──
	sync_environment_section(doc)

	# ── CCT  (from tape offerings) ──
	cct_pairs = []
	for ato in (doc.allowed_tape_offerings or []):
		to_doc = frappe.get_cached_doc("ilL-Rel-Tape Offering", ato.tape_offering)
		if to_doc.cct:
			cct_doc = frappe.get_cached_doc("ilL-Attribute-CCT", to_doc.cct)
			code = getattr(cct_doc, "code", "") or ""
			label = getattr(cct_doc, "cct_name", "") or ""
			if code:
				cct_pairs.append((code, label))
	if cct_pairs:
		_add_rows(doc, "CCT", SECTION_ORDER_DEFAULTS["CCT"], cct_pairs)

	# ── Output  (from tape offerings → output level) ──
	output_pairs = []
	for ato in (doc.allowed_tape_offerings or []):
		to_doc = frappe.get_cached_doc("ilL-Rel-Tape Offering", ato.tape_offering)
		if to_doc.output_level:
			ol_doc = frappe.get_cached_doc("ilL-Attribute-Output Level", to_doc.output_level)
			code = getattr(ol_doc, "sku_code", "") or ""
			label = getattr(ol_doc, "output_level_name", "") or ""
			if code:
				output_pairs.append((code, label))
	if output_pairs:
		_add_rows(doc, "Output", SECTION_ORDER_DEFAULTS["Output"], output_pairs)

	# ── Lens  (Lens Appearance) ──
	pairs = _options_for_type(
		doc, "Lens Appearance", "lens_appearance",
		"ilL-Attribute-Lens Appearance",
	)
	if pairs:
		_add_rows(doc, "Lens", SECTION_ORDER_DEFAULTS["Lens"], pairs)

	# ── Mounting  (Mounting Method) ──
	pairs = _options_for_type(
		doc, "Mounting Method", "mounting_method",
		"ilL-Attribute-Mounting Method",
	)
	if pairs:
		_add_rows(doc, "Mounting", SECTION_ORDER_DEFAULTS["Mounting"], pairs)

	# ── Finish ──
	pairs = _options_for_type(
		doc, "Finish", "finish",
		"ilL-Attribute-Finish",
		label_field="finish_name",
	)
	if pairs:
		_add_rows(doc, "Finish", SECTION_ORDER_DEFAULTS["Finish"], pairs)

	# ── Start Feed Type  (Power Feed Type) ──
	pairs = _options_for_type(
		doc, "Power Feed Type", "power_feed_type",
		"ilL-Attribute-Power Feed Type",
	)
	if pairs:
		_add_rows(doc, "Start Feed Type", SECTION_ORDER_DEFAULTS["Start Feed Type"], pairs)

	# ── End Feed Type  (Endcap Style) ──
	pairs = _options_for_type(
		doc, "Endcap Style", "endcap_style",
		"ilL-Attribute-Endcap Style",
	)
	if pairs:
		_add_rows(doc, "End Feed Type", SECTION_ORDER_DEFAULTS["End Feed Type"], pairs)

	doc.save(ignore_permissions=True)
	return doc.as_dict()
