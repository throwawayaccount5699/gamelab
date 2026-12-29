"""The game's own network client, run headless: one request out, its reply in (OPT-30, step 1).

Why: OPT-30 pulls stage battle records from the official server, and the rules say every request is built by the
client's own code path, not by a hand-rolled copy (AGENTS.md section 1, live servers). The client's Lua network layer
(`ed.Rpc`, `ed.Net`, `ed.RpcMsgQueue`, `ed.RpcHelper`, `ed.RpcHeart`) runs in the hosted runtime (`gamelab.sim.host`).
Lua owns every number and every byte of the envelope: the flag bits, cliSeq and svrSeq, the sign / zlib / AES order,
the one-request-in-flight queue, the reply signature check, the heartbeat. Python stands in only for what the game gets
from C#, native code and the device (below), and carries bytes to and from the socket (`transport`).

    rpc = HostedRpc(transport, request_key, sign_key, clock)   # transport: connect(host, port), send(body), close(),
    rpc.set_hosts(["1.2.3.4:10000"])                           #   is_connected(); clock() -> seconds
    rpc.send("btrecord", {"queryBtRecord": record_id}, on_reply)   # on_reply(dn_bytes, error_code)
    rpc.tick()                                                 # the client's scheduler: connect timer, queue, heartbeat
    rpc.deliver_connected(); rpc.deliver(body); rpc.deliver_disconnected()   # what the C# socket would raise

`body` is a frame body without the u32 length (`gamelab.framing`, "len:u32be"), `bytes([flag]) + AES?(...)`.

Evidence (READ IN CODE, decompiled game_base, hot-update 1463096; line numbers are the work folder's
decompiled/hu_game_base.lua): `ed.Net` 12386-14700 (`_send` queues, `SendMsg` pops one, `PerformSend` builds the
frame, `PerformMsg`/`PerformDnMsg` read a reply), `ed.RpcMsgQueue` 20405-, `ed.RpcHelper` 19018-, `ed.NetworkHelper`
10993-11631 (flag length, compress threshold 512000, encrypt threshold 16), `ed.Rpc` 20478-21212. The C# surface the
Lua calls is `IGame.Network` (dump.cs class `Network`): `RegisterScriptHandler(NetworkHandler, fn)`,
`SetConnnectTimeout`, `SetMsgLength`, `Connect(host, port)`, `IsConnected`, `Send(bytes)`, `Close`; a received message
reaches `ProcessMsg` as an object with `Buffer`. Envelope layout: docs/protocol/transport.md.

Stand-ins, all for what C#, native code or the device supplies (`stand_ins()` lists them; nothing that decides bytes,
numbers or order is replaced, and no method of `ed.Net`, `ed.Rpc`, the queues, the helpers or `RpcHeart` is touched):
- native: `IGame.NetworkManager` / `IGame.NetworkHandler` (the socket, bound to `transport`; every other net tag gets
  its own inert object, MEASURED: one shared object let the world-map net overwrite the handlers), `encrypt.aes_encode`
  / `aes_decode` (LD-9, `gamelab.server.codec`), `network.sign` (LD-10), `zlib.deflate` / `inflate`, the lua-protobuf
  `encode` / `decode` of `lua_pb` (descriptor pool of Pb/igame.pbe; `ed.Protobuf` itself, with its xpcall wrapper,
  stays), `UnityEngine.Time` (the engine's clock fields `Tolua/UnityEngine/Time` copies once), `tointeger`,
  `ed.Sys.Now` (`socket.gettime`, from `clock`), `ed.Sys.Date` / `Time` (`os.date` / `os.time`, used for log strings).
- app-config: `ed.Application` reads (`IsAutoLogin` true, so the helper takes its hosts from the list given to
  `set_hosts`; `GetAppID`, `currVersion`, `FormatVersion`), the login token and the platform's app token the signature
  uses (`set_token`).
- UI and analytics sinks: `ed.EventReporter.SendEvent` / `ReportUA` (they forward analytics to the native SDK, READ IN
  CODE hu_game_base.lua 148552-148706), `ed.showNetFlower` / `closeNetFlower` (the spinner), `showNetConfirm` / `showToast` / `showLoginDialog` (the
  dialogs `ed.RpcHelper` raises for server errors, 19018-20214; recorded in `logs()` as `U name`).

Login and heartbeat (step 2). `configure(game_config)` calls the client's own `ed.NetworkManager:Init / SetProtoFilter /
SetHost` with the decoded Game.json, as `App.InitNetwork` does (READ IN CODE, App.lua 11389-11404); `sdk_login` and
`game_login` call `ed.LoginProxy:SendSdkLogin / SendLogin` (hu_game_base.lua 282405-282780), so the client itself resets
the token, signs with the app token or the iToken, sets the login state and keeps the iToken (`SetSdkLoginData`). The
heartbeat is the client's `ed.RpcHeart` (20214-20392), started by the connection (`ed.Net` OnConnected calls
`_heart:Start`, every send resets it) and driven by `tick()`; it sends only once the login state is Game. Stand-in for
this step: `ed.LoginProxy.FireEvent` of the one LoginProxy (the event bus the UI listens on; it carries the outcome to
`on_reply`, and nothing that decides bytes goes through it). `ed.Platform:SetAppToken` is the client's own setter (the
platform SDK calls it); `ed.LoginModel._token` is the field `SetSdkLoginData` writes (its initial value is set here).
Failures Python sees but the Lua cannot: the tick runs the connect under pcall, so `connect` and `send` of the transport
are guarded and the first exception class name is kept in `failure` (`("disconnect", name)` for a connect,
`("error", name)` for a send, a protobuf `encode` or `decode` stand-in that raised; the exception still goes on into the
Lua, so the client logs "proto decode failed" and calls no callback, and the session stops at once instead of waiting
out its timeout); a reply that never went through the decode stand-in is `("error", "MissingDecode")` and
its callback is not called. The session stops on `failure`.
ASSUMED: the Dn a login callback reads is the last `cs.Dn` decoded (one request in flight).

shortcut: tick() dispatches `UpdateBeat` itself (each listener under pcall, the opList run as the tolua event does)
instead of calling the global `Update`: two unrelated view singletons fail on state no client UI built here, and the
tolua event aborts the whole frame on the first failing listener. Failures are kept in `logs()`.
ASSUMED: the `LogicalUpdateBeat` and `FixedUpdateBeat` events carry nothing the request path needs (`ed.Timer`, which
runs the connect timer and the queue's timeouts, is on `UpdateBeat`).
ASSUMED: one connection (the "rpc" net, the main gate); the world-map net ("aoi") is never connected here.
"""
import struct
import zlib
from pathlib import Path

