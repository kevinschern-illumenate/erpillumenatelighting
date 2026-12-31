# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The AutoCAD toolkit's ILCHECK rules on the server, for packages that never ran them (WP 1.9).

A package from AutoCAD was checked by the AutoLISP ``il-check`` (``tools/cad_toolkit/lisp/il-model.lsp``)
and ``il-check-controls`` (``il-controls.lsp``) before it was written. Packages made from a DXF upload
(and soon from Bluebeam PDFs) skip those checks, so the import runs the rules that decide whether the
quote is right here, from the ``ilq/2`` package (as ``ilq_schema.with_defaults`` returns it) and the
``cad-catalog/1`` document (``cad_catalog.cad_catalog(user)`` / ``cad_catalog.build_payload``). Codes,
refs, severities and texts are the LISP's; ``tests/portal_unit/test_drawing_checks.py`` runs both on
the cases in ``tools/system_designer/fixtures/cad/check-cases.json`` and compares them.

Pure: no Frappe import, so CI and the toolkit's tests import it directly.

Rules ported (code, severity):

- ``CATALOG_MISSING`` (error, ref ``drawing``): no catalog was given; every catalog rule is skipped,
  as in the LISP.
- ``RUN_MISSING_TYPE`` (error, ref the run id, else its handle): the run's ``fixture_type`` is absent
  or empty. The ``ilq/2`` schema requires a non-empty one, so only an unvalidated package (an
  ingester's draft) can have it.
- ``RUN_NO_ROOM`` (warning): the run has no ``room`` (null or absent; ILROOM in AutoCAD). Reported
  whether or not the drawing has rooms, as the LISP does.
- ``RUN_NO_STYLE`` (error): the run has no style. In the LISP model a run's style is an id into the
  drawing's styles, and the rule fires when that id finds none; a package carries the style inline,
  and ``il-package`` writes such a run's style as an object with no family and no template, so here
  a style that is absent, not an object, or names neither family nor template is none
  (:func:`has_style`). The schema requires ``style.family`` and ``style.template``, so like
  ``RUN_NO_TAPE`` only an unvalidated package can have it. Reported with or without a catalog, and
  every style rule below is skipped for the run. A style whose template the catalog lacks is
  ``TEMPLATE_DISCONTINUED``, not this.
- ``CUT_SNAP`` (info) and ``TAPE_RUN_TOO_LONG`` (warning), the run hints (``il-add-hint-issues``):
  ``il-run-hint`` sums the lit pieces' lengths (each rounded to 4 decimals; the total rounded to 4) and
  their cut-snapped lengths (``il-cut-snap``, rounded to 2) for the run's tape or custom variant; a run
  with neither builds as drawn. ``CUT_SNAP`` when the two differ by more than 0.05 in;
  ``TAPE_RUN_TOO_LONG`` when the snapped length is over the variant's max run (``il-max-run-ft``: its
  ``max_run_override_ft``, else the smaller of 85 W / ``w_per_ft`` and ``max_run_vd_ft``) so the build
  splits (``il-run-split``'s ``runs_count`` over 1), and the run is end fed (``feed.method`` ``end``,
  the default). Checked for a custom style (with or without a catalog) and for a catalog style whose
  templates are in the catalog, before the geometry rules, as in the LISP.
