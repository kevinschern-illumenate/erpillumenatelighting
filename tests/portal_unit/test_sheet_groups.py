"""LED Sheet multi-area groups: supplies, feed planning, options and the template's offer."""

import json
import types
import unittest
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service

from illumenate_lighting.illumenate_lighting.api.group_contract import normalize
from illumenate_lighting.illumenate_lighting.api.led_sheet_math import offer_coverage
from illumenate_lighting.illumenate_lighting.api.power_planner import MAX_CIRCUITS, plan_batched, plan_power

PANEL = "LED-SNF-SW-O-30K-10W-3M-WH"
# As every live Sheet panel is: a voltage but no declared input protocol.
SPEC = Record(name=PANEL, input_voltage="24VDC", input_protocol=None, is_active=1)
DRIVER = {
	"item_code": "PS-UNIV-60",
	"outputs_count": 1,
	"max_wattage": 60,
	"max_wattage_per_output": 60,
	"usable_load_factor": 0.8,
	"cost": 10,
}


def sheet_request(*areas, include=True, options=None):
	return {
		"family": "LED Sheet",
		"template": "led-snf-sw",
		"shared": {"spec": PANEL, **({"options": options} if options is not None else {})},
		"power": {"include_power_supply": include},
		"members": [
			{"label": f"Area {i}", "input": {"coverage_width_ft": w, "coverage_height_ft": h}}
			for i, (w, h) in enumerate(areas, 1)
		],
	}


def sheet_result(width, height, feeds):
	"""A single coverage area as the Sheet engine answers it: one 40 W feed per 4 panels."""
	panels = feeds * 4
	build = {
		"engine_version": "led-sheet-2",
		"part_number": f"LED-SNF-O-30K-10W-3M-WH-{int(width * 12)}X{int(height * 12)}",
		"coverage_width_ft": width,
		"coverage_height_ft": height,
		"panels_needed": panels,
		"components": [{"item_code": PANEL, "qty": panels, "stock_uom": "Ea", "uom": "Ea", "role": "panels"}],
		"power_plan": {"requirements": [{"run_key": str(n), "watts": 40} for n in range(1, feeds + 1)]},
		"groups": [
			{"group_number": n, "group_watts": 40, "sheet_count": 4, "supply_number": 1}
			for n in range(1, feeds + 1)
		],
	}
	return {
		"is_valid": True,
		"spec": PANEL,
		"watts_per_panel": 10,
		"total_msrp": 100.0 * panels + 50,
		"pricing": {"power_supplies_msrp": 50},
		"build_snapshot_json": json.dumps(build),
	}


