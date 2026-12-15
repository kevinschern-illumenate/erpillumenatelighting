"""The Bluebeam Revu kit (``system_design/bluebeam_kit.py``) and its download endpoint.

Built from the committed CAD catalog sample, the real ``symbols.json`` and the frozen
``tools/bluebeam/conventions.json``: every catalog section and symbol yields a tool whose Subject follows
the conventions, nothing carries a price, the zip is deterministic, Revu-exported seed files are copied
only when present, tool sets and a column set derived from synthetic seeds change only the values they
mean to (else the seed ships verbatim with the reason), and the endpoint lets in exactly who the CAD
catalog download lets in.
"""

import base64
import codecs
import copy
import csv
import io
import json
import re
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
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
		self.assertEqual(columns["IL Run HD27-DRY"]["ilL W-ft"], 4.4)
		self.assertEqual(columns["IL Run HD27-DRY"]["ilL Max run (ft)"], 19.3)
		# Neon: the voltage-drop run (32.8) is longer than 85 W / 3 W/ft, so 28.3.
		self.assertEqual(
			(columns["IL Run non-pnc-sw"]["ilL W-ft"], columns["IL Run non-pnc-sw"]["ilL Max run (ft)"]),
			(3, 28.3),
		)
		# A kit takes its default tape's default variant; a kit with no tape has none.
		self.assertEqual(columns["IL Run KIT-AZ01"]["ilL W-ft"], 4.4)
		# A linear template: its default environment and lens (Dry, Frosted), lowest output (T-RA-24).
		self.assertEqual(
			(columns["IL Run ILL-RA01-SW"]["ilL W-ft"], columns["IL Run ILL-RA01-SW"]["ilL Max run (ft)"]),
			(4.4, 19.3),
		)
		for subject in ("IL Run KIT-NO01",):
			self.assertNotIn("ilL W-ft", columns[subject])
			self.assertNotIn("ilL Max run (ft)", columns[subject])
		self.assertEqual(self.module.run_hints({"max_run_vd_ft": 12}, {}), {"ilL Max run (ft)": 12.0})
		# Two tape strips (cad_catalog.linear_tape): the fixture's 8.8 W/ft shows; the run caps the circuit,
		# one strip in Separate Feeds (85 / 4.4 = 19.3 ft), both in Single Feed (85 / 8.8 = 9.6 ft).
		settings = {"max_watts_per_run": 85}
		separate = {"w_per_ft": 8.8, "w_per_ft_circuit": 4.4, "max_run_vd_ft": 32.8}
		self.assertEqual(self.module.run_hints(separate, settings), {"ilL W-ft": 8.8, "ilL Max run (ft)": 19.3})
		single = {"w_per_ft": 8.8, "w_per_ft_circuit": 8.8, "max_run_vd_ft": 32.8}
		self.assertEqual(self.module.run_hints(single, settings), {"ilL W-ft": 8.8, "ilL Max run (ft)": 9.6})
		template = SAMPLE["fixture_templates"][0]
		wet = {
			"led_package_code": "SW-2835",
			"environment_rating_code": "Wet",
			"cct_code": "3000K",
			"lens_appearance_code": "Frosted",
		}
		self.assertEqual(
			self.module.linear_variant(template, {**wet, "delivered_output_value": "250"})["w_per_ft"], 3.2
		)
		self.assertIsNone(self.module.linear_variant(template, {**wet, "delivered_output_value": 999}))
		self.assertIsNone(self.module.linear_variant({"code": "X"}, None))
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
			"Measurement * [ilL W-ft]",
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


# --- Synthetic seeds ------------------------------------------------------------------------------
#
# Built here, in temp folders, after the third-party (unverified) description of a Revu export: a .btx
# is XML whose tool items hold a <Raw> element of hex (or base64) zlib data inflating to a PDF annotation
# dictionary. Nothing about the real format is proven by these tests; they prove the generator copies a
# seed faithfully and changes only the values it means to.

