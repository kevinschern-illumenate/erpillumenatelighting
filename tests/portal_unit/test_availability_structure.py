"""Exploding Quotation / Sales Order lines into demand trees, and document evaluation."""

import unittest
from datetime import date
from unittest.mock import patch

from test_services import ROOT, Record, load_service

STRUCTURE = ROOT + ".api.availability.structure"
DOCUMENT = ROOT + ".api.availability.document"

ITEMS = {
	"GRP": dict(item_name="Linear group (12 runs)", is_stock_item=0, default_bom=None, stock_uom="Ea"),
	"RUN": dict(item_name="RA03 run 48in", is_stock_item=1, default_bom="BOM-RUN", stock_uom="Ea"),
	"CH-BK": dict(item_name="Profile black", is_stock_item=1, default_bom="BOM-CH", stock_uom="Ea"),
	"CH-SV": dict(item_name="Profile silver", is_stock_item=1, default_bom=None, stock_uom="Ea"),
	"TAPE": dict(item_name="Tape", is_stock_item=1, default_bom=None, stock_uom="Inch"),
	"LEAD": dict(item_name="Leader", is_stock_item=0, default_bom=None, stock_uom="Inch"),
	"DRIVER": dict(item_name="Driver", is_stock_item=1, default_bom=None, stock_uom="Ea"),
	"OTHER": dict(item_name="Other configured", is_stock_item=1, default_bom="BOM-OTHER", stock_uom="Ea"),
	"CFG-NOBOM": dict(item_name="Configured, no BOM yet", is_stock_item=1, default_bom=None, stock_uom="Ea"),
	"EC": dict(item_name="Endcap", is_stock_item=1, default_bom=None, stock_uom="Ea"),
	"LNS": dict(item_name="Lens", is_stock_item=1, default_bom=None, stock_uom="Ea"),
}
BUNDLES = {"GRP": [("RUN", 12)]}
BOMS = {
	"BOM-RUN": dict(item="RUN", quantity=1, docstatus=1, is_active=1),
	"BOM-CH": dict(item="CH-BK", quantity=1, docstatus=1, is_active=1),
	"BOM-OTHER": dict(item="OTHER", quantity=1, docstatus=1, is_active=1),
	"BOM-DRAFT": dict(item="RUN", quantity=1, docstatus=0, is_active=1),
}
BOM_ROWS = {
	"BOM-RUN": [("CH-BK", 1, "Ea"), ("TAPE", 47.24, "Inch"), ("LEAD", 12, "Inch")],
	"BOM-CH": [("CH-SV", 1, "Ea")],
	"BOM-OTHER": [("EC", 2, "Ea")],
}


def fake_get_all(calls):
	def get_all(doctype, filters=None, fields=None, **kwargs):
		calls.append(doctype)
		names = (filters or {}).get("name", ["in", []])[1] if "name" in (filters or {}) else None
		if doctype == "Item":
			return [Record(name=n, **ITEMS[n]) for n in names if n in ITEMS]
		if doctype == "Product Bundle":
			return [Record(name=c, new_item_code=c) for c in filters["new_item_code"][1] if c in BUNDLES]
		if doctype == "Product Bundle Item":
			return [Record(parent=p, item_code=i, qty=q) for p in filters["parent"][1] for i, q in BUNDLES[p]]
		if doctype == "BOM":
			return [Record(name=n, **BOMS[n]) for n in names if n in BOMS]
		if doctype == "BOM Item":
			return [
				Record(parent=b, item_code=i, item_name=i, stock_qty=q, stock_uom=u)
				for b in filters["parent"][1]
				for i, q, u in BOM_ROWS.get(b, [])
			]
		raise AssertionError(doctype)

	return get_all


class Doc(Record):
	pass


def doc(rows, doctype="Quotation", **extra):
	items = [Record(name=f"row{i}", idx=i, **row) for i, row in enumerate(rows, 1)]
	return Doc(doctype=doctype, name="DOC-1", docstatus=extra.pop("docstatus", 0), items=items, **extra)


