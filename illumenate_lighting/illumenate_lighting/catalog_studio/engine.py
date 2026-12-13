"""Run a changeset: Validate, Dry Run or Apply, in one database transaction (PDR 7.4).

Generalizes the retired Catalog Builder's Check/Import engine (api/catalog_builder.py): per-operation
savepoints, dependency order, "depends on X, which failed" skipping and receipts written after the
rollback or commit. New here: updates (with conflict detection against the record as loaded),
deactivations, and before-images for revert.

- Validate: checks and a savepoint dry run of every operation; rolled back. Stores the result on
  the changeset. No receipt, no lock: the editor calls it as you type.
- Dry Run: the same, plus an ilL-Catalog-Import receipt.
- Apply: the same in a site lock, committed only when every operation succeeded, plus a receipt.

Renames run first (System Manager only, D6). A bulk ``update_where`` is expanded here into one
update per matching record. Dry Runs and Applies over BACKGROUND_OVER operations, or on request,
run in a background job (``queue``/``run_job``) that reports progress through the cache (R20).

Every run uses the user's own permissions. Only the receipt and the changeset bookkeeping are
written with ignore_permissions.
"""

import hashlib
import json
import time
from collections import defaultdict
from contextlib import suppress

import frappe
from frappe import _

from illumenate_lighting.illumenate_lighting.api import media_manifest
from illumenate_lighting.illumenate_lighting.catalog_authoring.catalog import identity, with_defaults
from illumenate_lighting.illumenate_lighting.catalog_studio import media, meta, ops, usage
from illumenate_lighting.illumenate_lighting.catalog_studio.errors import error_text, logged_messages
from illumenate_lighting.illumenate_lighting.portal.staff import require

CHANGESET = "ilL-Catalog-Changeset"
AUDIT = "ilL-Catalog-Import"
MODES = ("Validate", "Dry Run", "Apply")
SAVEPOINT = "ill_studio_op"
LOCK = "ill_catalog_studio_apply"
DONE = {"create": "created", "update": "updated", "deactivate": "deactivated", "rename": "renamed"}
BACKGROUND_OVER = 150  # D10
WHERE_SAMPLE = 25  # records of a bulk update checked as you type
JOB_TIMEOUT = 3 * 3600
JOB_SECONDS = 24 * 3600
STALE_SECONDS = 30 * 60


class SiteItems:
	"""item_rules lookup over the site's Items and Item Attributes (existence, not read access)."""

	def __init__(self):
		self._templates, self._attributes, self._variants = {}, {}, {}

	def template(self, code):
		if code not in self._templates:
			row = frappe.db.get_value("Item", code, ["has_variants", "stock_uom"], as_dict=True)
			self._templates[code] = row and {
				"has_variants": row.has_variants,
				"stock_uom": row.stock_uom,
				"attributes": frappe.get_all(
					"Item Variant Attribute",
					filters={"parent": code, "parenttype": "Item"},
					pluck="attribute",
					order_by="idx asc",
				),
			}
		return self._templates[code]

	def attribute(self, name):
		if name not in self._attributes:
			row = frappe.db.get_value(
				"Item Attribute",
				name,
				["numeric_values", "from_range", "to_range", "increment"],
				as_dict=True,
			)
			self._attributes[name] = row and {
				**row,
				"values": set(
					frappe.get_all(
						"Item Attribute Value",
						filters={"parent": name, "parenttype": "Item Attribute"},
						pluck="attribute_value",
					)
				),
			}
		return self._attributes[name]

	def variants(self, template):
		if template not in self._variants:
			codes = frappe.get_all("Item", filters={"variant_of": template}, pluck="name")
			combos = defaultdict(list)
			if codes:
				for row in frappe.get_all(
					"Item Variant Attribute",
					filters={"parenttype": "Item", "parent": ["in", codes]},
					fields=["parent", "attribute", "attribute_value"],
				):
					combos[row.parent].append((row.attribute, row.attribute_value))
			self._variants[template] = {code: tuple(rows) for code, rows in combos.items()}
		return self._variants[template]


