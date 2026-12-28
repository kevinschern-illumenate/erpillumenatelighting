"""Work out what a schedule line's generated spec sheet should show.

``resolve(schedule, line)`` returns the line's template, the template's current spec sheet,
the part number, the Part Number Builder step codes (and where each came from) and the footer
text. The fill itself is ``spec_sheet_fill``.

**The build first, the part number second** (decision D2 in
``docs/GENERATED_SPEC_SUBMITTALS_PDR_2026_12.md``). ``selections`` walks the template's
``part_no_configurator`` rows (lookups 90 and up, and rows with no options, are not on the
sheet):

1. A step the build stored a choice for (``_SKU_FIELDS``, ``_VALUE_FIELDS``, a kit's or power
   supply's ``variant_selections``) takes that choice, matched to the step's code, value or
   label. Its token in the part number is reserved first, so the same code in two steps (a WH
   lens and a WH finish) cannot be swapped. A part number that shows a different code for the
   step is warned; the build wins, because it is what was priced and ordered.
2. Any other step takes the first unused dash-separated token of the part number that is one of
   its codes (part numbers do not always follow the step order), else its only or default code
   (a kit's stock ``2M`` is not in its part number).
3. A free Length (``__length_metadata__``) takes the length token (``36.0``, ``120``); an LED
   sheet's Coverage (``__coverage_metadata__``) takes a ``48X48`` token.
4. The feeds come from the tokens after the length: the last is the end feed (``C``, ``E5``),
   the one before it the start feed (``E1``; a tape writes only the leader feet, ``10``, when its
   start direction has one option). A feed with no length selects the length step's blank option
   (``Endcap``) when the sheet has one. A jointed run (``J(...)``) and a group have no feeds.

Groups use their group part number: the runs share every specification, and the length and
feeds are per run, so those steps are left blank. 206 Lighting templates are left on the old
submittal path (owner, 2026-11-23).
"""

import json
import re

import frappe

CONFIGURATOR_CHILD = "ilL-Child-Webflow-Configurator-Option"
CONFIGURATOR_FIELD = "part_no_configurator"
LOOKUP_STEP = 90
LENGTH_METADATA = "__length_metadata__"
COVERAGE_METADATA = "__coverage_metadata__"
FEED_PAIRS = (("Start Feed Direction", "Start Feed Length"), ("End Feed Direction", "End Feed Length"))
OUT_OF_SCOPE_BRANDS = ("lighting_206",)
VENDOR_SHEET_MISSING = "no vendor spec sheet; use Upload Vendor Spec on the template"
# Staff who may run the schedule pre-flight (``preflight``), besides System Managers.
PREFLIGHT_CAPABILITIES = ("support", "sales", "engineering", "design_review", "catalog")
# Who may read ``readiness`` besides System Managers: the Spec Submittal Readiness page's readers.
READINESS_CAPABILITIES = ("catalog", "engineering", "design_review")

# Where a step's value came from (provenance).
BUILD, PART_NUMBER, DEFAULT = "build", "part_number", "default"

# A configured build: (line field, build doctype).
_BUILDS = (
	("configured_group", "ilL-Configured-Group"),
	("configured_fixture", "ilL-Configured-Fixture"),
	("configured_tape_neon", "ilL-Configured-Tape-Neon"),
	("configured_led_sheet", "ilL-Configured-LED-Sheet"),
	("kit_template", "ilL-Extrusion-Kit-Template"),
)
_HASHED_BUILDS = (
	"ilL-Configured-Group",
	"ilL-Configured-Fixture",
	"ilL-Configured-Tape-Neon",
	"ilL-Configured-LED-Sheet",
)

# The build's stored codes, by the option type of the step they choose.
_SKU_FIELDS = {
	"ilL-Configured-Fixture": {
		"Environment Rating": "sku_environment_code",
		"CCT": "sku_cct_code",
		"Lens Appearance": "sku_lens_code",
		"Output Level": "sku_fixture_output_code",
		"Mounting Method": "sku_mounting_code",
		"Finish": "sku_finish_code",
	},
	"ilL-Configured-Tape-Neon": {
		"CCT": "sku_cct_code",
		"Output Level": "sku_output_code",
		"Environment Rating": "sku_environment_code",
		"IP Rating": "sku_environment_code",
		"PCB Mounting": "sku_pcb_mounting_code",
		"PCB Finish": "sku_pcb_finish_code",
	},
	"ilL-Configured-LED-Sheet": {
		"Environment Rating": "sku_environment_code",
		"CCT": "sku_cct_code",
		"Output Level": "sku_output_code",
		"Mounting Method": "sku_mounting_code",
		"Mounting": "sku_mounting_code",
		"Finish": "sku_finish_code",
	},
}
# Stored choices that are names or labels, not codes; used where the code field is empty.
_VALUE_FIELDS = {
	"ilL-Configured-Tape-Neon": {
		"PCB Mounting": "pcb_mounting",
		"PCB Finish": "pcb_finish",
		"Mounting Method": "mounting_method",
		"Finish": "finish",
	},
	"ilL-Configured-LED-Sheet": {
		"Mounting Method": "selected_mounting",
		"Mounting": "selected_mounting",
		"Finish": "selected_finish",
	},
}
# A kit's, power supply's or controller's stored selections: key -> option type. The driver and
# controller keys are the ``name`` of ``driver_controller_configurator.DRIVER_STEPS`` and
# ``CONTROLLER_STEPS`` (a test keeps them in step).
_KIT_SELECTIONS = {
	"lens_appearance": "Lens Appearance",
	"mounting_method": "Mounting Method",
	"finish": "Finish",
}
_DRIVER_SELECTIONS = {
	"wattage": "Wattage",
	"voltage_output": "Voltage Output",
	"input_protocol": "Input Protocol",
	"output_protocol": "Output Protocol",
	"form": "Form",
}
_CONTROLLER_SELECTIONS = {
	"controller_type": "Controller Type",
	"channels": "Channels",
	"zones": "Zones",
	"input_protocol": "Input Protocol",
	"output_protocol": "Output Protocol",
	"wireless_protocol": "Wireless Protocol",
	"mounting_type": "Mounting Type",
}
# A Pre-Assembled fixture's Stock Variant: field -> option type. The keys are the ``name`` of
# ``stock_fixture_configurator.STEPS`` (``template_preassembled.STEPS``; a test keeps them in step).
_STOCK_FIXTURE_SELECTIONS = {
	"environment_rating": "Environment Rating",
	"cct": "CCT",
	"lens_appearance": "Lens Appearance",
	"output_level": "Output Level",
	"mounting_method": "Mounting Method",
	"finish": "Finish",
	"length_code": "Length",
}
_STOCK_FIXTURE = "Pre-Assembled Linear"
# The Stock Variant fields a Pre-Assembled line's sheet reads.
_STOCK_VARIANT_FIELDS = (
	*_STOCK_FIXTURE_SELECTIONS,
	"parent",
	"item",
	"nominal_length_in",
	"actual_length_mm",
	"fixture_watts",
	"max_run_qty",
	"max_run_ft",
)

