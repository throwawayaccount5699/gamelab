"""tools.capture_run: which streams of a capture are the gate (SRV-15)."""
import contextlib
import io
import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import wire
from gamelab.paths import REPO_ROOT
from gamelab.framing import Framing
from tests.test_server import KEY, client_frame
from tools import capture_run


class GateStreams(unittest.TestCase):
    def test_only_connections_that_carry_a_conn_request(self):
        f = Framing("len:u32be")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "000_a-b_up.bin").write_bytes(f.encode(client_frame(1015, 1, b"", 1))
                                               + f.encode(client_frame(11, 11, b"", 2)))  # a conn request: gate
            (d / "001_a-c_up.bin").write_bytes(f.encode(client_frame(1015, 1, b"", 1)))  # game requests, no conn
            (d / "002_a-d_up.bin").write_bytes(b"GET / HTTP/1.1\r\n\r\n")  # not this protocol
            (d / "003_a-e_up.bin").write_bytes(f.encode(b"\x00" + wire.f_varint(10, 1)))  # world map
            self.assertEqual(capture_run.gate_dn_streams(d, KEY), [d / "000_a-b_dn.bin"])


GOOD = ('[device]\nid = "127.0.0.1:16384"\n[advanced]\nauto_resolve_device = false\n'
        '[wireless_debugging]\nenabled = false\n')


def make_config(root, adb=GOOD, kiri=True):
    root = Path(root)
    (root / "ADB.toml").write_text(adb, encoding="utf-8")
    if kiri:
        (root / "AFKJourney.toml").write_text("", encoding="utf-8")
    return root


