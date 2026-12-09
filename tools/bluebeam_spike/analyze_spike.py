"""Analyze a Bluebeam Revu spike job folder and draft the spike report (WP0, items 1-10).

Usage (from the repository root)::

	python3 -m tools.bluebeam_spike.analyze_spike tools/system_designer/fixtures/cad/bluebeam/<job>
	python3 -m tools.bluebeam_spike.analyze_spike <job folder> --out-dir /tmp/<job>

	# item 1, hand-edited Tool Set: change one Subject inside a .btx (also inside its
	# hex/base64 zlib payloads) and write a copy to re-import into Revu
	python3 -m tools.bluebeam_spike.analyze_spike --edit-btx <job>/toolset.btx \\
		--old "IL Fixture D1" --new "IL Fixture D9" --out <job>/toolset.edited.btx

The folder holds what ``SPIKE_STEPS.md`` asks for: ``plan.pdf``, round-trip variants
``plan.<variant>.pdf``, ``markups.csv``, ``markups.xml``, ``toolset.btx``, ``columns.xml``,
``profile.bpx`` (any ``.btx``/``.bpx``/``.bax``/``.xml``/``.csv``/``.pdf`` is read). The
analysis is printed and written as ``analysis.json`` and ``analysis.md`` (a draft of the
sections of ``docs/BLUEBEAM_SPIKE_REPORT.md``).

What it does:

(a) Decodes every .btx/.bpx/.bax/.xml: safe XML parse, element paths and attributes, hex or
    base64 payloads (``<Raw>`` and the like) inflated with zlib/gzip/deflate and shown as text,
    recursively when the payload is XML; a zip container is listed and its XML members decoded.
(b) Probes every PDF with ``probe_pdf`` and lists each markup (Subject, /NM, Subtype and /IT,
    vertices, computed and stored length, measure source) with a structural dump of every
    non-standard key (for example /BSIColumnData).
(c) Compares /NM between ``plan.pdf`` and each variant (same, edited, changed, added, removed).
(d) Reads the Markups Summary CSV and XML: columns, the conventions' custom columns, ID/Parent,
    and whether a row's ID equals the /NM of the PDF markup it matches (Subject + page + length).
(e) Checks Subjects against ``tools/bluebeam/conventions.json``.
(f) Writes one status line per spike item (answered, partial, needs-manual, n/a) with evidence.

Safety: every input is untrusted data. Nothing is executed, rendered or fetched (no network).
XML with a DOCTYPE or ENTITY declaration is refused, so no entity can be defined or loaded.
Size caps: 200 MB per PDF (enforced by ``probe_pdf`` too), 20 MB per XML/CSV/Tool Set file,
20 MB per decompressed payload, 200 files per folder; symlinks and sub-folders are skipped.
"""

import argparse
import base64
import codecs
import csv
import gzip
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import Path

from tools.bluebeam_spike import probe_pdf

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONVENTIONS = REPO_ROOT / "tools" / "bluebeam" / "conventions.json"

MAX_PDF_BYTES = 200 * 1024 * 1024
MAX_TEXT_BYTES = 20 * 1024 * 1024
MAX_DECODED_BYTES = 20 * 1024 * 1024
MAX_FILES = 200
MAX_ZIP_MEMBERS = 500
MAX_XML_ELEMENTS = 500_000
MAX_CSV_ROWS = 100_000
MAX_PAYLOADS = 200
MAX_NEST = 2
MAX_DUMP_DEPTH = 6
MAX_DUMP_ITEMS = 60
PAYLOAD_MIN_CHARS = 32
PREVIEW_CHARS = 2000
SHORT_CHARS = 300

OUTPUT_NAMES = frozenset(("analysis.json", "analysis.md"))
EXPECTED_VARIANTS = ("saved-again", "save-as", "copy-paste", "duplicated-page", "edited-in-markups-list")
NON_MARKUP_SUBTYPES = frozenset(
	("/Link", "/Widget", "/Popup", "/PrinterMark", "/TrapNet", "/Watermark", "/Screen", "/Movie")
)
# Revu tool names in conventions.json -> PDF annotation subtypes (Count is what the spike learns).
MARKUP_SUBTYPES = {
	"Polylength": {"/PolyLine"},
	"Length": {"/Line"},
	"Area": {"/Polygon"},
	"Rectangle": {"/Square", "/Polygon"},
}
ROLE_NAMES = {
	"subject": ("subject",),
	"page_index": ("pageindex", "page", "pagenumber", "pageno"),
	"page_label": ("pagelabel",),
	"measurement": ("measurement", "length"),
	"unit": ("measurementunit", "measurementunits", "unit", "units"),
	"id": ("id", "markupid", "uniqueid", "nm"),
	"parent": ("parent", "parentid"),
	"count": ("count",),
	"area": ("area",),
	"space": ("space",),
}

ITEM_TITLES = {
	1: "Tool Set (.btx) format, and whether an edited or generated .btx loads",
	2: "Saved tools keep custom column values and write them on the markups they place",
	3: "Where custom column values live in the PDF, and their format",
	4: "PDF keys Revu writes for measurement and scale (/Measure, /VP)",
	5: "Count structure in the PDF and in the Markups Summary (ID and Parent)",
	6: "Dynamic Tool Set Scaler with Drawing-mode symbols and Count tools",
	7: "Scripting plan tier",
	8: "Studio API payloads",
	9: "iPad end of life, Symbols feature, DWG symbols",
	10: "/NM stability through Save, Save As, copy-paste and Markups list edits",
}


class UnsafeInput(ValueError):
	"""The input was refused (DOCTYPE/ENTITY in XML, over a size cap, not a regular file)."""


# --------------------------------------------------------------------------- small helpers


def _trunc(value, limit=SHORT_CHARS):
	value = "" if value is None else str(value)
	return value if len(value) <= limit else value[:limit] + f"... [{len(value)} chars]"


def _norm(value):
	return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _collapse(value):
	return " ".join(str(value or "").split())


def _local(tag):
	return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else str(tag)


def _read_bounded(path, limit):
	path = Path(path)
	if path.is_symlink() or not path.is_file():
		raise UnsafeInput(f"{path.name}: not a regular file")
	size = path.stat().st_size
	if size > limit:
		raise UnsafeInput(f"{path.name}: {size} bytes, over the {limit} byte cap")
	with path.open("rb") as handle:
		data = handle.read(limit + 1)
	if len(data) > limit:
		raise UnsafeInput(f"{path.name}: over the {limit} byte cap")
	return data


def decode_text(data):
	"""Bytes to text: BOM first (UTF-8, UTF-16), then strict UTF-8, then cp1252."""
	if data.startswith(codecs.BOM_UTF8):
		return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
	if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
		return data.decode("utf-16", errors="replace"), "utf-16"
	if data[:4] == b"<\x00?\x00":
		return data.decode("utf-16-le", errors="replace"), "utf-16-le"
	if data[:4] == b"\x00<\x00?":
		return data.decode("utf-16-be", errors="replace"), "utf-16-be"
	try:
		return data.decode("utf-8"), "utf-8"
	except UnicodeDecodeError:
		return data.decode("cp1252", errors="replace"), "cp1252"


def _textual(data):
	sample = data[:4096]
	if not sample:
		return False
	if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
		return True
	printable = sum(1 for b in sample if b in (9, 10, 13) or 32 <= b < 127 or b >= 160)
	return printable / len(sample) >= 0.85


def _looks_like(data):
	head = data[:200].lstrip(b"\xef\xbb\xbf\r\n\t ")
	if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
		head = decode_text(data[:400])[0].lstrip().encode("utf-8", errors="replace")
	if head.startswith(b"<<"):
		return "pdf-dict"
	if head.startswith(b"<"):
		return "xml"
	if head.startswith(b"%PDF"):
		return "pdf"
	if head.startswith(b"PK\x03\x04"):
		return "zip"
	if b"/Type" in data[:4096] and b"<<" in data[:4096]:
		return "pdf-dict"
	return "text" if _textual(data) else "binary"


# --------------------------------------------------------------------------- payloads

_HEX = re.compile(r"[0-9A-Fa-f]+")
_ELEMENT_TEXT = re.compile(rf"(>)(\s*[A-Za-z0-9+/=\s]{{{PAYLOAD_MIN_CHARS},}}?\s*)(<)")
_B64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")


def _inflate(raw, wbits):
	try:
		inflater = zlib.decompressobj(wbits)
		out = inflater.decompress(raw, MAX_DECODED_BYTES)
	except zlib.error:
		return None
	if inflater.unconsumed_tail:
		return out, True
	if not inflater.eof or not out:
		return None
	return out, False


def _try_decompress(raw):
	"""(method, data, truncated) for zlib, gzip or raw deflate data, else None."""
	if len(raw) >= 2 and (raw[0] & 0x0F) == 8 and ((raw[0] << 8) | raw[1]) % 31 == 0:
		result = _inflate(raw, 15)
		if result:
			return "zlib", *result
	if raw.startswith(b"\x1f\x8b"):
		result = _inflate(raw, 31)
		if result:
			return "gzip", *result
	result = _inflate(raw, -15)
	if result and _textual(result[0]):
		return "deflate", *result
	return None


