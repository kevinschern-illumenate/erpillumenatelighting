"""Catalog Studio endpoints (PDR 7.5). Every endpoint requires catalog staff access.

Reads use ``frappe.get_list`` and document permissions, so row and field permissions apply.
Changesets are saved with a revision check; runs go through ``engine.run``.
"""

import html
import json

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.catalog_studio import (
	engine,
	graph,
	media,
	meta,
	recipes,
	sets,
	steps,
	usage,
)
from illumenate_lighting.illumenate_lighting.catalog_studio import ops as op_model
from illumenate_lighting.illumenate_lighting.catalog_studio import (
	readiness as readiness_model,
)
from illumenate_lighting.illumenate_lighting.catalog_studio import (
	revert as revert_model,
)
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


RELATED_CAP = 500


@frappe.whitelist(methods=["POST"])
def related(doctype, names):
	"""Catalog records that link to any of ``names`` (D3, Open related): plain Links, Links in
	child tables and Dynamic Links whose type can be ``doctype``.

	Returns [{"doctype", "field", "label", "count", "more", "names"}], each ``names`` capped at
	RELATED_CAP (``more`` is then true). Only DocTypes the user can read are searched.
	"""
	require("catalog")
	_authorable(doctype)
	names = _json(names, [])
	if not isinstance(names, list) or not all(isinstance(name, str) and name for name in names):
		frappe.throw(_("names must be a list of record names"))
	names = list(dict.fromkeys(names))[:MAX_LOAD]
	if not names:
		return []
	readable = [dt for dt in meta.authorable_doctypes() if frappe.has_permission(dt, "read")]
	queries = [
		(parent, label, [[child, field, "in", names]] if child else [[field, "in", names]], field)
		for parent, child, field, label in meta.link_sources(doctype, readable, frappe.get_meta)
	]
	for source in sets.sources(doctype, readable, frappe.get_meta):
		if source["type_field"]:
			filters = [[source["bind"], "in", names], [source["type_field"], "=", doctype]]
			queries.append((source["doctype"], source["bind"], filters, source["bind"]))
	found = []
	for parent, label, filters, field in queries:
		rows = frappe.get_list(
			parent,
			filters=filters,
			pluck="name",
			distinct=True,
			order_by="name asc",
			limit_page_length=RELATED_CAP + 1,
		)
		if parent == doctype:
			rows = [other for other in rows if other not in names]
		if rows:
			found.append(
				{
					"doctype": parent,
					"field": field,
					"label": label,
					"count": min(len(rows), RELATED_CAP),
					"more": len(rows) > RELATED_CAP,
					"names": rows[:RELATED_CAP],
				}
			)
	return sorted(found, key=lambda row: (-row["count"], row["doctype"], row["label"]))


RETIRE_ITEMS = 1000
# Documents that keep using retired records (LC1): counted, never changed.
RETIRE_USES = (
	("Quotation", "Quotation Item", "item_code", "items"),
	("Sales Order", "Sales Order Item", "item_code", "items"),
	("ilL-Configured-Fixture", None, "fixture_template", "templates"),
)


@frappe.whitelist(methods=["POST"])
def retire_impact(templates=None, item_pattern=None, items=None):
	"""What Retire family (LC1) would also touch, and what keeps using it. Read-only.

	``item_pattern`` finds the enabled Items whose code contains it (with ``items``, the Items to
	retire). Returns {"items", "more_items", "uses"}: ``uses`` lists open quotations and sales orders
	with those Items and configured fixtures built on ``templates``, as
	[{"doctype", "count", "more", "names"}]. A DocType the user can't read is left out.
	"""
	require("catalog")
	given = {"items": _json(items, []), "templates": _json(templates, [])}
	for key, names in given.items():
		if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
			frappe.throw(_("{0} must be a list of names").format(key))
		given[key] = list(dict.fromkeys(name for name in names if name))[: MAX_LOAD * 5]
	pattern = str(item_pattern or "").strip()
	more_items = False
	if pattern:
		if len(pattern) < 3 or "%" in pattern or "_" in pattern:
			frappe.throw(_("Enter at least 3 characters of the Item code, without % or _"))
		found = frappe.get_list(
			"Item",
			filters=[["item_code", "like", f"%{pattern}%"], ["disabled", "=", 0]],
			pluck="name",
			order_by="name asc",
			limit_page_length=RETIRE_ITEMS + 1,
		)
		more_items = len(found) > RETIRE_ITEMS
		given["items"] = list(dict.fromkeys([*given["items"], *found[:RETIRE_ITEMS]]))
	uses = []
	for doctype, child, field, key in RETIRE_USES:
		if (
			not given[key]
			or not frappe.db.exists("DocType", doctype)
			or not frappe.has_permission(doctype, "read")
		):
			continue
		filters = [[child, field, "in", given[key]]] if child else [[field, "in", given[key]]]
		if child:
			filters.append(["docstatus", "<", 2])
		names = frappe.get_list(
			doctype,
			filters=filters,
			pluck="name",
			distinct=True,
			order_by="modified desc",
			limit_page_length=RELATED_CAP + 1,
		)
		if names:
			uses.append(
				{
					"doctype": doctype,
					"count": min(len(names), RELATED_CAP),
					"more": len(names) > RELATED_CAP,
					"names": names[:20],
				}
			)
	return {"items": given["items"], "more_items": more_items, "uses": uses}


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
		"rename_count": doc.get("rename_count") or 0,
		"bulk_count": doc.get("bulk_count") or 0,
		"owner": doc.owner,
		"assigned_to": doc.get("assigned_to"),
		"reverts": doc.get("reverts"),
		"reverted_by": doc.get("reverted_by"),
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
		"media": media.parse_media(doc.get("media_json")),
		"validation": _json(doc.validation_json, None),
		"can_write": bool(doc.has_permission("write")) and doc.status in EDITABLE,
		"can_share": _can_share(doc),
		"revert_notes": doc.get("revert_notes") or "",
		"job": engine.job_state(doc.name) if doc.status == "Applying" else None,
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


