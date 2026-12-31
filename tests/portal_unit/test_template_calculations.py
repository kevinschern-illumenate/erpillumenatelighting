"""Template calculations live in the template (owner, 2026-11-05; plan 4.17, 4.18 C4-C9).

A template's specification rows and configurator steps are calculated from the template alone
(``template_calculations``): no ilL-Webflow-Product is created or read. The results are the
same as when the calculations ran on a temporary Webflow Product: the expected rows in
fixtures/template_calculations_parity.json were captured from that code (commit d88125d) over
the scenarios in template_calculation_cases.py.
"""

import json
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from template_calculation_cases import (
	FIXTURE,
	HAND_SET_TAPE_STEPS,
	OPTION,
	POPULATE,
	PRODUCT,
	PRODUCT_CASES,
	ROOT,
	Doc,
	_dict,
	load,
	new_product,
	option,
	product_rows,
	product_site_data,
	rows,
	controller_template,
	option,
	scenarios,
	site,
	neon_template,
	tape_template,
)
from test_services import load_service
from test_webflow_sync import _dependencies

CALCULATIONS = ROOT + ".template_calculations"
LISTING = ROOT + ".template_listing"
PRODUCT_MODULE = ROOT + ".doctype.ill_webflow_product.ill_webflow_product"


def plain(value):
	return json.loads(json.dumps(value, default=str))


def outcome(function):
	try:
		return plain(function())
	except Exception as error:
		return {"error": f"{type(error).__name__}: {error}"}


def product_lookups(calls):
	"""The lookups that touched a Webflow Product (or its configurator rows)."""
	return [
		call
		for call in calls
		if call[0] == "new_doc"
		or call[1] == PRODUCT
		or (call[1] == OPTION and isinstance(call[2], dict) and call[2].get("parenttype") == PRODUCT)
	]


def without_idx(table):
	return [{key: value for key, value in row.items() if key != "idx"} for row in table]


