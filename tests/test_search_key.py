"""OPT-65: the search key (gamelab/sim/search_key.py): synthetic cases, then the engine's two battle times."""
import pickle
import random
import unittest

from gamelab.sim import host
from gamelab.sim import search_key as K
from gamelab.sim.search_key import Score


class Order(unittest.TestCase):
    def test_more_wins_beat_any_time_and_damage(self):
        self.assertGreater(Score(2, 180_000, 1), Score(1, 125, 10**15))
        self.assertLess(Score(0, 0, 10**15), Score(1, 90_000, 0))

    def test_equal_wins_less_ms_first(self):
        self.assertGreater(Score(3, 60_000, 1), Score(3, 60_100, 10**15))
        self.assertEqual(sorted([Score(3, 70_000, 5), Score(3, 50_000, 1), Score(3, 60_000, 9)], reverse=True),
                         [Score(3, 50_000, 1), Score(3, 60_000, 9), Score(3, 70_000, 5)])

    def test_equal_wins_and_ms_more_damage_first(self):
        self.assertGreater(Score(3, 60_000, 11), Score(3, 60_000, 10))
        self.assertGreaterEqual(Score(3, 60_000, 10), Score(3, 60_000, 10))
        self.assertLessEqual(Score(3, 60_000, 10), Score(3, 60_000, 10))

    def test_key(self):
        self.assertEqual(Score(3, 60_000, 10).key(), (3, -60_000, 10))
        self.assertEqual(Score(), Score(0, 0, 0))

    def test_max_of_equal_scores_keeps_the_first(self):
        a, b = Score(2, 40_000, 7), Score(2, 40_000, 7)
        self.assertIsNot(a, b)
        self.assertIs(max([a, b]), a)
        self.assertIs(max([b, a]), b)
        teams = [("first", a), ("second", b)]
        self.assertEqual(max(teams, key=lambda t: t[1])[0], "first")
        self.assertEqual([t[0] for t in sorted(teams, key=lambda t: t[1], reverse=True)], ["first", "second"])

    def test_all_ms_zero_orders_by_wins_and_damage(self):
        # the damage mode: every battle is a result 1 with ms 0
        rnd = random.Random(65)
        lists = [[(1, rnd.randrange(10**9), 0) for _ in range(rnd.randrange(1, 6))] for _ in range(20)]
        lists[7] = list(lists[3])  # a tie: both orders must keep it in input order
        by_score = sorted(range(20), key=lambda i: K.total(lists[i]), reverse=True)
        by_pair = sorted(range(20), key=lambda i: (len(lists[i]), sum(d for _, d, _ in lists[i])), reverse=True)
        self.assertEqual(by_score, by_pair)
        self.assertEqual({K.total(x).ms for x in lists}, {0})


class Add(unittest.TestCase):
    def test_a_win_adds_all_three(self):
        self.assertEqual(Score().add(1, 500, 42_100), Score(1, 42_100, 500))
        self.assertEqual(Score(1, 42_100, 500).add(1, 100, 30_000), Score(2, 72_100, 600))

    def test_a_loss_adds_damage_and_no_ms(self):
        self.assertEqual(Score(1, 42_100, 500).add(2, 300, 90_000), Score(1, 42_100, 800))
        self.assertEqual(Score().add(0, 300, 12_000), Score(0, 0, 300))

    def test_a_host_error_is_a_loss(self):
        self.assertEqual(Score(1, 42_100, 500).add(None, 0, 0), Score(1, 42_100, 500))
        self.assertEqual(Score().add(None, None, 77), Score(0, 0, 0))

    def test_add_returns_a_new_score(self):
        a = Score(1, 10, 5)
        b = a.add(1, 5, 10)
        self.assertEqual((a, b), (Score(1, 10, 5), Score(2, 20, 10)))
        with self.assertRaises(AttributeError):  # frozen (dataclasses.FrozenInstanceError)
            a.wins = 9

    def test_total(self):
        self.assertEqual(K.total([]), Score())
        self.assertEqual(K.total(iter([(1, 10, 1000), (2, 7, 90_000), (None, 0, 0), (1, None, 250)])),
                         Score(2, 1250, 17))


