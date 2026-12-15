"""CAD catalog projection (draw-to-quote plan 1.3): drawing data only, never prices.

The records in ``tools/system_designer/fixtures/cad/catalog-records.json`` build the committed
``catalog.sample.json`` the AutoLISP tests and the ``ilq/2`` writer read. Regenerate after a deliberate
mapping change with ``python3 -B tests/portal_unit/test_cad_catalog.py --write``.
"""

import copy
import json
import sys
import types
import unittest
from pathlib import Path

from test_services import ROOT, Record, load_service

MODULE = ROOT + ".system_design.cad_catalog"
FIXTURES = Path(__file__).resolve().parents[2] / "tools/system_designer/fixtures/cad"
RECORDS = json.loads((FIXTURES / "catalog-records.json").read_text(encoding="utf-8"))


def records():
	return copy.deepcopy(RECORDS)


class CadCatalog(unittest.TestCase):
	def setUp(self):
		self.context = load_service(MODULE)
		self.module, _frappe = self.context.__enter__()
		self.payload = self.module.build_payload(records())
		self.templates = {row["code"]: row for row in self.payload["templates"]}

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def test_committed_sample_matches_the_mapping(self):
		expected = json.loads((FIXTURES / "catalog.sample.json").read_text(encoding="utf-8"))
		self.assertEqual(json.loads(json.dumps(self.payload)), expected)

	def test_no_price_cost_or_rank_anywhere(self):
		self.assertEqual(self.module.forbidden_keys(self.payload), set())
		text = json.dumps(self.payload)
		for word in ("msrp", "adder", "rank", "cost", "price"):
			self.assertNotIn(word, text.lower())

	def test_forbidden_keys_refuse_a_priced_style(self):
		data = records()
		data["styles"][0]["selections"]["unit_price"] = 10
		with self.assertRaisesRegex(ValueError, "unit_price"):
			self.module.build_payload(data)

	def test_tape_variants_carry_offering_overrides_in_inches(self):
		variants = {row["id"]: row for row in self.templates["led-hd-sw"]["variants"]}
		base = variants["TEST-HD-SW-24|OFF-1"]
		self.assertEqual(base["w_per_ft"], 4.4)
		self.assertEqual(base["cut_mm"], 50)
		self.assertEqual(base["cut_in"], 1.9685)
		self.assertEqual(base["max_run_single_ft"], 16.4)
		self.assertEqual(base["max_run_double_ft"], 32.8)
		self.assertEqual(base["reel_ft"], 16.4042)
		self.assertEqual(base["environment_rating"], "Dry")
		bright = variants["TEST-HD-SW-24|OFF-2"]
		self.assertEqual((bright["w_per_ft"], bright["cut_mm"]), (6.2, 100))
		self.assertEqual(variants["TEST-HD-SW-24-WET|OFF-3"]["environment_rating"], "Wet")
		self.assertEqual(self.templates["led-hd-sw"]["default_variant"], "TEST-HD-SW-24|OFF-1")

	def test_bend_radius_spec_first_then_half_the_template_diameter(self):
		variants = {row["id"]: row for row in self.templates["led-hd-sw"]["variants"]}
		self.assertNotIn("min_bend_radius_in", variants["TEST-HD-SW-24|OFF-1"])
		self.assertEqual(variants["TEST-HD-SW-24-WET|OFF-3"]["min_bend_radius_in"], 1)
		neon = self.templates["non-pnc-sw"]["variants"][0]
		self.assertEqual(neon["min_bend_radius_in"], 1.9685)
		self.assertEqual(neon["max_run_single_ft"], 32.8)  # voltage-drop fallback

	def test_free_cut_tape_has_no_cut_interval(self):
		variant = self.templates["cob-fc-sw"]["variants"][0]
		self.assertTrue(variant["free_cut"])
		self.assertNotIn("cut_in", variant)

	def test_linear_templates_carry_the_configurator_cascade(self):
		linear = self.payload["fixture_templates"][0]["linear"]
		combos = {(c["led_package"], c["environment"], c["cct"], c["lens"]): c["outputs"] for c in linear["combos"]}
		# 300 and 600 lm/ft tape behind a 90 % frosted lens deliver 270 and 540: the 250 and 500 levels.
		self.assertEqual(combos[("SW-2835", "Dry", "2700K", "Frosted")], [250, 500])
		# A 56 % white lens (stored as a percent) needs the same tape for lower levels.
		self.assertEqual(combos[("SW-2835", "Dry", "2700K", "White")], [150, 350])
		# Environment rows narrow the tape: only the Wet offering, in 3000K, builds a Wet fixture.
		self.assertEqual(combos[("SW-2835", "Wet", "3000K", "Frosted")], [250])
		self.assertNotIn(("SW-2835", "Wet", "2700K", "Frosted"), combos)
		# A Tunable White package offers its own CCTs; its generic-CCT offering builds each of them.
		self.assertEqual(combos[("TW-2835", "Dry", "3000K", "White")], [200])
		self.assertEqual([row["value"] for row in linear["environments"]], ["Dry", "Wet"])  # Damp inactive
		self.assertEqual(linear["environments"][0]["label"], "Dry Location")
		self.assertEqual([row["value"] for row in linear["ccts"]], ["2700K", "3000K"])
		self.assertEqual(
			[(row["value"], row["transmission_pct"]) for row in linear["lenses"]], [("Frosted", 90.0), ("White", 56.0)]
		)
		self.assertEqual(linear["finishes"][0], {"value": "BK", "label": "Black"})
		self.assertEqual(
			linear["defaults"],
			{"environment": "Dry", "lens": "Frosted", "mounting": "Surface", "finish": "BK", "feed_type": "Wire Leads"},
		)
		self.assertEqual([row["value"] for row in linear["feed_directions"]], ["Back", "End"])

	def test_one_strip_templates_carry_no_strip_keys(self):
		linear = self.payload["fixture_templates"][0]
		self.assertNotIn("tape_strips", linear)
		self.assertNotIn("strip_feed_mode", linear)
		for combo in linear["linear"]["combos"]:
			for tape in combo["tapes"]:
				self.assertNotIn("w_per_ft_circuit", tape)

	def two_strips(self, mode):
		data = records()
		data["fixture_templates"][0].update(tape_strip_count=2, tape_strip_feed_mode=mode)
		return self.module.build_payload(data)["fixture_templates"][0]

	def test_two_strip_templates_give_fixture_watts_and_the_circuit_watts(self):
		single = {
			(c["led_package"], c["environment"], c["cct"], c["lens"]): c
			for c in self.payload["fixture_templates"][0]["linear"]["combos"]
		}
		for mode, per_circuit in (("Separate Feeds", 1), ("Single Feed", 2)):
			template = self.two_strips(mode)
			self.assertEqual((template["tape_strips"], template["strip_feed_mode"]), (2, mode))
			for combo in template["linear"]["combos"]:
				one = single[(combo["led_package"], combo["environment"], combo["cct"], combo["lens"])]
				w = one["tapes"][0]["w_per_ft"]
				for tape in combo["tapes"]:
					self.assertEqual(tape["w_per_ft"], round(w * 2, 4))
					self.assertEqual(tape["w_per_ft_circuit"], round(w * per_circuit, 4))
					self.assertEqual(tape["max_run_vd_ft"], one["tapes"][0]["max_run_vd_ft"])

	def test_two_strips_deliver_twice_the_light(self):
		# 600 lm/ft tape behind White (56 %): one strip 336 -> 350; two strips 672 -> 500 (the top level).
		combos = {
			(c["led_package"], c["cct"], c["lens"], c["environment"]): c["outputs"]
			for c in self.two_strips("Separate Feeds")["linear"]["combos"]
		}
		self.assertIn(500, combos[("SW-2835", "2700K", "White", "Dry")])
		self.assertNotIn(150, combos[("SW-2835", "2700K", "White", "Dry")])

	def test_templates_load_the_strip_fields_only_where_the_site_has_them(self):
		fields = [
			"leader_allowance_mm_per_fixture",
			"tape_strip_count",
			"tape_strip_feed_mode",
			*self.module.META_FIELDS,
		]
		self.assertNotIn("tape_strip_count", self.module.META_FIELDS)
		with load_service(MODULE) as (module, frappe):
			frappe.db.has_column.side_effect = lambda doctype, field: field != "tape_strip_count"
			self.assertEqual(
				module._present(module.FIXTURE_TEMPLATE, fields),
				[field for field in fields if field != "tape_strip_count"],
			)

	def test_linear_template_without_buildable_tape_has_no_options(self):
		data = records()
		data["linear"]["tape_rows"]["ILL-RA01-SW"] = [{"tape_offering": "OFF-GONE"}]
		self.assertNotIn("linear", self.module.build_payload(data)["fixture_templates"][0])
		data = records()
		del data["linear"]
		self.assertNotIn("linear", self.module.build_payload(data)["fixture_templates"][0])

	def test_linear_fallbacks_follow_the_engine(self):
		data = records()
		linear = data["linear"]
		# No allowed environment, lens or mounting rows: every record is offered, as in the portal.
		linear["options"]["ILL-RA01-SW"] = [
			row for row in linear["options"]["ILL-RA01-SW"] if row["option_type"] not in ("Lens Appearance", "Mounting Method")
		]
		# A static package with its own CCT list meets the tape CCTs; inactive CCTs are left out.
		linear["led_packages"]["SW-2835"]["ccts"] = ["3000K", "2700K"]
		linear["ccts"][1]["is_active"] = 0
		options = self.module.build_payload(data)["fixture_templates"][0]["linear"]
		self.assertEqual([row["value"] for row in options["mountings"]], ["Surface", "Recessed"])
		self.assertEqual({c["cct"] for c in options["combos"] if c["led_package"] == "SW-2835"}, {"2700K"})
		self.assertNotIn("lens", options["defaults"])

	def test_options_are_active_ordered_and_defaulted(self):
		options = self.templates["led-hd-sw"]["options"]
		self.assertEqual([row["key"] for row in options], ["environment_rating", "cct", "output_level", "feed_type", "feed_direction"])
		cct = options[1]
		self.assertEqual(cct["values"], ["2700K", "3000K"])
		self.assertEqual(cct["default"], "3000K")
		self.assertEqual(options[2]["default"], "300 lm/ft")

	def test_neon_ip_rating_is_an_option_after_the_environment(self):
		options = self.templates["non-pnc-sw"]["options"]
		self.assertEqual([row["key"] for row in options], ["ip_rating", "cct", "output_level", "finish"])
		self.assertEqual((options[0]["values"], options[0]["default"]), (["IP67", "IP68"], "IP67"))
		self.assertEqual(self.module.OPTION_ORDER[:3], ["Environment Rating", "IP Rating", "CCT"])

	def test_profiles_fixture_and_kit_templates(self):
		profiles = {row["code"]: row for row in self.payload["profiles"]}
		self.assertEqual(profiles["CH-AZ01-SV"]["width_in"], 0.685)
		self.assertEqual(profiles["CH-AZ01-SV"]["stock_length_in"], 78.7402)
		self.assertFalse(profiles["CH-AZ01-SV"]["curve_capable"])
		self.assertEqual(profiles["CH-AZ01-SV"]["outline"]["body"][:2], [-0.342, 0])
		self.assertTrue(profiles["CH-RA01-BK"]["curve_capable"])
		self.assertNotIn("outline", profiles["CH-RA01-BK"])
		self.assertEqual(self.payload["kit_templates"][0]["profile"], "CH-AZ01-SV")
		self.assertEqual(self.payload["fixture_templates"][0]["max_assembled_in"], 98.4252)

	# --- Extrusion kits: the kit configurator's choices, offline (CAD catalog plan WP1, WP2) -------------

	def kit(self, code="KIT-AZ01"):
		return next(row for row in self.payload["kit_templates"] if row["code"] == code)

	def test_kit_offers_only_what_the_kit_configurator_resolves(self):
		kit = self.kit()["kit"]
		# White has a profile map but its endcap colour has no Feed-Through endcap: left out.
		self.assertEqual(
			[(row["value"], row["profile"], row["endcap_color"]) for row in kit["finishes"]],
			[("Anodized Silver", "CH-AZ01-SV", "SV"), ("Black", "CH-AZ01-BK", "BK")],
		)
		# Frosted has no lens map; White's 56 is a percentage.
		self.assertEqual(kit["lenses"], [{"value": "White", "label": "White", "transmission_pct": 56.0, "lens_spec": "LNS-AZ-WH"}])
		# Drywall needs no accessory and no map; Magnet Mount's option row is inactive.
		self.assertEqual(
			[(row["value"], row["no_accessory"]) for row in kit["mountings"]],
			[("Drywall Mud-In", True), ("Mounting Clip", False)],
		)
		self.assertEqual(kit["defaults"], {"finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"})
		self.assertEqual(kit["per_kit"], {"profiles": 1, "lenses": 1, "solid_endcaps": 2, "feed_endcaps": 2, "mounting_accessories": 6})

	def test_kit_lists_its_compatible_tapes_default_first_and_never_neon(self):
		kit = self.kit()["kit"]
		self.assertEqual(kit["tapes"], [{"family": "LED Tape", "template": "led-hd-sw", "default": True}, {"family": "COB Tape", "template": "cob-fc-sw"}])
		self.assertTrue(kit["tapes_verified"])

	def test_kit_without_a_compatibility_list_is_unverified(self):
		data = records()
		data["kits"]["tapes"] = {}
		kit = next(row for row in self.module.build_payload(data)["kit_templates"] if row["code"] == "KIT-AZ01")["kit"]
		self.assertNotIn("tapes", kit)
		self.assertFalse(kit["tapes_verified"])

	def test_a_compatible_tape_this_user_is_not_offered_is_left_out(self):
		data = records()
		data["tape_templates"] = [row for row in data["tape_templates"] if row["name"] != "cob-fc-sw"]
		kit = next(row for row in self.module.build_payload(data)["kit_templates"] if row["code"] == "KIT-AZ01")["kit"]
		self.assertEqual([row["template"] for row in kit["tapes"]], ["led-hd-sw"])

	def test_kit_without_a_complete_choice_is_listed_without_options(self):
		kit = self.kit("KIT-NO01")
		self.assertNotIn("kit", kit)  # no lens map, no mounting
		self.assertEqual(kit["stock_length_in"], 78.7402)
		self.assertIn(("Extrusion Kit", "KIT-NO01"), self.module.template_index(self.payload))

	def test_kit_without_a_profile_family_or_codes_cannot_build_a_part_number(self):
		data = records()
		data["kit_templates"][0]["default_profile_family"] = " "
		self.assertIsNone(self.module.kit_options(data["kit_templates"][0], data["kits"]))
		data = records()
		data["kits"]["codes"]["mounting_method"]["Mounting Clip"] = ""
		kit = self.module.kit_options(data["kit_templates"][0], data["kits"])
		self.assertEqual([row["value"] for row in kit["mountings"]], ["Drywall Mud-In"])

	def test_kit_with_no_options_listed_offers_every_mapped_attribute(self):
		data = records()
		data["kits"]["options"]["KIT-AZ01"] = []
		kit = self.module.kit_options(data["kit_templates"][0], data["kits"])
		self.assertEqual([row["value"] for row in kit["finishes"]], ["Anodized Silver", "Black"])
		self.assertEqual([row["value"] for row in kit["mountings"]], ["Drywall Mud-In", "Mounting Clip"])
		self.assertNotIn("defaults", kit)

	def test_kit_choices_match_the_kit_configurator_rules(self):
		"""Every (finish, lens, mounting) the catalog offers resolves the way ``validate_kit_configuration``
		resolves it (allowed values, profile map, endcap colour with Solid and Feed-Through, lens map,
		mounting map unless no accessory, attribute codes), and every other candidate does not."""
		data = records()
		kits = data["kits"]
		template = data["kit_templates"][0]

		def configurator_accepts(finish, lens, mounting):
			allowed = {}
			for row in kits["options"]["KIT-AZ01"]:
				if row.get("is_active"):
					key = {"Finish": "finish", "Lens Appearance": "lens_appearance", "Mounting Method": "mounting_method"}.get(row["option_type"])
					if key and row.get(key):
						allowed.setdefault(key, []).append(row[key])
			for key, value in (("finish", finish), ("lens_appearance", lens), ("mounting_method", mounting)):
				if allowed.get(key) and value not in allowed[key]:
					return False
				if not kits["codes"][key].get(value):
					return False
			if not any(row["finish"] == finish for row in kits["profile_maps"]["KIT-AZ01"]):
				return False
			if not any(row["lens_appearance"] == lens for row in kits["lens_maps"]["KIT-AZ01"]):
				return False
			color = kits["endcap_colors"].get(finish)
			types = {row["endcap_type"] for row in kits["endcap_maps"]["KIT-AZ01"] if row["endcap_color"] == color}
			if not color or not {"Solid", "Feed-Through"} <= types:
				return False
			if mounting not in kits["no_accessory"] and not any(
				row["mounting_method"] == mounting for row in kits["mounting_maps"]["KIT-AZ01"]
			):
				return False
			return True

		kit = self.module.kit_options(template, kits)
		offered = {
			(f["value"], lens["value"], m["value"]) for f in kit["finishes"] for lens in kit["lenses"] for m in kit["mountings"]
		}
		every = {
			(f, lens, m)
			for f in kits["attributes"]["finish"]
			for lens in kits["attributes"]["lens_appearance"]
			for m in kits["attributes"]["mounting_method"]
		}
		self.assertEqual(offered, {combo for combo in every if configurator_accepts(*combo)})

	def test_no_kit_option_adder_reaches_the_catalog(self):
		self.assertIn("msrp_adder", json.dumps(RECORDS["kits"]))
		self.assertEqual(self.module.forbidden_keys(self.payload), set())

	# --- Template metadata (WP6) ---------------------------------------------------------------------

	def test_tape_template_meta(self):
		hd = self.templates["led-hd-sw"]
		self.assertEqual(hd["feed_lengths"], [{"label": "2ft", "code": "2", "ft": 2.0}, {"label": "10ft", "code": "10", "ft": 10.0}])
		self.assertEqual(hd["compatible_psus"], ["PS-24V-96W", "PS-24V-60W"])
		self.assertEqual((hd["series"], hd["updated_on"], hd["min_length_in"]), ("HD", "2026-11-25", 1.9685))
		self.assertEqual(hd["top_bend_radius_in"], 0.3937)
		self.assertNotIn("max_length_in", hd)  # 0 means unset
		self.assertEqual(hd["spec_sheet_url"], "https://example.test/spec-sheets/led-hd-sw.pdf")

	def test_linear_and_kit_template_meta(self):
		linear = self.payload["fixture_templates"][0]
		self.assertEqual(linear["feed_lengths"], [{"label": "Custom", "code": "CUSTOM"}])
		self.assertEqual((linear["leader_allowance_in"], linear["max_length_in"]), (5.9055, 236.2205))
		kit = self.kit()
		self.assertEqual((kit["series"], kit["profile_family"], kit["lens_stock_length_in"]), ("Azurite", "AZ01", 78.7402))

	def test_profiles_carry_their_thermal_limit_and_environments(self):
		profiles = {row["code"]: row for row in self.payload["profiles"]}
		self.assertEqual(profiles["CH-AZ01-BK"]["max_w_per_ft"], 6)
		self.assertEqual(profiles["CH-AZ01-BK"]["environments"], ["Dry", "Damp"])
		self.assertNotIn("environments", profiles["CH-RA01-BK"])

	def test_features_are_listed_and_hashed(self):
		self.assertEqual(
			self.payload["features"],
			["ip_rating", "kit_options", "kit_tapes", "styles_scope", "tape_strips", "template_meta"],
		)
		self.assertNotIn("features", self.module.PER_USER_KEYS)

	def test_templates_stay_compact(self):
		"""The toolkit reads the whole catalog character by character in AutoLISP (CAD catalog plan WP8):
		a new field must not quietly double a template. The budgets sit well above today's sizes."""
		budgets = {"templates": 6000, "fixture_templates": 12000, "kit_templates": 3000, "profiles": 800}
		for section, budget in budgets.items():
			for row in self.payload[section]:
				with self.subTest(section=section, code=row["code"]):
					self.assertLess(len(json.dumps(row)), budget)

	def test_design_items_drop_ranks_and_keep_tags(self):
		driver = self.payload["drivers"][0]
		self.assertEqual(driver["code"], "PS-96-24")
		self.assertEqual((driver["outputs"], driver["per_output_w"], driver["class2"]), (1, 96, True))
		controls = {row["code"]: row for row in self.payload["controllers"]}
		decoder = controls["DMXD-PWM-5C-SF"]
		self.assertEqual((decoder["category"], decoder["kind"], decoder["dmx_footprint"]), ("dmx-decoder", "decoder", 5))
		self.assertTrue(decoder["receives_dmx"])
		self.assertEqual(controls["DMXC-TW-BK-WALL"]["ports"], [{"name": "DMX512", "direction": "out", "protocol": "DMX512"}])
		self.assertEqual(controls["PIX-4"]["max_data_length_ft"], 15)
		self.assertNotIn("receives_dmx", controls["PIX-4"])
		self.assertEqual(self.payload["wires"][0]["awg"], "18")

	def test_incomplete_controls_are_placeable_and_flagged(self):
		snapshot = {
			"items": [
				{
					"id": "ctl:PHAROS-TPS-5-B",
					"erpItemCode": "PHAROS-TPS-5-B",
					"model": "Pharos TPS 5",
					"category": "keypad",
					"specs": {
						"kind": "incomplete",
						"intendedKind": "controller",
						"missingFields": ["input_voltage_min", "terminal_max_awg"],
						"available": {
							"protocolIn": ["sACN"],
							"ports": [{"name": "Ethernet", "direction": "bidirectional", "protocol": "sACN"}],
						},
					},
				},
				{"id": "drv:X", "specs": {"kind": "incomplete", "intendedKind": "driver", "available": {}}},
			]
		}
		_drivers, controllers = self.module.design_items(snapshot)[:2]
		self.assertEqual(len(controllers), 1)
		row = controllers[0]
		self.assertEqual((row["code"], row["kind"], row["incomplete"]), ("PHAROS-TPS-5-B", "controller", True))
		self.assertEqual(row["missing"], ["input_voltage_min", "terminal_max_awg"])
		self.assertEqual(row["ports"][0]["protocol"], "sACN")
		complete = {item["code"]: item for item in self.payload["controllers"]}["DMXD-PWM-5C-SF"]
		self.assertNotIn("incomplete", complete)

	def test_hash_ignores_who_and_when(self):
		data = records()
		data["generated_at"] = "2027-01-01 00:00:00"
		data["styles"] = []
		self.assertEqual(self.module.build_payload(data)["hash"], self.payload["hash"])
		data["tapes"][0]["watts_per_foot"] = 4.5
		self.assertNotEqual(self.module.build_payload(data)["hash"], self.payload["hash"])

	def test_library_types_are_listed_per_user_outside_the_hash(self):
		self.assertNotIn("library_types", self.payload)
		data = records()
		kind = {
			"id": "FT-0002",
			"version": 3,
			"code": "P1",
			"description": "Pendant",
			"size_rule": "real",
			"symbol": {"entities": [{"kind": "circle", "c": [0, 0], "r": 2}]},
			"spec_sheet_url": "https://portal.test/api/method/x?name=FT-0002",
			"manufacturer_name": "Visual Comfort",
			"fixture_model_number": "KW 5021",
			"third_party_drive": "CC",
			"third_party_ma": 700,
		}
		data["library_types"] = [kind, {**kind, "id": "FT-0001", "code": "D1"}]
		payload = self.module.build_payload(data)
		self.assertEqual([row["code"] for row in payload["library_types"]], ["D1", "P1"])
		self.assertEqual(payload["hash"], self.payload["hash"])
		self.assertEqual(self.module.forbidden_keys(payload), set())

	def test_dimming_protocols_are_listed_for_iltype(self):
		self.assertNotIn("dimming_protocols", self.payload)
		data = records()
		data["dimming_protocols"] = ["Triac/ELV", "0-10V", "DALI", "0-10V", None]
		payload = self.module.build_payload(data)
		self.assertEqual(payload["dimming_protocols"], ["0-10V", "DALI", "Triac/ELV"])

	def test_settings_are_the_designer_ones_only(self):
		self.assertNotIn("terms_text", self.payload["settings"])
		self.assertEqual(self.payload["settings"]["plan_route_slack_pct"], 15.0)

	def test_minimum_toolkit_version_is_published_when_set(self):
		self.assertNotIn("min_toolkit_version", self.payload["settings"])
		data = records()
		data["min_toolkit_version"] = "0.5.0"
		self.assertEqual(self.module.build_payload(data)["settings"]["min_toolkit_version"], "0.5.0")

	def test_template_index(self):
		index = self.module.template_index(self.payload)
		self.assertIn(("LED Tape", "led-hd-sw"), index)
		self.assertIn(("Extrusion Kit", "KIT-AZ01"), index)
		self.assertIn(("Linear Fixture", "ILL-RA01-SW"), index)