class Explode(unittest.TestCase):
	def explode(self, rows, doctype="Quotation"):
		with load_service(STRUCTURE) as (structure, frappe):
			calls = []
			frappe.get_all.side_effect = fake_get_all(calls)
			frappe._dict = Record
			lines, _catalog = structure.explode(doc(rows, doctype))
			return lines, calls, structure

	def test_group_bundle_explodes_to_runs_then_each_run_bom(self):
		lines, calls, _s = self.explode([dict(item_code="GRP", qty=1, stock_qty=1, ill_configured_group="G1")])
		tree = lines[0]["tree"]
		self.assertEqual(lines[0]["kind"], "group")
		self.assertEqual(tree["source"], "bundle")
		run = tree["children"][0]
		self.assertEqual((run["item_code"], run["qty"], run["source"]), ("RUN", 12, "default_bom"))
		parts = {c["item_code"]: c for c in run["children"]}
		self.assertAlmostEqual(parts["TAPE"]["qty"], 566.88)
		self.assertFalse(parts["LEAD"]["stock"])
		# Black profile stays a component; silver is only its make-from BOM.
		self.assertEqual(parts["CH-BK"]["children"], [])
		self.assertEqual(parts["CH-BK"]["make_from"][0]["item_code"], "CH-SV")
		self.assertTrue(parts["CH-BK"]["whole"])
		# Batched: a handful of queries per level, not per line.
		self.assertLessEqual(len(calls), 16)

	def test_query_count_does_not_grow_with_lines(self):
		_lines, one, _s = self.explode([dict(item_code="GRP", qty=1, stock_qty=1)])
		_lines, many, _s = self.explode([dict(item_code="GRP", qty=1, stock_qty=1)] * 40)
		self.assertEqual(len(one), len(many))

	def test_pinned_bom_wins_when_it_belongs_to_the_item(self):
		lines, _c, _s = self.explode([dict(item_code="RUN", qty=2, stock_qty=2, ill_bom="BOM-RUN")])
		self.assertEqual(lines[0]["tree"]["source"], "pinned_bom")
		self.assertEqual(lines[0]["warnings"], [])

	def test_pinned_bom_of_another_item_falls_back_with_a_warning(self):
		lines, _c, _s = self.explode([dict(item_code="OTHER", qty=1, stock_qty=1, ill_bom="BOM-RUN")])
		tree = lines[0]["tree"]
		self.assertEqual((tree["source"], tree["source_ref"]), ("default_bom", "BOM-OTHER"))
		self.assertEqual(lines[0]["warnings"][0]["code"], "pinned_bom_other_item")

	def test_draft_pinned_bom_is_not_used(self):
		lines, _c, _s = self.explode([dict(item_code="RUN", qty=1, stock_qty=1, ill_bom="BOM-DRAFT")])
		self.assertEqual(lines[0]["tree"]["source"], "default_bom")
		self.assertEqual(lines[0]["warnings"][0]["code"], "pinned_bom_unusable")

	def test_plain_stock_line_is_a_component(self):
		lines, _c, _s = self.explode([dict(item_code="DRIVER", qty=3, stock_qty=3)])
		self.assertEqual(lines[0]["kind"], "stock")
		self.assertEqual(lines[0]["tree"]["children"], [])

	def test_sales_order_nets_off_delivered_and_skips_finished_rows(self):
		rows = [
			dict(item_code="DRIVER", qty=5, stock_qty=5, conversion_factor=1, delivered_qty=2),
			dict(item_code="DRIVER", qty=1, stock_qty=1, conversion_factor=1, delivered_qty=1),
		]
		lines, _c, _s = self.explode(rows, doctype="Sales Order")
		self.assertEqual([line["qty"] for line in lines], [3])

	def test_configured_line_without_bom_uses_its_snapshot(self):
		with load_service(STRUCTURE) as (structure, frappe):
			frappe.get_all.side_effect = fake_get_all([])
			with patch.object(structure, "snapshot_components", return_value=[("TAPE", 100, "Inch"), ("LEAD", 10, "Inch")]):
				lines, _cat = structure.explode(doc([dict(item_code="CFG-NOBOM", qty=2, stock_qty=2, ill_configured_tape_neon="T1")]))
		tree = lines[0]["tree"]
		self.assertEqual(tree["source"], "snapshot")
		self.assertEqual([(c["item_code"], c["qty"]) for c in tree["children"]], [("TAPE", 200), ("LEAD", 20)])
		self.assertEqual(lines[0]["warnings"][0]["code"], "estimated_from_configuration")

	def test_kit_lines_are_grouped_into_one_kit(self):
		rows = [
			dict(item_code="LNS", qty=10, stock_qty=10, ill_kit_key="K1", ill_kit_template="KIT-SH01", ill_kit_qty=10),
			dict(item_code="EC", qty=20, stock_qty=20, ill_kit_key="K1", ill_kit_template="KIT-SH01", ill_kit_qty=10),
			dict(item_code="DRIVER", qty=1, stock_qty=1),
		]
		lines, _c, _s = self.explode(rows)
		self.assertEqual([line["kind"] for line in lines], ["kit", "stock"])
		kit = lines[0]
		self.assertEqual((kit["qty"], kit["rows"], kit["item_name"]), (10, ["row1", "row2"], "Kit: KIT-SH01"))
		self.assertEqual([c["item_code"] for c in kit["tree"]["children"]], ["LNS", "EC"])


