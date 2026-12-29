"""Import an AutoCAD drawing package (``ilq/2``) into a schedule (draw-to-quote plan 2.1-2.6).

The CAD toolkit sends what was drawn: runs with a style (a configuration preset, or a template and
its selections), raw path lengths, rooms, cabinets, PSU locations and wire paths. The server decides
everything else, exactly as for a run configured by hand:

- every tape/neon or linear run is planned through ``portal.configuration.calculate`` (the
  configurators snap cuts, split runs, add leaders and make the part number); an extrusion kit run is a
  kit line (``validate_kit_configuration``, one kit per profile stock length) plus a tape build;
- the dry run (:func:`preview_drawing_import`) marks each run ``ok``, ``needs_choice`` (an option the
  style leaves open) or ``error``, and lists drawn against server length, splits and watts;
- the commit (:func:`commit_drawing_import`) plans again, then saves every build through
  ``portal.configuration.save`` / ``portal.kit_configuration.save`` (receipts keep retries idempotent)
  and adds other-manufacturer lines through ``line_add.append_line``, all in one transaction.

A drawn group (``groups``: ILGROUP, or a run stacked with ILSTACK whose ``copies`` are its members)
is one multi-run group line, built through ``portal.configuration`` with a ``group_request`` exactly as
the portal group editor builds one: one style, Type, room and power plan, its supplies on their own
lines under it. The group line's ``cad_run_id`` is the group id; the receipt lists its members.

Lines keep the run's CAD id in ``cad_run_id``. A re-import matches lines by that id (or the
``erp.line_key`` the receipt wrote into the drawing) and updates them in place; lines whose run is
gone are removed only when the user confirms. A locked or quoted schedule imports into a new version.
The package, receipt and the design site (rooms, cabinets, measured home runs) are kept on an
``ilL-CAD-Import`` record; the System Designer applies the site to a new design.

Prices never enter or leave this module (D6): selections are price-stripped on the way in and only
lengths, splits, watts and part numbers are returned.
"""

import base64
import binascii
import copy
import hashlib
import json
import math
import re
import uuid

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from illumenate_lighting.illumenate_lighting.api.build_artifacts import atomic_build
from illumenate_lighting.illumenate_lighting.portal import drawn_supply
from illumenate_lighting.illumenate_lighting.system_design.drawing_checks import (
	OTHER_FIXTURE_FIELDS,
	dealer_data_problems,
	type_issues,
)

DOCTYPE = "ilL-CAD-Import"
CONTROLLER = "ilL-Spec-Controller"
SCHEDULE = "ilL-Project-Fixture-Schedule"
MAX_BYTES = 5 * 1024 * 1024
EXTENSIONS = ("json", "ilq", "dxf", "pdf")
MAX_DXF_BYTES = 20 * 1024 * 1024
MM_PER_IN = 25.4
MM_PER_FT = 304.8
TAPE_FAMILIES = ("LED Tape", "COB Tape", "LED Neon")
NEON = "LED Neon"
KIT = "Extrusion Kit"
LINEAR = "Linear Fixture"
KIT_SUFFIX = ".K"
OTHER_PREFIX = "OTHER."
CATALOG_STALE_DAYS = 30
LENGTH_TOLERANCE_IN = 0.05
RECEIPT_SCHEMA = "ilq-receipt/1"
SITE_SCHEMA = "cad-site/1"
EDITABLE = ("DRAFT", "READY")
# Scale trust, best first (WP 1.3): a sheet's worst status is the drawing's.
SCALE_ORDER = ("verified", "declared", "unverified")
TAPE_TEMPLATE = "ilL-Tape-Neon-Template"
CUSTOM = "Custom"
# Custom-style lines carry this at the start of their notes, so a re-import can tell them apart.
CUSTOM_NOTE_PREFIX = "Custom drawing style"
CONFIGURED_LINKS = ("configured_fixture", "configured_tape_neon", "configured_group", "ill_item_code")
# CAD feed direction → configurator segment keys per family (tape: inches, linear: millimetres).
TAPE_SEGMENT_KEYS = (
	"ip_rating",
	"start_feed_direction",
	"start_lead_length_inches",
	"end_type",
	"end_feed_direction",
	"end_feed_length_inches",
)
LINEAR_START_KEYS = ("start_feed_direction", "start_power_feed_type", "start_leader_cable_length_mm")
LINEAR_END_KEYS = ("end_feed_direction", "end_power_feed_type", "end_jumper_cable_length_mm")
# Fixture types (ILTYPE): another manufacturer's fixture drawn as a block, one OTHER line per type.
TYPE_FAMILY = "TYPE"
MAX_TEXT = 140
LINE_TEXT_FIELDS = (
	"manufacturer_name",
	"fixture_model_number",
	"trim_info",
	"housing_model_number",
	"driver_model_number",
	"lamp_info",
	"other_finish",
	"dimming_protocol",
	"input_voltage",
)
DEALER_FIELDS = (
	"watts_each",
	"input_voltage_v",
	"voltage_class",
	"third_party_drive",
	"third_party_ma",
	"third_party_dimming",
)
NUMBER_FIELDS = frozenset({"qty", "watts_each", "input_voltage_v", "third_party_ma", "fixture_type_version"})
# What a placed fixture's notes may say, summarised on the line's count detail (value: count).
PLACEMENTS = (
	("mount", "Mount"),
	("label", "Labels"),
	("aim", "Aim"),
	("circuit", "Circuit"),
	("zone", "Zone"),
	("note", "Notes"),
)
FIELD_LABELS = {
	"line_id": "Type",
	"qty": "Qty",
	"location": "Location",
	"notes": "Notes",
	"manufacturer_name": "Manufacturer",
	"fixture_model_number": "Model",
	"trim_info": "Trim",
	"housing_model_number": "Housing",
	"driver_model_number": "Driver",
	"lamp_info": "Lamp",
	"other_finish": "Finish",
	"dimming_protocol": "Dimming",
	"input_voltage": "Input voltage",
	"watts_each": "Watts each",
	"input_voltage_v": "Input volts",
	"voltage_class": "Voltage class",
	"third_party_drive": "Drive",
	"third_party_ma": "Drive mA",
	"third_party_dimming": "Dimming (design)",
	"cad_type_code": "Drawing type",
	"cad_count_detail": "Count detail",
	"fixture_type_ref": "Library type",
	"fixture_type_version": "Library version",
}


# --- Reading the package -----------------------------------------------------------------------


def read_package(
	filename, content, options=None, report=None, schedule=None, file_id=None, summary=None, sources=None
):
	"""The checked package and its SHA-256 from an uploaded file (base64 ``content``).

	A ``.ilq.json`` file is the CAD toolkit's package. A ``.dxf`` is a drawing made without the toolkit
	(plan 6.1): ``dxf_ingest`` turns its ``ILM-*`` layers into a package, using ``options`` for the
	preset and schedule Type of each layer. A ``.pdf`` is a plan marked up in Bluebeam Revu:
	``bluebeam_ingest`` reads its ``IL`` markups (:func:`_pdf_package`). A PDF too large to send inline
	comes as ``file_id``, the user's own upload through the portal's upload pipeline
	(:func:`uploaded_drawing`); ``schedule`` is the schedule being imported into. ``summary`` is the
	Revu Markups Summary sent with a PDF, ``(file name, bytes)`` (:func:`read_summary_upload`); it is
	refused with any other file. ``sources`` (a dict) receives ``pdf`` and ``summary``, ``(file name,
	bytes)`` of what was read, so the commit can keep them.
	"""
	from illumenate_lighting.illumenate_lighting.system_design.ilq_schema import PackageError, parse_package

	if file_id:
		# Uploads are for marked-up PDFs too large to send inline; nothing else is read from one.
		if filename and not str(filename).strip().lower().endswith(".pdf"):
			frappe.throw(_("Only a marked-up PDF can be sent as an upload"))
		upload_name, data = uploaded_drawing(file_id, schedule)
		if not str(upload_name or "").strip().lower().endswith(".pdf"):
			frappe.throw(_("Only a marked-up PDF can be sent as an upload"))
		filename = filename or upload_name
	name = str(filename or "").strip().lower()
	extension = name.rsplit(".", 1)[-1] if "." in name else ""
	if extension not in EXTENSIONS:
		frappe.throw(
			_("Upload the .ilq.json file the CAD toolkit wrote (ILQUOTE), an ASCII .dxf or a Bluebeam PDF")
		)
	if not file_id:
		limit = MAX_DXF_BYTES if extension == "dxf" else MAX_PDF_BYTES if extension == "pdf" else MAX_BYTES
		if not isinstance(content, str) or not content:
			frappe.throw(_("The file is empty"))
		if len(content) > (limit * 4) // 3 + 4:
			frappe.throw(_("The file is larger than {0} MB").format(limit // (1024 * 1024)))
		try:
			data = base64.b64decode(content, validate=True)
		except (binascii.Error, ValueError):
			frappe.throw(_("The file could not be read"))
	if not data:
		frappe.throw(_("The file is empty"))
	if summary is not None and extension != "pdf":
		frappe.throw(_("A Markups Summary goes with a Bluebeam PDF only"))
	if extension == "pdf":
		data_package = _pdf_package(data, str(filename), options, report, schedule, summary)
		if isinstance(sources, dict):
			sources["pdf"] = (str(filename), bytes(data))
			if summary is not None:
				sources["summary"] = summary
	elif extension == "dxf":
		from illumenate_lighting.illumenate_lighting.portal.dxf_ingest import DxfError, package_from_dxf

		try:
			data_package = package_from_dxf(data, str(filename), _options(options), report=report)
		except DxfError as error:
			frappe.throw(str(error))
	else:
		data_package = data
	try:
		package = parse_package(data_package)
	except PackageError as error:
		frappe.throw(_("This is not a valid drawing package: {0}").format("; ".join(error.problems[:5])))
	except UnicodeDecodeError:
		frappe.throw(_("The file could not be read"))
	return package, hashlib.sha256(data).hexdigest()


# --- Bluebeam PDFs (WP5, WP6) ----------------------------------------------------------------------

# A parsed PDF is kept between the preview and the commit (same bytes, options and previous ids). The
# limits are the upload's (20 MiB, 500 pages); no background job: the reader only walks the PDF's objects.
PDF_CACHE_PREFIX = "ill_bluebeam_package:"
PDF_CACHE_SECONDS = 30 * 60
PDF_OPTION_KEYS = ("types", "presets", "kit")


def _pdf_package(data, filename, options, report, schedule_name, summary=None):
	"""The package ``bluebeam_ingest`` reads from a marked-up PDF, with the user's CAD catalog and the
	ids the schedule's previous import gave each markup (``markup_map_json``) and the Markups Summary
	sent with it, if any; cached by the SHA-256 of both files."""
	from illumenate_lighting.illumenate_lighting.portal.bluebeam_ingest import BluebeamError, package_from_pdf

	chosen = _options(options)
	wanted = {
		key: chosen[key] for key in PDF_OPTION_KEYS if isinstance(chosen.get(key), dict) and chosen[key]
	}
	wanted["markup_map"] = previous_markup_map(schedule_name) if schedule_name else {}
	key = (
		PDF_CACHE_PREFIX
		+ hashlib.sha256(
			"\n".join(
				(
					str(frappe.session.user),
					hashlib.sha256(data).hexdigest(),
					str(filename),
					json.dumps(wanted, sort_keys=True, default=str),
					str(summary[0]) if summary else "",
					hashlib.sha256(summary[1]).hexdigest() if summary else "",
				)
			).encode()
		).hexdigest()
	)
	cached = frappe.cache().get_value(key)
	if isinstance(cached, dict) and cached.get("package"):
		package, found = copy.deepcopy(cached["package"]), copy.deepcopy(cached.get("report") or {})
	else:
		found = {}
		try:
			package = package_from_pdf(
				bytes(data), filename, wanted, report=found, catalog=_pdf_catalog(), summary=summary
			)
		except BluebeamError as error:
			frappe.throw(str(error))
		frappe.cache().set_value(key, {"package": package, "report": found}, expires_in_sec=PDF_CACHE_SECONDS)
	if isinstance(report, dict):
		report.update(found)
	return package


def _pdf_catalog():
	"""The user's CAD catalog; a fixture type code listed twice (company and Global) keeps the one
	``fixture_types.find_by_code`` picks, as a DXF's ``ILM-FIX`` layers do."""
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog

	catalog = cad_catalog.cad_catalog()
	rows = catalog.get("library_types") or []
	codes = [str(row.get("code") or "").upper() for row in rows]
	repeated = {code for code in codes if code and codes.count(code) > 1}
	if not repeated:
		return catalog
	from illumenate_lighting.illumenate_lighting.portal import fixture_types

	keep = {}
	for code in repeated:
		row = fixture_types.find_by_code(code)
		keep[code] = row.get("name") if row else None
	rows = [
		row
		for row in rows
		if str(row.get("code") or "").upper() not in repeated
		or row.get("id") == keep[str(row["code"]).upper()]
	]
	return {**catalog, "library_types": rows}


def previous_markup_map(schedule_name):
	"""``{markup name: id}`` of the schedule's newest import, so a re-uploaded PDF keeps its ids."""
	if not frappe.db.exists("DocType", DOCTYPE) or not frappe.db.has_column(DOCTYPE, "markup_map_json"):
		return {}
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name},
		fields=["markup_map_json"],
		order_by="creation desc",
		limit=1,
	)
	try:
		value = json.loads((rows[0].get("markup_map_json") if rows else None) or "{}")
	except ValueError:
		return {}
	return {str(k): str(v) for k, v in value.items() if isinstance(v, str)} if isinstance(value, dict) else {}


def previous_tag_views(schedule_name):
	"""The tag views of the schedule's newest import (``tag_views_json``), so the next tagged PDF matches."""
	from illumenate_lighting.illumenate_lighting.system_design import tag_views

	if (
		not schedule_name
		or not frappe.db.exists("DocType", DOCTYPE)
		or not frappe.db.has_column(DOCTYPE, "tag_views_json")
	):
		return tag_views.clean_views(None)
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name},
		fields=["tag_views_json"],
		order_by="creation desc",
		limit=1,
	)
	try:
		return tag_views.clean_views(json.loads((rows[0].get("tag_views_json") if rows else None) or "{}"))
	except ValueError:
		return tag_views.clean_views(None)


def uploaded_drawing(file_id, schedule_name):
	"""``(file name, bytes)`` of a marked-up PDF too large to send inline, uploaded first through the
	portal's pipeline (``portal.files.upload``). It must be the user's own private upload, unbound or
	bound to this schedule, still a valid PDF with the SHA-256 taken at upload. It is read, not moved."""
	from illumenate_lighting.illumenate_lighting.portal.file_validation import stored_bytes, validate_content
	from illumenate_lighting.illumenate_lighting.portal.files import UPLOAD_DOCTYPE

	try:
		file = frappe.get_doc("File", str(file_id or "").strip())
	except frappe.DoesNotExistError:
		frappe.throw(_("The uploaded drawing was not found; upload it again"))
	if file.attached_to_doctype != UPLOAD_DOCTYPE or not file.is_private:
		frappe.throw(_("Use a verified private upload"), frappe.PermissionError)
	artifact = frappe.get_doc(UPLOAD_DOCTYPE, file.attached_to_name)
	if artifact.requested_by != frappe.session.user or artifact.file != file.name:
		frappe.throw(_("This upload is unavailable"), frappe.PermissionError)
	bound = artifact.parent_type or artifact.parent_name
	if bound and (artifact.parent_type, artifact.parent_name) != (SCHEDULE, schedule_name):
		frappe.throw(_("The upload belongs to another request"), frappe.PermissionError)
	if artifact.state not in ("STAGING", "FINALIZED"):
		frappe.throw(_("The upload is not ready"))
	content = stored_bytes(file)
	try:
		metadata = validate_content(file.file_name, content)
	except ValueError as error:
		frappe.throw(str(error))
	if metadata["sha256"] != artifact.sha256 or metadata["mime_type"] != "application/pdf":
		frappe.throw(_("Uploaded content changed; upload the file again"))
	return file.file_name, content


SUMMARY_EXTENSIONS = ("csv", "xml", "txt")
MAX_SUMMARY_BYTES = 20 * 1024 * 1024


def read_summary_upload(schedule_name, summary_file_id=None, summary_content=None, summary_filename=None):
	"""``(file name, bytes)`` of the Revu Markups Summary sent with a PDF, or None.

	Inline as base64 ``summary_content`` with its ``summary_filename``, or ``summary_file_id``: the user's
	own private File (an upload of theirs, unattached or attached to this schedule or to their portal
	upload). A ``.csv``, ``.xml`` or ``.txt`` file of at most 20 MB; the reader parses it without
	executing anything (``bluebeam_ingest.read_summary``)."""
	if not summary_file_id and not summary_content:
		return None
	if summary_file_id:
		from illumenate_lighting.illumenate_lighting.portal.file_validation import stored_bytes
		from illumenate_lighting.illumenate_lighting.portal.files import UPLOAD_DOCTYPE

		try:
			file = frappe.get_doc("File", str(summary_file_id).strip())
		except frappe.DoesNotExistError:
			frappe.throw(_("The uploaded Markups Summary was not found; upload it again"))
		if not file.is_private or file.owner != frappe.session.user:
			frappe.throw(_("Use a private upload of your own"), frappe.PermissionError)
		attached = (file.attached_to_doctype or None, file.attached_to_name or None)
		if attached != (None, None) and attached != (SCHEDULE, schedule_name):
			if attached[0] != UPLOAD_DOCTYPE:
				frappe.throw(_("The upload belongs to another request"), frappe.PermissionError)
			artifact = frappe.get_doc(UPLOAD_DOCTYPE, attached[1])
			if artifact.requested_by != frappe.session.user:
				frappe.throw(_("This upload is unavailable"), frappe.PermissionError)
		name = summary_filename or file.file_name
		if int(file.file_size or 0) > MAX_SUMMARY_BYTES:
			frappe.throw(_("The Markups Summary is larger than 20 MB"))
		data = stored_bytes(file)
	else:
		name = summary_filename
		if not isinstance(summary_content, str) or len(summary_content) > (MAX_SUMMARY_BYTES * 4) // 3 + 4:
			frappe.throw(_("The Markups Summary is larger than 20 MB"))
		try:
			data = base64.b64decode(summary_content, validate=True)
		except (binascii.Error, ValueError):
			frappe.throw(_("The Markups Summary could not be read"))
	name = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()[:140]
	if _extension(name) not in SUMMARY_EXTENSIONS:
		frappe.throw(_("Upload the Markups Summary as the CSV or XML file Revu exports"))
	if not isinstance(data, (bytes, bytearray)) or not data:
		frappe.throw(_("The Markups Summary is empty"))
	if len(data) > MAX_SUMMARY_BYTES:
		frappe.throw(_("The Markups Summary is larger than 20 MB"))
	return name, bytes(data)


# --- Overrides (ILOVERRIDE) ----------------------------------------------------------------------

OVERRIDE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,59}$")
MAX_OVERRIDES = 500


def clean_overrides(value):
	"""``[{code, ref, note}]`` accepted in the preview (``options.overrides``): a check code, the ref it
	is on, and a reason of at least 3 characters, as ILOVERRIDE records them; one per code and ref."""
	if value in (None, ""):
		return []
	if not isinstance(value, list) or len(value) > MAX_OVERRIDES:
		frappe.throw(_("Invalid overrides"))
	result, seen = [], set()
	for item in value:
		if not isinstance(item, dict):
			frappe.throw(_("Invalid overrides"))
		code = str(item.get("code") or "").strip()
		ref = " ".join(str(item.get("ref") or "").split())
		note = " ".join(str(item.get("note") or "").split())
		if not OVERRIDE_CODE.match(code) or not ref or len(ref) > 60:
			frappe.throw(_("Invalid override of {0}").format(code[:60] or "?"))
		if len(note) < 3:
			frappe.throw(
				_("Give a reason of at least 3 characters for accepting {0} on {1}").format(code, ref)
			)
		if (code, ref) in seen:
			continue
		seen.add((code, ref))
		result.append({"code": code, "ref": ref, "note": note[:1000]})
	return result


