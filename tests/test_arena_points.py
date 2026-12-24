"""OPT-48: the arena score step and the choice, on invented scores."""
import unittest

from gamelab import arena_points as ap


class ScoreRuleTest(unittest.TestCase):
    def test_equal_scores(self):
        self.assertEqual(ap.points(1500, 1500), (10, -10))

    def test_distance_moves_the_points(self):
        for own, other, want in ((1200, 1600, (18, -2)), (1200, 2000, (20, 0)),
                                 (1600, 1200, (2, -18)), (2000, 1200, (0, -20))):
            with self.subTest(own=own, other=other):
                self.assertEqual(ap.points(own, other), want)

    def test_zero_sum(self):
        for a, b in ((1000, 1000), (1200, 1600), (2000, 1200), (1234, 1567)):
            with self.subTest(a=a, b=b):
                self.assertEqual(ap.score_delta(a, b, True), -ap.score_delta(b, a, False))

    def test_round_half_up(self):
        for x, want in ((0.5, 1), (1.5, 2), (2.5, 3), (-0.5, 0), (-1.5, -1), (2.4, 2)):
            with self.subTest(x=x):
                self.assertEqual(ap.round_half_up(x), want)

    def test_expected_far_apart_does_not_raise(self):
        self.assertEqual(ap.expected(0, 10 ** 7), 0.0)
        self.assertEqual(ap.expected(10 ** 7, 0), 1.0)

    def test_score_delta_rejects(self):
        for bad in ((1.5, 1, True), (True, 1, True), (-1, 1, True), (1, 1, 1),
                    (1, 1.5, True), (1, True, True), (1, -1, True)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ap.score_delta(*bad)


class WorthTest(unittest.TestCase):
    def test_worth(self):
        self.assertEqual(ap.worth(0.25, 20, 0), 5.0)
        self.assertEqual(ap.worth(1, 1, -19), 1)
        self.assertEqual(ap.worth(0, 1, -19), -19)

    def test_worth_rejects(self):
        for p in (1.2, -0.1, float("nan"), True, "1", None):
            with self.subTest(p=p), self.assertRaises(ValueError):
                ap.worth(p, 1, 0)

    def test_needed_chance(self):
        self.assertEqual(ap.needed_chance(20, 0, 10), 0.5)
        self.assertIsNone(ap.needed_chance(10, -10, 12))
        self.assertEqual(ap.needed_chance(10, -10, -15), 0.0)
        self.assertIsNone(ap.needed_chance(3, 3, 1))


class ChooseTest(unittest.TestCase):
    ROWS = [(2.0, 0.0, 2.8, 0.1), (7.0, 3.0, 8.6, 0.9), (0.0, -4.0, 2.0, 0.5)]

    def test_clear(self):
        self.assertEqual(ap.choose(self.ROWS), (1, True))

    def test_not_clear(self):
        self.assertEqual(ap.choose([(0.0, 0.0, 9.0, 0.0), *self.ROWS[1:]]), (1, False))

    def test_tie_goes_to_the_higher_chance(self):
        self.assertEqual(ap.choose([(5.0, 1.0, 6.0, 0.5), (5.0, 1.0, 6.0, 0.9)])[0], 1)

    def test_full_tie_goes_to_the_lower_index(self):
        self.assertEqual(ap.choose([(5.0, 1.0, 6.0, 0.5)] * 3)[0], 0)

    def test_only_one_simulated(self):
        self.assertEqual(ap.choose([None, (1.0, 0.5, 1.0, 1.0), None]), (1, True))

    def test_none_simulated(self):
        self.assertEqual(ap.choose([None, None]), (None, False))
        self.assertEqual(ap.choose([]), (None, False))


if __name__ == "__main__":
    unittest.main()
