"""Push the Command Center page and gateway into the site on every migrate.

Since Dec 2026 the Command Center page is an app route (templates/pages/command_center.py), so its
JS and CSS ship with the app and need no sync. The gateway is still a Server Script
(``ilL Command Center Gateway``), which lives in the database, so this hook copies the source file
into it after ``bench migrate`` (which Frappe Cloud runs on every deploy).

Source files (edit these, not the records in the desk):
    illumenate_lighting/command_center/ss/cc_gateway.py -> Server Script (API ill_cc_gateway)

The old Web Page record (``illumenate-command-center``) is unpublished once (its route is now served
by the app page) and otherwise left alone, so its Version history and backups stay readable.

Behaviour
    * Only writes when the content actually changed.
    * Gives the Command Center roles access to the app doctypes in GRANTS (meeting agenda, inbound
      shipments, purchasing settings): Viewer reads, Editor reads and writes. Like the roles, a grant is
      only added when that role has no rule on the doctype yet, so desk changes are kept.
    * Creates the Command Center roles if missing. People are given a role only at the moment
      the role is first created; after that the desk (User -> Roles) is the only authority,
      so removing someone in the desk is never undone by a later deploy.
    * Keeps the page out of search engines: the page itself carries <meta name="robots" content=
      "noindex, nofollow">, and Website Settings > Robots Txt disallows the route.
    * Never raises: any problem is written to the Error Log and the migrate carries on.
    * Prints one "Command Center sync: ..." line per step, so the deploy log shows the outcome.
"""

import os

import frappe

WEB_PAGE = "illumenate-command-center"
WEB_PAGE_ROUTE = "command-center"
SERVER_SCRIPT = "ilL Command Center Gateway"
API_METHOD = "ill_cc_gateway"

# role -> people to seed when the role is first created (matched by the part before "@")
ROLES = {
	"Command Center Viewer": [],
	"Command Center Editor": ["kevins", "jay", "ryanb", "reigine"],
	"Command Center Finance": ["charlotte", "jay", "kevins"],
}

# App doctypes the Command Center roles need -> role -> permissions. The doctype JSON carries the
# ERPNext roles (System Manager, Purchase Manager, ...); these are the Command Center grants on top.
VIEW_PERMS = {"read", "select", "report", "print"}
GRANTS = {
	# weekly meeting agenda (v6)
	"ilL-Meeting-Agenda": {
		"Command Center Viewer": VIEW_PERMS,
		"Command Center Editor": VIEW_PERMS | {"write", "create", "delete"},
	},
	"ilL-Meeting-Agenda-Item": {
		"Command Center Viewer": VIEW_PERMS,
		"Command Center Editor": VIEW_PERMS | {"write", "create", "delete"},
	},
	# purchasing (v8): inbound shipments are edited from the Purchasing page; settings are read-only here
	"ilL-Inbound-Shipment": {
		"Command Center Viewer": VIEW_PERMS,
		"Command Center Editor": VIEW_PERMS | {"write", "create"},
	},
	"ilL-Purchasing-Settings": {"Command Center Viewer": {"read", "print"}},
}
# kept for anything that imported the v6 names
AGENDA_DOCTYPES = ("ilL-Meeting-Agenda", "ilL-Meeting-Agenda-Item")
AGENDA_PERMS = GRANTS["ilL-Meeting-Agenda"]
PTYPES = ("read", "select", "write", "create", "delete", "report", "print", "export", "share", "email")

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "command_center")


def _read(*parts):
	with open(os.path.join(SRC, *parts), encoding="utf-8") as f:
		return f.read().replace("\r\n", "\n")


def sync():
	"""after_migrate hook."""
	for step in (
		_sync_roles,
		_sync_permissions,
		_sync_server_script,
		_retire_web_page,
		_sync_sitemap_exclusion,
	):
		# Every after_migrate hook shares one transaction, so on failure undo only this step,
		# not uncommitted work from the hooks that ran before it.
		frappe.db.savepoint("command_center_sync")
		try:
			result = step()
			frappe.db.commit()
			print(f"Command Center sync: {result}")
		except Exception as e:
			frappe.db.rollback(save_point="command_center_sync")
			frappe.log_error(title=f"Command Center sync failed: {step.__name__}")
			print(f"Command Center sync: {step.__name__} FAILED ({e!r}); see Error Log")


def _find_user(prefix):
	return frappe.db.get_value("User", {"name": ["like", prefix + "@%"], "enabled": 1}, "name")


def _sync_roles():
	created = []
	for role, people in ROLES.items():
		if frappe.db.exists("Role", role):
			continue
		created.append(role)
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
			ignore_permissions=True
		)
		for prefix in people:
			user = _find_user(prefix)
			if user:
				frappe.get_doc("User", user).add_roles(role)
	return "roles created: " + ", ".join(created) if created else "roles unchanged"