class Evaluate(unittest.TestCase):
	def test_quotation_end_to_end_with_scope_supply_and_warnings(self):
		with load_service(DOCUMENT) as (document, frappe):
			frappe._dict = Record
			frappe.get_all.side_effect = fake_get_all([])
			frappe.db.get_single_value.return_value = 3
			free = {"CH-BK": 5, "CH-SV": 20, "TAPE": 1000, "DRIVER": 0}
			with (
				patch.object(document.scope, "stock_warehouses", return_value=["Stores - ilL"]),
				patch.object(document.scope, "finished_goods_warehouses", return_value=[]),
				patch.object(
					document.supply, "bins", return_value={k: {"actual": v, "reserved": 0} for k, v in free.items()}
				),
				patch.object(
					document.supply,
					"incoming",
					return_value={
						"DRIVER": [
							{"doctype": "Purchase Order", "name": "PO-1", "qty": 1, "eta": "2026-12-18", "eta_source": "line"},
							{"doctype": "Purchase Order", "name": "PO-OTHER", "qty": 9, "eta": "2026-12-04", "sales_order": "SO-X"},
						]
					},
				),
				patch.object(document.supply, "requested", return_value={}),
				patch.object(document.supply, "in_production", return_value={}),
			):
				result = document.evaluate(
					doc([dict(item_code="GRP", qty=1, stock_qty=1, ill_configured_group="G"), dict(item_code="DRIVER", qty=1, stock_qty=1)]),
					today=date(2026, 12, 3),
				)
		self.assertEqual(result["availability"], "known")
		group, driver = result["lines"]
		self.assertEqual(group["status"], "buildable")  # 5 black + 7 made from silver
		black = next(c for c in group["components"] if c["item_code"] == "CH-BK")
		self.assertEqual((black["on_hand"], black["free"], black["made_from"]["qty"]), (5, 5, 7))
		# PO-OTHER is promised to another order, so only PO-1 covers the driver.
		self.assertEqual(driver["status"], "incoming")
		self.assertEqual(driver["components"][0]["cover"][0]["name"], "PO-1")
		self.assertEqual(result["summary"]["parts_eta"], "2026-12-18")
		self.assertEqual([w["code"] for w in result["warnings"]], ["untracked_component"])
		self.assertEqual(result["warnings"][0]["item_name"], "Leader")

	def test_missing_scope_is_unknown_with_no_numbers(self):
		with load_service(DOCUMENT) as (document, frappe):
			frappe.get_all.side_effect = fake_get_all([])
			with patch.object(document.scope, "stock_warehouses", side_effect=document.scope.StockScopeUnavailable("x")):
				result = document.evaluate(doc([dict(item_code="DRIVER", qty=1, stock_qty=1)]))
		self.assertEqual(result["availability"], "unknown")
		self.assertEqual(result["lines"][0]["status"], "unknown")
		self.assertEqual(result["lines"][0]["components"], [])
		self.assertIsNone(result["scope"])

	def test_sales_order_lines_are_allocated_by_delivery_date(self):
		with load_service(DOCUMENT) as (document, frappe):
			order = doc(
				[
					dict(item_code="DRIVER", qty=1, stock_qty=1, delivery_date="2027-01-10"),
					dict(item_code="DRIVER", qty=1, stock_qty=1, delivery_date="2026-12-10"),
				],
				doctype="Sales Order",
			)
			frappe.utils.getdate = lambda value=None: date.fromisoformat(str(value)[:10]) if value else date(2026, 12, 3)
			document.getdate = frappe.utils.getdate
			lines = [dict(key=r.name, idx=r.idx, delivery_date=r.delivery_date) for r in order["items"]]
			self.assertEqual([line["idx"] for line in sorted(lines, key=document._line_key(order, 0, "free"))], [2, 1])


