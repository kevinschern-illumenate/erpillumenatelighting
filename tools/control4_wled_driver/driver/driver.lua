--[[
  ilLumenate RGB+CCT Tape (WLED): Control4 DriverWorks driver.

  Shows a WLED controller (for example a Gledopto GL-C-211WL) driving 5-channel RGB+CCT tape
  as one Control4 light (light_v2 proxy): on/off, dimming with ramps, full color and color
  temperature, plus WLED presets and effects in programming.

  Transport: WLED's JSON API over HTTP on port 80 (POST /json/state to change, GET /json/state
  to poll). Must stay Lua 5.1 compatible: it runs on the Control4 Director.
]]

DRIVER_VERSION = "0.1.0"
LIGHT_PROXY = 5001

-------------------------------------------------------------------------------------------------
-- Color and level math: pure functions, no I/O (unit-tested in tests/test_driver.lua)
-------------------------------------------------------------------------------------------------
Color = {}

local function clamp(v, lo, hi)
  if v < lo then return lo end
  if v > hi then return hi end
  return v
end

local function round(v)
  return math.floor(v + 0.5)
end

-- sRGB transfer curve: linear light (0-1) to encoded (0-1), and back.
function Color.compand(v)
  if v <= 0.0031308 then return 12.92 * v end
  return 1.055 * (v ^ (1 / 2.4)) - 0.055
end

function Color.linearize(c)
  if c <= 0.04045 then return c / 12.92 end
  return ((c + 0.055) / 1.055) ^ 2.4
end

-- CIE 1931 xy chromaticity to full-brightness sRGB (0-255 each). Out-of-gamut colors are clipped
-- to the nearest the tape can make; brightness is carried separately by WLED's "bri".
function Color.xyToRgb(x, y)
  if not x or not y or y <= 0 then return 255, 255, 255 end
  local X = x / y
  local Z = (1 - x - y) / y
  local r = 3.2404542 * X - 1.5371385 - 0.4985314 * Z
  local g = -0.9692660 * X + 1.8760108 + 0.0415560 * Z
  local b = 0.0556434 * X - 0.2040259 + 1.0572252 * Z
  r, g, b = math.max(r, 0), math.max(g, 0), math.max(b, 0)
  local m = math.max(r, g, b)
  if m <= 0 then return 0, 0, 0 end
  return round(Color.compand(r / m) * 255), round(Color.compand(g / m) * 255), round(Color.compand(b / m) * 255)
end

-- sRGB (0-255 each) to CIE 1931 xy. Black reads as the D65 white point.
function Color.rgbToXy(r, g, b)
  local rl, gl, bl = Color.linearize(r / 255), Color.linearize(g / 255), Color.linearize(b / 255)
  local X = 0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl
  local Y = 0.2126729 * rl + 0.7151522 * gl + 0.0721750 * bl
  local Z = 0.0193339 * rl + 0.1191920 * gl + 0.9503041 * bl
  local s = X + Y + Z
  if s <= 0 then return 0.3127, 0.3290 end
  return X / s, Y / s
end

-- Color temperature (K) to its xy on the Planckian locus (Kim et al. cubic approximation).
function Color.kelvinToXy(k)
  k = clamp(k, 1667, 25000)
  local x
  if k <= 4000 then
    x = -0.2661239e9 / k ^ 3 - 0.2343589e6 / k ^ 2 + 0.8776956e3 / k + 0.179910
  else
    x = -3.0258469e9 / k ^ 3 + 2.1070379e6 / k ^ 2 + 0.2226347e3 / k + 0.240390
  end
  local y
  if k <= 2222 then
    y = -1.1063814 * x ^ 3 - 1.34811020 * x ^ 2 + 2.18555832 * x - 0.20219683
  elseif k <= 4000 then
    y = -0.9549476 * x ^ 3 - 1.37418593 * x ^ 2 + 2.09137015 * x - 0.16748867
  else
    y = 3.0817580 * x ^ 3 - 5.87338670 * x ^ 2 + 3.75112997 * x - 0.37001483
  end
  return x, y
end

-- xy to correlated color temperature in K (McCamy).
function Color.xyToKelvin(x, y)
  local n = (x - 0.3320) / (0.1858 - y)
  return 449 * n ^ 3 + 3525 * n ^ 2 + 6823.3 * n + 5520.33
end

-- WLED keeps a segment's white balance as "cct" 0 (warm) to 255 (cool). The tape's own warm and
-- cool white chips set the real Kelvin at each end, so map linearly across that range.
function Color.kelvinToCct(k, warm, cool)
  if cool <= warm then return 127 end
  return round(clamp((k - warm) / (cool - warm), 0, 1) * 255)
