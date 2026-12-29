"""Run the game's own battle engine headless: its Lua 5.4 bytecode from WORK/igame in a lupa VM, no Unity, no network.

Why: the battle rules are the game's Lua (LD-1, LD-7), with hundreds of per-hero and per-skill scripts. Running that
code beats porting it: every hero's behaviour and the exact draw order come for free, and a Python port of a formula
(gamelab/sim/rules_*.py) can be checked against it hit by hit. The other group showed it works (IMPORTED, their
analysis/engine_host_spike.md): the battle bundles load, a battle ticks to a result, and the same seed gives the
same battle. This module is their harness, reworked to read the work folder and the game's own schemas.

    lua = host.new_runtime(); host.load(lua)                 # ~1 s, once per runtime
    msg = host.stage(lua, 200201, [{"tid": 1, "level": 100, "quality": 4}], seed=1)
    out = host.run(lua, msg)                                 # the engine's BtOutput, as Python dicts and lists

Inputs are a `msg.BtMsg` (the battle message the server sends and checks with this same Lua), checked against the
game's descriptor (Pb/igame.pbe) by build(). The engine reads its config tables itself.

Caveats:
- The engine needs some things C# and native code normally provide. PRELUDE (the other group's code)
  supplies real Lua for the few it needs (tolua storage, file probes, logging, a mini lua-protobuf for enums) and
  stubs for the rest; every stub access is counted per phase (`lua.keep.stubs`, not a global), and none
  happens during a battle (measured by them and in tests/test_host.py). The count finds a gap in the host. It is no
  safety check: code that wants to can use a stub without being counted.
- Parity: on the device the C++ helpers (hex maths, map data, A*, SmoothPath, SIM-4) run in C++; here
  `SwitchInjectCppMath(false)`, the game's own switch, runs their shipped Lua originals. Device behaviour now
  reproduced: the three hex helpers (HEX_NATIVE, SIM-7), the A* open list in the native sort order and no path cache
  (ASTAR_NATIVE, PATH_CACHE_OFF, SIM-8), and the Vector3 natives through the game's own wrappers (FMA,
  VECTOR3_NATIVE, VECTOR3_INJECT, VECTOR3_REGIONS, SIM-8). SmoothPath through the game's own ed.SmoothPathCpp wrapper on a
  float32 stand-in (SMOOTH_NATIVE, SIM-10). Still ASSUMED to match the device: the two
  Quaternion natives are float32 on the device and double here; the other map, hex and A* internals are not diffed;
  Vector3.AngleXYZ stays the Lua original (0 calls in 34 recorded battles). Compared with the device only through
  recorded battles (docs/sim/rules.md "Engine host").
- View code: hero and skill scripts animate through `ed.clientCall`, which the game runs under xpcall and survives.
  With no view here (`actor` nil, no InterludeManager) some of it fails; those errors are logged as `C`, not raised,
  as in the game's logic-only path. MEASURED (`tools.check_hits --every 20`): 61 of 1,164 battles log such errors,
  and view code inside clientCall made 0 `ed.rand` draws, so skipping it cannot move a battle's RNG.
- shortcut: one runtime per battle stream. After a Lua error, start a new runtime (the engine is left mid-battle).
- The client's startup hotfix file (SIM-22): when one lies in the pack's `hotfix/` folder, whoever put it there,
  `new_runtime` arranges that it runs at the client's three points while `load` loads the bundles (`gamelab.hotfix`), and
  `load` raises when it fails.
  `GAMELAB_HOTFIX=off` (or `new_runtime(hotfix="off")`) plays the pack alone, under the pack's own hash.
- Limits on the game's Lua (SANDBOX): it is not given Python's `eval` or builtins, underscore attributes of Python
  objects, or the library functions for a shell, the environment and files outside the pack, because no battle needs
  them. They stop accidents and code that was not written for this host. They are no security boundary: bytecode is run
  unchecked, and our own Lua shares the state with the game's. What runs is decided by the bytes of the pack
  and of its `hotfix/` folder, and it runs with the rights of this user. Our own Lua that needs a taken or narrowed
  `debug` function runs through `trusted`.
- Speed (SIM-5): a miss cache on the class system's `__index` (MISS_CACHE below, with its correctness argument),
  on by default; `GAMELAB_HOST_MISS_CACHE=0` (or `new_runtime(miss_cache="off")`) runs the game's lookup unchanged,
  `=verify` re-checks every cached answer against it. Battle results are the same with it on or off (SIM-5).
"""
import gc
import os
import struct
from functools import lru_cache

from gamelab import hotfix as startup_file
from gamelab.paths import work_dir

# App.luae load order: Framework/Init, then the merged bundles
BUNDLES = ["Framework/Init", "App", "game_base", "game_common1", "game_common2", "game_common3", "game_map",
           *[f"game_module{i}" for i in range(1, 12)], "game_flat_schema"]
# shortcut: grown one name at a time from load errors (the other group); battle code touching one shows in battle_stub_hits
NATIVE_ROOTS = ["UnityEngine", "IGame", "tolua", "CS", "igame", "CommonUtils", "LuaAddressables", "TMPro",
                "ConfigToolNative", "System", "uint64", "int64"]
NATIVE_MODULES = ["lpeg", "lua_libs", "lua_extend", "cjson", "socket", "mobdebug"]
VENDORED = "third/github.com/gogo/protobuf/protobuf/"  # gogo's copies of google/protobuf/*.proto

# SIM-22. What this takes away from the game's Lua: the library functions for a shell, the environment and files outside the
# pack's `igame/`. It is hygiene for accidents and for code that was not written for this host, and no security boundary:
# bytecode is run unchecked, and our own Lua shares the state. What runs is decided by the bytes of the pack and of
# its `hotfix/` folder, not here. This runs before any code of the pack, and `keep` has the originals that this module
# needs; it goes to Python (`new_runtime`), not to a global.
# - `os`, `io` and `debug` keep only the names listed. READ IN CODE (every bytecode file of the pack by its string constants,
#   the decompiled bundles by call site): the bundles call os.execute, io.popen, os.getenv and dofile only in editor and
#   debug branches, and of `debug` only traceback and getinfo. getmetatable and setmetatable stay for WATCH, MISS_CACHE
#   and tools.packfine.
# - `debug.getinfo` leaves out `func`, which would give an original that is on the stack. READ IN CODE: the bundles read
#   short_src, currentline, namewhat and name only (hu_game_base.lua 83606, 208547, 212614; hu_game_module1.lua 59211,
#   207965). The wrapper is one more frame, so a level counts from one further up. The originals also get checked arguments
#   only, and `load` gets text, never a reader.
# - `debug.setmetatable` refuses a userdata, and the metatable of lupa's Python objects is not shown. lupa and the io library
#   trust the metatable to say what the memory holds, so an exchange crashes the process. `inside` is called as a C function
#   for the same reason.
# - lupa's `python` table is taken away: nothing here uses it after this chunk.
# - Every library function used here or in WATCH is a local, because the game can replace a global.
# - `io.open` reads files below `igame/`, by real path (`_inside`); anything else is a missing file.
# - `load` takes text only. The pack's own bytecode goes through `keep`.
# - `require` has no file searchers of its own (C libraries among them); PRELUDE adds the pack's.
SANDBOX = r"""
local inside = ...
local keep = {load = load, debug = {}}
local open, load, type, pcall, tostring, select = io.open, load, type, pcall, tostring, select
local error, concat, find, gsub, iotype = error, table.concat, string.find, string.gsub, io.type
local tonumber, tointeger, running, getmetatable = tonumber, math.tointeger, coroutine.running, getmetatable
local getinfo, getmt, setmt = debug.getinfo, debug.getmetatable, debug.setmetatable
local file = getmetatable(io.stdout).__index
local fread, fclose = file.read, file.close
getmetatable(inside).__metatable = false
inside = python.as_function(inside)
python, package.loaded.python = nil, nil
for k, v in pairs(debug) do keep.debug[k] = v end
local function only(lib, names)
  for k in pairs(lib) do if not names[k] then lib[k] = nil end end
end
only(os, {clock = true, date = true, difftime = true, time = true})
only(io, {open = true, close = true, type = true})
only(debug, {traceback = true, getinfo = true, getmetatable = true, setmetatable = true})
package.loadlib, package.searchpath, loadfile, dofile = nil, nil, nil, nil
for i = #package.searchers, 2, -1 do package.searchers[i] = nil end
local function bad(n, name, want, got)
  error("bad argument #" .. n .. " to '" .. name .. "' (" .. want .. ' expected, got ' .. type(got) .. ')', 3)
end
debug.getinfo = function(a, b, c)
  local co
  if type(a) == 'thread' then
    if a ~= running() then co = a end
    a, b = b, c
  end
  if b == nil then b = 'nSlrutL' end
  if type(b) ~= 'string' then bad(2, 'getinfo', 'string', b) end
  if not find(b, '^[SlnrutLf]*$') then error("bad argument #2 to 'getinfo' (invalid option)", 2) end
  b = gsub(b, 'f', '')
  if type(a) ~= 'function' then
    local level = (type(a) == 'number' or type(a) == 'string') and tointeger(tonumber(a))
    if not level then bad(1, 'getinfo', 'integer', a) end
    if level < 0 or level > 1000000 then return nil end  -- Lua's stack ends there
    a = co and level or level + 1
  end
  local info
  if co then info = getinfo(co, a, b) else info = getinfo(a, b) end
  return info  -- no tail call: this frame is counted
end
debug.getmetatable = function(v)
  if type(v) == 'userdata' then return getmetatable(v) end
  return getmt(v)
end
debug.setmetatable = function(...)
  local v, mt = ...
  if type(v) == 'userdata' then error('no metatable is set on a userdata here', 2) end
  if select('#', ...) < 2 or mt ~= nil and type(mt) ~= 'table' then bad(2, 'setmetatable', 'nil or table', mt) end
  return setmt(v, mt)
end
local function allowed(p)
  if type(p) ~= 'string' then return false end
  local ok, yes = pcall(inside, p)
  return ok and yes == true
end
io.open = function(p, mode)
  if type(p) == 'number' then p = tostring(p) end
  if type(p) ~= 'string' then bad(1, 'open', 'string', p) end
  if (mode == nil or mode == 'r' or mode == 'rb') and allowed(p) then return open(p, mode) end
  return nil, p .. ': not a file of the script pack', 2
end
io.close = function(f)
  if iotype(f) ~= 'file' then error("bad argument #1 to 'close' (open file expected)", 2) end
  return fclose(f)
end
-- The whole text of a reader function, or nil and the error, as `load` gives it.
local function text(reader)
  local parts, n = {}, 0
  while true do
    local ok, s = pcall(reader)
    if not ok then return nil, s end
    if s == nil or s == '' then return concat(parts) end
    if type(s) ~= 'string' and type(s) ~= 'number' then return nil, 'reader function must return a string' end
    n = n + 1
    parts[n] = s
  end
end
_G.load = function(chunk, name, _, ...)
  if name ~= nil and type(name) ~= 'string' and type(name) ~= 'number' then bad(2, 'load', 'string', name) end
  if type(chunk) == 'function' then
    local s, e = text(chunk)
    if not s then return nil, e end
    chunk, name = s, name or '=(load)'
  elseif type(chunk) == 'number' then chunk = tostring(chunk)
  elseif type(chunk) ~= 'string' then bad(1, 'load', 'function', chunk) end
  return load(chunk, name, 't', ...)
end
function keep.read(p)
  local f = allowed(p) and open(p, 'rb')
  if not f then return nil end
  local s = fread(f, 'a')
  fclose(f)
  return s
end
return keep
"""