def existence(wanted):
	"""{DocType: set(names that exist)}. Existence is independent of read permission."""
	found = {}
	for doctype, names in wanted.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		names, found[doctype] = sorted(names), set()
		for start in range(0, len(names), 500):
			found[doctype].update(
				frappe.get_all(
					doctype,
					filters={"name": ["in", names[start : start + 500]]},
					pluck="name",
					limit_page_length=0,
				)
			)
	return found


def run(changeset, mode, revision=None, *, job=False, progress=None):
	"""Run a saved changeset. Authorization is the only raised error; every run returns a result.

	``job``: this is the background job for the changeset (see run_job); ``progress(done, total,
	stage)`` is told how far the run got."""
	require("catalog")
	if mode not in MODES:
		frappe.throw(_("Mode must be one of {0}").format(", ".join(MODES)))
	doc = frappe.get_doc(CHANGESET, changeset)
	doc.check_permission("write")
	started = time.monotonic()
	log = {
		"mode": mode,
		"changeset": doc.name,
		"revision": doc.revision,
		"ops": [],
		"before": [],
		"new_files": [],
		"job": job,
		"progress": progress,
		"renamed": {},
	}
	try:
		try:
			response = _guarded(doc, mode, revision, log)
		except Exception:
			frappe.db.rollback()
			media_manifest.remove_new_files(log["new_files"])
			log["error_detail"] = frappe.get_traceback()
			response = _response(
				log,
				"Error",
				log.get("stage", "shape"),
				errors=["Unexpected server error. Nothing was saved."],
			)
		finally:
			frappe.local.message_log = []
		response["summary"]["duration_ms"] = int((time.monotonic() - started) * 1000)
		try:
			_record(doc, log, response)
		except Exception:
			with suppress(Exception):
				frappe.db.rollback()
			response["errors"].append(
				"The run's record could not be saved. "
				+ (
					"The changes were applied; reload the changeset before editing again."
					if response["status"] == "Applied"
					else "Run it again."
				)
			)
		return response
	finally:
		if log.get("zip_source") is not None:
			with suppress(Exception):
				log["zip_source"].close()
		if log.get("locked"):
			with suppress(Exception):
				frappe.db.sql("select release_lock(%s)", _lock_name())


