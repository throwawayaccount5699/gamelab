"""Tests for tools.history hashing and the spool writer (synthetic, temp folders only)."""
import contextlib
import errno
import io
import json
import os
import re
import select
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (its guard)
from gamelab.paths import REPO_ROOT, WORK_DIR_NAME, InsideRepoError, main_checkout
from tools import history as h


class CanonTests(unittest.TestCase):
    def test_canon(self):
        self.assertEqual(h.canon({"a": 1, "b": 2}), h.canon({"b": 2, "a": 1}))
        self.assertEqual(h.canon((1, 2)), h.canon([1, 2]))
        self.assertEqual(h.canon(b"\x01\xff"), '{"$b":"01ff"}')
        with self.assertRaises(TypeError):
            h.canon({1, 2})
        self.assertNotEqual(h.canon(1), h.canon(1.0))


class HashTests(unittest.TestCase):
    def test_input_hash(self):
        base = h.input_hash(b"abc", {"x": 1}, None)
        self.assertNotEqual(base, h.input_hash(b"abd", {"x": 1}, None))
        self.assertNotEqual(base, h.input_hash(b"abc", {"x": 2}, None))
        self.assertNotEqual(base, h.input_hash(b"abc", {"y": 1}, None))
        ults = {h.input_hash(b"abc", {"x": 1}, u) for u in (None, "backstage", "auto")}
        self.assertEqual(len(ults), 3)
        self.assertEqual(len(h.input_hash(b"", None, None)), 64)

    def test_battle_key(self):
        base = h.battle_key("a", "b", "c")
        self.assertEqual(len({base, h.battle_key("x", "b", "c"), h.battle_key("a", "x", "c"),
                              h.battle_key("a", "b", "x")}), 4)

    def test_engine_digest(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "gamelab/sim").mkdir(parents=True)
            host, rng = root / "gamelab/sim/host.py", root / "gamelab/sim/rng.py"
            host.write_bytes(b"host")
            rng.write_bytes(b"rng")
            d0 = h.engine_digest(root)
            self.assertEqual(len(d0), 16)
            host.write_bytes(b"hosu")
            d1 = h.engine_digest(root)
            host.write_bytes(b"host")
            rng.write_bytes(b"rnh")
            d2 = h.engine_digest(root)
            self.assertEqual(len({d0, d1, d2}), 3)


class SpoolTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.dir = Path(self._t.name) / "hist"
        self.addCleanup(self._t.cleanup)

    def lines(self, path):
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def test_inside_repo(self):
        target = REPO_ROOT / "history-test-should-not-exist"
        with self.assertRaises(InsideRepoError):
            h.Spool(target, "ab")
        self.assertFalse(target.exists())

    def test_blob_once_and_readable_before_close(self):
        s = h.Spool(self.dir, "ab12")
        a = s.blob("hero", b"xyz")
        self.assertEqual(s.blob("hero", b"xyz"), a)
        s.battle({"stage": "1-1", "result": 1})
        rows = self.lines(s.path)  # another handle, before close
        self.assertEqual([r["k"] for r in rows], ["blob", "battle"])
        self.assertEqual(rows[0]["hex"], b"xyz".hex())
        self.assertEqual(rows[1]["source"], "optimizer")
        s.close()
        s.close()
        with self.assertRaises(ValueError):
            s.battle({})
        with self.assertRaises(ValueError):
            s.blob("hero", b"new")

    def test_record_id_unset_set_reset_and_row_wins(self):
        s = h.Spool(self.dir, "ab12")
        s.battle({"n": 1})
        s.record_id = "r1"
        s.battle({"n": 2})
        s.battle({"n": 3, "record_id": "own"})
        s.record_id = None
        s.battle({"n": 4})
        s.close()
        rows = self.lines(s.path)
        self.assertEqual([r.get("record_id") for r in rows], [None, "r1", "own", None])
        self.assertNotIn("record_id", rows[0])
        self.assertNotIn("record_id", rows[3])
        self.assertEqual(h.canon(rows[0]), h.canon({"k": "battle", "source": "optimizer", "n": 1}))

    def test_same_run_and_pid_appends(self):
        s1 = h.Spool(self.dir, "ab")
        s1.battle({"n": 1})
        s1.close()
        s2 = h.Spool(self.dir, "ab")
        s2.battle({"n": 2})
        s2.close()
        self.assertEqual(s1.path, s2.path)
        self.assertEqual([r["n"] for r in self.lines(s1.path)], [1, 2])
        self.assertTrue(s1.path.name.endswith(f"-{os.getpid()}.jsonl"))

    def test_bad_run_id(self):
        for bad in ("a-b", "../x", "", "AB"):
            with self.assertRaises(ValueError):
                h.Spool(self.dir, bad)
        self.assertFalse(self.dir.exists())


