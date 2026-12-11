"""Bluebeam Revu marked-up PDFs become an ``ilq/2`` package (Bluebeam WP5, WP6 and the WP8 positions).

The dealer marks a plan up in Revu with the ilLumenate kit and uploads the PDF; the drawing import
(``portal/drawing_import.py``) then plans every run exactly as for an AutoCAD package. The reader only
uses the standard PDF data Revu writes, parsed by :mod:`..system_design.pdf_markups` (strict pypdf, no
rendering, nothing executed; encrypted files, document actions, more than 500 pages or 200 MB are
refused, and the import keeps the 20 MiB upload cap): /Subj (Subject), /NM (name), /Contents,
/Vertices, /L and /Path, /Measure and the page /VP viewports, /Rect and /OC.

Subjects (``tools/bluebeam/conventions.json``, matched case-insensitively after collapsing spaces; a
Type or tag follows `` @``):

- ``IL Run <style>[ @<type>]`` on a Polylength or Length (/PolyLine, /Line): a run of one segment whose
  ``path_length_in`` is the length computed from the governing measure (ISO 32000-1 §12.9), with
  ``min_arc_radius_in`` when its /Path has curves. The feed end is its first vertex (``feed.method``
  ``end``). ``<style>`` is a drawing style's CAD code from the user's catalog (the preset's family,
  template, selections, segments and kit tape, as ``dxf_ingest`` takes them from a preset), else a
  tape, neon, linear or kit template code (no options chosen: the preview asks for them; a kit needs a
  preset for its tape). The Type is ``@<type>``, else ``options.types[<style>]``, else ``D1``, ``D2``...
  per style (never a fixture type's code), as ``dxf_ingest`` numbers layers.
- ``IL Room <name>`` on an Area or Rectangle (/Polygon, /Square): a room (id ``Z-<name>`` by
  ``ilq_schema.clean_id``, env ``dry-concealed``). Polygons of one name share the room.
- ``IL Fixture <type>`` on any markup: a placed fixture of a fixture type in the user's library
  (``library_types`` of the catalog), ``at`` the centre of its /Rect in drawing inches. A type the
  library does not have is never invented: its fixtures are left out with a warning, as ``dxf_ingest``
  does for ``ILM-FIX-<code>`` layers.
- ``IL Cabinet[ @<tag>]`` (Rectangle, Area), ``IL PSU <item>[ @<tag>]`` and ``IL Control <item>[ @<tag>]``
  (Count, any markup): cabinets, PSU locations (cabinet by containment) and controls.
- ``IL Wire <class>`` (Polylength): a wire path whose ends attach to the PSU, control, cabinet or run
  nearest each end of the line within :data:`SNAP_PAPER_IN` paper inches or :data:`SNAP_DRAWING_IN`
  drawing inches (through the wire's measure), whichever is larger. The tolerance is in sheet units so
  a symbol clicked on its edge still connects; anything farther is reported, never guessed. The nearest
  wins; on a tie (a PSU inside its cabinet) the PSU, then the control, the cabinet and the run.
- ``IL Feed`` (Count): its handle is added to ``feed.point_handles`` of the nearest run within the same
  tolerance (the schema's feed point; ``start_feed`` is a feed direction, not a point).
- ``IL Jumper`` (Length): a jumper whose two ends are within that tolerance of the END of run A and the
  START of run B (same style and Type) joins B to A: A's last segment gets ``end_type`` ``JUMPER`` and
  ``jumper_length_in`` (the jumper's measured length, when a scale applies), B's segments follow (the
  toolkit's ``il-package-segments``), and B's markup name maps to A in ``markup_map``. Jumpers chain
  (A to B to C); a run end with two jumpers, other styles, or an end near no run is ``BB_BAD_MARKUP``.
- Markups whose Subject does not start with ``IL`` are counted per page and Subject and ignored.

Rooms, cabinets and runs are found by point in polygon on the same page (a run's anchor is its first
vertex, a point markup's the centre of its /Rect); where polygons nest, the smallest one wins.

Custom columns (``conventions.json`` ``columns``) come from two places, merged per markup; the Markups
Summary wins over the PDF where both have a value:

- the PDF: :func:`column_values` decodes Revu's private annotation data. Where Revu keeps it is not
  documented (a third party names ``/BSIColumnData``), so every non-standard key is inspected
  (``pdf_markups.private_data``: indirect objects followed, strings and Flate streams decoded, bounded)
  and name/value pairs are taken from dictionaries keyed by column name, ``[name, value]`` pairs,
  alternating name/value arrays, dictionaries with Name/Value-like keys, and text holding XML, JSON or
  ``name=value`` lines (hex, base64 and zlib unwrapped). Only names that are columns count (case,
  spaces and punctuation ignored); Number columns are coerced. Nothing is executed; anything unexpected
  gives ``{}``, and ``BB_COLUMNS_UNREAD`` (info, once per file) counts IL markups that had private keys
  but gave no column, so the spike can tell whether the decoder found Revu's data;
- the Markups Summary (CSV or XML) exported from Revu and uploaded with the PDF (:func:`read_summary`):
  columns are found by header (Subject, Page Label / Page Index / Page, Length / Count / Area /
  Measurement, ID / Parent, Comments / Contents, the ilL columns). A row is joined to a markup by its ID
  (= ``/NM``), else by page, Subject and a measurement within 1 % (else by page and Subject when only
  one markup is left), else it is unmatched (``BB_SUMMARY_UNMATCHED``, a count). A grouped Count row
  with a Parent is a child (it inherits the parent's blank columns); a parent row that is no markup is
  skipped.

What the Subject fixes wins over a column: its kind (``ilL Kind``), a run's style (``ilL Style``) and
``@type`` (``ilL Type``), a fixture's type, a PSU's or control's item (``ilL Item``) and an ``@tag``
(``ilL Label``). A column that disagrees is ``BB_COLUMN_CONFLICT`` (warning); where the Subject leaves
the value out, the column gives it. The other columns map as ``maps_to`` says: ``ilL Feed`` (End,
Double-end, Center, Multi-feed) to ``feed.method``; ``ilL Lead (in)`` to the first segment's
``lead_length_in``; ``ilL Env`` and ``ilL Level`` to the room; ``ilL Label/Mount/Aim/Circuit/Zone/Note``
to a fixture's placement fields (``ilL Label`` is a PSU's, control's or cabinet's tag without ``@tag``);
``ilL PSU`` on a run to ``psus[].runs`` of the PSU with that tag (``BB_UNKNOWN_PSU`` otherwise);
``ilL Cabinet`` to ``runs[].cabinet`` and, on a PSU or control, over the cabinet it sits in
(``BB_UNKNOWN_CABINET`` otherwise); ``ilL Group`` to ``groups[]`` (one group per name, id ``G-<name>``,
Type, room, sheet and location from its first run, power: supplies included, grouped); ``ilL Copies``
to ``runs[].copies`` (a stacked run outside any group gets a group ``G-<run id>`` of its own, as the
toolkit's ``il-group-stacked-runs`` does after ILSTACK); ``ilL Zone`` on runs to ``zones[]`` (method
``none``); ``ilL Rating`` to the cabinet's ``location_rating``; ``ilL Catalog`` (``<hash8> kit
<version>``, read leniently) to ``BB_KIT_OUTDATED``. A value outside a column's choices or not a number
is ``BB_COLUMN_INVALID`` (warning, ignored). A group over 12 members or 13 copies is ``BB_BAD_MARKUP``.

Identity: ``/NM`` (the markup name Revu keeps) gives each markup a stable handle (the first 16 hex
digits of its SHA-256) and, through ``options.markup_map`` (``{NM: id}`` stored by the previous import),
the same run, fixture, room, PSU, cabinet, control or wire id on every upload, so an unchanged PDF
imports as unchanged. A markup without a name (or a duplicate one) gets ``identity`` ``proposed``.

Reader issues (``report["issues"]``, ``{code, severity, ref, text, page, subject, kept, held}``):
``BB_NO_SCALE`` (error: a run or fixture where no measure applies; a wire without one is left out with a
warning), ``BB_LENGTH_MISMATCH`` (warning: computed length and the length Revu wrote in /Contents differ
by more than :data:`LENGTH_MISMATCH_PCT` %), ``BB_UNKNOWN_STYLE`` (error), ``BB_BAD_MARKUP`` (error: an
IL markup that cannot be read, such as a run drawn as an Area, a run without a style or a jumper that
joins nothing), ``BB_UNKNOWN_TYPE`` (warning: fixture type not in the library), ``BB_UNCONNECTED``
(warning: a wire end or feed with nothing near it), ``BB_DUPLICATE_TAG`` (warning), ``BB_NOT_SUPPORTED``
(warning: unknown IL kinds), ``BB_KIT_OUTDATED`` (warning: ``options.kit`` or the ``ilL Catalog``
column says an older kit or catalog), ``BB_COLUMN_CONFLICT``, ``BB_COLUMN_INVALID``,
``BB_UNKNOWN_PSU``, ``BB_UNKNOWN_CABINET``, ``BB_SUMMARY_UNMATCHED`` (warnings), ``BB_COLUMNS_UNREAD``,
``BB_SUMMARY_READ`` and ``BB_IGNORED_MARKUPS`` (info). The package's ``check`` counts the reader's
errors and warnings; the import turns each error into an error row.

Scale: a page with a measure is ``declared`` (Revu's calibration cannot be told apart from a typed
scale in the PDF), else ``unverified``; ``drawing.scale_verified`` is false.
"""

import base64
import binascii
import codecs
import copy
import csv
import hashlib
import io
import itertools
import json
import math
import re
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path

from illumenate_lighting.illumenate_lighting.system_design import pdf_markups
from illumenate_lighting.illumenate_lighting.system_design.ilq_schema import (
	CAD_ID,
	MAX_GROUP_MEMBERS,
	clean_id,
	unique_id,
	validate_package,
)

try:
	from frappe import _
except ImportError:  # the pure tests and tools run without Frappe

	def _(text):
		return text


CONVENTIONS_PATH = Path(__file__).resolve().parents[3] / "tools/bluebeam/conventions.json"
SOURCE_PLATFORM = "Revu"
TOOLKIT_PLATFORM = "Bluebeam Revu"
# The portal's upload cap (``file_validation.MAX_FILE_BYTES``); the parser itself allows 200 MB.
MAX_PDF_BYTES = 20 * 1024 * 1024
LENGTH_MISMATCH_PCT = 1.0
# Wire ends and feeds attach within the larger of these (see the module docstring).
SNAP_PAPER_IN = 0.25
SNAP_DRAWING_IN = 6.0
POINTS_PER_INCH = 72.0
ROOM_ENV = "dry-concealed"
RATINGS = ("Dry", "Damp", "Wet")
WIRE_CLASSES = ("lv", "line", "data")
FEED_METHODS = {"end": "end", "double-end": "double-end", "center": "center", "multi-feed": "multi-feed"}
ILQ_FAMILIES = ("LED Tape", "COB Tape", "LED Neon", "Linear Fixture", "Extrusion Kit")
TAPE_FAMILIES = ("LED Tape", "COB Tape", "LED Neon")
KIT = "Extrusion Kit"
FIXTURE_CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,19}$")
# Revu tool -> the PDF annotation subtypes it writes. ``Count`` markups are read from any subtype.
TOOL_SUBTYPES = {
	"Polylength": ("/PolyLine",),
	"Length": ("/Line",),
	"Area": ("/Polygon",),
	"Rectangle": ("/Square",),
}
# Also accepted: a rectangle is a four-corner room, and a straight wire may be a Length.
EXTRA_SUBTYPES = {"room": ("/Square",), "wire": ("/Line",)}
TOOL_NAMES = {"/PolyLine": "Polylength", "/Line": "Length", "/Polygon": "Area", "/Square": "Rectangle"}
# Placement keys a fixture takes from columns, and their ilq length limits.
PLACEMENT_COLUMNS = {
	"label": ("ilL Label", 60),
	"mount": ("ilL Mount", 60),
	"aim": ("ilL Aim", 60),
	"circuit": ("ilL Circuit", 60),
	"zone": ("ilL Zone", 60),
	"note": ("ilL Note", 250),
}
LIBRARY_TEXT_FIELDS = (
	"fixture_model_number",
	"trim_info",
	"housing_model_number",
	"driver_model_number",
	"lamp_info",
	"other_finish",
	"dimming_protocol",
	"input_voltage",
	"voltage_class",
	"third_party_drive",
	"third_party_dimming",
)
FLATTEN_STEPS = 16


