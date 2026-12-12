"""Catalog Studio phase 3: renames, bulk "Set field where…", revert, background runs and sharing.

Pure tests for ops.py and revert.py; the engine and endpoints run against the Frappe test double.
"""

import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test_catalog_studio_engine import (
	CHANGESET,
	SCHEMA,
	Doc,
	api,
	create,
	studio,
	update,
)

from illumenate_lighting.illumenate_lighting.catalog_studio import ops, revert

EXISTING = {"Item Group": {"Drivers"}, "UOM": {"Nos"}}
RENAMABLE = copy.deepcopy(SCHEMA)
RENAMABLE["doctypes"]["Item"]["allow_rename"] = 1


def rename(op_id, doctype, name, new_name):
	return {"id": op_id, "op": "rename", "doctype": doctype, "name": name, "new_name": new_name}


def where(op_id, doctype, filters, changes, expected=None):
	op = {"id": op_id, "op": "update_where", "doctype": doctype, "filters": filters, "set": changes}
	if expected is not None:
		op["expected"] = expected
	return op


def live(record, modified="2026-12-01 10:00:00"):
	return {"record": record, "modified": modified}


class RenameOps(unittest.TestCase):
	def test_shape(self):
		with self.assertRaises(ops.ShapeError) as raised:
			ops.parse(
				[
					rename("a", "Item", "OLD", ""),
					rename("b", "Item", "OLD2", "OLD2"),
					rename("c", "Item", "X", "NEW"),
					rename("d", "Item", "Y", "NEW"),
					rename("e", "Item", "Z", " padded"),
				]
			)
		text = "\n".join(raised.exception.errors)
		self.assertIn("a: new_name is required", text)
		self.assertIn("b: the new name is the same", text)
		self.assertIn("d: NEW is also the new name in c", text)
		self.assertIn("e: the new name can't start or end with a space", text)

	def test_a_rename_can_share_its_record_with_one_edit(self):
		ops.parse([rename("r", "Item", "OLD", "NEW"), update("u", "Item", "OLD", {"item_name": "N"}, {})])
		with self.assertRaisesRegex(ops.ShapeError, "combine them"):
			ops.parse([rename("r", "Item", "OLD", "NEW"), rename("s", "Item", "OLD", "NEWER")])

	def test_validate_needs_rename_rights_and_a_free_name_and_runs_renames_first(self):
		current = {("Item", "OLD"): live({"item_code": "OLD", "item_group": "Drivers", "stock_uom": "Nos"})}
		operations = [
			create("c", "Item", {"item_code": "NEW-2", "item_group": "Drivers", "stock_uom": "Nos"}),
			{"id": "d", "op": "deactivate", "doctype": "Item", "name": "OLD"},
			rename("r", "Item", "OLD", "NEW"),
		]
		findings, order = ops.validate(operations, SCHEMA, current, EXISTING)
		self.assertIn("doesn't allow renaming Item", findings[0]["message"])
		findings, order = ops.validate(operations, RENAMABLE, current, EXISTING)
		self.assertEqual([f for f in findings if f["level"] == "error"], [])
		self.assertEqual(order, ["r", "c", "d"])
		taken = {**EXISTING, "Item": {"NEW"}}
		findings, _ = ops.validate(operations, RENAMABLE, current, taken)
		self.assertIn("Item NEW already exists", findings[0]["message"])
		clash = [*operations[:2], rename("r", "Item", "OLD", "NEW-2")]
		findings, _ = ops.validate(clash, RENAMABLE, current, EXISTING)
		self.assertIn("NEW-2 is also created by c", " ".join(f["message"] for f in findings))
		self.assertEqual(ops.wanted_names(operations[2:], RENAMABLE, current), {"Item": {"NEW"}})

	def test_links_to_the_old_name_are_reported(self):
		current = {("Item", "OLD"): live({"item_code": "OLD", "item_group": "Drivers", "stock_uom": "Nos"})}
		spec = create("s", "ilL-Spec-Driver", {"item": "OLD", "outputs_count": 1, "max_wattage": 60})
		findings, _ = ops.validate(
			[rename("r", "Item", "OLD", "NEW"), spec], RENAMABLE, current, {**EXISTING, "Item": {"OLD"}}
		)
		self.assertIn("renamed to NEW by this changeset", " ".join(f["message"] for f in findings))
		spec["values"]["item"] = "NEW"
		findings, _ = ops.validate(
			[rename("r", "Item", "OLD", "NEW"), spec], RENAMABLE, current, {**EXISTING, "Item": {"OLD"}}
		)
		self.assertEqual([f for f in findings if f["level"] == "error"], [])

	def test_counts_and_titles(self):
		operations = [
			rename("r", "Item", "A", "B"),
			where("w", "Item", [["item_group", "=", "X"]], {"disabled": 1}),
		]
		self.assertEqual(ops.counts(operations)["rename"], 1)
		self.assertEqual(ops.counts(operations)["update_where"], 1)
		self.assertEqual(ops.suggest_title(operations), "Rename Item, Set field on Item")