def previous_overrides(schedule_name):
	"""The overrides the schedule's latest committed import kept (``overrides_json``)."""
	if (
		not schedule_name
		or not frappe.db.exists("DocType", DOCTYPE)
		or not frappe.db.has_column(DOCTYPE, "overrides_json")
	):
		return []
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name, "status": "Committed"},
		fields=["overrides_json"],
		order_by="creation desc",
		limit=1,
	)
	try:
		value = json.loads((rows[0].get("overrides_json") if rows else None) or "[]")
	except ValueError:
		return []
	try:
		return clean_overrides(value)
	except Exception:
		return []


def portal_overrides(options, schedule_name):
	"""``(overrides, source)``: ``options.overrides`` when the request sends them (the preview's list,
	even empty), else the latest committed import's (``previous``)."""
	chosen = _options(options)
	if "overrides" in chosen:
		return clean_overrides(chosen.get("overrides")), "options"
	found = previous_overrides(schedule_name)
	return found, "previous" if found else "none"


def apply_portal_overrides(package, report, overrides):
	"""Put ``overrides`` into the package's ``check.overrides`` (after the drawing's own, as ILOVERRIDE
	writes them) so the server checks skip what they cover, and drop the reader warnings they cover."""
	from illumenate_lighting.illumenate_lighting.system_design import drawing_checks

	check = package.setdefault("check", {"errors": 0, "warnings": 0})
	own = list(check.get("overrides") or [])
	keys = {(item.get("code"), item.get("ref")) for item in own}
	merged = own + [item for item in overrides if (item["code"], item["ref"]) not in keys]
	check["overrides"] = merged[:MAX_OVERRIDES]
	if isinstance(report, dict) and report.get("issues"):
		report["all_issues"] = list(report["issues"])
		report["issues"] = [
			issue
			for issue in report["issues"]
			if issue.get("severity") != "warning" or not drawing_checks.overridden(issue, check["overrides"])
		]
	return package


def issue_list(checks, reader, overrides):
	"""Every check and reader issue of the preview with ``accepted`` (the override's note) and
	``can_accept``: server checks and reader warnings can be accepted; a markup the reader could not
	read must be fixed in the drawing."""
	from illumenate_lighting.illumenate_lighting.system_design import drawing_checks

	notes = {(item.get("code"), item.get("ref")): item.get("note") for item in overrides or []}
	result = []
	for source, issues in (("check", checks), ("reader", (reader or {}).get("all_issues") or [])):
		for issue in issues:
			if issue.get("severity") not in ("error", "warning"):
				continue
			accepted = notes.get((issue.get("code"), issue.get("ref")))
			if accepted is None and drawing_checks.overridden(issue, overrides):
				accepted = ""
			result.append(
				{
					"code": issue.get("code"),
					"ref": issue.get("ref"),
					"severity": issue.get("severity"),
					"text": issue.get("text"),
					"source": source,
					"accepted": accepted,
					"can_accept": source == "check" or issue.get("severity") == "warning",
				}
			)
	return result


def reader_issues(report):
	"""The PDF reader's issues on a run or control of the package: errors fail its row, warnings are
	messages on it (as the server checks do)."""
	return [
		issue
		for issue in (report or {}).get("issues") or []
		if issue.get("kept") and issue.get("severity") in ("error", "warning")
	]


def reader_rows(report):
	"""An error row for each markup the PDF reader could not use, so the import waits for the fix."""
	return [
		{
			"id": issue["ref"],
			"fixture_type": "",
			"family": "MARKUP",
			"style": issue.get("subject") or "",
			"status": "error",
			"messages": [issue["text"]],
			"parts": [],
			"markup": {"code": issue["code"], "page": issue.get("page")},
		}
		for issue in (report or {}).get("issues") or []
		if issue.get("severity") == "error" and not issue.get("kept")
	]


def reader_warnings(report):
	"""Reader warnings that belong to no row (a fixture type not in the library, a loose wire end...)."""
	return [
		issue["text"]
		for issue in (report or {}).get("issues") or []
		if issue.get("severity") == "warning" and not issue.get("kept")
	]


def held_removals(removals, report):
	"""Removals without the lines of markups the reader could not use this time (never a removal)."""
	held = {issue["held"] for issue in (report or {}).get("issues") or [] if issue.get("held")}
	if not held:
		return removals
	return [
		row
		for row in removals
		if row["id"] not in held
		and not (str(row["id"]).endswith(KIT_SUFFIX) and row["id"][: -len(KIT_SUFFIX)] in held)
	]


def _options(value):
	if value in (None, ""):
		return {}
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("Invalid DXF options"))
	if not isinstance(value, dict):
		frappe.throw(_("Invalid DXF options"))
	return value


def clean_selections(selections):
	"""``(selections, dropped keys)``: price, MSRP and cost keys never reach the configurator (D6)."""
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import is_price_key, strip_prices

	selections = selections if isinstance(selections, dict) else {}
	dropped = sorted(key for key in selections if is_price_key(key))
	return strip_prices(selections), dropped


# --- Segments: drawn geometry → configurator segments ----------------------------------------


def drawn_length_in(run):
	return round(sum(float(segment["path_length_in"]) for segment in run["segments"]), 4)


def _style_segment(style, index):
	defaults = [item for item in (style.get("segments") or []) if isinstance(item, dict)]
	if not defaults:
		return {}
	return dict(defaults[min(index, len(defaults) - 1)])


def segment_length_prefix(family):
	"""The key prefix a family's engine reads a segment's length from.

	The LED Neon engine reads ``fixture_length_*`` (``_parse_neon_fixture_length``); tape and COB read
	``tape_length_*``. A neon segment sent as ``tape_length_*`` has no length, so no runs are planned.
	"""
	return "fixture" if family == NEON else "tape"


def tape_segments(run, style, family=None):
	"""Tape/neon ``segments_json``: lengths in inches; feeds and leaders from CAD, else the style.

	FAMILY picks the length keys: ``fixture_length_*`` for LED Neon, ``tape_length_*`` otherwise.
	"""
	prefix = segment_length_prefix(family)
	result = []
	for index, segment in enumerate(run["segments"]):
		base = _style_segment(style, index)
		item = {key: base[key] for key in TAPE_SEGMENT_KEYS if base.get(key) not in (None, "")}
		item[prefix + "_length_value"] = round(float(segment["path_length_in"]), 4)
		item[prefix + "_length_unit"] = "in"
		if index == 0:
			if segment.get("start_feed"):
				item["start_feed_direction"] = segment["start_feed"]
			if segment.get("lead_length_in") is not None:
				item["start_lead_length_inches"] = float(segment["lead_length_in"])
		else:
			item.pop("start_feed_direction", None)
			item.pop("start_lead_length_inches", None)
		jumper = segment.get("end_type") == "JUMPER" and index < len(run["segments"]) - 1
		item["end_type"] = "Jumper" if jumper else "Endcap"
		if jumper:
			if segment.get("jumper_length_in") is not None:
				item["end_feed_length_inches"] = float(segment["jumper_length_in"])
			item.setdefault("end_feed_direction", item.get("start_feed_direction") or "End")
		else:
			item.pop("end_feed_direction", None)
			item.pop("end_feed_length_inches", None)
		result.append(item)
	return result


def fill_neon_ip_rating(request):
	"""LED Neon segments carry the style's IP rating: the neon configurator requires one on every segment.

	A segment that already has one (a preset's own segments) keeps it. Other families are untouched.
	"""
	if request.get("family") != NEON:
		return request
	rating = (request.get("selections") or {}).get("ip_rating")
	if rating:
		for segment in request.get("segments") or []:
			if not segment.get("ip_rating"):
				segment["ip_rating"] = rating
	return request


def missing_ip_rating(request):
	"""True when an LED Neon request still has a segment without an IP rating (a choice to ask for)."""
	return request.get("family") == NEON and any(
		not segment.get("ip_rating") for segment in request.get("segments") or []
	)


def linear_segments(run, style):
	"""Linear fixture engine segments: whole millimetres; start/end details from CAD, else the style."""
	result = []
	count = len(run["segments"])
	for index, segment in enumerate(run["segments"]):
		base = _style_segment(style, index)
		item = {
			"segment_index": index,
			"requested_length_mm": round(float(segment["path_length_in"]) * MM_PER_IN),
		}
		if index == 0:
			item.update({key: base[key] for key in LINEAR_START_KEYS if base.get(key) not in (None, "")})
			if segment.get("start_feed"):
				item["start_feed_direction"] = segment["start_feed"]
			if segment.get("lead_length_in") is not None:
				item["start_leader_cable_length_mm"] = round(float(segment["lead_length_in"]) * MM_PER_IN)
		jumper = segment.get("end_type") == "JUMPER" and index < count - 1
		item["end_type"] = "Jumper" if jumper else "Endcap"
		if jumper:
			item.update({key: base[key] for key in LINEAR_END_KEYS if base.get(key) not in (None, "")})
			if segment.get("jumper_length_in") is not None:
				item["end_jumper_cable_length_mm"] = round(float(segment["jumper_length_in"]) * MM_PER_IN)
		result.append(item)
	return result


def kit_quantity(length_in, stock_length_mm):
	"""Kits for a drawn run: whole profile sticks covering it (the kit is one stick and its parts)."""
	if not stock_length_mm or stock_length_mm <= 0:
		return None
	return max(1, math.ceil(length_in * MM_PER_IN / float(stock_length_mm) - 1e-9))


def requests_for(run):
	"""``[(part, request)]`` the run saves: one configured build, or a kit plus its tape build."""
	style = run["style"]
	selections, _dropped = clean_selections(style.get("selections"))
	if style["family"] == KIT:
		tape = style["tape"]
		tape_selections, _dropped = clean_selections(tape.get("selections"))
		kit = {
			"kit_template": style["template"],
			**{k: v for k, v in selections.items() if k != "kit_template"},
		}
		return [
			(
				"tape",
				fill_neon_ip_rating(
					{
						"family": tape["family"],
						"template": tape["template"],
						"selections": tape_selections,
						"segments": tape_segments(run, {}, tape["family"]),
					}
				),
			),
			("kit", {"family": KIT, "template": style["template"], "selections": kit}),
		]
	if style["family"] == LINEAR:
		return [
			(
				"build",
				{
					"family": LINEAR,
					"template": style["template"],
					"selections": {
						**selections,
						"fixture_template_code": selections.get("fixture_template_code") or style["template"],
						"segments": linear_segments(run, style),
					},
					"segments": None,
				},
			)
		]
	return [
		(
			"build",
			fill_neon_ip_rating(
				{
					"family": style["family"],
					"template": style["template"],
					"selections": selections,
					"segments": tape_segments(run, style, style["family"]),
				}
			),
		)
	]


# What a kit needs chosen (the kit configurator's required keys besides the template). In the import
# dialog's choices they are namespaced ``kit.<key>`` so they never mix with the tape's own options.
KIT_CHOICE_KEYS = ("finish", "lens_appearance", "mounting_method")
KIT_CHOICE_PREFIX = "kit."


def kit_missing(selections):
	"""The kit choices a kit request still lacks, as dialog keys (``kit.finish`` ...)."""
	return [KIT_CHOICE_PREFIX + key for key in KIT_CHOICE_KEYS if not selections.get(key)]


def style_text(style):
	"""How the preview names a run's style: the preset, or the template; a kit adds its choices and tape."""
	text = style.get("preset") or style.get("template")
	if style.get("family") == KIT and not style.get("preset"):
		selections = style.get("selections") or {}
		chosen = [str(selections[key]) for key in KIT_CHOICE_KEYS if selections.get(key)]
		tape = (style.get("tape") or {}).get("template")
		text = f"{text} ({', '.join(chosen)})" if chosen else text
		if tape:
			text = f"{text} + {tape}"
	return text


def cad_id(run_id, part):
	return run_id + KIT_SUFFIX if part == "kit" else run_id


# --- Groups: drawn runs quoted as one multi-run group line ------------------------------------


def group_of_run(package):
	"""``{run id: group}`` for every run a group lists."""
	return {run_id: group for group in package.get("groups") or [] for run_id in group.get("runs") or []}


def group_members(group, runs_by_id):
	"""``[(run, copy, label, member id)]`` in drawing order; a stacked run gives one member per copy."""
	members = []
	for run_id in group.get("runs") or []:
		run = runs_by_id.get(run_id)
		if run is None:
			continue
		copies = int(run.get("copies") or 1)
		stem = str(run.get("label") or "").strip()
		for number in range(1, copies + 1):
			if stem:
				label = f"{stem} {number}" if copies > 1 else stem
			else:
				label = f"{run_id} ({number})" if copies > 1 else run_id
			members.append((run, number, label[:100], f"{run_id}#{number}"))
	return members


def group_member_segments(run, style, family):
	"""One member's segments in the units the group contract reads: millimetres, leaders and jumpers.

	The lengths are the single-run import's (``linear_segments`` / ``tape_segments``), given as
	``requested_length_mm`` so tape, COB and neon all read them the same way.
	"""
	if family == LINEAR:
		return linear_segments(run, style)
	segments = []
	prefix = segment_length_prefix(family)
	built = fill_neon_ip_rating(
		{"family": family, "selections": style.get("selections") or {}, "segments": tape_segments(run, style, family)}
	)
	for item in built["segments"]:
		item = dict(item)
		inches = item.pop(prefix + "_length_value")
		item.pop(prefix + "_length_unit", None)
		item["requested_length_mm"] = round(float(inches) * MM_PER_IN, 4)
		segments.append(item)
	return segments


def group_request_for(group, members, family, template, selections):
	"""``(group_request, ignored keys)``: the request the portal group editor would send for GROUP.

	Like the editor, the style's options the group shares are kept, its power options become the
	group's power policy, and anything else (a single run's feed type, its own segments) is not used.
	The drawing's power choice wins over the style's.
	"""
	from illumenate_lighting.illumenate_lighting.api.group_contract import SHARED_FIELDS

	shared_fields = SHARED_FIELDS[family]
	shared = {
		key: value for key, value in selections.items() if key in shared_fields and value not in (None, "")
	}
	power_choice = group.get("power") or {}
	include = bool(power_choice.get("include_supplies", True))
	power = {
		"include_power_supply": include,
		"dimming_protocol_code": selections.get("dimming_protocol_code") or None,
		"override_max_run_ft": power_choice.get("override_max_run_ft")
		or selections.get("override_max_run_ft")
		or None,
	}
	if include:
		# Included supplies go on their own schedule line under the group, as the portal editor saves them.
		power["separate_supply_line"] = True
	if (power_choice.get("allocation") or "grouped") == "grouped":
		power["power_allocation"] = "grouped"
	if family == LINEAR and selections.get("equal_length_runs"):
		power["equal_length_runs"] = True
	used = set(shared_fields) | set(GROUP_POWER_KEYS) | set(GROUP_NOT_OPTIONS)
	ignored = sorted(key for key in selections if key not in used)
	request = {
		"schema_version": 3,
		"family": family,
		"template": template,
		"shared": shared,
		"power": power,
		"members": [
			{"member_id": member_id, "label": label, "input": {"segments": segments}}
			for (_run, _copy, label, member_id), segments in members
		],
	}
	return request, ignored


# The style keys a group plans once for every member, and keys that are not options at all.
GROUP_POWER_KEYS = (
	"include_power_supply",
	"dimming_protocol_code",
	"override_max_run_ft",
	"equal_length_runs",
	"power_allocation",
)
GROUP_NOT_OPTIONS = ("fixture_template_code", "tape_neon_template", "segments", "segments_json")
GROUP_FAMILIES = (LINEAR, *TAPE_FAMILIES)


def member_rows(result, request):
	"""Each member's built figures (inches, watts) in the dealer's order, from a group preview."""
	ids = {}
	presentation = result.get("presentation") or []
	for raw, shown in zip(request["members"], presentation, strict=False):
		ids[shown.get("member_key")] = raw.get("member_id")
	rows = []
	for run in result.get("runs") or []:
		member_id = ids.get(run.get("member_key")) or ""
		run_id, _sep, copy = member_id.rpartition("#")
		requested = run.get("requested_length_mm")
		made = run.get("manufactured_length_mm")
		rows.append(
			{
				"member_key": run.get("member_key"),
				"label": run.get("label"),
				"run": run_id or None,
				"copy": int(copy) if copy.isdigit() else None,
				"drawn_length_in": round(float(requested) / MM_PER_IN, 2) if requested else None,
				"server_length_in": round(float(made) / MM_PER_IN, 2) if made else None,
				"leader_in": round(float(run["leader_length_mm"]) / MM_PER_IN, 2)
				if run.get("leader_length_mm")
				else None,
				"circuits": run.get("circuits"),
				"watts": run.get("watts"),
			}
		)
	return rows


def supply_rows(result):
	plan = (result.get("build") or {}).get("power_plan") or {}
	return [
		{"item_code": row.get("driver_item"), "qty": row.get("qty")}
		for row in plan.get("drivers") or []
		if row.get("driver_item")
	]


def request_fingerprint(request):
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import fingerprint

	return fingerprint({key: request.get(key) for key in ("family", "template", "selections", "segments")})


# --- Planning ----------------------------------------------------------------------------------


def _messages(result):
	texts = []
	for message in result.get("messages") or []:
		text = message.get("text") if isinstance(message, dict) else str(message)
		if text and (
			not isinstance(message, dict) or message.get("severity") in (None, "warning", "error", "info")
		):
			texts.append(str(text))
	return texts[:8]


def summarize_build(family, result):
	"""Lengths, splits, watts and part number from a configurator result; never prices."""
	validation = result.get("validation") or result
	computed = validation.get("computed") or {}
	if family == LINEAR:
		length_mm = computed.get("manufacturable_overall_length_mm") or 0
	else:
		length_mm = computed.get("manufacturable_length_mm") or 0
	segments = []
	for segment in computed.get("segments") or []:
		# Tape/neon: each drawn segment's built length. Linear: each profile/lens stick cut.
		mm = segment.get("manufacturable_length_mm") or segment.get("profile_cut_len_mm")
		if mm:
			segments.append(round(float(mm) / MM_PER_IN, 2))
	runs = []
	from illumenate_lighting.illumenate_lighting.api.tape_strips import physical_runs

	# A multi-strip fixture's run rows are circuits (one per leader); list each physical run once.
	for item in physical_runs(computed.get("runs") or []):
		mm = item.get("run_len_mm") or item.get("tape_length_mm")
		if mm:
			runs.append(round(float(mm) / MM_PER_IN, 2))
	return {
		"part_number": validation.get("part_number") or result.get("part_number"),
		"server_length_in": round(float(length_mm) / MM_PER_IN, 2) if length_mm else None,
		"segments_in": segments,
		"runs_count": computed.get("runs_count") or (len(runs) or None),
		"runs_in": runs,
		"max_run_ft": computed.get("max_run_ft_effective"),
		"watts": computed.get("total_watts"),
		"assembly_mode": computed.get("assembly_mode"),
		"input_hash": result.get("input_hash"),
		# Only for a multi-strip fixture, whose runs_count counts circuits (leaders).
		**(
			{"physical_runs_count": computed["physical_runs_count"]}
			if computed.get("physical_runs_count")
			else {}
		),
	}


