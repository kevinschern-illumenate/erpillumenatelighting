#!/usr/bin/env bash
# Builds dist/illumenate_wled_light.c4z (a zip of driver.xml, driver.lua and www/) after checking
# the Lua syntax and the XML. Load the .c4z in Composer Pro.
set -euo pipefail
cd "$(dirname "$0")"

luac_bin="$(command -v luac5.1 || command -v luac || true)"
if [ -n "$luac_bin" ]; then
  "$luac_bin" -p driver/driver.lua
else
  echo "warning: no luac found; Lua syntax not checked" >&2
fi
python3 -c "import sys, xml.dom.minidom; xml.dom.minidom.parse(sys.argv[1])" driver/driver.xml

mkdir -p dist
out="dist/illumenate_wled_light.c4z"
rm -f "$out"
(cd driver && zip -q -X -r "../$out" driver.xml driver.lua www)
version="$(sed -n 's/^DRIVER_VERSION = "\(.*\)"/\1/p' driver/driver.lua)"
echo "built $out (driver $version)"
