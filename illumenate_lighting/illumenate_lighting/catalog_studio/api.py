"""Catalog Studio endpoints (PDR 7.5). Every endpoint requires catalog staff access.

Reads use ``frappe.get_list`` and document permissions, so row and field permissions apply.
Changesets are saved with a revision check; runs go through ``engine.run``.
"""

import json

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.catalog_studio import engine, meta
from illumenate_lighting.illumenate_lighting.catalog_studio import ops as op_model
from illumenate_lighting.illumenate_lighting.portal.staff import require

CHANGESET = engine.CHANGESET
AUDIT = engine.AUDIT
MAX_LOAD = 200
MAX_PAGE = 100
COUNTS_KEY = "ill_catalog_studio_counts"
COUNTS_SECONDS = 60
EDITABLE = ("Draft", "Failed")


def _json(value, default):
	if value in (None, ""):
		return default
	if isinstance(value, str):
		try:
			return json.loads(value)
		except ValueError:
			frappe.throw(_("Send valid JSON"))
	return value


def _authorable(doctype):
	if not isinstance(doctype, str) or doctype not in meta.authorable_doctypes():
		frappe.throw(_("Choose a catalog DocType"))
	if not frappe.has_permission(doctype, "read"):
		frappe.throw(_("You cannot read {0}").format(doctype), frappe.PermissionError)


# ---------------------------------------------------------------- schema and records


@frappe.whitelist(methods=["GET"])
def doctypes():
	"""Authorable DocTypes the user can read, grouped for the Explorer, with counts and rights."""
	require("catalog")
	counts = frappe.cache().get_value(COUNTS_KEY) or {}
	fresh = not counts
	result = []
	for name in meta.authorable_doctypes():
		if not frappe.has_permission(name, "read"):
			continue
		if fresh:
			counts[name] = frappe.db.count(name)
		result.append(
			{
				"doctype": name,
				"group": meta.group(name),
				"count": counts.get(name),
				"can_create": bool(frappe.has_permission(name, "create")),
				"can_write": bool(frappe.has_permission(name, "write")),
			}
		)
	if fresh:
		frappe.cache().set_value(COUNTS_KEY, counts, expires_in_sec=COUNTS_SECONDS)
	return result


@frappe.whitelist(methods=["GET"])
def schema(doctypes=None):
	"""Live field metadata for the given DocTypes (JSON list or comma-separated) and their tables."""
	require("catalog")
	if isinstance(doctypes, str) and not doctypes.strip().startswith("["):
		doctypes = [name.strip() for name in doctypes.split(",") if name.strip()]
	names = _json(doctypes, None)
	if names is not None and (not isinstance(names, list) or not all(isinstance(n, str) for n in names)):
		frappe.throw(_("doctypes must be a list of DocType names"))
	return meta.schema(names)


def _list_fields(doctype):
	"""name plus the title, search and list-view fields the user may read."""
	doc_meta = frappe.get_meta(doctype)
	permitted = set(doc_meta.get_permitted_fieldnames(user=frappe.session.user))
	wanted = [doc_meta.title_field, *(doc_meta.search_fields or "").split(",")]
	wanted += [field.fieldname for field in doc_meta.fields if field.in_list_view]
	fields = []
	for fieldname in wanted:
		fieldname = (fieldname or "").strip()
		if (
			fieldname
			and fieldname not in fields
			and doc_meta.has_field(fieldname)
			and (frappe.session.user == "Administrator" or fieldname in permitted)
		):
			fields.append(fieldname)
	return fields[:8]


@frappe.whitelist(methods=["GET"])
def search(doctype, txt="", filters=None, page=0, page_length=20):
	"""Existing records for link cells and the Explorer list, newest first, paged."""
	require("catalog")
	_authorable(doctype)
	page_length = max(1, min(frappe.utils.cint(page_length) or 20, MAX_PAGE))
	start = max(0, frappe.utils.cint(page)) * page_length
	fields = _list_fields(doctype)
	txt = (txt or "").strip()
	or_filters = [[doctype, field, "like", f"%{txt}%"] for field in ["name", *fields]] if txt else None
	rows = frappe.get_list(
		doctype,
		fields=["name", "modified", *fields],
		filters=_json(filters, None),
		or_filters=or_filters,
		limit_start=start,
		limit_page_length=page_length + 1,
		order_by="modified desc",
	)
	return {"doctype": doctype, "fields": fields, "rows": rows[:page_length], "more": len(rows) > page_length}