def _sync_permissions():
	"""Grant once per (doctype, role); after that the desk's Role Permissions Manager is the authority."""
	from frappe.permissions import add_permission, update_permission_property

	added = []
	for doctype, grants in GRANTS.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		for role, perms in grants.items():
			if not frappe.db.exists("Role", role):
				continue
			if frappe.db.exists(
				"Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0}
			):
				continue
			add_permission(doctype, role, 0)
			for ptype in PTYPES:
				update_permission_property(doctype, role, 0, ptype, int(ptype in perms), validate=False)
			added.append(f"{role} on {doctype}")
	if not added:
		return "doctype permissions unchanged"
	frappe.clear_cache()
	return "doctype permissions added: " + "; ".join(added)


# the v6 name, kept so anything calling it directly still works
_sync_agenda_permissions = _sync_permissions


def _sync_server_script():
	script = _read("ss", "cc_gateway.py")
	if frappe.db.exists("Server Script", SERVER_SCRIPT):
		doc = frappe.get_doc("Server Script", SERVER_SCRIPT)
		if (
			(doc.script or "").replace("\r\n", "\n") == script
			and doc.script_type == "API"
			and doc.api_method == API_METHOD
			and not doc.allow_guest
			and not doc.disabled
		):
			return f"Server Script {SERVER_SCRIPT!r} unchanged"
	else:
		doc = frappe.new_doc("Server Script")
		doc.name = SERVER_SCRIPT  # Server Script names are "set by user" (Prompt)
	doc.script_type = "API"
	doc.api_method = API_METHOD
	doc.allow_guest = 0
	doc.disabled = 0
	doc.script = script
	if doc.is_new():
		doc.insert(ignore_permissions=True)
		return f"Server Script {SERVER_SCRIPT!r} created"
	doc.save(ignore_permissions=True)
	return f"Server Script {SERVER_SCRIPT!r} updated"


def _find_web_page():
	if frappe.db.exists("Web Page", WEB_PAGE):
		return WEB_PAGE
	return frappe.db.get_value("Web Page", {"route": WEB_PAGE_ROUTE}, "name")


def _retire_web_page():
	"""Unpublish the old Web Page: /command-center is served by the app page now.

	The record is kept (its JS/CSS, backups and Version history stay readable). Publishing it again
	would not bring it back: the app's website route rule wins for /command-center.
	"""
	name = _find_web_page()
	if not name:
		return "old Web Page not found (nothing to retire)"
	if not frappe.db.get_value("Web Page", name, "published"):
		return f"old Web Page {name!r} already unpublished"
	frappe.db.set_value("Web Page", name, "published", 0)
	from frappe.website.utils import clear_cache

	clear_cache()
	return f"old Web Page {name!r} unpublished (/command-center is the app page)"


def _robots_with_disallow(robots_txt, path):
	"""Return robots_txt with ``Disallow: <path>`` for every crawler, or None if it already is.

	Uses the same parser Frappe's sitemap uses (urllib.robotparser), which honours only the
	first ``User-agent: *`` group and stops at the first matching rule, so the line goes at the
	top of that group (ahead of any ``Allow: /``), or a new group is appended if there is none.
	"""
	from urllib import robotparser

	def blocked(text):
		rp = robotparser.RobotFileParser()
		rp.parse(text.splitlines())
		return not rp.can_fetch("*", path)

	if blocked(robots_txt):
		return None
	lines = robots_txt.rstrip().splitlines() if robots_txt.strip() else []
	rule = f"Disallow: {path}"

	def field(line):
		key, _, value = line.split("#", 1)[0].partition(":")
		return key.strip().lower(), value.strip()

	for i, line in enumerate(lines):
		if field(line) == ("user-agent", "*"):
			j = i + 1
			while j < len(lines) and field(lines[j])[0] == "user-agent":
				j += 1  # keep a multi-agent group together
			lines.insert(j, rule)
			break
	else:
		if lines:
			lines.append("")
		lines += ["User-agent: *", rule]
	text = "\n".join(lines) + "\n"
	if not blocked(text):
		raise ValueError(f"robots.txt still allows {path} after adding {rule!r}")
	return text


def _sync_sitemap_exclusion():
	"""Keep /command-center disallowed in robots.txt (it was added while the page was a Web Page).

	The app page has sitemap = 0 and a noindex meta; the robots rule stays so crawlers that already
	know the URL keep away. Existing robots.txt content is kept; the rule is added only if missing.
	"""
	route = WEB_PAGE_ROUTE
	current = frappe.db.get_single_value("Website Settings", "robots_txt") or ""
	updated = _robots_with_disallow(current, f"/{route}")
	if updated is None:
		return f"sitemap exclusion unchanged (robots.txt already disallows /{route})"
	frappe.db.set_single_value("Website Settings", "robots_txt", updated)
	from frappe.website.utils import clear_cache

	clear_cache()  # also drops the cached sitemap route list (get_public_pages_from_doctypes)
	return f"sitemap exclusion added (robots.txt: Disallow: /{route})"
