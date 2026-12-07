"""Component availability engine: pure allocation and verdict rules (no Frappe)."""

import unittest
from datetime import date

from illumenate_lighting.illumenate_lighting.api.availability import engine
from illumenate_lighting.illumenate_lighting.api.availability.eta import eta, late_flags

TODAY = date(2026, 12, 3)


def part(item, qty, stock=True, make_from=None, uom="Ea", whole=False):
	return {
		"item_code": item,
		"item_name": item,
		"qty": qty,
		"uom": uom,
		"stock": stock,
		"children": [],
		"make_from": make_from,
		"whole": whole,
	}


def built(item, qty, children, stock=True, source="pinned_bom"):
	return {
		"item_code": item,
		"item_name": item,
		"qty": qty,
		"stock": stock,
		"children": children,
		"source": source,
		"source_ref": f"BOM-{item}",
	}


def line(key, idx, tree, qty=None, kind="bom"):
	return {"key": key, "idx": idx, "item_code": tree["item_code"], "qty": qty or tree["qty"], "kind": kind, "tree": tree}


def ra03_run(runs):
	"""The production RA03 run BOM (docs PDR 3.3), for ``runs`` runs."""
	return built(
		"RA03-RUN",
		runs,
		[
			part("CH-RA03-BK", 1 * runs),
			part("LNS-RAXX-WH-WH", 1 * runs),
			part("EC-RA03-BK-HO", 2 * runs),
			part("EC-RA03-BK-NO", 2 * runs),
			part("ACC-RA03-MC", 4 * runs),
			part("TAPE-DW", 47.244094488 * runs, uom="Inch"),
			part("FML-2C-BK", 12.007874016 * runs, uom="Inch"),
		],
	)


def ra03_group():
	return built("RA03-GRP", 1, [ra03_run(12)], stock=False, source="bundle")


RA03_FREE = {
	"CH-RA03-BK": 357,
	"LNS-RAXX-WH-WH": 640,
	"EC-RA03-BK-HO": 832,
	"EC-RA03-BK-NO": 832,
	"ACC-RA03-MC": 116,
	"TAPE-DW": 6974.346,
	"FML-2C-BK": 25296.936,
}


def po(name, qty, when, mine=False):
	return {
		"doctype": "Purchase Order",
		"name": name,
		"qty": qty,
		"eta": when,
		"eta_source": "line",
		"for_this_order": mine,
	}


