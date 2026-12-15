app_name = "illumenate_lighting"
app_title = "ilLumenate Lighting"
app_publisher = "ilLumenate Lighting"
app_description = "Custom code for ilLumenate Lighting ERPNext"
app_email = "hi@illumenate.lighting"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "illumenate_lighting",
# 		"logo": "/assets/illumenate_lighting/logo.png",
# 		"title": "ilLumenate Lighting",
# 		"route": "/illumenate_lighting",
# 		"has_permission": "illumenate_lighting.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# Bundles (public/js/*.bundle.js, public/css/*.bundle.scss) are built by
# `bench build` into content-hashed files so browsers never serve a stale copy
# (plain /assets paths are cached for a year with `immutable`).
app_include_css = ["illumenate_desk.bundle.css"]
# shared_configurator + fixture_steps + tape_neon_steps + desk/dialog/*
# ("Configure & Add Fixture" dialog for Quotation / Sales Order, and document-only
# for Purchase Order / Request for Quotation / Material Request / Work Order).
app_include_js = ["illumenate_desk.bundle.js"]

# include js, css files in header of web template
# Font Awesome 6 Free, self-hosted (UI-6). The v4 shims keep the portal's `fa fa-*` class
# names and `font-family: FontAwesome` rules working on the v6 fonts.
web_include_css = [
	"/assets/illumenate_lighting/vendor/fontawesome/css/all.min.css",
	"/assets/illumenate_lighting/vendor/fontawesome/css/v4-shims.min.css",
	"/assets/illumenate_lighting/vendor/fontawesome/css/v4-font-face.min.css",
	"illumenate_web.bundle.css",
]
# Portal scripts; the configurator is illumenate_configurator.bundle.js, included
# only by the configure and schedule pages (UI-6).
web_include_js = ["illumenate_web.bundle.js"]

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "illumenate_lighting/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {"ilL-Product-Verification-Request": "public/js/desk_conversation.js", "ilL-Portal-Delivery": "public/js/portal_delivery.js", "Issue": "public/js/desk_conversation.js", "ilL-Document-Request": "public/js/desk_conversation.js", "ilL-Quote-Request": ["public/js/quote_request.js", "public/js/desk_conversation.js"], "Sales Order": ["public/js/sales_order.js", "public/js/desk_conversation.js", "public/js/line_power.js", "public/js/order_stage.js"],
    "ilL-Order-Intake": "public/js/desk_conversation.js", "ilL-Order-Change": "public/js/desk_conversation.js", "Quotation": ["public/js/quotation.js", "public/js/line_power.js", "public/js/order_stage.js"], "Purchase Order": "public/js/supplier_parts.js", "Request for Quotation": "public/js/supplier_parts.js",
    "ilL-Webflow-Product": ["public/js/product_publication.js", "public/js/product_media.js", "public/js/product_clone.js", "public/js/webflow_sync.js", "public/js/webflow_approval.js", "public/js/webflow_auto_push.js", "public/js/publication_history.js"], "ilL-Publish-Job": "public/js/product_publication.js", "ilL-Webflow-Gallery": "public/js/gallery_publication.js"}
# Create Shipment on Delivery Note; Create Labels / Void Label on Shipment (api/shipping.py).
doctype_js.update({"Delivery Note": "public/js/delivery_note_shipping.js", "Shipment": "public/js/shipment.js"})
doctype_list_js = {"Item": "public/js/item_list.js"}
# Stage column colours on the Sales Order, Quotation and Helpdesk ticket lists (api/order_stage.py,
# helpdesk_stage.py), and the stage pill on the ticket's desk form.
doctype_list_js.update({_name: "public/js/order_stage_list.js" for _name in ("Sales Order", "Quotation", "HD Ticket")})
doctype_js.update({"HD Ticket": "public/js/order_stage.js"})
# "Link Helpdesk Tickets" button; it hides itself when Helpdesk is not installed.
for _name in ("Quotation", "Sales Order", "Sales Invoice", "ilL-Project", "ilL-Project-Fixture-Schedule"):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/helpdesk_tickets.js"]
# Desk record -> portal page, and portal request list indicators (DESK-4, DESK-5).
for _name in (
    "ilL-Project", "ilL-Project-Fixture-Schedule", "ilL-Quote-Request", "ilL-Quote-Offer",
    "ilL-Order-Intake", "ilL-Document-Request", "Issue", "Sales Order",
    "ilL-Order-Change", "ilL-Drawing-Review", "ilL-Portal-Message", "ilL-Account-Request", "ilL-Portal-Invitation",
):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/desk_portal_links.js"]
# Draw-to-quote: staff import an AutoCAD drawing package from the schedule form (CAD toolkit plan 2.8).
for _name in ("ilL-Project-Fixture-Schedule",):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/desk_drawing_import.js"]
doctype_list_js.update({_name: "public/js/portal_request_list.js" for _name in (
    "ilL-Quote-Request", "ilL-Order-Intake", "ilL-Order-Change", "ilL-Document-Request",
)})
doctype_js.update({name: "public/js/authoring_readiness.js" for name in (
    "ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-LED-Sheet-Template",
    "ilL-Driver-Template", "ilL-Controller-Template",
)})
for _name in (
    "ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-LED-Sheet-Template",
    "ilL-Driver-Template", "ilL-Controller-Template", "ilL-Extrusion-Kit-Template",
):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/template_documents.js", "public/js/template_webflow_link.js", "public/js/webflow_sync.js", "public/js/template_spec_sheet.js", "public/js/template_spec_preview.js", "public/js/product_media.js", "public/js/product_clone.js", "public/js/template_sidebar.js", "public/js/publication_history.js"]
# "Configure & Add Fixture" (document-only) on purchasing / manufacturing documents.
for _name in ("Purchase Order", "Request for Quotation", "Material Request", "Work Order"):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/configured_build_docs.js"]
# "Supplier Parts" button on more documents; it edits the Items only (api/supplier_parts.py).
for _name in ("Material Request", "Quotation", "Sales Order", "Supplier Quotation", "Purchase Receipt", "Purchase Invoice"):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/supplier_parts.js"]
# Label queue buttons (labels plan Phase 1): Print / Regenerate / Preview on the Work Order,
# Labels and Generate labels on the Sales Order. Hidden while labels are off.
for _name, _script in (("Work Order", "public/js/work_order_labels.js"), ("Sales Order", "public/js/sales_order_labels.js")):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, _script]
# Availability section under the Items: ship from stock / ready to build / waiting on parts,
# from raw materials (api/availability, docs/COMPONENT_AVAILABILITY_PDR_2026_12.md).
for _name in ("Quotation", "Sales Order"):
    _scripts = doctype_js.get(_name, [])
    _scripts = [_scripts] if isinstance(_scripts, str) else _scripts
    doctype_js[_name] = [*_scripts, "public/js/availability_panel.js"]
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "illumenate_lighting/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# Brand logo in website navbar (replaces default "Home" text)
brand_html = '<img src="/assets/illumenate_lighting/images/nav-logo.png" alt="ilLumenate Lighting" class="ill-nav-logo">'

