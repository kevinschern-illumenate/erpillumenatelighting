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
	_scan(writer._root_object, writer.pages, strip=True)
	# Not pypdf's ``compress_identical_objects``: it decodes every stream to hash it and keeps the
	# decoded copy (a 59 MB packet's merge went from 160 MB to 354 MB), and it never merges a
	# repeated sheet's images because each copy points at its own colour profile object.
	_dedupe_streams(writer)
	_drop_unreachable(writer)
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


# Entries that point back up the document (a page's /Parent, an annotation's /P) are compared by
# object number, not followed: they would reach the page tree, and two streams that differ only
# there are not the same stream.
_BY_NUMBER = ("/Parent", "/P")


def _dedupe_streams(writer):
	"""Store identical streams once, comparing their encoded bytes; nothing is decoded.

	Two streams are identical when their encoded data is the same and so is their dictionary
	(``/Length`` aside), with every object it points at compared by content, recursively: the
	images of a repeated kit sheet match even though each copy has its own colour profile
	object. Every reference to a duplicate is pointed at the first copy and the duplicate is
	dropped. Only streams are merged (images, fonts, drawings, colour profiles); pages and other
	dictionaries keep their own objects. Returns the number of streams dropped.
	"""
	from pypdf.generic import StreamObject

	objects = writer._objects
	digests = {}
	first = {}
	duplicate = {}
	for index, obj in enumerate(objects):
		if not isinstance(obj, StreamObject):
			continue
		try:
			digest = _digest(writer, index + 1, digests)
		except RecursionError:
			continue
		if digest is None:
			continue
		if digest in first:
			duplicate[index + 1] = first[digest]
		else:
			first[digest] = index + 1
	if not duplicate:
		return 0
	_repoint(writer, duplicate)
	for idnum in duplicate:
		objects[idnum - 1] = None
	return len(duplicate)


def _digest(writer, idnum, digests):
	"""A hash of object ``idnum``'s content and everything it points at, or None if it has none.

	An object met again while its own digest is being worked out (a cycle) gets None, and so
	does everything that reaches it: those objects are never merged.
	"""
	import hashlib

	if idnum in digests:
		return digests[idnum]
	digests[idnum] = None  # in progress: a cycle back to here is not comparable
	obj = writer._objects[idnum - 1] if 0 < idnum <= len(writer._objects) else None
	if obj is None:
		return None
	parts = []
	if not _encode(writer, obj, parts, digests):
		return None
	digest = hashlib.sha256(b"".join(parts)).digest()
	digests[idnum] = digest
	return digest


def _encode(writer, obj, parts, digests):
	"""Append a canonical encoding of ``obj`` to ``parts``; False if it reaches a cycle."""
	import hashlib
	import io

	from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject

	if isinstance(obj, IndirectObject):
		if obj.pdf is not writer:
			return False
		target = _digest(writer, obj.idnum, digests)
		if target is None:
			return False
		parts.append(b"R" + target)
		return True
	if isinstance(obj, DictionaryObject):
		# dict.items: pypdf's own item access resolves references, which would hide them here.
		items = sorted(
			(key, value)
			for key, value in dict.items(obj)
			if not (isinstance(obj, StreamObject) and key == "/Length")
		)
		parts.append(b"S<<" if isinstance(obj, StreamObject) else b"<<")
		for key, value in items:
			parts.append(str(key).encode("utf-8", "surrogatepass") + b"\x00")
			if key in _BY_NUMBER and isinstance(value, IndirectObject):
				parts.append(f"#{value.idnum}".encode())
			elif not _encode(writer, value, parts, digests):
				return False
		parts.append(b">>")
		if isinstance(obj, StreamObject):
			parts.append(hashlib.sha256(obj._data or b"").digest())
		return True
	if isinstance(obj, ArrayObject):
		parts.append(b"[")
		for value in list.__iter__(obj):
			if not _encode(writer, value, parts, digests):
				return False
		parts.append(b"]")
		return True
	out = io.BytesIO()
	obj.write_to_stream(out)
	parts.append(type(obj).__name__.encode() + b":" + out.getvalue() + b"\x00")
	return True


def _repoint(writer, duplicate):
	"""Point every reference to an object in ``duplicate`` (number -> number) at its first copy."""
	from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

	stack = [obj for obj in writer._objects if isinstance(obj, (DictionaryObject, ArrayObject))]
	while stack:
		obj = stack.pop()
		entries = dict.items(obj) if isinstance(obj, DictionaryObject) else enumerate(list.__iter__(obj))
		for key, value in list(entries):
			if isinstance(value, IndirectObject):
				if value.pdf is writer and value.idnum in duplicate:
					target = duplicate[value.idnum]
					if isinstance(obj, DictionaryObject):
						dict.__setitem__(obj, key, IndirectObject(target, 0, writer))
					else:
						list.__setitem__(obj, key, IndirectObject(target, 0, writer))
			elif isinstance(value, (DictionaryObject, ArrayObject)):
				stack.append(value)


def _drop_unreachable(writer):
	"""Drop objects nothing reaches from the catalog or document info (left by merged copies and
	removed scripts), as ``compress_identical_objects`` did. Returns the number dropped."""
	from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

	objects = writer._objects
	reached = set()
	starts = [writer._root_object]
	info = getattr(writer, "_info", None)
	if info is not None:
		starts.append(info)
	stack = list(starts)
	while stack:
		obj = stack.pop()
		if isinstance(obj, IndirectObject):
			if obj.pdf is not writer or obj.idnum in reached or not 0 < obj.idnum <= len(objects):
				continue
			reached.add(obj.idnum)
			stack.append(objects[obj.idnum - 1])
		elif isinstance(obj, DictionaryObject):
			stack.extend(dict.values(obj))
		elif isinstance(obj, ArrayObject):
			stack.extend(list.__iter__(obj))
	for start in starts:
		ref = getattr(start, "indirect_reference", None)
		if ref is not None:
			reached.add(ref.idnum)
	dropped = 0
	for index, obj in enumerate(objects):
		if obj is not None and index + 1 not in reached:
			objects[index] = None
			dropped += 1
	return dropped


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
