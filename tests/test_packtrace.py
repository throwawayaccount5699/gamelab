"""SIM-20: `tools.packtrace` records what the engine opens. Synthetic: a plain lupa runtime and a temporary pack."""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.sim import host
from tests import test_lineup_history
from tools import history, history_replay, lineup, packtrace

try:
    from lupa import lua54
except ImportError:
    lua54 = None

SEARCHER = """
DECODED = ...
table.insert(package.searchers, 2, function(name)
  local path = DECODED .. '/' .. name:gsub('%.', '/') .. '.luae'
  local f = io.open(path, 'rb'); if not f then return nil end
  local fn = load(f:read('a')); f:close()
  return fn, path
end)
"""
FILES = {"Src/game_base.luae": "", "Pb/igame.pbe": "", "Config/A.luae": "return 7", "Config/B.luae": "return 8",
         "Src/UI/View.luae": "return 9"}


def plain_runtime(miss_cache=None, hotfix=None):
    """A runtime with the host's pack searcher and nothing else of the host."""
    lua = lua54.LuaRuntime()
    lua.execute("return function(...) " + SEARCHER + " end")(str(host.igame_dir()))
    return lua


@unittest.skipIf(lua54 is None, "lupa is not installed")
class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.work = self.top / "work"
        for name, text in FILES.items():
            p = self.work / "igame" / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        entries = list(FILES) + [f"Src/{b}.luae" for b in host.BUNDLES if b != "game_base"]
        (self.work / "igame" / "manifest.json").write_text(
            json.dumps({"entries": [{"name": n, "sha256": "0"} for n in entries]}), encoding="utf-8")
        for patch in (mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}),
                      mock.patch.object(host, "new_runtime", plain_runtime),
                      mock.patch.object(host, "load", self.load)):
            patch.start()
            self.addCleanup(patch.stop)
        self.entries = set(entries)
        self.start = "require('Config.A')"

    def load(self, lua, **kw):
        lua.execute(self.start)

    def traced(self, code):
        """The Trace of one runtime that runs `code`."""
        with packtrace.recording() as trace:
            host.new_runtime().execute(code)
        return trace


class Recorder(Case):
    def test_a_path_read_twice_is_there_once(self):
        t = self.traced("for _ = 1, 2 do io.open(DECODED .. '/Config/A.luae'):close() end require('Config.A')")
        self.assertEqual(t.paths(), {"Config/A.luae": True})

    def test_a_probe_pair_keeps_the_absent_path(self):
        t = self.traced("assert(not io.open(DECODED .. '/Config/A.lua')); io.open(DECODED .. '/Config/A.luae'):close()")
        self.assertEqual(t.paths(), {"Config/A.lua": False, "Config/A.luae": True})
        self.assertFalse(any(t.problems(self.entries).values()))

    def test_open_behaves_as_before(self):
        self.traced("""
            local f, e, n = io.open(DECODED .. '/none', 'rb'); assert(f == nil and e:find('none') and n == 2)
            assert(not pcall(io.open, DECODED, 'bad mode'))
            f = io.open(DECODED .. '/Config/A.luae', 'rb'); assert(f:read('a') == 'return 7'); f:close()
            assert(require('Config.A') == 7 and package.loaded['Config.A'] == 7)""")

    def test_a_path_outside_the_pack(self):
        (self.top / "x.txt").write_text("x", encoding="utf-8")
        t = self.traced("io.open(DECODED .. '/../../x.txt'):close(); io.open(DECODED .. 'other/a')")
        self.assertEqual(t.problems(self.entries)["outside"],
                         sorted([str(self.top / "x.txt"), str(self.work / "igameother" / "a")]))

    def test_a_found_file_the_manifest_does_not_list(self):
        (self.work / "igame" / "Config" / "New.luae").write_text("return 1", encoding="utf-8")
        t = self.traced("require('Config.New')")
        self.assertEqual(t.problems(self.entries)["outside"], ["Config/New.luae"])

    def test_a_left_out_path_opened_or_probed(self):
        t = self.traced("require('Src.UI.View'); io.open(DECODED .. '/Src/UI/None.lua')")
        self.assertEqual(t.problems(self.entries),
                         {"left_out": ["Src/UI/None.lua", "Src/UI/View.luae"], "outside": [], "others": []})

    def test_every_other_loader(self):
        for code, name in (("loadfile(DECODED .. '/Config/A.luae')", "loadfile"),
                           ("dofile(DECODED .. '/Config/A.luae')", "dofile"),
                           ("for _ in io.lines(DECODED .. '/Config/A.luae') do end", "io.lines"),
                           ("io.input(DECODED .. '/Config/A.luae')", "io.input"),
                           ("pcall(package.loadlib, 'none', '*')", "package.loadlib"),
                           ("package.path = DECODED .. '/?.luae'; table.remove(package.searchers, 2); "
                            "require('Config/B')", "require Config/B"),
                           ("table.insert(package.searchers, function() return function() end end); require('made')",
                            "changed searchers"),
                           ("package.searchers = {function() return function() end end}; require('made')",
                            "changed searchers")):
            self.assertIn(name, self.traced(code).problems(self.entries)["others"], code)

    def test_luas_own_path_searcher_is_another_loader(self):
        t = self.traced("package.path = DECODED .. '/Config/?.luae'; require('B')")
        self.assertEqual(t.problems(self.entries)["others"], ["require B"])

    def test_preload_and_the_pack_searcher_are_not_other_loaders(self):
        t = self.traced("package.preload.made = function() return 1 end; require('made'); require('Config.A'); "
                        "assert(not pcall(require, 'Config.None'))")
        self.assertEqual(t.problems(self.entries)["others"], [])
        self.assertEqual(t.paths(), {"Config/A.luae": True, "Config/None.luae": False})

    def test_phases_are_kept_apart(self):
        with packtrace.recording() as t:
            lua = host.new_runtime()
            lua.execute("require('Config.A')")
            t.phase = "x"
            lua.execute("require('Config.B'); loadfile('')")
        self.assertEqual((t.paths(packtrace.START), t.paths("x")), ({"Config/A.luae": True}, {"Config/B.luae": True}))
        self.assertEqual(t.problems(self.entries, packtrace.START)["others"], [])
        self.assertEqual(t.problems(self.entries, "x")["others"], ["loadfile"])

    def test_the_patch_is_gone_after_an_exception(self):
        with self.assertRaises(KeyError), packtrace.recording():
            self.assertIsNot(host.new_runtime, plain_runtime)
            raise KeyError
        self.assertIs(host.new_runtime, plain_runtime)


