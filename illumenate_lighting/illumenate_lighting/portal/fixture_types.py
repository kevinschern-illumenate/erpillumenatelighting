"""The fixture type library: other manufacturers' fixtures a dealer reuses (CAD toolkit fixture types).

An ``ilL-Fixture-Type`` is another manufacturer's fixture with every schedule field of an ``OTHER`` line
(manufacturer, model, trim, ... and the dealer design data), its spec sheet and the symbol the AutoCAD
toolkit draws for it. Specification only: it is never priced, and the lines made from it are ordinary
other-manufacturer lines that quotes, offers and orders keep leaving out.

Scope: ``Company`` types belong to one dealer company (a Customer) and are kept by its dealers;
``Global`` types are kept by ilLumenate staff and offered to everyone while active. A dealer sees their
company's types and the active Global ones; staff (System Manager, Sales) see and keep all of them.
Portal users reach the doctype only through this module.

Spec sheets arrive through the portal upload pipeline (``portal.files.upload`` without a parent, then
``spec_sheet_file_id`` here) and are served by :func:`download_spec_sheet` to whoever can see the type.
A line made from a type gets the spec sheet as its primary line document (:func:`attach_primary`).
"""

import json
import re

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.system_design.drawing_checks import OTHER_FIXTURE_FIELDS

DOCTYPE = "ilL-Fixture-Type"
SCHEDULE = "ilL-Project-Fixture-Schedule"
LINE_DOCUMENT = "ilL-Line-Document"
UPLOAD_DOCTYPE = "ilL-Portal-Upload"
SCOPES = ("Company", "Global")
SIZE_RULES = ("symbol", "real")
CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,19}$")
MAX_TEXT = 140
MAX_NOTES = 1000
MAX_ROWS = 2000
DOWNLOAD_PATH = "/api/method/illumenate_lighting.illumenate_lighting.portal.fixture_types.download_spec_sheet"
NUMBER_FIELDS = ("watts_each", "input_voltage_v", "third_party_ma")
TEXT_FIELDS = tuple(
	field for field in OTHER_FIXTURE_FIELDS if field not in NUMBER_FIELDS and field != "notes"
)
# Saving a change to any of these makes a new version; retiring or restoring does not.
VERSIONED = (
	"code",
	"description",
	"scope",
	"company",
	"size_rule",
	"symbol_json",
	"spec_sheet",
	*OTHER_FIXTURE_FIELDS,
)
EDITABLE = ("code", "description", "scope", "company", "size_rule", *OTHER_FIXTURE_FIELDS)
SPEC_FIELDS = ("spec_sheet", "spec_sheet_file", "spec_sheet_name", "spec_sheet_sha256")
ROW_FIELDS = (
	"name",
	"code",
	"description",
	"scope",
	"company",
	"active",
	"version",
	"size_rule",
	"symbol_json",
	*SPEC_FIELDS,
	"modified",
	*OTHER_FIXTURE_FIELDS,
)


# --- Pure rules ----------------------------------------------------------------------------------


def normalize_code(value):
	"""``D1`` from `` d1 ``; None when it is not a fixture type code (A-Z, 0-9, dashes, at most 20)."""
	code = str(value or "").strip().upper()
	return code if CODE.match(code) else None


def _point(value):
	return isinstance(value, (list, tuple)) and len(value) == 2 and all(_finite(item) for item in value)


def _finite(value):
	return (
		isinstance(value, (int, float))
		and not isinstance(value, bool)
		and value == value
		and abs(value) != float("inf")
	)


SYMBOL_KEYS = {
	"line": {"kind", "a", "b"},
	"circle": {"kind", "c", "r"},
	"arc": {"kind", "c", "r", "start", "end"},
	"pline": {"kind", "points", "closed"},
	"text": {"kind", "at", "height", "text", "rotation"},
}