def _guarded(doc, mode, revision, log):
	log["stage"] = "shape"
	if doc.status in ("Applied", "Reverted"):
		return _response(
			log, "Refused", "shape", errors=["This changeset was already applied. Start a new one."]
		)
	if doc.status == "Applying" and not log["job"]:
		return _response(
			log,
			"Refused",
			"shape",
			errors=["This changeset is being applied in the background. Wait for it to finish."],
		)
	if revision not in (None, "") and frappe.utils.cint(revision) != frappe.utils.cint(doc.revision):
		return _response(
			log,
			"Refused",
			"shape",
			errors=["The changeset changed since you opened it. Reload, then run it again."],
		)
	try:
		operations = ops.parse(doc.ops_json)
	except ops.ShapeError as error:
		return _response(log, "Refused", "shape", errors=error.errors)
	refused = _media_shape(doc, log)
	if refused:
		return refused
	if not operations and not log.get("media_rows"):
		return _response(log, "Refused", "shape", errors=["The changeset has no changes yet"])
	log["ops"] = operations

	schema = meta.schema({op["doctype"] for op in operations})
	operations, where_findings, errors = _expand(operations, schema, mode, log)
	if errors:
		return _response(log, "Failed", "shape", errors=errors)
	log["expanded"] = operations
	if len(operations) > ops.MAX_OPS and not log["job"]:
		return _response(
			log,
			"Refused",
			"shape",
			errors=[
				f"{len(operations)} operations are too many to check as you type: use Dry Run, "
				"which runs in the background"
				if mode == "Validate"
				else f"{len(operations)} operations run in the background: start it again from the Studio"
			],
		)

	log["stage"] = "validate"
	_progress(log, 0, len(operations), "validate")
	current = _load(operations, schema)
	findings, order = ops.validate(
		operations, schema, current, existence(ops.wanted_names(operations, schema, current)), SiteItems()
	)
	findings = where_findings + _fold(findings, operations)
	conflicts = {}
	for op in operations:
		key = (op["doctype"], op.get("name"))
		if op["op"] == "update" and key in current:
			found = ops.conflicts(op, current[key]["record"], current[key]["modified"])
			if found:
				conflicts[op["id"]] = found
				findings.extend(
					ops.finding(op["id"], "Changed in ERPNext since you opened it: choose a value", field)
					for field in found
				)
	log["findings"], log["conflicts"] = findings, conflicts
	if any(row["level"] == "error" for row in findings):
		return _response(log, "Failed", "validate")

	log["stage"] = "permissions"
	errors = []
	manager = frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
	for op in operations:
		if op["op"] == "create":
			if not frappe.has_permission(op["doctype"], "create"):
				errors.append(f"You cannot create {op['doctype']}")
		elif op["op"] == "rename" and not manager:
			errors.append("Only a System Manager can rename existing records")
		elif not frappe.has_permission(op["doctype"], "write", doc=op["name"]):
			errors.append(f"You cannot change {op['doctype']} {op['name']}")
	if errors:
		return _response(log, "Failed", "permissions", errors=sorted(set(errors)))

	if mode == "Apply":
		log["stage"] = "lock"
		wait = 120 if log["job"] else 0  # A background apply waits its turn.
		if frappe.db.sql("select get_lock(%s, %s)", (_lock_name(), wait))[0][0] != 1:
			return _response(
				log, "Refused", "lock", errors=["Another changeset is being applied; try again shortly"]
			)
		log["locked"] = True

	log["stage"] = "execute"
	if mode == "Apply":
		log["staged"] = media.staged(doc.name)
	by_id = {op["id"]: op for op in operations}
	results = _execute([by_id[op_id] for op_id in order], schema, mode, log)
	failed = any(row["status"] in {"error", "skipped", "conflict"} for row in results)
	errors, planned = [], None
	if log.get("media_rows") and not failed:
		log["stage"] = "media"
		errors, planned = _media_stage(mode, log)
		failed = bool(errors) or any(row["status"] == "error" for row in planned or [])
	if mode != "Apply" or failed:
		frappe.db.rollback()
		if mode == "Apply":
			media_manifest.remove_new_files(log["new_files"])
		status = ("Failed" if failed else "Passed") if mode != "Apply" else "Rolled Back"
	else:
		# commit every operation and the media together, before the receipt.
		frappe.db.commit()  # nosemgrep
		status = "Applied"
	return _response(log, status, log["stage"], errors=errors, results=results, media=planned)


def _progress(log, done, total, stage="execute"):
	if log.get("progress"):
		with suppress(Exception):
			log["progress"](done, total, stage)


