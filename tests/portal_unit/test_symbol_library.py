"""The lighting symbol library DXF (``tools/cad_toolkit/symbols/build_symbol_library.py``) is committed
in step with its generator, in inches, with no block named like the toolkit's own symbols."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DXF = REPO / "illumenate_lighting/public/cad_toolkit/ilLumenate-lighting-symbols.dxf"
GENERATOR = REPO / "tools/cad_toolkit/symbols/build_symbol_library.py"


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

	def test_resources_page_links_the_file(self):
		self.assertIn(
			DXF.name, (REPO / "illumenate_lighting/templates/pages/resources.py").read_text(encoding="utf-8")
		)


if __name__ == "__main__":
	unittest.main()
