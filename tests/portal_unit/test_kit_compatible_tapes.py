"""CAD catalog plan WP2: which tape templates fit an extrusion kit."""

import io
import runpy
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

SEED = Path(__file__).resolve().parents[2] / "tools/seed_imports/kit_compatible_tapes.py"
KIT_DOCTYPE = ROOT + ".doctype.ill_extrusion_kit_template.ill_extrusion_kit_template"


class Derive(unittest.TestCase):
	def setUp(self):
		self.seed = runpy.run_path(str(SEED))
		self.kits = [
			{"name": "KIT-RA01", "default_profile_spec": "CH-RA01-BK", "default_profile_family": "RA01"},
			{"name": "KIT-SOLO", "default_profile_spec": "CH-SOLO", "default_profile_family": ""},
			{"name": "KIT-FAM", "default_profile_spec": None, "default_profile_family": "ra01"},
		]
		self.fixtures = [
			{"name": "ILL-RA01-SW", "default_profile_spec": "CH-RA01-SV"},
			{"name": "ILL-RA01-TW", "default_profile_spec": None, "default_profile_family": "RA01"},
		]
		self.profile_family = {"CH-RA01-BK": "RA01", "CH-RA01-SV": "RA01", "CH-SOLO": "SOLO"}
		self.fixture_offerings = {"ILL-RA01-SW": ["O-SW-1", "O-SW-2", "O-SW-3"], "ILL-RA01-TW": ["O-TW-1"]}
		self.offering_spec = {"O-SW-1": "SPEC-SW", "O-SW-2": "SPEC-SW", "O-SW-3": "SPEC-SW", "O-TW-1": "SPEC-TW"}
		self.tapes = [
			{"name": "led-hd-sw", "product_category": "LED Tape", "specs": ["SPEC-SW"]},
			{"name": "cob-tw", "product_category": "COB Tape", "specs": ["SPEC-TW"]},
			{"name": "non-sw", "product_category": "LED Neon", "specs": ["SPEC-SW"]},
		]

	def derived(self):
		return self.seed["derive"](
			self.kits, self.fixtures, self.profile_family, self.fixture_offerings, self.offering_spec, self.tapes
		)

	def test_tapes_come_from_linear_templates_on_the_same_profile_family(self):
		derived = self.derived()
		self.assertEqual(derived["KIT-RA01"], [("led-hd-sw", 3), ("cob-tw", 1)])
		self.assertEqual(derived["KIT-FAM"], [("led-hd-sw", 3), ("cob-tw", 1)])  # family code, any case
		self.assertEqual(derived["KIT-SOLO"], [])

	def test_neon_never_goes_in_a_kit(self):
		self.assertNotIn("non-sw", [name for name, _count in self.derived()["KIT-RA01"]])

	def test_plan_keeps_hand_edits_and_reports_kits_to_enter_by_hand(self):
		rows = self.seed["plan"](self.derived(), {"KIT-FAM": ["cob-tw"]}, {"led-hd-sw": "LED Tape", "cob-tw": "COB Tape"})
		added = [(row["kit_template"], row["tape_template"], row["is_default"]) for row in rows if row["action"] == "add"]
		self.assertEqual(added, [("KIT-RA01", "led-hd-sw", 1), ("KIT-RA01", "cob-tw", 0)])
		actions = {row["kit_template"]: row["action"] for row in rows if row["action"] != "add"}
		self.assertTrue(actions["KIT-FAM"].startswith("kept"))
		self.assertTrue(actions["KIT-SOLO"].startswith("none"))

	def test_run_is_a_dry_run_by_default_and_writes_child_rows_only_on_commit(self):
		frappe = types.ModuleType("frappe")
		data = {
			"kits": self.kits,
			"fixtures": self.fixtures,
			"profile_family": self.profile_family,
			"fixture_offerings": self.fixture_offerings,
			"offering_spec": self.offering_spec,
			"tape_templates": self.tapes,
			"existing": {},
		}
		frappe.db = MagicMock()
		docs = []
		frappe.get_doc = lambda values: docs.append(values) or MagicMock()
		run = self.seed["run"]
		globals_ = run.__globals__
		original = globals_["load"]
		globals_["load"] = lambda _frappe: data
		import sys

		sys.modules["frappe"], saved = frappe, sys.modules.get("frappe")
		try:
			out = io.StringIO()
			result = run(out=out)
			self.assertEqual((result["added"], result["kits"], result["unmatched"]), (4, 2, ["KIT-SOLO"]))
			self.assertEqual(docs, [])
			frappe.db.commit.assert_not_called()
			self.assertIn("Dry run", out.getvalue())
			run(dry_run=False, out=io.StringIO())
			self.assertEqual(
				[(doc["parent"], doc["tape_template"], doc["is_default"], doc["idx"]) for doc in docs],
				[("KIT-FAM", "led-hd-sw", 1, 1), ("KIT-FAM", "cob-tw", 0, 2), ("KIT-RA01", "led-hd-sw", 1, 1), ("KIT-RA01", "cob-tw", 0, 2)],
			)
			self.assertEqual({doc["parentfield"] for doc in docs}, {"compatible_tapes"})
			frappe.db.commit.assert_called_once()
		finally:
			globals_["load"] = original
			if saved is not None:
				sys.modules["frappe"] = saved
			else:
				del sys.modules["frappe"]


class KitTemplateValidation(unittest.TestCase):
	def validate(self, rows, categories):
		extras = {
			"frappe.model": types.SimpleNamespace(),
			"frappe.model.document": types.SimpleNamespace(Document=object),
			ROOT: types.SimpleNamespace(template_link=MagicMock(), template_listing=MagicMock()),
			ROOT + ".template_link": MagicMock(),
			ROOT + ".template_listing": MagicMock(),
			ROOT + ".web_listing": types.SimpleNamespace(apply_product_status=MagicMock()),
		}
		with load_service(KIT_DOCTYPE, extras) as (module, frappe):
			frappe.get_all.side_effect = lambda doctype, **kwargs: [
				(name, category) for name, category in categories.items() if name in kwargs["filters"]["name"][1]
			]
			doc = module.ilLExtrusionKitTemplate()
			doc.get = lambda field: rows if field == "compatible_tapes" else None
			doc._validate_compatible_tapes()

	def row(self, idx, template, default=0):
		return Record(idx=idx, tape_template=template, is_default=default)

	def test_led_and_cob_tapes_with_one_default_pass(self):
		self.validate([self.row(1, "led-hd-sw", 1), self.row(2, "cob-sd-sw")], {"led-hd-sw": "LED Tape", "cob-sd-sw": "COB Tape"})

	def test_neon_duplicates_and_two_defaults_are_refused(self):
		with self.assertRaisesRegex(ValueError, "not LED or COB"):
			self.validate([self.row(1, "non-pnc-sw")], {"non-pnc-sw": "LED Neon"})
		with self.assertRaisesRegex(ValueError, "listed twice"):
			self.validate([self.row(1, "led-hd-sw"), self.row(2, "led-hd-sw")], {"led-hd-sw": "LED Tape"})
		with self.assertRaisesRegex(ValueError, "one compatible tape"):
			self.validate(
				[self.row(1, "led-hd-sw", 1), self.row(2, "cob-sd-sw", 1)], {"led-hd-sw": "LED Tape", "cob-sd-sw": "COB Tape"}
			)


if __name__ == "__main__":
	unittest.main()
