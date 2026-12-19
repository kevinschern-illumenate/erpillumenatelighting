"""Extrusion kits list every tape that fits (owner, 2026-12-16): a tape whose Tape Width (mm)
is at most the kit's Tape compatibility size is a Calculated compatible tape, refreshed when
the kit or the tape is saved. Rows added by hand are never touched."""

import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

KIT_MODULE = ROOT + ".doctype.ill_extrusion_kit_template.ill_extrusion_kit_template"
TAPE_MODULE = ROOT + ".doctype.ill_tape_neon_template.ill_tape_neon_template"


class Doc:
	"""Just enough of frappe's Document for the child-table code."""

	def get(self, field):
		return getattr(self, field, None)

	def set(self, field, rows):
		setattr(self, field, list(rows))

	def append(self, field, values):
		getattr(self, field).append(Record({"is_default": 0, "notes": None, **values}))


def stubs():
	document = types.ModuleType("frappe.model.document")
	document.Document = Doc
	model = types.ModuleType("frappe.model")
	model.document = document
	link = types.ModuleType(ROOT + ".template_link")
	link.validate_template = link.on_template_update = link.on_template_trash = lambda doc: None
	listing = types.ModuleType(ROOT + ".template_listing")
	listing.refresh_template = listing.push_to_product = lambda doc: None
	web = types.ModuleType(ROOT + ".web_listing")
	web.apply_product_status = lambda doc: None
	return {
		"frappe.model": model,
		"frappe.model.document": document,
		link.__name__: link,
		listing.__name__: listing,
		web.__name__: web,
	}


class KitCase(unittest.TestCase):
	def setUp(self):
		context = load_service(KIT_MODULE, stubs())
		self.module, self.frappe = context.__enter__()
		self.frappe.log_error = MagicMock()
		self.addCleanup(context.__exit__, None, None, None)


class Fits(KitCase):
	def test_a_tape_fits_up_to_and_including_the_kit_size(self):
		fits = self.module.tape_fits
		self.assertTrue(fits("LED Tape", "Active", 10, 12.9, True))
		self.assertTrue(fits("COB Tape", "Active + Live", 12.9, 12.9, True))
		self.assertFalse(fits("LED Tape", "Active", 13, 12.9, True))

	def test_neon_inactive_and_missing_values_never_fit(self):
		fits = self.module.tape_fits
		self.assertFalse(fits("LED Neon", "Active", 8, 12.9, True))
		self.assertFalse(fits("LED Tape", "Discontinued", 8, 12.9, True))
		self.assertFalse(fits("LED Tape", "Archived", 8, 12.9, True))
		self.assertFalse(fits("LED Tape", "Draft", 8, 12.9, True))
		self.assertFalse(fits("LED Tape", "Internal Only", 8, 12.9, True))
		self.assertFalse(fits("LED Tape", None, 8, 12.9, True))
		self.assertFalse(fits("LED Tape", "Active", None, 12.9, True))
		self.assertFalse(fits("LED Tape", "Active", 8, None, True))
		self.assertFalse(fits("LED Tape", "Active", 8, 0, True))

	def test_a_tape_without_a_published_webflow_product_never_fits(self):
		# Owner, 2026-12-17.
		self.assertFalse(self.module.tape_fits("LED Tape", "Active", 8, 12.9, False))

	def test_a_kit_without_a_size_queries_nothing(self):
		self.assertEqual(self.module.fitting_tapes(None), [])
		self.assertEqual(self.module.fitting_tapes(0), [])
		self.frappe.get_all.assert_not_called()

	def test_the_query_uses_the_same_rules(self):
		calls = []

		def get_all(doctype, **kw):
			calls.append((doctype, kw))
			if doctype == "ilL-Webflow-Product":
				self.assertEqual(kw["filters"]["webflow_status"], "Published")
				return [name for name in kw["filters"]["name"][1] if name == "led-a"]
			return [
				Record(name="LED-A", webflow_product="led-a"),
				Record(name="COB-DRAFT", webflow_product="cob-draft"),
				Record(name="NO-PRODUCT", webflow_product=None),
			]

		self.frappe.get_all.side_effect = get_all
		self.assertEqual(self.module.fitting_tapes(12.9), ["LED-A"])
		filters = calls[0][1]["filters"]
		self.assertIn(["tape_width_mm", "<=", 12.9], filters)
		self.assertIn(["tape_width_mm", ">", 0], filters)
		self.assertIn(["product_category", "in", ("LED Tape", "COB Tape")], filters)
		self.assertIn(["product_status", "in", ("Active", "Active + Live")], filters)


