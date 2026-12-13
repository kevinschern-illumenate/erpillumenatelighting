"""What a changeset was made with (speed PDR SD6, C6).

The Studio sends ``{"recipes": {name: n}, "sets": {name: n}, "bulk": n, "typed": n}`` with each
autosave. It is kept on the changeset (``usage_json``) and, when the changeset is applied, each
recipe and set it names gets a later "last used" and a higher use count. Nothing about people is
recorded beyond what the changeset already holds.
"""

import json

import frappe

RECIPE = "ilL-Catalog-Recipe"
MAX_NAMES = 50


def _count(value):
	try:
		return max(0, min(int(value), 1_000_000))
	except (TypeError, ValueError):
		return 0


def clean(value):
	"""The usage dict with only known keys, recipe names as short strings and counts as small ints."""
	value = value if isinstance(value, dict) else {}
	out = {"recipes": {}, "sets": {}, "bulk": _count(value.get("bulk")), "typed": _count(value.get("typed"))}
	for kind in ("recipes", "sets"):
		names = value.get(kind) if isinstance(value.get(kind), dict) else {}
		for name, n in list(names.items())[:MAX_NAMES]:
			if isinstance(name, str) and name.strip() and _count(n):
				out[kind][name.strip()[:140]] = _count(n)
	return out


def from_ui(ui):
	"""The usage carried in an autosave's editor state, as stored JSON, or None when there is none."""
	if not isinstance(ui, dict) or "usage" not in ui:
		return None
	return json.dumps(clean(ui["usage"]), sort_keys=True)


def stamp(usage_json, now=None):
	"""On apply: each recipe and set used gets last_used = now and its use count raised by one."""
	try:
		usage = clean(json.loads(usage_json or "{}"))
	except (TypeError, ValueError):
		return []
	names = sorted(set(usage["recipes"]) | set(usage["sets"]))
	if not names:
		return []
	now = now or frappe.utils.now_datetime()
	found = frappe.get_all(RECIPE, filters={"name": ["in", names]}, fields=["name", "use_count"])
	for row in found:
		frappe.db.set_value(
			RECIPE,
			row.name,
			{"last_used": now, "use_count": _count(row.use_count) + 1},
			update_modified=False,
		)
	return [row.name for row in found]
