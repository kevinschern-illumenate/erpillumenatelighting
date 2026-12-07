"""Production Board on the availability engine, with the current rule kept for the parallel run."""

import json
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

PB = ROOT + ".api.production_board"
STAGE = ROOT + ".api.order_stage"
REPORT = ROOT + ".report.production_board_comparison.production_board_comparison"
REPO = Path(__file__).resolve().parents[2]


def po(eta, qty=5):
	return {"kind": "po", "name": "PO-1", "eta": eta, "qty": qty}


def shortage(item, short, uncovered=0.0, cover=()):
	return {"item_code": item, "short": short, "uncovered": uncovered, "cover": list(cover)}


def known(*shortages):
	return {"availability": "known", "shortages": list(shortages)}


class GapFromAvailability(unittest.TestCase):
	def gap(self, *shortages):
		with load_service(PB) as (pb, _frappe):
			return pb.gap_from_availability(known(*shortages))

	def test_parts_on_pos_give_the_latest_eta(self):
		gap = self.gap(
			shortage("LENS", 4, cover=[po("2026-12-10")]),
			shortage("TAPE", 100, cover=[po("2026-12-18"), {"kind": "wo", "eta": "2026-12-12"}]),
		)
		self.assertEqual(gap, {"short": {"LENS": 4, "TAPE": 100}, "eta": date(2026, 12, 18), "no_po": []})

	def test_uncovered_or_only_requested_parts_have_no_po_and_no_eta(self):
		gap = self.gap(
			shortage("LENS", 4, cover=[po("2026-12-10")]),
			shortage("EC", 2, cover=[{"kind": "mr", "eta": "2027-01-04"}]),
			shortage("DRIVER", 1, uncovered=1),
		)
		self.assertEqual(gap["no_po"], ["DRIVER", "EC"])
		self.assertIsNone(gap["eta"])

	def test_a_po_without_a_date_leaves_the_eta_unknown(self):
		gap = self.gap(shortage("LENS", 4, cover=[po(None)]))
		self.assertEqual((gap["no_po"], gap["eta"]), ([], None))

	def test_nothing_short(self):
		self.assertEqual(self.gap(), {"short": {}, "eta": None, "no_po": []})


class Switch(unittest.TestCase):
	def test_current_unless_the_engine_is_chosen(self):
		with load_service(PB) as (pb, frappe):
			for value, expected in ((None, pb.MODE_CURRENT), ("Current", pb.MODE_CURRENT), ("Availability engine", pb.MODE_ENGINE), ("x", pb.MODE_CURRENT)):
				frappe.db.get_single_value.return_value = value
				self.assertEqual(pb.shortage_mode(), expected)

	def test_engine_mode_uses_the_engine(self):
		with load_service(PB) as (pb, _frappe):
			engine = {"SO-1": {"short": {"X": 1}, "eta": None, "no_po": ["X"]}}
			with patch.object(pb, "engine_shortages", return_value=engine), patch.object(pb, "current_shortages") as current:
				self.assertEqual(pb.shortages_for(["SO-1"], [], pb.MODE_ENGINE), engine)
			current.assert_not_called()

	def test_engine_falls_back_to_the_current_rule(self):
		with load_service(PB) as (pb, frappe):
			frappe.log_error = MagicMock()
			frappe.get_traceback = MagicMock(return_value="trace")
			with patch.object(pb, "current_shortages", return_value={"SO-1": "current"}):
				with patch.object(pb, "engine_shortages", return_value=None):
					self.assertEqual(pb.shortages_for(["SO-1"], [], pb.MODE_ENGINE), {"SO-1": "current"})
				with patch.object(pb, "engine_shortages", side_effect=RuntimeError("boom")):
					self.assertEqual(pb.shortages_for(["SO-1"], [], pb.MODE_ENGINE), {"SO-1": "current"})
			frappe.log_error.assert_called_once()

	def test_current_mode_never_runs_the_engine(self):
		with load_service(PB) as (pb, _frappe):
			with patch.object(pb, "engine_shortages") as engine, patch.object(pb, "current_shortages", return_value={}):
				pb.shortages_for([], [], pb.MODE_CURRENT)
			engine.assert_not_called()

	def test_engine_shortages_maps_each_open_order_and_gives_up_on_unknown(self):
		with load_service(PB) as (pb, _frappe):
			document = MagicMock()
			document.evaluate_open_orders.return_value = {"SO-1": (None, known(shortage("X", 1, uncovered=1)))}
			with patch.dict("sys.modules", {ROOT + ".api.availability.document": document}), patch(
				ROOT + ".api.availability.document", document, create=True
			):
				self.assertEqual(pb.engine_shortages()["SO-1"]["no_po"], ["X"])
				document.evaluate_open_orders.return_value = {"SO-1": (None, {"availability": "unknown"})}
				self.assertIsNone(pb.engine_shortages())

	def test_order_stage_uses_the_same_rule_as_the_board(self):
		with load_service(STAGE) as (stage, _frappe):
			orders = [Record(name="SO-1", status="To Deliver", ill_build_points=5)]
			wos = [Record(name="WO-1", sales_order="SO-1", status="Not Started", qty=1, produced_qty=0, material_transferred_for_manufacturing=0)]
			gap = {"SO-1": {"short": {"X": 1}, "eta": None, "no_po": ["X"]}}
			with (
				patch.object(stage.pb, "open_orders", return_value=orders),
				patch.object(stage.pb, "work_orders_for", return_value=wos),
				patch.object(stage.pb, "shortages_for", return_value=gap) as shortages_for,
				patch.object(stage.pb, "paint_jobs", return_value={}),
				patch.object(stage.build_points, "settings", return_value={}),
			):
				view = stage.board_view()
			shortages_for.assert_called_once_with(["SO-1"], wos)
			self.assertEqual((view["SO-1"]["status"], view["SO-1"]["no_po"]), (stage.pb.WFP, ["X"]))

	def test_setting_offers_exactly_the_two_rules(self):
		settings = json.loads(
			(REPO / "illumenate_lighting/illumenate_lighting/doctype/ill_production_settings/ill_production_settings.json").read_text()
		)
		field = next(f for f in settings["fields"] if f["fieldname"] == "availability_production_board")
		with load_service(PB) as (pb, _frappe):
			self.assertEqual(field["options"].split("\n"), [pb.MODE_CURRENT, pb.MODE_ENGINE])
			self.assertEqual(field["default"], pb.MODE_CURRENT)
		self.assertIn("availability_production_board", settings["field_order"])