def _battle(i, **kw):
    row = {"stage": "1-1", "site": "team", "group": "g", "rule": "r", "seed": i, "ults": [], "uid": 7,
           "state": "s", "heroes": [3, 1, 2], "units": [["hero", 1, 0]], "hero_blobs": ["aa"], "data_blob": "dd",
           "input_hash": f"in{i}", "result": 1, "damage": 10 + i, "battle_secs": 1.5, "error": None}
    row.update(kw)
    return row


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"

    def spool(self, run_id, rows, run=True, blobs=(b"b1", b"b2")):
        s = h.Spool(self.dir, run_id)
        if run:
            s._write({"k": "run", "tool": "t", "argv": ["x"], "pack_hash": "p", "engine_digest": "e",
                      "stages": {"1-1": "line one"}})
        for b in blobs:
            s.blob("hero", b)
        for r in rows:
            s.battle(r)
        s.close()
        return s.path

    def q(self, st, sql):
        return st.db.execute(sql).fetchall()

    def test_record_id_and_source_reach_sightings(self):
        s = h.Spool(self.dir, "ab", source="transfer")
        s._write({"k": "run", "tool": "t", "argv": ["x"], "pack_hash": "p", "engine_digest": "e", "stages": {}})
        s.blob("hero", b"b1")
        s.record_id = "r1"
        s.battle(_battle(1))
        s.record_id = None
        s.battle(_battle(2))
        s.close()
        with h.Store(self.dir) as st:
            st.merge_file(s.path)
            rows = self.q(st, "select source, record_id from sightings order by seq")
        self.assertEqual(rows, [("transfer", "r1"), ("transfer", None)])

    def test_merge_once_then_again(self):
        rows = [_battle(i) for i in range(3)]
        with h.Store(self.dir) as st:
            p = self.spool("ab", rows)
            c = st.merge_file(p)
            self.assertFalse(p.exists())
            self.assertEqual((c["spooled"], c["inserted"], c["duplicates"], c["conflicts"]), (3, 3, 0, 0))
            self.assertEqual(c["by_site"], {"team": 3})
            self.assertEqual(self.q(st, "select count(*) from blobs"), [(2,)])
            self.assertEqual(self.q(st, "select team_key, grp, account_state, units from battles limit 1"),
                             [("1-2-3", "g", "s", '[["hero",1,0]]')])
            self.assertEqual(self.q(st, "select distinct line from sightings"), [("line one",)])
            c = st.merge_file(self.spool("cd", rows, blobs=(b"b1",)))
            self.assertEqual((c["inserted"], c["duplicates"], c["conflicts"]), (0, 3, 0))
            self.assertEqual(self.q(st, "select count(*) from battles"), [(3,)])
            self.assertEqual(self.q(st, "select count(*) from sightings"), [(6,)])
            self.assertEqual(self.q(st, "select count(*) from blobs"), [(2,)])
            self.assertEqual(self.q(st, "select spooled, inserted, duplicates from runs order by run_id"),
                             [(3, 3, 0), (3, 0, 3)])

    def test_conflict_and_error_text(self):
        with h.Store(self.dir) as st:
            st.merge_file(self.spool("ab", [_battle(1, result=0, error="x"), _battle(2)]))
            c = st.merge_file(self.spool("cd", [_battle(1, result=0, error="y"), _battle(2, damage=99)]))
            self.assertEqual((c["duplicates"], c["conflicts"]), (1, 1))
            self.assertEqual(self.q(st, "select damage from battles where input_hash='in2'"), [(12,)])
            self.assertEqual(self.q(st, "select damage from conflicts"), [(99,)])

    def test_put_back_is_already(self):
        rows = [_battle(i) for i in range(2)]
        with h.Store(self.dir) as st:
            p = self.spool("ab", rows)
            data = p.read_bytes()
            st.merge_file(p)
            p.write_bytes(data)
            c = st.merge_file(p)
            self.assertEqual((c["already"], c["inserted"], c["duplicates"], c["conflicts"]), (2, 0, 0, 0))
            self.assertEqual(self.q(st, "select count(*) from sightings"), [(2,)])
            self.assertEqual(self.q(st, "select spooled, inserted from runs"), [(2, 2)])

    def test_insert_only(self):
        with h.Store(self.dir) as st:
            st.merge_file(self.spool("ab", [_battle(1)]))
            for sql in ("update battles set result=5", "delete from battles"):
                with self.assertRaises(Exception) as cm:
                    st.db.execute(sql)
                self.assertIsInstance(cm.exception, __import__("sqlite3").DatabaseError)

    def test_truncated_and_garbage(self):
        with h.Store(self.dir) as st:
            p = self.spool("ab", [_battle(1)])
            with open(p, "a", encoding="utf-8", newline="\n") as f:
                f.write("not json\n" + h.canon({"k": "battle", **_battle(2)}) + "\n" + '{"k":"battle","sta')
            c = st.merge_file(p)
            self.assertEqual((c["inserted"], c["truncated"], c["bad_lines"]), (2, 1, 1))

    def test_empty_file(self):
        with h.Store(self.dir) as st:
            p = Path(self.dir) / "spool" / "ab-1.jsonl"
            p.parent.mkdir(parents=True)
            p.write_bytes(b"")
            self.assertEqual(st.merge_file(p)["spooled"], 0)
            self.assertFalse(p.exists())

    def test_missing_run_row(self):
        with h.Store(self.dir) as st:
            p = self.spool("ab", [_battle(1)], run=False)
            with self.assertRaises(LookupError):
                st.merge_file(p)
            self.assertTrue(p.exists())
            self.assertEqual(self.q(st, "select count(*) from blobs"), [(0,)])

    def test_inside_repo(self):
        target = REPO_ROOT / "history-test-should-not-exist"
        with self.assertRaises(InsideRepoError):
            h.Store(target)
        self.assertFalse(target.exists())

    def test_other_version(self):
        h.Store(self.dir).close()
        import sqlite3
        c = sqlite3.connect(Path(self.dir) / "battles.db")
        c.execute("PRAGMA user_version = 2")
        c.close()
        with self.assertRaises(RuntimeError):
            h.Store(self.dir)


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class HistoryDirTests(unittest.TestCase):
    def test_rules_in_order(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t).resolve()
            env = {"GAMELAB_HISTORY_DIR": str(t / "env"), "GAMELAB_WORK_DIR": str(t / "work")}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(h.history_dir(t / "arg", cli=True), t / "arg")
                self.assertEqual(h.history_dir(None, cli=True), t / "env")
                self.assertEqual(h.history_dir(), t / "env")
                del os.environ["GAMELAB_HISTORY_DIR"]
                (t / "work" / "captures").mkdir(parents=True)
                self.assertEqual(h.history_dir(None, cli=True), t / "work" / "history")
                (t / "work" / "captures").rmdir()
                self.assertEqual(h.history_dir(None, cli=True),
                                 (main_checkout().parent / WORK_DIR_NAME / "history").resolve())
            self.assertFalse((t / "arg").exists() or (t / "env").exists() or (t / "work" / "history").exists())

    def test_no_rule_and_inside_repo(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("GAMELAB_HISTORY_DIR", None)
            with self.assertRaises(ValueError):
                h.history_dir()
        with self.assertRaises(InsideRepoError):
            h.history_dir(REPO_ROOT / "history-test-should-not-exist")
        self.assertFalse((REPO_ROOT / "history-test-should-not-exist").exists())


class RunTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"
        self.spool_dir = self.dir / "spool"

    def start(self, **meta):
        return h.start_run("tool", ["--x"], meta, {"1-1": "line one"}, path=self.dir)

    def worker(self, run_id, pid, rows, header=None):
        """A worker spool file written by hand with a fixed pid in its name."""
        p = self.spool_dir / f"{run_id}-{pid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(h.canon({"k": "blob", "sha": h.sha(b"b"), "kind": "hero", "hex": "62"}) + "\n")
            for r in rows:
                f.write(h.canon({"k": "battle", "source": "optimizer", **r}) + "\n")
        return p

    def q(self, sql):
        with h.Store(self.dir) as st:
            return st.db.execute(sql).fetchall()

    def test_start_and_finish(self):
        run = self.start(uid="U1", pack_hash="p")
        self.assertEqual(run.log, {"dir": str(self.dir.resolve()), "run_id": run.run_id, "source": "optimizer"})
        head = json.loads((self.spool_dir / f"{run.run_id}-0.jsonl").read_text(encoding="utf-8"))
        self.assertEqual((head["k"], head["pid"], head["host"]), ("run", os.getpid(), socket.gethostname()))
        self.assertEqual(head["engine_digest"], h.engine_digest())
        self.worker(run.run_id, 11, [_battle(1), _battle(2)])
        self.worker(run.run_id, 12, [_battle(2), _battle(3, site="pair")])
        c = run.finish()
        self.assertEqual((c["spooled"], c["inserted"], c["duplicates"]), (4, 3, 1))
        self.assertEqual(c["by_site"], {"team": 3, "pair": 1})
        self.assertEqual(self.q("select spooled, inserted, duplicates, finished_at is not null, tool, uid from runs"),
                         [(4, 3, 1, 1, "tool", "U1")])
        self.assertEqual(list(self.spool_dir.iterdir()), [])

    def test_finish_no_battles(self):
        run = self.start()
        self.assertEqual(run.finish()["spooled"], 0)
        self.assertEqual(self.q("select spooled, finished_at is not null from runs"), [(0, 1)])

    def test_sweep_dead_pid(self):
        run = self.start()
        self.worker(run.run_id, 5, [_battle(1)])
        head = self.spool_dir / f"{run.run_id}-0.jsonl"
        rec = json.loads(head.read_text(encoding="utf-8"))
        rec["pid"] = _dead_pid()
        head.write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        run.release()
        h._lock_path(self.dir, run.run_id).unlink()  # the lockless rule: host and pid
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["runs_live"], c["orphans"], c["spooled"]), (1, 0, 0, 1))
        self.assertEqual(self.q("select finished_at from runs"), [(None,)])
        self.assertEqual(list(self.spool_dir.iterdir()), [])

    def test_sweep_leaves_live_parent(self):
        run = self.start()
        self.addCleanup(run.release)  # the run stays live on purpose; give its lock back when the test ends
        self.worker(run.run_id, _dead_pid(), [_battle(1)])
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["runs_live"], c["spooled"]), (0, 1, 0))
        self.assertEqual(len(list(self.spool_dir.iterdir())), 3)  # header, worker file, lock

    def test_sweep_other_host(self):
        run = self.start()
        head = self.spool_dir / f"{run.run_id}-0.jsonl"
        rec = json.loads(head.read_text(encoding="utf-8"))
        rec["host"] = "some-other-host"  # same pid as this process, but not this machine
        head.write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        run.release()
        h._lock_path(self.dir, run.run_id).unlink()
        self.worker(run.run_id, 5, [_battle(1)])
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["runs_live"], c["spooled"]), (1, 0, 1))

    def test_sweep_header_from_runs_row(self):
        run = self.start()
        with h.Store(self.dir) as st:  # -0 merged already, the worker file arrived later
            st.merge_file(self.spool_dir / f"{run.run_id}-0.jsonl")
            st.db.execute("UPDATE runs SET pid=? WHERE run_id=?", (_dead_pid(), run.run_id))
        run.release()
        h._lock_path(self.dir, run.run_id).unlink()
        self.worker(run.run_id, 5, [_battle(1)])
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["orphans"], c["spooled"]), (1, 0, 1))
        self.assertEqual(self.q("select spooled from runs"), [(1,)])

    def test_sweep_orphan_kept(self):
        p = self.worker("abcd", 5, [_battle(1)])
        c = h.sweep(self.dir)
        self.assertEqual((c["orphans"], c["runs_merged"], c["spooled"]), (1, 0, 0))
        self.assertTrue(p.exists())

    def test_sweep_empty(self):
        self.assertEqual(h.sweep(self.dir)["runs_merged"], 0)
        self.assertFalse(self.dir.exists())

    def test_summary(self):
        c = {"spooled": 3, "inserted": 2, "duplicates": 1, "conflicts": 0, "by_site": {"pair": 1, "team": 2}}
        self.assertEqual(h.summary(c), "history: 3 battles spooled (pair 1, team 2), 2 inserted, 1 duplicates, "
                                       "0 conflicts")

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(h.main(["--dir", str(self.dir), *args]), 0)
        return out.getvalue()

    def test_stats_empty(self):
        out = self.run_main("stats")
        self.assertIn("runs 0 (0 finished)", out)
        self.assertIn("battles 0 (wins 0, losses 0, errors 0)", out)
        self.assertIn("stages 0, conflicts 0", out)
        self.assertFalse(self.dir.exists())
        self.run_main("sweep")

    def test_stats_no_uid(self):
        run = self.start(uid="SECRETUID99")
        self.worker(run.run_id, 5, [_battle(1, uid="SECRETUID99"), _battle(2, result=0), _battle(3, result=None)])
        run.finish()
        out = self.run_main("stats")
        self.assertIn("runs 1 (1 finished)", out)
        self.assertIn("battles 3 (wins 1, losses 1, errors 1)", out)
        self.assertIn("optimizer/team 3", out)
        self.assertIn("blobs hero 1", out)
        self.assertNotIn("SECRETUID99", out)
        self.assertNotIn("heroes", out)


def _write(path, doc):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


class BackfillTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / "lineup"
        self.src.mkdir()
        self.hist = self.root / "history"
        _write(self.src / "new.json", {
            "inputs": {"template_hash": "t1", "pack_hash": "p1", "account": {"uid": "x"}},
            "stages": {"101": {"line": "L", "name": "n", "group": 7, "rule": 3,
                               "ranking": [{"team": [3, 1], "wins": 2, "seeds": 4, "damage": 10},
                                           {"team": [5, 6], "wins": 0, "seeds": 4, "damage": 5}],
                               "placed": [{"team": [3, 1], "order": [1, 3], "wins": 2, "seeds": 4, "damage": 10,
                                           "slots": [11, 12]}],
                               "artifacts": [{"order": [1, 3], "ranking": [
                                   {"artifact": 9, "level": 2, "wins": 1, "seeds": 4, "damage": 3,
                                    "host_errors": 0}]}]}}})
        _write(self.src / "old.json", {
            "inputs": {"stages": [102]},
            "stages": {"102": {"line": "L", "ranking": [{"team": [8, 2], "wins": 1, "seeds": 2, "damage": 4}],
                               "placed": [{"team": [8, 2], "order": [2, 8], "wins": 1, "seeds": 2, "damage": 4}]}}})

    def run_bf(self, *dirs):
        with h.Store(self.hist) as st:
            return h.backfill(st, dirs or [self.src])

    def q(self, sql):
        with h.Store(self.hist) as st:
            return st.db.execute(sql).fetchall()

    def test_both_shapes(self):
        c = self.run_bf()
        self.assertEqual((c["imported"], c["already"], c["no_stages"], c["unreadable"]), (2, 0, 0, 0))
        self.assertEqual(c["rows"], {"ranking": 3, "placed": 2, "artifact": 1})
        new = self.q("SELECT kind, team, team_key, ord, slots, artifact, level, wins, grp, rule, line, template_hash, "
                     "pack_hash FROM past_results WHERE file='new.json' AND kind='placed'")
        self.assertEqual(new, [("placed", "[3,1]", "1-3", "[1,3]", "[11,12]", None, None, 2, 7, 3, "L", "t1", "p1")])
        old = self.q("SELECT slots, grp, rule, template_hash, pack_hash FROM past_results WHERE file='old.json'")
        self.assertEqual(old, [(None, None, None, None, None)] * 2)
        art = self.q("SELECT artifact, level, ord, team FROM past_results WHERE kind='artifact'")
        self.assertEqual(art, [(9, 2, "[1,3]", None)])

    def test_skips_and_idempotent(self):
        _write(self.src / "flip.json", {"inputs": {}, "flip": {"101": {}}})
        _write(self.src / "bad.json", "{not json")
        _write(self.src / "list.json", "[1]")
        c = self.run_bf()
        self.assertEqual((c["imported"], c["no_stages"], c["unreadable"]), (2, 2, 1))
        n = self.q("SELECT COUNT(*) FROM past_results")[0][0]
        c2 = self.run_bf(self.src, self.src)
        self.assertEqual((c2["imported"], c2["already"], c2["rows"]), (0, 2, {}))
        self.assertEqual(self.q("SELECT COUNT(*) FROM past_results")[0][0], n)
        self.assertEqual(self.q("SELECT COUNT(*) FROM battles")[0][0], 0)

    def test_empty_folder(self):
        empty = self.root / "empty"
        empty.mkdir()
        c = self.run_bf(empty)
        self.assertEqual(c, {"imported": 0, "already": 0, "no_stages": 0, "unreadable": 0, "rows": {}})
        self.assertEqual(self.q("SELECT COUNT(*) FROM battles")[0][0], 0)

    def test_existing_store_gains_table(self):
        self.hist.mkdir()
        db = __import__("sqlite3").connect(self.hist / "battles.db")
        db.executescript(h._SCHEMA.split("CREATE TABLE IF NOT EXISTS past_results")[0])
        db.execute("PRAGMA user_version = 1")
        db.close()
        self.assertEqual(self.run_bf()["imported"], 2)

    def test_stats_and_cli(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(h.main(["--dir", str(self.hist), "backfill", str(self.src)]), 0)
            self.assertEqual(h.main(["--dir", str(self.hist), "stats"]), 0)
        out = buf.getvalue()
        self.assertIn("files imported 2, skipped: already 0, no stages 0, unreadable 0", out)
        self.assertIn("rows artifact 1, placed 2, ranking 3 (total 6)", out)
        self.assertIn("past results 6; ranking teams with a win: 2 (stage, team set) across 2 stages", out)
        self.assertNotIn("SECRETUID", out)


class ReviewFixTests(unittest.TestCase):
    """OPT-21 review: concurrent sweeps, engine digest, liveness by machine, backfill idempotence, default folders."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = Path(self._t.name).resolve()
        self.dir = self.root / "hist"
        self.spool = self.dir / "spool"

    def dead_run(self, n=50):
        run = h.start_run("tool", [], {"pack_hash": "p"}, {1: 2}, path=self.dir)
        head = self.spool / f"{run.run_id}-0.jsonl"
        rec = json.loads(head.read_text(encoding="utf-8"))
        rec["pid"] = _dead_pid()
        head.write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        run.release()
        sp = h.Spool(self.dir, run.run_id)
        for i in range(n):
            sp.battle(_battle(i))
        sp.close()
        return run

    def test_concurrent_sweeps_merge_once(self):
        import threading
        for trial in range(5):
            self.dead_run()
            barrier, out = threading.Barrier(2), []

            def go():
                barrier.wait()
                try:
                    out.append(h.sweep(self.dir))
                except Exception as e:  # noqa: BLE001
                    out.append(e)
            ts = [threading.Thread(target=go) for _ in range(2)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertFalse([o for o in out if isinstance(o, Exception)], out)
            self.assertEqual(sum(o["spooled"] for o in out), 50)
        with h.Store(self.dir) as st:
            self.assertEqual(st.db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0], 250)
            self.assertEqual(st.db.execute("SELECT SUM(spooled) FROM runs").fetchone()[0], 250)
        self.assertEqual(list(self.spool.iterdir()), [])

    def test_merge_file_gone_is_counted_not_raised(self):
        run = self.dead_run(3)
        f = self.spool / f"{run.run_id}-0.jsonl"
        with h.Store(self.dir) as st:
            f.unlink()
            c = st.merge_file(f)
            self.assertEqual((c["gone"], c["spooled"]), (1, 0))
            self.assertFalse(st.db.in_transaction)

    def test_engine_digest_covers_protobuf_version(self):
        real = importlib_version = __import__("importlib.metadata", fromlist=["version"]).version
        seen = []

        def fake(v):
            def f(name):
                seen.append(name)
                return v if name == "protobuf" else real(name)
            return f
        with mock.patch("importlib.metadata.version", fake("1.0")):
            a = h.engine_digest()
        with mock.patch("importlib.metadata.version", fake("2.0")):
            b = h.engine_digest()
        with mock.patch("importlib.metadata.version", fake("1.0")):
            self.assertEqual(h.engine_digest(), a)
        self.assertNotEqual(a, b)
        self.assertIn("protobuf", seen)

    def test_live_run_with_changed_hostname_is_left_alone(self):
        run = h.start_run("tool", [], {}, {}, path=self.dir)
        head = self.spool / f"{run.run_id}-0.jsonl"
        rec = json.loads(head.read_text(encoding="utf-8"))
        rec["host"] = "renamed-by-the-network"
        head.write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        if h.fcntl is not None:  # a held lock outranks the renamed host
            c = h.sweep(self.dir)
            self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))
            self.assertTrue(head.exists())
        # no lock file: the host no longer matches, so the run is merged (case 7)
        run.release()
        h._lock_path(self.dir, run.run_id).unlink(missing_ok=True)
        self.assertEqual(h.sweep(self.dir)["runs_merged"], 1)
        # an older run with this host and a live pid, no lock file: live (case 5)
        run = h.start_run("tool", [], {}, {}, path=self.dir)
        run.release()
        h._lock_path(self.dir, run.run_id).unlink(missing_ok=True)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))

    def test_old_store_gains_machine_column(self):
        self.dir.mkdir()
        db = sqlite3.connect(self.dir / "battles.db")
        cols = ", ".join(c for c in h.RUN_COLS if c != "machine")
        db.execute(f"CREATE TABLE runs (run_id TEXT PRIMARY KEY, {cols}, spooled INTEGER NOT NULL DEFAULT 0, "
                   f"inserted INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0, "
                   f"conflicts INTEGER NOT NULL DEFAULT 0)")
        db.execute("PRAGMA user_version = 1")
        db.close()
        with h.Store(self.dir) as st:
            self.assertIn("machine", [r[1] for r in st.db.execute("PRAGMA table_info(runs)")])

    def test_backfill_zero_row_file_and_second_run(self):
        src = self.root / "lineup"
        src.mkdir()
        _write(src / "empty.json", {"stages": {"1": {}}})
        with h.Store(self.dir) as st:
            self.assertEqual(h.backfill(st, [src])["imported"], 1)
            c = h.backfill(st, [src])
            self.assertEqual((c["imported"], c["already"]), (0, 1))
        with h.Store(self.dir) as st:
            c = h.backfill(st, [src])
            self.assertEqual((c["imported"], c["already"]), (0, 1))

    def test_default_backfill_dirs_keep_the_base_folder(self):
        base = main_checkout().parent / WORK_DIR_NAME / "lineup"
        real_is_dir = Path.is_dir
        other = self.root / "elsewhere"
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(other)}), \
                mock.patch.object(Path, "is_dir", lambda p: True if p in (base, other / "lineup") else real_is_dir(p)):
            dirs = h.default_backfill_dirs()
        self.assertIn(base, dirs)
        self.assertIn(other / "lineup", dirs)
        self.assertEqual(len(dirs), len({d.resolve() for d in dirs}))


class RebuildTests(unittest.TestCase):
    def test_unknown_key_and_uncanon(self):
        with tempfile.TemporaryDirectory() as t, h.Store(Path(t) / "hist") as st:
            with self.assertRaises(LookupError):
                h.rebuild(st, "nope")
        obj = {"a": [b"\x00\xff", 1], "b": {"c": b"x"}}
        self.assertEqual(h._uncanon(json.loads(h.canon(obj))), obj)


if __name__ == "__main__":
    unittest.main()


_HOLDER = ("import os, sys; fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT); import fcntl; "
           "fcntl.flock(fd, fcntl.LOCK_EX); print('locked', flush=True); sys.stdin.read()")


@unittest.skipIf(h.fcntl is None, "no fcntl")
class LivenessTests(unittest.TestCase):
    """OPT-25: sweep judges a run's liveness by its lock file, then by host and pid."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"
        self.spool = self.dir / "spool"
        self.spool.mkdir(parents=True)
        self.rid = "ab12"

    def make(self, host, pid, machine="0", header=True, **started):
        """The run's files: header (when `header`; written now unless `started_at` is given), one worker file with a
        battle."""
        if header:
            rec = {"k": "run", "tool": "t", "argv": [], "stages": {}, "pid": pid, "host": host, "machine": machine,
                   "started_at": int(time.time()), **started}
            (self.spool / f"{self.rid}-0.jsonl").write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        w = self.spool / f"{self.rid}-5.jsonl"
        with open(w, "w", encoding="utf-8", newline="\n") as f:
            f.write(h.canon({"k": "blob", "sha": h.sha(b"b"), "kind": "hero", "hex": "62"}) + "\n")
            f.write(h.canon({"k": "battle", "source": "optimizer", **_battle(1)}) + "\n")

    def lock(self):
        return h._lock_path(self.dir, self.rid)

    def holder(self, path=None):
        p = subprocess.Popen([sys.executable, "-c", _HOLDER, str(path or self.lock())], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.kill, p)
        self.assertEqual(self.readline(p), "locked")
        return p

    @staticmethod
    def readline(p, timeout=30):
        """One line from a child, failing (not hanging) when none comes in `timeout` seconds."""
        if not select.select([p.stdout], [], [], timeout)[0]:
            p.kill()
            raise AssertionError("child printed nothing in %ss" % timeout)
        return p.stdout.readline().strip()

    @staticmethod
    def kill(p):
        p.kill()
        p.wait(timeout=30)
        p.stdin.close()
        p.stdout.close()

    def files(self):
        return sorted(x.name for x in self.spool.iterdir())

    def nrows(self):
        with h.Store(self.dir) as st:
            return st.db.execute("select count(*) from battles").fetchone()[0]

    def test_1_held_by_other_process(self):
        self.make("another-host", _dead_pid())
        self.holder()
        before = self.files()
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))
        self.assertEqual(self.files(), before)

    def test_2_holder_killed(self):
        self.make("another-host", _dead_pid())
        p = self.holder()
        p.kill()
        p.wait(timeout=30)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["spooled"]), (1, 1))
        self.assertFalse(self.lock().exists())
        self.assertEqual(self.files(), [])

    def test_3_held_by_own_process(self):
        self.make("another-host", _dead_pid())
        fd = os.open(self.lock(), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        h.fcntl.flock(fd, h.fcntl.LOCK_EX)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))

    def test_4_free_lock_outranks_live_pid(self):
        self.make(socket.gethostname(), os.getpid())
        self.lock().write_text("", encoding="utf-8")
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (0, 1))
        self.assertFalse(self.lock().exists())

    def test_5_no_lock_this_host_alive(self):
        self.make(socket.gethostname(), os.getpid(), machine="anything")
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))

    def test_6_no_lock_this_host_dead(self):
        self.make(socket.gethostname(), _dead_pid())
        self.assertEqual(h.sweep(self.dir)["runs_merged"], 1)

    def test_6_no_lock_a_damaged_number_stops_only_its_run(self):
        """A header that names process 1 or lower: no signal, the run is named and kept, the others are merged."""
        for number in (1, 0, -1, True, 1.5, "7", 2 ** 70):
            for self.rid in ("aa01", "ff99", "ab12"):
                self.make(socket.gethostname(), number if self.rid == "ab12" else 4242)

            def kill(pid, s):  # 4242 is dead; the system's call takes no number as long as 2 ** 70
                raise ProcessLookupError if pid == 4242 else OverflowError
            for merged in (2, 0):  # the second sweep finds the damaged run again
                with self.subTest(number=number, merged=merged), mock.patch.object(os, "kill", side_effect=kill) as sent, \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    c = h.sweep(self.dir)
                    self.assertEqual((c["runs_merged"], c["runs_live"], c["damaged"]), (merged, 0, 1))
                    self.assertRegex(err.getvalue(), f"^warning: .*run ab12 .*process {re.escape(repr(number))}.*\n$")
                    self.assertEqual(self.files(), ["ab12-0.jsonl", "ab12-5.jsonl"])
                    self.assertLessEqual({c.args[0] for c in sent.mock_calls}, {4242, 2 ** 70})

    def test_7_no_lock_other_host_alive(self):
        self.make("another-host", os.getpid())
        self.assertEqual(h.sweep(self.dir)["runs_merged"], 1)

    def test_8_runs_row_header(self):
        for pid, live in ((os.getpid(), 1), (_dead_pid(), 0)):
            self.make(socket.gethostname(), pid)
            with h.Store(self.dir) as st:
                st.merge_file(self.spool / f"{self.rid}-0.jsonl")
                st.db.execute("UPDATE runs SET pid=?, host=? WHERE run_id=?",
                              (pid, socket.gethostname(), self.rid))
            c = h.sweep(self.dir)
            self.assertEqual((c["runs_live"], c["runs_merged"]), (live, 1 - live))
            for f in self.spool.iterdir():
                f.unlink()
            with h.Store(self.dir) as st:
                st.db.execute("DELETE FROM runs")

    def reused(self, **started):
        """Sweep a lockless run of this host whose number a living child has; the counts (live, merged)."""
        p = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
        self.addCleanup(self.kill, p)
        self.make(socket.gethostname(), p.pid, **started)
        c = h.sweep(self.dir)
        return c["runs_live"], c["runs_merged"]

    @unittest.skipUnless(sys.platform == "linux", "only Linux tells when a process began")
    def test_12_number_belongs_to_a_later_process(self):
        self.assertEqual(self.reused(started_at=int(time.time()) - 4 * 86400), (0, 1))
        self.assertEqual((self.files(), self.nrows()), ([], 1))

    @unittest.skipUnless(sys.platform == "linux", "only Linux tells when a process began")
    def test_13_later_process_header_only_in_the_store(self):
        self.make(socket.gethostname(), os.getpid(), started_at=1)
        with h.Store(self.dir) as st:
            st.merge_file(self.spool / f"{self.rid}-0.jsonl")
        (self.spool / f"{self.rid}-0.jsonl").unlink(missing_ok=True)
        self.assertEqual(h.sweep(self.dir)["runs_merged"], 1)

    def test_14_start_unreadable_is_live(self):
        with mock.patch.object(h, "_process_start", return_value=None):
            self.assertEqual(self.reused(started_at=1), (1, 0))

    def test_15_no_usable_started_at_is_live(self):
        for bad in (None, "", "1", True, 0, -5, [1], {}):
            with self.subTest(started_at=bad):
                self.assertEqual(self.reused(started_at=bad), (1, 0))
        rec = {"k": "run", "tool": "t", "argv": [], "stages": {}, "pid": os.getpid(), "host": socket.gethostname()}
        (self.spool / f"{self.rid}-0.jsonl").write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        self.assertEqual(h.sweep(self.dir)["runs_live"], 1)

    def test_16_clock_set_back_is_live(self):
        # the machine's clock went back an hour after the header: the start, told by today's clock, is an hour early
        now = int(time.time())
        with mock.patch.object(h, "_process_start", return_value=now - 3600):
            self.assertEqual(self.reused(started_at=now), (1, 0))

    def test_17_rounding_and_small_corrections_are_live(self):
        now = int(time.time())
        with mock.patch.object(h, "_process_start", return_value=now + 30):
            self.assertEqual(self.reused(started_at=now), (1, 0))

    BOOT = "0f0e0d0c-0b0a-4908-8706-050403020100"

    def proc(self, pid, began=5000, btime=1_000_000, boot=BOOT, me=None, pid_ns=4026531836,
             time_ns=4026531834):
        """A /proc of our own for the module: process `pid` began `began` seconds after the start of the machine; its
        reader is in the namespaces `pid_ns` and `time_ns` (None: no such file)."""
        proc = Path(self._t.name) / "proc"
        for d in (proc / str(pid), proc / str(me or os.getpid()), proc / "sys/kernel/random"):
            d.mkdir(parents=True, exist_ok=True)
        # proc(5): starttime is field 22; the name in brackets may hold blanks and brackets
        (proc / str(pid) / "stat").write_text(
            f"{pid} (a) b (c)) S {' '.join(['1'] * 18)} {began * os.sysconf('SC_CLK_TCK')} 9 9\n", encoding="utf-8")
        (proc / "stat").write_text(f"cpu 1 2\nbtime {btime}\nprocesses 5\n", encoding="utf-8")
        (proc / "sys/kernel/random/boot_id").write_text(boot + "\n", encoding="utf-8")
        (proc / "self").unlink(missing_ok=True)
        (proc / "self").symlink_to(str(me or os.getpid()))
        (proc / "self/ns").mkdir(parents=True, exist_ok=True)
        for kind, number in (("pid", pid_ns), ("time", time_ns)):  # namespaces(7): the link's text names the namespace
            (proc / "self/ns" / kind).unlink(missing_ok=True)
            if number is not None:
                (proc / "self/ns" / kind).symlink_to(f"{kind}:[{number}]")
        patch = mock.patch.object(h, "PROC", proc)
        patch.start()
        self.addCleanup(patch.stop)
        return proc

    def counts(self):
        c = h.sweep(self.dir)
        return c["runs_live"], c["runs_merged"]

    def test_18_process_start(self):
        proc = self.proc(7, began=50, btime=1000)
        self.assertEqual(h._process_start(7), 1050)
        self.assertIsNone(h._process_start(8))  # no files, as on another system
        (proc / "stat").write_text("cpu 1 2\n", encoding="utf-8")
        self.assertIsNone(h._process_start(7))  # no time of the machine's start
        (proc / "7/stat").write_text("7 (a\n", encoding="utf-8")
        self.assertIsNone(h._process_start(7))

    def lockless(self):
        """A run of this process without a lock, through `start_run`."""
        with mock.patch.object(h, "fcntl", None):
            run = h.start_run("tool", [], {}, {}, path=self.dir)
        self.assertFalse(h._lock_path(self.dir, run.run_id).exists())
        return run

    def test_19_a_live_run_outlives_any_clock_step(self):
        self.proc(os.getpid())
        run = self.lockless()
        spool = h.Spool(**run.log)
        self.addCleanup(spool.close)
        now = int(time.time())
        for step in (3600, -3600, 400 * 86400, -400 * 86400):
            with self.subTest(step=step):
                self.proc(os.getpid(), btime=now - 5000 + step)
                self.assertEqual(self.counts(), (1, 0))
        spool.battle(_battle(1))
        spool.close()
        self.assertEqual(run.finish()["spooled"], 1)

    def test_20_the_number_of_a_new_run_is_reused(self):
        now = int(time.time())
        for name, later in (("began a second later", {"began": 5001}),
                            ("another start of the machine", {"boot": self.BOOT[::-1]})):
            with self.subTest(name):
                self.proc(os.getpid(), btime=now - 5000)
                self.lockless()
                self.assertEqual(self.counts(), (1, 0))
                self.proc(os.getpid(), **{"btime": now - 5000, **later})
                self.assertEqual(self.counts(), (0, 1))

    def test_21_a_new_run_whose_process_cannot_be_told_is_live(self):
        proc = self.proc(os.getpid())
        self.lockless()
        (proc / "sys/kernel/random/boot_id").unlink()
        self.assertEqual(self.counts(), (1, 0))

    def test_22_an_unreadable_identity_shows_nothing(self):
        self.proc(os.getpid())
        for bad in ("", "x", 7, True, [], {}, self.BOOT, f"{self.BOOT}:", f"{self.BOOT}:x"):
            with self.subTest(process=bad):
                self.make(socket.gethostname(), os.getpid(), started_at=1, process=bad)
                self.assertEqual(self.counts(), (1, 0))

    def test_23_an_old_header_survives_clock_steps(self):
        now = int(time.time())
        self.make(socket.gethostname(), os.getpid(), started_at=now)
        # 14 hours: the most that a wrong time zone makes; back: any amount, also beyond START_MARGIN
        for step in (3600, -3600, 14 * 3600, -14 * 3600, -400 * 86400):
            with self.subTest(step=step):
                self.proc(os.getpid(), btime=now - 5000 + step)
                self.assertEqual(self.counts(), (1, 0))

    def test_24_an_old_header_from_days_before_the_machine_started(self):
        now = int(time.time())
        self.make(socket.gethostname(), os.getpid(), started_at=now - 3 * 86400)
        self.proc(os.getpid(), began=5, btime=now - 5000)
        self.assertEqual(self.counts(), (0, 1))

    def test_24_an_old_header_from_the_last_day_is_held_back(self):
        """The price of START_MARGIN: a reuse within a day looks the same as a clock set forward, so nothing is merged."""
        start = int(time.time()) - 5000
        self.proc(os.getpid(), began=0, btime=start)
        for age, counts in ((3600, (1, 0)), (86000, (1, 0)), (86430, (0, 1))):
            with self.subTest(age=age):
                self.make(socket.gethostname(), os.getpid(), started_at=start - age)
                self.assertEqual(self.counts(), counts)

    def test_25_the_proc_of_another_pid_namespace_shows_nothing(self):
        """/proc of the outer namespace: the number names another process there."""
        self.make(socket.gethostname(), os.getpid(), started_at=1)
        self.proc(os.getpid(), me=os.getpid() + 1)
        self.assertEqual(self.counts(), (1, 0))
        self.make(socket.gethostname(), os.getpid(), started_at=1, process=f"{self.BOOT}:1")
        self.assertEqual(self.counts(), (1, 0))

    def live_elsewhere(self, **sweeper):
        """A live run without a lock, swept by a reader whose /proc differs by `sweeper`: it stays, and loses nothing."""
        self.proc(os.getpid())
        run = self.lockless()
        spool = h.Spool(**run.log)
        self.addCleanup(spool.close)
        self.proc(os.getpid(), **sweeper)
        self.assertEqual(self.counts(), (1, 0))
        spool.battle(_battle(1))
        spool.close()
        self.assertEqual(run.finish()["spooled"], 1)

    def test_26_a_live_run_of_another_pid_namespace(self):
        """The number names another process here, which began at another time."""
        self.live_elsewhere(pid_ns=4026532219, began=7000)

    def test_27_a_live_run_of_another_time_namespace(self):
        """The same process: its start reads a day later here."""
        self.live_elsewhere(time_ns=4026532300, began=5000 + 86400)

    def test_28_a_namespace_that_cannot_be_read_shows_nothing(self):
        for unread in ({"pid_ns": None}, {"time_ns": None}):
            with self.subTest("by the sweep", **unread):
                self.live_elsewhere(began=7000, **unread)
            with self.subTest("by the writer", **unread):
                self.proc(os.getpid(), **unread)
                run = self.lockless()
                for sweeper in ({}, unread):
                    self.proc(os.getpid(), began=7000, **sweeper)
                    self.assertEqual(self.counts(), (1, 0))
                run.finish()

    def test_29_a_number_free_in_another_pid_namespace(self):
        """No process has the number here: that says nothing about the writer's namespace, until the machine restarts."""
        self.make(socket.gethostname(), _dead_pid(), process=f"{self.BOOT}:1:pid:[4026531836]:time:[4026531834]")
        for sweeper, counts in (({"pid_ns": 4026532219}, (1, 0)), ({"pid_ns": None}, (1, 0)),
                                ({"pid_ns": 4026532219, "boot": self.BOOT[::-1]}, (0, 1))):
            with self.subTest(**sweeper):
                self.proc(os.getpid(), **sweeper)
                self.assertEqual(self.counts(), counts)

    def test_30_a_number_free_in_the_same_pid_namespace(self):
        for name, ident in (("another time namespace", f"{self.BOOT}:1:pid:[4026531836]:time:[4026532300]"),
                            ("no namespaces in the header", f"{self.BOOT}:1")):
            with self.subTest(name):
                self.make(socket.gethostname(), _dead_pid(), process=ident)
                self.proc(os.getpid())
                self.assertEqual(self.counts(), (0, 1))

    def test_31_a_header_without_namespaces(self):
        """Written before the header named them: other ticks may be another namespace; another boot id shows a reuse."""
        for sweeper, counts in (({}, (1, 0)), ({"boot": self.BOOT[::-1]}, (0, 1))):
            with self.subTest(**sweeper):
                self.make(socket.gethostname(), os.getpid(), process=f"{self.BOOT}:1")
                self.proc(os.getpid(), **sweeper)
                self.assertEqual(self.counts(), counts)

    def test_32_a_writer_that_could_not_tell_its_process(self):
        """`process` is there and null: the header is not an old one, so its clock is not asked."""
        self.make(socket.gethostname(), os.getpid(), started_at=1, process=None)
        self.proc(os.getpid(), btime=int(time.time()) - 5000)
        self.assertEqual(self.counts(), (1, 0))

    def test_9_orphan_keeps_lock(self):
        self.make("x", 1, header=False)
        self.lock().write_text("", encoding="utf-8")
        c = h.sweep(self.dir)
        self.assertEqual((c["orphans"], c["runs_merged"]), (1, 0))
        self.assertEqual(self.files(), [f"{self.rid}-5.jsonl", f"{self.rid}.lock"])

    def test_10_stale_free_lock_removed(self):
        self.lock().write_text("", encoding="utf-8")
        c = h.sweep(self.dir)
        self.assertFalse(self.lock().exists())
        self.assertEqual((c["runs_merged"], c["runs_live"], c["orphans"], c["spooled"]), (0, 0, 0, 0))

    def test_11_stale_held_lock_kept(self):
        self.holder()
        c = h.sweep(self.dir)
        self.assertTrue(self.lock().exists())
        self.assertEqual(c["runs_live"], 0)

    def test_12_other_lock_names_kept(self):
        for n in ("notes.lock", "AB.lock"):
            (self.spool / n).write_text("", encoding="utf-8")
        h.sweep(self.dir)
        self.assertEqual(self.files(), ["AB.lock", "notes.lock"])

    def _fallback(self, patcher):
        self.lock().write_text("", encoding="utf-8")
        stale = self.spool / "cd34.lock"
        stale.write_text("", encoding="utf-8")
        for host, pid, merged in ((socket.gethostname(), os.getpid(), 0), (socket.gethostname(), _dead_pid(), 1),
                                  ("another-host", os.getpid(), 1)):
            self.make(host, pid)
            with patcher:
                c = h.sweep(self.dir)
            self.assertEqual(c["runs_merged"], merged)
            self.assertTrue(stale.exists())
            for f in self.spool.glob(f"{self.rid}-*.jsonl"):
                f.unlink()
            self.lock().write_text("", encoding="utf-8")

    def test_13_flock_error(self):
        self._fallback(mock.patch.object(h.fcntl, "flock", side_effect=OSError(errno.ENOTSUP, "no")))

    def test_13_no_fcntl(self):
        self._fallback(mock.patch.object(h, "fcntl", None))

    def test_14_missing_folder(self):
        gone = Path(self._t.name) / "nothing"
        h.sweep(gone)
        self.assertFalse(gone.exists())

    def test_15_no_lock_unreaped_pid_waits_then_merges(self):
        """A lockless run whose process exited but is not reaped counts live until it is. This reproduces, on any
        POSIX system, the state a non-reaping PID 1 leaves (OPT-40)."""
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.PIPE,
                             text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.make(socket.gethostname(), p.pid)
        before = self.files()
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))
        p.kill()  # no wait or poll: the child stays a zombie
        self.assertEqual(self.readline(p), "")  # EOF: the process has exited
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_IGN:  # with SIGCHLD ignored the kernel reaps at once
            c = h.sweep(self.dir)
            # a zombie-aware probe would turn this into (0, 1)
            self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))
            self.assertEqual(self.files(), before)
        p.wait(timeout=30)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"], c["spooled"]), (0, 1, 1))
        self.assertEqual(self.files(), [])
        self.assertEqual(self.nrows(), 1)


