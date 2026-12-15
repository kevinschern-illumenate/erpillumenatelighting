"""Catalog Studio engine and endpoints against the Frappe test double (not Bench tests).

Bench coverage of real saves lives in catalog_studio/test_catalog_studio.py.
"""

import json
import re
import unittest
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test_catalog_builder import catalog_service

from illumenate_lighting.illumenate_lighting.catalog_authoring.schema import build_schema

ROOT = "illumenate_lighting.illumenate_lighting"
ENGINE = ROOT + ".catalog_studio.engine"
API = ROOT + ".catalog_studio.api"
SCHEMA = build_schema()
CHANGESET = "ilL-Catalog-Changeset"
AUDIT = "ilL-Catalog-Import"


class Child:
	def __init__(self, name, **values):
		self.name, self.idx, self.values = name, 0, values

	def set(self, key, value):
		self.values[key] = value

	def as_dict(self):
		return {"name": self.name, **self.values}


class Doc:
	"""A saved record: get/set/as_dict/save, a modified stamp, and optional failures."""

	def __init__(self, doctype, name, values, modified="2026-12-01 10:00:00", fail=None, child_type=None):
		self.doctype, self.name, self.values, self.modified, self.fail = (
			doctype,
			name,
			dict(values),
			modified,
			fail,
		)
		self.meta = SimpleNamespace(get_field=lambda field: SimpleNamespace(options=child_type))
		self.saved = 0

	def get(self, key):
		return self.values.get(key)

	def set(self, key, value):
		if isinstance(value, list):
			value = [item if isinstance(item, Child) else Child(None, **item) for item in value]
		self.values[key] = value

	def as_dict(self):
		values = {
			key: [row.as_dict() for row in value] if isinstance(value, list) else value
			for key, value in self.values.items()
		}
		return {**values, "name": self.name, "modified": self.modified, "owner": "someone"}

	def check_permission(self, ptype):
		return True

	def save(self):
		if self.fail:
			raise ValueError(self.fail)
		self.saved += 1
		self.modified = "2026-12-12 09:00:00"


@contextmanager
def studio(ops, status="Draft", revision=3, site=None, **access):
	with catalog_service(ENGINE, **access) as (engine, frappe):
		state = SimpleNamespace(events=[], inserted=[], receipts=[], site=site or {}, set_values=[])
		changeset = MagicMock(
			name="changeset",
			status=status,
			revision=revision,
			title="Test changeset",
			ops_json=json.dumps({"version": 1, "ops": ops}),
		)
		changeset.name = "CS-2026-00001"
		frappe.local.site = "test.local"
		frappe.local.message_log = []
		frappe.utils.now_datetime = lambda: datetime(2026, 12, 12, 9)
		frappe.utils.strip_html_tags = lambda text: re.sub(r"<[^>]*>", "", text)
		frappe.get_traceback = lambda: "private traceback"
		frappe.db.sql.return_value = [[1]]
		frappe.db.commit.side_effect = lambda: state.events.append("commit")
		frappe.db.rollback.side_effect = lambda **kw: state.events.append(
			"savepoint rollback" if kw else "rollback"
		)
		frappe.db.set_value.side_effect = lambda *args, **kwargs: state.set_values.append((args, kwargs))

		def get_doc(*args, **kwargs):
			if isinstance(args[0], dict):
				data = args[0]
				new = MagicMock()
				new.name = data.get("item_code") or data.get("brand") or data.get("item") or "NEW-1"

				def insert(**kw):
					if data["doctype"] == AUDIT:
						state.receipts.append(data)
						new.name = "CAT-IMP-1"
						return new
					if data.get("fail"):
						raise ValueError(data["fail"])
					state.inserted.append(data)
					state.events.append(f"insert {data['doctype']}")
					return new

				new.insert.side_effect = insert
				return new
			doctype, name = args[0], args[1]
			if doctype == CHANGESET:
				return changeset
			if (doctype, name) not in state.site:
				raise LookupError(f"{doctype} {name} not found")
			return state.site[doctype, name]

		frappe.get_doc.side_effect = get_doc
		with (
			patch.object(engine.meta, "schema", return_value=SCHEMA),
			patch.object(engine, "existence", side_effect=lambda wanted: state.existing),
			patch.object(
				engine,
				"SiteItems",
				return_value=SimpleNamespace(
					template=lambda code: None, attribute=lambda name: None, variants=lambda template: {}
				),
			),
		):
			state.existing = {"Item Group": {"Drivers"}, "UOM": {"Nos"}, "Item": {"DRV-1"}}
			yield engine, frappe, state, changeset


def create(op_id, doctype, values):
	return {"id": op_id, "op": "create", "doctype": doctype, "values": values}


def update(op_id, doctype, name, changes, base, modified="2026-12-01 10:00:00"):
	return {
		"id": op_id,
		"op": "update",
		"doctype": doctype,
		"name": name,
		"base_modified": modified,
		"set": changes,
		"base": base,
	}


ITEM = {"item_code": "DRV-60", "item_group": "Drivers", "stock_uom": "Nos"}
SPEC = {"item": "DRV-60", "outputs_count": 1, "max_wattage": 60}