class SheetGroupCalculation(unittest.TestCase):
	def calculate(self, request, feeds_per_area=2, spec=SPEC):
		def dispatch(family, payload, **_kwargs):
			return sheet_result(payload["coverage_width_ft"], payload["coverage_height_ft"], feeds_per_area)

		self.supplies = MagicMock(return_value=([DRIVER], {DRIVER["item_code"]: {"max_wattage": 60}}))
		self.catalog = types.SimpleNamespace(
			candidates=MagicMock(side_effect=AssertionError("tape supplies"))
		)
		extras = {
			ROOT + ".api.configured_product_builder": types.SimpleNamespace(_dispatch_calculate=dispatch),
			ROOT + ".portal.configuration": types.SimpleNamespace(
				normalized_payload=lambda family, selection, **kwargs: selection
			),
			ROOT + ".api.supply_protocol": types.SimpleNamespace(
				supply_output_protocol=lambda doc: doc.get("input_protocol")
			),
			ROOT + ".api.led_sheet_bundle": types.SimpleNamespace(supply_candidates=self.supplies),
			ROOT + ".api.driver_catalog": self.catalog,
			ROOT + ".api.tape_neon_build": types.SimpleNamespace(
				item_row=lambda item, qty, role: {
					"item_code": item,
					"qty": qty,
					"stock_uom": "Nos",
					"uom": "Nos",
					"role": role,
				}
			),
			ROOT + ".api.tape_neon_pricing": types.SimpleNamespace(selling_amount=lambda item, qty: 25 * qty),
		}
		with load_service(ROOT + ".api.fixture_group_configurator", extras) as (engine, frappe):
			frappe.get_doc.side_effect = lambda doctype, name: (
				Record(name=name, is_active=1) if doctype == "ilL-LED-Sheet-Template" else next(specs)
			)
			specs = iter(spec) if isinstance(spec, list) else iter(lambda: spec, None)
			return engine.calculate(request)

	def test_panels_without_an_input_protocol_still_form_a_group(self):
		result = self.calculate(sheet_request((4, 8), (2, 4)))
		build = result["build"]
		self.assertEqual((build["voltage"], build["output_protocol"]), ("24VDC", None))
		# Two 40 W feeds per area; one 48 W-usable output each.
		plan = build["power_plan"]
		self.assertEqual(plan["drivers"], [{"driver_item": "PS-UNIV-60", "qty": 4}])
		self.assertEqual(len(plan["allocations"]), 4)
		self.assertEqual(plan["dependency_revisions"], {"PS-UNIV-60": {"max_wattage": 60}})
		self.assertEqual(
			{row["item_code"]: row["qty"] for row in build["components"]},
			{PANEL: 16, "PS-UNIV-60": 4},  # Two areas of two 4-panel feeds.
		)
		# Member previews never carry their own supplies or their per-feed driver pins.
		for member in build["members"]:
			self.assertFalse(member["build"]["include_power_supply"])
			self.assertNotIn("supply_number", member["build"]["groups"][0])
			self.assertEqual(member["build"]["power_plan"]["status"], "excluded")

	def test_group_supplies_are_the_sheet_engines_own_candidates(self):
		request = sheet_request((4, 8), (2, 4))
		request["power"]["dimming_protocol_code"] = "PWM"
		self.calculate(request)
		self.catalog.candidates.assert_not_called()
		template, spec, watts, protocol = self.supplies.call_args.args
		self.assertEqual((template, spec.name, watts, protocol), ("led-snf-sw", PANEL, 10, "PWM"))

	def test_excluded_power_looks_up_no_supplies(self):
		result = self.calculate(sheet_request((4, 8), (2, 4), include=False))
		self.supplies.assert_not_called()
		self.assertEqual(result["build"]["power_plan"]["status"], "excluded")
		self.assertEqual(len(result["build"]["power_plan"]["requirements"]), 4)

	def test_more_feeds_than_one_search_are_planned_in_batches(self):
		result = self.calculate(sheet_request((8, 8), (8, 8), (4, 4)), feeds_per_area=6)
		plan = result["build"]["power_plan"]
		self.assertEqual(len(plan["requirements"]), 18)
		self.assertGreater(len(plan["requirements"]), MAX_CIRCUITS)
		self.assertEqual(plan["drivers"], [{"driver_item": "PS-UNIV-60", "qty": 18}])
		self.assertEqual(sorted(a["supply"] for a in plan["allocations"]), list(range(1, 19)))
		self.assertEqual(
			{a["run_key"] for a in plan["allocations"]}, {row["run_key"] for row in plan["requirements"]}
		)

	def test_areas_must_share_one_panel(self):
		other = Record(name="LED-SNF-SW-O-40K-10W-3M-WH", input_voltage="24VDC", input_protocol=None)
		with self.assertRaisesRegex(ValueError, "same LED Sheet panel"):
			self.calculate(sheet_request((4, 8), (2, 4)), spec=[SPEC, other])
		self.calculate(sheet_request((4, 8), (2, 4)), spec=[SPEC, Record(SPEC)])

	def test_a_panel_with_no_voltage_is_still_refused(self):
		with self.assertRaisesRegex(ValueError, "Area 1: .*approved voltage"):
			self.calculate(
				sheet_request((4, 8)), spec=Record(name=PANEL, input_voltage=None, input_protocol=None)
			)


