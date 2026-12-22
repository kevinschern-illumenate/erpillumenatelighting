"""Delivered lumens per foot on the fixture template (owner, 2026-11-13)."""

import unittest

from test_services import ROOT, load_service

LEVELS = [
	{"name": n, "output_level_name": n, "value": v}
	for n, v in (
		("50lm/ft", 50),
		("100 lm/ft", 100),
		("200 lm/ft", 200),
		("250 lm/ft", 250),
		("300 lm/ft", 300),
		("400 lm/ft", 400),
		("500 lm/ft", 500),
		("750 lm/ft", 750),
		("1000 lm/ft", 1000),
		("1250 lm/ft", 1250),
		("1500 lm/ft", 1500),
	)
]
TAPES = [(lumens, None) for lumens in (100, 200, 300, 400, 500, 750, 1000, 1250, 1500)]


class DeliveredLumens(unittest.TestCase):
	def module(self):
		context = load_service(ROOT + ".template_delivered_lumens")
		module, _frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		return module

	def test_each_tape_goes_to_its_nearest_level_and_the_nearer_wins(self):
		module = self.module()
		rows = module.table([("White", 0.56)], TAPES, LEVELS)
		self.assertEqual(
			[(row["output_level"], row["lumens"]) for row in rows],
			[
				("50lm/ft", "56"),
				("100 lm/ft", "112"),
				("200 lm/ft", "224"),  # 224 beats 168 (from the 300 tape) for 200
				("300 lm/ft", "280"),
				("400 lm/ft", "420"),
				("500 lm/ft", "560"),
				("750 lm/ft", "700"),  # 700 beats 840 for 750; nothing above
			],
		)

	def test_every_lens_has_a_value_or_a_dash_at_each_output(self):
		module = self.module()
		rows = module.table(
			[("White", 0.56), ("White Lens / Hex Louver", 0.56), ("Black", 0.32)],
			[(100, None), (200, None), (1500, "White")],
			LEVELS,
		)
		by_level = {}
		for row in rows:
			by_level.setdefault(row["output_level"], []).append((row["lens"], row["lumens"]))
		# Lenses with the same Transmission each keep their own value.
		self.assertEqual(
			by_level["50lm/ft"], [("White", "56"), ("White Lens / Hex Louver", "56"), ("Black", "64")]
		)
		# The 1500 tape is limited to White: the others do not reach 750, so a dash, never 0.
		self.assertEqual(
			by_level["750 lm/ft"],
			[("White", "840"), ("White Lens / Hex Louver", "\u2014"), ("Black", "\u2014")],
		)
		self.assertNotIn("1000 lm/ft", by_level)
		self.assertEqual(module.table([("White", 0.56)], [(226.07, None)], LEVELS)[0]["lumens"], "127")
		# 742.5 rounds up; 100 x 0.56 (float noise 56.000...01) stays 56.
		self.assertEqual(module.table([("Clear", 0.99)], [(750, None)], LEVELS)[0]["lumens"], "743")

	def test_the_lenses_come_from_the_allowed_options_and_their_records(self):
		context = load_service(ROOT + ".template_delivered_lumens")
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		records = {
			"White": {"code": "WH", "transmission": 0.56},
			"Black": {"code": "BK", "transmission": 0.32},
			"Amber": {"code": "AM", "transmission": 40},
			"White Lens / Hex Louver": {"code": "WX", "transmission": 0.5},
			"Clear Optical Lens": {"code": "OP", "transmission": 0},
		}
		frappe.db.get_value = lambda _doctype, name, *_args, **_kwargs: records[name]
		options = [
			{"option_type": "Lens Appearance", "lens_appearance": name, "is_active": active}
			for name, active in (
				("Amber", 1),
				("Black", 0),
				("White Lens / Hex Louver", 1),
				("Clear Optical Lens", 1),
				("White", 1),
			)
		]
		# White keeps its place in front; a lens this code has never heard of needs only its record.
		self.assertEqual(
			module.template_lenses({"allowed_options": options}),
			# 0 is a lens that loses no light (owner, 2026-12-22), not a lens to leave out.
			[("White", 0.56), ("Amber", 0.4), ("White Lens / Hex Louver", 0.5), ("Clear Optical Lens", 1.0)],
		)

	def test_only_per_foot_levels_count(self):
		module = self.module()
		self.assertTrue(module.per_foot({"output_level_name": "50lm/ft"}))
		self.assertTrue(module.per_foot({"output_level_name": "500 lm/ft"}))
		self.assertFalse(module.per_foot({"output_level_name": "550 lm / sqft"}))
		self.assertEqual(module.transmission_fraction(56), 0.56)
		self.assertEqual(module.transmission_fraction(0.56), 0.56)
		self.assertEqual(module.transmission_fraction(0), 1.0)
		self.assertEqual(module.transmission_fraction(None), 1.0)


if __name__ == "__main__":
	unittest.main()