class BulkOps(unittest.TestCase):
	def test_shape(self):
		bad = [
			where("a", "Item", [], {"disabled": 1}),
			where("b", "Item", [["item_group", "~", "X"]], {"disabled": 1}),
			where("c", "Item", [["item_group", "in", "X"]], {"disabled": 1}),
			where("d", "Item", [["item_group", "=", "X"]], {}),
			where("e", "Item", [["item_group", "=", "X"]], {"uoms": [{"uom": "Nos"}]}),
			where("f", "Item", [["item_group", "is", "maybe"]], {"disabled": 1}),
			where("g", "Item", [["item_group", "=", "X"]], {"disabled": 1}, expected=-1),
		]
		with self.assertRaises(ops.ShapeError) as raised:
			ops.parse(bad)
		self.assertEqual(len(raised.exception.errors), 7, raised.exception.errors)
		ops.parse(
			[
				where(
					"ok",
					"Item",
					[["item_group", "in", ["A", "B"]], ["name", "like", "DRV%"]],
					{"disabled": 1},
				)
			]
		)

	def test_expand_makes_unconditional_updates(self):
		op = where("w", "Item", [["item_group", "=", "Drivers"]], {"disabled": 1})
		expanded = ops.expand(op, ["A", "B"])
		self.assertEqual([row["id"] for row in expanded], ["w:A", "w:B"])
		self.assertEqual(expanded[0]["where"], "w")
		# Values someone else set never make a bulk update conflict.
		self.assertEqual(ops.conflicts(expanded[0], {"disabled": 0}, "2026-12-09"), {})

	def test_record_keys_skip_creates_and_bulk(self):
		operations = [
			create("c", "Brand", {"brand": "X"}),
			update("u", "Item", "A", {"item_name": "x"}, {}),
			rename("r", "Item", "B", "C"),
			where("w", "Item", [["name", "=", "D"]], {"disabled": 1}),
		]
		self.assertEqual(ops.record_keys(operations), {("Item", "A"), ("Item", "B")})


