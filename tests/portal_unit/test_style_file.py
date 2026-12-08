"""Run styles from AutoCAD (ILSTYLEOUT, ilstyles/1) saved as presets on the Resources page."""

import base64
import json
import re
import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

MODULE = ROOT + ".portal.style_file"
KIT = {
	"label": "Cove kit",
	"code": "COVE",
	"family": "Extrusion Kit",
	"template": "KIT-AZ01",
	"selections": {"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip", "unit_price": 4},
	"tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "3000K"}},
}
TAPE = {"label": "HD 27K", "family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "2700K"}, "preset": "HD 27K"}


def encode(value):
	text = value if isinstance(value, str) else json.dumps(value)
	return base64.b64encode(text.encode()).decode()


def style_file(*styles):
	return {"schema": "ilstyles/1", "toolkit": {"version": "0.10.0"}, "drawing": "job.dwg", "styles": list(styles)}


class StyleFile(unittest.TestCase):
	def setUp(self):
		self.saved, self.existing, self.problems = [], [], {}
		self.actor = types.SimpleNamespace(user="drafter@dealer.test", customer="CUST-A", is_internal=False)
		self.cad_open = True

		def save(actor, label, request, shared_with_company=None, preset=None, cad_code=None, cad_enabled=None, is_global=None):
			if cad_code == "TAKEN":
				raise ValueError("Drawing code TAKEN is already used by another preset")
			self.saved.append({"label": label, "request": request, "cad_code": cad_code, "shared": shared_with_company, "global": is_global})
			return Record(name=f"PRE-{len(self.saved)}", label=label, cad_code=cad_code)

		presets = types.SimpleNamespace(
			DOCTYPE="ilL-Configuration-Preset",
			GLOBAL="is_global",
			CAD_CODE=re.compile(r"^[A-Z0-9][A-Z0-9-]{0,23}$"),
			global_supported=lambda: True,
			save=save,
			global_code_warnings=lambda doc: [],
			template_problem=lambda family, template: self.problems.get(template),
			_actor=MagicMock(),
		)
		self.presets = presets
		self.extras = {
			ROOT + ".portal.presets": presets,
			ROOT + ".portal.site_flags": types.SimpleNamespace(presets_enabled=lambda: True),
			ROOT + ".system_design.cad_access": types.SimpleNamespace(enabled_for=lambda user=None: self.cad_open),
			ROOT + ".portal.access": types.SimpleNamespace(get_actor=lambda user=None: self.actor),
			ROOT + ".api.build_artifacts": types.SimpleNamespace(atomic_build=lambda function: function),
		}

	def run_module(self, call):
		"""Run CALL(style_file) with the real drawing_import helpers on the same Frappe double."""
		with load_service(ROOT + ".portal.drawing_import", self.extras) as (drawing_import, _outer):
			extras = {**self.extras, ROOT + ".portal.drawing_import": drawing_import}
			with load_service(MODULE, extras) as (module, frappe):
				frappe.get_all.side_effect = lambda doctype, **kwargs: (
					list(self.existing) if doctype == "ilL-Configuration-Preset" else []
				)
				frappe.db.exists.return_value = True
				drawing_import.frappe = frappe
				self.frappe = frappe
				return call(module)

	def test_reading_a_file_keeps_valid_styles_and_says_why_others_are_left_out(self):
		value = style_file(KIT, TAPE, {"label": "Toaster", "family": "Toaster", "template": "T"}, {"family": "LED Tape"}, "x")
		styles, problems = self.run_module(lambda module: module.read_style_file(encode(value)))
		self.assertEqual([style["template"] for style, _run, _label, _code in styles], ["KIT-AZ01", "led-hd-sw"])
		self.assertEqual(styles[0][2:], ("Cove kit", "COVE"))
		self.assertEqual(styles[0][0]["tape"]["template"], "led-hd-sw")
		self.assertEqual(len(problems), 3)
		self.assertIn("Style 3 (Toaster): Toaster is not a family a preset can hold", problems[0])
		self.assertIn("no template", problems[1])

	def test_a_file_in_the_windows_code_page_is_read(self):
		# AutoCAD writes in the Windows code page: a degree sign in a style name is byte 0xB0, not UTF-8.
		value = style_file({**KIT, "label": "Cove kit 90\u00b0"})
		content = base64.b64encode(json.dumps(value, ensure_ascii=False).encode("cp1252")).decode()
		styles, _problems = self.run_module(lambda module: module.read_style_file(content))
		self.assertEqual(styles[0][2], "Cove kit 90\u00b0")

	def test_files_that_are_not_style_files_are_refused(self):
		for content, message in (
			("not base64!", "styles file ILSTYLEOUT wrote"),
			(encode("{nope"), "not valid JSON"),
			(encode({"schema": "ilq/2"}), "not a styles file"),
			(encode({"schema": "ilstyles/1", "styles": [{}] * 201}), "up to 200"),
		):
			with self.subTest(message), self.assertRaisesRegex(ValueError, message):
				self.run_module(lambda module, content=content: module.read_style_file(content))
		bad_tape = style_file({**KIT, "tape": {"family": "LED Neon", "template": "non-pnc-sw"}})
		_styles, problems = self.run_module(lambda module: module.read_style_file(encode(bad_tape)))
		self.assertIn("not an LED or COB tape template", problems[0])

	def test_preview_lists_each_style_once_marked_saved_or_not_offered(self):
		self.problems["led-hd-sw"] = "led-hd-sw is no longer offered"
		value = style_file(KIT, KIT, {**TAPE, "template": "cob-fc-sw", "family": "COB Tape"})
		result = self.run_module(lambda module: module.preview_style_file("job-styles.json", encode(value)))
		self.assertEqual(len(result["styles"]), 2, "the same style twice is listed once")
		kit = next(row for row in result["styles"] if row["template"] == "KIT-AZ01")
		self.assertEqual((kit["label"], kit["cad_code"]), ("Cove kit", "COVE"))
		self.assertEqual(kit["problem"], "led-hd-sw is no longer offered", "the kit's tape is checked too")
		self.assertNotIn("runs", kit)
		self.assertFalse(result["can_save_global"])

	def test_a_style_a_preset_already_holds_says_so(self):
		with load_service(ROOT + ".portal.drawing_import", self.extras) as (drawing_import, _frappe):
			style = {key: KIT[key] for key in ("family", "template", "selections", "tape")}
			request = drawing_import.style_request(style)
		self.existing = [Record(name="P9", label="Our cove", request_json=json.dumps(request))]
		result = self.run_module(lambda module: module.preview_style_file("f.json", encode(style_file(KIT))))
		self.assertEqual(result["styles"][0]["saved_as"], "Our cove")

	def test_import_saves_the_ticked_styles_and_warns_about_refusals(self):
		value = encode(style_file(KIT, {**TAPE, "preset": None, "label": "Other"}))
		keys = [row["key"] for row in self.run_module(lambda module: module.preview_style_file("f.json", value))["styles"]]
		wanted = [
			{"key": keys[0], "label": "Cove kit", "cad_code": "COVE", "shared": True},
			{"key": keys[1], "label": "Taken", "cad_code": "TAKEN"},
		]
		result = self.run_module(lambda module: module.import_style_file("f.json", value, json.dumps(wanted)))
		[saved] = self.saved
		self.assertEqual((saved["label"], saved["cad_code"], saved["shared"]), ("Cove kit", "COVE", "1"))
		self.assertNotIn("unit_price", saved["request"]["selections"], "prices never reach a preset")
		self.assertEqual(saved["request"]["tape"]["template"], "led-hd-sw")
		self.assertEqual(result["saved"], [{"preset": "PRE-1", "label": "Cove kit", "cad_code": "COVE", "scope": "company"}])
		self.assertIn("Taken was not saved", result["warnings"][0])
		with self.assertRaisesRegex(ValueError, "Tick the styles"):
			self.run_module(lambda module: module.import_style_file("f.json", value, "[]"))

	def test_only_the_cad_rollout_uploads_styles(self):
		self.cad_open = False
		with self.assertRaises(PermissionError):
			self.run_module(lambda module: module.preview_style_file("f.json", encode(style_file(KIT))))


if __name__ == "__main__":
	unittest.main()
