"""The Studio's readiness worklist: every readiness report's gaps as one list of records to fix.

``docs/CATALOG_STUDIO_READINESS_WORKLIST_PLAN.md``. Each source calls its report's own loader and
rules (nothing is re-implemented here) and turns its rows into one shape:

    {source, severity, doctype, name, label, family, field, problem, fix}

``severity`` is error, warning or info. ``field`` is what the report names: a fieldname, or text
such as "tape_width_mm (tape spec)". :func:`finish` then marks which records the Studio can open (an
authorable DocType the user can read, and a record that exists and is visible to them) and which
fields it can focus (``focus``, a real field of that DocType; ``field_label`` is what to show).

The shaping functions are pure. The loaders import Frappe and the report modules when called, so
this module imports without a site.
"""

import re
import time

CACHE_PREFIX = "ill_catalog_studio_readiness:"
CACHE_SECONDS = 120
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
PRODUCT = "ilL-Webflow-Product"
FIELDNAME = re.compile(r"[a-z][a-z0-9_]*")
NAME_CHUNK = 500
PRODUCT_PAGES = 200  # x 100 products a page

# key, label, the report it reads, what it checks, its Desk page, and whether the worklist loads it
# by default. Spec sheet and Website listing read every template in full, so they load on demand.
SOURCES = (
	{
		"key": "cad",
		"label": "AutoCAD",
		"report": "CAD Catalog Readiness",
		"description": "What AutoCAD cannot draw or check yet",
		"url": "/app/query-report/CAD Catalog Readiness",
		"default": True,
	},
	{
		"key": "submittal",
		"label": "Submittals",
		"report": "Spec Submittal Readiness",
		"description": "Templates that cannot produce a spec submittal yet",
		"url": "/app/submittal-readiness",
		"default": True,
	},
	{
		"key": "designer",
		"label": "System Designer",
		"report": "Design Readiness",
		"description": "Specs the System Designer cannot use yet",
		"url": "/app/design-readiness",
		"default": True,
	},
	{
		"key": "products",
		"label": "Products",
		"report": "Product Readiness",
		"description": "Active Webflow Products with something to fix or check",
		"url": "/app/product-readiness",
		"default": True,
	},
	{
		"key": "spec_sheet",
		"label": "Spec sheet",
		"report": "Spec Sheet Readiness",
		"description": "What stops Generate Spec, for every active template",
		"url": "/app/query-report/Spec Sheet Readiness",
		"default": False,
	},
	{
		"key": "listing",
		"label": "Website listing",
		"report": "Fixture Readiness",
		"description": "What linear fixture templates still need for the spec sheet and the Webflow sync",
		"url": "/app/query-report/Fixture Readiness",
		"default": False,
	},
)
SOURCE_KEYS = tuple(source["key"] for source in SOURCES)

TEMPLATE_FAMILIES = {
	"ilL-Fixture-Template": "Linear Fixture",
	"ilL-Tape-Neon-Template": "Tape/Neon",
	"ilL-Controller-Template": "Controller",
	"ilL-Driver-Template": "Driver",
	"ilL-Extrusion-Kit-Template": "Extrusion Kit",
	"ilL-LED-Sheet-Template": "LED Sheet",
}