# website user home page (by Role)
role_home_page = {
	"Dealer": "portal",
	"Website User": "portal",
	"Customer": "portal",
}

# Stable spec sheet links: /spec-sheets/<template>.pdf redirects to the current file (Phase 4).
page_renderer = ["illumenate_lighting.illumenate_lighting.spec_sheet_route.SpecSheetRedirect"]

# Website Route Rules
# -------------------
website_route_rules = [
	{"from_route": "/catalog-builder", "to_route": "catalog_builder"},
	{"from_route": "/catalog-studio", "to_route": "catalog_studio"},
	# Command Center: an app page (templates/pages/command_center); the old Web Page record is unpublished.
	{"from_route": "/command-center", "to_route": "command_center"},
	# Kevin's Desk: private; the page answers 404 unless the desk owner opens the right link.
	{"from_route": "/kd/<slug>", "to_route": "kevins_desk"},
	{"from_route": "/portal/product-verification/<request_name>", "to_route": "product_verification"},
	{"from_route": "/portal/product-finder", "to_route": "product_finder"},
	# Portal main pages
	{"from_route": "/portal", "to_route": "portal"},
	{"from_route": "/portal/", "to_route": "portal"},

	# Projects
	{"from_route": "/portal/projects", "to_route": "ill_projects"},
	{"from_route": "/portal/projects/<project>", "to_route": "project"},
	{"from_route": "/portal/projects/<project>/collaborators", "to_route": "collaborators"},
	{"from_route": "/portal/projects/<project>/schedules/new", "to_route": "schedule"},

	# Schedules (the designer route must precede the schedule route)
	{"from_route": "/portal/schedules/<schedule>/design", "to_route": "system_design"},
	{"from_route": "/portal/schedules/<schedule>/lines/<line_key>/edit", "to_route": "edit_fixture"},
	{"from_route": "/portal/design", "to_route": "system_design"},
	{"from_route": "/portal/schedules/<schedule>", "to_route": "schedule"},

	# Configurator
	{"from_route": "/portal/configure", "to_route": "configure"},
	{"from_route": "/portal/configure/<template>", "to_route": "configure"},
	{"from_route": "/portal/request-dealer-access", "to_route": "request_dealer_access"},
	{"from_route": "/portal/configure-tape", "to_route": "configure_tape"},
	{"from_route": "/portal/configure-neon", "to_route": "configure_tape"},
	{"from_route": "/portal/configure-sheet", "to_route": "configure_sheet"},
	{"from_route": "/configure-sheet", "to_route": "configure_sheet"},
	# Former query-string address; redirects to /portal/schedules/<schedule>/lines/<line_key>/edit.
	{"from_route": "/portal/edit_fixture", "to_route": "edit_fixture"},

	# Product Catalog (signed-in users with catalog access, see access.can_view_catalog)
	{"from_route": "/portal/products", "to_route": "products_catalog"},
	{"from_route": "/portal/products/<slug>", "to_route": "product_detail"},

	# Issued commercial offers
	{"from_route": "/portal/quotes", "to_route": "quotes"},
	{"from_route": "/portal/quotes/<offer>", "to_route": "quote_detail"},
	{"from_route": "/portal/quote-requests/<request>", "to_route": "quote_request_detail"},

	# Orders
	{"from_route": "/portal/orders", "to_route": "orders"},
	{"from_route": "/portal/orders/<order>", "to_route": "order_detail"},

	# Drawings
	{"from_route": "/portal/drawings", "to_route": "drawings"},
	{"from_route": "/portal/drawings/<request>", "to_route": "drawing_detail"},

	# Resources
	{"from_route": "/portal/resources", "to_route": "resources"},
	{"from_route": "/portal/fixture-types", "to_route": "fixture_types"},

	# Support
	{"from_route": "/portal/support", "to_route": "ill_support"},
	{"from_route": "/portal/support/faq", "to_route": "ill_support"},
	{"from_route": "/portal/support/<ticket_name>", "to_route": "support_detail"},

	# Account
	{"from_route": "/portal/account", "to_route": "account"},
	{"from_route": "/portal/accept-invitation", "to_route": "accept_invitation"},
	{"from_route": "/portal/account/notifications", "to_route": "account"},
	{"from_route": "/portal/notifications", "to_route": "ill_notifications"},
]

