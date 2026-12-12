"""Media in Catalog Studio (PDR R16, WP 2.4).

Inline uploads: a file dropped on an Attach or Attach Image cell is uploaded as a *private* File
attached to the changeset (``stage``), so nothing is public before Apply. On Apply the engine
copies each staged file the changeset uses into a public File attached to the record and field
(``publish``), and the record stores the public URL. Validate and Dry Run keep the private URL.

The bulk media manifest (``api/media_manifest.py``) runs after the operations, in the same
transaction; its rows are kept on the changeset as ``media_json`` ({"rows": [...], "zip": url}).
"""

import json
from pathlib import PurePosixPath

from illumenate_lighting.illumenate_lighting.catalog_studio import ops

ATTACH = {"Attach", "Attach Image"}
CHANGESET = "ilL-Catalog-Changeset"
ZIP_BYTES = 512 * 1024 * 1024


def attach_values(doctype, values, schema, path=""):
	"""Yield (path, fieldname, value, row) for every Attach value in a record and its child rows."""
	for field in schema["doctypes"].get(doctype, {}).get("fields", []):
		key, value = field["fieldname"], values.get(field["fieldname"])
		if value in (None, ""):
			continue
		if field["fieldtype"] in ops.TABLES and isinstance(value, list):
			for i, row in enumerate(value):
				if isinstance(row, dict):
					yield from attach_values(field["options"], row, schema, f"{path}{key}[{i}].")
		elif field["fieldtype"] in ATTACH and isinstance(value, str):
			yield f"{path}{key}", key, value, values


def staged_urls(doctype, values, schema, staged):
	"""Staged file URLs a record uses: {url: [fieldname, ...]}."""
	found = {}
	for _path, fieldname, value, _row in attach_values(doctype, values, schema):
		if value in staged:
			found.setdefault(value, []).append(fieldname)
	return found


def replace_urls(doctype, values, schema, urls):
	"""A copy of ``values`` with Attach values in ``urls`` ({old: new}) replaced, child rows included."""
	result = dict(values)
	for field in schema["doctypes"].get(doctype, {}).get("fields", []):
		key, value = field["fieldname"], values.get(field["fieldname"])
		if field["fieldtype"] in ops.TABLES and isinstance(value, list):
			result[key] = [
				replace_urls(field["options"], row, schema, urls) if isinstance(row, dict) else row
				for row in value
			]
		elif field["fieldtype"] in ATTACH and value in urls:
			result[key] = urls[value]
	return result


def parse_media(text):
	"""{"rows": [...], "zip": str|None} from a changeset's media_json; empty when unset."""
	try:
		value = json.loads(text if isinstance(text, str) and text else "{}")
	except ValueError:
		value = {}
	if not isinstance(value, dict):
		value = {}
	rows = value.get("rows") if isinstance(value.get("rows"), list) else []
	zip_ = value.get("zip") if isinstance(value.get("zip"), str) and value.get("zip").strip() else None
	return {"rows": rows, "zip": zip_}


# ---------------------------------------------------------------- site


def stage(changeset, filename, content):
	"""Save an upload as a private File attached to the changeset. Returns its summary."""
	import frappe

	from illumenate_lighting.illumenate_lighting.portal.file_validation import validate_content

	filename = PurePosixPath((filename or "").replace("\\", "/")).name
	if filename.lower().endswith(".zip"):
		import io
		import zipfile

		if len(content) > ZIP_BYTES or not zipfile.is_zipfile(io.BytesIO(content)):
			raise ValueError("A media ZIP must be a valid .zip file of at most 512 MiB")
	else:
		validate_content(filename, content)
	doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": content,
			"is_private": 1,
			"attached_to_doctype": CHANGESET,
			"attached_to_name": changeset,
		}
	)
	doc.flags.ignore_permissions = True  # The caller checked write access to the changeset.
	doc.insert()
	return {
		"name": doc.name,
		"file_url": doc.file_url,
		"file_name": doc.file_name,
		"file_size": doc.file_size,
	}


def staged(changeset):
	"""{file_url: File name} of the private files staged on a changeset."""
	import frappe

	rows = frappe.get_all(
		"File",
		filters={"attached_to_doctype": CHANGESET, "attached_to_name": changeset, "is_private": 1},
		fields=["name", "file_url"],
		limit_page_length=0,
	)
	return {row.file_url: row.name for row in rows if row.file_url}


def publish(urls, staged_files, new_files):
	"""Public copies of staged files. Returns {private url: (public url, File name)}; paths of files
	newly written to disk go to ``new_files`` so a rollback can remove them."""
	import frappe

	from illumenate_lighting.illumenate_lighting.api.media_manifest import _existing_public_url

	published = {}
	for url in urls:
		source = frappe.get_doc("File", staged_files[url])
		content = source.get_content()
		if isinstance(content, str):
			content = content.encode("utf-8")
		existed = _existing_public_url(content)
		doc = frappe.get_doc(
			{"doctype": "File", "file_name": source.file_name, "content": content, "is_private": 0}
		)
		doc.flags.ignore_permissions = True
		doc.insert()
		if not existed:
			try:
				new_files.append(doc.get_full_path())
			except Exception:
				pass
		published[url] = (doc.file_url, doc.name)
	return published


def attach_published(published, fields, doctype, name):
	"""Point the new public files at the record they now belong to."""
	import frappe

	for url, (_public, file_name) in published.items():
		field = (fields.get(url) or [None])[0]
		frappe.db.set_value(
			"File",
			file_name,
			{"attached_to_doctype": doctype, "attached_to_name": name, "attached_to_field": field},
			update_modified=False,
		)