class TemplateCalculations(unittest.TestCase):
	expected = json.loads(FIXTURE.read_text())

	def test_every_template_type_calculates_what_the_temporary_product_did(self):
		for name, template in scenarios().items():
			with self.subTest(scenario=name), site():
				listing = load(LISTING)
				result = outcome(
					lambda: dict(
						zip(("specifications", "configurator"), listing.compute(template), strict=True)
					)
				)
				self.assertEqual(result, self.expected["compute"][name])

	def test_no_webflow_product_is_created_imported_or_read(self):
		for name, template in scenarios().items():
			with self.subTest(scenario=name), site() as frappe:
				sys.modules.pop(PRODUCT_MODULE, None)
				listing = load(LISTING)
				outcome(lambda: listing.compute(template))
				self.assertEqual(product_lookups(frappe.calls), [])
				self.assertNotIn(PRODUCT_MODULE, sys.modules)
				self.assertFalse(any(call[0] == "new_doc" for call in frappe.calls))

	def test_the_template_supplies_what_the_product_used_to(self):
		with site() as frappe:
			calculations = load(CALCULATIONS)
			template = tape_template(
				webflow_product="tape-product",
				part_no_configurator=[],
				specifications=rows(
					{"spec_label": "Hand Row", "spec_value": "kept", "is_calculated": 0},
					{"spec_label": "Old", "spec_value": "calculated", "is_calculated": 1},
				),
			)
			calculator = calculations.TemplateCalculator.for_template(template)
			self.assertEqual(calculator.name, "tape-product")
			self.assertEqual(calculator.product_name, "Tape HD Display")
			self.assertEqual(calculator.product_type, "LED Tape")
			self.assertEqual(calculator.tape_neon_template, "TAPE-TPL")
			self.assertIsNone(calculator.fixture_template)
			self.assertIs(calculator.flags.template_doc, template)
			self.assertEqual([row.spec_label for row in calculator.webflow_specifications], ["Hand Row"])
			# A template with no steps yet keeps no "Is Required" choices: the product's are
			# not read any more (plan 4.18 C8).
			self.assertEqual(calculator._get_existing_is_required(), {})
			outcome(lambda: load(LISTING).compute(template))
			self.assertEqual(product_lookups(frappe.calls), [])
			kit = calculations.TemplateCalculator.for_template(Doc("ilL-Extrusion-Kit-Template", "K"))
			self.assertEqual(
				(kit.name, kit.product_name, kit.product_type), ("template:K", "K", "Extrusion Kit")
			)

	def test_led_tape_mounting_and_finish_rows_are_its_pcb_options(self):
		# Owner, 2026-12-02: LED and COB Tape take PCB Mounting and PCB Finish.
		template = tape_template(
			allowed_options=rows(
				option("PCB Mounting", pcb_mounting="3M Adhesive Backing"),
				option("PCB Finish", pcb_finish="White"),
				option("Mounting Method", mounting_method="Surface"),
			)
		)
		with site():
			specifications, _steps = outcome(lambda: load(LISTING).compute(template))
		found = {row["spec_label"]: row["spec_value"] for row in specifications}
		self.assertEqual(found.get("Mounting Options"), "3M Adhesive Backing")
		self.assertEqual(found.get("Finish Options"), "White PCB")

	def test_mounting_left_out_of_the_part_number_builder_still_shows_in_specifications(self):
		# Owner, 2026-12-21: the row's checkbox drops the choice, or the step when all are ticked.
		def mountings(*excluded):
			return rows(
				option("CCT", cct="3000K"),
				*(
					option("Mounting Method", mounting_method=name, exclude_from_part_number=name in excluded)
					for name in ("Surface", "Channel")
				),
			)

		for auto in (1, 0):
			for excluded, choices in (
				((), ["Surface", "Channel"]),
				(("Channel",), ["Surface"]),
				(("Surface", "Channel"), None),
			):
				with self.subTest(auto=auto, excluded=excluded), site():
					calculations = load(CALCULATIONS)
					template = neon_template(
						allowed_options=mountings(*excluded), auto_populate_configurator=auto
					)
					specifications, steps = outcome(lambda: load(LISTING).compute(template))
					found = {row["spec_label"]: row["spec_value"] for row in specifications}
					self.assertEqual(found.get("Mounting Options"), "Channel, Surface")
					if not auto:
						template.set("part_no_configurator", [dict(step) for step in HAND_SET_TAPE_STEPS])
						# A Mounting step from before the boxes were ticked.
						template.append(
							"part_no_configurator",
							{
								"option_type": "Mounting Method",
								"option_label": "Mounting",
								"option_step": 50,
								"allowed_values_json": "[]",
							},
						)
						calculations.refresh_hand_set_tape_neon(template)
						steps = plain(template["part_no_configurator"])
					step = next((row for row in steps if row["option_type"] == "Mounting Method"), None)
					found = step and [value["value"] for value in json.loads(step["allowed_values_json"])]
					self.assertEqual(found, choices)

	def test_feed_lengths_start_with_blank_endcap(self):
		# Owner, 2026-12-07: "None (Endcap)" (no code) is always the first feed length, once.
		with site():
			calculations = load(CALCULATIONS)
			blank = {"value": "None (Endcap)", "label": "None (Endcap)", "code": ""}
			two = {"value": "2ft", "label": "2ft", "code": "2"}
			self.assertEqual(calculations.with_blank_endcap([dict(blank), two]), [blank, two])
			self.assertEqual(calculations.with_blank_endcap([]), [])
			template = tape_template()
			template.set("feed_lengths", [{"step": 9, "code": "5", "label": "5ft"}])
			_specifications, steps = outcome(lambda: load(LISTING).compute(template))
		lengths = [
			json.loads(step["allowed_values_json"])
			for step in steps
			if step["option_label"].endswith("Feed Length")
		]
		self.assertTrue(lengths)
		for values in lengths:
			self.assertEqual(values[0], blank)

	def test_fixture_feed_steps_follow_the_templates_feed_directions(self):
		# Owner, 2026-12-07: a fixture's Start/End Feed Direction steps are its own Feed Direction
		# rows by Feed Position, with no added Endcap; without rows there are no feed steps.
		def feed_steps(template):
			with site():
				_specifications, steps = outcome(lambda: load(LISTING).compute(template))
			return {
				step["option_label"]: [value["code"] for value in json.loads(step["allowed_values_json"])]
				for step in steps
				if step["option_type"] == "Feed Direction"
			}

		found = feed_steps(scenarios()["fixture"])
		self.assertEqual(found["Start Feed Direction"], ["E", "B"])
		self.assertEqual(found["End Feed Direction"], ["E"])
		self.assertEqual(found["End Feed Length"][0], "")
		self.assertEqual(feed_steps(scenarios()["fixture_without_options"]), {})

	def test_products_saved_on_their_own_fill_their_tables_as_before(self):
		for name, (product_name, product_type, field, template_name) in PRODUCT_CASES.items():
			with self.subTest(product=name), site(product_site_data()) as frappe:
				module = load(PRODUCT_MODULE)
				product = new_product(module.ilLWebflowProduct)
				product.name = product_name
				product.product_name = product_name.title()
				product.product_type = product_type
				product.set(field, template_name)
				product.is_configurable = 1
				product._is_new = False
				product.set(
					"webflow_specifications",
					[
						{"spec_label": "Hand Row", "spec_value": "kept", "display_order": 7},
						{"spec_label": "Dimensions", "spec_value": "old", "display_order": 1},
					],
				)
				product.set(
					"documents",
					[{"document_type": "Other", "document_file": "/files/x.pdf", "document_title": "X"}],
				)
				if field == "tape_neon_template":
					product.set("configurator_options", [dict(step) for step in HAND_SET_TAPE_STEPS])

				def sync(product=product):
					product.sync_custom_template_data()
					return product_rows(product)

				def populate(product=product, field=field):
					getattr(product, POPULATE[field])()
					return product_rows(product)

				result = {
					"after_sync": outcome(sync),
					"after_populate": outcome(populate),
					"errors": len(frappe.errors),
				}
				self.assertEqual(result, self.expected["product"][name])


