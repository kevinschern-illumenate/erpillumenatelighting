"""Reading a schedule line into its generated spec sheet's values (api/spec_sheet_steps.py)."""

import ast
import json
import pathlib
import types
import unittest
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

REPO = pathlib.Path(__file__).resolve().parents[2]
# Real part_no_configurator rows read from staging (tests/fixtures/spec_sheets/README).
REAL = json.loads((REPO / "tests/fixtures/spec_sheets/template_rows.json").read_text())


def row(step, option_type, label, values, **extra):
	return {
		"option_step": step,
		"option_type": option_type,
		"option_label": label,
		"allowed_values_json": json.dumps(values),
		**extra,
	}


def codes(*values):
	return [{"code": value, "label": value} for value in values]


FIXTURE = [
	row(0, "Series", "Series", codes("ILL-SH03-SW")),
	row(1, "Environment Rating", "Dry/Wet", codes("20", "67")),
	row(2, "CCT", "CCT", codes("27K", "30K")),
	row(3, "Lens Appearance", "Lens", codes("WH", "FR")),
	row(4, "Output Level", "Output", codes("100", "200")),
	row(5, "Mounting Method", "Mounting", codes("MC")),
	row(6, "Finish", "Finish", codes("SV", "BK")),
	row(7, "Length", "Length", [{"value": "__length_metadata__", "label": "Length", "code": ""}]),
	row(8, "Feed Direction", "Start Feed Direction", codes("E", "B")),
	row(9, "Feed Direction", "Start Feed Length", codes("1", "5")),
	row(10, "Feed Direction", "End Feed Direction", codes("C", "E")),
	row(11, "Feed Direction", "End Feed Length", codes("1")),
	row(98, "Fixture Output Level", "Fixture Output Level", codes("x")),
	row(99, "Endcap Color", "Endcap Color", codes("y")),
]
KIT = [
	row(1, "Lens Appearance", "Lens", codes("WH", "CL")),
	row(2, "Mounting Method", "Mounting", codes("MC", "MG")),
	row(3, "Finish", "Finish", codes("BK", "WH")),
	row(4, "Length", "Length", [{"code": "2M", "label": "2M (6.56ft)", "is_default": 1}]),
]


def service(extras=None):
	packets = types.ModuleType("packets")
	packets._part_number = lambda line: line.get("part_number")
	packets._template_spec_sheet = lambda build: ("ilL-Fixture-Template", "ILL-SH03-SW", "/files/s.pdf")
	submittal = types.ModuleType("spec_submittal")
	submittal._driver_document_source = MagicMock(return_value=None)
	submittal._controller_document_source = MagicMock(return_value=None)
	submittal.kit_configuration = MagicMock(return_value=None)
	stubs = {ROOT + ".portal.packets": packets, ROOT + ".api.spec_submittal": submittal, **(extras or {})}
	return load_service(ROOT + ".api.spec_sheet_steps", stubs)


class StepsFromPartNumber(unittest.TestCase):
	def test_fixture_part_number_fills_every_step_even_out_of_step_order(self):
		with service() as (module, _frappe):
			steps, warnings = module.steps_from_part_number(
				"ILL-SH03-SW-20-30K-200-WH-MC-SV-216.0-E1-C", "ILL-SH03-SW", FIXTURE
			)
		self.assertEqual(warnings, [])
		self.assertEqual(
			steps,
			{
				"1": "20",
				"2": "30K",
				"3": "WH",
				"4": "200",
				"5": "MC",
				"6": "SV",
				"7": "216.0",
				"8": "E",
				"9": "1",
				"10": "C",
			},
		)

	def test_kit_takes_its_stock_length_when_the_part_number_leaves_it_out(self):
		with service() as (module, _frappe):
			steps, warnings = module.steps_from_part_number("KIT-SH01-CL-MC-BK", "kit-sh01", KIT)
		self.assertEqual(warnings, [])
		self.assertEqual(steps, {"1": "CL", "2": "MC", "3": "BK", "4": "2M"})

	def test_the_same_code_in_two_steps_goes_to_each_in_turn(self):
		with service() as (module, _frappe):
			steps, _warnings = module.steps_from_part_number("KIT-SH01-WH-MC-WH", "KIT-SH01", KIT)
		self.assertEqual(steps["1"], "WH")
		self.assertEqual(steps["3"], "WH")

	def test_unknown_and_leftover_codes_are_warned_not_guessed(self):
		with service() as (module, _frappe):
			steps, warnings = module.steps_from_part_number("KIT-SH01-ZZ-MC-BK-EXTRA", "KIT-SH01", KIT)
		self.assertNotIn("1", steps)
		self.assertIn("Lens: the part number KIT-SH01-ZZ-MC-BK-EXTRA has no code", warnings[0])
		self.assertIn("ZZ, EXTRA did not match a step", warnings[1])

	def test_unresolved_optional_steps_do_not_warn_about_spare_tokens(self):
		with service() as (module, _frappe):
			# A tape's width (12MM) is in its part number but is not a step.
			steps, warnings = module.steps_from_part_number(
				"LED-SD-FS-20-RGB+1840K-200-3M-WH-12MM-120-10-C", "led-sd-fs", REAL["led-sd-fs"]["rows"]
			)
		self.assertEqual(warnings, [])
		self.assertEqual(steps["2"], "RGB+1840K")