def decode_payload(value):
	"""Decode a hex or base64 string (optionally zlib/gzip/deflate inside). Returns a dict or None.

	The dict has ``encoding`` (hex/base64), ``compression`` (zlib/gzip/deflate/None), ``data``
	(the decoded bytes, internal) and the hex letter case so ``--edit-btx`` can re-encode it.
	"""
	compact = re.sub(r"\s+", "", value or "")
	if len(compact) < PAYLOAD_MIN_CHARS or len(compact) > MAX_TEXT_BYTES * 2:
		return None
	candidates = []
	if _HEX.fullmatch(compact) and len(compact) % 2 == 0:
		candidates.append(("hex", bytes.fromhex(compact)))
	if _B64.fullmatch(compact) and len(compact) % 4 == 0:
		try:
			candidates.append(("base64", base64.b64decode(compact, validate=True)))
		except (ValueError, base64.binascii.Error):
			pass
	for encoding, raw in candidates:
		found = _try_decompress(raw)
		if found:
			method, data, truncated = found
			return {
				"encoding": encoding,
				"compression": method,
				"data": data,
				"raw_bytes": len(raw),
				"truncated": truncated,
				"upper": compact.isupper() if encoding == "hex" else None,
			}
	for encoding, raw in candidates:
		if _textual(raw):
			return {
				"encoding": encoding,
				"compression": None,
				"data": raw,
				"raw_bytes": len(raw),
				"truncated": False,
				"upper": compact.isupper() if encoding == "hex" else None,
			}
	return None


def _pdf_literal(raw):
	out, i = bytearray(), 0
	escapes = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
	while i < len(raw):
		char = raw[i : i + 1]
		if char == b"\\" and i + 1 < len(raw):
			nxt = raw[i + 1 : i + 2]
			octal = re.match(rb"[0-7]{1,3}", raw[i + 1 : i + 4])
			if octal:
				out.append(int(octal.group(0), 8) & 0xFF)
				i += 1 + len(octal.group(0))
				continue
			out += escapes.get(nxt, nxt)
			i += 2
			continue
		out += char
		i += 1
	return _pdf_text(bytes(out))


def _pdf_text(raw):
	if raw.startswith(codecs.BOM_UTF16_BE):
		return raw[2:].decode("utf-16-be", errors="replace")
	if raw.startswith(codecs.BOM_UTF8):
		return raw[3:].decode("utf-8", errors="replace")
	return raw.decode("latin-1")


PDF_STRING_KEYS = ("Subj", "T", "NM", "Contents", "Name", "Title", "Label")


def pdf_dict_facts(data):
	"""Key names and a few string values from PDF dictionary syntax (a tool's raw annotation)."""
	names = Counter(m.decode("latin-1") for m in re.findall(rb"/([A-Za-z][A-Za-z0-9#._-]{0,63})", data))
	strings = defaultdict(list)
	for key in PDF_STRING_KEYS:
		pattern = rb"/" + key.encode() + rb"\s*(?:\(((?:\\.|[^\\)])*)\)|<([0-9A-Fa-f\s]*)>)"
		for match in re.finditer(pattern, data, re.DOTALL):
			if match.group(1) is not None:
				value = _pdf_literal(match.group(1))
			else:
				hexdigits = re.sub(rb"\s+", b"", match.group(2))
				if len(hexdigits) % 2:
					hexdigits += b"0"
				value = _pdf_text(bytes.fromhex(hexdigits.decode()))
			if len(strings[key]) < 50:
				strings[key].append(_trunc(value))
	snippets = {}
	for key in ("BSIColumnData", "Measure", "IT"):
		index = data.find(b"/" + key.encode())
		if index >= 0:
			snippets[key] = _trunc(data[index : index + SHORT_CHARS].decode("latin-1"), SHORT_CHARS)
	return {"names": dict(names.most_common(80)), "strings": dict(strings), "snippets": snippets}


def describe_payload(payload, where, conventions, nest):
	data = payload["data"]
	kind = _looks_like(data)
	text = decode_text(data[: PREVIEW_CHARS * 4])[0] if kind != "binary" else None
	out = {
		"where": where,
		"encoding": payload["encoding"],
		"compression": payload["compression"],
		"raw_bytes": payload["raw_bytes"],
		"decoded_bytes": len(data),
		"truncated": payload["truncated"],
		"looks_like": kind,
		"preview": _trunc(text, PREVIEW_CHARS) if text is not None else data[:256].hex(),
	}
	if kind == "pdf-dict":
		out["pdf"] = pdf_dict_facts(data)
	elif kind == "xml" and nest < MAX_NEST:
		try:
			out["xml"] = analyze_xml_bytes(data, conventions, nest=nest + 1)
		except (UnsafeInput, ET.ParseError) as exc:
			out["xml_error"] = _trunc(str(exc))
	full_text = decode_text(data)[0] if kind != "binary" else ""
	out["mentions"] = mentions(full_text, conventions)
	return out


def mentions(text, conventions):
	"""Which convention column names, IL Subjects and /BSIColumnData a decoded text contains."""
	if not text:
		return {"columns": [], "subjects": [], "BSIColumnData": False}
	lower = text.lower()
	columns = [c["name"] for c in conventions["columns"] if c["name"].lower() in lower]
	prefix = re.escape(conventions.get("prefix", "IL"))
	subjects = sorted(
		{_collapse(m) for m in re.findall(rf"(?<![A-Za-z0-9]){prefix} [A-Za-z][^\r\n<>()\"]{{0,80}}", text)}
	)[:50]
	return {"columns": columns, "subjects": subjects, "BSIColumnData": "bsicolumndata" in lower}


# --------------------------------------------------------------------------- XML


def parse_xml(data):
	"""Parse XML bytes safely: DOCTYPE/ENTITY refused, the declared encoding applied by us."""
	if len(data) > MAX_TEXT_BYTES:
		raise UnsafeInput(f"XML is {len(data)} bytes, over the {MAX_TEXT_BYTES} byte cap")
	text, _encoding = decode_text(data)
	if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.IGNORECASE):
		raise UnsafeInput("XML with a DOCTYPE or ENTITY declaration is refused")
	text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
	parser = ET.XMLParser()
	parser.feed(text)
	return parser.close()


def _iter_elements(root):
	"""Depth-first (element, path) pairs without recursion, bounded."""
	stack = [(root, "")]
	count = 0
	while stack:
		element, parent = stack.pop()
		count += 1
		if count > MAX_XML_ELEMENTS:
			raise UnsafeInput(f"XML has more than {MAX_XML_ELEMENTS} elements")
		path = f"{parent}/{_local(element.tag)}"
		yield element, path
		stack.extend((child, path) for child in reversed(list(element)))


def find_names_in_xml(root, names):
	"""Where each name (normalized) appears as an attribute value, text or tag; first hit."""
	wanted = {_norm(n): n for n in names}
	found = {}
	for element, path in _iter_elements(root):
		values = [_local(element.tag), (element.text or "").strip(), *element.attrib.values()]
		for value in values:
			key = _norm(value)
			if key in wanted and wanted[key] not in found:
				found[wanted[key]] = {
					"path": path,
					"attrib": {_local(k): _trunc(v, 120) for k, v in list(element.attrib.items())[:20]},
					"children": {
						_local(c.tag): _trunc((c.text or "").strip(), 120) or dict(list(c.attrib.items())[:6])
						for c in list(element)[:20]
					},
				}
	return {
		"found": [n for n in names if n in found],
		"missing": [n for n in names if n not in found],
		"where": found,
	}


def analyze_xml_bytes(data, conventions, nest=0):
	root = parse_xml(data)
	paths = Counter()
	attributes = defaultdict(dict)
	texts = {}
	payloads = []
	payload_count = 0
	values_for_mentions = []
	for element, path in _iter_elements(root):
		paths[path] += 1
		sources = [(f"{path}@{_local(k)}", v) for k, v in element.attrib.items()]
		for name, value in element.attrib.items():
			attributes[path].setdefault(_local(name), _trunc(value, 120))
		text = (element.text or "").strip()
		if text:
			sources.append((path, text))
			texts.setdefault(path, _trunc(text, 120))
		for where, value in sources:
			if len(value) < PAYLOAD_MIN_CHARS:
				values_for_mentions.append(value)
				continue
			payload = decode_payload(value) if payload_count < MAX_PAYLOADS else None
			if payload is None:
				values_for_mentions.append(value[:PREVIEW_CHARS])
				continue
			payload_count += 1
			payloads.append(describe_payload(payload, f"{where}[{paths[path]}]", conventions, nest))
	column_names = [c["name"] for c in conventions["columns"]]
	return {
		"root": _local(root.tag),
		"root_attributes": {_local(k): _trunc(v, 120) for k, v in root.attrib.items()},
		"elements": dict(paths.most_common(200)),
		"attributes": {p: a for p, a in list(attributes.items())[:200]},
		"text_samples": dict(list(texts.items())[:200]),
		"payloads": payloads,
		"payload_count": payload_count,
		"mentions": mentions("\n".join(values_for_mentions), conventions),
		"columns": find_names_in_xml(root, column_names),
	}


def analyze_container(path, conventions):
	"""A .btx/.bpx/.bax/.xml file: XML, a zip of XML, or something else (shown as bytes)."""
	name = Path(path).name
	try:
		data = _read_bounded(path, MAX_TEXT_BYTES)
	except UnsafeInput as exc:
		return {"file": name, "status": "refused", "reason": str(exc)}
	out = {"file": name, "size": len(data), "magic": data[:16].hex(), "looks_like": _looks_like(data)}
	if out["looks_like"] == "zip":
		out["status"] = "zip"
		out["members"] = _zip_members(data, conventions)
		return out
	if out["looks_like"] in ("xml", "text"):
		try:
			out["xml"] = analyze_xml_bytes(data, conventions)
			out["status"] = "xml"
			return out
		except UnsafeInput as exc:
			return {**out, "status": "refused", "reason": str(exc)}
		except ET.ParseError as exc:
			out["xml_error"] = _trunc(str(exc))
	whole = _try_decompress(data)
	if whole:
		method, decoded, truncated = whole
		payload = {
			"encoding": "binary",
			"compression": method,
			"data": decoded,
			"raw_bytes": len(data),
			"truncated": truncated,
		}
		out["payloads"] = [describe_payload(payload, "(whole file)", conventions, 0)]
		out["status"] = "compressed"
		return out
	payload = decode_payload(data.decode("latin-1")) if _textual(data) else None
	if payload:
		out["payloads"] = [describe_payload(payload, "(whole file)", conventions, 0)]
		out["status"] = "encoded"
		return out
	out["status"] = "unknown"
	out["preview"] = _trunc(decode_text(data[:PREVIEW_CHARS])[0], PREVIEW_CHARS)
	return out


