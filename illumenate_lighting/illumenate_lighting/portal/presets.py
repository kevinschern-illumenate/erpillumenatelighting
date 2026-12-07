"""Saved configuration presets (plan 3.6).

A preset is the configurator's exported request (``{family, template, selections[, segments]}``)
saved under a label by a dealer, kept private or shared with the dealer's company. Presets only
pre-fill the configurator: nothing is priced or saved from a preset, so the configurator's
validation and ``portal.configuration.save`` stay the single path onto a schedule.

Every load re-checks the preset against what is offered now. A template that is gone, inactive,
not offered to the user, or in a family the user cannot configure makes the preset unusable, and
linear fixture options the template no longer offers are dropped and reported, never applied.
Presets are ``ilL-Configuration-Preset`` rows (System Manager in Desk); portal users reach them
only through this module.

A preset can also be a CAD run style (CAD plan WP 1.2): ``cad_code`` is a short code a drafter puts in
a layer name (``ILM-STYLE-<code>``), unique within the company (or the user's own presets when there
is no company), and ``cad_enabled`` offers the preset in the CAD catalog and to code lookups.

An Extrusion Kit preset may keep the tape built into the kit (``tape``: LED or COB tape family, template
and selections), as AutoCAD kit styles carry it; a tape no longer offered is dropped and reported. Staff
may make a preset **global** (``is_global``): every configurator user sees it and the CAD catalog lists it
for everyone (CAD catalog plan WP5). Global drawing codes are unique among global presets; a company's own
code wins over a global one for that company's users (O4), and staff are warned when they clash.
"""

import json
import re

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from illumenate_lighting.illumenate_lighting.portal import site_flags

DOCTYPE = "ilL-Configuration-Preset"
MAX_REQUEST_BYTES = 64 * 1024
MAX_PRESETS_PER_USER = 200
MAX_LABEL = 140
REQUEST_KEYS = ("schema_version", "family", "template", "selections", "segments", "tape")
FIELDS = [
	"name",
	"label",
	"user",
	"customer",
	"shared_with_company",
	"family",
	"template",
	"cad_code",
	"cad_enabled",
	"modified",
]
GLOBAL = "is_global"
KIT = "Extrusion Kit"
# The tape families a kit preset may hold (neon is not built into an extrusion).
KIT_TAPE_FAMILIES = ("LED Tape", "COB Tape")
MAX_CAD_CODE = 24
CAD_CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,23}$")
TAPE_NEON = "ilL-Tape-Neon-Template"
FAMILY_DOCTYPES = {
	"Linear Fixture": "ilL-Fixture-Template",
	"LED Tape": TAPE_NEON,
	"COB Tape": TAPE_NEON,
	"LED Neon": TAPE_NEON,
	"LED Sheet": "ilL-LED-Sheet-Template",
	"Extrusion Kit": "ilL-Extrusion-Kit-Template",
	"Driver": "ilL-Driver-Template",
	"Controller": "ilL-Controller-Template",
}
# Linear selection key -> (allowed option type, allowed option row field, label)
LINEAR_OPTIONS = {
	"environment_rating_code": ("Environment Rating", "environment_rating", "Environment"),
	"lens_appearance_code": ("Lens Appearance", "lens_appearance", "Lens"),
	"mounting_method_code": ("Mounting Method", "mounting_method", "Mounting"),
	"finish_code": ("Finish", "finish", "Finish"),
}


def _actor(schedule_name=None):
	"""The signed-in configurator user (catalog access, or edit rights on ``schedule_name``)."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Please log in to use saved presets"), frappe.PermissionError)
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import require_configurator

	require_configurator(schedule_name or None)
	return get_actor()


def _family(value):
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import FAMILY_ALIASES

	family = FAMILY_ALIASES.get(str(value or "").strip())
	if family not in FAMILY_DOCTYPES:
		frappe.throw(_("Choose a product family for this preset"))
	return family


def global_supported():
	"""Whether the site has the ``is_global`` column yet (it arrives by migration)."""
	return bool(frappe.db.has_column(DOCTYPE, GLOBAL))


def _fields():
	return [*FIELDS, GLOBAL] if global_supported() else list(FIELDS)


def _tape(value):
	"""A kit preset's tape as ``{family, template, selections}``, or a user-facing error."""
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import FAMILY_ALIASES

	if not isinstance(value, dict):
		frappe.throw(_("A kit preset's tape must be an object"))
	family = FAMILY_ALIASES.get(str(value.get("family") or "").strip())
	if family not in KIT_TAPE_FAMILIES:
		frappe.throw(_("A kit holds LED or COB tape"))
	template = str(value.get("template") or "").strip()
	if not template:
		frappe.throw(_("Choose the tape template for this kit"))
	selections = value.get("selections") or {}
	if not isinstance(selections, dict):
		frappe.throw(_("Tape selections must be an object"))
	return {"family": family, "template": template, "selections": selections}


