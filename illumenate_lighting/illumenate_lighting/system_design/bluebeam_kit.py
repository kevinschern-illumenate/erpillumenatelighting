# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The Bluebeam Revu kit: everything a dealer needs to mark up a PDF the portal can read.

Built from the user's CAD catalog (:mod:`.cad_catalog`), the lighting symbol library
(``tools/cad_toolkit/symbols/symbols.json``) and the frozen markup contract
(``tools/bluebeam/conventions.json``). :func:`build_kit` is pure (it reads only ``seed_dir`` and the
committed symbol PDF) and returns ``{file name: bytes}``; :func:`kit_zip` packs it deterministically.

What it holds:

- ``README.pdf``: setup in Revu, the Subject rules, the custom columns, the tool list and how to upload;
- ``tools.json`` / ``tools.csv``: every tool to make, from the catalog (run styles and templates, fixture
  types and symbols, rooms, power and controls), with its exact Subject, markup, colour and column values;
- ``columns.md`` and ``choices/<column>.csv``: the custom columns, and one choice list per Choice column
  in Revu's Choice import format (column A the item; columns B, Subject, and C, value, left empty);
- ``ilLumenate-lighting-symbols.pdf``, ``conventions.json`` and ``kit.json`` (catalog hash, counts).

Bluebeam's Tool Set (``.btx``) and column-set XML formats are not documented, so this module never writes
them from scratch. Files exported from real Revu and placed in ``tools/bluebeam/seed/`` (:data:`SEED_FILES`)
are copied into the kit verbatim; without them the README tells the user how to make the tools and columns
by hand. From those seeds it also derives (:func:`derive_from_seeds`) three tool sets (:data:`BTX_OUTPUTS`),
each tool a copy of the seed tool of its kind with its Subject, column values and name replaced, and
``ilLumenate columns.xml``, the seed column set with the missing conventions columns copied from its own
columns. Whatever it cannot read with certainty it reports in ``kit.json`` (``btx``, ``columns_xml``)
instead of guessing, shipping only the seed.

