"""The lighting symbol library (``tools/cad_toolkit/symbols/build_symbol_library.py``): ``symbols.json``,
the DXF and the PDF are committed in step with the generator, in inches, with no block named like the
toolkit's own symbols, and list the same symbols."""

import io
import json
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DXF = REPO / "illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.dxf"
PDF = REPO / "illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.pdf"
SYMBOLS = REPO / "tools/cad_toolkit/symbols/symbols.json"
GENERATOR = REPO / "tools/cad_toolkit/symbols/build_symbol_library.py"
# DXF entity type for each symbols.json primitive (a fill is a solid HATCH; its outline is its own polyline).
DXF_TYPES = {
	"line": "LINE",
	"circle": "CIRCLE",
	"arc": "ARC",
	"polyline": "LWPOLYLINE",
	"fill": "HATCH",
	"text": "TEXT",
}
REGENERATE = "run python3 -B -m tools.cad_toolkit.symbols.build_symbol_library and commit symbols.json, the DXF and the PDF"


def pairs(text):
	"""The DXF's (group code, value) pairs."""
	lines = text.splitlines()
	return [(lines[i].strip(), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]


class SymbolLibrary(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.pairs = pairs(DXF.read_text(encoding="utf-8"))

	def blocks(self):
		names, after_block = set(), False
		for code, value in self.pairs:
			if code == "0":
				after_block = value == "BLOCK"
			elif after_block and code == "2":
				names.add(value)
				after_block = False
		return names

	def test_every_generated_symbol_is_a_block_in_the_committed_file(self):
		listed = set(re.findall(r'"(LTG-[A-Z0-9-]+)"', GENERATOR.read_text(encoding="utf-8")))
		self.assertGreaterEqual(len(listed), 50)
		self.assertEqual(
			{name for name in self.blocks() if name.startswith("LTG-")},
			listed,
			"run python3 -m tools.cad_toolkit.symbols.build_symbol_library and commit the DXF",
		)

	def test_inches_and_no_toolkit_block_names(self):
		units = [pair for pair in self.pairs if pair == ("9", "$INSUNITS")]
		self.assertTrue(units)
		index = self.pairs.index(("9", "$INSUNITS"))
		self.assertEqual(self.pairs[index + 1], ("70", "1"))
		self.assertFalse([name for name in self.blocks() if name.upper().startswith(("IL-", "ILX-"))])

	def block_entities(self):
		"""``{block name: [(entity type, {group code: [values]})]}`` for every block definition."""
		blocks, current, entity = {}, None, None
		for code, value in self.pairs:
			if code == "0":
				if value == "BLOCK":
					current, entity = "", None
					continue
				if value == "ENDBLK":
					current, entity = None, None
					continue
				if current:
					entity = (value, {})
					blocks[current].append(entity)
				continue
			if current == "" and code == "2":
				current = value
				blocks[current] = []
			elif entity is not None:
				entity[1].setdefault(code, []).append(value)
		return blocks

	def test_json_dxf_and_pdf_list_the_same_symbols(self):
		library = json.loads(SYMBOLS.read_text(encoding="utf-8"))
		self.assertEqual(library["schema"], "ilsymbols/1")
		names = [symbol["name"] for symbol in library["symbols"]]
		self.assertEqual(len(names), len(set(names)))
		self.assertEqual(len(names), 54)
		dxf = {name for name in self.blocks() if name.startswith("LTG-")}
		self.assertEqual(set(names), dxf, REGENERATE)
		listed = set(re.findall(r'"(LTG-[A-Z0-9-]+)"', GENERATOR.read_text(encoding="utf-8")))
		self.assertEqual(set(names), listed, REGENERATE)
		for symbol in library["symbols"]:
			self.assertEqual(
				set(symbol), {"name", "category", "description", "size_rule", "units", "primitives"}
			)
			self.assertIn(symbol["size_rule"], ("symbol", "real"))
			self.assertEqual(symbol["units"], "in")
			self.assertEqual(symbol["size_rule"] == "real", symbol["name"].endswith("-R"), symbol["name"])
			self.assertTrue(symbol["primitives"])
			for primitive in symbol["primitives"]:
				self.assertIn(primitive["type"], DXF_TYPES)
		try:
			import pypdf
		except ImportError:
			self.skipTest("pypdf is not installed")
		reader = pypdf.PdfReader(io.BytesIO(PDF.read_bytes()))
		text = "\n".join(page.extract_text() for page in reader.pages)
		for name in names:
			self.assertIn(name, text)

	def test_dxf_blocks_are_drawn_from_the_json(self):
		"""Each block has exactly its primitives (one entity per primitive, in order, layer 0 ByBlock),
		with the JSON's radii, text and base point at 0,0."""
		library = json.loads(SYMBOLS.read_text(encoding="utf-8"))
		blocks = self.block_entities()
		for symbol in library["symbols"]:
			entities = blocks[symbol["name"]]
			self.assertEqual(
				[kind for kind, _codes in entities],
				[DXF_TYPES[primitive["type"]] for primitive in symbol["primitives"]],
				symbol["name"] + ": " + REGENERATE,
			)
			for (kind, codes), primitive in zip(entities, symbol["primitives"], strict=True):
				self.assertEqual(codes["8"], ["0"])
				self.assertEqual(codes["62"][0], "0")
				if kind in ("CIRCLE", "ARC"):
					self.assertAlmostEqual(float(codes["40"][0]), primitive["r"], places=9)
					self.assertAlmostEqual(float(codes["10"][0]), primitive["c"][0], places=9)
					self.assertAlmostEqual(float(codes["20"][0]), primitive["c"][1], places=9)
				elif kind == "LWPOLYLINE":
					self.assertEqual(int(codes["90"][0]), len(primitive["points"]))
					xs = [float(value) for value in codes["10"]]
					self.assertEqual(len(xs), len(primitive["points"]))
					for x, point in zip(xs, primitive["points"], strict=True):
						self.assertAlmostEqual(x, point[0], places=9)
				elif kind == "TEXT":
					self.assertEqual(codes["1"], [primitive["text"]])
					self.assertAlmostEqual(float(codes["40"][0]), primitive["height"], places=9)

	def test_pdf_is_the_committed_render_of_the_json(self):
		sys.path.insert(0, str(REPO))
		try:
			from tools.cad_toolkit.symbols import symbols_pdf
		finally:
			sys.path.remove(str(REPO))
		library = json.loads(SYMBOLS.read_text(encoding="utf-8"))
		document = symbols_pdf.render(library)
		self.assertEqual(PDF.read_bytes(), document.to_bytes(), REGENERATE)
		self.assertEqual(symbols_pdf.render(library).to_bytes(), document.to_bytes(), "deterministic")
		try:
			import pypdf
		except ImportError:
			self.skipTest("pypdf is not installed")
		reader = pypdf.PdfReader(io.BytesIO(PDF.read_bytes()))
		self.assertEqual(len(reader.pages), len(document.pages))
		self.assertGreaterEqual(len(reader.pages), 2)
		for page in reader.pages:
			self.assertEqual((float(page.mediabox.width), float(page.mediabox.height)), (792.0, 612.0))
		counts = Counter(symbol["category"] for symbol in library["symbols"])
		text = "\n".join(page.extract_text() for page in reader.pages)
		for category in counts:
			self.assertIn(category, text)
		self.assertIn("Real size: 24 x 48 in", text)
		self.assertIn("On the sheet: 0.25 x 0.25 in", text)

	def test_resources_page_links_the_file(self):
		self.assertIn(
			DXF.name, (REPO / "illumenate_lighting/templates/pages/resources.py").read_text(encoding="utf-8")
		)


if __name__ == "__main__":
	unittest.main()