class Styles(unittest.TestCase):
	"""Run styles from configuration presets, with their short drawing codes (CAD plan WP 1.2)."""

	def setUp(self):
		self.actor = Record(user="buyer@example.com", customer="CUST-A", is_internal=False)
		self.revalidated = []

		def revalidate(request):
			self.revalidated.append(request["template"])
			return (None, ["gone"]) if request["template"] == "gone" else (request, [])

		def is_cad_enabled(value):
			return value is None or bool(int(value))

		self.extras = {
			ROOT + ".portal.site_flags": types.SimpleNamespace(presets_enabled=lambda: True),
			ROOT + ".portal.access": types.SimpleNamespace(get_actor=lambda user=None: self.actor),
			ROOT + ".portal.presets": types.SimpleNamespace(revalidate=revalidate, is_cad_enabled=is_cad_enabled),
		}

	@staticmethod
	def preset(name, template="led-hd-sw", **values):
		request = {"family": "LED Tape", "template": template, "selections": {"cct": "2700K"}}
		values = {"shared_with_company": 0, **values}
		return Record(name=name, label=name, family="LED Tape", template=template, request_json=json.dumps(request),
			**values)

	def test_style_row_carries_the_code_only_when_set(self):
		with load_service(MODULE) as (module, _frappe):
			request = {"family": "LED Tape", "template": "led-hd-sw", "selections": {}}
			row = module.style_row(Record(name="P1", label="Cove", cad_code="HD27"), request)
			self.assertEqual(row["code"], "HD27")
			self.assertEqual(row["id"], "preset:P1")
			for empty in (None, ""):
				self.assertNotIn("code", module.style_row(Record(name="P1", label="Cove", cad_code=empty), request))
			self.assertNotIn("code", module.style_row(Record(name="P1", label="Cove"), request))

	def test_load_styles_skips_presets_switched_off_for_cad(self):
		with load_service(MODULE, self.extras) as (module, frappe):
			frappe.db.exists.return_value = True
			frappe.db.has_column.return_value = True
			own = [
				self.preset("ON", cad_code="HD27", cad_enabled=1),
				self.preset("OFF", cad_code="OFF", cad_enabled=0),
				self.preset("LEGACY", cad_enabled=None),
				self.preset("GONE", template="gone"),
			]
			shared = [self.preset("SHARED", shared_with_company=1, cad_enabled=1), self.preset("ON", cad_enabled=1)]
			frappe.get_all.side_effect = [own, shared, []]
			styles = {row["id"]: row for row in module.load_styles("buyer@example.com")}
			self.assertEqual(set(styles), {"preset:ON", "preset:LEGACY", "preset:SHARED"})
			self.assertEqual(styles["preset:ON"]["code"], "HD27")
			self.assertNotIn("code", styles["preset:LEGACY"])
			self.assertNotIn("OFF", self.revalidated, "switched-off presets are not even re-checked")
			fields = frappe.get_all.call_args_list[0].kwargs["fields"]
			self.assertIn("cad_code", fields)
			self.assertIn("cad_enabled", fields)
			self.assertEqual(module.forbidden_keys(list(styles.values())), set())

	def test_global_presets_reach_everyone_and_a_company_code_wins(self):
		with load_service(MODULE, self.extras) as (module, frappe):
			frappe.db.exists.return_value = True
			frappe.db.has_column.return_value = True
			own = [self.preset("ON", cad_code="COVE", cad_enabled=1)]
			everyone = [
				self.preset("G1", cad_code="COVE", cad_enabled=1, is_global=1),
				self.preset("G2", cad_code="LOBBY", cad_enabled=1, is_global=1),
				self.preset("ON", cad_code="COVE", cad_enabled=1, is_global=1),
			]
			frappe.get_all.side_effect = [own, [], everyone]
			styles = {row["id"]: row for row in module.load_styles("buyer@example.com")}
			self.assertEqual(frappe.get_all.call_args_list[2].kwargs["filters"], {"is_global": 1})
			self.assertEqual((styles["preset:G2"]["code"], styles["preset:G2"]["scope"]), ("LOBBY", "global"))
			self.assertNotIn("code", styles["preset:G1"], "their own COVE wins")
			self.assertEqual((styles["preset:ON"]["code"], styles["preset:ON"]["scope"]), ("COVE", "mine"))

	def test_a_kit_preset_style_carries_its_tape(self):
		with load_service(MODULE) as (module, _frappe):
			tape = {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "3000K"}}
			kit = {"family": "Extrusion Kit", "template": "KIT-AZ01", "selections": {"finish": "Black"}, "tape": tape}
			row = module.style_row(Record(name="P1", label="Cove kit", shared_with_company=1), kit)
			self.assertEqual((row["tape"], row["scope"]), (tape, "company"))
			plain = {"family": "LED Tape", "template": "led-hd-sw", "selections": {}, "tape": tape}
			self.assertNotIn("tape", module.style_row(Record(name="P2", label="Tape"), plain))

	def test_load_styles_before_the_migration_reads_no_cad_fields(self):
		with load_service(MODULE, self.extras) as (module, frappe):
			frappe.db.exists.return_value = True
			frappe.db.has_column.return_value = False
			frappe.get_all.side_effect = [[self.preset("P1")], []]
			styles = module.load_styles()
			self.assertEqual([row["id"] for row in styles], ["preset:P1"])
			self.assertNotIn("cad_code", frappe.get_all.call_args_list[0].kwargs["fields"])


