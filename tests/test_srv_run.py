"""tools.srv_run.summary on a hand-written offline server log."""
import unittest
from pathlib import Path

import tests  # noqa: F401  (its guard)
from tools import srv_run

LOG = """[01:00:00] session 1 connected from ('127.0.0.1', 50000)
session 1: 1015/1 answered from a capture
session 1: 1032/1 answered from a capture
session 1: 1015/1 answered from a capture
session 1: UNHANDLED 1099/7 cliSeq 12 (0 bytes)
    (empty)
session 1: 1101/2 refused: no
[01:00:01] session 2 connected from ('127.0.0.1', 50001)
session 2: world-map (aoi) channel
session 1: 1102/1 handler failed: WireError('truncated varint')
session 2 closed
"""


class Summary(unittest.TestCase):
    def test_counts(self):
        s = srv_run.summary(LOG)
        self.assertEqual((s["sessions"], s["world_map_sessions"]), (2, 1))
        self.assertEqual((s["from_captures"], s["unhandled"], s["refused"], s["handler_failed"]), (3, 1, 1, 1))
        self.assertEqual(s["from_capture_ids"], ["1015/1", "1032/1"])
        self.assertEqual(s["unhandled_ids"], ["1099/7"])

    def test_empty_log(self):
        self.assertEqual(srv_run.summary("")["sessions"], 0)


STAGE_LOG = """session 1: stage battle 1 started
session 1: stage battle 1 ended: accepted, result 1/1
session 1: stage battle 2 started
session 1: stage battle 2 ended: refused, 3 rounds reported
session 1: stage battle 3 started
session 1: stage battle 3: client fieldTid differs from the config's
"""


class StageCounts(unittest.TestCase):
    def test_counts(self):
        s = srv_run.summary(STAGE_LOG)
        self.assertEqual((s["stage_started"], s["stage_accepted"], s["stage_refused"]), (3, 1, 1))

    def test_no_battle_prints_zeros(self):
        s = srv_run.summary(LOG)
        self.assertEqual((s["stage_started"], s["stage_accepted"], s["stage_refused"]), (0, 0, 0))


class WaitForPort(unittest.TestCase):
    class Proc:
        def __init__(self, exits_at=None):
            self.polls, self.exits_at, self.returncode = 0, exits_at, None

        def poll(self):
            self.polls += 1
            if self.exits_at is not None and self.polls >= self.exits_at:
                self.returncode = 1
                return 1
            return None

    def test_server_that_exits_early_is_reported(self):
        from unittest import mock
        with mock.patch.object(srv_run.time, "sleep"), self.assertRaises(SystemExit) as cm:
            srv_run.wait_for_port(self.Proc(exits_at=3), 1, output="/x/run/server-output.txt")
        self.assertIn("exited (1)", str(cm.exception.code))
        self.assertIn("server-output.txt", str(cm.exception.code))
        self.assertNotIn("taken", str(cm.exception.code))

    def test_slow_server_binding_after_five_seconds_is_accepted(self):
        import socket
        from unittest import mock
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        listener, ticks, bound = socket.socket(), [], []

        def fake_sleep(s):  # a virtual clock: the server binds once 5 s have passed
            ticks.append(s)
            if sum(ticks) >= 5 and not bound:
                listener.bind(("127.0.0.1", port))
                listener.listen()
                bound.append(1)
        try:
            with mock.patch.object(srv_run.time, "sleep", fake_sleep):
                srv_run.wait_for_port(self.Proc(), port)
            self.assertGreaterEqual(sum(ticks), 5)
        finally:
            listener.close()

    def test_never_listening_gives_up(self):
        import socket
        from unittest import mock
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with mock.patch.object(srv_run.time, "sleep"), self.assertRaises(SystemExit) as cm:
            srv_run.wait_for_port(self.Proc(), port, timeout=2)
        self.assertIn("did not listen", str(cm.exception.code))


class ServerOutput(unittest.TestCase):
    def test_a_killed_child_leaves_its_line_in_the_file(self):
        import signal
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "server-output.txt"
            child = srv_run.launch_server(["-c", "import time; print('hello from child'); time.sleep(60)"], out)
            try:
                end = time.monotonic() + 10
                while "hello" not in out.read_text(encoding="utf-8") and time.monotonic() < end:
                    time.sleep(0.05)
                child.send_signal(signal.SIGKILL)  # no flush at exit: only an unbuffered child has written it
                child.wait()
            finally:
                child.kill()
            self.assertIn("hello from child", out.read_text(encoding="utf-8"))

    def test_the_server_command_is_unbuffered(self):
        rc, calls, out = Cycle.run_main(self, ["--routes", "a"])
        self.assertEqual(self.popen_cmds[0][:3], [srv_run.sys.executable, "-u", "-m"])


