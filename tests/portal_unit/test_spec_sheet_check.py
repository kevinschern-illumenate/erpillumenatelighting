"""What a template needs before its spec sheet is generated (owner, 2026-11-03)."""

import sys
import types
import unittest
from unittest.mock import patch

from test_services import ROOT, Record, load_service

KIT = "ilL-Extrusion-Kit-Template"


class Template(Record):
	def __init__(self, doctype, **values):
		super().__init__(values)
		self.doctype = doctype


def complete_kit(**changes):
	values = {
		"name": "KIT-RA01",
		"display_name": "Rainier [SF] Extrusion Kit",
		"product_category": "extrusions",
		"operating_temp_min_c": -20,
		"operating_temp_max_c": 45,
		"sublabel": "Surface",
		"hero_image": "/files/hero.png",
		"dimensions_image": "/files/dims.jpg",
		"target_brands": [Record(brand="illumenate", enabled=1)],
		"specifications": [Record(spec_label="Finish", spec_value="Black")],
		"default_profile_spec": "CH-RA01-BK",
		"kit_components": [
			Record(
				component_type="Profile",
				component_item="CH-RA01-BK",
				component_image="/files/ch.jpg",
				component_description="Black",
			)
		],
		"certifications": [Record(certification="Dry Rated", badge_image="/files/dry.svg")],
		"part_no_configurator": [
			Record(option_step=1, option_type="Finish", option_label="Finish", depends_on_step=0)
		],
	}
	values.update(changes)
	return Template(KIT, **values)


class Check(unittest.TestCase):
	def setUp(self):
		context = load_service(ROOT + ".spec_sheet_check")
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe.conf = {
			"spec_sheet_template_sites": {"illumenate": "https://illumenate-staging.webflow.io"}
		}
		self.frappe.db.get_value.return_value = Record(
			dimensions="0.59 x 0.59", width_mm=None, height_mm=None
		)
		self.module.page_slug = lambda template: "extrusion-kit"

	def run_check(self, template):
		return self.module.check(template)

	def test_a_complete_kit_is_ready(self):
		result = self.run_check(complete_kit())
		self.assertEqual(result["missing"], [])
		self.assertEqual(result["warnings"], [])
		self.assertEqual(
			result["page_url"], "https://illumenate-staging.webflow.io/spec-sheet-templates/extrusion-kit"
		)

	def test_every_required_field_is_listed(self):
		template = complete_kit(
			display_name="",
			template_name="",
			sublabel="",
			hero_image=None,
			dimensions_image=None,
			specifications=[Record(spec_label="Finish", spec_value="")],
			default_profile_spec=None,
			kit_components=[],
		)
		missing = self.run_check(template)["missing"]
		for expected in (
			"Display Name or Template Name",
			"Sublabel",
			"Hero Image",
			"Dimensions Image",
			"Specifications (at least one row with a value)",
			"Default Profile Spec",
			"Kit Components (at least one row)",
		):
			self.assertIn(expected, missing)

	def test_brand_category_and_configurator_are_required(self):
		self.assertIn(
			"Target Brand (one enabled row)", self.run_check(complete_kit(target_brands=[]))["missing"]
		)
		self.assertIn("Product Category", self.run_check(complete_kit(product_category=None))["missing"])
		missing = self.run_check(
			complete_kit(
				part_no_configurator=[
					Record(option_step=1, option_type="Finish", option_label="", depends_on_step=None)
				]
			)
		)["missing"]
		self.assertIn("Part No. Configurator step 1: Option Label, Depends On Step", missing)
		self.assertIn(
			"Part No. Configurator (at least one step)",
			self.run_check(complete_kit(part_no_configurator=[]))["missing"],
		)

	def test_kit_rules(self):
		rows = [
			Record(
				component_type="Profile",
				component_item="CH-RA01-BK",
				component_image=None,
				component_description="",
			),
			Record(
				component_type="Lens",
				component_item=None,
				component_image="/files/l.jpg",
				component_description="White",
			),
		]
		result = self.run_check(
			complete_kit(
				kit_components=rows,
				operating_temp_min_c=0,
				operating_temp_max_c=0,
				certifications=[Record(certification="UL", badge_image=None)],
			)
		)
		self.assertIn("Operating Temperature Min and Max", result["missing"])
		self.assertIn("Kit Components row 1: Description", result["missing"])
		self.assertIn("Kit Components row 2: Component Item", result["missing"])
		self.assertIn(
			"No Component Image for Profile (its first item's Variant Of item has no image)",
			result["warnings"],
		)
		self.assertIn("Certification UL has no Badge Image (its badge is skipped)", result["warnings"])


