# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The ``ilq/2`` draw-to-quote package on the server (CAD toolkit plan 1.5).

``validate_package`` checks a package against the JSON Schema exported from the Zod ``IlqPackageSchema``
(committed at ``public/system_designer/schema/ilq.schema.json``), then the cross-reference rules JSON
Schema cannot express (the Zod ``superRefine``). ``parse_package`` adds the size limit and fills the
defaults the AutoLISP writer may leave out. Both sides test against ``tools/system_designer/fixtures/cad``.
"""

import copy
import json
import re
from functools import cache
from pathlib import Path

SCHEMA = "ilq/2"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "public/system_designer/schema/ilq.schema.json"
MAX_BYTES = 5 * 1024 * 1024
MAX_RUNS = 1000
# A multi-run group's member limit, copies included (the portal group engine's, ``group_contract``).
MAX_GROUP_MEMBERS = 12
MAX_FIXTURE_TYPES = 500
MAX_FIXTURES = 10_000


class PackageError(ValueError):
	"""The package is not a valid ``ilq/2`` document; ``problems`` lists each path and reason."""

	def __init__(self, problems):
		super().__init__("; ".join(problems[:5]))
		self.problems = problems


@cache
def _validator():
	from jsonschema import Draft202012Validator

	return Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))


def _path(parts):
	return "/".join(str(part) for part in parts) or "(root)"


def group_too_big(group, members):
	"""What to say about a group over :data:`MAX_GROUP_MEMBERS` (``members`` counts stacked copies)."""
	return (
		f"Group {group.get('id') or '?'} has {members} runs; a group holds at most {MAX_GROUP_MEMBERS} "
		f"(copies included). Split it into smaller groups: in AutoCAD, ILGROUP Split divides it evenly"
	)


def _message(package, error):
	"""The schema error's text; a group with too many runs gets :func:`group_too_big` instead of the
	validator's list of every run id."""
	parts = list(error.absolute_path)
	if error.validator == "maxItems" and len(parts) == 3 and parts[0] == "groups" and parts[2] == "runs":
		group = (package.get("groups") or [])[parts[1]]
		copies = {
			run.get("id"): run.get("copies") or 1
			for run in package.get("runs") or []
			if isinstance(run, dict)
		}
		members = sum(
			copies.get(run, 1) if isinstance(copies.get(run, 1), int) else 1 for run in group["runs"]
		)
		return group_too_big(group, members)
	return error.message


def schema_problems(package):
	errors = sorted(_validator().iter_errors(package), key=lambda error: list(error.absolute_path))
	return [f"{_path(error.absolute_path)}: {_message(package, error)}" for error in errors[:20]]


