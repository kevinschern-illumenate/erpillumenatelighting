"""Write the brand label layouts from specs.py.

    python tools/label_layouts/build.py

For each label it writes templates/labels/<key>.html (colour) and <key>_mono.html (black only),
both calling one macro in templates/labels/_layouts.html, and tools/label_layouts/faces.json:
the gradient faces the artwork needs (public/images/labels/face-<key>.jpg).

Geometry is worked out here, in mm, so the templates are plain absolute boxes: every field
has a fixed size, and its value is fitted by fit_text (api/label_type.py).
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LABELS = REPO / "illumenate_lighting" / "templates" / "labels"
sys.path.insert(0, str(HERE))
from specs import LABELS as SPECS

MM = 25.4
LOGO_ASPECT = 0.66279  # stacked white logo, height / width
LOGO_BLACK_ASPECT = 0.64201
WORDMARK_ASPECT = 7.62015  # width / height
# kind: (face, max pt, min pt, lines)
KINDS = {
	"pn": ("manrope-semibold", 20, 7, 2),
	"big": ("manrope-semibold", 26, 9, 2),
	"num": ("manrope-semibold", 12, 6, 1),
	"text": ("poppins-medium", 10, 5.5, 1),
	"text2": ("poppins-medium", 10, 5.5, 2),
	"notes": ("poppins", 9, 6, 14),
}
SPEC_KEYS = [
	("CCT", "cct"),
	("Voltage", "voltage"),
	("Power", "watts"),
	("CRI", "cri"),
	("Finish", "finish"),
	("IP", "ip_rating"),
]


def n(v):
	return f"{v:.2f}".rstrip("0").rstrip(".")


def expr(keys):
	if not keys:
		return '""'
	return "(" + " or ".join(f'c.get("{k}")' for k in keys) + ")"


class Out:
	def __init__(self):
		self.lines = []

	def __call__(self, s):
		self.lines.append(s)


def scale(spec):
	short = min(spec["w"], spec["h"]) * MM
	if short >= 60:
		return dict(m=4.6, g=1.76, cap=5.6, foot=4.6)
	if short >= 38:
		return dict(m=3.2, g=1.3, cap=4.8, foot=4.0)
	return dict(m=2.2, g=0.9, cap=4.2, foot=3.4)


def radius(w, h):
	return min(min(w, h) * 0.1, 5.08)


# ── faces ────────────────────────────────────────────────────────────────
def face(o, spec, W, H, faces):
	f = spec["face"]
	kind, key = f["kind"], spec["key"]
	img = f"b.face_{key}"
	if kind in ("side", "band"):
		F = f["width"] * MM
		fx = W - F if f.get("right") else 0
		if kind == "band":
			band_h = H * 0.34
			faces.append(dict(name=f"face-{key}", w=F, h=band_h, style="linear", glow="bl"))
			o("{%- if mono %}")
			o(
				f'<div class="img" style="left:{n(fx)}mm; top:{n(H - band_h)}mm; width:{n(F)}mm; height:0.56mm; background:#000;"></div>'
			)
			o("{%- else %}")
			o(f"{{{{ k.img({img}, {n(fx)}, {n(H - band_h)}, {n(F)}, {n(band_h)}) }}}}")
			o("{%- endif %}")
			ww = F * 0.62
			o(
				f"{{{{ k.img(b.wordmark_black if mono else b.wordmark_navy, {n(fx + (F - ww) / 2)}, {n((H - band_h - ww / WORDMARK_ASPECT) / 2)}, {n(ww)}, {n(ww / WORDMARK_ASPECT)}) }}}}"
			)
			o(
				f'<div class="val f-manrope-medium" style="left:{n(fx + 3)}mm; top:{n(H - band_h / 2 - 2)}mm; width:{n(F - 6)}mm; height:4mm; font-size:7.4pt; line-height:4mm; color:{{{{ "#000" if mono else "#fff" }}}}; text-align:center;">Lighting Done Right. From Spec to Site.</div>'
			)
			return [fx + F, 0, W, H] if not f.get("right") else [0, 0, W - F, H]
		gold = f.get("gold")
		solid = f["content"] == "tag" and not gold  # supply end: a solid panel in mono too
		ink = '("#fff" if not mono or %s else "#000")' % ("True" if solid else "False")
		if gold:
			o(
				f'<div class="img" style="left:{n(fx)}mm; top:0; width:{n(F)}mm; height:{n(H)}mm; background:{{{{ "#fff" if mono else "#FDC757" }}}};"></div>'
			)
			o("{%- if mono %}")
			m = scale(spec)["m"]
			o(
				f'<div class="img" style="left:{n(fx if f.get("right") else fx + F - 0.5)}mm; top:{n(m)}mm; width:0.5mm; height:{n(H - 2 * m)}mm; background:#000;"></div>'
			)
			o("{%- endif %}")
			ink = '"#000" if mono else "#172E48"'
		else:
			faces.append(dict(name=f"face-{key}", w=F, h=H, style="abstract", seed="abc"[len(faces) % 3]))
			o("{%- if mono %}")
			if solid:
				o(
					f'<div class="img" style="left:{n(fx)}mm; top:0; width:{n(F)}mm; height:{n(H)}mm; background:#000;"></div>'
				)
			elif f["content"] in ("logo", "wordmark"):
				ins = min(3.0, scale(spec)["m"])
				o(
					f'<div class="fld" style="left:{n(fx + ins)}mm; top:{n(ins)}mm; width:{n(F - 2 * ins)}mm; height:{n(H - 2 * ins)}mm; border-width:0.75pt; border-color:#000; border-radius:{n(radius(F, H))}mm;"></div>'
				)
			else:
				m = scale(spec)["m"]
				rx = fx if f.get("right") else fx + F - 0.5
				o(
					f'<div class="img" style="left:{n(rx)}mm; top:{n(m)}mm; width:0.5mm; height:{n(H - 2 * m)}mm; background:#000;"></div>'
				)
			o("{%- else %}")
			o(f"{{{{ k.img({img}, {n(fx)}, 0, {n(F)}, {n(H)}) }}}}")
			o("{%- endif %}")
		side_content(o, spec, f, fx, F, H, ink, solid)
		return [0, 0, W - F, H] if f.get("right") else [F, 0, W, H]
	if kind in ("header", "fold_top"):
		Hh = f["height"] * MM
		faces.append(dict(name=f"face-{key}", w=W, h=Hh, style="linear", glow="tr"))
		if kind == "fold_top":
			o(
				f'<div class="img" style="left:0; top:0; width:{n(W)}mm; height:{n(Hh)}mm; -webkit-transform:rotate(180deg); transform:rotate(180deg);">'
			)
		o("{%- if mono %}")
		o(
			f'<div class="img" style="left:{n(scale(spec)["m"])}mm; top:{n(Hh - 1.2)}mm; width:{n(W - 2 * scale(spec)["m"])}mm; height:0.56mm; background:#000;"></div>'
		)
		o("{%- else %}")
		o(f"{{{{ k.img({img}, 0, 0, {n(W)}, {n(Hh)}) }}}}")
		o("{%- endif %}")
		header_content(o, spec, f, W, Hh)
		if kind == "fold_top":
			o("</div>")
			o(
				f'<div class="img" style="left:0; top:{n(Hh)}mm; width:{n(W)}mm; height:0; border-top:0.5pt dashed {{{{ "#000" if mono else "#A2ABB6" }}}};"></div>'
			)
		return [0, Hh, W, H]
	raise ValueError(kind)


def side_content(o, spec, f, fx, F, H, ink, solid):
	c = f["content"]
	p = max(scale(spec)["m"], min(F, H) * 0.08)
	if c == "logo":
		lw = min(F * 0.56, H * 0.6 / LOGO_ASPECT)
		slogan = H >= 60 and F >= 75
		lh = lw * LOGO_ASPECT
		ly = (H - lh) / 2 - (H * 0.06 if slogan else 0)
		lx = fx + (F - lw) / 2
		o("{%- if mono %}")
		o(
			f"{{{{ k.img(b.logo_black, {n(lx)}, {n(ly + lw * (LOGO_ASPECT - LOGO_BLACK_ASPECT) / 2)}, {n(lw)}, {n(lw * LOGO_BLACK_ASPECT)}) }}}}"
		)
		o("{%- else %}")
		o(f"{{{{ k.img(b.logo_white, {n(lx)}, {n(ly)}, {n(lw)}, {n(lh)}) }}}}")
		o("{%- endif %}")
		if slogan:
			sy = ly + lh + H * 0.13
			pt = H * 0.036 / 0.3528 * 0.98
			o(
				f'<div class="img" style="left:{n(fx + F / 2 - H * 0.045)}mm; top:{n(sy - H * 0.075)}mm; width:{n(H * 0.09)}mm; height:0.32mm; background:{{{{ "#000" if mono else "#FDC757" }}}};"></div>'
			)
			o(
				f'<div class="val f-manrope-medium" style="left:{n(fx + 3)}mm; top:{n(sy - pt * 0.3528 * 1.05)}mm; width:{n(F - 6)}mm; height:{n(pt * 0.3528 * 1.4)}mm; font-size:{n(pt)}pt; line-height:{n(pt * 0.3528 * 1.4)}mm; color:{{{{ "#000" if mono else "#fff" }}}}; text-align:center;">Lighting Done Right. From Spec to Site.</div>'
			)
		return
	if c == "wordmark":
		ww = F * 0.62
		o(
			f"{{{{ k.img(b.wordmark_black if mono else b.wordmark_white, {n(fx + (F - ww) / 2)}, {n((H - ww / WORDMARK_ASPECT) / 2)}, {n(ww)}, {n(ww / WORDMARK_ASPECT)}) }}}}"
		)
		return
	wh = max(2.4, min(H * 0.07, 4.41))
	wm = "b.wordmark_white" if solid else ("b.wordmark_navy" if f.get("gold") else "b.wordmark_white")
	o(
		f"{{{{ k.img({wm} if not mono or {solid} else b.wordmark_black, {n(fx + p)}, {n(p)}, {n(wh * WORDMARK_ASPECT)}, {n(wh)}) }}}}"
	)
	if c == "title" or c == "tag":
		if f.get("icon"):
			isz = min(F, H) * 0.22
			o(
				f'{{{{ k.img(b["icon_{f["icon"]}_" ~ ("black" if mono else "white")], {n(fx + F - p - isz)}, {n(p)}, {n(isz)}, {n(isz)}) }}}}'
			)
		th = H * (0.42 if c == "title" else 0.55)
		word = max(len(w) for w in f["title"].split())
		pt = min(30, th / 2 / 1.2 / 0.3528, (F - 2 * p) / (0.64 * word * 0.3528))
		o(
			f'{{{{ k.text(c.get("face_title") or "{f["title"]}", {n(fx + p - 0.3)}, {n(H - p - th)}, {n(F - 2 * p)}, {n(th)}, {n(pt)}, 8, "manrope-semibold", lines=2, color=({ink}), valign="bottom", leading=1.2) }}}}'
		)
		return
	if c in ("field", "field_title"):
		label, keys = f["field"]
		top = p + wh + 1.6
		if c == "field_title":
			tpt = min(16, H * 0.16 / 0.3528, (F - 2 * p) / (0.6 * len(f["title"]) * 0.3528))
			o(
				f'{{{{ k.text(c.get("face_title") or "{f["title"]}", {n(fx + p - 0.3)}, {n(top)}, {n(F - 2 * p)}, {n(tpt * 0.3528 * 1.15)}, {n(tpt)}, 7, "manrope-semibold", color=({ink})) }}}}'
			)
			top += tpt * 0.3528 * 1.15 + 1.2
		bars = spec.get("barcode")
		bottom = H - p - (9.5 if bars else 0)
		fh = bottom - top
		r = radius(F - 2 * p, fh)
		o(
			f'<div class="fld" style="left:{n(fx + p)}mm; top:{n(top)}mm; width:{n(F - 2 * p)}mm; height:{n(fh)}mm; background:#fff; border-width:{{{{ "0.75pt" if mono else "0" }}}}; border-color:#000; border-radius:{n(r)}mm;"></div>'
		)
		cap = scale(spec)["cap"]
		o(
			f'{{{{ k.cap("{label}", {n(fx + p + 1.6)}, {n(top + 1.1)}, {n(F - 2 * p - 3.2)}, {cap}, "#000" if mono else "#5D6D7F") }}}}'
		)
		vt = top + 1.1 + cap * 0.47 + 0.2
		o(
			f'{{{{ k.text({expr(keys)}, {n(fx + p + 1.6)}, {n(vt)}, {n(F - 2 * p - 3.2)}, {n(top + fh - vt - 0.8)}, {48 if f.get("big") else 36}, 8, "manrope-semibold", color=("#000" if mono else "#172E48"), valign="middle") }}}}'
		)
		if bars:
			o(
				f'{{%- if c.get("barcode_src") %}}<div class="fld" style="left:{n(fx + p)}mm; top:{n(H - p - 8.3)}mm; width:{n(F - 2 * p)}mm; height:8.3mm; background:#fff; border-width:{{{{ "0.75pt" if mono else "0" }}}}; border-color:#000; border-radius:1mm;"></div>'
				f'<img class="bars" src="{{{{ c.barcode_src }}}}" style="left:{n(fx + p + 1.5)}mm; top:{n(H - p - 7.3)}mm; width:{n(F - 2 * p - 3)}mm; height:6.3mm;">{{% endif %}}'
			)


def header_content(o, spec, f, W, Hh):
	m = scale(spec)["m"]
	c = f["content"]
	white = '("#000" if mono else "#fff")'
	if c == "wordmark":
		wh = min(Hh * 0.42, 4.41)
		o(
			f"{{{{ k.img(b.wordmark_black if mono else b.wordmark_white, {n(m)}, {n((Hh - wh) / 2)}, {n(wh * WORDMARK_ASPECT)}, {n(wh)}) }}}}"
		)
		return
	if c == "logo_title":
		lw = min(W * 0.4, Hh * 0.5 / LOGO_ASPECT)
		ly = Hh * 0.16
		o("{%- if mono %}")
		o(f"{{{{ k.img(b.logo_black, {n((W - lw) / 2)}, {n(ly)}, {n(lw)}, {n(lw * LOGO_BLACK_ASPECT)}) }}}}")
		o("{%- else %}")
		o(f"{{{{ k.img(b.logo_white, {n((W - lw) / 2)}, {n(ly)}, {n(lw)}, {n(lw * LOGO_ASPECT)}) }}}}")
		o("{%- endif %}")
		ty = ly + lw * LOGO_ASPECT + Hh * 0.08
		pt = min(16, Hh * 0.1 / 0.3528)
		o(
			f'{{{{ k.text(c.get("face_title") or "{f["title"]}", {n(m)}, {n(ty)}, {n(W - 2 * m)}, {n(pt * 0.3528 * 1.25)}, {n(pt)}, 7, "manrope-semibold", color={white}, align="center") }}}}'
		)
		return
	# title: wordmark over the title, icon at the right
	wh = max(2.3, min(Hh * 0.17, 4.41))
	top = max(m * 0.8, Hh * 0.18) if Hh > 18 else Hh * 0.14
	o(
		f"{{{{ k.img(b.wordmark_black if mono else b.wordmark_white, {n(m)}, {n(top)}, {n(wh * WORDMARK_ASPECT)}, {n(wh)}) }}}}"
	)
	isz = 0
	if f.get("icon") and Hh > 18:
		isz = min(Hh * 0.38, 10)
		o(
			f'{{{{ k.img(b["icon_{f["icon"].replace("-", "_")}_" ~ ("black" if mono else "white")], {n(W - m - isz)}, {n((Hh - isz) / 2)}, {n(isz)}, {n(isz)}) }}}}'
		)
	tt = top + wh + Hh * 0.06
	th = Hh - tt - max(1.2, Hh * 0.1)
	pt = min(19, th / 1.2 / 0.3528)
	o(
		f'{{{{ k.text(c.get("face_title") or "{f["title"]}", {n(m - 0.2)}, {n(tt)}, {n(W - 2 * m - isz - (2 if isz else 0))}, {n(th)}, {n(pt)}, 7, "manrope-semibold", color={white}, valign="middle", leading=1.2) }}}}'
	)


# ── fields ───────────────────────────────────────────────────────────────
def cell(o, spec, x, y, w, h, cel):
	s = scale(spec)
	label, keys, _weight, kind = cel[:4]
	opts = cel[4] if len(cel) > 4 else {}
	cap = s["cap"]
	if kind in KINDS:
		face_, mx, mn, lines = KINDS[kind]
		valign = "top" if kind == "notes" else "middle"
		o(
			f'{{{{ k.field({n(x)}, {n(y)}, {n(w)}, {n(h)}, "{label}", {expr(keys)}, {mx}, {mn}, "{face_}", lines={lines}, mono=mono, cap_pt={cap}, valign="{valign}") }}}}'
		)
	elif kind == "of":
		o("{%- set of = k.of_value(c)|trim %}")
		o(
			f'{{{{ k.field({n(x)}, {n(y)}, {n(w)}, {n(h)}, "{label}", of, 12, 6, "manrope-semibold", mono=mono, cap_pt={cap}) }}}}'
		)
		vt = y + 1.1 + cap * 0.47 + 0.2
		o(
			f'{{%- if not of %}}{{{{ k.text("of", {n(x)}, {n(vt)}, {n(w)}, {n(h - (vt - y) - 0.8)}, 8, 6, "poppins-medium", color=("#000" if mono else "#A2ABB6"), align="center", valign="middle") }}}}{{% endif %}}'
		)
	elif kind == "checks":
		o(f'{{{{ k.field({n(x)}, {n(y)}, {n(w)}, {n(h)}, "{label}", "", 10, 6, mono=mono, cap_pt={cap}) }}}}')
		o(
			f"{{{{ k.checks({expr(keys)}, {json.dumps(opts['options'])}, {n(x + 1.8)}, {n(y + 1.1 + cap * 0.47 + 0.5)}, {n(w - 3.6)}, {n(h - 1.1 - cap * 0.47 - 1.3)}, mono) }}}}"
		)
	elif kind == "table":
		o(
			f'{{{{ k.table(c.get("{opts["key"]}") or [], {json.dumps(opts["cols"])}, {json.dumps(opts["widths"])}, {opts["rows"]}, {n(x)}, {n(y)}, {n(w)}, {n(h)}, mono, {cap}) }}}}'
		)
	elif kind == "target":
		tw, th = min(w, 50.8), min(h, 25.4)
		o(
			f'<div class="fld" style="left:{n(x + w - tw)}mm; top:{n(y + (h - th) / 2)}mm; width:{n(tw)}mm; height:{n(th)}mm; border-width:0.75pt; border-style:dashed; border-color:{{{{ "#000" if mono else "#A2ABB6" }}}}; border-radius:1.2mm;"></div>'
		)
		o(
			f'{{{{ k.cap("{label}  ·  2 x 1 in", {n(x + w - tw + 2)}, {n(y + h / 2 - 1.2)}, {n(tw - 4)}, {cap}, "#000" if mono else "#A2ABB6") }}}}'
		)
	else:
		raise ValueError(kind)


def zones(o, spec, x, y, w, h, printed):
	s = scale(spec)
	g = s["g"]
	zw = (w - g) / 2
	known = [(lab, key) for lab, key in SPEC_KEYS if key not in printed]
	o("{%- set known = [" + ", ".join(f'("{lab}", c.get("{key}"))' for lab, key in known) + "] %}")
	o('{%- set specs = c.get("specs") or (known|selectattr(1)|list) %}')
	o(
		'{%- set certs = c.get("certifications") or [] %}{% if certs is string %}{% set certs = certs.split(",")|map("trim")|select|list %}{% endif %}'
	)
	cap_h = 5.2 * 0.47
	it, ih = y + 1.3 + cap_h + 1.1, h - (1.3 + cap_h + 1.1) - 1.6
	one_row = ih < 11
	o(f'{{{{ k.zone({n(x)}, {n(y)}, {n(zw)}, {n(h)}, "Specifications", mono=mono) }}}}')
	o(
		f"{{{{ k.chips(specs, {n(x + 1.8)}, {n(it)}, {n(zw - 3.6)}, {n(ih)}, mono=mono, cols={4 if one_row and zw > 70 else 2}, rows={1 if one_row else 2}) }}}}"
	)
	o(f'{{{{ k.zone({n(x + zw + g)}, {n(y)}, {n(zw)}, {n(h)}, "Certifications", mono=mono) }}}}')
	qr = min(ih + 0.6, 16.1)
	if not one_row and qr >= 11:
		o('{%- if c.get("qr_src") %}')
		o(
			f'<div class="fld" style="left:{n(x + 2 * zw + g - 1.6 - qr)}mm; top:{n(y + (h - qr) / 2)}mm; width:{n(qr)}mm; height:{n(qr)}mm; background:#fff; border-width:0.5pt; border-color:{{{{ "#000" if mono else "#E8EAED" }}}}; border-radius:1mm;"></div>'
		)
		o(
			f'<img class="qr" src="{{{{ c.qr_src }}}}" style="left:{n(x + 2 * zw + g - 1.6 - qr + 1.2)}mm; top:{n(y + (h - qr) / 2 + 1.2)}mm; width:{n(qr - 2.4)}mm; height:{n(qr - 2.4)}mm;">'
		)
		o(
			f"{{{{ k.pills(certs, {n(x + zw + g + 1.8)}, {n(it)}, {n(zw - 3.6 - qr - 1.6)}, {n(ih)}, cols=1, rows=3, mono=mono) }}}}"
		)
		o("{%- else %}")
	o(
		f"{{{{ k.pills(certs, {n(x + zw + g + 1.8)}, {n(it)}, {n(zw - 3.6)}, {n(ih)}, cols={4 if one_row and zw > 70 else 2}, rows={1 if one_row else 2}, mono=mono) }}}}"
	)
	if not one_row and qr >= 11:
		o("{%- endif %}")


def special(o, spec, W, H, faces):
	kind = spec["face"]["kind"]
	if kind == "oval":
		o("{%- if mono %}")
		o(
			f'<div class="fld" style="left:0.6mm; top:0.6mm; width:{n(W - 1.2)}mm; height:{n(H - 1.2)}mm; border-width:1pt; border-color:#000; border-radius:{n(W / 2)}mm / {n(H / 2)}mm;"></div>'
		)
		o("{%- else %}")
		o(f"{{{{ k.img(b.face_{spec['key']}, 0, 0, {n(W)}, {n(H)}) }}}}")
		o("{%- endif %}")
		ww = W * 0.42
		o(
			f"{{{{ k.img(b.wordmark_black if mono else b.wordmark_white, {n((W - ww) / 2)}, {n(H * 0.17)}, {n(ww)}, {n(ww / WORDMARK_ASPECT)}) }}}}"
		)
		fw, fh, fy = W * 0.31, H * 0.36, H * 0.42
		for i, (label, key) in enumerate((("Packed by", "packed_by"), ("Date", "packed_on"))):
			fx = W / 2 - fw - 0.9 if i == 0 else W / 2 + 0.9
			o(
				f'<div class="fld" style="left:{n(fx)}mm; top:{n(fy)}mm; width:{n(fw)}mm; height:{n(fh)}mm; background:#fff; border-width:{{{{ "0.75pt" if mono else "0" }}}}; border-color:#000; border-radius:1.4mm;"></div>'
			)
			o(
				f'{{{{ k.cap("{label}", {n(fx + 1.4)}, {n(fy + 0.9)}, {n(fw - 2.8)}, 4.2, "#000" if mono else "#5D6D7F") }}}}'
			)
			o(
				f'{{{{ k.text(c.get("{key}"), {n(fx + 1.4)}, {n(fy + 3.2)}, {n(fw - 2.8)}, {n(fh - 3.9)}, 10, 6, "manrope-semibold", color=("#000" if mono else "#172E48"), valign="middle") }}}}'
			)
		faces.append(dict(name=f"face-{spec['key']}", w=W, h=H, style="oval"))
		return
	if kind == "disc":
		c = W / 2
		o("{%- if mono %}")
		o(
			f'<div class="fld" style="left:0.6mm; top:0.6mm; width:{n(W - 1.2)}mm; height:{n(H - 1.2)}mm; border-width:1pt; border-color:#000; border-radius:{n(W / 2)}mm;"></div>'
		)
		o(
			f'<div class="img" style="left:{n(c - 34)}mm; top:33mm; width:68mm; height:0.56mm; background:#000;"></div>'
		)
		o("{%- else %}")
		o(f"{{{{ k.img(b.face_{spec['key']}, 0, 0, {n(W)}, {n(H)}) }}}}")
		o("{%- endif %}")
		o(
			f'<div class="fld" style="left:{n(c - 25.4)}mm; top:{n(c - 25.4)}mm; width:50.8mm; height:50.8mm; border-width:0.5pt; border-style:dashed; border-color:{{{{ "#000" if mono else "#A2ABB6" }}}}; border-radius:25.4mm;"></div>'
		)
		ww = 50
		o(
			f"{{{{ k.img(b.wordmark_black if mono else b.wordmark_white, {n(c - ww / 2)}, 13, {n(ww)}, {n(ww / WORDMARK_ASPECT)}) }}}}"
		)
		o(
			f'{{{{ k.text("LED TAPE REEL", {n(c - 30)}, 22.6, 60, 4, 6.4, 6.4, "poppins-medium", color=("#000" if mono else "#FDC757"), align="center", track=0.18) }}}}'
		)

		def F(x, y, w, h, lab, keys, kind="num"):
			o(
				f'{{%- if not mono %}}<div class="fld" style="left:{n(x)}mm; top:{n(y)}mm; width:{n(w)}mm; height:{n(h)}mm; background:#fff; border-width:0; border-radius:{n(h * 0.1)}mm;"></div>{{% endif %}}'
			)
			cell(o, spec, x, y, w, h, (lab, keys, 1, kind))

		F(c - 46, 37, 92, 12.5, "Tape part number", ("part_number", "item_code"), "pn")
		for i, (lab, keys) in enumerate(
			(("CCT / color", ("cct", "color")), ("Voltage", ("voltage",)), ("Unit", ("unit", "uom")))
		):
			F(13, 53 + i * 15.2, 35, 12.5, lab, keys)
		for i, (lab, keys) in enumerate(
			(
				("Lot / bin", ("lot", "shelf")),
				("Reel ID", ("reel_id",)),
				("Reel length", ("reel_length", "starting_length")),
			)
		):
			F(W - 13 - 35, 53 + i * 15.2, 35, 12.5, lab, keys)
		zones(o, spec, c - 45, 106, 90, 22, {"cct", "voltage"})
		faces.append(dict(name=f"face-{spec['key']}", w=W, h=H, style="disc"))
		return
	raise ValueError(kind)


def reads(spec):
	keys = []
	f = spec["face"]
	if f.get("field"):
		keys += f["field"][1]
	if f.get("title"):
		keys.append("face_title")
	cells = [cel for _, cs in spec["rows"] if cs != "zones" for cel in cs]
	for cel in cells:
		kind = cel[3]
		if kind == "of":
			keys += ["carton_no", "carton_count (or package_ / unit_)"]
		elif kind == "table":
			keys.append(cel[4]["key"] + " (rows)")
		else:
			keys += list(cel[1] or ())
	if any(cs == "zones" for _, cs in spec["rows"]) or f["kind"] == "disc":
		keys += ["specs or cct / voltage / watts / cri / finish / ip_rating", "certifications", "qr_payload"]
	if f["kind"] == "disc":
		keys = [
			*(
				"part_number",
				"item_code",
				"cct",
				"color",
				"voltage",
				"unit",
				"uom",
				"lot",
				"shelf",
				"reel_id",
			),
			*("reel_length", "starting_length", *keys),
		]
	if f["kind"] == "oval":
		keys = ["packed_by", "packed_on"]
	if spec.get("barcode"):
		keys.append("barcode")
	return ", ".join(dict.fromkeys(keys))


def layout(spec, faces):
	o = Out()
	W, H = spec["w"] * MM, spec["h"] * MM
	s = scale(spec)
	o(f"{{% macro {spec['key']}(c, mono=False) -%}}")
	o(
		f"{{#- {spec['title']}, {n(spec['w'])} x {n(spec['h'])} in ({n(W)} x {n(H)} mm). Source: {spec['source']}."
	)
	o(f"    Reads: {reads(spec)}. #}}")
	if spec["face"]["kind"] in ("oval", "disc"):
		special(o, spec, W, H, faces)
		o("{%- endmacro %}")
		return o.lines
	x0, y0, x1, y1 = face(o, spec, W, H, faces)
	m, g = s["m"], s["g"]
	cx0, cy0, cx1 = x0 + m, y0 + m, x1 - m
	cy1 = y1 - m - (s["foot"] if spec["footer"] else 0)
	rows = spec["rows"]
	avail = cy1 - cy0 - g * (len(rows) - 1)
	total = sum(wt for wt, _ in rows)
	printed = {k for _, cells in rows if cells != "zones" for cel in cells for k in (cel[1] or ())}
	y = cy0
	for wt, cells in rows:
		h = avail * wt / total
		if cells == "zones":
			zones(o, spec, cx0, y, cx1 - cx0, h, printed)
		else:
			cw = cx1 - cx0 - g * (len(cells) - 1)
			ct = sum(cel[2] for cel in cells)
			x = cx0
			for cel in cells:
				w = cw * cel[2] / ct
				cell(o, spec, x, y, w, h, cel)
				x += w + g
		y += h + g
	if spec["footer"]:
		ft = y1 - m - (0.9 if s["foot"] >= 4.6 else 0.6)
		if spec.get("footer_lead"):
			o(
				f'{{{{ k.footer({n(cx0)}, {n(ft)}, {n(cx1 - cx0)}, b, star=("sparkle_black" if mono else "sparkle_gold_700"), color=("#000" if mono else "#5D6D7F"), items=("+1 (425) 381-2447", "hi@illumenate.lighting"), pt=5.6, caps=False, lead="Questions?", lead_color=("#000" if mono else "#172E48")) }}}}'
			)
		else:
			pt = 5 if s["foot"] >= 4.6 else 4.4
			o(
				f'{{{{ k.footer({n(cx0 + 0.35)}, {n(ft)}, {n(cx1 - cx0)}, b, star=("sparkle_black" if mono else "sparkle_gold"), color=("#000" if mono else "#5D6D7F"), pt={pt}) }}}}'
			)
	o("{%- endmacro %}")
	return o.lines


HEADER = """{#- GENERATED by tools/label_layouts/build.py from tools/label_layouts/specs.py: edit those and
    run it again. One macro per brand label; <key>.html prints it in colour and <key>_mono.html
    in black only. Every box is a fixed size in mm and clips (see _brand.html). -#}
{% import "templates/labels/_brand.html" as k with context %}
"""


def main():
	faces, macros = [], [HEADER]
	for spec in SPECS:
		macros.append("\n".join(layout(spec, faces)) + "\n")
		for mono in (False, True):
			name = spec["key"] + ("_mono" if mono else "")
			what = "black only, for thermal printers" if mono else "colour"
			(LABELS / f"{name}.html").write_text(
				f"{{#- {spec['title']}, {n(spec['w'])} x {n(spec['h'])} in, {what}. Generated: see _layouts.html. -#}}\n"
				f'{{% import "templates/labels/_layouts.html" as t with context %}}\n'
				f"{{{{ t.{spec['key']}(c{', mono=True' if mono else ''}) }}}}\n"
			)
	(LABELS / "_layouts.html").write_text("\n".join(macros))
	(HERE / "faces.json").write_text(json.dumps(faces, indent=1))
	print(f"{len(SPECS)} labels, {2 * len(SPECS)} layouts, {len(faces)} faces")


if __name__ == "__main__":
	main()
