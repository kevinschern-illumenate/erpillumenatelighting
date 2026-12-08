"""Brand labels (box_label, reel_wrap, jobsite and every layout generated from tools/label_layouts/specs.py,
each in colour and black-only mono): text always fits its box, long values never change a box, and the
layouts stay within what wkhtmltopdf can draw.

Rendered the way api/labels.render_html does it, with the real fitter and artwork.
"""

import re
import sys
import types
import unittest
from pathlib import Path

from jinja2 import FileSystemLoader, PrefixLoader, StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from test_services import ROOT, load_service

APP = Path(__file__).resolve().parents[2] / "illumenate_lighting"
LABELS = APP / "templates" / "labels"
sys.path.insert(0, str(APP.parent / "tools" / "label_layouts"))
from specs import LABELS as SPECS

GENERATED = tuple(key for spec in SPECS for key in (spec["key"], spec["key"] + "_mono"))
BRAND = ("box_label", "box_label_mono", "reel_wrap", "reel_wrap_mono", "jobsite", "jobsite_mono", *GENERATED)
MONO = tuple(layout for layout in BRAND if layout.endswith("_mono"))
SIZES = {
	**{
		key: types.SimpleNamespace(width_in=spec["w"], height_in=spec["h"])
		for spec in SPECS
		for key in (spec["key"], spec["key"] + "_mono")
	},
	"box_label": types.SimpleNamespace(width_in=8, height_in=3),
	"box_label_mono": types.SimpleNamespace(width_in=8, height_in=3),
	"reel_wrap": types.SimpleNamespace(width_in=8, height_in=3.5),
	"reel_wrap_mono": types.SimpleNamespace(width_in=8, height_in=3.5),
	"jobsite": types.SimpleNamespace(width_in=4, height_in=6),
	"jobsite_mono": types.SimpleNamespace(width_in=4, height_in=6),
}
NORMAL = {
	"doc_label": "",
	"wo": "MFG-WO-2026-00412",
	"so": "SAL-ORD-2026-00188",
	"part_number": "ILL-LN-24-27-L1-SA-120IN",
	"item_name": "Linear 24V 2700K",
	"item_code": "TAPE-24V-2700",
	"reel_id": "R-00041",
	"barcode": "R-00041",
	"length": "10' 3\"",
	"qty": "1",
	"fixture_type": "L1",
	"section": "Level 2 Lobby",
	"project": "Riverside Hotel",
	"starting_length": "16' 5\"",
	"lot": "LOT 2611-A",
	"shelf": "B3",
	"cct": "2700K",
	"voltage": "24V DC",
	"watts": "4.4 W/ft",
	"cri": "95+",
	"certifications": ["UL Listed", "Title 24 JA8", "Damp location"],
	"notes": "Lens down. Driver above door 2.14.",
	"qr_payload": "https://erp.test/app/work-order/MFG-WO-2026-00412",
	"unit_no": 3,
	"unit_count": 12,
	"unit_text": "Unit 3 of 12",
	# keys only the generated layouts read
	"fixture_tag": "L1",
	"run": "Run 2 of 4",
	"finish": "Satin aluminium",
	"lens": "Frosted",
	"customer": "Riverside Hospitality Group",
	"packed_by": "J. Ortiz",
	"packed_on": "12/08/26",
	"location_code": "B3-04",
	"description": "ilL Flex 24V tape",
	"rma": "RMA-0091",
	"issue": "Two diodes dark",
	"storage_location": "Level B1 room 014",
	"checks": "Item ID, Quantity",
	"items": [["ILL-EC-SA end caps", "8"], {"part_number_description": "Clips", "qty": "24"}],
	"balance": [["12/02/26", "4' 2\"", "12' 3\"", "JO"]],
}
LONG = "An extremely long value that keeps going far past anything this box could hold. " * 6
STRESS = {
	key: (f"{value}-{'X' * 120}" if isinstance(value, str) and value else value)
	for key, value in NORMAL.items()
}
STRESS.update(
	{
		"doc_label": "",
		"barcode": "R-0004100000",
		"notes": LONG,
		"section": LONG,
		"item_name": LONG,
		"certifications": [LONG, LONG, LONG],
		"qr_payload": NORMAL["qr_payload"],
		"checks": NORMAL["checks"],
		"items": [[LONG, LONG]] * 9,
		"balance": [[LONG] * 4] * 9,
		"unit_no": 123456789,
		"unit_count": 987654321,
	}
)
STYLE = re.compile(r'class="(fld|img|qr|bars)"[^>]*style="([^"]*)"')


