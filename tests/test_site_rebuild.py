"""scripts/site_rebuild.py: steps 1 to 5 of the site build in a copy (WEB-1). Made-up folders and rows only; the
documented children never run, and only the signal tests start processes (their own)."""
import ast
import contextlib
import hashlib
import io
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import site_rebuild  # noqa: E402
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)

TABLES = ("stages", "enemies", "heroes", "account")
READY = "rebuild-ready"  # the name is fixed: the swap by hand looks for it
FORBIDDEN = {"rename", "renames", "replace", "move", "rmtree", "unlink", "remove", "rmdir", "removedirs"}
COMMANDS = {"mv", "rm", "rmdir", "unlink"}


def moves_or_deletes(source):
    """What in Python source text could move or delete a file: a forbidden name used as an attribute, imported or given to
    `getattr` as a string, and a call whose command starts with one of COMMANDS."""
    found = set()
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Attribute):
            found |= {n.attr} & FORBIDDEN
        elif isinstance(n, ast.ImportFrom):
            found |= {a.name for a in n.names} & FORBIDDEN
        elif isinstance(n, ast.Call):
            if getattr(n.func, "id", None) == "getattr":
                found |= {a.value for a in n.args if isinstance(a, ast.Constant)} & FORBIDDEN
            for arg in [*n.args[:1], *(k.value for k in n.keywords if k.arg == "args")]:
                first = arg.elts[0] if isinstance(arg, (ast.List, ast.Tuple)) and arg.elts else arg
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    found |= {os.path.basename(w) for w in first.value.split()[:1]} & COMMANDS
    return found


class Fake(site_rebuild.Outside):
    """The real file work, on temporary folders; the child processes are only recorded. `on` maps a word of a child's
    command to its exit code or to a function that acts as the child and returns one."""

    def __init__(self, on=None):
        self.calls, self.envs, self.cwds, self.on = [], [], [], on or {}

    def run(self, argv, cwd, env):
        self.calls.append([str(a) for a in argv])
        self.envs.append(env)
        self.cwds.append(cwd)
        for word, act in self.on.items():
            if word in self.calls[-1]:
                return act() if callable(act) else act
        return 0


class SiteRebuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.work, self.copy = self.base / "work", self.base / "copy"
        self.web = self.work / "web"
        (self.web / "cards").mkdir(parents=True)
        self.captures = self.base / "capture-1"
        self.captures.mkdir()
        self.db = sqlite3.connect(self.web / "site.db")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        for t in TABLES:
            self.db.execute(f"CREATE TABLE {t} (id INTEGER)")
            self.db.execute(f"INSERT INTO {t} VALUES (1)")
        self.db.commit()
        for name, text in {"mode_starts.json": "old", "battle_facts.json": "facts", "serve-site.json": "{}",
                           "serve-site.log": "log", "cards/a.json": "card"}.items():
            (self.web / name).write_text(text, encoding="utf-8")
        self.register(self.work)

    def register(self, work, name="tester"):
        """A made-up account in the registry of a made-up work folder."""
        (work / "keys").mkdir(parents=True, exist_ok=True)
        (work / "keys" / f"{name}.uid").write_text("1", encoding="utf-8")

    def rebuild(self, ops, env=None, acct="tester", **kw):
        out = io.StringIO()
        code = site_rebuild.rebuild([self.captures], acct, copy=self.copy, ops=ops, work=self.work, env=env or {},
                                    out=out, **kw)
        return code, out.getvalue()

    def test_the_children_are_the_four_documented_commands_in_order(self):
        ops = Fake()
        code, out = self.rebuild(ops)
        self.assertEqual(code, 0, out)
        py = sys.executable
        self.assertEqual(ops.calls, [
            [py, "-m", "tools.web", "build", "--rebuild", "--dir", str(self.copy)],
            [py, "-m", "tools.web", "account", str(self.captures), "--acct=tester", "--dir", str(self.copy)],
            [py, "-m", "tools.card_tables", "--check"],
            [py, "-m", "tools.starts"]])
        self.assertFalse({"--part", "--limit"} & {a for c in ops.calls for a in c})
        for word in ("swap", "site_restart.py --force", "cards", "check"):
            self.assertIn(word, out.splitlines()[-1])

    def test_the_copy_holds_the_newest_row_and_the_live_folder_is_unchanged(self):
        def sums():  # without `-shm`: SQLite's lock index, not data, in which every reader marks its place
            return {p.relative_to(self.web).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in self.web.rglob("*") if p.is_file() and not p.name.endswith("-shm")}
        self.db.execute("INSERT INTO stages VALUES (77)")
        self.db.commit()  # in the write-ahead log only: this connection stays open
        self.assertGreater((self.web / "site.db-wal").stat().st_size, 0)
        before = sums()
        code, out = self.rebuild(Fake())
        self.assertEqual(code, 0, out)
        self.assertEqual(sums(), before)
        names = {p.relative_to(self.copy).as_posix() for p in self.copy.rglob("*") if p.is_file()}
        self.assertFalse(names & {"serve-site.json", "serve-site.log"})
        self.assertLessEqual({"site.db", "cards/a.json", "mode_starts.json", "battle_facts.json"}, names)
        with contextlib.closing(sqlite3.connect(self.copy / "site.db")) as db:
            self.assertEqual(db.execute("SELECT id FROM stages ORDER BY id").fetchall(), [(1,), (77,)])

    def test_a_closed_database_is_copied_too(self):
        self.db.close()  # the last connection removes the write-ahead log
        self.assertFalse((self.web / "site.db-wal").exists())
        code, out = self.rebuild(Fake())
        self.assertEqual(code, 0, out)

    def test_a_failed_build_stops_there_and_names_the_step(self):
        ops = Fake({"build": 2})
        code, out = self.rebuild(ops)
        self.assertEqual(code, 1)
        self.assertIn("step 2", out.splitlines()[-1])
        self.assertEqual(len(ops.calls), 1)
        self.assertTrue((self.copy / "site.db").is_file())

    def test_accounts_exit_3_is_written_with_a_remark(self):
        ops = Fake({"account": 3})
        code, out = self.rebuild(ops)
        self.assertEqual((code, len(ops.calls)), (0, 4), out)
        self.assertIn("remark", out)

    def test_refusals_exit_2_before_any_work(self):
        inside = ROOT / "no-such-copy"
        for copy in (inside, site_rebuild.paths.main_checkout() / "no-such-copy", self.web / "next"):
            ops = Fake()
            with self.subTest(copy=copy.name):
                self.assertEqual(site_rebuild.rebuild([self.captures], "tester", copy=copy, ops=ops, work=self.work, env={},
                                                      out=io.StringIO()), 2)
                self.assertEqual(ops.calls, [])
                self.assertFalse(copy.exists())
        self.copy.mkdir()
        ops = Fake()
        self.assertEqual(self.rebuild(ops)[0], 2)
        self.assertEqual((ops.calls, list(self.copy.iterdir())), ([], []))

    def test_no_live_database_or_no_capture_folder_exits_2(self):
        ops = Fake()
        self.captures.rmdir()
        self.assertEqual(self.rebuild(ops)[0], 2)
        self.captures.mkdir()
        self.work = self.base / "empty"
        self.assertEqual(self.rebuild(ops)[0], 2)
        self.assertEqual(ops.calls, [])
        self.assertFalse(self.copy.exists())

    def test_the_copy_gets_the_new_starts_and_battle_facts_may_be_missing(self):
        (self.web / "battle_facts.json").unlink()

        def starts():
            (self.web / "mode_starts.json").write_text("new", encoding="utf-8")
            return 0
        code, out = self.rebuild(Fake({"tools.starts": starts}))
        self.assertEqual(code, 0, out)
        self.assertEqual((self.copy / "mode_starts.json").read_text(encoding="utf-8"), "new")

    def test_the_starts_come_from_the_work_folder_that_is_set(self):
        other = self.base / "other"
        (other / "web").mkdir(parents=True)
        (other / "web" / "mode_starts.json").write_text("other", encoding="utf-8")
        self.register(other)
        code, out = self.rebuild(Fake(), env={"GAMELAB_WORK_DIR": str(other)})
        self.assertEqual(code, 0, out)
        self.assertEqual((self.copy / "mode_starts.json").read_text(encoding="utf-8"), "other")

    def test_a_copy_without_stages_exits_1(self):
        self.db.execute("DELETE FROM stages")
        self.db.commit()
        ops = Fake()
        code, out = self.rebuild(ops)
        self.assertEqual(code, 1)
        self.assertIn("stages", out.splitlines()[-1])
        self.assertEqual(len(ops.calls), 2)

    def test_only_card_tables_gets_the_hot_update_folder_and_never_over_a_set_one(self):
        hot = self.base / "afk-work-hotupdate"
        hot.mkdir()
        self.register(hot)
        ops = Fake()
        self.rebuild(ops)
        self.assertEqual([e.get("GAMELAB_WORK_DIR") for e in ops.envs], [None, None, str(hot), None])
        self.copy = self.base / "copy-2"
        ops = Fake()
        self.rebuild(ops, env={"GAMELAB_WORK_DIR": str(self.work)})
        self.assertEqual({e["GAMELAB_WORK_DIR"] for e in ops.envs}, {str(self.work)})

    def test_dry_run_runs_nothing(self):
        ops = Fake()
        code, out = self.rebuild(ops, dry_run=True)
        self.assertEqual((code, ops.calls, os.path.lexists(self.copy)), (0, [], False))
        self.assertIn("tools.starts", out)

    def test_the_script_calls_nothing_that_moves_or_deletes(self):
        source = Path(site_rebuild.__file__).read_text(encoding="utf-8")
        self.assertIn(".backup(", source)
        self.assertEqual(moves_or_deletes(source), set())

    def test_the_check_for_moves_and_deletes_sees_each_bad_form(self):
        for bad in ("os.rename(a, b)", "p.replace(q)", "shutil.move(a, b)", "shutil.rmtree(a)", "p.unlink()", "os.remove(a)",
                    "p.rmdir()", "from os import remove as r", "getattr(os, 'remove')(a)", "f = os.remove",
                    "subprocess.run(['mv', a, b])", "subprocess.Popen(('/bin/rm', a))", "subprocess.run(args=['rm', a])",
                    "os.system('rm -r x')", "ops.run(['rm', a], cwd, env)"):
            with self.subTest(bad=bad):
                self.assertTrue(moves_or_deletes(bad))
        self.assertEqual(moves_or_deletes("subprocess.run([sys.executable, '-m', 'x']); shutil.copyfile(a, b)"), set())

    def refused(self, copy):
        ops, out = Fake(), io.StringIO()
        before = sorted(self.web.rglob("*"))
        code = site_rebuild.rebuild([self.captures], "tester", copy=copy, ops=ops, work=self.work, env={}, out=out)
        self.assertEqual((code, ops.calls), (2, []), out.getvalue())
        self.assertEqual(sorted(self.web.rglob("*")), before)

    def test_a_copy_in_the_live_folder_in_other_letters_is_refused(self):
        if not (self.work / "WEB").exists():
            self.skipTest("the temporary file system is case-sensitive")
        for copy in (self.work / "WEB" / "next", self.work / "WEB" / "cards" / "next", self.work / "WEB" / "new" / "next"):
            with self.subTest(copy=copy.relative_to(self.work)):
                self.refused(copy)

    def test_a_copy_in_the_live_folder_through_a_link_is_refused(self):
        for name, target in {"to-web": self.web, "to-cards": self.web / "cards"}.items():
            (self.base / name).symlink_to(target, target_is_directory=True)
            with self.subTest(link=name):
                self.refused(self.base / name / "next")

    def test_a_closed_database_leaves_at_most_the_two_files_that_the_last_line_names(self):
        self.db.close()
        before = {p.name for p in self.web.iterdir()}
        code, out = self.rebuild(Fake())
        self.assertEqual(code, 0, out)
        after = {p.name for p in self.web.iterdir()}
        self.assertLessEqual(before, after)
        self.assertLessEqual(after - before, {"site.db-wal", "site.db-shm"})
        for text in (out.splitlines()[-1], " ".join(site_rebuild.__doc__.split())):
            self.assertRegex(text, r"SQLite may leave `site\.db-wal` and `site\.db-shm` in the live folder")

    def test_the_live_database_is_opened_read_only(self):
        real, live = sqlite3.connect, []

        def connect(*args, **kw):
            db = real(*args, **kw)
            if Path(db.execute("PRAGMA database_list").fetchone()[2]).resolve() == self.web / "site.db":
                live.append(db)
                with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):  # BEGIN IMMEDIATE does not fail here:
                    db.execute("CREATE TABLE probe (id INTEGER)")  # SQLite makes it a read transaction
            return db
        with mock.patch.object(sqlite3, "connect", connect):
            code, out = self.rebuild(Fake())
        self.assertEqual(code, 0, out)
        self.assertEqual(len(live), 1)

    def test_a_path_with_uri_characters_is_opened_as_it_is(self):
        self.db.close()
        odd = self.base / "a?b#c%41 d"
        self.work.rename(odd)
        self.work, self.copy = odd, odd / "next?x#y%41 z"
        code, out = self.rebuild(Fake())
        self.assertEqual(code, 0, out)
        self.assertTrue((self.copy / "site.db").is_file())

    def test_any_other_exit_code_stops_at_its_step(self):
        words = {2: "build", 3: "account", 4: "tools.card_tables", 5: "tools.starts"}
        for step, word in words.items():
            for exit_code in (1, 3, -15):
                if (step, exit_code) == (3, 3):
                    continue  # written, with a remark
                with self.subTest(step=step, exit_code=exit_code):
                    self.copy = self.base / f"copy-{step}-{exit_code}"
                    ops = Fake({word: exit_code})
                    code, out = self.rebuild(ops)
                    self.assertEqual((code, len(ops.calls)), (1, step - 1), out)
                    self.assertIn(f"step {step} failed: exit code {exit_code};", out.splitlines()[-1])
                    self.assertFalse((self.copy / READY).exists())

    def test_the_children_run_in_the_repository_with_absolute_paths(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        ops = Fake()
        code = site_rebuild.rebuild(["capture-1"], "tester", copy="copy", ops=ops, work="work", env={}, out=io.StringIO())
        self.assertEqual(code, 0)
        self.assertEqual([Path(c) for c in ops.cwds], [ROOT] * 4)
        self.assertEqual(ops.calls[0][-1], str(self.copy))
        self.assertEqual(ops.calls[1][4], str(self.captures))

    def test_only_the_running_sites_files_stay_behind(self):
        (self.web / "site.db.bak").write_text("bak", encoding="utf-8")
        (self.web / "cards" / "serve-site.json").write_text("{}", encoding="utf-8")
        self.assertTrue((self.web / "site.db-wal").exists() and (self.web / "site.db-shm").exists())
        seen = set()

        def build():  # listed here: the script's own row count may make the two side files later
            seen.update(p.relative_to(self.copy).as_posix() for p in self.copy.rglob("*") if p.is_file())
            return 0
        code, out = self.rebuild(Fake({"build": build}))
        self.assertEqual(code, 0, out)
        self.assertEqual(seen, {"site.db", "site.db.bak", "mode_starts.json", "battle_facts.json", "cards/a.json",
                                "cards/serve-site.json"})

    def test_battle_facts_are_copied_again_after_the_last_step(self):
        def starts():
            (self.web / "battle_facts.json").write_text("new facts", encoding="utf-8")
            return 0
        code, out = self.rebuild(Fake({"tools.starts": starts}))
        self.assertEqual(code, 0, out)
        self.assertEqual((self.copy / "battle_facts.json").read_text(encoding="utf-8"), "new facts")

    def test_the_row_counts_claim_only_that_the_copy_is_not_empty(self):
        out = self.rebuild(Fake())[1]
        self.assertIn("the copy is not empty", out)
        self.assertIn("the proof of the build is the exit codes of the steps", out)

    def test_the_work_folder_that_is_set_is_the_same_for_the_script_and_every_child(self):
        other = self.base / "other"
        (other / "web").mkdir(parents=True)
        (other / "web" / "mode_starts.json").write_text("other", encoding="utf-8")
        self.register(other)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        with mock.patch.dict(os.environ, HOME=str(self.base)):
            for i, value in enumerate(("other", "~/other", str(other))):
                with self.subTest(value=value):
                    self.copy = self.base / f"copy-{i}"
                    ops = Fake()
                    code, out = self.rebuild(ops, env={"GAMELAB_WORK_DIR": value})
                    self.assertEqual(code, 0, out)
                    self.assertEqual([e["GAMELAB_WORK_DIR"] for e in ops.envs], [str(other)] * 4)
                    self.assertEqual((self.copy / "mode_starts.json").read_text(encoding="utf-8"), "other")

    def test_an_empty_work_folder_variable_counts_as_unset(self):
        hot = self.base / "afk-work-hotupdate"
        hot.mkdir()
        self.register(hot)
        ops = Fake()
        code, out = self.rebuild(ops, env={"GAMELAB_WORK_DIR": ""})
        self.assertEqual(code, 0, out)
        self.assertEqual([e.get("GAMELAB_WORK_DIR") for e in ops.envs], [None, None, str(hot), None])
        self.assertEqual((self.copy / "mode_starts.json").read_text(encoding="utf-8"), "old")

    # Signals. A step is the one that was running; the exit code is 128 + the signal, as a shell reports it.
    CHILD = """
        import os, signal, subprocess, sys, time
        signal.signal(signal.SIGINT, signal.SIG_DFL)  # die without a traceback
        if sys.argv[1:]:
            print("ready", os.getppid(), os.getpid(), flush=True)
            time.sleep(25)
        else:
            subprocess.run([sys.executable, __file__, "grandchild"])
        """
    DRIVER = """
        import signal, sys
        for s in (signal.SIGHUP, signal.SIGQUIT):
            signal.signal(s, signal.SIG_DFL)  # also when the tests run under nohup or in the background
        sys.path.insert(0, sys.argv[1])
        import site_rebuild
        site_rebuild.GRACE = float(sys.argv[6])

        class Ops(site_rebuild.Outside):
            def run(self, argv, cwd, env):
                return super().run([sys.executable, sys.argv[2]], cwd, env)
        sys.exit(site_rebuild.rebuild([sys.argv[3]], "tester", copy=sys.argv[4], work=sys.argv[5], ops=Ops()))
        """

    def signalled(self, sig, copy, source, grace=5):
        """Run the script in a process of its own with `source` as its child, send it `sig` when the child says ready, and
        return (exit code, output after that line, seconds until every process that holds the output ended)."""
        child, driver = self.base / "child.py", self.base / "driver.py"
        child.write_text(textwrap.dedent(source), encoding="utf-8")
        driver.write_text(textwrap.dedent(self.DRIVER), encoding="utf-8")
        # unbuffered, so that communicate() gets what readline() has not taken
        p = subprocess.Popen([sys.executable, str(driver), str(ROOT / "scripts"), str(child), str(self.captures),
                              str(copy), str(self.work), str(grace)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             bufsize=0)
        pids, seen = [], b""
        try:
            for line in iter(p.stdout.readline, b""):
                seen += line
                if line.startswith(b"ready"):
                    pids = [int(w) for w in line.split()[1:]]
                    break
            self.assertEqual(len(pids), 2, seen)
            began = time.monotonic()
            p.send_signal(sig)
            out = p.communicate(timeout=10)[0].decode()  # the pipe closes when the last process that holds it ends
            pids = []
        finally:
            for pid in pids:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            p.kill()
            p.wait()
            p.stdout.close()
        return p.returncode, out, time.monotonic() - began

    def test_a_signal_ends_the_child_and_its_children_and_names_the_step(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
            with self.subTest(signal=sig.name):
                copy = self.base / f"copy-{sig.name}"
                code, out, seconds = self.signalled(sig, copy, self.CHILD)
                self.assertEqual(code, 128 + sig, out)
                self.assertLess(seconds, 4, "the signal itself must reach the child's children, not the kill after 5 s")
                self.assertNotIn("Traceback", out)
                self.assertEqual(len(out.splitlines()), 1, out)
                for word in (sig.name, "step 2", str(copy)):
                    self.assertIn(word, out)
                self.assertFalse((copy / READY).exists())

    def test_a_child_that_ignores_the_signal_is_killed_after_the_grace_time(self):
        code, out, seconds = self.signalled(signal.SIGTERM, self.copy, """
            import os, signal, time
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            print("ready", os.getpid(), os.getpid(), flush=True)
            time.sleep(25)
            """, grace=0.5)
        self.assertEqual(code, 143, out)
        self.assertIn("stopped by SIGTERM in step 2", out)
        self.assertGreaterEqual(seconds, 0.5)

    def test_a_grandchild_that_ignores_the_signal_is_killed_after_the_grace_time(self):
        code, out, seconds = self.signalled(signal.SIGTERM, self.copy, """
            import os, signal, subprocess, sys, time
            if sys.argv[1:]:
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                print("ready", os.getppid(), os.getpid(), flush=True)
                time.sleep(25)
            else:
                subprocess.run([sys.executable, __file__, "grandchild"])
            """, grace=0.5)
        self.assertEqual(code, 143, out)
        self.assertIn("stopped by SIGTERM in step 2", out)
        self.assertGreaterEqual(seconds, 0.5)

    def test_a_child_that_cleans_up_within_the_grace_time_is_not_killed(self):
        code, out, _ = self.signalled(signal.SIGTERM, self.copy, """
            import os, signal, sys, time
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})  # no handler: its print could interrupt the one of "ready"
            print("ready", os.getpid(), os.getpid(), flush=True)
            signal.sigwait({signal.SIGTERM})
            time.sleep(1.5)  # longer than one wait of the script
            print("cleaned", flush=True)
            sys.exit(1)
            """)
        self.assertEqual((code, out.splitlines()[0]), (143, "cleaned"), out)

    def test_a_signal_that_comes_while_the_child_starts_reaches_it(self):
        real = subprocess.Popen

        def popen(*args, **kw):
            child = real(*args, **kw)
            os.kill(os.getpid(), signal.SIGTERM)  # handled before `Outside.child` is set
            return child
        ops = site_rebuild.Outside()
        with ops.signals(), mock.patch.object(site_rebuild.subprocess, "Popen", popen):
            code = ops.run([sys.executable, "-c", "import time; time.sleep(8)"], self.base, dict(os.environ))
        self.assertEqual((ops.stopped, code), (signal.SIGTERM, -signal.SIGTERM))  # its own signal, not a later SIGKILL

    def test_a_signal_stops_the_script_also_when_no_child_runs_or_the_child_ends_well(self):
        def hit(result=0):
            os.kill(os.getpid(), signal.SIGTERM)
            return result

        class HitCopy(Fake):
            def copy_db(self, src, dst):
                super().copy_db(src, dst)
                hit()

        class HitLastCopy(Fake):
            def copy_file(self, src, dst):
                super().copy_file(src, dst)
                hit()
        cases = ((HitCopy(), 1, 0), (Fake({"build": hit}), 2, 1), (Fake({"account": hit}), 3, 2),
                 (Fake({"tools.card_tables": hit}), 4, 3), (Fake({"tools.starts": hit}), 5, 4), (HitLastCopy(), 5, 4))
        (self.web / READY).touch()  # from the swap before
        for ops, step, calls in cases:
            with self.subTest(step=step, ops=type(ops).__name__):
                self.copy = self.base / f"copy-{step}-{type(ops).__name__}"
                before = signal.getsignal(signal.SIGTERM)
                self.addCleanup(signal.signal, signal.SIGTERM, before)
                if before == signal.SIG_DFL and not hasattr(ops, "signals"):
                    self.fail("the script does not handle SIGTERM")  # else the signal would end the test run
                code, out = self.rebuild(ops)
                self.assertEqual((code, len(ops.calls)), (143, calls), out)
                self.assertIn(f"step {step}", out.splitlines()[-1])
                self.assertFalse((self.copy / READY).exists())
                self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_a_signal_during_the_folder_copy_stops_after_that_file(self):
        real, copied = site_rebuild.shutil.copy2, []

        def copy2(src, dst, **kw):
            copied.append(src)
            os.kill(os.getpid(), signal.SIGTERM)
            return real(src, dst, **kw)
        ops = Fake()
        with mock.patch.object(site_rebuild.shutil, "copy2", copy2):
            code, out = self.rebuild(ops)
        self.assertEqual((code, len(copied), ops.calls), (143, 1, []), out)
        self.assertIn("step 1", out.splitlines()[-1])

    def test_an_ignored_hangup_or_quit_stays_ignored(self):
        for sig in (signal.SIGHUP, signal.SIGQUIT):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
            for before, kept in ((signal.SIG_IGN, True), (signal.SIG_DFL, False)):
                with self.subTest(signal=sig.name, before=before):
                    self.copy = self.base / f"copy-{sig.name}-{kept}"
                    signal.signal(sig, before)
                    during = []
                    self.rebuild(Fake({"build": lambda: during.append(signal.getsignal(sig)) or 0}))
                    self.assertEqual(during[0] == before, kept)
                    self.assertEqual(signal.getsignal(sig), before)

    # The ready file: only it tells a finished copy from a stopped one.
    def test_a_finished_run_marks_the_copy_ready_as_its_last_act(self):
        early = []

        class Watch(Fake):
            def copy_file(self, src, dst):
                early.append((dst.parent / READY).exists())
                super().copy_file(src, dst)
        code, out = self.rebuild(Watch())
        self.assertEqual((code, early), (0, [False, False]), out)
        self.assertTrue((self.copy / READY).is_file())
        self.assertIn(READY, out.splitlines()[-1])
        self.assertFalse((self.web / READY).exists())

    def test_a_copy_that_cannot_be_marked_is_a_failed_step(self):
        class Full(Fake):
            def mark_ready(self, path):
                raise OSError("no space")
        code, out = self.rebuild(Full())
        self.assertEqual(code, 1, out)
        self.assertIn("step 5 failed", out.splitlines()[-1])

    def test_a_signal_after_the_mark_does_not_call_a_ready_copy_stopped(self):
        class HitMark(Fake):
            def mark_ready(self, path):
                super().mark_ready(path)
                os.kill(os.getpid(), signal.SIGTERM)
        code, out = self.rebuild(HitMark())
        self.assertEqual(code, 0, out)
        self.assertTrue((self.copy / READY).is_file())

    def test_the_swap_step_of_the_readme_asks_for_the_ready_file(self):
        text = (ROOT / "docs" / "web" / "README.md").read_text(encoding="utf-8")
        swap = [line for line in text.splitlines() if "wap the two folders" in line]
        self.assertEqual(len(swap), 1)
        self.assertIn(f"`{READY}`", swap[0])

    # The account name is checked before any work.
    def test_a_name_that_is_empty_or_looks_like_an_option_is_refused(self):
        for acct in ("", "-x", "--dir"):
            ops = Fake()
            with self.subTest(acct=acct):
                code, out = self.rebuild(ops, acct=acct)
                self.assertEqual((code, ops.calls, self.copy.exists()), (2, [], False), out)
                self.assertIn("--acct", out)

    def test_an_unregistered_name_is_refused(self):
        ops = Fake()
        code, out = self.rebuild(ops, acct="other")
        self.assertEqual((code, ops.calls, self.copy.exists()), (2, [], False), out)
        self.assertIn("unknown account 'other'", out)

    def test_the_registry_is_the_one_that_the_account_step_reads(self):
        """The set work folder, else the hot-update folder when there is one, else the main work folder."""
        hot, other = self.base / "afk-work-hotupdate", self.base / "other"
        self.register(hot, "hotname")
        self.register(other, "othername")
        (other / "web").mkdir()
        (other / "web" / "mode_starts.json").write_text("other", encoding="utf-8")
        for env, good in (({}, "hotname"), ({"GAMELAB_WORK_DIR": str(other)}, "othername")):
            for acct in ("tester", "hotname", "othername"):
                with self.subTest(env=env, acct=acct):
                    self.copy = self.base / f"copy-{len(env)}-{acct}"
                    self.assertEqual(self.rebuild(Fake(), env=env, acct=acct)[0], 0 if acct == good else 2)

    def test_a_broken_registry_is_a_refusal_that_shows_no_content(self):
        (self.work / "keys" / "tester.uid").write_text("not a number", encoding="utf-8")
        ops = Fake()
        code, out = self.rebuild(ops)
        self.assertEqual((code, ops.calls, self.copy.exists()), (2, [], False), out)
        self.assertIn("tester.uid", out)
        self.assertNotIn("not a number", out)

    # Each refusal of a place on its own.
    def test_a_copy_in_another_source_tree_is_refused(self):
        tree = self.base / "other-tree"
        tree.mkdir()
        (tree / site_rebuild.paths.MARKER).touch()
        self.refused(tree / "next")
        self.assertFalse((tree / "next").exists())

    def test_a_copy_in_a_checkout_without_its_marker_is_refused(self):
        own, main = self.base / "own", self.base / "main"
        own.mkdir()
        main.mkdir()
        with mock.patch.object(site_rebuild, "ROOT", own), \
                mock.patch.object(site_rebuild.paths, "main_checkout", lambda: main):
            for tree in (own, main):
                with self.subTest(tree=tree.name):
                    self.refused(tree / "next")
                    self.assertFalse((tree / "next").exists())

    def test_a_link_that_leads_nowhere_counts_as_an_existing_copy(self):
        self.copy.symlink_to(self.base / "nowhere")
        self.refused(self.copy)
        self.assertFalse((self.base / "nowhere").exists())


if __name__ == "__main__":
    unittest.main()
