"""ENV-4 part 2, step P2-6: `tools.fetch_queue`, a batch of fetches as one command.

Every test gives `main` a fake `run_child`, a fake `sleep` and a fake clock: no child process is started and nothing
is sent. Queue files, state files and the log folder live in a temporary folder outside the repository; account names,
stage numbers and share ids are made up."""
import contextlib
import io
import json
import os
import signal
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from gamelab import paths
from tools import fetch_queue

THREE = ("a | tools.fetch_records 101 --acct one\n"
         "b | tools.modes fetch --panel dream-realm --acct one\n"
         "c | tools.fetch_records --share 6:1 --acct two\n")
OK = (0, "requests sent: 3 of 600\nstopped: no, finished\n")


class Children:
    """A fake `run_child`: answers from `results` in order (the last one repeats) and keeps every call."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = []   # (argv, log)

    def __call__(self, argv, log):
        self.calls.append((list(argv), log))
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]

    def forms(self):
        """Per call, the words after `-m`: module, then the child's own words."""
        return [argv[2:] for argv, _ in self.calls]


class Sleeper:
    """A fake `sleep` that keeps the seconds asked for; `stop_at` raises KeyboardInterrupt on that call (from 1)."""

    def __init__(self, stop_at=None):
        self.waits, self.stop_at = [], stop_at

    def __call__(self, secs):
        self.waits.append(secs)
        if self.stop_at == len(self.waits):
            raise KeyboardInterrupt


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.queue = self.tmp / "queue.txt"
        self.state = self.tmp / "queue.txt.state.json"

    def write(self, text):
        with open(self.queue, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return str(self.queue)

    def call(self, *argv, results=(OK,), sleep=None):
        """Run `main` with fakes inside a patched environment: (exit code, printed lines, children, sleeper, stderr)."""
        children, sleeper, lines, err = Children(results), sleep or Sleeper(), [], io.StringIO()
        ticks = iter(range(0, 10 ** 6, 7))   # the fake clock: every child takes 7 s
        with mock.patch.dict(os.environ, {paths.WORK_DIR_ENV: str(self.work)}), contextlib.redirect_stderr(err):
            try:
                code = fetch_queue.main(list(argv), run_child=children, sleep=sleeper, clock=lambda: next(ticks),
                                        now=lambda: datetime(2020, 1, 2, 3, 4, 5, tzinfo=timezone.utc), out=lines.append)
            except SystemExit as e:
                code = e.code
        return code, lines, children, sleeper, err.getvalue()

    def refused(self, text, word=None):
        """`plan` on a queue of `text` exits 2 before any child; `word` must be in what it says."""
        code, lines, children, _, err = self.call("plan", self.write(text))
        self.assertEqual((code, lines, children.calls), (2, [], []), err)
        if word:
            self.assertIn(word, err)
        return err


class QueueFileTest(Case):
    def test_empty_file_and_comments_only(self):
        self.refused("", "no item")
        self.refused("# nothing yet\n\n   # still nothing\n", "no item")

    def test_duplicate_name(self):
        err = self.refused("a | tools.fetch_records 1 --acct one\n\na | tools.fetch_records 2 --acct one\n")
        self.assertIn("line 3", err)

    def test_name_with_a_space(self):
        self.assertIn("line 1", self.refused("my item | tools.fetch_records 1 --acct one\n"))

    def test_other_module(self):
        self.assertIn("line 2", self.refused("a | tools.fetch_records 1 --acct one\nb | tools.arena fetch --acct one\n"))
        self.refused("a | tools.lineup 1 --acct one\n", "line 1")
        self.refused("a | python -m tools.fetch_records 1 --acct one\n", "line 1")
        self.refused("a tools.fetch_records 1 --acct one\n", "line 1")

    def test_modes_without_fetch(self):
        self.refused("a | tools.modes check --acct one\n", "line 1")
        self.refused("a | tools.modes --panel dura --acct one\n", "line 1")

    def test_destination_or_form_in_a_line(self):
        for args in ("1 --acct one --live", "1 --to 127.0.0.1:1 --acct one", "1 --to=127.0.0.1:1 --acct one",
                     "run 1 --acct one", "plan 1 --acct one"):
            with self.subTest(args=args):
                self.refused(f"a | tools.fetch_records {args}\n", "line 1")
        self.refused("a | tools.modes fetch run --panel dura --acct one\n", "line 1")
        self.refused("a | tools.modes fetch --panel dura --acct one --live\n", "line 1")

    def test_help_word_in_a_line(self):
        ok = "a | tools.fetch_records 101 --acct one\n"
        for word in ("-h", "--help", "--hel", "--he", "--h", "-hx"):
            for line in (f"b | tools.fetch_records 102 {word} --acct one\n",
                         f"b | tools.modes fetch --panel dura --acct one {word}\n",
                         f"b | tools.fetch_records 102 --acct one \"{word}\"\n"):
                with self.subTest(word=word, line=line):
                    err = self.refused(ok + line, "line 2")
                    self.assertIn(f"`{word}`", err)
                    self.assertNotIn("line 1", err)
                    code, lines, children, _, err = self.call("run", str(self.queue), "--to", "127.0.0.1:1")
                    self.assertEqual((code, lines, children.calls), (2, [], []))
                    self.assertIn("line 2", err)
                    self.assertFalse(self.state.exists())

    def test_words_that_are_not_help_words_still_parse(self):
        text = ("a | tools.fetch_records 101 --share 6:1 --acct one\n"
                "b | tools.modes fetch --share dream-hunt --ahead 3 --acct=help\n"
                "c | tools.fetch_records 102 help h --hero --helper --help=x --acct=-h\n")   # the children's to refuse
        items, problems = fetch_queue.parse_queue(text)
        self.assertEqual(problems, [])
        self.assertEqual([i.args for i in items], [("101", "--share", "6:1", "--acct", "one"),
                                                   ("--share", "dream-hunt", "--ahead", "3", "--acct=help"),
                                                   ("102", "help", "h", "--hero", "--helper", "--help=x", "--acct=-h")])
        code, lines, children, _, _ = self.call("plan", self.write(text[:text.index("b |")]),
                                                results=[(0, "request upper bound: 13 (budget 600, within)\n")])
        self.assertEqual((code, lines), (0, ["items: 1, request bound: 13"]))
        self.assertEqual(children.forms(), [["tools.fetch_records", "plan", "101", "--share", "6:1", "--acct", "one"]])

    def test_acct_exactly_once(self):
        self.refused("a | tools.fetch_records 1\n", "--acct")
        self.refused("a | tools.fetch_records 1 --acct one --acct one\n", "--acct")
        self.refused("a | tools.fetch_records 1 --acct=one --acct two\n", "--acct")
        self.refused("a | tools.fetch_records 1 --acct\n", "--acct")
        code, lines, children, _, _ = self.call("plan", self.write("a | tools.fetch_records 1 --acct=one\n"),
                                                results=[(0, "request upper bound: 13 (budget 600, within)\n")])
        self.assertEqual((code, lines), (0, ["items: 1, request bound: 13"]))
        self.assertEqual(children.forms(), [["tools.fetch_records", "plan", "1", "--acct=one"]])

    def test_quotes_and_a_later_bar(self):
        items, problems = fetch_queue.parse_queue('a | tools.fetch_records --note "two words" x|y --acct one\n')
        self.assertEqual(problems, [])
        self.assertEqual(items, [fetch_queue.Item("a", "tools.fetch_records",
                                                  ("--note", "two words", "x|y", "--acct", "one"))])
        self.refused('a | tools.fetch_records "open --acct one\n', "line 1")

    def test_queue_inside_the_repository(self):
        inside = paths.REPO_ROOT / "tests" / "no-such-queue.txt"   # refused by its place, never created
        code, lines, children, _, err = self.call("plan", str(inside))
        self.assertEqual((code, lines, children.calls), (2, [], []))
        self.assertIn("inside the repository", err)
        self.assertFalse(inside.exists())

    def test_missing_file(self):
        code, _, children, _, _ = self.call("plan", str(self.tmp / "none.txt"))
        self.assertEqual((code, children.calls), (2, []))


class RunOptionsTest(Case):
    def test_neither_or_both_destinations(self):
        q = self.write(THREE)
        for extra in ((), ("--live", "--to", "127.0.0.1:9000")):
            with self.subTest(extra=extra):
                code, lines, children, _, _ = self.call("run", q, *extra)
                self.assertEqual((code, lines, children.calls), (2, [], []))

    def test_to_must_be_loopback_with_a_port(self):
        q = self.write(THREE)
        for to in ("10.0.0.1:80", "127.0.0.1", "127.0.0.1:0", "127.0.0.1:70000", "localhost:80", "127.0.0.1:80/x"):
            with self.subTest(to=to):
                code, lines, children, _, _ = self.call("run", q, "--to", to)
                self.assertEqual((code, lines, children.calls), (2, [], []))

    def test_pause_and_retry_wait_must_be_finite_and_not_negative(self):
        q = self.write(THREE)
        for flag in ("--pause", "--retry-wait"):
            for v in ("-1", "nan", "inf"):
                with self.subTest(flag=flag, v=v):
                    code, lines, children, _, _ = self.call("run", q, "--to", "127.0.0.1:9000", f"{flag}={v}")
                    self.assertEqual((code, lines, children.calls), (2, [], []))
        self.assertFalse(self.state.exists())


class PlanTest(Case):
    FORMS = (("stages: 1, groups: 1, fetched within 24 h: 0, to fetch: 1\n"
              "request upper bound: 13 (budget 600, within); at 2 s per request: 26 s (0.4 min)\n", 13),
             ("items: 2, fetched within 24 h: 0, to fetch: 2\n"
              "requests: at most 26 (2 logins + 2 groups x up to 12 requests)\n", 26),
             ("panels: 1 (dream-realm); requests: 3 (2 logins + 1 panels), budget 600\n"
              "at 2 s per request: 6 s (0.1 min)\n", 3))

    def test_three_output_forms(self):
        for text, want in self.FORMS:
            self.assertEqual(fetch_queue.bound(text), want)
        code, lines, children, sleeper, _ = self.call("plan", self.write(THREE), results=[(0, t) for t, _ in self.FORMS])
        self.assertEqual((code, lines), (0, ["items: 3, request bound: 42"]))
        self.assertEqual(children.forms(), [["tools.fetch_records", "plan", "101", "--acct", "one"],
                                            ["tools.modes", "fetch", "plan", "--panel", "dream-realm", "--acct", "one"],
                                            ["tools.fetch_records", "plan", "--share", "6:1", "--acct", "two"]])
        self.assertEqual(sleeper.waits, [])
        self.assertEqual([argv[:2] for argv, _ in children.calls], [[sys.executable, "-m"]] * 3)
        self.assertEqual([log.name for _, log in children.calls],
                         [f"fetch-queue-20200102T030405Z-{n}.log" for n in "abc"])
        self.assertEqual({log.parent for _, log in children.calls}, {self.work / "logs"})
        self.assertFalse(self.state.exists())

    def test_upper_bound_line_wins_over_requests_line(self):
        text = ("items: 1, fetched within 24 h: 0, to fetch: 1\nrequests: at most 12 (2 logins + 1 list + up to 10 "
                "record queries)\nrequest upper bound: 13 (budget 600, within); at 2 s per request: 26 s (0.4 min)\n")
        self.assertEqual(fetch_queue.bound(text), 13)
        self.assertEqual(fetch_queue.bound("requests: 0\nrequest upper bound: 0 (budget 600, within)\n"), 0)

    def test_child_with_no_bound_line(self):
        code, lines, children, _, _ = self.call("plan", self.write(THREE),
                                                results=[(0, "request upper bound: 13\n"), (0, "requests sent: 3 of 600\n"),
                                                         (0, "requests: 4\n")])
        self.assertEqual(code, 1)
        self.assertEqual(len(children.calls), 3)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("b: no request bound"), lines)
        self.assertIn(str(children.calls[1][1]), lines[0])
        self.assertEqual(lines[1], "items: 3, planned: 2")

    def test_child_that_exits_2(self):
        code, lines, _, _, _ = self.call("plan", self.write(THREE),
                                         results=[(2, "request upper bound: 700 (budget 600, OVER)\n"),
                                                  (0, "requests: 3\n")])
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("a: exit 2; log: "), lines)
        self.assertEqual(lines[1:], ["items: 3, planned: 2"])