# Built length, runs and watts for the line summary: (doctype, length mm, runs, watts).
_SUMMARY_FIELDS = {
	"ilL-Configured-Fixture": ("manufacturable_overall_length_mm", "runs_count", "total_watts"),
	"ilL-Configured-Tape-Neon": ("manufacturable_length_mm", None, "total_watts"),
	"ilL-Configured-LED-Sheet": (None, None, "total_system_watts"),
}

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_COVERAGE = re.compile(r"\d+(?:\.\d+)?[xX]\d+(?:\.\d+)?")
_FEED = re.compile(r"([A-Za-z]*)(\d+(?:\.\d+)?)?")
# Part number endings that are not steps: a jointed run J(hash), a group GRP(hash), a variant V(id).
_SUFFIX = re.compile(r"(?:J|GRP|V)\([^)]*\)", re.IGNORECASE)


def _allowed(row):
	"""A row's options. A fixture's Output Level lists them per lens
	(``{"lensMap": {"WH": [...], ...}}``); the sheet offers every lens's, so they are merged."""
	raw = row.get("allowed_values_json")
	try:
		values = json.loads(raw) if isinstance(raw, str) else (raw or [])
	except (TypeError, ValueError):
		return []
	if isinstance(values, dict):
		lens_map = values.get("lensMap")
		merged, seen = [], set()
		for options in lens_map.values() if isinstance(lens_map, dict) else []:
			for value in options if isinstance(options, list) else []:
				code = str(value.get("code") or "").strip() if isinstance(value, dict) else ""
				if code and code not in seen:
					seen.add(code)
					merged.append(value)
		values = merged
	return [value for value in values if isinstance(value, dict)] if isinstance(values, list) else []


def _codes(row):
	return [str(value.get("code") or "").strip() for value in _allowed(row) if value.get("code")]


def _free_kind(row):
	"""``length`` or ``coverage`` for a step whose value is typed, not chosen."""
	values = {value.get("value") for value in _allowed(row)}
	if LENGTH_METADATA in values:
		return "length"
	if COVERAGE_METADATA in values:
		return "coverage"
	return None


def _is_free_length(row):
	return _free_kind(row) == "length"


def _has_blank(row):
	"""Whether the row offers a blank code (a feed length's "Endcap")."""
	return any(
		not str(value.get("code") or "").strip()
		and value.get("value") not in (LENGTH_METADATA, COVERAGE_METADATA)
		for value in _allowed(row)
	)


def _default_code(row):
	codes = _codes(row)
	if len(codes) == 1:
		return codes[0]
	defaults = [
		str(value.get("code")) for value in _allowed(row) if value.get("is_default") and value.get("code")
	]
	return defaults[0] if len(defaults) == 1 else None


def _match(token, codes):
	return next((code for code in codes if code.lower() == token.lower()), None)


def _as_number(value):
	text = str(value if value is not None else "").strip()
	if not _NUMBER.fullmatch(text):
		return None
	return float(text)


def option_code(row, value):
	"""The row's code for a stored choice: its code, value or label (case-insensitive), or the
	same number (a driver's wattage ``60.0`` is the option valued ``60``). None when no option, or
	more than one, matches."""
	text = str(value if value is not None else "").strip()
	if not text:
		return None
	options = [option for option in _allowed(row) if str(option.get("code") or "").strip()]
	for key in ("code", "value", "label"):
		found = {
			str(option["code"]).strip()
			for option in options
			if str(option.get(key) or "").strip().lower() == text.lower()
		}
		if found:
			return found.pop() if len(found) == 1 else None
	number = _as_number(text)
	if number is None:
		return None
	for key in ("code", "value", "label"):
		found = {str(option["code"]).strip() for option in options if _as_number(option.get(key)) == number}
		if found:
			return found.pop() if len(found) == 1 else None
	return None


def builder_steps(rows):
	"""The template's Part Number Builder steps in order: the steps the sheet shows. Lookups
	(90 and up), the series (0) and rows with no options are left out."""
	steps = []
	for row in rows or []:
		try:
			number = int(row.get("option_step"))
		except (TypeError, ValueError):
			continue
		if number <= 0 or number >= LOOKUP_STEP or not _allowed(row):
			continue
		steps.append({**row, "option_step": number})
	return sorted(steps, key=lambda row: row["option_step"])


