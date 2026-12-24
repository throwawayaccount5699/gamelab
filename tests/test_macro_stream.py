"""ENV-4 part 3, step 14a: `tools.macro_stream`, what a route reads from a capture and the client's counter rule.

Hand-built objects only (`types.SimpleNamespace`, made-up uids and counter numbers), built here as
`tests/test_played.py` builds its own. The real-data part skips without the work folder, its request key, the
registered account or the hot-update pack."""
import contextlib
import io
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab import accounts as registry
from gamelab import paths
from tests import real_captures
from tools import accounts, macro_stream, played

U1, U2, U3 = 11111111, 22222222, 33333333
DAY0 = 20000 * 86400             # 00:00 UTC of a made-up day, seconds
T_BATTLE = (DAY0 + 3600) * 1000  # reply times, ms
T_PANEL = (DAY0 + 3700) * 1000
CD = 7                           # a made-up counter number
KEY = b"0123456789abcdef"
PAIR = "a.1-b.2"                 # the endpoint pair in a stream's file name


# --- hand-built messages ----------------------------------------------------------------------------------------------

def a_reply(ms, module=None, body=None, inner=None, battles=()):
    m = NS(DESCRIPTOR=NS(full_name="cs.Dn"), svrMs=ms, cliSeq=0, WhichOneof=lambda _: module, battles=list(battles),
           ListFields=lambda: [])
    if module:
        setattr(m, module, NS(WhichOneof=lambda _: body, **{body: inner}))
    return m


def a_battle(ms, uid, mode=94):
    data = NS(mode=mode, seed=7, self=NS(players=[NS(uid=uid)]))
    inner = NS(HasField=lambda n: False, record=None)
    return a_reply(ms, "bossRace", "autoBattle", inner, [(".bossRace.autoBattle.autoBattle", data, NS(rounds=[]))])


def a_panel(ms, left, stamp, name=CD):
    cd = NS(leftTimes=left, lastRefreshTs=stamp)
    if name is not None:
        cd.name = name
    return a_reply(ms, "bossRace", "openPanel", NS(battleCD=cd))


def a_login(ms, uid):
    return a_reply(ms, "conn", "login", NS(user=NS(uid=uid)))


def a_request(kind="sdkLogin", uid=0):
    """A connection's first request: `sdkLogin` (its uid is in the login reply), `reconnect` of `uid`, or another."""
    return NS(WhichOneof=lambda _: "conn", conn=NS(WhichOneof=lambda _: kind, reconnect=NS(uid=uid)), cliSeq=1)


def panel(ms, order, left=5, stamp=DAY0, uid=U1, name=CD):
    return played.Panel(ms, order, left, stamp, uid, name)


def battle(ms, order, uid=U1):
    return played.Battle(ms, order, uid, None, None, None)


def seen(panels=(), battles=(), logins=(U1,), others=0):
    return macro_stream.Seen(list(logins), list(panels), list(battles), others)


