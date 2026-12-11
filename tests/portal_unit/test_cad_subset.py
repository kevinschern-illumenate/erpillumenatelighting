"""The AutoLISP math subset (draw-to-quote plan 1.7): golden cases, the Python reference and the
server rules it copies must agree, so a CAD hint never disagrees with the configurator it previews."""

import json
import math
import sys
import unittest
from pathlib import Path

from test_services import ROOT, load_service

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tools.cad_toolkit.reference import cad_subset

CASES = json.loads((REPO / "tools/system_designer/fixtures/cad/lisp-subset.json").read_text(encoding="utf-8"))


class GoldenCases(unittest.TestCase):
	def test_cut_snap(self):
		for case in CASES["cut_snap"]:
			with self.subTest(case):
				self.assertEqual(
					cad_subset.cut_snap(case["length_in"], case["cut_mm"], case["free_cut"]), case["expected"]
				)

	def test_run_split(self):
		for case in CASES["run_split"]:
			args = [case[key] for key in ("length_in", "w_per_ft", "cut_mm", "free_cut", "max_run_vd_ft", "override_ft")]
			with self.subTest(case):
				self.assertEqual(cad_subset.run_split(*args), case["expected"])

	def test_psu_load(self):
		for case in CASES["psu_load"]:
			with self.subTest(case):
				self.assertEqual(
					cad_subset.psu_load(case["loads_w"], case["rated_w"], case["usable_load_factor"]), case["expected"]
				)

	def test_path_length(self):
		for case in CASES["path_length"]:
			with self.subTest(case):
				self.assertEqual(cad_subset.path_length(case["vertices"], case["closed"]), case["expected"])

	def test_kit_quantity(self):
		for case in CASES["kit_quantity"]:
			with self.subTest(case):
				self.assertEqual(cad_subset.kit_quantity(case["length_in"], case["stock_in"]), case["expected"])

	def test_kit_quantity_matches_the_drawing_import(self):
		"""The catalog's stick length is the template's millimetres in inches, rounded to 4 decimals."""
		with load_service(ROOT + ".portal.drawing_import") as (module, _frappe):
			for length_in in (1, 78.74, 78.75, 157.48, 157.49, 240, 600):
				with self.subTest(length_in):
					self.assertEqual(
						cad_subset.kit_quantity(length_in, round(2000 / 25.4, 4)), module.kit_quantity(length_in, 2000)
					)

	def test_linear_lit(self):
		for case in CASES["linear_lit"]:
			args = [case[key] for key in ("lengths_in", "endcap_in", "leader_in", "cut_mm", "free_cut")]
			with self.subTest(case):
				self.assertEqual(cad_subset.linear_lit(*args), case["expected"])

	def test_quarter_arc_is_a_quarter_circle(self):
		result = cad_subset.path_length([[0, 0, math.tan(math.pi / 8)], [10, 10, 0]])
		self.assertAlmostEqual(result["length_in"], math.pi * 10 / 2, places=3)
		self.assertAlmostEqual(result["min_arc_radius_in"], 10, places=3)


