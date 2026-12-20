# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""The CAD catalog (``cad-catalog/1``): what the AutoCAD toolkit needs to draw, never to price.

A projection of the same spec doctypes and the same Design Catalog snapshot the System Designer uses
(CAD toolkit plan 1.3), so a drawing and a design made on one snapshot agree:

- ``templates``: tape and neon templates with their selectable options and every (spec, offering)
  variant's W/ft, cut interval, max runs, reel, width and bend radius, all in inches;
- ``fixture_templates`` and ``kit_templates``: linear fixture and extrusion kit templates with their
  default profile (drawn outline only; sticks, caps and clips come from the build on import). A linear
  template also carries ``linear``: the options the portal's linear configurator cascades through
  (:func:`linear_options`), so ILSTYLE can build a linear style offline. A kit template carries ``kit``:
  the finishes, lenses and mountings the kit configurator can resolve and the tape templates listed as
  compatible (:func:`kit_options`), so ILSTYLE can build a kit + tape style offline;
- every template also carries what CAD shows or hints with (:func:`template_meta`): series, spec sheet
  link, length limits, top bend radius, feed lead lengths, compatible power supplies and ``updated_on``;
- ``profiles``: width, stock length, curve capability and the cross-section outline;
- ``drivers``, ``controllers`` and ``wires``: the designer snapshot's items, for PSU location tags;
- ``styles``: the user's own and company-shared configuration presets (run styles, plan 3.5), each
  with its short drawing ``code`` when it has one (``ILM-STYLE-<code>`` layers); presets switched off
  for CAD (``cad_enabled`` 0) are left out.