class Steps(unittest.TestCase):
    def test_accept(self):
        self.assertEqual(capture_run.parse_step("sleep:1"), ("sleep", (1,)))
        self.assertEqual(capture_run.parse_step("sleep:900"), ("sleep", (900,)))
        self.assertEqual(capture_run.parse_step("tap:0,0"), ("tap", (0, 0)))
        self.assertEqual(capture_run.parse_step("tap:850,1780"), ("tap", (850, 1780)))
        self.assertEqual(capture_run.parse_step("AFKJStartGame"), ("autoplay", "AFKJStartGame"))

    def test_nav_and_abandon_accept(self):
        self.assertEqual(capture_run.parse_step("nav:afk_stages_screen"), ("nav", ("afk_stages_screen",)))
        self.assertEqual(capture_run.parse_step("nav:season_afk_prepare"), ("nav", ("season_afk_prepare",)))
        self.assertEqual(capture_run.parse_step("abandon:850,1780"), ("abandon", (850, 1780)))

    def test_nav_and_abandon_reject(self):
        for bad in ("nav:", "nav:nowhere", "abandon:850", "abandon:1,2,3", "abandon:-1,5", "abandon:a,b",
                    "abandon:", "abandon:10000,1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                capture_run.parse_step(bad)

    def test_reject(self):
        for bad in ("sleep:0", "sleep:901", "sleep:", "sleep:x", "tap:850", "tap:1,2,3", "tap:-1,5", "tap:a,b",
                    "tap:10000,1", "other:1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                capture_run.parse_step(bad)


class Config(unittest.TestCase):
    def test_good(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(capture_run.config_problem(make_config(d)))

    def test_problems(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("not a folder", capture_run.config_problem(Path(d) / "nope"))
            self.assertIn("ADB.toml", capture_run.config_problem(d))
            make_config(d, kiri=False)
            self.assertIn("AFKJourney.toml", capture_run.config_problem(d))
            make_config(d, adb=GOOD.replace("16384", "5555"))
            self.assertIn("tools.emu checks", capture_run.config_problem(d))

    def test_inside_repo(self):
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as d:
            self.assertIn("inside the source tree", capture_run.config_problem(make_config(d)))


class Main(unittest.TestCase):
    """main() with every adb, autoplay and capture call mocked: nothing touches a device."""

    def run_main(self, argv, nav_exit=0, tap_exit=0, sleep_raises=False, running=False, signal_in_stop=False,
                 out=None):
        calls, shots, sleeps, stopped, timeouts = [], [], [], [], {}
        self.stopped, self.timeouts = stopped, timeouts

        def fake_sleep(n):
            sleeps.append(n)
            if sleep_raises:
                raise SystemExit("stopped by signal 15; cleaning up")

        def fake_py(*args, timeout=None):
            calls.append(args)
            timeouts[args] = timeout
            if args == ("tools.emu", "stop") and signal_in_stop:
                os.kill(os.getpid(), signal.SIGTERM)  # while the stop runs: must not end the run
                stopped.append(True)
            if args[:3] == ("tools.autoplay", "nav", "season_afk_prepare"):
                return nav_exit
            if args[:2] == ("tools.emu", "tap") and args[2:] == ("850", "1780"):
                return tap_exit
            if args[:2] == ("tools.autoplay", "Bad"):
                return 1
            return 1 if args[:2] == ("tools.emu", "tap") and "9" in args else 0

        with tempfile.TemporaryDirectory() as d, mock.patch.object(capture_run, "work_dir", lambda *_: Path(d)), \
                mock.patch.object(capture_run, "py", fake_py), \
                mock.patch.object(capture_run, "client_running", lambda: running), \
                mock.patch.object(capture_run.time, "sleep", fake_sleep), \
                mock.patch.object(capture_run.subprocess, "run"), \
                mock.patch.object(capture_run, "gate_ids", return_value=set()), \
                mock.patch.object(capture_run, "gate_dn_streams", return_value=[]), \
                mock.patch("gamelab.server.codec.request_key", return_value=KEY), \
                contextlib.redirect_stdout(out if out is not None else io.StringIO()):
            (Path(d) / "streams").mkdir()
            try:
                code = capture_run.main(argv)
            except SystemExit as e:
                code = e.code
        return code, calls, sleeps

    def test_same_command_three_screenshots(self):
        code, calls, _ = self.run_main(["x", "Arena", "Arena", "Arena"])
        shots = [c[2] for c in calls if c[:2] == ("tools.emu", "screenshot")]
        self.assertEqual(code, 0)
        self.assertEqual(shots, ["capture-x-01-Arena", "capture-x-02-Arena", "capture-x-03-Arena"])

    def test_timed_steps(self):
        code, calls, sleeps = self.run_main(["x", "sleep:1", "tap:850,1780", "sleep:900"])
        self.assertEqual(code, 0)
        self.assertEqual(sleeps, [1, 900])
        self.assertIn(("tools.emu", "tap", "850", "1780"), calls)

    def test_no_config_dir_no_flag(self):
        _, calls, _ = self.run_main(["x", "Arena"])
        auto = [c for c in calls if c[0] == "tools.autoplay"]
        self.assertEqual(auto, [("tools.autoplay", "Arena", "--online")])

    def test_config_dir_passed(self):
        with tempfile.TemporaryDirectory() as d:
            make_config(d)
            _, calls, _ = self.run_main(["x", "Arena", "--config-dir", d])
        self.assertEqual([c for c in calls if c[0] == "tools.autoplay"],
                         [("tools.autoplay", "Arena", "--online", "--config-dir", d)])

    def test_bad_step_starts_nothing(self):
        code, calls, _ = self.run_main(["x", "Arena", "sleep:0"])
        self.assertIn("step 2", str(code))
        self.assertEqual(calls, [])

    def test_bad_config_starts_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            code, calls, _ = self.run_main(["x", "Arena", "--config-dir", d])
        self.assertIn("ADB.toml", str(code))
        self.assertEqual(calls, [])

    def test_failed_tap_exits_1_and_stops_capture(self):
        code, calls, _ = self.run_main(["x", "tap:9,9"])
        self.assertEqual(code, 1)
        self.assertIn(("tools.emu", "capture", "stop", "x"), calls)

    def test_nothing_runs_after_a_failed_autoplay_step(self):
        code, calls, sleeps = self.run_main(["x", "Bad", "Arena", "tap:1,1", "sleep:5"])
        self.assertEqual(code, 1)
        self.assertEqual([c for c in calls if c[0] == "tools.autoplay"], [("tools.autoplay", "Bad", "--online")])
        self.assertNotIn(("tools.emu", "tap", "1", "1"), calls)
        self.assertEqual(sleeps, [])
        self.assertIn(("tools.emu", "capture", "stop", "x"), calls)

    def test_nothing_runs_after_a_failed_tap(self):
        code, calls, sleeps = self.run_main(["x", "tap:9,9", "Arena", "tap:1,1", "sleep:5"])
        self.assertEqual(code, 1)
        self.assertEqual([c for c in calls if c[0] == "tools.autoplay"], [])
        self.assertNotIn(("tools.emu", "tap", "1", "1"), calls)
        self.assertEqual(sleeps, [])

    PAIR = ["nav:season_afk_prepare", "abandon:850,1780"]

    def test_nav_runs_autoplay_nav_online(self):
        code, calls, _ = self.run_main(["x", "nav:afk_stages_screen"])
        self.assertEqual(code, 0)
        self.assertEqual([c for c in calls if c[0] == "tools.autoplay"],
                         [("tools.autoplay", "nav", "afk_stages_screen", "--online")])

    def test_nav_passes_config_dir(self):
        with tempfile.TemporaryDirectory() as d:
            make_config(d)
            _, calls, _ = self.run_main(["x", "nav:season_afk_prepare", "--config-dir", d])
        self.assertEqual([c for c in calls if c[0] == "tools.autoplay"],
                         [("tools.autoplay", "nav", "season_afk_prepare", "--online", "--config-dir", d)])

    def test_abandon_taps_waits_then_stops_without_a_screenshot_between(self):
        code, calls, sleeps = self.run_main(["x", *self.PAIR])
        self.assertEqual(code, 0)
        self.assertEqual(sleeps, [2])
        i = calls.index(("tools.emu", "tap", "850", "1780"))
        self.assertEqual(calls[i + 1], ("tools.emu", "stop"))
        self.assertEqual(calls[i - 1][:2], ("tools.emu", "screenshot"))  # the nav step's own, before the tap

    def test_pair_repeated_six_times(self):
        code, calls, sleeps = self.run_main(["x", *(self.PAIR * 6)])
        self.assertEqual(code, 0)
        self.assertEqual(calls.count(("tools.emu", "tap", "850", "1780")), 6)
        self.assertEqual(calls.count(("tools.emu", "stop")), 6)
        self.assertEqual(sleeps, [2] * 6)

    def test_abandon_rejected_before_the_capture_when_not_after_prepare(self):
        for argv in (["abandon:850,1780"], ["nav:afk_stages_screen", "abandon:850,1780"],
                     ["nav:season_afk_prepare", "sleep:1", "abandon:850,1780"],
                     ["nav:season_afk_prepare", "abandon:850,1780", "abandon:850,1780"]):
            code, calls, _ = self.run_main(["x", *argv])
            with self.subTest(argv=argv):
                self.assertIn("must directly follow nav:season_afk_prepare", str(code))
                self.assertEqual(calls, [])

    def test_bad_nav_and_abandon_syntax_start_nothing(self):
        for bad in ("nav:", "nav:nowhere", "abandon:850", "abandon:1,2,3", "abandon:-1,5", "abandon:a,b", "abandon:"):
            code, calls, _ = self.run_main(["x", "nav:season_afk_prepare", bad])
            with self.subTest(bad=bad):
                self.assertIn(bad if bad != "abandon:" else "step 2", str(code))
                self.assertEqual(calls, [])

    def test_failed_nav_ends_the_run_with_no_tap_and_no_abandon(self):
        code, calls, sleeps = self.run_main(["x", "nav:season_afk_prepare", "abandon:850,1780"], nav_exit=5)
        self.assertEqual(code, 1)
        self.assertNotIn(("tools.emu", "tap", "850", "1780"), calls)
        self.assertNotIn(("tools.emu", "stop"), calls)
        self.assertEqual(sleeps, [])
        self.assertIn(("tools.emu", "capture", "stop", "x"), calls)

    def test_timed_out_nav_ends_the_run(self):
        code, calls, _ = self.run_main(["x", *self.PAIR], nav_exit=None)
        self.assertEqual(code, 1)
        self.assertNotIn(("tools.emu", "stop"), calls)

    def test_stop_runs_when_the_tap_fails_then_the_run_exits_1(self):
        code, calls, sleeps = self.run_main(["x", *self.PAIR, *self.PAIR], tap_exit=1)
        self.assertEqual(code, 1)
        self.assertEqual(calls.count(("tools.emu", "tap", "850", "1780")), 1)
        self.assertEqual(calls.count(("tools.emu", "stop")), 1)
        self.assertEqual(calls.count(("tools.autoplay", "nav", "season_afk_prepare", "--online")), 1)
        self.assertEqual(sleeps, [])

    def test_stop_runs_when_the_tap_times_out(self):
        code, calls, _ = self.run_main(["x", *self.PAIR], tap_exit=None)
        self.assertEqual(code, 1)
        self.assertIn(("tools.emu", "stop"), calls)

    def test_signal_between_tap_and_stop_still_stops_before_the_capture(self):
        code, calls, _ = self.run_main(["x", *self.PAIR], sleep_raises=True)
        self.assertIn("signal", str(code))
        self.assertLess(calls.index(("tools.emu", "stop")), calls.index(("tools.emu", "capture", "stop", "x")))

    def test_signal_during_the_stop_ends_the_run_after_the_stop(self):
        old = {sig: signal.getsignal(sig) for sig in capture_run.SIGNALS}
        try:
            code, calls, sleeps = self.run_main(["x", *self.PAIR, "tap:1,1", "sleep:5"], signal_in_stop=True)
        finally:
            for sig, handler in old.items():
                signal.signal(sig, handler)
        self.assertIn("stopped by signal", str(code))
        self.assertEqual(self.stopped, [True])  # the stop ran to its end first
        self.assertNotIn(("tools.emu", "tap", "1", "1"), calls)
        self.assertEqual(sleeps, [2])  # only the abandon's own wait
        self.assertIn(("tools.emu", "capture", "stop", "x"), calls)

    def test_stop_restores_the_handlers(self):
        with mock.patch.object(capture_run, "py", return_value=0), \
                mock.patch.object(capture_run, "client_running", return_value=False):
            old = {sig: signal.getsignal(sig) for sig in capture_run.SIGNALS}
            self.assertEqual(capture_run.stop_client(), (0, False))
            self.assertEqual({sig: signal.getsignal(sig) for sig in capture_run.SIGNALS}, old)

    def test_client_still_running_after_the_stop_exits_1_and_runs_nothing_after(self):
        code, calls, sleeps = self.run_main(["x", *self.PAIR, *self.PAIR, "tap:1,1"], running=True)
        self.assertEqual(code, 1)
        self.assertEqual(calls.count(("tools.emu", "stop")), 1)
        self.assertEqual(calls.count(("tools.emu", "tap", "850", "1780")), 1)
        self.assertNotIn(("tools.emu", "tap", "1", "1"), calls)
        self.assertEqual(sleeps, [2])
        self.assertIn(("tools.emu", "capture", "stop", "x"), calls)

    def test_client_gone_after_the_stop_goes_on(self):
        code, calls, _ = self.run_main(["x", *self.PAIR, *self.PAIR], running=False)
        self.assertEqual(code, 0)
        self.assertEqual(calls.count(("tools.emu", "stop")), 2)

    def check(self, *results, **kw):
        """`client_running()` with `subprocess.run` mocked: one result per adb call (a CompletedProcess or an
        exception to raise)."""
        import subprocess
        seq = [r if not isinstance(r, tuple) else subprocess.CompletedProcess([], r[0], r[1], "") for r in results]
        calls = []

        def run(argv, **k):
            calls.append((argv, k))
            r = seq.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r
        from tools import emu
        with mock.patch.object(capture_run.subprocess, "run", run), \
                mock.patch.object(emu, "adb_path", return_value="adb"):  # a bare runner has no adb (emu.adb_path exits)
            return capture_run.client_running(), calls

    def test_client_running_reads_state_then_pidof(self):
        from tools import emu
        got, calls = self.check((0, "device\n"), (0, "1234\n"))
        self.assertTrue(got)
        self.assertEqual(calls[0][0][-1], "get-state")
        self.assertEqual(calls[1][0][-2:], ["shell", f"pidof {emu.PACKAGE}"])
        self.assertTrue(all(k["timeout"] == 10 for _, k in calls))
        self.assertEqual(self.check((0, "device\n"), (1, "\n"))[0], False)

    def test_client_running_fails_closed(self):
        import subprocess
        for label, results in (("unreachable device", [(1, "")]), ("state not device", [(0, "offline\n")]),
                               ("empty state", [(0, "")]),
                               ("pidof other exit", [(0, "device\n"), (255, "")]),
                               ("pidof exit 1 with output", [(0, "device\n"), (1, "1234\n")]),
                               ("pidof exit 0 empty", [(0, "device\n"), (0, "")]),
                               ("state timeout", [subprocess.TimeoutExpired("adb", 10)]),
                               ("pidof timeout", [(0, "device\n"), subprocess.TimeoutExpired("adb", 10)]),
                               ("no adb", [FileNotFoundError("adb")]), ("adb_path exits", [SystemExit("no adb")])):
            with self.subTest(label):
                self.assertTrue(self.check(*results)[0])

    def test_client_running_with_no_adb_installed_counts_as_running(self):
        from tools import emu
        with mock.patch.object(emu, "adb_path", side_effect=SystemExit("no adb")), \
                mock.patch.object(capture_run.subprocess, "run") as run:
            self.assertTrue(capture_run.client_running())
        run.assert_not_called()

    def test_abandon_tap_has_a_5_second_limit_and_the_gap_is_printed(self):
        out = io.StringIO()
        code, _, _ = self.run_main(["x", *self.PAIR], out=out)
        self.assertEqual(code, 0)
        self.assertEqual(self.timeouts[("tools.emu", "tap", "850", "1780")], 5)
        self.assertRegex(out.getvalue(), r"abandon: stop confirmed \d+\.\d s after tap \(upper bound on tap-to-force-stop\)")

    def test_the_route_taps_nothing_but_the_abandon_tap(self):
        _, calls, _ = self.run_main(["x", *self.PAIR])
        self.assertEqual([c for c in calls if c[:2] == ("tools.emu", "tap")], [("tools.emu", "tap", "850", "1780")])

    def test_empty_config_dir_refused_before_anything_runs(self):
        for empty in ("", "  "):
            code, calls, _ = self.run_main(["x", "Arena", "--config-dir", empty])
            self.assertIn("--config-dir is empty", str(code))
            self.assertEqual(calls, [])



class EmuSerialPassesThrough(unittest.TestCase):
    """ENV-2 review fix 9: the `tools.emu` and `tools.autoplay` runs of capture_run inherit GAMELAB_ADB_SERIAL."""

    def test_py_starts_modules_with_the_inherited_environment(self):
        from tools import srv_run
        seen = {}

        class Proc:
            returncode = 0
            pid = 1

            def wait(self, timeout=None):
                return 0

        def popen(argv, **kw):
            seen["kw"] = kw
            return Proc()
        with mock.patch.object(srv_run.subprocess, "Popen", popen):
            self.assertEqual(srv_run.py("tools.emu", "status"), 0)
        self.assertNotIn("env", seen["kw"])  # no env=: the child gets this process's, GAMELAB_ADB_SERIAL included

    def test_a_child_python_sees_the_variable(self):
        import subprocess
        import sys
        from tools import srv_run
        with mock.patch.dict(os.environ, {"GAMELAB_ADB_SERIAL": "127.0.0.1:16416"}):
            r = subprocess.run([sys.executable, "-c", "import tools.emu as e; print(e.SERIAL)"], capture_output=True,
                               text=True, cwd=REPO_ROOT)
        self.assertEqual(r.stdout.strip(), "127.0.0.1:16416")
        self.assertTrue(callable(srv_run.py))


if __name__ == "__main__":
    unittest.main()
