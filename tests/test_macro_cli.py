"""ENV-4 part 3, steps 14b, 18, 20, 22, 12e and 21: `tools.macro run`, its guards and `--dry`; the matcher's waits; the
route file.

Nothing here reaches a device. The route walked is the committed `tools/macros/dream-hunt-replay.toml`; everything
else is made up in a temporary folder: the account names, uids and serials, the template images (drawn here with
Pillow), and a `World` that stands in for the client, the capture and the clock. The fakes sit where `tools.macro`
calls out: `tools.emu` (`screencap`, `adb`, `peek`, `capture_pid`, `isolated`, `game_uid`), the `Matcher`,
`tools.macro_stream.read` and `client_shown`, `tools.srv_run.py` (the navigation child), `tools.accounts.client_state`,
`tools.played` (`_pool_key`, `read_events`, `report`) and the clock. `tools.macro_stream.gate` and
`gamelab.macro.run` are the real ones.

Every refusal asserts that no tap, swipe, screenshot or navigation was recorded; the usage refusals and `--dry` run
with the world sealed, where any fake that is called fails the test, and so does any child process. After every run
`run_macro` checks that no line of stdout, stderr or `log.txt` names a device."""
import ast
import contextlib
import fcntl
import io
import json
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from PIL import Image

from gamelab import accounts as registry
from gamelab import macro as routes
from gamelab import paths
from tests import real_captures
from tools import accounts, autoplay, autoplay_nav, capture_coverage, emu, macro, macro_stream, played, srv_run

REPO = Path(macro.REPO)
ROUTE = "dream-hunt-replay"
ROUTE_FILE = Path(macro.ROUTES) / (ROUTE + ".toml")
U_ALPHA, U_BETA, U_GAMMA, U_NOBODY = 11111111, 22222222, 33333333, 44444444   # made up
S_ALPHA, S_BETA = "10.9.8.7:1111", "10.9.8.7:2222"                             # made up
PNG = emu.PNG_SIGNATURE + b"a made-up screenshot"
CD = 7                              # a made-up counter number
T0 = 20000 * 86400 * 1000 + 3600000  # a made-up reply time, ms
SIZE = (1080, 1920)
POINT = {"mode_card": (300, 400), "hunt_main": (630, 1770), "prepare_next": (850, 1790),
         "prepare_battle": (852, 1792)}
CLOSE = (540, 1770)                 # the route's own point of its last step
TAP_NAME = {POINT["mode_card"]: "card", POINT["hunt_main"]: "begin", POINT["prepare_next"]: "next",
            POINT["prepare_battle"]: "battle", CLOSE: "close"}
SHOWS = {"list_top": {"mode_list"}, "list": {"mode_list", "mode_card"}, "main": {"hunt_main"},
         "f1": {"prepare_next", "field_team", "field_1"}, "f2": {"prepare_next", "field_team", "field_2"},
         "f3": {"prepare_next", "field_team", "field_3"}, "f4": {"prepare_next", "field_team", "field_4"},
         "f5": {"prepare_battle", "field_team", "field_5"}, "result": {"battle_ended"},
         # the client's offer to buy an attempt, and its question before a battle with a team that is not full: what
         # the real matcher shows on a recorded dialog, and nothing else of the route. Any tap there fails the test
         "buy": {"confirm_dialog", "nav_confirm"}, "ask": {"confirm_dialog", "nav_confirm"}}
ADB_TOML = """\
[device]
id = "SERIAL"
[advanced]
auto_resolve_device = false
adb_host = "127.0.0.1"
adb_port = 5037
[wireless_debugging]
enabled = false
"""
REAL_CAPTURE_PID = emu.capture_pid
NAMES_A_DEVICE = re.compile(r"[\w.-]+:[0-9]|emulator-[0-9]")
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
HOT = "afk-work-hotupdate"          # the name of the hot-update pack's folder (gamelab.paths.hotupdate_work_dir)


class World:
    """A made-up client, capture and clock. `at` is the place the client is on; a tap the route may send moves it,
    any other tap fails the test. The picture follows at once, or `slow` seconds later; a tap before that counts for
    the place the client is on already, not for the picture. `calls` records every call of a fake, in order.
    It counts attempts as the real client does (READ IN CODE): only a panel reply sets the
    count the client holds (`model`), a battle lowers the server's (`left`) alone, and Begin Hunt with `model` 0 opens
    `buy`. With `incomplete` it asks before it starts the battle: the Battle tap opens `ask` and sends no battle."""

    def __init__(self, work):
        self.work = work
        self.sealed = False          # True: any fake that is called fails the test
        self.at = "list"
        self.t = 0.0                 # the clock, seconds
        self.calls = []
        self.looks = Counter()       # place -> looks made there
        self.hide = {}               # place -> screens that do not show there
        self.extra = {}              # place -> screens that show there too
        self.late = {}               # (place, screen) -> looks at the place before the screen shows
        self.gone = {}               # (place, screen) -> looks at the place after which the screen shows no more
        self.leads = {}              # place -> where the tap there leads instead; itself: the tap changes nothing
        self.slow = {}               # place -> seconds the picture stays on it after the tap there
        self.picture = None          # (place, time): the picture still shows that place until then
        self.size = SIZE
        self.logins, self.panels, self.battles, self.other_battles = [U_ALPHA], [], [], []
        self.order = 0
        self.card_ms = None          # the reply time of the panel reply the card tap brings; None: the clock's
        self.panel_on_close = "new"  # "new", or "old": a reply time before the battle's
        self.login_after = None      # (tap name, uid): a login of that uid shows up after that tap
        self.left, self.most = 3, 5  # the server's count of free attempts, and its maximum
        self.model = None            # the count the client holds: that of the newest panel reply
        self.shown = None            # what the client's rule answers: None is the count it is asked about, a tuple is
                                     # a rule that disagrees with the client, an exception is raised
        self.incomplete = False      # True: a team is not full
        self.state = "running"
        self.isolated = False
        self.capture = "4321"
        self.real_pid = False        # True: `tools.emu.capture_pid` itself, over the fake `sh`
        self.pid_file, self.cmdline = "4321", "tcpdump"
        self.key = b"0123456789abcdef"
        self.nav_code = 0
        self.fail = {}               # "shot" | "tap" | "peek" | "pull" | "find" -> the call number that fails, from 1
        self.count = Counter()
        self.adb_says = "device offline"   # adb's own error text
        self.during = {}             # ("shot" | "peek" | "rule" | "nav", place, n) -> what happens in the n-th such
        self.passed = Counter()      # call made while the client is on that place: a function, or a signal number
        self.look_cost = {}          # place -> seconds a screenshot takes there
        self.report_codes = []
        self.on_close = None         # what happens while the matcher is being closed: a function
        self.matchers = []
        self.asked = []              # the screen names of every look

    # --- helpers
    def touch(self, name):
        if self.sealed:
            raise AssertionError(f"{name} was called: this run must not reach a device, a child or the lock")
        self.count[name] += 1
        return self.fail.get(name) == self.count[name]

    def happens(self, kind):
        self.passed[kind, self.at] += 1
        event = self.during.get((kind, self.at, self.passed[kind, self.at]))
        if callable(event):
            event()
        elif event is not None:
            os.kill(os.getpid(), event)
            for _ in range(200):     # the handler raises in this thread within a few instructions
                time.sleep(0.01)
            raise AssertionError(f"signal {event} did not interrupt the run")

    def ms(self):
        return T0 + int(self.t * 1000)

    def add_panel(self, ms=None):
        self.order += 1
        self.panels.append(played.Panel(self.ms() if ms is None else ms, self.order, self.left, 0, U_ALPHA, CD))
        self.model = self.left

    def place(self):
        """The place the picture shows."""
        return self.picture[0] if self.picture is not None and self.t < self.picture[1] else self.at

    def taps(self):
        return [TAP_NAME[call[1:]] for call in self.calls if call[0] == "tap"]

    def sent(self):
        """The calls that reach the client or start the navigation."""
        return [call for call in self.calls if call[0] in ("tap", "swipe", "shot", "nav")]

    # --- tools.emu
    def screencap(self):
        failing = self.touch("shot")
        self.calls.append(("shot",))
        if failing:
            raise SystemExit(f"adb exec-out screencap -p failed: {self.adb_says}")
        self.happens("shot")
        self.t += self.look_cost.get(self.at, 0)
        return PNG

    def adb(self, *args, check=True):
        failing = self.touch("tap")
        assert args[:2] == ("shell", "input"), args
        kind, point = args[2], tuple(int(value) for value in args[3:])
        self.calls.append((kind, *point))
        if failing:
            raise SystemExit(f"adb shell input failed: {self.adb_says}")
        if kind == "swipe":
            assert self.at == "list_top", f"a swipe on {self.at}"
            self.at = "list"
            return ""
        name, left = TAP_NAME.get(point), self.at
        if self.at == "list" and name == "card":
            self.at = "main"
            self.add_panel(self.card_ms)
        elif self.at == "main" and name == "begin":
            self.at = "f1" if self.model >= 1 else "buy"
        elif self.at in ("f1", "f2", "f3", "f4") and name == "next":
            self.at = "f" + str(int(self.at[1]) + 1)
        elif self.at == "f5" and name == "battle" and self.incomplete:
            self.at = "ask"
        elif self.at == "f5" and name == "battle":
            self.at = "result"
            self.looks["result"] = 0   # `late` counts the looks at this battle's own result
            self.left -= 1
            self.order += 1
            self.battles.append(played.Battle(self.ms(), self.order, U_ALPHA, None, None, None))
        elif self.at == "result" and name == "close":
            self.at = "main"
            self.add_panel(self.battles[-1].ms - 1 if self.panel_on_close == "old" else None)
        else:
            raise AssertionError(f"a tap at {point} while the client shows {self.at}")
        if self.at not in ("buy", "ask"):
            self.at = self.leads.get(left, self.at)
        self.picture = (left, self.t + self.slow[left]) if left in self.slow else None
        if self.login_after is not None and self.login_after[0] == name:
            self.logins.append(self.login_after[1])
        return ""

    def sh(self, command, check=False):
        self.touch("sh")
        if command.startswith(f"cat {emu.DEVICE_PID}"):
            return self.pid_file
        if command.startswith("cat /proc/"):
            return self.cmdline
        raise AssertionError(f"adb shell {command}")

    def capture_pid(self):
        if self.real_pid:
            return REAL_CAPTURE_PID()
        self.touch("pid")
        return self.capture

    def peek(self, name):
        failing = self.touch("peek")
        self.calls.append(("peek", name))
        if failing:
            raise emu.NoCapture("the capture's tcpdump (pid 4321) is gone")
        if self.fail.get("pull") == self.count["peek"]:
            raise SystemExit(f"adb pull failed: {self.adb_says}")
        self.happens("peek")
        return self.work / "captures" / "partial" / "streams" / name, 9, 2

    def is_isolated(self, uid):
        self.touch("isolated")
        return self.isolated

    def game_uid(self):
        self.touch("uid")
        return 10200

    # --- the others
    def client_state(self, serial, run=None, adb=None, package=None):
        self.touch("state")
        self.calls.append(("state", serial))
        return self.state

    def pool_key(self):
        self.touch("pool")
        return "pool", self.key

    def read(self, folders, pool, key, mode, uid):
        self.touch("read")
        assert (pool, key, mode, uid) == ("pool", self.key, 94, U_ALPHA), (pool, key, mode, uid)
        return macro_stream.Seen(list(self.logins), [p for p in self.panels if p.uid == uid],
                                 [b for b in self.battles if b.uid == uid], len(self.other_battles))

    def read_events(self, folders, pool, key, mode):
        self.touch("events")
        return self.battles + self.other_battles, list(self.panels), 0

    def client_shown(self, cd, left, stamp, now, run=None):
        self.touch("rule")
        assert run is macro.rule_child, "the gate's child must be the one on the client's pack"
        self.calls.append(("rule", cd, left, stamp, now))
        self.happens("rule")
        if isinstance(self.shown, Exception):
            raise self.shown
        return (left, self.most) if self.shown is None else self.shown

    def nav(self, *args, timeout=None):
        self.touch("nav")
        self.calls.append(("nav", args, timeout))
        self.happens("nav")
        return self.nav_code

    def report(self, battles, panels, skipped, n_folders, mode, name, uid, table, teams=None, out=print):
        self.touch("report")
        self.calls.append(("report", len(battles), name, uid, teams))
        code = self.report_codes.pop(0) if self.report_codes else 0
        out(f"sent = file: {0 if code else 1} of 1 fields")
        return code