class RunTest(Case):
    TO = ("--to", "127.0.0.1:9000")

    def marks(self, kind="to"):
        return sorted(json.loads(self.state.read_text(encoding="utf-8"))["done"][kind])

    def test_all_succeed(self):
        code, lines, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["a: exit 0 in 7 s; stopped: no, finished", "b: exit 0 in 7 s; stopped: no, finished",
                                 "c: exit 0 in 7 s; stopped: no, finished", "queue: 3 of 3 done"])
        self.assertEqual(len(children.calls), 3)
        self.assertEqual(sleeper.waits, [120.0, 120.0])   # N - 1 pauses, none after the last
        self.assertEqual(self.marks(), ["a", "b", "c"])
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["queue.txt", "queue.txt.state.json", "work"])

    def test_last_line_is_cut_at_200_characters(self):
        code, lines, _, _, _ = self.call("run", self.write("a | tools.fetch_records 1 --acct one\n"), *self.TO,
                                         results=[(0, "first\n" + "x" * 500 + "\n\n")])
        self.assertEqual((code, lines[0]), (0, "a: exit 0 in 7 s; " + "x" * 200))

    def test_exit_8_with_retry_wait_then_0(self):
        code, lines, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO, "--retry-wait", "5",
                                                      "--pause", "30",
                                                      results=[(8, "stopped: reply timeout\n"), OK])
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "a: exit 8; retry in 5 s")
        self.assertEqual(lines[-1], "queue: 3 of 3 done")
        self.assertEqual(len(children.calls), 4)            # a twice, then b and c
        self.assertEqual(children.calls[0], children.calls[1])   # the same command and the same log
        self.assertEqual(sleeper.waits, [5.0, 30.0, 30.0])  # one wait, then the pauses

    def test_exit_8_without_retry_wait_stops(self):
        code, lines, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO, results=[OK, (8, "timeout\n")])
        self.assertEqual(code, 8)
        self.assertEqual(len(children.calls), 2)
        self.assertEqual(lines[1], f"b: exit 8; queue stopped, 1 of 3 done; log: {children.calls[1][1]}")
        self.assertEqual(lines[2:], ["queue: 1 of 3 done"])
        self.assertEqual(sleeper.waits, [120.0])
        self.assertEqual(self.marks(), ["a"])

    def test_exit_5_twice_with_retry_wait_stops(self):
        code, lines, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO, "--retry-wait", "5",
                                                      results=[(5, "disconnect\n")])
        self.assertEqual(code, 5)
        self.assertEqual(len(children.calls), 2)
        self.assertEqual(sleeper.waits, [5.0])
        self.assertEqual(lines[0], "a: exit 5; retry in 5 s")
        self.assertTrue(lines[1].startswith("a: exit 5; queue stopped, 0 of 3 done; log: "), lines)
        self.assertEqual(lines[2:], ["queue: 0 of 3 done"])
        self.assertFalse(self.state.exists())

    def test_exit_3_with_retry_wait_stops_at_once(self):
        code, lines, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO, "--retry-wait", "5",
                                                      results=[(3, "refusal\n")])
        self.assertEqual((code, len(children.calls), sleeper.waits), (3, 1, []))
        self.assertTrue(lines[0].startswith("a: exit 3; queue stopped, 0 of 3 done"), lines)

    def test_rerun_after_a_stop(self):
        q = self.write(THREE)
        self.assertEqual(self.call("run", q, *self.TO, results=[OK, (8, "timeout\n")])[0], 8)
        code, lines, children, sleeper, _ = self.call("run", q, *self.TO)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "a: done earlier")
        self.assertEqual([f[0:2] for f in children.forms()], [["tools.modes", "fetch"], ["tools.fetch_records", "run"]])
        self.assertEqual(sleeper.waits, [120.0])   # between b and c only: a ran no child
        self.assertEqual(lines[-1], "queue: 3 of 3 done")
        code, lines, children, sleeper, _ = self.call("run", q, *self.TO)
        self.assertEqual((code, len(children.calls), sleeper.waits), (0, 0, []))
        self.assertEqual(lines, ["a: done earlier", "b: done earlier", "c: done earlier", "queue: 3 of 3 done"])

    def test_changed_args_run_again(self):
        self.assertEqual(self.call("run", self.write(THREE), *self.TO)[0], 0)
        q = self.write(THREE.replace("101 --acct one", "102 --acct one"))
        code, lines, children, _, _ = self.call("run", q, *self.TO)
        self.assertEqual(code, 0)
        self.assertEqual(children.forms(), [["tools.fetch_records", "run", "102", "--acct", "one", *self.TO]])
        self.assertEqual(lines[1:3], ["b: done earlier", "c: done earlier"])

    def test_fresh_runs_all(self):
        q = self.write(THREE)
        self.assertEqual(self.call("run", q, *self.TO)[0], 0)
        code, lines, children, _, _ = self.call("run", q, *self.TO, "--fresh")
        self.assertEqual((code, len(children.calls)), (0, 3))
        self.assertNotIn("a: done earlier", lines)

    def test_fresh_keeps_the_other_kind_and_passes_a_broken_state_file(self):
        q = self.write(THREE)
        self.assertEqual(self.call("run", q, "--live")[0], 0)
        self.assertEqual(self.call("run", q, *self.TO, "--fresh", results=[OK, (3, "refusal\n")])[0], 3)
        self.assertEqual((self.marks("live"), self.marks("to")), (["a", "b", "c"], ["a"]))
        with open(self.state, "w", encoding="utf-8", newline="\n") as f:
            f.write("{not json")
        code, lines, children, _, err = self.call("run", q, *self.TO)
        self.assertEqual((code, lines, children.calls), (2, [], []))
        self.assertIn("--fresh", err)
        self.assertEqual(self.call("run", q, *self.TO, "--fresh")[0], 0)
        self.assertEqual(self.marks("to"), ["a", "b", "c"])

    def test_to_done_then_live_runs_every_item(self):
        q = self.write(THREE)
        self.assertEqual(self.call("run", q, *self.TO)[0], 0)
        code, lines, children, _, _ = self.call("run", q, "--live")
        self.assertEqual((code, len(children.calls)), (0, 3))
        self.assertFalse([s for s in lines if "done earlier" in s])
        self.assertEqual((self.marks("live"), self.marks("to")), (["a", "b", "c"], ["a", "b", "c"]))

    def test_live_done_then_to_then_live_is_done_earlier(self):
        q = self.write(THREE)
        self.assertEqual(self.call("run", q, "--live")[0], 0)
        code, _, children, _, _ = self.call("run", q, "--to", "127.0.0.1:9001", results=[OK, (3, "refusal\n")])
        self.assertEqual((code, len(children.calls)), (3, 2))        # the items run: no `to` mark yet
        self.assertEqual((self.marks("live"), self.marks("to")), (["a", "b", "c"], ["a"]))
        code, _, children, _, _ = self.call("run", q, "--to", "127.0.0.1:9002")   # another port: the same kind
        self.assertEqual((code, len(children.calls)), (0, 2))
        code, lines, children, _, _ = self.call("run", q, "--live")
        self.assertEqual((code, len(children.calls)), (0, 0))
        self.assertEqual(lines, ["a: done earlier", "b: done earlier", "c: done earlier", "queue: 3 of 3 done"])

    def test_keyboard_interrupt_during_a_pause(self):
        code, lines, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO, sleep=Sleeper(stop_at=2))
        self.assertEqual(code, 130)
        self.assertEqual(len(children.calls), 2)
        self.assertEqual(lines[-1], "queue: 2 of 3 done")
        self.assertEqual(self.marks(), ["a", "b"])
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["queue.txt", "queue.txt.state.json", "work"])

    def test_live_is_each_childs_last_argument(self):
        code, _, children, _, _ = self.call("run", self.write(THREE), "--live", "--pause", "0")
        self.assertEqual(code, 0)
        self.assertEqual(children.forms(), [["tools.fetch_records", "run", "101", "--acct", "one", "--live"],
                                            ["tools.modes", "fetch", "run", "--panel", "dream-realm", "--acct", "one",
                                             "--live"],
                                            ["tools.fetch_records", "run", "--share", "6:1", "--acct", "two", "--live"]])
        self.assertFalse([a for f in children.forms() for a in f if a.startswith("--to")])

    def test_to_is_each_childs_last_two_arguments(self):
        code, _, children, sleeper, _ = self.call("run", self.write(THREE), *self.TO, "--pause", "0")
        self.assertEqual((code, sleeper.waits), (0, []))
        for form in children.forms():
            self.assertEqual(form[-2:], ["--to", "127.0.0.1:9000"])
            self.assertEqual((form.count("--to"), form.count("--live")), (1, 0))


