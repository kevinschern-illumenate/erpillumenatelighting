"""The Command Center's page assets, read from the app and inlined into the gated page.

The page JS is kept as one file per area under ``page/src/`` (``00-header.js`` opens the closure,
``99-init.js`` closes it). They are joined in file-name order, so the browser still runs one function
with shared state, while each area can be edited on its own. Styles are ``tokens.css`` (design tokens,
font, dark theme), ``cc.css`` (the components and views) and ``shell.css`` (the sidebar shell).

No Frappe import: unit tests and the Node smoke test use the same join.
"""

from pathlib import Path

PAGE = Path(__file__).resolve().parent / "page"
SRC = PAGE / "src"
CSS_FILES = ("tokens.css", "cc.css", "shell.css", "ux.css")
_cache = {}


def _stamp(paths):
	return tuple((p.name, p.stat().st_mtime_ns) for p in paths)


def _cached(key, paths, build):
	stamp = _stamp(paths)
	hit = _cache.get(key)
	if hit and hit[0] == stamp:
		return hit[1]
	text = build()
	_cache[key] = (stamp, text)
	return text


def js_parts():
	return sorted(SRC.glob("*.js"))


def script():
	"""The page JS: every part joined in name order. Refuses text that would end the inline <script>."""
	parts = js_parts()

	def build():
		text = "".join(p.read_text(encoding="utf-8") for p in parts)
		if "</script" in text.lower():
			raise ValueError("Command Center JS contains </script; it cannot be inlined")
		return text

	return _cached("js", parts, build)


def styles(files=CSS_FILES):
	paths = [PAGE / f for f in files if (PAGE / f).exists()]

	def build():
		text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
		if "</style" in text.lower():
			raise ValueError("Command Center CSS contains </style; it cannot be inlined")
		return text

	return _cached("css:" + ",".join(files), paths, build)