- ``RUN_NO_TAPE`` (error): the LISP reports a run whose whole path is jumper span (no lit piece). A
  package carries only the lit pieces (``segments``), and the ``ilq/2`` schema requires at least one,
  so the condition is not derivable from a valid package: the LISP's own writer would emit
  ``segments: []`` and the validator rejects it. The closest equivalent is reported: a run with no
  segments, which only an unvalidated package (an ingester's draft) can have.
- ``CUSTOM_STYLE`` (info): the run's style is ``Custom`` (a style the user defined in CAD, ``style.custom``);
  the import maps it to a preset or adds a custom line for Sales to price. Reported with or without a
  catalog. A custom run has no template, bend radius, profile or tape width, so the four rules below
  are skipped for it; its variant for the PSU load is made from its own numbers (``custom_variant``:
  ``w_per_ft``, ``cut_mm = cut_in * 25.4``, free cut without ``cut_in``), as ``il-custom-variant`` does.
- ``TEMPLATE_DISCONTINUED`` (error): the style's template, or a kit style's tape template, is not in
  the catalog (``il-cat-template``: tape families look in ``templates`` and match the family too,
  ``Linear Fixture`` in ``fixture_templates``, ``Extrusion Kit`` in ``kit_templates``; any other
  family is never found). Like the LISP, the geometry rules below are skipped for such a run.
- ``BEND_RADIUS`` (error): the run's smallest arc radius (the smallest ``min_arc_radius_in`` of its
  segments) is under the drawn variant's ``min_bend_radius_in``. The variant is ``il-cat-variant``'s:
  scored on ``environment_rating``, ``cct`` and ``output_level`` against the (kit tape's) selections,
  first best wins, the template's ``default_variant`` only when every variant conflicts.
- ``PROFILE_NOT_CURVE_CAPABLE`` (error): the run has an arc and the style template's profile (a kit's
  or a linear fixture's ``profile``) is not ``curve_capable: true``.
- ``TAPE_WIDER_THAN_PROFILE`` (error): the variant's ``width_in`` is over the profile's ``width_in``. A
  kit style's profile is its chosen finish's (``kit.finishes[].profile``), else the kit's default.
- ``KIT_OPTION_GONE`` (error): a kit style's chosen finish, lens or mounting is not among its template's
  ``kit`` choices (``il-kit-gone``; a value not chosen, or a catalog without ``kit``, is not checked).
- ``KIT_TAPE_NOT_LISTED`` (warning): the kit lists compatible tapes (``tapes_verified``) and the style's
  tape template is not one of them; ``KIT_TAPE_UNVERIFIED`` (info): the kit lists none (``il-kit-tape-status``).
- ``RUN_UNDER_MIN_LENGTH`` / ``RUN_OVER_MAX_LENGTH`` (warnings): the run's shortest lit piece is under the
  style template's ``min_length_in``, else its longest is over ``max_length_in`` (``il-length-limit``).
- ``PROFILE_OVER_WATTS`` (warning): the variant's ``w_per_ft`` is over the profile's ``max_w_per_ft``.
- ``PSU_OVERLOAD`` (warning): per PSU with an ``item_code`` that is a catalog driver with ``rated_w``
  (the last driver with that code, as the LISP's ``foreach`` keeps it), the runs it lists load
  ``round((snapped_in / 12) * w_per_ft, 2)`` W each, where ``snapped_in`` sums each segment's cut-snapped
  length (``il-cut-snap``: whole ``cut_mm`` increments, at least one, unless the variant is
  ``free_cut``), times the run's stacked ``copies``; runs without a tape or custom variant or ``w_per_ft`` add
  nothing. Over when the total (summed
  in the LISP's order) is over ``rated_w * usable_load_factor`` (factor 1.0 when absent).
- ``CONTROL_UNKNOWN`` (error): a control's ``item_code`` is not in the catalog's ``controllers``.
- ``DMX_UNIVERSE_FULL`` / ``DMX_ADDRESS_OVERLAP`` (errors): the DMX patch preview (``il-dmx-patch``):
  receivers (catalog ``receives_dmx: true``) sorted by id, per universe fixed starts keep theirs and
  ``auto`` ones take the next free block of ``dmx_footprint`` channels (1 when absent); a block ending
  past 512 is full, and two blocks in one universe that share a channel are reported on the smaller id.
- ``PROTOCOL_MISMATCH`` (error): a zone's control (found in the package, and in the catalog) has no
  port with the zone's port name, or the port's ``protocol`` is not the zone method's protocol
  (method ``none`` wants none).

- Wiring (``il-check``, after each run's style rules and after the runs): ``JUMPER_SPAN_AT_END``
  (warning, ref the run): the LISP reports an open run with a jumper span (a polyline segment drawn as
  jumper cable) as its first or last segment. A package carries only the lit pieces, and the LISP's
  ``il-run-pieces`` drops a span at either end, so the written package does not show one; what a
  package can say is reported: a run with no segments (its whole path is span, so it has one at its
  end, read as open: the package does not say closed), and a run whose last segment's ``end_type`` is
  ``JUMPER`` (a jumper after the last piece, joining nothing). The first only an unvalidated package can
  have; the LISP writer never writes the second, and the Bluebeam reader refuses a jumper that joins
  nothing (``BB_BAD_MARKUP``). ``RUN_UNCONNECTED`` (warning, ref the run): a run with an id, no
  ``cabinet``, that no PSU lists and no wire path ends at (nor at the tag of the group listing it,
  ``il-run-fed-p``). The LISP reports it whether or not the drawing has any PSU, and so does an AutoCAD
  package here; a package from another front end (DXF, Bluebeam) is checked only once it has a PSU or a
  wire path (:func:`supplies_drawn`): DXF reads no wiring, and a Bluebeam plan without power markups is
  sized by the System Designer, so the rule would warn on every run. ``WIRE_UNKNOWN_END`` (error, ref
  the wire, after the runs): a wire path's end is not a run, PSU, control or cabinet id. As in the LISP,
  a group's id is not an end here (the schema allows one, and ``il-run-fed-p`` counts it as feeding the
  group), so a wire to a group tag is reported even in a valid package.
- Controls (``il-check-controls``, per control before the DMX rules): ``CONTROL_NO_SIGNAL`` (warning): a
  DMX receiver in the catalog with no ``control_from`` and no wire path from or to it (not reported for a
  ``CONTROL_UNKNOWN`` control, nor without a catalog); ``CONTROL_UNKNOWN_SOURCE`` (error): its
  ``control_from`` names no control in the package. Per zone, after the DMX rules: ``ZONE_EMPTY``
  (warning): no runs; ``RUN_IN_TWO_ZONES`` (error, ref the run): a run a zone lists that an earlier zone
  (or the same one) listed; then ``ZONE_NO_CONTROL`` (warning): no control, and the method sends a
  protocol that needs one (not ``none``, ``0-10V``, ``DALI-2`` or phase dimming); ``ZONE_UNKNOWN_CONTROL``
  (error): its control is not in the package; else ``PROTOCOL_MISMATCH``. Last, per wire path:
  ``DATA_TOO_LONG`` (warning, ref the wire): a ``data`` wire from a control whose catalog entry has
  ``max_data_length_ft`` is longer (``path_length_in / 12``). ``CONTROL_UNKNOWN_SOURCE``,
  ``ZONE_UNKNOWN_CONTROL`` and ``RUN_IN_TWO_ZONES`` are refused by the ``ilq/2`` schema's cross
  references, so only an unvalidated package can have them; they are kept for the LISP's sake.

- Groups (``il-check-groups``, model only, ref the group id): ``GROUP_UNKNOWN_RUN``,
  ``GROUP_RUN_IN_TWO_GROUPS``, ``GROUP_EMPTY`` and ``GROUP_TOO_MANY`` (more than 12 runs, stacked
  copies included) are errors a valid package cannot have, kept for the LISP's sake; ``GROUP_MIXED_STYLE``,
  ``GROUP_FAMILY`` (only Linear Fixture, LED Tape, COB Tape and LED Neon), ``GROUP_MIXED_TYPE`` and
  ``GROUP_MIXED_ROOM`` are errors; ``GROUP_MIXED_FEED`` is a warning. ``COPIES_NOT_IN_GROUP`` (error, ref
  the run) is a stacked run no group lists. The drawing import runs :func:`group_issues` itself, so its
  server checks leave these codes out.

Where the package differs from the LISP model:

- Lengths and radii: the LISP rounds each lit piece's length and smallest arc radius to 4 decimals
  (``il-path-length``) before it snaps and compares; the package carries those rounded numbers, and
  values from other front ends are rounded the same way here, so the arithmetic is identical.
- DMX addresses: the LISP writes a control's ``dmx`` only when it has a universe, so a start address
  set without a universe is not in the package; such a control patches as universe 1, ``auto``.
- Ids: a valid package has unique, non-empty run and control ids, so the LISP's ``RUN_MISSING_ID`` /
  ``RUN_DUPLICATE_ID`` paths (issues on a handle or a repeated id) do not arise.

- Fixture types (another manufacturer's fixture drawn as a block, ``fixture_types`` and their placed
  ``fixtures``; model only, no catalog): ``TYPE_MISSING_FIELDS`` (error, ref the type code: no
  manufacturer, or no model number, so the schedule line could not be ordered from),
  ``TYPE_DEALER_DATA`` (error: the portal's dealer-data rules of ``system_design/dealer_data.py``,
  :func:`dealer_data_problems`: watts above 0 and at most 2000, input volts 12, 24, 48, 120, 208, 240
  or 277, 48 V or less is Low Voltage, CC needs its mA), ``TYPE_NO_LOAD_DATA`` (info: no watts or no
  input volts, so the System Designer cannot load it) and ``FIXTURE_NO_ROOM`` (info, ref the fixture
  id: a placed fixture in no room, only when the drawing has rooms). The drawing import plans fixture
  types itself (:data:`FIXTURE_CODES` are row errors there), so its server checks leave them out.

Not ported (drawing housekeeping the import decides itself; ``tools/parity/features.json`` says
which): ``CATALOG_STALE``, ``TOOLKIT_OUTDATED``, ``SCALE_UNVERIFIED``, ``RUN_MISSING_ID``,
``RUN_DUPLICATE_ID``.

Overrides (``package["check"]["overrides"]``): :func:`apply_overrides` drops the issues an override
with the same code and ref covers, and :func:`issue_counts` counts errors and warnings the way the
LISP's ``il-issue-counts`` does (an overridden issue counts as neither, whatever its severity).
"""

import math

# Group rules (``il-check-groups``): model only, so the drawing import runs them itself for each group.
GROUP_CODES = frozenset(
	{
		"GROUP_UNKNOWN_RUN",
		"GROUP_RUN_IN_TWO_GROUPS",
		"GROUP_EMPTY",
		"GROUP_TOO_MANY",
		"GROUP_MIXED_STYLE",
		"GROUP_FAMILY",
		"GROUP_MIXED_TYPE",
		"GROUP_MIXED_ROOM",
		"GROUP_MIXED_FEED",
		"COPIES_NOT_IN_GROUP",
	}
)

# Fixture type rules: model only, so the drawing import runs them itself for each type row.
FIXTURE_CODES = frozenset({"TYPE_MISSING_FIELDS", "TYPE_DEALER_DATA", "TYPE_NO_LOAD_DATA", "FIXTURE_NO_ROOM"})

PORTED_CODES = (
	GROUP_CODES
	| FIXTURE_CODES
	| frozenset(
		{
			"CATALOG_MISSING",
			"RUN_MISSING_TYPE",
			"RUN_NO_ROOM",
			"RUN_NO_TAPE",
			"RUN_NO_STYLE",
			"CUT_SNAP",
			"TAPE_RUN_TOO_LONG",
			"CUSTOM_STYLE",
			"TEMPLATE_DISCONTINUED",
			"BEND_RADIUS",
			"PROFILE_NOT_CURVE_CAPABLE",
			"TAPE_WIDER_THAN_PROFILE",
			"KIT_OPTION_GONE",
			"KIT_TAPE_NOT_LISTED",
			"KIT_TAPE_UNVERIFIED",
			"PROFILE_OVER_WATTS",
			"RUN_UNDER_MIN_LENGTH",
			"RUN_OVER_MAX_LENGTH",
			"PSU_OVERLOAD",
			"CONTROL_UNKNOWN",
			"DMX_UNIVERSE_FULL",
			"DMX_ADDRESS_OVERLAP",
			"PROTOCOL_MISMATCH",
			"JUMPER_SPAN_AT_END",
			"RUN_UNCONNECTED",
			"WIRE_UNKNOWN_END",
			"CONTROL_NO_SIGNAL",
			"CONTROL_UNKNOWN_SOURCE",
			"ZONE_EMPTY",
			"ZONE_NO_CONTROL",
			"ZONE_UNKNOWN_CONTROL",
			"RUN_IN_TWO_ZONES",
			"DATA_TOO_LONG",
		}
	)
)

TAPE_FAMILIES = ("LED Tape", "COB Tape", "LED Neon")
CUSTOM_FAMILY = "Custom"
# The numbers a custom style may carry: key -> (low, high, low allowed), as the ilq/2 schema bounds them
# (*il-custom-numbers*).
CUSTOM_NUMBERS = {
	"w_per_ft": (0, 1000, True),
	"voltage_v": (0, 1000, False),
	"cut_in": (0, 1000, False),
	"max_run_ft": (0, 10000, False),
}
MM_PER_IN = 25.4
MM_PER_FT = 304.8
# The configurator's 85 W per run (*il-max-watts-per-run*) and the drawn-vs-built tolerance
# (*il-length-tolerance*) of the run hints.
MAX_WATTS_PER_RUN = 85.0
LENGTH_TOLERANCE_IN = 0.05
DMX_CHANNELS = 512

# The other-manufacturer fields of a schedule line, shared by ``fixture_types`` and ``other_lines``
# (ilq.ts ``OtherFixtureFields``), in the order the portal shows them.
OTHER_FIXTURE_FIELDS = (
	"manufacturer_name",
	"fixture_model_number",
	"trim_info",
	"housing_model_number",
	"driver_model_number",
	"lamp_info",
	"other_finish",
	"dimming_protocol",
	"input_voltage",
	"watts_each",
	"input_voltage_v",
	"voltage_class",
	"third_party_drive",
	"third_party_ma",
	"third_party_dimming",
	"notes",
)
# The dealer design data rules (``system_design/dealer_data.py``), pure for the checks and the preview.
DEALER_MAX_WATTS = 2000
DEALER_VOLTAGES = (12, 24, 48, 120, 208, 240, 277)
DEALER_LOW_VOLTAGE_MAX = 48
DEALER_VOLTAGE_CLASSES = ("Low Voltage", "Line Voltage")
DEALER_DRIVES = ("CV", "CC", "Integral Driver")
DEALER_MAX_MA = 10000

# Zone method -> the protocol a control port must send (*il-zone-protocols*; "none" wants none).
ZONE_PROTOCOLS = {
	method: method
	for method in (
		"DMX512",
		"CRMX-wireless",
		"0-10V",
		"DALI-2",
		"Lutron-QS",
		"Lutron-EcoSystem",
		"phase-forward",
		"phase-reverse",
	)
}


# --- LISP numerics (il-util.lsp, il-math.lsp) ---------------------------------------------------


def _number(value):
	return isinstance(value, (int, float)) and not isinstance(value, bool)


def _round_even(x):
	"""``il-round-even``: Python's round() to a whole number."""
	low = math.floor(x)
	diff = x - low
	if diff < 0.5:
		return low
	if diff > 0.5:
		return low + 1
	return low if low % 2 == 0 else low + 1


def round_py(x, digits):
	"""``il-round-py``: half to even on the scaled value (within 1e-9), else half up."""
	scale = 10.0**digits
	scaled = x * scale
	low = math.floor(scaled)
	if abs(scaled - low - 0.5) < 1e-9:
		return _round_even(scaled) / scale
	return math.floor(scaled + 0.5) / scale


def _round(x, digits):
	"""``il-round``: half away from zero, for display."""
	scale = 10.0**digits
	if x < 0:
		return -(math.floor(-x * scale + 0.5) / scale)
	return math.floor(x * scale + 0.5) / scale


def num_str(x, digits):
	"""``il-num->str``: at most DIGITS decimals, no trailing zeros; integers as they are."""
	if isinstance(x, int) and not isinstance(x, bool):
		return str(x)
	text = f"{_round(float(x), digits):.{int(digits)}f}"
	if "." in text:
		text = text.rstrip("0").rstrip(".")
	return "0" if text == "-0" else text


def _il_str(value):
	"""``il-str``."""
	if value is None:
		return ""
	if isinstance(value, str):
		return value
	if isinstance(value, int) and not isinstance(value, bool):
		return str(value)
	if isinstance(value, float):
		return num_str(value, 4)
	return str(value)


def _itoa(value):
	return str(int(value)) if _number(value) and float(value).is_integer() else str(value)


def cut_snap_in(length_in, cut_mm, free_cut):
	"""``il-cut-snap``'s ``mfg_in``: the length built in whole cut increments (at least one)."""
	requested = length_in * MM_PER_IN
	if free_cut or not _number(cut_mm) or cut_mm <= 0 or requested <= 0:
		return round_py(length_in, 4)
	increments = max(1, math.floor(float(requested) / cut_mm + 1e-9))
	return round_py((increments * cut_mm) / MM_PER_IN, 4)


def run_watts(length_in, w_per_ft):
	"""``il-run-watts``."""
	return round_py((length_in / 12.0) * w_per_ft, 2)


def max_run_ft(w_per_ft, vd_ft, override_ft):
	"""``il-max-run-ft``: the configurator's effective max run in feet (85 W per run, the voltage-drop
	run, an override first); None means no limit."""
	if _number(override_ft) and override_ft > 0:
		return float(override_ft)
	by_watts = MAX_WATTS_PER_RUN / w_per_ft if _number(w_per_ft) and w_per_ft > 0 else None
	if _number(vd_ft) and vd_ft > 0:
		return min(by_watts, float(vd_ft)) if by_watts is not None else float(vd_ft)
	return by_watts


def run_split(length_in, w_per_ft, vd_ft, override_ft):
	"""``il-run-split``'s ``max_run_ft`` (rounded to 2) and ``runs_count``: how many runs the build
	splits LENGTH_IN into."""
	effective = max_run_ft(w_per_ft, vd_ft, override_ft)
	length_mm = length_in * MM_PER_IN
	max_mm = effective * MM_PER_FT if effective is not None else None
	count = math.ceil(length_mm / max_mm) if max_mm is not None and length_mm > max_mm else 1
	return {"max_run_ft": round_py(effective, 2) if effective is not None else None, "runs_count": count}


# --- Catalog lookups (il-catalog.lsp, il-controls.lsp) ------------------------------------------


def _j(obj, key):
	return obj.get(key) if isinstance(obj, dict) else None


def _items(value):
	return value if isinstance(value, list) else []


def _first(items, key, value):
	for item in _items(items):
		if _j(item, key) == value:
			return item
	return None


def cat_template(catalog, family, code):
	"""``il-cat-template``: the template FAMILY/CODE offers, or None."""
	if family in TAPE_FAMILIES:
		section = "templates"
	elif family == "Linear Fixture":
		section = "fixture_templates"
	elif family == "Extrusion Kit":
		section = "kit_templates"
	else:
		return None
	for item in _items(_j(catalog, section)):
		if _j(item, "code") == code and (section != "templates" or _j(item, "family") == family):
			return item
	return None


def cat_variant(template, selections):
	"""``il-cat-variant``: the variant matching SELECTIONS, the template default otherwise."""
	best, best_score, default = None, -1, None
	for variant in _items(_j(template, "variants")):
		if _j(variant, "id") == _j(template, "default_variant"):
			default = variant
		score = 0
		for key in ("environment_rating", "cct", "output_level"):
			wanted, offered = _j(selections, key), _j(variant, key)
			if wanted is None or offered is None:
				continue
			score = score + 1 if wanted == offered else -100
		if score > best_score:
			best, best_score = variant, score
	return best if best_score >= 0 else default


def style_tape(style):
	"""``il-style-tape``: the style itself, or a kit style's tape."""
	return _j(style, "tape") if _j(style, "family") == "Extrusion Kit" else style


def is_custom(style):
	"""``il-custom-p``: a style the user defined in CAD (no catalog template)."""
	return _j(style, "family") == CUSTOM_FAMILY


def _custom_number(custom, key):
	"""``il-custom-number-ok``: the value when it is a number in the schema's range, else None."""
	value = _j(custom, key)
	low, high, low_ok = CUSTOM_NUMBERS[key]
	if _number(value) and value <= high and (value >= low if low_ok else value > low):
		return value
	return None


def custom_variant(style):
	"""``il-custom-variant``: a custom style's variant from its own W/ft, cut increment and max run."""
	custom = _j(style, "custom")
	cut = _custom_number(custom, "cut_in")
	return {
		"id": f"custom:{_il_str(_j(style, 'template'))}",
		"w_per_ft": _custom_number(custom, "w_per_ft"),
		"cut_mm": cut * MM_PER_IN if cut is not None else None,
		"free_cut": cut is None,
		"max_run_vd_ft": _custom_number(custom, "max_run_ft"),
		# The user's own max run always wins, over the 85 W per run rule too.
		"max_run_override_ft": _custom_number(custom, "max_run_ft"),
		"voltage_v": _custom_number(custom, "voltage_v"),
	}


def custom_label(style):
	"""``il-custom-label``."""
	label = _j(_j(style, "custom"), "label")
	if isinstance(label, str) and label.strip(" \t\r\n") != "":
		return label
	if _j(style, "label"):
		return _j(style, "label")
	return _il_str(_j(style, "template"))


def custom_issue_text(style):
	"""``il-custom-issue-text``."""
	return (
		f"Uses custom style {custom_label(style)} ({_il_str(_j(style, 'template'))}); "
		"the import maps it to a preset, or adds a custom line for Sales to price"
	)


def style_variant(catalog, style):
	"""``il-style-variant``: the tape variant a style draws with (None for linear fixtures); a custom
	style's own (``custom_variant``)."""
	if is_custom(style):
		return custom_variant(style)
	tape = style_tape(style)
	if tape is not None and _j(tape, "family") in TAPE_FAMILIES:
		template = cat_template(catalog, _j(tape, "family"), _j(tape, "template"))
		if template is not None:
			return cat_variant(template, _j(tape, "selections"))
	return None


def kit_entry(template, list_key, value):
	"""``il-kit-entry``: the kit choice of LIST_KEY whose value is VALUE, or None."""
	if value is None:
		return None
	return _first(_j(_j(template, "kit"), list_key), "value", value)


KIT_KEYS = (
	("finish", "finishes", "finish"),
	("lens_appearance", "lenses", "lens"),
	("mounting_method", "mountings", "mounting"),
)


def kit_gone(template, selections):
	"""``il-kit-gone``: the chosen kit options the catalog no longer offers, as ``["finish Silver", ...]``."""
	if not _j(template, "kit"):
		return []
	gone = []
	for key, list_key, label in KIT_KEYS:
		value = _j(selections, key)
		if value is not None and kit_entry(template, list_key, value) is None:
			gone.append(f"{label} {_il_str(value)}")
	return gone


def kit_tape_status(template, tape):
	"""``il-kit-tape-status``: "listed", "not_listed", "unverified", or None (no kit choices)."""
	kit = _j(template, "kit")
	if not kit:
		return None
	if _j(kit, "tapes_verified") is not True:
		return "unverified"
	for row in _items(_j(kit, "tapes")):
		if _j(row, "family") == _j(tape, "family") and _j(row, "template") == _j(tape, "template"):
			return "listed"
	return "not_listed"


def length_limit(template, pieces):
	"""``il-length-limit``: ``(code, text)`` for the shortest piece under the template's minimum, else the
	longest over its maximum, else None."""
	if not pieces:
		return None
	low, high = _j(template, "min_length_in"), _j(template, "max_length_in")
	shortest, longest = min(pieces), max(pieces)
	code = _il_str(_j(template, "code"))
	if low is not None and shortest < low:
		return (
			"RUN_UNDER_MIN_LENGTH",
			f"A piece is {num_str(shortest, 2)} in; {code} is at least {num_str(low, 2)} in",
		)
	if high is not None and longest > high:
		return (
			"RUN_OVER_MAX_LENGTH",
			f"A piece is {num_str(longest, 2)} in; {code} is at most {num_str(high, 2)} in",
		)
	return None


def style_profile(catalog, style):
	"""``il-style-profile``: a kit's chosen finish's profile, else the kit's or the linear template's."""
	template = cat_template(catalog, _j(style, "family"), _j(style, "template"))
	if template is None:
		return None
	entry = None
	if _j(style, "family") == "Extrusion Kit":
		entry = kit_entry(template, "finishes", _j(_j(style, "selections"), "finish"))
	code = _j(entry, "profile") or _j(template, "profile")
	return _first(_j(catalog, "profiles"), "code", code) if code is not None else None


def cat_control(catalog, code):
	"""``il-cat-control``."""
	return _first(_j(catalog, "controllers"), "code", code)


# --- Runs -------------------------------------------------------------------------------------


def _segment_lengths(run):
	return [
		round_py(float(_j(segment, "path_length_in") or 0.0), 4) for segment in _items(run.get("segments"))
	]


def min_arc_radius_in(run):
	"""The run's smallest arc radius (``il-run-geometry``), None when it is straight."""
	radii = [
		round_py(float(_j(segment, "min_arc_radius_in")), 4)
		for segment in _items(run.get("segments"))
		if _number(_j(segment, "min_arc_radius_in"))
	]
	return min(radii) if radii else None


def run_hint(run, catalog):
	"""``il-run-hint``: the run's drawn ``length_in`` (4 decimals), cut-snapped ``snapped_in`` (2),
	``watts``, ``max_run_ft`` and ``runs_count`` (the build's split), and the ``variant`` they come from.

	Without a tape or custom variant (a linear fixture, a template the catalog lacks) the run builds as
	drawn: no watts, no split.
	"""
	lengths = _segment_lengths(run)
	length_in = 0.0
	for length in lengths:
		length_in = length_in + length
	length_in = round_py(length_in, 4)
	style = run.get("style")
	variant = style_variant(catalog, style) if has_style(style) else None
	split, watts, snapped = None, None, length_in
	if variant is not None:
		cut, free = _j(variant, "cut_mm"), _j(variant, "free_cut") is True
		snapped = 0.0
		for length in lengths:
			snapped = snapped + cut_snap_in(length, cut, free)
		w_per_ft = _j(variant, "w_per_ft")
		split = run_split(snapped, w_per_ft, _j(variant, "max_run_vd_ft"), _j(variant, "max_run_override_ft"))
		watts = run_watts(snapped, w_per_ft) if _number(w_per_ft) else None
	return {
		"length_in": length_in,
		"snapped_in": round_py(snapped, 2),
		"watts": watts,
		"max_run_ft": split["max_run_ft"] if split else None,
		"runs_count": split["runs_count"] if split else 1,
		"variant": variant,
	}


def run_load_w(run, catalog):
	"""The run's watts as ``il-run-hint`` shows them, or None (no tape or custom variant, no W/ft)."""
	return run_hint(run, catalog)["watts"]


def has_style(style):
	"""Whether the run has a style: an object naming a family or a template. A run whose style the LISP
	model cannot find is written by ``il-package`` as a style of neither, so both read as none."""
	return isinstance(style, dict) and (style.get("family") is not None or style.get("template") is not None)


def _issue(code, ref, severity, text):
	return {"code": code, "ref": ref, "severity": severity, "text": text}


def _hint_issues(run, run_id, hint):
	"""``il-add-hint-issues``: the cut snap note, and the over-max-run warning for an end-fed run."""
	issues = []
	if abs(hint["length_in"] - hint["snapped_in"]) > LENGTH_TOLERANCE_IN:
		text = (
			f"Builds {num_str(hint['snapped_in'], 2)} in for {num_str(hint['length_in'], 2)} in drawn "
			"(cut increment)"
		)
		issues.append(_issue("CUT_SNAP", run_id, "info", text))
	if hint["runs_count"] > 1 and (_j(run.get("feed"), "method") or "end") == "end":
		text = (
			f"Over the {num_str(hint['max_run_ft'], 1)} ft max run; the build splits into "
			f"{hint['runs_count']} runs. Choose double-end or center feed, or accept the split"
		)
		issues.append(_issue("TAPE_RUN_TOO_LONG", run_id, "warning", text))
	return issues


def jumper_span_at_end(run):
	"""Whether the run ends in jumper span that joins nothing (``JUMPER_SPAN_AT_END``): no lit piece at all
	(the whole run is span, so it has one at its end), or a last piece followed by a jumper."""
	segments = _items(run.get("segments"))
	return not segments or _j(segments[-1], "end_type") == "JUMPER"


def supplies_drawn(package):
	"""Whether ``RUN_UNCONNECTED`` applies: always for an AutoCAD package (ILCHECK reports every run with
	no supply), for any other front end only once the drawing marks a PSU or a wire path."""
	if ((package.get("source") or {}).get("tool") or "autocad") == "autocad":
		return True
	return bool(_items(package.get("psus")) or _items(package.get("wire_paths")))


def run_fed(package, run_id):
	"""``il-run-fed-p``: a PSU lists the run, or a wire ends at it or at the tag of the group listing it."""
	group = next(
		(group for group in _items(package.get("groups")) if run_id in _items(_j(group, "runs"))), None
	)
	fed = any(run_id in _items(_j(psu, "runs")) for psu in _items(package.get("psus")))
	for wire in _items(package.get("wire_paths")):
		if run_id in (_j(wire, "to"), _j(wire, "from")):
			fed = True
		if group is not None and _j(group, "id") in (_j(wire, "to"), _j(wire, "from")):
			fed = True
	return fed


def _run_issues(run, catalog, package):
	issues = []
	run_id = run.get("id")
	if run.get("fixture_type") is None or run.get("fixture_type") == "":
		ref = run_id if run_id is not None else run.get("handle")
		issues.append(_issue("RUN_MISSING_TYPE", ref, "error", "Run has no schedule Type"))
	if run.get("room") is None:
		issues.append(_issue("RUN_NO_ROOM", run_id, "warning", "Run is not in a room (ILROOM)"))
	if not _items(run.get("segments")):
		issues.append(
			_issue(
				"RUN_NO_TAPE",
				run_id,
				"error",
				"The whole run is marked as jumper span; take a span off with ILJUMPER",
			)
		)
	if jumper_span_at_end(run):
		text = (
			"A jumper span at the run's end joins nothing and is left out; trim it, or count it in the "
			"lead (ILFEED)"
		)
		issues.append(_issue("JUMPER_SPAN_AT_END", run_id, "warning", text))
	issues.extend(_style_issues(run, run_id, catalog))
	if (
		run_id is not None
		and supplies_drawn(package)
		and not run_fed(package, run_id)
		and run.get("cabinet") is None
	):
		text = "Run has no supply location (ILCONNECT or ILWIRE)"
		issues.append(_issue("RUN_UNCONNECTED", run_id, "warning", text))
	return issues


def _wire_issues(package):
	"""``WIRE_UNKNOWN_END``: a wire end that is no run (with an id), PSU, control, cabinet or fixture. Group tags are
	not ends here, as in the LISP (``il-run-fed-p`` still counts a wire into a group's tag as feeding it)."""
	ends = [run.get("id") for run in _items(package.get("runs")) if run.get("id") not in (None, "")]
	for section in ("psus", "controls", "cabinets", "fixtures"):
		ends.extend(_j(item, "id") for item in _items(package.get(section)))
	issues = []
	for wire in _items(package.get("wire_paths")):
		for end in (_j(wire, "from"), _j(wire, "to")):
			if end not in ends:
				text = f"Wire end {_il_str(end)} is not a run, PSU or cabinet"
				issues.append(_issue("WIRE_UNKNOWN_END", _j(wire, "id"), "error", text))
	return issues


def _style_issues(run, run_id, catalog):
	"""The style rules of one run (``il-check``'s style ``cond``)."""
	issues = []
	style = run.get("style")
	if not has_style(style):
		return [_issue("RUN_NO_STYLE", run_id, "error", "Run has no style (ILSTYLE)")]
	if is_custom(style):
		issues.append(_issue("CUSTOM_STYLE", run_id, "info", custom_issue_text(style)))
		return [*issues, *_hint_issues(run, run_id, run_hint(run, catalog))]
	if catalog is None:
		return issues
	if cat_template(catalog, _j(style, "family"), _j(style, "template")) is None:
		text = f"{_il_str(_j(style, 'template'))} is not in the current catalog"
		return [*issues, _issue("TEMPLATE_DISCONTINUED", run_id, "error", text)]
	if _j(style, "family") == "Extrusion Kit":
		tape = _j(style, "tape")
		if cat_template(catalog, _j(tape, "family"), _j(tape, "template")) is None:
			text = f"{_il_str(_j(tape, 'template'))} is not in the current catalog"
			return [*issues, _issue("TEMPLATE_DISCONTINUED", run_id, "error", text)]
	hint = run_hint(run, catalog)
	variant = hint["variant"]
	issues.extend(_hint_issues(run, run_id, hint))
	radius = min_arc_radius_in(run)
	bend = _j(variant, "min_bend_radius_in")
	if variant is not None and _number(bend) and radius is not None and radius < bend:
		issues.append(
			_issue(
				"BEND_RADIUS",
				run_id,
				"error",
				f"Arc radius {num_str(radius, 2)} in is under the tape's {num_str(bend, 2)} in minimum",
			)
		)
	profile = style_profile(catalog, style)
	if profile is not None and radius is not None and _j(profile, "curve_capable") is not True:
		text = f"{_il_str(_j(profile, 'code'))} cannot follow a curve"
		issues.append(_issue("PROFILE_NOT_CURVE_CAPABLE", run_id, "error", text))
	tape_width = _j(variant, "width_in")
	profile_width = _j(profile, "width_in")
	if profile is not None and _number(tape_width) and _number(profile_width) and tape_width > profile_width:
		issues.append(
			_issue(
				"TAPE_WIDER_THAN_PROFILE",
				run_id,
				"error",
				f"Tape is {num_str(tape_width, 3)} in wide; {_il_str(_j(profile, 'code'))} fits "
				f"{num_str(profile_width, 3)} in",
			)
		)
	if _j(style, "family") == "Extrusion Kit":
		template = cat_template(catalog, "Extrusion Kit", _j(style, "template"))
		gone = kit_gone(template, _j(style, "selections"))
		if gone:
			text = f"{_il_str(_j(style, 'template'))} no longer offers {', '.join(gone)}; choose again with ILSTYLE"
			issues.append(_issue("KIT_OPTION_GONE", run_id, "error", text))
		tape = _j(style, "tape")
		status = kit_tape_status(template, tape)
		if status == "not_listed":
			text = f"{_il_str(_j(tape, 'template'))} is not listed as compatible with {_il_str(_j(style, 'template'))}"
			issues.append(_issue("KIT_TAPE_NOT_LISTED", run_id, "warning", text))
		elif status == "unverified":
			text = (
				f"{_il_str(_j(style, 'template'))} lists no compatible tapes; check that "
				f"{_il_str(_j(tape, 'template'))} fits"
			)
			issues.append(_issue("KIT_TAPE_UNVERIFIED", run_id, "info", text))
	limit = length_limit(
		cat_template(catalog, _j(style, "family"), _j(style, "template")), _segment_lengths(run)
	)
	if limit is not None:
		issues.append(_issue(limit[0], run_id, "warning", limit[1]))
	w_per_ft, rated = _j(variant, "w_per_ft"), _j(profile, "max_w_per_ft")
	if (
		profile is not None
		and variant is not None
		and _number(w_per_ft)
		and _number(rated)
		and w_per_ft > rated
	):
		text = (
			f"Tape is {num_str(w_per_ft, 2)} W/ft; {_il_str(_j(profile, 'code'))} is rated for "
			f"{num_str(rated, 2)} W/ft"
		)
		issues.append(_issue("PROFILE_OVER_WATTS", run_id, "warning", text))
	return issues


def _copies_load(load, run):
	"""``il-copies-load``: a run's load times its stacked copies (LISP ``*`` keeps it a real)."""
	copies = int(run.get("copies") or 1)
	return None if load is None else (load * copies if copies > 1 else load)


def _psu_issues(package, catalog):
	issues = []
	runs = _items(package.get("runs"))
	for psu in _items(package.get("psus")):
		driver = None
		if catalog is not None and psu.get("item_code") is not None:
			for item in _items(_j(catalog, "drivers")):
				if _j(item, "code") == psu.get("item_code"):
					driver = item
		rated = _j(driver, "rated_w")
		if driver is None or not _number(rated):
			continue
		fed = _items(psu.get("runs"))
		# A stacked run's copies each load the supply.
		loads = [_copies_load(run_load_w(run, catalog), run) for run in runs if run.get("id") in fed]
		total = 0.0
		for load in reversed(loads):  # the LISP conses the loads, so it sums them last run first
			if load is not None:
				total = total + load
		factor = _j(driver, "usable_load_factor")
		usable = rated * (factor if _number(factor) else 1.0)
		if total > usable:
			issues.append(
				_issue(
					"PSU_OVERLOAD",
					psu.get("id"),
					"warning",
					f"{num_str(round_py(total, 2), 1)} W on {num_str(round_py(usable, 2), 1)} W usable; "
					"the System Designer will reassign outputs",
				)
			)
	return issues


# --- Controls (il-controls.lsp) ---------------------------------------------------------------


def _dmx(control):
	dmx = control.get("dmx")
	return dmx if isinstance(dmx, dict) else {}


def _universe(control):
	universe = _dmx(control).get("universe")
	return universe if universe is not None else 1


def _footprint(catalog, control):
	footprint = _j(cat_control(catalog, control.get("item_code")), "dmx_footprint")
	return footprint if _number(footprint) and footprint > 0 else 1


def dmx_patch(package, catalog):
	"""``il-dmx-patch``: ``[(universe, id, start, end, auto), ...]`` by universe, then start."""
	receivers = [
		control
		for control in _items(package.get("controls"))
		if _j(cat_control(catalog, control.get("item_code")), "receives_dmx") is True
	]
	receivers = sorted(receivers, key=lambda control: control.get("id"))
	universes = []
	for control in receivers:
		if _universe(control) not in universes:
			universes.append(_universe(control))
	rows = []
	for universe in sorted(universes):
		used, placed = [], []
		members = [control for control in receivers if _universe(control) == universe]
		for control in members:
			start = _dmx(control).get("start_address")
			if _number(start):
				end = start + _footprint(catalog, control) - 1
				used.insert(0, (start, end))
				placed.insert(0, (universe, control.get("id"), start, end, False))
		for control in members:
			if not _number(_dmx(control).get("start_address")):
				footprint, start = _footprint(catalog, control), 1
				while True:
					hits = [
						block for block in used if start <= block[1] and start + footprint - 1 >= block[0]
					]
					if not hits:
						break
					start = 1 + max(block[1] for block in hits)
				used.insert(0, (start, start + footprint - 1))
				placed.insert(0, (universe, control.get("id"), start, start + footprint - 1, True))
		rows.extend(sorted(placed, key=lambda row: row[2]))
	return rows


def _model_control(controls, control_id):
	"""``il-model-control``: the first control with that id."""
	return next((control for control in controls if control.get("id") == control_id), None)


# Zone methods whose zones need no control output in the drawing (*il-check-controls*).
ZONE_METHODS_WITHOUT_CONTROL = ("0-10V", "DALI-2", "phase-forward", "phase-reverse")


def _control_issues(package, catalog):
	"""``il-check-controls``: per control, the DMX patch, per zone, then data wires."""
	issues = []
	controls = [control for control in _items(package.get("controls")) if isinstance(control, dict)]
	wires = [wire for wire in _items(package.get("wire_paths")) if isinstance(wire, dict)]
	for control in controls:
		item = cat_control(catalog, control.get("item_code")) if catalog is not None else None
		if catalog is not None and item is None:
			text = f"{_il_str(control.get('item_code'))} is not a control in the current catalog"
			issues.append(_issue("CONTROL_UNKNOWN", control.get("id"), "error", text))
		elif (
			_j(item, "receives_dmx") is True
			and control.get("control_from") is None
			and not any(control.get("id") in (wire.get("from"), wire.get("to")) for wire in wires)
		):
			text = "Decoder has no DMX source: set its controller or draw a data wire (ILWIRE)"
			issues.append(_issue("CONTROL_NO_SIGNAL", control.get("id"), "warning", text))
		source = control.get("control_from")
		if source is not None and _model_control(controls, source) is None:
			text = f"Signal source {_il_str(source)} is not a control"
			issues.append(_issue("CONTROL_UNKNOWN_SOURCE", control.get("id"), "error", text))
	if catalog is not None:
		patch = dmx_patch(package, catalog)
		for universe, ref, start, end, _auto in patch:
			if end > DMX_CHANNELS:
				text = f"Needs channels {_itoa(start)}-{_itoa(end)} in universe {_itoa(universe)} (512 max)"
				issues.append(_issue("DMX_UNIVERSE_FULL", ref, "error", text))
			for other in patch:
				if universe == other[0] and ref < other[1] and start <= other[3] and end >= other[2]:
					text = f"{ref} and {other[1]} share channels in universe {_itoa(universe)}"
					issues.append(_issue("DMX_ADDRESS_OVERLAP", ref, "error", text))
	zoned = []
	for zone in _items(package.get("zones")):
		if not isinstance(zone, dict):
			continue
		runs = _items(zone.get("runs"))
		if not runs:
			issues.append(_issue("ZONE_EMPTY", zone.get("id"), "warning", "Zone has no runs"))
		for run_id in runs:
			if run_id in zoned:
				text = f"{_il_str(run_id)} is in more than one zone"
				issues.append(_issue("RUN_IN_TWO_ZONES", run_id, "error", text))
			else:
				zoned.append(run_id)
		method = zone.get("method")
		wanted = ZONE_PROTOCOLS.get(method)
		link = zone.get("control") if isinstance(zone.get("control"), dict) else {}
		control_id = link.get("id")
		if control_id is None:
			if wanted is not None and method not in ZONE_METHODS_WITHOUT_CONTROL:
				text = f"{method} zone has no control output"
				issues.append(_issue("ZONE_NO_CONTROL", zone.get("id"), "warning", text))
			continue
		control = _model_control(controls, control_id)
		if control is None:
			text = f"{_il_str(control_id)} is not a control in the drawing"
			issues.append(_issue("ZONE_UNKNOWN_CONTROL", zone.get("id"), "error", text))
			continue
		item = cat_control(catalog, control.get("item_code")) if catalog is not None else None
		if item is None:
			continue
		port = _first(_j(item, "ports"), "name", link.get("port"))
		protocol = _j(port, "protocol")
		if port is None:
			text = f"{control_id} has no output {_il_str(link.get('port'))}"
			issues.append(_issue("PROTOCOL_MISMATCH", zone.get("id"), "error", text))
		elif wanted is not None and protocol != wanted:
			text = f"{method} zone on a {_il_str(protocol)} output of {control_id}"
			issues.append(_issue("PROTOCOL_MISMATCH", zone.get("id"), "error", text))
	for wire in wires:
		if catalog is None or wire.get("kind") != "data":
			continue
		control = _model_control(controls, wire.get("from"))
		item = cat_control(catalog, control.get("item_code")) if control is not None else None
		limit, length = _j(item, "max_data_length_ft"), wire.get("path_length_in")
		if _number(limit) and _number(length) and length / 12.0 > limit:
			text = (
				f"{num_str(length / 12.0, 1)} ft of data from {_il_str(control.get('id'))}; it allows "
				f"{num_str(limit, 1)} ft"
			)
			issues.append(_issue("DATA_TOO_LONG", wire.get("id"), "warning", text))
	return issues


# --- Groups (il-check-groups, il-model.lsp) ---------------------------------------------------

GROUP_FAMILIES = ("Linear Fixture", *TAPE_FAMILIES)
MAX_GROUP_MEMBERS = 12


def _canonical(value):
	import json

	return json.dumps(value, sort_keys=True, separators=(",", ":"))


def group_issues(package):
	"""``il-check-groups``: issues on each group (ref: the group id), then on stacked runs in no group.

	Model rules only, no catalog: the drawing import runs them itself so they hold whether or not the
	catalog can be built. A group is one schedule line, so its runs share one style, Type and room.
	"""
	issues = []
	runs = {run.get("id"): run for run in _items(package.get("runs"))}
	seen = set()
	for group in _items(package.get("groups")):
		group_id = group.get("id")
		listed = _items(group.get("runs"))
		members = [runs[run_id] for run_id in listed if run_id in runs]
		for run_id in listed:
			if run_id not in runs:
				issues.append(
					_issue(
						"GROUP_UNKNOWN_RUN", group_id, "error", f"Run {_il_str(run_id)} is not in the drawing"
					)
				)
			elif run_id in seen:
				issues.append(
					_issue(
						"GROUP_RUN_IN_TWO_GROUPS",
						group_id,
						"error",
						f"Run {run_id} is already in another group",
					)
				)
			seen.add(run_id)
		if not members:
			issues.append(
				_issue("GROUP_EMPTY", group_id, "error", "The group has no runs; add runs with ILGROUP")
			)
			continue
		count = sum(int(run.get("copies") or 1) for run in members)
		if count > MAX_GROUP_MEMBERS:
			issues.append(
				_issue(
					"GROUP_TOO_MANY",
					group_id,
					"error",
					f"{count} runs, copies included; a group holds at most {MAX_GROUP_MEMBERS}. "
					"ILGROUP Split divides it evenly",
				)
			)
		styles = {_canonical(run.get("style")) for run in members}
		if len(styles) > 1:
			issues.append(
				_issue(
					"GROUP_MIXED_STYLE",
					group_id,
					"error",
					"Runs in a group need one style; apply one with ILSTYLE",
				)
			)
		family = _j(members[0].get("style"), "family")
		if family not in GROUP_FAMILIES:
			issues.append(
				_issue("GROUP_FAMILY", group_id, "error", f"{_il_str(family)} runs cannot be grouped")
			)
		types = sorted(
			{_il_str(run.get("fixture_type")) for run in members} - {_il_str(group.get("fixture_type"))}
		)
		if types:
			issues.append(
				_issue(
					"GROUP_MIXED_TYPE",
					group_id,
					"error",
					f"Runs of Type {', '.join(types)} in a group of Type {_il_str(group.get('fixture_type'))}",
				)
			)
		rooms = {run.get("room") for run in members if run.get("room")}
		if group.get("room"):
			rooms.add(group["room"])
		if len(rooms) > 1:
			issues.append(
				_issue(
					"GROUP_MIXED_ROOM",
					group_id,
					"error",
					f"Runs in rooms {', '.join(sorted(rooms))}; a group is in one room",
				)
			)
		feeds = {(run.get("feed") or {}).get("method") or "end" for run in members}
		if len(feeds) > 1:
			issues.append(
				_issue(
					"GROUP_MIXED_FEED",
					group_id,
					"warning",
					f"Runs fed {', '.join(sorted(feeds))}; the System Designer uses one feed method for the group",
				)
			)
	for run in runs.values():
		if int(run.get("copies") or 1) > 1 and run.get("id") not in seen:
			issues.append(
				_issue(
					"COPIES_NOT_IN_GROUP",
					run.get("id"),
					"error",
					"A stacked run must be in a group; run ILUPDATE",
				)
			)
	return issues


# --- Fixture types (another manufacturer's fixtures, counted) ----------------------------------


def _blank(value):
	return value is None or (isinstance(value, str) and not value.strip())


def _dealer_number(value, label, problems):
	if _blank(value):
		return None
	try:
		number = float(value)
	except (TypeError, ValueError):
		number = float("nan")
	if number != number or number in (float("inf"), float("-inf")) or isinstance(value, bool):
		problems.append(f"{label} must be a number")
		return None
	return number


def dealer_data_problems(values):
	"""Every way ``values`` breaks the dealer-data rules (``dealer_data.clean``), as texts; [] when fine.

	The same rules and texts as ``dealer_data.clean``, which stops at the first; the dimming protocol's
	existence is a database check the caller makes.
	"""
	problems = []
	watts = _dealer_number(values.get("watts_each"), "Watts each", problems)
	if watts is not None and not 0 < watts <= DEALER_MAX_WATTS:
		problems.append(f"Watts each must be more than 0 and at most {DEALER_MAX_WATTS}")
	volts = _dealer_number(values.get("input_voltage_v"), "Input voltage", problems)
	if volts is not None and volts not in DEALER_VOLTAGES:
		problems.append(f"Input voltage must be one of {', '.join(str(v) for v in DEALER_VOLTAGES)} V")
		volts = None
	voltage_class = values.get("voltage_class")
	if _blank(voltage_class):
		voltage_class = None
	elif str(voltage_class).strip() not in DEALER_VOLTAGE_CLASSES:
		problems.append(f"Voltage class must be one of: {', '.join(DEALER_VOLTAGE_CLASSES)}")
		voltage_class = None
	if voltage_class and volts is not None:
		expected = "Low Voltage" if volts <= DEALER_LOW_VOLTAGE_MAX else "Line Voltage"
		if str(voltage_class).strip() != expected:
			problems.append(f"{int(volts)} V is {expected}, not {str(voltage_class).strip()}")
	drive = values.get("third_party_drive")
	drive = None if _blank(drive) else str(drive).strip()
	if drive is not None and drive not in DEALER_DRIVES:
		problems.append(f"Drive must be one of: {', '.join(DEALER_DRIVES)}")
	milliamps = _dealer_number(values.get("third_party_ma"), "Drive current", problems)
	if drive == "CC" and (milliamps is None or not 0 < milliamps <= DEALER_MAX_MA):
		problems.append("Constant-current fixtures need a drive current in mA")
	return problems


def type_issues(code, values):
	"""The fixture type rules for one type (``values``: its other-manufacturer fields), in order."""
	issues = []
	if _blank(values.get("manufacturer_name")):
		issues.append(
			_issue("TYPE_MISSING_FIELDS", code, "error", f"Fixture type {code} has no manufacturer")
		)
	if _blank(values.get("fixture_model_number")):
		issues.append(
			_issue("TYPE_MISSING_FIELDS", code, "error", f"Fixture type {code} has no model number")
		)
	problems = dealer_data_problems(values)
	if problems:
		issues.append(
			_issue("TYPE_DEALER_DATA", code, "error", f"Fixture type {code}: {'; '.join(problems)}")
		)
	missing = [
		label
		for key, label in (("watts_each", "watts"), ("input_voltage_v", "input voltage"))
		if values.get(key) is None
	]
	if missing:
		issues.append(
			_issue(
				"TYPE_NO_LOAD_DATA",
				code,
				"info",
				f"Fixture type {code} has no {' or '.join(missing)}; the System Designer leaves it out of loads",
			)
		)
	return issues


def fixture_issues(package):
	"""Fixture type rules (ref: the type code), then placed fixtures in no room (ref: the fixture id)."""
	issues = []
	for kind in _items(package.get("fixture_types")):
		if isinstance(kind, dict):
			issues.extend(type_issues(_il_str(kind.get("code")), kind))
	if _items(package.get("rooms")):
		for fixture in _items(package.get("fixtures")):
			if isinstance(fixture, dict) and not fixture.get("room"):
				text = f"Fixture {_il_str(fixture.get('id'))} ({_il_str(fixture.get('type'))}) is in no room"
				issues.append(_issue("FIXTURE_NO_ROOM", fixture.get("id"), "info", text))
	return issues


# --- Public API -------------------------------------------------------------------------------


def check_package(package: dict, catalog: dict | None) -> list[dict]:
	"""Every ported ILCHECK issue in PACKAGE (``ilq/2``, defaults filled) against CATALOG (``cad-catalog/1``).

	Issues are ``{"code", "ref", "severity", "text"}`` in the LISP's order: runs, wire ends, PSUs,
	controls (and zones and data wires), groups, then fixture types and placed fixtures.
	Overrides are not applied; see :func:`apply_overrides`.
	"""
	issues = []
	if catalog is None:
		issues.append(
			_issue("CATALOG_MISSING", "drawing", "error", "Load the CAD catalog (ILCATALOG) before checking")
		)
	for run in _items(package.get("runs")):
		issues.extend(_run_issues(run, catalog, package))
	issues.extend(_wire_issues(package))
	issues.extend(_psu_issues(package, catalog))
	issues.extend(_control_issues(package, catalog))
	issues.extend(group_issues(package))
	issues.extend(fixture_issues(package))
	return issues


def overridden(issue, overrides) -> bool:
	"""``il-overridden-p``: an override with the issue's code and ref covers it."""
	return any(
		_j(override, "code") == issue.get("code") and _j(override, "ref") == issue.get("ref")
		for override in overrides or []
	)


def apply_overrides(issues, overrides) -> list:
	"""The issues no override covers (``package["check"]["overrides"]``), in order."""
	return [issue for issue in issues if not overridden(issue, overrides)]


def issue_counts(issues, overrides) -> tuple[int, int]:
	"""``il-issue-counts``: ``(errors, warnings)`` not covered by an override."""
	kept = apply_overrides(issues, overrides)
	return (
		sum(1 for issue in kept if issue.get("severity") == "error"),
		sum(1 for issue in kept if issue.get("severity") == "warning"),
	)