class Planner:
	"""Plans a package against a schedule; lookups are shared across runs."""

	def __init__(self, schedule, package, is_sales_staff, choices=None, type_options=None, budget=False):
		self.schedule = schedule
		self.package = package
		self.is_sales_staff = is_sales_staff
		self.choices = choices or {}
		self.type_options = type_options or {}
		# A budget import (BUDGET_NOTE): power planning never stops it; a run or group whose supplies
		# cannot be planned is quoted without them. ``no_power`` is set while such a run is planned again.
		self.budget = bool(budget)
		self.no_power = False
		self.replaced = []
		# Lines a fixture type took over by its receipt line_key (a renamed type keeps its line).
		self.claimed = set()
		# Keys whose lines stay although their row is an error (an error is never a removal).
		self.held = set()
		self.libraries = {}
		self.dimmings = {}
		self.templates = {}
		self.kit_stock = {}
		self.controls = {}
		self.by_cad_id = {}
		self.by_line_key = {}
		# Supplies drawn with ILPSU: the runs they feed are built without supplies of their own.
		self.supplies = drawn_supply.drawn_supplies(package)
		# A budget import sets aside a drawn supply whose Item cannot be ordered: its runs get estimated
		# supplies of their own, and plan_supplies notes it.
		self.set_aside = self.unorderable_supplies() if self.budget else {}
		for psu_id in self.set_aside:
			self.supplies.pop(psu_id, None)
		self.covered, self.partial_groups = drawn_supply.covered_runs(package, self.supplies)
		for line in schedule.lines:
			if line.get("cad_run_id"):
				self.by_cad_id.setdefault(line.cad_run_id, line)
			if line.get("line_key"):
				self.by_line_key[line.line_key] = line

	# The template must still be offered to this user (D: plan "unknown templates are errors").
	def template_problem(self, family, template):
		key = (family, template)
		if key not in self.templates:
			from illumenate_lighting.illumenate_lighting.portal.presets import (
				FAMILY_DOCTYPES,
				template_problem,
			)

			if family not in FAMILY_DOCTYPES:
				self.templates[key] = _("{0} is not a product family the drawing import can build").format(
					family
				)
			else:
				self.templates[key] = template_problem(family, template)
		return self.templates[key]

	def kit_stock_length(self, template):
		if template not in self.kit_stock:
			self.kit_stock[template] = frappe.db.get_value(
				"ilL-Extrusion-Kit-Template", template, "profile_stock_length_mm"
			)
		return self.kit_stock[template]

	def match(self, run, part):
		"""The existing line this run (or its kit part) updates, or ``None``."""
		line = self.by_cad_id.get(cad_id(run["id"], part))
		if line is None and part != "kit":
			key = (run.get("erp") or {}).get("line_key")
			candidate = self.by_line_key.get(key) if key else None
			if candidate is not None and not candidate.get("cad_run_id"):
				line = candidate
		return line

	def calculate(self, request):
		from illumenate_lighting.illumenate_lighting.portal import configuration

		return configuration.calculate(
			request["family"],
			request["selections"],
			template=request["template"],
			segments=request.get("segments"),
		)

	def validate_kit(self, selections):
		from illumenate_lighting.illumenate_lighting.api.extrusion_kit_configurator import (
			validate_kit_configuration,
		)

		return validate_kit_configuration(dict(selections))

	def apply_choices(self, run, request, kit=False):
		"""The run's answered choices merged into REQUEST's selections. Kit choices are ``kit.<key>`` in
		the dialog: they go to the kit request only (``kit``), the rest to the build or tape request."""
		chosen = self.choices.get(run["id"]) or {}
		if isinstance(chosen, dict):
			clean, _dropped = clean_selections(chosen)
			picked = {}
			for key, value in clean.items():
				if value in (None, ""):
					continue
				if str(key).startswith(KIT_CHOICE_PREFIX):
					if kit:
						picked[str(key)[len(KIT_CHOICE_PREFIX) :]] = value
				elif not kit:
					picked[key] = value
			request["selections"] = {**request["selections"], **picked}
		return request

	def plan_run(self, run):
		"""``(row, saves)`` for an ungrouped run; on a budget import a run whose build fails is planned again
		without its own supplies, and kept that way when that works."""
		replaced = len(self.replaced)
		row, saves = self._plan_run(run)
		if not (self.budget and row["status"] == "error" and run["id"] not in self.covered):
			return row, saves
		first = self.replaced[replaced:]
		del self.replaced[replaced:]
		self.no_power = True
		try:
			retry, retry_saves = self._plan_run(run)
		finally:
			self.no_power = False
		if retry["status"] == "error":
			self.replaced[replaced:] = first
			return row, saves
		retry["budget_power"] = True
		retry["messages"].append(budget_note(row["messages"]))
		return retry, retry_saves

	def _plan_run(self, run):
		row = {
			"id": run["id"],
			"handle": run["handle"],
			"fixture_type": run["fixture_type"],
			"room": run.get("room"),
			"family": run["style"]["family"],
			"template": run["style"]["template"],
			"style": style_text(run["style"]),
			"drawn_length_in": drawn_length_in(run),
			"status": "ok",
			"messages": [],
			"parts": [],
		}
		if run["id"] in self.covered:
			row["messages"].append(_("Powered by drawn supply {0}").format(self.covered[run["id"]]))
		_selections, dropped = clean_selections(run["style"].get("selections"))
		if dropped:
			row["messages"].append(_("Ignored price fields in the style: {0}").format(", ".join(dropped)))
		saves = []
		for part, request in requests_for(run):
			request = self.apply_choices(run, request, kit=part == "kit")
			if part != "kit" and (run["id"] in self.covered or self.no_power):
				request["selections"] = {**request["selections"], "include_power_supply": False}
			fill_neon_ip_rating(request)
			problem = self.template_problem(request["family"], request["template"])
			line = self.match(run, part)
			if line is not None and is_custom_line(line):
				# Now built from a preset: the custom line goes and a configured build takes its place.
				self.replaced.append(line)
				line = None
			entry = {
				"part": part,
				"family": request["family"],
				"template": request["template"],
				"cad_run_id": cad_id(run["id"], part),
				"line_key": line.get("line_key") if line is not None else None,
				"action": "update" if line is not None else "add",
			}
			if problem:
				row["status"] = "error"
				row["messages"].append(problem)
				row["parts"].append(entry)
				continue
			if part == "kit" and kit_missing(request["selections"]):
				# Asked for, not refused: a style that leaves a kit option open (an older kit preset).
				missing = kit_missing(request["selections"])
				if row["status"] != "error":
					row["status"] = "needs_choice"
				entry["missing"] = missing
				row["messages"].append(_("Choose {0} for this kit").format(", ".join(missing)))
			elif part == "kit":
				result = self.validate_kit(request["selections"])
				qty = kit_quantity(row["drawn_length_in"], self.kit_stock_length(request["template"]))
				if not result.get("is_valid"):
					row["status"] = "error"
					row["messages"].append(result.get("error") or _("The kit could not be validated"))
				elif not qty:
					row["status"] = "error"
					row["messages"].append(
						_("Kit {0} has no profile stock length").format(request["template"])
					)
				else:
					entry.update(part_number=result.get("part_number"), qty=qty)
					row["messages"].append(
						_("{0} kits of {1} cover {2} in").format(
							qty, request["template"], row["drawn_length_in"]
						)
					)
			elif missing_ip_rating(request):
				# Asked for, not refused: the neon configurator would only say "Missing fields: ip_rating".
				if row["status"] != "error":
					row["status"] = "needs_choice"
				entry["missing"] = ["ip_rating"]
				row["messages"].append(_("Choose {0} for this run").format("ip_rating"))
			else:
				result = self.calculate(request)
				validation = result.get("validation") or {}
				if not result.get("success"):
					missing = validation.get("missing_fields") or []
					row["status"] = "needs_choice" if missing and row["status"] != "error" else "error"
					if missing:
						entry["missing"] = list(missing)
						row["messages"].append(_("Choose {0} for this run").format(", ".join(missing)))
					else:
						row["messages"].append(
							validation.get("error") or _("This run could not be configured")
						)
				else:
					entry.update(summarize_build(request["family"], result))
					row["messages"].extend(_messages(validation))
					server = entry.get("server_length_in")
					if server is not None:
						entry["delta_in"] = round(row["drawn_length_in"] - server, 2)
						if abs(entry["delta_in"]) > LENGTH_TOLERANCE_IN and part != "kit":
							row["messages"].append(
								_("Builds {0} in for {1} in drawn (cut to the nearest increment)").format(
									server, row["drawn_length_in"]
								)
							)
					physical_runs = entry.get("physical_runs_count") or entry.get("runs_count") or 1
					if physical_runs > 1:
						row["messages"].append(
							_("Splits into {0} runs (max run {1} ft)").format(
								physical_runs, entry.get("max_run_ft")
							)
						)
			if line is not None and entry["action"] == "update" and _same_meta(line, run):
				if part == "kit":
					same = line.get("ill_item_code") == entry.get("part_number") and int(
						line.get("qty") or 0
					) == entry.get("qty")
				else:
					same = _same_request(line.get("ill_configurator_request") or "", request)
				if same:
					entry["action"] = "unchanged"
			row["parts"].append(entry)
			saves.append({"part": part, "request": request, "entry": entry, "run": run})
		if row["status"] == "error":
			return row, []
		if row["status"] == "needs_choice":
			return row, []
		build = next((entry for entry in row["parts"] if entry["part"] != "kit"), {})
		row["server_length_in"] = build.get("server_length_in")
		# The configurator's watts for the build (tape, neon or linear), shown with the run.
		row["watts"] = build.get("watts")
		row["action"] = (
			"add"
			if all(entry["action"] == "add" for entry in row["parts"])
			else "unchanged"
			if all(entry["action"] == "unchanged" for entry in row["parts"])
			else "update"
		)
		return row, saves

	def template_name(self, family, template):
		"""The template's document name (a CAD style may name a tape template by its code)."""
		from illumenate_lighting.illumenate_lighting.portal.presets import FAMILY_DOCTYPES, _template_name

		if family not in FAMILY_DOCTYPES:
			return template
		return _template_name(family, template) or template

	def match_group(self, group):
		line = self.by_cad_id.get(group["id"])
		if line is None:
			key = (group.get("erp") or {}).get("line_key")
			candidate = self.by_line_key.get(key) if key else None
			if candidate is not None and not candidate.get("cad_run_id"):
				line = candidate
		return line

	def plan_group(self, group, runs_by_id):
		"""``(row, saves)`` for a group; on a budget import a group whose shared supplies cannot be planned is
		planned again without them, and kept that way when that works."""
		row, saves = self._plan_group(group, runs_by_id)
		power = group.get("power") or {}
		if not (self.budget and row["status"] == "error" and power.get("include_supplies", True)):
			return row, saves
		retry, retry_saves = self._plan_group(
			{**group, "power": {**power, "include_supplies": False}}, runs_by_id
		)
		if retry["status"] == "error":
			return row, saves
		retry["budget_power"] = True
		retry["messages"].append(budget_note(row["messages"]))
		return retry, retry_saves

	def _plan_group(self, group, runs_by_id):
		"""GROUP's runs (each stacked copy a member) planned as one multi-run group line.

		The group is built exactly as the portal group editor builds one (``group_request`` through
		``portal.configuration``), so the System Designer, quotes and orders treat it the same way.
		"""
		from illumenate_lighting.illumenate_lighting.portal import configuration
		from illumenate_lighting.illumenate_lighting.portal.site_flags import fixture_groups_enabled
		from illumenate_lighting.illumenate_lighting.system_design.drawing_checks import group_issues

		members = group_members(group, runs_by_id)
		first = members[0][0] if members else {}
		style = first.get("style") or {}
		drawn = sorted({self.covered[run_id] for run_id in group.get("runs") or [] if run_id in self.covered})
		if drawn and all(run_id in self.covered for run_id in group.get("runs") or []):
			# Every member is fed by a drawn supply: the group plans no supplies of its own.
			group = {**group, "power": {**(group.get("power") or {}), "include_supplies": False}}
		power = group.get("power") or {}
		include = bool(power.get("include_supplies", True))
		row = {
			"id": group["id"],
			"kind": "group",
			"handle": group.get("handle"),
			"fixture_type": group["fixture_type"],
			"room": group.get("room") or first.get("room"),
			"family": style.get("family"),
			"template": style.get("template"),
			"style": style.get("preset") or style.get("template"),
			"runs": list(group.get("runs") or []),
			"drawn_length_in": round(sum(drawn_length_in(run) for run, *_rest in members), 2),
			"include_supplies": include,
			"allocation": power.get("allocation") or "grouped",
			"status": "ok",
			"messages": [],
			"parts": [],
			"members": [],
			"supplies": [],
		}
		listed = {"runs": [runs_by_id[r] for r in row["runs"] if r in runs_by_id], "groups": [group]}
		for issue in group_issues(listed):
			row["messages"].append(issue["text"])
			if issue["severity"] == "error":
				row["status"] = "error"
		custom = sorted(
			{run["style"]["custom"]["label"] for run, *_rest in members if run["style"]["family"] == CUSTOM}
		)
		if custom:
			# A group is built by the configurator, so every member needs a catalog style.
			row["status"] = "error"
			row["messages"].append(
				_("A group's runs need a catalog style: build custom style {0} from a preset").format(
					", ".join(custom)
				)
			)
		if not fixture_groups_enabled():
			row["status"] = "error"
			row["messages"].append(_("Multi-run groups are not enabled for this site"))
		if row["status"] == "error" or not members:
			return row, []
		problem = self.template_problem(style["family"], style["template"])
		if problem:
			row["status"] = "error"
			row["messages"].append(problem)
			return row, []
		_selections, dropped = clean_selections(style.get("selections"))
		if dropped:
			row["messages"].append(_("Ignored price fields in the style: {0}").format(", ".join(dropped)))
		line = self.match_group(group)
		entry = {
			"part": "group",
			"family": style["family"],
			"template": style["template"],
			"cad_run_id": group["id"],
			"line_key": line.get("line_key") if line is not None else None,
			"action": "update" if line is not None else "add",
			"members": len(members),
		}
		row["parts"].append(entry)
		# The first run alone asks for any option the style leaves open, once for the whole group.
		_part, probe = requests_for(first)[0]
		probe = self.apply_choices({"id": group["id"]}, probe)
		probe["selections"] = {**probe["selections"], "include_power_supply": include}
		fill_neon_ip_rating(probe)
		if missing_ip_rating(probe):
			result = {"success": False, "validation": {"missing_fields": ["ip_rating"]}}
		else:
			result = self.calculate(probe)
		if not result.get("success"):
			validation = result.get("validation") or {}
			missing = validation.get("missing_fields") or []
			row["status"] = "needs_choice" if missing else "error"
			if missing:
				entry["missing"] = list(missing)
				row["messages"].append(_("Choose {0} for this group").format(", ".join(missing)))
			else:
				row["messages"].append(validation.get("error") or _("This group could not be configured"))
			return row, []
		template = self.template_name(style["family"], style["template"])
		family = configuration.family_for_template(style["family"], template)
		chosen = {**style, "selections": probe["selections"]}
		geometry = [(member, group_member_segments(member[0], chosen, family)) for member in members]
		request, ignored = group_request_for(group, geometry, family, template, probe["selections"])
		if ignored:
			row["messages"].append(_("Not used by a group: {0}").format(", ".join(ignored)))
		build = {
			"family": family,
			"template": template,
			"selections": {"group_request": request},
			"segments": None,
		}
		result = self.calculate(build)
		if not result.get("success") or not result.get("is_valid", True):
			row["status"] = "error"
			row["messages"].append(result.get("error") or _("This group could not be configured"))
			return row, []
		row["members"] = member_rows(result, request)
		row["supplies"] = supply_rows(result)
		made = [member["server_length_in"] for member in row["members"] if member.get("server_length_in")]
		row["server_length_in"] = round(sum(made), 2) if made else None
		watts = sum(member.get("watts") or 0 for member in row["members"])
		circuits = sum(member.get("circuits") or 0 for member in row["members"])
		entry.update(
			family=family,
			template=template,
			server_length_in=row["server_length_in"],
			watts=round(watts, 2),
			runs_count=circuits,
			input_hash=result.get("input_hash"),
		)
		row["messages"].extend(_messages(result))
		row["messages"].append(
			_("{0} runs on one group line, {1} circuits, {2} W").format(
				len(members), circuits, round(watts, 1)
			)
		)
		if include:
			supplies = ", ".join(f"{s['qty']} x {s['item_code']}" for s in row["supplies"])
			row["messages"].append(_("Shared supplies: {0}").format(supplies or _("none selected")))
		elif drawn:
			row["messages"].append(_("Powered by drawn supply {0}").format(", ".join(drawn)))
		else:
			row["messages"].append(_("Supplies not included (external power)"))
		if group["id"] in self.partial_groups:
			row["messages"].append(
				_(
					"Drawn supply {0} feeds only some of this group's runs, so the group's supplies are planned automatically"
				).format(", ".join(self.partial_groups[group["id"]]))
			)
		meta = {"id": group["id"], "fixture_type": group["fixture_type"], "location": group.get("location")}
		if group.get("notes"):
			meta["notes"] = group["notes"]
		if (
			line is not None
			and _same_meta(line, meta)
			and _same_request(line.get("ill_configurator_request") or "", build)
		):
			entry["action"] = "unchanged"
		row["action"] = entry["action"]
		return row, [{"part": "group", "request": build, "entry": entry, "run": meta, "group": group}]

	def plan_other(self, other):
		"""An other-manufacturer line the drawing lists but does not draw (ILOTHER).

		A field the package leaves out keeps the line's value; a field sent as null clears it.
		"""
		key = (OTHER_PREFIX + other["fixture_type"])[:40]
		line = self.by_cad_id.get(key)
		row = {
			"id": key,
			"fixture_type": other["fixture_type"],
			"family": "OTHER",
			"status": "ok",
			"messages": [],
			"action": "update" if line is not None else "add",
			"summary": " ".join(
				filter(None, (other.get("manufacturer_name"), other.get("fixture_model_number")))
			),
		}
		line_data = {"line_id": other["fixture_type"], "qty": other["qty"], "manufacturer_type": "OTHER"}
		for field in ("location", *OTHER_FIXTURE_FIELDS):
			if field in other:
				line_data[field] = other[field]
		if line is not None and line.get("cad_type_code"):
			# Drawn as a fixture type before, listed (ILOTHER) now: no longer counted from the drawing.
			line_data.update(cad_type_code=None, cad_count_detail=None)
		problems = self.line_problems(line_data, line)
		if problems:
			return self.error_row(row, key, problems), None
		if line is not None and not line_changes(line, line_data):
			row["action"] = "unchanged"
		return row, {"cad_run_id": key, "line": line, "line_data": line_data, "action": row["action"]}

	def error_row(self, row, key, problems):
		"""A row whose values break the line rules: an error to fix in the drawing, its line kept."""
		row["status"] = "error"
		row.pop("action", None)
		row["messages"].extend(problems)
		self.held.add(key)
		return row

	def dimming_exists(self, name):
		from illumenate_lighting.illumenate_lighting.system_design.dealer_data import DIMMING_DOCTYPE

		if name not in self.dimmings:
			self.dimmings[name] = bool(frappe.db.exists(DIMMING_DOCTYPE, name))
		return self.dimmings[name]

	def line_problems(self, values, line):
		"""The dealer-data rules and the 140-character limits on what the line would hold."""
		merged = merged_values(line, values)
		problems = [_(text) for text in dealer_data_problems(merged)]
		dimming = merged.get("third_party_dimming")
		if not problems and not _blank(dimming) and not self.dimming_exists(str(dimming).strip()):
			problems.append(_("Choose a dimming protocol from the list ({0})").format(dimming))
		for field in ("line_id", "location", *LINE_TEXT_FIELDS):
			value = values.get(field)
			if value is not None and len(str(value)) > MAX_TEXT:
				problems.append(
					_("{0} is longer than {1} characters").format(FIELD_LABELS.get(field, field), MAX_TEXT)
				)
		return problems

	# --- Fixture types ---------------------------------------------------------------------------

	def library(self, ref):
		"""The library type the drawing placed (``library``), as the user may use it, or None."""
		if not ref:
			return None
		if ref["id"] not in self.libraries:
			from illumenate_lighting.illumenate_lighting.portal import fixture_types

			self.libraries[ref["id"]] = fixture_types.library_summary(ref["id"])
		return self.libraries[ref["id"]]

	def match_types(self, kinds):
		"""``{code: line}``: a type's line by its receipt ``line_key`` first, then by ``OTHER.<code>``."""
		matched = {}
		for kind in sorted(kinds, key=lambda item: not item.get("line_key")):
			key = (OTHER_PREFIX + kind["code"])[:40]
			line = None
			candidate = self.by_line_key.get(kind.get("line_key")) if kind.get("line_key") else None
			if candidate is not None and candidate.get("manufacturer_type") == "OTHER":
				line = candidate
			if line is None or id(line) in self.claimed:
				line = self.by_cad_id.get(key)
			if line is not None and id(line) not in self.claimed:
				self.claimed.add(id(line))
				matched[kind["code"]] = line
		return matched

	def plan_types(self):
		kinds = self.package.get("fixture_types") or []
		if not kinds:
			return []
		rooms = {room["id"]: room.get("name") or room["id"] for room in self.package.get("rooms") or []}
		sheets = {
			sheet["id"]: sheet.get("label") or sheet["id"] for sheet in self.package.get("sheets") or []
		}
		placed = {}
		for fixture in self.package.get("fixtures") or []:
			placed.setdefault(fixture["type"], []).append(fixture)
		by_code = {kind["code"]: kind for kind in kinds}
		matched = self.match_types(kinds)
		return [
			self.plan_type(
				kind, matched.get(kind["code"]), placed.get(kind["code"]) or [], rooms, sheets, by_code
			)
			for kind in kinds
		]

	def plan_type(self, kind, line, fixtures, rooms, sheets, by_code):
		"""One fixture type: one OTHER line, its quantity the fixtures drawn (rules in the module doc)."""
		code = kind["code"]
		key = (OTHER_PREFIX + code)[:40]
		options = self.type_options.get(code) or {}
		counted = room_counts(fixtures, rooms)
		location = type_location(counted)
		renamed = line is not None and line.get("cad_run_id") != key
		row = {
			"id": key,
			"code": code,
			"fixture_type": code,
			"family": TYPE_FAMILY,
			"base": kind.get("base"),
			"description": kind.get("description"),
			"count": len(fixtures),
			"rooms": [{"room": name, "count": count} for name, count in counted],
			"location": location,
			"status": "ok",
			"messages": [],
			"changes": [],
			"action": "update" if line is not None else "add",
			"line_key": line.get("line_key") if line is not None else None,
			"library": None,
			"keep_portal_values": False,
			"save_to_library": False,
		}
		values = {
			"line_id": code,
			"qty": len(fixtures),
			"cad_type_code": code,
			"cad_count_detail": count_detail(fixtures, rooms, sheets),
		}
		if location is not None:
			values["location"] = location
		values.update(type_line_values(kind, by_code.get(kind.get("base"))))
		ref = kind.get("library")
		library = self.library(ref)
		if ref:
			latest = int(library.get("version") or 1) if library else None
			row["library"] = {
				"id": ref["id"],
				"version": ref["version"],
				"latest_version": latest,
				"code": library.get("code") if library else None,
			}
			if library is None:
				row["status"] = "warning"
				row["messages"].append(
					_("Library fixture type {0} is not in your library; the line is not linked to it").format(
						ref["id"]
					)
				)
			else:
				values["fixture_type_ref"] = library["name"]
				values["fixture_type_version"] = ref["version"]
				if latest > ref["version"]:
					row["status"] = "warning"
					row["messages"].append(
						_("The library has version {0} of {1}; the drawing placed version {2}").format(
							latest, code, ref["version"]
						)
					)
		spec = self.type_spec(kind, line, library, options)
		row["spec_sheet"] = {"state": spec["state"], "file_name": spec.get("file_name")}
		if spec.get("message"):
			row["messages"].append(spec["message"])
		url = kind.get("spec_sheet_url")
		if url and spec["state"] == "missing":
			# No spec sheet file on the line: the drawing's link goes into the notes, once.
			current = (
				values["notes"] if "notes" in values else (line.get("notes") if line is not None else None)
			)
			marker = _("Spec sheet: {0}").format(url)
			if marker not in (current or ""):
				values["notes"] = f"{current}\n{marker}" if current else marker
		changes = line_changes(line, values) if line is not None else []
		row["changes"] = [
			{
				"field": field,
				"label": FIELD_LABELS.get(field, field),
				"line": line.get(field),
				"drawing": values[field],
			}
			for field in changes
		]
		keep = line is not None and _truthy(options.get("keep_portal_values"))
		applied = values
		if keep:
			row["keep_portal_values"] = True
			owned = ("qty", "location", "cad_count_detail", "cad_type_code") + (
				("line_id",) if renamed else ()
			)
			applied = {field: values[field] for field in owned if field in values}
			row["messages"].append(_("Keeps the line's portal values; takes the count and rooms only"))
		merged = merged_values(line, applied)
		row["summary"] = " ".join(
			filter(None, (merged.get("manufacturer_name"), merged.get("fixture_model_number")))
		)
		problems = [
			_(issue["text"]) for issue in type_issues(code, merged) if issue["code"] == "TYPE_MISSING_FIELDS"
		]
		problems += self.line_problems(applied, line)
		if problems:
			return self.error_row(row, key, problems), None
		if renamed:
			row["messages"].append(
				_("Renamed from {0}: the line keeps its place on quotes and orders").format(
					line.get("line_id") or line.get("cad_run_id")
				)
			)
		if kind.get("base"):
			row["messages"].append(_("Variant of {0}: its own line").format(kind["base"]))
		no_room = sum(1 for fixture in fixtures if not fixture.get("room"))
		if no_room and rooms:
			row["messages"].append(_("{0} of them are in no room").format(no_room))
		save = _truthy(options.get("save_to_library"))
		if save and library is not None:
			row["messages"].append(_("Already in the library as {0}").format(library["name"]))
			save = False
		elif save and not library_company(self.schedule):
			return self.error_row(
				row,
				key,
				[_("There is no company library to keep {0} in; import it without saving").format(code)],
			), None
		elif save:
			row["save_to_library"] = True
			row["messages"].append(_("Kept in your company's fixture type library on import"))
		if (
			line is not None
			and not renamed
			and not line_changes(line, applied)
			and not spec.get("attach")
			and not save
		):
			row["action"] = "unchanged"
		data = {
			"kind": "type",
			"cad_run_id": key,
			"code": code,
			"line": line,
			"line_key": row["line_key"],
			"line_data": {**values, "manufacturer_type": "OTHER"},
			"values": applied,
			"attach": spec.get("attach"),
			"save_to_library": save,
			"type": kind,
			"action": row["action"],
		}
		return row, data

	def type_spec(self, kind, line, library, options):
		"""Where the line's spec sheet comes from: the line's own, an upload, the library, or none."""
		from illumenate_lighting.illumenate_lighting.portal import fixture_types

		has_line = bool(line is not None and line.get("spec_sheet"))
		upload = options.get("spec_sheet_file_id")
		if upload:
			if has_line and not _truthy(options.get("replace_spec_sheet")):
				return {
					"state": "line",
					"file_name": _file_name(line.get("spec_sheet")),
					"message": _("The line already has a spec sheet; choose replace to use the upload"),
				}
			name = frappe.db.get_value("File", upload, "file_name") or str(upload)
			return {"state": "line", "file_name": name, "attach": {"upload": str(upload)}}
		if has_line:
			return {"state": "line", "file_name": _file_name(line.get("spec_sheet"))}
		file = fixture_types.library_file(library)
		if file:
			return {"state": "library", "file_name": file.get("file_name"), "attach": {"library": file}}
		return {"state": "missing", "file_name": None}

	def control_spec(self, code):
		"""The active ``ilL-Spec-Controller`` of an Item, with its port names, or ``None``."""
		if code not in self.controls:
			spec = frappe.db.get_value(
				CONTROLLER,
				{"item": code, "is_active": 1},
				["name", "controller_type", "output_dimming"],
				as_dict=True,
			)
			if spec:
				spec["ports"] = {
					row.port_name: row.protocol
					for row in frappe.get_all(
						"ilL-Child-Controller-Port",
						filters={"parent": spec.name, "parenttype": CONTROLLER},
						fields=["port_name", "protocol"],
					)
				}
			self.controls[code] = spec
		return self.controls[code]

	def plan_control(self, control, rooms):
		"""A control placed in CAD: an accessory line for its Item, plus its place in the design."""
		from illumenate_lighting.illumenate_lighting.api.portal import (
			is_power_supply_group,
			orderable_item_problem,
		)

		key = control["id"]
		line = self.by_cad_id.get(key)
		row = {
			"id": key,
			"fixture_type": key,
			"family": "CONTROL",
			"status": "ok",
			"messages": [],
			"action": "update" if line is not None else "add",
			"summary": control["item_code"],
		}
		code = control["item_code"]
		problem = orderable_item_problem(code, self.is_sales_staff)
		spec = None if problem else self.control_spec(code)
		if problem or not spec:
			row["status"] = "error"
			row["messages"].append(
				problem or _("{0} is not a control in the ilLumenate catalog").format(code)
			)
			return row, None
		item = frappe.db.get_value("Item", code, ["item_name", "item_group"], as_dict=True) or {}
		row["summary"] = item.get("item_name") or code
		if control.get("dmx"):
			address = control["dmx"].get("start_address")
			row["messages"].append(
				_("Universe {0}, address {1}").format(
					control["dmx"]["universe"], address if address != "auto" else _("auto")
				)
			)
		location = (rooms.get(control.get("room") or "") or {}).get("name") or control.get("cabinet")
		line_data = {
			"line_id": key,
			"qty": 1,
			"location": location,
			"manufacturer_type": "ACCESSORY",
			"accessory_item": code,
			"accessory_item_name": item.get("item_name") or code,
			"notes": control.get("notes"),
		}
		if not is_power_supply_group(item.get("item_group")):
			line_data["accessory_product_type"] = item.get("item_group")
		from illumenate_lighting.illumenate_lighting.system_design.readiness import controller_category

		meta = {
			"catalogId": f"ctl:{spec.name}",
			"category": controller_category(spec.controller_type, spec.output_dimming) or "dmx-controller",
			"cabinet": control.get("cabinet"),
			"room": (rooms.get(control.get("room") or "") or {}).get("name"),
			"dmx": control.get("dmx"),
			"controlFrom": control.get("control_from"),
		}
		return row, {
			"cad_run_id": key,
			"line": line,
			"line_data": line_data,
			"kind": "control",
			"control": meta,
		}

	def zone_problems(self):
		"""Zones whose control output is not a port of that control, as ``(zone id, text)``."""
		controls = {control["id"]: control for control in self.package.get("controls") or []}
		problems = []
		for zone in self.package.get("zones") or []:
			target = zone.get("control")
			if not target:
				continue
			control = controls.get(target["id"])
			spec = self.control_spec(control["item_code"]) if control else None
			if spec and target["port"] not in spec["ports"]:
				problems.append(
					(
						zone["id"],
						_("{0} has no output {1} (it has {2})").format(
							target["id"], target["port"], ", ".join(sorted(spec["ports"])) or _("no ports")
						),
					)
				)
		return problems

	def removals(self, kept, grouped=None):
		"""Lines an earlier import made whose run is no longer in the drawing (or is now in a group)."""
		grouped = grouped or {}
		rows = []
		for line in self.schedule.lines:
			key = line.get("cad_run_id")
			if key and key not in kept and id(line) not in self.claimed:
				group = grouped.get(key[: -len(KIT_SUFFIX)] if key.endswith(KIT_SUFFIX) else key)
				rows.append(
					{
						"id": key,
						"line_key": line.get("line_key"),
						"fixture_type": line.get("line_id"),
						"action": "remove",
						"status": "ok",
						"messages": [
							_("This run is now part of group {0}").format(group["id"])
							if group
							else _("Fixture type {0} is no longer in the drawing").format(
								line.get("cad_type_code")
							)
							if line.get("cad_type_code")
							else _("This run is no longer in the drawing")
						],
					}
				)
		return rows

	def unorderable_supplies(self):
		"""``{psu_id: problem}`` for the drawn supplies whose Item cannot be ordered."""
		from illumenate_lighting.illumenate_lighting.api.portal import orderable_item_problem

		problems = {}
		for psu_id, psu in self.supplies.items():
			problem = orderable_item_problem(psu["item_code"], self.is_sales_staff)
			if problem:
				problems[psu_id] = problem
		return problems

	def plan_supplies(self, rows):
		"""``[(row, data)]``: one accessory line per drawn supply that feeds runs, checked against their load.

		The line's Fixture Type is the PSU's own tag (PS-01) and its Location that of the first run it
		feeds, quantity 1; it is matched by the PSU's id, so a re-import updates it and a PSU removed from
		the drawing removes it.
		"""
		from illumenate_lighting.illumenate_lighting.api.portal import (
			is_power_supply_group,
			orderable_item_problem,
		)

		runs = {run["id"]: run for run in self.package["runs"]}
		loads = drawn_supply.circuits_by_supply(rows, self.covered)
		planned = []
		for psu_id, problem in self.set_aside.items():
			row = {
				"id": psu_id,
				"fixture_type": psu_id,
				"family": "SUPPLY",
				"status": "warning",
				"messages": [
					problem,
					_("Budget: left off the quote; the runs it feeds are quoted with estimated supplies"),
				],
				"action": "add",
				"summary": psu_id,
			}
			planned.append((row, None))
		for psu_id, psu in self.supplies.items():
			fed = [run_id for run_id in psu["runs"] if self.covered.get(run_id) == psu_id and run_id in runs]
			if not fed:
				continue
			code = psu["item_code"]
			line = self.by_cad_id.get(psu_id)
			row = {
				"id": psu_id,
				"fixture_type": psu_id,
				"family": "SUPPLY",
				"status": "ok",
				"messages": [],
				"action": "update" if line is not None else "add",
				"summary": code,
			}
			problem = orderable_item_problem(code, self.is_sales_staff)
			if problem:
				row["status"] = "error"
				row["messages"].append(problem)
				planned.append((row, None))
				continue
			item = frappe.db.get_value("Item", code, ["item_name", "item_group"], as_dict=True) or {}
			row["summary"] = item.get("item_name") or code
			row["messages"].append(_("Drawn supply for {0}").format(", ".join(fed)))
			if not is_power_supply_group(item.get("item_group")):
				row["status"] = "warning"
				row["messages"].append(_("{0} is not in a power supply item group").format(code))
			spec = frappe.get_all(
				"ilL-Spec-Driver",
				filters={"item": code},
				fields=[
					"item",
					"max_wattage",
					"max_wattage_per_output",
					"usable_load_factor",
					"outputs_count",
					"independent_outputs_count",
				],
				limit_page_length=1,
			)
			warnings = drawn_supply.load_warnings(
				psu_id, drawn_supply.driver_candidate(spec[0] if spec else None), loads.get(psu_id) or []
			)
			if warnings:
				row["status"] = "warning"
				row["messages"].extend(warnings)
			first = runs[fed[0]]
			line_data = {
				"line_id": psu_id,
				"qty": 1,
				"location": _location(first),
				"manufacturer_type": "ACCESSORY",
				"accessory_item": code,
				"accessory_item_name": item.get("item_name") or code,
				"notes": _("Power supply {0} (drawn) for {1}").format(psu_id, ", ".join(fed)),
			}
			if line is not None and all(
				(line.get(field) or None) == (value or None) for field, value in line_data.items()
			):
				row["action"] = "unchanged"
			planned.append(
				(
					row,
					{
						"cad_run_id": psu_id,
						"line": line,
						"line_data": line_data,
						"kind": "supply",
						"action": row["action"],
					},
				)
			)
		return planned

	def plan(self):
		rows, saves, others = [], [], []
		supply_rows = []
		grouped = group_of_run(self.package)
		runs_by_id = {run["id"]: run for run in self.package["runs"]}
		for run in self.package["runs"]:
			if run["id"] in grouped:
				continue  # Planned with its group below.
			if run["style"]["family"] == CUSTOM:
				row, data = self.plan_custom(run)
				rows.append(row)
				if data:
					others.append(data)
				continue
			row, run_saves = self.plan_run(run)
			rows.append(row)
			saves.extend(run_saves)
		for group in self.package.get("groups") or []:
			row, group_saves = self.plan_group(group, runs_by_id)
			rows.append(row)
			saves.extend(group_saves)
		for row, data in self.plan_supplies(rows):
			supply_rows.append(row)
			if data:
				others.append(data)
		type_rows = []
		for row, data in self.plan_types():
			type_rows.append(row)
			if data:
				others.append(data)
		other_rows = list(supply_rows)
		for other in self.package.get("other_lines") or []:
			row, data = self.plan_other(other)
			other_rows.append(row)
			if data:
				others.append(data)
		rooms = {room["id"]: room for room in self.package.get("rooms") or []}
		for control in self.package.get("controls") or []:
			row, data = self.plan_control(control, rooms)
			other_rows.append(row)
			if data:
				others.append(data)
		for zone_id, text in self.zone_problems():
			other_rows.append(
				{
					"id": zone_id,
					"fixture_type": zone_id,
					"family": "ZONE",
					# Zones are control design: a budget import notes them and goes on.
					"status": "warning" if self.budget else "error",
					"messages": [text],
				}
			)
		kept = {
			cad_id(run["id"], part)
			for run in self.package["runs"]
			if run["id"] not in grouped and run["style"]["family"] != CUSTOM
			for part, _r in requests_for(run)
		}
		kept |= {group["id"] for group in self.package.get("groups") or []}
		kept |= {data["cad_run_id"] for data in others}
		kept |= {control["id"] for control in self.package.get("controls") or []}
		kept |= self.held
		removals = self.removals(kept, grouped) + self.replacements()
		return rows, other_rows, type_rows, removals, saves, others

	def replacements(self):
		"""Lines whose run changed between a configured build and a custom line: removed, then re-added."""
		return [
			{
				"id": line.get("cad_run_id"),
				"line_key": line.get("line_key"),
				"fixture_type": line.get("line_id"),
				"action": "remove",
				"status": "ok",
				"messages": [_("Replaced: the run's style changed between a custom style and a built one")],
			}
			for line in self.replaced
		]

	def plan_custom(self, run):
		"""A run in a custom style nobody mapped to a preset: a schedule line for ilLumenate to price."""
		custom = run["style"]["custom"]
		line = self.by_cad_id.get(run["id"])
		if line is not None and is_configured_line(line):
			self.replaced.append(line)
			line = None
		data = custom_line_data(run)
		row = {
			"id": run["id"],
			"handle": run["handle"],
			"fixture_type": run["fixture_type"],
			"room": run.get("room"),
			"family": "CUSTOM",
			"template": custom["code"],
			"style": _("{0} (custom)").format(custom["label"]),
			"drawn_length_in": drawn_length_in(run),
			"status": "ok",
			"action": "update" if line is not None else "add",
			"messages": [
				_(
					"Custom style: imported as a line for ilLumenate to price. Map it to a preset to build it now."
				)
			],
			"parts": [
				{
					"part": "custom",
					"cad_run_id": run["id"],
					"line_key": line.get("line_key") if line else None,
				}
			],
		}
		if run.get("_map_error"):
			row["status"] = "error"
			row.pop("action")
			row["messages"] = [run["_map_error"]]
			return row, None
		return row, {"kind": "custom", "cad_run_id": run["id"], "line": line, "line_data": data}


