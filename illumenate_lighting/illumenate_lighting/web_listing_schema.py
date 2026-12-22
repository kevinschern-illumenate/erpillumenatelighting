"""Product data fields shared by the six product templates.

Pure data, no Frappe import: ``tools/stamp_web_listing_fields.py`` writes these
definitions into each template's doctype JSON, and a unit test keeps them identical.

The templates hold product information (lengths, feeds, spec-sheet data, kit
components, warranty) and their own Product Status. Marketing content and the
Webflow status and sync state stay on ilL-Webflow-Product, which links to its template.
"""

TEMPLATE_DOCTYPES = {
	"ilL-Fixture-Template": "ill_fixture_template",
	"ilL-Tape-Neon-Template": "ill_tape_neon_template",
	"ilL-Controller-Template": "ill_controller_template",
	"ilL-Driver-Template": "ill_driver_template",
	"ilL-Extrusion-Kit-Template": "ill_extrusion_kit_template",
	"ilL-LED-Sheet-Template": "ill_led_sheet_template",
}


# The Webflow Product link field that points at each template today.
def template_doctypes_arg(doctypes=None):
	"""The template doctypes a bulk tool covers, in ``TEMPLATE_DOCTYPES`` order.

	``doctypes`` may be a list, one doctype name, or a JSON list string (System Console and
	``bench execute`` pass strings). Omitted: the site's ``webflow_sync_scope`` doctypes when set,
	else all six. An unknown name raises ``ValueError``.
	"""
	import json

	import frappe

	if isinstance(doctypes, str):
		try:
			doctypes = json.loads(doctypes) if doctypes.strip().startswith("[") else [doctypes]
		except ValueError:
			frappe.throw(f"doctypes must be a template doctype or a JSON list of them, not {doctypes!r}")
	if not doctypes:
		from illumenate_lighting.illumenate_lighting.api import n8n_config

		doctypes = n8n_config.sync_scope()["doctypes"]
		if doctypes is None:
			return list(TEMPLATE_DOCTYPES)
	unknown = sorted(set(doctypes) - set(TEMPLATE_DOCTYPES))
	if unknown:
		frappe.throw(f"Not product template doctypes: {', '.join(unknown)}")
	return [doctype for doctype in TEMPLATE_DOCTYPES if doctype in doctypes]


WEBFLOW_PRODUCT_LINKS = {
	"ilL-Fixture-Template": "fixture_template",
	"ilL-Tape-Neon-Template": "tape_neon_template",
	"ilL-Controller-Template": "controller_template",
	"ilL-Driver-Template": "driver_template",
	"ilL-Extrusion-Kit-Template": "kit_template",
	"ilL-LED-Sheet-Template": "led_sheet_template",
}

# The Webflow Product types each template link applies to. The link field is shown
# only for these types, and is cleared when a product moves to another type.
WEBFLOW_PRODUCT_LINK_TYPES = {
	"fixture_template": ("Fixture Template",),
	"tape_neon_template": ("LED Tape", "COB Tape", "LED Neon"),
	"controller_template": ("Controller",),
	"driver_template": ("Driver",),
	"kit_template": ("Extrusion Kit",),
	"led_sheet_template": ("LED Sheet",),
}

# Fieldname kept from the first release so restamping replaces the old tab in place.
TAB = "web_listing_tab"

