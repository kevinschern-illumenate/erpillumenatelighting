"""Installed-site check of component availability against the real ERPNext schema.

Run with bench run-tests --module
illumenate_lighting.illumenate_lighting.api.test_availability_desk.

It mirrors the production shape in docs/COMPONENT_AVAILABILITY_PDR_2026_12.md 3.3:

- A non-stock group Item is a Product Bundle of run Items.
- Each run Item has a submitted BOM of profile, tape and a non-stock leader.
- The black profile can be painted from silver.

Bins, an open Purchase Order and a Material Request are inserted directly, so the
SQL in ``availability.supply`` runs against the real tables. Every record has a unique
prefix and is deleted afterwards.
"""

from unittest.mock import patch

import frappe

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe v15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase

from illumenate_lighting.illumenate_lighting.api.availability import document

SCOPE = "illumenate_lighting.illumenate_lighting.api.availability.scope"


class TestAvailabilityDocument(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.prefix = "AV-" + frappe.generate_hash(length=8)
		self.inserted = []

	def tearDown(self):
		for doc in reversed(self.inserted):
			for table in doc.meta.get_table_fields():
				frappe.db.delete(table.options, {"parent": doc.name, "parenttype": doc.doctype})
			frappe.db.delete(doc.doctype, {"name": doc.name})
		for attr in ("_ill_portal_warehouses", "_ill_fg_warehouses"):
			if hasattr(frappe.local, attr):
				delattr(frappe.local, attr)
		super().tearDown()

	def insert(self, values):
		doc = frappe.get_doc(values)
		doc.db_insert()
		for table in doc.meta.get_table_fields():
			for row in doc.get(table.fieldname) or []:
				row.db_insert()
		self.inserted.append(doc)
		return doc

	def item(self, suffix, stock=1, default_bom=None, uom="Nos"):
		code = f"{self.prefix}-{suffix}"
		self.insert(
			{
				"doctype": "Item",
				"name": code,
				"item_code": code,
				"item_name": f"Availability {suffix}",
				"stock_uom": uom,
				"is_stock_item": stock,
				"default_bom": default_bom,
			}
		)
		return code

	def bom(self, item, rows):
		name = f"BOM-{item}"
		self.insert(
			{
				"doctype": "BOM",
				"name": name,
				"item": item,
				"quantity": 1,
				"is_active": 1,
				"is_default": 1,
				"docstatus": 1,
				"items": [
					{
						"item_code": code,
						"item_name": code,
						"qty": qty,
						"stock_qty": qty,
						"stock_uom": "Nos",
						"uom": "Nos",
						"conversion_factor": 1,
					}
					for code, qty in rows
				],
			}
		)
		return name

	def bin(self, warehouse, item, actual, reserved=0, reserved_prod=0):
		self.insert(
			{
				"doctype": "Bin",
				"name": f"{self.prefix}-{len(self.inserted)}",
				"warehouse": warehouse,
				"item_code": item,
				"actual_qty": actual,
				"reserved_qty": reserved,
				"reserved_qty_for_production": reserved_prod,
			}
		)

	def test_group_bundle_is_checked_from_raw_materials_and_supply(self):
		p = self.prefix
		stores = self.insert(
			{"doctype": "Warehouse", "name": f"{p}-Stores", "warehouse_name": f"{p}-Stores", "is_group": 0}
		).name
		elsewhere = self.insert(
			{"doctype": "Warehouse", "name": f"{p}-Else", "warehouse_name": f"{p}-Else", "is_group": 0}
		).name

		silver = self.item("CH-SV")
		black = self.item("CH-BK", default_bom=f"BOM-{p}-CH-BK")
		self.bom(black, [(silver, 1)])
		tape = self.item("TAPE", uom="Inch")
		leader = self.item("LEAD", stock=0, uom="Inch")
		lens = self.item("LNS")
		run = self.item("RUN", default_bom=f"BOM-{p}-RUN")
		self.bom(run, [(black, 1), (tape, 47.24), (leader, 12), (lens, 1)])
		group = self.item("GRP", stock=0)
		self.insert(
			{
				"doctype": "Product Bundle",
				"name": group,
				"new_item_code": group,
				"items": [{"item_code": run, "qty": 12}],
			}
		)
		driver = self.item("DRIVER")

		self.bin(stores, black, 5)
		self.bin(stores, silver, 20)
		self.bin(stores, tape, 1000, reserved=100, reserved_prod=50)
		self.bin(elsewhere, tape, 100000)  # outside the scope: never counted
		self.bin(stores, lens, 4)

		po = self.insert(
			{
				"doctype": "Purchase Order",
				"name": f"{p}-PO",
				"supplier": f"{p}-Supplier",
				"docstatus": 1,
				"status": "To Receive and Bill",
				"transaction_date": "2026-12-01",
				"schedule_date": "2026-12-20",
				"items": [
					{
						"item_code": lens,
						"qty": 10,
						"received_qty": 0,
						"stock_qty": 10,
						"schedule_date": "2026-12-18",
						"conversion_factor": 1,
					}
				],
			}
		)
		self.insert(
			{
				"doctype": "Material Request",
				"name": f"{p}-MR",
				"material_request_type": "Purchase",
				"docstatus": 1,
				"status": "Pending",
				"schedule_date": "2027-01-04",
				"transaction_date": "2026-12-01",
				"items": [
					{
						"item_code": driver,
						"qty": 2,
						"stock_qty": 2,
						"ordered_qty": 0,
						"schedule_date": "2027-01-04",
						"conversion_factor": 1,
						"uom": "Nos",
						"stock_uom": "Nos",
					}
				],
			}
		)

		quote = frappe._dict(
			doctype="Quotation",
			name=f"{p}-Q",
			docstatus=0,
			items=[
				frappe._dict(
					name=f"{p}-r1",
					idx=1,
					item_code=group,
					qty=1,
					stock_qty=1,
					conversion_factor=1,
					ill_configured_group="G",
				),
				frappe._dict(
					name=f"{p}-r2", idx=2, item_code=driver, qty=2, stock_qty=2, conversion_factor=1
				),
			],
		)
		configured = {"Stock": [stores], "Finished Goods": []}
		with patch(f"{SCOPE}._configured", side_effect=lambda role: configured[role]):
			result = document.evaluate(quote, today="2026-12-03")

		self.assertEqual(result["availability"], "known")
		self.assertEqual(result["scope"]["warehouses"], [stores])
		group_line, driver_line = result["lines"]
		parts = {c["item_code"]: c for c in group_line["components"]}
		# 1000 on hand - 150 reserved = 850 free; 12 runs need 566.88 in.
		self.assertEqual(parts[tape]["free"], 850)
		self.assertEqual(parts[tape]["status"], "available")
		# 5 black on hand, 7 painted from silver.
		self.assertEqual(parts[black]["made_from"]["qty"], 7)
		self.assertEqual(parts[leader]["status"], "untracked")
		# 12 lenses needed, 4 on hand, 8 covered by the PO.
		self.assertEqual(parts[lens]["status"], "incoming")
		self.assertEqual(parts[lens]["cover"][0]["name"], po.name)
		self.assertEqual(parts[lens]["cover"][0]["eta"], "2026-12-18")
		self.assertEqual(group_line["status"], "incoming")
		self.assertEqual(group_line["units_ready"], 0)
		self.assertEqual(driver_line["status"], "requested")
		self.assertEqual(driver_line["eta"], "2027-01-04")
		self.assertEqual(result["summary"]["parts_eta"], "2027-01-04")
		self.assertIn(leader, [w.get("item_code") for w in result["warnings"]])

	def test_nothing_configured_is_unknown(self):
		quote = frappe._dict(doctype="Quotation", name="Q", docstatus=0, items=[])
		with (
			patch(f"{SCOPE}._configured", return_value=[]),
			patch.dict(frappe.conf, {"ill_portal_stock_company": self.prefix}),
		):
			result = document.evaluate(quote)
		self.assertEqual(result["availability"], "unknown")

	def test_queue_and_report_sql_run_on_the_real_schema(self):
		"""Open-order, Work Order reservation and report queries are valid SQL here."""
		from illumenate_lighting.illumenate_lighting.api.availability import supply
		from illumenate_lighting.illumenate_lighting.report.order_buildability import order_buildability

		self.assertIsInstance(document.open_orders(), list)
		order = frappe._dict(
			doctype="Sales Order",
			name=self.prefix,
			docstatus=1,
			status="To Deliver",
			items=[],
			packed_items=[],
		)
		self.assertEqual(supply.own_reservations_for([order], ["Stores - X"]), {})
		columns, data, _message, _chart, summary = order_buildability.execute(
			{"hide_ready": 1, "from_date": "2026-01-01", "to_date": "2027-12-31"}
		)
		self.assertTrue(columns)
		self.assertIsInstance(data, list)
		self.assertEqual(len(summary), 4)

	def test_production_board_comparison_runs_on_the_real_schema(self):
		"""Both shortage rules and the comparison report run against real tables."""
		from illumenate_lighting.illumenate_lighting.api import production_board as pb
		from illumenate_lighting.illumenate_lighting.report.production_board_comparison import (
			production_board_comparison as comparison,
		)

		columns, rows, _message, _chart, _summary = comparison.execute({"only_differences": 0})
		self.assertTrue(columns)
		self.assertIsInstance(rows, list)
		self.assertIsInstance(pb.shortages_for([], [], pb.MODE_ENGINE), dict)