# Website Redirects
# ------------------
# /portal/configure-webflow was retired in favor of the "Guided Wizard" mode
# of the unified /portal/configure page (same fixture_steps.js / webflow_configurator.py
# backend, just merged into one page). Redirect old links/bookmarks/embeds.
website_redirects = [
	{"source": r"/portal/configure-webflow/(.*)", "target": r"/portal/configure?template=\1&category=Linear Fixture&mode=wizard"},
	{"source": r"/portal/configure-webflow", "target": r"/portal/configure?category=Linear Fixture&mode=wizard"},
	# No kit configurator page exists; send old links to the configurator instead of a 404.
	{"source": r"/portal/configure-kit/(.*)", "target": "/portal/configure?category=Extrusion%20Kit"},
	{"source": r"/portal/configure-kit", "target": "/portal/configure?category=Extrusion%20Kit"},
]

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
jinja = {
	"methods": ["illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_can_view_catalog", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_finder_enabled", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_sanitize_html", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_portal_routes", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_desk_link", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_badge_tone", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_unread_notifications", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_notification_center_enabled", "illumenate_lighting.illumenate_lighting.portal.jinja_methods.ill_portal_client_flags", "illumenate_lighting.illumenate_lighting.helpdesk_links.ill_print_pdf_url", "illumenate_lighting.illumenate_lighting.api.invoice_payments.ill_invoice_payments",
		# Customer and supplier email templates (email_templates/context.py).
		"illumenate_lighting.illumenate_lighting.email_templates.context.ill_email_context",
		"illumenate_lighting.illumenate_lighting.email_templates.context.ill_tracking",
		"illumenate_lighting.illumenate_lighting.email_templates.context.ill_money",
		"illumenate_lighting.illumenate_lighting.email_templates.context.ill_date",
		# ilL print formats (printing.py; layout in templates/print/ill_print.html).
		"illumenate_lighting.illumenate_lighting.printing.ill_print_address",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_fonts",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_build",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_company",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_contact",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_discount",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_item_images",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_msrp",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_note",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_order_line",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_packed",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_person",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_phone",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_pricing",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_project",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_tracking",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_qty",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_qty_parts",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_references",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_schedule",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_schedule_prices",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_sections",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_specs",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_supplier_parts",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_terms",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_terms_columns",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_totals",
		"illumenate_lighting.illumenate_lighting.printing.ill_print_warehouse",
		# The branded email card and sign-in emails (templates/emails/, email_templates/brand.py).
		"illumenate_lighting.illumenate_lighting.email_templates.brand.ill_email_brand",
		"illumenate_lighting.illumenate_lighting.email_templates.brand.ill_link_lifetime",
		"illumenate_lighting.illumenate_lighting.email_templates.brand.ill_is_staff"],
}

# One route contract for Desk scripts (hardening plan 7.1).
extend_bootinfo = ["illumenate_lighting.illumenate_lighting.portal.routes.extend_bootinfo"]
# The email composer picks the purchasing mailbox as From on purchasing documents.
extend_bootinfo.append("illumenate_lighting.illumenate_lighting.email_templates.purchasing_mail.extend_bootinfo")

# Installation
# ------------

# before_install = "illumenate_lighting.install.before_install"
after_install = "illumenate_lighting.illumenate_lighting.install.after_install"
before_migrate = "illumenate_lighting.portal_workspace.before_migrate"
after_migrate = [
	"illumenate_lighting.portal_workspace.after_migrate",
	# Helpdesk ticket -> Project / Fixture Schedule / Quotation / Sales Order / Sales Invoice links, once Helpdesk is installed.
	"illumenate_lighting.illumenate_lighting.helpdesk_links.after_migrate",
	# Copy the Command Center page JS/CSS and gateway Server Script from command_center/ into the site.
	"illumenate_lighting.command_center_sync.sync",
]

# Fixtures
# --------
# Fixtures are records that get inserted during app installation
# `bench export-fixtures` writes these into illumenate_lighting/fixtures/, and every
# `bench migrate` imports that directory and overwrites matching records. Keep each
# entry filtered to records this app owns: an unfiltered Custom Field entry would
# ship ERPNext, HRMS and CRM fields and overwrite them on every site.
#
# List only configuration the app controls and staff should not edit. Data the team
# maintains (request types, attribute lists, Webflow categories, LED sheet specs and
# templates, drivers, Items, job titles) must stay out: once exported, every migrate
# would reset it and discard their edits. Seed such data with an insert-if-missing patch.
fixtures = [
	{"dt": "Role", "filters": [["name", "in", ["Dealer"]]]},
	{"dt": "Workflow", "filters": [["name", "in", ["ILL Document Request Workflow"]]]},
	# Custom fields this app owns. Most are created by patches instead.
	{"dt": "Custom Field", "filters": [["module", "=", "ilLumenate Lighting"]]},
	# Workspace for sidebar navigation
	{"dt": "Workspace", "filters": [["module", "=", "ilLumenate Lighting"]]},
	# Dashboard number cards for the ilLumenate Lighting workspace
	{"dt": "Number Card", "filters": [["module", "=", "ilLumenate Lighting"]]},
]

# Uninstallation
# ------------

# before_uninstall = "illumenate_lighting.uninstall.before_uninstall"
# after_uninstall = "illumenate_lighting.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "illumenate_lighting.utils.before_app_install"
# after_app_install = "illumenate_lighting.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "illumenate_lighting.utils.before_app_uninstall"
# after_app_uninstall = "illumenate_lighting.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "illumenate_lighting.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

