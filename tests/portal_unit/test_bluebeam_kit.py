"""The Bluebeam Revu kit (``system_design/bluebeam_kit.py``) and its download endpoint.

Built from the committed CAD catalog sample, the real ``symbols.json`` and the frozen
``tools/bluebeam/conventions.json``: every catalog section and symbol yields a tool whose Subject follows
the conventions, nothing carries a price, the zip is deterministic, Revu-exported seed files are copied
only when present, and the endpoint lets in exactly who the CAD catalog download lets in.
"""

import copy
import csv
import io
import json
import tempfile
import types
import unittest
import zipfile
from pathlib import Path

from test_services import ROOT, load_service

# Imported so the system_design package is loaded and load_service can patch its modules.
import illumenate_lighting.illumenate_lighting.system_design.simple_pdf

REPO = Path(__file__).resolve().parents[2]
SAMPLE = json.loads(
	(REPO / "tools/system_designer/fixtures/cad/catalog.sample.json").read_text(encoding="utf-8")
)
SYMBOLS = json.loads((REPO / "tools/cad_toolkit/symbols/symbols.json").read_text(encoding="utf-8"))
CONVENTIONS = json.loads((REPO / "tools/bluebeam/conventions.json").read_text(encoding="utf-8"))
SYMBOLS_PDF = REPO / "illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.pdf"
MODULE = ROOT + ".system_design.bluebeam_kit"


def catalog():
	"""The sample catalog plus a library fixture type and a preset with no drawing code."""
	payload = copy.deepcopy(SAMPLE)
	payload["library_types"] = [
		{
			"id": "FT-0001",
			"version": 1,
			"code": "D1",
			"description": "4 in downlight",
			"size_rule": "symbol",
			"symbol": {"entities": [{"kind": "circle", "c": [0, 0], "r": 2}]},
		}
	]
	payload["styles"].append(
		{
			"id": "preset:PRE-0002",
			"label": "Uncoded",
			"family": "LED Tape",
			"template": "led-hd-sw",
			"selections": {},
		}
	)
	return payload


def pdf_text(data):
	import pypdf

	return "\n".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(data)).pages)


