"""Revision-fenced gallery publication (docs/WEBFLOW_GALLERY_SYNC.md sections 5.2, 6, 6a, 7).

A parallel copy of the product flow in ``api/publication.py``, which is not touched. Remote writes
are claimed by n8n. Every call is one Frappe transaction; no network call or internal commit occurs
while holding row locks. A job freezes the payload and its brand configuration.
"""

import json
import re
import secrets
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

from illumenate_lighting.illumenate_lighting import webflow_notify
from illumenate_lighting.illumenate_lighting.api.configuration_contract import canonical_json, fingerprint
from illumenate_lighting.illumenate_lighting.api.gallery_products import product_item_id
from illumenate_lighting.illumenate_lighting.api.gallery_projection import build_payload
from illumenate_lighting.illumenate_lighting.api.gallery_readiness import evaluate
from illumenate_lighting.illumenate_lighting.api.gallery_schema import gallery_status
from illumenate_lighting.illumenate_lighting.api.publication_contract import (
	RETRY_MINUTES,
	callback_disposition,
	failure_reason,
	next_retry,
)
from illumenate_lighting.illumenate_lighting.api.webflow_brand import get_default_brand, resolve_brand
from illumenate_lighting.illumenate_lighting.portal.staff import require, require_catalog_reader

GALLERY = "ilL-Webflow-Gallery"
STATE = "ilL-Gallery-Publication"
JOB = "ilL-Gallery-Publish-Job"
PRODUCT = "ilL-Webflow-Product"
SYNC_STATE = "ilL-Child-Webflow-Sync-State"
SERIES = "ilL-Attribute-Series"
LEASE_MINUTES = 5
# Site config: absolute https URL of the gallery workflow's webhook (docs/WEBFLOW_GALLERY_SYNC.md 6b).
WEBHOOK_KEY = "n8n_gallery_webhook_url"
# Gallery wording for failure codes whose shared text names a product or is missing; every other
# code uses the shared publication_contract.failure_reason.
GALLERY_REASONS = {
	"identity-conflict": "more than one Webflow item matches this gallery; reconcile it",
	"lookup-incomplete": "the Webflow collection has too many items to search; ask an administrator",
	"readiness": "the gallery is not ready to sync",
}


def _save(doc):
	doc.flags.publication_write = True
	return doc.save(ignore_permissions=True) if not doc.is_new() else doc.insert(ignore_permissions=True)


def _locked(gallery, brand):
	frappe.db.sql("select name from `tabilL-Webflow-Gallery` where name=%s for update", gallery)
	doc = frappe.get_doc(GALLERY, gallery)
	config = resolve_brand(brand, allow_inactive=True)
	brand = config["brand_code"]
	key = fingerprint([gallery, brand])
	name = frappe.db.get_value(STATE, {"scope_key": key}, "name")
	if name:
		frappe.db.sql("select name from `tabilL-Gallery-Publication` where name=%s for update", name)
		state = frappe.get_doc(STATE, name)
	else:
		# An imported gallery (spec section 9a) already knows its Webflow item.
		remote_id = frappe.db.get_value(
			SYNC_STATE, {"parent": gallery, "parenttype": GALLERY, "brand": brand}, "webflow_item_id"
		)
		state = _save(
			frappe.get_doc(
				{
					"doctype": STATE,
					"scope_key": key,
					"gallery": gallery,
					"brand": brand,
					"state": "NEEDS_REVIEW",
					"remote_item_id": remote_id,
				}
			)
		)
	return doc, state, config


def _record_sync(job, state):
	"""Mirror a job's outcome onto the gallery's sync_targets row for its brand.

	The row is written directly: saving the gallery would mark its publication unreviewed.
	"""
	status = {"COMPLETE": "Synced", "FAILED": "Error"}.get(job.state, "Pending")
	values = {"sync_status": status, "sync_error_message": job.last_error if status == "Error" else None}
	if state.remote_item_id:
		values["webflow_item_id"] = state.remote_item_id
	if status == "Synced":
		values["last_synced_at"] = now_datetime()
	row = {
		"parent": state.gallery,
		"parenttype": GALLERY,
		"parentfield": "sync_targets",
		"brand": state.brand,
	}
	name = frappe.db.get_value(SYNC_STATE, row, "name")
	if name:
		frappe.db.set_value(SYNC_STATE, name, values)
		return
	idx = frappe.db.count(SYNC_STATE, {"parent": state.gallery, "parenttype": GALLERY}) + 1
	frappe.get_doc({"doctype": SYNC_STATE, "idx": idx, **row, **values}).db_insert()


