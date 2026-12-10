"""Spec sheet fields on drivers (owner, 2026-12-08)."""

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from template_calculation_cases import driver_template, load, records, rows, site
from test_services import ROOT, Record, load_service
from test_webflow_sync import _dependencies

DOCTYPES = Path(__file__).resolve().parents[2] / "illumenate_lighting" / "illumenate_lighting" / "doctype"

EXPECTED = {
	"ill_spec_driver": {
		"input_frequency": "Data",
		"start_up_time": "Data",
		"minimum_load": "Data",
		"power_factor_text": "Small Text",
		"thd_text": "Small Text",
		"efficiency_text": "Small Text",
		"inrush_text": "Small Text",
		"max_input_current_text": "Small Text",
		"dim_current_draw_ma": "Float",
	},
	"ill_child_driver_input_protocol": {"dimming_range": "Data"},
	"ill_driver_template": {
		"safety_certifications": "Small Text",
		"operating_temp_min_c": "Float",
		"operating_temp_max_c": "Float",
	},
}


class SheetFields(unittest.TestCase):
	def test_sheet_fields_exist(self):
		for folder, expected in EXPECTED.items():
			data = json.loads((DOCTYPES / folder / f"{folder}.json").read_text())
			types = {f["fieldname"]: f["fieldtype"] for f in data["fields"]}
			for name, fieldtype in expected.items():
				self.assertEqual(types.get(name), fieldtype, f"{folder}.{name}")
				self.assertIn(name, data["field_order"], f"{folder}.{name}")


LISTING = ROOT + ".template_listing"
TABLE = ROOT + ".driver_wattage_table"
EXPORT = ROOT + ".api.webflow_export_v2"
PROTOCOLS = {"0-10V": "0-10V", "Phase": "Phase"}
VOLTAGES = {"24V": "24V"}


def universal(wattage=30, **overrides):
	"""The Universal Dimming 30W spec (universal-reference-values.md)."""
	spec = {
		"input_voltage_min": 120,
		"input_voltage_max": 277,
		"input_voltage_type": "VAC",
		"input_frequency": "50/60Hz",
		"power_factor_text": "0.99 @120V\n0.95 @ 277V",
		"thd_text": "< 20%",
		"efficiency_text": "0.79 @ 120V\n0.80 @ 277V",
		"start_up_time": "< 0.5S",
		"minimum_load": "10%",
		"width_mm": 165.1,
		"height_mm": 94.7,
		"depth_mm": 40.8,
		"inrush_text": "7A, 420us @ 50% 120V AC\n12A, 480us @ 50% 277V AC",
		"max_input_current_text": "0.5A @ 100V AC",
		"voltage_output": "24V",
		"max_wattage": wattage,
		"outputs_count": 1,
		"input_protocols": [
			{"protocol": "0-10V", "dimming_range": "0.1% - 100% LOG"},
			{"protocol": "Phase", "dimming_range": "0.1% - 100% LOG"},
		],
		"dim_current_draw_ma": 0.2,
	}
	spec.update(overrides)
	return spec


