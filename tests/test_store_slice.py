"""tools.store_slice: the files that carry a part of the history store, and the store made from them (ENV-12).
Synthetic stores only."""
import base64
import contextlib
import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pc  # noqa: E402
import pc_remote  # noqa: E402
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)
from tools import history, push, records, store_slice  # noqa: E402

RUN_A, RUN_B = "aaaa000000000001", "bbbb000000000002"


def add_run(db, run_id, **over):
    row = {"tool": "stage_pngs", "argv": '["--captures","/home/' 'somebody/streams"]', "pid": 4242, "host": "some-host",
           "machine": "some-machine", "started_at": 1000, "finished_at": 2000, "uid": 7, "account_state": "s1",
           "login_ms": 5, "pack_hash": "p1", "engine_digest": "e1", "ults": '"backstage"', "buff": "[null,null]",
           "options": '{"pool":"1,2,3","what_if":null}', "seed_list": "[11,12]", "stages": '{"501":2,"502":2}', **over}
    db.execute(f"INSERT INTO runs (run_id, {', '.join(row)}) VALUES (?{',?' * len(row)})", [run_id, *row.values()])


def add_battle(db, key, **over):
    row = {"battle_key": key, "input_hash": "i" + key, "pack_hash": "p1", "engine_digest": "e1", "grp": 9, "rule": 2,
           "seed": 11, "ults": '"backstage"', "uid": 7, "account_state": "s1", "team_key": "1-2",
           "units": '[["hero",1,3],["hero",2,5]]', "hero_blobs": '["h1","h1"]', "data_blob": "d1", "team_blob": "t1",
           "result": 1, "damage": 2 ** 60 + 1, "battle_secs": 9.300000000000001, **over}
    db.execute(f"INSERT INTO battles ({', '.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def see(db, key, run_id, seq, stage="501", site="team"):
    db.execute("INSERT INTO sightings VALUES (?,?,?,?,?,?,?,?,?)",
               (key, run_id, 77, seq, "optimizer", site, stage, 2, None))


def fill(base):
    with records.open_store(base) as st:
        db = st.db
        add_run(db, RUN_A)
        add_run(db, RUN_B, finished_at=None, started_at=1500)
        for i, key in enumerate(("k3", "k1", "k2")):  # not in the order of their keys
            add_battle(db, key, seed=11 + i, error="host error" if key == "k2" else None)
            see(db, key, RUN_A, i + 1)
        see(db, "k1", RUN_A, 4, stage="502")  # one battle at two stages
        see(db, "k1", RUN_B, 1)
        add_battle(db, "k9")
        see(db, "k9", RUN_A, 5, site="screen")
        for sha, kind in (("h1", "hero"), ("d1", "btdata_base"), ("t1", "team_template"), ("r1", "btrecord")):
            db.execute("INSERT INTO blobs VALUES (?,?,?)", (sha, kind, b"\x00\xff" + sha.encode()))
        db.execute("INSERT INTO share_lineups VALUES (3, 5, 'e2', 'x', 9, 1, 2, 3, 4, 0, '[]', '[]', '[]', '[]')")
        db.execute("INSERT INTO share_lineups VALUES (3, 5, 'e1', 'y', 9, 1, 2, 3, 4, 0, '[]', '[]', '[]', '[]')")
        db.execute("INSERT INTO share_sightings VALUES ('e2', 'cap', '000_dn.bin', 1, 0, 100)")


def query(base, sql, args=()):
    db = sqlite3.connect(Path(base) / "battles.db")
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def change(base, *statements):
    db = sqlite3.connect(Path(base) / "battles.db")
    try:
        with db:
            for s in statements:
                s(db) if callable(s) else db.execute(s)
    finally:
        db.close()


def content(base):
    """Every row of the tables a slice carries, and the schema."""
    out = {"schema": sorted(query(base, "SELECT type, name, sql FROM sqlite_master"), key=str)}
    for table, cols in (("runs", store_slice.RUN_COLS), ("battles", store_slice.BATTLE_COLS),
                        ("sightings", store_slice.SIGHTING_COLS), ("blobs", ("sha256", "kind", "data")),
                        *store_slice.SHARE_COLS.items()):
        out[table] = sorted(query(base, f"SELECT {', '.join(cols)} FROM {table}"), key=str)
    return out


def state(folder):
    return {p.relative_to(folder).as_posix(): (p.stat().st_mtime_ns, p.stat().st_ino)
            for p in Path(folder).rglob("*") if p.is_file()}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.hist = self.work / "history"
        self.slice = self.hist / "slice"
        self.other = self.work / "other"

    def changed(self, before):
        after = state(self.slice)
        return {rel for rel in {*before, *after} if before.get(rel) != after.get(rel)}

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = store_slice.main([*args, "--dir", str(self.hist)])
        return code, out.getvalue(), err.getvalue()


class SyncTest(Base):
    def test_no_store(self):
        code, out, err = self.cli("sync")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no history store", err)
        self.assertFalse(self.slice.exists())

    def test_missing_tables_are_named(self):
        self.hist.mkdir()
        change(self.hist, "CREATE TABLE x (y)")
        code, _, err = self.cli("sync")
        self.assertEqual(code, 1)
        self.assertIn("runs, battles, sightings, blobs, share_lineups, share_sightings", err)
        self.assertFalse(self.slice.exists())

    def test_a_store_without_the_share_tables(self):
        with history.Store(self.hist):
            pass
        code, _, err = self.cli("sync")
        self.assertEqual(code, 1)
        self.assertIn("no table share_lineups, share_sightings", err)

    def test_the_files_and_what_stays_behind(self):
        fill(self.hist)
        code, out, _ = self.cli("sync")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^slice: 7 files, \d+\.\d MB; 7 written, 0 removed; \d+ s\n$")
        self.assertEqual(set(state(self.slice)), {
            "runs.jsonl", "blobs.jsonl", "shares.jsonl", "index.json", f"team/501/{RUN_A}.jsonl",
            f"team/501/{RUN_B}.jsonl", f"team/502/{RUN_A}.jsonl"})
        text = "".join(p.read_text(encoding="utf-8") for p in self.slice.rglob("*.json*"))
        for word in ("somebody", "some-host", "some-machine", "4242", "argv", "btrecord", "k9"):
            self.assertNotIn(word, text)
        runs = [json.loads(x) for x in (self.slice / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(set(runs[0]), set(store_slice.RUN_COLS))
        rows = [json.loads(x) for x in
                (self.slice / f"team/501/{RUN_A}.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["battle_key"] for r in rows], ["k3", "k1", "k2"])  # by rowid

    def test_the_text_is_canonical(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        for p in self.slice.rglob("*.json*"):
            data = p.read_bytes()
            self.assertNotIn(b"\r", data)
            self.assertEqual(data, b"".join(store_slice._dump(json.loads(x)).encode() for x in data.splitlines()))

    def test_no_name_is_an_archive_or_refused_by_the_transfer(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        for rel in state(self.slice):
            self.assertFalse(rel.lower().endswith(pc_remote.ARCHIVES), rel)
            self.assertTrue(pc_remote.allowed(f"afk-work/history/slice/{rel}"), rel)

    def test_a_second_sync_rewrites_nothing(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        before = state(self.slice)
        with mock.patch.object(store_slice, "_team_file", side_effect=AssertionError("read again")):
            self.assertEqual(store_slice.sync(self.hist)["written"], 0)
        self.assertEqual(state(self.slice), before)

    def test_rows_read_again_without_the_index_rewrite_only_the_index(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        before = state(self.slice)
        doc = json.loads((self.slice / "index.json").read_text(encoding="utf-8"))
        for e in doc["files"].values():
            e["last"] += 1000  # as after a VACUUM, which may number the rows anew
        (self.slice / "index.json").write_text(json.dumps(doc), encoding="utf-8")
        store_slice.sync(self.hist)
        self.assertEqual(self.changed(before), {"index.json"})

    def test_new_rows_of_one_run_rewrite_one_file_and_the_index(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        before = state(self.slice)
        change(self.hist, lambda db: add_battle(db, "k5"), lambda db: see(db, "k5", RUN_B, 2))
        self.assertEqual(store_slice.sync(self.hist)["written"], 2)
        self.assertEqual(self.changed(before), {f"team/501/{RUN_B}.jsonl", "index.json"})

    def test_a_changed_finished_at_rewrites_the_runs_only(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        before = state(self.slice)
        change(self.hist, f"UPDATE runs SET finished_at = 3000 WHERE run_id = '{RUN_B}'")
        store_slice.sync(self.hist)
        self.assertEqual(self.changed(before), {"runs.jsonl"})

    def test_a_file_that_is_gone_or_cut_is_written_again(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        want = {rel: (self.slice / rel).read_bytes() for rel in state(self.slice)}
        (self.slice / f"team/501/{RUN_A}.jsonl").unlink()
        cut = self.slice / f"team/502/{RUN_A}.jsonl"
        cut.write_bytes(cut.read_bytes()[:-5])
        self.assertEqual(store_slice.sync(self.hist)["written"], 2)
        self.assertEqual({rel: (self.slice / rel).read_bytes() for rel in state(self.slice)}, want)

    def test_a_file_whose_rows_went_is_removed(self):
        fill(self.hist)
        store_slice.sync(self.hist)
        change(self.hist, "DELETE FROM sightings WHERE stage = '502'")
        self.assertEqual(store_slice.sync(self.hist)["removed"], 1)
        self.assertNotIn(f"team/502/{RUN_A}.jsonl", state(self.slice))

    def test_a_stage_that_cannot_name_a_folder(self):
        for stage in ("../x", "a b", "", "50.1", None, "a/b"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                fill(tmp)
                change(tmp, lambda db: see(db, "k1", RUN_B, 9, stage=stage))
                with self.assertRaisesRegex(store_slice.SliceError, "cannot name a folder") as e:
                    store_slice.sync(tmp)
                self.assertEqual(e.exception.code, 1)
                self.assertFalse((Path(tmp) / "slice").exists())

    def test_a_stage_with_letters(self):
        fill(self.hist)
        change(self.hist, lambda db: see(db, "k1", RUN_B, 9, stage="A-1_b"))
        store_slice.sync(self.hist)
        self.assertIn(f"team/A-1_b/{RUN_B}.jsonl", state(self.slice))

    def test_a_path_stops_the_sync(self):
        for sql in ("UPDATE runs SET options = '{\"pool\":\"/home/" "somebody/pool.txt\"}'",
                    "UPDATE runs SET options = '{\"pool\":\"~/pool.txt\"}'",
                    "UPDATE runs SET options = '{\"pool\":\"C:\\\\\\\\Users\\\\\\\\x\"}'",
                    "UPDATE share_lineups SET control = '/mnt/x/y'"):
            with self.subTest(sql=sql), tempfile.TemporaryDirectory() as tmp:
                fill(tmp)
                change(tmp, sql)
                with self.assertRaisesRegex(store_slice.SliceError, "holds a path") as e:
                    store_slice.sync(tmp)
                self.assertNotIn("somebody", str(e.exception))
                self.assertFalse((Path(tmp) / "slice").exists())

    def test_a_path_in_an_error_text_stops_the_sync(self):
        fill(self.hist)
        change(self.hist, lambda db: add_battle(db, "k6", error="no file at /home/" "somebody/x.lua"),
               lambda db: see(db, "k6", RUN_B, 9))
        with self.assertRaisesRegex(store_slice.SliceError, "a row of battles holds a path"):
            store_slice.sync(self.hist)
        self.assertFalse((self.slice / "index.json").exists())
        self.assertEqual([p for p in state(self.slice) if p.endswith(".new")], [])

    def test_text_that_is_no_path(self):
        for text in ("Src/Battle/unit.lua:12: attempt", "won 3/4 or 5 / 6", "a -> b", "[\"x\"]"):
            self.assertFalse(store_slice.names_a_path(store_slice._dump({"error": text})), text)

    def test_a_sighting_without_its_battle(self):
        fill(self.hist)
        change(self.hist, lambda db: see(db, "nowhere", RUN_B, 9))
        with self.assertRaisesRegex(store_slice.SliceError, "2 sightings and 1 battles"):
            store_slice.sync(self.hist)

    def test_a_merge_during_the_sync_waits_for_the_next_one(self):
        fill(self.hist)
        real, calls = store_slice._team_file, []

        def grow(*args):
            if not calls:
                change(self.hist, lambda db: add_battle(db, "k5"), lambda db: see(db, "k5", RUN_B, 2),
                       f"UPDATE runs SET finished_at = 3000 WHERE run_id = '{RUN_B}'")
            calls.append(1)
            return real(*args)

        with mock.patch.object(store_slice, "_team_file", grow):
            store_slice.sync(self.hist)
        store_slice.build(self.slice, self.other)
        sql = "SELECT r.finished_at, COUNT(*) FROM runs r JOIN sightings s USING (run_id) WHERE run_id = ?"
        self.assertEqual(query(self.other, sql, (RUN_B,)), [(None, 1)])  # not finished with rows missing
        store_slice.sync(self.hist)
        store_slice.build(self.slice, self.other)
        self.assertEqual(query(self.other, sql, (RUN_B,)), [(3000, 2)])

    def test_the_store_is_not_written(self):
        fill(self.hist)
        before = (self.hist / "battles.db").read_bytes()
        store_slice.sync(self.hist)
        self.assertEqual((self.hist / "battles.db").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.hist.iterdir()), ["battles.db", "slice"])

    def test_inside_the_repository(self):
        inside = Path(store_slice.REPO_ROOT) / "history-of-a-test"
        for command in ("sync", "build"):
            with self.subTest(command=command), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(store_slice.main([command, "--dir", str(inside)]), 2)
        self.assertFalse(inside.exists())

    def test_a_slice_folder_that_leads_into_the_repository(self):
        fill(self.hist)
        self.slice.symlink_to(Path(store_slice.REPO_ROOT) / "docs", target_is_directory=True)
        for command in ("sync", "build"):
            self.assertEqual(self.cli(command)[0], 2, command)

    def test_every_column_is_known(self):
        """A new column of the store must be put in one of the lists before anything travels."""
        self.assertEqual({"run_id", *history.RUN_COLS, "spooled", "inserted", "duplicates", "conflicts"},
                         {*store_slice.RUN_COLS, *store_slice.LOCAL_RUN_COLS})
        with records.open_store(self.hist) as st:
            for table, cols in (("battles", store_slice.BATTLE_COLS), ("sightings", store_slice.SIGHTING_COLS),
                                *store_slice.SHARE_COLS.items()):
                self.assertEqual(tuple(r[1] for r in st.db.execute(f"PRAGMA table_info({table})")), cols)


class BuildTest(Base):
    def setUp(self):
        super().setUp()
        fill(self.hist)
        store_slice.sync(self.hist)

    def build(self):
        return store_slice.build(self.slice, self.other)

    def assertRefused(self, regex, code=1):
        with self.assertRaisesRegex(store_slice.SliceError, regex) as e:
            self.build()
        self.assertEqual(e.exception.code, code)

    def test_the_built_store_holds_the_same_rows(self):
        self.assertEqual(self.build()["how"], "new")
        want, got = content(self.hist), content(self.other)
        want["battles"] = [r for r in want["battles"] if r[0] != "k9"]  # sighted at another site only
        want["sightings"] = [r for r in want["sightings"] if r[0] != "k9"]
        want["blobs"] = [r for r in want["blobs"] if r[1] != "btrecord"]
        self.assertEqual(got, want)
        self.assertEqual(query(self.other, "SELECT DISTINCT argv, pid, host, machine FROM runs"), [(None,) * 4])
        self.assertEqual(query(self.other, "SELECT entry_sha FROM share_lineups ORDER BY rowid"), [("e2",), ("e1",)])
        self.assertEqual(query(self.other, "PRAGMA user_version"), [(history.SCHEMA_VERSION,)])
        self.assertEqual(sorted(p.name for p in self.other.iterdir()), ["battles.db", "slice.lock", "slice.stamp"])

    def test_a_battle_of_two_stages_is_in_both_files_and_once_in_the_store(self):
        for stage in ("501", "502"):
            self.assertIn('"battle_key":"k1"', (self.slice / f"team/{stage}/{RUN_A}.jsonl").read_text(encoding="utf-8"))
        self.build()
        self.assertEqual(query(self.other, "SELECT COUNT(*) FROM battles WHERE battle_key = 'k1'"), [(1,)])
        self.assertEqual(query(self.other, "SELECT stage, run_id FROM sightings WHERE battle_key = 'k1' ORDER BY 1, 2"),
                         [("501", RUN_A), ("501", RUN_B), ("502", RUN_A)])

    def test_the_push_plan_reads_the_same_rows(self):
        self.build()
        got = []
        for base in (self.hist, self.other):
            with mock.patch.dict(os.environ, {history.HISTORY_ENV: str(base)}), push.open_store() as db:
                got.append((push.search_runs(db), [push.stored_battles(db, s) for s in (501, 502)]))
        self.assertEqual(got[0], got[1])
        self.assertEqual(len(got[0][1][0]), 3)

    def test_a_second_build_does_nothing(self):
        self.build()
        before = state(self.other)
        self.assertEqual(self.build(), {"files": 6, "loaded": 0, "how": "unchanged"})
        self.assertEqual(state(self.other), before)

    def test_new_files_are_added(self):
        self.build()
        new = "cccc000000000003"
        change(self.hist, lambda db: add_run(db, new), lambda db: add_battle(db, "k7"),
               lambda db: see(db, "k7", new, 1), lambda db: see(db, "k1", new, 2))
        store_slice.sync(self.hist)
        self.assertEqual(self.build(), {"files": 7, "loaded": 2, "how": "added"})  # the runs and the new team file
        fresh = self.work / "fresh"
        store_slice.build(self.slice, fresh)
        self.assertEqual(content(self.other), content(fresh))
        self.assertEqual(self.build()["how"], "unchanged")

    def new_run(self):
        """One more run with one battle, synced: the next build only adds."""
        new = "cccc000000000003"
        change(self.hist, lambda db: add_run(db, new), lambda db: add_battle(db, "k7"), lambda db: see(db, "k7", new, 1))
        store_slice.sync(self.hist)

    def test_new_files_are_added_beside_the_store_in_place(self):
        self.build()
        self.new_run()
        before, seen, real = state(self.other), [], store_slice._load_team

        def load(db, folder, rel):
            real(db, folder, rel)
            seen.append({k: v for k, v in state(self.other).items() if not k.startswith("slice.new/")})
        with mock.patch.object(store_slice, "_load_team", load):
            self.assertEqual(self.build()["how"], "added")
        self.assertEqual(seen, [before])                             # a kill here would leave the old store, whole

    def test_a_hot_journal_is_no_foreign_store(self):
        """What a writer killed in its transaction leaves: a store partly written and the journal that undoes it."""
        self.build()
        path, journal = self.other / "battles.db", self.other / "battles.db-journal"
        db = sqlite3.connect(path, isolation_level=None)
        db.execute("PRAGMA cache_size = 1")                          # so that pages are written before the commit
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE half (x)")
        db.executemany("INSERT INTO half VALUES (randomblob(20000))", [()] * 20)
        killed = path.read_bytes(), journal.read_bytes()
        db.execute("ROLLBACK")
        db.close()
        path.write_bytes(killed[0])
        journal.write_bytes(killed[1])
        ro = store_slice.nearby.open_ro(path)
        with self.assertRaises(sqlite3.OperationalError):            # the journal is hot
            ro.execute("SELECT COUNT(*) FROM battles").fetchone()
        ro.close()
        self.assertEqual(self.build()["how"], "new")
        self.assertFalse(journal.exists())
        fresh = self.work / "fresh"
        store_slice.build(self.slice, fresh)
        self.assertEqual(content(self.other), content(fresh))

    def test_a_foreign_store_that_comes_during_the_build_is_untouched(self):
        fill(self.work / "foreign")
        foreign = (self.work / "foreign" / "battles.db").read_bytes()
        path, journal, real = self.other / "battles.db", self.other / "battles.db-journal", store_slice._load_small

        def load(db, small):
            real(db, small)
            path.write_bytes(foreign)
            journal.write_bytes(b"x" * 600)
        for adds in (False, True):                                   # a first build, and one that adds
            with self.subTest(adds=adds):
                if adds:
                    path.unlink()
                    journal.unlink()
                    self.build()
                    self.new_run()
                with mock.patch.object(store_slice, "_load_small", load):
                    self.assertRefused("no stamp", 2)
                self.assertEqual((path.read_bytes(), journal.stat().st_size), (foreign, 600))
                self.assertFalse((self.other / "slice.new").exists())

    def test_two_builds_at_once_do_not_share_a_folder(self):
        real = store_slice._load_small

        def load(db, small):
            real(db, small)
            with self.assertRaisesRegex(store_slice.SliceError, "another build of this store is running") as e:
                store_slice.build(self.slice, self.other)
            self.assertEqual(e.exception.code, 1)
        with mock.patch.object(store_slice, "_load_small", load):
            self.assertEqual(self.build()["how"], "new")
        self.assertEqual(self.build()["how"], "unchanged")

    def test_the_lock_of_a_killed_build_does_not_block(self):
        code = ("import os, signal, sys; from pathlib import Path; from tools import store_slice\n"
                "with store_slice._alone(Path(sys.argv[1])): os.kill(os.getpid(), signal.SIGKILL)")
        done = subprocess.run([sys.executable, "-c", code, str(self.other)], cwd=store_slice.REPO_ROOT)
        self.assertEqual(done.returncode, -signal.SIGKILL)
        self.assertTrue((self.other / "slice.lock").is_file())
        self.assertEqual(self.build()["how"], "new")

    def test_a_foreign_store_with_a_journal_is_untouched(self):
        fill(self.other)
        (self.other / "battles.db-journal").write_bytes(b"x" * 600)
        before = state(self.other)
        self.assertRefused("no stamp", 2)
        self.assertEqual(state(self.other), before)

    def test_a_changed_run_is_updated_without_a_rebuild(self):
        self.build()
        change(self.hist, f"UPDATE runs SET finished_at = 3000 WHERE run_id = '{RUN_B}'")
        store_slice.sync(self.hist)
        self.assertEqual(self.build()["how"], "added")
        self.assertEqual(query(self.other, "SELECT finished_at FROM runs ORDER BY run_id"), [(2000,), (3000,)])

    def test_a_changed_or_gone_file_makes_the_store_anew(self):
        self.build()
        change(self.hist, lambda db: add_battle(db, "k5"), lambda db: see(db, "k5", RUN_B, 2))
        store_slice.sync(self.hist)
        self.assertEqual(self.build()["how"], "new")
        self.assertEqual(query(self.other, "SELECT COUNT(*) FROM sightings"), [(6,)])
        change(self.hist, "DELETE FROM sightings WHERE stage = '502'")
        store_slice.sync(self.hist)
        self.assertEqual(self.build()["how"], "new")
        self.assertEqual(query(self.other, "SELECT COUNT(*) FROM sightings"), [(5,)])

    def test_a_store_of_another_origin_is_untouched(self):
        for stamp in (False, True):  # a stamp beside it does not make it one of ours
            with self.subTest(stamp=stamp), tempfile.TemporaryDirectory() as tmp:
                fill(tmp)
                if stamp:
                    (Path(tmp) / "slice.stamp").write_text('{"version":1,"files":{}}\n', encoding="utf-8")
                before = state(tmp)
                with self.assertRaisesRegex(store_slice.SliceError, "no stamp") as e:
                    store_slice.build(self.slice, tmp)
                self.assertEqual((e.exception.code, state(tmp)), (2, before))
        self.assertEqual(self.cli("build")[0], 2)  # on the machine that has the store

    def test_a_build_that_ended_before_its_stamp(self):
        self.build()
        (self.other / "slice.stamp").unlink()
        self.assertEqual(self.build()["how"], "new")

    def test_a_cut_last_line(self):
        for rel in ("runs.jsonl", "blobs.jsonl", "shares.jsonl", f"team/501/{RUN_A}.jsonl"):
            path = self.slice / rel
            whole = path.read_bytes()
            for data in (whole[:-1], whole[:-9], whole[:whole[:-1].rindex(b"\n") + 1]):  # the last: a whole line less
                with self.subTest(rel=rel, left=len(data)):
                    path.write_bytes(data)
                    self.assertRefused(f"slice/{rel} is cut")
                    self.assertFalse(self.other.exists() and list(self.other.iterdir()))
            path.write_bytes(whole)
        self.assertEqual(self.build()["how"], "new")

    def test_a_cut_file_leaves_the_built_store(self):
        self.build()
        before = state(self.other)
        path = self.slice / f"team/501/{RUN_A}.jsonl"
        path.write_bytes(path.read_bytes()[:-9])
        self.assertRefused("is cut")
        self.assertEqual(state(self.other), before)

    def test_a_cut_index(self):
        path = self.slice / "index.json"
        path.write_bytes(path.read_bytes()[:-9])
        self.assertRefused("index.json is cut")
        self.assertEqual(self.cli("sync")[0], 1)

    def test_a_missing_file(self):
        (self.slice / f"team/501/{RUN_A}.jsonl").unlink()
        self.assertRefused(f"team/501/{RUN_A}.jsonl is missing")

    def test_no_slice(self):
        self.slice = self.work / "nothing"
        self.assertRefused("no slice/index.json")

    def test_a_file_that_the_index_does_not_name_is_not_loaded(self):
        (self.slice / "team/501/dddd.jsonl").write_text("not a row\n", encoding="utf-8")
        self.assertEqual(self.build()["how"], "new")

    def test_an_index_that_names_a_file_elsewhere(self):
        path = self.slice / "index.json"
        path.write_text(path.read_text(encoding="utf-8").replace("team/502/", "team/../"), encoding="utf-8")
        self.assertRefused("index.json is cut or of another version")

    def test_a_run_that_the_runs_do_not_hold(self):
        rows = [r for r in (self.slice / "runs.jsonl").read_text(encoding="utf-8").splitlines() if RUN_B not in r][:-1]
        (self.slice / "runs.jsonl").write_text("\n".join([*rows, '{"end":1}']) + "\n", encoding="utf-8")
        self.assertRefused("does not know the run")

    def test_rows_of_another_version(self):
        (self.slice / "blobs.jsonl").write_text(
            '{"data":"' + base64.b64encode(b"x").decode() + '","kind":"hero"}\n{"end":1}\n', encoding="utf-8")
        self.assertRefused("blobs.jsonl has rows without 'sha256'")
        self.assertEqual([p.name for p in self.other.iterdir()], ["slice.lock"])


class CheckTest(Base):
    def setUp(self):
        super().setUp()
        fill(self.hist)
        (self.work / "learn" / "examples").mkdir(parents=True)
        (self.work / "learn" / "examples" / "dream-realm.jsonl").write_text("x\n", encoding="utf-8")
        (self.work / "captures" / "streams" / "one").mkdir(parents=True)

    def check(self, run):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = store_slice.check(self.hist, "acct9", "2026-12-25", run)
        return code, out.getvalue()

    def test_equal(self):
        seen = []

        def run(argv, base):
            seen.append((argv, base))
            self.assertTrue((base.parent / "learn" / "examples" / "dream-realm.jsonl").is_file())
            return 0, repr(query(base, "SELECT * FROM share_lineups")).encode(), b""

        code, out = self.check(run)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^store readers equal on the slice: 5 of 5; 7 files, 0 MB; sync \d+ s; build \d+ s\n$")
        self.assertEqual(len(seen), 10)
        for (a, real), (b, built) in zip(seen[::2], seen[1::2]):
            self.assertEqual(a, b)  # the same day and folders for both
            self.assertIn("2026-12-25", a)
            self.assertNotEqual(real, built)
        self.assertIn(str(self.work / "captures" / "streams" / "one"), seen[-1][0])
        self.assertTrue((self.work / "learn" / "examples" / "dream-realm.jsonl").is_file())
        self.assertFalse([p for p in (self.work / "store-slice").iterdir() if p.is_dir()])

    def test_no_reader_plays_a_battle(self):
        for name, argv in store_slice.reader_argv("acct9", "2026-12-25", []):
            with self.subTest(name):   # a plan, or a command that only prints
                self.assertTrue({"plan", "--plan", "show", "--show"} & set(argv), argv)

    def test_a_reader_that_differs_fails_or_says_nothing(self):
        for answers in (((0, b"a"), (0, b"b")), ((0, b"a"), (1, b"a")), ((0, b""), (0, b""))):
            with self.subTest(answers=answers):
                def run(argv, base):
                    code, out = answers[base != self.hist] if argv[0] == "tools.primal" else (0, b"same")
                    return code, out, b""
                code, out = self.check(run)
                self.assertEqual(code, 1)
                self.assertIn("primal-show: ", out)
                self.assertIn("equal on the slice: 4 of 5; 7 files", out)

    def test_an_equal_reader_that_ends_with_1_is_equal_and_named(self):
        code, out = self.check(lambda argv, base: (int(argv[0] == "tools.primal"), b"same", b""))
        self.assertEqual(code, 0)
        self.assertIn("primal-show: equal output of 4 and 4 bytes, exit 1 and 1", out)
        self.assertIn("equal on the slice: 5 of 5", out)

    def test_a_reader_that_stopped_early_on_both_is_not_equal(self):
        for out_, code2, want in ((b"head\n", 1, "4 of 5; stopped early 1;"), (b"", 1, "4 of 5; stopped early 1;"),
                                  (b"head\n", 0, "4 of 5; 7 files")):      # on one store only: it differs
            with self.subTest(out=out_, code2=code2):
                def run(argv, base):
                    if argv[0] != "tools.primal":
                        return 0, b"same", b"a note"
                    code = 1 if base == self.hist else code2
                    return code, out_, b"note\nno lineup to carry\n" if code else b""
                code, out = self.check(run)
                self.assertEqual(code, 1)
                self.assertIn(f"equal on the slice: {want}", out)
                self.assertEqual("primal-show: stopped early on both, exit 1: no lineup to carry" in out, code2 == 1)

    def test_a_merge_during_the_check_is_named(self):
        def run(argv, base):
            if base == self.hist and argv[0] == "tools.primal":
                change(base, lambda db: add_battle(db, "k8"))
            return 0, str(query(base, "SELECT COUNT(*) FROM battles WHERE battle_key = 'k8'")).encode(), b""

        code, out = self.check(run)
        self.assertEqual(code, 1)
        self.assertIn("the store changed during the check", out)

    def test_no_store(self):
        (self.hist / "battles.db").unlink()
        with self.assertRaisesRegex(store_slice.SliceError, "no history store"):
            self.check(None)

    def test_nothing_it_writes_is_in_a_scope_of_the_transfer(self):
        for scope in pc.SCOPES.values():
            self.assertFalse(pc_remote.in_scope("afk-work/store-slice/check-1/history/battles.db", scope))

    def test_an_account_is_needed(self):
        with self.assertRaises(SystemExit) as e:
            self.cli("check")
        self.assertEqual(e.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