class Revert(unittest.TestCase):
	def test_every_kind_of_change_inverts(self):
		before = [
			{"id": "r", "op": "rename", "doctype": "Item", "name": "NEW", "old_name": "OLD"},
			{"id": "c", "op": "create", "doctype": "Item", "name": "DRV-9", "modified_after": "M1"},
			{"id": "b", "op": "create", "doctype": "Brand", "name": "Acme"},
			{
				"id": "u",
				"op": "update",
				"doctype": "ilL-Spec-Driver",
				"name": "DRV-1",
				"modified_after": "M2",
				"values": {"max_wattage": 60, "notes": None},
				"tables": {},
				"after": {"values": {"max_wattage": 75, "notes": "new"}, "tables": {}},
			},
			{
				"id": "d",
				"op": "deactivate",
				"doctype": "Item",
				"name": "OLD-2",
				"modified_after": "M3",
				"values": {"disabled": 0},
				"tables": {},
			},
		]
		operations, notes = revert.inverse(before, [], SCHEMA)
		self.assertEqual(
			operations,
			[
				{"id": "r1", "op": "rename", "doctype": "Item", "name": "NEW", "new_name": "OLD"},
				{"id": "r2", "op": "deactivate", "doctype": "Item", "name": "DRV-9", "base_modified": "M1"},
				{
					"id": "r3",
					"op": "update",
					"doctype": "ilL-Spec-Driver",
					"name": "DRV-1",
					"set": {"max_wattage": 60, "notes": ""},
					"base": {"max_wattage": 75, "notes": "new"},
					"base_modified": "M2",
				},
				{
					"id": "r4",
					"op": "update",
					"doctype": "Item",
					"name": "OLD-2",
					"set": {"disabled": 0},
					"base": {"disabled": 1},
					"base_modified": "M3",
				},
			],
		)
		self.assertEqual(len(notes), 1)
		self.assertIn("Brand Acme", notes[0])
		ops.parse(operations)  # A revert is an ordinary changeset.

	def test_older_receipts_take_the_written_values_from_the_operation(self):
		before = [
			{
				"id": "u",
				"op": "update",
				"doctype": "Item",
				"name": "A",
				"values": {"item_name": "Old"},
				"tables": {"uoms": [{"name": "row1", "uom": "Nos"}]},
			}
		]
		original = [
			{
				"id": "u",
				"op": "update",
				"doctype": "Item",
				"name": "A",
				"set": {"item_name": "New"},
				"tables": {"uoms": {"rows": [{"uom": "Inch"}]}},
			}
		]
		[op], _ = revert.inverse(before, original, SCHEMA)
		self.assertEqual(op["base"], {"item_name": "New"})
		self.assertEqual(
			op["tables"], {"uoms": {"rows": [{"name": "row1", "uom": "Nos"}], "base": [{"uom": "Inch"}]}}
		)
		self.assertNotIn("base_modified", op)

	def test_a_record_changed_since_conflicts_on_the_fields_both_touched(self):
		[op], _ = revert.inverse(
			[
				{
					"id": "u",
					"op": "update",
					"doctype": "ilL-Spec-Driver",
					"name": "DRV-1",
					"modified_after": "M2",
					"values": {"max_wattage": 60},
					"after": {"values": {"max_wattage": 75}},
				}
			],
			[],
			SCHEMA,
		)
		self.assertEqual(ops.conflicts(op, {"max_wattage": 75}, "M2"), {})
		self.assertEqual(ops.conflicts(op, {"max_wattage": 75, "outputs_count": 3}, "M9"), {})
		self.assertEqual(
			ops.conflicts(op, {"max_wattage": 90}, "M9"),
			{"max_wattage": {"base": 75, "theirs": 90, "mine": 60}},
		)


def item_site(*names, **values):
	return {
		("Item", name): Doc(
			"Item", name, {"item_code": name, "item_group": "Drivers", "stock_uom": "Nos", **values}
		)
		for name in names
	}