D6: no prices. :func:`cad_catalog.forbidden_keys` runs over every JSON file the kit carries.
"""

import base64
import codecs
import csv
import hashlib
import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

from illumenate_lighting.illumenate_lighting.system_design import cad_catalog, simple_pdf

REPO = Path(__file__).resolve().parents[3]
CONVENTIONS = REPO / "tools/bluebeam/conventions.json"
SYMBOLS = REPO / "tools/cad_toolkit/symbols/symbols.json"
SEED_DIR = REPO / "tools/bluebeam/seed"
REGISTRY = REPO / "tools/parity/features.json"
SYMBOLS_PDF = Path(__file__).resolve().parents[2] / "public/cad_toolkit/ilLumenate-lighting-symbols.pdf"
# Files exported from Revu itself; copied verbatim when present, never generated.
SEED_FILES = ("ilLumenate-master.btx", "columns.xml", "ilLumenate.bpx")
TOOLS_SCHEMA = "ilbluebeam-tools/1"
KIT_SCHEMA = "ilbluebeam-kit/1"
# Fixed zip member timestamp, so one input always gives the same bytes.
ZIP_DATE = (2026, 1, 1, 0, 0, 0)
WIRE_CLASSES = ("lv", "line", "data")
RUN_COLOURS = (
	"#E8590C",
	"#1971C2",
	"#2F9E44",
	"#AE3EC9",
	"#F08C00",
	"#0C8599",
	"#C2255C",
	"#5C940D",
	"#6741D9",
	"#1864AB",
	"#087F5B",
	"#D9480F",
)
COLOURS = {
	"fixture": "#C92A2A",
	"room": "#868E96",
	"cabinet": "#495057",
	"psu": "#E67700",
	"control": "#5F3DC4",
	"wire lv": "#1C7ED6",
	"wire line": "#E03131",
	"wire data": "#37B24D",
	"jumper": "#F76707",
	"feed": "#212529",
}
GROUPS = ("Runs", "Fixtures", "Rooms", "Power and controls")
CSV_FIELDS = (
	"Group",
	"Tool",
	"Subject",
	"Add to Subject",
	"Markup",
	"Colour",
	"Phase",
	"Source",
	"Family",
	"Symbol",
	"ilL Kind",
	"ilL Style",
	"ilL Type",
	"ilL Item",
	"ilL W-ft",
	"ilL Max run (ft)",
	"ilL Catalog",
	"Note",
)


# --- Subjects ------------------------------------------------------------------------------------


def subject_regex(pattern):
	"""A conventions pattern (``IL Run <style>[ @<type>]``) as a case-insensitive full-match regex."""
	out, index = [], 0
	for match in re.finditer(r"<([a-z_]+)>|\[|\]", pattern):
		out.append(re.escape(pattern[index : match.start()]))
		token = match.group(0)
		out.append(f"(?P<{match.group(1)}>.+?)" if match.group(1) else ("(?:" if token == "[" else ")?"))
		index = match.end()
	out.append(re.escape(pattern[index:]))
	return re.compile("".join(out), re.IGNORECASE)


def normalize_subject(subject):
	"""As the reader matches: spaces collapsed, ends trimmed (case is ignored by the regex)."""
	return " ".join(str(subject or "").split())


def parse_subject(subject, conventions):
	"""``(kind, values)`` of the first conventions pattern ``subject`` matches, else ``(None, {})``."""
	text = normalize_subject(subject)
	for row in conventions["subjects"]:
		match = subject_regex(row["pattern"]).fullmatch(text)
		if match:
			return row["kind"], {key: value for key, value in match.groupdict().items() if value is not None}
	return None, {}


# --- Tools ---------------------------------------------------------------------------------------


def _number(value):
	return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def run_hints(variant, settings):
	"""``{ilL W-ft, ilL Max run (ft)}`` from a catalog variant (only what the catalog has).

	Max run is the tape configurator's effective split length, as the toolkit's hint computes it
	(``tools/cad_toolkit/reference/cad_subset.max_run_ft``): the lesser of the catalog's max watts per
	run over W/ft and the variant's voltage-drop run, rounded down to 0.1 ft. A multi-strip linear tape
	shows the fixture's W/ft (every strip) and caps the run on ``w_per_ft_circuit``, what one leader
	carries (``cad_subset.split_w_per_ft``).
	"""
	hints = {}
	watts = _number((variant or {}).get("w_per_ft"))
	if watts:
		hints["ilL W-ft"] = watts
	circuit = _number((variant or {}).get("w_per_ft_circuit")) or watts
	limits = []
	max_watts = _number((settings or {}).get("max_watts_per_run"))
	if circuit and max_watts:
		limits.append(max_watts / circuit)
	vd = _number((variant or {}).get("max_run_vd_ft"))
	if vd:
		limits.append(float(vd))
	if limits:
		hints["ilL Max run (ft)"] = math.floor(min(limits) * 10 + 1e-9) / 10
	return hints


# A linear style's configurator keys and the combination fields they match (cad_catalog.linear_options).
LINEAR_KEYS = (
	("led_package_code", "led_package"),
	("environment_rating_code", "environment"),
	("cct_code", "cct"),
	("lens_appearance_code", "lens"),
)


def linear_variant(template, selections=None):
	"""The tape behind a linear template's style, as the toolkit's ``il-linear-variant`` finds it: the
	first combination the selections fit and its tape for their delivered output. ``selections`` None
	(the template's own tool): its default environment and lens, and their lowest output. None when
	nothing fits."""
	linear = (template or {}).get("linear") or {}
	if selections is None:
		defaults = linear.get("defaults") or {}
		wanted = {field: defaults[field] for field in ("environment", "lens") if defaults.get(field)}
		selections = {}
	else:
		wanted = {field: selections.get(key) for key, field in LINEAR_KEYS if selections.get(key)}
	output = selections.get("delivered_output_value")
	for combo in linear.get("combos") or []:
		if any(combo.get(field) != value for field, value in wanted.items()):
			continue
		tapes = combo.get("tapes") or []
		if output in (None, ""):
			return tapes[0] if tapes else None
		try:
			return next((tape for tape in tapes if float(tape["output"]) == float(output)), None)
		except (TypeError, ValueError):
			return None
	return None


def default_variant(template):
	"""The template's default variant (``default_variant`` id), else its first, else None."""
	variants = (template or {}).get("variants") or []
	wanted = (template or {}).get("default_variant")
	return next((row for row in variants if row.get("id") == wanted), variants[0] if variants else None)


def preset_variant(template, selections):
	"""The variant a preset's selections single out (environment, CCT, output), else the default."""
	keys = ("environment_rating", "cct", "output_level")
	matches = [
		row
		for row in (template or {}).get("variants") or []
		if all(
			row.get(key) == (selections or {}).get(key)
			for key in keys
			if row.get(key) is not None and (selections or {}).get(key) is not None
		)
	]
	return matches[0] if len(matches) == 1 else default_variant(template)


def kit_tape(kit_template, tapes, chosen=None):
	"""The tape template a kit run holds: ``chosen`` (a code) when given, else the kit's default tape."""
	listed = ((kit_template or {}).get("kit") or {}).get("tapes") or []
	code = chosen or next(
		(row.get("template") for row in listed if row.get("default")),
		listed[0].get("template") if listed else None,
	)
	return tapes.get(code)


class Tools:
	"""Collects tool rows, checking every Subject against the conventions as it goes."""

	def __init__(self, conventions, catalog_label):
		self.conventions = conventions
		self.by_kind = {row["kind"]: row for row in conventions["subjects"]}
		kinds = next(column for column in conventions["columns"] if column["name"] == "ilL Kind")["choices"]
		self.kind_choice = {choice.lower(): choice for choice in kinds}
		self.column_names = {column["name"] for column in conventions["columns"]}
		self.catalog_label = catalog_label
		self.rows, self.subjects, self.duplicates = [], set(), []

	def add(self, group, kind, name, subject, append=None, columns=None, colour=None, **extra):
		convention = self.by_kind[kind]
		check = f"{subject} {append.strip('<>').upper()}" if append else subject
		parsed, _values = parse_subject(check, self.conventions)
		if parsed != kind:
			raise ValueError(f"Bluebeam tool Subject {subject!r} does not match {convention['pattern']!r}")
		key = normalize_subject(subject).lower()
		if not append and key in self.subjects:
			self.duplicates.append({"tool": name, "subject": subject})
			return None
		self.subjects.add(key)
		values = {"ilL Kind": self.kind_choice[kind], **(columns or {}), "ilL Catalog": self.catalog_label}
		unknown = set(values) - self.column_names
		if unknown:
			raise ValueError(f"Bluebeam tool columns not in conventions.json: {sorted(unknown)}")
		row = {
			"group": group,
			"kind": kind,
			"name": name,
			"subject": normalize_subject(subject),
			"append": append,
			"markup": convention["markups"][0],
			"colour": colour or COLOURS.get(kind),
			"phase": convention.get("phase", 1),
			"columns": {key: value for key, value in values.items() if value is not None},
			**{key: value for key, value in extra.items() if value is not None},
		}
		self.rows.append({key: value for key, value in row.items() if value is not None})
		return row


def build_tools(catalog_payload, symbols, conventions):
	"""``{"tools": [...], "needs_code": [...], "duplicates": [...], "skipped": [...]}`` from the catalog."""
	payload = catalog_payload or {}
	catalog_hash = str(payload.get("hash") or "")
	tools = Tools(conventions, f"{catalog_hash[:8]} kit {conventions.get('kit_version')}")
	settings = payload.get("settings") or {}
	tapes = {row.get("code"): row for row in payload.get("templates") or []}
	kits = {row.get("code"): row for row in payload.get("kit_templates") or []}
	linears = {row.get("code"): row for row in payload.get("fixture_templates") or []}
	colours = iter(RUN_COLOURS * 1000)
	needs_code, skipped = [], []

	# Runs: the user's presets with a drawing code, then every template.
	for style in payload.get("styles") or []:
		code = str(style.get("code") or "").strip()
		if not code:
			needs_code.append(
				{
					"label": style.get("label"),
					"family": style.get("family"),
					"template": style.get("template"),
				}
			)
			continue
		family, template = style.get("family"), style.get("template")
		if family == "Extrusion Kit":
			tape = style.get("tape") if isinstance(style.get("tape"), dict) else {}
			chosen = kit_tape(kits.get(template), tapes, tape.get("template"))
			variant = preset_variant(chosen, tape.get("selections")) if chosen else None
		elif family == "Linear Fixture":
			variant = linear_variant(linears.get(template), style.get("selections") or {})
		else:
			variant = preset_variant(tapes.get(template), style.get("selections"))
		tools.add(
			"Runs",
			"run",
			style.get("label") or code,
			f"IL Run {code}",
			columns={"ilL Style": code, **run_hints(variant, settings)},
			colour=next(colours),
			source="preset",
			family=family,
			template=template,
		)
	for template in payload.get("templates") or []:
		tools.add(
			"Runs",
			"run",
			template.get("name") or template["code"],
			f"IL Run {template['code']}",
			columns={"ilL Style": template["code"], **run_hints(default_variant(template), settings)},
			colour=next(colours),
			source="tape template",
			family=template.get("family"),
		)
	for template in payload.get("fixture_templates") or []:
		tools.add(
			"Runs",
			"run",
			template.get("name") or template["code"],
			f"IL Run {template['code']}",
			columns={"ilL Style": template["code"], **run_hints(linear_variant(template), settings)},
			colour=next(colours),
			source="linear template",
			family=template.get("family") or "Linear Fixture",
		)
	for template in payload.get("kit_templates") or []:
		tape = kit_tape(template, tapes)
		tools.add(
			"Runs",
			"run",
			template.get("name") or template["code"],
			f"IL Run {template['code']}",
			columns={"ilL Style": template["code"], **run_hints(default_variant(tape), settings)},
			colour=next(colours),
			source="kit template",
			family=template.get("family") or "Extrusion Kit",
			tape=(tape or {}).get("code"),
		)

	# Fixtures: the portal library's types, then every symbol for a new Type.
	for row in payload.get("library_types") or []:
		code = str(row.get("code") or "").strip()
		if not code:
			continue
		tools.add(
			"Fixtures",
			"fixture",
			" ".join(part for part in (code, row.get("description") or "") if part),
			f"IL Fixture {code}",
			columns={"ilL Type": code},
			source="library type",
			symbol="the type's own symbol (portal library)" if row.get("symbol") else None,
			size_rule=row.get("size_rule"),
		)
	for symbol in symbols.get("symbols") or []:
		tools.add(
			"Fixtures",
			"fixture",
			f"{symbol['name']} {symbol['description']}",
			"IL Fixture",
			append="<type>",
			source="symbol",
			symbol=symbol["name"],
			size_rule=symbol.get("size_rule"),
		)

	# Rooms.
	tools.add("Rooms", "room", "Room", "IL Room", append="<name>", source="room")

	# Power and controls.
	tools.add("Power and controls", "cabinet", "Cabinet", "IL Cabinet", source="cabinet")
	for driver in payload.get("drivers") or []:
		code = str(driver.get("code") or "").strip()
		if not code:
			skipped.append({"kind": "psu", "id": driver.get("id"), "reason": "no item code"})
			continue
		tools.add(
			"Power and controls",
			"psu",
			" ".join(part for part in (code, driver.get("model") or "") if part),
			f"IL PSU {code}",
			columns={"ilL Item": code},
			source="driver",
		)
	for control in payload.get("controllers") or []:
		code = str(control.get("code") or "").strip()
		if not code:
			skipped.append({"kind": "control", "id": control.get("id"), "reason": "no item code"})
			continue
		tools.add(
			"Power and controls",
			"control",
			" ".join(part for part in (code, control.get("model") or "") if part),
			f"IL Control {code}",
			columns={"ilL Item": code},
			source="controller",
		)
	for wire_class in WIRE_CLASSES:
		tools.add(
			"Power and controls",
			"wire",
			f"Wire {wire_class}",
			f"IL Wire {wire_class}",
			colour=COLOURS[f"wire {wire_class}"],
			source="wire",
		)
	tools.add("Power and controls", "jumper", "Jumper", "IL Jumper", source="jumper")
	tools.add("Power and controls", "feed", "Feed", "IL Feed", source="feed")
	return {"tools": tools.rows, "needs_code": needs_code, "duplicates": tools.duplicates, "skipped": skipped}


# --- Columns -------------------------------------------------------------------------------------


def choice_file(name):
	"""``choices/<name>.csv`` with anything but letters, digits and dashes made a dash."""
	return "choices/" + re.sub(r"[^A-Za-z0-9-]+", "-", name).strip("-") + ".csv"


def choice_csv(choices):
	"""Revu's Choice import format: column A the item; B (Subject) and C (value) left empty."""
	out = io.StringIO()
	writer = csv.writer(out, lineterminator="\r\n")
	for choice in choices:
		writer.writerow([choice])
	return out.getvalue().encode("utf-8")


def columns_md(conventions):
	lines = [
		"# ilLumenate custom columns for Bluebeam Revu",
		"",
		f"Kit {conventions.get('kit_version')}. Make each column in Revu's Manage Columns (Markups list) with",
		"exactly this name and type. For a Choice column, import its list from the file named under Choices",
		"(one item per line in column A). A Formula column takes the formula exactly as written.",
		"Phase 2 columns are for markups the portal reads later; adding them now does no harm.",
		"",
		"| Name | Type | Choices | Formula | Phase | Maps to |",
		"| --- | --- | --- | --- | --- | --- |",
	]
	for column in conventions["columns"]:
		choices = ""
		if column.get("choices"):
			choices = ", ".join(column["choices"]) + f" (`{choice_file(column['name'])}`)"
		formula = f"`{column['formula']}`" if column.get("formula") else ""
		lines.append(
			f"| {column['name']} | {column['type']} | {choices} | {formula} | {column.get('phase', 1)} | "
			f"{column.get('maps_to', '')} |"
		)
	return "\n".join(lines) + "\n"


# --- Files ---------------------------------------------------------------------------------------


def dump_json(value):
	return (json.dumps(value, indent="\t", ensure_ascii=False) + "\n").encode("utf-8")


def tools_csv(rows):
	out = io.StringIO()
	writer = csv.writer(out, lineterminator="\r\n")
	writer.writerow(CSV_FIELDS)
	for row in rows:
		columns = row.get("columns") or {}
		writer.writerow(
			[
				row["group"],
				row["name"],
				row["subject"],
				row.get("append") or "",
				row["markup"],
				row.get("colour") or "",
				row["phase"],
				row.get("source") or "",
				row.get("family") or "",
				row.get("symbol") or "",
				*("" if columns.get(name) is None else columns[name] for name in CSV_FIELDS[10:17]),
				note(row),
			]
		)
	# A byte order mark so spreadsheet programs read the file as UTF-8.
	return out.getvalue().encode("utf-8-sig")


def note(row):
	if row.get("append") == "<type>":
		return "Add the fixture Type to the Subject, e.g. IL Fixture D1"
	if row.get("append") == "<name>":
		return "Add the room name to the Subject, e.g. IL Room Kitchen"
	if row["kind"] in ("psu", "control", "cabinet"):
		return "Optional: add ' @<tag>' to the Subject, e.g. ' @PS-01'"
	if row["kind"] == "run":
		return "Optional: add ' @<type>' (the schedule Type) to the Subject"
	return ""


def seed_files(seed_dir):
	"""``{name: bytes}`` of the Revu-exported files present in ``seed_dir`` (verbatim)."""
	found = {}
	if seed_dir is None:
		return found
	for name in SEED_FILES:
		path = Path(seed_dir) / name
		if path.is_file():
			found[name] = path.read_bytes()
	return found


# --- Files derived from the Revu-exported seeds -------------------------------------------------
#
# Bluebeam documents neither the Tool Set (.btx) nor the column-set XML format, so nothing here invents
# structure: every generated byte is a seed byte, except the few values swapped in (a tool's Subject, its
# column values and display name, a tool set's title, a column's name, type, choices or formula), and
# only where the seed visibly holds that value. What third-party notes say about a .btx (unverified): XML
# whose tool items hold a <Raw> element of hex (or base64) zlib data, inflating to a PDF annotation
# dictionary (/Subtype, /IT, /Subj ...). When anything does not read as expected, generation stops with a
# SeedError and the kit ships the seed verbatim, recording why in kit.json.

BTX_SEED, COLUMNS_SEED, PROFILE_SEED = SEED_FILES
# (file, tool set title, tools.json groups): the generated tool sets.
BTX_OUTPUTS = (
	("ilLumenate Runs.btx", "ilLumenate Runs", ("Runs", "Rooms")),
	("ilLumenate Fixtures.btx", "ilLumenate Fixtures", ("Fixtures",)),
	("ilLumenate Power and Controls.btx", "ilLumenate Power and Controls", ("Power and controls",)),
)
COLUMNS_OUTPUT = "ilLumenate columns.xml"
MAX_SEED_BYTES = 32 * 1024 * 1024
MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
MAX_XML_ELEMENTS = 200_000
COLUMN_TYPES = ("Text", "Number", "Choice", "Formula", "Date", "Checkmark")
SIMPLE_TYPES = ("Text", "Number", "Date", "Checkmark")
SUBJECT_FIELDS = ("subject", "subj")
NAME_FIELDS = ("name", "title", "displayname")
# PDF annotation subtypes (ISO 32000), to tell an annotation's /Subtype from an appearance's /Form.
ANNOTATION_SUBTYPES = frozenset(
	"Text Link FreeText Line Square Circle Polygon PolyLine Highlight Underline Squiggly StrikeOut "
	"Stamp Caret Ink Popup FileAttachment Sound Movie Widget Screen PrinterMark TrapNet Watermark 3D "
	"Redact".split()
)
# (Subtype, IT) of the measurement markups; a Count is whatever the seed's Count tool shows.
MARKUP_SHAPES = {
	("PolyLine", "PolyLineDimension"): "Polylength",
	("Line", "LineDimension"): "Length",
	("Polygon", "PolygonDimension"): "Area",
	("Square", None): "Rectangle",
}


class SeedError(ValueError):
	"""A seed this module cannot read, or derive from with certainty; the kit ships it verbatim."""


def _local(tag):
	"""An element or attribute name without its namespace (``{uri}`` or ``prefix:``)."""
	return str(tag).rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _apply(value, edits):
	"""``value`` (str or bytes) with ``(start, end, replacement)`` edits applied; overlaps refused."""
	out, index = [], 0
	for start, end, replacement in sorted(edits, key=lambda edit: (edit[0], edit[1])):
		if start < index:
			raise SeedError("two edits overlap in one seed item")
		out += [value[index:start], replacement]
		index = end
	out.append(value[index:])
	return value[:0].join(out)


def _whitespace_before(text, position):
	while position > 0 and text[position - 1] in " \t\r\n":
		position -= 1
	return position


# XML: parsed safely by xml.etree (no DOCTYPE or entities, size and element caps), and mapped onto the
# exact text so edits replace only the spans they mean to.

_XML_TOKEN = re.compile(
	r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<![^>]*>"
	r"|<(/?)([^\s/<>!?=\"']+)((?:\s+[^\s=/<>\"']+\s*=\s*(?:\"[^\"<]*\"|'[^'<]*'))*)\s*(/?)>",
	re.DOTALL,
)
_ATTRIBUTE = re.compile(r"(\s)([^\s=/<>\"']+)(\s*=\s*)(\"[^\"<]*\"|'[^'<]*')")


class Node:
	"""One element: its spans in the seed text and its xml.etree element."""

	__slots__ = ("children", "close_start", "element", "end", "open_end", "parent", "start", "tag")

	def __init__(self, tag, start, open_end, parent):
		self.tag, self.start, self.open_end, self.parent = tag, start, open_end, parent
		self.close_start = self.end = None
		self.children, self.element = [], None

	@property
	def name(self):
		return _local(self.tag).lower()


BOMS = (
	(codecs.BOM_UTF8, "utf-8"),
	(codecs.BOM_UTF16_LE, "utf-16-le"),
	(codecs.BOM_UTF16_BE, "utf-16-be"),
)


def _bom_codec(data):
	"""``(byte order mark, codec)`` when ``data`` starts with a UTF-8 or UTF-16 byte order mark."""
	return next(((bom, codec) for bom, codec in BOMS if data.startswith(bom)), None)


def _decode_xml(data, what):
	"""``(text, codec, byte order mark)`` of XML bytes, refusing anything that does not re-encode exactly."""
	if not isinstance(data, (bytes, bytearray)):
		raise SeedError(f"{what} is not bytes")
	data = bytes(data)
	if len(data) > MAX_SEED_BYTES:
		raise SeedError(f"{what} is {len(data)} bytes, over the {MAX_SEED_BYTES} byte cap")
	found = _bom_codec(data)
	if found:
		bom, codec = found
	else:
		bom = b""
		if data.startswith(b"<\x00"):
			codec = "utf-16-le"
		elif data.startswith(b"\x00<"):
			codec = "utf-16-be"
		else:
			declared = re.match(rb"\s*<\?xml[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']", data)
			codec = declared.group(1).decode("ascii") if declared else "utf-8"
	try:
		codec = codecs.lookup(codec).name
	except LookupError:
		raise SeedError(f"{what} declares an unknown encoding {codec!r}") from None
	if codec in ("utf-16", "utf-32") or codec.startswith("utf-32"):
		raise SeedError(f"{what} is {codec} without a byte order this module can tell")
	body = data[len(bom) :]
	try:
		text = body.decode(codec)
	except UnicodeDecodeError as exc:
		raise SeedError(f"{what} does not decode as {codec} ({exc.reason})") from None
	if text.encode(codec) != body:
		raise SeedError(f"{what} does not re-encode byte for byte as {codec}")
	return text, codec, bom


def _scan(text, what):
	"""Every element of ``text`` in document order, with spans."""
	nodes, stack = [], []
	for match in _XML_TOKEN.finditer(text):
		closing, tag, _attributes, empty = match.groups()
		if tag is None:
			continue
		if closing:
			if empty or not stack or stack[-1].tag != tag:
				raise SeedError(f"{what}: the elements could not be mapped onto the text")
			node = stack.pop()
			node.close_start, node.end = match.start(), match.end()
			continue
		parent = stack[-1] if stack else None
		if parent is None and nodes:
			raise SeedError(f"{what} has more than one root element")
		node = Node(tag, match.start(), match.end(), parent)
		if parent is not None:
			parent.children.append(node)
		nodes.append(node)
		if empty:
			node.close_start = node.end = match.end()
		else:
			stack.append(node)
	if stack or not nodes:
		raise SeedError(f"{what}: the elements could not be mapped onto the text")
	return nodes


class SeedXml:
	"""A seed XML file: safely parsed, with every element's exact span in the decoded text."""

	def __init__(self, data, what):
		self.what = what
		self.text, self.codec, self.bom = _decode_xml(data, what)
		if re.search(r"<!\s*(DOCTYPE|ENTITY)", self.text, re.IGNORECASE):
			raise SeedError(f"{what} has a DOCTYPE or ENTITY declaration, which is refused")
		try:
			root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", self.text, count=1))
		except ET.ParseError as exc:
			raise SeedError(f"{what} is not well-formed XML ({exc})") from None
		elements = list(root.iter())
		if len(elements) > MAX_XML_ELEMENTS:
			raise SeedError(f"{what} has more than {MAX_XML_ELEMENTS} elements")
		self.nodes = _scan(self.text, what)
		if [_local(node.tag) for node in self.nodes] != [_local(element.tag) for element in elements]:
			raise SeedError(f"{what}: the elements could not be mapped onto the text")
		for node, element in zip(self.nodes, elements, strict=True):
			node.element = element
		self.root = self.nodes[0]

	def raw(self, node):
		"""The text between an element's tags, exactly as written."""
		return self.text[node.open_end : node.close_start]

	def encode(self, text):
		return self.bom + text.encode(self.codec)


def _xml_text(value):
	return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xml_attribute(value, quote):
	escaped = _xml_text(value)
	return escaped.replace('"', "&quot;") if quote == '"' else escaped.replace("'", "&apos;")


def _set_attributes(start_tag, names, value):
	"""``start_tag`` with every attribute whose local name is in ``names`` set to ``value``."""

	def replace(match):
		if _local(match.group(2)).lower() not in names:
			return match.group(0)
		quote = match.group(4)[0]
		return match.group(1) + match.group(2) + match.group(3) + quote + _xml_attribute(value, quote) + quote

	return _ATTRIBUTE.sub(replace, start_tag)


# Payloads: hex or base64 text of zlib data, decoded and re-encoded exactly as the seed wrote it.

_HEX = re.compile(r"[0-9A-Fa-f]+")
_BASE64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")


class Payload:
	"""A decoded payload and how to write it back: encoding, hex case, zlib level, wrapping."""

	__slots__ = ("data", "encoding", "exact", "lead", "level", "trail", "upper", "wrap")

	def __init__(self, **values):
		for key, value in values.items():
			setattr(self, key, value)

	def describe(self):
		case = (" upper case" if self.upper else " lower case") if self.encoding == "hex" else ""
		match = "re-compresses byte for byte" if self.exact else "level from the zlib header"
		return f"{self.encoding}{case}, zlib level {self.level} ({match})"


def _zlib_header(raw):
	return (
		len(raw) >= 2
		and raw[0] & 0x0F == 8
		and raw[0] >> 4 <= 7
		and not raw[1] & 0x20
		and ((raw[0] << 8) | raw[1]) % 31 == 0
	)


def _inflate(raw):
	inflater = zlib.decompressobj()
	try:
		data = inflater.decompress(raw, MAX_PAYLOAD_BYTES)
	except zlib.error as exc:
		raise SeedError(f"a zlib payload does not inflate ({exc})") from None
	if inflater.unconsumed_tail:
		raise SeedError(f"a zlib payload inflates to over {MAX_PAYLOAD_BYTES} bytes")
	if not inflater.eof or inflater.unused_data:
		raise SeedError("a zlib payload is truncated or has trailing bytes")
	return data


def _zlib_level(raw, data):
	"""``(level, exact)``: the level that re-compresses ``data`` to ``raw``, else the header's level."""
	for level in (6, 9, 1, 2, 3, 4, 5, 7, 8, 0):
		if zlib.compress(data, level) == raw:
			return level, True
	return {0: 1, 1: 5, 2: 6, 3: 9}[raw[1] >> 6], False


def _wrap(stripped):
	"""``(width, separator)`` of a payload written over several lines, else None."""
	parts = re.split(r"(\s+)", stripped)
	chunks, separators = parts[0::2], parts[1::2]
	if not separators:
		return None
	width = len(chunks[0])
	if (
		len(set(separators)) != 1
		or any(len(chunk) != width for chunk in chunks[:-1])
		or len(chunks[-1]) > width
	):
		raise SeedError("a payload is wrapped over lines irregularly")
	return width, separators[0]


def decode_payload(text):
	"""A :class:`Payload` when ``text`` is hex or base64 of zlib data, else None.

	Raises :class:`SeedError` when the text plainly is one (a zlib header) but does not decode.
	"""
	if text is None or "<" in text or "&" in text:
		return None
	stripped = text.strip()
	compact = re.sub(r"\s+", "", stripped)
	if len(compact) < 8:
		return None
	candidates = []
	if _HEX.fullmatch(compact) and len(compact) % 2 == 0:
		candidates.append(("hex", bytes.fromhex(compact)))
	if _BASE64.fullmatch(compact) and len(compact) % 4 == 0:
		try:
			candidates.append(("base64", base64.b64decode(compact, validate=True)))
		except ValueError:
			pass
	for encoding, raw in candidates:
		if not _zlib_header(raw):
			continue
		try:
			data = _inflate(raw)
		except SeedError:
			if len(compact) >= 16 and raw[:1] == b"\x78":
				raise
			continue
		upper = None
		if encoding == "hex":
			if compact not in (compact.upper(), compact.lower()):
				raise SeedError("a hex payload mixes upper and lower case")
			upper = compact == compact.upper()
		level, exact = _zlib_level(raw, data)
		return Payload(
			encoding=encoding,
			upper=upper,
			data=data,
			level=level,
			exact=exact,
			lead=text[: len(text) - len(text.lstrip())],
			trail=text[len(text.rstrip()) :],
			wrap=_wrap(stripped),
		)
	return None


def encode_payload(payload, data):
	"""``data`` compressed and encoded exactly as ``payload`` was (same level, case, wrapping)."""
	raw = zlib.compress(data, payload.level)
	if payload.encoding == "hex":
		body = raw.hex().upper() if payload.upper else raw.hex()
	else:
		body = base64.b64encode(raw).decode("ascii")
	if payload.wrap:
		width, separator = payload.wrap
		body = separator.join(body[index : index + width] for index in range(0, len(body), width))
	return payload.lead + body + payload.trail


def _text_codec(data):
	"""``(byte order mark, codec)`` of a payload holding plain text, else None."""
	found = _bom_codec(data)
	if found:
		return found
	try:
		data.decode("utf-8")
	except UnicodeDecodeError:
		return None
	return b"", "utf-8"


def _set_text(doc, node, value):
	"""New content for a text element: escaped text, or a text payload re-encoded the same way.

	None when the element holds markup or a payload that is not plain text (left as in the seed).
	"""
	raw = doc.raw(node)
	if node.children or node.open_end == node.end or "<" in raw:
		return None
	payload = decode_payload(raw)
	if payload is None:
		return _xml_text(value)
	found = _text_codec(payload.data)
	if found is None:
		return None
	bom, codec = found
	return encode_payload(payload, bom + str(value).encode(codec))


# PDF strings inside a decoded tool: (literal) or <hex>, PDF text encoding (PDFDocEncoding or UTF-16BE).

_PDF_ESCAPES = {ord("n"): b"\n", ord("r"): b"\r", ord("t"): b"\t", ord("b"): b"\b", ord("f"): b"\f"}
_SUBJ_KEY = re.compile(rb"/Subj(?![A-Za-z0-9#._-])\s*")
_SUBTYPE_KEY = re.compile(rb"/Subtype\s*/([A-Za-z0-9]+)")
_IT_KEY = re.compile(rb"/IT\s*/([A-Za-z0-9]+)")


def _pdf_string_end(data, position):
	"""The end offset of the PDF string token at ``position``, else None."""
	if data[position : position + 1] == b"(":
		depth, index = 0, position
		while index < len(data):
			byte = data[index]
			if byte == 0x5C:
				index += 2
				continue
			if byte == 0x28:
				depth += 1
			elif byte == 0x29:
				depth -= 1
				if depth == 0:
					return index + 1
			index += 1
		return None
	if data[position : position + 1] == b"<" and data[position + 1 : position + 2] != b"<":
		end = data.find(b">", position)
		if end > 0 and re.fullmatch(rb"[0-9A-Fa-f\s]*", data[position + 1 : end]):
			return end + 1
	return None


def _pdf_string_bytes(token):
	"""The bytes a PDF string token holds (escapes, octal codes and line continuations resolved)."""
	if token.startswith(b"<"):
		digits = re.sub(rb"\s+", b"", token[1:-1])
		return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode("ascii"))
	body, out, index = token[1:-1], bytearray(), 0
	while index < len(body):
		byte = body[index]
		if byte == 0x5C and index + 1 < len(body):
			following = body[index + 1]
			octal = re.match(rb"[0-7]{1,3}", body[index + 1 : index + 4])
			if octal:
				out.append(int(octal.group(0), 8) & 0xFF)
				index += 1 + len(octal.group(0))
			elif following in (0x0D, 0x0A):
				index += 3 if body[index + 1 : index + 3] == b"\r\n" else 2
			else:
				out += _PDF_ESCAPES.get(following, bytes([following]))
				index += 2
			continue
		if byte == 0x0D:
			out.append(0x0A)
			index += 2 if body[index + 1 : index + 2] == b"\n" else 1
			continue
		out.append(byte)
		index += 1
	return bytes(out)


