# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Run styles exported from AutoCAD (``ILSTYLEOUT``, ``ilstyles/1``) saved as presets from the Resources page.

A drafter builds tape, linear and kit + tape styles in AutoCAD; ILSTYLEOUT writes them to a JSON file. This
reads the file, lists each distinct style once (marked when a preset already holds it, or when its template is
no longer offered) and saves the ticked ones as presets, exactly as the drawing import's "Save styles from this
drawing" does (``drawing_import.style_entries`` / ``save_style_entries``): label, drawing code and audience
(only me, my company, or everyone for staff), each save in its own savepoint so one refusal is a warning.
Saved presets come with every CAD catalog downloaded afterwards. Prices never enter: selections are
price-stripped as presets always are.
"""

import base64
import binascii
import json

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

SCHEMA = "ilstyles/1"
MAX_BYTES = 1024 * 1024
MAX_STYLES = 200
FAMILIES = ("LED Tape", "COB Tape", "LED Neon", "Linear Fixture", "Extrusion Kit")


def _text(value, limit):
	return str(value or "").strip()[:limit]


def read_style_file(content):
	"""``(styles, problems)``: ``[(style, None, label, code)]`` for :func:`drawing_import.style_entries`
	from the uploaded file (base64), and a sentence per style left out. A file that is not a style file is
	refused."""
	try:
		raw = base64.b64decode(str(content or ""), validate=True)
	except (binascii.Error, ValueError):
		frappe.throw(_("Upload the styles file ILSTYLEOUT wrote"))
	if len(raw) > MAX_BYTES:
		frappe.throw(_("The styles file is larger than 1 MB"))
	from illumenate_lighting.illumenate_lighting.system_design.ilq_schema import decode_text

	try:
		# AutoCAD writes in the Windows code page: a degree sign in a style name is not UTF-8.
		data = json.loads(decode_text(raw))
	except ValueError:
		frappe.throw(_("The styles file is not valid JSON"))
	if not isinstance(data, dict) or data.get("schema") != SCHEMA:
		frappe.throw(_("This is not a styles file from the ilLumenate CAD toolkit (ILSTYLEOUT)"))
	items = data.get("styles")
	if not isinstance(items, list) or len(items) > MAX_STYLES:
		frappe.throw(_("A styles file lists up to {0} styles").format(MAX_STYLES))
	styles, problems = [], []
	for index, item in enumerate(items, start=1):
		style, problem = _style(item)
		if problem:
			label = _text(item.get("label"), 140) if isinstance(item, dict) else ""
			problems.append(_("Style {0}{1}: {2}").format(index, f" ({label})" if label else "", problem))
			continue
		styles.append((style, None, item.get("label"), item.get("code")))
	return styles, problems


def _style(item):
	"""``(style, None)`` for one file entry, or ``(None, why it is left out)``."""
	if not isinstance(item, dict):
		return None, _("not a style")
	family = item.get("family")
	if family not in FAMILIES:
		return None, _("{0} is not a family a preset can hold").format(_text(family, 40) or _("no family"))
	template = _text(item.get("template"), 140)
	if not template:
		return None, _("no template")
	selections = item.get("selections") or {}
	if not isinstance(selections, dict):
		return None, _("its selections are not an object")
	style = {"family": family, "template": template, "selections": selections}
	segments = item.get("segments")
	if isinstance(segments, list) and segments:
		style["segments"] = [segment for segment in segments[:50] if isinstance(segment, dict)]
	tape = item.get("tape")
	if family == "Extrusion Kit" and isinstance(tape, dict):
		if tape.get("family") not in ("LED Tape", "COB Tape") or not _text(tape.get("template"), 140):
			return None, _("its tape is not an LED or COB tape template")
		tape_selections = tape.get("selections") or {}
		style["tape"] = {
			"family": tape["family"],
			"template": _text(tape["template"], 140),
			"selections": tape_selections if isinstance(tape_selections, dict) else {},
		}
	return style, None


def _require_access():
	"""Configurator users with presets on and the CAD rollout open to them."""
	from illumenate_lighting.illumenate_lighting.portal import presets, site_flags
	from illumenate_lighting.illumenate_lighting.system_design.cad_access import enabled_for

	if not site_flags.presets_enabled():
		frappe.throw(_("Saved presets are not enabled for this site"))
	presets._actor()
	if not enabled_for():
		frappe.throw(_("The CAD toolkit is not open to your account yet"), frappe.PermissionError)


def _offered(entries):
	"""Mark each entry whose template (or kit tape) is no longer offered to this user: it cannot be saved."""
	from illumenate_lighting.illumenate_lighting.portal import presets

	for entry in entries.values():
		request = entry["request"]
		problem = presets.template_problem(request["family"], request["template"])
		tape = request.get("tape")
		if not problem and tape:
			problem = presets.template_problem(tape["family"], tape["template"])
		entry["problem"] = problem or None
	return entries


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60)
def preview_style_file(filename, content):
	"""The styles in an ILSTYLEOUT file, each once, marked with a preset already holding it."""
	from illumenate_lighting.illumenate_lighting.portal import drawing_import

	_require_access()
	styles, problems = read_style_file(content)
	entries = _offered(drawing_import.style_entries(styles))
	rows = drawing_import.preview_entries(entries)
	for row in rows:
		row["problem"] = entries[row["key"]]["problem"]
		row.pop("runs", None)
	return {
		"success": True,
		"filename": _text(filename, 140),
		"styles": rows,
		"problems": problems,
		"can_save_global": drawing_import._can_save_global(),
	}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60)
def import_style_file(filename, content, styles):
	"""Save the ticked styles of an ILSTYLEOUT file as presets: ``{saved, warnings}``.

	``styles`` is ``[{key, label, cad_code, shared, global}]`` as the drawing import's ``save_styles``.
	"""
	from illumenate_lighting.illumenate_lighting.portal import drawing_import

	_require_access()
	if isinstance(styles, str):
		try:
			styles = json.loads(styles)
		except ValueError:
			frappe.throw(_("Invalid styles to save"))
	wanted = drawing_import._save_style_options({"save_styles": styles})
	if not wanted:
		frappe.throw(_("Tick the styles to save"))
	parsed, _problems = read_style_file(content)
	saved, warnings = drawing_import.save_style_entries(drawing_import.style_entries(parsed), wanted)
	for entry in saved:
		entry.pop("runs", None)
	return {"success": True, "saved": saved, "warnings": warnings}