permission_query_conditions = {
	"ilL-Catalog-Changeset": "illumenate_lighting.illumenate_lighting.doctype.ill_catalog_changeset.ill_catalog_changeset.get_permission_query_conditions",
	"ilL-Catalog-Recipe": "illumenate_lighting.illumenate_lighting.doctype.ill_catalog_recipe.ill_catalog_recipe.get_permission_query_conditions",
	"ilL-Configurator-Session": "illumenate_lighting.illumenate_lighting.portal.product_finder.sessions.get_permission_query_conditions",
	"ilL-Product-Verification-Request": "illumenate_lighting.illumenate_lighting.portal.product_finder.verification.get_permission_query_conditions",
	"ilL-Order-Change": "illumenate_lighting.illumenate_lighting.portal.order_changes.get_permission_query_conditions",
	"ilL-Account-Request": "illumenate_lighting.illumenate_lighting.portal.accounts.query_conditions",
	"ilL-Line-Document": "illumenate_lighting.illumenate_lighting.portal.line_documents.query_conditions",
	"ilL-Configured-Group": "illumenate_lighting.illumenate_lighting.doctype.ill_configured_group.ill_configured_group.get_permission_query_conditions",
	"ilL-Portal-Message": "illumenate_lighting.illumenate_lighting.portal.conversations.get_permission_query_conditions",
	"ilL-Quote-Offer": "illumenate_lighting.illumenate_lighting.portal.offers.get_permission_query_conditions",
	"ilL-Quote-Request": "illumenate_lighting.illumenate_lighting.portal.quotes.get_permission_query_conditions",
	"ilL-Export-Job": "illumenate_lighting.illumenate_lighting.doctype.ill_export_job.ill_export_job.get_permission_query_conditions",
	"ilL-Project": "illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project.get_permission_query_conditions",
	"ilL-Project-Party": "illumenate_lighting.illumenate_lighting.portal.project_parties.query_conditions",
	"ilL-Project-Fixture-Schedule": "illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule.get_permission_query_conditions",
	"ilL-Document-Request": "illumenate_lighting.illumenate_lighting.doctype.ill_document_request.ill_document_request.get_permission_query_conditions",
	"ilL-Portal-User-Settings": "illumenate_lighting.illumenate_lighting.doctype.ill_portal_user_settings.ill_portal_user_settings.get_permission_query_conditions",
	"ilL-System-Design": "illumenate_lighting.illumenate_lighting.doctype.ill_system_design.ill_system_design.get_permission_query_conditions",
	"Sales Order": "illumenate_lighting.illumenate_lighting.dealer_permissions.sales_order_query_conditions",
	"Customer": "illumenate_lighting.illumenate_lighting.portal.master_scope.customer_query_conditions",
	"Contact": "illumenate_lighting.illumenate_lighting.portal.master_scope.contact_query_conditions",
	"Address": "illumenate_lighting.illumenate_lighting.portal.master_scope.address_query_conditions",
	# Internal Only templates are hidden from everyone but staff.
	"ilL-Fixture-Template": "illumenate_lighting.illumenate_lighting.portal_listing.fixture_template_conditions",
	"ilL-Tape-Neon-Template": "illumenate_lighting.illumenate_lighting.portal_listing.tape_neon_template_conditions",
	"ilL-LED-Sheet-Template": "illumenate_lighting.illumenate_lighting.portal_listing.led_sheet_template_conditions",
	"ilL-Extrusion-Kit-Template": "illumenate_lighting.illumenate_lighting.portal_listing.extrusion_kit_template_conditions",
	"ilL-Driver-Template": "illumenate_lighting.illumenate_lighting.portal_listing.driver_template_conditions",
	"ilL-Controller-Template": "illumenate_lighting.illumenate_lighting.portal_listing.controller_template_conditions",
}

has_permission = {
	"ilL-Catalog-Changeset": "illumenate_lighting.illumenate_lighting.doctype.ill_catalog_changeset.ill_catalog_changeset.has_permission",
	"ilL-Catalog-Recipe": "illumenate_lighting.illumenate_lighting.doctype.ill_catalog_recipe.ill_catalog_recipe.has_permission",
	"ilL-Configurator-Session": "illumenate_lighting.illumenate_lighting.portal.product_finder.sessions.has_permission",
	"ilL-Product-Verification-Request": "illumenate_lighting.illumenate_lighting.portal.product_finder.verification.has_permission",
	"ilL-Order-Change": "illumenate_lighting.illumenate_lighting.portal.order_changes.has_permission",
	"ilL-Account-Request": "illumenate_lighting.illumenate_lighting.portal.accounts.has_permission",
	"ilL-Line-Document": "illumenate_lighting.illumenate_lighting.portal.line_documents.has_permission",
	"ilL-Configured-Group": "illumenate_lighting.illumenate_lighting.doctype.ill_configured_group.ill_configured_group.has_permission",
	"ilL-Portal-Message": "illumenate_lighting.illumenate_lighting.portal.conversations.has_permission",
	"ilL-Quote-Offer": "illumenate_lighting.illumenate_lighting.portal.offers.has_permission",
	"ilL-Export-Job": "illumenate_lighting.illumenate_lighting.doctype.ill_export_job.ill_export_job.has_permission",
	"File": "illumenate_lighting.illumenate_lighting.portal.private_file.portal_file_permission",
	"ilL-Portal-Upload": "illumenate_lighting.illumenate_lighting.portal.files.has_permission",
	"ilL-Quote-Request": "illumenate_lighting.illumenate_lighting.portal.quotes.has_permission",
	"ilL-Project": "illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project.has_permission",
	"ilL-Project-Party": "illumenate_lighting.illumenate_lighting.portal.project_parties.has_permission",
	"ilL-Project-Fixture-Schedule": "illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule.has_permission",
	"ilL-Document-Request": "illumenate_lighting.illumenate_lighting.doctype.ill_document_request.ill_document_request.has_permission",
	"ilL-Portal-User-Settings": "illumenate_lighting.illumenate_lighting.doctype.ill_portal_user_settings.ill_portal_user_settings.has_permission",
	"ilL-System-Design": "illumenate_lighting.illumenate_lighting.doctype.ill_system_design.ill_system_design.has_permission",
	"Sales Order": "illumenate_lighting.illumenate_lighting.dealer_permissions.sales_order_has_permission",
	"Customer": "illumenate_lighting.illumenate_lighting.portal.master_scope.customer_has_permission",
	"Contact": "illumenate_lighting.illumenate_lighting.portal.master_scope.contact_has_permission",
	"Address": "illumenate_lighting.illumenate_lighting.portal.master_scope.address_has_permission",
	"ilL-Fixture-Template": "illumenate_lighting.illumenate_lighting.portal_listing.template_has_permission",
	"ilL-Tape-Neon-Template": "illumenate_lighting.illumenate_lighting.portal_listing.template_has_permission",
	"ilL-LED-Sheet-Template": "illumenate_lighting.illumenate_lighting.portal_listing.template_has_permission",
	"ilL-Extrusion-Kit-Template": "illumenate_lighting.illumenate_lighting.portal_listing.template_has_permission",
	"ilL-Driver-Template": "illumenate_lighting.illumenate_lighting.portal_listing.template_has_permission",
	"ilL-Controller-Template": "illumenate_lighting.illumenate_lighting.portal_listing.template_has_permission",
}