def fake_matcher(world):
    class FakeMatcher:
        def __init__(self, templates=None, python=None):
            if world.touch("matcher"):
                raise macro.MatcherError("the matcher child ended (exit 1)")
            self.closed = False
            world.matchers.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            if world.on_close is not None:
                world.on_close()
            self.closed = True

        def find(self, image_path, screens):
            failing = world.touch("find")
            assert Path(image_path).read_bytes() == PNG, "the matcher gets the screenshot just taken, as a file"
            assert paths.repo_root_of(Path(image_path).resolve()) is None
            if failing:
                raise macro.MatcherError("the matcher child gave no answer in 60 s")
            place = world.place()
            seen = world.looks[place]
            world.looks[place] += 1
            shows = (SHOWS[place] | world.extra.get(place, set())) - world.hide.get(place, set())
            shows = {name for name in shows if world.late.get((place, name), 0) <= seen
                     < world.gone.get((place, name), float("inf"))}
            asked = {screen.name for screen in screens}
            world.asked.append(asked)
            world.calls.append(("look", place, frozenset(shows & asked)))
            return world.size, {name: POINT.get(name, (5, 5)) for name in shows & asked}
    return FakeMatcher


def fake_clock(world):
    class FakeClock:
        def now(self):
            return world.t

        def sleep(self, seconds):
            world.t += seconds
    return FakeClock


def raising(error):
    def react():
        raise error
    return react


def no_child(*args, **kwargs):
    raise AssertionError(f"a child process was started: {args[:1]}")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.work = self.dir / "work"
        keys = self.work / "keys"
        keys.mkdir(parents=True)
        for name, uid in (("alpha", U_ALPHA), ("beta", U_BETA), ("gamma", U_GAMMA)):
            (keys / (name + ".uid")).write_text(str(uid), encoding="ascii", newline="\n")
        self.settings({"alpha": {"serial": S_ALPHA}, "beta": {"serial": S_BETA}})
        self.config = self.work / "adbautoplayer" / "config"
        self.adb_toml(self.config, S_ALPHA)
        self.templates = self.dir / "templates"
        self.route = routes.load(ROUTE_FILE)
        for name in dict.fromkeys(name for screen in self.route.screens for name in screen.any):
            self.template(name)
        self.world = world = World(self.work)
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work), "GAMELAB_ADB_SERIAL": S_ALPHA})
        env.start()
        self.addCleanup(env.stop)
        for name in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT"):
            os.environ.pop(name, None)
        for target, name, value in (
                (capture_coverage, "main_work", lambda: self.work), (macro, "templates_dir", lambda: self.templates),
                (autoplay, "interpreter", lambda: "py"), (emu, "SERIAL", S_ALPHA),
                (emu, "screencap", world.screencap), (emu, "adb", world.adb), (emu, "sh", world.sh),
                (emu, "peek", world.peek), (emu, "capture_pid", world.capture_pid),
                (emu, "isolated", world.is_isolated), (emu, "game_uid", world.game_uid),
                (accounts, "client_state", world.client_state), (played, "_pool_key", world.pool_key),
                (played, "read_events", world.read_events), (played, "report", world.report),
                (macro_stream, "read", world.read), (macro_stream, "client_shown", world.client_shown),
                (srv_run, "py", world.nav), (macro, "Matcher", fake_matcher(world)),
                (macro, "Clock", fake_clock(world))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def settings(self, doc):
        (self.work / "keys" / "accounts.json").write_text(json.dumps(doc), encoding="utf-8", newline="\n")

    def adb_toml(self, folder, serial, also=True):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "ADB.toml").write_text(ADB_TOML.replace("SERIAL", serial), encoding="utf-8", newline="\n")
        if also:
            (folder / "AFKJourney.toml").write_text("", encoding="utf-8", newline="\n")
        return folder

    def template(self, name, flat=False):
        path = self.templates / (name + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGB", (6, 4), (10, 20, 30))
        if not flat:
            image.putpixel((2, 1), (200, 210, 220))
        image.save(path)
        return path

    def want(self, text='{"teams": [{"heroes": [1, 2]}]}'):
        path = self.dir / "want.json"
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def a_route(self, change):
        """The committed route with one change, in a file of the same name in the temporary folder."""
        text = ROUTE_FILE.read_text(encoding="utf-8")
        changed = change(text)
        self.assertNotEqual(changed, text)
        path = self.dir / "routes" / ROUTE_FILE.name
        path.parent.mkdir(exist_ok=True)
        path.write_text(changed, encoding="utf-8", newline="\n")
        return path

    def run_macro(self, *argv, route=ROUTE, acct="alpha"):
        words = ["run", str(route)] + (["--acct", acct] if acct is not None else []) + [str(word) for word in argv]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = macro.main(words)
            except SystemExit as exc:
                code = exc.code
        self.names_no_device(out.getvalue() + err.getvalue())
        return code, out.getvalue().splitlines(), err.getvalue()

    def names_no_device(self, printed):
        logs = [path.read_text(encoding="utf-8") for path in (self.work / "macros" / "runs").glob("*/log.txt")]
        for line in "\n".join([printed, *logs]).splitlines():
            self.assertNotRegex(line, NAMES_A_DEVICE)

    def sealed(self, *argv, **kwargs):
        """A run that must reach no device, no child and no lock: every fake fails the test when it is called."""
        self.world.sealed = True
        with mock.patch.object(subprocess, "Popen", no_child), mock.patch.object(macro, "live_lock", no_child):
            result = self.run_macro(*argv, **kwargs)
        self.assertEqual(self.world.calls, [])
        self.assertFalse((self.work / "locks").exists())
        self.assertFalse((self.work / "macros").exists())
        return result

    def refused(self, *argv, **kwargs):
        """A usage refusal: exit 2, a reason on stderr, nothing printed, nothing touched. Returns the reason."""
        code, out, err = self.sealed(*argv, **kwargs)
        self.assertEqual((code, out), (2, []), err)
        self.assertTrue(err.strip())
        return err

    def run_folder(self):
        found = list((self.work / "macros" / "runs").iterdir())
        self.assertEqual(len(found), 1)
        return found[0]

    def lock_is_free(self, name="alpha"):
        with open(self.work / "locks" / f"live-{name}.lock", "a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return False
        return True


# ----------------------------------------------------------------------------------------------------------- A

class Usage(Base):
    def test_attempts_that_is_no_whole_number_from_0_to_10(self):
        for value in ("-1", "11", "1.5", "", "one", "+1", "010"):
            with self.subTest(value=value):
                self.assertIn("--attempts", self.refused("--attempts", value))

    def test_attempts_given_twice(self):
        self.assertIn("--attempts given twice", self.refused("--attempts", "1", "--attempts", "1"))

    def test_attempts_with_no_value(self):
        self.refused("--attempts")

    def test_seconds_out_of_range(self):
        for value in ("0", "3601", "nan", "inf", "soon"):
            with self.subTest(value=value):
                self.assertIn("--seconds", self.refused("--seconds", value))

    def test_seconds_given_twice_or_with_no_value(self):
        self.assertIn("--seconds given twice", self.refused("--seconds", "60", "--seconds", "60"))
        self.refused("--seconds")

    def test_want_that_does_not_exist(self):
        self.assertIn("no such file", self.refused("--want", self.dir / "none.json"))

    def test_want_that_is_not_json(self):
        self.assertIn("not JSON", self.refused("--want", self.want("{")))

    def test_want_with_no_teams(self):
        self.assertIn("teams", self.refused("--want", self.want("{}")))

    def test_want_inside_the_repository(self):
        self.assertIn("inside the repository", self.refused("--want", REPO / "pyproject.toml"))

    def test_acct_missing(self):
        self.assertIn("--acct NAME is required", self.refused(acct=None))

    def test_acct_unknown_or_not_a_name(self):
        self.assertIn("unknown account 'delta'", self.refused(acct="delta"))
        self.assertIn("not an account name", self.refused(acct="No Name"))

    def test_acct_given_twice(self):
        self.assertIn("--acct given twice", self.refused("--acct", "alpha"))

    def test_a_route_name_that_does_not_exist(self):
        self.assertIn("no route file", self.refused(route="no-such-route"))

    def test_a_route_that_does_not_load(self):
        path = self.a_route(lambda text: text.replace('again = "begin"', 'again = "nowhere"'))
        self.assertIn("'nowhere' is not a step", self.refused(route=path))

    def test_a_route_of_another_mode(self):
        path = self.a_route(lambda text: text.replace("mode = 94", "mode = 93"))
        self.assertIn("no capture reader for this route (mode 93", self.refused(route=path))

    def test_a_route_that_waits_for_another_capture_signal(self):
        path = self.a_route(lambda text: text.replace('reply = "panel"', 'reply = "mail"', 1))
        self.assertIn("no capture reader for this route (reply mail", self.refused(route=path))

    def test_a_spending_step_with_no_need(self):
        """The route file is data; dropping the field check of the Battle step is refused."""
        cut = 'expect = ["prepare_battle"]\nneed = ["field_team", "field_5"]\n'
        path = self.a_route(lambda text: text.replace(cut, 'expect = ["prepare_battle"]\n'))
        self.assertFalse(routes.load(path).steps[7].need)
        self.assertIn("step 'battle': the spending tap needs a screen that shows the team", self.refused(route=path))

    def test_a_route_whose_again_step_is_not_guarded(self):
        path = self.a_route(lambda text: text.replace("guarded = true\n", ""))
        for argv in (("--attempts", "1"), ("--dry",)):
            with self.subTest(argv=argv):
                self.assertIn("step 'begin': each attempt begins here, and the tap must be guarded (guarded = true): "
                              "the client offers to buy an attempt when none is left", self.refused(*argv, route=path))

    def test_a_start_that_names_no_destination(self):
        path = self.a_route(lambda text: text.replace("nav:battle_modes_screen", "nav:shop"))
        self.assertIn("names no destination", self.refused(route=path))

    def test_a_route_that_navigates_without_a_sound_screen_for_what_the_navigation_presses(self):
        screen = ('[screen.nav_confirm]\nany = ["navigation/confirm", "navigation/confirm_text"]\n'
                  'threshold = 0.7\n')
        both = "navigation/confirm and navigation/confirm_text"
        for old, new, why in (
                (screen, "", f"(no screen holds {both})"),
                (', "navigation/confirm_text"]', "]", "(no screen holds navigation/confirm_text)"),
                (screen, screen.replace("0.7", "0.85"), "(nav_confirm has the threshold 0.85)"),
                (screen, screen + "region = [0.5, 0.4, 1.0, 1.0]\n", "(nav_confirm has a region)"),
                ('then = ["prepare_next"]', 'then = ["prepare_next", "nav_confirm"]',
                 "(step 'begin' names nav_confirm)"),
                ('on = ["mode_list"]', 'on = ["mode_list", "nav_confirm"]', "(step 'list' names nav_confirm)")):
            for argv in (("--attempts", "1"), ("--dry",)):
                with self.subTest(why=why, argv=argv):
                    err = self.refused(*argv, route=self.a_route(lambda text: text.replace(old, new)))
                    self.assertIn("a route that starts with AdbAutoPlayer's navigation needs a screen for the buttons "
                                  f"that navigation presses, on the whole screen at 0.7 or less {why}", err)
        path = self.a_route(lambda text: text.replace(screen, "").replace("nav:battle_modes_screen", ""))
        code, out, _ = self.sealed("--dry", route=path)
        self.assertEqual(code, 0)
        self.assertNotIn("one look with no", "\n".join(out))

    def test_a_missing_template(self):
        (self.templates / "gamelab" / "field_team.png").unlink()
        (self.templates / "next.png").unlink()
        err = self.refused()
        self.assertIn("template file missing", err)
        self.assertIn("next, gamelab/field_team", err)

    def test_a_template_of_one_colour(self):
        self.template("gamelab/field_team", flat=True)
        err = self.refused()
        self.assertIn("a template of one colour matches anything", err)
        self.assertTrue(err.strip().endswith(": gamelab/field_team"), err)

    def test_a_template_that_differs_in_its_alpha_channel_only_is_one_colour(self):
        image = Image.new("RGBA", (6, 4), (10, 20, 30, 255))
        image.putpixel((2, 1), (10, 20, 30, 0))
        image.save(self.templates / "next.png")
        self.assertTrue(self.refused().strip().endswith(": next"))

    def test_a_template_that_is_not_an_image(self):
        (self.templates / "next.png").write_bytes(b"not an image")
        self.assertIn("next (not an image)", self.refused())

    def test_flat_templates_names_each_once_in_file_order(self):
        self.template("battle/battle", flat=True)
        self.template("next", flat=True)
        self.assertEqual(macro.flat_templates(self.route, self.templates), ["next", "battle/battle"])
        self.template("battle/battle")
        self.template("next")
        self.assertEqual(macro.flat_templates(self.route, self.templates), [])

    def test_no_interpreter(self):
        def missing():
            sys.exit("no Python with AdbAutoPlayer's dependencies: set GAMELAB_AUTOPLAY_PYTHON")
        with mock.patch.object(autoplay, "interpreter", missing):
            self.assertIn("no Python with AdbAutoPlayer's dependencies", self.refused())

    def test_work_dir_naming_the_hot_update_folder(self):
        hot = paths.hotupdate_work_dir(self.work)
        hot.mkdir()
        os.symlink(self.work / "keys", hot / "keys")     # as the real one links the registry
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(hot)}):
            err = self.refused()
        self.assertIn("GAMELAB_WORK_DIR names afk-work-hotupdate, not the main work folder", err)

    def test_serial_unset_with_two_accounts(self):
        with mock.patch.dict(os.environ):
            del os.environ["GAMELAB_ADB_SERIAL"]
            err = self.refused()
        self.assertIn("2 accounts have an emulator serial (alpha, beta) and GAMELAB_ADB_SERIAL is unset", err)

    def test_the_accounts_serial_is_not_the_one_in_use(self):
        err = self.refused(acct="beta")
        self.assertIn("GAMELAB_ADB_SERIAL is not the serial of beta", err)
        self.assertNotIn(S_ALPHA, err)
        self.assertNotIn(S_BETA, err)

    def test_the_account_has_no_serial(self):
        self.assertIn("gamma has no emulator serial in accounts.json", self.refused(acct="gamma"))

    def test_a_settings_file_that_does_not_read(self):
        (self.work / "keys" / "accounts.json").write_text("{", encoding="utf-8", newline="\n")
        self.assertIn("accounts.json", self.refused())

    def test_adb_toml_names_another_device(self):
        self.adb_toml(self.config, S_BETA)
        self.assertIn("does not target the checked device", self.refused())

    def test_adb_toml_naming_another_device_keeps_the_file_and_the_key(self):
        self.adb_toml(self.config, S_BETA)
        err = self.refused()
        self.assertIn(str(self.config / "ADB.toml"), err)
        self.assertIn("[device] id = 'the device of beta', tools.emu checks 'the device of alpha'", err)

    def test_a_serial_typed_as_an_argument_is_not_printed_back(self):
        self.assertIn("<device>", self.refused("--seconds", "10.1.1.1:5555"))
        self.assertIn("the device of beta", self.refused(S_BETA))

    def test_no_adb_toml(self):
        (self.config / "ADB.toml").unlink()
        self.assertIn("cannot read", self.refused())

    def test_config_dir_that_names_another_device_or_lacks_a_file(self):
        other = self.adb_toml(self.dir / "other", S_BETA)
        self.assertIn("does not target the checked device", self.refused("--config-dir", other))
        bare = self.adb_toml(self.dir / "bare", S_ALPHA, also=False)
        self.assertIn("has no AFKJourney.toml", self.refused("--config-dir", bare))
        self.assertIn("is not a folder", self.refused("--config-dir", self.dir / "none"))
        self.assertIn("has no ADB.toml", self.refused("--config-dir", self.dir))

    def test_a_usage_refusal_of_a_real_run_touches_nothing_either(self):
        """Without --dry: the checks of A come before the lock and before the first adb call."""
        self.adb_toml(self.config, S_BETA)
        self.refused("--attempts", "1")


