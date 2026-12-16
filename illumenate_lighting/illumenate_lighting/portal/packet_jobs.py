"""Durable packet jobs. Retries create new attempts and preserve failed inventories."""

import csv
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile

import frappe

from illumenate_lighting.illumenate_lighting.api.configuration_contract import parse_bool

DOCTYPE = "ilL-Export-Job"
TYPES = ("SPEC_SUBMITTAL", "SPEC_SUBMITTAL_FULL")
RUN = "illumenate_lighting.illumenate_lighting.portal.packet_jobs.run"
# A large project's packet fills and merges hundreds of pages; give the worker an hour.
TIMEOUT = 3600
# The recovery sweep fails a RUNNING attempt only when its worker job is gone (after LOST, so a
# job that just started is never judged), or once it has run past the worker's own time limit.
LOST = 180
STALE = TIMEOUT + 600
INTERRUPTED = "Worker interrupted. Retry this packet."
# Worker job states that mean the attempt may still finish ("unknown": Redis could not be asked).
ALIVE = ("queued", "started", "deferred", "scheduled", "unknown")


class InterruptedPacket(RuntimeError):
	"""A recovered or finished attempt cannot be updated by a late worker."""


def lock_running(name):
	frappe.db.sql("select name from `tabilL-Export-Job` where name=%s for update", name)
	if frappe.db.get_value(DOCTYPE, name, "status") != "RUNNING":
		raise InterruptedPacket("This packet attempt is no longer running")


def checkpoint(name, progress, message):
	lock_running(name)
	frappe.db.set_value(
		DOCTYPE, name, {"progress": progress, "progress_message": message}, update_modified=False
	)
	frappe.db.commit()


def _access(schedule):
	from illumenate_lighting.illumenate_lighting.api.exports import _check_schedule_access

	allowed, error = _check_schedule_access(schedule)
	if not allowed:
		frappe.throw(error or "Schedule is unavailable", frappe.PermissionError)


def request(schedule_name, export_type="SPEC_SUBMITTAL", include_cover=True, *, retry_of=None):
	from illumenate_lighting.illumenate_lighting.api.exports import _create_export_job

	_access(schedule_name)
	if export_type not in TYPES:
		raise ValueError("Choose a supported packet type")
	frappe.db.sql(
		"select name from `tabilL-Project-Fixture-Schedule` where name=%s for update", schedule_name
	)
	_access(schedule_name)
	revision = str(frappe.db.get_value("ilL-Project-Fixture-Schedule", schedule_name, "modified"))
	options = json.dumps({"include_cover": parse_bool(include_cover, default=True)}, sort_keys=True)
	existing = frappe.db.get_value(
		DOCTYPE,
		{
			"schedule": schedule_name,
			"source_revision": revision,
			"requested_by": frappe.session.user,
			"export_type": export_type,
			"packet_options": options,
			"status": ["in", ["QUEUED", "RUNNING"]],
		},
		"name",
	)
	if existing:
		return {"success": True, "queued": True, "export_job": existing}
	name = _create_export_job(schedule_name, export_type)
	frappe.db.set_value(
		DOCTYPE,
		name,
		{
			"source_revision": revision,
			"packet_options": options,
			"retry_of": retry_of,
			"progress": 0,
			"progress_message": "Queued",
		},
	)
	_enqueue(name, enqueue_after_commit=True)
	return {"success": True, "queued": True, "export_job": name}


def _job_id(name):
	"""The worker job's id, so the recovery sweep can ask whether the attempt is still running."""
	return f"packet-job-{name}"


def _enqueue(name, **kwargs):
	frappe.enqueue(
		RUN,
		packet_job=name,
		queue="long",
		timeout=TIMEOUT,
		job_id=_job_id(name),
		deduplicate=True,
		**kwargs,
	)


def _worker_status(name):
	"""The worker job's status ("queued", "started", "finished", "failed"...), None when there is
	no such job (the worker died or it was never queued), "unknown" when it cannot be looked up."""
	try:
		from frappe.utils.background_jobs import get_job_status

		status = get_job_status(_job_id(name))
	except Exception:
		return "unknown"
	return str(getattr(status, "value", status)) if status else None