class PortInUse(unittest.TestCase):
    def test_real_listener_and_free_port(self):
        import socket
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.assertFalse(srv_run.port_in_use(port))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            self.assertTrue(srv_run.port_in_use(listener.getsockname()[1]))


class Cycle(unittest.TestCase):
    """main() with every subprocess faked: no emulator, no server."""

    def run_main(self, argv, command_codes=None, server_exit=None, port_busy=False):
        import contextlib
        import io
        import os
        import tempfile
        from unittest import mock
        calls = []
        self.popen_kwargs, self.output_names, self.popen_cmds = [], [], []

        def fake_py(*args, timeout=None):
            calls.append(args)
            if args[:2] == ("tools.autoplay", "nav") or args[:1] != ("tools.autoplay",):
                return 0
            if args[1] == "AFKJStartGame":
                return 0
            return (command_codes or {}).get(args[1], 0)

        class FakeServer:
            returncode = None

            def poll(self):
                return server_exit

            def terminate(self):
                calls.append(("server", "terminate"))

            def wait(self, t=None):
                return 0

        def popen(*a, **k):
            self.popen_cmds.append(a[0])
            self.popen_kwargs.append(k)
            self.output_names.append(os.path.basename(k["stdout"].name))
            return FakeServer()

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), \
                mock.patch.object(srv_run, "py", fake_py), mock.patch.object(srv_run.time, "sleep"), mock.patch.object(srv_run, "wait_for_port"), \
                mock.patch.object(srv_run, "port_in_use", lambda port: port_busy), \
                mock.patch.object(srv_run.subprocess, "Popen", popen), \
                mock.patch.object(srv_run.signal, "signal"), contextlib.redirect_stdout(out):
            try:
                rc = srv_run.main(argv + ["--no-replay"])
            except SystemExit as e:
                rc = e.code
        return rc, calls, out.getvalue()

    def test_no_command_behaves_as_today(self):
        rc, calls, out = self.run_main(["--routes", "a"])
        self.assertEqual(rc, 0)
        self.assertEqual([c for c in calls if c[:1] == ("tools.autoplay",)],
                         [("tools.autoplay", "AFKJStartGame", "--online"), ("tools.autoplay", "nav", "a")])
        self.assertIn("route a: reached", out)
        self.assertNotIn("command", out)

    def test_commands_run_after_routes_and_count(self):
        rc, calls, out = self.run_main(["--routes", "a", "--command", "one", "--command", "two"])
        auto = [c for c in calls if c[:1] == ("tools.autoplay",)][1:]
        self.assertEqual(auto, [("tools.autoplay", "nav", "a"), ("tools.autoplay", "one"), ("tools.autoplay", "two")])
        self.assertIn(("tools.emu", "screenshot", "srv-run-one"), calls)
        self.assertIn("command one: reached", out)
        self.assertEqual(rc, 0)

    def test_a_server_that_died_mid_run_is_exit_1_and_its_output_goes_to_a_file(self):
        rc, calls, out = self.run_main(["--routes", "a"], server_exit=3)
        self.assertEqual(rc, 1)
        self.assertIn("the offline server exited by itself (3)", out)
        self.assertIn("server-output.txt", out)
        self.assertEqual(calls[-4:-1], [("tools.emu", "stop"), ("tools.emu", "redirect", "off"),
                                        ("tools.emu", "isolate", "off")])  # cleanup still ran
        self.assertEqual(self.popen_kwargs[0]["stderr"], srv_run.subprocess.STDOUT)
        self.assertNotEqual(self.popen_kwargs[0]["stdout"], srv_run.subprocess.DEVNULL)
        self.assertEqual(self.output_names, ["server-output.txt"])

    def test_a_port_already_taken_stops_before_any_command_or_server(self):
        rc, calls, out = self.run_main(["--routes", "a"], port_busy=True)
        self.assertEqual((rc, calls), (2, []))
        self.assertEqual(self.popen_kwargs, [])

    def test_a_name_starting_with_a_dash_is_an_argument_error(self):
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            srv_run.main(["--command=-x"])
        self.assertEqual(cm.exception.code, 2)

    def test_a_command_that_times_out_is_not_reached_and_cleanup_runs(self):
        from unittest import mock
        # fake py returns None for the command, as the real one does on a timeout
        import contextlib
        import io
        import os
        import tempfile
        calls = []

        def fake_py(*args, timeout=None):
            calls.append(args)
            return None if args == ("tools.autoplay", "slow") else 0

        class FakeServer:
            returncode = None

            def poll(self):
                return None

            def terminate(self):
                calls.append(("server", "terminate"))

            def wait(self, t=None):
                return 0
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), \
                mock.patch.object(srv_run, "py", fake_py), mock.patch.object(srv_run.time, "sleep"), mock.patch.object(srv_run, "wait_for_port"), \
                mock.patch.object(srv_run, "port_in_use", lambda port: False), \
                mock.patch.object(srv_run.subprocess, "Popen", lambda *a, **k: FakeServer()), \
                mock.patch.object(srv_run.signal, "signal"), contextlib.redirect_stdout(buf):
            rc = srv_run.main(["--routes", "a", "--command", "slow", "--no-replay"])
        self.assertEqual(rc, 1)
        self.assertIn("command slow: NOT reached", buf.getvalue())
        self.assertEqual(calls[-4:], [("tools.emu", "stop"), ("tools.emu", "redirect", "off"),
                                      ("tools.emu", "isolate", "off"), ("server", "terminate")])