class BatchedPlanning(unittest.TestCase):
	def circuits(self, count, watts=40):
		return [{"run_key": f"M1:{n}", "watts": watts} for n in range(1, count + 1)]

	def test_up_to_one_search_it_is_the_exact_plan(self):
		for count in (1, 5, MAX_CIRCUITS):
			circuits = self.circuits(count)
			self.assertEqual(plan_batched(circuits, [DRIVER]), plan_power(circuits, [DRIVER]))
		excluded = self.circuits(MAX_CIRCUITS + 3)
		self.assertEqual(
			plan_batched(excluded, [DRIVER], include_power=False),
			plan_power(excluded, [DRIVER], include_power=False),
		)

	def test_batches_number_their_supplies_in_sequence(self):
		two = dict(DRIVER, item_code="PS-2", outputs_count=2, max_wattage=120)
		circuits = self.circuits(MAX_CIRCUITS + 2)
		plan = plan_batched(circuits, [two])
		self.assertEqual(plan["status"], "selected")
		self.assertEqual(plan["requirements"], circuits)
		self.assertEqual(plan["drivers"], [{"driver_item": "PS-2", "qty": 7}])
		used = {(a["supply"], a["output"]) for a in plan["allocations"]}
		self.assertEqual(len(used), len(circuits), "no output is shared by two feeds")
		self.assertEqual({a["supply"] for a in plan["allocations"]}, set(range(1, 8)))

	def test_duplicate_feed_keys_are_refused(self):
		circuits = self.circuits(MAX_CIRCUITS) + self.circuits(2)
		with self.assertRaisesRegex(ValueError, "unique"):
			plan_batched(circuits, [DRIVER])


class SheetGroupOptions(unittest.TestCase):
	def test_blank_options_name_the_same_group(self):
		chosen = normalize(sheet_request((4, 8), options={"CCT": "3000K", "Mounting": "", "Finish": None}))
		self.assertEqual(chosen["shared"]["options"], {"CCT": "3000K"})
		same = normalize(sheet_request((4, 8), options=json.dumps({"CCT": "3000K", "Mounting": ""})))
		self.assertEqual(same["shared"], chosen["shared"])
		empty = normalize(sheet_request((4, 8), options={"Mounting": ""}))
		self.assertEqual(empty["shared"], normalize(sheet_request((4, 8)))["shared"])
		with self.assertRaises(ValueError):
			normalize(sheet_request((4, 8), options="not json"))


def option(option_type, value, code, default=0):
	return {"option_type": option_type, "attribute_link": value, "option_code": code, "is_default": default}


SW_OPTIONS = [
	option("CCT", "3000K", "30K"),
	option("CCT", "4000K", "40K"),
	option("Output Level", "250 lm / sqft", "5W"),
	option("Output Level", "500 lm / sqft", "10W"),
	option("Environment Rating", "Wet", "67"),
]


def panel(cct, watts):
	name = f"LED-SNF-SW-O-{cct}K-{watts}W-3M-WH"
	return {"name": name, "item": name, "cct": f"{cct}00K"}


