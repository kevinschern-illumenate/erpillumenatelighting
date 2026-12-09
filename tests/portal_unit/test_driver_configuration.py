"""Power supplies are configured from their ilL-Driver-Template and scheduled as the resolved Item."""

import json
import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

SERVER_RESULT = {
	"success": True,
	"template_code": "DRV-A",
	"template_name": "Slim Driver",
	"selections": {"wattage": "96", "voltage_output": "24V DC"},
	"part_number": "ILL-SLM-96-24",
	"variant": {
		"spec_name": "DRV-96-24",
		"variant_name": "row1",
		"item": "DRV-96-24",
		"variant_code": "",
		"item_name": "96W 24V driver",
	},
}


class Line(Record):
	def __setattr__(self, key, value):
		self[key] = value

	def set(self, key, value):
		self[key] = value


DRIVER_STEPS = [
	{"name": "wattage", "label": "Wattage"},
	{"name": "voltage_output", "label": "Output Voltage"},
	{"name": "input_protocol", "label": "Dimming Input"},
	{"name": "output_protocol", "label": "Output Protocol"},
]


def driver_module(extras=None):
	"""portal.driver_configuration with its portal boundaries stubbed."""
	return load_service(
		ROOT + ".portal.driver_configuration",
		{
			ROOT + ".portal.access": types.SimpleNamespace(require_catalog_access=MagicMock()),
			ROOT + ".portal.configuration": types.SimpleNamespace(
				RECEIPT="Receipt",
				object_value=MagicMock(),
				resolve_line=MagicMock(),
				schedule_context=MagicMock(),
			),
			ROOT + ".api.driver_controller_configurator": types.SimpleNamespace(DRIVER_STEPS=DRIVER_STEPS),
			**(extras or {}),
		},
	)


