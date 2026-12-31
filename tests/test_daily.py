"""OPT-75: scripts/daily.py, the daily runner, against a fake `pc.py`, fake tools and a fake clock. No PC, no server, no
game data: names, times and texts are made up, except that `run_state` is read against scripts/pc.py's own state_line()."""
import argparse
import contextlib
import fcntl
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import daily  # noqa: E402
import pc  # noqa: E402
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)

DAY = 86400
TODAY = 20000 * DAY
NOW = TODAY + 36000  # 2024-10-04 10:00 UTC
LOGIN = (TODAY + 3600) * 1000  # 01:00 UTC of that day
AT = 3 * 3600  # the daily login of a test that has one, "03:00"
SETTINGS = {"version": 2, "tree": "", "folders": [], "workers": 3, "recipes": []}  # `tree` is set by the test
R10 = "start: inputs: 3 of 4 files in step, 1 to send (0.1 MB) (R10; scripts/pc.py inputs --push)"
R16 = "start: the file of the stored record formations is not what the history store gives now (R16; scripts/pc.py inputs --push)"
R13 = "start: no parity record for this state of the code, 0123456789abcdef (R13; scripts/pc.py parity)"
R5 = "start: other-1 is live or queued; --after other-1 puts this run behind it (R5)"
ALLOWED = {"inputs", "start", "look", "wait", "fetch", "resume", "runs"}  # with the tools' own commands, all that may be built
SEEN = set()  # the first words of every pc.py command that any test of this file saw


class Ended(BaseException):
    """The test has seen enough of the loop."""


class DailyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "afk-work"
        self.today = self.work / "today"
        self.today.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        env.start()
        self.addCleanup(env.stop)
        self.now, self.end = NOW, None
        self.calls, self.said, self.states = [], [], []
        self.scripts = []  # (the pc.py or -m, verb, name) of each child
        self.answers = {}  # verb or tool: the answers still to give, each (code, text) or a function that gives one
        self.on_pc = {}  # run: its state line; what `start` makes and `wait` ends
        self.targets = {"2024-10-04/legend-trial/t1": ["unfinished", 7], "2024-10-04/dura/t2": ["stale", 3]}
        self.tree, self.other = (self.tree_of(x) for x in ("tree", "other"))
        self.runs = [self.run_of("d1004-lt-t1-f7-a1", "2024-10-04/legend-trial/t1", "legend-trial"),
                     self.run_of("d1004-du-t2-f3-a1", "2024-10-04/dura/t2", "dura")]
        self.login = {"login_ms": LOGIN, "login_folder": None, "newest_ms": LOGIN}
        self.settings()

    # ---- the world

    def tree_of(self, name):
        """A folder that has a scripts/pc.py; it is never called."""
        tree = self.work.parent / name
        (tree / "scripts").mkdir(parents=True)
        (tree / "scripts" / "pc.py").touch()
        return str(tree)

    def run_of(self, name, target, kind, **more):
        return {"target": target, "name": name, "kind": kind, "recipe": {"legend-trial": "lt"}.get(kind, kind), "variant": "", "class": "must",
                "minutes": 9, "tree": self.tree, "pc": "own", "start": [], **more,
                "decided": ["made-up words for a run", "2024-10-01"],
                "argv": ["tools.modes", kind, "cap-a", "--acct", "one", "--date", target[:10]]}

    def put(self, end, doc):
        (self.today / f"one{end}").write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")

    def get(self, end):
        return json.loads((self.today / f"one{end}").read_text(encoding="utf-8"))

    def settings(self, **more):
        self.put("-daily.json", {**SETTINGS, "tree": self.tree, **more})

    def ledger(self, *entries):
        self.put("-ledger.json", {"version": 1, "runs": [
            {"target": "2024-10-04/legend-trial/t1", "login_ms": LOGIN, "before": ["unfinished", 7], "after": None,
             "started": 1, "ended": None, **e} for e in entries]})

    def outcomes(self):
        return [r["outcome"] for r in self.get("-ledger.json")["runs"]]

    def write_plan(self):
        """What tools.today plan does: a target whose run is over is not planned again."""
        file = self.today / "one-ledger.json"
        over = {r["target"] for r in (json.loads(file.read_text())["runs"] if file.exists() else [])
                if r["outcome"] not in daily.LIVE}
        self.put("-plan.json", {"version": 1, "account": "one", "made": int(self.now * 1000), **self.login, "lines": [],
                                "targets": [{"id": k, "state": v[0], "stop": v[1]} for k, v in self.targets.items()],
                                "runs": [r for r in self.runs if r["target"] not in over], "not_run": []})

    def call(self, argv, timeout=None):
        self.assertIsInstance(argv, list)
        self.assertTrue(all(isinstance(a, str) for a in argv), argv)
        self.assertEqual(argv[0], sys.executable)
        self.scripts.append((argv[1], *argv[2:4]))
        if argv[1].endswith("scripts/pc.py"):
            key, name = argv[2], argv[3] if len(argv) > 3 else None
            SEEN.add(tuple(argv[2:4]) if key == "inputs" else (key,))
            if key == "start":
                self.assertNotIn("--busy-ok", argv[4:argv.index("--")])
                if "--unchecked" in argv:
                    self.assertIn("--unchecked", next(r for r in self.runs if r["name"] == name)["start"])
            key = "dry" if "--dry" in argv else key
        else:
            self.assertEqual((argv[1], argv[-2:]), ("-m", ["--acct", "one"]))
            key, name = argv[3], None  # sheet, plan or fetch
            key = {"fetch": "login", "write": "starts"}.get(key, key)
        self.calls.append((key, *argv[3:]) if argv[1].endswith("scripts/pc.py") else (key,))
        queue = self.answers.get(key)
        if queue:
            answer = queue.pop(0) if isinstance(queue, list) else queue
            answer = answer() if callable(answer) else answer
            if answer is not None:
                return answer
        return self.usual(key, name)

    def usual(self, key, name):
        if key == "sheet":
            self.put("-sheet.json", {"now": self.now, "n": len(self.calls)})
        elif key == "plan":
            self.write_plan()
        elif key == "start":
            self.on_pc[name] = "attempt 1 running for 0:01"
        elif key == "resume":
            self.on_pc[name] = "attempt 2 running for 0:01"
        elif key in ("look", "wait"):
            if name not in self.on_pc:
                return 2, f"look: there is no run {name} on the PC\n"
            if key == "wait" and "running" in self.on_pc[name]:
                self.on_pc[name] = "attempt 1 ended, exit 0 after 1:00"
            line = self.on_pc[name]
            code = 10 if "running" in line or "queued" in line else 12 if "exit" not in line else 0 if "exit 0" in line else 11
            return code, f"{name}: {line}\nprocesses: 0; new files: 0\n"
        elif key == "fetch":
            folder = self.work / "pc-runs" / name
            folder.mkdir(parents=True, exist_ok=True)
            if not (folder / "log.txt").exists():
                (folder / "log.txt").write_text(f"Trial: login of fetch-x, {daily.utc(self.login['login_ms'] / 1000)} UTC\n",
                                                encoding="utf-8")
        return 0, f"{key}: fine\n"

    def sleep(self, seconds):
        self.now += seconds
        file = self.today / "one-run.json"
        if file.exists():
            self.states.append((self.now, self.get("-run.json")))
        if self.end is not None and self.now >= self.end:
            raise Ended

    def daily(self, *argv):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                return daily.main(["--acct", "one", *argv], call=self.call, clock=lambda: self.now, sleep=self.sleep,
                                  say=self.said.append)
            except SystemExit as e:
                self.said.append(err.getvalue())
                return e.code

    def loop(self, hours=1.0):
        """`run` until `hours` of the fake clock are over; the exit code, or None when it still ran."""
        self.end = self.now + hours * 3600
        try:
            return self.daily("run")
        except Ended:
            return None

    def verbs(self, *only):
        return [c[0] for c in self.calls if not only or c[0] in only]

    def pc_calls(self):
        return [c for c in self.calls if c[0] not in ("sheet", "starts", "plan", "login")]

    def of(self, verb):
        return [c for c in self.calls if c[0] == verb]

    # ---- the state line

    def test_the_state_line_is_the_one_of_pc_py(self):
        base = {"attempt": 0, "seconds": 3700, "after": None, "exit": None}
        for state, more in (("queued", {}), ("queued", {"after": "other-1"}), ("running", {}), ("running", {"attempt": 3}),
                            ("ended", {"exit": 0}), ("ended", {"exit": 7}), ("died", {"attempt": 2}), ("stopped", {})):
            seen = {**base, "state": state, **more}
            line = pc.state_line("d1004-lt-t1-f7-a1", seen)
            self.assertEqual(daily.run_state(f"{line}\nprocesses: 1; new files: 0"), (state, seen["attempt"] or 1), line)
        for text in ("", "look: there is no run x on the PC", "look: x: attempt 1 running"):
            self.assertEqual(daily.run_state(text), (None, 0))

    # ---- the way through

    def test_two_runs_one_after_the_other(self):
        self.assertIsNone(self.loop(0.5))
        first, second = (r["name"] for r in self.runs)
        self.assertEqual([c[:2] for c in self.pc_calls()[:10]], [
            (v, "--push" if v == "inputs" else n) for n in (first, second) for v in ("inputs", "start", "look", "wait", "fetch")])
        self.assertEqual(self.of("start")[0], (
            "start", first, "--tree", self.tree, "--workers", "3", "--decided", "made-up words for a run",
            "--decided-on", "2024-10-01", "--", *self.runs[0]["argv"]))
        self.assertEqual(self.of("fetch")[0], ("fetch", first, "--tree", self.tree))
        one, two = self.get("-ledger.json")["runs"]
        self.assertEqual({k: one[k] for k in ("name", "target", "login_ms", "before", "after", "outcome")},
                         {"name": first, "target": self.runs[0]["target"], "login_ms": LOGIN, "before": ["unfinished", 7],
                          "after": ["unfinished", 7], "outcome": "done"})
        self.assertNotIn("note", one)
        self.assertIs(one["checked"], True)
        self.assertEqual((two["outcome"], self.get("-run.json")["state"]), ("done", "idle"))
        # after a run: one sheet, the plan, what became of the target, the plan again, and on
        self.assertEqual(self.verbs()[self.verbs().index("fetch"):][:5], ["fetch", "sheet", "plan", "plan", "inputs"])

    def test_once_is_one_run(self):
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(len(self.of("start")), 1)

    def test_the_entry_is_written_before_the_start(self):
        seen = []
        self.answers["start"] = [lambda: seen.append(self.outcomes())]
        self.answers["wait"] = [lambda: seen.append(self.outcomes())]
        self.daily("once")
        self.assertEqual(seen, [["starting"], ["running"]])

    def test_a_sheet_without_events_is_a_sheet(self):
        def written():
            self.usual("sheet", None)
            return 1, "events: not read"
        self.answers["sheet"] = [written, written]
        self.assertEqual(self.daily("once"), 0)
        self.answers["sheet"] = [(1, "one: 0 logins read")]
        self.assertEqual(self.daily("once"), 1)
        self.assertIn("0 logins read", self.get("-run.json")["text"])

    def test_the_day_turns_between_the_sheet_and_the_plan(self):
        def turned():
            self.now += DAY
            return 1, "today: the sheet is of an earlier day"
        self.answers["plan"] = [turned]
        self.assertEqual(self.daily("once"), 0)
        self.answers["plan"] = [(1, "today: no sheet")]
        self.assertEqual(self.daily("once"), 1)

    def test_nothing_to_run_checks_once_an_hour(self):
        self.runs = []
        self.assertIsNone(self.loop(1.9))
        self.assertEqual(self.verbs("inputs", "start", "dry"), ["inputs"] * 2)
        self.assertEqual(len(self.of("sheet")), 8)  # every quarter of an hour
        self.assertEqual(self.get("-run.json")["check"]["lines"], ["no run is planned, so no start was tried"])

    # ---- exit 12, 11 and the fetch

    def test_a_run_that_died_is_resumed_three_times(self):
        name = self.runs[0]["name"]
        n = iter(range(1, 9))
        self.answers["look"] = lambda: (12, f"{name}: attempt {next(n)} died after at most 0:10\n")
        self.assertEqual(self.loop(), 12)
        self.assertEqual(len(self.of("resume")), 3)
        self.assertEqual((self.outcomes(), len(self.of("start"))), (["failed"], 1))
        self.assertIn(f"scripts/pc.py fetch {name}", self.get("-run.json")["fix"])

    def test_a_run_that_died_once_goes_on(self):
        def died():
            self.on_pc[self.runs[0]["name"]] = "attempt 1 died after at most 0:10"
            return 12, "died"
        self.answers["wait"] = [died]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("start", "wait", "resume", "fetch"), ["start", "wait", "resume", "wait", "fetch"])

    def test_a_resume_that_is_busy_or_gets_no_answer(self):
        self.ledger({"name": self.runs[0]["name"], "outcome": "running"})
        self.on_pc[self.runs[0]["name"]] = "attempt 1 died after at most 0:10"
        self.answers["resume"] = [(5, "resume: other-1 is live or queued"), (3, "resume: no answer")]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("look", "resume", "wait"), ["look", "resume"] * 3 + ["look", "wait"])

    def test_a_run_that_was_stopped_ends_the_runner(self):
        def stopped():
            self.on_pc[self.runs[0]["name"]] = "attempt 1 stopped"
            return 12, "stopped"
        self.answers["wait"] = [stopped]
        self.assertEqual(self.loop(), 12)
        self.assertEqual((self.outcomes(), self.of("resume"), len(self.of("start")), self.of("fetch")), (["stopped"], [], 1, []))
        self.assertEqual(self.get("-run.json")["state"], "stopped")

    def ends(self, code):
        def end():
            name = self.calls[-1][1]
            self.on_pc[name] = f"attempt 1 ended, exit {code} after 0:05"
            return 11, f"{name}: {self.on_pc[name]}\n"
        return end

    def test_a_failed_run_is_fetched_in_part_and_the_next_is_planned(self):
        self.answers["wait"] = [self.ends(1)]
        self.answers["fetch"] = [lambda: (1, "fetch: partial") if self.usual("fetch", self.calls[-1][1]) else None]
        self.assertIsNone(self.loop(0.5))
        self.assertEqual(self.of("fetch")[0][-1], "--partial")
        self.assertNotIn("--partial", self.of("fetch")[1])
        self.assertEqual(self.outcomes(), ["failed", "done"])

    def test_two_failed_runs_in_a_row_are_a_stop(self):
        self.answers["wait"] = [self.ends(1), self.ends(1)]
        self.assertEqual(self.loop(), 11)
        self.assertEqual((self.outcomes(), len(self.of("fetch"))), (["failed", "failed"], 2))

    def test_failed_runs_with_a_good_one_between_are_no_stop(self):
        self.targets["2024-10-04/dura/t3"] = ["stale", 1]
        self.runs.append(self.run_of("d1004-du-t3-f1-a1", "2024-10-04/dura/t3", "dura"))
        self.answers["wait"] = [self.ends(1), None, self.ends(1)]
        self.assertIsNone(self.loop(0.5))
        self.assertEqual(self.outcomes(), ["failed", "done", "failed"])

    def test_once_says_that_its_run_failed(self):
        self.answers["wait"] = [self.ends(1)]
        self.assertEqual(self.daily("once"), 11)

    def test_a_fetch_that_is_not_through_is_a_stop(self):
        for wait, code in ((None, 1), (None, 6), (self.ends(1), 6)):
            with self.subTest(code=code, wait=wait):
                self.ledger()
                self.calls.clear()
                self.on_pc.clear()
                self.answers = {"wait": [wait], "fetch": [(code, "fetch: 1 file held\n")]}
                self.assertEqual(self.loop(), code)
                self.assertEqual((len(self.of("start")), self.outcomes()), (1, ["failed"]))
                self.assertIn("1 file held", self.get("-run.json")["text"])

    # ---- exit 3

    def no_answer(self, hours, gone=None):
        since = self.now
        def silent():
            return (3, "the PC did not answer within 60 s") if self.now < since + hours * 3600 else gone and gone()
        return silent

    def test_no_answer_is_asked_again(self):
        for verb in ("inputs", "start", "look", "wait", "fetch"):
            with self.subTest(verb):
                self.ledger()
                self.calls.clear()
                self.on_pc.clear()
                self.states.clear()
                self.answers = {verb: self.no_answer(2)}
                began = self.now
                self.assertEqual(self.daily("once"), 0)
                first = next(t for t, doc in self.states if doc["state"] == "no-answer")
                self.assertAlmostEqual(first - began, 1800, delta=360)  # the state is seen when the sleep behind it is over
                doc = next(doc for _, doc in self.states if doc["state"] == "no-answer")
                self.assertAlmostEqual(doc["since"] / 1000, began, delta=61)
                self.assertIn(daily.utc(began), doc["text"])
                self.assertLess(len(self.of(verb)), 30 + 18 + 5)  # each minute for half an hour, then every 5
                self.assertEqual(self.outcomes(), ["done"])
                self.assertEqual(self.get("-run.json")["state"], "idle")

    def test_no_answer_for_12_hours_ends_once(self):
        for verb in ("inputs", "start", "look", "wait", "fetch"):
            with self.subTest(verb):
                self.ledger()
                self.on_pc.clear()
                self.answers = {verb: (3, "the PC did not answer within 60 s")}
                began = self.now
                self.assertEqual(self.daily("once"), 3)
                self.assertAlmostEqual(self.now - began, 12 * 3600, delta=400)
                self.assertEqual(self.get("-run.json")["state"], "stopped")

    def test_after_a_start_without_an_answer_comes_a_look(self):
        def began():
            self.usual("start", self.runs[0]["name"])
            return 3, "the PC did not answer within 60 s"
        self.answers["start"] = [began]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("start", "look", "wait", "fetch"), ["start", "look", "look", "wait", "fetch"])
        self.ledger()
        self.calls.clear()
        self.on_pc.clear()
        self.answers["start"] = [(3, "no answer")]  # and this one had not begun
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("start", "look")[:3], ["start", "look", "start"])

    def cut_start(self, why="start: no runner showed up within 60 s; the attempt is stopped"):
        def cut():
            n = 1 + self.verbs().count("resume")
            self.on_pc[self.runs[0]["name"]] = f"attempt {n} stopped"
            return 3, why
        return cut

    def test_a_start_that_pc_py_stopped_itself_is_tried_again(self):
        self.answers = {"start": [self.cut_start()], "resume": [self.cut_start("resume: no runner showed up")]}
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual((self.verbs("start", "resume", "fetch"), self.outcomes()), (["start", "resume", "resume", "fetch"], ["done"]))
        self.assertTrue(any("no answer to its start: start: no runner showed up within 60 s" in line for line in self.said), self.said)
        self.assertNotIn("note", self.get("-ledger.json")["runs"][0])

    def test_a_start_that_never_comes_up_ends_the_runner(self):
        self.answers = {"start": [self.cut_start()], "resume": self.cut_start("resume: no runner showed up")}
        self.assertEqual(self.loop(), 12)
        self.assertEqual((self.verbs("start", "resume"), self.outcomes()), (["start"] + ["resume"] * 3, ["failed"]))
        self.assertIn("no runner showed up", self.get("-run.json")["text"])

    def test_a_stop_by_a_person_after_a_start_that_came_late(self):
        def late():
            self.usual("start", self.runs[0]["name"])
            return 3, "no answer"
        def stopped():
            self.on_pc[self.runs[0]["name"]] = "attempt 1 stopped"
            return 12, "stopped"
        self.answers = {"start": [late], "wait": [stopped]}
        self.assertEqual(self.loop(), 12)
        self.assertEqual((self.of("resume"), self.outcomes()), ([], ["stopped"]))

    def test_an_outage_of_hours(self):
        """The PC goes away while a run is live, for longer than 12 h, and the run is dead when it is back. Nobody is there."""
        name = self.runs[0]["name"]
        self.now = NOW
        back = NOW + 14 * 3600 + 600
        def away():
            if self.now < back:
                self.on_pc[name] = "attempt 1 died after at most 0:10"
                return 3, "the PC did not answer within 60 s"
        self.answers = {v: away for v in ("wait", "look", "fetch", "resume")}
        next_day = self.run_of("d1005-lt-t1-f7-a1", "2024-10-05/legend-trial/t1", "legend-trial")
        def sheet():
            if self.now >= back:
                self.runs, self.targets = [next_day], {next_day["target"]: ["stale", 7]}
        self.answers["sheet"] = sheet
        self.assertIsNone(self.loop(15))
        self.assertEqual([(r["name"], r["outcome"]) for r in self.get("-ledger.json")["runs"]], [(name, "failed"), (next_day["name"], "done")])
        self.assertEqual((self.of("resume"), self.of("fetch")[0][-1]), ([], "--partial"))  # its day is over: planned anew instead
        told = [line for line in self.said if line.startswith("OUTAGE")]
        self.assertEqual(len(told), 1, told)
        self.assertRegex(told[0], r"from 2024-10-04 10:0\d to 2024-10-05 00:1\d UTC \(14 h \d\d min\)")
        self.assertIn(told[0], (self.today / "one-daily.log").read_text(encoding="utf-8"))
        self.assertLess(len(self.of("wait")), 30 + 14 * 12 + 8)

    def test_an_outage_before_a_start_makes_a_new_plan(self):
        self.answers["inputs"] = self.no_answer(2)
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs()[self.verbs().index("start") - 4:][:5], ["inputs", "sheet", "plan", "inputs", "start"])

    # ---- exit 5 and 6

    def test_a_busy_pc_is_waited_for(self):
        for verb in ("inputs", "start"):
            with self.subTest(verb):
                self.ledger()
                self.calls.clear()
                self.on_pc.clear()
                since = self.now
                self.answers = {verb: lambda: (5, R5) if self.now < since + 7200 else None}
                self.assertEqual(self.daily("once"), 0)
                self.assertTrue(any(doc["state"] == "waiting" and "other-1" in doc["text"] for _, doc in self.states))
                self.assertEqual({c[1] for c in self.of("start") + self.of("resume") + self.of("fetch")}, {self.runs[0]["name"]})
                self.assertLessEqual(set(self.verbs()), ALLOWED | {"sheet", "plan"})

    def test_a_pc_that_is_busy_for_12_hours(self):
        self.answers["start"] = (5, R5)
        self.now = TODAY + 60
        self.assertEqual(self.daily("once"), 5)
        self.assertEqual((self.of("resume"), self.of("fetch")), ([], []))

    def test_a_run_that_nobody_fetched_is_named_and_waited_for(self):
        full = "inputs: a run is queued, live or not fetched yet: its inputs stay as they are"
        rows = ("12 older runs not shown\nother-0: search; decided 2024-10-01: words; fetched; gap 0:10\n"
                "other-1: search, suspect; decided 2024-10-01: words; ended, exit 0; gap 0:10\n")
        self.answers = {"inputs": lambda: (5, full) if self.now < NOW + 7200 else None, "runs": (0, rows)}
        self.assertEqual(self.daily("once"), 0)  # it goes on by itself when somebody has fetched it
        waits = [doc for _, doc in self.states if doc["state"] == "waiting"]
        self.assertIn("other-1 is over (ended, exit 0) and nobody has fetched it", waits[0]["text"])
        self.assertEqual(waits[0]["fix"], "scripts/pc.py fetch other-1")
        self.assertEqual({c[1] for c in self.of("fetch")}, {self.runs[0]["name"]})
        self.ledger()
        self.on_pc.clear()
        self.states.clear()
        self.answers = {"inputs": [(5, full)], "runs": [(0, rows + "other-2: search; running\n")]}
        self.assertEqual(self.daily("once"), 0)
        self.assertFalse(any("nobody has fetched" in doc["text"] for _, doc in self.states))

    def test_once_with_a_run_whose_day_is_over(self):
        self.ledger({"name": "d1003-x-1", "target": "2024-10-03/legend-trial/t1", "outcome": "running"})
        self.on_pc["d1003-x-1"] = "attempt 1 died after at most 0:10"
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.get("-ledger.json")["runs"][0]["note"], daily.DAY_OVER)
        self.assertIn("one pass is done", self.get("-run.json")["text"])
        self.ledger({"name": "d1003-x-1", "target": "2024-10-03/legend-trial/t1", "outcome": "running"})  # and it played a newer login
        self.log_of("d1003-x-1", LOGIN + 600_000)
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.get("-ledger.json")["runs"][0]["note"], daily.DAY_OVER)
        self.assertTrue(any("it played a newer login" in line for line in self.said))

    def test_two_waits_are_not_one(self):
        """Busy, held for 13 h, and busy again: no 12 h of waiting."""
        self.answers["start"] = lambda: (5, R5) if self.now < NOW + 600 or NOW + 50000 < self.now < NOW + 50600 else None
        sleep = self.sleep
        def sleeps(seconds):
            sleep(seconds)
            if NOW + 300 < self.now < NOW + 400:
                self.daily("hold", "--why", "x")
            if self.now > NOW + 50100:
                self.daily("release")
        self.sleep = sleeps
        self.assertIsNone(self.loop(16))
        self.assertEqual(self.outcomes(), ["done", "done"])

    def test_a_push_that_takes_until_after_midnight(self):
        self.now = TODAY + DAY - 60
        def slow():
            self.now += 600
            return 0, "sent"
        self.answers["inputs"] = [slow]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs()[:6], ["sheet", "plan", "inputs", "sheet", "plan", "inputs"])

    def test_a_start_of_an_older_plan_gets_the_login_of_this_one(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "starting", "login_ms": LOGIN - 1000, "before": ["stale", 1]})
        self.assertEqual(self.daily("once"), 0)
        [entry] = self.get("-ledger.json")["runs"]
        self.assertEqual((entry["login_ms"], entry["before"]), (LOGIN, ["unfinished", 7]))

    # ---- the last line, and a process of its own

    def test_every_end_leaves_one_line(self):
        for answers, code, words in (({"start": [(6, R13)]}, 6, "To do: run `scripts/pc.py parity`, then start it again with"),
                                     ({"start": [(2, "pc.py: error: what")]}, 2, "To do: correct what it names, then start"),
                                     ({"wait": [lambda: os.kill(os.getpid(), signal.SIGHUP)]}, 129, "(SIGHUP); a run on the PC goes on. To do: start")):
            with self.subTest(code):
                self.ledger()
                self.on_pc.clear()
                self.answers = answers
                self.assertEqual(self.loop(), code)
                last = (self.today / "one-daily.log").read_text(encoding="utf-8").splitlines()[-1]
                self.assertTrue(last.startswith(f"ENDED (exit {code}) 2024-10-04 "), last)
                self.assertIn(words, last)
                self.assertIn(words, self.get("-run.json")["text"])
                self.daily("status")
                self.assertIn(words, self.said[-1])

    def test_an_error_nobody_thought_of(self):
        self.answers["sheet"] = [lambda: 1 / 0]
        with self.assertRaises(ZeroDivisionError):
            self.loop()
        self.assertEqual(self.get("-run.json")["state"], "stopped")
        self.assertIn("ENDED (exit 1)", (self.today / "one-daily.log").read_text(encoding="utf-8"))

    def test_a_terminal_that_is_gone(self):
        def gone(line):
            raise BrokenPipeError
        self.assertEqual(daily.main(["--acct", "one", "once"], call=self.call, clock=lambda: self.now, sleep=self.sleep, say=gone), 0)
        self.assertEqual(self.outcomes(), ["done"])

    def test_detach(self):
        """A real process, which only waits because of the hold: it leads its own session and ends on a signal with its line."""
        self.daily("hold", "--why", "a test")
        self.assertEqual(self.daily("run", "--detach"), 0)
        pid = int(re.search(r"pid (\d+)", self.said[-1])[1])
        try:
            self.assertEqual((os.getsid(pid), self.get("-run.json")["pid"], self.get("-run.json")["state"]), (pid, pid, "held"))
            self.assertEqual(self.daily("status"), 0)
            self.assertEqual(self.daily("run", "--detach"), 5)
        finally:
            os.kill(pid, signal.SIGTERM)
            os.waitpid(pid, 0)
        self.assertEqual(self.get("-run.json")["state"], "stopped")
        self.assertIn("ENDED (exit 143)", (self.today / "one-daily.log").read_text(encoding="utf-8"))
        self.put("-daily.json", {})
        self.assertEqual(self.daily("run", "--detach"), 2)

    def test_a_pc_that_is_busy_for_a_day_does_not_end_the_loop(self):
        n = iter(range(99999))
        self.answers["start"] = lambda: (5, f"start: the PC is busy with something else, load {next(n)}.0 (R7)") \
            if self.now < NOW + 13 * 3600 else None
        self.assertIsNone(self.loop(14))
        self.assertEqual(self.outcomes(), ["done", "done"])
        self.assertEqual(len([line for line in self.said if " waiting d1004" in line]), 1, self.said)
        self.assertLess(len(self.of("start")), 30 + 13 * 4 + 5)

    def test_a_new_day_while_the_pc_is_busy_makes_a_new_plan(self):
        self.now = TODAY + DAY - 600
        old, self.runs = self.runs, self.runs[:1]
        def planned():  # the sheet of the new day has other targets
            if self.now < TODAY + DAY:
                return
            self.runs = [self.run_of("d1005-lt-t1-f7-a1", "2024-10-05/legend-trial/t1", "legend-trial")]
            self.targets = {"2024-10-05/legend-trial/t1": ["stale", 7]}
        self.answers["sheet"] = planned
        self.answers["start"] = lambda: (5, R5) if self.now < TODAY + DAY + 120 else None
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual([r["name"] for r in self.get("-ledger.json")["runs"]], ["d1005-lt-t1-f7-a1"])
        self.assertNotIn(old[0]["name"], self.on_pc)

    def test_inputs_out_of_step_are_sent_once_more(self):
        self.answers["start"] = [(6, R10)]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("inputs", "start"), ["inputs", "start"] * 2)
        self.ledger()
        self.calls.clear()
        self.answers["start"] = [(6, R10), (6, R10)]
        self.assertEqual(self.loop(), 6)
        self.assertEqual(self.verbs("inputs", "start"), ["inputs", "start"] * 2)
        self.assertEqual(self.get("-run.json")["fix"], "scripts/pc.py inputs --push")

    def test_a_history_store_that_changed_after_the_push(self):
        self.answers["start"] = [(6, R16)]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("inputs", "start"), ["inputs", "start"] * 2)
        for refusals in ([R16, R16], [R10, R16], [R16, R10]):  # one more push at most, whatever it was for
            with self.subTest(refusals):
                self.ledger()
                self.calls.clear()
                self.answers["start"] = [(6, text) for text in refusals]
                self.assertEqual(self.loop(), 6)
                self.assertEqual(self.verbs("inputs", "start"), ["inputs", "start"] * 2)
                self.assertEqual(self.get("-run.json")["fix"], "scripts/pc.py inputs --push")
        for text in (R13, "start: the history store cannot be read for the file of the record formations (R16)"):  # no push helps
            with self.subTest(text):
                self.ledger()
                self.calls.clear()
                self.answers["start"] = [(6, text)]
                self.assertEqual(self.loop(), 6)
                self.assertEqual(self.verbs("inputs", "start"), ["inputs", "start"])

    def test_the_words_of_r16_are_those_of_pc_py(self):
        said = "".join(re.findall(r'"([^"\n]*)"', Path(pc.__file__).read_text(encoding="utf-8")))
        self.assertIn(R16.removeprefix("start: "), said)

    def test_a_refused_start_ends_the_runner(self):
        for code, text, fix in ((6, R13, "scripts/pc.py parity"), (4, "start: the name is used (R4)", None),
                                (2, "pc.py: error: what", None), (1, "Traceback\nValueError: x", None)):
            with self.subTest(code):
                self.ledger()
                self.calls.clear()
                self.answers["start"] = [(code, text)]
                self.assertEqual(self.loop(), code)
                doc = self.get("-run.json")
                self.assertEqual((doc["state"], doc["fix"], len(self.of("start"))), ("stopped", fix, 1))
                self.assertIn(text.splitlines()[-1], doc["text"])

    def test_a_refused_push_ends_the_runner(self):
        self.answers["inputs"] = [(4, "inputs: 300.0 MB to send is over the limit of 200 MB; nothing was sent")]
        self.assertEqual(self.loop(), 4)
        self.assertEqual(self.of("start"), [])

    # ---- a restart

    def test_a_restart_with_a_run_that_is_running(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "running"})
        self.on_pc[name] = "attempt 1 running for 0:40"
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual([c[:2] for c in self.pc_calls()], [("look", name), ("wait", name), ("fetch", name)])

    def test_a_restart_with_a_run_that_is_over(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "running"})
        self.on_pc[name] = "attempt 1 ended, exit 0 after 0:40"
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("start", "look", "wait", "fetch"), ["look", "fetch"])

    def test_a_restart_with_a_start_that_the_pc_does_not_know(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "starting"})
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual([c[1] for c in self.of("start")], [name])
        self.assertEqual(self.outcomes(), ["done"])

    def test_a_start_that_the_plan_no_longer_has(self):
        self.ledger({"name": "d1003-lt-t1-f7-a1", "target": "2024-10-03/legend-trial/t1", "outcome": "starting"})
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual([r["name"] for r in self.get("-ledger.json")["runs"]], [self.runs[0]["name"]])

    def test_a_start_that_was_cut_is_given_again_without_a_push(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "starting"})
        self.on_pc[name] = "attempt 1 queued"
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("inputs", "start", "look", "wait"), ["look", "look", "start", "look", "wait"])
        self.ledger({"name": "d1003-x-1", "outcome": "starting"})
        self.on_pc["d1003-x-1"] = "attempt 1 queued"
        self.assertEqual(self.daily("once"), 5)
        self.assertEqual(self.get("-run.json")["fix"], "scripts/pc.py stop d1003-x-1")

    # ---- the hold, the lock, the state

    def test_a_hold_begins_nothing(self):
        self.assertEqual(self.daily("hold", "--why", "the PC is wanted"), 0)
        self.assertEqual(self.daily("hold", "--why", "another reason"), 0)
        self.assertEqual(self.get("-daily.hold")["why"], "the PC is wanted")
        self.settings(login="03:00")
        self.login["login_ms"] = self.login["newest_ms"] = 1000
        self.assertIsNone(self.loop(0.2))
        self.assertEqual((self.calls, self.get("-run.json")["state"], self.get("-run.json")["text"]),
                         ([], "held", "the PC is wanted"))
        name = self.runs[0]["name"]  # a run that is live is fetched all the same
        self.ledger({"name": name, "outcome": "running", "login_ms": 1000})
        self.on_pc[name] = "attempt 1 running for 0:40"
        self.assertIsNone(self.loop(0.2))
        self.assertEqual((self.verbs("inputs", "start", "look", "wait", "fetch"), self.outcomes()),
                         (["look", "wait", "fetch"], ["done"]))
        self.settings()
        self.login["login_ms"] = self.login["newest_ms"] = LOGIN
        self.assertEqual((self.daily("release"), self.daily("release")), (0, 0))
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(len(self.of("start")), 1)

    def test_a_hold_resumes_nothing(self):
        """Who holds the runner may have restarted the PC: the run that died stays as it is until the release."""
        name = self.runs[0]["name"]
        for note in (None, daily.NO_START + "x"):
            self.ledger({"name": name, "outcome": "running", "started": NOW * 1000, **({"note": note} if note else {})})
            self.on_pc[name] = f"attempt 1 {'stopped' if note else 'died after at most 0:10'}"
            self.calls.clear()
            self.daily("hold", "--why", "the PC is wanted")
            self.assertIsNone(self.loop(0.5))
            self.assertEqual((set(self.verbs()), self.outcomes(), self.get("-run.json")["state"]), ({"look"}, ["running"], "held"))
            self.assertIn("the PC is wanted", self.get("-run.json")["text"])
            self.assertEqual(self.daily("once"), 0)
            self.daily("release")
            self.assertEqual(self.daily("once"), 0)
            self.assertEqual((len(self.of("resume")), self.outcomes()), (1, ["done"]))

    def test_a_hold_during_a_pause_of_a_resume(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "running", "started": NOW * 1000})
        self.on_pc[name] = "attempt 1 died after at most 0:10"
        def busy():
            self.daily("hold", "--why", "x")
            return 5, "resume: other-1 is live or queued"
        self.answers["resume"] = [busy]
        self.assertIsNone(self.loop(0.5))
        self.assertEqual(len(self.of("resume")), 1)

    def test_a_hold_while_the_pc_is_busy(self):
        def busy():
            self.daily("hold", "--why", "now")
            return 5, R5
        self.answers["start"] = [busy]
        self.assertIsNone(self.loop(0.2))
        self.assertEqual((len(self.of("start")), self.outcomes(), self.get("-run.json")["state"]), (1, [], "held"))

    def test_one_runner_at_a_time(self):
        self.put("-run.json", {"version": 1, "pid": 4321, "state": "idle", "since": 1, "run": None, "text": "x", "fix": None})
        with open(self.today / "one-daily.lock", "a", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            for verb in ("run", "once"):
                self.assertEqual(self.daily(verb), 5)
                self.assertIn("4321", self.said[-1])
            self.assertEqual(self.calls, [])
            self.assertEqual([self.daily("hold", "--why", "x"), self.daily("release"), self.daily("check")], [0, 0, 0])
            self.assertIn(self.daily("status"), (0, 1))
        self.assertEqual(self.get("-run.json")["pid"], 4321)  # a check by hand leaves the runner's state
        self.assertTrue(self.get("-run.json")["check"]["ok"])

    def test_status(self):
        self.assertEqual(self.daily("status"), 1)
        def state(state, pid):
            self.put("-run.json", {"version": 1, "pid": pid, "state": state, "since": NOW * 1000, "run": "r-1", "text": "words",
                                   "fix": "a command"})
        with open(self.today / "one-daily.lock", "a", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            for word, code in (("running", 0), ("idle", 0), ("held", 0), ("waiting", 0), ("no-answer", 1), ("stopped", 1)):
                state(word, os.getpid())
                self.assertEqual(self.daily("status"), code, word)
                self.assertEqual(f"one: {word} since 2024-10-04 10:00 UTC, r-1: words; try: a command", self.said[-1])

    def test_a_runner_that_is_gone_is_not_called_running(self):
        """Its process is dead, or the number is another process's by now and nobody holds the lock."""
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        for word in ("running", "held", "waiting", "no-answer", "idle"):
            for pid in (gone.pid, os.getpid()):
                self.put("-run.json", {"version": 1, "pid": pid, "state": word, "since": 1, "run": "r-1", "text": "words", "fix": None})
                self.assertEqual(self.daily("status"), 1)
                doc = self.get("-run.json")
                self.assertEqual(doc["state"], "stopped")
                self.assertIn(f"left no word. It was {word}: words. To do: start it again with `scripts/daily.py --acct one run", doc["text"])
                self.assertIn("left no word", self.said[-1])
        self.put("-run.json", {"version": 1, "pid": None, "state": "idle", "since": 1, "run": None, "text": "words", "fix": None})
        self.assertEqual((self.daily("status"), self.get("-run.json")["state"]), (1, "idle"))

    def test_status_of_a_runner_that_has_just_begun(self):
        """It holds the lock, and the state is still the one of a runner that was killed. Then its own first state is there at once."""
        self.put("-run.json", {"version": 1, "pid": 99999999, "state": "running", "since": 1, "run": None, "text": "words", "fix": None})
        with open(self.today / "one-daily.lock", "a", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.daily("status"), 0)
            self.assertEqual(self.get("-run.json")["state"], "running")
        seen = []
        self.answers["sheet"] = [lambda: seen.append((self.get("-run.json"), self.daily("status")))]
        self.daily("once")
        doc, code = seen[0]
        self.assertEqual((doc["pid"], doc["state"], code), (os.getpid(), "waiting", 0))

    def test_once_ends_idle(self):
        """The process is over, so its last state is none that a runner at work has."""
        self.daily("hold", "--why", "the PC is wanted")
        self.assertEqual(self.daily("once"), 0)
        doc = self.get("-run.json")
        self.assertIsNone(doc["pid"])
        self.assertEqual((doc["state"], doc["text"]), ("idle", "one pass is done: held: the PC is wanted"))

    def test_a_signal_ends_the_runner_and_not_the_run(self):
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            self.ledger()
            self.on_pc.clear()
            before = signal.getsignal(number)
            self.answers["wait"] = [lambda number=number: os.kill(os.getpid(), number)]
            self.assertEqual(self.loop(), 128 + number)
            self.assertEqual(signal.getsignal(number), before)
            doc = self.get("-run.json")
            self.assertEqual((doc["state"], self.outcomes()), ("stopped", ["running"]))
            self.assertIn("ended by a signal", doc["text"])
            self.calls.clear()
            self.assertEqual(self.daily("once"), 0)  # the lock is free, and the run is picked up
            self.assertEqual((self.of("start"), self.outcomes()), ([], ["done"]))

    # ---- the login

    def login_day(self, **settings):
        """A day whose newest login is of the day before."""
        self.settings(**{"login": "03:00", **settings})
        self.login["login_ms"] = self.login["newest_ms"] = LOGIN - DAY * 1000
        self.runs = []

    def test_the_daily_login_is_tried_once(self):
        for answer, ok in (((0, "fine"), True), ((1, "cannot run, missing: x"), False),
                           ((14, "refused: the game client of one is running on its emulator: close it first"), False)):
            with self.subTest(answer):
                self.login_day()
                for file in self.today.glob("one-login-*"):
                    file.unlink()
                self.calls.clear()
                marked = []
                self.answers["login"] = [lambda answer=answer: marked.append(self.get("-login-2024-10-04.json")) or answer]
                self.assertIsNone(self.loop(1))
                self.assertEqual((len(self.of("login")), len(marked)), (1, 1))
                doc = self.get("-run.json")
                self.assertEqual((doc["login"]["ok"], doc["state"]), (ok, "idle"))
                if not ok:
                    self.assertIn(answer[1], doc["login"]["text"])
                self.assertEqual(self.verbs()[:5], ["sheet", "plan", "login", "sheet", "plan"])
                self.daily("once")
                self.assertEqual(len(self.of("login")), 1)
                self.now = NOW

    def test_a_login_whose_client_was_not_checked(self):
        self.login_day()
        self.answers["login"] = [(0, "client not checked\nfine")]
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(sum("login: client not checked: nobody knows" in line for line in self.said), 1)
        self.daily("status")
        self.assertEqual(self.said[-1], "last login: client not checked")

    def test_the_login_command(self):
        self.login_day()
        got = []
        real = self.call
        self.call = lambda argv, timeout=None: got.append(argv) or real(argv, timeout)
        self.daily("once")
        self.assertIn([sys.executable, "-m", "tools.modes", "fetch", "run", "--panel", "dream-realm", "--panel",
                       "legend-trial", "--panel", "dura", "--live", "--acct", "one"], got)

    def test_a_login_of_another_account_is_a_stop(self):
        self.login_day()
        self.answers["login"] = [(13, "the reply is of another account")]
        self.assertEqual(self.loop(), 13)

    def test_when_no_login_is_tried(self):
        self.login_day(login=None)
        self.assertIsNone(self.loop(0.2))
        self.login_day()
        (self.today / "one.nologin").touch()
        self.assertIsNone(self.loop(0.2))
        (self.today / "one.nologin").unlink()
        self.login["login_ms"] = self.login["newest_ms"] = TODAY * 1000 + 1
        self.assertIsNone(self.loop(0.2))
        self.login_day(login="23:00")
        self.assertIsNone(self.loop(0.2))
        self.assertEqual(self.of("login"), [])

    def test_no_login_while_a_run_is_live(self):
        name = self.runs[0]["name"]
        self.login_day()
        self.ledger({"name": name, "outcome": "running", "login_ms": LOGIN - DAY * 1000})
        self.on_pc[name] = "attempt 1 running for 0:40"
        self.usual("fetch", name)
        (self.work / "pc-runs" / name / "log.txt").write_text("nothing about it", encoding="utf-8")
        self.answers["wait"] = [lambda: self.assertEqual(self.of("login"), []) or (10, "running")] * 3
        self.assertIsNone(self.loop(0.2))
        self.assertLess(self.verbs().index("fetch"), self.verbs().index("login"))

    def test_a_newest_login_that_stays_here_does_not_stop_the_day(self):
        self.login["newest_ms"] = LOGIN + 60_000
        for settings, nologin in ((None, False), ("03:00", True)):
            self.settings(login=settings)
            if nologin:
                (self.today / "one.nologin").touch()
            self.ledger()
            self.on_pc.clear()
            self.said.clear()
            self.assertIsNone(self.loop(1))
            self.assertEqual((self.outcomes(), self.of("login")), (["done", "done"], []))
            named = [line for line in self.said if "2024-10-04 01:01 UTC, is in a folder that never goes to the PC" in line]
            self.assertEqual(len([line for line in named if " idle: " not in line and not line.startswith("login: ")]), 1, self.said)
            self.assertIn("the day is played with the one of 2024-10-04 01:00 UTC", self.get("-run.json")["text"])
            self.assertEqual(self.daily("check"), 0)

    def test_no_login_that_goes_to_the_pc(self):
        self.login["login_ms"], self.runs = None, []
        self.assertEqual((self.loop(), self.daily("check")), (4, 1))
        self.assertIn("To do: make a login into a folder that goes to the PC", self.get("-run.json")["text"])
        self.settings(login="23:00")
        self.assertIsNone(self.loop(0.3))
        self.assertEqual((self.get("-run.json")["state"], self.of("login"), self.of("start")), ("waiting", [], []))

    def session(self, name="one"):
        """A live session of `name`, as `tools.accounts.live_guard` marks it; close it to end it."""
        (self.work / "locks").mkdir(exist_ok=True)
        lock = open(self.work / "locks" / f"live-{name}.lock", "a", encoding="utf-8")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX)
        return lock

    def login_file(self):
        file = self.work / "modes" / "state" / "fetch-x" / "a_dn.bin"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
        os.utime(file, (self.now, self.now))

    def test_the_lock_is_the_one_of_live_guard(self):
        source = (Path(__file__).resolve().parent.parent / "tools" / "accounts.py").read_text(encoding="utf-8")
        self.assertIn('"locks"', source)
        self.assertIn('f"live-{name}.lock"', source)

    def test_a_login_by_hand_is_noticed_and_sent(self):
        """While nothing runs: at the next pass, with a push before the start and a plan from it."""
        runs, self.runs = self.runs, []
        def by_hand():
            if self.now >= NOW + 1800 and not self.runs:
                self.login["login_ms"] = self.login["newest_ms"] = int(self.now * 1000)
                self.runs = runs[:1]
        self.answers["sheet"] = by_hand
        self.assertIsNone(self.loop(1))
        entry = self.get("-ledger.json")["runs"][0]
        self.assertEqual((entry["outcome"], entry["login_ms"]), ("done", self.login["login_ms"]))
        self.assertEqual(self.of("login"), [])

    def test_a_login_while_the_pc_is_busy_or_the_inputs_are_sent(self):
        for verb, answer in (("start", (5, R5)), ("inputs", (0, "sent"))):
            with self.subTest(verb):
                self.ledger()
                self.calls.clear()
                self.on_pc.clear()
                (self.work / "pc-runs" / self.runs[0]["name"] / "log.txt").unlink(missing_ok=True)
                before, held = self.login["login_ms"], []
                def new(answer=answer, held=held):
                    held.append((self.session(), self.now + 100))
                    return answer
                def sleeps(seconds, held=held):
                    type(self).sleep(self, seconds)
                    if held and self.now >= held[0][1]:
                        self.over(held)
                self.answers, self.sleep = {verb: [new]}, sleeps
                self.assertEqual(self.daily("once"), 0)
                [entry] = self.get("-ledger.json")["runs"]
                self.assertEqual((entry["login_ms"], entry["login_ms"] > before, entry["outcome"]), (self.login["login_ms"], True, "done"))
                self.assertTrue(any("for the live session of one" in line for line in self.said), self.said)

    def over(self, held):
        """The session ends, with a new login."""
        held.pop()[0].close()
        self.login["login_ms"] = self.login["newest_ms"] = int(self.now * 1000)

    def test_a_long_session_does_not_keep_the_pc_idle(self):
        self.session()
        self.assertEqual(self.daily("once"), 0)
        self.assertLessEqual(self.get("-ledger.json")["runs"][0]["started"] / 1000 - NOW, 660)  # two waits at most
        self.assertTrue(any("it goes on, and so does the day" in line for line in self.said), self.said)

    def test_a_session_of_another_account_is_not_waited_for(self):
        self.session("two")
        def writes():
            self.login_file()
        self.answers["sheet"] = writes  # its files change during every sheet
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.get("-ledger.json")["runs"][0]["started"] / 1000, NOW)

    def test_files_that_change_between_the_push_and_the_start(self):
        """The rule R10 stands, so a start is tried each minute until one gets through; a runner that ends helps nobody."""
        def written():
            self.now += 5
            if self.now < NOW + 7200:
                self.login_file()
                return 6, R10
        self.answers["start"] = written
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.outcomes(), ["done"])
        self.assertLess(self.get("-ledger.json")["runs"][0]["started"] / 1000, NOW + 7200 + 120)
        self.assertTrue(any("waiting d1004-lt-t1-f7-a1: the inputs change: login files change between the push" in line for line in self.said))

    def logs_in(self):
        """A login that ends well: the newest one travels."""
        self.login["login_ms"] = self.login["newest_ms"] = int(self.now * 1000)
        return 0, "fine"

    def log_of(self, name, ms):
        folder = self.work / "pc-runs" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "log.txt").write_text(f"login of fetch-x, {daily.utc(ms / 1000)} UTC", encoding="utf-8")

    def test_an_evening_snapshot_does_not_block_the_morning(self):
        self.settings(login="03:00")
        self.now = TODAY + 20 * 3600
        self.login["newest_ms"] = (TODAY + 19 * 3600) * 1000
        self.answers["login"] = [self.logs_in]
        began = []
        self.answers["start"] = [lambda: began.append((self.now, self.verbs("login"))) or
                                 self.log_of(self.runs[0]["name"], self.login["login_ms"])]
        runs, self.runs = self.runs, []
        self.assertEqual((self.daily("once"), self.daily("check")), (0, 0))
        def day_two():
            if self.now >= TODAY + DAY + AT - 120:
                self.runs = runs
        self.answers["sheet"] = day_two
        self.assertIsNone(self.loop(7.2))
        self.assertEqual(began, [(TODAY + DAY + AT, ["login"])])  # at its minute, not a quarter of an hour later
        self.assertEqual(self.get("-ledger.json")["runs"][0]["login_ms"], (TODAY + DAY + AT) * 1000)

    def test_the_login_does_not_wait_for_a_pc_that_is_silent(self):
        for runs in ([], self.runs[:1]):  # with and without a run that is wanted
            self.settings(login="03:00")
            self.ledger()
            self.calls.clear()
            for file in self.today.glob("one-login-*"):
                file.unlink()
            self.now, self.runs = TODAY + DAY + AT - 1320, runs
            self.login["login_ms"] = self.login["newest_ms"] = LOGIN
            at = []
            self.answers = {v: self.no_answer(6) for v in ("inputs", "start", "look")}
            self.answers["login"] = [lambda: at.append(self.now) or self.logs_in()]
            self.assertIsNone(self.loop(1))
            self.assertEqual(len(at), 1)
            self.assertLessEqual(at[0], TODAY + DAY + AT + 60)
            self.assertEqual(self.get("-run.json")["state"], "no-answer")

    def test_after_a_failed_login_the_day_goes_on_with_the_older_one(self):
        self.login_day()
        self.runs = [self.run_of("d1004-lt-t1-f7-a1", "2024-10-04/legend-trial/t1", "legend-trial")]
        self.login["newest_ms"] = LOGIN + 60_000
        self.log_of(self.runs[0]["name"], self.login["login_ms"])
        self.answers["login"] = [(14, "refused: the game client of one is running")]
        self.assertIsNone(self.loop(0.5))
        self.assertEqual((len(self.of("login")), self.outcomes()), (1, ["done"]))
        self.assertTrue(any("login failed" in line for line in self.said), self.said)
        self.assertTrue(any("played with the one of 2024-10-03 01:00 UTC" in line for line in self.said), self.said)

    def test_no_run_begins_right_before_the_login(self):
        self.settings(login="03:00")
        self.now = TODAY + DAY + AT - 720
        self.answers["login"] = [self.logs_in]
        self.assertIsNone(self.loop(0.3))
        self.assertEqual(self.verbs("login", "start")[0], "login")
        self.now, self.answers["login"] = TODAY + 2 * DAY + AT - 1320, []
        self.ledger()
        self.calls.clear()
        self.log_of(self.runs[0]["name"], self.login["login_ms"])
        self.assertEqual(self.daily("once"), 0)  # 22 minutes before it one may
        self.assertEqual(len(self.of("start")), 1)

    def test_the_login_goes_first_when_the_pc_is_back(self):
        """The window before the login is asked for at each try of a start, not only when the plan was made."""
        for back in (TODAY + DAY + AT - 480, TODAY + DAY + AT - 60, TODAY + DAY + AT + 240):
            for verb, answer in (("inputs", (3, "no answer")), ("inputs", (5, R5)), ("start", (5, R5))):
                with self.subTest(back=back - TODAY, verb=verb, answer=answer[0]):
                    self.settings(login="03:00")
                    self.ledger()
                    self.on_pc.clear()
                    self.calls.clear()
                    for file in self.today.glob("one-login-*"):
                        file.unlink()
                    for log in self.work.glob("pc-runs/*/log.txt"):
                        log.unlink()
                    self.now = TODAY + DAY + AT - 1200
                    self.login["login_ms"] = self.login["newest_ms"] = LOGIN
                    at = []
                    self.answers = {verb: lambda: answer if self.now < back else None,
                                    "login": [lambda: at.append((self.now, [n for n in self.on_pc])) or self.logs_in()]}
                    self.assertIsNone(self.loop(1))
                    self.assertEqual([on_pc for _now, on_pc in at], [[]])
                    self.assertLessEqual(at[0][0], TODAY + DAY + AT + 60)
                    self.assertEqual(self.outcomes(), ["done", "done"])

    def test_the_window_begins_during_a_push(self):
        self.settings(login="03:00")
        self.now = TODAY + DAY + AT - 1000
        self.ledger()
        def slow():
            self.now += 200
        self.answers["inputs"] = [slow]
        self.assertEqual(self.daily("once"), 4)  # what `once` says when the login has not come yet
        self.assertEqual((self.verbs("inputs", "start"), self.outcomes(), self.get("-run.json")["state"]), (["inputs"], [], "idle"))

    def test_no_window_without_a_login_to_come(self):
        """No daily login, one that is forbidden, and one that failed today."""
        for how in ("null", "nologin", "failed"):
            with self.subTest(how):
                self.settings(login=None if how == "null" else "03:00")
                (self.today / "one.nologin").unlink(missing_ok=True)
                if how == "nologin":
                    (self.today / "one.nologin").touch()
                if how == "failed":
                    self.put("-login-2024-10-05.json", {"at": 1, "ok": False, "text": "it failed"})
                self.ledger()
                self.on_pc.clear()
                self.calls.clear()
                self.now = TODAY + DAY + AT - 300
                self.answers["inputs"] = [(3, "no answer")]
                self.assertEqual(self.daily("once"), 0)
                self.assertEqual((self.of("login"), self.outcomes()), ([], ["done"]))

    def test_a_cut_start_in_the_window(self):
        """It is kept: what the PC has of it is started once more after the login."""
        name = self.runs[0]["name"]
        self.settings(login="03:00")
        self.now = TODAY + DAY + AT - 930
        self.ledger({"name": name, "outcome": "starting"})
        self.on_pc[name] = "attempt 1 queued"
        self.assertEqual(self.daily("once"), 4)
        self.assertEqual((self.of("start"), self.of("inputs"), self.outcomes()), ([], [], ["starting"]))
        self.now = TODAY + DAY + AT - 1020
        self.answers["start"] = [(5, R5)] * 3  # its start is tried when the window opens
        self.assertEqual(self.daily("once"), 4)
        self.assertEqual((len(self.of("start")), self.of("inputs"), self.outcomes()), (1, [], ["starting"]))

    def test_one_more_plan_after_a_wait(self):
        """What another run played meanwhile is in it. A PC that lets the inputs come and refuses the start each minute gets no plan each minute."""
        for verb, answer in (("inputs", (5, R5)), ("inputs", (3, "no answer")), ("start", (5, R5))):
            for minutes in (5, 25):
                with self.subTest(verb=verb, answer=answer[0], minutes=minutes):
                    self.ledger()
                    self.on_pc.clear()
                    self.calls.clear()
                    back = self.now + minutes * 60
                    self.answers = {verb: lambda: answer if self.now < back else None}
                    self.assertEqual(self.daily("once"), 0)
                    self.assertEqual((self.verbs("sheet", "fetch")[:3], self.outcomes()), (["sheet", "sheet", "fetch"], ["done"]))
        self.calls.clear()
        self.ledger()
        self.on_pc.clear()
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.verbs("sheet", "inputs", "start")[:3], ["sheet", "inputs", "start"])  # no wait: as ever
        first, second = self.runs
        self.ledger()
        self.on_pc.clear()
        self.calls.clear()
        def played():  # by another run, while this one waited
            self.runs = [second]
            return 5, R5
        self.answers = {"inputs": [played]}
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual([c[1] for c in self.of("start")], [second["name"]])

    def test_a_plan_without_the_login_facts(self):
        self.write_plan()
        whole = self.get("-plan.json")
        for key in ("login_ms", "login_folder", "newest_ms"):
            self.put("-plan.json", {k: v for k, v in whole.items() if k != key})
            for verb in (["run"], ["once"], ["check"], ["once", "--dry"]):
                self.assertEqual(self.daily(*verb), 2, (key, verb))
        self.assertEqual(self.calls, [])

    def test_the_log_names_another_login(self):
        folder = self.work / "pc-runs" / self.runs[0]["name"]
        folder.mkdir(parents=True)
        (folder / "log.txt").write_text("login of fetch-w, 2024-10-03 23:59 UTC\n", encoding="utf-8")
        self.assertEqual(self.loop(), 1)
        self.assertEqual(len(self.of("start")), 1)
        for text in ("2024-10-03 23:59", "2024-10-04 01:00"):
            self.assertIn(text, self.get("-run.json")["text"])
        self.assertIn("another login than the plan's, of 2024-10-03 23:59", self.get("-ledger.json")["runs"][0]["note"])
        self.assertNotIn("checked", self.get("-ledger.json")["runs"][0])

    def test_a_login_that_came_and_went_between_two_looks(self):
        """The runner did not see the session, the push sent it and the run played it: a note and a new plan."""
        name = self.runs[0]["name"]
        def new():
            self.now += 60
            self.login["login_ms"] = self.login["newest_ms"] = int(self.now * 1000)
        self.answers["inputs"] = [new]
        self.assertIsNone(self.loop(0.5))
        first, second = self.get("-ledger.json")["runs"]
        self.assertEqual((first["name"], first["outcome"], first["login_ms"]), (name, "done", LOGIN))
        self.assertIn("newer login than the plan's, of 2024-10-04 10:01 UTC", first["note"])
        self.assertEqual((second["login_ms"], "note" in second), (self.login["login_ms"], False))

    def test_the_log_names_no_login(self):
        folder = self.work / "pc-runs" / self.runs[0]["name"]
        folder.mkdir(parents=True)
        (folder / "log.txt").write_text("floor 7 is won\n", encoding="utf-8")
        self.assertIsNone(self.loop(0.5))
        first, second = self.get("-ledger.json")["runs"]
        self.assertEqual((first["note"], "note" in second), ("login not checked", False))
        self.assertEqual(("checked" in first, "checked" in second), (False, True))

    def test_a_run_whose_log_was_not_read_is_not_checked(self):
        """The fetch is refused: a person fetches it by hand later, and nobody has compared its login."""
        name = self.runs[0]["name"]
        self.answers["fetch"] = [(4, "refused")]
        self.assertNotEqual(self.loop(), 0)
        entry = self.get("-ledger.json")["runs"][0]
        self.assertEqual((entry["name"], entry["outcome"], "checked" in entry), (name, "failed", False))

    # ---- dates, bad files, check, dry

    def test_every_date_is_the_plans(self):
        self.now += DAY  # one day ahead of the sheet and its plan
        self.assertIsNone(self.loop(0.5))
        self.assertEqual(self.daily("check"), 0)
        self.assertTrue(self.of("start"))
        for command in self.pc_calls():
            dates = re.findall(r"\d{4}-\d\d-\d\d", " ".join(command))
            self.assertLessEqual(set(dates), {"2024-10-04", "2024-10-01"}, command)

    def test_bad_settings_are_found_before_any_child(self):
        good = self.get("-daily.json")
        for doc in (None, "", "[]", {**good, "version": 1}, {**good, "tree": None}, {**good, "workers": "3"},
                    {**good, "workers": True}, {**good, "login": "24:00"}, {**good, "login": 2}, {**good, "recipes": None},
                    {**good, "recipes": [3]}, {**good, "tree": str(self.work)}, {**good, "tree": "."}, {**good, "recipes": [{"tree": "/made/up"}]}, {**good, "recipes": [{"tree": 3}]}):
            (self.today / "one-daily.json").unlink(missing_ok=True)
            if doc is not None:
                self.put("-daily.json", doc)
            for verb in ("run", "once", "check"):
                self.assertEqual(self.daily(verb), 2, (doc, verb))
        self.settings()
        self.put("-ledger.json", '{"version": 1, "runs": [{}]}')
        self.assertEqual(self.daily("run"), 2)
        self.assertEqual(self.calls, [])

    def test_a_plan_with_a_bad_entry(self):
        for change in ({"name": "--busy-ok"}, {"argv": []}, {"argv": [1]}, {"decided": None}, {"tree": None}, {"pc": "x"}, {"recipe": None}, {"minutes": None},
                       {"start": None}, {"start": ["--busy-ok"]}, {"start": ["--canary"]}, {"start": ["--needs", "--busy-ok"]}, {"start": ["--after", "x"]}, {"cut": "x"}, {"login_folder": 3}):
            self.runs = [{**self.run_of("d1004-x-1", "2024-10-04/dura/t2", "dura"), **change}]
            self.assertEqual(self.daily("once"), 2, change)
            (self.today / "one-plan.json").unlink()
        self.runs = [{k: v for k, v in self.run_of("d1004-x-1", "2024-10-04/dura/t2", "dura").items() if k != "tree"}]  # of an older planner
        self.assertEqual(self.daily("once"), 2)
        self.assertEqual(self.pc_calls(), [])

    def test_the_table_of_start_options_is_the_planners(self):
        from tools import today_plan
        self.assertEqual(daily.START, today_plan.START)

    def test_check(self):
        self.runs.append(self.run_of("d1004-lt-t4-f1-a1", "2024-10-04/legend-trial/t4", "legend-trial"))
        self.assertEqual(self.daily("check"), 0)
        self.assertEqual(self.said, ["lt in tree: ok", "dura in tree: ok"])
        self.assertEqual([c[:3] for c in self.pc_calls()], [("inputs", "--push")] + [
            ("dry", r["name"], "--dry") for r in self.runs[:2]])
        self.answers["dry"] = [(6, R13)]
        self.assertEqual(self.daily("check"), 1)
        self.assertEqual(self.get("-run.json")["check"]["lines"], [f"lt in tree: {R13}", "dura in tree: ok"])
        self.assertFalse((self.today / "one-ledger.json").exists())

    def test_check_while_a_run_is_live(self):
        name = self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "running"})
        self.assertEqual(self.daily("check"), 0)  # the PC does not know it: a start that was cut before it got there
        self.assertEqual((len(self.of("inputs")), self.said), (1, ["lt in tree: ok", "dura in tree: ok"]))
        self.calls.clear()
        self.said.clear()
        self.answers["dry"] = [(5, R5.replace("other-1", name))]
        self.on_pc[name] = "attempt 1 running for 0:40"
        self.assertEqual(self.daily("check"), 0)
        self.assertEqual(self.of("inputs"), [])
        self.assertEqual(self.said, [f"inputs: not sent, {name} is running", f"lt in tree: ok, {name} is running", "dura in tree: ok"])
        self.assertEqual(self.of("dry")[1][2:5], ("--dry", "--after", name))
        self.answers["dry"] = [(6, R10)]
        self.assertEqual(self.daily("check"), 5)
        self.answers = {"inputs": [(5, "inputs: a run is queued, live or not fetched yet")], "dry": [(6, R10)] * 2}
        self.ledger()
        self.assertEqual(self.daily("check"), 5)
        self.answers = {"inputs": [(3, "inputs: the PC did not answer")]}
        self.assertEqual((self.daily("check"), self.now), (3, NOW))  # by hand it does not wait

    # ---- the tree and the options of a run

    def own_tree(self, **more):
        self.runs = [{**self.runs[0], "tree": self.other, "pc": "tree", **more}]
        return f"{self.other}/scripts/pc.py"

    def test_a_run_with_the_pc_py_of_its_tree(self):
        theirs, name = self.own_tree(start=["--unchecked", "--needs", "afk-work/starts/*", "--canary", "spool"]), self.runs[0]["name"]
        self.answers["wait"] = [(12, f"{name}: attempt 1 died after 0:10"), None]
        self.answers["look"] = [None, lambda: (12, f"{name}: attempt 1 died after 0:10")]
        self.assertIsNone(self.loop(0.2))
        idle = self.scripts.index(("scripts/pc.py", "inputs", "--push"))  # the check of a pass with nothing to run
        used = {(c[1], c[0]) for c in self.scripts[:idle] if c[0] != "-m"}
        self.assertEqual(used, {(v, theirs) for v in ("inputs", "start", "look", "wait", "resume", "fetch")})
        start = self.of("start")[0]
        self.assertEqual(start[:10], ("start", name, "--unchecked", "--needs", "afk-work/starts/*", "--canary", "spool", "--tree", self.other, "--workers"))
        self.assertEqual(self.of("inputs")[0], ("inputs", "--push", "--needs", "afk-work/starts/*"))
        self.assertEqual(self.of("fetch")[0], ("fetch", name, "--tree", self.other))
        entry = self.get("-ledger.json")["runs"][0]
        self.assertEqual({k: entry[k] for k in ("recipe", "variant", "tree", "pc", "minutes", "roster_key")},
                         {"recipe": "lt", "variant": "", "tree": self.other, "pc": "tree", "minutes": 9, "roster_key": None})

    def test_a_restart_with_a_run_of_another_tree(self):
        theirs, name = self.own_tree(), self.runs[0]["name"]
        self.ledger({"name": name, "outcome": "running", "tree": self.other, "pc": "tree"})
        self.on_pc[name] = "attempt 1 running for 0:40"
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual({c[0] for c in self.scripts if c[0] != "-m"}, {theirs})
        self.scripts.clear()
        self.ledger({"name": name, "outcome": "running", "tree": "/made/up", "pc": "tree"})  # the tree is gone
        self.assertEqual((self.daily("once"), self.scripts), (2, []))

    def test_a_refusal_names_the_pc_py_of_the_tree(self):
        theirs = self.own_tree()
        self.answers["start"] = [(6, R13)]
        self.assertEqual(self.loop(), 6)
        self.assertEqual(self.get("-run.json")["fix"], f"{theirs} parity")

    def test_a_start_that_reads_more_than_the_push_sent(self):
        """A row of another tree has inputs that only its own start knows: the refusal names them, and the push sends them."""
        said = R10.replace("--push)", "--push --needs afk-work/learn/briefs --needs 'afk-work/x[0-9]*')")
        self.answers["start"] = [(6, said)]
        self.assertIsNone(self.loop(0.2))
        more = ("inputs", "--push", "--needs", "afk-work/learn/briefs", "--needs", "afk-work/x[0-9]*")
        self.assertEqual(self.of("inputs")[:3], [("inputs", "--push"), more, ("inputs", "--push")])  # the last one is of another recipe
        self.assertEqual(self.outcomes(), ["done", "done"])
        self.calls.clear()
        self.answers["dry"] = [(6, said)]
        (self.today / "one-ledger.json").unlink()
        self.assertEqual(self.daily("check"), 0)
        self.assertEqual(self.of("inputs"), [("inputs", "--push"), more])
        self.answers["dry"] = [(6, said)] * 9  # once is enough
        self.assertEqual(self.daily("check"), 1)

    def test_check_asks_once_for_each_recipe_and_tree(self):
        self.runs += [self.run_of("d1004-lt-t4-f1-a1", "2024-10-04/legend-trial/t4", "legend-trial"),
                      self.run_of("d1004-lt-t5-f1-a1", "2024-10-04/legend-trial/t5", "legend-trial", tree=self.other, pc="tree")]
        self.answers["dry"] = [None, None, (2, "usage: pc.py start\npc.py: error: unrecognized arguments: --dry")]
        self.assertEqual(self.daily("check"), 0)
        self.assertEqual(self.said, ["lt in tree: ok", "dura in tree: ok", "lt in other: not checked (its pc.py has no --dry)"])
        self.assertEqual([c[0] for c in self.scripts if c[1] == "start"], ["scripts/pc.py", "scripts/pc.py", f"{self.other}/scripts/pc.py"])
        self.assertEqual([c[0] for c in self.scripts if c[1] == "inputs"], ["scripts/pc.py", f"{self.other}/scripts/pc.py"])  # each sends what it knows

    def test_a_roster_that_did_not_change_over_a_login(self):
        """What became of a run is written although a newer login came: the planner counts it by the roster."""
        for key, want in (("k", ["unfinished", 7]), ("other", None)):
            self.login["roster_key"] = key
            self.ledger({"name": "d1004-lt-t1-f7-a9", "outcome": "done", "login_ms": LOGIN - 5000, "roster_key": "k", "ended": 1})
            self.runs = []
            self.assertEqual(self.daily("once"), 0)
            self.assertEqual(self.get("-ledger.json")["runs"][0]["after"], want)
        self.ledger({"name": "d1004-lt-t1-f7-a9", "outcome": "done", "roster_key": "k", "ended": 1})  # the same login, whatever the key says
        self.assertEqual(self.daily("once"), 0)
        self.assertEqual(self.get("-ledger.json")["runs"][0]["after"], ["unfinished", 7])

    # ---- cut runs, the login by its folder, files read outside

    def next_run(self, **more):
        """One run that goes on as a new one when it is cut; its name."""
        self.runs = [self.run_of("d1004-dh-a1", "2024-10-04/dream-hunt/w", "dream-hunt", cut="next", **more)]
        self.targets["2024-10-04/dream-hunt/w"] = ["unfinished", None]
        return "d1004-dh-a1"

    def test_a_cut_run_is_fetched_and_never_resumed(self):
        name = self.next_run()
        for line in ("attempt 1 died after 0:10", "attempt 1 ended, exit 7 after 1:00"):
            self.calls.clear()
            self.ledger()
            self.on_pc.clear()

            def dies(line=line):
                self.on_pc[name] = line
                return (12 if "died" in line else 11), f"{name}: {line}"
            self.answers["wait"] = [dies]
            self.assertEqual(self.daily("once"), 0, line)
            self.assertEqual((self.of("resume"), self.of("fetch")), ([], [("fetch", name, "--tree", self.tree, "--partial")]))
            entry = self.get("-ledger.json")["runs"][0]
            self.assertEqual((entry["outcome"], entry["cut"], entry["after"]), ("cut", "next", ["unfinished", None]))
            self.assertEqual(self.verbs()[-3:], ["sheet", "plan", "plan"])
            self.daily("status")
            self.assertIn("one pass is done", self.said[-1])

    def test_cut_runs_are_no_failures_in_a_row(self):
        names = [f"d1004-dh-a{n}" for n in (1, 2, 3)]
        self.runs = [self.run_of(n, f"2024-10-04/dream-hunt/{n}", "dream-hunt", cut="next") for n in names]
        self.answers["wait"] = [(11, "")] * 3
        self.assertIsNone(self.loop(0.2))
        self.assertEqual(self.outcomes(), ["cut"] * 3)
        # but two that failed are, whatever was cut between them
        self.runs.append(self.run_of("d1004-lt-t1-f7-a1", "2024-10-04/legend-trial/t1", "legend-trial"))
        self.ledger({"name": "x-1", "outcome": "failed"}, *({"name": n, "target": f"2024-10-04/dream-hunt/{n}", "outcome": "cut"} for n in names))
        self.runs[-1]["target"] = "2024-10-04/dura/t2"
        self.answers["wait"] = [(11, "")]
        self.assertEqual(self.loop(0.2), 11)

    def test_a_restart_with_a_cut_run(self):
        name = self.next_run()
        for hold in (False, True):
            self.ledger({"name": name, "target": self.runs[0]["target"], "outcome": "running", "cut": "next"})
            self.on_pc[name] = "attempt 1 died after at most 0:10"
            if hold:
                self.daily("hold", "--why", "x")
            self.assertEqual((self.daily("once"), self.of("resume"), self.outcomes()), (0, [], ["cut"]))
        self.assertEqual(self.of("start"), [])

    def test_a_run_of_next_that_never_came_up(self):
        """pc.py itself took the start back: a new run, not a resume."""
        name = self.next_run()

        def silent():
            self.on_pc[name] = "attempt 1 stopped after 0:00"
            return 3, "start: the PC did not answer"
        self.answers["start"] = [silent]
        self.assertEqual((self.daily("once"), self.of("resume"), self.outcomes()), (0, [], ["cut"]))

    def test_a_run_of_next_that_was_stopped_or_whose_fetch_is_refused(self):
        name = self.next_run()
        self.answers["wait"] = [lambda: (self.on_pc.update({name: "attempt 1 stopped after 0:10"}), (12, ""))[1]]
        self.assertEqual((self.loop(0.2), self.of("fetch"), self.outcomes()), (12, [], ["stopped"]))
        self.ledger()
        self.on_pc.clear()
        self.answers = {"wait": [(11, "")], "fetch": [(4, "fetch: refused")]}
        self.assertEqual((self.loop(0.2), self.outcomes()), (4, ["cut"]))

    def test_the_login_by_its_folder(self):
        name = self.next_run(login_folder="/w/modes/state/fetch-20240901T000000Z")
        mine, other = "login of fetch-20240901T000000Z, 2024-09-01 00:00 UTC", "login of fetch-20241004T010000Z, 2024-10-04 01:00 UTC"
        folder = self.work / "pc-runs" / name
        folder.mkdir(parents=True)
        for lines, want, note in (((mine, mine), 0, None), ((other,), 1, "fetch-20241004T010000Z"), ((mine, other), 1, "fetch-20240901T000000Z, fetch-2024"),
                                  (("nothing",), 0, "login not checked")):
            self.ledger()
            self.on_pc.clear()
            (folder / "log.txt").write_text("\n".join(lines), encoding="utf-8")
            self.assertEqual(self.daily("once"), want, lines)
            entry = self.get("-ledger.json")["runs"][0]
            self.assertIn(note or "", entry.get("note", ""))
            self.assertEqual(("note" in entry, "checked" in entry, entry["login_folder"]), (note is not None, False, self.runs[0]["login_folder"]))
            if want:
                for text in ("fetch-20241004T010000Z", "it was given fetch-20240901T000000Z"):
                    self.assertIn(text, self.get("-run.json")["text"])
        # with the plan's own folder it is the plan's login
        self.runs[0]["login_folder"] = self.login["login_folder"] = "/w/modes/state/fetch-20241004T010000Z"
        self.ledger()
        self.on_pc.clear()
        (folder / "log.txt").write_text(other, encoding="utf-8")
        self.assertEqual((self.daily("once"), self.get("-ledger.json")["runs"][0]["checked"]), (0, True))

    def test_what_became_of_a_pinned_run_is_written_after_another_login(self):
        self.runs = []
        for pinned, want in ((True, ["unfinished", 7]), (False, None)):
            self.ledger({"name": "d1004-x-a1", "outcome": "done", "login_ms": LOGIN - 5000, "pinned": pinned, "ended": 1})
            self.assertEqual((self.daily("once"), self.get("-ledger.json")["runs"][0]["after"]), (0, want))

    def test_files_that_were_read_outside(self):
        file = self.work / "pc-runs" / self.runs[0]["name"] / "read-outside.txt"
        file.parent.mkdir(parents=True)
        for text, wait, outcome in (("afk-work/a\nafk-work/b\n", None, "done"), ("afk-work/a\n", (11, ""), "failed"), ("", None, "done")):
            self.ledger()
            self.on_pc.clear()
            self.answers["wait"] = [wait] if wait else []
            file.write_text(text, encoding="utf-8")
            self.assertEqual(self.loop(0.2), 1, text)
            entry = self.get("-ledger.json")["runs"][0]
            self.assertEqual((entry["outcome"], entry["outside"]), (outcome, text.count("\n")))
            self.assertNotIn("checked", entry)
            self.assertIn(f"{text.count(chr(10))} in pc-runs/{file.parent.name}/read-outside.txt", self.get("-run.json")["text"])
        file.unlink()
        self.ledger()
        self.on_pc.clear()
        self.assertIsNone(self.loop(0.2))

    def test_start_files_from_shared_lineups(self):
        self.assertIsNone(self.loop(0.2))
        self.assertEqual(self.of("starts"), [])  # without the key in the settings there is no call
        self.settings(starts={"share": 3})
        seen = []
        self.answers["starts"] = lambda: seen.append(self.calls[-2][0])
        self.assertIsNone(self.loop(0.6))
        self.assertGreater(len(seen), 1)
        self.assertEqual(set(seen), {"sheet"})
        self.assertIn(("-m", "tools.starts", "write"), self.scripts)
        self.assertIsNone(self.get("-run.json")["starts"])
        self.on_pc.clear()
        self.ledger()
        self.calls.clear()
        self.answers["starts"] = lambda: (1, "reading\nstarts: no decoded pack\n")
        self.assertIsNone(self.loop(0.6))
        why = "no start files from shared lineups (exit 1): starts: no decoded pack"
        self.assertEqual(self.get("-run.json")["starts"], why)
        self.assertEqual(self.outcomes(), ["done", "done"])  # the day goes on
        self.assertEqual(sum(why in line for line in self.said), 1)
        del self.answers["starts"]
        self.assertIsNone(self.loop(0.6))
        self.assertIsNone(self.get("-run.json")["starts"])
        self.said.clear()
        self.daily("once", "--dry")
        self.assertEqual([line.split(" ", 1)[1] for line in self.said[:3]], [
            "-m tools.today sheet --acct one", "-m tools.starts write --share 3 --acct one", "-m tools.today plan --acct one"])
        for bad in ({}, {"share": 0}, {"share": True}, 3):
            self.settings(starts=bad)
            self.assertEqual(self.daily("once"), 2, bad)

    def test_dry_calls_nothing(self):
        self.write_plan()
        files = {p: p.read_bytes() for p in self.work.rglob("*") if p.is_file()}
        for verb in ("once", "run"):
            self.said.clear()
            self.assertEqual(self.daily(verb, "--dry"), 0)
            self.assertEqual([line.split(" ", 1)[1].split(" --")[0] for line in self.said], [
                "-m tools.today sheet", "-m tools.today plan", "scripts/pc.py inputs", f"scripts/pc.py start {self.runs[0]['name']}"])
        self.settings(login="03:00")
        self.login["login_ms"] = self.login["newest_ms"] = 1000
        self.write_plan()
        self.daily("once", "--dry")
        self.assertTrue(any("tools.modes fetch run" in line for line in self.said))
        self.settings()
        self.login["login_ms"] = self.login["newest_ms"] = LOGIN
        self.write_plan()
        self.assertEqual((self.calls, {p: p.read_bytes() for p in self.work.rglob("*") if p.is_file()}.keys()), ([], files.keys()))

    def test_bad_use(self):
        for argv in (["hold"], ["hold", "--why", " "], ["stop"], []):
            self.assertEqual(self.daily(*argv), 2)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            daily.main(["--acct", "../x", "status"])

    def test_a_real_child(self):
        self.assertEqual(daily.call([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)"])[0], 7)
        self.assertEqual(daily.call([sys.executable, "-c", "import time; time.sleep(9)"], 0.3)[0], 3)
        self.assertEqual(daily.call([sys.executable, "-c", "import os; os.kill(os.getpid(), 9)"])[0], 137)

    def test_pc_py_takes_every_command(self):
        """The options that the runner builds, through pc.py's own parser."""
        built = []
        for verb in sorted(ALLOWED):
            p = mock.patch.object(pc, f"do_{verb}", lambda far, args, say: built.append(args))
            p.start()
            self.addCleanup(p.stop)
        self.daily("once")
        self.daily("check")
        self.calls += [("resume", self.runs[0]["name"]), ("runs",)]
        with mock.patch.object(pc, "load_config", dict):
            for c in self.pc_calls():
                got = pc.main(["pc.py", "start" if c[0] == "dry" else c[0], *c[1:]],
                              transport=lambda config: argparse.Namespace(scrub=str), out=io.StringIO())
                self.assertEqual(got, 0, c)
        self.assertEqual({a.verb for a in built}, ALLOWED)
        start = next(a for a in built if a.verb == "start")
        self.assertEqual((start.command, start.workers, start.dry), (self.runs[0]["argv"], 3, False))
        self.assertTrue(any(a.verb == "start" and a.dry for a in built))

    @classmethod
    def tearDownClass(cls):
        """Over the whole file: no other verb was ever built, and `inputs` only with --push."""
        if not SEEN <= {("inputs", "--push"), *((v,) for v in ALLOWED - {"inputs"})}:
            raise AssertionError(f"the runner built {SEEN}")


if __name__ == "__main__":
    unittest.main()