def _strip_series(part_number, prefixes):
	"""The part number's tokens after the longest of ``prefixes`` it starts with."""
	tokens = [token for token in str(part_number or "").strip().split("-") if token != ""]
	if isinstance(prefixes, str):
		prefixes = (prefixes,)
	best = 0
	for prefix in prefixes or ():
		series = [token.lower() for token in str(prefix or "").strip().split("-") if token != ""]
		if series and len(series) < len(tokens) and [t.lower() for t in tokens[: len(series)]] == series:
			best = max(best, len(series))
	return tokens[best:]


def _label(row):
	return row.get("option_label") or row.get("option_type") or f"Step {row['option_step']}"


def _feed_sides(ordered):
	"""``[(direction row or None, length row or None), ...]`` for the start and the end feed."""
	labels = {row.get("option_label"): row for row in ordered}
	return [
		(labels.get(direction), labels.get(length))
		for direction, length in FEED_PAIRS
		if labels.get(direction) or labels.get(length)
	]


def _length_code(number, row):
	"""The length row's code for a number of feet (``10`` matches ``10`` or ``10.0``)."""
	value = float(number)
	return next((code for code in _codes(row) if _as_number(code) == value), None)


def choices_for_rows(rows, choices):
	"""``{step: code}`` for the stored ``choices``: ``{option type: value or [values, best first]}``,
	each value a code, value or label. A choice no option matches is left to the part number."""
	known = {}
	for row in builder_steps(rows):
		if _free_kind(row) or row.get("option_type") == "Feed Direction":
			continue
		values = (choices or {}).get(row.get("option_type"))
		for value in values if isinstance(values, (list, tuple)) else [values]:
			code = option_code(row, value)
			if code:
				known[row["option_step"]] = code
				break
	return known


def selections(part_number, template, rows, *, choices=None, prefixes=(), group=False):
	"""``{"steps", "sources", "warnings"}`` for one line.

	``choices``: the build's stored choices (``build_choices``).
	``prefixes``: other series the part number may start with (a build's ``sku_series_code``).
	``group``: a group's part number; its length and feeds are per run and left blank.
	"""
	steps, sources, warnings = {}, {}, []
	series = [code for row in rows or [] if _step_number(row) == 0 for code in _codes(row)]
	tokens = _strip_series(part_number, (template, *prefixes, *series))
	ordered = builder_steps(rows)
	feed_rows = {id(row) for side in _feed_sides(ordered) for row in side if row}
	regular = [row for row in ordered if not _free_kind(row) and id(row) not in feed_rows]
	known = choices_for_rows(rows, choices)
	used = set()
	unresolved = []

	def set_step(row, code, source):
		steps[str(row["option_step"])] = code
		sources[str(row["option_step"])] = source

	def take(test):
		"""The first unused token that passes ``test``: ``(index, value)``."""
		for index, token in enumerate(tokens):
			if index in used:
				continue
			found = test(token)
			if found is not None:
				used.add(index)
				return index, found
		return None, None

	# 1. The build's choices, each reserving its own token.
	for row in regular:
		code = known.get(row["option_step"])
		if code is None:
			continue
		take(lambda token, code=code: code if token.lower() == code.lower() else None)
		set_step(row, code, BUILD)

	# 2. The other steps, from the part number, else the step's only or default code.
	for row in regular:
		if row["option_step"] in known:
			continue
		codes = _codes(row)
		_index, found = take(lambda token, codes=codes: _match(token, codes))
		if found:
			set_step(row, found, PART_NUMBER)
			continue
		fallback = _default_code(row)
		if fallback:
			set_step(row, fallback, DEFAULT)
		elif row.get("is_required") not in (0, "0", False):
			unresolved.append(row)
			warnings.append(f"{_label(row)}: the part number {part_number} has no code this sheet offers")

	# 3. A part number code that disagrees with the build's choice (the build wins).
	for row in regular:
		code = known.get(row["option_step"])
		if code is None:
			continue
		others = [other for other in _codes(row) if other.lower() != code.lower()]
		_index, found = take(lambda token, others=others: _match(token, others))
		if found:
			warnings.append(
				f"{_label(row)}: the part number {part_number} says {found}, the build says {code}; the sheet shows {code}"
			)

	# Lookup codes (rows 90 and up) and the part number's endings are not steps.
	lookup_codes = {
		code.lower() for row in rows or [] for code in _codes(row) if _step_number(row) >= LOOKUP_STEP
	}
	jointed = False
	for index, token in enumerate(tokens):
		if index in used:
			continue
		if _SUFFIX.fullmatch(token) or (token.upper() == "J" and index == len(tokens) - 1):
			used.add(index)
			jointed = jointed or token.upper().startswith("J")
	all_codes = {code.lower() for row in ordered for code in _codes(row)}

	# 4. The free value: a length or an LED sheet's coverage.
	length_index = -1
	for row in ordered:
		kind = _free_kind(row)
		if not kind or group:
			continue
		if kind == "coverage":
			index, found = take(lambda token: token.upper() if _COVERAGE.fullmatch(token) else None)
		else:
			index, found = take(
				lambda token: token if _NUMBER.fullmatch(token) and token.lower() not in all_codes else None
			)
			if found is None:
				# "xx": the length was not given when the part number was made.
				index, found = take(lambda token: "" if token.lower() == "xx" else None)
		if index is not None:
			length_index = max(length_index, index)
		if found:
			set_step(row, found, PART_NUMBER)
		elif row.get("is_required") not in (0, "0", False):
			unresolved.append(row)
			warnings.append(f"{_label(row)}: no {kind} in the part number {part_number}")

	# 5. The feeds: the last tokens after the length, end feed last.
	sides = [] if group or jointed else _feed_sides(ordered)
	if sides:
		candidates = [
			index
			for index, token in enumerate(tokens)
			if index not in used and index > length_index and token.lower() not in lookup_codes
		]
		assigned = {}
		if len(sides) == 1:
			assigned[0] = candidates[-1] if candidates else None
		else:
			assigned[len(sides) - 1] = candidates[-1] if candidates else None
			assigned[len(sides) - 2] = candidates[-2] if len(candidates) > 1 else None
		for position, (direction_row, length_row) in enumerate(sides):
			index = assigned.get(position)
			name = _label(direction_row or length_row)
			if index is None:
				if (direction_row or length_row).get("is_required") not in (0, "0", False) and not (
					direction_row and _default_code(direction_row)
				):
					unresolved.append(direction_row or length_row)
					warnings.append(f"{name}: no feed in the part number {part_number}")
				continue
			used.add(index)
			token = tokens[index]
			match = _FEED.fullmatch(token)
			letters, number = (match.group(1), match.group(2)) if match else ("", None)
			direction = None
			if letters:
				direction = _match(letters, _codes(direction_row)) if direction_row else None
				valid = direction is not None
			else:
				# A bare number of feet: the direction is the step's only (or default) option.
				direction = _default_code(direction_row) if direction_row else None
				valid = bool(number) and (direction is not None or direction_row is None)
			if not match or not valid:
				warnings.append(f"{name}: the part number's {token} is not a feed this sheet offers")
				continue
			if direction_row and direction:
				set_step(direction_row, direction, PART_NUMBER)
			if not length_row:
				continue
			if number and float(number) > 0:
				code = _length_code(number, length_row)
				if code:
					set_step(length_row, code, PART_NUMBER)
				else:
					warnings.append(
						f"{_label(length_row)}: the part number's {number} ft is not an option on the sheet"
					)
			elif _has_blank(length_row):
				set_step(length_row, "", PART_NUMBER)

	# Tokens no step took (a tape's width, a variant code) only matter when a step is unresolved.
	unused = [
		token for index, token in enumerate(tokens) if index not in used and token.lower() not in lookup_codes
	]
	if unused and unresolved:
		warnings.append(
			f"Part number {part_number}: {', '.join(unused)} did not match a step on the spec sheet"
		)
	order = sorted(steps, key=int)
	return {
		"steps": {step: steps[step] for step in order},
		"sources": {step: sources[step] for step in order},
		"warnings": warnings,
	}