def reference_problems(package):
	"""Unique ids, known rooms/cabinets/runs, one handle per run, kits with their tape, groups."""
	problems = []

	def unique(section):
		seen = set()
		for index, item in enumerate(package.get(section) or []):
			if item.get("id") in seen:
				problems.append(f"{section}/{index}/id: Duplicate id: {item.get('id')}")
			seen.add(item.get("id"))
		return seen

	sheets = unique("sheets")
	rooms, cabinets, runs, psus = unique("rooms"), unique("cabinets"), unique("runs"), unique("psus")
	unique("wire_paths")
	used_sheets = set()

	def known_sheet(sheet, path):
		if not sheet:
			return
		used_sheets.add(sheet)
		if sheet not in sheets:
			problems.append(f"{path}: Unknown sheet: {sheet}")

	for index, room in enumerate(package.get("rooms") or []):
		known_sheet(room.get("sheet"), f"rooms/{index}/sheet")
	for index, cabinet in enumerate(package.get("cabinets") or []):
		if cabinet.get("room") and cabinet["room"] not in rooms:
			problems.append(f"cabinets/{index}/room: Unknown room: {cabinet['room']}")
	handles = set()
	for index, run in enumerate(package.get("runs") or []):
		if run.get("room") and run["room"] not in rooms:
			problems.append(f"runs/{index}/room: Unknown room: {run['room']}")
		known_sheet(run.get("sheet"), f"runs/{index}/sheet")
		if run.get("cabinet") and run["cabinet"] not in cabinets:
			problems.append(f"runs/{index}/cabinet: Unknown cabinet: {run['cabinet']}")
		handle = str(run.get("handle") or "").upper()
		if handle in handles:
			problems.append(f"runs/{index}/handle: Duplicate handle: {run.get('handle')}")
		handles.add(handle)
		style = run.get("style") or {}
		if style.get("family") == "Extrusion Kit" and not style.get("tape"):
			problems.append(f"runs/{index}/style/tape: A kit style needs its tape")
		custom = style.get("custom")
		if style.get("family") == "Custom" and not custom:
			problems.append(f"runs/{index}/style/custom: A custom style needs its definition")
		if style.get("family") != "Custom" and custom:
			problems.append(f"runs/{index}/style/custom: Only a Custom style has a definition")
		if custom and custom.get("code") != style.get("template"):
			problems.append(f"runs/{index}/style/template: A custom style is named by its code")
	for index, psu in enumerate(package.get("psus") or []):
		if psu.get("cabinet") and psu["cabinet"] not in cabinets:
			problems.append(f"psus/{index}/cabinet: Unknown cabinet: {psu['cabinet']}")
		for position, run in enumerate(psu.get("runs") or []):
			if run not in runs:
				problems.append(f"psus/{index}/runs/{position}: Unknown run: {run}")
	controls = unique("controls")
	unique("zones")
	for control_id in controls & (runs | psus | cabinets):
		problems.append(f"controls: Control id is used elsewhere: {control_id}")
	for index, control in enumerate(package.get("controls") or []):
		if control.get("cabinet") and control["cabinet"] not in cabinets:
			problems.append(f"controls/{index}/cabinet: Unknown cabinet: {control['cabinet']}")
		if control.get("room") and control["room"] not in rooms:
			problems.append(f"controls/{index}/room: Unknown room: {control['room']}")
		source = control.get("control_from")
		if source and (source not in controls or source == control.get("id")):
			problems.append(f"controls/{index}/control_from: Unknown control: {source}")
		handle = str(control.get("handle") or "").upper()
		if handle in handles:
			problems.append(f"controls/{index}/handle: Duplicate handle: {control.get('handle')}")
		handles.add(handle)
	zoned = set()
	for index, zone in enumerate(package.get("zones") or []):
		if zone.get("control") and zone["control"].get("id") not in controls:
			problems.append(f"zones/{index}/control/id: Unknown control: {zone['control'].get('id')}")
		for position, run in enumerate(zone.get("runs") or []):
			if run not in runs:
				problems.append(f"zones/{index}/runs/{position}: Unknown run: {run}")
			elif run in zoned:
				problems.append(f"zones/{index}/runs/{position}: Run is in two zones: {run}")
			zoned.add(run)
	for index, count in enumerate(package.get("counts") or []):
		known_sheet(count.get("sheet"), f"counts/{index}/sheet")
		if count.get("room") and count["room"] not in rooms:
			problems.append(f"counts/{index}/room: Unknown room: {count['room']}")
	if (package.get("drawing") or {}).get("scale_verified"):
		for index, sheet in enumerate(package.get("sheets") or []):
			status = (sheet.get("scale") or {}).get("status")
			if sheet.get("id") in used_sheets and status != "verified":
				problems.append(
					f"sheets/{index}/scale/status: Drawing says its scale is verified "
					f"but sheet {sheet.get('id')} is {status}"
				)
	groups = unique("groups")
	for group_id in groups & (runs | psus | cabinets | controls):
		problems.append(f"groups: Group id is used elsewhere: {group_id}")
	copies = {run.get("id"): run.get("copies") or 1 for run in package.get("runs") or []}
	grouped = set()
	for index, group in enumerate(package.get("groups") or []):
		if group.get("room") and group["room"] not in rooms:
			problems.append(f"groups/{index}/room: Unknown room: {group['room']}")
		known_sheet(group.get("sheet"), f"groups/{index}/sheet")
		handle = str(group.get("handle") or "").upper()
		if handle in handles:
			problems.append(f"groups/{index}/handle: Duplicate handle: {group.get('handle')}")
		handles.add(handle)
		members = 0
		for position, run in enumerate(group.get("runs") or []):
			if run not in runs:
				problems.append(f"groups/{index}/runs/{position}: Unknown run: {run}")
			elif run in grouped:
				problems.append(f"groups/{index}/runs/{position}: Run is in two groups: {run}")
			grouped.add(run)
			members += copies.get(run, 1)
		if members > MAX_GROUP_MEMBERS:
			problems.append(f"groups/{index}/runs: {group_too_big(group, members)}")
	for index, run in enumerate(package.get("runs") or []):
		if (run.get("copies") or 1) > 1 and run.get("id") not in grouped:
			problems.append(f"runs/{index}/copies: Stacked run {run.get('id')} is in no group")
	problems.extend(fixture_problems(package, rooms, handles, known_sheet))
	ends = runs | psus | cabinets | controls | groups
	for index, wire in enumerate(package.get("wire_paths") or []):
		for end in ("from", "to"):
			if wire.get(end) not in ends:
				problems.append(f"wire_paths/{index}/{end}: Unknown end: {wire.get(end)}")
	return problems