class WattageTable(unittest.TestCase):
	def module(self):
		context = load_service(TABLE, _dependencies())
		module, frappe = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.frappe = frappe
		return module

	def dimensions(self, *mm):
		with load_service(EXPORT, _dependencies()) as (export, _):
			return export.controller_dimensions_text(*mm)

	def test_spec_cells_universal_30w(self):
		cells = self.module().spec_cells(universal(), PROTOCOLS, VOLTAGES)
		self.assertEqual(
			cells,
			[
				("Specifications", "Voltage / Frequency", "120V - 277V AC @ 50/60Hz"),
				("Specifications", "Power Factor", "0.99 @120V\n0.95 @ 277V"),
				("Specifications", "Total Harmonic Distortion", "< 20%"),
				("Specifications", "Efficiency", "0.79 @ 120V\n0.80 @ 277V"),
				("Specifications", "Start Up Time", "< 0.5S"),
				("Specifications", "Minimum Load", "10%"),
				("Specifications", "Dimensions", self.dimensions(165.1, 94.7, 40.8)),
				("Input", "Inrush Current", "7A, 420us @ 50% 120V AC\n12A, 480us @ 50% 277V AC"),
				("Input", "Maximum Input Current", "0.5A @ 100V AC"),
				("Output", "Output Voltage", "24V DC"),
				("Output", "Maximum Output Current", "30W"),
				("Dimming", "Dimming (0-10V)", "0.1% - 100% LOG"),
				("Dimming", "Dimming (Phase)", "0.1% - 100% LOG"),
				("Dimming", "0-10V Current Draw", "0.2mA"),
			],
		)

	def test_fallbacks_from_numeric_fields(self):
		spec = universal(
			max_input_current_text=None,
			max_input_a=0.5,
			max_input_a_at_v=100,
			inrush_text=None,
			inrush_a=20,
			power_factor_text=None,
			power_factor=0.99,
			efficiency_text=None,
			efficiency=0.8,
		)
		cells = {label: value for _s, label, value in self.module().spec_cells(spec, PROTOCOLS, VOLTAGES)}
		self.assertEqual(cells["Maximum Input Current"], "0.5A @ 100V AC")
		self.assertEqual(cells["Inrush Current"], "20A")
		self.assertEqual(cells["Power Factor"], "0.99")
		self.assertEqual(cells["Efficiency"], "0.8")
		legacy = universal(input_voltage_min=None, input_voltage_max=None, input_voltage="120-277VAC")
		cells = {label: value for _s, label, value in self.module().spec_cells(legacy, PROTOCOLS, VOLTAGES)}
		self.assertEqual(cells["Voltage / Frequency"], "120-277VAC @ 50/60Hz")

	def test_forms_that_differ_get_a_line_each(self):
		module = self.module()
		jbox = module.spec_cells(universal(), PROTOCOLS, VOLTAGES)
		cord = module.spec_cells(universal(minimum_load="5%"), PROTOCOLS, VOLTAGES)
		rows = module.table([("30W", [("JBOX", jbox), ("CORD", cord)])])
		load = [row for row in rows if row["spec_label"] == "Minimum Load"]
		self.assertEqual(
			load,
			[
				{
					"section": "Specifications",
					"spec_label": "Minimum Load",
					"column_label": "30W",
					"value": "10% (JBOX)\n5% (CORD)",
				}
			],
		)

	def test_forms_that_match_print_once(self):
		module = self.module()
		cells = module.spec_cells(universal(), PROTOCOLS, VOLTAGES)
		rows = module.table([("30W", [("JBOX", cells), ("CORD", cells)])])
		load = next(row for row in rows if row["spec_label"] == "Minimum Load")
		self.assertEqual(load["value"], "10%")
		self.assertEqual(len(rows), 14)

	def cell(self, module, entries, label):
		rows = module.table([("60W", entries)])
		return next(row["value"] for row in rows if row["spec_label"] == label)

	def test_one_form_with_two_values_keeps_both(self):
		module = self.module()
		volts = {"24V": "24V", "12V": "12V", "48V": "48V"}
		entries = [
			("JBOX", module.spec_cells(universal(60), PROTOCOLS, volts)),
			("JBOX", module.spec_cells(universal(60, voltage_output="12V"), PROTOCOLS, volts)),
		]
		self.assertEqual(self.cell(module, entries, "Output Voltage"), "24V DC (JBOX)\n12V DC (JBOX)")
		entries.append(("CORD", module.spec_cells(universal(60, voltage_output="48V"), PROTOCOLS, volts)))
		self.assertEqual(
			self.cell(module, entries, "Output Voltage"), "24V DC (JBOX)\n12V DC (JBOX)\n48V DC (CORD)"
		)

	def test_equal_form_and_value_pairs_print_once(self):
		module = self.module()
		volts = {"24V": "24V", "12V": "12V"}
		entries = [
			("JBOX", module.spec_cells(universal(60), PROTOCOLS, volts)),
			("JBOX", module.spec_cells(universal(60), PROTOCOLS, volts)),
			("CORD", module.spec_cells(universal(60, voltage_output="12V"), PROTOCOLS, volts)),
		]
		self.assertEqual(self.cell(module, entries, "Output Voltage"), "24V DC (JBOX)\n12V DC (CORD)")
		self.assertEqual(self.cell(module, entries, "Minimum Load"), "10%")

	def test_multi_line_values_whose_forms_differ(self):
		module = self.module()
		entries = [
			("JBOX", module.spec_cells(universal(60), PROTOCOLS, VOLTAGES)),
			(
				"CORD",
				module.spec_cells(
					universal(60, power_factor_text="0.98 @120V\n0.95 @ 277V"), PROTOCOLS, VOLTAGES
				),
			),
		]
		self.assertEqual(
			self.cell(module, entries, "Power Factor"),
			"0.99 @120V\n0.95 @ 277V (JBOX)\n0.98 @120V\n0.95 @ 277V (CORD)",
		)

	def test_rows_go_by_section_then_label_then_column(self):
		module = self.module()
		rows = module.table(
			[
				("30W", [("JBOX", module.spec_cells(universal(30), PROTOCOLS, VOLTAGES))]),
				("60W", [("JBOX", module.spec_cells(universal(60), PROTOCOLS, VOLTAGES))]),
			]
		)
		self.assertEqual(
			[(row["spec_label"], row["column_label"]) for row in rows[:4]],
			[
				("Voltage / Frequency", "30W"),
				("Voltage / Frequency", "60W"),
				("Power Factor", "30W"),
				("Power Factor", "60W"),
			],
		)
		self.assertEqual(
			[row["section"] for row in rows],
			["Specifications"] * 14 + ["Input"] * 4 + ["Output"] * 4 + ["Dimming"] * 6,
		)

	def test_empty_rows_and_sections_left_out(self):
		module = self.module()
		bare = {"max_wattage": 30, "minimum_load": "10%"}
		cells = module.spec_cells(bare, {}, {})
		self.assertEqual(
			cells,
			[("Specifications", "Minimum Load", "10%"), ("Output", "Maximum Output Current", "30W")],
		)
		rows = module.table(
			[("30W", [("JBOX", cells)]), ("60W", [("JBOX", module.spec_cells({"max_wattage": 60}, {}, {}))])]
		)
		self.assertEqual(
			[(row["section"], row["spec_label"], row["column_label"], row["value"]) for row in rows],
			[
				("Specifications", "Minimum Load", "30W", "10%"),
				("Specifications", "Minimum Load", "60W", "\u2014"),
				("Output", "Maximum Output Current", "30W", "30W"),
				("Output", "Maximum Output Current", "60W", "60W"),
			],
		)

	def test_multi_output_and_missing_specs_are_skipped(self):
		module = self.module()
		specs = {
			"DRV-30": Record(universal(30)),
			"DRV-60-CORD": Record(universal(60, minimum_load="5%")),
			"DRV-60": Record(universal(60)),
			"DRV-2CH": Record(universal(96, outputs_count=2)),
		}

		def get_doc(doctype, name):
			self.assertEqual(doctype, "ilL-Spec-Driver")
			if name not in specs:
				raise self.frappe.DoesNotExistError(name)
			return specs[name]

		values = {
			("ilL-Attribute-Dimming Protocol", "0-10V", "label"): "0-10V",
			("ilL-Attribute-Dimming Protocol", "Phase", "label"): "Phase",
			("ilL-Attribute-Output Voltage", "24V", "dc_voltage"): "24V",
			("ilL-Attribute-Driver-Form", "Cord", "code"): "CORD",
		}
		self.frappe.get_doc.side_effect = get_doc
		self.frappe.db.get_value.side_effect = lambda doctype, name, field: values.get((doctype, name, field))
		template = Record(
			doctype="ilL-Driver-Template",
			variants=[
				Record(driver_spec="DRV-60", is_active=1, form="Junction Box", variant_code="60-J"),
				Record(driver_spec="DRV-60-CORD", is_active=1, form="Cord", variant_code="60-C"),
				Record(driver_spec="DRV-30", is_active=1, form="Junction Box", variant_code="30-J"),
				Record(driver_spec="DRV-2CH", is_active=1, form="Junction Box", variant_code="96-J"),
				Record(driver_spec="GONE", is_active=1, form="Junction Box", variant_code="X"),
				Record(driver_spec="DRV-30", is_active=0, form="Cord", variant_code="30-C"),
			],
			allowed_options=[
				Record(option_type="Form", attribute_link="Junction Box", option_code="JBOX", is_active=1),
				Record(option_type="Form", attribute_link="Cord", option_code="XX", is_active=0),
			],
		)
		rows = module.rows_for(template)
		self.assertEqual(list(dict.fromkeys(row["column_label"] for row in rows)), ["30W", "60W"])
		load = {row["column_label"]: row["value"] for row in rows if row["spec_label"] == "Minimum Load"}
		self.assertEqual(load, {"30W": "10%", "60W": "10% (JBOX)\n5% (CORD)"})

	def test_refresh_needs_the_field(self):
		module = self.module()
		template = Record(doctype="ilL-Driver-Template", variants=[], allowed_options=[])
		template.meta = Record(has_field=lambda field: False)
		template.set = MagicMock()
		module.refresh(template)
		template.set.assert_not_called()
		template.meta = Record(has_field=lambda field: field == "wattage_specs")
		module.refresh(template)
		template.set.assert_called_once_with("wattage_specs", [])

	def test_web_rows(self):
		module = self.module()
		rows = module.table(
			[
				("30W", [("JBOX", module.spec_cells(universal(30), PROTOCOLS, VOLTAGES))]),
				("60W", [("JBOX", module.spec_cells(universal(60), PROTOCOLS, VOLTAGES))]),
			]
		)
		web = module.web_rows(rows)
		self.assertEqual(web[1], ("Power Factor", "0.99 @120V\n0.95 @ 277V"))
		self.assertIn(("Maximum Output Current", "30W: 30W\n60W: 60W"), web)
		self.assertEqual(web[-2], ("Dimming", "0-10V: 0.1% - 100% LOG\nPhase: 0.1% - 100% LOG"))
		self.assertEqual(web[-1], ("0-10V Current Draw", "0.2mA"))
		self.assertEqual(len(web), 13)

	def test_web_dimming_names_the_column_after_the_protocol(self):
		module = self.module()
		rows = [
			{"section": "Dimming", "spec_label": "Dimming (0-10V)", "column_label": column, "value": value}
			for column, value in (("30W", "0.1% - 100% LOG"), ("60W", "0.1% - 100% LOG"), ("96W", "—"))
		] + [
			{
				"section": "Dimming",
				"spec_label": "Dimming (TRIAC)",
				"column_label": column,
				"value": "1% - 100%",
			}
			for column in ("30W", "60W", "96W")
		]
		self.assertEqual(
			module.web_rows(rows),
			[
				(
					"Dimming",
					"0-10V (30W): 0.1% - 100% LOG\n0-10V (60W): 0.1% - 100% LOG\n0-10V (96W): —\n"
					"TRIAC: 1% - 100%",
				)
			],
		)