MAX_MEDIA_ROWS = 200


def _encode_media(value):
	spec = _json(value, {})
	if not isinstance(spec, dict):
		frappe.throw(_("Media must be an object with rows"))
	rows = spec.get("rows") or []
	if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
		frappe.throw(_("Media rows must be a list of rows"))
	if len(rows) > MAX_MEDIA_ROWS:
		frappe.throw(_("A changeset can hold up to {0} media rows").format(MAX_MEDIA_ROWS))
	zip_ = spec.get("zip") if isinstance(spec.get("zip"), str) else None
	return json.dumps({"rows": rows, "zip": (zip_ or "").strip() or None}, ensure_ascii=False)


@frappe.whitelist(methods=["POST"])
def create_changeset(title=None, ops=None, ui=None, media_rows=None):
	"""A new Draft. ``ops`` may be empty."""
	require("catalog")
	operations = _json(ops, [])
	state = _json(ui, {})
	doc = frappe.get_doc(
		{
			"doctype": CHANGESET,
			"title": (title or "").strip()[:140],
			"status": "Draft",
			"revision": 1,
			"ops_json": _encode(operations),
			"ui_json": json.dumps(state),
			"usage_json": usage.from_ui(state),
			"media_json": _encode_media(media_rows) if media_rows is not None else None,
		}
	)
	doc.insert()
	return _detail(doc)


@frappe.whitelist(methods=["POST"])
def save_changeset(name, base_revision, ops=None, ui=None, title=None, media_rows=None):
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
		state = _json(ui, {})
		doc.ui_json = json.dumps(state)
		used = usage.from_ui(state)
		if used is not None:
			doc.usage_json = used
	if title is not None:
		doc.title = (title or "").strip()[:140]
	if media_rows is not None:
		doc.media_json = _encode_media(media_rows)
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
def run(name, mode="Validate", revision=None, background=0):
	"""Validate, Dry Run or Apply a saved changeset (engine.run). Never retried by the client.

	A Dry Run or Apply over engine.BACKGROUND_OVER records, or with ``background``, is queued
	instead (D10, R20): the response has ``queued`` and ``run_status`` reports progress."""
	require("catalog")
	if mode in ("Dry Run", "Apply"):
		doc = frappe.get_doc(CHANGESET, name)
		doc.check_permission("write")
		if frappe.utils.cint(background) or engine.size(doc) > engine.BACKGROUND_OVER:
			return engine.queue(name, mode, revision)
	return engine.run(name, mode, revision)