def _entity_problems(entity, index):
	where = f"entities/{index}"
	if not isinstance(entity, dict) or entity.get("kind") not in SYMBOL_KEYS:
		return [f"{where}: kind must be line, circle, arc, pline or text"]
	kind = entity["kind"]
	extra = set(entity) - SYMBOL_KEYS[kind]
	if extra:
		return [f"{where}: unknown keys {', '.join(sorted(extra))}"]
	problems = []

	def need(ok, text):
		if not ok:
			problems.append(f"{where}: {text}")

	if kind == "line":
		need(_point(entity.get("a")) and _point(entity.get("b")), "a line needs points a and b")
	elif kind in ("circle", "arc"):
		need(_point(entity.get("c")), "needs a centre c")
		need(_finite(entity.get("r")) and entity.get("r") > 0, "needs a positive radius r")
		if kind == "arc":
			need(
				_finite(entity.get("start")) and _finite(entity.get("end")),
				"an arc needs start and end angles",
			)
	elif kind == "pline":
		points = entity.get("points")
		need(
			isinstance(points, list) and 2 <= len(points) <= 500 and all(_point(point) for point in points),
			"a pline needs 2 to 500 points",
		)
		need(isinstance(entity.get("closed", False), bool), "closed must be true or false")
	else:
		need(_point(entity.get("at")), "text needs a point at")
		need(_finite(entity.get("height")) and entity.get("height") > 0, "text needs a positive height")
		text = entity.get("text")
		need(isinstance(text, str) and 1 <= len(text) <= 250, "text needs 1 to 250 characters")
		need(_finite(entity.get("rotation", 0)), "rotation must be a number")
	return problems


def symbol_problems(symbol):
	"""Why ``symbol`` is not an ilq symbol (``IlqSymbolSchema``: ``{entities: [...]}``); [] when it is."""
	if not isinstance(symbol, dict) or set(symbol) != {"entities"}:
		return ["A symbol is an object with only entities"]
	entities = symbol["entities"]
	if not isinstance(entities, list) or not 1 <= len(entities) <= 500:
		return ["A symbol has 1 to 500 entities"]
	problems = []
	for index, entity in enumerate(entities):
		problems.extend(_entity_problems(entity, index))
	return problems[:10]


def parse_symbol(value):
	"""The symbol dict stored in ``symbol_json``, or None (blank or unreadable)."""
	if not value:
		return None
	if isinstance(value, dict):
		return value
	try:
		symbol = json.loads(value)
	except (TypeError, ValueError):
		return None
	return symbol if isinstance(symbol, dict) else None


def _blank(value):
	return value is None or (isinstance(value, str) and not value.strip())


def validate_type(doc):
	"""The ``ilL-Fixture-Type`` controller's ``validate``: code, scope, symbol, dealer data, version."""
	from illumenate_lighting.illumenate_lighting.system_design import dealer_data

	code = normalize_code(doc.get("code"))
	if not code:
		frappe.throw(_("A fixture type code is A-Z, 0-9 and dashes (at most 20), like D1 or F12-EM"))
	doc.code = code
	doc.scope = doc.get("scope") or "Company"
	if doc.scope not in SCOPES:
		frappe.throw(_("Scope must be Company or Global"))
	if doc.scope == "Global":
		doc.company = None
	elif not doc.get("company"):
		frappe.throw(_("Choose the company whose library keeps this fixture type"))
	if doc.get("size_rule") not in SIZE_RULES:
		doc.size_rule = "symbol"
	for field in ("manufacturer_name", "fixture_model_number"):
		if _blank(doc.get(field)):
			frappe.throw(_("A fixture type needs a manufacturer and a model number"))
	for field in ("description", *TEXT_FIELDS):
		value = doc.get(field)
		if isinstance(value, str):
			value = value.strip() or None
			doc.set(field, value)
		if value is not None and len(str(value)) > MAX_TEXT:
			frappe.throw(_("{0} is longer than {1} characters").format(field.replace("_", " "), MAX_TEXT))
	if doc.get("notes") and len(str(doc.notes)) > MAX_NOTES:
		frappe.throw(_("Notes are longer than {0} characters").format(MAX_NOTES))
	symbol = doc.get("symbol_json")
	if _blank(symbol):
		doc.symbol_json = None
	else:
		parsed = parse_symbol(symbol)
		problems = symbol_problems(parsed) if parsed is not None else [_("The symbol is not valid JSON")]
		if problems:
			frappe.throw(_("The symbol is not a CAD symbol: {0}").format("; ".join(problems[:3])))
		doc.symbol_json = json.dumps(parsed, sort_keys=True, separators=(",", ":"))
	for field, value in dealer_data.clean({field: doc.get(field) for field in dealer_data.FIELDS}).items():
		doc.set(field, value)
	taken = [
		name
		for name in frappe.get_all(
			DOCTYPE,
			filters={"scope": doc.scope, "company": doc.company or ["is", "not set"], "code": code},
			pluck="name",
		)
		if name != doc.name
	]
	if taken:
		frappe.throw(_("{0} is already a fixture type in this library ({1})").format(code, taken[0]))
	if doc.is_new():
		doc.version = 1
		return
	before = doc.get_doc_before_save()
	version = int((before or doc).get("version") or 1)
	if before is not None and any(_differs(before.get(field), doc.get(field)) for field in VERSIONED):
		version += 1
	doc.version = version