class BluebeamError(ValueError):
	"""The PDF cannot become a package at all (refused, unreadable, or without ilLumenate markups)."""


@cache
def conventions():
	"""The frozen markup contract (``tools/bluebeam/conventions.json``)."""
	return json.loads(CONVENTIONS_PATH.read_text(encoding="utf-8"))


def kit_version():
	return str(conventions()["kit_version"])


# --- Custom columns from the PDF ------------------------------------------------------------------

# The decoder's bounds: decoded text per value, nested JSON/XML/blobs, objects visited, XML elements.
COLUMN_TEXT_LIMIT = 1000
MAX_DECODE_TEXT = 1024 * 1024
MAX_DECODE_DEPTH = 12
MAX_DECODE_NODES = 20000
MAX_XML_ELEMENTS = 20000
# Keys that name a column, and keys that hold its value, in dictionaries and XML (compared as keys).
NAME_KEYS = (
	"name",
	"key",
	"column",
	"columnname",
	"header",
	"title",
	"label",
	"field",
	"fieldname",
	"n",
	"k",
)
VALUE_KEYS = ("value", "val", "v", "text", "data", "content", "contents", "columnvalue")
_ENCODED = re.compile(r"_x([0-9A-Fa-f]{4})_")
_PDF_ESCAPE = re.compile(r"#([0-9A-Fa-f]{2})")
_NUMBER = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?|[-+]?\.\d+)\s*(?:\"|in\.?|inches|ft|')?\s*$", re.IGNORECASE)
_HEX_BLOB = re.compile(r"^[0-9A-Fa-f\s]+$")
_B64_BLOB = re.compile(r"^[A-Za-z0-9+/\s]+={0,2}\s*$")


def column_key(name):
	"""A column name compared without case, spaces or punctuation (``ilL Lead (in)``, ``ILL_LEAD_IN``,
	``/ilL#20Lead#20(in)`` and the XML ``ilL_x0020_Lead...`` forms are one key)."""
	text = _ENCODED.sub(lambda m: chr(int(m.group(1), 16)), str(name or ""))
	text = _PDF_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), text)
	return re.sub(r"[^0-9a-z]", "", text.casefold())


@cache
def _column_index():
	return {column_key(column["name"]): column for column in conventions()["columns"]}


def known_column(name):
	"""The conventions column ``name`` stands for, or None."""
	if not isinstance(name, str) or len(name) > 120:
		return None
	return _column_index().get(column_key(name))


def coerce_column(column, value):
	"""A column's value as the reader uses it: collapsed text, a float for Number columns when the text
	is a number (else the text, which the reader reports), None when empty or not a scalar."""
	if value is None or isinstance(value, (bool, dict, list, tuple)):
		return None
	if isinstance(value, (int, float)):
		if not math.isfinite(float(value)):
			return None
		return float(value) if column.get("type") == "Number" else str(value)
	text = " ".join(str(value).split())[:COLUMN_TEXT_LIMIT]
	if not text:
		return None
	if column.get("type") == "Number":
		match = _NUMBER.match(text.replace(",", ""))
		if match:
			return float(match.group(1))
	return text


def private_keys(annotation):
	"""The non-standard keys of a parsed annotation (``private``, else the clipped ``extra_keys``)."""
	private = annotation.get("private")
	if isinstance(private, dict) and private:
		return private
	extra = annotation.get("extra_keys")
	return extra if isinstance(extra, dict) else {}


def column_values(annotation):
	"""Revu custom column values of one parsed annotation, ``{column name: value}`` (see the module
	docstring). Every non-standard key is inspected; only conventions columns are kept. Any error or
	unexpected shape gives ``{}``: every caller then falls back to what the Subject says."""
	try:
		decoder = _ColumnDecoder()
		for key, value in private_keys(annotation).items():
			if decoder.add(key, value):
				continue
			decoder.node(value, 0)
		return dict(sorted(decoder.found.items()))
	except Exception:
		return {}


class _ColumnDecoder:
	"""A bounded walk over JSON-safe private data collecting ``{column: value}`` (the first value wins)."""

	def __init__(self):
		self.found = {}
		self.budget = MAX_DECODE_NODES

	def add(self, name, value):
		column = known_column(name)
		if column is None:
			return False
		value = coerce_column(column, value)
		if value is None:
			return False
		self.found.setdefault(column["name"], value)
		return True

	def node(self, value, depth):
		self.budget -= 1
		if self.budget < 0 or depth > MAX_DECODE_DEPTH:
			return
		if isinstance(value, dict):
			self.mapping(value, depth)
		elif isinstance(value, list):
			self.sequence(value, depth)
		elif isinstance(value, str):
			self.text(value, depth)

	@staticmethod
	def scalar(value):
		return value is not None and not isinstance(value, (bool, dict, list))

	def mapping(self, value, depth):
		if set(value) == {"hex"} and isinstance(value["hex"], str):
			try:
				self.raw(bytes.fromhex(value["hex"]), depth)
			except ValueError:
				pass
			return
		keys = {column_key(key): item for key, item in value.items() if isinstance(key, str)}
		name = next((keys[k] for k in NAME_KEYS if isinstance(keys.get(k), str)), None)
		found = next((keys[k] for k in VALUE_KEYS if k in keys and self.scalar(keys[k])), None)
		if name is not None and found is not None:
			self.add(name, found)
		for key, item in value.items():
			if self.scalar(item) and self.add(key, item):
				continue
			self.node(item, depth + 1)

	def sequence(self, value, depth):
		items = value[:5000]
		pairs = [
			item for item in items if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str)
		]
		if pairs and len(pairs) == len(items):
			for name, item in pairs:
				if not (self.scalar(item) and self.add(name, item)):
					self.node(item, depth + 1)
			return
		if len(items) >= 2 and len(items) % 2 == 0:
			names = items[0::2]
			if all(isinstance(name, str) for name in names) and any(known_column(name) for name in names):
				for name, item in zip(names, items[1::2], strict=True):
					if not (self.scalar(item) and self.add(name, item)):
						self.node(item, depth + 1)
				return
		for item in items:
			self.node(item, depth + 1)

	def raw(self, data, depth):
		text = pdf_markups.bytes_text(data[:MAX_DECODE_TEXT], MAX_DECODE_TEXT)
		if isinstance(text, str):
			self.text(text, depth + 1)

	def text(self, value, depth):
		text = value.strip()[:MAX_DECODE_TEXT].lstrip("﻿")
		if not text:
			return
		if text.startswith("<"):
			self.xml(text, depth)
			return
		if text[0] in "{[":
			try:
				parsed = json.loads(text)
			except ValueError:
				parsed = None
			if parsed is not None:
				self.node(parsed, depth + 1)
				return
		blob = self.blob(text)
		if blob is not None:
			self.raw(blob, depth)
			return
		self.lines(text)

	@staticmethod
	def blob(text):
		"""Hex or base64 that unwraps to text or zlib (at least 16 characters), else None."""
		compact = re.sub(r"\s+", "", text)
		if len(compact) < 16:
			return None
		candidates = []
		if _HEX_BLOB.match(text) and len(compact) % 2 == 0:
			candidates.append(bytes.fromhex(compact))
		if _B64_BLOB.match(text) and len(compact) % 4 == 0:
			try:
				candidates.append(base64.b64decode(compact, validate=True))
			except (ValueError, binascii.Error):
				pass
		for data in candidates:
			if isinstance(pdf_markups.bytes_text(data, MAX_DECODE_TEXT), str):
				return data
		return None

	def lines(self, text):
		for line in text.splitlines()[:5000]:
			match = re.match(r"^\s*([^=:\t]{1,120}?)\s*(?:=|:|\t)\s*(.*?)\s*$", line)
			if match:
				self.add(match.group(1), match.group(2).strip().strip('"'))

	def xml(self, text, depth):
		try:
			root = parse_xml_text(text)
		except (ValueError, ET.ParseError):
			return
		count = 0
		for element in root.iter():
			count += 1
			if count > MAX_XML_ELEMENTS:
				break
			tag = _local_tag(element.tag)
			body = (element.text or "").strip()
			attributes = {column_key(key): value for key, value in element.attrib.items()}
			name = next((attributes[k] for k in NAME_KEYS if attributes.get(k)), None)
			if name is not None:
				found = next((attributes[k] for k in VALUE_KEYS if k in attributes), None)
				if found is None and not len(element):
					found = body
				self.add(name, found)
			for key, value in element.attrib.items():
				self.add(_local_tag(key), value)
			if not len(element) and body:
				self.add(tag, body)
			children = {column_key(_local_tag(child.tag)): (child.text or "").strip() for child in element}
			child_name = next((children[k] for k in NAME_KEYS if children.get(k)), None)
			child_value = next((children[k] for k in VALUE_KEYS if k in children), None)
			if child_name is not None and child_value is not None:
				self.add(child_name, child_value)


def _local_tag(tag):
	return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else str(tag)


def parse_xml_text(text):
	"""Parse untrusted XML text: a DOCTYPE or ENTITY declaration is refused (no entity expansion), the
	declaration's encoding is ignored (the text is already decoded). Raises ValueError or ParseError."""
	if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.IGNORECASE):
		raise ValueError("XML with a DOCTYPE or ENTITY declaration is refused")
	text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
	parser = ET.XMLParser()
	parser.feed(text)
	return parser.close()


# --- The Markups Summary (CSV or XML) -------------------------------------------------------------

MAX_SUMMARY_BYTES = 20 * 1024 * 1024
MAX_SUMMARY_ROWS = 50000
SUMMARY_MATCH_PCT = 1.0
# Header roles, compared as :func:`column_key` (Revu's own column names first).
SUMMARY_ROLES = {
	"subject": ("subject",),
	"page_label": ("pagelabel", "pagename"),
	"page_index": ("pageindex", "pagenumber", "pageno"),
	"page": ("page",),
	"length": ("length",),
	"measurement": ("measurement", "measurements", "value"),
	"area": ("area",),
	"count": ("count",),
	"unit": ("measurementunit", "measurementunits", "unit", "units"),
	"id": ("id", "markupid", "uniqueid", "nm", "annotationid"),
	"parent": ("parent", "parentid", "groupid"),
	"comments": ("comments", "comment", "contents"),
}


class SummaryError(BluebeamError):
	"""The Markups Summary file cannot be read (refused, not CSV or XML, or without a Subject column)."""


def decode_summary_text(data):
	"""Bytes to text: a UTF-16 BOM, then UTF-8 (BOM dropped), then cp1252."""
	if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
		return data.decode("utf-16", errors="replace")
	if data[:4] == b"<\x00?\x00":
		return data.decode("utf-16-le", errors="replace")
	try:
		return data.decode("utf-8-sig")
	except UnicodeDecodeError:
		return data.decode("cp1252", errors="replace")


def _summary_csv(text):
	sample = text[:65536]
	try:
		delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
	except csv.Error:
		delimiter = ","
	rows = []
	try:
		for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
			rows.append(row)
			if len(rows) > MAX_SUMMARY_ROWS + 20:
				break
	except csv.Error as error:
		raise SummaryError(
			_("The Markups Summary CSV cannot be read: {0}").format(str(error)[:200])
		) from None
	header_at = next(
		(index for index, row in enumerate(rows[:20]) if any(column_key(cell) == "subject" for cell in row)),
		None,
	)
	if header_at is None:
		raise SummaryError(_("The Markups Summary has no Subject column; export it with the Subject column"))
	header = [" ".join(cell.split()) for cell in rows[header_at]]
	records = []
	for row in rows[header_at + 1 : header_at + 1 + MAX_SUMMARY_ROWS]:
		if not any(cell.strip() for cell in row):
			continue
		records.append({header[i]: cell for i, cell in enumerate(row) if i < len(header) and header[i]})
	return header, records