from lupa.lua54 import LuaError

from gamelab.server import codec
from gamelab.sim import host

NETWORK_HANDLER = {"OnConnected": 0, "OnDisconnected": 1, "OnMsg": 2}  # IGame.NetworkHandler (dump.cs enum)

# What the Lua sees of the C# side. The hex helpers carry binary strings across: lupa decodes a Lua string to
# Python as UTF-8, so every binary value crosses as hex; Python bytes cross to Lua as they are.
GLUE = r"""
local function hex(s) return (s:gsub('.', function(c) return string.format('%02x', c:byte()) end)) end
HX = hex
local tag_nets = {}
local function mknet(tag, bound)
  local n = {handlers = {}, tag = tag}
  function n:RegisterScriptHandler(id, f) self.handlers[id] = f end
  function n:SetConnnectTimeout(t) end
  function n:SetMsgLength(l) end
  function n:Connect(h, p) if bound then bound.connect(tostring(h), p) end end
  function n:IsConnected() if bound then return bound.is_connected() end return false end
  function n:Send(b) if bound then bound.send(hex(b)) end end
  function n:Close() if bound then bound.close() end end
  return n
end
rawset(IGame, 'NetworkHandler', {OnConnected = 0, OnDisconnected = 1, OnMsg = 2})
rawset(IGame, 'NetworkManager', {Instance = {GetNetwork = function(_, tag)
  if not tag_nets[tag] then tag_nets[tag] = mknet(tag, tag == 'rpc' and BOUND or nil) end
  return tag_nets[tag]
end}})
NETS = tag_nets
encrypt = {aes_encode = function(b) return PY.aes_encode(hex(b)) end, aes_decode = function(b) return PY.aes_decode(hex(b)) end}
network = {sign = function(b, t) return PY.sign(hex(b), hex(t)) end}
zlib = {deflate = function(b) return PY.deflate(hex(b)) end, inflate = function(b) return PY.inflate(hex(b)) end}
-- engine clock fields that Tolua/UnityEngine/Time copies from the native class on its first SetDeltaTime
rawset(UnityEngine, 'Time', {time = 0, timeSinceLevelLoad = 0, unscaledTime = 0, realtimeSinceStartup = 0,
  frameCount = 1, timeScale = 1, maximumDeltaTime = 0.3333333})
ed.Sys.Date, ed.Sys.Time = os.date, os.time                              -- native date helpers (log strings only)
ed.logError = ed.error                                                  -- C# logging sink, like ed.error
-- lua_extend's table.tostring2 (native): the client only logs with it
function table.tostring2(v)
  if type(v) ~= 'table' then return tostring(v) end
  local ks = {}
  for k in pairs(v) do ks[#ks + 1] = k end
  table.sort(ks, function(a, b) return tostring(a) < tostring(b) end)
  local o = {}
  for _, k in ipairs(ks) do o[#o + 1] = tostring(k) .. '=' .. table.tostring2(v[k]) end
  return '{' .. table.concat(o, ', ') .. '}'
end
function tointeger(v) return math.tointeger(v) or (type(v) == 'number' and math.tointeger(math.floor(v))) or nil end
"""