# Where a product is offered: ERPNext and the portal (Active, Internal Only), and the
# website too (Active + Live, D60). Active + Live needs a Webflow Product; Active does not.
INTERNAL_STATUS = "Internal Only"
ACTIVE_STATUS = "Active"
LIVE_STATUS = "Active + Live"
STATUSES = ("Draft", ACTIVE_STATUS, LIVE_STATUS, INTERNAL_STATUS, "Discontinued", "Archived")
ACTIVE_STATUSES = (ACTIVE_STATUS, LIVE_STATUS, INTERNAL_STATUS)
# Offered to dealers on the portal (Internal Only is staff only).
DEALER_STATUSES = (ACTIVE_STATUS, LIVE_STATUS)
# New templates are internal until someone decides dealers should see them.
DEFAULT_STATUS = INTERNAL_STATUS
STATUS_FIELD = {
	"fieldname": "product_status",
	"fieldtype": "Select",
	"label": "Product Status",
	"options": "\n".join(STATUSES),
	"default": DEFAULT_STATUS,
	"in_list_view": 1,
	"in_standard_filter": 1,
	"description": (
		"Active: offered to dealers and staff in ERPNext and the portal, not listed on the website. "
		"Active + Live: offered the same way and listed on the website through its Webflow "
		"Product, which must be linked first. Internal Only: offered to staff only, hidden from "
		"dealers and the website. New templates start Internal Only. Draft, Discontinued and "
		"Archived are not offered."
	),
}
# Placed right after is_active, which the status now sets.
STATUS_AFTER = "is_active"
IS_ACTIVE_OVERRIDES = {"read_only": 1, "description": "Set from Product Status."}

# The template owns the link to its Webflow Product (plan 4.2). The field is editable
# while empty and read only once set; template_link.py validates it and writes the
# product's per-type link field, which is a read-only mirror.
WEBFLOW_PRODUCT_FIELD = "webflow_product"
WEBFLOW_PRODUCT_OVERRIDES = {
	"read_only": 0,
	"read_only_depends_on": "eval:doc.webflow_product",
	"description": (
		"The Webflow Product that lists this template. Pick one while empty; use Actions > "
		"Unlink Webflow Product to change it. Required when Product Status is Active + Live."
	),
}


def _section(fieldname, label):
	return {"fieldname": fieldname, "fieldtype": "Section Break", "label": label}


def _column(fieldname):
	return {"fieldname": fieldname, "fieldtype": "Column Break"}


# Layout (owner, 2026-11-01): one two-column Product Data section, then Documents, then
# Specifications & Certifications, Configurator, Kit Components, Photometrics, Colorimetry.
# Target Brands and Sublabel sit in the first section (IDENTITY_FIELDS); Other Documents and,
# where there is a Spec Sheet Details section, the weight sit above the tab (PLACED_FIELDS).
_WARRANTY = {"fieldname": "warranty_years", "fieldtype": "Int", "label": "Warranty (Years)"}
# Marketing first added this on the live site; the Webflow Product copies it from its
# template on save (set_dynamic_hero_image).
_HERO_IMAGE = {"fieldname": "hero_image", "fieldtype": "Attach Image", "label": "Hero Image"}
# The main product image's alt text (plan 5.2); the portal image resolver reads it.
_HERO_IMAGE_ALT = {
	"fieldname": "hero_image_alt",
	"fieldtype": "Data",
	"label": "Hero Image Alt Text",
	"description": "Describe the main product image for screen readers and search engines.",
}
_DIMENSIONS_IMAGE = {
	"fieldname": "dimensions_image",
	"fieldtype": "Attach Image",
	"label": "Dimensions Image",
	# Owner, 2026-11-11.
	"description": "Goes on the spec sheet (Dimensions section). Max width 744px, min height 150px. "
	"The website uses the Webflow Product's own Dimensions Image.",
}

# Optional title over the first dimensions drawing (#dimension-title; owner, 2026-11-19).
_DIMENSIONS_TITLE = {
	"fieldname": "dimensions_title",
	"fieldtype": "Data",
	"label": "Dimensions Title",
	"description": "Optional. The title over the Dimensions Image on the spec sheet.",
}

_LENGTHS = [
	# Float (owner, 2026-11-12): e.g. 304.8 for a 12" minimum.
	{"fieldname": "min_length_mm", "fieldtype": "Float", "label": "Min Length (mm)"},
	{"fieldname": "max_length_mm", "fieldtype": "Int", "label": "Max Length (mm)"},
	{"fieldname": "length_increment_mm", "fieldtype": "Int", "label": "Length Increment (mm)"},
]

_FEED_LENGTHS = [
	{
		"fieldname": "feed_lengths",
		"fieldtype": "Table",
		"label": "Feed Lengths",
		"options": "ilL-Child-Webflow-Feed-Length",
	},
]