class FitText(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.ctx = load_service(ROOT + ".api.label_type")
		cls.t, _ = cls.ctx.__enter__()

	@classmethod
	def tearDownClass(cls):
		cls.ctx.__exit__(None, None, None)

	def test_short_text_keeps_its_size(self):
		fit = self.t.fit_text("L1", 80, 12, 24, 9, "manrope-semibold")
		self.assertEqual((fit["pt"], fit["lines"], fit["clipped"]), (24, ["L1"], False))

	def test_long_text_shrinks_wraps_then_ends_in_an_ellipsis(self):
		for face in self.t.FACES:
			fit = self.t.fit_text(LONG, 60, 12, 14, 7, face, lines=2)
			self.assertEqual(fit["pt"], 7, face)
			self.assertLessEqual(len(fit["lines"]), 2)
			self.assertTrue(fit["clipped"])
			self.assertTrue(fit["lines"][-1].endswith("…"))
			for line in fit["lines"]:
				self.assertLessEqual(self.t.width_mm(line, fit["pt"], face), 60)
			self.assertLessEqual(fit["lh"] * len(fit["lines"]), 12)

	def test_a_code_with_no_spaces_breaks_at_its_separators(self):
		fit = self.t.fit_text(
			"ILL-LN-24-27-L1-SA-120IN-WITH-A-LONG-SUFFIX", 60, 12, 20, 9, "manrope-semibold", lines=2
		)
		self.assertEqual(len(fit["lines"]), 2)
		self.assertTrue(fit["lines"][0].endswith("-"))
		self.assertEqual("".join(fit["lines"]), "ILL-LN-24-27-L1-SA-120IN-WITH-A-LONG-SUFFIX")

	def test_one_line_never_taller_than_its_box(self):
		fit = self.t.fit_text("2700K", 30, 3, 24, 5)
		self.assertLessEqual(fit["lh"], 3)

	def test_values_are_escaped_and_blanks_print_nothing(self):
		self.assertEqual(str(self.t.fit_text("<b>&", 40, 5, 10)["html"]), "&lt;b&gt;&amp;")
		for blank in ("", None, "   "):
			self.assertEqual(self.t.fit_text(blank, 40, 5, 10)["lines"], [])


class BrandLayouts(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.ctx = load_service(ROOT + ".api.labels")
		cls.labels, cls.frappe = cls.ctx.__enter__()
		env = SandboxedEnvironment(
			loader=PrefixLoader({"templates": FileSystemLoader(str(APP / "templates"))}),
			undefined=StrictUndefined,
		)
		cls.frappe.render_template = lambda name, context: env.get_template(name).render(**context)
		cls.frappe.utils.nowdate = lambda: "2026-12-08"
		cls.labels._logo_src = lambda: ""
		cls.labels._fonts = lambda: [("ilL Manrope SemiBold", 400, "https://erp.test/assets/m.ttf")]

	@classmethod
	def tearDownClass(cls):
		cls.ctx.__exit__(None, None, None)

	def render(self, layout, context):
		return self.labels.render_html([(layout, context)], SIZES[layout])

	def test_every_brand_layout_is_a_template_option(self):
		import json

		doctype = APP / "illumenate_lighting" / "doctype" / "ill_label_template" / "ill_label_template.json"
		field = next(f for f in json.loads(doctype.read_text())["fields"] if f["fieldname"] == "layout")
		for layout in BRAND:
			self.assertIn(layout, field["options"].split("\n"))

	def test_long_values_never_move_or_resize_a_box(self):
		for layout in BRAND:
			normal, stress = self.render(layout, NORMAL), self.render(layout, STRESS)
			self.assertEqual(STYLE.findall(normal), STYLE.findall(stress), layout)
			self.assertIn("…", stress, layout)
			for value in (LONG, STRESS["part_number"]):
				self.assertNotIn(value.strip(), stress, layout)

	def test_values_print_and_the_artwork_is_embedded(self):
		box = self.render("box_label", NORMAL)
		for text in ("ILL-LN-24-27-L1-SA-120IN", "Linear 24V 2700K", "LOT 2611-A", "2700K", "Title 24 JA8"):
			self.assertIn(text, box)
		self.assertIn("data:image/jpeg;base64,", box)
		self.assertIn("Lighting Done Right. From Spec to Site.", box)
		self.assertIn(
			"MFG-WO-2026-00412", self.render("box_label", {**NORMAL, "lot": ""})
		)  # lot falls back to the WO
		reel = self.render("reel_wrap", {**NORMAL, "part_number": ""})  # reels carry item_code
		for text in ("TAPE-24V-2700", "LOT 2611-A / B3", "R-00041", "LED tape"):
			self.assertIn(text, reel)
		site = self.render("jobsite", NORMAL)
		for text in ("Level 2 Lobby", ">L1<", "Riverside Hotel", ">3<", ">12<", "Questions on site?"):
			self.assertIn(text, site)

	def test_generated_layouts_print_their_values(self):
		cases = {
			"wrap_fixture_kit": (
				"ILL-LN-24-27-L1-SA-120IN",
				"Riverside Hotel",
				"Run 2 of 4",
				"3 of 12",
				"Fixture kit",
			),
			"end_panel_wrap": (">L1<", "3 of 12", "Title 24 JA8"),
			"carton_contents": ("ILL-EC-SA end caps", ">24<", "J. Ortiz", "Questions?"),
			"reel_balance_log": ("TAPE-24V-2700", "R-00041", "4&#39; 2&#34;"),
			"reel_flange_disc": ("TAPE-24V-2700", "LOT 2611-A", "R-00041"),
			"shelf_bin": ("B3-04", "ilL Flex 24V tape"),
			"packed_by_oval": ("J. Ortiz", "12/08/26"),
			"final_inspection": ("img tick", "Item ID"),
			"pickup_tag": ("Riverside Hospitality Group", "Ready for pickup", "3 of 12"),
		}
		for layout, texts in cases.items():
			context = {**NORMAL, "part_number": ""} if layout.startswith("reel_") else NORMAL
			html = self.render(layout, context)
			for text in texts:
				self.assertIn(text, html, layout)
		self.assertIn("Spare parts", self.render("wrap_fixture_kit", {**NORMAL, "face_title": "Spare parts"}))

	def test_generated_layouts_are_current(self):
		build = APP.parent / "tools" / "label_layouts" / "build.py"
		source = (LABELS / "_layouts.html").read_text()
		for spec in SPECS:
			self.assertIn(f"{{% macro {spec['key']}(c, mono=False) -%}}", source, f"run {build}")
			for layout in (spec["key"], spec["key"] + "_mono"):
				self.assertTrue((LABELS / f"{layout}.html").exists(), f"run {build}")

	def test_every_layout_has_a_black_only_mono_version(self):
		for layout in BRAND:
			self.assertIn(layout.removesuffix("_mono") + "_mono", BRAND)
		for layout in MONO:
			for context in (NORMAL, STRESS):
				html = self.render(layout, context)
				page = html[html.index('<div class="lbl') :]
				colours = set(re.findall(r"#[0-9A-Fa-f]{3,6}\b", page))
				self.assertLessEqual(colours, {"#000", "#fff", "#FFF"}, layout)
				self.assertNotIn("image/jpeg", page, layout)
				for src in re.findall(r'src="data:image/svg\+xml;base64,([^"]+)"', page):
					svg = __import__("base64").b64decode(src).decode()
					inks = set(re.findall(r'(?:fill|stroke)="(#[0-9A-Fa-f]{3,6})"', svg))
					self.assertLessEqual(
						{i.upper() for i in inks}, {"#000", "#000000", "#FFF", "#FFFFFF"}, layout
					)

	def test_an_empty_context_leaves_blank_fields(self):
		for layout in BRAND:
			html = self.render(layout, {"doc_label": ""})
			self.assertIn('class="fld"', html)
			for junk in ("None", "{{", "undefined"):
				self.assertNotIn(junk, html, layout)

	def test_only_css_wkhtmltopdf_can_draw(self):
		for name in ("_brand", "_box_label", "_reel_wrap", "_jobsite", "_layouts", "_document", *BRAND):
			source = (LABELS / f"{name}.html").read_text()
			for banned in (
				"display: flex",
				"display:flex",
				"display: grid",
				"display:grid",
				"var(--",
				"calc(",
				"object-fit",
			):
				self.assertNotIn(banned, source, f"{name}: {banned}")

	def test_every_artwork_the_layouts_use_exists(self):
		from importlib import import_module

		names = set()
		for name in ("_brand", "_box_label", "_reel_wrap", "_jobsite", "_layouts", *BRAND):
			names |= set(re.findall(r"\bb\.([a-z_0-9]+)", (LABELS / f"{name}.html").read_text()))
		names |= {"sparkle_gold", "sparkle_gold_700", "sparkle_black"}  # footer stars, by key
		for icon in re.findall(r'b\["icon_([a-z_]+)_" ~', (LABELS / "_layouts.html").read_text()):
			names |= {f"icon_{icon}_white", f"icon_{icon}_black"}
		brand = import_module(ROOT + ".api.label_brand")
		self.assertLessEqual(names, set(brand.assets()))


if __name__ == "__main__":
	unittest.main()