def _zip_members(data, conventions):
	members = []
	try:
		archive = zipfile.ZipFile(io.BytesIO(data))
	except zipfile.BadZipFile as exc:
		return [{"error": _trunc(str(exc))}]
	with archive:
		infos = archive.infolist()
		for info in infos[:MAX_ZIP_MEMBERS]:
			entry = {
				"name": _trunc(info.filename, 200),
				"size": info.file_size,
				"compressed": info.compress_size,
			}
			if info.is_dir() or info.file_size > MAX_DECODED_BYTES:
				members.append(entry)
				continue
			try:
				with archive.open(info) as handle:
					content = handle.read(MAX_DECODED_BYTES + 1)
			except Exception as exc:
				entry["error"] = _trunc(str(exc))
				members.append(entry)
				continue
			entry["looks_like"] = _looks_like(content)
			if entry["looks_like"] == "xml":
				try:
					entry["xml"] = analyze_xml_bytes(content[:MAX_DECODED_BYTES], conventions, nest=1)
				except (UnsafeInput, ET.ParseError) as exc:
					entry["xml_error"] = _trunc(str(exc))
			else:
				entry["preview"] = _trunc(decode_text(content[:PREVIEW_CHARS])[0], 500)
			members.append(entry)
		if len(infos) > MAX_ZIP_MEMBERS:
			members.append({"note": f"{len(infos) - MAX_ZIP_MEMBERS} more members not read"})
	return members


# --------------------------------------------------------------------------- PDF


def dump(obj, depth=0, seen=frozenset()):
	"""Structural dump of a pypdf object: types, keys, decoded strings and streams (truncated)."""
	from pypdf import generic

	if isinstance(obj, generic.IndirectObject):
		key = (obj.idnum, obj.generation)
		ref = f"{obj.idnum} {obj.generation} R"
		if key in seen or depth >= MAX_DUMP_DEPTH:
			return {"t": "ref", "ref": ref}
		try:
			target = obj.get_object()
		except Exception as exc:
			return {"t": "ref", "ref": ref, "error": _trunc(str(exc))}
		out = dump(target, depth + 1, seen | {key})
		out["ref"] = ref
		return out
	if obj is None or isinstance(obj, generic.NullObject):
		return {"t": "null"}
	if isinstance(obj, (bool, generic.BooleanObject)):
		return {"t": "bool", "v": bool(obj)}
	if isinstance(obj, generic.NameObject):
		return {"t": "name", "v": str(obj)}
	if isinstance(obj, generic.TextStringObject):
		value = str(obj)
		out = {"t": "string", "enc": "utf-16" if getattr(obj, "autodetect_utf16", False) else "pdfdoc"}
		out["v"] = _trunc(value, PREVIEW_CHARS)
		payload = decode_payload(value)
		if payload:
			out["payload"] = describe_payload(payload, "string", _EMPTY_CONVENTIONS, MAX_NEST)
		return out
	if isinstance(obj, generic.ByteStringObject):
		raw = bytes(obj)
		out = {"t": "bytes", "n": len(raw)}
		try:
			out["utf8"] = _trunc(raw.decode("utf-8"), PREVIEW_CHARS)
		except UnicodeDecodeError:
			out["hex"] = raw[:256].hex()
			found = _try_decompress(raw)
			if found:
				payload = {"encoding": "bytes", "compression": found[0], "data": found[1]}
				payload.update(raw_bytes=len(raw), truncated=found[2])
				out["payload"] = describe_payload(payload, "bytes", _EMPTY_CONVENTIONS, MAX_NEST)
		return out
	if isinstance(obj, (int, float)):
		return {"t": "number", "v": obj if isinstance(obj, int) else float(obj)}
	if isinstance(obj, generic.StreamObject):
		out = {"t": "stream", "dict": {}}
		for key, value in list(obj.items())[:MAX_DUMP_ITEMS]:
			out["dict"][str(key)] = dump(value, depth + 1, seen)
		try:
			data = obj.get_data()
			out["decoded_length"] = len(data)
			out["looks_like"] = _looks_like(data)
			out["preview"] = _trunc(decode_text(data[: PREVIEW_CHARS * 2])[0], PREVIEW_CHARS)
			if out["looks_like"] == "xml" and len(data) <= MAX_TEXT_BYTES:
				try:
					out["xml_elements"] = dict(
						Counter(p for _e, p in _iter_elements(parse_xml(data))).most_common(60)
					)
				except (UnsafeInput, ET.ParseError) as exc:
					out["xml_error"] = _trunc(str(exc))
		except Exception as exc:
			out["error"] = _trunc(str(exc))
		return out
	if isinstance(obj, generic.DictionaryObject):
		items = list(obj.items())
		out = {"t": "dict", "n": len(items), "keys": {}}
		if depth >= MAX_DUMP_DEPTH:
			out["keys"] = {str(k): {"t": "depth_limit"} for k, _v in items[:MAX_DUMP_ITEMS]}
			return out
		for key, value in items[:MAX_DUMP_ITEMS]:
			out["keys"][str(key)] = dump(value, depth + 1, seen)
		return out
	if isinstance(obj, (generic.ArrayObject, list)):
		items = list(obj)
		out = {"t": "array", "n": len(items)}
		if depth < MAX_DUMP_DEPTH:
			out["items"] = [dump(item, depth + 1, seen) for item in items[:MAX_DUMP_ITEMS]]
		return out
	return {"t": type(obj).__name__, "v": _trunc(str(obj))}


_EMPTY_CONVENTIONS = {"prefix": "IL", "columns": [], "subjects": []}


def dump_strings(node, out=None):
	"""Every string value in a dump (for finding custom column values)."""
	out = [] if out is None else out
	if isinstance(node, dict):
		for key in ("v", "utf8"):
			if isinstance(node.get(key), str) and node.get("t") in ("string", "bytes", "name"):
				out.append(node[key])
		if isinstance(node.get("payload"), dict):
			out.append(node["payload"].get("preview") or "")
		for value in node.values():
			if isinstance(value, (dict, list)):
				dump_strings(value, out)
	elif isinstance(node, list):
		for value in node:
			dump_strings(value, out)
	return out


def _deep_keys(content, report):
	"""Reopen an accepted PDF and dump the non-standard keys the probe named, plus /IRT links."""
	from pypdf import PdfReader

	reader = PdfReader(io.BytesIO(content), strict=False)
	annots, pages, errors = {}, {}, []
	catalog = {}
	try:
		root = reader.trailer["/Root"].get_object()
		for key in [*report["document"].get("catalog_extra_keys", {}), "/PieceInfo"]:
			if key in root:
				catalog[key] = dump(root.get(key))
	except Exception as exc:
		errors.append(f"catalog: {_trunc(str(exc))}")
	for page in report["pages"]:
		number = page["page"]
		try:
			pdf_page = reader.pages[number - 1]
			for key in [*page.get("extra_keys", {}), "/PieceInfo"]:
				if key in pdf_page:
					pages.setdefault(number, {})[key] = dump(pdf_page.get(key))
			raw = pdf_page.get("/Annots")
			raw = raw.get_object() if raw is not None else []
			raw = list(raw)
		except Exception as exc:
			errors.append(f"page {number}: {_trunc(str(exc))}")
			continue
		for annot in page["annotations"]:
			index = annot["index"]
			try:
				obj = raw[index].get_object()
				info = {"keys": {k: dump(obj.get(k)) for k in annot.get("extra_keys", {}) if k in obj}}
				if "/IRT" in obj:
					target = obj["/IRT"].get_object()
					info["IRT"] = str(target.get("/NM")) if target.get("/NM") is not None else "(no /NM)"
				if "/RT" in obj:
					info["RT"] = str(obj["/RT"])
				if "/Popup" in obj:
					info["has_popup"] = True
				annots[(number, index)] = info
			except Exception as exc:
				errors.append(f"page {number} annot[{index}]: {_trunc(str(exc))}")
	return annots, pages, catalog, errors


def _format0(formats):
	if not formats:
		return None
	first = formats[0]
	return {"U": first.get("U"), "C": first.get("C")}


