"""Live authoring schema for Catalog Studio, read from the site's DocType metadata.

The Catalog Builder edits from a snapshot of the repository DocType JSON, so it does not know the
site's custom fields or property setters (PDR 2.3). This module builds the same schema shape
(``{"doctypes": {name: {"autoname", "istable", "fields": [...]}}}``) from ``frappe.get_meta``,
which includes both and is already cached and invalidated by Frappe. The catalog_authoring
validators (``identity``, ``with_defaults``, ``_record_errors``, ``links``) work on it unchanged.

Frappe is imported inside the functions that read the site, so the shaping rules stay testable
without it.
"""

from ..catalog_authoring.schema import AUTHORED_ELSEWHERE, NON_VALUE, standard_doctypes

TABLES = {"Table", "Table MultiSelect"}
# ERPNext masters that catalogs create or edit, besides the app's own catalog DocTypes.
STANDARD = ("Item", "Item Attribute", "Item Group", "UOM", "Brand", "Item Price")
# Kept in step with catalog_authoring.schema.build_schema's selection (a test compares them).
PREFIXES = ("ilL-Attribute-", "ilL-Spec-", "ilL-Rel-")
SUFFIXES = ("-Template", "-Submittal-Mapping")
NAMED = {"ilL-Webflow-Product", "ilL-Webflow-Category"}
FIELD_KEYS = (
	"fieldname",
	"label",
	"fieldtype",
	"options",
	"reqd",
	"default",
	"description",
	"read_only",
	"hidden",
	"permlevel",
	"depends_on",
	"mandatory_depends_on",
	"in_list_view",
	"bold",
	"unique",
	"fetch_from",
	"length",
)
# Defaults that Frappe works out when the record is saved; they are never copied into a record.
DYNAMIC_DEFAULTS = {"today", "now", "__user", "__today"}


def is_authorable(name, istable=0, issingle=0):
	if istable or issingle:
		return False
	return name in STANDARD or name in NAMED or name.startswith(PREFIXES) or name.endswith(SUFFIXES)


def group(name):
	"""The Explorer group a DocType is listed under."""
	if name in STANDARD:
		return "Items"
	if name.startswith("ilL-Spec-") and not name.endswith("-Submittal-Mapping"):
		return "Specs"
	if name.endswith("-Template"):
		return "Templates"
	if name.startswith("ilL-Attribute-"):
		return "Attributes"
	if name.startswith("ilL-Rel-"):
		return "Maps"
	if name.endswith("-Submittal-Mapping"):
		# Spec submittals now come from Generate Spec and the configured spec sheets (speed PDR L3).
		return "Legacy"
	return "Webflow"


def is_dynamic_default(value):
	text = str(value or "").strip()
	return text.lower() in DYNAMIC_DEFAULTS or text.startswith((":", "eval:", "__"))


def field_dict(df, writable_levels=None):
	"""One DocField as a plain dict, with the user's write access folded into read_only."""
	field = {}
	for key in FIELD_KEYS:
		value = df.get(key)
		if value not in (None, "", 0):
			field[key] = value
	if "default" in field and is_dynamic_default(field["default"]):
		# Frappe fills it on save, so a record may leave it out even when it is required.
		del field["default"]
		field.pop("reqd", None)
		field["default_dynamic"] = 1
	if writable_levels is not None and int(field.get("permlevel") or 0) not in writable_levels:
		field["read_only"] = 1
		field["no_write_access"] = 1
	return field


def doctype_dict(meta, writable_levels=None):
	"""One DocType's authoring schema. Each field carries the ``tab`` and ``section`` it sits under
	in the Desk form, so the Studio's inspector can group fields the way people know them. An
	unlabelled Section Break continues the section above it (Desk draws it without a heading)."""
	fallback = standard_doctypes().get(meta.name, {})
	fields = []
	tab = section = ""
	for df in meta.fields:
		fieldtype = df.get("fieldtype")
		if fieldtype == "Tab Break":
			tab = section = df.get("label") or ""
		elif fieldtype == "Section Break" and df.get("label"):
			section = df.get("label")
		if fieldtype in NON_VALUE:
			continue
		field = field_dict(df, writable_levels)
		if section:
			field["section"] = section
		if tab:
			field["tab"] = tab
		field.update(AUTHORED_ELSEWHERE.get((meta.name, field["fieldname"]), {}))
		fields.append(field)
	return {
		"autoname": meta.get("autoname") or fallback.get("autoname", ""),
		"istable": int(meta.get("istable") or 0),
		"title_field": meta.get("title_field") or "",
		"search_fields": meta.get("search_fields") or "",
		"allow_rename": int(meta.get("allow_rename") or 0),
		"fields": fields,
	}


def writable_levels(meta, user=None):
	"""Permission levels the user may write on this DocType (level 0 is checked separately)."""
	import frappe

	if (user or frappe.session.user) == "Administrator":
		return None
	try:
		return set(meta.get_permlevel_access("write", user=user)) | {0}
	except (AttributeError, TypeError):
		return {0}


def authorable_doctypes():
	import frappe

	rows = frappe.get_all("DocType", filters={"istable": 0, "issingle": 0}, fields=["name"], pluck="name")
	return sorted(name for name in rows if is_authorable(name))


def schema(doctypes=None, user=None):
	"""Live schema for the given parent DocTypes (all authorable ones when omitted) and their children.

	Unknown or non-authorable names are skipped and listed under ``skipped``.
	"""
	import frappe

	allowed = set(authorable_doctypes())
	wanted = sorted(allowed if doctypes is None else set(doctypes))
	result, skipped = {}, []
	for name in wanted:
		if name not in allowed:
			skipped.append(name)
			continue
		meta = frappe.get_meta(name)
		levels = writable_levels(meta, user)
		result[name] = doctype_dict(meta, levels)
		pending = [name]
		while pending:
			for field in result[pending.pop()]["fields"]:
				child = field.get("options")
				if field["fieldtype"] in TABLES and child and child not in result:
					# Child fields follow the parent's permission levels, as in Frappe.
					result[child] = doctype_dict(frappe.get_meta(child), levels)
					pending.append(child)
	return {"schema_version": 4, "source": "live", "doctypes": result, "skipped": skipped}


def link_sources(target, doctypes, get_meta):
	"""Where records of ``doctypes`` can link to ``target``: [(parent, child_table, field, label)].

	``child_table`` is None for a field on the parent itself. Pure apart from ``get_meta``, so the
	inspector's "Used by" list is tested without a site.
	"""
	sources = []
	for parent in doctypes:
		parent_meta = get_meta(parent)
		for df in parent_meta.fields:
			if df.fieldtype == "Link" and df.options == target:
				sources.append((parent, None, df.fieldname, df.label or df.fieldname))
			elif df.fieldtype in TABLES and df.options:
				for child in get_meta(df.options).fields:
					if child.fieldtype == "Link" and child.options == target:
						label = f"{df.label or df.fieldname} / {child.label or child.fieldname}"
						sources.append((parent, df.options, child.fieldname, label))
	return sources
