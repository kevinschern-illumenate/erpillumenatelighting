#!/usr/bin/env bash
# Runs the driver tests: starts the mock WLED controller, runs tests/test_driver.lua under Lua 5.1
# (the Control4 Director's Lua), then stops the mock.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lua_bin="$(command -v lua5.1 || command -v lua)"
port_file="$(mktemp)"

python3 "$here/mock_wled.py" "$port_file" &
mock_pid=$!
trap 'kill $mock_pid 2>/dev/null; rm -f "$port_file"' EXIT

for _ in $(seq 50); do
  [ -s "$port_file" ] && break
  sleep 0.1
done

luac_bin="$(command -v luac5.1 || command -v luac || true)"
if [ -n "$luac_bin" ]; then "$luac_bin" -p "$here/../driver/driver.lua"; fi
python3 -c "import sys, xml.dom.minidom; xml.dom.minidom.parse(sys.argv[1])" "$here/../driver/driver.xml"

MOCK_PORT="$(cat "$port_file")" "$lua_bin" "$here/test_driver.lua"