class Selections(unittest.TestCase):
	"""The build first, the part number second, on the real template rows."""

	def select(self, template, part_number, **kwargs):
		with service() as (module, _frappe):
			return module.selections(part_number, template, REAL[template]["rows"], **kwargs)

	def test_a_fixture_reads_every_step_including_length_and_feeds(self):
		result = self.select("ILL-SH01-SW", "ILL-SH01-SW-20-30K-50-BK-MC-SV-36.0-E2-C")
		self.assertEqual(
			result["steps"],
			{
				"1": "20",
				"2": "30K",
				"3": "BK",
				"4": "50",
				"5": "MC",
				"6": "SV",
				"7": "36.0",
				"8": "E",
				"9": "2",
				"10": "C",
			},
		)
		self.assertEqual(set(result["sources"].values()), {"part_number"})
		self.assertEqual(result["warnings"], [])

	def test_the_output_level_of_every_lens_is_offered(self):
		# ILL-SH01-SW lists its outputs per lens ({"lensMap": ...}); 1500 exists only for FR and CL.
		result = self.select("ILL-SH01-SW", "ILL-SH01-SW-20-30K-1500-CL-MC-SV-36.0-E2-C")
		self.assertEqual((result["steps"]["3"], result["steps"]["4"]), ("CL", "1500"))

	def test_a_leader_length_the_sheet_does_not_offer_is_warned_not_guessed(self):
		result = self.select("ILL-SH01-SW", "ILL-SH01-SW-20-30K-50-BK-MC-SV-36.0-E1-C")
		self.assertEqual(result["steps"]["8"], "E")
		self.assertNotIn("9", result["steps"])
		self.assertEqual(
			result["warnings"], ["Start Feed Length: the part number's 1 ft is not an option on the sheet"]
		)

	def test_the_build_wins_over_the_part_number_and_says_so(self):
		result = self.select(
			"ILL-SH01-SW",
			"ILL-SH01-SW-20-30K-100-WH-MC-BK-48.0-E2-C",
			choices={"Lens Appearance": ["FR"], "Finish": ["BK"]},
		)
		self.assertEqual((result["steps"]["3"], result["sources"]["3"]), ("FR", "build"))
		self.assertEqual((result["steps"]["6"], result["sources"]["6"]), ("BK", "build"))
		self.assertEqual(
			result["warnings"],
			[
				"Lens: the part number ILL-SH01-SW-20-30K-100-WH-MC-BK-48.0-E2-C says WH, the build says FR;"
				" the sheet shows FR"
			],
		)

	def test_the_same_code_in_two_steps_follows_the_build_whatever_the_token_order(self):
		# Lens BK and finish WH, written finish-first: the build keeps them apart.
		part_number = "ILL-SH01-SW-20-30K-50-WH-MC-BK-36.0-E2-C"
		without = self.select("ILL-SH01-SW", part_number)
		self.assertEqual((without["steps"]["3"], without["steps"]["6"]), ("WH", "BK"))
		chosen = self.select(
			"ILL-SH01-SW", part_number, choices={"Lens Appearance": ["BK"], "Finish": ["WH"]}
		)
		self.assertEqual((chosen["steps"]["3"], chosen["steps"]["6"]), ("BK", "WH"))
		self.assertEqual(chosen["warnings"], [])

	def test_a_jointed_fixture_keeps_its_length_and_has_no_feeds(self):
		result = self.select("ILL-SH01-SW", "ILL-SH01-SW-20-30K-100-WH-MC-SV-120.0-J(A1B2C3)")
		self.assertEqual(result["steps"]["7"], "120.0")
		self.assertFalse({"8", "9", "10", "11"} & set(result["steps"]))
		self.assertEqual(result["warnings"], [])

	def test_a_group_has_its_shared_options_and_no_length_or_feeds(self):
		result = self.select("ILL-SH01-SW", "ILL-SH01-SW-20-30K-50-BK-MC-SV-1272.0-GRP(7000)", group=True)
		self.assertEqual(result["steps"], {"1": "20", "2": "30K", "3": "BK", "4": "50", "5": "MC", "6": "SV"})
		self.assertEqual(result["warnings"], [])

	def test_tape_with_a_plus_in_its_cct_pcb_steps_and_a_bare_leader(self):
		result = self.select(
			"led-sd-fs",
			"LED-SD-FS-20-RGB+1840K-200-3M-WH-12MM-120-10-C",
			choices={"Environment Rating": ["20"], "PCB Mounting": ["3M"]},
		)
		self.assertEqual(
			result["steps"],
			{
				"1": "20",
				"2": "RGB+1840K",
				"3": "200",
				"4": "3M",
				"5": "WH",
				"6": "120",
				"7": "E",
				"8": "10",
				"9": "C",
				"10": "",
			},
		)
		self.assertEqual(result["sources"]["1"], "build")
		self.assertEqual(result["sources"]["10"], "part_number")

	def test_steps_without_options_are_not_on_the_sheet(self):
		# cob-sd-sw: Mounting, Finish and Start Feed Direction have no options.
		result = self.select("cob-sd-sw", "COB-SD-SW-20-30K-300-8MM-120-10-C")
		self.assertEqual(
			result["steps"],
			{"1": "20", "2": "30K", "3": "300", "6": "120", "8": "10", "9": "C", "10": ""},
		)
		self.assertEqual(result["warnings"], [])

	def test_a_tape_without_a_feed_token_ends_capped(self):
		result = self.select("led-hd-sw", "LED-HD-SW-54-30K-300-96-C")
		self.assertEqual(result["steps"], {"1": "54", "2": "30K", "3": "300", "6": "96", "9": "C", "10": ""})
		self.assertEqual(result["warnings"], [])

	def test_a_length_not_given_yet_is_warned(self):
		result = self.select("led-hd-sw", "LED-HD-SW-54-30K-300-xx-C")
		self.assertNotIn("6", result["steps"])
		self.assertEqual(
			result["warnings"][0], "Length: no length in the part number LED-HD-SW-54-30K-300-xx-C"
		)

	def test_neon_ip_rating_finish_and_feeds(self):
		result = self.select("non-cow-sw", "NON-COW-SW-67-30K-150-240-E10-C")
		self.assertEqual(
			result["steps"],
			{
				"1": "67",
				"2": "30K",
				"3": "150",
				"4": "WH",
				"5": "240",
				"6": "E",
				"7": "10",
				"8": "C",
				"9": "",
			},
		)
		self.assertEqual(result["sources"]["4"], "default")

	def test_an_led_sheet_strips_its_series_and_reads_its_coverage(self):
		result = self.select(
			"led-snf-sw",
			"LED-SNF-67-27K-10W-3M-WH-48X48",
			prefixes=["LED-SNF"],
			choices={"Mounting": ["3M"], "Output Level": ["10W"]},
		)
		self.assertEqual(
			result["steps"], {"1": "27K", "2": "10W", "3": "67", "4": "3M", "5": "WH", "6": "48X48"}
		)
		self.assertEqual(result["warnings"], [])

	def test_a_kit_reads_its_selections_by_label(self):
		result = self.select(
			"KIT-RA01",
			"KIT-RA01-WL-MG-BK",
			choices={"Lens Appearance": ["White Lens / Linear Louver"], "Mounting Method": ["Magnet Mount"]},
		)
		self.assertEqual(result["steps"], {"1": "WL", "2": "MG", "3": "BK", "4": "2M"})
		self.assertEqual(result["sources"], {"1": "build", "2": "build", "3": "part_number", "4": "default"})

	def test_a_power_supply_reads_its_selections_by_value_and_number(self):
		result = self.select(
			"PS-UNIV",
			"PS-UNIV-24V-60W-IP66",
			choices={
				"Wattage": [60.0],
				"Voltage Output": ["24VDC"],
				"Input Protocol": ["TRIAC"],
				"Output Protocol": ["PWM"],
			},
		)
		self.assertEqual(result["steps"], {"1": "60W", "2": "24V", "3": "TRC", "4": "PWM"})
		self.assertEqual(set(result["sources"].values()), {"build"})
		self.assertEqual(result["warnings"], [])

	def test_a_choice_no_option_matches_is_left_to_the_part_number(self):
		result = self.select("KIT-RA01", "KIT-RA01-WL-MG-BK", choices={"Lens Appearance": ["Purple"]})
		self.assertEqual((result["steps"]["1"], result["sources"]["1"]), ("WL", "part_number"))

	def test_option_code_matches_code_value_label_then_number_and_never_guesses(self):
		with service() as (module, _frappe):
			rows = {row["option_step"]: row for row in REAL["PS-UNIV"]["rows"]}
			self.assertEqual(module.option_code(rows[1], "100w"), "100W")
			self.assertEqual(module.option_code(rows[1], "200"), "200W")
			self.assertEqual(module.option_code(rows[1], 300.0), "300W")
			self.assertEqual(module.option_code(rows[3], "0-10V"), "010")
			self.assertIsNone(module.option_code(rows[1], "45"))
			self.assertIsNone(module.option_code(rows[1], ""))
			# Two options with the same label: not guessed.
			endcaps = {row["option_step"]: row for row in REAL["ILL-SH01-SW"]["rows"]}[10]
			self.assertIsNone(module.option_code(endcaps, "Endcap"))
			self.assertEqual(module.option_code(endcaps, "cap"), "CAP")

	def test_the_selection_keys_match_the_configurator_steps(self):
		source = (
			REPO / "illumenate_lighting/illumenate_lighting/api/driver_controller_configurator.py"
		).read_text()
		steps = {}
		for node in ast.parse(source).body:
			if isinstance(node, ast.Assign) and node.targets[0].id in ("DRIVER_STEPS", "CONTROLLER_STEPS"):
				steps[node.targets[0].id] = {
					item["name"]: item["option_type"] for item in ast.literal_eval(node.value)
				}
		with service() as (module, _frappe):
			self.assertEqual(module._DRIVER_SELECTIONS, steps["DRIVER_STEPS"])
			self.assertEqual(module._CONTROLLER_SELECTIONS, steps["CONTROLLER_STEPS"])


