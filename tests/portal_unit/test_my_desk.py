"""My Desk (Command Center #desk): quick-add parsing, marks, ranking, role lanes and the endpoints."""

import unittest
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

from test_services import Record, load_service

from illumenate_lighting.command_center import my_desk_rules as rules

TODAY = date(2026, 12, 9)  # a Wednesday
MODULE = "illumenate_lighting.command_center.my_desk"


class QuickAdd(unittest.TestCase):
	def test_dates_records_and_tags(self):
		cases = {
			"Call Acme re SO-68552 tomorrow #sales": ("2026-12-10", ("Sales Order", "68552"), "sales"),
			"Chase PO 15059 next week": ("2026-12-14", ("Purchase Order", "15059"), None),
			"Quote QTN-1234 friday": ("2026-12-11", ("Quotation", "1234"), None),
			"Tuesday review": ("2026-12-15", None, None),
			"wednesday standup": ("2026-12-16", None, None),  # the same weekday means next week
			"in 3 days check WO-251": ("2026-12-12", ("Work Order", "251"), None),
			"ship 12/20": ("2026-12-20", None, None),
			"renew 1/5": ("2027-01-05", None, None),  # a past month/day rolls to next year
			"due 2027-02-01": ("2027-02-01", None, None),
			"impossible 2/30": (None, None, None),
		}
		for text, (when, ref, tag) in cases.items():
			with self.subTest(text):
				p = rules.parse_quick_add(text, TODAY)
				self.assertEqual((p["date"], p["ref"], p["tag"]), (when, ref, tag))

	def test_words_that_merely_start_like_a_weekday_are_not_dates(self):
		for text in ("Monitor the sunshine fixture", "wedding lights", "Saturn order", "frit glass"):
			with self.subTest(text):
				self.assertIsNone(rules.parse_quick_add(text, TODAY)["date"])

	def test_tag_leaves_the_title_and_text_is_trimmed(self):
		p = rules.parse_quick_add("  Order   tape #ops ", TODAY)
		self.assertEqual(p["title"], "Order tape")
		self.assertEqual(len(rules.parse_quick_add("x" * 500, TODAY)["title"]), 280)


class Marks(unittest.TestCase):
	def items(self):
		return [
			{"id": "A:1", "modified": "m1", "area": "Sales", "title": "a"},
			{"id": "B:2", "modified": "m2", "area": "Sales", "title": "b"},
			{"id": "C:3", "modified": "m3", "area": "Sales", "title": "c"},
			{"id": "D:4", "modified": "m4", "area": "Sales", "title": "d"},
		]

	def test_snooze_done_and_waiting(self):
		states = {
			"A:1": {"state": "Snoozed", "until": "2026-12-10"},
			"B:2": {"state": "Done", "seen_modified": "m2"},
			"C:3": {"state": "Waiting", "until": "2026-12-12", "waiting_on": "Vendor"},
			"D:4": {"state": "Done", "seen_modified": "older"},
		}
		visible, waiting = rules.apply_states(self.items(), states, TODAY)
		self.assertEqual([i["id"] for i in visible], ["D:4"])  # D changed since it was marked done
		self.assertEqual(
			[(w["id"], w["waiting_on"], w["follow_up"]) for w in waiting], [("C:3", "Vendor", "2026-12-12")]
		)

	def test_snooze_and_waiting_end_on_their_date(self):
		states = {
			"A:1": {"state": "Snoozed", "until": "2026-12-09"},
			"C:3": {"state": "Waiting", "until": "2026-12-09"},
		}
		visible, waiting = rules.apply_states(self.items(), states, TODAY)
		self.assertEqual(waiting, [])
		self.assertEqual({i["id"]: i.get("flag") for i in visible}["C:3"], "follow up")
		self.assertIn("A:1", [i["id"] for i in visible])

	def test_rank_late_then_follow_up_then_today_then_area(self):
		items = [
			{"id": "1", "flag": None, "area": "To-dos", "date": "2026-12-01"},
			{"id": "2", "flag": "today", "area": "Accounts"},
			{"id": "3", "flag": "late", "area": "Purchasing", "date": "2026-12-01"},
			{"id": "4", "flag": "late", "area": "To-dos", "date": "2026-12-05"},
			{"id": "5", "flag": "follow up", "area": "Sales"},
		]
		self.assertEqual([i["id"] for i in rules.rank(items)], ["4", "3", "5", "2", "1"])

	def test_flag(self):
		self.assertEqual(rules.flag("2026-12-08", TODAY), "late")
		self.assertEqual(rules.flag("2026-12-09 10:00:00", TODAY), "today")
		self.assertIsNone(rules.flag("2026-12-10", TODAY))
		self.assertIsNone(rules.flag(None, TODAY))