def _expand(operations, schema, mode, log):
	"""Replace every update_where with one update per matching record.

	Returns (operations, findings, errors). As you type (Validate) only WHERE_SAMPLE records of
	each bulk update are checked; Dry Run and Apply check them all.
	"""
	result, findings, errors = [], [], []
	explicit = ops.record_keys(operations)
	log["where"] = {}
	for op in operations:
		if op["op"] != "update_where":
			result.append(op)
			continue
		doctype = op["doctype"]
		meta_ = schema["doctypes"].get(doctype)
		if not meta_ or meta_.get("istable"):
			errors.append(f"{op['id']}: {doctype} is not a catalog DocType you can edit here")
			continue
		fields = {field["fieldname"]: field for field in meta_["fields"]}
		unknown = {row[0] for row in op["filters"] if row[0] != "name" and row[0] not in fields}
		unknown |= {key for key in op["set"] if key not in fields or fields[key]["fieldtype"] in ops.TABLES}
		if unknown:
			errors.append(f"{op['id']}: unknown or table fields {', '.join(sorted(unknown))}")
			continue
		names = frappe.get_list(
			doctype,
			filters=[list(row) for row in op["filters"]],
			pluck="name",
			order_by="name asc",
			limit_page_length=ops.MAX_WHERE + 1,
		)
		if len(names) > ops.MAX_WHERE:
			errors.append(f"{op['id']}: matches more than {ops.MAX_WHERE} records; narrow the filter")
			continue
		kept = [name for name in names if (doctype, name) not in explicit]
		info = {"count": len(names), "skipped": len(names) - len(kept), "expected": op.get("expected")}
		if not names:
			findings.append(ops.finding(op["id"], "No records match this filter", level="warning"))
		if info["skipped"]:
			findings.append(
				ops.finding(
					op["id"],
					f"{info['skipped']} matching records are also edited elsewhere in this changeset; "
					"those edits win",
					level="warning",
				)
			)
		if op.get("expected") is not None and op["expected"] != len(names):
			findings.append(
				ops.finding(
					op["id"],
					f"Now matches {len(names)} records (the preview showed {op['expected']})",
					level="warning",
				)
			)
		if mode == "Validate" and not log["job"] and len(kept) > WHERE_SAMPLE:
			findings.append(
				ops.finding(
					op["id"],
					f"Checked {WHERE_SAMPLE} of {len(kept)} matching records as you type; "
					"Dry Run checks them all",
					level="warning",
				)
			)
			kept = kept[:WHERE_SAMPLE]
		info["checked"] = len(kept)
		log["where"][op["id"]] = info
		result.extend(ops.expand(op, kept))
	return result, findings, errors


def _fold(findings, operations):
	"""Findings of a bulk update's records, folded into one finding per message on the bulk op."""
	parent_of = {op["id"]: op["where"] for op in operations if op.get("where")}
	if not parent_of:
		return findings
	out, grouped = [], {}
	for row in findings:
		parent = parent_of.get(row["op"])
		if not parent:
			out.append(row)
			continue
		key = (parent, row["field"], row["message"], row["level"])
		if key not in grouped:
			grouped[key] = {**row, "op": parent, "records": []}
			out.append(grouped[key])
		grouped[key]["records"].append(row["op"][len(parent) + 1 :])
	for row in grouped.values():
		names = row["records"]
		row["message"] += (
			f" ({names[0]})"
			if len(names) == 1
			else f" ({len(names)} records, such as {', '.join(names[:3])})"
		)
		row["records"] = names[:20]
	return out


def _media_shape(doc, log):
	"""Read the changeset's media manifest before any lock or write. Returns a refusal or None."""
	spec = media.parse_media(doc.get("media_json"))
	if not spec["rows"]:
		return None
	try:
		rows = media_manifest.parse_manifest(spec["rows"])
		zip_source = media_manifest.ZipSource(spec["zip"]) if spec["zip"] else None
		log["zip_source"] = zip_source
		if zip_source:
			zip_source.identity()
	except media_manifest.ManifestError as error:
		return _response(log, "Refused", "shape", errors=[f"Media: {error}"])
	log["media_rows"] = rows
	return None


def _media_stage(mode, log):
	"""Plan every manifest row; on Apply attach the files. Returns (errors, planned rows)."""
	try:
		planned = media_manifest.plan(log["media_rows"], log.get("zip_source"))
	except media_manifest.ManifestError as error:
		return [f"Media: {error}"], None
	if mode != "Apply" or any(row["status"] == "error" for row in planned):
		return [], planned
	frappe.local.message_log = []
	try:
		media_manifest.apply(planned, log["new_files"])
	except Exception as error:
		return [f"Attaching media failed, so nothing was saved: {error_text(error)}"], planned
	return [], planned