# After load: stand-ins that need the game's classes to exist.
AFTER_LOAD = r"""
ed.Sys.Now = function() return PY.now() end                            -- socket.gettime
-- UI: the network spinner and the dialogs the client raises for server errors (kept in logs() as `U name`)
ed.showNetFlower = function() end
ed.closeNetFlower = function() end
for _, n in ipairs({'showNetConfirm', 'showToast', 'showLoginDialog'}) do
  ed[n] = function(...) LOGS[#LOGS + 1] = 'U ' .. n end
end
local pb = require('lua_pb')
-- lua-protobuf's encode/decode: ed.Protobuf wraps them in xpcall and returns (ok, value) as the game expects.
local function safe(v)  -- strings cross to Python as hex
  if type(v) == 'string' then return HX(v) end
  if type(v) == 'table' then local o = {}; for k, x in pairs(v) do o[k] = safe(x) end; return o end
  return v
end
function pb.encode(t, v) return PY.encode(t, safe(v)) end
DN_HEX = setmetatable({}, {__mode = 'k'})   -- a decoded cs.Dn -> its bytes, for the reply callback
function pb.decode(t, data)
  local h = HX(data)
  local r = PY.decode(t, h)
  if t == 'cs.Dn' then DN_HEX[r] = h; LAST_DN = h end
  return r
end

-- tick(): the tolua Update event, one frame (see the module docstring, shortcut)
function HOSTED_TICK(dt)
  UnityEngine.Time:SetDeltaTime(dt, dt)
  local ev = UpdateBeat
  ev.lock = true
  for _, node in ilist(ev.list) do
    local ok, ok2, err = pcall(node, dt, dt)
    if not ok then ok2, err = false, ok2 end
    if not ok2 then
      local m = tostring(err):match('^[^\n]*')
      if not TICK_SEEN[m] then TICK_SEEN[m] = true; LOGS[#LOGS + 1] = 'T ' .. m end
    end
  end
  local ops = ev.opList
  ev.lock = false
  for i, f in ipairs(ops) do f(); ops[i] = nil end
end
TICK_SEEN = {}
"""