class FakeMeta:
	def __init__(self, missing=()):
		self.missing = set(missing)

	def has_field(self, f):
		return f not in self.missing


@contextmanager
def desk(user="jay@example.com", roles=("Sales User",), rows=None, missing=None):
	"""rows: doctype -> list of rows (or a function(filters) -> rows). missing: doctype -> fields the site lacks."""
	rows, missing = rows or {}, missing or {}
	with load_service(MODULE, {"illumenate_lighting.command_center.my_desk_rules": rules}) as (mod, frappe):
		frappe.session.user = user
		frappe.PermissionError = PermissionError
		frappe.get_roles = MagicMock(return_value=list(roles))
		frappe.db.exists.side_effect = lambda dt, name=None: True
		frappe.get_meta.side_effect = lambda dt: FakeMeta(missing.get(dt, ()))
		calls = []

		def get_list(dt, fields=None, filters=None, **kw):
			calls.append((dt, filters))
			r = rows.get(dt, [])
			return [dict(x) for x in (r(filters) if callable(r) else r)]

		frappe.get_list = MagicMock(side_effect=get_list)
		frappe.get_all = MagicMock(return_value=[])
		mod.getdate = lambda v: TODAY
		mod.nowdate = lambda: "2026-12-09"
		mod.add_days = lambda d, n: str(date.fromordinal(date.fromisoformat(str(d)[:10]).toordinal() + n))
		yield mod, frappe, calls


class Lanes(unittest.TestCase):
	def test_todos_are_the_persons_own_and_titled_from_the_first_paragraph(self):
		todo = {
			"name": "TD-1",
			"description": "<p>Call &amp; confirm</p><p>[desk] Owners: jay</p>",
			"date": "2026-12-01",
			"modified": "m",
		}
		with desk(rows={"ToDo": [todo]}) as (mod, _frappe, calls):
			items = mod.collect("jay@example.com", {"Sales User"}, False, TODAY)
		self.assertEqual(items[0]["title"], "Call & confirm")
		self.assertEqual(items[0]["flag"], "late")
		self.assertIn(("ToDo", {"allocated_to": "jay@example.com", "status": "Open"}), calls)

	def test_lanes_follow_roles(self):
		po = {"name": "PO-1", "supplier": "Acme", "grand_total": 10, "modified": "m"}
		with desk(rows={"Purchase Order": [po]}) as (mod, _frappe, _calls):
			sales_only = mod.collect("jay@example.com", {"Sales User"}, False, TODAY)
			buyer = mod.collect("charlotte@example.com", {"Purchase User"}, False, TODAY)
		self.assertFalse([i for i in sales_only if i["area"] == "Purchasing"])
		self.assertEqual(
			{i["id"] for i in buyer if i["area"] == "Purchasing"}, {"Purchase Order:PO-1"}
		)  # one row per record

	def test_a_lane_on_a_field_the_site_lacks_is_skipped_not_widened(self):
		with desk(
			rows={"Purchase Order": [{"name": "PO-1", "modified": "m"}]},
			missing={"Purchase Order": {"ill_vendor_status", "ill_eta"}},
		) as (mod, _, calls):
			items = mod.collect("c@example.com", {"Purchase User"}, False, TODAY)
		self.assertFalse([i for i in items if i["dt"] == "Purchase Order"])
		self.assertFalse([c for c in calls if c[0] == "Purchase Order"])

	def test_get_applies_marks_and_caches(self):
		with desk(rows={"ToDo": [{"name": "TD-1", "description": "<p>x</p>", "modified": "m"}]}) as (
			mod,
			frappe,
			_,
		):
			frappe.get_all.return_value = [
				{"item_id": "ToDo:TD-1", "state": "Snoozed", "until": "2026-12-20"}
			]
			frappe.db.get_value.return_value = "Jay"
			frappe.utils.now = lambda: "2026-12-09 08:00:00"
			out = mod.get(refresh=1)
			self.assertEqual(out["items"], [])
			self.assertEqual(out["first_name"], "Jay")
			frappe.cache().set_value.assert_called()

	def test_guest_gets_nothing(self):
		with desk(user="Guest") as (mod, _, _c):
			for fn, args in ((mod.get, ()), (mod.set_state, ("ToDo:1", "done")), (mod.quick_add, ("x",))):
				with self.subTest(fn.__name__), self.assertRaises(PermissionError):
					fn(*args)