def _load(operations, schema):
	"""The live records that updates and deactivations change, as the user can read them."""
	current = {}
	for op in operations:
		if op["op"] == "create" or op["doctype"] not in schema["doctypes"]:
			continue
		try:
			doc = frappe.get_doc(op["doctype"], op["name"])
			doc.check_permission("read")
		except (frappe.DoesNotExistError, frappe.PermissionError):
			continue  # validate() reports it.
		finally:
			frappe.local.message_log = []
		current[op["doctype"], op["name"]] = {
			"record": ops.project(op["doctype"], doc.as_dict(), schema),
			"modified": str(doc.modified),
		}
	return current


def _execute(operations, schema, mode, log):
	failed, results = set(), []
	for index, op in enumerate(operations):
		_progress(log, index, len(operations))
		doctype = op["doctype"]
		result = {
			"id": op["id"],
			"op": op["op"],
			"doctype": doctype,
			"name": op.get("name", ""),
			"status": "skipped",
			"message": "",
			"warnings": [],
		}
		if op.get("where"):
			result["where"] = op["where"]
		results.append(result)
		if op["op"] == "create":
			record = with_defaults(doctype, op["values"], schema)
			key, links = (
				(doctype, identity(doctype, record, schema)),
				ops.link_targets(doctype, record, schema),
			)
		else:
			key = (doctype, op["name"])
			if op["op"] != "rename" and key in failed:
				result["message"] = f"Depends on the rename of {doctype} {op['name']}, which failed"
				continue
			links = {
				(target, value)
				for table in [op.get("set", {}), {k: t["rows"] for k, t in op.get("tables", {}).items()}]
				for target, value in ops.link_targets(doctype, table, schema)
			}
		blocked = sorted(f"{target} {value}" for target, value in links if (target, value) in failed)
		if blocked:
			failed.add(key)
			result["message"] = f"Depends on {blocked[0]}, which failed"
			continue
		frappe.local.message_log = []
		frappe.db.savepoint(SAVEPOINT)
		try:
			status = _apply(op, schema, result, log)
		except Exception as error:
			frappe.db.rollback(save_point=SAVEPOINT)
			failed.add(key)
			result.update(status="error", message=error_text(error))
		else:
			frappe.db.release_savepoint(SAVEPOINT)
			if status == "conflict":
				failed.add(key)
			elif status != "unchanged" and mode != "Apply":
				status = "checked"
			result.update(status=status, warnings=logged_messages())
	_progress(log, len(operations), len(operations))
	return results