TOOL_SETS = ("ilLumenate Runs.btx", "ilLumenate Fixtures.btx", "ilLumenate Power and Controls.btx")


def literal(text):
	"""A PDF literal string, escaped independently of the module."""
	escaped = text.encode("ascii").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
	return b"(" + escaped + b")"


def annotation(subtype, it, subject, columns=()):
	"""A tool's decoded annotation: subtype, intent, Subject, colour, column data, an appearance."""
	data = b"<</Type/Annot/Subtype/" + subtype.encode() + (b"/IT/" + it.encode() if it else b"")
	data += b"/Subj" + literal(subject) + b"/C[0.9 0.35 0.05]/CA 1/T(spike)"
	if columns:
		data += (
			b"/BSIColumnData[" + b"".join(literal(name) + literal(value) for name, value in columns) + b"]"
		)
	return data + b"/AP<</N<</Subtype/Form/BBox[0 0 10 10]>>>>/Rect[0 0 10 10]>>"


# (display name, Subtype, IT, Subject, columns) of each seed tool, as SPIKE_STEPS.md names them.
RUN = ("Run HD27-DRY", "PolyLine", "PolyLineDimension", "IL Run HD27-DRY @L1")
RUN_COLUMNS = (
	("ilL Kind", "Run"),
	("ilL Style", "HD27-DRY"),
	("ilL W-ft", "4.4"),
	("ilL Max run (ft)", "32"),
	("ilL Note", "N-01"),
)
ROOM = (
	"Kitchen",
	"Polygon",
	"PolygonDimension",
	"IL Room Kitchen",
	(("ilL Kind", "Room"), ("ilL Note", "N-02")),
)
# A Count: whatever shape the seed shows; known as a Count only by its Subject.
COUNT = (
	"Downlight",
	"Circle",
	"CountMeasure",
	"IL Fixture D1",
	(("ilL Kind", "Fixture"), ("ilL Type", "D1")),
)
LENGTH = ("Jumper", "Line", "LineDimension", "IL Jumper", ())
SEED_TOOLS = ((*RUN, RUN_COLUMNS), ROOM, COUNT, LENGTH)


def encode_raw(data, mode="HEX", level=6):
	raw = zlib.compress(data, level)
	if mode == "base64":
		return base64.b64encode(raw).decode("ascii")
	return raw.hex().upper() if mode == "HEX" else raw.hex()


def seed_btx(tools=SEED_TOOLS, codec="utf-8", mode="HEX", level=6, doctype=""):
	"""A synthetic Tool Set export."""
	declared = "utf-16" if codec.startswith("utf-16") else codec
	lines = [f'<?xml version="1.0" encoding="{declared}"?>', doctype, '<BluebeamRevuToolSet Version="1">']
	lines.append("  <Title>ilLumenate</Title>")
	for name, subtype, it, subject, columns in tools:
		lines += [
			'  <ToolChestItem Version="1">',
			f"    <Name>{name}</Name>",
			f"    <Type>Bluebeam.PDF.Annotations.Annotation{subtype}</Type>",
			f"    <Raw>{encode_raw(annotation(subtype, it, subject, columns), mode, level)}</Raw>",
			"    <Mode>drawing</Mode>",
			"  </ToolChestItem>",
		]
	text = "\r\n".join(line for line in lines if line) + "\r\n</BluebeamRevuToolSet>\r\n"
	if codec == "utf-16-le":
		return codecs.BOM_UTF16_LE + text.encode("utf-16-le")
	return text.encode(codec)


def xml_text(data):
	for bom, codec in ((codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF8, "utf-8")):
		if data.startswith(bom):
			return data[len(bom) :].decode(codec)
	return data.decode("utf-8")


def inflate(text):
	compact = re.sub(r"\s+", "", text)
	raw = base64.b64decode(compact) if not re.fullmatch(r"[0-9A-Fa-f]+", compact) else bytes.fromhex(compact)
	return zlib.decompress(raw)