class Dry(Base):
    def test_dry_prints_the_route_the_guards_and_the_last_line(self):
        code, out, err = self.sealed("--dry")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out[0], "route dream-hunt-replay on alpha: mode 94, 1080x1920, start "
                                 "nav:battle_modes_screen, 10 steps")
        steps = out[1:11]
        self.assertEqual([line.split(":")[0].strip() for line in steps], [step.id for step in self.route.steps])
        self.assertEqual(steps[0], "  list: seek; waits for mode_card; swipes on mode_list, at most 4 times")
        self.assertEqual(steps[1], "  card: tap; waits for mode_card; taps the match; then hunt_main and a panel reply")
        self.assertEqual(steps[2], "  begin: tap; waits for hunt_main; taps the match; then prepare_next; asks the "
                                   "gate first")
        self.assertEqual(sum("asks the gate first" in line for line in steps), 1)
        self.assertEqual(steps[7], "  battle: tap; waits for prepare_battle; needs field_team and field_5; taps "
                                   "the match; then a battle reply; spends an attempt")
        self.assertEqual(steps[8], "  ended: wait; waits for battle_ended; goes on")
        self.assertEqual(steps[9], "  close: tap; waits for battle_ended; taps 540, 1770; then hunt_main and a panel "
                                   "reply")
        for k, line in enumerate(steps[3:8], 1):      # every field step says what it needs
            self.assertIn(f"; needs field_team and field_{k}; ", line)
        self.assertTrue(out[11].startswith("guards before any input: the live lock of alpha (14)"))
        self.assertTrue(out[11].endswith("; one look with no nav_confirm (21); the navigation to battle_modes_screen "
                                         "(20)"), out[11])
        self.assertTrue(out[12].startswith("guards at every look: purchase, confirm_dialog, bundle stop the run (21); "
                                           "a screenshot of "))      # and no halt screen
        self.assertIn("600 s and 12 inputs (23)", out[12])
        gate = ("no other account in the capture (13); a panel reply since the start and after the last battle, with a "
                "free attempt by the client's rule on the hot-update pack (22)")
        self.assertEqual(out[13], "guards before the tap of begin: " + gate)
        self.assertEqual(out[14], "guards before the tap of battle: field_team and field_5 on the screen (20); " + gate)
        self.assertEqual(out[15:], ["attempts asked: 0 (the run stops before the tap of battle)",
                                    "dry: no adb command was run"])

    def test_dry_with_attempts_want_seconds_and_a_config_dir(self):
        folder = self.adb_toml(self.dir / "settings", S_ALPHA)
        self.adb_toml(self.config, S_BETA)     # the default folder is not read with --config-dir
        code, out, err = self.sealed("--dry", "--attempts", "10", "--want", self.want(), "--seconds", "120.5",
                                     "--config-dir", folder)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("120.5 s and 75 inputs (23)", out[12])
        self.assertTrue(out[14].endswith("; after each battle the formation sent equals --want (25)"))
        self.assertEqual(out[15:], ["attempts asked: 10 (--seconds 120.5 is below the default for 10 attempts, 3300 s: "
                                    "the run may stop with 23 inside an attempt)", "dry: no adb command was run"])

    def test_the_default_time_budget_follows_the_attempts(self):
        for argv, budget in (((), "600 s and 12"), (("--attempts", "1"), "600 s and 12"),
                             (("--attempts", "2"), "900 s and 19"), (("--attempts", "10"), "3300 s and 75")):
            with self.subTest(argv=argv):
                out = self.sealed("--dry", *argv)[1]
                self.assertIn(f"; {budget} inputs (23)", out[12])
                self.assertNotIn("--seconds", "\n".join(out))

    def test_seconds_below_the_default_is_said_and_not_refused(self):
        code, out, _ = self.sealed("--dry", "--attempts", "10", "--seconds", "900")
        self.assertEqual(code, 0)
        self.assertIn("; 900 s and 75 inputs (23)", out[12])
        self.assertEqual(out[15], "attempts asked: 10 (--seconds 900 is below the default for 10 attempts, 3300 s: the "
                                  "run may stop with 23 inside an attempt)")
        for seconds in ("3300", "3600"):
            with self.subTest(seconds=seconds):
                out = self.sealed("--dry", "--attempts", "10", "--seconds", seconds)[1]
                self.assertIn(f"; {seconds} s and 75 inputs (23)", out[12])
                self.assertEqual(out[15], "attempts asked: 10")

    def test_dry_with_a_failing_check_exits_2(self):
        (self.templates / "next.png").unlink()
        self.assertIn("template file missing", self.refused("--dry"))

    def test_dry_names_no_serial_and_no_uid(self):
        text = "\n".join(self.sealed("--dry")[1])
        for secret in (S_ALPHA, S_BETA, str(U_ALPHA)):
            self.assertNotIn(secret, text)


# ------------------------------------------------------------------------------------------------------ B to E

