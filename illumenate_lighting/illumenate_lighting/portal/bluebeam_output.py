# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""What a drawing import gives back as PDFs (Bluebeam phase 3: AutoCAD parity for ILRECEIPT, ILOUT and
ILRISER).

- :func:`download_drawing_schedule_pdf`: the import's schedule as a PDF for any source tool, built
  from the stored package and receipt of the ``ilL-CAD-Import`` record with the dependency-free
  :mod:`..system_design.simple_pdf`: the run schedule (ILOUT's run table: run, Type, style, room,
  drawn and built length, part number), the cut list per drawn segment, the fixture type schedule
  (ILOUT's type table), a simple riser (each PSU with its runs and loads, grouped by cabinet;
  ILRISER's content, not its drawing) and, when the drawing has DMX receivers, ILDMX's patch table
  (``drawing_checks.dmx_patch`` against the user's CAD catalog). Deterministic: the same record (and
  catalog) gives the same bytes.
- :func:`download_checked_pdf`: for a Bluebeam import with its stored marked-up PDF (``source_file``),
  a copy with one Square markup around each markup an issue is about (red error, amber warning, blue
  info), all on the optional content group ``ilLumenate check``; issues on no markup are listed in one
  FreeText note on page 1. The copy is an incremental update: the user's bytes, annotations included,
  are kept exactly as uploaded. The issues are the server checks the import ran
  (``drawing_import.server_issues``) and the PDF reader's issues, read again from the stored PDF with
  the markup ids this import gave (``markup_map_json``).

Access is exactly the drawing import's read access (``get_drawing_receipt``, ``list_drawing_imports``):
the CAD toolkit must be enabled for the user and the user must be able to read the import's schedule.
Prices never appear: the stored JSON is cleaned of every key ``cad_catalog.forbidden_keys`` finds
before anything is read from it, and only lengths, watts, Types and part numbers are printed.
"""

import io
import json
import math
import re

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

DOCTYPE = "ilL-CAD-Import"
BLUEBEAM = "bluebeam"
LAYER_NAME = "ilLumenate check"
AUTHOR = "ilLumenate"
SUBJECT_PREFIX = "IL Check"
NOTE_SUBJECT = "IL Check Notes"
# Square markups: stroke colours by severity (RGB, 0-1), padding around the markup's /Rect in points.
COLOURS = {"error": (0.89, 0.1, 0.1), "warning": (1.0, 0.62, 0.0), "info": (0.0, 0.45, 0.95)}
SEVERITIES = ("error", "warning", "info")
PAD = 6.0
PAD_STEP = 4.0
BORDER = 2.0
NOTE_SIZE = 9.0
NOTE_WIDTH = 432.0
NOTE_LINES = 60
RECORD_FIELDS = (
	"name",
	"schedule",
	"schedule_version",
	"status",
	"imported_on",
	"drawing_file",
	"drawing_rev",
	"source_tool",
	"source_version",
	"source_platform",
	"scale_status",
	"package_json",
	"receipt_json",
	"fixture_counts_json",
	"markup_map_json",
)
OPTIONAL_FIELDS = ("source_file", "tag_views_json")
FAMILY_NAMES = {"autocad": "AutoCAD", "dxf": "DXF", "bluebeam": "Bluebeam Revu", "web": "Web"}


# --- Access ------------------------------------------------------------------------------------


def import_record(cad_import):
	"""The ``ilL-CAD-Import`` record, after the drawing import's own read checks: the CAD toolkit is
	enabled for the user (``drawing_import._require_enabled``) and the user can read the record's
	schedule (``configuration.schedule_context``), as ``get_drawing_receipt`` checks."""
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context
	from illumenate_lighting.illumenate_lighting.portal.drawing_import import _require_enabled

	_require_enabled()
	name = str(cad_import or "").strip()
	fields = list(RECORD_FIELDS) + [
		field for field in OPTIONAL_FIELDS if frappe.db.has_column(DOCTYPE, field)
	]
	record = frappe.db.get_value(DOCTYPE, name, fields, as_dict=True) if name else None
	if not record:
		frappe.throw(_("Drawing import {0} was not found").format(name), frappe.DoesNotExistError)
	schedule_context(record.schedule)
	return record


def _download(filename, content):
	frappe.local.response.filename = filename
	frappe.local.response.filecontent = content
	frappe.local.response.type = "download"


def _stem(filename, fallback):
	name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
	stem = name.rsplit(".", 1)[0] if "." in name else name
	stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", stem).strip(" ._")
	return stem[:120] or fallback


# --- Stored data -------------------------------------------------------------------------------


def _json(text, default):
	try:
		value = json.loads(text or "null")
	except (TypeError, ValueError):
		return default
	return value if isinstance(value, type(default)) else default


def without_prices(value):
	"""``value`` without any key ``cad_catalog.forbidden_keys`` reports (prices, MSRP, rates, costs)."""
	from illumenate_lighting.illumenate_lighting.system_design.cad_catalog import forbidden_keys

	found = forbidden_keys(value)
	if not found:
		return value

	def clean(item):
		if isinstance(item, dict):
			return {key: clean(child) for key, child in item.items() if key not in found}
		if isinstance(item, list):
			return [clean(child) for child in item]
		return item

	return clean(value)


def stored_data(record):
	"""``(package, receipt, fixture counts)`` of the record, price keys removed."""
	package = without_prices(_json(record.package_json, {}))
	receipt = without_prices(_json(record.receipt_json, {}))
	counts = receipt.get("fixture_counts")
	if not isinstance(counts, dict):
		counts = _json(record.fixture_counts_json, {})
	if not counts:
		counts = {}
		for fixture in package.get("fixtures") or []:
			counts[fixture.get("type")] = counts.get(fixture.get("type"), 0) + 1
	return package, receipt, counts


# --- Formatting --------------------------------------------------------------------------------


def _number(value):
	try:
		number = float(value)
	except (TypeError, ValueError):
		return None
	return number if math.isfinite(number) else None


def ft_in(inches):
	"""``75.25`` -> ``6'-3 1/4"`` (to the nearest 1/8 in); ``-`` when unknown."""
	number = _number(inches)
	if number is None:
		return "-"
	eighths = round(number * 8)
	sign = "-" if eighths < 0 else ""
	feet, rest = divmod(abs(eighths), 96)
	whole, fraction = divmod(rest, 8)
	text = f"{sign}{feet}'-{whole}"
	if fraction:
		divisor = math.gcd(fraction, 8)
		text += f" {fraction // divisor}/{8 // divisor}"
	return text + '"'


def inches_text(inches):
	number = _number(inches)
	if number is None:
		return "-"
	return f"{ft_in(number)} ({number:.2f} in)"


def watts_text(watts):
	number = _number(watts)
	return "-" if number is None else f"{number:.1f} W"


def _text(value, limit=200):
	return " ".join(str(value if value is not None else "").split())[:limit]


# --- Schedule PDF content ----------------------------------------------------------------------


def _style(run):
	from illumenate_lighting.illumenate_lighting.portal.drawing_import import style_text

	style = run.get("style") or {}
	try:
		return _text(style_text(style)) or "-"
	except (KeyError, TypeError, AttributeError):
		return _text(style.get("preset") or style.get("template")) or "-"


def _room_names(package):
	return {room.get("id"): room.get("name") or room.get("id") for room in package.get("rooms") or []}


def _drawn_in(run):
	total = 0.0
	for segment in run.get("segments") or []:
		total += _number(segment.get("path_length_in")) or 0.0
	return round(total, 4)


def _build_part(item):
	parts = item.get("parts") or []
	return next((part for part in parts if part.get("part") != "kit"), parts[0] if parts else {})


def run_watts(item):
	"""A receipt run's load: its members' watts when grouped, else its builds' watts; None if unknown."""
	if item.get("group"):
		values = [_number(member.get("watts")) for member in item.get("members") or []]
	else:
		values = [_number(part.get("watts")) for part in item.get("parts") or [] if part.get("part") != "kit"]
	values = [value for value in values if value is not None]
	return round(sum(values), 2) if values else None


def _part_number_cell(item):
	"""Part number of the run's build (and its kit), then the configured line it was saved as."""
	if not item:
		return "-"
	lines = []
	build = _build_part(item)
	number = item.get("part_number") or build.get("part_number")
	if number:
		lines.append(_text(number, 120))
	for part in item.get("parts") or []:
		if part.get("part") == "kit" and part.get("part_number"):
			lines.append(f"Kit {_text(part['part_number'], 100)} x {part.get('qty') or 1}")
	if item.get("group"):
		lines.append(_("Group {0}").format(_text(item["group"], 60)))
	elif item.get("configured_name"):
		lines.append(_("Line {0}").format(_text(item["configured_name"], 80)))
	return "\n".join(lines) or "-"


def run_schedule_rows(package, receipt):
	"""ILOUT's run table, one row per drawn run then one per group (ft-in lengths)."""
	rooms = _room_names(package)
	by_id = {item.get("id"): item for item in receipt.get("runs") or []}
	rows = []
	for run in package.get("runs") or []:
		item = by_id.get(run.get("id")) or {}
		copies = int(_number(run.get("copies")) or 1)
		label = _text(run.get("id"), 60) + (f" x{copies}" if copies > 1 else "")
		room = rooms.get(run.get("room")) or run.get("location") or "-"
		built = item.get("server_length_in")
		rows.append(
			[
				label,
				_text(item.get("fixture_type") or run.get("fixture_type")) or "-",
				_style(run),
				_text(room, 80) or "-",
				ft_in(_drawn_in(run)),
				ft_in(built),
				_part_number_cell(item),
			]
		)
	groups = {group.get("id"): group for group in package.get("groups") or []}
	for group in receipt.get("groups") or []:
		drawn = groups.get(group.get("id")) or {}
		rows.append(
			[
				_text(group.get("id"), 60),
				_text(group.get("fixture_type")) or "-",
				_("Group of {0}").format(", ".join(_text(run, 40) for run in group.get("runs") or [])),
				_text(rooms.get(drawn.get("room")) or drawn.get("location"), 80) or "-",
				"-",
				ft_in(group.get("server_length_in")),
				_text(group.get("part_number"), 120) or "-",
			]
		)
	return rows


def cut_list_rows(package, receipt):
	"""Per drawn segment: its drawn length and end, and what the server builds for it."""
	by_id = {item.get("id"): item for item in receipt.get("runs") or []}
	rows = []
	for run in package.get("runs") or []:
		item = by_id.get(run.get("id")) or {}
		segments = run.get("segments") or []
		build = _build_part(item)
		built = [value for value in build.get("segments_in") or [] if _number(value) is not None]
		per_segment = len(built) == len(segments) and len(segments) > 1
		overall = []
		cuts = [value for value in item.get("cut_list_in") or [] if _number(value) is not None]
		if cuts and not per_segment:
			overall.append(_("Cut list: {0}").format(" + ".join(inches_text(value) for value in cuts)))
		splits = [value for value in build.get("runs_in") or [] if _number(value) is not None]
		if len(splits) > 1:
			overall.append(_("Splits into {0} runs").format(len(splits)))
		for part in item.get("parts") or []:
			if part.get("part") == "kit" and part.get("part_number"):
				overall.append(f"Kit {_text(part['part_number'], 100)} x {part.get('qty') or 1}")
		for index, segment in enumerate(segments):
			end = _text(segment.get("end_type") or "ENDCAP", 20)
			if end == "JUMPER" and _number(segment.get("jumper_length_in")) is not None:
				end += " " + ft_in(segment["jumper_length_in"])
			cell = []
			if per_segment:
				cell.append(inches_text(built[index]))
			if index == 0:
				cell.extend(overall)
			rows.append(
				[
					_text(run.get("id"), 60) if index == 0 else "",
					str(index + 1),
					inches_text(segment.get("path_length_in")),
					end,
					"\n".join(cell) or ("-" if index == 0 else ""),
				]
			)
	for group in receipt.get("groups") or []:
		members = ", ".join(
			f"{_text(member.get('label') or member.get('run'), 40)} {ft_in(member.get('server_length_in'))}"
			for member in group.get("members") or []
		)
		supplies = ", ".join(
			f"{supply.get('qty') or 1} x {_text(supply.get('item_code'), 60)}"
			for supply in group.get("supplies") or []
		)
		cell = members or "-"
		if supplies:
			cell += "\n" + _("Shared supplies: {0}").format(supplies)
		rows.append([_text(group.get("id"), 60), "-", "-", "-", cell])
	return rows


def fixture_type_rows(package, counts):
	"""ILOUT's fixture type table: Type, manufacturer, model, description, count."""
	return [
		[
			_text(kind.get("code"), 40),
			_text(kind.get("manufacturer_name"), 80) or "-",
			_text(kind.get("fixture_model_number"), 80) or "-",
			_text(kind.get("description"), 200) or "-",
			str(int(_number(counts.get(kind.get("code"))) or 0)),
		]
		for kind in package.get("fixture_types") or []
	]


def riser(package, receipt):
	"""``{"cabinets": [{id, label, psus: [{id, item, runs: [{id, type, watts, length_in}], ...}]}],
	"unpowered": [run ids]}``: each PSU with the runs it feeds, grouped by cabinet (None: no cabinet)."""
	by_id = {item.get("id"): item for item in receipt.get("runs") or []}
	runs = {run.get("id"): run for run in package.get("runs") or []}
	rooms = _room_names(package)
	fed = set()
	psus_of = {}
	for psu in package.get("psus") or []:
		loads = []
		for run_id in psu.get("runs") or []:
			fed.add(run_id)
			item = by_id.get(run_id) or {}
			run = runs.get(run_id) or {}
			length = item.get("server_length_in")
			if _number(length) is None:
				length = _drawn_in(run) if run else None
			loads.append(
				{
					"id": run_id,
					"type": item.get("fixture_type") or run.get("fixture_type"),
					"watts": run_watts(item),
					"length_in": length,
				}
			)
		known = [load["watts"] for load in loads if load["watts"] is not None]
		psus_of.setdefault(psu.get("cabinet"), []).append(
			{
				"id": psu.get("id"),
				"item": psu.get("item_code"),
				"runs": loads,
				"watts": round(sum(known), 2) if known else None,
				"unknown": [load for load in loads if load["watts"] is None],
			}
		)
	cabinets = []
	for cabinet in package.get("cabinets") or []:
		room = rooms.get(cabinet.get("room"))
		parts = [_text(cabinet.get("id"), 60)]
		if room:
			parts.append(_text(room, 80))
		if cabinet.get("location_rating"):
			parts.append(_text(cabinet["location_rating"], 20))
		cabinets.append(
			{"id": cabinet.get("id"), "label": " - ".join(parts), "psus": psus_of.pop(cabinet.get("id"), [])}
		)
	loose = [psu for key in sorted(psus_of, key=lambda value: str(value or "")) for psu in psus_of[key]]
	if loose:
		cabinets.append({"id": None, "label": _("PSUs not in a cabinet"), "psus": loose})
	unpowered = [run.get("id") for run in package.get("runs") or [] if run.get("id") not in fed]
	return {"cabinets": cabinets, "unpowered": unpowered}


def dmx_catalog():
	"""The user's ``cad-catalog/1`` for the DMX patch, or None when there is none or it cannot be built."""
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog

	try:
		return cad_catalog.cad_catalog()
	except Exception:
		# The patch is a preview; a catalog that cannot be built must not stop the schedule.
		frappe.log_error(title="Drawing schedule: DMX patch skipped")
		return None


def _whole(value):
	number = _number(value)
	return str(int(number)) if number is not None and number.is_integer() else _text(value, 20)


def dmx_patch_rows(package, catalog):
	"""ILDMX's patch table: one row per DMX receiver (a control whose catalog entry receives DMX) as
	``drawing_checks.dmx_patch`` places it, by universe then start: universe, control, start and end
	channel, and ``auto`` when the start was not fixed in the drawing. Empty without receivers."""
	from illumenate_lighting.illumenate_lighting.system_design import drawing_checks

	if not catalog or not package.get("controls"):
		return []
	return [
		[_whole(universe), _text(control, 60), _whole(start), _whole(end), "auto" if auto else ""]
		for universe, control, start, end, auto in drawing_checks.dmx_patch(package, catalog)
	]


def _load_text(load):
	parts = [_text(load["id"], 60)]
	if load.get("type"):
		parts.append(_text(load["type"], 40))
	parts.append(watts_text(load["watts"]) if load["watts"] is not None else _("no watts"))
	parts.append(ft_in(load.get("length_in")))
	return "  ".join(parts)


def _psu_total(psu):
	text = watts_text(psu["watts"]) if psu["watts"] is not None else _("watts unknown")
	if psu["watts"] is not None and psu["unknown"]:
		length = sum(_number(load.get("length_in")) or 0 for load in psu["unknown"])
		text += " + " + _("{0} without watts").format(ft_in(length))
	return text


def _draw_riser(flow, data):
	"""Cabinet bars with their PSUs under them; each PSU box wired to the runs it feeds."""
	from illumenate_lighting.illumenate_lighting.system_design import simple_pdf

	row = 13.0
	left = flow.margin
	box_x, box_w = left + 24.0, 190.0
	run_x = box_x + box_w + 60.0
	for cabinet in data["cabinets"]:
		flow.keep(24.0 + row * 3)
		page = flow.page
		top = flow.y - 4.0
		page.gray(0.0, 0.88)
		page.rect(left, top - 16.0, flow.width, 16.0, fill=True)
		page.gray(0.0)
		page.text(left + 6.0, top - 12.0, cabinet["label"], 9.0, "bold")
		flow.y = top - 20.0
		if not cabinet["psus"]:
			flow.paragraph(_("No PSU drawn in this cabinet."), 8.5, indent=24.0)
			continue
		for psu in cabinet["psus"]:
			lines = max(len(psu["runs"]), 3)
			height = lines * row + 8.0
			flow.keep(height)
			page = flow.page
			top = flow.y
			page.line_width(0.6)
			# The cabinet's bus down the left edge, then the PSU box.
			page.line((left + 10.0, top + 4.0), (left + 10.0, top - height + 4.0))
			page.line((left + 10.0, top - 10.0), (box_x, top - 10.0))
			page.rect(box_x, top - height + 6.0, box_w, height - 4.0)
			page.text(box_x + 6.0, top - 13.0, _text(psu["id"], 40), 9.0, "bold")
			item = _text(psu["item"] or _("PSU item not chosen"), 60)
			for index, line in enumerate(simple_pdf.wrap(item, 8.0, box_w - 12.0)[:1]):
				page.text(box_x + 6.0, top - 25.0 - index * 10.0, line, 8.0)
			page.text(box_x + 6.0, top - 37.0, _("Load: {0}").format(_psu_total(psu)), 8.0)
			if not psu["runs"]:
				page.text(run_x, top - 13.0, _("No runs connected"), 8.0)
			for index, load in enumerate(psu["runs"]):
				y = top - 10.0 - index * row
				page.line((box_x + box_w, y), (run_x - 6.0, y))
				page.text(run_x, y - 3.0, _load_text(load), 8.0)
			flow.y = top - height - 2.0
	if data["unpowered"]:
		flow.space(6.0)
		flow.paragraph(
			_("Runs without a PSU in the drawing: {0}").format(
				", ".join(_text(run, 60) for run in data["unpowered"])
			),
			8.5,
		)


def _table(flow, header, widths, rows, empty):
	if not rows:
		flow.paragraph(empty, 8.5)
		return
	flow.keep(40.0)
	flow.row(header, widths, 8.0, "bold")
	for cells in rows:
		flow.row(cells, widths, 8.0)


def _source_text(record, package):
	source = package.get("source") or {}
	tool = record.source_tool or source.get("tool") or ""
	parts = [FAMILY_NAMES.get(tool, tool or "-")]
	version = record.source_version or source.get("version")
	if version:
		parts.append(_text(version, 40))
	platform = record.source_platform or source.get("platform")
	if platform:
		parts.append(f"({_text(platform, 60)})")
	return " ".join(parts)


def schedule_pdf(record):
	"""The import's drawing schedule as PDF bytes (landscape letter)."""
	from illumenate_lighting.illumenate_lighting.system_design import simple_pdf

	package, receipt, counts = stored_data(record)
	document = simple_pdf.Document(title=f"Drawing schedule {record.name}")
	footer = (
		_("ilLumenate drawing schedule {0}")
		.format(_text(record.name, 60))
		.replace("{", "(")
		.replace("}", ")")
		+ " - "
		+ _("Production builds from the bill of materials, not this sheet")
		+ " - {page}/{pages}"
	)
	flow = simple_pdf.Flow(document, size=simple_pdf.LETTER_LANDSCAPE, margin=36.0, footer=footer)
	flow.heading(_("Drawing schedule"), 16.0)
	drawing = package.get("drawing") or {}
	version = record.schedule_version
	title = [
		(_("Schedule"), f"{_text(record.schedule, 80)}" + (f" (version {version})" if version else "")),
		(_("Import"), f"{_text(record.name, 60)} ({_text(record.status, 20) or '-'})"),
		(_("Date"), _text(record.imported_on, 19) or "-"),
		(_("Source tool"), _source_text(record, package)),
		(
			_("Drawing"),
			f"{_text(record.drawing_file or drawing.get('file'), 140) or '-'} rev "
			f"{record.drawing_rev if record.drawing_rev is not None else drawing.get('rev', 0)}",
		),
		(_("Scale"), _text(record.scale_status, 20) or "-"),
	]
	for label, value in title:
		flow.row([label, value], [90.0, flow.width - 90.0], 9.0)
	flow.heading(_("Run schedule"), 12.0)
	_table(
		flow,
		[_("RUN"), _("TYPE"), _("STYLE"), _("ROOM"), _("DRAWN"), _("BUILT"), _("PART NUMBER / LINE")],
		[64.0, 48.0, 150.0, 104.0, 64.0, 64.0, flow.width - 494.0],
		run_schedule_rows(package, receipt),
		_("No runs in this drawing."),
	)
	flow.heading(_("Cut list"), 12.0)
	_table(
		flow,
		[_("RUN"), _("SEG"), _("DRAWN"), _("END"), _("BUILT / CUT LIST")],
		[64.0, 34.0, 130.0, 90.0, flow.width - 318.0],
		cut_list_rows(package, receipt),
		_("No runs in this drawing."),
	)
	flow.heading(_("Fixture types"), 12.0)
	_table(
		flow,
		[_("TYPE"), _("MANUFACTURER"), _("MODEL"), _("DESCRIPTION"), _("COUNT")],
		[64.0, 150.0, 150.0, flow.width - 414.0, 50.0],
		fixture_type_rows(package, counts),
		_("No fixture types in this drawing."),
	)
	flow.heading(_("Riser"), 12.0)
	data = riser(package, receipt)
	if not data["cabinets"]:
		flow.paragraph(_("No PSU locations were drawn; the server sizes supplies for each line."), 8.5)
		if data["unpowered"]:
			flow.paragraph(_("Runs: {0}").format(", ".join(_text(run, 60) for run in data["unpowered"])), 8.5)
	else:
		_draw_riser(flow, data)
	patch = dmx_patch_rows(package, dmx_catalog() if package.get("controls") else None)
	if patch:
		flow.heading(_("DMX patch"), 12.0)
		flow.paragraph(_("Preview; the System Designer exports the final patch."), 8.5)
		_table(
			flow,
			[_("UNIVERSE"), _("CONTROL"), _("START"), _("END"), ""],
			[72.0, 180.0, 60.0, 60.0, flow.width - 372.0],
			patch,
			"",
		)
	return flow.finish().to_bytes()


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=30, seconds=60)
def download_drawing_schedule_pdf(cad_import):
	"""The import's run schedule, cut list, fixture types, riser and DMX patch as a PDF download (any source
	tool)."""
	record = import_record(cad_import)
	content = schedule_pdf(record)
	_download(f"{_stem(record.drawing_file, record.name)}-schedule.pdf", content)


