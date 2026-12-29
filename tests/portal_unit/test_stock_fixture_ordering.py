"""Ordering Pre-Assembled fixtures (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP5).

The dealer's choices must match exactly one active Stock Variant, whose purchased Item becomes an
ACCESSORY schedule line marked "Pre-Assembled Linear" (like a configured power supply). Nothing is
built: the line converts to one Item row on the quote.
"""

import json
import types
import unittest
from unittest.mock import MagicMock

from template_calculation_cases import load, site
from test_services import ROOT, Record, load_service
from test_template_preassembled import pre_assembled, site_data

CONFIGURATOR = ROOT + ".api.stock_fixture_configurator"


def _module(name, **values):
	module = types.ModuleType(name)
	for key, value in values.items():
		setattr(module, key, value)
	return module


def stubs():
	"""The access decorators and power supply helpers the configurator imports."""
	return {
		"frappe.rate_limiter": _module("frappe.rate_limiter", rate_limit=lambda **kw: lambda fn: fn),
		ROOT + ".portal.configurator_access": _module(
			ROOT + ".portal.configurator_access", price_scoped=lambda fn: fn
		),
		ROOT + ".portal_listing": _module(
			ROOT + ".portal_listing",
			template_scoped=lambda *a, **kw: lambda fn: fn,
			product_template=lambda field: lambda arguments: None,
		),
		ROOT + ".api.driver_controller_configurator": _module(
			ROOT + ".api.driver_controller_configurator",
			template_image=lambda template: None,
			_pricing=lambda base, adders: {"total_msrp": float(base) + adders},
			_stock=lambda item: {"in_stock": True},
			_coerce_selections=lambda value: value if isinstance(value, dict) else json.loads(value or "{}"),
		),
	}


def ordering_data(**template_values):
	data = site_data()
	template = pre_assembled(**template_values)
	values = {key: value for key, value in template.items() if key not in ("doctype", "name", "flags")}
	values.setdefault("is_active", 1)
	for index, row in enumerate(values["stock_variants"], 1):
		row["name"] = f"row-{index}"
	data["ilL-Fixture-Template"] = {"VND-LN01": values}
	for item in data["Item"].values():
		item.setdefault("item_name", "Vendor fixture")
	return data


