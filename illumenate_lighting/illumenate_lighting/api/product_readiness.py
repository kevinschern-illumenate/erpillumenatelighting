"""Read-only channel preflight. Incomplete authoring drafts remain saveable.

Readiness is evaluated against current linked records, not a cached green flag.
The dependency manifest invalidates approval when a referenced master changes.
"""

import hashlib
import json

import frappe

from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	TAPE_NEON_CATEGORIES,
	fingerprint,
	same_template_family,
)
from illumenate_lighting.illumenate_lighting.api.product_projection import project_product, safe_document_url
from illumenate_lighting.illumenate_lighting.portal.staff import allowed
from illumenate_lighting.illumenate_lighting.web_listing_schema import TEMPLATE_DOCTYPES, added_fieldnames
from illumenate_lighting.illumenate_lighting.web_listing_source import Listing


def require_catalog_reader():
	if not any(allowed(capability) for capability in ("catalog", "engineering", "integration")):
		frappe.throw("Product authoring staff access required", frappe.PermissionError)


@frappe.whitelist()
def authoring_preview(doctype, name):
	require_catalog_reader()
	from illumenate_lighting.illumenate_lighting.api.authoring_contract import record_issues
	from illumenate_lighting.portal_staff_permissions import authoring_permissions

	if doctype not in authoring_permissions([doctype]) or not doctype.startswith("ilL-"):
		frappe.throw("Choose a supported authoring record")
	doc = frappe.get_doc(doctype, name)
	if not frappe.has_permission(doctype, "read", doc=doc):
		frappe.throw("Authoring record access required", frappe.PermissionError)
	_, issues = dependency_manifest(doc)
	issues.extend(record_issues(doctype, doc.as_dict()))
	return {"issues": issues, "ready": not issues, "affected": affected_products(doctype, name)}


TEMPLATES = {
	"Fixture Template": ("fixture_template", "ilL-Fixture-Template", "allowed_tape_offerings"),
	"LED Tape": ("tape_neon_template", "ilL-Tape-Neon-Template", "allowed_tape_specs"),
	"COB Tape": ("tape_neon_template", "ilL-Tape-Neon-Template", "allowed_tape_specs"),
	"LED Neon": ("tape_neon_template", "ilL-Tape-Neon-Template", "allowed_tape_specs"),
	"LED Sheet": ("led_sheet_template", "ilL-LED-Sheet-Template", "allowed_specs"),
	"Driver": ("driver_template", "ilL-Driver-Template", "variants"),
	"Controller": ("controller_template", "ilL-Controller-Template", "variants"),
}
SKIP_LINKS = {
	"webflow_product",
	"target_brands",
	"sync_targets",
	"webflow_sync_targets",
	"compatible_products",
}
VOLATILE = {
    # Core Frappe
    "modified", "creation", "owner", "modified_by", "_user_tags",
    "_comments", "_assign", "_liked_by", "idx", "docstatus",
    
    # Sync Status
    "webflow_sync_status", "sync_status", "webflow_item_id", "last_synced_at",
    
    # Documents and PDF Attachments
    "documents",                  # The child table name on ilL-Webflow-Product
    "spec_sheet",                 # Field on ilL-Tape-Neon-Template
    "spec_submittal_template",    # Field on ilL-Tape-Neon-Template
}


def unpublished_fields(doctype):
	"""Template Web Listing fields, kept out of dependency hashes.

	The export reads them into the publication payload, which is hashed already, so
	leaving them out of the template's record hash keeps approvals from resetting when
	listings move onto templates.
	"""
	return added_fieldnames(doctype) if doctype in TEMPLATE_DOCTYPES else ()


def content_record(value):
	if isinstance(value, dict):
		return {key: content_record(item) for key, item in value.items() if key not in VOLATILE}
	if isinstance(value, list):
		return [content_record(item) for item in value]
	return value


# Fixtures with many tape offerings link well over 400 records (owner, 2026-11-19: 3,000).
MAX_DEPENDENCIES = 3000
MAX_DEPTH = 8


