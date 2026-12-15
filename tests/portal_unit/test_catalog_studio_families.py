"""Catalog Studio phase 2, pure parts: recipes, families and clone plans, media helpers.

Runs on the repository's DocType schema with an in-memory site; no Frappe runtime.
"""

import json
import unittest
from pathlib import Path

from illumenate_lighting.illumenate_lighting.catalog_authoring.catalog import links
from illumenate_lighting.illumenate_lighting.catalog_authoring.schema import build_schema
from illumenate_lighting.illumenate_lighting.catalog_studio import graph, media, recipes

SCHEMA = build_schema()
REPO = Path(__file__).resolve().parents[2]


class FakeSite:
	"""Records by (doctype, name); owned() scans them like the live Site does."""

	def __init__(self, records):
		self.records = records

	def schema(self, doctype):
		return SCHEMA

	def record(self, doctype, name):
		return self.records.get((doctype, name))

	def exists(self, doctype, name):
		return (doctype, name) in self.records

	def owned(self, doctype, name):
		found = []
		for (other, other_name), record in self.records.items():
			if (other == doctype and other_name == name) or graph.shared(other) or graph.is_template(other):
				continue
			if (doctype, name) in graph.owners(other, record, SCHEMA):
				found.append((other, other_name))
		return sorted(found)


def family_site():
	records = {
		("ilL-Fixture-Template", "CA01"): {
			"template_code": "CA01",
			"template_name": "Cascade CA01 Linear",
			"series": "Cascade",
			"default_profile_spec": "CH-CA01-WH",
			"webflow_product": "cascade-ca01",
			"product_status": "Active",
		},
		("ilL-Webflow-Product", "cascade-ca01"): {
			"product_slug": "cascade-ca01",
			"product_name": "Cascade CA01",
			"fixture_template": "CA01",
			"series": "Cascade",
			"webflow_item_id": "wf123",
			"is_active": 1,
		},
		("ilL-Spec-Profile", "CH-CA01-WH"): {"item": "CH-CA01-WH", "series": "Cascade"},
		("Item", "CH-CA01-WH"): {
			"item_code": "CH-CA01-WH",
			"item_name": "CA01 profile white",
			"item_group": "Profiles",
		},
		("ilL-Rel-Endcap-Map", "CA01-Solid-White"): {
			"fixture_template": "CA01",
			"endcap_style": "Solid",
			"endcap_color": "White",
			"endcap_item": "EC-CA01-WH",
		},
		("Item", "EC-CA01-WH"): {"item_code": "EC-CA01-WH", "item_group": "Accessories"},
		("ilL-Rel-Driver-Eligibility", "ilL-Fixture-Template-CA01-DRV-96"): {
			"template_type": "ilL-Fixture-Template",
			"fixture_template": "CA01",
			"driver_spec": "DRV-96",
		},
		("ilL-Spec-Driver", "DRV-96"): {"item": "DRV-96"},
		("Item", "DRV-96"): {"item_code": "DRV-96", "item_group": "Drivers"},
		("ilL-Attribute-Series", "Cascade"): {"series_name": "Cascade"},
		# Another family: not reached from CA01.
		("ilL-Fixture-Template", "CA02"): {"template_code": "CA02", "series": "Cascade"},
	}
	return FakeSite(records)


AUTHORABLE = [name for name in SCHEMA["doctypes"] if not SCHEMA["doctypes"][name].get("istable")]