def _same_request(stored, request):
	try:
		stored = json.loads(stored) if stored else {}
	except ValueError:
		return False
	if not isinstance(stored, dict):
		return False
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json

	keys = ("family", "template", "selections", "segments")
	return canonical_json({key: stored.get(key) for key in keys}) == canonical_json(
		{key: request.get(key) for key in keys}
	)


def _same_meta(line, run):
	return (line.get("line_id") or "") == run["fixture_type"] and (line.get("location") or "") == (
		_location(run) or ""
	)


def _location(run):
	return run.get("location") or None


# --- Other-manufacturer lines and fixture types -------------------------------------------------


def _blank(value):
	return value is None or (isinstance(value, str) and not value.strip())


def _norm(field, value):
	"""A comparable value: blank and zero numbers are "not set", numbers compare as numbers."""
	if field in NUMBER_FIELDS:
		if _blank(value):
			return None
		try:
			number = round(float(value), 6)
		except (TypeError, ValueError):
			return str(value).strip()
		return number or None
	if _blank(value):
		return None
	return str(value).strip()


def effective_dealer(values):
	"""The dealer design data as ``dealer_data.clean`` stores it (class from volts, mA only for CC)."""
	volts = _norm("input_voltage_v", values.get("input_voltage_v"))
	drive = _norm("third_party_drive", values.get("third_party_drive"))
	voltage_class = _norm("voltage_class", values.get("voltage_class"))
	if voltage_class is None and isinstance(volts, float):
		voltage_class = "Low Voltage" if volts <= 48 else "Line Voltage"
	return {
		"watts_each": _norm("watts_each", values.get("watts_each")),
		"input_voltage_v": volts,
		"voltage_class": voltage_class,
		"third_party_drive": drive,
		"third_party_ma": _norm("third_party_ma", values.get("third_party_ma")) if drive == "CC" else None,
		"third_party_dimming": _norm("third_party_dimming", values.get("third_party_dimming")),
	}


