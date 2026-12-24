"""tools.autoplay's guard: --online only with isolation off, otherwise only while isolated."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import autoplay, autoplay_nav


class Guard(unittest.TestCase):
    def test_online(self):
        self.assertIsNone(autoplay.allowed("AFKJStartGame", online=True, isolated=False))
        self.assertIsNone(autoplay.allowed("Arena", online=True, isolated=False))  # maintainer decision 2026-12-02
        self.assertIn("isolation is on", autoplay.allowed("Arena", online=True, isolated=True))
        self.assertIn("isolation is on", autoplay.allowed("AFKJStartGame", online=True, isolated=True))

    def test_offline(self):
        self.assertIsNone(autoplay.allowed("Arena", online=False, isolated=True))
        self.assertIn("isolation is off", autoplay.allowed("Arena", online=False, isolated=False))

    def test_command_line(self):
        argv = autoplay.command_line("py", "Arena", "/w", "/w/config")
        self.assertEqual(argv[:3], ["py", "-m", "adb_auto_player.main_cli"])
        self.assertEqual(argv[-1], "Arena")
        self.assertIn("--resource-dir", argv)


class Interpreter(unittest.TestCase):
    """The variable, ~/Applications, /Applications, exit (ENV-7); the candidates are temporary files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.system, self.other = (Path(tmp.name) / n for n in ("home", "system", "other"))
        for p in (self.home, self.system, self.other):
            p.touch()
        self.enterContext(mock.patch.object(autoplay, "BUNDLED_PYTHON", (str(self.home), str(self.system))))
        self.enterContext(mock.patch.dict("os.environ"))
        os.environ.pop("GAMELAB_AUTOPLAY_PYTHON", None)

    def test_order(self):
        with mock.patch.dict("os.environ", {"GAMELAB_AUTOPLAY_PYTHON": str(self.other)}):
            self.assertEqual(autoplay.interpreter(), str(self.other))
        self.assertEqual(autoplay.interpreter(), str(self.home))
        self.home.unlink()
        self.assertEqual(autoplay.interpreter(), str(self.system))
        self.system.unlink()
        with self.assertRaisesRegex(SystemExit, "GAMELAB_AUTOPLAY_PYTHON"):
            autoplay.interpreter()

    def test_a_wrong_variable_does_not_fall_back(self):
        self.other.unlink()
        with mock.patch.dict("os.environ", {"GAMELAB_AUTOPLAY_PYTHON": str(self.other)}), \
                self.assertRaisesRegex(SystemExit, "GAMELAB_AUTOPLAY_PYTHON"):
            autoplay.interpreter()

    def test_candidates_are_the_two_applications_folders(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("autoplay_fresh", autoplay.__file__)
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        inner = "AdbAutoPlayer.app/Contents/Resources/bin/python3"
        self.assertEqual(fresh.BUNDLED_PYTHON, (str(Path.home() / "Applications" / inner),
                                                str(Path("/Applications") / inner)))


class Target(unittest.TestCase):
    """ADB.toml must drive the device tools.emu checked, with no fallback to another."""
    GOOD = ('[device]\nid = "127.0.0.1:16384"\n[advanced]\nauto_resolve_device = false\n'
            '[wireless_debugging]\nenabled = false\n')

    def check(self, text, env=None):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ADB.toml"
            path.write_text(text, encoding="utf-8")
            return autoplay.target_mismatch(path, "127.0.0.1:16384", server_port=5037, env=env or {})

    def test_same_device(self):
        self.assertIsNone(self.check(self.GOOD))

    def test_other_device(self):
        self.assertIn("tools.emu checks", self.check(self.GOOD.replace("16384", "5555")))

    def test_defaults_fail_closed(self):
        reason = self.check("")
        self.assertIn("[device] id", reason)
        self.assertIn("auto_resolve_device", reason)

    def test_fallbacks(self):
        self.assertIn("auto_resolve_device", self.check(self.GOOD.replace("auto_resolve_device = false",
                                                                          "auto_resolve_device = true")))
        self.assertIn("wireless", self.check(self.GOOD.replace("enabled = false", "enabled = true")))

    def test_remote_server(self):
        self.assertIn("adb_host", self.check(self.GOOD.replace("[advanced]\n", '[advanced]\nadb_host = "10.0.0.5"\n')))
        self.assertIn("adb_port", self.check(self.GOOD.replace("[advanced]\n", "[advanced]\nadb_port = 5038\n")))

    def test_server_overrides(self):
        for var in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS"):
            self.assertIn(var, self.check(self.GOOD, env={var: "tcp:10.0.0.5:5037"}))

    def test_missing_file(self):
        self.assertIn("cannot read", autoplay.target_mismatch("/nonexistent/ADB.toml", "127.0.0.1:16384"))


class ConfigDir(unittest.TestCase):
    """--config-dir replaces WORK/adbautoplayer/config; nothing here reaches a device."""

    def run_main(self, argv, resource):
        calls = []
        emu = mock.Mock(SERIAL="127.0.0.1:16384")
        with mock.patch.object(autoplay, "work_dir", lambda *_: resource), \
                mock.patch.object(autoplay, "interpreter", lambda: "py"), \
                mock.patch.dict("sys.modules", {"tools.emu": emu}), \
                mock.patch("tools.emu", emu, create=True), \
                mock.patch.object(autoplay.subprocess, "call", lambda argv, env=None: calls.append(argv) or 0):
            emu.isolated.return_value = False
            code = autoplay.main(argv)
        return code, calls

    def test_config_dir_used(self):
        good = Target.GOOD
        with tempfile.TemporaryDirectory() as r, tempfile.TemporaryDirectory() as c:
            res = Path(r)
            (res / "games" / "afk_journey" / "templates").mkdir(parents=True)
            (res / "config").mkdir()
            (res / "config" / "ADB.toml").write_text(good, encoding="utf-8")
            (Path(c) / "ADB.toml").write_text(good, encoding="utf-8")
            code, calls = self.run_main(["Arena", "--online", "--config-dir", c], res)
            self.assertEqual(code, 0)
            self.assertEqual(calls[0][calls[0].index("--app-config-dir") + 1], c)
            self.assertEqual(calls[0][calls[0].index("--resource-dir") + 1], str(res))
            code, calls = self.run_main(["Arena", "--online"], res)
            self.assertEqual(calls[0][calls[0].index("--app-config-dir") + 1], str(res / "config"))

    def test_config_dir_device_guard(self):
        with tempfile.TemporaryDirectory() as r, tempfile.TemporaryDirectory() as c:
            res = Path(r)
            (res / "games" / "afk_journey" / "templates").mkdir(parents=True)
            (Path(c) / "ADB.toml").write_text(Target.GOOD.replace("16384", "5555"), encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                self.run_main(["Arena", "--online", "--config-dir", c], res)
            self.assertIn("tools.emu checks", str(cm.exception))


class Unavailable(Exception):
    pass


class FakeGame:
    """A stand-in for the AFK Journey game object: records every call, taps nothing."""

    def __init__(self, unavailable=False, screen=object(), restart_at=None):
        self.calls, self.battle_state = [], mock.Mock(mode=None)
        self.unavailable, self.screen, self.restart_at = unavailable, screen, restart_at

    def _call(self, name, *args):
        self.calls.append(name)
        if self.restart_at == name:
            raise autoplay_nav.RestartRefused("restart")

    def navigate_to_afk_stages_screen(self):
        self._call("navigate")

    def check_stages_are_available(self):
        self._call("check")
        if self.unavailable:
            raise Unavailable()

    def _select_afk_stage(self):
        self._call("select")

    def _find_battle_screen(self, timeout, **kw):
        self._call("find", timeout)
        return self.screen

    def _start_battle(self):
        self._call("_start_battle")

    def _handle_battle_screen(self, *a):
        self._call("_handle_battle_screen")

    def tap(self, *a, **kw):
        self._call("tap")


class SeasonAfkPrepare(unittest.TestCase):
    def run_route(self, game):
        return autoplay_nav.season_afk_prepare(game, "SEASON", Unavailable)

    def test_destination_is_listed(self):
        self.assertIn("season_afk_prepare", autoplay_nav.DESTINATIONS)

    def test_found_exits_0_in_order_and_sets_season_mode(self):
        g = FakeGame()
        self.assertEqual(self.run_route(g), 0)
        self.assertEqual(g.calls, ["navigate", "check", "select", "find"])
        self.assertEqual(g.battle_state.mode, "SEASON")

    def test_never_starts_a_battle_or_taps(self):
        g = FakeGame()
        self.run_route(g)
        for name in ("_start_battle", "_handle_battle_screen", "tap"):
            self.assertNotIn(name, g.calls)

    def test_stages_not_available_exits_4_before_selecting(self):
        g = FakeGame(unavailable=True)
        self.assertEqual(self.run_route(g), 4)
        self.assertNotIn("select", g.calls)

    def test_screen_not_found_exits_5(self):
        self.assertEqual(self.run_route(FakeGame(screen=None)), 5)

    def test_restart_wanted_propagates_for_exit_3(self):
        with self.assertRaises(autoplay_nav.RestartRefused):
            self.run_route(FakeGame(restart_at="navigate"))
        self.assertEqual(autoplay_nav.NO_RESTART, 3)

    def test_the_route_source_never_names_the_battle_taps(self):
        import inspect
        src = inspect.getsource(autoplay_nav.season_afk_prepare)
        for name in ("_start_battle", "_handle_battle_screen", "1780"):
            self.assertNotIn(name, src.split('"""')[2])


REAL_ROUTE = r"""
import sys, types
sys.path.insert(0, sys.argv[1])
from tools import autoplay_nav
from adb_auto_player.exceptions import AutoPlayerWarningError
from adb_auto_player.games.afk_journey.battle_state import BattleState, Mode

Nav = autoplay_nav.nav_class()
taps = []


def fake(stages_available, screen):
    # the device primitives are replaced; the route's own methods (check_stages_are_available, _select_afk_stage) are
    # the real ones, so a method the class lacks fails here. The stages screen has Phantimal Challenge on the left
    # (the season stages) and Battle on the right.
    def find(self, template, **kw):
        return None if stages_available or "battle_large" not in str(template) else object()
    ns = dict(
        navigate_to_afk_stages_screen=lambda self: None,
        wait_for_template=lambda self, *a, **kw: types.SimpleNamespace(box=types.SimpleNamespace(
            center=types.SimpleNamespace(y=1600))),
        game_find_template_match=find, sleep_navigation=lambda self: None, min_timeout=1,
        tap=lambda self, point, **kw: taps.append(point),
        _find_battle_screen=lambda self, timeout, **kw: object() if screen else None)
    g = object.__new__(type("Fake", (Nav,), ns))
    g.battle_state = BattleState()
    return g


out = []
g = fake(True, True)
out.append(autoplay_nav.season_afk_prepare(g, Mode.SEASON_AFK_STAGES, AutoPlayerWarningError))
out.append(g.battle_state.mode == Mode.SEASON_AFK_STAGES)
out.append(g.battle_state.section_header is not None)
out.append([t.x for t in taps])
out.append(autoplay_nav.season_afk_prepare(fake(False, True), Mode.SEASON_AFK_STAGES, AutoPlayerWarningError))
out.append(autoplay_nav.season_afk_prepare(fake(True, False), Mode.SEASON_AFK_STAGES, AutoPlayerWarningError))
for name in ("check_stages_are_available", "_select_afk_stage", "_find_battle_screen", "navigate_to_afk_stages_screen"):
    out.append(hasattr(Nav, name))
print(repr(out))
"""


class RealClassRoute(unittest.TestCase):
    """The route against the vendored class list (needs AdbAutoPlayer's interpreter; skipped without it)."""

    def interpreter(self):
        try:
            return autoplay.interpreter()
        except SystemExit:
            self.skipTest("needs AdbAutoPlayer's interpreter")

    def test_route_on_the_real_classes(self):
        import os
        import subprocess
        py = self.interpreter()
        repo = Path(autoplay.REPO)
        env = {**os.environ, "PYTHONPATH": str(repo / "third_party"), "PYTHONNOUSERSITE": "1"}
        run = subprocess.run([py, "-c", REAL_ROUTE, str(repo)], env=env, capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        # found: 0, season mode set, a section header, the season button's x; unavailable: 4; no screen: 5; 4 methods
        self.assertEqual(run.stdout.strip().splitlines()[-1], "[0, True, True, [215], 4, 5, True, True, True, True]")

    def test_an_exception_on_the_way_exits_non_zero(self):
        import os
        import subprocess
        import tempfile
        py = self.interpreter()
        repo = Path(autoplay.REPO)
        script = (
            "import sys\nsys.path.insert(0, sys.argv[1])\nfrom tools import autoplay_nav\n"
            "class G:\n    def start_up(self, device_streaming=True): pass\n"
            "    def navigate_to_afk_stages_screen(self): raise AttributeError('boom')\n"
            "    battle_state = type('B', (), {})()\n"
            "autoplay_nav.nav_class = lambda: G\n"
            "print('CODE', autoplay_nav.main([sys.argv[2], sys.argv[2], 'season_afk_prepare']))\n")
        env = {**os.environ, "PYTHONPATH": str(repo / "third_party"), "PYTHONNOUSERSITE": "1"}
        with tempfile.TemporaryDirectory() as d:
            run = subprocess.run([py, "-c", script, str(repo), d], env=env,
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        self.assertIn("CODE 1", run.stdout)
        self.assertIn("AttributeError", run.stdout)


if __name__ == "__main__":
    unittest.main()