def _step_number(row):
	try:
		return int(row.get("option_step"))
	except (TypeError, ValueError):
		return -1


def steps_from_part_number(part_number, template, rows):
	"""``(steps, warnings)`` read from the part number alone: ``{"1": "20", "7": "216.0", ...}``."""
	result = selections(part_number, template, rows)
	return result["steps"], result["warnings"]


def configurator_rows(template_doctype, template):
	return frappe.get_all(
		CONFIGURATOR_CHILD,
		filters={"parent": template, "parenttype": template_doctype, "parentfield": CONFIGURATOR_FIELD},
		fields=[
			"option_step",
			"option_type",
			"option_label",
			"is_required",
			"depends_on_step",
			"allowed_values_json",
		],
		order_by="option_step asc",
	)


def template_brand(template_doctype, template):
	rows = frappe.get_all(
		"ilL-Child-Webflow-Brand-Target",
		filters={"parent": template, "parenttype": template_doctype, "enabled": 1},
		pluck="brand",
	)
	return rows[0] if rows else None


def _mm_to_inches(mm):
	try:
		value = float(mm or 0)
	except (TypeError, ValueError):
		return None
	return f"{value / 25.4:.1f}″" if value > 0 else None


def _watts(value):
	try:
		value = float(value or 0)
	except (TypeError, ValueError):
		return None
	return f"{value:g}W total" if value > 0 else None


def fed_lines(schedule, line):
	"""The fixture types a power supply line feeds (one, or several joined)."""
	targets = [
		part.strip() for part in str(line.get("power_supply_for_line") or "").split(",") if part.strip()
	]
	if not targets:
		return ""
	ids = {}
	for row in schedule.get("lines") or []:
		for key in (row.get("line_key"), row.get("name"), row.get("line_id")):
			if key:
				ids[str(key)] = row.get("line_id") or ""
	return ", ".join(dict.fromkeys(ids.get(target) or target for target in targets))