class NotATuple(unittest.TestCase):
    def test_comparing_with_a_tuple(self):
        with self.assertRaises(TypeError):
            Score() < (1, 1)
        with self.assertRaises(TypeError):
            (1, 1) < Score()
        with self.assertRaises(TypeError):
            Score() >= (0, 0)
        with self.assertRaises(TypeError):
            sorted([Score(), (0, 0)])
        self.assertFalse(Score() == (0, 0))
        self.assertFalse(Score() == (0, 0, 0))
        self.assertTrue(Score() != (0, 0))

    def test_unpacking_raises(self):
        with self.assertRaises(TypeError):
            a, b = Score()

    def test_indexing_raises(self):
        with self.assertRaises(TypeError):
            Score()[0]

    def test_hashable_and_a_dict_key(self):
        best = {Score(1, 500, 3): "a"}
        self.assertEqual(best[Score(1, 500, 3)], "a")
        self.assertEqual(hash(Score(1, 500, 3)), hash(Score(1, 500, 3)))
        self.assertEqual(len({Score(1, 500, 3), Score(1, 500, 3), Score(1, 500, 4)}), 2)

    def test_pickles(self):
        a = Score(3, 181_000, 10**13)
        b = pickle.loads(pickle.dumps(a))
        self.assertEqual(a, b)
        self.assertIsNot(a, b)
        self.assertFalse(a < b or b < a)
        self.assertEqual(hash(a), hash(b))


class Rows(unittest.TestCase):
    def test_row_timed(self):
        self.assertEqual(K.row(Score(2, 81_200, 900), 3, timed=True),
                         {"wins": 2, "seeds": 3, "damage": 900, "ms": 81_200})

    def test_row_untimed_has_no_ms(self):
        r = K.row(Score(2, 0, 900), 3, timed=False)
        self.assertEqual(r, {"wins": 2, "seeds": 3, "damage": 900})
        self.assertNotIn("ms", r)

    def test_row_key_without_ms(self):
        self.assertEqual(K.row_key({"wins": 2, "seeds": 3, "damage": 900}), (2, False, 0, 900))

    def test_row_key_with_ms(self):
        self.assertEqual(K.row_key({"wins": 2, "seeds": 3, "damage": 900, "ms": 81_200}), (2, False, -81_200, 900))
        fast, slow = K.row(Score(3, 60_000, 1), 3, True), K.row(Score(3, 90_000, 9), 3, True)
        self.assertGreater(K.row_key(fast), K.row_key(slow))
        self.assertEqual(K.row_key(fast), (3, False, -60_000, 1))  # as `Score.key`

    def test_secs(self):
        self.assertEqual(K.secs({"wins": 2, "seeds": 3, "damage": 900, "ms": 81_200}), 40.6)
        self.assertIsNone(K.secs({"wins": 0, "seeds": 3, "damage": 900, "ms": 0}))
        self.assertIsNone(K.secs({"wins": 2, "seeds": 3, "damage": 900}))

    def test_key_name(self):
        self.assertEqual(K.KEY_TIME, "time")


class AgainstTheEngine(unittest.TestCase):
    def test_battle_ms_is_the_battle_time(self):
        """The key's time is the summed `rounds[].battleMs`: above 0 and within a second of `battleSecs`."""
        if not host.available():
            self.skipTest("needs WORK/igame from tools.decode_pkg")
        from gamelab.sim.rng import battle_seeds
        lua = host.new_runtime()
        host.load(lua)
        heroes = [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)]
        pairs = []
        for seed in battle_seeds(3):
            out = host.run(lua, host.stage(lua, 102105, heroes, seed=seed))
            pairs.append((sum(r["battleMs"] for r in out["rounds"]) / 1000, out["battleSecs"]))
        agree = [p for p in pairs if p[0] > 0 and abs(p[0] - p[1]) < 1]
        self.assertEqual((len(agree), len(pairs)), (3, 3), pairs)


if __name__ == "__main__":
    unittest.main()
