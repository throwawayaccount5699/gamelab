"""Tests of tools.learn backtest and gamelab.learn.tables on made-up stores and tables (no engine, no game data)."""

import contextlib
import hashlib
import io
import itertools
import json
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamelab.learn import tables as T
from tools import learn, nearby

SCHEMA = """
CREATE TABLE runs (run_id TEXT PRIMARY KEY, started_at, options);
CREATE TABLE battles (battle_key TEXT PRIMARY KEY, grp, seed, uid, team_key, units, result, damage, error);
CREATE TABLE sightings (battle_key, run_id, pid, seq, source, site, stage, line);
CREATE TABLE records (record_id, mode, grp, units);
"""

W = {h: 0.3 * ((h * 7) % 11) for h in range(1, 11)}  # made-up hero effects, 10 heroes


def additive(heroes=range(1, 11)):
    return {t: 1000.0 * math.exp(sum(W[h] for h in t)) for t in itertools.combinations(heroes, 5)}


def make_store(path, tables, options=None):
    """`tables`: {(run_id, stage): [(seed, team, damage)]}."""
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    n = 0
    for (run, stage), rows in tables.items():
        opts = {"score": "damage"} if options is None else options.get(run, {"score": "damage"})
        db.execute("INSERT OR IGNORE INTO runs VALUES (?, 1, ?)", (run, json.dumps(opts)))
        for seed, team, damage in rows:
            n += 1
            key = f"b{n}"
            db.execute("INSERT INTO battles VALUES (?, 1, ?, 9, ?, NULL, 0, ?, NULL)",
                       (key, seed, "-".join(map(str, team)), damage))
            db.execute("INSERT INTO sightings VALUES (?, ?, 0, ?, 'optimizer', 'team', ?, 'L')",
                       (key, run, n, str(stage)))
    db.commit()
    db.close()


