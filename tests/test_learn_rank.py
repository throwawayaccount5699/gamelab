"""Tests of gamelab.learn.rank, gamelab.learn.split and the `export` and `rank` commands of tools.learn, on made-up
searches (no engine, no game data)."""
import contextlib
import io
import itertools
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamelab import paths
from gamelab.learn import rank, split
from tools import learn


def search(stage, win, secs=None, damage=None, line=2, run="r", number=None, enemies=(1, 2)):
    n = len(win)
    return {"line": line, "stage": stage, "run": run, "number": stage if number is None else number, "win": win,
            "secs": secs or [30] * n, "damage": damage or list(range(n)), "enemies": [{"tid": t} for t in enemies]}


class Rank(unittest.TestCase):
    def test_key_is_win_then_time_then_damage(self):
        rows = [(0, 10, 99), (1, 40, 5), (1, 30, 1), (1, 30, 2)]
        self.assertEqual(max(rows, key=lambda r: rank.key(*r)), (1, 30, 2))
        self.assertEqual(rank.key(0, 5, 7), rank.key(0, 80, 7))  # the time of a loss counts nothing

    def test_levels(self):
        s = search(1, [1, 1, 1, 0, 1], [40, 40, 43, 5, 45], [1, 2, 9, 99, 9])
        self.assertEqual(rank.levels(s), {"Q0": {0, 1, 2, 4}, "Q1": {0, 1, 2}, "Q2": {0, 1}, "Q3": {1}})
        self.assertEqual(rank.levels(search(1, [1, 1], [10, 13]))["Q1"], {0, 1})  # 3 s, though over 10%
        self.assertIsNone(rank.levels(search(1, [0, 0])))

    def test_order_ties_go_to_the_team_key(self):
        self.assertEqual(rank.order([1, 2, 2, 0], [0, 0, 0, 5]), [1, 2, 0, 3])
        self.assertEqual(rank.battles([3, 1, 0, 2], {0, 2}), 3)

    def test_history_is_only_earlier_stages_of_the_line(self):
        ss = [search(n, [1], run=r) for n, r in ((5, "b"), (5, "a"), (3, "a"), (4, "a"), (2, "a"), (9, "a"))]
        ss.append(search(1, [1], line=3))
        near, window = rank.history(ss)[0]
        self.assertEqual((near, window), ([4, 2, 3], [4, 2, 3]))
        self.assertEqual(rank.history(ss)[5][0], [3, 1, 0])  # two runs of one stage are two searches
        self.assertEqual(rank.targets(ss, rank.history(ss)), [0, 1, 5])
        for i, (near, window) in enumerate(rank.history(ss)):
            self.assertTrue(all(ss[j]["stage"] < ss[i]["stage"] and ss[j]["line"] == ss[i]["line"]
                                for j in near + window))

    def test_window_counts_stages(self):
        ss = [search(n, [1]) for n in range(1, 61)] + [search(59, [1], run="q")]
        self.assertEqual(len(rank.history(ss)[59][1]), 51)  # 50 stages, one of them searched twice

    def test_simple_orders(self):
        ss = [search(1, [1, 0, 1, 0]), search(2, [0, 0, 1, 1], [90, 90, 60, 20]), search(3, [1, 0, 0, 1], [30, 1, 1, 20]),
              search(4, [0, 1, 0, 0])]
        # the last three: 1, 2, 1, 1 wins; the mean value parts the ties; team 1 won once, long ago
        ss.insert(0, search(0, [0, 1, 0, 0]))
        near, window = rank.history(ss)[4]
        self.assertEqual((near, window), ([1, 2, 3], [0, 1, 2, 3]))
        simple, most = rank.simple_orders(ss, near, window)
        self.assertEqual(simple, [3, 0, 2, 1])
        self.assertEqual(most, [0, 2, 3, 1])

    def test_count(self):
        self.assertEqual(rank.count([dict.fromkeys(rank.LEVELS, 20), dict.fromkeys(rank.LEVELS, 101)])["Q3"],
                         [1, 1, 1, 2, 2])


class Split(unittest.TestCase):
    def setUp(self):
        self.ss = [search(1000 * line + n, [1], line=line, number=n, enemies=(1000 * line, n * 1000 + line))
                   for line in (2, 3, 9, 10) for n in range(1, 201)]
        self.parts = split.parts(self.ss)

    def test_blocks_cover_every_search_once_and_keep_a_margin(self):
        tests = [i for f in range(5) for i in self.parts[f"block{f}"]["test"]]
        self.assertEqual(sorted(tests), list(range(len(self.ss))))
        for part in self.parts.values():
            held = {(self.ss[i]["line"], self.ss[i]["number"]) for i in part["test"]}
            for i in part["train"]:
                for d in range(-3, 4):
                    self.assertNotIn((self.ss[i]["line"], self.ss[i]["number"] + d), held)

    def test_margin_drops_three_stages_and_no_more(self):
        train = {self.ss[i]["number"] for i in self.parts["block1"]["train"] if self.ss[i]["line"] == 2}
        self.assertIn(16, train)
        self.assertNotIn(17, train)
        self.assertNotIn(42, train)
        self.assertIn(43, train)

    def test_lines_and_late(self):
        self.assertEqual({self.ss[i]["line"] for i in self.parts["lines"]["test"]}, {9, 10})
        self.assertEqual({self.ss[i]["line"] for i in self.parts["lines"]["train"]}, {2, 3})
        self.assertEqual({self.ss[i]["number"] for i in self.parts["late"]["test"]}, set(range(161, 201)))
        self.assertEqual(max(self.ss[i]["number"] for i in self.parts["late"]["train"]), 157)

    def test_twins_have_the_enemies_of_a_search_outside_the_test(self):
        self.assertEqual(self.parts["block0"]["twins"], [])
        self.ss[0]["enemies"] = list(reversed(self.ss[30]["enemies"]))  # numbers 1 and 31 of line 2
        parts = split.parts(self.ss)
        self.assertEqual((parts["block0"]["twins"], parts["block1"]["twins"], parts["lines"]["twins"]), ([0], [30], []))

    def test_digest_follows_the_searches(self):
        a = split.digest(self.ss)
        self.assertEqual(a, split.digest(self.ss))
        self.assertNotEqual(a, split.digest(self.ss[:-1]))