def _summary_xml(text):
	try:
		root = parse_xml_text(text)
	except (ValueError, ET.ParseError) as error:
		raise SummaryError(
			_("The Markups Summary XML cannot be read: {0}").format(str(error)[:200])
		) from None
	best, count = None, 0
	for element in root.iter():
		count += 1
		if count > MAX_XML_ELEMENTS * 10:
			raise SummaryError(_("The Markups Summary XML is too large"))
		children = list(element)
		if not children:
			continue
		tags = {}
		for child in children:
			tags[_local_tag(child.tag)] = tags.get(_local_tag(child.tag), 0) + 1
		tag, number = max(tags.items(), key=lambda item: item[1])
		if best is None or number > best[2]:
			best = (element, tag, number)
	if best is None:
		raise SummaryError(_("The Markups Summary XML has no markup rows"))
	parent, tag, _number = best
	header, records = [], []
	for record in parent:
		if _local_tag(record.tag) != tag:
			continue
		row = {}
		for key, value in record.attrib.items():
			row.setdefault(_ENCODED.sub(lambda m: chr(int(m.group(1), 16)), _local_tag(key)), value)
		for element in record.iter():
			if element is record or len(element):
				continue
			label = None
			for attribute in ("Name", "name", "Key", "key", "Header", "header", "Column", "column"):
				if attribute in element.attrib:
					label = element.attrib[attribute]
					break
			label = label or _ENCODED.sub(lambda m: chr(int(m.group(1), 16)), _local_tag(element.tag))
			row.setdefault(label.replace("_", " ").strip(), (element.text or "").strip())
		for key in row:
			if key not in header:
				header.append(key)
		records.append(row)
		if len(records) >= MAX_SUMMARY_ROWS:
			break
	if not any(column_key(key) == "subject" for key in header):
		raise SummaryError(_("The Markups Summary has no Subject column; export it with the Subject column"))
	return header, records


def read_summary(filename, data):
	"""A Revu Markups Summary (CSV or XML) as ``{"format", "columns", "roles", "rows"}``; each row is
	``{role: text}`` for the roles found plus ``columns``: ``{ilL column: value}``. Raises
	:class:`SummaryError` for a file that is refused (over 20 MB, an XML DOCTYPE or entity) or unreadable."""
	if not isinstance(data, (bytes, bytearray)) or not data:
		raise SummaryError(_("The Markups Summary file is empty"))
	if len(data) > MAX_SUMMARY_BYTES:
		raise SummaryError(_("The Markups Summary is larger than 20 MB"))
	data = bytes(data)
	name = str(filename or "").strip().lower()
	text = decode_summary_text(data)
	head = text.lstrip("﻿ \r\n\t")[:1]
	if name.endswith(".xml") or (not name.endswith(".csv") and head == "<"):
		kind, (header, records) = "xml", _summary_xml(text)
	else:
		kind, (header, records) = "csv", _summary_csv(text)
	roles = {}
	for role, names in SUMMARY_ROLES.items():
		roles[role] = next((cell for key in names for cell in header if column_key(cell) == key), None)
	columns = {cell: known_column(cell) for cell in header if known_column(cell)}
	rows = []
	for record in records:
		row = {
			role: str(record.get(cell) or "").strip()[:COLUMN_TEXT_LIMIT]
			for role, cell in roles.items()
			if cell
		}
		values = {}
		for cell, column in columns.items():
			value = coerce_column(column, record.get(cell))
			if value is not None:
				values.setdefault(column["name"], value)
		row["columns"] = values
		rows.append(row)
	return {
		"format": kind,
		"columns": header,
		"roles": {role: cell for role, cell in roles.items() if cell},
		"ilL_columns": sorted(column["name"] for column in columns.values()),
		"rows": rows,
	}


def summary_id(value):
	return str(value or "").strip().strip("{}").upper()


def summary_number(value):
	match = re.match(r"^\s*([-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+)\s*$", str(value or ""))
	return float(match.group(1).replace(",", "")) if match else None


def _column(columns, name, limit=140):
	value = columns.get(name)
	if value is None:
		return None
	value = " ".join(str(value).split())
	return value[:limit] or None


@cache
def _kinds():
	"""``{keyword: (kind, tagged, subtypes or None for any)}`` from the conventions."""
	prefix = conventions()["prefix"]
	kinds = {}
	for subject in conventions()["subjects"]:
		match = re.match(rf"{re.escape(prefix)} ([A-Za-z]+)", subject["pattern"])
		subtypes = set()
		anything = False
		for tool in subject.get("markups") or []:
			if tool in TOOL_SUBTYPES:
				subtypes.update(TOOL_SUBTYPES[tool])
			else:
				anything = True
		subtypes.update(EXTRA_SUBTYPES.get(subject["kind"], ()))
		kinds[match.group(1).lower()] = (
			subject["kind"],
			"@" in subject["pattern"],
			None if anything else tuple(sorted(subtypes)),
		)
	return kinds


def parse_subject(subject):
	"""``(kind, value, tag)`` for an ilLumenate Subject, ``None`` for any other.

	``kind`` is ``""`` for the prefix alone and ``"?<word>"`` for a kind the conventions do not have.
	"""
	text = " ".join(str(subject or "").split())
	words = text.split(" ", 2)
	if not text or words[0].upper() != conventions()["prefix"].upper():
		return None
	if len(words) < 2:
		return "", "", None
	known = _kinds().get(words[1].lower())
	rest = words[2] if len(words) > 2 else ""
	if known is None:
		return "?" + words[1], rest, None
	kind, tagged, _subtypes = known
	value, tag = rest, None
	if tagged:
		if rest.startswith("@"):
			value, tag = "", rest[1:]
		elif " @" in rest:
			value, tag = rest.split(" @", 1)
		tag = (tag or "").strip() or None
	return kind, value.strip(), tag


def style_key(value):
	return " ".join(str(value or "").split()).upper()


# --- Geometry (default user space of one page) -----------------------------------------------------


def point_in_polygon(point, vertices):
	inside, count = False, len(vertices)
	for index in range(count):
		a, b = vertices[index], vertices[(index + 1) % count]
		if (a[1] > point[1]) != (b[1] > point[1]) and point[0] < a[0] + (b[0] - a[0]) * (point[1] - a[1]) / (
			b[1] - a[1]
		):
			inside = not inside
	return inside


def polygon_area(vertices):
	total = 0.0
	for (x1, y1), (x2, y2) in zip(vertices, vertices[1:] + vertices[:1], strict=False):
		total += x1 * y2 - x2 * y1
	return abs(total) / 2


def segment_distance(point, a, b):
	dx, dy = b[0] - a[0], b[1] - a[1]
	length = dx * dx + dy * dy
	t = 0.0 if not length else max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length))
	return math.hypot(point[0] - (a[0] + t * dx), point[1] - (a[1] + t * dy))


def polyline_distance(point, points, closed=False):
	if len(points) == 1:
		return math.hypot(point[0] - points[0][0], point[1] - points[0][1])
	pairs = list(itertools.pairwise(points))
	if closed:
		pairs.append((points[-1], points[0]))
	return min(segment_distance(point, a, b) for a, b in pairs)


def area_distance(point, vertices):
	return 0.0 if point_in_polygon(point, vertices) else polyline_distance(point, vertices, closed=True)


def rect_corners(rect):
	x1, y1, x2, y2 = (
		min(rect[0], rect[2]),
		min(rect[1], rect[3]),
		max(rect[0], rect[2]),
		max(rect[1], rect[3]),
	)
	return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def line_points(annotation):
	"""The drawn line of an annotation in page units: its vertices, or its /Path with curves flattened."""
	path = annotation.get("path")
	if path:
		points, current = [], None
		for entry in path:
			pairs = [[entry[i], entry[i + 1]] for i in range(0, len(entry) - 1, 2)]
			if len(pairs) == 3 and current is not None:
				p0, p1, p2, p3 = current, *pairs
				for step in range(1, FLATTEN_STEPS + 1):
					t = step / FLATTEN_STEPS
					u = 1 - t
					points.append(
						[
							u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
							u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
						]
					)
				current = pairs[2]
			elif pairs:
				points.append(pairs[0])
				current = pairs[0]
		return points
	return [list(point) for point in annotation.get("vertices") or []]


def area_points(annotation):
	"""The outline of an Area or Rectangle markup, or None."""
	if annotation.get("Subtype") == "/Polygon" and annotation.get("vertices"):
		return [list(point) for point in annotation["vertices"]]
	if annotation.get("Rect"):
		return rect_corners(annotation["Rect"])
	return None


# --- Catalog ---------------------------------------------------------------------------------------


def _server_catalog():
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog

	return cad_catalog.cad_catalog()


SCOPE_ORDER = ("mine", "company", "global")


def find_style(token, catalog, preset_name=None):
	"""``(style, problem)``: the ilq style ``token`` names in ``catalog``, or why it cannot be drawn.

	A drawing style (preset) CAD code first (own, company, then global, like ``presets.find_by_cad_code``),
	then a template code. ``preset_name`` (the dialog's choice for this style) wins over both.
	"""
	styles = catalog.get("styles") or []
	if preset_name:
		row = next((row for row in styles if row.get("id") == f"preset:{preset_name}"), None)
		if row is None:
			return None, _("Saved style {0} is not available to you").format(preset_name)
		return _preset_style(row)
	key = style_key(token)
	found = [row for row in styles if style_key(row.get("code")) == key and key]
	if found:
		for scope in SCOPE_ORDER:
			scoped = [row for row in found if (row.get("scope") or "mine") == scope]
			if len(scoped) == 1:
				return _preset_style(scoped[0])
			if scoped:
				return None, _("Several drawing styles use the code {0}").format(token)
		return _preset_style(found[0])
	matches = []
	for row in catalog.get("templates") or []:
		if row.get("family") in TAPE_FAMILIES and style_key(row.get("code")) == key:
			matches.append((row["family"], row["code"]))
	for section, family in (("fixture_templates", "Linear Fixture"), ("kit_templates", KIT)):
		for row in catalog.get(section) or []:
			if style_key(row.get("code")) == key:
				matches.append((family, row["code"]))
	matches = sorted(set(matches))
	if not matches:
		return None, _(
			"{0} is not a drawing style or template in your CAD catalog; use a style's drawing code "
			"or a template code from the kit"
		).format(token)
	if len(matches) > 1:
		return None, _("{0} names more than one template ({1}); use a drawing style's code").format(
			token, ", ".join(family for family, _code in matches)
		)
	family, code = matches[0]
	if family == KIT:
		return None, _(
			"Kit {0} needs a drawing style that says its tape; use the style's drawing code"
		).format(code)
	return {"family": family, "template": code, "selections": {}}, None


def _preset_style(row):
	family, template = row.get("family"), str(row.get("template") or "")
	label = str(row.get("label") or row.get("code") or "")[:140]
	if family not in ILQ_FAMILIES or not template:
		return None, _("Drawing style {0} cannot be drawn ({1})").format(label, family or "?")
	style = {
		"preset": label,
		"family": family,
		"template": template[:140],
		"selections": copy.deepcopy(row.get("selections") or {}),
	}
	if row.get("segments"):
		style["segments"] = copy.deepcopy(row["segments"])
	if family == KIT:
		tape = row.get("tape") or {}
		if tape.get("family") not in TAPE_FAMILIES or not tape.get("template"):
			return None, _("Drawing style {0} has no tape").format(label)
		style["tape"] = {
			"family": tape["family"],
			"template": str(tape["template"])[:140],
			"selections": copy.deepcopy(tape.get("selections") or {}),
		}
	return style, None