def line_summary(schedule, line, build_doctype=None, build=None, stock_variant=None):
	"""One line for the sheet: qty, built length, runs, watts and the supplies that power it.

	A Pre-Assembled fixture (``stock_variant``, its Stock Variant row) has no build: its stock
	length, its watts per fixture and its max run.
	"""
	from illumenate_lighting.illumenate_lighting.portal.packets import _part_number

	parts = []
	if line.get("qty"):
		parts.append(f"Qty {int(line.qty)}")
	if stock_variant:
		from illumenate_lighting.illumenate_lighting import template_preassembled

		inches = template_preassembled._number(stock_variant.get("nominal_length_in"))
		if inches:
			parts.append(f"Length {template_preassembled.length_label(inches)}")
		watts = template_preassembled._number(stock_variant.get("fixture_watts"))
		if watts:
			parts.append(f"{watts:g}W each")
		run = template_preassembled._run_text([stock_variant])
		if run != template_preassembled.NOT_REACHED:
			parts.append(f"Max run {run}")
	length_field, runs_field, watts_field = _SUMMARY_FIELDS.get(build_doctype, (None, None, None))
	length = (build or {}).get(length_field) if length_field else None
	length = _mm_to_inches(length or line.get("manufacturable_length_mm"))
	if length:
		parts.append(f"Built length {length}")
	runs = (build or {}).get(runs_field) if runs_field else None
	if runs and int(runs) > 1:
		parts.append(f"{int(runs)} runs")
	watts = _watts((build or {}).get(watts_field)) if watts_field else None
	if watts:
		parts.append(watts)
	keys = {str(key) for key in (line.get("line_key"), line.get("name"), line.get("line_id")) if key}
	supplies = []
	for row in schedule.get("lines") or []:
		feeds = {
			part.strip() for part in str(row.get("power_supply_for_line") or "").split(",") if part.strip()
		}
		if feeds & keys:
			number = _part_number(row) or row.get("accessory_item")
			if number:
				supplies.append(f"{number} ({row.line_id})" if row.get("line_id") else number)
	if supplies:
		parts.append("Power: " + ", ".join(dict.fromkeys(supplies)))
	return " · ".join(parts)


def _build_for(line):
	for field, doctype in _BUILDS:
		if line.get(field):
			return doctype, line.get(field)
	return None, None


def _template_for(line):
	"""What is behind an ilLumenate line, or None: ``{template_doctype, template, build_doctype,
	build_name, source}``. ``source`` is a power supply's or controller's document source."""
	from illumenate_lighting.illumenate_lighting.api import spec_submittal
	from illumenate_lighting.illumenate_lighting.portal.packets import _template_spec_sheet

	if line.get("manufacturer_type") == "ACCESSORY":
		stock_fixture = _stock_fixture_context(line)
		if stock_fixture is not False:
			return stock_fixture
		for doctype, resolver in (
			("ilL-Driver-Template", spec_submittal._driver_document_source),
			("ilL-Controller-Template", spec_submittal._controller_document_source),
		):
			try:
				source = resolver(line)
			except ValueError:
				source = None
			if source and source.get("template") and not source.get("resolution_error"):
				return {
					"template_doctype": doctype,
					"template": source["template"],
					"build_doctype": None,
					"build_name": None,
					"source": source,
				}
		return None
	build_doctype, build_name = _build_for(line)
	if not build_doctype:
		return None
	template_doctype, template, _sheet = _template_spec_sheet({"doctype": build_doctype, "name": build_name})
	if not (template_doctype and template):
		return None
	return {
		"template_doctype": template_doctype,
		"template": template,
		"build_doctype": build_doctype,
		"build_name": build_name,
		"source": None,
	}


def _stock_fixture_context(line):
	"""A Pre-Assembled fixture line's context (its fixture template, no build, its stored
	configuration and Stock Variant row as ``source``), None while it is not configured, and False
	for any other line."""
	from illumenate_lighting.illumenate_lighting.portal.stock_fixture_lines import (
		is_stock_fixture_line,
		stock_fixture_configuration,
	)

	if not is_stock_fixture_line(line):
		return False
	stored = stock_fixture_configuration(line)
	if not stored:
		return None
	variant = (
		frappe.db.get_value(
			"ilL-Child-Fixture-Stock-Variant",
			stored.get("variant_name"),
			list(_STOCK_VARIANT_FIELDS),
			as_dict=True,
		)
		if stored.get("variant_name")
		else None
	) or {}
	if variant and (
		variant.get("parent") != line.fixture_template or variant.get("item") != line.accessory_item
	):
		# The row was reused for another SKU: only the stored selections are trusted.
		variant = {}
	return {
		"template_doctype": "ilL-Fixture-Template",
		"template": line.fixture_template,
		"build_doctype": None,
		"build_name": None,
		"source": {**stored, "variant": variant},
	}


def _build_fields(build_doctype):
	"""The build's fields the resolver and the line summary read."""
	fields = {
		*_SKU_FIELDS.get(build_doctype, {}).values(),
		*_VALUE_FIELDS.get(build_doctype, {}).values(),
		*(field for field in _SUMMARY_FIELDS.get(build_doctype, ()) if field),
	}
	if build_doctype in _HASHED_BUILDS:
		fields.add("config_hash")
	if build_doctype in _SKU_FIELDS:
		fields.add("sku_series_code")
	return sorted(fields)


def _stored(raw):
	try:
		data = json.loads(raw) if isinstance(raw, str) else raw
	except (TypeError, ValueError):
		return {}
	return data if isinstance(data, dict) else {}