def _targeted(gallery, brand):
	"""Target brand rows when there are any, else the default brand only."""
	rows = gallery.get("target_brands") or []
	if rows:
		return any(row.get("brand") == brand and row.get("enabled") for row in rows)
	return brand == get_default_brand()


def _product_refs(gallery, brand):
	"""{product: {"name", "slug", "webflow_item_id"}}; the item ID comes from ``product_item_id`` (spec 6a)."""
	refs = {}
	default_brand = get_default_brand()
	for row in gallery.get("products_used") or []:
		product = row.get("product")
		if not product or product in refs:
			continue
		item_id = product_item_id(product, brand, default_brand)
		found = frappe.db.get_value(PRODUCT, product, ["product_name", "product_slug"], as_dict=True) or {}
		refs[product] = {
			"name": found.get("product_name") or product,
			"slug": found.get("product_slug") or None,
			"webflow_item_id": item_id or None,
		}
	return refs


def _refresh(doc, state, config):
	gallery = doc.as_dict()
	refs = _product_refs(gallery, state.brand)
	active_series = set(frappe.get_all(SERIES, filters={"is_active": 1}, pluck="name"))
	readiness = evaluate(gallery, config=config, product_refs=refs, active_series=active_series)
	targeted = _targeted(gallery, state.brand)
	if not targeted:
		readiness["issues"].append(
			{
				"record": state.brand,
				"field": "target_brands",
				"message": "This gallery does not target the brand.",
			}
		)
	readiness["ready"] = not readiness["issues"]
	payload = build_payload(gallery, base_url=config.get("erpnext_base_url") or "", product_refs=refs)
	payload["active"] = bool(gallery.get("is_active") and targeted)
	payload["brand"] = {
		"brand_code": config.get("brand_code"),
		"webflow_site_id": config.get("webflow_site_id"),
		"galleries_collection_id": (config.get("collections") or {}).get("Galleries"),
		"erpnext_base_url": config.get("erpnext_base_url"),
	}
	# Spec 6a: the hash covers each product's Webflow item ID and name, so a product change
	# between request and claim supersedes the job.
	dependencies = {**readiness["dependencies"], "product_refs": refs}
	state.current_hash = fingerprint({"payload": payload, "dependencies": dependencies})
	state.readiness_json = canonical_json({key: readiness[key] for key in ("ready", "issues", "warnings")})
	state.dependencies_json = canonical_json(dependencies)
	if state.approved_hash != state.current_hash:
		state.state = "NEEDS_REVIEW"
	elif state.state == "NEEDS_REVIEW":
		# Any save sets NEEDS_REVIEW (invalidate_gallery); a save that changed nothing sent restores
		# the state from the hashes. QUEUED, FAILED and RETIRED are never overwritten here.
		if state.live_hash == state.current_hash:
			state.state = "LIVE"
		elif state.staged_hash == state.current_hash:
			state.state = "STAGED"
	_save(state)
	return payload, readiness


def _receipt(state):
	return {
		key: state.get(key)
		for key in (
			"name",
			"gallery",
			"brand",
			"state",
			"current_hash",
			"approved_hash",
			"staged_hash",
			"live_hash",
			"live_hidden",
			"remote_item_id",
			"last_error",
		)
	}


@frappe.whitelist(methods=["POST"])
def inspect(gallery, brand):
	require_catalog_reader()
	doc, state, config = _locked(gallery, brand)
	_, readiness = _refresh(doc, state, config)
	return {**_receipt(state), "readiness": readiness}