# Website/Portal Permissions
has_website_permission = {
	"ilL-Project": "illumenate_lighting.illumenate_lighting.doctype.ill_project.ill_project.has_website_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {
	"File": "illumenate_lighting.illumenate_lighting.portal.private_file.PortalFile",
	"Email Queue": "illumenate_lighting.illumenate_lighting.portal.email_queue.PortalEmailQueue",
	# Suppliers reply to RFQ emails: no portal link, no Website User / password email.
	"Request for Quotation": "illumenate_lighting.illumenate_lighting.email_templates.rfq.ILLRequestForQuotation",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Issue": {"validate": "illumenate_lighting.illumenate_lighting.portal.support.validate_owner"},
	# Product and template images get WebP derivatives in the background (plan 5.8).
	"File": {"after_insert": "illumenate_lighting.illumenate_lighting.api.media_derivatives.on_file_insert"},
	# Helpdesk: a ticket linked to an invoice or order also gets its order, quote, schedule and project,
	# then takes the Stage of that order (else quote) unless its Stage Override is set.
	"HD Ticket": {"validate": [
		"illumenate_lighting.illumenate_lighting.helpdesk_links.fill_upstream",
		"illumenate_lighting.illumenate_lighting.helpdesk_stage.on_validate",
	]},
	"ilL-Project-Fixture-Schedule": {"on_update": ["illumenate_lighting.illumenate_lighting.portal.drawing_impact.on_build_update", "illumenate_lighting.illumenate_lighting.portal.product_finder.verification.cancel_orphans",
		# Draft Quotations / Sales Orders linked to the schedule follow its lines.
		"illumenate_lighting.illumenate_lighting.api.schedule_sync.on_schedule_update"]},
	"Work Order": {
		"before_insert": [
			"illumenate_lighting.illumenate_lighting.api.material_planning.guard_planned_work_order",
			# Manufacturing difficulty for the quantity being built (Production Board).
			"illumenate_lighting.illumenate_lighting.api.build_points.on_work_order_insert",
		],
		"before_submit": "illumenate_lighting.illumenate_lighting.portal.drawing_review.before_work_order_submit",
		# Sales Order Stage (Needs Work Orders / Pend-Prod / In-Prod / Pend-Ship).
		"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh",
		# Label queue (labels plan Phase 1): queue on create, re-plan when qty/item/order/date
		# change, cancel or void on cancel and delete. Flag-gated, never raises.
		"after_insert": "illumenate_lighting.illumenate_lighting.api.labels.on_work_order_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.labels.on_work_order_update",
		"on_cancel": "illumenate_lighting.illumenate_lighting.api.labels.on_work_order_cancel",
		"on_trash": "illumenate_lighting.illumenate_lighting.api.labels.on_work_order_trash",
	},
	# Count each new BOM's pinned build (conductors, wet runs, jumpers, assembly).
	"BOM": {"on_submit": "illumenate_lighting.illumenate_lighting.api.build_points.on_bom_submit"},
	"Production Plan": {"validate": "illumenate_lighting.illumenate_lighting.api.material_planning.validate_production_plan"},
	"Purchase Invoice": {
		# QuickBooks first; then purchasing fills shipment cost lines that link this bill.
		"on_submit": [
			"illumenate_lighting.illumenate_lighting.api.qbo_bills.on_submit",
			"illumenate_lighting.illumenate_lighting.api.purchasing.on_invoice_submit",
		],
		"on_cancel": "illumenate_lighting.illumenate_lighting.api.qbo_bills.on_cancel",
	},
	# Purchasing board: a full receipt marks the PO Delivered and joins its open inbound shipment.
	# Received parts can end Waiting for parts / Paint on a Sales Order's Stage.
	"Purchase Receipt": {"on_submit": "illumenate_lighting.illumenate_lighting.api.purchasing.on_receipt_submit", "on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh"},
	# Material transfers and manufacture entries move Sales Orders into In-Prod and Pend-Ship.
	"Stock Entry": {"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh"},
	# Counted stock changes what is free for the Availability refresh.
	"Stock Reconciliation": {"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh"},
	# A paid Proforma order leaves Proforma - Awaiting Payment.
	"Payment Entry": {"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh"},
	"Communication": {
		# Purchasing mailbox: supplier email leaves from purchasing@; new email in that inbox is
		# linked to the document it names and to the sender's Supplier (email_templates/purchasing_mail.py).
		"before_insert": "illumenate_lighting.illumenate_lighting.email_templates.purchasing_mail.on_communication_before_insert",
		# An email sent from a submitted Purchase Order marks it Sent to the vendor.
		"after_insert": "illumenate_lighting.illumenate_lighting.api.purchasing.on_communication",
	},
	# A blank Purchasing Email takes the primary contact's email.
	"Supplier": {"validate": "illumenate_lighting.illumenate_lighting.email_templates.recipients.fill_supplier_purchasing_email"},
	# Tables that Quill would break (email_templates/blocks.py rules) get a warning on save.
	"Email Template": {"validate": "illumenate_lighting.illumenate_lighting.email_templates.editor_check.warn_if_not_editor_safe"},
	# A submitted or ordered Material Request changes availability ("requested" vs "short").
	"Material Request": {"before_insert": "illumenate_lighting.illumenate_lighting.api.material_planning.validate_material_request", "on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh"},
	"Quotation": {
		# Configured rows follow their Item's build, then a draft linked to a Fixture
		# Schedule pushes its row changes onto the schedule.
		"validate": [
			"illumenate_lighting.illumenate_lighting.api.build_links.follow_items",
			"illumenate_lighting.illumenate_lighting.api.schedule_sync.on_transaction_validate",
			# Stage: Drafting, or the override.
			"illumenate_lighting.illumenate_lighting.api.order_stage.quotation_validate",
			# Last: schedule sync can rescale row quantities. Spec and load under tape/neon/sheet rows.
			"illumenate_lighting.illumenate_lighting.api.line_power.stamp_line_power",
		],
		# Only a submitted Quotation linked to an intake creates a portal offer.
		"before_submit": [
			"illumenate_lighting.illumenate_lighting.portal.offers.before_submit",
			# Stage: Sent; clears a drafting override (Waiting on Info / Vendor).
			"illumenate_lighting.illumenate_lighting.api.order_stage.quotation_before_submit",
		],
		"before_update_after_submit": "illumenate_lighting.illumenate_lighting.api.order_stage.quotation_before_update_after_submit",
		"on_submit": "illumenate_lighting.illumenate_lighting.portal.offers.on_submit",
		# Last on every save, submit and cancel: linked Helpdesk tickets follow a stage change.
		"on_change": "illumenate_lighting.illumenate_lighting.helpdesk_stage.propagate",
		"on_cancel": ["illumenate_lighting.illumenate_lighting.portal.offers.on_cancel",
			"illumenate_lighting.illumenate_lighting.api.desk_configurator.on_quotation_cancel",
			"illumenate_lighting.illumenate_lighting.api.order_stage.quotation_on_cancel"],
	},
	"Sales Order": {
		# Before ERPNext's own check: payment rows copied from an older Quotation can be due
		# before the order date; move them forward (by their Payment Term, else to today).
		"before_validate": "illumenate_lighting.illumenate_lighting.api.payment_schedule_dates.fix_past_due_dates",
		"validate": [
			"illumenate_lighting.illumenate_lighting.api.build_links.follow_items",
			"illumenate_lighting.illumenate_lighting.portal.order_review.validate_order",
			"illumenate_lighting.illumenate_lighting.api.schedule_sync.on_transaction_validate",
			# After follow_items, so each line is counted against the BOM it now pins.
			"illumenate_lighting.illumenate_lighting.api.build_points.roll_up_sales_order",
			# Stage: Pending Approval, or the override.
			"illumenate_lighting.illumenate_lighting.api.order_stage.sales_order_validate",
			# Last: schedule sync can rescale row quantities. Spec and load under tape/neon/sheet rows.
			"illumenate_lighting.illumenate_lighting.api.line_power.stamp_line_power",
		],
		"before_update_after_submit": [
			"illumenate_lighting.illumenate_lighting.portal.order_review.validate_order",
			# "Update Items" changes qty / UOM on a submitted order without running validate.
			"illumenate_lighting.illumenate_lighting.api.line_power.stamp_line_power",
			# Stage Override shows at once; worked-out stages come from the queued refresh.
			"illumenate_lighting.illumenate_lighting.api.order_stage.sales_order_before_update_after_submit",
		],
		# Submit, cancel and after-submit edits queue one stage refresh of all open orders;
		# linked Helpdesk tickets follow a stage change (a new order takes over its quote's tickets).
		"on_change": [
			"illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh",
			"illumenate_lighting.illumenate_lighting.helpdesk_stage.propagate",
		],
		"on_update": "illumenate_lighting.illumenate_lighting.portal.drawing_impact.on_build_update",
		"on_update_after_submit": "illumenate_lighting.illumenate_lighting.portal.drawing_impact.on_build_update",
		"before_submit": "illumenate_lighting.illumenate_lighting.portal.order_review.before_submit",
		"on_submit": [
			"illumenate_lighting.illumenate_lighting.portal.order_review.on_submit",
			"illumenate_lighting.illumenate_lighting.api.manufacturing_generator.on_sales_order_submit",
			"illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule.on_sales_order_submit",
			# Order confirmation email, queued after commit; off until ilL-Email-Settings enables it.
			"illumenate_lighting.illumenate_lighting.email_templates.auto_send.on_sales_order_submit",
		],
		"on_cancel": [
			"illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule.on_sales_order_cancel",
			"illumenate_lighting.illumenate_lighting.api.order_stage.sales_order_on_cancel",
		],
		"on_trash": [
			"illumenate_lighting.illumenate_lighting.portal.order_review.on_trash",
			"illumenate_lighting.illumenate_lighting.doctype.ill_project_fixture_schedule.ill_project_fixture_schedule.on_sales_order_trash",
		],
	},
	"Delivery Note": {
		"validate": "illumenate_lighting.illumenate_lighting.portal.commercial_lineage.validate",
		"on_submit": [
			"illumenate_lighting.illumenate_lighting.portal.notifications.on_delivery_note_submit",
			# Shipment email to non-portal contacts, queued after commit; off until enabled.
			"illumenate_lighting.illumenate_lighting.email_templates.auto_send.on_delivery_note_submit",
		],
		# Partially Shipped / Shipped / In Transit on the Sales Order's Stage.
		"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh",
	},
	# Outbound shipping: one row per box, surcharge flags, no submit without usable parcels,
	# no cancel while EasyPost labels are bought (api/shipping.py).
	"Shipment": {
		"validate": "illumenate_lighting.illumenate_lighting.api.shipping.shipment_validate",
		"before_submit": "illumenate_lighting.illumenate_lighting.api.shipping.shipment_before_submit",
		"before_cancel": "illumenate_lighting.illumenate_lighting.api.shipping.shipment_before_cancel",
	},
	"Sales Invoice": {
		"validate": "illumenate_lighting.illumenate_lighting.portal.commercial_lineage.validate",
		# Billing completes an order; payment ends Proforma - Awaiting Payment.
		"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh",
	},
	"Purchase Order": {
		"before_validate": "illumenate_lighting.illumenate_lighting.api.purchase_order.allow_blank_schedule_date",
		# Purchasing board: lead time, ETA, freight mode and vendor status on new POs.
		"before_insert": "illumenate_lighting.illumenate_lighting.api.purchasing.prefill_po_tracking",
		"on_submit": "illumenate_lighting.illumenate_lighting.api.purchasing.on_po_submit",
		"validate": [
			# A blank contact_email defaults to the Supplier's Purchasing Email.
			"illumenate_lighting.illumenate_lighting.email_templates.recipients.fill_purchase_order_email",
			# Blank supplier part number / description on a line come from the Item.
			"illumenate_lighting.illumenate_lighting.api.supplier_parts.fill_line_supplier_parts",
		],
		# Line supplier part details that differ from the Item are saved to the Item.
		"on_update": "illumenate_lighting.illumenate_lighting.api.supplier_parts.save_line_supplier_parts",
		# Paint POs and part ETAs feed the Sales Order's Stage.
		"on_change": "illumenate_lighting.illumenate_lighting.api.order_stage.queue_refresh",
	},
	"Request for Quotation": {
		"validate": [
			# Blank RFQ supplier emails default to the Supplier's Purchasing Email.
			"illumenate_lighting.illumenate_lighting.email_templates.recipients.fill_rfq_supplier_emails",
			"illumenate_lighting.illumenate_lighting.api.supplier_parts.fill_line_supplier_parts",
		],
		"on_update": "illumenate_lighting.illumenate_lighting.api.supplier_parts.save_line_supplier_parts",
	},
	# Webflow sync events for attribute doctypes
	"ilL-Attribute-CCT": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-CRI": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Certification": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Dimming Protocol": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Endcap Color": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Endcap Style": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Environment Rating": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Feed-Direction": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Finish": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-IP Rating": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Joiner Angle": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Joiner System": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Lead Time Class": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Leader Cable": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-LED Package": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Lens Appearance": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Lens Interface Type": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Mounting Method": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Output Level": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Output Voltage": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Power Feed Type": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Pricing Class": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-SDCM": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	"ilL-Attribute-Series": {
		"after_insert": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_insert",
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_attribute_update",
	},
	# Webflow product and category sync events
	"ilL-Webflow-Product": {
		"on_update": [
			"illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_product_update",
			# A restore, or archiving a page that was ever published, waits for approval (plan 4.19).
			"illumenate_lighting.illumenate_lighting.webflow_approvals.on_product_update",
			# A synced product pushes to Webflow 2 minutes after its last save (plan 4.19 Q2).
			"illumenate_lighting.illumenate_lighting.webflow_auto_push.on_product_update",
		],
	},
	# A changed gallery shows as unreviewed before n8n claims its next job (gallery sync spec 6a).
	"ilL-Webflow-Gallery": {
		"on_update": "illumenate_lighting.illumenate_lighting.api.gallery_publication.invalidate_gallery",
	},
	# Only the Webflow Product's own Webflow Status raises approvals; template status changes
	# push to the linked product as usual (owner, 2026-11-06).
	"ilL-Webflow-Category": {
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_category_update",
	},
	# Per-brand cache invalidation
	"ilL-Webflow-Brand": {
		"on_update": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_brand_update",
		"on_trash": "illumenate_lighting.illumenate_lighting.api.webflow_sync_events.on_brand_update",
	},
}

