"""The recipe library: built-in Catalog Studio recipes of kind Steps (speed PDR, section 6).

``library/*.yaml`` hold one recipe each, in recipe format 3: ``id`` (the PDR's code, N2), ``label``,
``job``, ``description``, ``inputs``, ``steps``, ``after`` and an ``example`` of inputs that the
Studio's tests run against data like production's. This module checks them against the DocTypes
and writes ``catalog_studio/builtin/library.json``, which the ``catalog_studio_builtin_recipes``
patch loads:

    python -m tools.catalog_recipes.library          # check and write
    python -m tools.catalog_recipes.library --check  # check, fail if the JSON is stale

The checks are static: every field a step writes or filters on exists on its DocType, every
``{name}`` names an input, a record a step named with ``as``, ``record`` or ``row``, and every
required input has an example. The Studio's ``tests/library.test.js`` then runs each recipe.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import yaml

from illumenate_lighting.illumenate_lighting.catalog_authoring.schema import build_schema
from illumenate_lighting.illumenate_lighting.catalog_studio import steps
from illumenate_lighting.illumenate_lighting.catalog_studio.recipes import LIBRARY as OUTPUT

from . import ROOT

LIBRARY_DIR = Path(__file__).parent / "library"
TABLES = ("Table", "Table MultiSelect")
NAME = re.compile(r"\{([A-Za-z_]\w*)")
KEYS = ("id", "label", "job", "description", "inputs", "steps", "after", "example")


def load_library(directory=LIBRARY_DIR):
	recipes = []
	for path in sorted(Path(directory).glob("*.yaml")):
		recipe = yaml.safe_load(path.read_text(encoding="utf-8"))
		recipe["file"] = path.name
		recipes.append(recipe)
	return recipes


def body(recipe):
	"""The recipe document's body (format 3)."""
	return {
		"schema_version": 3,
		"job": recipe["job"],
		"inputs": recipe.get("inputs") or {},
		"steps": recipe["steps"],
		"after": recipe.get("after") or [],
	}


def _fields(schema, doctype):
	meta = schema["doctypes"].get(doctype)
	return {field["fieldname"]: field for field in meta["fields"]} if meta else None


def _check_fields(schema, doctype, names, where, issues):
	fields = _fields(schema, doctype)
	if fields is None:
		issues.append(f"{where}: unknown DocType {doctype}")
		return
	for name in names:
		if name not in fields and name != "name":
			issues.append(f"{where}: {doctype} has no field {name}")


def _child(schema, doctype, table):
	field = (_fields(schema, doctype) or {}).get(table)
	return field["options"] if field and field["fieldtype"] in TABLES else None


def _rows_fields(rows):
	"""Fieldnames that table rows (plain, or {for_each, row}) write."""
	names = set()
	for item in rows if isinstance(rows, list) else []:
		if isinstance(item, dict) and "row" in item and "for_each" in item:
			names |= set(item["row"])
		elif isinstance(item, dict):
			names |= set(item)
	return names


def _check_table(schema, doctype, table, rows, where, issues):
	child = _child(schema, doctype, table)
	if not child:
		issues.append(f"{where}: {doctype} has no table {table}")
		return
	_check_fields(schema, child, _rows_fields(rows), f"{where} {table}", issues)


def _filter_fields(filters):
	return [row[-3] for row in filters or [] if isinstance(row, list) and len(row) >= 3]