class Families(unittest.TestCase):
	def test_open_family_holds_links_and_owned_records_but_no_shared_masters(self):
		family = graph.Family(family_site(), AUTHORABLE)
		nodes, truncated = family.walk(("ilL-Fixture-Template", "CA01"))
		found = {(node["doctype"], node["name"]): node["via"] for node in nodes}
		self.assertFalse(truncated)
		self.assertEqual(found[("ilL-Fixture-Template", "CA01")], "root")
		self.assertEqual(found[("ilL-Webflow-Product", "cascade-ca01")], "link")
		self.assertEqual(found[("ilL-Rel-Endcap-Map", "CA01-Solid-White")], "owned")
		self.assertEqual(found[("ilL-Rel-Driver-Eligibility", "ilL-Fixture-Template-CA01-DRV-96")], "owned")
		self.assertIn(("Item", "CH-CA01-WH"), found)
		self.assertIn(("ilL-Spec-Driver", "DRV-96"), found)
		self.assertNotIn(("ilL-Attribute-Series", "Cascade"), found)
		self.assertNotIn(("ilL-Fixture-Template", "CA02"), found)

	def test_limit_truncates(self):
		family = graph.Family(family_site(), AUTHORABLE, limit=2)
		_nodes, truncated = family.walk(("ilL-Fixture-Template", "CA01"))
		self.assertTrue(truncated)

	def test_owner_prefers_template_then_spec_then_item(self):
		self.assertEqual(
			graph.owners("ilL-Rel-Endcap-Map", {"fixture_template": "CA01", "endcap_item": "EC"}, SCHEMA),
			[("ilL-Fixture-Template", "CA01")],
		)
		self.assertEqual(graph.owners("ilL-Spec-Driver", {"item": "DRV-96"}, SCHEMA), [("Item", "DRV-96")])
		self.assertEqual(
			graph.owners(
				"ilL-Rel-Driver-Eligibility",
				{"template_type": "ilL-Fixture-Template", "fixture_template": "CA01", "driver_spec": "D"},
				SCHEMA,
			),
			[("ilL-Fixture-Template", "CA01")],
		)

	def test_rule_renamer_keeps_case(self):
		rename = graph.rule_renamer([{"find": "ca01", "replace": "ca02"}])
		self.assertEqual(rename("CH-CA01-WH / cascade-ca01 / Ca01"), "CH-CA02-WH / cascade-ca02 / ca02")
		exact = graph.rule_renamer([{"find": "CA01", "replace": "Zz9"}], match_case=True)
		self.assertEqual(exact("CA01 ca01"), "Zz9 ca01")


