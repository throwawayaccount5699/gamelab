"""scripts/move_manifest.py: does a second machine hold everything of the first? Made-up files in temporary folders."""
import ast
import contextlib
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import move_manifest  # noqa: E402

NFC, NFD = (unicodedata.normalize(form, "é") for form in ("NFC", "NFD"))


class Machines(unittest.TestCase):
    """Two machines, `one` and `two`, each with a folder `data`; what the tool writes goes beside them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.one, self.two = self.tmp / "one" / "data", self.tmp / "two" / "data"
        self.one.mkdir(parents=True)
        self.two.mkdir(parents=True)

    def put(self, path, data=b"same", mtime=1_700_000_000):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (mtime, mtime))
        return path

    def both(self, name, data=b"same"):
        self.put(self.one / name, data)
        self.put(self.two / name, data)

    def run_tool(self, *argv):
        """(exit code, everything printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = move_manifest.main([str(a) for a in argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def make(self, machine, *more):
        out = self.tmp / f"{machine}.json"
        code, text = self.run_tool("make", self.tmp / machine / "data", "-o", out, *more)
        self.assertEqual(code, 0, text)
        return out

    def compare(self, *more):
        """(exit code, {name of a count: its value} of the folder `data`, text)."""
        code, text = self.run_tool("compare", self.make("one"), self.make("two"), *more)
        rows = [line.split() for line in text.splitlines()]
        numbers = next(r[1:5] for r in rows if r and r[0] == "data")
        return code, dict(zip(("equal", "only_first", "only_second", "differ"), map(int, numbers))), text


class Files(Machines):
    def test_the_same_files_are_equal(self):
        self.both("a.txt")
        self.both("deep/b.bin", b"")
        code, n, text = self.compare()
        self.assertEqual((code, n), (0, {"equal": 2, "only_first": 0, "only_second": 0, "differ": 0}), text)

    def test_one_changed_byte_with_the_same_size_and_time_differs(self):
        self.put(self.one / "a.bin", b"0123456789")
        self.put(self.two / "a.bin", b"0123456780")
        code, n, _ = self.compare()
        self.assertEqual((code, n["differ"], n["equal"]), (1, 1, 0))

    def test_a_file_only_in_second_is_no_loss_and_one_only_in_first_is(self):
        self.both("a")
        self.put(self.two / "new")
        code, n, _ = self.compare()
        self.assertEqual((code, n["only_second"]), (0, 1))
        self.put(self.one / "old")
        code, n, _ = self.compare()
        self.assertEqual((code, n["only_first"]), (1, 1))

    def test_a_root_that_second_lacks_is_a_loss(self):
        self.put(self.one / "a")
        other = self.tmp / "two" / "other"
        other.mkdir()
        self.run_tool("make", other, "-o", self.tmp / "o.json")
        code, text = self.run_tool("compare", self.make("one"), self.tmp / "o.json")
        self.assertEqual(code, 1)
        self.assertIn("SECOND has no folder data", text)

    def test_a_link_is_compared_by_its_target_and_not_followed(self):
        self.both("real/a")
        for side, target in ((self.one, "real"), (self.two, "real")):
            (side / "dir-link").symlink_to(target)
            (side / "dangling").symlink_to("nowhere")
        code, n, _ = self.compare()
        self.assertEqual((code, n["equal"]), (0, 3))
        self.assertIn("1 files, 2 links, 0.0 MB", self.run_tool("make", self.one, "-o", self.tmp / "m.json")[1])
        (self.two / "dangling").unlink()
        (self.two / "dangling").symlink_to("elsewhere")
        self.assertEqual(self.compare()[1]["differ"], 1)

    def test_rebuilt_things_are_skipped_and_counted_by_name(self):
        for name in (".venv/x", "sub/__pycache__/x", ".pytest_cache/x", "node_modules/x", ".DS_Store", "._a", "sub/._b",
                     "logs/x.log"):
            self.put(self.one / name)
        self.both("a")
        code, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json", "--exclude", "*.log",
                                   "--exclude", "data/none")
        self.assertEqual(code, 0)
        for words in ("1 .venv", "1 __pycache__", "1 .pytest_cache", "1 node_modules", "1 .DS_Store", "2 ._*", "1 *.log"):
            self.assertIn(words, text)
        self.assertRegex(text, r"\b1 files\b")
        code, text = self.run_tool("compare", self.tmp / "m.json", self.make("two"))
        self.assertEqual(code, 0)
        self.assertIn("2 ._*", text)  # what no comparison covers is said again here

    def test_a_socket_is_counted_and_not_opened(self):
        self.both("a")
        s = socket.socket(socket.AF_UNIX)
        self.addCleanup(s.close)
        here = os.open(".", os.O_RDONLY)  # the name of a socket has a short limit
        try:
            os.chdir(self.one)
            s.bind("s")
        finally:
            os.fchdir(here)
            os.close(here)
        self.assertIn("1 socket, pipe or device", self.run_tool("make", self.one, "-o", self.tmp / "m.json")[1])

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_an_unreadable_file_or_folder_exits_2_names_it_and_writes_nothing(self):
        self.put(self.one / "fine")
        for path in (self.put(self.one / "closed.bin"), self.put(self.one / "shut" / "x").parent):
            path.chmod(0)
            try:
                code, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
            finally:
                path.chmod(0o700)
            self.assertEqual(code, 2)
            self.assertIn(path.name, text)
            self.assertFalse((self.tmp / "m.json").exists())

    def changing(self, path, times):
        """sha256 as the tool calls it, but the file changes at each of the first calls."""
        left, real = list(range(times)), hashlib.sha256

        def sha256(*data):
            if left:
                left.pop()
                with open(path, "ab") as f:
                    f.write(b"more")
            return real(*data)
        return mock.patch.object(move_manifest.hashlib, "sha256", sha256)

    def test_a_file_that_changes_while_it_is_read_gets_a_second_try_and_then_is_named(self):
        path = self.put(self.one / "log", b"begin")
        with self.changing(path, 1):
            self.make("one")
        self.put(self.two / "log", path.read_bytes())
        self.assertEqual(self.compare()[0], 0)
        with self.changing(path, 9):
            code, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
        self.assertEqual(code, 2)
        self.assertIn('"data/log": it changes while it is read', text)

    def test_a_database_whose_wal_changes_while_it_is_read_is_named(self):
        db = sqlite3.connect(self.one / "a.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=wal")
        db.execute("CREATE TABLE t (a)")
        with self.changing(self.one / "a.db-wal", 9):
            code, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
        self.assertEqual(code, 2)
        self.assertIn('"data/a.db": it changes while it is read', text)

    def test_names_with_spaces_newlines_and_both_unicode_forms(self):
        names = ["with space", "line\nbreak", " lead", "quote\"'"]
        for name in names:
            self.both(name)
        self.put(self.one / f"caf{NFD}" / f"{NFD}.txt")
        self.put(self.two / f"caf{NFC}" / f"{NFC}.txt")
        code, n, text = self.compare()
        self.assertEqual((code, n["equal"]), (0, len(names) + 1), text)

    def test_the_list_holds_every_path_and_one_line_for_each(self):
        self.put(self.one / "line\nbreak")
        self.put(self.one / "b", b"1")
        self.put(self.two / "b", b"2")
        self.put(self.two / "new")
        self.compare("--list", self.tmp / "list")
        lines = [line.split("\t") for line in (self.tmp / "list").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted((kind, json.loads(path)) for kind, path in lines),
                         [("differs", "data/b"), ("only in FIRST", "data/line\nbreak"), ("only in SECOND", "data/new")])


class Databases(Machines):
    def database(self, path, mode="delete", rows=300):
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute(f"PRAGMA journal_mode={mode}")
        db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, b BLOB)")
        db.executemany("INSERT INTO t (b) VALUES (?)", [(bytes([i % 251]) * 900,) for i in range(rows)])
        db.commit()
        return db

    def backup(self, db, path):
        copy = sqlite3.connect(path)
        db.backup(copy)
        copy.close()

    def test_a_backup_copy_is_equal_and_a_changed_row_is_not(self):
        for mode in ("delete", "wal"):
            with self.subTest(mode=mode):
                name = f"{mode}.db"
                db = self.database(self.one / name, mode)
                self.backup(db, self.two / name)
                self.assertNotEqual((self.one / name).read_bytes(), (self.two / name).read_bytes())
                code, n, text = self.compare()
                self.assertEqual((code, n["differ"], n["only_first"]), (0, 0, 0), text)
                copy = sqlite3.connect(self.two / name)
                copy.execute("UPDATE t SET b = zeroblob(900) WHERE id = 7")
                copy.commit()
                copy.close()
                code, n, _ = self.compare()
                self.assertEqual((code, n["differ"]), (1, 1))
                (self.two / name).unlink()
                self.backup(db, self.two / name)

    def test_what_a_database_leaves_in_unused_pages_does_not_count(self):
        db = self.database(self.one / "a.db", rows=3000)
        db.execute("UPDATE t SET b = zeroblob(900)")
        db.execute("DELETE FROM t WHERE id > 100")
        db.commit()
        self.backup(db, self.two / "a.db")
        one, two = (side.joinpath("a.db").read_bytes()[4096:] for side in (self.one, self.two))
        self.assertNotEqual(one, two)  # the backup API copies such a page from the memory of the connection
        self.assertEqual(self.compare()[0], 0)

    def test_a_row_that_is_only_in_the_wal_counts(self):
        db = self.database(self.one / "a.db", "wal")
        self.backup(db, self.two / "a.db")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("INSERT INTO t (b) VALUES ('new')")
        db.commit()
        self.assertEqual(self.compare()[1]["differ"], 1)

    def test_a_transaction_that_was_cut_off_is_rolled_back_in_the_copy(self):
        db = self.database(self.one / "live.db")
        self.backup(db, self.two / "a.db")
        whole = (self.one / "live.db").read_bytes()
        db.execute("PRAGMA cache_size=1")
        db.execute("PRAGMA cache_spill=1")
        db.execute("UPDATE t SET b = zeroblob(900)")  # not committed, and too large for the memory
        for end in ("", "-journal"):
            shutil.copy(self.one / f"live.db{end}", self.one / f"a.db{end}")
        self.assertNotEqual((self.one / "a.db").read_bytes(), whole)
        db.rollback()
        (self.one / "live.db").unlink()
        self.assertEqual(self.compare()[0], 0)

    def test_the_folder_of_a_database_is_left_as_it_was(self):
        def seen():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.one.iterdir()}
        self.database(self.one / "closed.db", "wal").close()
        self.database(self.one / "plain.db").close()
        self.database(self.one / "live.db", "wal")
        self.assertEqual((self.one / "closed.db").read_bytes()[18], 2)  # it is still in WAL mode
        before = seen()
        self.assertIn("live.db-wal", before)
        _, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
        self.assertEqual(seen(), before)
        sides = sum(name.endswith(("-wal", "-shm")) for name in before)  # the SQLite of macOS keeps them after a close
        self.assertIn(f"{sides} side file of a database", text)

    def test_a_file_that_only_begins_like_a_database_counts_by_its_bytes(self):
        for side, end in ((self.one, b"1"), (self.two, b"2")):
            self.put(side / "short", b"SQLite format 3\0" + end)
            self.put(side / "odd", b"SQLite format 3\0\x10\x00" + bytes(5000) + end)
        self.put(self.one / "x-wal")
        self.put(self.two / "x-wal")
        code, n, _ = self.compare()
        self.assertEqual((n["differ"], n["equal"]), (2, 1))

    def test_a_side_file_that_sqlite_does_not_use_is_an_ordinary_file(self):
        for name in ("a.db", "b.db", "c.db"):
            db = self.database(self.one / name)
            self.backup(db, self.two / name)
            db.close()
        self.put(self.one / "a.db-wal", b"my only diary" * 500)
        self.put(self.one / "b.db-journal", b"my only diary" * 500)
        self.both("broken", b"SQLite format 3\0" + b"1")
        self.put(self.one / "broken-wal", b"diary")
        code, n, text = self.compare()
        self.assertEqual((code, n["equal"], n["only_first"], n["differ"]), (1, 4, 3, 0), text)

    def test_a_wal_with_a_damaged_header_is_an_ordinary_file(self):
        db = self.database(self.one / "live.db", "wal")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("INSERT INTO t (b) VALUES ('new')")
        db.commit()
        shutil.copy(self.one / "live.db", self.one / "a.db")
        wal = bytearray((self.one / "live.db-wal").read_bytes())
        wal[24] ^= 1
        self.put(self.one / "a.db-wal", bytes(wal))
        shutil.copy(self.one / "live.db", self.two / "a.db")
        self.compare("--list", self.tmp / "list")
        self.assertIn('only in FIRST\t"data/a.db-wal"', (self.tmp / "list").read_text())

    def test_bytes_after_the_last_page_count(self):
        db = self.database(self.one / "a.db")
        self.backup(db, self.two / "a.db")
        db.close()
        with open(self.one / "a.db", "ab") as f:
            f.write(b"appended" * 1024)
        self.assertEqual(self.compare()[1]["differ"], 1)

    def test_the_side_file_of_an_excluded_database_is_counted(self):
        self.database(self.one / "a.db", "wal")
        _, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json", "--exclude", "a.db")
        self.assertIn("skipped by name: 3 a.db\n", text)

    def test_a_folder_or_link_named_like_a_side_file_is_read(self):
        for side in (self.one, self.two):
            self.database(side / "a.db").close()
        self.put(self.one / "a.db-shm" / "deep")
        self.put(self.one / "a.db-wal" / "deep")
        (self.one / "a.db-journal").symlink_to("somewhere")
        self.assertEqual(self.compare()[1]["only_first"], 3)