class HandSetTapeNeon(unittest.TestCase):
	"""The hand-set Tape/Neon refresh moved from the product's save to the template's own."""

	expected = json.loads(FIXTURE.read_text())["product"]

	def test_hand_set_steps_take_the_templates_allowed_options_as_the_product_did(self):
		for case, template in (
			("tape", tape_template(auto_populate_configurator=0)),
			("neon", scenarios()["neon"]),
		):
			with self.subTest(case=case), site() as frappe:
				calculations = load(CALCULATIONS)
				template["auto_populate_configurator"] = 0
				template.set("part_no_configurator", [dict(step) for step in HAND_SET_TAPE_STEPS])
				# The values as the product made them; LED Neon's fixed step order is below.
				calculations._refresh_hand_set_values(template)
				self.assertEqual(
					without_idx(plain(template["part_no_configurator"])),
					without_idx(self.expected[case]["after_sync"]["configurator_options"]),
				)
				self.assertEqual(product_lookups(frappe.calls), [])

	def test_led_neon_steps_follow_the_allowed_options(self):
		# Owner, 2026-11-19: Series is 0; the steps follow the Allowed Options order, each type
		# once (the neon case lists Environment Rating, CCT, Output Level, Power Feed Type,
		# Mounting Method, Finish, Feed Direction, IP Rating). Power Feed Type has no step;
		# Length comes before the four feed steps; other steps after. Feed lengths follow.
		with site():
			calculations = load(CALCULATIONS)
			template = scenarios()["neon"]
			template["auto_populate_configurator"] = 0
			template.set("part_no_configurator", [dict(step) for step in HAND_SET_TAPE_STEPS])
			template.set("feed_lengths", [{"step": 6, "code": "2", "label": "2ft"}])
			self.assertTrue(calculations.refresh_hand_set_tape_neon(template))
			steps = [
				(row["option_step"], row["option_label"]) for row in plain(template["part_no_configurator"])
			]
			self.assertEqual(
				steps,
				[
					(1, "Environment"),
					(2, "CCT"),
					(3, "Output Level"),
					(4, "Mounting Method"),
					(5, "Finish"),
					(6, "Length"),
					(7, "Start Feed Direction"),
					(8, "Start Feed Length"),
					(9, "End Feed Direction"),
					(10, "End Feed Length"),
					(11, "IP Rating"),
					(12, "Keep"),
				],
			)
			# Start Feed Length moved from 6 to 8; its feed lengths follow.
			self.assertEqual(plain(template["feed_lengths"])[0]["step"], 8)

	def test_led_sheet_steps_follow_the_allowed_options_with_coverage_last(self):
		with site():
			calculations = load(LISTING)
			template = scenarios()["led_sheet"]
			template["allowed_options"] = rows(
				option("Environment Rating", attribute_link="Wet", option_code="67"),
				option("Finish", attribute_link="Black", is_active=0),
				option("CCT", attribute_link="3000K", option_code="30K"),
				option("Output Level", attribute_link="TAPE-600"),
				option("Mounting", attribute_link="Adhesive"),
			)
			_specifications, steps = calculations.compute(template)
			self.assertEqual(
				[(row["option_step"], row["option_label"], row["depends_on_step"]) for row in plain(steps)],
				[(1, "Environment", 0), (2, "CCT", 0), (3, "Output", 2), (4, "Mounting", 0), (5, "Coverage", 0)],
			)

	def test_led_sheet_area_follows_dimensions_in_the_specifications_table(self):
		sheet = _dict(sheet_area_sqft=2.0, total_sheet_watts=10, total_sheet_lumens=1000)
		template = scenarios()["led_sheet"]
		template["allowed_specs"] = rows({"spec": "SHEET-A", "is_active": 1})
		with load_service(ROOT + ".api.webflow_export_v2", _dependencies()) as (export, frappe):
			frappe.db.exists = lambda *args: True
			frappe.get_doc = lambda *args: sheet
			with patch.object(export, "_load_template", lambda *args: template):
				linked = export._enrich_led_sheet_template_specs({"led_sheet_template": "S"}, set())
		with site():
			calculations = load(CALCULATIONS)
			with patch.object(calculations, "linked_spec_rows", lambda *args: linked):
				specifications, _steps = calculations.calculate(template)
		labels = [row["spec_label"] for row in specifications]
		start = labels.index("Dimensions")
		self.assertEqual(labels[start : start + 3], ["Dimensions", "Sheet Area", "Cut Interval"])
		# The other rows from the sheet specs stay at the end of the table.
		self.assertEqual(labels[-2:], ["Sheet Wattage", "Sheet Lumens"])

	def test_led_tape_pcb_steps_take_the_mounting_and_finish_steps(self):
		# Owner, 2026-11-19: on LED Tape, PCB Mounting replaces Mounting Method and PCB Finish
		# replaces Finish; the separate step-99 PCB rows go.
		with site():
			calculations = load(CALCULATIONS)
			template = Doc(
				"ilL-Tape-Neon-Template",
				"T",
				allowed_options=rows(
					{"option_type": "PCB Mounting", "is_active": 1},
					{"option_type": "PCB Finish", "is_active": 1},
				),
				part_no_configurator=rows(
					{"option_step": 3, "option_type": "Output Level", "option_label": "Output"},
					{"option_step": 4, "option_type": "Mounting Method", "option_label": "Mounting"},
					{"option_step": 5, "option_type": "Finish", "option_label": "Finish"},
					{"option_step": 99, "option_type": "PCB Mounting", "option_label": "PCB Mounting"},
					{"option_step": 99, "option_type": "PCB Finish", "option_label": "PCB Finish"},
				),
			)
			calculations.tape_pcb_steps(template)
			self.assertEqual(
				[
					(r["option_step"], r["option_type"], r["option_label"])
					for r in plain(template["part_no_configurator"])
				],
				[
					(3, "Output Level", "Output"),
					(4, "PCB Mounting", "Mounting"),
					(5, "PCB Finish", "Finish"),
				],
			)
			# Without PCB options nothing changes.
			template["allowed_options"] = rows()
			template.set(
				"part_no_configurator",
				[{"option_step": 4, "option_type": "Mounting Method", "option_label": "Mounting"}],
			)
			calculations.tape_pcb_steps(template)
			self.assertEqual(plain(template["part_no_configurator"])[0]["option_type"], "Mounting Method")

	def test_neon_step_types_count_each_type_once(self):
		with site():
			calculations = load(CALCULATIONS)
			template = Doc(
				"ilL-Tape-Neon-Template",
				"N",
				allowed_options=rows(
					{"option_type": "IP Rating", "is_active": 1},
					{"option_type": "CCT", "is_active": 1},
					{"option_type": "CCT", "is_active": 1},
					{"option_type": "Finish", "is_active": 0},
					{"option_type": "Output Level", "is_active": 1},
				),
			)
			self.assertEqual(
				calculations.neon_step_types(template),
				[("type", "IP Rating"), ("type", "CCT"), ("type", "Output Level"), ("type", "Length")],
			)

	def refresh(self, template):
		images = types.ModuleType(ROOT + ".template_images")
		images.refresh = lambda template: None
		supplies = types.ModuleType(ROOT + ".template_power_supplies")
		supplies.refresh = lambda template: None
		modules = {images.__name__: images, supplies.__name__: supplies}
		with site(modules=modules) as frappe:
			listing = load(LISTING)
			listing.refresh_template(template)
			return frappe

	def test_a_hand_set_tape_template_is_refreshed_on_its_own_save_before_renumbering(self):
		template = tape_template(
			auto_populate_configurator=0,
			part_no_configurator=rows(
				{"option_step": 1, "option_type": "CCT", "option_label": "CCT", "allowed_values_json": "[]"},
				{"option_step": 2, "option_type": "Finish", "option_label": "Finish"},
				# A row just added (no step yet).
				{"option_step": None, "option_type": "IP Rating", "option_label": "IP Rating"},
			),
		)
		frappe = self.refresh(template)
		steps = template["part_no_configurator"]
		self.assertEqual(
			[(row.option_type, row.option_step) for row in steps],
			[
				("CCT", 1),
				("Finish", 2),
				# The new row gets the next step when the steps are renumbered.
				("IP Rating", 3),
				# Allowed option types with no step: step 99 (lookup, not renumbered).
				("Environment Rating", 99),
				("Output Level", 99),
				("Mounting Method", 99),
				# Added after Finish (step 3) before renumbering, so it moves to the next free
				# step instead of sharing step 3 with the new row.
				("Length", 4),
			],
		)
		self.assertEqual(json.loads(steps[2].allowed_values_json)[0]["code"], "65")
		cct = json.loads(steps[0].allowed_values_json)
		self.assertEqual([value["code"] for value in cct], ["30", "27", "30"])
		self.assertEqual(json.loads(steps[1].allowed_values_json)[0]["label"], "Silver (custom)")
		self.assertEqual(json.loads(steps[-1].allowed_values_json)[0]["value"], "__length_metadata__")
		self.assertEqual(product_lookups(frappe.calls), [])

	def test_calculated_and_other_hand_set_templates_are_not_touched_by_it(self):
		# A calculated Tape template is rebuilt from the calculation alone.
		template = tape_template()
		with site():
			expected = load(LISTING).compute(tape_template())[1]
		self.refresh(template)
		self.assertEqual(without_idx(plain(template["part_no_configurator"])), plain(expected))
		# A hand-set Fixture template keeps its steps as they are (only renumbered).
		fixture = scenarios()["fixture"]
		fixture["auto_populate_configurator"] = 0
		fixture.set(
			"part_no_configurator",
			rows({"option_step": 1, "option_type": "Finish", "allowed_values_json": "[1]"}),
		)
		self.refresh(fixture)
		self.assertEqual(
			plain(fixture["part_no_configurator"]),
			[{"option_step": 1, "option_type": "Finish", "allowed_values_json": "[1]", "idx": 1}],
		)

	def test_a_failed_refresh_never_blocks_the_save(self):
		class Unreadable(_dict):
			"""A step whose label cannot be read: the refresh fails on it."""

			def __getattr__(self, key):
				if key == "option_label":
					raise RuntimeError("unreadable")
				return self.get(key)

		template = tape_template(auto_populate_configurator=0)
		template["part_no_configurator"] = [
			Unreadable(option_step=2, option_type="CCT"),
			Unreadable(option_step=1, option_type="IP Rating"),
		]
		frappe = self.refresh(template)
		self.assertTrue(
			any("Hand-set Tape/Neon steps refresh failed" in str(error) for error in frappe.errors)
		)
		# The steps are still renumbered and the specifications still stored.
		self.assertEqual([row.option_step for row in template["part_no_configurator"]], [1, 2])
		self.assertTrue(template["specifications"])