class BeforeTheEngine(Base):
    def stopped(self, code, *argv):
        """A stop before the engine: the exit code, one line on stderr, and nothing sent. Returns the line."""
        got, out, err = self.run_macro(*argv)
        self.assertEqual((got, out), (code, []), err)
        self.assertEqual(self.world.sent(), [])
        self.assertTrue(err.startswith("tools.macro: "))
        self.assertTrue(err.strip().endswith(f"(exit {code})"), err)
        self.assertEqual(len(err.splitlines()), 1)
        return err

    def test_the_lock_held_by_another_session(self):
        folder = self.work / "locks"
        folder.mkdir()
        with open(folder / "live-alpha.lock", "a") as held:     # another open file of the lock, as another process has
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            err = self.stopped(14, "--attempts", "1")
        self.assertIn("another live session of alpha holds its lock", err)
        self.assertEqual(self.world.calls, [])                   # not one adb call either
        self.assertTrue(self.lock_is_free())

    def test_the_lock_of_the_other_account_does_not_block(self):
        folder = self.work / "locks"
        folder.mkdir()
        with open(folder / "live-beta.lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.run_macro()[0], 0)

    def test_the_device_is_unreachable(self):
        self.world.state = "unreachable"
        err = self.stopped(24)
        self.assertIn("the maintainer starts it, a route never starts or stops an emulator", err)
        self.assertEqual(self.world.calls, [("state", S_ALPHA)])
        self.assertTrue(self.lock_is_free())

    def test_the_client_is_stopped(self):
        self.world.state = "stopped"
        err = self.stopped(24)
        self.assertIn("tools.emu capture start NAME", err)
        self.assertIn("tools.emu launch --online", err)

    def test_adb_answers_something_unexpected(self):
        self.world.state = "unexpected"
        self.assertIn("unexpected", self.stopped(24))

    def test_an_emulator_that_cannot_be_asked_has_the_reason_of_the_live_guard(self):
        self.world.state = "unasked"
        err = self.stopped(24)
        self.assertIn("could not be asked whether the game is open: set GAMELAB_ADB", err)
        self.assertNotIn("unexpected", err)

    def test_isolation_is_on(self):
        self.world.isolated = True
        self.assertIn("isolation is on", self.stopped(24))
        self.assertNotIn("peek", [call[0] for call in self.world.calls])

    def test_the_game_is_not_installed(self):
        def gone():
            sys.exit("the package is not installed")
        with mock.patch.object(emu, "game_uid", gone):
            self.assertIn("the package is not installed", self.stopped(24))

    def test_no_capture(self):
        self.world.capture = None
        self.assertIn("no capture is running", self.stopped(22))
        self.assertNotIn("peek", [call[0] for call in self.world.calls])

    def test_a_stale_pid_file(self):
        """`tools.emu.capture_pid` itself: a pid file whose process is another program, or is gone."""
        self.world.real_pid = True
        for cmdline in ("", "sleep"):
            with self.subTest(cmdline=cmdline):
                self.world.cmdline = cmdline
                self.assertIn("no capture is running", self.stopped(22))
        self.assertNotIn("peek", [call[0] for call in self.world.calls])

    def test_the_first_peek_that_does_not_read_is_22(self):
        for error in (OSError("disk full"), ValueError("not a pcap"), struct.error("unpack requires 16 bytes")):
            with self.subTest(error=type(error).__name__):
                self.world.__init__(self.work)
                self.world.during["peek", "list", 1] = raising(error)
                err = self.stopped(22)
                self.assertIn(f"the peek failed: {type(error).__name__}: {error}", err)
                self.assertTrue(self.lock_is_free())

    def test_an_emulator_that_is_not_booted_is_24_and_not_named_by_its_serial(self):
        self.world.during["peek", "list", 1] = raising(
            SystemExit(f"emulator at {S_ALPHA} not booted: start MuMuPlayer (VM 0) first"))
        self.assertIn("emulator at the device of alpha not booted", self.stopped(24))

    def test_a_signal_while_the_navigation_runs(self):
        before = [signal.getsignal(sig) for sig in SIGNALS]
        for sig in SIGNALS:
            with self.subTest(signal=sig):
                self.world.__init__(self.work)
                self.world.during["nav", "list", 1] = sig
                code, out, err = self.run_macro("--attempts", "1")
                self.assertEqual(code, 130)
                self.assertEqual(err, f"tools.macro: stopped by signal {int(sig)}: no further input is sent "
                                      "(exit 130)\n")
                self.assertEqual(len(out), 1)
                self.assertTrue(out[0].startswith("log: "))
                self.assertEqual([call[0] for call in self.world.sent()], ["shot", "nav"])
                self.assertEqual(self.world.asked, [{"nav_confirm"}])       # the look before it, none of the engine
                self.assertTrue(self.world.matchers[0].closed)
                self.assertTrue(self.lock_is_free())
                self.assertEqual([signal.getsignal(sig) for sig in SIGNALS], before)

    def test_a_live_pid_file_goes_on(self):
        self.world.real_pid = True
        self.assertEqual(self.run_macro()[0], 0)

    def test_the_capture_ends_before_the_first_peek(self):
        self.world.fail["peek"] = 1
        self.assertIn("tcpdump (pid 4321) is gone", self.stopped(22))

    def test_the_first_peek_fails_in_adb(self):
        self.world.fail["pull"] = 1
        self.assertIn("adb pull failed", self.stopped(24))

    def test_no_request_key_or_no_pack(self):
        self.world.key = None
        self.assertIn("no request key", self.stopped(22))

        def no_pack():
            raise FileNotFoundError("no pack")
        with mock.patch.object(played, "_pool_key", no_pack):
            self.assertIn("no decoded pack", self.stopped(22))

    def test_a_capture_with_no_login(self):
        self.world.logins = []
        self.assertIn("the capture holds no login: start the capture before the client", self.stopped(22))

    def test_a_login_of_the_other_account(self):
        self.world.logins = [U_BETA]
        err = self.stopped(13, "--attempts", "1")
        self.assertIn("the capture holds a login of beta, not of alpha alone", err)
        self.assertNotIn(str(U_BETA), err)

    def test_a_login_of_an_unregistered_account_beside_the_accounts(self):
        self.world.logins = [U_ALPHA, U_NOBODY]
        err = self.stopped(13)
        self.assertIn("a login of an unregistered account", err)
        self.assertNotIn(str(U_NOBODY), err)

    def test_a_battle_of_the_other_account_already_in_the_capture(self):
        self.world.other_battles = [played.Battle(T0, 1, U_BETA, None, None, None)]
        self.assertIn("the capture holds a battle of beta, not of alpha alone", self.stopped(13, "--attempts", "1"))

    def test_the_matcher_does_not_start(self):
        self.world.fail["matcher"] = 1
        self.assertIn("matcher: the matcher child ended", self.stopped(24))

    def test_the_navigation_exits_3(self):
        self.world.nav_code = 3
        code, out, err = self.run_macro("--attempts", "1")
        self.assertEqual((code, out), (20, []))
        self.assertIn("the navigation to battle_modes_screen ended with exit 3", err)
        self.assertEqual(self.world.sent(), [("shot",),
                         ("nav", ("tools.autoplay", "nav", "battle_modes_screen", "--online"), 300)])
        self.assertTrue(self.world.matchers[0].closed)
        self.assertTrue(self.lock_is_free())
        log = (self.run_folder() / "log.txt").read_text(encoding="utf-8")
        self.assertIn("nav battle_modes_screen: ended with exit 3", log)
        self.assertNotIn("look list", log)                      # no engine step

    def test_the_navigation_gives_no_answer(self):
        self.world.nav_code = None
        code, out, err = self.run_macro()
        self.assertEqual(code, 20)
        self.assertIn("gave no answer in 300 s", err)
        self.assertEqual([call[0] for call in self.world.sent()], ["shot", "nav"])

    def test_the_navigation_gets_the_config_dir(self):
        folder = self.adb_toml(self.dir / "settings", S_ALPHA)
        self.assertEqual(self.run_macro("--config-dir", folder)[0], 0)
        nav = [call for call in self.world.calls if call[0] == "nav"]
        self.assertEqual(nav, [("nav", ("tools.autoplay", "nav", "battle_modes_screen", "--online", "--config-dir",
                                        str(folder)), 300)])

    def test_a_route_with_no_start_does_not_navigate_and_does_not_look_before(self):
        path = self.a_route(lambda text: text.replace('start = "nav:battle_modes_screen"', 'start = ""'))
        self.assertEqual(self.run_macro(route=path)[0], 0)
        self.assertNotIn("nav", [call[0] for call in self.world.calls])
        self.assertNotIn({"nav_confirm"}, self.world.asked)
        self.assertIn("mode_card", self.world.asked[0])             # the first screenshot is the engine's
        self.assertFalse((self.run_folder() / "before-nav.png").exists())
        self.assertNotIn("before nav", (self.run_folder() / "log.txt").read_text(encoding="utf-8"))

    def test_the_order_is_state_peek_screenshot_navigation_screenshot(self):
        self.assertEqual(self.run_macro()[0], 0)
        first = [call[0] for call in self.world.calls if call[0] != "look"][:5]
        self.assertEqual(first, ["state", "peek", "shot", "nav", "shot"])
        self.assertEqual(self.world.calls[1], ("peek", "dream-hunt-replay-alpha"))
        self.assertEqual(self.world.asked[0], {"nav_confirm"})      # and nothing else of the route
        self.assertEqual((self.run_folder() / "before-nav.png").read_bytes(), PNG)
        self.assertIn(" look before nav: nothing\n", (self.run_folder() / "log.txt").read_text(encoding="utf-8"))

    def test_a_dialog_before_the_navigation_is_21_and_nothing_is_sent(self):
        for place in ("ask", "buy"):
            with self.subTest(place=place):
                self.world.__init__(self.work)
                self.world.at = place
                code, out, err = self.run_macro("--attempts", "1")
                self.assertEqual((code, out, len(err.splitlines())), (21, [], 1))
                self.assertRegex(err, r"^tools\.macro: nav_confirm shows before the navigation: AdbAutoPlayer's "
                                      r"navigation presses such a button whatever the dialog asks; nothing was sent; "
                                      r"screenshot: \S+/before-nav\.png \(exit 21\)\n$")
                shot = Path(re.search(r"screenshot: (\S+)", err)[1])
                self.assertEqual(shot.read_bytes(), PNG)
                self.assertEqual(self.world.sent(), [("shot",)])     # no navigation, no tap, no swipe
                self.assertTrue(self.world.matchers[0].closed)
                self.assertTrue(self.lock_is_free())
                log = (shot.parent / "log.txt").read_text(encoding="utf-8").splitlines()
                self.assertTrue(log[-2].endswith(" look before nav: nav_confirm"))
                self.assertIn(" stop: nav_confirm shows before the navigation: ", log[-1])

    def test_a_look_before_the_navigation_that_cannot_be_made_is_24_with_no_navigation(self):
        for what, why in (("shot", "adb exec-out screencap -p failed: device 'the device of alpha' offline"),
                          ("find", "matcher: the matcher child gave no answer in 60 s"),
                          ("size", "the screenshot is 1920x1080, not the route's 1080x1920")):
            with self.subTest(what=what):
                self.world.__init__(self.work)
                self.world.adb_says = f"device '{S_ALPHA}' offline"
                if what == "size":
                    self.world.size = (1920, 1080)
                else:
                    self.world.fail[what] = 1
                code, out, err = self.run_macro("--attempts", "1")
                self.assertEqual((code, out), (24, []))
                self.assertIn(why, err)
                self.assertEqual(self.world.sent(), [("shot",)])
                self.assertTrue(self.world.matchers[0].closed)
                self.assertTrue(self.lock_is_free())

    def test_a_signal_during_the_look_before_the_navigation(self):
        before = [signal.getsignal(sig) for sig in SIGNALS]
        for sig in SIGNALS:
            with self.subTest(signal=sig):
                self.world.__init__(self.work)
                self.world.during["shot", "list", 1] = sig
                code, _, err = self.run_macro("--attempts", "1")
                self.assertEqual(code, 130)
                self.assertIn(f"stopped by signal {int(sig)}: no further input is sent (exit 130)", err)
                self.assertEqual(self.world.sent(), [("shot",)])
                self.assertTrue(self.lock_is_free())
                self.assertEqual([signal.getsignal(sig) for sig in SIGNALS], before)


# ----------------------------------------------------------------------------------------------------------- F

FIELDS = ["card", "begin", "next", "next", "next", "next"]      # the taps up to the Battle button
ONE_PLAY = FIELDS + ["battle", "close"]


class Engine(Base):
    def shows_too(self, place, screen):
        """An event of `World.during`: from now on the place shows the screen too."""
        return lambda: self.world.extra.update({place: {screen}})

    def test_attempts_0_stops_before_the_battle_tap_with_exit_0(self):
        code, out, err = self.run_macro()
        folder = self.run_folder()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, [
            "route dream-hunt-replay on alpha: 7 of 10 steps, 6 inputs, 0 battles",
            f"stopped at battle: stopped before battle as asked (exit 0); screenshot: {folder / 'stop.png'}",
            "free attempts shown by the client's rule: 3 of 5",
            f"log: {folder / 'log.txt'}"])
        self.assertEqual(self.world.taps(), FIELDS)
        self.assertEqual(self.world.battles, [])
        self.assertTrue(self.lock_is_free())
        self.assertTrue(self.world.matchers[0].closed)

    def test_attempts_0_with_no_free_attempt_is_22(self):
        self.world.left = 0
        code, out, _ = self.run_macro()
        self.assertEqual(code, 22)
        self.assertEqual(out[0], "route dream-hunt-replay on alpha: 2 of 10 steps, 1 inputs, 0 battles")
        self.assertIn("stopped at begin: no free attempt left by the client's rule (shown 0 of 5) (exit 22)", out[1])
        self.assertEqual(out[2], "free attempts shown by the client's rule: 0 of 5")
        self.assertEqual((self.world.taps(), self.world.at), (["card"], "main"))

    def test_attempts_1_with_no_free_attempt_sends_no_begin_tap(self):
        self.world.left = 0
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 22)
        self.assertEqual(self.world.taps(), ["card"])
        self.assertEqual(self.world.battles, [])
        self.assertEqual(self.world.at, "main")
        self.assertEqual(self.world.looks["buy"], 0)

    def test_attempts_3_with_one_free_attempt_plays_one_and_stops_at_begin_with_22(self):
        self.world.left = 1
        code, out, _ = self.run_macro("--attempts", "3")
        self.assertEqual(code, 22)
        self.assertTrue(out[0].endswith("1 battles"))
        self.assertIn("stopped at begin: no free attempt left by the client's rule (shown 0 of 5) (exit 22)", out[1])
        self.assertNotIn("the attempt", out[1])
        self.assertEqual((self.world.taps(), self.world.at), (ONE_PLAY, "main"))

    def test_a_rule_that_disagrees_with_the_client_ends_at_the_offer_to_buy_with_no_further_tap(self):
        """The made-up client is honest: Begin Hunt with no attempt left does not open the formation screen."""
        self.world.left = 0
        self.world.shown = (1, 5)
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 21)
        self.assertIn("stopped at begin: forbidden: confirm_dialog (exit 21)", out[1])
        self.assertEqual((self.world.taps(), self.world.at), (["card", "begin"], "buy"))
        self.assertEqual(self.world.looks["buy"], 1)
        self.assertEqual(self.world.calls[-1], ("look", "buy", frozenset({"confirm_dialog"})))

    def test_a_question_after_the_battle_tap_is_21_at_the_first_look_with_no_further_tap(self):
        self.world.incomplete = True
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 21)
        self.assertIn("stopped at battle: forbidden: confirm_dialog; the attempt may have been used (exit 21)", out[1])
        self.assertEqual((self.world.taps(), self.world.at), (FIELDS + ["battle"], "ask"))
        self.assertEqual(self.world.battles, [])
        self.assertEqual(self.world.looks["ask"], 1)               # not after the 30 s of the reply wait
        self.assertIn("purchase", self.world.asked[-1])            # asked for, and not what shows
        self.assertEqual(self.world.calls[-1], ("look", "ask", frozenset({"confirm_dialog"})))

    def test_a_confirm_dialog_beside_the_screen_a_step_waits_for_is_21_with_no_tap_of_that_step(self):
        self.world.extra["f3"] = {"confirm_dialog"}
        self.world.late["f3", "confirm_dialog"] = 1                # the look after f2's tap does not show it yet
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 21)
        self.assertIn("stopped at f3: forbidden: confirm_dialog (exit 21)", out[1])
        self.assertEqual(self.world.taps(), ["card", "begin", "next", "next"])

    def test_a_confirm_dialog_at_the_engines_first_look_is_21_with_no_input(self):
        self.world.during["nav", "list", 1] = self.shows_too("list", "confirm_dialog")
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 21)
        self.assertIn("stopped at list: forbidden: confirm_dialog (exit 21)", out[1])
        self.assertEqual([call for call in self.world.calls if call[0] in ("tap", "swipe")], [])

    def test_the_run_after_a_stop_on_a_dialog_sends_no_input(self):
        self.world.incomplete = True
        self.assertEqual(self.run_macro("--attempts", "1")[0], 21)
        before = len(self.world.sent())
        code, out, err = self.run_macro("--attempts", "1")
        self.assertEqual((code, out), (21, []))
        self.assertIn("nav_confirm shows before the navigation", err)
        self.assertEqual(self.world.sent()[before:], [("shot",)])  # one screenshot, and no navigation either

    def test_the_begin_tap_comes_after_the_gate_and_a_new_look(self):
        self.assertEqual(self.run_macro("--attempts", "1")[0], 0)
        calls = self.world.calls
        tap = calls.index(("tap", *POINT["hunt_main"]))
        rule = next(i for i, call in enumerate(calls) if call[0] == "rule")
        panel = self.world.panels[0]                              # the reply the card tap brought
        self.assertEqual(calls[rule], ("rule", CD, panel.left, panel.stamp, panel.ms // 1000))
        self.assertLess(rule, tap)
        self.assertEqual(calls[tap - 1], ("look", "main", frozenset({"hunt_main"})))
        # the look that sees the button, the gate's own peek, the rule, a new screenshot and its look
        self.assertEqual([call[0] for call in calls[rule - 2:tap]], ["look", "peek", "rule", "shot", "look"])

    def test_attempts_1_with_a_free_attempt_sends_exactly_one_battle_tap(self):
        self.world.left = 1
        code, out, err = self.run_macro("--attempts", "1")
        folder = self.run_folder()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, ["route dream-hunt-replay on alpha: 10 of 10 steps, 8 inputs, 1 battles",
                               "free attempts shown by the client's rule: 1 of 5", f"log: {folder / 'log.txt'}"])
        self.assertEqual(self.world.taps(), ONE_PLAY)
        self.assertEqual(len(self.world.battles), 1)
        self.assertFalse((folder / "stop.png").exists())

    def test_the_battle_tap_comes_after_the_need_check_and_the_gate(self):
        self.assertEqual(self.run_macro("--attempts", "1")[0], 0)
        calls = self.world.calls
        tap = calls.index(("tap", *POINT["prepare_battle"]))
        rule = [i for i, call in enumerate(calls) if call[0] == "rule"]
        self.assertEqual(len(rule), 2)                             # at begin, and at battle
        self.assertLess(calls.index(("tap", *POINT["hunt_main"])), rule[1])
        self.assertLess(rule[1], tap)
        # the rule was asked with the newest panel reply's own counter, stored count, stamp and time
        panel = self.world.panels[0]
        self.assertEqual(calls[rule[1]], ("rule", CD, panel.left, panel.stamp, panel.ms // 1000))
        # the very call before the tap is a look at field 5: no screenshot, peek, rule or navigation in between
        self.assertEqual(calls[tap - 1], ("look", "f5", frozenset({"prepare_battle", "field_team", "field_5"})))
        # the gate reads the capture itself, after the count of the step
        self.assertIn("peek", [call[0] for call in calls[rule[1] - 2:rule[1]]])

    def test_every_next_tap_comes_after_a_look_that_shows_the_team(self):
        """And the ring of that tap's own field."""
        self.assertEqual(self.run_macro()[0], 0)
        calls = self.world.calls
        looks = []
        for index, call in enumerate(calls):
            if call[0] == "tap" and TAP_NAME[call[1:]] == "next":
                looks.append(next(c for c in reversed(calls[:index]) if c[0] == "look"))
        self.assertEqual(looks, [("look", f"f{k}", frozenset({"prepare_next", "field_team", f"field_{k}"}))
                                 for k in range(1, 5)])

    def test_an_empty_second_field_that_shows_late_is_20_with_one_next_tap(self):
        """At 4 s, more than f1's settle, a walk could go past the empty field to Battle."""
        for seconds in (4, 2):
            with self.subTest(seconds=seconds):
                self.world.__init__(self.work)
                self.world.slow["f1"] = seconds
                self.world.hide["f2"] = {"field_team"}
                code, out, _ = self.run_macro("--attempts", "1")
                self.assertEqual(code, 20)
                self.assertIn("stopped at f2: needs field_team: not seen in 10 s (exit 20)", out[1])
                self.assertEqual(self.world.taps(), ["card", "begin", "next"])
                self.assertEqual(self.world.battles, [])

    def test_a_next_tap_that_changes_nothing_is_20_and_never_a_second_tap(self):
        self.world.leads["f1"] = "f1"
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at f1: none of field_2 showed in ", out[1])
        self.assertEqual(self.world.taps(), ["card", "begin", "next"])

    def test_a_next_tap_that_skips_a_field_is_20(self):
        self.world.leads["f2"] = "f4"
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at f2: none of field_3 showed in ", out[1])
        self.assertEqual(self.world.taps(), ["card", "begin", "next", "next"])

    def test_a_formation_screen_that_opens_on_the_third_field_is_20_with_no_next_tap(self):
        self.world.leads["main"] = "f3"
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at f1: needs field_1: not seen in 10 s (exit 20)", out[1])
        self.assertEqual(self.world.taps(), ["card", "begin"])

    def test_the_battle_button_without_the_ring_of_field_5_is_20_and_the_gate_is_asked_for_begin_only(self):
        self.world.gone[("f5", "field_5")] = 1         # seen by the look after f4's tap, then no more
        asked = []

        def gate(*_):
            asked.append(self.world.at)
            return None, 3, 5
        with mock.patch.object(macro_stream, "gate", gate):
            code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at battle: needs field_5: not seen in 10 s (exit 20)", out[1])
        self.assertEqual(self.world.taps(), FIELDS)
        self.assertEqual(asked, ["main"])

    def test_attempts_2_plays_twice_from_begin(self):
        code, out, _ = self.run_macro("--attempts", "2")
        self.assertEqual(code, 0)
        self.assertEqual(out[0], "route dream-hunt-replay on alpha: 10 of 10 steps, 15 inputs, 2 battles")
        self.assertEqual(self.world.taps(), ONE_PLAY + ONE_PLAY[1:])
        self.assertEqual(len([call for call in self.world.calls if call[0] == "rule"]), 4)

    def test_attempts_2_with_want_differing_after_the_first_battle_is_25(self):
        self.world.report_codes = [25]
        code, out, _ = self.run_macro("--attempts", "2", "--want", self.want())
        self.assertEqual(code, 25)
        self.assertIn("the formation sent differs from --want; the attempt was used (exit 25)", out[1])
        self.assertEqual(out[-1], "sent = file: 0 of 1 fields")      # the lines of tools.played come last
        self.assertTrue(out[-2].startswith("log: "))
        self.assertEqual(self.world.taps(), ONE_PLAY)
        reports = [call for call in self.world.calls if call[0] == "report"]
        self.assertEqual(reports, [("report", 1, "alpha", U_ALPHA, [((1, 2), None, 0)])])

    def test_attempts_2_with_want_equal_reports_after_each_battle(self):
        code, out, _ = self.run_macro("--attempts", "2", "--want", self.want())
        self.assertEqual(code, 0)
        self.assertEqual([call[1] for call in self.world.calls if call[0] == "report"], [1, 2])
        self.assertEqual(out[-1], "sent = file: 1 of 1 fields")
        self.assertEqual(self.world.taps().count("battle"), 2)

    def test_the_newest_battle_is_not_the_accounts_after_the_tap(self):
        self.world.report_codes = [13]
        code, out, _ = self.run_macro("--attempts", "2", "--want", self.want())
        self.assertEqual(code, 13)
        self.assertEqual(self.world.taps().count("battle"), 1)

    def test_a_report_that_fails_is_a_stop_with_its_reason(self):
        def broken(*args, **kwargs):
            raise KeyError("rounds")
        with mock.patch.object(played, "report", broken):
            code, out, _ = self.run_macro("--attempts", "2", "--want", self.want())
        self.assertEqual(code, 22)
        self.assertIn("the battle could not be compared with --want (KeyError", out[1])
        self.assertEqual(self.world.taps().count("battle"), 1)

    def test_want_with_attempts_0_does_not_call_the_report(self):
        code, out, _ = self.run_macro("--want", self.want())
        self.assertEqual(code, 0)
        self.assertEqual(self.world.count["report"], 0)
        self.assertEqual(self.world.count["events"], 0)
        self.assertTrue(out[-1].startswith("log: "))

    def test_attempts_2_with_no_panel_reply_after_the_first_battle_is_22(self):
        self.world.panel_on_close = "old"
        code, out, _ = self.run_macro("--attempts", "2")
        self.assertEqual(code, 22)
        self.assertIn("stopped at begin: no panel reply after the last battle (exit 22)", out[1])
        self.assertEqual(out[0], "route dream-hunt-replay on alpha: 2 of 10 steps, 8 inputs, 1 battles")
        self.assertEqual(self.world.taps(), ONE_PLAY)
        self.assertEqual(len(self.world.battles), 1)

    def test_no_panel_reply_since_the_route_began_is_22(self):
        """A panel reply already in the capture at the start is not the one the card tap must bring."""
        self.world.add_panel()
        calls = []

        def gate(seen, panels_at_start, shown_fn):
            calls.append(panels_at_start)
            return real(seen, panels_at_start + 1, shown_fn)     # as if the tap's own reply had not come
        real = macro_stream.gate
        with mock.patch.object(macro_stream, "gate", gate):
            code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(calls, [1])                             # the count of step D, not 0
        self.assertEqual(code, 22)
        self.assertIn("stopped at begin: no panel reply since the route began", out[1])
        self.assertEqual(self.world.taps(), ["card"])

    def test_a_panel_reply_with_no_server_time_is_22(self):
        """Open point of step 14a: with a reply time of 0 the newest reply, and the rule's clock, would be a guess."""
        self.world.card_ms = 0
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 22)
        self.assertIn("stopped at begin: a panel reply or a battle in the capture has no server time", out[1])
        self.assertEqual(self.world.taps(), ["card"])
        self.assertEqual(self.world.count["rule"], 0)
        self.assertEqual(len(out), 3)                            # no `free attempts shown` line: no count was made

    def test_a_rule_that_gives_no_count_is_22(self):
        self.world.shown = ValueError("the counter rule ran on the pack work, not on the hot-update pack")
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 22)
        self.assertIn("stopped at begin: the client's rule gave no count (the counter rule ran on the pack work",
                      out[1])
        self.assertEqual(self.world.taps(), ["card"])

    def test_a_login_of_the_other_account_during_the_run_is_13(self):
        self.world.login_after = ("begin", U_BETA)
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 13)
        self.assertIn("stopped at battle: the capture holds a login of beta, not of alpha alone (exit 13)", out[1])
        self.assertEqual(self.world.taps(), FIELDS)
        self.assertEqual(self.world.passed["rule", "f5"], 0)

    def test_a_purchase_screen_at_the_battle_step_is_21(self):
        self.world.extra["f5"] = {"purchase"}
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 21)
        self.assertIn("stopped at f4: forbidden: purchase (exit 21)", out[1])   # seen in the look after f4's tap
        self.assertEqual(self.world.taps(), FIELDS)
        self.assertEqual(self.world.passed["rule", "f5"], 0)

    def test_a_purchase_screen_that_comes_up_on_the_battle_screen_is_21(self):
        self.world.late[("f5", "purchase")] = 1
        self.world.extra["f5"] = {"purchase"}
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 21)
        self.assertIn("stopped at battle: forbidden: purchase (exit 21)", out[1])
        self.assertEqual(self.world.taps(), FIELDS)
        self.assertEqual(self.world.passed["rule", "f5"], 0)

    def test_a_bundle_or_purchase_screen_at_the_first_look_stops_before_any_tap(self):
        for screen in ("bundle", "purchase"):
            with self.subTest(screen=screen):
                self.world.__init__(self.work)
                self.world.extra["list"] = {screen}
                code, out, _ = self.run_macro("--attempts", "1")
                self.assertEqual(code, 21)
                self.assertIn(f"stopped at list: forbidden: {screen} (exit 21)", out[1])
                self.assertEqual(self.world.taps(), [])
                self.assertEqual([call for call in self.world.calls if call[0] == "swipe"], [])
                self.assertEqual(self.world.count["nav"], 1)        # such a screen does not refuse the navigation

    def test_every_look_asks_for_the_forbidden_screens(self):
        self.assertEqual(self.run_macro("--attempts", "1")[0], 0)
        self.assertGreater(len(self.world.asked), 10)
        for names in self.world.asked[1:]:           # the first is the one before the navigation
            self.assertLessEqual({"purchase", "bundle"}, names)

    def test_the_battle_button_without_a_team_is_20_and_the_gate_is_asked_for_begin_only(self):
        self.world.hide["f5"] = {"field_team"}
        asked = []

        def gate(*_):
            asked.append(self.world.at)
            return None, 3, 5
        with mock.patch.object(macro_stream, "gate", gate):
            code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at battle: needs field_team: not seen in 10 s (exit 20)", out[1])
        self.assertEqual(self.world.taps(), FIELDS)
        self.assertEqual(asked, ["main"])

    def test_a_next_button_without_a_team_on_the_third_field_is_20(self):
        self.world.hide["f3"] = {"field_team"}
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at f3: needs field_team: not seen in 10 s (exit 20)", out[1])
        self.assertEqual(self.world.taps(), ["card", "begin", "next", "next"])
        self.assertEqual(out[0], "route dream-hunt-replay on alpha: 5 of 10 steps, 4 inputs, 0 battles")

    def test_a_team_that_shows_from_the_third_look_on_gets_one_battle_tap(self):
        self.world.late[("f5", "field_team")] = 3      # the look after f4's tap, then two of the battle step
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 0)
        self.assertEqual(self.world.taps(), ONE_PLAY)
        self.assertEqual(self.world.looks["f5"], 5)      # and the look between the gate and the tap

    def test_the_card_below_the_list_is_reached_by_one_swipe(self):
        self.world.at = "list_top"
        self.assertEqual(self.run_macro()[0], 0)
        self.assertEqual([call for call in self.world.calls if call[0] == "swipe"],
                         [("swipe", 540, 1200, 540, 700, 1500)])
        self.assertEqual(self.world.taps(), FIELDS)

    def test_a_screen_that_is_not_expected_is_20_with_no_tap(self):
        self.world.at = "result"
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 20)
        self.assertIn("stopped at list: none of mode_card, mode_list showed in 10 s (exit 20)", out[1])
        self.assertEqual([call for call in self.world.sent() if call[0] in ("tap", "swipe")], [])

    def test_a_screenshot_of_another_size_is_24(self):
        self.world.during["nav", "list", 1] = lambda: setattr(self.world, "size", (1920, 1080))
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("stopped at list: device: the screenshot is 1920x1080, not the route's 1080x1920 (exit 24)",
                      out[1])
        self.assertEqual(self.world.taps(), [])

    def test_a_screenshot_that_fails_is_24(self):
        self.world.fail["shot"] = 3
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("adb exec-out screencap -p failed", out[1])
        self.assertNotIn("battle", self.world.taps())

    def test_adb_failing_on_a_tap_is_24_and_no_further_input(self):
        self.world.fail["tap"] = 3
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("stopped at f1: device: adb shell input failed: device offline (the tap may still have reached "
                      "the client) (exit 24)", out[1])
        self.assertEqual(self.world.count["tap"], 3)
        self.assertEqual(out[0], "route dream-hunt-replay on alpha: 3 of 10 steps, 2 inputs, 0 battles")

    def test_the_matcher_child_dying_or_hanging_mid_run_is_24(self):
        self.world.fail["find"] = 4
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("device: matcher: the matcher child gave no answer in 60 s (exit 24)", out[1])
        self.assertEqual(self.world.count["find"], 4)
        self.assertNotIn("battle", self.world.taps())
        self.assertTrue(self.world.matchers[0].closed)

    def test_the_peek_failing_mid_run_is_22(self):
        self.world.fail["peek"] = 2          # the first peek is step D's
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 22)
        self.assertIn("stopped at card: capture: the capture's tcpdump (pid 4321) is gone (exit 22)", out[1])
        self.assertEqual(self.world.taps(), [])

    def test_the_peek_failing_at_the_gate_is_22_with_no_tap_after_it(self):
        self.assertEqual(self.run_macro("--attempts", "1")[0], 0)
        whole = self.world.calls
        for screen, step, taps in (("hunt_main", "begin", ["card"]), ("prepare_battle", "battle", FIELDS)):
            with self.subTest(step=step):
                before = [call[0] for call in whole[:whole.index(("tap", *POINT[screen]))]]
                self.world.__init__(self.work)
                self.world.fail["peek"] = before.count("peek")    # the gate's own peek
                code, out, _ = self.run_macro("--attempts", "1")
                self.assertEqual(code, 22)
                self.assertIn(f"stopped at {step}: capture:", out[1])
                self.assertEqual(self.world.taps(), taps)

    def test_the_peeks_adb_failing_mid_run_is_24(self):
        self.world.fail["pull"] = 2
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("stopped at card: device: adb pull failed", out[1])
        self.assertEqual(self.world.taps(), [])

    def test_a_peek_that_cannot_be_read_is_22(self):
        def broken(*args):
            if self.world.count["peek"] > 1:
                raise ValueError("a stream file is cut")
            return self.world.read(*args)
        with mock.patch.object(macro_stream, "read", broken):
            code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 22)
        self.assertIn("capture: the peek cannot be read: a stream file is cut", out[1])

    def test_the_seconds_budget_is_23(self):
        self.world.hide["list"] = {"mode_card", "mode_list"}
        code, out, _ = self.run_macro("--seconds", "5")
        self.assertEqual(code, 23)
        self.assertIn("more than 5 s since the start (exit 23)", out[1])
        self.assertEqual(self.world.taps(), [])

    def test_the_call_before_every_tap_and_swipe_is_a_look(self):
        self.world.at = "list_top"
        self.assertEqual(self.run_macro("--attempts", "2")[0], 0)
        calls = self.world.calls
        before = [calls[i - 1][0] for i, call in enumerate(calls) if call[0] in ("tap", "swipe")]
        self.assertEqual(before, ["look"] * 16)

    def test_a_purchase_screen_that_comes_up_while_the_counter_rule_runs_is_21_with_no_tap(self):
        """At Begin Hunt and at Battle."""
        for place, step, taps, rules in (("main", "begin", ["card"], 1), ("f5", "battle", FIELDS, 2)):
            for screen in ("purchase", "bundle"):
                with self.subTest(step=step, screen=screen):
                    self.world.__init__(self.work)
                    self.world.during["rule", place, 1] = self.shows_too(place, screen)
                    code, out, _ = self.run_macro("--attempts", "1")
                    self.assertEqual(code, 21)
                    self.assertIn(f"stopped at {step}: forbidden: {screen} (exit 21)", out[1])
                    self.assertTrue(out[0].endswith("0 battles"))
                    self.assertEqual((self.world.taps(), self.world.count["rule"]), (taps, rules))

    def test_a_signal_while_the_counter_rule_runs_at_begin(self):
        for sig in SIGNALS:
            with self.subTest(signal=sig):
                self.world.__init__(self.work)
                self.world.during["rule", "main", 1] = sig
                code, out, err = self.run_macro("--attempts", "1")
                self.assertEqual((code, err), (130, ""))
                self.assertIn(f"stopped at begin: stopped by signal {int(sig)}: no further input is sent (exit 130)",
                              out[1])
                self.assertEqual((self.world.taps(), self.world.at), (["card"], "main"))
                self.assertTrue(self.world.matchers[0].closed)
                self.assertTrue(self.lock_is_free())

    def test_a_purchase_screen_that_comes_up_during_the_peek_of_card_or_close_is_21(self):
        for place, step, taps in (("list", "card", []), ("result", "close", ONE_PLAY[:-1])):
            for screen in ("purchase", "bundle"):
                with self.subTest(step=step, screen=screen):
                    self.world.__init__(self.work)
                    # the second peek on the place: before it, step D's and the one that saw the battle reply
                    self.world.during["peek", place, 2] = self.shows_too(place, screen)
                    code, out, _ = self.run_macro("--attempts", "1")
                    self.assertEqual(code, 21)
                    self.assertIn(f"stopped at {step}: forbidden: {screen}", out[1])
                    self.assertEqual(self.world.taps(), taps)

    def test_a_login_of_another_account_that_only_the_gates_own_peek_shows_is_13(self):
        # the first peek on each place is a count: the one that saw the card's reply, and the Battle step's own
        for place, step, taps in (("main", "begin", ["card"]), ("f5", "battle", FIELDS)):
            with self.subTest(step=step):
                self.world.__init__(self.work)
                self.world.during["peek", place, 2] = lambda: self.world.logins.append(U_BETA)
                code, out, _ = self.run_macro("--attempts", "1")
                self.assertEqual(code, 13)
                self.assertIn(f"stopped at {step}: the capture holds a login of beta, not of alpha alone (exit 13)",
                              out[1])
                self.assertEqual((self.world.taps(), self.world.passed["peek", place]), (taps, 2))

    def test_a_look_too_old_after_the_gate_of_begin_is_24(self):
        self.world.during["rule", "main", 1] = lambda: self.world.look_cost.update(main=3.5)
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("stopped at begin: the look before the input of begin is 3.5 s old; the limit is 3 s (exit 24)",
                      out[1])
        self.assertEqual((self.world.taps(), self.world.count["rule"]), (["card"], 1))

    def test_a_look_too_old_at_the_battle_step_is_24(self):
        self.world.look_cost["f5"] = 3.5
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 24)
        self.assertIn("stopped at battle: the look before the input of battle is 3.5 s old; the limit is 3 s (exit 24)",
                      out[1])
        self.assertEqual(self.world.taps(), FIELDS)

    def test_a_signal_ends_the_run_with_130_and_no_further_input(self):
        before = [signal.getsignal(sig) for sig in SIGNALS]
        for sig in SIGNALS:
            with self.subTest(signal=sig):
                self.world.__init__(self.work)
                self.world.during["shot", "f2", 1] = sig
                code, out, err = self.run_macro("--attempts", "1")
                self.assertEqual((code, err), (130, ""))
                self.assertTrue(out[0].endswith("0 battles"))
                self.assertRegex(out[1], rf"^stopped at f1: stopped by signal {int(sig)}: no further input is sent "
                                         r"\(exit 130\); screenshot: \S+stop\.png$")
                self.assertTrue(out[-1].startswith("log: "))
                self.assertEqual(self.world.sent()[-1], ("shot",))     # the interrupted screenshot is the last call
                self.assertEqual(self.world.taps(), ["card", "begin", "next"])
                self.assertTrue(self.world.matchers[0].closed)
                self.assertTrue(self.lock_is_free())
                self.assertEqual([signal.getsignal(sig) for sig in SIGNALS], before)
                self.assertIn(f"stop f1: stopped by signal {int(sig)}", Path(out[-1][5:]).read_text("utf-8"))

    def test_sigterm_at_the_first_peek_after_the_battle_tap(self):
        self.world.during["peek", "result", 1] = signal.SIGTERM
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 130)
        self.assertTrue(out[0].endswith("0 battles"))
        self.assertIn("stopped at battle: stopped by signal 15: no further input is sent; the attempt may have been "
                      "used (exit 130)", out[1])
        self.assertIn("free attempts shown by the client's rule: 3 of 5", out)

    def test_sigterm_while_the_result_screen_is_awaited(self):
        self.world.during["shot", "result", 1] = signal.SIGTERM
        code, out, _ = self.run_macro("--attempts", "1")
        self.assertEqual(code, 130)
        self.assertTrue(out[0].endswith("1 battles"))
        self.assertIn("stopped at ended: stopped by signal 15: no further input is sent; the attempt was used "
                      "(exit 130)", out[1])

    def test_a_stdout_that_is_gone_after_the_signal_changes_nothing(self):
        class Gone(io.StringIO):
            def write(self, text):
                raise OSError(5, "Input/output error")
        for event in (("shot", "f2", 1), ("nav", "list", 1)):
            with self.subTest(event=event):
                self.world.__init__(self.work)
                self.world.during[event] = signal.SIGTERM
                with contextlib.redirect_stdout(Gone()), contextlib.redirect_stderr(Gone()):
                    code = macro.main(["run", ROUTE, "--acct", "alpha", "--attempts", "1"])
                    for stream in (sys.stdout, sys.stderr):
                        if not isinstance(stream, Gone):
                            stream.close()              # the null device that took its place
                self.assertEqual(code, 130)
                self.assertTrue(self.world.matchers[0].closed)
                self.assertTrue(self.lock_is_free())
        logs = "".join(path.read_text("utf-8") for path in (self.work / "macros" / "runs").glob("*/log.txt"))
        self.assertIn("stopped by signal 15: no further input is sent", logs)

    def test_a_peek_that_does_not_read_mid_run_is_22(self):
        for error in (OSError("disk full"), ValueError("not a pcap"), struct.error("unpack requires 16 bytes")):
            for event, step, end in ((("peek", "list", 2), "card", ""),
                                     (("peek", "result", 1), "battle", "; the attempt may have been used")):
                with self.subTest(error=type(error).__name__, step=step):
                    self.world.__init__(self.work)
                    self.world.during[event] = raising(error)
                    code, out, err = self.run_macro("--attempts", "1")
                    self.assertEqual((code, err), (22, ""))
                    self.assertIn(f"stopped at {step}: capture: the peek failed: {type(error).__name__}: {error}{end} "
                                  "(exit 22)", out[1])
                    self.assertTrue(out[-1].startswith("log: "))
                    self.assertTrue(self.lock_is_free())

    def test_adbs_error_text_that_names_the_device(self):
        for kind in ("tap", "shot", "pull"):
            with self.subTest(kind=kind):
                self.world.__init__(self.work)
                self.world.adb_says = f"error: device '{S_ALPHA}' not found, nor emulator-5554 nor 10.1.1.1:5555"
                self.world.fail[kind] = 2
                code, out, _ = self.run_macro("--attempts", "1")
                self.assertEqual(code, 24)
                self.assertIn("error: device 'the device of alpha' not found, nor <device> nor <device>", out[1])

    def second_signal(self, arm):
        """SIGTERM during a screenshot on field 2, then a SIGINT that `arm` places. The first one's stop stands."""
        before = [signal.getsignal(sig) for sig in SIGNALS]
        sent = []

        def interrupt():
            if not sent:
                sent.append(signal.SIGINT)
                os.kill(os.getpid(), signal.SIGINT)
                time.sleep(0.05)
        self.world.during["shot", "f2", 1] = signal.SIGTERM
        with arm(interrupt):
            code, out, err = self.run_macro("--attempts", "1")
        self.assertEqual((code, err, len(sent)), (130, "", 1))
        self.assertTrue(out[0].startswith("route dream-hunt-replay on alpha: "))
        self.assertIn("stopped at f1: stopped by signal 15: no further input is sent (exit 130)", out[1])
        self.assertTrue(out[-1].startswith("log: "))
        self.assertTrue(self.world.matchers[0].closed)
        self.assertTrue(self.lock_is_free())
        self.assertEqual([signal.getsignal(sig) for sig in SIGNALS], before)
        log = (self.run_folder() / "log.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("stop f1: stopped by signal 15", log[-2])
        self.assertIn(" timing: looks ", log[-1])           # nothing of the second signal after it
        self.assertEqual(self.world.taps(), ["card", "begin", "next"])

    def test_a_second_signal_while_the_matcher_is_closed_changes_nothing(self):
        def arm(interrupt):
            self.world.on_close = interrupt
            return contextlib.nullcontext()
        self.second_signal(arm)

    def test_a_second_signal_while_the_summary_is_printed_changes_nothing(self):
        real = macro.tell

        def arm(interrupt):
            def tell(*args, **kwargs):
                interrupt()
                return real(*args, **kwargs)
            return mock.patch.object(macro, "tell", tell)
        self.second_signal(arm)

    def test_ten_attempts_fit_the_default_time_budget_and_not_900_s(self):
        """With a battle that takes time: the result screen shows after 115 looks, one a second."""
        for argv, want in (((), 0), (("--seconds", "900"), 23)):
            with self.subTest(argv=argv):
                self.world.__init__(self.work)
                self.world.left = self.world.most = 10
                self.world.late["result", "battle_ended"] = 115
                code, out, _ = self.run_macro("--attempts", "10", *argv)
                self.assertEqual(code, want)
                if not argv:
                    self.assertTrue(out[0].endswith(" 10 battles"))
                    self.assertGreater(self.world.t, 1150)
                    continue
                self.assertIn(len(self.world.battles), range(1, 10))
                self.assertIn("stopped at ended: more than 900 s since the start; the attempt was used (exit 23)",
                              out[1])
                first = Path(out[-1][5:]).read_text("utf-8").splitlines()[0]
                self.assertTrue(first.endswith(
                    " attempts asked: 10 (--seconds 900 is below the default for 10 attempts, 3300 s: the run may stop "
                    "with 23 inside an attempt)"), first)

    def test_every_attempt_asked_fits_the_input_budget(self):
        """The inputs only: the made-up battle takes no time here."""
        real, handed = routes.run, []

        def run(route, screen, device, stream, clock, limits, **kwargs):
            handed.append(limits.inputs)
            return real(route, screen, device, stream, clock, limits, **kwargs)
        for attempts, inputs in ((6, 47), (10, 75)):
            with self.subTest(attempts=attempts), mock.patch.object(routes, "run", run):
                self.world.__init__(self.work)
                self.world.left = self.world.most = 10
                code, out, _ = self.run_macro("--attempts", attempts)
                self.assertEqual(code, 0)
                self.assertTrue(out[0].endswith(f"{attempts} battles"))
                self.assertEqual((len(self.world.battles), handed.pop()), (attempts, inputs))

    def test_the_log_ends_with_the_timing_line(self):
        self.world.look_cost["f5"] = 1.5
        self.assertEqual(self.run_macro("--attempts", "2")[0], 0)
        last = (self.run_folder() / "log.txt").read_text(encoding="utf-8").splitlines()[-1]
        count = self.world.count
        self.assertTrue(last.endswith(f" timing: looks {count['shot'] - 1}, slowest 1.5 s; peeks {count['peek']}, "
                                      f"slowest 0.0 s; rule child {count['rule']}, slowest 0.0 s"), last)
        self.assertEqual(count["rule"], 4)

    def test_the_run_folder_holds_the_log_the_last_shot_of_each_step_and_the_stop_shot(self):
        self.world.hide["f3"] = {"field_team"}
        code, out, _ = self.run_macro("--attempts", "1")
        folder = self.run_folder()
        self.assertEqual(folder.parent, self.work / "macros" / "runs")
        self.assertRegex(folder.name, r"^\d{8}T\d{6}Z-dream-hunt-replay-alpha$")
        self.assertEqual(sorted(path.name for path in folder.iterdir()),
                         ["before-nav.png", "begin.png", "card.png", "f1.png", "f2.png", "f3.png", "list.png",
                          "log.txt", "look.png", "nav.txt", "stop.png"])
        self.assertEqual((folder / "stop.png").read_bytes(), PNG)
        log = (folder / "log.txt").read_text(encoding="utf-8").splitlines()
        self.assertTrue(log[0].endswith(" attempts asked: 1"))
        self.assertIn("nav battle_modes_screen: ended with exit 0", log[2])
        self.assertTrue(any(line.endswith("tap card: 300, 400") for line in log))
        self.assertTrue(log[-2].endswith("stop f3: needs field_team: not seen in 10 s (code 20)"))
        self.assertIn(" timing: looks ", log[-1])
        for line in log:
            self.assertNotIn(str(U_ALPHA), line)
            self.assertNotIn(S_ALPHA, line)

    def test_the_log_says_what_the_gate_and_the_report_answered(self):
        self.run_macro("--attempts", "1", "--want", self.want())
        log = (self.run_folder() / "log.txt").read_text(encoding="utf-8")
        self.assertIn("gate begin: shown 3 of 5", log)
        self.assertIn("gate battle: shown 3 of 5", log)
        self.world.__init__(self.work)
        self.world.left = 0
        _, out, _ = self.run_macro("--attempts", "1")
        self.assertIn("gate begin: no free attempt left by the client's rule (shown 0 of 5)",
                      Path(out[-1][5:]).read_text("utf-8"))
        self.assertIn("played: sent = file: 1 of 1 fields", log)

    def test_the_inputs_go_through_input_args(self):
        device = macro.Inputs()
        with self.assertRaisesRegex(routes.DeviceError, "tap takes 2 whole numbers: nothing was sent"):
            device.tap(-1, 5)
        with self.assertRaisesRegex(routes.DeviceError, "swipe takes 4 or 5 whole numbers: nothing was sent"):
            device.swipe(1, 2, 3, 4, 123456)
        self.assertEqual(self.world.calls, [])


# ------------------------------------------------------------------------------- the signals and a real child

class SignalAndChild(unittest.TestCase):
    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "no SIGHUP on this platform")
    def test_sighup_ends_the_navigation_child(self):
        """A SIGHUP must not end the run and leave the child tapping."""
        with tempfile.TemporaryDirectory() as folder:
            pid_file = Path(folder) / "pid"
            (Path(folder) / "sleeps_for_the_test.py").write_text(
                "import os, sys, time\n"
                "with open(sys.argv[1] + '.new', 'w') as f:\n    f.write(str(os.getpid()))\n"
                "os.replace(sys.argv[1] + '.new', sys.argv[1])\ntime.sleep(60)\n", encoding="utf-8", newline="\n")
            sent = []

            def hang_up():
                for _ in range(1500):
                    if pid_file.exists():
                        sent.append(time.monotonic())
                        os.kill(os.getpid(), signal.SIGHUP)
                        return
                    time.sleep(0.02)
            with mock.patch.dict(os.environ, {"PYTHONPATH": folder}):
                with self.assertRaises(macro.Interrupted) as caught, macro.signals_stop():
                    thread = threading.Thread(target=hang_up, daemon=True)
                    thread.start()
                    srv_run.py("sleeps_for_the_test", str(pid_file), timeout=60)
            self.assertLess(time.monotonic() - sent[0], 5)
            self.assertEqual(caught.exception.code, 130)
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid_file.read_text()), 0)


