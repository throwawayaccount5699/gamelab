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

    def test_history_stays_in_the_season(self):
        ss = [dict(search(n, [1], number=n), season=1) for n in range(1, 6)]
        ss += [dict(search(100 + n, [1], number=n), season=2) for n in range(1, 6)]
        got = rank.history(ss)
        self.assertEqual(got[5], ([], []))  # stage 1 of the new season
        self.assertEqual(got[9][1], [5, 6, 7, 8])

    def test_history_without_the_newest_stages(self):
        ss = [search(n, [1]) for n in range(1, 9)] + [search(7, [1], run="q")]
        self.assertEqual(rank.history(ss, 2)[7][1], [0, 1, 2, 3, 4])  # stages 7 (searched twice) and 6 are missing
        self.assertEqual(rank.history(ss, 9)[7], ([], []))

    def test_a_stage_that_is_only_asked_for_is_no_history(self):
        ss = [search(1, [1]), dict(search(2, [0]), asked=True), dict(search(3, [0]), asked=True)]
        self.assertEqual(rank.history(ss)[2][1], [0])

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

    def test_a_line_of_another_season_is_another_line(self):
        old = [dict(s, season=1) for s in self.ss if s["line"] == 2]
        new = [dict(s, season=2, stage=s["stage"] + 9000) for s in old[:50]]
        ss, n = old + new, len(old)
        late = split.parts(ss)["late"]["test"]
        self.assertEqual({ss[i]["number"] for i in late if i < n}, set(range(161, 201)))
        self.assertEqual({ss[i]["number"] for i in late if i >= n}, set(range(41, 51)))
        self.assertIn(n + 9, split.known(ss, range(len(ss)), 10)[9])  # the same number in the other season is not next door
        self.assertIn(n + 9, split.hold_out(ss, range(len(ss)), [9]))
        fit, _ = split.forward(ss, range(len(ss)))[0]
        self.assertEqual(max(ss[i]["number"] for i in fit if i >= n), 7)  # a fifth of 50, less the margin

    def test_digest_is_that_of_the_same_searches_exported_without_a_season(self):
        self.assertEqual(split.digest([dict(s, season=1) for s in self.ss]), split.digest(self.ss))

    def test_twins_have_the_enemies_of_a_search_outside_the_test(self):
        self.assertEqual(self.parts["block0"]["twins"], [])
        self.ss[0]["enemies"] = list(reversed(self.ss[30]["enemies"]))  # numbers 1 and 31 of line 2
        parts = split.parts(self.ss)
        self.assertEqual((parts["block0"]["twins"], parts["block1"]["twins"], parts["lines"]["twins"]), ([0], [30], []))

    def test_digest_follows_the_searches(self):
        a = split.digest(self.ss)
        self.assertEqual(a, split.digest(self.ss))
        self.assertNotEqual(a, split.digest(self.ss[:-1]))
        for change in ({"win": [0]}, {"secs": [31]}, {"damage": [1]}):  # a changed result is another split
            self.assertNotEqual(a, split.digest([dict(self.ss[0], **change), *self.ss[1:]]))

    def test_known_is_only_training_searches_and_none_next_door(self):
        for part, p in self.parts.items():
            for i, js in enumerate(split.known(self.ss, p["train"], 10)):
                self.assertLessEqual(js, set(p["train"]), part)
                near = [j for j in js if self.ss[j]["line"] == self.ss[i]["line"]
                        and abs(self.ss[j]["number"] - self.ss[i]["number"]) <= 10]
                self.assertEqual(near, [], part)
        far = split.known(self.ss, range(len(self.ss)), 10, far=True)
        self.assertEqual({self.ss[j]["line"] for j in far[0]}, {3, 9, 10})

    def test_forward_checks_each_piece_with_earlier_stages_only(self):
        train = self.parts["late"]["train"]
        folds = split.forward(self.ss, train)
        self.assertEqual(len(folds), split.FOLDS - 1)
        for fit, check in folds:
            self.assertTrue(fit and check and set(fit) | set(check) <= set(train))
            for line in (2, 3, 9, 10):
                newest = max(self.ss[i]["number"] for i in fit if self.ss[i]["line"] == line)
                self.assertGreater(min(self.ss[i]["number"] for i in check if self.ss[i]["line"] == line), newest + split.MARGIN)