def analyze_pdf(path):
	name = Path(path).name
	try:
		content = _read_bounded(path, MAX_PDF_BYTES)
		report = probe_pdf.probe(content, lenient=True)
	except (UnsafeInput, probe_pdf.PdfRefused) as exc:
		return {"file": name, "status": "refused", "reason": str(exc)}
	try:
		deep, page_keys, catalog_keys, deep_errors = _deep_keys(content, report)
	except Exception as exc:
		deep, page_keys, catalog_keys, deep_errors = {}, {}, {}, [f"reopen: {_trunc(str(exc))}"]
	markups, other = [], Counter()
	viewports = []
	for page in report["pages"]:
		for viewport in page.get("viewports", []):
			measure = viewport.get("Measure") or {}
			viewports.append(
				{
					"page": page["page"],
					"Name": viewport.get("Name"),
					"BBox": viewport.get("BBox"),
					"R": measure.get("R"),
					"X0": _format0(measure.get("X")),
					"D0": _format0(measure.get("D")),
					"A0": _format0(measure.get("A")),
					"extra_keys": sorted(viewport.get("extra_keys") or {}),
					"measure_extra_keys": sorted(measure.get("extra_keys") or {}),
				}
			)
		for annot in page.get("annotations", []):
			if annot["Subtype"] in NON_MARKUP_SUBTYPES:
				other[annot["Subtype"]] += 1
				continue
			extra = deep.get((page["page"], annot["index"]), {})
			nonstandard = extra.get("keys") or {
				k: {"t": "probe", "v": v} for k, v in annot["extra_keys"].items()
			}
			rect = annot.get("Rect")
			markups.append(
				{
					"page": page["page"],
					"index": annot["index"],
					"Subtype": annot["Subtype"],
					"IT": annot["IT"],
					"Subj": annot["Subj"],
					"NM": annot["NM"],
					"T": annot["T"],
					"Contents": _trunc(annot["Contents"], 120) if annot["Contents"] else None,
					"vertices": len(annot["vertices"] or []),
					"path_entries": len(annot["path"] or []),
					"length_basis": annot.get("length_basis"),
					"computed_length": annot["computed_length"],
					"computed_unit": annot["computed_unit"],
					"computed_length_in": annot["computed_length_in"],
					"contents_length_in": annot["contents_length_in"],
					"computed_area": annot.get("computed_area"),
					"measure_source": annot.get("measure_source"),
					"viewport_name": annot.get("viewport_name"),
					"own_measure": annot["Measure"] is not None,
					"rect_size": [round(rect[2] - rect[0], 2), round(rect[3] - rect[1], 2)] if rect else None,
					"IRT": extra.get("IRT"),
					"RT": extra.get("RT"),
					"nonstandard": nonstandard,
				}
			)
	summary = report["summary"]
	return {
		"file": name,
		"status": "ok",
		"strict_parse": report["portal_checks"].get("strict_parse"),
		"producer": report["document"]["info"].get("Producer"),
		"creator": report["document"]["info"].get("Creator"),
		"pages": summary["pages"],
		"summary": {
			k: summary.get(k)
			for k in (
				"annotations",
				"markup_annotations",
				"by_subtype",
				"by_intent",
				"by_subject",
				"by_measure_source",
				"measured_markups",
				"extra_key_names",
				"has_viewports",
				"has_measures",
				"flattened_or_empty",
				"errors",
			)
		},
		"non_markup_annotations": dict(other),
		"viewports": viewports,
		"page_rotation": {p["page"]: p.get("rotation") for p in report["pages"] if p.get("rotation")},
		"page_user_unit": {
			p["page"]: p.get("UserUnit") for p in report["pages"] if p.get("UserUnit") not in (1.0, None)
		},
		"page_errors": {p["page"]: p["errors"] for p in report["pages"] if p.get("errors")},
		"page_nonstandard": {str(k): v for k, v in page_keys.items()},
		"catalog_nonstandard": catalog_keys,
		"dump_errors": deep_errors,
		"markups": markups,
	}


# --------------------------------------------------------------------------- /NM round trips


def _fingerprint(markup):
	length = markup["computed_length"]
	if length is None:
		length = markup["contents_length_in"]
	return (
		markup["page"],
		markup["Subtype"],
		_collapse(markup["Subj"]).lower(),
		markup["vertices"],
		round(length, 2) if length is not None else None,
	)


def _by_nm(markups):
	table, missing = defaultdict(list), 0
	for markup in markups:
		if markup["NM"]:
			table[markup["NM"]].append(markup)
		else:
			missing += 1
	return table, missing


def nm_diff(base, variant):
	"""Compare /NM between plan.pdf markups and a variant's markups."""
	b, b_missing = _by_nm(base)
	v, v_missing = _by_nm(variant)
	kept = sorted(set(b) & set(v))
	same, edited = [], []
	for nm in kept:
		old, new = _fingerprint(b[nm][0]), _fingerprint(v[nm][0])
		if old == new:
			same.append(nm)
		else:
			fields = ("page", "Subtype", "Subj", "vertices", "length")
			edited.append(
				{
					"NM": nm,
					"Subj": v[nm][0]["Subj"],
					"changed": [f for f, x, y in zip(fields, old, new, strict=True) if x != y],
				}
			)
	added_pool = defaultdict(list)
	for nm in sorted(set(v) - set(b)):
		added_pool[_fingerprint(v[nm][0])].append(nm)
	changed, removed = [], []
	for nm in sorted(set(b) - set(v)):
		pool = added_pool.get(_fingerprint(b[nm][0]))
		if pool:
			changed.append(
				{"old": nm, "new": pool.pop(0), "Subj": b[nm][0]["Subj"], "page": b[nm][0]["page"]}
			)
		else:
			removed.append({"NM": nm, "Subj": b[nm][0]["Subj"], "page": b[nm][0]["page"]})
	added = [
		{"NM": nm, "Subj": v[nm][0]["Subj"], "page": v[nm][0]["page"]}
		for pool in added_pool.values()
		for nm in pool
	]
	duplicates = sorted(nm for nm, items in v.items() if len(items) > 1)
	if changed:
		verdict = f"NOT stable: {len(changed)} markup(s) got a new /NM"
	elif removed:
		verdict = f"kept for {len(kept)} markup(s); {len(removed)} removed"
	else:
		verdict = f"stable: all {len(b)} /NM kept"
	if added:
		verdict += f"; {len(added)} new markup(s) with new /NM"
	if duplicates:
		verdict += f"; {len(duplicates)} /NM duplicated inside the variant"
	return {
		"base_markups": len(base),
		"variant_markups": len(variant),
		"base_without_nm": b_missing,
		"variant_without_nm": v_missing,
		"same": len(same),
		"edited": edited,
		"changed": changed,
		"added": added,
		"removed": removed,
		"duplicates_in_variant": duplicates,
		"verdict": verdict,
	}


# --------------------------------------------------------------------------- Markups Summary


def parse_csv_bytes(data):
	if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
		text, encoding = data.decode("utf-16", errors="replace"), "utf-16"
	else:
		try:
			text, encoding = data.decode("utf-8-sig"), "utf-8-sig"
		except UnicodeDecodeError:
			text, encoding = data.decode("cp1252", errors="replace"), "cp1252"
	sample = text[:65536]
	try:
		delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
	except csv.Error:
		delimiter = ","
	rows = []
	errors = []
	try:
		for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
			rows.append(row)
			if len(rows) > MAX_CSV_ROWS + 20:
				errors.append(f"more than {MAX_CSV_ROWS} rows; the rest not read")
				break
	except csv.Error as exc:
		errors.append(f"csv: {_trunc(str(exc))}")
	header_index = next(
		(i for i, row in enumerate(rows[:20]) if any(_norm(c) == "subject" for c in row)),
		next((i for i, row in enumerate(rows) if any(c.strip() for c in row)), 0),
	)
	header = [c.strip() for c in rows[header_index]] if rows else []
	records = []
	for row in rows[header_index + 1 :]:
		if not any(c.strip() for c in row):
			continue
		records.append({header[i] if i < len(header) else f"#{i}": c for i, c in enumerate(row)})
	return {
		"encoding": encoding,
		"delimiter": delimiter,
		"header_row": header_index,
		"columns": header,
		"rows": records,
		"errors": errors,
	}


def xml_table(root):
	"""The repeating child elements of the busiest parent, flattened to {column: value} rows."""
	best = None
	for element, _path in _iter_elements(root):
		children = list(element)
		if not children:
			continue
		tag, n = Counter(_local(c.tag) for c in children).most_common(1)[0]
		if best is None or n > best[2]:
			best = (element, tag, n)
	if best is None:
		return [], []
	parent, tag, _n = best
	columns, rows = [], []
	for record in parent:
		if _local(record.tag) != tag:
			continue
		row = {}
		for key, value in record.attrib.items():
			row.setdefault(_local(key), value)
		for element, _path in _iter_elements(record):
			if element is record or list(element):
				continue
			label = None
			for attribute in ("Name", "name", "Key", "key", "Header", "header", "Column", "column"):
				if attribute in element.attrib:
					label = element.attrib[attribute]
					break
			row.setdefault(label or _local(element.tag), (element.text or "").strip())
		for key in row:
			if key not in columns:
				columns.append(key)
		rows.append(row)
	return columns, rows


def _roles(columns):
	normalized = {_norm(c): c for c in columns}
	return {
		role: next((normalized[n] for n in names if n in normalized), None)
		for role, names in ROLE_NAMES.items()
	}


def _subject_key(value):
	return _collapse(value).lower()


def _row_number(value):
	match = re.match(r"\s*(-?\d+(?:[.,]\d+)?)\s*$", value or "")
	return float(match.group(1).replace(",", ".")) if match else None