def write():
	with load_service(MODULE) as (module, _frappe):
		payload = module.build_payload(records())
	(FIXTURES / "catalog.sample.json").write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")


class KitLoader(unittest.TestCase):
	"""``load_kits`` reads active maps with enabled Items, one query per map doctype."""

	def test_loader_rows_build_the_same_kit(self):
		kits = records()["kits"]
		disabled = {"EC-AZ-SV-F"}
		availability = types.SimpleNamespace(
			enabled_rows=lambda rows, field="item": [row for row in rows if row.get(field) not in disabled]
		)
		mounting = types.SimpleNamespace(methods_without_accessory=lambda methods=None: {"Drywall Mud-In"})
		extras = {ROOT + ".api.item_availability": availability, ROOT + ".api.mounting_accessory": mounting}
		maps = {
			"ilL-Rel-Kit-Profile-Map": "profile_maps",
			"ilL-Rel-Kit-Lens-Map": "lens_maps",
			"ilL-Rel-Kit-Mounting-Map": "mounting_maps",
			"ilL-Rel-Kit-Endcap-Map": "endcap_maps",
		}
		attributes = {
			"ilL-Attribute-Finish": "finish",
			"ilL-Attribute-Lens Appearance": "lens_appearance",
			"ilL-Attribute-Mounting Method": "mounting_method",
		}
		with load_service(MODULE, extras) as (module, frappe):

			def get_all(doctype, filters=None, fields=None, **kwargs):
				if doctype == "ilL-Child-Kit-Allowed-Option":
					return [Record({**row, "parent": "KIT-AZ01"}) for row in kits["options"]["KIT-AZ01"]]
				if doctype in maps:
					self.assertEqual((filters["is_active"], filters["kit_template"][1]), (1, ["KIT-AZ01"]))
					return [Record(row) for row in kits[maps[doctype]].get("KIT-AZ01", [])]
				if doctype == "ilL-Rel-Finish Endcap Color":
					return [Record(finish=finish, endcap_color=color) for finish, color in kits["endcap_colors"].items()]
				if doctype == "ilL-Attribute-Lens Appearance" and fields == ["name", "transmission"]:
					return [Record(name=name, transmission=value) for name, value in kits["transmissions"].items()]
				if doctype in attributes:
					key = attributes[doctype]
					return [Record(name=name, code=kits["codes"][key].get(name)) for name in kits["attributes"][key]]
				if doctype == "ilL-Child-Kit-Compatible-Tape":
					return [Record({**row, "parent": "KIT-AZ01"}) for row in kits["tapes"]["KIT-AZ01"]]
				raise AssertionError(doctype)

			frappe.get_all.side_effect = get_all
			frappe.db.has_column.return_value = True
			frappe.db.exists.return_value = True
			loaded = module.load_kits(["KIT-AZ01"])
			template = records()["kit_templates"][0]
			kit = module.kit_options(template, loaded, {"led-hd-sw": ("LED Tape", "led-hd-sw")})
		# Silver's feed-through endcap Item is disabled, so Silver drops out.
		self.assertEqual([row["value"] for row in kit["finishes"]], ["Black"])
		self.assertEqual([row["value"] for row in kit["mountings"]], ["Drywall Mud-In", "Mounting Clip"])
		self.assertEqual(kit["tapes"], [{"family": "LED Tape", "template": "led-hd-sw", "default": True}])
		self.assertEqual(loaded["no_accessory"], ["Drywall Mud-In"])

	def test_no_kits_reads_nothing(self):
		with load_service(MODULE) as (module, frappe):
			self.assertEqual(module.load_kits([]), {})
			frappe.get_all.assert_not_called()


