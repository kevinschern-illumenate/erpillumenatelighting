"""Brand artwork for the colour labels, as data URIs (a broken image link fails the whole PDF).

The files live in public/images/labels (see its README): gradient faces as JPEG, logos,
icons and the sparkle as SVG. Layouts reach them as ``b.<name>``, with dashes as
underscores: ``b.face_box``, ``b.logo_white``, ``b.sparkle_gold``. No Frappe imports.
"""

import base64
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[2] / "public" / "images" / "labels"
MIME = {".svg": "image/svg+xml", ".jpg": "image/jpeg", ".png": "image/png"}


@lru_cache(maxsize=1)
def assets():
	"""``{name: data URI}`` for every image in the folder; {} when it can't be read."""
	found = {}
	try:
		for path in sorted(FOLDER.iterdir()):
			mime = MIME.get(path.suffix.lower())
			if mime:
				data = base64.b64encode(path.read_bytes()).decode("ascii")
				found[path.stem.replace("-", "_")] = f"data:{mime};base64,{data}"
	except OSError:
		return {}
	return found