class WattageSpecsField(unittest.TestCase):
	def test_child_table_and_template_field(self):
		folder = DOCTYPES / "ill_child_driver_wattage_spec"
		child = json.loads((folder / "ill_child_driver_wattage_spec.json").read_text())
		self.assertEqual(child["istable"], 1)
		fields = {f["fieldname"]: f for f in child["fields"]}
		for name, fieldtype in (
			("section", "Data"),
			("spec_label", "Data"),
			("column_label", "Data"),
			("value", "Small Text"),
		):
			self.assertEqual(fields[name]["fieldtype"], fieldtype)
			self.assertEqual(fields[name].get("in_list_view"), 1)
		template = json.loads((DOCTYPES / "ill_driver_template" / "ill_driver_template.json").read_text())
		field = next(f for f in template["fields"] if f["fieldname"] == "wattage_specs")
		self.assertEqual(
			(field["fieldtype"], field["options"], field["read_only"]), ("Table", child["name"], 1)
		)


class DriverSpecifications(unittest.TestCase):
	def groups(self, template, specs):
		return self.specifications(template, specs, key="spec_group")

	def specifications(self, template, specs, key="spec_value"):
		data = records()
		data["ilL-Spec-Driver"] = specs
		data["ilL-Attribute-Dimming Protocol"] = {
			"0-10V": {"label": "0-10V"},
			"Phase": {"label": "Phase"},
		}
		data["ilL-Attribute-Output Voltage"] = {"24V": {"dc_voltage": "24V"}}
		with site(data):
			if key == "spec_group":  # the listing keeps no group; read the calculator's own rows
				calculator = load(ROOT + ".template_calculations").TemplateCalculator.for_template(template)
				specifications = calculator.specification_rows()
			else:
				specifications, _configurator = load(LISTING).compute(template)
		# The test double of the Webflow export adds echo rows of its own; they are not the driver's.
		echoes = ("Record", "Doc", "Existing", "Certifications & Ratings")
		return [(r["spec_label"], r[key]) for r in specifications if r["spec_label"] not in echoes]

	def test_driver_specifications_have_no_tbd_and_one_row_per_label(self):
		template = driver_template(
			variants=rows(
				{"driver_spec": "DRV-30", "is_active": 1, "variant_code": "30-J"},
				{"driver_spec": "DRV-60", "is_active": 1, "variant_code": "60-J"},
			),
			warranty=5,
			safety_certifications="UL Listed, Class 2",
			operating_temp_min_c=-20,
			operating_temp_max_c=50,
		)
		specs = {
			"DRV-30": universal(30, power_factor_text="0.99 @120V"),
			"DRV-60": universal(60, power_factor_text="0.97 @120V"),
		}
		result = self.specifications(template, specs)
		labels = [label for label, _value in result]
		self.assertEqual(
			labels,
			[
				"Voltage / Frequency",
				"Power Factor",
				"Total Harmonic Distortion",
				"Efficiency",
				"Start Up Time",
				"Minimum Load",
				"Dimensions",
				"Inrush Current",
				"Maximum Input Current",
				"Output Voltage",
				"Maximum Output Current",
				"Dimming",
				"0-10V Current Draw",
				"Certifications",
				"Operating Temperature",
				"Warranty",
			],
		)
		self.assertEqual(len(labels), len(set(labels)))
		self.assertFalse([value for _label, value in result if "TBD" in str(value)])
		values = dict(result)
		self.assertEqual(values["Power Factor"], "30W: 0.99 @120V\n60W: 0.97 @120V")
		self.assertEqual(values["Certifications"], "UL Listed, Class 2")
		self.assertEqual(values["Minimum Load"], "10%")
		self.assertEqual(values["Dimming"], "0-10V: 0.1% - 100% LOG\nPhase: 0.1% - 100% LOG")
		self.assertEqual(values["Warranty"], "5 years")

	def test_groups_follow_the_existing_select_convention(self):
		template = driver_template(
			variants=rows({"driver_spec": "DRV-30", "is_active": 1, "variant_code": "30-J"}), warranty=5
		)
		groups = dict(self.groups(template, {"DRV-30": universal(30)}))
		managed = {
			"Dimensions": "Physical",
			"Dimming": "Control",
			"0-10V Current Draw": "Control",
			"Certifications": "Compliance",
			"Operating Temperature": "Environmental",
			"Warranty": "Performance",
		}
		for label, group in groups.items():
			self.assertEqual(group, managed.get(label, "Electrical"), label)
		self.assertEqual(set(managed) - set(groups), set())
		self.assertEqual(groups["Power Factor"], "Electrical")

	def test_no_certifications_or_temperature_rows_when_not_set(self):
		template = driver_template(
			variants=rows({"driver_spec": "DRV-30", "is_active": 1, "variant_code": "30-J"}),
			safety_certifications=None,
			operating_temp_min_c=0,
			operating_temp_max_c=0,
		)
		labels = [label for label, _v in self.specifications(template, {"DRV-30": universal(30)})]
		self.assertNotIn("Certifications", labels)
		self.assertNotIn("Operating Temperature", labels)

	def test_every_driver_label_is_managed_and_the_export_input_voltage_is_skipped(self):
		with site():
			module = load(ROOT + ".template_calculations")
		for label in (
			"Voltage / Frequency",
			"Maximum Input Current",
			"Maximum Output Current",
			"0-10V Current Draw",
			"Certifications",
			"Operating Temperature",
			"Dimming",
			"Dimensions",
		):
			self.assertIn(label, module.MANAGED_LABELS)
		self.assertEqual(module.SKIPPED_LINKED_ROWS["Driver"], ("Input Voltage",))


if __name__ == "__main__":
	unittest.main()