def pdf_text(token):
	"""The text of a PDF string token."""
	raw = _pdf_string_bytes(token)
	if raw.startswith(codecs.BOM_UTF16_BE):
		return raw[2:].decode("utf-16-be", errors="replace")
	if raw.startswith(codecs.BOM_UTF8):
		return raw[3:].decode("utf-8", errors="replace")
	return raw.decode("latin-1")


def pdf_string(text, form="literal", upper=False):
	"""``text`` as a PDF string token: ASCII as is, anything else UTF-16BE with a byte order mark.

	A literal escapes backslashes and parentheses and writes bytes outside printable ASCII as octal.
	"""
	text = str(text)
	raw = text.encode("ascii") if text.isascii() else codecs.BOM_UTF16_BE + text.encode("utf-16-be")
	if form == "hex":
		digits = raw.hex()
		return ("<" + (digits.upper() if upper else digits) + ">").encode("ascii")
	out = bytearray(b"(")
	for byte in raw:
		if byte in b"()\\":
			out += b"\\" + bytes([byte])
		elif 0x20 <= byte < 0x7F:
			out.append(byte)
		else:
			out += b"\\%03o" % byte
	return bytes(out + b")")


def _token_form(token):
	"""``(form, upper)`` of a PDF string token, to write a new value the same way."""
	if token.startswith(b"<"):
		return "hex", not re.search(rb"[a-f]", token)
	return "literal", False