COLD_LOG = """[01:00:00] session 1 connected from ('127.0.0.1', 50000)
session 1: http GET /mystical/xx/mystical.codee?v=1?t=2 -> 200 (1234 bytes)
session 1 closed
[01:00:01] session 2 connected from ('127.0.0.1', 50001)
session 2: 11/1 answered by a handler
session 2: 11/11 answered by a handler
session 2: 11/12 answered from a capture
session 2: 1087/3 refused: no
session 2: 11/11 answered by a handler
"""


class CountLines(unittest.TestCase):
    def test_empty_log(self):
        s = srv_run.summary("")
        self.assertEqual((s["http_requests"], s["http_served"], s["requests"], s["answered"]), (0, 0, 0, 0))
        self.assertEqual(srv_run.count_lines(s), ["startup file requests: answered 0 of 0",
                                                  "gate requests: answered 0 of 0 sent",
                                                  "last message exchanged: none (other than heartbeat: none)"])

    def test_only_heartbeats(self):
        s = srv_run.summary("session 1: 11/11 answered by a handler\nsession 1: 11/11 answered by a handler\n")
        self.assertEqual((s["requests"], s["answered"], s["from_handlers"]), (2, 2, 2))
        self.assertEqual((s["last_request"], s["last_request_not_heartbeat"]), ("11/11", None))
        self.assertIn("last message exchanged: 11/11 (other than heartbeat: none)", srv_run.count_lines(s))

    def test_every_line_kind(self):
        log = COLD_LOG + ("session 3: UNHANDLED 1099/7 cliSeq 12 (0 bytes)\n    (empty)\n"
                          "session 3: 1102/1 handler failed: WireError('x')\n"
                          "session 3: http GET /other -> 404 (50 bytes)\n"
                          "session 4: http POST /x -> closed (no startup file)\n"
                          "session 5: http request head too long -> closed\n"
                          "session 6: http head incomplete -> closed\n"
                          "session 7: 11/11 answered by a handler\n")
        s = srv_run.summary(log)
        self.assertEqual((s["http_requests"], s["http_served"], s["http_other"]), (1, 1, 2))  # bad heads: none
        self.assertEqual((s["from_handlers"], s["from_captures"]), (4, 1))
        self.assertEqual((s["unhandled"], s["refused"], s["handler_failed"]), (1, 1, 1))
        self.assertEqual((s["requests"], s["answered"]), (8, 5))
        self.assertEqual((s["last_request"], s["last_request_not_heartbeat"]), ("11/11", "1102/1"))
        self.assertEqual(srv_run.count_lines(s), ["startup file requests: answered 1 of 1",
                                                  "gate requests: answered 5 of 8 sent",
                                                  "last message exchanged: 11/11 (other than heartbeat: 1102/1)",
                                                  "other http requests (not the startup file): 2"])

    def test_only_codee_targets_are_startup_file_requests(self):
        log = ("session 1: http GET /mystical/xx/mystical.codee?v=1?t=2 -> 200 (9 bytes)\n"
               "session 2: http GET /a/b.codee -> 404 (9 bytes)\n"
               "session 3: http GET /config.json?x=/y.codee -> 404 (9 bytes)\n"
               "session 4: http GET /ads/index.html -> 404 (9 bytes)\n"
               "session 5: http GET /other -> closed (no startup file)\n")
        s = srv_run.summary(log)
        self.assertEqual((s["http_requests"], s["http_served"], s["http_other"]), (2, 1, 3))

    def test_a_client_reset_during_the_body_is_a_request_not_answered(self):
        s = srv_run.summary("session 1: http GET /m/mystical.codee?v=1 -> client reset (ConnectionResetError); "
                            "not answered\n")
        self.assertEqual((s["http_requests"], s["http_served"]), (1, 0))

    def test_unanswered_gate_kinds_count_as_sent_not_answered(self):
        log = ("session 1: 11/1 reply sent unsigned (no WORK/keys/sign.key or no token); the client will refuse it (LD-10)\n"
               "session 1: 1001/3 handler returned no reply\n"
               "session 1: undecodable gate frame: bad flag; first bytes 00\n"
               "session 1: 11/11 answered by a handler\n")
        s = srv_run.summary(log)
        self.assertEqual((s["requests"], s["answered"]), (4, 1))
        self.assertEqual((s["unsigned"], s["no_reply"], s["undecodable"]), (1, 1, 1))
        log2 = log.rsplit("session 1: 11/11", 1)[0]
        s = srv_run.summary(log2)
        self.assertEqual((s["last_request"], s["last_request_not_heartbeat"]), ("undecodable", "undecodable"))
        self.assertIn("last message exchanged: undecodable (other than heartbeat: undecodable)",
                      srv_run.count_lines(s))