def _request(value):
	"""The canonical, price-free request to keep, or a user-facing error."""
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json
	from illumenate_lighting.illumenate_lighting.portal.configurator_access import strip_prices

	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("The preset is not valid JSON"))
	if not isinstance(value, dict):
		frappe.throw(_("The preset must contain the configurator request"))
	request = {key: value[key] for key in REQUEST_KEYS if key in value and value[key] is not None}
	request["family"] = _family(request.get("family"))
	request["template"] = str(request.get("template") or "").strip()
	selections = request.get("selections") or {}
	if not isinstance(selections, dict):
		frappe.throw(_("Preset selections must be an object"))
	request["selections"] = selections
	if "segments" in request and not isinstance(request["segments"], list):
		frappe.throw(_("Preset segments must be a list"))
	if "tape" in request:
		if request["family"] == KIT:
			request["tape"] = _tape(request["tape"])
		else:
			request.pop("tape")
	request = strip_prices(request)
	encoded = canonical_json(request)
	if len(encoded.encode()) > MAX_REQUEST_BYTES:
		frappe.throw(_("This configuration is too large to save as a preset"))
	return request, encoded


def _template_name(family, template):
	doctype = FAMILY_DOCTYPES[family]
	if frappe.db.exists(doctype, template):
		return template
	if doctype == TAPE_NEON:
		return frappe.db.get_value(doctype, {"template_code": template}, "name")
	return None


def template_problem(family, template):
	"""Why a preset for ``family``/``template`` cannot be used now, or ``None``."""
	from illumenate_lighting.illumenate_lighting.portal import rollout
	from illumenate_lighting.illumenate_lighting.portal_listing import template_visible

	if not rollout.available(family):
		return _("{0} is not available for your account").format(family)
	if not template:
		return None
	doctype = FAMILY_DOCTYPES[family]
	name = _template_name(family, template)
	if not name or not frappe.db.get_value(doctype, name, "is_active") or not template_visible(doctype, name):
		return _("{0} is no longer offered").format(template)
	return None


def _linear_problems(request):
	"""Drop linear options the template no longer offers from ``request``; describe each one."""
	selections = request.get("selections") or {}
	name = _template_name("Linear Fixture", request["template"])
	template = frappe.get_cached_doc("ilL-Fixture-Template", name)
	problems = []
	for key, (option_type, row_field, label) in LINEAR_OPTIONS.items():
		value = selections.get(key)
		if not value:
			continue
		offered = {
			row.get(row_field)
			for row in template.get("allowed_options") or []
			if row.get("option_type") == option_type and row.get("is_active")
		}
		if value not in offered:
			selections.pop(key)
			problems.append(_("{0} {1} is no longer offered; choose it again").format(_(label), value))
	offering = selections.get("tape_offering_id")
	if offering:
		listed = {row.get("tape_offering") for row in template.get("allowed_tape_offerings") or []}
		if offering not in listed or not frappe.db.get_value("ilL-Rel-Tape Offering", offering, "is_active"):
			selections.pop("tape_offering_id")
			problems.append(_("LED tape {0} is no longer offered; choose it again").format(offering))
	return problems


def revalidate(request):
	"""``(request, problems)`` for a stored request; ``request`` is ``None`` when unusable."""
	family = request.get("family")
	if family not in FAMILY_DOCTYPES:
		return None, [_("This preset's product family is no longer offered")]
	problem = template_problem(family, request.get("template"))
	if problem:
		return None, [problem]
	if family == "Linear Fixture" and request.get("template"):
		return request, _linear_problems(request)
	tape = request.get("tape")
	if family == KIT and isinstance(tape, dict):
		tape_family = tape.get("family")
		problem = (
			template_problem(tape_family, tape.get("template"))
			if tape_family in KIT_TAPE_FAMILIES
			else _("{0} cannot go in a kit").format(tape_family)
		)
		if problem:
			# The kit is still usable; the drafter picks its tape again.
			request = {key: value for key, value in request.items() if key != "tape"}
			return request, [_("Tape {0} is no longer offered; choose it again").format(tape.get("template"))]
	return request, []