class LineText(unittest.TestCase):
	def schedule(self):
		return Record(
			ill_project="PRJ-1",
			schedule_name="Main",
			lines=[
				Record(name="R1", line_key="K1", line_id="L1", qty=4, location="Lobby"),
				Record(name="R2", line_key="K2", line_id="L2", qty=2, location=""),
				Record(
					name="R3",
					line_key="K3",
					line_id="PS1",
					qty=1,
					manufacturer_type="ACCESSORY",
					power_supply_for_line="K1",
					part_number="PS-UNIV-96W",
				),
			],
		)

	def test_footer_text_uses_the_line_location_then_the_project(self):
		with service() as (module, frappe):
			frappe.db.get_value.return_value = {"project_name": "Seattle Library", "location": "Seattle"}
			schedule = self.schedule()
			first = module.project_text(schedule, schedule.lines[0])
			second = module.project_text(schedule, schedule.lines[1])
			supply = module.project_text(schedule, schedule.lines[2])
		self.assertEqual(
			first, {"project_name": "Seattle Library", "fixture_type": "L1", "project_location": "Lobby"}
		)
		self.assertEqual(second["project_location"], "Seattle")
		self.assertEqual(supply["fixture_type"], "L1")

	def test_line_summary_lists_qty_length_runs_watts_and_supplies(self):
		with service() as (module, _frappe):
			schedule = self.schedule()
			summary = module.line_summary(
				schedule,
				schedule.lines[0],
				"ilL-Configured-Fixture",
				{"manufacturable_overall_length_mm": 5486.4, "runs_count": 2, "total_watts": 86.4},
			)
		self.assertEqual(
			summary, "Qty 4 · Built length 216.0″ · 2 runs · 86.4W total · Power: PS-UNIV-96W (PS1)"
		)


