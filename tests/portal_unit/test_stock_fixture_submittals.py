"""Spec submittals and packets for Pre-Assembled fixture lines (PDR WP6).

A configured Pre-Assembled line is an ACCESSORY line on its Stock Variant's Item. Its generated
sheet is its fixture template's; every step comes from the variant row (the stored selections
hold only the steps the dealer was asked), and the line summary from the variant's length,
watts and max run.
"""

import ast
import json
import pathlib
import sys
import types
import unittest

from test_services import ROOT, Record, load_service
from test_spec_sheet_steps import row, service

REPO = pathlib.Path(__file__).resolve().parents[2]


def values(*pairs):
	return [{"value": value, "label": value, "code": code} for value, code in pairs]


# The template's steps as template_preassembled.configurator_steps writes them.
ROWS = [
	row(2, "CCT", "CCT", values(("3000K", "30K"), ("4000K", "40K"))),
	row(3, "Lens Appearance", "Lens", values(("Frosted", "FR"))),
	row(4, "Output Level", "Output", values(("300 lm/ft", "300"), ("450 lm/ft", "450"))),
	row(5, "Mounting Method", "Mounting", values(("Surface", "S"))),
	row(6, "Finish", "Finish", values(("Black", "BK"), ("White", "WH"))),
	row(7, "Length", "Length", values(("2", "2"), ("4", "4"))),
]
STORED = {
	"product_category": "Pre-Assembled Linear",
	"template": "VND-LN01",
	"template_name": "Vendor Linear",
	# Only the steps the dealer was asked: finish had one value among orderable variants.
	"selections": {"cct": "4000K", "output_level": "300 lm/ft", "length_code": "4"},
	"part_number": "LIN-LN01-4-30-40-BK",
	"variant_name": "row-3",
	"variant_code": "4-30-40-BK",
	"length_code": "4",
	"item_code": "ITM-V3",
}
VARIANT = {
	"parent": "VND-LN01",
	"item": "ITM-V3",
	"cct": "4000K",
	"output_level": "300 lm/ft",
	"finish": "Black",
	"length_code": "4",
	"nominal_length_in": 48,
	"fixture_watts": 18,
	"max_run_qty": 10,
}


def line(**values):
	return Record(
		{
			"name": "R1",
			"line_key": "K1",
			"line_id": "L1",
			"qty": 6,
			"manufacturer_type": "ACCESSORY",
			"product_type": "Pre-Assembled Linear",
			"fixture_template": "VND-LN01",
			"accessory_item": "ITM-V3",
			"variant_selections": json.dumps(STORED),
			"part_number": "LIN-LN01-4-30-40-BK",
			**values,
		}
	)


class Resolve(unittest.TestCase):
	def resolve(self, target, variant=VARIANT):
		with service() as (module, frappe):
			frappe.get_all.side_effect = lambda doctype, **kw: (
				["illumenate"] if doctype == "ilL-Child-Webflow-Brand-Target" else ROWS
			)

			def get_value(doctype, name, fields=None, **kw):
				if doctype == "ilL-Child-Fixture-Stock-Variant":
					return Record(variant) if variant else None
				if doctype == "ilL-Fixture-Template":
					return "/files/vnd.pdf"
				return None

			frappe.db.get_value.side_effect = get_value
			submittal = sys.modules[ROOT + ".api.spec_submittal"]
			result = module.resolve(Record(lines=[target]), target)
			# A Pre-Assembled line never asks the power supply or controller resolvers.
			submittal._driver_document_source.assert_not_called()
			return result

	def test_every_step_comes_from_the_variant(self):
		result = self.resolve(line())
		self.assertEqual(result["template_doctype"], "ilL-Fixture-Template")
		self.assertEqual(result["template"], "VND-LN01")
		self.assertIsNone(result["build"])
		self.assertEqual(result["sheet_url"], "/files/vnd.pdf")
		# Finish was not asked, the lens and mounting have one value: all from the variant's data.
		self.assertEqual(result["steps"], {"2": "40K", "3": "FR", "4": "300", "5": "S", "6": "BK", "7": "4"})
		self.assertEqual(result["sources"]["6"], "build")
		self.assertEqual(result["sources"]["7"], "build")
		# The variant code is not read as step codes: no spurious warnings.
		self.assertEqual(result["warnings"], [])
		self.assertEqual(result["part_number"], "LIN-LN01-4-30-40-BK")
		self.assertEqual(result["text"]["configured_part_number"], "LIN-LN01-4-30-40-BK")
		self.assertEqual(
			result["text"]["line_summary"],
			"Qty 6 · Length 4ft (48in) · 18W each · Max run 10 fixtures (40 ft)",
		)

	def test_a_variant_row_of_another_template_is_not_trusted(self):
		result = self.resolve(line(), variant={**VARIANT, "parent": "OTHER"})
		# The stored selections still give the asked steps; the rest take the sheet's defaults.
		self.assertEqual(result["steps"]["2"], "40K")
		self.assertEqual(result["steps"]["4"], "300")
		self.assertEqual(result["steps"]["7"], "4")
		self.assertEqual(result["text"]["line_summary"], "Qty 6")

	def test_a_pending_line_has_no_sheet_yet(self):
		pending = line(accessory_item=None, variant_selections=None)
		self.assertIsNone(self.resolve(pending))

	def test_an_item_changed_on_the_quote_drops_the_stored_variant(self):
		self.assertIsNone(self.resolve(line(accessory_item="ITM-OTHER")))