class DriverSave(unittest.TestCase):
	def deps(self, line, schedule, validate):
		return {
			ROOT + ".portal.access": types.SimpleNamespace(require_catalog_access=MagicMock()),
			ROOT + ".portal.configuration": types.SimpleNamespace(
				RECEIPT="Receipt",
				object_value=lambda v, label: json.loads(v) if isinstance(v, str) else (v or {}),
				resolve_line=lambda *a: line,
				schedule_context=MagicMock(return_value=schedule),
			),
			ROOT + ".portal.line_fields": types.SimpleNamespace(
				LINE_PRODUCT_FIELDS=(
					"configured_fixture",
					"kit_template",
					"driver_template",
					"accessory_item",
				)
			),
			ROOT + ".portal.rollout": types.SimpleNamespace(require_family=MagicMock()),
			ROOT + ".api.driver_controller_configurator": types.SimpleNamespace(
				DRIVER_STEPS=[{"name": "wattage"}, {"name": "voltage_output"}, {"name": "input_protocol"}],
				_validate_configuration=validate,
			),
			ROOT + ".api.portal": types.SimpleNamespace(orderable_item_problem=MagicMock(return_value=None)),
			ROOT + ".portal.product_finder.sessions": types.SimpleNamespace(decoded=json.loads),
			ROOT + ".portal.product_finder.verification": types.SimpleNamespace(),
		}

	def test_save_revalidates_on_the_template_and_writes_the_server_item(self):
		line = Line(line_key="L", qty=1, line_id="", configured_fixture="OLD", kit_template="KIT")
		schedule = Record(
			name="S", modified="old", status="DRAFT", is_locked=0, lines=[line], save=MagicMock()
		)
		validate = MagicMock(return_value=SERVER_RESULT)
		with load_service(ROOT + ".portal.driver_configuration", self.deps(line, schedule, validate)) as (
			service,
			frappe,
		):
			frappe.db.get_value.side_effect = lambda doctype, *a, **k: (
				"Power Supplies" if doctype == "Item" else None
			)
			args = dict(
				schedule_name="S",
				template="DRV-A",
				selections={"wattage": "96", "voltage_output": "24V DC", "item_code": "FORGED", "price": 0},
				idempotency_key="retry-key",
				expected_modified="old",
				line_key="L",
				metadata={"qty": 3, "line_id": "PS1", "location": "Closet"},
			)
			result = service.save(**args)
			self.assertTrue(result["success"])
			self.assertEqual(result["item_code"], "DRV-96-24")
			kind, slug, selections, template = validate.call_args.args
			self.assertEqual((kind, slug, template), ("Driver", None, "DRV-A"))
			self.assertEqual(json.loads(selections), {"wattage": "96", "voltage_output": "24V DC"})
			self.assertIsNone(line.configured_fixture)
			self.assertIsNone(line.kit_template)
			self.assertEqual(line.manufacturer_type, "ACCESSORY")
			self.assertEqual(line.configuration_status, "Configured")
			self.assertEqual(line.driver_template, "DRV-A")
			self.assertEqual(line.accessory_item, "DRV-96-24")
			self.assertEqual(line.accessory_item_name, "Slim Driver · ILL-SLM-96-24 · 96W 24V driver")
			self.assertEqual(line.accessory_product_type, "Power Supplies")
			stored = json.loads(line.variant_selections)
			self.assertEqual(stored["product_category"], "Driver")
			self.assertEqual(stored["variant_name"], "row1")
			self.assertEqual(stored["selections"], SERVER_RESULT["selections"])
			self.assertEqual((line.qty, line.line_id, line.location), (3, "PS1", "Closet"))
			schedule.save.assert_called_once()

			receipt = frappe.get_doc.call_args.args[0]
			frappe.db.get_value.side_effect = None
			frappe.db.get_value.return_value = Record(
				request_hash=receipt["request_hash"], response_json=receipt["response_json"]
			)
			self.assertTrue(service.save(**args)["already_existed"])
			validate.assert_called_once()
			with self.assertRaisesRegex(ValueError, "different content"):
				service.save(**{**args, "template": "DRV-B"})

	def test_save_refuses_changed_schedules_invalid_configurations_and_missing_fixture_types(self):
		line = Line(line_key="L", qty=1, line_id="")
		schedule = Record(
			name="S", modified="old", status="DRAFT", is_locked=0, lines=[line], save=MagicMock()
		)
		validate = MagicMock(
			return_value={"success": False, "error": "No driver matches that combination of options"}
		)
		with load_service(ROOT + ".portal.driver_configuration", self.deps(line, schedule, validate)) as (
			service,
			frappe,
		):
			frappe.db.get_value.return_value = None
			args = dict(
				schedule_name="S",
				template="DRV-A",
				selections={"wattage": "96"},
				idempotency_key="retry-key",
				expected_modified="old",
				line_key="L",
				metadata={"line_id": "PS1"},
			)
			with self.assertRaisesRegex(ValueError, "No driver matches"):
				service.save(**args)
			validate.return_value = SERVER_RESULT
			with self.assertRaisesRegex(ValueError, "fixture type"):
				service.save(**{**args, "metadata": {}})
			with self.assertRaisesRegex(ValueError, "changed"):
				service.save(**{**args, "expected_modified": "newer"})
			schedule.save.assert_not_called()


class DriverLineHelpers(unittest.TestCase):
	def test_selection_labels_and_line_description(self):
		with driver_module() as (helpers, _frappe):
			self.assertEqual(
				helpers.selection_labels({"wattage": 96.0, "voltage_output": "24V DC", "input_protocol": ""}),
				{"Wattage": "96 W", "Output Voltage": "24V DC"},
			)
			self.assertEqual(helpers.line_description("Slim Driver", "P-1", "P-1"), "Slim Driver · P-1")

	def test_only_configured_driver_lines_carry_a_configuration(self):
		with driver_module() as (helpers, _frappe):
			self.check_configuration(helpers.driver_configuration)

	def check_configuration(self, driver_configuration):
		stored = json.dumps({"product_category": "Driver", "part_number": "P"})
		self.assertEqual(
			driver_configuration(Record(driver_template="T", accessory_item="I", variant_selections=stored))[
				"part_number"
			],
			"P",
		)
		self.assertIsNone(driver_configuration(Record(driver_template="T", variant_selections=stored)))
		self.assertIsNone(driver_configuration(Record(accessory_item="I", variant_selections=stored)))
		self.assertIsNone(
			driver_configuration(Record(driver_template="T", accessory_item="I", variant_selections="{bad"))
		)

	def test_driver_lines_reopen_in_the_power_supply_configurator(self):
		with (
			driver_module() as (helpers, _),
			load_service(
				ROOT + ".portal.configuration_reopen",
				{
					ROOT + ".portal.configuration": types.SimpleNamespace(
						FAMILIES={}, resolve_line=MagicMock(), schedule_context=MagicMock()
					),
					ROOT + ".portal.driver_configuration": helpers,
				},
			) as (service, _frappe),
		):
			configured = Record(
				driver_template="DRV-A",
				accessory_item="I",
				variant_selections=json.dumps(
					{"product_category": "Driver", "selections": {"wattage": "96"}}
				),
			)
			self.assertEqual(
				service.for_line(configured),
				{"family": "Driver", "template": "DRV-A", "selections": {"wattage": "96"}},
			)
			self.assertEqual(
				service.for_line(Record(driver_template="DRV-A")),
				{"family": "Driver", "template": "DRV-A", "selections": {}},
			)