class Verdicts(unittest.TestCase):
	def run_one(self, tree, **pools):
		result = engine.evaluate([line("L1", 1, tree)], engine.Pools(today=TODAY, **pools))
		return result["lines"][0], result

	def test_linear_group_with_every_part_on_the_shelf_is_ready_to_build(self):
		res, result = self.run_one(ra03_group(), free=RA03_FREE)
		self.assertEqual(res["status"], "buildable")
		self.assertEqual(res["units_ready"], 1)
		self.assertEqual(len(res["components"]), 7)
		tape = next(r for r in res["components"] if r["item_code"] == "TAPE-DW")
		self.assertAlmostEqual(tape["need"], 566.929134, places=4)
		self.assertEqual(tape["path"], ["RA03-GRP", "RA03-RUN"])
		self.assertEqual(result["shortages"], [])
		self.assertEqual(result["summary"]["buildable"], 1)

	def test_tape_never_received_and_non_stock_leader(self):
		tree = built(
			"TAPE-GRP",
			1,
			[
				built("RUN-A", 1, [part("TAPE-TW", 187.48, uom="Inch"), part("FML-3C-GR", 15, stock=False)]),
				built("RUN-B", 1, [part("TAPE-TW", 187.48, uom="Inch"), part("FML-3C-GR", 15, stock=False)]),
			],
			stock=False,
			source="bundle",
		)
		res, result = self.run_one(tree, free={})
		self.assertEqual(res["status"], "short")
		self.assertEqual(result["shortages"][0]["item_code"], "TAPE-TW")
		self.assertAlmostEqual(result["shortages"][0]["short"], 374.96)
		leader = [r for r in res["components"] if r["item_code"] == "FML-3C-GR"]
		self.assertTrue(all(r["status"] == "untracked" for r in leader))
		self.assertTrue(any(n["code"] == "untracked_component" for n in res["notes"]))

		res, _result = self.run_one(
			tree, free={}, incoming={"TAPE-TW": [po("PO-1", 400, "2026-12-18")]}
		)
		self.assertEqual(res["status"], "incoming")
		self.assertEqual(res["eta"], "2026-12-18")
		self.assertFalse(res["overdue"])

	def test_shared_component_is_allocated_in_line_order(self):
		lines = [
			line("L1", 1, built("A", 1, [part("TAPE", 100)])),
			line("L2", 2, built("B", 1, [part("TAPE", 100)])),
		]
		pools = engine.Pools(free={"TAPE": 150}, incoming={"TAPE": [po("PO-9", 60, "2026-12-20")]}, today=TODAY)
		result = engine.evaluate(lines, pools)
		first, second = result["lines"]
		self.assertEqual(first["status"], "buildable")
		self.assertEqual(second["status"], "incoming")
		self.assertEqual(second["components"][0]["short"], 50)
		self.assertEqual(second["components"][0]["cover"][0]["qty"], 50)
		self.assertEqual(len(result["shortages"]), 1)
		self.assertEqual(result["shortages"][0]["short"], 50)

	def test_supply_rows_are_claimed_once_across_lines(self):
		lines = [
			line("L1", 1, built("A", 1, [part("LENS", 10)])),
			line("L2", 2, built("B", 1, [part("LENS", 10)])),
		]
		pools = engine.Pools(
			free={},
			incoming={"LENS": [po("PO-early", 12, "2026-12-10"), po("PO-late", 20, "2027-01-15")]},
			today=TODAY,
		)
		first, second = engine.evaluate(lines, pools)["lines"]
		self.assertEqual(first["eta"], "2026-12-10")
		# Line 2 gets the 2 left on the early PO and 8 from the late one.
		self.assertEqual([c["name"] for c in second["components"][0]["cover"]], ["PO-early", "PO-late"])
		self.assertEqual(second["eta"], "2027-01-15")

	def test_earmarked_purchase_order_is_claimed_first(self):
		pools = engine.Pools(
			free={},
			incoming={"LENS": [po("PO-open", 10, "2026-12-05"), po("PO-mine", 10, "2026-12-20", mine=True)]},
			today=TODAY,
		)
		res = engine.evaluate([line("L1", 1, built("A", 1, [part("LENS", 10)]))], pools)["lines"][0]
		self.assertEqual(res["components"][0]["cover"][0]["name"], "PO-mine")
		self.assertTrue(res["components"][0]["cover"][0]["for_this_order"])

	def test_finished_stock_is_used_before_building(self):
		tree = built("CFG-ITEM", 5, [part("PROFILE", 5), part("TAPE", 500)])
		res, _ = self.run_one(tree, free={"PROFILE": 10, "TAPE": 1000}, finished={"CFG-ITEM": 2})
		self.assertEqual(res["finished"], [{"item_code": "CFG-ITEM", "qty": 2.0, "label": "CFG-ITEM"}])
		self.assertEqual(res["components"][0]["need"], 3)
		self.assertEqual(res["status"], "buildable")

	def test_whole_line_from_finished_stock_ships(self):
		res, _ = self.run_one(built("CFG-ITEM", 2, [part("PROFILE", 2)]), finished={"CFG-ITEM": 3})
		self.assertEqual(res["status"], "in_stock")
		self.assertEqual(res["components"], [])

	def test_plain_stock_line_ships_from_stock(self):
		res, _ = self.run_one(part("DRIVER", 1), free={"DRIVER": 104})
		self.assertEqual(res["status"], "in_stock")
		self.assertEqual(res["units_ready"], 1)

	def test_plain_line_made_from_a_sub_assembly_is_buildable(self):
		black = part("CH-RA03-BK", 2, make_from=[part("CH-RA03-SV", 1)], whole=True)
		res, _ = self.run_one(black, free={"CH-RA03-SV": 5})
		self.assertEqual(res["status"], "buildable")

	def test_non_stock_line_with_no_structure_is_untracked(self):
		res, result = self.run_one(part("SHIPPING", 1, stock=False))
		self.assertEqual(res["status"], "untracked")
		self.assertIsNone(result["summary"]["est_ship"] if result["summary"]["short"] else None)

	def test_sub_assembly_is_made_from_its_own_bom_when_short(self):
		black = part("CH-RA03-BK", 12, make_from=[part("CH-RA03-SV", 1)], whole=True)
		res, _ = self.run_one(built("RUN", 12, [black]), free={"CH-RA03-BK": 0, "CH-RA03-SV": 20})
		self.assertEqual(res["status"], "buildable")
		self.assertEqual(res["components"][0]["made_from"]["qty"], 12)
		self.assertEqual(res["components"][0]["made_from"]["items"], [{"item_code": "CH-RA03-SV", "qty": 12.0}])

	def test_whole_sub_assemblies_round_down(self):
		black = part("CH", 3, make_from=[part("SV", 2)], whole=True)
		res, _ = self.run_one(built("RUN", 3, [black]), free={"SV": 5})
		self.assertEqual(res["components"][0]["made_from"]["qty"], 2)
		self.assertEqual(res["status"], "short")

	def test_overdue_purchase_order_is_flagged(self):
		res, result = self.run_one(
			built("A", 1, [part("LENS", 5)]), incoming={"LENS": [po("PO-67", 5, "2026-11-27")]}
		)
		self.assertEqual(res["status"], "incoming")
		self.assertTrue(res["overdue"])
		self.assertTrue(result["summary"]["overdue"])

	def test_material_request_only_is_requested_not_ordered(self):
		mr = {"doctype": "Material Request", "name": "MR-31", "qty": 5, "eta": "2027-01-04", "eta_source": "requested by"}
		res, _ = self.run_one(built("A", 1, [part("LENS", 5)]), requested={"LENS": [mr]})
		self.assertEqual(res["status"], "requested")
		self.assertEqual(res["eta"], "2027-01-04")

	def test_purchase_orders_are_claimed_before_material_requests(self):
		mr = {"doctype": "Material Request", "name": "MR", "qty": 5, "eta": "2026-12-04", "for_this_order": True}
		res, _ = self.run_one(
			built("A", 1, [part("LENS", 5)]),
			incoming={"LENS": [po("PO", 5, "2026-12-30")]},
			requested={"LENS": [mr]},
		)
		self.assertEqual(res["components"][0]["cover"][0]["doctype"], "Purchase Order")

	def test_partial_cover_is_short_with_cover_listed(self):
		res, result = self.run_one(
			built("A", 1, [part("LENS", 10)]), free={"LENS": 2}, incoming={"LENS": [po("PO", 3, "2026-12-30")]}
		)
		self.assertEqual(res["status"], "short")
		self.assertEqual(res["components"][0]["short"], 8)
		self.assertEqual(result["shortages"][0]["uncovered"], 5)
		self.assertIsNone(result["summary"]["parts_eta"])
		self.assertIsNone(result["summary"]["est_ship"])

	def test_units_ready_counts_whole_units_buildable_now(self):
		tree = built("KIT", 10, [part("PROFILE", 10), part("LENS", 10)], stock=False)
		res, _ = self.run_one(tree, free={"PROFILE": 10, "LENS": 7}, incoming={"LENS": [po("PO", 3, "2027-01-04")]})
		self.assertEqual(res["status"], "incoming")
		self.assertEqual(res["units_ready"], 7)

	def test_started_work_order_for_this_order_covers_the_built_item(self):
		wo = {
			"doctype": "Work Order",
			"name": "WO-1",
			"qty": 12,
			"eta": "2026-12-08",
			"for_this_order": True,
			"started": True,
		}
		tree = built("GRP", 1, [ra03_run(12)], stock=False, source="bundle")
		res, _ = self.run_one(tree, free={}, in_production={"RA03-RUN": [wo]})
		self.assertEqual(res["status"], "in_production")
		self.assertEqual(res["components"], [])
		self.assertEqual(res["eta"], "2026-12-08")

	def test_unstarted_or_other_orders_work_orders_do_not_cover_the_built_item(self):
		for wo in (
			{"doctype": "Work Order", "name": "WO", "qty": 12, "for_this_order": True, "started": False},
			{"doctype": "Work Order", "name": "WO", "qty": 12, "for_this_order": False, "started": True},
		):
			res, _ = self.run_one(ra03_group(), free=RA03_FREE, in_production={"RA03-RUN": [wo]})
			self.assertEqual(res["status"], "buildable")
			self.assertEqual(len(res["components"]), 7)

	def test_line_without_structure_is_unknown(self):
		res = engine.allocate_line({"key": "L", "idx": 1, "qty": 1, "tree": None}, engine.Pools(today=TODAY))
		self.assertEqual(res["status"], "unknown")

	def test_summary_estimates_ship_after_parts_plus_build_days(self):
		lines = [line("L1", 1, built("A", 1, [part("LENS", 5)]))]
		pools = engine.Pools(incoming={"LENS": [po("PO", 5, "2026-12-18")]}, today=TODAY)
		summary = engine.evaluate(lines, pools, build_days=3)["summary"]
		self.assertEqual(summary["parts_eta"], "2026-12-18")
		self.assertEqual(summary["est_ship"], "2026-12-23")  # Fri 18 + 3 business days
		ready = engine.evaluate(lines, engine.Pools(free={"LENS": 5}, today=TODAY), build_days=3)["summary"]
		self.assertIsNone(ready["parts_eta"])
		self.assertEqual(ready["est_ship"], "2026-12-08")


class EtaRule(unittest.TestCase):
	def test_precedence_line_then_po_then_required_by_then_lead(self):
		self.assertEqual(eta({"ill_eta": "2026-12-10"}, {"ill_eta": "2026-12-11"}, 5), (date(2026, 12, 10), "line"))
		self.assertEqual(eta({}, {"ill_eta": "2026-12-11"}, 5), (date(2026, 12, 11), "po"))
		self.assertEqual(eta({"schedule_date": "2026-12-12"}, {}, 5), (date(2026, 12, 12), "required by"))
		self.assertEqual(eta({}, {"transaction_date": "2026-12-01"}, 5), (date(2026, 12, 6), "lead time"))
		self.assertEqual(eta({}, {}, None), (None, "none"))

	def test_purchasing_board_uses_the_shared_rule(self):
		from test_services import ROOT, load_service

		with load_service(ROOT + ".api.purchasing_board") as (board, _frappe):
			self.assertIs(board.eta.__module__, eta.__module__)
		self.assertEqual(late_flags("2026-11-27", None, TODAY)["overdue"], True)


if __name__ == "__main__":
	unittest.main()
