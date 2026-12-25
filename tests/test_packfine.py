"""SIM-20: `tools.packfine` compares packs by rows, modules and schema. Synthetic: Lua compiled here, a stand-in for the
client's config reader in a plain lupa runtime, and packs in a temporary folder."""
import collections
import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import hotfix, packs
from gamelab.sim import host
from tests.test_hotfix import DATA, adopt, make_pack
from tools import packfine

try:
    from lupa import lua54
except ImportError:
    lua54 = None

MODULES = """
lib.one = function(a) local x = 1.5; return function() return a + x end end
lib.two = function() return 'two', 7, true end
"""

# FILES[name] registers a table as a config file does. A row's array field `list` is an offset into ARRAY until it is
# read through the row, as in the game; `pairs` on a proxy goes through __pairs.
CLIENT = r"""
config, configi, ed = {}, {}, {ConfigTableType = {CONFIG = 'Table', INDEX_CONFIG = 'IndexTable'}}
local FILES, ARRAY = FILES, ARRAY
local function proxy(rows)
  local function row(r)
    local function get(_, k) if k == 'list' and r.list then return ARRAY[r.list] end return r[k] end
    return setmetatable({}, {__index = get, __pairs = function(t)
      return function(_, k) local n = next(r, k); if n ~= nil then return n, get(t, n) end end, t
    end})
  end
  local made = {}
  for k, r in pairs(rows) do made[k] = row(r) end
  return setmetatable({}, {__index = made, __pairs = function() return next, made end})
end
PROXY = proxy
local function manager(space, kind)
  local m = {configMap = {}}
  function m:UnloadConfigFile(n) self.configMap[n] = nil end
  function m:IsConfigExist(n) return FILES[n] ~= nil end
  function m:Get(n, file)
    if not self.configMap[n] then
      if FILES[file] then FILES[file]() end
      local at, last = space, n
      for part in n:gmatch('([^.]+)%.') do at = at and at[part] end
      last = n:match('[^.]+$')
      self.configMap[n] = {[kind] = at and at[last .. kind]}
    end
    return self.configMap[n][kind] or self.configMap[n]
  end
  return m
end
ed.ConfigMgr, ed.IndexMgr = manager(config, 'Table'), manager(configi, 'IndexTable')
function ed.getDataTable(n) return ed.ConfigMgr:Get(n, n) end
function ed.getIndexTable(n) return ed.IndexMgr:Get(n, n .. '_Index') end
function ed.getBattleIndexPrewarnList(l) l[1], l[2] = 'Wave.SplitIndex', 'SkillIndex'; return l end
function ed.GetBattleSplitIndexMap(n) return n == 'Wave' and WAVES or nil end
config.SkillTable = {Skill = SKILLS}
function ed.lookupBattleConfig(n, _, k)
  local path = n == 'Wave' and 'Wave.Split.Wave' .. WAVES[k] or 'Skill.Skill' .. SKILLS[k]
  return FILES[path] and ed.getDataTable(path)[k] or nil
end
"""

PACK = r"""
ARRAY = {[10] = {3, 1, 2}, [20] = {9}}
WAVES = {[1] = '_a', [2] = '_a', [3] = '_b', [4] = '_gone'}
SKILLS = {[7] = '_7'}
FILES = {
  Hero = function() config.HeroTable = PROXY{[1] = {hp = 5, speed = 0.1, list = 10}, [2] = {hp = 6, name = 'x'}} end,
  Hero_Index = function() configi.HeroIndexTable = {name = {x = {2}}} end,
  Hero_gray = function() config.HeroTable = PROXY{[1] = {hp = 99}} end,
  Empty = function() config.EmptyTable = PROXY{} end,
  Broken = function() error('does not load') end,
  Odd = function() config.OddTable = {[1] = {f = print}} end,
  Skill = function() config.SkillTable = PROXY{[7] = {plain = true}} end,
  ['Skill.Skill_7'] = function() config.Skill = {Skill_7Table = PROXY{[7] = {power = 3}}} end,
  ['Wave.Split.Wave_a'] = function() config.Wave = {Split = {Wave_aTable = PROXY{[1] = {n = 1}, [2] = {n = 2}}}} end,
  ['Wave.Split.Wave_b'] = function() config.Wave = {Split = {Wave_bTable = PROXY{[3] = {n = 3, list = 20}}}} end,
}
"""
NAMES = ["Array", "Hero", "Hero_Index", "Hero_gray", "Empty", "Broken", "Odd", "Skill", "SkillIndex", "Skill/Skill_7",
         "Wave/SplitIndex", "Wave/Split/Wave_a", "Wave/Split/Wave_b"]