def dependency_manifest(root):
	"""Bounded traversal of declared product/master links and child-row links.

	Records past the bounds are not checked; one issue says how many (owner, 2026-11-19: one
	line, not one per record).
	"""
	seen, records, issues = set(), [], []
	skipped = []

	def visit(doc, depth):
		key = (doc.doctype, doc.name)
		if key in seen:
			return
		seen.add(key)
		if len(seen) > MAX_DEPENDENCIES or depth > MAX_DEPTH:
			skipped.append(key)
			return
		data = json.loads(frappe.as_json(doc.as_dict()))
		for fieldname in unpublished_fields(doc.doctype):
			data.pop(fieldname, None)
		records.append({"doctype": doc.doctype, "name": doc.name, "hash": fingerprint(content_record(data))})
		if doc.get("disabled") or (doc.meta.has_field("is_active") and not doc.get("is_active")):
			issues.append(
				{"record": doc.name, "field": "is_active", "message": "Referenced record is inactive"}
			)
		walk(doc, doc.meta, depth)
		# Eligibility and compatibility maps point at templates/specs, so an
		# outbound-only Link traversal would miss safety-critical dependencies.
		for doctype, filters in related_dependencies(doc):
			rows = frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=201)
			if len(rows) > 200:
				issues.append(
					{
						"record": doc.name,
						"field": "dependencies",
						"message": f"Review more than 200 {doctype} associations",
					}
				)
			for name in rows[:200]:
				visit(frappe.get_doc(doctype, name), depth + 1)

	def walk(row, meta, depth):
		for field in meta.fields:
			link_type = row.get(field.options) if field.fieldtype == "Dynamic Link" else field.options
			if (
				field.fieldname in SKIP_LINKS
				or field.fieldname in unpublished_fields(meta.name)
				or not row.get(field.fieldname)
			):
				continue
			if field.fieldtype == "Table":
				for child in row.get(field.fieldname):
					# Disabled choices are not offered or required by this product.
					child_meta = frappe.get_meta(field.options)
					if child_meta.has_field("is_active") and not child.get("is_active"):
						continue
					walk(child, child_meta, depth)
			elif field.fieldtype in ("Attach", "Attach Image") and str(row.get(field.fieldname)).startswith(
				("/files/", "/private/files/")
			):
				file_name = frappe.db.get_value("File", {"file_url": row.get(field.fieldname)}, "name")
				if not file_name:
					issues.append(
						{"record": row.name, "field": field.fieldname, "message": "Attached file is missing"}
					)
				elif ("File", file_name) not in seen:
					seen.add(("File", file_name))
					file = frappe.get_doc("File", file_name)
					if int(file.file_size or 0) > 20 * 1024 * 1024:
						issues.append(
							{
								"record": row.name,
								"field": field.fieldname,
								"message": "Publication files must be at most 20 MiB",
							}
						)
					else:
						content = file.get_content()
						records.append(
							{
								"doctype": "File",
								"name": file_name,
								"hash": hashlib.sha256(content if isinstance(content, bytes) else content.encode("utf-8")).hexdigest(),
							}
						)
			elif field.fieldtype in ("Link", "Dynamic Link") and (
				link_type == "Item"
				or (link_type or "").startswith(
					(
						"ilL-Spec-",
						"ilL-Attribute-",
						"ilL-Rel-",
						"ilL-Fixture-Template",
						"ilL-Tape-Neon-Template",
						"ilL-LED-Sheet-Template",
						"ilL-Driver-Template",
						"ilL-Controller-Template",
					)
				)
			):
				name = row.get(field.fieldname)
				if frappe.db.exists(link_type, name):
					visit(frappe.get_doc(link_type, name), depth + 1)
				else:
					issues.append(
						{
							"record": row.name,
							"field": field.fieldname,
							"message": f"Missing {link_type}: {name}",
						}
					)

	visit(root, 0)
	if skipped:
		issues.append(
			{
				"record": root.name,
				"field": "dependencies",
				"message": (
					f"{len(skipped)} linked records were not checked: the dependency graph is larger "
					f"than {MAX_DEPENDENCIES} records or deeper than {MAX_DEPTH} links"
				),
			}
		)
	return sorted(records, key=lambda row: (row["doctype"], row["name"])), issues