_SPEC_SHEET_DATA = [
	{"fieldname": "l70_life_hours", "fieldtype": "Int", "label": "L70 Life (Hours)"},
	{"fieldname": "operating_temp_min_c", "fieldtype": "Int", "label": "Operating Temp Min (C)"},
	{"fieldname": "operating_temp_max_c", "fieldtype": "Int", "label": "Operating Temp Max (C)"},
]


def _kit_components(label):
	return [
		_section("web_kit_components_section", label),
		{
			"fieldname": "kit_components",
			"fieldtype": "Table",
			"label": label,
			"options": "ilL-Child-Webflow-Kit-Component",
		},
	]


# Beam angle, charts and cone-of-light rows. With a photometry record linked they are
# copies of it (photometrics.py) and read only; without one they stay editable.
_FROM_PHOTOMETRY = {"read_only_depends_on": "eval:doc.photometry"}
_PHOTOMETRICS = [
	_section("photometric_section", "Photometrics"),
	{
		"fieldname": "photometry",
		"fieldtype": "Link",
		"label": "Photometry",
		"options": "ilL-Spec-Photometry",
		"description": "Beam angle, charts and cone of light are copied from this record on save.",
	},
	{"fieldname": "beam_angle", "fieldtype": "Float", "label": "Beam Angle", **_FROM_PHOTOMETRY},
	{
		"fieldname": "photometric_image",
		"fieldtype": "Attach Image",
		"label": "Photometric Image",
		**_FROM_PHOTOMETRY,
	},
	_column("photometric_column"),
	{
		"fieldname": "tm30_chart_image",
		"fieldtype": "Attach Image",
		"label": "TM-30 Chart",
		"read_only_depends_on": "eval:doc.colorimetry && doc.colorimetry.length",
		"description": "Copied from the featured Colorimetry row when there is one.",
	},
	{
		"fieldname": "polar_chart_image",
		"fieldtype": "Attach Image",
		"label": "Polar Chart",
		**_FROM_PHOTOMETRY,
	},
	_section("cone_of_light_section", "Cone of Light"),
	{
		"fieldname": "photometric_data",
		"fieldtype": "Table",
		"label": "Cone of Light",
		"options": "ilL-Child-Photometric-Data",
		**_FROM_PHOTOMETRY,
	},
]

# Measured color results, one row per CCT the template is sold in.
_COLORIMETRY = [
	_section("colorimetry_section", "Colorimetry"),
	{
		"fieldname": "colorimetry",
		"fieldtype": "Table",
		"label": "Colorimetry",
		"options": "ilL-Child-Template-Colorimetry",
		"description": "One row per CCT. The Featured row's TM-30 chart is shown on the product page.",
	},
]


# The configurator table (D25, D58, child ilL-Child-Webflow-Configurator-Option): the same
# name on all six templates. The Fixture template's own part_number_builder table is a
# different thing (part-number sections read by the spec sheet export) and stays.
CONFIGURATOR_FIELD = "part_no_configurator"
CONFIGURATOR_TABLE = {doctype: CONFIGURATOR_FIELD for doctype in TEMPLATE_DOCTYPES}


# The name the website and the spec sheet show; the Webflow Product's product_name mirrors it.
DISPLAY_NAME_FIELD = {
	"fieldname": "display_name",
	"fieldtype": "Data",
	"label": "Display Name",
	"description": (
		"The product name shown on the website and the spec sheet. The Webflow Product's "
		"Product Name copies it. When empty, the Template Name is used."
	),
}


CONFIGURATOR_AUTO_FIELD = {
	"fieldname": "auto_populate_configurator",
	"fieldtype": "Check",
	"label": "Calculate Configurator on Save",
	"default": "1",
	"description": (
		"When checked, the steps below are rebuilt from this template's options on every save "
		"(the Is Required choices are kept). Uncheck it to set the steps up by hand: drag the "
		"rows into order and the step numbers follow on save."
	),
}