def run(packet_job):
	"""Only the first worker claims an attempt; a crash is retried as a new job."""
	job_name = packet_job
	from illumenate_lighting.illumenate_lighting.portal.packets import generate

	frappe.db.sql("select name from `tabilL-Export-Job` where name=%s for update", job_name)
	job = frappe.get_doc(DOCTYPE, job_name)
	if job.export_type not in TYPES or job.status != "QUEUED":
		return
	frappe.db.set_value(
		DOCTYPE,
		job.name,
		{
			"status": "RUNNING",
			"started_on": frappe.utils.now(),
			"progress": 5,
			"progress_message": "Preparing member documents",
		},
	)
	frappe.db.commit()
	actor = frappe.session.user
	try:
		if not frappe.db.get_value("User", job.requested_by, "enabled"):
			raise PermissionError("Requester is disabled")
		frappe.set_user(job.requested_by)
		_access(job.schedule)
		if (
			str(frappe.db.get_value("ilL-Project-Fixture-Schedule", job.schedule, "modified"))
			!= job.source_revision
		):
			raise ValueError("Schedule changed after this request. Generate a new packet.")
		options = json.loads(job.packet_options)
		generate(job.schedule, job.export_type, options["include_cover"], job_name=job.name)
		frappe.db.commit()
	except InterruptedPacket:
		frappe.db.rollback()
	except Exception as error:
		frappe.db.rollback()
		try:
			lock_running(job.name)
		except InterruptedPacket:
			frappe.db.rollback()
			return
		frappe.db.set_value(
			DOCTYPE,
			job.name,
			{"status": "FAILED", "error_log": str(error), "progress_message": "Failed; review and retry"},
		)
		frappe.db.commit()
	finally:
		frappe.set_user(actor)


@frappe.whitelist()
def status(job_name):
	"""What the portal shows while a packet runs. Omissions and warnings stay on the job for staff."""
	job = frappe.get_doc(DOCTYPE, job_name)
	_access(job.schedule)
	if job.export_type not in TYPES:
		raise ValueError("This is not a packet job")
	ready = job.status in ("COMPLETE", "INCOMPLETE")
	return {
		"success": True,
		"export_job": job.name,
		# A packet with issues is still the customer's finished document.
		"status": "COMPLETE" if ready else job.status,
		"progress": job.progress or 0,
		"message": job.progress_message,
		"error": job.error_log if job.status == "FAILED" else None,
		"file_url": job.output_file if ready else None,
	}


@frappe.whitelist(methods=["POST"])
def retry(job_name):
	job = frappe.get_doc(DOCTYPE, job_name)
	_access(job.schedule)
	if job.status not in ("FAILED", "INCOMPLETE") or job.export_type not in TYPES:
		raise ValueError("Only a failed packet can be retried")
	return request(
		job.schedule,
		job.export_type,
		json.loads(job.packet_options or "{}").get("include_cover", True),
		retry_of=job.name,
	)


@frappe.whitelist(methods=["POST"])
def issue(job_name):
	"""Freeze an identified complete packet; issuing does not send any messages."""
	from illumenate_lighting.illumenate_lighting.portal.access import can_edit_schedule
	from illumenate_lighting.illumenate_lighting.portal.staff import allowed

	job = frappe.get_doc(DOCTYPE, job_name)
	_access(job.schedule)
	if not (
		allowed("engineering")
		or can_edit_schedule(frappe.get_doc("ilL-Project-Fixture-Schedule", job.schedule))
	):
		frappe.throw("Packet issuance requires schedule editor access", frappe.PermissionError)
	frappe.db.sql("select name from `tabilL-Export-Job` where name=%s for update", job_name)
	job.reload()
	# A standard submittal with staff-only issues is still the document the customer issues.
	if job.status not in ("COMPLETE", "INCOMPLETE") or not job.output_sha256 or not job.manifest_json:
		raise ValueError("Only a finished verified packet can be issued")
	file_name = frappe.db.get_value(
		"File",
		{
			"file_url": job.output_file,
			"is_private": 1,
			"attached_to_doctype": DOCTYPE,
			"attached_to_name": job.name,
		},
		"name",
	)
	if (
		not file_name
		or hashlib.sha256(frappe.get_doc("File", file_name).get_content()).hexdigest() != job.output_sha256
	):
		raise ValueError("Packet bytes no longer match the verified result; generate a new packet")
	if not job.get("issued_on"):
		frappe.db.set_value(
			DOCTYPE, job.name, {"issued_on": frappe.utils.now(), "issued_by": frappe.session.user}
		)
	return {"success": True, "export_job": job.name, "sha256": job.output_sha256}