class CadFilters(unittest.TestCase):
	"""Templates marked Exclude from CAD catalog stay out of every user's download (O3)."""

	def test_exclude_from_cad_filters_when_the_column_exists(self):
		listing = types.SimpleNamespace(template_filters=lambda staff=None, **filters: {**filters, "product_status": ["in", ["Active"]]})
		with load_service(MODULE, {ROOT + ".portal_listing": listing}) as (module, frappe):
			frappe.db.has_column.return_value = True
			filters = module.cad_filters(module.KIT_TEMPLATE, False)
			self.assertEqual(filters["exclude_from_cad"], ["!=", 1])
			self.assertEqual(filters["is_active"], 1)
			frappe.db.has_column.return_value = False
			self.assertNotIn("exclude_from_cad", module.cad_filters(module.KIT_TEMPLATE, False))

	def test_every_template_doctype_has_the_field(self):
		root = Path(__file__).resolve().parents[2] / "illumenate_lighting/illumenate_lighting/doctype"
		for name in ("ill_tape_neon_template", "ill_fixture_template", "ill_extrusion_kit_template"):
			doc = json.loads((root / name / f"{name}.json").read_text(encoding="utf-8"))
			field = next(item for item in doc["fields"] if item["fieldname"] == "exclude_from_cad")
			self.assertEqual((field["fieldtype"], field["default"]), ("Check", "0"))
			self.assertIn("exclude_from_cad", doc["field_order"])