class EngineRenames(unittest.TestCase):
	def run_rename(self, roles, extra=()):
		site = item_site("OLD")
		ops_ = [rename("r", "Item", "OLD", "NEW"), *extra]
		with studio(ops_, site=site, roles=roles) as (engine, frappe, state, _):

			def rename_doc(doctype, old, new, **kwargs):
				state.events.append(f"rename {old} {new}")
				site[doctype, new] = site.pop((doctype, old))
				site[doctype, new].name = new
				return new

			frappe.rename_doc = MagicMock(side_effect=rename_doc)
			with patch.object(engine.meta, "schema", return_value=RENAMABLE):
				result = engine.run("CS-2026-00001", "Apply")
			return result, state, site

	def test_only_system_managers_rename(self):
		result, _state, _site = self.run_rename(["ilL Catalog Publisher"])
		self.assertEqual((result["status"], result["stage"]), ("Failed", "permissions"))
		self.assertEqual(result["errors"], ["Only a System Manager can rename existing records"])

	def test_rename_runs_first_and_an_edit_of_the_same_record_follows_it(self):
		edit = update("u", "Item", "OLD", {"item_name": "Renamed"}, {})
		result, state, site = self.run_rename(["System Manager"], [edit])
		self.assertEqual(result["status"], "Applied", result)
		self.assertEqual(state.events[:1], ["rename OLD NEW"])
		self.assertEqual(site["Item", "NEW"].values["item_name"], "Renamed")
		by_id = {row["id"]: row for row in result["results"]}
		self.assertEqual((by_id["r"]["status"], by_id["r"]["name"]), ("renamed", "NEW"))
		self.assertEqual(by_id["u"]["name"], "NEW")
		self.assertEqual(result["summary"]["renamed"], 1)
		before = json.loads(state.receipts[0]["before_json"])
		self.assertEqual(
			before[0], {"id": "r", "op": "rename", "doctype": "Item", "name": "NEW", "old_name": "OLD"}
		)
		self.assertEqual(before[1]["after"], {"values": {"item_name": "Renamed"}, "tables": {}})


class EngineBulk(unittest.TestCase):
	def run_bulk(self, mode, names, explicit=(), expected=None):
		site = item_site(*names, disabled=0)
		bulk = where("w", "Item", [["item_group", "=", "Drivers"]], {"disabled": 1}, expected)
		with studio([bulk, *explicit], site=site) as (engine, frappe, _state, _):
			frappe.get_list = MagicMock(return_value=list(names))
			result = engine.run("CS-2026-00001", mode)
			return result, site, frappe

	def test_apply_changes_every_match_and_reports_them_under_the_bulk_op(self):
		result, site, frappe = self.run_bulk("Apply", ["A", "B", "C"], expected=3)
		self.assertEqual(result["status"], "Applied", result)
		self.assertEqual([site["Item", n].values["disabled"] for n in "ABC"], [1, 1, 1])
		self.assertEqual({row["where"] for row in result["results"]}, {"w"})
		self.assertEqual(result["where"]["w"], {"count": 3, "skipped": 0, "expected": 3, "checked": 3})
		self.assertEqual(result["summary"]["ops"], 3)
		kwargs = frappe.get_list.call_args.kwargs
		self.assertEqual(kwargs["filters"], [["item_group", "=", "Drivers"]])
		self.assertEqual(kwargs["limit_page_length"], ops.MAX_WHERE + 1)

	def test_validate_checks_a_sample_and_explicit_edits_win(self):
		names = [f"I{n:03}" for n in range(40)]
		explicit = [update("u", "Item", "I000", {"item_name": "Mine"}, {})]
		result, _site, _frappe = self.run_bulk("Validate", names, explicit, expected=12)
		messages = [f["message"] for f in result["findings"]]
		self.assertTrue(any("Checked 25 of 39" in m for m in messages), messages)
		self.assertTrue(any("1 matching records are also edited" in m for m in messages), messages)
		self.assertTrue(any("Now matches 40 records (the preview showed 12)" in m for m in messages))
		self.assertEqual(len([row for row in result["results"] if row.get("where")]), 25)
		self.assertEqual(result["status"], "Passed")

	def test_too_many_matches_or_unknown_fields_are_refused(self):
		with patch.object(ops, "MAX_WHERE", 2):
			result, _site, _frappe = self.run_bulk("Validate", ["A", "B", "C"])
		self.assertIn("matches more than 2 records", result["errors"][0])
		with studio([where("w", "Item", [["nope", "=", 1]], {"disabled": 1})]) as (engine, _f, _s, _):
			result = engine.run("CS-2026-00001", "Validate")
		self.assertIn("unknown or table fields nope", result["errors"][0])

	def test_findings_of_many_records_fold_into_one(self):
		from illumenate_lighting.illumenate_lighting.catalog_studio import engine

		expanded = ops.expand(where("w", "Item", [["name", "=", "x"]], {"disabled": 1}), ["A", "B", "C"])
		findings = [ops.finding(op["id"], "Read-only", "disabled", "warning") for op in expanded]
		findings.append(ops.finding("other", "Kept"))
		folded = engine._fold(findings, expanded)
		self.assertEqual(len(folded), 2)
		self.assertEqual(folded[0]["op"], "w")
		self.assertEqual(folded[0]["message"], "Read-only (3 records, such as A, B, C)")
		self.assertEqual(folded[1]["message"], "Kept")