def driver_site(**kwargs):
	return {
		("ilL-Spec-Driver", "DRV-1"): Doc(
			"ilL-Spec-Driver", "DRV-1", {"item": "DRV-1", "max_wattage": 60}, **kwargs
		)
	}


class EngineGuards(unittest.TestCase):
	def test_unauthorized_users_cannot_run(self):
		with studio([create("a", "Brand", {"brand": "X"})], roles=["Dealer"]) as (engine, frappe, state, _):
			with self.assertRaises(PermissionError):
				engine.run("CS-2026-00001", "Apply")
			frappe.get_doc.assert_not_called()
			self.assertEqual(state.events, [])

	def test_applied_stale_empty_and_malformed_changesets_are_refused(self):
		cases = [
			({"status": "Applied"}, "already applied"),
			({"revision": 4}, "changed since you opened it"),
			({"ops": []}, "has no changes yet"),
			({"ops": [{"id": "x", "op": "drop"}]}, "op must be one of"),
		]
		for overrides, expected in cases:
			ops = overrides.pop("ops", [create("a", "Brand", {"brand": "X"})])
			with self.subTest(expected=expected), studio(ops, **overrides) as (engine, frappe, state, _):
				result = engine.run("CS-2026-00001", "Apply", revision=3)
				self.assertEqual(result["status"], "Refused")
				self.assertIn(expected, " ".join(result["errors"]))
				self.assertEqual(state.inserted, [])
				frappe.db.sql.assert_not_called()  # No lock taken.

	def test_validation_findings_stop_before_any_save_or_lock(self):
		with studio([create("spec", "ilL-Spec-Driver", {"item": "DRV-60"})]) as (engine, frappe, state, _):
			result = engine.run("CS-2026-00001", "Apply")
			self.assertEqual((result["status"], result["stage"]), ("Failed", "validate"))
			fields = {f["field"] for f in result["findings"] if f["level"] == "error"}
			self.assertIn("max_wattage", fields)
			self.assertEqual(state.inserted, [])
			frappe.db.sql.assert_not_called()
			self.assertEqual(state.receipts[0]["status"], "Failed")

	def test_missing_write_permission_is_reported_before_saves(self):
		with studio(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"max_wattage": 75}, {"max_wattage": 60})],
			site=driver_site(),
		) as (engine, frappe, state, _):
			frappe.has_permission = MagicMock(return_value=False)
			result = engine.run("CS-2026-00001", "Dry Run")
			self.assertEqual((result["status"], result["stage"]), ("Failed", "permissions"))
			self.assertEqual(result["errors"], ["You cannot change ilL-Spec-Driver DRV-1"])
			self.assertEqual(state.site["ilL-Spec-Driver", "DRV-1"].saved, 0)


MEDIA_ROWS = ({"product_slug": "ca01", "role": "featured", "file_url_or_zip_path": "/files/a.jpg"},)


class EngineMedia(unittest.TestCase):
	def media_run(self, mode, planned_status="ok", apply_error=None, ops=None):
		with studio(ops or []) as (engine, _frappe, state, changeset):
			changeset.get = lambda key: (
				json.dumps({"rows": list(MEDIA_ROWS)}) if key == "media_json" else None
			)
			planned = [{"row": 1, "status": planned_status, "message": "", "_actions": [1]}]
			calls = []

			def apply(rows, new_files):
				calls.append(rows)
				new_files.append("/tmp/new.jpg")
				if apply_error:
					raise ValueError(apply_error)

			with (
				patch.object(engine.media_manifest, "parse_manifest", side_effect=lambda rows: rows),
				patch.object(engine.media_manifest, "plan", return_value=planned),
				patch.object(engine.media_manifest, "apply", side_effect=apply),
				patch.object(engine.media_manifest, "remove_new_files") as removed,
				patch.object(engine.media, "staged", return_value={}),
			):
				result = engine.run("CS-2026-00001", mode)
			return result, state, calls, removed

	def test_a_media_only_changeset_checks_then_attaches_on_apply(self):
		result, state, calls, _removed = self.media_run("Validate")
		self.assertEqual((result["status"], result["stage"]), ("Passed", "media"))
		self.assertEqual(result["media"], [{"row": 1, "status": "ok", "message": ""}])
		self.assertEqual(calls, [])
		result, state, calls, _removed = self.media_run("Apply")
		self.assertEqual(result["status"], "Applied", result)
		self.assertEqual(len(calls), 1)
		self.assertIn("commit", state.events)

	def test_a_media_error_or_attach_failure_rolls_everything_back(self):
		result, state, calls, _removed = self.media_run(
			"Apply", planned_status="error", ops=[create("item", "Item", ITEM)]
		)
		self.assertEqual(result["status"], "Rolled Back")
		self.assertEqual(calls, [])
		self.assertIn("rollback", state.events)
		result, state, calls, removed = self.media_run("Apply", apply_error="disk full")
		self.assertEqual(result["status"], "Rolled Back")
		self.assertIn("Attaching media failed", result["errors"][0])
		removed.assert_called_once_with(["/tmp/new.jpg"])

	def test_staged_uploads_are_published_on_apply_only(self):
		values = {**ITEM, "image": "/private/files/drv.png"}
		for mode, published in (("Dry Run", False), ("Apply", True)):
			with (
				self.subTest(mode=mode),
				studio([create("item", "Item", values)]) as (engine, _frappe, state, _),
			):
				with (
					patch.object(engine.media, "staged", return_value={"/private/files/drv.png": "F1"}),
					patch.object(
						engine.media,
						"publish",
						return_value={"/private/files/drv.png": ("/files/drv.png", "F2")},
					) as publish,
					patch.object(engine.media, "attach_published") as attach,
				):
					result = engine.run("CS-2026-00001", mode)
				self.assertTrue(result["ok"], result)
				self.assertEqual(
					state.inserted[0]["image"], "/files/drv.png" if published else "/private/files/drv.png"
				)
				self.assertEqual(publish.called, published)
				self.assertEqual(attach.called, published)