class SheetOfferCoverage(unittest.TestCase):
	def test_every_choice_reaching_one_panel_is_clean(self):
		specs = [panel(c, w) for c in (30, 40) for w in (5, 10)]
		result = offer_coverage(SW_OPTIONS, specs)
		self.assertEqual((result["combinations"], result["checked"], result["truncated"]), (4, 4, False))
		for key in (
			"duplicates",
			"missing_codes",
			"shared_codes",
			"multiple_defaults",
			"unmatched",
			"ambiguous",
		):
			self.assertEqual(result[key], [], key)
		self.assertEqual(result["unreachable_specs"], [])

	def test_gaps_and_strays_are_reported(self):
		specs = [panel(30, 5), panel(30, 10), panel(40, 10), panel(27, 10)]
		result = offer_coverage(SW_OPTIONS, specs)
		self.assertEqual(
			result["unmatched"],
			[{"CCT": "4000K", "Output Level": "250 lm / sqft", "Environment Rating": "Wet"}],
		)
		self.assertEqual(result["unreachable_specs"], ["LED-SNF-SW-O-27K-10W-3M-WH"])

	def test_rows_the_configurator_cannot_tell_apart(self):
		rows = [
			*SW_OPTIONS,
			option("CCT", "3000K", "30K"),
			option("Output Level", "750 lm / sqft", "10W"),
			option("Finish", "White", "", default=1),
			option("Finish", "Black", "BK", default=1),
		]
		result = offer_coverage(rows, [panel(30, 10)])
		self.assertEqual(result["duplicates"], [("CCT", "3000K")])
		self.assertEqual(result["missing_codes"], [("Finish", "White")])
		self.assertEqual(
			result["shared_codes"], [("Output Level", "10W", ["500 lm / sqft", "750 lm / sqft"])]
		)
		self.assertEqual(result["multiple_defaults"], [("Finish", ["White", "Black"])])

	def test_large_offers_are_checked_up_to_the_limit(self):
		rows = [option("CCT", f"{k}K", f"{k}K") for k in range(10)]
		rows += [option("Output Level", f"{w} lm", f"{w}W") for w in range(10)]
		result = offer_coverage(rows, [panel(30, 10)], limit=25)
		self.assertEqual((result["combinations"], result["checked"], result["truncated"]), (100, 25, True))
		self.assertEqual(len(result["unmatched"]), 25)
		self.assertEqual(result["unreachable_specs"], [], "not judged from a partial check")


CABLES = {"JUMPER": Record(disabled=0, stock_uom="Ea"), "LEADER": Record(disabled=0, stock_uom="Nos")}


class SheetTemplateCheck(unittest.TestCase):
	def problems(self, template, specs, items, supplies=None):
		with load_service(ROOT + ".api.led_sheet_configurator") as (api, frappe):
			frappe.get_doc.side_effect = lambda doctype, name: specs[name]
			frappe.db.get_value.side_effect = lambda doctype, name, fields, as_dict=False: items.get(name)
			frappe.db.sql.return_value = []
			bundle = types.SimpleNamespace(
				supply_candidates=supplies or MagicMock(return_value=([DRIVER], {}))
			)
			with patch.object(api, "led_sheet_bundle", bundle):
				return api.template_offer_problems(template), bundle

	def spec(self, name, cct, **values):
		defaults = {
			"is_active": 1,
			"input_voltage": "24VDC",
			"input_protocol": "PWM",
			"sheet_width_ft": 1,
			"sheet_height_ft": 2,
			"sheet_area_sqft": 2,
			"total_sheet_watts": 10,
			"watts_per_sqft": 5,
		}
		return Record(name=name, item=name, cct=cct, **{**defaults, **values})

	def template(self, options, specs):
		return Record(
			name="led-snf-sw",
			jumper_cable_item="JUMPER",
			leader_cable_item="LEADER",
			allowed_specs=[Record(spec=name, is_active=1) for name in specs],
			allowed_options=[Record(is_active=1, msrp_adder=0, **row) for row in options],
		)

	def test_a_complete_template_has_nothing_to_report(self):
		specs = {
			p["name"]: self.spec(p["name"], p["cct"])
			for p in (panel(c, w) for c in (30, 40) for w in (5, 10))
		}
		(result, bundle) = self.problems(self.template(SW_OPTIONS, specs), specs, CABLES)
		self.assertEqual(result, {"errors": [], "warnings": []})
		self.assertEqual(bundle.supply_candidates.call_count, 4)

	def test_a_row_without_a_spec_offers_nothing(self):
		specs = {p["name"]: self.spec(p["name"], p["cct"]) for p in (panel(30, 5),)}
		template = self.template(
			[option("CCT", "3000K", "30K"), option("Output Level", "250 lm / sqft", "5W")], specs
		)
		template.allowed_specs.append(Record(spec=None, is_active=1))
		(result, _bundle) = self.problems(template, specs, CABLES)
		self.assertEqual(result, {"errors": [], "warnings": []})

	def test_problems_are_named(self):
		specs = {
			p["name"]: self.spec(p["name"], p["cct"], input_protocol=None)
			for p in (panel(30, 5), panel(30, 10), panel(40, 10))
		}
		specs["LED-SNF-SW-O-40K-10W-3M-WH"].update(total_sheet_watts=0, watts_per_sqft=0)
		options = [*SW_OPTIONS, option("CCT", "3000K", "30K")]
		items = {"JUMPER": Record(disabled=1, stock_uom="Ea"), "LEADER": Record(disabled=0, stock_uom="Foot")}
		supplies = MagicMock(side_effect=ValueError("No active 24VDC supply"))
		(result, _bundle) = self.problems(self.template(options, specs), specs, items, supplies)
		self.assertEqual(result["errors"], ["CCT 3000K is listed more than once among the active options."])
		warnings = "\n".join(result["warnings"])
		self.assertIn("No panel matches 4000K / 250 lm / sqft / Wet.", warnings)
		self.assertIn("Jumper cable Item JUMPER is disabled.", warnings)
		self.assertIn("Leader cable Item LEADER is stocked in Foot, not by the each.", warnings)
		self.assertIn("Panel LED-SNF-SW-O-40K-10W-3M-WH has no wattage.", warnings)
		self.assertIn("Panel LED-SNF-SW-O-30K-5W-3M-WH: No active 24VDC supply", warnings)
		self.assertIn(
			"No input protocol on LED-SNF-SW-O-30K-5W-3M-WH, LED-SNF-SW-O-30K-10W-3M-WH, so power supplies",
			warnings,
		)


