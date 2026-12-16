"""Merge a packet's documents from files on disk, in a child process.

A packet's documents used to be held in the worker as bytes, merged there, and the merged packet
parsed again to remove the spec sheets' JavaScript before it was stored. When a merge took more
memory than the worker had, the worker was killed and the job could only say "Worker
interrupted" (2026-12-16: a kit spec sheet grew from 1.2 MB to 5.9 MB and nine kit lines made
59 MB of documents). Now:

- each document is written to a temporary file as it is prepared, and read back one at a time
  while merging, so the worker never holds them all;
- the merge runs in its own process (``python -m ...packet_merge``): whatever stops it (memory,
  a crash in a PDF library), the worker survives and the job says what happened;
- JavaScript is removed from the merged document before it is written, so storing the packet
  does not parse and copy the whole packet again.

Nothing here needs Frappe, so the child process imports only pypdf and ``api.pdf_scripts``.
"""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

# The directory holding the ``illumenate_lighting`` package, so the child can import this module.
APP_ROOT = Path(__file__).resolve().parents[3]
MODULE = "illumenate_lighting.illumenate_lighting.portal.packet_merge"
# A merge of hundreds of pages takes minutes; the packet job itself has an hour.
CHILD_TIMEOUT = 1800


class MergeError(ValueError):
	"""The documents could not be merged; the message says why, for the job and its issue log."""


def merge(paths, out_path):
	"""Merge the PDFs at ``paths`` in order into ``out_path``; returns the page count.

	The same steps as ``spec_submittal._merge_pdfs``: ``append`` keeps each document's form
	(filled values stay visible), identical objects are stored once and uncompressed content
	streams are deflated, nothing is resampled. JavaScript actions are removed as ``pdf_scripts``
	does.
	"""
	from pypdf import PdfWriter

	from illumenate_lighting.illumenate_lighting.api.pdf_scripts import _scan

	writer = PdfWriter()
	for path in paths:
		# pypdf reads one document at a time; its bytes are released once its objects are copied.
		writer.append(str(path))
	for page in writer.pages:
		_compress_raw_content(writer, page)
	# pypdf < 4 has no deduplication; the packet is still valid, only larger.
	if hasattr(writer, "compress_identical_objects"):
		writer.compress_identical_objects()
	_scan(writer._root_object, writer.pages, strip=True)
	pages = len(writer.pages)
	with open(out_path, "wb") as handle:
		writer.write(handle)
	return pages


def _compress_raw_content(writer, page):
	"""Deflate the content streams of ``page`` that are stored uncompressed, each on its own.

	``page.compress_content_streams()`` joins and decodes every content stream of the page to
	recompress them as one, so one small uncompressed stream next to megabytes of compressed
	drawing decodes all of it. Streams that are already compressed are left as they are.
	"""
	from pypdf.generic import ArrayObject, IndirectObject

	contents = page.get("/Contents")
	if contents is None:
		return
	listed = contents.get_object()
	refs = list(listed) if isinstance(listed, ArrayObject) else [page.raw_get("/Contents")]
	if not all(isinstance(ref, IndirectObject) and ref.pdf is writer for ref in refs):
		# A direct content stream cannot be replaced on its own; pypdf's whole-page way does it.
		page.compress_content_streams()
		return
	for ref in refs:
		stream = ref.get_object()
		if not stream.get("/Filter"):
			encoded = stream.flate_encode()
			# The same object number: everything that points at the stream still does.
			encoded.indirect_reference = ref
			writer._objects[ref.idnum - 1] = encoded


def _describe(paths):
	size = sum(os.path.getsize(path) for path in paths)
	return f"{len(paths)} documents, {size / 1_000_000:.0f} MB"


def merge_in_child(paths, out_path, *, timeout=CHILD_TIMEOUT):
	"""``merge`` in a child process; returns the page count or raises :class:`MergeError`.

	When no child process can be started at all, the merge runs here instead.
	"""
	paths = [str(path) for path in paths]
	request = Path(f"{out_path}.json")
	request.write_text(json.dumps({"paths": paths, "out": str(out_path)}), encoding="utf-8")
	env = {
		**os.environ,
		"PYTHONPATH": os.pathsep.join(filter(None, (str(APP_ROOT), os.environ.get("PYTHONPATH")))),
	}
	try:
		result = subprocess.run(
			[sys.executable, "-m", MODULE, str(request)],
			capture_output=True,
			text=True,
			timeout=timeout,
			env=env,
			check=False,
		)
	except subprocess.TimeoutExpired:
		raise MergeError(
			f"The packet's documents could not be merged within {timeout // 60} minutes ({_describe(paths)})"
		) from None
	except OSError:
		return merge(paths, out_path)
	finally:
		request.unlink(missing_ok=True)
	if result.returncode == 0:
		try:
			return int(json.loads(result.stdout.strip().splitlines()[-1])["pages"])
		except (ValueError, KeyError, IndexError):
			raise MergeError("The packet merge did not report its page count") from None
	if result.returncode == -signal.SIGKILL:
		raise MergeError(f"Merging the packet's documents ran out of memory ({_describe(paths)})")
	if result.returncode < 0:
		raise MergeError(
			f"Merging the packet's documents stopped with signal {-result.returncode} ({_describe(paths)})"
		)
	detail = (result.stderr or "").strip().splitlines()
	last = detail[-1] if detail else ""
	if last.startswith(("ModuleNotFoundError", "ImportError")) or "Error while finding module" in last:
		# The child could not load the merge code (the server's Python environment, not the
		# documents): merge here, as packets always were.
		return merge(paths, out_path)
	raise MergeError(f"The packet's documents could not be merged: {last or 'no output'}")


def main(argv=None):
	request = json.loads(Path((argv or sys.argv[1:])[0]).read_text(encoding="utf-8"))
	pages = merge(request["paths"], request["out"])
	print(json.dumps({"pages": pages}))


if __name__ == "__main__":
	main()