class ColdCycle(unittest.TestCase):
    """main(--cold) with every command and the server faked."""

    def run_main(self, argv, fail=None, log=COLD_LOG, startup=True, raise_in=None, server_exit=None, port_busy=False,
                 game_json='{"region": "xx"}', startup_bytes=b"x"):
        import contextlib
        import io
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        calls, popen_cmds = [], []

        def fake_py(*args, timeout=None):
            calls.append(args)
            if args == raise_in:
                raise SystemExit("stopped by signal 15; cleaning up")
            return (fail or {}).get(args[:2], 0)

        class FakeServer:
            returncode = None

            def poll(self):
                return server_exit

            def terminate(self):
                calls.append(("server", "terminate"))

            def wait(self, t=None):
                return 0

        def popen(cmd, *a, **k):
            popen_cmds.append(cmd)
            if log:
                Path(cmd[cmd.index("--log-dir") + 1], "server.log").write_text(log, encoding="utf-8")
            return FakeServer()

        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}):
            if startup:
                (Path(d) / "mystical").mkdir()
                (Path(d) / "mystical" / "mystical.codee").write_bytes(startup_bytes)
            if game_json is not None:
                (Path(d) / "igame" / "jsone").mkdir(parents=True)
                (Path(d) / "igame" / "jsone" / "Game.json").write_text(game_json, encoding="utf-8")
            with mock.patch.object(srv_run, "py", fake_py), mock.patch.object(srv_run.time, "sleep"), \
                    mock.patch.object(srv_run, "port_in_use", lambda port: port_busy), \
                    mock.patch.object(srv_run, "wait_for_port"), mock.patch.object(srv_run.subprocess, "Popen", popen), \
                    mock.patch.object(srv_run.signal, "signal"), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    rc = srv_run.main(argv)
                except SystemExit as e:
                    rc = e.code
        return rc, calls, popen_cmds, out.getvalue(), err.getvalue()

    CLEANUP = [("tools.emu", "stop"), ("tools.emu", "redirect", "off"), ("tools.emu", "isolate", "off"),
               ("server", "terminate")]

    def test_missing_startup_file_exits_2_with_no_commands(self):
        rc, calls, popens, _, err = self.run_main(["--cold", "--no-replay"], startup=False)
        self.assertEqual(rc, 2)
        self.assertEqual((calls, popens), ([], []))
        self.assertIn("not found", err)

    def test_cold_cycle_order_and_no_online_start(self):
        rc, calls, popens, out, _ = self.run_main(["--cold", "--no-replay"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [("tools.emu", "stop"), ("tools.emu", "isolate", "on"),
                                 ("tools.emu", "redirect", "on", "--server-port", "10000"), ("tools.emu", "launch"),
                                 ("tools.emu", "screenshot", "srv-run-cold-title"),
                                 ("tools.emu", "tap", "540", "1580"),
                                 ("tools.emu", "screenshot", "srv-run-cold-world"),
                                 ("tools.emu", "logcat", "srv-run-cold")] + self.CLEANUP)
        for c in calls:
            self.assertNotIn("--online", c)
            self.assertNotIn("AFKJStartGame", c)
        cmd = popens[0]
        self.assertIn("--refuse-unhandled", cmd)
        self.assertNotIn("--replay", cmd)
        self.assertTrue(cmd[cmd.index("--startup-file") + 1].endswith("mystical.codee"))
        self.assertIn("startup file requests: answered 1 of 1", out)
        self.assertIn("gate requests: answered 4 of 5 sent", out)
        self.assertIn("last message exchanged: 11/11 (other than heartbeat: 1087/3)", out)

    def test_unusable_startup_inputs_exit_2_with_the_reason_and_no_command(self):
        import tempfile
        cases = [({"startup_bytes": b""}, "empty"),
                 ({"startup_bytes": b"x" * 17 * 1024 * 1024}, "over the"),
                 ({"game_json": None}, "Game.json not found"),
                 ({"game_json": "{not json"}, "Game.json is not usable"),
                 ({"game_json": "[]"}, "Game.json is not usable"),
                 ({"game_json": "{}"}, "region is missing"),
                 ({"game_json": '{"lock_mystical_code": true}'}, "pkgBuildNo")]
        for kw, reason in cases:
            rc, calls, popens, _, err = self.run_main(["--cold", "--no-replay"], **kw)
            self.assertEqual((rc, calls, popens), (2, [], []), kw)
            self.assertIn(reason, err, kw)
            self.assertNotIn("port", err, kw)
        rc, calls, popens, _, err = self.run_main(["--cold", "--no-replay", "--startup-file",
                                                   str(Path(__file__).resolve())])  # inside the repository
        self.assertEqual((rc, calls, popens), (2, [], []))
        self.assertIn("refusing", err)

    def test_port_taken_stops_before_the_server_and_any_command(self):
        rc, calls, popens, out, err = self.run_main(["--cold", "--no-replay"], port_busy=True)
        self.assertEqual((rc, calls, popens), (2, [], []))
        self.assertIn("already in use", err)

    def test_cold_server_that_died_is_exit_1_even_with_the_file_served(self):
        rc, calls, _, out, _ = self.run_main(["--cold", "--no-replay"], server_exit=1)
        self.assertEqual(rc, 1)
        self.assertIn("the offline server exited by itself (1)", out)
        self.assertEqual(calls[-4:], self.CLEANUP)

    def test_startup_file_option_is_passed(self):
        _, _, popens, _, _ = self.run_main(["--cold", "--no-replay", "--startup-file", "/nonexistent/x"],
                                           startup=False)
        self.assertEqual(popens, [])  # the given file is checked, not the default

    def test_exit_1_when_nothing_was_served(self):
        rc, *_ = self.run_main(["--cold", "--no-replay"], log="session 1: http GET /x -> 404 (50 bytes)\n")
        self.assertEqual(rc, 1)
        rc, *_ = self.run_main(["--cold", "--no-replay"], log="")
        self.assertEqual(rc, 1)

    def test_routes_and_commands_after_the_cold_start(self):
        rc, calls, _, out, _ = self.run_main(["--cold", "--no-replay", "--routes", "a", "--command", "one"])
        auto = [c for c in calls if c[:1] == ("tools.autoplay",)]
        self.assertEqual(auto, [("tools.autoplay", "nav", "a"), ("tools.autoplay", "one")])
        self.assertLess(calls.index(("tools.emu", "logcat", "srv-run-cold")), calls.index(auto[0]))
        self.assertIn("route a: reached", out)
        self.assertEqual(rc, 0)

    def test_a_route_not_reached_fails_the_run(self):
        rc, *_ = self.run_main(["--cold", "--no-replay", "--routes", "a"], fail={("tools.autoplay", "nav"): 1})
        self.assertEqual(rc, 1)

    def test_failed_isolate_or_launch_still_cleans_up(self):
        for step in (("tools.emu", "isolate"), ("tools.emu", "launch")):
            rc, calls, _, _, _ = self.run_main(["--cold", "--no-replay"], fail={step: 1})
            self.assertEqual(calls[-4:], self.CLEANUP, step)
            self.assertNotIn(("tools.emu", "tap", "540", "1580"), calls)
            self.assertIsInstance(rc, str)  # SystemExit with a message

    def test_a_signal_during_a_wait_still_cleans_up(self):
        rc, calls, _, _, _ = self.run_main(["--cold", "--no-replay"], raise_in=("tools.emu", "tap", "540", "1580"))
        self.assertEqual(calls[-4:], self.CLEANUP)
        self.assertIn("signal", rc)

    def test_warm_mode_does_not_start_cold_steps(self):
        rc, calls, popens, _, _ = self.run_main(["--routes", "a", "--no-replay"])
        self.assertNotIn("--startup-file", popens[0])
        self.assertNotIn(("tools.emu", "launch"), calls)
        self.assertEqual(calls[0], ("tools.autoplay", "AFKJStartGame", "--online"))


# A process that holds this lock is still running. The kernel drops the lock when the process exits, so a killed
# process counts as killed whether or not anyone has reaped it; `os.kill(pid, 0)` still finds a zombie (SRV-18).
HOLDER = ("import fcntl, os, sys, time; f = open(sys.argv[1], 'w'); fcntl.flock(f, fcntl.LOCK_EX); "
          "f.write(str(os.getpid())); f.flush(); time.sleep(30)")


def lock_is_free(path, within):
    """True as soon as nobody holds the flock on `path`; False if it is still held after `within` seconds."""
    import fcntl
    import time
    end = time.monotonic() + within
    with open(path, encoding="utf-8") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                if time.monotonic() >= end:
                    return False
                time.sleep(0.05)


class Signals(unittest.TestCase):
    def test_a_signal_becomes_a_normal_exit(self):
        with self.assertRaises(SystemExit):
            srv_run.exit_on_signal(15, None)

    def test_a_route_that_runs_out_of_time_is_not_reached(self):
        self.assertIsNone(srv_run.py("timeit", "-n", "1", "-r", "1", "import time; time.sleep(5)", timeout=0.5))
        self.assertEqual(srv_run.py("timeit", "-n", "1", "-r", "1", "pass", timeout=30), 0)

    def test_a_timeout_kills_the_childs_children_too(self):
        import os
        import signal
        import tempfile
        d = self.enterContext(tempfile.TemporaryDirectory())  # cleanups run last-in first: the kill below, then this
        lock = os.path.join(d, "grandchild.lock")
        freed = []

        def kill_leftover():
            if freed:  # the lock was seen free: the process is gone and its PID may be reused
                return
            try:
                with open(lock, encoding="utf-8") as f:
                    os.kill(int(f.read()), signal.SIGKILL)
            except (FileNotFoundError, ValueError, ProcessLookupError):
                pass
        self.addCleanup(kill_leftover)
        with open(os.path.join(d, "spawner.py"), "w", encoding="utf-8") as f:  # like tools.autoplay nav
            f.write("import subprocess, sys\n"
                    f"subprocess.Popen([sys.executable, '-c', {HOLDER!r}, {lock!r}]).wait()\n")
        old = os.environ.get("PYTHONPATH")
        os.environ["PYTHONPATH"] = d
        try:
            self.assertIsNone(srv_run.py("spawner", timeout=1.5))
        finally:
            if old is None:
                del os.environ["PYTHONPATH"]
            else:
                os.environ["PYTHONPATH"] = old
        self.assertTrue(lock_is_free(lock, 5),
                        "the grandchild still holds its lock: it was not killed with its parent's group")
        freed.append(True)

    def test_a_killed_process_nobody_has_reaped_counts_as_killed(self):
        """It reproduces, on any OS, the state a container without a reaping PID 1 leaves (SRV-18)."""
        import os
        import signal
        import subprocess
        import sys
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as d:
            lock = os.path.join(d, "holder.lock")
            proc = subprocess.Popen([sys.executable, "-c", HOLDER, lock])
            self.addCleanup(proc.wait)
            self.addCleanup(proc.kill)
            end = time.monotonic() + 10
            while not (os.path.exists(lock) and os.path.getsize(lock) > 0):
                if time.monotonic() >= end:
                    self.fail("the holder never took its lock")
                time.sleep(0.05)
            self.assertFalse(lock_is_free(lock, 0.3))  # live holder
            os.kill(proc.pid, signal.SIGKILL)  # nobody reaps it yet: no wait(), no poll()
            self.assertTrue(lock_is_free(lock, 5))
            if signal.getsignal(signal.SIGCHLD) != signal.SIG_IGN:  # an ignored SIGCHLD makes the kernel reap for us
                os.kill(proc.pid, 0)  # no error: still in the process table, which the old pid probe read as alive

    def test_an_interrupted_wait_kills_the_child(self):
        """A signal during a command (SystemExit from exit_on_signal) must not leave it running."""
        import signal
        import subprocess
        started = []
        real = subprocess.Popen

        def popen(*a, **k):
            started.append(real(*a, **k))
            return started[-1]

        def interrupt(signum, frame):
            raise SystemExit("stopped")
        old = signal.signal(signal.SIGALRM, interrupt)
        srv_run.subprocess.Popen = popen
        try:
            signal.setitimer(signal.ITIMER_REAL, 0.5)
            with self.assertRaises(SystemExit):
                srv_run.py("timeit", "-n", "1", "-r", "1", "import time; time.sleep(30)", timeout=60)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)
            srv_run.subprocess.Popen = real
        self.assertIsNotNone(started[0].returncode)  # killed and reaped, not left tapping

    def interrupted_start(self, popen):
        """`py` with `popen` for Popen and a SIGTERM handler that raises SystemExit; the handler is there after it."""
        import signal
        from unittest import mock

        def interrupt(signum, frame):
            raise SystemExit("stopped")
        old = signal.signal(signal.SIGTERM, interrupt)
        try:
            with mock.patch.object(srv_run.subprocess, "Popen", popen), self.assertRaises(SystemExit) as caught:
                srv_run.py("timeit", "-n", "1", "-r", "1", "import time; time.sleep(30)", timeout=60)
            self.assertIs(signal.getsignal(signal.SIGTERM), interrupt)
        finally:
            signal.signal(signal.SIGTERM, old)
        self.assertEqual(caught.exception.code, "stopped")

    def test_a_signal_between_the_childs_start_and_its_wait_kills_the_child(self):
        """The signal comes when the child runs and Popen has not returned it yet: `py` has nothing to kill by."""
        import signal
        import subprocess
        started = []
        real = subprocess.Popen

        def popen(*a, **k):
            child = real(*a, **k)
            started.append(child)
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            signal.raise_signal(signal.SIGTERM)
            return child
        self.interrupted_start(popen)
        self.assertIsNotNone(started[0].returncode)  # killed and reaped, not left tapping

    def test_a_signal_during_a_start_that_fails_is_not_lost(self):
        import signal

        def popen(*a, **k):
            signal.raise_signal(signal.SIGTERM)
            raise OSError("no child")
        self.interrupted_start(popen)

    def test_every_signal_held_is_delivered_after_the_block(self):
        import signal
        got = []
        both = (signal.SIGTERM, signal.SIGINT)
        old = [signal.signal(sig, lambda signum, _frame: got.append(signum)) for sig in both]
        try:
            with srv_run.signals_held():
                for sig in both:
                    signal.raise_signal(sig)
                self.assertEqual(got, [])
            self.assertEqual(got, list(both))
        finally:
            for sig, handler in zip(both, old):
                signal.signal(sig, handler)

    def test_a_child_started_from_another_thread(self):
        """Handlers can be set in the main thread only: elsewhere `py` starts its child without holding signals."""
        import signal
        import threading
        got = []

        def work():
            try:
                got.append(srv_run.py("timeit", "-n", "1", "-r", "1", "pass", timeout=30))
            except Exception as exc:
                got.append(exc)
        old = signal.signal(signal.SIGTERM, lambda signum, _frame: None)   # a handler there is to hold
        try:
            thread = threading.Thread(target=work)
            thread.start()
            thread.join(60)
        finally:
            signal.signal(signal.SIGTERM, old)
        self.assertEqual(got, [0])

    def test_a_start_that_fails_raises_its_own_error(self):
        from unittest import mock
        with mock.patch.object(srv_run.subprocess, "Popen", side_effect=OSError("no child")), \
                self.assertRaisesRegex(OSError, "no child"):
            srv_run.py("timeit")

if __name__ == "__main__":
    unittest.main()