class Repositories(Machines):
    def git(self, folder, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        p = subprocess.run(["git", "-c", "user.name=sample", "-c", "user.email=sample@example.invalid", "-C",
                            str(folder), *args], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def commit(self, repo, text):
        self.put(repo / "f", text.encode())
        self.git(repo, "add", "f")
        self.git(repo, "commit", "-qm", text)
        return self.git(repo, "rev-parse", "HEAD")

    def setUp(self):
        super().setUp()
        self.repo, self.twin = self.one / "repo", self.two / "repo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        self.commit(self.repo, "first")
        self.git(self.two, "clone", "-q", str(self.repo), "repo")
        self.git(self.twin, "remote", "remove", "origin")
        self.settle()

    def settle(self):
        """The same settings on both machines, so that only what a test is about differs."""
        shutil.copy(self.repo / ".git" / "config", self.twin / ".git" / "config")

    def copy(self):
        """SECOND gets the whole folder again, `.git` too."""
        shutil.rmtree(self.twin)
        shutil.copytree(self.repo, self.twin, symlinks=True)

    def loose(self, repo, spec):
        name = self.git(repo, "rev-parse", spec)
        return repo / ".git" / "objects" / name[:2] / name[2:]

    def loses(self, words, name="repo"):
        code, _, text = self.compare()
        self.assertEqual(code, 1, text)
        self.assertNotIn("SECOND holds everything", text)
        self.assertRegex("\n".join(line for line in text.splitlines() if line.startswith(f'  "data/{name}"')), words)
        return text

    def repo_line(self, text, name="repo"):
        return next((line for line in text.splitlines() if line.startswith(f'  "data/{name}"')), "")

    def test_a_clone_with_every_ref_is_no_loss(self):
        code, _, text = self.compare()
        self.assertEqual((code, self.repo_line(text)), (0, ""), text)

    def test_a_branch_only_in_first_is_counted(self):
        self.git(self.repo, "branch", "side")
        self.git(self.repo, "tag", "-a", "v1", "-m", "v1")
        code, n, text = self.compare("--list", self.tmp / "list")
        self.assertEqual((code, n["only_first"], n["differ"]), (1, 0, 0))
        self.assertIn("2 refs only in FIRST", self.repo_line(text))
        self.assertIn('ref\t"data/repo refs/heads/side"', (self.tmp / "list").read_text())

    def test_a_ref_whose_commit_second_lacks_is_counted_and_one_that_second_has_passed_is_not(self):
        self.commit(self.repo, "second")
        self.put(self.twin / "f", b"second")
        code, _, text = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("1 that nothing in SECOND keeps", self.repo_line(text))
        self.git(self.twin, "fetch", "-q", str(self.repo), "main")
        self.git(self.twin, "reset", "-q", "--hard", "FETCH_HEAD")
        self.commit(self.twin, "third")
        self.put(self.twin / "f", b"second")
        self.assertEqual(self.compare()[0], 0)

    def test_every_stash_must_be_there(self):
        for text in ("one", "two"):
            self.put(self.repo / "f", text.encode())
            self.git(self.repo, "stash", "-q")
        code, _, text = self.compare()
        self.assertEqual(code, 1)
        self.assertRegex(self.repo_line(text), "1 refs only in FIRST, 2 that nothing in SECOND keeps, [78] objects")

    def test_a_shallow_clone_is_a_loss(self):
        self.commit(self.repo, "second")
        shutil.rmtree(self.twin)
        self.git(self.two, "clone", "-q", "--depth", "1", f"file://{self.repo}", "repo")
        self.settle()
        code, _, text = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("3 objects only in FIRST", self.repo_line(text))

    def test_a_folder_that_is_no_repository_in_second_loses_every_ref(self):
        shutil.rmtree(self.twin / ".git")
        code, _, text = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("1 refs only in FIRST", self.repo_line(text))

    def test_a_detached_worktree_is_covered_by_the_commits_of_its_repository(self):
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(self.one / "wt"))
        self.commit(self.one / "wt", "alone")
        self.git(self.twin, "worktree", "add", "-q", "--detach", str(self.two / "wt"))
        self.put(self.two / "wt" / "f", b"alone")
        self.loses("0 refs only in FIRST, 1 that nothing in SECOND keeps, 3 objects only in FIRST: HEAD of data/wt")
        self.git(self.twin, "fetch", "-q", str(self.one / "wt"), "HEAD:refs/heads/kept")
        self.assertEqual(self.compare()[0], 0)

    def test_a_worktree_whose_repository_is_gone_is_said_and_is_a_loss(self):
        for side in (self.one, self.two):
            self.put(side / "wt" / ".git", b"gitdir: /nowhere/at/all\n")
        code, _, text = self.compare()
        self.assertEqual(code, 1)
        # git 2.56 says the second, git 2.43 the first
        self.assertRegex(self.repo_line(text, "wt"), "in FIRST: .*(not a git repository|gitfile does not point to)")

    def test_uncommitted_and_unpushed_changes_are_counted_and_nothing_in_git_changes(self):
        self.git(self.repo, "remote", "add", "origin", str(self.twin))
        self.git(self.repo, "fetch", "-q", "origin")
        self.put(self.repo / "touched")
        self.git(self.repo, "add", "touched")
        self.commit(self.repo, "second")
        self.put(self.repo / "touched", mtime=1_700_009_999)  # a plain `git status` writes the new time into the index
        self.put(self.repo / "f", b"edited by hand")
        self.put(self.repo / "new")
        self.git(self.repo, "commit-graph", "write", "--reachable")

        def seen():
            return {p: (p.stat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in (self.repo / ".git").rglob("*")}
        before = seen()
        _, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
        self.assertIn("2 uncommitted, 1 unpushed", self.repo_line(text))
        self.assertEqual(seen(), before)

    def test_a_bare_repository_and_an_empty_one(self):
        for side in (self.one, self.two):
            self.git(side, "init", "-q", "empty")
        self.git(self.one, "clone", "-q", "--bare", "repo", "b.git")
        self.git(self.two, "clone", "-q", "--bare", "repo", "b.git")
        self.git(self.two / "b.git", "gc", "-q")
        shutil.copy(self.one / "b.git" / "config", self.two / "b.git" / "config")
        self.assertEqual(self.compare()[0], 0)
        self.git(self.one / "b.git", "branch", "side")
        self.assertIn("1 refs only in FIRST", self.repo_line(self.compare()[2], "b.git"))


    def test_a_copy_whose_branch_was_reset_is_a_loss_although_the_objects_are_there(self):
        self.commit(self.repo, "work")
        self.copy()
        self.assertEqual(self.compare()[0], 0)
        self.git(self.twin, "reset", "-q", "--hard", "HEAD~1")
        self.put(self.twin / "f", b"work")
        self.loses("0 refs only in FIRST, 1 that nothing in SECOND keeps, 0 objects only in FIRST: refs/heads/main")

    def test_an_older_stash_whose_log_is_missing_is_a_loss(self):
        for text in ("one", "two"):
            self.put(self.repo / "f", text.encode())
            self.git(self.repo, "stash", "-q")
        self.copy()
        self.assertEqual(self.compare()[0], 0)
        shutil.rmtree(self.twin / ".git" / "logs")
        self.loses(r"1 that nothing in SECOND keeps, 0 objects only in FIRST: stash@\{1\}")

    def test_a_detached_worktree_that_second_only_has_as_files_is_a_loss(self):
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(self.one / "wt"))
        self.commit(self.one / "wt", "alone")
        self.copy()  # with .git/worktrees/wt, which still names the place on the first machine
        self.put(self.two / "wt" / "f", b"alone")
        self.loses("1 that nothing in SECOND keeps, 0 objects only in FIRST: HEAD of data/wt")

    def test_a_detached_worktree_that_works_in_second_keeps_its_commit(self):
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(self.one / "wt"))
        self.commit(self.one / "wt", "alone")
        self.git(self.twin, "fetch", "-q", str(self.one / "wt"), "HEAD")
        self.git(self.twin, "worktree", "add", "-q", "--detach", str(self.two / "wt"), "FETCH_HEAD")
        self.put(self.two / "wt" / "f", b"alone")
        code, _, text = self.compare()
        self.assertEqual(code, 0, text)

    def test_objects_borrowed_from_outside_the_roots_are_named(self):
        far = self.tmp / "far"
        self.git(self.tmp, "clone", "-q", "--bare", str(self.repo), "far")
        shutil.rmtree(self.twin)
        self.git(self.two, "clone", "-q", "--shared", str(far), "repo")
        self.git(self.twin, "remote", "remove", "origin")
        self.loses(f"in SECOND: .*borrows objects from outside the roots: .*{far}/objects")
        shutil.rmtree(self.repo)
        shutil.copytree(self.twin, self.repo)
        shutil.rmtree(far)
        self.loses(f"in FIRST: .*borrows objects from outside the roots: .*{far}/objects")

    def test_objects_borrowed_inside_the_roots_are_no_loss(self):
        for side in (self.one, self.two):
            self.git(side, "clone", "-q", "--shared", str(side / "repo"), "shared")
            self.git(side / "shared", "remote", "remove", "origin")
        code, _, text = self.compare()
        self.assertEqual(code, 0, text)

    def test_what_is_not_of_git_in_a_git_folder_is_read(self):
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(self.one / "wt"))
        names = ("lfs/objects/ab/abcd", "my-notes.txt", "rebase-merge/todo", "worktrees/wt/rebase-merge/todo",
                 "worktrees/wt/config.worktree")
        for name in names:
            self.put(self.repo / ".git" / name, b"[a]\n b = only here\n")
        for name in ("info/refs", "worktrees/.DS_Store", "worktrees/file"):
            self.put(self.repo / ".git" / name)
        self.put(self.two / "wt" / "f", b"first")
        self.compare("--list", self.tmp / "list")
        said = [line for line in (self.tmp / "list").read_text().splitlines() if line.startswith("only in FIRST")]
        self.assertEqual(said, sorted(f'only in FIRST\t"data/repo/.git/{name}"' for name in names))

    def test_a_repository_of_a_submodule_that_git_cannot_read_is_an_error(self):
        module = self.repo / ".git" / "modules" / "deep" / "sub"
        self.git(self.tmp, "init", "-q", "--bare", str(module))
        for damage in (lambda: (module / "HEAD").write_bytes(b"nonsense"), (module / "HEAD").unlink):
            damage()
            code, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
            self.assertEqual(code, 2)
            self.assertIn('"data/repo/.git/modules/deep/sub": ', text)

    def test_settings_that_a_clone_makes_itself_and_new_ones_in_second_do_not_count(self):
        for number, repo in enumerate((self.repo, self.twin)):
            for key in ("core.ignorecase", "core.precomposeunicode", "core.symlinks"):
                self.git(repo, "config", key, ("true", "false")[number])
        self.git(self.twin, "config", "sample.new", "x")
        self.assertEqual(self.compare()[0], 0)

    def test_settings_are_named_without_a_value_or_an_address(self):
        self.git(self.repo, "config", "url.https://u:LISTEDSECRET@host/.insteadOf", "x:")
        self.git(self.repo, "config", "branch.main.remote", "https://u:LISTEDSECRET@host/")
        _, _, text = self.compare()
        self.assertIn("differs in branch.main.remote, url.*.insteadof; look at it", text)
        self.assertNotIn("LISTEDSECRET", text + (self.tmp / "one.json").read_text())

    def test_an_error_of_git_does_not_repeat_a_setting(self):
        self.git(self.repo, "config", "core.compression", "LISTEDSECRET")
        code, text = self.run_tool("make", self.one, "-o", self.tmp / "m.json")
        self.assertEqual(code, 0)
        self.assertIn(f"{self.repo}/.git/config", text)
        self.assertNotIn("LISTEDSECRET", text + (self.tmp / "m.json").read_text())

    def test_settings_that_git_cannot_read_count_by_their_bytes(self):
        for repo, end in ((self.repo, b"[broken"), (self.twin, b"[broke")):
            with open(repo / ".git" / "config", "ab") as f:
                f.write(end)
        self.assertIn('"data/repo/.git/config": differs; look at it', self.compare()[2])

    def test_an_object_that_a_copy_lacks_is_a_loss(self):
        self.commit(self.repo, "second")
        self.commit(self.repo, "third")
        self.git(self.repo, "commit-graph", "write", "--reachable")  # it must not stand in for a commit
        for spec in ("HEAD~1", "HEAD~1^{tree}", "HEAD~1:f"):
            with self.subTest(spec):
                self.copy()
                self.assertEqual(self.compare()[0], 0)
                self.loose(self.twin, spec).unlink()
                self.loses("1 objects only in FIRST")
                self.loses("in SECOND: .*(missing|Could not read)")

    def test_a_damaged_object_in_second_never_passes(self):
        self.copy()
        path = self.loose(self.twin, "HEAD:f")
        data = bytearray(path.read_bytes())
        data[-3] ^= 255
        path.chmod(0o644)
        path.write_bytes(bytes(data))
        self.loses("in SECOND: .*corrupt")

    def test_content_that_no_ref_reaches_counts(self):
        def staged():
            self.put(self.repo / "f", b"only staged")
            self.git(self.repo, "add", "f")
            self.put(self.repo / "f", b"first")

        def undone():
            self.commit(self.repo, "taken back")
            self.git(self.repo, "reset", "-q", "--hard", "HEAD~1")
            self.put(self.repo / "f", b"first")
        for step, lost in ((staged, 1), (undone, 3)):
            with self.subTest(step.__name__):
                self.copy()
                step()
                self.loses(f"{lost} objects only in FIRST")

    def test_an_annotated_tag_with_another_text_is_a_loss(self):
        self.git(self.repo, "tag", "-a", "v1", "-m", "notes")
        self.git(self.twin, "tag", "-a", "v1", "-m", "other")
        self.loses("0 refs only in FIRST, 1 that nothing in SECOND keeps, 1 objects")

    def test_a_ref_that_points_elsewhere_is_counted_without_being_a_loss(self):
        self.commit(self.twin, "ahead")
        self.put(self.twin / "f", b"first")
        code, _, text = self.compare()
        self.assertEqual(code, 0)
        self.assertIn("1 refs point elsewhere in SECOND", text)

    def test_a_partial_clone_is_incomplete_and_nothing_is_fetched(self):
        lines = [str(i) for i in range(100)]
        self.commit(self.repo, "\n".join(lines))
        self.git(self.repo, "rm", "-q", "f")
        self.put(self.repo / "z", "\n".join(lines[1:]).encode())
        self.git(self.repo, "add", "z")
        self.git(self.repo, "commit", "-qm", "another name")
        self.git(self.repo, "config", "uploadpack.allowFilter", "true")
        shutil.rmtree(self.twin)
        self.git(self.two, "clone", "-q", "--filter=blob:none", f"file://{self.repo}", "repo")
        self.git(self.twin, "reset", "-q", "--soft", "HEAD~1")  # to see the new name, `git status` wants the old blob
        before = sorted((self.twin / ".git").rglob("*"))
        self.loses("in SECOND: .*a partial clone")
        self.assertEqual(sorted((self.twin / ".git").rglob("*")), before)

    def test_a_broken_ref_in_first_is_said(self):
        self.git(self.repo, "branch", "side")
        (self.repo / ".git" / "refs" / "heads" / "side").write_bytes(b"")
        self.loses("in FIRST: .*refs/heads/side")

    def test_a_repository_of_a_submodule_is_found_without_its_checkout(self):
        sub = self.tmp / "sub"
        self.git(self.tmp, "init", "-q", "-b", "main", "sub")
        self.commit(sub, "s")
        self.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "deep/sub")
        self.git(self.repo, "commit", "-qm", "sub")
        self.commit(self.repo / "deep" / "sub", "unpushed")
        self.copy()
        self.assertEqual(self.compare()[0], 0)
        shutil.rmtree(self.repo / "deep")
        shutil.rmtree(self.twin / ".git" / "modules")
        shutil.rmtree(self.twin / "deep")
        self.loses("6 objects only in FIRST", "repo/.git/modules/deep/sub")

    def test_a_submodule_and_a_plain_clone_at_its_place_hold_the_same(self):
        sub = self.tmp / "sub"
        self.git(self.tmp, "init", "-q", "-b", "main", "sub")
        self.commit(sub, "s")
        self.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")
        self.git(self.twin, "clone", "-q", str(sub), "sub")
        for first, second in (("one", "two"), ("two", "one")):
            _, text = self.run_tool("compare", self.make(first), self.make(second))
            for name in ("repo/.git/modules/sub", "repo/sub"):
                self.assertEqual(self.repo_line(text, name), "")

    def test_a_damaged_repository_in_a_folder_of_another_is_said(self):
        (self.repo / "inner" / ".git").mkdir(parents=True)
        self.loses("in FIRST: .*not a git repository", "repo/inner")

    def test_what_is_not_of_git_in_a_bare_repository_is_read(self):
        for side in (self.one, self.two):
            self.git(side, "clone", "-q", "--bare", str(self.repo), "b.git")
        bare = self.one / "b.git"
        self.git(bare, "worktree", "add", "-q", str(bare / "main"), "main")
        self.put(bare / "main" / "uncommitted")
        self.put(bare / "notes.txt")
        self.compare("--list", self.tmp / "list")
        said = (self.tmp / "list").read_text()
        for name in ("main/uncommitted", "main/f", "notes.txt"):
            self.assertIn(f'only in FIRST\t"data/b.git/{name}"', said)
        self.assertNotIn("HEAD", said)

    def test_a_bare_folder_behind_a_git_file(self):
        for side in (self.one, self.two):
            (side / "p").mkdir()
            self.git(side, "clone", "-q", "--bare", str(self.repo), "p/.bare")
            self.put(side / "p" / ".git", b"gitdir: ./.bare\n")
        shutil.copy(self.one / "p" / ".bare" / "config", self.two / "p" / ".bare" / "config")
        code, _, text = self.compare()
        self.assertEqual(code, 0, text)

    def test_a_hook_and_the_settings_are_named_and_never_shown(self):
        for repo in (self.repo, self.twin):
            self.put(repo / ".git" / "hooks" / "x.sample", str(repo).encode())
        self.put(self.repo / ".git" / "hooks" / "pre-commit", b"my own hook")
        self.git(self.repo, "config", "sample.word", "listed-secret")
        code, _, text = self.compare()
        self.assertEqual(code, 1)
        self.assertIn('"data/repo/.git/hooks/pre-commit": only in FIRST', text)
        self.assertIn('"data/repo/.git/config": differs in sample.word; look at it', text)
        self.assertNotIn("x.sample", text)
        self.assertNotIn("listed-secret", text + (self.tmp / "one.json").read_text())

    def test_a_worktree_outside_the_roots_is_named(self):
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(self.tmp / "elsewhere"))
        self.loses(f"outside the roots: .*{self.tmp}/elsewhere")
        shutil.rmtree(self.tmp / "elsewhere")
        self.assertEqual(self.compare()[0], 0)

    def test_a_repository_outside_the_roots_is_named(self):
        far = self.tmp / "far"
        self.git(self.tmp, "init", "-q", "-b", "main", "far")
        self.commit(far, "far")
        self.git(far, "worktree", "add", "-q", "--detach", str(self.one / "wt"))
        self.loses(f"outside the roots: .*{far}", "wt")

    def test_git_variables_of_the_caller_do_not_count(self):
        self.git(self.repo, "branch", "side")
        with mock.patch.dict(os.environ, GIT_DIR=str(self.twin / ".git"), GIT_INDEX_FILE="/nowhere/index"):
            self.loses("1 refs only in FIRST")

    def test_a_branch_name_with_a_line_separator(self):
        self.git(self.repo, "branch", "a\u2028b")
        self.loses("1 refs only in FIRST")