class Clean(unittest.TestCase):
    NAMES = {S_ALPHA: "alpha", S_BETA: "beta"}

    def test_what_is_replaced_and_what_is_not(self):
        for text, want in (
                (f"device '{S_ALPHA}' offline", "device 'the device of alpha' offline"),
                (f"{S_ALPHA}, {S_BETA}.", "the device of alpha, the device of beta."),
                (f"at {S_ALPHA}1", "at <device>"),               # a longer port is another device
                ("at 10.1.1.1:5555.", "at <device>."), ("tcp:10.1.1.1:5555", "tcp:<device>"),
                ("localhost:5555", "<device>"), ("emulator-5554 offline", "<device> offline"),
                ("stop f1: needs field_1 (exit 20)",) * 2, (f"uid {U_ALPHA}",) * 2, ("",) * 2):
            with self.subTest(text=text):
                self.assertEqual(macro.clean(text, self.NAMES), want)

    def test_a_time_is_not_a_device(self):
        for text in ("10:11:12", "9:05", "2030-01-01 10:11:12 UTC", "2030-01-01T10:11:12Z"):
            with self.subTest(text=text):
                self.assertEqual(macro.clean(text, self.NAMES), text)
        for text, want in ((S_ALPHA, "the device of alpha"), ("10.1.1.1:5555", "<device>"),
                           ("localhost:5555", "<device>"), ("host-1:5555", "<device>"), ("emulator-5554", "<device>"),
                           ("tcp:10.1.1.1:5555", "tcp:<device>"),
                           (f"at 10:11:12 {S_ALPHA} was gone", "at 10:11:12 the device of alpha was gone")):
            with self.subTest(text=text):
                self.assertEqual(macro.clean(text, self.NAMES), want)

    def test_a_report_line_with_a_time_is_printed_unchanged(self):
        line = "battle 1 of 1: alpha, 2030-01-01 10:11:12 UTC, 5 fields"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            macro.tell(line, self.NAMES)
        self.assertEqual(out.getvalue(), line + "\n")