def _differs(old, new):
	if _blank(old) and _blank(new):
		return False
	if isinstance(old, (int, float)) or isinstance(new, (int, float)):
		try:
			return abs(float(old or 0) - float(new or 0)) > 1e-9
		except (TypeError, ValueError):
			return True
	return str(old if old is not None else "").strip() != str(new if new is not None else "").strip()


# --- Who sees and keeps what -----------------------------------------------------------------


def _actor(user=None):
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	user = user or frappe.session.user
	if user == "Guest":
		frappe.throw(_("Please log in to use the fixture type library"), frappe.PermissionError)
	return get_actor(user)


def is_staff(actor):
	"""System Manager or Sales: every type, Global ones included, can be kept."""
	if actor.is_internal:
		return True
	from illumenate_lighting.illumenate_lighting.portal.staff import allowed

	return bool(allowed("sales", actor.user))


def can_see(row, actor, staff):
	if staff:
		return True
	if row.get("scope") == "Global":
		return bool(row.get("active"))
	return bool(actor.customer) and row.get("company") == actor.customer


def can_edit(row, actor, staff):
	if staff:
		return True
	return bool(
		row.get("scope") == "Company"
		and actor.is_dealer
		and actor.customer
		and row.get("company") == actor.customer
	)


def _query(filters):
	return frappe.get_all(
		DOCTYPE, filters=filters, fields=list(ROW_FIELDS), order_by="code asc", limit_page_length=MAX_ROWS
	)


def visible_rows(actor, staff, include_retired=False, staff_all=True):
	"""The types ``actor`` sees: their company's and the active Global ones; staff see all of them.

	``staff_all`` False gives staff what the CAD catalog lists: Global types and their own company's.
	"""
	active = {} if include_retired else {"active": 1}
	if staff and staff_all:
		return _query(dict(active))
	rows = _query({"scope": "Global", "active": 1})
	if actor.customer:
		rows = _query({"scope": "Company", "company": actor.customer, **active}) + rows
	return rows


def _load(name, actor, staff, write=False):
	row = frappe.db.get_value(DOCTYPE, name, list(ROW_FIELDS), as_dict=True) if name else None
	if not row or not can_see(row, actor, staff):
		frappe.throw(_("Fixture type {0} was not found").format(name), frappe.DoesNotExistError)
	if write and not can_edit(row, actor, staff):
		frappe.throw(_("You cannot change fixture type {0}").format(row.get("code")), frappe.PermissionError)
	return row


def spec_url(row):
	"""Where a viewer of the type opens its spec sheet (the download checks who may), or None."""
	return f"{DOWNLOAD_PATH}?name={row.get('name')}" if row.get("spec_sheet_file") else None


def serialize(row, actor=None, staff=False):
	"""The library row the portal and the add-line dialog read."""
	values = {field: row.get(field) for field in OTHER_FIXTURE_FIELDS}
	return {
		"name": row.get("name"),
		"code": row.get("code"),
		"description": row.get("description"),
		"scope": row.get("scope"),
		"company": row.get("company"),
		"active": bool(row.get("active")),
		"version": int(row.get("version") or 1),
		"size_rule": row.get("size_rule") or "symbol",
		"symbol": parse_symbol(row.get("symbol_json")),
		"spec_sheet": spec_url(row),
		"spec_sheet_name": row.get("spec_sheet_name") if row.get("spec_sheet_file") else None,
		"editable": bool(actor is not None and can_edit(row, actor, staff)),
		"modified": str(row.get("modified")) if row.get("modified") else None,
		**values,
	}