POOL = range(1, 8)
TEAMS = ["-".join(map(str, t)) for t in itertools.combinations(POOL, 5)]


def stores(folder, stages=8):
    """A made-up history store and site store: one pool of 7 heroes on line 2, team `(stage + i) % 21 < 5` wins."""
    store, site = sqlite3.connect(folder / "battles.db"), sqlite3.connect(folder / "site.db")
    store.executescript("CREATE TABLE runs (run_id, started_at, seed_list, account_state, options);"
                        "CREATE TABLE battles (battle_key, seed, team_key, result, battle_secs, damage, error);"
                        "CREATE TABLE sightings (battle_key, run_id, source, site, stage, line);")
    site.executescript("CREATE TABLE stages (stage, season, line, number); CREATE TABLE enemies (stage, json);"
                       "CREATE TABLE heroes (id, json);")
    for stage in range(1, stages + 1):
        store.execute("INSERT INTO runs VALUES (?, ?, '[7, 8]', 'x', NULL)", (f"r{stage}", stage))
        site.execute("INSERT INTO stages VALUES (?, 1, 2, ?)", (stage, stage))
        unit = {"tid": 50 + stage, "cell": [0, 1], "level": 9, "attribs": {"HP": 5.0, "ATK": 0}}
        site.execute("INSERT INTO enemies VALUES (?, ?)", (stage, json.dumps({"units": [unit]})))
        for i, team in enumerate(TEAMS):
            rows = [(7, 1 if (stage + i) % 21 < 5 else 2)] + ([(8, 1)] if i == 0 else [])  # another seed: not read
            for seed, result in rows:
                key = f"{stage}/{i}/{seed}"
                store.execute("INSERT INTO battles VALUES (?, ?, ?, ?, ?, ?, NULL)", (key, seed, team, result, 20 + i, i))
                store.execute("INSERT INTO sightings VALUES (?, ?, 'optimizer', 'team', ?, 2)", (key, f"r{stage}", str(stage)))
    for stage, line in ((stages + 1, 2), (stages + 2, 3)):  # never searched; the second is of a line without searches
        site.execute("INSERT INTO stages VALUES (?, 1, ?, ?)", (stage, line, stage))
        site.execute("INSERT INTO enemies VALUES (?, ?)", (stage, json.dumps({"units": [unit]})))
    site.execute("INSERT INTO heroes VALUES (1, ?)", (json.dumps({"job": 2, "name": "x"}),))
    for db in (store, site):
        db.commit()
        db.close()


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = learn.main([str(a) for a in argv], out=lambda s: out.write(s + "\n"))
    return rc, out.getvalue(), err.getvalue()