def normalize_cad_code(value):
	"""The canonical (uppercase) drawing code for ``value``, ``None`` to clear it, or a user-facing error."""
	code = str(value or "").strip().upper()
	if not code:
		return None
	if not CAD_CODE.match(code):
		frappe.throw(
			_(
				"Drawing codes use letters, digits and dashes (up to {0} characters) and start with a letter"
				" or digit"
			).format(MAX_CAD_CODE)
		)
	return code


def is_cad_enabled(value):
	"""Whether a stored ``cad_enabled`` offers the preset to CAD (missing means enabled)."""
	if value is None or value == "":
		return True
	try:
		return bool(int(value))
	except (TypeError, ValueError):
		return bool(value)


def _code_scope(customer, user, is_global=False):
	"""Presets a drawing code must be unique among: global presets', the company's, else the user's own."""
	if is_global:
		return {GLOBAL: 1}
	return {"customer": customer} if customer else {"user": user}


def _require_unique_code(code, customer, user, name=None, is_global=False):
	if not code:
		return
	taken = frappe.get_all(
		DOCTYPE, filters={**_code_scope(customer, user, is_global), "cad_code": code}, pluck="name"
	)
	if any(other != name for other in taken or []):
		frappe.throw(
			_("Drawing code {0} is already used by another preset{1}").format(
				code,
				_(" made global") if is_global else _(" in your company") if customer else "",
			)
		)


def code_clashes(code):
	"""The companies whose own presets use drawing code ``code`` (they keep theirs over a global one)."""
	if not code:
		return []
	rows = frappe.get_all(DOCTYPE, filters={"cad_code": code, "customer": ["is", "set"]}, pluck="customer")
	return sorted({row for row in rows or [] if row})


def find_by_cad_code(code, user=None):
	"""The name of the CAD-enabled preset ``user`` can see with drawing code ``code``, or ``None``.

	Own presets first, then (for company users who are not staff) the company's shared presets, the
	same visibility as the CAD catalog's run styles (``cad_catalog.load_styles``). ``code`` is matched
	case-insensitively; an invalid code finds nothing. The caller still re-checks the preset with
	:func:`load` before using it.
	"""
	if not site_flags.presets_enabled():
		return None
	code = str(code or "").strip().upper()
	if not CAD_CODE.match(code):
		return None
	from illumenate_lighting.illumenate_lighting.portal.access import get_actor

	actor = get_actor(user)
	scopes = [{"user": actor.user}]
	if actor.customer and not actor.is_internal:
		scopes.append({"customer": actor.customer, "shared_with_company": 1})
	if global_supported():
		# Global presets last: a company's own code wins for its users (O4).
		scopes.append({GLOBAL: 1})
	for scope in scopes:
		rows = frappe.get_all(
			DOCTYPE,
			filters={**scope, "cad_code": code},
			fields=["name", "cad_enabled"],
			order_by="modified desc",
		)
		for row in rows or []:
			if is_cad_enabled(row.get("cad_enabled")):
				return row.get("name")
	return None


def _visible(row, actor):
	if row.user == actor.user or row.get(GLOBAL):
		return True
	return bool(
		row.shared_with_company
		and actor.customer
		and not actor.is_internal
		and row.customer == actor.customer
	)


def _row(name, actor, *, owned=False):
	row = frappe.db.get_value(DOCTYPE, name, [*_fields(), "request_json"], as_dict=True) if name else None
	if not row or not _visible(row, actor) or (owned and row.user != actor.user):
		frappe.throw(_("Preset not found"), frappe.DoesNotExistError)
	return row


def _summary(row, actor, available=None):
	summary = {
		"name": row.name,
		"label": row.label,
		"family": row.family,
		"template": row.template or "",
		"shared": bool(row.shared_with_company),
		"cad_code": row.cad_code or "",
		"cad_enabled": is_cad_enabled(row.cad_enabled),
		"global": bool(row.get(GLOBAL)),
		"mine": row.user == actor.user,
		"modified": str(row.modified or ""),
	}
	if available is not None:
		summary["available"] = available
	return summary