_CHILD = """
import socket, sys
from tools import history as h
socket.gethostname = lambda: sys.argv[2]
run = h.start_run("t", [], {}, {}, path=sys.argv[1])
sp = h.Spool(**run.log)
def b(n):
    return {"stage": 1, "site": "team", "group": "g", "rule": "r", "seed": n, "ults": [], "uid": "u", "state": "s",
            "heroes": [n], "units": [], "hero_blobs": {}, "input_hash": "h%d" % n, "result": 1, "damage": n,
            "battle_secs": 1.0, "error": None}
sp.battle(b(1))
print(run.run_id, flush=True)
sys.stdin.readline()
sp.battle(b(2)); sp.battle(b(3)); sp.close()
print(run.finish()["spooled"], flush=True)
"""


class RunLockTests(unittest.TestCase):
    """OPT-25 step 2: the run's parent holds `spool/<run_id>.lock` from start_run to finish."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"
        self.spool = self.dir / "spool"
        for fd in list(h._LOCKS):  # guard against a future test that leaks a lock
            os.close(fd)
        h._LOCKS.clear()
        self.addCleanup(self._drop_locks)

    @staticmethod
    def _drop_locks():
        for fd in list(h._LOCKS):
            os.close(fd)
        h._LOCKS.clear()

    def start(self):
        return h.start_run("tool", [], {}, {}, path=self.dir)

    def children(self, n=3):
        ps = []
        for i in range(n):
            p = subprocess.Popen([sys.executable, "-c", _CHILD, str(self.dir), f"host-{i}"], cwd=REPO_ROOT,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            self.addCleanup(LivenessTests.kill, p)
            ps.append(p)
        return ps, [LivenessTests.readline(p) for p in ps]

    def test_1_lock_after_start(self):
        run = self.start()
        lock = h._lock_path(self.dir, run.run_id)
        self.assertTrue(lock.exists())
        self.assertEqual(h._lock_state(lock), "held")
        r = subprocess.run([sys.executable, "-c", "import sys; from tools import history as h; "
                            "print(h._lock_state(sys.argv[1]))", str(lock)], cwd=REPO_ROOT, capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "held")
        head = json.loads((self.spool / f"{run.run_id}-0.jsonl").read_text(encoding="utf-8"))
        self.assertNotIn("machine", head)
        self.assertEqual((head["host"], head["pid"]), (socket.gethostname(), os.getpid()))
        run.finish()
        with h.Store(self.dir) as st:
            self.assertEqual(st.db.execute("select machine from runs").fetchall(), [(None,)])

    def test_2_finish(self):
        run = self.start()
        run.finish()
        self.assertFalse(h._lock_path(self.dir, run.run_id).exists())
        self.assertEqual(list(self.spool.iterdir()), [])
        self.assertFalse(h._LOCKS)
        c = run.finish()
        self.assertEqual(c["spooled"], 0)

    def test_3_merge_raises(self):
        run = self.start()
        sp = h.Spool(**run.log)
        sp.battle(_battle(1))
        sp.close()
        with mock.patch.object(h, "_merge_run", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                run.finish()
        lock = h._lock_path(self.dir, run.run_id)
        self.assertTrue(lock.exists())
        self.assertEqual(h._lock_state(lock), "free")
        self.assertEqual(len(list(self.spool.glob(f"{run.run_id}-*.jsonl"))), 2)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["spooled"]), (1, 1))
        self.assertEqual(list(self.spool.iterdir()), [])

    def test_4_release_twice(self):
        run = self.start()
        sp = h.Spool(**run.log)
        sp.battle(_battle(1))
        sp.close()
        run.release()
        run.release()
        self.assertFalse(h._LOCKS)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["runs_live"], c["spooled"]), (1, 0, 1))

    def test_live_runs_in_other_processes_survive_a_sweep(self):
        ps, ids = self.children()
        self.assertTrue(all(ids))
        before = sorted(x.name for x in self.spool.iterdir())
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"], c["spooled"]), (3, 0, 0))
        self.assertEqual(sorted(x.name for x in self.spool.iterdir()), before)
        for p in ps:
            p.stdin.write("go\n")
            p.stdin.flush()
        self.assertEqual([LivenessTests.readline(p) for p in ps], ["3", "3", "3"])
        with h.Store(self.dir) as st:
            self.assertEqual(st.db.execute("select count(*) from sightings").fetchone()[0], 9)
        self.assertEqual(list(self.spool.iterdir()), [])

    def test_killed_child_is_merged(self):
        ps, ids = self.children(1)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))
        ps[0].kill()
        ps[0].wait(timeout=30)
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["spooled"]), (1, 1))
        self.assertFalse(h._lock_path(self.dir, ids[0]).exists())

    @unittest.skipUnless(hasattr(os, "fork"), "no fork")
    def test_7_fork_child_release_keeps_parents_lock(self):
        run = self.start()
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(r)
                run.release()
                os.write(w, b"x")
            finally:
                os._exit(0)
        os.close(w)
        self.assertEqual(os.read(r, 1), b"x")
        os.close(r)
        os.waitpid(pid, 0)
        self.assertEqual(h._lock_state(h._lock_path(self.dir, run.run_id)), "held")
        self.assertEqual(h.sweep(self.dir)["runs_live"], 1)

    @unittest.skipUnless(hasattr(os, "fork"), "no fork")
    def test_7_forked_child_does_not_keep_the_lock(self):
        # the first hook makes the forked child drop its lock copy half a second late (hooks run in the order
        # registered); the pipe makes the parent wait until the child is past both hooks before it prints the pid
        code = ("import os, sys, time\nos.register_at_fork(after_in_child=lambda: time.sleep(0.5))\n"
                "from tools import history as h\n"
                "run = h.start_run('t', [], {}, {}, path=sys.argv[1])\n"
                "sp = h.Spool(**run.log)\nsp.battle(%r)\nsp.close()\n"
                "r, w = os.pipe()\n"
                "pid = os.fork()\nif pid == 0:\n    os.write(w, b'x')\n    time.sleep(60)\n    os._exit(0)\n"
                "os.close(w)\nos.read(r, 1)\n"
                "print(pid, flush=True)\nos._exit(0)\n") % (_battle(1),)
        p = subprocess.Popen([sys.executable, "-c", code, str(self.dir)], cwd=REPO_ROOT, stdout=subprocess.PIPE,
                             text=True)  # the child keeps the pipe open, so read one line, not to EOF
        self.addCleanup(p.stdout.close)
        child = int(LivenessTests.readline(p))
        p.wait(timeout=30)
        self.addCleanup(lambda: os.kill(child, 9))
        os.kill(child, 0)  # still alive
        c = h.sweep(self.dir)
        self.assertEqual((c["runs_merged"], c["runs_live"], c["spooled"]), (1, 0, 1))

    @unittest.skipIf(h.fcntl is None, "no fcntl")
    def test_8_no_locking(self):
        for patcher in (mock.patch.object(h.fcntl, "flock", side_effect=OSError(errno.ENOTSUP, "no")),
                        mock.patch.object(h, "fcntl", None)):
            with patcher:
                run = self.start()
            self.assertFalse(h._lock_path(self.dir, run.run_id).exists())
            self.assertTrue((self.spool / f"{run.run_id}-0.jsonl").exists())
            c = h.sweep(self.dir)
            self.assertEqual((c["runs_live"], c["runs_merged"]), (1, 0))
            self.assertEqual(run.finish()["spooled"], 0)
            self.assertEqual(list(self.spool.iterdir()), [])

    @unittest.skipIf(h.fcntl is None, "no fcntl")
    def test_9_stale_pass_race(self):
        self.spool.mkdir(parents=True)
        path = self.spool / "ab.lock"
        real, calls = h.fcntl.flock, []

        def flock(fd, op):
            if not calls:
                calls.append(1)
                os.unlink(path)
            return real(fd, op)
        with mock.patch.object(h.fcntl, "flock", flock):
            fd = h._take_lock(path)
        self.assertIsNotNone(fd)
        self.assertEqual(os.fstat(fd).st_nlink, 1)
        self.assertEqual(h._lock_state(path), "held")
        h._LOCKS.discard(fd)
        os.close(fd)

    def test_10_header_write_fails(self):
        with mock.patch.object(h, "canon", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.start()
        self.assertEqual(list(self.spool.glob("*.lock")), [])
        self.assertEqual(list(self.spool.glob("*-0.jsonl")), [])
        self.assertFalse(h._LOCKS)

    def unconfirmed(self):
        return h.start_run("tool", [], {}, {}, path=self.dir, unconfirmed=True)

    def folders(self):
        return [p.name for p in self.dir.glob("unconfirmed/*")]

    def test_10a_failed_start_of_an_unconfirmed_run_leaves_no_folder(self):
        with mock.patch.object(h, "canon", side_effect=OSError(errno.ENOSPC, "full")), self.assertRaises(OSError):
            self.unconfirmed()
        self.assertEqual((self.folders(), list(self.spool.iterdir())), ([], []))

    @unittest.skipIf(h.fcntl is None, "no fcntl")
    def test_an_unconfirmed_run_that_dies_during_a_sweep_goes_with_the_next(self):
        run, real = self.unconfirmed(), h._spool_only

        def dies(base):  # called between the sweep's look at the folders and its lock clean-up
            run.release()
            return real(base)
        with mock.patch.object(h, "_spool_only", dies):
            h.sweep(self.dir)
        h.sweep(self.dir)
        self.assertEqual((self.folders(), list(self.spool.iterdir())), ([], []))

    def test_an_unconfirmed_folder_without_a_lock_file_goes_when_its_process_is_gone(self):
        with mock.patch.object(h, "fcntl", None):
            run = self.unconfirmed()
        head = Path(run.log["dir"]) / "spool" / f"{run.run_id}-0.jsonl"
        line = json.loads(head.read_text(encoding="utf-8"))
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        for what, text, stays in (("alive", h.canon(line), True), ("another machine's", h.canon({**line, "host": "x"}), True),
                                  ("damaged", h.canon({**line, "pid": "7"}), True), ("no header yet", "", True),
                                  ("dead", h.canon({**line, "pid": gone.pid, "process": None}), False)):
            with self.subTest(what):
                head.write_text(text, encoding="utf-8")
                h.sweep(self.dir)
                self.assertEqual(self.folders(), [run.run_id] if stays else [])

    def test_a_sweep_leaves_an_unconfirmed_run_that_is_just_being_created(self):
        """Safe by the order in `start_run`: the lock is held before the folder exists, and `Run.finish` removes it after the folder.
        So a folder with a free lock is a dead run's. Where nothing can be locked, only a header that names a dead process says so,
        and a folder without a header stays."""
        real_mkdir, real_canon = Path.mkdir, h.canon
        for locks in (h.fcntl, None):
            with self.subTest(locks=bool(locks)), mock.patch.object(h, "fcntl", locks):
                seen = []

                def look():
                    seen.append(len(self.folders()))
                    h.sweep(self.dir)

                def mkdir(path, *a, **k):
                    real_mkdir(path, *a, **k)
                    if path.parent.parent.name == "unconfirmed" and path.name == "spool":
                        look()

                def canon(obj):  # the header's file is open and empty
                    look()
                    return real_canon(obj)
                with mock.patch.object(Path, "mkdir", mkdir), mock.patch.object(h, "canon", canon):
                    run = self.unconfirmed()
                h.sweep(self.dir)
                self.assertGreaterEqual(len(seen), 2)
                self.assertEqual(set(seen), {1})
                self.assertTrue((Path(run.log["dir"]) / "spool" / f"{run.run_id}-0.jsonl").read_text(encoding="utf-8"))
                self.assertEqual(run.finish()["unconfirmed"], True)
                self.assertEqual(self.folders(), [])

    @unittest.skipIf(h.fcntl is None, "no fcntl")
    def test_10b_failed_start_deletes_before_unlocking(self):
        events, real_unlink, real_flock = [], os.unlink, h.fcntl.flock

        def unlink(path, *a, **k):
            events.append("unlink-" + ("lock" if str(path).endswith(".lock") else "header"))
            return real_unlink(path, *a, **k)

        def flock(fd, op):
            if op == h.fcntl.LOCK_UN:
                events.append("unlock")
            return real_flock(fd, op)
        with mock.patch.object(h, "canon", side_effect=RuntimeError("boom")), \
                mock.patch.object(h.os, "unlink", unlink), mock.patch.object(h.fcntl, "flock", flock):
            with self.assertRaises(RuntimeError):
                self.start()
        self.assertEqual(events, ["unlink-header", "unlink-lock", "unlock"])
        self.assertFalse(h._LOCKS)

    @unittest.skipUnless(hasattr(os, "fork"), "no fork")
    def test_10c_inherited_run_cannot_touch_a_newer_run(self):
        run = self.start()
        plock = h._lock_path(self.dir, run.run_id)
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(r)
                mine = self.start()  # may reuse the descriptor number the parent's run had
                run.finish()
                run.release()
                ok = (h._lock_state(h._lock_path(self.dir, mine.run_id)) == "held", plock.exists(),
                      h._LOCKS == {mine._lock})
                os.write(w, b"1" if all(ok) else b"0")
                mine.finish()
            except BaseException:
                os.write(w, b"E")
            finally:
                os._exit(0)
        os.close(w)
        self.assertEqual(os.read(r, 1), b"1")
        os.close(r)
        os.waitpid(pid, 0)
        self.assertEqual(h._lock_state(plock), "held")
        self.assertEqual(run.finish()["spooled"], 0)
        self.assertEqual(list(self.spool.iterdir()), [])

    def test_11_two_argument_run(self):
        run = h.Run(self.dir, "r")
        self.assertEqual(run.log, {"dir": str(self.dir), "run_id": "r", "source": "optimizer"})
        run.release()
        self.assertEqual(run.finish()["spooled"], 0)

    def test_12_many_cycles(self):
        for _ in range(50):
            self.start().finish()
        self.assertFalse(h._LOCKS)
        self.assertEqual(list(self.spool.iterdir()), [])



class SpoolOnlyTests(unittest.TestCase):
    """OPT-37: GAMELAB_HISTORY_SPOOL_ONLY=1 keeps every spool file for another machine's sweep."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"
        self.spool = self.dir / "spool"

    def env(self, value="1"):
        return mock.patch.dict(os.environ, {"GAMELAB_HISTORY_SPOOL_ONLY": value})

    def start(self):
        return h.start_run("tool", ["--x"], {}, {"1-1": "line one"}, path=self.dir)

    def worker(self, run_id, pid, rows):
        p = self.spool / f"{run_id}-{pid}.jsonl"
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(h.canon({"k": "blob", "sha": h.sha(b"b"), "kind": "hero", "hex": "62"}) + "\n")
            for r in rows:
                f.write(h.canon({"k": "battle", "source": "optimizer", **r}) + "\n")
        return p

    def count(self, table="battles"):
        with h.Store(self.dir) as st:
            return st.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def names(self):
        return sorted(p.name for p in self.spool.iterdir())

    def make_dead(self, run, host=None):
        head = self.spool / f"{run.run_id}-0.jsonl"
        rec = json.loads(head.read_text(encoding="utf-8"))
        rec["pid"] = _dead_pid()
        if host:
            rec["host"] = host
        head.write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        run.release()
        h._lock_path(self.dir, run.run_id).unlink()

    def test_finish_keeps_files_and_removes_lock(self):
        with self.env():
            run = self.start()
            self.worker(run.run_id, 11, [_battle(1), _battle(2)])
            c = run.finish()
            self.assertEqual((c["kept"], c["spooled"], c["inserted"]), (2, 0, 0))
            self.assertEqual(len(self.names()), 2)
            self.assertFalse(h._lock_path(self.dir, run.run_id).exists())
            self.assertFalse(h._LOCKS)
            self.assertEqual(h.summary(c), "history: spool kept for another machine (2 files)")
        self.assertFalse((self.dir / "battles.db").exists())

    def test_env_other_values_are_today(self):
        for v in ("0", "true", "", "11"):
            with self.subTest(v=v), self.env(v):
                run = self.start()
                c = run.finish()
                self.assertNotIn("kept", c)
        self.assertEqual(self.names(), [])

    def test_sweep_touches_nothing_then_later_merges(self):
        run = self.start()
        self.worker(run.run_id, 5, [_battle(1), _battle(2), _battle(3)])
        self.make_dead(run)
        before = self.names()
        with self.env():
            t = h.sweep(self.dir)
            self.assertEqual((t["spooled"], t["runs_merged"], t["orphans"]), (0, 0, 0))
        self.assertEqual(self.names(), before)
        t = h.sweep(self.dir)
        self.assertEqual((t["spooled"], t["inserted"], t["runs_merged"]), (3, 3, 1))
        self.assertEqual(self.count(), 3)
        self.assertEqual(self.names(), [])

    def test_finished_run_files_merge_later(self):
        with self.env():
            run = self.start()
            self.worker(run.run_id, 11, [_battle(1), _battle(2)])
            run.finish()
        head = self.spool / f"{run.run_id}-0.jsonl"  # the Mac's sweep sees the header of another host
        head.write_bytes(head.read_bytes().replace(b'"host":"', b'"host":"x-'))
        t = h.sweep(self.dir)
        self.assertEqual((t["spooled"], t["inserted"]), (2, 2))
        self.assertEqual(self.count(), 2)

    def test_header_from_another_host_merges(self):
        run = self.start()
        self.worker(run.run_id, 5, [_battle(1)])
        self.make_dead(run, host="some-other-machine")
        t = h.sweep(self.dir)
        self.assertEqual((t["spooled"], t["runs_merged"]), (1, 1))
        self.assertEqual(self.count(), 1)

    def test_worker_before_header_is_orphan_then_merges(self):
        run = self.start()
        head = self.spool / f"{run.run_id}-0.jsonl"
        run.release()
        h._lock_path(self.dir, run.run_id).unlink()
        keep = head.read_bytes()
        head.unlink()
        self.worker(run.run_id, 5, [_battle(1)])
        t = h.sweep(self.dir)
        self.assertEqual((t["orphans"], t["spooled"]), (1, 0))
        self.assertEqual(len(self.names()), 1)
        head.write_bytes(keep.replace(b'"host":"', b'"host":"x-'))  # arrives later, from another host
        t = h.sweep(self.dir)
        self.assertEqual((t["orphans"], t["spooled"], t["inserted"]), (0, 1, 1))
        self.assertEqual(self.count(), 1)

    def test_same_file_adopted_twice_counts_already(self):
        run = self.start()
        w = self.worker(run.run_id, 5, [_battle(1), _battle(2)])
        self.make_dead(run)
        copy = w.read_bytes()
        h.sweep(self.dir)
        self.assertEqual(self.count(), 2)
        w.write_bytes(copy)  # shipped again
        t = h.sweep(self.dir)
        self.assertEqual((t["already"], t["inserted"], t["spooled"]), (2, 0, 0))
        self.assertEqual(self.count(), 2)

    def test_cut_last_line_counts_truncated(self):
        run = self.start()
        w = self.worker(run.run_id, 5, [_battle(1), _battle(2)])
        data = w.read_bytes()
        w.write_bytes(data[:-20])
        self.make_dead(run)
        t = h.sweep(self.dir)
        self.assertEqual((t["truncated"], t["spooled"]), (1, 1))

    def test_marker_survives_sweep_without_env(self):
        (self.dir).mkdir(parents=True, exist_ok=True)
        (self.dir / "SPOOL_ONLY").write_text("", encoding="utf-8")
        run = self.start()
        self.worker(run.run_id, 11, [_battle(1), _battle(2)])
        c = run.finish()
        self.assertEqual(c["kept"], 2)
        head = self.spool / f"{run.run_id}-0.jsonl"
        head.write_bytes(head.read_bytes().replace(b'"host":"', b'"host":"x-'))  # a dead run, another host
        before = self.names()
        t = h.sweep(self.dir)  # no env: the marker alone keeps the files
        self.assertEqual((t["spooled"], t["runs_merged"]), (0, 0))
        self.assertEqual(self.names(), before)
        self.assertFalse(h._spool_only(None))
        self.assertTrue(h._spool_only(self.dir))

    def test_finish_line_sets_finished_at_on_merge(self):
        with self.env():
            run = self.start()
            self.worker(run.run_id, 11, [_battle(1)])
            run.finish()
        head = self.spool / f"{run.run_id}-0.jsonl"
        head.write_bytes(head.read_bytes().replace(b'"host":"', b'"host":"x-'))
        t = h.sweep(self.dir)
        self.assertEqual((t["spooled"], t["bad_lines"], t["truncated"]), (1, 0, 0))
        with h.Store(self.dir) as st:
            self.assertEqual(st.db.execute("SELECT finished_at IS NOT NULL FROM runs").fetchall(), [(1,)])