end

function Color.cctToKelvin(cct, warm, cool)
  if cct > 255 then return cct end -- some firmware reports Kelvin directly
  return round(warm + (clamp(cct, 0, 255) / 255) * (cool - warm))
end

-- Control4 brightness (0-100) and WLED brightness (0-255).
function Color.levelToBri(level)
  level = clamp(level, 0, 100)
  if level <= 0 then return 0 end
  return math.max(1, round(level * 255 / 100))
end

function Color.briToLevel(bri)
  if not bri or bri <= 0 then return 0 end
  return clamp(math.max(1, round(bri * 100 / 255)), 0, 100)
end

-------------------------------------------------------------------------------------------------
-- State
-------------------------------------------------------------------------------------------------
gState = { online = nil, on = false, bri = 0, rgbw = { 0, 0, 0, 0 }, cct = 0, fx = 0, ps = -1 }
gReported = {}
gPresets = {} -- { { id = 1, name = "Warm Evening" }, ... } sorted by id
gEffects = {} -- WLED effect names; index 1 is effect id 0
gFailures = 0
gPollTimer = nil
gInFlight = false
gPending = nil

local function debugOn()
  return Properties["Debug Mode"] == "On"
end

local function dump(v, depth)
  depth = depth or 0
  if type(v) ~= "table" or depth > 3 then return tostring(v) end
  local parts = {}
  for k, val in pairs(v) do
    table.insert(parts, tostring(k) .. "=" .. dump(val, depth + 1))
  end
  table.sort(parts)
  return "{" .. table.concat(parts, ", ") .. "}"
end

function Log(...)
  if not debugOn() then return end
  local parts = {}
  for i = 1, select("#", ...) do
    local v = select(i, ...)
    parts[i] = type(v) == "table" and dump(v) or tostring(v)
  end
  print("[WLED] " .. table.concat(parts, " "))
end

local function warn(msg)
  print("[WLED] " .. msg)
  if C4.ErrorLog then C4:ErrorLog("ilLumenate WLED: " .. msg) end
end

local function tapeRange()
  local warm = tonumber(Properties["Tape Warm White (K)"]) or 2700
  local cool = tonumber(Properties["Tape Cool White (K)"]) or 6500
  if cool <= warm then cool = warm + 1 end
  return warm, cool
end

local function updateProperty(name, value)
  value = tostring(value)
  if Properties[name] ~= value then C4:UpdateProperty(name, value) end
end

-------------------------------------------------------------------------------------------------
-- HTTP to WLED
-------------------------------------------------------------------------------------------------
function BaseUrl()
  local ip = Properties["Device IP"] or ""
  ip = ip:gsub("^%s+", ""):gsub("%s+$", ""):gsub("/+$", "")
  if ip == "" then return nil end
  if not ip:find("^https?://") then ip = "http://" .. ip end
  return ip
end

