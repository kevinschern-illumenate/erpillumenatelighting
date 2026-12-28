"""Spec sheet data, payload v2 (plan 4.6, D37, D39, DC6): template and product kept apart.

``get_spec_sheet_data(template_doctype, template_id)`` returns::

    {
      "schema_version": 2,
      "context":  {environment, brand, template_doctype, template_id, product},
      "template": everything the template owns (all its fields and tables),
      "product":  null, or only what the Webflow Product owns (no mirrored template data),
      "webflow":  the product's Webflow state for the brand,
      "legacy":   null, or today's flat product record under the old key names,
    }

``legacy`` is the adapter: exactly what ``webflow_export_v2.get_webflow_products`` returns for
the product today (``configurator_options``, ``custom_webflow_status``,
``custom_dimensions_image_2`` and the other old keys), so the n8n nodes and the Vercel
generator keep working until they move to the v2 sections (plan Phase 9).

Every Webflow Product field is classified in ``PRODUCT_FIELDS`` (the product owns it),
``MIRRORED`` (the template owns it; the product holds a copy) or ``NOT_LISTING`` (sync
bookkeeping and switches). ``ownership_table`` lists them for review, and a test keeps the
classification complete when fields are added.
"""

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.web_listing_schema import (
	CONFIGURATOR_FIELD,
	TEMPLATE_DOCTYPES,
	WEBFLOW_PRODUCT_LINKS,
)

PRODUCT = "ilL-Webflow-Product"
SCHEMA_VERSION = 2

# Owned by the Webflow Product: (fieldname, note).
PRODUCT_FIELDS = (
	("product_name", "Listing name"),
	("product_slug", "Webflow slug"),
	("product_type", ""),
	("is_active", ""),
	("webflow_status", "Webflow Status stage; legacy key custom_webflow_status"),
	("webflow_badge", "Badge (D50); legacy key product_badge"),
	("is_discontinued", "Set on save from the Webflow Status and the template status (D48)"),
	("not_fully_launched", "Webflow switch fully-launched (Not fully launched)"),
	("is_configurable", "Shows the configurator on the website"),
	("configurator_intro_text", ""),
	("short_description", ""),
	("features", "Written from web_features on save (plan 4.17)"),
	("web_features", "Features table (Title, Description); written into features"),
	("featured_image", ""),
	("series_family_image", ""),
	("gallery_images", ""),
	("documents", "Includes the spec sheet row built from the template (D19)"),
	("attribute_links", "Mirrors the template on every save (plan 4.17)"),
	("compatible_products", "Hand rows, plus calculated Recommended With power supply rows (plan 4.17)"),
	("driver_spec", "Spec link (Driver, Component)"),
	("controller_spec", "Spec link (Controller)"),
	("profile_spec", "Spec link (Component)"),
	("lens_spec", "Spec link (Component)"),
	("tape_spec", "Spec link (Component)"),
	("accessory_spec", "Spec link (Accessory)"),
	("portal_item", "Item sold on the portal"),
)

# Owned by the template; the Webflow Product holds a copy: product field -> template field.
MIRRORED = {
	"product_category": "product_category",
	"series": "series",
	"webflow_template_status": "product_status",
	"sublabel": "sublabel",
	"dimensions_image": "dimensions_image",
	"min_length_mm": "min_length_mm",
	"max_length_mm": "max_length_mm",
	"length_increment_mm": "length_increment_mm",
	"feed_lengths": "feed_lengths",
	"kit_components": "kit_components",
	"configurator_options": CONFIGURATOR_FIELD,
	"webflow_specifications": "specifications",
	"certifications": "certifications",
	"beam_angle": "beam_angle",
	"operating_temp_min_c": "operating_temp_min_c",
	"operating_temp_max_c": "operating_temp_max_c",
	"l70_life_hours": "l70_life_hours",
	"warranty_years": "warranty_years",
	"fixture_weight_per_foot_grams": "fixture_weight_per_foot_grams",
	"target_brands": "target_brands",
	**{field: "name" for field in WEBFLOW_PRODUCT_LINKS.values()},
}

# Not listing data: switches and sync bookkeeping (reported under "webflow").
NOT_LISTING = (
	"auto_populate_configurator_options",
	"product_badge",
	"sync_targets",
	"webflow_item_id",
	"webflow_collection_slug",
	"last_synced_at",
	"sync_status",
	"sync_error_message",
)