# What the spec sheet check and Fixture Readiness call a template field. Labels both reports use
# for the same gap get the same problem text, so the worklist shows the gap once with both reports.
SAME_GAP = {
	"Target Brand (one enabled row)": ("target_brands", "No enabled Target Brand"),
	"Target Brand": ("target_brands", "No enabled Target Brand"),
	"Display Name or Template Name": ("display_name", "No Display Name or Template Name"),
	"Display or Template Name": ("display_name", "No Display Name or Template Name"),
	"Sublabel": ("sublabel", "Sublabel is missing"),
	"Hero Image": ("hero_image", "Hero Image is missing"),
	"Dimensions Image": ("dimensions_image", "Dimensions Image is missing"),
	"Product Category": ("product_category", "Product Category is missing"),
	"Webflow Category": ("webflow_category", "Webflow Category is missing"),
	"Certifications": ("certifications", "Certifications are missing"),
	"Webflow Product link": ("webflow_product", "Not linked to a Webflow Product"),
}
# Longer text the reports start with a field's label (checked after SAME_GAP, first match wins).
LABEL_PREFIXES = (
	("Vendor Spec Sheet", "spec_sheet"),
	("Dimensions (or width and height) on Default Profile Spec", "default_profile_spec"),
	("Default Profile Spec", "default_profile_spec"),
	("Specifications", "specifications"),
	("Part No. Configurator", "part_no_configurator"),
	("Operating Temperature", "operating_temp_min_c"),
	("Kit Components", "kit_components"),
	("No Component Image", "kit_components"),
	("Certification ", "certifications"),
	("Hero Image", "hero_image"),
	("Output Options", "output_options"),
	("Delivered Lumens", "delivered_lumens"),
	("Compatible Power Supplies", "compatible_power_supplies"),
	("Spec Gallery", "spec_gallery"),
	# Pre-Assembled fixture templates (template_preassembled.readiness_issues, spec_sheet_check).
	("Stock Variant", "stock_variants"),
	("Add at least one active Stock Variant", "stock_variants"),
	("No Stock Variant has", "stock_variants"),
	("Stock Lengths", "wattage_specs"),
	("Housing Width", "housing_width_mm"),
	("Choose the Power", "power_mode"),
	("SKU Series Code", "sku_series_code"),
	("Give the variants a Lens", "allowed_options"),
)

SUBMITTAL_GAPS = {
	"spec_sheet": (
		"No spec sheet PDF, or no File record for it",
		"Attach the spec sheet PDF (Generate Spec makes one)",
	),
	"spec_submittal_template": (
		"The fillable submittal PDF is not a File on this site",
		"Attach the PDF itself, or clear the field: submittals now come from Generate Spec",
	),
	"field_mappings": (
		"The fillable submittal PDF has no field mappings",
		"Add submittal mappings, or clear the fillable PDF to use Generate Spec",
	),
}

PRODUCT_COLUMNS = {
	"identity": ("Identity", "Fill in the product's name, slug and type"),
	"source": ("Source template", "Link the product to its family template"),
	"specs": ("Specs", "Add specification rows"),
	"images": ("Images", "Add the main product image"),
	"alt_text": ("Alt text", "Describe the image in its alt text"),
	"docs": ("Documents", "Attach the product's documents"),
	"spec_sheet": ("Spec sheet", "Run Generate Spec on the template"),
	"publication": ("Publication", "Request or fix it in Readiness and Publication"),
	"webflow_sync": ("Webflow sync", "Sync the product to Webflow, or fix the sync error"),
}
PRODUCT_SEVERITY = {"fail": "error", "warn": "warning"}


def sources():
	"""The reports the worklist reads, in display order."""
	return [dict(source) for source in SOURCES]


def gap(source, severity, doctype, name, problem, *, label=None, family=None, field=None, fix=""):
	"""One worklist row, or None when the report names no record."""
	if not doctype or name in (None, ""):
		return None
	return {
		"source": source,
		"severity": severity if severity in SEVERITY_ORDER else "info",
		"doctype": str(doctype),
		"name": str(name),
		"label": str(label or name),
		"family": str(family or ""),
		"field": str(field) if field not in (None, "") else None,
		"problem": str(problem or ""),
		"fix": str(fix or ""),
	}


def _kept(rows):
	return [row for row in rows if row is not None]


def field_for(text):
	"""``(fieldname or None, problem text)`` for a label the spec sheet check or Fixture Readiness lists."""
	text = str(text or "").strip()
	if text in SAME_GAP:
		return SAME_GAP[text]
	for prefix, field in LABEL_PREFIXES:
		if text.startswith(prefix):
			return field, text
	return None, text


# ---------------------------------------------------------------- shaping (pure)


def cad_rows(report_rows):
	"""``system_design.cad_readiness.readiness`` rows: already one gap each."""
	return _kept(
		gap(
			"cad",
			row.get("severity"),
			row.get("doctype"),
			row.get("template"),
			row.get("problem"),
			family=row.get("family"),
			field=row.get("field"),
			fix=row.get("fix"),
		)
		for row in report_rows
	)