class Resolve(unittest.TestCase):
	def test_a_fixture_line_resolves_its_sheet_steps_and_text(self):
		with service() as (module, frappe):
			frappe.get_all.side_effect = lambda doctype, **kw: (
				["illumenate"] if doctype == "ilL-Child-Webflow-Brand-Target" else FIXTURE
			)

			def get_value(doctype, name, fields, **kw):
				if doctype == "ilL-Fixture-Template":
					return "/files/sh03.pdf"
				if doctype == "ilL-Project":
					return {"project_name": "Seattle Library", "location": "Seattle"}
				return {"sku_lens_code": "WH", "manufacturable_overall_length_mm": 5486, "total_watts": 40}

			frappe.db.get_value.side_effect = get_value
			line = Record(
				name="R1",
				line_id="L1",
				qty=1,
				location="Lobby",
				manufacturer_type="ILLUMENATE",
				configured_fixture="ILL-CF-1",
				part_number="ILL-SH03-SW-20-30K-200-WH-MC-SV-216.0-E1-C",
			)
			result = module.resolve(Record(ill_project="PRJ-1", lines=[line]), line)
		self.assertEqual(result["sheet_url"], "/files/sh03.pdf")
		self.assertEqual(result["steps"]["7"], "216.0")
		self.assertEqual(result["text"]["fixture_type"], "L1")
		self.assertIn("Built length", result["text"]["line_summary"])
		self.assertEqual(result["build"], {"doctype": "ilL-Configured-Fixture", "name": "ILL-CF-1"})
		self.assertEqual(result["warnings"], [])

	def test_206_lighting_templates_stay_on_the_old_path(self):
		with service() as (module, frappe):
			frappe.get_all.return_value = ["lighting_206"]
			line = Record(name="R1", manufacturer_type="ILLUMENATE", configured_fixture="CF")
			self.assertIsNone(module.resolve(Record(lines=[line]), line))

	def test_other_manufacturers_have_no_generated_sheet(self):
		with service() as (module, _frappe):
			line = Record(name="R1", manufacturer_type="OTHER")
			self.assertIsNone(module.resolve(Record(lines=[line]), line))

	def test_a_template_without_steps_says_to_save_it(self):
		with service() as (module, frappe):
			frappe.get_all.side_effect = lambda doctype, **kw: (
				["illumenate"] if doctype == "ilL-Child-Webflow-Brand-Target" else []
			)
			frappe.db.get_value.side_effect = lambda doctype, *a, **kw: (
				"/files/sh03.pdf" if doctype == "ilL-Fixture-Template" else {}
			)
			line = Record(name="R1", manufacturer_type="ILLUMENATE", configured_fixture="CF", part_number="X")
			result = module.resolve(Record(lines=[line]), line)
		self.assertEqual(result["steps"], {})
		self.assertIn("has no Part Number Builder steps", result["warnings"][0])