def match_rows(rows, roles, markups, conventions):
	"""Match summary rows to PDF markups by Subject + page + length; report ID vs /NM."""
	nm_index = {m["NM"].strip("{}").upper(): m for m in markups if m["NM"]}
	by_subject = defaultdict(list)
	for markup in markups:
		by_subject[_subject_key(markup["Subj"])].append(markup)
	custom = [c["name"] for c in conventions["columns"]]
	stats = Counter()
	page_base = Counter()
	examples = []
	value_hits = defaultdict(lambda: [0, 0])
	for number, row in enumerate(rows):
		rid = (row.get(roles["id"]) or "").strip().strip("{}").upper() if roles["id"] else ""
		if rid:
			stats["rows_with_id"] += 1
			if rid in nm_index:
				stats["id_equals_some_nm"] += 1
		candidates = (
			list(by_subject.get(_subject_key(row.get(roles["subject"])), [])) if roles["subject"] else []
		)
		page = _row_number(row.get(roles["page_index"])) if roles["page_index"] else None
		if page is not None and candidates:
			for offset, base in ((0, "1-based"), (1, "0-based")):
				on_page = [m for m in candidates if m["page"] == int(page) + offset]
				if on_page:
					candidates = on_page
					page_base[base] += 1
					break
			else:
				candidates = []
		matched, method = None, None
		if rid and rid in nm_index and nm_index[rid] in candidates:
			matched, method = nm_index[rid], "id"
		if matched is None and candidates:
			value = row.get(roles["measurement"]) if roles["measurement"] else None
			inches = probe_pdf.parse_length_text(value) if value else None
			bare = _row_number(value) if inches is None else None
			scored = []
			for markup in candidates:
				if inches is not None:
					target = markup["computed_length_in"] or markup["contents_length_in"]
					if target is not None:
						scored.append((abs(target - inches), max(0.5, 0.01 * inches), markup))
				elif bare is not None and markup["computed_length"] is not None:
					scored.append(
						(abs(markup["computed_length"] - bare), max(0.05, 0.01 * abs(bare)), markup)
					)
			scored = [s for s in scored if s[0] <= s[1]]
			if scored:
				matched, method = min(scored, key=lambda s: s[0])[2], "subject+page+length"
			elif inches is None and bare is None and len(candidates) == 1:
				matched, method = candidates[0], "subject+page (only one)"
			elif len(candidates) > 1:
				stats["ambiguous"] += 1
		if matched is None:
			stats["unmatched"] += 1
			continue
		stats["matched"] += 1
		equal = bool(rid) and rid == (matched["NM"] or "").strip("{}").upper()
		if rid:
			stats["matched_with_id"] += 1
			stats["matched_id_equals_nm"] += int(equal)
		strings = "\n".join(dump_strings(matched["nonstandard"])).lower()
		by_norm = {_norm(k): v for k, v in row.items()}
		for column in custom:
			cell = (by_norm.get(_norm(column)) or "").strip()
			if cell:
				value_hits[column][1] += 1
				value_hits[column][0] += int(cell.lower() in strings)
		if len(examples) < 15:
			examples.append(
				{
					"row": number + 1,
					"Subject": row.get(roles["subject"]) if roles["subject"] else None,
					"ID": rid or None,
					"pdf": f"page {matched['page']} annot[{matched['index']}]",
					"NM": matched["NM"],
					"method": method,
					"id_equals_nm": equal if rid else None,
				}
			)
	with_id = stats["matched_with_id"]
	if not with_id:
		verdict = "no ID column or no matched row with an ID"
	elif stats["matched_id_equals_nm"] == with_id:
		verdict = f"ID equals /NM on all {with_id} matched rows"
	elif stats["matched_id_equals_nm"] == 0:
		verdict = f"ID differs from /NM on all {with_id} matched rows"
	else:
		verdict = f"ID equals /NM on {stats['matched_id_equals_nm']} of {with_id} matched rows"
	return {
		"rows": len(rows),
		**{k: stats[k] for k in ("rows_with_id", "id_equals_some_nm", "matched", "matched_with_id")},
		**{k: stats[k] for k in ("matched_id_equals_nm", "ambiguous", "unmatched")},
		"page_index_base": dict(page_base),
		"custom_values_found_in_pdf": {k: {"found": v[0], "filled": v[1]} for k, v in value_hits.items()},
		"verdict": verdict,
		"examples": examples,
	}


def analyze_table(source, columns, rows, conventions, markups, extra=None):
	roles = _roles(columns)
	normalized = {_norm(c): c for c in columns}
	custom = {"exact": [], "normalized": [], "missing": []}
	for column in conventions["columns"]:
		name = column["name"]
		if name in columns:
			custom["exact"].append(name)
		elif _norm(name) in normalized:
			custom["normalized"].append(f"{name} (as {normalized[_norm(name)]!r})")
		else:
			custom["missing"].append(name)
	ids = {(r.get(roles["id"]) or "").strip() for r in rows} if roles["id"] else set()
	parents = [(r.get(roles["parent"]) or "").strip() for r in rows] if roles["parent"] else []
	measurement = roles["measurement"]
	out = {
		"file": source,
		"columns": columns,
		"row_count": len(rows),
		"roles": roles,
		"custom_columns": custom,
		"id_column": roles["id"],
		"parent_column": roles["parent"],
		"rows_with_parent": sum(1 for p in parents if p),
		"parents_that_are_row_ids": sum(1 for p in parents if p and p in ids),
		"subjects": dict(Counter(_collapse(r.get(roles["subject"])) for r in rows).most_common(60))
		if roles["subject"]
		else {},
		"measurement_samples": sorted({_trunc(r.get(measurement), 40) for r in rows if r.get(measurement)})[
			:8
		]
		if measurement
		else [],
		"unit_samples": sorted({_trunc(r.get(roles["unit"]), 40) for r in rows if r.get(roles["unit"])})[:8]
		if roles["unit"]
		else [],
		"preview": [{k: _trunc(v, 60) for k, v in list(r.items())[:40]} for r in rows[:5]],
		"match": match_rows(rows, roles, markups, conventions) if markups else None,
	}
	if extra:
		out.update(extra)
	return out


def analyze_summary_csv(path, conventions, markups):
	name = Path(path).name
	try:
		data = _read_bounded(path, MAX_TEXT_BYTES)
	except UnsafeInput as exc:
		return {"file": name, "status": "refused", "reason": str(exc)}
	parsed = parse_csv_bytes(data)
	extra = {k: parsed[k] for k in ("encoding", "delimiter", "header_row", "errors")}
	return {
		"status": "ok",
		**analyze_table(name, parsed["columns"], parsed["rows"], conventions, markups, extra),
	}


def analyze_summary_xml(path, conventions, markups):
	name = Path(path).name
	try:
		root = parse_xml(_read_bounded(path, MAX_TEXT_BYTES))
		columns, rows = xml_table(root)
	except (UnsafeInput, ET.ParseError) as exc:
		return {"file": name, "status": "refused", "reason": str(exc)}
	extra = {"root": _local(root.tag)}
	return {"status": "ok", **analyze_table(name, columns, rows, conventions, markups, extra)}


# --------------------------------------------------------------------------- conventions


def compile_subjects(conventions):
	"""conventions.json patterns (``IL Run <style>[ @<type>]``) to anchored case-insensitive regexes."""
	compiled = []
	for subject in conventions["subjects"]:
		pattern, regex, i = subject["pattern"], "", 0
		while i < len(pattern):
			char = pattern[i]
			if char == "<":
				end = pattern.index(">", i)
				regex += f"(?P<{re.sub(r'[^A-Za-z0-9_]', '_', pattern[i + 1 : end])}>.+?)"
				i = end + 1
				continue
			regex += {"[": "(?:", "]": ")?"}.get(char, re.escape(char))
			i += 1
		compiled.append((subject, re.compile(f"^{regex}$", re.IGNORECASE)))
	return compiled


def classify_subject(value, compiled, prefix):
	collapsed = _collapse(value)
	for subject, regex in compiled:
		match = regex.match(collapsed)
		if match:
			return {"kind": subject["kind"], "values": {k: v for k, v in match.groupdict().items() if v}}
	if collapsed.lower() == prefix.lower() or collapsed.lower().startswith(prefix.lower() + " "):
		return {"kind": None, "problem": "starts with the prefix but matches no pattern"}
	return {"kind": None, "problem": "no prefix (ignored by the import)"}


def check_subjects(sources, conventions):
	"""sources: {label: [(subject, subtype or None)]}."""
	compiled = compile_subjects(conventions)
	prefix = conventions.get("prefix", "IL")
	allowed = {s["kind"]: s["markups"] for s in conventions["subjects"]}
	out = {}
	for label, entries in sources.items():
		by_kind, bad, ignored, wrong_tool = Counter(), Counter(), Counter(), Counter()
		for subject, subtype in entries:
			if not subject:
				ignored["(no Subject)"] += 1
				continue
			result = classify_subject(subject, compiled, prefix)
			if result["kind"]:
				by_kind[result["kind"]] += 1
				markups = allowed.get(result["kind"], [])
				expected = set()
				for markup in markups:
					expected |= MARKUP_SUBTYPES.get(markup, set())
				known = all(m in MARKUP_SUBTYPES for m in markups)
				if subtype and known and subtype not in expected:
					wrong_tool[f"{_collapse(subject)} on {subtype} (expected {', '.join(markups)})"] += 1
			elif result["problem"].startswith("starts"):
				bad[_collapse(subject)] += 1
			else:
				ignored[_collapse(subject)] += 1
		out[label] = {
			"by_kind": dict(by_kind),
			"non_matching": dict(bad.most_common(50)),
			"ignored": dict(ignored.most_common(30)),
			"wrong_markup_type": dict(wrong_tool.most_common(30)),
		}
	return out


# --------------------------------------------------------------------------- job folder


def classify_file(name):
	lower = name.lower()
	if lower in OUTPUT_NAMES:
		return None
	ext = lower.rsplit(".", 1)[-1] if "." in lower else ""
	if ext == "pdf":
		if lower == "plan.pdf":
			return "plan"
		return "variant" if lower.startswith("plan.") else "pdf"
	if ext in ("btx", "bpx", "bax"):
		return ext
	if ext == "xml":
		if lower.startswith("markups"):
			return "summary_xml"
		return "columns" if lower.startswith("columns") else "xml"
	if ext == "csv":
		return "summary_csv"
	if lower == "truth.ilq.json":
		return "truth"
	if lower == "notes.md":
		return "notes"
	return "other"


def load_conventions(path):
	data = json.loads(_read_bounded(path, MAX_TEXT_BYTES).decode("utf-8"))
	if not isinstance(data.get("subjects"), list) or not isinstance(data.get("columns"), list):
		raise ValueError(f"{path}: not a conventions file (needs subjects and columns)")
	return data