ROW_META = {
	"name",
	"owner",
	"creation",
	"modified",
	"modified_by",
	"docstatus",
	"idx",
	"parent",
	"parentfield",
	"parenttype",
	"doctype",
}
DOC_META = ROW_META - {"name"}


def _clean(value):
	if isinstance(value, list):
		return [_clean(row) for row in value]
	if isinstance(value, dict):
		return {
			key: _clean(item)
			for key, item in value.items()
			if key not in ROW_META and not key.startswith("__")
		}
	return value


def template_section(template):
	"""Everything the template owns: all its fields and tables."""
	from illumenate_lighting.illumenate_lighting import template_preassembled

	data = template.as_dict()
	result = {
		key: _clean(value) for key, value in data.items() if key not in DOC_META and not key.startswith("__")
	}
	result["doctype"] = template.doctype
	if template.doctype in ("ilL-Controller-Template", "ilL-Driver-Template"):
		result.update(series_details(result.get("series")))
	if template_preassembled.is_pre_assembled(template) and result.get("sku_series_code"):
		# The sheet's SERIES block starts our part numbers: LIN-LNC-SW, not the template code.
		result["series_code"] = result["sku_series_code"]
	if template.doctype == "ilL-Driver-Template":
		from illumenate_lighting.illumenate_lighting.api.webflow_export_v2 import (
			controller_temperature_text,
		)

		result["operating_temperature"] = (
			controller_temperature_text(result.get("operating_temp_min_c"), result.get("operating_temp_max_c"))
			or ""
		)
	return result


def series_details(series):
	"""A controller or driver sheet's SERIES block: the template's Series link as its code and name
	(owner, 2026-12-02). Empty without a Series, so the sheet keeps the template code."""
	if not series:
		return {}
	found = frappe.db.get_value("ilL-Attribute-Series", series, ["code", "series_name"], as_dict=True)
	if not found:
		return {}
	return {"series_code": found.get("code") or "", "series_name": found.get("series_name") or ""}


def led_packages(template):
	"""The LED packages of the template's tapes: its allowed tape offerings (fixtures) or allowed
	tape specs (Tape/Neon; owner, 2026-11-19), for the spec sheet's gradient lines."""
	offerings = [
		row.get("tape_offering")
		for row in template.get("allowed_tape_offerings") or []
		if row.get("tape_offering")
	]
	specs = [row.get("tape_spec") for row in template.get("allowed_tape_specs") or [] if row.get("tape_spec")]
	packages = []
	if offerings:
		packages += frappe.get_all(
			"ilL-Rel-Tape Offering", filters={"name": ["in", offerings]}, pluck="led_package"
		)
	if specs:
		packages += frappe.get_all("ilL-Spec-LED Tape", filters={"name": ["in", specs]}, pluck="led_package")
	return sorted({package for package in packages if package})


def environment_ratings(template):
	"""{environment rating: its code} for the ratings of the template's allowed tape specs
	(Tape/Neon). The code is the IP Rating step's code (Dry 20, Damp 54, Wet 67), so the spec
	sheet can tie the Dry/Damp/Wet Rated badges to the IP Rating step (owner, 2026-12-02)."""
	names = sorted(
		{row.get("environment_rating") for row in template.get("allowed_tape_specs") or [] if row.get("environment_rating")}
	)
	if not names:
		return {}
	rows = frappe.get_all(
		"ilL-Attribute-Environment Rating", filters={"name": ["in", names]}, fields=["name", "code"]
	)
	return {row.name: row.code for row in rows if row.code}


def mounting_accessories(template):
	"""The template's mounting accessories for the spec sheet (owner, 2026-11-19): each active
	ilL-Rel-Mounting-Accessory-Map row's Accessory Item (code) and that item's Item Name (label),
	once per item, in the order the rows were made."""
	if template.doctype not in ("ilL-Tape-Neon-Template", "ilL-Fixture-Template"):
		return []
	items = frappe.get_all(
		"ilL-Rel-Mounting-Accessory-Map",
		filters={"template_type": template.doctype, "fixture_template": template.name, "is_active": 1},
		pluck="accessory_item",
		order_by="creation asc",
	)
	result = []
	for item in items:
		if item and item not in [row["code"] for row in result]:
			result.append({"code": item, "label": frappe.db.get_value("Item", item, "item_name") or item})
	return result