class Endpoints(unittest.TestCase):
	def test_done_on_a_todo_closes_it(self):
		with desk() as (mod, frappe, _):
			todo = SimpleNamespace(
				allocated_to="jay@example.com", status="Open", save=MagicMock(), check_permission=MagicMock()
			)
			frappe.get_doc = MagicMock(return_value=todo)
			self.assertEqual(mod.set_state("ToDo:TD-1", "done"), {"closed": "TD-1"})
		self.assertEqual(todo.status, "Closed")
		todo.check_permission.assert_not_called()

	def test_someone_elses_todo_needs_write_permission(self):
		with desk() as (mod, frappe, _):
			todo = SimpleNamespace(
				allocated_to="kevin@example.com",
				status="Open",
				save=MagicMock(),
				check_permission=MagicMock(side_effect=PermissionError),
			)
			frappe.get_doc = MagicMock(return_value=todo)
			with self.assertRaises(PermissionError):
				mod.set_state("ToDo:TD-1", "done")
		todo.save.assert_not_called()

	def test_marks_need_read_permission_on_the_record(self):
		with desk() as (mod, frappe, _):
			frappe.has_permission = MagicMock(return_value=False)
			with self.assertRaises(PermissionError):
				mod.set_state("Sales Order:SO-1", "snooze", until="2026-12-12")

	def test_snooze_and_wait_store_a_mark(self):
		with desk() as (mod, frappe, _):
			frappe.db.get_value.return_value = None
			doc = MagicMock()
			frappe.get_doc = MagicMock(return_value=doc)
			out = mod.set_state("Sales Order:SO-1", "wait", until="2026-12-12", waiting_on="Dealer", note="n")
			values = frappe.get_doc.call_args.args[0]
		self.assertEqual(out["state"], "Waiting")
		self.assertEqual(
			(values["user"], values["waiting_on"], values["until"]),
			("jay@example.com", "Dealer", "2026-12-09"),
		)
		doc.insert.assert_called_once_with(ignore_permissions=True)

	def test_unknown_state_is_refused(self):
		with desk() as (mod, _, _c), self.assertRaises(Exception):
			mod.set_state("Sales Order:SO-1", "delete")

	def test_quick_add_links_a_unique_record(self):
		with desk(rows={"Sales Order": [{"name": "ilL-SAL-ORD-68552"}]}) as (mod, frappe, _):
			doc = MagicMock(name="todo")
			doc.name = "TD-9"
			frappe.get_doc = MagicMock(return_value=doc)
			out = mod.quick_add("Call Acme re SO-68552 tomorrow")
			values = frappe.get_doc.call_args.args[0]
		self.assertEqual(out["ref"], ["Sales Order", "ilL-SAL-ORD-68552"])
		self.assertEqual(
			(values["allocated_to"], values["date"], values["reference_name"]),
			("jay@example.com", "2026-12-10", "ilL-SAL-ORD-68552"),
		)
		self.assertIn("<p>Call Acme re SO-68552 tomorrow</p>", values["description"])