def related_dependencies(doc):
	if doc.doctype in ("ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-LED-Sheet-Template"):
		yield (
			"ilL-Rel-Driver-Eligibility",
			{"template_type": doc.doctype, "fixture_template": doc.name, "is_active": 1, "is_allowed": 1},
		)
	if doc.doctype == "ilL-Fixture-Template":
		for doctype in ("ilL-Rel-Endcap-Map", "ilL-Rel-Mounting-Accessory-Map"):
			yield doctype, {"fixture_template": doc.name, "is_active": 1}
	if doc.doctype == "ilL-Spec-LED Tape":
		yield "ilL-Rel-Leader-Cable-Map", {"tape_spec": doc.name, "is_active": 1}
	if doc.doctype == "ilL-Spec-Profile":
		yield "ilL-Rel-Profile Lens", {"profile_spec": doc.name, "is_active": 1}
	if doc.doctype == "ilL-Attribute-Finish":
		yield "ilL-Rel-Finish Endcap Color", {"finish": doc.name, "is_active": 1}


def evaluate(product, channel="cms"):
	if channel not in ("cms", "portal", "configure", "pdf"):
		raise ValueError("Unknown product channel")
	if isinstance(product, str):
		product = frappe.get_doc("ilL-Webflow-Product", product)
	if not isinstance(product, Listing):
		product = Listing(product)
	projection = project_product(product.as_dict())
	dependencies, issues = dependency_manifest(product.source)

	def issue(record, field, message):
		issues.append({"record": record, "field": field, "message": message})

	for field in ("product_name", "product_slug", "product_type"):
		if not product.get(field):
			issue(product.name, field, "Required for this channel")
	for error in projection["validation_errors"]:
		issue(product.name, error["field"], "Correct invalid configurator choice JSON")
	if channel == "cms":
		from illumenate_lighting.illumenate_lighting.web_listing_migration import template_link
		from illumenate_lighting.illumenate_lighting.web_listing_schema import INTERNAL_STATUS

		linked_doctype, linked_name = template_link(product.source)
		if linked_doctype and frappe.db.get_value(linked_doctype, linked_name, "product_status") == INTERNAL_STATUS:
			issue(linked_name, "product_status", "Internal Only templates stay off the website; set the template to Active + Live first")
	if channel in ("cms", "portal"):
		for field in ("featured_image", "short_description"):
			if not product.get(field):
				issue(product.name, field, "Add product imagery and description before publication")
		for row in product.get("documents") or []:
			if row.document_file and not safe_document_url(row.document_file):
				issue(product.name, "documents", "Public literature must use a public file or HTTPS URL")
		if product.featured_image and not safe_document_url(product.featured_image):
			issue(product.name, "featured_image", "Use an approved public image")
	template_info = TEMPLATES.get(product.product_type)
	strip_warnings = []
	if template_info and (product.is_configurable or channel in ("configure", "pdf")):
		field, doctype, choices = template_info
		if not product.get(field) or not frappe.db.exists(doctype, product.get(field)):
			issue(product.name, field, "Select the matching family template")
		else:
			template = frappe.get_doc(doctype, product.get(field))
			from illumenate_lighting.illumenate_lighting import template_preassembled

			pre_assembled = template_preassembled.is_pre_assembled(template)
			if pre_assembled:
				# A vendor-built fixture: its Stock Variants are what can be ordered.
				choices = template_preassembled.VARIANTS
			if not any(
				row.get("is_active") if "is_active" in row.as_dict() else True
				for row in template.get(choices) or []
			):
				issue(template.name, choices, "Add at least one active compatible specification")
			if product.product_type in TAPE_NEON_CATEGORIES and not same_template_family(
				product.product_type, template.product_category
			):
				issue(template.name, "product_category", "Template family does not match product")
			# No Spec Submittal Template check (owner, 2026-11-19): the generated spec sheets replace
			# spec submittals entirely.
			if product.is_configurable or channel in ("configure", "pdf"):
				from illumenate_lighting.illumenate_lighting.api.authoring_contract import record_issues

				for dependency in dependencies:
					if dependency["doctype"].startswith("ilL-"):
						master = frappe.get_doc(dependency["doctype"], dependency["name"])
						issues.extend(record_issues(master.doctype, master.as_dict()))
				if pre_assembled:
					problems = template_preassembled.readiness_issues(template, include_empty=False)
					for field_name, problem in problems:
						issue(template.name, field_name, problem)
				elif template.doctype == "ilL-Fixture-Template":
					from illumenate_lighting.illumenate_lighting.api.guardrail_audits import _audit_template

					coverage = _audit_template(template.name)
					for key in (
						"missing_endcap_maps",
						"missing_mounting_maps",
						"missing_leader_maps",
						"missing_tape_offerings",
						"ambiguous_mappings",
					):
						if coverage[key]:
							issue(
								template.name,
								key,
								"Resolve compatibility coverage: " + json.dumps(coverage[key], default=str),
							)
				_electrical_preflight(template, dependencies, issue)
				strip_warnings = tape_strip_warnings(template)
	if channel in ("portal", "configure") and not template_info and product.get("portal_item"):
		from illumenate_lighting.illumenate_lighting.portal.standard_products import choices

		if not choices(product):
			issue(product.name, "portal_item", "Choose an enabled sales Item with a stock UOM")
	return {
		"product": product.name,
		"channel": channel,
		"ready": not issues,
		"issues": issues,
		"warnings": (media_warnings(product) if channel in ("cms", "portal") else []) + strip_warnings,
		"dependencies": dependencies,
		"revision_hash": fingerprint({"version": 1, "dependencies": dependencies}),
		"projection": projection,
	}