def _apply(op, schema, result, log):
	"""Run one operation; returns its status. Raises on a failed save."""
	doctype = op["doctype"]
	staged = log.get("staged") or {}
	if op["op"] == "create":
		values, published, fields = op["values"], {}, {}
		if staged:
			fields = media.staged_urls(doctype, values, schema, staged)
			if fields:
				published = media.publish(fields, staged, log["new_files"])
				values = media.replace_urls(
					doctype, values, schema, {url: pub[0] for url, pub in published.items()}
				)
		doc = frappe.get_doc({**values, "doctype": doctype})
		doc.insert()
		if published:
			media.attach_published(published, fields, doctype, doc.name)
		result["name"] = doc.name
		log["before"].append(
			{
				"id": op["id"],
				"op": "create",
				"doctype": doctype,
				"name": doc.name,
				"modified_after": str(doc.modified),
			}
		)
		return "created"

	if op["op"] == "rename":
		new_name = frappe.rename_doc(doctype, op["name"], op["new_name"], merge=False, show_alert=False)
		new_name = new_name if isinstance(new_name, str) and new_name else op["new_name"]
		log["renamed"][doctype, op["name"]] = new_name
		result.update(name=new_name, old_name=op["name"])
		log["before"].append(
			{"id": op["id"], "op": "rename", "doctype": doctype, "name": new_name, "old_name": op["name"]}
		)
		return "renamed"

	# Lock the row so nobody saves it between the conflict check and this save.
	name = log["renamed"].get((doctype, op["name"]), op["name"])
	if name != op["name"]:
		result["name"] = name
	doc = frappe.get_doc(doctype, name, for_update=True)
	live = ops.project(doctype, doc.as_dict(), schema)
	if op["op"] == "update":
		found = ops.conflicts(op, live, doc.modified)
		if found:
			result["message"] = "Changed in ERPNext since you opened it: " + ", ".join(sorted(found))
			result["conflicts"] = found
			return "conflict"
		if ops.unchanged(op, live):
			return "unchanged"
		before = {
			"values": {key: live.get(key) for key in op.get("set", {})},
			"tables": {key: live.get(key, []) for key in op.get("tables", {})},
		}
		changes = {**op.get("set", {}), **{key: table["rows"] for key, table in op.get("tables", {}).items()}}
		published, fields = {}, {}
		if staged:
			fields = media.staged_urls(doctype, changes, schema, staged)
			if fields:
				published = media.publish(fields, staged, log["new_files"])
				changes = media.replace_urls(
					doctype, changes, schema, {url: pub[0] for url, pub in published.items()}
				)
		for key in op.get("set", {}):
			value = changes.get(key)
			doc.set(key, None if value in ("", [], None) else value)
		for key in op.get("tables", {}):
			_set_rows(doc, key, changes.get(key) or [], schema)
		if published:
			media.attach_published(published, fields, doctype, doc.name)
	else:
		field, value = ops.deactivate_field(schema["doctypes"][doctype])
		if ops.norm(doc.get(field)) == ops.norm(value):
			return "unchanged"
		before = {"values": {field: doc.get(field)}, "tables": {}}
		doc.set(field, value)
	modified = str(doc.modified)
	doc.save()
	image = {
		"id": op["id"],
		"op": op["op"],
		"doctype": doctype,
		"name": doc.name,
		"modified_before": modified,
		"modified_after": str(doc.modified),
		**before,
	}
	if op["op"] == "update":
		saved = ops.project(doctype, doc.as_dict(), schema)
		image["after"] = {
			"values": {key: saved.get(key) for key in op.get("set", {})},
			"tables": {key: saved.get(key, []) for key in op.get("tables", {})},
		}
	log["before"].append(image)
	return DONE[op["op"]]


def _set_rows(doc, fieldname, rows, schema):
	"""Make a child table match ``rows``: rows with a known name update in place, others are added,
	and rows left out are removed when the document saves."""
	child_type = doc.meta.get_field(fieldname).options
	values = [field["fieldname"] for field in schema["doctypes"][child_type]["fields"]]
	existing = {row.name: row for row in doc.get(fieldname) or []}
	desired = []
	for row in rows:
		child = existing.pop(row.get("name"), None) if row.get("name") else None
		if child is None:
			desired.append({key: value for key, value in row.items() if key != "name"})
			continue
		for key in values:
			child.set(key, row.get(key))
		desired.append(child)
	doc.set(fieldname, desired)
	for index, child in enumerate(doc.get(fieldname), 1):
		child.idx = index


def _lock_name():
	return f"{LOCK}:{frappe.local.site}"


