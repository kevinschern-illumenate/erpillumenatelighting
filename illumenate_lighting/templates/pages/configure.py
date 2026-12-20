# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

import json

import frappe

from illumenate_lighting.illumenate_lighting.api.configuration_contract import (
	TAPE_CATEGORIES,
	TAPE_NEON_CATEGORIES,
)
from illumenate_lighting.illumenate_lighting.portal.web_guard import require_login

no_cache = 1


def get_context(context):
	"""Get context for the unified configurator portal page.

	Supports these product categories via ?category= parameter:
	  - Linear Fixture (default) – uses ilL-Fixture-Template
	  - LED Tape – uses ilL-Tape-Neon-Template (product_category='LED Tape')
	  - COB Tape - uses ilL-Tape-Neon-Template (product_category='COB Tape'),
	    configured exactly like LED Tape
	  - LED Neon – uses ilL-Tape-Neon-Template (product_category='LED Neon')
	  - LED Sheet / LED Sheets – uses ilL-LED-Sheet-Template
	  - Driver (power supplies) - uses ilL-Driver-Template
	"""
	require_login()

	from illumenate_lighting.illumenate_lighting.portal.configurator_access import (
		FLAG,
		pricing_allowed,
		schedule_grant,
		strip_prices,
	)

	# Dealers and staff configure anything, with pricing. Anyone else (an EDIT
	# collaborator) may configure only for a schedule they can edit, without
	# pricing; the configurator endpoints check the same grant (FLOW-6).
	show_pricing = pricing_allowed()
	if not show_pricing:
		if not schedule_grant(frappe.form_dict.get("schedule")):
			frappe.local.flags.redirect_location = "/portal/request-dealer-access"
			raise frappe.Redirect
		frappe.flags[FLAG] = frappe.form_dict.get("schedule")
	context.config_schedule = "" if show_pricing else frappe.form_dict.get("schedule")
	context.show_pricing = show_pricing

	from illumenate_lighting.illumenate_lighting.portal.site_flags import (
		build_preview_enabled,
		fixture_groups_enabled,
		sheet_server_options_enabled,
	)

	context.groups_enabled = fixture_groups_enabled()
	context.sheet_server_options = sheet_server_options_enabled()
	context.build_preview = build_preview_enabled()

	quiz_handoff = {
		"template": frappe.form_dict.get("template"),
		"moisture": frappe.form_dict.get("moisture"),
		"ip_rating": frappe.form_dict.get("ip_rating"),
		"light_type": frappe.form_dict.get("light_type"),
		"cct": frappe.form_dict.get("cct"),
		"cct_low": frappe.form_dict.get("cct_low"),
		"cct_high": frappe.form_dict.get("cct_high"),
		"cri": frappe.form_dict.get("cri"),
		"dimming": frappe.form_dict.get("dimming"),
		"mounting": frappe.form_dict.get("mounting"),
		"lens": frappe.form_dict.get("lens"),
		"finish": frappe.form_dict.get("finish"),
		"lumen_class": frappe.form_dict.get("lumen_class"),
	}
	quiz_handoff = {k: v for k, v in quiz_handoff.items() if v is not None}

	# Product category selection (default to Linear Fixture). Normalize common
	# labels/slugs so external links like ?category=LED%20Sheets route to the
	# singular internal LED Sheet configurator instead of falling back to Linear.
	product_category = _normalize_product_category(frappe.form_dict.get("category"))
	from illumenate_lighting.illumenate_lighting.portal.rollout import require_family

	# Configurator UI mode: "coordinator" (default, multi-segment/tape-neon
	# builder) or "wizard" (guided step-by-step flow, Linear Fixture only,
	# reusing templates/includes/configurator_fixture_form.html + fixture_steps.js).
	configurator_mode = frappe.form_dict.get("mode", "coordinator")
	if configurator_mode not in ("coordinator", "wizard"):
		configurator_mode = "coordinator"
	if product_category != "Linear Fixture":
		configurator_mode = "coordinator"

	# Get optional schedule context (pre-fill from fixture schedule line UI)
	schedule_name = frappe.form_dict.get("schedule")
	line_idx = _query_value(frappe.form_dict.get("line_idx"))
	line_key = _query_value(frappe.form_dict.get("line_key"))
	template_code = frappe.form_dict.get("template")

	schedule = None
	can_save = False
	project_name = None

	if schedule_name:
		if not frappe.db.exists("ilL-Project-Fixture-Schedule", schedule_name):
			frappe.throw("Schedule is unavailable", frappe.PermissionError)
		else:
			schedule = frappe.get_doc("ilL-Project-Fixture-Schedule", schedule_name)

			# Check permission
			from illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule import (
				has_permission,
			)

			if not has_permission(schedule, "read", frappe.session.user):
				frappe.throw("Schedule is unavailable", frappe.PermissionError)

			if has_permission(schedule, "write", frappe.session.user):
				can_save = True

			# Get the project name for pre-filling the selector
			project_name = schedule.ill_project

	if line_key:
		from illumenate_lighting.illumenate_lighting.portal.configuration import resolve_line

		if not schedule:
			frappe.throw("Choose a schedule for this line")
		try:
			line_idx = schedule.lines.index(resolve_line(schedule, line_key))
		except ValueError as exc:
			frappe.throw(str(exc))
	if line_idx is not None:
		from illumenate_lighting.illumenate_lighting.api.configuration_contract import finite_number

		try:
			index = finite_number(line_idx, minimum=0, field="line index")
			if not index.is_integer():
				raise ValueError("Line index must be an integer")
			line_idx = int(index)
			if not schedule or line_idx >= len(schedule.lines):
				raise ValueError("The selected schedule line is unavailable")
		except ValueError as exc:
			frappe.throw(str(exc))

	initial_request = None
	if frappe.form_dict.get("sheet_selections") and not schedule_name:
		from illumenate_lighting.illumenate_lighting.api.public_sheet import request as sheet_request
		raw = frappe.form_dict.sheet_selections
		if len(raw) > 10000:
			frappe.throw("Sheet selections are too large. Start a new configuration.")
		initial_request = sheet_request(frappe.form_dict.get("product_slug"), raw)
		product_category, template_code = "LED Sheet", initial_request["template"]
		configurator_mode = "coordinator"
	if schedule and line_idx is not None:
		from illumenate_lighting.illumenate_lighting.portal.configuration_reopen import for_line

		selected_line = schedule.lines[line_idx]
		line_key = selected_line.get("line_key") or selected_line.name
		initial_request = for_line(selected_line)
		if initial_request:
			product_category = initial_request["family"]
			template_code = initial_request.get("template") or (initial_request.get("selections") or {}).get("fixture_template_code") or template_code
			if product_category != "Linear Fixture":
				configurator_mode = "coordinator"
	# Plan 3.2 "Configure similar": pre-fill from another line of this schedule; saving adds a new line.
	similar_to = _query_value(frappe.form_dict.get("similar_to"))
	context.similar_to = None
	if similar_to and schedule and line_idx is None and initial_request is None:
		from illumenate_lighting.illumenate_lighting.portal.site_flags import line_copy_enabled

		if line_copy_enabled():
			from illumenate_lighting.illumenate_lighting.portal.configuration import resolve_line
			from illumenate_lighting.illumenate_lighting.portal.configuration_reopen import for_line

			try:
				source_line = resolve_line(schedule, similar_to)
			except ValueError as exc:
				frappe.throw(str(exc))
			initial_request = for_line(source_line)
			if initial_request:
				context.similar_to = source_line.get("line_id") or similar_to
				product_category = initial_request["family"]
				template_code = initial_request.get("template") or (initial_request.get("selections") or {}).get("fixture_template_code") or template_code
				if product_category != "Linear Fixture":
					configurator_mode = "coordinator"

	# Plan 3.5 "Add by part number": pre-fill the options a fixture part number names; nothing is saved.
	context.pn_prefill = None
	part_number = _query_value(frappe.form_dict.get("pn"))
	if part_number and line_idx is None and initial_request is None:
		from illumenate_lighting.illumenate_lighting.portal.site_flags import part_number_decode_enabled

		if part_number_decode_enabled():
			from illumenate_lighting.illumenate_lighting.portal.part_number import NotAPartNumber, decode

			try:
				decoded = decode(part_number)
			except NotAPartNumber:
				decoded = None
			if decoded and decoded.get("template"):
				context.pn_prefill = decoded
				initial_request = {
					"template": decoded["template"],
					"selections": decoded["selections"],
					# Length, start feed, leader and end, so they are not entered twice.
					"segments": decoded.get("segments") or [],
				}
				product_category, template_code = "Linear Fixture", decoded["template"]

	# Plan 3.6 "Start from preset": pre-fill a saved configuration, re-checked against what is
	# offered now; options no longer offered are dropped and listed, and nothing is saved.
	context.preset_prefill = None
	preset_name = _query_value(frappe.form_dict.get("preset"))
	if preset_name and line_idx is None and initial_request is None:
		from illumenate_lighting.illumenate_lighting.portal.site_flags import presets_enabled

		if presets_enabled():
			from illumenate_lighting.illumenate_lighting.portal.presets import load as load_preset

			try:
				loaded = load_preset(preset_name, schedule_name=schedule_name)
			except frappe.DoesNotExistError:
				loaded = None
			if loaded:
				context.preset_prefill = {
					"label": loaded["label"],
					"problems": loaded["problems"],
					"usable": loaded["request"] is not None,
				}
				product_category = loaded["family"]
				if loaded["request"] is not None:
					initial_request = loaded["request"]
					template_code = initial_request.get("template") or template_code
				if product_category != "Linear Fixture":
					configurator_mode = "coordinator"

	# Quiz answers are plain words ("Damp", "Silver"); match them on the server to the
	# options this template offers, so the browser does not apply the raw labels.
	context.finder = frappe.form_dict.get("finder")
	context.show_type_chooser = not frappe.form_dict.get("category") and not template_code and initial_request is None
	from urllib.parse import urlencode

	context.chooser_url = "/portal/configure?" + urlencode({k: frappe.form_dict[k] for k in ("schedule", "line_key", "line_idx", "draft", "finder") if frappe.form_dict.get(k)})
	if context.show_type_chooser:
		from illumenate_lighting.illumenate_lighting.portal.product_finder.presentation import chooser

		context.chooser_options = chooser(frappe.form_dict)
		if not show_pricing:
			# Catalog-routed choices lead to pages a schedule editor cannot open.
			context.chooser_options = [
				option for option in context.chooser_options if option["href"].startswith("/portal/configure?")
			]
		context.title = "Choose a product type"
		context.no_cache = 1
		return context
	# A tape template decides LED Tape vs COB Tape, so older links and schedule
	# lines that still say LED Tape open a COB Tape template as COB Tape.
	from illumenate_lighting.illumenate_lighting.portal.configuration import family_for_template

	product_category = family_for_template(product_category, template_code)
	if product_category == "Linear Fixture" and _is_pre_assembled(template_code):
		# A vendor-built fixture sold in set lengths is chosen by stock variant, never built to
		# length: any Linear Fixture link to one opens the stock fixture configurator.
		product_category, configurator_mode = PRE_ASSEMBLED, "coordinator"
	require_family(product_category)
	quiz_prefill = None
	if context.finder and template_code and initial_request is None:
		from illumenate_lighting.illumenate_lighting.portal.product_finder import server_definition, sessions
		from illumenate_lighting.illumenate_lighting.portal.product_finder.prefill import prefill_for_template

		session = sessions.get_owned(context.finder)
		quiz_prefill = prefill_for_template(product_category, template_code, sessions.decoded(session.quiz_answers), server_definition.load())
		initial_request = {"template": template_code, "selections": quiz_prefill["selections"]}
	if quiz_handoff and initial_request is None and product_category in ("Linear Fixture", *TAPE_NEON_CATEGORIES):
		from illumenate_lighting.illumenate_lighting.portal.quiz_prefill import resolve

		quiz_prefill = resolve(product_category, template_code, quiz_handoff)
		initial_request = {"template": template_code, "selections": quiz_prefill["selections"]}

	# Fetch templates based on product category
	templates = []
	led_sheet_templates = []
	existing_configured_sheet = None
	if product_category == "Linear Fixture":
		templates = _get_linear_fixture_templates()
	elif product_category == "LED Sheet":
		from illumenate_lighting.illumenate_lighting.api.portal import (
			get_configured_sheet_for_line,
			get_led_sheet_templates,
		)
		led_sheet_templates = get_led_sheet_templates().get("templates", [])
		# Pre-fill an existing configured LED Sheet for this line (zero-based idx)
		if schedule_name and line_idx is not None:
			existing_configured_sheet = get_configured_sheet_for_line(
				schedule_name, int(line_idx)
			).get("data")
		if not show_pricing:
			existing_configured_sheet = strip_prices(existing_configured_sheet)
	elif product_category in TAPE_NEON_CATEGORIES:
		templates = _get_tape_neon_templates(product_category)

	# Map category to page title
	title_map = {
		"Extrusion Kit": "Configure Extrusion Kit",
		"Driver": "Configure Power Supply",
		"Controller": "Configure Controller",
		"Linear Fixture": "Configure Fixture",
		"LED Tape": "Configure LED Tape",
		"COB Tape": "Configure COB Tape",
		"LED Neon": "Configure LED Neon",
		"LED Sheet": "Configure LED Sheet",
		PRE_ASSEMBLED: "Configure Fixture",
	}

	# For tape/neon, track whether templates exist.  When none are available
	# the front-end will fall back to spec-derived options automatically.
	has_templates = bool(templates)

	context.product_category = product_category
	context.is_tape_neon = product_category in TAPE_NEON_CATEGORIES
	context.is_neon = product_category == "LED Neon"
	context.is_tape = product_category in TAPE_CATEGORIES
	context.is_led_sheet = product_category == "LED Sheet"
	context.has_templates = has_templates
	context.led_sheet_templates = led_sheet_templates
	context.existing_configured_sheet = existing_configured_sheet
	context.schedule = schedule
	context.schedule_name = schedule_name or ""
	context.project_name = project_name or ""
	context.line_idx = int(line_idx) if line_idx is not None else None
	context.can_save = can_save
	context.line_key = line_key
	from illumenate_lighting.illumenate_lighting.portal.site_flags import durable_drafts_enabled

	# Plan 3.1: server-backed drafts only where the dealer can save to this schedule.
	context.draft_autosave = bool(schedule and can_save and durable_drafts_enabled())
	from illumenate_lighting.illumenate_lighting.portal.site_flags import presets_enabled

	# Plan 3.6: "Save as preset"; sharing is for users of a dealer company.
	context.presets_enabled = presets_enabled()
	if context.presets_enabled:
		from illumenate_lighting.illumenate_lighting.portal.access import get_actor

		actor = get_actor()
		context.preset_can_share = bool(actor.is_dealer and actor.customer and not actor.is_internal)
	from illumenate_lighting.illumenate_lighting.portal.site_flags import live_estimate_enabled

	# Plan 3.8: price, stock and lead time under each result, labelled as an estimate.
	context.live_estimate = live_estimate_enabled()
	context.expected_modified = str(schedule.modified) if schedule else None
	context.initial_request = initial_request
	context.templates = templates
	context.selected_template = template_code
	context.configurator_mode = configurator_mode
	context.product_slug = frappe.form_dict.get("product_slug", "")
	context.show_pricing = show_pricing
	context.title = title_map.get(product_category, "Configure Fixture")
	# Escaped for a <script> block: <, > and & only occur inside JSON strings.
	context.quiz_handoff_json = (
		frappe.as_json(quiz_handoff).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
	)
	context.has_quiz_handoff = bool(quiz_handoff or context.finder)
	context.quiz_prefill = quiz_prefill
	context.family_products = []
	# Stock quantities, like pricing, are for catalog dealers and internal users.
	context.show_stock_qty = show_pricing
	if product_category == "Driver":
		# Power supplies are configured from their ilL-Driver-Template; product links resolve to it.
		if not template_code and context.product_slug:
			template_code = frappe.db.get_value(
				"ilL-Webflow-Product", {"product_slug": context.product_slug, "product_type": "Driver"}, "driver_template"
			)
			context.selected_template = template_code
		context.driver_templates = _get_driver_templates()
	elif product_category == PRE_ASSEMBLED:
		# Configured from its Pre-Assembled ilL-Fixture-Template; product links resolve to it.
		if not template_code and context.product_slug:
			template_code = frappe.db.get_value(
				"ilL-Webflow-Product",
				{"product_slug": context.product_slug, "product_type": "Fixture Template"},
				"fixture_template",
			)
			context.selected_template = template_code
		context.preassembled_templates = _get_pre_assembled_templates()
	elif product_category == "Controller":
		context.family_products = _controller_products()
		if not context.product_slug and template_code:
			context.product_slug = next((p.product_slug for p in context.family_products if p.get(product_category.lower() + "_template") == template_code), "")
	context.no_cache = 1

	return context