class BluebeamKit(unittest.TestCase):
	def setUp(self):
		self.context = load_service(MODULE)
		self.module, _frappe = self.context.__enter__()
		self.payload = catalog()
		self.files = self.module.build_kit(self.payload, SYMBOLS, CONVENTIONS)
		self.tools = json.loads(self.files["tools.json"])
		self.subjects = {tool["subject"]: tool for tool in self.tools["tools"]}

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def test_every_catalog_section_yields_tools(self):
		expected = {
			"IL Run HD27-DRY": "preset",
			**{f"IL Run {row['code']}": "tape template" for row in SAMPLE["templates"]},
			**{f"IL Run {row['code']}": "linear template" for row in SAMPLE["fixture_templates"]},
			**{f"IL Run {row['code']}": "kit template" for row in SAMPLE["kit_templates"]},
			"IL Fixture D1": "library type",
			**{f"IL PSU {row['code']}": "driver" for row in SAMPLE["drivers"]},
			**{f"IL Control {row['code']}": "controller" for row in SAMPLE["controllers"]},
			"IL Room": "room",
			"IL Cabinet": "cabinet",
			"IL Wire lv": "wire",
			"IL Wire line": "wire",
			"IL Wire data": "wire",
			"IL Jumper": "jumper",
			"IL Feed": "feed",
		}
		for subject, source in expected.items():
			self.assertEqual(self.subjects[subject]["source"], source, subject)
		self.assertEqual(self.subjects["IL Fixture D1"]["columns"]["ilL Type"], "D1")
		self.assertEqual(self.subjects["IL PSU PS-96-24"]["columns"]["ilL Item"], "PS-96-24")
		for subject in ("IL Cabinet", "IL PSU PS-96-24", "IL Wire lv", "IL Jumper", "IL Feed"):
			self.assertEqual(self.subjects[subject]["phase"], 2, subject)
		for subject in ("IL Run HD27-DRY", "IL Fixture D1", "IL Room"):
			self.assertEqual(self.subjects[subject]["phase"], 1, subject)
		self.assertEqual(self.subjects["IL Room"]["markup"], "Area")
		self.assertEqual(self.subjects["IL Run led-hd-sw"]["markup"], "Polylength")
		self.assertEqual(self.subjects["IL Fixture D1"]["markup"], "Count")
		self.assertEqual(
			self.tools["needs_code"], [{"label": "Uncoded", "family": "LED Tape", "template": "led-hd-sw"}]
		)
		rows = list(csv.DictReader(io.StringIO(self.files["tools.csv"].decode("utf-8-sig"))))
		self.assertEqual([row["Subject"] for row in rows], [tool["subject"] for tool in self.tools["tools"]])

	def test_every_symbol_is_a_fixture_tool_and_the_sheet_is_included(self):
		by_symbol = {tool.get("symbol"): tool for tool in self.tools["tools"] if tool["source"] == "symbol"}
		self.assertEqual(set(by_symbol), {symbol["name"] for symbol in SYMBOLS["symbols"]})
		for tool in by_symbol.values():
			self.assertEqual(
				(tool["subject"], tool["append"], tool["markup"]), ("IL Fixture", "<type>", "Count")
			)
		self.assertEqual(self.files["ilLumenate-lighting-symbols.pdf"], SYMBOLS_PDF.read_bytes())

	def test_subjects_follow_the_conventions(self):
		parse = self.module.parse_subject
		for row in CONVENTIONS["subjects"]:
			self.assertEqual(parse(row["example"], CONVENTIONS)[0], row["kind"], row["example"])
		self.assertEqual(
			parse("il  run HD27-DRY  @L1 ", CONVENTIONS), ("run", {"style": "HD27-DRY", "type": "L1"})
		)
		self.assertEqual(parse("IL Room Living room", CONVENTIONS), ("room", {"name": "Living room"}))
		self.assertEqual(parse("Cloud+", CONVENTIONS), (None, {}))
		kinds = next(column for column in CONVENTIONS["columns"] if column["name"] == "ilL Kind")["choices"]
		names = {column["name"] for column in CONVENTIONS["columns"]}
		for tool in self.tools["tools"]:
			subject = tool["subject"] + (" X1" if tool.get("append") else "")
			kind, values = parse(subject, CONVENTIONS)
			self.assertEqual(kind, tool["kind"], subject)
			convention = next(row for row in CONVENTIONS["subjects"] if row["kind"] == kind)
			self.assertIn(tool["markup"], convention["markups"])
			self.assertEqual(tool["columns"]["ilL Kind"].lower(), kind)
			self.assertIn(tool["columns"]["ilL Kind"], kinds)
			self.assertLessEqual(set(tool["columns"]), names)
			self.assertRegex(tool["colour"], r"^#[0-9A-F]{6}$")
			if kind == "run":
				self.assertEqual(values["style"], tool["columns"]["ilL Style"])
		exact = [tool["subject"].lower() for tool in self.tools["tools"] if not tool.get("append")]
		self.assertEqual(len(exact), len(set(exact)), "one tool per Subject")

	def test_run_hints_come_from_the_catalog_only(self):
		columns = {subject: tool["columns"] for subject, tool in self.subjects.items()}
		# The preset's selections pick OFF-1 (4.4 W/ft); 85 W / 4.4 W/ft = 19.3 ft.
		self.assertEqual(columns["IL Run HD27-DRY"]["ilL W/ft"], 4.4)
		self.assertEqual(columns["IL Run HD27-DRY"]["ilL Max run (ft)"], 19.3)
		# Neon: the voltage-drop run (32.8) is longer than 85 W / 3 W/ft, so 28.3.
		self.assertEqual(
			(columns["IL Run non-pnc-sw"]["ilL W/ft"], columns["IL Run non-pnc-sw"]["ilL Max run (ft)"]),
			(3, 28.3),
		)
		# A kit takes its default tape's default variant; a linear template and a kit with no tape have none.
		self.assertEqual(columns["IL Run KIT-AZ01"]["ilL W/ft"], 4.4)
		for subject in ("IL Run ILL-RA01-SW", "IL Run KIT-NO01"):
			self.assertNotIn("ilL W/ft", columns[subject])
			self.assertNotIn("ilL Max run (ft)", columns[subject])
		self.assertEqual(self.module.run_hints({"max_run_vd_ft": 12}, {}), {"ilL Max run (ft)": 12.0})
		self.assertEqual(self.module.run_hints({}, {"max_watts_per_run": 85}), {})
		label = f"{SAMPLE['hash'][:8]} kit {CONVENTIONS['kit_version']}"
		self.assertTrue(all(tool["columns"]["ilL Catalog"] == label for tool in self.tools["tools"]))

	def test_no_prices_anywhere(self):
		forbidden = self.module.cad_catalog.forbidden_keys
		for name, data in self.files.items():
			if name.endswith(".json"):
				self.assertEqual(forbidden(json.loads(data)), set(), name)
			if name.endswith((".json", ".csv", ".md")):
				for word in ("msrp", "price", "cost"):
					self.assertNotIn(word, data.decode("utf-8-sig").lower(), name)
		with self.assertRaisesRegex(ValueError, "forbidden keys: unit_price"):
			self.module.build_kit(
				self.payload, SYMBOLS, CONVENTIONS, registry={"features": [{"unit_price": 1}]}
			)

	def test_choice_lists_and_columns(self):
		choice_columns = [column for column in CONVENTIONS["columns"] if column["type"] == "Choice"]
		self.assertEqual(
			sorted(name for name in self.files if name.startswith("choices/")),
			sorted(self.module.choice_file(column["name"]) for column in choice_columns),
		)
		for column in choice_columns:
			data = self.files[self.module.choice_file(column["name"])]
			self.assertFalse(data.startswith(b"\xef\xbb\xbf"), "no byte order mark in a Revu import")
			self.assertEqual(
				list(csv.reader(io.StringIO(data.decode("utf-8")))),
				[[choice] for choice in column["choices"]],
			)
		self.assertEqual(
			self.files["choices/ilL-Kind.csv"],
			b"Run\r\nFixture\r\nRoom\r\nCabinet\r\nPSU\r\nControl\r\nWire\r\nJumper\r\nFeed\r\n",
		)
		text = self.files["columns.md"].decode("utf-8")
		for column in CONVENTIONS["columns"]:
			self.assertIn(f"| {column['name']} | {column['type']} |", text)
			if column.get("formula"):
				self.assertIn(column["formula"], text)
		self.assertEqual(json.loads(self.files["conventions.json"]), CONVENTIONS)

	def test_kit_json(self):
		kit = json.loads(self.files["kit.json"])
		self.assertEqual(kit["catalog_hash"], SAMPLE["hash"])
		self.assertEqual(kit["generated_at"], SAMPLE["generated_at"])
		self.assertEqual(kit["kit_version"], CONVENTIONS["kit_version"])
		self.assertEqual(kit["counts"]["symbols"], len(SYMBOLS["symbols"]))
		self.assertEqual(kit["counts"]["tools"], len(self.tools["tools"]))
		self.assertEqual(kit["counts"]["rooms"], 1)
		self.assertEqual(kit["seed_files"], [])
		self.assertEqual(set(kit["files"]), set(self.files) - {"kit.json"})

	def test_zip_is_deterministic(self):
		name, data = self.module.kit_zip(self.payload, SYMBOLS, CONVENTIONS)
		self.assertEqual(name, f"ilLumenate-bluebeam-{SAMPLE['hash'][:8]}.zip")
		self.assertEqual(self.module.kit_zip(copy.deepcopy(self.payload), SYMBOLS, CONVENTIONS), (name, data))
		archive = zipfile.ZipFile(io.BytesIO(data))
		names = archive.namelist()
		self.assertEqual(names[0], "README.pdf")
		self.assertEqual(names[1:], sorted(names[1:]))
		self.assertEqual(set(names), set(self.files))
		for info in archive.infolist():
			self.assertEqual(info.date_time, self.module.ZIP_DATE)
			self.assertEqual(archive.read(info), self.files[info.filename])

	def test_seed_files_are_copied_verbatim_only_when_present(self):
		with tempfile.TemporaryDirectory() as folder:
			Path(folder, "README.md").write_text("notes", encoding="utf-8")
			files = self.module.build_kit(self.payload, SYMBOLS, CONVENTIONS, seed_dir=folder)
			self.assertFalse(set(files) & {"README.md", *self.module.SEED_FILES})
			self.assertEqual(files, self.files)
			btx, columns = b"\x00\x01Revu tool set\xff", b"<columns/>\r\n"
			Path(folder, "ilLumenate-master.btx").write_bytes(btx)
			Path(folder, "columns.xml").write_bytes(columns)
			files = self.module.build_kit(self.payload, SYMBOLS, CONVENTIONS, seed_dir=folder)
		self.assertEqual((files["ilLumenate-master.btx"], files["columns.xml"]), (btx, columns))
		self.assertNotIn("ilLumenate.bpx", files)
		self.assertEqual(
			json.loads(files["kit.json"])["seed_files"], ["columns.xml", "ilLumenate-master.btx"]
		)
		try:
			text = pdf_text(files["README.pdf"])
		except ImportError:
			self.skipTest("pypdf is not installed")
		self.assertIn("import it into the Tool Chest", text)
		self.assertIn("columns.xml (exported from Revu)", text)

	def test_readme_pdf(self):
		try:
			text = pdf_text(self.files["README.pdf"])
		except ImportError:
			self.skipTest("pypdf is not installed")
		for expected in (
			"ilLumenate Bluebeam kit",
			"Revu 21",
			"Core or higher",
			"Windows",
			"Bluebeam on the web",
			"IL Run <style>[ @<type>]",
			"IL Run HD27-DRY",
			"IL Fixture <type>",
			"Measurement * [ilL W/ft]",
			"ilL Max run (ft)",
			"choices/ilL-Kind.csv",
			"Uncoded",
			"Upload",
			"do not flatten",
			"Manage Columns",
			"Add to Tool Chest",
		):
			self.assertIn(expected, text)
		self.assertNotIn("import it into the Tool Chest", text)