ENTRIES = {f"Config/{n}.luae": f"sha of {n}" for n in NAMES}


def compiled(text):
    """Bytecode of `text` with its line numbers and names, as the game ships it."""
    return lua54.LuaRuntime(encoding=None).eval(b"function(s) return string.dump(assert(load(s))) end")(text.encode())


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "work"
        self.work.mkdir()
        patch = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        patch.start()
        self.addCleanup(patch.stop)

    def pack(self, name, entries=None, files=None):
        """A pack folder with every file tools.packtrace.decoded wants, and its manifest hash."""
        root = self.work / name / "igame"
        for n, data in {"Src/game_base.luae": b"", "Pb/igame.pbe": b"", **(files or {})}.items():
            (root / n).parent.mkdir(parents=True, exist_ok=True)
            (root / n).write_bytes(data)
        entries = {"Src/game_base.luae": "0", **(entries or {})}
        (root / "manifest.json").write_text(
            json.dumps({"entries": [{"name": n, "sha256": s} for n, s in entries.items()]}), encoding="utf-8")
        return root.parent, packs.manifest_hash(root.parent)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = packfine.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()


@unittest.skipIf(lua54 is None, "lupa is not installed")
class Bundles(unittest.TestCase):
    def test_moved_lines_are_no_change(self):
        main, modules = packfine.bundle_modules(compiled(MODULES))
        moved = packfine.bundle_modules(compiled("\n\n-- a comment\n" + MODULES))
        self.assertEqual(len(modules), 2)
        self.assertEqual((main, modules), moved)
        self.assertNotEqual(compiled(MODULES), compiled("\n\n" + MODULES))

    def test_renamed_locals_are_no_change(self):
        self.assertEqual(packfine.bundle_modules(compiled(MODULES)),
                         packfine.bundle_modules(compiled(MODULES.replace("x", "speed"))))

    def test_a_change_shows_in_its_module_only(self):
        _, a = packfine.bundle_modules(compiled(MODULES))
        for old, new, at in (("1.5", "1.25", 0), ("a + x", "a - x", 0), ("7", "8", 1), ("true", "false", 1),
                             ("'two'", "'twa'", 1)):
            _, b = packfine.bundle_modules(compiled(MODULES.replace(old, new)))
            self.assertEqual([x != y for x, y in zip(a, b)], [at == 0, at == 1], new)

    def test_a_change_of_the_main_chunk_alone(self):
        a, b = (packfine.bundle_modules(compiled(MODULES + s)) for s in ("", "lib.three = 3"))
        self.assertEqual(a[1], b[1])
        self.assertNotEqual(a[0], b[0])

    def test_bytes_the_walker_cannot_finish(self):
        good = compiled(MODULES)
        for bad in (b"", good[:-1], good[:60], good + b"\0", b"\x1bLua\x53" + good[5:], b"return 1"):
            with self.assertRaises(packfine.Unreadable):
                packfine.bundle_modules(bad)

    def test_the_bundles_of_the_pack_in_use(self):
        if not host.available():
            self.skipTest("no decoded pack")
        for name in packfine.BUNDLES:
            _, modules = packfine.bundle_modules((host.igame_dir() / name).read_bytes())
            self.assertTrue(modules)