class Cache:
	def __init__(self):
		self.store = {}

	def get_value(self, key):
		return self.store.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = copy.deepcopy(value)


class Background(unittest.TestCase):
	def test_queue_marks_applying_and_enqueues_on_the_long_queue(self):
		with studio([create("a", "Brand", {"brand": "X"})]) as (engine, frappe, state, changeset):
			cache = Cache()
			frappe.cache = lambda: cache
			frappe.enqueue = MagicMock()
			response = engine.queue("CS-2026-00001", "Apply", revision=3)
			self.assertTrue(response["queued"])
			self.assertEqual(response["status"], "Queued")
			self.assertEqual(state.set_values[-1][0][1:], ("CS-2026-00001", "status", "Applying"))
			kwargs = frappe.enqueue.call_args.kwargs
			self.assertEqual(
				(kwargs["queue"], kwargs["mode"], kwargs["changeset"]), ("long", "Apply", "CS-2026-00001")
			)
			self.assertTrue(kwargs["enqueue_after_commit"])
			self.assertEqual(engine.job_state("CS-2026-00001")["state"], "queued")
			changeset.status = "Applying"
			refused = engine.queue("CS-2026-00001", "Apply", revision=3)
			self.assertIn("already running", refused["errors"][0])
			cache.store["ill_catalog_studio_job:CS-2026-00001"]["beat"] = 0  # The worker died.
			self.assertTrue(engine.queue("CS-2026-00001", "Apply", revision=3)["queued"])
			with self.assertRaises(ValueError):
				engine.queue("CS-2026-00001", "Validate")

	def test_the_job_runs_with_progress_and_a_failed_apply_leaves_a_draft(self):
		with studio([create("a", "Brand", {"brand": "X"})]) as (engine, frappe, state, changeset):
			cache = Cache()
			frappe.cache = lambda: cache
			changeset.status = "Applying"
			result = engine.run_job("CS-2026-00001", "Apply", 3)
			self.assertEqual(result["status"], "Applied", result)
			job = engine.job_state("CS-2026-00001")
			self.assertEqual((job["state"], job["response"]["status"]), ("done", "Applied"))
			self.assertEqual(job["total"], 1)
			# Not refused for being Applying: the job is the run that status waits for.
			frappe.db.get_value.side_effect = lambda *args, **kwargs: "Applying"
			with patch.object(engine, "run", side_effect=RuntimeError("worker killed")):
				with self.assertRaises(RuntimeError):
					engine.run_job("CS-2026-00001", "Apply", 3)
			self.assertEqual(state.set_values[-1][0][1:], ("CS-2026-00001", "status", "Draft"))
			self.assertIn("stopped unexpectedly", engine.job_state("CS-2026-00001")["response"]["errors"][0])

	def test_a_run_in_the_request_is_capped_and_refused_while_applying(self):
		with studio([create(f"b{n}", "Brand", {"brand": f"B{n}"}) for n in range(3)]) as (engine, _f, _s, cs):
			with patch.object(ops, "MAX_OPS", 2):
				result = engine.run("CS-2026-00001", "Validate")
			self.assertIn("too many to check as you type", result["errors"][0])
			cs.status = "Applying"
			result = engine.run("CS-2026-00001", "Validate")
			self.assertIn("being applied in the background", result["errors"][0])
			# A refused run while Applying never resets the status.
			self.assertNotIn("status", state_values(_s))

	def test_applying_a_revert_marks_the_original_reverted(self):
		with studio([create("a", "Brand", {"brand": "X"})]) as (engine, _frappe, state, changeset):
			changeset.get = lambda key: "CS-2026-00000" if key == "reverts" else None
			result = engine.run("CS-2026-00001", "Apply")
			self.assertEqual(result["status"], "Applied")
			marked = [args for args, _ in state.set_values if args[1] == "CS-2026-00000"]
			self.assertEqual(marked[0][2]["status"], "Reverted")
			self.assertEqual(marked[0][2]["reverted_by"], "CS-2026-00001")