# --- Checked PDF -------------------------------------------------------------------------------


def source_pdf(record):
	"""``(file name, bytes)`` of the import's stored marked-up PDF (a private File)."""
	from illumenate_lighting.illumenate_lighting.portal.file_validation import stored_bytes

	url = record.get("source_file")
	name = frappe.db.get_value(
		"File",
		{"file_url": url, "is_private": 1, "attached_to_doctype": DOCTYPE, "attached_to_name": record.name},
		"name",
	) or frappe.db.get_value("File", {"file_url": url, "is_private": 1}, "name")
	if not name:
		frappe.throw(_("The marked-up PDF of this import is no longer stored"), frappe.DoesNotExistError)
	file = frappe.get_doc("File", name)
	if not file.is_private:
		frappe.throw(_("The marked-up PDF of this import is no longer stored"), frappe.DoesNotExistError)
	return file.file_name or record.drawing_file, stored_bytes(file)


def _issue(issue, source):
	severity = str(issue.get("severity") or "info").lower()
	return {
		"code": _text(issue.get("code"), 60) or "CHECK",
		"severity": severity if severity in SEVERITIES else "info",
		"ref": _text(issue.get("ref"), 140),
		"text": _text(issue.get("text"), 1000),
		"nm": str(issue.get("nm") or "").strip(),
		"source": source,
	}