@unittest.skipIf(lua54 is None, "lupa is not installed")
class Config(Temp):
    def tables(self, *changes, entries=ENTRIES):
        lua = lua54.LuaRuntime()
        text = PACK
        for old, new in changes:
            self.assertIn(old, text)
            text = text.replace(old, new)
        lua.globals().DECODED = str(self.work / "igame")
        lua.execute(text)
        lua.execute(CLIENT)
        return packfine.config_tables(lua, self.work, entries)

    def changed(self, *changes):
        return packfine.differing(self.tables(), self.tables(*changes))

    def test_two_readings_are_equal(self):
        self.assertEqual(self.tables(), self.tables())

    def test_what_is_read_by_rows(self):
        got = self.tables()
        self.assertEqual({n: t["rows"] for n, t in got.items() if "rows" in t},
                         {"Hero": 2, "Hero_Index": 1, "Empty": 0, "Skill": 1, "Skill (sharded)": 1, "Wave (sharded)": 4})
        self.assertNotIn("Array", got)

    def test_a_table_that_fails_to_load_goes_by_bytes(self):
        got = self.tables()
        self.assertEqual({n for n, t in got.items() if "bytes" in t}, {"Broken", "Odd", "Hero_gray"})
        other = self.tables(entries={**ENTRIES, "Config/Broken.luae": "new"})
        self.assertEqual(packfine.differing(got, other), {"Broken"})

    def test_a_changed_value(self):
        self.assertEqual(self.changed(("hp = 5", "hp = 7")), {"Hero"})
        self.assertEqual(self.changed(("hp = 5", "hp = 5.0")), {"Hero"})
        self.assertEqual(self.changed(("speed = 0.1", "speed = 0.1 + 2^-56")), {"Hero"})
        self.assertEqual(self.changed(("x = {2}", "x = {1}")), {"Hero_Index"})

    def test_a_field_that_is_not_utf8(self):
        self.assertEqual(self.changed(("name = 'x'", r"name = '\255'")), {"Hero"})
        self.assertNotEqual(self.tables(("name = 'x'", r"name = '\255'")), self.tables(("name = 'x'", r"name = '\254'")))

    def test_array_fields_are_resolved(self):
        moved = (("[10] = {3, 1, 2}", "[30] = {3, 1, 2}"), ("list = 10", "list = 30"))
        self.assertEqual(self.changed(*moved), set())
        self.assertEqual(self.changed(("{3, 1, 2}", "{3, 2, 1}")), {"Hero"})
        self.assertEqual(self.changed(("{9}", "{8}")), {"Wave (sharded)"})

    def test_a_row_that_moves_to_another_shard(self):
        moved = (("[2] = '_a'", "[2] = '_b'"), (", [2] = {n = 2}", ""), ("{[3] = {n = 3", "{[2] = {n = 2}, [3] = {n = 3"))
        self.assertEqual(self.changed(*moved), set())

    def test_changes_of_a_sharded_table(self):
        self.assertEqual(self.changed(("n = 2", "n = 5")), {"Wave (sharded)"})
        self.assertEqual(self.changed((", [4] = '_gone'", "")), {"Wave (sharded)"})
        self.assertEqual(self.changed(("[2] = {n = 2}", "[2] = {n = 2}, [8] = {n = 8}")), {"Wave (sharded)"})
        self.assertEqual(self.changed(("power = 3", "power = 4")), {"Skill (sharded)"})

    def test_a_shard_that_fails_to_load(self):
        got = self.tables(("['Wave.Split.Wave_b'] = function()", "['Wave.Split.Wave_b'] = function() error('no')"))
        self.assertIn("bytes", got["Wave (sharded)"])

    def test_a_runtime_of_another_pack_is_refused(self):
        lua = lua54.LuaRuntime()
        lua.globals().DECODED = str(self.work / "other" / "igame")
        with self.assertRaisesRegex(packfine.Unreadable, "another pack"):
            packfine.config_tables(lua, self.work, ENTRIES)