def analyze_job(folder, conventions):
	folder = Path(folder)
	files, skipped = [], []
	entries = sorted(folder.iterdir(), key=lambda p: p.name)
	for entry in entries:
		if entry.is_symlink() or not entry.is_file():
			skipped.append({"name": entry.name, "reason": "symlink or not a regular file"})
			continue
		kind = classify_file(entry.name)
		if kind is None:
			continue
		if len(files) >= MAX_FILES:
			skipped.append({"name": entry.name, "reason": f"more than {MAX_FILES} files"})
			continue
		files.append({"name": entry.name, "size": entry.stat().st_size, "kind": kind})
	result = {
		"tool": "tools.bluebeam_spike.analyze_spike",
		"version": 1,
		"job": folder.name,
		"conventions": {
			"schema": conventions.get("schema"),
			"kit_version": conventions.get("kit_version"),
			"prefix": conventions.get("prefix"),
			"columns": len(conventions["columns"]),
		},
		"files": files,
		"skipped": skipped,
		"containers": [],
		"pdfs": {},
		"nm_diff": {},
		"summaries": [],
	}
	for item in files:
		if item["kind"] in ("btx", "bpx", "bax", "columns", "xml"):
			result["containers"].append(
				{"kind": item["kind"], **analyze_container(folder / item["name"], conventions)}
			)
	for item in files:
		if item["kind"] in ("plan", "variant", "pdf"):
			result["pdfs"][item["name"]] = analyze_pdf(folder / item["name"])
	plan = result["pdfs"].get("plan.pdf")
	plan_markups = plan["markups"] if plan and plan["status"] == "ok" else []
	for item in files:
		if item["kind"] == "variant":
			variant = result["pdfs"][item["name"]]
			label = item["name"][len("plan.") : -len(".pdf")]
			if plan_markups and variant["status"] == "ok":
				result["nm_diff"][label] = nm_diff(plan_markups, variant["markups"])
			else:
				result["nm_diff"][label] = {"verdict": "not compared (plan.pdf or the variant was not read)"}
	for item in files:
		if item["kind"] == "summary_csv":
			result["summaries"].append(analyze_summary_csv(folder / item["name"], conventions, plan_markups))
		elif item["kind"] == "summary_xml":
			result["summaries"].append(analyze_summary_xml(folder / item["name"], conventions, plan_markups))
	sources = {}
	for name, pdf in result["pdfs"].items():
		if pdf["status"] == "ok":
			sources[name] = [(m["Subj"], m["Subtype"]) for m in pdf["markups"]]
	for summary in result["summaries"]:
		if summary.get("status") == "ok" and summary["roles"]["subject"]:
			sources[summary["file"]] = [(s, None) for s, n in summary["subjects"].items() for _ in range(n)]
	for container in result["containers"]:
		subjects = sorted(set(_container_subjects(container)))
		if subjects:
			sources[container["file"]] = [(s, None) for s in subjects]
	result["subjects"] = check_subjects(sources, conventions)
	result["edit_hint"] = _edit_hint(result)
	result["items"] = assess_items(result, folder)
	return result


def _container_payloads(container):
	payloads = list(container.get("payloads") or [])
	payloads += (container.get("xml") or {}).get("payloads") or []
	for member in container.get("members") or []:
		payloads += (member.get("xml") or {}).get("payloads") or []
	nested = []
	for payload in payloads:
		nested += (payload.get("xml") or {}).get("payloads") or []
	return payloads + nested


def _container_subjects(container):
	subjects = []
	for payload in _container_payloads(container):
		subjects += (payload.get("pdf") or {}).get("strings", {}).get("Subj", [])
		subjects += payload.get("mentions", {}).get("subjects", [])
	subjects += (container.get("xml") or {}).get("mentions", {}).get("subjects", [])
	return [s for s in subjects if s]


def _edit_hint(result):
	for container in result["containers"]:
		if container["kind"] != "btx" or ".edited." in container["file"]:
			continue
		subjects = sorted(set(_container_subjects(container)))
		target = next(
			(s for s in subjects if s.lower().startswith("il fixture")), subjects[0] if subjects else None
		)
		if not target:
			continue
		new = target[:-1] + ("9" if target[-1] != "9" else "8")
		inside = any(
			target in ((p.get("pdf") or {}).get("strings", {}).get("Subj", []))
			for p in _container_payloads(container)
		)
		return {
			"file": container["file"],
			"old": target,
			"new": new,
			"inside_payload": inside,
			"command": (
				f"python3 -m tools.bluebeam_spike.analyze_spike --edit-btx <job>/{container['file']} "
				f'--old "{target}" --new "{new}" --out <job>/toolset.edited.btx'
			),
		}
	return None


# --------------------------------------------------------------------------- spike items


def _item(number, status, evidence, next_step=None):
	return {
		"item": number,
		"title": ITEM_TITLES[number],
		"status": status,
		"evidence": evidence,
		"next": next_step,
	}


def assess_items(result, folder):
	items = []
	containers = result["containers"]
	btx = [c for c in containers if c["kind"] == "btx"]
	plan = result["pdfs"].get("plan.pdf")
	plan_ok = bool(plan and plan["status"] == "ok")
	markups = plan["markups"] if plan_ok else []
	summaries = [s for s in result["summaries"] if s.get("status") == "ok"]

	# 1. btx format
	evidence = []
	for container in btx:
		payloads = _container_payloads(container)
		line = f"{container['file']}: {container.get('status')}"
		if container.get("xml"):
			line += (
				f", root <{container['xml']['root']}>, {sum(container['xml']['elements'].values())} elements"
			)
		if payloads:
			kinds = Counter(
				f"{p['encoding']}+{p['compression'] or 'none'} -> {p['looks_like']}" for p in payloads
			)
			wheres = sorted({re.sub(r"\[\d+\]$", "", p["where"]) for p in payloads})
			line += f"; payloads: {dict(kinds)} in {', '.join(wheres[:6])}"
		if container.get("members"):
			line += f"; zip members: {', '.join(str(m.get('name')) for m in container['members'][:10])}"
		if container.get("status") == "unknown":
			line += f"; first bytes {container.get('magic')}"
		if container.get("reason"):
			line += f" ({container['reason']})"
		evidence.append(line)
	edited = [c for c in btx if ".edited." in c["file"]]
	if edited:
		evidence.append(
			f"edited copy present: {', '.join(c['file'] for c in edited)} (load result: see NOTES.md)"
		)
	if not btx:
		items.append(
			_item(
				1, "needs-manual", ["no .btx in the folder"], "Export the Tool Set (SPIKE_STEPS.md part H)."
			)
		)
	else:
		decoded = any(c.get("status") in ("xml", "zip", "compressed", "encoded") for c in btx)
		items.append(
			_item(
				1,
				"partial" if decoded else "needs-manual",
				evidence,
				"Format decoded above. Run the hand-edit test (SPIKE_STEPS.md part J) and write in NOTES.md "
				"whether Revu loads toolset.edited.btx and shows the new Subject."
				if decoded
				else "The .btx was not decoded; look at the magic bytes and preview.",
			)
		)

	# 2. tools keep column values
	evidence = []
	tool_hits = 0
	for container in btx:
		hits = [
			p
			for p in _container_payloads(container)
			if p.get("mentions", {}).get("BSIColumnData") or p.get("mentions", {}).get("columns")
		]
		total = len(_container_payloads(container))
		evidence.append(
			f"{container['file']}: {len(hits)} of {total} payload(s) mention /BSIColumnData or ilL columns"
		)
		names = sorted({c for p in hits for c in p["mentions"]["columns"]})
		if names:
			evidence.append(f"{container['file']}: ilL columns inside tool payloads: {', '.join(names)}")
		tool_hits += len(hits)
	il_markups = [
		m
		for m in markups
		if _collapse(m["Subj"]).lower().startswith(result["conventions"]["prefix"].lower() + " ")
	]
	with_data = [m for m in il_markups if m["nonstandard"]]
	if plan_ok:
		evidence.append(f"plan.pdf: {len(with_data)} of {len(il_markups)} IL markups carry non-standard keys")
	status = (
		"answered" if tool_hits and with_data else "partial" if tool_hits or with_data else "needs-manual"
	)
	items.append(
		_item(
			2,
			status,
			evidence or ["no Tool Set or plan.pdf to inspect"],
			"Confirm in Revu (SPIKE_STEPS.md part G) that a markup placed from the saved tool shows the "
			"column values in the Markups list; write the result in NOTES.md.",
		)
	)

	# 3. where column values live
	evidence = []
	if plan_ok:
		names = plan["summary"].get("extra_key_names") or {}
		if names:
			evidence.append(f"plan.pdf non-standard annotation keys: {names}")
		sample = next((m for m in markups if "/BSIColumnData" in m["nonstandard"]), None)
		sample = sample or next((m for m in markups if m["nonstandard"]), None)
		if sample:
			key = (
				"/BSIColumnData"
				if "/BSIColumnData" in sample["nonstandard"]
				else next(iter(sample["nonstandard"]))
			)
			shape = _shape(sample["nonstandard"][key])
			evidence.append(
				f"example {key} on page {sample['page']} annot[{sample['index']}] ({sample['Subj']}): {shape}"
			)
	value_evidence = False
	for summary in summaries:
		match = summary.get("match") or {}
		hits = {k: v for k, v in (match.get("custom_values_found_in_pdf") or {}).items() if v["filled"]}
		if hits:
			evidence.append(f"{summary['file']} values found in the PDF markup's non-standard keys: {hits}")
			value_evidence = value_evidence or any(v["found"] for v in hits.values())
		found = summary["custom_columns"]["exact"] + summary["custom_columns"]["normalized"]
		evidence.append(
			f"{summary['file']}: {len(found)} of {result['conventions']['columns']} ilL columns present"
		)
	has_pdf_keys = bool(plan_ok and plan["summary"].get("extra_key_names"))
	if value_evidence:
		status = "answered"
	elif has_pdf_keys or summaries:
		status = "partial"
	else:
		status = "needs-manual"
	items.append(
		_item(
			3,
			status,
			evidence or ["plan.pdf missing or has no non-standard keys"],
			"Tick the column-values decision in the report: PDF | Markups Summary CSV/XML | Subject only.",
		)
	)

	# 4. measure and scale
	evidence = []
	if plan_ok:
		summary = plan["summary"]
		evidence.append(
			f"has_viewports={summary['has_viewports']} has_measures={summary['has_measures']} "
			f"measure sources={summary['by_measure_source']} strict_parse={plan['strict_parse']}"
		)
		per_page = defaultdict(list)
		for viewport in plan["viewports"]:
			per_page[viewport["page"]].append(viewport)
			evidence.append(
				f"page {viewport['page']} viewport {viewport['Name']!r}: R={viewport['R']!r} X0={viewport['X0']} "
				f"D0={viewport['D0']} extra={viewport['extra_keys'] + viewport['measure_extra_keys']}"
			)
		multi = [p for p, v in per_page.items() if len({x["R"] for x in v}) > 1]
		if multi:
			evidence.append(f"pages with viewports at different scales: {multi}")
		own = sum(1 for m in markups if m["own_measure"])
		evidence.append(f"markups with their own /Measure: {own} of {len(markups)}")
		curves = [m for m in markups if m["path_entries"]]
		evidence.append(f"markups with /Path (curves): {len(curves)}")
	status = (
		"answered"
		if plan_ok and (plan["summary"]["has_viewports"] or plan["summary"]["has_measures"])
		else "needs-manual"
	)
	items.append(
		_item(
			4,
			status,
			evidence or ["plan.pdf missing or refused"],
			None if status == "answered" else "Calibrate and add viewports (SPIKE_STEPS.md part B).",
		)
	)

	# 5. Count structure
	evidence = []
	fixtures = [m for m in markups if _collapse(m["Subj"]).lower().startswith("il fixture")]
	if fixtures:
		shapes = Counter(f"{m['Subtype']} IT={m['IT']}" for m in fixtures)
		evidence.append(f"plan.pdf fixture markups: {len(fixtures)} {dict(shapes)}")
		evidence.append(
			f"with /IRT: {sum(1 for m in fixtures if m['IRT'])}; distinct /NM: {len({m['NM'] for m in fixtures})}"
		)
		keys = Counter(k for m in fixtures for k in m["nonstandard"])
		if keys:
			evidence.append(f"fixture non-standard keys: {dict(keys)}")
	summary_ids = False
	for summary in summaries:
		evidence.append(
			f"{summary['file']}: ID column={summary['id_column']!r} Parent column={summary['parent_column']!r} "
			f"rows={summary['row_count']} rows with Parent={summary['rows_with_parent']} "
			f"(of which Parent is another row's ID: {summary['parents_that_are_row_ids']})"
		)
		summary_ids = summary_ids or bool(summary["id_column"] and summary["parent_column"])
	status = (
		"answered" if fixtures and summary_ids else "partial" if fixtures or summaries else "needs-manual"
	)
	items.append(
		_item(
			5,
			status,
			evidence or ["no IL Fixture markups and no Markups Summary"],
			None
			if status == "answered"
			else "Place Count fixtures and export the summary with ID and Parent (SPIKE_STEPS.md parts E and H).",
		)
	)

	# 6. Tool Set Scaler
	sizes = Counter(tuple(m["rect_size"]) for m in fixtures if m["rect_size"])
	evidence = [f"fixture markup sizes (width, height in points): {dict(sizes)}"] if sizes else []
	items.append(
		_item(
			6,
			"needs-manual",
			evidence or ["recorded by hand"],
			"Write the Scaler result in NOTES.md (SPIKE_STEPS.md part K).",
		)
	)
	items.append(
		_item(
			7,
			"needs-manual",
			["informational; not in the files"],
			"Write the plan tier and what scripting it includes in NOTES.md.",
		)
	)
	items.append(_item(8, "n/a", ["decided: no Studio integration"], None))
	items.append(
		_item(9, "needs-manual", ["informational; not in the files"], "Write what you found in NOTES.md.")
	)

	# 10. /NM stability
	evidence = [f"{label}: {diff['verdict']}" for label, diff in result["nm_diff"].items()]
	for summary in summaries:
		if summary.get("match"):
			evidence.append(f"{summary['file']} ID vs /NM: {summary['match']['verdict']}")
	missing = [v for v in EXPECTED_VARIANTS if v not in result["nm_diff"]]
	if missing:
		evidence.append(f"variants not in the folder: {', '.join(missing)}")
	status = (
		"answered"
		if result["nm_diff"] and not missing
		else "partial"
		if result["nm_diff"]
		else "needs-manual"
	)
	items.append(
		_item(
			10,
			status,
			evidence or ["no plan.<variant>.pdf files"],
			"Save the missing variants (SPIKE_STEPS.md part I)." if missing else None,
		)
	)
	notes = folder / "NOTES.md"
	if notes.is_file() and not notes.is_symlink():
		for item in items:
			if item["status"] == "needs-manual":
				item["evidence"].append("NOTES.md present: copy the manual answer from it")
	return items