def merged_values(line, values):
	"""What the line holds once ``values`` are applied: a field not in ``values`` keeps its value."""
	merged = {
		field: line.get(field) if line is not None else None
		for field in ("line_id", "qty", "location", *OTHER_FIXTURE_FIELDS)
	}
	merged.update(values)
	return merged


def line_changes(line, values):
	"""The fields of ``values`` the line would change (dealer data compared as it is stored)."""
	changed = [
		field
		for field, value in values.items()
		if field not in DEALER_FIELDS
		and field != "manufacturer_type"
		and _norm(field, line.get(field)) != _norm(field, value)
	]
	if any(field in values for field in DEALER_FIELDS):
		before = effective_dealer({field: line.get(field) for field in DEALER_FIELDS})
		after = effective_dealer(merged_values(line, values))
		changed += [field for field in DEALER_FIELDS if before[field] != after[field]]
	return changed


def write_line(line, values):
	"""Apply ``values`` to an existing line (absent fields keep theirs); True when anything changed."""
	from illumenate_lighting.illumenate_lighting.system_design import dealer_data

	changed = line_changes(line, values)
	if not changed:
		return False
	for field, value in values.items():
		if field in DEALER_FIELDS or field == "manufacturer_type":
			continue
		if field in changed:
			line.set(field, value)
	dealer = {field: values[field] for field in DEALER_FIELDS if field in values}
	if dealer and any(field in changed for field in DEALER_FIELDS):
		dealer_data.apply(line, dealer)
	return True


def _set(line, field, value):
	if _norm(field, line.get(field)) == _norm(field, value):
		return False
	line.set(field, value)
	return True


def _file_name(url):
	return str(url or "").rsplit("/", 1)[-1] or None


def room_counts(fixtures, rooms):
	"""``[(room name, count)]`` largest first; fixtures in no room are left out."""
	counts = {}
	for fixture in fixtures:
		if fixture.get("room"):
			name = rooms.get(fixture["room"]) or fixture["room"]
			counts[name] = counts.get(name, 0) + 1
	return sorted(counts.items(), key=lambda item: (-item[1], item[0].lower()))


def type_location(counted, limit=MAX_TEXT):
	"""``Kitchen (6), Dining (2)``, cut to ``limit`` characters with ``+N more``; None without rooms."""
	parts = [f"{name} ({count})" for name, count in counted]
	if not parts:
		return None
	for keep in range(len(parts), 0, -1):
		text = ", ".join(parts[:keep])
		if keep < len(parts):
			text += f", +{len(parts) - keep} more"
		if len(text) <= limit:
			return text
	suffix = f", +{len(parts) - 1} more" if len(parts) > 1 else ""
	return parts[0][: limit - len(suffix)] + suffix


def _tally(values):
	counts = {}
	for value in values:
		counts[value] = counts.get(value, 0) + 1
	return sorted(counts.items(), key=lambda item: (-item[1], str(item[0]).lower()))


def _rooms_text(fixtures, rooms):
	parts = [f"{name} {count}" for name, count in room_counts(fixtures, rooms)]
	unplaced = sum(1 for fixture in fixtures if not fixture.get("room"))
	if unplaced and parts:
		parts.append(f"no room {unplaced}")
	return ", ".join(parts)


def count_detail(fixtures, rooms, sheets):
	"""How the drawing counts one type: by room, by sheet and room, and each placement value's count.

	``Rooms: Kitchen 6, Dining 2`` / ``Sheet A1.01: 6 (Kitchen 4, Dining 2)`` / ``Mount 9 ft AFF: 8,
	12 ft: 4``. It never sets the quantity or the notes.
	"""
	lines = []
	by_room = _rooms_text(fixtures, rooms)
	if by_room:
		lines.append(f"Rooms: {by_room}")
	if any(fixture.get("sheet") for fixture in fixtures):
		for sheet, count in _tally(fixture.get("sheet") or "" for fixture in fixtures):
			members = [fixture for fixture in fixtures if (fixture.get("sheet") or "") == sheet]
			label = sheets.get(sheet) or sheet or "no sheet"
			text = _rooms_text(members, rooms)
			lines.append(f"Sheet {label}: {count}" + (f" ({text})" if text else ""))
	for key, label in PLACEMENTS:
		values = [str(fixture[key]).strip() for fixture in fixtures if not _blank(fixture.get(key))]
		if values:
			lines.append(f"{label} " + ", ".join(f"{value}: {count}" for value, count in _tally(values)))
	return "\n".join(lines) or None


def _show(value):
	if isinstance(value, float) and value.is_integer():
		return str(int(value))
	return str(value)


def variant_summary(kind, base):
	"""``Model DRD2-EM, Watts each 12``: the fields a variant sets differently from its base."""
	parts = [
		f"{FIELD_LABELS[field]} {_show(kind[field])}"
		for field in OTHER_FIXTURE_FIELDS
		if field != "notes"
		and not _blank(kind.get(field))
		and _norm(field, kind.get(field)) != _norm(field, (base or {}).get(field))
	]
	return ", ".join(parts)


def type_line_values(kind, base=None):
	"""The line fields a fixture type owns (rule: present sets, null clears, absent leaves the line's).

	The line's notes are the type's description, then its notes; a variant's start ``Variant of D1:``
	and what differs from D1.
	"""
	values = {field: kind[field] for field in OTHER_FIXTURE_FIELDS if field != "notes" and field in kind}
	if kind.get("base") or "notes" in kind or "description" in kind:
		prefix = None
		if kind.get("base"):
			summary = variant_summary(kind, base)
			prefix = f"Variant of {kind['base']}: {summary}" if summary else f"Variant of {kind['base']}"
		values["notes"] = (
			"\n".join(filter(None, (prefix, kind.get("description"), kind.get("notes")))) or None
		)
	return values


# --- Custom styles: mapped to presets, or schedule lines for ilLumenate to price ----------------


def is_custom_line(line):
	return str(line.get("notes") or "").startswith(CUSTOM_NOTE_PREFIX)


def is_configured_line(line):
	return any(line.get(field) for field in CONFIGURED_LINKS)


def _number(value, digits=2):
	return f"{round(float(value), digits):g}"


def custom_note(run):
	"""What Sales needs to price a custom run, as the schedule line's notes."""
	custom = run["style"]["custom"]
	length_in = drawn_length_in(run)
	parts = [
		_("{0} {1} ({2}): {3} in drawn ({4} ft) in {5} segment(s)").format(
			CUSTOM_NOTE_PREFIX,
			custom["label"],
			custom["code"],
			_number(length_in),
			_number(length_in / 12),
			len(run["segments"]),
		)
	]
	if custom.get("w_per_ft") is not None:
		parts.append(_("{0} W/ft").format(_number(custom["w_per_ft"])))
	if custom.get("voltage_v") is not None:
		parts.append(_("{0} V").format(_number(custom["voltage_v"])))
	parts.append(
		_("cut every {0} in").format(_number(custom["cut_in"])) if custom.get("cut_in") else _("free cut")
	)
	if custom.get("max_run_ft") is not None:
		parts.append(_("max run {0} ft").format(_number(custom["max_run_ft"])))
	if custom.get("part_number"):
		parts.append(_("part {0}").format(custom["part_number"]))
	text = "; ".join(parts) + "."
	if custom.get("notes"):
		text += " " + custom["notes"]
	if run.get("notes"):
		text += " " + run["notes"]
	return text


def custom_line_data(run):
	"""The schedule line a custom run becomes: pending ilLumenate product, or another make for Other."""
	custom = run["style"]["custom"]
	feet = drawn_length_in(run) / 12
	watts = round(float(custom["w_per_ft"]) * feet, 2) if custom.get("w_per_ft") is not None else None
	voltage = custom.get("voltage_v")
	data = {
		"line_id": run["fixture_type"],
		"qty": 1,
		"location": _location(run),
		"notes": custom_note(run),
		"watts_each": watts,
		"input_voltage_v": voltage,
		"voltage_class": ("Low Voltage" if voltage <= 60 else "Line Voltage") if voltage else None,
	}
	if custom["family"] == "Other":
		data.update(
			manufacturer_type="OTHER",
			manufacturer_name=custom["label"],
			fixture_model_number=custom.get("part_number"),
		)
	else:
		data.update(
			manufacturer_type="ILLUMENATE", product_type=custom["family"], configuration_status="Pending"
		)
	return data


CUSTOM_FIELDS = (
	"line_id",
	"qty",
	"location",
	"notes",
	"manufacturer_type",
	"manufacturer_name",
	"fixture_model_number",
	"product_type",
	"configuration_status",
	"watts_each",
	"input_voltage_v",
	"voltage_class",
)


def write_custom_line(line, line_data):
	"""Set a custom line's fields (new or re-imported); it keeps its line_key. True when changed."""
	changed = False
	for field in CUSTOM_FIELDS:
		changed = _set(line, field, line_data.get(field)) or changed
	return changed


def map_custom_styles(package, style_map):
	"""``(package, mapped)``: runs in a custom style the user mapped get that preset's style.

	``style_map`` is ``{custom code: preset name}``. A preset that cannot be used leaves the run custom
	with ``_map_error`` set, so its row is an error rather than a silent custom line.
	"""
	from illumenate_lighting.illumenate_lighting.portal import presets

	style_map = {str(code): str(name) for code, name in (style_map or {}).items() if name}
	if not style_map or not any(run["style"]["family"] == CUSTOM for run in package["runs"]):
		return package, {}
	package = copy.deepcopy(package)
	loaded, mapped = {}, {}
	for run in package["runs"]:
		style = run["style"]
		name = style_map.get(style["template"]) if style["family"] == CUSTOM else None
		if not name:
			continue
		if name not in loaded:
			loaded[name] = presets.load(name)
		preset = loaded[name]
		request = preset.get("request")
		if not request:
			run["_map_error"] = _("Custom style {0}: preset {1} cannot be used: {2}").format(
				style["custom"]["label"], name, "; ".join(preset.get("problems") or [_("not found")])
			)
			continue
		mapped[run["id"]] = style["custom"]["label"]
		run["style"] = {
			"preset": preset.get("label") or name,
			"family": request["family"],
			"template": request["template"],
			"selections": request.get("selections") or {},
		}
		if request.get("segments"):
			run["style"]["segments"] = request["segments"]
	return package, mapped


def custom_styles(package, style_map=None):
	"""The custom styles a package uses, with run counts, for the dialog's preset pickers."""
	found = {}
	for run in package["runs"]:
		custom = run["style"].get("custom")
		if run["style"]["family"] != CUSTOM or not custom:
			continue
		entry = found.setdefault(
			custom["code"],
			{
				"code": custom["code"],
				"label": custom["label"],
				"family": custom["family"],
				"runs": 0,
				"mapped_to": (style_map or {}).get(custom["code"]) or None,
			},
		)
		entry["runs"] += 1
	return sorted(found.values(), key=lambda item: item["code"])


# --- Styles drawn in CAD, saved back as presets (CAD catalog plan WP5) ---------------------------

MAX_SAVED_STYLES = 50


def style_request(style):
	"""The configurator request a drawn style stands for: what a preset of it keeps (price-free)."""
	selections, _dropped = clean_selections(style.get("selections"))
	request = {"family": style["family"], "template": style["template"], "selections": selections}
	if style.get("segments"):
		request["segments"] = style["segments"]
	tape = style.get("tape")
	if style["family"] == KIT and isinstance(tape, dict):
		tape_selections, _dropped = clean_selections(tape.get("selections"))
		request["tape"] = {
			"family": tape["family"],
			"template": tape["template"],
			"selections": tape_selections,
		}
	return request


def _comparable(request):
	"""A request as compared with saved presets: what it builds, not its feed defaults or version."""
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json

	return canonical_json(
		{key: request.get(key) for key in ("family", "template", "selections", "tape") if request.get(key)}
	)


def style_key(style):
	"""A short stable id for a drawn style (the same style in two runs has one key)."""
	return hashlib.sha1(_comparable(style_request(style)).encode("utf-8")).hexdigest()[:16]


def suggested_label(style):
	"""A preset name for a drawn style, like the toolkit's own default style names."""
	selections = style.get("selections") or {}
	if style["family"] == KIT:
		tape = style.get("tape") or {}
		tape_selections = tape.get("selections") or {}
		parts = [
			style["template"],
			selections.get("finish"),
			selections.get("lens_appearance"),
			"+",
			tape.get("template"),
			tape_selections.get("cct"),
			tape_selections.get("output_level"),
		]
	elif style["family"] == LINEAR:
		output = selections.get("delivered_output_value")
		parts = [
			style["template"],
			selections.get("cct_code"),
			f"{output}lm" if output not in (None, "") else None,
			selections.get("lens_appearance_code"),
		]
	else:
		parts = [
			style["template"],
			*(value for value in selections.values() if isinstance(value, (str, int, float))),
		]
	return " ".join(str(part) for part in parts if part not in (None, ""))[:140]


def suggested_code(label, taken=()):
	"""A drawing code from LABEL: upper-case letters, digits and dashes, at most 24, unique among TAKEN."""
	slug = re.sub(r"[^A-Z0-9]+", "-", str(label or "").upper()).strip("-")[:24].strip("-") or "STYLE"
	code, number = slug, 1
	while code in taken:
		number += 1
		suffix = f"-{number}"
		code = slug[: 24 - len(suffix)].strip("-") + suffix
	return code


def style_entries(styles):
	"""``{key: entry}`` for ``[(style, run id or None, label or None, code or None)]``: each distinct style
	once, with its family, template, preview text, a label and drawing code (the given ones, else suggested;
	codes made unique), the runs drawn in it and its preset ``request``."""
	from illumenate_lighting.illumenate_lighting.portal.presets import CAD_CODE

	found = {}
	codes = set()
	for style, run_id, label, code in styles:
		key = style_key(style)
		entry = found.get(key)
		if entry is None:
			label = str(label or "").strip()[:140] or suggested_label(style)
			code = str(code or "").strip().upper()
			code = (
				code if CAD_CODE.match(code) and code not in codes else suggested_code(code or label, codes)
			)
			entry = found[key] = {
				"key": key,
				"family": style["family"],
				"template": style["template"],
				"style": style_text(style),
				"label": label,
				"cad_code": code,
				"runs": [],
				"request": style_request(style),
			}
			codes.add(code)
		if run_id:
			entry["runs"].append(run_id)
	return found


def drawing_styles(package):
	"""``{key: entry}`` for every style drawn without a preset (tape, linear, kit + tape): what the user may
	save as presets (:func:`style_entries`). Custom styles are left out (they map to a preset instead)."""
	return style_entries(
		(run["style"], run["id"], None, None)
		for run in package["runs"]
		if not run["style"].get("preset") and run["style"]["family"] != CUSTOM
	)


def saved_preset_names(requests, user=None):
	"""``{comparable request: preset label}`` among the presets the user sees (own, company, global)."""
	from illumenate_lighting.illumenate_lighting.portal import presets
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	wanted = {_comparable(request) for request in requests}
	if not wanted or not frappe.db.exists("DocType", presets.DOCTYPE):
		return {}
	actor = get_actor(user)
	scopes = [{"user": actor.user}]
	if actor.customer and not actor.is_internal:
		scopes.append({"customer": actor.customer, "shared_with_company": 1})
	if presets.global_supported():
		scopes.append({presets.GLOBAL: 1})
	families = sorted({request["family"] for request in requests})
	found = {}
	for scope in scopes:
		for row in frappe.get_all(
			presets.DOCTYPE,
			filters={**scope, "family": ["in", families]},
			fields=["name", "label", "request_json"],
		):
			try:
				stored = json.loads(row.get("request_json") or "{}")
			except ValueError:
				continue
			if isinstance(stored, dict):
				comparable = _comparable(stored)
				if comparable in wanted:
					found.setdefault(comparable, row.get("label") or row.get("name"))
	return found


def preview_styles(package):
	"""The drawn styles the preview offers to save, each marked with a preset already holding it."""
	return preview_entries(drawing_styles(package))


def preview_entries(styles):
	"""Style entries as the dialogs list them (no request), each with the preset already holding it."""
	saved = saved_preset_names([entry["request"] for entry in styles.values()])
	return [
		{
			**{key: value for key, value in entry.items() if key != "request"},
			"saved_as": saved.get(_comparable(entry["request"])),
		}
		for entry in sorted(styles.values(), key=lambda item: (item["family"], item["label"]))
	]


def _can_save_global():
	"""Staff may save a drawn style as a global preset (everyone's CAD catalog)."""
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	return bool(getattr(get_actor(), "is_internal", False))


def _save_style_options(options):
	"""The dialog's ``save_styles``: ``[{key, label, cad_code, shared, global}]``."""
	value = _options(options).get("save_styles") or []
	if not isinstance(value, list) or len(value) > MAX_SAVED_STYLES:
		frappe.throw(_("Invalid styles to save"))
	result = []
	for item in value:
		if not isinstance(item, dict) or not item.get("key"):
			frappe.throw(_("Invalid styles to save"))
		result.append(
			{
				"key": str(item["key"])[:40],
				"label": str(item.get("label") or "")[:140],
				"cad_code": str(item.get("cad_code") or "").strip()[:40] or None,
				"shared": _truthy(item.get("shared")),
				"global": _truthy(item.get("global")),
			}
		)
	return result


def save_drawing_styles(package, wanted):
	"""Save the drawn styles the user ticked as presets: ``(saved, warnings)``.

	``saved`` is ``[{runs, preset, label, cad_code, scope}]`` for the receipt (ILRECEIPT marks the drawing's
	style with its preset). One style that cannot be saved (a taken code, too many presets) is a warning,
	not a failed import (O5); each save runs in its own savepoint.
	"""
	if not wanted:
		return [], []
	return save_style_entries(drawing_styles(package), wanted)


def save_style_entries(styles, wanted):
	"""Save the ticked entries of ``styles`` (:func:`style_entries`) as presets: ``(saved, warnings)``."""
	from illumenate_lighting.illumenate_lighting.portal import presets
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	actor = get_actor()
	saved, warnings = [], []
	for index, item in enumerate(wanted):
		entry = styles.get(item["key"])
		if entry is None:
			warnings.append(_("A style to save was not found"))
			continue
		label = item["label"] or entry["label"]
		savepoint = f"cad_style_{index}"
		frappe.db.savepoint(savepoint)
		try:
			doc = presets.save(
				actor,
				label,
				entry["request"],
				shared_with_company="1" if item["shared"] else "0",
				cad_code=item["cad_code"] or "",
				is_global="1" if item["global"] else None,
			)
		except Exception as error:
			frappe.db.rollback(save_point=savepoint)
			warnings.append(_("Style {0} was not saved as a preset: {1}").format(label, error))
			continue
		warnings.extend(presets.global_code_warnings(doc))
		saved.append(
			{
				"runs": entry["runs"],
				"preset": doc.get("name"),
				"label": doc.get("label") or label,
				"cad_code": doc.get("cad_code") or None,
				"scope": "global" if item["global"] else "company" if item["shared"] else "mine",
			}
		)
	return saved, warnings


# --- Site (rooms, cabinets, measured home runs) ---------------------------------------------


