"""CAD catalog plan WP7: what the CAD catalog's templates still miss before AutoCAD can use them."""

import copy
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from test_services import ROOT, Record, load_service

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from illumenate_lighting.illumenate_lighting.system_design import cad_readiness  # noqa: E402

FIXTURES = REPO / "tools/system_designer/fixtures/cad"
RECORDS = json.loads((FIXTURES / "catalog-records.json").read_text(encoding="utf-8"))
SAMPLE = json.loads((FIXTURES / "catalog.sample.json").read_text(encoding="utf-8"))


def find(rows, template, field=None):
	return [row for row in rows if row["template"] == template and (field is None or row["field"] == field)]


class Readiness(unittest.TestCase):
	def setUp(self):
		self.data = copy.deepcopy(RECORDS)
		self.rows = cad_readiness.readiness(SAMPLE, self.data)

	def test_tape_variants_without_width_bend_or_cut(self):
		self.assertEqual(find(self.rows, "non-pnc-sw"), [], "the neon's bend comes from its template")
		hd = find(self.rows, "led-hd-sw", "min_bend_radius_mm (tape spec)")
		self.assertEqual(len(hd), 1)
		self.assertEqual(hd[0]["severity"], "warning")
		self.assertIn("of 3 variants", hd[0]["problem"])
		self.assertIn("TEST-HD-SW-24", hd[0]["problem"])
		self.assertEqual(find(self.rows, "led-hd-sw", "tape_width_mm (tape spec)"), [], "every HD variant has a width")

	def test_a_tape_template_with_no_variant_is_an_error(self):
		payload = copy.deepcopy(SAMPLE)
		next(row for row in payload["templates"] if row["code"] == "cob-fc-sw")["variants"] = []
		[row] = find(cad_readiness.readiness(payload, self.data), "cob-fc-sw")
		self.assertEqual((row["severity"], row["doctype"]), ("error", "ilL-Tape-Neon-Template"))

	def test_kits_say_why_autocad_cannot_build_them(self):
		[row] = find(self.rows, "KIT-NO01")
		self.assertEqual(row["severity"], "error")
		self.assertIn("no usable lenses", row["problem"])
		self.assertIn("White: no active lens map", row["problem"])
		self.assertNotIn("mountings", row["problem"], "Drywall needs no accessory and no map")
		self.assertEqual(find(self.rows, "KIT-AZ01", "allowed_options"), [], "KIT-AZ01 builds")

	def test_kit_reasons_for_finishes(self):
		kits = copy.deepcopy(self.data["kits"])
		kits["endcap_colors"].pop("Black")
		kits["endcap_maps"]["KIT-AZ01"] = [row for row in kits["endcap_maps"]["KIT-AZ01"] if row["endcap_color"] != "SV"]
		template = next(row for row in self.data["kit_templates"] if row["name"] == "KIT-AZ01")
		[reason] = cad_readiness.kit_reasons(template, kits)
		self.assertIn("no usable finishes", reason)
		self.assertIn("Black: no endcap colour", reason)
		self.assertIn("Anodized Silver: no Feed-Through or Solid endcap map in SV", reason)
		self.assertIn("White: no Feed-Through endcap map in WH", reason)

	def test_a_kit_without_compatible_tapes_is_a_warning(self):
		payload = copy.deepcopy(SAMPLE)
		kit = next(row for row in payload["kit_templates"] if row["code"] == "KIT-AZ01")["kit"]
		kit.pop("tapes")
		kit["tapes_verified"] = False
		[row] = find(cad_readiness.readiness(payload, self.data), "KIT-AZ01")
		self.assertEqual((row["severity"], row["field"]), ("warning", "compatible_tapes"))

	def test_profiles_the_templates_draw(self):
		rows = {row["field"]: row for row in find(self.rows, "CH-RA01-BK")}
		self.assertEqual(set(rows), {"max_w_per_ft", "cross_section_json"})
		self.assertIn("ILL-RA01-SW", rows["cross_section_json"]["problem"])
		self.assertEqual(find(self.rows, "CH-AZ01-BK"), [], "the finish's profile is complete")
		payload = copy.deepcopy(SAMPLE)
		payload["profiles"] = [row for row in payload["profiles"] if row["code"] != "CH-AZ01-BK"]
		[gone] = find(cad_readiness.readiness(payload, self.data), "CH-AZ01-BK")
		self.assertEqual(gone["severity"], "error")
		self.assertIn("KIT-AZ01", gone["problem"])

	def test_linear_templates_without_bend_or_combination(self):
		[bend] = find(self.rows, "ILL-RA01-SW")
		self.assertEqual((bend["severity"], bend["field"]), ("info", "minimum_side_bend_diameter_mm"))
		payload = copy.deepcopy(SAMPLE)
		payload["fixture_templates"][0].pop("linear")
		rows = find(cad_readiness.readiness(payload, self.data), "ILL-RA01-SW")
		self.assertEqual(rows[0]["severity"], "error")

	def test_incomplete_controls_excluded_templates_order_and_summary(self):
		payload = copy.deepcopy(SAMPLE)
		payload["controllers"].append({"id": "x", "code": "CTRL-X", "incomplete": True, "missing": ["ports"]})
		rows = cad_readiness.readiness(payload, self.data, [("ilL-Fixture-Template", "ILL-OLD-SW", "Linear Fixture")])
		excluded = find(rows, "ILL-OLD-SW")
		self.assertEqual((excluded[0]["severity"], excluded[0]["field"]), ("info", "exclude_from_cad"))
		[control] = find(rows, "CTRL-X")
		self.assertEqual((control["family"], control["field"]), ("Control", "ports"))
		severities = [cad_readiness.SEVERITY_ORDER[row["severity"]] for row in rows]
		self.assertEqual(severities, sorted(severities))
		counts = cad_readiness.summary(rows)
		self.assertEqual(counts["Extrusion Kit"]["error"], 1)