def submittal_rows(report_rows, generic_note=None):
	"""``api.submittal_readiness.build_report`` rows: one gap per missing field of an incomplete
	template, and its notes as info. ``generic_note`` (said of every template) is left out."""
	out = []
	for row in report_rows:
		if row.get("status") != "incomplete":
			continue
		common = {"label": row.get("label"), "family": row.get("kind")}
		for field in row.get("missing") or []:
			problem, fix = SUBMITTAL_GAPS.get(field, (f"{field} is missing", "Fill it in"))
			out.append(
				gap(
					"submittal",
					"error",
					row.get("doctype"),
					row.get("name"),
					problem,
					field=field,
					fix=fix,
					**common,
				)
			)
		for note in row.get("notes") or []:
			if note and note != generic_note:
				out.append(gap("submittal", "info", row.get("doctype"), row.get("name"), note, **common))
	return _kept(out)


def designer_rows(report_rows):
	"""``system_design.readiness.build_report`` rows: one gap per ERP field an incomplete spec is
	missing or has wrong, and its notes as info. Ready and not-modelled records are left out."""
	out = []
	for row in report_rows:
		if row.get("status") != "incomplete":
			continue
		common = {"label": row.get("label"), "family": row.get("product_type")}
		for field in row.get("missing") or []:
			out.append(
				gap(
					"designer",
					"error",
					row.get("doctype"),
					row.get("name"),
					"Missing, or not usable by the System Designer",
					field=field,
					fix="Fill it in or correct it (see the notes)",
					**common,
				)
			)
		for note in row.get("notes") or []:
			out.append(gap("designer", "info", row.get("doctype"), row.get("name"), note, **common))
	return _kept(out)


def product_rows(dashboard_rows):
	"""``api.readiness_dashboard`` rows of active products: one gap per red (error) or amber
	(warning) cell, on the record and field the cell names (the product, or its template)."""
	out = []
	for row in dashboard_rows:
		if not row.get("is_active"):
			continue
		for column, cell in (row.get("cells") or {}).items():
			severity = PRODUCT_SEVERITY.get(cell.get("status"))
			if not severity:
				continue
			doctype = cell.get("doctype") or PRODUCT
			name = cell.get("name") or (row.get("product") if doctype == PRODUCT else None)
			title, fix = PRODUCT_COLUMNS.get(column, (column, ""))
			out.append(
				gap(
					"products",
					severity,
					doctype,
					name,
					f"{title}: {cell.get('message') or ''}".strip().rstrip(":"),
					label=row.get("product_name") if doctype == PRODUCT else name,
					family=row.get("product_type"),
					field=cell.get("field"),
					fix=fix,
				)
			)
	return _kept(out)


def spec_sheet_rows(doctype, name, label, result):
	"""``spec_sheet_check.check``'s result for one template: Missing stops Generate Spec (error),
	Warnings do not (warning)."""
	out = []
	common = {"label": label, "family": TEMPLATE_FAMILIES.get(doctype, doctype)}
	for text in result.get("missing") or []:
		field, problem = field_for(text)
		out.append(
			gap(
				"spec_sheet",
				"error",
				doctype,
				name,
				problem,
				field=field,
				fix="Use Upload Vendor Spec on the template"
				if field == "spec_sheet"
				else "Generate Spec stops until this is filled in",
				**common,
			)
		)
	for text in result.get("warnings") or []:
		field, problem = field_for(text)
		out.append(gap("spec_sheet", "warning", doctype, name, problem, field=field, **common))
	return _kept(out)


def listing_rows(name, label, result, doctype="ilL-Fixture-Template"):
	"""Fixture Readiness's ``readiness`` result for one template: fill in (warning), on the Webflow
	Product only (info: copy it over) and calculated when the template is saved (info)."""
	out = []
	common = {"label": label, "family": TEMPLATE_FAMILIES.get(doctype, doctype)}
	for text in result.get("fill_in") or []:
		field, problem = field_for(text)
		out.append(
			gap(
				"listing",
				"warning",
				doctype,
				name,
				problem,
				field=field,
				fix="The spec sheet and the Webflow sync read it from the template",
				**common,
			)
		)
	for text in result.get("from_product") or []:
		field, _problem = field_for(text)
		check = text.endswith("(check)")
		out.append(
			gap(
				"listing",
				"info",
				doctype,
				name,
				f"{text.removesuffix(' (check)')} is on the Webflow Product but not the template",
				field=field,
				fix=("Check it, then copy" if check else "Copy")
				+ " it from the product (Carry listing fields, or fill it in here)",
				**common,
			)
		)
	for text in result.get("calculated") or []:
		field, _problem = field_for(text)
		out.append(
			gap(
				"listing",
				"info",
				doctype,
				name,
				f"Not calculated yet: {text}",
				field=field,
				fix="Saving the template calculates it once its inputs are filled in",
				**common,
			)
		)
	return _kept(out)