class BluebeamKitEndpoint(unittest.TestCase):
	"""``download_bluebeam_kit`` lets in exactly who ``download_cad_catalog`` lets in."""

	def call(self, endpoint, enabled=True, staff=False, catalog=True):
		class DesignError(Exception):
			def __init__(self, code, message):
				super().__init__(message)
				self.code, self.message = code, message

		def require_cad():
			if not enabled:
				raise DesignError("FORBIDDEN", "not available")

		payload = {"schema": "cad-catalog/1", "hash": "abcdef0123"}
		built = []
		extras = {
			ROOT + ".system_design.cad_access": types.SimpleNamespace(
				require_cad=require_cad, is_cad_staff=lambda: staff
			),
			ROOT + ".system_design.cad_catalog": types.SimpleNamespace(
				cad_catalog=lambda user=None: payload, filename=lambda payload: "catalog.json"
			),
			ROOT + ".system_design.bluebeam_kit": types.SimpleNamespace(
				repo_inputs=lambda: {"symbols": {}, "conventions": {}},
				kit_zip=lambda payload, **inputs: (
					built.append((payload, inputs)) or ("ilLumenate-bluebeam-abcdef01.zip", b"PK")
				),
			),
			ROOT + ".portal.access": types.SimpleNamespace(can_view_catalog=lambda: catalog),
			ROOT + ".system_design.errors": types.SimpleNamespace(
				DesignError=DesignError, CODES={"FORBIDDEN", "INVALID", "INTERNAL", "NOT_FOUND"}
			),
		}
		with load_service(ROOT + ".system_design.api", extras) as (module, frappe):
			frappe.local.response = types.SimpleNamespace()
			function = getattr(module, endpoint)
			self.assertEqual(function.whitelist_options, {"methods": ["GET"]})
			try:
				function()
			except PermissionError:
				return "refused", None, built
			return "allowed", frappe.local.response, built

	def test_access_mirrors_the_catalog_download(self):
		for enabled in (True, False):
			for staff in (True, False):
				for catalog in (True, False):
					case = {"enabled": enabled, "staff": staff, "catalog": catalog}
					kit = self.call("download_bluebeam_kit", **case)[0]
					self.assertEqual(kit, self.call("download_cad_catalog", **case)[0], case)
					self.assertEqual(kit, "allowed" if enabled and (staff or catalog) else "refused", case)

	def test_download_response(self):
		outcome, response, built = self.call("download_bluebeam_kit")
		self.assertEqual(outcome, "allowed")
		self.assertEqual(
			(response.filename, response.filecontent, response.type),
			("ilLumenate-bluebeam-abcdef01.zip", b"PK", "download"),
		)
		self.assertEqual(
			built, [({"schema": "cad-catalog/1", "hash": "abcdef0123"}, {"symbols": {}, "conventions": {}})]
		)
		self.assertEqual(
			self.call("download_bluebeam_kit", enabled=False)[2], [], "nothing is built when refused"
		)