def product_section(product):
	"""Only what the Webflow Product owns (mirrored template data is left out)."""
	data = product.as_dict()
	return {"name": product.name, **{field: _clean(data.get(field)) for field, _note in PRODUCT_FIELDS}}


def webflow_section(product, brand):
	"""The product's Webflow state for ``brand`` (per-brand sync row first, then the legacy one)."""
	row = next(
		(r for r in product.get("sync_targets") or [] if r.get("brand") == brand),
		None,
	)
	source = row or product
	return {
		"webflow_status": product.get("webflow_status"),
		"is_active": product.get("is_active"),
		"webflow_item_id": source.get("webflow_item_id"),
		"sync_status": source.get("sync_status") or "Never Synced",
		"last_synced_at": source.get("last_synced_at"),
		"per_brand": bool(row),
	}


UNSAFE_IN_FILE_NAMES = set('/\\:*?"<>|')


# The tag that makes each spec sheet file unique, printed on the sheet too (owner, 2026-11-04).
TAG_LENGTH = 6
STAMP_TIMEZONE = "America/Los_Angeles"


def spec_sheet_naming(template, brand, tag=None, now=None):
	"""File names and the sheet's stamp for one generation (owner, 2026-11-04).

	- ``spec_sheet_file_name``: the stored file, ``<Brand>_<Name>_Spec Sheet_<TAG>.pdf``. The
	  tag makes the name unique, so Frappe adds nothing of its own.
	- ``spec_sheet_display_name``: what ERPNext lists (File Name), without the tag.
	- ``spec_sheet_tag``: 6 characters, uppercase, made before the PDF is drawn.
	- ``spec_sheet_stamp``: ``<TAG>.<MMDDYY>`` for the sheet's #generated-date, the date in
	  Pacific time.
	"""
	import secrets
	from datetime import datetime
	from zoneinfo import ZoneInfo

	tag = (tag or secrets.token_hex(TAG_LENGTH))[:TAG_LENGTH].upper()
	now = now or datetime.now(ZoneInfo(STAMP_TIMEZONE))
	display = spec_sheet_file_name(template, brand)
	stem = display[: -len(".pdf")] if display.endswith(".pdf") else display
	return {
		"spec_sheet_file_name": f"{stem}_{tag}.pdf",
		"spec_sheet_display_name": display,
		"spec_sheet_tag": tag,
		"spec_sheet_stamp": f"{tag}.{now:%m%d%y}",
	}


def spec_sheet_file_name(template, brand=None):
	"""``<Brand>_<Display Name>_Spec Sheet.pdf`` (owner, 2026-11-03), for example
	``ilLumenate Lighting_Rainier [SF] Extrusion Kit_Spec Sheet.pdf``. Display Name, else
	Template Name, else the record name.

	Spaces, brackets, dots and other characters are kept; only characters that are unsafe in
	file names (path separators, ``: * ? " < > |`` and control characters) are dropped.
	"""
	from illumenate_lighting.illumenate_lighting.spec_sheet_route import brand_name

	name = (
		(template.get("display_name") or "").strip()
		or (template.get("template_name") or "").strip()
		or template.name
	)
	parts = [brand_name(brand) if brand else "", name, "Spec Sheet.pdf"]

	def clean(text):
		text = "".join(ch for ch in text if ch not in UNSAFE_IN_FILE_NAMES and ch.isprintable())
		return " ".join(text.split())

	return "_".join(clean(part) for part in parts if clean(part))


def _product_type(template):
	from illumenate_lighting.illumenate_lighting.template_listing import product_type_for

	return product_type_for(template)


def _include_configurator(brand):
	"""Whether the brand gets configurator data (the export strips it otherwise)."""
	try:
		from illumenate_lighting.illumenate_lighting.api.webflow_brand import resolve_brand

		config = resolve_brand(brand, allow_inactive=True)
	except Exception:
		return True
	return bool(config is None or config.get("include_configurator_payload", True))


def _base_url():
	try:
		from frappe.utils import get_url

		return get_url()
	except Exception:
		return None


