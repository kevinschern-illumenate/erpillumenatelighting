"""The generated spec sheet form contract (docs/SPEC_SHEET_FORM_CONTRACT.md) on real sheets.

The sheets in tests/fixtures/spec_sheets/generated/ are real generator output from staging,
reduced to their form (see the README there). These tests pin what the server relies on, then
resolve real part numbers on the real template rows and fill the real sheets end to end.
"""

import io
import itertools
import json
import pathlib
import re
import shutil
import subprocess
import types
import unittest

from pypdf import PdfReader
from test_services import ROOT, load_service

from illumenate_lighting.illumenate_lighting.api import spec_sheet_fill

REPO = pathlib.Path(__file__).resolve().parents[2]
SHEETS = REPO / "tests/fixtures/spec_sheets/generated"
ROWS = json.loads((REPO / "tests/fixtures/spec_sheets/template_rows.json").read_text())
PAGE_SCRIPT = REPO / "webflow_scripts/configured-spec-sheet.html"
TAG = re.compile(r"[0-9A-Za-z]+:[^\s]*")

# What each real sheet offers: pages, step radios with their /Opt, display-only steps, highlights.
EXPECTED = {
	"ILL-SH01-SW": {
		"pages": 4,
		"steps": {
			"0": ["ILL-SH01-SW"],
			"1": ["20", "54", "67"],
			"2": ["27K", "30K", "35K", "40K"],
			"3": ["WH", "FR", "CL", "BK"],
			"4": ["50", "100", "200", "250", "300", "400", "500", "750", "1000", "1250", "1500"],
			"5": ["MC", "PV"],
			"6": ["SV", "BK", "WH"],
			"8": ["B", "E", "C", "L", "R", "S"],
			"9": ["2", "4", "6", "8", "10", "15", "20", "25", "30"],
			"10": ["B", "E", "C", "L", "R", "S", "CAP"],
			"11": ["2", "4", "6", "8", "10", "15", "20", "25", "30"],
		},
		"display_only": ["7"],
		"highlight_style": "steps",
	},
	"led-hd-sw": {
		"pages": 2,
		"steps": {
			"0": ["LED-HD-SW"],
			"1": ["20", "54", "67"],
			"2": ["27K", "30K", "35K", "40K"],
			"3": ["100", "200", "300", "400", "500", "750", "1000", "1250", "1500"],
			"7": ["E"],
			"8": ["Endcap", "2", "5", "10", "15", "20", "25", "30"],
			"9": ["E", "C"],
			"10": ["Endcap", "2", "5", "10", "15", "20", "25", "30"],
		},
		"display_only": ["6"],
		"highlight_style": "none",
	},
	"non-cow-sw": {
		"pages": 3,
		"steps": {
			"0": ["NON-COW-SW"],
			"1": ["67"],
			"2": ["27K", "30K", "35K", "40K"],
			"3": ["150"],
			"4": ["WH"],
			"6": ["B", "E", "L", "R"],
			"7": ["Endcap", "2", "5", "10", "15", "20", "25", "30"],
			"8": ["B", "E", "L", "R", "C"],
			"9": ["Endcap", "2", "5", "10", "15", "20", "25", "30"],
		},
		"display_only": ["5"],
		"highlight_style": "none",
	},
	"KIT-RA01": {
		"pages": 2,
		"steps": {
			"0": ["KIT-RA01"],
			"1": ["WH", "WL", "WX"],
			"2": ["MC", "MG", "SP"],
			"3": ["BK"],
			"4": ["2M"],
		},
		"display_only": [],
		"highlight_style": "steps",
	},
}
FOOTER = {"project_name": "Contract Project", "fixture_type": "A1", "project_location": "Lobby"}


def sheet(name):
	return (SHEETS / f"{name}.pdf").read_bytes()


def subject(name):
	return json.loads(PdfReader(io.BytesIO(sheet(name))).metadata.get("/Subject") or "[]")


def selections(template, part_number, **kwargs):
	stubs = {
		ROOT + ".portal.packets": types.ModuleType("packets"),
		ROOT + ".api.spec_submittal": types.ModuleType("spec_submittal"),
	}
	with load_service(ROOT + ".api.spec_sheet_steps", stubs) as (module, _frappe):
		return module.selections(part_number, template, ROWS[template]["rows"], **kwargs)


def stamps(pdf):
	return sum(page.get_contents().get_data().count(b" Do Q") for page in PdfReader(io.BytesIO(pdf)).pages)


