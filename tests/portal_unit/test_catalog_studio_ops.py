"""Catalog Studio operations: shape, merge, conflicts, validation, ordering and ERPNext Item rules.

Pure tests on the repository's DocType schema; no Frappe runtime.
"""

import json
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from illumenate_lighting.illumenate_lighting.catalog_authoring.schema import build_schema
from illumenate_lighting.illumenate_lighting.catalog_studio import item_rules, meta, ops

SCHEMA = build_schema()
DRIVER_ITEM = {"item_code": "DRV-60-24", "item_group": "Drivers", "stock_uom": "Nos"}
DRIVER_SPEC = {"item": "DRV-60-24", "outputs_count": 1, "max_wattage": 60}
EXISTING = {"Item Group": {"Drivers", "Profiles"}, "UOM": {"Nos", "Inch", "Meter"}}


def create(op_id, doctype, values):
	return {"id": op_id, "op": "create", "doctype": doctype, "values": values}


def update(op_id, doctype, name, changes, base=None, tables=None, modified="2026-12-01 10:00:00"):
	op = {"id": op_id, "op": "update", "doctype": doctype, "name": name, "base_modified": modified}
	if changes:
		op["set"], op["base"] = changes, base or {}
	if tables:
		op["tables"] = tables
	return op


def run(operations, current=None, existing=None, lookup=None):
	findings, order = ops.validate(operations, SCHEMA, current or {}, existing or EXISTING, lookup)
	return [f for f in findings if f["level"] == "error"], findings, order


class Shape(unittest.TestCase):
	def test_every_problem_is_reported(self):
		with self.assertRaises(ops.ShapeError) as raised:
			ops.parse(
				[
					{"id": "a", "op": "create", "doctype": "Item"},
					{"id": "a", "op": "create", "doctype": "Item", "values": {}},
					{"op": "delete", "doctype": "Item"},
					{"id": "b", "op": "update", "doctype": "Item", "name": "X"},
					{"id": "c", "op": "update", "doctype": "Item", "name": "X", "set": {"item_name": "y"}},
					"nope",
				]
			)
		text = "\n".join(raised.exception.errors)
		for expected in (
			"a: values must be a record mapping",
			"duplicate id a",
			"op must be one of create, update, deactivate",
			"b: an update must change at least one field",
			"Item X is also changed by b",
			"expected an operation mapping",
		):
			self.assertIn(expected, text)

	def test_versioned_payload_json_and_limit(self):
		payload = json.dumps({"version": 1, "ops": [create("o1", "Brand", {"brand": "ilL"})]})
		self.assertEqual(ops.parse(payload)[0]["id"], "o1")
		with self.assertRaisesRegex(ops.ShapeError, "limit 1"):
			ops.parse([create("o1", "Brand", {"brand": "A"}), create("o2", "Brand", {"brand": "B"})], limit=1)
		with self.assertRaisesRegex(ops.ShapeError, "Unsupported operations version"):
			ops.parse({"version": 9, "ops": []})


class Creates(unittest.TestCase):
	def test_a_spec_needs_no_template_or_product_type(self):
		# The Catalog Builder refused this: "At least one ilL-Driver-Template record is required".
		errors, _, order = run(
			[create("spec", "ilL-Spec-Driver", DRIVER_SPEC), create("item", "Item", DRIVER_ITEM)]
		)
		self.assertEqual(errors, [])
		self.assertEqual(order, ["item", "spec"])

	def test_engineering_checks_warn_but_do_not_block_a_draft_record(self):
		# authoring_contract: "Findings prevent channel approval, not ordinary editing."
		errors, findings, _ = run(
			[create("spec", "ilL-Spec-Driver", DRIVER_SPEC), create("item", "Item", DRIVER_ITEM)]
		)
		self.assertEqual(errors, [])
		warned = {f["field"] for f in findings if f["level"] == "warning"}
		self.assertIn("voltage_output", warned)

	def test_a_new_record_whose_name_exists_points_to_editing_it(self):
		errors, _, _ = run(
			[create("item", "Item", DRIVER_ITEM)], existing={**EXISTING, "Item": {"DRV-60-24"}}
		)
		self.assertEqual(errors[0]["op"], "item")
		self.assertIn("already exists in ERPNext; open it to edit it instead", errors[0]["message"])

	def test_findings_name_the_field(self):
		errors, _, _ = run([create("spec", "ilL-Spec-Driver", {"item": "DRV-60-24", "outputs_count": "one"})])
		by_field = {f["field"]: f["message"] for f in errors}
		self.assertEqual(by_field["outputs_count"], "expected a finite number")
		self.assertEqual(by_field["max_wattage"], "required")

	def test_missing_links_and_duplicates(self):
		errors, _, _ = run(
			[
				create("a", "Item", {**DRIVER_ITEM, "item_group": "Nope"}),
				create("b", "Item", DRIVER_ITEM),
			]
		)
		messages = [(f["op"], f["field"], f["message"]) for f in errors]
		self.assertIn(("b", "", "DRV-60-24 is also created by a"), messages)
		self.assertIn(
			(
				"a",
				"item_group",
				"Item Group Nope not found: add it to this changeset or pick an existing one",
			),
			messages,
		)

	def test_circular_new_records_are_reported(self):
		schema_item = {**DRIVER_ITEM, "variant_of": "DRV-B"}
		other = {**DRIVER_ITEM, "item_code": "DRV-B", "variant_of": "DRV-60-24"}
		errors, _, _ = run([create("a", "Item", schema_item), create("b", "Item", other)])
		self.assertTrue(any("Circular links" in f["message"] for f in errors))