PRELUDE = r"""
local keep = ...
local load, getinfo, text = keep.load, keep.debug.getinfo, tostring
LOGS, MODULE_ERRORS = {}, {}
local stubs = {hits = {}, phase = 'load'}
keep.stubs = stubs

-- Native roots the C# side would inject. Every access is counted per phase so the report can say what battle code touched.
local function hit(p) local k = stubs.phase .. ' ' .. p; stubs.hits[k] = (stubs.hits[k] or 0) + 1 end
function mkstub(path)
  local cache = {}
  return setmetatable({}, {
    __index = function(_, k)
      local p = path .. '.' .. text(k); hit(p)
      cache[k] = cache[k] or mkstub(p); return cache[k]
    end,
    __call = function() hit(path .. '()'); return nil end,
    __tostring = function() return 'stub:' .. path end,
  })
end
for _, n in ipairs(NATIVE_ROOTS) do _G[n] = mkstub(n) end
-- Real Lua for the few tolua C functions/tables its own Lua runtime needs; anything else on `tolua` falls to the stub.
local tolua_stub, getters, setters, peers = tolua, setmetatable({}, {__mode = 'k'}), setmetatable({}, {__mode = 'k'}), setmetatable({}, {__mode = 'k'})
tolua = setmetatable({
  initget = function(t) getters[t] = getters[t] or {}; return getters[t] end,
  initset = function(t) setters[t] = setters[t] or {}; return setters[t] end,
  getpeer = function(u) return peers[u] end, setpeer = function(u, p) peers[u] = p end,
  traceback = debug.traceback, gettime = os.clock,
}, {__index = tolua_stub})
Mathf = {}  -- tolua C pre-creates it; Tolua/UnityEngine/Mathf.luae fills it in
-- igame.*Manager:getInstance() singletons (C#): real Lua for the methods config loading needs, stub for the rest.
local function singleton(name, methods) local o = setmetatable(methods, {__index = mkstub('igame.' .. name .. ':getInstance()')}); return {getInstance = function() return o end} end
local function exists(p) local f = io.open(DECODED .. '/' .. p, 'rb'); if f then f:close() return true end return false end
local igame_stub = igame
igame = setmetatable({
  -- answer from igame_decoded/, where every .lua ships as .luae
  FileUtils = singleton('FileUtils', {
    isFileExist = function(_, p) hit('FileUtils.isFileExist ' .. p); return exists(p) or exists(p .. 'e') end,
  }),
  -- no asset bundles here: nothing is a packaged file, so region-variant configs (X_global) fall back to X
  AssetsManager = singleton('AssetsManager', {
    isPackageFile = function(_, p) hit('AssetsManager.isPackageFile ' .. p); return false end,
    isPackageCompiledFile = function(_, p) hit('AssetsManager.isPackageCompiledFile ' .. p); return false end,
  }),
}, {__index = igame_stub})

-- Logging: ed.log/warn/error come from C# in the game.
Log = {Unknown = 0, Verbose = 1, Debug = 2, Info = 3, Warn = 4, Error = 5, Fatal = 6, Silent = 14, Disable = 15, level = 4}  -- tolua's levels
-- An error logged while ed.clientCall runs is tagged C: client (view) code the game runs under xpcall and survives.
CLIENT_DEPTH, CLIENT_DRAWS = 0, 0
local function logger(lv) return function(...) local t = table.pack(...); for i = 1, t.n do t[i] = tostring(t[i]) end; LOGS[#LOGS + 1] = ((lv == 'E' and CLIENT_DEPTH > 0) and 'C' or lv) .. ' ' .. table.concat(t, ' ') end end
ed = {log = logger('I'), logf = logger('I'), warn = logger('W'), error = logger('E'), Sys = {isEditor = false, Now = os.clock,  -- Now: Boot.luae sets it from socket.gettime; used for pool LRU stamps
  AndroidPlatform = 'Android', iOSPlatform = 'iOS', WindowsPlatform = 'Windows', MacroPlatform = 'iOS'}}  -- Boot.luae constants; this build is the iOS app
function ed.assert(c, ...) if not c then logger('A')(...) end return c end
enum, config = {}, {}  -- C#-created globals the framework fills (config: Config/*.luae chunks register into it)

for _, t in ipairs({'number', 'string', 'boolean', 'userdata', 'thread'}) do _G['is' .. t] = function(v) return type(v) == t end end  -- tolua C helpers
-- localStorage (C, sqlite-backed settings store): in memory and empty, like a fresh install; reads are counted.
local store = {}
localStorage = {init = function() end, free = function() end, clear = function() store = {} end,
  getItem = function(k) hit('localStorage.getItem ' .. tostring(k)); return store[k] end,
  setItem = function(k, v) store[k] = v end, removeItem = function(k) store[k] = nil end}

-- Minimal lua-protobuf (`require "lua_pb"`): only the enum calls the Enum framework module makes, fed from the .proto files.
local pb = {}
local function E(t) return PB_ENUMS[t] end
function pb.fields(t)
  local e = E(t); if not e then return nil end
  return function(_, prev)
    local i = prev and e.idx[prev] or 0
    local f = e.list[i + 1]; if f then return f[1], f[2] end
  end
end
function pb.enum(t, v) local e = E(t); return e and e.by[v] end
function pb.has_field(t, n) local e = E(t); return e ~= nil and e.by[n] ~= nil end
function pb.load() return true end
function pb.clear() end
function pb.option() end
package.preload['lua_pb'] = function() return pb end

-- Bundles do `luacode.Src_X = f; luacode:Src_X()`. Wrap each module so one failing module is recorded, not fatal.
-- The proxy stays empty so a module name defined twice still goes through __newindex.
MODULES = {}
luacode = setmetatable({}, {__index = MODULES, __newindex = function(_, k, f)
  rawset(MODULES, k, function(...)
    local r = table.pack(xpcall(f, debug.traceback, ...))
    if not r[1] then MODULE_ERRORS[#MODULE_ERRORS + 1] = {k, r[2]} end
    return table.unpack(r, 2, r.n)
  end)
end})

-- require "A.B.C" -> igame_decoded/A/B/C.luae (tolua's own Lua runtime and Src modules ship as .luae).
table.insert(package.searchers, 2, function(name)
  local path = DECODED .. '/' .. name:gsub('%.', '/') .. '.luae'
  local f = io.open(path, 'rb'); if not f then return nil end  -- the global: tools.packtrace records there
  f:close()
  local fn, err = load(keep.read(path) or '', '@' .. path, 'b')
  if not fn then error(err) end
  if name:find('^Tolua%.') then  -- tolua.lua requires its pieces in sequence; one Unity-only piece must not stop the rest
    local raw = fn
    fn = function(...)
      local r = table.pack(xpcall(raw, debug.traceback, ...))
      if not r[1] then MODULE_ERRORS[#MODULE_ERRORS + 1] = {name, r[2]}; return nil end
      return table.unpack(r, 2, r.n)
    end
  end
  return fn, path
end)
-- C libraries the game links natively; a stub module keeps the Lua that requires them loading.
for _, n in ipairs(NATIVE_MODULES) do package.preload[n] = function() return mkstub('require:' .. n) end end

-- Bytecode line numbers don't match the decompiled lua_source/, so name each frame by where its function lives in ed.*.
local fnames
function named_traceback(msg)
  if not fnames then
    fnames = {}
    for cname, cls in pairs(ed) do
      if type(cls) == 'table' then
        for k, v in pairs(cls) do if type(v) == 'function' and not fnames[v] then fnames[v] = 'ed.' .. tostring(cname) .. '.' .. tostring(k) end end
      elseif type(cls) == 'function' then fnames[cls] = 'ed.' .. cname end
    end
  end
  local out = {tostring(msg)}
  for lv = 2, 40 do
    local info = getinfo(lv, 'Slnf'); if not info then break end
    out[#out + 1] = string.format('  %s:%d %s', info.short_src, info.linedefined, fnames[info.func] or info.name or '?')
  end
  return table.concat(out, '\n')
end

function run_chunk(bytes, name)
  local fn, err = load(bytes, '@' .. name, 'b')
  if not fn then error(err, 0) end
  return fn()
end
"""


def igame_dir():
    return work_dir("igame")


def available():
    """True when the decoded pack is in the work folder (tools.decode_pkg)."""
    d = igame_dir()
    return (d / "Src" / "game_base.luae").is_file() and (d / "Pb" / "igame.pbe").is_file()


@lru_cache(maxsize=None)
def _files():
    """The FileDescriptorProtos of Pb/igame.pbe: (u32le length, FileDescriptorSet) records (LD-3)."""
    from google.protobuf import descriptor_pb2
    data, p, out = (igame_dir() / "Pb" / "igame.pbe").read_bytes(), 0, []
    while p < len(data):
        n, = struct.unpack_from("<I", data, p)
        out += descriptor_pb2.FileDescriptorSet.FromString(data[p + 4:p + 4 + n]).file
        p += 4 + n
    return out


@lru_cache(maxsize=None)
def pool():
    """An official descriptor pool of all 214 schema files. The game imports google/protobuf/* by its standard
    names and ships gogo's copies under VENDORED, so those are registered under the standard names."""
    from google.protobuf import descriptor_pool
    files = {}
    for f in _files():
        f = type(f).FromString(f.SerializeToString())
        f.name = f.name.removeprefix(VENDORED)
        f.dependency[:] = [d.removeprefix(VENDORED) for d in f.dependency]
        files[f.name] = f
    p, pending = descriptor_pool.DescriptorPool(), dict(files)
    while pending:
        ready = [n for n, f in pending.items() if not any(d in pending for d in f.dependency)]
        if not ready:
            raise ValueError(f"schema imports do not resolve: {sorted(pending)[:5]}")
        for n in ready:
            p.Add(pending.pop(n))
    return p


def _enums():
    """{'.enumx.BattleResult': [(name, value), ...]} for the top-level enums the engine compares against."""
    out = {}
    for f in _files():
        if f.name.startswith(("enumx/", "enumc/", "errorx/")):
            for e in f.enum_type:
                out[f".{f.package}.{e.name}"] = [(v.name, v.number) for v in e.value]
    return out