def rows_of(table, seed=1):
    return [(seed, t, d) for t, d in table.items()]


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = learn.main(argv, out=lambda s: out.write(s + "\n"))
    return rc, out.getvalue(), err.getvalue()


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def store(self, tables, options=None):
        make_store(self.dir / "battles.db", tables, options)
        return ["backtest", "--history-dir", str(self.dir)]

    def test_no_store_exits_1(self):
        rc, out, err = run_main(["backtest", "--history-dir", str(self.dir)])
        self.assertEqual(rc, 1)
        self.assertIn("no store", err)

    def test_no_damage_table(self):
        argv = self.store({("r1", 100): rows_of(additive())}, {"r1": {"score": "win"}})
        rc, out, _ = run_main(argv)
        self.assertEqual(rc, 0)
        self.assertIn("damage tables: 0", out)

    def test_incomplete_table_is_skipped_and_counted(self):
        table = additive()
        part = dict(list(table.items())[:-1])
        argv = self.store({("r1", 100): rows_of(part)})
        rc, out, _ = run_main(argv)
        self.assertEqual(rc, 0)
        self.assertIn("damage tables: 1 (usable 0, incomplete 1, fewer than 30 teams 0)", out)
        self.assertNotIn("fixed order", out)

    def test_table_of_fewer_than_30_teams(self):
        small = {t: 100.0 + i for i, t in enumerate(itertools.combinations(range(1, 8), 5))}
        self.assertEqual(len(small), 21)
        argv = self.store({("r1", 100): rows_of(small)})
        rc, out, _ = run_main(argv)
        self.assertIn("usable 0, incomplete 0, fewer than 30 teams 1", out)
        self.assertIsNone(T.starts(small))

    def test_two_seeds_use_the_most_played(self):
        table = additive()
        other = {t: 1.0 for t in list(table)[:40]}
        argv = self.store({("r1", 100): rows_of(table, 1) + rows_of(other, 2)})
        db = nearby.open_ro(self.dir / "battles.db")
        found, counts = learn.read_damage_tables(db)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["complete"])
        self.assertEqual(found[0]["table"], table)

    def test_run_without_pool_benches_ascending(self):
        argv = self.store({("r1", 100): rows_of(additive())}, {"r1": {"score": "damage"}})
        db = nearby.open_ro(self.dir / "battles.db")
        found, _ = learn.read_damage_tables(db)
        self.assertEqual(found[0]["pool"], [])
        self.assertEqual(T.bench_order(found[0]["table"], found[0]["pool"]), list(range(1, 11)))
        self.assertEqual(T.bench_order(found[0]["table"], [7, 3]), [7, 3, 1, 2, 4, 5, 6, 8, 9, 10])

    def test_pool_option_sets_bench_order(self):
        argv = self.store({("r1", 100): rows_of(additive())}, {"r1": {"score": "damage", "pool": "10,9,8,7,6,5,4,3,2,1"}})
        db = nearby.open_ro(self.dir / "battles.db")
        found, _ = learn.read_damage_tables(db)
        self.assertEqual(found[0]["pool"], list(range(10, 0, -1)))

    def test_store_is_not_written(self):
        argv = self.store({("r1", 100): rows_of(additive())})
        p = self.dir / "battles.db"
        before = hashlib.sha256(p.read_bytes()).hexdigest()
        rc, out, _ = run_main(argv)
        self.assertEqual(rc, 0)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), before)
        self.assertEqual([x.name for x in self.dir.iterdir()], ["battles.db"])
        db = nearby.open_ro(p)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM runs")

    def test_json_inside_repo_exits_2(self):
        argv = self.store({("r1", 100): rows_of(additive())})
        rc, out, err = run_main(argv + ["--json", str(Path(learn.__file__).parent / "x.json")])
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertFalse((Path(learn.__file__).parent / "x.json").exists())

    def test_json_outside_repo_is_written(self):
        argv = self.store({("r1", 100): rows_of(additive())})
        p = self.dir / "out.json"
        rc, out, _ = run_main(argv + ["--json", str(p)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["damage"]["usable"], 1)


class KindsTests(unittest.TestCase):
    def test_both_move_sets_and_processes_change_nothing(self):
        found = [{"run": r, "stage": "100", "pool": [], "table": additive(), "complete": True} for r in ("a", "b")]
        one, four = [], []
        a = learn.backtest_tables(found, one.append, jobs=1)
        b = learn.backtest_tables(found, four.append, jobs=4)
        self.assertEqual((a, one), (b, four))
        self.assertEqual(sum(line.startswith("fixed order:") for line in one), 2)
        self.assertEqual(sum(line.startswith("leave-one-table-out") for line in one), 2)
        self.assertIn("the tables know neither squares nor artifacts", "\n".join(one))
        self.assertEqual(a["default_kinds"]["fixed"][4], a["fixed"][4])


class ClimbTests(unittest.TestCase):
    def test_additive_table_model_needs_fewer_lookups(self):
        table = additive()
        # the run's own pool lists the best heroes last, the worst order for a fixed climb
        pool = sorted(range(1, 11), key=lambda h: W[h])
        bench_all = T.bench_order(table, pool)
        self.assertEqual(bench_all, pool)
        starts = T.starts(table)
        self.assertEqual(len(starts), 30)

        def total(model):
            used = 0
            for s in starts:
                bench = [h for h in bench_all if h not in s]
                order = learn.MoveOrder(lambda d: math.log(max(d, 1)), 1.0, 8).order if model else None
                first, ended = learn.climb(table, s, bench, order)
                self.assertTrue(ended)
                used += first
            return used

        fixed, model = total(False), total(True)
        self.assertLess(model, fixed)

    def test_run_table_counts(self):
        t = {"table": additive(), "pool": [], "complete": True}
        r = learn.run_table(t, False)
        self.assertEqual(r[4], 30)
        self.assertLessEqual(r[0], r[1])
        self.assertLessEqual(r[1], r[2])


class TableTests(unittest.TestCase):
    def test_pick_seed_ties_and_duplicates(self):
        rows = [(2, (3, 1, 2), 5.0), (2, (1, 2, 3), 9.0), (1, (1, 2, 3), 1.0), (1, (1, 2, 4), 2.0)]
        self.assertEqual(T.pick_seed(rows), {(1, 2, 3): 1.0, (1, 2, 4): 2.0})
        self.assertEqual(T.pick_seed(rows[::-1]), T.pick_seed(rows))
        self.assertEqual(T.pick_seed([]), {})


if __name__ == "__main__":
    unittest.main()