class Updates(unittest.TestCase):
	def setUp(self):
		self.current = {
			("ilL-Spec-Driver", "DRV-1"): {
				# A legacy record missing a now-required field must still be editable.
				"record": {"item": "DRV-1", "max_wattage": 60},
				"modified": "2026-12-01 10:00:00",
			}
		}

	def test_only_written_fields_are_judged(self):
		errors, _, order = run(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"max_wattage": 75}, {"max_wattage": 60})],
			current=self.current,
			existing={"Item": {"DRV-1"}},
		)
		self.assertEqual(errors, [])
		self.assertEqual(order, ["u"])
		errors, _, _ = run(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"outputs_count": None})],
			current=self.current,
			existing={"Item": {"DRV-1"}},
		)
		self.assertEqual([(f["field"], f["message"]) for f in errors], [("outputs_count", "required")])

	def test_update_linking_a_new_record_runs_after_it(self):
		errors, _, order = run(
			[
				update("u", "ilL-Spec-Driver", "DRV-1", {"item": "DRV-60-24"}, {"item": "DRV-1"}),
				create("c", "Item", DRIVER_ITEM),
			],
			current=self.current,
		)
		self.assertEqual(errors, [])
		self.assertEqual(order, ["c", "u"])

	def test_gone_records_unknown_fields_and_wrong_table_use(self):
		errors, _, _ = run(
			[
				update("gone", "ilL-Spec-Driver", "MISSING", {"max_wattage": 1}),
				update("bad", "ilL-Spec-Driver", "DRV-1", {"nonsense": 1}),
			],
			current=self.current,
		)
		messages = {(f["op"], f["message"]) for f in errors}
		self.assertIn(("gone", "ilL-Spec-Driver MISSING no longer exists, or you can't read it"), messages)
		self.assertIn(("bad", "unknown field"), messages)

	def test_fields_without_write_access_are_refused(self):
		schema = json.loads(json.dumps(SCHEMA))
		for field in schema["doctypes"]["ilL-Spec-Driver"]["fields"]:
			if field["fieldname"] == "max_wattage":
				field.update(read_only=1, no_write_access=1)
		findings, _ = ops.validate(
			[update("u", "ilL-Spec-Driver", "DRV-1", {"max_wattage": 75})],
			schema,
			self.current,
			{"Item": {"DRV-1"}},
		)
		self.assertEqual(findings[0]["message"], "You don't have permission to change this field")

	def test_a_create_may_carry_the_default_of_a_field_the_user_cannot_write(self):
		# Item's Restrict to Companies is permlevel 1; new records used to carry its 0 default and fail.
		schema = json.loads(json.dumps(SCHEMA))
		schema["doctypes"]["Item"]["fields"].append(
			{
				"fieldname": "restrict_to_companies",
				"fieldtype": "Check",
				"default": "0",
				"permlevel": 1,
				"read_only": 1,
				"no_write_access": 1,
			}
		)

		def refused(value):
			values = {**DRIVER_ITEM, "restrict_to_companies": value}
			findings, _ = ops.validate([create("c", "Item", values)], schema, {}, EXISTING)
			return [f for f in findings if f["field"] == "restrict_to_companies"]

		self.assertEqual(refused(0), [])
		self.assertEqual(refused(False), [])
		self.assertEqual(refused(None), [])
		self.assertEqual(refused(1)[0]["message"], "You don't have permission to set this field")

	def test_is_default(self):
		self.assertTrue(ops.is_default({"fieldtype": "Check"}, 0))
		self.assertTrue(ops.is_default({"fieldtype": "Check", "default": "1"}, True))
		self.assertFalse(ops.is_default({"fieldtype": "Check", "default": "1"}, 0))
		self.assertTrue(ops.is_default({"fieldtype": "Data"}, ""))
		self.assertTrue(ops.is_default({"fieldtype": "Select", "default": "FIFO"}, "FIFO"))
		self.assertFalse(ops.is_default({"fieldtype": "Data"}, "x"))