if __name__ == "__main__":
	unittest.main()


class BulkAndWaiting(unittest.TestCase):
	def test_bulk_marks_each_row_and_reports_failures(self):
		with desk() as (mod, _frappe, _calls):
			seen = []

			def fake_set_state(item_id, state, until=None, waiting_on=None, note=None):
				seen.append((item_id, state, until, waiting_on))
				if item_id == "Purchase Order:PO-9":
					raise PermissionError("no access")

			mod.set_state = fake_set_state
			out = mod.bulk(
				'["ToDo:TD-1", "Purchase Order:PO-9", "Quotation:Q-1"]', "wait", "2026-12-12", "Vendor"
			)
		self.assertEqual(out["done"], ["ToDo:TD-1", "Quotation:Q-1"])
		self.assertEqual(out["failed"], [{"id": "Purchase Order:PO-9", "error": "no access"}])
		self.assertEqual(seen[0], ("ToDo:TD-1", "wait", "2026-12-12", "Vendor"))

	def test_bulk_is_capped(self):
		with desk() as (mod, _frappe, _calls):
			mod.set_state = lambda *a, **k: None
			out = mod.bulk([f"ToDo:T{i}" for i in range(80)], "snooze")
		self.assertEqual(len(out["done"]), mod.BULK_MAX)

	def rows(self):
		return [
			{
				"name": "S1",
				"user": "jay@example.com",
				"item_id": "ToDo:TD-1",
				"until": "2026-12-08",
				"reference_doctype": "ToDo",
				"reference_name": "TD-1",
				"waiting_on": "Vendor",
				"note": "",
				"modified": "2026-12-01 10:00",
			},
			{
				"name": "S2",
				"user": "jay@example.com",
				"item_id": "Quotation:Q-1",
				"until": "2026-12-20",
				"reference_doctype": "Quotation",
				"reference_name": "Q-1",
				"waiting_on": "",
				"note": "rev B",
				"modified": "2026-12-02 10:00",
			},
		]

	def test_waiting_reads_the_marks_with_titles_and_overdue(self):
		with desk() as (mod, frappe, _calls):
			rows = self.rows()

			def get_all(dt, filters=None, **kw):
				if dt == mod.STATE:
					self.assertEqual(filters, {"state": "Waiting", "user": "jay@example.com"})
					return rows
				return [{"name": "TD-1", "description": "<p>Chase samples</p><p>[desk] Owners: jay</p>"}]

			frappe.get_all = MagicMock(side_effect=get_all)
			out = mod.waiting()
		self.assertFalse(out["team"])
		self.assertEqual(
			[(i["title"], i["overdue"]) for i in out["items"]],
			[("Chase samples", True), ("Quotation Q-1", False)],
		)
		self.assertEqual(out["items"][1]["url"], "/app/quotation/Q-1")

	def test_whole_team_only_for_system_managers(self):
		for roles, expect_user_filter in ((("Sales User",), True), (("System Manager",), False)):
			with self.subTest(roles), desk(roles=roles) as (mod, frappe, _calls):
				got = {}

				def get_all(dt, filters=None, **kw):
					if dt == mod.STATE:
						got.update(filters)
					return []

				frappe.get_all = MagicMock(side_effect=get_all)
				out = mod.waiting(team=1)
			self.assertEqual("user" in got, expect_user_filter)
			self.assertEqual(out["team"], not expect_user_filter)