def _subject_spans(data):
	"""Spans of the string after every ``/Subj`` key."""
	spans = []
	for match in _SUBJ_KEY.finditer(data):
		end = _pdf_string_end(data, match.end())
		if end:
			spans.append((match.end(), end))
	return spans


def _column_name_forms(name):
	raw = name.encode("ascii") if name.isascii() else codecs.BOM_UTF16_BE + name.encode("utf-16-be")
	forms = {pdf_string(name), pdf_string(name, "hex"), pdf_string(name, "hex", upper=True)}
	if name.isascii() and name.count("(") == name.count(")"):
		forms.add(b"(" + raw.replace(b"\\", b"\\\\") + b")")
	return sorted(forms)


def _column_value_spans(data, names):
	"""``{column: [span]}``: the PDF string right after each place a column name is a whole PDF string."""
	found = {}
	for name in names:
		for form in _column_name_forms(name):
			start = data.find(form)
			while start >= 0:
				whole = data[start - 1 : start] != b"\\" and _pdf_string_end(data, start) == start + len(form)
				if whole:
					value = start + len(form)
					while value < len(data) and data[value] in b" \t\r\n\f\x00":
						value += 1
					end = _pdf_string_end(data, value)
					if end:
						found.setdefault(name, []).append((value, end))
				start = data.find(form, start + 1)
	return found