@frappe.whitelist(methods=["POST"])
def request(gallery, brand, operation, expected_hash, hidden=0):
	require("catalog")
	hidden = str(hidden).strip().lower() in ("1", "true", "yes")
	if operation not in ("STAGE", "PUBLISH", "RETIRE"):
		frappe.throw(_("Choose a supported publication action"))
	doc, state, config = _locked(gallery, brand)
	payload, readiness = _refresh(doc, state, config)
	if state.current_hash != expected_hash:
		frappe.throw(_("Gallery or its products changed; inspect the current revision first"))
	if operation == "RETIRE":
		if payload["active"] or not config.get("sync_enabled"):
			frappe.throw(
				_("Deactivate the gallery or its brand target before retirement, and enable synchronization")
			)
	else:
		if not payload["active"] or not readiness["ready"]:
			frappe.throw(_("Resolve gallery readiness issues before publication"))
		# A gallery that has been live (and not retired) already has its Webflow item, and a PUBLISH job
		# writes the whole item before it publishes it, so an edit can go straight live without a draft.
		# A gallery never published, or retired since, still needs its revision staged first.
		was_live = bool(state.live_hash and state.remote_item_id)
		if (
			operation == "PUBLISH"
			and not was_live
			and (
				state.staged_hash != expected_hash
				or state.approved_hash != expected_hash
				or not state.remote_item_id
			)
		):
			frappe.throw(_("Stage this approved revision before publishing"))
	# Only a PUBLISH job says whether the live item is hidden from the public list. It is part of the
	# job's frozen payload (and so of payload_hash) but not of the revision hash: showing a hidden
	# gallery needs no new staging.
	if operation == "PUBLISH":
		payload["hidden_from_public"] = hidden
	state.approved_hash, state.approved_by, state.approved_on = (
		expected_hash,
		frappe.session.user,
		now_datetime(),
	)
	# A double click returns the job still queued or running for this revision. Any other earlier
	# job (complete, failed, superseded) does not block a new request for the same revision: after
	# retire and reactivation, or A -> B -> A, the unchanged revision must be requestable again.
	existing = frappe.db.get_value(
		JOB,
		{
			"publication": state.name,
			"operation": operation,
			"revision_hash": expected_hash,
			"payload_hash": fingerprint(payload),
			"state": ["in", ["QUEUED", "RUNNING"]],
		},
		"name",
	)
	if existing:
		_save(state)
		# Approving again re-sends the nudge, in case n8n was down the first time.
		nudge(state.brand)
		return {"job": existing, **_receipt(state)}
	# A retry still waiting from an earlier request would run after this one and undo it (a STAGE retry
	# after a Publish sets the gallery back to Staged), so the new request replaces it.
	for name in frappe.get_all(
		JOB,
		filters={"publication": state.name, "state": "FAILED", "next_attempt_on": ["is", "set"]},
		pluck="name",
	):
		stale = frappe.get_doc(JOB, name)
		stale.state, stale.next_attempt_on = "SUPERSEDED", None
		_save(stale)
	# The publication row is locked, so the count is stable; it keeps request_key unique.
	earlier = frappe.db.count(JOB, {"publication": state.name, "operation": operation})
	key = fingerprint([state.name, operation, expected_hash, earlier])
	job = _save(
		frappe.get_doc(
			{
				"doctype": JOB,
				"gallery": doc.name,
				"brand": state.brand,
				"publication": state.name,
				"operation": operation,
				"revision_hash": expected_hash,
				"payload_json": canonical_json(payload),
				"payload_hash": fingerprint(payload),
				"request_key": key,
				"requested_by": frappe.session.user,
				"started_by": frappe.session.user,
				"state": "QUEUED",
			}
		)
	)
	state.state = "QUEUED"
	_save(state)
	nudge(state.brand)
	return {"job": job.name, **_receipt(state)}


def _job_locked(name):
	row = frappe.db.get_value(JOB, name, ["gallery", "brand"], as_dict=True)
	if not row:
		frappe.throw(_("Publication job unavailable"))
	doc, state, config = _locked(row.gallery, row.brand)
	frappe.db.sql("select name from `tabilL-Gallery-Publish-Job` where name=%s for update", name)
	return frappe.get_doc(JOB, name), doc, state, config


