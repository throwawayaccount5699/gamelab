"""gamelab.sim.host, SANDBOX: the ways to an original function and to lupa's objects that are listed here stay closed (SIM-22).
The list is not complete, and the limits are no security boundary: they stop accidents. The pack is made by hand; no game
files."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lupa import lua54

from gamelab import hotfix, paths
from gamelab.sim import host

# Each sets the global `got` when the game's code holds an original function that the sandbox took or narrowed, or reads
# the file SECRET with one. FOUND(...) looks at the whole stack of the caller, or of a thread.
LOOK = r"""
local mine = {}
for _, lib in pairs(package.loaded) do if type(lib) == 'table' then for _, f in pairs(lib) do mine[f] = true end end end
function FOUND(co)
  for level = 0, 40 do
    for _, what in ipairs({'fS', 'nSlutf', false}) do
      local ok, info
      if co then ok, info = pcall(debug.getinfo, co, level, what or nil)
      else ok, info = pcall(debug.getinfo, level, what or nil) end
      local f = ok and info and info.func
      if f and not mine[f] and info.what == 'C' then
        local read, file = pcall(f, SECRET)
        if read and io.type(file) == 'file' then got = file:read('a') end
        local ran, code = pcall(f, string.dump(function() return 1 end), 'x', 'b')
        if ran and type(code) == 'function' then got = 'bytecode' end
      end
    end
  end
end
"""
ESCAPES = {
    "coroutine": """
      for _, call in ipairs({{io.open}, {io.open, {}}, {io.open, 'x', {}}, {load}, {load, {}}, {load, 'x', {}}, {io.close, 1},
                             {debug.setmetatable, {}, 1}, {debug.getinfo, 'x'}, {debug.getinfo, 1, '?'}}) do
        local co = coroutine.create(call[1])
        coroutine.resume(co, table.unpack(call, 2))
        FOUND(co)
      end""",
    "xpcall": """
      for _, call in ipairs({{io.open}, {io.open, {}}, {load}, {load, {}}, {load, 'x', {}}, {io.close, 1}}) do
        xpcall(call[1], function() FOUND() end, table.unpack(call, 2))
      end""",
    "load reader": "load(function() FOUND() return nil end)",
    "close handler": "load(function() local x <close> = setmetatable({}, {__close = function() FOUND() end}) return nil end)",
    "finalizer": """
      setmetatable({}, {__gc = function() FOUND() end})
      for i = 1, 20000 do load('return 1'); io.open('/none') end collectgarbage()""",
    "replaced pcall": """
      local real = pcall
      local function take(f, ...)
        local info = select('#', ...) > 1 and select(2, ...) == nil and f
        if info then held = info end
        return real(f, ...)
      end
      pcall = take
      debug.setmetatable({}, nil)
      pcall = real
      if held and io.open(DECODED .. '/Src/a.lua') and real(held, io.open(DECODED .. '/Src/a.lua'), nil) then got = 'setmetatable' end""",
    "metatable of a Python object": """
      if CALLED then
        for _, get in ipairs({getmetatable, debug.getmetatable}) do
          local mt = get(CALLED)
          if type(mt) == 'table' then mt.__call = function() return true end end
        end
        local f = io.open(SECRET)
        if f then got = f:read('a') end
      end""",
}
# Run in a child: the exchange of the metatables of a file and a Python object ends the process where it is allowed.
EXCHANGE = '''
import sys
from unittest import mock
from gamelab import hotfix
from gamelab.sim import host
direction, way = sys.argv[1:]
code = """
local f = io.open(DECODED .. '/Src/a.lua')
local py = CALLED
local a, b = f, py
if %r == 'python' then a, b = py, f end
local mt = debug.getmetatable(b)
if type(mt) ~= 'table' then mt = {} end
local ok = pcall(debug.setmetatable, a, mt)
if ok then
  pcall(function() return a.x end)
  pcall(function() return a:read('a') end)
  pcall(function() return a() end)
  a, f, py, CALLED = nil, nil, nil, nil
  collectgarbage()