def _controller_products():
	"""Configurable controller products shown on the portal, for the product picker."""
	from illumenate_lighting.illumenate_lighting.portal_listing import on_portal
	from illumenate_lighting.illumenate_lighting.web_listing_migration import LINK_FIELDS

	return [
		row
		for row in frappe.get_all("ilL-Webflow-Product", filters={"product_type": "Controller", "is_configurable": 1}, fields=["product_name", "product_slug", "is_active", *LINK_FIELDS], order_by="product_name asc")
		if on_portal(row)
	]


def _query_value(value):
	"""Treat blank and serialized-null query values (``line_key=None``) as not supplied."""
	if value is None or str(value).strip().lower() in ("", "none", "null", "undefined"):
		return None
	return value


def _normalize_product_category(category):
	"""Return the canonical configurator category for URL/input aliases."""
	category = (category or "Linear Fixture").strip()
	category_map = {
		**{alias: family for family, aliases in {"Extrusion Kit": ("Extrusion Kit", "Extrusion Kits", "extrusion-kit", "extrusion-kits"), "Driver": ("Driver", "Drivers", "driver", "drivers"), "Controller": ("Controller", "Controllers", "controller", "controllers")}.items() for alias in aliases},
		"Linear Fixture": "Linear Fixture",
		"Linear Fixtures": "Linear Fixture",
		"linear-fixture": "Linear Fixture",
		"linear-fixtures": "Linear Fixture",
		"LED Tape": "LED Tape",
		"LED Tapes": "LED Tape",
		"led-tape": "LED Tape",
		"COB Tape": "COB Tape",
		"COB Tapes": "COB Tape",
		"cob-tape": "COB Tape",
		"LED Neon": "LED Neon",
		"LED Neons": "LED Neon",
		"led-neon": "LED Neon",
		"LED Sheet": "LED Sheet",
		"LED Sheets": "LED Sheet",
		"led-sheet": "LED Sheet",
		"led-sheets": "LED Sheet",
		PRE_ASSEMBLED: PRE_ASSEMBLED,
		"pre-assembled-linear": PRE_ASSEMBLED,
		"pre-assembled": PRE_ASSEMBLED,
	}
	return category_map.get(category, "Linear Fixture")