class Delta(Machines):
    def delta(self, *second):
        """The members of the tar as {name: member}, unpacked over the second machine, which must keep all it had."""
        out = self.tmp / "delta.tar"
        before = {p: (os.readlink(p) if p.is_symlink() else p.read_bytes())
                  for p in self.two.rglob("*") if p.is_symlink() or p.is_file()}
        code, text = self.run_tool("delta", self.make("one"), self.make("two", *second), "--tar", out)
        self.assertEqual(code, 0, text)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        with tarfile.open(out) as tar:
            members = {m.name: m for m in tar.getmembers()}
        subprocess.run(["tar", "-xf", str(out), "-C", str(self.two.parent)], check=True)
        for path, data in before.items():
            self.assertEqual(os.readlink(path) if path.is_symlink() else path.read_bytes(), data, path)
        return members

    def test_it_packs_what_is_missing_at_its_place_and_what_differs_apart(self):
        self.both("same")
        self.put(self.one / "sub" / "line\nbreak", b"new").chmod(0o750)
        (self.one / "link").symlink_to("same")
        self.put(self.one / "b", b"mine")
        self.put(self.two / "b", b"theirs")
        self.put(self.two / "extra")
        members = self.delta()
        self.assertEqual(set(members), {"data/sub/line\nbreak", "data/link", "mac-delta/data/b"})
        got = self.two / "sub" / "line\nbreak"
        self.assertEqual((got.read_bytes(), stat.S_IMODE(got.stat().st_mode)), (b"new", 0o750))
        self.assertEqual((self.two.parent / "mac-delta" / "data" / "b").read_bytes(), b"mine")
        self.assertEqual({(m.uid, m.uname, m.gname) for m in members.values()}, {(0, "", "")})
        (self.two / "b").write_bytes(b"mine")
        self.assertEqual(self.compare()[0], 0)

    def test_two_names_of_one_file_are_both_packed_whole(self):
        self.put(self.one / "a", b"linked")
        os.link(self.one / "a", self.one / "b")
        self.assertEqual({m.size for m in self.delta().values() if m.isreg()}, {6})
        self.assertEqual((self.two / "b").read_bytes(), b"linked")

    def test_nothing_goes_where_second_has_something_else(self):
        elsewhere = self.put(self.tmp / "outside" / "x", b"theirs").parent
        self.put(self.one / "dir" / "x", b"mine")  # SECOND has a link there, to a folder with an x
        (self.two / "dir").symlink_to(elsewhere)
        self.put(self.one / "file" / "x")  # SECOND has a file there
        self.put(self.two / "file")
        self.put(self.one / "folder")  # SECOND has a folder there
        self.put(self.two / "folder" / "x")
        self.put(self.one / "kept.log", b"mine")  # SECOND has one too, but its manifest left it out
        self.put(self.two / "kept.log", b"theirs")
        members = self.delta("--exclude", "*.log")
        self.assertEqual(set(members), {f"mac-delta/data/{name}" for name in ("dir/x", "file/x", "folder", "kept.log")})
        self.assertEqual((elsewhere / "x").read_bytes(), b"theirs")

    def test_a_folder_named_mac_delta_in_second_is_not_used(self):
        for machine in ("one", "two"):
            (self.tmp / machine / "mac-delta").mkdir()
            self.put(self.tmp / machine / "data" / "a", machine.encode())
        manifests = [self.tmp / f"{machine}.json" for machine in ("one", "two")]
        for machine, out in zip(("one", "two"), manifests):
            self.run_tool("make", self.tmp / machine / "data", self.tmp / machine / "mac-delta", "-o", out)
        self.assertEqual(self.run_tool("delta", *manifests, "--tar", self.tmp / "d.tar")[0], 0)
        with tarfile.open(self.tmp / "d.tar") as tar:
            self.assertEqual(tar.getnames(), ["mac-delta-2/data/a"])

    def test_a_name_that_differs_only_in_case_or_form_goes_apart(self):
        self.put(self.one / "File", b"mine")
        self.put(self.two / "file", b"theirs")
        self.put(self.one / "Folder" / "new")
        self.put(self.two / "folder" / "old")
        self.put(self.one / NFD / "new")
        self.put(self.two / NFC / "old")
        self.assertEqual(set(self.delta()), {f"mac-delta/data/{name}" for name in ("File", "Folder/new", f"{NFD}/new")})

    def test_a_side_file_never_lands_beside_a_database_nor_a_database_beside_a_side_file(self):
        for name in ("a.db-wal", "a.db-journal", "a.db-shm", "b.db"):
            self.put(self.one / name, b"orphan")
        self.put(self.two / "b.db-wal", b"orphan")
        sqlite3.connect(self.two / "a.db").executescript("CREATE TABLE t (a); INSERT INTO t VALUES (1);").close()
        self.assertEqual(set(self.delta()),
                         {f"mac-delta/data/{name}" for name in ("a.db-wal", "a.db-journal", "a.db-shm", "b.db")})

    def test_the_settings_of_git_go_apart_also_when_second_has_no_repository(self):
        subprocess.run(["git", "init", "-q", str(self.one / "repo")], check=True)
        self.put(self.one / "repo" / ".git" / "my-notes")
        members = self.delta()
        self.assertIn("mac-delta/data/repo/.git/config", members)
        self.assertEqual({name.split("/.git/")[0] for name in members}, {"mac-delta/data/repo"})

    def test_roots_of_second_in_different_folders_are_refused(self):
        roots = [self.tmp / "two" / "a" / "data", self.tmp / "two" / "b" / "work"]
        for root in roots:
            root.mkdir(parents=True)
        self.run_tool("make", *roots, "-o", self.tmp / "o.json")
        self.assertIn("one folder", self.refused(self.make("one"), self.tmp / "o.json"))

    def test_a_closed_database_is_packed_without_a_trace_beside_it(self):
        db = sqlite3.connect(self.tmp / "live.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=wal")
        db.execute("CREATE TABLE t (a)")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copy(self.tmp / "live.db", self.one / "a.db")  # in WAL mode and without side files
        self.delta()
        self.assertEqual([p.name for p in self.one.iterdir()], ["a.db"])

    def test_a_damaged_database_is_packed_as_it_is(self):
        db = sqlite3.connect(self.one / "a.db")
        db.executescript("CREATE TABLE t (a); INSERT INTO t VALUES (1);").close()
        db.close()
        data = bytearray((self.one / "a.db").read_bytes())
        data[21] = 0  # SQLite refuses it: "file is not a database"
        self.put(self.one / "a.db", bytes(data))
        self.delta()
        self.assertEqual((self.two / "a.db").read_bytes(), bytes(data))

    def test_a_database_goes_in_as_a_backup_copy(self):
        db = sqlite3.connect(self.one / "a.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=wal")
        db.execute("CREATE TABLE t (a)")
        db.execute("INSERT INTO t VALUES ('only in the wal')")
        db.commit()
        self.assertEqual(set(self.delta()), {"data/a.db"})
        copy = sqlite3.connect(self.two / "a.db")
        self.assertEqual(copy.execute("SELECT a FROM t").fetchall(), [("only in the wal",)])
        copy.close()
        self.assertEqual(self.compare()[0], 0)

    def refused(self, first, second):
        code, text = self.run_tool("delta", first, second, "--tar", self.tmp / "d.tar")
        self.assertEqual(code, 2)
        self.assertEqual([p for p in self.tmp.iterdir() if "d.tar" in p.name or p.name.startswith(".")], [])
        return text

    def test_a_file_that_is_not_as_the_manifest_says_is_named_and_no_tar_is_left(self):
        path = self.put(self.one / "a", b"before")
        first, second = self.make("one"), self.make("two")
        for change in (lambda: self.put(path, b"behind"), lambda: self.put(path, b"now longer"), path.unlink):
            change()
            self.assertIn("data/a", self.refused(first, second))

    def test_settings_that_are_not_as_the_manifest_says_are_named(self):
        subprocess.run(["git", "init", "-q", str(self.one / "repo")], check=True)
        config = self.one / "repo" / ".git" / "config"
        self.put(config, b"[sample]\n word = before\n")
        first, second = self.make("one"), self.make("two")
        self.put(config, b"[sample]\n word = behind\n")
        self.assertIn("data/repo/.git/config", self.refused(first, second))

    def test_a_link_or_database_that_is_not_as_the_manifest_says_is_named(self):
        second, link, db = self.make("two"), self.one / "link", sqlite3.connect(self.one / "a.db")
        self.addCleanup(db.close)
        link.symlink_to("before")
        first = self.make("one")
        link.unlink()
        link.symlink_to("behind")
        self.assertIn("data/link", self.refused(first, second))
        link.unlink()
        db.executescript("CREATE TABLE t (a); INSERT INTO t VALUES (1);")
        first = self.make("one")
        db.executescript("UPDATE t SET a = 2;")
        self.assertIn("data/a.db", self.refused(first, second))

    def test_a_folder_that_second_did_not_look_at_is_refused(self):
        self.put(self.one / "a")
        other = self.tmp / "two" / "other"
        other.mkdir()
        self.run_tool("make", other, "-o", self.tmp / "o.json")
        self.assertIn("SECOND has no folder data", self.refused(self.make("one"), self.tmp / "o.json"))