def reader_issues(parsed, filename, markup_map):
	"""The Bluebeam reader's issues on the stored PDF, read with the ids this import gave its markups."""
	from illumenate_lighting.illumenate_lighting.portal import bluebeam_ingest
	from illumenate_lighting.illumenate_lighting.portal.drawing_import import _pdf_catalog

	reader = bluebeam_ingest.Reader(parsed, filename, {"markup_map": markup_map}, _pdf_catalog())
	try:
		reader.read()
	except bluebeam_ingest.BluebeamError as error:
		return [
			_issue(
				{"code": "BB_NO_MARKUPS", "severity": "error", "ref": "drawing", "text": str(error)}, "reader"
			)
		]
	return [_issue(issue, "reader") for issue in reader.issues]


def check_issues(record):
	"""The server checks the import ran on its stored package (``drawing_import.server_issues``)."""
	from illumenate_lighting.illumenate_lighting.portal.drawing_import import server_issues
	from illumenate_lighting.illumenate_lighting.system_design.ilq_schema import PackageError, parse_package

	try:
		package = parse_package(record.package_json or "{}")
	except (PackageError, ValueError):
		return []
	return [_issue(issue, "server") for issue in server_issues(package)]


def markup_places(parsed):
	"""``{NM: (page number, rect)}`` of every markup with a name (the first of a repeated name)."""
	from illumenate_lighting.illumenate_lighting.system_design import pdf_markups

	places = {}
	for page in parsed.get("pages") or []:
		for annotation in page.get("annotations") or []:
			if annotation.get("Subtype") in pdf_markups.NON_MARKUP_SUBTYPES:
				continue
			nm = str(annotation.get("NM") or "").strip()
			rect = annotation.get("Rect")
			if nm and nm not in places and rect and len(rect) == 4:
				places[nm] = (page["page"], [float(value) for value in rect])
	return places