class Configurator(unittest.TestCase):
	def enter(self, data=None):
		context = site(data or ordering_data(), modules=stubs())
		frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		items = (data or ordering_data())["Item"]

		def get_all(doctype, filters=None, pluck=None, **kwargs):
			names = filters["name"][1]
			return [name for name in names if items.get(name, {}).get("disabled") == filters.get("disabled")]

		frappe.db.get_all = get_all
		load(ROOT + ".api.item_availability")
		load(ROOT + ".template_preassembled")
		load(ROOT + ".template_calculations")
		return load(CONFIGURATOR)

	def test_init_offers_the_steps_the_variants_differ_in(self):
		module = self.enter()
		result = module.get_stock_fixture_configurator_init(template="VND-LN01")
		self.assertTrue(result["success"])
		# The inactive 8 ft variant is not offered; lens and mounting have one value each.
		self.assertEqual(
			[step["name"] for step in result["steps"]], ["cct", "output_level", "finish", "length_code"]
		)
		self.assertEqual([o["value"] for o in result["options"]["length_code"]], ["2", "4"])
		self.assertEqual([o["label"] for o in result["options"]["length_code"]], ["2ft (24in)", "4ft (48in)"])
		self.assertEqual(result["part_number_prefix"], "LIN-LN01")
		self.assertEqual(result["product"]["product_type"], "Pre-Assembled Linear")

	def test_cascading_narrows_to_reachable_variants(self):
		module = self.enter()
		result = module.get_stock_fixture_cascading_options(
			template="VND-LN01", step_name="length_code", selections=json.dumps({"length_code": "2"})
		)
		self.assertTrue(result["success"])
		updated = {name: [o["value"] for o in values] for name, values in result["updated_options"].items()}
		self.assertEqual(updated["cct"], ["3000K"])
		self.assertEqual(updated["output_level"], ["300 lm/ft"])
		self.assertEqual(updated["finish"], ["Black"])
		self.assertEqual(result["matching_variant_count"], 1)

	def test_cascading_clears_an_unreachable_choice(self):
		module = self.enter()
		result = module.get_stock_fixture_cascading_options(
			template="VND-LN01",
			step_name="length_code",
			selections=json.dumps({"length_code": "2", "output_level": "450 lm/ft"}),
		)
		self.assertIn("output_level", result["clear_selections"])

	def test_validate_resolves_one_variant(self):
		module = self.enter()
		selections = {"cct": "4000K", "output_level": "300 lm/ft", "finish": "Black", "length_code": "4"}
		result = module.validate_stock_fixture_configuration(
			template="VND-LN01", selections=json.dumps(selections)
		)
		self.assertTrue(result["success"], result)
		self.assertEqual(result["part_number"], "LIN-LN01-4-30-40-BK")
		self.assertEqual(result["variant"]["item"], "ITM-V3")
		self.assertEqual(result["variant"]["variant_name"], "row-3")
		self.assertEqual(result["variant"]["length_code"], "4")
		self.assertEqual(result["pricing"]["total_msrp"], 100.0)
		labels = {row["label"]: row["value"] for row in result["specs"]}
		self.assertEqual(labels["Length"], "4ft (48in)")
		self.assertEqual(labels["Wattage"], "18 W")
		self.assertEqual(labels["Delivered lumens"], "1280 lm")
		self.assertEqual(labels["Max run"], "10 fixtures per feed")

	def test_the_part_number_is_the_sku_series_code_and_the_variant_code(self):
		# Owner, 2026-12-28: LIN- is a vendor's pre-made length, never ILL-LIN-.
		module = self.enter()
		template = {"name": "ILL-LNC-SW", "sku_series_code": "LIN-LNC-SW"}
		self.assertEqual(
			module.part_number(template, {"variant_code": "20-30K-200-120V-SV-48"}),
			"LIN-LNC-SW-20-30K-200-120V-SV-48",
		)

	def test_validate_needs_every_step(self):
		module = self.enter()
		result = module.validate_stock_fixture_configuration(
			template="VND-LN01", selections=json.dumps({"cct": "3000K"})
		)
		self.assertFalse(result["success"])
		self.assertEqual(result["missing_steps"], ["Output", "Finish", "Length"])

	def test_validate_refuses_a_combination_no_variant_has(self):
		module = self.enter()
		selections = {"cct": "4000K", "output_level": "450 lm/ft", "finish": "White", "length_code": "4"}
		result = module.validate_stock_fixture_configuration(
			template="VND-LN01", selections=json.dumps(selections)
		)
		self.assertFalse(result["success"])
		self.assertIn("No fixture matches", result["error"])

	def test_disabled_item_is_not_offered(self):
		data = ordering_data()
		data["Item"]["ITM-V4"]["disabled"] = 1
		module = self.enter(data)
		result = module.get_stock_fixture_configurator_init(template="VND-LN01")
		self.assertNotIn("450 lm/ft", [o["value"] for o in result["options"].get("output_level", [])])

	def test_only_active_pre_assembled_templates(self):
		data = ordering_data()
		data["ilL-Fixture-Template"]["VND-LN01"]["build_type"] = "Built In-House"
		module = self.enter(data)
		self.assertFalse(module.get_stock_fixture_configurator_init(template="VND-LN01")["success"])
		data = ordering_data()
		data["ilL-Fixture-Template"]["VND-LN01"]["is_active"] = 0
		module = self.enter(data)
		self.assertFalse(module.get_stock_fixture_configurator_init(template="VND-LN01")["success"])

	def test_a_single_variant_template_has_no_steps_and_validates(self):
		data = ordering_data()
		template = data["ilL-Fixture-Template"]["VND-LN01"]
		template["stock_variants"] = template["stock_variants"][:1]
		module = self.enter(data)
		self.assertEqual(module.get_stock_fixture_configurator_init(template="VND-LN01")["steps"], [])
		result = module.validate_stock_fixture_configuration(template="VND-LN01", selections="{}")
		self.assertTrue(result["success"])
		self.assertEqual(result["variant"]["item"], "ITM-V1")


class Row(Record):
	def __setattr__(self, key, value):
		self[key] = value

	def set(self, key, value):
		self[key] = value