@frappe.whitelist(methods=["GET"])
def run_status(name):
	"""How far a background run got: {status, job: {state, mode, done, total, stage}, stale,
	response}. ``response`` is the run's result once ``job.state`` is done."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	state = engine.job_state(doc.name) or {}
	running = state.get("state") in ("queued", "running") or doc.status == "Applying"
	job = {key: value for key, value in state.items() if key != "response"}
	return {
		"name": doc.name,
		"status": doc.status,
		"job": job or None,
		"stale": bool(running and engine.stale(state)),
		"response": state.get("response") if state.get("state") == "done" else None,
	}


# ---------------------------------------------------------------- revert (R18)

REVERT_DAYS = 90


def _apply_receipt(doc):
	if doc.last_receipt and frappe.db.get_value(AUDIT, doc.last_receipt, ["mode", "status"]) == (
		"Apply",
		"Applied",
	):
		return doc.last_receipt
	found = frappe.get_all(
		AUDIT,
		filters={"changeset": doc.name, "mode": "Apply", "status": "Applied"},
		pluck="name",
		order_by="creation desc",
		limit_page_length=1,
	)
	return found[0] if found else None


@frappe.whitelist(methods=["POST"])
def revert(name):
	"""A new Draft that undoes an applied changeset (R18), built from its receipt's before-images.

	Opening an existing open revert of the same changeset returns that one instead. Review it and
	apply it like any other changeset; when it applies, the original is marked Reverted.
	"""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	if doc.status != "Applied":
		frappe.throw(_("Only an applied changeset can be reverted"))
	if not frappe.has_permission(CHANGESET, "create"):
		frappe.throw(_("You cannot create changesets"), frappe.PermissionError)
	open_ = frappe.get_list(
		CHANGESET,
		filters={"reverts": doc.name, "status": ["in", ["Draft", "Failed", "Applying"]]},
		pluck="name",
		limit_page_length=1,
	)
	if open_:
		existing = frappe.get_doc(CHANGESET, open_[0])
		return {
			**_detail(existing),
			"existing": True,
			"notes": _notes(existing),
			"data_only": revert_model.DATA_ONLY,
		}
	receipt_name = _apply_receipt(doc)
	if not receipt_name:
		frappe.throw(_("This changeset has no Apply receipt to revert from"))
	receipt = frappe.get_doc(AUDIT, receipt_name)
	before = _json(receipt.before_json, [])
	stored = _json(receipt.catalog_json, {"ops": []})
	original = stored.get("ops", []) if isinstance(stored, dict) else stored
	doctypes = {image.get("doctype") for image in before if isinstance(image, dict)}
	authorable = meta.authorable_doctypes()
	schema_ = meta.schema([dt for dt in doctypes if dt in authorable])
	operations, notes = revert_model.inverse(before, original, schema_)
	if doc.applied_on and frappe.utils.date_diff(frappe.utils.nowdate(), doc.applied_on) > REVERT_DAYS:
		notes.insert(
			0,
			f"Applied more than {REVERT_DAYS} days ago: records changed since show as conflicts to resolve",
		)
	if not operations:
		frappe.throw(
			_("Nothing to revert: {0}").format(
				"; ".join(notes) or _("the changeset changed no records that can be undone here")
			)
		)
	new = frappe.get_doc(
		{
			"doctype": CHANGESET,
			"title": f"Revert {doc.name}: {doc.title or ''}".strip()[:140],
			"status": "Draft",
			"revision": 1,
			"reverts": doc.name,
			"revert_notes": "\n".join(notes),
			"ops_json": _encode(operations),
			"ui_json": json.dumps({}),
		}
	)
	new.insert()
	return {**_detail(new), "existing": False, "notes": notes, "data_only": revert_model.DATA_ONLY}


def _notes(doc):
	return [line for line in (doc.get("revert_notes") or "").splitlines() if line.strip()]


# ---------------------------------------------------------------- bulk "Set field where…"

WHERE_SAMPLE = 20


@frappe.whitelist(methods=["POST"])
def where_preview(doctype, filters=None, fields=None):
	"""How many records a "Set field where…" filter matches, and the first few with the fields it
	sets, as the user can read them. Saves nothing."""
	require("catalog")
	_authorable(doctype)
	filters, fields = _json(filters, []), _json(fields, [])
	problems = op_model.where_problems({"filters": filters, "set": dict.fromkeys(fields or ["name"], 1)})
	if problems:
		frappe.throw("; ".join(problems))
	schema_ = meta.schema([doctype])
	known = {field["fieldname"] for field in schema_["doctypes"][doctype]["fields"]} | {"name"}
	unknown = sorted({row[0] for row in filters} - known | set(fields) - known)
	if unknown:
		frappe.throw(_("Unknown fields: {0}").format(", ".join(unknown)))
	names = frappe.get_list(
		doctype,
		filters=[list(row) for row in filters],
		pluck="name",
		order_by="name asc",
		limit_page_length=op_model.MAX_WHERE + 1,
	)
	readable = [field for field in fields if field != "name"][:6]
	sample = frappe.get_list(
		doctype,
		filters=[list(row) for row in filters],
		fields=["name", *readable],
		order_by="name asc",
		limit_page_length=WHERE_SAMPLE,
	)
	return {
		"doctype": doctype,
		"count": min(len(names), op_model.MAX_WHERE),
		"more": len(names) > op_model.MAX_WHERE,
		"limit": op_model.MAX_WHERE,
		"sample": [{key: op_model.plain(value) for key, value in row.items()} for row in sample],
	}


# ---------------------------------------------------------------- sharing and comments (R21)

PUBLISHER_ROLES = ("ilL Catalog Publisher", "System Manager")
MAX_COMMENT = 2000


def _manager():
	return frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()


def _can_share(doc):
	return doc.owner == frappe.session.user or _manager()


def _publishers():
	users = set(
		frappe.get_all(
			"Has Role",
			filters={"role": ["in", list(PUBLISHER_ROLES)], "parenttype": "User"},
			pluck="parent",
			limit_page_length=0,
		)
	)
	users.discard("Administrator")
	if not users:
		return []
	return frappe.get_all(
		"User",
		filters={"name": ["in", sorted(users)], "enabled": 1, "user_type": "System User"},
		fields=["name", "full_name"],
		order_by="full_name asc",
		limit_page_length=0,
	)


@frappe.whitelist(methods=["GET"])
def sharing(name):
	"""Who can see or edit a changeset, who it is assigned to, and the publishers it can go to."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	shares = frappe.get_all(
		"DocShare",
		filters={"share_doctype": CHANGESET, "share_name": doc.name, "user": ["is", "set"]},
		fields=["user", "read", "write"],
		order_by="creation asc",
	)
	can_share = _can_share(doc)
	return {
		"owner": doc.owner,
		"assigned_to": doc.get("assigned_to"),
		"can_share": can_share,
		"shares": [{"user": row.user, "write": bool(row.write)} for row in shares],
		"publishers": [
			{"user": row.name, "full_name": row.full_name or row.name}
			for row in (_publishers() if can_share else [])
			if row.name != doc.owner
		],
	}