class ComparisonReport(unittest.TestCase):
	def run_report(self, engine, filters=None):
		with load_service(REPORT) as (report, frappe):
			frappe._dict = Record
			frappe.log_error = MagicMock()
			pb = report.pb
			orders = [
				Record(name="SO-1", customer="C1", status="To Deliver", delivery_date="2026-12-10", ill_build_points=5),
				Record(name="SO-2", customer="C2", status="To Deliver", delivery_date="2026-12-12", ill_build_points=5),
			]
			wos = [
				Record(name=f"WO-{n}", sales_order=n, status="Not Started", qty=1, produced_qty=0, material_transferred_for_manufacturing=0)
				for n in ("SO-1", "SO-2")
			]
			current = {"SO-1": {"short": {"EXT": 2}, "eta": date(2026, 12, 9), "no_po": []}, "SO-2": {"short": {}, "eta": None, "no_po": []}}
			with (
				patch.object(pb, "open_orders", return_value=orders),
				patch.object(pb, "work_orders_for", return_value=wos),
				patch.object(pb, "current_shortages", return_value=current),
				patch.object(pb, "engine_shortages", return_value=engine),
				patch.object(pb, "paint_jobs", return_value={}),
				patch.object(report.build_points, "settings", return_value={}),
			):
				return report.execute(filters or {})

	def test_differences_are_listed_with_the_reason(self):
		engine = {"SO-1": {"short": {"EXT": 2}, "eta": date(2026, 12, 9), "no_po": []}, "SO-2": {"short": {"LENS": 1}, "eta": None, "no_po": ["LENS"]}}
		_columns, rows, message, _chart, summary = self.run_report(engine)
		self.assertIsNone(message)
		self.assertEqual([r["sales_order"] for r in rows], ["SO-2"])
		self.assertEqual((rows[0]["current_status"], rows[0]["engine_status"]), ("Pend-Prod", "Waiting for parts"))
		self.assertEqual(rows[0]["why"], "status, short parts, parts not on a PO")
		self.assertEqual({s["label"]: s["value"] for s in summary}["Status differs"], 1)
		_columns, every, *_rest = self.run_report(engine, {"only_differences": 0})
		self.assertEqual(len(every), 2)

	def test_without_the_engine_only_the_current_rule_is_shown(self):
		_columns, rows, message, _chart, summary = self.run_report(None, {"only_differences": 0})
		self.assertIn("could not run", message)
		self.assertNotIn("engine_status", rows[0])
		self.assertEqual(summary, [])


if __name__ == "__main__":
	unittest.main()