def build_choices(context, line, build=None):
	"""The line's stored choices, ``{option type: [code, value or label, ...]}`` (best first).

	- a configured fixture, tape, neon or LED sheet: its ``sku_*`` codes, then its option names;
	- a kit: ``variant_selections.selections`` (attribute names: ``White``, ``Mounting Clip``);
	- a power supply: its document source's ``selections`` (``{"wattage": "60", ...}``);
	- a controller: its stored selections, else its template variant's fields.
	"""
	from illumenate_lighting.illumenate_lighting.api import spec_submittal

	choices = {}

	def add(option_type, value):
		if value not in (None, "") and not isinstance(value, (dict, list)):
			choices.setdefault(option_type, []).append(value)

	build_doctype = context.get("build_doctype")
	for option_type, field in _SKU_FIELDS.get(build_doctype, {}).items():
		add(option_type, (build or {}).get(field))
	for option_type, field in _VALUE_FIELDS.get(build_doctype, {}).items():
		add(option_type, (build or {}).get(field))
	if build_doctype == "ilL-Extrusion-Kit-Template":
		kit = spec_submittal.kit_configuration(line) or {}
		for key, option_type in _KIT_SELECTIONS.items():
			add(option_type, (kit.get("selections") or {}).get(key))
	source = context.get("source") or {}
	if context.get("template_doctype") == "ilL-Driver-Template":
		for key, option_type in _DRIVER_SELECTIONS.items():
			add(option_type, (source.get("selections") or {}).get(key))
	elif source.get("product_category") == _STOCK_FIXTURE:
		# The variant row first: the stored selections hold only the steps the dealer was asked.
		variant = source.get("variant") or {}
		stored = source.get("selections") or {}
		for key, option_type in _STOCK_FIXTURE_SELECTIONS.items():
			add(option_type, variant.get(key))
			add(option_type, stored.get(key))
		if not variant.get("length_code"):
			add("Length", source.get("length_code"))
	elif context.get("template_doctype") == "ilL-Controller-Template":
		stored = _stored(line.get("variant_selections")).get("selections") or {}
		if not stored and source.get("variant_name"):
			stored = (
				frappe.db.get_value(
					"ilL-Child-Controller-Template-Variant",
					source["variant_name"],
					list(_CONTROLLER_SELECTIONS),
					as_dict=True,
				)
				or {}
			)
		for key, option_type in _CONTROLLER_SELECTIONS.items():
			add(option_type, stored.get(key))
	return choices


def project_text(schedule, line):
	project = {}
	if schedule.get("ill_project"):
		project = (
			frappe.db.get_value(
				"ilL-Project", schedule.ill_project, ["project_name", "location"], as_dict=True
			)
			or {}
		)
	fixture_type = line.get("line_id") or ""
	if line.get("power_supply_for_line"):
		fixture_type = fed_lines(schedule, line) or fixture_type
	return {
		"project_name": project.get("project_name") or schedule.get("schedule_name") or "",
		"fixture_type": fixture_type,
		"project_location": (line.get("location") or "").strip() or project.get("location") or "",
	}


def resolve(schedule, line):
	"""Everything the fill needs for one line, or None when the line has no ilLumenate template
	(other makers, approved literature) or its template is a 206 Lighting one.

	``sheet_url`` is None when the template has no spec sheet. ``sources`` says where each step
	came from: ``build``, ``part_number`` or ``default``.
	"""
	from illumenate_lighting.illumenate_lighting.portal.packets import _part_number
	from illumenate_lighting.illumenate_lighting.vendor_spec import uses_vendor_spec

	if line.get("manufacturer_type") not in ("ILLUMENATE", "ACCESSORY"):
		return None
	context = _template_for(line)
	if not context:
		return None
	template_doctype, template = context["template_doctype"], context["template"]
	build_doctype, build_name = context["build_doctype"], context["build_name"]
	if template_brand(template_doctype, template) in OUT_OF_SCOPE_BRANDS:
		return None
	sheet = frappe.db.get_value(template_doctype, template, "spec_sheet") or None
	part_number = _part_number(line) or ""
	source = context.get("source") or {}
	rows = configurator_rows(template_doctype, template)
	fields = _build_fields(build_doctype) if build_doctype else []
	build = (frappe.db.get_value(build_doctype, build_name, fields, as_dict=True) or {}) if fields else {}
	if not builder_steps(rows):
		found = {
			"steps": {},
			"sources": {},
			"warnings": [f"{template} has no Part Number Builder steps; save the template to rebuild them"],
		}
	else:
		# A Pre-Assembled part number is <SKU Series Code>-<Variant Code> (LIN-...): the variant code is
		# not step codes, and every step comes from the variant row, so it is not read.
		stock_fixture = source.get("product_category") == _STOCK_FIXTURE
		found = selections(
			"" if stock_fixture else part_number,
			template,
			rows,
			choices=build_choices(context, line, build),
			prefixes=[build["sku_series_code"]] if build.get("sku_series_code") else [],
			group=build_doctype == "ilL-Configured-Group",
		)
	text = project_text(schedule, line)
	text["line_summary"] = line_summary(
		schedule,
		line,
		build_doctype,
		build,
		stock_variant=(source.get("variant") or None)
		if source.get("product_category") == _STOCK_FIXTURE
		else None,
	)
	# Printed only once the generator adds these fields (asked for; decision D8).
	text["configured_part_number"] = part_number
	text["quantity"] = str(int(line.qty)) if line.get("qty") else ""
	return {
		"template_doctype": template_doctype,
		"template": template,
		"build": {"doctype": build_doctype, "name": build_name} if build_doctype else None,
		"config_hash": build.get("config_hash"),
		"sheet_url": sheet,
		# An outside brand's own PDF: used as it is, never filled.
		"vendor": uses_vendor_spec(template_doctype, template),
		"part_number": part_number,
		"steps": found["steps"],
		"sources": found["sources"],
		"text": text,
		"warnings": found["warnings"],
	}