SERVER_RESULT = {
	"success": True,
	"template_code": "VND-LN01",
	"template_name": "Vendor Linear",
	"part_number": "LIN-LN01-4-30-40-BK",
	"selections": {"cct": "4000K", "output_level": "300 lm/ft", "finish": "Black", "length_code": "4"},
	"variant": {"variant_name": "row-3", "variant_code": "4-30-40-BK", "item": "ITM-V3", "length_code": "4"},
}


def line_deps(line=None, schedule=None, validate=None, visible=None):
	return {
		ROOT + ".portal.access": types.SimpleNamespace(require_catalog_access=MagicMock()),
		ROOT + ".portal.configuration": types.SimpleNamespace(
			RECEIPT="Receipt",
			object_value=lambda v, label: json.loads(v) if isinstance(v, str) else (v or {}),
			resolve_line=lambda *a: line,
			schedule_context=MagicMock(return_value=schedule),
		),
		ROOT + ".portal.configurator_access": types.SimpleNamespace(require_configurator=MagicMock()),
		ROOT + ".portal.line_fields": types.SimpleNamespace(
			LINE_PRODUCT_FIELDS=(
				"configured_fixture",
				"tape_neon_template",
				"fixture_template",
				"accessory_item",
			)
		),
		ROOT + ".portal.rollout": types.SimpleNamespace(require_family=MagicMock()),
		ROOT + ".api.build_artifacts": types.SimpleNamespace(atomic_build=lambda fn: fn),
		ROOT + ".api.stock_fixture_configurator": types.SimpleNamespace(
			STEPS=[
				{"name": n}
				for n in (
					"environment_rating",
					"cct",
					"lens_appearance",
					"output_level",
					"mounting_method",
					"finish",
					"length_code",
				)
			],
			validate=validate or MagicMock(return_value=SERVER_RESULT),
		),
		ROOT + ".portal_listing": types.SimpleNamespace(require_template_visible=visible or MagicMock()),
		ROOT + ".api.portal": types.SimpleNamespace(orderable_item_problem=MagicMock(return_value=None)),
		ROOT + ".portal.product_finder.sessions": types.SimpleNamespace(decoded=json.loads),
	}