class KitSave(KitCase):
	def test_calculated_rows_follow_the_fit_and_hand_rows_stay(self):
		kit = self.module.ilLExtrusionKitTemplate()
		kit.tape_compatibility_size_mm = 12.9
		kit.compatible_tapes = [
			Record(tape_template="HAND-FITS", calculated=0, is_default=0, notes="picked"),
			Record(tape_template="CALC-KEPT", calculated=1, is_default=1, notes="note"),
			Record(tape_template="CALC-GONE", calculated=1, is_default=0, notes=None),
			Record(tape_template="HAND-WIDE", calculated=0, is_default=0, notes=None),
		]
		self.module.fitting_tapes = lambda size: ["CALC-KEPT", "HAND-FITS", "NEW"]
		kit._calculate_compatible_tapes()
		self.assertEqual(
			[(r.tape_template, r.calculated, r.is_default, r.notes) for r in kit.compatible_tapes],
			[
				("HAND-FITS", 0, 0, "picked"),
				("CALC-KEPT", 1, 1, "note"),
				("HAND-WIDE", 0, 0, None),
				("NEW", 1, 0, None),
			],
		)

	def test_clearing_the_size_removes_only_calculated_rows(self):
		kit = self.module.ilLExtrusionKitTemplate()
		kit.tape_compatibility_size_mm = None
		kit.compatible_tapes = [
			Record(tape_template="HAND", calculated=0),
			Record(tape_template="CALC", calculated=1),
		]
		kit._calculate_compatible_tapes()
		self.assertEqual([r.tape_template for r in kit.compatible_tapes], ["HAND"])


class TapeSave(KitCase):
	def refresh(self, width, save_error=None, published=True):
		self.frappe.get_all.side_effect = lambda doctype, **kw: {
			"ilL-Webflow-Product": ["led-a"] if published else [],
			"ilL-Child-Kit-Compatible-Tape": [
				Record(parent="LISTED", calculated=1),
				Record(parent="HAND", calculated=0),
			],
			"ilL-Extrusion-Kit-Template": [
				Record(name="LISTED", tape_compatibility_size_mm=10),
				Record(name="HAND", tape_compatibility_size_mm=10),
				Record(name="NEW-FIT", tape_compatibility_size_mm=10),
				Record(name="NARROW", tape_compatibility_size_mm=5),
				Record(name="NO-SIZE", tape_compatibility_size_mm=None),
			],
		}[doctype]
		saved = []
		kit = MagicMock()
		kit.save.side_effect = save_error
		self.frappe.get_doc.side_effect = lambda doctype, name: saved.append(name) or kit
		tape = Record(
			name="LED-A",
			product_category="LED Tape",
			product_status="Active",
			tape_width_mm=width,
			webflow_product="led-a",
		)
		self.module.refresh_kits_for_tape(tape)
		return saved

	def test_only_kits_whose_list_changes_are_saved(self):
		self.assertEqual(self.refresh(8), ["NEW-FIT"])
		self.assertEqual(self.refresh(12), ["LISTED"])
		# The tape's product going off Published removes it where it was calculated.
		self.assertEqual(self.refresh(8, published=False), ["LISTED"])
		self.frappe.msgprint.assert_not_called()

	def test_a_kit_that_cannot_save_is_reported_without_blocking_the_tape(self):
		self.assertEqual(self.refresh(8, save_error=ValueError("bad finish")), ["NEW-FIT"])
		self.frappe.db.rollback.assert_called_once_with(save_point="kit_tape_refresh")
		self.assertIn("NEW-FIT: bad finish", self.frappe.msgprint.call_args.args[0])


