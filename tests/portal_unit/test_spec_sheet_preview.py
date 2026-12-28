"""Preview Spec Sheet (spec_sheet_preview): the inputs the browser runs the workflow's scripts on."""

import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, load_service

DATA = {"context": {"brand": "illumenate", "product_type": "Driver"}, "template": {"name": "PS-UNIV"}}


class SpecSheetPreview(unittest.TestCase):
	def setUp(self):
		self.data = types.ModuleType(ROOT + ".spec_sheet_data")
		self.data.get_spec_sheet_data = MagicMock(return_value=DATA)
		self.data._base_url = lambda: "https://erp.example"
		self.requests = types.ModuleType("requests")
		self.requests.RequestException = OSError
		self.requests.get = MagicMock(return_value=MagicMock(text="<html>page</html>"))
		check = types.ModuleType(ROOT + ".spec_sheet_check")
		check.check = lambda template: {"missing": ["Hero Image"]}
		vendor = types.ModuleType(ROOT + ".vendor_spec")
		self.refuse = vendor.refuse_generation = MagicMock()
		package = types.ModuleType(ROOT)
		package.spec_sheet_data = self.data
		context = load_service(
			ROOT + ".spec_sheet_preview",
			{
				ROOT: package,
				ROOT + ".spec_sheet_data": self.data,
				ROOT + ".spec_sheet_check": check,
				ROOT + ".vendor_spec": vendor,
				"requests": self.requests,
			},
		)
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)

	def test_an_outside_brands_template_has_no_preview(self):
		self.refuse.side_effect = ValueError("vendor")
		with self.assertRaisesRegex(ValueError, "vendor"):
			self.module.preview_inputs("ilL-Controller-Template", "E16-S-MK3")
		self.requests.get.assert_not_called()

	def test_page_follows_the_workflows_product_type_slugs(self):
		self.assertEqual(
			self.module.page_url("Fixture Template"),
			"https://illumenate.lighting/spec-sheet-templates/linear-fixtures",
		)
		self.assertEqual(
			self.module.page_url("LED Neon"), "https://illumenate.lighting/spec-sheet-templates/neon"
		)
		self.assertEqual(
			self.module.page_url("Some New Type"),
			"https://illumenate.lighting/spec-sheet-templates/some-new-type",
		)

	def test_inputs_are_the_data_the_page_the_scripts_and_what_is_missing(self):
		inputs = self.module.preview_inputs("ilL-Driver-Template", "PS-UNIV")
		self.data.get_spec_sheet_data.assert_called_once_with(
			"ilL-Driver-Template", "PS-UNIV", check_ready=False
		)
		self.requests.get.assert_called_once_with(
			"https://illumenate.lighting/spec-sheet-templates/power-supply", timeout=20
		)
		self.assertEqual(
			(inputs["data"], inputs["html"], inputs["missing"]), (DATA, "<html>page</html>", ["Hero Image"])
		)
		self.assertEqual(set(inputs["scripts"]), {"record", "format"})
		# The scripts' staging origin is this site's, as the production build swaps it.
		self.assertNotIn(self.module.STAGING_ORIGIN, inputs["scripts"]["format"])
		self.assertIn("https://erp.example", inputs["scripts"]["format"])

	def test_only_ilumenate_sheets_are_previewed(self):
		self.data.get_spec_sheet_data.return_value = {
			"context": {"brand": "lighting_206", "product_type": "Driver"}
		}
		with self.assertRaises(Exception):
			self.module.preview_inputs("ilL-Driver-Template", "PS-206")
		self.requests.get.assert_not_called()


if __name__ == "__main__":
	unittest.main()