class SheetTemplateValidate(unittest.TestCase):
	def run_check(self, problems, **flags):
		checker = (
			MagicMock(side_effect=problems)
			if isinstance(problems, Exception)
			else MagicMock(return_value=problems)
		)
		module_name = ROOT + ".doctype.ill_led_sheet_template.ill_led_sheet_template"
		document = types.SimpleNamespace(Document=object)
		extras = {
			"frappe.model": types.SimpleNamespace(document=document),
			"frappe.model.document": document,
			ROOT + ".template_link": types.SimpleNamespace(),
			ROOT + ".template_listing": types.SimpleNamespace(),
			ROOT + ".web_listing": types.SimpleNamespace(apply_product_status=lambda doc: None),
			ROOT + ".api.led_sheet_configurator": types.SimpleNamespace(template_offer_problems=checker),
		}
		with load_service(module_name, extras) as (module, frappe):
			frappe.flags.update(flags)
			frappe.log_error = MagicMock()
			doc = module.ilLLEDSheetTemplate()
			doc.name, doc.is_active = "led-snf-sw", 1
			doc._check_offer()
			return frappe, checker

	def test_errors_block_the_save_and_warnings_do_not(self):
		with self.assertRaisesRegex(ValueError, "listed more than once"):
			self.run_check({"errors": ["CCT 3000K is listed more than once"], "warnings": []})
		frappe, _checker = self.run_check({"errors": [], "warnings": ["No panel matches <b>4000K</b>"]})
		message = frappe.msgprint.call_args.args[0]
		self.assertEqual(message, "No panel matches &lt;b&gt;4000K&lt;/b&gt;")
		self.assertEqual(frappe.msgprint.call_args.kwargs["indicator"], "orange")
		frappe, _checker = self.run_check({"errors": [], "warnings": []})
		frappe.msgprint.assert_not_called()

	def test_a_check_that_cannot_run_is_logged_and_never_blocks_the_save(self):
		frappe, checker = self.run_check(LookupError("Driver spec missing"))
		checker.assert_called_once()
		frappe.log_error.assert_called_once()
		frappe.msgprint.assert_not_called()

	def test_migrations_and_imports_skip_the_check(self):
		for flag in ("in_install", "in_migrate", "in_import", "in_patch"):
			_frappe, checker = self.run_check({"errors": ["x"], "warnings": []}, **{flag: True})
			checker.assert_not_called()


if __name__ == "__main__":
	unittest.main()
