"""scripts/pc_remote.py: the PC's half, imported and run on a temporary root (ENV-8)."""
import ast
import contextlib
import functools
import gzip
import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT)]
import pc_remote  # noqa: E402
from tests.test_history import _dead_pid  # noqa: E402

SOURCE = ROOT / "scripts" / "pc_remote.py"


class SourceTest(unittest.TestCase):
    def test_ascii_only(self):
        self.assertTrue(SOURCE.read_bytes().isascii())
        self.assertNotIn(b"\r", SOURCE.read_bytes())

    def test_imports_only_the_standard_library(self):
        names = set()
        for node in ast.walk(ast.parse(SOURCE.read_text(encoding="ascii"))):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                names.add(node.module.split(".")[0])
        self.assertTrue(names)
        self.assertEqual(names - set(sys.stdlib_module_names), set())


class CrossTest(unittest.TestCase):
    """cross_check() and the verb `cross`, without a run: the programs are not started."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "runs" / "smoke-1"
        self.folder.mkdir(parents=True)
        self.ticket = {"name": "smoke-1", "adopt": [], "cross": 7}
        pc_remote.write_json(self.folder / "ticket.json", self.ticket)

    def cross(self, *codes, own=("ab-0", "ab-5", "cd-0"), away=(), refused=None, size=7):
        """cross_check() of attempt 1 with programs that end with `codes`: (its answer, what was started). Each file of
        `own`, and of `away` (moved by `spooled`), holds 4 battles, the first without a result."""
        self.ticket["cross"] = size
        spool = self.root / "afk-work" / "history" / "spool"
        outbox = self.root / "afk-work" / "history" / "outbox-smoke-1"
        for folder, names in ((spool, own), (outbox, away)):
            folder.mkdir(parents=True, exist_ok=True)
            for name in names:
                (folder / f"{name}.jsonl").write_text('{"k": "run"}\n[1, "battle"]\n' + "".join(
                    json.dumps({"k": "battle", "input_hash": f"{name}-{n}", "result": n or None}) + "\n"
                    for n in range(4)) + '{"k": "battle", "inp', encoding="utf-8")
        started, codes = [], list(codes)

        def run(argv, **k):
            store = Path(argv[argv.index("--dir") + 1])
            files = sorted(store.glob("spool/*"))
            started.append((argv[3], argv[6:], [p.name for p in files], k["env"]))
            if argv[3] == "tools.history":
                with contextlib.closing(sqlite3.connect(store / "battles.db")) as db, db:
                    db.execute("CREATE TABLE battles (battle_key, result)")
                    db.executemany("INSERT INTO battles VALUES (?, ?)", [
                        (r["input_hash"], r["result"]) for p in files for r in pc_remote.battle_lines(p)])
            return subprocess.CompletedProcess(argv, codes.pop(0))
        rels = [f"afk-work/history/spool/{n}.jsonl" for n in own] + ["afk-work/history/battles.db"]
        with mock.patch.object(pc_remote.subprocess, "run", run), \
                mock.patch.object(pc_remote, "own_files", side_effect=refused, return_value=rels):
            return pc_remote.cross_check(self.root, self.folder, 1, self.ticket, {"A": "b"}), started

    def test_cross_check_starts_the_sweep_and_the_replay(self):
        answer, started = self.cross(0, 1, size=6)
        files = ["ab-0.jsonl", "ab-5.jsonl"]  # 6 results: the next run is not needed
        keys = ["ab-0-0", "ab-0-1", "ab-0-2", "ab-0-3", "ab-5-1", "ab-5-2"]  # one of 6 is an error
        self.assertEqual(answer, {"exit": 1, "battles": 8})
        self.assertEqual(started, [("tools.history", ["sweep"], files, {"A": "b"}),
                                   ("tools.history_replay", [w for k in keys for w in ("--key", k)], files, {"A": "b"})])
        self.assertFalse((self.folder / "cross-1").exists())

    def test_cross_check_adds_history_runs_until_there_are_enough(self):
        answer, started = self.cross(0, 0, own=("ab-0", "cd-0", "ef-0"), away=("aa-0", "bb-9"), size=9)
        self.assertEqual((answer, started[0][2]), ({"exit": 0, "battles": 16}, ["aa-0.jsonl", "ab-0.jsonl", "cd-0.jsonl"]))
        self.assertEqual(len(started[1][1]), 2 * 9)

    def test_cross_check_without_a_replay(self):
        self.assertEqual(self.cross(3)[0], {"exit": 3, "battles": 12})  # the sweep failed
        self.assertEqual(self.cross(own=()), ({"exit": 0, "battles": 0}, []))
        answer, started = self.cross(0, own=("ab-5",))  # no first file, so nothing is merged
        self.assertEqual((answer, len(started)), ({"exit": 125, "battles": 4}, 1))
        self.assertEqual(self.cross(refused=pc_remote.Refused("fetch the other first")), ({"exit": 125, "battles": 0}, []))
        self.assertIn("fetch the other first", (self.folder / "cross-1.log").read_text(encoding="utf-8"))
        (self.folder / "stop-1").touch()
        self.assertEqual(self.cross(), (None, []))

    def test_the_verb_cross(self):
        self.assertEqual(pc_remote.VERBS["cross"](self.root, {"name": "smoke-1"}, b""), ({"record": {}, "log": ""}, b""))
        pc_remote.write_json(self.folder / "attempt-2.json", {"exit": 0, "cross": {"exit": 0, "battles": 1}})
        (self.folder / "cross-1.log").write_text("old", encoding="utf-8")
        (self.folder / "cross-2.log").write_text("x" * 70000 + "end", encoding="utf-8")
        data = pc_remote.VERBS["cross"](self.root, {"name": "smoke-1"}, b"")[0]
        self.assertEqual(data["record"]["cross"], {"exit": 0, "battles": 1})
        self.assertEqual((len(data["log"]), data["log"][-3:]), (65536, "end"))
        self.assertFalse((self.root / "staging").exists())  # it takes no lock and writes nothing


class CapTest(unittest.TestCase):
    """The cap without real processes: their processors are the dict `have`, {process: {thread: processors}}."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "staging").mkdir()
        self.have = {}

        def move(thread, want):
            for threads in self.have.values():
                if thread in threads:
                    threads[thread] = set(want)
                    return
            raise ProcessLookupError
        for target, value in ((pc_remote, {"affinities": lambda pid: dict(self.have.get(pid, {}))}),
                              (os, {"sched_setaffinity": move})):
            for name, stub in value.items():
                p = mock.patch.object(target, name, stub, create=True)
                p.start()
                self.addCleanup(p.stop)

    def cap(self, text):
        (self.root / pc_remote.CAP).write_text(text, encoding="ascii")

    def test_the_number(self):
        self.assertIsNone(pc_remote.cap_of(self.root))
        for text, cap in (("14\n", 14), ("1", 1), ("0\n", None), ("", None), ("x\n", None), ("-3\n", None)):
            self.cap(text)
            self.assertEqual(pc_remote.cap_of(self.root), cap, text)

    def test_walk_again_for_a_child_that_was_forked_meanwhile(self):
        wide, want, lists = {0, 1, 2}, {0}, []
        self.have = {5: {5: wide, 6: wide}, 9: {9: want}}

        def processes():
            lists.append(sorted(self.have))
            if len(lists) == 2:
                self.have[7] = {7: wide}  # listed by the next pass only
            return lists[-1]
        pc_remote.walk(want, processes)
        self.assertEqual((lists[0], self.have[5]), ([5, 9], {5: want, 6: want}))
        self.assertEqual(self.have.get(7), {7: wide})  # after the last pass: threads() looks again
        pc_remote.walk(want, processes)
        self.assertEqual(pc_remote.census(want, processes), [3, 3])

    def test_a_process_that_ends_during_the_walk(self):
        self.have = {5: {5: {0, 1}}}
        with mock.patch.object(os, "sched_setaffinity", side_effect=ProcessLookupError):
            pc_remote.walk({0}, lambda: [5, 6])  # 6 is gone, 5 goes now
        self.assertEqual(pc_remote.census({0}, lambda: [5, 6]), [0, 1])

    def test_a_process_on_fewer_processors_is_on_them(self):
        self.have = {5: {5: {0}}, 6: {6: {0, 1}, 7: {1}}, 8: {8: {0, 1}, 9: {2}}, 10: {10: {1, 2}}, 11: {11: {0, 1, 2}}}
        self.assertEqual(pc_remote.census({0, 1}, lambda: [5, 6]), [2, 2])
        self.assertEqual([pc_remote.census({0, 1}, lambda pid=pid: [pid]) for pid in (8, 10, 11)], [[0, 1]] * 3)

    def test_the_wrapper_starts_the_python_that_was_named(self):
        programs = self.root / "programs of the PC"
        programs.mkdir()
        for name, text in (("python3", "echo another"), ("named", 'echo named "$@"'),
                           ("taskset", 'echo "$1 $2"; shift 2; exec "$@"')):
            (programs / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
            (programs / name).chmod(0o755)
        path = {**os.environ, "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}"}
        with mock.patch.object(pc_remote.time, "sleep"), mock.patch.object(pc_remote, "ours", lambda roots: []), \
                mock.patch.object(pc_remote, "usable", lambda: {0}), mock.patch.object(sys, "executable", str(programs / "named")), \
                mock.patch.object(pc_remote.shutil, "which", return_value="taskset"), \
                mock.patch.object(os, "cpu_count", return_value=2):
            self.have = {0: {0: {0}}}  # the call itself
            for n, before in ((2, "-c 0-1\n"), (0, "")):
                pc_remote.VERBS["threads"](self.root, {"n": n, "tests": "/srv/t"}, b"")
                out = subprocess.run([self.root / pc_remote.WRAPPER, "a b", "c"], env=path, capture_output=True, text=True).stdout
                self.assertEqual(out, f"{before}named a b c\n")

    def test_threads_looks_again_after_a_while(self):
        late = {8: {8: {0, 1}}}
        self.have = {5: {5: {0, 1}}, 0: {0: {0, 1}}}  # 0: the call itself
        with mock.patch.object(pc_remote.time, "sleep", side_effect=lambda s: s and self.have.update(late)) as sleep, \
                mock.patch.object(pc_remote, "ours", lambda roots: [p for p in self.have if p]), \
                mock.patch.object(pc_remote, "usable", lambda: {0}), \
                mock.patch.object(pc_remote.shutil, "which", return_value="taskset"), \
                mock.patch.object(os, "cpu_count", return_value=2):
            data = pc_remote.VERBS["threads"](self.root, {"n": 1, "tests": "/srv/t"}, b"")[0]
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [0, pc_remote.LATER])
        self.assertEqual(data, {"processors": 2, "cap": 1, "usable": 1, "ours": [2, 2]})
        self.assertTrue(os.access(self.root / pc_remote.WRAPPER, os.X_OK))

    def test_ours_are_what_runs_from_the_roots_and_its_children(self):
        proc = self.root / "proc"
        for pid, parent, command, cwd in ((10, 1, "python\0/srv/root/runs/a/x.py", "/"), (11, 10, "sh", "/"), (12, 11, "sh", "/"),
                                          (20, 1, "sh", "/srv/root-tests/trees"), (30, 1, "sh", "/srv/root-2"),
                                          (31, 1, "cat\0/mnt/srv/root/x", "/"), (40, 1, "x\0--dir=/srv/root", "/"),
                                          (os.getpid(), 10, "python\0/srv/root/staging/h.py", "/")):
            (proc / str(pid)).mkdir(parents=True)
            (proc / str(pid) / "stat").write_text(f"{pid} (a ) b) S {parent} 1", encoding="utf-8")
            (proc / str(pid) / "cmdline").write_text(command, encoding="utf-8")
            (proc / str(pid) / "cwd").symlink_to(cwd)
        (proc / "50").mkdir()  # it has ended
        self.assertEqual(pc_remote.ours(["/srv/root", "/srv/root-tests"], proc), {10, 11, 12, 20, 40})

    def test_the_workers_of_a_run_are_no_more_than_the_cap_of_now(self):
        def workers(**ticket):
            return pc_remote.run_environment(self.root, ticket).get("GAMELAB_WORKERS")
        self.assertEqual((workers(workers=20, kind="search"), workers(workers=None, kind="check")), ("20", None))
        self.cap("14\n")  # set while the run was queued: attempt() asks when it begins
        for kind in ("search", "check"):
            self.assertEqual([workers(workers=n, kind=kind) for n in (20, 5, None)], ["14", "5", "14"])
        self.assertEqual([workers(workers=n, kind="gate") for n in (20, None)], ["20", None])
        self.assertEqual(workers(workers=20), "14")  # an old ticket

    def test_the_second_pass_keeps_its_own_workers(self):
        self.cap("1\n")
        ticket = {"name": "smoke-1", "workers": 20, "kind": "search", "twice": 5, "adopt": [], "machine": []}
        env, seen = pc_remote.run_environment(self.root, ticket), []
        (self.root / "runs" / "smoke-1").mkdir(parents=True)

        def run(argv, **k):
            seen.append(k["env"]["GAMELAB_WORKERS"])
            return subprocess.CompletedProcess(argv, 0, stdout=k["env"]["GAMELAB_WORKERS"])
        with mock.patch.object(pc_remote.subprocess, "run", run), mock.patch.object(pc_remote, "own_files", return_value=[]):
            pc_remote.second_pass(self.root, self.root / "runs" / "smoke-1", 1, ticket, env, ["python"])
        self.assertEqual(seen, ["1", "5"])

    def test_a_call_that_began_before_the_cap_was_lowered_is_let_through(self):
        self.cap("1\n")
        sets = [{0, 1}, {0}]
        with mock.patch.object(pc_remote, "usable", lambda: sets.pop(0)), mock.patch.object(pc_remote.time, "sleep"):
            pc_remote.refuse_uncapped(self.root)
        self.assertEqual(sets, [])

    def test_only_the_helper_sets_processors(self):
        callers = [p.name for folder in ("gamelab", "tools", "scripts") for p in (ROOT / folder).rglob("*.py")
                   if "sched_setaffinity(" in p.read_text(encoding="utf-8")]
        self.assertEqual(callers, ["pc_remote.py"])


class InfoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_info(self):
        data, download = pc_remote.info(self.root, {}, b"")
        self.assertEqual(download, b"")
        self.assertGreater(data["processors"], 0)
        self.assertGreater(data["disk_free"], 0)
        self.assertGreaterEqual(data["load"], 0)
        if sys.platform == "linux":
            self.assertGreater(data["memory_free"], 0)
        else:
            self.assertIsNone(data["memory_free"])
        json.dumps(data)

    def test_slots_in_use(self):
        (self.root / "slots").mkdir()
        files = [self.root / "slots" / f"{n:02}" for n in range(3)]
        self.assertEqual(pc_remote.info(self.root, {"tests": str(self.root / "none")}, b"")[0]["tests"], 0)
        with pc_remote.held(files, 2, 0, "busy"):
            self.assertEqual(pc_remote.info(self.root, {"tests": str(self.root)}, b"")[0]["tests"], 2)
            with self.assertRaises(pc_remote.Refused) as e, pc_remote.held(files, 2, 0, "busy"):
                pass
            self.assertEqual((e.exception.code, str(e.exception)), (5, "busy"))
            with pc_remote.held(files, 1, 0, "busy"):  # the call that was refused kept none
                self.assertEqual(pc_remote.slots_used(self.root), 3)
        self.assertEqual(pc_remote.slots_used(self.root), 0)

    def test_only_the_tmpdir_of_a_test_call_is_looked_for(self):
        root = self.root.resolve()
        ours = pc_remote.test_tmp(root, "0123456789ab")
        with self.assertRaises(ValueError):  # no mark
            pc_remote.with_tmpdir(ours)
        pc_remote.mark_tests(root, root.parent / "another")
        self.assertEqual(pc_remote.with_tmpdir(ours), [])
        environs = {11: f"TMPDIR={ours}", 12: f"TMPDIR={ours}/x/runs/smoke-1/tmp", 21: f"TMPDIR={ours}2",
                    22: f"TMPDIR={ours.parent}", 23: f"TMPDIR_2={ours}", 24: f"X=TMPDIR={ours}",
                    25: f"TMPDIR={root}/runs/smoke-1/tmp", os.getpid(): f"TMPDIR={ours}"}
        (root / "proc" / "self").mkdir(parents=True)
        for pid, text in environs.items():  # as Linux tells them
            (root / "proc" / str(pid)).mkdir()
            (root / "proc" / str(pid) / "environ").write_text(f"A=b\0{text}\0Z=\0", encoding="utf-8")
        (root / "proc" / "31").mkdir()  # it has ended
        self.assertEqual(sorted(pc_remote.with_tmpdir(ours, root / "proc")), [11, 12])
        for folder in (root, root / "tmp", ours.parent, ours / "x", root / "runs" / "0123456789ab" / "t",
                       root / "runs" / "smoke-1" / "tmp", root / "tmp" / "notes" / "t", Path("/tmp/a/b"),
                       Path("/tmp/a"), Path("/tmp"), Path("/"), Path("t")):
            with self.assertRaises(ValueError, msg=str(folder)):
                pc_remote.with_tmpdir(folder)

    def test_clean_up_goes_on_when_the_mark_is_gone(self):
        record = self.root / "record.json"
        env = {**os.environ, "TMPDIR": str(pc_remote.test_tmp(self.root.resolve(), "0123456789ab"))}
        before = [signal.getsignal(s) for s in pc_remote.SIGNALS]
        with open(self.root / "log.txt", "wb") as log, self.assertRaises(ValueError):  # it was never marked
            pc_remote.guarded([sys.executable, "-c", ""], self.root, env, log, record, time.monotonic() + 30)
        self.assertFalse(record.exists())
        self.assertEqual([signal.getsignal(s) for s in pc_remote.SIGNALS], before)

    def test_two_first_calls_at_once(self):
        """The other call writes the mark after this one has looked for it."""
        root, real = self.root.resolve(), Path.iterdir

        def late(path):
            (root / pc_remote.TESTS_MARK).write_text("", encoding="ascii")
            return real(path)
        with mock.patch.object(Path, "iterdir", late):
            pc_remote.mark_tests(root, root.parent / "another")
        (root / pc_remote.TESTS_MARK).unlink()
        (root / "a.txt").touch()
        with self.assertRaises(pc_remote.Refused):
            pc_remote.mark_tests(root, root.parent / "another")

    def test_memory_unknown_without_proc(self):
        with mock.patch("builtins.open", side_effect=FileNotFoundError):
            self.assertIsNone(pc_remote.mem_available())

    def run_folder(self, name, record=None, ticket=True, attempt=1):
        folder = self.root / "runs" / name
        folder.mkdir(parents=True, exist_ok=True)
        if ticket:
            (folder / "ticket.json").write_text("{}", encoding="utf-8")
        if record is not None:
            (folder / f"attempt-{attempt}.json").write_text(json.dumps(record), encoding="utf-8")
        return folder

    def test_settle_of_a_run_that_ends_while_its_state_is_read(self):
        pid = _dead_pid()
        folder = self.run_folder("smoke-1", {"pid": pid, "start": "1", "began": time.time()})
        (folder / "ticket.json").write_text('{"kind": "search"}', encoding="utf-8")
        done = {"pid": pid, "start": "1", "began": time.time(), "exit": 0, "ended": time.time(), "seconds": 1}

        def ends(pid):  # the runner writes its exit code and is gone
            self.run_folder("smoke-1", done, ticket=False)
            return None
        with mock.patch.object(pc_remote, "pid_start", ends):
            self.assertEqual(pc_remote.settle(self.root, folder), "ended")
        self.assertEqual(pc_remote.last_attempt(folder), (1, done))

    def test_settle_of_a_run_that_died(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        now = time.time()
        folder = self.run_folder("smoke-1", {"pid": gone.pid, "start": "1", "began": now - 5})
        (folder / "ticket.json").write_text('{"kind": "search"}', encoding="utf-8")
        with mock.patch.object(pc_remote.time, "time", return_value=now):  # the clock of WSL is set back now and then
            self.assertEqual(pc_remote.settle(self.root, folder), "died")
        record = pc_remote.last_attempt(folder)[1]
        self.assertEqual((record["state"], "exit" in record, round(record["seconds"])), ("died", False, 5))
        self.assertEqual(pc_remote.settle(self.root, folder), "died")
        self.assertEqual(pc_remote.last_attempt(folder)[1], record)  # written once

    def test_runs_by_state(self):
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid())}
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.run_folder("no-ticket", ticket=False)
        cases = {"queued": self.run_folder("not-begun"),
                 "running": self.run_folder("alive", me),
                 "ended": self.run_folder("ended", {**me, "exit": 0}),
                 "stopped": self.run_folder("stopped", {**me, "state": "stopped"}),
                 "died": self.run_folder("gone", {"pid": gone.pid, "start": "1"})}
        for state, folder in cases.items():
            self.assertEqual(pc_remote.run_state(folder), state)
        self.assertEqual(pc_remote.run_state(self.run_folder("reused", {**me, "start": "another"})), "died")
        (self.run_folder("fetched", {**me, "exit": 0}) / "fetched").touch()
        self.assertEqual(pc_remote.run_counts(self.root), {"live": 1, "queued": 1, "to_fetch": 4})

    def test_the_last_attempt_counts(self):
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid())}
        self.run_folder("again", {**me, "exit": 1}, attempt=9)
        self.assertEqual(pc_remote.run_state(self.run_folder("again", me, attempt=10)), "running")

    def test_unknown_verb_is_reported(self):
        staging = self.root / "staging"
        staging.mkdir()
        (staging / "helper.py").write_bytes(SOURCE.read_bytes())
        request = json.dumps({"verb": "nope", "args": {}, "bytes": 0, "sha256": pc_remote.hashlib.sha256().hexdigest()})
        for stdin in (request + "\n", "", "not json\n"):
            p = subprocess.run([sys.executable, "-I", "-X", "utf8", str(staging / "helper.py")], input=stdin,
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertTrue(p.stdout.startswith("@@pc "))
            self.assertIs(json.loads(p.stdout[5:])["ok"], False)



class ManifestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        (self.base / "afk-work" / "modes").mkdir(parents=True)
        self.file = self.base / "afk-work" / "modes" / "a"
        self.file.write_bytes(b"one")
        self.cache = self.base / "cache.json"

    def both(self):
        """The manifest through the cache, after checking that it equals one made without."""
        cached = pc_remote.manifest(self.base, ["afk-work/modes"], self.cache)
        self.assertEqual(cached, pc_remote.manifest(self.base, ["afk-work/modes"]))
        return cached[0]

    def test_cache_gives_what_a_full_hash_gives(self):
        first = self.both()
        self.assertEqual(self.both(), first)
        self.file.write_bytes(b"three")
        self.assertNotEqual(self.both(), first)
        second = self.both()
        os.utime(self.file, (1, 1))
        self.assertEqual(self.both(), second)
        self.file.unlink()
        self.assertEqual(self.both(), {})

    def test_cache_is_used_and_rehash_ignores_it(self):
        true = self.both()
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        cache["afk-work/modes/a"][3] = "from the cache"
        self.cache.write_text(json.dumps(cache), encoding="utf-8")
        args = (self.base, ["afk-work/modes"], self.cache)
        self.assertEqual(pc_remote.manifest(*args)[0]["afk-work/modes/a"], [3, "from the cache"])
        self.assertEqual(pc_remote.manifest(*args, rehash=True)[0], true)
        self.assertEqual(pc_remote.manifest(*args)[0], true)

    def test_unreadable_cache_is_made_again(self):
        self.cache.write_text("{", encoding="utf-8")
        self.assertEqual(len(self.both()), 1)
        self.assertIn("afk-work/modes/a", json.loads(self.cache.read_text(encoding="utf-8")))

    def test_star_stays_in_one_component(self):
        self.assertTrue(pc_remote.in_scope("afk-work/packs/v1/igame/a/b", ["afk-work/packs/*/igame"]))
        self.assertFalse(pc_remote.in_scope("afk-work/packs/v1/x/igame/a", ["afk-work/packs/*/igame"]))
        self.assertFalse(pc_remote.in_scope("afk-work/packs", ["afk-work/packs/*/igame"]))


class SweepTest(unittest.TestCase):
    """sweep() on made-up files: b"full" is a file that the Mac would not send as it is."""

    INPUT = "afk-work/captures/streams/a/1_up.bin"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "root"
        self.root.mkdir()

    def put(self, rel, data=b"full", base=None):
        path = (base or self.root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def sweep(self, *roots):
        def entry(data):
            return [len(data), hashlib.sha256(data).hexdigest()]
        told = {"full": {entry(b"full")[1]: 4}, "streams": {self.INPUT: entry(b"clean")}}
        found, download = pc_remote.sweep(self.root, {"roots": [str(r) for r in roots]},
                                          gzip.compress(json.dumps(told).encode("ascii")))
        self.assertEqual(download, b"")
        self.assertEqual([n for n, _ in found.values()], [len(names) for _, names in found.values()])
        return {kind: names for kind, (_, names) in found.items() if names}

    def test_full_files_wherever_they_are(self):
        places = ["afk-work/captures/streams/a/2_dn.bin", "runs/smoke-1/notes.txt",
                  "trash/1/afk-work/captures/streams/a/1_up.bin"]
        for rel in places:
            self.put(rel)
        self.put("runs/smoke-1/same-size.txt", b"none")
        self.assertEqual(self.sweep(), {"full": places})

    def test_an_input_before_and_after_the_push(self):
        self.put(self.INPUT)
        self.assertEqual(self.sweep(), {"full": [self.INPUT]})
        self.put(self.INPUT, b"clean")
        self.assertEqual(self.sweep(), {})
        self.put(self.INPUT, b"other")
        self.assertEqual(self.sweep(), {"outside": [self.INPUT]})

    def test_streams_outside_the_inputs(self):
        self.put("runs/smoke-1/9_dn.bin", b"unknown content")
        self.put("trash/2/" + self.INPUT, b"clean")
        self.assertEqual(self.sweep(), {"outside": ["runs/smoke-1/9_dn.bin", "trash/2/" + self.INPUT]})

    def test_recorded_captures_by_name(self):
        names = ["a.pcap", "a.pcap.gz", "d.cap", "one.pcap.bak", "one.pcapng.1", "runs/x/b.pcapng", "trash/1/C.PCAP",
                 "trash/1/E.Cap", "trash/1/F.PcapNG.old"]
        for rel in (*names, "pcap", "x.cap.txt", "cap", "x.capture", "recap"):
            self.put(rel, b"recorded")
        self.assertEqual(self.sweep(), {"full": names})

    def test_a_stream_name_in_capitals(self):
        self.put("x/2_UP.BIN", b"unknown")
        self.assertEqual(self.sweep(), {"outside": ["x/2_UP.BIN"]})

    def test_an_empty_stream_is_not_counted(self):
        self.put("runs/gate-1/tmp/x/listed_dn.bin", b"")
        self.assertEqual(self.sweep(), {})
        self.put("runs/gate-1/tmp/x/listed_dn.bin", b"1")
        self.assertEqual(self.sweep(), {"outside": ["runs/gate-1/tmp/x/listed_dn.bin"]})

    def test_links_are_not_followed(self):
        outside = self.put("elsewhere/1_up.bin", base=self.tmp)
        (self.root / "1_up.bin").symlink_to(outside)
        (self.root / "folder").symlink_to(outside.parent)
        (self.root / "loop").symlink_to(self.root)
        self.assertEqual(self.sweep(), {})

    def test_archives(self):
        names = ["a.tar", "b.tgz", "c.tar.gz", "d.zip", "e.7z", "f.VHDX", "i.tar.xz", "j.tar.zst", "k.TAR.BZ2", "l.lz4",
                 "m.rar", "n.vhd", "o.wim", "runs/x/other.json.gz"]
        for rel in (*names, "runs/x/before.json.gz", "g.txt"):
            self.put(rel, b"packed")
        self.put("h.zip")
        self.assertEqual(self.sweep(), {"archives": names, "full": ["h.zip"]})

    def test_other_roots(self):
        far = self.put("far/deep/x", base=self.tmp)
        self.put("y")
        self.assertEqual(self.sweep(self.tmp / "far", self.tmp / "far" / "deep", self.root), {"full": [str(far), "y"]})
        self.assertEqual(self.sweep(self.tmp / "gone"), {"full": ["y"], "unread": [str(self.tmp / "gone")]})

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_what_cannot_be_read(self):
        folder, file = self.put("closed/1_up.bin").parent, self.put("2_up.bin")
        for path in (folder, file):
            path.chmod(0)
            self.addCleanup(path.chmod, 0o700)
        self.assertEqual(self.sweep(), {"unread": ["2_up.bin", "closed"]})

    def test_at_most_200_names(self):
        for n in range(pc_remote.SWEPT + 5):
            self.put(f"x/{n:03}")
        found, _ = pc_remote.sweep(self.root, {"roots": []}, gzip.compress(json.dumps(
            {"full": {hashlib.sha256(b"full").hexdigest(): 4}, "streams": {}}).encode("ascii")))
        self.assertEqual((found["full"][0], len(found["full"][1])), (205, 200))


class LiveTest(unittest.TestCase):
    """`live`: which files of a run are ready, and that asking changes nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "runs" / "smoke-1"
        self.folder.mkdir(parents=True)
        self.write("ticket.json", {"adopt": ["afk-work/modes/**/*.json"], "after": None, "kind": "search"})
        (self.folder / "before.json.gz").write_bytes(gzip.compress(b"{}"))
        self.me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid()), "began": time.time() - 100}
        self.write("attempt-1.json", self.me)

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value), encoding="utf-8")

    def put(self, rel, data=b"{}", old=9):
        path = self.root / "afk-work" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (time.time() - old,) * 2)
        return path

    def ask(self, have=None, limit=1000):
        """The reply, with the content of each file by its name."""
        data, download = pc_remote.live(self.root, {"name": "smoke-1", "limit": limit},
                                        gzip.compress(json.dumps(have or {}).encode("ascii")))
        rest, found = gzip.decompress(download), {}
        for rel, size, sha, mtime, stamp in data["files"]:
            found[rel], rest = rest[:size], rest[size:]
            self.assertEqual(hashlib.sha256(found[rel]).hexdigest(), sha)
            self.assertEqual(stamp, pc_remote.file_stamp(self.root / rel))
            self.assertAlmostEqual(mtime, (self.root / rel).stat().st_mtime, places=3)
        self.assertEqual(rest, b"")
        return data, found

    def test_live_what_is_ready(self):
        self.put("modes/a/ready.json", b"[1]")
        self.put("modes/known.json", b"[2]")
        self.put("modes/changed.json", b"[3]")
        for name, data, old in (("cut", b'{"a": [1, 2', 9), ("empty", b"", 9), ("young", b"{}", 0), ("bytes", b"\xff", 9)):
            self.put(f"modes/{name}.json", data, old)
        for rel in ("modes/a.txt", "held.json", "history/spool/ab-0.jsonl", "modes/keys/a.json", "modes/logs/a.json"):
            self.put(rel)
        have = {f"afk-work/modes/{n}.json": [hashlib.sha256(b"[2]").hexdigest(), None] for n in ("known", "changed")}
        data, found = self.ask(have)
        self.assertEqual(found, {"afk-work/modes/a/ready.json": b"[1]", "afk-work/modes/changed.json": b"[3]"})
        self.assertEqual({k: data[k] for k in ("state", "attempt", "exit", "left", "writing")},
                         {"state": "running", "attempt": 1, "exit": None, "left": 0, "writing": 4})

    def test_live_a_file_that_changes_while_it_is_read(self):
        path = self.put("modes/a.json", b"[1]")
        real = Path.read_bytes

        def read(this):
            data = real(this)
            if this == path:
                self.put("modes/a.json", b"[2]", 5)
            return data
        with mock.patch.object(Path, "read_bytes", read):
            data, found = self.ask()
        self.assertEqual((found, data["writing"]), ({}, 1))
        self.assertEqual(self.ask()[1], {"afk-work/modes/a.json": b"[2]"})

    def test_live_reads_no_file_again_that_was_sent(self):
        for name in "abc":
            self.put(f"modes/{name}.json")
        have = {rel: [sha, stamp] for rel, _, sha, _, stamp in self.ask()[0]["files"]}
        real, read = Path.read_bytes, []
        with mock.patch.object(Path, "read_bytes", lambda p: read.append(p.name) or real(p)):
            self.assertEqual((self.ask(have)[1], [n for n in read if n in ("a.json", "b.json", "c.json")]), ({}, []))
            self.put("modes/a.json", b"[]")  # the size of before, another time
            s = (self.root / "afk-work/modes/b.json").stat()
            new = self.put("modes/b.new", b"[]")  # the size and the time of before, another inode
            os.utime(new, ns=(s.st_mtime_ns, s.st_mtime_ns))
            os.replace(new, self.root / "afk-work/modes/b.json")
            self.put("modes/c.json", b"{}", 5)  # touched
            data, found = self.ask(have)
        self.assertEqual(found, {"afk-work/modes/a.json": b"[]", "afk-work/modes/b.json": b"[]"})
        self.assertEqual(data["known"], {"afk-work/modes/c.json": pc_remote.file_stamp(self.root / "afk-work/modes/c.json")})

    def test_live_a_run_that_ends_while_its_state_is_read(self):
        self.put("modes/a.json")
        real = pc_remote.pid_start

        def ends(pid):  # the runner writes its exit code and is gone
            self.write("attempt-1.json", {**self.me, "exit": 0, "ended": time.time()})
            return None
        with mock.patch.object(pc_remote, "pid_start", ends):
            data, _ = self.ask()
        self.assertEqual((data["state"], data["exit"]), ("ended", 0))
        self.write("attempt-1.json", {**self.me, "start": "1"})
        with mock.patch.object(pc_remote, "pid_start", real):
            self.assertEqual(self.ask()[0]["state"], "died")

    def test_live_limit(self):
        for n in range(3):
            self.put(f"modes/{n}.json", b'"%s"' % (b"x" * 98))
        for limit, sent in ((1, 1), (100, 1), (250, 2), (300, 3)):
            data, found = self.ask(limit=limit)
            self.assertEqual((len(found), data["left"]), (sent, 3 - sent))

    def test_live_writes_nothing_in_any_state(self):
        self.put("modes/a.json")
        self.put("modes/cut.json", b"{")
        gone = {**self.me, "pid": 2 ** 22 + 1, "start": "1"}
        for state, record in (("running", self.me), ("died", gone), ("stopped", {**gone, "state": "stopped"}),
                              ("ended", {**gone, "exit": 0, "ended": time.time()})):
            self.write("attempt-1.json", record)
            before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.root.rglob("*")}
            data, found = self.ask()
            self.assertEqual((data["state"], list(found), data["writing"]), (state, ["afk-work/modes/a.json"], 1))
            self.assertEqual({p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.root.rglob("*")}, before)
        (self.folder / "attempt-1.json").unlink()
        data, found = self.ask()
        self.assertEqual((data["state"], found, data["writing"]), ("queued", {}, 0))

    def test_live_of_a_closed_or_unknown_run(self):
        for word in ("fetched", "dropped"):
            (self.folder / "fetched").write_text(word + "\n", encoding="utf-8")
            with self.assertRaises(pc_remote.Refused) as e:
                self.ask()
            self.assertEqual((e.exception.code, str(e.exception)), (4, f"smoke-1 is {word}"))
        (self.folder / "ticket.json").unlink()
        with self.assertRaises(pc_remote.Refused) as e:
            self.ask()
        self.assertEqual(e.exception.code, 2)


class ClassTest(unittest.TestCase):
    def test_first_match_wins(self):
        adopt = ["afk-work*/lineup/*.json", "afk-work*/modes/**/*.json"]
        for rel, want in (("afk-work/history/spool/ab-0.jsonl", "spool"), ("afk-work/history/spool/ab.lock", "local"),
                          ("afk-work/history/SPOOL_ONLY", "local"), ("afk-work/history/outbox-x/ab-0.jsonl", "local"),
                          ("afk-work/run_cost/rates.json", "local"), ("afk-work/modes/logs/a.json", "local"),
                          ("afk-work/history/battles.db", "never"), ("afk-work/history/battles.db-wal", "never"),
                          ("afk-work/packs/v1/keys/a.json", "never"), ("afk-work-hotupdate/lineup/1.json", "adopt"),
                          ("afk-work/lineup/deep/1.json", "held"), ("afk-work/modes/1.json", "adopt"),
                          ("afk-work/modes/a/b/1.json", "adopt"), ("afk-work/modes/a.txt", "held")):
            self.assertEqual(pc_remote.classify(rel, adopt), want, rel)
        self.assertEqual(pc_remote.classify("afk-work/x/a/b", ["afk-work/x/**"]), "adopt")
        self.assertEqual(pc_remote.classify("afk-work/x", ["afk-work/x/**"]), "held")


@functools.cache
def no_namespaces():
    """Why an ordinary user of this machine cannot make a mount namespace, or None. Asked of util-linux and not of the
    launcher, so that a broken launcher fails and is not skipped."""
    program = shutil.which("unshare")
    if sys.platform != "linux" or not program:
        return "no unshare program"
    done = subprocess.run([program, "--user", "--map-root-user", "--mount", "true"], capture_output=True, text=True)
    return f"unshare: exit {done.returncode}: {done.stderr.strip()}" if done.returncode else None


class ViewTest(unittest.TestCase):
    """The launcher VIEW. Commands of the view run in `tree` with TMPDIR, and see the work folder as $WORK."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run_root, self.view, self.tree = self.root / "run", self.root / "view", self.root / "tree"
        self.work = self.run_root / "afk-work"
        for folder in (self.work / "sub", self.run_root / pc_remote.HOT, self.tree, self.root / "t"):
            folder.mkdir(parents=True)
        (self.work / "a.txt").write_text("old", encoding="utf-8")
        with contextlib.closing(sqlite3.connect(self.work / "a.sqlite")) as db:
            db.execute("create table t (x)")
            db.commit()
        self.env = {**os.environ, "WORK": str(self.view / "afk-work"), "TMPDIR": str(self.root / "t"), "LC_ALL": "C"}

    def launch(self, argv):
        return subprocess.run(argv, cwd=self.tree, env=self.env, capture_output=True, text=True, timeout=60)

    def inside(self, *command):
        if why := no_namespaces():
            self.skipTest(why)
        return self.launch(pc_remote.view_argv(self.run_root, self.view, command))

    def python(self, code, *options):
        """What `code` prints inside the view; W is the work folder there."""
        head = "import errno, os, sqlite3, sys; W = os.environ['WORK']\n"
        done = self.inside(sys.executable, *options, "-c", head + code)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout.strip()

    def refused(self, statement, *options):
        before = self.contents()
        self.assertEqual(self.python(f"try:\n    {statement}\nexcept OSError as e:\n    print(errno.errorcode[e.errno])\n"
                                     "else:\n    print('done')", *options), "EROFS")
        self.assertEqual(self.contents(), before)

    def contents(self):
        """Every path of the run root with its mode, times, and bytes or names."""
        return {str(p): (p.stat().st_mode, p.stat().st_mtime_ns, p.stat().st_ctime_ns,
                         p.read_bytes() if p.is_file() else sorted(os.listdir(p)))
                for p in [self.run_root, *self.run_root.rglob("*")]}

    def not_started(self, done, step):
        self.assertEqual((done.returncode, done.stdout), (97, ""))
        self.assertRegex(done.stderr, rf"\Aview: {step}.*\n\Z")
        self.assertFalse((self.tree / "started").exists())

    def test_a_new_file(self):
        self.refused("open(W + '/new', 'w')")

    def test_write_over_a_file(self):
        self.refused("open(W + '/a.txt', 'r+')")

    def test_append(self):
        self.refused("open(W + '/a.txt', 'a')")

    def test_rename(self):
        self.refused("os.rename(W + '/a.txt', W + '/b.txt')")

    def test_delete(self):
        self.refused("os.unlink(W + '/a.txt')")

    def test_mkdir(self):
        self.refused("os.mkdir(W + '/new')")

    def test_chmod(self):
        self.refused("os.chmod(W + '/a.txt', 0o600)")

    def test_utime(self):
        self.refused("os.utime(W + '/a.txt')")

    def test_the_hot_update_folder_too(self):
        self.refused("open(os.path.dirname(W) + '/afk-work-hotupdate/new', 'w')")

    def test_sqlite(self):
        before = self.contents()
        self.assertEqual(self.python("db = sqlite3.connect(W + '/a.sqlite')\ntry:\n    db.execute('insert into t values (1)')\n"
                                     "except sqlite3.OperationalError as e:\n    print(e.sqlite_errorname)"),
                         "SQLITE_READONLY")
        self.assertEqual(self.contents(), before)

    def test_reading(self):
        self.assertEqual(self.python("print(open(W + '/a.txt').read(), sorted(os.listdir(W)))"),
                         "old ['a.sqlite', 'a.txt', 'sub']")

    def test_tmpdir_and_the_tree_are_writable(self):
        self.python("for folder in (os.environ['TMPDIR'], '.'):\n    open(folder + '/new', 'w').write('x')")
        self.assertEqual([(self.root / name / "new").read_text(encoding="utf-8") for name in ("t", "tree")], ["x", "x"])

    def test_a_shell(self):
        before = self.contents()
        done = self.inside("sh", "-c", 'echo x > "$WORK/new"')
        self.assertNotIn(done.returncode, (0, 97))
        self.assertIn("Read-only file system", done.stderr)
        self.assertEqual(self.contents(), before)

    def test_an_isolated_python(self):
        self.refused("open(W + '/new', 'w')", "-I")

    def test_children_of_the_command(self):
        """A shell and an isolated python that a process in the view starts: the mounts go down to them."""
        before = self.contents()
        out = self.python("import subprocess\n"
                          "code = 'import sys; open(sys.argv[1], \"w\")'\n"
                          "for argv in (['sh', '-c', 'echo x > \"$WORK/new\"'], [sys.executable, '-I', '-c', code, W + '/new']):\n"
                          "    done = subprocess.run(argv, capture_output=True, text=True)\n"
                          "    print(done.returncode != 0, 'Read-only file system' in done.stderr)")
        self.assertEqual(out.splitlines(), ["True True", "True True"])
        self.assertEqual(self.contents(), before)

    def test_the_user_is_the_same(self):
        self.assertEqual(self.python("print(os.getuid(), os.geteuid(), os.getgid(), os.getegid())"),
                         f"{os.getuid()} {os.geteuid()} {os.getgid()} {os.getegid()}")

    def test_a_folder_that_does_not_exist(self):
        (self.run_root / pc_remote.HOT).rmdir()
        self.assertEqual(self.python("print(os.listdir(os.path.dirname(W)))"), "['afk-work']")

    def test_a_folder_that_is_a_link(self):
        self.work.rename(self.root / "elsewhere")
        self.work.symlink_to(self.root / "elsewhere")
        self.not_started(self.inside("touch", "started"), "folders: .* is a link")

    def test_a_folder_that_holds_a_mount(self):
        """The mount is the one that a view around this one makes, in a folder whose name needs an escape."""
        outer = self.work / "sub" / "a b"
        inner = pc_remote.view_argv(self.run_root, self.view, ["touch", "started"])
        source = self.root / "other"
        (source / "afk-work").mkdir(parents=True)
        if why := no_namespaces():
            self.skipTest(why)
        self.not_started(self.launch(pc_remote.view_argv(source, outer, inner)), "folders: .* holds a mount")

    def test_a_view_that_exists(self):
        """It is refused and stays: the launcher removes only what it made."""
        self.view.mkdir()
        self.not_started(self.inside("touch", "started"), "view folder: ")
        self.assertTrue(self.view.is_dir())

    def test_root(self):
        """Root keeps its rights through the start of the command and could mount the folders writable again."""
        if why := no_namespaces():
            self.skipTest(why)
        argv = pc_remote.view_argv(self.run_root, self.view, ["touch", "started"])
        self.not_started(self.launch(["unshare", "--user", "--map-root-user", *argv]), "user: ")
        self.assertFalse(self.view.exists())

    def test_no_folder_at_all(self):
        self.run_root = self.root / "no-such-root"
        self.not_started(self.inside("touch", "started"), "folders: ")
        self.assertFalse(self.view.exists())

    def test_the_view_folder_itself(self):
        code = ("view = os.path.dirname(W)\n"
                "for act in (lambda: open(view + '/new', 'w'), lambda: os.rename(W, view + '/other'),\n"
                "            lambda: os.rename(view, view + '2')):\n"
                "    try:\n        act()\n        print('done')\n"
                "    except OSError as e:\n        print(errno.errorcode[e.errno])")
        got = self.python(code).split()
        self.assertEqual((got[0], got[2]), ("EROFS", "EBUSY"))
        self.assertIn(got[1], ("EROFS", "EBUSY"))
        self.assertEqual(sorted(p.name for p in self.view.iterdir()), ["afk-work", "afk-work-hotupdate"])

    def test_signals_that_python_ignores(self):
        done = self.inside("grep", "SigIgn", "/proc/self/status")
        ignored = int(done.stdout.split()[1], 16)
        self.assertEqual([s.name for s in (signal.SIGPIPE, signal.SIGXFSZ) if ignored >> (s - 1) & 1], [])

    UNDO = """
import ctypes
libc = ctypes.CDLL(None, use_errno=True)
def answer(failed):
    print(errno.errorcode[ctypes.get_errno()] if failed else 'done')
for place in (W, os.path.dirname(W)):
    kept = os.statvfs(place).f_flag & 14
    answer(libc.mount(None, place.encode(), None, ctypes.c_ulong(32 | 4096 | kept), None))
    answer(libc.umount2(place.encode(), 2))
try:
    open(W + '/new', 'w')
    print('done')
except OSError as e:
    print(errno.errorcode[e.errno])
"""

    def test_the_command_cannot_undo_the_view(self):
        """Asked of the kernel: the mount program would refuse an ordinary user by itself."""
        before = self.contents()
        self.assertEqual(self.python(self.UNDO).split(), ["EPERM"] * 4 + ["EROFS"])
        self.assertEqual(self.contents(), before)

    def test_a_second_namespace_cannot_undo_the_view(self):
        """Root of a namespace of its own may mount, but not change the mounts that it was given."""
        before = self.contents()
        done = self.inside("unshare", "--user", "--map-root-user", "--mount", sys.executable, "-c",
                           "import errno, os; W = os.environ['WORK']\n" + self.UNDO)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.split(), ["EPERM", "EINVAL"] * 2 + ["EROFS"])
        self.assertEqual(self.contents(), before)

    def test_no_mount_from_outside_comes_in(self):
        """A mount made later below the real folder would be writable in the view. So no mount in the view may be tied to
        one outside, even where those are shared, as systemd makes them."""
        if why := no_namespaces():
            self.skipTest(why)
        argv = pc_remote.view_argv(self.run_root, self.view, ["cat", "/proc/self/mountinfo"])
        done = self.launch(["unshare", "--user", "--map-current-user", "--mount", "--propagation", "shared", *argv])
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = done.stdout.splitlines()
        self.assertTrue(any(str(self.view) in line for line in lines))
        self.assertEqual([line for line in lines if "shared:" in line or "master:" in line], [])

    def broken(self, head=""):
        """The launcher with its read-only remount left out, and `head` before it."""
        text, n = re.subn(r"mount\(None, place, .*", "pass", pc_remote.VIEW)
        self.assertEqual(n, 1)
        if why := no_namespaces():
            self.skipTest(why)
        argv = pc_remote.view_argv(self.run_root, self.view, ["touch", "started"])
        argv[argv.index(pc_remote.VIEW)] = head + text
        self.not_started(self.launch(argv), "check .*")
        self.assertFalse(self.view.exists())
        self.assertEqual(sorted(os.listdir(self.work)), ["a.sqlite", "a.txt", "sub"])

    def test_the_check_asks_the_mount(self):
        before = self.contents()
        self.broken()
        self.assertEqual(self.contents(), before)

    def test_the_check_writes(self):
        """The mount says that it is read-only and is not."""
        self.broken("import os, types\nreal = os.statvfs\n"
                    "os.statvfs = lambda p: types.SimpleNamespace(f_flag=real(p).f_flag | 1)\n")

    def test_nothing_is_left(self):
        def mounts():
            return Path("/proc/self/mountinfo").read_text(encoding="utf-8")
        before = self.contents()
        code = "print(sum(os.environ['WORK'].rpartition('/')[0] in line for line in open('/proc/self/mountinfo')))"
        self.assertEqual(self.python(code), "3")  # the view folder and the two in it
        self.assertEqual(self.contents(), before)
        self.assertNotIn(str(self.view), mounts())
        self.assertEqual([list(p.iterdir()) for p in sorted(self.view.iterdir())], [[], []])

    def test_a_command_that_ends_by_a_signal_or_a_code(self):
        self.assertEqual(self.inside("sh", "-c", "kill -TERM $$").returncode, -signal.SIGTERM)
        self.view = self.root / "view2"
        self.assertEqual(self.inside("sh", "-c", "exit 5").returncode, 5)

    def test_a_command_that_does_not_exist(self):
        self.not_started(self.inside("no-such-program"), "command: ")
        self.assertFalse(self.view.exists())

    def test_another_platform(self):
        """macOS itself, or a Linux python that is told it runs there."""
        argv = pc_remote.view_argv(self.run_root, self.view, ["touch", "started"])
        argv[argv.index(pc_remote.VIEW)] = "import sys; sys.platform = 'darwin'\n" + pc_remote.VIEW
        self.not_started(self.launch(argv), "platform: ")
        self.assertFalse(self.view.exists())


if __name__ == "__main__":
    unittest.main()
