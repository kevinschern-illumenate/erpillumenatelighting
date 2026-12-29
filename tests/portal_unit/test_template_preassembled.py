"""Pre-Assembled fixture templates (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP1-WP2).

A vendor-built fixture sold in set lengths is an ilL-Fixture-Template with Build Type
Pre-Assembled: its Stock Variants (one row per orderable SKU) replace tape offerings, its
calculated tables come from them, and the linear configurator engine refuses it. Built In-House
templates (every template before this) must calculate exactly what they did.
"""

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from template_calculation_cases import (
	Doc,
	_dict,
	fixture_template,
	load,
	option,
	records,
	rows,
	site,
)
from test_services import ROOT, Record, load_service

DOCTYPES = Path(__file__).resolve().parents[2] / "illumenate_lighting" / "illumenate_lighting" / "doctype"
MODULE = ROOT + ".template_preassembled"
CALCULATIONS = ROOT + ".template_calculations"
PA = "eval:doc.build_type=='Pre-Assembled'"
NOT_PA = "eval:doc.build_type!='Pre-Assembled'"
DASH = "\u2014"


def doctype_json(folder):
	return json.loads((DOCTYPES / folder / f"{folder}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- schema (WP1)


class Schema(unittest.TestCase):
	def test_stock_variant_child_doctype(self):
		data = doctype_json("ill_child_fixture_stock_variant")
		self.assertEqual(data["name"], "ilL-Child-Fixture-Stock-Variant")
		self.assertEqual(data["istable"], 1)
		self.assertEqual(data["field_order"], [f["fieldname"] for f in data["fields"]])
		fields = {f["fieldname"]: f for f in data["fields"]}
		expected = {
			"variant_code": "Data",
			"is_active": "Check",
			"is_default": "Check",
			"msrp": "Currency",
			"item": "Link",
			"supplier_part_no": "Data",
			"nominal_length_in": "Float",
			"length_code": "Data",
			"actual_length_mm": "Float",
			"output_level": "Link",
			"cct": "Link",
			"cri": "Link",
			"finish": "Link",
			"lens_appearance": "Link",
			"mounting_method": "Link",
			"environment_rating": "Link",
			"fixture_watts": "Float",
			"delivered_lumens": "Float",
			"max_run_qty": "Int",
			"max_run_ft": "Float",
			"weight_kg": "Float",
		}
		for name, fieldtype in expected.items():
			self.assertEqual(fields[name]["fieldtype"], fieldtype, name)
		for name in (
			"variant_code",
			"nominal_length_in",
			"length_code",
			"output_level",
			"cct",
			"fixture_watts",
		):
			self.assertEqual(fields[name].get("reqd"), 1, name)
		self.assertEqual(fields["is_active"]["default"], "1")
		self.assertEqual(fields["supplier_part_no"].get("read_only"), 1)
		self.assertEqual(fields["item"]["options"], "Item")

	def test_fixture_template_build_type(self):
		data = doctype_json("ill_fixture_template")
		self.assertEqual(data["field_order"], [f["fieldname"] for f in data["fields"]])
		fields = {f["fieldname"]: f for f in data["fields"]}
		build = fields["build_type"]
		self.assertEqual(build["fieldtype"], "Select")
		self.assertEqual(build["options"].split("\n"), ["Built In-House", "Pre-Assembled"])
		# Every template that exists today is Built In-House.
		self.assertEqual(build["default"], "Built In-House")
		self.assertEqual(fields["stock_variants"]["options"], "ilL-Child-Fixture-Stock-Variant")
		for name in (
			"power_mode",
			"dimming_protocol",
			"sku_series_code",
			"lead_time_class",
			"housing_width_mm",
			"housing_height_mm",
			"stock_variants_section",
			"stock_variants",
		):
			self.assertEqual(fields[name].get("depends_on"), PA, name)
		self.assertEqual(fields["power_mode"].get("mandatory_depends_on"), PA)
		# The in-house build sections hide on a Pre-Assembled template, and only there.
		for name in (
			"defaults_section",
			"tape_strips_section",
			"pricing_section",
			"allowed_tape_offerings_section",
			"part_number_builder_section",
		):
			self.assertEqual(fields[name].get("depends_on"), NOT_PA, name)
		# The Stock Lengths table is the driver's wattage table field, read by the spec sheet record.
		self.assertEqual(fields["wattage_specs"]["options"], "ilL-Child-Driver-Wattage-Spec")
		self.assertEqual(fields["wattage_specs"].get("read_only"), 1)

	def test_the_new_fields_sit_above_the_product_data_tab(self):
		names = [f["fieldname"] for f in doctype_json("ill_fixture_template")["fields"]]
		tab = names.index("web_listing_tab")
		for name in ("build_type", "stock_variants", "power_mode", "housing_width_mm"):
			self.assertLess(names.index(name), tab, name)
		self.assertGreater(names.index("wattage_specs"), tab)

	def test_backfill_patch_is_registered(self):
		text = (DOCTYPES.parents[1] / "patches.txt").read_text()
		self.assertIn("illumenate_lighting.patches.set_fixture_build_type", text)


# ---------------------------------------------------------------- pure calculations (WP2)


def variant(**values):
	row = {
		"is_active": 1,
		"is_default": 0,
		"variant_code": "V",
		"nominal_length_in": 48,
		"length_code": "4",
		"output_level": "300 lm/ft",
		"cct": "3000K",
		"fixture_watts": 18,
		"delivered_lumens": 1240,
		"max_run_qty": 10,
		"item": "ITM-V",
		"msrp": 100,
	}
	row.update(values)
	return _dict(row)


LEVELS = {
	"300 lm/ft": {"value": 300, "label": "300 lm/ft", "code": "30"},
	"450 lm/ft": {"value": 450, "label": "450 lm/ft", "code": "45"},
}


class Pure(unittest.TestCase):
	def module(self):
		context = load_service(MODULE)
		module, _frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		return module

	def test_is_pre_assembled(self):
		module = self.module()
		self.assertTrue(module.is_pre_assembled({"build_type": "Pre-Assembled"}))
		for value in (None, "", "Built In-House"):
			self.assertFalse(module.is_pre_assembled({"build_type": value}))
		self.assertFalse(module.is_pre_assembled({}))
		self.assertFalse(module.is_pre_assembled(None))

	def test_length_labels(self):
		module = self.module()
		self.assertEqual(module.length_label(48), "4ft (48in)")
		self.assertEqual(module.length_label(96.0), "8ft (96in)")
		self.assertEqual(module.length_label(30), "30in")
		self.assertEqual(module.spec_length_label(12), "12in (1ft)")
		self.assertEqual(module.spec_length_label(6), "6in")

	def test_nominal_is_the_average_rounded_half_up_to_ten(self):
		module = self.module()
		# Reigine's example: 390, 410 and 420 lm/ft average 407, shown as 410.
		self.assertEqual(module.nominal([390, 410, 420]), 410)
		self.assertEqual(module.nominal([405]), 410)
		self.assertEqual(module.nominal([404]), 400)
		self.assertIsNone(module.nominal([]))

	def test_run_feet_prefers_the_vendor_feet_then_fixtures_times_length(self):
		module = self.module()
		self.assertEqual(module.run_feet(variant(max_run_ft=32, max_run_qty=10)), 32)
		self.assertEqual(module.run_feet(variant(max_run_ft=None, max_run_qty=10, nominal_length_in=24)), 20)
		self.assertIsNone(module.run_feet(variant(max_run_ft=None, max_run_qty=None)))

	def test_output_options_per_lens_and_output(self):
		module = self.module()
		variants = [
			variant(nominal_length_in=24, fixture_watts=9, max_run_qty=20),  # 4.5 W/ft, 40 ft
			variant(),  # 4.5 W/ft, 40 ft
			variant(output_level="450 lm/ft", fixture_watts=24, max_run_qty=None, max_run_ft=32),
		]
		lenses = ["Frosted"] * 3
		rows = module.output_options_table(variants, lenses, LEVELS, module.REMOTE)
		self.assertEqual(
			rows,
			[
				{
					"lens_group": "Frosted Lens",
					"output_level": "300 lm/ft",
					"fixture_wattage": "4.5W",
					"max_run_length": "40ft",
					"max_footage_100w": "18ft",
				},
				{
					"lens_group": "Frosted Lens",
					"output_level": "450 lm/ft",
					"fixture_wattage": "6.0W",
					"max_run_length": "32ft",
					"max_footage_100w": "14ft",
				},
			],
		)

	def test_output_options_range_and_integral(self):
		module = self.module()
		variants = [variant(nominal_length_in=24, fixture_watts=10), variant(fixture_watts=18, max_run_qty=6)]
		rows = module.output_options_table(variants, [None, None], LEVELS, module.INTEGRAL)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["lens_group"], "Stock Lengths")
		# 5.0 and 4.5 W/ft: the range; the shortest run (10 x 2 ft = 20 ft, shorter than
		# 6 x 4 ft = 24 ft); no 100W supply.
		self.assertEqual(rows[0]["fixture_wattage"], "4.5\u20135.0W")
		self.assertEqual(rows[0]["max_run_length"], "20ft")
		self.assertEqual(rows[0]["max_footage_100w"], DASH)

	def test_delivered_lumens_nominal_per_output_and_lens(self):
		module = self.module()
		variants = [
			variant(nominal_length_in=24, delivered_lumens=780),  # 390 lm/ft
			variant(delivered_lumens=1640),  # 410
			variant(nominal_length_in=96, delivered_lumens=3360),  # 420
			variant(output_level="450 lm/ft", delivered_lumens=1800, lens_appearance="Clear"),
			variant(output_level="450 lm/ft", delivered_lumens=None),  # no lumens: left out
		]
		lenses = ["Frosted", "Frosted", "Frosted", "Clear", "Frosted"]
		rows = module.delivered_lumens_table(variants, lenses, LEVELS, ["Frosted", "Clear"])
		self.assertEqual(
			rows,
			[
				{"output_level": "300 lm/ft", "lens": "Frosted", "lumens": "410"},
				{"output_level": "300 lm/ft", "lens": "Clear", "lumens": DASH},
				{"output_level": "450 lm/ft", "lens": "Frosted", "lumens": DASH},
				{"output_level": "450 lm/ft", "lens": "Clear", "lumens": "450"},
			],
		)

	def test_stock_lengths_table(self):
		module = self.module()
		variants = [
			variant(
				nominal_length_in=24,
				length_code="2",
				fixture_watts=9,
				delivered_lumens=580,
				max_run_qty=20,
				actual_length_mm=600,
			),
			variant(delivered_lumens=1240),
			variant(cct="4000K", delivered_lumens=1280),
			variant(
				output_level="450 lm/ft",
				fixture_watts=24,
				delivered_lumens=1800,
				max_run_qty=None,
				max_run_ft=32,
			),
		]
		table = module.stock_length_table(variants, LEVELS)
		grid = {}
		for row in table:
			self.assertEqual(row["section"], "Specifications")
			grid.setdefault(row["spec_label"], {})[row["column_label"]] = row["value"]
		self.assertEqual(
			list(grid),
			[
				"Overall Length",
				"Wattage (300 lm/ft)",
				"Delivered Lumens (300 lm/ft)",
				"Max Run (300 lm/ft)",
				"Wattage (450 lm/ft)",
				"Delivered Lumens (450 lm/ft)",
				"Max Run (450 lm/ft)",
			],
		)
		self.assertEqual(grid["Overall Length"], {"2ft (24in)": '23.62" (600mm)', "4ft (48in)": DASH})
		self.assertEqual(grid["Wattage (300 lm/ft)"], {"2ft (24in)": "9W", "4ft (48in)": "18W"})
		# Two CCTs of one length: the range.
		self.assertEqual(
			grid["Delivered Lumens (300 lm/ft)"],
			{"2ft (24in)": "580 lm", "4ft (48in)": "1240 lm\u20131280 lm"},
		)
		self.assertEqual(
			grid["Max Run (300 lm/ft)"],
			{"2ft (24in)": "20 fixtures (40 ft)", "4ft (48in)": "10 fixtures (40 ft)"},
		)
		self.assertEqual(grid["Wattage (450 lm/ft)"], {"2ft (24in)": DASH, "4ft (48in)": "24W"})
		self.assertEqual(grid["Max Run (450 lm/ft)"], {"2ft (24in)": DASH, "4ft (48in)": "32 ft"})
		# No weight on any variant: no Weight row. Columns are shortest first.
		self.assertNotIn("Weight", grid)
		self.assertEqual([row["column_label"] for row in table[:2]], ["2ft (24in)", "4ft (48in)"])

	def test_readiness_issues(self):
		module = self.module()
		self.assertEqual(module.readiness_issues({"build_type": "Built In-House"}), [])
		template = {
			"build_type": "Pre-Assembled",
			"power_mode": None,
			"stock_variants": [variant(item=None, msrp=0, delivered_lumens=None)],
			"allowed_options": [],
		}
		problems = [problem for _f, problem in module.readiness_issues(template)]
		self.assertIn("Choose the Power (Integral or Remote)", problems)
		self.assertIn("Stock Variant V has no Item", problems)
		self.assertTrue(any(p.startswith("SKU Series Code must start with LIN-") for p in problems))
		for code, wrong in (("LN01", True), ("ILL-LN01", True), ("LIN-LN01", False)):
			fields = [f for f, _p in module.readiness_issues(dict(template, sku_series_code=code))]
			self.assertEqual("sku_series_code" in fields, wrong, code)
		self.assertIn("Stock Variant V has no MSRP", problems)
		self.assertIn("No Stock Variant has Delivered Lumens", problems)
		self.assertTrue(any(p.startswith("Give the variants a Lens") for p in problems))
		self.assertTrue(any(p.startswith("Housing Width") for p in problems))
		empty = dict(template, stock_variants=[])
		self.assertIn(
			"Add at least one active Stock Variant", [p for _f, p in module.readiness_issues(empty)]
		)
		self.assertNotIn(
			"Add at least one active Stock Variant",
			[p for _f, p in module.readiness_issues(empty, include_empty=False)],
		)


# ---------------------------------------------------------------- the fake site (WP1-WP2)


def site_data():
	data = records()
	data["ilL-Attribute-Output Level"].update(
		{
			"300 lm/ft": {
				"output_level_name": "300 lm/ft",
				"sku_code": "30",
				"value": 300,
				"is_fixture_level": 1,
			},
			"450 lm/ft": {
				"output_level_name": "450 lm/ft",
				"sku_code": "45",
				"value": 450,
				"is_fixture_level": 1,
			},
		}
	)
	data["Item"].update(
		{f"ITM-V{i}": {"disabled": 0, "is_purchase_item": 1, "is_sales_item": 1} for i in range(1, 6)}
		| {"ITM-SOLD": {"disabled": 0, "is_purchase_item": 0, "is_sales_item": 1}}
	)
	return data


def pre_assembled(**overrides):
	values = dict(
		template_name="Vendor Linear",
		display_name="",
		webflow_product="",
		product_category=None,
		series="SER-1",
		product_status="Internal Only",
		build_type="Pre-Assembled",
		power_mode="Remote (Low Voltage)",
		input_voltage="24V",
		dimming_protocol="0-10V",
		sku_series_code="LIN-LN01",
		housing_width_mm=20,
		housing_height_mm=30,
		warranty_years=5,
		operating_temp_min_c=-20,
		operating_temp_max_c=40,
		allowed_options=rows(
			option("Lens Appearance", lens_appearance="Frosted"),
			option("Mounting Method", mounting_method="Surface"),
			option("Finish", finish="Black"),
			option("Finish", finish="White"),
		),
		stock_variants=rows(
			dict(
				variant(
					variant_code="2-30-30-BK",
					nominal_length_in=24,
					length_code="2",
					fixture_watts=9,
					delivered_lumens=580,
					max_run_qty=20,
					actual_length_mm=600,
					finish="Black",
					item="ITM-V1",
				),
				idx=1,
			),
			dict(variant(variant_code="4-30-30-BK", finish="Black", item="ITM-V2"), idx=2),
			dict(
				variant(
					variant_code="4-30-40-BK",
					cct="4000K",
					delivered_lumens=1280,
					finish="Black",
					item="ITM-V3",
				),
				idx=3,
			),
			dict(
				variant(
					variant_code="4-45-30-WH",
					output_level="450 lm/ft",
					fixture_watts=24,
					delivered_lumens=1800,
					max_run_qty=None,
					max_run_ft=32,
					finish="White",
					item="ITM-V4",
				),
				idx=4,
			),
			dict(
				variant(
					variant_code="8-30-30-BK",
					is_active=0,
					nominal_length_in=96,
					length_code="8",
					finish="Black",
					item="ITM-V5",
				),
				idx=5,
			),
		),
		allowed_tape_offerings=[],
		certifications=[],
		specifications=[],
		part_no_configurator=[],
	)
	values.update(overrides)
	return Doc("ilL-Fixture-Template", "VND-LN01", **values)


class OnTheSite(unittest.TestCase):
	def enter(self):
		context = site(site_data())
		frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe = frappe
		return load(MODULE)

	def test_calculated_tables(self):
		module = self.enter()
		template = pre_assembled()
		self.assertEqual(
			[
				(r["output_level"], r["fixture_wattage"], r["max_run_length"], r["max_footage_100w"])
				for r in module.output_options_rows(template)
			],
			[("300 lm/ft", "4.5W", "40ft", "18ft"), ("450 lm/ft", "6.0W", "32ft", "14ft")],
		)
		self.assertEqual({r["lens_group"] for r in module.output_options_rows(template)}, {"Frosted Lens"})
		# 290, 310 and 320 lm/ft average 306.7: 310 nominal.
		self.assertEqual(
			module.delivered_lumens_rows(template),
			[
				{"output_level": "300 lm/ft", "lens": "Frosted", "lumens": "310"},
				{"output_level": "450 lm/ft", "lens": "Frosted", "lumens": "450"},
			],
		)
		columns = {row["column_label"] for row in module.stock_length_rows(template)}
		# The inactive 8 ft variant is left out.
		self.assertEqual(columns, {"2ft (24in)", "4ft (48in)"})

	def test_refreshes_fill_the_tables_from_the_variants(self):
		self.enter()
		template = pre_assembled()
		load(ROOT + ".template_output_options").refresh(template)
		load(ROOT + ".template_delivered_lumens").refresh(template)
		load(ROOT + ".driver_wattage_table").refresh(template)
		self.assertEqual(len(template.output_options), 2)
		self.assertEqual(len(template.delivered_lumens), 2)
		self.assertTrue(template.wattage_specs)

	def test_built_in_house_template_gets_no_stock_lengths(self):
		self.enter()
		template = fixture_template()
		load(ROOT + ".driver_wattage_table").refresh(template)
		self.assertNotIn("wattage_specs", template)

	def test_configurator_steps(self):
		self.enter()
		calculations = load(CALCULATIONS)
		_specifications, steps = calculations.calculate(pre_assembled())
		by_step = {row["option_step"]: row for row in steps}
		# No environment (none offered), no feed steps, no tape lookups (98, 99).
		self.assertEqual(sorted(by_step), [2, 3, 4, 5, 6, 7])
		values = {step: json.loads(row["allowed_values_json"]) for step, row in by_step.items()}
		self.assertEqual(
			[(v["value"], v["code"], v["is_default"]) for v in values[2]],
			[("3000K", "30", True), ("4000K", "40", False)],
		)
		# Lens and mounting come from the template's options: one each, preselected.
		self.assertEqual(
			[(v["value"], v["code"], v["is_default"]) for v in values[3]], [("Frosted", "FR", True)]
		)
		self.assertEqual([(v["value"], v["code"]) for v in values[5]], [("Surface", "S")])
		self.assertEqual(
			[(v["label"], v["code"]) for v in values[4]], [("300 lm/ft", "30"), ("450 lm/ft", "45")]
		)
		self.assertEqual([(v["value"], v["code"]) for v in values[6]], [("Black", "BK"), ("White", "WH")])
		# Length: coded options (a radio step on the sheet), shortest first, the default's length chosen.
		self.assertEqual(
			[(v["value"], v["label"], v["code"], v["is_default"]) for v in values[7]],
			[("2", "2ft (24in)", "2", True), ("4", "4ft (48in)", "4", False)],
		)
		self.assertEqual({row["depends_on_step"] for row in steps}, {0})
		self.assertEqual({row["is_required"] for row in steps}, {1})

	def test_hand_unchecked_is_required_is_kept(self):
		self.enter()
		calculations = load(CALCULATIONS)
		template = pre_assembled(part_no_configurator=rows({"option_step": 6, "is_required": 0}))
		_specifications, steps = calculations.calculate(template)
		self.assertEqual({row["option_step"]: row["is_required"] for row in steps}[6], 0)

	def test_specifications(self):
		self.enter()
		calculations = load(CALCULATIONS)
		specifications, _steps = calculations.calculate(pre_assembled())
		calculated = {
			row["spec_label"]: row["spec_value"]
			for row in specifications
			if row["spec_label"] in calculations.MANAGED_LABELS
		}
		self.assertEqual(
			calculated,
			{
				"Input Voltage": "24V",
				"Operating Temperature": "-20C to 40C",
				"Output Options": "300 lm/ft, 450 lm/ft",
				"Light Color (CCT)": "3000K, 4000K",
				"Watts per Foot": "4.5, 6",
				"Max Footage per 100W Supply": "18 ft, 14 ft",
				"Max Run Length": "40 ft, 32 ft",
				"Stock Length": "24in (2ft), 48in (4ft)",
				"Lens Options": "Frosted",
				"Mounting Options": "Surface",
				"Finish Options": "Matte Black, White",
				"Dimensions": calculations.dimensions_text(20, 30, 600),
				"Dimming": "0-10V Dimming",
				"Warranty": "5 year(s)",
			},
		)
		# Nothing tape-derived: no Production Interval or tape strips.
		labels = {row["spec_label"] for row in specifications}
		self.assertNotIn("Production Interval", labels)
		self.assertNotIn("Tape Strips", labels)

	def test_every_calculated_label_is_managed(self):
		# A calculated row whose label is not managed would be kept by the next calculation on a
		# Webflow Product and so duplicated.
		self.enter()
		calculations = load(CALCULATIONS)
		module = load(MODULE)
		for template in (
			pre_assembled(),
			pre_assembled(power_mode="Integral (Line Voltage)", line_voltage="120-277V AC"),
		):
			for _group, label, *_rest in module.specification_rows(template):
				self.assertIn(label, calculations.MANAGED_LABELS)

	def test_integral_fixture(self):
		self.enter()
		calculations = load(CALCULATIONS)
		module = load(MODULE)
		template = pre_assembled(power_mode="Integral (Line Voltage)", line_voltage="120-277V AC")
		labels = {label: value for _g, label, value, *_r in module.specification_rows(template)}
		self.assertEqual(labels["Input Voltage"], "120-277V AC")
		self.assertNotIn("Max Footage per 100W Supply", labels)
		self.assertEqual({r["max_footage_100w"] for r in module.output_options_rows(template)}, {DASH})
		self.assertTrue(calculations.calculate(template)[0])

	def test_built_in_house_calculates_as_before(self):
		# An explicit Built In-House template calculates exactly what one without the field did
		# (the parity fixture pins the latter to the original code).
		self.enter()
		calculations = load(CALCULATIONS)
		before = calculations.calculate(fixture_template())
		self.enter()
		calculations = load(CALCULATIONS)
		after = calculations.calculate(fixture_template(build_type="Built In-House"))
		self.assertEqual(
			json.dumps(before, sort_keys=True, default=str), json.dumps(after, sort_keys=True, default=str)
		)


# ---------------------------------------------------------------- validation (WP1)


class Validation(unittest.TestCase):
	def enter(self):
		context = site(site_data())
		frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe = frappe
		return load(MODULE)

	def rejects(self, template, text):
		module = self.enter()
		with self.assertRaises(self.frappe.ValidationError) as caught:
			module.validate(template)
		self.assertIn(text, str(caught.exception))

	def test_a_valid_template_passes_and_gets_a_default(self):
		module = self.enter()
		template = pre_assembled()
		module.validate(template)
		self.assertEqual(
			[row.variant_code for row in template.stock_variants if row.is_default], ["2-30-30-BK"]
		)

	def test_built_in_house_template_with_variants(self):
		self.rejects(
			fixture_template(stock_variants=rows(variant())), "only used when Build Type is Pre-Assembled"
		)

	def test_built_in_house_template_without_variants_passes(self):
		module = self.enter()
		module.validate(fixture_template())
		module.validate(fixture_template(build_type="Built In-House"))

	def test_no_tape_offerings(self):
		self.rejects(
			pre_assembled(allowed_tape_offerings=rows({"tape_offering": "OFF-30-HO"})),
			"no Allowed Tape Offerings",
		)

	def test_power_is_required(self):
		self.rejects(pre_assembled(power_mode=""), "Choose the Power")

	def test_variant_codes_are_unique(self):
		template = pre_assembled()
		template.stock_variants[1].variant_code = "2-30-30-bk"
		self.rejects(template, "already used in row 1")

	def test_axes_are_unique(self):
		template = pre_assembled()
		template.stock_variants[2].cct = "3000K"
		self.rejects(template, "Active variants must differ")

	def test_an_inactive_duplicate_is_allowed(self):
		module = self.enter()
		template = pre_assembled()
		template.stock_variants[4].nominal_length_in = 48
		template.stock_variants[4].length_code = "4"
		module.validate(template)

	def test_one_length_code_per_length(self):
		template = pre_assembled()
		template.stock_variants[1].length_code = "48"
		self.rejects(template, "already has Length Code 4")

	def test_axis_values_must_be_allowed_options(self):
		template = pre_assembled()
		template.stock_variants[0].finish = "Silver"
		self.rejects(template, "Silver is not an active Finish")

	def test_one_default(self):
		template = pre_assembled()
		template.stock_variants[0].is_default = 1
		template.stock_variants[1].is_default = 1
		self.rejects(template, "Only one active Stock Variant may be the default")

	def test_numbers(self):
		template = pre_assembled()
		template.stock_variants[0].fixture_watts = 0
		self.rejects(template, "Fixture Watts must be more than 0")
		template = pre_assembled()
		template.stock_variants[0].max_run_qty = None
		self.rejects(template, "set Max Fixtures per Run or Max Run Length")

	def test_items(self):
		template = pre_assembled()
		template.stock_variants[1].item = "ITM-V1"
		self.rejects(template, "Item ITM-V1 is already used in row 1")
		template = pre_assembled()
		template.stock_variants[0].item = "ITM-SOLD"
		self.rejects(template, "must be both a purchase item and a sales item")

	def test_missing_item_or_msrp_blocks_only_dealer_statuses(self):
		module = self.enter()
		template = pre_assembled()
		template.stock_variants[0].item = None
		template.stock_variants[1].msrp = 0
		module.validate(template)
		self.assertTrue(any("row 1: no Item" in str(error) for error in self.frappe.errors))
		live = pre_assembled(product_status="Active + Live")
		live.stock_variants[0].item = None
		self.rejects(live, "every active Stock Variant needs an Item and an MSRP")


# ---------------------------------------------------------------- engine guard (WP1)


class EngineGuard(unittest.TestCase):
	def engine(self):
		context = load_service(ROOT + ".api.configurator_engine")
		engine, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		return engine, frappe

	def test_refusal(self):
		engine, _frappe = self.engine()
		self.assertIn(
			"is Pre-Assembled",
			engine.pre_assembled_refusal(Record(name="VND-LN01", build_type="Pre-Assembled")),
		)
		self.assertIsNone(
			engine.pre_assembled_refusal(Record(name="ILL-SH01-SW", build_type="Built In-House"))
		)
		self.assertIsNone(engine.pre_assembled_refusal(Record(name="ILL-SH01-SW")))

	def test_validate_configuration_refuses_before_anything_else(self):
		engine, frappe = self.engine()
		frappe.db.exists.return_value = True
		frappe.get_doc.return_value = Record(name="VND-LN01", is_active=1, build_type="Pre-Assembled")
		result = engine._validate_configuration(
			"VND-LN01", "Black", "Frosted", "Surface", "Flat", "Flat", "BK", "Wire", "Dry", "OFF", 1200
		)
		self.assertFalse(result["is_valid"])
		self.assertEqual(len(result["messages"]), 1)
		self.assertIn("ordered by stock variant", result["messages"][0]["text"])

	def test_cascading_options_refuse(self):
		engine, frappe = self.engine()
		frappe.db.exists.return_value = True
		frappe.get_cached_doc = MagicMock(return_value=Record(name="VND-LN01", build_type="Pre-Assembled"))
		result = engine.get_cascading_options_for_template("VND-LN01")
		self.assertFalse(result["success"])
		self.assertIn("is Pre-Assembled", result["error"])


# ---------------------------------------------------------------- readiness (WP2)


class Readiness(unittest.TestCase):
	def test_fixture_readiness_reads_stock_variants(self):
		with load_service(ROOT + ".report.fixture_readiness.fixture_readiness") as (module, _frappe):
			template = {
				"name": "VND-LN01",
				"build_type": "Pre-Assembled",
				"power_mode": "Remote (Low Voltage)",
				"stock_variants": [],
				"allowed_options": [],
			}
			result = module.readiness(template, None)
		self.assertIn("Output Options (needs Stock Variants)", result["calculated"])
		self.assertIn("Stock Lengths (needs Stock Variants)", result["calculated"])
		self.assertIn("Compatible Power Supplies (needs Driver Eligibility)", result["calculated"])
		self.assertNotIn("Output Options (needs Allowed Tape Offerings)", result["calculated"])
		self.assertIn("Add at least one active Stock Variant", result["fill_in"])

	def test_fixture_readiness_built_in_house_unchanged(self):
		with load_service(ROOT + ".report.fixture_readiness.fixture_readiness") as (module, _frappe):
			result = module.readiness({"name": "ILL-SH01-SW", "build_type": "Built In-House"}, None)
		self.assertIn("Output Options (needs Allowed Tape Offerings)", result["calculated"])
		self.assertIn("Compatible Power Supplies (needs Allowed Tape Offerings)", result["calculated"])
		self.assertNotIn("Stock Lengths (needs Stock Variants)", result["calculated"])

	def test_spec_sheet_check(self):
		with load_service(ROOT + ".spec_sheet_check") as (module, _frappe):
			missing, warnings = [], []
			module._check_pre_assembled(
				Record(build_type="Pre-Assembled", stock_variants=[]), missing, warnings
			)
			self.assertEqual(missing, ["Stock Variants (at least one active row)"])
			missing, warnings = [], []
			template = Record(
				build_type="Pre-Assembled", stock_variants=[variant()], power_mode="Integral (Line Voltage)"
			)
			module._check_pre_assembled(template, missing, warnings)
			self.assertEqual(missing, ["Stock Lengths (save the template to calculate it)"])
			missing, warnings = [], []
			module._check_pre_assembled(Record(build_type="Built In-House"), missing, warnings)
			self.assertEqual((missing, warnings), ([], []))

	def test_guardrail_audit_skips_the_build_maps(self):
		with load_service(ROOT + ".api.guardrail_audits") as (module, frappe):
			frappe.get_doc.return_value = Record(
				template_code="VND-LN01",
				template_name="Vendor Linear",
				build_type="Pre-Assembled",
				power_mode="Remote (Low Voltage)",
				sku_series_code="LIN-LN01",
				housing_width_mm=20,
				housing_height_mm=30,
				allowed_options=[option("Lens Appearance", lens_appearance="Frosted")],
				stock_variants=[variant()],
			)
			result = module._audit_template("VND-LN01")
		self.assertFalse(result["missing_tape_offerings"])
		self.assertEqual(result["missing_endcap_maps"], [])
		self.assertEqual(result["stock_variant_issues"], [])
		self.assertFalse(result["has_issues"])

	def test_studio_maps_the_new_gaps_to_fields(self):
		with load_service(ROOT + ".catalog_studio.readiness") as (module, _frappe):
			self.assertEqual(module.field_for("Stock Variant V has no Item")[0], "stock_variants")
			self.assertEqual(module.field_for("Stock Lengths (needs Stock Variants)")[0], "wattage_specs")
			self.assertEqual(module.field_for("Choose the Power (Integral or Remote)")[0], "power_mode")
			self.assertEqual(module.field_for("SKU Series Code must start with LIN-")[0], "sku_series_code")


if __name__ == "__main__":
	unittest.main()


# ---------------------------------------------------------------- Catalog Studio checks (WP4)


class StudioChecks(unittest.TestCase):
	"""Catalog Studio's Validate / Apply checks: a Pre-Assembled template is orderable through its
	Stock Variants, and needs no profile, cut lengths or tape strips."""

	def test_configuration_needs_an_active_stock_variant_not_a_tape_offering(self):
		from illumenate_lighting.illumenate_lighting.catalog_authoring.catalog import _configuration_errors

		record = {"build_type": "Pre-Assembled", "stock_variants": [{"is_active": 1}]}
		self.assertEqual(_configuration_errors("ilL-Fixture-Template", record, "t"), [])
		self.assertEqual(
			_configuration_errors(
				"ilL-Fixture-Template", {**record, "stock_variants": [{"is_active": 0}]}, "t"
			),
			["t.stock_variants: at least one active compatible specification is required"],
		)
		# A Built In-House template still needs a tape offering.
		self.assertEqual(
			_configuration_errors("ilL-Fixture-Template", {"stock_variants": [{"is_active": 1}]}, "t"),
			["t.allowed_tape_offerings: at least one active compatible specification is required"],
		)

	def test_authoring_contract(self):
		from illumenate_lighting.illumenate_lighting.api.authoring_contract import record_issues

		fields = {
			row["field"] for row in record_issues("ilL-Fixture-Template", {"build_type": "Pre-Assembled"})
		}
		self.assertEqual(
			fields & {"default_profile_spec", "default_profile_stock_len_mm", "assembled_max_len_mm"}, set()
		)
		self.assertIn("power_mode", fields)
		self.assertNotIn(
			"power_mode",
			{
				row["field"]
				for row in record_issues(
					"ilL-Fixture-Template",
					{"build_type": "Pre-Assembled", "power_mode": "Integral (Line Voltage)"},
				)
			},
		)
		built = {row["field"] for row in record_issues("ilL-Fixture-Template", {})}
		self.assertIn("default_profile_spec", built)