def _flag(value):
	from illumenate_lighting.illumenate_lighting.api.configuration_contract import parse_bool

	return parse_bool(value, default=False)


def prepare(
	actor,
	label,
	request,
	shared_with_company=None,
	preset=None,
	cad_code=None,
	cad_enabled=None,
	is_global=None,
):
	"""Check a save for ``actor`` without writing: ``(name of the preset it replaces or None, values)``.

	The one validation path of :func:`save_preset` and the starter preset seed script. A preset of the
	same label is replaced. ``cad_code``/``cad_enabled``/``is_global`` left ``None`` keep what a replaced
	preset has (a new preset starts with no code, offered to CAD, not global). Only staff make a preset
	global, and a global preset is not also shared with one company.
	"""
	label = " ".join(str(label or "").split())
	if not label or len(label) > MAX_LABEL:
		frappe.throw(_("Name the preset (up to {0} characters)").format(MAX_LABEL))
	request, encoded = _request(request)
	problem = template_problem(request["family"], request["template"])
	if problem:
		frappe.throw(problem)
	tape = request.get("tape")
	if tape:
		problem = template_problem(tape["family"], tape["template"])
		if problem:
			frappe.throw(problem)
	shared = _flag(shared_with_company)
	if shared and not (actor.customer and actor.is_dealer and not actor.is_internal):
		frappe.throw(_("Only dealer company users can share presets"))
	made_global = None if is_global is None else _flag(is_global)
	if made_global and not actor.is_internal:
		frappe.throw(_("Only ilLumenate staff can make a preset global"))
	if made_global and shared:
		frappe.throw(_("A global preset is for everyone; it is not also shared with one company"))
	customer = actor.customer if actor.customer and not actor.is_internal else None
	values = {
		"label": label,
		"family": request["family"],
		"template": request["template"],
		"request_json": encoded,
		"customer": customer,
		"shared_with_company": 1 if shared else 0,
		"contract_version": int(request.get("schema_version") or 0),
	}
	name = _row(preset, actor, owned=True).name if preset else None
	if not name:
		name = frappe.db.get_value(DOCTYPE, {"user": actor.user, "label": label}, "name")
	kept = {}
	if name:
		kept = (
			frappe.db.get_value(
				DOCTYPE,
				name,
				["cad_code", "customer", *([GLOBAL] if global_supported() else [])],
				as_dict=True,
			)
			or {}
		)
	if made_global is not None and global_supported():
		values[GLOBAL] = 1 if made_global else 0
	glob = bool(made_global) if made_global is not None else bool(kept.get(GLOBAL))
	if cad_code is not None:
		values["cad_code"] = normalize_cad_code(cad_code)
		_require_unique_code(values["cad_code"], customer, actor.user, name, glob)
	elif name:
		if kept.get("cad_code") and (kept.get("customer") != customer or made_global is not None):
			# The company or scope changed: the kept code must still be unique where the preset now lives.
			_require_unique_code(kept.get("cad_code"), customer, actor.user, name, glob)
	if cad_enabled is not None:
		values["cad_enabled"] = 1 if _flag(cad_enabled) else 0
	if not name:
		if frappe.db.count(DOCTYPE, {"user": actor.user}) >= MAX_PRESETS_PER_USER:
			frappe.throw(
				_("You have {0} presets; delete some before saving more").format(MAX_PRESETS_PER_USER)
			)
		values.setdefault("cad_enabled", 1)
	return name, values


def save(
	actor,
	label,
	request,
	shared_with_company=None,
	preset=None,
	cad_code=None,
	cad_enabled=None,
	is_global=None,
):
	"""Validate (:func:`prepare`) and save a preset for ``actor``; returns the saved document."""
	name, values = prepare(
		actor, label, request, shared_with_company, preset, cad_code, cad_enabled, is_global
	)
	if name:
		doc = frappe.get_doc(DOCTYPE, name)
		doc.update(values)
		doc.save(ignore_permissions=True)
		return doc
	doc = frappe.get_doc({"doctype": DOCTYPE, "user": actor.user, **values})
	return doc.insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60)
