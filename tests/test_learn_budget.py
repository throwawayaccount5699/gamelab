"""Tests of gamelab.learn.budget, `rank.stage_order` and `tools.learn audit` on made-up searches (no engine, no game data)."""
import itertools
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamelab.learn import budget, rank
from tests.test_learn_rank import search, stores
from tools import learn

TEAMS = [tuple(t) for t in itertools.combinations(range(1, 9), 5)]  # 56


class Sequence(unittest.TestCase):
    def test_it_holds_every_team_once_and_a_budget_is_its_beginning(self):
        got = budget.sequence(TEAMS, 7)
        self.assertEqual(sorted(got), TEAMS)
        self.assertEqual(got, budget.sequence(TEAMS, 7))

    def test_each_round_is_the_order_and_then_the_drawn_share(self):
        got = budget.sequence(TEAMS, 7)
        led = budget.ROUND - budget.DRAWN
        self.assertEqual(got[:led], TEAMS[:led])
        self.assertNotEqual(got[led:budget.ROUND], TEAMS[led:budget.ROUND])
        rest = [t for t in TEAMS if t not in got[:budget.ROUND]]
        self.assertEqual(got[budget.ROUND:budget.ROUND + led], rest[:led])

    def test_the_draw_depends_on_the_stage_and_not_on_the_order(self):
        def drawn(teams, stage):
            return budget.sequence(teams, stage)[budget.ROUND - budget.DRAWN:budget.ROUND]
        many = [tuple(t) for t in itertools.combinations(range(1, 13), 5)]
        self.assertNotEqual(drawn(many, 7), drawn(many, 8))
        top = budget.ROUND
        same = many[:top][::-1] + many[top:]
        self.assertEqual(drawn(many, 7), drawn(same, 7))


class Audit(unittest.TestCase):
    def test_about_one_stage_in_ten_and_always_the_same(self):
        got = [s for s in range(5000) if budget.audited(s)]
        self.assertTrue(400 < len(got) < 600, len(got))
        self.assertEqual(got[:3], [s for s in range(100) if budget.audited(str(s))][:3])


class AuditReport(unittest.TestCase):
    def test_files_of_one_model_are_judged_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            stores(Path(tmp))
            db = sqlite3.connect(Path(tmp) / "battles.db")
            self.addCleanup(db.close)
            for stage, order in ((1, "file aa model m1"), (2, "file bb model m1"), (3, "file cc model m2"), (4, "file dd"), (5, "speed ee")):
                db.execute("UPDATE runs SET options = ? WHERE run_id = ?", (json.dumps(
                    {"search_order": order, "search_budget": 9, "top": 20, "audit": {str(stage): list(range(9))}}), f"r{stage}"))
            got = learn.audit(db, lambda text: None)
            self.assertEqual({k: c["audits"] for k, c in got.items()},
                             {("model m1", 9): 2, ("model m2", 9): 1, ("file dd", 9): 1, ("speed ee", 9): 1})


class StageOrder(unittest.TestCase):
    PAST = [search(1, [1, 0, 1, 0], [30, 9, 40, 9]), search(2, [0, 0, 1, 0]), search(3, [0, 0, 1, 1], [9, 9, 50, 20])]

    def test_speed_is_the_mean_speed_against_the_fastest_winner(self):
        # team 0: 1 on one stage of three; team 2: exp(-10/8), 1, exp(-30/8); team 3: 1 once
        self.assertEqual(rank.stage_order("speed", self.PAST, 9), [2, 0, 3, 1])

    def test_simple_is_the_simple_order(self):
        self.assertEqual(rank.stage_order("simple", self.PAST, 9), [2, 3, 0, 1])

    def test_only_earlier_stages_count(self):
        late = [search(9, [0, 1, 0, 0]), search(10, [0, 1, 0, 0])]
        for name in rank.ORDERS:
            self.assertEqual(rank.stage_order(name, self.PAST + late, 9), rank.stage_order(name, self.PAST, 9))
            self.assertIsNone(rank.stage_order(name, self.PAST + late, 3))  # two earlier searches are no history


class Scores(unittest.TestCase):
    def read(self, doc, pool=range(1, 7), size=5):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.json"
            path.write_text(json.dumps(doc))
            return budget.read_scores(path, pool, size), budget.label(str(path))

    def test_scores_give_the_order_of_a_stage(self):
        got, label = self.read({"pool": [1, 2, 3, 4, 5, 6], "size": 5, "scores": {"7": [0, 1, 5, 2, 2, 2]}})
        self.assertEqual(got, {7: [2, 3, 4, 5, 1, 0]})
        self.assertRegex(label, "^file [0-9a-f]{16}$")  # no path: it may be private

    def test_the_label_of_a_file_names_its_model(self):
        doc = {"pool": [1, 2, 3, 4, 5, 6], "size": 5, "scores": {"7": [0, 1, 5, 2, 2, 2]}}
        self.assertRegex(self.read({**doc, "model": "0123456789abcdef"})[1], "^file [0-9a-f]{16} model 0123456789abcdef$")

    def test_the_label_of_a_built_in_order_names_its_code(self):
        self.assertRegex(budget.label("speed"), "^speed [0-9a-f]{16}$")

    def test_a_file_that_does_not_fit_is_refused(self):
        good = {"pool": [1, 2, 3, 4, 5, 6], "size": 5, "scores": {"7": [0, 1, 5, 2, 2, 2]}}
        for bad in ({**good, "pool": [1, 2, 3, 4, 5, 7]}, {**good, "size": 4}, {**good, "scores": {"7": [1, 2]}},
                    {**good, "scores": {"7": [0, 1, 5, 2, 2, "x"]}}, {**good, "scores": {"7": [0, 1, 5, 2, 2, float("nan")]}},
                    {**good, "scores": {"x": [0] * 6}}, {**good, "scores": []}, [], {}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.read(bad)


if __name__ == "__main__":
    unittest.main()