PRE_ASSEMBLED = "Pre-Assembled Linear"


def _is_pre_assembled(template_code):
	"""Whether ``template_code`` is a Pre-Assembled (vendor-built) ilL-Fixture-Template."""
	if not template_code or not frappe.db.has_column("ilL-Fixture-Template", "build_type"):
		return False
	return frappe.db.get_value("ilL-Fixture-Template", template_code, "build_type") == "Pre-Assembled"


def _fixture_filters(pre_assembled):
	"""``template_filters()`` for the fixture templates built in-house, or the Pre-Assembled ones."""
	from illumenate_lighting.illumenate_lighting.portal_listing import template_filters

	filters = template_filters()
	if frappe.db.has_column("ilL-Fixture-Template", "build_type"):
		filters["build_type"] = "Pre-Assembled" if pre_assembled else ["!=", "Pre-Assembled"]
	elif pre_assembled:
		filters["name"] = ["in", []]
	return filters


def _get_pre_assembled_templates():
	"""The Pre-Assembled ilL-Fixture-Template records offered to the user, for the stock fixture picker."""
	templates = frappe.get_all(
		"ilL-Fixture-Template",
		filters=_fixture_filters(pre_assembled=True),
		fields=["name", "template_code", "template_name", "webflow_product"],
		order_by="template_name asc",
		ignore_permissions=True,
	)
	attach_images("ilL-Fixture-Template", templates)
	descriptions = (
		dict(
			frappe.get_all(
				"ilL-Webflow-Product",
				filters={"name": ["in", [t.webflow_product for t in templates if t.webflow_product]]},
				fields=["name", "short_description"],
				as_list=True,
				ignore_permissions=True,
			)
		)
		if any(t.webflow_product for t in templates)
		else {}
	)
	for t in templates:
		t.template_code = t.template_code or t.name
		t.template_name = t.template_name or t.name
		t.description = descriptions.get(t.webflow_product) or ""
	return templates