class DriverTemplates(unittest.TestCase):
	def test_inactive_templates_cannot_be_configured_by_name(self):
		deps = {
			ROOT + ".doctype.ill_controller_template.ill_controller_template": types.SimpleNamespace(
				CONTROLLER_VARIANT_AXES={}
			),
			ROOT + ".doctype.ill_driver_template.ill_driver_template": types.SimpleNamespace(
				DRIVER_VARIANT_AXES={}, _normalise_axis_value=str
			),
		}
		with load_service(ROOT + ".api.driver_controller_configurator", deps) as (service, frappe):
			frappe.db.get_value.return_value = 0
			result = service.get_driver_configurator_init(template="DRV-OLD")
			self.assertEqual(result["success"], False)
			frappe.get_doc.assert_not_called()
			self.assertFalse(
				service.validate_driver_configuration(selections="{}", template="DRV-OLD")["success"]
			)


class DriverValidation(unittest.TestCase):
	def test_power_supply_resolves_to_its_spec_id_and_the_spec_item(self):
		deps = {
			ROOT + ".doctype.ill_controller_template.ill_controller_template": types.SimpleNamespace(
				CONTROLLER_VARIANT_AXES={}
			),
			ROOT + ".doctype.ill_driver_template.ill_driver_template": types.SimpleNamespace(
				DRIVER_VARIANT_AXES={}, _normalise_axis_value=str
			),
		}
		with load_service(ROOT + ".api.driver_controller_configurator", deps) as (service, frappe):
			template = Record(name="DRV-A", template_name="Slim Driver")
			variant = Record(name="row1", driver_spec="DRV-96-24", item=None, variant_code="")
			service._resolve_template = MagicMock(return_value=(template, None))
			service._active_steps = MagicMock(return_value=[{"name": "wattage", "label": "Wattage"}])
			service._matching_variants = MagicMock(return_value=[variant])
			service._calculate_pricing = MagicMock(return_value={})
			service._build_part_number = MagicMock(return_value="ILL-SLM-96")
			service._spec_summary = MagicMock(return_value=[])
			service._stock = MagicMock(return_value=None)
			frappe.db.get_value.side_effect = lambda doctype, name, field, *a, **k: {
				("ilL-Spec-Driver", "item"): "DRV-96-24",
				("Item", "item_name"): "96W driver",
			}.get((doctype, field))
			result = service._validate_configuration("Driver", None, '{"wattage": "96"}', "DRV-A")
			self.assertEqual(result["part_number"], "DRV-96-24")
			self.assertEqual(result["variant"]["item"], "DRV-96-24", "a blank fetched Item falls back to the spec's")
			self.assertEqual(result["variant"]["item_name"], "96W driver")
			service._stock.assert_called_once_with("DRV-96-24")
			service._build_part_number.assert_not_called()