class TemplateMeta(unittest.TestCase):
	def test_feed_lengths_keep_order_and_read_feet(self):
		with load_service(MODULE) as (module, _frappe):
			rows = [{"label": "Custom", "code": "X", "display_order": 3}, {"label": "5ft", "code": "5", "display_order": 1}, {"code": "0"}]
			self.assertEqual(
				module.feed_lengths(rows),
				[{"label": "0", "code": "0"}, {"label": "5ft", "code": "5", "ft": 5.0}, {"label": "Custom", "code": "X"}],
			)


class LinearLoader(unittest.TestCase):
	"""``load_linear`` reads the rows ``linear_options`` needs, dropping disabled and inactive tape."""

	def test_loader_rows_build_the_same_cascade(self):
		linear = records()["linear"]
		availability = types.SimpleNamespace(disabled_tape_offerings=lambda names: {"OFF-L2"})
		extras = {ROOT + ".api.item_availability": availability}
		with load_service(MODULE, extras) as (module, frappe):
			tape_rows = [{**row, "parent": "ILL-RA01-SW"} for row in linear["tape_rows"]["ILL-RA01-SW"]]
			option_rows = [{**row, "parent": "ILL-RA01-SW"} for row in linear["options"]["ILL-RA01-SW"]]

			def get_all(doctype, filters=None, fields=None, **kwargs):
				if doctype == "ilL-Child-Template-Allowed-Option":
					return [Record(row) for row in option_rows]
				if doctype == "ilL-Child-Template-Allowed-TapeOffering":
					return [Record(row) for row in tape_rows]
				if doctype == "ilL-Rel-Tape Offering":
					self.assertEqual(filters["is_active"], 1)
					return [Record(row) for name, row in linear["offerings"].items() if name in filters["name"][1]]
				if doctype == "ilL-Attribute-LED Package":
					return [Record(name=name, spectrum_type=row["spectrum_type"]) for name, row in linear["led_packages"].items()]
				if doctype == "ilL-Child-LED Package CCT":
					return [Record(parent="TW-2835", cct=cct) for cct in ("2700K", "3000K")]
				if doctype == "ilL-Attribute-Output Level":
					return [Record(row) for row in linear["output_levels"].values()]
				if doctype == "ilL-Attribute-CCT":
					return [Record(row) for row in linear["ccts"]]
				if doctype == "ilL-Attribute-Lens Appearance":
					return [Record(row) for row in linear["lenses"].values()]
				if doctype == "ilL-Attribute-Environment Rating":
					return [Record(row) for row in linear["environments"]]
				if doctype == "ilL-Attribute-Finish":
					return [Record(row) for row in linear["finishes"]]
				if doctype == "ilL-Attribute-Mounting Method":
					return [Record(row) for row in linear["mountings"]]
				if doctype == "ilL-Attribute-Power Feed Type":
					return [Record(row) for row in linear["feed_types"]]
				if doctype == "ilL-Attribute-Feed-Direction":
					return [Record(direction_name=name) for name in linear["feed_directions"]]
				if doctype == "ilL-Spec-LED Tape":
					return [
						Record(row)
						for name, row in linear["tape_specs"].items()
						if name in filters["name"][1]
					]
				if doctype == "ilL-Rel-Endcap-Map":
					self.assertEqual(filters["is_active"], 1)
					return [
						Record(fixture_template="ILL-RA01-SW", endcap_style="EC-FEED"),
						Record(fixture_template="ILL-RA01-SW", endcap_style="EC-SOLID"),
						Record(fixture_template="ILL-RA01-SW", endcap_style="EC-UNKNOWN"),
					]
				if doctype == "ilL-Attribute-Endcap Style":
					return [
						Record(name="EC-FEED", allowance_mm_per_side=6),
						Record(name="EC-SOLID", allowance_mm_per_side=4),
					]
				raise AssertionError(doctype)

			frappe.get_all.side_effect = get_all
			frappe.db.has_column.return_value = True
			frappe.db.exists.return_value = True
			loaded = module.load_linear(["ILL-RA01-SW"])
			self.assertEqual(loaded["endcap_allowance_mm"], {"ILL-RA01-SW": 4.0})  # the smallest mapped
			self.assertEqual(set(loaded["tape_specs"]), {"T-RA-24", "T-RA-24-WET", "T-RA-TW"})
			self.assertNotIn("OFF-L2", loaded["offerings"])  # its tape Item is disabled
			self.assertEqual(loaded["led_packages"]["TW-2835"]["ccts"], ["2700K", "3000K"])
			options = module.linear_options("ILL-RA01-SW", loaded)
		combos = {(c["led_package"], c["environment"], c["cct"], c["lens"]): c["outputs"] for c in options["combos"]}
		self.assertEqual(combos[("SW-2835", "Dry", "2700K", "Frosted")], [250])  # 600 lm/ft tape is disabled
		self.assertEqual(combos[("TW-2835", "Wet", "2700K", "White")], [200])

	def test_each_output_carries_the_tape_the_configurator_picks(self):
		with load_service(MODULE) as (module, _frappe):
			linear = records()["linear"]
			options = module.linear_options("ILL-RA01-SW", linear)
			tapes = {
				(c["environment"], c["cct"], c["lens"]): c["tapes"]
				for c in options["combos"]
				if c["led_package"] == "SW-2835"
			}
			# Dry 2700K Frosted: 300 lm/ft tape (OFF-L1) and 600 lm/ft (OFF-L2), each its own output.
			self.assertEqual(
				tapes[("Dry", "2700K", "Frosted")],
				[
					{"output": 250, "w_per_ft": 4.4, "cut_mm": 50.0, "max_run_vd_ft": 32.8},
					{"output": 500, "w_per_ft": 4.4, "cut_mm": 50.0, "max_run_vd_ft": 32.8},
				],
			)
			# The offering's W/ft override wins over its spec (OFF-L3).
			self.assertEqual({tape["w_per_ft"] for tape in tapes[("Wet", "3000K", "Frosted")]}, {3.2})
			# Two tapes rounding to one output: the closest delivered output wins, as the configurator picks.
			# 290 lm/ft behind Frosted (0.9) delivers 261, nearer 250 than OFF-L1's 270.
			linear["offerings"]["OFF-L4"] = {
				**linear["offerings"]["OFF-L1"],
				"name": "OFF-L4",
				"output_level": "290 lm/ft",
				"watts_per_ft_override": 5.0,
			}
			linear["output_levels"]["290 lm/ft"] = {"name": "290 lm/ft", "value": 290, "is_fixture_level": 0}
			linear["tape_rows"]["ILL-RA01-SW"].append(
				{"tape_offering": "OFF-L4", "environment_rating": "Dry", "lens_appearance": None}
			)
			picked = next(
				c
				for c in module.linear_options("ILL-RA01-SW", linear)["combos"]
				if (c["led_package"], c["environment"], c["cct"], c["lens"])
				== ("SW-2835", "Dry", "2700K", "Frosted")
			)
			self.assertEqual(picked["outputs"], [250, 500])
			self.assertEqual(picked["tapes"][0]["w_per_ft"], 5.0)
			# Without the spec there is nothing to hint, and the combination is still offered.
			linear["tape_specs"] = {}
			bare = module.linear_options("ILL-RA01-SW", linear)["combos"][0]
			self.assertNotIn("tapes", bare)

	def test_a_template_carries_its_endcap_allowance(self):
		with load_service(MODULE) as (module, _frappe):
			payload = module.build_payload(records())
		self.assertEqual(payload["fixture_templates"][0]["endcap_allowance_in"], round(4 / 25.4, 4))


if __name__ == "__main__":
	if "--write" in sys.argv:
		write()
	else:
		unittest.main()