def column_text(value):
	"""A tool column value as Revu shows it: whole numbers without ``.0``; nothing as empty."""
	if value is None:
		return ""
	if isinstance(value, float) and value.is_integer():
		return str(int(value))
	return str(value)


def _subtype_and_it(data):
	subtype = next(
		(value.decode() for value in _SUBTYPE_KEY.findall(data) if value.decode() in ANNOTATION_SUBTYPES),
		None,
	)
	it = _IT_KEY.search(data)
	return subtype, it.group(1).decode() if it else None


def subject_kind(subject, conventions):
	"""The conventions kind a seed tool's Subject names: a full match, else the pattern's fixed prefix."""
	kind, _values = parse_subject(subject, conventions)
	if kind:
		return kind
	text = normalize_subject(subject).lower()
	for row in conventions["subjects"]:
		literal = re.split(r"[<\[]", row["pattern"])[0].strip().lower()
		if literal and (text == literal or text.startswith(literal + " ")):
			return row["kind"]
	return None


# The Tool Set.


class SeedItem:
	"""One tool in the seed .btx: its element, payloads, Subject and markup."""

	__slots__ = ("it", "kind", "markup", "node", "payloads", "subject", "subtype", "usable")

	def __init__(self, **values):
		for key, value in values.items():
			setattr(self, key, value)

	def summary(self):
		return {
			"subject": self.subject,
			"kind": self.kind,
			"markup": self.markup,
			"subtype": self.subtype,
			"it": self.it,
		}


def _item_fields(item_node, names, payloads=()):
	"""Direct text children of an item whose local name is in ``names`` (never a payload holder)."""
	return [
		child
		for child in item_node.children
		if child.name in names
		and not child.children
		and all(child is not node for node, _payload in payloads)
	]


def btx_seed_items(doc, conventions):
	"""The tool items of a seed Tool Set, in order: elements holding a zlib-compressed annotation."""
	holders = {}
	for node in doc.nodes:
		if node.children or node.parent is None:
			continue
		payload = decode_payload(doc.raw(node))
		if payload is not None and _subtype_and_it(payload.data)[0]:
			holders.setdefault(node.parent, []).append((node, payload))
	if not holders:
		raise SeedError(f"{doc.what} has no tool item (an element holding a zlib-compressed annotation)")
	if len({node.parent for node in holders}) != 1:
		raise SeedError(f"the tool items in {doc.what} do not share one parent element")
	items = []
	for node in sorted(holders, key=lambda node: node.start):
		payloads = holders[node]
		subject, has_slot = None, False
		for _child, payload in payloads:
			spans = _subject_spans(payload.data)
			has_slot = has_slot or bool(spans)
			if spans and subject is None:
				start, end = spans[0]
				subject = pdf_text(payload.data[start:end])
		fields = _item_fields(node, SUBJECT_FIELDS, payloads)
		attributes = [
			value for key, value in node.element.attrib.items() if _local(key).lower() in SUBJECT_FIELDS
		]
		if subject is None:
			subject = next(iter([*(field.element.text or "" for field in fields), *attributes]), None)
		has_slot = has_slot or bool(fields) or bool(attributes)
		subtype, it = _subtype_and_it(payloads[0][1].data)
		items.append(
			SeedItem(
				node=node,
				payloads=payloads,
				subject=subject,
				kind=None,
				markup=MARKUP_SHAPES.get((subtype, it)),
				subtype=subtype,
				it=it,
				usable=has_slot,
			)
		)
	_classify(items, conventions)
	return items


def _classify(items, conventions):
	"""Each item's kind (from its Subject) and markup (its shape; a Count by what the seed's Count shows)."""
	markups = {row["kind"]: row["markups"] for row in conventions["subjects"]}
	count_shapes = set()
	for item in items:
		kind = subject_kind(item.subject, conventions) if item.subject else None
		allowed = markups.get(kind) or []
		if kind and item.markup in allowed:
			item.kind = kind
		elif kind and item.markup is None and allowed == ["Count"]:
			item.kind, item.markup = kind, "Count"
			count_shapes.add((item.subtype, item.it))
	for item in items:
		if item.markup is None and (item.subtype, item.it) in count_shapes:
			item.markup = "Count"


def _template(items, tool, conventions):
	"""The seed item a tool is cloned from: same kind and markup, else the same markup, else None."""
	allowed = next(row["markups"] for row in conventions["subjects"] if row["kind"] == tool["kind"])
	usable = [item for item in items if item.usable]
	for markup in allowed:
		for item in usable:
			if item.kind == tool["kind"] and item.markup == markup:
				return item
	for markup in allowed:
		for item in usable:
			if item.markup == markup:
				return item
	return None


def _render_item(doc, item, tool, column_names):
	"""``(text, columns written)``: the seed item's text with the tool's Subject, values and name."""
	edits, written = [], set()
	subject, columns = tool["subject"], tool.get("columns") or {}
	for node, payload in item.payloads:
		data = payload.data
		changes = [
			(start, end, pdf_string(subject, *_token_form(data[start:end])))
			for start, end in _subject_spans(data)
		]
		for name, spans in _column_value_spans(data, column_names).items():
			value = column_text(columns.get(name))
			changes += [
				(start, end, pdf_string(value, *_token_form(data[start:end]))) for start, end in spans
			]
			written.add(name)
		if changes:
			edits.append((node.open_end, node.close_start, encode_payload(payload, _apply(data, changes))))
	for fields, value in (
		(_item_fields(item.node, SUBJECT_FIELDS, item.payloads), subject),
		(_item_fields(item.node, NAME_FIELDS, item.payloads), tool.get("name")),
	):
		for field in fields:
			content = _set_text(doc, field, value) if value is not None else None
			if content is not None:
				edits.append((field.open_end, field.close_start, content))
	start_tag = doc.text[item.node.start : item.node.open_end]
	changed = _set_attributes(start_tag, SUBJECT_FIELDS, subject)
	if changed != start_tag:
		edits.append((item.node.start, item.node.open_end, changed))
	base = item.node.start
	text = _apply(
		doc.text[base : item.node.end], [(start - base, end - base, new) for start, end, new in edits]
	)
	return text, written


def _title_node(doc, items):
	"""The Tool Set's title element: a plain ``Title`` beside the items or under the root."""
	item_nodes = [item.node for item in items]
	parent = items[0].node.parent
	candidates = parent.children + (doc.root.children if parent is not doc.root else [])
	return next(
		(
			node
			for node in candidates
			if node.name == "title" and not node.children and all(node is not other for other in item_nodes)
		),
		None,
	)


def _render_btx(doc, items, tools, title, conventions):
	"""``(bytes or None, report)``: one Tool Set of ``tools``, each cloned from its seed item."""
	column_names = [column["name"] for column in conventions["columns"]]
	rendered, subjects, skipped, written = [], [], [], set()
	for tool in tools:
		template = _template(items, tool, conventions)
		if template is None:
			skipped.append({"subject": tool["subject"], "kind": tool["kind"], "markup": tool["markup"]})
			continue
		text, columns = _render_item(doc, template, tool, column_names)
		rendered.append(text)
		subjects.append(tool["subject"])
		written |= columns
	report = {"tools": len(rendered), "title": None, "skipped": skipped, "columns_written": sorted(written)}
	if not rendered:
		return None, report
	text = doc.text
	first = items[0].node
	gap_from = items[1].node.start if len(items) > 1 else first.start
	separator = text[_whitespace_before(text, gap_from) : gap_from]
	edits = [(first.start, first.end, separator.join(rendered))]
	edits += [(_whitespace_before(text, item.node.start), item.node.end, "") for item in items[1:]]
	title_node = _title_node(doc, items) if title else None
	if title_node is not None:
		content = _set_text(doc, title_node, title)
		if content is not None:
			edits.append((title_node.open_end, title_node.close_start, content))
			report["title"] = title
	data = doc.encode(_apply(text, edits))
	# Read the result back as the seed was read: the same items, with the tools' Subjects.
	check = btx_seed_items(SeedXml(data, doc.what), conventions)
	if [item.subject for item in check] != subjects:
		raise SeedError("a generated tool set does not read back with the tools' Subjects")
	return data, report


def _load_conventions(conventions):
	return conventions if conventions is not None else json.loads(CONVENTIONS.read_text(encoding="utf-8"))


def _tool_rows(tools):
	return tools.get("tools") or [] if isinstance(tools, dict) else list(tools or [])


def btx_from_seed(seed_bytes, tools, conventions=None, title=None):
	"""One Tool Set (``.btx`` bytes) holding ``tools`` (tools.json rows), derived from a Revu-exported seed.

	Every tool is a copy of the seed tool of its kind (by Subject, else by markup) with its Subject, its
	column values (where the seed tool visibly carries them) and its display name replaced; the tool set
	title is set when the seed has one. Raises :class:`SeedError` when the seed cannot be read with
	certainty or no tool has a seed tool to copy.
	"""
	conventions = _load_conventions(conventions)
	doc = SeedXml(seed_bytes, BTX_SEED)
	data, _report = _render_btx(doc, btx_seed_items(doc, conventions), _tool_rows(tools), title, conventions)
	if data is None:
		raise SeedError("no tool has a seed tool of its markup to copy")
	return data