class DriverPackets(unittest.TestCase):
	def test_configured_power_supply_gets_its_filled_submittal_and_falls_back_to_literature(self):
		stored = json.dumps(
			{"product_category": "Driver", "part_number": "ILL-SLM-96-24", "variant_name": "row1"}
		)
		line = Record(
			name="ROW",
			line_id="PS1",
			driver_template="DRV-A",
			accessory_item="DRV-96-24",
			manufacturer_type="ACCESSORY",
			variant_selections=stored,
		)
		renderer = MagicMock(
			return_value={"success": True, "file_url": "/private/files/drv.pdf", "provenance": {}}
		)
		pdf = types.SimpleNamespace(generate_filled_driver_line_submittal=renderer)
		with (
			driver_module() as (helpers, _),
			load_service(
				ROOT + ".portal.packets",
				{ROOT + ".portal.driver_configuration": helpers, ROOT + ".api.spec_submittal": pdf},
			) as (service, _frappe),
		):
			pdf._driver_document_source = lambda row: (
				{**helpers.driver_configuration(row), "template": row.driver_template}
				if helpers.driver_configuration(row) else None
			)
			_frappe.db.get_value.return_value = None
			entry, warnings = {}, []
			self.assertTrue(service._driver_submittal(line, entry, warnings))
			renderer.assert_called_once_with("DRV-A", warnings=[], schedule_line="ROW")
			self.assertEqual(entry["source_kind"], "filled_submittal")
			self.assertEqual(entry["build"], {"doctype": "ilL-Driver-Template", "name": "DRV-A"})
			self.assertEqual(service._part_number(line), "ILL-SLM-96-24")

			renderer.return_value = {"success": False, "message": "No field mappings"}
			entry, warnings = {}, []
			self.assertFalse(service._driver_submittal(line, entry, warnings))
			self.assertEqual(entry["build"], {"doctype": "ilL-Driver-Template", "name": "DRV-A"})
			self.assertEqual(entry["warnings"], [warnings[-1]])
			self.assertIn("No field mappings", warnings[-1])
			self.assertFalse(service._driver_submittal(Record(line, driver_template=None), {}, []))


if __name__ == "__main__":
	unittest.main()


class DriverForm(unittest.TestCase):
	"""Form is its own variant axis: two forms at one wattage are two variants (owner, 2026-12-08)."""

	def template_module(self):
		document = types.ModuleType("frappe.model.document")
		document.Document = object
		return load_service(
			ROOT + ".doctype.ill_driver_template.ill_driver_template",
			{
				"frappe.model.document": document,
				ROOT + ".template_link": types.SimpleNamespace(),
				ROOT + ".template_listing": types.SimpleNamespace(),
				ROOT + ".web_listing": types.SimpleNamespace(apply_product_status=MagicMock()),
			},
		)

	def test_two_forms_at_one_wattage_are_distinct_variants(self):
		with self.template_module() as (module, _frappe):
			def variant(idx, form):
				return Record(
					idx=idx, is_active=1, wattage="60", voltage_output="24V", input_protocol="UNIV",
					output_protocol=None, form=form,
				)
			doc = module.ilLDriverTemplate()
			doc.variants = [variant(1, "JBOX"), variant(2, "IP66")]
			doc._validate_unique_variant_axes()
			doc.variants = [variant(1, "JBOX"), variant(2, "JBOX")]
			with self.assertRaisesRegex(ValueError, "duplicate variant"):
				doc._validate_unique_variant_axes()

	def test_driver_steps_follow_allowed_option_order(self):
		from template_calculation_cases import Doc, load, option, rows, site

		with site():
			calculations = load(ROOT + ".template_calculations")
			template = Doc(
				"ilL-Driver-Template",
				"DRV-TPL",
				template_name="Driver",
				webflow_product="",
				allowed_options=rows(
					option("Input Protocol", attribute_link="UNIV", option_code="UNIV"),
					option("Voltage Output", attribute_link="24V", option_code="24V"),
					option("Wattage", option_value="30", option_code="30W"),
					option("Wattage", option_value="60", option_code="60W"),
					option("Form", attribute_link="JBOX", option_code="JBOX"),
					option("Form", attribute_link="IP66", option_code="IP66"),
				),
				part_no_configurator=[],
			)
			calculator = calculations.TemplateCalculator.for_template(template)
			calculator._template_doc = lambda doctype, name: template
			calculator.driver_template = "DRV-TPL"
			calculator.populate_driver_configurator_options()
			steps = [
				(row.option_step, row.option_label, [v["code"] for v in json.loads(row.allowed_values_json)])
				for row in calculator.configurator_options
			]
		self.assertEqual(
			steps,
			[
				(1, "Input Protocol", ["UNIV"]),
				(2, "Voltage Output", ["24V"]),
				(3, "Wattage", ["30W", "60W"]),
				(4, "Form", ["JBOX", "IP66"]),
			],
		)

	def test_portal_driver_selection_resolves_by_form(self):
		deps = {
			ROOT + ".doctype.ill_controller_template.ill_controller_template": types.SimpleNamespace(
				CONTROLLER_VARIANT_AXES={}
			),
			ROOT + ".doctype.ill_driver_template.ill_driver_template": types.SimpleNamespace(
				DRIVER_VARIANT_AXES={"Form": "form"}, _normalise_axis_value=lambda v: v or ""
			),
		}
		with load_service(ROOT + ".api.driver_controller_configurator", deps) as (service, frappe):
			template = Record(
				variants=[
					Record(name="a", item=None, is_active=1, form="JBOX"),
					Record(name="b", item=None, is_active=1, form="IP66"),
				]
			)
			frappe.db.get_all.return_value = []
			matches = service._matching_variants(
				template, [{"name": "form", "option_type": "Form"}], {"Form": "form"}, {"form": "IP66"}, partial=False
			)
		self.assertEqual([m.name for m in matches], ["b"])


