"""Recipes 2 (speed PDR C1-C3): recipes of kind ``Steps`` (format 3).

The Studio runs the steps in the browser (``steps-model.js``); the server checks a body when it is
saved and reads the defaults an input takes from the site (``recipe_inputs``). An input's default can
be ``{"from": {"doctype", "field", "filters"}}``: the distinct values of ``field`` in the records
that match ``filters``, whose values may name other inputs as ``{input}`` ("the CCTs this family
already offers"). Pure apart from the ``get_list`` passed in.
"""

import re

INPUT_TYPES = ("text", "number", "pick", "choice", "set", "yes_no")
STEP_KINDS = ("create", "open", "find", "set", "add_rows", "apply_set", "copy_table", "deactivate")
JOBS = ("New", "Extend", "Sets", "Website", "Components", "Maintenance")
PATTERN = re.compile(r"\{([A-Za-z_]\w*)\}")
MAX_DEFAULTS = 200


def validate(body):
	"""Problems with a Steps body, as messages (empty when it is fine)."""
	if not isinstance(body, dict):
		return ["A recipe body must be a JSON object"]
	problems = []
	inputs = body.get("inputs") or {}
	if not isinstance(inputs, dict):
		problems.append("inputs must be an object of name: input")
		inputs = {}
	for name, spec in inputs.items():
		if not isinstance(spec, dict) or spec.get("type") not in INPUT_TYPES:
			problems.append(f"Input {name}: type is one of {', '.join(INPUT_TYPES)}")
		elif spec["type"] == "pick" and not spec.get("doctype"):
			problems.append(f"Input {name}: a pick needs a DocType")
	steps = body.get("steps")
	if not isinstance(steps, list) or not steps:
		problems.append("A Steps recipe needs at least one step")
		steps = []
	for index, step in enumerate(steps, start=1):
		kinds = [kind for kind in STEP_KINDS if isinstance(step, dict) and kind in step]
		if len(kinds) != 1:
			problems.append(f"Step {index}: one of {', '.join(STEP_KINDS)}")
	if body.get("job") and body["job"] not in JOBS:
		problems.append(f"job is one of {', '.join(JOBS)}")
	return problems


def target_doctype(body):
	"""The DocType a Steps recipe is mainly about: its first create's, else its first open's."""
	for kind in ("create", "open"):
		for step in body.get("steps") or []:
			spec = step.get(kind) if isinstance(step, dict) else None
			if isinstance(spec, dict) and spec.get("doctype"):
				return spec["doctype"]
	return ""


def _fill(value, values):
	if isinstance(value, list):
		return [_fill(item, values) for item in value]
	if not isinstance(value, str):
		return value
	whole = PATTERN.fullmatch(value)
	if whole and whole.group(1) in values:
		return values[whole.group(1)]
	return PATTERN.sub(lambda match: str(values.get(match.group(1), match.group(0))), value)


def site_defaults(inputs, values, get_list, readable):
	"""{input: default} for inputs whose default reads the site. Inputs whose filters still name an
	empty input, or whose DocType the user cannot read, are left out."""
	found = {}
	for name, spec in (inputs or {}).items():
		source = spec.get("default") if isinstance(spec, dict) else None
		if not (isinstance(source, dict) and isinstance(source.get("from"), dict)):
			continue
		source = source["from"]
		doctype, field = source.get("doctype"), source.get("field")
		if not doctype or not field or not readable(doctype):
			continue
		filters = _fill(source.get("filters") or [], values or {})
		if any(isinstance(item, str) and PATTERN.search(item) for row in filters for item in row):
			continue
		if any(row[-1] in ("", None, []) for row in filters if isinstance(row, list)):
			continue
		rows = get_list(
			doctype, filters=filters, fields=[field], distinct=True, limit_page_length=MAX_DEFAULTS
		)
		picked = []
		for row in rows:
			value = row.get(field) if isinstance(row, dict) else getattr(row, field, None)
			if value not in (None, "") and value not in picked:
				picked.append(value)
		found[name] = picked if spec.get("many") else (picked[0] if picked else "")
	return found