def read_btx(data):
	"""``(title, [{name, subject, data, raw}])`` of a Tool Set."""
	root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", xml_text(data)))
	items = []
	for item in root.findall("ToolChestItem"):
		decoded = inflate(item.findtext("Raw"))
		match = re.search(rb"/Subj(\((?:\\.|[^\\)])*\))", decoded)
		items.append(
			{
				"name": item.findtext("Name"),
				"subject": match and match.group(1),
				"data": decoded,
				"raw": item.findtext("Raw"),
				"type": item.findtext("Type"),
			}
		)
	return root.findtext("Title"), items


def strip_items(text):
	"""A Tool Set's text without its items and title value: what must stay byte for byte."""
	text = re.sub(r"\s*<ToolChestItem.*?</ToolChestItem>", "", text, flags=re.DOTALL)
	return re.sub(r"<Title>.*?</Title>", "<Title/>", text)


# Which seed tool each tool kind is copied from: by Subject kind, else by markup.
TEMPLATE_FOR = {
	"run": SEED_TOOLS[0],
	"wire": SEED_TOOLS[0],
	"room": ROOM,
	"cabinet": ROOM,
	"fixture": COUNT,
	"psu": COUNT,
	"control": COUNT,
	"feed": COUNT,
	"jumper": LENGTH,
}


def expected_annotation(tool, module):
	"""The seed annotation of the tool's kind with only the Subject and column values replaced."""
	_name, subtype, it, _subject, columns = TEMPLATE_FOR[tool["kind"]]
	values = tool.get("columns") or {}
	return annotation(
		subtype,
		it,
		tool["subject"],
		tuple((name, module.column_text(values.get(name))) for name, _value in columns),
	)


COLUMNS_XML = """<?xml version="1.0" encoding="utf-8"?>
<CustomColumns Version="1">
  <Column Name="ilL Kind" Type="Choice" Visible="True">
    <Items>
{items}
    </Items>
  </Column>
  <Column Name="ilL Type" Type="Text" Visible="True" />
  <Column Name="ilL W-ft" Type="Number" Visible="True" />
  <Column Name="ilL Watts" Type="Formula" Visible="True" Formula="Measurement * [ilL W-ft]" />
  <Column Name="Checked By" Type="Text" Visible="True" />
</CustomColumns>
"""


def columns_seed():
	kinds = next(column for column in CONVENTIONS["columns"] if column["name"] == "ilL Kind")["choices"]
	items = "\n".join(f"      <Item>{choice}</Item>" for choice in kinds)
	return COLUMNS_XML.format(items=items).encode("utf-8")


