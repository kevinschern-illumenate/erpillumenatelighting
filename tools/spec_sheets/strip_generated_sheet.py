"""Cut a generated spec sheet down to its form contract, for use as a test fixture.

A generated spec sheet (n8n plus the PDF generator) is 0.3 to 3 MB, almost all of it page
artwork. The packet fill only reads the form fields, their widget appearances and the
highlight boxes in the PDF Subject, so this keeps exactly those and drops the rest:

- every page keeps its size and its widget annotations (with their appearance streams);
- page content is replaced by an empty stream and page resources are emptied;
- the AcroForm, the field values the generator preset, the document JavaScript and the
  metadata are kept; the tagged-PDF structure tree (it points into the dropped content) is not.

Usage::

    python -m tools.spec_sheets.strip_generated_sheet in.pdf out.pdf

The result is what ``tests/portal_unit/test_spec_sheet_contract.py`` loads, so a change in
the generator's form contract shows up in CI once a fresh sheet is stripped and committed.
"""

import argparse
import io

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject


def strip(source: bytes) -> bytes:
	writer = PdfWriter(clone_from=PdfReader(io.BytesIO(source)))
	for page in writer.pages:
		empty = DecodedStreamObject()
		empty.set_data(b"")
		page[NameObject("/Contents")] = writer._add_object(empty)
		page[NameObject("/Resources")] = DictionaryObject()
		annots = page.get("/Annots")
		if annots is not None:
			kept = ArrayObject(
				annot for annot in annots.get_object() if annot.get_object().get("/Subtype") == "/Widget"
			)
			if kept:
				page[NameObject("/Annots")] = kept
			else:
				del page[NameObject("/Annots")]
	# Chromium tags the PDF; the structure tree points into the dropped page content.
	for key in ("/StructTreeRoot", "/MarkInfo"):
		if key in writer._root_object:
			del writer._root_object[NameObject(key)]
	for page in writer.pages:
		if "/StructParents" in page:
			del page[NameObject("/StructParents")]
	first = io.BytesIO()
	writer.write(first)
	# A writer keeps every object it cloned; cloning the result again keeps only what is reachable.
	compact = PdfWriter(clone_from=PdfReader(io.BytesIO(first.getvalue())))
	compact.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
	output = io.BytesIO()
	compact.write(output)
	return output.getvalue()


def main():
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("source")
	parser.add_argument("target")
	args = parser.parse_args()
	with open(args.source, "rb") as handle:
		data = strip(handle.read())
	with open(args.target, "wb") as handle:
		handle.write(data)
	print(f"{args.target}: {len(data)} bytes")


if __name__ == "__main__":
	main()