def line_values(row):
	"""The schedule line fields an OTHER line takes from this type (the add-line prefill)."""
	values = {field: row.get(field) for field in OTHER_FIXTURE_FIELDS}
	values["notes"] = "\n".join(filter(None, (row.get("description"), row.get("notes")))) or None
	return {
		"manufacturer_type": "OTHER",
		"line_id": row.get("code"),
		**values,
		"fixture_type_ref": row.get("name"),
		"fixture_type_version": int(row.get("version") or 1),
		"spec_sheet": spec_url(row),
		"spec_sheet_name": row.get("spec_sheet_name") if row.get("spec_sheet_file") else None,
	}


def library_file(row):
	"""The type's spec sheet as a line document source (``attach_primary``), or None."""
	if not row or not row.get("spec_sheet_file"):
		return None
	return {
		"name": row.get("spec_sheet_file"),
		"file_name": row.get("spec_sheet_name") or row.get("spec_sheet_file"),
		"file_url": row.get("spec_sheet"),
		"sha256": row.get("spec_sheet_sha256"),
	}


# --- Lookups for the add-line path, the drawing import, DXF and the CAD catalog ----------------


def library_summary(name, user=None):
	"""Type ``name`` as the signed-in user may use it on a line, or None (unknown or not theirs)."""
	actor = _actor(user)
	row = frappe.db.get_value(DOCTYPE, name, list(ROW_FIELDS), as_dict=True) if name else None
	if not row or not can_see(row, actor, is_staff(actor)):
		return None
	return row


def find_by_code(code, user=None):
	"""The active type with ``code`` the user may draw: their company's first, then a Global one."""
	code = normalize_code(code)
	if not code:
		return None
	actor = _actor(user)
	scopes = []
	if actor.customer:
		scopes.append({"scope": "Company", "company": actor.customer})
	scopes.append({"scope": "Global"})
	for scope in scopes:
		rows = _query({**scope, "code": code, "active": 1})
		if rows:
			return rows[0]
	return None


def catalog_rows(user=None):
	"""The CAD catalog's ``library_types``: active types of the user's company and Global ones."""
	from frappe.utils import get_url

	if not frappe.db.exists("DocType", DOCTYPE):
		return []
	actor = _actor(user)
	rows = []
	for row in visible_rows(actor, is_staff(actor), staff_all=False):
		path = spec_url(row)
		rows.append(
			{
				"id": row.get("name"),
				"version": int(row.get("version") or 1),
				"code": row.get("code"),
				"description": row.get("description"),
				"size_rule": row.get("size_rule") or "symbol",
				"symbol": parse_symbol(row.get("symbol_json")),
				"spec_sheet_url": get_url(path) if path else None,
				**{field: row.get(field) for field in OTHER_FIXTURE_FIELDS},
			}
		)
	return rows


def apply_library(line_data, name, user=None):
	"""``(line_data, row)``: the empty other-manufacturer fields of ``line_data`` filled from type
	``name``; ``row`` None when the user cannot use that type."""
	row = library_summary(name, user)
	if row is None:
		return line_data, None
	filled = dict(line_data)
	for field, value in line_values(row).items():
		if field in OTHER_FIXTURE_FIELDS and _blank(filled.get(field)) and not _blank(value):
			filled[field] = value
	if _blank(filled.get("line_id")):
		filled["line_id"] = row.get("code")
	return filled, row


def attach_primary(schedule_name, line, file, replace=True):
	"""Make ``file`` (``{name, file_name, file_url, sha256}``) the line's primary spec sheet document.

	The line needs its ``line_key``. With ``replace`` an earlier primary is retired; without it, a line
	that already has a primary keeps it and nothing is attached. Returns True when attached.
	"""
	from illumenate_lighting.illumenate_lighting.portal.line_documents import active

	current = active(schedule_name, line) if line.get("line_key") else []
	primary = [row for row in current if row.get("is_primary")]
	if any(row.get("file") == file["name"] for row in primary):
		line.spec_sheet = file.get("file_url")
		return False
	if primary and not replace:
		return False
	for row in primary:
		frappe.db.set_value(LINE_DOCUMENT, row.name, {"is_primary": 0, "active": 0})
	doc = frappe.get_doc(
		{
			"doctype": LINE_DOCUMENT,
			"schedule": schedule_name,
			"line_key": line.line_key,
			"file": file["name"],
			"file_name": file.get("file_name"),
			"sha256": file.get("sha256"),
			"title": file.get("file_name"),
			"is_primary": 1,
			"active": 1,
			"attached_by": frappe.session.user,
		}
	)
	doc.flags.line_document_service = True
	doc.insert(ignore_permissions=True)
	line.spec_sheet = file.get("file_url")
	return True