def save_preset(
	label,
	request,
	shared_with_company=None,
	preset=None,
	schedule_name=None,
	cad_code=None,
	cad_enabled=None,
	is_global=None,
):
	"""Save the configurator ``request`` as ``label``; a preset of the same label is replaced."""
	if not site_flags.presets_enabled():
		return {"success": False, "disabled": True}
	actor = _actor(schedule_name)
	doc = save(actor, label, request, shared_with_company, preset, cad_code, cad_enabled, is_global)
	result = {"success": True, "preset": _summary(doc, actor)}
	warnings = global_code_warnings(doc)
	if warnings:
		result["warnings"] = warnings
	return result


def global_code_warnings(doc):
	"""For a global preset whose drawing code companies already use: who keeps their own (O4)."""
	if not (doc.get(GLOBAL) and doc.get("cad_code")):
		return []
	clashes = code_clashes(doc.get("cad_code"))
	if not clashes:
		return []
	return [
		_("Drawing code {0} is also a preset of {1}; their own preset wins for their users").format(
			doc.get("cad_code"), ", ".join(clashes)
		)
	]


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60)
def set_preset_cad(preset, cad_code=None, cad_enabled=None, schedule_name=None):
	"""Set the drawing code (``""`` clears it) and/or the CAD switch of one of the user's own presets."""
	if not site_flags.presets_enabled():
		return {"success": False, "disabled": True}
	actor = _actor(schedule_name)
	row = _row(preset, actor, owned=True)
	doc = frappe.get_doc(DOCTYPE, row.name)
	if cad_code is not None:
		code = normalize_cad_code(cad_code)
		_require_unique_code(code, row.customer, row.user, row.name)
		doc.cad_code = code
	if cad_enabled is not None:
		doc.cad_enabled = 1 if _flag(cad_enabled) else 0
	doc.save(ignore_permissions=True)
	return {"success": True, "preset": _summary(doc, actor)}


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60)
def list_presets(family=None, schedule_name=None):
	"""The user's presets and the presets their company shares, each marked ``available``."""
	if not site_flags.presets_enabled():
		return {"success": True, "presets": [], "disabled": True}
	actor = _actor(schedule_name)
	filters = {"family": _family(family)} if family else {}
	fields = _fields()
	own = frappe.get_all(DOCTYPE, filters={**filters, "user": actor.user}, fields=fields)
	rows = {row.name: row for row in own}
	if actor.customer and not actor.is_internal:
		shared = frappe.get_all(
			DOCTYPE, filters={**filters, "customer": actor.customer, "shared_with_company": 1}, fields=fields
		)
		rows.update({row.name: row for row in shared})
	if global_supported():
		for row in frappe.get_all(DOCTYPE, filters={**filters, GLOBAL: 1}, fields=fields) or []:
			rows.setdefault(row.name, row)
	checked = {}
	presets = []
	for row in rows.values():
		key = (row.family, row.template or "")
		if key not in checked:
			checked[key] = row.family in FAMILY_DOCTYPES and template_problem(*key) is None
		presets.append(_summary(row, actor, checked[key]))
	presets.sort(key=lambda item: (not item["mine"], item["label"].lower(), item["name"]))
	return {"success": True, "presets": presets}


def load(name, actor=None, schedule_name=None):
	"""The preset ``name`` re-checked for use now: summary, ``request`` (or ``None``) and ``problems``."""
	actor = actor or _actor(schedule_name)
	row = _row(name, actor)
	try:
		stored = json.loads(row.request_json or "{}")
	except ValueError:
		stored = {}
	request, problems = revalidate(stored) if isinstance(stored, dict) else (None, [])
	if request is None and not problems:
		problems = [_("This preset can no longer be read")]
	return {**_summary(row, actor), "request": request, "problems": problems}


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60)
def get_preset(preset, schedule_name=None):
	if not site_flags.presets_enabled():
		return {"success": False, "disabled": True}
	return {"success": True, "preset": load(preset, _actor(schedule_name))}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60)
def delete_preset(preset, schedule_name=None):
	"""Delete one of the user's own presets; company members cannot delete each other's."""
	if not site_flags.presets_enabled():
		return {"success": False, "disabled": True}
	actor = _actor(schedule_name)
	row = _row(preset, actor, owned=True)
	frappe.delete_doc(DOCTYPE, row.name, ignore_permissions=True)
	return {"success": True}