def place_issues(issues, places, markup_map):
	"""``(placed, loose)``: issues on a known markup (with its page and rect), and the others."""
	by_id = {}
	for nm, ref in sorted(markup_map.items()):
		by_id.setdefault(ref, nm)
	placed, loose = [], []
	for issue in issues:
		nm = issue["nm"] if issue["nm"] in places else by_id.get(issue["ref"])
		if nm in places:
			placed.append({**issue, "nm": nm, "page": places[nm][0], "rect": places[nm][1]})
		else:
			loose.append(issue)
	return placed, loose


def _pdf_date(value):
	digits = re.sub(r"\D", "", str(value or ""))[:14]
	return f"D:{digits.ljust(14, '0')}" if len(digits) >= 8 else None


def _numbers(*values):
	from pypdf.generic import ArrayObject, FloatObject

	return ArrayObject(FloatObject(round(float(value), 3)) for value in values)


def _form(writer, width, height, content, resources=None):
	from pypdf.generic import DecodedStreamObject, NameObject

	stream = DecodedStreamObject()
	stream.set_data(content)
	stream.update(
		{
			NameObject("/Type"): NameObject("/XObject"),
			NameObject("/Subtype"): NameObject("/Form"),
			NameObject("/BBox"): _numbers(0, 0, width, height),
		}
	)
	if resources is not None:
		stream[NameObject("/Resources")] = resources
	return writer._add_object(stream)


