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
from pypdf.generic import ArrayObject, NameObject, StreamObject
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