# Staff who prepare submittals; any of them may download a packet's documents (source_documents).
SOURCE_STAFF = ("engineering", "design_review", "sales", "support")


def _zip_name(order, entry, file_name):
	"""``03 WALL KIT-SH01-FR-PV-SV.pdf``: packet order, Type and part number, the file's extension."""
	label = " ".join(str(value) for value in (entry.get("designation"), entry.get("part_number")) if value)
	label = re.sub(r"[^A-Za-z0-9 ._()-]+", "-", label).strip(" .-")[:120] or "document"
	extension = os.path.splitext(file_name or "")[1].lower() or ".pdf"
	return f"{order:02d} {label}{extension}"


@frappe.whitelist()
def source_documents(job_name):
	"""The documents a packet attempt prepared, as a zip in packet order, for staff to put together
	by hand when the packet itself cannot be built. ``contents.csv`` lists each with its pages.

	The documents are the ones pinned to the attempt (filled spec sheets and literature, scripts
	removed); the cover, schedule and contents pages are not included. Staff only (``SOURCE_STAFF``).
	"""
	from illumenate_lighting.illumenate_lighting.portal.staff import allowed

	if not any(allowed(capability) for capability in SOURCE_STAFF):
		frappe.throw("A packet's source documents are for ilLumenate staff", frappe.PermissionError)
	job = frappe.get_doc(DOCTYPE, job_name)
	if job.export_type not in TYPES:
		raise ValueError("This is not a packet job")
	included = sorted(
		(entry for entry in json.loads(job.manifest_json or "[]") if entry.get("status") == "included"),
		key=lambda entry: entry.get("page_start") or 0,
	)
	if not included:
		raise ValueError("This packet attempt prepared no documents; retry it first")
	rows = [["order", "pages", "type", "part_number", "quantity", "file", "note"]]
	with tempfile.TemporaryFile() as archive:
		with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as bundle:
			for order, entry in enumerate(included, 1):
				pages = (
					f"{entry.get('page_start')}-{entry.get('page_end')}" if entry.get("page_start") else ""
				)
				row = [
					order,
					pages,
					entry.get("designation"),
					entry.get("part_number"),
					entry.get("quantity"),
				]
				file = frappe.get_doc("File", entry["source_file"]) if entry.get("source_file") else None
				if not file or (file.attached_to_doctype, file.attached_to_name) != (DOCTYPE, job.name):
					rows.append([*row, "", "not pinned to this packet attempt"])
					continue
				path = file.get_full_path()
				if not os.path.exists(path):
					rows.append([*row, "", "file missing on disk"])
					continue
				name = _zip_name(order, entry, file.file_name)
				# Read and written in chunks: the documents are never all in memory.
				bundle.write(path, name)
				rows.append([*row, name, ""])
			text = io.StringIO()
			csv.writer(text).writerows(rows)
			bundle.writestr("contents.csv", text.getvalue())
		archive.seek(0)
		content = archive.read()
	frappe.local.response.filename = f"{job.name}-source-documents.zip"
	frappe.local.response.filecontent = content
	frappe.local.response.type = "download"


def recover():
	"""Requeue committed requests after broker failure and expose abandoned worker attempts.

	Ages are measured in Python against the site's clock. ``started_on`` holds site time
	(America/Los_Angeles) and the database's NOW() is UTC, so comparing the two in SQL made every
	running packet look hours old: each one still running at the next five-minute tick was failed
	as interrupted, which is how large packets kept failing.
	"""
	from frappe.utils import get_datetime, now_datetime

	for job in frappe.get_all(
		DOCTYPE, filters={"export_type": ["in", TYPES], "status": "QUEUED"}, pluck="name", limit=100
	):
		# Deduplicated by job id: a request still waiting for a worker is not queued twice.
		_enqueue(job)
	now = get_datetime(now_datetime())
	for job in frappe.get_all(
		DOCTYPE,
		filters={"export_type": ["in", TYPES], "status": "RUNNING"},
		fields=["name", "started_on"],
		limit=100,
	):
		age = (now - get_datetime(job.started_on)).total_seconds() if job.started_on else STALE
		if age < LOST:
			continue
		if age < STALE and _worker_status(job.name) in ALIVE:
			continue
		frappe.db.sql(
			"""update `tabilL-Export-Job` set status='FAILED', error_log=%s,
			progress_message='Interrupted; retry available' where name=%s and status='RUNNING'""",
			(INTERRUPTED, job.name),
		)
	return True