def _layer(writer, name=LAYER_NAME):
	"""Add an optional content group (``ilLumenate check`` unless named) to the catalog's /OCProperties;
	its ref."""
	from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject

	group = writer._add_object(
		DictionaryObject(
			{NameObject("/Type"): NameObject("/OCG"), NameObject("/Name"): TextStringObject(name)}
		)
	)
	root = writer.root_object
	properties = root.get("/OCProperties")
	if properties is None:
		properties = DictionaryObject()
		root[NameObject("/OCProperties")] = properties
	else:
		properties = properties.get_object()
	groups = properties.get("/OCGs")
	if groups is None:
		groups = ArrayObject()
		properties[NameObject("/OCGs")] = groups
	else:
		groups = groups.get_object()
	existing = list(groups)
	groups.append(group)
	defaults = properties.get("/D")
	if defaults is None:
		defaults = DictionaryObject()
		properties[NameObject("/D")] = defaults
	else:
		defaults = defaults.get_object()
	order = defaults.get("/Order")
	if order is None:
		defaults[NameObject("/Order")] = ArrayObject([*existing, group])
	else:
		order.get_object().append(group)
	if defaults.get("/BaseState") == "/OFF":
		shown = defaults.get("/ON")
		if shown is None:
			defaults[NameObject("/ON")] = ArrayObject([group])
		else:
			shown.get_object().append(group)
	return group


def _annotations(page):
	from pypdf.generic import ArrayObject, NameObject

	annots = page.get("/Annots")
	if annots is None:
		annots = ArrayObject()
		page[NameObject("/Annots")] = annots
		return annots
	return annots.get_object()


def _markup(writer, page, values, group, nm, contents, subject, stamp):
	from pypdf.generic import DictionaryObject, NameObject, NumberObject, TextStringObject

	annotation = DictionaryObject(
		{
			NameObject("/Type"): NameObject("/Annot"),
			NameObject("/F"): NumberObject(4),
			NameObject("/Subj"): TextStringObject(subject),
			NameObject("/Contents"): TextStringObject(contents),
			NameObject("/T"): TextStringObject(AUTHOR),
			NameObject("/NM"): TextStringObject(nm),
			NameObject("/OC"): group,
			NameObject("/P"): page.indirect_reference,
			**values,
		}
	)
	if stamp:
		annotation[NameObject("/M")] = TextStringObject(stamp)
		annotation[NameObject("/CreationDate")] = TextStringObject(stamp)
	reference = writer._add_object(annotation)
	_annotations(page).append(reference)
	return reference


def _square(writer, page, rect, pad, colour, group, nm, issue, stamp):
	from pypdf.generic import DictionaryObject, NameObject, NumberObject

	x0, x1 = sorted((rect[0], rect[2]))
	y0, y1 = sorted((rect[1], rect[3]))
	x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
	width, height = x1 - x0, y1 - y0
	half = BORDER / 2
	red, green, blue = colour
	appearance = _form(
		writer,
		width,
		height,
		(
			f"q {red:.3f} {green:.3f} {blue:.3f} RG {BORDER:.1f} w "
			f"{half:.3f} {half:.3f} {width - BORDER:.3f} {height - BORDER:.3f} re S Q"
		).encode("ascii"),
	)
	return _markup(
		writer,
		page,
		{
			NameObject("/Subtype"): NameObject("/Square"),
			NameObject("/Rect"): _numbers(x0, y0, x1, y1),
			NameObject("/C"): _numbers(*colour),
			NameObject("/BS"): DictionaryObject(
				{
					NameObject("/Type"): NameObject("/Border"),
					NameObject("/W"): NumberObject(int(BORDER)),
					NameObject("/S"): NameObject("/S"),
				}
			),
			NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance}),
		},
		group,
		nm,
		issue["text"],
		f"{SUBJECT_PREFIX} {issue['code']}",
		stamp,
	)