def _get_linear_fixture_templates():
	"""Fetch the ilL-Fixture-Template records offered to the user, with Webflow gallery images.

	Pre-Assembled templates are left out: they are configured by stock variant
	(``_get_pre_assembled_templates``), never through the linear engine."""
	templates = frappe.get_all(
		"ilL-Fixture-Template",
		filters=_fixture_filters(pre_assembled=False),
		fields=["name", "template_code", "template_name", "webflow_product"],
		order_by="template_name asc",
		ignore_permissions=True,
	)
	return attach_images("ilL-Fixture-Template", templates)


def _get_tape_neon_templates(product_category):
	"""Fetch the ilL-Tape-Neon-Template records offered to the user in the given product category."""
	from illumenate_lighting.illumenate_lighting.portal_listing import template_filters

	templates = frappe.get_all(
		"ilL-Tape-Neon-Template",
		filters=template_filters(product_category=product_category),
		fields=["name", "template_code", "template_name", "webflow_product", "image", "description"],
		order_by="template_name asc",
		ignore_permissions=True,
	)
	return attach_images("ilL-Tape-Neon-Template", templates)


def _get_driver_templates():
	"""ilL-Driver-Template records offered to the user, with Webflow imagery, for the power supply picker."""
	from illumenate_lighting.illumenate_lighting.portal_listing import template_filters

	templates = frappe.get_all(
		"ilL-Driver-Template",
		filters=template_filters(),
		fields=["name", "template_code", "template_name", "webflow_product"],
		order_by="template_name asc",
		ignore_permissions=True,
	)
	attach_images("ilL-Driver-Template", templates)
	descriptions = (
		dict(
			frappe.get_all(
				"ilL-Webflow-Product",
				filters={"name": ["in", [t.webflow_product for t in templates if t.webflow_product]]},
				fields=["name", "short_description"],
				as_list=True,
				ignore_permissions=True,
			)
		)
		if any(t.webflow_product for t in templates)
		else {}
	)
	for t in templates:
		t.template_code = t.template_code or t.name
		t.template_name = t.template_name or t.name
		t.description = descriptions.get(t.webflow_product) or ""
	return templates


