"""Tests of gamelab.learn.ridge with made-up keys (no engine, no game data)."""

import math
import time
import unittest

from gamelab.learn import ridge


class FitTests(unittest.TestCase):
    def test_empty_rows(self):
        with self.assertRaises(ValueError):
            ridge.fit([])

    def test_bad_lam(self):
        for lam in (0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError, msg=repr(lam)):
                ridge.fit([(["a"], 1.0)], lam)

    def test_non_finite_y(self):
        for y in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                ridge.fit([(["a"], y)])

    def test_repeated_key(self):
        with self.assertRaises(ValueError):
            ridge.fit([(["a", "a"], 1.0)])

    def test_one_row(self):
        m = ridge.fit([(["a", "b"], 3.5)])
        self.assertAlmostEqual(m["intercept"], 3.5, places=9)
        for w in m["weights"].values():
            self.assertAlmostEqual(w, 0.0, places=9)
        self.assertEqual(list(m["weights"]), ["a", "b"])

    def test_recovers_additive_data(self):
        true = {"a": 2.0, "b": -1.0, "c": 0.5, "d": 3.0}
        names = list(true)
        rows = []
        for mask in range(1, 16):
            keys = [k for i, k in enumerate(names) if mask >> i & 1]
            rows.append((keys, 10.0 + sum(true[k] for k in keys)))
        m = ridge.fit(rows, lam=1e-9)
        self.assertAlmostEqual(m["intercept"], 10.0, delta=1e-6)
        for k, v in true.items():
            self.assertAlmostEqual(m["weights"][k], v, delta=1e-6)
        self.assertAlmostEqual(ridge.predict(m, ["a", "c"]), 12.5, delta=1e-6)

    def test_keys_always_together(self):
        m = ridge.fit([(["a", "b"], 4.0), (["a", "b", "c"], 6.0), (["c"], 2.0)])
        self.assertTrue(all(math.isfinite(w) for w in m["weights"].values()))
        self.assertAlmostEqual(m["weights"]["a"], m["weights"]["b"], places=9)

    def test_same_rows_same_bytes(self):
        rows = [(["a", "b"], 1.0), (["b", "c"], 2.0), (["a", "c"], 4.0)]
        self.assertEqual(repr(ridge.fit(rows)), repr(ridge.fit(list(rows))))

    def test_size_is_fast(self):
        rows = []
        for i in range(600):
            keys = [f"k{(i * 7 + j * 31) % 150}" for j in range(5)]
            rows.append((list(dict.fromkeys(keys)), float(i % 13)))
        t = time.monotonic()
        m = ridge.fit(rows)
        self.assertLess(time.monotonic() - t, 5.0)
        self.assertEqual(len(m["weights"]), 150)


class PredictTests(unittest.TestCase):
    def test_unseen_key_is_zero(self):
        m = ridge.fit([(["a"], 1.0), (["b"], 3.0)])
        self.assertEqual(ridge.predict(m, ["zz"]), m["intercept"])


if __name__ == "__main__":
    unittest.main()