class Clone(unittest.TestCase):
	def plan(self, **kwargs):
		family = graph.Family(family_site(), AUTHORABLE)
		rename = graph.rule_renamer([{"find": "CA01", "replace": "CA03"}])
		nodes, _ = family.plan(("ilL-Fixture-Template", "CA01"), rename, **kwargs)
		return family, nodes, {(node["doctype"], node["name"]): node for node in nodes}

	def test_records_whose_name_changes_are_copied_others_linked(self):
		_family, _nodes, by = self.plan()
		self.assertEqual(by["ilL-Fixture-Template", "CA01"]["mode"], "copy")
		self.assertEqual(by["ilL-Fixture-Template", "CA01"]["new_name"], "CA03")
		self.assertEqual(by["ilL-Webflow-Product", "cascade-ca01"]["new_name"], "cascade-ca03")
		self.assertEqual(by["Item", "CH-CA01-WH"]["new_name"], "CH-CA03-WH")
		# A spec named by its Item follows the Item.
		self.assertEqual(by["ilL-Spec-Profile", "CH-CA01-WH"]["new_name"], "CH-CA03-WH")
		# A format name follows its links: the copied template.
		self.assertEqual(by["ilL-Rel-Endcap-Map", "CA01-Solid-White"]["new_name"], "CA03-Solid-White")
		# The shared driver keeps its name, so it stays a link and is not followed.
		self.assertEqual(by["ilL-Spec-Driver", "DRV-96"]["mode"], "link")
		self.assertNotIn(("Item", "DRV-96"), by)

	def test_a_new_name_that_exists_links_the_existing_record(self):
		family = graph.Family(family_site(), AUTHORABLE)
		rename = graph.rule_renamer([{"find": "CA01", "replace": "CA02"}])
		nodes, _ = family.plan(("ilL-Fixture-Template", "CA01"), rename)
		root = next(node for node in nodes if node["via"] == "root")
		self.assertEqual((root["mode"], root["modes"]), ("existing", ["existing", "link"]))

	def test_modes_override_and_copies_follow_links(self):
		family, nodes, by = self.plan(modes={"Item\nEC-CA01-WH": "link"})
		self.assertEqual(by["Item", "EC-CA01-WH"]["mode"], "link")
		records, cleared = family.copies(nodes)
		made = {(row["doctype"], row["source"]): row["values"] for row in records}
		template = made["ilL-Fixture-Template", "CA01"]
		self.assertEqual(template["template_code"], "CA03")
		self.assertEqual(template["default_profile_spec"], "CH-CA03-WH")
		self.assertEqual(template["product_status"], "Draft")
		self.assertNotIn("webflow_product", template)
		self.assertEqual(
			cleared, [{"doctype": "ilL-Fixture-Template", "name": "CA03", "product": "cascade-ca03"}]
		)
		product = made["ilL-Webflow-Product", "cascade-ca01"]
		self.assertEqual((product["product_slug"], product["fixture_template"]), ("cascade-ca03", "CA03"))
		self.assertNotIn("webflow_item_id", product)
		self.assertEqual(product["is_active"], 0)
		endcap = made["ilL-Rel-Endcap-Map", "CA01-Solid-White"]
		self.assertEqual((endcap["fixture_template"], endcap["endcap_item"]), ("CA03", "EC-CA01-WH"))
		self.assertNotIn("name", endcap)
		# Text keeps its words unless asked.
		self.assertEqual(made["Item", "CH-CA01-WH"]["item_name"], "CA01 profile white")

	def test_rename_text_also_rewrites_text_fields(self):
		family = graph.Family(family_site(), AUTHORABLE)
		rename = graph.rule_renamer([{"find": "CA01", "replace": "CA03"}])
		nodes, _ = family.plan(("ilL-Fixture-Template", "CA01"), rename, rename)
		records, _ = family.copies(nodes, rename)
		item = next(row for row in records if row["source"] == "CH-CA01-WH" and row["doctype"] == "Item")
		self.assertEqual(item["values"]["item_name"], "CA03 profile white")

	def test_root_without_a_matching_rule_is_linked(self):
		family = graph.Family(family_site(), AUTHORABLE)
		nodes, _ = family.plan(("ilL-Fixture-Template", "CA01"), graph.rule_renamer([]))
		self.assertEqual(nodes[0]["mode"], "link")
		self.assertIn("rename rule", nodes[0]["reason"])


SOURCE = {"code": "DEMO", "series": "Example Series", "product_name": "Example Series Driver", "prefix": ""}
BODY = {
	"records": {
		"ilL-Attribute-Series": [{"series_name": "Example Series", "code": "DEMO"}],
		"Item": [
			{
				"item_code": "DRV-DEMO-96",
				"item_name": "Example Series Driver 96W",
				"item_group": "Drivers",
				"stock_uom": "Nos",
			}
		],
		"ilL-Spec-Driver": [{"item": "DRV-DEMO-96", "max_wattage": 96, "voltage_output": "24V DC"}],
		"ilL-Driver-Template": [
			{
				"template_code": "DRV-DEMO",
				"template_name": "Example Series Driver",
				"series": "Example Series",
			}
		],
	},
	"external_links": {"ilL-Attribute-Output Voltage": ["24V DC", "48V DC"], "Item Group": ["Drivers"]},
}


def exists_from(present):
	return lambda doctype, names: {name for name in names if (doctype, name) in present}