# -------------------------------------------------------------------------------------------- the rule's child

class RuleChild(unittest.TestCase):
    """Open point of step 14a: the counter rule must run on the pack the device's client runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "work"
        patch = mock.patch.object(capture_coverage, "main_work", lambda: self.work)
        patch.start()
        self.addCleanup(patch.stop)
        self.seen = []

    def child(self, code, out, err=""):
        def run(argv, **kwargs):
            self.seen.append((argv, kwargs))
            return subprocess.CompletedProcess(argv, code, out, err)
        return mock.patch.object(subprocess, "run", run)

    def test_the_child_gets_no_work_dir_variable_and_runs_in_the_repository(self):
        answer = json.dumps({"shown": 2, "max": 5, "pack": HOT}) + "\n"
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work), "KEPT": "yes"}), self.child(0, answer):
            self.assertEqual(macro_stream.client_shown(CD, 2, 0, 100, run=macro.rule_child), (2, 5))
        argv, kwargs = self.seen[0]
        self.assertEqual(argv[1:], ["-m", "tools.macro_stream", "shown", str(CD), "2", "0", "100"])
        self.assertNotIn("GAMELAB_WORK_DIR", kwargs["env"])
        self.assertEqual(kwargs["env"]["KEPT"], "yes")
        self.assertEqual((kwargs["cwd"], kwargs["timeout"]), (REPO, macro_stream.CHILD_SECONDS))

    def test_an_answer_from_another_pack_is_no_count(self):
        for answer in ({"pack": "work"}, {"pack": "elsewhere"}, {"pack": None}, {}):
            with self.subTest(answer=answer):
                out = json.dumps({"shown": 2, "max": 5, **answer})
                with self.child(0, out), self.assertRaisesRegex(ValueError, "not on the hot-update pack " + HOT):
                    macro_stream.client_shown(CD, 2, 0, 100, run=macro.rule_child)

    def test_an_answer_that_is_no_json_object_is_no_count(self):
        for out in ("not JSON", "", "[1]"):
            with self.subTest(out=out):
                with self.child(0, out), self.assertRaisesRegex(ValueError, "printed no count"):
                    macro_stream.client_shown(CD, 2, 0, 100, run=macro.rule_child)

    def test_a_child_that_fails_keeps_its_reason(self):
        with self.child(1, "", "no ParamCD row for counter 7\n"), self.assertRaisesRegex(ValueError, "no ParamCD row"):
            macro_stream.client_shown(CD, 2, 0, 100, run=macro.rule_child)

    def test_the_gate_stops_on_an_answer_from_another_pack(self):
        seen = macro_stream.Seen([U_ALPHA], [played.Panel(T0, 1, 2, 0, U_ALPHA, CD)], [], 0)
        answer = json.dumps({"shown": 2, "max": 5, "pack": "work"})
        with self.child(0, answer):
            stop, shown, most = macro_stream.gate(
                seen, 0, lambda *counter: macro_stream.client_shown(*counter, run=macro.rule_child))
        self.assertEqual((stop[0], shown, most), (22, None, None))
        self.assertIn("the counter rule ran on the pack work, not on the hot-update pack", stop[1])


class RuleChildOnTheWorkFolder(unittest.TestCase):
    """The real child, with `GAMELAB_WORK_DIR` naming the main work folder as step A allows. Skips without the work
    folder, its hot-update pack or a recorded panel reply."""

    def test_the_rule_runs_on_the_hot_update_pack_whatever_the_variable_says(self):
        work = capture_coverage.main_work()
        hot = paths.hotupdate_work_dir(work)
        if not (work / "keys" / "request.key").is_file():
            self.skipTest("no work folder or no request key")
        folders, _ = real_captures.named("test_macro_cli")
        if not folders:
            self.skipTest(real_captures.needs("test_macro_cli"))
        if not (hot / "igame" / "Src" / "game_base.luae").is_file():
            self.skipTest("no decoded hot-update pack beside the work folder")
        try:
            known = registry.load(work / "keys")
            pool, key = played._pool_key()
        except (OSError, ValueError):
            self.skipTest("no decoded pack or no readable registry in the work folder")
        uids = set(accounts.folder_uids(folders[0], pool, key, gate_only=True)) & set(known.values())
        panels = [p for uid in uids for p in macro_stream.read(folders[:1], pool, key, 94, uid).panels]
        if not panels:
            self.skipTest("no panel reply of the account in the recorded play")
        day = 20000 * 86400
        counter = panels[-1].name, 3, day, day + 60
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}):
            code, out, _ = macro_stream._child(
                [sys.executable, "-m", "tools.macro_stream", "shown", *map(str, counter)], 120)
            plain = json.loads(out.strip().splitlines()[-1])["pack"] if code == 0 else None
            shown, most = macro_stream.client_shown(*counter, run=macro.rule_child)
        print(f"\nwith the variable on the main work folder: the plain child runs on {plain}, rule_child on "
              f"{hot.name}; shown {shown} of {most}")
        self.assertEqual(plain, work.name)       # the defect: the base pack
        self.assertEqual(shown, 3)               # rule_child accepted the answer, so its pack was the hot-update one
        self.assertGreaterEqual(most, shown)


# ---------------------------------------------------------------------------------------- the matcher's waits

HANGS = """\
import json, os, sys, time
mode = os.environ["HANGS"]
if mode == "before_ready":
    time.sleep(60)