class OneFile(Machines):
    def test_a_copy_alone_runs_and_prints_any_name(self):
        tool = shutil.copy(ROOT / "scripts" / "move_manifest.py", self.tmp / "tool.py")
        ast.parse(Path(tool).read_text(encoding="utf-8"), feature_version=(3, 9))
        subprocess.run(["git", "init", "-q", str(self.one / NFC)], check=True)
        self.put(self.one / NFC / "new")
        p = subprocess.run([sys.executable, "-I", tool, "make", self.one, "-o", self.tmp / "m.json"], cwd=self.tmp,
                           env={"PATH": os.environ["PATH"], "LC_ALL": "C"}, capture_output=True)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertIn(b"1 uncommitted", p.stdout)


class BadInput(Machines):
    def test_exits_2(self):
        good, text = self.make("one"), self.put(self.tmp / "text", b"no manifest")
        other = self.put(self.tmp / "other.json", b"{}")
        twin = self.tmp / "twin" / "data"
        twin.mkdir(parents=True)
        for argv in (["compare", good, text], ["compare", other, good], ["compare", good, self.tmp / "none"], [],
                     ["make", self.tmp / "none", "-o", self.tmp / "x"], ["make", self.one, twin, "-o", self.tmp / "x"],
                     ["make", text, "-o", self.tmp / "x"], ["make", self.one, "-o", self.tmp / "none" / "x"]):
            code, said = self.run_tool(*argv)
            self.assertEqual(code, 2, (argv, said))

    def test_what_it_writes_is_private_and_never_in_a_repository(self):
        self.put(self.one / "a")
        manifest = self.make("one")
        self.assertEqual(stat.S_IMODE(manifest.stat().st_mode), 0o600)
        repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "sub").mkdir()
        (self.tmp / "way-in").symlink_to(repo / "sub")
        second = self.make("two")
        for folder in (repo, repo / "sub", repo / ".git", self.tmp / "way-in"):
            for argv in (["make", self.one, "-o"], ["compare", manifest, second, "--list"],
                         ["delta", manifest, second, "--tar"]):
                code, text = self.run_tool(*argv, folder / "out")
                self.assertEqual(code, 2, argv)
                self.assertIn("inside a git repository", text)
                self.assertFalse((folder / "out").exists())


if __name__ == "__main__":
    unittest.main()