def _shape(node, depth=0):
	"""A one-line type outline of a dump node."""
	if not isinstance(node, dict) or depth > 3:
		return "..."
	kind = node.get("t")
	if kind == "dict":
		inner = ", ".join(f"{k}: {_shape(v, depth + 1)}" for k, v in list(node["keys"].items())[:8])
		return "{" + inner + ("" if node["n"] <= 8 else ", ...") + "}"
	if kind == "array":
		items = node.get("items") or []
		inner = ", ".join(_shape(v, depth + 1) for v in items[:6])
		return f"[{node['n']}: {inner}{', ...' if node['n'] > 6 else ''}]"
	if kind in ("string", "bytes"):
		value = node.get("v") or node.get("utf8") or node.get("hex") or ""
		label = f"{kind} {_trunc(value, 40)!r}"
		if node.get("payload"):
			label += f" ({node['payload']['encoding']}+{node['payload']['compression']})"
		return label
	if kind == "stream":
		return f"stream({node.get('decoded_length')} bytes, {node.get('looks_like')})"
	return f"{kind} {node.get('v', '')}".strip()


# --------------------------------------------------------------------------- Markdown


def _cell(value):
	text = "" if value is None else str(value)
	return _trunc(text.replace("|", "\\|").replace("\n", " "), 80)


def _table(headers, rows):
	lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
	lines += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
	return lines


def render_markdown(result):
	lines = [
		f"# Bluebeam spike analysis: `{result['job']}`",
		"",
		"Generated by `python3 -m tools.bluebeam_spike.analyze_spike`. Paste each item into the matching",
		"section of `docs/BLUEBEAM_SPIKE_REPORT.md`. Evidence is quoted from the files; nothing here is a",
		"decision.",
		"",
		f"Conventions: `{result['conventions']['schema']}` kit {result['conventions']['kit_version']}, "
		f"prefix `{result['conventions']['prefix']}`, {result['conventions']['columns']} columns.",
		"",
		"## Files",
		"",
		*_table(["File", "Kind", "Bytes"], [(f["name"], f["kind"], f["size"]) for f in result["files"]]),
		"",
	]
	if result["skipped"]:
		lines += ["Skipped: " + ", ".join(f"{s['name']} ({s['reason']})" for s in result["skipped"]), ""]
	lines += ["## Status by spike item", ""]
	lines += _table(
		["Item", "Question", "Status"], [(i["item"], i["title"], i["status"]) for i in result["items"]]
	)
	lines.append("")
	for item in result["items"]:
		lines += [f"## Item {item['item']}. {item['title']}", "", f"**Status:** {item['status']}", ""]
		lines += [f"- {_trunc(e, 600)}" for e in item["evidence"]]
		if item["next"]:
			lines += ["", f"Next: {item['next']}"]
		lines.append("")
		lines += _item_details(item["item"], result)
	lines += ["## Subjects against conventions.json", ""]
	for label, check in result["subjects"].items():
		lines.append(f"- `{label}`: by kind {check['by_kind']}")
		if check["non_matching"]:
			lines.append(f"  - non-matching (prefix but no pattern): {check['non_matching']}")
		if check["wrong_markup_type"]:
			lines.append(f"  - wrong markup type: {check['wrong_markup_type']}")
		if check["ignored"]:
			lines.append(f"  - ignored (no prefix): {check['ignored']}")
	lines.append("")
	return "\n".join(lines)


