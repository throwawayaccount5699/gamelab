"""tools.autoplay's guard: --online only with isolation off, otherwise only while isolated."""
import contextlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.paths import REPO_ROOT, work_dir
from tools import autoplay, autoplay_nav, capture_run, macro, srv_run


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


# Nothing here spends: the two keys whose default is true are off, every other key keeps the model's default.
SAFE_TOML = '[Dailies]\n"Mystical House" = false\n"Buy Discount Affinity" = false\n'


class ConfigDir(unittest.TestCase):
    """--config-dir replaces WORK/adbautoplayer/config; nothing here reaches a device."""

    def run_main(self, argv, resource):
        calls = []
        emu = mock.Mock(SERIAL="127.0.0.1:16384")
        with mock.patch.object(autoplay, "work_dir", lambda *_: resource), \
                mock.patch.object(autoplay, "interpreter", lambda: "py"), \
                mock.patch.object(autoplay, "look", lambda *_: 0), \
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
            for folder in (res / "config", Path(c)):
                (folder / "AFKJourney.toml").write_text(SAFE_TOML, encoding="utf-8")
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
            (Path(c) / "AFKJourney.toml").write_text(SAFE_TOML, encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                self.run_main(["Arena", "--online", "--config-dir", c], res)
            self.assertIn("tools.emu checks", str(cm.exception))


class Spending(unittest.TestCase):
    """ENV-10: settings that can spend. Synthetic files, no device."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.res = Path(tmp.name) / "adbautoplayer"
        self.config = self.res / "config"
        (self.res / "games" / "afk_journey" / "templates").mkdir(parents=True)
        self.config.mkdir()
        (self.config / "ADB.toml").write_text(Target.GOOD, encoding="utf-8")

    def write(self, text):
        (self.config / "AFKJourney.toml").write_text(text, encoding="utf-8")

    def run_main(self, *argv, isolated=False):
        """(exit code, output, the adb connects and child processes in order)."""
        events, out = [], io.StringIO()
        emu = mock.Mock(SERIAL="127.0.0.1:16384")
        emu.connect.side_effect = lambda: events.append("adb")
        emu.isolated.return_value = isolated
        with mock.patch.object(autoplay, "work_dir", lambda *_: self.res), \
                mock.patch.object(autoplay, "interpreter", lambda: "py"), \
                mock.patch.object(autoplay, "look", lambda *_: events.append("look") or 0), \
                mock.patch.dict("sys.modules", {"tools.emu": emu}), mock.patch("tools.emu", emu, create=True), \
                mock.patch.object(autoplay.subprocess, "call", lambda argv, env=None: events.append("run") or 0), \
                contextlib.redirect_stdout(out):
            code = autoplay.main(list(argv))
        return code, out.getvalue(), events

    def check(self, text):
        self.write(text)
        code, out, events = self.run_main("--check-settings")
        self.assertEqual(events, [])
        return code, out

    def refused(self, text, *words):
        """The file cannot be judged: 2 from the check, and 2 from an online command before the tool's first adb
        command."""
        code, out = self.check(text)
        self.assertEqual(code, 2, out)
        for word in words:
            self.assertIn(word, out)
        code, _, events = self.run_main("Arena", "--online")
        self.assertEqual((code, events), (2, []))

    def test_nothing_can_spend(self):
        code, out = self.check(SAFE_TOML)
        self.assertEqual((code, out), (0, f"settings that can spend: 0 of {len(autoplay.SPENDS)} keys\n"
                                          f"{autoplay.NOT_COVERED}\n"))
        self.assertIn("commands that spend without a setting", autoplay.NOT_COVERED)
        code, _, events = self.run_main("Arena", "--online")
        self.assertEqual((code, events), (0, ["adb", "look", "run"]))

    def test_absent_keys_take_the_models_default(self):
        for text in ("", "[Dailies]\n"):
            code, out = self.check(text)
            self.assertEqual(code, 1)
            self.assertIn("Mystical House = true (default, not in the file)", out)
            self.assertIn("Buy Discount Affinity = true (default, not in the file)", out)
            self.assertIn("can spend: 2 of", out)
            self.assertNotIn(autoplay.NOT_COVERED, out)

    def test_every_spending_switch_alone(self):
        for section, key in autoplay.SPENDS:
            if key in ("Task List", "Essence Buy Count"):
                continue
            line = f'"{key}" = true\n'
            text = SAFE_TOML.replace(f'"{key}" = false\n', "") + line if section == "Dailies" else \
                f'{SAFE_TOML}["{section}"]\n{line}'
            with self.subTest(section=section, key=key):
                code, out = self.check(text)
                self.assertEqual(code, 1, out)
                self.assertIn(f"[{section}] {key} = true", out)
                code, out, events = self.run_main("AFKStages", "--online")
                self.assertEqual((code, events), (2, []))
                self.assertIn("refused: AFKStages --online", out)

    def test_essence_buy_count(self):
        self.assertEqual(self.check(SAFE_TOML + '"Essence Buy Count" = 4\n')[0], 0)  # read only when buying is on
        code, out = self.check(SAFE_TOML + '"Buy Temporal Essences" = true\n"Essence Buy Count" = 4\n')
        self.assertEqual(code, 1)
        self.assertIn("Essence Buy Count = 4", out)
        self.assertIn("can spend: 2 of", out)

    def test_nav_online_is_checked_too(self):
        self.write("")
        self.assertEqual(self.run_main("nav", "battle_modes_screen", "--online")[::2], (2, []))

    def test_file_missing(self):
        code, out, events = self.run_main("--check-settings")
        self.assertEqual((code, events), (2, []))
        self.assertIn("cannot read", out)
        self.assertEqual(self.run_main("Arena", "--online")[::2], (2, []))

    def test_not_toml(self):
        self.refused("[Dailies\n", "cannot read")

    def test_key_or_section_of_the_file_that_is_not_known(self):
        self.refused(SAFE_TOML + '"Buy Everything" = false\n', "'Buy Everything' is not a key")
        self.refused(SAFE_TOML + "emporium = false\n", "'emporium' is not a key")  # the model takes field names too
        self.refused(SAFE_TOML + "[dailies]\n", "[dailies] is not a section")
        self.refused("Dailies = 1\n", "[Dailies] is not a table")

    def test_wrong_type(self):
        for key, value in (("Mystical House", '"false"'), ("Mystical House", "0"), ("Single Pull", "[]"),
                           ("Essence Buy Count", "true"), ("Essence Buy Count", "0"), ("Essence Buy Count", "1.0")):
            with self.subTest(key=key, value=value):
                self.refused(f'[Dailies]\n"{key}" = {value}\n', f"[Dailies] {key!r}", "is not a value the model takes")
        # a key that does not spend: AdbAutoPlayer would drop the whole file and take its defaults
        self.refused(SAFE_TOML + '[General]\n"Assist Limit" = 0\n', "'Assist Limit' = 0")
        self.refused(SAFE_TOML + '[General]\n"Exclude Heroes" = ["Nobody"]\n', "'Exclude Heroes'")
        self.refused(SAFE_TOML + '["Custom Routine 1"]\n"Task List" = [{ repeat = true }]\n', "'Task List'")

    def test_key_of_the_model_that_the_table_lacks(self):
        with tempfile.TemporaryDirectory() as d:
            for name in autoplay.MODEL_FILES:
                (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(autoplay.AAP / name, Path(d) / name)
            settings = Path(d) / autoplay.MODEL_FILES[0]
            text = settings.read_text(encoding="utf-8")
            line = '    single_pull: bool = Field(default=False, alias="Single Pull")\n'
            self.assertIn(line, text)
            self.write(SAFE_TOML)
            for new, word in ((line + '    ten_pull: bool = Field(default=False, alias="Ten Pull")\n',
                               "[Dailies] 'Ten Pull' of AdbAutoPlayer's model is not classified"),
                              ("", "'Single Pull' is classified in tools/autoplay.py but not in"),
                              (line.replace("default=False", "default_factory=lambda: True"), "cannot read"),
                              (line.replace("bool", "Unknown"), "cannot read")):
                settings.write_text(text.replace(line, new), encoding="utf-8")
                with self.subTest(word=word), self.assertRaises(autoplay.SettingsProblem) as cm:
                    autoplay.spending(self.config, package=d)
                self.assertIn(word, str(cm.exception))
        self.refusal_without_model()

    def refusal_without_model(self):
        with mock.patch.object(autoplay, "read_model", side_effect=autoplay.SettingsProblem("no model")):
            self.assertEqual(self.run_main("Arena", "--online")[::2], (2, []))

    def test_custom_routine(self):
        def routine(task, more=""):
            return f'{SAFE_TOML}{more}["Custom Routine 2"]\n"Task List" = [{task}]\n'
        named = '{ name = "Season AFK Stages", repeat = true }'
        self.assertEqual(self.check(routine(named))[0], 0)
        code, out = self.check(routine(named, '["AFK Stages"]\n"Spend Gold" = true\n'))
        self.assertEqual(code, 1)
        self.assertIn("[Custom Routine 2] Task List = runs Season AFK Stages", out)
        self.assertIn("can spend: 2 of", out)
        self.assertEqual(self.run_main("AFKJCustomRoutine2", "--online")[::2], (2, []))
        code, out = self.check(routine('"Level Up All Heroes"'))  # spends by itself; the old plain-string form
        self.assertEqual(code, 1)
        self.assertIn("runs Level Up All Heroes", out)
        self.refused(routine('"Buy Everything"'), "task 'Buy Everything' is not classified")

    def test_config_dir_inside_the_repository(self):
        with tempfile.TemporaryDirectory(dir=REPO_ROOT / "tests") as d:
            (Path(d) / "ADB.toml").write_text(Target.GOOD, encoding="utf-8")
            (Path(d) / "AFKJourney.toml").write_text(SAFE_TOML, encoding="utf-8")
            for argv in (("--check-settings",), ("Arena", "--online")):
                code, out, events = self.run_main(*argv, "--config-dir", d)
                self.assertEqual((code, events), (2, []))
                self.assertIn("inside the source tree", out)

    def test_offline_prints_and_runs(self):
        for text, line in (("", "settings that can spend: 2 of"), ("[Dailies\n", "settings that can spend: unknown")):
            self.write(text)
            code, out, events = self.run_main("Dailies", isolated=True)
            self.assertEqual((code, events), (0, ["adb", "run"]))
            self.assertIn(line, out)

    def test_the_tables_match_the_vendored_source(self):
        games = autoplay.AAP / "games" / "afk_journey"
        fields = {"Mystical House": "emporium", "Single Pull": "single_pull", "Task List": "_get_custom_routine_settings",
                  "Buy Discount Affinity": "buy_discount_affinity", "Buy All Affinity": "buy_all_affinity",
                  "Buy Temporal Essences": "buy_essences", "Essence Buy Count": "essence_buy_count"}
        for (section, key), where in autoplay.SPENDS.items():
            name, line = where.split(":")
            text = (games / name).read_text(encoding="utf-8").splitlines()[int(line) - 1]
            with self.subTest(section=section, key=key):
                self.assertIn(fields.get(key, "spend_gold"), text if key != "Task List" else
                              "\n".join((games / name).read_text(encoding="utf-8").splitlines()[int(line) - 1:]))
        choice = re.compile(r'@register_custom_routine_choice\(\s*(?:label=)?"([^"]+)"')
        found = {m for f in games.rglob("*.py") for m in choice.findall(f.read_text(encoding="utf-8"))}
        self.assertEqual(found, set(autoplay.TASKS))

    def test_real_model_agrees(self):
        """The `ast` reading against pydantic's own (AdbAutoPlayer's interpreter; skipped without it)."""
        py = RealClassRoute.interpreter(self)
        script = ("import json, sys\nfrom pathlib import Path\n"
                  "from adb_auto_player.games.afk_journey.settings import Settings\n"
                  "from adb_auto_player.games.afk_journey.heroes import HeroesEnum\n"
                  "s, out = Settings.from_toml(Path(sys.argv[1])), {}\n"
                  "for name, f in type(s).model_fields.items():\n"
                  "    part = getattr(s, name)\n"
                  "    out[f.alias] = {g.alias or n: getattr(part, n) for n, g in type(part).model_fields.items()}\n"
                  "print(json.dumps([out, [str(h) for h in HeroesEnum]]))\n")
        env = {**os.environ, "PYTHONPATH": str(autoplay.REPO / "third_party"), "PYTHONNOUSERSITE": "1",
               "PYTHONDONTWRITEBYTECODE": "1"}

        def real(text):
            self.write(text)
            run = subprocess.run([py, "-c", script, str(self.config / "AFKJourney.toml")],
                                 env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr[-2000:])
            return json.loads(run.stdout.strip().splitlines()[-1])

        model = autoplay.read_model()
        defaults, heroes = real("")
        self.assertEqual({s: set(k) for s, k in defaults.items()}, {s: set(k) for s, k in model.items()})
        for section, keys in model.items():
            for key, (kind, default) in keys.items():
                if kind[0] != "list":
                    self.assertEqual(defaults[section][key], default, (section, key))
        self.assertEqual(tuple(heroes), model["General"]["Exclude Heroes"][0][1][1])
        self.assertTrue(real('["Union Campaign"]\nspend_gold = true\n')[0]["Union Campaign"]["spend_gold"])
        # one bad value anywhere brings the defaults back, the buying ones included
        self.assertTrue(real(SAFE_TOML + '[General]\n"Assist Limit" = 0\n')[0]["Dailies"]["Mystical House"])
        self.assertFalse(real(SAFE_TOML)[0]["Dailies"]["Mystical House"])

    def test_real_folder_can_be_judged(self):
        config = work_dir("adbautoplayer") / "config"
        if not (config / "AFKJourney.toml").is_file():
            self.skipTest("no AdbAutoPlayer settings in the work folder")
        autoplay.spending(config)  # raises when a key is unknown; how many are set is the maintainer's choice


def png(width, height):
    """The start of a PNG file, as far as its size: all that is read of it here."""
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s2I", 13, b"IHDR", width, height)


class Look(unittest.TestCase):
    """ENV-10: the look at the screen before an online command. A made-up screenshot, a stand-in matcher, no device."""

    def setUp(self):
        from PIL import Image
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.config = self.work / "adbautoplayer" / "config"
        self.templates = self.work / "adbautoplayer" / "games" / "afk_journey" / "templates"
        self.config.mkdir(parents=True)
        (self.config / "ADB.toml").write_text(Target.GOOD, encoding="utf-8")
        (self.config / "AFKJourney.toml").write_text(SAFE_TOML, encoding="utf-8")
        for name in ("navigation/confirm", "navigation/confirm_text", "confirm_text"):
            path = self.templates / (name + ".png")
            path.parent.mkdir(parents=True, exist_ok=True)
            image = Image.new("RGB", (4, 4))
            image.putpixel((1, 1), (255, 0, 0))
            image.save(path)
        self.events, self.shows, self.size = [], (), (1080, 1920)
        self.shot_fails, self.matcher_fails = None, None
        test = self

        class Matcher:
            def __init__(self, templates, python):
                test.assertEqual((templates, python), (test.templates, "py"))
                if test.matcher_fails == "start":
                    raise macro.MatcherError("the matcher child ended (exit 1)")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def find(self, path, screens):
                test.assertEqual({s.name for s in screens},
                                 {"navigation/confirm", "navigation/confirm_text", "confirm_text"})
                test.assertTrue(all(s.threshold == 0.7 and s.region is None for s in screens))
                if test.matcher_fails == "find":
                    raise macro.MatcherError("the matcher child gave no answer in 60 s")
                return test.size, {name: (1, 2) for name in test.shows}

        def screencap():
            self.events.append("shot")
            if self.shot_fails:
                raise self.shot_fails
            return png(*self.size)

        self.emu = mock.Mock(SERIAL="127.0.0.1:16384")
        self.emu.connect.side_effect = lambda: self.events.append("adb")
        self.emu.isolated.return_value = False
        for patch in (mock.patch.object(autoplay, "work_dir", lambda sub=None: self.work / sub if sub else self.work),
                      mock.patch.object(autoplay, "interpreter", lambda: "py"),
                      mock.patch.dict("sys.modules", {"tools.emu": self.emu}),
                      mock.patch("tools.emu", self.emu, create=True),
                      mock.patch.object(macro.emu, "screencap", screencap),
                      mock.patch.object(macro, "Matcher", Matcher),
                      mock.patch.object(autoplay.subprocess, "call", lambda argv, env=None: self.events.append("run") or 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_main(self, *argv):
        self.events.clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = autoplay.main(list(argv))
        return code, out.getvalue()

    def test_a_clean_screen_goes_ahead(self):
        for argv in (("Arena", "--online"), ("nav", "battle_modes_screen", "--online"), ("AFKJStartGame", "--online")):
            self.assertEqual(self.run_main(*argv)[0], 0)
            self.assertEqual(self.events, ["adb", "shot", "run"])

    def test_a_dialog_refuses_before_adbautoplayer_starts(self):
        for name in ("navigation/confirm", "navigation/confirm_text", "confirm_text"):
            for argv in (("Arena", "--online"), ("nav", "battle_modes_screen", "--online"),
                         ("AFKJStartGame", "--online")):
                with self.subTest(name=name, argv=argv):
                    self.shows = (name,)
                    code, out = self.run_main(*argv)
                    self.assertEqual((code, self.events), (21, ["adb", "shot"]))
                    self.assertIn(f"confirm button shows ({name})", out)
                    self.assertIn("close the dialog by hand", out)
                    shot = Path(re.search(r"screenshot: (\S+)", out)[1])
                    self.assertEqual(shot.read_bytes(), png(1080, 1920))

    def test_a_failed_screenshot_refuses(self):
        for error in (SystemExit("adb exec-out screencap -p failed: offline"), OSError("no adb")):
            self.shot_fails = error
            for command in ("Arena", "AFKJStartGame"):
                with self.subTest(error=error, command=command):
                    code, out = self.run_main(command, "--online")
                    self.assertEqual((code, self.events), (24, ["adb", "shot"]))
                    self.assertIn("cannot tell whether a dialog shows", out)

    def test_a_matcher_error_refuses(self):
        for self.matcher_fails, events in (("start", ["adb"]), ("find", ["adb", "shot"])):
            for command in ("Arena", "AFKJStartGame"):
                with self.subTest(at=self.matcher_fails, command=command):
                    code, out = self.run_main(command, "--online")
                    self.assertEqual((code, self.events), (24, events))
                    self.assertIn("the matcher child", out)

    def test_a_template_that_is_missing_refuses(self):
        (self.templates / "confirm_text.png").unlink()
        code, out = self.run_main("Arena", "--online")
        self.assertEqual((code, self.events), (24, ["adb"]))
        self.assertIn("unusable templates", out)

    def test_a_screen_of_another_size_refuses_all_but_the_start(self):
        self.size = (1920, 1080)
        code, out = self.run_main("Arena", "--online")
        self.assertEqual((code, self.events), (24, ["adb", "shot"]))
        self.assertIn("1920x1080", out)
        self.assertTrue(out.endswith("; start the game first: AFKJStartGame\n"), out)
        for self.matcher_fails in (None, "find"):       # the home screen: the game does not show
            self.assertEqual(self.run_main("AFKJStartGame", "--online")[0], 0)
            self.assertEqual(self.events, ["adb", "shot", "run"])

    def test_a_failed_screenshot_after_an_earlier_home_screen_still_refuses_the_start(self):
        self.size = (1920, 1080)
        self.assertEqual(self.run_main("AFKJStartGame", "--online")[0], 0)
        self.shot_fails = SystemExit("offline")
        self.assertEqual(self.run_main("AFKJStartGame", "--online")[0], 24)

    def test_offline_does_not_look(self):
        self.emu.isolated.return_value = True
        self.shows = ("navigation/confirm",)
        self.assertEqual(self.run_main("Arena")[0], 0)
        self.assertEqual(self.events, ["adb", "run"])

    def test_the_settings_come_before_the_look(self):
        (self.config / "AFKJourney.toml").write_text("", encoding="utf-8")
        self.shows = ("navigation/confirm",)
        self.assertEqual(self.run_main("Arena", "--online")[0], 2)
        self.assertEqual(self.events, [])

    def child(self, calls):
        """Stands in for `tools.srv_run.py`: `tools.autoplay` runs here, every other module does nothing."""
        def py(*args, timeout=None):
            calls.append(args)
            return autoplay.main(list(args[1:])) if args[0] == "tools.autoplay" else 0
        return py

    def test_capture_run_stops_at_the_step_that_is_refused(self):
        self.shows = ("navigation/confirm",)
        for step in ("Arena", "nav:battle_modes_screen"):
            calls, out = [], io.StringIO()
            with self.subTest(step=step), mock.patch.object(capture_run, "py", self.child(calls)), \
                    mock.patch.object(capture_run, "work_dir", lambda sub: self.work / sub), \
                    mock.patch.object(capture_run.subprocess, "run"), mock.patch.object(capture_run.signal, "signal"), \
                    mock.patch.object(capture_run, "gate_ids", return_value=set()), \
                    mock.patch.object(capture_run, "gate_dn_streams", return_value=[]), \
                    mock.patch("gamelab.server.codec.request_key", return_value=b""), contextlib.redirect_stdout(out):
                (self.work / "captures" / "streams").mkdir(parents=True, exist_ok=True)
                self.assertEqual(capture_run.main(["x", step, "tap:1,2"]), 1)
            self.assertIn(f"{step}: exit 21", out.getvalue())
            self.assertNotIn("run", self.events)
            self.assertNotIn(("tools.emu", "tap", "1", "2"), calls)
            self.assertEqual(calls[-1], ("tools.emu", "capture", "stop", "x"))

    def test_srv_runs_warm_start_is_refused(self):
        self.shows = ("navigation/confirm",)
        calls = []
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}), \
                mock.patch.object(srv_run, "py", self.child(calls)), mock.patch.object(srv_run.time, "sleep"), \
                mock.patch.object(srv_run, "wait_for_port"), mock.patch.object(srv_run, "port_in_use", lambda port: False), \
                mock.patch.object(srv_run.subprocess, "Popen"), mock.patch.object(srv_run.signal, "signal"), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            srv_run.main(["--routes", "a", "--no-replay"])
        self.assertIn("the warm start failed", str(cm.exception.code))
        self.assertNotIn("run", self.events)
        self.assertNotIn("tap", [call[1] for call in calls if call[0] == "tools.emu"])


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