@frappe.whitelist(methods=["GET"])
def omnisearch(txt="", limit=40):
	"""Records whose name matches ``txt``, across every authorable DocType the user can read."""
	require("catalog")
	txt, limit = (txt or "").strip(), max(1, min(frappe.utils.cint(limit) or 40, MAX_PAGE))
	if len(txt) < 2:
		return []
	found = []
	for doctype in meta.authorable_doctypes():
		if len(found) >= limit:
			break
		if not frappe.has_permission(doctype, "read"):
			continue
		for name in frappe.get_list(
			doctype,
			filters=[["name", "like", f"%{txt}%"]],
			pluck="name",
			limit_page_length=5,
			order_by="name asc",
		):
			found.append({"doctype": doctype, "group": meta.group(doctype), "name": name})
	return found[:limit]


@frappe.whitelist(methods=["POST"])
def load(doctype, names=None, filters=None, limit=MAX_LOAD):
	"""Full readable records to edit: by names, or by filters. Each carries its ``modified``.

	Returns {"records": [{"name", "modified", "record"} or {"name", "error"}], "truncated"}.
	"""
	require("catalog")
	_authorable(doctype)
	limit = max(1, min(frappe.utils.cint(limit) or MAX_LOAD, MAX_LOAD))
	names, filters = _json(names, None), _json(filters, None)
	truncated = False
	if names is None:
		names = frappe.get_list(
			doctype, filters=filters or {}, pluck="name", limit_page_length=limit + 1, order_by="name asc"
		)
		truncated = len(names) > limit
		names = names[:limit]
	elif not isinstance(names, list) or not all(isinstance(name, str) and name for name in names):
		frappe.throw(_("names must be a list of record names"))
	elif len(names) > limit:
		frappe.throw(_("Open up to {0} records at once").format(limit))
	schema_ = meta.schema([doctype])
	records = []
	for name in names:
		try:
			doc = frappe.get_doc(doctype, name)
			doc.check_permission("read")
			doc.apply_fieldlevel_read_permissions()
			records.append(
				{
					"name": doc.name,
					"modified": str(doc.modified),
					"record": op_model.project(doctype, doc.as_dict(), schema_),
				}
			)
		except (frappe.DoesNotExistError, frappe.PermissionError) as error:
			records.append({"name": name, "error": str(error) or type(error).__name__})
		finally:
			frappe.local.message_log = []
	return {"doctype": doctype, "records": records, "truncated": truncated}


REFERENCE_CAP = 50


@frappe.whitelist(methods=["GET"])
def references(doctype, name, limit=5):
	"""Catalog records that link to ``doctype`` ``name``, for the inspector's Used by list.

	Returns [{"doctype", "field", "label", "count", "more", "names"}]: ``count`` stops at
	REFERENCE_CAP (``more`` is then true) and ``names`` lists the first ``limit``. Only DocTypes the
	user can read are searched, through ``frappe.get_list``.
	"""
	require("catalog")
	_authorable(doctype)
	if not isinstance(name, str) or not name:
		frappe.throw(_("name is required"))
	limit = max(1, min(frappe.utils.cint(limit) or 5, 20))
	readable = [dt for dt in meta.authorable_doctypes() if frappe.has_permission(dt, "read")]
	found = []
	for parent, child, field, label in meta.link_sources(doctype, readable, frappe.get_meta):
		condition = [child, field, "=", name] if child else [field, "=", name]
		names = frappe.get_list(
			parent,
			filters=[condition],
			pluck="name",
			distinct=True,
			order_by="name asc",
			limit_page_length=REFERENCE_CAP + 1,
		)
		if parent == doctype and not child:
			names = [other for other in names if other != name]
		if names:
			found.append(
				{
					"doctype": parent,
					"field": field,
					"label": label,
					"count": min(len(names), REFERENCE_CAP),
					"more": len(names) > REFERENCE_CAP,
					"names": names[:limit],
				}
			)
	return sorted(found, key=lambda row: (-row["count"], row["doctype"], row["label"]))


# ---------------------------------------------------------------- changesets