def note_lines(issues):
	return [
		f"[{issue['severity'].upper()}] {issue['code']}"
		+ (f" {issue['ref']}" if issue["ref"] else "")
		+ f": {issue['text']}"
		for issue in issues
	]


def _note(writer, page, issues, group, nm, stamp):
	"""One FreeText note at the top left of the page listing ``issues``."""
	from pypdf.generic import DictionaryObject, NameObject, NumberObject, TextStringObject

	from illumenate_lighting.illumenate_lighting.system_design import simple_pdf

	box = page.cropbox
	left, top = float(box.left) + 36.0, float(box.top) - 36.0
	width = max(120.0, min(NOTE_WIDTH, float(box.width) - 72.0))
	heading = _("ilLumenate check: {0} issues not on a markup").format(len(issues))
	items = note_lines(issues)
	lines = [heading]
	for item in items:
		lines.extend(simple_pdf.wrap(item, NOTE_SIZE, width - 12.0))
	if len(lines) > NOTE_LINES:
		lines = [*lines[: NOTE_LINES - 1], _("... see the note's text for the rest")]
	leading = NOTE_SIZE * 1.25
	height = len(lines) * leading + 10.0
	colour = COLOURS[
		next((level for level in SEVERITIES if any(i["severity"] == level for i in issues)), "info")
	]
	red, green, blue = colour
	content = [
		b"q 1 1 1 rg 0 0 " + f"{width:.3f} {height:.3f}".encode("ascii") + b" re f",
		f"{red:.3f} {green:.3f} {blue:.3f} RG 1 w 0.5 0.5 {width - 1:.3f} {height - 1:.3f} re S".encode(
			"ascii"
		),
		b"0 g",
	]
	for index, line in enumerate(lines):
		y = height - 5.0 - leading * (index + 1) + 2.0
		content.append(
			f"BT /Helv {NOTE_SIZE:.1f} Tf 6 {y:.3f} Td (".encode("ascii")
			+ simple_pdf.encode_text(line)
			+ b") Tj ET"
		)
	content.append(b"Q")
	font = DictionaryObject(
		{
			NameObject("/Type"): NameObject("/Font"),
			NameObject("/Subtype"): NameObject("/Type1"),
			NameObject("/BaseFont"): NameObject("/Helvetica"),
			NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
		}
	)
	resources = DictionaryObject(
		{NameObject("/Font"): DictionaryObject({NameObject("/Helv"): writer._add_object(font)})}
	)
	appearance = _form(writer, width, height, b"\n".join(content), resources)
	return _markup(
		writer,
		page,
		{
			NameObject("/Subtype"): NameObject("/FreeText"),
			NameObject("/Rect"): _numbers(left, top - height, left + width, top),
			NameObject("/DA"): TextStringObject(f"0 g /Helv {NOTE_SIZE:.0f} Tf"),
			NameObject("/BS"): DictionaryObject(
				{NameObject("/W"): NumberObject(1), NameObject("/S"): NameObject("/S")}
			),
			NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance}),
		},
		group,
		nm,
		"\n".join([heading, *items]),
		NOTE_SUBJECT,
		stamp,
	)


def checked_pdf(data, issues, cad_import, markup_map=None, parsed=None, stamp=None):
	"""A copy of the marked-up PDF ``data`` with the ``issues`` drawn on it (an incremental update).

	``issues``: ``{code, severity, ref, text, nm}``; an issue finds its markup by ``nm``, else by its
	``ref`` through ``markup_map`` (``{NM: id}``). Raises ``pdf_markups.PdfRefused`` for a PDF the reader
	refuses (encrypted, document actions...)."""
	from pypdf import PdfWriter

	from illumenate_lighting.illumenate_lighting.system_design import pdf_markups

	if parsed is None:
		parsed = pdf_markups.probe(bytes(data))
	placed, loose = place_issues(issues, markup_places(parsed), markup_map or {})
	if not placed and not loose:
		return bytes(data)
	writer = PdfWriter(io.BytesIO(bytes(data)), incremental=True)
	group = _layer(writer)
	count = 0
	seen = {}
	for issue in placed:
		count += 1
		page = writer.pages[issue["page"] - 1]
		repeat = seen.get(issue["nm"], 0)
		seen[issue["nm"]] = repeat + 1
		_square(
			writer,
			page,
			issue["rect"],
			PAD + PAD_STEP * repeat,
			COLOURS[issue["severity"]],
			group,
			f"ilcheck-{cad_import}-{count}",
			issue,
			stamp,
		)
	if loose:
		count += 1
		_note(writer, writer.pages[0], loose, group, f"ilcheck-{cad_import}-{count}", stamp)
	buffer = io.BytesIO()
	writer.write(buffer)
	return buffer.getvalue()


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=10, seconds=60)
def download_checked_pdf(cad_import):
	"""The import's own marked-up PDF with the import's issues drawn on it (Bluebeam imports only)."""
	from illumenate_lighting.illumenate_lighting.system_design import pdf_markups

	record = import_record(cad_import)
	if record.source_tool != BLUEBEAM:
		frappe.throw(
			_(
				"The checked PDF is only made for Bluebeam PDF imports; this import came from {0}. "
				"Download the drawing schedule instead."
			).format(FAMILY_NAMES.get(record.source_tool, record.source_tool or _("an unknown tool")))
		)
	if not record.get("source_file"):
		frappe.throw(
			_(
				"This import has no stored marked-up PDF (imports before the PDF was kept have none); upload it again"
			)
		)
	filename, data = source_pdf(record)
	try:
		parsed = pdf_markups.probe(bytes(data))
	except pdf_markups.PdfRefused as error:
		frappe.throw(_("This PDF cannot be read: {0}").format(error))
	markup_map = {
		str(key): str(value)
		for key, value in _json(record.markup_map_json, {}).items()
		if isinstance(value, str)
	}
	issues = reader_issues(parsed, filename, markup_map) + check_issues(record)
	content = checked_pdf(
		data, issues, record.name, markup_map, parsed=parsed, stamp=_pdf_date(record.imported_on)
	)
	_download(f"{_stem(filename, record.name)}-checked.pdf", content)


# --- Tagged PDF (docs/CAD_TAG_VIEWS_PLAN.md section 4) -----------------------------------------------

TAG_LAYER_NAME = "ilLumenate tags"
TAG_SUBJECT_PREFIX = "IL Tag"
TAG_NAME = "iltag-"
TAG_SIZE = 7.0
TAG_GAP = 3.0
TAG_KIND_NAMES = {"RUN": "Run", "GROUP": "Group", "CABINET": "Cabinet", "WIRE": "Wire", "PSU": "PSU"}


