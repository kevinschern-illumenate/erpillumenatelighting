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


def _find(starts, strip):
	"""True when a script is reachable from ``starts``; with ``strip``, remove each one.

	Iterative, and on the raw (unresolved) entries: pypdf's ``dict[key]`` resolves an indirect
	reference, which would hide it from ``seen`` and loop forever on cycles such as an
	outline's ``/Next`` and ``/Prev`` (the first fix did that on real sheets).
	"""
	from pypdf.generic import ArrayObject, DictionaryObject, NameObject

	seen = set()
	stack = list(starts)
	found = False
	tidy = []
	while stack:
		obj = stack.pop()
		key = _key(obj)
		if key is not None:
			if key in seen:
				continue
			seen.add(key)
		value = _resolve(obj)
		if isinstance(value, DictionaryObject):
			if "/JS" in value:
				# The object itself is a script action (reached as the root or a page).
				if not strip:
					return True
				del value[NameObject("/JS")]
				found = True
			for name, child in list(dict.items(value)):
				if name in _SKIP:
					continue
				if name == "/JavaScript" or _is_script(child):
					if not strip:
						return True
					del value[NameObject(name)]
					found = True
					continue
				if name in ("/Names", "/AA"):
					tidy.append((value, name))
				stack.append(child)
		elif isinstance(value, ArrayObject):
			kept = [child for child in list.__iter__(value) if not _is_script(child)]
			if len(kept) != len(value):
				if not strip:
					return True
				value[:] = kept
				found = True
			stack.extend(kept)
	for parent, name in tidy:
		# A /Names or /AA left empty once its scripts are gone.
		child = _resolve(dict.get(parent, name)) if name in parent else None
		if isinstance(child, DictionaryObject) and not len(child):
			del parent[NameObject(name)]
	return found


def _scan(root, pages, strip):
	return _find([root, *pages], strip)


def is_pdf(content):
	return isinstance(content, bytes | bytearray) and bytes(content[:1024]).lstrip().startswith(b"%PDF")


def contains_javascript(content):
	"""True when Frappe would refuse ``content`` for its JavaScript."""
	from pypdf import PdfReader
	from pypdf.errors import FileNotDecryptedError, PdfReadError

	try:
		reader = PdfReader(io.BytesIO(content))
		return _scan(reader.trailer.get("/Root", {}), reader.pages, strip=False)
	except (FileNotDecryptedError, PdfReadError):
		# Encrypted or unreadable: Frappe treats these as script-free too.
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