class AfterAHostError(test_lineup_history.Base):
    @unittest.skipIf(lua54 is None, "lupa is not installed")
    def test_the_next_runtime_still_records(self):
        """`lineup._play` catches the error of a battle and starts a new runtime through the host module."""
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": self._tmp.name}), \
                mock.patch.object(host, "new_runtime", plain_runtime), \
                mock.patch.object(host, "load", lambda lua: lua.execute("io.open(DECODED .. '/Config/After.luae')")), \
                mock.patch.object(host, "run", side_effect=RuntimeError("engine broke")) as run, \
                packtrace.recording() as trace:
            lineup._W["host"] = host
            self.assertIsNone(lineup._play(self.task())[3])
            self.assertTrue(run.called)
        self.assertEqual(trace.paths(), {"Config/After.luae": False})


class Scan(Case):
    """`scan_here` with a store of made-up rows and a replay that opens files."""

    def setUp(self):
        super().setUp()
        self.play, self.kind = "require('Config.B'); require('Config.A')", "same"
        self.out, self.db = self.top / "out" / "scan.json", self.top / "battles.db"
        patch = mock.patch.object(history_replay, "replay", self.replay)
        patch.start()
        self.addCleanup(patch.stop)

    def replay(self, store, rows):
        for _ in rows:
            host.new_runtime().execute(self.play)
        return [(r, self.kind, None, {}) for r in rows]

    def store(self, n):
        cols = history_replay._COLS.split(", ") + ["engine_digest"]
        db = sqlite3.connect(self.db)
        db.execute(f"CREATE TABLE battles ({', '.join(cols)})")
        pack, eng = lineup.pack_hash(), history.engine_digest()
        good = [{"battle_key": f"k{i}", "pack_hash": pack, "engine_digest": eng, "result": 1} for i in range(n)]
        for row in reversed(good + [{**good[0], "battle_key": "a", **other} for other in (
                {"pack_hash": "other"}, {"engine_digest": "other"}, {"result": None})]):
            db.execute(f"INSERT INTO battles VALUES ({', '.join('?' * len(cols))})", [row.get(c) for c in cols])
        db.commit()
        db.close()

    def scan(self, battles):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = packtrace.scan_here(self.db, battles, self.out)
        return code, out.getvalue(), json.loads(self.out.read_text(encoding="utf-8"))

    def test_start_up_and_battles(self):
        self.store(3)
        code, text, body = self.scan(2)
        self.assertEqual(code, 0, text)
        self.assertIn("start-up: 21 paths (found 21, absent 0)\nbattles: 2 of 2 equal to the stored outcome\n", text)
        self.assertTrue(text.endswith("left-out classes opened: 0; outside the pack: 0; other loaders: 0\n"), text)
        self.assertEqual(body["battles"]["found"], ["Config/B.luae"])  # Config/A was read at start-up

    def test_only_battles_of_this_pack_and_engine_with_a_result_by_key(self):
        self.store(3)
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        rows = packtrace.stored_battles(db, lineup.pack_hash(), history.engine_digest(), 9)
        self.assertEqual([r["battle_key"] for r in rows], ["k0", "k1", "k2"])

    def test_more_battles_asked_than_stored(self):
        self.store(2)
        code, text, _ = self.scan(5)
        self.assertEqual(code, 0)
        self.assertIn("battles: 2 of 2 equal to the stored outcome (5 asked, 2 stored for this pack and engine)", text)

    def test_no_battles_asked(self):
        self.store(2)
        code, text, body = self.scan(0)
        self.assertEqual((code, body["battles"]["played"], body["battles"]["found"]), (0, 0, []))
        self.assertIn("start-up only", text)

    def test_no_store(self):
        code, text, _ = self.scan(5)
        self.assertEqual(code, 0)
        self.assertIn("no history store, start-up only", text)
        self.assertFalse(self.db.exists())

    def test_a_battle_that_differs_fails(self):
        self.store(2)
        self.kind = "differ"
        code, text, _ = self.scan(2)
        self.assertEqual(code, 1)
        self.assertIn("battles: 0 of 2 equal", text)
        self.assertIn("not equal: differ 2", text)

    def test_each_problem_fails_and_prints_no_entry_name(self):
        self.store(1)
        for play, line in (("require('Src.UI.View')", "left-out classes opened: 1; outside the pack: 0; other loaders: 0"),
                           ("io.open('/none/made')", "left-out classes opened: 0; outside the pack: 1; other loaders: 0"),
                           ("pcall(dofile, '')", "left-out classes opened: 0; outside the pack: 0; other loaders: 1")):
            self.play = play
            code, text, _ = self.scan(1)
            self.assertEqual(code, 1, play)
            self.assertIn(line, text)
            self.assertNotIn("View", text)
        self.play = "require('Src.UI.View')"
        self.assertIn("classes opened: Src/UI/ 1\n", self.scan(1)[1])

    def test_two_scans_give_the_same_bytes(self):
        self.store(3)
        self.scan(3)
        first = self.out.read_bytes()
        self.scan(3)
        self.assertEqual(self.out.read_bytes(), first)

    def test_a_scan_with_fewer_battles_says_what_it_replaced(self):
        self.store(3)
        self.assertNotIn("replaced", self.scan(2)[1])
        self.assertNotIn("replaced", self.scan(3)[1])
        self.assertNotIn("replaced", self.scan(3)[1])
        code, text, body = self.scan(1)
        self.assertEqual((code, body["battles"]["played"]), (0, 1))
        self.assertIn("this scan replaced a fuller one: 3 battles before, 1 now\n", text)
        self.out.write_text("not json", encoding="utf-8")
        self.assertNotIn("replaced", self.scan(1)[1])


