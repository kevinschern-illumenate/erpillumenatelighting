"""Recipes 2 (speed PDR C1-C3): Steps bodies and the defaults inputs read from the site."""

import unittest

from illumenate_lighting.illumenate_lighting.catalog_studio import steps

BODY = {
	"schema_version": 3,
	"job": "Extend",
	"inputs": {
		"family": {"type": "pick", "doctype": "ilL-Spec-Profile"},
		"ccts": {
			"type": "pick",
			"doctype": "ilL-Attribute-CCT",
			"many": True,
			"default": {
				"from": {"doctype": "Offer", "field": "cct", "filters": [["family", "=", "{family}"]]}
			},
		},
		"first": {"type": "text", "default": {"from": {"doctype": "Offer", "field": "cct", "filters": []}}},
		"hidden": {"type": "text", "default": {"from": {"doctype": "Secret", "field": "x"}}},
	},
	"steps": [
		{"open": {"doctype": "ilL-Fixture-Template", "names": "{family}"}},
		{"create": {"doctype": "Item"}},
	],
}


class Validate(unittest.TestCase):
	def test_a_good_body_passes_and_names_its_doctype(self):
		self.assertEqual(steps.validate(BODY), [])
		self.assertEqual(steps.target_doctype(BODY), "Item", "a create wins over an open")

	def test_problems_are_named(self):
		problems = steps.validate(
			{
				"inputs": {"x": {"type": "pick"}, "y": {"type": "nope"}},
				"steps": [{"create": {}, "open": {}}],
				"job": "?",
			}
		)
		self.assertIn("Input x: a pick needs a DocType", problems)
		self.assertTrue(any(problem.startswith("Input y: type is one of") for problem in problems))
		self.assertTrue(any(problem.startswith("Step 1: one of") for problem in problems))
		self.assertTrue(any(problem.startswith("job is one of") for problem in problems))
		self.assertEqual(steps.validate({"steps": []}), ["A Steps recipe needs at least one step"])


class SiteDefaults(unittest.TestCase):
	def setUp(self):
		self.calls = []

		def get_list(doctype, filters, fields, distinct, limit_page_length):
			self.calls.append((doctype, filters))
			rows = [{"family": "RA01", "cct": c} for c in ("3000K", "3500K", "3000K")] + [
				{"family": "SH02", "cct": "4000K"}
			]
			return [{"cct": row["cct"]} for row in rows if all(row[f] == v for f, _, v in filters)]

		self.get_list = get_list

	def test_defaults_fill_from_entered_inputs(self):
		found = steps.site_defaults(
			BODY["inputs"], {"family": "RA01"}, self.get_list, lambda doctype: doctype != "Secret"
		)
		self.assertEqual(found["ccts"], ["3000K", "3500K"])
		self.assertEqual(found["first"], "3000K")
		self.assertNotIn("hidden", found, "a DocType the user cannot read is left out")
		self.assertIn(("Offer", [["family", "=", "RA01"]]), self.calls)

	def test_a_default_that_needs_an_empty_input_waits(self):
		found = steps.site_defaults(BODY["inputs"], {}, self.get_list, lambda doctype: True)
		self.assertNotIn("ccts", found)
		self.assertEqual(found["first"], "3000K")


if __name__ == "__main__":
	unittest.main()


# Wave 1 (S4) and wave 2 (S8) of the speed PDR.
LIBRARY = "N1 N2 N3 N4 N5 N6 N7 N8 N9 N10 N11 N12 E1 E2 E3 E4 E5 E6 E7 E8 E9 W1 W2 W3 CP1 CP2 CP3 M1 M2 M3 M4 M5 M6".split()


class Library(unittest.TestCase):
	"""The recipe library (speed PDR S4) as the patch loads it."""

	@classmethod
	def setUpClass(cls):
		import json

		from illumenate_lighting.illumenate_lighting.catalog_studio import recipes

		cls.recipes = recipes
		cls.library = json.loads(recipes.LIBRARY.read_text(encoding="utf-8"))
		cls.rows = recipes.library_rows(cls.library)

	def test_the_library_loads_as_built_in_steps_recipes(self):
		self.assertEqual(
			sorted(row["source"] for row in self.rows),
			sorted(f"library3:{code}" for code in LIBRARY),
		)
		for row in self.rows:
			with self.subTest(row=row["source"]):
				self.assertEqual(row["kind"], "Steps")
				self.assertEqual(steps.validate(row["body"]), [])
				self.assertEqual(row["body"]["schema_version"], 3)
				self.assertIn(row["product_type"], self.recipes.JOB_LABELS.values())
				self.assertTrue(steps.target_doctype(row["body"]))
		top = next(row for row in self.rows if row["source"] == "library3:N2")
		self.assertEqual(
			(top["recipe_name"], top["product_type"], steps.target_doctype(top["body"])),
			("LED packages for an existing profile", "New products", "ilL-Fixture-Template"),
		)

	def test_fixed_starters_point_to_the_recipe_that_asks(self):
		import json

		starters = json.loads(self.recipes.STARTERS.read_text(encoding="utf-8"))
		rows = {row["source"]: row for row in self.recipes.builtin_rows(starters, {})}
		labels = {item["label"] for item in self.library}
		for starter, successor in self.recipes.SUCCESSORS.items():
			with self.subTest(starter=starter):
				self.assertIn(successor, labels)
				self.assertIn(f'use "{successor}"', rows[f"library:{starter}"]["description"])
		self.assertEqual(
			set(self.recipes.SUCCESSORS),
			{item["id"] for item in starters},
			"every fixed starter has a successor",
		)
