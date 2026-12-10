"""``tools/spec_sheets/strip_generated_sheet.py`` keeps a generated sheet's form contract only."""

import io
import json
import sys
import unittest
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from illumenate_lighting.illumenate_lighting.api import spec_sheet_fill
from tools.spec_sheets.strip_generated_sheet import strip

FIXTURE = ROOT / "tests/fixtures/spec_sheets/generated/KIT-RA01.pdf"


def with_artwork(source):
	"""The fixture with page drawings added back, as the generator's output has."""
	writer = PdfWriter(clone_from=PdfReader(io.BytesIO(source)))
	for page in writer.pages:
		art = DecodedStreamObject()
		art.set_data(b"0 0 1 rg 10 10 500 700 re f " * 2000)
		page[NameObject("/Contents")] = writer._add_object(art)
	output = io.BytesIO()
	writer.write(output)
	return output.getvalue()


class Strip(unittest.TestCase):
	def test_keeps_fields_widgets_and_highlights_and_drops_the_artwork(self):
		source = with_artwork(FIXTURE.read_bytes())
		stripped = strip(source)
		self.assertLess(len(stripped), len(source) / 2)
		before, after = spec_sheet_fill.inspect(source), spec_sheet_fill.inspect(stripped)
		self.assertEqual(after, before)
		reader = PdfReader(io.BytesIO(stripped))
		self.assertEqual(
			json.loads(reader.metadata["/Subject"]),
			json.loads(PdfReader(io.BytesIO(source)).metadata["/Subject"]),
		)
		for page in reader.pages:
			self.assertEqual(page.get_contents().get_data().strip(), b"")
			self.assertTrue(
				all(annot.get_object()["/Subtype"] == "/Widget" for annot in page.get("/Annots") or [])
			)
		self.assertNotIn("/StructTreeRoot", reader.trailer["/Root"])

	def test_a_stripped_sheet_still_fills(self):
		result = spec_sheet_fill.fill(strip(FIXTURE.read_bytes()), steps={"1": "WL", "2": "MG"})
		self.assertEqual(result["selected"], {"1": "WL", "2": "MG"})


if __name__ == "__main__":
	unittest.main()