HERO_MIN_WIDTH = 1200
NON_WEB_IMAGE_SUFFIXES = (".tif", ".tiff", ".bmp")
LINEAR_PRODUCT_TYPES = {"Fixture Template", "Extrusion Kit", "LED Tape", "COB Tape", "LED Neon"}


def media_warnings(product):
	"""Media checks (plan 5.1) reported as warnings, so nothing publishable today is blocked."""
	from illumenate_lighting.illumenate_lighting.web_listing_migration import template_link

	warnings = []

	def warn(record, field, message):
		warnings.append({"record": record, "field": field, "message": message})

	source = getattr(product, "source", None) or product
	doctype, name = template_link(source)
	if doctype and name:
		hero = frappe.db.get_value(doctype, name, "hero_image")
		if not hero:
			warn(name, "hero_image", "Add the main product image (hero image) on the template")
		elif not safe_document_url(hero):
			warn(name, "hero_image", "Use a public image for the hero image")
		elif hero.lower().split("?")[0].endswith(NON_WEB_IMAGE_SUFFIXES):
			warn(name, "hero_image", "Use a JPEG, PNG or WebP hero image instead of TIFF/BMP")
		else:
			width = _image_width(hero)
			if width and width < HERO_MIN_WIDTH:
				warn(name, "hero_image", f"Hero image is {width} px wide; use at least {HERO_MIN_WIDTH} px")
	for row in product.get("gallery_images") or []:
		label = f"gallery_images row {row.get('idx') or '?'}"
		if row.get("image") and not safe_document_url(row.get("image")):
			warn(product.name, label, "Use a public image for gallery images")
		if row.get("image") and not (row.get("alt_text") or "").strip():
			warn(product.name, label, "Add alt text to this gallery image")
	if product.get("product_type") in LINEAR_PRODUCT_TYPES and not product.get("dimensions_image"):
		warn(product.name, "dimensions_image", "Add a dimensions image for this linear product")
	return warnings


def _image_width(url):
	"""Width of a local public image, or None when it cannot be read cheaply."""
	if not url.startswith("/files/"):
		return None
	file_name = frappe.db.get_value("File", {"file_url": url.split("?")[0]}, "name")
	if not file_name:
		return None
	try:
		from PIL import Image

		with Image.open(frappe.get_doc("File", file_name).get_full_path()) as image:
			return image.size[0]
	except Exception:
		return None