class Merge(unittest.TestCase):
	def test_merge_and_unchanged(self):
		live = {"a": 1, "rows": [{"name": "r1", "x": 1}]}
		op = update("u", "D", "N", {"a": None, "b": "new"}, tables={"rows": {"rows": []}})
		self.assertEqual(ops.merged(op, live), {"b": "new"})
		self.assertTrue(ops.unchanged(update("u", "D", "N", {"a": 1.0}), {"a": 1}))
		self.assertFalse(ops.unchanged(update("u", "D", "N", {"a": 2}), {"a": 1}))

	def test_conflicts(self):
		op = update("u", "D", "N", {"watts": 4.4}, {"watts": 4.0}, modified="old")
		self.assertEqual(ops.conflicts(op, {"watts": 9}, "old"), {}, "unchanged record")
		self.assertEqual(ops.conflicts(op, {"watts": 4.0, "other": 1}, "new"), {}, "other field: merged")
		self.assertEqual(ops.conflicts(op, {"watts": 4.4}, "new"), {}, "same change on both sides")
		self.assertEqual(
			ops.conflicts(op, {"watts": 5}, "new"), {"watts": {"base": 4.0, "theirs": 5, "mine": 4.4}}
		)
		table = update(
			"t",
			"D",
			"N",
			None,
			tables={"rows": {"rows": [{"name": "r1", "x": 2}], "base": [{"name": "r1", "x": 1}]}},
		)
		self.assertEqual(ops.conflicts(table, {"rows": [{"name": "r1", "x": 1}]}, "new"), {})
		self.assertIn("rows", ops.conflicts(table, {"rows": [{"name": "r1", "x": 3}]}, "new"))
		blind = update("b", "D", "N", {"watts": 4.4}, modified="old")
		self.assertTrue(ops.conflicts(blind, {"watts": 5}, "new")["watts"]["base_unknown"])

	def test_project_and_norm(self):
		record = {
			"item": "X",
			"max_wattage": Decimal("60.5"),
			"modified": datetime(2026, 1, 2, 3, 4, 5),
			"owner": "a@b",
			"outputs_count": 0,
			"description": "",
		}
		self.assertEqual(
			ops.project("ilL-Spec-Driver", record, SCHEMA),
			{"item": "X", "max_wattage": 60.5, "outputs_count": 0},
		)
		self.assertEqual(ops.norm(True), ops.norm(1))
		self.assertEqual(ops.norm(""), ops.norm(None))
		self.assertEqual(ops.norm([{"a": "", "b": 2}]), [{"b": 2.0}])


class Deactivate(unittest.TestCase):
	def test_deactivate_runs_last_and_needs_a_field(self):
		current = {
			("Item", "OLD"): {"record": {"item_code": "OLD", "disabled": 0}, "modified": "m"},
			("Item", "GONE"): {"record": {"item_code": "GONE", "disabled": 1}, "modified": "m"},
			("Brand", "B"): {"record": {"brand": "B"}, "modified": "m"},
		}
		operations = [
			{"id": "d1", "op": "deactivate", "doctype": "Item", "name": "OLD"},
			{"id": "d2", "op": "deactivate", "doctype": "Item", "name": "GONE"},
			{"id": "d3", "op": "deactivate", "doctype": "Brand", "name": "B"},
			create("c", "Brand", {"brand": "New"}),
		]
		errors, findings, order = run(operations, current=current)
		self.assertEqual(order, ["c", "d1", "d2", "d3"])
		self.assertEqual([f["op"] for f in errors], ["d3"])
		self.assertIn(("d2", "warning"), {(f["op"], f["level"]) for f in findings})
		self.assertEqual(ops.deactivate_field(SCHEMA["doctypes"]["Item"]), ("disabled", 1))
		self.assertEqual(
			ops.counts(operations),
			{"create": 1, "update": 0, "deactivate": 3, "rename": 0, "update_where": 0},
		)