def _shown(value):
	text = _text(value, 120)
	return "" if text == "-" else text


def tag_objects(package, receipt):
	"""``[{kind, id, type, anchor, values}]``: every object of the import that has a plan tag (runs, groups,
	cabinets, wires, PSUs) with its tag field texts; ``anchor`` is the id whose markup the tag goes beside
	(a group's first run)."""
	by_id = {item.get("id"): item for item in receipt.get("runs") or []}
	runs = {run.get("id"): run for run in package.get("runs") or []}
	built_groups = {group.get("id"): group for group in receipt.get("groups") or []}
	result = []
	for run in package.get("runs") or []:
		item = by_id.get(run.get("id")) or {}
		copies = int(_number(run.get("copies")) or 1)
		built, drawn = _number(item.get("server_length_in")), _drawn_in(run)
		fixture_type = item.get("fixture_type") or run.get("fixture_type")
		result.append(
			{
				"kind": "RUN",
				"id": run.get("id"),
				"type": fixture_type,
				"anchor": run.get("id"),
				"values": {
					"id": _text(run.get("id"), 60) + (f" x{copies}" if copies > 1 else ""),
					"type": _shown(fixture_type),
					"style": _shown(_style(run)),
					"length": f"{ft_in(built)} built"
					if built is not None
					else (ft_in(drawn) if drawn else ""),
					"part": _shown(item.get("part_number") or _build_part(item).get("part_number")),
				},
			}
		)
	for group in package.get("groups") or []:
		members = [run_id for run_id in group.get("runs") or [] if run_id in runs]
		built = built_groups.get(group.get("id")) or {}
		fixture_type = built.get("fixture_type") or group.get("fixture_type")
		result.append(
			{
				"kind": "GROUP",
				"id": group.get("id"),
				"type": fixture_type,
				"anchor": members[0] if members else group.get("id"),
				"values": {
					"id": _text(group.get("id"), 60),
					"type": _shown(fixture_type),
					"runs": _("{0} runs").format(len(group.get("runs") or [])),
					"part": _shown(built.get("part_number")),
				},
			}
		)
	for cabinet in package.get("cabinets") or []:
		result.append(
			{
				"kind": "CABINET",
				"id": cabinet.get("id"),
				"type": None,
				"anchor": cabinet.get("id"),
				"values": {
					"id": _text(cabinet.get("id"), 60),
					"rating": _shown(cabinet.get("location_rating")),
					"access": _shown(cabinet.get("access_note")),
				},
			}
		)
	for wire in package.get("wire_paths") or []:
		length = _number(wire.get("path_length_in"))
		result.append(
			{
				"kind": "WIRE",
				"id": wire.get("id"),
				"type": None,
				"anchor": wire.get("id"),
				"values": {
					"id": _text(wire.get("id"), 60),
					"length": f"{length / 12.0:.1f}'" if length is not None else "",
				},
			}
		)
	for psu in package.get("psus") or []:
		watts = [run_watts(by_id.get(run_id) or {}) for run_id in psu.get("runs") or []]
		known = [value for value in watts if value is not None]
		result.append(
			{
				"kind": "PSU",
				"id": psu.get("id"),
				"type": None,
				"anchor": psu.get("id"),
				"values": {
					"id": _text(psu.get("id"), 60),
					"load": watts_text(sum(known)) if known else "",
					"model": _shown(psu.get("item_code")),
				},
			}
		)
	return result


def tag_texts(objects, views):
	"""``[{kind, id, anchor, lines}]``: each object's tag lines in its view (blank lines dropped); objects
	whose view is None are left out (a group or PSU in None keeps no lines either, so it has no tag here)."""
	from illumenate_lighting.illumenate_lighting.system_design import tag_views

	result = []
	for item in objects:
		view = tag_views.resolve(item["kind"], views, item["id"], item["type"])
		if view == tag_views.NONE:
			continue
		lines = [text for _slot, text in tag_views.lines(item["kind"], view, item["values"]) if text]
		if lines:
			result.append({"kind": item["kind"], "id": item["id"], "anchor": item["anchor"], "lines": lines})
	return result


def _drop_old_tags(writer):
	"""Remove the tags an earlier tagged PDF left (a re-uploaded tagged PDF), so tags are not doubled."""
	from pypdf.generic import ArrayObject, NameObject

	for page in writer.pages:
		annots = page.get("/Annots")
		if annots is None:
			continue
		kept = ArrayObject(
			reference
			for reference in annots.get_object()
			if not str(reference.get_object().get("/NM") or "").lower().startswith(TAG_NAME)
		)
		if len(kept) != len(annots.get_object()):
			page[NameObject("/Annots")] = kept


def _tag(writer, page, rect, offset, lines, group, nm, kind, stamp):
	"""One FreeText tag: ``lines`` in a small white box to the right of the markup's ``rect``, ``offset``
	points below its top (tags of one markup stack)."""
	from pypdf.generic import DictionaryObject, NameObject, NumberObject, TextStringObject

	from illumenate_lighting.illumenate_lighting.system_design import simple_pdf

	leading = TAG_SIZE * 1.2
	width = max(simple_pdf.text_width(line, TAG_SIZE) for line in lines) + 6.0
	height = len(lines) * leading + 4.0
	box = page.cropbox
	left = min(max(rect[0], rect[2]) + TAG_GAP, float(box.right) - width)
	top = max(rect[1], rect[3]) - offset
	top = min(max(top, float(box.bottom) + height), float(box.top))
	content = [b"q 1 1 1 rg 0 0 " + f"{width:.3f} {height:.3f}".encode("ascii") + b" re f", b"0 g"]
	for index, line in enumerate(lines):
		y = height - 2.0 - leading * (index + 1) + 1.5
		content.append(
			f"BT /Helv {TAG_SIZE:.1f} Tf 3 {y:.3f} Td (".encode("ascii")
			+ simple_pdf.encode_text(line)
			+ b") Tj ET"
		)
	content.append(b"Q")
	font = DictionaryObject(
		{
			NameObject("/Type"): NameObject("/Font"),
			NameObject("/Subtype"): NameObject("/Type1"),
			NameObject("/BaseFont"): NameObject("/Helvetica"),
			NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
		}
	)
	resources = DictionaryObject(
		{NameObject("/Font"): DictionaryObject({NameObject("/Helv"): writer._add_object(font)})}
	)
	appearance = _form(writer, width, height, b"\n".join(content), resources)
	_markup(
		writer,
		page,
		{
			NameObject("/Subtype"): NameObject("/FreeText"),
			NameObject("/Rect"): _numbers(left, top - height, left + width, top),
			NameObject("/DA"): TextStringObject(f"0 g /Helv {TAG_SIZE:.0f} Tf"),
			NameObject("/BS"): DictionaryObject({NameObject("/W"): NumberObject(0)}),
			NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance}),
		},
		group,
		nm,
		"\n".join(lines),
		f"{TAG_SUBJECT_PREFIX} {TAG_KIND_NAMES[kind]}",
		stamp,
	)
	return height


