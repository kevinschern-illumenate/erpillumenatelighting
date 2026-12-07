"""Seed each extrusion kit's compatible tape templates (CAD catalog plan WP2).

A kit is an extrusion profile the dealer puts tape into, so the tapes that fit it are the ones the
factory already builds into that profile: the linear fixture templates on the same profile family list
their allowed tape offerings, each offering belongs to a tape spec, and the tape templates that allow
that spec are compatible with the kit. The tape template that matches the most offerings is the default.

Only kits whose ``compatible_tapes`` table is empty are written (hand edits are never overwritten), and
only LED Tape and COB Tape templates are listed (neon does not go in an extrusion). Rows are inserted as
child rows, so the kit templates are not re-saved (no listing refresh, no ``modified`` change).

Dry run by default: what would be written is printed (and written to ``--csv`` when given); nothing is
saved. From ``frappe-bench/sites``::

    ../env/bin/python ../apps/illumenate_lighting/tools/seed_imports/kit_compatible_tapes.py \\
        --site SITE [--csv report.csv] [--commit]

or in ``bench --site SITE console``::

    >>> import runpy
    >>> seed = runpy.run_path("apps/illumenate_lighting/tools/seed_imports/kit_compatible_tapes.py")
    >>> seed["run"]()                  # dry run
    >>> seed["run"](dry_run=False)     # save
"""

import argparse
import csv
import sys

KIT_TEMPLATE = "ilL-Extrusion-Kit-Template"
FIXTURE_TEMPLATE = "ilL-Fixture-Template"
TAPE_TEMPLATE = "ilL-Tape-Neon-Template"
CHILD = "ilL-Child-Kit-Compatible-Tape"
FIELD = "compatible_tapes"
KIT_TAPE_FAMILIES = ("LED Tape", "COB Tape")
REPORT_COLUMNS = ("kit_template", "tape_template", "family", "matching_offerings", "is_default", "action")


def _family(code):
	return str(code or "").strip().upper()


def derive(kits, fixtures, profile_family, fixture_offerings, offering_spec, tape_templates):
	"""``{kit: [(tape template, matching offerings)]}``, most matches first (the default), then by name.

	- ``kits``: ``[{name, default_profile_spec, default_profile_family}]``
	- ``fixtures``: ``[{name, default_profile_spec, default_profile_family}]`` (linear fixture templates)
	- ``profile_family``: ``{profile spec: family}`` (``ilL-Spec-Profile.family``)
	- ``fixture_offerings``: ``{fixture template: [tape offering]}``
	- ``offering_spec``: ``{tape offering: tape spec}``
	- ``tape_templates``: ``[{name, product_category, specs}]``, ``specs`` its allowed and default specs

	A template's profile family is its profile's family, else its own ``default_profile_family``.
	"""

	def family_of(template):
		return _family(
			profile_family.get(template.get("default_profile_spec")) or template.get("default_profile_family")
		)

	offerings_by_family = {}
	for fixture in fixtures:
		family = family_of(fixture)
		if family:
			offerings_by_family.setdefault(family, set()).update(fixture_offerings.get(fixture["name"]) or [])
	tapes = [row for row in tape_templates if row.get("product_category") in KIT_TAPE_FAMILIES]
	result = {}
	for kit in kits:
		offerings = offerings_by_family.get(family_of(kit)) or set()
		specs = {}
		for offering in offerings:
			spec = offering_spec.get(offering)
			if spec:
				specs[spec] = specs.get(spec, 0) + 1
		matches = []
		for tape in tapes:
			count = sum(specs.get(spec, 0) for spec in tape.get("specs") or ())
			if count:
				matches.append((tape["name"], count))
		result[kit["name"]] = sorted(matches, key=lambda item: (-item[1], item[0]))
	return result


def plan(derived, existing, categories):
	"""Report rows ``{kit_template, tape_template, family, matching_offerings, is_default, action}``.

	``existing`` is ``{kit: [tape template]}`` already listed: those kits are kept as they are.
	A kit with nothing derived is reported once with action ``none`` (enter its tapes by hand).
	"""
	rows = []
	for kit in sorted(derived):
		if existing.get(kit):
			rows.append(
				{
					"kit_template": kit,
					"tape_template": ", ".join(existing[kit]),
					"action": "kept (already listed)",
				}
			)
			continue
		matches = derived[kit]
		if not matches:
			rows.append({"kit_template": kit, "action": "none (no linear template on this profile family)"})
			continue
		for index, (tape, count) in enumerate(matches):
			rows.append(
				{
					"kit_template": kit,
					"tape_template": tape,
					"family": categories.get(tape),
					"matching_offerings": count,
					"is_default": 1 if index == 0 else 0,
					"action": "add",
				}
			)
	return rows


# Templates that count: live ones (a Draft, Discontinued or Archived template says nothing about fit).
LIVE = {"is_active": 1, "product_status": ["in", ["Active", "Active + Live", "Internal Only"]]}