def stale_steps(rows, sheet):
	"""Where the sheet's builder no longer matches the template's steps (``inspect`` output):
	``{step: {"missing": [codes the sheet lacks], "extra": [codes the template dropped]}}``.
	A step the sheet lacks entirely is ``{"missing": ["(step)"]}``. Regenerate such a sheet."""
	from illumenate_lighting.illumenate_lighting.api.spec_sheet_fill import BLANK_OPTIONS

	stale = {}
	offered = sheet.get("steps") or {}
	boxes = set(sheet.get("display_steps") or [])
	for row in builder_steps(rows):
		step = str(row["option_step"])
		if _free_kind(row):
			if step not in offered and step not in boxes:
				stale[step] = {"missing": ["(step)"], "extra": []}
			continue
		if step not in offered:
			stale[step] = {"missing": ["(step)"], "extra": []}
			continue
		options = [str(option).strip() for option in offered[step]]
		lowered = {option.lower() for option in options}
		codes = _codes(row)
		missing = [code for code in codes if code.lower() not in lowered]
		if _has_blank(row) and not lowered & set(BLANK_OPTIONS):
			missing.append("(blank)")
		wanted = {code.lower() for code in codes}
		extra = [
			option
			for option in options
			if option.lower() not in wanted and not (_has_blank(row) and option.lower() in BLANK_OPTIONS)
		]
		if missing or extra:
			stale[step] = {"missing": missing, "extra": extra}
	return stale


def _sheet_report(template_doctype, template, rows=None):
	"""One template's generated sheet: what a packet would get from it, and why not."""
	from illumenate_lighting.illumenate_lighting.api import spec_sheet_fill
	from illumenate_lighting.illumenate_lighting.api.spec_submittal import _get_file_doc_by_url
	from illumenate_lighting.illumenate_lighting.vendor_spec import uses_vendor_spec

	rows = configurator_rows(template_doctype, template) if rows is None else rows
	entry = {
		"template_doctype": template_doctype,
		"template": template,
		"steps": len(builder_steps(rows)),
		"spec_sheet": frappe.db.get_value(template_doctype, template, "spec_sheet"),
		"has_form": False,
		"step_fields": 0,
		"highlight_style": "none",
		"sheet_version": None,
		"stale_steps": {},
		"reasons": [],
		"vendor": uses_vendor_spec(template_doctype, template),
	}
	if entry["vendor"]:
		entry["reasons"].append(
			"vendor spec sheet, included as it is" if entry["spec_sheet"] else VENDOR_SHEET_MISSING
		)
		entry.update(ready=bool(entry["spec_sheet"]), stale=False)
		return entry
	if not entry["steps"]:
		entry["reasons"].append("no Part Number Builder steps; save the template to rebuild them")
	if not entry["spec_sheet"]:
		entry["reasons"].append("no spec sheet; run Generate Spec on the template")
	else:
		try:
			file = _get_file_doc_by_url(entry["spec_sheet"])
			if not file:
				raise ValueError("the spec sheet file is missing")
			sheet = spec_sheet_fill.inspect(file.get_content())
			entry.update(
				has_form=sheet["has_form"],
				step_fields=len(sheet["steps"]),
				highlight_style=sheet["highlight_style"],
				sheet_version=sheet.get("sheet_version"),
			)
			if not (sheet["has_form"] and sheet["steps"]):
				entry["reasons"].append(
					"the spec sheet has no form fields (not made by the generator); run Generate Spec"
				)
			elif entry["steps"]:
				entry["stale_steps"] = stale_steps(rows, sheet)
		except Exception as error:
			entry["error"] = str(error)
			entry["reasons"].append(f"the spec sheet could not be read: {error}")
	entry["ready"] = bool(
		entry["steps"] and entry["has_form"] and entry["step_fields"] and "error" not in entry
	)
	entry["stale"] = bool(entry["stale_steps"]) or entry["highlight_style"] == "rows"
	return entry


def _require_sheet_reader():
	"""System Managers and the Spec Submittal Readiness page's readers (catalog, engineering,
	design review)."""
	from illumenate_lighting.illumenate_lighting.portal import staff

	if "System Manager" in frappe.get_roles():
		return
	if not any(staff.allowed(capability) for capability in READINESS_CAPABILITIES):
		frappe.throw("Catalog, engineering or design review access is required", frappe.PermissionError)


@frappe.whitelist()
def readiness(template_doctype=None, limit=500):
	"""Read only (System Manager, catalog, engineering, design review): which active ilLumenate
	templates a packet can fill.

	For each template: its Part Number Builder step count, whether its spec sheet has form
	fields and step radios, its highlight style (``steps`` = current tags, ``rows`` = an older
	sheet), its sheet version, the steps where the sheet no longer matches the template
	(``stale_steps``) and the ``reasons`` it is not ready. ``ready`` is true when a packet would
	fill the generated sheet; ``stale`` when the sheet should be regenerated
	(``regenerate_stale``). Active, Active + Live and Internal Only templates are listed.
	"""
	from illumenate_lighting.illumenate_lighting.web_listing_schema import ACTIVE_STATUSES, TEMPLATE_DOCTYPES

	_require_sheet_reader()
	doctypes = [template_doctype] if template_doctype else list(TEMPLATE_DOCTYPES)
	report = []
	for doctype in doctypes:
		names = frappe.get_all(
			doctype,
			filters={"product_status": ["in", list(ACTIVE_STATUSES)]},
			pluck="name",
			limit=int(limit),
		)
		for name in names:
			if template_brand(doctype, name) in OUT_OF_SCOPE_BRANDS:
				continue
			report.append(_sheet_report(doctype, name))
	return {
		"ready": sum(1 for entry in report if entry["ready"]),
		"stale": sum(1 for entry in report if entry["stale"]),
		"total": len(report),
		"templates": report,
	}


