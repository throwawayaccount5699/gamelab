"""gamelab/no_battle.py: no battle in the gate's part of this machine (ENV-12). The Lua runtimes are made up, and nothing
here plays a battle or needs game files."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEAD = """import os
import lupa.lua54 as lua54
from gamelab.sim import host
def runtime(battle="error('the battle was started')"):
    lua = lua54.LuaRuntime()
    lua.execute("ed = {BuildBattleSimulatorDataWithInputData = function() return 1, 2, 3, 4, 5, 6, {} end, "
                "RunBattleLogically = function() " + battle + " end}\\nLOGS = {}")
    return lua
def play(lua):
    return host.run(lua, {"data": {}, "input": {}})
"""


class NoBattleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.file = self.tmp / "battles.txt"

    def python(self, *argv, guard=True, **env):
        env = {**{k: v for k, v in os.environ.items() if k not in ("GAMELAB_NO_BATTLE", "PYTEST_CURRENT_TEST",
                                                                   "PYTEST_ADDOPTS")}, **env, "PYTHONPATH": str(ROOT)}
        if guard:
            env["GAMELAB_NO_BATTLE"] = str(self.file)
        return subprocess.run([sys.executable, *argv], cwd=self.tmp, env=env, capture_output=True, text=True, timeout=120)

    def refused(self):
        return self.file.read_text(encoding="utf-8").splitlines() if self.file.is_file() else []

    def test_a_test_that_plays_fails_and_is_named(self):
        (self.tmp / "test_x.py").write_text(HEAD + """
import subprocess, sys
def test_plays():
    play(runtime())
def test_by_a_child():
    code = open(__file__).read().split("import subprocess")[0] + "play(runtime())"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0
def test_catches_it():
    os.environ.pop("GAMELAB_NO_BATTLE", None)  # too late
    try:
        play(runtime())
    except RuntimeError:
        pass
def test_only_a_runtime():
    assert runtime().eval("1 + 1") == 2
""", encoding="utf-8")
        done = self.python("-m", "pytest", "-q", "-p", "no:cacheprovider", "test_x.py")
        self.assertIn("test_x.py::test_plays would play a battle on this machine: it belongs on the PC", done.stdout)
        self.assertNotIn("Lua: ", done.stdout)
        self.assertRegex(done.stdout, r"2 failed, 2 passed")
        self.assertEqual(self.refused(), ["test_x.py::test_plays", "test_x.py::test_by_a_child",
                                          "test_x.py::test_catches_it"])

    def test_without_the_variable_nothing_is_replaced(self):
        done = self.python("-c", HEAD + "play(runtime())", guard=False)
        self.assertIn("the battle was started", done.stderr)
        self.assertEqual(self.refused(), [])

    def test_a_first_tick_probe_is_let_through(self):
        for name in ("PROBE_ON", "HERO_PROBE_ON"):
            code = HEAD + f"lua = runtime()\nlua.execute('{name} = true')\nplay(lua)"
            self.assertIn("the battle was started", self.python("-c", code).stderr)
            self.assertEqual(self.refused(), [])
            done = self.python("-c", code.replace("= true", "= false"))
            self.assertIn("a process outside the tests would play a battle", done.stderr)
            self.assertEqual(self.refused(), ["a process outside the tests"])
            self.file.unlink()

    def test_the_host_has_one_way_to_play(self):
        """The guard replaces `run` only: no other Python code of the repository starts a battle in the engine."""
        found = {}
        for folder in ("gamelab", "tools", "scripts"):
            for path in (ROOT / folder).rglob("*.py"):
                lines = [x for x in path.read_text(encoding="utf-8").splitlines()
                         if re.search(r"(pcall\(|= *|return )ed\.RunBattleLogically\b", x)]
                if lines:
                    found[path.relative_to(ROOT).as_posix()] = len(lines)
        self.assertEqual(found, {"gamelab/sim/host.py": 1})


if __name__ == "__main__":
    unittest.main()
