# Copyright (c) 2026, ilLumenate Lighting and contributors
# For license information, please see license.txt

"""Tag views: which fields each plan tag shows, the same in AutoCAD and in the Bluebeam tagged PDF.

A view is text: ``""`` Standard (the toolkit's own tag, unchanged), ``"none"`` (no tag, or a blank one where
the tag is the object itself), ``"full"`` (every field of the kind) or a field list such as ``"type"`` or
``"type,length"``. The fields fill the
tag's attribute lines in order; when there are more fields than lines the first ones share line 1. Which
view a tag gets: the object's own (``objects``), else its schedule Type's (``types``, runs and groups), else
its kind's default (``kinds``), else Standard.

The AutoLISP twin is ``il-tag-*`` in ``tools/cad_toolkit/lisp/il-model.lsp``;
``tests/portal_unit/test_tag_views.py`` runs both on ``tools/system_designer/fixtures/cad/tag-view-cases.json``.
Pure: no Frappe import.
"""

NONE = "none"
# kind -> label, attribute lines, fields (in Full order), Standard fields, whether None leaves the tag out.
KINDS = {
	"RUN": {
		"label": "Runs",
		"slots": ("TAG", "STYLE", "LENGTH", "PART"),
		"fields": ("id", "type", "style", "length", "part"),
		"standard": ("id", "style", "length"),
		"omit": True,
	},
	"GROUP": {
		"label": "Groups",
		"slots": ("TAG", "RUNS", "PART"),
		"fields": ("id", "type", "runs", "part"),
		"standard": ("id", "type", "runs"),
		"omit": False,
	},
	"CABINET": {
		"label": "Cabinets",
		"slots": ("TAG", "RATING", "ACCESS"),
		"fields": ("id", "rating", "access"),
		"standard": ("id", "rating"),
		"omit": True,
	},
	"WIRE": {
		"label": "Wires",
		"slots": ("TAG", "LENGTH"),
		"fields": ("id", "length"),
		"standard": ("id", "length"),
		"omit": True,
	},
	"PSU": {
		"label": "PSUs",
		"slots": ("TAG", "LOAD", "MODEL"),
		"fields": ("id", "load", "model"),
		"standard": ("id", "load"),
		"omit": False,
	},
}
FIELD_LABELS = {
	"id": "Tag",
	"type": "Type",
	"style": "Style",
	"length": "Length",
	"part": "Part number",
	"runs": "Runs",
	"rating": "Rating",
	"access": "Access",
	"load": "Load",
	"model": "Model",
}
# Kinds a schedule Type rule applies to.
TYPED_KINDS = ("RUN", "GROUP")
MAX_RULES = 500
MAX_KEY = 140


def normalize(kind, view):
	"""The canonical view: ``""`` (Standard), ``"none"``, or the kind's known fields in the given order."""
	text = str(view or "").strip().lower()
	if text == NONE:
		return NONE
	if text in ("", "standard"):
		return ""
	known = KINDS[kind]["fields"]
	if text == "full":
		return ",".join(known)
	fields = []
	for part in text.split(","):
		field = part.strip()
		if field in known and field not in fields:
			fields.append(field)
	return ",".join(fields)


def fields(kind, view):
	"""The fields a view shows, in order (Standard's for ``""``, none for ``"none"``)."""
	view = normalize(kind, view)
	if view == NONE:
		return []
	if view == "":
		return list(KINDS[kind]["standard"])
	return view.split(",")


def lines(kind, view, values):
	"""``[(attribute, text)]`` for every line of the kind's tag: the view's non-empty field texts in order,
	the first ones sharing line 1 when there are more than lines, the rest of the lines blank."""
	slots = KINDS[kind]["slots"]
	texts = [str(values.get(field) or "").strip() for field in fields(kind, view)]
	texts = [text for text in texts if text]
	if len(texts) > len(slots):
		extra = len(texts) - len(slots)
		texts = ["  ".join(texts[: extra + 1]), *texts[extra + 1 :]]
	return [(slot, texts[index] if index < len(texts) else "") for index, slot in enumerate(slots)]


def resolve(kind, views, object_id=None, type_code=None):
	"""The view a tag gets: its object's, else its Type's (runs and groups), else its kind's, else Standard."""
	views = views or {}
	objects = views.get("objects") or {}
	if object_id is not None and str(object_id) in objects:
		return normalize(kind, objects[str(object_id)])
	types = views.get("types") or {}
	if kind in TYPED_KINDS and type_code is not None and str(type_code) in types:
		return normalize(kind, types[str(type_code)])
	return normalize(kind, (views.get("kinds") or {}).get(kind))


def presets(kind):
	"""``[(label, view)]`` the kind offers: Standard, Full, Type only, Type and length, Tag only, None."""
	known = KINDS[kind]["fields"]
	result = [("Standard", ""), ("Full", ",".join(known))]
	if "type" in known:
		result.append(("Type only", "type"))
	if "type" in known and "length" in known:
		result.append(("Type and length", "type,length"))
	result.extend([("Tag only", "id"), ("None", NONE)])
	return result


def label(kind, view):
	"""A view's name: a preset's, else ``Custom: Type, Length``."""
	view = normalize(kind, view)
	for name, preset in presets(kind):
		if preset == view:
			return name
	return "Custom: " + ", ".join(FIELD_LABELS[field] for field in view.split(","))


ALL_FIELDS = tuple(dict.fromkeys(field for kind in KINDS.values() for field in kind["fields"]))


def clean_rule(view):
	"""A Type or object rule as stored: ``"standard"``, ``"none"`` or known fields of any kind (the object's
	own kind keeps its fields when the rule is resolved, :func:`normalize`)."""
	text = str(view or "").strip().lower()
	if text in (NONE, "full"):
		return text
	fields = []
	for part in text.split(","):
		field = part.strip()
		if field in ALL_FIELDS and field not in fields:
			fields.append(field)
	return ",".join(fields) or "standard"


def clean_views(value):
	"""A stored views object (``{kinds, types, objects}``) with only known kinds, canonical views and
	bounded keys; anything else dropped. Raises ``ValueError`` when ``value`` is not an object."""
	if value in (None, ""):
		return {"kinds": {}, "types": {}, "objects": {}}
	if not isinstance(value, dict):
		raise ValueError("Tag views must be an object")
	kinds = {}
	for kind, view in (value.get("kinds") or {}).items() if isinstance(value.get("kinds"), dict) else []:
		if kind in KINDS:
			kinds[kind] = normalize(kind, view)
	result = {"kinds": {kind: view for kind, view in kinds.items() if view}, "types": {}, "objects": {}}
	for key in ("types", "objects"):
		rules = value.get(key)
		if not isinstance(rules, dict):
			continue
		for name, view in list(rules.items())[:MAX_RULES]:
			name = str(name).strip()[:MAX_KEY]
			if not name:
				continue
			result[key][name] = clean_rule(view)
	return result