STAND_INS = {
    "native": ["IGame.NetworkManager", "IGame.NetworkHandler", "encrypt.aes_encode", "encrypt.aes_decode",
               "network.sign", "zlib.deflate", "zlib.inflate", "lua_pb.encode", "lua_pb.decode",
               "UnityEngine.Time", "tointeger", "ed.Sys.Now", "ed.Sys.Date", "ed.Sys.Time",
               "table.tostring2", "ed.logError"],
    "app-config": ["ed.Application.IsAutoLogin", "ed.Application.GetAppID", "ed.Application.currVersion",
                   "ed.Application.FormatVersion", "ed.LoginModel._token (initial)", "ed.LuaBridge.CallMethod"],
    "UI": ["ed.showNetFlower", "ed.closeNetFlower", "ed.showNetConfirm", "ed.showToast", "ed.showLoginDialog",
           "ed.LoginProxy.FireEvent", "ed.EventReporter.SendEvent", "ed.EventReporter.ReportUA"],
}


def hot_update_pool():
    """The descriptor pool of the newest hot-update schema set in WORK (`igame-hotupdate-*/Pb/igame.pbe`), or None.

    The captures hold requests of modules that only the hot update has (1162 grid_arena: MEASURED, 5 of 476 requests
    are not in the base pack's pool `host.pool()`). shortcut: repeats `gamelab.sim.host.pool()` for another file
    (host takes no path, and is not edited here)."""
    found = sorted(host.igame_dir().parent.glob("igame-hotupdate-*/Pb/igame.pbe"))
    if not found:
        return None
    return pool_from(found[-1])


def pool_from(pbe_path):
    """The descriptor pool of one `igame.pbe` schema set (a run of `<u32le length><FileDescriptorSet>`)."""
    from google.protobuf import descriptor_pb2, descriptor_pool
    data, p, files = Path(pbe_path).read_bytes(), 0, {}
    while p < len(data):
        n, = struct.unpack_from("<I", data, p)
        for f in descriptor_pb2.FileDescriptorSet.FromString(data[p + 4:p + 4 + n]).file:
            f.name = f.name.removeprefix(host.VENDORED)
            f.dependency[:] = [d.removeprefix(host.VENDORED) for d in f.dependency]
            files[f.name] = f
        p += 4 + n
    pool = descriptor_pool.DescriptorPool()
    while files:
        ready = [k for k, f in files.items() if not any(d in files for d in f.dependency)]
        if not ready:
            raise ValueError("hot-update schema imports do not resolve")
        for k in ready:
            pool.Add(files.pop(k))
    return pool


def _fill(msg, d):
    """A decoded-Lua dict (strings as hex) into a protobuf message by its descriptor. Unknown fields raise."""
    for k, v in d.items():
        f = msg.DESCRIPTOR.fields_by_name.get(k)
        if f is None:
            raise ValueError(f"{msg.DESCRIPTOR.full_name} has no field {k!r}")
        if f.message_type is not None and f.message_type.GetOptions().map_entry:
            kf, vf = f.message_type.fields_by_name["key"], f.message_type.fields_by_name["value"]
            items = enumerate(v, 1) if isinstance(v, list) else v.items()
            for mk, mv in items:
                tgt = getattr(msg, k)
                mk = _scalar(kf, mk)
                if vf.message_type is not None:
                    _fill(tgt[mk], mv or {})
                else:
                    tgt[mk] = _scalar(vf, mv)
        elif f.label == f.LABEL_REPEATED:
            vals = list(v) if isinstance(v, list) else ([] if not v else list(v.values()))
            for x in vals:
                if f.message_type is not None:
                    _fill(getattr(msg, k).add(), x or {})
                else:
                    getattr(msg, k).append(_scalar(f, x))
        elif f.message_type is not None:
            _fill(getattr(msg, k), v or {})
            if not (v or {}):
                getattr(msg, k).SetInParent()
        else:
            setattr(msg, k, _scalar(f, v))