class Asked:
    """A `shown_fn` that records its calls and answers `answer` (raises it when it is an exception)."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, cd, left, stamp, now):
        self.calls.append((cd, left, stamp, now))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


# --- the gate ---------------------------------------------------------------------------------------------------------

class Gate(unittest.TestCase):
    def test_no_panel_reply(self):
        fn = Asked((5, 10))
        self.assertEqual(macro_stream.gate(seen(), 0, fn), ((22, "no panel reply since the route began"), None, None))
        self.assertEqual(fn.calls, [])

    def test_as_many_panel_replies_as_at_the_start(self):
        fn = Asked((5, 10))
        got = macro_stream.gate(seen([panel(T_PANEL, 1), panel(T_PANEL + 1, 2)]), 2, fn)
        self.assertEqual(got, ((22, "no panel reply since the route began"), None, None))
        self.assertEqual(fn.calls, [])

    def test_the_newest_panel_reply_is_older_than_the_newest_battle(self):
        fn = Asked((5, 10))
        got = macro_stream.gate(seen([panel(T_PANEL, 1)], [battle(T_BATTLE, 2), battle(T_PANEL + 1, 3)]), 0, fn)
        self.assertEqual(got, ((22, "no panel reply after the last battle"), None, None))
        self.assertEqual(fn.calls, [])

    def test_the_same_reply_time_the_read_order_decides(self):
        fn = Asked((5, 10))
        got = macro_stream.gate(seen([panel(T_PANEL, 1)], [battle(T_PANEL, 2)]), 0, fn)
        self.assertEqual(got[0], (22, "no panel reply after the last battle"))
        got = macro_stream.gate(seen([panel(T_PANEL, 3)], [battle(T_PANEL, 2)]), 0, fn)
        self.assertEqual(got, (None, 5, 10))

    def test_a_newer_panel_reply_asks_with_its_own_counter(self):
        fn = Asked((4, 10))
        old, new = panel(T_BATTLE - 1000, 1, left=9, stamp=DAY0 - 86400), panel(T_PANEL + 999, 3, left=4, name=8)
        got = macro_stream.gate(seen([old, new], [battle(T_BATTLE, 2)]), 1, fn)
        self.assertEqual(got, (None, 4, 10))
        self.assertEqual(fn.calls, [(8, 4, DAY0, DAY0 + 3700)])

    def test_the_newest_panel_reply_is_found_in_any_order(self):
        fn = Asked((4, 10))
        macro_stream.gate(seen([panel(T_PANEL, 3, left=4), panel(T_BATTLE, 1, left=9)]), 0, fn)
        self.assertEqual(fn.calls, [(CD, 4, DAY0, DAY0 + 3700)])

    def test_shown_0_stops(self):
        got = macro_stream.gate(seen([panel(T_PANEL, 1, left=0)]), 0, Asked((0, 10)))
        self.assertEqual(got, ((22, "no free attempt left by the client's rule (shown 0 of 10)"), 0, 10))

    def test_shown_1_goes_on(self):
        self.assertEqual(macro_stream.gate(seen([panel(T_PANEL, 1, left=0)]), 0, Asked((1, 10))), (None, 1, 10))

    def test_a_stored_0_with_a_count_shown_goes_on(self):
        """A stored `leftTimes` of 0 does not stop: the client's count decides."""
        p = panel(T_PANEL, 1, left=0, stamp=DAY0 - 86400)
        self.assertEqual(macro_stream.gate(seen([p]), 0, Asked((10, 10))), (None, 10, 10))

    def test_a_rule_that_raises_stops(self):
        for error in (ValueError("no ParamCD row for counter 7"), RuntimeError("boom"), OSError("no child")):
            (code, reason), shown, most = macro_stream.gate(seen([panel(T_PANEL, 1)]), 0, Asked(error))
            self.assertEqual((code, shown, most), (22, None, None))
            self.assertIn(str(error), reason)

    def test_a_panel_reply_that_names_no_counter_stops(self):
        fn = Asked((5, 10))
        got = macro_stream.gate(seen([panel(T_PANEL, 1, name=0)]), 0, fn)
        self.assertEqual(got, ((22, "the newest panel reply names no counter"), None, None))
        self.assertEqual(fn.calls, [])


# --- reading the folders ----------------------------------------------------------------------------------------------