def _axis(value):
	"""ill_driver_template._normalise_axis_value: numbers compare numerically, blanks as ""."""
	if value in (None, ""):
		return ""
	try:
		return f"{float(str(value).strip()):g}"
	except ValueError:
		return str(value).strip()


DRIVER_AXES = {
	"Wattage": "wattage",
	"Voltage Output": "voltage_output",
	"Input Protocol": "input_protocol",
	"Output Protocol": "output_protocol",
	"Form": "form",
}


def _option(option_type, value, is_default=0):
	scalar = option_type == "Wattage"
	return Record(
		option_type=option_type,
		attribute_link=None if scalar else value,
		option_value=value if scalar else None,
		option_label=None,
		option_code="",
		is_default=is_default,
		is_active=1,
		msrp_adder=0,
	)


def _universal_template(shared_spec=True):
	"""PS-UNIV as it stood live on 2026-12-09: three dimming-input rows per wattage, while the
	template's Input Protocol option no longer names any value those rows carry."""
	variants = []
	for watts in ("30", "60"):
		for protocol in ("0-10V", "TRIAC", "ELV"):
			spec = f"PS-UNIV-24V-{watts}W-IP66" + ("" if shared_spec else f"-{protocol}")
			variants.append(
				Record(
					name=f"{watts}-{protocol}",
					driver_spec=spec,
					item=None,
					is_active=1,
					is_default=0,
					variant_code="",
					msrp=50,
					wattage=float(watts),
					voltage_output="24VDC",
					input_protocol=protocol,
					output_protocol=None,
					form="IP66 Wet Rated",
				)
			)
	return Record(
		name="PS-UNIV",
		template_name="Power Supply - Universal Dimming",
		sku_series_code="PS-UNIV",
		base_price_msrp=0,
		allowed_options=[
			_option("Wattage", "30"),
			_option("Wattage", "60"),
			_option("Voltage Output", "24VDC"),
			_option("Input Protocol", "Universal"),
			_option("Form", "IP66 Wet Rated"),
		],
		variants=variants,
	)


