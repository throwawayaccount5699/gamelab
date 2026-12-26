"""ENV-13: the stored record formations as a file (tools/record_file.py), and its reader in tools/lineup_seeds.py. Made-up
stores; one test on the real one."""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.paths import REPO_ROOT, InsideRepoError
from tests.test_records import hero_units, put_lineup, put_record
from tools import history, records
from tools import lineup_seeds as ls
from tools import record_file as rf

ME, OTHER = 7, 8


def fetched(db, grp, session, uid, ms=5_000, live=1):
    db.execute("CREATE TABLE IF NOT EXISTS record_fetches (grp, session, svr_ms, listed, queried, live)")
    db.execute("CREATE TABLE IF NOT EXISTS record_fetch_accounts (session TEXT PRIMARY KEY, uid INTEGER)")
    db.execute("INSERT INTO record_fetches VALUES (?, ?, ?, 1, 1, ?)", (grp, session, ms, live))
    db.execute("INSERT OR REPLACE INTO record_fetch_accounts VALUES (?, ?)", (session, uid))


def sighted(db, bt_id, ms):
    db.execute("INSERT INTO record_sightings VALUES ('record', ?, 'c', 's', 1, ?, NULL, NULL)", (bt_id, ms))


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        self.mac, self.pc = self.root / "mac" / "afk-work" / "history", self.root / "pc" / "afk-work" / "history"
        with records.open_store(self.mac) as st:
            put_lineup(st.db, "a", 9, hero_units(1, 2, 3, 4, 5))
            put_record(st.db, "a", 9, hero_units(1, 2, 3, 4, 5))  # the record wins
            put_record(st.db, "b", 9, hero_units(2, 3, 4, 5, 6) + [["pet", 50, 6, None]])
            put_lineup(st.db, "c", 3, hero_units(1, 2, 3, 4, 5), teams=2)
            put_record(st.db, "d", 40, hero_units(3, 4, 5, 6, 7))
            fetched(st.db, 9, "mine", ME, 60_000)
            fetched(st.db, 3, "theirs", OTHER, 120_000)
            fetched(st.db, 40, "to", ME, 180_000, live=0)
            fetched(st.db, 77, "mine", ME, 30_000)  # a fetch that brought nothing
            st.db.commit()
        self.pc.mkdir(parents=True)
        (self.pc / "SPOOL_ONLY").touch()

    def add(self, bt_id, grp, *heroes):
        with records.open_store(self.mac) as st:
            put_record(st.db, bt_id, grp, hero_units(*heroes))
            st.db.commit()

    def send(self):
        """What `scripts/pc.py inputs --push` does with the file."""
        rf.write(self.mac)
        there = rf.path_of(self.pc)
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_bytes(rf.path_of(self.mac).read_bytes())
        return there