class SeedDerivation(unittest.TestCase):
	def setUp(self):
		self.context = load_service(MODULE)
		self.module, _frappe = self.context.__enter__()
		self.payload = catalog()
		self.tools = self.module.build_tools(self.payload, SYMBOLS, CONVENTIONS)["tools"]

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def kit(self, btx=None, columns=None):
		with tempfile.TemporaryDirectory() as folder:
			if btx is not None:
				Path(folder, "ilLumenate-master.btx").write_bytes(btx)
			if columns is not None:
				Path(folder, "columns.xml").write_bytes(columns)
			files = self.module.build_kit(self.payload, SYMBOLS, CONVENTIONS, seed_dir=folder)
			zipped = self.module.kit_zip(self.payload, SYMBOLS, CONVENTIONS, seed_dir=folder)
		return files, json.loads(files["kit.json"]), zipped

	def test_tool_sets_round_trip(self):
		seed = seed_btx()
		files, report = self.module.btx_tool_sets(seed, self.tools, CONVENTIONS)
		self.assertEqual(sorted(files), sorted(TOOL_SETS))
		self.assertEqual((report["missing_kinds"], report["skipped"]), ([], []))
		self.assertEqual(
			report["columns_written"],
			["ilL Kind", "ilL Max run (ft)", "ilL Note", "ilL Style", "ilL Type", "ilL W-ft"],
		)
		self.assertEqual(
			[(row["subject"], row["kind"], row["markup"]) for row in report["seed_items"]],
			[
				("IL Run HD27-DRY @L1", "run", "Polylength"),
				("IL Room Kitchen", "room", "Area"),
				("IL Fixture D1", "fixture", "Count"),
				("IL Jumper", "jumper", "Length"),
			],
		)
		_seed_title, seed_items = read_btx(seed)
		seed_by_name = {item["name"]: item for item in seed_items}
		total = 0
		for (name, title, groups), file in zip(self.module.BTX_OUTPUTS, TOOL_SETS, strict=True):
			self.assertEqual(name, file)
			expected = [tool for tool in self.tools if tool["group"] in groups]
			found_title, items = read_btx(files[name])
			self.assertEqual(found_title, title)
			self.assertEqual(report["files"][name], {"tools": len(expected), "title": title})
			self.assertEqual(
				[item["subject"] for item in items], [literal(tool["subject"]) for tool in expected]
			)
			self.assertEqual([item["name"] for item in items], [tool["name"] for tool in expected])
			for item, tool in zip(items, expected, strict=True):
				# Only the Subject and column values differ from the seed tool; the rest of the item is the same.
				self.assertEqual(item["data"], expected_annotation(tool, self.module), tool["subject"])
				template = seed_by_name[TEMPLATE_FOR[tool["kind"]][0]]
				self.assertEqual(item["type"], template["type"])
				self.assertTrue(item["raw"].startswith("789C"), "hex case and zlib level kept")
			# Outside the items and the title, the file is the seed byte for byte.
			self.assertEqual(strip_items(xml_text(files[name])), strip_items(xml_text(seed)))
			self.assertTrue(files[name].startswith(b'<?xml version="1.0" encoding="utf-8"?>\r\n'))
			total += len(items)
		self.assertEqual(total, len(self.tools))
		run = next(tool for tool in self.tools if tool["subject"] == "IL Run HD27-DRY")
		data = expected_annotation(run, self.module)
		self.assertIn(b"(ilL W-ft)(4.4)(ilL Max run \\(ft\\))(19.3)(ilL Note)()", data)
		self.assertIn(b"(ilL Style)(HD27-DRY)", data)

	def test_untouched_seed_tool_regenerates_identically(self):
		seed = seed_btx(((*RUN, RUN_COLUMNS),))
		tool = {
			"kind": "run",
			"markup": "Polylength",
			"subject": "IL Run HD27-DRY @L1",
			"name": "Run HD27-DRY",
			"columns": {
				"ilL Kind": "Run",
				"ilL Style": "HD27-DRY",
				"ilL W-ft": 4.4,
				"ilL Max run (ft)": 32.0,
				"ilL Note": "N-01",
			},
		}
		self.assertEqual(self.module.btx_from_seed(seed, [tool], CONVENTIONS), seed)

	def test_subjects_and_names_are_escaped(self):
		odd = {
			"kind": "run",
			"markup": "Polylength",
			"subject": "IL Run A(B)\\C) x",
			"name": "Odd (n) & <co>",
		}
		accent = {"kind": "run", "markup": "Polylength", "subject": "IL Run Café", "name": "Café"}
		data = self.module.btx_from_seed(seed_btx(), [odd, accent], CONVENTIONS, title="T & <1>")
		title, items = read_btx(data)
		self.assertEqual(title, "T & <1>")
		self.assertIn(b"/Subj(IL Run A\\(B\\)\\\\C\\) x)", items[0]["data"])
		self.assertEqual(self.module.pdf_text(items[0]["subject"]), odd["subject"])
		self.assertEqual(items[0]["name"], odd["name"])
		self.assertIn("<Name>Odd (n) &amp; &lt;co&gt;</Name>", data.decode("utf-8"))
		self.assertIn(b"/Subj(\\376\\377\\000I", items[1]["data"])
		self.assertEqual(self.module.pdf_text(items[1]["subject"]), accent["subject"])
		self.assertEqual(self.module.pdf_text(b"(a\\(b\\)\\\\c\\101\\\r\nd)"), "a(b)\\cAd")
		self.assertEqual(self.module.pdf_text(b"<FEFF00490044>"), "ID")

	def test_utf16_seed(self):
		seed = seed_btx(codec="utf-16-le")
		files, report = self.module.btx_tool_sets(seed, self.tools, CONVENTIONS)
		self.assertEqual(report["xml_encoding"], "utf-16-le with byte order mark")
		for name in TOOL_SETS:
			self.assertTrue(
				files[name].startswith(
					codecs.BOM_UTF16_LE + '<?xml version="1.0" encoding="utf-16"?>'.encode("utf-16-le")
				)
			)
			self.assertEqual(strip_items(xml_text(files[name])), strip_items(xml_text(seed)))
		_title, items = read_btx(files["ilLumenate Fixtures.btx"])
		self.assertEqual(
			[item["subject"] for item in items],
			[literal(tool["subject"]) for tool in self.tools if tool["group"] == "Fixtures"],
		)

	def test_payload_encodings_are_kept(self):
		for mode, check in (
			("base64", lambda raw: raw.startswith("eJ") and re.fullmatch(r"[A-Za-z0-9+/=]+", raw)),
			("hex", lambda raw: raw.startswith("789c") and raw == raw.lower()),
			("HEX", lambda raw: raw.startswith("789C") and raw == raw.upper()),
		):
			files, report = self.module.btx_tool_sets(seed_btx(mode=mode), self.tools, CONVENTIONS)
			_title, items = read_btx(files["ilLumenate Runs.btx"])
			self.assertTrue(all(check(item["raw"]) for item in items), mode)
			self.assertEqual(items[0]["subject"], literal(self.tools[0]["subject"]))
			self.assertIn("zlib level 6 (re-compresses byte for byte)", report["payloads"][0])
		files, report = self.module.btx_tool_sets(seed_btx(level=9), self.tools, CONVENTIONS)
		self.assertEqual(report["payloads"], ["hex upper case, zlib level 9 (re-compresses byte for byte)"])
		self.assertTrue(read_btx(files["ilLumenate Runs.btx"])[1][0]["raw"].startswith("78DA"))

	def test_missing_kinds_are_reported(self):
		seed = seed_btx(((*RUN, RUN_COLUMNS), COUNT))
		files, report = self.module.btx_tool_sets(seed, self.tools, CONVENTIONS)
		self.assertEqual(sorted(files), sorted(TOOL_SETS))
		self.assertEqual(report["missing_kinds"], ["Area", "Length", "Rectangle"])
		self.assertEqual(
			[row["subject"] for row in report["skipped"]], ["IL Room", "IL Cabinet", "IL Jumper"]
		)
		_title, items = read_btx(files["ilLumenate Runs.btx"])
		self.assertNotIn(literal("IL Room"), [item["subject"] for item in items])
		# Only a Count in the seed: no run tool set at all.
		files, report = self.module.btx_tool_sets(seed_btx((COUNT,)), self.tools, CONVENTIONS)
		self.assertEqual(sorted(files), ["ilLumenate Fixtures.btx", "ilLumenate Power and Controls.btx"])
		self.assertIn("Polylength", report["missing_kinds"])
		_files, kit, _zipped = self.kit(btx=seed)
		self.assertEqual(kit["btx"]["missing_kinds"], ["Area", "Length", "Rectangle"])
		with self.assertRaisesRegex(self.module.SeedError, "no tool has a seed tool"):
			self.module.btx_from_seed(
				seed_btx((LENGTH,)), [tool for tool in self.tools if tool["kind"] == "fixture"], CONVENTIONS
			)

	def test_seed_tools_are_classified_by_subject_then_shape(self):
		psu = ("PSU", "Circle", "CountMeasure", "IL PSU PS-96-24 @PS-01", ())
		unnamed = ("Unnamed", "Circle", "CountMeasure", "Cloud+", ())
		rectangle = ("Box", "Square", None, "Cloud+", ())
		polygon_run = ("Odd", "Polygon", "PolygonDimension", "IL Run X", ())
		seed = seed_btx((unnamed, psu, rectangle, polygon_run))
		doc = self.module.SeedXml(seed, "seed")
		items = self.module.btx_seed_items(doc, CONVENTIONS)
		self.assertEqual(
			[(item.kind, item.markup) for item in items],
			[(None, "Count"), ("psu", "Count"), (None, "Rectangle"), (None, "Area")],
		)
		fixture = next(tool for tool in self.tools if tool["kind"] == "fixture")
		cabinet = next(tool for tool in self.tools if tool["kind"] == "cabinet")
		self.assertIs(self.module._template(items, fixture, CONVENTIONS), items[0])
		self.assertIs(self.module._template(items, cabinet, CONVENTIONS), items[2])
		psu_tool = next(tool for tool in self.tools if tool["kind"] == "psu")
		self.assertIs(self.module._template(items, psu_tool, CONVENTIONS), items[1])

	def test_unreadable_seed_ships_verbatim_with_the_reason(self):
		good = seed_btx()
		broken = good.replace(good[good.index(b"<Raw>") + 5 : good.index(b"</Raw>")], b"789C" + b"00" * 20, 1)
		cases = {
			"inflate": broken,
			"DOCTYPE": seed_btx(doctype='<!DOCTYPE x [<!ENTITY big "aaaa">]>'),
			"not well-formed": good.replace(b"</Mode>", b"</Mod>", 1),
			"no tool item": b'<?xml version="1.0"?><BluebeamRevuToolSet><Title>x</Title></BluebeamRevuToolSet>',
			"mixes upper and lower": good.replace(b"<Raw>789C", b"<Raw>789c", 1),
			"cap": b"<a>" + b" " * (32 * 1024 * 1024) + b"</a>",
		}
		for reason, seed in cases.items():
			with self.assertRaisesRegex(self.module.SeedError, reason):
				self.module.btx_from_seed(seed, self.tools, CONVENTIONS)
		files, kit, _zipped = self.kit(btx=broken)
		self.assertEqual(files["ilLumenate-master.btx"], broken)
		self.assertFalse(set(files) & set(TOOL_SETS))
		self.assertEqual(kit["derived_files"], [])
		self.assertFalse(kit["btx"]["generated"])
		self.assertIn("inflate", kit["btx"]["reason"])
		try:
			text = pdf_text(files["README.pdf"])
		except ImportError:
			self.skipTest("pypdf is not installed")
		self.assertIn("import it into the Tool Chest", text)
		self.assertNotIn("Manage Tool Sets > Import", text)

	def test_generated_tool_sets_in_the_kit(self):
		files, kit, (name, data) = self.kit(btx=seed_btx(), columns=columns_seed())
		self.assertEqual(files["ilLumenate-master.btx"], seed_btx())
		self.assertEqual(files["columns.xml"], columns_seed())
		self.assertEqual(kit["derived_files"], sorted([*TOOL_SETS, "ilLumenate columns.xml"]))
		self.assertTrue(kit["btx"]["generated"])
		self.assertTrue(kit["columns_xml"]["generated"])
		self.assertEqual(set(kit["files"]), set(files) - {"kit.json"})
		self.assertEqual(self.kit(btx=seed_btx(), columns=columns_seed())[2], (name, data), "deterministic")
		self.assertEqual(set(zipfile.ZipFile(io.BytesIO(data)).namelist()), set(files))
		try:
			text = " ".join(pdf_text(files["README.pdf"]).split())
		except ImportError:
			self.skipTest("pypdf is not installed")
		self.assertIn("Tool Chest > Manage Tool Sets > Import", text)
		self.assertIn("derived from the Revu-exported seed tool set", text)
		self.assertIn("import ilLumenate columns.xml in Manage Columns", text)

	def test_columns_are_copied_from_a_seed_column(self):
		seed = columns_seed()
		data, report = self.module.columns_xml_from_seed(seed, CONVENTIONS)
		names = [column["name"] for column in CONVENTIONS["columns"]]
		found = ["ilL Kind", "ilL Type", "ilL W-ft", "ilL Watts"]
		self.assertTrue(report["generated"])
		self.assertEqual(report["found"], found)
		self.assertEqual(report["missing"], [name for name in names if name not in found])
		self.assertEqual(report["added"], report["missing"])
		self.assertEqual(
			(report["not_added"], report["extra"], report["type_mismatch"]), ([], ["Checked By"], [])
		)
		end = seed.index(b"</CustomColumns>")
		self.assertTrue(data.startswith(seed[:end]), "the seed's own columns are unchanged")
		root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", data.decode("utf-8")))
		columns = {column.get("Name"): column for column in root.findall("Column")}
		for definition in CONVENTIONS["columns"]:
			column = columns[definition["name"]]
			self.assertEqual(column.get("Type"), definition["type"], definition["name"])
			self.assertEqual(column.get("Visible"), "True")
			self.assertEqual(column.get("Formula"), definition.get("formula"), definition["name"])
			choices = [item.text for item in column.findall("Items/Item")]
			self.assertEqual(choices, definition.get("choices") or [], definition["name"])
		self.assertEqual(self.module.columns_xml_from_seed(seed, CONVENTIONS), (data, report))

	def test_columns_are_reported_not_made_when_unsure(self):
		# Element-style columns, type as a code: Text columns are copied, nothing else is.
		seed = (
			b"<Columns>\n  <Column>\n    <Name>ilL Type</Name>\n    <Type>0</Type>\n  </Column>\n</Columns>\n"
		)
		data, report = self.module.columns_xml_from_seed(seed, CONVENTIONS)
		text_columns = [
			c["name"] for c in CONVENTIONS["columns"] if c["type"] == "Text" and c["name"] != "ilL Type"
		]
		self.assertEqual(report["added"], text_columns)
		self.assertEqual(
			{row["column"] for row in report["not_added"]},
			{c["name"] for c in CONVENTIONS["columns"] if c["type"] != "Text"},
		)
		self.assertIn("<Name>ilL Note</Name>\n    <Type>0</Type>", data.decode("utf-8"))
		reasons = {row["type"]: row["reason"] for row in report["not_added"]}
		self.assertIn("no recognisable type field", reasons["Number"])
		self.assertIn("choices go", reasons["Choice"])
		# A per-column id: never copied.
		seed = b'<Columns><Column Name="ilL Type" Type="Text" Id="{0f8fad5b-d9cb-469f-a165-70867728950e}"/></Columns>'
		data, report = self.module.columns_xml_from_seed(seed, CONVENTIONS)
		self.assertEqual((data, report["generated"], report["added"]), (seed, False, []))
		self.assertIn("per-column fields: Id", report["not_added"][0]["reason"])
		# No column at all, a DOCTYPE, or a broken file: verbatim, with the reason.
		for seed, reason in (
			(b"<columns/>\r\n", "names no conventions column"),
			(b'<!DOCTYPE c [<!ENTITY x "y">]><c>&x;</c>', "DOCTYPE"),
			(b"<c><d></c>", "not well-formed"),
		):
			data, report = self.module.columns_xml_from_seed(seed, CONVENTIONS)
			self.assertEqual((data, report["generated"]), (seed, False))
			self.assertIn(reason, report["reason"])
		files, kit, _zipped = self.kit(columns=b"<columns/>\r\n")
		self.assertEqual(kit["columns_xml"]["missing"], [c["name"] for c in CONVENTIONS["columns"]])
		self.assertNotIn("ilLumenate columns.xml", files)
		try:
			text = " ".join(pdf_text(files["README.pdf"]).split())
		except ImportError:
			self.skipTest("pypdf is not installed")
		self.assertIn("Then add these columns by hand", text)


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