def library_kind(row):
	"""The ilq ``fixture_types`` entry of a catalog ``library_types`` row (``dxf_ingest.library_fixture_type``
	from the catalog's fields; the symbol is CAD-only and left out)."""
	kind = {
		"code": row["code"],
		"library": {"id": str(row["id"])[:140], "version": int(row.get("version") or 1)},
		"size_rule": row.get("size_rule") if row.get("size_rule") in ("symbol", "real") else "symbol",
		"manufacturer_name": str(row.get("manufacturer_name") or row["code"]).strip()[:140] or row["code"],
	}
	if str(row.get("description") or "").strip():
		kind["description"] = str(row["description"]).strip()[:140]
	for field in LIBRARY_TEXT_FIELDS:
		if str(row.get(field) or "").strip():
			kind[field] = str(row[field]).strip()[:140]
	if str(row.get("notes") or "").strip():
		kind["notes"] = str(row["notes"]).strip()[:1000]
	for field, high in (("watts_each", None), ("input_voltage_v", None), ("third_party_ma", 10000)):
		value = row.get(field)
		if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
			if high is None or value <= high:
				kind[field] = value
	if kind.get("voltage_class") not in ("Low Voltage", "Line Voltage"):
		kind.pop("voltage_class", None)
	if kind.get("third_party_drive") not in ("CV", "CC", "Integral Driver"):
		kind.pop("third_party_drive", None)
	return kind


def library_types(catalog):
	"""``{code: [catalog rows]}`` of the catalog's fixture type library."""
	found = {}
	for row in catalog.get("library_types") or []:
		code = str(row.get("code") or "").strip().upper()
		if code and row.get("id"):
			found.setdefault(code, []).append(row)
	return found


def version_tuple(text):
	text = str(text or "").strip()
	if not re.fullmatch(r"\d+(\.\d+)*", text):
		return None
	return tuple(int(part) for part in text.split("."))


def parse_catalog_label(value):
	"""``(hash8, version)`` from an ``ilL Catalog`` value (the kit writes ``<hash8> kit <version>``),
	read leniently: the first hex token of 8 to 64 digits and the first dotted version; None for each
	part that is not there."""
	tokens = re.findall(r"[0-9A-Za-z.]+", str(value or ""))
	hash8 = next((token[:8].lower() for token in tokens if re.fullmatch(r"[0-9A-Fa-f]{8,64}", token)), None)
	version = next(
		(token.lstrip("vV") for token in tokens if re.fullmatch(r"[vV]?\d+(\.\d+)+", token)),
		None,
	)
	return hash8, version


CHECK_SUBJECT = "IL CHECK"
CHECK_NAME = "ilcheck-"
TAG_SUBJECT = "IL TAG"
TAG_NAME = "iltag-"


def is_check_markup(annotation):
	"""A markup the portal added to a PDF it gave back: the checked PDF's (Subject ``IL Check <code>``, name
	``ilcheck-...``) or the tagged PDF's (Subject ``IL Tag <kind>``, name ``iltag-...``), both in
	``portal/bluebeam_output.py``. Re-uploading such a PDF skips them silently (no issue, no count)."""
	subject = " ".join(str(annotation.get("Subj") or "").split()).upper()
	for prefix in (CHECK_SUBJECT, TAG_SUBJECT):
		if subject == prefix or subject.startswith(prefix + " "):
			return True
	return str(annotation.get("NM") or "").strip().lower().startswith((CHECK_NAME, TAG_NAME))


def _same_text(a, b):
	return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


# --- Reading ---------------------------------------------------------------------------------------