@frappe.whitelist()
def regenerate_stale(apply=False, include_without_form=False):
	"""Regenerate the spec sheets ``readiness`` reports as stale (System Manager).

	Dry run by default. ``include_without_form`` also regenerates sheets the generator did not
	make (no form fields), which replaces them with generated ones. The generation is the bulk
	Generate Spec job (``spec_sheet_job.regenerate_spec_sheets``), one template at a time.
	"""
	from illumenate_lighting.illumenate_lighting import spec_sheet_job
	from illumenate_lighting.illumenate_lighting.web_listing_schema import ACTIVE_STATUSES

	frappe.only_for("System Manager")
	apply = frappe.parse_json(apply) if isinstance(apply, str) else bool(apply)
	include_without_form = (
		frappe.parse_json(include_without_form)
		if isinstance(include_without_form, str)
		else bool(include_without_form)
	)
	chosen = [
		entry
		for entry in readiness()["templates"]
		if entry["stale"]
		or (
			include_without_form
			and entry["spec_sheet"]
			and not entry["has_form"]
			and not entry["vendor"]
			and "error" not in entry
		)
	]
	if not chosen:
		return {"applied": False, "to_generate": 0, "skipped": [], "templates": []}
	return spec_sheet_job.regenerate_spec_sheets(
		apply=apply,
		statuses=list(ACTIVE_STATUSES),
		templates=sorted({entry["template"] for entry in chosen}),
		doctypes=sorted({entry["template_doctype"] for entry in chosen}),
	)


@frappe.whitelist()
def preflight(schedule_name):
	"""Before a packet (staff): which lines will get a filled generated spec sheet, and why the
	others will not. Read only; nothing is filled or saved.

	Each line: ``tier`` 1 (filled generated sheet), 2 (a vendor's PDF, as it is), 3 (older submittal) or None (not an
	ilLumenate template line: other makers, approved literature, 206 Lighting), ``reasons``,
	the resolved ``steps`` and their ``sources``, and the chosen codes the sheet lacks
	(``off_sheet``). A sheet that fails while filling (tier 2) can only be found by a packet.
	"""
	from illumenate_lighting.illumenate_lighting.api import exports, spec_sheet_fill
	from illumenate_lighting.illumenate_lighting.api.spec_submittal import _get_file_doc_by_url
	from illumenate_lighting.illumenate_lighting.portal import staff
	from illumenate_lighting.illumenate_lighting.portal.packets import generated_enabled

	if "System Manager" not in frappe.get_roles() and not any(
		staff.allowed(capability) for capability in PREFLIGHT_CAPABILITIES
	):
		frappe.throw("Spec sheet pre-flight is for staff", frappe.PermissionError)
	allowed, error = exports._check_schedule_access(schedule_name)
	if not allowed:
		frappe.throw(error or "Access denied", frappe.PermissionError)
	schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", schedule_name)
	sheets = {}
	lines = []
	for line in schedule.lines:
		entry = {
			"line_id": line.line_id or f"Row {line.idx}",
			"manufacturer_type": line.manufacturer_type,
			"tier": None,
			"reasons": [],
		}
		lines.append(entry)
		try:
			resolved = resolve(schedule, line)
		except Exception as error:
			entry.update(tier=3, reasons=[f"its selections could not be read: {error}"])
			continue
		if not resolved:
			continue
		entry.update(
			template=resolved["template"],
			part_number=resolved["part_number"],
			steps=resolved["steps"],
			sources=resolved.get("sources") or {},
			reasons=list(resolved["warnings"]),
		)
		url = resolved["sheet_url"]
		if resolved.get("vendor"):
			entry["tier"] = 2 if url else 3
			entry["reasons"] = ["vendor spec sheet, included as it is" if url else VENDOR_SHEET_MISSING]
			continue
		if not url:
			entry["tier"] = 3
			entry["reasons"].insert(0, "the template has no spec sheet; run Generate Spec")
			continue
		if url not in sheets:
			try:
				file = _get_file_doc_by_url(url)
				if not file:
					raise ValueError("the spec sheet file is missing")
				sheets[url] = spec_sheet_fill.inspect(file.get_content())
			except Exception as error:
				sheets[url] = {"error": str(error)}
		sheet = sheets[url]
		if sheet.get("error"):
			entry["tier"] = 3
			entry["reasons"].insert(0, f"the spec sheet could not be read: {sheet['error']}")
			continue
		if not (sheet["has_form"] and sheet["steps"]):
			entry["tier"] = 3
			entry["reasons"].insert(0, "the spec sheet has no form fields; run Generate Spec")
			continue
		entry["tier"] = 1
		offered = sheet["steps"]
		off_sheet = {}
		for step, code in resolved["steps"].items():
			if step in offered:
				if spec_sheet_fill.option_index(offered[step], code) is None and offered[step]:
					off_sheet[step] = code
			elif code and step not in (sheet.get("display_steps") or []):
				off_sheet[step] = code
		if off_sheet:
			entry["off_sheet"] = off_sheet
			entry["reasons"].append(
				"codes not on the spec sheet: "
				+ ", ".join(f"step {step} {code or '(blank)'}" for step, code in off_sheet.items())
				+ "; regenerate the template's spec sheet"
			)
		if sheet.get("highlight_style") == "rows":
			entry["reasons"].append("the spec sheet predates highlight tags; regenerate it to highlight")
	counts = {}
	for entry in lines:
		if entry["tier"]:
			counts[entry["tier"]] = counts.get(entry["tier"], 0) + 1
	covered = sum(counts.values())
	return {
		"schedule": schedule_name,
		"generated_enabled": generated_enabled(),
		"filled": counts.get(1, 0),
		"covered": covered,
		"summary": f"{counts.get(1, 0)} of {covered} ilLumenate lines will use a filled generated spec sheet",
		"lines": lines,
	}
