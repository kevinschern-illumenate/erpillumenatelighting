"""Remove JavaScript from PDFs the app generates or pins, so Frappe will store them.

Frappe refuses any PDF whose document catalog or pages reach a ``/JS`` entry ("This PDF cannot
be uploaded as it contains unsafe content", ``File.check_content`` -> ``pdf_contains_js``).
The generated spec sheets (n8n plus the PDF generator) carry scripts that only matter in a
PDF viewer: the document JavaScript ``ill_no_field_highlight`` and calculate actions (``/AA
/C``) on the form widgets. A packet is a static document, so those scripts are dropped rather
than the file refused.

``strip_javascript`` walks the same objects Frappe does (from the catalog and from each page,
skipping ``/Parent``) and removes every reference to a JavaScript action: a dictionary entry
or array item whose value is an action holding ``/JS``, and the ``/JavaScript`` name tree in
``/Names``. Everything else, page content included, is kept. It needs only pypdf and has no
Frappe lookups.
"""

import io

_SKIP = ("/Parent",)


def _resolve(obj):
	from pypdf.generic import IndirectObject

	return obj.get_object() if isinstance(obj, IndirectObject) else obj


def _key(obj):
	from pypdf.generic import IndirectObject

	return (obj.idnum, obj.generation) if isinstance(obj, IndirectObject) else None


def _is_script(obj):
	from pypdf.generic import DictionaryObject

	value = _resolve(obj)
	return isinstance(value, DictionaryObject) and ("/JS" in value or value.get("/S") == "/JavaScript")


def _walk(obj, seen, strip):
	"""Return True when a script is reachable from ``obj``; with ``strip``, remove each one."""
	from pypdf.generic import ArrayObject, DictionaryObject, NameObject

	key = _key(obj)
	if key is not None:
		if key in seen:
			return False
		seen.add(key)
	value = _resolve(obj)
	found = False
	if isinstance(value, DictionaryObject):
		if "/JS" in value:
			# The object itself is a script action (reached as the root or a page).
			if not strip:
				return True
			del value[NameObject("/JS")]
			found = True
		for name in list(value.keys()):
			if name in _SKIP:
				continue
			child = value[name]
			if name == "/JavaScript" or _is_script(child):
				if not strip:
					return True
				del value[NameObject(name)]
				found = True
				continue
			if _walk(child, seen, strip):
				if not strip:
					return True
				found = True
		if strip and "/Names" in value:
			names = _resolve(value["/Names"])
			if isinstance(names, DictionaryObject) and not len(names):
				del value[NameObject("/Names")]
		if strip and "/AA" in value:
			actions = _resolve(value["/AA"])
			if isinstance(actions, DictionaryObject) and not len(actions):
				del value[NameObject("/AA")]
	elif isinstance(value, ArrayObject):
		index = 0
		while index < len(value):
			child = value[index]
			if _is_script(child):
				if not strip:
					return True
				del value[index]
				found = True
				continue
			if _walk(child, seen, strip):
				if not strip:
					return True
				found = True
			index += 1
	return found


def _scan(root, pages, strip):
	seen = set()
	found = _walk(root, seen, strip)
	if found and not strip:
		return True
	for page in pages:
		# Frappe checks each page with its own seen set; a page is reached from the catalog too.
		if _walk(page, set() if not strip else seen, strip):
			if not strip:
				return True
			found = True
	return found


def is_pdf(content):
	return isinstance(content, bytes | bytearray) and bytes(content[:1024]).lstrip().startswith(b"%PDF")


def contains_javascript(content):
	"""True when Frappe would refuse ``content`` for its JavaScript."""
	from pypdf import PdfReader

	try:
		reader = PdfReader(io.BytesIO(content))
		return _scan(reader.trailer.get("/Root", {}), reader.pages, strip=False)
	except Exception:
		# Unreadable or encrypted: Frappe treats these as script-free too.
		return False


def strip_javascript(content):
	"""Return ``content`` with every JavaScript action removed; unchanged when it has none."""
	if not is_pdf(content) or not contains_javascript(content):
		return content
	from pypdf import PdfReader, PdfWriter

	reader = PdfReader(io.BytesIO(content))
	writer = PdfWriter(clone_from=reader)
	_scan(writer._root_object, writer.pages, strip=True)
	output = io.BytesIO()
	writer.write(output)
	return output.getvalue()