@frappe.whitelist(methods=["POST"])
def share(name, user, write=1, assign=0):
	"""Share a changeset with another publisher (D8). ``assign`` also makes it theirs to finish."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	if not _can_share(doc):
		frappe.throw(_("Only the owner of a changeset can share it"), frappe.PermissionError)
	if user == doc.owner:
		frappe.throw(_("The owner can already edit this changeset"))
	if user not in {row.name for row in _publishers()}:
		frappe.throw(_("Share changesets with catalog publishers only"))
	from frappe.share import add_docshare

	assign = bool(frappe.utils.cint(assign))
	add_docshare(
		CHANGESET,
		doc.name,
		user,
		read=1,
		write=1 if assign or frappe.utils.cint(write) else 0,
		share=0,
		flags={"ignore_share_permission": True},
		notify=1,
	)
	if assign:
		frappe.db.set_value(CHANGESET, doc.name, "assigned_to", user, update_modified=False)
	return sharing(doc.name)


@frappe.whitelist(methods=["POST"])
def unshare(name, user):
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	if not _can_share(doc):
		frappe.throw(
			_("Only the owner of a changeset can change who it is shared with"), frappe.PermissionError
		)
	from frappe.share import remove

	remove(CHANGESET, doc.name, user, flags={"ignore_share_permission": True})
	if doc.get("assigned_to") == user:
		frappe.db.set_value(CHANGESET, doc.name, "assigned_to", None, update_modified=False)
	return sharing(doc.name)


def _plain_comment(content):
	return html.unescape(frappe.utils.strip_html_tags(content or ""))


@frappe.whitelist(methods=["GET"])
def comments(name):
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	rows = frappe.get_all(
		"Comment",
		filters={"reference_doctype": CHANGESET, "reference_name": doc.name, "comment_type": "Comment"},
		fields=["name", "comment_email", "comment_by", "content", "creation"],
		order_by="creation asc",
		limit_page_length=200,
	)
	return [
		{
			"name": row.name,
			"by": row.comment_by or row.comment_email,
			"email": row.comment_email,
			"text": _plain_comment(row.content),
			"at": str(row.creation),
		}
		for row in rows
	]


@frappe.whitelist(methods=["POST"])
def comment(name, text):
	"""Comment on a changeset anyone it is shared with can read."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	text = (text or "").strip()
	if not text:
		frappe.throw(_("Write a comment first"))
	if len(text) > MAX_COMMENT:
		frappe.throw(_("Keep comments under {0} characters").format(MAX_COMMENT))
	doc.add_comment(
		"Comment",
		frappe.utils.escape_html(text),
		comment_email=frappe.session.user,
		comment_by=frappe.utils.get_fullname(frappe.session.user),
	)
	return comments(doc.name)


OVERLAP_SCAN = 300