def _environment():
	configured = frappe.conf.get("illumenate_environment")
	if configured:
		return configured
	site = getattr(frappe.local, "site", "") or ""
	return "staging" if "staging" in site else "production"


def _brand(template, brand=None):
	"""The template's own brand (its one enabled Target Brand). A spec sheet is only ever made
	for that brand: asking for another one, or for a template with no brand, is refused
	(owner, 2026-11-02)."""
	enabled = [
		row.brand for row in template.get("target_brands") or [] if row.get("enabled") and row.get("brand")
	]
	if not enabled:
		frappe.throw(
			_("Set the Target Brand on {0} {1} before generating its spec sheet.").format(
				template.doctype, template.name
			)
		)
	if brand and brand != enabled[0]:
		frappe.throw(
			_("{0} {1} is listed under {2}; a spec sheet for {3} cannot be made from it.").format(
				template.doctype, template.name, enabled[0], brand
			)
		)
	return enabled[0]


def _legacy(product_name, brand):
	from illumenate_lighting.illumenate_lighting.api.webflow_export_v2 import get_webflow_products

	products = get_webflow_products(brand=brand, product_slug=product_name, limit=1).get("products") or []
	return products[0] if products else None


def build(template, product, brand, legacy=None):
	"""Pure apart from the documents passed in: the v2 payload."""
	return {
		"schema_version": SCHEMA_VERSION,
		"context": {
			"environment": _environment(),
			"brand": brand,
			"template_doctype": template.doctype,
			"template_id": template.name,
			"product": product.name if product else None,
			# The Webflow spec sheet template page is chosen by product type.
			# Always the template's (owner, 2026-11-03): templates may have no Webflow Product.
			"product_type": _product_type(template),
			"include_configurator": _include_configurator(brand),
			# The fixture spec sheet shows the gradient line of these (owner, 2026-11-13).
			"led_packages": led_packages(template),
			# Mounting Accessories section (LED Neon; owner, 2026-11-19).
			"mounting_accessories": mounting_accessories(template),
			# Dry/Damp/Wet Rated badges follow the IP Rating step (Tape; owner, 2026-12-02).
			"environment_ratings": environment_ratings(template),
			# The PDF's file name: <Brand>_<Display Name>_Spec Sheet.pdf (owner, 2026-11-03).
			**spec_sheet_naming(template, brand),
			# Images and files are stored as /files/...; prefix this to make them absolute.
			"base_url": _base_url(),
		},
		"template": template_section(template),
		"product": product_section(product) if product else None,
		"webflow": webflow_section(product, brand) if product else None,
		"legacy": legacy,
	}


@frappe.whitelist()
def get_spec_sheet_data(template_doctype, template_id, brand=None, check_ready=True):
	"""Spec sheet data for one template, payload v2 (see the module docstring).

	Refuses a template that is missing what its spec sheet needs (``spec_sheet_check``), so the
	spec workflow stops at its first step whoever started it (owner, 2026-11-03).
	``check_ready=False`` is for the staging checks only.
	"""
	if template_doctype not in TEMPLATE_DOCTYPES:
		frappe.throw(_("{0} is not a product template.").format(template_doctype))
	if not frappe.has_permission(template_doctype, "read", doc=template_id):
		frappe.throw(_("You don't have permission to read this template."), frappe.PermissionError)
	template = frappe.get_doc(template_doctype, template_id)
	brand = _brand(template, brand)
	if frappe.parse_json(check_ready) if isinstance(check_ready, str) else check_ready:
		from illumenate_lighting.illumenate_lighting.spec_sheet_check import check
		from illumenate_lighting.illumenate_lighting.vendor_spec import refuse_generation

		refuse_generation(template)
		missing = check(template)["missing"]
		if missing:
			frappe.throw(
				_("{0} {1} is not ready for a spec sheet. Missing: {2}").format(
					template_doctype, template_id, "; ".join(missing)
				),
				title=_("Spec sheet not ready"),
			)
	name = template.get("webflow_product")
	product = None
	if name and frappe.db.get_value(PRODUCT, name, WEBFLOW_PRODUCT_LINKS[template_doctype]) == template.name:
		product = frappe.get_doc(PRODUCT, name)
	legacy = _legacy(product.name, brand) if product else template_record(template, brand)
	return build(template, product, brand, legacy)