def fixture_problems(package, rooms, handles, known_sheet):
	"""Fixture types and their instances: one Type code space with runs, groups and other lines."""
	problems = []
	codes = {}

	def claim(code, owner, path):
		key = str(code or "").strip().upper()
		holder = codes.get(key)
		if holder and holder != owner:
			problems.append(f"{path}: Type {code} is used by {holder} and {owner}")
		codes.setdefault(key, owner)

	for run in package.get("runs") or []:
		claim(run.get("fixture_type"), "a run", "runs")
	for group in package.get("groups") or []:
		claim(group.get("fixture_type"), "a run", "groups")
	other_codes = set()
	for index, line in enumerate(package.get("other_lines") or []):
		key = str(line.get("fixture_type") or "").strip().upper()
		if key in other_codes:
			problems.append(
				f"other_lines/{index}/fixture_type: Duplicate other line: {line.get('fixture_type')}"
			)
		other_codes.add(key)
		claim(line.get("fixture_type"), "an other line", f"other_lines/{index}/fixture_type")
	types = set()
	for index, kind in enumerate(package.get("fixture_types") or []):
		if kind.get("code") in types:
			problems.append(f"fixture_types/{index}/code: Duplicate fixture type: {kind.get('code')}")
		types.add(kind.get("code"))
		claim(kind.get("code"), "a fixture type", f"fixture_types/{index}/code")
	for index, kind in enumerate(package.get("fixture_types") or []):
		base = kind.get("base")
		if base and (base == kind.get("code") or base not in types):
			problems.append(f"fixture_types/{index}/base: Unknown base type: {base}")
	counted, ids = set(), set()
	for index, fixture in enumerate(package.get("fixtures") or []):
		if fixture.get("id") in ids:
			problems.append(f"fixtures/{index}/id: Duplicate id: {fixture.get('id')}")
		ids.add(fixture.get("id"))
		if fixture.get("type") not in types:
			problems.append(f"fixtures/{index}/type: Unknown fixture type: {fixture.get('type')}")
		counted.add(fixture.get("type"))
		known_sheet(fixture.get("sheet"), f"fixtures/{index}/sheet")
		if fixture.get("room") and fixture["room"] not in rooms:
			problems.append(f"fixtures/{index}/room: Unknown room: {fixture['room']}")
		handle = str(fixture.get("handle") or "").upper()
		if handle in handles:
			problems.append(f"fixtures/{index}/handle: Duplicate handle: {fixture.get('handle')}")
		handles.add(handle)
	for index, kind in enumerate(package.get("fixture_types") or []):
		if kind.get("code") not in counted:
			problems.append(f"fixture_types/{index}/code: Fixture type {kind.get('code')} has no fixtures")
	return problems


def validate_package(package):
	"""A list of problems (empty when valid)."""
	if not isinstance(package, dict):
		return ["(root): a package must be a JSON object"]
	problems = schema_problems(package)
	return problems or reference_problems(package)


def derived_source(package):
	"""The ``source`` a package without one came from: DXF uploads say ``dxf-1``, the rest are AutoCAD."""
	toolkit = package.get("toolkit") or {}
	if toolkit.get("version") == "dxf-1":
		return {"tool": "dxf", "version": "dxf-1", "platform": toolkit.get("platform"), "input": "dxf"}
	return {
		"tool": "autocad",
		"version": toolkit.get("version") or "",
		"platform": toolkit.get("platform"),
		"input": "ilq",
	}