class Report(unittest.TestCase):
	def test_execute_filters_and_summarises(self):
		catalog = types.SimpleNamespace(
			TAPE_TEMPLATE="ilL-Tape-Neon-Template",
			FIXTURE_TEMPLATE="ilL-Fixture-Template",
			KIT_TEMPLATE="ilL-Extrusion-Kit-Template",
			load_data=MagicMock(return_value=copy.deepcopy(RECORDS)),
			build_payload=lambda data: copy.deepcopy(SAMPLE),
		)
		extras = {
			ROOT + ".system_design.cad_catalog": catalog,
			ROOT + ".system_design.cad_readiness": cad_readiness,
			ROOT + ".system_design": types.SimpleNamespace(cad_catalog=catalog, cad_readiness=cad_readiness),
		}
		with load_service(ROOT + ".report.cad_catalog_readiness.cad_catalog_readiness", extras) as (module, frappe):
			frappe._dict = Record
			frappe.session.user = "ae@illumenate.test"
			frappe.db.has_column.return_value = True
			frappe.get_all.side_effect = lambda doctype, **kwargs: (
				[Record(name="ILL-OLD-SW")] if doctype == "ilL-Fixture-Template" else []
			)
			columns, rows, _message, _chart, summary = module.execute({"family": "Extrusion Kit", "severity": "error"})
			catalog.load_data.assert_called_once_with(True, "ae@illumenate.test")
			self.assertEqual([row["template"] for row in rows], ["KIT-NO01"])
			self.assertEqual(summary[0]["value"], 1)
			self.assertEqual(columns[3]["fieldtype"], "Dynamic Link")
			_columns, everything, *_rest = module.execute({})
			self.assertIn("ILL-OLD-SW", [row["template"] for row in everything])


if __name__ == "__main__":
	unittest.main()