class ServerParity(unittest.TestCase):
	"""The reference against the functions the configurator really runs."""

	def setUp(self):
		self.context = load_service(ROOT + ".api.tape_neon_configurator")
		self.server, _frappe = self.context.__enter__()

	def tearDown(self):
		self.context.__exit__(None, None, None)

	def test_constants(self):
		self.assertEqual(cad_subset.MAX_WATTS_PER_RUN, self.server.MAX_WATTS_PER_RUN)
		self.assertEqual(cad_subset.MM_PER_FT, self.server.MM_PER_FOOT)
		self.assertEqual(cad_subset.MM_PER_IN, self.server.MM_PER_INCH)
		with load_service(ROOT + ".system_design.cad_catalog") as (cad_catalog, _frappe):
			self.assertEqual(cad_catalog.CONFIGURATOR_MAX_WATTS_PER_RUN, self.server.MAX_WATTS_PER_RUN)

	def test_cut_snap_matches_whole_increments(self):
		from illumenate_lighting.illumenate_lighting.api.configuration_contract import whole_increments

		for case in CASES["cut_snap"]:
			if case["free_cut"] or not case["cut_mm"]:
				continue
			with self.subTest(case):
				increments = max(1, whole_increments(case["length_in"] * 25.4, case["cut_mm"]))
				self.assertEqual(case["expected"]["increments"], increments)

	def test_run_split_matches_compute_run_split(self):
		for case in CASES["run_split"]:
			with self.subTest(case):
				server = self.server._compute_run_split(
					case["length_in"] * 25.4,
					case["w_per_ft"],
					case["max_run_vd_ft"] or 0,
					case["cut_mm"] or 0,
					is_free_cutting=case["free_cut"],
					override_max_run_ft=case["override_ft"],
				)
				expected = case["expected"]
				self.assertEqual(server["runs_count"], expected["runs_count"])
				self.assertEqual(server["max_run_ft_effective"], expected["max_run_ft"])
				self.assertEqual([run["run_len_in"] for run in server["runs"]], expected["runs_in"])


class LinearParity(unittest.TestCase):
	"""A one-piece linear run: the reference's lit tape and built length against the length math of
	``configurator_engine._compute_manufacturable_outputs``, and its watts against the engine's."""

	def compute(self, length_in, endcap_mm, leader_mm, cut_mm, w_per_ft):
		import types

		fulfillment = types.SimpleNamespace(
			split_enabled=lambda: False, classify=lambda lengths, stock: "ASSEMBLED"
		)
		extras = {ROOT + ".api.fixture_fulfillment": fulfillment}
		with load_service(ROOT + ".api.configurator_engine", extras) as (engine, frappe):
			spec = types.SimpleNamespace(
				cut_increment_mm=cut_mm, watts_per_foot=w_per_ft, voltage_drop_max_run_length_ft=None
			)
			endcap = types.SimpleNamespace(allowance_mm_per_side=endcap_mm)
			frappe.get_doc.side_effect = lambda doctype, name=None: (
				spec if doctype == "ilL-Spec-LED Tape" else endcap
			)
			frappe.db.exists.return_value = True
			frappe.db.get_value.return_value = None
			frappe.get_all.return_value = []
			template = types.SimpleNamespace(
				leader_allowance_mm_per_fixture=leader_mm,
				default_profile_stock_len_mm=2000,
				default_profile_family=None,
				assembled_max_len_mm=2590,
			)
			offering = types.SimpleNamespace(
				tape_spec="T", cut_increment_mm_override=None, watts_per_ft_override=None
			)
			return engine._compute_manufacturable_outputs(
				"TPL",
				"OFF",
				round(length_in * 25.4),
				"EC",
				"EC",
				"FEED",
				"Frosted",
				"Black",
				template_doc=template,
				tape_offering_doc=offering,
				max_watts_per_run=10_000,
			)

	def test_lit_tape_and_build_length_match_the_engine(self):
		for length_in, endcap_mm, leader_mm, cut_mm, w_per_ft in (
			(96, 4, 150, 50, 4.4),
			(60, 5, 15, 100, 6.0),
			(120, 3.5, 25, 25, 2.2),
		):
			with self.subTest(length_in=length_in, cut_mm=cut_mm):
				server = self.compute(length_in, endcap_mm, leader_mm, cut_mm, w_per_ft)
				ours = cad_subset.linear_lit([length_in], endcap_mm / 25.4, leader_mm / 25.4, cut_mm)
				self.assertAlmostEqual(ours["lit_in"], server["tape_cut_length_mm"] / 25.4, places=3)
				self.assertAlmostEqual(
					ours["build_in"], server["manufacturable_overall_length_mm"] / 25.4, delta=0.04
				)
				self.assertAlmostEqual(
					cad_subset.run_watts(ours["lit_in"], w_per_ft), server["total_watts"], delta=0.02
				)


if __name__ == "__main__":
	unittest.main()
