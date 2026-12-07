"""Dealer-safe availability on the portal schedule (api/availability/portal.py, WP 7.6)."""

import copy
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

PORTAL = ROOT + ".api.availability.portal"
TODAY = date(2026, 12, 3)  # a Thursday


def specs():
	return [
		{"key": 1, "qty": 2, "components": [("Profile", "A", 4, "Ea"), ("Lens", "B", 1, "Ea"), ("Leader", "LEAD", 12, "Inch")]},
		{"key": 2, "qty": 1, "components": [("Lens", "B", 5, "Ea")]},
	]


def existing_result():
	"""Shape of batch_stock_for_schedule_lines before annotation (privileged user)."""

	def item(ctype, code, ok, req):
		return {"component_type": ctype, "item_code": code, "is_sufficient": ok, "qty_required": req, "qty_available": 0}

	return {
		"lines": {
			1: {
				"all_in_stock": False,
				"availability": "partial",
				"items": [item("Profile", "A", True, 8), item("Lens", "B", False, 2), item("Leader", "LEAD", False, 24)],
			},
			2: {"all_in_stock": False, "availability": "partial", "items": [item("Lens", "B", False, 5)]},
		},
		"shortages": [{"item_code": "B", "required": 7, "available": 0, "shortage": 7}],
		"scope": {"warehouse_scope": ["Stores - ilL"]},
	}


class Portal(unittest.TestCase):
	def annotate(self, incoming, requested=None, settings=None):
		settings = {"availability_portal_eta_buffer_days": 5, **(settings or {})}
		with load_service(PORTAL) as (portal, frappe):
			frappe._dict = Record
			frappe.db.get_single_value.side_effect = lambda _doctype, field: settings.get(field)
			frappe.get_all.return_value = [Record(name="A", is_stock_item=1), Record(name="B", is_stock_item=1), Record(name="LEAD", is_stock_item=0)]
			frappe.utils.getdate = lambda value=None: date.fromisoformat(str(value)[:10]) if value else TODAY
			portal.getdate = frappe.utils.getdate
			with (
				patch.object(portal.supply, "incoming", return_value=incoming),
				patch.object(portal.supply, "requested", return_value=requested or {}),
			):
				result = existing_result()
				portal.annotate_schedule(specs(), {"A": 10, "B": 0, "LEAD": 0}, result, today=TODAY)
			return result, portal

	def test_switch_is_off_unless_explicitly_on(self):
		with load_service(PORTAL) as (portal, frappe):
			frappe.db.get_single_value.return_value = MagicMock()
			self.assertFalse(portal.enabled())
			frappe.db.get_single_value.return_value = 1
			self.assertTrue(portal.enabled())

	def test_open_po_gives_a_week_rounded_buffered_eta(self):
		incoming = {"B": [{"doctype": "Purchase Order", "name": "PO-9", "qty": 10, "eta": "2026-12-10", "sales_order": None}]}
		result, _portal = self.annotate(incoming)
		line = result["lines"][1]
		# Dec 10 + 5 days = Tue Dec 15, shown as the week of Monday Dec 14.
		self.assertEqual((line["status"], line["eta"], line["eta_label"]), ("incoming", "2026-12-14", "Parts expected week of Dec 14"))
		self.assertNotIn("status", line["items"][0])  # in stock: untouched
		self.assertEqual(line["items"][1]["eta_label"], "Parts expected week of Dec 14")
		self.assertNotIn("status", line["items"][2])  # non-stock leader: no false shortage label
		self.assertEqual(result["lines"][2]["status"], "incoming")
		self.assertEqual(result["shortages"][0]["eta_label"], "Parts expected week of Dec 14")
		self.assertEqual(result["parts_eta_label"], "Parts expected week of Dec 14")

	def test_supply_earmarked_for_an_order_is_never_offered(self):
		incoming = {"B": [{"doctype": "Purchase Order", "name": "PO-SO", "qty": 100, "eta": "2026-12-05", "sales_order": "SO-1"}]}
		result, _portal = self.annotate(incoming)
		self.assertEqual(result["lines"][1]["status"], "short")
		self.assertEqual(result["lines"][1]["eta_label"], "Parts not yet on order; we will confirm the lead time")
		self.assertNotIn("parts_eta_label", result)

	def test_second_line_waits_for_what_the_first_did_not_take(self):
		incoming = {"B": [{"doctype": "Purchase Order", "name": "PO-9", "qty": 3, "eta": "2026-12-10"}]}
		requested = {"B": [{"doctype": "Material Request", "name": "MR-1", "qty": 50, "eta": "2027-01-20"}]}
		result, _portal = self.annotate(incoming, requested)
		self.assertEqual(result["lines"][1]["status"], "incoming")
		self.assertEqual(result["lines"][2]["status"], "requested")
		self.assertEqual(result["lines"][2]["eta_label"], "Parts requested; we will confirm the date")
		self.assertEqual(result["shortages"][0]["status"], "requested")
		self.assertNotIn("parts_eta_label", result)

	def test_overdue_dates_are_never_shown_in_the_past(self):
		with load_service(PORTAL) as (portal, _frappe):
			self.assertEqual(portal.week_of("2026-11-01", 5, TODAY), date(2026, 11, 30))

	def test_dealers_get_no_supplier_po_or_earmark_detail(self):
		incoming = {"B": [{"doctype": "Purchase Order", "name": "PO-SECRET", "qty": 10, "eta": "2026-12-10", "supplier": "Acme"}]}
		result, portal = self.annotate(incoming)
		before = existing_result()

		def walk(after, original, path=""):
			if isinstance(after, dict):
				for key, value in after.items():
					if key not in (original or {}):
						self.assertIn(key, portal.ADDED_KEYS, f"{path}.{key}")
					walk(value, (original or {}).get(key) if isinstance(original, dict) else None, f"{path}.{key}")
			elif isinstance(after, list):
				for index, value in enumerate(after):
					walk(value, original[index] if isinstance(original, list) and index < len(original) else None, path)
			else:
				self.assertNotIn("SECRET", str(after))
				self.assertNotIn("Acme", str(after))

		walk(result, before)