def _scalar(f, v):
    if f.type == f.TYPE_STRING:
        return bytes.fromhex(v).decode("utf-8") if isinstance(v, str) else str(v)
    if f.type == f.TYPE_BYTES:
        return bytes.fromhex(v)
    if f.type == f.TYPE_BOOL:
        return bool(v)
    if f.type in (f.TYPE_FLOAT, f.TYPE_DOUBLE):
        return float(v)
    if f.type == f.TYPE_ENUM:
        if isinstance(v, str):
            return f.enum_type.values_by_name[bytes.fromhex(v).decode()].number
        return int(v)
    return int(v)


class HostedRpc:
    """One hosted client: its own Lua runtime, bound to `transport`. Two instances share nothing."""

    def __init__(self, transport, request_key, sign_key, clock, token="0" * 32, app_token="1" * 32, pool=None):
        """`pool`: the descriptor pool the Encode / Decode stand-ins use (default: the base pack's `host.pool()`;
        `hot_update_pool()` has the modules only the hot update carries)."""
        from google.protobuf import message_factory
        self._t, self._rk, self._sk, self._clock = transport, request_key, sign_key, clock
        self._factory = message_factory
        self._pool = pool or host.pool()
        self.yidun_push = False   # a `push.Push` with needReportYiDunToken came: the client would show a captcha
        self.on_decode = lambda name, data: None   # told the bytes of every message before it is decoded (OPT-77)
        self.push_errors = 0   # game push handlers that raised in state the headless client never built
        self.sdk_reply = None  # (svrID, iToken) of the last sdkLogin reply
        self.failure = None    # (stop reason, exception class name) of the first failure the Lua cannot show: the tick
                               # runs the connect under pcall, so a refused connect or a broken send is swallowed there
        self._cls = {}
        self._last = clock()
        self._pending = {}     # send key -> on_reply
        self._login_cb = None  # the pending sdk_login / game_login callback
        self._log_seen = 0
        self._lua = host.new_runtime(hotfix="off")  # the startup hotfix file rewrites the gate hosts
        lua = self._lua
        g = lua.globals()
        py = lua.table_from({
            "aes_encode": lambda h: codec.encrypt(self._rk, bytes.fromhex(h)),
            "aes_decode": lambda h: codec._ecb(self._rk, bytes.fromhex(h), decrypt=True),
            "sign": lambda b, t: codec.sign(bytes.fromhex(b), bytes.fromhex(t), self._sk),
            "deflate": lambda h: zlib.compress(bytes.fromhex(h)),
            "inflate": lambda h: zlib.decompress(bytes.fromhex(h)),
            "encode": self._guard("error", self._encode),
            "decode": self._guard("error", self._decode),
            "now": lambda: self._clock(),
            "reply": self._reply,
            "login_event": self._login_event,
        })
        g.PY = py
        g.BOUND = lua.table_from({
            "connect": self._guard("disconnect", lambda h, p: self._t.connect(h, int(p))),
            "send": self._guard("error", lambda h: self._t.send(bytes.fromhex(h))),
            "close": lambda: self._t.close(),
            "is_connected": lambda: bool(self._t.is_connected()),
        })
        lua.execute(GLUE)
        host.load(lua)
        lua.execute(AFTER_LOAD)
        self._config(token, app_token)
        self._hosts_set = False

    def _fail(self, reason, name):
        """Keep the first failure (only the exception class name: its message may hold a host)."""
        if self.failure is None:
            self.failure = (reason, name)

    def _guard(self, reason, fn):
        def run(*a):
            try:
                return fn(*a)
            except Exception as e:
                self._fail(reason, type(e).__name__)
                raise
        return run

    def _config(self, token, app_token):
        """App-config reads (ed.Application, the platform): what the game takes from the device and its config."""
        self._lua.globals().APP_TOKEN, self._lua.globals().LOGIN_TOKEN = app_token, token
        self._lua.execute(r"""
          local app = ed.Application
          app.IsAutoLogin = function() return true end
          app.GetAppID = function() return 'hosted' end
          app.currVersion = 0
          app.FormatVersion = function() return '0.0.0' end
          -- native bridge and analytics sinks the login path calls (`RpcHelper:Report` asks the bridge for the network
          -- type, `LoginProxy` reports funnel events); nothing here reaches the wire
          ed.LuaBridge.CallMethod = function() return nil end
          local rep = ed.EventReporter:GetInstance()
          rep.SendEvent = function() end
          rep.ReportUA = function() end
          ed.Platform:SetAppToken(APP_TOKEN)                 -- the client's own setter
          local lm = ed.Application:GetProxy(ed.LoginModel)
          lm._token = LOGIN_TOKEN                            -- the field SetSdkLoginData writes (model state)
          -- the LoginProxy's event bus (UI sink): the outcome of a login request goes to Python
          local lp = ed.Application:GetProxy(ed.LoginProxy)
          lp.FireEvent = function(self, ev, data)
            local E = event.LoginEvent
            local kind = (ev == E.Error and 'error') or (ev == E.Login and 'sdk') or (ev == E.LoginReply and 'game')
            if kind then PY.login_event(kind, LAST_DN or '') end
          end
        """)

    def set_token(self, token):
        self._lua.globals().LOGIN_TOKEN = token
        self._lua.execute("ed.Application:GetProxy(ed.LoginModel)._token = LOGIN_TOKEN")

    # ---- protobuf stand-ins (descriptor pool of the game's own schemas)
    def _msg_class(self, name):
        if name not in self._cls:
            self._cls[name] = self._factory.GetMessageClass(self._pool.FindMessageTypeByName(name))
        return self._cls[name]

    def _encode(self, name, tbl):
        m = self._msg_class(name)()
        _fill(m, host.to_py(tbl) or {})
        return m.SerializeToString()

    def _decode(self, name, h):
        data = bytes.fromhex(h)
        self.on_decode(name, data)
        m = self._msg_class(name).FromString(data)
        if name == "push.Push" and m.needReportYiDunToken:
            self.yidun_push = True
        return self._lua.table_from(host.lua_shape(m), recursive=True)

    def _reply(self, key, h):
        cb = self._pending.pop(key)
        if not h:   # the reply never went through the decode stand-in: nothing to read, never a success
            self._fail("error", "MissingDecode")
            return
        data = bytes.fromhex(h)
        dn = self._msg_class("cs.Dn").FromString(data)
        cb(data, dn.error.code if dn.HasField("error") else None)

    # ---- the public surface
    def set_hosts(self, hosts):
        """The gate's "ip:port" strings, in order, as the server list gives them to `ed.RpcHelper:InitHost`."""
        if not hosts:
            raise ValueError("no hosts: the client would never connect")
        self._lua.globals().HOSTS = self._lua.table_from([str(h) for h in hosts])
        self._lua.execute("ed.Rpc:GetHelper():InitHost(HOSTS)")
        self._hosts_set = True

    def configure(self, game_config):
        """What `App.InitNetwork` does with the decoded Game.json: the client's own `ed.NetworkManager` takes the proto
        filter (which requests are signed, checked, unencrypted) and the hosts (`config.host.gate` / `aoi`)."""
        for k in ("host", "protoFilter"):
            if k not in game_config:
                raise ValueError(f"game config has no {k!r}")
        if not game_config["host"].get("gate"):
            raise ValueError("no hosts: the client would never connect")
        g = self._lua.globals()
        g.GAME_CFG = self._lua.table_from(game_config, recursive=True)
        self._lua.execute("""
          local m = ed.NetworkManager
          m:Init()
          m:SetProtoFilter(GAME_CFG.protoFilter)
          m:SetHost(GAME_CFG.host)""")
        self._hosts_set = True

    def login_state(self):
        """The client's own login state of the network layer: "none", "sdk" or "game"."""
        return self._lua.eval("""(function()
          local s = ed.Rpc:GetHelper():GetLoginState()
          return (s == ed.LoginState.Game and 'game') or (s == ed.LoginState.Sdk and 'sdk') or 'none'
        end)()""")

    def sdk_login(self, fields, on_reply):
        """`LoginProxy:SendSdkLogin(appID, appUID, pToken, isDebug, svrLang)` after the platform SDK has set the app
        token (`ed.Platform:SetAppToken`). The client resets the login token, so the request is signed with `pToken`;
        the reply sets the login state to Sdk and keeps `iToken`. `on_reply(result, error_code)`: result is
        {"isNewAccount": bool} on success, None on error."""
        if not self._hosts_set:
            raise ValueError("configure or set_hosts first: no host to connect to")
        self._start_login(on_reply)
        g = self._lua.globals()
        g.LOGIN_ARGS = self._lua.table_from({k: fields[k] for k in ("appID", "appUID", "pToken", "isDebug", "svrLang")})
        self._lua.execute("""
          local a = LOGIN_ARGS
          ed.Platform:SetAppToken(a.pToken)
          ed.Application:GetProxy(ed.LoginProxy):SendSdkLogin(a.appID, a.appUID, a.pToken, a.isDebug, a.svrLang)""")

    def game_login(self, fields, on_reply):
        """`LoginProxy:SendLogin(appID, appUID, lang, timeZone, svrID, iToken, cmsPushID, deviceInfo, cliVersion, ip,
        hostUrl, douyinInfo)`, signed with the iToken the sdk reply gave. Refused unless the client's login state is
        Sdk. `on_reply(result, error_code)`: result is {"needReportYiDunToken": bool, "startCliSeq": int, "uid": int, "login": Dn_Login}
        on success; `uid` is `Dn_Login.user.uid` (ENV-2), 0 when the reply carries no user; `login` is the message."""
        if self.login_state() != "sdk":
            raise ValueError("sdk_login first: the client's login state is not Sdk")
        names = ("appID", "appUID", "lang", "timeZone", "svrID", "iToken", "cmsPushID", "deviceInfo", "cliVersion",
                 "ip", "hostUrl", "douyinInfo")
        self._start_login(on_reply)
        g = self._lua.globals()
        g.LOGIN_ARGS = self._lua.table_from({k: fields[k] for k in names if k in fields}, recursive=True)
        self._lua.execute("""
          local a = LOGIN_ARGS
          ed.Application:GetProxy(ed.LoginProxy):SendLogin(a.appID, a.appUID, a.lang, a.timeZone, a.svrID, a.iToken,
            a.cmsPushID, a.deviceInfo, a.cliVersion, a.ip, a.hostUrl, a.douyinInfo)""")

    def _start_login(self, on_reply):
        if self._login_cb is not None:
            raise ValueError("a login request is still pending")
        self._login_cb = on_reply
        self._log_seen = len(self.logs())

    def _login_event(self, kind, h):
        cb, self._login_cb = self._login_cb, None
        if cb is None:
            return
        dn = self._msg_class("cs.Dn").FromString(bytes.fromhex(h))
        if kind == "error":
            cb(None, dn.error.code if dn.HasField("error") else 0)
        elif kind == "sdk":
            self.sdk_reply = (dn.conn.sdkLogin.svrID, dn.conn.sdkLogin.iToken)
            cb({"isNewAccount": bool(dn.conn.sdkLogin.isNewAccount)}, None)
        else:
            cb({"needReportYiDunToken": bool(dn.conn.login.needReportYiDunToken),
                "startCliSeq": dn.conn.login.startCliSeq, "uid": dn.conn.login.user.uid, "login": dn.conn.login}, None)

    def _check_sign_failure(self):
        """The client's own signature check refuses a reply with `HandleMsgError(Code.SignCheckFailed)` and no
        callback (hu_game_base.lua 13872-13905); it logs `signature verify failed`. A pending login is then an error."""
        if self._login_cb is None:
            return
        logs = self.logs()
        new, self._log_seen = logs[self._log_seen:], len(logs)
        if any("signature verify failed" in m for m in new):
            cb, self._login_cb = self._login_cb, None
            cb(None, self._lua.eval("enum.Code.SignCheckFailed"))

    def send(self, module, body, on_reply):
        """`ed.Rpc:Send(module, {action = ...}, cb)`: the client queues it and connects when it is closed. Nothing
        goes out until `tick()` has run the connect timer and `deliver_connected()` has opened the connection."""
        if not self._hosts_set:
            raise ValueError("set_hosts first: no host to connect to")
        key = max(self._pending, default=0) + 1
        self._pending[key] = on_reply
        g = self._lua.globals()
        g.SEND_KEY = key
        g.SEND_MODULE = module
        g.SEND_BODY = self._lua.table_from(body, recursive=True)
        self._lua.execute("""
          local key = SEND_KEY
          ed.Rpc:Send(SEND_MODULE, SEND_BODY, function(dn)
            PY.reply(key, DN_HEX[dn] or '')
          end)""")

    def send_async(self, module, body, on_reply):
        """`ed.Rpc:SendAsync(module, body, cb)`: like `send`, but the queue may take the next request before this reply
        (the client's UI uses it for requests it does not wait on; READ IN CODE hu_game_base.lua 12120)."""
        if not self._hosts_set:
            raise ValueError("set_hosts first: no host to connect to")
        key = max(self._pending, default=0) + 1
        self._pending[key] = on_reply
        g = self._lua.globals()
        g.SEND_KEY = key
        g.SEND_MODULE = module
        g.SEND_BODY = self._lua.table_from(body, recursive=True)
        self._lua.execute("""
          local key = SEND_KEY
          ed.Rpc:SendAsync(SEND_MODULE, SEND_BODY, function(dn)
            PY.reply(key, DN_HEX[dn] or '')
          end)""")

    def host_data(self):
        """(host, port) the client's own `RpcHelper:GetHostData` picks from the hosts `configure` gave it."""
        h, p = self._lua.eval("(function() local h, p = ed.Rpc:GetHelper():GetHostData(); return h, p end)()")
        return str(h), int(p)

    def tick(self):
        now = self._clock()
        dt, self._last = max(now - self._last, 0.0), now
        self._lua.globals().HOSTED_TICK(dt)

    def deliver_connected(self):
        self._lua.execute("NETS.rpc.handlers[IGame.NetworkHandler.OnConnected]()")

    def deliver(self, body):
        self._lua.globals().DELIVER_BODY = body
        try:
            self._lua.execute("NETS.rpc.handlers[IGame.NetworkHandler.OnMsg]({Buffer = DELIVER_BODY})")
        except LuaError:
            if body[0] & 0x06 != 0x06:   # only a push may fail in game state the headless client never built
                raise
            self.push_errors += 1        # its svrSeq is already kept
        self._check_sign_failure()

    def deliver_disconnected(self):
        self._lua.execute("NETS.rpc.handlers[IGame.NetworkHandler.OnDisconnected]()")

    stand_ins = staticmethod(lambda: stand_ins())

    def logs(self):
        """Everything the client logged (ed.log/warn/error, one string each) and tick failures, as `T ...`."""
        logs = self._lua.globals().LOGS
        return [logs[i] for i in range(1, len(logs) + 1)]


def stand_ins():
    """The names replaced, by kind: native / app-config / UI."""
    return {k: list(v) for k, v in STAND_INS.items()}