class ExportTemplateRecord(unittest.TestCase):
	"""The v2 export of a template with no Webflow Product still uses a temporary product, but
	its configurator steps come from the template calculation, not the product methods."""

	def test_the_temporary_product_takes_the_templates_calculated_steps(self):
		steps = [{"option_step": 1, "option_type": "CCT"}]
		calculator = MagicMock()
		calculator.configurator_rows.return_value = steps
		calculations = types.ModuleType(CALCULATIONS)
		calculations.TemplateCalculator = MagicMock()
		calculations.TemplateCalculator.for_template.return_value = calculator
		calculations.SPEC_FIELDS = ("spec_label", "is_calculated")
		calculations.plain_rows = lambda found, fields: [
			{f: row.get(f) for f in fields} for row in found or []
		]
		calculations.display_name = lambda template: template.get("display_name")
		calculations.product_type_for = lambda template: "LED Tape"

		class Product(_dict):
			def set(self, key, value):
				self[key] = value

		product = Product(flags=_dict())
		for method in ("set_dynamic_hero_image", "populate_attribute_links"):
			product[method] = MagicMock()
		product.sync_custom_template_data = MagicMock()
		product.populate_certification_badges = MagicMock()
		template = Doc(
			"ilL-Tape-Neon-Template",
			"TAPE-TPL",
			display_name="Tape HD",
			is_active=1,
			specifications=rows(
				{"spec_label": "Hand Row", "is_calculated": 0}, {"spec_label": "CRI", "is_calculated": 1}
			),
		)
		with load_service(
			ROOT + ".api.webflow_export_v2", {**_dependencies(), CALCULATIONS: calculations}
		) as (
			module,
			frappe,
		):
			frappe.new_doc = MagicMock(return_value=product)
			with patch.object(module, "_finish_products", return_value=[{"exported": 1}]) as finish:
				self.assertEqual(module.export_template_record(template, "illumenate"), {"exported": 1})
		frappe.new_doc.assert_called_once_with(PRODUCT)
		calculations.TemplateCalculator.for_template.assert_called_once_with(template)
		self.assertEqual(product["configurator_options"], steps)
		self.assertEqual((product.name, product.product_type), ("template:TAPE-TPL", "LED Tape"))
		self.assertEqual((product.tape_neon_template, product.flags.template_doc), ("TAPE-TPL", template))
		self.assertEqual(product["webflow_specifications"], [{"spec_label": "Hand Row", "is_calculated": 0}])
		product.sync_custom_template_data.assert_called_once_with()
		# The product's populate_* methods are not called: this stand-in has none (calling one
		# would fail). The export reads the product with the template (Listing).
		self.assertEqual(finish.call_args.args[3]("template:TAPE-TPL"), (product, template))