class EngineRuns(unittest.TestCase):
	def test_standalone_spec_and_item_apply_in_order_and_commit_before_the_receipt(self):
		ops = [create("spec", "ilL-Spec-Driver", SPEC), create("item", "Item", ITEM)]
		with studio(ops) as (engine, frappe, state, _):
			result = engine.run("CS-2026-00001", "Apply", revision=3)
			self.assertTrue(result["ok"], result)
			self.assertEqual(result["status"], "Applied")
			self.assertEqual(state.events, ["insert Item", "insert ilL-Spec-Driver", "commit", "commit"])
			self.assertEqual(result["summary"]["created"], 2)
			self.assertEqual(state.receipts[0]["mode"], "Apply")
			self.assertEqual(state.receipts[0]["changeset"], "CS-2026-00001")
			args, kwargs = state.set_values[-1]
			self.assertEqual(args[2]["status"], "Applied")
			self.assertEqual(args[2]["last_receipt"], "CAT-IMP-1")
			self.assertTrue(kwargs["update_modified"])
			self.assertEqual(frappe.db.sql.call_args_list[-1].args[0], "select release_lock(%s)")

	def test_an_apply_stamps_the_recipes_and_sets_it_used(self):
		ops = [create("spec", "ilL-Spec-Driver", SPEC), create("item", "Item", ITEM)]
		with studio(ops) as (engine, _frappe, _state, changeset):
			changeset.get = lambda field: '{"recipes": {"RCP-1": 1}}' if field == "usage_json" else None
			with patch.object(engine.usage, "stamp") as stamp:
				engine.run("CS-2026-00001", "Dry Run", revision=3)
				stamp.assert_not_called()
				self.assertEqual(engine.run("CS-2026-00001", "Apply", revision=3)["status"], "Applied")
			stamp.assert_called_once_with('{"recipes": {"RCP-1": 1}}')

	def test_dry_run_rolls_back_and_writes_a_receipt_validate_writes_none(self):
		for mode, receipts in (("Dry Run", 1), ("Validate", 0)):
			with (
				self.subTest(mode=mode),
				studio([create("item", "Item", ITEM)]) as (engine, frappe, state, _),
			):
				result = engine.run("CS-2026-00001", mode)
				self.assertEqual(result["status"], "Passed")
				self.assertEqual(result["results"][0]["status"], "checked")
				self.assertEqual(state.events, ["insert Item", "rollback", "commit"])
				self.assertEqual(len(state.receipts), receipts)
				frappe.db.sql.assert_not_called()  # Only Apply takes the lock.
				stored = json.loads(state.set_values[-1][0][2]["validation_json"])
				self.assertEqual((stored["mode"], stored["revision"]), (mode, 3))

	def test_update_saves_changed_fields_and_records_before_images(self):
		site = driver_site()
		with studio(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"max_wattage": 75}, {"max_wattage": 60})], site=site
		) as (engine, frappe, state, _):
			result = engine.run("CS-2026-00001", "Apply")
			doc = site["ilL-Spec-Driver", "DRV-1"]
			self.assertEqual(result["status"], "Applied", result)
			self.assertEqual((doc.saved, doc.get("max_wattage")), (1, 75))
			before = json.loads(state.receipts[0]["before_json"])[0]
			self.assertEqual(before["values"], {"max_wattage": 60})
			self.assertEqual(before["modified_before"], "2026-12-01 10:00:00")
			self.assertEqual(before["modified_after"], "2026-12-12 09:00:00")
			self.assertEqual(result["summary"]["updated"], 1)
			self.assertIn(
				("ilL-Spec-Driver", "DRV-1"),
				{c.args[:2] for c in frappe.get_doc.call_args_list if len(c.args) > 1},
			)
			self.assertTrue(any(c.kwargs.get("for_update") for c in frappe.get_doc.call_args_list))

	def test_a_change_made_elsewhere_to_another_field_merges(self):
		site = driver_site(modified="2026-12-05 08:00:00")
		site["ilL-Spec-Driver", "DRV-1"].values["outputs_count"] = 2
		with studio(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"max_wattage": 75}, {"max_wattage": 60})], site=site
		) as (engine, _frappe, _state, _):
			result = engine.run("CS-2026-00001", "Apply")
			self.assertEqual(result["status"], "Applied")
			self.assertEqual(site["ilL-Spec-Driver", "DRV-1"].values["outputs_count"], 2)

	def test_the_same_field_changed_elsewhere_is_a_conflict(self):
		site = driver_site(modified="2026-12-05 08:00:00")
		site["ilL-Spec-Driver", "DRV-1"].values["max_wattage"] = 90
		with studio(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"max_wattage": 75}, {"max_wattage": 60})], site=site
		) as (engine, _frappe, _state, _):
			result = engine.run("CS-2026-00001", "Apply")
			self.assertEqual((result["status"], result["stage"]), ("Failed", "validate"))
			self.assertEqual(result["conflicts"]["u"]["max_wattage"], {"base": 60, "theirs": 90, "mine": 75})
			self.assertEqual(site["ilL-Spec-Driver", "DRV-1"].saved, 0)

	def test_failure_skips_dependants_and_rolls_back_the_apply(self):
		ops = [
			create("item", "Item", {**ITEM, "fail": "Item rejected"}),
			create("spec", "ilL-Spec-Driver", SPEC),
		]
		with studio(ops) as (engine, _frappe, state, _):
			with patch.object(
				engine.ops, "validate", return_value=([], ["item", "spec"])
			):  # Let the bad record reach the save.
				result = engine.run("CS-2026-00001", "Apply")
			statuses = {row["id"]: (row["status"], row["message"]) for row in result["results"]}
			self.assertEqual(statuses["item"], ("error", "Item rejected"))
			self.assertEqual(statuses["spec"], ("skipped", "Depends on Item DRV-60, which failed"))
			self.assertEqual(result["status"], "Rolled Back")
			self.assertIn("savepoint rollback", state.events)
			self.assertEqual(state.events[-2:], ["rollback", "commit"])

	def test_deactivate_sets_the_active_field(self):
		site = {("Item", "OLD"): Doc("Item", "OLD", {"item_code": "OLD", "disabled": 0})}
		with studio([{"id": "d", "op": "deactivate", "doctype": "Item", "name": "OLD"}], site=site) as (
			engine,
			_frappe,
			_state,
			_,
		):
			result = engine.run("CS-2026-00001", "Apply")
			self.assertEqual(result["results"][0]["status"], "deactivated")
			self.assertEqual(site["Item", "OLD"].values["disabled"], 1)

	def test_child_rows_update_in_place_add_and_renumber(self):
		with studio([]) as (engine, _frappe, _state, _):
			first, second = (
				Child("r1", attribute="CCT", attribute_value="2700"),
				Child("r2", attribute="Finish"),
			)
			doc = Doc("Item", "V", {"attributes": [first, second]}, child_type="Item Variant Attribute")
			engine._set_rows(
				doc,
				"attributes",
				[{"name": "r2", "attribute": "Finish", "attribute_value": "Black"}, {"attribute": "Lens"}],
				SCHEMA,
			)
			rows = doc.values["attributes"]
			self.assertIs(rows[0], second)
			self.assertEqual(second.values, {"attribute": "Finish", "attribute_value": "Black"})
			self.assertEqual([(row.name, row.idx) for row in rows], [("r2", 1), (None, 2)])

	def test_unexpected_failure_rolls_back_and_keeps_the_traceback_private(self):
		with studio([create("item", "Item", ITEM)]) as (engine, _frappe, state, _):
			with patch.object(engine, "_load", side_effect=RuntimeError("boom")):
				result = engine.run("CS-2026-00001", "Dry Run")
			self.assertEqual(result["status"], "Error")
			self.assertNotIn("traceback", json.dumps(result))
			self.assertEqual(state.receipts[0]["error_detail"], "private traceback")