@frappe.whitelist(methods=["POST"])
def claim(brand, limit=1):
	require("integration")
	limit = max(1, min(int(limit), 10))
	now = now_datetime()
	jobs = frappe.db.sql(
		"""select name from `tabilL-Gallery-Publish-Job` where brand=%s and
		(state='QUEUED' or (state='FAILED' and next_attempt_on<=%s)
		or (state='RUNNING' and lease_expires<=%s)) order by creation asc limit 200""",
		(brand, now, now),
		as_dict=True,
	)
	claimed = []
	for row in jobs:
		job, doc, state, config = _job_locked(row.name)
		if job.state == "RUNNING" and job.lease_expires and get_datetime(job.lease_expires) > now:
			continue
		if job.state == "FAILED" and (not job.next_attempt_on or get_datetime(job.next_attempt_on) > now):
			continue
		if job.state not in ("QUEUED", "FAILED", "RUNNING"):
			continue
		_, readiness = _refresh(doc, state, config)
		if job.revision_hash != state.current_hash or state.approved_hash != state.current_hash:
			job.state = "SUPERSEDED"
			_save(job)
			continue
		if job.operation != "RETIRE" and not readiness["ready"]:
			if job.state == "FAILED" and job.next_attempt_on:
				# A retry cannot send a gallery that is no longer ready: stop and notify once.
				job.next_attempt_on = None
				job.last_error = state.last_error = "Publication failed (readiness: the gallery is not ready)"
				_save(job)
				_save(state)
				_record_sync(job, state)
				_notify_if_final(job)
			continue
		busy = frappe.db.exists(
			JOB, {"publication": state.name, "name": ["!=", job.name], "state": "RUNNING"}
		)
		if busy:
			continue
		job.state, job.lease_token = "RUNNING", secrets.token_hex(24)
		job.lease_expires = now + timedelta(minutes=LEASE_MINUTES)
		job.attempts = int(job.attempts or 0) + 1
		_save(job)
		claimed.append(
			{
				"job": job.name,
				"token": job.lease_token,
				"operation": job.operation,
				"revision_hash": job.revision_hash,
				"payload_hash": job.payload_hash,
				"remote_item_id": state.remote_item_id,
				"payload": json.loads(job.payload_json),
			}
		)
		if len(claimed) >= limit:
			break
	return {"jobs": claimed}


@frappe.whitelist(methods=["POST"])
def acknowledge(
	job,
	token,
	revision_hash,
	payload_hash,
	remote_item_id=None,
	outcome="success",
	error_code=None,
	retry_after=None,
):
	require("integration")
	job, doc, state, config = _job_locked(job)
	_refresh(doc, state, config)
	try:
		disposition = callback_disposition(
			job.as_dict(),
			token=token,
			revision_hash=revision_hash,
			payload_hash=payload_hash,
			current_hash=state.current_hash,
		)
	except ValueError as exc:
		frappe.throw(str(exc))
	if disposition == "duplicate":
		if (job.remote_item_id or "") != (remote_item_id or "") or outcome != "success":
			frappe.throw(_("Conflicting callback for completed job"))
		return {"job": job.name, "state": job.state, "duplicate": True}
	if outcome not in ("success", "error"):
		frappe.throw(_("Unsupported callback outcome"))
	if remote_item_id:
		if not re.fullmatch(r"[a-fA-F0-9]{24}", remote_item_id):
			frappe.throw(_("Invalid remote item ID"))
		if state.remote_item_id and state.remote_item_id != remote_item_id:
			frappe.throw(_("Remote identity conflict requires reconciliation"))
		state.remote_item_id = job.remote_item_id = remote_item_id
	if disposition == "superseded":
		job.state = "SUPERSEDED"
		state.last_error = "A remote operation completed for an older revision; stage the current revision."
	elif outcome == "error":
		_fail(job, state, error_code, retry_after)
	else:
		if job.operation != "RETIRE" and not state.remote_item_id:
			frappe.throw(_("Successful publication requires a remote item ID"))
		job.state, job.completed_on = "COMPLETE", now_datetime()
		job.result_json = canonical_json({"remote_item_id": state.remote_item_id, "operation": job.operation})
		job.last_error = state.last_error = None
		if job.operation == "STAGE":
			state.staged_hash, state.staged_on, state.state = revision_hash, now_datetime(), "STAGED"
		elif job.operation == "PUBLISH":
			# The publish wrote this revision to the Webflow item, so it is also the staged revision.
			state.staged_hash = revision_hash
			state.live_hash, state.published_on, state.state = revision_hash, now_datetime(), "LIVE"
			state.live_hidden = 1 if json.loads(job.payload_json).get("hidden_from_public") else 0
		else:
			state.live_hash, state.staged_hash, state.state = None, None, "RETIRED"
			state.live_hidden = 0
	_save(job)
	_save(state)
	_record_sync(job, state)
	_notify_if_final(job)
	return {"job": job.name, "state": job.state, "publication": _receipt(state)}