print(json.dumps({"ready": True}), flush=True)
for number, line in enumerate(sys.stdin):
    if mode == "on_request" or (mode == "on_second" and number == 1):
        time.sleep(60)
    print(json.dumps({"ok": True, "size": [40, 60], "hits": {}}), flush=True)
"""


class MatcherWaits(unittest.TestCase):
    """Open point of step 12b: no wait on the matcher child is without a limit."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        script = self.dir / "hangs.py"
        script.write_text(HANGS, encoding="utf-8", newline="\n")
        patch = mock.patch.object(macro, "RUNNER", script)
        patch.start()
        self.addCleanup(patch.stop)

    def matcher(self, mode, seconds):
        with mock.patch.dict(os.environ, {"HANGS": mode}):
            made = macro.Matcher(self.dir, sys.executable, seconds=seconds)
        self.addCleanup(made.close)
        return made

    def test_the_limit_is_a_named_constant_and_the_default(self):
        self.assertEqual(macro.ANSWER_SECONDS, 60.0)
        made = self.matcher("never", 5)
        self.assertEqual(made.seconds, 5)
        with mock.patch.dict(os.environ, {"HANGS": "never"}):
            default = macro.Matcher(self.dir, sys.executable)
        self.addCleanup(default.close)
        self.assertEqual(default.seconds, macro.ANSWER_SECONDS)
        self.assertEqual(default.find(self.dir / "shot.png", []), ((40, 60), {}))

    def test_a_child_that_never_says_ready_is_killed(self):
        began = time.monotonic()
        with mock.patch.dict(os.environ, {"HANGS": "before_ready"}), \
                mock.patch.object(subprocess, "Popen", self.keep(subprocess.Popen)), \
                self.assertRaisesRegex(macro.MatcherError, r"gave no answer in 0\.5 s"):
            macro.Matcher(self.dir, sys.executable, seconds=0.5)
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(self.child.wait(timeout=10), -signal.SIGKILL)

    def keep(self, popen):
        def start(*args, **kwargs):
            self.child = popen(*args, **kwargs)
            return self.child
        return start

    def test_a_child_that_hangs_on_a_request_is_killed_and_the_next_find_raises_too(self):
        made = self.matcher("on_request", 0.5)
        began = time.monotonic()
        with self.assertRaisesRegex(macro.MatcherError, r"gave no answer in 0\.5 s"):
            made.find(self.dir / "shot.png", [])
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(made.child.wait(timeout=10), -signal.SIGKILL)
        with self.assertRaisesRegex(macro.MatcherError, "the matcher child ended"):
            made.find(self.dir / "shot.png", [])
        self.assertEqual(made.close(), -signal.SIGKILL)

    def test_a_child_that_answers_in_time_is_not_disturbed(self):
        made = self.matcher("on_second", 20)
        self.assertEqual(made.find(self.dir / "shot.png", []), ((40, 60), {}))
        self.assertIsNone(made.child.poll())
        made.seconds = 0.5
        with self.assertRaisesRegex(macro.MatcherError, "gave no answer"):
            made.find(self.dir / "shot.png", [])