def line_spec_file(schedule_name, line):
	"""The line's spec sheet as ``{name, file_name, file_url, sha256}`` (its primary document), or None."""
	rows = frappe.get_all(
		LINE_DOCUMENT,
		filters={
			"schedule": schedule_name,
			"line_key": line.get("line_key") or line.name,
			"active": 1,
			"is_primary": 1,
		},
		fields=["file", "file_name", "sha256"],
		order_by="creation desc",
		limit=1,
	)
	if rows:
		url = frappe.db.get_value("File", rows[0].file, "file_url")
		return {
			"name": rows[0].file,
			"file_name": rows[0].file_name,
			"file_url": url,
			"sha256": rows[0].sha256,
		}
	if not line.get("spec_sheet"):
		return None
	file = frappe.db.get_value("File", {"file_url": line.spec_sheet}, ["name", "file_name"], as_dict=True)
	if not file:
		return None
	sha = frappe.db.get_value(UPLOAD_DOCTYPE, {"file": file.name}, "sha256")
	return {"name": file.name, "file_name": file.file_name, "file_url": line.spec_sheet, "sha256": sha}


def _set_spec(doc, file):
	doc.spec_sheet = file.get("file_url") if file else None
	doc.spec_sheet_file = file.get("name") if file else None
	doc.spec_sheet_name = file.get("file_name") if file else None
	doc.spec_sheet_sha256 = file.get("sha256") if file else None


def save_from_drawing(kind, company, spec_file=None):
	"""``(name, version)``: the drawing's fixture type ``kind`` (ilq ``fixture_types`` item) kept in
	``company``'s library, updating the company's type with that code when there is one."""
	existing = frappe.get_all(
		DOCTYPE, filters={"scope": "Company", "company": company, "code": kind["code"]}, pluck="name", limit=1
	)
	doc = frappe.get_doc(DOCTYPE, existing[0]) if existing else frappe.get_doc({"doctype": DOCTYPE})
	values = {"code": kind["code"], "scope": "Company", "company": company, "active": 1}
	for field in ("description", "size_rule", *OTHER_FIXTURE_FIELDS):
		if field in kind:
			values[field] = kind[field]
	if "symbol" in kind:
		values["symbol_json"] = json.dumps(kind["symbol"], sort_keys=True) if kind["symbol"] else None
	for field, value in values.items():
		doc.set(field, value)
	if spec_file:
		_set_spec(doc, spec_file)
	if existing:
		doc.save(ignore_permissions=True)
	else:
		doc.insert(ignore_permissions=True)
	return doc.name, int(doc.get("version") or 1)


# --- Uploads ---------------------------------------------------------------------------------


def verified_upload(file_id, user):
	"""``(artifact, file metadata)`` for a parentless upload the user made through ``portal.files.upload``."""
	from illumenate_lighting.illumenate_lighting.portal.file_validation import validate_content

	if not frappe.db.exists("File", file_id):
		frappe.throw(_("Upload the spec sheet again"), frappe.PermissionError)
	file = frappe.get_doc("File", file_id)
	if file.attached_to_doctype != UPLOAD_DOCTYPE or not file.is_private:
		frappe.throw(_("Use a verified private upload"), frappe.PermissionError)
	artifact = frappe.get_doc(UPLOAD_DOCTYPE, file.attached_to_name)
	if artifact.requested_by != user or artifact.file != file.name:
		frappe.throw(_("This upload is unavailable"), frappe.PermissionError)
	if artifact.state != "STAGING" or artifact.parent_type or artifact.parent_name:
		frappe.throw(_("The upload belongs to another request"), frappe.PermissionError)
	try:
		metadata = validate_content(file.file_name, file.get_content())
	except ValueError as error:
		frappe.throw(str(error))
	if metadata["sha256"] != artifact.sha256:
		frappe.throw(_("Uploaded content changed; upload the file again"))
	return artifact, {
		"name": file.name,
		"file_name": file.file_name,
		"file_url": file.file_url,
		"sha256": artifact.sha256,
	}