class Schema(unittest.TestCase):
    def files(self, extra="", field="hp", comment=""):
        try:
            from google.protobuf import descriptor_pb2
        except ImportError:
            self.skipTest("protobuf is not installed")

        def file(name, package, message, *imports):
            f = descriptor_pb2.FileDescriptorProto(name=name, package=package, dependency=imports)
            m = f.message_type.add(name=message)
            m.field.add(name=field if message == "Unit" else "x", number=1)
            f.source_code_info.location.add(leading_comments=comment)
            return f
        return [file("msg/battle.proto", "msg", "BtMsg", "msg/unit.proto"), file("msg/unit.proto", "msg", "Unit"),
                file("enumx/e.proto", "enumx", "E" + extra), file("msg/shop.proto", "msg", "Shop" + extra)]

    def test_only_what_a_battle_needs(self):
        a = packfine.schema_files(self.files())
        self.assertEqual(set(a), {"msg/battle.proto", "msg/unit.proto", "enumx/e.proto"})
        self.assertEqual(packfine.differing(a, packfine.schema_files(self.files(field="mp"))), {"msg/unit.proto"})
        self.assertEqual(packfine.differing(a, packfine.schema_files(self.files(extra="2"))), {"enumx/e.proto"})
        self.assertEqual(a, packfine.schema_files(self.files(comment="new")))

    def test_a_schema_with_a_hole(self):
        files = self.files()
        for bad in (files[1:], files[:1]):
            with self.assertRaises(packfine.Unreadable):
                packfine.schema_files(bad)


class ReadHere(Temp):
    def test_a_hotfix_folder_changes_no_byte_of_the_reading(self):
        make_pack(self.work)
        root = self.work / "igame"
        for name in packfine.BUNDLES:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(compiled(MODULES))
        modes = []

        def new_runtime(miss_cache=None, hotfix=None):
            modes.append(hotfix)
            lua = lua54.LuaRuntime()
            lua.globals().DECODED = str(root)
            lua.execute(PACK)
            lua.execute(CLIENT)
            return lua
        read = []
        with mock.patch.object(host, "new_runtime", new_runtime), mock.patch.object(host, "load"), \
                mock.patch.object(host, "_files", Schema().files):
            for _ in range(2):
                packfine.read_here(packs.manifest_hash(self.work), self.work / "fine.json")
                read.append((self.work / "fine.json").read_bytes())
                if len(read) == 1:
                    adopt(self.work)
        self.assertEqual((read[0], modes), (read[1], ["off", "off"]))