class RunChildTest(Case):
    """The real `run_child` with a fake `Popen`: no process is started."""

    class Proc:
        def __init__(self, waits):
            self.waits, self.signals = list(waits), []

        def wait(self):
            r = self.waits.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r

        def poll(self):
            return None

        def send_signal(self, sig):
            self.signals.append(sig)

    def popen(self, proc, said=b"requests: 3\n"):
        def fake(argv, **kw):
            self.kw = kw
            kw["stdout"].write(said)
            kw["stdout"].flush()
            return proc
        return fake

    def test_output_goes_to_the_log_after_the_command(self):
        log = self.tmp / "a.log"
        argv = [sys.executable, "-m", "tools.fetch_records", "plan", "1", "--acct", "one"]
        self.assertEqual(fetch_queue.run_child(argv, log, popen=self.popen(self.Proc([0]))), (0, "requests: 3\n"))
        self.assertEqual(fetch_queue.run_child(argv, log, popen=self.popen(self.Proc([-9]), b"again\n")), (137, "again\n"))
        self.assertEqual(log.read_text(encoding="utf-8"),
                         "$ python -m tools.fetch_records plan 1 --acct one\nrequests: 3\n"
                         "$ python -m tools.fetch_records plan 1 --acct one\nagain\n")
        self.assertEqual(self.kw["cwd"], str(paths.REPO_ROOT))
        self.assertNotIn("env", self.kw)   # the caller's environment

    def test_ctrl_c_signals_the_child_and_waits(self):
        proc = self.Proc([KeyboardInterrupt(), -2])
        with self.assertRaises(KeyboardInterrupt):
            fetch_queue.run_child([sys.executable, "-m", "tools.fetch_records", "run"], self.tmp / "a.log",
                                  popen=self.popen(proc))
        self.assertEqual((proc.signals, proc.waits), ([signal.SIGINT], []))


if __name__ == "__main__":
    unittest.main()
