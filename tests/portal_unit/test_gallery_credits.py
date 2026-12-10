"""Credit name suggestions and website auto-fill for ilL-Webflow-Gallery."""

import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from illumenate_lighting.illumenate_lighting.api.gallery_rules import https_website

DOCTYPES = Path(__file__).resolve().parents[2] / "illumenate_lighting" / "illumenate_lighting" / "doctype"
MODULE = "illumenate_lighting.illumenate_lighting.api.gallery_credits"


class Row(dict):
	__getattr__ = dict.get


class HttpsWebsiteTest(unittest.TestCase):
	def test_adds_or_upgrades_the_scheme(self):
		for given in ("acme.com", "http://acme.com", "https://acme.com", " HTTP://acme.com "):
			self.assertEqual(https_website(given), "https://acme.com", given)

	def test_unusable_values_are_blank(self):
		for given in (None, "", "  ", "n/a", "two words.com", "mailto:a@acme.com", "https://"):
			self.assertEqual(https_website(given), "", repr(given))


class CreditEndpointTest(unittest.TestCase):
	def setUp(self):
		frappe = MagicMock()
		frappe._ = lambda text: text
		frappe.whitelist = lambda *a, **k: lambda fn: fn
		frappe.PermissionError = PermissionError
		frappe.has_permission.return_value = True
		frappe.get_list.return_value = []
		frappe.get_all.return_value = []
		self.frappe = frappe
		patcher = patch.dict(sys.modules, {"frappe": frappe})
		patcher.start()
		self.addCleanup(patcher.stop)
		sys.modules.pop(MODULE, None)
		self.api = importlib.import_module(MODULE)
		self.addCleanup(sys.modules.pop, MODULE, None)

	def test_customers_first_then_past_names_without_duplicates(self):
		self.frappe.get_list.return_value = [Row(customer_name="Acme Integration")]
		self.frappe.get_all.return_value = [
			Row(credit_name="acme integration"),
			Row(credit_name="Acme Studio"),
			Row(credit_name="Acme Studio"),
		]
		self.assertEqual(
			[(r["value"], r["description"]) for r in self.api.credit_name_options("acme")],
			[("Acme Integration", "Customer"), ("Acme Studio", "Used on another gallery")],
		)

	def test_no_customer_access_still_suggests_past_names(self):
		self.frappe.has_permission.side_effect = lambda doctype, *a, **k: doctype != "Customer"
		self.frappe.get_all.return_value = [Row(credit_name="Acme Studio")]
		self.assertEqual([r["value"] for r in self.api.credit_name_options("a")], ["Acme Studio"])
		self.frappe.get_list.assert_not_called()

	def test_gallery_write_permission_is_required(self):
		self.frappe.has_permission.return_value = False
		self.frappe.throw.side_effect = PermissionError
		with self.assertRaises(PermissionError):
			self.api.credit_name_options("a")
		with self.assertRaises(PermissionError):
			self.api.credit_website("Acme")

	def test_website_from_customer_then_past_credit(self):
		self.frappe.get_list.return_value = [Row(website="www.acme.com")]
		self.assertEqual(self.api.credit_website("Acme"), "https://www.acme.com")
		self.frappe.get_list.return_value = [Row(website=None)]
		self.frappe.get_all.return_value = [Row(website="https://past.example")]
		self.assertEqual(self.api.credit_website("Acme"), "https://past.example")

	def test_blank_name_has_no_website(self):
		self.assertEqual(self.api.credit_website("  "), "")


class CreditFieldTest(unittest.TestCase):
	def test_credit_name_is_a_suggestion_field(self):
		doc = json.loads(
			(DOCTYPES / "ill_child_gallery_credit" / "ill_child_gallery_credit.json").read_text()
		)
		field = {f["fieldname"]: f for f in doc["fields"]}["credit_name"]
		self.assertEqual(field["fieldtype"], "Autocomplete")
