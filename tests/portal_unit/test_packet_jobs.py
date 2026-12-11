"""Packet queue deduplication, permissions and worker failure boundaries."""

import types
import unittest
from datetime import datetime, timedelta
from enum import Enum
from unittest.mock import MagicMock, patch

from test_services import ROOT, Record, load_service


class JobStatus(str, Enum):
	"""rq's JobStatus: a str enum."""

	STARTED = "started"


class PacketJobs(unittest.TestCase):
	def test_queued_request_has_worker_payload_not_framework_job_name(self):
		exports = types.SimpleNamespace(
			_check_schedule_access=lambda _: (True, None), _create_export_job=MagicMock(return_value="JOB")
		)
		with load_service(ROOT + ".portal.packet_jobs", {ROOT + ".api.exports": exports}) as (module, frappe):
			frappe.enqueue = MagicMock()
			frappe.db.get_value.side_effect = ["revision", None]
			result = module.request("S", include_cover="false")
			self.assertTrue(result["queued"])
			args = frappe.enqueue.call_args.kwargs
			self.assertEqual(args["packet_job"], "JOB")
			self.assertNotIn("job_name", args)
			self.assertTrue(args["enqueue_after_commit"])
			self.assertIn("false", frappe.db.set_value.call_args.args[2]["packet_options"])
			frappe.db.get_value.side_effect = ["revision", "JOB"]
			module.request("S", include_cover=False)
			self.assertEqual(exports._create_export_job.call_count, 1)

	def test_revoked_actor_cannot_poll_or_retry(self):
		with load_service(ROOT + ".portal.packet_jobs") as (module, frappe):
			frappe.get_doc.return_value = Record(schedule="S", status="FAILED", export_type="SPEC_SUBMITTAL")
			with patch.object(module, "_access", side_effect=PermissionError("revoked")):
				for function in (module.status, module.retry):
					with self.assertRaises(PermissionError):
						function("JOB")

	def test_worker_rejects_changed_source_and_duplicate_execution(self):
		packets = types.SimpleNamespace(generate=MagicMock())
		with load_service(ROOT + ".portal.packet_jobs", {ROOT + ".portal.packets": packets}) as (
			module,
			frappe,
		):
			job = Record(
				name="JOB",
				export_type="SPEC_SUBMITTAL",
				status="QUEUED",
				schedule="S",
				source_revision="old",
				requested_by="buyer",
			)
			frappe.get_doc.return_value = job
			frappe.set_user = MagicMock()
			frappe.db.get_value.side_effect = [1, "new", "RUNNING"]
			with patch.object(module, "_access"):
				module.run("JOB")
			packets.generate.assert_not_called()
			self.assertEqual(frappe.db.set_value.call_args.args[2]["status"], "FAILED")
			job["status"] = "RUNNING"
			module.run("JOB")
			packets.generate.assert_not_called()

	def test_late_worker_cannot_publish_after_recovery(self):
		with load_service(ROOT + ".portal.packet_jobs") as (module, frappe):
			frappe.db.get_value.return_value = "FAILED"
			with self.assertRaises(module.InterruptedPacket):
				module.checkpoint("JOB", 95, "Finalizing")
			frappe.db.set_value.assert_not_called()
			frappe.db.commit.assert_not_called()