class QueueBasis(unittest.TestCase):
	"""Every open order is allocated first, by due date; each claims its own earmarked supply."""

	def run_basis(self, basis):
		with load_service(DOCUMENT) as (document, frappe):
			frappe._dict = Record
			frappe.get_all.side_effect = fake_get_all([])
			frappe.db.get_single_value.return_value = 0
			frappe.db.sql.return_value = []
			frappe.utils.getdate = lambda value=None: date.fromisoformat(str(value)[:10]) if value else date(2026, 12, 3)
			document.getdate = frappe.utils.getdate
			order = Doc(
				doctype="Sales Order",
				name="SO-A",
				docstatus=1,
				status="To Deliver",
				delivery_date="2026-12-10",
				items=[Record(name="a1", idx=1, item_code="OTHER", qty=3, stock_qty=3, delivered_qty=0, warehouse="Stores - ilL")],
				packed_items=[],
			)
			quote = doc([dict(item_code="OTHER", qty=2, stock_qty=2)])
			with (
				patch.object(document, "open_orders", return_value=[order]),
				patch.object(document.scope, "stock_warehouses", return_value=["Stores - ilL"]),
				patch.object(document.scope, "finished_goods_warehouses", return_value=[]),
				patch.object(
					document.supply,
					"bins",
					return_value={"EC": {"actual": 4, "reserved": 0}, "OTHER": {"actual": 0, "reserved": 3}},
				),
				patch.object(
					document.supply,
					"incoming",
					return_value={
						"EC": [
							{"doctype": "Purchase Order", "name": "PO-A", "qty": 10, "eta": "2026-12-08", "sales_order": "SO-A"},
							{"doctype": "Purchase Order", "name": "PO-OPEN", "qty": 2, "eta": "2026-12-20"},
						]
					},
				),
				patch.object(document.supply, "requested", return_value={}),
				patch.object(document.supply, "in_production", return_value={}),
			):
				if basis == "all":
					return document.evaluate_open_orders(today=date(2026, 12, 3))
				return document.evaluate(quote, today=date(2026, 12, 3), basis=basis)

	def test_free_basis_ignores_demand_from_open_orders(self):
		result = self.run_basis("free")
		self.assertEqual(result["basis"], "free")
		self.assertEqual(result["lines"][0]["status"], "buildable")
		self.assertEqual(result["ahead"], [])

	def test_queue_basis_lets_earlier_orders_take_parts_first(self):
		result = self.run_basis("queue")
		self.assertEqual((result["basis"], result["ahead"]), ("queue", ["SO-A"]))
		line = result["lines"][0]
		ec = line["components"][0]
		# SO-A used the 4 free endcaps; its own PO-A is not ours to claim.
		self.assertEqual((ec["free"], ec["free_then"], ec["from_stock"]), (4, 0, 0))
		self.assertEqual([c["name"] for c in ec["cover"]], ["PO-OPEN"])
		self.assertEqual(line["status"], "short")

	def test_open_orders_claim_their_own_earmarked_supply(self):
		results = self.run_basis("all")
		_order, result = results["SO-A"]
		ec = result["lines"][0]["components"][0]
		self.assertEqual(ec["from_stock"], 4)
		self.assertEqual([(c["name"], c["for_this_order"]) for c in ec["cover"]], [("PO-A", True)])
		self.assertEqual(result["lines"][0]["status"], "incoming")

	def test_unknown_basis_is_refused(self):
		with load_service(DOCUMENT) as (document, frappe):
			frappe.throw.side_effect = ValueError("bad basis")
			with self.assertRaises(ValueError):
				document.evaluate(doc([]), basis="everything")