class Line(unittest.TestCase):
	def module(self, **deps):
		context = load_service(ROOT + ".portal.stock_fixture_configuration", line_deps(**deps))
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		frappe.db.get_value.side_effect = lambda doctype, *a, **k: (
			"Pre-Assembled Fixtures" if doctype == "Item" else None
		)
		return module, frappe

	def test_write_line(self):
		module, _frappe = self.module()
		line = Row(configured_fixture="ILL-CF-1", tape_neon_template="T")
		module.write_line(line, SERVER_RESULT)
		self.assertEqual(line.manufacturer_type, "ACCESSORY")
		self.assertEqual(line.product_type, "Pre-Assembled Linear")
		self.assertEqual(line.configuration_status, "Configured")
		self.assertEqual(line.fixture_template, "VND-LN01")
		self.assertEqual(line.accessory_item, "ITM-V3")
		self.assertEqual(line.accessory_product_type, "Pre-Assembled Fixtures")
		# Our part number, never the vendor's.
		self.assertEqual(line.accessory_item_name, "Vendor Linear · LIN-LN01-4-30-40-BK")
		# Whatever product the line had before is gone.
		self.assertIsNone(line.configured_fixture)
		self.assertIsNone(line.tape_neon_template)
		stored = json.loads(line.variant_selections)
		self.assertEqual(stored["product_category"], "Pre-Assembled Linear")
		self.assertEqual(stored["variant_name"], "row-3")
		self.assertEqual(stored["length_code"], "4")
		self.assertEqual(module.stock_fixture_configuration(line), stored)
		self.assertTrue(module.is_stock_fixture_line(line))

	def test_other_lines_are_not_stock_fixtures(self):
		module, _frappe = self.module()
		driver = Record(
			manufacturer_type="ACCESSORY",
			driver_template="PS-UNIV",
			accessory_item="DRV-60",
			variant_selections=json.dumps({"product_category": "Driver"}),
		)
		self.assertIsNone(module.stock_fixture_configuration(driver))
		self.assertFalse(module.is_stock_fixture_line(driver))
		fixture = Record(
			manufacturer_type="ILLUMENATE", product_type="Linear Fixture", fixture_template="ILL-SH01-SW"
		)
		self.assertFalse(module.is_stock_fixture_line(fixture))
		pending = Record(
			manufacturer_type="ACCESSORY", product_type="Pre-Assembled Linear", fixture_template="VND-LN01"
		)
		self.assertTrue(module.is_stock_fixture_line(pending))
		# Reconfigured as a power supply: the writer cleared fixture_template but kept product_type.
		reused = Record(
			manufacturer_type="ACCESSORY",
			product_type="Pre-Assembled Linear",
			driver_template="PS-UNIV",
			accessory_item="DRV-60",
			variant_selections=json.dumps({"product_category": "Driver"}),
		)
		self.assertFalse(module.is_stock_fixture_line(reused))

	def args(self, **overrides):
		return {
			"schedule_name": "S",
			"template": "VND-LN01",
			"selections": {**SERVER_RESULT["selections"], "item_code": "FORGED"},
			"idempotency_key": "retry-key",
			"expected_modified": "old",
			"line_key": "L",
			"metadata": {"qty": 4, "line_id": "L1", "location": "Cove"},
			**overrides,
		}

	def test_save_writes_the_server_item_and_is_idempotent(self):
		line = Row(line_key="L", qty=1, line_id="", configured_fixture="OLD")
		schedule = Record(
			name="S", modified="old", status="DRAFT", is_locked=0, lines=[line], save=MagicMock()
		)
		validate = MagicMock(return_value=SERVER_RESULT)
		module, frappe = self.module(line=line, schedule=schedule, validate=validate)
		frappe.db.exists = MagicMock(return_value=True)
		result = module.save(**self.args())
		self.assertTrue(result["success"])
		self.assertEqual(result["item_code"], "ITM-V3")
		slug, selections, template = validate.call_args.args
		self.assertEqual((slug, template), (None, "VND-LN01"))
		# Only step values reach the resolver: a forged Item is ignored.
		self.assertEqual(selections, SERVER_RESULT["selections"])
		self.assertEqual((line.qty, line.line_id, line.location), (4, "L1", "Cove"))
		self.assertIsNone(line.configured_fixture)
		self.assertEqual(line.accessory_item, "ITM-V3")
		schedule.save.assert_called_once()
		receipt = frappe.get_doc.call_args.args[0]
		frappe.db.get_value.side_effect = None
		frappe.db.get_value.return_value = Record(
			request_hash=receipt["request_hash"], response_json=receipt["response_json"]
		)
		self.assertTrue(module.save(**self.args())["already_existed"])
		validate.assert_called_once()

	def test_save_refuses(self):
		line = Row(line_key="L", qty=1, line_id="")
		schedule = Record(
			name="S", modified="old", status="DRAFT", is_locked=0, lines=[line], save=MagicMock()
		)
		validate = MagicMock(
			return_value={"success": False, "error": "No fixture matches that combination of options"}
		)
		module, frappe = self.module(line=line, schedule=schedule, validate=validate)
		frappe.db.exists = MagicMock(return_value=True)
		frappe.db.get_value.side_effect = None
		frappe.db.get_value.return_value = None
		with self.assertRaisesRegex(ValueError, "No fixture matches"):
			module.save(**self.args())
		validate.return_value = SERVER_RESULT
		with self.assertRaisesRegex(ValueError, "fixture type"):
			module.save(**self.args(metadata={}))
		with self.assertRaisesRegex(ValueError, "changed"):
			module.save(**self.args(expected_modified="newer"))
		schedule.save.assert_not_called()

	def test_save_refuses_a_template_the_dealer_is_not_offered(self):
		line = Row(line_key="L", qty=1, line_id="")
		schedule = Record(
			name="S", modified="old", status="DRAFT", is_locked=0, lines=[line], save=MagicMock()
		)
		visible = MagicMock(side_effect=LookupError("not found"))
		module, frappe = self.module(line=line, schedule=schedule, visible=visible)
		frappe.db.exists = MagicMock(return_value=True)
		frappe.db.get_value.side_effect = None
		frappe.db.get_value.return_value = None
		with self.assertRaises(LookupError):
			module.save(**self.args())
		schedule.save.assert_not_called()