class PacketRecovery(unittest.TestCase):
	"""The five-minute sweep must not fail a packet its worker is still building (2026-12-10: a
	132-line packet failed twice as "Worker interrupted" within three minutes of starting)."""

	NOW = datetime(2026, 12, 10, 18, 45, 0)

	def sweep(self, running, worker_status):
		background_jobs = types.ModuleType("frappe.utils.background_jobs")
		background_jobs.get_job_status = MagicMock(side_effect=lambda job_id: worker_status[job_id])
		with load_service(
			ROOT + ".portal.packet_jobs", {"frappe.utils.background_jobs": background_jobs}
		) as (module, frappe):
			frappe.utils.now_datetime = lambda: self.NOW
			frappe.enqueue = MagicMock()
			frappe.get_all.side_effect = lambda doctype, filters, **kw: (
				["QUEUED-JOB"] if filters["status"] == "QUEUED" else running
			)
			module.recover()
			failed = [call.args[1][1] for call in frappe.db.sql.call_args_list]
			for call in frappe.db.sql.call_args_list:
				# Ages come from the site's clock: the database's NOW() is UTC, started_on is site time.
				self.assertNotIn("NOW()", call.args[0].upper())
				self.assertIn("status='RUNNING'", call.args[0])
			return module, frappe, failed

	def job(self, name, minutes):
		return Record(name=name, started_on=self.NOW - timedelta(minutes=minutes))

	def test_a_long_packet_with_a_live_worker_is_left_running(self):
		_, _, failed = self.sweep(
			[self.job("BIG", 4), self.job("SLOW", 50)],
			{"packet-job-BIG": "started", "packet-job-SLOW": JobStatus("started")},
		)
		self.assertEqual(failed, [])

	def test_a_packet_whose_worker_is_gone_is_failed_for_retry(self):
		_, _, failed = self.sweep(
			[self.job("LOST", 4), self.job("TIMED-OUT", 30), self.job("NEW", 1)],
			{"packet-job-LOST": None, "packet-job-TIMED-OUT": "failed", "packet-job-NEW": None},
		)
		# A job that only just started is never judged; its worker may not have registered yet.
		self.assertEqual(failed, ["LOST", "TIMED-OUT"])

	def test_a_packet_past_the_worker_time_limit_is_failed_even_if_redis_says_started(self):
		module, _, failed = self.sweep([self.job("STUCK", 71)], {"packet-job-STUCK": "started"})
		self.assertEqual(failed, ["STUCK"])
		self.assertGreater(module.STALE, module.TIMEOUT)

	def test_an_unreachable_queue_does_not_fail_running_packets(self):
		background_jobs = types.ModuleType("frappe.utils.background_jobs")
		background_jobs.get_job_status = MagicMock(side_effect=ConnectionError("redis down"))
		with load_service(
			ROOT + ".portal.packet_jobs", {"frappe.utils.background_jobs": background_jobs}
		) as (module, frappe):
			frappe.utils.now_datetime = lambda: self.NOW
			frappe.enqueue = MagicMock()
			frappe.get_all.side_effect = lambda doctype, filters, **kw: (
				[] if filters["status"] == "QUEUED" else [self.job("BIG", 10)]
			)
			module.recover()
			frappe.db.sql.assert_not_called()

	def test_queued_requests_are_requeued_once_with_the_long_time_limit(self):
		_, frappe, _ = self.sweep([], {})
		kwargs = frappe.enqueue.call_args.kwargs
		self.assertEqual(kwargs["packet_job"], "QUEUED-JOB")
		self.assertEqual(kwargs["job_id"], "packet-job-QUEUED-JOB")
		self.assertTrue(kwargs["deduplicate"])
		self.assertEqual(kwargs["timeout"], 3600)


class PacketRequestTimeLimit(unittest.TestCase):
	def test_request_names_the_worker_job_and_allows_an_hour(self):
		exports = types.SimpleNamespace(
			_check_schedule_access=lambda _: (True, None), _create_export_job=MagicMock(return_value="JOB")
		)
		with load_service(ROOT + ".portal.packet_jobs", {ROOT + ".api.exports": exports}) as (module, frappe):
			frappe.enqueue = MagicMock()
			frappe.db.get_value.side_effect = ["revision", None]
			module.request("S")
			kwargs = frappe.enqueue.call_args.kwargs
			self.assertEqual(kwargs["queue"], "long")
			self.assertEqual(kwargs["timeout"], 3600)
			self.assertEqual(kwargs["job_id"], "packet-job-JOB")
			self.assertTrue(kwargs["enqueue_after_commit"])


class LargePacketStorage(unittest.TestCase):
	"""A finished packet is stored even when it is over the site's upload limit (10 MB live)."""

	def save(self, **kwargs):
		file_manager = types.ModuleType("frappe.utils.file_manager")
		file_manager.save_file = MagicMock(return_value=Record(name="SMALL", file_url="/private/files/s.pdf"))
		scripts = types.ModuleType(ROOT + ".api.pdf_scripts")
		scripts.strip_javascript = lambda content: content
		with load_service(
			ROOT + ".api.exports", {file_manager.__name__: file_manager, scripts.__name__: scripts}
		) as (module, frappe):
			doc = MagicMock(name="File")
			doc.flags = Record()
			doc.name = "BIG"
			frappe.get_doc.return_value = doc
			result = module._save_file_ignore_permissions(
				"Spec_Submittal_JOB.pdf", b"%PDF-" + b"x" * 64, "ilL-Export-Job", "JOB", **kwargs
			)
			return result, doc, frappe, file_manager

	def test_a_large_packet_skips_the_upload_size_check(self):
		result, doc, frappe, file_manager = self.save(allow_large=True)
		self.assertIs(result, doc)
		file_manager.save_file.assert_not_called()
		created = frappe.get_doc.call_args.args[0]
		self.assertEqual(created["doctype"], "File")
		self.assertEqual(created["is_private"], 1)
		self.assertEqual(
			(created["attached_to_doctype"], created["attached_to_name"]), ("ilL-Export-Job", "JOB")
		)
		self.assertTrue(doc.flags.skip_file_size_check)
		doc.insert.assert_called_once()
		# The stored packet still belongs to Administrator, as every packet file does.
		frappe.db.set_value.assert_called_with("File", "BIG", "owner", "Administrator", update_modified=False)

	def test_other_generated_files_keep_the_upload_size_check(self):
		result, doc, _, file_manager = self.save()
		file_manager.save_file.assert_called_once()
		self.assertEqual(result.name, "SMALL")
		doc.insert.assert_not_called()
