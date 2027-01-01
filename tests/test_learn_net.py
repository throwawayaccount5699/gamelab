"""Tests of tools.learn_net on made-up searches. They need numpy, most also lightgbm or torch, which the project does not
install: run them with the work folder's environment, `WORK/learn/net-env/bin/python -m unittest tests.test_learn_net`.
What a model may read of other searches is tested without them, in tests/test_learn_rank.py."""
import contextlib
import copy
import importlib.util
import io
import itertools
import json
import os
import random
import tempfile
import unittest
from pathlib import Path

import pytest

os.environ["CUDA_VISIBLE_DEVICES"] = ""  # the code must repeat itself; whether a graphics card does is another question

np = pytest.importorskip("numpy")

from gamelab import paths  # noqa: E402
from gamelab.learn import budget, split  # noqa: E402
from tools import learn_net as L  # noqa: E402

needs = lambda *names: unittest.skipUnless(all(map(importlib.util.find_spec, names)), f"needs {', '.join(names)}")
POOL = list(range(1, 9))
TEAMS = list(itertools.combinations(POOL, 5))


def raw(stages=60, lines=(2, 9)):
    """Made-up searches: hero 1 wins against odd enemies, hero 2 against even ones; more of the pool is faster."""
    rng = random.Random(5)
    searches = []
    for line in lines:
        for n in range(1, stages + 1):
            foe = rng.randrange(20, 30)
            key = 1 if foe % 2 else 2
            win = [int(key in t) for t in TEAMS]
            secs = [60 - sum(t) + rng.randrange(3) for t in TEAMS]
            searches.append({"stage": 1000 * line + n, "run": f"r{line}-{n}", "season": 1, "line": line, "number": n, "state": "x",
                             "win": win, "secs": secs, "damage": [rng.randrange(1000) for _ in TEAMS],
                             "enemies": [{"tid": foe, "cell": [0, 1], "level": 3, "stats": {"HP": 5.0 + n}},
                                         {"tid": 40, "cell": [1, 1], "level": 3, "stats": {"HP": 2.0}}]})
    return {"pool": POOL, "k": 5, "heroes": {"1": {"job": 2}}, "searches": searches,  # most heroes have no attributes
            "stages": {str(s["stage"]): {k: s[k] for k in ("season", "line", "number", "enemies")} for s in searches}}


class Weights(unittest.TestCase):
    def setUp(self):
        self.d = L.Data(raw())
        self.parts = split.parts(self.d.searches)

    def test_past_is_only_earlier_stages_of_the_line(self):
        for name, w in L.past_weights(self.d).items():
            i, j = np.nonzero(w)
            self.assertGreater(len(i), 0, name)
            self.assertTrue((self.d.line[i] == self.d.line[j]).all(), name)
            self.assertTrue((self.d.number[j] < self.d.number[i]).all(), name)

    def test_known_is_only_training_searches_and_none_next_door(self):
        for part, p in self.parts.items():
            for name, w in L.known_weights(self.d, p["train"]).items():
                i, j = np.nonzero(w)
                self.assertLessEqual(set(j), set(p["train"]), (part, name))
                near = (self.d.line[i] == self.d.line[j]) & (abs(self.d.number[i] - self.d.number[j]) <= L.NEAR_BLOCK)
                self.assertFalse(near.any(), (part, name))

    def test_features_of_a_test_search_do_not_hold_its_own_result(self):
        p = self.parts["block1"]
        i = p["test"][10]
        before, names = L.features(self.d, p["train"], "B")
        for a in (self.d.win, self.d.secs, self.d.share, self.d.value, self.d.speed, self.d.grade):
            a[i] = 0
        after, _ = L.features(self.d, p["train"], "B")
        self.assertTrue(np.array_equal(before[i], after[i]))
        self.assertEqual(before.shape[-1], len(names))

    def test_inner_split_stays_in_training_and_keeps_the_margin(self):
        train = self.parts["block0"]["train"]
        fit, check = L.inner(self.d, np.array(train))
        self.assertLessEqual(set(fit) | set(check), set(train))
        for i in check:
            for j in fit:
                if self.d.line[i] == self.d.line[j]:
                    self.assertGreater(abs(self.d.number[i] - self.d.number[j]), split.MARGIN)