def _electrical_preflight(template, dependencies, issue):
	from illumenate_lighting.illumenate_lighting.api.driver_catalog import candidates
	from illumenate_lighting.illumenate_lighting.api.led_sheet_bundle import feed_limit
	from illumenate_lighting.illumenate_lighting.api.supply_protocol import supply_output_protocol

	if template.doctype not in ("ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-LED-Sheet-Template"):
		return
	for dependency in dependencies:
		if dependency["doctype"] not in ("ilL-Spec-LED Tape", "ilL-Spec-LED-Sheet"):
			continue
		spec = frappe.get_doc(dependency["doctype"], dependency["name"])
		try:
			drivers, _ = candidates(
				template.doctype, template.name, spec.input_voltage, supply_output_protocol(spec)
			)
			if not drivers:
				raise ValueError("Add active compatible driver eligibility for included-power configurations")
			if spec.doctype == "ilL-Spec-LED-Sheet":
				watts = float(
					spec.total_sheet_watts
					or float(spec.watts_per_sqft or 0)
					* float(spec.sheet_width_ft or 0)
					* float(spec.sheet_height_ft or 0)
				)
				feed_limit(watts, drivers, spec.max_panels_per_feed)
		except (ValueError, frappe.ValidationError) as exc:
			issue(spec.name, "driver_eligibility", str(exc))


def tape_strip_warnings(template):
	"""Profile heat check for a multi-strip Fixture Template (a warning, never a block).

	Two strips double the load on the extrusion: compare the heaviest allowed tape's
	W/ft x strips with the profile's ``max_w_per_ft`` (Max Tape Load) when it is set.
	"""
	from illumenate_lighting.illumenate_lighting.api import tape_strips

	if template.doctype != "ilL-Fixture-Template":
		return []
	count, _mode = tape_strips.strip_setup(template)
	if count <= 1 or not template.get("default_profile_spec"):
		return []
	rated = frappe.db.get_value("ilL-Spec-Profile", template.default_profile_spec, "max_w_per_ft")
	try:
		rated = float(rated or 0)
	except (TypeError, ValueError):
		rated = 0
	if rated <= 0:
		return []
	warnings = []
	for row in template.get("allowed_tape_offerings") or []:
		offering = row.get("tape_offering")
		if not offering:
			continue
		values = frappe.db.get_value(
			"ilL-Rel-Tape Offering", offering, ["tape_spec", "watts_per_ft_override"], as_dict=True
		)
		if not values:
			continue
		per_strip = float(
			values.get("watts_per_ft_override")
			or frappe.db.get_value("ilL-Spec-LED Tape", values.get("tape_spec"), "watts_per_foot")
			or 0
		)
		total = tape_strips.fixture_watts_per_ft(per_strip, count)
		if total > rated + 1e-9:
			warnings.append(
				{
					"record": template.name,
					"field": "tape_strip_count",
					"message": (
						f"{offering}: {count} strips x {per_strip:g} W/ft = {total:g} W/ft, over the "
						f"profile's rated {rated:g} W/ft (Max Tape Load)"
					),
				}
			)
	return warnings


@frappe.whitelist()
def preview(product, channel="cms"):
	require_catalog_reader()
	return evaluate(product, channel)


@frappe.whitelist()
def affected_products(doctype, name, after=None, limit=25):
	"""Bounded dependency impact report, also covering maps reached in reverse."""
	require_catalog_reader()
	limit = max(1, min(int(limit), 50))
	rows = frappe.get_all(
		"ilL-Webflow-Product",
		filters={"name": [">", after]} if after else {},
		pluck="name",
		order_by="name asc",
		limit_page_length=limit + 1,
	)
	result = []
	for product in rows[:limit]:
		dependencies, issues = dependency_manifest(frappe.get_doc("ilL-Webflow-Product", product))
		if any(row["doctype"] == doctype and row["name"] == name for row in dependencies):
			result.append(
				{"product": product, "dependency_hash": fingerprint(dependencies), "issues": issues}
			)
	return {"products": result, "next_cursor": rows[limit - 1] if len(rows) > limit else None}