def _configurator_table(fieldname):
	return {
		"fieldname": fieldname,
		"fieldtype": "Table",
		"label": "Part No. Configurator",
		"options": "ilL-Child-Webflow-Configurator-Option",
		"description": (
			"The configurator steps and their allowed values. The website and the dealer portal "
			"read them from here."
		),
	}


# Listing data the template owns and its Webflow Product mirrors (plan 4.1, D10, D57).
# Target Brands holds at most one enabled row (D17, D22).
TARGET_BRANDS_FIELD = {
	"fieldname": "target_brands",
	"fieldtype": "Table",
	"label": "Target Brand",
	"options": "ilL-Child-Webflow-Brand-Target",
	"description": (
		"The one brand this template is listed under. At most one row can be enabled, and "
		"one is required to link a Webflow Product or generate a spec sheet."
	),
}
SUBLABEL_FIELD = {"fieldname": "sublabel", "fieldtype": "Data", "label": "Sublabel"}

_SPEC_SHEET_PUBLIC_URL = {
	"fieldname": "spec_sheet_public_url",
	"fieldtype": "Data",
	"label": "Spec Sheet Public URL",
	"read_only": 1,
	"description": "Stable link to the current spec sheet. Set when a spec sheet is generated.",
}
OTHER_DOCUMENTS_FIELD = {
	"fieldname": "other_documents",
	"fieldtype": "Table",
	"label": "Other Documents",
	"options": "ilL-Child-Webflow-Document",
}
WEIGHT_FIELD = {
	"fieldname": "fixture_weight_per_foot_grams",
	"fieldtype": "Float",
	"label": "Fixture Weight per Foot (g)",
}

# Generated fields that sit above the Product Data tab, each right after an anchor field in
# the template's own layout (owner layout, 2026-11-02): Other Documents next to the spec
# sheet, and the weight in Spec Sheet Details where the template has that section.
PLACED_FIELDS = {
	"ilL-Fixture-Template": (
		(OTHER_DOCUMENTS_FIELD, "spec_submittal_template"),
		(WEIGHT_FIELD, "minimum_top_bend_diameter_mm"),
	),
	"ilL-Tape-Neon-Template": (
		(OTHER_DOCUMENTS_FIELD, "spec_submittal_template"),
		# The available_* fields are gone (owner, 2026-11-19); the weight opens Spec Sheet Details.
		(WEIGHT_FIELD, "spec_sheet_details_section"),
	),
	"ilL-Controller-Template": ((OTHER_DOCUMENTS_FIELD, "spec_sheet"),),
	"ilL-Driver-Template": ((OTHER_DOCUMENTS_FIELD, "spec_sheet"),),
	"ilL-Extrusion-Kit-Template": ((OTHER_DOCUMENTS_FIELD, "spec_sheet"),),
	"ilL-LED-Sheet-Template": ((OTHER_DOCUMENTS_FIELD, "spec_sheet"),),
}

# The first section of every template (owner layout, 2026-11-02). Fields not listed keep
# their order at the end of the right column.
IDENTITY_LEFT = ("template_code", "template_name", "product_status", "sublabel")
IDENTITY_RIGHT = ("product_category", "is_active", "series", "target_brands")
IDENTITY_FIELDS = (TARGET_BRANDS_FIELD, SUBLABEL_FIELD)

# Extra spec sheet images, one row per image, placed by Section (owner, 2026-11-04). Spec
# sheets only; not copied to the Webflow Product.
_SPEC_GALLERY = [
	_section("spec_gallery_section", "Spec Gallery"),
	{
		"fieldname": "spec_gallery",
		"fieldtype": "Table",
		"label": "Spec Gallery",
		"options": "ilL-Child-Spec-Gallery",
		"description": (
			"Other images the spec sheet shows. Section picks where each goes (for example, extra "
			"drawings in Dimensions); rows of a section appear in table order."
		),
	},
]