def state_values(state):
	return state.set_values[-1][0][2] if state.set_values else {}


class Endpoints(unittest.TestCase):
	def test_new_endpoints_require_catalog_access(self):
		calls = [
			("run_status", ("CS-1",)),
			("revert", ("CS-1",)),
			("where_preview", ("Item",)),
			("sharing", ("CS-1",)),
			("share", ("CS-1", "u@example.com")),
			("unshare", ("CS-1", "u@example.com")),
			("comments", ("CS-1",)),
			("comment", ("CS-1", "hi")),
			("overlaps", ("CS-1",)),
			("run", ("CS-1", "Apply")),
		]
		with api(roles=["Dealer"]) as (service, frappe):
			for method, args in calls:
				with self.subTest(method=method), self.assertRaises(PermissionError):
					getattr(service, method)(*args)
			frappe.get_doc.assert_not_called()

	def test_large_or_requested_runs_go_to_the_background(self):
		small = json.dumps({"ops": [create("a", "Brand", {"brand": "X"})]})
		bulk = json.dumps({"ops": [where("w", "Item", [["name", "like", "%"]], {"disabled": 1})]})
		cases = [
			(small, "Apply", 0, False),
			(small, "Apply", 1, True),
			(small, "Validate", 1, False),
			(bulk, "Dry Run", 0, True),
			(
				json.dumps({"ops": [where("w", "Item", [["name", "like", "%"]], {"disabled": 1}, 10)]}),
				"Apply",
				0,
				False,
			),
		]
		for ops_json, mode, background, queued in cases:
			with self.subTest(mode=mode, background=background), api() as (service, frappe):
				frappe.get_doc.return_value = MagicMock(ops_json=ops_json)
				with (
					patch.object(service.engine, "queue", return_value="queued") as queue,
					patch.object(service.engine, "run", return_value="ran"),
				):
					result = service.run("CS-1", mode, 3, background)
				self.assertEqual(result, "queued" if queued else "ran")
				self.assertEqual(queue.called, queued)

	def test_revert_builds_a_draft_from_the_apply_receipt(self):
		with api() as (service, frappe):
			original = MagicMock(status="Applied", last_receipt="CAT-IMP-9", applied_on=None, title="Drivers")
			original.name = "CS-1"
			receipt = MagicMock(
				before_json=json.dumps(
					[{"id": "c", "op": "create", "doctype": "Item", "name": "DRV-9", "modified_after": "M"}]
				),
				catalog_json=json.dumps({"ops": []}),
			)
			created = {}

			def get_doc(*args, **kwargs):
				if isinstance(args[0], dict):
					created.update(args[0])
					new = MagicMock(**{k: v for k, v in args[0].items() if k != "doctype"})
					new.name = "CS-2"
					new.has_permission.return_value = True
					new.get = lambda key, default=None: args[0].get(key, default)
					return new
				return receipt if args[0] == "ilL-Catalog-Import" else original

			frappe.get_doc.side_effect = get_doc
			frappe.get_list = MagicMock(return_value=[])
			frappe.has_permission = MagicMock(return_value=True)
			with (
				patch.object(service, "_apply_receipt", return_value="CAT-IMP-9"),
				patch.object(service.meta, "schema", return_value=SCHEMA),
				patch.object(service.engine, "job_state", return_value=None),
			):
				result = service.revert("CS-1")
			self.assertEqual(created["reverts"], "CS-1")
			self.assertEqual(created["title"], "Revert CS-1: Drivers")
			self.assertEqual(json.loads(created["ops_json"])["ops"][0]["op"], "deactivate")
			self.assertFalse(result["existing"])
			self.assertIn("ERPNext records only", result["data_only"])
			original.status = "Draft"
			with self.assertRaisesRegex(ValueError, "Only an applied changeset"):
				service.revert("CS-1")

	def test_overlaps_name_other_changesets_but_hide_titles_you_cannot_open(self):
		with api() as (service, frappe):
			mine = MagicMock(ops_json=json.dumps({"ops": [update("u", "Item", "A", {"item_name": "x"}, {})]}))
			mine.name = "CS-1"
			frappe.get_doc.return_value = mine

			def row(name, owner, title):
				ops_json = json.dumps(
					{"ops": [{"id": "d", "op": "deactivate", "doctype": "Item", "name": "A"}]}
				)
				return SimpleNamespace(name=name, title=title, owner=owner, ops_json=ops_json, modified="M")

			frappe.get_all = MagicMock(
				return_value=[row("CS-2", "a@x", "Shared"), row("CS-3", "b@x", "Private")]
			)
			frappe.get_list = MagicMock(return_value=["CS-2"])
			frappe.utils.get_fullname = lambda user: user.upper()
			result = service.overlaps("CS-1")
			[record] = result["records"]
			self.assertEqual((record["doctype"], record["name"]), ("Item", "A"))
			self.assertEqual(
				[(c["name"], c["title"], c["owner"], c["visible"]) for c in record["changesets"]],
				[("CS-2", "Shared", "A@X", True), ("CS-3", "", "B@X", False)],
			)
			self.assertEqual(frappe.get_all.call_args.kwargs["filters"]["name"], ["!=", "CS-1"])

	def test_only_owners_share_and_only_with_publishers(self):
		with api() as (service, frappe):
			doc = MagicMock(owner="other@example.com")
			doc.name = "CS-1"
			doc.get = lambda key: None
			frappe.get_doc.return_value = doc
			with self.assertRaises(PermissionError):
				service.share("CS-1", "third@example.com")
			doc.owner = "publisher@example.com"
			frappe.get_all = MagicMock(
				side_effect=lambda doctype, **kw: (
					["pub@example.com"]
					if doctype == "Has Role"
					else [SimpleNamespace(name="pub@example.com", full_name="Pub")]
				)
			)
			with self.assertRaisesRegex(ValueError, "publishers only"):
				service.share("CS-1", "stranger@example.com")
			share_module = MagicMock()
			with patch.dict("sys.modules", {"frappe.share": share_module}):
				with patch.object(service, "sharing", return_value="shared"):
					self.assertEqual(service.share("CS-1", "pub@example.com", write=0, assign=1), "shared")
			kwargs = share_module.add_docshare.call_args.kwargs
			self.assertEqual((kwargs["read"], kwargs["write"], kwargs["notify"]), (1, 1, 1))
			frappe.db.set_value.assert_called_with(
				CHANGESET, "CS-1", "assigned_to", "pub@example.com", update_modified=False
			)

	def test_comments_are_stored_escaped_and_returned_as_text(self):
		with api() as (service, frappe):
			doc = MagicMock()
			doc.name = "CS-1"
			frappe.get_doc.return_value = doc
			frappe.utils.escape_html = lambda text: text.replace("<", "&lt;")
			frappe.utils.get_fullname = lambda user: "Pub Lisher"
			with patch.object(service, "comments", return_value=[]):
				service.comment("CS-1", "  <b>check</b> the CCTs ")
				with self.assertRaisesRegex(ValueError, "Write a comment"):
					service.comment("CS-1", "   ")
			args, kwargs = doc.add_comment.call_args
			self.assertEqual(args, ("Comment", "&lt;b>check&lt;/b> the CCTs"))
			self.assertEqual(kwargs["comment_by"], "Pub Lisher")
			frappe.utils.strip_html_tags = lambda text: text
			self.assertEqual(service._plain_comment("&lt;b&gt;x&lt;/b&gt;"), "<b>x</b>")