def template_record(template, brand):
	"""The ``legacy`` record for a template with no Webflow Product: the same export code run
	on a temporary, unsaved product (``webflow_export_v2.export_template_record``)."""
	from illumenate_lighting.illumenate_lighting.api.webflow_export_v2 import export_template_record

	return export_template_record(template, brand)


# Keys only a real Webflow Product fills; empty in a template-only record.
PRODUCT_ONLY_KEYS = (
	"name",
	"product_slug",
	"webflow_status",
	"custom_webflow_status",
	"webflow_badge",
	"product_badge",
	"is_discontinued",
	"short_description",
	"features",
	"features_json",
	"featured_image",
	"series_family_image",
	"gallery_images",
	"documents",
	"compatible_products",
	"configurator_intro_text",
	"webflow_item_id",
	"webflow_collection_slug",
	"last_synced_at",
	"sync_status",
	"sync_error_message",
	"creation",
	"modified",
	"is_configurable",
	"driver_spec",
	"controller_spec",
	"profile_spec",
	"lens_spec",
	"tape_spec",
	"accessory_spec",
)


def compare_records(real, built):
	"""Pure: keys whose values differ between the real export and the template-only record,
	leaving out the keys only a real product fills."""
	keys = (set(real) | set(built)) - set(PRODUCT_ONLY_KEYS)
	return sorted(key for key in keys if frappe.as_json(real.get(key)) != frappe.as_json(built.get(key)))


@frappe.whitelist(methods=["POST"])
def check_template_records(limit_per_type=2):
	"""Staging check: for linked templates, build the template-only record and compare it with
	the real export. ``differences`` should be empty. System Manager only."""
	frappe.only_for("System Manager")
	report = []
	for doctype in TEMPLATE_DOCTYPES:
		for name in frappe.get_all(
			doctype, filters={"webflow_product": ["is", "set"]}, pluck="name", limit=int(limit_per_type)
		):
			template = frappe.get_doc(doctype, name)
			brand = _brand(template)
			entry = {"template": (doctype, name), "product": template.webflow_product}
			try:
				real = _legacy(template.webflow_product, brand)
				if not real:
					entry["skipped"] = "product not exported for the brand"
				else:
					entry["differences"] = compare_records(real, template_record(template, brand))
			except Exception as error:
				entry["error"] = str(error)
			report.append(entry)
	return report


def ownership_table():
	"""Rows (product field, owner, template field, legacy key) for the review table."""
	legacy_keys = {
		"webflow_status": "custom_webflow_status",
		"webflow_badge": "product_badge",
		"dimensions_image": "custom_dimensions_image_2 / dimensions_image_dark",
		"webflow_specifications": "specifications",
	}
	rows = [(field, "Webflow Product", "", legacy_keys.get(field, field)) for field, _note in PRODUCT_FIELDS]
	rows += [
		(field, "Template", template_field, legacy_keys.get(field, field))
		for field, template_field in MIRRORED.items()
	]
	rows += [(field, "Not listing data", "", field) for field in NOT_LISTING]
	return rows


@frappe.whitelist(methods=["POST"])
def check_spec_sheet_data(limit_per_type=1):
	"""Staging check: build the payload for linked templates of each type. System Manager only.

	For each template doctype, the first ``limit_per_type`` linked templates. Reports errors,
	and whether ``legacy`` is present and equal to the export (it is the export, so a
	mismatch means the export changed between the two calls).
	"""
	frappe.only_for("System Manager")
	report = []
	for doctype in TEMPLATE_DOCTYPES:
		names = frappe.get_all(
			doctype, filters={"webflow_product": ["is", "set"]}, pluck="name", limit=int(limit_per_type)
		)
		for name in names:
			entry = {"template": (doctype, name)}
			try:
				data = get_spec_sheet_data(doctype, name, check_ready=False)
				entry["product"] = data["context"]["product"]
				entry["brand"] = data["context"]["brand"]
				entry["legacy"] = "present" if data["legacy"] else "not exported for this brand"
				entry["template_fields"] = len(data["template"])
				if data["legacy"]:
					again = _legacy(data["context"]["product"], data["context"]["brand"])
					entry["legacy_matches_export"] = frappe.as_json(again) == frappe.as_json(data["legacy"])
			except Exception as error:
				entry["error"] = str(error)
			report.append(entry)
	return report