class AddLine(unittest.TestCase):
	def append(self, line_data, template=None):
		extras = {
			ROOT + ".api.portal": _module(
				ROOT + ".api.portal",
				is_extrusion_kit_group=lambda group: False,
				is_power_supply_group=lambda group: False,
			)
		}
		with load_service(ROOT + ".portal.line_add", extras) as (module, frappe):
			frappe.db.get_value.side_effect = lambda doctype, name, fields=None, **kw: (
				template if doctype == "ilL-Fixture-Template" else None
			)

			class Row(dict):
				def __getattr__(self, key):
					return self.get(key)

				def __setattr__(self, key, value):
					self[key] = value

				def set(self, key, value):
					self[key] = value

			lines = []
			schedule = MagicMock()
			schedule.append.side_effect = lambda table, values: lines.append(Row(values)) or lines[-1]
			error = module.append_line(schedule, line_data, False)
		return error, lines[-1]

	def test_a_pre_assembled_template_becomes_a_pending_accessory_line(self):
		error, line = self.append(
			{
				"line_id": "A1",
				"manufacturer_type": "ILLUMENATE",
				"product_type": "Linear Fixture",
				"fixture_template": "VND-LN01",
			},
			{"is_active": 1, "build_type": "Pre-Assembled"},
		)
		self.assertIsNone(error)
		self.assertEqual(line.manufacturer_type, "ACCESSORY")
		self.assertEqual(line.product_type, "Pre-Assembled Linear")
		self.assertEqual(line.fixture_template, "VND-LN01")
		self.assertEqual(line.configuration_status, "Pending")

	def test_an_inactive_one_is_refused(self):
		error, _line = self.append(
			{
				"line_id": "A1",
				"manufacturer_type": "ACCESSORY",
				"product_type": "Pre-Assembled Linear",
				"fixture_template": "VND-LN01",
			},
			{"is_active": 0, "build_type": "Pre-Assembled"},
		)
		self.assertIn("Pre-Assembled", error)

	def test_a_template_not_found_is_left_to_the_usual_checks(self):
		error, line = self.append(
			{
				"line_id": "A1",
				"manufacturer_type": "ILLUMENATE",
				"product_type": "Linear Fixture",
				"fixture_template": "GONE",
			},
			None,
		)
		self.assertIsNone(error)
		self.assertEqual(line.manufacturer_type, "ILLUMENATE")

	def test_a_built_in_house_template_is_unchanged(self):
		error, line = self.append(
			{
				"line_id": "A1",
				"manufacturer_type": "ILLUMENATE",
				"product_type": "Linear Fixture",
				"fixture_template": "ILL-SH01-SW",
			},
			{"is_active": 1, "build_type": "Built In-House"},
		)
		self.assertIsNone(error)
		self.assertEqual(line.manufacturer_type, "ILLUMENATE")
		self.assertEqual(line.product_type, "Linear Fixture")


class Unconfigured(unittest.TestCase):
	def test_pending_and_configured_lines(self):
		document = types.SimpleNamespace(Document=object)
		extras = {"frappe.model": types.SimpleNamespace(document=document), "frappe.model.document": document}
		with load_service(
			ROOT + ".doctype.ill_project_fixture_schedule.ill_project_fixture_schedule", extras
		) as (module, _f):
			pending = Record(
				manufacturer_type="ACCESSORY",
				product_type="Pre-Assembled Linear",
				fixture_template="VND-LN01",
			)
			self.assertTrue(module.is_unconfigured(pending))
			configured = Record(pending, accessory_item="ITM-V3")
			self.assertFalse(module.is_unconfigured(configured))
			# Plain accessories and power supplies are unchanged.
			self.assertFalse(
				module.is_unconfigured(Record(manufacturer_type="ACCESSORY", accessory_item="X"))
			)
			self.assertTrue(
				module.is_unconfigured(Record(manufacturer_type="ACCESSORY", driver_template="PS"))
			)


if __name__ == "__main__":
	unittest.main()