@needs("lightgbm", "torch")
class Fit(unittest.TestCase):
    def setUp(self):
        self.d = L.Data(raw())
        self.p = split.parts(self.d.searches)["block0"]
        self.test = [i for i in self.p["test"] if i in set(self.d.targets)]

    def scores(self, model, variant="B"):
        return L.fit(self.d, self.p["train"], self.test, model, variant, 3, lambda t: None)

    def test_every_model_orders_better_than_chance_and_the_same_seed_gives_the_same_order(self):
        for model in ("speed", "regression", "lambdarank", "net", "live"):
            a, b = self.scores(model), self.scores(model)
            self.assertEqual(a.shape, (len(self.test), len(TEAMS)))
            self.assertTrue(np.array_equal(a.argsort(1), b.argsort(1)), model)
            chance = np.zeros_like(a)
            self.assertLess(L.quality(self.d, a, self.test), L.quality(self.d, chance, self.test), model)

    def test_live_reads_a_result_only_after_playing_the_team(self):
        i, d = self.test[-1], self.d
        weights, score = np.ones(len(d.searches), np.float32), d.value[self.p["train"]].mean(0)
        weights[i] = 0
        played = np.argsort(-score, kind="stable")[:L.LOOKS[0]]
        x = L.seen_features(d, i, weights, score, played)
        booster = L.train_trees(np.tile(x, (20, 1)), np.tile(d.grade[i], 20), [len(TEAMS)] * 20, "lambdarank", 1, 7, 0, 20)
        first = L.LOOKS[0]
        before = L.live_order(d, i, weights, score, booster)
        self.assertEqual(sorted(before), list(range(len(TEAMS))))
        for a in (d.win, d.secs, d.share, d.value, d.speed, d.grade):
            a[i][before[first:]] = a[i][before[first:]][::-1]  # results that the first battles did not show
        self.assertEqual(L.live_order(d, i, weights, score, booster)[:40].tolist(), before[:40].tolist())

    def test_a_hero_never_seen_gives_an_order(self):
        for i in self.test:
            self.d.enemy[i, 0] = 99999
        for model in ("lambdarank", "net"):
            self.assertTrue(np.isfinite(self.scores(model, "A")).all(), model)

    def test_mean_of_files_keeps_the_common_parts_and_refuses_another_split(self):
        a = {"split": "s", "name": "a", "scores": {"block": {"x": [1, 2, 3]}, "late": {"x": [1, 2, 3]}}}
        b = {"split": "s", "name": "b", "scores": {"block": {"x": [900, 100, 500]}}}
        got = L.mean_of([a, b], "s")["scores"]
        self.assertEqual(list(got), ["block"])
        self.assertEqual(np.sign(np.round(got["block"]["x"], 3)).tolist(), [0, -1, 1])
        with self.assertRaises(ValueError):
            L.mean_of([a, b], "t")