@frappe.whitelist(methods=["GET"])
def overlaps(name):
	"""Records this changeset changes that other open changesets also change (R21).

	Every open changeset is checked, including ones you can't open: those show only their name
	and owner, never their title or contents."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	stored = _json(doc.ops_json, {"ops": []})
	mine = op_model.record_keys(stored.get("ops", []) if isinstance(stored, dict) else stored)
	if not mine:
		return {"records": []}
	others = frappe.get_all(
		CHANGESET,
		filters={"status": ["in", ["Draft", "Failed", "Applying"]], "name": ["!=", doc.name]},
		fields=["name", "title", "owner", "ops_json", "modified"],
		order_by="modified desc",
		limit_page_length=OVERLAP_SCAN,
	)
	found = {}
	for other in others:
		stored = _json(other.ops_json, {"ops": []}) if other.ops_json else {"ops": []}
		try:
			keys = op_model.record_keys(stored.get("ops", []) if isinstance(stored, dict) else stored)
		except (AttributeError, TypeError):
			continue
		for key in sorted(mine & keys):
			found.setdefault(key, []).append(other)
	if not found:
		return {"records": []}
	names = sorted({other.name for rows in found.values() for other in rows})
	visible = set(
		frappe.get_list(CHANGESET, filters={"name": ["in", names]}, pluck="name", limit_page_length=0)
	)
	people = {}

	def person(user):
		if user not in people:
			people[user] = frappe.utils.get_fullname(user)
		return people[user]

	return {
		"records": [
			{
				"doctype": doctype,
				"name": record,
				"changesets": [
					{
						"name": other.name,
						"title": other.title if other.name in visible else "",
						"owner": person(other.owner),
						"visible": other.name in visible,
						"modified": str(other.modified),
					}
					for other in rows
				],
			}
			for (doctype, record), rows in sorted(found.items())
		]
	}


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


# ---------------------------------------------------------------- recipes (WP 2.1)

RECIPE = recipes.DOCTYPE
RECIPE_FIELDS = (
	"name",
	"recipe_name",
	"kind",
	"product_type",
	"target_doctype",
	"description",
	"shared",
	"builtin",
	"record_count",
	"code",
	"series",
	"product_name",
	"prefix",
	"version",
	"use_count",
	"last_used",
	"owner",
	"modified",
)


def _recipe_summary(doc):
	row = {field: doc.get(field) for field in RECIPE_FIELDS}
	row["modified"] = str(row["modified"])
	row["last_used"] = str(row["last_used"]) if row.get("last_used") else None
	row["version"] = frappe.utils.cint(row.get("version")) or 1
	row["can_write"] = bool(doc.has_permission("write"))
	return row


@frappe.whitelist(methods=["GET"])
def recipe_list(kind=None, doctype=None):
	"""Recipes the user can use: built-in, shared and their own. Rows recipes can be filtered by DocType."""
	require("catalog")
	filters = {}
	if kind:
		filters["kind"] = kind
	if doctype:
		filters["target_doctype"] = doctype
	rows = frappe.get_list(
		RECIPE, filters=filters, fields=["name"], order_by="builtin asc, modified desc", limit_page_length=500
	)
	return [_recipe_summary(frappe.get_doc(RECIPE, row.name)) for row in rows]


@frappe.whitelist(methods=["GET"])
def recipe(name):
	require("catalog")
	doc = frappe.get_doc(RECIPE, name)
	doc.check_permission("read")
	return {**_recipe_summary(doc), "body": _json(doc.body, {})}


def _exists(doctype, names):
	return engine.existence({doctype: set(names)}).get(doctype, set()) if names else set()


@frappe.whitelist(methods=["POST"])
def recipe_run(name, code="", series="", product_name="", picks=None):
	"""The new records a Records recipe makes for a product. Saves nothing (PDR 7.5)."""
	require("catalog")
	doc = frappe.get_doc(RECIPE, name)
	doc.check_permission("read")
	if doc.kind != "Records":
		frappe.throw(_("Only Records recipes make records; open Rows recipes from Generate rows"))
	body = _json(doc.body, {})
	if not (series or "").strip():
		frappe.throw(_("Enter the new series"))
	doctypes = [dt for dt in (body.get("records") or {}) if dt in meta.authorable_doctypes()]
	schema_ = meta.schema(doctypes)
	source = {key: doc.get(key) or "" for key in ("code", "series", "product_name", "prefix")}
	values = {"code": code or "", "series": series or "", "product_name": product_name or ""}
	result = recipes.run(body, source, values, schema_, _exists, _json(picks, {}))
	result["source"] = source
	return result


@frappe.whitelist(methods=["POST"])
def save_recipe(
	recipe_name,
	kind="Records",
	body=None,
	changeset=None,
	description="",
	product_type="",
	code="",
	series="",
	product_name="",
	shared=0,
	name=None,
	family=None,
):
	"""Create a recipe, or replace one you own (``name``). A Records recipe can be built from a
	changeset's new records (``changeset``), or from an existing family (``family``: {doctype, name},
	with ``code``, C4), instead of a ``body``. Replacing a body raises the version (C6)."""
	require("catalog")
	if kind not in recipes.KINDS:
		frappe.throw(_("Kind must be Records, Rows, Set or Steps"))
	if changeset:
		source = frappe.get_doc(CHANGESET, changeset)
		source.check_permission("read")
		stored = _json(source.ops_json, {"ops": []})
		operations = stored.get("ops", []) if isinstance(stored, dict) else stored
		doctypes = {op.get("doctype") for op in operations if op.get("op") == "create"}
		body = recipes.from_ops(
			operations, meta.schema([dt for dt in doctypes if dt in meta.authorable_doctypes()])
		)
		if not recipes.count(body):
			frappe.throw(_("The changeset has no new records to save as a recipe"))
	elif family:
		body = _family_recipe(_json(family, {}), (code or "").strip())
	body = _json(body, {})
	doc = frappe.get_doc(RECIPE, name) if name else frappe.new_doc(RECIPE)
	if name:
		doc.check_permission("write")
		if _json(doc.body, {}) != body:
			doc.version = (frappe.utils.cint(doc.version) or 1) + 1
	else:
		doc.version = 1
	doc.update(
		{
			"recipe_name": (recipe_name or "").strip()[:140],
			"kind": kind,
			"description": description or "",
			"product_type": (product_type or "").strip()[:140],
			"code": (code or "").strip(),
			"series": (series or "").strip(),
			"product_name": (product_name or "").strip(),
			"shared": 1 if frappe.utils.cint(shared) else 0,
			"body": json.dumps(body, indent=1, ensure_ascii=False),
		}
	)
	if not doc.recipe_name:
		frappe.throw(_("Name the recipe"))
	doc.save()
	return _recipe_summary(doc)


# Stands in for the family code while the family is planned, so only records whose names carry the
# code are copied into the recipe; anything shared (drivers, attributes) stays a link.
FAMILY_MARK = "ZQXRECIPECODEXQZ"


def _restore_code(value, code):
	if isinstance(value, str):
		# The rename keeps the case it matched (graph.same_case): a slug's code comes back lower case.
		return value.replace(FAMILY_MARK, code.upper()).replace(FAMILY_MARK.lower(), code.lower())
	if isinstance(value, list):
		return [_restore_code(item, code) for item in value]
	if isinstance(value, dict):
		return {key: _restore_code(item, code) for key, item in value.items()}
	return value


def _family_recipe(spec, code):
	"""A Records recipe body from an existing template's or product's family (C4)."""
	doctype, root = spec.get("doctype"), spec.get("name")
	if not doctype or not root:
		frappe.throw(_("Pick the template or product to make the recipe from"))
	_authorable(doctype)
	if not code:
		frappe.throw(_("Enter the family code its records are named with"))
	if code.lower() not in str(root).lower():
		frappe.throw(
			_("{0} is not in the name {1}: enter the code its records are named with").format(code, root)
		)
	family_ = _family(300)
	rename = graph.rule_renamer([{"find": code, "replace": FAMILY_MARK}], False)
	nodes, _truncated = family_.plan((doctype, root), rename, None, {})
	copies, _cleared = family_.copies(nodes, None)
	operations = [
		{"op": "create", "doctype": row["doctype"], "values": _restore_code(row["values"], code)}
		for row in copies
	]
	doctypes = {op["doctype"] for op in operations}
	body = recipes.from_ops(
		operations, meta.schema([dt for dt in doctypes if dt in meta.authorable_doctypes()])
	)
	if not recipes.count(body):
		frappe.throw(_("No records of the family carry the code {0} in their names").format(code))
	return body


@frappe.whitelist(methods=["POST"])
def delete_recipe(name):
	require("catalog")
	doc = frappe.get_doc(RECIPE, name)
	doc.check_permission("delete")
	frappe.delete_doc(RECIPE, doc.name)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def recipe_inputs(name, values=None):
	"""Defaults a Steps recipe's inputs read from the site, given the values entered so far (C1)."""
	require("catalog")
	doc = frappe.get_doc(RECIPE, name)
	doc.check_permission("read")
	body = _json(doc.body, {})
	authorable = set(meta.authorable_doctypes())
	return steps.site_defaults(
		body.get("inputs") or {},
		_json(values, {}) or {},
		frappe.get_list,
		lambda doctype: doctype in authorable and frappe.has_permission(doctype, "read"),
	)