def site_seed(package, line_keys, import_name=None, controls=None):
	"""The ``cad-site/1`` document the System Designer applies to a new design (plan 2.3).

	Spaces are named by room (the import sets each line's location to its room, and the designer makes
	one space per location). Home-run length is the longest low-voltage wire path into the run, in feet,
	raw: the designer adds its route slack and wire waste (``plan_route_slack_pct``, ``wire_waste_pct``).
	"""
	rooms = {room["id"]: room for room in package.get("rooms") or []}
	wires = {}
	for wire in package.get("wire_paths") or []:
		if wire["kind"] != "lv":
			continue
		for end in (wire["from"], wire["to"]):
			wires[end] = max(wires.get(end, 0), float(wire["path_length_in"]))
	lines = {}
	grouped = group_of_run(package)
	runs_by_id = {run["id"]: run for run in package["runs"]}
	for run in package["runs"]:
		key = line_keys.get(run["id"])
		if not key or run["id"] in grouped:
			continue
		room = rooms.get(run.get("room") or "")
		entry = {
			"runId": run["id"],
			"room": room["name"] if room else None,
			"cabinet": run.get("cabinet") or None,
			"feedMethod": (run.get("feed") or {}).get("method") or "end",
		}
		if run["id"] in wires:
			entry["homeRunLengthFt"] = round(wires[run["id"]] / 12, 2)
		lines[key] = entry
	# A group is one line: the designer gives every run of it the group's room, cabinet, feed and home
	# run (the longest low-voltage path into the group's tag or any of its runs).
	for group in package.get("groups") or []:
		key = line_keys.get(group["id"])
		members = [runs_by_id[run_id] for run_id in group.get("runs") or [] if run_id in runs_by_id]
		if not key or not members:
			continue
		room = rooms.get(group.get("room") or next((r["room"] for r in members if r.get("room")), ""))
		entry = {
			"runId": group["id"],
			"groupRuns": [run["id"] for run in members],
			"room": room["name"] if room else None,
			"cabinet": next((run["cabinet"] for run in members if run.get("cabinet")), None),
			"feedMethod": (members[0].get("feed") or {}).get("method") or "end",
		}
		measured = [wires[end] for end in (group["id"], *entry["groupRuns"]) if end in wires]
		if measured:
			entry["homeRunLengthFt"] = round(max(measured) / 12, 2)
		lines[key] = entry

	def line_of(run_id):
		group = grouped.get(run_id)
		return line_keys.get(group["id"]) if group else line_keys.get(run_id)

	return {
		"schema": SITE_SCHEMA,
		"import": import_name,
		"drawing": {key: package["drawing"].get(key) for key in ("file", "rev", "hash")},
		"rooms": [
			{
				"id": room["id"],
				"name": room["name"],
				"level": room.get("level") or "",
				"envChoice": room.get("env"),
			}
			for room in package.get("rooms") or []
		],
		"cabinets": [
			{
				"id": cabinet["id"],
				"room": (rooms.get(cabinet.get("room") or "") or {}).get("name"),
				"locationRating": cabinet.get("location_rating") or "Dry",
				"accessNote": cabinet.get("access_note") or "",
				"feedLengthFt": round(
					max(
						(
							float(wire["path_length_in"])
							for wire in package.get("wire_paths") or []
							if wire["kind"] == "line" and cabinet["id"] in (wire["from"], wire["to"])
						),
						default=0,
					)
					/ 12,
					2,
				),
			}
			for cabinet in package.get("cabinets") or []
		],
		"lines": lines,
		# Controls in v1: each control's schedule line, catalog item, cabinet and DMX address, and the
		# zones that group runs (by their lines) under a control output.
		"controls": {key: value for key, value in (controls or {}).items() if value.get("lineKey")},
		"zones": [
			{
				"id": zone["id"],
				"name": zone["name"],
				"method": zone["method"],
				"control": zone.get("control"),
				# Runs of one group share its line, which the zone lists once.
				"lines": list(dict.fromkeys(line_of(run) for run in zone.get("runs") or [] if line_of(run))),
			}
			for zone in package.get("zones") or []
		],
	}


# --- Access and freshness --------------------------------------------------------------------


def _require_enabled():
	from illumenate_lighting.illumenate_lighting.system_design.cad_access import enabled_for

	if frappe.session.user == "Guest":
		frappe.throw(_("Please log in to import a drawing"), frappe.PermissionError)
	if not enabled_for():
		frappe.throw(_("Drawing import is not available for your account yet"), frappe.PermissionError)


def _schedule(schedule, lock=False):
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	_require_enabled()
	return schedule_context(schedule, write=True, lock=lock)


def _editable_problem(doc):
	if doc.get("is_locked"):
		return _("This schedule version is locked")
	if doc.get("status") not in EDITABLE:
		return _("This schedule is {0}").format(doc.get("status") or _("not editable"))
	return None


def _sales_staff():
	from illumenate_lighting.illumenate_lighting.portal.staff import allowed

	return allowed("sales")


def _catalog_check(package, schedule_name=None):
	"""Warnings about the catalog the drawing was made on: unknown snapshot, or older than 30 days."""
	from frappe.utils import date_diff, getdate, nowdate

	from illumenate_lighting.illumenate_lighting.system_design import catalog

	warnings = []
	snapshot = package["catalog"]["snapshot_hash"]
	generated = frappe.db.get_value(catalog.SNAPSHOT_DOCTYPE, snapshot, "generated_on")
	if not generated:
		warnings.append(_("The drawing's catalog is not one this server built; download the current catalog"))
	elif snapshot != catalog.current_snapshot_hash():
		try:
			age = date_diff(nowdate(), getdate(generated))
		except Exception:
			age = 0
		if age > CATALOG_STALE_DAYS:
			warnings.append(
				_("The drawing's catalog is {0} days old; download the current one and run ILCHECK").format(
					age
				)
			)
	target = package.get("target") or {}
	if target.get("schedule") and schedule_name and target["schedule"] != schedule_name:
		warnings.append(
			_("The drawing was set up for schedule {0}; it is being imported into {1}").format(
				target["schedule"], schedule_name
			)
		)
	return warnings


def _toolkit_check(package):
	check = package["check"]
	problems = []
	# A Bluebeam PDF's counts are its reader's issues: each error is an error row of the preview.
	if check["errors"] and (package.get("source") or {}).get("tool") != "bluebeam":
		problems.append(
			_(
				"The drawing has {0} ILCHECK errors; fix or override them in AutoCAD, then run ILQUOTE again"
			).format(check["errors"])
		)
	blocking, _warning = version_check(package)
	return problems + blocking


def version_tuple(text):
	"""``(0, 5, 0)`` for ``"0.5.0"``; None for anything that is not dotted integers."""
	text = str(text or "").strip()
	if not re.fullmatch(r"\d+(\.\d+)*", text):
		return None
	return tuple(int(part) for part in text.split("."))


def version_check(package, minimums=None):
	"""``(blocking, warnings)``: the tool that wrote the package against ``ill_cad_min_versions`` (WP 1.4)."""
	if minimums is None:
		from illumenate_lighting.illumenate_lighting.portal import site_flags

		minimums = site_flags.cad_min_versions()
	source = package.get("source") or {}
	minimum = minimums.get(source.get("tool"))
	if not minimum:
		return [], []
	have, need = version_tuple(source.get("version")), version_tuple(minimum)
	if have is None or need is None:
		return [], [
			_("Could not compare drawing tool version {0} with the minimum {1}").format(
				source.get("version") or "?", minimum
			)
		]
	if have < need:
		return [
			_(
				"This drawing was made with {0} {1}; version {2} or later is required. "
				"Download the current version from the portal Resources page."
			).format(source.get("tool"), source.get("version"), minimum)
		], []
	return [], []


def sheet_status(sheet):
	status = (sheet.get("scale") or {}).get("status")
	return status if status in SCALE_ORDER else "unverified"


def scale_summary(package):
	"""The drawing's scale trust (WP 1.3): each sheet's status and the worst one among sheets with runs.

	Packages without sheets (AutoCAD 0.4.x) are ``verified`` after ILSCALE, else ``declared``: an
	AutoCAD drawing always has units, so it is never refused for scale, only warned about.
	"""
	sheets = package.get("sheets") or []
	used = {run.get("sheet") for run in package.get("runs") or [] if run.get("sheet")}
	rows = [
		{
			"id": sheet["id"],
			"label": sheet.get("label") or "",
			"page": sheet.get("page"),
			"status": sheet_status(sheet),
			"ratio": (sheet.get("scale") or {}).get("ratio"),
			"unit": (sheet.get("scale") or {}).get("unit"),
			"used": not used or sheet["id"] in used,
		}
		for sheet in sheets
	]
	considered = [row["status"] for row in rows if row["used"]]
	if not considered:
		considered = ["verified" if (package.get("drawing") or {}).get("scale_verified") else "declared"]
	return {"status": max(considered, key=SCALE_ORDER.index), "sheets": rows}


def scale_messages(package, rows, summary):
	"""Warnings for sheets that are not verified; every run on an unverified sheet says so."""
	warnings = []
	unverified = {sheet["id"] for sheet in summary["sheets"] if sheet["status"] == "unverified"}
	for sheet in summary["sheets"]:
		if not sheet["used"] or sheet["status"] == "verified":
			continue
		name = sheet["label"] or sheet["id"]
		if sheet["status"] == "declared":
			warnings.append(_("Sheet {0}: units are set but the scale was not calibrated").format(name))
		else:
			warnings.append(
				_("Sheet {0}: the scale is not verified; a quote cannot be requested until it is").format(
					name
				)
			)
	if not summary["sheets"] and summary["status"] == "declared":
		warnings.append(_("The drawing's scale was not calibrated (ILSCALE); check a known dimension"))
	if unverified:
		by_run = {run["id"]: run.get("sheet") for run in package.get("runs") or []}
		for group in package.get("groups") or []:
			by_run[group["id"]] = group.get("sheet") or next(
				(by_run.get(run_id) for run_id in group.get("runs") or [] if by_run.get(run_id)), None
			)
		for row in rows:
			sheet = by_run.get(row.get("id"))
			if sheet in unverified or (sheet is None and summary["status"] == "unverified"):
				row.setdefault("messages", []).append(_("Scale not verified"))
	return warnings


def quote_blockers(schedule_name):
	"""Why a schedule's newest drawing import stops a quote request (PDR section 10 gates)."""
	if not schedule_name or not frappe.db.exists("DocType", DOCTYPE):
		return []
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name, "status": "Committed"},
		fields=["name", "scale_status", "scale_confirmed_by", "ignored_count"],
		order_by="creation desc",
		limit=1,
	)
	if not rows:
		return []
	row = rows[0]
	blockers = []
	if row.get("scale_status") == "unverified" and not row.get("scale_confirmed_by"):
		blockers.append(
			_(
				"The drawing imported in {0} has a sheet whose scale is not verified. "
				"Ask ilLumenate applications engineering to confirm it, or calibrate and import again."
			).format(row["name"])
		)
	return blockers


def choice_groups(rows, option_values=None):
	"""Runs waiting on the same choices, grouped so one answer can fill them all (WP 1.8)."""
	groups = {}
	for row in rows:
		if row.get("status") != "needs_choice":
			continue
		missing = sorted({key for part in row.get("parts") or [] for key in part.get("missing") or []})
		if not missing:
			continue
		key = (row.get("family") or "", row.get("template") or "", tuple(missing))
		group = groups.setdefault(
			key,
			{
				"family": key[0],
				"template": key[1],
				"style": row.get("style") or key[1],
				"keys": [
					{
						"key": item,
						"values": ((option_values or {}).get((key[0], key[1])) or {}).get(item) or [],
					}
					for item in missing
				],
				"runs": [],
			},
		)
		group["runs"].append(row["id"])
	return list(groups.values())


def option_values(rows):
	"""``{(family, template): {key: [values]}}`` for the rows needing a choice.

	Tape and neon rows get their template's options. A kit row gets its kit's choices (``kit.finish``,
	``kit.lens_appearance``, ``kit.mounting_method``, as the CAD catalog lists them) and its tape's options.
	"""
	wanted = {
		(row.get("family"), row.get("template"))
		for row in rows
		if row.get("status") == "needs_choice" and row.get("family") in TAPE_FAMILIES
	}
	kits = {}
	for row in rows:
		if row.get("status") == "needs_choice" and row.get("family") == KIT:
			tape = next((part for part in row.get("parts") or [] if part.get("part") == "tape"), {})
			kits.setdefault(row.get("template"), (tape.get("family"), tape.get("template")))
	tape_codes = {(family, code) for family, code in wanted} | {
		tape for tape in kits.values() if tape[0] in TAPE_FAMILIES
	}
	tapes = _tape_option_values(tape_codes)
	result = {key: tapes[key] for key in wanted if key in tapes}
	if kits:
		choices = _kit_option_values(sorted(kit for kit in kits if kit))
		for kit, tape in kits.items():
			result[(KIT, kit)] = {**(tapes.get(tape) or {}), **(choices.get(kit) or {})}
	return result


def _tape_option_values(wanted):
	"""``{(family, code): {key: [values]}}``: each tape or neon template's options (code or name)."""
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog

	if not wanted:
		return {}
	codes = sorted({template for _family, template in wanted if template})
	templates = frappe.get_all(
		TAPE_TEMPLATE,
		filters=[["template_code", "in", codes]],
		fields=["name", "template_code"],
		ignore_permissions=True,
	) + frappe.get_all(
		TAPE_TEMPLATE,
		filters=[["name", "in", codes]],
		fields=["name", "template_code"],
		ignore_permissions=True,
	)
	by_name = {}
	for template in templates:
		by_name[template["name"]] = template
	fields = sorted({spec[0] for spec in cad_catalog.TAPE_OPTIONS.values()})
	children = {}
	for row in frappe.get_all(
		"ilL-Child-Tape-Neon-Allowed-Option",
		filters={"parenttype": TAPE_TEMPLATE, "parent": ["in", sorted(by_name)]},
		fields=["parent", "option_type", "is_default", "is_active", *fields],
		order_by="idx asc",
		ignore_permissions=True,
	):
		children.setdefault(row["parent"], []).append(row)
	result = {}
	for family, code in wanted:
		match = next(
			(name for name, row in by_name.items() if code in (name, row.get("template_code"))), None
		)
		if match:
			result[(family, code)] = {
				option["key"]: option["values"]
				for option in cad_catalog.template_options(children.get(match) or [])
			}
	for (family, _code), values in result.items():
		if family == NEON and not values.get("ip_rating"):
			# The template lists no IP ratings: offer every one the neon configurator knows.
			values["ip_rating"] = ip_rating_names()
	return result


def _kit_option_values(names):
	"""``{kit template: {"kit.finish": [...], ...}}``: the kit configurator's choices, as the CAD catalog
	precomputes them (``cad_catalog.kit_options``)."""
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog

	if not names:
		return {}
	templates = frappe.get_all(
		"ilL-Extrusion-Kit-Template",
		filters={"name": ["in", names]},
		fields=["name", "default_profile_family"],
		ignore_permissions=True,
	)
	kits = cad_catalog.load_kits([row["name"] for row in templates])
	result = {}
	for template in templates:
		options = cad_catalog.kit_options(template, kits) or {}
		result[template["name"]] = {
			KIT_CHOICE_PREFIX + key: [entry["value"] for entry in options.get(list_key) or []]
			for key, list_key in (
				("finish", "finishes"),
				("lens_appearance", "lenses"),
				("mounting_method", "mountings"),
			)
		}
	return result


def ip_rating_names():
	"""Every IP rating record (the neon configurator's own list), else IP67 and IP68."""
	if frappe.db.exists("DocType", "ilL-Attribute-IP Rating"):
		names = frappe.get_all(
			"ilL-Attribute-IP Rating", pluck="name", order_by="name asc", ignore_permissions=True
		)
		if names:
			return names
	return ["IP67", "IP68"]


def _style_map(options):
	"""``{custom style code: preset name}`` from the dialog's options (custom styles, mapped)."""
	value = _options(options).get("style_map") or {}
	if not isinstance(value, dict):
		frappe.throw(_("Invalid style map"))
	return {str(code)[:40]: str(name)[:140] for code, name in value.items() if name}


def note_mapped(rows, mapped):
	for row in rows:
		if row["id"] in mapped:
			row.setdefault("messages", []).insert(
				0, _("Mapped from custom style {0}").format(mapped[row["id"]])
			)


def previous_style_map(schedule_name):
	"""The custom-style mapping of the schedule's newest import, to prefill the dialog."""
	if not frappe.db.exists("DocType", DOCTYPE):
		return {}
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name},
		fields=["style_map_json"],
		order_by="creation desc",
		limit=1,
	)
	try:
		value = json.loads((rows[0].get("style_map_json") if rows else None) or "{}")
	except ValueError:
		return {}
	return value if isinstance(value, dict) else {}


def previous_choices(schedule_name):
	"""The choices answered in the schedule's newest import, to prefill the dialog (WP 1.8)."""
	if not frappe.db.exists("DocType", DOCTYPE):
		return {}
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name},
		fields=["choices_json"],
		order_by="creation desc",
		limit=1,
	)
	try:
		value = json.loads((rows[0].get("choices_json") if rows else None) or "{}")
	except ValueError:
		return {}
	return value if isinstance(value, dict) else {}


def on_behalf_of(doc, user=None):
	"""The customer a staff user imported for, or None (WP 1.7)."""
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	actor = get_actor(user)
	customer = doc.get("customer")
	if actor.is_internal and customer and customer != actor.customer:
		return customer
	return None


def _counts(rows, other_rows, removals, type_rows=()):
	"""Rows by status (``warning`` rows still import) and, for rows that import, by action."""
	counts = {
		"ok": 0,
		"warning": 0,
		"needs_choice": 0,
		"error": 0,
		"add": 0,
		"update": 0,
		"unchanged": 0,
		"remove": len(removals),
	}
	for row in [*rows, *other_rows, *type_rows]:
		counts[row["status"]] = counts.get(row["status"], 0) + 1
		if row.get("action") in counts and row["status"] in ("ok", "warning"):
			counts[row["action"]] += 1
	return counts


# A budget import: a quick quote from a drawing whose power and controls are not designed yet. Supplies
# are still estimated (each run's own, or a group's shared supplies), but anything that needs the system
# designed (supplies that cannot be planned, drawn supplies, wiring, controls, zones, DMX) is a warning.
BUDGET_NOTE = "Budget: quoted without power supplies ({0}). Design power before the final quote."
# Server checks about the power and control design, warnings on a budget import.
BUDGET_DEFERRED_CODES = frozenset(
	{
		"PROTOCOL_MISMATCH",
		"CONTROL_UNKNOWN",
		"CONTROL_UNKNOWN_SOURCE",
		"DMX_ADDRESS_OVERLAP",
		"DMX_UNIVERSE_FULL",
		"RUN_IN_TWO_ZONES",
		"ZONE_UNKNOWN_CONTROL",
		"WIRE_UNKNOWN_END",
	}
)


def budget_note(messages):
	"""The note on a run or group a budget import quotes without supplies: why they could not be planned."""
	reason = next((str(text) for text in reversed(messages or []) if text), "") or _("no supply fits")
	return _(BUDGET_NOTE).format(reason.rstrip("."))


def deferred_for_budget(issues):
	"""``issues`` with the power and control design errors (:data:`BUDGET_DEFERRED_CODES`) as warnings."""
	return [
		{**issue, "severity": "warning", "text": _("Budget: {0}").format(issue["text"])}
		if issue["code"] in BUDGET_DEFERRED_CODES and issue["severity"] == "error"
		else issue
		for issue in issues
	]


def _budget(options):
	return _truthy(_options(options).get("budget"))


def _plan(doc, package, choices, type_options=None, reader=None, checks=None, budget=False):
	"""``(rows, other_rows, type_rows, removals, saves, others)`` for ``package`` on ``doc``.

	``reader`` is a Bluebeam PDF's reader report: its issues join the server checks, and each markup it
	could not use is an error row (whose earlier line is kept, not removed). ``checks`` (a list)
	receives every server check issue before overrides, for the preview's issue list. ``budget``: a budget
	import (:data:`BUDGET_NOTE`), where power and control design never stop the import."""
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import FLAG

	# The configurators check access again; an editor of this schedule may configure for it.
	frappe.flags[FLAG] = doc.name
	planner = Planner(doc, package, _sales_staff(), choices, type_options, budget=budget)
	rows, other_rows, type_rows, removals, saves, others = planner.plan()
	issues = server_issues(package, checks)
	if budget:
		issues = deferred_for_budget(issues)
	saves = apply_checks(package, rows, other_rows, issues + reader_issues(reader), saves)
	if reader:
		rows = rows + reader_rows(reader)
		removals = held_removals(removals, reader)
	return rows, other_rows, type_rows, removals, saves, others