class Wiring(unittest.TestCase):
	def run_batch(self, enabled, annotate=None):
		with load_service(ROOT + ".api.pricing_utils") as (pricing, frappe):
			frappe.log_error = MagicMock()
			frappe.get_traceback = MagicMock(return_value="trace")
			portal = MagicMock()
			portal.enabled.return_value = enabled
			if annotate:
				portal.annotate_schedule.side_effect = annotate
			with (
				patch.object(pricing, "_bulk_stock_query", return_value={"A": 1}),
				patch.object(pricing, "stock_scope_info", return_value={}),
				patch.object(pricing, "_is_privileged_user", return_value=False),
				patch.dict("sys.modules", {ROOT + ".api.availability.portal": portal}),
				patch(ROOT + ".api.availability.portal", portal, create=True),
			):
				result = pricing.batch_stock_for_schedule_lines([{"key": 1, "qty": 1, "components": [("P", "A", 1, "Ea")]}])
			return result, portal, frappe

	def test_off_leaves_the_existing_result_alone(self):
		result, portal, _frappe = self.run_batch(False)
		portal.annotate_schedule.assert_not_called()
		self.assertEqual(set(result), {"lines", "shortages", "scope"})

	def test_on_annotates_and_a_failure_keeps_the_existing_view(self):
		result, portal, frappe = self.run_batch(True, annotate=RuntimeError("boom"))
		portal.annotate_schedule.assert_called_once()
		frappe.log_error.assert_called_once()
		self.assertTrue(result["lines"][1]["all_in_stock"])


if __name__ == "__main__":
	unittest.main()