@contextmanager
def api(**access):
	with catalog_service(API, **access) as (service, frappe):
		with patch.object(service.meta, "authorable_doctypes", return_value=["Item", "ilL-Spec-Driver"]):
			yield service, frappe


class Endpoints(unittest.TestCase):
	def test_every_endpoint_requires_catalog_access(self):
		calls = [
			("doctypes", ()),
			("schema", ()),
			("search", ("Item",)),
			("omnisearch", ("DRV",)),
			("load", ("Item", '["X"]')),
			("changesets", ()),
			("changeset", ("CS-1",)),
			("create_changeset", ()),
			("save_changeset", ("CS-1", 1)),
			("discard_changeset", ("CS-1",)),
			("history", ()),
			("references", ("Item", "X")),
			("related", ("Item", '["X"]')),
			("retire_impact", ()),
			("recipe_list", ()),
			("recipe", ("RCP-1",)),
			("recipe_run", ("RCP-1",)),
			("save_recipe", ("R",)),
			("delete_recipe", ("RCP-1",)),
			("family", ("ilL-Fixture-Template", "CA01")),
			("clone_plan", ("ilL-Fixture-Template", "CA01")),
			("upload", ("CS-1",)),
			("files", ("spec",)),
			("impact", ("CS-1",)),
			("follow_up", ("calculations", "ilL-Fixture-Template", '["T"]')),
		]
		with api(roles=["Dealer"]) as (service, frappe):
			for method, args in calls:
				with self.subTest(method=method), self.assertRaises(PermissionError):
					getattr(service, method)(*args)
			frappe.get_doc.assert_not_called()
			frappe.get_list = MagicMock()
			self.assertEqual(service.run.whitelist_options, {"methods": ["POST"]})
			self.assertEqual(service.search.whitelist_options, {"methods": ["GET"]})

	def test_search_is_paged_permission_aware_and_rejects_other_doctypes(self):
		with api() as (service, frappe):
			doc_meta = MagicMock(title_field="item_name", search_fields="item_group, secret", fields=[])
			doc_meta.has_field.side_effect = lambda name: name != "nope"
			doc_meta.get_permitted_fieldnames.return_value = ["item_name", "item_group"]
			frappe.get_meta = MagicMock(return_value=doc_meta)
			frappe.get_list = MagicMock(return_value=[{"name": f"I{n}"} for n in range(6)])
			result = service.search("Item", "dr", page=1, page_length=5)
			self.assertEqual((len(result["rows"]), result["more"]), (5, True))
			kwargs = frappe.get_list.call_args.kwargs
			self.assertEqual(kwargs["fields"], ["name", "modified", "item_name", "item_group"])
			self.assertEqual((kwargs["limit_start"], kwargs["limit_page_length"]), (5, 6))
			self.assertIn(["Item", "name", "like", "%dr%"], kwargs["or_filters"])
			with self.assertRaises(ValueError):
				service.search("User")

	def test_load_returns_modified_and_reports_unreadable_records(self):
		with api() as (service, frappe):
			readable = Doc("ilL-Spec-Driver", "DRV-1", {"item": "DRV-1", "max_wattage": 60})
			readable.apply_fieldlevel_read_permissions = MagicMock()

			def get_doc(doctype, name):
				if name == "SECRET":
					raise PermissionError("No read access")
				return readable

			frappe.get_doc.side_effect = get_doc
			with patch.object(service.meta, "schema", return_value=SCHEMA):
				result = service.load("ilL-Spec-Driver", json.dumps(["DRV-1", "SECRET"]))
			self.assertEqual(
				result["records"],
				[
					{
						"name": "DRV-1",
						"modified": "2026-12-01 10:00:00",
						"record": {"item": "DRV-1", "max_wattage": 60},
					},
					{"name": "SECRET", "error": "No read access"},
				],
			)
			readable.apply_fieldlevel_read_permissions.assert_called_once()
			with self.assertRaisesRegex(ValueError, "Open up to 200"):
				service.load("ilL-Spec-Driver", json.dumps([f"N{n}" for n in range(201)]))

	def test_save_refuses_stale_revisions_and_applied_changesets(self):
		with api() as (service, frappe):
			doc = MagicMock(status="Draft", revision=4, modified_by="other@example.com")
			frappe.get_doc.return_value = doc
			self.assertEqual(
				service.save_changeset("CS-1", 3, ops="[]"),
				{"ok": False, "stale": True, "revision": 4, "modified_by": "other@example.com"},
			)
			doc.save.assert_not_called()
			self.assertTrue(frappe.get_doc.call_args.kwargs["for_update"])
			result = service.save_changeset(
				"CS-1", 4, ops=[create("a", "Brand", {"brand": "X"})], title="Brands"
			)
			self.assertTrue(result["ok"])
			self.assertEqual(doc.revision, 5)
			self.assertEqual(json.loads(doc.ops_json)["ops"][0]["id"], "a")
			doc.status = "Applied"
			with self.assertRaisesRegex(ValueError, "was applied"):
				service.save_changeset("CS-1", 5, ops="[]")

	def test_save_refuses_malformed_operations(self):
		with api() as (service, frappe):
			frappe.get_doc.return_value = MagicMock(status="Draft", revision=1)
			with self.assertRaisesRegex(ValueError, "op must be one of"):
				service.save_changeset("CS-1", 1, ops=[{"id": "a", "op": "drop", "doctype": "Item"}])
			frappe.get_doc.return_value.save.assert_not_called()

	def test_history_only_lists_studio_receipts_and_own_runs_for_publishers(self):
		with api() as (service, frappe):
			frappe.get_all.return_value = []
			service.history(500)
			kwargs = frappe.get_all.call_args.kwargs
			self.assertEqual(kwargs["filters"], {"changeset": ["is", "set"], "user": "publisher@example.com"})
			self.assertEqual(kwargs["limit_page_length"], 100)