def finish(rows, visible, field_label):
	"""Rows as the worklist shows them: exact repeats dropped, each marked with ``access`` and
	``openable``, with ``focus`` (a real field to jump to, or None) and ``field_label`` (what to show
	for the field). Most severe first.

	``access`` is "studio" (the Studio can open it), "desk" (not a DocType the user can open in the
	Studio: open it in the Desk) or "missing" (a Studio DocType, but no record of that name that the
	user can see: renamed, deleted or hidden by a permission).
	``visible``: {doctype: set of names} for the authorable DocTypes the user can read.
	``field_label(doctype, fieldname)``: the field's label, or None when the DocType has no such field.
	"""
	out, seen = [], set()
	for row in rows:
		key = (row["source"], row["severity"], row["doctype"], row["name"], row["field"], row["problem"])
		if key in seen:
			continue
		seen.add(key)
		names = visible.get(row["doctype"])
		access = "desk" if names is None else "studio" if row["name"] in names else "missing"
		openable = access == "studio"
		field = row["field"]
		label = (
			field_label(row["doctype"], field) if openable and field and FIELDNAME.fullmatch(field) else None
		)
		out.append(
			{
				**row,
				"access": access,
				"openable": openable,
				"focus": field if label else None,
				"field_label": label or field or "",
			}
		)
	out.sort(
		key=lambda row: (
			SEVERITY_ORDER[row["severity"]],
			row["doctype"],
			row["name"],
			row["field"] or "",
			row["problem"],
		)
	)
	return out


# ---------------------------------------------------------------- loaders (Frappe)


def load_cad():
	import frappe

	from illumenate_lighting.illumenate_lighting.report.cad_catalog_readiness.cad_catalog_readiness import (
		excluded_templates,
	)
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog, cad_readiness

	data = cad_catalog.load_data(True, frappe.session.user)
	return cad_rows(cad_readiness.readiness(cad_catalog.build_payload(data), data, excluded_templates()))


def load_submittal():
	from frappe import _

	from illumenate_lighting.illumenate_lighting.api import submittal_readiness

	generic = _("Submittals come from Generate Spec and the configured spec sheet")
	return submittal_rows(submittal_readiness.build_report(), generic)


def load_designer():
	from illumenate_lighting.illumenate_lighting.system_design import readiness as design_readiness

	return designer_rows(design_readiness.build_report())


def load_products():
	from illumenate_lighting.illumenate_lighting.api import readiness_dashboard

	rows, after = [], None
	for _page in range(PRODUCT_PAGES):
		page = readiness_dashboard.dashboard(
			after=after, limit=readiness_dashboard.MAX_LIMIT, only_incomplete=1
		)
		rows.extend(page["rows"])
		after = page["next_cursor"]
		if not after:
			break
	return product_rows(rows)


def load_spec_sheet():
	import frappe

	from illumenate_lighting.illumenate_lighting.spec_sheet_check import check
	from illumenate_lighting.illumenate_lighting.web_listing_schema import TEMPLATE_DOCTYPES

	out = []
	for doctype in TEMPLATE_DOCTYPES:
		for template in frappe.get_all(
			doctype,
			filters={"is_active": 1},
			fields=["name", "template_name"],
			order_by="name asc",
			limit_page_length=0,
		):
			try:
				result = check(frappe.get_doc(doctype, template.name))
			except Exception as error:
				out.extend(
					_kept(
						[
							gap(
								"spec_sheet",
								"error",
								doctype,
								template.name,
								f"The spec sheet check failed: {str(error) or type(error).__name__}",
								label=template.template_name,
								family=TEMPLATE_FAMILIES.get(doctype, doctype),
							)
						]
					)
				)
				continue
			out.extend(spec_sheet_rows(doctype, template.name, template.template_name, result))
	return out


