"""JavaScript is stripped from PDFs before Frappe stores them (api/pdf_scripts.py).

Frappe's ``File.check_content`` refuses a PDF whose catalog or pages reach a ``/JS`` entry
("This PDF cannot be uploaded as it contains unsafe content"). The generated spec sheets carry
document JavaScript and widget calculate actions, which broke generated spec packets.
``_frappe_would_refuse`` follows Frappe's own walk (``frappe.utils.pdf.pdf_contains_js``).
"""

import io
import pathlib
import unittest

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
	ArrayObject,
	DictionaryObject,
	IndirectObject,
	NameObject,
	TextStringObject,
)

from illumenate_lighting.illumenate_lighting.api import pdf_scripts, spec_sheet_fill

GENERATED = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "spec_sheets" / "generated"


def _frappe_would_refuse(content):
	reader = PdfReader(io.BytesIO(content))

	def walk(obj, seen):
		if isinstance(obj, IndirectObject):
			key = (obj.idnum, obj.generation)
			if key in seen:
				return False
			seen.add(key)
			obj = obj.get_object()
		if isinstance(obj, dict):
			for key, value in obj.items():
				if key == "/Parent":
					continue
				if key == "/JS" or walk(value, seen):
					return True
		elif isinstance(obj, list):
			return any(walk(item, seen) for item in obj)
		return False

	if walk(reader.trailer.get("/Root", {}), set()):
		return True
	return any(walk(page, set()) for page in reader.pages)


def _script(writer, code="app.alert(1)"):
	return writer._add_object(
		DictionaryObject(
			{
				NameObject("/S"): NameObject("/JavaScript"),
				NameObject("/JS"): TextStringObject(code),
			}
		)
	)


def _scripted_pdf():
	writer = PdfWriter()
	page = writer.add_blank_page(200, 200)
	# Document JavaScript as the generator writes it (pypdf 7 dropped add_js).
	writer._root_object[NameObject("/Names")] = DictionaryObject(
		{
			NameObject("/JavaScript"): DictionaryObject(
				{
					NameObject("/Names"): ArrayObject(
						[
							TextStringObject("ill_no_field_highlight"),
							_script(writer, "app.runtimeHighlight = false;"),
						]
					)
				}
			)
		}
	)
	writer._root_object[NameObject("/OpenAction")] = _script(writer)
	page[NameObject("/AA")] = DictionaryObject({NameObject("/O"): _script(writer)})
	link = DictionaryObject(
		{
			NameObject("/Type"): NameObject("/Annot"),
			NameObject("/Subtype"): NameObject("/Link"),
			NameObject("/Rect"): ArrayObject([]),
			NameObject("/A"): DictionaryObject(
				{
					NameObject("/S"): NameObject("/URI"),
					NameObject("/URI"): TextStringObject("https://example.com"),
					NameObject("/Next"): ArrayObject([_script(writer)]),
				}
			),
		}
	)
	page[NameObject("/Annots")] = ArrayObject([writer._add_object(link)])
	output = io.BytesIO()
	writer.write(output)
	return output.getvalue()


class TestPdfScripts(unittest.TestCase):
	def test_generated_fixtures_carry_scripts(self):
		for path in sorted(GENERATED.glob("*.pdf")):
			with self.subTest(path.name):
				self.assertTrue(_frappe_would_refuse(path.read_bytes()))
				self.assertTrue(pdf_scripts.contains_javascript(path.read_bytes()))

	def test_strip_makes_generated_sheets_storable_and_keeps_the_form(self):
		for path in sorted(GENERATED.glob("*.pdf")):
			with self.subTest(path.name):
				source = path.read_bytes()
				stripped = pdf_scripts.strip_javascript(source)
				self.assertFalse(_frappe_would_refuse(stripped))
				before, after = PdfReader(io.BytesIO(source)), PdfReader(io.BytesIO(stripped))
				self.assertEqual(len(before.pages), len(after.pages))
				self.assertEqual(set(before.get_fields()), set(after.get_fields()))

	def test_filled_sheets_are_storable(self):
		for path in sorted(GENERATED.glob("*.pdf")):
			with self.subTest(path.name):
				filled = spec_sheet_fill.fill(path.read_bytes(), text={"project_name": "Job"}, steps={})
				self.assertFalse(_frappe_would_refuse(filled["pdf"]))

	def test_every_kind_of_script_is_removed(self):
		source = _scripted_pdf()
		self.assertTrue(_frappe_would_refuse(source))
		stripped = pdf_scripts.strip_javascript(source)
		self.assertFalse(_frappe_would_refuse(stripped))
		root = PdfReader(io.BytesIO(stripped)).trailer["/Root"]
		self.assertNotIn("/OpenAction", root)
		self.assertNotIn("/Names", root)
		link = root["/Pages"]["/Kids"][0]["/Annots"][0].get_object()
		self.assertEqual(link["/A"]["/URI"], "https://example.com")

	def test_outline_cycles_do_not_hide_scripts(self):
		# Real sheets carry bookmarks: /Next and /Prev point at each other. The first version
		# followed resolved objects, looped on that cycle and silently stripped nothing.
		writer = PdfWriter()
		writer.add_blank_page(100, 100)
		for index in range(200):
			writer.add_outline_item(f"Item {index}", 0)
		root = writer._root_object
		names = DictionaryObject(
			{
				NameObject("/JavaScript"): DictionaryObject(
					{NameObject("/Names"): ArrayObject([TextStringObject("x"), _script(writer)])}
				)
			}
		)
		# The outline is walked before the document JavaScript.
		ordered = DictionaryObject()
		for key in list(root.keys()):
			ordered[NameObject(key)] = dict.__getitem__(root, key)
		ordered[NameObject("/Names")] = names
		root.clear()
		root.update(ordered)
		output = io.BytesIO()
		writer.write(output)
		source = output.getvalue()
		self.assertTrue(_frappe_would_refuse(source))
		self.assertTrue(pdf_scripts.contains_javascript(source))
		stripped = pdf_scripts.strip_javascript(source)
		self.assertFalse(_frappe_would_refuse(stripped))
		self.assertEqual(len(PdfReader(io.BytesIO(stripped)).outline), 200)

	def test_clean_and_non_pdf_content_is_returned_unchanged(self):
		writer = PdfWriter()
		writer.add_blank_page(100, 100)
		output = io.BytesIO()
		writer.write(output)
		clean = output.getvalue()
		self.assertIs(pdf_scripts.strip_javascript(clean), clean)
		self.assertEqual(pdf_scripts.strip_javascript(b"not a pdf"), b"not a pdf")


if __name__ == "__main__":
	unittest.main()