class Contract(unittest.TestCase):
	def test_every_sheet_offers_the_fields_steps_and_highlights_the_server_relies_on(self):
		for name, expected in EXPECTED.items():
			with self.subTest(sheet=name):
				info = spec_sheet_fill.inspect(sheet(name))
				self.assertTrue(info["has_form"])
				self.assertEqual(info["pages"], expected["pages"])
				self.assertEqual(
					sorted(info["text_fields"]), ["fixture_type", "project_location", "project_name"]
				)
				self.assertEqual(info["steps"], expected["steps"])
				# Every step but the series has a display box; a free Length has only its box.
				boxes = set(info["display_steps"])
				self.assertEqual(boxes - set(info["steps"]), set(expected["display_only"]))
				self.assertEqual(set(info["steps"]) - boxes, {"0"})
				self.assertEqual(info["highlight_style"], expected["highlight_style"])
				self.assertEqual(info["sheet_version"], f"inferred:{expected['highlight_style']}")

	def test_footer_fields_have_a_widget_on_every_page_and_radio_states_are_indexes(self):
		for name, expected in EXPECTED.items():
			with self.subTest(sheet=name):
				reader = PdfReader(io.BytesIO(sheet(name)))
				fields = reader.get_fields()
				for footer in ("project_name", "fixture_type", "project_location"):
					self.assertEqual(len(fields[footer]["/Kids"]), expected["pages"])
				for step, options in expected["steps"].items():
					kids = [kid.get_object() for kid in fields[f"step_{step}"]["/Kids"]]
					states = [sorted(str(key) for key in kid["/AP"]["/N"]) for kid in kids]
					self.assertEqual(states, [sorted([f"/{index}", "/Off"]) for index in range(len(options))])
				# The series and single-option steps come preselected.
				for step, options in expected["steps"].items():
					if len(options) == 1:
						self.assertEqual(fields[f"step_{step}"].get("/V"), "/0", step)

	def test_highlight_boxes_follow_the_tag_grammar(self):
		for name in ("ILL-SH01-SW", "KIT-RA01"):
			boxes = subject(name)
			with self.subTest(sheet=name):
				self.assertTrue(boxes)
				for item in boxes:
					self.assertEqual(
						sorted(item), ["code", "height", "isRow", "pageIndex", "width", "x", "y"]
					)
					for alternative in item["code"].split():
						for tag in spec_sheet_fill._TAG_JOIN.split(alternative):
							self.assertRegex(tag, TAG)
		compound = [code for item in subject("ILL-SH01-SW") for code in item["code"].split() if "+" in code]
		self.assertEqual(len(set(compound)), 44)
		self.assertIn("4:100+3:WH", compound)