# Scheduled Tasks
# ---------------

scheduler_events = {"hourly": ["illumenate_lighting.illumenate_lighting.api.qbo_bills.send_pending"], "daily": ["illumenate_lighting.illumenate_lighting.portal.product_finder.sessions.expire_sessions", "illumenate_lighting.illumenate_lighting.portal.offers.remind_expiring", "illumenate_lighting.illumenate_lighting.portal.staff_notifications.overdue_digest"], "cron": {"*/5 * * * *": ["illumenate_lighting.illumenate_lighting.portal.outbox.dispatch", "illumenate_lighting.illumenate_lighting.portal.packet_jobs.recover"], "* * * * *": ["illumenate_lighting.illumenate_lighting.webflow_auto_push.tick", "illumenate_lighting.illumenate_lighting.api.gallery_publication.tick"], "*/10 6-17 * * 1-5": ["illumenate_lighting.kevins_desk.tasks.warm"],
	# Sales Order, Quotation and Helpdesk ticket Stage: catches Close / On Hold / expiry / replies that run no hooks.
	"*/15 * * * *": ["illumenate_lighting.illumenate_lighting.api.order_stage.refresh_all"]}}

# Testing
# -------

# before_tests = "illumenate_lighting.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "illumenate_lighting.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "illumenate_lighting.task.get_dashboard_data"
# }
# Linked Helpdesk tickets under Connections (only when Helpdesk is installed).
override_doctype_dashboards = {
	"Quotation": "illumenate_lighting.illumenate_lighting.helpdesk_links.quotation_dashboard",
	"Sales Order": "illumenate_lighting.illumenate_lighting.helpdesk_links.sales_order_dashboard",
	"Sales Invoice": "illumenate_lighting.illumenate_lighting.helpdesk_links.sales_invoice_dashboard",
	"ilL-Project": "illumenate_lighting.illumenate_lighting.helpdesk_links.project_dashboard",
	"ilL-Project-Fixture-Schedule": "illumenate_lighting.illumenate_lighting.helpdesk_links.fixture_schedule_dashboard",
}

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# Portal notification events are retained evidence (they refuse deletion) and
# point at their subject by Dynamic Link, like Communication. Without this a
# rejected or withdrawn draft Sales Order could never be deleted once its
# decision email was queued.
# A waiting automatic Webflow push never blocks deleting its product; the tick drops it.
# Label print jobs keep their history (voided on delete), so they never block deleting a
# draft Work Order or Sales Order.
ignore_links_on_delete = ["ilL-Portal-Event", "ilL-Webflow-Auto-Push", "ilL-Label-Print-Job"]