@needs("lightgbm")
class Order(unittest.TestCase):
    """`train` and `order`: a model of the late part, read as a search reads it."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir, cls.raw = Path(tmp.name), raw()
        cls.data, cls.model = cls.dir / "data.json", cls.dir / "model.json"
        cls.data.write_text(json.dumps(cls.raw))
        assert cls.run_main("train", cls.data, "--part", "late", "--out", cls.model)[0] == 0
        cls.test = [cls.raw["searches"][i] for i in split.parts(cls.raw["searches"])["late"]["test"]]

    @staticmethod
    def run_main(*argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = L.main([str(a) for a in argv])
        return rc, out.getvalue() + err.getvalue()

    def order(self, data, *argv):
        path, file = self.dir / "changed.json", self.dir / "order.json"
        path.write_text(json.dumps(data))
        rc, said = self.run_main("order", self.model, path, "--out", file, *argv)
        self.assertEqual(rc, 0, said)
        return json.loads(file.read_text())

    def test_the_model_learned_from_earlier_stages_of_every_line_only(self):
        model = json.loads(self.model.read_text())
        by = {split.name(s): s for s in self.raw["searches"]}
        for line in (2, 9):
            newest = max(by[n]["number"] for n in model["searches"] if by[n]["line"] == line)
            self.assertLess(newest + split.MARGIN, min(s["number"] for s in self.test if s["line"] == line))

    def test_a_search_reads_the_file_and_it_orders_well(self):
        doc = self.order(self.raw)
        self.assertEqual(set(doc["scores"]), {str(s["stage"]) for s in self.test})
        got = budget.read_scores(self.dir / "order.json", POOL, 5)
        first = [next(n for n, t in enumerate(got[s["stage"]], 1) if s["win"][t]) for s in self.test]
        self.assertLess(sum(first) / len(first), 1.5)

    def test_neither_its_own_result_nor_a_later_one_is_read_but_an_earlier_one_is(self):
        stage = self.test[5]["stage"]
        before = self.order(self.raw, "--stages", stage)["scores"]
        for which, same in ((lambda n: n >= stage, True), (lambda n: n == stage - 1, False)):
            data = copy.deepcopy(self.raw)
            for s in data["searches"]:
                if s["line"] == 2 and which(s["stage"]):
                    s.update(win=s["win"][::-1], secs=s["secs"][::-1], damage=s["damage"][::-1])
            self.assertEqual(self.order(data, "--stages", stage)["scores"] == before, same)

    def test_a_stage_never_searched_has_the_same_order_whatever_else_is_asked(self):
        data = copy.deepcopy(self.raw)
        stage = self.test[5]["stage"]
        data["searches"] = [s for s in data["searches"] if s["line"] != 2 or s["stage"] < stage]
        alone = self.order(data, "--stages", stage)["scores"][str(stage)]
        self.assertEqual(self.order(data, "--stages", f"{stage - 3}-{stage + 3}")["scores"][str(stage)], alone)
        self.assertEqual(self.order(self.raw)["scores"][str(stage)], alone)

    def test_missing_is_the_file_written_earlier(self):
        stage = self.test[5]["stage"]
        data = copy.deepcopy(self.raw)
        data["searches"] = [s for s in data["searches"] if s["line"] != 2 or s["stage"] < stage - 4]
        self.assertEqual(self.order(self.raw, "--stages", stage, "--missing", 4)["scores"],
                         self.order(data, "--stages", stage)["scores"])

    def with_new_season(self):
        """The searches, and the stages of line 2 again as a new season, none of them searched."""
        data = copy.deepcopy(self.raw)
        data["stages"].update({str(int(k) + 90000): dict(v, season=2) for k, v in self.raw["stages"].items() if v["line"] == 2})
        return data

    def test_the_first_stages_of_a_new_season_have_an_order(self):
        data = self.with_new_season()
        doc = self.order(data, "--stages", "92001-92003")
        self.assertTrue(np.isfinite(list(doc["scores"].values())).all())
        d = L.Data(data, [92001])
        self.assertEqual([float(w[-1].sum()) for w in L.past_weights(d).values()], [0] * 6)

    def test_the_file_says_what_it_was_made_for(self):
        doc = self.order(self.raw, "--missing", 2)
        self.assertEqual((doc["part"], doc["seasons"], doc["missing"]), ("late", [1], 2))
        doc = self.order(self.with_new_season(), "--stages", "2050,92001")
        self.assertEqual((doc["seasons"], doc["missing"]), ([1, 2], 0))

    def test_history_of_another_account_state_than_the_models_is_said(self):
        stage, path, out = self.test[5]["stage"], self.dir / "state.json", self.dir / "state-order.json"
        data = copy.deepcopy(self.raw)
        for state, says in (("x", False), ("y", True)):
            next(s for s in data["searches"] if s["stage"] == stage - 1)["state"] = state
            path.write_text(json.dumps(data))
            rc, said = self.run_main("order", self.model, path, "--stages", stage, "--out", out)
            self.assertEqual((rc, "warning" in said and "account state" in said), (0, says), said)

    def test_features_that_are_no_number_write_no_file(self):
        data = copy.deepcopy(self.raw)
        stage = self.test[5]["stage"]
        data["stages"][str(stage)]["enemies"][0]["stats"]["HP"] = float("nan")
        path, out = self.dir / "nan.json", self.dir / "nan-order.json"
        path.write_text(json.dumps(data))
        rc, said = self.run_main("order", self.model, path, "--stages", stage, "--out", out)
        self.assertEqual((rc, out.exists()), (2, False))
        self.assertIn("enemy HP", said)

    def test_data_without_a_season_is_refused_with_the_command(self):
        data = copy.deepcopy(self.raw)
        del data["searches"][0]["season"]
        path, out = self.dir / "old.json", self.dir / "old-order.json"
        path.write_text(json.dumps(data))
        for argv in (("train", path), ("order", self.model, path), ("scores", path, "--model", "speed")):
            rc, said = self.run_main(*argv, "--out", out)
            self.assertEqual((rc, out.exists()), (2, False), argv)
            self.assertIn("tools.learn export", said)

    def test_refusals(self):
        other = dict(self.raw, pool=[*POOL[:-1], 99])
        changed = copy.deepcopy(self.raw)
        changed["searches"][0]["win"][0] ^= 1
        path, out = self.dir / "bad.json", self.dir / "none.json"
        for data, stages, why in ((other, "2050", "another pool"), (changed, "2050", "train it again"),
                                  (self.raw, "7777", "without enemy units")):
            path.write_text(json.dumps(data))
            rc, said = self.run_main("order", self.model, path, "--stages", stages, "--out", out)
            self.assertEqual(rc, 2)
            self.assertIn(why, said)
        everything = self.dir / "all.json"
        everything.write_text(json.dumps(dict(json.loads(self.model.read_text()), part=None)))
        rc, said = self.run_main("order", everything, self.data, "--out", out)
        self.assertEqual((rc, "say which stages" in said), (2, True))
        self.assertEqual(self.run_main("train", self.data, "--out", paths.REPO_ROOT / "model.json")[0], 2)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