class CommittedInputs(unittest.TestCase):
	def test_repo_inputs_are_the_committed_files(self):
		with load_service(MODULE) as (module, _frappe):
			inputs = module.repo_inputs()
			self.assertEqual(inputs["symbols"], SYMBOLS)
			self.assertEqual(inputs["conventions"], CONVENTIONS)
			self.assertEqual(Path(inputs["seed_dir"]), REPO / "tools/bluebeam/seed")
			self.assertTrue(module.SYMBOLS_PDF.is_file())
			name, data = module.kit_zip(catalog(), **inputs)
		self.assertTrue(name.startswith("ilLumenate-bluebeam-"))
		self.assertTrue(zipfile.is_zipfile(io.BytesIO(data)))

	def test_resources_page_offers_the_kit_next_to_the_catalog(self):
		page = (REPO / "illumenate_lighting/templates/pages/resources.py").read_text(encoding="utf-8")
		self.assertIn("system_design.api.download_bluebeam_kit", page)
		self.assertIn('"bluebeam_kit_url": BLUEBEAM_KIT_URL', page)
		html = (REPO / "illumenate_lighting/templates/pages/resources.html").read_text(encoding="utf-8")
		catalog_card = html.index("drawing_tools.catalog_url")
		kit_card = html.index("drawing_tools.bluebeam_kit_url | e")
		self.assertLess(catalog_card, kit_card)
		self.assertIn('{{ _("Bluebeam kit") }}', html)


if __name__ == "__main__":
	unittest.main()