class Desk(unittest.TestCase):
	"""The desk Quotation / Sales Order dialog adds a Pre-Assembled fixture like a power supply."""

	def test_desk_row_is_the_variant_item_at_its_msrp(self):
		from test_desk_catalog_lines import DeskCatalogLines, families
		from test_desk_configurator_save import desk, stub

		validate = MagicMock(
			return_value={**SERVER_RESULT, "pricing": {"total_msrp": 100}, "product_slug": ""}
		)
		writer = MagicMock()
		modules = {
			**families(),
			ROOT + ".api.stock_fixture_configurator": stub(
				ROOT + ".api.stock_fixture_configurator",
				STEPS=[{"name": n} for n in ("cct", "output_level", "finish", "length_code")],
				validate=validate,
			),
			ROOT + ".portal.stock_fixture_configuration": stub(
				ROOT + ".portal.stock_fixture_configuration",
				line_description=lambda *parts: " · ".join(p for p in parts if p),
				write_line=writer,
			),
		}
		with desk() as (module, frappe, *_):
			result = DeskCatalogLines.build(
				self,
				module,
				frappe,
				modules,
				product_type="Pre-Assembled Linear",
				selections_json=json.dumps({**SERVER_RESULT["selections"], "item_code": "FORGED"}),
				template="VND-LN01",
				qty=5,
				fixture_type="A1",
			)
		self.assertTrue(result["success"], result)
		slug, selections, template = validate.call_args.args
		self.assertEqual((slug, template), (None, "VND-LN01"))
		self.assertEqual(selections, SERVER_RESULT["selections"])
		row = result["row_values"]
		self.assertEqual((row["item_code"], row["qty"]), ("ITM-V3", 5))
		self.assertEqual(row["description"], "Vendor Linear · LIN-LN01-4-30-40-BK")
		self.assertEqual(result["accessory_rows"], [])
		request = json.loads(row["ill_configurator_request"])
		self.assertEqual((request["family"], request["template"]), ("Pre-Assembled Linear", "VND-LN01"))
		self.assertEqual(result["item_code"], "LIN-LN01-4-30-40-BK")


class PickedItem(unittest.TestCase):
	"""A Pre-Assembled fixture's Item picked from its Item Group becomes the configured line."""

	def append(self, configured):
		writer = MagicMock(
			side_effect=lambda line, result: line.__setitem__("product_type", "Pre-Assembled Linear")
		)
		extras = {
			ROOT + ".api.portal": _module(
				ROOT + ".api.portal",
				is_extrusion_kit_group=lambda g: False,
				is_power_supply_group=lambda g: False,
			),
			ROOT + ".api.stock_fixture_configurator": _module(
				ROOT + ".api.stock_fixture_configurator",
				configuration_for_item=MagicMock(return_value=configured),
			),
			ROOT + ".portal.stock_fixture_configuration": _module(
				ROOT + ".portal.stock_fixture_configuration", write_line=writer
			),
		}
		with load_service(ROOT + ".portal.line_add", extras) as (module, frappe):
			frappe.db.get_value.return_value = None
			lines = []
			schedule = MagicMock()
			schedule.append.side_effect = lambda table, values: lines.append(Row(values)) or lines[-1]
			error = module.append_line(
				schedule,
				{
					"line_id": "A1",
					"manufacturer_type": "ACCESSORY",
					"accessory_product_type": "Pre-Assembled Fixtures",
					"accessory_item": "ITM-V3",
				},
				False,
			)
		return error, lines[-1], writer

	def test_a_variant_item_is_written_as_the_configured_fixture(self):
		error, line, writer = self.append(SERVER_RESULT)
		self.assertIsNone(error)
		writer.assert_called_once_with(line, SERVER_RESULT)
		self.assertEqual(line.product_type, "Pre-Assembled Linear")

	def test_any_other_item_stays_a_plain_accessory(self):
		error, line, writer = self.append(None)
		self.assertIsNone(error)
		writer.assert_not_called()
		self.assertEqual(line.accessory_item, "ITM-V3")
		self.assertEqual(line.configuration_status, "Configured")


class ItemGroupPatch(unittest.TestCase):
	def test_creates_the_group_beside_linear_fixtures_once(self):
		with load_service("illumenate_lighting.patches.create_pre_assembled_item_group") as (module, frappe):
			existing = {"Products", "Linear Fixtures", "All Item Groups"}
			frappe.db.exists.side_effect = lambda doctype, name: name in existing
			frappe.db.get_value.return_value = "Products"
			module.execute()
			created = frappe.get_doc.call_args.args[0]
			self.assertEqual(created["item_group_name"], "Pre-Assembled Fixtures")
			self.assertEqual(created["parent_item_group"], "Products")
			self.assertNotIn("linear fixture", created["item_group_name"].lower())
			frappe.get_doc.reset_mock()
			existing.add("Pre-Assembled Fixtures")
			module.execute()
			frappe.get_doc.assert_not_called()