def problems(recipe, schema):
	"""A recipe's problems, as messages."""
	label = recipe.get("id") or recipe.get("file")
	issues = [f"{label}: missing {key}" for key in KEYS if key not in recipe and key != "after"]
	if issues:
		return issues
	issues += [f"{label}: {problem}" for problem in steps.validate(body(recipe))]
	inputs = recipe["inputs"]
	known = set(inputs) | {"record", "row"}
	doctypes = {}  # `as` name -> DocType
	for index, step in enumerate(recipe["steps"], start=1):
		kind = next((key for key in steps.STEP_KINDS if key in step), None)
		spec = step.get(kind) or {}
		where = f"{label} step {index} ({kind})"
		for condition in ("when", "unless"):
			if step.get(condition) and step[condition] not in inputs:
				issues.append(f"{where}: {condition} names no input: {step[condition]}")
		for name in sorted(set(NAME.findall(json.dumps(step)))):
			if name not in known:
				issues.append(f"{where}: {{{name}}} is not an input or an earlier record")
		doctype = spec.get("doctype")
		target = doctypes.get(spec.get("to")) if spec.get("to") else None
		if kind == "create":
			_check_fields(schema, doctype, spec.get("values") or {}, where, issues)
			for table, rows in (spec.get("tables") or {}).items():
				_check_table(schema, doctype, table, rows, where, issues)
			for table, source in (spec.get("tables_from") or {}).items():
				_check_table(schema, doctype, table, [source.get("values") or {}], where, issues)
				_check_fields(schema, source["doctype"], _filter_fields(source.get("filters")), where, issues)
			for table in (spec.get("copy_tables_from") or {}).get("tables") or []:
				_check_table(schema, doctype, table, [], where, issues)
			copy = spec.get("copy")
			source = copy if isinstance(copy, str) else (copy or {}).get("from")
			if source and source not in known:
				issues.append(f"{where}: copy names no input or earlier record: {source}")
			if isinstance(copy, dict):
				_check_fields(schema, doctype, copy.get("except") or [], where, issues)
			for each in (
				spec.get("for_each") if isinstance(spec.get("for_each"), list) else [spec.get("for_each")]
			):
				if each and each not in known:
					issues.append(f"{where}: for_each names no input or earlier record: {each}")
		elif kind in ("open", "find"):
			_check_fields(schema, doctype, _filter_fields(spec.get("filters")), where, issues)
		elif kind in ("set", "add_rows", "deactivate", "apply_set"):
			if spec.get("to") not in doctypes:
				issues.append(f"{where}: to names no earlier record: {spec.get('to')}")
			elif kind == "set":
				_check_fields(schema, target, spec.get("values") or {}, where, issues)
			elif kind == "add_rows":
				_check_table(schema, target, spec["table"], spec.get("rows") or [], where, issues)
		if spec.get("as"):
			doctypes[spec["as"]] = doctype
			known.add(spec["as"])
	example = recipe.get("example") or {}
	for name, spec in inputs.items():
		if (
			spec.get("required") is not False
			and spec["type"] != "yes_no"
			and name not in example
			and "default" not in spec
		):
			issues.append(f"{label}: the example has no {name}")
	for name in example:
		if name not in inputs:
			issues.append(f"{label}: the example names no input: {name}")
	if recipe["job"] not in steps.JOBS:
		issues.append(f"{label}: job is one of {', '.join(steps.JOBS)}")
	return issues


def library_problems(recipes, schema=None):
	schema = schema or build_schema()
	issues = []
	seen = set()
	for recipe in recipes:
		if recipe.get("id") in seen:
			issues.append(f"{recipe['id']}: duplicate id")
		seen.add(recipe.get("id"))
		issues += problems(recipe, schema)
	return issues


def render(recipes):
	rows = [
		{
			"id": recipe["id"],
			"label": recipe["label"],
			"job": recipe["job"],
			"description": " ".join(recipe["description"].split()),
			"body": body(recipe),
			"example": recipe["example"],
		}
		for recipe in recipes
	]
	return json.dumps(rows, indent=1, ensure_ascii=False) + "\n"


def main(check=False):
	recipes = load_library()
	issues = library_problems(recipes)
	if issues:
		raise SystemExit("Recipe library problems:\n" + "\n".join(f"  - {issue}" for issue in issues))
	text = render(recipes)
	if check:
		if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != text:
			raise SystemExit(
				f"{OUTPUT.relative_to(ROOT)} is stale; run python -m tools.catalog_recipes.library"
			)
		print(f"{len(recipes)} library recipes up to date")
		return
	OUTPUT.write_text(text, encoding="utf-8")
	print(f"Wrote {len(recipes)} library recipes to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("--check", action="store_true")
	main(parser.parse_args().check)