class ResolveFamilies(unittest.TestCase):
	"""Each family's stored choices reach the steps (decision D2: the build first)."""

	def resolve(
		self, line, *, template, rows, build=None, sheet="/files/sheet.pdf", source=None, values=None
	):
		sys_modules = __import__("sys").modules
		with service() as (module, frappe):
			packets = sys_modules[ROOT + ".portal.packets"]
			submittal = sys_modules[ROOT + ".api.spec_submittal"]
			packets._template_spec_sheet = lambda build_ref: (template[0], template[1], sheet)
			submittal.kit_configuration.return_value = (source or {}).get("kit")
			submittal._driver_document_source.return_value = (source or {}).get("driver")
			submittal._controller_document_source.return_value = (source or {}).get("controller")
			frappe.get_all.side_effect = lambda doctype, **kw: (
				["illumenate"] if doctype == "ilL-Child-Webflow-Brand-Target" else rows
			)
			self.reads = []

			def get_value(doctype, name, fields=None, **kw):
				self.reads.append((doctype, name, fields))
				if doctype == template[0]:
					return sheet
				if doctype == "ilL-Project":
					return None
				return (values or {}).get(doctype, build)

			frappe.db.get_value.side_effect = get_value
			return module.resolve(Record(lines=[line]), line)

	def test_a_kit_takes_its_stored_selections(self):
		line = Record(
			name="R1",
			line_id="K1",
			manufacturer_type="ILLUMENATE",
			kit_template="KIT-RA01",
			part_number="KIT-RA01-WL-MG-BK",
		)
		kit = {
			"selections": {"lens_appearance": "White Lens / Linear Louver", "mounting_method": "Magnet Mount"}
		}
		result = self.resolve(
			line,
			template=("ilL-Extrusion-Kit-Template", "KIT-RA01"),
			rows=REAL["KIT-RA01"]["rows"],
			source={"kit": kit},
		)
		self.assertEqual(result["steps"], {"1": "WL", "2": "MG", "3": "BK", "4": "2M"})
		self.assertEqual(result["sources"]["1"], "build")
		self.assertEqual(result["build"], {"doctype": "ilL-Extrusion-Kit-Template", "name": "KIT-RA01"})
		self.assertIsNone(result["config_hash"])

	def test_a_power_supply_takes_its_variant_selections(self):
		line = Record(
			name="R1", line_id="PS1", manufacturer_type="ACCESSORY", part_number="PS-UNIV-24V-60W-IP66"
		)
		driver = {
			"template": "PS-UNIV",
			"selections": {
				"wattage": 60.0,
				"voltage_output": "24VDC",
				"input_protocol": "TRIAC",
				"output_protocol": "PWM",
			},
		}
		result = self.resolve(
			line,
			template=("ilL-Driver-Template", "PS-UNIV"),
			rows=REAL["PS-UNIV"]["rows"],
			source={"driver": driver},
		)
		self.assertEqual(result["template"], "PS-UNIV")
		self.assertEqual(result["steps"], {"1": "60W", "2": "24V", "3": "TRC", "4": "PWM"})
		self.assertEqual(set(result["sources"].values()), {"build"})
		self.assertIsNone(result["build"])

	def test_a_controller_reads_its_variant_row_when_no_selections_are_stored(self):
		rows = [
			row(
				1,
				"Controller Type",
				"Type",
				[{"code": "WD", "label": "Wall Dimmer"}, {"code": "RM", "label": "Remote"}],
			),
			row(2, "Channels", "Channels", [{"code": "1CH", "value": "1"}, {"code": "4CH", "value": "4"}]),
		]
		line = Record(name="R1", line_id="C1", manufacturer_type="ACCESSORY", part_number="CTRL-1")
		result = self.resolve(
			line,
			template=("ilL-Controller-Template", "CTRL-1"),
			rows=rows,
			source={"controller": {"template": "CTRL-1", "variant_name": "row1"}},
			values={
				"ilL-Child-Controller-Template-Variant": {"controller_type": "Wall Dimmer", "channels": 4}
			},
		)
		self.assertEqual(result["steps"], {"1": "WD", "2": "4CH"})
		self.assertIn(
			(
				"ilL-Child-Controller-Template-Variant",
				"row1",
				[
					"controller_type",
					"channels",
					"zones",
					"input_protocol",
					"output_protocol",
					"wireless_protocol",
					"mounting_type",
				],
			),
			self.reads,
		)

	def test_a_group_reads_its_group_part_number_without_length_or_feeds(self):
		line = Record(
			name="R1",
			line_id="G1",
			manufacturer_type="ILLUMENATE",
			configured_group="GRP-1",
			part_number="ILL-SH01-SW-20-30K-50-BK-MC-SV-1272.0-GRP(7000)",
		)
		result = self.resolve(
			line,
			template=("ilL-Fixture-Template", "ILL-SH01-SW"),
			rows=REAL["ILL-SH01-SW"]["rows"],
			build={"config_hash": "g1"},
		)
		self.assertEqual(result["steps"], {"1": "20", "2": "30K", "3": "BK", "4": "50", "5": "MC", "6": "SV"})
		self.assertEqual(result["config_hash"], "g1")
		self.assertEqual(result["warnings"], [])

	def test_tape_takes_its_codes_and_option_names(self):
		line = Record(
			name="R1",
			line_id="T1",
			qty=1,
			manufacturer_type="ILLUMENATE",
			configured_tape_neon="TN-1",
			part_number="LED-SD-FS-20-RGB+1840K-200-3M-WH-12MM-120-10-C",
		)
		build = {
			"sku_environment_code": "20",
			"sku_cct_code": "RGB+1840K",
			"sku_output_code": "200",
			"pcb_mounting": "3M Adhesive Backing",
			"sku_series_code": "LED-SD-FS",
			"config_hash": "t1",
			"manufacturable_length_mm": 3048,
			"total_watts": 12,
		}
		result = self.resolve(
			line,
			template=("ilL-Tape-Neon-Template", "led-sd-fs"),
			rows=REAL["led-sd-fs"]["rows"],
			build=build,
		)
		self.assertEqual(result["steps"]["4"], "3M")
		self.assertEqual(
			{step: result["sources"][step] for step in ("1", "2", "3", "4", "5", "6")},
			{"1": "build", "2": "build", "3": "build", "4": "build", "5": "part_number", "6": "part_number"},
		)
		self.assertEqual(result["config_hash"], "t1")
		self.assertEqual(result["text"]["line_summary"], "Qty 1 · Built length 120.0″ · 12W total")
		fields = next(
			fields for doctype, _name, fields in self.reads if doctype == "ilL-Configured-Tape-Neon"
		)
		self.assertIn("sku_pcb_mounting_code", fields)
		self.assertIn("config_hash", fields)

	def test_a_template_without_a_spec_sheet_still_resolves_for_the_note(self):
		line = Record(
			name="R1",
			manufacturer_type="ILLUMENATE",
			kit_template="KIT-RA01",
			part_number="KIT-RA01-WL-MG-BK",
		)
		result = self.resolve(
			line,
			template=("ilL-Extrusion-Kit-Template", "KIT-RA01"),
			rows=REAL["KIT-RA01"]["rows"],
			sheet=None,
		)
		self.assertIsNone(result["sheet_url"])
		self.assertEqual(result["steps"]["1"], "WL")