def btx_tool_sets(seed_bytes, tools, conventions=None):
	"""``({file: bytes}, report)``: the Runs, Fixtures and Power and Controls tool sets (:data:`BTX_OUTPUTS`).

	Raises :class:`SeedError` when anything in the seed does not read as expected; then no tool set is made.
	"""
	conventions = _load_conventions(conventions)
	rows = _tool_rows(tools)
	doc = SeedXml(seed_bytes, BTX_SEED)
	items = btx_seed_items(doc, conventions)
	files, parts, skipped, written = {}, {}, [], set()
	for name, title, groups in BTX_OUTPUTS:
		data, part = _render_btx(
			doc, items, [row for row in rows if row["group"] in groups], title, conventions
		)
		skipped += part["skipped"]
		written |= set(part["columns_written"])
		if data is not None:
			files[name] = data
			parts[name] = {"tools": part["tools"], "title": part["title"]}
	if not files:
		raise SeedError("no tool has a seed tool of its markup to copy")
	return files, {
		"seed": BTX_SEED,
		"generated": True,
		"files": parts,
		"seed_items": [item.summary() for item in items],
		"xml_encoding": doc.codec + (" with byte order mark" if doc.bom else ""),
		"payloads": sorted({payload.describe() for item in items for _node, payload in item.payloads}),
		"columns_written": sorted(written),
		# Copies of one seed tool share its annotation name (/NM), if it has one: for the user to confirm.
		"shared_nm": any(
			re.search(rb"/NM\s*[(<]", payload.data) for item in items for _n, payload in item.payloads
		),
		"missing_kinds": sorted({row["markup"] for row in skipped}),
		"skipped": skipped,
	}


# The custom column set.


def _column_sites(doc, wanted):
	"""``{column: (column element, (where, key))}`` for each conventions column the XML names."""
	sites, claimed = {}, {}
	for node in doc.nodes:
		values = [(("attr", key), value) for key, value in node.element.attrib.items()]
		if not node.children and node.parent is not None:
			values.append((("child", node.tag), node.element.text))
		for site, value in values:
			name = wanted.get(normalize_subject(value).lower())
			if name and name not in sites:
				column = node if site[0] == "attr" else node.parent
				if any(column is other for other in claimed.values()):
					raise SeedError(f"one element of {doc.what} names two conventions columns")
				sites[name], claimed[name] = (column, site), column
	return sites


def _field_value(node, site):
	where, key = site[0], site[1]
	if where == "attr":
		return node.element.attrib.get(key)
	matches = [child for child in node.children if child.tag == key and not child.children]
	index = site[2] if len(site) > 2 else 0
	return (matches[index].element.text or "") if index < len(matches) else None


def _fields(doc, node, skip):
	"""``{site: value}`` of a column element's attributes and children, leaving out ``skip`` sites."""
	fields, seen = {}, {}
	for key, value in node.element.attrib.items():
		fields[("attr", key)] = value
	for child in node.children:
		if any(child is other for other in skip.get("nodes", [])):
			continue
		index = seen[child.tag] = seen.get(child.tag, -1) + 1
		if child.children:
			fields[("node", child.tag, index)] = doc.text[child.start : child.end]
		else:
			fields[("child", child.tag, index)] = child.element.text or ""
	for site in skip.get("sites", []):
		fields.pop(site if len(site) > 2 or site[0] == "attr" else (*site, 0), None)
	return fields


def _type_site(doc, node, type_name):
	"""The attribute or child whose value is the column's conventions type (any case), else None."""
	found = [
		site
		for site, value in _fields(doc, node, {}).items()
		if site[0] != "node" and str(value).strip().lower() == type_name.lower()
	]
	return found[0] if len(found) == 1 else None


def _choice_site(node, choices):
	"""``(container, item tag, (where, key), items)`` where a column lists its choices, else None."""
	for container in (node, *node.children):
		tags = []
		for child in container.children:
			if child.tag not in tags:
				tags.append(child.tag)
		for tag in tags:
			kids = [child for child in container.children if child.tag == tag]
			if any(kid.children for kid in kids):
				continue
			first, last = container.children.index(kids[0]), container.children.index(kids[-1])
			if last - first + 1 != len(kids):
				continue
			if [normalize_subject(kid.element.text) for kid in kids] == list(choices):
				return container, tag, ("text", None), kids
			for key in kids[0].element.attrib:
				if [kid.element.attrib.get(key) for kid in kids] == list(choices):
					return container, tag, ("attr", key), kids
	return None


def _formula_site(doc, node, formula):
	found = [
		site
		for site, value in _fields(doc, node, {}).items()
		if site[0] != "node" and str(value).strip() == formula
	]
	return found[0] if len(found) == 1 else None


_ID_NAME = re.compile(r"(?:^|[a-z0-9_.-])(?:Id|ID|Guid|GUID|Uid|UID|Index)$|^(?:id|guid|uid|index)$")
_GUID = re.compile(r"\{?[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}?")


def _set_field(doc, node, site, value):
	"""``(start, end, text)`` that sets one attribute or text child of ``node`` to ``value``."""
	if site[0] == "attr":
		matches = [
			match
			for match in _ATTRIBUTE.finditer(doc.text, node.start, node.open_end)
			if _local(match.group(2)) == _local(site[1])
		]
		if len(matches) != 1:
			raise SeedError(f"the {_local(site[1])} attribute could not be found in {doc.what}")
		match = matches[0]
		quote = match.group(4)[0]
		return match.start(4), match.end(4), quote + _xml_attribute(value, quote) + quote
	kids = [child for child in node.children if child.tag == site[1] and not child.children]
	child = kids[site[2] if len(site) > 2 else 0]
	if child.open_end == child.end:
		raise SeedError(f"the {_local(site[1])} element of {doc.what} is empty, so its place is unknown")
	return child.open_end, child.close_start, _xml_text(value)


def _styled(seed_value, value):
	"""``value`` in the letter case the seed writes its type values in."""
	seed_value = str(seed_value).strip()
	if seed_value.isupper():
		return value.upper()
	if seed_value.islower():
		return value.lower()
	return value


class _Column:
	"""A seed column element and where its parts are."""

	def __init__(self, doc, node, definition, name_site):
		self.node, self.definition = node, definition
		self.type_site = _type_site(doc, node, definition["type"])
		self.choices = (
			_choice_site(node, definition.get("choices") or []) if definition.get("choices") else None
		)
		self.formula_site = (
			_formula_site(doc, node, definition["formula"]) if definition.get("formula") else None
		)
		skip_nodes = []
		if self.choices:
			container = self.choices[0]
			skip_nodes = list(self.choices[3]) if container is node else [container]
		sites = [name_site] + [site for site in (self.type_site, self.formula_site) if site]
		self.fields = _fields(doc, node, {"nodes": skip_nodes, "sites": sites})


def _render_column(doc, template, definition, name_site, type_site, type_value):
	"""A copy of a seed column element as ``definition`` (name, type, formula, choices)."""
	node, edits = template.node, [_set_field(doc, template.node, name_site, definition["name"])]
	if type_value is not None:
		edits.append(_set_field(doc, node, type_site, type_value))
	if definition.get("formula"):
		edits.append(_set_field(doc, node, template.formula_site, definition["formula"]))
	if definition.get("choices"):
		_container, _tag, (where, key), kids = template.choices
		first, last = kids[0], kids[-1]
		item = doc.text[first.start : first.end]
		gap = doc.text[_whitespace_before(doc.text, kids[1].start) : kids[1].start] if len(kids) > 1 else ""
		rendered = []
		for choice in definition["choices"]:
			if where == "text":
				if first.open_end == first.end:
					raise SeedError("a seed choice item is empty, so where its text goes is unknown")
				rendered.append(
					item[: first.open_end - first.start]
					+ _xml_text(choice)
					+ item[first.close_start - first.start :]
				)
			else:
				rendered.append(_set_attributes(item, (_local(key).lower(),), choice))
		edits.append((first.start, last.end, gap.join(rendered)))
	base = node.start
	return _apply(doc.text[base : node.end], [(start - base, end - base, text) for start, end, text in edits])