class OwnReservations(unittest.TestCase):
	def test_held_orders_and_supplier_deliveries_reserve_nothing(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, frappe):
			frappe.db.sql.return_value = []
			held = Record(name="SO-H", docstatus=1, status="On Hold", items=[Record(name="h1", item_code="DRIVER", qty=1, stock_qty=1)])
			drop = Record(
				name="SO-D",
				docstatus=1,
				status="To Deliver",
				items=[
					Record(name="d1", item_code="DRIVER", qty=2, stock_qty=2, delivered_by_supplier=1),
					Record(name="d2", item_code="GRP", qty=1, stock_qty=1),
				],
				packed_items=[
					Record(parent_detail_docname="d1", item_code="RUN", qty=4),
					Record(parent_detail_docname="d2", item_code="RUN", qty=12, parent_item="GRP"),
				],
			)
			own = supply.own_reservations_for([held, drop])
			sql, params = frappe.db.sql.call_args.args
		self.assertEqual(own, {"GRP": 1, "RUN": 12})
		self.assertEqual(params, ("SO-D",))
		# Started Work Orders keep their parts: they already cover the configured Item.
		self.assertIn("status = 'Not Started'", sql)

	def test_submitted_order_adds_back_its_lines_packed_items_and_work_orders(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, frappe):
			frappe.db.sql.return_value = [Record(item_code="TAPE", required_qty=566, transferred_qty=100)]
			order = Record(
				name="SO-1",
				docstatus=1,
				status="To Deliver and Bill",
				items=[
					Record(name="r1", item_code="DRIVER", qty=4, stock_qty=4, conversion_factor=1, delivered_qty=1),
					Record(name="r2", item_code="GRP", qty=1, stock_qty=1, conversion_factor=1, delivered_qty=0),
				],
				packed_items=[Record(parent_detail_docname="r2", item_code="RUN", qty=12)],
			)
			own = supply.own_reservations(order)
		self.assertEqual(own, {"DRIVER": 3, "GRP": 1, "RUN": 12, "TAPE": 466})

	def test_only_reservations_in_scope_are_added_back(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, frappe):
			frappe.db.sql.return_value = [
				Record(item_code="TAPE", required_qty=50, transferred_qty=0, source_warehouse="Stores - ilL"),
				Record(item_code="LENS", required_qty=9, transferred_qty=0, source_warehouse="WIP - ilL"),
			]
			order = Record(
				name="SO-1",
				docstatus=1,
				status="To Deliver",
				items=[
					Record(name="r1", item_code="DRIVER", qty=2, stock_qty=2, delivered_qty=0, warehouse="Stores - ilL"),
					Record(name="r2", item_code="CFG", qty=3, stock_qty=3, delivered_qty=0, warehouse="Finished Goods - ilL"),
				],
				packed_items=[Record(parent_detail_docname="r2", item_code="RUN", qty=4, warehouse="Finished Goods - ilL")],
			)
			own = supply.own_reservations(order, ["Stores - ilL"])
		self.assertEqual(own, {"DRIVER": 2, "TAPE": 50})

	def test_add_back_never_exceeds_what_is_reserved(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, _frappe):
			free = supply.free_stock({"A": {"actual": 10, "reserved": 4}, "B": {"actual": 3, "reserved": 5}}, {"A": 9})
		self.assertEqual(free, {"A": 10, "B": 0})

	def test_quotes_and_closed_orders_hold_nothing(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, frappe):
			self.assertEqual(supply.own_reservations(Record(name="Q", docstatus=0, status="Draft")), {})
			self.assertEqual(supply.own_reservations(Record(name="S", docstatus=1, status="Closed")), {})
			frappe.db.sql.assert_not_called()


class SupplyRows(unittest.TestCase):
	def test_purchase_order_rows_use_open_stock_qty_and_the_eta_rule(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, frappe):
			frappe.get_meta.return_value.has_field.return_value = True
			frappe.db.sql.return_value = [
				Record(
					parent="PO-1",
					item_code="TAPE",
					qty=10,
					received_qty=4,
					stock_qty=393.7,
					schedule_date="2026-12-18",
					sales_order="SO-1",
					ill_eta=None,
					po_ill_eta="2026-12-15",
					po_schedule_date="2026-12-20",
					transaction_date="2026-11-01",
				)
			]
			rows = supply.incoming(["TAPE"], "SO-1")["TAPE"]
		self.assertAlmostEqual(rows[0]["qty"], 236.22)
		self.assertEqual((str(rows[0]["eta"]), rows[0]["eta_source"]), ("2026-12-15", "po"))
		self.assertTrue(rows[0]["for_this_order"])

	def test_material_request_rows_exclude_what_is_already_ordered(self):
		with load_service(ROOT + ".api.availability.supply") as (supply, frappe):
			frappe.db.sql.return_value = [
				Record(parent="MR-1", item_code="LNS", stock_qty=10, qty=10, ordered_qty=10, schedule_date="2027-01-04", sales_order=None),
				Record(parent="MR-2", item_code="LNS", stock_qty=10, qty=10, ordered_qty=4, schedule_date="2027-01-04", sales_order=None),
			]
			rows = supply.requested(["LNS"])["LNS"]
		self.assertEqual([(r["name"], r["qty"]) for r in rows], [("MR-2", 6)])


if __name__ == "__main__":
	unittest.main()