class SiteItems:
	"""The site's Items and Item Attributes, as the engine's lookup returns them."""

	def __init__(self):
		self.templates = {
			"EC-CH03": {"has_variants": 1, "stock_uom": "Inch", "attributes": ["Endcap Type", "Finish"]},
			"TAPE-T": {"has_variants": 1, "stock_uom": "Meter", "attributes": ["Length"]},
			"PLAIN": {"has_variants": 0, "stock_uom": "Nos", "attributes": []},
		}
		self.attributes = {
			"Endcap Type": {"values": {"Solid", "Feed-Through"}},
			"Finish": {"values": {"White", "Black"}},
			"Length": {"numeric_values": 1, "from_range": 1, "to_range": 10, "increment": 0.5},
		}

	def template(self, code):
		return self.templates.get(code)

	def attribute(self, name):
		return self.attributes.get(name)

	def variants(self, template):
		return (
			{"EC-CH03-WH-SO": (("Endcap Type", "Solid"), ("Finish", "White"))}
			if template == "EC-CH03"
			else {}
		)


def variant(code, template="EC-CH03", uom="Inch", **values):
	return {
		"item_code": code,
		"item_group": "Profiles",
		"stock_uom": uom,
		"variant_of": template,
		"attributes": [
			{"attribute": key.replace("_", " "), "attribute_value": value} for key, value in values.items()
		],
	}


class ItemRules(unittest.TestCase):
	"""Each production failure class from PDR 2.2 becomes a finding before any save."""

	def check(self, *items, lookup=None, attributes=()):
		lookup = item_rules.ChangesetLookup(lookup or SiteItems(), [item for item in items], attributes)
		return [
			(key, field, message)
			for key, field, message in item_rules.findings(list(enumerate(items)), lookup)
		]

	def test_template_needs_attributes(self):
		found = self.check({"item_code": "T", "has_variants": 1})
		self.assertIn("Please specify at least one attribute in the Attributes table", found[0][2])

	def test_variant_attribute_table_is_mandatory(self):
		found = self.check({"item_code": "V", "variant_of": "EC-CH03", "stock_uom": "Inch"})
		self.assertEqual(found[0][1], "attributes")
		self.assertIn("Attribute table is mandatory", found[0][2])

	def test_variant_uom_must_match_template(self):
		found = self.check(variant("V", template="TAPE-T", uom="Inch", Length=2))
		self.assertEqual(
			found,
			[
				(
					0,
					"stock_uom",
					"Default Unit of Measure for Variant 'Inch' must be same as in Template 'Meter'",
				)
			],
		)

	def test_same_attributes_as_an_existing_variant(self):
		found = self.check(variant("EC-CH03-WH-HO", Endcap_Type="Solid", Finish="White"))
		self.assertEqual(found, [(0, "attributes", "Item variant EC-CH03-WH-SO exists with same attributes")])
		found = self.check(
			variant("A", Endcap_Type="Feed-Through", Finish="Black"),
			variant("B", Endcap_Type="Feed-Through", Finish="Black"),
		)
		self.assertEqual(found, [(1, "attributes", "Item variant A exists with same attributes")])

	def test_attribute_value_must_be_valid(self):
		found = self.check(variant("EC-CH03-WH-HO", Endcap_Type="Feed Through", Finish="White"))
		self.assertEqual(
			found,
			[
				(
					0,
					"attributes[0].attribute_value",
					"Attribute Value Feed Through is not valid for the selected attribute Endcap Type",
				)
			],
		)
		found = self.check(variant("T1", template="TAPE-T", uom="Meter", Length=2.25))
		self.assertIn("range of 1 to 10 in the increments of 0.5", found[0][2])
		self.assertEqual(self.check(variant("T2", template="TAPE-T", uom="Meter", Length="2.5")), [])

	def test_values_added_in_the_same_changeset_count(self):
		attribute = {
			"attribute_name": "Endcap Type",
			"item_attribute_values": [{"attribute_value": "Feed Through"}],
		}
		self.assertEqual(
			self.check(variant("V", Endcap_Type="Feed Through", Finish="White"), attributes=[attribute]), []
		)

	def test_template_must_have_variants_and_rows_must_match(self):
		self.assertIn("is not a template Item", self.check(variant("V", template="PLAIN", uom="Nos"))[0][2])
		found = self.check(variant("V", Endcap_Type="Solid", Colour="Red"))
		messages = [message for _, _, message in found]
		self.assertIn("Add a value for Finish, as on template EC-CH03", messages)
		self.assertIn("Colour is not an attribute of template EC-CH03", messages)

	def test_rules_run_inside_validate_for_written_item_fields_only(self):
		current = {
			("Item", "V"): {"record": variant("V", Endcap_Type="Solid", Finish="Black"), "modified": "m"}
		}
		existing = {**EXISTING, "Item": {"EC-CH03"}, "Item Attribute": {"Endcap Type", "Finish"}}
		errors, _, _ = run(
			[update("u", "Item", "V", {"item_name": "Renamed"})],
			current=current,
			existing=existing,
			lookup=SiteItems(),
		)
		self.assertEqual(errors, [])
		rows = [
			{"attribute": "Endcap Type", "attribute_value": "Solid"},
			{"attribute": "Finish", "attribute_value": "White"},
		]
		errors, _, _ = run(
			[update("u", "Item", "V", None, tables={"attributes": {"rows": rows}})],
			current=current,
			existing=existing,
			lookup=SiteItems(),
		)
		self.assertEqual(
			[f["message"] for f in errors], ["Item variant EC-CH03-WH-SO exists with same attributes"]
		)