def server_issues(package, collect=None):
	"""The toolkit's gating checks, run on the server for every front end (WP 1.9), without those an
	override covers (``check.overrides``). ``collect`` (a list) receives them all, overridden or not."""
	from illumenate_lighting.illumenate_lighting.system_design import cad_catalog, drawing_checks

	try:
		catalog = cad_catalog.cad_catalog()
	except Exception:
		# The checks are a second opinion; a catalog that cannot be built must not stop the import.
		frappe.log_error(title="Drawing import: server checks skipped")
		return []
	if not catalog:
		return []
	issues = drawing_checks.check_package(package, catalog)
	# Group rules are the planner's own (plan_group runs them whether or not a catalog exists); info notes
	# (CUSTOM_STYLE) repeat what the preview row already says. Keep errors and warnings.
	# Fixture type rules are the planner's own too (plan_type validates each type's line).
	codes = drawing_checks.PORTED_CODES - drawing_checks.GROUP_CODES - drawing_checks.FIXTURE_CODES
	issues = [
		issue for issue in issues if issue["code"] in codes and issue["severity"] in ("error", "warning")
	]
	if isinstance(collect, list):
		collect.extend(issues)
	return drawing_checks.apply_overrides(issues, (package.get("check") or {}).get("overrides") or [])


def apply_checks(package, rows, other_rows, issues, saves):
	"""Errors turn their run, group or control row into an error (and drop its saves); warnings become
	messages. An issue on a grouped run is its group's."""
	by_id = {row["id"]: row for row in rows + other_rows}
	# An issue on a grouped run belongs to its group's row.
	for row in rows:
		if row.get("kind") == "group":
			for run_id in row.get("runs") or []:
				by_id.setdefault(run_id, row)
	failed = set()
	for issue in issues:
		row = by_id.get(issue["ref"])
		if row is None:
			continue
		row.setdefault("messages", []).append(issue["text"])
		if issue["severity"] == "error":
			row["status"] = "error"
			row.pop("action", None)
			failed.add(row["id"])
	return [save for save in saves if save["run"]["id"] not in failed]


def _choices(value):
	if value in (None, ""):
		return {}
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("Invalid choices"))
	if not isinstance(value, dict):
		frappe.throw(_("Invalid choices"))
	return value


def _truthy(value):
	return value is True or str(value or "").strip().lower() in ("1", "true", "yes", "on")


TYPE_OPTION_KEYS = ("keep_portal_values", "save_to_library", "spec_sheet_file_id", "replace_spec_sheet")


def _type_options(options):
	"""``{code: {keep_portal_values, save_to_library, spec_sheet_file_id, replace_spec_sheet}}``."""
	value = _options(options).get("type_options") or {}
	if not isinstance(value, dict):
		frappe.throw(_("Invalid fixture type options"))
	result = {}
	for code, chosen in value.items():
		if not isinstance(chosen, dict):
			frappe.throw(_("Invalid fixture type options"))
		result[str(code).strip().upper()[:20]] = {
			key: (str(chosen[key])[:140] if key == "spec_sheet_file_id" else _truthy(chosen[key]))
			for key in TYPE_OPTION_KEYS
			if chosen.get(key) not in (None, "", False)
		}
	return result


# --- Endpoints -------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60)
def preview_drawing_import(
	schedule,
	filename,
	content=None,
	choices=None,
	options=None,
	file_id=None,
	summary_file_id=None,
	summary_content=None,
	summary_filename=None,
):
	"""Dry run: every run's planned build and status, the lines to remove and the design delta.

	``file_id``: a marked-up PDF uploaded first through the portal pipeline, instead of ``content``.
	``summary_file_id`` or ``summary_content`` + ``summary_filename``: the Revu Markups Summary (CSV or
	XML) sent with a PDF (:func:`read_summary_upload`). ``options.overrides``: the checks accepted in
	this preview (``[{code, ref, note}]``); without it the latest committed import's overrides apply.
	The result lists every check and reader issue (``issues``) and the overrides applied."""
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import strip_prices
	from illumenate_lighting.illumenate_lighting.system_design import telemetry

	doc = _schedule(schedule)
	report = {}
	try:
		summary = read_summary_upload(doc.name, summary_file_id, summary_content, summary_filename)
		package, digest = read_package(
			filename, content, options, report=report, schedule=doc.name, file_id=file_id, summary=summary
		)
	except Exception as error:
		telemetry.record(
			"cad_preview_failed",
			doc.name,
			details={"file_type": _extension(filename), "error": str(error)[:200]},
		)
		raise
	overrides, overrides_source = portal_overrides(options, doc.name)
	package = apply_portal_overrides(package, report, overrides)
	style_map = _style_map(options)
	listed = custom_styles(package, style_map)
	package, mapped = map_custom_styles(package, style_map)
	checks = []
	budget = _budget(options)
	rows, other_rows, type_rows, removals, _saves, _others = _plan(
		doc, package, _choices(choices), _type_options(options), reader=report, checks=checks, budget=budget
	)
	note_mapped(rows, mapped)
	problem = _editable_problem(doc)
	scale = scale_summary(package)
	warnings = _catalog_check(package, doc.name) + scale_messages(package, rows, scale)
	warnings += version_check(package)[1] + reader_warnings(report)
	blocking = _toolkit_check(package)
	counts = _counts(rows, other_rows, removals, type_rows)
	groups = choice_groups(rows, option_values(rows) if counts["needs_choice"] else {})
	telemetry.record(
		"cad_preview",
		doc.name,
		details={
			"source_tool": package["source"]["tool"],
			"source_version": package["source"]["version"],
			"scale": scale["status"],
			"runs": len(package["runs"]),
			"groups": len(package.get("groups") or []),
			"counts": counts,
			"blocking": len(blocking),
			"custom_styles": len(listed),
			"mapped_runs": len(mapped),
			"fixture_types": len(type_rows),
			"fixtures": len(package.get("fixtures") or []),
		},
	)
	return strip_prices(
		{
			"success": True,
			"schedule": doc.name,
			"package_sha256": digest,
			"budget": budget,
			"budget_runs": sum(1 for row in rows if row.get("budget_power")),
			"drawing": package["drawing"],
			"source": package["source"],
			"sheets": scale["sheets"],
			"scale": {"status": scale["status"]},
			"rows": rows,
			"other_lines": other_rows,
			"fixture_types": type_rows,
			"removals": removals,
			"counts": counts,
			"choice_groups": groups,
			"previous_choices": previous_choices(doc.name),
			"custom_styles": listed,
			"previous_style_map": previous_style_map(doc.name),
			"drawing_styles": preview_styles(package),
			"can_save_global": _can_save_global(),
			"layers": report.get("layers") or [],
			"markups": report.get("markups"),
			"issues": issue_list(checks, report, package["check"]["overrides"]),
			"overrides": overrides,
			"overrides_source": overrides_source,
			"warnings": warnings,
			"blocking": blocking,
			"new_version_required": bool(problem),
			"locked_reason": problem,
			"site": {
				"rooms": len(package.get("rooms") or []),
				"cabinets": len(package.get("cabinets") or []),
				"wire_paths": len(package.get("wire_paths") or []),
				"psus": len(package.get("psus") or []),
			},
			"modified": str(doc.modified),
		}
	)


def _extension(filename):
	name = str(filename or "").strip().lower()
	return name.rsplit(".", 1)[-1][:10] if "." in name else ""


def _new_version(doc):
	"""Lock ``doc`` and continue in a new editable version (PR #375: lines keep ``line_key``)."""
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	name = doc.create_new_version(version_notes=_("Drawing import"))
	return schedule_context(name, write=True, lock=True)


def _idempotency_key(digest, schedule_name, start_modified, cad_key):
	"""Stable for a retry of the same commit (same package, same schedule state), new otherwise."""
	text = f"cad:{digest}:{schedule_name}:{start_modified}:{cad_key}"
	return hashlib.sha256(text.encode()).hexdigest()[:64]


def _save_build(schedule_name, request, entry, run, digest, start_modified, expected_modified):
	from illumenate_lighting.illumenate_lighting.portal import configuration, kit_configuration

	metadata = {"line_id": run["fixture_type"], "location": _location(run) or "", "qty": 1}
	if run.get("notes"):
		metadata["notes"] = run["notes"]
	key = _idempotency_key(digest, schedule_name, start_modified, entry["cad_run_id"])
	if request["family"] == KIT:
		metadata["qty"] = entry["qty"]
		return kit_configuration.save(
			schedule_name,
			request["selections"],
			key,
			expected_modified,
			line_key=entry.get("line_key"),
			metadata=metadata,
		)
	segments = request.get("segments")
	return configuration.save(
		schedule_name,
		request["family"],
		request["selections"],
		key,
		expected_modified,
		line_key=entry.get("line_key"),
		metadata=metadata,
		template=request["template"],
		segments=json.dumps(segments) if segments is not None else None,
	)


OTHER_FIELDS = ("line_id", "qty", "location", *LINE_TEXT_FIELDS, "notes", "cad_type_code", "cad_count_detail")


def update_other_line(line, line_data):
	"""Apply a re-imported other-manufacturer line to its existing row: a field the package left out
	keeps the line's value, one sent as null clears it. True when anything changed."""
	return write_line(
		line, {field: line_data[field] for field in (*OTHER_FIELDS, *DEALER_FIELDS) if field in line_data}
	)


CONTROL_FIELDS = (
	"qty",
	"location",
	"accessory_item",
	"accessory_item_name",
	"accessory_product_type",
	"notes",
)


# A re-import also sets a drawn supply line's Type to its tag: older imports gave it its first run's Type.
SUPPLY_FIELDS = ("line_id", *CONTROL_FIELDS)


def update_control_line(line, line_data, fields=CONTROL_FIELDS):
	"""Apply a re-imported control (or drawn supply) to its existing accessory line; True when anything changed."""
	changed = False
	for field in fields:
		if field in line_data:
			changed = _set(line, field, line_data[field]) or changed
	return changed


# Line fields only a fixture type writes (``append_line`` leaves them alone).
TYPE_ONLY_FIELDS = ("cad_type_code", "cad_count_detail", "fixture_type_ref", "fixture_type_version")


def library_company(doc):
	"""The company whose fixture type library a drawing's types are kept in: the dealer's own, or for
	staff the schedule's customer."""
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	actor = get_actor()
	if actor.customer and not actor.is_internal:
		return actor.customer
	return doc.get("customer") or actor.customer


def commit_type(doc, line, data, library):
	"""Write one fixture type's OTHER line (new, or in place keeping its line_key); ``(line, changed)``.

	A renamed type's line takes its new Type and ``cad_run_id``. Spec sheets: an upload chosen in the
	preview becomes the primary document (replacing one only when asked, as planned); a line without one
	gets the library type's. ``save_to_library`` keeps the type in the company library and links it.
	"""
	from illumenate_lighting.illumenate_lighting.portal import fixture_types
	from illumenate_lighting.illumenate_lighting.portal.line_add import append_line

	if line is None:
		line_data = {key: value for key, value in data["line_data"].items() if key not in TYPE_ONLY_FIELDS}
		error = append_line(doc, line_data, _sales_staff())
		if error:
			frappe.throw(_("Fixture type {0}: {1}").format(data["code"], error))
		line = doc.lines[-1]
		if not line.get("line_key"):
			line.line_key = uuid.uuid4().hex
		for field in TYPE_ONLY_FIELDS:
			if field in data["line_data"]:
				line.set(field, data["line_data"][field])
		changed = True
	else:
		changed = write_line(line, data["values"])
	changed = _set(line, "cad_run_id", data["cad_run_id"]) or changed
	attach = data.get("attach") or {}
	attached = None
	if attach.get("upload"):
		# Uploaded in the preview against the schedule the dialog opened; a commit into a new version
		# takes it from there.
		attached = fixture_types.finalize_schedule_upload(
			attach["upload"], doc.name, library.get("source") or doc.name
		)
		changed = fixture_types.attach_primary(doc.name, line, attached, replace=True) or changed
	elif attach.get("library") and not line.get("spec_sheet"):
		attached = attach["library"]
		changed = fixture_types.attach_primary(doc.name, line, attached, replace=False) or changed
	if data.get("save_to_library"):
		library["company"] = library["company"] or library_company(doc)
		spec = attached or (fixture_types.line_spec_file(doc.name, line) if line.get("spec_sheet") else None)
		name, version = fixture_types.save_from_drawing(data["type"], library["company"], spec)
		library["saved"].append(name)
		changed = _set(line, "fixture_type_ref", name) or changed
		changed = _set(line, "fixture_type_version", version) or changed
	return line, changed


def _remove_lines(doc, keys):
	"""Remove lines by ``line_key``, with the supply lines that belong to them."""
	keys = set(keys)
	doc.lines = [
		line
		for line in doc.lines
		if line.get("line_key") not in keys and line.get("power_supply_for_line") not in keys
	]
	for index, line in enumerate(doc.lines, start=1):
		line.idx = index


MAX_PDF_BYTES = 20 * 1024 * 1024


def read_plan_pdf(plan_pdf):
	"""The optional plotted plan: checked PDF bytes, or ``None``."""
	from illumenate_lighting.illumenate_lighting.portal.file_validation import validate_content

	if not plan_pdf:
		return None
	if not isinstance(plan_pdf, str) or len(plan_pdf) > (MAX_PDF_BYTES * 4) // 3 + 4:
		frappe.throw(_("The plan PDF is larger than 20 MB"))
	try:
		data = base64.b64decode(plan_pdf, validate=True)
	except (binascii.Error, ValueError):
		frappe.throw(_("The plan PDF could not be read"))
	try:
		validate_content("plan.pdf", data)
	except ValueError as error:
		frappe.throw(str(error))
	return data


def _has_field(fieldname):
	"""Whether ``ilL-CAD-Import`` has the column yet (a site migrates after the code is deployed)."""
	try:
		return bool(frappe.db.has_column(DOCTYPE, fieldname))
	except Exception:
		return False


def _private_file(record, filename, data, field):
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": data,
			"is_private": 1,
			"attached_to_doctype": DOCTYPE,
			"attached_to_name": record.name,
			"attached_to_field": field,
		}
	)
	file.flags.ignore_permissions = True
	file.insert()
	return file.file_url


def store_source_files(record, sources):
	"""Keep the uploaded marked-up PDF (``source_file``) and its Markups Summary (``summary_file``) as
	private Files on the import: the checked PDF and the drawing schedule are made from them later."""
	values = {}
	for key, field in (("pdf", "source_file"), ("summary", "summary_file")):
		item = sources.get(key)
		if not item or not _has_field(field):
			continue
		filename, data = item
		name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip() or f"{key}.dat"
		values[field] = _private_file(record, name[:140], data, field)
	if values:
		record.db_set(values, update_modified=False)
	return values


def store_plan_pdf(record, doc, data):
	"""Keep the plan on the import and, when the schedule has a design, in its documentation (4.6)."""
	from illumenate_lighting.illumenate_lighting.system_design import deliverables, designs
	from illumenate_lighting.illumenate_lighting.system_design.errors import DesignError

	digest = hashlib.sha256(data).hexdigest()
	stem = (record.drawing_file or "plan").rsplit(".", 1)[0]
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{stem}-rev{record.drawing_rev or 0}.pdf",
			"content": data,
			"is_private": 1,
			"attached_to_doctype": DOCTYPE,
			"attached_to_name": record.name,
			"attached_to_field": "plan_pdf",
		}
	)
	file.flags.ignore_permissions = True
	file.insert()
	record.db_set({"plan_pdf": file.file_url, "plan_pdf_sha256": digest}, update_modified=False)
	design = designs.current_design(doc)
	if design is None:
		return None
	try:
		return deliverables.upload_deliverable(
			design.name,
			"Plan PDF",
			f"rev{record.drawing_rev or 0}",
			digest,
			content=data,
			filename="plan.pdf",
		)
	except DesignError as error:
		frappe.throw(error.message)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60)
@atomic_build
def commit_drawing_import(
	schedule,
	filename,
	content,
	expected_modified=None,
	choices=None,
	confirm_removals=None,
	new_version=None,
	plan_pdf=None,
	options=None,
	file_id=None,
	summary_file_id=None,
	summary_content=None,
	summary_filename=None,
):
	"""Plan again and apply the drawing to ``schedule`` in one transaction, all or nothing.

	Returns the receipt the toolkit reads back (``ILRECEIPT``), or ``{"success": False, ...}`` with the
	rows to fix. ``new_version`` imports into a new version when the schedule is locked or quoted.
	``file_id`` is a marked-up PDF uploaded through the portal pipeline, instead of ``content``; the
	Markups Summary and ``options.overrides`` are as for the preview. The overrides are kept on the
	import (``overrides_json``) for the next preview, and a PDF (and its summary) as private Files on it
	(``source_file``, ``summary_file``).
	"""
	from illumenate_lighting.illumenate_lighting.portal.line_add import append_line
	from illumenate_lighting.illumenate_lighting.portal.schedule_lines import require_fresh

	doc = _schedule(schedule, lock=True)
	require_fresh(doc, expected_modified)
	source_schedule = doc.name
	report, sources = {}, {}
	summary = read_summary_upload(doc.name, summary_file_id, summary_content, summary_filename)
	package, digest = read_package(
		filename,
		content,
		options,
		report=report,
		schedule=doc.name,
		file_id=file_id,
		summary=summary,
		sources=sources,
	)
	overrides, _source = portal_overrides(options, doc.name)
	package = apply_portal_overrides(package, report, overrides)
	plan = read_plan_pdf(plan_pdf)
	blocking = _toolkit_check(package)
	if blocking:
		return {"success": False, "error": blocking[0], "blocking": blocking}
	problem = _editable_problem(doc)
	if problem:
		if not _truthy(new_version):
			return {"success": False, "error": problem, "new_version_required": True}
		doc = _new_version(doc)
	choices = _choices(choices)
	style_map = _style_map(options)
	type_options = _type_options(options)
	style_saves = _save_style_options(options)
	package, mapped = map_custom_styles(package, style_map)
	budget = _budget(options)
	rows, other_rows, type_rows, removals, saves, others = _plan(
		doc, package, choices, type_options, reader=report, budget=budget
	)
	note_mapped(rows, mapped)
	counts = _counts(rows, other_rows, removals, type_rows)
	if counts["error"] or counts["needs_choice"]:
		return {
			"success": False,
			"error": _("Fix the runs with errors or choices before importing"),
			"rows": rows,
			"other_lines": other_rows,
			"fixture_types": type_rows,
			"counts": counts,
		}
	if removals and not _truthy(confirm_removals):
		return {
			"success": False,
			"error": _("Confirm removing {0} lines whose runs are no longer in the drawing").format(
				len(removals)
			),
			"removals": removals,
			"confirm_removals_required": True,
		}
	modified = start_modified = str(doc.modified)
	line_keys, results = {}, {}
	for save in saves:
		entry = save["entry"]
		if entry["action"] == "unchanged":
			line_keys[entry["cad_run_id"]] = entry["line_key"]
			continue
		response = _save_build(
			doc.name, save["request"], entry, save["run"], digest, start_modified, modified
		)
		if not response.get("success"):
			frappe.throw(
				_("Run {0}: {1}").format(save["run"]["id"], response.get("error") or _("could not be saved"))
			)
		modified = response["modified"]
		line_keys[entry["cad_run_id"]] = response["line_key"]
		results[entry["cad_run_id"]] = response
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	doc = schedule_context(doc.name, write=True, lock=True)
	# An unchanged drawing writes nothing: the schedule is saved only when a line changed.
	changed = False
	by_key = {line.get("line_key"): line for line in doc.lines}
	for cad_key, line_key in line_keys.items():
		line = by_key.get(line_key)
		if line is not None:
			changed = _set(line, "cad_run_id", cad_key) or changed
	replaced_keys = {row["line_key"] for row in removals if row.get("line_key")}
	library = {"saved": [], "company": None, "source": source_schedule}
	for data in others:
		line = by_key.get(data["line_key"]) if data.get("line_key") else None
		if line is None:
			line = next(
				(
					item
					for item in doc.lines
					if item.get("cad_run_id") == data["cad_run_id"]
					and item.get("line_key") not in replaced_keys
				),
				None,
			)
		if data.get("action") == "unchanged" and line is not None:
			line_keys[data["cad_run_id"]] = line.line_key
			continue
		if data.get("kind") == "custom":
			if line is None:
				line = doc.append("lines", {})
				line.line_key = uuid.uuid4().hex
				line.cad_run_id = data["cad_run_id"]
			changed = write_custom_line(line, data["line_data"]) or changed
		elif data.get("kind") == "type":
			line, wrote = commit_type(doc, line, data, library)
			changed = changed or wrote
		elif line is not None:
			# Update in place: the line keeps its line_key, so quotes and orders stay linked.
			if data.get("kind") in ("control", "supply"):
				fields = SUPPLY_FIELDS if data["kind"] == "supply" else CONTROL_FIELDS
				changed = update_control_line(line, data["line_data"], fields) or changed
			else:
				changed = update_other_line(line, data["line_data"]) or changed
		else:
			error = append_line(doc, data["line_data"], _sales_staff())
			if error:
				frappe.throw(_("Line {0}: {1}").format(data["line_data"]["line_id"], error))
			line = doc.lines[-1]
			line.cad_run_id = data["cad_run_id"]
			if not line.get("line_key"):
				line.line_key = uuid.uuid4().hex
			changed = True
		line_keys[data["cad_run_id"]] = line.line_key
	removed_keys = [row["line_key"] for row in removals if row.get("line_key")]
	if removed_keys:
		_remove_lines(doc, removed_keys)
		changed = True
	if changed:
		doc.save(ignore_permissions=True)
	saved_styles, style_warnings = save_drawing_styles(package, style_saves)
	record = _store(
		doc,
		package,
		digest,
		rows,
		other_rows,
		removals,
		line_keys,
		others,
		choices=choices,
		style_map=style_map,
		type_rows=type_rows,
		styles=saved_styles,
		reader=report,
		overrides=overrides,
		budget=budget,
	)
	if plan is not None:
		store_plan_pdf(record, doc, plan)
	if sources.get("pdf"):
		store_source_files(record, sources)
	receipt = json.loads(record.receipt_json)
	from illumenate_lighting.illumenate_lighting.system_design import telemetry

	telemetry.record(
		"cad_import",
		doc.name,
		details={
			"import": record.name,
			"runs": len(package["runs"]),
			"groups": len(package.get("groups") or []),
			"group_members": sum(
				(row.get("parts") or [{}])[0].get("members") or 0
				for row in rows
				if row.get("kind") == "group"
			),
			"added": record.runs_added,
			"updated": record.runs_updated,
			"source_tool": package["source"]["tool"],
			"source_version": package["source"]["version"],
			"scale": record.scale_status,
			"on_behalf": bool(record.on_behalf),
			"fixture_types": len(type_rows),
			"fixtures": len(package.get("fixtures") or []),
			"types_added": sum(1 for row in type_rows if row.get("action") == "add"),
			"types_updated": sum(1 for row in type_rows if row.get("action") == "update"),
			"library_saved": len(library["saved"]),
		},
	)
	result = {
		"success": True,
		"schedule": doc.name,
		"modified": str(doc.modified),
		"receipt": receipt,
		"import": record.name,
		"source_tool": package["source"]["tool"],
	}
	if saved_styles:
		result["saved_styles"] = saved_styles
	if style_warnings:
		result["style_warnings"] = style_warnings
	return result


