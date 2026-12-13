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