def _response(log, status, stage, *, errors=(), results=(), media=None):
	results, findings = list(results), list(log.get("findings", []))
	media = [media_manifest.public_result(row) for row in media] if media is not None else None

	def count(value):
		return sum(row["status"] == value for row in results)

	return {
		"ok": status in {"Passed", "Applied"},
		"mode": log["mode"],
		"status": status,
		"stage": stage,
		"changeset": log["changeset"],
		"revision": log["revision"],
		"receipt": None,
		"errors": list(errors),
		"findings": findings,
		"conflicts": log.get("conflicts", {}),
		"results": results,
		"media": media,
		"where": log.get("where", {}),
		"summary": {
			**(media_manifest.summary(media) if media is not None else {}),
			"ops": len(log.get("expanded") or log.get("ops", [])),
			"created": count("created") if status == "Applied" else 0,
			"updated": count("updated") if status == "Applied" else 0,
			"deactivated": count("deactivated") if status == "Applied" else 0,
			"renamed": count("renamed") if status == "Applied" else 0,
			"checked": count("checked"),
			"unchanged": count("unchanged"),
			"errors": len(errors)
			+ sum(row["level"] == "error" for row in findings)
			+ count("error")
			+ count("conflict")
			+ sum(row["status"] == "error" for row in media or []),
			"skipped": count("skipped"),
			"warnings": sum(row["level"] == "warning" for row in findings)
			+ sum(len(row["warnings"]) for row in results),
			"duration_ms": 0,
		},
	}