def _column_plan(doc, conventions):
	"""``(edits, details)``: the column copies to insert and the report; raises :class:`SeedError`."""
	definitions = {column["name"]: column for column in conventions["columns"]}
	wanted = {normalize_subject(name).lower(): name for name in definitions}
	sites = _column_sites(doc, wanted)
	order = [column["name"] for column in conventions["columns"]]
	details = {
		"found": [name for name in order if name in sites],
		"missing": [name for name in order if name not in sites],
		"extra": [],
		"added": [],
		"not_added": [],
		"type_mismatch": [],
	}
	if not sites:
		details["reason"] = f"{doc.what} names no conventions column, so there is no column element to copy"
		return [], details
	nodes = [node for node, _site in sites.values()]
	name_sites = {site for _node, site in sites.values()}
	if (
		len({id(node.parent) for node in nodes}) != 1
		or len({node.tag for node in nodes}) != 1
		or len(name_sites) != 1
	):
		raise SeedError(f"the column names in {doc.what} sit in different structures")
	name_site = name_sites.pop()
	parent, tag = nodes[0].parent, nodes[0].tag
	if parent is None:
		raise SeedError(f"the column names in {doc.what} are on its root element")
	siblings = [child for child in parent.children if child.tag == tag]
	for sibling in siblings:
		value = _field_value(sibling, name_site)
		if value is None or normalize_subject(value).lower() not in wanted:
			details["extra"].append(normalize_subject(value) if value is not None else "(no name)")
	columns = [_Column(doc, sites[name][0], definitions[name], name_site) for name in details["found"]]
	# The type field: the same attribute or child on every column, holding a known type name.
	type_sites = {column.type_site for column in columns if column.type_site}
	type_site = type_sites.pop() if len(type_sites) == 1 else None
	if type_site:
		for column in columns:
			value = str(_field_value(column.node, type_site) or "").strip()
			if value.lower() not in {name.lower() for name in COLUMN_TYPES}:
				type_site = None
				break
			if value.lower() != column.definition["type"].lower():
				details["type_mismatch"].append({"column": column.definition["name"], "seed": value})
	# A field that differs between seed columns of one type (an id, a position) is per column: unknown,
	# so a column carrying one is never copied. So is one that looks like an id.
	unknown = {}
	for column in columns:
		same = [other for other in columns if other.definition["type"] == column.definition["type"]]
		varying = {
			site
			for other in same
			for site in set(column.fields) | set(other.fields)
			if column.fields.get(site) != other.fields.get(site)
		}
		varying |= {
			site
			for site, value in column.fields.items()
			if _GUID.fullmatch(str(value).strip()) or _ID_NAME.search(_local(site[1]))
		}
		unknown[column.definition["name"]] = sorted(_local(site[1]) for site in varying - {type_site})
	clones = []
	for name in details["missing"]:
		definition = definitions[name]
		column_type = definition["type"]
		ready = [column for column in columns if not unknown[column.definition["name"]]]
		same = [
			column
			for column in ready
			if column.definition["type"] == column_type
			and (not definition.get("choices") or column.choices)
			and (not definition.get("formula") or column.formula_site)
		]
		template, type_value = (same[0], None) if same else (None, None)
		if template is None and column_type in SIMPLE_TYPES and type_site:
			simple = [column for column in ready if column.definition["type"] in SIMPLE_TYPES]
			if simple:
				template = simple[0]
				type_value = _styled(_field_value(template.node, type_site), column_type)
		if template is None:
			if column_type == "Choice":
				reason = "no seed Choice column shows where its choices go"
			elif column_type == "Formula":
				reason = "no seed Formula column shows where its formula goes"
			else:
				reason = f"no seed {column_type} column to copy, and no recognisable type field to set"
			blocked = sorted({field for fields in unknown.values() for field in fields})
			if blocked:
				reason += f" (seed columns carry per-column fields: {', '.join(blocked)})"
			details["not_added"].append({"column": name, "type": column_type, "reason": reason})
			continue
		clones.append(_render_column(doc, template, definition, name_site, type_site, type_value))
		details["added"].append(name)
	edits = []
	if clones:
		last = siblings[-1]
		gap = doc.text[_whitespace_before(doc.text, last.start) : last.start]
		edits.append((last.end, last.end, "".join(gap + clone for clone in clones)))
	return edits, details


def columns_xml_from_seed(seed_xml_bytes, conventions):
	"""``(bytes, report)``: the Revu-exported column set with the conventions columns it lacks added.

	A missing column is a copy of a seed column of the same type (or, for Text, Number, Date and
	Checkmark, of another simple column when the seed shows a recognisable type field), with its name
	set, and its choices or formula only where the seed shows them. Anything uncertain is reported, not
	made: then the bytes are the seed's, unchanged, and ``report["generated"]`` is false.
	"""
	report = {"seed": COLUMNS_SEED, "generated": False, "missing": None}
	try:
		doc = SeedXml(seed_xml_bytes, COLUMNS_SEED)
		edits, details = _column_plan(doc, conventions)
		report.update(details)
		if not edits:
			if not details["missing"]:
				report["reason"] = f"{COLUMNS_SEED} already has every conventions column"
			report.setdefault("reason", "no missing column could be copied from a seed column")
			return bytes(seed_xml_bytes), report
		data = doc.encode(_apply(doc.text, edits))
		check = _column_sites(
			SeedXml(data, COLUMNS_SEED), {name.lower(): name for name in details["found"] + details["added"]}
		)
		if len(check) != len(details["found"]) + len(details["added"]):
			raise SeedError("the generated column set does not read back with every column")
	except SeedError as exc:
		report.update({"generated": False, "added": [], "reason": str(exc)})
		return bytes(seed_xml_bytes), report
	report["generated"] = True
	return data, report


def derive_from_seeds(seeds, tools, conventions):
	"""``({file: bytes}, {"btx": report, "columns_xml": report})``: the files derived from the seeds.

	A seed that cannot be derived from is still in the kit verbatim (:func:`seed_files`); the report says
	why. Never raises for a bad seed.
	"""
	derived = {}
	if BTX_SEED in seeds:
		try:
			generated, btx = btx_tool_sets(seeds[BTX_SEED], tools, conventions)
		except (ValueError, LookupError, zlib.error, ET.ParseError) as exc:
			generated, btx = {}, {"seed": BTX_SEED, "generated": False, "reason": str(exc)}
		derived.update(generated)
	else:
		btx = {"seed": None, "generated": False, "reason": f"no {BTX_SEED} in the seed folder"}
	if COLUMNS_SEED in seeds:
		try:
			data, columns = columns_xml_from_seed(seeds[COLUMNS_SEED], conventions)
		except (ValueError, LookupError, zlib.error, ET.ParseError) as exc:
			data, columns = (
				None,
				{"seed": COLUMNS_SEED, "generated": False, "missing": None, "reason": str(exc)},
			)
		if columns["generated"]:
			derived[COLUMNS_OUTPUT] = data
	else:
		columns = {
			"seed": None,
			"generated": False,
			"missing": None,
			"reason": f"no {COLUMNS_SEED} in the seed folder",
		}
	return derived, {"btx": btx, "columns_xml": columns}