_SPECIFICATIONS = [
	_section("web_specs_certs_section", "Specifications & Certifications"),
	{
		"fieldname": "specifications",
		"fieldtype": "Table",
		"label": "Specifications",
		"options": "ilL-Child-Webflow-Spec-Custom",
		"description": (
			"Rows with calculated labels are rebuilt on save; rows with other labels are kept. "
			"Rows reading TBD, and a temperature range of 0 to 0, are left out (D43)."
		),
	},
]

# Compatible power supplies (owner, 2026-11-05; plan 4.17 item 10): fixture, tape/neon and LED
# sheet templates only, rebuilt on save from Driver Eligibility (template_power_supplies.py).
_POWER_SUPPLIES = {
	"fieldname": "compatible_power_supplies",
	"fieldtype": "Table",
	"label": "Compatible Power Supplies",
	"options": "ilL-Child-Comp-Power",
	"read_only": 1,
	"description": (
		"Rebuilt on save from Driver Eligibility rows that are Active and Allowed, by max "
		"wattage. Edit an entry through its Eligibility link."
	),
}

# Delivered lumens per foot by output and lens (owner, 2026-11-13; template_delivered_lumens).
_DELIVERED_LUMENS = [
	_section("delivered_lumens_section", "Delivered Lumens"),
	{
		"fieldname": "delivered_lumens",
		"fieldtype": "Table",
		"label": "Delivered Lumens (lm/ft)",
		"options": "ilL-Child-Delivered-Lumens",
		"read_only": 1,
		"description": (
			"Rebuilt on save: each allowed tape's Lumens per Foot x the Transmission of each "
			"allowed lens, placed at the nearest fixture output level. Change the tape or lens data to change it."
		),
	},
]

_OUTPUT_OPTIONS = [
	_section("output_options_section", "Output Options"),
	{
		"fieldname": "output_options",
		"fieldtype": "Table",
		"label": "Output Options",
		"options": "ilL-Child-Output-Option",
		"read_only": 1,
		"description": (
			"Rebuilt on save: for each output, the Watts per Foot, Max Run Length and Max Footage "
			"per 100W of the tape that makes it. On fixtures, per lens (the same tape as Delivered "
			"Lumens), and lenses with the same numbers share a group."
		),
	},
]

_CERTIFICATIONS = [
	{
		"fieldname": "certifications",
		"fieldtype": "Table",
		"label": "Certifications",
		"options": "ilL-Child-Spec-Certification",
		"description": "Copied to the Webflow Product with each brand's badge images.",
	},
]

# Tape/Neon's own product_category is the tape family (LED Tape, COB Tape, LED Neon), so the
# Webflow category it is listed under is a separate field (D54).
_TAPE_WEBFLOW_CATEGORY = {
	"fieldname": "webflow_category",
	"fieldtype": "Link",
	"label": "Webflow Category",
	"options": "ilL-Webflow-Category",
	"description": "The category this template's Webflow Product is listed under.",
}

# The Dimensions specification on Tape/Neon templates, typed as it shows on the spec sheet. Moved
# from Spec Sheet Details to Product Data, under the Webflow Category (owner, 2026-11-19; the old
# CSV export no longer needs it). Same fieldname and type, so saved values stay.
_TAPE_SPEC_SHEET_DIMENSIONS = {
	"fieldname": "spec_sheet_dimensions",
	"fieldtype": "Data",
	"label": "Dimensions (L\u00d7W\u00d7H)",
	"description": "The Dimensions specification on the spec sheet, exactly as typed.",
}

# Tape/Neon templates: the tape's width. Extrusion kits list every tape no wider than their
# Tape compatibility size as a Calculated compatible tape (owner, 2026-12-16).
_TAPE_WIDTH = {
	"fieldname": "tape_width_mm",
	"fieldtype": "Float",
	"label": "Tape Width (mm)",
	# Neon has its own jacket and never goes in a housing (owner, 2026-12-17).
	"depends_on": "eval:doc.product_category!='LED Neon'",
	# Required on LED and COB tape, and above 0 (owner, 2026-12-19; checked in validate).
	"mandatory_depends_on": "eval:doc.product_category!='LED Neon'",
	"non_negative": 1,
	"description": "Required on LED Tape and COB Tape. Extrusion kits whose Tape compatibility size is at least this list the tape as compatible.",
}

