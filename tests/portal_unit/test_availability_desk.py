"""Availability desk endpoint, persisted Sales Order status, hooks and patches."""

import ast
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

REPO = Path(__file__).resolve().parents[2]
DESK = ROOT + ".api.availability.desk"


def result(status="incoming", eta="2026-12-18", rows=("r1",)):
	return {
		"availability": "known",
		"summary": {"lines": 2, "buildable": 1, "incoming": 1, "parts_eta": eta},
		"lines": [{"key": rows[0], "rows": list(rows), "status": status, "eta": eta}],
	}


class Endpoint(unittest.TestCase):
	def test_only_quotes_and_orders(self):
		with load_service(DESK) as (desk, _frappe):
			with self.assertRaisesRegex(ValueError, "Quotations and Sales Orders"):
				desk.get_document_availability("Purchase Order", "PO-1")

	def test_read_permission_is_checked_and_quotes_are_not_persisted(self):
		with load_service(DESK) as (desk, frappe):
			doc = MagicMock(doctype="Quotation", docstatus=0)
			frappe.get_doc.return_value = doc
			with (
				patch.object(desk.document, "evaluate", return_value=result()) as evaluate,
				patch.object(desk, "persist") as persist,
			):
				response = desk.get_document_availability("Quotation", "Q-1")
			doc.check_permission.assert_called_once_with("read")
			evaluate.assert_called_once_with(doc, basis="free")
			self.assertEqual(response["default_basis"], "free")
			persist.assert_not_called()

	def test_open_orders_default_to_the_queue_and_keep_the_result(self):
		with load_service(DESK) as (desk, frappe):
			doc = MagicMock(doctype="Sales Order", docstatus=1, status="To Deliver and Bill")
			frappe.get_doc.return_value = doc
			with (
				patch.object(desk.document, "evaluate", return_value=result()) as evaluate,
				patch.object(desk, "persist") as persist,
			):
				desk.get_document_availability("Sales Order", "SO-1")
			evaluate.assert_called_once_with(doc, basis="queue")
			persist.assert_called_once()

	def test_free_basis_on_an_order_is_shown_but_not_kept(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_doc.return_value = MagicMock(doctype="Sales Order", docstatus=1, status="To Deliver")
			with (
				patch.object(desk.document, "evaluate", return_value=result()),
				patch.object(desk, "persist") as persist,
			):
				response = desk.get_document_availability("Sales Order", "SO-1", basis="free")
			persist.assert_not_called()
			self.assertEqual(response["default_basis"], "queue")

	def test_held_orders_are_not_kept(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_doc.return_value = MagicMock(doctype="Sales Order", docstatus=1, status="On Hold")
			with (
				patch.object(desk.document, "evaluate", return_value=result()) as evaluate,
				patch.object(desk, "persist") as persist,
			):
				desk.get_document_availability("Sales Order", "SO-1")
			evaluate.assert_called_once_with(frappe.get_doc.return_value, basis="free")
			persist.assert_not_called()


class Deadlocks(unittest.TestCase):
	"""2026-12-07: "Deadlock Occurred" right after submitting a Sales Order."""

	def test_form_load_shows_the_result_when_its_write_loses_a_deadlock(self):
		with load_service(DESK) as (desk, frappe):
			frappe.QueryDeadlockError = type("QueryDeadlockError", (Exception,), {})
			frappe.get_doc.return_value = MagicMock(
				doctype="Sales Order", docstatus=1, status="To Deliver and Bill"
			)
			with (
				patch.object(desk.document, "evaluate", return_value=result()),
				patch.object(desk, "persist", side_effect=frappe.QueryDeadlockError("1213")),
			):
				response = desk.get_document_availability("Sales Order", "SO-1")
			self.assertEqual(response["availability"], "known")
			frappe.db.rollback.assert_called_once()

	def test_other_errors_still_raise(self):
		with load_service(DESK) as (desk, frappe):
			frappe.QueryDeadlockError = type("QueryDeadlockError", (Exception,), {})
			frappe.get_doc.return_value = MagicMock(
				doctype="Sales Order", docstatus=1, status="To Deliver and Bill"
			)
			with (
				patch.object(desk.document, "evaluate", return_value=result()),
				patch.object(desk, "persist", side_effect=RuntimeError("boom")),
				self.assertRaises(RuntimeError),
			):
				desk.get_document_availability("Sales Order", "SO-1")

	def test_sweep_commits_each_order_and_skips_a_deadlocked_one(self):
		with load_service(DESK) as (desk, frappe):
			frappe.QueryDeadlockError = type("QueryDeadlockError", (Exception,), {})
			frappe.get_meta.return_value.has_field.return_value = True
			events = []
			frappe.db.commit.side_effect = lambda: events.append("commit")
			frappe.db.rollback.side_effect = lambda: events.append("rollback")
			a, b, c = MagicMock(name="SO-A"), MagicMock(name="SO-B"), MagicMock(name="SO-C")

			def persist(doc, _result):
				if doc is b:
					raise frappe.QueryDeadlockError("1213")
				events.append("persist")

			results = {"SO-A": (a, result()), "SO-B": (b, result()), "SO-C": (c, result())}
			with (
				patch.object(desk.document, "evaluate_open_orders", return_value=results),
				patch.object(desk, "persist", side_effect=persist),
			):
				self.assertEqual(desk.refresh_open_orders(), 2)
		self.assertEqual(events, ["persist", "commit", "rollback", "persist", "commit"])


class Refresh(unittest.TestCase):
	def test_every_open_order_is_kept_from_one_queue_evaluation(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			a, b = MagicMock(name="SO-A"), MagicMock(name="SO-B")
			results = {"SO-A": (a, result()), "SO-B": (b, result())}
			with (
				patch.object(desk.document, "evaluate_open_orders", return_value=results) as evaluate,
				patch.object(desk, "persist") as persist,
			):
				self.assertEqual(desk.refresh_open_orders(), 2)
			evaluate.assert_called_once_with()
			self.assertEqual([c.args[0] for c in persist.call_args_list], [a, b])

	def test_nothing_runs_before_migrate(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_meta.return_value.has_field.return_value = False
			with patch.object(desk.document, "evaluate_open_orders") as evaluate:
				self.assertEqual(desk.refresh_open_orders(), 0)
			evaluate.assert_not_called()


class Persist(unittest.TestCase):
	def test_rows_and_summary_are_written_without_touching_modified(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			frappe.utils.now_datetime = lambda: "2026-12-03 10:00:00"
			desk.now_datetime = frappe.utils.now_datetime
			doc = Record(
				name="SO-1",
				items=[
					Record(name="r1", ill_avail_status="", ill_avail_eta=None),
					Record(name="r2", ill_avail_status="buildable", ill_avail_eta=None),
				],
			)
			desk.persist(doc, result(rows=("r1", "r2")))
			calls = frappe.db.set_value.call_args_list
		self.assertEqual(len(calls), 3)
		row_call = calls[1]
		self.assertEqual(
			row_call.args[:3],
			("Sales Order Item", "r1", {"ill_avail_status": "incoming", "ill_avail_eta": "2026-12-18"}),
		)
		self.assertFalse(row_call.kwargs["update_modified"])
		header = calls[0]
		self.assertEqual(header.args[0:2], ("Sales Order", "SO-1"))
		self.assertEqual(header.args[2]["ill_parts_eta"], "2026-12-18")
		self.assertIn("1 ready", header.args[2]["ill_avail_summary"])
		self.assertFalse(header.kwargs["update_modified"])

	def test_the_order_is_locked_before_any_write(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			events = []
			frappe.db.sql.side_effect = lambda query, *args: events.append(("lock", query, args))
			frappe.db.set_value.side_effect = lambda doctype, *args, **kwargs: events.append(
				("write", doctype)
			)
			doc = Record(name="SO-1", items=[Record(name="r1", ill_avail_status="", ill_avail_eta=None)])
			desk.persist(doc, result())
		self.assertEqual(events[0][0], "lock")
		self.assertIn("for update", events[0][1])
		self.assertEqual(events[0][2], ("SO-1",))
		self.assertEqual([e[1] for e in events[1:]], ["Sales Order", "Sales Order Item"])

	def test_unchanged_rows_are_not_rewritten(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			doc = Record(
				name="SO-1",
				items=[Record(name="r1", ill_avail_status="incoming", ill_avail_eta="2026-12-18")],
			)
			desk.persist(doc, result())
			self.assertEqual([c.args[0] for c in frappe.db.set_value.call_args_list], ["Sales Order"])

	def test_unknown_scope_marks_every_row_unknown(self):
		with load_service(DESK) as (desk, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			doc = Record(name="SO-1", items=[Record(name="r1"), Record(name="r2")])
			desk.persist(doc, {"availability": "unknown", "summary": {}, "lines": []})
			statuses = [
				c.args[2] for c in frappe.db.set_value.call_args_list if c.args[0] == "Sales Order Item"
			]
		self.assertEqual([s["ill_avail_status"] for s in statuses], ["unknown", "unknown"])

	def test_summary_text(self):
		with load_service(DESK) as (desk, _frappe):
			text = desk.summary_text(
				{"lines": 10, "in_stock": 1, "buildable": 7, "incoming": 2, "parts_eta": "2026-12-18"}
			)
		self.assertEqual(text, "10 lines · 8 ready · 2 waiting on parts (parts ETA 2026-12-18)")


class Wiring(unittest.TestCase):
	def doctype_js(self):
		source = (REPO / "illumenate_lighting" / "hooks.py").read_text(encoding="utf-8")
		namespace = {}
		# hooks.py builds doctype_js with plain dict/list code; run just that part.
		tree = ast.parse(source)
		keep = [
			node
			for node in tree.body
			if isinstance(node, (ast.Assign, ast.For, ast.Expr))
			and "doctype_js" in ast.unparse(node)
			and "doctype_list_js" not in ast.unparse(node)
		]
		exec(compile(ast.Module(body=keep, type_ignores=[]), "hooks", "exec"), namespace)
		return namespace["doctype_js"]

	def test_panel_script_is_registered_for_both_forms(self):
		doctype_js = self.doctype_js()
		for doctype in ("Quotation", "Sales Order"):
			self.assertIn("public/js/availability_panel.js", doctype_js[doctype])
			self.assertIn("public/js/line_power.js", doctype_js[doctype])

	def test_patches_are_registered_after_model_sync(self):
		lines = (
			(REPO / "illumenate_lighting" / "patches.txt")
			.read_text()
			.split("[post_model_sync]", 1)[1]
			.splitlines()
		)
		seed = lines.index("illumenate_lighting.patches.seed_availability_warehouses")
		fields = lines.index("illumenate_lighting.patches.add_availability_fields")
		self.assertLess(seed, fields)

	def test_field_patch_shapes(self):
		with load_service(
			"illumenate_lighting.patches.add_availability_fields",
			extras={
				"frappe.custom": MagicMock(),
				"frappe.custom.doctype": MagicMock(),
				"frappe.custom.doctype.custom_field": MagicMock(),
				"frappe.custom.doctype.custom_field.custom_field": MagicMock(),
			},
		) as (patch_module, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			quotation = patch_module.parent_fields("Quotation")
			order = patch_module.parent_fields("Sales Order")
			statuses = patch_module.status_fields()
		self.assertEqual(
			[f["fieldname"] for f in quotation], ["ill_availability_section", "ill_availability_panel"]
		)
		self.assertEqual(quotation[0]["insert_after"], "ill_lp_panel")
		self.assertTrue(all(f.get("print_hide") for f in quotation + order))
		persisted = [
			f
			for f in order
			if f["fieldname"] in ("ill_avail_summary", "ill_parts_eta", "ill_avail_checked_on")
		]
		self.assertEqual(len(persisted), 3)
		for field in persisted + statuses:
			self.assertEqual((field["allow_on_submit"], field["no_copy"], field["read_only"]), (1, 1, 1))
		options = statuses[0]["options"].split("\n")
		from illumenate_lighting.illumenate_lighting.api.availability.engine import LINE_STATUSES

		self.assertEqual(set(options) - {""}, set(LINE_STATUSES))

	def test_settings_doctype_has_the_availability_section(self):
		import json

		settings = json.loads(
			(
				REPO
				/ "illumenate_lighting/illumenate_lighting/doctype/ill_production_settings/ill_production_settings.json"
			).read_text()
		)
		fields = {f["fieldname"]: f for f in settings["fields"]}
		self.assertEqual(fields["availability_warehouses"]["options"], "ilL-Child-Availability-Warehouse")
		self.assertEqual(set(settings["field_order"]), set(fields))
		child = json.loads(
			(
				REPO
				/ "illumenate_lighting/illumenate_lighting/doctype/ill_child_availability_warehouse/ill_child_availability_warehouse.json"
			).read_text()
		)
		role = next(f for f in child["fields"] if f["fieldname"] == "role")
		self.assertEqual(role["options"].split("\n"), ["Stock", "Finished Goods"])


if __name__ == "__main__":
	unittest.main()