class InterruptedRunTests(unittest.TestCase):
    """OPT-38: a `finish` that runs while an exception unwinds merges the run but leaves finished_at NULL."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"
        self.spool = self.dir / "spool"

    def start(self):
        run = h.start_run("tool", ["--x"], {}, {"1-1": "line one"}, path=self.dir)
        p = self.spool / f"{run.run_id}-11.jsonl"
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(h.canon({"k": "blob", "sha": h.sha(b"b"), "kind": "hero", "hex": "62"}) + "\n")
            f.write(h.canon({"k": "battle", "source": "optimizer", **_battle(1)}) + "\n")
        return run

    def check(self, finished):
        with h.Store(self.dir) as st:
            self.assertEqual(st.db.execute("SELECT COUNT(*) FROM battles").fetchone()[0], 1)
            rows = st.db.execute("SELECT finished_at IS NOT NULL FROM runs").fetchall()
        self.assertEqual(rows, [(1 if finished else 0,)])
        self.assertEqual(list(self.spool.iterdir()), [])
        self.assertEqual(h._LOCKS, set())

    def test_a_clean_finish_sets_it(self):
        self.start().finish()
        self.check(True)

    def test_b_exception_in_flight_leaves_null(self):
        for exc in (KeyboardInterrupt, RuntimeError, SystemExit):
            with self.subTest(exc=exc.__name__):
                self._t.cleanup()
                self._t = tempfile.TemporaryDirectory()
                self.addCleanup(self._t.cleanup)
                self.dir = Path(self._t.name) / "hist"
                self.spool = self.dir / "spool"
                with self.assertRaises(exc):
                    run = self.start()
                    try:
                        raise exc()
                    finally:
                        run.finish()
                self.check(False)

    def test_c_finish_inside_an_except_block_of_the_caller(self):
        run = self.start()
        try:
            raise ValueError("x")
        except ValueError:
            run.finish()
        self.check(False)

    def test_d_clean_run_inside_an_unrelated_outer_handler(self):
        try:
            raise ValueError("outer")
        except ValueError:
            run = self.start()
            run.finish()
        self.check(True)

    def test_e_new_exception_inside_an_outer_handler(self):
        try:
            raise ValueError("outer")
        except ValueError:
            run = self.start()
            with self.assertRaises(KeyError):
                try:
                    raise KeyError("inner")
                finally:
                    run.finish()
        self.check(False)

    def test_f_exception_caught_inside_the_body_then_normal_finish(self):
        run = self.start()
        try:
            raise ValueError("handled")
        except ValueError:
            pass
        run.finish()
        self.check(True)

    def test_g_spool_only_interrupted_appends_no_finish_line(self):
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_SPOOL_ONLY": "1"}):
            run = self.start()
            head = self.spool / f"{run.run_id}-0.jsonl"
            with self.assertRaises(RuntimeError):
                try:
                    raise RuntimeError("x")
                finally:
                    counts = run.finish()
        self.assertEqual(len(head.read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(json.loads(head.read_text(encoding="utf-8").splitlines()[0])["k"], "run")
        self.assertEqual(sorted(p.suffix for p in self.spool.iterdir()), [".jsonl", ".jsonl"])
        self.assertFalse(h._lock_path(self.dir, run.run_id).exists())
        self.assertEqual(h._LOCKS, set())
        self.assertEqual(h.summary(counts), "history: spool kept for another machine (2 files)")
        head.write_bytes(head.read_bytes().replace(b'"host":"', b'"host":"x-'))
        t = h.sweep(self.dir)  # the mode is off here
        self.assertEqual((t["spooled"], t["bad_lines"], t["truncated"]), (1, 0, 0))
        self.check(False)


class MarkUnfinishedTests(unittest.TestCase):
    """OPT-38: `mark-unfinished` clears finished_at and nothing else."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = Path(self._t.name) / "hist"
        self.a = self.finished_run(1)
        self.b = self.unfinished_run(2)

    def finished_run(self, n):
        run = h.start_run("tool", [], {}, {"1-1": "l"}, path=self.dir)
        p = self.dir / "spool" / f"{run.run_id}-11.jsonl"
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(h.canon({"k": "blob", "sha": h.sha(b"b"), "kind": "hero", "hex": "62"}) + "\n")
            f.write(h.canon({"k": "battle", "source": "optimizer", **_battle(n)}) + "\n")
        run.finish()
        return run.run_id

    def unfinished_run(self, n):
        run = h.start_run("tool", [], {}, {"1-1": "l"}, path=self.dir)
        head = self.dir / "spool" / f"{run.run_id}-0.jsonl"
        rec = json.loads(head.read_text(encoding="utf-8"))
        rec["pid"] = _dead_pid()
        head.write_text(h.canon(rec) + "\n", encoding="utf-8", newline="\n")
        run.release()
        h._lock_path(self.dir, run.run_id).unlink(missing_ok=True)  # the lockless rule: host and pid
        h.sweep(self.dir)
        return run.run_id

    def q(self, sql):
        with h.Store(self.dir) as st:
            return st.db.execute(sql).fetchall()

    def cli(self, *args, dir=True):
        out, err = io.StringIO(), io.StringIO()
        argv = (["--dir", str(self.dir)] if dir else []) + list(args)
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = h.main(argv)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_one_finished(self):
        before = self.q("SELECT spooled, inserted FROM runs WHERE run_id='%s'" % self.a)
        counts = [self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("battles", "sightings")]
        fin = h.stats(self.dir)["runs_finished"]
        old = h.mark_unfinished([self.a], self.dir)
        self.assertIsNotNone(old[self.a])
        self.assertEqual(self.q("SELECT finished_at FROM runs WHERE run_id='%s'" % self.a), [(None,)])
        self.assertEqual(self.q("SELECT spooled, inserted FROM runs WHERE run_id='%s'" % self.a), before)
        self.assertEqual([self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("battles", "sightings")], counts)
        self.assertEqual(h.stats(self.dir)["runs_finished"], fin - 1)

    def test_two_ids(self):
        code, out, _ = self.cli("mark-unfinished", self.a, self.b)
        self.assertEqual(code, 0)
        self.assertIn(f"{self.b}: not marked finished, nothing to clear", out)
        self.assertIn("cleared 1 of 2 runs", out)

    def test_same_id_twice(self):
        code, out, _ = self.cli("mark-unfinished", self.a, self.a)
        self.assertEqual(code, 0)
        self.assertIn("cleared 1 of 1 runs", out)

    def test_second_invocation(self):
        self.cli("mark-unfinished", self.a)
        code, out, _ = self.cli("mark-unfinished", self.a)
        self.assertEqual(code, 0)
        self.assertIn("nothing to clear", out)
        self.assertIn("cleared 0 of 1 runs", out)

    def test_unknown_id_changes_nothing(self):
        code, _, _ = self.cli("mark-unfinished", self.a, "nope")
        self.assertNotEqual(code, 0)
        self.assertIsInstance(code, str)
        self.assertIn("nothing changed", code)
        self.assertEqual(self.q("SELECT finished_at IS NOT NULL FROM runs WHERE run_id='%s'" % self.a), [(1,)])

    def test_prefix_and_upper_case_unknown(self):
        for bad in (self.a[:8], self.a.upper()):
            code, _, _ = self.cli("mark-unfinished", bad)
            self.assertNotEqual(code, 0)
        self.assertEqual(self.q("SELECT finished_at IS NOT NULL FROM runs WHERE run_id='%s'" % self.a), [(1,)])

    def test_no_ids(self):
        code, _, _ = self.cli("mark-unfinished")
        self.assertEqual(code, 2)

    def test_no_store(self):
        empty = Path(self._t.name) / "empty"
        with self.assertRaises(LookupError):
            h.mark_unfinished(["x"], empty)
        self.assertFalse(empty.exists())

    def test_dir_resolution(self):
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(self.dir)}):
            code, out, _ = self.cli("mark-unfinished", self.a, dir=False)
        self.assertEqual(code, 0)
        self.assertIn("cleared 1 of 1 runs", out)
