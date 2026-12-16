"""A template calculates its rows in validate(), before it is saved (template_calculations).

The spec enrichment it shares with the export reads the linked template. For the template being
saved that is the in-memory document carried in ``flags.template_doc``: a new template is not in
the database yet (a catalog import creating it), and a failed ``frappe.get_doc`` leaves a
"... not found" message behind even when the error is caught, which the Catalog Builder then
showed as the row's error.
"""

import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service
from test_webflow_sync import _dependencies

TAPE = "ilL-Tape-Neon-Template"


class Template(Record):
	"""An unsaved template: attributes and ``get`` like a Frappe Document."""

	def __init__(self, doctype, name, **values):
		super().__init__(values)
		self.__dict__.update(doctype=doctype, name=name)

	def __getattr__(self, key):
		return self.get(key)


def calculator(template):
	"""What ``TemplateCalculator.for_template`` hands the enrichment."""
	return types.SimpleNamespace(flags=Record(template_doc=template), certifications=[])


class UnsavedTemplateEnrichment(unittest.TestCase):
	def setUp(self):
		deps = _dependencies()
		deps[ROOT + ".api.webflow_attributes"].ATTRIBUTE_FILTER_FIELD_SLUGS = {}
		deps[ROOT + ".api.webflow_attributes"].build_product_filter_field_data = MagicMock()
		context = load_service(ROOT + ".api.webflow_export_v2", deps)
		self.module, self.frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe.log_error = MagicMock()
		self.frappe.cache = MagicMock()
		self.frappe.cache().get_value.return_value = None
		self.frappe.get_all = MagicMock(return_value=[])
		self.frappe.get_doc = MagicMock(side_effect=self.get_doc)
		self.frappe.db.exists.return_value = False
		self.frappe.db.get_value.side_effect = lambda doctype, name, field=None, *args, **kwargs: (
			"90" if field == "cri_typical" else None
		)

	@staticmethod
	def get_doc(doctype, name=None):
		if doctype.endswith("-Template"):
			raise AssertionError(f"{doctype} {name} was read from the database")
		return types.SimpleNamespace(doctype=doctype, name=name)

	def test_a_new_tape_neon_template_is_read_from_memory(self):
		template = Template(TAPE, "non-dgl-dw", allowed_tape_specs=[Record(tape_spec="SPEC-1")])
		product = {"name": "template:non-dgl-dw", "tape_neon_template": "non-dgl-dw", "specifications": []}
		specs = self.module._enrich_tape_neon_template_specs(product, set(), calculator(template))
		self.assertIn(("Color Rendering", "90"), {(row["spec_label"], row["spec_value"]) for row in specs})

	def test_a_missing_template_is_skipped_without_a_failed_lookup(self):
		for enrich, field, doctype in (
			(self.module._enrich_tape_neon_template_specs, "tape_neon_template", TAPE),
			(self.module._enrich_fixture_template_specs, "fixture_template", "ilL-Fixture-Template"),
			(self.module._enrich_led_sheet_template_specs, "led_sheet_template", "ilL-LED-Sheet-Template"),
		):
			with self.subTest(doctype=doctype):
				product = {"name": "p", field: "missing", "specifications": []}
				# Another template in memory does not stand in for the linked one.
				other = calculator(Template(doctype, "other"))
				self.assertEqual(enrich(product, set(), other), [])
				self.frappe.db.exists.assert_called_with(doctype, "missing")
		self.frappe.get_doc.assert_not_called()

	def test_a_fixture_template_lists_its_tape_compatibility(self):
		self.assertEqual(self.module.tape_compatibility_text(12.9), '≤ 0.51" (12.9mm)')
		self.assertEqual(self.module.tape_compatibility_text(10), '≤ 0.39" (10mm)')
		product = {"name": "template:FT", "fixture_template": "FT", "specifications": []}
		template = Template("ilL-Fixture-Template", "FT", tape_compatibility_size_mm=12.9)
		specs = self.module._enrich_fixture_template_specs(product, set(), calculator(template))
		row = next(row for row in specs if row["spec_label"] == "Tape Compatibility")
		self.assertEqual((row["spec_value"], row["display_order"]), ('≤ 0.51" (12.9mm)', 96))
		# Left out when the size is empty.
		template = Template("ilL-Fixture-Template", "FT", tape_compatibility_size_mm=0)
		specs = self.module._enrich_fixture_template_specs(product, set(), calculator(template))
		self.assertNotIn("Tape Compatibility", [row["spec_label"] for row in specs])

	def test_a_kit_template_lists_its_tape_compatibility(self):
		# Owner, 2026-12-16: on the Extrusion Kit, after Dimensions.
		self.module._enrich_profile_specs = MagicMock(return_value=[])
		product = {
			"name": "template:KIT",
			"product_type": "Extrusion Kit",
			"kit_template": "KIT",
			"specifications": [],
		}
		template = Template("ilL-Extrusion-Kit-Template", "KIT", tape_compatibility_size_mm=12.9)
		self.module._enrich_specifications_from_linked_doctypes(product, calculator(template))
		row = next(row for row in product["specifications"] if row["spec_label"] == "Tape Compatibility")
		self.assertEqual((row["spec_value"], row["display_order"]), ('≤ 0.51" (12.9mm)', 46))
		product["specifications"] = []
		template = Template("ilL-Extrusion-Kit-Template", "KIT", tape_compatibility_size_mm=0)
		self.module._enrich_specifications_from_linked_doctypes(product, calculator(template))
		self.assertNotIn("Tape Compatibility", [row["spec_label"] for row in product["specifications"]])

	def test_a_new_driver_template_lists_its_variants_from_memory(self):
		template = Template(
			"ilL-Driver-Template",
			"DT-NEW",
			variants=[
				Record(idx=1, is_active=1, is_default=0, driver_spec="", variant_code="DT-30W"),
				Record(idx=2, is_active=0, is_default=0, driver_spec="", variant_code="DT-OFF"),
				Record(idx=3, is_active=1, is_default=1, driver_spec="", variant_code="DT-60W"),
			],
		)
		product = {"name": "template:DT-NEW", "driver_template": "DT-NEW", "specifications": []}
		specs = self.module._enrich_driver_template_variants(product, set(), calculator(template))
		models = [row["spec_value"] for row in specs if row["spec_label"] == "Available Models"]
		self.assertEqual(models, ["DT-60W, DT-30W"])
		self.frappe.get_all.assert_not_called()

	def test_a_new_kit_template_uses_its_default_profile_from_memory(self):
		template = Template("ilL-Extrusion-Kit-Template", "KIT-NEW", default_profile_spec="PROFILE-1")
		self.module._enrich_profile_specs = MagicMock(return_value=[])
		product = {
			"name": "template:KIT-NEW",
			"product_type": "Extrusion Kit",
			"kit_template": "KIT-NEW",
			"specifications": [],
		}
		self.module._enrich_specifications_from_linked_doctypes(product, calculator(template))
		self.assertEqual(self.module._enrich_profile_specs.call_args.args[0]["profile_spec"], "PROFILE-1")


if __name__ == "__main__":
	unittest.main()