SHEETS = REPO / "tests/fixtures/spec_sheets/generated"
ACTIVE = ("Active", "Active + Live", "Internal Only")


def plain_pdf():
	import io

	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=612, height=792)
	output = io.BytesIO()
	writer.write(output)
	return output.getvalue()


READINESS_TEMPLATES = {
	"ilL-Fixture-Template": {"ILL-SH01-SW": "/files/sh01.pdf"},
	"ilL-Extrusion-Kit-Template": {
		"KIT-RA01": "/files/kit.pdf",
		"KIT-OLD": "/files/indesign.pdf",
		"KIT-NONE": None,
	},
}
READINESS_FILES = {
	"/files/sh01.pdf": (SHEETS / "ILL-SH01-SW.pdf").read_bytes(),
	"/files/kit.pdf": (SHEETS / "KIT-RA01.pdf").read_bytes(),
	"/files/indesign.pdf": plain_pdf(),
}
READINESS_ROWS = {
	"ILL-SH01-SW": REAL["ILL-SH01-SW"]["rows"],
	"KIT-RA01": REAL["KIT-RA01"]["rows"],
	"KIT-OLD": REAL["KIT-RA01"]["rows"],
	"KIT-NONE": REAL["KIT-RA01"]["rows"],
}


class Readiness(unittest.TestCase):
	"""Readiness, the stale check and the regenerate action, on the real sheets and rows."""

	def run_service(self, call, job=None, roles=("System Manager",)):
		schema = types.ModuleType("web_listing_schema")
		schema.TEMPLATE_DOCTYPES = {doctype: "x" for doctype in READINESS_TEMPLATES}
		schema.ACTIVE_STATUSES = ACTIVE
		extras = {ROOT + ".web_listing_schema": schema}
		if job is not None:
			extras[ROOT + ".spec_sheet_job"] = job
		staff = types.ModuleType("staff")
		staff.allowed = MagicMock(return_value=False)
		extras[ROOT + ".portal.staff"] = staff
		with service(extras) as (module, frappe):
			sys_submittal = __import__("sys").modules[ROOT + ".api.spec_submittal"]
			sys_submittal._get_file_doc_by_url = lambda url: types.SimpleNamespace(
				get_content=lambda: READINESS_FILES[url]
			)
			frappe.only_for = MagicMock()
			frappe.get_roles.return_value = list(roles)
			self.staff = staff
			self.filters = []

			def get_all(doctype, **kwargs):
				if doctype in READINESS_TEMPLATES:
					self.filters.append(kwargs["filters"])
					return list(READINESS_TEMPLATES[doctype])
				if doctype == "ilL-Child-Webflow-Brand-Target":
					return ["illumenate"]
				return READINESS_ROWS[kwargs["filters"]["parent"]]

			frappe.get_all.side_effect = get_all
			frappe.db.get_value.side_effect = lambda doctype, name, field: READINESS_TEMPLATES[doctype][name]
			return call(module), frappe

	def test_lists_every_active_template_with_its_reasons(self):
		report, _frappe = self.run_service(lambda module: module.readiness())
		self.assertEqual(self.filters[0], {"product_status": ["in", list(ACTIVE)]})
		by_name = {entry["template"]: entry for entry in report["templates"]}
		self.assertEqual((report["ready"], report["stale"], report["total"]), (2, 1, 4))
		fixture = by_name["ILL-SH01-SW"]
		self.assertTrue(fixture["ready"])
		self.assertEqual((fixture["steps"], fixture["step_fields"]), (11, 11))
		self.assertEqual((fixture["highlight_style"], fixture["sheet_version"]), ("steps", "inferred:steps"))
		# The template offers Output 550 on the white lens; the sheet was made before it.
		self.assertEqual(fixture["stale_steps"], {"4": {"missing": ["550"], "extra": []}})
		self.assertTrue(fixture["stale"])
		self.assertEqual(fixture["reasons"], [])
		kit = by_name["KIT-RA01"]
		self.assertEqual((kit["ready"], kit["stale"], kit["stale_steps"]), (True, False, {}))
		old = by_name["KIT-OLD"]
		self.assertFalse(old["ready"])
		self.assertIn("no form fields", old["reasons"][0])
		self.assertEqual(by_name["KIT-NONE"]["reasons"], ["no spec sheet; run Generate Spec on the template"])

	def test_the_report_is_for_system_managers_and_the_readiness_pages_readers(self):
		with self.assertRaises(PermissionError):
			self.run_service(lambda module: module.readiness(), roles=("Dealer",))
		self.assertEqual(
			[call.args[0] for call in self.staff.allowed.call_args_list],
			["catalog", "engineering", "design_review"],
		)

	def test_a_reader_with_a_staff_capability_sees_the_report(self):
		def call(module):
			__import__("sys").modules[ROOT + ".portal.staff"].allowed.return_value = True
			return module.readiness()

		report, _frappe = self.run_service(call, roles=("ilL Engineering",))
		self.assertEqual(report["total"], 4)

	def test_regenerates_only_stale_sheets_unless_asked_for_the_others(self):
		job = types.ModuleType("spec_sheet_job")
		job.regenerate_spec_sheets = MagicMock(return_value={"applied": False})
		_result, frappe = self.run_service(lambda module: module.regenerate_stale(), job)
		frappe.only_for.assert_called_with("System Manager")
		job.regenerate_spec_sheets.assert_called_once_with(
			apply=False,
			statuses=list(ACTIVE),
			templates=["ILL-SH01-SW"],
			doctypes=["ilL-Fixture-Template"],
		)
		job.regenerate_spec_sheets.reset_mock()
		self.run_service(lambda module: module.regenerate_stale(apply=True, include_without_form=True), job)
		job.regenerate_spec_sheets.assert_called_once_with(
			apply=True,
			statuses=list(ACTIVE),
			templates=["ILL-SH01-SW", "KIT-OLD"],
			doctypes=["ilL-Extrusion-Kit-Template", "ilL-Fixture-Template"],
		)

	def test_a_vendor_spec_sheet_is_ready_and_never_regenerated(self):
		def call(module):
			with unittest.mock.patch(
				ROOT + ".vendor_spec.uses_vendor_spec", lambda doctype, name: name == "KIT-OLD"
			):
				return module.readiness(), module.regenerate_stale(include_without_form=True)

		job = types.ModuleType("spec_sheet_job")
		job.regenerate_spec_sheets = MagicMock(return_value={"applied": False})
		(report, _result), _frappe = self.run_service(call, job)
		entry = next(row for row in report["templates"] if row["template"] == "KIT-OLD")
		self.assertEqual((entry["ready"], entry["stale"]), (True, False))
		self.assertEqual(entry["reasons"], ["vendor spec sheet, included as it is"])
		self.assertEqual(job.regenerate_spec_sheets.call_args.kwargs["templates"], ["ILL-SH01-SW"])

	def test_a_sheet_that_matches_its_template_is_not_stale(self):
		with service() as (module, _frappe):
			from illumenate_lighting.illumenate_lighting.api import spec_sheet_fill

			for template, name in (("led-hd-sw", "led-hd-sw"), ("non-cow-sw", "non-cow-sw")):
				sheet = spec_sheet_fill.inspect((SHEETS / f"{name}.pdf").read_bytes())
				self.assertEqual(module.stale_steps(REAL[template]["rows"], sheet), {}, template)
			sheet = {"steps": {"1": ["WH", "XX"], "3": ["BK"], "4": ["2M"]}, "display_steps": []}
			self.assertEqual(
				module.stale_steps(REAL["KIT-RA01"]["rows"], sheet),
				{
					"1": {"missing": ["WL", "WX"], "extra": ["XX"]},
					"2": {"missing": ["(step)"], "extra": []},
				},
			)