def _reason(code):
	return GALLERY_REASONS.get(str(code).strip().lower()) or failure_reason(code)


def _fail(job, state, error_code, retry_after=None):
	"""Record a failed attempt and schedule its retry (1, 5, 15 minutes, as for products).

	A temporary failure (rate limit, timeout, connection, 5xx) gets ``next_attempt_on`` until the
	three retries are used up; a permanent one gets none. n8n claims a due retry on its next poll.
	A newer revision supersedes it at claim time, so a retry never sends an old version.
	"""
	# Do not persist remote response bodies or credentials in error fields.
	code = str(error_code or "transport")[:32]
	job.state = state.state = "FAILED"
	job.next_attempt_on = next_retry(code, job.attempts, now_datetime(), retry_after)
	message = f"Publication failed ({code}: {_reason(code)})"
	if job.next_attempt_on:
		retry = min(max(1, int(job.attempts or 1)), len(RETRY_MINUTES))
		message += f"; retry {retry} of {len(RETRY_MINUTES)} at {str(job.next_attempt_on)[11:16]}"
	elif int(job.attempts or 1) > len(RETRY_MINUTES) and next_retry(code, 1, now_datetime()):
		message += f" after {len(RETRY_MINUTES)} retries"
	job.last_error = state.last_error = message


def _notify_if_final(job):
	"""Notify a failure once it is final (permanent, or retries used up); a success is a push."""
	gallery, brand = job.get("gallery"), job.get("brand")
	if job.state == "FAILED" and not job.next_attempt_on:
		webflow_notify.notify(
			_("Webflow gallery sync failed: {0} ({1}, job {2})").format(gallery, brand, job.get("name")),
			_("{0} of gallery {1} on {2} (attempt {3}): {4}").format(
				job.get("operation"),
				gallery,
				brand,
				job.get("attempts") or 1,
				job.get("last_error") or _("Publication failed"),
			),
			GALLERY,
			gallery,
			once=True,
		)
	elif job.state == "COMPLETE":
		titles = {
			"STAGE": _("Gallery {0} is staged on Webflow"),
			"PUBLISH": _("Gallery {0} is live on Webflow"),
			"RETIRE": _("Gallery {0} was removed from Webflow"),
		}
		webflow_notify.success_push(
			job.get("started_by") or job.get("requested_by"),
			titles.get(job.get("operation"), titles["STAGE"]).format(gallery),
			_("{0} ({1}) went through.").format(gallery, brand),
			GALLERY,
			gallery,
		)


@frappe.whitelist(methods=["POST"])
def retry(job):
	require_catalog_reader()
	job, doc, state, config = _job_locked(job)
	_refresh(doc, state, config)
	if (
		job.state != "FAILED"
		or job.revision_hash != state.current_hash
		or state.approved_hash != state.current_hash
	):
		frappe.throw(_("Only a failed job for the current approved revision can be retried"))
	job.state, job.next_attempt_on = "QUEUED", None
	_save(job)
	nudge(job.brand)
	return {"job": job.name, "state": job.state}


