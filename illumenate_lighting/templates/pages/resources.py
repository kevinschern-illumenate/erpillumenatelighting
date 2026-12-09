# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""
Portal Resources Page Controller

Publicly available specification sheets from Webflow products.
"""

import re
from pathlib import Path

import frappe
from frappe import _

no_cache = 1


TOOLKIT_DIR = Path(__file__).resolve().parents[2] / "public" / "cad_toolkit"
READINESS_REPORT_URL = "/app/query-report/CAD Catalog Readiness"
# The CAD Catalog Readiness report's roles: only they see the banner (its link would refuse anyone else).
READINESS_ROLES = frozenset({"System Manager", "ilL Engineering", "ilL Applications Engineer"})
READINESS_CACHE_KEY = "illumenate:cad_catalog_readiness_counts"
READINESS_CACHE_SECONDS = 600
TOOLKIT_URL = "/assets/illumenate_lighting/cad_toolkit/"
CATALOG_URL = "/api/method/illumenate_lighting.illumenate_lighting.system_design.api.download_cad_catalog"
BLUEBEAM_KIT_URL = (
	"/api/method/illumenate_lighting.illumenate_lighting.system_design.api.download_bluebeam_kit"
)


def get_context(context):
	"""Get context for the resources portal page."""
	context.spec_sheets = _get_webflow_spec_sheets()
	context.drawing_tools = drawing_tools()
	if context.drawing_tools:
		from illumenate_lighting.illumenate_lighting.portal.page_scripts import script_version

		context.resources_js_version = script_version("resources")
	# The fixture type library (/portal/fixture-types) needs a signed-in user.
	context.fixture_type_library = frappe.session.user != "Guest"
	context.title = _("Specification Sheets")
	context.no_cache = 1
	return context


def _get_webflow_spec_sheets():
	"""Fetch all Spec Sheet documents linked to active Webflow products."""
	if not frappe.db.exists("DocType", "ilL-Webflow-Product"):
		return []

	products = frappe.get_all(
		"ilL-Webflow-Product",
		filters={"is_active": 1},
		fields=["name", "product_name", "product_slug", "short_description"],
		order_by="product_name",
	)

	# Plan 2.7: one documents query for every product, grouped in memory.
	docs_by_product = {}
	if products:
		for doc in frappe.get_all(
			"ilL-Child-Webflow-Document",
			filters={
				"parent": ["in", [product.name for product in products]],
				"parenttype": "ilL-Webflow-Product",
				"document_type": "Spec Sheet",
			},
			fields=["parent", "document_file", "document_title", "display_order"],
			order_by="display_order",
			limit_page_length=0,
		):
			docs_by_product.setdefault(doc.parent, []).append(doc)

	spec_sheets = []
	for product in products:
		for doc in docs_by_product.get(product.name, []):
			spec_sheets.append({
				"product_name": product.product_name,
				"title": doc.document_title,
				"description": product.short_description or _("Product specification sheet"),
				"url": doc.document_file,
				"product_slug": product.product_slug,
			})

	return spec_sheets


def drawing_tools():
	"""Draw-to-quote downloads for users the CAD rollout includes (implementation plan WP 1.12)."""
	from illumenate_lighting.illumenate_lighting.system_design.cad_access import enabled_for

	if not enabled_for():
		return None
	from illumenate_lighting.illumenate_lighting.portal import site_flags

	toolkit = toolkit_zip(TOOLKIT_DIR)
	return {
		"toolkit": {"url": TOOLKIT_URL + toolkit[0], "version": toolkit[1]} if toolkit else None,
		"catalog_url": CATALOG_URL,
		# Bluebeam Revu: tool list, custom columns and symbols from the same catalog (system_design.bluebeam_kit).
		"bluebeam_kit_url": BLUEBEAM_KIT_URL,
		"checklist_url": TOOLKIT_URL + "ilLumenate-DXF-drafting-checklist.pdf",
		# Plan symbols and real-size fixture blocks (tools/cad_toolkit/symbols/build_symbol_library.py).
		"symbols_url": TOOLKIT_URL + "ilLumenate-lighting-symbols.dxf",
		# ILSTYLEOUT files are saved as presets here (portal.style_file), so presets must be on.
		"style_upload": bool(frappe.session.user != "Guest" and site_flags.presets_enabled()),
		"readiness": readiness_banner(),
	}


def readiness_banner():
	"""Staff with the report's roles: how ready the CAD catalog's templates are (the CAD Catalog Readiness
	report's counts, cached ten minutes for everyone, since building the staff catalog is not cheap).
	``None`` for everyone else, or when the counts cannot be built (the page must still load)."""
	if frappe.session.user == "Guest" or not READINESS_ROLES.intersection(frappe.get_roles()):
		return None
	counts = frappe.cache().get_value(READINESS_CACHE_KEY)
	if not counts:
		try:
			counts = readiness_counts()
		except Exception:
			frappe.log_error(title="Resources: CAD catalog readiness skipped")
			return None
		frappe.cache().set_value(READINESS_CACHE_KEY, counts, expires_in_sec=READINESS_CACHE_SECONDS)
	return {**counts, "url": READINESS_REPORT_URL}


def readiness_counts():
	"""``{error, warning, info, families: {family: errors}}`` from the staff catalog's gaps."""
	from illumenate_lighting.illumenate_lighting.report.cad_catalog_readiness.cad_catalog_readiness import (
		excluded_templates,
	)
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog, cad_readiness

	data = cad_catalog.load_data(True, frappe.session.user)
	rows = cad_readiness.readiness(cad_catalog.build_payload(data), data, excluded_templates())
	counts = {"error": 0, "warning": 0, "info": 0}
	families = {}
	for row in rows:
		counts[row["severity"]] += 1
		if row["severity"] == "error":
			families[row["family"]] = families.get(row["family"], 0) + 1
	return {**counts, "families": dict(sorted(families.items()))}


def toolkit_zip(folder):
	"""``(file name, version)`` of the newest committed toolkit bundle in ``folder``, or None."""
	found = []
	for path in Path(folder).glob("ilLumenate-cad-toolkit-*.zip"):
		match = re.fullmatch(r"ilLumenate-cad-toolkit-(\d+(?:\.\d+)*)\.zip", path.name)
		if match:
			found.append((tuple(int(part) for part in match.group(1).split(".")), path.name, match.group(1)))
	if not found:
		return None
	_version, name, text = max(found)
	return name, text