class Reader:
	"""Turns a ``pdf_markups.probe`` report into the package; ``issues`` collects what it could not use.

	``summary``: the Markups Summary as :func:`read_summary` returns it (with ``file``), or None."""

	def __init__(self, parsed, filename, options, catalog, summary=None):
		self.parsed = parsed
		self.filename = str(filename or "markups.pdf")
		self.options = options or {}
		self.catalog = catalog or {}
		self.summary = summary if isinstance(summary, dict) else None
		self.summary_stats = None
		self.issues = []
		self.handles = set()
		self.used_ids = set()
		self.markup_map = {}
		previous = self.options.get("markup_map")
		self.previous = (
			{str(k): str(v) for k, v in previous.items() if isinstance(v, str)}
			if isinstance(previous, dict)
			else {}
		)
		self.pages = {page["page"]: page for page in parsed.get("pages") or []}
		self.ignored = {}
		self.markups = []
		self.counts = {}
		self.alias = {}
		self.jumpers = 0
		self.groups = []
		self.zones = []
		self.unread = 0

	# --- issues and ids -----------------------------------------------------------------------

	def issue(self, code, severity, markup, text, ref=None, kept=False):
		self.issues.append(
			{
				"code": code,
				"severity": severity,
				"ref": ref or (markup and self.display_ref(markup)) or "drawing",
				"text": text,
				"page": markup["page"] if markup else None,
				"subject": markup["subject"] if markup else None,
				"kind": markup["kind"] if markup else None,
				"kept": kept,
				"held": self.previous.get(markup["nm"]) if markup and markup["nm"] and not kept else None,
				"nm": markup["nm"] if markup else "",
			}
		)

	def display_ref(self, markup):
		if markup.get("id"):
			return self.alias.get(markup["id"], markup["id"])
		if markup["nm"] and self.previous.get(markup["nm"]):
			return self.previous[markup["nm"]]
		return _("Page {0} markup {1}").format(markup["page"], markup["index"] + 1)

	def later(self, markup, code, text):
		"""A column warning on ``markup``, reported once ids are known (:meth:`report_later`)."""
		markup.setdefault("later", []).append((code, text))

	def report_later(self):
		for markup in self.markups:
			for code, text in markup.get("later") or []:
				# A run's warnings are messages on its row; the others are the preview's warnings.
				kept = markup["kind"] == "run" and bool(markup.get("entry"))
				self.issue(code, "warning", markup, text, ref=self.display_ref(markup), kept=kept)

	def handle(self, markup):
		base = markup["nm"] if markup["identity"] == "markup_name" else markup["salt"]
		return self.free_handle(base)

	def free_handle(self, base):
		number = 0
		while True:
			text = base if not number else f"{base}#{number}"
			value = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16].upper()
			if value not in self.handles:
				self.handles.add(value)
				return value
			number += 1

	def claim(self, markup, wanted, used=None):
		"""Give ``markup`` the id ``wanted`` if it is a free CAD id; returns the id or None."""
		used = self.used_ids if used is None else used
		if wanted and CAD_ID.match(wanted) and wanted not in used:
			used.add(wanted)
			markup["id"] = wanted
			return wanted
		return None

	def remembered(self, markup, used=None):
		"""The id the previous import gave this markup (``options.markup_map``), if still free."""
		if markup["identity"] != "markup_name":
			return None
		return self.claim(markup, self.previous.get(markup["nm"]), used)

	def numbered(self, markup, pattern, used=None):
		used = self.used_ids if used is None else used
		number = 1
		while True:
			candidate = clean_id(pattern.format(number))
			if candidate and candidate not in used:
				used.add(candidate)
				markup["id"] = candidate
				return candidate
			number += 1

	def tagged(self, markups, used=None):
		"""Explicit tags first (``@tag`` or the label column), so numbering never takes one."""
		for markup in markups:
			tag = markup.get("tag_value")
			if not tag:
				continue
			wanted = clean_id(tag)
			if not wanted:
				continue
			if not self.claim(markup, wanted, used):
				target = self.used_ids if used is None else used
				markup["id"] = unique_id(wanted, target)
				target.add(markup["id"])
				self.issue(
					"BB_DUPLICATE_TAG",
					"warning",
					markup,
					_("Tag {0} is used twice; this one is {1}").format(tag, markup["id"]),
				)

	def number(self, markups, pattern):
		"""Ids in trust order: explicit tags, then the previous import's ids, then new numbers."""
		self.tagged(markups)
		for markup in markups:
			if not markup.get("id"):
				self.remembered(markup)
		for markup in markups:
			if not markup.get("id"):
				self.numbered(markup, pattern)

	# --- columns ------------------------------------------------------------------------------

	def subject_or_column(self, markup, subject_value, name, limit=140, same=_same_text):
		"""What the Subject says when it says it (a column that disagrees is ``BB_COLUMN_CONFLICT``),
		else the column's value; ``""`` when neither has one."""
		value = _column(markup["columns"], name, limit)
		subject_value = " ".join(str(subject_value or "").split())[:limit]
		if subject_value:
			if value and not same(value, subject_value):
				self.later(
					markup,
					"BB_COLUMN_CONFLICT",
					_("{0}: column {1} says {2} but the Subject says {3}; the Subject wins").format(
						markup["subject"], name, value, subject_value
					),
				)
			return subject_value
		return value or ""

	def choice(self, markup, name, columns=None):
		"""A Choice column's value as the conventions spell it (case and punctuation ignored), or None;
		a value that is not one of the choices is ``BB_COLUMN_INVALID``."""
		value = _column(markup["columns"] if columns is None else columns, name)
		if value is None:
			return None
		choices = self.column_choices(name)
		for choice in choices:
			if column_key(choice) == column_key(value):
				return choice
		self.later(
			markup,
			"BB_COLUMN_INVALID",
			_("{0}: column {1} is {2}, not one of {3}; ignored").format(
				markup["subject"], name, value, ", ".join(choices)
			),
		)
		return None

	def number_column(self, markup, name, low, high, integer=False, value=None):
		"""A Number column within ``[low, high]`` (whole when ``integer``), or None (``BB_COLUMN_INVALID``
		when it has a value that is not such a number)."""
		value = markup["columns"].get(name) if value is None else value
		if value is None:
			return None
		if isinstance(value, float) and low <= value <= high and (not integer or value.is_integer()):
			return int(value) if integer else value
		self.later(
			markup,
			"BB_COLUMN_INVALID",
			_("{0}: column {1} is {2}, not {3} from {4} to {5}; ignored").format(
				markup["subject"],
				name,
				value,
				_("a whole number") if integer else _("a number"),
				low,
				high,
			),
		)
		return None

	def column_choices(self, name):
		column = next((item for item in conventions()["columns"] if item["name"] == name), {})
		return tuple(column.get("choices") or ())

	def run_column(self, head, name, limit=140):
		"""A run's column over the markups a jumper joined to it: the first value wins, and joined
		markups that disagree are ``BB_COLUMN_CONFLICT``."""
		values = []
		for part in head.get("parts") or [head]:
			value = _column(part["columns"], name, limit)
			if value and not any(_same_text(value, seen) for seen in values):
				values.append(value)
		if len(values) > 1:
			self.later(
				head,
				"BB_COLUMN_CONFLICT",
				_("Run {0}: the runs a jumper joins say different {1} ({2}); {3} is used").format(
					head["id"], name, ", ".join(values), values[0]
				),
			)
		return values[0] if values else None

	# --- collecting ---------------------------------------------------------------------------

	def collect(self):
		names = {}
		for page in self.parsed.get("pages") or []:
			for annotation in page.get("annotations") or []:
				if annotation.get("Subtype") in pdf_markups.NON_MARKUP_SUBTYPES or is_check_markup(
					annotation
				):
					continue
				nm = str(annotation.get("NM") or "").strip()
				if nm:
					names[nm] = names.get(nm, 0) + 1
		seen = set()
		for page in self.parsed.get("pages") or []:
			for annotation in page.get("annotations") or []:
				if annotation.get("Subtype") in pdf_markups.NON_MARKUP_SUBTYPES or is_check_markup(
					annotation
				):
					continue
				subject = " ".join(str(annotation.get("Subj") or "").split())
				parsed = parse_subject(subject)
				if parsed is None:
					key = (page["page"], subject or _("(no subject)"))
					self.ignored[key] = self.ignored.get(key, 0) + 1
					continue
				kind, value, tag = parsed
				nm = str(annotation.get("NM") or "").strip()
				unique = bool(nm) and names.get(nm) == 1
				if nm and not unique and nm not in seen:
					unique = True  # The first markup with a repeated name keeps it.
				seen.add(nm)
				pdf_columns = column_values(annotation) or {}
				if private_keys(annotation) and not pdf_columns:
					self.unread += 1
				self.markups.append(
					{
						"page": page["page"],
						"index": annotation.get("index", 0),
						"annotation": annotation,
						"subject": subject,
						"kind": kind,
						"value": value,
						"tag": tag,
						"pdf_columns": pdf_columns,
						"columns": dict(pdf_columns),
						"nm": nm if unique else "",
						"identity": "markup_name" if unique else "proposed",
						"salt": f"p{page['page']}:{annotation.get('index', 0)}:{subject}",
					}
				)
				label = kind if kind and not kind.startswith("?") else "other"
				self.counts.setdefault(page["page"], {}).setdefault(label, 0)
				self.counts[page["page"]][label] += 1

	def of_kind(self, kind):
		return [markup for markup in self.markups if markup["kind"] == kind]

	def check_kinds(self):
		"""``ilL Kind`` must agree with the Subject's kind (the Subject wins)."""
		for markup in self.markups:
			if not markup["kind"] or markup["kind"].startswith("?"):
				continue
			kind = self.choice(markup, "ilL Kind")
			if kind and kind.lower() != markup["kind"]:
				self.later(
					markup,
					"BB_COLUMN_CONFLICT",
					_("{0}: column ilL Kind says {1}; the Subject wins").format(markup["subject"], kind),
				)

	# --- the Markups Summary ------------------------------------------------------------------

	def summary_page(self, row, labels, zero_based):
		label = row.get("page_label")
		if label and label.casefold() in labels:
			return labels[label.casefold()]
		index = summary_number(row.get("page_index"))
		if index is not None and index.is_integer():
			return int(index) + (1 if zero_based else 0)
		page = row.get("page") or label
		if page:
			if page.casefold() in labels:
				return labels[page.casefold()]
			number = summary_number(page)
			if number is not None and number.is_integer():
				return int(number)
		return None

	@staticmethod
	def _relative(a, b):
		if a is None or b is None:
			return None
		a, b = float(a), float(b)
		return abs(a - b) / max(abs(b), 1e-9)

	def measure_match(self, row, candidates):
		"""``(markup, method)``: the candidate whose measurement is within 1 % of the row's, else the only
		candidate when nothing can be compared; ``(None, None)`` otherwise."""
		value = row.get("length") or row.get("measurement") or ""
		inches = pdf_markups.parse_length_text(value) if value else None
		bare = summary_number(value) if inches is None else None
		if bare is not None and row.get("unit"):
			factor = pdf_markups.unit_to_inches(row["unit"])
			inches = bare * factor if factor else None
		area = summary_number(row.get("area"))
		scored, comparable = [], False
		for markup in candidates:
			annotation = markup["annotation"]
			diffs = []
			if inches is not None:
				diffs += [
					self._relative(annotation.get(key), inches)
					for key in ("computed_length_in", "contents_length_in")
					if annotation.get(key)
				]
			if bare is not None and annotation.get("computed_length") is not None:
				diffs.append(self._relative(annotation["computed_length"], bare))
			if area is not None and annotation.get("computed_area"):
				diffs.append(self._relative(annotation["computed_area"], area))
			if not diffs:
				continue
			comparable = True
			best = min(diffs)
			if best * 100 <= SUMMARY_MATCH_PCT:
				same = (
					_same_text(annotation.get("Contents"), row.get("comments"))
					if row.get("comments")
					else False
				)
				scored.append((best, not same, candidates.index(markup), markup))
		if scored:
			return min(scored)[3], "measure"
		if not comparable and len(candidates) == 1:
			return candidates[0], "subject"
		return None, None

	def apply_summary(self):
		"""Join the summary's rows to the markups and merge their columns (the summary wins)."""
		if not self.summary:
			return
		rows = self.summary.get("rows") or []
		by_nm = {summary_id(markup["nm"]): markup for markup in self.markups if markup["nm"]}
		labels = {}
		for number, page in sorted(self.pages.items()):
			if page.get("label"):
				labels.setdefault(str(page["label"]).casefold(), number)
		zero_based = any(summary_number(row.get("page_index")) == 0 for row in rows)
		by_id = {summary_id(row["id"]): row for row in rows if row.get("id")}
		parents = {summary_id(row["parent"]) for row in rows if row.get("parent")}
		stats = {"rows": len(rows), "matched": 0, "by_id": 0, "by_measure": 0, "by_subject": 0}
		stats.update({"unmatched": 0, "skipped_parents": 0, "other": 0})
		matched, pending = set(), []
		for row in rows:
			parent = by_id.get(summary_id(row.get("parent"))) if row.get("parent") else None
			values = {**((parent or {}).get("columns") or {}), **(row.get("columns") or {})}
			rid = summary_id(row.get("id"))
			markup = by_nm.get(rid) if rid else None
			if markup is not None and id(markup) not in matched:
				matched.add(id(markup))
				markup["summary_columns"] = values
				stats["by_id"] += 1
				continue
			if rid and rid in parents:
				stats["skipped_parents"] += 1  # a grouped Count's parent row: its children are the markups
				continue
			pending.append((row, values))
		for row, values in pending:
			subject = " ".join(str(row.get("subject") or "").split())
			if parse_subject(subject) is None:
				stats["other"] += 1
				continue
			page = self.summary_page(row, labels, zero_based)
			candidates = [
				markup
				for markup in self.markups
				if id(markup) not in matched
				and _same_text(markup["subject"], subject)
				and (page is None or markup["page"] == page)
			]
			markup, method = self.measure_match(row, candidates)
			if markup is None:
				stats["unmatched"] += 1
				continue
			matched.add(id(markup))
			markup["summary_columns"] = values
			stats["by_" + method] += 1
		stats["matched"] = stats["by_id"] + stats["by_measure"] + stats["by_subject"]
		for markup in self.markups:
			if markup.get("summary_columns"):
				markup["columns"] = {**markup["pdf_columns"], **markup["summary_columns"]}
		self.summary_stats = {
			"file": str(self.summary.get("file") or "")[:140],
			"format": self.summary.get("format"),
			"columns": list(self.summary.get("ilL_columns") or []),
			**stats,
		}

	# --- geometry helpers ---------------------------------------------------------------------

	def subtype_ok(self, markup):
		_kind, _tagged, subtypes = next(value for value in _kinds().values() if value[0] == markup["kind"])
		subtype = markup["annotation"].get("Subtype")
		if subtypes is None or subtype in subtypes:
			return True
		wanted = ", ".join(sorted({TOOL_NAMES.get(item, item) for item in subtypes}))
		self.issue(
			"BB_BAD_MARKUP",
			"error",
			markup,
			_("{0} is drawn with the {1} tool; use: {2}").format(
				markup["subject"], TOOL_NAMES.get(subtype, subtype or "?"), wanted
			),
		)
		return False

	def measure(self, markup, point=None):
		page = self.pages.get(markup["page"]) or {}
		return pdf_markups.measure_for(markup["annotation"], page.get("viewports") or [], point)

	def no_scale(self, markup, severity, detail=None):
		page = self.pages.get(markup["page"]) or {}
		has_measure = any(viewport.get("Measure") for viewport in page.get("viewports") or [])
		reason = detail or (
			_("it is outside every calibrated viewport on page {0}").format(markup["page"])
			if has_measure
			else _("page {0} has no calibrated scale").format(markup["page"])
		)
		self.issue(
			"BB_NO_SCALE",
			severity,
			markup,
			_("{0}: no scale applies ({1}); calibrate the page in Revu").format(markup["subject"], reason),
		)

	# --- sections -----------------------------------------------------------------------------

	def read_rooms(self):
		self.room_shapes = []
		rooms = {}
		for markup in self.of_kind("room"):
			if not self.subtype_ok(markup):
				continue
			name = markup["value"][:120].strip()
			outline = area_points(markup["annotation"])
			if not name or not outline or len(outline) < 3:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("{0}: a room needs a name and an outline").format(markup["subject"] or "IL Room"),
				)
				continue
			room_id = clean_id("Z-" + name) or "Z-Room"
			room = rooms.get(room_id)
			if room is None:
				room = rooms[room_id] = {
					"id": room_id,
					"name": name,
					"level": _column(markup["columns"], "ilL Level", 60) or "",
					"env": self.choice(markup, "ilL Env") or ROOM_ENV,
					"_pages": set(),
				}
			room["_pages"].add(markup["page"])
			markup["id"] = room_id
			if markup["nm"]:
				self.markup_map[markup["nm"]] = room_id
			self.room_shapes.append(
				{"page": markup["page"], "outline": outline, "area": polygon_area(outline), "room": room}
			)
		self.rooms = list(rooms.values())

	def room_at(self, page, point):
		if point is None:
			return None
		inside = [
			shape
			for shape in self.room_shapes
			if shape["page"] == page and point_in_polygon(point, shape["outline"])
		]
		return min(inside, key=lambda shape: shape["area"])["room"] if inside else None

	def read_cabinets(self):
		self.cabinet_shapes = []
		cabinets = []
		for markup in self.of_kind("cabinet"):
			if not self.subtype_ok(markup):
				continue
			outline = area_points(markup["annotation"])
			if not outline or len(outline) < 3:
				self.issue("BB_BAD_MARKUP", "error", markup, _("{0}: no outline").format(markup["subject"]))
				continue
			markup["tag_value"] = self.subject_or_column(markup, markup["tag"], "ilL Label", 40)
			markup["outline"] = outline
			cabinets.append(markup)
		self.number(cabinets, "CAB-{0}")
		self.cabinets = []
		self.cabinet_keys = {}
		for markup in cabinets:
			rating = self.choice(markup, "ilL Rating")
			entry = {"id": markup["id"], "location_rating": rating or "Dry"}
			room = self.room_at(markup["page"], pdf_markups.rect_centre(markup["annotation"].get("Rect")))
			if room:
				entry["room"] = room["id"]
			self.cabinets.append(entry)
			for key in (markup["id"], markup.get("tag_value")):
				if key:
					self.cabinet_keys.setdefault(column_key(key), markup["id"])
			self.cabinet_shapes.append(
				{
					"page": markup["page"],
					"outline": markup["outline"],
					"area": polygon_area(markup["outline"]),
					"id": markup["id"],
				}
			)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]

	def cabinet_at(self, page, point):
		if point is None:
			return None
		inside = [
			shape
			for shape in self.cabinet_shapes
			if shape["page"] == page and point_in_polygon(point, shape["outline"])
		]
		return min(inside, key=lambda shape: shape["area"])["id"] if inside else None

	def cabinet_column(self, markup, value=None):
		"""The cabinet ``ilL Cabinet`` names (its id or tag), or None (``BB_UNKNOWN_CABINET`` when it
		names no cabinet of the drawing)."""
		value = _column(markup["columns"], "ilL Cabinet", 60) if value is None else value
		if not value:
			return None
		found = self.cabinet_keys.get(column_key(value))
		if found is None:
			self.later(
				markup,
				"BB_UNKNOWN_CABINET",
				_("{0}: column ilL Cabinet names {1}, which is no cabinet in the drawing; ignored").format(
					markup["subject"], value
				),
			)
		return found

	def point_markups(self, kind):
		markups = []
		for markup in self.of_kind(kind):
			centre = pdf_markups.rect_centre(markup["annotation"].get("Rect"))
			if centre is None:
				self.issue("BB_BAD_MARKUP", "error", markup, _("{0}: no position").format(markup["subject"]))
				continue
			markup["centre"] = centre
			if kind in ("psu", "control"):
				markup["tag_value"] = self.subject_or_column(markup, markup["tag"], "ilL Label", 40)
			else:
				markup["tag_value"] = markup["tag"]
			markups.append(markup)
		return markups

	def read_psus(self):
		self.psu_markups = self.point_markups("psu")
		self.number(self.psu_markups, "PS-{0:02d}")
		self.psus = []
		self.psu_keys = {}
		for markup in self.psu_markups:
			entry = {"id": markup["id"], "runs": []}
			item = self.subject_or_column(markup, markup["value"], "ilL Item")
			if item:
				entry["item_code"] = item
			cabinet = self.cabinet_column(markup) or self.cabinet_at(markup["page"], markup["centre"])
			if cabinet:
				entry["cabinet"] = cabinet
			self.psus.append(entry)
			for key in (markup["id"], markup.get("tag_value")):
				if key:
					self.psu_keys.setdefault(column_key(key), entry)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]

	def read_controls(self):
		markups = []
		for markup in self.point_markups("control"):
			item = self.subject_or_column(markup, markup["value"], "ilL Item")
			if not item:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("{0}: say the control's item code (IL Control <item>)").format(markup["subject"]),
				)
				continue
			markup["item"] = item
			markups.append(markup)
		self.control_markups = markups
		self.number(markups, "C-{0:02d}")
		self.controls = []
		for markup in markups:
			entry = {"id": markup["id"], "handle": self.handle(markup), "item_code": markup["item"]}
			cabinet = self.cabinet_column(markup) or self.cabinet_at(markup["page"], markup["centre"])
			if cabinet:
				entry["cabinet"] = cabinet
			room = self.room_at(markup["page"], markup["centre"])
			if room:
				entry["room"] = room["id"]
			self.controls.append(entry)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]

	def read_runs(self):
		read = []
		resolved = {}
		presets = self.options.get("presets") if isinstance(self.options.get("presets"), dict) else {}
		presets = {style_key(key): str(value) for key, value in presets.items() if value}
		for markup in self.of_kind("run"):
			if not self.subtype_ok(markup):
				continue
			annotation = markup["annotation"]
			token = self.subject_or_column(
				markup, markup["value"], "ilL Style", same=lambda a, b: style_key(a) == style_key(b)
			)
			if not token:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("{0}: say the run's style (IL Run <style>)").format(markup["subject"]),
				)
				continue
			key = style_key(token)
			markup["style_key"], markup["style_token"] = key, token
			if key not in resolved:
				resolved[key] = find_style(token, self.catalog, presets.get(key))
			style, problem = resolved[key]
			if problem:
				self.issue("BB_UNKNOWN_STYLE", "error", markup, problem)
				continue
			length = annotation.get("computed_length_in")
			if length is None:
				_measure, source = self.measure(markup)
				detail = annotation.get("length_note") if source else None
				self.no_scale(markup, "error", detail)
				continue
			if length <= 0:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("{0}: the run has no length").format(markup["subject"]),
				)
				continue
			markup["style"] = style
			markup["length_in"] = round(float(length), 4)
			read.append(markup)
		self.run_markups = read
		self.styles = {key: value for key, value in resolved.items()}

	def assign_types(self, fixture_codes):
		"""Each run's schedule Type: its ``@type`` (or Type column), else ``options.types[style]``, else
		``D1``, ``D2``... per style in style order, never a fixture type's code or an explicit Type."""
		types = self.options.get("types") if isinstance(self.options.get("types"), dict) else {}
		types = {style_key(key): " ".join(str(value).split())[:140] for key, value in types.items() if value}
		for markup in self.run_markups:
			explicit = self.subject_or_column(markup, markup["tag"], "ilL Type")
			markup["fixture_type"] = explicit or types.get(markup["style_key"])
		reserved = {code.upper() for code in fixture_codes}
		reserved |= {m["fixture_type"].upper() for m in self.run_markups if m["fixture_type"]}
		auto, number = {}, 0
		for key in sorted({m["style_key"] for m in self.run_markups if not m["fixture_type"]}):
			number += 1
			while f"D{number}" in reserved:
				number += 1
			auto[key] = f"D{number}"
		for markup in self.run_markups:
			markup["fixture_type"] = markup["fixture_type"] or auto[markup["style_key"]]

	def run_ids(self):
		for markup in self.run_markups:
			self.remembered(markup)
		for markup in self.run_markups:
			if not markup.get("id"):
				self.numbered(markup, markup["fixture_type"].replace("{", "").replace("}", "") + "-{0:02d}")

	def build_runs(self):
		self.runs = []
		for markup in self.run_markups:
			annotation = markup["annotation"]
			segment = {"path_length_in": markup["length_in"], "end_type": "ENDCAP"}
			radius = annotation.get("computed_min_radius_in")
			if radius:
				segment["min_arc_radius_in"] = round(float(radius), 4)
			lead = self.number_column(markup, "ilL Lead (in)", 0, 10000)
			if lead is not None:
				segment["lead_length_in"] = lead
			feed = self.choice(markup, "ilL Feed") or "End"
			markup["handle"] = self.handle(markup)
			markup["parts"] = [markup]
			entry = {
				"id": markup["id"],
				"handle": markup["handle"],
				"sheet": self.sheet_ids[markup["page"]],
				"identity": markup["identity"],
				"fixture_type": markup["fixture_type"],
				"style": copy.deepcopy(markup["style"]),
				"segments": [segment],
				"feed": {"method": FEED_METHODS.get(feed.lower(), "end"), "point_handles": []},
				"erp": {},
			}
			room = self.room_at(markup["page"], pdf_markups.anchor(annotation))
			if room:
				entry["room"] = room["id"]
				entry["location"] = room["name"][:140]
			stored = annotation.get("contents_length_in")
			if stored:
				difference = abs(markup["length_in"] - float(stored)) / float(stored) * 100
				if difference > LENGTH_MISMATCH_PCT:
					self.issue(
						"BB_LENGTH_MISMATCH",
						"warning",
						markup,
						_("Run {0}: measured {1} in, Revu shows {2} in ({3}% apart); check the scale").format(
							markup["id"],
							round(markup["length_in"], 2),
							round(float(stored), 2),
							round(difference, 1),
						),
						ref=markup["id"],
						kept=True,
					)
			markup["entry"] = entry
			self.runs.append(entry)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]

	# --- jumpers ------------------------------------------------------------------------------

	def run_end(self, jumper, point, runs, which):
		"""The run whose start or end (``which``) is nearest ``point`` within the snap tolerance."""
		limit = self.tolerance(jumper, point)
		best = None
		for markup in runs:
			points = line_points(markup["annotation"])
			if not points:
				continue
			target = points[-1] if which == "end" else points[0]
			distance = math.hypot(point[0] - target[0], point[1] - target[1])
			if distance <= limit and (best is None or distance < best[0]):
				best = (distance, markup)
		return best

	def jumper_link(self, jumper, runs):
		"""``(run A, run B)`` a jumper joins (its ends on A's end and B's start), or an error text."""
		points = line_points(jumper["annotation"])
		if len(points) < 2:
			return _("{0}: no line").format(jumper["subject"])
		on_page = [markup for markup in runs if markup["page"] == jumper["page"]]
		found = None
		for first, second in ((points[0], points[-1]), (points[-1], points[0])):
			a = self.run_end(jumper, first, on_page, "end")
			b = self.run_end(jumper, second, on_page, "start")
			if a and b and a[1] is not b[1] and (found is None or a[0] + b[0] < found[0]):
				found = (a[0] + b[0], a[1], b[1])
		if found is None:
			return _(
				"{0}: a jumper must start at the end of one run and finish at the start of the next "
				"(both IL Run markups, within the snap tolerance); left out"
			).format(jumper["subject"])
		_distance, a, b = found
		if json.dumps(a["style"], sort_keys=True) != json.dumps(b["style"], sort_keys=True):
			return _("{0}: it joins runs of different styles ({1} and {2}); a jumper joins one run").format(
				jumper["subject"], a["style_token"], b["style_token"]
			)
		if a["fixture_type"] != b["fixture_type"]:
			return _("{0}: it joins runs of different Types ({1} and {2}); a jumper joins one run").format(
				jumper["subject"], a["fixture_type"], b["fixture_type"]
			)
		return a, b

	def join_jumpers(self):
		"""``IL Jumper`` markups join runs: B's segments follow A's (see the module docstring)."""
		runs = [markup for markup in self.run_markups if markup.get("entry")]
		succ, pred = {}, {}
		for jumper in self.of_kind("jumper"):
			if not self.subtype_ok(jumper):
				continue
			link = self.jumper_link(jumper, runs)
			if isinstance(link, str):
				self.issue("BB_BAD_MARKUP", "error", jumper, link)
				continue
			a, b = link
			if id(a) in succ or id(b) in pred:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					jumper,
					_("{0}: run {1} or {2} already has a jumper at that end").format(
						jumper["subject"], a["id"], b["id"]
					),
				)
				continue
			length = jumper["annotation"].get("computed_length_in")
			succ[id(a)] = (b, length, jumper)
			pred[id(b)] = a
		joined = set()
		for head in runs:
			if id(head) in pred:
				continue
			current = head
			while id(current) in succ:
				following, length, jumper = succ[id(current)]
				segments = head["entry"]["segments"]
				added = copy.deepcopy(following["entry"]["segments"])
				added[0].pop("lead_length_in", None)
				added[0].pop("start_feed", None)
				if len(segments) + len(added) > 50:
					self.issue(
						"BB_BAD_MARKUP",
						"error",
						jumper,
						_("{0}: run {1} would have more than 50 segments").format(
							jumper["subject"], head["id"]
						),
					)
					break
				segments[-1]["end_type"] = "JUMPER"
				if isinstance(length, (int, float)) and 0 <= length <= 10000:
					segments[-1]["jumper_length_in"] = round(float(length), 4)
				segments.extend(added)
				following["merged_into"] = head
				head["parts"].append(following)
				self.alias[following["id"]] = head["id"]
				if following["nm"]:
					self.markup_map[following["nm"]] = head["id"]
				joined.add(id(following))
				self.jumpers += 1
				current = following
		for markup in runs:
			if id(markup) in pred and id(markup) not in joined:
				_following, _length, jumper = succ.get(id(markup)) or (None, None, None)
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("Run {0}: its jumpers join runs in a loop; take one jumper off").format(markup["id"]),
					ref=markup["id"],
					kept=True,
				)
		self.runs = [markup["entry"] for markup in runs if not markup.get("merged_into")]

	def heads(self):
		"""The runs of the package (a run a jumper joined to another is part of that one)."""
		return [
			markup for markup in self.run_markups if markup.get("entry") and not markup.get("merged_into")
		]

	# --- PSUs, cabinets, groups and zones by column ----------------------------------------------

	def link_runs(self):
		"""``ilL PSU`` adds the run to that PSU's runs; ``ilL Cabinet`` sets the run's cabinet."""
		for head in self.heads():
			name = self.run_column(head, "ilL PSU", 60)
			if name:
				psu = self.psu_keys.get(column_key(name))
				if psu is None:
					self.later(
						head,
						"BB_UNKNOWN_PSU",
						_(
							"Run {0}: column ilL PSU names {1}, which is no PSU in the drawing (IL PSU ... @{1})"
						).format(head["id"], name),
					)
				elif head["id"] not in psu["runs"] and len(psu["runs"]) < 200:
					psu["runs"].append(head["id"])
			cabinet = self.run_column(head, "ilL Cabinet", 60)
			if cabinet:
				found = self.cabinet_column(head, cabinet)
				if found:
					head["entry"]["cabinet"] = found

	def run_copies(self, head):
		value = self.run_column(head, "ilL Copies")
		if value is None:
			return 1
		number = summary_number(value)
		if number is not None and number.is_integer() and number > MAX_GROUP_MEMBERS:
			self.issue(
				"BB_BAD_MARKUP",
				"error",
				head,
				_("Run {0}: ilL Copies is {1}; a stacked run has at most {2} copies").format(
					head["id"], value, MAX_GROUP_MEMBERS
				),
				ref=head["id"],
				kept=True,
			)
			return 1
		copies = self.number_column(
			head, "ilL Copies", 1, MAX_GROUP_MEMBERS, integer=True, value=number or value
		)
		return copies or 1

	def new_group(self, name, members, used):
		first = members[0]["entry"]
		group_id = unique_id(clean_id("G-" + name) or "G", used)
		used.add(group_id)
		types = list(dict.fromkeys(markup["entry"]["fixture_type"] for markup in members))
		sheets = {markup["entry"].get("sheet") for markup in members}
		group = {
			"id": group_id,
			"handle": self.free_handle("group:" + column_key(name) + ":" + group_id),
			"fixture_type": types[0],
			"runs": [markup["id"] for markup in members],
			"power": {"include_supplies": True, "allocation": "grouped"},
			"erp": {},
		}
		if first.get("room"):
			group["room"] = first["room"]
		if len(sheets) == 1 and first.get("sheet"):
			group["sheet"] = first["sheet"]
		if first.get("location"):
			group["location"] = first["location"]
		return group

	def build_groups(self):
		"""``ilL Group`` makes ``groups[]`` (runs sharing a name); ``ilL Copies`` stacks a run, and a stacked
		run outside any group gets a group of its own (``il-group-stacked-runs``)."""
		named = {}
		for head in self.heads():
			head["copies"] = self.run_copies(head)
			name = self.run_column(head, "ilL Group", 120)
			if name:
				named.setdefault(column_key(name) or name, {"name": name, "members": []})["members"].append(
					head
				)
		used = set(self.used_ids)
		grouped = set()
		for item in named.values():
			members = item["members"]
			total = sum(markup["copies"] for markup in members)
			if total > MAX_GROUP_MEMBERS:
				group_id = unique_id(clean_id("G-" + item["name"]) or "G", used)
				used.add(group_id)
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					members[0],
					_(
						"Group {0} ({1}): {2} runs, copies included; a group holds at most {3}. Split it "
						"into two ilL Group names"
					).format(group_id, item["name"], total, MAX_GROUP_MEMBERS),
					ref=group_id,
				)
				for markup in members:
					markup["copies"] = 1
					grouped.add(id(markup))
				continue
			self.groups.append(self.new_group(item["name"], members, used))
			grouped.update(id(markup) for markup in members)
		for head in self.heads():
			if head["copies"] > 1:
				head["entry"]["copies"] = head["copies"]
				if id(head) not in grouped:
					self.groups.append(self.new_group(head["id"], [head], used))

	def build_zones(self):
		"""``ilL Zone`` on runs: one ``zones[]`` entry per name (method ``none``; the dealer sets the
		control and method in the System Designer)."""
		zones, used = {}, set()
		for head in self.heads():
			name = self.run_column(head, "ilL Zone", 120)
			if not name:
				continue
			key = column_key(name) or name
			zone = zones.get(key)
			if zone is None:
				zone_id = unique_id(clean_id("ZN-" + name) or "ZN", used)
				used.add(zone_id)
				zone = zones[key] = {"id": zone_id, "name": name, "method": "none", "runs": []}
			zone["runs"].append(head["id"])
		self.zones = list(zones.values())

	# --- fixtures -----------------------------------------------------------------------------

	def read_fixtures(self):
		library = library_types(self.catalog)
		self.fixture_markups, self.fixture_kinds = [], {}
		for markup in self.of_kind("fixture"):
			code = self.subject_or_column(markup, markup["value"], "ilL Type").strip().upper()
			markup["code"] = code
			if not FIXTURE_CODE.match(code):
				self.issue(
					"BB_UNKNOWN_TYPE",
					"warning",
					markup,
					_("{0} is not a fixture type code (A-Z, 0-9 and dashes, at most 20)").format(code or "?"),
				)
				continue
			rows = library.get(code) or []
			if len(rows) != 1:
				self.issue(
					"BB_UNKNOWN_TYPE",
					"warning",
					markup,
					_("No fixture type {0} in your library: add it on the Fixture types page").format(code)
					if not rows
					else _("Fixture type {0} is in your library more than once").format(code),
				)
				continue
			centre = pdf_markups.rect_centre(markup["annotation"].get("Rect"))
			if centre is None:
				self.issue("BB_BAD_MARKUP", "error", markup, _("{0}: no position").format(markup["subject"]))
				continue
			measure, _source = self.measure(markup, centre)
			try:
				at = pdf_markups.point_inches(centre, measure) if measure is not None else None
			except ValueError as error:
				self.no_scale(markup, "error", str(error))
				continue
			if at is None:
				self.no_scale(markup, "error")
				continue
			markup["centre"], markup["at"] = centre, at
			self.fixture_kinds.setdefault(code, library_kind(rows[0]))
			self.fixture_markups.append(markup)

	def build_fixtures(self):
		used = set()
		for markup in self.fixture_markups:
			self.remembered(markup, used)
		for markup in self.fixture_markups:
			if not markup.get("id"):
				self.numbered(markup, "FX-{0:04d}", used)
		self.fixtures = []
		for markup in self.fixture_markups:
			entry = {
				"id": markup["id"],
				"type": markup["code"],
				"handle": self.handle(markup),
				"sheet": self.sheet_ids[markup["page"]],
				"at": markup["at"],
				"rotation": 0,
			}
			for key, (column, limit) in PLACEMENT_COLUMNS.items():
				value = _column(markup["columns"], column, limit)
				if value:
					entry[key] = value
			room = self.room_at(markup["page"], markup["centre"])
			if room:
				entry["room"] = room["id"]
			self.fixtures.append(entry)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]
		drawn = sorted({entry["type"] for entry in self.fixtures})
		self.kinds = [self.fixture_kinds[code] for code in drawn]

	# --- wires and feeds ----------------------------------------------------------------------

	def tolerance(self, markup, point):
		"""Snap distance in page units at ``point`` (see :data:`SNAP_PAPER_IN`)."""
		page = self.pages.get(markup["page"]) or {}
		user_unit = page.get("UserUnit") or 1.0
		paper = SNAP_PAPER_IN * POINTS_PER_INCH / user_unit
		measure, _source = self.measure(markup, point)
		if measure is None:
			return paper
		try:
			ix, iy = pdf_markups.inches_per_unit(measure)
		except ValueError:
			return paper
		per_unit = (abs(ix) + abs(iy)) / 2
		return max(paper, SNAP_DRAWING_IN / per_unit) if per_unit else paper

	def targets(self, page):
		"""Everything a wire end can attach to on ``page``: ``(id, distance function)``."""
		found = []
		for markup in self.psu_markups:
			if markup["page"] == page:
				found.append((markup["id"], self._rect_distance(markup)))
		for markup in self.control_markups:
			if markup["page"] == page:
				found.append((markup["id"], self._rect_distance(markup)))
		for shape in self.cabinet_shapes:
			if shape["page"] == page:
				found.append(
					(shape["id"], lambda point, outline=shape["outline"]: area_distance(point, outline))
				)
		for markup in self.run_markups:
			if markup["page"] == page:
				found.append((self.alias.get(markup["id"], markup["id"]), self._line_distance(markup)))
		return found

	@staticmethod
	def _line_distance(markup):
		points = line_points(markup["annotation"])
		return lambda point: polyline_distance(point, points)

	@staticmethod
	def _rect_distance(markup):
		rect = markup["annotation"].get("Rect")
		outline = rect_corners(rect) if rect else [markup["centre"]]
		return lambda point: (
			area_distance(point, outline) if len(outline) > 2 else polyline_distance(point, outline)
		)

	def nearest(self, markup, point, candidates):
		limit = self.tolerance(markup, point)
		best = None
		for target, distance in candidates:
			value = distance(point)
			if value <= limit and (best is None or value < best[0]):
				best = (value, target)
		return best[1] if best else None

	def read_wires(self):
		wires = []
		for markup in self.of_kind("wire"):
			if not self.subtype_ok(markup):
				continue
			kind = (markup["value"] or "").strip().lower()
			if kind not in WIRE_CLASSES:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("{0}: the wire class must be lv, line or data").format(markup["subject"]),
				)
				continue
			length = markup["annotation"].get("computed_length_in")
			if length is None:
				_measure, source = self.measure(markup)
				self.no_scale(markup, "warning", markup["annotation"].get("length_note") if source else None)
				continue
			if length <= 0:
				self.issue(
					"BB_BAD_MARKUP",
					"error",
					markup,
					_("{0}: the wire has no length").format(markup["subject"]),
				)
				continue
			points = line_points(markup["annotation"])
			if len(points) < 2:
				self.issue("BB_BAD_MARKUP", "error", markup, _("{0}: no line").format(markup["subject"]))
				continue
			candidates = self.targets(markup["page"])
			ends = [self.nearest(markup, points[0], candidates), self.nearest(markup, points[-1], candidates)]
			if None in ends or ends[0] == ends[1]:
				self.issue(
					"BB_UNCONNECTED",
					"warning",
					markup,
					_("{0}: each end must touch a different PSU, control, cabinet or run; left out").format(
						markup["subject"]
					),
				)
				continue
			markup["ends"], markup["kind_value"], markup["length_in"] = ends, kind, round(float(length), 4)
			wires.append(markup)
		used = set()
		for markup in wires:
			self.remembered(markup, used)
		for markup in wires:
			if not markup.get("id"):
				self.numbered(markup, "W-{0:02d}", used)
		self.wires = []
		for markup in wires:
			self.wires.append(
				{
					"id": markup["id"],
					"from": markup["ends"][0],
					"to": markup["ends"][1],
					"kind": markup["kind_value"],
					"path_length_in": markup["length_in"],
				}
			)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]

	def read_feeds(self):
		self.feeds = 0
		by_id = {markup["id"]: markup for markup in self.heads()}
		for markup in self.point_markups("feed"):
			candidates = [
				(self.alias.get(item["id"], item["id"]), self._line_distance(item))
				for item in self.run_markups
				if item["page"] == markup["page"] and item.get("entry")
			]
			target = self.nearest(markup, markup["centre"], candidates)
			if target is None:
				self.issue(
					"BB_UNCONNECTED",
					"warning",
					markup,
					_("{0}: no run near this feed point; left out").format(markup["subject"]),
				)
				continue
			handles = by_id[target]["entry"]["feed"]["point_handles"]
			if len(handles) >= 20:
				self.issue(
					"BB_BAD_MARKUP", "error", markup, _("Run {0} has more than 20 feed points").format(target)
				)
				continue
			handles.append(self.handle(markup))
			self.feeds += 1

	def unsupported(self):
		for markup in self.markups:
			if not markup["kind"] or markup["kind"].startswith("?"):
				self.issue(
					"BB_NOT_SUPPORTED",
					"warning",
					markup,
					_("{0} is not an ilLumenate markup this reader knows; ignored").format(
						markup["subject"] or "IL"
					),
				)

	def kit_check(self):
		"""``BB_KIT_OUTDATED`` once for an older kit and once for another catalog, from ``options.kit``
		or the ``ilL Catalog`` column (``<hash8> kit <version>``)."""
		found = {}
		need = version_tuple(kit_version())
		catalog_hash = str(self.catalog.get("hash") or "").lower()
		kit = self.options.get("kit")
		if isinstance(kit, dict):
			have = version_tuple(kit.get("version"))
			if have is not None and need is not None and have < need:
				found["kit"] = kit.get("version")
			hashed = str(kit.get("catalog_hash") or "")
			if hashed and catalog_hash and hashed.lower() != catalog_hash:
				found["catalog"] = hashed[:8]
		labels = {_column(markup["columns"], "ilL Catalog") for markup in self.markups}
		for label in sorted(label for label in labels if label):
			hash8, version = parse_catalog_label(label)
			have = version_tuple(version)
			if have is not None and need is not None and have < need:
				found.setdefault("kit", version)
			if hash8 and catalog_hash and not catalog_hash.startswith(hash8):
				found.setdefault("catalog", hash8)
		if "kit" in found:
			self.issue(
				"BB_KIT_OUTDATED",
				"warning",
				None,
				_("The markups were made with kit {0}; download kit {1} from the Resources page").format(
					found["kit"], kit_version()
				),
			)
		if "catalog" in found:
			self.issue(
				"BB_KIT_OUTDATED",
				"warning",
				None,
				_("The markups were made with an older CAD catalog; download the kit again"),
			)

	# --- sheets -------------------------------------------------------------------------------

	def make_sheets(self):
		pages = sorted({markup["page"] for markup in self.markups})
		used, self.sheet_ids, self.sheets = set(), {}, []
		for number in pages:
			page = self.pages.get(number) or {}
			label = page.get("label")
			sheet_id = clean_id(label) if label else ""
			if not sheet_id or sheet_id in used:
				sheet_id = unique_id(f"P{number}", used)
			used.add(sheet_id)
			self.sheet_ids[number] = sheet_id
			sheet = {"id": sheet_id, "label": (label or _("Page {0}").format(number))[:120], "page": number}
			sheet["scale"] = self.sheet_scale(number)
			self.sheets.append(sheet)

	def sheet_scale(self, number):
		page = self.pages.get(number) or {}
		measures = [
			viewport["Measure"] for viewport in page.get("viewports") or [] if viewport.get("Measure")
		]
		measures += [
			markup["annotation"]["Measure"]
			for markup in self.markups
			if markup["page"] == number and markup["annotation"].get("Measure")
		]
		if not measures:
			return {"status": "unverified"}
		ratios, units = set(), set()
		for measure in measures:
			try:
				ratios.add(round(pdf_markups.inches_per_unit(measure)[0], 9))
				units.add(pdf_markups.scale(measure)["unit"])
			except ValueError:
				ratios.add(None)
		scale = {"status": "declared"}
		if len(ratios) == 1 and None not in ratios and next(iter(ratios)) > 0:
			scale["ratio"] = next(iter(ratios))
		if len(units) == 1 and next(iter(units)):
			scale["unit"] = str(next(iter(units)))[:20]
		return scale

	# --- the package --------------------------------------------------------------------------

	def read(self):
		self.collect()
		if not self.markups:
			total = sum(self.ignored.values())
			raise BluebeamError(
				_(
					"No ilLumenate markups found ({0} other markups): mark the plan up with the ilLumenate "
					"Bluebeam kit (Subjects starting with IL) and upload the PDF again"
				).format(total)
			)
		self.apply_summary()
		self.check_kinds()
		self.make_sheets()
		self.read_rooms()
		self.read_cabinets()
		self.read_psus()
		self.read_controls()
		self.read_fixtures()
		self.read_runs()
		self.assign_types(self.fixture_kinds)
		self.run_ids()
		self.build_runs()
		self.join_jumpers()
		self.link_runs()
		self.build_groups()
		self.build_zones()
		self.build_fixtures()
		self.read_wires()
		self.read_feeds()
		self.unsupported()
		self.kit_check()
		self.report_later()
		self.carry_held()
		for issue in self.issues:
			issue["ref"] = self.alias.get(issue["ref"], issue["ref"])
		self.notes()
		return self.package()

	def notes(self):
		"""The file-level notes: columns not decoded, the summary's matches, markups ignored."""
		if self.unread:
			self.issue(
				"BB_COLUMNS_UNREAD",
				"info",
				None,
				_(
					"{0} IL markups carry private Revu data the reader could not read custom columns from; "
					"their Subjects were used (upload the Markups Summary with the PDF to add the columns)"
				).format(self.unread),
			)
		stats = self.summary_stats
		if stats:
			self.issue(
				"BB_SUMMARY_READ",
				"info",
				None,
				_("Markups Summary {0}: {1} of {2} rows matched a markup ({3} by ID)").format(
					stats["file"] or stats["format"], stats["matched"], stats["rows"], stats["by_id"]
				),
			)
			if stats["unmatched"]:
				self.issue(
					"BB_SUMMARY_UNMATCHED",
					"warning",
					None,
					_(
						"{0} IL rows of the Markups Summary match no markup in the PDF (by ID, or by page, "
						"Subject and measurement); their columns were not used. Export the summary from "
						"this PDF with the ID column"
					).format(stats["unmatched"]),
				)
		if self.ignored:
			total = sum(self.ignored.values())
			self.issue(
				"BB_IGNORED_MARKUPS",
				"info",
				None,
				_("{0} markups without an IL Subject were ignored").format(total),
			)

	def carry_held(self):
		"""Markups that could not be read keep the id the previous import gave them."""
		for issue in self.issues:
			if issue["held"] and issue["nm"] not in self.markup_map:
				self.markup_map[issue["nm"]] = issue["held"]

	def package(self):
		snapshot = str(self.catalog.get("snapshot_hash") or "")
		catalog = {"snapshot_hash": snapshot, "generated_at": ""}
		if re.fullmatch(r"[0-9a-f]{64}", str(self.catalog.get("hash") or "")):
			catalog["hash"] = self.catalog["hash"]
		rooms = []
		for room in self.rooms:
			entry = {key: value for key, value in room.items() if not key.startswith("_")}
			if len(room["_pages"]) == 1:
				entry["sheet"] = self.sheet_ids[next(iter(room["_pages"]))]
			rooms.append(entry)
		package = {
			"schema": "ilq/2",
			"toolkit": {"version": kit_version(), "platform": TOOLKIT_PLATFORM},
			"source": {
				"tool": "bluebeam",
				"version": kit_version(),
				"platform": SOURCE_PLATFORM,
				"input": "pdf",
			},
			"catalog": catalog,
			"target": {},
			"drawing": {
				"file": self.filename[:260],
				"rev": 0,
				"hash": "",
				"units": "in",
				"scale_verified": False,
			},
			"sheets": self.sheets,
			"rooms": rooms,
			"cabinets": self.cabinets,
			"runs": self.runs,
			"psus": self.psus,
			"wire_paths": self.wires,
			"controls": self.controls,
			"check": {"errors": 0, "warnings": 0},
		}
		# Drawings without groups, zones or fixtures keep the keys out (as the toolkit's package does).
		if self.groups:
			package["groups"] = self.groups
		if self.zones:
			package["zones"] = self.zones
		if self.fixtures:
			package["fixture_types"] = self.kinds
			package["fixtures"] = self.fixtures
		return self.seal(package)

	def seal(self, package):
		"""The check counts and the content hash, after any change to the package or the issues."""
		package["check"]["errors"] = sum(1 for issue in self.issues if issue["severity"] == "error")
		package["check"]["warnings"] = sum(1 for issue in self.issues if issue["severity"] == "warning")
		package["drawing"]["hash"] = ""
		body = json.dumps(package, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		package["drawing"]["hash"] = "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()
		return package

	def repair(self, package, problems):
		"""A package whose groups, zones or stacked copies the schema refuses: those are left out and
		each problem is a reader error, so the preview says why instead of refusing the file."""
		related = [problem for problem in problems if re.match(r"^(groups|zones|runs/\d+/copies)\b", problem)]
		if not related or len(related) != len(problems):
			return None
		package = copy.deepcopy(package)
		package.pop("groups", None)
		package.pop("zones", None)
		for run in package["runs"]:
			run.pop("copies", None)
		for problem in related:
			self.issue(
				"BB_BAD_MARKUP",
				"error",
				None,
				_("Groups, zones and stacked runs were left out: {0}").format(problem),
			)
		self.groups, self.zones = [], []
		return self.seal(package)

	def report(self, package):
		pages = []
		for number in sorted(set(self.counts) | {page for page, _subject in self.ignored}):
			sheet = next((sheet for sheet in self.sheets if sheet["page"] == number), None)
			pages.append(
				{
					"page": number,
					"sheet": sheet["id"] if sheet else None,
					"label": sheet["label"] if sheet else (self.pages.get(number) or {}).get("label"),
					"scale": sheet["scale"]["status"] if sheet else None,
					"counts": dict(sorted((self.counts.get(number) or {}).items())),
					"ignored": sum(count for (page, _s), count in self.ignored.items() if page == number),
				}
			)
		counts = {}
		for page in self.counts.values():
			for kind, count in page.items():
				counts[kind] = counts.get(kind, 0) + count
		markups = {
			"kit_version": kit_version(),
			"counts": dict(sorted(counts.items())),
			"read": {
				"runs": len(package["runs"]),
				"fixtures": len(package.get("fixtures") or []),
				"rooms": len(package["rooms"]),
				"cabinets": len(package["cabinets"]),
				"psus": len(package["psus"]),
				"controls": len(package["controls"]),
				"wire_paths": len(package["wire_paths"]),
				"feeds": self.feeds,
				"jumpers": self.jumpers,
				"groups": len(package.get("groups") or []),
				"zones": len(package.get("zones") or []),
			},
			"columns": {
				"from_pdf": sum(1 for markup in self.markups if markup["pdf_columns"]),
				"unread": self.unread,
			},
			"pages": pages,
			"ignored": [
				{"page": page, "subject": subject, "count": count}
				for (page, subject), count in sorted(self.ignored.items())
			],
			"issues": [
				{key: issue[key] for key in ("code", "severity", "ref", "text", "page", "subject")}
				for issue in self.issues
			],
		}
		if self.summary_stats:
			markups["summary"] = dict(self.summary_stats)
		return {
			"markups": markups,
			"issues": self.issues,
			"layers": self.style_rows(),
			"markup_map": dict(sorted(self.markup_map.items())),
			"ignored_count": sum(self.ignored.values()),
			"ignored": [
				{"page": page, "subject": subject, "count": count}
				for (page, subject), count in sorted(self.ignored.items())
			],
		}

	def style_rows(self):
		"""Per style: its runs, what it resolved to and its Type, for the dialog's Type and style pickers
		(the same rows a DXF's layers give; ``layer`` is the style as the Subject writes it)."""
		rows = {}
		for markup in self.of_kind("run"):
			key = markup.get("style_key")
			if not key:
				continue
			row = rows.setdefault(
				key, {"layer": markup["style_token"], "runs": 0, "fixture_type": None, "markups": 0}
			)
			row["markups"] += 1
			if markup.get("entry") and not markup.get("merged_into"):
				row["runs"] += 1
				row["fixture_type"] = row["fixture_type"] or markup["fixture_type"]
		result = []
		for key, row in sorted(rows.items()):
			style, problem = self.styles.get(key) or (None, None)
			style = style or {}
			result.append(
				{
					"layer": row["layer"],
					"runs": row["runs"],
					"family": style.get("family"),
					"template": style.get("template"),
					"preset": style.get("preset"),
					"needs_preset": bool(style) and not style.get("preset") and not style.get("selections"),
					"fixture_type": row["fixture_type"],
					**({"warning": problem} if problem else {}),
				}
			)
		return result


def summary_input(summary):
	"""``(file name, bytes)`` or None as :func:`package_from_pdf` takes it, read with :func:`read_summary`."""
	if summary is None:
		return None
	if not isinstance(summary, (tuple, list)) or len(summary) != 2:
		raise BluebeamError(_("The Markups Summary could not be read"))
	filename, data = summary
	parsed = read_summary(filename, data)
	parsed["file"] = str(filename or "")[:140]
	return parsed


def package_from_pdf(data, filename, options=None, report=None, catalog=None, summary=None):
	"""Read a marked-up PDF (``data``, bytes) and return its ``ilq/2`` package.

	``options``: ``types`` (``{style: Type}``), ``presets`` (``{style: preset name}``), ``markup_map``
	(``{NM: id}`` from the previous import) and ``kit`` (``{version, catalog_hash}``, when known).
	``catalog``: the user's ``cad-catalog/1`` (``cad_catalog.cad_catalog(user)``; loaded when None).
	``summary``: the Markups Summary exported from Revu, ``(file name, bytes)`` (CSV or XML), or None.
	``report`` (a dict) receives ``markups`` (the dialog's report), ``issues``, ``layers`` (per style),
	``markup_map`` and the ignored markups. Raises :class:`BluebeamError` when there is nothing to read
	(:class:`SummaryError` when the summary is refused).
	"""
	if not isinstance(data, (bytes, bytearray)) or not data:
		raise BluebeamError(_("The file is empty"))
	if len(data) > MAX_PDF_BYTES:
		raise BluebeamError(_("The PDF is larger than 20 MB"))
	parsed_summary = summary_input(summary)
	try:
		parsed = pdf_markups.probe(bytes(data))
	except pdf_markups.PdfRefused as error:
		raise BluebeamError(_("This PDF cannot be read: {0}").format(error)) from None
	if catalog is None:
		catalog = _server_catalog()
	reader = Reader(parsed, filename, options if isinstance(options, dict) else {}, catalog, parsed_summary)
	package = reader.read()
	problems = validate_package(package)
	if problems:
		repaired = reader.repair(package, problems)
		if repaired is not None and not validate_package(repaired):
			package, problems = repaired, []
	if problems:
		raise BluebeamError(
			_("The markups do not make a valid drawing package: {0}").format("; ".join(problems[:5]))
		)
	if isinstance(report, dict):
		report.update(reader.report(package))
	return package