def tagged_pdf(data, tags, cad_import, markup_map=None, parsed=None, stamp=None):
	"""A copy of the marked-up PDF ``data`` with ``tags`` (:func:`tag_texts`) beside their markups, on the
	``ilLumenate tags`` layer (an incremental update; tags an earlier tagged PDF left are removed). A tag
	finds its markup through ``markup_map`` (``{NM: id}``); tags with no markup are left out. Returns
	``(bytes, placed, missing)``."""
	from pypdf import PdfWriter

	from illumenate_lighting.illumenate_lighting.system_design import pdf_markups

	if parsed is None:
		parsed = pdf_markups.probe(bytes(data))
	places = markup_places(parsed)
	by_id = {}
	for nm, ref in sorted((markup_map or {}).items()):
		if nm in places and not nm.lower().startswith(TAG_NAME):
			by_id.setdefault(ref, nm)
	writer = PdfWriter(io.BytesIO(bytes(data)), incremental=True)
	_drop_old_tags(writer)
	group = _layer(writer, TAG_LAYER_NAME)
	count, missing, stacked = 0, [], {}
	for tag in tags:
		nm = by_id.get(tag["anchor"])
		if nm is None:
			missing.append(tag["id"])
			continue
		count += 1
		page_number, rect = places[nm]
		offset = stacked.get(nm, 0.0)
		height = _tag(
			writer,
			writer.pages[page_number - 1],
			rect,
			offset,
			tag["lines"],
			group,
			f"{TAG_NAME}{cad_import}-{count}",
			tag["kind"],
			stamp,
		)
		stacked[nm] = offset + height + 1.0
	buffer = io.BytesIO()
	writer.write(buffer)
	return buffer.getvalue(), count, missing


def _bluebeam_record(cad_import, write=False):
	"""The import record (read checks of :func:`import_record`, and schedule write access when ``write``),
	refused unless it is a Bluebeam import with its stored PDF."""
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	record = import_record(cad_import)
	if write:
		schedule_context(record.schedule, write=True)
	if record.source_tool != BLUEBEAM:
		frappe.throw(
			_(
				"The tagged PDF is only made for Bluebeam PDF imports; this import came from {0}. "
				"Choose what tags show in AutoCAD with ILTAGS."
			).format(FAMILY_NAMES.get(record.source_tool, record.source_tool or _("an unknown tool")))
		)
	if not record.get("source_file"):
		frappe.throw(
			_(
				"This import has no stored marked-up PDF (imports before the PDF was kept have none); upload it again"
			)
		)
	return record


def stored_tag_views(record):
	"""The import's tag views (``tag_views_json``, cleaned); Standard everywhere when none are kept."""
	from illumenate_lighting.illumenate_lighting.system_design import tag_views

	try:
		return tag_views.clean_views(_json(record.get("tag_views_json"), {}))
	except ValueError:
		return tag_views.clean_views(None)


@frappe.whitelist(methods=["GET"])
def get_tag_views(cad_import):
	"""What the import's tagged PDF shows (``views``) and what can be chosen: per kind its presets and
	fields, the schedule Types of its runs and groups, and the ids of its tagged objects."""
	from illumenate_lighting.illumenate_lighting.system_design import tag_views

	record = _bluebeam_record(cad_import)
	package, receipt, _counts = stored_data(record)
	objects = tag_objects(package, receipt)
	return {
		"views": stored_tag_views(record),
		"kinds": [
			{
				"kind": kind,
				"label": spec["label"],
				"presets": [{"label": label, "view": view} for label, view in tag_views.presets(kind)],
				"fields": [
					{"field": field, "label": tag_views.FIELD_LABELS[field]} for field in spec["fields"]
				],
				"omit": spec["omit"],
				"ids": [item["id"] for item in objects if item["kind"] == kind],
			}
			for kind, spec in tag_views.KINDS.items()
		],
		"types": sorted(
			{str(item["type"]) for item in objects if item["kind"] in tag_views.TYPED_KINDS and item["type"]}
		),
	}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60)
def save_tag_views(cad_import, views):
	"""Keep what the import's tagged PDF shows (``{kinds, types, objects}``, cleaned); needs schedule write
	access. The schedule's next import starts from these views."""
	from illumenate_lighting.illumenate_lighting.system_design import tag_views

	record = _bluebeam_record(cad_import, write=True)
	try:
		cleaned = tag_views.clean_views(json.loads(views) if isinstance(views, str) else views)
	except ValueError:
		frappe.throw(_("Tag views must be an object"))
	if not frappe.db.has_column(DOCTYPE, "tag_views_json"):
		frappe.throw(_("Tag views need the site to be migrated first"))
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json

	frappe.db.set_value(
		DOCTYPE, record.name, "tag_views_json", canonical_json(cleaned), update_modified=False
	)
	return {"views": cleaned}


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=10, seconds=60)
def download_tagged_pdf(cad_import):
	"""The import's own marked-up PDF with a plan tag beside each run, group, cabinet, wire and PSU markup,
	in the import's tag views (Bluebeam imports only)."""
	from illumenate_lighting.illumenate_lighting.system_design import pdf_markups

	record = _bluebeam_record(cad_import)
	filename, data = source_pdf(record)
	try:
		parsed = pdf_markups.probe(bytes(data))
	except pdf_markups.PdfRefused as error:
		frappe.throw(_("This PDF cannot be read: {0}").format(error))
	markup_map = {
		str(key): str(value)
		for key, value in _json(record.markup_map_json, {}).items()
		if isinstance(value, str)
	}
	package, receipt, _counts = stored_data(record)
	tags = tag_texts(tag_objects(package, receipt), stored_tag_views(record))
	content, _placed, _missing = tagged_pdf(
		data, tags, record.name, markup_map, parsed=parsed, stamp=_pdf_date(record.imported_on)
	)
	_download(f"{_stem(filename, record.name)}-tagged.pdf", content)