def finalize_schedule_upload(file_id, schedule_name, source_schedule=None):
	"""A spec sheet uploaded against ``source_schedule`` (the preview's) or ``schedule_name``, finalized on
	``schedule_name``: ``{name, file_name, file_url, sha256}``.

	``portal.files.finalize_files`` wants the upload's own, still editable schedule; a drawing import into
	a new version has the upload on the version it locked, so the caller (which already holds edit
	rights on ``schedule_name``) checks the same facts here and moves the upload to the new version.
	"""
	from illumenate_lighting.illumenate_lighting.portal.file_validation import validate_content

	parents = {schedule_name, source_schedule or schedule_name}
	if not frappe.db.exists("File", file_id):
		frappe.throw(_("Upload the spec sheet again"), frappe.PermissionError)
	file = frappe.get_doc("File", file_id)
	if file.attached_to_doctype != UPLOAD_DOCTYPE or not file.is_private:
		frappe.throw(_("Use a verified private upload"), frappe.PermissionError)
	artifact = frappe.get_doc(UPLOAD_DOCTYPE, file.attached_to_name)
	if artifact.requested_by != frappe.session.user or artifact.file != file.name:
		frappe.throw(_("This upload is unavailable"), frappe.PermissionError)
	if artifact.parent_type != SCHEDULE or artifact.parent_name not in parents:
		frappe.throw(_("The upload belongs to another request"), frappe.PermissionError)
	if artifact.state not in ("STAGING", "FINALIZED"):
		frappe.throw(_("The upload is not ready"))
	try:
		metadata = validate_content(file.file_name, file.get_content())
	except ValueError as error:
		frappe.throw(str(error))
	if metadata["sha256"] != artifact.sha256:
		frappe.throw(_("Uploaded content changed; upload the file again"))
	artifact.parent_name, artifact.state = schedule_name, "FINALIZED"
	artifact.save(ignore_permissions=True)
	return {
		"name": file.name,
		"file_name": file.file_name,
		"file_url": file.file_url,
		"sha256": artifact.sha256,
	}


def _finalize(artifact, name):
	artifact.parent_type, artifact.parent_name, artifact.state = DOCTYPE, name, "FINALIZED"
	artifact.save(ignore_permissions=True)


# --- Endpoints -------------------------------------------------------------------------------


def _values(values):
	if isinstance(values, str):
		try:
			values = json.loads(values or "{}")
		except ValueError:
			frappe.throw(_("Invalid fixture type values"))
	if not isinstance(values, dict):
		frappe.throw(_("Invalid fixture type values"))
	return values


def _truthy(value):
	return value is True or str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _clean(field, value):
	if isinstance(value, str):
		value = value.strip()
		return value or None
	return value


@frappe.whitelist(methods=["GET"])
def list_fixture_types(search=None, include_retired=0):
	"""The library rows the user sees (:func:`serialize`), by code; ``search`` matches code, description,
	manufacturer and model."""
	actor = _actor()
	staff = is_staff(actor)
	rows = visible_rows(actor, staff, include_retired=_truthy(include_retired))
	needle = str(search or "").strip().lower()
	if needle:
		rows = [
			row
			for row in rows
			if any(
				needle in str(row.get(field) or "").lower()
				for field in ("code", "description", "manufacturer_name", "fixture_model_number")
			)
		]
	return [serialize(row, actor, staff) for row in rows]


@frappe.whitelist(methods=["GET"])
def get_fixture_type(name):
	actor = _actor()
	staff = is_staff(actor)
	return serialize(_load(name, actor, staff), actor, staff)