class Text(unittest.TestCase):
    def test_the_page_and_the_command_say_how_an_order_file_is_kept_fresh(self):
        for name in ("tools/learn_net.py", "docs/sim/optimizer.md"):
            text = " ".join((paths.REPO_ROOT / name).read_text(encoding="utf-8").split())
            for say in ("tools.learn export --out DATA", "tools.learn_net train DATA --out MODEL",
                        "tools.learn_net order MODEL DATA --out FILE --stages",
                        "A stage won within its budget is not a complete search and adds no history",
                        "after new audits or searches played to the end, about every 10 stages",
                        "about every 20 new stages of a line, when `order` refuses the model, and for a new pool or season",
                        "For another pool than the main one, take `speed`"):
                self.assertIn(say, text, name)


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
        self.assertEqual(sorted(data["stages"], key=int), [str(n) for n in range(1, 10)])
        self.assertEqual(data["stages"]["1"], {"season": 1, "line": 2, "number": 1, "enemies": s["enemies"]})
        self.assertEqual((data["season"], {s["season"] for s in data["searches"]}), (1, {1}))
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

    def test_rank_reads_an_order_file_as_a_search_does(self):
        run_main(*self.export, self.file)
        data = json.loads(self.file.read_text())
        late = [data["searches"][i] for i in split.parts(data["searches"])["late"]["test"]]
        doc = {"pool": data["pool"], "size": 5, "split": split.digest(data["searches"]), "part": "late",
               "scores": {str(s["stage"]): [rank.value(w, t) for w, t in zip(s["win"], s["secs"])] for s in late}}
        path, table = self.dir / "best.json", self.dir / "table.json"
        path.write_text(json.dumps(doc))
        rc, out, err = run_main("rank", self.file, "--search-order", path, "--json", table)
        self.assertEqual((rc, err), (0, ""))
        rows = json.loads(table.read_text())
        self.assertEqual(rows["late"]["all"]["best"]["Q3"][0], rows["late"]["all"]["of"])
        self.assertIn("speed order", rows["late"]["all"])
        self.assertNotIn("best", rows["block"]["all"])  # it is judged on the late test alone
        self.assertEqual(run_main("rank", self.file, "--search-order", path, "--played")[0], 0)
        for change in ({"part": None}, {"split": "x"}, {"pool": [1]}, {"missing": 5}, {"scores": {}}):
            path.write_text(json.dumps(dict(doc, **change)))
            self.assertEqual(run_main("rank", self.file, "--search-order", path)[0], 2, change)

    def test_the_pool_is_that_of_the_newest_season_or_of_the_named_one(self):
        with contextlib.closing(sqlite3.connect(self.dir / "battles.db")) as db, db:  # stages 7 and 8: another pool
            db.execute("UPDATE battles SET team_key = replace(team_key, '1-', '0-') WHERE battle_key LIKE '7/%' OR battle_key LIKE '8/%'")
        with contextlib.closing(sqlite3.connect(self.dir / "site.db")) as db, db:
            db.execute("UPDATE stages SET season = 2, number = number - 6 WHERE stage > 6")
        for argv, season, first, stages in (((), 2, 0, {7, 8}), (("--season", 1), 1, 1, set(range(1, 7)))):
            rc, out, err = run_main(*self.export, self.file, *argv)
            self.assertEqual((rc, err), (0, ""))
            data = json.loads(self.file.read_text())
            self.assertEqual((data["season"], data["pool"][0]), (season, first))
            self.assertEqual({s["stage"] for s in data["searches"]}, stages)
            self.assertIn(f"season {season}", out)
        self.file.unlink()
        self.assertEqual(run_main(*self.export, self.file, "--season", 3)[0], 1)
        self.assertFalse(self.file.exists())

    def test_the_pool_keeps_its_searches_of_other_seasons(self):  # a saved model learned from them
        with contextlib.closing(sqlite3.connect(self.dir / "site.db")) as db, db:
            db.execute("UPDATE stages SET season = 2, number = number - 6 WHERE stage > 6")
        run_main(*self.export, self.file)
        data = json.loads(self.file.read_text())
        self.assertEqual([s["season"] for s in data["searches"]], [1] * 6 + [2] * 2)
        self.assertEqual((data["stages"]["6"]["season"], data["stages"]["9"]["season"]), (1, 2))

    def test_an_export_without_a_season_is_refused(self):
        run_main(*self.export, self.file)
        data = json.loads(self.file.read_text())
        for s in data["searches"]:
            del s["season"]
        self.file.write_text(json.dumps(data))
        rc, _, err = run_main("rank", self.file)
        self.assertEqual(rc, 2)
        self.assertIn("tools.learn export", err)

    def test_two_files_of_one_name_are_refused(self):
        run_main(*self.export, self.file)
        searches = json.loads(self.file.read_text())["searches"]
        for folder in ("a", "b"):
            (self.dir / folder).mkdir()
            (self.dir / folder / "x.json").write_text(json.dumps({"split": split.digest(searches), "scores": {}}))
        rc, _, err = run_main("rank", self.file, "--scores", self.dir / "a/x.json", "--scores", self.dir / "b/x.json")
        self.assertEqual(rc, 2)
        self.assertIn("same name: x", err)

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