def with_defaults(package):
	"""A copy with the Zod defaults filled in, so the import reads every key the same way."""
	package = copy.deepcopy(package)
	package.setdefault("target", {})
	package["target"].setdefault("schedule", "")
	package["target"].setdefault("schedule_version", 0)
	package["target"].setdefault("project", "")
	for section in (
		"rooms",
		"cabinets",
		"psus",
		"wire_paths",
		"other_lines",
		"controls",
		"zones",
		"sheets",
		"counts",
		"groups",
		"fixture_types",
		"fixtures",
	):
		package.setdefault(section, [])
	package.setdefault("source", derived_source(package))
	for sheet in package["sheets"]:
		sheet.setdefault("label", "")
	for control in package["controls"]:
		control.setdefault("erp", {})
		if control.get("dmx"):
			control["dmx"].setdefault("start_address", "auto")
	for zone in package["zones"]:
		zone.setdefault("runs", [])
	for kind in package["fixture_types"]:
		kind.setdefault("size_rule", "symbol")
		for entity in (kind.get("symbol") or {}).get("entities") or []:
			if entity.get("kind") == "pline":
				entity.setdefault("closed", False)
			elif entity.get("kind") == "text":
				entity.setdefault("rotation", 0)
	for fixture in package["fixtures"]:
		fixture.setdefault("rotation", 0)
	for room in package["rooms"]:
		room.setdefault("level", "")
		room.setdefault("env", "dry-concealed")
	for cabinet in package["cabinets"]:
		cabinet.setdefault("location_rating", "Dry")
		cabinet.setdefault("access_note", "")
	for psu in package["psus"]:
		psu.setdefault("runs", [])
	for group in package["groups"]:
		group.setdefault("erp", {})
		power = group.setdefault("power", {})
		power.setdefault("include_supplies", True)
		power.setdefault("allocation", "grouped")
	package["check"].setdefault("overrides", [])
	for run in package["runs"]:
		run["style"].setdefault("selections", {})
		if run["style"].get("tape"):
			run["style"]["tape"].setdefault("selections", {})
		run.setdefault("feed", {})
		run["feed"].setdefault("method", "end")
		run["feed"].setdefault("point_handles", [])
		run.setdefault("erp", {})
		run.setdefault("copies", 1)
		for segment in run["segments"]:
			segment.setdefault("end_type", "ENDCAP")
	return package


def decode_text(data):
	"""The text of a package file: UTF-8 (with or without a BOM), else the Windows ANSI code page.

	AutoCAD writes text files in the system code page, so toolkits before 0.9.1 wrote a degree sign
	or an accented letter in a room name or note as one Windows-1252 byte (0xB0 for "°"), which is
	not UTF-8. Latin-1 is the last resort: it maps every byte, so a file is never refused for this.
	"""
	for encoding in ("utf-8-sig", "cp1252"):
		try:
			return bytes(data).decode(encoding)
		except UnicodeDecodeError:
			continue
	return bytes(data).decode("latin-1")


CAD_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
# Dropped from a CAD id (the toolkit's ``il-id-clean``): apostrophes and quotes, straight and curly.
ID_DROPPED = frozenset("\"'`\u00b4\u2018\u2019\u201c\u201d")
# The sections whose rows point at a room by its id.
ROOM_REFERENCES = ("runs", "fixtures", "cabinets", "controls", "groups", "counts")


def clean_id(text):
	"""``text`` as a CAD id, the toolkit's ``il-id-clean``: letters, digits, ".", "_" and "-" kept,
	apostrophes and quotes dropped, anything else "-", at most 40 characters, starting with a letter
	or digit ("Z-117-MEN'S-RESTROOM" -> "Z-117-MENS-RESTROOM")."""
	out = "".join(
		char if char.isascii() and (char.isalnum() or char in "._-") else "" if char in ID_DROPPED else "-"
		for char in str(text or "")
	)
	return out.lstrip("._-")[:40].rstrip("._-")


def unique_id(slug, used, size=40):
	"""The toolkit's ``il-unique-id``: ``slug``, else ``slug-2``, ``slug-3`` ... within ``size``."""
	candidate, number = slug, 1
	while candidate in used:
		number += 1
		suffix = f"-{number}"
		candidate = slug[: size - len(suffix)].rstrip("._-") + suffix
	return candidate