def load_listing():
	import frappe

	from illumenate_lighting.illumenate_lighting.report.fixture_readiness import fixture_readiness

	templates = frappe.get_all(
		fixture_readiness.TEMPLATE,
		fields=["name", "template_name", "product_status", "webflow_product"],
		order_by="name asc",
		limit_page_length=0,
	)
	linked = sorted({row.webflow_product for row in templates if row.webflow_product})
	products = (
		set(frappe.get_all(fixture_readiness.PRODUCT, filters={"name": ["in", linked]}, pluck="name"))
		if linked
		else set()
	)
	out = []
	for template in templates:
		# The report's scope: in-scope statuses, or linked to a product.
		if (
			template.product_status not in fixture_readiness.IN_SCOPE_STATUSES
			and not template.webflow_product
		):
			continue
		doc = frappe.get_doc(fixture_readiness.TEMPLATE, template.name)
		listing = None
		if template.webflow_product in products:
			listing = frappe.get_doc(fixture_readiness.PRODUCT, template.webflow_product).as_dict()
		result = fixture_readiness.readiness(doc.as_dict(), listing)
		out.extend(listing_rows(template.name, template.template_name, result, fixture_readiness.TEMPLATE))
	return out


LOADERS = {
	"cad": load_cad,
	"submittal": load_submittal,
	"designer": load_designer,
	"products": load_products,
	"spec_sheet": load_spec_sheet,
	"listing": load_listing,
}


def _visible(rows):
	"""{doctype: names} of the rows' records the Studio can open for this user."""
	import frappe

	from illumenate_lighting.illumenate_lighting.catalog_studio import meta

	authorable = set(meta.authorable_doctypes())
	names = {}
	for row in rows:
		if row["doctype"] in authorable:
			names.setdefault(row["doctype"], set()).add(row["name"])
	visible = {}
	for doctype, wanted in names.items():
		if not frappe.has_permission(doctype, "read"):
			continue
		found = set()
		wanted = sorted(wanted)
		for start in range(0, len(wanted), NAME_CHUNK):
			found.update(
				frappe.get_list(
					doctype,
					filters=[["name", "in", wanted[start : start + NAME_CHUNK]]],
					pluck="name",
					limit_page_length=0,
				)
			)
		visible[doctype] = found
	return visible


def _field_labels():
	import frappe

	labels = {}

	def field_label(doctype, fieldname):
		key = (doctype, fieldname)
		if key not in labels:
			df = frappe.get_meta(doctype).get_field(fieldname)
			labels[key] = (df.label or fieldname) if df else None
		return labels[key]

	return field_label


def report(source, refresh=False):
	"""One source's worklist rows for the session user, cached per user for CACHE_SECONDS.

	Returns {source, rows, generated_at, took_ms, error, cached}. A report that fails returns its
	error and no rows (and is not cached), so the other reports still show.
	"""
	import frappe
	from frappe import _

	if source not in LOADERS:
		frappe.throw(_("Unknown readiness report: {0}").format(source))
	key = f"{CACHE_PREFIX}{source}:{frappe.session.user}"
	if not refresh:
		cached = frappe.cache().get_value(key)
		if cached:
			return {**cached, "cached": True}
	started = time.monotonic()
	try:
		rows = LOADERS[source]()
		rows = finish(rows, _visible(rows), _field_labels())
	except Exception as error:
		frappe.log_error(title=f"Catalog Studio readiness: {source}")
		return {
			"source": source,
			"rows": [],
			"generated_at": None,
			"took_ms": int((time.monotonic() - started) * 1000),
			"error": _("This report could not be read: {0}").format(str(error) or type(error).__name__),
			"cached": False,
		}
	result = {
		"source": source,
		"rows": rows,
		"generated_at": str(frappe.utils.now()),
		"took_ms": int((time.monotonic() - started) * 1000),
		"error": None,
	}
	frappe.cache().set_value(key, result, expires_in_sec=CACHE_SECONDS)
	return {**result, "cached": False}