# ---------------------------------------------------------------- standard sets (speed PDR B)

MAX_RELATED = 5000


@frappe.whitelist(methods=["GET"])
def set_sources(doctype):
	"""Relationship DocTypes whose records bind to ``doctype``, for Save as set (B2)."""
	require("catalog")
	_authorable(doctype)
	readable = [dt for dt in meta.authorable_doctypes() if frappe.has_permission(dt, "read")]
	return sets.sources(doctype, readable, frappe.get_meta)


@frappe.whitelist(methods=["POST"])
def related_rows(doctype, field, names, fields=None):
	"""Records of ``doctype`` whose ``field`` is one of ``names``, with ``fields``: the rows a set
	would add to, so Apply set skips rows that exist (B1)."""
	require("catalog")
	_authorable(doctype)
	names = _json(names, [])
	if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
		frappe.throw(_("names must be a list of record names"))
	known = {df.fieldname for df in frappe.get_meta(doctype).fields}
	wanted = [f for f in (_json(fields, None) or []) if isinstance(f, str) and f in known]
	if field not in known:
		frappe.throw(_("{0} has no field {1}").format(doctype, field))
	if not names:
		return {"rows": [], "truncated": False}
	rows = frappe.get_list(
		doctype,
		filters=[[field, "in", names]],
		fields=list(dict.fromkeys(["name", field, *wanted])),
		order_by="name asc",
		limit_page_length=MAX_RELATED + 1,
	)
	return {"rows": rows[:MAX_RELATED], "truncated": len(rows) > MAX_RELATED}


# ---------------------------------------------------------------- families (WP 2.2)


def _family(limit):
	authorable = meta.authorable_doctypes()
	return graph.Family(graph.Site(authorable), authorable, max(1, min(frappe.utils.cint(limit) or 300, 500)))