class ReaderTest(Base):
    def test_the_files_rows_are_the_stores(self):
        self.send()
        for groups in (None, [9], [40, 3], {9, 3, 40}, [9, 9], [77], [999], [9, 999], iter([3, 9])):
            groups = groups if groups is None else list(groups)
            want = ls.load_formations(groups, self.mac)
            self.assertEqual(ls.load_formations(groups, self.pc), want, groups)
        self.assertEqual([f[0] for f in ls.load_formations(None, self.pc)], ["c", "a", "b", "d"])
        self.assertEqual(ls.key_part(ls.load_formations([9], self.pc), 3), ls.key_part(ls.load_formations([9], self.mac), 3))
        self.assertEqual(ls.load_formations([999], self.pc), [])

    def test_a_file_that_cannot_be_used(self):
        there = self.send()
        whole = there.read_bytes()
        doc = json.loads(whole)
        rows = json.loads(whole)
        rows["groups"]["9"]["rows"].pop()
        less = {**doc, "groups": {"9": {"rows": []}}}
        for data in (None, whole[:len(whole) // 2], b"", b"[]", b"\xff", json.dumps({**doc, "version": 2}).encode(),
                     json.dumps(rows).encode(), json.dumps(less).encode(), b'{"version": 1, "groups": []}'):
            there.unlink(missing_ok=True)
            if data is not None:
                there.write_bytes(data)
            for ask in (lambda: ls.load_formations(None, self.pc), lambda: ls.load_formations([9], self.pc),
                        lambda: ls.fetched_groups({9}, ME, self.pc)):
                with self.assertRaises(RuntimeError) as e:
                    ask()
                self.assertIn("scripts/pc.py inputs --push", str(e.exception))
                self.assertIn("is missing" if data is None else "is cut or of another version", str(e.exception))
                self.assertNotIn(str(self.root), str(e.exception))

    def test_a_stale_store_beside_the_file_is_not_read(self):
        with records.open_store(self.pc) as st:
            put_record(st.db, "old", 9, hero_units(1, 2, 3, 4, 5))
            fetched(st.db, 40, "old", ME)
            st.db.commit()
        with self.assertRaises(RuntimeError):  # nor without the file
            ls.load_formations([9], self.pc)
        self.send()
        self.assertEqual([f[0] for f in ls.load_formations([9], self.pc)], ["a", "b"])
        self.assertEqual(ls.fetched_groups({9, 40}, ME, self.pc), {9})

    def test_the_store_wins_where_it_is(self):
        rf.write(self.mac)
        self.add("new", 9, 5, 6, 7, 8, 9)
        self.assertEqual([f[0] for f in ls.load_formations([9], self.mac)], ["a", "b", "new"])
        rf.path_of(self.mac).write_text("{", encoding="utf-8")
        self.assertEqual(len(ls.load_formations(None, self.mac)), 5)
        self.assertEqual(ls.fetched_groups({9, 3}, ME, self.mac), {9})

    def test_neither_store_nor_file(self):
        bare = self.root / "bare" / "history"
        self.assertEqual(ls.load_formations(None, bare), [])
        self.assertEqual(ls.fetched_groups({9}, ME, bare), set())
        self.assertFalse(bare.parent.exists())

    def test_no_groups_reads_no_file(self):
        with mock.patch.object(rf, "load", side_effect=AssertionError("read")):
            self.assertEqual(ls.load_formations([], self.pc), [])
            self.assertEqual(ls.load_formations(iter([]), self.pc), [])
            self.assertEqual(ls.fetched_groups(set(), ME, self.pc), set())

    def test_fetched_groups_of_the_file(self):
        self.send()
        every = {3, 9, 40, 77, 999}
        for uid, want in ((ME, {9, 77}), (OTHER, {3}), (99, set())):  # another account's and a --to fetch do not count
            self.assertEqual(ls.fetched_groups(every, uid, self.pc), want)
            self.assertEqual(ls.fetched_groups(every, uid, self.mac), want)
        self.assertEqual(ls.fetched_groups({3}, ME, self.pc), set())

    def test_the_variable_counts_as_spool_only(self):
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_SPOOL_ONLY": "1"}):
            with self.assertRaises(RuntimeError):
                ls.load_formations([9], self.mac)
            self.assertEqual((rf.write(self.mac), rf.stale(self.mac)), (False, False))
            self.assertFalse(rf.path_of(self.mac).exists())
        rf.write(self.mac)
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_SPOOL_ONLY": "1"}):
            self.assertEqual(len(ls.load_formations([9], self.mac)), 2)

    def test_inside_the_repository(self):
        for f in (rf.write, rf.stale, rf.load, rf.newest_fetch):
            with self.assertRaises(InsideRepoError):
                f(REPO_ROOT / "history")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rf.main(["write", "--dir", str(REPO_ROOT / "history")]), 2)


class WriterTest(Base):
    def test_the_default_place(self):
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(self.mac)}):
            self.assertTrue(rf.write())
        self.assertTrue((self.mac.parent / "modes" / "state" / "record-formations.json").is_file())

    def test_twice_leaves_the_file_alone(self):
        self.assertTrue(rf.stale(self.mac))
        self.assertTrue(rf.write(self.mac))
        file = rf.path_of(self.mac)
        os.utime(file, (1_000_000, 1_000_000))
        before = (file.read_bytes(), file.stat().st_mtime_ns)
        self.assertFalse(rf.stale(self.mac))
        self.assertFalse(rf.write(self.mac))
        self.assertEqual((file.read_bytes(), file.stat().st_mtime_ns), before)
        self.add("new", 9, 5, 6, 7, 8, 9)
        self.assertTrue(rf.stale(self.mac))
        self.assertTrue(rf.write(self.mac))
        self.assertFalse(rf.stale(self.mac))
        self.assertNotEqual(file.read_bytes(), before[0])
        self.assertEqual([p.name for p in file.parent.iterdir()], [file.name])  # no half file left

    def test_a_write_that_fails_leaves_nothing(self):
        def boom(tmp, file):
            self.assertTrue(Path(tmp).is_file())
            self.assertEqual(Path(tmp).parent, self.mac)  # not in modes/state, which travels
            raise KeyboardInterrupt
        with mock.patch.object(rf.os, "replace", boom), self.assertRaises(KeyboardInterrupt):
            rf.write(self.mac)
        self.assertEqual(list(rf.path_of(self.mac).parent.iterdir()), [])
        self.assertFalse(list(self.mac.glob("*.tmp")))

    def test_a_store_without_the_tables(self):
        import sqlite3
        base = self.root / "bare" / "history"
        base.mkdir(parents=True)
        con = sqlite3.connect(base / "battles.db")
        con.execute("CREATE TABLE other (x)")
        con.commit()
        con.close()
        self.assertTrue(rf.write(base))
        self.assertEqual(rf.load(base), {})
        self.assertIsNone(rf.newest_fetch(base))
        (base / "SPOOL_ONLY").touch()
        self.assertEqual(ls.load_formations(None, base), [])

    def test_a_machine_without_a_store(self):
        self.assertEqual((rf.write(self.pc), rf.stale(self.pc)), (False, False))
        self.assertFalse(rf.path_of(self.pc).parent.exists())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(rf.main(["write", "--dir", str(self.pc)]), 1)
        self.assertIn("no history store of its own", err.getvalue())

    def test_the_lines_hold_counts_and_times_only(self):
        self.send()
        for base in (self.mac, self.pc):
            self.assertEqual(rf.line(ls.load_formations(None, base), base),
                             "record formations: 3 groups, 4 formations, newest fetch 1970-01-01 00:02 UTC")
        self.assertEqual(rf.line([], self.root / "bare" / "history"),
                         "record formations: 0 groups, 0 formations, newest fetch none")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rf.main(["write", "--dir", str(self.mac)]), 0)
            self.assertEqual(rf.main(["check", "--since", "2026-01-01", "--dir", str(self.mac)]), 0)
        self.assertEqual(out.getvalue().splitlines(), [
            "record formations: 3 groups, 4 formations, newest fetch 1970-01-01 00:02 UTC; the file is unchanged",
            "result files with record candidates since 2026-01-01 00:00: 0; used the newest stored formations: 0; an older "
            "state: 0"])