function Http(method, path, body, onOk, onFail)
  local base = BaseUrl()
  if not base then
    if onFail then onFail("Device IP not set") end
    return
  end
  local url = base .. path
  Log(method, url, body or "")
  local transfer = C4:url()
  if transfer.SetOptions then
    transfer:SetOptions({ timeout = 5, connect_timeout = 3, fail_on_error = false })
  end
  transfer:OnDone(function(_, responses, errCode, errMsg)
    local resp = responses and responses[#responses]
    local code = resp and tonumber(resp.code)
    if errCode == 0 and code == 200 then
      local ok, data = pcall(C4.JsonDecode, C4, resp.body or "")
      if ok and data ~= nil then
        if onOk then onOk(data) end
        return
      end
      if onFail then onFail("unreadable reply from " .. path) end
      return
    end
    if onFail then onFail(errMsg or ("HTTP " .. tostring(code))) end
  end)
  if method == "POST" then
    transfer:Post(url, body, { ["Content-Type"] = "application/json" })
  else
    transfer:Get(url)
  end
end

-------------------------------------------------------------------------------------------------
-- Online state
-------------------------------------------------------------------------------------------------
function MarkOnline()
  gFailures = 0
  if gState.online ~= true then
    gState.online = true
    C4:SendToProxy(LIGHT_PROXY, "ONLINE_CHANGED", { STATE = true }, "NOTIFY")
    updateProperty("Current Status", "Online")
  end
end

function MarkFailure(err)
  gFailures = gFailures + 1
  Log("request failed:", err)
  if gFailures >= 2 and gState.online ~= false then
    gState.online = false
    C4:SendToProxy(LIGHT_PROXY, "ONLINE_CHANGED", { STATE = false }, "NOTIFY")
    updateProperty("Current Status", "Offline: " .. tostring(err))
    warn("controller offline: " .. tostring(err))
  end
end

-------------------------------------------------------------------------------------------------
-- Reading WLED state and telling Control4
-------------------------------------------------------------------------------------------------
local function firstSegment(seg)
  if type(seg) ~= "table" then return nil end
  for _, s in ipairs(seg) do
    if type(s) == "table" and (s.id == nil or tonumber(s.id) == 0) then return s end
  end
  return type(seg[1]) == "table" and seg[1] or nil
end

function ApplyState(data)
  if type(data) ~= "table" then return end
  if data.on ~= nil then gState.on = data.on == true end
  if data.bri ~= nil then gState.bri = tonumber(data.bri) or gState.bri end
  if data.ps ~= nil then gState.ps = tonumber(data.ps) or -1 end
  local seg = firstSegment(data.seg)
  if seg then
    local c = type(seg.col) == "table" and seg.col[1] or nil
    if type(c) == "table" then
      gState.rgbw = { tonumber(c[1]) or 0, tonumber(c[2]) or 0, tonumber(c[3]) or 0, tonumber(c[4]) or 0 }
    end
    if seg.cct ~= nil then gState.cct = tonumber(seg.cct) or gState.cct end
    if seg.fx ~= nil then gState.fx = tonumber(seg.fx) or gState.fx end
  end
  ReportState()
end

-- The color the tape shows, as Control4 describes it: xy plus mode (0 full color, 1 white).
function CurrentColor()
  local r, g, b, w = gState.rgbw[1], gState.rgbw[2], gState.rgbw[3], gState.rgbw[4]
  if r + g + b == 0 then
    if w <= 0 then return nil end
    local warm, cool = tapeRange()
    local k = Color.cctToKelvin(gState.cct, warm, cool)
    local x, y = Color.kelvinToXy(k)
    return { x = x, y = y, mode = 1, kelvin = k }
  end
  local x, y = Color.rgbToXy(r, g, b)
  return { x = x, y = y, mode = 0 }
end

local function round4(v)
  return math.floor(v * 10000 + 0.5) / 10000
end

function ReportState(force)
  local level = gState.on and Color.briToLevel(gState.bri) or 0
  if force or level ~= gReported.level then
    gReported.level = level
    C4:SendToProxy(LIGHT_PROXY, "LIGHT_BRIGHTNESS_CHANGED", { LIGHT_BRIGHTNESS_CURRENT = level }, "NOTIFY")
  end
  local color = CurrentColor()
  if color then
    local x, y = round4(color.x), round4(color.y)
    if force or x ~= gReported.x or y ~= gReported.y or color.mode ~= gReported.mode then
      gReported.x, gReported.y, gReported.mode = x, y, color.mode
      C4:SendToProxy(LIGHT_PROXY, "LIGHT_COLOR_CHANGED", {
        LIGHT_COLOR_CURRENT_X = x,
        LIGHT_COLOR_CURRENT_Y = y,
        LIGHT_COLOR_CURRENT_COLOR_MODE = color.mode,
      }, "NOTIFY")
    end
  end
  local text = level == 0 and "Off" or (level .. "%")
  if color and color.mode == 1 then
    text = text .. ", " .. color.kelvin .. " K"
  elseif color then
    text = text .. string.format(", RGB %d/%d/%d", gState.rgbw[1], gState.rgbw[2], gState.rgbw[3])
  end
  if gState.fx and gState.fx > 0 then
    text = text .. ", effect " .. (gEffects[gState.fx + 1] or tostring(gState.fx))
  end
  updateProperty("Light State", text)
end

function SendCapabilities()
  local warm, cool = tapeRange()
  C4:SendToProxy(LIGHT_PROXY, "DYNAMIC_CAPABILITIES_CHANGED", {
    supports_color_correlated_temperature = true,
    color_correlated_temperature_min = warm,
    color_correlated_temperature_max = cool,
  }, "NOTIFY")
end

-------------------------------------------------------------------------------------------------
-- Changing WLED state. One POST at a time; commands that arrive meanwhile (a dragged slider)
-- are merged and sent as one when the reply comes back.
-------------------------------------------------------------------------------------------------
function MergePatch(into, patch)
  for k, v in pairs(patch) do
    if k == "seg" and type(into.seg) == "table" and type(v) == "table" then
      for sk, sv in pairs(v[1]) do into.seg[1][sk] = sv end
    else
      into[k] = v
    end
  end
  return into
end

function FlushPending()
  if gPending then
    local p = gPending
    gPending = nil
    SendState(p)
  end
end

function SendState(patch)
  if gInFlight then
    gPending = MergePatch(gPending or {}, patch)
    return
  end
  gInFlight = true
  patch.v = true -- WLED replies with the full state
  Http("POST", "/json/state", C4:JsonEncode(patch), function(data)
    gInFlight = false
    MarkOnline()
    ApplyState(data)
    FlushPending()
  end, function(err)
    gInFlight = false
    MarkFailure(err)
    FlushPending()
  end)
end

local function transitionUnits(rateMs)
  -- WLED counts transitions in 100 ms steps
  return round(clamp(tonumber(rateMs) or 0, 0, 6553500) / 100)
end

function TurnOn(rateMs)
  local patch = { on = true, tt = transitionUnits(rateMs) }
  if (gState.bri or 0) <= 0 then patch.bri = 255 end
  SendState(patch)
end

function TurnOff(rateMs)
  SendState({ on = false, tt = transitionUnits(rateMs) })
end

function SetLevel(level, rateMs)
  level = tonumber(level)
  if not level then return end
  if level <= 0 then
    TurnOff(rateMs)
    return
  end
  SendState({ on = true, bri = Color.levelToBri(level), tt = transitionUnits(rateMs) })
end

-- kelvin may be nil; then x/y and mode (1 white, 0 full color) say the color.
function SetColor(x, y, mode, kelvin, rateMs)
  local warm, cool = tapeRange()
  local seg = { id = 0, fx = 0 }
  if kelvin or mode == 1 then
    local k = kelvin or Color.xyToKelvin(x, y)
    k = clamp(k, warm, cool)
    seg.col = { { 0, 0, 0, 255 } }
    seg.cct = Color.kelvinToCct(k, warm, cool)
  elseif x and y then
    local r, g, b = Color.xyToRgb(x, y)
    seg.col = { { r, g, b, 0 } }
  else
    return
  end
  SendState({ seg = { seg }, tt = transitionUnits(rateMs) })
end

-------------------------------------------------------------------------------------------------
-- Control4 proxy commands
-------------------------------------------------------------------------------------------------
PROXY_COMMANDS = {
  ON = function() TurnOn() end,
  DYNAMIC_ON = function() TurnOn() end,
  OFF = function() TurnOff() end,
  DYNAMIC_OFF = function() TurnOff() end,
  TOGGLE = function()
    if gState.on then TurnOff() else TurnOn() end
  end,
  SET_LEVEL = function(p) SetLevel(p.LEVEL, 0) end,
  RAMP_TO_LEVEL = function(p) SetLevel(p.LEVEL, p.TIME) end,
  SET_BRIGHTNESS_TARGET = function(p) SetLevel(p.LIGHT_BRIGHTNESS_TARGET, p.RATE) end,
  SET_COLOR_TARGET = function(p)
    local kelvin = tonumber(p.LIGHT_COLOR_TARGET_COLOR_CORRELATED_TEMPERATURE)
    if kelvin and kelvin <= 0 then kelvin = nil end
    local rate = p.LIGHT_COLOR_TARGET_COLOR_RATE or p.LIGHT_COLOR_TARGET_RATE or p.RATE
    SetColor(tonumber(p.LIGHT_COLOR_TARGET_X), tonumber(p.LIGHT_COLOR_TARGET_Y),
      tonumber(p.LIGHT_COLOR_TARGET_MODE) or 0, kelvin, rate)
  end,
  GET_CONNECTED_STATE = function()
    C4:SendToProxy(LIGHT_PROXY, "ONLINE_CHANGED", { STATE = gState.online == true }, "NOTIFY")
  end,
  GET_LIGHT_LEVEL = function() ReportState(true) end,
}

function ReceivedFromProxy(idBinding, strCommand, tParams)
  tParams = tParams or {}
  Log("from proxy:", idBinding, strCommand, tParams)
  if idBinding ~= LIGHT_PROXY then return end
  local handler = PROXY_COMMANDS[strCommand]
  if handler then
    handler(tParams)
  else
    Log("not handled:", strCommand)
  end
end

-------------------------------------------------------------------------------------------------
-- Presets and effects
-------------------------------------------------------------------------------------------------
function RefreshPresets()
  Http("GET", "/presets.json", nil, function(data)
    local list = {}
    if type(data) == "table" then
      for k, v in pairs(data) do
        local id = tonumber(k)
        if id and id > 0 and type(v) == "table" then
          local name = (type(v.n) == "string" and v.n ~= "") and v.n or ("Preset " .. id)
          table.insert(list, { id = id, name = name })
        end
      end
    end
    table.sort(list, function(a, b) return a.id < b.id end)
    gPresets = list
    local names = {}
    for _, p in ipairs(list) do table.insert(names, p.id .. " - " .. p.name) end
    updateProperty("Presets", #names == 0 and "None saved" or table.concat(names, ", "))
  end, function(err) Log("presets not read:", err) end)
  Http("GET", "/json/effects", nil, function(data)
    if type(data) == "table" then gEffects = data end
  end, function(err) Log("effects not read:", err) end)
end

local function effectIndex(name)
  for i, n in ipairs(gEffects) do
    if n == name then return i - 1 end
  end
  return nil
end

function GetCommandParamList(commandName, paramName)
  local out = {}
  if commandName == "RUN_PRESET" then
    for _, p in ipairs(gPresets) do table.insert(out, p.id .. " - " .. p.name) end
  elseif commandName == "RUN_EFFECT" then
    for _, n in ipairs(gEffects) do
      if n ~= "RSVD" and n ~= "-" then table.insert(out, n) end
    end
  end
  return out
end

-------------------------------------------------------------------------------------------------
-- Device info, polling, actions and programming
-------------------------------------------------------------------------------------------------
function RefreshInfo()
  Http("GET", "/json/info", nil, function(info)
    MarkOnline()
    if type(info) ~= "table" then return end
    updateProperty("Firmware Version", info.ver or "")
    updateProperty("Device Name", info.name or "")
    updateProperty("MAC Address", info.mac or "")
    -- leds.lc: bit 0 RGB, bit 1 white, bit 2 CCT. A 5-channel RGB+CCT output reports all three.
    local lc = type(info.leds) == "table" and tonumber(info.leds.lc) or nil
    if lc and lc < 7 then
      warn("controller output is not RGB+CCT (lc=" .. lc .. "); check WLED LED Preferences")
    end
  end, MarkFailure)
end

function Poll()
  if not BaseUrl() or gInFlight then return end
  Http("GET", "/json/state", nil, function(data)
    MarkOnline()
    ApplyState(data)
  end, MarkFailure)
end

function StartPolling()
  if gPollTimer then
    gPollTimer:Cancel()
    gPollTimer = nil
  end
  local secs = clamp(tonumber(Properties["Poll Interval (s)"]) or 5, 2, 60)
  gPollTimer = C4:SetTimer(secs * 1000, function() Poll() end, true)
end

function Connect()
  gFailures = 0
  gState.online = nil
  gReported = {}
  if not BaseUrl() then
    updateProperty("Current Status", "Set the Device IP")
    return
  end
  updateProperty("Current Status", "Connecting")
  RefreshInfo()
  RefreshPresets()
  Poll()
end

ACTIONS = {
  TestConnection = function() Connect() end,
  RefreshPresets = function() RefreshPresets() end,
  TurnOn = function() TurnOn() end,
  TurnOff = function() TurnOff() end,
  PrintState = function()
    print("[WLED] state " .. dump(gState) .. " reported " .. dump(gReported))
  end,
}

COMMANDS = {
  RUN_PRESET = function(p)
    local id = tonumber(tostring(p.Preset or ""):match("^%s*(%d+)"))
    if id then SendState({ ps = id }) else warn("Run Preset: no preset chosen") end
  end,
  RUN_EFFECT = function(p)
    local fx = effectIndex(p.Effect)
    if fx then SendState({ on = true, seg = { { id = 0, fx = fx } } }) else warn("Run Effect: unknown effect") end
  end,
}

function ExecuteCommand(strCommand, tParams)
  tParams = tParams or {}
  Log("command:", strCommand, tParams)
  if strCommand == "LUA_ACTION" then
    local action = ACTIONS[tParams.ACTION]
    if action then action() end
    return
  end
  local command = COMMANDS[strCommand]
  if command then command(tParams) end
end

function OnPropertyChanged(strProperty)
  if strProperty == "Device IP" then
    Connect()
  elseif strProperty == "Poll Interval (s)" then
    StartPolling()
  elseif strProperty == "Tape Warm White (K)" or strProperty == "Tape Cool White (K)" then
    SendCapabilities()
    ReportState(true)
  end
end

-------------------------------------------------------------------------------------------------
-- Driver lifecycle
-------------------------------------------------------------------------------------------------
function OnDriverInit()
  gState.online = nil
end

function OnDriverLateInit()
  updateProperty("Driver Version", DRIVER_VERSION)
  SendCapabilities()
  StartPolling()
  Connect()
end

function OnDriverDestroyed()
  if gPollTimer then
    gPollTimer:Cancel()
    gPollTimer = nil
  end
end
