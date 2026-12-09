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
them. Files exported from real Revu and placed in ``tools/bluebeam/seed/`` (:data:`SEED_FILES`) are copied
into the kit verbatim; without them the README tells the user how to make the tools and columns by hand.

D6: no prices. :func:`cad_catalog.forbidden_keys` runs over every JSON file the kit carries.
"""

import csv
import hashlib
import io
import json
import math
import re
import zipfile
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
	"ilL W/ft",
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
	"""``{ilL W/ft, ilL Max run (ft)}`` from a catalog variant (only what the catalog has).

	Max run is the tape configurator's effective split length, as the toolkit's hint computes it
	(``tools/cad_toolkit/reference/cad_subset.max_run_ft``): the lesser of the catalog's max watts per
	run over W/ft and the variant's voltage-drop run, rounded down to 0.1 ft.
	"""
	hints = {}
	watts = _number((variant or {}).get("w_per_ft"))
	if watts:
		hints["ilL W/ft"] = watts
	limits = []
	max_watts = _number((settings or {}).get("max_watts_per_run"))
	if watts and max_watts:
		limits.append(max_watts / watts)
	vd = _number((variant or {}).get("max_run_vd_ft"))
	if vd:
		limits.append(float(vd))
	if limits:
		hints["ilL Max run (ft)"] = math.floor(min(limits) * 10 + 1e-9) / 10
	return hints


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
			variant = None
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
			columns={"ilL Style": template["code"]},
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
		(
			"Custom columns: columns.xml (exported from Revu) is in this kit; import it in Manage Columns."
			if "columns.xml" in seeds
			else "Custom columns: in Revu's Markups list open Manage Columns and add each column listed under "
			"Custom columns below, with exactly that name and type. For a Choice column, import its list from "
			"the choices folder (one item per line, column A). Type each Formula exactly as written."
		),
		(
			"Tools: ilLumenate-master.btx (exported from Revu) is in this kit; import it into the Tool Chest "
			"(Manage Tool Sets). Then add any tool from tools.csv the tool set does not have yet."
			if "ilLumenate-master.btx" in seeds
			else "Tools: make each tool in tools.csv (also listed below). Draw the markup shown (Polylength, "
			"Count, Area...), set its Subject exactly as listed, its colour, and the column values listed "
			"(ilL Kind, ilL Style, ilL W/ft, ilL Max run (ft)...), then right-click it and Add to Tool Chest, "
			"in one tool set named ilLumenate."
		),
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
				str(columns[key]) for key in ("ilL W/ft", "ilL Max run (ft)") if columns.get(key) is not None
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
	for name, what in contents:
		flow.bullet(f"{name}: {what}")
	if not seeds:
		flow.paragraph(
			"No Revu tool set (.btx) or column set is included yet: their formats are not published by Bluebeam, "
			"so this kit only carries files exported from Revu itself.",
			size=8.5,
		)
	return flow.finish().to_bytes()
