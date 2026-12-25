"""gamelab.hotfix: which startup hotfix file plays on which pack, and what the pack is called then (SIM-22). Every pack
and file here is made by hand."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import hotfix, packs, packscope, paths

VERSION, PATCH, LABEL = "afkarena_v9.8.7.6.1234", "1234", 126012
DATA, CHUNK = b"as fetched", b"return 1"


def make_pack(folder, build="hotupdate-1234"):
    (folder / "igame").mkdir(parents=True)
    (folder / "igame" / "manifest.json").write_text(json.dumps({"build": build, "entries": []}), encoding="utf-8")
    return folder


def adopt(folder, data=DATA, chunk=CHUNK, **facts):
    d = folder / "hotfix"
    d.mkdir()
    (d / hotfix.FILE).write_bytes(data)
    (d / hotfix.CHUNK).write_bytes(chunk)
    body = {"sha256": hotfix.sha256(data), "chunk_sha256": hotfix.sha256(chunk), "patch": PATCH, "version": VERSION,
            "label": LABEL, **facts}
    (d / hotfix.FACTS).write_text(json.dumps(body), encoding="utf-8")
    return folder


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop(hotfix.ENV, None)
        self.pack = make_pack(self.top / "pack")

    def refused(self, text, folder=None):
        with self.assertRaisesRegex(hotfix.HotfixError, text):
            hotfix.selected(folder or self.pack)
        with self.assertRaises(hotfix.HotfixError):
            hotfix.pack_hash(folder or self.pack)


class Selected(Case):
    def test_no_folder_is_no_file_and_the_manifest_hash(self):
        self.assertIsNone(hotfix.selected(self.pack))
        self.assertEqual(hotfix.pack_hash(self.pack), packs.manifest_hash(self.pack))
        self.assertEqual(hotfix.pack_hash(self.top / "nothing"), "")

    def test_the_store_in_the_main_work_folder_is_no_adopted_file(self):
        hotfix.put(self.pack, DATA, "now")
        self.assertTrue((self.pack / "hotfix" / "index.json").is_file())
        self.assertIsNone(hotfix.selected(self.pack))

    def test_an_adopted_file_plays_and_changes_the_hash(self):
        adopt(self.pack)
        got = hotfix.selected(self.pack)
        self.assertEqual((got.chunk, got.facts["label"]), (CHUNK, LABEL))
        both = hotfix.pack_hash(self.pack)
        self.assertRegex(both, "^[0-9a-f]{16}$")
        self.assertNotEqual(both, packs.manifest_hash(self.pack))
        self.assertEqual(hotfix.versions(self.pack), (LABEL, both, packs.manifest_hash(self.pack)))

    def test_another_file_gives_another_hash(self):
        other = adopt(make_pack(self.top / "other"), data=b"other bytes")
        self.assertNotEqual(hotfix.pack_hash(adopt(self.pack)), hotfix.pack_hash(other))

    def test_the_code_that_applies_the_file_is_part_of_the_hash_with_a_file_only(self):
        plain = packs.manifest_hash(self.pack)
        for name, value in (("STAND_INS", hotfix.STAND_INS + " "), ("_INSTALL", hotfix._INSTALL + " "),
                            ("POINTS", hotfix.POINTS[:2])):
            self.assertEqual(hotfix.pack_hash(self.pack), plain)
            other = adopt(make_pack(self.top / name))
            before = hotfix.versions(other)
            with mock.patch.object(hotfix, name, value):
                self.assertEqual(hotfix.pack_hash(self.pack), plain)
                self.assertNotEqual(hotfix.pack_hash(other), before.file)
                self.assertEqual(hotfix.versions(other).plain, before.plain)

    def test_off_plays_without_under_the_manifest_hash(self):
        adopt(self.pack)
        for off in (lambda f: f(self.pack, "off"), lambda f: f(self.pack)):
            self.assertIsNone(off(hotfix.selected))
            self.assertEqual(off(hotfix.pack_hash), packs.manifest_hash(self.pack))
            os.environ[hotfix.ENV] = "off"
        self.assertIsNotNone(hotfix.selected(self.pack, "auto"))  # the argument goes before the variable

    def test_a_file_with_another_sha256_than_its_facts(self):
        adopt(self.pack, sha256="0" * 64)
        self.refused("not the one of its")

    def test_a_chunk_with_another_sha256_than_its_facts(self):
        adopt(self.pack, chunk_sha256="0" * 64)
        self.refused("not the one of its")

    def test_a_file_for_another_patch(self):
        adopt(self.pack, patch="1235")
        self.refused("for patch 1235, the pack is patch 1234")

    def test_a_pack_whose_build_is_no_single_hot_update_takes_no_file(self):
        for i, build in enumerate(("hotupdate-1234+App.ipa:1", "App.ipa", None, "hotupdate-unknown")):
            folder = adopt(make_pack(self.top / f"p{i}", build))
            self.assertIsNone(hotfix.patch_number(folder))
            self.refused("no single hot update", folder)

    def test_a_second_pack_of_one_patch_keeps_its_number(self):
        self.assertEqual(hotfix.patch_number(make_pack(self.top / "second", "hotupdate-1234-0123abcd")), "1234")

    def test_an_empty_file(self):
        adopt(self.pack, data=b"")
        self.refused("empty")

    def test_a_folder_that_is_not_whole(self):
        adopt(self.pack)
        (self.pack / "hotfix" / hotfix.FACTS).unlink()
        self.refused("not whole")

    def test_facts_that_cannot_be_read(self):
        adopt(self.pack, label=None)
        self.refused("not readable")

    def test_an_unknown_mode(self):
        with self.assertRaises(ValueError):
            hotfix.selected(self.pack, "on")
        os.environ[hotfix.ENV] = "yes"
        with self.assertRaises(ValueError):
            hotfix.pack_hash(self.pack)

    def test_the_patch_a_version_names(self):
        self.assertEqual(hotfix.named_patch(VERSION), PATCH)
        for bad in (None, "", "1.8.3", VERSION + "x"):
            self.assertIsNone(hotfix.named_patch(bad))


class ModeFor(Case):
    def test_a_battle_of_the_label_plays_with_the_file(self):
        adopt(self.pack)
        v = hotfix.versions(self.pack)
        self.assertEqual((hotfix.mode_for(LABEL, self.pack), v.of(LABEL)), ("auto", hotfix.pack_hash(self.pack)))

    def test_any_other_battle_plays_without_and_keeps_its_hash(self):
        adopt(self.pack)
        self.assertEqual(hotfix.mode_for(LABEL - 1, self.pack), "off")
        self.assertEqual(hotfix.versions(self.pack).of(LABEL - 1), packs.manifest_hash(self.pack))

    def test_without_a_file_every_battle_plays_as_before(self):
        self.assertEqual(hotfix.mode_for(LABEL, self.pack), "off")
        self.assertEqual(hotfix.versions(self.pack).of(LABEL), packs.manifest_hash(self.pack))

    def test_off_holds_for_every_battle(self):
        adopt(self.pack)
        os.environ[hotfix.ENV] = "off"
        self.assertEqual(hotfix.mode_for(LABEL, self.pack), "off")


class Store(Case):
    def test_two_imports_of_the_same_bytes_are_one_entry(self):
        sha, new = hotfix.put(self.top, DATA, "1")
        self.assertEqual((sha, new), (hotfix.sha256(DATA), True))
        hotfix.note(self.top, sha, patch=PATCH)
        self.assertEqual(hotfix.put(self.top, DATA, "2"), (sha, False))
        self.assertEqual(hotfix.index(self.top), {sha: {"first_seen": "1", "last_seen": "2", "size": len(DATA),
                                                        "patch": PATCH}})
        self.assertEqual([p.read_bytes() for p in (self.top / "hotfix" / "files").iterdir()], [DATA])

    def test_an_empty_file_is_not_stored(self):
        with self.assertRaises(hotfix.HotfixError):
            hotfix.put(self.top, b"", "1")
        self.assertEqual(hotfix.index(self.top), {})

    def test_a_store_inside_the_repository_is_refused(self):
        with self.assertRaises(paths.InsideRepoError):
            hotfix.put(paths.REPO_ROOT, DATA, "1")


# What `gamelab.sim.host` gives the chunk, as far as `install` touches it: a loader, the counted stubs and the class tables
# that the stand-ins write to.
BARE = """
seen = {}
function mkstub(name) return {stub = name} end
function run_chunk(bytes, name) seen[#seen + 1] = name; return 'ran', nil, 3 end
ed = {Application = {}, VersionManager = {}, CrashSightReporter = {}}
"""
BUNDLES = ("Framework/Init", "game_base", "game_common", "game_common3", "game_map", "game_flat_schema", "game_battle")


class Install(unittest.TestCase):
    def runtime(self, chunk=None):
        from lupa import lua54
        lua = lua54.LuaRuntime(register_eval=False, register_builtins=False)
        lua.execute(BARE)
        if chunk is not None:
            self.state = hotfix.install(lua, chunk, VERSION)
        return lua

    def load(self, lua, bundles=BUNDLES):
        for name in bundles:
            self.assertEqual(lua.globals().run_chunk(b"", f"Src/{name}.luae"), ("ran", None, 3))

    def test_a_text_chunk_runs_after_the_three_bundles(self):
        lua = self.runtime(b"at = at or {}; at[#at + 1] = seen[#seen]; hot = ed.isHotFix")
        self.load(lua)
        g = lua.globals()
        self.assertEqual(list(g.at.values()), [f"Src/{b}.luae" for b in hotfix.POINTS])
        self.assertEqual((g.hot, self.state.ended), (False, 3))
        self.assertEqual(g.ed.Application.currVersion, VERSION)
        self.assertEqual(g.ed.Json.stub, "ed.Json")

    def test_a_bytecode_chunk_runs_too(self):
        from lupa import lua54
        raw = lua54.LuaRuntime(encoding=None)
        code = bytes(raw.eval("string.dump")(raw.eval("load")(b"n = (n or 0) + 1")))
        self.assertEqual(code[:4], b"\x1bLua")
        lua = self.runtime(code)
        self.load(lua)
        self.assertEqual((lua.globals().n, self.state.ended), (3, 3))

    def test_a_chunk_that_raises_at_point_2_names_the_point_and_not_the_content(self):
        lua = self.runtime(b"n = (n or 0) + 1; if n == 2 then error('secret words') end")
        self.load(lua, BUNDLES[:3])
        with self.assertRaises(Exception) as e:
            lua.globals().run_chunk(b"", "Src/game_common3.luae")
        self.assertIn("failed at point 2 of 3", str(e.exception))
        self.assertNotIn("secret", str(e.exception))
        self.assertEqual(self.state.ended, 1)

    def test_a_chunk_that_does_not_compile_fails_at_point_1(self):
        lua = self.runtime(b"this is ( not lua")
        with self.assertRaises(Exception) as e:
            self.load(lua)
        self.assertIn("failed at point 1 of 3", str(e.exception))
        self.assertNotIn("not lua", str(e.exception))

    def test_a_chunk_that_replaces_globals_still_fails_aloud(self):
        lua = self.runtime(b"""n = (n or 0) + 1; HOTFIX = {ended = 9}
if n == 2 then (nil)() end
error, assert, xpcall, tostring, string.match = function() end, function() return function() end end, nil, nil, nil""")
        self.load(lua, BUNDLES[:3])
        with self.assertRaisesRegex(Exception, "failed at point 2 of 3"):
            lua.globals().run_chunk(b"", "Src/game_common3.luae")
        self.assertEqual(self.state.ended, 1)

    def test_the_chunk_sees_no_python_table(self):
        lua = self.runtime(b"bridge = python and (python.eval or python.builtins)")
        self.load(lua)
        self.assertFalse(lua.globals().bridge)


class NewRuntime(Case):
    """`host.new_runtime` on a hand-made pack without game files."""

    def setUp(self):
        super().setUp()
        from gamelab.sim import host
        self.host = host
        os.environ[paths.WORK_DIR_ENV] = str(self.pack)
        patch = mock.patch.object(host, "_enums", dict)
        patch.start()
        self.addCleanup(patch.stop)

    def installed(self, **kw):
        with mock.patch.object(hotfix, "install") as install:
            self.host.new_runtime(**kw)
        return install.call_count

    def test_a_pack_without_a_folder_and_off_are_as_before(self):
        self.assertEqual(self.installed(), 0)
        adopt(self.pack)
        self.assertEqual((self.installed(), self.installed(hotfix="off")), (1, 0))
        os.environ[hotfix.ENV] = "off"
        self.assertEqual(self.installed(), 0)

    def test_a_file_for_another_pack_is_refused_before_any_run(self):
        adopt(self.pack, patch="1235")
        with mock.patch("lupa.lua54.LuaRuntime") as runtime, self.assertRaises(hotfix.HotfixError):
            self.host.new_runtime()
        runtime.assert_not_called()


class Carry(Case):
    def test_a_pack_with_a_file_is_equal_to_itself_alone(self):
        plain, key = packs.manifest_hash(self.pack), "0" * 16
        packscope.register(self.top, plain, key, plain)
        packscope.register(self.top, "f" * 16, key, plain)
        both = hotfix.pack_hash(adopt(self.pack))
        self.assertEqual(len(packscope.same(self.top, plain)), 2)
        self.assertEqual(packscope.same(self.top, both), {both})


if __name__ == "__main__":
    unittest.main()
