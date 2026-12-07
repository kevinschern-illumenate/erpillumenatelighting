# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""What the CAD catalog's templates are still missing before AutoCAD can use all of them (CAD catalog plan WP7).

Missing template data does not stop the catalog: it quietly turns features off (no tape width, so the
"tape wider than the profile" check never fires; no kit maps, so a kit cannot be drawn). This walks the
staff catalog (``cad_catalog.build_payload`` on staff data: every offered status) and the rows it was built
from, and lists each gap as ``{doctype, template, family, severity, field, problem, fix}``:

- tape and neon templates with no drawable variant (error), and variants without tape width, bend radius or
  cut increment (warning: CAD cannot check the profile fit, the bend or snap cuts);
- linear fixture templates with no buildable combination (error) or no side bend diameter (info);
- extrusion kit templates whose finishes, lenses or mountings cannot be resolved, with why (error), and kits
  listing no compatible tape (warning);
- profiles the linear and kit templates draw that are missing from the catalog (error), or have no width
  (warning), no thermal limit (info) or no cross-section outline (info);
- controls the System Designer flags incomplete (info), and templates marked Exclude from CAD catalog (info).

Pure: :func:`readiness` takes the payload and loaded rows; the Desk report (``CAD Catalog Readiness``) loads them.
"""

TAPE_TEMPLATE = "ilL-Tape-Neon-Template"
FIXTURE_TEMPLATE = "ilL-Fixture-Template"
KIT_TEMPLATE = "ilL-Extrusion-Kit-Template"
PROFILE = "ilL-Spec-Profile"
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
KIT_OPTIONS = (
	("Finish", "finish", "finishes", "profile"),
	("Lens Appearance", "lens_appearance", "lenses", "lens"),
	("Mounting Method", "mounting_method", "mountings", "mounting"),
)


def _row(doctype, template, family, severity, field, problem, fix):
	return {
		"doctype": doctype,
		"template": template,
		"family": family,
		"severity": severity,
		"field": field,
		"problem": problem,
		"fix": fix,
	}


def _names(values, limit=6):
	values = sorted({str(value) for value in values if value})
	text = ", ".join(values[:limit])
	return text + (f" and {len(values) - limit} more" if len(values) > limit else "")


def _tape_rows(template, names):
	rows = []
	code, family = template.get("code"), template.get("family")
	doctype_name = names.get(code, code)
	variants = template.get("variants") or []
	if not variants:
		return [
			_row(
				TAPE_TEMPLATE,
				doctype_name,
				family,
				"error",
				"allowed_tape_specs",
				"No drawable variant: no allowed tape spec has an active offering",
				"Add allowed tape specs whose offerings are active, or exclude the template from CAD",
			)
		]
	checks = (
		(
			"width_in",
			"tape_width_mm (tape spec)",
			"warning",
			"no tape width",
			"AutoCAD cannot check the tape fits a profile",
		),
		(
			"min_bend_radius_in",
			"min_bend_radius_mm (tape spec)",
			"warning",
			"no bend radius",
			"AutoCAD cannot check bends (set the spec's bend radius or the template's side bend diameter)",
		),
	)
	for key, field, severity, what, why in checks:
		missing = [variant for variant in variants if variant.get(key) in (None, "")]
		if missing:
			rows.append(
				_row(
					TAPE_TEMPLATE,
					doctype_name,
					family,
					severity,
					field,
					f"{len(missing)} of {len(variants)} variants have {what} (specs {_names(v.get('spec') for v in missing)})",
					why,
				)
			)
	uncut = [v for v in variants if not v.get("free_cut") and v.get("cut_in") in (None, "")]
	if uncut:
		rows.append(
			_row(
				TAPE_TEMPLATE,
				doctype_name,
				family,
				"warning",
				"cut_increment_mm (tape spec)",
				f"{len(uncut)} of {len(variants)} variants have no cut increment and are not free-cutting "
				f"(specs {_names(v.get('spec') for v in uncut)})",
				"Set the spec's cut increment (or mark the template free-cutting) so AutoCAD snaps runs to cuts",
			)
		)
	return rows


def _linear_rows(template):
	rows = []
	code = template.get("code")
	if not template.get("linear"):
		rows.append(
			_row(
				FIXTURE_TEMPLATE,
				code,
				"Linear Fixture",
				"error",
				"allowed_tape_offerings",
				"No buildable combination: no LED package, environment, CCT and lens gives a delivered output",
				"Check the allowed tape offerings, their output levels and the lens transmissions",
			)
		)
	if template.get("min_bend_radius_in") in (None, ""):
		rows.append(
			_row(
				FIXTURE_TEMPLATE,
				code,
				"Linear Fixture",
				"info",
				"minimum_side_bend_diameter_mm",
				"No side bend diameter",
				"Set it so AutoCAD checks curved runs",
			)
		)
	return rows


def kit_reasons(template, kits):
	"""Why a kit template has no complete choice, per option type (``kit_options``'s rules), as text."""
	name = template["name"]
	reasons = []
	if not str(template.get("default_profile_family") or "").strip():
		reasons.append("no default profile family (the kit part number needs it)")
	allowed = [row for row in (kits.get("options") or {}).get(name) or [] if row.get("is_active", 1)]
	codes = kits.get("codes") or {}
	maps = {
		"finish": {row.get("finish") for row in (kits.get("profile_maps") or {}).get(name) or []},
		"lens_appearance": {
			row.get("lens_appearance") for row in (kits.get("lens_maps") or {}).get(name) or []
		},
		"mounting_method": {
			row.get("mounting_method") for row in (kits.get("mounting_maps") or {}).get(name) or []
		},
	}
	endcaps = {}
	for row in (kits.get("endcap_maps") or {}).get(name) or []:
		endcaps.setdefault(row.get("endcap_color"), set()).add(row.get("endcap_type"))
	colors = kits.get("endcap_colors") or {}
	no_accessory = set(kits.get("no_accessory") or [])
	for option_type, key, label, kind in KIT_OPTIONS:
		values = sorted(
			{row.get(key) for row in allowed if row.get("option_type") == option_type and row.get(key)}
		)
		values = values or list((kits.get("attributes") or {}).get(key) or [])
		problems = []
		good = 0
		for value in values:
			if not (codes.get(key) or {}).get(value):
				problems.append(f"{value}: no part number code")
			elif key == "mounting_method" and value in no_accessory:
				good += 1
			elif value not in maps[key]:
				problems.append(f"{value}: no active {kind} map with an enabled Item")
			elif key == "finish":
				color = colors.get(value)
				missing = {"Solid", "Feed-Through"} - endcaps.get(color, set())
				if not color:
					problems.append(f"{value}: no endcap colour (ilL-Rel-Finish Endcap Color)")
				elif missing:
					problems.append(f"{value}: no {' or '.join(sorted(missing))} endcap map in {color}")
				else:
					good += 1
			else:
				good += 1
		if not good:
			reasons.append(
				f"no usable {label}" + (f" ({'; '.join(problems[:4])})" if problems else " (none allowed)")
			)
	return reasons


def _kit_rows(template, kits, rows_by_name):
	rows = []
	code = template.get("code")
	kit = template.get("kit")
	if not kit:
		source = rows_by_name.get(code)
		reasons = kit_reasons(source, kits) if source is not None else []
		rows.append(
			_row(
				KIT_TEMPLATE,
				code,
				"Extrusion Kit",
				"error",
				"allowed_options",
				"AutoCAD cannot build this kit: "
				+ ("; ".join(reasons) or "no complete finish, lens and mounting"),
				"Fill in the kit's profile, lens, mounting and endcap maps for its allowed options",
			)
		)
	elif not kit.get("tapes_verified"):
		rows.append(
			_row(
				KIT_TEMPLATE,
				code,
				"Extrusion Kit",
				"warning",
				"compatible_tapes",
				"No compatible tapes listed: AutoCAD offers every LED and COB tape and cannot warn about a misfit",
				"List them in Compatible Tapes (tools/seed_imports/kit_compatible_tapes.py fills it from the linear templates)",
			)
		)
	return rows


def _profile_rows(payload):
	profiles = {row.get("code"): row for row in payload.get("profiles") or []}
	used = {}
	for template in payload.get("fixture_templates") or []:
		if template.get("profile"):
			used.setdefault(template["profile"], set()).add(template.get("code"))
	for template in payload.get("kit_templates") or []:
		codes = {template.get("profile")} | {
			entry.get("profile") for entry in (template.get("kit") or {}).get("finishes") or []
		}
		for code in codes:
			if code:
				used.setdefault(code, set()).add(template.get("code"))
	rows = []
	for code, templates in sorted(used.items()):
		profile = profiles.get(code)
		by = f"used by {_names(templates, 4)}"
		if profile is None:
			rows.append(
				_row(
					PROFILE,
					code,
					"Profile",
					"error",
					"is_active",
					f"Not in the catalog (inactive or missing); {by}",
					"Activate the profile spec, or point the templates at an active one",
				)
			)
			continue
		if profile.get("width_in") in (None, ""):
			rows.append(
				_row(
					PROFILE,
					code,
					"Profile",
					"warning",
					"width_mm",
					f"No width; {by}",
					"Set the width so AutoCAD checks the tape fits",
				)
			)
		if profile.get("max_w_per_ft") in (None, ""):
			rows.append(
				_row(
					PROFILE,
					code,
					"Profile",
					"info",
					"max_w_per_ft",
					f"No thermal limit (W/ft); {by}",
					"Set it so AutoCAD warns about tape too hot for the profile",
				)
			)
		if not profile.get("outline"):
			rows.append(
				_row(
					PROFILE,
					code,
					"Profile",
					"info",
					"cross_section_json",
					f"No cross-section outline; {by}",
					"Add the cross-section so drawings can show the profile",
				)
			)
	return rows


def readiness(payload, data=None, excluded=()):
	"""The gaps of a built staff catalog, most severe first, then by template.

	``data`` is what the payload was built from (``kits`` and ``kit_templates`` explain a kit's gaps);
	``excluded`` is ``[(doctype, name, family)]`` of templates marked Exclude from CAD catalog.
	"""
	data = data or {}
	names = {}
	for row in data.get("tape_templates") or []:
		names[row.get("template_code") or row["name"]] = row["name"]
	kit_rows = {row["name"]: row for row in data.get("kit_templates") or []}
	kits = data.get("kits") or {}
	rows = []
	for template in payload.get("templates") or []:
		rows.extend(_tape_rows(template, names))
	for template in payload.get("fixture_templates") or []:
		rows.extend(_linear_rows(template))
	for template in payload.get("kit_templates") or []:
		rows.extend(_kit_rows(template, kits, kit_rows))
	rows.extend(_profile_rows(payload))
	for control in payload.get("controllers") or []:
		if control.get("incomplete"):
			rows.append(
				_row(
					"Item",
					control.get("code") or control.get("id"),
					"Control",
					"info",
					", ".join(control.get("missing") or []) or "specs",
					"The System Designer cannot use this control until its data is complete",
					"Fill in the missing controller spec fields",
				)
			)
	for doctype, name, family in excluded:
		rows.append(
			_row(
				doctype,
				name,
				family,
				"info",
				"exclude_from_cad",
				"Excluded from the CAD catalog",
				"Untick Exclude from CAD catalog to offer it in AutoCAD",
			)
		)
	rows.sort(
		key=lambda row: (
			SEVERITY_ORDER[row["severity"]],
			row["family"] or "",
			str(row["template"] or ""),
			row["field"],
		)
	)
	return rows


def summary(rows):
	"""``{family: {"error": n, "warning": n, "info": n}}``."""
	counts = {}
	for row in rows:
		family = counts.setdefault(row["family"], {"error": 0, "warning": 0, "info": 0})
		family[row["severity"]] += 1
	return counts