_DRIVER_SHEET = [
	{
		"fieldname": "safety_certifications",
		"fieldtype": "Small Text",
		"label": "Certifications (Safety Compliance)",
	},
	{"fieldname": "operating_temp_min_c", "fieldtype": "Float", "label": "Operating Temp Min (\u00b0C)"},
	{"fieldname": "operating_temp_max_c", "fieldtype": "Float", "label": "Operating Temp Max (\u00b0C)"},
]

_DRIVER_WATTAGE_SPECS = [
	_section("wattage_specs_section", "Wattage Specifications"),
	{
		"fieldname": "wattage_specs",
		"fieldtype": "Table",
		"label": "Wattage Specifications",
		"options": "ilL-Child-Driver-Wattage-Spec",
		"read_only": 1,
		"description": (
			"Rebuilt on save from the active variants' driver specs: one column per wattage, "
			"a line per form where the forms differ."
		),
	},
]

# Pre-Assembled fixture templates (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md): the Stock
# Lengths table, one column per stock length. Same fieldname and child doctype as the driver's
# wattage table, so the spec sheet record already reads it (``wattage_table``); only
# Pre-Assembled templates fill it, so built-in-house sheets do not change.
_STOCK_LENGTHS = [
	{
		**_section("stock_lengths_section", "Stock Lengths"),
		"depends_on": "eval:doc.build_type=='Pre-Assembled'",
	},
	{
		"fieldname": "wattage_specs",
		"fieldtype": "Table",
		"label": "Stock Lengths",
		"options": "ilL-Child-Driver-Wattage-Spec",
		"read_only": 1,
		"depends_on": "eval:doc.build_type=='Pre-Assembled'",
		"description": (
			"Rebuilt on save from the active Stock Variants: one column per stock length, with the "
			"wattage, lumens and max run of each output."
		),
	},
]

# Photometric fields a template may hold; exports read them from the template.
PHOTOMETRIC_FIELDS = ("photometric_image", "tm30_chart_image", "polar_chart_image", "photometric_data")

_FIXTURE_TAPE = {
	"lengths": True,
	"feed": True,
	"spec": True,
	"weight": True,
	"photometrics": True,
	"colorimetry": True,
	"power_supplies": True,
}
# What each template's Product Data tab holds.
TEMPLATE_PARTS = {
	# The components table on fixtures too, labelled "Components" (owner, 2026-11-13).
	"ilL-Fixture-Template": {
		**_FIXTURE_TAPE,
		"delivered_lumens": True,
		"stock_lengths": True,
		"kit": "Components",
	},
	# Output Options and a Dimensions Title for LED Neon spec sheets (owner, 2026-11-19).
	"ilL-Tape-Neon-Template": {
		**_FIXTURE_TAPE,
		"category": True,
		"output_options": True,
		"dimensions_title": True,
		"spec_sheet_dimensions": True,
		"tape_width": True,
	},
	"ilL-Controller-Template": {},
	"ilL-Driver-Template": {"driver_sheet": True},
	"ilL-Extrusion-Kit-Template": {
		"lengths": True,
		"spec": True,
		"weight": True,
		"kit": True,
		"photometrics": True,
	},
	"ilL-LED-Sheet-Template": {
		"spec": True,
		"photometrics": True,
		"colorimetry": True,
		"power_supplies": True,
	},
}


def _placed(doctype):
	return {field["fieldname"] for field, _anchor in PLACED_FIELDS[doctype]}


