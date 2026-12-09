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
- ``IL Jumper`` is not read yet (reported). Markups whose Subject does not start with ``IL`` are counted
  per page and Subject and ignored.

Rooms, cabinets and runs are found by point in polygon on the same page (a run's anchor is its first
vertex, a point markup's the centre of its /Rect); where polygons nest, the smallest one wins.

Custom columns: where Revu keeps them in a PDF is undocumented and not yet captured, so nothing here
decodes them. :func:`column_values` is the one place that will read them; it returns ``{}`` today and
every value that a column would give falls back to what the Subject says.

Identity: ``/NM`` (the markup name Revu keeps) gives each markup a stable handle (the first 16 hex
digits of its SHA-256) and, through ``options.markup_map`` (``{NM: id}`` stored by the previous import),
the same run, fixture, room, PSU, cabinet, control or wire id on every upload, so an unchanged PDF
imports as unchanged. A markup without a name (or a duplicate one) gets ``identity`` ``proposed``.

Reader issues (``report["issues"]``, ``{code, severity, ref, text, page, subject, kept, held}``):
``BB_NO_SCALE`` (error: a run or fixture where no measure applies; a wire without one is left out with a
warning), ``BB_LENGTH_MISMATCH`` (warning: computed length and the length Revu wrote in /Contents differ
by more than :data:`LENGTH_MISMATCH_PCT` %), ``BB_UNKNOWN_STYLE`` (error), ``BB_BAD_MARKUP`` (error: an
IL markup that cannot be read, such as a run drawn as an Area or a run without a style),
``BB_UNKNOWN_TYPE`` (warning: fixture type not in the library), ``BB_UNCONNECTED`` (warning: a wire end
or feed with nothing near it), ``BB_DUPLICATE_TAG`` (warning), ``BB_NOT_SUPPORTED`` (warning: jumpers
and unknown IL kinds), ``BB_KIT_OUTDATED`` (warning, only when ``options.kit`` says which kit and catalog
the markups were made with) and ``BB_IGNORED_MARKUPS`` (info). The package's ``check`` counts the
reader's errors and warnings; the import turns each error into an error row.

Scale: a page with a measure is ``declared`` (Revu's calibration cannot be told apart from a typed
scale in the PDF), else ``unverified``; ``drawing.scale_verified`` is false.
"""

import copy
import hashlib
import itertools
import json
import math
import re
from functools import cache
from pathlib import Path

from illumenate_lighting.illumenate_lighting.system_design import pdf_markups
from illumenate_lighting.illumenate_lighting.system_design.ilq_schema import (
	CAD_ID,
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


def column_values(annotation):
	"""Revu custom column values of one parsed annotation, ``{column name: value}``.

	Extension point. Revu's storage of custom columns in a PDF is undocumented (a third party names
	``/BSIColumnData``) and not captured yet, so this returns ``{}`` and nothing is guessed. It is filled
	in once the spike corpus (``docs/BLUEBEAM_SPIKE_REPORT.md`` §4) shows where Revu stores them; the
	column names are those of ``conventions.json`` (``ilL Type``, ``ilL Style``...). Every caller falls
	back to what the Subject says when a column is absent.
	"""
	return {}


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


# --- Reading ---------------------------------------------------------------------------------------


class Reader:
	"""Turns a ``pdf_markups.probe`` report into the package; ``issues`` collects what it could not use."""

	def __init__(self, parsed, filename, options, catalog):
		self.parsed = parsed
		self.filename = str(filename or "markups.pdf")
		self.options = options or {}
		self.catalog = catalog or {}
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
			return markup["id"]
		if markup["nm"] and self.previous.get(markup["nm"]):
			return self.previous[markup["nm"]]
		return _("Page {0} markup {1}").format(markup["page"], markup["index"] + 1)

	def handle(self, markup):
		base = markup["nm"] if markup["identity"] == "markup_name" else markup["salt"]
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

	# --- collecting ---------------------------------------------------------------------------

	def collect(self):
		names = {}
		for page in self.parsed.get("pages") or []:
			for annotation in page.get("annotations") or []:
				if annotation.get("Subtype") in pdf_markups.NON_MARKUP_SUBTYPES:
					continue
				nm = str(annotation.get("NM") or "").strip()
				if nm:
					names[nm] = names.get(nm, 0) + 1
		seen = set()
		for page in self.parsed.get("pages") or []:
			for annotation in page.get("annotations") or []:
				if annotation.get("Subtype") in pdf_markups.NON_MARKUP_SUBTYPES:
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
				self.markups.append(
					{
						"page": page["page"],
						"index": annotation.get("index", 0),
						"annotation": annotation,
						"subject": subject,
						"kind": kind,
						"value": value,
						"tag": tag,
						"columns": column_values(annotation) or {},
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
				env = _column(markup["columns"], "ilL Env")
				choices = self.column_choices("ilL Env")
				room = rooms[room_id] = {
					"id": room_id,
					"name": name,
					"level": _column(markup["columns"], "ilL Level", 60) or "",
					"env": env if env in choices else ROOM_ENV,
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

	def column_choices(self, name):
		column = next((item for item in conventions()["columns"] if item["name"] == name), {})
		return tuple(column.get("choices") or ())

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
			markup["tag_value"] = markup["tag"]
			markup["outline"] = outline
			cabinets.append(markup)
		self.number(cabinets, "CAB-{0}")
		self.cabinets = []
		for markup in cabinets:
			rating = _column(markup["columns"], "ilL Rating")
			entry = {"id": markup["id"], "location_rating": rating if rating in RATINGS else "Dry"}
			room = self.room_at(markup["page"], pdf_markups.rect_centre(markup["annotation"].get("Rect")))
			if room:
				entry["room"] = room["id"]
			self.cabinets.append(entry)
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

	def point_markups(self, kind):
		markups = []
		for markup in self.of_kind(kind):
			centre = pdf_markups.rect_centre(markup["annotation"].get("Rect"))
			if centre is None:
				self.issue("BB_BAD_MARKUP", "error", markup, _("{0}: no position").format(markup["subject"]))
				continue
			markup["centre"] = centre
			markup["tag_value"] = _column(markup["columns"], "ilL Label", 40) or markup["tag"]
			markups.append(markup)
		return markups

	def read_psus(self):
		self.psu_markups = self.point_markups("psu")
		self.number(self.psu_markups, "PS-{0:02d}")
		self.psus = []
		for markup in self.psu_markups:
			entry = {"id": markup["id"], "runs": []}
			item = _column(markup["columns"], "ilL Item") or markup["value"][:140]
			if item:
				entry["item_code"] = item
			cabinet = self.cabinet_at(markup["page"], markup["centre"])
			if cabinet:
				entry["cabinet"] = cabinet
			self.psus.append(entry)
			if markup["nm"]:
				self.markup_map[markup["nm"]] = markup["id"]

	def read_controls(self):
		markups = []
		for markup in self.point_markups("control"):
			item = _column(markup["columns"], "ilL Item") or markup["value"][:140]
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
			cabinet = self.cabinet_at(markup["page"], markup["centre"])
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
			token = _column(markup["columns"], "ilL Style") or markup["value"]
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
			explicit = _column(markup["columns"], "ilL Type") or (markup["tag"] or "")[:140].strip()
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
			lead = _column(markup["columns"], "ilL Lead (in)")
			try:
				lead = float(lead) if lead is not None else None
			except ValueError:
				lead = None
			if lead is not None and 0 <= lead <= 10000:
				segment["lead_length_in"] = lead
			feed = (_column(markup["columns"], "ilL Feed") or "End").lower()
			markup["handle"] = self.handle(markup)
			entry = {
				"id": markup["id"],
				"handle": markup["handle"],
				"sheet": self.sheet_ids[markup["page"]],
				"identity": markup["identity"],
				"fixture_type": markup["fixture_type"],
				"style": copy.deepcopy(markup["style"]),
				"segments": [segment],
				"feed": {"method": FEED_METHODS.get(feed, "end"), "point_handles": []},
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

	def read_fixtures(self):
		library = library_types(self.catalog)
		self.fixture_markups, self.fixture_kinds = [], {}
		for markup in self.of_kind("fixture"):
			code = (_column(markup["columns"], "ilL Type") or markup["value"]).strip().upper()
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
				found.append((markup["id"], self._line_distance(markup)))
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
		by_id = {markup["id"]: markup for markup in self.run_markups}
		for markup in self.point_markups("feed"):
			candidates = [
				(item["id"], self._line_distance(item))
				for item in self.run_markups
				if item["page"] == markup["page"]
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
			if markup["kind"] == "jumper":
				self.issue(
					"BB_NOT_SUPPORTED",
					"warning",
					markup,
					_("{0}: jumpers are not read from PDFs yet; ignored").format(markup["subject"]),
				)
			elif not markup["kind"] or markup["kind"].startswith("?"):
				self.issue(
					"BB_NOT_SUPPORTED",
					"warning",
					markup,
					_("{0} is not an ilLumenate markup this reader knows; ignored").format(
						markup["subject"] or "IL"
					),
				)

	def kit_check(self):
		kit = self.options.get("kit")
		if not isinstance(kit, dict):
			return
		have, need = version_tuple(kit.get("version")), version_tuple(kit_version())
		if have is not None and need is not None and have < need:
			self.issue(
				"BB_KIT_OUTDATED",
				"warning",
				None,
				_("The markups were made with kit {0}; download kit {1} from the Resources page").format(
					kit.get("version"), kit_version()
				),
			)
		hashed = str(kit.get("catalog_hash") or "")
		if hashed and self.catalog.get("hash") and hashed != self.catalog["hash"]:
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
		self.build_fixtures()
		self.read_wires()
		self.read_feeds()
		self.unsupported()
		self.kit_check()
		self.carry_held()
		if self.ignored:
			total = sum(self.ignored.values())
			self.issue(
				"BB_IGNORED_MARKUPS",
				"info",
				None,
				_("{0} markups without an IL Subject were ignored").format(total),
			)
		return self.package()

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
		errors = sum(1 for issue in self.issues if issue["severity"] == "error")
		warnings = sum(1 for issue in self.issues if issue["severity"] == "warning")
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
			"check": {"errors": errors, "warnings": warnings},
		}
		if self.fixtures:
			package["fixture_types"] = self.kinds
			package["fixtures"] = self.fixtures
		body = json.dumps(package, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		package["drawing"]["hash"] = "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()
		return package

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
		return {
			"markups": {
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
			},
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
			if markup.get("entry"):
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


def package_from_pdf(data, filename, options=None, report=None, catalog=None):
	"""Read a marked-up PDF (``data``, bytes) and return its ``ilq/2`` package.

	``options``: ``types`` (``{style: Type}``), ``presets`` (``{style: preset name}``), ``markup_map``
	(``{NM: id}`` from the previous import) and ``kit`` (``{version, catalog_hash}``, when known).
	``catalog``: the user's ``cad-catalog/1`` (``cad_catalog.cad_catalog(user)``; loaded when None).
	``report`` (a dict) receives ``markups`` (the dialog's report), ``issues``, ``layers`` (per style),
	``markup_map`` and the ignored markups. Raises :class:`BluebeamError` when there is nothing to read.
	"""
	if not isinstance(data, (bytes, bytearray)) or not data:
		raise BluebeamError(_("The file is empty"))
	if len(data) > MAX_PDF_BYTES:
		raise BluebeamError(_("The PDF is larger than 20 MB"))
	try:
		parsed = pdf_markups.probe(bytes(data))
	except pdf_markups.PdfRefused as error:
		raise BluebeamError(_("This PDF cannot be read: {0}").format(error)) from None
	if catalog is None:
		catalog = _server_catalog()
	reader = Reader(parsed, filename, options if isinstance(options, dict) else {}, catalog)
	package = reader.read()
	problems = validate_package(package)
	if problems:
		raise BluebeamError(
			_("The markups do not make a valid drawing package: {0}").format("; ".join(problems[:5]))
		)
	if isinstance(report, dict):
		report.update(reader.report(package))
	return package