# --- Receipt and record ------------------------------------------------------------------------


def _configured_link(line):
	for field, doctype in (
		("configured_tape_neon", "ilL-Configured-Tape-Neon"),
		("configured_fixture", "ilL-Configured-Fixture"),
		("configured_group", "ilL-Configured-Group"),
	):
		if line.get(field):
			return doctype, line.get(field)
	return None, None


def _receipt_part(entry, line):
	doctype, name = _configured_link(line) if line is not None else (None, None)
	return {
		"part": entry["part"],
		"cad_run_id": entry["cad_run_id"],
		"line_key": line.get("line_key") if line is not None else None,
		"configured_doctype": doctype,
		"configured_name": name,
		"config_hash": frappe.db.get_value(doctype, name, "config_hash") if doctype else None,
		"part_number": (line.get("group_part_number") or line.get("ill_item_code"))
		if line is not None
		else entry.get("part_number"),
		"qty": entry.get("qty") or 1,
		"server_length_in": entry.get("server_length_in"),
		"segments_in": entry.get("segments_in") or [],
		"runs_in": entry.get("runs_in") or [],
		"watts": entry.get("watts"),
	}


def receipt_for(doc, package, rows, removals, line_keys, import_name):
	"""What ILRECEIPT stamps back into the drawing, per run: keys, part numbers, server lengths.

	A grouped run points at its group's line and lists its members (a stacked run has one per copy);
	``groups`` gives each group's line, members and shared supplies. ``fixture_types`` gives each
	type's line key (a renamed type finds its line by it), ``fixture_counts`` the fixtures counted and
	``fixture_type_library`` the library type and version each type's line is linked to.
	"""
	by_key = {line.get("line_key"): line for line in doc.lines}
	runs = []
	plans = {row["id"]: row for row in rows}
	grouped = group_of_run(package)
	parts_of = {}
	for row in rows:
		parts_of[row["id"]] = [
			_receipt_part(entry, by_key.get(line_keys.get(entry["cad_run_id"])))
			for entry in row.get("parts") or []
		]
	for run in package["runs"]:
		group = grouped.get(run["id"])
		row = plans.get(group["id"] if group else run["id"]) or {}
		parts = parts_of.get(row.get("id")) or []
		build = next((part for part in parts if part["part"] != "kit"), parts[0] if parts else {})
		item = {
			"id": run["id"],
			"handle": run["handle"],
			"fixture_type": run["fixture_type"],
			"line_key": build.get("line_key"),
			"configured_doctype": build.get("configured_doctype"),
			"configured_name": build.get("configured_name"),
			"config_hash": build.get("config_hash"),
			"part_number": build.get("part_number"),
			"server_length_in": build.get("server_length_in"),
			"drawn_length_in": row.get("drawn_length_in"),
			"cut_list_in": build.get("runs_in") or build.get("segments_in") or [],
			"parts": parts,
		}
		if group:
			members = [member for member in row.get("members") or [] if member.get("run") == run["id"]]
			item.update(
				group=group["id"],
				copies=run.get("copies") or 1,
				drawn_length_in=drawn_length_in(run),
				server_length_in=members[0].get("server_length_in") if members else None,
				cut_list_in=[
					member["server_length_in"] for member in members if member.get("server_length_in")
				],
				members=members,
			)
		runs.append(item)
	groups = []
	for group in package.get("groups") or []:
		row = plans.get(group["id"]) or {}
		build = next(iter(parts_of.get(group["id"]) or []), {})
		groups.append(
			{
				"id": group["id"],
				"handle": group["handle"],
				"fixture_type": group["fixture_type"],
				"runs": list(group.get("runs") or []),
				"line_key": build.get("line_key"),
				"configured_doctype": build.get("configured_doctype"),
				"configured_name": build.get("configured_name"),
				"config_hash": build.get("config_hash"),
				"part_number": build.get("part_number"),
				"server_length_in": row.get("server_length_in"),
				"watts": build.get("watts"),
				"members": row.get("members") or [],
				"supplies": row.get("supplies") or [],
				"include_supplies": row.get("include_supplies", True),
			}
		)
	return {
		"schema": RECEIPT_SCHEMA,
		"import": import_name,
		"schedule": doc.name,
		"schedule_version": doc.get("version") or 0,
		"modified": str(doc.modified),
		"drawing": package["drawing"],
		"runs": runs,
		"groups": groups,
		"removed": [row["id"] for row in removals],
		"other_lines": {key: line_keys.get(key) for key in line_keys if key.startswith(OTHER_PREFIX)},
		"controls": {
			control["id"]: line_keys.get(control["id"]) for control in package.get("controls") or []
		},
		# Drawn supplies (ILPSU with an Item): the one accessory line each puts on the schedule.
		"supplies": {
			psu_id: line_keys[psu_id]
			for psu_id in drawn_supply.drawn_supplies(package)
			if line_keys.get(psu_id)
		},
		"fixture_types": {
			kind["code"]: line_keys.get((OTHER_PREFIX + kind["code"])[:40])
			for kind in package.get("fixture_types") or []
		},
		"fixture_counts": fixture_counts(package),
		"fixture_type_library": {
			kind["code"]: {"id": line.get("fixture_type_ref"), "version": line.get("fixture_type_version")}
			for kind in package.get("fixture_types") or []
			if (line := by_key.get(line_keys.get((OTHER_PREFIX + kind["code"])[:40])))
			and line.get("fixture_type_ref")
		},
	}


def fixture_counts(package):
	"""``{type code: fixtures placed}`` for every fixture type of the package."""
	counts = {kind["code"]: 0 for kind in package.get("fixture_types") or []}
	for fixture in package.get("fixtures") or []:
		counts[fixture["type"]] = counts.get(fixture["type"], 0) + 1
	return counts


def _store(
	doc,
	package,
	digest,
	rows,
	other_rows,
	removals,
	line_keys,
	others=(),
	choices=None,
	style_map=None,
	type_rows=(),
	styles=(),
	reader=None,
	overrides=None,
	budget=False,
):
	from frappe.utils import now_datetime

	from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json

	previous = frappe.get_all(DOCTYPE, filters={"schedule": doc.name, "status": "Committed"}, pluck="name")
	for name in previous:
		frappe.db.set_value(DOCTYPE, name, "status", "Superseded", update_modified=False)
	run_line_keys = {run["id"]: line_keys.get(run["id"]) for run in package["runs"]}
	run_line_keys.update({group["id"]: line_keys.get(group["id"]) for group in package.get("groups") or []})
	counts = _counts(rows, other_rows, removals, type_rows)
	source = package.get("source") or {}
	customer = on_behalf_of(doc)
	record = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"schedule": doc.name,
			"schedule_version": doc.get("version") or 0,
			"status": "Committed",
			"imported_by": frappe.session.user,
			"imported_on": now_datetime(),
			"drawing_file": package["drawing"]["file"][:140],
			"drawing_rev": package["drawing"]["rev"],
			"drawing_hash": package["drawing"]["hash"],
			"toolkit_version": package["toolkit"]["version"],
			"catalog_snapshot": package["catalog"]["snapshot_hash"],
			"source_tool": source.get("tool"),
			"source_version": (source.get("version") or "")[:140],
			"source_platform": (source.get("platform") or "")[:140],
			"source_input": source.get("input"),
			"scale_status": scale_summary(package)["status"],
			"on_behalf": 1 if customer else 0,
			"on_behalf_customer": customer,
			"choices_json": canonical_json(choices or {}),
			"style_map_json": canonical_json(style_map or {}),
			"fixture_counts_json": canonical_json(fixture_counts(package)),
			"runs_added": counts["add"],
			"runs_updated": counts["update"],
			"runs_unchanged": counts["unchanged"],
			"lines_removed": counts["remove"],
			"other_lines": len(other_rows) + len(type_rows),
			"check_errors": package["check"]["errors"],
			"check_warnings": package["check"]["warnings"],
			"package_sha256": digest,
			"package_json": canonical_json(package),
			# Bluebeam PDFs: the id each markup (/NM) got, read by the next upload, and what was ignored.
			**(
				{
					"markup_map_json": canonical_json(reader.get("markup_map") or {}),
					"ignored_count": int(reader.get("ignored_count") or 0),
					"ignored_json": canonical_json(reader.get("ignored") or []),
				}
				if reader and "markup_map" in reader
				else {}
			),
			# Checks accepted in the preview (ILOVERRIDE), applied again by the schedule's next preview.
			**(
				{"overrides_json": canonical_json(list(overrides or []))}
				if _has_field("overrides_json")
				else {}
			),
			# A budget import (BUDGET_NOTE): power and controls not designed yet.
			**({"budget": 1 if budget else 0} if _has_field("budget") else {}),
			# What the tagged PDF's tags show (bluebeam_output.save_tag_views), kept from the last import.
			**(
				{"tag_views_json": canonical_json(previous_tag_views(doc.name))}
				if _has_field("tag_views_json")
				else {}
			),
		}
	)
	record.flags.cad_import_service_write = True
	record.insert(ignore_permissions=True)
	receipt = receipt_for(doc, package, rows, removals, line_keys, record.name)
	if styles:
		# Styles saved as presets in this import: ILRECEIPT marks the drawing's styles with them.
		receipt["styles"] = list(styles)
	if budget:
		receipt["budget"] = True
	record.receipt_json = canonical_json(receipt)
	controls = {
		data["cad_run_id"]: {**data["control"], "lineKey": line_keys.get(data["cad_run_id"])}
		for data in others
		if data.get("kind") == "control"
	}
	record.site_json = canonical_json(site_seed(package, run_line_keys, record.name, controls))
	record.flags.cad_import_service_write = True
	record.save(ignore_permissions=True)
	return record


def latest_site(schedule_name):
	"""The design site of the schedule's current drawing import, or ``None`` (System Designer open)."""
	if not frappe.db.exists("DocType", DOCTYPE):
		return None
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name, "status": "Committed"},
		fields=["name", "site_json"],
		order_by="creation desc",
		limit=1,
	)
	if not rows or not rows[0].site_json:
		return None
	try:
		return json.loads(rows[0].site_json)
	except ValueError:
		return None


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60)
def get_drawing_receipt(schedule, cad_import=None):
	"""The receipt of the schedule's latest (or the named) drawing import, as a download for ILRECEIPT."""
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	_require_enabled()
	doc = schedule_context(schedule)
	filters = {"schedule": doc.name}
	if cad_import:
		filters["name"] = cad_import
	rows = frappe.get_all(
		DOCTYPE, filters=filters, fields=["name", "receipt_json"], order_by="creation desc", limit=1
	)
	if not rows:
		frappe.throw(_("This schedule has no drawing import yet"), frappe.DoesNotExistError)
	return {"success": True, "import": rows[0].name, "receipt": json.loads(rows[0].receipt_json or "{}")}


@frappe.whitelist(methods=["GET"])
def list_drawing_imports(schedule):
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	_require_enabled()
	doc = schedule_context(schedule)
	return {
		"success": True,
		"imports": frappe.get_all(
			DOCTYPE,
			filters={"schedule": doc.name},
			fields=[
				"name",
				"status",
				"drawing_file",
				"drawing_rev",
				"imported_by",
				"imported_on",
				"runs_added",
				"runs_updated",
				"runs_unchanged",
				"lines_removed",
				"source_tool",
				"source_version",
				"scale_status",
				"scale_confirmed_by",
				*(["budget"] if _has_field("budget") else []),
			],
			order_by="creation desc",
			limit=20,
		),
	}


# --- Scale confirmation, history and replay (WP 1.3, 1.10) -------------------------------------


def latest_import(schedule_name):
	"""The schedule's newest Committed drawing import, or None."""
	if not schedule_name or not frappe.db.exists("DocType", DOCTYPE):
		return None
	rows = frappe.get_all(
		DOCTYPE,
		filters={"schedule": schedule_name, "status": "Committed"},
		pluck="name",
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else None


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60)
def confirm_drawing_scale(cad_import, note):
	"""An Applications Engineer vouches for an import's scale, which lifts the quote-request gate."""
	from illumenate_lighting.illumenate_lighting.portal import staff

	staff.require("design_review")
	note = str(note or "").strip()
	if len(note) < 3:
		frappe.throw(_("Say how the scale was checked (at least 3 characters)"))
	if not frappe.db.exists(DOCTYPE, cad_import):
		frappe.throw(_("Drawing import {0} was not found").format(cad_import), frappe.DoesNotExistError)
	frappe.db.set_value(
		DOCTYPE,
		cad_import,
		{"scale_confirmed_by": frappe.session.user, "scale_note": note[:1000]},
		update_modified=False,
	)
	return {"success": True, "import": cad_import, "scale_confirmed_by": frappe.session.user}


def diff_receipts(older, newer):
	"""Runs added, removed and changed between two receipts, by run id; never prices (WP 1.10)."""
	fields = ("fixture_type", "part_number", "server_length_in")
	before = {run["id"]: run for run in (older or {}).get("runs") or []}
	after = {run["id"]: run for run in (newer or {}).get("runs") or []}
	changed = []
	for run_id in sorted(set(before) & set(after)):
		changes = {
			field: {"from": before[run_id].get(field), "to": after[run_id].get(field)}
			for field in fields
			if before[run_id].get(field) != after[run_id].get(field)
		}
		if changes:
			changed.append({"id": run_id, "changes": changes})
	return {
		"added": [
			{"id": run_id, **{f: after[run_id].get(f) for f in fields}}
			for run_id in sorted(set(after) - set(before))
		],
		"removed": [
			{"id": run_id, **{f: before[run_id].get(f) for f in fields}}
			for run_id in sorted(set(before) - set(after))
		],
		"changed": changed,
		"fixture_types": diff_fixture_counts(older, newer),
	}


def diff_fixture_counts(older, newer):
	"""Fixture types added, removed and recounted between two receipts (``fixture_counts``)."""
	before = (older or {}).get("fixture_counts") or {}
	after = (newer or {}).get("fixture_counts") or {}
	return {
		"added": [{"code": code, "count": after[code]} for code in sorted(set(after) - set(before))],
		"removed": [{"code": code, "count": before[code]} for code in sorted(set(before) - set(after))],
		"changed": [
			{"code": code, "from": before[code], "to": after[code]}
			for code in sorted(set(before) & set(after))
			if before[code] != after[code]
		],
	}


def _import_receipt(schedule_name, name):
	row = frappe.db.get_value(
		DOCTYPE, {"name": name, "schedule": schedule_name}, ["name", "receipt_json"], as_dict=True
	)
	if not row:
		frappe.throw(_("Drawing import {0} is not on this schedule").format(name), frappe.DoesNotExistError)
	try:
		return json.loads(row.receipt_json or "{}")
	except ValueError:
		return {}


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60)
def diff_drawing_imports(schedule, older, newer):
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	_require_enabled()
	doc = schedule_context(schedule)
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import strip_prices

	return strip_prices(
		{
			"success": True,
			"older": older,
			"newer": newer,
			**diff_receipts(_import_receipt(doc.name, older), _import_receipt(doc.name, newer)),
		}
	)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=10, seconds=60)
def replay_drawing_import(cad_import):
	"""Support: the preview of a stored package against the schedule as it is now. Saves nothing."""
	from illumenate_lighting.illumenate_lighting.portal import staff
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import strip_prices
	from illumenate_lighting.illumenate_lighting.system_design.ilq_schema import parse_package

	staff.require("design_review")
	record = frappe.db.get_value(
		DOCTYPE,
		cad_import,
		["name", "schedule", "package_json", "choices_json", *(["budget"] if _has_field("budget") else [])],
		as_dict=True,
	)
	if not record:
		frappe.throw(_("Drawing import {0} was not found").format(cad_import), frappe.DoesNotExistError)
	doc = _schedule(record.schedule)
	package = parse_package(record.package_json or "{}")
	try:
		choices = json.loads(record.choices_json or "{}")
	except ValueError:
		choices = {}
	rows, other_rows, type_rows, removals, _saves, _others = _plan(
		doc, package, choices, budget=bool(record.get("budget"))
	)
	return strip_prices(
		{
			"success": True,
			"import": record.name,
			"schedule": doc.name,
			"rows": rows,
			"other_lines": other_rows,
			"fixture_types": type_rows,
			"removals": removals,
			"counts": _counts(rows, other_rows, removals, type_rows),
			"scale": scale_summary(package),
		}
	)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60)
def get_quote_blockers(schedule):
	"""The reasons a quote request would be refused for this schedule's drawing (WP 1.11)."""
	from illumenate_lighting.illumenate_lighting.portal.configuration import schedule_context

	doc = schedule_context(schedule)
	return {"success": True, "blockers": quote_blockers(doc.name)}