def _tab_fields(doctype):
	parts = TEMPLATE_PARTS[doctype]
	weight = parts.get("weight") and WEIGHT_FIELD["fieldname"] not in _placed(doctype)
	left = [
		DISPLAY_NAME_FIELD,
		_WARRANTY,
		*(_LENGTHS if parts.get("lengths") else []),
		*([WEIGHT_FIELD] if weight else []),
		*([_TAPE_WEBFLOW_CATEGORY] if parts.get("category") else []),
		*([_TAPE_SPEC_SHEET_DIMENSIONS] if parts.get("spec_sheet_dimensions") else []),
		*([_TAPE_WIDTH] if parts.get("tape_width") else []),
		*(_DRIVER_SHEET if parts.get("driver_sheet") else []),
	]
	right = [
		_HERO_IMAGE,
		_HERO_IMAGE_ALT,
		*([_DIMENSIONS_TITLE] if parts.get("dimensions_title") else []),
		_DIMENSIONS_IMAGE,
		_SPEC_SHEET_PUBLIC_URL,
		*(_SPEC_SHEET_DATA if parts.get("spec") else []),
	]
	return [
		{"fieldname": TAB, "fieldtype": "Tab Break", "label": "Product Data"},
		_section("product_data_section", "Product Data"),
		*left,
		_column("product_data_column"),
		*right,
		*_SPECIFICATIONS,
		*([_POWER_SUPPLIES] if parts.get("power_supplies") else []),
		*_CERTIFICATIONS,
		*_SPEC_GALLERY,
		_section("web_configurator_section", "Configurator"),
		CONFIGURATOR_AUTO_FIELD,
		_configurator_table(CONFIGURATOR_TABLE[doctype]),
		# Owner, 2026-11-13: feed lengths belong with the configurator.
		*(_FEED_LENGTHS if parts.get("feed") else []),
		*(_OUTPUT_OPTIONS if parts.get("delivered_lumens") or parts.get("output_options") else []),
		*(_DRIVER_WATTAGE_SPECS if parts.get("driver_sheet") else []),
		*(_STOCK_LENGTHS if parts.get("stock_lengths") else []),
		*(_DELIVERED_LUMENS if parts.get("delivered_lumens") else []),
		*(
			_kit_components(parts["kit"] if isinstance(parts["kit"], str) else "Kit Components")
			if parts.get("kit")
			else []
		),
		*(_PHOTOMETRICS if parts.get("photometrics") else []),
		*(_COLORIMETRY if parts.get("colorimetry") else []),
	]


# Fields some templates defined before the Product Data tab existed; they keep
# their original place and meaning.
PREEXISTING = {
	"ilL-Fixture-Template": set(),
	"ilL-Tape-Neon-Template": {"warranty_years"},
	"ilL-Controller-Template": set(),
	"ilL-Driver-Template": set(),
	"ilL-Extrusion-Kit-Template": set(),
	"ilL-LED-Sheet-Template": set(),
}


def fields_for(doctype):
	"""Product Data tab fields for one template, skipping fieldnames it already defines."""
	return [field for field in _tab_fields(doctype) if field["fieldname"] not in PREEXISTING[doctype]]


def added_fieldnames(doctype):
	"""Data-bearing fieldnames this schema adds to one template, including Product Status,
	the identity fields and the fields placed above the tab."""
	return (
		{field["fieldname"] for field in fields_for(doctype) if not field["fieldtype"].endswith("Break")}
		| {STATUS_FIELD["fieldname"]}
		| {field["fieldname"] for field in IDENTITY_FIELDS}
		| _placed(doctype)
	)


# A template's Webflow Category decides its Webflow Product's Product Type (owner, 2026-11-03).
# Tape/Neon templates hold the Webflow Category in webflow_category (D54); the others in
# product_category.
CATEGORY_PRODUCT_TYPES = {
	"extrusions": "Extrusion Kit",
	"cob-tape": "COB Tape",
	"controls": "Controller",
	"landscape": "Fixture Template",
	"led-sheets": "LED Sheet",
	"led-tape": "LED Tape",
	"linear-fixtures": "Fixture Template",
	"neon": "LED Neon",
	"power-supplies": "Driver",
}


def template_category_field(doctype):
	return "webflow_category" if doctype == "ilL-Tape-Neon-Template" else "product_category"


def template_category(template):
	"""The template's Webflow Category (a link to ilL-Webflow-Category)."""
	return template.get(template_category_field(template.doctype))