class EndToEnd(unittest.TestCase):
	"""Real part numbers, resolved on the real rows, filled into the real sheets."""

	def fill(self, name, steps):
		before = sheet(name)
		result = spec_sheet_fill.fill(before, text=FOOTER, steps=steps)
		reader = PdfReader(io.BytesIO(result["pdf"]))
		self.assertEqual(len(reader.pages), EXPECTED[name]["pages"])
		self.assertNotIn("/AcroForm", reader.trailer["/Root"])
		for page in reader.pages:
			self.assertIn("Contract Project", page.extract_text())
			for annot in page.get("/Annots") or []:
				self.assertNotEqual(annot.get_object().get("/Subtype"), "/Widget")
		self.assertEqual(result["unmatched"], {})
		self.assertEqual(result["missing_steps"], [])
		return result, reader

	def test_a_linear_fixture(self):
		found = selections(
			"ILL-SH01-SW",
			"ILL-SH01-SW-20-30K-50-BK-MC-SV-36.0-E2-C",
			choices={"Lens Appearance": ["BK"], "Output Level": ["50"], "Finish": ["SV"]},
		)
		self.assertEqual(found["warnings"], [])
		result, reader = self.fill("ILL-SH01-SW", found["steps"])
		self.assertEqual(result["selected"], found["steps"])
		# Nine chosen radios plus the preselected series; the Length is its box only.
		self.assertEqual(stamps(result["pdf"]), 10)
		builder = reader.pages[3].extract_text()
		for code in ("20", "30K", "BK", "50", "MC", "SV", "36.0", "E", "2", "C"):
			self.assertIn(code, builder)
		self.assertEqual(
			result["highlight_tags"],
			{"1:20": 4, "2:30k": 1, "3:bk": 2, "4:50": 2, "4:50+3:bk": 4, "5:mc": 2, "6:sv": 1},
		)
		self.assertEqual(result["highlights"], 16)

	def test_an_led_tape_keeps_its_preselected_feed_and_selects_the_blank_end_length(self):
		found = selections("led-hd-sw", "LED-HD-SW-54-30K-300-96-C")
		self.assertEqual(found["steps"]["10"], "")
		result, reader = self.fill("led-hd-sw", found["steps"])
		self.assertEqual(result["selected"]["10"], "")
		# 1, 2, 3, 9, 10 chosen; the series and the one Start Feed Direction preselected.
		self.assertEqual(stamps(result["pdf"]), 7)
		builder = reader.pages[1].extract_text()
		# "E" was written by the generator into the preselected step's box; it survives flattening.
		self.assertIn("54 30K 300 96 E C", " ".join(builder.split()))
		self.assertEqual(result["highlights"], 0)

	def test_an_led_neon(self):
		found = selections("non-cow-sw", "NON-COW-SW-67-30K-150-240-E10-C")
		result, reader = self.fill("non-cow-sw", found["steps"])
		self.assertEqual(stamps(result["pdf"]), 9)
		self.assertIn("67 30K 150 WH 240 E 10 C", " ".join(reader.pages[2].extract_text().split()))

	def test_an_extrusion_kit(self):
		found = selections(
			"KIT-RA01",
			"KIT-RA01-WL-MG-BK",
			choices={"Lens Appearance": ["White Lens / Linear Louver"], "Mounting Method": ["Magnet Mount"]},
		)
		result, _reader = self.fill("KIT-RA01", found["steps"])
		self.assertEqual(result["highlight_tags"], {"1:wl": 1, "2:mg": 1, "3:bk": 1, "4:2m": 1})


@unittest.skipUnless(shutil.which("node"), "node is needed to run the page script's highlightMatch")
class PageScriptParity(unittest.TestCase):
	"""The server draws, box for box, what the website popup draws for the same selections."""

	def page_script_matches(self, boxes, token_sets):
		source = PAGE_SCRIPT.read_text()
		found = re.search(r"const highlightMatch = .*?;\n", source, re.S)
		self.assertIsNotNone(found, "highlightMatch moved; update this test and spec_sheet_fill")
		script = (
			found.group(0)
			+ "const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
			+ "process.stdout.write(JSON.stringify(input.tokens.map(t => {"
			+ " const set = new Set(t); return input.codes.map(c => highlightMatch(c, set)); })));\n"
		)
		output = subprocess.run(
			["node", "-e", script],
			input=json.dumps({"codes": [item["code"] for item in boxes], "tokens": token_sets}),
			capture_output=True,
			text=True,
			check=True,
			timeout=60,
		).stdout
		return json.loads(output)

	def test_every_fixture_selection_highlights_the_same_boxes(self):
		boxes = subject("ILL-SH01-SW")
		options = EXPECTED["ILL-SH01-SW"]["steps"]
		token_sets = [
			[f"1:{env}", f"2:{cct}", f"3:{lens}", f"4:{output}", f"5:{mount}", f"6:{finish}"]
			for env, cct, lens, output, mount, finish in itertools.product(
				options["1"], options["2"][:2], options["3"], options["4"], options["5"], options["6"][:2]
			)
		]
		token_sets = [[token.lower() for token in tokens] for tokens in token_sets]
		browser = self.page_script_matches(boxes, token_sets)
		self.assertEqual(len(browser), len(token_sets))
		for tokens, expected in zip(token_sets, browser, strict=True):
			server = [
				spec_sheet_fill.highlight_match(item["code"], set(tokens)) is not None for item in boxes
			]
			self.assertEqual(server, expected, tokens)

	def test_the_server_also_matches_a_code_with_a_plus_which_the_page_script_splits(self):
		boxes = [{"code": "2:RGB+1840K"}, {"code": "3:200+2:RGB+1840K"}]
		tokens = ["2:rgb+1840k", "3:200"]
		self.assertEqual(self.page_script_matches(boxes, [tokens]), [[False, False]])
		self.assertEqual(
			[spec_sheet_fill.highlight_match(item["code"], set(tokens)) for item in boxes],
			["2:rgb+1840k", "3:200+2:rgb+1840k"],
		)


if __name__ == "__main__":
	unittest.main()