def load(frappe):
	"""The rows :func:`derive` and :func:`plan` read, from the site (live templates only)."""
	kits = frappe.get_all(
		KIT_TEMPLATE, fields=["name", "default_profile_spec", "default_profile_family"], order_by="name asc"
	)
	fixtures = frappe.get_all(
		FIXTURE_TEMPLATE,
		filters=LIVE,
		fields=["name", "default_profile_spec", "default_profile_family"],
		order_by="name asc",
	)
	profile_family = {
		row["name"]: row.get("family")
		for row in frappe.get_all("ilL-Spec-Profile", fields=["name", "family"])
	}
	fixture_offerings = {}
	for row in frappe.get_all(
		"ilL-Child-Template-Allowed-TapeOffering",
		filters={"parenttype": FIXTURE_TEMPLATE},
		fields=["parent", "tape_offering"],
	):
		if row.get("tape_offering"):
			fixture_offerings.setdefault(row["parent"], []).append(row["tape_offering"])
	offering_spec = {
		row["name"]: row.get("tape_spec")
		for row in frappe.get_all("ilL-Rel-Tape Offering", fields=["name", "tape_spec"])
	}
	tape_templates = frappe.get_all(
		TAPE_TEMPLATE,
		filters=LIVE,
		fields=["name", "product_category", "default_tape_spec"],
		order_by="name asc",
	)
	allowed = {}
	for row in frappe.get_all(
		"ilL-Child-Tape-Neon-Allowed-Spec",
		filters={"parenttype": TAPE_TEMPLATE},
		fields=["parent", "tape_spec"],
	):
		allowed.setdefault(row["parent"], set()).add(row.get("tape_spec"))
	for row in tape_templates:
		row["specs"] = sorted(
			spec for spec in allowed.get(row["name"], set()) | {row.get("default_tape_spec")} if spec
		)
	existing = {}
	for row in frappe.get_all(
		CHILD, filters={"parenttype": KIT_TEMPLATE}, fields=["parent", "tape_template"], order_by="idx asc"
	):
		existing.setdefault(row["parent"], []).append(row["tape_template"])
	return {
		"kits": kits,
		"fixtures": fixtures,
		"profile_family": profile_family,
		"fixture_offerings": fixture_offerings,
		"offering_spec": offering_spec,
		"tape_templates": tape_templates,
		"existing": existing,
	}


def write(frappe, rows):
	"""Insert the ``add`` rows as child rows of their kit templates (the parents are not re-saved)."""
	by_kit = {}
	for row in rows:
		if row.get("action") == "add":
			by_kit.setdefault(row["kit_template"], []).append(row)
	for kit, items in by_kit.items():
		for index, item in enumerate(items, start=1):
			child = frappe.get_doc(
				{
					"doctype": CHILD,
					"parent": kit,
					"parenttype": KIT_TEMPLATE,
					"parentfield": FIELD,
					"idx": index,
					"tape_template": item["tape_template"],
					"is_default": item["is_default"],
					"notes": f"Seeded from the linear templates on this profile ({item['matching_offerings']} offerings)",
				}
			)
			child.db_insert()
	return sum(len(items) for items in by_kit.values())


def run(dry_run=True, csv_path=None, out=None):
	"""Seed compatible tapes on a connected site. Returns ``{"added": n, "kits": n, "unmatched": [kit]}``."""
	import frappe

	out = out or sys.stdout
	data = load(frappe)
	derived = derive(
		data["kits"],
		data["fixtures"],
		data["profile_family"],
		data["fixture_offerings"],
		data["offering_spec"],
		data["tape_templates"],
	)
	categories = {row["name"]: row.get("product_category") for row in data["tape_templates"]}
	rows = plan(derived, data["existing"], categories)
	for row in rows:
		print(
			f"{row['kit_template']}: {row['action']} {row.get('tape_template') or ''}"
			+ (" (default)" if row.get("is_default") else "")
			+ (f" [{row['matching_offerings']} offerings]" if row.get("matching_offerings") else ""),
			file=out,
		)
	if csv_path:
		with open(csv_path, "w", newline="", encoding="utf-8") as handle:
			writer = csv.DictWriter(handle, fieldnames=REPORT_COLUMNS)
			writer.writeheader()
			for row in rows:
				writer.writerow({key: row.get(key, "") for key in REPORT_COLUMNS})
	added = [row for row in rows if row.get("action") == "add"]
	unmatched = sorted({row["kit_template"] for row in rows if row["action"].startswith("none")})
	result = {
		"added": len(added),
		"kits": len({row["kit_template"] for row in added}),
		"unmatched": unmatched,
	}
	if dry_run:
		print(
			f"Dry run: would add {result['added']} row(s) to {result['kits']} kit(s); nothing saved.",
			file=out,
		)
	else:
		write(frappe, rows)
		frappe.db.commit()
		print(f"Saved: {result['added']} row(s) on {result['kits']} kit(s).", file=out)
	if unmatched:
		print(f"Enter by hand ({len(unmatched)}): {', '.join(unmatched)}", file=out)
	return result


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("--site", required=True, help="the site to seed (run from frappe-bench/sites)")
	parser.add_argument("--sites-path", default=".", help="the sites folder (default: current folder)")
	parser.add_argument("--csv", help="also write the report to this CSV")
	parser.add_argument("--commit", action="store_true", help="save the rows (default: dry run)")
	args = parser.parse_args(argv)
	import frappe

	frappe.init(site=args.site, sites_path=args.sites_path)
	frappe.connect()
	try:
		run(dry_run=not args.commit, csv_path=args.csv)
	finally:
		frappe.destroy()
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