class CheckTest(Base):
    def setUp(self):
        super().setUp()
        with records.open_store(self.mac) as st:
            for bt_id, s in (("a", 1_000), ("b", 2_000), ("d", 1_000)):
                sighted(st.db, bt_id, s * 1000)
            sighted(st.db, "z", 1)  # of no formation
            st.db.execute("UPDATE record_sightings SET stream = bt_id")
            st.db.commit()
        self.forms = {f[0]: f for f in ls.load_formations(None, self.mac)}

    def result(self, name, written, ids, groups=(9,), work="afk-work", doc=None):
        folder = self.mac.parent.parent / work / "lineup"
        folder.mkdir(exist_ok=True, parents=True)
        doc = doc or {"inputs": {"records": {"forms": ls.forms_digest([self.forms[i] for i in ids])}},
                      "stages": {str(n): {"group": g} for n, g in enumerate(groups)}}
        (folder / name).write_text(json.dumps(doc), encoding="utf-8")
        os.utime(folder / name, (written, written))

    def check(self, since="1970-01-01"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rf.main(["check", "--since", since, "--dir", str(self.mac)])
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        return code, [int(n) for n in re.findall(r": (\d+)", out.getvalue().split(" since ")[1][16:])]

    def test_the_three_counts(self):
        self.result("new.json", 3_000, "ab")
        self.result("before.json", 1_500, "a")  # b came after it was written
        self.result("two.json", 3_000, "abd", groups=(9, 40), work="afk-work-hotupdate")
        self.assertEqual(self.check(), (0, [3, 3, 0]))
        self.result("old.json", 3_000, "a", work="afk-work-hotupdate")
        self.assertEqual(self.check(), (1, [4, 3, 1]))
        self.result("other.json", 3_000, "b")  # no state the store was ever in
        self.assertEqual(self.check(), (1, [5, 3, 1, 1]))
        self.assertEqual(self.check("1970-01-01T00:45"), (1, [4, 2, 1, 1]))  # from 2,700 s on
        self.assertEqual(self.check("1970-01-01T01:00"), (0, [0, 0, 0]))

    def test_files_that_are_no_such_result(self):
        self.result("none.json", 3_000, "", doc={"inputs": {"seeds": 3}, "stages": {}})
        self.result("list.json", 3_000, "", doc=[1])
        (self.mac.parent / "lineup" / "cut.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.check(), (0, [0, 0, 0]))

    def test_bad_use(self):
        for args in ([], ["check"], ["check", "--since", "yesterday"]):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                rf.main(args)
            self.assertEqual(e.exception.code, 2)


class RealStoreTest(unittest.TestCase):
    def test_the_file_of_the_real_store(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("GAMELAB_HISTORY_DIR", None)  # tests/conftest.py points it at an empty folder
            base = history.history_dir(cli=True)
        if not rf.has_store(base):
            self.skipTest("no history store")
        with rf.open_store(base) as store, tempfile.TemporaryDirectory() as t:
            want = records.formations(store, None)
            there = Path(t) / "history"
            there.mkdir()
            (there / "SPOOL_ONLY").touch()
            rf.path_of(there).parent.mkdir(parents=True)
            rf.path_of(there).write_bytes(rf.build(store))
            self.assertEqual(ls.load_formations(None, there), want)


if __name__ == "__main__":
    unittest.main()