class TapeProducts(KitCase):
	"""A kit's tape list changing re-saves those tapes' products (owner, 2026-12-19)."""

	def test_only_added_or_removed_tapes_are_named(self):
		before = Record(compatible_tapes=[Record(tape_template="A"), Record(tape_template="B")])
		after = Record(compatible_tapes=[Record(tape_template="B"), Record(tape_template="C")])
		self.assertEqual(self.module.changed_tapes(before, after), {"A", "C"})
		self.assertEqual(self.module.changed_tapes(None, after), {"B", "C"})

	def test_tape_products_are_saved_and_failures_reported(self):
		self.frappe.db.get_value.side_effect = lambda doctype, name, field: {"A": "a", "C": "c"}.get(name)
		self.frappe.db.exists.return_value = True
		saved = []
		product = MagicMock()
		product.save.side_effect = [None, ValueError("bad")]
		self.frappe.get_doc.side_effect = lambda doctype, name: saved.append(name) or product
		self.module.save_tape_products({"C", "A", "NO-PRODUCT", None})
		self.assertEqual(saved, ["a", "c"])
		self.frappe.db.rollback.assert_called_once_with(save_point="tape_kit_refresh")
		self.assertIn("c: bad", self.frappe.msgprint.call_args.args[0])


class TapeTrigger(unittest.TestCase):
	def test_tape_save_refreshes_kits_only_when_fit_fields_change(self):
		kit_module = types.ModuleType(KIT_MODULE)
		kit_module.refresh_kits_for_tape = MagicMock()
		kit_module.COMPATIBLE_TAPE_CATEGORIES = ("LED Tape", "COB Tape")
		contract = types.ModuleType(ROOT + ".api.configuration_contract")
		contract.TAPE_NEON_CATEGORIES = ()
		contract.spec_categories_for = lambda category: ()
		with load_service(TAPE_MODULE, {**stubs(), KIT_MODULE: kit_module, contract.__name__: contract}) as (
			module,
			_frappe,
		):
			tape = module.ilLTapeNeonTemplate()
			tape.changed = set()
			tape.has_value_changed = lambda field: field in tape.changed
			tape.on_update()
			kit_module.refresh_kits_for_tape.assert_not_called()
			for field in ("tape_width_mm", "product_category", "product_status", "webflow_product"):
				tape.changed = {field}
				tape.on_update()
			self.assertEqual(kit_module.refresh_kits_for_tape.call_count, 4)


class TapeWidthRequired(unittest.TestCase):
	"""LED and COB tape need a Tape Width above 0; neon needs none (owner, 2026-12-19)."""

	def test_led_and_cob_need_a_width(self):
		kit_module = types.ModuleType(KIT_MODULE)
		kit_module.refresh_kits_for_tape = MagicMock()
		kit_module.COMPATIBLE_TAPE_CATEGORIES = ("LED Tape", "COB Tape")
		contract = types.ModuleType(ROOT + ".api.configuration_contract")
		contract.TAPE_NEON_CATEGORIES = ()
		contract.spec_categories_for = lambda category: ()
		with load_service(TAPE_MODULE, {**stubs(), KIT_MODULE: kit_module, contract.__name__: contract}) as (
			module,
			frappe,
		):
			frappe.throw = MagicMock(side_effect=ValueError)
			tape = module.ilLTapeNeonTemplate()
			for category in ("LED Tape", "COB Tape"):
				for width in (None, 0):
					tape.product_category, tape.tape_width_mm = category, width
					with self.assertRaises(ValueError):
						tape._validate_tape_width()
				tape.tape_width_mm = 8
				tape._validate_tape_width()
			tape.product_category, tape.tape_width_mm = "LED Neon", None
			tape._validate_tape_width()


if __name__ == "__main__":
	unittest.main()