def build_kit(catalog_payload, symbols, conventions, seed_dir=None, registry=None, symbols_pdf=None):
	"""``{file name: bytes}``: the Bluebeam kit for one CAD catalog (see the module docstring).

	``registry`` is the parity registry (``tools/parity/features.json``) when there is one; it is copied as
	``parity-features.json``. ``symbols_pdf`` defaults to the committed ``ilLumenate-lighting-symbols.pdf``.
	"""
	result = build_tools(catalog_payload, symbols, conventions)
	payload = catalog_payload or {}
	catalog_hash = str(payload.get("hash") or "")
	tools_doc = {
		"schema": TOOLS_SCHEMA,
		"kit_version": conventions.get("kit_version"),
		"catalog_hash": catalog_hash,
		"tools": result["tools"],
		"needs_code": result["needs_code"],
		"duplicates": result["duplicates"],
		"skipped": result["skipped"],
	}
	files = {
		"tools.json": dump_json(tools_doc),
		"tools.csv": tools_csv(result["tools"]),
		"columns.md": columns_md(conventions).encode("utf-8"),
		"conventions.json": dump_json(conventions),
		"ilLumenate-lighting-symbols.pdf": symbols_pdf
		if symbols_pdf is not None
		else SYMBOLS_PDF.read_bytes(),
	}
	for column in conventions["columns"]:
		if column.get("type") == "Choice":
			files[choice_file(column["name"])] = choice_csv(column.get("choices") or [])
	if registry is not None:
		files["parity-features.json"] = dump_json(registry)
	seeds = seed_files(seed_dir)
	files.update(seeds)
	derived, reports = derive_from_seeds(seeds, result["tools"], conventions)
	files.update(derived)
	counts = {group: sum(1 for row in result["tools"] if row["group"] == group) for group in GROUPS}
	kit = {
		"schema": KIT_SCHEMA,
		"kit_version": conventions.get("kit_version"),
		"conventions": conventions.get("schema"),
		"symbols": symbols.get("schema"),
		"catalog_hash": catalog_hash,
		"catalog_schema": payload.get("schema"),
		"snapshot_hash": payload.get("snapshot_hash"),
		# When the catalog the kit was made from was generated (the kit itself carries no clock).
		"generated_at": payload.get("generated_at"),
		"counts": {
			"tools": len(result["tools"]),
			**{group.lower().replace(" ", "_"): count for group, count in counts.items()},
			"symbols": len(symbols.get("symbols") or []),
			"columns": len(conventions["columns"]),
			"choice_lists": sum(1 for column in conventions["columns"] if column.get("type") == "Choice"),
			"presets_needing_a_code": len(result["needs_code"]),
		},
		"seed_files": sorted(seeds),
		"derived_files": sorted(derived),
		**reports,
	}
	files["README.pdf"] = readme_pdf(kit, tools_doc, conventions, sorted(seeds), registry is not None)
	kit["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
	files["kit.json"] = dump_json(kit)
	for name in ("tools.json", "kit.json", "conventions.json", "parity-features.json"):
		if name in files:
			found = cad_catalog.forbidden_keys(json.loads(files[name]))
			if found:
				raise ValueError(f"Bluebeam kit {name} carries forbidden keys: {', '.join(sorted(found))}")
	return files


def zip_name(catalog_payload):
	return f"ilLumenate-bluebeam-{str((catalog_payload or {}).get('hash') or '')[:8]}.zip"


def member_order(names):
	"""README.pdf first, then the rest in name order."""
	return sorted(names, key=lambda name: (name != "README.pdf", name))


def kit_zip(catalog_payload, symbols, conventions, seed_dir=None, registry=None, symbols_pdf=None):
	"""``(zip name, zip bytes)`` with a fixed member order and timestamp."""
	files = build_kit(catalog_payload, symbols, conventions, seed_dir, registry, symbols_pdf)
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		for name in member_order(files):
			info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
			info.compress_type = zipfile.ZIP_DEFLATED
			info.create_system = 3
			info.external_attr = 0o644 << 16
			archive.writestr(info, files[name])
	return zip_name(catalog_payload), buffer.getvalue()


def repo_inputs():
	"""The committed inputs: ``{symbols, conventions, seed_dir, registry}`` for :func:`kit_zip`."""
	return {
		"symbols": json.loads(SYMBOLS.read_text(encoding="utf-8")),
		"conventions": json.loads(CONVENTIONS.read_text(encoding="utf-8")),
		"seed_dir": SEED_DIR,
		"registry": json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.is_file() else None,
	}


# --- README.pdf ----------------------------------------------------------------------------------


def columns_step(report, seeds):
	"""The README's custom-columns step for what the kit holds."""
	if COLUMNS_SEED not in seeds:
		return (
			"Custom columns: in Revu's Markups list open Manage Columns and add each column listed under "
			"Custom columns below, with exactly that name and type. For a Choice column, import its list from "
			"the choices folder (one item per line, column A). Type each Formula exactly as written."
		)
	by_hand = [row["column"] for row in report.get("not_added") or []]
	if report.get("generated"):
		step = (
			f"Custom columns: import {COLUMNS_OUTPUT} in Manage Columns. It is columns.xml (exported from "
			f"Revu, also in this kit) with the columns it lacked ({', '.join(report['added'])}) added as "
			"copies of its own columns. If Revu refuses it, import columns.xml and add those columns by hand."
		)
	else:
		step = "Custom columns: columns.xml (exported from Revu) is in this kit; import it in Manage Columns."
		by_hand = report.get("missing") or []
	if by_hand:
		step += (
			f" Then add these columns by hand, as listed under Custom columns below: {', '.join(by_hand)}."
		)
	return step


def tools_step(report, seeds):
	"""The README's tools step for what the kit holds."""
	if BTX_SEED not in seeds:
		return (
			"Tools: make each tool in tools.csv (also listed below). Draw the markup shown (Polylength, "
			"Count, Area...), set its Subject exactly as listed, its colour, and the column values listed "
			"(ilL Kind, ilL Style, ilL W-ft, ilL Max run (ft)...), then right-click it and Add to Tool Chest, "
			"in one tool set named ilLumenate."
		)
	if not report.get("generated"):
		return (
			f"Tools: {BTX_SEED} (exported from Revu) is in this kit; import it into the Tool Chest "
			"(Manage Tool Sets). Then add any tool from tools.csv the tool set does not have yet."
		)
	names = [name for name, _title, _groups in BTX_OUTPUTS if name in (report.get("files") or {})]
	step = (
		f"Tools: in Revu use Tool Chest > Manage Tool Sets > Import for {', '.join(names)}. They were "
		f"derived from the Revu-exported seed tool set {BTX_SEED} (also in this kit): each tool is a copy of "
		"a seed tool of the same markup with its Subject, name and column values replaced, so it looks like "
		f"that seed tool. If Revu refuses one, import {BTX_SEED} instead and add the tools in tools.csv by hand."
	)
	if report.get("missing_kinds"):
		step += (
			f" The seed has no {' or '.join(report['missing_kinds'])} tool, so {len(report['skipped'])} tools "
			"are not in these tool sets (kit.json lists them under btx.skipped): make them by hand from tools.csv."
		)
	return step


def readme_pdf(kit, tools_doc, conventions, seeds, has_registry=False):
	document = simple_pdf.Document(title="ilLumenate Bluebeam kit")
	flow = simple_pdf.Flow(
		document, footer=f"ilLumenate Bluebeam kit {kit['kit_version']} - page {{page}} of {{pages}}"
	)
	tools = tools_doc["tools"]
	flow.heading("ilLumenate Bluebeam kit", 20)
	flow.paragraph(
		f"Kit {kit['kit_version']}  |  catalog {kit['catalog_hash'][:8]}  |  catalog generated "
		f"{kit.get('generated_at') or 'unknown'}  |  {len(tools)} tools"
	)
	flow.paragraph(
		"Mark up a drawing PDF in Bluebeam Revu with these tools and upload it to the ilLumenate portal: the "
		"import reads each markup's Subject (and its custom columns, when the PDF carries them) to build runs, "
		"fixtures and rooms. No prices are in this kit."
	)

	flow.heading("What you need")
	flow.bullet("Bluebeam Revu 21 with a Core or higher subscription (Core or Complete), on Windows desktop.")
	flow.bullet("Set up the custom columns and the tools in Revu on Windows desktop.")
	flow.bullet(
		"Bluebeam on the web may be used to draw runs (Polylength) and fixture counts (Count) with the same "
		"Subjects."
	)

	flow.heading("Set up")
	steps = [
		"Unzip this kit to a folder you keep.",
		columns_step(kit.get("columns_xml") or {}, seeds),
		tools_step(kit.get("btx") or {}, seeds),
		"Fixtures: make one Count tool per fixture Type with Subject IL Fixture <Type> (for example IL Fixture "
		"D1). ilLumenate-lighting-symbols.pdf shows the plan symbols to draw them with.",
		"Before measuring, set the scale of each page you mark up (Calibrate or the page scale), so lengths "
		"and areas are real.",
	]
	if "ilLumenate.bpx" in seeds:
		steps.append(
			"Optional: ilLumenate.bpx is a Revu profile exported from Revu; import it with Manage Profiles."
		)
	for number, step in enumerate(steps, start=1):
		flow.paragraph(f"{number}. {step}", indent=6)

	flow.heading("Subject rules")
	flow.paragraph(
		"Every markup's Subject says what it is, and Revu always saves it, so the Subject is what counts; "
		"custom columns, when the import can read them, add or override details. Subjects are matched "
		"ignoring case and extra spaces. <...> is a value you fill in and [...] an optional part; a Type or "
		f"tag follows ' @'. Markups whose Subject does not start with {conventions.get('prefix', 'IL')} are "
		"ignored and listed in the import's markup report."
	)
	widths = [150, 92, 112, 70, 80]
	flow.row(["Pattern", "Example", "Markup", "Phase", "Kind"], widths, font="bold")
	for row in conventions["subjects"]:
		flow.row(
			[
				row["pattern"],
				row["example"],
				" or ".join(row["markups"]),
				str(row.get("phase", 1)),
				row["kind"],
			],
			widths,
		)
	flow.paragraph(
		"Phase 2 markups (cabinets, PSUs, controls, wires, jumpers, feeds) may not be read by the portal's "
		"import yet; placing them does no harm.",
		size=8.5,
	)

	flow.heading("Custom columns")
	widths = [92, 58, 200, 154]
	flow.row(["Name", "Type", "Choices / formula", "Maps to"], widths, font="bold")
	for column in conventions["columns"]:
		detail = column.get("formula") or ""
		if column.get("choices"):
			detail = ", ".join(column["choices"]) + f" ({choice_file(column['name'])})"
		flow.row(
			[
				column["name"],
				column["type"],
				detail,
				f"{column.get('maps_to', '')} (phase {column.get('phase', 1)})",
			],
			widths,
		)

	flow.heading("Tools")
	flow.paragraph(
		"Every tool in tools.csv and tools.json. A Subject ending in <type> or <name> needs the fixture Type "
		"or room name added. W/ft and Max run (ft) are hints from the catalog (the style's default variant; "
		"max run as the configurator splits runs); the portal's build decides.",
		size=8.5,
	)
	widths = [70, 140, 150, 62, 50, 32]
	for group in GROUPS:
		rows = [row for row in tools if row["group"] == group]
		if not rows:
			continue
		flow.keep(60)
		flow.paragraph(f"{group} ({len(rows)})", size=10.5, font="bold")
		flow.row(
			["Markup", "Tool", "Subject", "Colour", "W/ft | max", "Phase"], widths, size=7.5, font="bold"
		)
		for row in rows:
			columns = row.get("columns") or {}
			hint = " | ".join(
				str(columns[key]) for key in ("ilL W-ft", "ilL Max run (ft)") if columns.get(key) is not None
			)
			subject = row["subject"] + (f" {row['append']}" if row.get("append") else "")
			flow.row(
				[row["markup"], row["name"], subject, row.get("colour") or "", hint, str(row["phase"])],
				widths,
				size=7.5,
			)
	if tools_doc["needs_code"]:
		flow.heading("Run styles that need a drawing code")
		flow.paragraph(
			"These saved styles have no drawing code, so they have no tool. Give each a drawing code on the "
			"portal (configuration presets), then download the kit again."
		)
		for row in tools_doc["needs_code"]:
			flow.bullet(
				f"{row.get('label') or '?'} ({row.get('family') or ''} {row.get('template') or ''})".strip()
			)

	flow.heading("Upload")
	flow.bullet("Save the PDF in Revu. Keep the markups as markups: do not flatten them.")
	flow.bullet(
		"Upload the PDF on your schedule in the ilLumenate portal. The import reads each markup's Subject; "
		"markups whose Subject does not start with IL are ignored and listed in the import's markup report."
	)
	flow.bullet("Check what the import found (its preview and markup report) before you build.")

	flow.heading("In this kit")
	contents = [
		("README.pdf", "this guide"),
		("tools.csv, tools.json", "every tool: Subject, markup, colour, column values"),
		("columns.md", "the custom columns"),
		("choices/*.csv", "one choice list per Choice column"),
		("ilLumenate-lighting-symbols.pdf", "the plan symbols and real-size blocks"),
		("conventions.json", "the Subject and column rules the portal reads"),
		("kit.json", "catalog hash, kit version and counts"),
	]
	if has_registry:
		contents.append(("parity-features.json", "what the Bluebeam path covers"))
	contents.extend((name, "exported from Revu, copied as is") for name in seeds)
	for name in kit.get("derived_files") or []:
		source = COLUMNS_SEED if name == COLUMNS_OUTPUT else BTX_SEED
		contents.append((name, f"derived from {source} (Subjects, names and values replaced)"))
	for name, what in contents:
		flow.bullet(f"{name}: {what}")
	if not seeds:
		flow.paragraph(
			"No Revu tool set (.btx) or column set is included yet: their formats are not published by Bluebeam, "
			"so this kit only carries files exported from Revu itself.",
			size=8.5,
		)
	return flow.finish().to_bytes()
