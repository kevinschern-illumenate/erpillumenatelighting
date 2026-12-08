-- Tests for driver.lua: color math, then the driver end to end against the mock WLED server.
-- Run through tests/run_tests.sh (it starts the mock and sets MOCK_PORT).
TEST_DIR = arg[0]:match("^(.*)/[^/]*$") or "."
dofile(TEST_DIR .. "/c4_stub.lua")
dofile(TEST_DIR .. "/../driver/driver.lua")

local passed, failed = 0, 0
local function test(name, fn)
  local ok, err = pcall(fn)
  if ok then
    passed = passed + 1
    print("ok   " .. name)
  else
    failed = failed + 1
    print("FAIL " .. name .. "\n     " .. tostring(err))
  end
end

local function eq(actual, expected, msg)
  if actual ~= expected then
    error((msg or "") .. " expected " .. tostring(expected) .. ", got " .. tostring(actual), 2)
  end
end

local function near(actual, expected, tol, msg)
  if type(actual) ~= "number" or math.abs(actual - expected) > tol then
    error((msg or "") .. " expected " .. expected .. " +/- " .. tol .. ", got " .. tostring(actual), 2)
  end
end

local PORT = os.getenv("MOCK_PORT") or error("MOCK_PORT not set; run tests/run_tests.sh")

local function mockPost(body)
  local p = io.popen("curl -s --noproxy '*' -X POST -H 'Content-Type: application/json' --data-binary '"
    .. body .. "' http://127.0.0.1:" .. PORT .. "/json/state")
  p:read("*a")
  p:close()
end

local function reset()
  SENT, HTTP_LOG = {}, {}
end

-------------------------------------------------------------------------------------------------
print("-- color and level math")

test("sRGB red primary converts to pure red", function()
  local r, g, b = Color.xyToRgb(0.64, 0.33)
  eq(r, 255); near(g, 0, 3); near(b, 0, 3)
end)

test("white RGB reads as the D65 white point", function()
  local x, y = Color.rgbToXy(255, 255, 255)
  near(x, 0.3127, 0.001); near(y, 0.3290, 0.001)
end)

test("xy to RGB and back keeps the color", function()
  for _, c in ipairs({ { 0.3, 0.6 }, { 0.15, 0.06 }, { 0.45, 0.41 }, { 0.25, 0.3 } }) do
    local r, g, b = Color.xyToRgb(c[1], c[2])
    local x, y = Color.rgbToXy(r, g, b)
    near(x, c[1], 0.01, "x"); near(y, c[2], 0.01, "y")
  end
end)

test("a color outside the tape's gamut is clipped to the nearest it can make", function()
  -- (0.2, 0.3) lies just outside the sRGB blue-green edge (x = 0.217 at y = 0.3)
  local r, g, b = Color.xyToRgb(0.2, 0.3)
  eq(r, 0)
  local x = Color.rgbToXy(r, g, b)
  near(x, 0.217, 0.005)
end)

test("Kelvin to xy and back is within 1%", function()
  for _, k in ipairs({ 2200, 2700, 3000, 4000, 5000, 6500 }) do
    local x, y = Color.kelvinToXy(k)
    near(Color.xyToKelvin(x, y), k, k * 0.01, k .. "K")
  end
end)

test("tape Kelvin range maps onto WLED cct 0-255", function()
  eq(Color.kelvinToCct(2700, 2700, 6500), 0)
  eq(Color.kelvinToCct(6500, 2700, 6500), 255)
  eq(Color.kelvinToCct(4600, 2700, 6500), 128)
  eq(Color.kelvinToCct(9000, 2700, 6500), 255, "clamped")
  eq(Color.cctToKelvin(0, 2700, 6500), 2700)
  eq(Color.cctToKelvin(255, 2700, 6500), 6500)
  eq(Color.cctToKelvin(3000, 2700, 6500), 3000, "Kelvin passes through")
end)

test("Control4 levels and WLED brightness convert both ways", function()
  eq(Color.levelToBri(100), 255); eq(Color.levelToBri(50), 128); eq(Color.levelToBri(1), 3)
  eq(Color.levelToBri(0), 0)
  eq(Color.briToLevel(255), 100); eq(Color.briToLevel(128), 50); eq(Color.briToLevel(1), 1)
  eq(Color.briToLevel(0), 0)
end)

-------------------------------------------------------------------------------------------------
print("-- driver against the mock WLED controller")

Properties["Device IP"] = "127.0.0.1:" .. PORT
Properties["Poll Interval (s)"] = "5"
Properties["Tape Warm White (K)"] = "2700"
Properties["Tape Cool White (K)"] = "6500"
Properties["Debug Mode"] = "Off"