# ----------------------------------------------------------------------------------------------- the route file

class RouteFile(unittest.TestCase):
    """Open point of step 12c: the committed route loads on a bare runner (it names templates, it holds none)."""

    def setUp(self):
        self.route = routes.load(ROUTE_FILE)

    def test_its_name_mode_size_and_stops(self):
        route = self.route
        self.assertEqual((route.name, route.mode, route.size), (ROUTE, 94, SIZE))
        self.assertEqual(route.forbidden, ("purchase", "confirm_dialog", "bundle"))
        self.assertEqual(route.halt, ())
        self.assertEqual(route.again, "begin")

    def test_its_purchase_and_dialog_screens(self):
        """`dream_realm/buy` is the check button of any confirm dialog (0.995 or more on 22 recorded ones), so it is
        no sign of a purchase; `purchase` comes first in `forbidden`: a dialog that also shows a price is one."""
        screens = {screen.name: screen for screen in self.route.screens}
        purchase, dialog, nav = screens["purchase"], screens["confirm_dialog"], screens["nav_confirm"]
        self.assertEqual(purchase.any, ("battle/spend", "battle/gold", "popup/quick_purchase"))
        self.assertEqual((dialog.any, dialog.threshold), (("dream_realm/buy",), 0.9))
        self.assertEqual(nav.any, ("navigation/confirm", "navigation/confirm_text"))
        self.assertLessEqual(nav.threshold, 0.7)
        self.assertEqual([purchase.region, dialog.region, nav.region], [None] * 3)
        self.assertNotIn("nav_confirm", self.route.forbidden + self.route.halt)
        for step in self.route.steps:
            self.assertFalse({"confirm_dialog", "nav_confirm"} & set(step.expect + step.need + step.then + step.on))

    def test_its_spending_step_needs_the_team_and_a_battle_reply(self):
        spenders = [step for step in self.route.steps if step.spends]
        self.assertEqual([step.id for step in spenders], ["battle"])
        self.assertEqual(spenders[0].need, ("field_team", "field_5"))
        self.assertEqual(spenders[0].reply, "battle")

    def test_begin_is_the_guarded_step_and_the_one_each_attempt_starts_from(self):
        self.assertEqual([step.id for step in self.route.steps if step.guarded], ["begin"])
        self.assertEqual(self.route.again, "begin")

    def test_every_field_step_needs_the_team_and_its_own_ring_and_leads_to_the_next_ring(self):
        fields = [step for step in self.route.steps if step.id in ("f1", "f2", "f3", "f4")]
        self.assertEqual(len(fields), 4)
        for k, step in enumerate(fields, 1):
            self.assertEqual((step.id, step.expect, step.need, step.then),
                             (f"f{k}", ("prepare_next",), ("field_team", f"field_{k}"), (f"field_{k + 1}",)))

    def test_no_tap_step_waits_for_a_screen_it_already_asked_for(self):
        for step in self.route.steps:
            if step.kind == "tap":
                self.assertFalse(set(step.then) & set(step.expect + step.need), step.id)

    def test_the_five_field_screens_share_one_template_in_five_regions_that_do_not_overlap(self):
        screens = {screen.name: screen for screen in self.route.screens}
        fields = [screens[f"field_{k}"] for k in range(1, 6)]
        self.assertEqual({screen.any for screen in fields}, {("gamelab/tab_ring",)})
        for left, right in zip(fields, fields[1:]):
            self.assertLess(left.region[2], right.region[0])    # tab k + 1 begins right of the end of tab k

    def test_the_thresholds_of_the_ring_and_the_team_stay_above_what_other_shots_score(self):
        screens = {screen.name: screen for screen in self.route.screens}
        for k in range(1, 6):
            with self.subTest(field=k):
                self.assertGreaterEqual(screens[f"field_{k}"].threshold, 0.8,
                                        "the ring scores up to 0.653 on a tab that is not selected (the route file)")
        self.assertGreaterEqual(screens["field_team"].threshold, 0.9,
                                "the K scores up to 0.573 on a shot without it (the route file)")

    def the_table_names_what_the_source_names(self, table):
        source = REPO / "third_party" / "adb_auto_player" / "games" / "afk_journey" / "navigation.py"
        function = next(node for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
                        if isinstance(node, ast.FunctionDef) and node.name == "_get_overview_navigation_templates")
        listed = next(node.value for node in ast.walk(function) if isinstance(node, ast.Return))
        names = [name.removesuffix(".png") for name in ast.literal_eval(listed)]
        self.assertEqual(len(names), 18)
        self.assertEqual(set(names) ^ set(table), set(),
                         "in one of the navigation's source and NAV_TEMPLATES only: read what its loop does on it")

    def test_what_adbautoplayers_navigation_presses_is_what_was_read_in_its_source(self):
        table = macro.NAV_TEMPLATES
        self.the_table_names_what_the_source_names(table)
        with self.assertRaisesRegex(AssertionError, "battle/copy"):
            self.the_table_names_what_the_source_names({name: does for name, does in table.items()
                                                        if name != "battle/copy"})
        self.assertEqual(Counter(table.values()), {"done": 2, "homestead": 3, "centre": 1, "confirm": 1, "back": 2,
                                                   "two taps": 1, "tap": 8})
        confirms = tuple(name for name, does in table.items() if does == "confirm")
        self.assertEqual(macro.NAV_PRESSES, confirms + ("navigation/confirm_text",))
        self.assertEqual(macro.NAV_PRESSES, ("navigation/confirm", "navigation/confirm_text"))
        self.assertLess(macro.NAV_REFUSE, 0.8)
        self.assertEqual(macro.nav_screens(self.route), (["nav_confirm"], []))

    def test_it_passes_the_route_checks_of_step_a(self):
        route = self.route
        self.assertLessEqual({step.reply for step in route.steps if step.reply}, set(macro.SIGNALS))
        self.assertIn(route.start.removeprefix("nav:"), autoplay_nav.DESTINATIONS)
        self.assertTrue(emu.NAME.fullmatch(route.name + "-acct2"))

    def test_no_step_taps_on_a_forbidden_screen_and_the_purchase_screen_has_no_region(self):
        purchase = next(screen for screen in self.route.screens if screen.name == "purchase")
        self.assertIsNone(purchase.region)
        for step in self.route.steps:
            self.assertFalse(set(step.expect + step.need + step.then + step.on) & set(self.route.forbidden))


if __name__ == "__main__":
    unittest.main()
