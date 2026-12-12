"""ERPNext Item template and variant rules, checked before any save (PDR 7.6). Pure: no Frappe import.

These rules caused most failed Catalog Builder Checks in production (PDR 2.2). ERPNext enforces
them when an Item is saved; checking them first puts a readable finding on the right cell.

A lookup answers for records on the site:
	template(item_code) -> {"has_variants", "stock_uom", "attributes": [names]} or None
	attribute(name) -> {"numeric_values", "from_range", "to_range", "increment", "values": set} or None
	variants(template_code) -> {item_code: ((attribute, value), ...)}
``ChangesetLookup`` puts the changeset's own Items and Item Attributes in front of it.
"""

from __future__ import annotations

import math

# Item fields whose change re-checks these rules on an update.
FIELDS = {"has_variants", "variant_of", "attributes", "stock_uom"}


def _rows(item):
	return [row for row in item.get("attributes") or [] if isinstance(row, dict) and row.get("attribute")]


def _number(value):
	try:
		number = float(value)
	except (TypeError, ValueError):
		return None
	return number if math.isfinite(number) else None


def _value_key(value):
	number = _number(value)
	return f"{number:g}" if number is not None else str(value).strip()


class ChangesetLookup:
	"""The changeset's Items and Item Attributes first, then the site."""

	def __init__(self, site, items=(), attributes=()):
		self.site = site
		self.items = {item.get("item_code"): item for item in items if item.get("item_code")}
		self.attributes = {row.get("attribute_name"): row for row in attributes if row.get("attribute_name")}

	def template(self, code):
		item = self.items.get(code)
		if item is None:
			return self.site.template(code)
		return {
			"has_variants": item.get("has_variants"),
			"stock_uom": item.get("stock_uom"),
			"attributes": [row["attribute"] for row in _rows(item)],
		}

	def attribute(self, name):
		row = self.attributes.get(name)
		if row is None:
			return self.site.attribute(name)
		return {
			"numeric_values": row.get("numeric_values"),
			"from_range": row.get("from_range"),
			"to_range": row.get("to_range"),
			"increment": row.get("increment"),
			"values": {
				value.get("attribute_value")
				for value in row.get("item_attribute_values") or []
				if isinstance(value, dict) and value.get("attribute_value")
			},
		}

	def variants(self, template):
		# Variants being edited in this changeset are compared as they will be, not as they are.
		return {code: combo for code, combo in self.site.variants(template).items() if code not in self.items}


def _value_error(name, value, attribute):
	if not attribute:
		return None
	if attribute.get("numeric_values"):
		number = _number(value)
		low, high = _number(attribute.get("from_range")) or 0.0, _number(attribute.get("to_range")) or 0.0
		step = _number(attribute.get("increment")) or 0.0
		in_range = number is not None and low <= number <= high
		ratio = (number - low) / step if number is not None and step else 0.0
		on_step = number is not None and abs(ratio - round(ratio)) < 1e-6
		if not (in_range and on_step):
			return f"Value for Attribute {name} must be within the range of {low:g} to {high:g}" + (
				f" in the increments of {step:g}" if step else ""
			)
		return None
	values = attribute.get("values") or set()
	if str(value) not in values:
		return f"Attribute Value {value} is not valid for the selected attribute {name}"
	return None


def findings(items, lookup):
	"""[(key, field, message)] for [(key, item record)], in item order."""
	found, seen = [], {}
	for key, item in items:
		code = item.get("item_code") or ""
		rows = _rows(item)
		if item.get("has_variants"):
			if not rows:
				found.append(
					(
						key,
						"attributes",
						"Please specify at least one attribute in the Attributes table: "
						"a template Item (Has Variants) needs its variant attributes",
					)
				)
			if item.get("variant_of"):
				found.append((key, "variant_of", "A template Item (Has Variants) cannot also be a variant"))
			continue
		template_code = item.get("variant_of")
		if not template_code:
			continue
		template = lookup.template(template_code)
		if template is None:
			continue  # The link check reports a missing template.
		if not template.get("has_variants"):
			found.append(
				(key, "variant_of", f"{template_code} is not a template Item: tick Has Variants on it first")
			)
			continue
		expected = list(template.get("attributes") or [])
		if not rows:
			found.append(
				(
					key,
					"attributes",
					"Attribute table is mandatory for a variant: add "
					+ ", ".join(expected or ["its attributes"]),
				)
			)
		else:
			names = [row["attribute"] for row in rows]
			missing = [name for name in expected if name not in names]
			extra = [name for name in names if name not in expected]
			repeated = sorted({name for name in names if names.count(name) > 1})
			if missing:
				found.append(
					(
						key,
						"attributes",
						f"Add a value for {', '.join(missing)}, as on template {template_code}",
					)
				)
			if extra:
				found.append(
					(key, "attributes", f"{', '.join(extra)} is not an attribute of template {template_code}")
				)
			if repeated:
				found.append((key, "attributes", f"{', '.join(repeated)} is listed more than once"))
			for index, row in enumerate(rows):
				value = row.get("attribute_value")
				if value in (None, ""):
					found.append(
						(key, f"attributes[{index}].attribute_value", f"{row['attribute']} needs a value")
					)
					continue
				error = _value_error(row["attribute"], value, lookup.attribute(row["attribute"]))
				if error:
					found.append((key, f"attributes[{index}].attribute_value", error))
			if not (missing or extra or repeated):
				combo = tuple(sorted((row["attribute"], _value_key(row["attribute_value"])) for row in rows))
				other = seen.get((template_code, combo))
				if other is None:
					other = next(
						(
							existing
							for existing, existing_combo in lookup.variants(template_code).items()
							if existing != code
							and tuple(sorted((a, _value_key(v)) for a, v in existing_combo)) == combo
						),
						None,
					)
				if other:
					found.append((key, "attributes", f"Item variant {other} exists with same attributes"))
				else:
					seen[template_code, combo] = code or key
		uom, template_uom = item.get("stock_uom"), template.get("stock_uom")
		if uom and template_uom and uom != template_uom:
			found.append(
				(
					key,
					"stock_uom",
					f"Default Unit of Measure for Variant '{uom}' must be same as in Template '{template_uom}'",
				)
			)
	return found
