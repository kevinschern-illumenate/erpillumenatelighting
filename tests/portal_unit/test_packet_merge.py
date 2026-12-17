"""Packets merge from files on disk in a child process (2026-12-16: a 59 MB packet killed the worker)."""

import io
import os
import signal
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
	ArrayObject,
	DictionaryObject,
	EncodedStreamObject,
	NameObject,
	NumberObject,
	StreamObject,
)
from test_packets import pdf_bytes

from illumenate_lighting.illumenate_lighting.api.pdf_scripts import contains_javascript
from illumenate_lighting.illumenate_lighting.portal import packet_merge

GENERATED = Path(__file__).resolve().parents[1] / "fixtures/spec_sheets/generated"


class Merge(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.addCleanup(self.folder.cleanup)

	def write(self, name, content):
		path = os.path.join(self.folder.name, name)
		Path(path).write_bytes(content)
		return path

	def test_documents_merge_in_order_with_forms_kept_and_scripts_removed(self):
		kit = (GENERATED / "KIT-RA01.pdf").read_bytes()
		self.assertTrue(contains_javascript(kit), "a generated sheet carries viewer scripts")
		paths = [
			self.write("cover.pdf", pdf_bytes(1, text="COVER")),
			self.write("kit.pdf", kit),
			self.write("tape.pdf", (GENERATED / "led-hd-sw.pdf").read_bytes()),
		]
		out = os.path.join(self.folder.name, "packet.pdf")
		self.assertEqual(packet_merge.merge_in_child([*paths, paths[1]], out), 7)
		merged = Path(out).read_bytes()
		reader = PdfReader(io.BytesIO(merged))
		self.assertEqual(len(reader.pages), 7)
		self.assertIn("COVER", reader.pages[0].extract_text())
		self.assertTrue(reader.get_fields(), "the sheets' form fields are kept")
		self.assertFalse(contains_javascript(merged), "storing the packet need not parse it again")
		self.assertFalse(os.path.exists(out + ".json"), "the request file is removed")

	def test_repeated_documents_are_stored_once(self):
		page = pdf_bytes(1, text="X" * 4000)
		path = self.write("sheet.pdf", page)
		out = os.path.join(self.folder.name, "packet.pdf")
		self.assertEqual(packet_merge.merge_in_child([path] * 5, out), 5)
		self.assertLess(os.path.getsize(out), 3 * len(page))

	def test_only_uncompressed_content_is_compressed(self):
		writer = PdfWriter()
		page = writer.add_blank_page(width=612, height=792)
		raw = StreamObject()
		raw._data = b"0 0 m 10 10 l S"
		drawing = StreamObject()
		drawing._data = zlib.compress(b"1 1 m 9 9 l S\n" * 1000)
		drawing[NameObject("/Filter")] = NameObject("/FlateDecode")
		page[NameObject("/Contents")] = ArrayObject([writer._add_object(raw), writer._add_object(drawing)])
		compressed = drawing._data
		packet_merge._compress_raw_content(writer, page)
		first, second = (ref.get_object() for ref in page["/Contents"])
		self.assertEqual(first["/Filter"], "/FlateDecode")
		self.assertEqual(first.get_data(), b"0 0 m 10 10 l S")
		self.assertIs(second, drawing)
		self.assertEqual(second._data, compressed, "a compressed drawing is not decoded and redone")
		writer.compress_identical_objects()  # the replaced stream keeps its object number
		out = io.BytesIO()
		writer.write(out)
		self.assertEqual(len(PdfReader(out).pages), 1)

	def sheet_with_photo(self, profile=b"profile-a", name="photo.pdf"):
		"""A one-page sheet drawing a Flate image whose colour space is its own ICC profile object."""
		writer = PdfWriter()
		page = writer.add_blank_page(width=612, height=792)
		icc = StreamObject()
		icc._data = zlib.compress(profile * 50)
		icc.update({NameObject("/N"): NumberObject(3), NameObject("/Filter"): NameObject("/FlateDecode")})
		image = StreamObject()
		image._data = zlib.compress(bytes(range(256)) * 300)
		image.update(
			{
				NameObject("/Type"): NameObject("/XObject"),
				NameObject("/Subtype"): NameObject("/Image"),
				NameObject("/Width"): NumberObject(100),
				NameObject("/Height"): NumberObject(256),
				NameObject("/BitsPerComponent"): NumberObject(8),
				NameObject("/Filter"): NameObject("/FlateDecode"),
				NameObject("/ColorSpace"): ArrayObject([NameObject("/ICCBased"), writer._add_object(icc)]),
			}
		)
		page[NameObject("/Resources")] = DictionaryObject(
			{NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): writer._add_object(image)})}
		)
		drawing = StreamObject()
		drawing._data = b"q 100 0 0 256 0 0 cm /Im0 Do Q"
		page[NameObject("/Contents")] = writer._add_object(drawing)
		out = io.BytesIO()
		writer.write(out)
		return self.write(name, out.getvalue())

	@staticmethod
	def image_numbers(reader):
		return [page["/Resources"]["/XObject"].raw_get("/Im0").idnum for page in reader.pages]

	def test_a_repeated_sheets_images_are_stored_once_without_being_decoded(self):
		path = self.sheet_with_photo()
		writer = PdfWriter()
		for _ in range(3):
			writer.append(path)
		# Each copy has its own colour profile object, so pypdf's own dedupe would miss them;
		# and decoding megabytes of photos to compare them is what killed the worker.
		with patch.object(EncodedStreamObject, "get_data", side_effect=AssertionError("decoded")):
			self.assertGreaterEqual(packet_merge._dedupe_streams(writer), 4)
		packet_merge._drop_unreachable(writer)
		out = io.BytesIO()
		writer.write(out)
		reader = PdfReader(out)
		self.assertEqual(len(set(self.image_numbers(reader))), 1)
		self.assertEqual(len(reader.pages[2]["/Resources"]["/XObject"]["/Im0"].get_data()), 256 * 300)
		self.assertLess(len(out.getvalue()), 2 * os.path.getsize(path))

	def test_a_form_appended_twice_keeps_its_fields_values_and_widgets(self):
		writer = PdfWriter(clone_from=str(GENERATED / "KIT-RA01.pdf"))
		writer.update_page_form_field_values(
			writer.pages[0], {"project_name": "Packet test", "fixture_type": "A1"}, auto_regenerate=False
		)
		source = io.BytesIO()
		writer.write(source)
		path = self.write("kit.pdf", source.getvalue())
		original = PdfReader(path)
		out = os.path.join(self.folder.name, "packet.pdf")
		packet_merge.merge([path, path], out)
		merged = PdfReader(out)
		values = {name: field.get("/V") for name, field in merged.get_fields().items()}
		self.assertEqual(values["project_name"], "Packet test")
		self.assertEqual(values["fixture_type"], "A1")
		self.assertEqual(values["display_step_3"], "BK")
		pages = len(original.pages)
		for index, page in enumerate(original.pages):
			widgets = len(page.get("/Annots") or [])
			for copy in (index, index + pages):
				self.assertEqual(len(merged.pages[copy].get("/Annots") or []), widgets)
		# Each copy's widgets stay its own objects; only their drawings may be shared.
		first = {ref.idnum for ref in merged.pages[0].get("/Annots") or []}
		second = {ref.idnum for ref in merged.pages[pages].get("/Annots") or []}
		self.assertFalse(first & second)

	def test_streams_that_point_at_different_content_are_kept_apart(self):
		paths = [self.sheet_with_photo(b"profile-a", "a.pdf"), self.sheet_with_photo(b"profile-b", "b.pdf")]
		out = os.path.join(self.folder.name, "packet.pdf")
		self.assertEqual(packet_merge.merge([*paths, paths[0]], out), 3)
		numbers = self.image_numbers(PdfReader(out))
		self.assertNotEqual(numbers[0], numbers[1], "same pixels, different colour profile")
		self.assertEqual(numbers[0], numbers[2])

	def test_streams_in_a_cycle_are_left_alone(self):
		writer = PdfWriter()
		forms = []
		for _ in range(2):
			page = writer.add_blank_page(width=612, height=792)
			form = StreamObject()
			form._data = b"0 0 m 1 1 l S"
			form[NameObject("/Subtype")] = NameObject("/Form")
			ref = writer._add_object(form)
			# A form that lists itself among its own resources: not comparable, never merged.
			form[NameObject("/Resources")] = DictionaryObject(
				{NameObject("/XObject"): DictionaryObject({NameObject("/Fm0"): ref})}
			)
			page[NameObject("/Resources")] = DictionaryObject(
				{NameObject("/XObject"): DictionaryObject({NameObject("/Fm0"): ref})}
			)
			forms.append(ref)
		self.assertEqual(packet_merge._dedupe_streams(writer), 0)
		self.assertIsNotNone(forms[0].get_object())
		self.assertIsNotNone(forms[1].get_object())

	def test_objects_nothing_reaches_are_dropped(self):
		writer = PdfWriter()
		writer.add_blank_page(width=612, height=792)
		orphan = writer._add_object(DictionaryObject({NameObject("/Orphan"): NumberObject(1)}))
		self.assertEqual(packet_merge._drop_unreachable(writer), 1)
		self.assertIsNone(writer._objects[orphan.idnum - 1])
		out = io.BytesIO()
		writer.write(out)
		self.assertEqual(len(PdfReader(out).pages), 1)

	def run_child(self, completed=None, error=None):
		path = self.write("sheet.pdf", pdf_bytes(1))
		out = os.path.join(self.folder.name, "packet.pdf")
		with patch.object(packet_merge.subprocess, "run", side_effect=error, return_value=completed):
			return packet_merge.merge_in_child([path, path], out)

	def test_a_merge_killed_for_memory_says_so(self):
		killed = subprocess.CompletedProcess([], -signal.SIGKILL, "", "")
		with self.assertRaisesRegex(packet_merge.MergeError, r"ran out of memory \(2 documents, 0 MB\)"):
			self.run_child(killed)

	def test_a_merge_that_fails_names_its_error(self):
		failed = subprocess.CompletedProcess(
			[], 1, "", "Traceback ...\npypdf.errors.PdfReadError: broken xref\n"
		)
		with self.assertRaisesRegex(packet_merge.MergeError, "broken xref"):
			self.run_child(failed)
		crashed = subprocess.CompletedProcess([], -signal.SIGSEGV, "", "")
		with self.assertRaisesRegex(packet_merge.MergeError, f"signal {int(signal.SIGSEGV)}"):
			self.run_child(crashed)

	def test_a_merge_over_time_is_stopped(self):
		with self.assertRaisesRegex(packet_merge.MergeError, "within 30 minutes"):
			self.run_child(error=subprocess.TimeoutExpired("python", 1800))

	def test_without_a_child_process_the_merge_runs_here(self):
		self.assertEqual(self.run_child(error=OSError("no fork")), 2)
		# A child that cannot import the merge code is the server's environment, not the documents.
		for stderr in (
			"/usr/bin/python3: Error while finding module specification for 'x' (ModuleNotFoundError: No module named 'x')",
			"Traceback ...\nModuleNotFoundError: No module named 'pypdf'",
		):
			with self.subTest(stderr=stderr):
				self.assertEqual(self.run_child(subprocess.CompletedProcess([], 1, "", stderr)), 2)


if __name__ == "__main__":
	unittest.main()
