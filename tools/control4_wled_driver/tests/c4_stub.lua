-- A stand-in for the parts of the Control4 DriverWorks runtime the driver uses, so driver.lua
-- can run under plain Lua 5.1 in tests. HTTP is real (curl to the mock WLED server) but synchronous.
local json = dofile(TEST_DIR .. "/json.lua")

C4 = {}
Properties = {}
SENT = {}     -- notifications sent to the proxy: { id, cmd, params }
HTTP_LOG = {} -- requests made: { method, url, body }
TIMERS = {}

function C4:JsonEncode(t) return json.encode(t) end
function C4:JsonDecode(s) return json.decode(s) end
function C4:UpdateProperty(name, value) Properties[name] = tostring(value) end
function C4:ErrorLog(msg) LAST_ERROR = msg end

function C4:SendToProxy(id, cmd, params, kind)
  table.insert(SENT, { id = id, cmd = cmd, params = params, kind = kind })
end

function C4:SetTimer(ms, fn, repeating)
  local t = { ms = ms, fn = fn, repeating = repeating, cancelled = false }
  function t:Cancel() self.cancelled = true end
  table.insert(TIMERS, t)
  return t
end

local function shellQuote(s)
  return "'" .. tostring(s):gsub("'", "'\\''") .. "'"
end

function C4:url()
  local transfer = {}
  function transfer:SetOptions(o) self.options = o; return self end
  function transfer:OnDone(fn) self.done = fn; return self end
  local function run(self, method, url, body)
    table.insert(HTTP_LOG, { method = method, url = url, body = body })
    local tmp = os.tmpname()
    local cmd = "curl -s --noproxy '*' -m 3 -o " .. shellQuote(tmp .. ".out") .. " -w '%{http_code}' "
    if method == "POST" then
      local f = io.open(tmp, "w"); f:write(body or ""); f:close()
      cmd = cmd .. "-X POST -H 'Content-Type: application/json' --data-binary @" .. shellQuote(tmp) .. " "
    end
    local p = io.popen(cmd .. shellQuote(url))
    local code = tonumber(p:read("*a")) or 0
    p:close()
    local f = io.open(tmp .. ".out")
    local out = f and f:read("*a") or ""
    if f then f:close() end
    os.remove(tmp); os.remove(tmp .. ".out")
    if code == 0 then
      self.done(self, {}, 7, "could not connect")
    else
      self.done(self, { { code = code, body = out, headers = {} } }, 0, nil)
    end
    return self
  end
  function transfer:Get(url) return run(self, "GET", url) end
  function transfer:Post(url, data) return run(self, "POST", url, data) end
  return transfer
end

-- Test helpers
function LastSent(cmd)
  for i = #SENT, 1, -1 do
    if SENT[i].cmd == cmd then return SENT[i] end
  end
  return nil
end

function LastPost()
  for i = #HTTP_LOG, 1, -1 do
    if HTTP_LOG[i].method == "POST" then return json.decode(HTTP_LOG[i].body) end
  end
  return nil
end

function CountPosts()
  local n = 0
  for _, r in ipairs(HTTP_LOG) do
    if r.method == "POST" then n = n + 1 end
  end
  return n
end

JSON = json