def attach_images(doctype, templates):
	"""Set each template's ``image``, ``image_alt``, ``gallery`` and ``gallery_json`` (plan 5.4).

	The main image follows owner decision D1 (template hero image first); the gallery lists it
	first, then the other distinct images. Returns ``templates``.
	"""
	if not templates:
		return templates
	from illumenate_lighting.illumenate_lighting.api.product_projection import (
		images_list,
		resolve_product_images,
	)

	resolved = resolve_product_images(doctype, [t.name for t in templates])
	for t in templates:
		gallery = images_list(resolved.get(t.name))
		t["image"] = gallery[0]["image"] if gallery else None
		t["image_alt"] = gallery[0]["alt_text"] if gallery else ""
		t["gallery"] = gallery
		t["gallery_json"] = json.dumps(gallery)
	return templates


@frappe.whitelist()
def get_configurator_markup(product_category="Linear Fixture", product_slug=None, selected_template=None):
	"""Render the reusable scoped-class configurator partial for embedding
	outside the portal page (e.g. the desk Quotation / Sales Order dialog).

	The markup is wired to the IllConfigurator.Fixture / TapeNeon / LedSheet / Kit /
	Driver / DriverController classes:
	  - Linear Fixture -> templates/includes/configurator_fixture_form.html
	  - LED Tape / COB Tape / LED Neon -> templates/includes/configurator_tape_neon_form.html
	  - LED Sheet -> templates/includes/configurator_led_sheet_form.html
	  - Extrusion Kit / Driver / Controller -> configurator_kit_form.html /
	    configurator_driver_form.html / configurator_driver_controller_form.html,
	    rendered without their schedule target and line details

	The caller mounts the returned HTML inside a host element carrying
	`.ill-configurator.ill-configurator-fixture` (fixtures),
	`.ill-configurator.ill-configurator-tape-neon` (tape/neon) or
	`.ill-configurator.ill-configurator-sheet` (LED sheet) and instantiates
	the matching class against that root element.
	"""
	if frappe.session.user == "Guest":
		frappe.throw("Please login to configure fixtures", frappe.PermissionError)

	from illumenate_lighting.illumenate_lighting.portal.access import require_catalog_access

	require_catalog_access()
	from illumenate_lighting.illumenate_lighting.portal.site_flags import build_preview_enabled

	build_preview = build_preview_enabled()
	product_category = _normalize_product_category(product_category)
	if product_category in ("Extrusion Kit", "Driver", "Controller", PRE_ASSEMBLED):
		# Embedded: the desk dialog collects the line details and owns the save.
		context = {"embedded": True, "selected_template": selected_template, "can_save": True, "show_pricing": True}
		if product_category == PRE_ASSEMBLED:
			context["preassembled_templates"] = _get_pre_assembled_templates()
			return frappe.render_template(
				"illumenate_lighting/templates/includes/configurator_stock_fixture_form.html", context
			)
		if product_category == "Extrusion Kit":
			return frappe.render_template("illumenate_lighting/templates/includes/configurator_kit_form.html", context)
		if product_category == "Driver":
			context["driver_templates"] = _get_driver_templates()
			return frappe.render_template("illumenate_lighting/templates/includes/configurator_driver_form.html", context)
		context["family_products"] = _controller_products()
		return frappe.render_template("illumenate_lighting/templates/includes/configurator_driver_controller_form.html", context)
	if product_category == "LED Sheet":
		from illumenate_lighting.illumenate_lighting.api.portal import get_led_sheet_templates
		from illumenate_lighting.illumenate_lighting.portal.site_flags import sheet_server_options_enabled

		context = {
			"templates": get_led_sheet_templates().get("templates", []),
			"selected_template": selected_template,
			"can_save": True,
			"show_pricing": True,
			"sheet_server_options": sheet_server_options_enabled(),
			"build_preview": build_preview,
		}
		return frappe.render_template(
			"illumenate_lighting/templates/includes/configurator_led_sheet_form.html", context
		)

	if product_category == "Linear Fixture":
		templates = _get_linear_fixture_templates()
		context = {
			"templates": templates,
			"selected_template": selected_template,
			"product_slug": product_slug or "",
			"can_save": True,
			"show_pricing": True,
			"build_preview": build_preview,
		}
		return frappe.render_template(
			"illumenate_lighting/templates/includes/configurator_fixture_form.html", context
		)

	templates = _get_tape_neon_templates(product_category)
	context = {
		"is_tape_neon": True, "is_tape": product_category in TAPE_CATEGORIES, "is_neon": product_category == "LED Neon",
		"is_led_sheet": False, "product_category": product_category,
		"title": "Configure " + product_category, "templates": templates, "has_templates": bool(templates),
		"selected_template": selected_template, "show_pricing": True,
		"can_save": True, "schedule_name": "", "line_idx": None, "has_quiz_handoff": False,
		"embedded": True,
		"build_preview": build_preview,
	}
	return frappe.render_template("illumenate_lighting/templates/includes/configurator_coordinator_form.html", context)