def _digest(operations):
	text = json.dumps(operations, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
	return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _record(doc, log, response):
	"""Write the receipt (Dry Run, Apply) and the changeset's last result, then commit them."""
	summary, receipt = response["summary"], None
	if log["mode"] != "Validate":
		receipt = frappe.get_doc(
			{
				"doctype": AUDIT,
				"mode": log["mode"],
				"user": frappe.session.user,
				"status": response["status"],
				"product_type": "",
				"series_name": (doc.title or doc.name)[:140],
				"catalog_hash": _digest(log["ops"]),
				"changeset": doc.name,
				"catalog_json": json.dumps(
					{"version": ops.VERSION, "ops": log["ops"]}, indent=1, default=str
				),
				"results_json": json.dumps(
					{
						"where": response.get("where"),
						"findings": response["findings"],
						"conflicts": response["conflicts"],
						"results": response["results"],
						"media": response.get("media"),
					},
					indent=1,
					default=str,
				),
				"before_json": json.dumps(log["before"], indent=1, default=str) if log["before"] else None,
				"error_detail": log.get("error_detail"),
				"record_count": summary["ops"],
				"created_count": summary["created"],
				"updated_count": summary["updated"] + summary["renamed"],
				"deactivated_count": summary["deactivated"],
				"error_count": summary["errors"],
				"skipped_count": summary["skipped"],
				"warning_count": summary["warnings"],
				"duration_ms": summary["duration_ms"],
			}
		)
		receipt.insert(ignore_permissions=True)  # Audit only; catalog records never bypass permissions.
		response["receipt"] = receipt.name
	values = {
		"validation_json": json.dumps(
			{
				"revision": log["revision"],
				"mode": log["mode"],
				"status": response["status"],
				"at": str(frappe.utils.now_datetime()),
				"findings": response["findings"],
				"conflicts": response["conflicts"],
				"results": response["results"],
				"media": response.get("media"),
				"errors": response["errors"],
			},
			default=str,
		)
	}
	if receipt:
		values["last_receipt"] = receipt.name
	if response["status"] == "Applied":
		values.update(
			status="Applied", applied_on=frappe.utils.now_datetime(), applied_by=frappe.session.user
		)
		# The recipes and sets this changeset was made with were used (C6, SD6).
		with suppress(Exception):
			usage.stamp(doc.get("usage_json"))
		reverts = doc.get("reverts")
		if isinstance(reverts, str) and reverts:
			frappe.db.set_value(
				CHANGESET,
				reverts,
				{"status": "Reverted", "reverted_by": doc.name, "reverted_on": frappe.utils.now_datetime()},
				update_modified=False,
			)
	elif log.get("job") and doc.status == "Applying":
		values["status"] = "Draft"  # A background apply that didn't apply leaves the changeset editable.
	frappe.db.set_value(CHANGESET, doc.name, values, update_modified=response["status"] == "Applied")
	# the run's record survives dry-run and failed-apply rollbacks.
	frappe.db.commit()  # nosemgrep


# ---------------------------------------------------------------- background runs (R20)


def _job_key(changeset):
	return f"ill_catalog_studio_job:{changeset}"


def job_state(changeset):
	"""The background run of a changeset: {state, mode, done, total, stage, beat, response}, or None."""
	return frappe.cache().get_value(_job_key(changeset))


def _job_set(changeset, replace=False, **values):
	state = {} if replace else dict(job_state(changeset) or {})
	state.update(values, beat=time.time())
	frappe.cache().set_value(_job_key(changeset), state, expires_in_sec=JOB_SECONDS)
	return state


def stale(state):
	"""True when a queued or running job has not reported for STALE_SECONDS (its worker died)."""
	return not state or time.time() - float(state.get("beat") or 0) > STALE_SECONDS


def size(doc):
	"""How many records a run of the changeset touches, counting bulk updates by their preview."""
	try:
		operations = ops.parse(doc.ops_json)
	except ops.ShapeError:
		return 0
	return sum(
		(op.get("expected") if op.get("expected") is not None else BACKGROUND_OVER + 1)
		if op["op"] == "update_where"
		else 1
		for op in operations
	)


def queue(changeset, mode, revision=None):
	"""Start a Dry Run or Apply in the background. Returns a run response with ``queued``."""
	require("catalog")
	if mode not in ("Dry Run", "Apply"):
		frappe.throw(_("Only Dry Run and Apply run in the background"))
	doc = frappe.get_doc(CHANGESET, changeset)
	doc.check_permission("write")
	log = {"mode": mode, "changeset": doc.name, "revision": doc.revision}
	state = job_state(doc.name)
	if doc.status in ("Applied", "Reverted"):
		return _response(
			log, "Refused", "shape", errors=["This changeset was already applied. Start a new one."]
		)
	busy = doc.status == "Applying" or (state and state.get("state") in ("queued", "running"))
	if busy and not stale(state):
		return _response(
			log, "Refused", "shape", errors=["This changeset is already running in the background"]
		)
	if revision not in (None, "") and frappe.utils.cint(revision) != frappe.utils.cint(doc.revision):
		return _response(
			log,
			"Refused",
			"shape",
			errors=["The changeset changed since you opened it. Reload, then run it again."],
		)
	if mode == "Apply":
		frappe.db.set_value(CHANGESET, doc.name, "status", "Applying", update_modified=False)
	state = _job_set(
		doc.name,
		replace=True,
		state="queued",
		mode=mode,
		done=0,
		total=size(doc),
		stage="queued",
		user=frappe.session.user,
		response=None,
	)
	frappe.enqueue(
		"illumenate_lighting.illumenate_lighting.catalog_studio.engine.run_job",
		queue="long",
		timeout=JOB_TIMEOUT,
		enqueue_after_commit=True,
		changeset=doc.name,
		mode=mode,
		revision=doc.revision,
	)
	response = _response(log, "Queued", "queued")
	response.update(ok=True, queued=True, job=state)
	return response


def run_job(changeset, mode, revision=None):
	"""The background job: run() with progress, then the result in the job state."""
	last = [0.0]

	def progress(done, total, stage="execute"):
		now = time.monotonic()
		if done in (0, total) or now - last[0] >= 0.5:
			last[0] = now
			_job_set(changeset, state="running", done=done, total=total, stage=stage)

	_job_set(changeset, state="running", stage="shape")
	response = None
	try:
		response = run(changeset, mode, revision, job=True, progress=progress)
	finally:
		if not response or response.get("status") != "Applied":
			with suppress(Exception):
				if frappe.db.get_value(CHANGESET, changeset, "status") == "Applying":
					frappe.db.set_value(CHANGESET, changeset, "status", "Draft", update_modified=False)
					frappe.db.commit()  # nosemgrep
		_job_set(
			changeset,
			state="done",
			response=response
			or _response(
				{"mode": mode, "changeset": changeset, "revision": revision},
				"Error",
				"shape",
				errors=["The background run stopped unexpectedly. Nothing was saved."],
			),
		)
	return response