class TemplateSites(unittest.TestCase):
	def test_the_site_config_map_may_be_a_json_string(self):
		with load_service(ROOT + ".spec_sheet_check") as (module, _frappe):
			expected = {"illumenate": "https://staging-illumenate.webflow.io"}
			self.assertEqual(module.template_sites(expected), expected)
			self.assertEqual(
				module.template_sites('{"illumenate": "https://staging-illumenate.webflow.io"}'), expected
			)
			self.assertEqual(module.template_sites("not json"), {})
			self.assertEqual(module.template_sites(None), {})
			self.assertEqual(module.template_sites('["a"]'), {})


class Pages(unittest.TestCase):
	def test_tapes_and_sheets_share_the_tape_sheets_page(self):
		with load_service(ROOT + ".spec_sheet_check") as (module, _frappe):
			for product_type in ("LED Tape", "COB Tape", "LED Sheet"):
				self.assertEqual(module.page_slug_for(product_type), "tape-sheets")
			self.assertEqual(module.page_slug_for("Extrusion Kit"), "extrusion-kit")
			self.assertEqual(module.page_slug_for("LED Neon"), "neon")
			self.assertEqual(module.page_slug_for("Fixture Template"), "linear-fixtures")
			self.assertEqual(module.page_slug_for("Controller"), "controller")

	def test_driver_page_slug_is_power_supply(self):
		with load_service(ROOT + ".spec_sheet_check") as (module, _frappe):
			self.assertEqual(module.page_slug_for("Driver"), "power-supply")


class CheckTemplate(unittest.TestCase):
	"""Actions > Spec Sheet Check: the Generate Spec check, on demand (owner, 2026-12-09)."""

	def test_checks_the_saved_template_after_a_read_permission_check(self):
		with load_service(ROOT + ".spec_sheet_check") as (module, frappe):
			template = Template(KIT, name="KIT-RA01")
			frappe.get_doc.return_value = template
			module.check = lambda doc: {"missing": ["Sublabel"], "warnings": [], "page_url": None, "doc": doc}
			result = module.check_template(KIT, "KIT-RA01")
			frappe.has_permission.assert_called_once_with(KIT, "read", "KIT-RA01", throw=True)
			self.assertEqual(result["missing"], ["Sublabel"])
			self.assertIs(result["doc"], template)

	def test_only_product_templates(self):
		with load_service(ROOT + ".spec_sheet_check") as (module, frappe):
			with self.assertRaises(ValueError):
				module.check_template("Item", "X")
			frappe.get_doc.assert_not_called()


class Report(unittest.TestCase):
	"""The Spec Sheet Readiness report: one row per template, across every template type."""

	def rows(self, **filters):
		with load_service(ROOT + ".report.spec_sheet_readiness.spec_sheet_readiness") as (module, frappe):
			frappe._dict = Record
			frappe.get_all.side_effect = lambda doctype, **kwargs: (
				[
					Record(
						name="KIT-A",
						template_name="Kit A",
						is_active=1,
						product_status="Active + Live",
						spec_sheet_public_url="https://app.illumenate.lighting/spec-sheets/kit-a.pdf",
					)
				]
				if doctype == KIT
				else []
			)
			frappe.get_doc.side_effect = lambda doctype, name: Template(doctype, name=name)
			fake_check = types.ModuleType("spec_sheet_check")
			fake_check.check = lambda doc: {
				"missing": ["Sublabel", "Hero Image"],
				"warnings": ["Certification Dry Rated has no Badge Image (its badge is skipped)"],
				"page_url": "https://illumenate.lighting/spec-sheet-templates/extrusion-kit",
			}
			with patch.dict(sys.modules, {ROOT + ".spec_sheet_check": fake_check}):
				_columns, data = module.execute(filters)
			return data, frappe.get_all

	def test_lists_what_each_template_is_missing(self):
		data, get_all = self.rows()
		self.assertEqual(len(data), 1)
		row = data[0]
		self.assertEqual((row["template_type"], row["template"], row["ready"]), (KIT, "KIT-A", 0))
		self.assertEqual(row["missing"], "Sublabel; Hero Image")
		self.assertIn("Badge Image", row["warnings"])
		self.assertEqual(row["product_status"], "Active + Live")
		self.assertEqual(
			row["spec_sheet_public_url"], "https://app.illumenate.lighting/spec-sheets/kit-a.pdf"
		)
		self.assertEqual(get_all.call_count, 6, "every template type is read")
		self.assertEqual(get_all.call_args.kwargs["filters"], {"is_active": 1})

	def test_template_type_and_inactive_filters(self):
		_data, get_all = self.rows(template_type=KIT, include_inactive=1)
		self.assertEqual(get_all.call_count, 1)
		self.assertEqual(get_all.call_args.kwargs["filters"], {})


if __name__ == "__main__":
	unittest.main()