def _lua_text(value):
    """A Lua literal for an enum's name (a string) or number (an integer)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if value.isascii() and value.replace("_", "a").replace(".", "a").isalnum():  # nearly every name
        return f'"{value}"'
    keep = b"._"  # every other byte that is no ASCII letter or digit is written as its number
    return '"' + "".join(chr(b) if b < 128 and (chr(b).isalnum() or b in keep) else f"\\{b:03d}"
                         for b in value.encode()) + '"'


def enum_source(enums):
    """PB_ENUMS as Lua source: per enum `list` ({name, number} in the schema's order), `by` (name -> number, and number ->
    its first name) and `idx` (name -> place in the list), which is all that PRELUDE's `lua_pb` reads.

    Why text: the table was filled from Python one value at a time, and asking a Lua table from Python whether it has a key
    walks all its keys. MEASURED on this build (574 enums, 11,663 values): 826 ms of each new runtime that way, against
    under 10 ms for Lua to read this text; both give equal tables (tests/test_host_enums.py)."""
    out = ["return {"]
    for t, fields in enums.items():
        by, idx = {}, {}
        for i, (n, v) in enumerate(fields, 1):
            by[n], idx[n] = v, i
            by.setdefault(v, n)
        rows = ",".join(f"{{{_lua_text(n)},{_lua_text(v)}}}" for n, v in fields)
        out.append(f"[{_lua_text(t)}]={{list={{{rows}}},"
                   f"by={{{','.join(f'[{_lua_text(k)}]={_lua_text(v)}' for k, v in by.items())}}},"
                   f"idx={{{','.join(f'[{_lua_text(k)}]={v}' for k, v in idx.items())}}}}},")
    out.append("}")
    return "\n".join(out)


_ENUM_TEXT = {}


def _enum_source():
    """`enum_source` of this process's enums, written once: kept with the enums it was written for, so another pack's
    enums (a test's made-up work folder, `_files.cache_clear()`) get their own text."""
    enums = _enums()
    if _ENUM_TEXT.get("of") != enums:
        _ENUM_TEXT["of"], _ENUM_TEXT["text"] = enums, enum_source(enums)
    return _ENUM_TEXT["text"]


def miss_cache_mode(mode=None):
    """"on" (default), "off" or "verify"; None reads GAMELAB_HOST_MISS_CACHE (1/on, 0/off, verify)."""
    if mode is None:
        mode = os.environ.get("GAMELAB_HOST_MISS_CACHE", "on")
    mode = {"1": "on", "0": "off"}.get(mode, mode)
    if mode not in ("on", "off", "verify"):
        raise ValueError(f"miss_cache must be on, off or verify, not {mode!r}")
    return mode


def _inside(root):
    """The test for a file below `root`: by real path, so neither `..` nor a link leads out."""
    top = os.path.join(os.path.realpath(root), "")

    def inside(path):
        return "\0" not in path and ".." not in path.replace("\\", "/").split("/") and \
            os.path.realpath(path).startswith(top)
    return inside


def _no_private(obj, name, setting):
    """lupa's attribute filter: Lua gets no underscore name of a Python object. A function's `__globals__` is all of
    Python."""
    if isinstance(name, str) and name.startswith("_"):
        raise AttributeError("not available to Lua")
    return name


@lru_cache(maxsize=None)
def _runtime_class():
    from lupa import lua54

    class Runtime(lua54.LuaRuntime):
        """A Lua runtime with room for `keep`, what SANDBOX took from the game."""
        keep = None
    return Runtime


def sandboxed(root, before=""):
    """A runtime with the limits of SANDBOX: its `io.open` reads files below `root` only. No security boundary (see there).
    `before` is our own Lua that must run before SANDBOX."""
    gc.collect()  # `keep` and its runtime refer to each other, so a dropped runtime is freed here and not at once
    lua = _runtime_class()(register_eval=False, register_builtins=False, attribute_filter=_no_private)
    lua.execute(before)
    lua.keep = lua.execute(SANDBOX, _inside(root))
    return lua


def trusted(lua, code):
    """Run our own Lua with the whole `debug` library, which SANDBOX narrows for the rest. The name says whose code it is;
    it is no protection."""
    keep = getattr(lua, "keep", None)
    return lua.execute("local debug = ... " + code, keep.debug if keep else lua.globals().debug)


def bundle_runner(lua):
    """The function that runs a bundle's bytecode. It is taken out of the globals, so that a bundle does not call it by
    accident (SANDBOX: no security boundary)."""
    run, lua.globals().run_chunk = lua.globals().run_chunk, None
    return run


def new_runtime(miss_cache=None, hotfix=None):
    """`hotfix`: "auto" (the pack's startup hotfix file, when it has one) or "off"; None reads GAMELAB_HOTFIX."""
    file, miss = startup_file.selected(work_dir(), hotfix), miss_cache_mode(miss_cache)
    # WATCH before SANDBOX, PRELUDE and the bundles, so every captured rawset/setmetatable is the watched one
    lua = sandboxed(igame_dir(), WATCH if miss != "off" else "")
    g = lua.globals()
    g.HOST_MISS_MODE = miss
    g.NATIVE_ROOTS = lua.table_from(NATIVE_ROOTS)
    g.NATIVE_MODULES = lua.table_from(NATIVE_MODULES)
    g.DECODED = str(igame_dir())
    g.PB_ENUMS = lua.execute(_enum_source())
    lua.execute(PRELUDE, lua.keep)
    if file:
        startup_file.install(lua, file.chunk, file.facts["version"])
    return lua


def load(lua, native_hex=True, native_path=True):
    """Load the battle bundles in the game's order. Modules that need Unity fail and are recorded, not fatal.
    native_hex=False keeps the Lua originals of the three hex helpers (tools.round_parity's baseline).
    native_path=False keeps the Lua original A* open list (the heap), for tools.check_path."""
    run_chunk = bundle_runner(lua)
    lua.execute(FMA)
    lua.execute(VECTOR3_NATIVE)  # before the require: Tolua/UnityEngine/Vector3 registers the natives when it loads
    lua.execute(SMOOTH_NATIVE)  # the global SmoothPath: game_module1 builds ed.SmoothPathCpp on it at load (SIM-10)
    lua.execute("local ok, e = xpcall(require, debug.traceback, 'Tolua.tolua'); "
                "if not ok then MODULE_ERRORS[#MODULE_ERRORS+1] = {'Tolua.tolua', e} end")
    lua.execute("SwitchInjectCppMath(false)")  # the game's switch: Lua originals of the C++ helpers (see Caveats)
    lua.execute(VECTOR3_INJECT)
    src = igame_dir() / "Src"
    for b in BUNDLES:
        run_chunk((src / f"{b}.luae").read_bytes(), f"Src/{b}.luae")
        if native_hex and b == "game_base":  # where the game injects its natives: game_module1's BattleMapMgr captures them at load
            orig = lua.eval("ed.BattleHexgonUtil.ConvertCoordinateCubeToOddR")
            lua.execute(HEX_NATIVE)
            trusted(lua, HEX_CAPTURE)(orig)
        if b == "game_module1":  # the map natives, once the class exists (not under native_hex)
            lua.execute(MAP_NATIVE)(lua.eval("ed.BattleMapMgr.class"))
    if lua.eval("ed.SmoothPathCpp") is None:
        raise RuntimeError("host: no ed.SmoothPathCpp")
    lua.execute("ed.SmoothPath = ed.SmoothPathCpp")  # the device's choice when IsInjectCppMath() (hu_game_module1.lua 106386-106528)
    # the game preloads the battle tables' split indexes at startup
    lua.execute("for _, n in ipairs(ed.getBattleIndexPrewarnList({})) do ed.ConfigMgr:LoadConfigFile(n) end")
    lua.execute(CLIENT_CALL)
    lua.execute(AUTO_ULT)
    lua.execute(SMOOTH_PATH)
    lua.execute(VECTOR3_REGIONS)
    if native_path:
        lua.execute(ASTAR_NATIVE)
        lua.execute(PATH_CACHE_OFF)
    if lua.globals().HOST_MISS_MODE != "off":
        trusted(lua, MISS_CACHE)(lua.eval("ed.Unit"), lua.globals().HOST_MISS_MODE)
    lua.keep.stubs.phase = "battle"


# SIM-5: a miss cache for the class system's `__index`. Nearly all of its
# calls are misses, optional fields absent on an instance, such as `actor`, `manually_casting`.
#
# The game's code (READ IN CODE, Framework/Init, decompiled Src_Framework_Extends_Functions `class`; the hot-update
# 1463096 Init differs only elsewhere): `class(name, ...)` returns a table C with C.class = C, C.__index = C,
# C.__supers = {BASE, supers...} (BASE: a plain table of shared methods, no metatable, always first) and the
# metatable M shared by every class, whose only field is
#     M.__index = function(c, k)
#       local cls = rawget(c, "class")
#       for _, s in ipairs-like(cls.__supers) do if s[k] then c[k] = s[k]; return s[k] end end
#     end
# An instance's own metatable has __index = C. So `obj.k` with k on neither obj nor C calls M.__index(C, k), which
# walks the whole super graph (s[k] on a class recurses through M.__index) and returns nil, every time: hits are
# cached on C (`c[k] = s[k]`), misses are not.
#
# The cache: a miss of k on class C is remembered with the current EPOCH, and answered nil while EPOCH is unchanged.
# Why that answer is the game's: the walk returned nil, so every table it read had k raw nil or false (a truthy one is
# a hit). The miss is cached only when (a) every table read had k raw nil (none false), and (b) every table read is
# a class whose metatable is M, or BASE. The walk's result then stays nil until one of the tables it read gets k
# (nil -> non-nil), gets another metatable, or the graph's shape changes. Each of those bumps EPOCH:
# - a new key on a class by assignment: M.__newindex (added here; it does the same rawset the VM would do);
# - a new key on BASE by assignment: a metatable with that __newindex is put on BASE (it had none); that
#   metatable has the same __newindex itself, so a field added to it in place bumps too, and a miss that read BASE
#   is cached only while BASE still has it and it has no __index;
# - a new key on either by rawset, or a new metatable on either by setmetatable / debug.setmetatable: WATCH wraps
#   those globals before any game code loads, so every module's captured copy is the wrapped one (same
#   arity, results and errors as the originals). A new metatable
#   on BASE turns the cache off for good (BASE would no longer be watched).
# The game's own hit fill `c[k] = s[k]` goes through M.__newindex too, so it bumps EPOCH; misses never write.
# Instances are untouched: an instance's own field shadows the class before M.__index is ever reached.
# Not watched, ASSUMED: replacing an existing class's `class` or `__supers` field, or editing a `__supers` array in
# place. READ IN CODE: the only `__supers` writes in Framework/Init, game_base, game_common1/2, game_module1/2/6
# (decompiled, all that carry the string except game_debug, which the host does not load) are class() itself and
# instance constructors (`InitGetAndSet`, `_initGetAndSet`, item Ctors) that give the instance its own __supers and
# its own metatable (a metatable change on a class would bump EPOCH anyway). MEASURED: `verify` mode re-runs the
# game's walk for every cached answer and counts disagreements (SIM-5).
WATCH = r"""
HOST_WATCH = {}
do
  local W, select, getmt, rawget, rawequal, type = HOST_WATCH, select, debug.getmetatable, rawget, rawequal, type
  local pcall, error, getinfo = pcall, error, debug.getinfo
  W.setmetatable, W.raw_rawset = setmetatable, rawset
  local function watched(t)
    return type(t) == 'table' and (rawequal(getmt(t), W.mt) or rawequal(t, W.base) or rawequal(t, W.base_mt))
  end
  local function remeta(t)
    if W.mt and watched(t) then
      W.bump()
      if rawequal(t, W.base) then W.base = nil end
    end
  end
  -- Wrappers keep the original's arity, results and errors: the arguments pass through as they came; each original
  -- is called through a local of its own name (so an error names it), and an error is raised again at the
  -- wrapper's caller, where the original would have put it (or with no position, if it had none).
  local function reraise(e)
    local here = getinfo(1, 'S').short_src .. ':'
    if type(e) == 'string' and e:sub(1, #here) == here then error((e:gsub('^[^:]*:%d+: ', '', 1)), 3) end
    error(e, 0)
  end
  do
    local rawset = rawset
    local function call(...) local r = rawset(...); return r end
    _G.rawset = function(...)
      local t, k = ...
      if W.mt and select('#', ...) >= 3 and watched(t) and rawget(t, k) == nil then W.bump() end
      local ok, r = pcall(call, ...)
      if ok then return r end
      reraise(r)
    end
  end
  do
    local setmetatable = setmetatable
    local function call(...) local r = setmetatable(...); return r end
    _G.setmetatable = function(...)
      if select('#', ...) >= 2 then remeta((...)) end
      local ok, r = pcall(call, ...)
      if ok then return r end
      reraise(r)
    end
  end
  do
    local setmetatable = debug.setmetatable
    local function call(...) local r = setmetatable(...); return r end
    debug.setmetatable = function(...)
      if select('#', ...) >= 2 then remeta((...)) end
      local ok, r = pcall(call, ...)
      if ok then return r end
      reraise(r)
    end
  end
end
"""
MISS_CACHE = r"""
return function(cls, mode)
  local W = HOST_WATCH
  local rawget, rawequal, getmt = rawget, rawequal, debug.getmetatable
  local raw_rawset = W.raw_rawset
  local M = getmt(cls)
  local base = rawget(cls, '__supers')[1]
  local orig = rawget(M, '__index')
  assert(type(orig) == 'function' and next(M, next(M)) == nil, 'class metatable is not {__index = function}')
  assert(getmt(base) == nil and rawget(cls, 'class') == cls, 'class system is not the one MISS_CACHE was written for')
  local epoch, misses, weak = 0, {}, {__mode = 'k'}
  W.setmetatable(misses, weak)
  local function bump() epoch = epoch + 1 end
  W.bump = bump
  HOST_MISS = {hits = 0, verified = 0, wrong = 0, epoch = function() return epoch end,
               cached = function(c, k) local m = misses[c]; return m ~= nil and m[k] == epoch end}
  local S = HOST_MISS

  -- true when the walk M.__index(c, k) just did (and missed) read only watched tables with k raw nil (see above)
  local function cacheable(c, k)
    local cl = rawget(c, 'class')
    local supers = type(cl) == 'table' and rawget(cl, '__supers')
    if type(supers) ~= 'table' or getmt(supers) ~= nil then return false end
    for i = 1, #supers do
      local s = supers[i]
      if type(s) ~= 'table' or rawget(s, k) ~= nil then return false end
      if rawequal(s, W.base) then
        -- BASE: no supers, raw lookup only, while its metatable is still the watch one with no __index
        if not rawequal(getmt(s), W.base_mt) or rawget(W.base_mt, '__index') ~= nil then return false end
      elseif rawequal(getmt(s), M) then
        local m = misses[s]
        if not (m and m[k] == epoch) and not cacheable(s, k) then return false end
      else
        return false
      end
    end
    return true
  end

  local function remember(c, k, m)
    if not m then m = W.setmetatable({}, weak); misses[c] = m end
    m[k] = epoch
  end

  local index
  if mode == 'verify' then
    local bypass = false
    index = function(c, k)
      local m = misses[c]
      if not bypass and m and m[k] == epoch then
        S.hits, S.verified = S.hits + 1, S.verified + 1
        bypass = true
        local ok, v = pcall(orig, c, k)
        bypass = false
        if not ok then error(v, 0) end
        if v ~= nil then S.wrong = S.wrong + 1 end
        return v
      end
      local e = epoch
      local v = orig(c, k)
      if v == nil and e == epoch and k ~= nil and k == k and W.base and cacheable(c, k) then remember(c, k, m) end
      return v
    end
  else
    index = function(c, k)
      local m = misses[c]
      if m and m[k] == epoch then return nil end
      local e = epoch
      local v = orig(c, k)
      if v == nil and e == epoch and k ~= nil and k == k and W.base and cacheable(c, k) then remember(c, k, m) end
      return v
    end
  end
  local function newindex(t, k, v) bump(); return raw_rawset(t, k, v) end
  M.__index, M.__newindex = index, newindex
  -- BASE's metatable is watched itself: a field added to it in place (`getmetatable(BASE).__index = t`) bumps
  local base_mt = W.setmetatable({__newindex = newindex}, {__newindex = newindex})
  W.setmetatable(base, base_mt)
  W.mt, W.base, W.base_mt = M, base, base_mt
end
"""


def miss_cache_stats(lua):
    """{"mode", "verified", "wrong", "epoch"} of a runtime's miss cache: wrong > 0 would mean a cached answer that
    the game's own walk does not give (only counted in verify mode, which then returns the walk's answer)."""
    g = lua.globals()
    s = g.HOST_MISS
    if s is None:
        return {"mode": g.HOST_MISS_MODE}
    return {"mode": g.HOST_MISS_MODE, "verified": s.verified, "wrong": s.wrong, "epoch": s.epoch()}


# ed.clientCall(f) runs view-only code under xpcall: an error there is logged ([battleBug]) and the battle goes on
# (READ IN CODE, game_module1 78850-78893). Hero and skill scripts use it for animation; with no view (`actor` nil,
# no InterludeManager) it fails the same way in the game's own logic-only path. The wrapper marks those logs, and
# counts ed.rand draws made inside it: a draw there would make the battle depend on view code.
CLIENT_CALL = """
local cc, rand = ed.clientCall, ed.rand
ed.clientCall = function(...)
  CLIENT_DEPTH = CLIENT_DEPTH + 1
  local r = table.pack(pcall(cc, ...))
  CLIENT_DEPTH = CLIENT_DEPTH - 1
  if not r[1] then error(r[2], 0) end
  return table.unpack(r, 2, r.n)
end
ed.rand = function(...) if CLIENT_DEPTH > 0 then CLIENT_DRAWS = CLIENT_DRAWS + 1 end return rand(...) end
"""
# The client's auto-ult button (OPT-7). `BattleEngine:SetAutoUlt` sets `_isAutoUlt`; each unit copies
# `BattleEngine:IsAutoUlt()` when it is built, and every tick each live player unit with `isAutoUlt` calls
# `AutoManuallyCastSkill`, which taps its ultimate (`ManuallyCastSkill`: an `UltSkill` operation at the current tick)
# unless the battle replays input operations (READ IN CODE, decompiled hot-update game_module1 84167-84180, 83233-83250,
# 130820-130825, 140148-140205, 84181-84250). `ResetBattle` clears `_isAutoUlt`, so the host answers IsAutoUlt itself.
AUTO_ULT = """
HOST_AUTO_ULT = false
local E = ed.BattleEngine
local is_auto = E.IsAutoUlt
E.IsAutoUlt = function(self) if HOST_AUTO_ULT then return true end return is_auto(self) end
"""
# SIM-4. A projectile's path is an `ed.SmoothPath` built from its trajectory's waypoints `{x, y, z, roll}`
# (`ed.Trajectory:InitSmoothPath` passes `waypoints[i][4]` as the roll). On the device `IsInjectCppMath()` makes it
# `ed.SmoothPathCpp`, whose native `igame::SmoothPath::lua_setWaypoints` reads each of the four with
# `lua_tonumberx(L, -1, NULL)`, which gives 0 for a missing value (READ IN CODE, iOS 1.8.21 UnityFramework 0xa2c8e0:
# rawgeti 1..4, tonumberx, fcvt to float). Here `SwitchInjectCppMath(false)` runs the Lua original `ed.SmoothPathLua`,
# whose `EvaluateOrientationForward` does arithmetic on `.roll` and fails on nil. MEASURED: Artifact 8007's skill
# (9506) has a 2-point trajectory whose end point has no roll, so every
# battle with it failed. A missing number is set to 0.0 in place, as the native copy reads it: the list is a fresh
# local of InitSmoothPath that nothing else keeps, and copying would allocate class instances (and instance ids).
# shortcut: the native copy also stores each number as a float (fcvt); the Lua original keeps doubles (Engine host row).
SMOOTH_PATH = """
local SP = ed.SmoothPathLua
local ctor = SP.Ctor
SP.Ctor = function(self, waypoints, looped)
  for _, w in ipairs(waypoints) do
    w.posX, w.posY, w.posZ, w.roll = w.posX or 0.0, w.posY or 0.0, w.posZ or 0.0, w.roll or 0.0
  end
  return ctor(self, waypoints, looped)
end
"""
# SIM-7. On the device `IsInjectCppMath()` makes `ed.BattleHexgonUtil` call native C++ (iOS 1.8.21 UnityFramework);
# the shipped Lua originals differ from it in arithmetic, so the same battle moves a unit to another cell. READ IN CODE
# (llvm-objdump of each function; notes in WORK/rea/native_parity/): every native constant is a float32 value stored
# in a double, and the arithmetic is double.
#  - lua_oddRToBattlePosition 0xa76bf8: x = (size * C) * (col + 0.5 * (row & 1)), y = (size * 1.5) * row, the Lua
#    original's operand order, but C = 1.7320507764816284 (float32 sqrt 3, at 0x7cc0818), not math.sqrt(3). The native
#    fma(row & 1, 0.5, col) is exact, so plain arithmetic gives the same double.
#  - lua_battlePositionToCube 0xa76cb8 / roundCube 0xa7772c: q = fma(x, 0.5773502588272095, y * -0.3333333432674408) /
#    size, r = (y * 0.6666666865348816) / size, s = -q - r (constants at 0x7cc0820-0x7cc0830). Each value is rounded
#    by sample_round_v1 0xa77480 = floor(v + 0.5 + 1e-8) (the game sets version 1 with SetCurrentlyUsedVersion(1)); the
#    Lua original rounds floor(v + 0.5). The tie rule of roundCube is the Lua CubeRound's.
#  - lua_battlePositionToOddR 0xa76d94 / 0xa77900: the same cube, then col = q + (r >> 1), row = r. The Lua original's
#    ConvertCoordinateCubeToOddR is q + (r - (r & 1)) // 2, equal for integers, so it is called for the same results.
# Lua has no fma: it is built from a Dekker two-product and a two-sum.
# shortcut: the last step s + (t + e) is not proven correctly rounded (the sum of the two error terms is rounded once
# before it is added); MEASURED 0 misses against an exact Fraction fma in 300,000 pseudo-random inputs (1 run,
# tests/test_host_hex.py asserts 0 on 20,000).
FMA = """
local SPLIT = 134217729.0
local function split(a) local t = SPLIT * a; local hi = t - (t - a); return hi, a - hi end
function HOST_FMA(a, b, c)
  a, b, c = a * 1.0, b * 1.0, c * 1.0  -- luaL_checknumber gives a double: an integer argument is converted first
  local p = a * b
  local ah, al = split(a)
  local bh, bl = split(b)
  local e = ((ah * bh - p) + ah * bl + al * bh) + al * bl
  local s = p + c
  local bb = s - p
  local t = (p - (s - bb)) + (c - bb)
  local r = t + e
  if r == 0 then return s end  -- an exact cancel: s is the sign of the fused result (s + 0.0 would turn -0.0 into +0.0)
  return s + r
end
"""
HEX_NATIVE = """
local H = ed.BattleHexgonUtil
local function f32(x) return (string.unpack("f", string.pack("f", x))) end
local SQ3 = f32(math.sqrt(3))
local CQ, CY, CR = f32(math.sqrt(3) / 3), f32(-1 / 3), f32(2 / 3)
local function round(v) return math.floor(v + 0.5 + 1e-8) end
H.OddRToBattlePosition = function(col, row, size)
  return size * SQ3 * (col + 0.5 * (row & 1)), size * 1.5 * row
end
local function cube(x, y, size)
  local q = HOST_FMA(x, CQ, y * CY) / size
  local r = (y * CR) / size
  local s = -q - r
  local rq, rr, rs = round(q), round(r), round(s)
  local dq, dr, ds = math.abs(rq - q), math.abs(rr - r), math.abs(rs - s)
  if dq > dr and dq > ds then rq = -rr - rs elseif dr > ds then rr = -rq - rs else rs = -rq - rr end
  return rq, rr, rs
end
H.BattlePositionToCube = cube
H.BattlePositionToOddR = function(x, y, size)
  local q, r = cube(x, y, size)
  return H.ConvertCoordinateCubeToOddR(q, r)
end
-- SIM-10 step 7b. The native ConvertCoordinateCubeToOddR and CalcDistByCoordinateOddR take integers, return integers and
-- keep no cache; the Lua originals memoise (the first caller's number types stick, and the distance key collides).
-- READ IN CODE (REA ev_a3293f407dc0; hu_game_base.lua 46825-46855). `//` not `>>`: Lua's shift is logical, the native's
-- is arithmetic.
local function int(v)
  local i = math.tointeger(v)
  if i == nil then error('number has no integer representation', 3) end
  return i
end
H.ConvertCoordinateCubeToOddR = function(q, r)
  q, r = int(q), int(r)
  return q + r // 2, r
end
H.CalcDistByCoordinateOddR = function(c1, r1, c2, r2)
  c1, r1, c2, r2 = int(c1), int(r1), int(c2), int(r2)
  local dq, dr = (c1 - r1 // 2) - (c2 - r2 // 2), r1 - r2
  return (math.abs(dq) + math.abs(dr) + math.abs(-dq - dr)) // 2
end
"""
# SIM-10. `ed.edcCubeToHex` holds a load-time capture of the original ConvertCoordinateCubeToOddR in an upvalue
# (1,160,112 calls in 63 battles, 203 with float arguments, MEASURED; one capture per pack, MEASURED). Run after
# HEX_NATIVE, as `HEX_CAPTURE(orig)`; kept out of HEX_NATIVE because compare mode runs that on a scratch table.
HEX_CAPTURE = """
return function(orig)
  local f, new, i, n = ed.edcCubeToHex, ed.BattleHexgonUtil.ConvertCoordinateCubeToOddR, 1, 0
  if type(f) ~= 'function' then error('host: no ed.edcCubeToHex') end
  while true do
    local name, v = debug.getupvalue(f, i)
    if not name then break end
    if rawequal(v, orig) then debug.setupvalue(f, i, new); n = n + 1 end
    i = i + 1
  end
  if n ~= 1 then error('host: expected 1 load-time capture of ConvertCoordinateCubeToOddR in ed.edcCubeToHex, found ' .. n) end
end
"""
ULTS = (None, "taps", "auto", "backstage")

# SIM-8. The A* open list in the device's order. Lua original: `ed.AStarPath.Search` builds `Heap.valueheap{cmp = a.f <
# b.f}` and uses Push, Pop and length() (called without self). READ IN CODE (WORK/decompiled/hu_game_module1.lua
# 107060-107110 and 107216-107221). Native `BattleAStarPath::lua_search` keeps a vector of nodes, sorts it with
# `_sortCompare` (a.f != b.f ? a.f > b.f : a.h > b.h) once after the straight-line prefix is pushed and after an
# expansion only when a new node was pushed, and pops the back; a node already open that gets a better g is updated in
# place with no re-sort. READ IN CODE (llvm-objdump, WORK/rea/native_parity/disasm_b037e8.txt, sim8_astar.txt 0xb044a4).
# The sort is libc++ introsort: insertion sort up to 23 elements, which equals the unique stable order (sim8_astar.txt
# 0xb046d0). MEASURED: the largest open list at a sort is 17 in the captures and 21 in the records; 0 sorts at 24 or
# more.
# shortcut: at 24 or more open nodes libc++ leaves insertion sort and the order of equal nodes may differ; the stable
# order is used there and HOST_ASTAR_BIG counts those sorts (astar_big_sorts).
ASTAR_NATIVE = """
HOST_ASTAR_BIG = 0  -- sorts of 24 or more open nodes: libc++ leaves insertion sort there (not ported)
local function before(a, b) if a.f ~= b.f then return a.f > b.f end return a.h > b.h end
local function open_list()
  local list, n, dirty, h = {}, 0, false, {}
  function h.length() return n end
  function h.Push(_, node) n = n + 1; list[n] = node; dirty = true end
  function h.Pop(_)
    if n == 0 then return nil end
    if dirty then
      if n >= 24 then HOST_ASTAR_BIG = HOST_ASTAR_BIG + 1 end
      for i = 2, n do
        local v, j = list[i], i - 1
        while j >= 1 and before(v, list[j]) do list[j + 1] = list[j]; j = j - 1 end
        list[j + 1] = v
      end
      dirty = false
    end
    local node = list[n]; list[n] = nil; n = n - 1
    return node
  end
  return h
end
local A = ed.AStarPath
local search = A.Search
A.Search = function(...)
  local saved = Heap.valueheap
  Heap.valueheap = open_list
  local r = table.pack(pcall(search, ...))
  Heap.valueheap = saved
  if not r[1] then error(r[2], 0) end
  return table.unpack(r, 2, r.n)
end
"""

# SIM-8. On the device GetCachePath, SetCachePath and ClearCachePath of the map manager class are replaced by empty
# functions, inside `if _G.BattleMapData`. READ IN CODE (WORK/decompiled/hu_game_module1.lua 102207-102208 and
# 102627-102649). The native search has no cache. READ IN CODE (llvm-objdump, WORK/rea/native_parity/disasm_b037e8.txt).
PATH_CACHE_OFF = """
HOST_PATH_CACHE_OFF = true
local M = ed.BattleMapMgr.class
M.GetCachePath = function() end
M.SetCachePath = function() end
M.ClearCachePath = function() end
"""

# SIM-10. The device's map natives (igame::BattleMapData: removeBlock, add, trend, nearest edge), proved per call
# against the emulated Android libigame.so by tools.check_native. Three causes: native removeBlock lowers the cell count
# only when the group count is positive (the Lua lowers it always); native add, remove and trend ignore cells not marked
# used (the Lua keeps counts for any key); the native edge list is in cell-index order, row then column (the Lua uses
# `pairs` order). `IsMoveBlock` has the same validity rule on both sides. READ IN CODE (REA ev_00a6854b23cc,
# ev_af23e54e5515, ev_16f34c90838a, ev_19b70cf92b2c, ev_1bb87ae88515, ev_9623c1faa498, ev_cf94393573699f, ev_da31ca9eb92f;
# WORK/decompiled/hu_game_module1.lua 101112-101160).
# Called as MAP_NATIVE(class) after game_module1 loads. Shields: seven methods must exist; the init wrapper raises when the
# area tables are missing or empty.
MAP_NATIVE = """
return function(M)
  for _, name in ipairs{"InitBattleMapData", "DoAddBlock", "DoRemoveBlock", "AddBlockTrend", "GetNearestEdgePosition",
                        "IsMoveBlock", "ClearCachePath"} do
    if type(M[name]) ~= "function" then error("host: BattleMapMgr has no function " .. name, 0) end
  end
  local H = ed.BattleHexgonUtil
  local init, add = M.InitBattleMapData, M.DoAddBlock
  M.InitBattleMapData = function(self)
    init(self)
    if type(self._battleAreas) ~= "table" or type(self._battleAreaEdgeHexHash) ~= "table" then
      error("host: BattleMapMgr area tables missing after InitBattleMapData", 0)
    end
    local cells, edge, n, nc = {}, {}, 0, 0
    for col, t in pairs(self._battleAreas) do for row in pairs(t) do cells[col * 10000 + row] = true; nc = nc + 1 end end
    for col, t in pairs(self._battleAreaEdgeHexHash) do for row in pairs(t) do n = n + 1; edge[n] = {col, row} end end
    if nc == 0 then error("host: BattleMapMgr found no map cell", 0) end
    table.sort(edge, function(a, b) if a[2] ~= b[2] then return a[2] < b[2] end return a[1] < b[1] end)
    self._hostCells, self._hostEdge = cells, edge
  end
  local function cell(self, col, row)
    local c = self._hostCells
    return c ~= nil and c[col * 10000 + row] == true
  end
  M.DoAddBlock = function(self, col, row, group)
    if not cell(self, col, row) then return end
    return add(self, col, row, group)
  end
  M.DoRemoveBlock = function(self, col, row, group)
    if not cell(self, col, row) then return end
    local k = col * 10000 + row
    local g = self._blockDatas[k]
    local c = g and g[group]
    if c and c > 0 then
      c = c - 1
      if c <= 0 then c = nil end
      g[group] = c
      local nd = self._blockNumberDatas
      nd[k] = (nd[k] or 0) - 1
    end
  end
  M.AddBlockTrend = function(self, c1, r1, c2, r2, group)
    if not (c1 and r1 and c2 and r2 and group) then return end
    self:ClearCachePath()
    if c1 == c2 and r1 == r2 then return end
    local np, p = self._blockNumberChangePlan, self._blockChangePlan
    if cell(self, c2, r2) then
      local k = c2 * 10000 + r2
      np[k] = (np[k] or 0) + 1
      local t = p[k]; if not t then t = {}; p[k] = t end
      t[group] = (t[group] or 0) + 1
    end
    if cell(self, c1, r1) then
      local k = c1 * 10000 + r1
      np[k] = (np[k] or 0) - 1
      local t = p[k]; if not t then t = {}; p[k] = t end
      t[group] = (t[group] or 0) - 1
    end
  end
  M.GetNearestEdgePosition = function(self, col, row, ignore)
    local res = {-9, -11}
    local edge = self._hostEdge
    if not edge then return res end
    local best, low = math.maxinteger, ed.rand() < 0.5
    for i = 1, #edge do
      local c, r = edge[i][1], edge[i][2]
      if not self:IsMoveBlock(c, r, ignore, true) then
        local d = H.CalcDistByCoordinateOddR(col, row, c, r)
        if d < best or (low and d == best) then best = d; res[1] = c; res[2] = r end
      end
    end
    return res
  end
end
"""

# SIM-8. Vector3 natives, through the game's own wrappers. READ IN CODE (unluac of Tolua/UnityEngine/Vector3.luae,
# byte-identical in both packs): when `_G.Vector3Util.version > 0` it registers DistanceXYZ and SqrDistanceXYZ as the
# native rounded to 5 decimals (floor(x*10^5+0.5)/10^5), DotXYZ as the native, CrossY and CrossXYZ as the native with
# each component of magnitude < 1e-5 set to 0, SqrMagnitude(v) as the native of v.x, v.y, v.z, and AngleXYZ as the
# native angle. `InjectCppMathFunc(tb, name, newFunc, skipCompare)` (Tolua/misc/misc.luae) returns at once when newFunc
# is nil, otherwise stores {tb, name, orgFunc, newFunc} in `_INJECT_CPP_FUNC_MAP`. The native arithmetic is double with
# fmadd (llvm-objdump, WORK/rea/native_parity/sim8_vector3util.txt 0xb78894-0xb79290); HOST_FMA is exact.
# Shield: native SmoothPath::resamplePath calls Vector3Util::distanceXYZ directly, unrounded (sim8_smoothpath_resample.txt
# 0xa2cf50), and LookRotationXYZW and ToEulerXYZ are native on the device (Tolua/UnityEngine/Quaternion.luae), so
# VECTOR3_INJECT runs them, and (VECTOR3_REGIONS) every SmoothPathLua function, with the six originals restored.
# shortcut: no `angle` field, so the game leaves AngleXYZ unregistered (the Lua original). The only `.Angle` read in
# hu_game_module1 (259769) is enum.LaserReflectorType in ed.MapLaserReflector (a map puzzle, not battle); 0 calls in
# 34 recorded battles.
# The native lua_distanceXYZ, lua_sqrDistanceXYZ, lua_dotXYZ, lua_crossY and lua_cross read their six arguments
# relative to the top of the stack (luaL_checknumber(L, -6 ... -1)) and lua_sqrMagnitude its last three (-3 ... -1), so
# extra leading values are ignored and fewer arguments raise. READ IN CODE (llvm-objdump, WORK/rea/native_parity/
# sim8_vector3util.txt from 0xb78a94, lua_crossY 0xb78e88, lua_sqrMagnitude 0xb78d1c): the stand-ins read the last six
# (three) of their varargs the same way.
VECTOR3_NATIVE = """
local fma, sqrt = HOST_FMA, math.sqrt
local function last(k, ...)
  local n = select('#', ...)
  if n < k then error('bad argument #' .. (n + 1) .. ' (number expected, got no value)', 3) end
  if k == 3 then local x, y, z = select(n - 2, ...); return x * 1.0, y * 1.0, z * 1.0 end  -- luaL_checknumber: doubles
  local a, b, c, d, e, f = select(n - 5, ...)
  return a * 1.0, b * 1.0, c * 1.0, d * 1.0, e * 1.0, f * 1.0
end
Vector3Util = {version = 1,
  distanceXYZ = function(...) local x1, y1, z1, x2, y2, z2 = last(6, ...); local dx, dy, dz = x1 - x2, y1 - y2, z1 - z2; return sqrt(fma(dz, dz, fma(dx, dx, dy * dy))) end,
  sqrDistanceXYZ = function(...) local x1, y1, z1, x2, y2, z2 = last(6, ...); local dx, dy, dz = x1 - x2, y1 - y2, z1 - z2; return fma(dz, dz, fma(dx, dx, dy * dy)) end,
  dotXYZ = function(...) local x1, y1, z1, x2, y2, z2 = last(6, ...); return fma(z1, z2, fma(x1, x2, y1 * y2)) end,
  sqrMagnitude = function(...) local x, y, z = last(3, ...); return fma(z, z, fma(x, x, y * y)) end,
  crossY = function(...) local x1, y1, z1, x2, y2, z2 = last(6, ...); return fma(z1, x2, -(x1 * z2)) end,
  cross = function(...) local x1, y1, z1, x2, y2, z2 = last(6, ...); return fma(y1, z2, -(z1 * y2)), fma(z1, x2, -(x1 * z2)), fma(x1, y2, -(y1 * x2)) end,
}
"""
# SIM-10. The native SmoothPath (iOS 1.8.21 UnityFramework), float32 throughout, as a Lua global like
# VECTOR3_NATIVE; the game then builds its own ed.SmoothPathCpp wrapper on it (hu_game_module1.lua 106386-106528).
# Part 1: create, destroy, setWaypoints, setLoop, pathLength. READ IN CODE (REA, IPA UnityFramework):
#  - lua_create 0xa2c810 (steps = 10, ev_0c78fe9e3caf), lua_setWaypoints 0xa2c8e0 (appends; rawgeti 1..4, lua_tonumberx, stored
#    as float32; ev_b4a1775d358f), lua_setLoop 0xa2ca3c (lua_toboolean), lua_pathLength 0xa2ca80 (updateControlPoints 0xa2cdcc, then
#    the float32 total; the native raises below 2 waypoints).
#  - computeSmoothControlPoints 0xada3bc (ev_ba9b18910594; fused multiply-adds at the sites below): 2 knots give
#    c1 = lerp(P0, P1, t1) and c2 = lerp(c1, P1, t2) with t1 = 0x3eaaaa3b and t2 = 0x3f2aaa3b (float32 values just under 1/3 and 2/3; MEASURED in the emulated object's control points) (Vector4Util::lerpXYZW 0xaa2238 = fma(B - A, t, A), ev_f0c54eb2a34a7ede),
#    3 or more a tridiagonal solve per axis x, y, z, roll.
#  - resamplePath 0xa2cf50 (ev_1baf47815211), evaluatePosition 0xa2d290 (ev_897bcd404214), getBoundingIndices 0xa2d1cc
#    (ev_eac6d9d5263e), standardizePos 0xa2d16c (ev_15414998bed4), SplineHelpers::bezier3xyz 0xad9f88 (ev_c141716ad998; plain
#    fmul/fadd, no fusing).
# Looped paths are not ported: no trajectory row has `loop` (MEASURED, 744 rows with waypoints, 0 with loop), so a looped
# object raises on pathLength. Part 2 (SIM-10): the two evaluations by distance, see below.
# A float32 fused multiply-add is the correctly rounded float32 of the exact a*b+c: the double sum's error term decides
# the last bit (round to odd), then one rounding to float32.
SMOOTH_NATIVE = """
local pack, unpack = string.pack, string.unpack
local function f32(x) return (unpack("f", pack("f", x))) end
local function fma(a, b, c)
  local p = a * b
  local s = p + c
  if s ~= s or s == math.huge or s == -math.huge then return f32(s) end
  local bb = s - p
  local t = (p - (s - bb)) + (c - bb)
  if t ~= 0 then
    local bits = unpack("<i8", pack("<d", s))
    if bits & 1 == 0 then
      if (t > 0) == (s > 0) then bits = bits + 1 else bits = bits - 1 end
    end
    s = unpack("<d", pack("<i8", bits))
  end
  return f32(s)
end
HOST_FMA32 = fma
local T13, T23 = unpack("<f", pack("<I4", 0x3eaaaa3b)), unpack("<f", pack("<I4", 0x3f2aaa3b))
local STEP = f32(1.0 / 10)  -- steps = 10 (lua_create), the step is 1 / steps in float

local function lerp4(a, b, t)
  return {fma(f32(b[1] - a[1]), t, a[1]), fma(f32(b[2] - a[2]), t, a[2]),
          fma(f32(b[3] - a[3]), t, a[3]), fma(f32(b[4] - a[4]), t, a[4])}
end

-- computeSmoothControlPoints for the non-looped case; pts is 0-based, n >= 2; returns the two 0-based control lists
local function controls(pts, n)
  local c1, c2 = {}, {}
  for i = 0, n - 1 do c1[i], c2[i] = {0.0, 0.0, 0.0, 0.0}, {0.0, 0.0, 0.0, 0.0} end
  if n == 2 then
    c1[0] = lerp4(pts[0], pts[1], T13)
    c2[0] = lerp4(c1[0], pts[1], T23)
    return c1, c2
  end
  local k, m = n - 2, n - 1
  for ax = 1, 4 do
    local A, B, C, R = {}, {}, {}, {}
    A[0], B[0], C[0] = 0.0, 2.0, 1.0
    R[0] = fma(pts[1][ax], 2.0, pts[0][ax])
    for i = 1, k - 1 do
      A[i], B[i], C[i] = 1.0, 4.0, 1.0
      R[i] = fma(pts[i][ax], 4.0, f32(pts[i + 1][ax] + pts[i + 1][ax]))
    end
    A[k], B[k], C[k] = 2.0, 7.0, 0.0
    R[k] = fma(pts[k][ax], 8.0, pts[m][ax])
    for j = 0, n - 3 do
      local w = f32(-A[j + 1] / B[j])
      B[j + 1] = fma(w, C[j], B[j + 1])
      R[j + 1] = fma(w, R[j], R[j + 1])
    end
    c1[k][ax] = f32(R[k] / B[k])
    for i = n - 3, 0, -1 do
      c1[i][ax] = f32(fma(-C[i], c1[i + 1][ax], R[i]) / B[i])
    end
    for j = 1, m do c2[j - 1][ax] = fma(pts[j][ax], 2.0, -c1[j][ax]) end
    c2[k][ax] = f32(f32(pts[m][ax] + c1[k][ax]) * 0.5)
  end
  return c1, c2
end

local function bezier(t, A, B, C, D)
  if t < 0 then t = 0.0 elseif t > 1.0 then t = 1.0 end
  local u = f32(1.0 - t)
  local w0 = f32(u * f32(u * u))
  local w1 = f32(t * f32(u * f32(3.0 * u)))
  local w2 = f32(t * f32(t * f32(3.0 * u)))
  local w3 = f32(t * f32(t * t))
  local out = {}
  for i = 1, 3 do
    local s = f32(f32(w0 * A[i]) + f32(w1 * B[i]))
    s = f32(f32(w2 * C[i]) + s)
    out[i] = f32(f32(w3 * D[i]) + s)
  end
  return out[1], out[2], out[3]
end

-- evaluatePosition for a non-looped path of n >= 2 knots: (x, y, z) as the doubles the native returns
local function position(o, pos)
  local n = o.n
  if not (pos >= 0) then pos = 0.0 elseif not (pos <= n) then pos = f32(n) end  -- standardizePos
  local idx = math.tointeger(pos >= 0 and math.floor(pos) or math.ceil(pos))
  if idx >= n then pos = f32(n); idx = n - 1 end
  local i, j = idx, idx + 1
  if j == n then i, j = idx - 1, idx end
  local pts = o.pts
  return bezier(f32(pos - i), pts[i], o.c1[i], o.c2[i], pts[j])
end

local function update(o, name)
  if o.dead then error('host: SmoothPath.' .. name .. ' on a destroyed object') end
  if o.n <= 1 then error('SmoothPath: fewer than 2 waypoints') end
  if o.loop then error('host: looped SmoothPath is not ported') end
  if o.ready == o.n then return end
  o.c1, o.c2 = controls(o.pts, o.n)
  local count = f32(f32(o.n - 1) / STEP)
  count = count >= 0 and math.floor(count + 0.5) or -math.floor(-count + 0.5)
  count = math.tointeger(f32(count + 1.0))
  local total = 0.0
  local L = {[0] = 0.0}
  local px, py, pz = position(o, 0.0)
  local pos = 0.0
  for k = 1, count do
    pos = f32(STEP + pos)
    local x, y, z = position(o, pos)
    total = f32(total + f32(Vector3Util.distanceXYZ(px, py, pz, x, y, z)))
    L[k] = total
    px, py, pz = x, y, z
  end
  o.total, o.ready = total, o.n
  -- resamplePath, second half (0xa2cf50 from 0xa2d080): B[k], the parameter of the k-th equal-length step, by search in
  -- the cumulative lengths L (L[0] = 0, count + 1 entries). The search resumes from the previous index (x16), and the
  -- interpolation uses L[j - 1], L[j].
  local step = f32(total / f32(count - 1))
  local B, tgt, j = {[0] = 0.0}, 0.0, 1
  for k = 1, count do
    tgt = f32(step + tgt)
    while true do
      local cur = L[j]
      if cur < tgt and j < count - 1 then j = j + 1 else break end
    end
    local prev, cur = L[j - 1], L[j]
    local f = f32(f32(tgt - prev) / f32(cur - prev))
    f = f32(f32(f + f32(j)) + -1.0)
    B[k] = f32(STEP * f)
  end
  o.B, o.nB, o.step = B, count + 1, step
end

local function number(v)
  if type(v) == 'number' then return v end
  if type(v) == 'string' then return tonumber(v) or 0.0 end
  return 0.0
end
local function ported(name) return function() error('host: SmoothPath.' .. name .. ' is not ported') end end

-- SIM-10 step 7e. The two evaluations by distance (lua_evaluatePositionXYZByDistance 0xa2cac4, lua_evaluateOrientationForwardByDistance
-- 0xa2cb44), READ IN CODE (REA, IPA UnityFramework: ev_23c2021fb3be, ev_ab279af171d0, ev_8bd14b91805d toNativePathUnits 0xa2d384,
-- ev_f0a2c199b12d standardizePathDistance 0xa2d890, ev_64e30441a1cd evaluatePosition 0xa2d290, ev_ce932e055585 getBoundingIndices
-- 0xa2d1cc, ev_6298f76a0ff4 evaluateTangent 0xa2d470, ev_779ede437121 evaluateOrientationForward 0xa2d604; llvm-objdump of
-- standardizePos 0xa2d16c, bezier1 0xada048, bezierTangent3xyz 0xada0ac, the quaternion helpers 0xa2d558 (rotate a vector) and
-- 0xa2d808 (multiply), QuaternionUtil::lookRotationXYZ 0xb3f2d4 and normalizeXYZW 0xb3f214, Vector3Util::normalizeXYZ 0xb79018;
-- constants by REA read_bytes: ev_730f95873b1a (the index table 1, 2, 0), ev_ca2d2719294f (1e-5), ev_1c924cb5b487 (1e4)).
-- The distance is mapped to the spline parameter through the resampled table B (toNativePathUnits), which exists only once a
-- control-point update has run (step > 0); before that the parameter is float(n). Looped objects raise as in part 1.
local sqrt, sin, cos = math.sqrt, math.sin, math.cos
local DFMA = HOST_FMA  -- the double fused multiply-add (host.FMA): the native's d-register fmadd
local THR = f32(0.0001)
local DEG = f32(0.017453292)  -- 0x3c8efa35
local floor = math.floor
local function toint(x)  -- fcvtzs / fcvtms to int32, saturating, NaN is 0
  if x ~= x then return 0 end
  if x >= 2147483647 then return 2147483647 elseif x <= -2147483648 then return -2147483648 end
  return math.tointeger(floor(x))
end
local function trunc(x) if x >= 0 then return toint(x) else return -toint(-x) end end
local function bounds(o, pos)  -- standardizePos then getBoundingIndices, not looped: i, pos, j
  local n = o.n
  local nf = f32(n)
  if pos < 0 then pos = 0.0 elseif nf < pos then pos = nf end
  if n < 2 then return 0, pos, 0 end
  local idx = trunc(pos)
  local j = idx
  if idx >= n then pos = nf; idx = trunc(f32(pos - 1.0)); j = idx end
  if idx + 1 == n then idx = idx - 1 else j = idx + 1 end
  return idx, pos, j
end
local function standardize_distance(o, d, name)
  update(o, name)
  local total = o.total
  if total < THR then return 0.0 end
  if d < 0 then return 0.0 end
  if d > total then return total end
  return d
end
local function to_native(o, d, name)
  if o.step > 0 then
    d = standardize_distance(o, d, name)
    local s = f32(d / o.step)
    local w = toint(s)
    if w >= 0 and w < o.nB - 2 then
      local t = f32(s - w)
      if t < 0 then t = 0.0 elseif not (t <= 1.0 or t ~= t) then t = 1.0 end
      local B = o.B
      local a, b = B[w], B[w + 1]
      return fma(f32(b - a), t, f32(a + 0.0))
    end
  end
  return f32(o.n)
end
local function bezier1(t, A, B, C, D)
  if t < 0 then t = 0.0 elseif not (t <= 1.0 or t ~= t) then t = 1.0 end
  local u = f32(1.0 - t)
  local u3 = f32(u * 3.0)
  local r = f32(f32(t * f32(u * u3)) * B)
  r = fma(f32(u * f32(u * u)), A, r)
  r = fma(f32(t * f32(t * u3)), C, r)
  return fma(f32(t * f32(t * t)), D, r)
end
local function tangent_axis(t, t2, P, c1, c2, D)
  local s = fma(D, 3.0, fma(c2, -9.0, fma(P, -3.0, f32(c1 * 9.0))))
  local m = fma(c2, 6.0, fma(P, 6.0, f32(c1 * -12.0)))
  s = fma(s, t2, f32(m * t))
  return fma(c1, 3.0, fma(P, -3.0, s))
end
local function bezier_tangent(t, P, c1, c2, D)
  if t < 0 then t = 0.0 elseif not (t <= 1.0 or t ~= t) then t = 1.0 end
  local t2 = f32(t * t)
  return tangent_axis(t, t2, P[1], c1[1], c2[1], D[1]), tangent_axis(t, t2, P[2], c1[2], c2[2], D[2]),
         tangent_axis(t, t2, P[3], c1[3], c2[3], D[3])
end
-- 0xa2d558: the vector (vx, vy, vz) rotated by the float quaternion q = {x, y, z, w}
local function rotate(q, vx, vy, vz)
  local qx, qy, qz, qw = q[1], q[2], q[3], q[4]
  vx, vy, vz = f32(vx), f32(vy), f32(vz)
  local x2, y2, z2 = qx + qx, qy + qy, qz + qz
  local s5, a, b = f32(qx * x2), f32(qy * y2), f32(qz * z2)
  local s17, s3, s6 = f32(qx * y2), f32(qx * z2), f32(qy * z2)
  local s4, s19, s7 = f32(x2 * qw), f32(qw * y2), f32(qw * z2)
  local x = fma(f32(1.0 - f32(a + b)), vx, f32(f32(s17 - s7) * vy))
  x = fma(f32(s3 + s19), vz, x)
  local y = fma(f32(s17 + s7), vx, f32(f32(1.0 - f32(s5 + b)) * vy))
  y = fma(f32(s6 - s4), vz, y)
  local z = fma(f32(s3 - s19), vx, f32(f32(s6 + s4) * vy))
  z = fma(f32(1.0 - f32(s5 + a)), vz, z)
  return x, y, z
end
-- 0xa2d808: q * (bx, by, bz, bw)
local function qmul(q, bx, by, bz, bw)
  local x1, y1, z1, w1 = q[1], q[2], q[3], q[4]
  local x = fma(-z1, by, fma(y1, bz, fma(w1, bx, f32(bw * x1))))
  local y = fma(-x1, bz, fma(z1, bx, fma(w1, by, f32(bw * y1))))
  local z = fma(-y1, bx, fma(x1, by, fma(w1, bz, f32(bw * z1))))
  local w = fma(-z1, bz, fma(-y1, by, fma(w1, bw, -f32(x1 * bx))))
  return {x, y, z, w}
end
local function normalize3(x, y, z)  -- Vector3Util::normalizeXYZ 0xb79018, doubles
  local len = sqrt(DFMA(z, z, DFMA(x, x, y * y)))
  if len > 1e-5 then local inv = 1.0 / len; return inv * x, inv * y, inv * z end
  x, y, z = x * 1e4, y * 1e4, z * 1e4
  len = sqrt(DFMA(z, z, DFMA(x, x, y * y)))
  if len > 1e-5 then local inv = 1.0 / len; return x * inv, y * inv, z * inv end
  return 0.0, 0.0, 0.0
end
local function cross3(x1, y1, z1, x2, y2, z2)  -- Vector3Util::cross 0xb79168
  return DFMA(y1, z2, -(z1 * y2)), DFMA(z1, x2, -(x1 * z2)), DFMA(x1, y2, -(y1 * x2))
end
local NEXT = {[0] = 1, 2, 0}
-- QuaternionUtil::lookRotation 0xb3f2d0 (= lookRotationXYZ 0xb3f2d4) and normalizeXYZW 0xb3f214: a float quaternion
local function look_rotation(ax, ay, az, bx, by, bz)
  local fx, fy, fz = normalize3(ax, ay, az)
  local ux, uy, uz = normalize3(bx, by, bz)
  local rx, ry, rz = normalize3(cross3(ux, uy, uz, fx, fy, fz))
  local Ux, Uy, Uz = cross3(fx, fy, fz, rx, ry, rz)
  local Rx, Ry, Rz = cross3(Ux, Uy, Uz, fx, fy, fz)
  local trace = fz + (Uy + Rx)
  local x, y, z, w
  if trace > 0 then
    local s = trace + 1.0
    local t = 0.5 / sqrt(s)
    w = s * t
    x, y, z = (Uz - fy) * t, (fx - Rz) * t, (Ry - Ux) * t
  else
    local M = {[0] = {[0] = Rx, Ux, fx}, {[0] = Ry, Uy, fy}, {[0] = Rz, Uz, fz}}
    local i = (Uy > Rx) and 1 or 0
    if fz > M[i][i] then i = 2 end
    local j = NEXT[i]
    local k = NEXT[j]
    local d = M[i][i] - M[j][j] - M[k][k] + 1.0
    local t = 0.5 / sqrt(d)
    local q = {}
    q[i] = d * t
    q[j] = (M[j][i] + M[i][j]) * t
    q[k] = (M[k][i] + M[i][k]) * t
    x, y, z, w = q[0], q[1], q[2], t * (M[k][j] - M[j][k])
  end
  local n2 = DFMA(w, w, DFMA(z, z, DFMA(x, x, y * y)))
  if n2 > 0 then
    local inv = 1.0 / sqrt(n2)
    x, y, z, w = inv * x, inv * y, inv * z, inv * w
  end
  return {f32(x), f32(y), f32(z), f32(w)}
end
local function eval_pos(o, d)
  if o.loop then error('host: looped SmoothPath is not ported') end
  d = f32(number(d))
  local pos = to_native(o, d, 'evaluatePositionXYZByDistance')
  if o.n <= 0 then return 0.0, 0.0, 0.0 end
  update(o, 'evaluatePositionXYZByDistance')
  local i, p, j = bounds(o, pos)
  local pts = o.pts
  if i == j then return pts[i][1], pts[i][2], pts[i][3] end
  return bezier(f32(p - i), pts[i], o.c1[i], o.c2[i], pts[j])
end
local function eval_orient(o, d, ux, uy, uz)
  if o.loop then error('host: looped SmoothPath is not ported') end
  d = f32(number(d))
  ux, uy, uz = f32(number(ux)), f32(number(uy)), f32(number(uz))
  local pos = to_native(o, d, 'evaluateOrientationForwardByDistance')
  local n = o.n
  if n < 1 then return ux, uy, uz end
  local i, p, j = bounds(o, pos)
  local pts = o.pts
  local roll
  if i == j then roll = pts[i][4]
  else
    update(o, 'evaluateOrientationForwardByDistance')
    roll = bezier1(f32(p - i), pts[i][4], o.c1[i][4], o.c2[i][4], pts[j][4])
  end
  local q0 = look_rotation(ux, uy, uz, 0.0, 1.0, 0.0)
  local tx, ty, tz  -- evaluateTangent 0xa2d470
  if n < 2 then tx, ty, tz = rotate(q0, 0.0, 0.0, 1.0)
  else
    update(o, 'evaluateOrientationForwardByDistance')
    local i2, _, j2 = bounds(o, p)
    if n - 1 == i2 then i2 = i2 - 1 end  -- not looped
    tx, ty, tz = bezier_tangent(f32(p - i2), pts[i2], o.c1[i2], o.c2[i2], pts[j2])
  end
  local sq = f32(DFMA(tz, tz, DFMA(tx, tx, ty * ty)))
  if not (sq > THR) then return ux, uy, uz end
  local vx, vy, vz = rotate(q0, 0.0, 1.0, 0.0)
  local q1 = look_rotation(tx, ty, tz, vx, vy, vz)
  local half = f32(f32(roll * 0.5) * DEG)
  local q3 = qmul(q1, 0.0, 0.0, f32(sin(half)), f32(cos(half)))
  return rotate(q3, 0.0, 0.0, 1.0)
end
SmoothPath = {
  create = function() return {pts = {}, n = 0, loop = false, step = 0.0} end,
  destroy = function(o) o.dead, o.pts, o.c1, o.c2, o.ready, o.B = true, {}, nil, nil, nil, nil end,
  setWaypoints = function(o, list)
    for i = 1, #list do
      local e = list[i]
      o.pts[o.n] = {f32(number(rawget(e, 1))), f32(number(rawget(e, 2))), f32(number(rawget(e, 3))), f32(number(rawget(e, 4)))}
      o.n = o.n + 1
    end
  end,
  setLoop = function(o, v) o.loop = v ~= nil and v ~= false end,
  pathLength = function(o) update(o, 'pathLength'); return o.total end,
  evaluatePositionXYZByDistance = eval_pos,
  evaluateOrientationForwardByDistance = eval_orient,
  printWaypoints = ported('printWaypoints'),
}
"""
VECTOR3_INJECT = """
local V = Vector3
local NAMES = {'DistanceXYZ', 'SqrDistanceXYZ', 'DotXYZ', 'CrossY', 'CrossXYZ', 'SqrMagnitude'}
local org, new, seen = {}, {}, 0
for _, e in pairs(_INJECT_CPP_FUNC_MAP) do
  if e.tb == V then
    local at
    for i = 1, #NAMES do if NAMES[i] == e.name then at = i end end
    if not at then error('host: unknown injected Vector3 function ' .. tostring(e.name)) end
    org[at], new[at] = e.orgFunc, e.newFunc; seen = seen + 1
  end
end
if seen ~= #NAMES then error('host: expected 6 injected Vector3 functions, found ' .. seen) end
for i = 1, #NAMES do V[NAMES[i]] = new[i] end
local inside = false
function HOST_VEC3_REGION(tbl, name)
  local f = tbl[name]
  if type(f) ~= 'function' then error('host: no function ' .. tostring(name)) end
  tbl[name] = function(...)
    if inside then return f(...) end
    inside = true
    for i = 1, #NAMES do V[NAMES[i]] = org[i] end
    local r = table.pack(pcall(f, ...))
    for i = 1, #NAMES do V[NAMES[i]] = new[i] end
    inside = false
    if not r[1] then error(r[2], 0) end
    return table.unpack(r, 2, r.n)
  end
end
HOST_VEC3_REGION(Quaternion, 'LookRotationXYZW')
HOST_VEC3_REGION(Quaternion, 'ToEulerXYZ')
"""
VECTOR3_REGIONS = """
local list = {}
for n, f in pairs(ed.SmoothPathLua) do if type(f) == 'function' then list[#list + 1] = n end end
table.sort(list)
for _, n in ipairs(list) do HOST_VEC3_REGION(ed.SmoothPathLua, n) end
"""


def astar_big_sorts(lua):
    """How many open-list sorts had 24 or more nodes (where the stable order is a shortcut); 0 without ASTAR_NATIVE."""
    return lua.globals().HOST_ASTAR_BIG or 0


def default_ults(lua, group_id):
    """(ults, mode) for a BattleGroup as the game plays it (OPT-7): "backstage" when the group's mode category is
    one the game runs backstage (`enumx.BackStageBattleType`: Stage, GuildHuntRally; StageProxy.ReqBattleBackStage),
    else "auto", the client with its auto-ult button on (ASSUMED: the player keeps auto on)."""
    mode, cat = lua.eval("""function(gid)
      local m = ed.lookupBattleConfig('BattleGroup', 'Mode', gid)
      return m, m and ed.GetBattleModeCategory(m)
    end""")(group_id)
    if mode is None:
        raise ValueError(f"no BattleGroup {group_id} in the game's config")
    enums = _enums()
    names = {v: n.split("_", 1)[1] for n, v in enums[".enumx.BattleModeCategory"]}
    backstage = {n.split("_", 1)[1] for n, v in enums[".enumx.BackStageBattleType"] if v}
    return ("backstage" if names.get(cat) in backstage else "auto"), mode


# Errors the engine logs and then handles itself, so they say nothing about our input. Each with its evidence.
ENGINE_HANDLED = {
    "DesignID and overrideDesignID are both not nil":
        "BattleMapData:GetDesignID: a scene and its field both name a design; it logs and uses the scene's "
        "(READ IN CODE, game_module1 GetDesignID). A property of the config tables (BattleSceneID 100).",
    "castdisplay":
        "Skill:SetCastDisplay: no cast display for the phase; it logs, calls SetAction(nil) and "
        "InitCurrentPhaseTime gets no display duration (READ IN CODE, decompiled hot-update game_module1 "
        "122537-122606, _InitCastData 117533-117670, _GetCastDisplay 122400-122414). A property of the config "
        "row (an enemy unit's skill row with UseNewDisplay set and no CastDisplays). MEASURED: 40 stored "
        "battles, all 40 give a result with this rule.",
    "FreezeWatchdog: unit":
        "BattleEngine:Freeze gives an ult freeze a budget of 20 seconds of battle time (160 ticks); FreezeWatchDog "
        "takes the engine's tick_interval (0.125) off it each tick; at 0 it logs and calls Unfreeze(unit) (READ IN CODE, same file 84077-84113, 87731-87802, 87907-87928, "
        "call site 83329-83333). In every stored row the caster died in the tick it cast, before the skill's "
        "first attack event released the freeze. MEASURED: 8 stored battles, all 8 give a result.",
    "debugerr error":
        "Unit:OnActionFinished on a unit already Dead logs and does nothing else (READ IN CODE, same file "
        "139909-139960). MEASURED: 1 server record logs it 107 times; with this rule the host equals the "
        "server exactly (result, damage, seconds, rounds).",
    "Original puppet has trajectory but skin has not":
        "Skill:_InitTrajectoryData: the skin's character data has no trajectory for the skill; it logs and goes on, and "
        "the skill's projectile display stays nil (READ IN CODE, decompiled hot-update game_module1 117736-117919). Only "
        "for lich_ultb (HANDLED_ENDS): all six launches of lich.lua set UseNewDisplay to false in the row first, and "
        "CreateProjectiles then never reads the display (123675-123812), so nothing is lost. A skill that launches with the "
        "display would lose its projectile without a word, so any other skill still fails.",
}
# An entry that holds only for lines with exactly this end.
HANDLED_ENDS = {
    "Original puppet has trajectory but skin has not": "  SkillName = lich_ultb TrajectoryDisplayName = ultb",
}


def engine_handled(line):
    """True when the logged `line` is one the engine handles itself."""
    return any(k in line and line.endswith(HANDLED_ENDS.get(k, "")) for k in ENGINE_HANDLED)


def client_errors(lua):
    """Errors logged inside ed.clientCall since the runtime started (view code the game survives)."""
    logs = lua.globals().LOGS
    return [logs[i] for i in range(1, len(logs) + 1) if logs[i].startswith("C ")]


def client_draws(lua):
    """ed.rand draws made inside ed.clientCall since the runtime started: 0 means view code never moved the RNG."""
    return lua.globals().CLIENT_DRAWS


def module_errors(lua):
    errs = lua.globals().MODULE_ERRORS  # by index: load order (next() order is unspecified)
    return [(errs[i][1], errs[i][2]) for i in range(1, len(errs) + 1)]


def battle_stub_hits(lua):
    """Native stubs touched after load(), other than config file probes: empty for a battle that uses none."""
    return sorted(k for k in lua.keep.stubs.hits.keys()
                  if k.startswith("battle ") and "File" not in k and "isPackage" not in k)


_U64_TYPES = frozenset((4, 6))  # FieldDescriptor.TYPE_UINT64, TYPE_FIXED64 (protobuf is imported lazily here)


def _wrap_u64(v):
    return v - (1 << 64) if v >= 1 << 63 else v


def lua_shape(m):
    """One decoded message as lua-protobuf hands it to the game (option enum_as_value): enums as numbers, proto3
    scalars at their defaults, repeated fields as lists (empty when absent), sub-messages only when set. A uint64 or
    fixed64 of 2^63 or more arrives as value - 2^64: READ IN CODE (REA ev_b13f2e1726ab, Android 1.8.22 libigame.so)
    the integer push calls lua_pushinteger with the 64 bits while the int64 mode is 0, and the game's Lua never sets it."""
    out = {}
    for f in m.DESCRIPTOR.fields:
        v = getattr(m, f.name)
        sub = f.message_type is not None
        wide = f.type in _U64_TYPES
        if sub and f.message_type.GetOptions().map_entry:
            kf = f.message_type.fields_by_name["key"]
            vf = f.message_type.fields_by_name["value"]
            kw, vw = kf.type in _U64_TYPES, vf.type in _U64_TYPES
            out[f.name] = {(_wrap_u64(k) if kw else k): lua_shape(x) if vf.message_type else _wrap_u64(x) if vw else x
                           for k, x in v.items()}
        elif f.label == f.LABEL_REPEATED:  # protobuf 5.29 has no is_repeated
            out[f.name] = [lua_shape(x) for x in v] if sub else [_wrap_u64(x) for x in v] if wide else list(v)
        elif f.has_presence:
            if m.HasField(f.name):
                out[f.name] = lua_shape(v) if sub else _wrap_u64(v) if wide else v
        else:
            out[f.name] = _wrap_u64(v) if wide else v
    return out


def build(d, type_name="msg.BtMsg"):
    """A dict checked against the game's descriptor (a misspelt field or a wrong type raises), in lua_shape."""
    from google.protobuf import json_format, message_factory
    cls = message_factory.GetMessageClass(pool().FindMessageTypeByName(type_name))
    return lua_shape(json_format.ParseDict(d, cls()))


def stage(lua, group_id, heroes, seed, slots=None, uid=1, **player):
    """One player's heroes against a single-field PvE BattleGroup's own monster waves, looked up in the game's config
    by the engine. heroes: msg.Hero dicts; player: more BtPlayerSet fields (e.g. jobEquips). The round carries the
    field's monster waves, as the server sends them: the engine keys its monster lookups on them."""
    look = lua.eval("""function(gid)
      local L = ed.lookupBattleConfig
      local fields = L('BattleGroup', 'FieldIDs', gid)
      if fields == nil then return nil end
      local f = fields[1]
      return L('BattleGroup', 'Mode', gid), #fields, f, L('BattleField', 'BattleSceneID', f), L('BattleField', 'MonsterWaveIDs', f)
    end""")
    mode, n_fields, field, scene, waves = look(group_id)  # waves: a Lua array, read by index (next() order is unspecified)
    if mode is None:
        raise ValueError(f"no BattleGroup {group_id} in the game's config")
    if n_fields != 1:  # each field is a round fought by its own team
        raise ValueError(f"group {group_id} has {n_fields} fields: give one team per round with build()")
    slots = slots or range(1, len(heroes) + 1)
    team = {"teamID": 1, "slotUnits": [{"slotID": s, "unitKey": {"player": {"uid": uid, "hid": h["tid"]}}}
                                       for s, h in zip(slots, heroes)]}
    return build({
        "data": {"mode": mode, "seed": seed, "groupID": group_id,
                 "self": {"players": [{"uid": uid, "isLeader": True, "heroes": heroes, **player}]}},
        "input": {"rounds": [{"roundID": 1, "fieldTid": field, "sceneID": scene, "self": team,
                              "oppo": {"monster": {"teamID": 1, "monsterWaveIDs": [waves[i] for i in range(1, len(waves) + 1)]}}}]},
    })


def to_py(v):
    """A Lua value as Python: tables with keys 1..n become lists (an empty table becomes [])."""
    from lupa import lua54
    if lua54.lua_type(v) != "table":
        return v
    d = {k: to_py(x) for k, x in v.items()}
    return [d[i] for i in range(1, len(d) + 1)] if set(d) == set(range(1, len(d) + 1)) else d


def run(lua, msg, ults=None):
    """One BtMsg through the game's verifier path, `ed.BuildBattleSimulatorDataWithInputData` then
    `ed.RunBattleLogically`. Returns its BtOutput. The engine reports bad input (an unknown equip, a level with no
    UnitLevel row) only through ed.error and then fights on with wrong stats, so a logged error raises here, except
    errors from view code inside ed.clientCall (logged as C, see client_errors) and ENGINE_HANDLED conditions.
    A Lua error that escapes the engine (MEASURED: a field ID missing from the config fails in game_module1 with
    "attempt to index a nil value (field 'battleTableData')") is raised as RuntimeError too, so callers that skip a
    battle the host cannot run (check_hits, battle_ends, check_cooldowns, the optimizer) skip it.

    How the player's ultimates fire (OPT-7). In a mode whose `BattleModeCategory.TapUlt` is on (Wild, Stage, ...;
    BattleEngine:SetBattleMode, READ IN CODE, decompiled hot-update game_module1 77771-77812) the player's units ult
    only when tapped: a built battle with no `ops` plays them with no ultimates. `ults` says who taps:
    - None: as the message says (a recorded battle: its `isBackstage` and its `ops`);
    - "taps": `isBackstage` off, the message's `ops` only (none in a built battle: no player ults);
    - "backstage": `isBackstage` on, the game's offline battle: `tapUlt` off, ults fire by themselves. The game runs
      only Stage and GuildHuntRally battles backstage (`enumx.BackStageBattleType`);
    - "auto": the client's auto-ult button (AUTO_ULT): `isBackstage` off, no input operations, the engine taps each
      ult when it is ready, as the client does when the player turns auto on. Its taps are the `ops` the client
      would send.
    A backstage battle drops its `ops`, as the game's own verifier set-up does: `_InitBattleVerifierData` clears
    the round's operations when the battle is backstage (READ IN CODE, decompiled hot-update game_module1
    205290-205298), while
    `BuildBattleSimulatorDataWithInputData` passes them on and `SetOperationList` would play them (84730-84763)."""
    from lupa import lua54
    if ults not in ULTS:
        raise ValueError(f"ults must be one of {ULTS}, not {ults!r}")
    data, inp = dict(msg["data"]), dict(msg["input"])
    if ults is not None:
        data["isBackstage"] = ults == "backstage"
    if (data.get("isBackstage") or ults == "auto") and "rounds" in inp:
        inp["rounds"] = [{k: v for k, v in r.items() if k != "ops"} for r in inp["rounds"]]
    logs = lua.globals().LOGS
    before = len(logs)
    try:
        out, ext = lua.eval("""function(input, data, auto)
          local a, b, c, d, e, f, cfg = ed.BuildBattleSimulatorDataWithInputData(input, data)
          if auto then cfg.useInputOperations = false end
          HOST_AUTO_ULT = auto
          local ok, out, ext = pcall(ed.RunBattleLogically, a, b, c, d, e, f, cfg)
          HOST_AUTO_ULT = false
          if not ok then error(out, 0) end
          return out, ext
        end""")(lua.table_from(inp, recursive=True),
                lua.table_from(data, recursive=True), ults == "auto")
    except lua54.LuaError as e:
        raise RuntimeError(f"Lua: {str(e).splitlines()[0]}") from e
    errors = [logs[i] for i in range(before + 1, len(logs) + 1)
              if logs[i][0] in "EA" and not engine_handled(logs[i])]
    if errors or (ext is not None and ext["errorInfo"]):
        raise RuntimeError("; ".join(errors) or ext["errorInfo"])
    return to_py(out)
