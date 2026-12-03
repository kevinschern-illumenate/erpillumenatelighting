"""Stock scope for availability: settings first, then the legacy ilL-Stores rule."""

import unittest

from test_services import ROOT, load_service

SCOPE = ROOT + ".api.availability.scope"


def routed(settings_rows, warehouses, legacy=()):
	"""frappe.get_all double answering the settings, usable-warehouse and legacy queries."""
	calls = []

	def get_all(doctype, filters=None, **kwargs):
		calls.append((doctype, filters))
		if doctype == "ilL-Child-Availability-Warehouse":
			return [row[0] for row in settings_rows if row[1] == filters["role"]]
		if "warehouse_name" in filters:
			return list(legacy)
		return [name for name in filters["name"][1] if name in warehouses]

	return get_all, calls


class Scope(unittest.TestCase):
	def test_settings_rows_win_over_the_legacy_warehouse(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.get_all.side_effect, calls = routed(
				[("Stores - ilL", "Stock"), ("Finished Goods - ilL", "Finished Goods")],
				{"Stores - ilL", "Finished Goods - ilL"},
				legacy=["ilL-Stores - ilL"],
			)
			self.assertEqual(scope.stock_warehouses(), ["Stores - ilL"])
			self.assertEqual(scope.finished_goods_warehouses(), ["Finished Goods - ilL"])
			self.assertFalse(any("warehouse_name" in (f or {}) for _d, f in calls))

	def test_disabled_or_group_settings_rows_are_dropped(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.get_all.side_effect, _calls = routed(
				[("Stores - ilL", "Stock"), ("Old - ilL", "Stock")], {"Stores - ilL"}
			)
			self.assertEqual(scope.stock_warehouses(), ["Stores - ilL"])

	def test_no_settings_falls_back_to_ilL_stores_in_the_portal_company(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.conf["ill_portal_stock_company"] = "Company A"
			frappe.get_all.side_effect, calls = routed([], set(), legacy=["ilL-Stores - A"])
			self.assertEqual(scope.stock_warehouses(), ["ilL-Stores - A"])
			legacy = calls[-1][1]
			self.assertEqual(legacy["warehouse_name"], "ilL-Stores")
			self.assertEqual(legacy["company"], "Company A")

	def test_nothing_configured_is_unavailable_not_all_warehouses(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.get_all.side_effect, _calls = routed([], set())
			with self.assertRaises(scope.StockScopeUnavailable):
				scope.stock_warehouses()
			frappe.db.sql.assert_not_called()

	def test_finished_goods_has_no_fallback(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.get_all.side_effect, _calls = routed([("Stores - ilL", "Stock")], {"Stores - ilL"})
			self.assertEqual(scope.finished_goods_warehouses(), [])

	def test_missing_child_table_before_migrate_is_not_an_error(self):
		with load_service(SCOPE) as (scope, frappe):
			missing = RuntimeError("Table 'tabilL-Child-Availability-Warehouse' doesn't exist")

			def get_all(doctype, filters=None, **kwargs):
				if doctype == "ilL-Child-Availability-Warehouse":
					raise missing
				return ["ilL-Stores - ilL"]

			frappe.get_all.side_effect = get_all
			frappe.db.is_table_missing.return_value = True
			self.assertEqual(scope.stock_warehouses(), ["ilL-Stores - ilL"])

	def test_other_settings_errors_propagate(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.get_all.side_effect = RuntimeError("database failure")
			frappe.db.is_table_missing.return_value = False
			with self.assertRaisesRegex(RuntimeError, "database failure"):
				scope.stock_warehouses()

	def test_scope_is_cached_per_request(self):
		with load_service(SCOPE) as (scope, frappe):
			frappe.get_all.side_effect, calls = routed([("Stores - ilL", "Stock")], {"Stores - ilL"})
			scope.stock_warehouses()
			count = len(calls)
			scope.stock_warehouses()
			self.assertEqual(len(calls), count)

	def test_free_qty_subtracts_every_erpnext_reservation(self):
		with load_service(SCOPE) as (scope, _frappe):
			for column in (
				"reserved_qty",
				"reserved_qty_for_production",
				"reserved_qty_for_production_plan",
				"reserved_qty_for_sub_contract",
			):
				self.assertIn(f"IFNULL({column}, 0)", scope.FREE_QTY_SQL)

	def test_portal_stock_sql_uses_the_shared_free_formula(self):
		with load_service(ROOT + ".api.pricing_utils") as (pricing, frappe):
			frappe.get_all.return_value = ["Stores - ilL"]
			sql, warehouses = pricing._available_qty_sql("%s")
			self.assertIn("reserved_qty_for_production", sql)
			self.assertEqual(warehouses, ["Stores - ilL"])


if __name__ == "__main__":
	unittest.main()