POOL = range(1, 8)
TEAMS = ["-".join(map(str, t)) for t in itertools.combinations(POOL, 5)]


def stores(folder, stages=8):
    """A made-up history store and site store: one pool of 7 heroes on line 2, team `(stage + i) % 21 < 5` wins."""
    store, site = sqlite3.connect(folder / "battles.db"), sqlite3.connect(folder / "site.db")
    store.executescript("CREATE TABLE runs (run_id, started_at, seed_list, account_state);"
                        "CREATE TABLE battles (battle_key, seed, team_key, result, battle_secs, damage, error);"
                        "CREATE TABLE sightings (battle_key, run_id, source, site, stage, line);")
    site.executescript("CREATE TABLE stages (stage, number); CREATE TABLE enemies (stage, json);"
                       "CREATE TABLE heroes (id, json);")
    for stage in range(1, stages + 1):
        store.execute("INSERT INTO runs VALUES (?, ?, '[7, 8]', 'x')", (f"r{stage}", stage))
        site.execute("INSERT INTO stages VALUES (?, ?)", (stage, stage))
        unit = {"tid": 50 + stage, "cell": [0, 1], "level": 9, "attribs": {"HP": 5.0, "ATK": 0}}
        site.execute("INSERT INTO enemies VALUES (?, ?)", (stage, json.dumps({"units": [unit]})))
        for i, team in enumerate(TEAMS):
            rows = [(7, 1 if (stage + i) % 21 < 5 else 2)] + ([(8, 1)] if i == 0 else [])  # another seed: not read
            for seed, result in rows:
                key = f"{stage}/{i}/{seed}"
                store.execute("INSERT INTO battles VALUES (?, ?, ?, ?, ?, ?, NULL)", (key, seed, team, result, 20 + i, i))
                store.execute("INSERT INTO sightings VALUES (?, ?, 'optimizer', 'team', ?, 2)", (key, f"r{stage}", str(stage)))
    site.execute("INSERT INTO heroes VALUES (1, ?)", (json.dumps({"job": 2, "name": "x"}),))
    for db in (store, site):
        db.commit()
        db.close()


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = learn.main([str(a) for a in argv], out=lambda s: out.write(s + "\n"))
    return rc, out.getvalue(), err.getvalue()


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        stores(self.dir)
        self.file = self.dir / "searches.json"
        self.export = ("export", "--history-dir", self.dir, "--site", self.dir / "site.db", "--out")

    def test_export_then_rank(self):
        rc, out, err = run_main(*self.export, self.file)
        self.assertEqual((rc, err), (0, ""))
        data = json.loads(self.file.read_text())
        self.assertEqual((data["pool"], data["k"], len(data["searches"]), data["heroes"]["1"]),
                         (list(POOL), 5, 8, {"job": 2}))
        s = data["searches"][0]
        self.assertEqual((sum(s["win"]), s["secs"][0], s["number"], s["enemies"][0]["stats"]), (5, 20, 1, {"HP": 5.0}))
        self.assertEqual(s["win"][0], 1)
        scores = {"split": split.digest(data["searches"]), "name": "x",
                  "scores": {"block": {split.name(s): [rank.value(w, t) for w, t in zip(s["win"], s["secs"])]
                                       for s in data["searches"]}}}
        path = self.dir / "perfect.json"
        path.write_text(json.dumps(scores))
        rc, out, err = run_main("rank", self.file, "--scores", path)
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("8 searches, 5 with a winner", out)
        for name in ("simple order", "won most", "perfect"):
            self.assertIn(name, out)
        scores["split"] = "another"
        path.write_text(json.dumps(scores))
        rc, _, err = run_main("rank", self.file, "--scores", path)
        self.assertEqual(rc, 2)
        self.assertIn("made on split another", err)

    def test_refuses_a_path_inside_the_repository(self):
        inside = paths.REPO_ROOT / "searches.json"
        rc, _, err = run_main(*self.export, inside)
        self.assertEqual(rc, 2)
        self.assertIn("inside the source tree", err)
        self.assertFalse(inside.exists())

    def test_a_missing_file_is_exit_1(self):
        self.assertEqual(run_main("rank", self.dir / "none.json")[0], 1)


if __name__ == "__main__":
    unittest.main()