class Preflight(unittest.TestCase):
	def run_preflight(self, roles=("System Manager",), allowed=False):
		staff = types.ModuleType("staff")
		staff.allowed = MagicMock(return_value=allowed)
		exports = types.ModuleType("exports")
		exports._check_schedule_access = MagicMock(return_value=(True, None))
		lines = [
			Record(name="R1", idx=1, line_id="L1", manufacturer_type="ILLUMENATE"),
			Record(name="R2", idx=2, line_id="X1", manufacturer_type="OTHER"),
			Record(name="R3", idx=3, line_id="L3", manufacturer_type="ILLUMENATE"),
			Record(name="R4", idx=4, line_id="L4", manufacturer_type="ILLUMENATE"),
		]
		resolved = {
			"R1": {
				"template": "ILL-SH01-SW",
				"part_number": "ILL-SH01-SW-20-30K-550-WH-MC-SV-36.0-E2-C",
				"sheet_url": "/files/sh01.pdf",
				"steps": {"3": "WH", "4": "550", "7": "36.0", "9": "2"},
				"sources": {"3": "build", "4": "build", "7": "part_number", "9": "part_number"},
				"warnings": [],
			},
			"R3": {"template": "T3", "part_number": "P3", "sheet_url": None, "steps": {}, "warnings": []},
			"R4": {
				"template": "T4",
				"part_number": "P4",
				"sheet_url": "/files/old.pdf",
				"steps": {},
				"warnings": [],
			},
		}
		files = {"/files/sh01.pdf": (SHEETS / "ILL-SH01-SW.pdf").read_bytes(), "/files/old.pdf": plain_pdf()}
		with service({ROOT + ".portal.staff": staff, ROOT + ".api.exports": exports}) as (module, frappe):
			sys_modules = __import__("sys").modules
			sys_modules[ROOT + ".portal.packets"].generated_enabled = lambda: True
			sys_modules[ROOT + ".api.spec_submittal"]._get_file_doc_by_url = lambda url: (
				types.SimpleNamespace(get_content=lambda: files[url])
			)
			frappe.get_roles.return_value = list(roles)
			frappe.get_doc.return_value = Record(name="S1", lines=lines)
			module.resolve = lambda schedule, line: resolved.get(line.name)
			return module.preflight("S1"), exports

	def test_says_which_lines_get_a_filled_sheet_and_why_the_others_do_not(self):
		report, exports = self.run_preflight()
		exports._check_schedule_access.assert_called_once_with("S1")
		self.assertEqual(report["summary"], "1 of 3 ilLumenate lines will use a filled generated spec sheet")
		first, other, missing, old = report["lines"]
		self.assertEqual(first["tier"], 1)
		self.assertEqual(first["off_sheet"], {"4": "550"})
		self.assertIn("codes not on the spec sheet: step 4 550", first["reasons"][0])
		self.assertEqual((other["tier"], other["reasons"]), (None, []))
		self.assertEqual(missing["tier"], 3)
		self.assertIn("no spec sheet", missing["reasons"][0])
		self.assertEqual(old["tier"], 3)
		self.assertIn("no form fields", old["reasons"][0])

	def test_is_for_staff_only(self):
		with self.assertRaises(PermissionError):
			self.run_preflight(roles=("Dealer",))
		report, _exports = self.run_preflight(roles=("Dealer",), allowed=True)
		self.assertEqual(report["filled"], 1)


if __name__ == "__main__":
	unittest.main()