# Request Events
# ----------------
# before_request = ["illumenate_lighting.utils.before_request"]
after_request = ["illumenate_lighting.illumenate_lighting.utils.after_request"]

# Job Events
# ----------
# before_job = ["illumenate_lighting.utils.before_job"]
# after_job = ["illumenate_lighting.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"illumenate_lighting.auth.validate"
# ]

# CORS Configuration
# ------------------
# CORS headers are injected by the after_request hook in
# illumenate_lighting.illumenate_lighting.utils.after_request
# Allowed origins are defined in ALLOWED_ORIGINS in that module.

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Invalidate the shared catalog stamp without replacing existing publication hooks.
_finder_fact_doctypes = ['Item', 'ilL-Attribute-CCT', 'ilL-Attribute-CRI', 'ilL-Attribute-Certification', 'ilL-Attribute-Controller Type', 'ilL-Attribute-Dimming Protocol', 'ilL-Attribute-Endcap Color', 'ilL-Attribute-Endcap Style', 'ilL-Attribute-Environment Rating', 'ilL-Attribute-Feed-Direction', 'ilL-Attribute-Finish', 'ilL-Attribute-IP Rating', 'ilL-Attribute-Joiner Angle', 'ilL-Attribute-Joiner System', 'ilL-Attribute-LED Package', 'ilL-Attribute-Lead Time Class', 'ilL-Attribute-Leader Cable', 'ilL-Attribute-Lens Appearance', 'ilL-Attribute-Lens Interface Type', 'ilL-Attribute-Mounting Method', 'ilL-Attribute-Mounting Type', 'ilL-Attribute-Output Level', 'ilL-Attribute-Output Voltage', 'ilL-Attribute-PCB Finish', 'ilL-Attribute-PCB Mounting', 'ilL-Attribute-Power Feed Type', 'ilL-Attribute-Pricing Class', 'ilL-Attribute-SDCM', 'ilL-Attribute-Series', 'ilL-Controller-Template', 'ilL-Driver-Template', 'ilL-Extrusion-Kit-Template', 'ilL-Fixture-Template', 'ilL-LED-Sheet-Template', 'ilL-Rel-Tape Offering', 'ilL-Spec-Accessory', 'ilL-Spec-Controller', 'ilL-Spec-Driver', 'ilL-Spec-LED Tape', 'ilL-Spec-LED-Sheet', 'ilL-Spec-Lens', 'ilL-Spec-Profile', 'ilL-Tape-Neon-Template', 'ilL-Webflow-Product']
for _finder_doctype in _finder_fact_doctypes:
	for _finder_event in ("on_update", "on_trash"):
		_finder_hooks = doc_events.setdefault(_finder_doctype, {})
		_finder_old = _finder_hooks.get(_finder_event, [])
		_finder_hooks[_finder_event] = ([_finder_old] if isinstance(_finder_old, str) else list(_finder_old)) + ["illumenate_lighting.illumenate_lighting.portal.product_finder.facts.invalidate"]

