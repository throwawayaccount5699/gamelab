import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2
from lupa import lua54

from gamelab.sim import host
from gamelab.sim.rng import EdRand


class Shapes(unittest.TestCase):
    """Synthetic: how messages reach the game's Lua (no game files needed)."""

    def test_lua_shape_like_lua_protobuf(self):
        m = descriptor_pb2.FileDescriptorProto(name="a.proto")
        m.message_type.add(name="M")
        d = host.lua_shape(m)
        self.assertEqual(d["name"], "a.proto")
        self.assertEqual(d["dependency"], [])  # absent repeated field: an empty list, never missing
        self.assertEqual(d["message_type"][0]["name"], "M")
        self.assertNotIn("options", d)  # unset sub-message: absent

    def test_to_py_lists_and_dicts(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        self.assertEqual(host.to_py(lua.eval("{1, 2, {a = 3}}")), [1, 2, {"a": 3}])
        self.assertEqual(host.to_py(lua.eval("{}")), [])


def u64_classes():
    """A hand-built proto3 file: every scalar site of a 64-bit field, a nested message, and the types that stay as they are."""
    from google.protobuf import descriptor_pool, message_factory
    F = descriptor_pb2.FieldDescriptorProto
    fd = descriptor_pb2.FileDescriptorProto(name="u64.proto", package="t", syntax="proto3")
    n = fd.message_type.add(name="N")
    n.field.add(name="u", number=1, type=F.TYPE_UINT64, label=F.LABEL_OPTIONAL)
    m = fd.message_type.add(name="M")
    for i, (name, t) in enumerate([("u", F.TYPE_UINT64), ("fx", F.TYPE_FIXED64), ("i64", F.TYPE_INT64),
                                   ("u32", F.TYPE_UINT32), ("flag", F.TYPE_BOOL)], 1):
        m.field.add(name=name, number=i, type=t, label=F.LABEL_OPTIONAL)
    m.field.add(name="pu", number=6, type=F.TYPE_UINT64, label=F.LABEL_OPTIONAL, oneof_index=0, proto3_optional=True)
    m.oneof_decl.add(name="_pu")
    m.field.add(name="ru", number=7, type=F.TYPE_UINT64, label=F.LABEL_REPEATED)
    m.field.add(name="rfx", number=8, type=F.TYPE_FIXED64, label=F.LABEL_REPEATED)
    e = m.nested_type.add(name="KvEntry")
    e.options.map_entry = True
    e.field.add(name="key", number=1, type=F.TYPE_UINT64, label=F.LABEL_OPTIONAL)
    e.field.add(name="value", number=2, type=F.TYPE_UINT64, label=F.LABEL_OPTIONAL)
    m.field.add(name="kv", number=9, type=F.TYPE_MESSAGE, label=F.LABEL_REPEATED, type_name=".t.M.KvEntry")
    m.field.add(name="n", number=10, type=F.TYPE_MESSAGE, label=F.LABEL_OPTIONAL, type_name=".t.N")
    m.field.add(name="rn", number=11, type=F.TYPE_MESSAGE, label=F.LABEL_REPEATED, type_name=".t.N")
    pool = descriptor_pool.DescriptorPool()
    pool.Add(fd)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("t.M"))