def _item_details(number, result):
	lines = []
	if number == 1:
		for container in result["containers"]:
			lines += [f"### `{container['file']}` ({container['kind']}, {container.get('status')})", ""]
			xml = container.get("xml")
			if xml:
				lines += [
					"Elements:",
					"",
					"```",
					*[f"{n:>6}  {p}" for p, n in list(xml["elements"].items())[:40]],
					"```",
					"",
				]
				if xml["attributes"]:
					lines += ["Attributes (first value):", "", "```"]
					lines += [f"{p}: {a}" for p, a in list(xml["attributes"].items())[:20]]
					lines += ["```", ""]
				if xml["columns"]["found"]:
					lines += [f"ilL columns named in it: {', '.join(xml['columns']['found'])}", ""]
			for payload in _container_payloads(container)[:6]:
				lines += [
					f"Payload at `{payload['where']}`: {payload['encoding']} + {payload['compression']}, "
					f"{payload['raw_bytes']} -> {payload['decoded_bytes']} bytes, looks like {payload['looks_like']}",
					"",
				]
				if payload.get("pdf"):
					lines += [f"PDF keys: {dict(list(payload['pdf']['names'].items())[:30])}", ""]
					if payload["pdf"]["strings"]:
						lines += [f"Strings: {payload['pdf']['strings']}", ""]
				lines += ["```", _trunc(payload["preview"], 1200).replace("```", "'''"), "```", ""]
			if container.get("preview"):
				lines += ["```", _trunc(container["preview"], 800).replace("```", "'''"), "```", ""]
		hint = result.get("edit_hint")
		if hint:
			lines += [
				"Hand-edit test command (writes a copy; the original is not changed):",
				"",
				"```",
				hint["command"],
				"```",
				"",
			]
	elif number == 3:
		plan = result["pdfs"].get("plan.pdf")
		if plan and plan["status"] == "ok":
			lines += ["### plan.pdf markups", ""]
			rows = [
				(
					m["page"],
					m["index"],
					m["Subj"],
					m["NM"],
					f"{m['Subtype']} {m['IT'] or ''}",
					m["vertices"],
					m["computed_length"],
					m["computed_unit"],
					m["contents_length_in"],
					m["measure_source"],
					", ".join(m["nonstandard"]),
				)
				for m in plan["markups"][:200]
			]
			lines += _table(
				[
					"Page",
					"#",
					"Subject",
					"NM",
					"Subtype / IT",
					"Vertices",
					"Length",
					"Unit",
					"Stored in",
					"Measure",
					"Non-standard keys",
				],
				rows,
			)
			lines.append("")
			shown = 0
			for markup in plan["markups"]:
				if markup["nonstandard"] and shown < 3:
					shown += 1
					dumped = json.dumps(markup["nonstandard"], ensure_ascii=False)
					lines += [
						f"Non-standard keys of page {markup['page']} annot[{markup['index']}] ({markup['Subj']}):",
						"",
					]
					lines += [f"- `{k}`: {_shape(v)}" for k, v in markup["nonstandard"].items()]
					lines += ["", "```json", _trunc(dumped, 2500).replace("```", "'''"), "```", ""]
		for summary in result["summaries"]:
			if summary.get("status") != "ok":
				lines += [f"`{summary['file']}`: {summary.get('reason')}", ""]
				continue
			custom = summary["custom_columns"]
			lines += [
				f"### `{summary['file']}`",
				"",
				f"- {summary['row_count']} rows; columns: {', '.join(summary['columns'])}",
				f"- ilL columns exact: {custom['exact']}",
				f"- ilL columns by normalized name: {custom['normalized']}",
				f"- ilL columns missing: {custom['missing']}",
				f"- measurement samples: {summary['measurement_samples']}; units: {summary['unit_samples']}",
				"",
			]
	elif number == 10:
		for label, diff in result["nm_diff"].items():
			if "same" not in diff:
				lines += [f"- `{label}`: {diff['verdict']}"]
				continue
			lines += [
				f"### plan.{label}.pdf",
				"",
				*_table(
					["Same", "Same NM, edited", "New NM (changed)", "Added", "Removed", "Duplicates"],
					[
						(
							diff["same"],
							len(diff["edited"]),
							len(diff["changed"]),
							len(diff["added"]),
							len(diff["removed"]),
							len(diff["duplicates_in_variant"]),
						)
					],
				),
				"",
			]
			for key in ("edited", "changed", "added", "removed"):
				if diff[key]:
					lines.append(f"- {key}: {json.dumps(diff[key][:10], ensure_ascii=False)}")
			lines.append("")
		for summary in result["summaries"]:
			match = summary.get("match")
			if match:
				lines += [
					f"`{summary['file']}` rows to PDF: {json.dumps({k: v for k, v in match.items() if k != 'examples'}, ensure_ascii=False)}",
					"",
				]
	return lines


# --------------------------------------------------------------------------- --edit-btx


def _replace_bytes(data, old, new):
	total = 0
	forms = [
		(old.encode("utf-8"), new.encode("utf-8")),
		(old.encode("utf-16-be"), new.encode("utf-16-be")),
		(old.encode("utf-16-le"), new.encode("utf-16-le")),
	]
	for encoder in ("utf-8", "utf-16-be"):
		old_hex, new_hex = old.encode(encoder).hex(), new.encode(encoder).hex()
		forms += [(old_hex.upper().encode(), new_hex.upper().encode()), (old_hex.encode(), new_hex.encode())]
	for before, after in forms:
		count = data.count(before)
		if count:
			data = data.replace(before, after)
			total += count
	return data, total


def _encode_payload(data, payload):
	method = payload["compression"]
	if method == "zlib":
		data = zlib.compress(data, 9)
	elif method == "gzip":
		data = gzip.compress(data, mtime=0)
	elif method == "deflate":
		compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
		data = compressor.compress(data) + compressor.flush()
	if payload["encoding"] == "hex":
		return data.hex().upper() if payload["upper"] else data.hex()
	return base64.b64encode(data).decode("ascii")


def edit_btx(source, old, new, out):
	"""Write a copy of a Tool Set with ``old`` replaced by ``new`` in text and inside payloads."""
	source, out = Path(source), Path(out)
	if source.resolve() == out.resolve():
		raise UnsafeInput("--out must differ from the source file")
	if not old or not new:
		raise ValueError("--old and --new must not be empty")
	data = _read_bounded(source, MAX_TEXT_BYTES)
	text, encoding = decode_text(data)
	if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.IGNORECASE):
		raise UnsafeInput("XML with a DOCTYPE or ENTITY declaration is refused")
	parse_xml(data)
	counts = Counter()

	def replace(match):
		payload = decode_payload(match.group(2))
		if not payload or payload["truncated"]:
			return match.group(0)
		changed, n = _replace_bytes(payload["data"], old, new)
		if not n:
			return match.group(0)
		counts["inside payloads"] += n
		counts["payloads re-encoded"] += 1
		lead = re.match(r"\s*", match.group(2)).group(0)
		trail = match.group(2)[len(match.group(2).rstrip()) :]
		return match.group(1) + lead + _encode_payload(changed, payload) + trail + match.group(3)

	text = _ELEMENT_TEXT.sub(replace, text)
	for before, after in ((old, new), (_xml_escape(old), _xml_escape(new))):
		if before in text:
			counts["in plain text"] += text.count(before)
			text = text.replace(before, after)
	output_encoding = {"utf-8-sig": "utf-8-sig", "utf-16": "utf-16", "cp1252": "cp1252"}.get(
		encoding, encoding
	)
	out.write_bytes(text.encode(output_encoding))
	return dict(counts)


def _xml_escape(value):
	return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# --------------------------------------------------------------------------- CLI


def _print_summary(result, out_dir, stream):
	print(f"Bluebeam spike analysis: {result['job']}", file=stream)
	print(f"files: {', '.join(f['name'] for f in result['files']) or '(none)'}", file=stream)
	for name, pdf in result["pdfs"].items():
		if pdf["status"] != "ok":
			print(f"  {name}: refused ({pdf['reason']})", file=stream)
			continue
		print(
			f"  {name}: {pdf['pages']} page(s), {len(pdf['markups'])} markup(s), strict_parse={pdf['strict_parse']}, "
			f"non-standard keys={pdf['summary']['extra_key_names']}",
			file=stream,
		)
	for check_label, check in result["subjects"].items():
		if check["non_matching"]:
			print(
				f"  Subjects in {check_label} not matching conventions: {check['non_matching']}", file=stream
			)
	print("", file=stream)
	for item in result["items"]:
		print(f"[{item['status']:>12}] {item['item']:>2}. {item['title']}", file=stream)
		for evidence in item["evidence"][:6]:
			print(f"               - {_trunc(evidence, 220)}", file=stream)
		if item["next"]:
			print(f"               next: {item['next']}", file=stream)
	hint = result.get("edit_hint")
	if hint:
		print("", file=stream)
		print("Item 1 hand-edit test: make an edited copy of the Tool Set with", file=stream)
		print(f"  {hint['command']}", file=stream)
	print("", file=stream)
	print(f"wrote {out_dir / 'analysis.json'} and {out_dir / 'analysis.md'}", file=stream)


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
	parser.add_argument("job", nargs="?", help="job folder with plan.pdf, markups.csv, toolset.btx, ...")
	parser.add_argument(
		"--out-dir", help="write analysis.json and analysis.md here (default: the job folder)"
	)
	parser.add_argument(
		"--conventions", default=str(DEFAULT_CONVENTIONS), help="conventions.json to check against"
	)
	parser.add_argument(
		"--edit-btx", help="Tool Set to copy with one Subject changed (item 1 hand-edit test)"
	)
	parser.add_argument("--old", help="text to replace (with --edit-btx)")
	parser.add_argument("--new", help="replacement (with --edit-btx); keep the same length if you can")
	parser.add_argument("--out", help="edited copy to write (with --edit-btx)")
	args = parser.parse_args(argv)
	if args.edit_btx:
		if not (args.old and args.new and args.out):
			parser.error("--edit-btx needs --old, --new and --out")
		try:
			counts = edit_btx(args.edit_btx, args.old, args.new, args.out)
		except (UnsafeInput, ValueError, ET.ParseError, OSError) as exc:
			print(f"refused: {exc}", file=sys.stderr)
			return 2
		if not counts:
			print(f"{args.old!r} was not found; nothing written to {args.out} would differ", file=sys.stderr)
			return 1
		print(f"wrote {args.out}: replaced {counts}")
		return 0
	if not args.job:
		parser.error("give a job folder (or --edit-btx)")
	folder = Path(args.job)
	if not folder.is_dir():
		print(f"error: {folder} is not a folder", file=sys.stderr)
		return 1
	try:
		conventions = load_conventions(args.conventions)
	except (OSError, ValueError, UnsafeInput) as exc:
		print(f"error: conventions: {exc}", file=sys.stderr)
		return 1
	result = analyze_job(folder, conventions)
	out_dir = Path(args.out_dir) if args.out_dir else folder
	out_dir.mkdir(parents=True, exist_ok=True)
	(out_dir / "analysis.json").write_text(
		json.dumps(result, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
	)
	(out_dir / "analysis.md").write_text(render_markdown(result), encoding="utf-8")
	_print_summary(result, out_dir, sys.stdout)
	return 0


if __name__ == "__main__":
	sys.exit(main())