class Streams(unittest.TestCase):
    """Capture folders with empty stream files; `self.ups` and `self.dns` map a file to its hand-built messages."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.ups, self.dns = {}, {}
        accounts._SEGMENTS.clear()
        self.addCleanup(accounts._SEGMENTS.clear)

    def folder(self, name, streams, root=None):
        """`streams`: {number: (first request or None for no request file, [replies])}; under `root`, else the
        temporary folder."""
        d = (root or self.tmp) / name
        d.mkdir(parents=True)
        for n, (request, replies) in streams.items():
            if request is not None:
                (d / f"{n}_{PAIR}_up.bin").write_bytes(b"")
                self.ups[f"{name}/{n}_{PAIR}_up.bin"] = [request]
            (d / f"{n}_{PAIR}_dn.bin").write_bytes(b"")
            self.dns[f"{name}/{n}_{PAIR}_dn.bin"] = replies
        return d

    def messages(self, stream, pool, key, type_name):
        name = f"{Path(stream).parent.name}/{Path(stream).name}"
        yield from (self.ups if type_name == "cs.Up" else self.dns).get(name, [])

    @contextlib.contextmanager
    def hand_built(self):
        real = played.read_events

        def events(folders, pool, key, mode):
            return real(folders, pool, key, mode, messages=self.messages, battles_of=lambda m: m.battles)

        with mock.patch.object(accounts, "_messages", self.messages), \
                mock.patch.object(played, "read_events", events):
            yield

    def read(self, folders, uid=U1, mode=94):
        with self.hand_built():
            return macro_stream.read(folders, object(), KEY, mode, uid)


class Read(Streams):
    def test_a_login_of_the_account(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1), a_panel(T_PANEL, 3, DAY0)])})
        got = self.read([d])
        self.assertEqual(got.logins, [U1])
        self.assertEqual([(p.ms, p.left, p.stamp, p.uid, p.name) for p in got.panels], [(T_PANEL, 3, DAY0, U1, CD)])
        self.assertEqual((got.battles, got.others), ([], 0))

    def test_a_login_of_another_account(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U2), a_panel(T_PANEL, 3, DAY0)])})
        got = self.read([d])
        self.assertEqual((got.logins, got.panels, got.battles, got.others), ([U2], [], [], 0))

    def test_a_reconnect_is_a_login(self):
        d = self.folder("a", {1: (a_request("reconnect", U1), [a_panel(T_PANEL, 3, DAY0)])})
        self.assertEqual(self.read([d]).logins, [U1])

    def test_no_login(self):
        d = self.folder("a", {1: (a_request(), [a_panel(T_PANEL, 3, DAY0)]),       # a login request with no reply
                              2: (a_request("heartbeat"), [a_panel(T_PANEL, 4, DAY0)]),  # a later piece
                              3: (None, [a_panel(T_PANEL, 5, DAY0)])})             # replies with no request file
        got = self.read([d])
        self.assertEqual((got.logins, got.panels), ([], []))

    def test_the_logins_of_every_folder(self):
        a = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1)])})
        b = self.folder("b", {1: (a_request(), [a_login(T_BATTLE, U2)]), 2: (a_request(), [a_login(T_PANEL, U1)])})
        self.assertEqual(self.read([a, b]).logins, [U1, U2, U1])

    def test_a_battle_of_another_uid_counts_in_others(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE - 9, U1), a_battle(T_BATTLE, U1)]),
                              2: (a_request(), [a_login(T_BATTLE - 9, U2), a_battle(T_BATTLE, U2),
                                                a_battle(T_PANEL, U2)])})
        got = self.read([d])
        self.assertEqual([(b.ms, b.uid) for b in got.battles], [(T_BATTLE, U1)])
        self.assertEqual(got.others, 2)

    def test_a_battle_of_another_mode_is_not_counted(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE - 9, U1), a_battle(T_BATTLE, U1, mode=14),
                                                a_battle(T_PANEL, U2, mode=14)])})
        got = self.read([d])
        self.assertEqual((got.battles, got.others), ([], 0))

    def test_panels_and_battles_in_time_order_across_streams(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE - 9, U1), a_panel(T_PANEL, 2, DAY0),
                                                a_battle(T_PANEL + 5, U1)]),
                              2: (a_request(), [a_login(T_BATTLE - 9, U1), a_panel(T_BATTLE - 5, 3, DAY0),
                                                a_battle(T_BATTLE, U1)])})
        got = self.read([d])
        self.assertEqual([p.left for p in got.panels], [3, 2])
        self.assertEqual([b.ms for b in got.battles], [T_BATTLE, T_PANEL + 5])

    def test_a_panel_reply_of_a_stream_with_no_account_is_not_counted(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1)]),
                              2: (a_request("heartbeat"), [a_panel(T_PANEL, 3, DAY0)])})
        got = self.read([d])
        self.assertEqual((got.logins, got.panels), ([U1], []))
        fn = Asked((3, 10))
        self.assertEqual(macro_stream.gate(got, 0, fn), ((22, "no panel reply since the route began"), None, None))
        self.assertEqual(fn.calls, [])

    def test_a_panel_reply_whose_counter_has_no_name_reads_as_0(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1), a_panel(T_PANEL, 3, DAY0, name=None)])})
        got = self.read([d])
        self.assertEqual([p.name for p in got.panels], [0])
        self.assertEqual(macro_stream.gate(got, 0, Asked((3, 10)))[0], (22, "the newest panel reply names no counter"))


# --- the child --------------------------------------------------------------------------------------------------------

class ClientShown(unittest.TestCase):
    def run_with(self, result):
        calls = []

        def run(argv, seconds):
            calls.append((argv, seconds))
            if isinstance(result, Exception):
                raise result
            return result

        return calls, lambda: macro_stream.client_shown(CD, 3, DAY0, DAY0 + 5, run=run)

    def test_a_good_json_line(self):
        calls, shown = self.run_with((0, 'a line of the engine\n{"shown": 3, "max": 10, "pack": "p"}\n', ""))
        self.assertEqual(shown(), (3, 10))
        (argv, seconds), = calls
        self.assertEqual(argv[1:], ["-m", "tools.macro_stream", "shown", str(CD), "3", str(DAY0), str(DAY0 + 5)])
        self.assertEqual(seconds, 120)

    def test_exit_1_raises_with_the_last_line(self):
        _, shown = self.run_with((1, "", "Traceback\nno ParamCD row for counter 7\n"))
        with self.assertRaises(ValueError) as cm:
            shown()
        self.assertEqual(str(cm.exception), "no ParamCD row for counter 7")

    def test_exit_1_with_no_output(self):
        _, shown = self.run_with((1, "", ""))
        with self.assertRaises(ValueError) as cm:
            shown()
        self.assertIn("exit 1", str(cm.exception))

    def test_output_that_is_not_json(self):
        for text in ("", "ten\n", "[3, 10]\n", '{"shown": 3}\n', '{"shown": "3", "max": 10}\n',
                     '{"shown": true, "max": 10}\n', '{"shown": 2.5, "max": 10}\n'):
            _, shown = self.run_with((0, text, ""))
            with self.assertRaises(ValueError) as cm:
                shown()
            self.assertIn("printed no count", str(cm.exception))

    def test_a_timeout(self):
        _, shown = self.run_with(subprocess.TimeoutExpired(["python"], 120))
        with self.assertRaises(ValueError) as cm:
            shown()
        self.assertIn("no answer in 120 s", str(cm.exception))

    def test_a_child_that_does_not_start(self):
        _, shown = self.run_with(FileNotFoundError("python"))
        with self.assertRaises(ValueError) as cm:
            shown()
        self.assertIn("did not start", str(cm.exception))


# --- the commands -----------------------------------------------------------------------------------------------------

class Cli(Streams):
    """`macro_stream.main` on a made-up work folder: two registered accounts, hand-built replies, no child."""

    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        (self.work / "keys").mkdir(parents=True)
        for name, uid in (("one", U1), ("two", U2)):
            (self.work / "keys" / f"{name}.uid").write_text(f"{uid}\n", encoding="utf-8", newline="\n")
        self.shown = Asked((9, 10))

    def run_main(self, *argv, pool_key=None):
        out, err = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        pool_key = pool_key or mock.patch.object(played, "_pool_key", return_value=(object(), KEY))
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}), pool_key, self.hand_built(), \
                mock.patch.object(macro_stream, "client_shown", self.shown), \
                mock.patch.object(macro_stream, "client_rule", side_effect=AssertionError("no runtime in a test")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = macro_stream.main([str(a) for a in argv])
            except SystemExit as e:
                code = e.code
        self.assertEqual(dict(os.environ), before)
        for uid in (U1, U2, U3):
            self.assertNotIn(str(uid), out.getvalue() + err.getvalue())
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_seen_the_accounts_login_a_battle_and_a_newer_panel_reply(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE - 9, U1), a_panel(T_BATTLE - 5, 10, DAY0 - 86400),
                                                a_battle(T_BATTLE, U1), a_panel(T_PANEL, 9, DAY0, name=8)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines, [
            "login in the capture: one",
            "panel replies of one: 2; battles of mode 94: 1",
            f"newest panel reply {played._utc(T_PANEL)}: free attempts shown by the client's rule: 9 of 10 "
            "(stored 9)"])
        self.assertEqual(self.shown.calls, [(8, 9, DAY0, DAY0 + 3700)])

    def test_seen_no_login_no_panel_reply(self):
        d = self.folder("a", {1: (a_request("heartbeat"), [a_reply(T_PANEL)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual((code, lines), (0, ["login in the capture: none",
                                             "panel replies of one: 0; battles of mode 94: 0"]))
        self.assertEqual(self.shown.calls, [])

    def test_seen_another_accounts_login(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U2), a_panel(T_PANEL, 3, DAY0)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual((code, lines), (13, ["login in the capture: two",
                                              "panel replies of one: 0; battles of mode 94: 0"]))

    def test_seen_an_unregistered_accounts_login_beside_the_accounts(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1)]), 2: (a_request(), [a_login(T_BATTLE, U3)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual((code, lines[0]), (13, "login in the capture: an unregistered account"))

    def test_seen_another_accounts_battle_is_13_in_at_most_4_lines(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE - 9, U1), a_panel(T_PANEL, 9, DAY0)]),
                              2: (a_request(), [a_login(T_BATTLE - 9, U2), a_battle(T_BATTLE, U2)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual(code, 13)
        self.assertEqual(lines[:3], ["login in the capture: two", "panel replies of one: 1; battles of mode 94: 0",
                                     "battles of mode 94 of another account: 1"])
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[3].startswith("newest panel reply "))

    def test_seen_another_mode(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE - 9, U1), a_battle(T_BATTLE, U1, mode=14)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one", "--mode", "14")
        self.assertEqual((code, lines[1]), (0, "panel replies of one: 0; battles of mode 14: 1"))

    def test_seen_a_rule_that_gives_no_count(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1), a_panel(T_PANEL, 3, DAY0)])})
        self.shown = Asked(ValueError("no ParamCD row for counter 7"))
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual(code, 1)
        self.assertEqual(lines[2], f"newest panel reply {played._utc(T_PANEL)}: no count by the client's rule "
                                   "(no ParamCD row for counter 7; stored 3)")

    def test_seen_a_panel_reply_that_names_no_counter(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1), a_panel(T_PANEL, 3, DAY0, name=0)])})
        code, lines, _ = self.run_main("seen", d, "--acct", "one")
        self.assertEqual(code, 1)
        self.assertIn("the reply names no counter", lines[2])
        self.assertEqual(self.shown.calls, [])

    def test_seen_usage_errors(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1)])})
        repo = Path(__file__).resolve().parent
        for argv, text in (((d,), "--acct NAME is required"),
                           ((d, "--acct", "three"), "unknown account"),
                           ((d, "--acct", "one", "--acct", "two"), "given twice"),
                           (("--acct", "one"), "FOLDER"),
                           ((self.tmp / "none", "--acct", "one"), "is not a directory"),
                           ((repo, "--acct", "one"), "inside the repository"),
                           ((d, "--acct", "one", "--mode", "x"), "--mode")):
            code, lines, err = self.run_main("seen", *argv)
            self.assertEqual((code, lines), (2, []), argv)
            self.assertIn(text, err)

    def test_seen_the_work_prefix_names_the_main_work_folder(self):
        main = self.tmp / "main"
        self.folder("x", {1: (a_request(), [a_login(T_BATTLE, U1)])}, root=main / "captures" / "streams")
        with mock.patch.object(played.capture_coverage, "main_work", lambda: main):
            code, lines, _ = self.run_main("seen", "WORK/captures/streams/x", "--acct", "one")
        self.assertEqual((code, lines[0]), (0, "login in the capture: one"))

    def test_seen_no_key_or_no_pack(self):
        d = self.folder("a", {1: (a_request(), [a_login(T_BATTLE, U1)])})
        for patch in (mock.patch.object(played, "_pool_key", return_value=(object(), None)),
                      mock.patch.object(played, "_pool_key", side_effect=FileNotFoundError("igame.pbe"))):
            code, lines, err = self.run_main("seen", d, "--acct", "one", pool_key=patch)
            self.assertEqual((code, lines), (1, []))
            self.assertIn("work folder", err)

    def test_check_usage_errors(self):
        for argv in (("check", "extra"), ("check", "--acct", "one"), ("check", "--mode", "94")):
            code, lines, err = self.run_main(*argv)
            self.assertEqual((code, lines), (2, []), argv)
            self.assertIn("unrecognized arguments", err)

    def test_check_with_no_capture_folders(self):
        with mock.patch.object(macro_stream.capture_coverage, "main_work", lambda: self.tmp / "none"):
            code, lines, err = self.run_main("check")
        self.assertEqual((code, lines), (1, []))
        self.assertIn("no capture folders", err)

    def test_shown_and_no_command_usage_errors(self):
        for argv in ((), ("shown",), ("shown", "7", "3", "0"), ("shown", "7", "3", "0", "x"), ("other",)):
            code, lines, _ = self.run_main(*argv)
            self.assertEqual((code, lines), (2, []), argv)


class Check(Streams):
    """`check` with a hand-built rule in place of the runtime: its counts and its exit code."""

    def run_check(self, rule):
        main = self.tmp / "main"
        (main / "captures" / "streams").mkdir(parents=True, exist_ok=True)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(macro_stream.capture_coverage, "main_work", lambda: main), self.hand_built(), \
                mock.patch.object(played, "_pool_key", return_value=(object(), KEY)), \
                mock.patch.object(macro_stream, "client_rule", lambda: (rule, "pack")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = macro_stream.main(["check"])
        return code, out.getvalue().splitlines(), err.getvalue()

    def streams(self, **folders):
        for name, replies in folders.items():
            self.folder(name, {1: (a_request(), replies)}, root=self.tmp / "main" / "captures" / "streams")

    @staticmethod
    def rule(cd, left, stamp, now):
        """The stored count within a day of the stamp, else 10; counter 99 has no row."""
        if cd == 99:
            raise ValueError("no ParamCD row for counter 99")
        return (left if now - stamp < 86400 else 10), 10

    def test_every_reply_in_one_of_the_two_groups(self):
        self.streams(a=[a_panel(T_PANEL, 3, DAY0), a_panel(T_PANEL + 1, 0, DAY0 - 3 * 86400)],
                     b=[a_reply(T_PANEL)], c=[a_panel(T_PANEL, 10, DAY0)])
        code, lines, err = self.run_check(self.rule)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["panel replies: 3 in 2 of 3 folders; the client's rule gives a count for 3 of 3; "
                                 "stored count shown: 2 (stamp of the reply's day); maximum shown: 1 (older stamp); "
                                 "other: 0"])

    def test_a_reply_with_no_count(self):
        self.streams(a=[a_panel(T_PANEL, 3, DAY0), a_panel(T_PANEL + 1, 3, DAY0, name=99),
                        a_panel(T_PANEL + 2, 3, DAY0, name=0)])
        code, lines, err = self.run_check(self.rule)
        self.assertEqual(code, 1)
        self.assertIn("the client's rule gives a count for 1 of 3; stored count shown: 1 ", lines[0])
        self.assertIn("no ParamCD row for counter 99", err)
        self.assertIn("the reply names no counter", err)

    def test_a_count_in_neither_group(self):
        self.streams(a=[a_panel(T_PANEL, 3, DAY0 + 60),               # a stamp that is no day start
                        a_panel(T_PANEL + 1, 3, DAY0 - 86400)])       # an older stamp, the stored count shown
        code, lines, err = self.run_check(lambda cd, left, stamp, now: (left, 10))
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].endswith("gives a count for 2 of 2; stored count shown: 0 (stamp of the reply's "
                                          "day); maximum shown: 0 (older stamp); other: 2"))
        self.assertEqual(len(err.splitlines()), 2)

    def test_no_panel_reply_at_all(self):
        self.streams(a=[a_reply(T_PANEL)])
        code, lines, _ = self.run_check(self.rule)
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("panel replies: 0 in 0 of 1 folders; "))


# --- the work folder --------------------------------------------------------------------------------------------------

KEY_IN_FILE = "test_macro_stream"   # its first folder in WORK/test-captures.json: a finished Dream Hunt capture


class RealData(unittest.TestCase):
    """A recorded play and the recorded peeks, and the client's rule in a child on the hot-update pack."""

    def setUp(self):
        self.work = paths.work_dir()
        if not (self.work / "keys" / "request.key").is_file():
            self.skipTest("no work folder or no request key")
        try:
            self.names = {uid: name for name, uid in registry.load().items()}
            self.pool, self.key = played._pool_key()
        except (OSError, ValueError):
            self.skipTest("no decoded pack or no readable registry in the work folder")
        self.hot = paths.hotupdate_work_dir()

    def play(self):
        folders, _ = real_captures.named(KEY_IN_FILE)
        if not folders:
            self.skipTest(real_captures.needs(KEY_IN_FILE))
        return folders[0]

    def account(self, folder):
        """The registered account whose login the folder holds."""
        names = {self.names.get(uid) for uid in accounts.folder_uids(folder, self.pool, self.key, gate_only=True)}
        if len(names) != 1 or None in names:
            self.skipTest("the capture does not hold the login of one registered account")
        return names.pop()

    def need_pack(self):
        if not (self.hot / "igame" / "Src" / "game_base.luae").is_file():
            self.skipTest("no decoded hot-update pack beside the work folder")

    def on_pack(self, *counter):
        """`client_shown` with its child on the hot-update pack, whatever `GAMELAB_WORK_DIR` says here."""
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.hot)}):
            return self.client_shown(*counter)

    def seen(self, folder, name):
        out = io.StringIO()
        self.client_shown = macro_stream.client_shown
        with mock.patch.object(macro_stream, "client_shown", self.on_pack), contextlib.redirect_stdout(out):
            code = macro_stream.main(["seen", str(folder), "--acct", name])
        return code, out.getvalue().splitlines()

    def test_a_day_boundary_moves_the_count_the_replaced_clock_is_the_one_the_rule_reads(self):
        """(a) A stamp at a UTC day start: 86,399 s later the client shows the stored count, 86,400 s later the
        maximum. Only the NOW handed to the child differs, so the replaced `ed.getServerTime` is what the rule reads."""
        self.need_pack()
        play = self.play()
        got = macro_stream.read([play], self.pool, self.key, 94, registry.load()[self.account(play)])
        if not got.panels:
            self.skipTest("no panel reply of the account in the recorded play")
        cd, stored = got.panels[-1].name, 3
        self.assertGreater(cd, 0)
        self.client_shown = macro_stream.client_shown
        before = self.on_pack(cd, stored, DAY0, DAY0 + 86399)
        after = self.on_pack(cd, stored, DAY0, DAY0 + 86400)
        print(f"\nday boundary: stored {stored}; shown {before[0]} of {before[1]} at +86399 s, "
              f"{after[0]} of {after[1]} at +86400 s")
        self.assertEqual(before[0], stored)
        self.assertEqual(after[0], after[1])
        self.assertEqual(before[1], after[1])
        self.assertGreater(after[1], stored)

    def test_seen_on_the_recorded_peeks(self):
        """(b) A capture pulled before Dream Hunt was opened: the login, no panel reply, no battle."""
        peeks = sorted((self.work / "macros" / "shots").glob("*/streams/part"))
        if not peeks:
            self.skipTest("no recorded peek in the work folder")
        for i, peek in enumerate(peeks):
            with self.subTest(peek=i):
                name = self.account(peek)
                code, lines = self.seen(peek, name)
                self.assertEqual((code, lines), (0, [f"login in the capture: {name}",
                                                     f"panel replies of {name}: 0; battles of mode 94: 0"]))

    def test_seen_on_the_recorded_play(self):
        """(c) The finished capture: at least 1 panel reply and 1 battle of the account, and a count by the rule."""
        self.need_pack()
        play = self.play()
        name = self.account(play)
        code, lines = self.seen(play, name)
        self.assertEqual(lines[0], f"login in the capture: {name}")
        m = re.fullmatch(rf"panel replies of {name}: (\d+); battles of mode 94: (\d+)", lines[1])
        self.assertIsNotNone(m, lines[1])
        self.assertGreaterEqual(int(m.group(1)), 1)
        self.assertGreaterEqual(int(m.group(2)), 1)
        self.assertRegex(lines[2], r"^newest panel reply .* UTC: free attempts shown by the client's rule: "
                                   r"\d+ of \d+ \(stored \d+\)$")
        self.assertEqual((code, len(lines)), (0, 3))


if __name__ == "__main__":
    unittest.main()
