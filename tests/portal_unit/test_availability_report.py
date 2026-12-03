"""Order Buildability report (reads the Availability status kept on Sales Orders)."""

import json
import re
import unittest
from pathlib import Path

from test_services import ROOT, Record, load_service

REPORT = ROOT + ".report.order_buildability.order_buildability"
FOLDER = Path(__file__).resolve().parents[2] / "illumenate_lighting/illumenate_lighting/report/order_buildability"


class OrderBuildability(unittest.TestCase):
	def test_open_undelivered_lines_only_with_filters(self):
		with load_service(REPORT) as (report, frappe):
			frappe._dict = Record
			frappe.db.sql.return_value = []
			report.execute({"status": "short", "customer": "C-1", "from_date": "2026-12-01", "to_date": "2026-12-31"})
			sql, values = frappe.db.sql.call_args.args
		self.assertIn("so.docstatus = 1", sql)
		self.assertIn("IFNULL(soi.delivered_qty, 0) < soi.qty", sql)
		self.assertEqual(values["not_reserving"], ("Closed", "Completed", "On Hold"))
		self.assertEqual((values["status"], values["customer"]), ("short", "C-1"))
		self.assertEqual((values["from_date"], values["to_date"]), ("2026-12-01", "2026-12-31"))
		self.assertNotIn("ready", values)

	def test_hide_ready_drops_ready_lines_unless_a_status_is_chosen(self):
		with load_service(REPORT) as (report, frappe):
			frappe._dict = Record
			_where, values = report.conditions(Record(hide_ready=1))
			self.assertEqual(values["ready"], ("in_stock", "buildable"))
			_where, values = report.conditions(Record(hide_ready=1, status="buildable"))
			self.assertNotIn("ready", values)

	def test_summary_counts(self):
		with load_service(REPORT) as (report, _frappe):
			rows = [{"status": s} for s in ("in_stock", "buildable", "incoming", "requested", "short", "", "unknown")]
			summary = {s["label"]: s["value"] for s in report.get_summary(rows)}
		self.assertEqual(summary, {"Ready": 2, "Waiting on parts": 2, "No supply": 1, "Unknown / not checked": 2})

	def test_every_column_comes_from_the_query(self):
		with load_service(REPORT) as (report, frappe):
			frappe._dict = Record
			frappe.db.sql.return_value = []
			columns, _data, _message, _chart, summary = report.execute({})
			sql = frappe.db.sql.call_args.args[0]
		aliases = set(re.findall(r"AS (\w+)", sql)) | {"customer", "idx", "item_code", "item_name"}
		self.assertTrue({c["fieldname"] for c in columns} <= aliases)
		self.assertEqual(len(summary), 4)

	def test_report_record(self):
		record = json.loads((FOLDER / "order_buildability.json").read_text())
		self.assertEqual(
			(record["report_type"], record["ref_doctype"], record["is_standard"]),
			("Script Report", "Sales Order", "Yes"),
		)
		self.assertTrue((FOLDER / "__init__.py").exists())
		self.assertIn("frappe.query_reports['Order Buildability']", (FOLDER / "order_buildability.js").read_text())


if __name__ == "__main__":
	unittest.main()