@frappe.whitelist(methods=["POST"])
def save_fixture_type(values, name=None):
	"""Add (no ``name``) or change a library type; returns its row.

	``values`` (JSON) holds any of :data:`EDITABLE`, ``symbol`` (an ilq symbol object, or null),
	``spec_sheet_file_id`` (a parentless upload of the user's) and ``remove_spec_sheet``. Dealers keep
	their own company's Company types; staff may also keep Global ones.
	"""
	values = _values(values)
	actor = _actor()
	staff = is_staff(actor)
	if not staff and not (actor.is_dealer and actor.customer):
		frappe.throw(_("Only dealers can keep fixture types for their company"), frappe.PermissionError)
	if name:
		_load(name, actor, staff, write=True)
		doc = frappe.get_doc(DOCTYPE, name)
	else:
		doc = frappe.get_doc({"doctype": DOCTYPE, "scope": "Company", "active": 1})
		doc.company = None if staff else actor.customer
	for field in EDITABLE:
		if field in values:
			doc.set(field, _clean(field, values[field]))
	if "symbol" in values:
		symbol = values["symbol"]
		doc.symbol_json = json.dumps(symbol, sort_keys=True) if symbol else None
	elif "symbol_json" in values:
		doc.symbol_json = values["symbol_json"] or None
	doc.scope = doc.get("scope") or "Company"
	if staff:
		if doc.scope == "Company" and not doc.get("company"):
			doc.company = actor.customer
	elif doc.scope != "Company" or doc.get("company") != actor.customer:
		frappe.throw(
			_("Dealers keep fixture types for their own company; ilLumenate keeps the Global ones"),
			frappe.PermissionError,
		)
	artifact = None
	if _truthy(values.get("remove_spec_sheet")):
		_set_spec(doc, None)
	if values.get("spec_sheet_file_id"):
		artifact, file = verified_upload(values["spec_sheet_file_id"], actor.user)
		_set_spec(doc, file)
	if name:
		doc.save(ignore_permissions=True)
	else:
		doc.insert(ignore_permissions=True)
	if artifact is not None:
		_finalize(artifact, doc.name)
	return serialize(doc, actor, staff)


def _set_active(name, active):
	actor = _actor()
	staff = is_staff(actor)
	_load(name, actor, staff, write=True)
	doc = frappe.get_doc(DOCTYPE, name)
	doc.active = 1 if active else 0
	doc.save(ignore_permissions=True)
	return serialize(doc, actor, staff)


@frappe.whitelist(methods=["POST"])
def retire_fixture_type(name):
	"""No longer offered (add line, CAD catalog, DXF); lines made from it keep their values."""
	return _set_active(name, False)


@frappe.whitelist(methods=["POST"])
def restore_fixture_type(name):
	return _set_active(name, True)


@frappe.whitelist(methods=["POST"])
def save_line_as_fixture_type(schedule, line_key, code=None):
	"""A Company type made from an OTHER schedule line (its fields and spec sheet): ``{name, code}``."""
	from illumenate_lighting.illumenate_lighting.portal.configuration import resolve_line, schedule_context

	actor = _actor()
	staff = is_staff(actor)
	doc = schedule_context(schedule)
	line = resolve_line(doc, line_key)
	if line.get("manufacturer_type") != "OTHER":
		frappe.throw(_("Only another manufacturer's line can be kept as a fixture type"))
	if not staff and not actor.is_dealer:
		frappe.throw(_("Only dealers can keep fixture types for their company"), frappe.PermissionError)
	company = (doc.get("customer") or actor.customer) if staff else actor.customer
	if not company:
		frappe.throw(_("There is no company to keep this fixture type for"))
	code = normalize_code(code or line.get("cad_type_code") or line.get("line_id"))
	if not code:
		frappe.throw(_("Give the fixture type a code: A-Z, 0-9 and dashes (at most 20), like D1"))
	taken = frappe.get_all(
		DOCTYPE, filters={"scope": "Company", "company": company, "code": code}, pluck="name", limit=1
	)
	if taken:
		frappe.throw(_("Your company library already has {0} ({1})").format(code, taken[0]))
	values = {field: line.get(field) for field in OTHER_FIXTURE_FIELDS}
	kind = frappe.get_doc(
		{"doctype": DOCTYPE, "code": code, "scope": "Company", "company": company, "active": 1}
	)
	for field, value in values.items():
		kind.set(field, value)
	_set_spec(kind, line_spec_file(doc.name, line))
	kind.insert(ignore_permissions=True)
	return {"name": kind.name, "code": kind.code}


@frappe.whitelist(methods=["GET"])
def fixture_type_line_values(name):
	"""The OTHER line values that type ``name`` prefills (:func:`line_values`)."""
	actor = _actor()
	return line_values(_load(name, actor, is_staff(actor)))


@frappe.whitelist(methods=["GET"])
def download_spec_sheet(name):
	"""The type's spec sheet, for anyone who sees the type (the File itself stays private)."""
	actor = _actor()
	row = _load(name, actor, is_staff(actor))
	if not row.get("spec_sheet_file"):
		frappe.throw(
			_("Fixture type {0} has no spec sheet").format(row.get("code")), frappe.DoesNotExistError
		)
	file = frappe.get_doc("File", row["spec_sheet_file"])
	frappe.local.response.update(
		type="download", filename=row.get("spec_sheet_name") or file.file_name, filecontent=file.get_content()
	)