class Recipes(unittest.TestCase):
	def test_renamer_follows_code_series_and_name_without_touching_longer_codes(self):
		rename = recipes.renamer(SOURCE, {"code": "LX2", "series": "Lux", "product_name": ""})
		self.assertEqual(rename("DRV-DEMO-96"), "DRV-LX2-96")
		self.assertEqual(rename("drv-demo-96"), "drv-lx2-96")
		self.assertEqual(rename("DEMO2"), "DEMO2")
		self.assertEqual(rename("Example Series Driver"), "Lux Driver")
		self.assertEqual(rename("Example Series"), "Lux")

	def test_run_renames_links_and_reuses_existing_attributes(self):
		present = {
			("ilL-Attribute-Series", "Lux"),
			("ilL-Attribute-Output Voltage", "24V DC"),
			("Item Group", "Drivers"),
		}
		result = recipes.run(BODY, SOURCE, {"code": "LX", "series": "Lux"}, SCHEMA, exists_from(present))
		made = {row["doctype"]: row["values"] for row in result["records"]}
		self.assertEqual(result["reused"], [{"doctype": "ilL-Attribute-Series", "name": "Lux"}])
		self.assertNotIn("ilL-Attribute-Series", made)
		self.assertEqual(made["Item"]["item_code"], "DRV-LX-96")
		self.assertEqual(made["ilL-Spec-Driver"]["item"], "DRV-LX-96")
		self.assertEqual(made["ilL-Driver-Template"]["series"], "Lux")
		self.assertEqual(result["missing"], [{"doctype": "ilL-Attribute-Output Voltage", "name": "48V DC"}])

	def test_picks_relink_placeholders(self):
		body = json.loads(json.dumps(BODY))
		body["records"]["ilL-Spec-Driver"][0]["voltage_output"] = "48V DC"
		result = recipes.run(
			body,
			SOURCE,
			{"code": "LX", "series": "Lux"},
			SCHEMA,
			exists_from(set()),
			picks={"ilL-Attribute-Output Voltage\n48V DC": "48V"},
		)
		spec = next(row["values"] for row in result["records"] if row["doctype"] == "ilL-Spec-Driver")
		self.assertEqual(spec["voltage_output"], "48V")
		self.assertNotIn({"doctype": "ilL-Attribute-Output Voltage", "name": "48V DC"}, result["missing"])

	def test_unknown_doctypes_and_fields_are_dropped(self):
		body = {"records": {"Not-A-DocType": [{"x": 1}], "Item": [{"item_code": "DEMO-1", "gone_field": 3}]}}
		result = recipes.run(body, SOURCE, {"code": "N", "series": "S"}, SCHEMA, exists_from(set()))
		self.assertEqual(result["records"], [{"doctype": "Item", "values": {"item_code": "N-1"}}])
		self.assertTrue(result["skipped"])

	def test_from_ops_keeps_creates_and_lists_outside_links(self):
		operations = [
			{
				"id": "r1",
				"op": "create",
				"doctype": "Item",
				"values": {"item_code": "A", "item_group": "Drivers"},
			},
			{
				"id": "r2",
				"op": "create",
				"doctype": "ilL-Spec-Driver",
				"values": {"item": "A", "voltage_output": "24V DC"},
			},
			{
				"id": "r3",
				"op": "update",
				"doctype": "Item",
				"name": "B",
				"set": {"item_name": "x"},
				"base": {},
			},
		]
		body = recipes.from_ops(operations, SCHEMA)
		self.assertEqual(set(body["records"]), {"Item", "ilL-Spec-Driver"})
		self.assertEqual(
			body["external_links"], {"Item Group": ["Drivers"], "ilL-Attribute-Output Voltage": ["24V DC"]}
		)
		self.assertEqual(recipes.count(body), 2)

	def test_a_saved_recipe_runs_without_its_submittal_mappings(self):
		body = {
			"records": {
				"ilL-Spec-Submittal-Mapping": [{"fixture_template": "ILL-DEMO-SW", "pdf_field_name": "cct"}],
				"ilL-Attribute-Series": [{"series_name": "Example Series"}],
			}
		}
		source = {"code": "DEMO", "series": "Example Series", "product_name": "", "prefix": ""}
		result = recipes.run(body, source, {"code": "QQ9", "series": "Qseries"}, SCHEMA, exists_from(set()))
		self.assertEqual([row["doctype"] for row in result["records"]], ["ilL-Attribute-Series"])
		self.assertIn("1 rows left out", result["skipped"][0])

	def test_builtin_rows_come_from_the_builder_library(self):
		starters = json.loads(recipes.STARTERS.read_text())
		examples = json.loads(recipes.EXAMPLES.read_text())
		self.assertEqual(
			recipes.STARTERS.parent, REPO / "illumenate_lighting/illumenate_lighting/catalog_studio/builtin"
		)
		rows = recipes.builtin_rows(starters, examples)
		self.assertEqual(len(rows), len(starters) + len(examples))
		sources = [row["source"] for row in rows]
		self.assertEqual(len(sources), len(set(sources)))
		fixture = next(row for row in rows if row["source"] == "library:fixture-family")
		self.assertEqual((fixture["code"], fixture["product_type"]), ("DEMO", "Linear fixture"))
		self.assertGreater(recipes.count(fixture["body"]), 80)
		# Submittal mappings are legacy (speed PDR L1): no built-in recipe makes them.
		for row in rows:
			self.assertFalse(
				[doctype for doctype in row["body"]["records"] if recipes.is_legacy(doctype)], row["source"]
			)
		example = next(row for row in rows if row["source"] == "example:driver")
		self.assertEqual(example["prefix"], "Example")
		# Every built-in recipe runs on the repository schema and renames its DEMO code away.
		for row in rows:
			source = {key: row[key] for key in ("code", "series", "product_name", "prefix")}
			result = recipes.run(
				row["body"], source, {"code": "QQ9", "series": "Qseries"}, SCHEMA, exists_from(set())
			)
			text = json.dumps(result["records"])
			self.assertNotIn("DEMO", text, row["source"])
			self.assertTrue(result["records"], row["source"])


