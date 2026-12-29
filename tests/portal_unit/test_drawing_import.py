"""Draw-to-quote plan 2.1-2.6: importing an AutoCAD ``ilq/2`` package into a schedule."""

import base64
import copy
import json
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

PACKAGES = Path(__file__).resolve().parents[2] / "tools/system_designer/fixtures/cad/packages"


def package(name="job-20-runs.json"):
	return json.loads((PACKAGES / "valid" / name).read_text(encoding="utf-8"))


def encode(value):
	return base64.b64encode(json.dumps(value).encode()).decode()


CONTROL_SPECS = {
	"DMXC-TW-BK-WALL": ("DMX Controller", [("DMX512", "DMX512"), ("BLE Mesh", "Bluetooth Mesh")]),
	"DMXD-PWM-5C-SF": ("DMX Decoder", [("DMX512", "DMX512"), ("PWM", "PWM")]),
}


class Line(Record):
	__setattr__ = dict.__setitem__

	def set(self, key, value):
		self[key] = value


class Schedule(Record):
	__setattr__ = dict.__setitem__

	def append(self, field, values):
		row = Line(values)
		self.setdefault(field, []).append(row)
		return row


class ImportHarness(unittest.TestCase):
	"""The Frappe boundary doubles every drawing import test runs against."""

	def setUp(self):
		self.enabled = True
		self.schedule = Schedule(name="S1", status="DRAFT", is_locked=0, modified="m-0", version=1, lines=[])
		self.schedule.save = MagicMock(side_effect=self._bump)
		self.versions = []
		self.schedule.create_new_version = MagicMock(side_effect=self._version)
		self.calls = []
		self.saves = []
		self.missing = {}
		self.problems = {}
		self.records = []
		self.counter = 0
		self.group_saves = []
		self.group_error = None
		# Refuses any build that includes supplies, as the configurators do when no driver fits.
		self.power_error = None
		self.groups_enabled = True
		self.template_names = {}
		self.saved_presets = []

		def schedule_context(name, write=False, lock=False):
			return self.versions[-1] if self.versions and name == self.versions[-1].name else self.schedule

		def calculate(family, selections, product_slug=None, template=None, segments=None):
			self.calls.append({"family": family, "template": template, "selections": selections, "segments": segments})
			if selections.get("group_request"):
				return self._group_preview(family, template, selections["group_request"])
			if self.power_error and selections.get("include_power_supply", True) and family != "Linear Fixture":
				return {"success": False, "validation": {"is_valid": False, "error": self.power_error}}
			if family == "Linear Fixture":
				total = sum(item["requested_length_mm"] for item in selections["segments"])
				return {
					"success": True,
					"validation": {
						"is_valid": True,
						"part_number": f"ILL-{template}",
						"computed": {
							"manufacturable_overall_length_mm": total - 10,
							"runs_count": 1,
							"total_watts": 20.0,
							"assembly_mode": "ASSEMBLED",
							"segments": [{"profile_cut_len_mm": total - 10}],
						},
						"msrp": 999,
					},
					"input_hash": "h",
				}
			missing = self.missing.get(template)
			if missing and not all(selections.get(key) for key in missing):
				return {"success": False, "validation": {"is_valid": False, "missing_fields": missing}}
			# Like the engine: LED Neon reads ``fixture_length_*``, tape and COB ``tape_length_*``.
			length_key = "fixture_length_value" if family == "LED Neon" else "tape_length_value"
			lengths = [float(item.get(length_key) or 0) for item in segments]
			if not all(lengths):
				return {
					"success": False,
					"validation": {"is_valid": False, "error": "Every segment needs a computed electrical run plan"},
				}
			total_in = sum(lengths)
			mm = total_in * 25.4
			snapped = (mm // 50) * 50
			runs = 2 if total_in > 231 else 1
			return {
				"success": True,
				"validation": {
					"is_valid": True,
					"part_number": f"TAPE-{template}",
					"computed": {
						"manufacturable_length_mm": snapped,
						"runs_count": runs,
						"runs": [{"run_len_mm": snapped / runs}] * runs,
						"max_run_ft_effective": 19.32,
						"total_watts": round(snapped / 304.8 * 4.4, 2),
						"segments": [{"manufacturable_length_mm": (length * 25.4 // 50) * 50} for length in lengths],
					},
					"pricing": {"msrp_unit": 10},
				},
				"input_hash": "h",
			}

		def save(schedule_name, family, selections, idempotency_key, expected_modified, line_key=None, line_idx=None, metadata=None, product_slug=None, template=None, segments=None, finder=None):
			doc = schedule_context(schedule_name)
			if str(expected_modified) != str(doc.modified):
				raise ValueError("The schedule changed; reload it before saving this configuration")
			self.saves.append({"family": family, "line_key": line_key, "metadata": metadata, "key": idempotency_key, "template": template})
			line = next((item for item in doc.lines if item.get("line_key") == line_key), None) if line_key else None
			if line is None:
				self.counter += 1
				line = doc.append("lines", {"line_key": f"LK{self.counter}"})
			request = {"family": family, "template": template, "selections": selections, "segments": json.loads(segments) if isinstance(segments, str) else segments}
			if selections.get("group_request"):
				self.group_saves.append(selections["group_request"])
				line.update(
					line_id=metadata["line_id"],
					location=metadata["location"],
					qty=metadata["qty"],
					manufacturer_type="ILLUMENATE",
					configured_group=f"GRP-{line['line_key']}",
					configured_tape_neon=None,
					group_part_number=f"GPN-{line['line_key']}",
					ill_item_code=f"GPN-{line['line_key']}",
					ill_configurator_request=json.dumps(request),
				)
				doc.lines[:] = [item for item in doc.lines if item.get("power_supply_for_line") != line["line_key"]]
				if selections["group_request"]["power"]["include_power_supply"]:
					doc.append("lines", {"line_key": f"PS-{line['line_key']}", "power_supply_for_line": line["line_key"], "manufacturer_type": "ACCESSORY"})
				doc.save()
				return {"success": True, "line_key": line["line_key"], "modified": doc.modified}
			line.update(
				line_id=metadata["line_id"],
				location=metadata["location"],
				qty=metadata["qty"],
				manufacturer_type="ILLUMENATE",
				configured_tape_neon=f"CTN-{line['line_key']}" if family != "Linear Fixture" else None,
				configured_fixture=f"CF-{line['line_key']}" if family == "Linear Fixture" else None,
				ill_item_code=f"PN-{line['line_key']}",
				ill_configurator_request=json.dumps(request),
			)
			if family == "LED Tape" and not line_key:
				doc.append("lines", {"line_key": f"PS-{line['line_key']}", "power_supply_for_line": line["line_key"], "manufacturer_type": "ACCESSORY"})
			doc.save()
			return {"success": True, "line_key": line["line_key"], "modified": doc.modified}

		def kit_save(schedule_name, selections, idempotency_key, expected_modified, line_key=None, line_idx=None, metadata=None, finder=None):
			doc = schedule_context(schedule_name)
			self.saves.append({"family": "Extrusion Kit", "line_key": line_key, "metadata": metadata, "key": idempotency_key})
			line = next((item for item in doc.lines if item.get("line_key") == line_key), None) if line_key else None
			if line is None:
				self.counter += 1
				line = doc.append("lines", {"line_key": f"LK{self.counter}"})
			line.update(line_id=metadata["line_id"], location=metadata["location"], qty=metadata["qty"], kit_template=selections["kit_template"], ill_item_code="KIT-" + selections["kit_template"])
			doc.save()
			return {"success": True, "line_key": line["line_key"], "modified": doc.modified}

		def append_line(schedule, line_data, is_sales_staff):
			row = schedule.append("lines", {})
			row.update({key: value for key, value in line_data.items() if value is not None})
			return None

		def template_problem(family, template):
			return self.problems.get(template)

		def record_doc(values):
			doc = Record(values)
			doc.flags = Record()
			doc.name = f"CADI-{len(self.records) + 1:05d}"
			doc.insert = MagicMock()
			doc.save = MagicMock()
			doc.db_set = MagicMock()
			doc.__class__ = type("Doc", (Record,), {"__setattr__": dict.__setitem__})
			self.records.append(doc)
			return doc

		self.extras = {
			ROOT + ".api.build_artifacts": types.SimpleNamespace(atomic_build=lambda function: function),
			ROOT + ".portal.configuration": types.SimpleNamespace(
				schedule_context=schedule_context,
				calculate=calculate,
				save=save,
				family_for_template=lambda family, template: family,
			),
			ROOT + ".portal.kit_configuration": types.SimpleNamespace(save=kit_save),
			ROOT + ".api.extrusion_kit_configurator": types.SimpleNamespace(
				validate_kit_configuration=lambda selections: {"is_valid": True, "part_number": "KIT-" + selections["kit_template"]}
			),
			ROOT + ".portal.presets": types.SimpleNamespace(
				FAMILY_DOCTYPES={"LED Tape": 1, "COB Tape": 1, "LED Neon": 1, "Linear Fixture": 1, "Extrusion Kit": 1},
				template_problem=template_problem,
				load=lambda name: self.presets.get(name) or {"request": None, "problems": ["not found"]},
				_template_name=lambda family, template: self.template_names.get(template, template),
				DOCTYPE="ilL-Configuration-Preset",
				CAD_CODE=__import__("re").compile(r"^[A-Z0-9][A-Z0-9-]{0,23}$"),
				GLOBAL="is_global",
				global_supported=lambda: True,
				save=self._save_preset,
				global_code_warnings=lambda doc: list(doc.get("warnings") or []),
			),
			ROOT + ".system_design.cad_access": types.SimpleNamespace(enabled_for=lambda user=None: self.enabled),
			ROOT + ".portal.staff": types.SimpleNamespace(allowed=lambda role: False),
			ROOT + ".portal.schedule_lines": types.SimpleNamespace(require_fresh=self._require_fresh),
			ROOT + ".portal.line_add": types.SimpleNamespace(append_line=append_line),
			ROOT + ".system_design.telemetry": types.SimpleNamespace(record=MagicMock()),
			ROOT + ".system_design.catalog": types.SimpleNamespace(
				SNAPSHOT_DOCTYPE="ilL-Design-Catalog-Snapshot", current_snapshot_hash=lambda: "0" * 63 + "1"
			),
			ROOT + ".system_design.dealer_data": types.SimpleNamespace(apply=lambda line, data: line.update(watts_each=data.get("watts_each"))),
			ROOT + ".api.portal": types.SimpleNamespace(
				orderable_item_problem=lambda code, staff=False: None if code in CONTROL_SPECS else "This Item is not active",
				is_power_supply_group=lambda group: False,
			),
			ROOT + ".system_design.readiness": types.SimpleNamespace(
				controller_category=lambda kind, dimming=None: {"DMX Decoder": "dmx-decoder", "DMX Controller": "dmx-controller"}.get(kind)
			),
			ROOT + ".portal.access": types.SimpleNamespace(get_actor=lambda user=None: self.actor),
			ROOT + ".portal.site_flags": types.SimpleNamespace(
				cad_min_versions=lambda: self.min_versions, fixture_groups_enabled=lambda: self.groups_enabled
			),
			ROOT + ".system_design.cad_catalog": types.SimpleNamespace(
				cad_catalog=lambda user=None: self.catalog,
				TAPE_OPTIONS={"Finish": ("finish", "finish", "Finish")},
				template_options=lambda rows: [{"key": "finish", "values": [row["finish"] for row in rows]}],
				load_kits=lambda names: {"names": names},
				kit_options=lambda template, kits: {
					"finishes": [{"value": "Black"}, {"value": "Anodized Silver"}],
					"lenses": [{"value": "White"}],
					"mountings": [{"value": "Mounting Clip"}],
				},
			),
		}
		self.catalog = None
		self.presets = {
			"PRE-1": {
				"label": "HD 27K Dry",
				"request": {"family": "LED Tape", "template": "led-hd-sw", "selections": {"cct": "2700K"}},
				"problems": [],
			}
		}
		self.actor = types.SimpleNamespace(is_internal=False, customer="Dealer Co", user="dealer@example.com")
		self.min_versions = {}
		self.record_doc = record_doc

	def _save_preset(self, actor, label, request, shared_with_company=None, preset=None, cad_code=None, cad_enabled=None, is_global=None):
		if cad_code == "TAKEN":
			raise ValueError("Drawing code TAKEN is already used by another preset")
		self.saved_presets.append(
			{"label": label, "request": request, "shared": shared_with_company, "cad_code": cad_code, "global": is_global}
		)
		return Record(name=f"PRE-{len(self.saved_presets)}", label=label, cad_code=cad_code or None)

	def _group_preview(self, family, template, request):
		"""Shaped like ``fixture_group_configurator.preview``: members in the dealer's order, a power plan."""
		if self.group_error:
			return {"success": False, "is_valid": False, "error": self.group_error}
		if self.power_error and request["power"]["include_power_supply"]:
			return {"success": False, "is_valid": False, "error": self.power_error}
		runs, presentation = [], []
		for index, member in enumerate(request["members"], 1):
			total = sum(item["requested_length_mm"] for item in member["input"]["segments"])
			presentation.append({"member_key": f"M{index}", "label": member["label"], "member_id": member["member_id"]})
			runs.append(
				{
					"member_key": f"M{index}",
					"label": member["label"],
					"circuits": 1,
					"watts": 10.5,
					"segments": len(member["input"]["segments"]),
					"requested_length_mm": total,
					"leader_length_mm": 0,
					"manufactured_length_mm": total - 25.4,
				}
			)
		include = request["power"]["include_power_supply"]
		drivers = [{"driver_item": "PSU-96W", "qty": 1}] if include else []
		return {
			"success": True,
			"is_valid": True,
			"build": {"power_plan": {"status": "selected" if include else "excluded", "drivers": drivers}},
			"presentation": presentation,
			"runs": runs,
			"input_hash": "group-input",
			"config_hash": "group-config",
			"pricing": {"msrp_unit": 1234.5, "breakdown": []},
			"messages": [],
		}

	def _bump(self, *args, **kwargs):
		doc = self.versions[-1] if self.versions else self.schedule
		number = int(str(doc.modified).split("-")[1]) + 1
		doc.modified = f"m-{number}"

	def _version(self, version_notes=None):
		new = Schedule(name="S1-v2", status="DRAFT", is_locked=0, modified="m-0", version=2, lines=copy.deepcopy(self.schedule.lines))
		for line in new.lines:
			line.__class__ = Line
		new.save = MagicMock(side_effect=self._bump)
		self.versions.append(new)
		return new.name

	def _require_fresh(self, schedule, expected_modified=None):
		if expected_modified and str(expected_modified) != str(schedule.modified):
			raise ValueError("This schedule changed since you opened it.")

	@contextmanager
	def module(self):
		with load_service(ROOT + ".portal.drawing_import", self.extras) as (module, frappe):
			frappe.db.get_value.side_effect = self._get_value
			frappe.get_all.side_effect = self._get_all
			frappe.get_doc.side_effect = self.record_doc
			frappe.utils.date_diff = lambda a, b: 0
			self.frappe = frappe
			yield module

	def _get_value(self, doctype, name, field=None, *args, **kwargs):
		if doctype == "ilL-Spec-Controller":
			spec = CONTROL_SPECS.get(name["item"])
			return Record(name=name["item"], controller_type=spec[0], output_dimming=None) if spec else None
		if doctype == "Item" and name in CONTROL_SPECS:
			return Record(item_name=f"{name} control", item_group="Controls")
		if doctype == "ilL-Extrusion-Kit-Template":
			return 2000
		if doctype == "ilL-Design-Catalog-Snapshot":
			return "2026-11-20 09:00:00"
		if field == "config_hash":
			return "cfg-" + name
		return None

	def _get_all(self, doctype, **kwargs):
		if doctype == "ilL-Child-Controller-Port":
			spec = CONTROL_SPECS.get(kwargs["filters"]["parent"])
			return [Record(port_name=name, protocol=protocol) for name, protocol in spec[1]]
		return []

	def preview(self, value=None, **kwargs):
		with self.module() as module:
			return module.preview_drawing_import("S1", "job.ilq.json", encode(value or package()), **kwargs)

	def commit(self, value=None, **kwargs):
		with self.module() as module:
			kwargs.setdefault("expected_modified", (self.versions[-1] if self.versions else self.schedule).modified)
			return module.commit_drawing_import("S1", "job.ilq.json", encode(value or package()), **kwargs)



class DrawingImport(ImportHarness):
	# --- Preview -----------------------------------------------------------------------------

	def test_preview_plans_every_run_and_strips_prices(self):
		result = self.preview()
		self.assertTrue(result["success"])
		self.assertEqual(result["counts"]["ok"], 24)  # 20 runs, one other line, three controls
		self.assertEqual(result["counts"]["error"], 0)
		self.assertEqual(result["counts"]["add"], 24)
		self.assertNotIn("msrp", json.dumps(result))
		self.assertNotIn("pricing", json.dumps(result))
		self.schedule.save.assert_not_called()
		self.assertEqual(result["site"], {"rooms": 4, "cabinets": 2, "wire_paths": 22, "psus": 3})

	def test_tape_segments_are_inches_with_jumpers_and_feeds(self):
		self.preview()
		call = next(item for item in self.calls if item["template"] == "led-hd-sw" and len(item["segments"]) == 2)
		first, second = call["segments"]
		self.assertEqual(first["tape_length_value"], 48.25)
		self.assertEqual(first["tape_length_unit"], "in")
		self.assertEqual(first["start_feed_direction"], "End")
		self.assertEqual(first["start_lead_length_inches"], 60)
		self.assertEqual((first["end_type"], first["end_feed_length_inches"]), ("Jumper", 12))
		self.assertEqual(second["end_type"], "Endcap")
		self.assertNotIn("start_feed_direction", second)

	def test_linear_segments_are_millimetres_with_preset_defaults(self):
		self.preview()
		call = next(item for item in self.calls if item["family"] == "Linear Fixture")
		segment = call["selections"]["segments"][0]
		self.assertEqual(segment["requested_length_mm"], 3658)
		self.assertEqual(segment["start_power_feed_type"], "Wire Leads")
		self.assertEqual(segment["start_leader_cable_length_mm"], 1524)  # 60 in from CAD
		self.assertEqual(segment["end_type"], "Endcap")
		self.assertEqual(call["selections"]["fixture_template_code"], "ILL-RA01-SW")
		self.assertIsNone(call["segments"])

	def test_kit_runs_are_a_kit_line_plus_a_tape_build(self):
		result = self.preview()
		row = next(item for item in result["rows"] if item["id"] == "L5-02")
		parts = {entry["part"]: entry for entry in row["parts"]}
		self.assertEqual(parts["kit"]["qty"], 2)  # 120 in over 2000 mm sticks
		self.assertEqual(parts["kit"]["cad_run_id"], "L5-02.K")
		self.assertEqual(parts["tape"]["family"], "LED Tape")
		self.assertEqual(parts["tape"]["cad_run_id"], "L5-02")

	def test_server_lengths_and_splits_are_reported(self):
		result = self.preview()
		row = next(item for item in result["rows"] if item["id"] == "L1-02")
		self.assertEqual(row["drawn_length_in"], 132.5)
		self.assertEqual(row["server_length_in"], 131.89)
		self.assertTrue(any("cut to the nearest increment" in text for text in row["messages"]))
		long_run = next(item for item in result["rows"] if item["id"] == "L7-01")
		self.assertTrue(any("Splits into 2 runs" in text for text in long_run["messages"]))

	def test_open_option_needs_a_choice_then_the_choice_fixes_it(self):
		self.missing["non-pnc-sw"] = ["finish"]
		result = self.preview()
		row = next(item for item in result["rows"] if item["id"] == "L3-01")
		self.assertEqual(row["status"], "needs_choice")
		self.assertEqual(row["parts"][0]["missing"], ["finish"])
		result = self.preview(choices=json.dumps({"L3-01": {"finish": "White", "unit_price": 5}}))
		row = next(item for item in result["rows"] if item["id"] == "L3-01")
		self.assertEqual(row["status"], "ok")
		call = [item for item in self.calls if item["template"] == "non-pnc-sw"][-1]
		self.assertEqual(call["selections"]["finish"], "White")
		self.assertNotIn("unit_price", call["selections"])

	def test_template_no_longer_offered_is_an_error_row(self):
		self.problems["cob-sd-sw"] = "cob-sd-sw is no longer offered"
		result = self.preview()
		rows = [item for item in result["rows"] if item["template"] == "cob-sd-sw"]
		self.assertEqual({item["status"] for item in rows}, {"error"})
		self.assertEqual(result["counts"]["error"], 4)

	def test_price_keys_in_a_style_are_dropped(self):
		value = package("minimal.json")
		value["runs"][0]["style"]["selections"]["msrp_adder"] = 4
		result = self.preview(value)
		self.assertIn("msrp_adder", " ".join(result["rows"][0]["messages"]))
		self.assertNotIn("msrp_adder", self.calls[0]["selections"])

	def test_invalid_packages_and_files_are_refused(self):
		with self.module() as module:
			with self.assertRaisesRegex(ValueError, ".ilq.json"):
				module.preview_drawing_import("S1", "job.dwg", encode(package()))
			with self.assertRaisesRegex(ValueError, "not a valid drawing package"):
				module.preview_drawing_import("S1", "job.json", encode({"schema": "ilq/1"}))

	def test_dxf_uploads_go_through_dxf_ingest_with_their_options(self):
		seen = {}

		class DxfError(ValueError):
			pass

		def package_from_dxf(data, filename, options, report=None):
			seen.update(data=data, filename=filename, options=options)
			if report is not None:
				report["layers"] = [{"layer": "ILM-TAPE-led-hd-sw", "runs": 1}]
			return package("minimal.json")

		self.extras[ROOT + ".portal.dxf_ingest"] = types.SimpleNamespace(DxfError=DxfError, package_from_dxf=package_from_dxf)
		with self.module() as module:
			result = module.preview_drawing_import(
				"S1", "plan.dxf", base64.b64encode(b"0\nSECTION").decode(), options=json.dumps({"types": {"ILM-TAPE-x": "T1"}})
			)
		self.assertTrue(result["success"])
		self.assertEqual(seen["options"], {"types": {"ILM-TAPE-x": "T1"}})
		self.assertEqual(seen["data"], b"0\nSECTION")

	def test_flag_off_or_not_in_pilot_refuses(self):
		self.enabled = False
		with self.assertRaises(PermissionError):
			self.preview()

	def test_catalog_warning_when_the_drawing_used_an_unknown_snapshot(self):
		value = package("minimal.json")
		value["catalog"]["snapshot_hash"] = "f" * 64
		with self.module() as module:
			self.frappe.db.get_value.side_effect = lambda doctype, name, field=None, *a, **k: None if doctype == "ilL-Design-Catalog-Snapshot" else self._get_value(doctype, name, field)
			result = module.preview_drawing_import("S1", "min.json", encode(value))
		self.assertTrue(any("not one this server built" in text for text in result["warnings"]))

	# --- Commit ------------------------------------------------------------------------------

	def test_commit_adds_configured_lines_with_cad_ids_and_a_receipt(self):
		result = self.commit()
		self.assertTrue(result["success"], result)
		ids = {line.get("cad_run_id") for line in self.schedule.lines if line.get("cad_run_id")}
		self.assertIn("L1-01", ids)
		self.assertIn("L5-01.K", ids)
		self.assertIn("OTHER.X1", ids)
		self.assertEqual(len(self.saves), 22)  # 20 builds + 2 kits
		receipt = result["receipt"]
		self.assertEqual(receipt["schema"], "ilq-receipt/1")
		run = next(item for item in receipt["runs"] if item["id"] == "L1-01")
		self.assertTrue(run["line_key"].startswith("LK"))
		self.assertEqual(run["configured_doctype"], "ilL-Configured-Tape-Neon")
		self.assertEqual(run["config_hash"], "cfg-CTN-" + run["line_key"])
		self.assertEqual(run["part_number"], "PN-" + run["line_key"])
		kit = next(item for item in receipt["runs"] if item["id"] == "L5-01")
		self.assertEqual({part["part"] for part in kit["parts"]}, {"tape", "kit"})
		other = next(line for line in self.schedule.lines if line.get("cad_run_id") == "OTHER.X1")
		self.assertEqual((other["manufacturer_type"], other["qty"], other["watts_each"]), ("OTHER", 4, 12))
		record = self.records[-1]
		self.assertEqual(record["runs_added"], 24)
		self.assertTrue(record.flags.cad_import_service_write)
		site = json.loads(record["site_json"])
		self.assertEqual(site["schema"], "cad-site/1")
		line = site["lines"][run["line_key"]]
		self.assertEqual((line["room"], line["cabinet"], line["homeRunLengthFt"]), ("Kitchen", "CAB-1", 11.46))
		cabinet = next(item for item in site["cabinets"] if item["id"] == "CAB-1")
		self.assertEqual(cabinet["feedLengthFt"], 45)

	def test_controls_become_accessory_lines_and_seed_the_design(self):
		result = self.commit()
		self.assertTrue(result["success"], result)
		decoder = next(line for line in self.schedule.lines if line.get("cad_run_id") == "DEC-01")
		self.assertEqual((decoder["manufacturer_type"], decoder["accessory_item"], decoder["qty"]), ("ACCESSORY", "DMXD-PWM-5C-SF", 1))
		self.assertEqual(decoder["location"], "CAB-1")
		wall = next(line for line in self.schedule.lines if line.get("cad_run_id") == "CTL-01")
		self.assertEqual(wall["location"], "Living")
		self.assertEqual(result["receipt"]["controls"]["DEC-01"], decoder["line_key"])
		site = json.loads(self.records[-1]["site_json"])
		seed = site["controls"]["DEC-01"]
		self.assertEqual(seed["catalogId"], "ctl:DMXD-PWM-5C-SF")
		self.assertEqual(seed["category"], "dmx-decoder")
		self.assertEqual(seed["dmx"], {"universe": 1, "start_address": 1})
		self.assertEqual((seed["cabinet"], seed["controlFrom"], seed["lineKey"]), ("CAB-1", "CTL-01", decoder["line_key"]))
		zone = site["zones"][0]
		self.assertEqual((zone["method"], zone["control"]), ("DMX512", {"id": "CTL-01", "port": "DMX512"}))
		self.assertEqual(len(zone["lines"]), 3)

	def test_control_changes_update_in_place_and_removed_controls_need_confirmation(self):
		self.commit()
		key = next(line["line_key"] for line in self.schedule.lines if line.get("cad_run_id") == "DEC-02")
		value = package()
		value["controls"][2]["item_code"] = "DMXC-TW-BK-WALL"
		self.commit(value)
		changed = next(line for line in self.schedule.lines if line.get("cad_run_id") == "DEC-02")
		self.assertEqual((changed["line_key"], changed["accessory_item"]), (key, "DMXC-TW-BK-WALL"))
		value["controls"] = value["controls"][:2]
		result = self.commit(value)
		self.assertTrue(result["confirm_removals_required"])
		self.assertEqual([row["id"] for row in result["removals"]], ["DEC-02"])

	def test_unknown_control_or_port_is_an_error(self):
		value = package()
		value["controls"][0]["item_code"] = "NOT-A-CONTROL"
		result = self.preview(value)
		row = next(item for item in result["other_lines"] if item["id"] == "CTL-01")
		self.assertEqual(row["status"], "error")
		value = package()
		value["zones"][0]["control"]["port"] = "DMX OUT"
		result = self.preview(value)
		zone = next(item for item in result["other_lines"] if item["id"] == "ZN-1")
		self.assertIn("has no output DMX OUT", zone["messages"][0])
		self.assertFalse(self.commit(value)["success"])

	def test_idempotency_keys_are_stable_per_package_and_run(self):
		self.commit()
		keys = [item["key"] for item in self.saves]
		self.assertEqual(len(keys), len(set(keys)))
		self.assertTrue(all(len(key) == 64 for key in keys))

	def test_unchanged_reimport_saves_nothing_and_changed_run_updates_in_place(self):
		self.commit()
		first = {line["cad_run_id"]: line["line_key"] for line in self.schedule.lines if line.get("cad_run_id")}
		self.saves.clear()
		self.commit()
		self.assertEqual(self.saves, [])
		value = package()
		value["drawing"]["rev"] = 2
		value["runs"][0]["segments"][0]["path_length_in"] = 100
		self.saves.clear()
		result = self.commit(value)
		self.assertTrue(result["success"], result)
		tape = [item for item in self.saves if item["family"] != "Extrusion Kit"]
		self.assertEqual(len(tape), 1)
		self.assertEqual(tape[0]["line_key"], first["L1-01"])

	def test_removed_run_needs_confirmation_and_takes_its_supply_line(self):
		self.commit()
		value = package()
		value["runs"] = [run for run in value["runs"] if run["id"] != "L1-01"]
		value["psus"] = [{**psu, "runs": [run for run in psu["runs"] if run != "L1-01"]} for psu in value["psus"]]
		value["wire_paths"] = [wire for wire in value["wire_paths"] if "L1-01" not in (wire["from"], wire["to"])]
		value["zones"] = [{**zone, "runs": [run for run in zone["runs"] if run != "L1-01"]} for zone in value["zones"]]
		key = next(line["line_key"] for line in self.schedule.lines if line.get("cad_run_id") == "L1-01")
		result = self.commit(value)
		self.assertFalse(result["success"])
		self.assertTrue(result["confirm_removals_required"])
		self.assertEqual(result["removals"][0]["id"], "L1-01")
		result = self.commit(value, confirm_removals="1")
		self.assertTrue(result["success"], result)
		keys = {line.get("line_key") for line in self.schedule.lines}
		self.assertNotIn(key, keys)
		self.assertFalse(any(line.get("power_supply_for_line") == key for line in self.schedule.lines))
		self.assertEqual(result["receipt"]["removed"], ["L1-01"])

	def test_other_line_reimport_keeps_its_line_key(self):
		self.commit()
		before = next(line for line in self.schedule.lines if line.get("cad_run_id") == "OTHER.X1")
		before.line_key = "OTHER-KEY"
		value = package()
		value["other_lines"][0]["qty"] = 6
		self.commit(value)
		after = [line for line in self.schedule.lines if line.get("cad_run_id") == "OTHER.X1"]
		self.assertEqual(len(after), 1)
		self.assertEqual((after[0]["line_key"], after[0]["qty"]), ("OTHER-KEY", 6))

	def test_errors_or_open_choices_refuse_the_whole_commit(self):
		self.problems["led-hd-sw"] = "led-hd-sw is no longer offered"
		result = self.commit()
		self.assertFalse(result["success"])
		self.assertEqual(self.saves, [])
		self.schedule.save.assert_not_called()

	def test_toolkit_errors_block_the_commit(self):
		value = package()
		value["check"]["errors"] = 2
		result = self.commit(value)
		self.assertFalse(result["success"])
		self.assertIn("ILCHECK", result["error"])

	def test_locked_schedule_imports_into_a_new_version_only_when_asked(self):
		self.schedule.status = "QUOTED"
		result = self.commit()
		self.assertFalse(result["success"])
		self.assertTrue(result["new_version_required"])
		self.schedule.create_new_version.assert_not_called()
		result = self.commit(new_version="1", expected_modified=self.schedule.modified)
		self.assertTrue(result["success"], result)
		self.assertEqual(result["schedule"], "S1-v2")
		self.assertEqual(self.schedule.lines, [])  # v1 untouched

	def test_plan_pdf_is_kept_and_added_to_the_current_design(self):
		uploads = []
		design = Record(name="SYSD-1")
		self.extras[ROOT + ".portal.file_validation"] = types.SimpleNamespace(
			validate_content=lambda name, data: {"mime_type": "application/pdf"} if data.startswith(b"%PDF") else (_ for _ in ()).throw(ValueError("not a PDF"))
		)
		self.extras[ROOT + ".system_design.designs"] = types.SimpleNamespace(current_design=lambda doc: design)
		self.extras[ROOT + ".system_design.deliverables"] = types.SimpleNamespace(
			upload_deliverable=lambda *args, **kwargs: uploads.append((args, kwargs)) or {"file_url": "/private/files/plan.pdf"}
		)
		self.extras[ROOT + ".system_design.errors"] = types.SimpleNamespace(DesignError=type("DesignError", (Exception,), {}))
		pdf = base64.b64encode(b"%PDF-1.7 plan").decode()
		result = self.commit(plan_pdf=pdf)
		self.assertTrue(result["success"], result)
		args, kwargs = uploads[0]
		self.assertEqual(args[:3], ("SYSD-1", "Plan PDF", "rev1"))
		self.assertEqual(kwargs["content"], b"%PDF-1.7 plan")
		self.assertEqual(self.records[1]["attached_to_field"], "plan_pdf")
		self.records[0].db_set.assert_called_once()
		with self.assertRaisesRegex(ValueError, "not a PDF"):
			self.commit(plan_pdf=base64.b64encode(b"GIF89a").decode())

	def test_stale_expected_modified_is_refused(self):
		with self.assertRaisesRegex(ValueError, "changed"):
			self.commit(expected_modified="m-99")


	# --- Phase 1: source, scale, versions, choices, on-behalf (implementation plan WP 1.1-1.10) -------

	def sheeted(self, statuses):
		value = package("minimal.json")
		value["source"] = {"tool": "autocad", "version": "0.5.0", "input": "ilq"}
		value["sheets"] = [{"id": f"P{index}", "scale": {"status": status}} for index, status in enumerate(statuses, 1)]
		run = value["runs"][0]
		run["sheet"] = f"P{len(statuses)}"
		return value

	def test_preview_reports_source_sheets_and_scale(self):
		result = self.preview(self.sheeted(["verified", "declared"]))
		self.assertEqual(result["source"]["tool"], "autocad")
		self.assertEqual(result["scale"], {"status": "declared"})
		self.assertEqual([sheet["used"] for sheet in result["sheets"]], [False, True])
		self.assertTrue(any("not calibrated" in text for text in result["warnings"]))
		self.assertNotIn("Scale not verified", json.dumps(result["rows"]))
		result = self.preview(self.sheeted(["unverified"]))
		self.assertEqual(result["scale"], {"status": "unverified"})
		self.assertIn("Scale not verified", result["rows"][0]["messages"])

	def test_old_packages_get_a_derived_source_and_declared_scale(self):
		result = self.preview(package("minimal.json"))
		self.assertEqual(result["source"]["tool"], "autocad")
		self.assertEqual(result["scale"]["status"], "declared")
		self.assertEqual(self.preview()["scale"]["status"], "verified")  # job-20-runs ran ILSCALE

	def test_preview_is_recorded_for_telemetry(self):
		with self.module() as module:
			module.preview_drawing_import("S1", "job.ilq.json", encode(package()))
		record = self.extras[ROOT + ".system_design.telemetry"].record
		event, schedule = record.call_args.args[:2]
		self.assertEqual((event, schedule), ("cad_preview", "S1"))
		self.assertEqual(record.call_args.kwargs["details"]["source_tool"], "autocad")

	def test_unreadable_files_are_recorded_then_refused(self):
		record = self.extras[ROOT + ".system_design.telemetry"].record
		with self.module() as module, self.assertRaises(Exception):
			module.preview_drawing_import("S1", "job.ilq.json", base64.b64encode(b"{").decode())
		self.assertEqual(record.call_args.args[0], "cad_preview_failed")

	def test_old_toolkit_versions_are_blocked_when_a_minimum_is_set(self):
		self.min_versions = {"autocad": "0.5.0"}
		result = self.preview()  # job-20-runs was written by 0.3.0
		self.assertTrue(any("0.5.0 or later" in text for text in result["blocking"]))
		self.assertFalse(self.commit()["success"])
		self.assertEqual(self.preview(self.sheeted(["verified"]))["blocking"], [])

	# --- LED Neon: the configurator needs an IP rating on every segment (CAD catalog plan WP0) ------

	def neon_package(self, selections=None):
		value = package()
		run = next(item for item in value["runs"] if item["id"] == "L3-01")
		run["style"]["selections"] = selections or {"cct": "2700K", "output_level": "200 lm/ft"}
		return value

	def neon_call(self):
		return [item for item in self.calls if item["template"] == "non-pnc-sw"][-1]

	def test_neon_segments_carry_the_style_ip_rating(self):
		result = self.preview()
		row = next(item for item in result["rows"] if item["id"] == "L3-01")
		self.assertEqual(row["status"], "ok")
		self.assertEqual([segment["ip_rating"] for segment in self.neon_call()["segments"]], ["IP67"])

	def test_neon_without_an_ip_rating_needs_a_choice_not_an_error(self):
		def get_all(doctype, **kwargs):
			if doctype == "ilL-Tape-Neon-Template":
				return [Record(name="TPL-PNC", template_code="non-pnc-sw")]
			return self._get_all(doctype, **kwargs)

		with self.module() as module:
			self.frappe.get_all.side_effect = get_all
			self.frappe.db.exists.return_value = False
			result = module.preview_drawing_import("S1", "job.ilq.json", encode(self.neon_package()))
		row = next(item for item in result["rows"] if item["id"] == "L3-01")
		self.assertEqual(row["status"], "needs_choice")
		self.assertEqual(row["parts"][0]["missing"], ["ip_rating"])
		self.assertFalse(any(item["template"] == "non-pnc-sw" for item in self.calls))
		group = next(item for item in result["choice_groups"] if item["template"] == "non-pnc-sw")
		self.assertEqual(group["keys"], [{"key": "ip_rating", "values": ["IP67", "IP68"]}])
		result = self.preview(self.neon_package(), choices=json.dumps({"L3-01": {"ip_rating": "IP68"}}))
		row = next(item for item in result["rows"] if item["id"] == "L3-01")
		self.assertEqual(row["status"], "ok")
		self.assertEqual(self.neon_call()["segments"][0]["ip_rating"], "IP68")

	def test_a_preset_segment_ip_rating_is_kept(self):
		with self.module() as module:
			run = copy.deepcopy(next(item for item in package()["runs"] if item["id"] == "L3-01"))
			run["style"]["segments"] = [{"ip_rating": "IP68", "unit_price": 3}]
			(_part, request), = module.requests_for(run)
		self.assertEqual(request["segments"][0]["ip_rating"], "IP68")
		self.assertNotIn("unit_price", request["segments"][0])

	def test_a_neon_run_sends_its_length_as_fixture_length(self):
		with self.module() as module:
			run = copy.deepcopy(next(item for item in package()["runs"] if item["id"] == "L3-01"))
			(_part, request), = module.requests_for(run)
		segment = request["segments"][0]
		self.assertEqual(request["family"], "LED Neon")
		self.assertEqual(segment["fixture_length_unit"], "in")
		self.assertEqual(segment["fixture_length_value"], round(float(run["segments"][0]["path_length_in"]), 4))
		self.assertNotIn("tape_length_value", segment)
		self.assertNotIn("tape_length_unit", segment)
		row = next(item for item in self.preview()["rows"] if item["id"] == "L3-01")
		self.assertEqual(row["status"], "ok", row["messages"])
		self.assertIn("fixture_length_value", self.neon_call()["segments"][0])

	def test_tape_and_cob_runs_keep_tape_length(self):
		with self.module() as module:
			run = copy.deepcopy(next(item for item in package()["runs"] if item["id"] == "L1-01"))
			(_part, request), = module.requests_for(run)
			cob = copy.deepcopy(run)
			cob["style"]["family"] = "COB Tape"
			(_part, cob_request), = module.requests_for(cob)
		for built in (request, cob_request):
			self.assertEqual(built["segments"][0]["tape_length_unit"], "in")
			self.assertIn("tape_length_value", built["segments"][0])
			self.assertNotIn("fixture_length_value", built["segments"][0])

	def test_tape_and_cob_segments_get_no_ip_rating(self):
		with self.module() as module:
			run = copy.deepcopy(next(item for item in package()["runs"] if item["id"] == "L1-01"))
			run["style"]["selections"]["ip_rating"] = "IP67"
			(_part, request), = module.requests_for(run)
		self.assertNotIn("ip_rating", request["segments"][0])

	# --- Extrusion kits: open kit options are choices, kept apart from the tape's (CAD catalog WP4) ------

	def kit_package(self, selections):
		value = package()
		for run in value["runs"]:
			if run["style"]["family"] == "Extrusion Kit":
				run["style"]["selections"] = dict(selections)
		return value

	def test_a_kit_style_with_open_options_needs_kit_choices(self):
		def get_all(doctype, **kwargs):
			if doctype == "ilL-Extrusion-Kit-Template":
				return [Record(name="KIT-AZ01", default_profile_family="AZ01")]
			return self._get_all(doctype, **kwargs)

		with self.module() as module:
			self.frappe.get_all.side_effect = get_all
			result = module.preview_drawing_import("S1", "job.ilq.json", encode(self.kit_package({"finish": "Black"})))
		row = next(item for item in result["rows"] if item["id"] == "L5-01")
		self.assertEqual(row["status"], "needs_choice")
		kit = next(part for part in row["parts"] if part["part"] == "kit")
		self.assertEqual(kit["missing"], ["kit.lens_appearance", "kit.mounting_method"])
		group = next(item for item in result["choice_groups"] if item["family"] == "Extrusion Kit")
		self.assertEqual(
			group["keys"],
			[{"key": "kit.lens_appearance", "values": ["White"]}, {"key": "kit.mounting_method", "values": ["Mounting Clip"]}],
		)
		self.assertEqual(sorted(group["runs"]), ["L5-01", "L5-02"])

	def test_kit_choices_go_to_the_kit_and_tape_choices_to_the_tape(self):
		validated = []
		self.extras[ROOT + ".api.extrusion_kit_configurator"] = types.SimpleNamespace(
			validate_kit_configuration=lambda selections: validated.append(dict(selections))
			or {"is_valid": True, "part_number": "KIT-" + selections["kit_template"]}
		)
		choice = {"kit.lens_appearance": "White", "kit.mounting_method": "Mounting Clip", "finish": "Gold"}
		result = self.preview(
			self.kit_package({"finish": "Black"}), choices=json.dumps({"L5-01": choice, "L5-02": choice})
		)
		row = next(item for item in result["rows"] if item["id"] == "L5-01")
		self.assertEqual(row["status"], "ok", row["messages"])
		self.assertEqual(
			validated[-1],
			{"kit_template": "KIT-AZ01", "finish": "Black", "lens_appearance": "White", "mounting_method": "Mounting Clip"},
		)
		tape = [call for call in self.calls if call["segments"] and call["segments"][0].get("tape_length_value") == 78.75][-1]
		self.assertEqual(tape["selections"]["finish"], "Gold")
		self.assertFalse(any(key.startswith("kit.") for key in tape["selections"]))

	def test_a_kit_row_names_its_choices_and_tape(self):
		row = next(item for item in self.preview()["rows"] if item["id"] == "L5-01")
		self.assertEqual(row["style"], "KIT-AZ01 (Silver, Frosted, Surface) + led-hd-sw")

	def test_a_neon_tape_in_a_kit_carries_its_ip_rating(self):
		with self.module() as module:
			run = copy.deepcopy(next(item for item in package()["runs"] if item["id"] == "L5-01"))
			run["style"]["tape"] = {"family": "LED Neon", "template": "non-pnc-sw", "selections": {"ip_rating": "IP68"}}
			parts = dict(module.requests_for(run))
		self.assertEqual(parts["tape"]["segments"][0]["ip_rating"], "IP68")
		self.assertIn("fixture_length_value", parts["tape"]["segments"][0])
		self.assertNotIn("tape_length_value", parts["tape"]["segments"][0])

	# --- Styles drawn in CAD, saved as presets on import (CAD catalog plan WP5) ------------------------

	def test_preview_lists_the_styles_drawn_without_a_preset(self):
		result = self.preview()
		styles = {item["template"]: item for item in result["drawing_styles"]}
		kit = styles["KIT-AZ01"]
		self.assertEqual(kit["family"], "Extrusion Kit")
		self.assertEqual(kit["runs"], ["L5-01", "L5-02"])
		self.assertEqual(kit["label"], "KIT-AZ01 Silver Frosted + led-hd-sw 2700K 300 lm/ft")
		self.assertEqual(kit["cad_code"], "KIT-AZ01-SILVER-FROSTED")
		self.assertIsNone(kit["saved_as"])
		self.assertNotIn("request", kit)
		self.assertNotIn("RA01 27K Frosted Surface", [item["style"] for item in result["drawing_styles"]], "presets are not offered")
		self.assertEqual(len({item["cad_code"] for item in result["drawing_styles"]}), len(result["drawing_styles"]))

	def test_a_style_already_saved_as_a_preset_says_so(self):
		value = package()
		kit_style = next(run["style"] for run in value["runs"] if run["id"] == "L5-01")
		with self.module() as module:
			request = module.style_request(kit_style)

			def get_all(doctype, **kwargs):
				if doctype == "ilL-Configuration-Preset":
					return [Record(name="P9", label="Our kit", request_json=json.dumps({**request, "segments": [{"x": 1}]}))]
				return self._get_all(doctype, **kwargs)

			self.frappe.get_all.side_effect = get_all
			result = module.preview_drawing_import("S1", "job.ilq.json", encode(value))
		kit = next(item for item in result["drawing_styles"] if item["template"] == "KIT-AZ01")
		self.assertEqual(kit["saved_as"], "Our kit")

	def test_commit_saves_the_ticked_styles_and_the_receipt_names_them(self):
		key = next(item["key"] for item in self.preview()["drawing_styles"] if item["template"] == "KIT-AZ01")
		options = {
			"save_styles": [
				{"key": key, "label": "Cove kit", "cad_code": "COVE", "shared": 1},
				{"key": key, "label": "Taken", "cad_code": "TAKEN"},
				{"key": "gone", "label": "Gone"},
			]
		}
		result = self.commit(options=json.dumps(options))
		self.assertTrue(result["success"], result)
		[saved] = self.saved_presets
		self.assertEqual((saved["label"], saved["cad_code"], saved["shared"]), ("Cove kit", "COVE", "1"))
		self.assertEqual(saved["request"]["tape"]["template"], "led-hd-sw")
		self.assertEqual(saved["request"]["selections"]["finish"], "Silver")
		self.assertEqual(
			result["saved_styles"],
			[{"runs": ["L5-01", "L5-02"], "preset": "PRE-1", "label": "Cove kit", "cad_code": "COVE", "scope": "company"}],
		)
		self.assertEqual(result["receipt"]["styles"], result["saved_styles"])
		self.assertEqual(len(result["style_warnings"]), 2)
		self.assertIn("Taken was not saved", result["style_warnings"][0])
		self.frappe.db.rollback.assert_called_with(save_point="cad_style_1")

	def test_style_codes_and_labels(self):
		with self.module() as module:
			self.assertEqual(module.suggested_code("Cove 24V 4.4 W/ft"), "COVE-24V-4-4-W-FT")
			self.assertEqual(module.suggested_code("Cove", {"COVE", "COVE-2"}), "COVE-3")
			self.assertEqual(module.suggested_code("!!"), "STYLE")
			self.assertEqual(len(module.suggested_code("x" * 60, {"X" * 24})), 24)
			linear = {"family": "Linear Fixture", "template": "ILL-RA01-SW", "selections": {"cct_code": "2700K", "delivered_output_value": 350, "lens_appearance_code": "White"}}
			self.assertEqual(module.suggested_label(linear), "ILL-RA01-SW 2700K 350lm White")
			with self.assertRaises(ValueError):
				module._save_style_options({"save_styles": [{"label": "no key"}]})

	def test_choice_groups_collect_runs_waiting_on_the_same_keys(self):
		self.missing["led-hd-sw"] = ["finish"]

		def get_all(doctype, **kwargs):
			if doctype == "ilL-Tape-Neon-Template":
				return [Record(name="TPL-HD", template_code="led-hd-sw")]
			if doctype == "ilL-Child-Tape-Neon-Allowed-Option":
				return [Record(parent="TPL-HD", finish="White"), Record(parent="TPL-HD", finish="Black")]
			return self._get_all(doctype, **kwargs)

		with self.module() as module:
			self.frappe.get_all.side_effect = get_all
			result = module.preview_drawing_import("S1", "job.ilq.json", encode(package()))
		group = next(item for item in result["choice_groups"] if item["template"] == "led-hd-sw")
		self.assertEqual(group["keys"], [{"key": "finish", "values": ["White", "Black"]}])
		waiting = [row["id"] for row in result["rows"] if row["status"] == "needs_choice" and row["template"] == "led-hd-sw"]
		self.assertEqual(sorted(group["runs"]), sorted(waiting))
		self.assertGreater(len(group["runs"]), 1)

	def test_commit_records_source_scale_choices_and_on_behalf(self):
		self.actor = types.SimpleNamespace(is_internal=True, customer=None, user="staff@example.com")
		self.schedule.customer = "Dealer Co"
		self.missing["led-hd-sw"] = ["cct"]
		choices = {row: {"cct": "2700K"} for row in ("L1-01",)}
		result = self.commit(choices=json.dumps({run["id"]: {"cct": "2700K"} for run in package()["runs"]}))
		self.assertTrue(result["success"], result)
		record = self.records[-1]
		self.assertEqual((record["source_tool"], record["source_input"]), ("autocad", "ilq"))
		self.assertEqual(record["scale_status"], "verified")
		self.assertEqual((record["on_behalf"], record["on_behalf_customer"]), (1, "Dealer Co"))
		self.assertEqual(json.loads(record["choices_json"])["L1-01"], choices["L1-01"])
		details = self.extras[ROOT + ".system_design.telemetry"].record.call_args.kwargs["details"]
		self.assertTrue(details["on_behalf"])

	def test_dealers_importing_their_own_schedule_are_not_on_behalf(self):
		self.schedule.customer = "Dealer Co"
		self.assertTrue(self.commit()["success"])
		self.assertEqual(self.records[-1]["on_behalf"], 0)

	def test_unverified_scale_blocks_a_quote_until_confirmed(self):
		rows = [Record(name="CADI-00001", scale_status="unverified", scale_confirmed_by=None, ignored_count=0)]
		with self.module() as module:
			self.frappe.get_all.side_effect = lambda doctype, **kwargs: rows
			self.assertIn("CADI-00001", module.quote_blockers("S1")[0])
			rows[0]["scale_confirmed_by"] = "ae@illumenate.lighting"
			self.assertEqual(module.quote_blockers("S1"), [])
			rows[0].update(scale_status="declared", scale_confirmed_by=None)
			self.assertEqual(module.quote_blockers("S1"), [])
			rows.clear()
			self.assertEqual(module.quote_blockers("S1"), [])

	def test_scale_confirmation_needs_an_engineer_and_a_note(self):
		staff = types.SimpleNamespace(require=MagicMock(side_effect=PermissionError("staff only")))
		self.extras[ROOT + ".portal.staff"] = staff
		with self.module() as module:
			with self.assertRaises(PermissionError):
				module.confirm_drawing_scale("CADI-00001", "measured the 12 ft wall")
			staff.require.side_effect = None
			with self.assertRaisesRegex(ValueError, "at least 3"):
				module.confirm_drawing_scale("CADI-00001", "ok")
			result = module.confirm_drawing_scale("CADI-00001", "measured the 12 ft wall")
			self.assertTrue(result["success"])
			name, values = self.frappe.db.set_value.call_args.args[1:3]
			self.assertEqual(name, "CADI-00001")
			self.assertEqual(values["scale_note"], "measured the 12 ft wall")
		staff.require.assert_called_with("design_review")


	def test_server_checks_turn_toolkit_errors_into_error_rows(self):
		self.catalog = json.loads((PACKAGES.parent / "catalog.sample.json").read_text(encoding="utf-8"))
		value = package("minimal.json")
		value["runs"][0]["style"] = {"family": "LED Neon", "template": "non-pnc-sw", "selections": {"cct": "2700K", "ip_rating": "IP67", "output_level": "200 lm/ft"}}
		value["runs"][0]["segments"][0]["min_arc_radius_in"] = 1.0
		result = self.preview(value)
		row = result["rows"][0]
		self.assertEqual(row["status"], "error")
		self.assertTrue(any("minimum" in text for text in row["messages"]), row["messages"])
		self.assertFalse(self.commit(value)["success"])
		value["check"]["overrides"] = [{"code": "BEND_RADIUS", "ref": value["runs"][0]["id"], "note": "engineer approved the cove"}]
		self.assertEqual(self.preview(value)["rows"][0]["status"], "ok")


	# --- Custom styles (no template): mapped to a preset, else a line for ilLumenate to price ---------

	def custom_run(self, value):
		return next(run for run in value["runs"] if run["style"]["family"] == "Custom")

	def test_custom_runs_preview_as_lines_to_price_and_are_listed_for_mapping(self):
		result = self.preview(package("custom-style.json"))
		row = next(item for item in result["rows"] if item["id"] == "C1-01")
		self.assertEqual((row["status"], row["family"], row["action"]), ("ok", "CUSTOM", "add"))
		self.assertIn("(custom)", row["style"])
		self.assertEqual(result["custom_styles"], [{"code": "COVE-2216", "label": "Cove 24V 4.4 W/ft", "family": "LED Tape", "runs": 1, "mapped_to": None}])
		self.assertFalse(any(call["template"] == "COVE-2216" for call in self.calls))

	def test_unmapped_custom_runs_import_as_pending_lines_with_their_numbers(self):
		value = package("custom-style.json")
		result = self.commit(value)
		self.assertTrue(result["success"], result)
		line = next(item for item in self.schedule.lines if item.get("cad_run_id") == "C1-01")
		self.assertEqual((line["manufacturer_type"], line["product_type"], line["configuration_status"]), ("ILLUMENATE", "LED Tape", "Pending"))
		self.assertTrue(line["notes"].startswith("Custom drawing style Cove 24V 4.4 W/ft (COVE-2216)"))
		self.assertIn("part SAMPLE-2216", line["notes"])
		length_ft = sum(segment["path_length_in"] for segment in self.custom_run(value)["segments"]) / 12
		self.assertAlmostEqual(line["watts_each"], round(4.4 * length_ft, 2))
		self.assertEqual((line["input_voltage_v"], line["voltage_class"]), (24, "Low Voltage"))
		run = next(item for item in result["receipt"]["runs"] if item["id"] == "C1-01")
		self.assertEqual(run["line_key"], line["line_key"])
		self.assertEqual(json.loads(self.records[-1]["style_map_json"]), {})

	def test_other_family_custom_runs_are_other_manufacturer_lines(self):
		value = package("custom-style.json")
		self.custom_run(value)["style"]["custom"]["family"] = "Other"
		self.assertTrue(self.commit(value)["success"])
		line = next(item for item in self.schedule.lines if item.get("cad_run_id") == "C1-01")
		self.assertEqual((line["manufacturer_type"], line["manufacturer_name"], line["fixture_model_number"]), ("OTHER", "Cove 24V 4.4 W/ft", "SAMPLE-2216"))

	def test_mapped_custom_styles_are_built_from_the_preset(self):
		options = json.dumps({"style_map": {"COVE-2216": "PRE-1"}})
		result = self.preview(package("custom-style.json"), options=options)
		row = next(item for item in result["rows"] if item["id"] == "C1-01")
		self.assertEqual((row["family"], row["template"], row["status"]), ("LED Tape", "led-hd-sw", "ok"))
		self.assertIn("Mapped from custom style Cove 24V 4.4 W/ft", row["messages"])
		self.assertEqual(result["custom_styles"][0]["mapped_to"], "PRE-1")
		self.assertTrue(self.commit(package("custom-style.json"), options=options)["success"])
		self.assertEqual(json.loads(self.records[-1]["style_map_json"]), {"COVE-2216": "PRE-1"})

	def test_a_preset_that_cannot_be_used_is_an_error_not_a_silent_custom_line(self):
		options = json.dumps({"style_map": {"COVE-2216": "GONE"}})
		row = next(item for item in self.preview(package("custom-style.json"), options=options)["rows"] if item["id"] == "C1-01")
		self.assertEqual(row["status"], "error")
		self.assertIn("GONE", row["messages"][0])
		self.assertFalse(self.commit(package("custom-style.json"), options=options)["success"])

	def test_a_custom_run_later_mapped_replaces_its_custom_line(self):
		self.assertTrue(self.commit(package("custom-style.json"))["success"])
		custom_key = next(item for item in self.schedule.lines if item.get("cad_run_id") == "C1-01")["line_key"]
		options = json.dumps({"style_map": {"COVE-2216": "PRE-1"}})
		result = self.commit(package("custom-style.json"), options=options)
		self.assertFalse(result["success"])
		self.assertTrue(result.get("confirm_removals_required"))
		self.assertTrue(self.commit(package("custom-style.json"), options=options, confirm_removals=1)["success"])
		lines = [item for item in self.schedule.lines if item.get("cad_run_id") == "C1-01"]
		self.assertEqual(len(lines), 1)
		self.assertNotEqual(lines[0]["line_key"], custom_key)
		self.assertFalse(lines[0].get("notes", "").startswith("Custom drawing style"))

	def test_a_built_run_restyled_as_custom_replaces_its_build(self):
		options = json.dumps({"style_map": {"COVE-2216": "PRE-1"}})
		self.assertTrue(self.commit(package("custom-style.json"), options=options)["success"])
		built = next(item for item in self.schedule.lines if item.get("cad_run_id") == "C1-01")
		built["configured_tape_neon"] = "CTN-1"
		result = self.preview(package("custom-style.json"))
		self.assertTrue(any(row["line_key"] == built["line_key"] for row in result["removals"]))
		self.assertTrue(self.commit(package("custom-style.json"), confirm_removals=1)["success"])
		lines = [item for item in self.schedule.lines if item.get("cad_run_id") == "C1-01"]
		self.assertEqual(len(lines), 1)
		self.assertTrue(lines[0]["notes"].startswith("Custom drawing style"))
		self.assertEqual(self.preview(package("custom-style.json"))["counts"]["remove"], 0)

	# --- Multi-run groups ----------------------------------------------------------------------

	def group_row(self, result, group_id="G-01"):
		return next(row for row in result["rows"] if row["id"] == group_id)

	def test_neon_group_probe_and_members_use_the_neon_length(self):
		value = package("group-stack.json")
		value["runs"][0]["style"] = {
			"family": "LED Neon",
			"template": "non-pnc-sw",
			"selections": {"cct": "2700K", "ip_rating": "IP67", "output_level": "200 lm/ft"},
		}
		result = self.preview(value)
		row = self.group_row(result)
		self.assertEqual(row["status"], "ok", row["messages"])
		probe = next(call for call in self.calls if call["template"] == "non-pnc-sw" and call["segments"])
		self.assertEqual(probe["segments"][0]["fixture_length_value"], 96)
		self.assertNotIn("tape_length_value", probe["segments"][0])
		request = self.calls[-1]["selections"]["group_request"]
		self.assertEqual(request["family"], "LED Neon")
		segment = request["members"][0]["input"]["segments"][0]
		self.assertEqual(segment["requested_length_mm"], 2438.4)
		self.assertNotIn("fixture_length_value", segment)

	def test_stacked_run_previews_as_one_group_row_without_prices(self):
		result = self.preview(package("group-stack.json"))
		self.assertTrue(result["success"])
		self.assertEqual([row["id"] for row in result["rows"]], ["G-01"])
		row = self.group_row(result)
		self.assertEqual((row["status"], row["kind"], row["action"]), ("ok", "group", "add"))
		self.assertEqual([member["label"] for member in row["members"]], ["Shelf 1", "Shelf 2", "Shelf 3", "Shelf 4"])
		self.assertEqual({member["run"] for member in row["members"]}, {"T1-01"})
		self.assertEqual(row["members"][0]["drawn_length_in"], 96)
		self.assertEqual(row["members"][0]["server_length_in"], 95)
		self.assertEqual(row["drawn_length_in"], 384)
		self.assertEqual(row["supplies"], [{"item_code": "PSU-96W", "qty": 1}])
		self.assertIn("Not used by a group: feed_type", row["messages"])
		self.assertNotIn("msrp", json.dumps(result))
		self.assertNotIn("1234.5", json.dumps(result))
		self.assertEqual(result["counts"]["ok"], 1)
		request = self.calls[-1]["selections"]["group_request"]
		self.assertEqual(request["family"], "LED Tape")
		self.assertEqual(request["shared"], {"environment_rating": "Dry", "cct": "2700K", "output_level": "300 lm/ft"})
		self.assertEqual(
			request["power"],
			{
				"include_power_supply": True,
				"dimming_protocol_code": None,
				"override_max_run_ft": None,
				"separate_supply_line": True,
				"power_allocation": "grouped",
			},
		)
		self.assertEqual(len(request["members"]), 4)
		segment = request["members"][0]["input"]["segments"][0]
		self.assertEqual(segment["requested_length_mm"], 2438.4)
		self.assertNotIn("tape_length_value", segment)
		self.assertEqual(request["members"][2]["member_id"], "T1-01#3")
		# The first run alone was checked first, with the group's power choice.
		probe = self.calls[-2]
		self.assertEqual(probe["selections"]["include_power_supply"], True)

	def test_commit_saves_one_group_line_with_its_supply_and_a_receipt(self):
		result = self.commit(package("group-stack.json"))
		self.assertTrue(result["success"], result)
		self.assertEqual(len(self.saves), 1)
		self.assertEqual(self.saves[0]["metadata"], {"line_id": "T1", "location": "", "qty": 1})
		group_line = next(line for line in self.schedule.lines if line.get("cad_run_id") == "G-01")
		self.assertEqual(group_line["configured_group"], "GRP-" + group_line["line_key"])
		supply = [line for line in self.schedule.lines if line.get("power_supply_for_line") == group_line["line_key"]]
		self.assertEqual(len(supply), 1)
		receipt = result["receipt"]
		group = receipt["groups"][0]
		self.assertEqual((group["id"], group["line_key"]), ("G-01", group_line["line_key"]))
		self.assertEqual(group["configured_doctype"], "ilL-Configured-Group")
		self.assertEqual(group["config_hash"], "cfg-GRP-" + group_line["line_key"])
		self.assertEqual(group["part_number"], "GPN-" + group_line["line_key"])
		self.assertEqual(len(group["members"]), 4)
		self.assertEqual(group["supplies"], [{"item_code": "PSU-96W", "qty": 1}])
		run = receipt["runs"][0]
		self.assertEqual((run["id"], run["group"], run["copies"]), ("T1-01", "G-01", 4))
		self.assertEqual(run["line_key"], group_line["line_key"])
		self.assertEqual(run["cut_list_in"], [95, 95, 95, 95])
		record = self.records[-1]
		self.assertEqual(record["runs_added"], 1)
		site = json.loads(record["site_json"])
		entry = site["lines"][group_line["line_key"]]
		self.assertEqual(entry["groupRuns"], ["T1-01"])
		self.assertEqual((entry["room"], entry["homeRunLengthFt"]), ("Pantry", 20))
		self.assertEqual(set(site["lines"]), {group_line["line_key"]})

	def test_unchanged_group_is_skipped_and_a_new_count_updates_the_same_line(self):
		self.commit(package("group-stack.json"))
		key = next(line["line_key"] for line in self.schedule.lines if line.get("cad_run_id") == "G-01")
		self.saves.clear()
		result = self.preview(package("group-stack.json"))
		self.assertEqual(self.group_row(result)["action"], "unchanged")
		self.commit(package("group-stack.json"))
		self.assertEqual(self.saves, [])
		value = package("group-stack.json")
		value["runs"][0]["copies"] = 5
		result = self.commit(value)
		self.assertTrue(result["success"], result)
		self.assertEqual([save["line_key"] for save in self.saves], [key])
		self.assertEqual(len(self.group_saves[-1]["members"]), 5)
		lines = [line for line in self.schedule.lines if line.get("power_supply_for_line") == key]
		self.assertEqual(len(lines), 1)

	def test_gathered_runs_exclude_power_and_other_runs_stay_single_lines(self):
		result = self.preview(package("group-gather.json"))
		self.assertEqual([row["id"] for row in result["rows"]], ["T1-04", "G-01"])
		row = self.group_row(result)
		self.assertEqual([member["label"] for member in row["members"]], ["T1-01", "T1-02", "T1-03"])
		self.assertEqual(row["supplies"], [])
		request = self.calls[-1]["selections"]["group_request"]
		self.assertEqual(request["power"], {"include_power_supply": False, "dimming_protocol_code": None, "override_max_run_ft": None})
		result = self.commit(package("group-gather.json"))
		self.assertTrue(result["success"], result)
		self.assertEqual(
			sorted(line["cad_run_id"] for line in self.schedule.lines if line.get("cad_run_id")), ["G-01", "T1-04"]
		)
		key = next(line["line_key"] for line in self.schedule.lines if line.get("cad_run_id") == "G-01")
		self.assertFalse(any(line.get("power_supply_for_line") == key for line in self.schedule.lines))

	def test_group_problems_are_error_rows_that_refuse_the_commit(self):
		value = package("group-gather.json")
		value["runs"][1]["style"]["selections"]["cct"] = "3000K"
		value["runs"][2]["fixture_type"] = "T2"
		row = self.group_row(self.preview(value))
		self.assertEqual(row["status"], "error")
		self.assertIn("Runs in a group need one style; apply one with ILSTYLE", row["messages"])
		self.assertIn("Runs of Type T2 in a group of Type T1", row["messages"])
		self.assertFalse(self.commit(value)["success"])
		kit = package("group-gather.json")
		for run in kit["runs"]:
			run["style"] = {"family": "Extrusion Kit", "template": "KIT-1", "selections": {}, "tape": {"family": "LED Tape", "template": "led-hd-sw", "selections": {}}}
		self.assertIn("Extrusion Kit runs cannot be grouped", self.group_row(self.preview(kit))["messages"])

	def test_a_group_needs_catalog_styles_until_its_custom_style_is_mapped(self):
		custom = package("custom-style.json")["runs"][1]["style"]
		value = package("group-stack.json")
		for run in value["runs"]:
			run["style"] = json.loads(json.dumps(custom))
		row = self.group_row(self.preview(value))
		self.assertEqual(row["status"], "error")
		self.assertIn("A group's runs need a catalog style: build custom style Cove 24V 4.4 W/ft from a preset", row["messages"])
		self.assertFalse(self.commit(value)["success"])
		mapped = self.group_row(self.preview(value, options=json.dumps({"style_map": {"COVE-2216": "PRE-1"}})))
		self.assertNotIn("A group's runs need a catalog style", " ".join(mapped["messages"]))

	def test_groups_off_or_configurator_refusal_is_an_error_row(self):
		self.groups_enabled = False
		row = self.group_row(self.preview(package("group-stack.json")))
		self.assertEqual(row["status"], "error")
		self.assertIn("Multi-run groups are not enabled for this site", row["messages"])
		self.groups_enabled = True
		self.group_error = "Shelf 2: no compatible supply"
		row = self.group_row(self.preview(package("group-stack.json")))
		self.assertEqual((row["status"], row["messages"][-1]), ("error", "Shelf 2: no compatible supply"))

	def test_open_option_is_asked_once_for_the_whole_group(self):
		self.missing["led-hd-sw"] = ["finish"]
		result = self.preview(package("group-gather.json"))
		row = self.group_row(result)
		self.assertEqual(row["status"], "needs_choice")
		group = next(item for item in result["choice_groups"] if "G-01" in item["runs"])
		self.assertEqual(group["keys"][0]["key"], "finish")
		result = self.preview(package("group-gather.json"), choices=json.dumps({"G-01": {"finish": "White"}}))
		self.assertEqual(self.group_row(result)["status"], "ok")
		self.assertEqual(self.calls[-1]["selections"]["group_request"]["shared"]["finish"], "White")

	def test_a_run_moved_into_a_group_is_a_confirmed_removal(self):
		value = package("group-gather.json")
		single = {**value, "groups": []}
		self.assertTrue(self.commit(single)["success"])
		result = self.commit(value)
		self.assertTrue(result["confirm_removals_required"])
		removals = {row["id"]: row["messages"][0] for row in result["removals"]}
		self.assertEqual(set(removals), {"T1-01", "T1-02", "T1-03"})
		self.assertEqual(removals["T1-01"], "This run is now part of group G-01")
		result = self.commit(value, confirm_removals="1")
		self.assertTrue(result["success"], result)
		self.assertEqual(
			sorted(line["cad_run_id"] for line in self.schedule.lines if line.get("cad_run_id")), ["G-01", "T1-04"]
		)

	def test_a_tape_template_code_resolves_to_its_document_name(self):
		self.template_names["led-hd-sw"] = "LED-HD-SW-TEMPLATE"
		self.preview(package("group-stack.json"))
		request = self.calls[-1]
		self.assertEqual(request["template"], "LED-HD-SW-TEMPLATE")
		self.assertEqual(request["selections"]["group_request"]["template"], "LED-HD-SW-TEMPLATE")

	def test_server_issues_on_a_grouped_run_fail_its_group(self):
		with self.module() as module:
			rows = [{"id": "G-01", "kind": "group", "runs": ["T1-01"], "status": "ok", "action": "add", "messages": []}]
			saves = [{"run": {"id": "G-01"}}]
			issues = [{"code": "BEND_RADIUS", "ref": "T1-01", "severity": "error", "text": "Too tight"}]
			self.assertEqual(module.apply_checks({}, rows, [], issues, saves), [])
			self.assertEqual((rows[0]["status"], rows[0]["messages"]), ("error", ["Too tight"]))


class RunWatts(ImportHarness):
	"""Each run row carries the configurator's watts for its build, tape and linear alike."""

	def test_rows_carry_the_build_watts(self):
		result = self.preview()
		rows = [row for row in result["rows"] if row["status"] == "ok" and row.get("kind") != "group"]
		self.assertTrue(rows)
		for row in rows:
			build = next(entry for entry in row["parts"] if entry["part"] != "kit")
			self.assertEqual(row["watts"], build["watts"], row["id"])
		families = {row["family"]: row["watts"] for row in rows}
		self.assertEqual(families.get("Linear Fixture"), 20.0)
		self.assertGreater(families["LED Tape"], 0)


class BudgetImport(ImportHarness):
	"""A budget import quotes a drawing whose power and controls are not designed yet: it never stops on them."""

	BUDGET = json.dumps({"budget": 1})

	def row(self, result, row_id):
		return next(item for item in [*result["rows"], *result["other_lines"]] if item["id"] == row_id)

	def test_a_run_whose_supplies_cannot_be_planned_is_quoted_without_them(self):
		self.power_error = "No driver fits 300 W"
		full = self.preview()
		self.assertGreater(full["counts"]["error"], 0)
		self.assertFalse(full["budget"])
		self.assertFalse(self.commit()["success"])
		result = self.preview(options=self.BUDGET)
		self.assertTrue(result["budget"])
		self.assertEqual(result["counts"]["error"], 0)
		self.assertGreater(result["budget_runs"], 0)
		row = self.row(result, "L1-01")
		self.assertTrue(row["budget_power"])
		self.assertIn(
			"Budget: quoted without power supplies (No driver fits 300 W). Design power before the final quote.",
			row["messages"],
		)

	def test_a_budget_commit_saves_runs_without_supplies_and_is_marked_budget(self):
		self.power_error = "No driver fits 300 W"
		result = self.commit(options=self.BUDGET)
		self.assertTrue(result["success"], result)
		self.assertTrue(result["receipt"]["budget"])
		self.assertEqual(self.records[-1]["budget"], 1)
		tape = [call for call in self.calls if call["template"] == "led-hd-sw"]
		self.assertTrue(tape and tape[-1]["selections"]["include_power_supply"] is False)

	def test_a_run_that_plans_is_left_alone(self):
		result = self.preview(options=self.BUDGET)
		self.assertEqual(result["budget_runs"], 0)
		self.assertFalse(any(row.get("budget_power") for row in result["rows"]))
		self.assertTrue(self.commit(options=self.BUDGET)["success"])
		self.assertEqual(self.records[-1]["budget"], 1)
		self.assertNotIn("budget", self.commit()["receipt"])
		self.assertEqual(self.records[-1]["budget"], 0)

	def test_a_run_that_fails_for_another_reason_stays_an_error(self):
		self.problems["led-hd-sw"] = "Template led-hd-sw is discontinued"
		result = self.preview(options=self.BUDGET)
		row = self.row(result, "L1-01")
		self.assertEqual(row["status"], "error")
		self.assertNotIn("budget_power", row)
		self.assertFalse(self.commit(options=self.BUDGET)["success"])

	def test_a_group_whose_shared_supplies_cannot_be_planned_is_quoted_without_them(self):
		self.power_error = "13 circuits; a group holds at most 12"
		value = package("group-stack.json")
		row = next(item for item in self.preview(value)["rows"] if item.get("kind") == "group")
		self.assertEqual(row["status"], "error")
		result = self.preview(value, options=self.BUDGET)
		row = next(item for item in result["rows"] if item.get("kind") == "group")
		self.assertNotEqual(row["status"], "error")
		self.assertTrue(row["budget_power"])
		self.assertFalse(row["include_supplies"])
		self.assertIn(
			"Budget: quoted without power supplies (13 circuits; a group holds at most 12). Design power before the final quote.",
			row["messages"],
		)
		self.assertTrue(self.commit(value, options=self.BUDGET)["success"])
		self.assertFalse(self.group_saves[-1]["power"]["include_power_supply"])

	def test_design_check_errors_are_budget_warnings(self):
		with self.module() as module:
			issues = [
				{"code": "PROTOCOL_MISMATCH", "ref": "L1-01", "severity": "error", "text": "DMX run on a 0-10V port"},
				{"code": "BEND_RADIUS", "ref": "L1-02", "severity": "error", "text": "Too tight"},
				{"code": "WIRE_UNKNOWN_END", "ref": "W-1", "severity": "warning", "text": "Loose wire"},
			]
			deferred = module.deferred_for_budget(issues)
		self.assertEqual(
			[(issue["severity"], issue["text"]) for issue in deferred],
			[("warning", "Budget: DMX run on a 0-10V port"), ("error", "Too tight"), ("warning", "Loose wire")],
		)

	def test_budget_note_names_the_last_reason(self):
		with self.module() as module:
			self.assertEqual(
				module.budget_note(["Shared supplies: none", "No driver fits."]),
				"Budget: quoted without power supplies (No driver fits). Design power before the final quote.",
			)
			self.assertIn("(no supply fits)", module.budget_note([]))


class DrawnSupply(ImportHarness):
	"""A PSU drawn with ILPSU that names an Item is the schedule's supply for the runs it feeds."""

	DRIVER = types.MappingProxyType({"name": "DRV-1", "item": "PSU-100W", "max_wattage": 240, "max_wattage_per_output": 80, "usable_load_factor": 1, "outputs_count": 3, "independent_outputs_count": 3})

	def setUp(self):
		super().setUp()
		self.drivers = [dict(self.DRIVER)]
		self.extras[ROOT + ".api.portal"] = types.SimpleNamespace(
			orderable_item_problem=lambda code, staff=False: None if code in CONTROL_SPECS or code == "PSU-100W" else "This Item is not active",
			is_power_supply_group=lambda group: group == "Power Supplies",
		)
		controls_value, controls_all = self._get_value, self._get_all
		self._get_value = lambda doctype, name, field=None, *a, **k: (
			Record(item_name="PS 100W", item_group="Power Supplies")
			if doctype == "Item" and name == "PSU-100W"
			else controls_value(doctype, name, field, *a, **k)
		)
		self._get_all = lambda doctype, **k: (
			[Record(row) for row in self.drivers] if doctype == "ilL-Spec-Driver" else controls_all(doctype, **k)
		)

	def drawn(self, runs=("L1-01", "L1-02", "L1-03"), item="PSU-100W"):
		value = package()
		value["psus"][0].update(item_code=item, runs=list(runs))
		return value

	def supply_lines(self):
		return [line for line in self.schedule.lines if line.get("cad_run_id") == "PS-01"]

	def row(self, result, run_id):
		return next(item for item in [*result["rows"], *result["other_lines"]] if item["id"] == run_id)

	def test_runs_on_a_drawn_supply_are_built_without_supplies_of_their_own(self):
		result = self.preview(self.drawn())
		self.assertTrue(result["success"])
		for run_id in ("L1-01", "L1-02", "L1-03"):
			self.assertIn("Powered by drawn supply PS-01", self.row(result, run_id)["messages"])
		fed = [c for c in self.calls if c["template"] == "led-hd-sw" and c["selections"].get("include_power_supply") is False]
		self.assertEqual(len(fed), 3)
		other = next(c for c in self.calls if c["selections"].get("cct") and "include_power_supply" not in c["selections"])
		self.assertIsNotNone(other)

	def test_the_drawn_supply_is_one_accessory_line_not_one_per_run(self):
		result = self.commit(self.drawn())
		self.assertTrue(result["success"], result)
		(line,) = self.supply_lines()
		self.assertEqual((line["manufacturer_type"], line["accessory_item"], line["qty"]), ("ACCESSORY", "PSU-100W", 1))
		self.assertEqual((line["line_id"], line["location"]), ("PS-01", "Kitchen"))
		self.assertIn("L1-01, L1-02, L1-03", line["notes"])
		self.assertEqual(result["receipt"]["supplies"], {"PS-01": line["line_key"]})
		row = self.row(self.preview(self.drawn()), "PS-01")
		self.assertEqual((row["family"], row["status"], row["summary"]), ("SUPPLY", "ok", "PS 100W"))

	def test_a_kit_run_on_a_drawn_supply_keeps_its_kit_and_loses_only_the_tape_supply(self):
		self.preview(self.drawn(runs=("L5-02",)))
		tape = next(c for c in self.calls if c["selections"].get("include_power_supply") is False)
		self.assertEqual(tape["family"], "LED Tape")
		result = self.preview(self.drawn(runs=("L5-02",)))
		kit = next(item for item in result["rows"] if item["id"] == "L5-02")
		self.assertEqual({entry["part"] for entry in kit["parts"]}, {"tape", "kit"})

	def test_a_budget_import_sets_aside_a_drawn_supply_that_cannot_be_ordered(self):
		value = self.drawn(item="PSU-OLD")
		self.assertEqual(self.row(self.preview(value), "PS-01")["status"], "error")
		self.assertFalse(self.commit(value)["success"])
		options = json.dumps({"budget": True})
		result = self.preview(value, options=options)
		row = self.row(result, "PS-01")
		self.assertEqual(row["status"], "warning")
		self.assertIn("Budget: left off the quote; the runs it feeds are quoted with estimated supplies", row["messages"])
		self.assertNotIn("Powered by drawn supply PS-01", self.row(result, "L1-01")["messages"])
		self.assertTrue(self.commit(value, options=options)["success"])
		self.assertEqual(self.supply_lines(), [])

	def test_a_supply_too_small_for_its_runs_warns_but_still_imports(self):
		self.drivers = [{**self.DRIVER, "max_wattage": 30}]
		result = self.commit(self.drawn())
		self.assertTrue(result["success"], result)
		self.assertEqual(len(self.supply_lines()), 1)
		row = self.row(self.preview(self.drawn()), "PS-01")
		self.assertEqual(row["status"], "warning")
		self.assertTrue(any("rated 30.0 W usable" in text for text in row["messages"]))

	def test_a_supply_without_enough_outputs_warns(self):
		self.drivers = [{**self.DRIVER, "max_wattage_per_output": 5}]
		row = self.row(self.preview(self.drawn()), "PS-01")
		self.assertEqual(row["status"], "warning")
		self.assertTrue(any("outputs" in text for text in row["messages"]))

	def test_a_supply_the_catalog_has_no_spec_for_says_its_load_was_not_checked(self):
		self.drivers = []
		row = self.row(self.preview(self.drawn()), "PS-01")
		self.assertEqual(row["status"], "warning")
		self.assertTrue(any("no electrical spec" in text for text in row["messages"]))

	def test_a_psu_without_an_item_changes_nothing(self):
		result = self.preview(self.drawn(item=None))
		self.assertFalse(any(c["selections"].get("include_power_supply") is False for c in self.calls))
		self.assertNotIn("PS-01", [item["id"] for item in result["other_lines"]])

	def test_a_psu_whose_item_cannot_be_ordered_is_an_error_row(self):
		result = self.preview(self.drawn(item="PSU-GONE"))
		self.assertEqual(self.row(result, "PS-01")["status"], "error")
		self.assertFalse(self.commit(self.drawn(item="PSU-GONE"))["success"])

	def test_reimport_updates_the_supply_line_in_place_and_removal_is_confirmed(self):
		self.commit(self.drawn())
		key = self.supply_lines()[0]["line_key"]
		value = self.drawn(runs=("L1-01", "L1-02"))
		self.assertTrue(self.commit(value)["success"])
		self.assertEqual([line["line_key"] for line in self.supply_lines()], [key])
		self.assertIn("L1-01, L1-02", self.supply_lines()[0]["notes"])
		value["psus"][0]["item_code"] = None
		result = self.commit(value)
		self.assertTrue(result["confirm_removals_required"])
		self.assertIn("PS-01", [row["id"] for row in result["removals"]])

	def test_an_unchanged_reimport_leaves_the_supply_line_alone_and_its_type_stays_the_tag(self):
		self.commit(self.drawn())
		self.assertEqual(self.row(self.preview(self.drawn()), "PS-01")["action"], "unchanged")
		value = self.drawn()
		for run in value["runs"]:
			if run["id"] == "L1-01":
				run["fixture_type"] = "L9"
		self.assertTrue(self.commit(value)["success"])
		self.assertEqual(self.supply_lines()[0]["line_id"], "PS-01")

	def test_reimport_gives_a_supply_line_saved_with_its_runs_type_its_own_tag(self):
		self.commit(self.drawn())
		(line,) = self.supply_lines()
		line["line_id"] = "L1"
		self.assertEqual(self.row(self.preview(self.drawn()), "PS-01")["action"], "update")
		self.assertTrue(self.commit(self.drawn())["success"])
		(updated,) = self.supply_lines()
		self.assertEqual((updated["line_id"], updated["line_key"]), ("PS-01", line["line_key"]))

	def test_a_group_fed_entirely_by_a_drawn_supply_plans_none_of_its_own(self):
		value = package("group-gather.json")
		value["groups"][0]["power"] = {"include_supplies": True, "allocation": "grouped"}
		value["psus"] = [{"id": "PS-01", "item_code": "PSU-100W", "runs": ["T1-01", "T1-02", "T1-03"]}]
		result = self.preview(value)
		group = next(item for item in result["rows"] if item["id"] == "G-01")
		self.assertIn("Powered by drawn supply PS-01", group["messages"])
		self.assertFalse(self.calls[-1]["selections"]["group_request"]["power"]["include_power_supply"])
		self.assertEqual(self.row(result, "PS-01")["family"], "SUPPLY")

	def test_a_group_fed_only_in_part_keeps_its_automatic_supplies(self):
		value = package("group-gather.json")
		value["groups"][0]["power"] = {"include_supplies": True, "allocation": "grouped"}
		value["psus"] = [{"id": "PS-01", "item_code": "PSU-100W", "runs": ["T1-01", "T1-04"]}]
		result = self.preview(value)
		group = next(item for item in result["rows"] if item["id"] == "G-01")
		request = next(c for c in self.calls if "group_request" in c["selections"])["selections"]["group_request"]
		self.assertTrue(request["power"]["include_power_supply"])
		self.assertTrue(any("feeds only some of this group's runs" in text for text in group["messages"]))
		single = next(item for item in result["rows"] if item["id"] == "T1-04")
		self.assertIn("Powered by drawn supply PS-01", single["messages"])


class DrawnSupplyHelpers(unittest.TestCase):
	def setUp(self):
		from illumenate_lighting.illumenate_lighting.portal import drawn_supply

		self.drawn_supply = drawn_supply

	def test_only_psus_with_an_item_and_runs_are_drawn_supplies(self):
		package = {"psus": [{"id": "A", "item_code": "X", "runs": ["R1"]}, {"id": "B", "runs": ["R2"]}, {"id": "C", "item_code": "Y", "runs": []}]}
		self.assertEqual(list(self.drawn_supply.drawn_supplies(package)), ["A"])

	def test_a_run_on_two_supplies_takes_the_first(self):
		supplies = {"A": {"runs": ["R1", "R2"]}, "B": {"runs": ["R2", "R3"]}}
		covered, partial = self.drawn_supply.covered_runs({}, supplies)
		self.assertEqual(covered, {"R1": "A", "R2": "A", "R3": "B"})
		self.assertEqual(partial, {})

	def test_a_group_is_covered_only_when_every_member_is_fed(self):
		package = {"groups": [{"id": "G1", "runs": ["R1", "R2"]}, {"id": "G2", "runs": ["R3", "R4"]}]}
		supplies = {"A": {"runs": ["R1", "R2", "R3"]}}
		covered, partial = self.drawn_supply.covered_runs(package, supplies)
		self.assertEqual(covered, {"R1": "A", "R2": "A"})
		self.assertEqual(partial, {"G2": ["A"]})

	def test_group_members_of_two_groups_never_share_a_circuit_key(self):
		rows = [
			{"id": "G-01", "kind": "group", "members": [{"run": "A", "member_key": "M1", "watts": 10, "circuits": 1}]},
			{"id": "G-02", "kind": "group", "members": [{"run": "B", "member_key": "M1", "watts": 10, "circuits": 2}]},
			{"id": "R1", "parts": [{"part": "tape", "watts": 8, "runs_count": 1}, {"part": "kit"}]},
		]
		circuits = self.drawn_supply.circuits_by_supply(rows, {"A": "PS", "B": "PS", "R1": "PS"})["PS"]
		keys = [circuit["run_key"] for circuit in circuits]
		self.assertEqual(len(keys), len(set(keys)))
		self.assertEqual(sum(circuit["watts"] for circuit in circuits), 28)

	def test_loads_fit_when_circuits_share_outputs_and_fail_when_they_cannot(self):
		candidate = {"item_code": "X", "max_wattage": 100.0, "max_wattage_per_output": 40.0, "usable_load_factor": 1.0, "outputs_count": 2}
		small = [{"run_key": str(i), "watts": 15.0} for i in range(4)]
		self.assertEqual(self.drawn_supply.load_warnings("PS", candidate, small), [])
		self.assertTrue(self.drawn_supply.load_warnings("PS", candidate, [*small, {"run_key": "x", "watts": 50.0}]))
		self.assertTrue(self.drawn_supply.load_warnings("PS", candidate, [{"run_key": str(i), "watts": 30.0} for i in range(3)]))
		self.assertEqual(self.drawn_supply.load_warnings("PS", candidate, []), [])


class PureHelpers(unittest.TestCase):
	def setUp(self):
		self.context = load_service(ROOT + ".portal.drawing_import")
		self.module, _frappe = self.context.__enter__()

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def test_scale_summary_takes_the_worst_sheet_with_runs(self):
		value = package("minimal.json")
		self.assertEqual(self.module.scale_summary(value)["status"], "declared")
		value["drawing"]["scale_verified"] = True
		self.assertEqual(self.module.scale_summary(value)["status"], "verified")
		value["sheets"] = [{"id": "A", "scale": {"status": "unverified"}}, {"id": "B", "scale": {"status": "verified"}}]
		self.assertEqual(self.module.scale_summary(value)["status"], "unverified")
		value["runs"][0]["sheet"] = "B"
		self.assertEqual(self.module.scale_summary(value)["status"], "verified")

	def test_version_check(self):
		value = {"source": {"tool": "autocad", "version": "0.4.5"}}
		self.assertEqual(self.module.version_check(value, {}), ([], []))
		blocking, _warnings = self.module.version_check(value, {"autocad": "0.5.0"})
		self.assertEqual(len(blocking), 1)
		self.assertEqual(self.module.version_check(value, {"autocad": "0.4.5"}), ([], []))
		self.assertEqual(self.module.version_check(value, {"bluebeam": "9"}), ([], []))
		_blocking, warnings = self.module.version_check({"source": {"tool": "dxf", "version": "dxf-1"}}, {"dxf": "1"})
		self.assertEqual(len(warnings), 1)
		self.assertEqual(self.module.version_tuple("0.10.2"), (0, 10, 2))
		self.assertGreater(self.module.version_tuple("0.10.0"), self.module.version_tuple("0.9.9"))

	def test_diff_receipts(self):
		older = {"runs": [{"id": "A", "part_number": "P1", "server_length_in": 10}, {"id": "B", "part_number": "P2"}]}
		newer = {"runs": [{"id": "A", "part_number": "P1", "server_length_in": 12}, {"id": "C", "part_number": "P3"}]}
		diff = self.module.diff_receipts(older, newer)
		self.assertEqual([run["id"] for run in diff["added"]], ["C"])
		self.assertEqual([run["id"] for run in diff["removed"]], ["B"])
		self.assertEqual(diff["changed"], [{"id": "A", "changes": {"server_length_in": {"from": 10, "to": 12}}}])

	def test_kit_quantity_covers_the_run_with_whole_sticks(self):
		self.assertEqual(self.module.kit_quantity(78.74, 2000), 1)
		self.assertEqual(self.module.kit_quantity(78.75, 2000), 2)
		self.assertIsNone(self.module.kit_quantity(10, 0))

	def test_site_seed_uses_the_longest_low_voltage_path(self):
		value = package()
		seed = self.module.site_seed(value, {"L1-01": "K1"}, "CADI-1")
		self.assertEqual(seed["lines"]["K1"]["homeRunLengthFt"], 11.46)
		self.assertEqual(seed["rooms"][2], {"id": "Z-Bath", "name": "Primary Bath", "level": "L2", "envChoice": "damp"})
		self.assertEqual(set(seed["lines"]), {"K1"})

	def test_site_seed_gives_a_group_one_line_and_zones_list_it_once(self):
		value = package("group-gather.json")
		value["wire_paths"] = [
			{"id": "W-1", "from": "PS-01", "to": "T1-02", "kind": "lv", "path_length_in": 120},
			{"id": "W-2", "from": "PS-01", "to": "G-01", "kind": "lv", "path_length_in": 60},
		]
		value["zones"] = [{"id": "ZN-1", "name": "Z", "method": "none", "runs": ["T1-01", "T1-02", "T1-04"]}]
		seed = self.module.site_seed(value, {"G-01": "KG", "T1-04": "K4"}, "CADI-1")
		self.assertEqual(set(seed["lines"]), {"KG", "K4"})
		self.assertEqual(seed["lines"]["KG"]["groupRuns"], ["T1-01", "T1-02", "T1-03"])
		self.assertEqual((seed["lines"]["KG"]["runId"], seed["lines"]["KG"]["homeRunLengthFt"]), ("G-01", 10))
		self.assertEqual(seed["zones"][0]["lines"], ["KG", "K4"])

	def test_group_member_segments_are_millimetres_for_every_family(self):
		run = package("group-stack.json")["runs"][0]
		tape = self.module.group_member_segments(run, run["style"], "LED Neon")
		self.assertEqual(tape, [{"requested_length_mm": 2438.4, "end_type": "Endcap"}])
		linear = self.module.group_member_segments(run, run["style"], "Linear Fixture")
		self.assertEqual(linear[0]["requested_length_mm"], 2438)

	def test_group_member_segments_carry_a_neon_ip_rating(self):
		run = package("group-stack.json")["runs"][0]
		style = {**run["style"], "selections": {**(run["style"].get("selections") or {}), "ip_rating": "IP68"}}
		self.assertEqual(self.module.group_member_segments(run, style, "LED Neon")[0]["ip_rating"], "IP68")
		self.assertNotIn("ip_rating", self.module.group_member_segments(run, style, "LED Tape")[0])

	def test_group_members_number_stacked_copies(self):
		value = package("group-gather.json")
		value["runs"][0].update(copies=2, label="Shelf")
		runs = {run["id"]: run for run in value["runs"]}
		members = self.module.group_members(value["groups"][0], runs)
		self.assertEqual(
			[(label, member_id) for _run, _copy, label, member_id in members],
			[("Shelf 1", "T1-01#1"), ("Shelf 2", "T1-01#2"), ("T1-02", "T1-02#1"), ("T1-03", "T1-03#1")],
		)


class FixtureTypes(ImportHarness):
	"""ILTYPE fixture types: one OTHER line per type, counted from the placed fixtures (never priced)."""

	def setUp(self):
		super().setUp()
		self.library_rows = {
			"FT-0001": Record(
				name="FT-0001",
				code="P1",
				version=3,
				spec_sheet="/private/files/kw.pdf",
				spec_sheet_file="F-KW",
				spec_sheet_name="kw.pdf",
				spec_sheet_sha256="ab" * 32,
			)
		}
		self.attached = []
		self.library_saved = []
		self.finalized = []

		def library_file(row):
			if not row or not row.get("spec_sheet_file"):
				return None
			return {"name": row["spec_sheet_file"], "file_name": row["spec_sheet_name"], "file_url": row["spec_sheet"], "sha256": row["spec_sheet_sha256"]}

		def attach_primary(schedule_name, line, file, replace=True):
			if line.get("spec_sheet") and not replace:
				return False
			self.attached.append((schedule_name, line["line_key"], file["name"], replace))
			line.spec_sheet = file["file_url"]
			return True

		def save_from_drawing(kind, company, spec_file=None):
			self.library_saved.append((kind["code"], company, spec_file, kind.get("symbol")))
			return "FT-0100", 1

		def finalize_schedule_upload(file_id, schedule_name, source_schedule=None):
			self.finalized.append((file_id, schedule_name, source_schedule))
			return {"name": file_id, "file_name": "upload.pdf", "file_url": "/private/files/upload.pdf", "sha256": "cd" * 32}

		self.extras[ROOT + ".portal.fixture_types"] = types.SimpleNamespace(
			library_summary=lambda name, user=None: self.library_rows.get(name),
			library_file=library_file,
			attach_primary=attach_primary,
			line_spec_file=lambda schedule, line: {"name": "F-LINE", "file_name": "line.pdf", "file_url": line.get("spec_sheet"), "sha256": "ef" * 32},
			save_from_drawing=save_from_drawing,
			finalize_schedule_upload=finalize_schedule_upload,
		)

	def types_package(self):
		return package("fixture-types.json")

	def line(self, key):
		return next((line for line in self.schedule.lines if line.get("cad_run_id") == key), None)

	def options(self, **type_options):
		return json.dumps({"type_options": type_options})

	# --- Preview -----------------------------------------------------------------------------

	def test_preview_lists_one_row_per_type_counted_by_room(self):
		result = self.preview(self.types_package())
		rows = {row["code"]: row for row in result["fixture_types"]}
		self.assertEqual(list(rows), ["D1", "D1-EM", "P1"])
		d1 = rows["D1"]
		self.assertEqual((d1["id"], d1["family"], d1["count"], d1["action"]), ("OTHER.D1", "TYPE", 5, "add"))
		self.assertEqual(d1["rooms"], [{"room": "Kitchen", "count": 3}, {"room": "Dining", "count": 2}])
		self.assertEqual(d1["location"], "Kitchen (3), Dining (2)")
		self.assertEqual(d1["summary"], "DMF DRD2M10D1027")
		self.assertEqual(d1["spec_sheet"], {"state": "missing", "file_name": None})
		self.assertIsNone(d1["library"])
		self.assertEqual(rows["D1-EM"]["base"], "D1")
		self.assertEqual(rows["P1"]["library"], {"id": "FT-0001", "version": 2, "latest_version": 3, "code": "P1"})
		self.assertEqual(rows["P1"]["status"], "warning")
		self.assertEqual(rows["P1"]["spec_sheet"], {"state": "library", "file_name": "kw.pdf"})
		# 1 run, 1 other line and 3 types; warnings still import.
		self.assertEqual((result["counts"]["add"], result["counts"]["warning"], result["counts"]["error"]), (5, 1, 0))
		self.assertNotIn("price", json.dumps(result["fixture_types"]).lower())

	def test_dealer_data_and_length_problems_are_preview_errors_not_commit_failures(self):
		value = self.types_package()
		value["fixture_types"][0]["watts_each"] = 0
		value["fixture_types"][1]["input_voltage_v"] = 24  # 24 V is Low Voltage, not Line Voltage
		value["other_lines"][0].update(third_party_drive="CC")  # constant current without its mA
		result = self.preview(value)
		rows = {row["code"]: row for row in result["fixture_types"]}
		self.assertEqual(rows["D1"]["status"], "error")
		self.assertIn("Watts each must be more than 0 and at most 2000", rows["D1"]["messages"])
		self.assertIn("24 V is Low Voltage, not Line Voltage", rows["D1-EM"]["messages"])
		other = result["other_lines"][0]
		self.assertEqual(other["status"], "error")
		self.assertIn("Constant-current fixtures need a drive current in mA", other["messages"])
		self.assertEqual(result["counts"]["error"], 3)
		commit = self.commit(value)
		self.assertFalse(commit["success"])
		self.assertEqual(len(commit["fixture_types"]), 3)
		self.schedule.save.assert_not_called()

	def test_missing_model_is_an_error(self):
		value = self.types_package()
		del value["fixture_types"][1]["fixture_model_number"]
		row = self.preview(value)["fixture_types"][1]
		self.assertEqual(row["status"], "error")
		self.assertIn("Fixture type D1-EM has no model number", row["messages"])

	# --- Commit ------------------------------------------------------------------------------

	def test_commit_adds_one_other_line_per_type_with_its_count_and_receipt(self):
		result = self.commit(self.types_package())
		self.assertTrue(result["success"], result)
		d1 = self.line("OTHER.D1")
		self.assertEqual((d1["manufacturer_type"], d1["line_id"], d1["qty"]), ("OTHER", "D1", 5))
		self.assertEqual(d1["location"], "Kitchen (3), Dining (2)")
		self.assertEqual(d1["cad_type_code"], "D1")
		self.assertEqual((d1["trim_info"], d1["watts_each"]), ("Round open, white", 10.5))
		self.assertEqual(d1["notes"], "4 in recessed downlight\nIC rated\nSpec sheet: https://example.com/dmf-drd2.pdf")
		self.assertEqual(d1["cad_count_detail"], "Rooms: Kitchen 3, Dining 2\nMount 9 ft AFF: 3")
		variant = self.line("OTHER.D1-EM")
		self.assertTrue(variant["notes"].startswith("Variant of D1: Model DRD2M10D1027-EM, Watts each 12\n"))
		self.assertTrue(variant["notes"].endswith("90 minute battery"))
		p1 = self.line("OTHER.P1")
		self.assertEqual((p1["fixture_type_ref"], p1["fixture_type_version"]), ("FT-0001", 2))
		self.assertEqual(p1["cad_count_detail"], "Rooms: Dining 1\nLabels Over island: 1")
		self.assertEqual(self.attached, [("S1", p1["line_key"], "F-KW", False)])
		self.assertEqual(p1["spec_sheet"], "/private/files/kw.pdf")
		self.assertNotIn("Spec sheet:", p1.get("notes") or "")
		receipt = result["receipt"]
		self.assertEqual(receipt["fixture_types"], {"D1": d1["line_key"], "D1-EM": variant["line_key"], "P1": p1["line_key"]})
		self.assertEqual(receipt["fixture_counts"], {"D1": 5, "D1-EM": 1, "P1": 1})
		self.assertEqual(receipt["fixture_type_library"], {"P1": {"id": "FT-0001", "version": 2}})
		record = self.records[-1]
		self.assertEqual(json.loads(record["fixture_counts_json"]), {"D1": 5, "D1-EM": 1, "P1": 1})
		self.assertEqual(record["runs_added"], 5)
		details = self.extras[ROOT + ".system_design.telemetry"].record.call_args.kwargs["details"]
		self.assertEqual((details["fixture_types"], details["fixtures"], details["types_added"]), (3, 7, 3))

	def test_unchanged_drawing_reimport_writes_no_line(self):
		self.assertTrue(self.commit(self.types_package())["success"])
		saves = self.schedule.save.call_count
		self.attached.clear()
		result = self.preview(self.types_package())
		self.assertEqual({row["action"] for row in result["fixture_types"]}, {"unchanged"})
		self.assertEqual(result["other_lines"][0]["action"], "unchanged")
		self.assertTrue(self.commit(self.types_package())["success"])
		self.assertEqual(self.schedule.save.call_count, saves)
		self.assertEqual(self.attached, [])

	def test_present_fields_overwrite_absent_fields_stay_and_null_clears(self):
		self.commit(self.types_package())
		d1 = self.line("OTHER.D1")
		key = d1["line_key"]
		d1["lamp_info"] = "Portal lamp"
		value = self.types_package()
		kind = value["fixture_types"][0]
		kind["fixture_model_number"] = "DRD2M10D1030"
		del kind["lamp_info"]
		kind["trim_info"] = None
		value["fixtures"] = value["fixtures"][1:]  # one fewer: an update, not a removal
		row = next(item for item in self.preview(value)["fixture_types"] if item["code"] == "D1")
		self.assertEqual(row["action"], "update")
		changes = {change["field"]: change for change in row["changes"]}
		self.assertEqual((changes["fixture_model_number"]["line"], changes["fixture_model_number"]["drawing"]), ("DRD2M10D1027", "DRD2M10D1030"))
		self.assertEqual(changes["fixture_model_number"]["label"], "Model")
		self.assertIn("trim_info", changes)
		self.assertNotIn("lamp_info", changes)
		self.assertEqual(changes["qty"]["drawing"], 4)
		self.assertTrue(self.commit(value)["success"])
		d1 = self.line("OTHER.D1")
		self.assertEqual((d1["line_key"], d1["qty"], d1["fixture_model_number"]), (key, 4, "DRD2M10D1030"))
		self.assertIsNone(d1["trim_info"])
		self.assertEqual(d1["lamp_info"], "Portal lamp")
		self.assertEqual(d1["location"], "Dining (2), Kitchen (2)")

	def test_keep_portal_values_takes_only_the_count_rooms_and_detail(self):
		self.commit(self.types_package())
		value = self.types_package()
		value["fixture_types"][0]["fixture_model_number"] = "DRD2M10D1030"
		value["fixtures"].append({"id": "FX-0099", "type": "D1", "handle": "199", "room": "RM-2", "at": [1, 1]})
		options = self.options(D1={"keep_portal_values": True})
		row = next(item for item in self.preview(value, options=options)["fixture_types"] if item["code"] == "D1")
		self.assertTrue(row["keep_portal_values"])
		self.assertIn("fixture_model_number", {change["field"] for change in row["changes"]})
		self.assertTrue(self.commit(value, options=options)["success"])
		d1 = self.line("OTHER.D1")
		self.assertEqual((d1["fixture_model_number"], d1["qty"]), ("DRD2M10D1027", 6))
		self.assertEqual(d1["location"], "Dining (3), Kitchen (3)")  # a tie goes by name

	def test_a_renamed_type_finds_its_line_by_line_key(self):
		result = self.commit(self.types_package())
		key = result["receipt"]["fixture_types"]["D1"]
		value = self.types_package()
		value["fixture_types"][0].update(code="D9", line_key=key)
		value["fixture_types"][1]["base"] = "D9"
		for fixture in value["fixtures"]:
			if fixture["type"] == "D1":
				fixture["type"] = "D9"
		preview = self.preview(value)
		self.assertEqual(preview["removals"], [])
		row = next(item for item in preview["fixture_types"] if item["code"] == "D9")
		self.assertEqual((row["action"], row["line_key"]), ("update", key))
		self.assertTrue(any("Renamed from D1" in text for text in row["messages"]))
		result = self.commit(value)
		self.assertTrue(result["success"], result)
		line = next(line for line in self.schedule.lines if line.get("line_key") == key)
		self.assertEqual((line["line_id"], line["cad_run_id"], line["cad_type_code"]), ("D9", "OTHER.D9", "D9"))
		self.assertIsNone(self.line("OTHER.D1"))
		self.assertEqual(result["receipt"]["fixture_types"]["D9"], key)

	def test_an_other_line_later_drawn_as_a_type_keeps_its_line(self):
		value = package()
		self.commit(value)
		key = self.line("OTHER.X1")["line_key"]
		drawn = self.types_package()
		drawn["fixture_types"].append({"code": "X1", "manufacturer_name": "Acme Lighting", "fixture_model_number": "DL-4"})
		drawn["fixtures"].append({"id": "FX-0100", "type": "X1", "handle": "1FF", "room": "RM-1", "at": [0, 0]})
		drawn["other_lines"] = []
		self.assertTrue(self.commit(drawn, confirm_removals="1")["success"])
		line = self.line("OTHER.X1")
		self.assertEqual((line["line_key"], line["qty"], line["cad_type_code"]), (key, 1, "X1"))

	def test_a_type_gone_from_the_drawing_is_a_confirmed_removal(self):
		self.commit(self.types_package())
		value = self.types_package()
		value["fixture_types"] = value["fixture_types"][:2]
		value["fixtures"] = [fixture for fixture in value["fixtures"] if fixture["type"] != "P1"]
		result = self.commit(value)
		self.assertTrue(result["confirm_removals_required"])
		self.assertEqual([row["id"] for row in result["removals"]], ["OTHER.P1"])
		self.assertIn("Fixture type P1 is no longer in the drawing", result["removals"][0]["messages"])
		self.assertTrue(self.commit(value, confirm_removals="1")["success"])
		self.assertIsNone(self.line("OTHER.P1"))

	def test_uploaded_spec_sheet_is_attached_and_replaces_only_when_asked(self):
		options = self.options(D1={"spec_sheet_file_id": "FILE-UP"})
		row = next(item for item in self.preview(self.types_package(), options=options)["fixture_types"] if item["code"] == "D1")
		self.assertEqual(row["spec_sheet"]["state"], "line")
		self.assertTrue(self.commit(self.types_package(), options=options)["success"])
		d1 = self.line("OTHER.D1")
		self.assertEqual(self.finalized, [("FILE-UP", "S1", "S1")])
		self.assertIn(("S1", d1["line_key"], "FILE-UP", True), self.attached)
		self.assertNotIn("Spec sheet:", d1["notes"])
		options = self.options(D1={"spec_sheet_file_id": "FILE-2"})
		row = next(item for item in self.preview(self.types_package(), options=options)["fixture_types"] if item["code"] == "D1")
		self.assertTrue(any("choose replace" in text for text in row["messages"]))
		self.assertEqual(row["action"], "unchanged")
		options = self.options(D1={"spec_sheet_file_id": "FILE-2", "replace_spec_sheet": True})
		self.assertTrue(self.commit(self.types_package(), options=options)["success"])
		self.assertIn(("S1", d1["line_key"], "FILE-2", True), self.attached)

	def test_an_upload_made_on_a_quoted_schedule_goes_to_its_new_version(self):
		self.schedule.status = "QUOTED"
		options = self.options(D1={"spec_sheet_file_id": "FILE-UP"})
		result = self.commit(self.types_package(), options=options, new_version="1")
		self.assertTrue(result["success"], result)
		self.assertEqual(result["schedule"], "S1-v2")
		self.assertEqual(self.finalized, [("FILE-UP", "S1-v2", "S1")])

	def test_a_type_listed_again_as_an_other_line_is_no_longer_drawn(self):
		self.commit(self.types_package())
		value = self.types_package()
		value["fixture_types"] = value["fixture_types"][1:]
		value["fixtures"] = [fixture for fixture in value["fixtures"] if fixture["type"] != "D1"]
		value["fixture_types"][0].pop("base")
		value["other_lines"].append({"fixture_type": "D1", "qty": 5, "manufacturer_name": "DMF"})
		self.assertTrue(self.commit(value)["success"])
		line = self.line("OTHER.D1")
		self.assertEqual((line["qty"], line["cad_type_code"], line["cad_count_detail"]), (5, None, None))
		self.assertEqual(line["fixture_model_number"], "DRD2M10D1027")

	def test_save_to_library_keeps_the_type_and_links_the_line(self):
		options = self.options(D1={"save_to_library": True})
		row = next(item for item in self.preview(self.types_package(), options=options)["fixture_types"] if item["code"] == "D1")
		self.assertTrue(row["save_to_library"])
		result = self.commit(self.types_package(), options=options)
		self.assertTrue(result["success"], result)
		code, company, _spec, symbol = self.library_saved[0]
		self.assertEqual((code, company), ("D1", "Dealer Co"))
		self.assertEqual(symbol["entities"][0]["kind"], "circle")
		d1 = self.line("OTHER.D1")
		self.assertEqual((d1["fixture_type_ref"], d1["fixture_type_version"]), ("FT-0100", 1))
		self.assertEqual(result["receipt"]["fixture_type_library"]["D1"], {"id": "FT-0100", "version": 1})
		self.actor = types.SimpleNamespace(is_internal=True, customer=None, user="staff@example.com")
		row = next(item for item in self.preview(self.types_package(), options=options)["fixture_types"] if item["code"] == "D1")
		self.assertEqual(row["status"], "error")

	def test_unknown_library_type_is_a_warning_and_not_linked(self):
		self.library_rows.clear()
		result = self.preview(self.types_package())
		row = next(item for item in result["fixture_types"] if item["code"] == "P1")
		self.assertEqual(row["status"], "warning")
		self.assertEqual(row["spec_sheet"]["state"], "missing")
		self.assertTrue(self.commit(self.types_package())["success"])
		self.assertIsNone(self.line("OTHER.P1").get("fixture_type_ref"))

	# --- Other lines: absent leaves, null clears ------------------------------------------------

	def test_other_line_reimport_leaves_absent_fields_and_clears_nulls(self):
		self.commit(package())
		line = self.line("OTHER.X1")
		line.update(notes="Dealer note", trim_info="Portal trim")
		value = package()
		del value["other_lines"][0]["location"]
		value["other_lines"][0]["fixture_model_number"] = None
		self.commit(value)
		line = self.line("OTHER.X1")
		self.assertEqual((line["notes"], line["trim_info"], line["location"]), ("Dealer note", "Portal trim", "Hall"))
		self.assertIsNone(line["fixture_model_number"])

	# --- Pure helpers ------------------------------------------------------------------------

	def test_location_is_cut_to_140_characters_with_more(self):
		with self.module() as module:
			counted = [(f"Room number {index:02d}", 30 - index) for index in range(20)]
			text = module.type_location(counted)
			self.assertLessEqual(len(text), 140)
			self.assertTrue(text.startswith("Room number 00 (30), Room number 01 (29)"))
			self.assertRegex(text, r", \+\d+ more$")
			self.assertIsNone(module.type_location([]))

	def test_count_detail_breaks_down_sheets_rooms_and_placements(self):
		fixtures = [
			{"id": "1", "type": "D1", "room": "R1", "sheet": "S1", "mount": "9 ft AFF", "circuit": "A-1"},
			{"id": "2", "type": "D1", "room": "R1", "sheet": "S1", "mount": "9 ft AFF"},
			{"id": "3", "type": "D1", "room": "R2", "sheet": "S2", "mount": "12 ft"},
			{"id": "4", "type": "D1", "sheet": "S2", "aim": "Art"},
		]
		with self.module() as module:
			text = module.count_detail(fixtures, {"R1": "Kitchen", "R2": "Dining"}, {"S1": "A1.01", "S2": "A1.02"})
		self.assertEqual(
			text.split("\n"),
			[
				"Rooms: Kitchen 2, Dining 1, no room 1",
				"Sheet A1.01: 2 (Kitchen 2)",
				"Sheet A1.02: 2 (Dining 1, no room 1)",
				"Mount 9 ft AFF: 2, 12 ft: 1",
				"Aim Art: 1",
				"Circuit A-1: 1",
			],
		)

	def test_diff_receipts_lists_fixture_type_counts(self):
		with self.module() as module:
			diff = module.diff_receipts({"fixture_counts": {"D1": 5, "P1": 1}}, {"fixture_counts": {"D1": 4, "D2": 2}})
		self.assertEqual(
			diff["fixture_types"],
			{"added": [{"code": "D2", "count": 2}], "removed": [{"code": "P1", "count": 1}], "changed": [{"code": "D1", "from": 5, "to": 4}]},
		)



class BluebeamImport(ImportHarness):
	"""Bluebeam WP5/WP6: a Revu-marked-up PDF goes through bluebeam_ingest with the user's CAD catalog."""

	def setUp(self):
		super().setUp()
		from test_bluebeam_ingest import CATALOG

		self.catalog = copy.deepcopy(CATALOG)
		self.catalog_calls = 0
		catalogs = self.extras[ROOT + ".system_design.cad_catalog"]

		def cad_catalog(user=None):
			self.catalog_calls += 1
			return self.catalog

		catalogs.cad_catalog = cad_catalog

	def _get_all(self, doctype, **kwargs):
		if doctype == "ilL-CAD-Import" and kwargs.get("fields") in (
			["markup_map_json"],
			["overrides_json"],
			["tag_views_json"],
		):
			field = kwargs["fields"][0]
			stored = [record for record in self.imports() if record.get(field)]
			return [Record({field: stored[-1][field]})] if stored else []
		return super()._get_all(doctype, **kwargs)

	def imports(self):
		return [record for record in self.records if record.get("doctype") == "ilL-CAD-Import"]

	def files(self, field):
		return [record for record in self.records if record.get("doctype") == "File" and record.get("attached_to_field") == field]

	def pdf(self, **kwargs):
		from test_bluebeam_ingest import clean_pdf

		return base64.b64encode(clean_pdf(**kwargs)).decode()

	def preview_pdf(self, content=None, **kwargs):
		with self.module() as module:
			return module.preview_drawing_import("S1", "plan.pdf", content or self.pdf(), **kwargs)

	def commit_pdf(self, content=None, **kwargs):
		with self.module() as module:
			kwargs.setdefault("expected_modified", (self.versions[-1] if self.versions else self.schedule).modified)
			return module.commit_drawing_import("S1", "plan.pdf", content or self.pdf(), **kwargs)

	def test_a_pdf_is_read_with_the_users_catalog_and_reports_its_markups(self):
		result = self.preview_pdf()
		self.assertTrue(result["success"], result)
		self.assertEqual(result["source"]["tool"], "bluebeam")
		self.assertEqual({row["id"]: row["status"] for row in result["rows"]}, {"L1-01": "ok", "L1-02": "ok"})
		self.assertEqual(result["counts"]["add"], 2)
		self.assertEqual(result["markups"]["read"]["runs"], 2)
		self.assertEqual(result["markups"]["ignored"], [{"page": 1, "subject": "Length Measurement", "count": 1}])
		self.assertEqual(result["layers"][0]["layer"], "HD27-DRY")
		self.assertEqual(result["sheets"][0]["id"], "E-101")
		self.assertEqual(result["sheets"][0]["status"], "declared")
		call = next(item for item in self.calls if item["template"] == "led-hd-sw")
		self.assertEqual(call["selections"]["cct"], "2700K")

	def test_commit_keeps_the_markup_map_and_an_unchanged_reupload_writes_nothing(self):
		result = self.commit_pdf()
		self.assertTrue(result["success"], result)
		record = self.imports()[-1]
		self.assertEqual(json.loads(record["markup_map_json"]), {"ROOM1": "Z-Kitchen", "RUN1": "L1-01", "RUN2": "L1-02"})
		self.assertEqual(record["ignored_count"], 1)
		self.assertEqual(json.loads(record["ignored_json"]), [{"count": 1, "page": 1, "subject": "Length Measurement"}])
		self.assertEqual(record["source_tool"], "bluebeam")
		saves, schedule_saves = len(self.saves), self.schedule.save.call_count
		# The same markups saved in another order (Revu re-saves) import as unchanged, by /NM.
		reordered = self.pdf(order=-1)
		preview = self.preview_pdf(reordered)
		self.assertEqual({row["id"]: row.get("action") for row in preview["rows"]}, {"L1-01": "unchanged", "L1-02": "unchanged"})
		self.assertTrue(self.commit_pdf(reordered)["success"])
		self.assertEqual(len(self.saves), saves)
		self.assertEqual(self.schedule.save.call_count, schedule_saves)
		self.assertEqual(json.loads(self.imports()[-1]["markup_map_json"]), json.loads(record["markup_map_json"]))

	def test_a_markup_the_reader_cannot_use_is_an_error_row_and_its_line_stays(self):
		from test_bluebeam_ingest import build_pdf, mark

		self.assertTrue(self.commit_pdf()["success"])
		marks = [
			mark("/PolyLine", "IL Run HD27-DRY @L1", "RUN1", points=[(100, 100), (172, 100), (172, 136)]),
			mark("/PolyLine", "IL Run NOPE @L1", "RUN2", points=[(100, 200), (244, 200)]),
		]
		content = base64.b64encode(build_pdf([(marks, True)], labels=["E-101"])).decode()
		result = self.preview_pdf(content)
		row = next(item for item in result["rows"] if item["id"] == "L1-02")
		self.assertEqual((row["status"], row["family"], row["style"]), ("error", "MARKUP", "IL Run NOPE @L1"))
		self.assertIn("NOPE is not a drawing style", row["messages"][0])
		self.assertEqual(result["counts"]["error"], 1)
		self.assertEqual(result["removals"], [])
		refused = self.commit_pdf(content, confirm_removals="1")
		self.assertFalse(refused["success"])
		self.assertIn("errors", refused["error"])

	def test_reader_warnings_reach_the_preview(self):
		from test_bluebeam_ingest import mark

		extra = [
			mark("/PolyLine", "IL Run HD27-DRY @L2", "RUN3", points=[(100, 300), (172, 300)], contents="9' 0\""),
			mark("/PolyLine", "IL Wire lv", "WIRE1", points=[(900, 700), (1000, 700)]),
		]
		result = self.preview_pdf(self.pdf(extra=extra))
		row = next(item for item in result["rows"] if item["id"] == "L2-01")
		self.assertEqual(row["status"], "ok")
		self.assertTrue(any("Revu shows 108" in text for text in row["messages"]))
		self.assertTrue(any("IL Wire lv" in text for text in result["warnings"]))
		self.assertEqual(result["blocking"], [])

	def test_a_parsed_pdf_is_cached_between_preview_and_commit(self):
		with self.module() as module:
			module.preview_drawing_import("S1", "plan.pdf", self.pdf())
			key, value = self.frappe.cache().set_value.call_args.args
			self.assertEqual(self.frappe.cache().set_value.call_args.kwargs, {"expires_in_sec": 1800})
		self.assertTrue(key.startswith("ill_bluebeam_package:"))
		calls = self.catalog_calls
		with self.module() as module:
			self.frappe.cache().get_value.return_value = value
			module.preview_drawing_import("S1", "plan.pdf", self.pdf())
		self.assertEqual(self.catalog_calls, calls + 1)  # the server checks only; the PDF was not read again

	def test_a_large_pdf_comes_as_the_users_own_upload(self):
		from test_bluebeam_ingest import clean_pdf

		data = clean_pdf()
		upload = Record(
			name="UP-1",
			requested_by="buyer@example.com",
			file="FILE-1",
			parent_type=None,
			parent_name=None,
			state="STAGING",
			sha256=__import__("hashlib").sha256(data).hexdigest(),
		)
		file = Record(
			name="FILE-1",
			file_name="plan.pdf",
			attached_to_doctype="ilL-Portal-Upload",
			attached_to_name="UP-1",
			is_private=1,
			get_content=lambda: data,
		)

		def get_doc(*args):
			if isinstance(args[0], dict):
				return self.record_doc(args[0])
			return {"File": file, "ilL-Portal-Upload": upload}[args[0]]

		with self.module() as module:
			self.frappe.get_doc.side_effect = get_doc
			result = module.preview_drawing_import("S1", None, None, file_id="FILE-1")
			self.assertTrue(result["success"])
			self.assertEqual(result["drawing"]["file"], "plan.pdf")
			upload["parent_type"], upload["parent_name"] = "ilL-Project-Fixture-Schedule", "S1"
			self.assertTrue(module.preview_drawing_import("S1", "plan.pdf", None, file_id="FILE-1")["success"])
			upload["parent_name"] = "S2"
			with self.assertRaises(PermissionError):
				module.preview_drawing_import("S1", "plan.pdf", None, file_id="FILE-1")
			upload["parent_type"], upload["parent_name"], upload["requested_by"] = None, None, "other@example.com"
			with self.assertRaises(PermissionError):
				module.preview_drawing_import("S1", "plan.pdf", None, file_id="FILE-1")
			upload["requested_by"], upload["sha256"] = "buyer@example.com", "0" * 64
			with self.assertRaisesRegex(ValueError, "changed"):
				module.preview_drawing_import("S1", "plan.pdf", None, file_id="FILE-1")
			with self.assertRaisesRegex(ValueError, "Only a marked-up PDF"):
				module.preview_drawing_import("S1", "job.ilq.json", None, file_id="FILE-1")

	def test_reader_counts_do_not_block_like_ilcheck_but_the_tool_minimum_does(self):
		with self.module() as module:
			value = {"check": {"errors": 2, "warnings": 1}, "source": {"tool": "bluebeam", "version": "0.1.0"}}
			self.assertEqual(module._toolkit_check(value), [])
			self.min_versions = {"bluebeam": "0.2.0"}
			self.assertEqual(len(module._toolkit_check(value)), 1)
			self.assertEqual(module.EXTENSIONS, ("json", "ilq", "dxf", "pdf"))


	# --- Bluebeam phase 3: the Markups Summary, overrides and the kept PDF ---------------------------

	def summary(self, rows=None):
		from test_bluebeam_ingest import summary_csv

		rows = rows or [
			{"ID": "RUN1", "Subject": "IL Run HD27-DRY @L1", "ilL Group": "Shelf", "ilL Copies": "2"}
		]
		return base64.b64encode(summary_csv(rows)).decode()

	def test_a_markups_summary_sent_with_the_pdf_adds_its_columns(self):
		result = self.preview_pdf(summary_content=self.summary(), summary_filename="markups.csv")
		self.assertTrue(result["success"], result)
		group = next(row for row in result["rows"] if row.get("kind") == "group")
		self.assertEqual((group["id"], group["runs"]), ("G-Shelf", ["L1-01"]))
		self.assertEqual(result["markups"]["summary"]["by_id"], 1)
		with self.module() as module:
			module.preview_drawing_import("S1", "plan.pdf", self.pdf())
			plain_key = self.frappe.cache().set_value.call_args.args[0]
		with self.module() as module:
			module.preview_drawing_import(
				"S1", "plan.pdf", self.pdf(), summary_content=self.summary(), summary_filename="markups.csv"
			)
			self.assertNotEqual(self.frappe.cache().set_value.call_args.args[0], plain_key)
		with self.module() as module:
			with self.assertRaisesRegex(ValueError, "Bluebeam PDF only"):
				module.preview_drawing_import(
					"S1",
					"job.ilq.json",
					encode(package()),
					summary_content=self.summary(),
					summary_filename="m.csv",
				)
			with self.assertRaisesRegex(ValueError, "CSV or XML"):
				module.preview_drawing_import(
					"S1", "plan.pdf", self.pdf(), summary_content=self.summary(), summary_filename="m.exe"
				)
			with self.assertRaisesRegex(ValueError, "could not be read"):
				module.preview_drawing_import(
					"S1", "plan.pdf", self.pdf(), summary_content="%%%", summary_filename="m.csv"
				)
			with self.assertRaisesRegex(ValueError, "DOCTYPE"):
				module.preview_drawing_import(
					"S1",
					"plan.pdf",
					self.pdf(),
					summary_content=base64.b64encode(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>').decode(),
					summary_filename="m.xml",
				)

	def test_a_summary_upload_must_be_the_users_own_private_file(self):
		from test_bluebeam_ingest import summary_csv

		data = summary_csv([{"ID": "RUN1", "Subject": "IL Run HD27-DRY @L1", "ilL Zone": "Cove"}])
		file = Record(
			name="FILE-S",
			file_name="markups.csv",
			owner="buyer@example.com",
			is_private=1,
			attached_to_doctype=None,
			attached_to_name=None,
			file_size=len(data),
			get_content=lambda: data,
		)

		def get_doc(*args):
			if isinstance(args[0], dict):
				return self.record_doc(args[0])
			return {"File": file}[args[0]]

		with self.module() as module:
			self.frappe.get_doc.side_effect = get_doc
			result = module.preview_drawing_import("S1", "plan.pdf", self.pdf(), summary_file_id="FILE-S")
			self.assertEqual(result["markups"]["summary"]["file"], "markups.csv")
			file["attached_to_doctype"], file["attached_to_name"] = "ilL-Project-Fixture-Schedule", "S1"
			self.assertTrue(
				module.preview_drawing_import("S1", "plan.pdf", self.pdf(), summary_file_id="FILE-S")[
					"success"
				]
			)
			file["attached_to_name"] = "S2"
			with self.assertRaises(PermissionError):
				module.preview_drawing_import("S1", "plan.pdf", self.pdf(), summary_file_id="FILE-S")
			file["attached_to_name"], file["owner"] = "S1", "other@example.com"
			with self.assertRaises(PermissionError):
				module.preview_drawing_import("S1", "plan.pdf", self.pdf(), summary_file_id="FILE-S")
			file["owner"], file["is_private"] = "buyer@example.com", 0
			with self.assertRaises(PermissionError):
				module.preview_drawing_import("S1", "plan.pdf", self.pdf(), summary_file_id="FILE-S")

	def warned_pdf(self):
		from test_bluebeam_ingest import mark

		extra = [
			mark(
				"/PolyLine", "IL Run HD27-DRY @L2", "RUN3", points=[(100, 300), (172, 300)], contents="9' 0\""
			)
		]
		return self.pdf(extra=extra)

	def test_tag_views_are_copied_to_the_next_import(self):
		content = self.pdf()
		self.assertTrue(self.commit_pdf(content)["success"])
		first = self.imports()[-1]
		self.assertEqual(json.loads(first["tag_views_json"]), {"kinds": {}, "types": {}, "objects": {}})
		views = {"kinds": {"RUN": "type"}, "types": {"L1": "full"}, "objects": {"L1-01": "none"}}
		first["tag_views_json"] = json.dumps(views)
		self.assertTrue(self.commit_pdf(content)["success"])
		self.assertEqual(json.loads(self.imports()[-1]["tag_views_json"]), views)

	def test_accepted_warnings_are_kept_on_the_import_and_applied_by_the_next_preview(self):
		content = self.warned_pdf()
		first = self.preview_pdf(content)
		issue = next(item for item in first["issues"] if item["code"] == "BB_LENGTH_MISMATCH")
		self.assertEqual(
			{key: issue[key] for key in ("ref", "severity", "source", "accepted", "can_accept")},
			{"ref": "L2-01", "severity": "warning", "source": "reader", "accepted": None, "can_accept": True},
		)
		self.assertEqual((first["overrides"], first["overrides_source"]), ([], "none"))
		accepted = [{"code": "BB_LENGTH_MISMATCH", "ref": "L2-01", "note": "Field measured"}]
		options = json.dumps({"overrides": accepted})
		second = self.preview_pdf(content, options=options)
		row = next(item for item in second["rows"] if item["id"] == "L2-01")
		self.assertFalse(any("Revu shows" in text for text in row["messages"]))
		issue = next(item for item in second["issues"] if item["code"] == "BB_LENGTH_MISMATCH")
		self.assertEqual(issue["accepted"], "Field measured")
		self.assertTrue(self.commit_pdf(content, options=options)["success"])
		record = self.imports()[-1]
		self.assertEqual(json.loads(record["overrides_json"]), accepted)
		self.assertEqual(json.loads(record["package_json"])["check"]["overrides"], accepted)
		later = self.preview_pdf(content)
		self.assertEqual((later["overrides"], later["overrides_source"]), (accepted, "previous"))
		row = next(item for item in later["rows"] if item["id"] == "L2-01")
		self.assertFalse(any("Revu shows" in text for text in row["messages"]))
		cleared = self.preview_pdf(content, options=json.dumps({"overrides": []}))
		row = next(item for item in cleared["rows"] if item["id"] == "L2-01")
		self.assertTrue(any("Revu shows" in text for text in row["messages"]))
		with self.assertRaisesRegex(ValueError, "at least 3 characters"):
			self.preview_pdf(
				content, options=json.dumps({"overrides": [{"code": "X_Y", "ref": "L2-01", "note": "no"}]})
			)

	def test_overrides_apply_to_autocad_packages_too(self):
		self.catalog = None  # no server checks: the AutoCAD package's own path
		accepted = [{"code": "RUN_OVER_MAX", "ref": "L7-01", "note": "Two feeds on site"}]
		self.assertTrue(self.commit(options=json.dumps({"overrides": accepted}))["success"])
		stored = json.loads(self.imports()[-1]["package_json"])["check"]["overrides"]
		self.assertIn(accepted[0], stored)
		result = self.preview()
		self.assertEqual((result["overrides"], result["overrides_source"]), (accepted, "previous"))
		self.assertEqual(result["issues"], [])

	def test_a_committed_pdf_and_its_summary_are_kept_as_private_files(self):
		from test_bluebeam_ingest import clean_pdf

		result = self.commit_pdf(summary_content=self.summary(), summary_filename="markups.csv")
		self.assertTrue(result["success"], result)
		self.assertEqual(result["source_tool"], "bluebeam")
		record = self.imports()[-1]
		(source,) = self.files("source_file")
		(summary,) = self.files("summary_file")
		self.assertEqual(
			{
				key: source[key]
				for key in ("file_name", "is_private", "attached_to_doctype", "attached_to_name")
			},
			{
				"file_name": "plan.pdf",
				"is_private": 1,
				"attached_to_doctype": "ilL-CAD-Import",
				"attached_to_name": record.name,
			},
		)
		self.assertEqual(source["content"], clean_pdf())
		self.assertEqual(summary["file_name"], "markups.csv")
		values = record.db_set.call_args.args[0]
		self.assertEqual(set(values), {"source_file", "summary_file"})
		self.records.clear()
		self.catalog = None
		self.assertTrue(self.commit(confirm_removals="1")["success"])
		self.assertEqual(self.files("source_file"), [])


if __name__ == "__main__":
	unittest.main()