class Report(Temp):
    def reading(self, pack, **parts):
        body = {"pack": pack, "reader": packfine.reader(), "schema": {"s": "1"},
                "bundles": {n: {"main": "m", "modules": ["x", "y"]} for n in packfine.BUNDLES},
                "config": {"T": {"rows": 1, "digest": "d"}, "B": {"bytes": "b", "why": "w"}}, **parts}
        path = packfine.fine_path(pack)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body), encoding="utf-8")
        return body

    def test_equal_packs(self):
        (a, ha), (b, hb) = self.pack("a"), self.pack("b", {"Src/UI/V.luae": "1"})
        self.assertNotEqual(ha, hb)
        self.reading(ha), self.reading(hb)
        for other in (b, a):
            code, out, _ = self.run_main("fine", "--a", a, "--b", other)
            self.assertEqual(code, 0)
            self.assertIn("\nconfig tables differ: 0; bundle modules differ: 0; schema: same\nblocked by: nothing\n", out)

    def test_different_packs(self):
        (a, ha), (b, hb) = self.pack("a"), self.pack(
            "b", {"Src/Battle/S.luae": "1", "Src/UI/V.luae": "1", "Tolua/t.luae": "1", "Config/T.luae": "1"})
        self.reading(ha)
        bundles = {n: {"main": "m", "modules": ["x", "y"]} for n in packfine.BUNDLES}
        bundles[packfine.BUNDLES[0]] = {"main": "n", "modules": ["x", "z", "w"]}
        self.reading(hb, schema={"s": "2"}, bundles=bundles,
                     config={"T": {"rows": 1, "digest": "e"}, "B": {"bytes": "c", "why": "w"}, "N": {"rows": 0, "digest": "f"}})
        code, out, _ = self.run_main("fine", "--a", a, "--b", b)
        n = 2 * len(packfine.BUNDLES)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "config tables: 2 in a, 3 in b; changed 2, added 1, removed 0; by bytes only 1 (1 differ)",
            f"bundle modules with an equal twin: {n - 1} of {n} in a, {n - 1} of {n + 1} in b; "
            f"main chunks differ: 1 of {len(packfine.BUNDLES)}",
            "schema files: 1 in a, 1 in b; differ 1",
            "config tables differ: 3; bundle modules differ: 2; schema: differs",
            "blocked by: config tables 3, bundle modules 2, bundle main chunks 1, schema files 1, battle scripts 1, "
            "other files 1",
            "hotfix file: a none, b none"])

    def test_each_module_is_matched_once(self):
        self.assertEqual(packfine.without_twin(["x", "x", "y"], ["x", "z"]), (2, 1))

    def test_an_undecoded_entry_blocks(self):
        self.assertEqual(packfine.unread({"Src/Battle/S.luae": None}, {"Src/Battle/S.luae": None}),
                         collections.Counter({"battle scripts": 1}))

    def test_the_hotfix_file(self):
        a, b = make_pack(self.work / "a"), adopt(make_pack(self.work / "b"))
        self.assertEqual(packfine.hotfix_line([a, b]), f"hotfix file: a none, b {hotfix.sha256(DATA)[:16]}; "
                         "not covered by any pack key")

    def test_a_reading_of_another_pack_or_reader_is_not_used(self):
        self.reading("aa")
        path = packfine.fine_path("aa")
        self.assertIsNotNone(packfine.stored(path, "aa"))
        self.assertIsNone(packfine.stored(path, "bb"))
        self.reading("aa", reader="old")
        self.assertIsNone(packfine.stored(path, "aa"))
        path.write_text("{", encoding="utf-8")
        self.assertIsNone(packfine.stored(path, "aa"))
        self.assertIsNone(packfine.stored(path.with_name("none.json"), "aa"))

    def test_no_decoded_pack(self):
        a, _ = self.pack("a")
        code, _, err = self.run_main("fine", "--a", a, "--b", self.work / "none")
        self.assertEqual(code, 3)
        self.assertIn(str(self.work / "none"), err)


class Child(Temp):
    def here(self, folder, pack):
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(folder)}):
            return self.run_main("here", "--pack", pack, "--out", self.work / "out.json")

    def test_the_process_of_another_pack_is_refused(self):
        a, _ = self.pack("a")
        code, _, err = self.here(a, "0" * 16)
        self.assertEqual(code, 1)
        self.assertIn("this process runs on pack", err)
        self.assertFalse((self.work / "out.json").exists())

    def test_an_entry_without_a_hash_is_refused(self):
        a, h = self.pack("a", {"Config/T.luae": None})
        self.assertEqual(self.here(a, h)[0], 1)

    def test_a_bundle_that_cannot_be_walked(self):
        a, h = self.pack("a", files={n: b"\x1bLua\x54 and then nothing" for n in packfine.BUNDLES})
        code, _, err = self.here(a, h)
        self.assertEqual(code, 1)
        self.assertIn(f"bundle 1 of {len(packfine.BUNDLES)} cannot be walked to its end", err)
        self.assertFalse((self.work / "out.json").exists())

    def test_fine_stops_when_a_child_fails(self):
        a, _ = self.pack("a", files={n: b"no bytecode" for n in packfine.BUNDLES})
        code, out, err = self.run_main("fine", "--a", a, "--b", a)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("nothing compared", err)


if __name__ == "__main__":
    unittest.main()