def repair_room_ids(package):
	"""Give rooms a valid id where toolkits before 0.10.2 made one from the room's name with an
	apostrophe or another character the schema refuses, and point every reference at it; the toolkit's
	``il-repair-room-ids`` makes the same ids. Returns ``{old: new}``."""
	if not isinstance(package, dict) or not isinstance(package.get("rooms"), list):
		return {}
	rooms = [room for room in package["rooms"] if isinstance(room, dict)]
	used = {room.get("id") for room in rooms if isinstance(room.get("id"), str)}
	renamed = {}
	for room in rooms:
		old = room.get("id")
		if not isinstance(old, str) or CAD_ID.match(old):
			continue
		new = renamed.get(old) or unique_id(clean_id(old) or "Z-Room", used)
		used.add(new)
		renamed[old] = room["id"] = new
	for section in ROOM_REFERENCES:
		for row in package.get(section) or []:
			if isinstance(row, dict) and row.get("room") in renamed:
				row["room"] = renamed[row["room"]]
	return renamed


# The sections whose ids are typed tags in the toolkit (``il-ask-id``), with the id a tag with nothing
# usable left becomes; the toolkit's ``*il-typed-id-kinds*`` lists the same, in the same order.
TAG_KINDS = (("cabinets", "CAB"), ("psus", "PS"), ("controls", "CTL"), ("groups", "G"))


def repair_tag_ids(package):
	"""Give cabinets, PSUs, controls and groups a valid id where toolkits before 0.13.2 kept a typed tag
	the schema refuses ("CAB 1"), and point every reference at it: run, PSU and control ``cabinet``,
	control ``control_from``, wire ends, zone controls and check overrides. A new id is unique among
	runs, cabinets, PSUs, controls and groups; the toolkit's ``il-repair-tag-ids`` makes the same ids.
	Returns ``{section: {old: new}}`` for the sections that changed."""
	if not isinstance(package, dict):
		return {}

	def rows(section):
		value = package.get(section)
		return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []

	used = {
		row.get("id")
		for section in ("runs", *(name for name, _ in TAG_KINDS))
		for row in rows(section)
		if isinstance(row.get("id"), str)
	}
	renamed = {}
	for section, fallback in TAG_KINDS:
		section_map = {}
		for row in rows(section):
			old = row.get("id")
			if not isinstance(old, str) or CAD_ID.match(old):
				continue
			if old not in section_map:
				section_map[old] = unique_id(clean_id(old) or fallback, used)
				used.add(section_map[old])
			row["id"] = section_map[old]
		if section_map:
			renamed[section] = section_map
	if not renamed:
		return {}
	cabinets, controls = renamed.get("cabinets", {}), renamed.get("controls", {})
	ends = {}
	for section, _ in TAG_KINDS:
		for old, new in renamed.get(section, {}).items():
			ends.setdefault(old, new)

	def rename(row, key, names):
		if row.get(key) in names:
			row[key] = names[row[key]]

	for section in ("runs", "psus", "controls"):
		for row in rows(section):
			rename(row, "cabinet", cabinets)
	for row in rows("controls"):
		rename(row, "control_from", controls)
	for row in rows("zones"):
		if isinstance(row.get("control"), dict):
			rename(row["control"], "id", controls)
	for row in rows("wire_paths"):
		rename(row, "from", ends)
		rename(row, "to", ends)
	check = package.get("check")
	for row in (check.get("overrides") if isinstance(check, dict) else None) or []:
		if isinstance(row, dict):
			rename(row, "ref", ends)
	return renamed


def parse_package(content):
	"""Parse ``content`` (text, bytes or a dict), check it, and return it with defaults filled in."""
	if isinstance(content, (bytes, bytearray)):
		if len(content) > MAX_BYTES:
			raise PackageError(["(root): the package is larger than 5 MB"])
		content = decode_text(content)
	if isinstance(content, str):
		if len(content.encode("utf-8")) > MAX_BYTES:
			raise PackageError(["(root): the package is larger than 5 MB"])
		try:
			content = json.loads(content)
		except ValueError:
			raise PackageError(["(root): the package is not valid JSON"]) from None
	repair_room_ids(content)
	repair_tag_ids(content)
	problems = validate_package(content)
	if problems:
		raise PackageError(problems)
	return with_defaults(content)