def expire_leases(now=None):
	"""A claimed job whose lease ran out without an answer is a temporary failure ("timeout").

	Retried on the 1, 5, 15 minute schedule; notifies when the retries are used up. Run by the
	minute tick as the publication service user. Returns job names.
	"""
	require("integration")
	now = now or now_datetime()
	rows = frappe.get_all(
		JOB,
		filters={"state": "RUNNING", "lease_expires": ["<=", now]},
		pluck="name",
		order_by="lease_expires asc",
		limit_page_length=50,
	)
	expired = []
	for name in rows:
		job, _doc, state, _config = _job_locked(name)
		if job.state != "RUNNING" or not job.lease_expires or get_datetime(job.lease_expires) > now:
			continue
		job.lease_token = None
		_fail(job, state, "timeout")
		_save(job)
		_save(state)
		_record_sync(job, state)
		_notify_if_final(job)
		expired.append(job.name)
	return expired


def nudge(brand):
	"""Tell the n8n gallery workflow there is work, so it claims a job (no polling).

	Sent in the background after the request commits. It carries only the brand: n8n still claims
	the job from ERP, which keeps the revision check, the lease and the retries in one place. When
	the webhook is not configured the job waits (it is logged once a day); approving again, or a
	due retry, sends the nudge again.
	"""
	if not frappe.conf.get(WEBHOOK_KEY):
		from illumenate_lighting.illumenate_lighting.utils import log_error_once

		log_error_once(
			"gallery-webhook-unconfigured",
			"Webflow galleries: n8n webhook is not configured",
			f"Set {WEBHOOK_KEY} in site config; queued gallery jobs wait until n8n is told.",
		)
		return
	frappe.enqueue(
		"illumenate_lighting.illumenate_lighting.api.gallery_publication.send_nudge",
		queue="short",
		enqueue_after_commit=True,
		brand=brand,
	)


def send_nudge(brand):
	"""Background worker: POST the brand to the gallery workflow's webhook."""
	import requests

	from illumenate_lighting.illumenate_lighting.api import n8n_config

	try:
		response = requests.post(
			n8n_config.webhook_url(WEBHOOK_KEY),
			json={"brand": brand},
			headers=n8n_config.auth_headers(),
			timeout=30,
		)
		response.raise_for_status()
	except requests.RequestException as error:
		# The job stays queued; approving again or a due retry sends the nudge again.
		frappe.log_error(
			f"Could not tell n8n about gallery work for {brand}: {error!s}", "Webflow gallery sync"
		)


def retry_brands(now=None):
	"""Brands with a failed gallery job whose retry is due."""
	now = now or now_datetime()
	return frappe.get_all(
		JOB,
		filters={"state": "FAILED", "next_attempt_on": ["<=", now]},
		pluck="brand",
		distinct=True,
	)


def invalidate_gallery(doc, method=None):
	"""doc_events on_update: a changed gallery is visible as unreviewed before the next claim."""
	if doc.flags.get("_skip_webflow_sync") or not frappe.db.table_exists(STATE):
		return
	frappe.db.sql(
		"""update `tabilL-Gallery-Publication` set state='NEEDS_REVIEW'
		where gallery=%s""",
		doc.name,
	)
	sync_status(doc.name)


def sync_status(gallery):
	"""Store the gallery's publication status on the gallery so it can be listed and filtered."""
	if not frappe.db.exists(GALLERY, gallery):
		return
	rows = frappe.get_all(STATE, filters={"gallery": gallery}, fields=["state", "staged_hash", "live_hash", "live_hidden"])
	status = gallery_status(rows)
	if frappe.db.get_value(GALLERY, gallery, "publication_status") != status:
		frappe.db.set_value(GALLERY, gallery, "publication_status", status, update_modified=False)


def tick():
	"""scheduler_events cron every minute: expired gallery leases become "timeout" failures, and
	each brand with a retry now due is told to claim it.

	Runs as the same publication service user as the product tick (``webflow_auto_push.tick``).
	n8n does not poll: a nudge is the only thing that starts its workflow, so a due retry sends one.
	"""
	from illumenate_lighting.illumenate_lighting.portal.service_users import run_as

	try:
		with run_as("publication"):
			expire_leases()
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Webflow gallery retries: expiring leases failed")
		return
	try:
		for brand in retry_brands():
			nudge(brand)
	except Exception:
		frappe.log_error(title="Webflow gallery retries: telling n8n failed")
