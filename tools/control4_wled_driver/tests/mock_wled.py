"""A small stand-in for a WLED controller's JSON API, for testing the Control4 driver locally.

Implements the parts of WLED the driver uses: GET/POST /json/state, GET /json/info,
GET /presets.json and GET /json/effects, for one 5-channel RGB+CCT segment.

Usage: python3 mock_wled.py PORT_FILE   (binds a free port on 127.0.0.1 and writes it to PORT_FILE)
"""

import copy
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {
	"on": False,
	"bri": 128,
	"transition": 7,
	"ps": -1,
	"seg": [
		{
			"id": 0,
			"on": True,
			"bri": 255,
			"col": [[255, 160, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
			"cct": 127,
			"fx": 0,
			"sx": 128,
			"ix": 128,
			"pal": 0,
		}
	],
}
INFO = {
	"ver": "0.15.0-mock",
	"name": "GL-C-211WL (mock)",
	"mac": "aabbccddeeff",
	"arch": "esp32",
	"leds": {"count": 1, "lc": 7},
}
PRESETS = {
	"0": {},
	"1": {"n": "Warm Evening", "on": True, "bri": 102, "seg": [{"id": 0, "col": [[0, 0, 0, 255]], "cct": 0}]},
	"2": {"n": "Movie", "on": True, "bri": 26, "seg": [{"id": 0, "col": [[0, 0, 255, 0]], "fx": 0}]},
}
EFFECTS = ["Solid", "Blink", "Breathe", "Wipe", "RSVD", "Colorloop"]
LOCK = threading.Lock()


def apply_segment(seg, patch):
	if "col" in patch:
		for i, color in enumerate(patch["col"]):
			seg["col"][i] = [*color, 0, 0, 0, 0][:4]
	if "cct" in patch:
		cct = int(patch["cct"])
		if cct > 255:  # WLED accepts Kelvin and stores 0-255
			cct = max(0, min(255, (cct - 1900) >> 5))
		seg["cct"] = cct
	for key in ("fx", "sx", "ix", "pal", "on", "bri"):
		if key in patch:
			seg[key] = patch[key]


def apply_state(patch):
	if "ps" in patch and str(patch["ps"]) in PRESETS:
		preset = PRESETS[str(patch["ps"])]
		apply_state({k: v for k, v in preset.items() if k != "n"})
		STATE["ps"] = int(patch["ps"])
	if "on" in patch:
		STATE["on"] = (not STATE["on"]) if patch["on"] == "t" else bool(patch["on"])
	if "bri" in patch:
		STATE["bri"] = max(0, min(255, int(patch["bri"])))
	for seg_patch in patch.get("seg", []):
		seg_id = seg_patch.get("id", 0)
		for seg in STATE["seg"]:
			if seg["id"] == seg_id:
				apply_segment(seg, seg_patch)


class Handler(BaseHTTPRequestHandler):
	def _send(self, body, code=200):
		data = json.dumps(body).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(data)))
		self.end_headers()
		self.wfile.write(data)

	def do_GET(self):
		with LOCK:
			routes = {
				"/json/state": STATE,
				"/json/info": INFO,
				"/presets.json": PRESETS,
				"/json/effects": EFFECTS,
			}
			if self.path in routes:
				self._send(copy.deepcopy(routes[self.path]))
			else:
				self._send({"error": 4}, 404)

	def do_POST(self):
		length = int(self.headers.get("Content-Length", 0))
		try:
			patch = json.loads(self.rfile.read(length) or b"{}")
		except json.JSONDecodeError:
			self._send({"error": 9}, 400)
			return
		if self.path != "/json/state":
			self._send({"error": 4}, 404)
			return
		with LOCK:
			apply_state(patch)
			self._send(copy.deepcopy(STATE) if patch.get("v") else {"success": True})

	def log_message(self, *args):
		pass


def main():
	server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
	with open(sys.argv[1], "w") as f:
		f.write(str(server.server_address[1]))
	server.serve_forever()


if __name__ == "__main__":
	main()