class Keys(unittest.TestCase):
	def test_the_selection_keys_match_the_configurator_steps(self):
		source = (REPO / "illumenate_lighting/illumenate_lighting/template_preassembled.py").read_text()
		steps = next(
			ast.literal_eval(node.value)
			for node in ast.parse(source).body
			if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "STEPS"
		)
		with service() as (module, _frappe):
			self.assertEqual(
				module._STOCK_FIXTURE_SELECTIONS,
				{field: option_type for _s, option_type, _l, field, _d in steps},
			)


class Packets(unittest.TestCase):
	def module(self):
		driver = types.SimpleNamespace(driver_configuration=lambda line: None)
		context = load_service(ROOT + ".portal.packets", {ROOT + ".portal.driver_configuration": driver})
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		return module, frappe

	def test_the_part_number_is_ours_not_the_vendors(self):
		module, _frappe = self.module()
		self.assertEqual(module._part_number(line()), "LIN-LN01-4-30-40-BK")
		# A pending line, like any accessory, shows its Item (none yet).
		self.assertIsNone(module._part_number(line(accessory_item=None, variant_selections=None)))

	def test_the_fixture_template_backs_itself(self):
		module, frappe = self.module()
		frappe.db.get_value.return_value = "/files/vnd.pdf"
		self.assertEqual(
			module._template_spec_sheet({"doctype": "ilL-Fixture-Template", "name": "VND-LN01"}),
			("ilL-Fixture-Template", "VND-LN01", "/files/vnd.pdf"),
		)

	def test_older_path_takes_the_template_spec_sheet(self):
		module, frappe = self.module()
		frappe.db.get_value.return_value = "/files/vnd.pdf"
		entry = {}
		self.assertTrue(module._stock_fixture_sheet(line(), entry))
		self.assertEqual(entry["spec_document_url"], "/files/vnd.pdf")
		self.assertEqual(entry["source_kind"], "template_spec_sheet")
		self.assertFalse(entry["filled_required"])
		self.assertEqual(entry["build"], {"doctype": "ilL-Fixture-Template", "name": "VND-LN01"})
		# No sheet: the Item's approved literature, like any accessory.
		frappe.db.get_value.return_value = None
		self.assertFalse(module._stock_fixture_sheet(line(), {}))
		# Not a Pre-Assembled line.
		self.assertFalse(
			module._stock_fixture_sheet(Record(manufacturer_type="ACCESSORY", accessory_item="X"), {})
		)


if __name__ == "__main__":
	unittest.main()


class CleanSkips(unittest.TestCase):
	"""Systems that do not handle Pre-Assembled fixtures yet leave them alone (PDR 6.6)."""

	def test_system_designer_treats_the_line_as_an_accessory(self):
		with load_service(ROOT + ".system_design.expansion") as (module, _frappe):
			self.assertEqual(module.line_kind(line()), "accessory")

	def test_the_cad_catalog_leaves_pre_assembled_templates_out(self):
		listing = types.SimpleNamespace(template_filters=lambda staff, **filters: dict(filters))
		with load_service(ROOT + ".system_design.cad_catalog", {ROOT + ".portal_listing": listing}) as (
			module,
			frappe,
		):
			frappe.db.has_column.return_value = True
			filters = module.cad_filters("ilL-Fixture-Template", False)
			self.assertEqual(filters["build_type"], ["!=", "Pre-Assembled"])
			self.assertNotIn("build_type", module.cad_filters("ilL-Tape-Neon-Template", False))

	def test_a_catalog_product_configures_in_the_stock_fixture_configurator(self):
		from illumenate_lighting.illumenate_lighting.api.product_projection import project_product

		product = {
			"product_type": "Fixture Template",
			"fixture_template": "VND-LN01",
			"product_slug": "vnd-ln01",
			"is_active": 1,
			"is_configurable": 1,
		}
		built = project_product(product)
		self.assertIn("category=Linear+Fixture", built["configure_url"])
		vendor = project_product(product, pre_assembled=True)
		self.assertIn("category=Pre-Assembled+Linear", vendor["configure_url"])
		self.assertIn("template=VND-LN01", vendor["configure_url"])