def _summary(doc):
	return {
		"name": doc.name,
		"title": doc.title,
		"status": doc.status,
		"revision": doc.revision,
		"op_count": doc.op_count,
		"create_count": doc.create_count,
		"update_count": doc.update_count,
		"deactivate_count": doc.deactivate_count,
		"owner": doc.owner,
		"modified": str(doc.modified),
		"last_receipt": doc.last_receipt,
		"applied_on": str(doc.applied_on) if doc.applied_on else None,
	}


def _detail(doc):
	stored = _json(doc.ops_json, {"ops": []})
	return {
		**_summary(doc),
		"ops": stored.get("ops", []) if isinstance(stored, dict) else stored,
		"ui": _json(doc.ui_json, {}),
		"validation": _json(doc.validation_json, None),
		"can_write": bool(doc.has_permission("write")) and doc.status in EDITABLE,
	}


@frappe.whitelist(methods=["GET"])
def changesets(status=None, limit=50):
	"""The user's changesets (and those shared with them), most recently changed first."""
	require("catalog")
	filters = {"status": status} if status else {}
	rows = frappe.get_list(
		CHANGESET,
		filters=filters,
		fields=["name"],
		order_by="modified desc",
		limit_page_length=max(1, min(frappe.utils.cint(limit) or 50, MAX_PAGE)),
	)
	return [_summary(frappe.get_doc(CHANGESET, row.name)) for row in rows]


@frappe.whitelist(methods=["GET"])
def changeset(name):
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	return _detail(doc)


def _encode(operations):
	try:
		parsed = op_model.parse(operations if operations is not None else [])
	except op_model.ShapeError as error:
		frappe.throw("\n".join(error.errors))
	return json.dumps({"version": op_model.VERSION, "ops": parsed}, ensure_ascii=False)


@frappe.whitelist(methods=["POST"])
def create_changeset(title=None, ops=None, ui=None):
	"""A new Draft. ``ops`` may be empty."""
	require("catalog")
	operations = _json(ops, [])
	doc = frappe.get_doc(
		{
			"doctype": CHANGESET,
			"title": (title or "").strip()[:140],
			"status": "Draft",
			"revision": 1,
			"ops_json": _encode(operations),
			"ui_json": json.dumps(_json(ui, {})),
		}
	)
	doc.insert()
	return _detail(doc)


@frappe.whitelist(methods=["POST"])
def save_changeset(name, base_revision, ops=None, ui=None, title=None):
	"""Autosave. Refused (not raised) when someone saved a newer revision since ``base_revision``."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name, for_update=True)
	doc.check_permission("write")
	if doc.status not in EDITABLE:
		frappe.throw(_("This changeset was applied and can't be changed. Start a new changeset."))
	if frappe.utils.cint(base_revision) != frappe.utils.cint(doc.revision):
		return {"ok": False, "stale": True, "revision": doc.revision, "modified_by": doc.modified_by}
	if ops is not None:
		doc.ops_json = _encode(_json(ops, []))
	if ui is not None:
		doc.ui_json = json.dumps(_json(ui, {}))
	if title is not None:
		doc.title = (title or "").strip()[:140]
	doc.revision = frappe.utils.cint(doc.revision) + 1
	doc.status = "Draft"
	doc.save()
	return {"ok": True, **_summary(doc)}


@frappe.whitelist(methods=["POST"])
def discard_changeset(name):
	"""Delete a Draft or Failed changeset you own."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("delete")
	frappe.delete_doc(CHANGESET, doc.name)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def run(name, mode="Validate", revision=None):
	"""Validate, Dry Run or Apply a saved changeset (engine.run). Never retried by the client."""
	return engine.run(name, mode, revision)


@frappe.whitelist(methods=["GET"])
def history(limit=20):
	"""Recent Studio receipts: the user's own, or everyone's for System Managers."""
	require("catalog")
	limit = max(1, min(frappe.utils.cint(limit), MAX_PAGE))
	manager = frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
	filters = {"changeset": ["is", "set"]}
	if not manager:
		filters["user"] = frappe.session.user
	return frappe.get_all(
		AUDIT,
		filters=filters,
		limit_page_length=limit,
		order_by="creation desc",
		fields=[
			"name",
			"mode",
			"status",
			"changeset",
			"series_name",
			"record_count",
			"created_count",
			"updated_count",
			"deactivated_count",
			"error_count",
			"warning_count",
			"creation",
		],
	)