@frappe.whitelist(methods=["GET"])
def family(doctype, name, limit=300):
	"""Open family: every record of a template's or product's family, to open as editable."""
	require("catalog")
	_authorable(doctype)
	nodes, truncated = _family(limit).walk((doctype, name))
	found = [node for node in nodes if not node.get("missing")]
	return {"nodes": graph.summary(found), "unreadable": len(nodes) - len(found), "truncated": truncated}


@frappe.whitelist(methods=["POST"])
def clone_plan(doctype, name, rules=None, match_case=0, rename_text=0, modes=None, limit=300):
	"""Clone family: what each record of the family becomes under the rename rules, and the create
	values of the copies. Saves nothing; the Studio adds the copies to the changeset."""
	require("catalog")
	_authorable(doctype)
	rename = graph.rule_renamer(_json(rules, []), bool(frappe.utils.cint(match_case)))
	text = rename if frappe.utils.cint(rename_text) else None
	family_ = _family(limit)
	nodes, truncated = family_.plan((doctype, name), rename, text, _json(modes, {}))
	records, cleared = family_.copies(nodes, text)
	return {"nodes": graph.summary(nodes), "records": records, "cleared": cleared, "truncated": truncated}


# ---------------------------------------------------------------- media (WP 2.4)


@frappe.whitelist(methods=["POST"])
def upload(changeset):
	"""Stage a file for an Attach cell or the media manifest: private, attached to the changeset."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, changeset)
	doc.check_permission("write")
	if doc.status not in EDITABLE:
		frappe.throw(_("This changeset was applied and can't be changed. Start a new changeset."))
	upload_ = frappe.request.files.get("file") if frappe.request and frappe.request.files else None
	if not upload_:
		frappe.throw(_("Choose a file to upload"))
	try:
		return media.stage(doc.name, upload_.filename, upload_.stream.read())
	except ValueError as error:
		frappe.throw(str(error))


FILES_CAP = 20
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif")


@frappe.whitelist(methods=["GET"])
def files(txt="", images=0):
	"""Public files already on the site whose name contains ``txt`` (G2, reuse an existing file).

	Only public files are listed: anyone with the link can already open them. One row per file URL,
	newest first, at most FILES_CAP; ``images`` keeps only image files.
	"""
	require("catalog")
	txt = str(txt or "").strip()
	if len(txt) < 2:
		return []
	filters = [["is_folder", "=", 0], ["is_private", "=", 0], ["file_name", "like", f"%{txt}%"]]
	rows = frappe.get_all(
		"File",
		filters=filters,
		fields=["file_name", "file_url", "file_size", "modified"],
		order_by="modified desc",
		limit_page_length=FILES_CAP * 5,
	)
	found = {}
	for row in rows:
		url = row.file_url or ""
		if not url.startswith("/files/") or url in found:
			continue
		if frappe.utils.cint(images) and not url.lower().endswith(IMAGE_EXTENSIONS):
			continue
		found[url] = {
			"file_name": row.file_name,
			"file_url": url,
			"file_size": row.file_size,
			"modified": str(row.modified or ""),
		}
	return list(found.values())[:FILES_CAP]


# ---------------------------------------------------------------- impact and next steps (WP 2.5)

IMPACT_CAP = 50


def _products_for(doctype, name, authorable, seen):
	"""Webflow Products whose page depends on a record, within three links (template, spec, Item)."""
	from illumenate_lighting.illumenate_lighting.web_listing_schema import WEBFLOW_PRODUCT_LINKS

	key = (doctype, name)
	if key in seen or len(seen) > 400:
		return set()
	seen.add(key)
	if doctype == graph.PRODUCT:
		return {name}
	if doctype in WEBFLOW_PRODUCT_LINKS:
		return set(
			frappe.get_all(
				graph.PRODUCT,
				filters={WEBFLOW_PRODUCT_LINKS[doctype]: name},
				pluck="name",
				limit_page_length=IMPACT_CAP,
			)
		)
	found = set()
	parents = [dt for dt in authorable if graph.is_template(dt) or dt.startswith("ilL-Spec-")]
	if doctype.startswith("ilL-Spec-") or doctype == "Item":
		for parent, child, field, _label in meta.link_sources(doctype, parents, frappe.get_meta):
			filters = [[child, field, "=", name]] if child else [[field, "=", name]]
			for other in frappe.get_all(
				parent, filters=filters, pluck="name", distinct=True, limit_page_length=IMPACT_CAP
			):
				found |= _products_for(parent, other, authorable, seen)
	else:
		for owner_doctype, owner in graph.owners(
			doctype, _owner_links(doctype, name), meta.schema([doctype])
		):
			found |= _products_for(owner_doctype, owner, authorable, seen)
	return found


def _owner_links(doctype, name):
	try:
		doc = frappe.get_doc(doctype, name)
	except frappe.DoesNotExistError:
		return {}
	finally:
		frappe.local.message_log = []
	return doc.as_dict()


@frappe.whitelist(methods=["GET"])
def impact(name):
	"""Products on the website that a changeset touches (PDR R23): for the review, before Apply."""
	require("catalog")
	doc = frappe.get_doc(CHANGESET, name)
	doc.check_permission("read")
	stored = _json(doc.ops_json, {"ops": []})
	operations = stored.get("ops", []) if isinstance(stored, dict) else stored
	authorable = meta.authorable_doctypes()
	touched = set()
	for op in operations:
		if op.get("op") in ("update", "deactivate"):
			touched.add((op["doctype"], op["name"]))
		elif op.get("op") == "create" and op.get("doctype") in authorable:
			schema_ = meta.schema([op["doctype"]])
			for target, value in op_model.link_targets(op["doctype"], op.get("values") or {}, schema_):
				if graph.is_template(target) or target in (graph.PRODUCT,) or target.startswith("ilL-Spec-"):
					touched.add((target, value))
	products, seen = {}, set()
	for doctype, record in sorted(touched)[:IMPACT_CAP]:
		for product in _products_for(doctype, record, authorable, seen):
			products.setdefault(product, set()).add(f"{doctype} {record}")
	if not products:
		return {"products": []}
	rows = frappe.get_all(
		graph.PRODUCT,
		filters={"name": ["in", sorted(products)]},
		fields=["name", "product_name", "product_slug", "is_active", "webflow_item_id", "sync_status"],
		limit_page_length=0,
	)
	return {
		"products": [
			{
				"name": row.name,
				"product_name": row.product_name,
				"slug": row.product_slug,
				"active": bool(row.is_active),
				"published": bool(row.webflow_item_id),
				"sync_status": row.sync_status,
				"because": sorted(products[row.name])[:5],
			}
			for row in sorted(rows, key=lambda row: (not row.webflow_item_id, row.name))
		]
	}


# ---------------------------------------------------------------- follow-ups (speed PDR J2)

FOLLOW_UP_CAP = 50
TEMPLATE_KINDS = ("ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-LED-Sheet-Template")
FOLLOW_UPS = {
	# Fill the empty sections of the Part Number Builder (Desk: the template's button).
	"part_numbers": ("ilL-Fixture-Template",),
	# Apply Calculations: save the template, which rebuilds its specifications and compatible
	# power supplies, and saves its Webflow Product.
	"calculations": TEMPLATE_KINDS,
}


def _run_follow_up(action, doctype, name):
	if action == "part_numbers":
		from illumenate_lighting.illumenate_lighting.doctype.ill_fixture_template.ill_fixture_template import (
			populate_part_number_builder,
		)

		populate_part_number_builder(name)
	else:
		from illumenate_lighting.illumenate_lighting.template_listing import apply_calculations

		apply_calculations(doctype, name)


@frappe.whitelist(methods=["POST"])
def follow_up(action, doctype, names):
	"""Run a template's own rebuild on templates a changeset touched, after it is applied (J2).

	``action`` is "part_numbers" or "calculations". Each template needs write permission; one that
	fails is rolled back alone and reported. At most 50 at a time. Returns {"done", "failed"}.
	"""
	require("catalog")
	allowed = FOLLOW_UPS.get(action)
	if not allowed:
		frappe.throw(_("Unknown follow-up: {0}").format(action))
	if doctype not in allowed:
		frappe.throw(_("{0} can't be run on {1}").format(action, doctype))
	names = _json(names, [])
	if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
		frappe.throw(_("names must be a list of record names"))
	names = list(dict.fromkeys(name for name in names if name))
	if len(names) > FOLLOW_UP_CAP:
		frappe.throw(_("Run this on at most {0} records at a time").format(FOLLOW_UP_CAP))
	done, failed = [], []
	for name in names:
		if not frappe.db.exists(doctype, name):
			failed.append({"name": name, "error": _("not found")})
			continue
		if not frappe.has_permission(doctype, "write", doc=name):
			failed.append({"name": name, "error": _("you can't edit it")})
			continue
		frappe.db.savepoint("catalog_follow_up")
		try:
			_run_follow_up(action, doctype, name)
			done.append(name)
		except Exception as error:
			frappe.db.rollback(save_point="catalog_follow_up")
			failed.append({"name": name, "error": str(error) or type(error).__name__})
	return {"done": done, "failed": failed}


# ---------------------------------------------------------------- readiness worklist


@frappe.whitelist(methods=["GET"])
def readiness_sources():
	"""The readiness reports the worklist reads (readiness worklist plan)."""
	require("catalog")
	return readiness_model.sources()


@frappe.whitelist(methods=["GET"])
def readiness(source, refresh=0):
	"""One readiness report's gaps as worklist rows, with the records the Studio can open marked.

	Cached per user for a short while; ``refresh`` reads the report again (after an Apply)."""
	require("catalog")
	return readiness_model.report(source, bool(frappe.utils.cint(refresh)))
