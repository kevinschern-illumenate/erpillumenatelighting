"""The built-in recipe sources, and the shared catalog checks they exercise.

Ported from the retired fixture builder's tests (Catalog Studio PDR, phase 4). The checks of
``catalog_authoring.catalog`` stay: the old Catalog Builder API and Catalog Studio's file import use
them. The CSV export tests went with the CSV writer.
"""

import ast
import json
import math
import unittest

from illumenate_lighting.illumenate_lighting.catalog_authoring.catalog import (
	CONFIGURATION_TABLES,
	WEBFLOW_TEMPLATES,
	_record_errors,
	identity,
	links,
	prepare_catalog,
)
from illumenate_lighting.illumenate_lighting.catalog_authoring.schema import PRODUCTS, build_schema
from tools.catalog_recipes import ROOT, examples, library, starters
from tools.catalog_recipes.examples import example_catalog
from tools.catalog_recipes.starters import validate


class StarterLibrary(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.starters = starters.load_starters()

	def test_library_covers_every_buildable_product_type(self):
		types = {starter["product_type"] for starter in self.starters}
		self.assertTrue({"fixture", "tape", "neon", "extrusion-kit", "driver", "controller"} <= types)
		self.assertTrue(types <= set(PRODUCTS))

	def test_every_starter_validates_and_uses_the_starter_names(self):
		self.assertEqual(starters.problems(self.starters), [])
		for starter in self.starters:
			with self.subTest(starter=starter["id"]):
				text = json.dumps(starter["catalog"]["records"])
				self.assertEqual(starter["code"], "DEMO")
				self.assertEqual(starter["catalog"]["series_name"], "Example Series")
				self.assertIn(starter["name"], text)
				self.assertNotIn("builder", starter["catalog"], "editor settings stay out of the recipe")
				template = PRODUCTS[starter["product_type"]]["template"]
				self.assertTrue(starter["catalog"]["records"].get(template), "the starter has its template")
				for row in starter["catalog"]["records"][template]:
					self.assertEqual(row.get("product_status"), "Draft", "a new product starts as a draft")
				self.assertNotIn("/files/", text, "site files are not copied into starters")

	def test_existing_family_starter_links_components_instead_of_creating_them(self):
		packages = next(s for s in self.starters if s["id"] == "fixture-packages")
		records = packages["catalog"]["records"]
		for doctype in ("Item", "ilL-Spec-Profile", "ilL-Spec-Lens", "ilL-Spec-Accessory"):
			self.assertNotIn(doctype, records)
		self.assertTrue(
			any("CH-DEMO" in name for name in packages["catalog"]["external_links"]["ilL-Spec-Profile"])
		)

	def test_builtin_starters_are_current(self):
		self.assertEqual(starters.OUTPUT.read_text(encoding="utf-8"), starters.render(self.starters))
		self.assertEqual(
			starters.OUTPUT.parent, ROOT / "illumenate_lighting/illumenate_lighting/catalog_studio/builtin"
		)


class RecipeLibrary(unittest.TestCase):
	"""The Steps recipes (speed PDR S4). The Studio's tests/library.test.js runs each example."""

	@classmethod
	def setUpClass(cls):
		cls.recipes = library.load_library()
		cls.schema = build_schema()

	def test_every_recipe_checks_out_against_the_doctypes(self):
		self.assertEqual(library.library_problems(self.recipes, self.schema), [])
		self.assertEqual(len(self.recipes), 14)

	def test_the_checks_catch_unknown_fields_and_names(self):
		recipe = json.loads(json.dumps(next(item for item in self.recipes if item["id"] == "N1")))
		recipe["steps"][0]["create"]["values"]["no_such_field"] = 1
		recipe["steps"][1]["create"]["values"]["family"] = "{nobody}"
		recipe["steps"].append({"set": {"to": "nowhere", "values": {}}})
		del recipe["example"]["family"]
		issues = library.problems(recipe, self.schema)
		self.assertIn("N1 step 1 (create): Item has no field no_such_field", issues)
		self.assertIn("N1 step 2 (create): {nobody} is not an input or an earlier record", issues)
		self.assertTrue(any("to names no earlier record: nowhere" in issue for issue in issues))
		self.assertIn("N1: the example has no family", issues)

	def test_builtin_library_is_current(self):
		self.assertEqual(library.OUTPUT.read_text(encoding="utf-8"), library.render(self.recipes))


class Examples(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.schema = build_schema()

	def test_builtin_examples_are_current(self):
		self.assertEqual(examples.OUTPUT.read_text(encoding="utf-8"), examples.render())

	def test_every_example_validates_and_orders_its_records_after_their_links(self):
		for product in PRODUCTS:
			with self.subTest(product=product):
				config = example_catalog(product)
				self.assertEqual(validate(config), [])
				_, batches, external = prepare_catalog(config, self.schema)
				known = set(external) | {
					(doctype, name) for doctype, names in config["external_links"].items() for name in names
				}
				for doctype, records in batches:
					for record in records:
						for target, name, field in links(doctype, record, self.schema):
							self.assertIn((target, name), known, f"{doctype}.{field} ordered before its link")
						known.add((doctype, identity(doctype, record, self.schema)))


class CatalogChecks(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.schema = build_schema()

	def test_every_current_field_is_authorable(self):
		doctypes = self.schema["doctypes"]

		def sample(field):
			kind = field["fieldtype"]
			if kind in ("Check", "Int"):
				return 1
			if kind in ("Float", "Currency", "Percent"):
				return 1.5
			if kind == "JSON":
				return "{}"
			if kind == "Select":
				choices = [choice for choice in (field.get("options") or "").split("\n") if choice]
				return choices[-1] if choices else f"sample {field['fieldname']}"
			if kind == "Date":
				return "2026-01-01"
			if kind == "Datetime":
				return "2026-01-01 00:00:00"
			if kind in ("Table", "Table MultiSelect"):
				return [full(field["options"])]
			return f"sample {field['fieldname']}"

		def full(doctype):
			return {field["fieldname"]: sample(field) for field in doctypes[doctype]["fields"]}

		# Type and choice checks only: business rules (record_issues) judge real values, not samples.
		field_errors = (
			": unknown field",
			": required",
			": expected",
			": unsupported choice",
			": invalid JSON",
		)
		for doctype, meta in doctypes.items():
			if meta.get("istable"):
				continue
			with self.subTest(doctype=doctype):
				errors = _record_errors(doctype, {"name": "Sample", **full(doctype)}, self.schema, doctype)
				self.assertEqual(
					[error for error in errors if error.endswith(field_errors) or ": expected" in error], []
				)

	def test_product_templates_exist(self):
		for product in PRODUCTS.values():
			self.assertIn(product["template"], self.schema["doctypes"])
			self.assertIn(product["spec"], self.schema["doctypes"])

	def test_supported_templates_track_runtime_publication_contract(self):
		path = ROOT / "illumenate_lighting/illumenate_lighting/api/product_readiness.py"
		module = ast.parse(path.read_text(encoding="utf-8"))
		assignment = next(
			node
			for node in module.body
			if isinstance(node, ast.Assign)
			and any(isinstance(target, ast.Name) and target.id == "TEMPLATES" for target in node.targets)
		)
		for product, (field, doctype, choices) in ast.literal_eval(assignment.value).items():
			self.assertEqual(WEBFLOW_TEMPLATES[product], (field, doctype))
			self.assertEqual(CONFIGURATION_TABLES[doctype], choices)

	def test_empty_active_template_and_missing_product_template_are_rejected(self):
		config = example_catalog("led-sheet")
		config["records"]["ilL-LED-Sheet-Template"][0]["allowed_specs"] = []
		self.assertTrue(any("active compatible specification" in issue for issue in validate(config)))
		config = example_catalog("driver")
		del config["records"]["ilL-Webflow-Product"][0]["driver_template"]
		self.assertTrue(any("matching product template" in issue for issue in validate(config)))

	def test_unresolved_links_are_rejected(self):
		config = example_catalog("led-sheet")
		config["records"]["ilL-LED-Sheet-Template"][0]["leader_cable_item"] = "TYPO"
		with self.assertRaisesRegex(ValueError, "unresolved Item / TYPO"):
			prepare_catalog(config)

	def test_ambiguous_variants_are_rejected_even_when_hidden_axes_differ(self):
		config = example_catalog("driver")
		template = config["records"]["ilL-Driver-Template"][0]
		variant = {**template["variants"][0], "input_protocol": "DALI", "is_default": 0}
		template["variants"].append(variant)
		with self.assertRaisesRegex(ValueError, "ambiguous variants"):
			prepare_catalog(config)

	def test_engineering_contract_is_enforced(self):
		for doctype, product, field, value in (
			("ilL-Spec-Driver", "driver", "usable_load_factor", 1.1),
			("ilL-Spec-LED Tape", "tape", "input_protocol", ""),
			("ilL-Spec-LED-Sheet", "led-sheet", "sheet_width_ft", 0),
			("ilL-Spec-Controller", "controller", "channels", 1.5),
		):
			with self.subTest(doctype=doctype):
				config = example_catalog(product)
				config["records"][doctype][0][field] = value
				self.assertTrue(any(field in error for error in validate(config)))

	def test_unknown_fields_invalid_enums_and_nonfinite_values_are_rejected(self):
		for key, value in (
			("typo", 1),
			("max_wattage", math.inf),
			("output_type", "Wrong"),
			("outputs_count", "two"),
		):
			with self.subTest(key=key):
				config = example_catalog("driver")
				config["records"]["ilL-Spec-Driver"][0][key] = value
				with self.assertRaisesRegex(ValueError, key):
					prepare_catalog(config)

	def test_circular_reverse_links_explain_recovery(self):
		config = example_catalog("driver")
		config["records"]["ilL-Driver-Template"][0]["webflow_product"] = "example-driver"
		with self.assertRaisesRegex(ValueError, "Circular import links"):
			prepare_catalog(config)

	def test_same_doctype_dependencies_split_into_ordered_batches(self):
		config = example_catalog("driver")
		config["records"]["Item Group"] = [
			{"item_group_name": "Products", "parent_item_group": "Example Parent"},
			{"item_group_name": "Example Parent", "is_group": 1},
		]
		_, batches, _ = prepare_catalog(config)
		groups = [rows for doctype, rows in batches if doctype == "Item Group"]
		self.assertEqual(len(groups), 2)
		self.assertEqual(groups[0][0]["item_group_name"], "Example Parent")

	def test_duplicate_names_and_missing_prompt_names_are_rejected(self):
		config = example_catalog("driver")
		config["records"]["Item"].append(dict(config["records"]["Item"][0]))
		with self.assertRaisesRegex(ValueError, "duplicate record"):
			prepare_catalog(config)
		config = example_catalog("driver")
		config["records"]["ilL-Attribute-LED Package"] = [{"code": "SW", "spectrum_type": "Static White"}]
		self.assertTrue(validate(config))

	def test_dynamic_links_are_checked(self):
		config = example_catalog("led-sheet")
		config["records"]["ilL-LED-Sheet-Template"][0]["allowed_options"][0]["attribute_link"] = "TYPO"
		with self.assertRaisesRegex(ValueError, "unresolved ilL-Attribute-CCT / TYPO"):
			prepare_catalog(config)

	def test_builder_settings_are_accepted_but_must_be_a_mapping(self):
		config = example_catalog("fixture")
		config["builder"] = {
			"recipes": [{"name": "Endcaps", "doctype": "ilL-Rel-Endcap-Map", "axes": [], "fields": {}}]
		}
		self.assertEqual(validate(config), [])
		config["builder"] = ["not", "a", "mapping"]
		with self.assertRaisesRegex(ValueError, "builder must be a mapping"):
			prepare_catalog(config)


if __name__ == "__main__":
	unittest.main()