# System Designer catalog snapshot (WP-2.1): any change to a mapped record drops the current hash.
_design_catalog_doctypes = ['Item', 'Item Price', 'ilL-Spec-LED Tape', 'ilL-Rel-Tape Offering', 'ilL-Spec-Driver', 'ilL-Rel-Driver-Eligibility', 'ilL-Spec-Controller', 'ilL-Spec-Wire', 'ilL-Attribute-Output Voltage', 'ilL-Attribute-Dimming Protocol', 'ilL-Attribute-Certification']
for _design_doctype in _design_catalog_doctypes:
	for _design_event in ("on_update", "on_trash"):
		_design_hooks = doc_events.setdefault(_design_doctype, {})
		_design_old = _design_hooks.get(_design_event, [])
		_design_hooks[_design_event] = ([_design_old] if isinstance(_design_old, str) else list(_design_old)) + ["illumenate_lighting.illumenate_lighting.system_design.catalog.invalidate"]

# Configurator option projections (plan 6.5): mapping records outside the catalog stamp.
for _option_doctype in ("ilL-Rel-Driver-Eligibility", "ilL-Rel-Kit-Endcap-Map", "ilL-Rel-Kit-Lens-Map", "ilL-Rel-Kit-Mounting-Map", "ilL-Rel-Kit-Profile-Map"):
	for _option_event in ("on_update", "on_trash"):
		_option_hooks = doc_events.setdefault(_option_doctype, {})
		_option_old = _option_hooks.get(_option_event, [])
		_option_hooks[_option_event] = ([_option_old] if isinstance(_option_old, str) else list(_option_old)) + ["illumenate_lighting.illumenate_lighting.api.option_cache.invalidate"]

# Product data lives on the templates; copy it onto the linked Webflow Product for the
# readers that still read it there.
for _template_doctype in ("ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-Controller-Template", "ilL-Driver-Template", "ilL-Extrusion-Kit-Template", "ilL-LED-Sheet-Template"):
	_template_hooks = doc_events.setdefault(_template_doctype, {})
	_template_old = _template_hooks.get("on_update", [])
	_template_hooks["on_update"] = ([_template_old] if isinstance(_template_old, str) else list(_template_old)) + ["illumenate_lighting.illumenate_lighting.web_listing_source.sync_to_listing", "illumenate_lighting.illumenate_lighting.webflow_state.on_template_update"]

# Beam angle, charts and cone of light on the templates are copies of the linked
# ilL-Spec-Photometry / ilL-Spec-Colorimetry records.
for _template_doctype in ("ilL-Fixture-Template", "ilL-Tape-Neon-Template", "ilL-Extrusion-Kit-Template", "ilL-LED-Sheet-Template"):
	_template_hooks = doc_events.setdefault(_template_doctype, {})
	_template_old = _template_hooks.get("validate", [])
	_template_hooks["validate"] = ([_template_old] if isinstance(_template_old, str) else list(_template_old)) + ["illumenate_lighting.illumenate_lighting.photometrics.apply_to_template"]