test("startup connects, reads device info, presets and effects", function()
  OnDriverInit()
  OnDriverLateInit()
  eq(Properties["Current Status"], "Online")
  eq(Properties["Driver Version"], DRIVER_VERSION)
  eq(Properties["Firmware Version"], "0.15.0-mock")
  eq(Properties["Presets"], "1 - Warm Evening, 2 - Movie")
  eq(#gEffects, 6)
  eq(LastSent("ONLINE_CHANGED").params.STATE, true)
  local caps = LastSent("DYNAMIC_CAPABILITIES_CHANGED").params
  eq(caps.color_correlated_temperature_min, 2700); eq(caps.color_correlated_temperature_max, 6500)
  eq(#TIMERS, 1); eq(TIMERS[1].ms, 5000); eq(TIMERS[1].repeating, true)
end)

test("SET_BRIGHTNESS_TARGET 50% with a 1 s ramp turns the light on at bri 128", function()
  reset()
  ReceivedFromProxy(5001, "SET_BRIGHTNESS_TARGET", { LIGHT_BRIGHTNESS_TARGET = "50", RATE = "1000" })
  local body = LastPost()
  eq(body.on, true); eq(body.bri, 128); eq(body.tt, 10); eq(body.v, true)
  eq(LastSent("LIGHT_BRIGHTNESS_CHANGED").params.LIGHT_BRIGHTNESS_CURRENT, 50)
  eq(LastSent("LIGHT_BRIGHTNESS_CHANGED").kind, "NOTIFY")
end)

test("SET_COLOR_TARGET by Kelvin sets the white channel and WLED cct", function()
  reset()
  ReceivedFromProxy(5001, "SET_COLOR_TARGET", { LIGHT_COLOR_TARGET_COLOR_CORRELATED_TEMPERATURE = "3650" })
  local seg = LastPost().seg[1]
  eq(seg.col[1][1], 0); eq(seg.col[1][4], 255); eq(seg.cct, 64); eq(seg.fx, 0)
  local c = LastSent("LIGHT_COLOR_CHANGED").params
  eq(c.LIGHT_COLOR_CURRENT_COLOR_MODE, 1)
  local x, y = Color.kelvinToXy(Color.cctToKelvin(64, 2700, 6500))
  near(c.LIGHT_COLOR_CURRENT_X, x, 0.0002); near(c.LIGHT_COLOR_CURRENT_Y, y, 0.0002)
  eq(Properties["Light State"], "50%, 3654 K")
end)

test("SET_COLOR_TARGET by xy in white mode is clamped to the tape's range", function()
  reset()
  local x, y = Color.kelvinToXy(2000)
  ReceivedFromProxy(5001, "SET_COLOR_TARGET", { LIGHT_COLOR_TARGET_X = tostring(x),
    LIGHT_COLOR_TARGET_Y = tostring(y), LIGHT_COLOR_TARGET_MODE = "1", LIGHT_COLOR_TARGET_RATE = "500" })
  local body = LastPost()
  eq(body.seg[1].cct, 0); eq(body.tt, 5)
end)

test("SET_COLOR_TARGET by xy in full color sends RGB with white off", function()
  reset()
  ReceivedFromProxy(5001, "SET_COLOR_TARGET", { LIGHT_COLOR_TARGET_X = "0.64", LIGHT_COLOR_TARGET_Y = "0.33",
    LIGHT_COLOR_TARGET_MODE = "0" })
  local col = LastPost().seg[1].col[1]
  eq(col[1], 255); eq(col[4], 0)
  local c = LastSent("LIGHT_COLOR_CHANGED").params
  eq(c.LIGHT_COLOR_CURRENT_COLOR_MODE, 0)
  near(c.LIGHT_COLOR_CURRENT_X, 0.64, 0.01); near(c.LIGHT_COLOR_CURRENT_Y, 0.33, 0.01)
end)

test("OFF, then TOGGLE back on", function()
  reset()
  ReceivedFromProxy(5001, "OFF", {})
  eq(LastPost().on, false)
  eq(LastSent("LIGHT_BRIGHTNESS_CHANGED").params.LIGHT_BRIGHTNESS_CURRENT, 0)
  eq(Properties["Light State"]:sub(1, 3), "Off")
  ReceivedFromProxy(5001, "TOGGLE", {})
  eq(LastPost().on, true)
  eq(LastSent("LIGHT_BRIGHTNESS_CHANGED").params.LIGHT_BRIGHTNESS_CURRENT, 50)
end)

test("legacy RAMP_TO_LEVEL uses LEVEL and TIME", function()
  reset()
  ReceivedFromProxy(5001, "RAMP_TO_LEVEL", { LEVEL = "100", TIME = "2500" })
  local body = LastPost()
  eq(body.bri, 255); eq(body.tt, 25)
end)

test("a change made in the WLED app reaches Control4 at the next poll", function()
  mockPost('{"on":true,"bri":64,"seg":[{"id":0,"col":[[0,0,0,255]],"cct":255}]}')
  reset()
  TIMERS[1].fn()
  eq(LastSent("LIGHT_BRIGHTNESS_CHANGED").params.LIGHT_BRIGHTNESS_CURRENT, 25)
  local c = LastSent("LIGHT_COLOR_CHANGED").params
  eq(c.LIGHT_COLOR_CURRENT_COLOR_MODE, 1)
  local x = Color.kelvinToXy(6500)
  near(c.LIGHT_COLOR_CURRENT_X, x, 0.0002)
end)

test("an unchanged poll sends nothing to Control4", function()
  reset()
  TIMERS[1].fn()
  eq(#SENT, 0)
end)

test("commands that arrive while a request is out are merged into one", function()
  reset()
  gInFlight = true
  ReceivedFromProxy(5001, "SET_BRIGHTNESS_TARGET", { LIGHT_BRIGHTNESS_TARGET = "20" })
  ReceivedFromProxy(5001, "SET_BRIGHTNESS_TARGET", { LIGHT_BRIGHTNESS_TARGET = "80" })
  ReceivedFromProxy(5001, "SET_COLOR_TARGET", { LIGHT_COLOR_TARGET_COLOR_CORRELATED_TEMPERATURE = "2700" })
  eq(CountPosts(), 0)
  gInFlight = false
  FlushPending()
  eq(CountPosts(), 1)
  local body = LastPost()
  eq(body.bri, 204); eq(body.seg[1].cct, 0)
end)

test("Run Preset and Run Effect from programming", function()
  local presets = GetCommandParamList("RUN_PRESET", "Preset")
  eq(#presets, 2); eq(presets[2], "2 - Movie")
  reset()
  ExecuteCommand("RUN_PRESET", { Preset = "2 - Movie" })
  eq(LastPost().ps, 2)
  eq(LastSent("LIGHT_BRIGHTNESS_CHANGED").params.LIGHT_BRIGHTNESS_CURRENT, 10)
  local effects = GetCommandParamList("RUN_EFFECT", "Effect")
  eq(#effects, 5, "RSVD left out")
  reset()
  ExecuteCommand("RUN_EFFECT", { Effect = "Colorloop" })
  eq(LastPost().seg[1].fx, 5)
  eq(Properties["Light State"]:match("effect (.*)$"), "Colorloop")
end)

test("Composer actions run", function()
  reset()
  ExecuteCommand("LUA_ACTION", { ACTION = "TurnOff" })
  eq(LastPost().on, false)
  ExecuteCommand("LUA_ACTION", { ACTION = "TestConnection" })
  eq(Properties["Current Status"], "Online")
end)

test("changing the tape range tells Control4 the new limits", function()
  reset()
  Properties["Tape Cool White (K)"] = "5000"
  OnPropertyChanged("Tape Cool White (K)")
  eq(LastSent("DYNAMIC_CAPABILITIES_CHANGED").params.color_correlated_temperature_max, 5000)
  Properties["Tape Cool White (K)"] = "6500"
  OnPropertyChanged("Tape Cool White (K)")
end)

test("a controller that stops answering goes offline after two failures", function()
  reset()
  Properties["Device IP"] = "127.0.0.1:1"
  OnPropertyChanged("Device IP")
  eq(Properties["Current Status"]:sub(1, 8), "Offline:")
  eq(LastSent("ONLINE_CHANGED").params.STATE, false)
  reset()
  Properties["Device IP"] = "http://127.0.0.1:" .. PORT .. "/"
  OnPropertyChanged("Device IP")
  eq(Properties["Current Status"], "Online")
  eq(LastSent("ONLINE_CHANGED").params.STATE, true)
end)

test("no Device IP: the driver waits and sends nothing", function()
  reset()
  Properties["Device IP"] = "  "
  OnPropertyChanged("Device IP")
  eq(Properties["Current Status"], "Set the Device IP")
  eq(#HTTP_LOG, 0)
end)

print(string.format("\n%d passed, %d failed", passed, failed))
os.exit(failed == 0 and 0 or 1)