class DriverStepsAgree(unittest.TestCase):
	"""The picker, cascading and validation require the same steps (PS-UNIV, 2026-12-09)."""

	def run_service(self, template, call):
		deps = {
			ROOT + ".doctype.ill_controller_template.ill_controller_template": types.SimpleNamespace(
				CONTROLLER_VARIANT_AXES={}
			),
			ROOT + ".doctype.ill_driver_template.ill_driver_template": types.SimpleNamespace(
				DRIVER_VARIANT_AXES=DRIVER_AXES, _normalise_axis_value=_axis
			),
		}
		with load_service(ROOT + ".api.driver_controller_configurator", deps) as (service, frappe):
			frappe.db.get_all.return_value = []
			frappe.db.get_value.side_effect = lambda doctype, name, field, *a, **k: (
				name if (doctype, field) == ("ilL-Spec-Driver", "item") else None
			)
			service._resolve_template = MagicMock(return_value=(template, None))
			service.template_image = MagicMock(return_value=None)
			service._calculate_pricing = MagicMock(return_value={})
			service._spec_summary = MagicMock(return_value=[])
			service._stock = MagicMock(return_value=None)
			return call(service)

	def test_a_step_no_variant_offers_is_neither_shown_nor_required(self):
		template = _universal_template()
		init = self.run_service(template, lambda s: s._get_configurator_init("Driver", None, "PS-UNIV"))
		active = self.run_service(template, lambda s: s._active_steps(s._KINDS["Driver"], template))
		shown = [step["name"] for step in init["steps"]]
		self.assertEqual(shown, ["wattage", "voltage_output", "form"])
		self.assertEqual([step["name"] for step in active], shown)

	def test_cascading_does_not_return_options_for_a_hidden_step(self):
		template = _universal_template()
		result = self.run_service(
			template,
			lambda s: s._get_cascading_options("Driver", None, "wattage", '{"wattage": "30"}', "PS-UNIV"),
		)
		self.assertTrue(result["success"])
		self.assertEqual(sorted(result["updated_options"]), ["form", "voltage_output"])
		self.assertEqual(result["matching_variant_count"], 3)

	def test_every_shown_step_answered_resolves_rows_that_are_one_orderable_supply(self):
		template = _universal_template()
		selections = '{"wattage": "60", "voltage_output": "24VDC", "form": "IP66 Wet Rated"}'
		result = self.run_service(
			template, lambda s: s._validate_configuration("Driver", None, selections, "PS-UNIV")
		)
		self.assertTrue(result["success"], result.get("error"))
		self.assertEqual(result["part_number"], "PS-UNIV-24V-60W-IP66")
		self.assertEqual(result["variant"]["item"], "PS-UNIV-24V-60W-IP66")
		self.assertEqual(result["variant"]["variant_name"], "60-0-10V", "no default row: the first row")

	def test_rows_that_order_differently_are_still_reported_as_ambiguous(self):
		template = _universal_template(shared_spec=False)
		selections = '{"wattage": "60", "voltage_output": "24VDC", "form": "IP66 Wet Rated"}'
		result = self.run_service(
			template, lambda s: s._validate_configuration("Driver", None, selections, "PS-UNIV")
		)
		self.assertFalse(result["success"])
		self.assertIn("more than one variant", result["error"])

	def test_the_default_row_wins_among_identical_rows(self):
		template = _universal_template()
		template.variants[4]["is_default"] = 1  # 60-TRIAC
		selections = '{"wattage": "60", "voltage_output": "24VDC", "form": "IP66 Wet Rated"}'
		result = self.run_service(
			template, lambda s: s._validate_configuration("Driver", None, selections, "PS-UNIV")
		)
		self.assertEqual(result["variant"]["variant_name"], "60-TRIAC")

	def test_a_template_whose_options_match_its_variants_still_asks_every_step(self):
		template = _universal_template()
		template.allowed_options[3] = _option("Input Protocol", "TRIAC")
		init = self.run_service(template, lambda s: s._get_configurator_init("Driver", None, "PS-UNIV"))
		self.assertEqual(
			[step["name"] for step in init["steps"]], ["wattage", "voltage_output", "input_protocol", "form"]
		)
		result = self.run_service(
			template,
			lambda s: s._validate_configuration(
				"Driver", None, '{"wattage": "30", "voltage_output": "24VDC", "form": "IP66 Wet Rated"}', "PS-UNIV"
			),
		)
		self.assertFalse(result["success"])
		self.assertEqual(result["missing_steps"], ["Dimming Input"])


class DriverPricing(unittest.TestCase):
	"""A variant's MSRP is its full price: base + the wattage adder, the Item's Standard Selling rate."""

	def pricing(self, variant_msrp):
		deps = {
			ROOT + ".doctype.ill_controller_template.ill_controller_template": types.SimpleNamespace(
				CONTROLLER_VARIANT_AXES={}
			),
			ROOT + ".doctype.ill_driver_template.ill_driver_template": types.SimpleNamespace(
				DRIVER_VARIANT_AXES=DRIVER_AXES, _normalise_axis_value=_axis
			),
		}
		template = Record(
			base_price_msrp=115.0,
			allowed_options=[
				Record(_option("Wattage", "30"), msrp_adder=0.0),
				Record(_option("Wattage", "100"), msrp_adder=105.0),
			],
		)
		with load_service(ROOT + ".api.driver_controller_configurator", deps) as (service, frappe):
			frappe.defaults = types.SimpleNamespace(get_global_default=lambda key: "USD")
			steps = [{"name": "wattage", "option_type": "Wattage"}]
			return service._calculate_pricing(template, steps, {"wattage": "100"}, Record(msrp=variant_msrp))

	def test_a_variant_msrp_is_not_added_to_again(self):
		pricing = self.pricing(220.0)
		self.assertEqual(pricing["total_msrp"], 220.0, "PS-UNIV 100W showed 220 + 105 = 325")
		self.assertEqual(pricing["option_adders"], 0.0)

	def test_without_a_variant_msrp_the_base_takes_the_adders(self):
		pricing = self.pricing(0)
		self.assertEqual(
			(pricing["base_price"], pricing["option_adders"], pricing["total_msrp"]), (115.0, 105.0, 220.0)
		)
