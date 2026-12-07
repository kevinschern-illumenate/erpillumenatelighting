"""Build lines with no Work Order make the order Pend-Prod / Needs Work Orders, even when other lines
have Work Orders (production_board.missing_work_orders, the Warehouse Flow's rule)."""

import unittest
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

PB = ROOT + ".api.production_board"
STAGE = ROOT + ".api.order_stage"


def wo(status, made=0, **values):
	return Record(status=status, qty=1, produced_qty=made, material_transferred_for_manufacturing=0, **values)


def line(name, parent, item, qty=1, delivered=0, bom=None):
	return Record(
		name=name,
		parent=parent,
		item_code=item,
		item_name=item,
		qty=qty,
		stock_qty=qty,
		conversion_factor=1,
		delivered_qty=delivered,
		bom_no=bom,
	)


class Status(unittest.TestCase):
	def test_a_build_line_without_a_work_order_wins_over_the_others(self):
		with load_service(PB) as (pb, _frappe):
			order = Record(status="To Deliver", ill_build_points=10)
			done, running = [wo("Completed", made=1)], [wo("In Process")]
			self.assertEqual(pb.order_status(order, done, False, missing_wo=True), pb.PEND_PROD)
			self.assertEqual(pb.order_status(order, done, True, missing_wo=True), pb.PEND_PROD)
			self.assertEqual(
				pb.order_status(order, running, False, paint_open=True, missing_wo=True), pb.PEND_PROD
			)
			# Holds and overrides still come first.
			self.assertEqual(pb.order_status(order, [wo("Stopped")], False, missing_wo=True), pb.HELD)
			self.assertEqual(
				pb.order_status(Record(order, ill_stage_override="In-Prod"), running, False, missing_wo=True),
				pb.IN_PROD,
			)
			# Without it, nothing changes.
			self.assertEqual(pb.order_status(order, done, False), pb.PEND_SHIP)


class MissingWorkOrders(unittest.TestCase):
	def test_only_uncovered_undelivered_build_lines_count(self):
		lines = [
			line("L1", "SO-1", "GRP-A", bom="BOM-A"),  # its own Work Order
			line("L2", "SO-1", "GRP-B", bom="BOM-B"),  # no Work Order: missing
			line("L3", "SO-1", "KIT-1"),  # stock line, no BOM
			line("L4", "SO-2", "GRP-C", qty=2, delivered=2, bom="BOM-C"),  # already shipped
			line("L5", "SO-2", "TAPE-CUT"),  # default BOM on the Item, old WO without a line link
		]
		items = [
			Record(name="GRP-A", default_bom="BOM-A", is_stock_item=1),
			Record(name="KIT-1", default_bom=None, is_stock_item=1),
			Record(name="TAPE-CUT", default_bom="BOM-T", is_stock_item=1),
		]
		wos = [
			wo("Completed", made=1, sales_order="SO-1", sales_order_item="L1", production_item="GRP-A"),
			wo("Not Started", sales_order="SO-2", sales_order_item=None, production_item="TAPE-CUT"),
		]
		with load_service(PB) as (pb, frappe):
			frappe.get_meta.return_value = MagicMock(has_field=lambda _field: True)
			frappe.get_all.side_effect = lambda doctype, **_kw: (
				lines if doctype == "Sales Order Item" else items
			)
			missing = pb.missing_work_orders(["SO-1", "SO-2"], wos)
		self.assertEqual(list(missing), ["SO-1"])
		self.assertEqual(
			[(m["line"], m["item"], m["missing"]) for m in missing["SO-1"]], [("L2", "GRP-B", 1)]
		)

	def test_no_orders_reads_nothing(self):
		with load_service(PB) as (pb, frappe):
			self.assertEqual(pb.missing_work_orders([], []), {})
			frappe.get_all.assert_not_called()


class Stage(unittest.TestCase):
	def test_partly_covered_order_needs_work_orders_with_a_count(self):
		with load_service(STAGE) as (stage, _frappe):
			order = Record(docstatus=1, status="To Deliver and Bill", per_delivered=40)
			board = {
				"status": stage.pb.PEND_PROD,
				"work_orders": 3,
				"missing_work_orders": 1,
				"eta": None,
				"no_po": [],
			}
			result = stage.sales_order_stage(order, board)
			self.assertEqual(
				(result["ill_stage"], result["ill_waiting_on"], result["ill_stage_note"]),
				("Needs Work Orders", "Us", "1 build line without a Work Order · Partially Shipped (40%)"),
			)
			board["missing_work_orders"] = 2
			self.assertTrue(
				stage.sales_order_stage(order, board)["ill_stage_note"].startswith("2 build lines")
			)
			# Every line covered and none started: plain Pend-Prod, as before.
			board["missing_work_orders"] = 0
			self.assertEqual(stage.sales_order_stage(order, board)["ill_stage"], "Pend-Prod")

	def test_board_view_passes_the_check_to_the_status(self):
		with load_service(STAGE) as (stage, _frappe):
			orders = [Record(name="SO-1", status="To Deliver", ill_build_points=5)]
			wos = [wo("Completed", made=1, name="WO-1", sales_order="SO-1")]
			gap = {"SO-1": {"short": {"TAPE": 3}, "eta": None, "no_po": []}}
			with (
				patch.object(stage.pb, "open_orders", return_value=orders),
				patch.object(stage.pb, "work_orders_for", return_value=wos),
				patch.object(stage.pb, "shortages_for", return_value=gap),
				patch.object(stage.pb, "paint_jobs", return_value={}),
				patch.object(
					stage.pb, "missing_work_orders", return_value={"SO-1": [{"line": "L2"}]}
				) as check,
				patch.object(stage.build_points, "settings", return_value={}),
			):
				view = stage.board_view()
			check.assert_called_once_with(["SO-1"], wos)
			self.assertEqual(
				(view["SO-1"]["status"], view["SO-1"]["work_orders"], view["SO-1"]["missing_work_orders"]),
				(stage.pb.PEND_PROD, 1, 1),
			)


if __name__ == "__main__":
	unittest.main()