class UnsignedSixtyFour(unittest.TestCase):
    """OPT-57: lua-protobuf pushes a uint64/fixed64 as a Lua integer (the 64 bits), so 2^63 and up arrive negative."""
    CASES = [(0, 0), (1, 1), (2**63 - 1, 2**63 - 1), (2**63, -2**63), (2**64 - 1, -1)]

    def test_every_scalar_site(self):
        M = u64_classes()
        for v, want in self.CASES:
            m = M(u=v, fx=v, pu=v, ru=[v, 7], rfx=[v], n={"u": v}, rn=[{"u": v}])
            m.kv[v] = v
            d = host.lua_shape(m)
            self.assertEqual((d["u"], d["fx"], d["pu"]), (want, want, want), v)
            self.assertEqual((d["ru"], d["rfx"]), ([want, 7], [want]), v)
            self.assertEqual(d["kv"], {want: want}, v)
            self.assertEqual((d["n"], d["rn"]), ({"u": want}, [{"u": want}]), v)

    def test_unset_presence_field_stays_absent_and_defaults_stay_zero(self):
        d = host.lua_shape(u64_classes()())
        self.assertNotIn("pu", d)
        self.assertEqual((d["u"], d["fx"], d["ru"], d["kv"]), (0, 0, [], {}))

    def test_other_types_are_unchanged(self):
        d = host.lua_shape(u64_classes()(i64=-1, u32=2**32 - 1, flag=True))
        self.assertEqual((d["i64"], d["u32"], d["flag"]), (-1, 2**32 - 1, True))
        self.assertIs(d["flag"], True)

    def test_lupa_takes_the_result_as_a_lua_integer(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        m = u64_classes()(u=2**64 - 1, ru=[2**63])
        m.kv[2**63] = 2**64 - 1
        t = lua.table_from(host.lua_shape(m), recursive=True)
        self.assertEqual(lua.eval("function(t) return math.type(t.u), t.u end")(t), ("integer", -1))
        self.assertEqual(lua.eval("function(t) return t.ru[1], t.kv[math.mininteger] end")(t), (-2**63, -1))


class Sandbox(unittest.TestCase):
    """Synthetic (SIM-22): what Lua in a runtime of new_runtime reaches, on a hand-made pack without game files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.pack = self.top / "real" / "igame"
        (self.pack / "Src").mkdir(parents=True)
        (self.pack / "Src" / "a.lua").write_text("inside", encoding="utf-8")
        (self.top / "secret").write_text("outside", encoding="utf-8")
        (self.pack / "out").symlink_to(self.top / "secret")
        (self.top / "work").mkdir()
        (self.top / "work" / "igame").symlink_to(self.pack)  # as the work folder of the hot update has it
        for patch in (mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.top / "work")}),
                      mock.patch.object(host, "_enums", dict)):
            patch.start()
            self.addCleanup(patch.stop)
        self.lua = host.new_runtime()

    def test_no_shell_no_environment_no_library(self):
        for name in ("os.execute", "os.remove", "os.rename", "os.exit", "os.tmpname", "os.getenv", "os.setlocale", "io.popen",
                     "io.tmpfile", "io.lines", "io.input", "io.output", "io.write", "io.read", "io.stdout", "io.stderr",
                     "io.stdin", "package.loadlib", "package.searchpath", "loadfile", "dofile", "debug.getupvalue",
                     "debug.setupvalue", "debug.upvaluejoin", "debug.getregistry", "debug.getlocal", "debug.sethook",
                     "debug.getuservalue", "package.loaded.os.execute", "package.loaded.io.popen",
                     "package.loaded.debug.getupvalue", "keep"):
            self.assertIsNone(self.lua.eval(name), name)
        self.assertEqual(self.lua.eval("#package.searchers"), 2)  # the preload table and the pack's

    def test_what_the_engine_uses_is_there(self):
        self.assertTrue(self.lua.eval("os.time() > 0 and os.clock() >= 0 and #os.date() > 0 and os.difftime(2, 1) == 1"))
        self.assertIn("stack traceback", self.lua.eval("debug.traceback('x')"))
        self.assertTrue(self.lua.eval("debug.getinfo(1, 'S') ~= nil"))
        self.assertEqual(self.lua.eval("load('return ...')(7)"), 7)
        self.assertEqual(self.lua.eval("load('return x', 'n', 't', {x = 8})()"), 8)
        self.assertEqual(self.lua.eval("io.type(io.open(DECODED .. '/Src/a.lua'))"), "file")

    def test_a_file_of_the_pack_is_read_and_not_written(self):
        got = self.lua.execute("local f = io.open(DECODED .. '/Src/a.lua', 'rb'); local s = f:read('a'); io.close(f); return s")
        self.assertEqual(got, "inside")
        for mode in ("w", "a", "r+", "w+b", "a+", "rb+"):
            self.assertEqual(self.lua.execute(f"local f, e, n = io.open(DECODED .. '/Src/a.lua', '{mode}'); return f == nil and n"), 2)
            self.assertIsNone(self.lua.eval(f"(io.open(DECODED .. '/Src/new', '{mode}'))"), mode)
        self.assertEqual((self.pack / "Src" / "a.lua").read_text(encoding="utf-8"), "inside")
        self.assertFalse((self.pack / "Src" / "new").exists())

    def test_no_file_outside_the_pack_is_opened(self):
        opened = self.lua.eval("function(p) return (io.open(p)) end")
        with contextlib.chdir(self.pack):
            self.assertIsNotNone(opened("Src/a.lua"))
            self.assertIsNone(opened("../../secret"))
        for path in (str(self.top / "secret"), "/etc/hosts", os.path.relpath(self.top / "secret"), str(self.pack / "out"),
                     str(self.pack / ".." / ".." / "secret"), str(self.pack / "Src" / ".." / "Src" / "a.lua"),
                     str(self.pack) + "x", str(self.pack / "Src" / "a.lua") + "\0", "5"):
            self.assertIsNone(opened(path), path)
        self.assertIsNone(self.lua.eval("(io.open(5))"))
        self.assertIsNone(self.lua.eval("(io.open('\\255'))"))
        self.lua.execute("DECODED = '/etc'; string.find = function() return 1 end; string.gsub = function(s) return s end")
        self.assertIsNone(opened("/etc/hosts"))

    def test_the_game_loads_no_bytecode(self):
        self.lua.execute("code = string.dump(function() return 1 end)")
        for call in ("(load(code))", "(load(code, 'n', 'b'))", "(load(function() local c = code; code = nil; return c end))"):
            self.assertIsNone(self.lua.eval(call), call)
        run = host.bundle_runner(self.lua)
        self.assertIsNone(self.lua.eval("run_chunk"))
        raw = lua54.LuaRuntime(encoding=None)
        self.assertEqual(run(bytes(raw.eval("string.dump")(raw.eval("load")(b"return 7"))), "n"), 7)

    def test_require_runs_bytecode_of_the_pack_only(self):
        raw = lua54.LuaRuntime(encoding=None)
        code = bytes(raw.eval("string.dump")(raw.eval("load")(b"return 7")))
        (self.pack / "Src" / "m.luae").write_bytes(code)
        (self.top / "n.luae").write_bytes(code)
        self.assertEqual(self.lua.eval("(require('Src.m'))"), 7)
        for name in ("Src.none", "/n", str(self.top / "n")):
            self.assertFalse(self.lua.globals().pcall(self.lua.globals().require, name)[0], name)
        # a replaced io.open does not smuggle bytecode in
        self.lua.execute("local f = {close = function() end, read = function() return string.dump(function() end) end}; "
                         "io.open = function() return f end")
        self.assertFalse(self.lua.globals().pcall(self.lua.globals().require, "Src.forged")[0])

    def test_underscore_attributes_are_refused(self):
        self.lua.globals().call = lambda: None
        self.assertFalse(self.lua.eval("(pcall(function() return call.__globals__ end))"))
        self.assertFalse(self.lua.eval("(pcall(function() return call.__class__ end))"))

    def test_our_own_code_has_the_whole_debug_library(self):
        got = host.trusted(self.lua, "local x = 5; local function f() return x end; return function() "
                                     "return (select(2, debug.getupvalue(f, 1))) end")
        self.assertEqual(got(), 5)
        self.assertIsNone(self.lua.eval("debug.getupvalue"))
        self.assertEqual(host.trusted(lua54.LuaRuntime(), "return type(debug.getupvalue)"), "function")  # a bare runtime


class EngineHandled(unittest.TestCase):
    """Synthetic (SIM-9): which logged lines run() lets through. A stand-in `ed` appends the lines in LINES."""

    def out(self, lines, error_info=None):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute("LOGS, LINES, INFO = {}, {}, nil; ed = {}")
        for ln in lines:
            lua.globals().LINES[len(lua.globals().LINES) + 1] = ln
        if error_info:
            lua.globals().INFO = error_info
        lua.execute("""
          function ed.BuildBattleSimulatorDataWithInputData() return {}, nil, nil, nil, nil, nil, {} end
          function ed.RunBattleLogically()
            for _, l in ipairs(LINES) do LOGS[#LOGS + 1] = l end
            return {result = 1}, INFO and {errorInfo = INFO} or {errorInfo = false}
          end""")
        return host.run(lua, {"data": {}, "input": {}})

    def test_each_key_alone(self):
        for key in ("castdisplay", "FreezeWatchdog: unit", "debugerr error"):
            self.assertEqual(self.out([f"E {key} 7"]), {"result": 1})

    def test_all_three_one_twice(self):
        lines = ["E castdisplay", "E FreezeWatchdog: unit 3", "E debugerr error", "E debugerr error"]
        self.assertEqual(self.out(lines), {"result": 1})

    def test_handled_plus_other_raises_with_other_only(self):
        with self.assertRaises(RuntimeError) as c:
            self.out(["E castdisplay", "E some other failure"])
        self.assertIn("some other failure", str(c.exception))
        self.assertNotIn("castdisplay", str(c.exception))

    def test_unhandled_a_line_raises(self):
        with self.assertRaises(RuntimeError):
            self.out(["A assert failed"])

    def test_handled_line_with_error_info_raises(self):
        with self.assertRaises(RuntimeError) as c:
            self.out(["E castdisplay"], error_info="bad info")
        self.assertIn("bad info", str(c.exception))

    def skin(self, skill, display="ultb", text="Original puppet has trajectory but skin has not"):
        return f"E [battleBug]  {text}. PuppetName = p  SkillName = {skill} TrajectoryDisplayName = {display}"

    def test_a_skin_without_trajectory_is_handled_for_lichs_second_ultimate(self):
        self.assertEqual(self.out([self.skin("lich_ultb"), self.skin("lich_ultb")]), {"result": 1})

    def test_a_skin_without_trajectory_fails_for_every_other_skill(self):
        for line in (self.skin("faye_atk", "atk"), self.skin("kid_atk", "atk"), self.skin("kid_ultb"),
                     self.skin("old_lich_ultb"), self.skin("lich_ultb", "ultb2"), self.skin("lich_ultb") + " more",
                     self.skin("lich_ultb", text="SkillDatas is nil"),
                     self.skin("lich_ultb", text="Skin has different trajectory number with original puppet")):
            with self.assertRaisesRegex(RuntimeError, "SkillName", msg=line):
                self.out([line, self.skin("lich_ultb")])

    def test_c_line_with_key_has_no_effect(self):
        self.assertEqual(self.out(["C castdisplay", "C anything else"]), {"result": 1})

    def test_keys_occur_once_in_the_pack(self):
        if not host.available():
            self.skipTest("decoded pack not in the work folder")
        blobs = [p.read_bytes() for p in sorted((host.igame_dir() / "Src").rglob("*.luae"))]
        for key in host.ENGINE_HANDLED:
            n = sum(b.count(key.encode()) for b in blobs)
            self.assertEqual(n, 1, f"{key!r} occurs {n} times")


class Ults(unittest.TestCase):
    """Synthetic: what run() hands the engine for each `ults` (OPT-7). A stand-in `ed` records what it gets."""

    def setUp(self):
        from lupa import lua54
        self.lua = lua54.LuaRuntime()
        self.lua.execute("""
          LOGS, HOST_AUTO_ULT = {}, false
          ed = {}
          -- shortcut: models useInputOperations as `not isBackstage` only; the game's function also needs
          -- ed.IsUseInputOperations(mode) (TapUlt of the mode's category) to be true
          function ed.BuildBattleSimulatorDataWithInputData(input, data)
            return {data = data, ops = input.rounds[1].ops}, nil, nil, nil, nil, nil,
                   {useInputOperations = not data.isBackstage}
          end
          function ed.RunBattleLogically(a, b, c, d, e, f, cfg)
            SEEN = {backstage = a.data.isBackstage, ops = a.ops and #a.ops or 0,
                    useInput = cfg.useInputOperations, auto = HOST_AUTO_ULT}
            return {result = 1}, nil
          end""")

    def seen(self, backstage, ults):
        msg = {"data": {"isBackstage": backstage}, "input": {"rounds": [{"roundID": 1, "ops": [7, 8]}]}}
        self.assertEqual(host.run(self.lua, msg, ults), {"result": 1})
        self.assertEqual(msg["input"]["rounds"][0]["ops"], [7, 8])  # the caller's message is not changed
        self.assertFalse(self.lua.globals().HOST_AUTO_ULT)  # reset after the battle
        return dict(self.lua.globals().SEEN.items())

    def test_recorded_battle_as_it_says(self):
        self.assertEqual(self.seen(False, None), {"backstage": False, "ops": 2, "useInput": True, "auto": False})

    def test_backstage_drops_ops(self):
        self.assertEqual(self.seen(True, None), {"backstage": True, "ops": 0, "useInput": False, "auto": False})
        self.assertEqual(self.seen(False, "backstage"),
                         {"backstage": True, "ops": 0, "useInput": False, "auto": False})

    def test_taps_and_auto(self):
        self.assertEqual(self.seen(True, "taps"), {"backstage": False, "ops": 2, "useInput": True, "auto": False})
        self.assertEqual(self.seen(True, "auto"), {"backstage": False, "ops": 0, "useInput": False, "auto": True})
        with self.assertRaises(ValueError):
            self.seen(False, "tap")


# The game's class system as READ IN CODE (Framework/Init `class`, see host.MISS_CACHE), hand-written: BASE first in
# __supers, one metatable M = {__index = walk the supers, cache hits on the class}, instances index their class.
TOY_CLASSES = """
local BASE = {Ctor = function() end}
local M = {}
M.__index = function(c, k)
  local cls = rawget(c, 'class')
  local supers = cls.__supers
  for i = 1, #supers do
    local s = supers[i]
    if s[k] then c[k] = s[k]; return s[k] end
  end
end
function class(name, ...)
  local c = {__cname = name, __supers = {...}}
  table.insert(c.__supers, 1, BASE)
  c.class, c.__index = c, c
  setmetatable(c, M)
  return c
end
function new(c) return setmetatable({}, {__index = c}) end
TOY_BASE = BASE
"""


class MissCache(unittest.TestCase):
    """Synthetic (SIM-5): host.MISS_CACHE on a hand-written copy of the game's class system answers every lookup
    as the unpatched one does, whatever is defined later and however."""

    @staticmethod
    def runtime(mode):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        if mode != "off":
            lua.execute(host.WATCH)
        lua.execute(TOY_CLASSES)
        lua.execute("A = class('A'); B = class('B', A); C = class('C', B, A); o = new(C)")
        if mode != "off":
            lua.execute(host.MISS_CACHE)(lua.eval("A"), mode)
        return lua

    def setUp(self):
        self.lua = self.runtime("on")

    def miss_twice(self, expr="o.x"):
        self.assertIsNone(self.lua.eval(expr))
        self.assertIsNone(self.lua.eval(expr))  # the second answer comes from the cache

    def test_misses_are_cached(self):
        self.miss_twice()
        self.assertTrue(self.lua.eval("HOST_MISS.cached(C, 'x') and HOST_MISS.cached(B, 'x')"))
        lua = self.runtime("verify")
        self.assertIsNone(lua.eval("o.x"))
        first = host.miss_cache_stats(lua)["verified"]  # (A's miss is already reused within C's own walk)
        self.assertIsNone(lua.eval("o.x"))
        self.assertEqual(host.miss_cache_stats(lua)["verified"], first + 1)  # answered by the cache
        self.assertEqual(host.miss_cache_stats(lua)["wrong"], 0)

    def test_base_metatable_edited_in_place(self):
        # code that finds BASE's (watch) metatable and edits it instead of setting a new one
        self.miss_twice()
        self.lua.execute("local mt = getmetatable(TOY_BASE); if mt then mt.__index = {x = 9} "
                         "else setmetatable(TOY_BASE, {__index = {x = 9}}) end")
        self.assertEqual(self.lua.eval("o.x"), 9)
        self.miss_twice("o.y")  # a miss through BASE is not cached while its metatable has an __index
        self.assertFalse(self.lua.eval("HOST_MISS.cached(C, 'y')"))
        self.lua.execute("getmetatable(TOY_BASE).__index.y = 10")
        self.assertEqual(self.lua.eval("o.y"), 10)

    def test_wrappers_fail_as_the_originals(self):
        # arity, results and error text of rawset / setmetatable / debug.setmetatable are the originals'
        calls = ["setmetatable(A)", "setmetatable({})", "setmetatable(1, {})", "setmetatable(A, 1)",
                 "rawset(A, 'x')", "rawset(A)", "rawset(A, nil, 1)", "rawset(1, 'x', 1)", "debug.setmetatable(A)",
                 "select('#', rawset({}, 'x', 1))", "select('#', setmetatable({}, nil))",
                 "select('#', debug.setmetatable({}, nil))", "rawget(rawset(B, 'z', 1), 'z')",
                 "getmetatable(setmetatable({}, {__metatable = 'locked'}))",
                 "setmetatable(setmetatable({}, {__metatable = 'locked'}), {})"]
        # not in tail position: a Lua wrapper called by `return f(...)` replaces its caller's frame, a C function
        # does not, so an error there has no position (the only difference left)
        code = "return function(src) local f = load('local r = table.pack(' .. src .. ') return r[1]'); " \
               "local r = table.pack(pcall(f)); " \
               "for i = 1, r.n do r[i] = tostring(r[i]) end; return table.concat(r, '|', 1, r.n) end"
        got = {}
        for mode in ("off", "on"):
            run = self.runtime(mode).execute(code)
            got[mode] = [run(c) for c in calls]
        self.assertEqual(got["on"], got["off"])
        self.assertIn("bad argument #2 to 'setmetatable'", got["off"][0])
        self.assertIn("rawset", got["on"][4])

    def test_defined_later_by_assignment(self):
        self.miss_twice()
        self.lua.execute("A.x = 1")
        self.assertEqual(self.lua.eval("o.x"), 1)

    def test_defined_later_by_rawset(self):
        self.miss_twice()
        self.lua.execute("rawset(B, 'x', 2)")
        self.assertEqual(self.lua.eval("o.x"), 2)

    def test_defined_later_on_base(self):
        self.miss_twice()
        self.lua.execute("TOY_BASE.x = 3")
        self.assertEqual(self.lua.eval("o.x"), 3)
        self.miss_twice("o.y")
        self.lua.execute("rawset(TOY_BASE, 'y', 4)")
        self.assertEqual(self.lua.eval("o.y"), 4)

    def test_false_then_true_is_never_cached(self):
        # replacing an existing key does not reach __newindex, so a miss that read a false is not remembered
        self.lua.execute("A.x = false")
        self.miss_twice()
        self.lua.execute("A.x = true")
        self.assertTrue(self.lua.eval("o.x"))

    def test_new_metatable_on_a_class(self):
        self.miss_twice()
        self.lua.execute("setmetatable(A, {__index = {x = 5}})")
        self.assertEqual(self.lua.eval("o.x"), 5)

    def test_new_metatable_on_base_turns_it_off(self):
        self.lua.execute("setmetatable(TOY_BASE, {__index = {x = 6}})")
        self.assertEqual(self.lua.eval("o.x"), 6)
        self.lua.execute("setmetatable(TOY_BASE, nil)")
        self.assertIsNone(self.lua.eval("HOST_WATCH.base"))
        self.miss_twice("o.y")  # (o.x = 6 is now cached on the classes by the game's own hit fill)
        self.lua.execute("TOY_BASE.y = 7")  # no longer watched: the cache must be off
        self.assertEqual(self.lua.eval("o.y"), 7)

    def test_instance_fields_shadow(self):
        self.miss_twice()
        self.lua.execute("rawset(o, 'x', 8)")
        self.assertEqual(self.lua.eval("o.x"), 8)

    def test_random_programs_answer_as_unpatched(self):
        # one fixed program of lookups and writes (assignment, rawset, false, nil) on a small class graph, run on
        # the unpatched system and on the cache, plain and verify; every lookup must give the same answer
        import random
        rnd = random.Random(20261203)
        # (also new metatables on classes, by both functions, restored later; table.insert; in-place metatable edits)
        names = ["A", "B", "C", "D", "E", "TOY_BASE"]
        setup = "D = class('D', A); E = class('E', D, C); p = new(E); q = new(B); TOYM = getmetatable(A)"
        prog = []
        for _ in range(4000):
            r, t, k, n = rnd.random(), rnd.choice(names), rnd.choice("xyzw"), rnd.randint(1, 9)
            cls = rnd.choice(names[:-1])
            if r < 0.6:
                key = rnd.choice([k, k, k, "[1]", "[2]"])
                key = key if key.startswith("[") else "." + key
                prog.append(f"out[#out + 1] = tostring({rnd.choice(['o', 'p', 'q', 'A', 'C', 'E'])}{key})")
            elif r < 0.68:
                prog.append(f"{t}.{k} = {n}")
            elif r < 0.76:
                prog.append(f"rawset({t}, '{k}', {rnd.choice(['false', 'nil', str(n)])})")
            elif r < 0.82:
                prog.append(f"{t}.{k} = {rnd.choice(['false', 'nil'])}")
            elif r < 0.85:
                prog.append(f"table.insert({t}, {n})")
            elif r < 0.88:
                fn = rnd.choice(["setmetatable", "debug.setmetatable"])
                prog.append(f"{fn}({cls}, {{__index = {{{k} = {n}}}}})")
            elif r < 0.94:
                fn = rnd.choice(["setmetatable", "debug.setmetatable"])
                prog.append(f"{fn}({cls}, TOYM)")
            else:  # edit the metatable in place when it is not the class metatable, else give one
                prog.append(f"do local mt = getmetatable({t}); if mt and mt ~= TOYM then mt.__index = {{{k} = {n}}} "
                            f"elseif not mt then setmetatable({t}, {{__index = {{{k} = {n}}}}}) end end")
        code = "out = {}\n" + "\n".join(prog) + "\nreturn table.concat(out, ',')"
        answers = {}
        for mode in ("off", "on", "verify"):
            lua = self.runtime(mode)
            lua.execute(setup)
            answers[mode] = lua.execute(code)
            if mode == "verify":
                stats = host.miss_cache_stats(lua)
                self.assertGreater(stats["verified"], 0)
                self.assertEqual(stats["wrong"], 0)
        self.assertEqual(answers["on"], answers["off"])
        self.assertEqual(answers["verify"], answers["off"])

    def test_mode_from_the_environment(self):
        self.assertEqual(host.miss_cache_mode("0"), "off")
        self.assertEqual(host.miss_cache_mode("verify"), "verify")
        with self.assertRaises(ValueError):
            host.miss_cache_mode("fast")


class SmoothPathWaypoints(unittest.TestCase):
    """Synthetic (SIM-4): the Lua SmoothPath gets each waypoint with a missing number as 0, as the native
    lua_setWaypoints reads it (lua_tonumberx of nil, a float), and present numbers are unchanged."""

    def test_missing_number_is_zero(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute("""
          ed = {SmoothPathLua = {}, SmoothPathWaypoint = {}}
          function ed.SmoothPathWaypoint.New(x, y, z, r) return {posX = x, posY = y, posZ = z, roll = r} end
          function ed.SmoothPathLua.Ctor(self, w, looped) self.m_Waypoints, self.m_Looped = w, looped end""")
        lua.execute(host.SMOOTH_PATH)
        got = lua.eval("""(function()
          local given = {ed.SmoothPathWaypoint.New(0, 0, 0, 0), ed.SmoothPathWaypoint.New(-2.5, -3.5, 7.75)}
          local sp = {}
          ed.SmoothPathLua.Ctor(sp, given, true)
          local w = sp.m_Waypoints
          return {w[1].roll, w[2].posX, w[2].posZ, w[2].roll, math.type(w[2].roll), sp.m_Looped, #w}
        end)()""")
        self.assertEqual(list(got.values()), [0, -2.5, 7.75, 0.0, "float", True, 2])


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class HostedEngine(unittest.TestCase):
    """On the game's decoded scripts: properties, never snapshots (AGENTS.md section 6)."""

    @classmethod
    def setUpClass(cls):
        cls.lua = host.new_runtime()
        host.load(cls.lua)
        cls.heroes = [{"tid": t, "level": 100, "quality": 4} for t in (1, 2, 3, 4, 5)]

    def battle(self, seed):
        return host.run(self.lua, host.stage(self.lua, 200201, self.heroes, seed=seed))

    def test_build_checks_against_the_games_descriptor(self):
        from google.protobuf import json_format
        with self.assertRaises(json_format.ParseError):
            host.build({"data": {"mdoe": 17}})
        d = host.build({"data": {"mode": "BattleMode_Stage_Normal_Single"}})["data"]
        self.assertIsInstance(d["mode"], int)  # enums reach Lua as numbers

    def test_battle_map_mgr_captures_the_native_hex_helpers(self):
        # SIM-7: game_module1's BattleMapMgr takes BattlePositionToOddR/ToCube/OddRToBattlePosition from
        # BattleHexgonUtil in upvalues at load (hu_game_module1 99264-99272), so HEX_NATIVE must run before it loads
        # (game_base, where the game injects natives). 1.7320507764816284 is float32(sqrt 3); the Lua original gives 1.7320508075688772
        mgr = self.lua.eval("ed.BattleMapMgr")
        x, y = mgr.OddRToBattlePosition(self.lua.table(_hexgonSize=1.0), 1, 0)
        self.assertEqual((x, y), (1.7320507764816284, 0.0))
        H = self.lua.eval("ed.BattleHexgonUtil")
        for px, py, size in [(2.5, 4.5, 1.0), (-3.3, 7.1, 1.5), (10.0, -6.0, 2.0)]:
            m = self.lua.table(_hexgonSize=size)
            self.assertEqual(tuple(mgr.BattlePositionToCube(m, px, py)), tuple(H.BattlePositionToCube(px, py, size)))

    def test_edc_cube_to_hex_capture_is_the_standin(self):
        # SIM-10 step 7b: ed.edcCubeToHex holds a load-time capture of ConvertCoordinateCubeToOddR in an upvalue
        count = """return function(f, new) local i, n = 1, 0
          while true do local name, v = debug.getupvalue(f, i); if not name then break end
            if rawequal(v, new) then n = n + 1 end; i = i + 1 end
          return n end"""
        new = self.lua.eval("ed.BattleHexgonUtil.ConvertCoordinateCubeToOddR")
        self.assertEqual(host.trusted(self.lua, count)(self.lua.eval("ed.edcCubeToHex"), new), 1)
        plain = host.new_runtime()
        host.load(plain, native_hex=False, native_path=False)
        pnew = plain.eval("ed.BattleHexgonUtil.ConvertCoordinateCubeToOddR")
        self.assertEqual(host.trusted(plain, count)(plain.eval("ed.edcCubeToHex"), pnew), 1)  # still the original's capture
        self.assertEqual(plain.eval("(ed.BattleHexgonUtil.OddRToBattlePosition(1, 0, 1.0))"), 1.7320508075688772)  # native_hex=False installs neither

    def test_smooth_path_is_the_games_cpp_wrapper_on_the_standin(self):
        # SIM-10 step 7f: ed.SmoothPath is ed.SmoothPathCpp (the device's choice), on host.SMOOTH_NATIVE, in every runtime
        plain = host.new_runtime()
        host.load(plain, native_hex=False, native_path=False)
        for L in (self.lua, plain):
            self.assertTrue(L.eval("ed.SmoothPath == ed.SmoothPathCpp and ed.SmoothPath ~= ed.SmoothPathLua"))
            made = L.execute("""local W = ed.SmoothPathWaypoint
              local sp = ed.SmoothPath.New({W.New(0, 0, 0, 0), W.New(3, 4, 0)}, nil)
              local n = sp:PathLength()
              local raw = keepDecimalNumber(SmoothPath.pathLength(sp.sp))
              sp:Release(); sp:Release()
              local sp2 = ed.SmoothPath.New({W.New(0, 0, 0, 0), W.New(1, 0, 0, 0)}, nil)
              sp2 = nil; collectgarbage(); collectgarbage()
              return {n, raw, sp.sp == nil}""")
            n, raw, released = made[1], made[2], made[3]
            self.assertEqual(n, raw)  # the wrapper's rounded length of the native's float32 one
            self.assertAlmostEqual(n, 5.0, delta=0.01)
            self.assertTrue(released)

    def test_battle_ran_without_smooth_path_errors(self):
        self.battle(2)

    def test_astar_open_list_is_native_and_never_big(self):
        # SIM-8: ASTAR_NATIVE is on by default; the stable sort is a shortcut only at 24+ open nodes, none in these battles
        self.battle(1)
        self.assertEqual(host.astar_big_sorts(self.lua), 0)
        plain = host.new_runtime()
        host.load(plain, native_path=False)
        self.assertIsNone(plain.globals().HOST_ASTAR_BIG)
        self.assertIsNone(plain.globals().HOST_PATH_CACHE_OFF)
        self.assertTrue(self.lua.globals().HOST_PATH_CACHE_OFF)
        self.assertIsNone(self.lua.eval("ed.BattleMapMgr.class.GetCachePath")(self.lua.eval("ed.BattleMapMgr"), 1))
        self.assertEqual(host.astar_big_sorts(plain), 0)

    def test_vector3_natives_through_the_games_wrappers(self):
        # SIM-8: Tolua's Vector3.luae registers the natives (rounded to 5 decimals, crosses zeroed under 1e-5)
        L = self.lua
        self.assertEqual(L.eval("Vector3.DistanceXYZ(0, 0, 0, 1, 1, 1)"), 1.73205)
        self.assertEqual(L.eval("Vector3.CrossY(1, 0, 1e-6, 1, 0, 0)"), 0)
        L.execute("HOST_T = {f = function() return Vector3.DistanceXYZ(0, 0, 0, 1, 1, 1) end}; HOST_VEC3_REGION(HOST_T, 'f')")
        self.assertEqual(L.eval("HOST_T.f()"), 1.7320508075688772)
        self.assertEqual(L.eval("Vector3.DistanceXYZ(0, 0, 0, 1, 1, 1)"), 1.73205)
        self.assertFalse(L.eval("IsInjectCppMath()"))

    def test_same_seed_same_battle(self):
        first, again, other = self.battle(1), self.battle(1), self.battle(2)
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertIn("result", first)

    def test_battle_touches_no_native_stub(self):
        self.battle(3)
        self.assertEqual(host.battle_stub_hits(self.lua), [])

    def test_games_own_rand_is_edrand(self):
        grab = self.lua.eval("function(seed, n) ed.srand(seed); local t = {}; "
                             "for i = 1, n do t[i] = ed.rand() end; return t end")
        for seed in (20261130, 7, 3037000500, 4294967295):
            r = EdRand(seed)
            t = grab(seed, 300)  # by index: Lua's next() order is unspecified
            self.assertEqual([t[i] for i in range(1, 301)], [r.value() for _ in range(300)], seed)

    def test_default_ults_from_the_mode(self):
        # 102105: Wild (mode 2), played in the client; 200201: Stage (mode 17), which the game also runs backstage
        self.assertEqual(host.default_ults(self.lua, 102105), ("auto", 2))
        self.assertEqual(host.default_ults(self.lua, 200201), ("backstage", 17))
        with self.assertRaises(ValueError):
            host.default_ults(self.lua, 1)

    def test_auto_ult_taps_ultimates(self):
        # group 102180 is a Wild battle (TapUlt on): with no taps the player's heroes never ult; the auto button
        # taps them, as backstage lets them fire, so both change the battle (OPT-7)
        team = [{"tid": t, "level": 112, "quality": 4} for t in (1, 2, 3, 4, 5)]
        g = self.lua.globals()
        counted = self.lua.eval("""function()
          local E = ed.BattleEngine; local m = E.ManuallyCastSkill; TAPS = 0
          E.ManuallyCastSkill = function(...) TAPS = TAPS + 1; return m(...) end
          return function() E.ManuallyCastSkill = m end end""")()
        try:
            out = {u: host.run(self.lua, host.stage(self.lua, 102180, team, seed=2654435761), ults=u)
                   for u in ("taps", "auto")}
            self.assertGreater(g.TAPS, 0)
            g.TAPS = 0
            host.run(self.lua, host.stage(self.lua, 102180, team, seed=2654435761), ults="taps")
            self.assertEqual(g.TAPS, 0)
        finally:
            counted()
        self.assertNotEqual(out["taps"], out["auto"])
        self.assertFalse(g.HOST_AUTO_ULT)

    def test_a_lua_error_outside_the_engine_is_a_runtime_error(self):
        # a field ID missing from the config fails inside BuildBattleSimulatorDataWithInputData (MEASURED)
        msg = host.build({"data": {"mode": 1, "seed": 1, "groupID": 1, "self": {"players": [
            {"uid": 1, "isLeader": True, "heroes": [{"tid": 1, "level": 100, "quality": 4}]}]}},
            "input": {"rounds": [{"roundID": 1, "fieldTid": 999999999, "sceneID": 1}]}})
        lua = host.new_runtime()  # its own runtime: an error leaves the engine mid-battle (host caveat)
        host.load(lua)
        with self.assertRaises(RuntimeError):
            host.run(lua, msg)

    def test_view_errors_inside_client_call_do_not_stop_a_battle(self):
        # group 107111: a skill script animates through ed.clientCall and fails on the missing actor, as the game's
        # logic-only path does; the battle still ends, the same each time, and view code drew no ed.rand
        team = [{"tid": t, "level": 100, "quality": 4} for t in (1, 2, 3, 4, 5)]
        before = len(host.client_errors(self.lua))
        first = host.run(self.lua, host.stage(self.lua, 107111, team, seed=1))
        self.assertGreater(len(host.client_errors(self.lua)), before)
        self.assertEqual(first, host.run(self.lua, host.stage(self.lua, 107111, team, seed=1)))
        self.assertEqual(host.client_draws(self.lua), 0)

    def test_errors_outside_client_call_still_raise(self):
        logs = self.lua.globals().LOGS
        self.lua.eval("function() ed.clientCall(function() error('view') end); ed.error('logic') end")()
        self.assertEqual([logs[len(logs) - 1][0], logs[len(logs)][0]], ["C", "E"])
        with self.assertRaises(RuntimeError):  # bad input is still caught: a level with no UnitLevel row
            host.run(self.lua, host.stage(self.lua, 200201, [{"tid": 1, "level": 99999, "quality": 4}], seed=1))

    def test_miss_cache_gives_the_same_battles(self):
        # SIM-5: the same battles with the cache off, on (this class's runtime) and verifying every cached answer
        self.assertEqual(host.miss_cache_stats(self.lua)["mode"], host.miss_cache_mode())
        runs = {}
        for mode in ("off", "verify"):
            lua = host.new_runtime(miss_cache=mode)
            host.load(lua)
            runs[mode] = [host.run(lua, host.stage(lua, g, self.heroes, seed=7)) for g in (200201, 107111)]
            if mode == "verify":
                stats = host.miss_cache_stats(lua)
                self.assertGreater(stats["verified"], 0)
                self.assertEqual(stats["wrong"], 0)
        here = [host.run(self.lua, host.stage(self.lua, g, self.heroes, seed=7)) for g in (200201, 107111)]
        self.assertEqual(runs["verify"], runs["off"])
        self.assertEqual(here, runs["off"])

if __name__ == "__main__":
    unittest.main()