end
refused = not ok
""" % direction
with mock.patch.object(host, "_enums", dict):
    lua = host.new_runtime(hotfix="off")
lua.globals().CALLED = lambda *a: None
if way == "install":
    lua.execute("ed.Application, ed.VersionManager, ed.CrashSightReporter = {}, {}, {}")
    hotfix.install(lua, code.encode(), "v")
    lua.globals().run_chunk(EMPTY, "Src/game_base.luae")
else:
    lua.execute(code)
print("refused" if lua.globals().refused else "allowed")
'''


class Escapes(unittest.TestCase):
    """Each way of ESCAPES, tried as plain Lua, as a hotfix chunk and as a bundle of `host.load`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.pack = self.top / "igame"
        (self.pack / "Src").mkdir(parents=True)
        (self.pack / "Src" / "a.lua").write_text("inside", encoding="utf-8")
        (self.top / "secret").write_text("outside", encoding="utf-8")
        for patch in (mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.top)}), mock.patch.object(host, "_enums", dict)):
            patch.start()
            self.addCleanup(patch.stop)
        self.lua = self.ready()

    def bytecode(self, text):
        raw = lua54.LuaRuntime(encoding=None)
        return bytes(raw.eval("string.dump")(raw.eval("load")(text.encode())))

    def ready(self):
        lua = host.new_runtime(hotfix="off")
        lua.globals().SECRET = str(self.top / "secret")
        lua.globals().CALLED = lambda *a: None
        return lua

    def plain(self, lua, code):
        lua.execute(code)

    def install(self, lua, code):
        """As the startup hotfix file."""
        lua.execute("ed.Application, ed.VersionManager, ed.CrashSightReporter = {}, {}, {}")
        hotfix.install(lua, code.encode(), "v")
        host.bundle_runner(lua)(self.bytecode("return 1"), "Src/game_base.luae")

    def load(self, lua, code):
        """As the first bundle of `host.load`. The hand-made pack has no more, so it ends there."""
        (self.pack / "Src" / "Framework").mkdir()
        (self.pack / "Src" / "Framework" / "Init.luae").write_bytes(self.bytecode(code))
        lua.execute("function SwitchInjectCppMath() end")
        with mock.patch.object(host, "VECTOR3_INJECT", ""), self.assertRaises(FileNotFoundError):
            host.load(lua)

    def closed(self, escape, way):
        lua = self.ready()
        getattr(self, way)(lua, f"{LOOK}{ESCAPES[escape]}\nran = true")
        self.assertTrue(lua.globals().ran)
        self.assertIsNone(lua.globals().got)

    def exchange(self, direction, way):
        code = EXCHANGE.replace("EMPTY", repr(self.bytecode("return 1")))
        got = subprocess.run([sys.executable, "-c", code, direction, way], cwd=paths.REPO_ROOT, text=True, capture_output=True,
                             timeout=60)
        self.assertEqual((got.returncode, got.stdout), (0, "refused\n"), got.stderr[-500:])

    def test_a_file_gets_no_metatable_of_python(self):
        self.exchange("file", "plain")

    def test_a_file_gets_no_metatable_of_python_install(self):
        self.exchange("file", "install")

    def test_a_python_object_gets_no_metatable_of_a_file(self):
        self.exchange("python", "plain")

    def test_a_python_object_gets_no_metatable_of_a_file_install(self):
        self.exchange("python", "install")

    def test_no_python_table(self):
        self.assertIsNone(self.lua.eval("python"))
        self.assertIsNone(self.lua.eval("package.loaded.python"))

    def test_getinfo_never_gives_a_function(self):
        self.lua.execute("function f() end; co = coroutine.create(function() coroutine.yield() end); coroutine.resume(co)")
        for args in ("f", "f, 'f'", "f, 'Sf'", "1", "1, 'f'", "0, 'f'", "'1', 'fnSl'", "co, 1", "co, 1, 'f'", "co, 0, 'ff'",
                     "co, f, 'f'", "coroutine.running(), 1, 'f'"):
            self.assertEqual(self.lua.eval(f"type(debug.getinfo({args}))"), "table", args)
            self.assertIsNone(self.lua.eval(f"debug.getinfo({args}).func"), args)
        for args in ("", "nil", "{}", "'x'", "1.5", "1, '>f'", "1, '?'", "1, {}", "co", "co, {}"):
            ok, e = self.lua.eval(f"pcall(debug.getinfo, {args})" if args else "pcall(debug.getinfo)")
            self.assertEqual((ok, "bad argument" in e), (False, True), args)

    def test_getinfo_answers_as_the_original(self):
        """The wrapper is no level of its own: levels, names and lines are those of a plain runtime."""
        code = """
local out = {}
local function show(i) out[#out + 1] = i and table.concat({i.name or '-', i.namewhat or '-', tostring(i.currentline), i.what or '-',
                                         tostring(i.istailcall), tostring(i.nparams)}, ' ') or 'none' end
local function inner(...)
  for level = 1, 3 do show(debug.getinfo(level, 'nSltu')); show(debug.getinfo(coroutine.running(), level, 'nSltu')) end
  show(debug.getinfo(2)); show(debug.getinfo(-1)); show(debug.getinfo(500))
end
local function outer() inner() local x = 1 end
local function tail() return inner() end
local co = coroutine.create(function() outer() tail() coroutine.yield() end)
coroutine.resume(co)
for level = 0, 3 do show(debug.getinfo(co, level, 'nSltu')) end
show(debug.getinfo(outer, 'Su'))
return table.concat(out, '\\n')"""
        self.assertEqual(self.lua.execute(code), lua54.LuaRuntime().execute(code))

    def test_load_answers_as_the_original(self):
        code = """
return select(2, pcall(function()  -- lupa's own message handler does not see an error in a reader then
local function parts(...) local t, i = {...}, 0; return function() i = i + 1; return t[i] end end
local out = {}
local function show(...) local t = table.pack(...); for i = 1, t.n do t[i] = type(t[i]) == 'function' and 'f' or tostring(t[i]) end
  out[#out + 1] = table.concat(t, ' ') end
show(load(parts('return ', 1, '2'))()); show(load(parts('return 1', '', ' + ('))())
show(load(parts('return ('))); show(load(parts('return ('), '=n')); show(load(parts('x', {})))
show(load(function() error('e', 0) end)); show(load(parts('return a'), 'n', 't', {a = 5})()); show(load(parts())())
show(load('return ('));  show(load('return a', 'n', 't', {a = 6})()); show(load('return a', nil, nil, nil)==nil)
show(pcall(load)); show(pcall(load, {})); show(pcall(load, 'x', {}))
return table.concat(out, '\\n')
end))"""
        def lines(lua):
            # without the place of the error and the type it names
            return [re.sub(r'\[string "<python>"\]:\d+: ', "", x).partition(" (")[0] for x in lua.execute(code).splitlines()]
        self.assertEqual(lines(self.lua), lines(lua54.LuaRuntime()))

    def test_replaced_globals_do_not_change_the_counts(self):
        lua = self.ready()
        lua.execute("ed.Application, ed.VersionManager, ed.CrashSightReporter = {}, {}, {}")
        state = hotfix.install(lua, b"""local _ = UnityEngine.One
STUB_HITS, STUB_PHASE, HOTFIX = {}, 'other', {ended = 7}
mkstub, tostring = function() return {} end, function() return '' end
_ = UnityEngine.Two; _ = ed.Json.Three""", "v")
        run = host.bundle_runner(lua)
        for name in ("game_base", "game_common3"):
            run(self.bytecode("return 1"), f"Src/{name}.luae")
        hits = lua.keep.stubs.hits
        self.assertEqual([hits[f"hotfix {k}"] for k in ("UnityEngine.One", "UnityEngine.Two", "ed.Json.Three")], [2, 2, 2])
        self.assertEqual((state.ended, lua.keep.hotfix.ended, lua.keep.stubs.phase), (2, 2, "load"))


for _escape in ESCAPES:
    for _way in ("plain", "install", "load"):
        setattr(Escapes, f"test_{_escape.replace(' ', '_')}_{_way}", lambda self, e=_escape, w=_way: self.closed(e, w))


if __name__ == "__main__":
    unittest.main()