class Meta(unittest.TestCase):
	def test_authorable_rule_matches_the_builder_selection(self):
		root = Path(meta.__file__).resolve().parents[1] / "doctype"
		docs = [json.loads(path.read_text()) for path in root.glob("*/*.json")]
		names = {doc["name"] for doc in docs if doc.get("doctype") == "DocType"}
		live = {
			doc["name"]
			for doc in docs
			if doc.get("doctype") == "DocType"
			and meta.is_authorable(doc["name"], doc.get("istable"), doc.get("issingle"))
		}
		builder = {
			name for name, entry in SCHEMA["doctypes"].items() if not entry.get("istable") and name in names
		}
		self.assertEqual(live, builder)
		self.assertEqual(meta.group("ilL-Spec-Driver"), "Specs")
		self.assertEqual(meta.group("ilL-Spec-Submittal-Mapping"), "Legacy")
		self.assertEqual(meta.group("Item Price"), "Items")

	def test_fields_carry_site_rules_and_write_access(self):
		class Field(dict):
			def get(self, key, default=None):
				return super().get(key, default)

		self.assertEqual(
			meta.field_dict(Field(fieldname="posted", fieldtype="Date", reqd=1, default="Today")),
			{"fieldname": "posted", "fieldtype": "Date", "default_dynamic": 1},
		)
		self.assertEqual(
			meta.field_dict(Field(fieldname="cost", fieldtype="Currency", permlevel=1), writable_levels={0}),
			{
				"fieldname": "cost",
				"fieldtype": "Currency",
				"permlevel": 1,
				"read_only": 1,
				"no_write_access": 1,
			},
		)

		class Meta_(Field):
			name = "Item"

		item = Meta_(istable=0)
		item.fields = [
			Field(fieldname="sb", fieldtype="Section Break"),
			Field(fieldname="ill_reel_tracked", fieldtype="Check"),
		]
		shaped = meta.doctype_dict(item)
		self.assertEqual(shaped["autoname"], "field:item_code", "falls back to the standard naming rule")
		self.assertEqual([f["fieldname"] for f in shaped["fields"]], ["ill_reel_tracked"])

	def test_fields_carry_their_desk_tab_and_section(self):
		class Field(dict):
			def get(self, key, default=None):
				return super().get(key, default)

		class Meta_(Field):
			name = "ilL-Fixture-Template"

		template = Meta_(istable=0)
		template.fields = [
			Field(fieldname="template_code", fieldtype="Data"),
			Field(fieldname="sb_optics", fieldtype="Section Break", label="Optics"),
			Field(fieldname="lens", fieldtype="Link"),
			Field(fieldname="cb", fieldtype="Column Break"),
			Field(fieldname="sb_more", fieldtype="Section Break"),
			Field(fieldname="beam", fieldtype="Data"),
			Field(fieldname="tab_web", fieldtype="Tab Break", label="Website"),
			Field(fieldname="slug", fieldtype="Data"),
			Field(fieldname="sb_seo", fieldtype="Section Break", label="SEO"),
			Field(fieldname="meta_title", fieldtype="Data"),
		]
		shaped = {
			f["fieldname"]: (f.get("tab"), f.get("section")) for f in meta.doctype_dict(template)["fields"]
		}
		self.assertEqual(
			shaped,
			{
				"template_code": (None, None),
				"lens": (None, "Optics"),
				"beam": (None, "Optics"),
				"slug": ("Website", "Website"),
				"meta_title": ("Website", "SEO"),
			},
		)


if __name__ == "__main__":
	unittest.main()
