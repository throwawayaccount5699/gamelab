"""`tools.history compare OTHER`: which rows of another store this one lacks (made-up stores, temporary folders)."""
import contextlib
import io
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools import history as h


class Compare(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.here, self.there = Path(t.name) / "here", Path(t.name) / "there"
        with h.Store(self.here) as st:
            st.db.execute("INSERT INTO runs (run_id, tool) VALUES ('aa', 't')")
            for n in range(5):
                self.battle(st.db, n)
            st.db.execute("INSERT INTO blobs VALUES ('s', 'hero', x'00')")
            for _ in range(2):  # past_results has no key: two equal rows are two rows
                st.db.execute("INSERT INTO past_results (file, stage) VALUES ('f', '1')")
        shutil.copytree(self.here, self.there)

    def battle(self, db, n, result=1):
        db.execute("INSERT INTO battles (battle_key, result, damage, battle_secs) VALUES (?,?,?,NULL)",
                   (f"k{n}", result, n))
        db.execute("INSERT INTO sightings (battle_key, run_id, pid, seq) VALUES (?,'aa',1,?)", (f"k{n}", n))

    @contextlib.contextmanager
    def edit(self, folder):
        with h.Store(folder) as st:
            yield st.db

    def compare(self, other=None):
        """(exit code, {table: (rows only here, rows only there)}, output); both folders must stay as they were."""
        def state():
            return {p: p.read_bytes() for d in (self.here, self.there) for p in d.rglob("*") if p.is_file()}
        before, out = state(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = h.main(["--dir", str(self.here), "compare", str(other or self.there)])
        self.assertEqual(state(), before, "compare changed a file or left one")
        rows = {}
        for line in out.getvalue().splitlines():
            if ": only here " in line:
                name, _, rest = line.partition(": only here ")
                a, b = rest.split(", only there ")
                rows[name] = (int(a), int(b))
        return code, rows, out.getvalue()

    def test_equal_stores(self):
        code, rows, out = self.compare()
        self.assertEqual(code, 0, out)
        self.assertEqual(rows, dict.fromkeys(
            ("battles", "blobs", "conflicts", "past_files", "past_results", "runs", "sightings"), (0, 0)))
        self.assertIn("shared battles 5, with another result 0", out)

    def test_one_battle_more_there(self):
        with self.edit(self.there) as db:
            self.battle(db, 9)
        code, rows, out = self.compare()
        self.assertEqual(code, 1, out)
        self.assertEqual((rows["battles"], rows["sightings"], rows["runs"]), ((0, 1), (0, 1), (0, 0)))

    def test_one_battle_more_here(self):
        with self.edit(self.here) as db:
            self.battle(db, 9)
        code, rows, out = self.compare()
        self.assertEqual(code, 0, out)
        self.assertEqual(rows["battles"], (1, 0))

    def test_the_same_key_with_another_result(self):
        for column, value in (("result", 2), ("damage", 77), ("battle_secs", 3.5), ("result", None)):
            with self.subTest(column=column, value=value):
                with self.edit(self.there) as db:
                    db.execute("DROP TRIGGER battles_no_update")
                    old = db.execute(f"SELECT {column} FROM battles WHERE battle_key='k1'").fetchone()[0]
                    db.execute(f"UPDATE battles SET {column}=? WHERE battle_key='k1'", (value,))
                code, rows, out = self.compare()
                self.assertEqual(code, 1, out)
                self.assertEqual(rows["battles"], (0, 0))
                self.assertIn("shared battles 5, with another result 1", out)
                with self.edit(self.there) as db:
                    db.execute("DROP TRIGGER battles_no_update")
                    db.execute(f"UPDATE battles SET {column}=? WHERE battle_key='k1'", (old,))

    def test_a_table_without_a_key_counts_equal_rows(self):
        with self.edit(self.there) as db:
            db.execute("INSERT INTO past_results (file, stage) VALUES ('f', '1')")
        code, rows, out = self.compare()
        self.assertEqual((code, rows["past_results"]), (1, (0, 1)), out)

    def test_a_table_only_there(self):
        with self.edit(self.there) as db:
            db.execute("CREATE TABLE extra (a PRIMARY KEY)")
            db.execute("INSERT INTO extra VALUES (1)")
        code, rows, out = self.compare()
        self.assertEqual((code, rows["extra"]), (1, (0, 1)), out)

    def test_other_may_be_the_file(self):
        self.assertEqual(self.compare(self.there / "battles.db")[0], 0)

    def spool(self, folder):
        (folder / "spool").mkdir()
        (folder / "spool" / "ab-1.jsonl").write_text("{}\n")

    def test_spool_files_there_are_in_no_store_so_nothing_is_proven(self):
        self.spool(self.there)
        for other in (self.there, self.there / "battles.db"):
            code, _, out = self.compare(other)
            self.assertEqual(code, 1, out)
            self.assertIn("spool files not merged: 0 here, 1 there", out)
            self.assertNotIn("holds every row", out)

    def test_spool_files_here_are_no_loss(self):
        self.spool(self.here)
        code, _, out = self.compare()
        self.assertEqual(code, 0, out)
        self.assertIn("spool files not merged: 1 here, 0 there", out)

    def linked(self):
        folder = self.there.parent / "linked"
        folder.mkdir()
        (folder / "battles.db").symlink_to(self.there / "battles.db")
        return folder

    def test_a_wal_behind_a_linked_file_is_found(self):
        with self.edit(self.there) as db:
            db.execute("PRAGMA journal_mode=WAL")
        folder = self.linked()
        (self.there / "battles.db-wal").write_bytes(b"x")
        for other in (folder, folder / "battles.db"):
            with self.subTest(other=other.name):
                code, _, out = self.compare(other)
                self.assertEqual(code, 2, out)
                self.assertIn("-wal", out)

    def test_spool_files_beside_the_link_and_beside_the_file_both_count(self):
        folder = self.linked()
        self.spool(folder)
        self.spool(self.there)
        code, _, out = self.compare(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("spool files not merged: 0 here, 2 there", out)

    def page(self, folder, name):
        """(start, size) of the first page of a table or index in the file."""
        with self.edit(folder) as db:
            size = db.execute("PRAGMA page_size").fetchone()[0]
            root = db.execute("SELECT rootpage FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
        return (root - 1) * size, size

    def test_a_damaged_store_is_named_and_proves_nothing(self):
        def hide_from_index(page):
            self.assertEqual(page.count(b"k3"), 1)
            return page.replace(b"k3", b"k7")

        def overwrite(page):
            return b"\xa5" * len(page)
        for folder in (self.here, self.there):
            for name, damage in (("sqlite_autoindex_battles_1", hide_from_index), ("battles", overwrite)):
                with self.subTest(store=folder.name, damaged=name):
                    file = (folder / "battles.db").resolve()
                    at, size = self.page(folder, name)
                    whole = file.read_bytes()
                    file.write_bytes(whole[:at] + damage(whole[at:at + size]) + whole[at + size:])
                    code, _, out = self.compare()
                    file.write_bytes(whole)
                    self.assertEqual(code, 2, out)
                    self.assertIn(f"{file} is damaged", out)

    def test_a_column_only_there(self):
        for table in ("battles", "past_results"):  # with a key and without
            with self.subTest(table=table):
                with self.edit(self.there) as db:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN more")
                code, rows, out = self.compare()
                self.assertEqual(code, 1, out)
                self.assertEqual(rows[table], (0, 0))
                self.assertIn(f"{table}: columns only there: more", out)

    def test_a_column_only_here_is_no_loss_in_a_table_with_a_key(self):
        with self.edit(self.here) as db:
            db.execute("ALTER TABLE runs ADD COLUMN more")
        self.assertEqual(self.compare()[0], 0)

    def test_a_table_without_a_key_that_lacks_a_column_there_is_refused(self):
        with self.edit(self.here) as db:
            db.execute("ALTER TABLE past_results ADD COLUMN more")
        code, _, out = self.compare()
        self.assertEqual(code, 2, out)
        self.assertIn("past_results", out)

    def test_another_key_is_refused(self):
        for folder, key in ((self.here, "a"), (self.there, "b")):
            with self.edit(folder) as db:
                db.execute(f"CREATE TABLE extra (a, b, PRIMARY KEY ({key}))")
        code, _, out = self.compare()
        self.assertEqual(code, 2, out)
        self.assertIn("extra has another key", out)

    def test_another_schema_version_is_refused(self):
        with self.edit(self.there) as db:
            db.execute("PRAGMA user_version = 2")
        code, _, out = self.compare()
        self.assertEqual(code, 2, out)
        self.assertIn("schema version 2", out)

    def test_a_store_without_battles_is_refused(self):
        for folder in (self.here, self.there):
            with self.subTest(store=folder.name):
                whole = (folder / "battles.db").read_bytes()
                with self.edit(folder) as db:
                    db.execute("DROP TABLE battles")
                code, _, out = self.compare()
                (folder / "battles.db").write_bytes(whole)
                self.assertEqual(code, 2, out)
                self.assertIn("without a battles table", out)

    def add_null(self, folder, result):
        with self.edit(folder) as db:
            db.execute("INSERT INTO battles (battle_key, result) VALUES (NULL, ?)", (result,))
            db.execute("INSERT INTO sightings (battle_key, run_id, pid, seq) VALUES ('k0', NULL, 1, 1)")

    def test_rows_with_a_null_in_the_key(self):
        for folder, results in ((self.here, (1, 2)), (self.there, (2, 1))):
            for r in results:
                self.add_null(folder, r)
        code, rows, out = self.compare()
        self.assertEqual((code, rows["battles"], rows["sightings"]), (0, (0, 0), (0, 0)), out)
        self.assertIn("shared battles 7, with another result 0", out)
        self.add_null(self.there, 1)  # SQLite lets a second NULL key in, so one row more is one row lost
        code, rows, out = self.compare()
        self.assertEqual((code, rows["battles"], rows["sightings"]), (1, (0, 1), (0, 1)), out)
        self.add_null(self.here, 5)  # as many rows as there, one with another result
        code, rows, out = self.compare()
        self.assertEqual(code, 1, out)
        self.assertEqual(rows["battles"], (1, 1), out)

    def test_a_numbered_table_is_compared_by_content(self):
        for folder, text in ((self.here, "x"), (self.there, "y")):
            with self.edit(folder) as db:
                db.execute("CREATE TABLE extra (id INTEGER PRIMARY KEY, text)")
                db.execute("INSERT INTO extra VALUES (1, 'same'), (2, ?)", (text,))
        code, rows, out = self.compare()
        self.assertEqual((code, rows["extra"]), (1, (0, 0)), out)
        self.assertIn("extra: differ, 1 of 1 shown: [2]", out)

    def test_up_to_twenty_keys_are_named(self):
        with self.edit(self.there) as db:
            db.execute("DROP TRIGGER battles_no_update")
            db.execute("UPDATE battles SET result=2 WHERE battle_key='k1'")
            for n in range(100, 125):
                self.battle(db, n)
            db.execute("INSERT INTO past_results (file, stage) VALUES ('g', '2')")
        code, rows, out = self.compare()
        self.assertEqual((code, rows["battles"]), (1, (0, 25)), out)
        lines = [x for x in out.splitlines() if x.startswith("battles: only there, 20 of 25 shown: ")]
        self.assertEqual(len(lines), 1, out)
        self.assertEqual(lines[0].count('["k'), 20)
        self.assertIn('battles: differ, 1 of 1 shown: ["k1"]', out)
        self.assertRegex(out, r'past_results: only there, 1 of 1 shown: \["g",')

    def test_the_files_are_opened_so_that_a_write_fails(self):
        db = sqlite3.connect("file::memory:", uri=True, isolation_level=None)
        self.addCleanup(db.close)
        h._attach_ro(db, "here", (self.here / "battles.db").resolve())
        with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
            db.execute("CREATE TABLE here.t (a)")

    def test_a_store_in_wal_mode_gets_no_file_beside_it(self):
        with self.edit(self.there) as db:
            db.execute("PRAGMA journal_mode=WAL")
        self.assertEqual(self.compare()[0], 0)
        (self.there / "battles.db-wal").write_bytes(b"x")  # changes that a read-only look cannot see
        code, _, out = self.compare()
        self.assertEqual(code, 2, out)

    def test_what_cannot_be_compared_is_no_loss_and_no_proof(self):
        empty = self.there.parent / "empty.db"
        empty.write_bytes(b"")
        for other in (self.there / "nothing", empty, self.here):  # a store against itself proves nothing
            with self.subTest(other=other.name):
                self.assertEqual(self.compare(other)[0], 2)
        self.assertFalse((self.there / "nothing").exists())


if __name__ == "__main__":
    unittest.main()
