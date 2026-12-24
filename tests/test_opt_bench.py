"""tools.opt_bench's scoring, spread, ranks, lineup emulation and cache on hand-made battles (no game data)."""
import tempfile
import unittest

from gamelab.sim import host, optimize
from tools import opt_bench


class Scoring(unittest.TestCase):
    def test_score_sums_seeds_like_the_engine_evaluator(self):
        self.assertEqual(opt_bench.score([(1, 10, 500), (0, 4, 700)]), (1, 14, -1200))
        self.assertEqual(opt_bench.score(None), optimize.FAILED)

    def test_spread_counts_levels_and_ties(self):
        scores = {(1,): (2, 50, -9), (2,): (2, 50, -8), (3,): (2, 40, -1), (4,): (0, 9, -1)}
        sp = opt_bench.spread(scores)
        self.assertEqual(sp["wins"], {2: 3, 0: 1})
        self.assertEqual((sp["win_levels"], sp["top_wins"], sp["tie_top_wins"]), (2, 2, 3))
        self.assertEqual((sp["tie_top_wins_damage"], sp["tie_top_score"], sp["distinct_scores"]), (2, 1, 4))

    def test_rank_counts_strictly_better_teams(self):
        scores = {(1,): (2, 50, -9), (2,): (2, 50, -8), (3,): (1, 99, 0)}
        self.assertEqual(opt_bench.rank(scores, (1,)), 2)
        self.assertEqual(opt_bench.rank(scores, (1,), key=lambda s: s[0]), 1)
        self.assertEqual(opt_bench.rank(scores, (3,)), 3)


class LineupPick(unittest.TestCase):
    def test_first_seed_screens_then_all_seeds_rank(self):
        battles = {
            (1, 2): [(1, 90, 0), (0, 10, 0), (0, 10, 0)],  # best first seed, 1 win in all
            (1, 3): [(1, 80, 0), (1, 80, 0), (1, 80, 0)],  # 3 wins: best over all seeds
            (2, 3): [(0, 5, 0), (1, 99, 0), (1, 99, 0)],   # 2 wins, screened out on the first seed with top=2
            (2, 4): None,                                  # host error: never picked
        }
        teams = [(1, 2), (1, 3), (2, 3), (2, 4)]
        self.assertEqual(opt_bench.lineup_pick(battles, teams, top=2), (1, 3))
        rest = [t for t in teams if t != (1, 3)]
        self.assertEqual(opt_bench.lineup_pick(battles, rest, top=1), (1, 2))
        self.assertEqual(opt_bench.lineup_pick(battles, rest, top=3), (2, 3))

    def test_first_seed_ties_keep_pool_order(self):
        same = [(1, 50, 0), (0, 0, 0)]
        battles = {(3, 4): list(same), (1, 2): list(same), (1, 3): list(same)}  # cache order is not pool order
        teams = [(1, 2), (1, 3), (3, 4)]
        self.assertEqual(opt_bench.lineup_pick(battles, teams, top=1), (1, 2))
        self.assertEqual(opt_bench.lineup_pick(battles, teams, top=3), (1, 2))

    def test_phase_2_ties_keep_first_seed_order(self):
        battles = {(1, 2): [(0, 10, 0), (1, 90, 0)],   # weaker first seed, same total
                   (1, 3): [(1, 90, 0), (0, 10, 0)]}   # stronger first seed
        self.assertEqual(opt_bench.lineup_pick(battles, [(1, 2), (1, 3)], top=2), (1, 3))


class Cache(unittest.TestCase):
    def test_key_follows_parameters_and_pack(self):
        c = dict(group=1, pool="1-3", level=1, seeds=2, size=2, quality=4, ults="auto")
        k = opt_bench.case_key(c, "p")
        self.assertEqual(k, opt_bench.case_key(dict(c), "p"))
        self.assertNotEqual(k, opt_bench.case_key({**c, "seeds": 3}, "p"))
        self.assertNotEqual(k, opt_bench.case_key(c, "q"))

    def test_round_trip_and_search_reads_the_cache(self):
        c = dict(group=1, pool="1-4", level=1, seeds=2, size=2, quality=4, ults="auto")
        value = {1: 1, 2: 4, 3: 2, 4: 3}
        with tempfile.TemporaryDirectory() as d:
            b = opt_bench.Bench("t", c, d)
            for team in [(1,), (2,), (3,), (4,), (1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)]:
                b.battles[team] = [(0, sum(value[h] for h in team), 1)] * 2
            b.save()
            again = opt_bench.Bench("t", c, d)
            self.assertEqual(again.battles, b.battles)
            best, scores = optimize.search(again.pool, again.evaluate, 2)
            self.assertEqual(best, (2, 4))
            sp, rows = opt_bench.run_case(again, [0], out=lambda *_: None)
            self.assertEqual(sp["teams"], 6)
            self.assertEqual([(r["method"], r["rank"], r["rank_full"]) for r in rows],
                             [("search r0", 1, 1), ("lineup ranking, emulated", 1, 1)])
            self.assertEqual(rows[1]["battles"], 6 + 6 * 2)  # every team once, then the top (all 6) on both seeds

    def test_cache_with_other_seeds_is_ignored(self):
        c = dict(group=1, pool="1-2", level=1, seeds=1, size=1, quality=4, ults="auto")
        with tempfile.TemporaryDirectory() as d:
            b = opt_bench.Bench("t", c, d)
            b.battles[(1,)] = [(1, 1, 1)]
            b.seeds = [7]  # as if written by another seed rule
            b.save()
            self.assertEqual(opt_bench.Bench("t", c, d).battles, {})


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_battles_repeat_and_match_the_engine_evaluator(self):
        task = (102105, [1, 2, 3], 112, 4, [2654435761], "auto")
        team, first = opt_bench._battles(task)
        self.assertEqual(opt_bench._battles(task)[1], first)  # same runtime, played again
        self.assertEqual(opt_bench.score(first),
                         optimize.engine_evaluator(102105, [2654435761], 112, 4)([1, 2, 3]))


if __name__ == "__main__":
    unittest.main()