- ``library_types``: the active fixture type library entries the user may draw (their company's and the
  Global ones; staff get the Global ones and their own company's), each with its version, symbol, spec
  sheet link and other-manufacturer fields, for ILTYPE (``portal.fixture_types.catalog_rows``).

D6: no cost, price, MSRP, adder or supply rank. :func:`forbidden_keys` walks every payload.
Dealers see Active templates; staff also see Internal Only ones (``portal_listing``). A template marked
``exclude_from_cad`` is left out for everyone (the portal still offers it).
``features`` names what this server's catalog carries beyond the first release, for the toolkit's messages.
The pure ``build_*`` functions take loaded rows; only ``load_*`` touch the database.
"""

import hashlib
import json

import frappe

from illumenate_lighting.illumenate_lighting.system_design import catalog, units

SCHEMA = "cad-catalog/1"
TAPE_TEMPLATE = "ilL-Tape-Neon-Template"
FIXTURE_TEMPLATE = "ilL-Fixture-Template"
KIT_TEMPLATE = "ilL-Extrusion-Kit-Template"
PROFILE = "ilL-Spec-Profile"
TAPE = "ilL-Spec-LED Tape"
OFFERING = "ilL-Rel-Tape Offering"
PRESET = "ilL-Configuration-Preset"
CAD_FORBIDDEN_KEYS = catalog.FORBIDDEN_KEYS | frozenset(
	{
		"msrp",
		"msrp_adder",
		"base_price_msrp",
		"price_per_ft_msrp",
		"price",
		"rate",
		"rank",
		"unit_price",
		"selling_rate",
	}
)
# Tape template option type -> (child row field, configurator selection key, label).
TAPE_OPTIONS = {
	"Environment Rating": ("environment_rating", "environment_rating", "Environment"),
	# LED Neon's configurator needs an IP rating on every segment; the import copies it onto them.
	"IP Rating": ("ip_rating", "ip_rating", "IP rating"),
	"CCT": ("cct", "cct", "CCT"),
	"Output Level": ("output_level", "output_level", "Output"),
	"Lens Appearance": ("lens_appearance", "lens_appearance", "Lens"),
	"Power Feed Type": ("power_feed_type", "feed_type", "Feed type"),
	"PCB Mounting": ("pcb_mounting", "pcb_mounting", "PCB mounting"),
	"PCB Finish": ("pcb_finish", "pcb_finish", "PCB finish"),
	"Mounting Method": ("mounting_method", "mounting_method", "Mounting"),
	"Finish": ("finish", "finish", "Finish"),
	"Endcap Style": ("endcap_style", "endcap_style", "Endcap"),
	"Feed Direction": ("feed_direction", "feed_direction", "Feed direction"),
}
OPTION_ORDER = list(TAPE_OPTIONS)
SETTINGS_KEYS = (
	"vd_target_class2_pct",
	"vd_target_line_pct",
	"vd_target_landscape_pct",
	"wire_waste_pct",
	"plan_route_slack_pct",
	"max_watts_per_run_fallback",
)
STALE_DAYS = 30
# What this catalog carries beyond cad-catalog/1 as first released (additive; old toolkits ignore it).
# "tape_strips": a linear template may carry tape_strips/strip_feed_mode, its tapes then give the
# fixture W/ft (all strips) and w_per_ft_circuit, the W/ft one leader carries, for the run split.
FEATURES = ("ip_rating", "kit_options", "kit_tapes", "styles_scope", "tape_strips", "template_meta")
# Kit option type -> (selection key, attribute doctype). The kit configurator's own keys.
KIT_OPTIONS = {
	"Finish": ("finish", "ilL-Attribute-Finish"),
	"Lens Appearance": ("lens_appearance", "ilL-Attribute-Lens Appearance"),
	"Mounting Method": ("mounting_method", "ilL-Attribute-Mounting Method"),
}
# Tape templates a kit can hold (neon is not built into an extrusion).
KIT_TAPE_FAMILIES = ("LED Tape", "COB Tape")
# tape_neon_configurator.MAX_WATTS_PER_RUN; tests/portal_unit/test_cad_subset.py keeps them equal.
CONFIGURATOR_MAX_WATTS_PER_RUN = 85.0


# --- Pure helpers ------------------------------------------------------------------------------


def _num(value):
	return catalog._num(value)


def _inches(mm):
	value = _num(mm)
	return units.mm_to_in(value) if value else None


def _feet(m):
	value = _num(m)
	return units.m_to_ft(value) if value else None


def _compact(values):
	return {key: value for key, value in values.items() if value not in (None, [], "")}


def bend_radius_in(spec, template):
	"""The tape's minimum inside bend radius in inches: spec radius first, else half the template's
	side-bend diameter, else ``None`` (unknown, so ILCHECK skips the bend check)."""
	radius = _num((spec or {}).get("min_bend_radius_mm"))
	if not radius:
		diameter = _num((template or {}).get("minimum_side_bend_diameter_mm"))
		radius = diameter / 2 if diameter else None
	return units.mm_to_in(radius) if radius else None


def tape_variant(spec, offering, environment, voltages, template):
	"""One drawable variant: the spec's figures with the offering's W/ft and cut overrides."""
	watts, cut_mm = catalog.tape_group(spec, offering or {})
	volts = voltages.get(spec.get("input_voltage"))
	free = bool(spec.get("is_free_cutting") or (template or {}).get("is_free_cutting"))
	pixels = None
	if spec.get("pixel_protocol") not in (None, "", "None") and _num(spec.get("pixels_per_m")):
		pixels = units.per_m_to_per_ft(spec["pixels_per_m"])
	return _compact(
		{
			"id": f"{spec['name']}|{(offering or {}).get('name') or ''}",
			"spec": spec["name"],
			"item": spec.get("item"),
			"environment_rating": environment or None,
			"cct": (offering or {}).get("cct"),
			"output_level": (offering or {}).get("output_level"),
			"voltage": _num(volts),
			"w_per_ft": watts,
			"free_cut": free,
			"cut_mm": None if free else cut_mm,
			"cut_in": None if free or not cut_mm else units.mm_to_in(cut_mm),
			"max_run_single_ft": _num(spec.get("max_run_single_feed_ft"))
			or _num(spec.get("voltage_drop_max_run_length_ft")),
			"max_run_double_ft": _num(spec.get("max_run_double_feed_ft")),
			# What the tape configurator splits on (with 85 W per run); the LISP hint mirrors it.
			"max_run_vd_ft": _num(spec.get("voltage_drop_max_run_length_ft")),
			"reel_ft": _feet(spec.get("reel_length_m")),
			"width_in": _inches(spec.get("tape_width_mm")),
			"min_bend_radius_in": bend_radius_in(spec, template),
			"pixel_protocol": spec.get("pixel_protocol") if pixels else None,
			"pixels_per_ft": pixels,
		}
	)


def template_options(rows):
	"""Active allowed-option rows as ``[{key, label, values, default}]`` in a stable order."""
	grouped = {}
	for row in rows:
		option_type = row.get("option_type")
		if option_type not in TAPE_OPTIONS or not row.get("is_active", 1):
			continue
		field, key, label = TAPE_OPTIONS[option_type]
		value = row.get(field)
		if not value:
			continue
		entry = grouped.setdefault(option_type, {"key": key, "label": label, "values": [], "default": None})
		if value not in entry["values"]:
			entry["values"].append(value)
		if row.get("is_default") and not entry["default"]:
			entry["default"] = value
	options = []
	for option_type in OPTION_ORDER:
		entry = grouped.get(option_type)
		if entry:
			entry["default"] = entry["default"] or entry["values"][0]
			options.append(entry)
	return options


def tape_template(template, allowed_specs, option_rows, specs, offerings, voltages, children=None):
	"""A tape/neon template with its options and variants (one per allowed spec and offering)."""
	variants = []
	rows = allowed_specs or (
		[{"tape_spec": template.get("default_tape_spec"), "is_default": 1}]
		if template.get("default_tape_spec")
		else []
	)
	default_variant = None
	for row in rows:
		spec = specs.get(row.get("tape_spec"))
		if not spec:
			continue
		for offering in offerings.get(spec["name"]) or [None]:
			variant = tape_variant(spec, offering, row.get("environment_rating"), voltages, template)
			variants.append(variant)
			if default_variant is None and (
				row.get("is_default") or spec["name"] == template.get("default_tape_spec")
			):
				default_variant = variant["id"]
	if variants and default_variant is None:
		default_variant = variants[0]["id"]
	return _compact(
		{
			"family": template.get("product_category") or "LED Tape",
			"code": template.get("template_code") or template["name"],
			"name": template.get("template_name") or template.get("template_code") or template["name"],
			"status": template.get("product_status"),
			"free_cut": bool(template.get("is_free_cutting")),
			"leader_allowance_in": _inches(template.get("leader_allowance_mm_per_fixture")),
			"options": template_options(option_rows),
			"default_variant": default_variant,
			"variants": variants,
			**template_meta(template, children),
		}
	)


def _date(value):
	return str(value)[:10] if value else None


def _positive_inches(mm):
	value = _num(mm)
	return units.mm_to_in(value) if value and value > 0 else None


def feed_lengths(rows):
	"""A template's feed lead length choices as ``[{label, code, ft}]`` (``ft`` when the code is a number)."""
	result = []
	for row in sorted(rows or [], key=lambda item: (item.get("display_order") or 0, item.get("idx") or 0)):
		label = str(row.get("label") or "").strip()
		code = str(row.get("code") or "").strip()
		if not (label or code):
			continue
		try:
			feet = float(code)
		except ValueError:
			feet = None
		result.append(
			_compact(
				{"label": label or code, "code": code or None, "ft": feet if feet and feet > 0 else None}
			)
		)
	return result


def template_meta(template, children=None):
	"""What CAD shows or hints with for any template: series, spec sheet, lengths, feeds and supplies.

	``children`` is ``{"feed_lengths": rows, "psus": rows}`` for this template. Power supplies are part
	numbers only (the template's own list); lengths are inches, zero meaning unset.
	"""
	children = children or {}
	top = _num(template.get("minimum_top_bend_diameter_mm"))
	psus = []
	for row in children.get("psus") or []:
		code = str(row.get("part_number") or "").strip()
		if code and code not in psus:
			psus.append(code)
	return _compact(
		{
			"series": template.get("series"),
			"spec_sheet_url": template.get("spec_sheet_public_url"),
			"min_length_in": _positive_inches(template.get("min_length_mm")),
			"max_length_in": _positive_inches(template.get("max_length_mm")),
			"length_increment_in": _positive_inches(template.get("length_increment_mm")),
			"top_bend_radius_in": units.mm_to_in(top / 2) if top else None,
			"feed_lengths": feed_lengths(children.get("feed_lengths")),
			"compatible_psus": psus,
			"updated_on": _date(template.get("modified")),
		}
	)


def outline(cross_section_json):
	"""The profile body outline in inches (``cross_section_json`` is in 1/1000 in), else ``None``."""
	if not cross_section_json:
		return None
	try:
		data = json.loads(cross_section_json) if isinstance(cross_section_json, str) else cross_section_json
	except ValueError:
		return None
	result = {}
	for part in ("body", "lens"):
		points = data.get(part) if isinstance(data, dict) else None
		if isinstance(points, list) and len(points) >= 6 and len(points) % 2 == 0:
			try:
				result[part] = [round(float(value) / 1000, 4) for value in points]
			except (TypeError, ValueError):
				continue
	return result or None


def profile_row(profile):
	return _compact(
		{
			"code": profile["name"],
			"item": profile.get("item"),
			"family": profile.get("family"),
			"width_in": _inches(profile.get("width_mm")),
			"height_in": _inches(profile.get("height_mm")),
			"stock_length_in": _inches(profile.get("stock_length_mm")),
			"max_assembled_in": _inches(profile.get("max_assembled_length_mm")),
			"curve_capable": bool(profile.get("is_curve_capable")),
			"outline": outline(profile.get("cross_section_json")),
			"max_w_per_ft": _num(profile.get("max_w_per_ft")) or None,
			"environments": list(profile.get("environments") or []) or None,
		}
	)


# Spectrum types whose LED package lists the CCTs a dealer picks (configurator_engine's set).
MULTI_CCT_SPECTRUM_TYPES = frozenset({"Tunable White", "Dim to Warm", "RGB+TW", "RGBTW", "RGB+W", "RGBW"})
# The portal's feed directions when the site has no ilL-Attribute-Feed-Direction records.
DEFAULT_FEED_DIRECTIONS = ("End", "Back", "Left", "Right")


def _entries(names, labels=None):
	labels = labels or {}
	return [{"value": name, "label": labels.get(name) or name} for name in names]


def _closest_level(lm_ft, levels):
	"""``configurator_engine._find_closest_fixture_output_level``: the first level nearest LM_FT."""
	best, best_diff = None, None
	for level in levels:
		diff = abs(float(level["value"]) - lm_ft)
		if best_diff is None or diff < best_diff:
			best, best_diff = level, diff
	return best


def linear_tape(output, offering, specs, strips=(1, None)):
	"""The tape behind one delivered OUTPUT of a linear combination, as the configurator picks it
	(``auto_select_tape_for_configuration``): its W/ft and cut increment (the offering's overrides, else
	the spec's) and voltage-drop run, for the toolkit's watts and max-run hints. None without the spec.

	``strips`` is the template's ``(tape_strip_count, feed mode)``. With more than one strip
	``w_per_ft`` is the fixture's (every strip) and ``w_per_ft_circuit`` what one leader carries (one
	strip in Separate Feeds, all of them in Single Feed), which is what the run split caps."""
	from illumenate_lighting.illumenate_lighting.api import tape_strips

	spec = specs.get(offering.get("tape_spec"))
	if not spec:
		return None
	watts, cut_mm = catalog.tape_group(spec, offering)
	count, mode = strips
	circuit_watts = None
	if count > 1 and watts:
		circuit_watts = round(watts * tape_strips.strips_per_circuit(count, mode), 4)
		watts = round(tape_strips.fixture_watts_per_ft(watts, count), 4)
	return _compact(
		{
			"output": output,
			"w_per_ft": watts,
			"w_per_ft_circuit": circuit_watts,
			"free_cut": bool(spec.get("is_free_cutting")) or None,
			"cut_mm": cut_mm,
			"max_run_vd_ft": _num(spec.get("voltage_drop_max_run_length_ft")),
		}
	)


def linear_options(template_name, data, strips=(1, None)):
	"""The portal linear configurator's cascade for one template, precomputed for AutoCAD.

	Mirrors ``configurator_engine``: LED packages come from the template's allowed tape offerings;
	environments, lenses, mountings, finishes and feed types from its active allowed options (all
	records when it lists none); CCTs as ``get_ccts_for_template`` picks them (a multi-CCT package's
	own list, else the package list met with the offerings' CCTs, active CCTs only); delivered outputs
	as ``get_delivered_outputs_for_template`` computes them (each matching offering's lm/ft times the
	lens transmission, matched to the nearest fixture-level output). ``combos`` lists only the
	(package, environment, CCT, lens) choices that deliver an output, so every style ILSTYLE builds is
	one the configurator can build; the portal's "all output levels" fallback, which no tape can
	build, is left out. Returns None when the template has no buildable combination. ``strips`` is the
	template's ``(tape_strip_count, feed mode)``: delivered outputs and W/ft are the fixture's, every strip.
	"""
	from illumenate_lighting.illumenate_lighting.api.tape_selection import closest_tape, transmission_fraction

	allowed = [row for row in data["options"].get(template_name) or [] if row.get("is_active", 1)]

	def allowed_values(option_type, field):
		values, default = [], None
		for row in allowed:
			value = row.get(field)
			if row.get("option_type") != option_type or not value:
				continue
			if value not in values:
				values.append(value)
			if row.get("is_default") and default is None:
				default = value
		return values, default

	offerings = data["offerings"]
	usable = [
		(row, offerings[row["tape_offering"]])
		for row in data["tape_rows"].get(template_name) or []
		if row.get("tape_offering") in offerings
	]
	if not usable:
		return None
	packages = []
	for _row, offering in usable:
		if offering.get("led_package") and offering["led_package"] not in packages:
			packages.append(offering["led_package"])
	environments, env_default = allowed_values("Environment Rating", "environment_rating")
	environments = environments or [row["name"] for row in data["environments"]]
	lenses, lens_default = allowed_values("Lens Appearance", "lens_appearance")
	lenses = lenses or [row["name"] for row in data["lenses"].values()]
	levels = sorted(
		(row for row in data["output_levels"].values() if row.get("is_fixture_level")),
		key=lambda row: float(row.get("value") or 0),
	)
	cct_rows = data["ccts"]
	cct_order = {row["name"]: index for index, row in enumerate(cct_rows)}
	active_ccts = {row["name"] for row in cct_rows if row.get("is_active")}
	combos = []
	for package in packages:
		info = data["led_packages"].get(package) or {}
		multi = info.get("spectrum_type") in MULTI_CCT_SPECTRUM_TYPES
		listed = info.get("ccts") or None
		for environment in environments:
			rows = [
				(row, off)
				for row, off in usable
				if not row.get("environment_rating") or row["environment_rating"] == environment
			]
			if multi and listed:
				ccts = list(listed)
			else:
				tape_ccts = {
					off["cct"] for _row, off in rows if off.get("led_package") == package and off.get("cct")
				}
				if listed is not None:
					ccts = [cct for cct in listed if cct in tape_ccts] if tape_ccts else list(listed)
					ccts = ccts or list(listed)
				else:
					ccts = list(tape_ccts)
				if active_ccts and not multi:
					ccts = [cct for cct in ccts if cct in active_ccts]
			ccts = sorted((cct for cct in set(ccts) if cct in cct_order), key=cct_order.get)
			for cct in ccts:
				for lens in lenses:
					transmission = transmission_fraction((data["lenses"].get(lens) or {}).get("transmission"))
					candidates = [
						off
						for row, off in rows
						if off.get("led_package") == package
						and (not row.get("lens_appearance") or row["lens_appearance"] == lens)
					]
					matched = [off for off in candidates if off.get("cct") == cct]
					if not matched and multi:
						matched = candidates
					by_output = {}
					for off in matched:
						level = data["output_levels"].get(off.get("output_level"))
						if not level or level.get("value") in (None, ""):
							continue
						closest = _closest_level(float(level["value"]) * transmission * strips[0], levels)
						if closest:
							by_output.setdefault(int(float(closest["value"])), []).append(
								{"output_value_lm_ft": float(level["value"]), "offering": off}
							)
					if by_output:
						tapes = [
							linear_tape(
								output,
								closest_tape(candidates, output, transmission, strips=strips[0])["offering"],
								data.get("tape_specs") or {},
								strips,
							)
							for output, candidates in sorted(by_output.items())
						]
						combos.append(
							_compact(
								{
									"led_package": package,
									"environment": environment,
									"cct": cct,
									"lens": lens,
									"outputs": sorted(by_output),
									"tapes": [tape for tape in tapes if tape],
								}
							)
						)
	if not combos:
		return None

	def used(key, values):
		seen = {combo[key] for combo in combos}
		return [value for value in values if value in seen]

	env_labels = {row["name"]: row.get("label") for row in data["environments"]}
	cct_labels = {row["name"]: row.get("label") for row in cct_rows}
	mountings, mount_default = allowed_values("Mounting Method", "mounting_method")
	finishes, finish_default = allowed_values("Finish", "finish")
	feed_types, feed_default = allowed_values("Power Feed Type", "power_feed_type")
	lens_entries = []
	for lens in used("lens", lenses):
		row = data["lenses"].get(lens) or {}
		lens_entries.append(
			{
				"value": lens,
				"label": row.get("label") or lens,
				"transmission_pct": round(transmission_fraction(row.get("transmission")) * 100, 1),
			}
		)
	return {
		"led_packages": _entries(used("led_package", packages)),
		"environments": _entries(used("environment", environments), env_labels),
		"ccts": _entries(
			[row["name"] for row in cct_rows if row["name"] in {c["cct"] for c in combos}], cct_labels
		),
		"lenses": lens_entries,
		"combos": combos,
		"mountings": _entries(mountings or [row["name"] for row in data["mountings"]]),
		"finishes": _entries(
			finishes or [row["name"] for row in data["finishes"]],
			{row["name"]: row.get("finish_name") for row in data["finishes"]},
		),
		"feed_types": _entries(feed_types or [row["name"] for row in data["feed_types"]]),
		"feed_directions": _entries(data["feed_directions"] or list(DEFAULT_FEED_DIRECTIONS)),
		"defaults": _compact(
			{
				"environment": env_default,
				"lens": lens_default,
				"mounting": mount_default,
				"finish": finish_default,
				"feed_type": feed_default,
			}
		),
	}


def fixture_template(template, linear=None, children=None):
	from illumenate_lighting.illumenate_lighting.api import tape_strips

	strips = tape_strips.strip_setup(template)
	return _compact(
		{
			"family": "Linear Fixture",
			"code": template["name"],
			"name": template.get("template_name") or template["name"],
			"status": template.get("product_status"),
			"profile": template.get("default_profile_spec"),
			"stock_length_in": _inches(template.get("default_profile_stock_len_mm")),
			"max_assembled_in": _inches(template.get("assembled_max_len_mm")),
			"min_bend_radius_in": bend_radius_in(None, template),
			"leader_allowance_in": _inches(template.get("leader_allowance_mm_per_fixture")),
			# Per side, for the toolkit's lit-length estimate (the configurator's default when unmapped).
			"endcap_allowance_in": _inches(
				((linear or {}).get("endcap_allowance_mm") or {}).get(template["name"])
			),
			# Parallel tape strips in the extrusion (absent for one strip, as before).
			"tape_strips": strips[0] if strips[0] > 1 else None,
			"strip_feed_mode": strips[1],
			"linear": linear_options(template["name"], linear, strips) if linear else None,
			**template_meta(template, children),
		}
	)


def kit_options(template, data, tape_codes=None):
	"""The kit configurator's choices for one kit template, precomputed for AutoCAD, or ``None``.

	Mirrors ``extrusion_kit_configurator``: the candidates of each type are the template's active allowed
	options (every attribute record when it lists none). A **finish** is offered when an active profile map
	resolves it and its endcap colour (``ilL-Rel-Finish Endcap Color``) has both a Solid and a Feed-Through
	endcap map for the kit; a **lens** when an active lens map resolves it; a **mounting** when the method
	needs no accessory or an active mounting map resolves it. Every value needs its attribute's part number
	code, and the kit its profile family code (``_build_kit_part_number``). ``data`` holds rows already
	filtered to active maps with enabled Items (:func:`load_kits`). ``tape_codes`` is ``{tape template
	name: (family, code)}`` of the tape templates this catalog exports: ``tapes`` lists the template's
	compatible tapes among them (``tapes_verified``), and is left out when it lists none.
	"""
	from illumenate_lighting.illumenate_lighting.api.tape_selection import transmission_fraction

	name = template["name"]
	if not str(template.get("default_profile_family") or "").strip():
		return None
	allowed = [row for row in (data.get("options") or {}).get(name) or [] if row.get("is_active", 1)]
	codes = data.get("codes") or {}
	attributes = data.get("attributes") or {}

	def candidates(option_type):
		key, _doctype = KIT_OPTIONS[option_type]
		values, default = [], None
		for row in allowed:
			value = row.get(key)
			if row.get("option_type") != option_type or not value:
				continue
			if value not in values:
				values.append(value)
			if row.get("is_default") and default is None:
				default = value
		if not values:
			values = list(attributes.get(key) or [])
		values = [value for value in values if (codes.get(key) or {}).get(value)]
		return sorted(values), default

	def maps(kind, key):
		found = {}
		for row in (data.get(kind) or {}).get(name) or []:
			if row.get(key):
				found.setdefault(row[key], row)
		return found

	profiles = maps("profile_maps", "finish")
	lenses = maps("lens_maps", "lens_appearance")
	mounts = maps("mounting_maps", "mounting_method")
	endcaps = {}
	for row in (data.get("endcap_maps") or {}).get(name) or []:
		endcaps.setdefault(row.get("endcap_color"), set()).add(row.get("endcap_type"))
	colors = data.get("endcap_colors") or {}
	no_accessory = set(data.get("no_accessory") or [])
	transmissions = data.get("transmissions") or {}

	finish_values, finish_default = candidates("Finish")
	finishes = []
	for value in finish_values:
		color = colors.get(value)
		if value in profiles and color and {"Solid", "Feed-Through"} <= endcaps.get(color, set()):
			finishes.append(
				_compact(
					{
						"value": value,
						"label": value,
						"profile": profiles[value].get("profile_spec"),
						"endcap_color": color,
					}
				)
			)
	lens_values, lens_default = candidates("Lens Appearance")
	lens_entries = []
	for value in lens_values:
		if value in lenses:
			lens_entries.append(
				_compact(
					{
						"value": value,
						"label": value,
						"transmission_pct": round(transmission_fraction(transmissions.get(value)) * 100, 1),
						"lens_spec": lenses[value].get("lens_spec"),
					}
				)
			)
	mount_values, mount_default = candidates("Mounting Method")
	mountings = [
		{"value": value, "label": value, "no_accessory": value in no_accessory}
		for value in mount_values
		if value in no_accessory or value in mounts
	]
	if not (finishes and lens_entries and mountings):
		return None

	def kept(default, entries):
		return default if default in {entry["value"] for entry in entries} else None

	tapes, verified = [], False
	listed = (data.get("tapes") or {}).get(name) or []
	if listed:
		verified = True
		default_seen = False
		for row in listed:
			family, code = (tape_codes or {}).get(row.get("tape_template")) or (None, None)
			if family not in KIT_TAPE_FAMILIES or any(item["template"] == code for item in tapes):
				continue
			default = bool(row.get("is_default")) and not default_seen
			default_seen = default_seen or default
			tapes.append(_compact({"family": family, "template": code, "default": default or None}))
		tapes.sort(key=lambda item: (not item.get("default"), item["template"]))
	return _compact(
		{
			"finishes": finishes,
			"lenses": lens_entries,
			"mountings": mountings,
			"defaults": _compact(
				{
					"finish": kept(finish_default, finishes),
					"lens_appearance": kept(lens_default, lens_entries),
					"mounting_method": kept(mount_default, mountings),
				}
			)
			or None,
			"per_kit": {
				"profiles": 1,
				"lenses": 1,
				"solid_endcaps": int(_num(template.get("solid_endcap_qty")) or 0),
				"feed_endcaps": int(_num(template.get("feed_through_endcap_qty")) or 0),
				"mounting_accessories": int(_num(template.get("mounting_accessory_qty")) or 0),
			},
			"tapes": tapes or None,
			"tapes_verified": verified and bool(tapes),
		}
	)


def kit_template(template, kits=None, tape_codes=None):
	return _compact(
		{
			"family": "Extrusion Kit",
			"code": template["name"],
			"name": template.get("template_name") or template["name"],
			"status": template.get("product_status"),
			"profile": template.get("default_profile_spec"),
			"profile_family": template.get("default_profile_family"),
			"stock_length_in": _inches(template.get("profile_stock_length_mm")),
			"lens_stock_length_in": _inches(template.get("lens_stock_length_mm")),
			"kit": kit_options(template, kits, tape_codes) if kits else None,
			**template_meta(template),
		}
	)


def design_items(snapshot):
	"""Drivers, controllers and wires from the designer snapshot, trimmed to what CAD tags show."""
	drivers, controllers = [], []
	for item in (snapshot or {}).get("items") or []:
		specs = item.get("specs") or {}
		kind = specs.get("kind")
		if kind in ("psu", "driver"):
			outputs = specs.get("outputs") or []
			drivers.append(
				_compact(
					{
						"id": item["id"],
						"code": item.get("erpItemCode"),
						"model": item.get("model"),
						"kind": kind,
						"output_v": specs.get("outputV"),
						"rated_w": specs.get("ratedW"),
						"outputs": len(outputs) or None,
						"per_output_w": outputs[0].get("maxW") if outputs else None,
						"class2": bool(outputs and all(output.get("class2") for output in outputs)),
						"usable_load_factor": specs.get("usableLoadFactor"),
						"dimming": specs.get("dimming"),
					}
				)
			)
		elif kind in ("controller", "decoder") or (
			kind == "incomplete" and specs.get("intendedKind") in ("controller", "decoder")
		):
			# Controls the designer marks incomplete (no terminal sizes on the datasheet, a PoE unit with no input
			# range) can still be placed in CAD: the drawing needs ports and protocols, not terminals. They are
			# flagged with what is missing; the System Designer still refuses them until the data is entered.
			missing = None
			if kind == "incomplete":
				kind, missing = specs["intendedKind"], specs.get("missingFields") or []
				specs = specs.get("available") or {}
			controllers.append(
				_compact(
					{
						"id": item["id"],
						"code": item.get("erpItemCode"),
						"model": item.get("model"),
						"category": item.get("category"),
						"kind": kind,
						"incomplete": True if missing is not None else None,
						"missing": missing or None,
						"protocol_in": specs.get("protocolIn"),
						"protocol_out": specs.get("protocolOut"),
						# Controls in v1 (PRD question 7): what ILCTRL, ILZONE and ILCHECK need.
						"ports": [
							_compact(
								{
									"name": port.get("name"),
									"direction": port.get("direction"),
									"protocol": port.get("protocol"),
									"max_devices": port.get("maxDevices"),
								}
							)
							for port in specs.get("ports") or []
						]
						or None,
						"channels": specs.get("channels"),
						"dmx_footprint": specs.get("dmxFootprint"),
						"max_w_per_channel": specs.get("maxWPerChannel"),
						"max_w_total": specs.get("maxWTotal"),
						"max_universes": specs.get("maxUniverses"),
						"max_pixels": specs.get("maxPixels"),
						"max_data_length_ft": specs.get("maxDataLengthFt"),
						"receives_dmx": item.get("category") in ("dmx-decoder", "dmx-0-10v-converter")
						or None,
					}
				)
			)
	wires = [
		_compact(
			{
				"id": wire["id"],
				"code": wire.get("erpItemCode"),
				"name": wire.get("name"),
				"category": wire.get("category"),
				"awg": next((row.get("awg") for row in wire.get("conductors") or [] if row.get("awg")), None),
				"verify": bool(wire.get("verify")),
			}
		)
		for wire in (snapshot or {}).get("wires") or []
	]
	return drivers, controllers, wires


def style_row(preset, request):
	"""A run style from a configuration preset (``request`` already re-checked and price-free)."""
	return _compact(
		{
			"id": f"preset:{preset['name']}",
			"code": preset.get("cad_code"),
			"label": preset.get("label"),
			"family": request.get("family") or preset.get("family"),
			"template": request.get("template") or preset.get("template"),
			"selections": request.get("selections") or {},
			"segments": request.get("segments"),
			"tape": request.get("tape")
			if (request.get("family") or preset.get("family")) == "Extrusion Kit"
			else None,
			"shared": bool(preset.get("shared_with_company")),
			"scope": "global"
			if preset.get("is_global")
			else "company"
			if preset.get("shared_with_company")
			else "mine",
		}
	)


# Who downloaded it and when, and what only that user sees: left out of the catalog hash, so one snapshot
# hashes the same for every user (the toolkit's staleness check compares hashes).
PER_USER_KEYS = ("hash", "generated_at", "styles", "library_types")


def body_hash(payload):
	"""Hash of the catalog content (everything but who downloaded it and when)."""
	body = {key: value for key, value in payload.items() if key not in PER_USER_KEYS}
	return hashlib.sha256(catalog.payload_json(body).encode("utf-8")).hexdigest()


def build_payload(data):
	"""Pure: the ``cad-catalog/1`` document from loaded rows (see :func:`load_data`)."""
	specs = {spec["name"]: spec for spec in data["tapes"]}
	children = data.get("template_children") or {}
	templates, tape_codes = [], {}
	for template in data["tape_templates"]:
		row = tape_template(
			template,
			data["allowed_specs"].get(template["name"], []),
			data["allowed_options"].get(template["name"], []),
			specs,
			data["offerings"],
			data["voltages"],
			(children.get(TAPE_TEMPLATE) or {}).get(template["name"]),
		)
		templates.append(row)
		if row.get("variants"):
			# A kit can only hold a tape the drafter can draw: one with at least one variant.
			tape_codes[template["name"]] = (row["family"], row["code"])
	drivers, controllers, wires = design_items(data.get("snapshot"))
	payload = {
		"schema": SCHEMA,
		"snapshot_hash": data["snapshot_hash"],
		"generated_at": data.get("generated_at"),
		"engine_contract": catalog.ENGINE_CONTRACT_VERSION,
		"code_tables_version": catalog.CODE_TABLES_VERSION,
		"units": "in",
		"settings": {
			**{key: data["settings"].get(key) for key in SETTINGS_KEYS},
			"max_watts_per_run": CONFIGURATOR_MAX_WATTS_PER_RUN,
			"stale_days": STALE_DAYS,
			# Oldest toolkit the import accepts (WP 1.4); ILCATALOG warns when the toolkit is older.
			**(
				{"min_toolkit_version": data["min_toolkit_version"]}
				if data.get("min_toolkit_version")
				else {}
			),
		},
		"templates": sorted(templates, key=lambda row: (row["family"], row["code"])),
		"fixture_templates": sorted(
			(
				fixture_template(
					row, data.get("linear"), (children.get(FIXTURE_TEMPLATE) or {}).get(row["name"])
				)
				for row in data["fixture_templates"]
			),
			key=lambda row: row["code"],
		),
		"kit_templates": sorted(
			(kit_template(row, data.get("kits"), tape_codes) for row in data["kit_templates"]),
			key=lambda row: row["code"],
		),
		"profiles": sorted((profile_row(row) for row in data["profiles"]), key=lambda row: row["code"]),
		"drivers": sorted(drivers, key=lambda row: row["id"]),
		"controllers": sorted(controllers, key=lambda row: row["id"]),
		"wires": sorted(wires, key=lambda row: row["id"]),
		"styles": sorted(data.get("styles") or [], key=lambda row: (row.get("label") or "").lower()),
		"features": list(FEATURES),
	}
	if "dimming_protocols" in data:
		# The portal's dimming protocol names: ILTYPE offers them for a fixture type's dimming.
		payload["dimming_protocols"] = sorted(
			{str(name) for name in data.get("dimming_protocols") or [] if name}
		)
	if "library_types" in data:
		payload["library_types"] = sorted(
			data.get("library_types") or [], key=lambda row: (row.get("code") or "", row.get("id") or "")
		)
	payload["hash"] = body_hash(payload)
	found = forbidden_keys(payload)
	if found:
		raise ValueError(f"CAD catalog carries forbidden keys: {', '.join(sorted(found))}")
	return payload


def forbidden_keys(value):
	"""Every price or cost key at any depth (D6), including keys inside run style selections."""
	found = set()
	if isinstance(value, dict):
		for key, child in value.items():
			if (
				str(key).lower() in CAD_FORBIDDEN_KEYS
				or "price" in str(key).lower()
				or "cost" in str(key).lower()
			):
				found.add(key)
			found |= forbidden_keys(child)
	elif isinstance(value, list):
		for child in value:
			found |= forbidden_keys(child)
	return found


def template_index(payload):
	"""``{(family, code)}`` of every template a catalog offers, for the import's staleness check."""
	index = {(row["family"], row["code"]) for row in payload.get("templates") or []}
	index |= {("Linear Fixture", row["code"]) for row in payload.get("fixture_templates") or []}
	index |= {("Extrusion Kit", row["code"]) for row in payload.get("kit_templates") or []}
	return index


# --- Database ----------------------------------------------------------------------------------


def _present(doctype, fields):
	"""Fields that exist on the site (the live-only field guard: new fields arrive by migration)."""
	return [field for field in fields if frappe.db.has_column(doctype, field)]


def _children(doctype, parenttype, parents, fields):
	rows = {}
	if not parents:
		return rows
	for row in frappe.get_all(
		doctype,
		filters={"parenttype": parenttype, "parent": ["in", parents]},
		fields=["parent", *fields],
		order_by="idx asc",
		ignore_permissions=True,
	):
		rows.setdefault(row["parent"], []).append(row)
	return rows


def load_styles(user=None):
	"""The user's usable presets as run styles; unusable presets and presets switched off for CAD
	(``cad_enabled`` 0; missing means on, for sites not migrated yet) are left out.

	Their own presets, their company's shared ones, then the global ones (staff-made, for everyone). A
	global preset whose drawing code their own or their company's presets already use is listed without
	its code: the company's own code wins for its users (O4)."""
	from illumenate_lighting.illumenate_lighting.portal import presets, site_flags
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	if not site_flags.presets_enabled() or not frappe.db.exists("DocType", PRESET):
		return []
	actor = get_actor(user)
	fields = [
		"name",
		"label",
		"user",
		"customer",
		"shared_with_company",
		"family",
		"template",
		"request_json",
		*_present(PRESET, ["cad_code", "cad_enabled", "is_global"]),
	]
	rows = {row.name: row for row in frappe.get_all(PRESET, filters={"user": actor.user}, fields=fields)}
	if actor.customer and not actor.is_internal:
		for row in frappe.get_all(
			PRESET, filters={"customer": actor.customer, "shared_with_company": 1}, fields=fields
		):
			rows.setdefault(row.name, row)
	if "is_global" in fields:
		taken = {row.get("cad_code") for row in rows.values() if row.get("cad_code")}
		for row in frappe.get_all(PRESET, filters={"is_global": 1}, fields=fields) or []:
			if row.name in rows:
				continue
			if row.get("cad_code") in taken:
				row = type(row)({**row, "cad_code": None})
			rows[row["name"]] = row
	styles = []
	for row in rows.values():
		if not presets.is_cad_enabled(row.get("cad_enabled")):
			continue
		try:
			stored = json.loads(row.request_json or "{}")
		except ValueError:
			continue
		if not isinstance(stored, dict):
			continue
		request, _problems = presets.revalidate(stored)
		if request is not None:
			styles.append(style_row(row, request))
	return styles


def load_library_types(user=None):
	"""The user's drawable fixture type library entries (``portal.fixture_types.catalog_rows``)."""
	from illumenate_lighting.illumenate_lighting.portal import fixture_types

	return fixture_types.catalog_rows(user)


def _attribute_rows(doctype, fields, order_by="name asc"):
	"""An attribute doctype's records; active ones only when it has ``is_active`` (as the engine does)."""
	active = frappe.db.has_column(doctype, "is_active")
	return frappe.get_all(
		doctype,
		filters={"is_active": 1} if active else {},
		fields=["name", *_present(doctype, fields)],
		order_by=order_by,
		ignore_permissions=True,
	)


def endcap_allowances(template_names):
	"""``{template: mm per side}``: the smallest allowance of the endcap styles mapped to each linear
	template (the most lit tape, so the watts hint does not run low). Unmapped templates are left out."""
	maps = {}
	if not template_names:
		return maps
	rows = frappe.get_all(
		"ilL-Rel-Endcap-Map",
		filters={"fixture_template": ["in", list(template_names)], "is_active": 1},
		fields=["fixture_template", "endcap_style"],
		ignore_permissions=True,
	)
	styles = sorted({row["endcap_style"] for row in rows if row.get("endcap_style")})
	allowance = {}
	if styles:
		for row in frappe.get_all(
			"ilL-Attribute-Endcap Style",
			filters={"name": ["in", styles]},
			fields=["name", "allowance_mm_per_side"],
			ignore_permissions=True,
		):
			allowance[row["name"]] = _num(row.get("allowance_mm_per_side")) or 0.0
	for row in rows:
		value = allowance.get(row.get("endcap_style"))
		if value is None:
			continue
		template = row["fixture_template"]
		maps[template] = min(maps.get(template, value), value)
	return maps


def load_linear(template_names):
	"""The rows :func:`linear_options` reads for the linear fixture templates ``template_names``."""
	from illumenate_lighting.illumenate_lighting.api.item_availability import disabled_tape_offerings

	options = _children(
		"ilL-Child-Template-Allowed-Option",
		FIXTURE_TEMPLATE,
		template_names,
		[
			"option_type",
			"finish",
			"lens_appearance",
			"mounting_method",
			"power_feed_type",
			"environment_rating",
			"is_default",
			"is_active",
		],
	)
	tape_rows = _children(
		"ilL-Child-Template-Allowed-TapeOffering",
		FIXTURE_TEMPLATE,
		template_names,
		["tape_offering", "environment_rating", "lens_appearance", "is_default"],
	)
	names = sorted(
		{row["tape_offering"] for rows in tape_rows.values() for row in rows if row.get("tape_offering")}
	)
	off = disabled_tape_offerings(names)
	offerings = {}
	if names:
		for row in frappe.get_all(
			OFFERING,
			filters={"name": ["in", names], "is_active": 1},
			fields=[
				"name",
				"led_package",
				"cct",
				"output_level",
				"tape_spec",
				"watts_per_ft_override",
				"cut_increment_mm_override",
			],
			ignore_permissions=True,
		):
			if row["name"] not in off:
				offerings[row["name"]] = row
	spec_names = sorted({row["tape_spec"] for row in offerings.values() if row.get("tape_spec")})
	tape_specs = {}
	if spec_names:
		for row in frappe.get_all(
			TAPE,
			filters={"name": ["in", spec_names]},
			fields=[
				"name",
				"watts_per_foot",
				"cut_increment_mm",
				"is_free_cutting",
				"voltage_drop_max_run_length_ft",
			],
			ignore_permissions=True,
		):
			tape_specs[row["name"]] = row
	packages = sorted({row["led_package"] for row in offerings.values() if row.get("led_package")})
	led_packages = {}
	if packages:
		for row in frappe.get_all(
			"ilL-Attribute-LED Package",
			filters={"name": ["in", packages]},
			fields=["name", "spectrum_type"],
			ignore_permissions=True,
		):
			led_packages[row["name"]] = {"spectrum_type": row.get("spectrum_type"), "ccts": []}
		for parent, rows in _children(
			"ilL-Child-LED Package CCT", "ilL-Attribute-LED Package", packages, ["cct"]
		).items():
			if parent in led_packages:
				led_packages[parent]["ccts"] = [row["cct"] for row in rows if row.get("cct")]
	feed_directions = []
	if frappe.db.exists("DocType", "ilL-Attribute-Feed-Direction"):
		feed_directions = [
			row["direction_name"]
			for row in frappe.get_all(
				"ilL-Attribute-Feed-Direction",
				filters={"is_active": 1},
				fields=["direction_name"],
				order_by="direction_name asc",
				ignore_permissions=True,
			)
			if row.get("direction_name")
		]
	return {
		"options": options,
		"tape_rows": tape_rows,
		"offerings": offerings,
		"tape_specs": tape_specs,
		"endcap_allowance_mm": endcap_allowances(template_names),
		"led_packages": led_packages,
		"output_levels": {
			row["name"]: row
			for row in frappe.get_all(
				"ilL-Attribute-Output Level",
				fields=["name", "value", "is_fixture_level"],
				ignore_permissions=True,
			)
		},
		"ccts": frappe.get_all(
			"ilL-Attribute-CCT",
			fields=["name", "label", "kelvin", "sort_order", "is_active"],
			order_by="sort_order asc, kelvin asc",
			ignore_permissions=True,
		),
		"lenses": {
			row["name"]: row
			for row in _attribute_rows("ilL-Attribute-Lens Appearance", ["label", "transmission"])
		},
		"environments": _attribute_rows("ilL-Attribute-Environment Rating", ["label"]),
		"mountings": _attribute_rows("ilL-Attribute-Mounting Method", []),
		"finishes": _attribute_rows("ilL-Attribute-Finish", ["finish_name"]),
		"feed_types": _attribute_rows("ilL-Attribute-Power Feed Type", []),
		"feed_directions": feed_directions,
	}


KIT_MAPS = {
	"profile_maps": ("ilL-Rel-Kit-Profile-Map", ["finish", "profile_spec", "profile_item"], "profile_item"),
	"lens_maps": ("ilL-Rel-Kit-Lens-Map", ["lens_appearance", "lens_spec", "lens_item"], "lens_item"),
	"mounting_maps": (
		"ilL-Rel-Kit-Mounting-Map",
		["mounting_method", "accessory_spec", "accessory_item"],
		"accessory_item",
	),
	"endcap_maps": ("ilL-Rel-Kit-Endcap-Map", ["endcap_color", "endcap_type", "endcap_item"], "endcap_item"),
}
KIT_COMPATIBLE_TAPE = "ilL-Child-Kit-Compatible-Tape"
FINISH_ENDCAP_COLOR = "ilL-Rel-Finish Endcap Color"


def load_kits(template_names):
	"""The rows :func:`kit_options` reads for the kit templates ``template_names``.

	Maps are active rows whose Item is enabled (``item_availability.enabled_rows``, one query per map
	doctype), first row per value in name order, as the kit configurator resolves them.
	"""
	from illumenate_lighting.illumenate_lighting.api.item_availability import enabled_rows
	from illumenate_lighting.illumenate_lighting.api.mounting_accessory import methods_without_accessory

	if not template_names:
		return {}
	data = {
		"options": _children(
			"ilL-Child-Kit-Allowed-Option",
			KIT_TEMPLATE,
			template_names,
			["option_type", "finish", "lens_appearance", "mounting_method", "is_default", "is_active"],
		)
	}
	for kind, (doctype, fields, item_field) in KIT_MAPS.items():
		grouped = {}
		if frappe.db.exists("DocType", doctype):
			rows = frappe.get_all(
				doctype,
				filters={"kit_template": ["in", list(template_names)], "is_active": 1},
				fields=["name", "kit_template", *fields],
				order_by="name asc",
				ignore_permissions=True,
			)
			for row in enabled_rows(rows, item_field):
				grouped.setdefault(row["kit_template"], []).append(row)
		data[kind] = grouped
	colors = {}
	if frappe.db.exists("DocType", FINISH_ENDCAP_COLOR):
		for row in frappe.get_all(
			FINISH_ENDCAP_COLOR,
			filters={"is_active": 1},
			fields=["finish", "endcap_color"],
			order_by="is_default desc, modified desc",
			ignore_permissions=True,
		):
			if row.get("finish") and row.get("endcap_color"):
				colors.setdefault(row["finish"], row["endcap_color"])
	data["endcap_colors"] = colors
	attributes, codes = {}, {}
	for key, doctype in KIT_OPTIONS.values():
		rows = frappe.get_all(
			doctype,
			fields=["name", *_present(doctype, ["code"])],
			order_by="name asc",
			ignore_permissions=True,
		)
		attributes[key] = [row["name"] for row in rows]
		codes[key] = {row["name"]: str(row.get("code") or "").strip() for row in rows}
	data["attributes"] = attributes
	data["codes"] = codes
	data["no_accessory"] = sorted(methods_without_accessory(attributes["mounting_method"]))
	data["transmissions"] = {
		row["name"]: row.get("transmission")
		for row in _attribute_rows("ilL-Attribute-Lens Appearance", ["transmission"])
	}
	data["tapes"] = (
		_children(KIT_COMPATIBLE_TAPE, KIT_TEMPLATE, template_names, ["tape_template", "is_default"])
		if frappe.db.exists("DocType", KIT_COMPATIBLE_TAPE)
		else {}
	)
	return data


def template_children(doctype, names):
	"""``{name: {"feed_lengths": rows, "psus": rows}}`` for :func:`template_meta`."""
	result = {}
	for key, child, fields in (
		("feed_lengths", "ilL-Child-Webflow-Feed-Length", ["label", "code", "display_order", "idx"]),
		("psus", "ilL-Child-Comp-Power", ["part_number"]),
	):
		if not frappe.db.exists("DocType", child):
			continue
		for parent, rows in _children(child, doctype, names, fields).items():
			result.setdefault(parent, {})[key] = rows
	return result


def cad_filters(doctype, staff):
	"""The templates offered to this user that are not marked ``exclude_from_cad`` (O3)."""
	from illumenate_lighting.illumenate_lighting.portal_listing import template_filters

	filters = template_filters(staff, is_active=1)
	if frappe.db.has_column(doctype, "exclude_from_cad"):
		filters["exclude_from_cad"] = ["!=", 1]
	if doctype == "ilL-Fixture-Template" and frappe.db.has_column(doctype, "build_type"):
		# A Pre-Assembled (vendor-built) fixture has no profile to draw and is not built to length
		# from a drawing; it joins the CAD catalog with its own symbols later (PDR WP9).
		filters["build_type"] = ["!=", "Pre-Assembled"]
	return filters


META_FIELDS = (
	"series",
	"spec_sheet_public_url",
	"min_length_mm",
	"max_length_mm",
	"length_increment_mm",
	"minimum_top_bend_diameter_mm",
	"modified",
)


def load_data(staff, user=None):
	from illumenate_lighting.illumenate_lighting.portal import site_flags
	from illumenate_lighting.illumenate_lighting.system_design import readiness
	from illumenate_lighting.illumenate_lighting.system_design.settings import settings

	tape_templates = frappe.get_all(
		TAPE_TEMPLATE,
		filters=cad_filters(TAPE_TEMPLATE, staff),
		fields=[
			"name",
			"template_code",
			"template_name",
			"product_category",
			"product_status",
			"is_free_cutting",
			"default_tape_spec",
			"leader_allowance_mm_per_fixture",
			"minimum_side_bend_diameter_mm",
			*_present(TAPE_TEMPLATE, META_FIELDS),
		],
		order_by="template_code asc",
		ignore_permissions=True,
	)
	names = [row["name"] for row in tape_templates]
	allowed_specs = _children(
		"ilL-Child-Tape-Neon-Allowed-Spec",
		TAPE_TEMPLATE,
		names,
		["tape_spec", "environment_rating", "is_default"],
	)
	option_fields = sorted({field for field, _key, _label in TAPE_OPTIONS.values()})
	allowed_options = _children(
		"ilL-Child-Tape-Neon-Allowed-Option",
		TAPE_TEMPLATE,
		names,
		["option_type", "is_default", "is_active", *option_fields],
	)
	spec_names = {row["tape_spec"] for rows in allowed_specs.values() for row in rows if row.get("tape_spec")}
	spec_names |= {row["default_tape_spec"] for row in tape_templates if row.get("default_tape_spec")}
	tapes = []
	if spec_names:
		tapes = frappe.get_all(
			TAPE,
			filters={"name": ["in", sorted(spec_names)]},
			fields=[
				*readiness.TAPE_FIELDS,
				"tape_width_mm",
				*_present(TAPE, readiness.OPTIONAL_TAPE_FIELDS),
			],
			ignore_permissions=True,
		)
	offerings = {}
	if tapes:
		for row in frappe.get_all(
			OFFERING,
			filters={"is_active": 1, "tape_spec": ["in", [spec["name"] for spec in tapes]]},
			fields=[
				"name",
				"tape_spec",
				"cct",
				"output_level",
				"watts_per_ft_override",
				"cut_increment_mm_override",
			],
			order_by="name asc",
			ignore_permissions=True,
		):
			offerings.setdefault(row["tape_spec"], []).append(row)
	fixture_templates = frappe.get_all(
		FIXTURE_TEMPLATE,
		filters=cad_filters(FIXTURE_TEMPLATE, staff),
		fields=[
			"name",
			"template_name",
			"product_status",
			"default_profile_spec",
			"default_profile_stock_len_mm",
			"assembled_max_len_mm",
			"minimum_side_bend_diameter_mm",
			*_present(
				FIXTURE_TEMPLATE,
				("leader_allowance_mm_per_fixture", "tape_strip_count", "tape_strip_feed_mode", *META_FIELDS),
			),
		],
		ignore_permissions=True,
	)
	linear = load_linear([row["name"] for row in fixture_templates])
	kit_templates = frappe.get_all(
		KIT_TEMPLATE,
		filters=cad_filters(KIT_TEMPLATE, staff),
		fields=[
			"name",
			"template_name",
			"product_status",
			"default_profile_spec",
			"profile_stock_length_mm",
			*_present(
				KIT_TEMPLATE,
				(
					"default_profile_family",
					"lens_stock_length_mm",
					"solid_endcap_qty",
					"feed_through_endcap_qty",
					"mounting_accessory_qty",
					*META_FIELDS,
				),
			),
		],
		ignore_permissions=True,
	)
	profiles = frappe.get_all(
		PROFILE,
		filters={"is_active": 1},
		fields=[
			"name",
			"item",
			"family",
			"width_mm",
			"height_mm",
			"stock_length_mm",
			"max_assembled_length_mm",
			"cross_section_json",
			*_present(PROFILE, ("is_curve_capable", "max_w_per_ft")),
		],
		ignore_permissions=True,
	)
	environments = _children(
		"ilL-Child-Profile Environment", PROFILE, [row["name"] for row in profiles], ["environment_rating"]
	)
	for row in profiles:
		row["environments"] = [
			item["environment_rating"]
			for item in environments.get(row["name"]) or []
			if item.get("environment_rating")
		]
	snapshot_hash = catalog.current_snapshot_hash()
	return {
		"snapshot_hash": snapshot_hash,
		"snapshot": catalog.get_snapshot(snapshot_hash),
		"generated_at": str(frappe.utils.now_datetime()),
		"settings": settings(),
		"min_toolkit_version": site_flags.cad_min_versions().get("autocad"),
		"voltages": readiness.voltages(),
		"tape_templates": tape_templates,
		"allowed_specs": allowed_specs,
		"allowed_options": allowed_options,
		"tapes": tapes,
		"offerings": offerings,
		"fixture_templates": fixture_templates,
		"linear": linear,
		"kit_templates": kit_templates,
		"kits": load_kits([row["name"] for row in kit_templates]),
		"template_children": {
			TAPE_TEMPLATE: template_children(TAPE_TEMPLATE, names),
			FIXTURE_TEMPLATE: template_children(FIXTURE_TEMPLATE, [row["name"] for row in fixture_templates]),
		},
		"profiles": profiles,
		"styles": load_styles(user),
		"library_types": load_library_types(user),
		"dimming_protocols": frappe.get_all("ilL-Attribute-Dimming Protocol", pluck="name"),
	}


def cad_catalog(user=None):
	"""The ``cad-catalog/1`` document for ``user`` (templates they are offered, their run styles)."""
	from illumenate_lighting.illumenate_lighting.portal_listing import sees_internal

	user = user or frappe.session.user
	return build_payload(load_data(sees_internal(user), user))


def filename(payload):
	return f"illumenate_catalog_{payload['hash'][:8]}.json"