class Command(Case):
    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = packtrace.main(list(argv))
        return code, err.getvalue()

    def test_a_folder_with_no_decoded_pack(self):
        code, err = self.main("scan", "--pack", str(self.top / "empty"))
        self.assertEqual(code, 3)
        self.assertIn(str(self.top / "empty"), err)

    def test_a_pack_without_its_manifest(self):
        (self.work / "igame" / "manifest.json").unlink()
        self.assertEqual(self.main("scan", "--pack", str(self.work))[0], 3)

    def test_the_child_runs_on_the_pack_and_its_exit_code_is_kept(self):
        other = self.top / "other"
        other.mkdir()
        want = packtrace.scan_path(lineup.pack_hash(), other)
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(other)}), \
                mock.patch.object(packtrace.subprocess, "run", return_value=mock.Mock(returncode=1)) as run:
            code, _ = self.main("scan", "--pack", str(self.work), "--battles", "4", "--dir", str(self.top))
        self.assertEqual(code, 1)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[3:], ["here", "--store", str(self.top / "battles.db"), "--battles", "4", "--out", str(want)])
        self.assertEqual(run.call_args.kwargs["env"]["GAMELAB_WORK_DIR"], str(self.work))

    def test_a_negative_count_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as e:
            self.main("scan", "--pack", str(self.work), "--battles", "-1")
        self.assertEqual(e.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