def field(fieldname, fieldtype, options=None, label=None):
	return SimpleNamespace(fieldname=fieldname, fieldtype=fieldtype, options=options, label=label)


USED_BY_METAS = {
	"ilL-Spec-Driver": [field("item", "Link", "Item", "Driver Item"), field("notes", "Data")],
	"Item": [
		field("variant_of", "Link", "Item", "Variant Of"),
		field("uoms", "Table", "UOM Conversion Detail", "UOMs"),
	],
	"UOM Conversion Detail": [field("uom", "Link", "UOM", "UOM")],
	"ilL-Fixture-Template": [field("allowed", "Table", "ilL-Child-Allowed", "Allowed Drivers")],
	"ilL-Child-Allowed": [field("driver", "Link", "Item", "Driver")],
}


class UsedBy(unittest.TestCase):
	def get_meta(self, doctype):
		return SimpleNamespace(fields=USED_BY_METAS.get(doctype, []))

	def test_link_sources_finds_fields_and_child_table_fields(self):
		from illumenate_lighting.illumenate_lighting.catalog_studio import meta

		self.assertEqual(
			meta.link_sources("Item", ["ilL-Spec-Driver", "Item", "ilL-Fixture-Template"], self.get_meta),
			[
				("ilL-Spec-Driver", None, "item", "Driver Item"),
				("Item", None, "variant_of", "Variant Of"),
				("ilL-Fixture-Template", "ilL-Child-Allowed", "driver", "Allowed Drivers / Driver"),
			],
		)
		self.assertEqual(
			meta.link_sources("UOM", ["Item"], self.get_meta),
			[("Item", "UOM Conversion Detail", "uom", "UOMs / UOM")],
		)

	def test_references_counts_readable_links_and_skips_the_record_itself(self):
		authorable = ["ilL-Spec-Driver", "Item", "ilL-Fixture-Template", "ilL-Secret"]
		with (
			api() as (service, frappe),
			patch.object(service.meta, "authorable_doctypes", return_value=authorable),
		):
			frappe.get_meta = MagicMock(side_effect=self.get_meta)
			frappe.has_permission = MagicMock(
				side_effect=lambda doctype, ptype="read", **kw: doctype != "ilL-Secret"
			)
			answers = {
				"ilL-Spec-Driver": ["PS-60"],
				"Item": ["PS-60", "PS-60-BK", "PS-60-WH"],
				"ilL-Fixture-Template": [f"T{n:02}" for n in range(51)],
			}
			frappe.get_list = MagicMock(side_effect=lambda doctype, **kw: answers[doctype])
			rows = service.references("Item", "PS-60", limit=2)
			self.assertEqual(
				rows,
				[
					{
						"doctype": "ilL-Fixture-Template",
						"field": "driver",
						"label": "Allowed Drivers / Driver",
						"count": 50,
						"more": True,
						"names": ["T00", "T01"],
					},
					{
						"doctype": "Item",
						"field": "variant_of",
						"label": "Variant Of",
						"count": 2,
						"more": False,
						"names": ["PS-60-BK", "PS-60-WH"],
					},
					{
						"doctype": "ilL-Spec-Driver",
						"field": "item",
						"label": "Driver Item",
						"count": 1,
						"more": False,
						"names": ["PS-60"],
					},
				],
			)
			filters = {call.args[0]: call.kwargs["filters"] for call in frappe.get_list.call_args_list}
			self.assertEqual(filters["ilL-Fixture-Template"], [["ilL-Child-Allowed", "driver", "=", "PS-60"]])
			self.assertEqual(filters["Item"], [["variant_of", "=", "PS-60"]])
			self.assertNotIn("ilL-Secret", filters)
			with self.assertRaises(ValueError):
				service.references("User", "x")
			with self.assertRaises(ValueError):
				service.references("Item", "")

	def test_related_finds_links_and_dynamic_links_to_several_records(self):
		metas = dict(USED_BY_METAS)
		metas["ilL-Rel"] = [
			field("template_type", "Select", "ilL-Fixture-Template\nItem", "Template Type"),
			field("fixture_template", "Dynamic Link", "template_type", "Fixture Template"),
		]
		authorable = ["ilL-Spec-Driver", "Item", "ilL-Fixture-Template", "ilL-Rel"]
		with (
			api() as (service, frappe),
			patch.object(service.meta, "authorable_doctypes", return_value=authorable),
		):
			frappe.get_meta = MagicMock(
				side_effect=lambda doctype: SimpleNamespace(fields=metas.get(doctype, []))
			)
			frappe.has_permission = MagicMock(return_value=True)
			answers = {
				"ilL-Spec-Driver": ["PS-60", "PS-100"],
				"Item": ["PS-60", "PS-60-BK"],
				"ilL-Fixture-Template": [],
				"ilL-Rel": [f"R{n:03}" for n in range(501)],
			}
			frappe.get_list = MagicMock(side_effect=lambda doctype, **kw: answers[doctype])
			rows = service.related("Item", '["PS-60", "PS-100", "PS-60"]')
			self.assertEqual(
				[(row["doctype"], row["count"], row["more"]) for row in rows],
				[("ilL-Rel", 500, True), ("ilL-Spec-Driver", 2, False), ("Item", 1, False)],
			)
			self.assertEqual(rows[2]["names"], ["PS-60-BK"], "the records asked about are left out")
			filters = {call.args[0]: call.kwargs["filters"] for call in frappe.get_list.call_args_list}
			self.assertEqual(
				filters["ilL-Fixture-Template"], [["ilL-Child-Allowed", "driver", "in", ["PS-60", "PS-100"]]]
			)
			self.assertEqual(
				filters["ilL-Rel"],
				[["fixture_template", "in", ["PS-60", "PS-100"]], ["template_type", "=", "Item"]],
			)
			self.assertEqual(service.related("Item", "[]"), [])
			with self.assertRaises(ValueError):
				service.related("Item", '[""]')
			with self.assertRaises(ValueError):
				service.related("User", '["x"]')

	def test_retire_impact_finds_items_by_code_and_counts_what_uses_them(self):
		with api() as (service, frappe):
			frappe.db.exists = MagicMock(return_value=True)
			frappe.has_permission = MagicMock(
				side_effect=lambda doctype, ptype="read", **kw: doctype != "Sales Order"
			)
			answers = {
				"Item": ["CH-RA01-BK", "CH-RA01-WH"],
				"Quotation": ["QTN-2", "QTN-1"],
				"ilL-Configured-Fixture": [],
			}
			frappe.get_list = MagicMock(side_effect=lambda doctype, **kw: answers[doctype])
			result = service.retire_impact('["ILL-RA01-SW"]', "RA01-", '["EC-RA01"]')
			self.assertEqual(result["items"], ["EC-RA01", "CH-RA01-BK", "CH-RA01-WH"])
			self.assertFalse(result["more_items"])
			self.assertEqual(
				result["uses"],
				[{"doctype": "Quotation", "count": 2, "more": False, "names": ["QTN-2", "QTN-1"]}],
			)
			filters = {call.args[0]: call.kwargs["filters"] for call in frappe.get_list.call_args_list}
			self.assertEqual(filters["Item"], [["item_code", "like", "%RA01-%"], ["disabled", "=", 0]])
			self.assertEqual(
				filters["Quotation"],
				[["Quotation Item", "item_code", "in", result["items"]], ["docstatus", "<", 2]],
			)
			self.assertNotIn("Sales Order", filters, "a DocType the user can't read is left out")
			self.assertEqual(filters["ilL-Configured-Fixture"], [["fixture_template", "in", ["ILL-RA01-SW"]]])
			for pattern in ("RA", "RA%01", "R_01"):
				with self.assertRaises(ValueError):
					service.retire_impact("[]", pattern)

	def test_follow_up_runs_each_template_alone_and_reports_failures(self):
		with api() as (service, frappe):
			frappe.db.exists = MagicMock(side_effect=lambda doctype, name: name != "GONE")
			frappe.has_permission = MagicMock(side_effect=lambda doctype, ptype, doc=None: doc != "LOCKED")
			frappe.db.savepoint = MagicMock()
			frappe.db.rollback = MagicMock()
			ran = []

			def run(action, doctype, name):
				if name == "BAD":
					raise RuntimeError("no series")
				ran.append((action, doctype, name))

			with patch.object(service, "_run_follow_up", side_effect=run):
				result = service.follow_up(
					"calculations", "ilL-Tape-Neon-Template", '["T1", "GONE", "LOCKED", "BAD", "T1", ""]'
				)
			self.assertEqual(result["done"], ["T1"])
			self.assertEqual(
				result["failed"],
				[
					{"name": "GONE", "error": "not found"},
					{"name": "LOCKED", "error": "you can't edit it"},
					{"name": "BAD", "error": "no series"},
				],
			)
			self.assertEqual(ran, [("calculations", "ilL-Tape-Neon-Template", "T1")])
			frappe.db.rollback.assert_called_once_with(save_point="catalog_follow_up")
			self.assertEqual(service.follow_up.whitelist_options, {"methods": ["POST"]})
			for args in (
				("rebuild", "ilL-Fixture-Template", "[]"),
				("part_numbers", "ilL-Tape-Neon-Template", "[]"),
				("calculations", "ilL-Fixture-Template", "[1]"),
				("calculations", "ilL-Fixture-Template", json.dumps([f"T{n}" for n in range(51)])),
			):
				with self.subTest(args=args), self.assertRaises(ValueError):
					service.follow_up(*args)

	def test_files_lists_public_files_once_per_url(self):
		with api() as (service, frappe):
			frappe.utils.cint = lambda value: int(value or 0)
			frappe.get_all = MagicMock(
				return_value=[
					MagicMock(
						file_name="RA01_LIT.png", file_url="/files/RA01_LIT.png", file_size=10, modified="b"
					),
					MagicMock(
						file_name="RA01_LIT.png", file_url="/files/RA01_LIT.png", file_size=10, modified="a"
					),
					MagicMock(
						file_name="RA01 Spec.pdf", file_url="/files/RA01 Spec.pdf", file_size=5, modified="a"
					),
					MagicMock(file_name="odd", file_url="https://cdn/x.png", file_size=1, modified="a"),
				]
			)
			self.assertEqual(service.files("R"), [], "two characters at least")
			frappe.get_all.assert_not_called()
			rows = service.files("RA01")
			self.assertEqual(
				[row["file_url"] for row in rows], ["/files/RA01_LIT.png", "/files/RA01 Spec.pdf"]
			)
			filters = frappe.get_all.call_args.kwargs["filters"]
			self.assertIn(["is_private", "=", 0], filters)
			self.assertIn(["file_name", "like", "%RA01%"], filters)
			images = service.files("RA01", images=1)
			self.assertEqual([row["file_name"] for row in images], ["RA01_LIT.png"])