class Media(unittest.TestCase):
	def test_attach_values_and_url_replacement_reach_child_rows(self):
		values = {
			"product_slug": "x",
			"featured_image": "/private/files/a.jpg",
			"gallery_images": [{"image": "/private/files/b.jpg"}, {"image": "/files/c.jpg"}],
		}
		staged = {"/private/files/a.jpg": "F1", "/private/files/b.jpg": "F2"}
		self.assertEqual(
			media.staged_urls("ilL-Webflow-Product", values, SCHEMA, staged),
			{"/private/files/a.jpg": ["featured_image"], "/private/files/b.jpg": ["image"]},
		)
		replaced = media.replace_urls(
			"ilL-Webflow-Product",
			values,
			SCHEMA,
			{"/private/files/a.jpg": "/files/a.jpg", "/private/files/b.jpg": "/files/b.jpg"},
		)
		self.assertEqual(replaced["featured_image"], "/files/a.jpg")
		self.assertEqual(
			[row["image"] for row in replaced["gallery_images"]], ["/files/b.jpg", "/files/c.jpg"]
		)
		self.assertEqual(values["featured_image"], "/private/files/a.jpg")

	def test_parse_media(self):
		self.assertEqual(media.parse_media(None), {"rows": [], "zip": None})
		self.assertEqual(media.parse_media("[1]"), {"rows": [], "zip": None})
		self.assertEqual(
			media.parse_media(json.dumps({"rows": [{"product_slug": "a"}], "zip": " /files/m.zip "})),
			{"rows": [{"product_slug": "a"}], "zip": " /files/m.zip "},
		)


class Links(unittest.TestCase):
	def test_copies_have_no_links_to_the_originals_they_replace(self):
		family = graph.Family(family_site(), AUTHORABLE)
		rename = graph.rule_renamer([{"find": "CA01", "replace": "CA03"}])
		nodes, _ = family.plan(("ilL-Fixture-Template", "CA01"), rename)
		records, _ = family.copies(nodes)
		copied = {(node["doctype"], node["name"]) for node in nodes if node["mode"] == "copy"}
		for row in records:
			for target, value, _path in links(row["doctype"], row["values"], SCHEMA):
				self.assertNotIn((target, value), copied, row)


if __name__ == "__main__":
	unittest.main()