if __name__ == "__main__":
	unittest.main()


class ControllerSteps(unittest.TestCase):
	"""A controller's Part Number Builder comes from its Allowed Options, labelled with their option types."""

	def steps(self, allowed_options):
		with site():
			calculations = load(CALCULATIONS)
			template = controller_template(allowed_options=rows(*allowed_options))
			calculator = calculations.TemplateCalculator.for_template(template)
			calculator.populate_controller_configurator_options()
			return [
				(
					row.option_label,
					[value["code"] for value in json.loads(row.allowed_values_json)],
				)
				for row in calculator.configurator_options
			]

	def test_controller_steps_use_the_allowed_option_type_names(self):
		self.assertEqual(
			self.steps(
				[
					option("Controller Type", attribute_link="PWM", option_code="PWM"),
					option("Channels", option_value="5", option_code="5C"),
					option("Mounting Type", attribute_link="Surface Mount", option_code="SF"),
				]
			),
			[("Controller Type", ["PWM"]), ("Channels", ["5C"]), ("Mounting Type", ["SF"])],
		)

	def test_zones_and_wireless_protocol_still_make_steps_when_present(self):
		labels = [
			label
			for label, _ in self.steps(
				[
					option("Controller Type", attribute_link="PWM", option_code="PWM"),
					option("Zones", option_value="1", option_code="1Z"),
					option("Wireless Protocol", option_value="Bluetooth", option_code="BT"),
				]
			)
		]
		self.assertEqual(labels, ["Controller Type", "Zones", "Wireless Protocol"])

	def test_steps_follow_the_row_order_of_the_allowed_options(self):
		options = [
			option("Controller Type", attribute_link="SPLIT", option_code="SPLIT"),
			option("Output Count", option_value="2", option_code="2"),
			option("Finish", attribute_link="Black", attribute_doctype="ilL-Attribute-Finish", option_code="BK"),
			option("Mounting Type", attribute_link="DIN Rail", option_code="DIN"),
		]
		self.assertEqual(
			self.steps(options),
			[
				("Controller Type", ["SPLIT"]),
				("Output Count", ["2"]),
				("Finish", ["BK"]),
				("Mounting Type", ["DIN"]),
			],
		)
		self.assertEqual([label for label, _ in self.steps(list(reversed(options)))], [
			"Mounting Type", "Finish", "Output Count", "Controller Type",
		])

	def test_step_numbers_count_the_rows_in_order_and_skip_empty_types(self):
		with site():
			calculations = load(CALCULATIONS)
			template = controller_template(
				allowed_options=rows(
					*[
						option("Controller Type", attribute_link="PWM", option_code="PWM"),
						option("Zones", option_value="1", option_code="1Z", is_active=0),
						option("Finish", attribute_link="Black", attribute_doctype="ilL-Attribute-Finish", option_code="BK"),
						option("Mounting Type", attribute_link="Surface Mount", option_code="SF"),
					]
				)
			)
			calculator = calculations.TemplateCalculator.for_template(template)
			calculator.populate_controller_configurator_options()
			self.assertEqual(
				[(row.option_step, row.option_label) for row in calculator.configurator_options],
				[(1, "Controller Type"), (2, "Finish"), (3, "Mounting Type")],
			)

	def test_channels_and_zones_depend_on_the_controller_type_step(self):
		with site():
			calculations = load(CALCULATIONS)
			template = controller_template(
				allowed_options=rows(
					*[
						option("Finish", attribute_link="Black", attribute_doctype="ilL-Attribute-Finish", option_code="BK"),
						option("Controller Type", attribute_link="PWM", option_code="PWM"),
						option("Channels", option_value="5", option_code="5C"),
					]
				)
			)
			calculator = calculations.TemplateCalculator.for_template(template)
			calculator.populate_controller_configurator_options()
			self.assertEqual(
				[(row.option_label, row.option_step, row.depends_on_step) for row in calculator.configurator_options],
				[("Finish", 1, 0), ("Controller Type", 2, 0), ("Channels", 3, 2)],
			)

