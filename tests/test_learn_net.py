"""Tests of tools.learn_net on made-up searches. They need numpy with lightgbm and torch, which the project does not
install: run them with the work folder's environment, `WORK/learn/net-env/bin/python -m unittest tests.test_learn_net`."""
import itertools
import os
import random
import unittest

import pytest

os.environ["CUDA_VISIBLE_DEVICES"] = ""  # the code must repeat itself; whether a graphics card does is another question

np = pytest.importorskip("numpy")
pytest.importorskip("lightgbm")
pytest.importorskip("torch")

from gamelab.learn import split  # noqa: E402
from tools import learn_net as L  # noqa: E402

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
            searches.append({"stage": 1000 * line + n, "run": f"r{line}-{n}", "line": line, "number": n, "state": "x",
                             "win": win, "secs": secs, "damage": [rng.randrange(1000) for _ in TEAMS],
                             "enemies": [{"tid": foe, "cell": [0, 1], "level": 3, "stats": {"HP": 5.0 + n}},
                                         {"tid": 40, "cell": [1, 1], "level": 3, "stats": {"HP": 2.0}}]})
    return {"pool": POOL, "k": 5, "heroes": {"1": {"job": 2}}, "searches": searches}  # most heroes have no attributes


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


if __name__ == "__main__":
    unittest.main()