if __name__ == "__main__":
	unittest.main()


class RecipesFromFamiliesAndUsage(unittest.TestCase):
	def test_a_family_saves_as_a_records_recipe_of_its_own_records(self):
		from test_catalog_studio_families import AUTHORABLE, family_site
		from test_catalog_studio_families import SCHEMA as FAMILY_SCHEMA

		from illumenate_lighting.illumenate_lighting.catalog_studio import graph

		with (
			api() as (service, _frappe),
			patch.object(service, "_family", return_value=graph.Family(family_site(), AUTHORABLE)),
			patch.object(service.meta, "schema", return_value=FAMILY_SCHEMA),
			patch.object(service.meta, "authorable_doctypes", return_value=AUTHORABLE),
		):
			body = service._family_recipe({"doctype": "ilL-Fixture-Template", "name": "CA01"}, "CA01")
			with self.assertRaisesRegex(ValueError, "not in the name"):
				service._family_recipe({"doctype": "ilL-Fixture-Template", "name": "CA01"}, "ZZ")
		records = body["records"]
		self.assertEqual(records["ilL-Fixture-Template"][0]["template_code"], "CA01")
		self.assertEqual(records["ilL-Webflow-Product"][0]["product_slug"], "cascade-ca01")
		self.assertEqual(sorted(row["item_code"] for row in records["Item"]), ["CH-CA01-WH", "EC-CA01-WH"])
		self.assertEqual(records["ilL-Rel-Driver-Eligibility"][0]["driver_spec"], "DRV-96")
		self.assertNotIn("ilL-Spec-Driver", records, "a shared driver stays a link")
		self.assertEqual(body["external_links"]["ilL-Spec-Driver"], ["DRV-96"])
		self.assertNotIn("ZQX", json.dumps(body).upper())

	def test_saving_a_changed_body_raises_the_version(self):
		with api() as (service, frappe):
			doc = MagicMock(body=json.dumps({"rows": [1]}), version=2)
			frappe.get_doc.return_value = doc
			service.save_recipe("Mine", kind="Set", body={"rows": [1]}, name="RCP-1")
			self.assertEqual(doc.version, 2, "the same body keeps its version")
			service.save_recipe("Mine", kind="Set", body={"rows": [1, 2]}, name="RCP-1")
			self.assertEqual(doc.version, 3)
			fresh = MagicMock()
			frappe.new_doc = MagicMock(return_value=fresh)
			service.save_recipe("New", kind="Set", body={"rows": []})
			self.assertEqual(fresh.version, 1)

	def test_autosaves_keep_what_the_changeset_was_made_with(self):
		with api() as (service, frappe):
			doc = MagicMock(status="Draft", revision=1)
			frappe.get_doc.return_value = doc
			ui = {
				"v": 1,
				"usage": {
					"recipes": {"RCP-1": 2, "": 1},
					"sets": {"RCP-2": "1"},
					"bulk": 3,
					"typed": -4,
					"who": "x",
				},
			}
			service.save_changeset("CS-1", 1, ui=ui)
			self.assertEqual(
				json.loads(doc.usage_json),
				{"bulk": 3, "recipes": {"RCP-1": 2}, "sets": {"RCP-2": 1}, "typed": 0},
			)
			doc.usage_json = "kept"
			service.save_changeset("CS-1", 2, ui={"v": 1})
			self.assertEqual(doc.usage_json, "kept", "an editor state without usage leaves it alone")

	def test_stamp_marks_each_recipe_used(self):
		with api() as (service, frappe), patch.object(service.usage, "frappe", frappe):
			usage = service.usage
			frappe.get_all.return_value = [
				SimpleNamespace(name="RCP-1", use_count=4),
				SimpleNamespace(name="RCP-2", use_count=None),
			]
			when = datetime(2026, 12, 13, 9)
			used = usage.stamp('{"recipes": {"RCP-1": 1}, "sets": {"RCP-2": 2, "RCP-9": 1}}', when)
			self.assertEqual(used, ["RCP-1", "RCP-2"])
			self.assertEqual(
				frappe.get_all.call_args.kwargs["filters"], {"name": ["in", ["RCP-1", "RCP-2", "RCP-9"]]}
			)
			stamped = {call.args[1]: call.args[2] for call in frappe.db.set_value.call_args_list}
			self.assertEqual(
				stamped,
				{"RCP-1": {"last_used": when, "use_count": 5}, "RCP-2": {"last_used": when, "use_count": 1}},
			)
			self.assertEqual(usage.stamp("not json"), [])
			self.assertEqual(usage.stamp(None), [])
