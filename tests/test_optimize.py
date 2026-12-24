"""gamelab.sim.optimize.search on hand-made scoring functions (no game data), plus one engine-backed run."""
import itertools
import unittest

from gamelab.sim import host, optimize


def additive(values, synergy=None):
    """A team's score is the sum of its heroes' values, plus a bonus for each pair in `synergy`."""
    calls = []

    def evaluate(team):
        calls.append(tuple(team))
        bonus = sum(v for (a, b), v in (synergy or {}).items() if a in team and b in team)
        return (sum(values[h] for h in team) + bonus,)

    return evaluate, calls


class Search(unittest.TestCase):
    def test_finds_the_best_additive_team(self):
        values = {1: 5, 2: 1, 3: 9, 4: 3, 5: 7, 6: 2}
        evaluate, calls = additive(values)
        best, scores = optimize.search([1, 2, 3, 4, 5, 6], evaluate, size=3)
        self.assertEqual(best, (1, 3, 5))  # in pool order
        self.assertEqual(len(calls), len(set(calls)))  # each team played once

    def test_swap_moves_reach_a_synergy_greedy_misses(self):
        # greedy builds (1, 2, 3) = 10; one swap reaches (1, 2, 4) = 26, the next (2, 3, 4) = 27, the optimum
        values = {1: 4, 2: 1, 3: 5, 4: 1}
        evaluate, _ = additive(values, synergy={(2, 4): 20})
        self.assertEqual(optimize.search([1, 2, 3, 4], evaluate, size=3)[0], (2, 3, 4))

    def test_local_search_keeps_a_local_optimum(self):
        # documented shortcut: with two members, (2, 4) needs both changed at once; one swap never gets there
        values = {1: 4, 2: 1, 3: 5, 4: 1}
        evaluate, _ = additive(values, synergy={(2, 4): 20})
        self.assertEqual(optimize.search([1, 2, 3, 4], evaluate, size=2, restarts=0, starts=[(1, 3)])[0], (1, 3))

    def test_restarts_escape_a_local_optimum(self):
        # same case as above: (1, 3) is the best start and a local optimum; the next start, (1, 2), climbs to (2, 4)
        values = {1: 4, 2: 1, 3: 5, 4: 1}
        evaluate, _ = additive(values, synergy={(2, 4): 20})
        starts = [(1, 2), (1, 3)]
        self.assertEqual(optimize.search([1, 2, 3, 4], evaluate, size=2, restarts=1, starts=starts)[0], (2, 4))
        self.assertEqual(optimize.search([1, 2, 3, 4], evaluate, size=2, restarts=0, starts=starts)[0], (1, 3))

    def test_starts_are_cyclic_windows_and_only_full_teams_are_played(self):
        self.assertEqual(optimize.windows([1, 2, 3, 4, 5], 3), [(1, 2, 3), (2, 3, 4), (3, 4, 5), (1, 4, 5), (1, 2, 5)])
        self.assertEqual(optimize.windows([2, 1], 5), [(2, 1)])  # a pool smaller than the team: one start

        def evaluate(team):
            self.assertEqual(len(team), 3)  # no partial teams (OPT-13: they misled the greedy start)
            return (sum(team),)
        self.assertEqual(optimize.search([1, 2, 3, 4, 5, 6], evaluate, size=3)[0], (4, 5, 6))

    def test_a_trap_the_greedy_start_fell_into(self):
        # like w312 (OPT-13): heroes 3 and 4 do nothing alone, so a greedy build from partial teams starts with 1 and
        # 2; the pair (3, 4) wins only together. One climb from the best window gets there.
        def evaluate(team):
            return (3 if {3, 4} <= set(team) else 0, sum({1: 5, 2: 4, 3: 0, 4: 0}[h] for h in team))
        best, scores = optimize.search([1, 2, 3, 4], evaluate, size=2)
        self.assertEqual(best, (3, 4))
        self.assertTrue(all(len(t) == 2 for t in scores))

    def test_steepest_ascent_takes_the_best_neighbour(self):
        # from (1, 2) the first improving swap, (3, 2), is a dead end (a local optimum); the best swap, (1, 5), is
        # the optimum. First improvement (OPT-1..9) stopped at (2, 3); steepest ascent does not
        table = {(1, 2): 1, (2, 3): 5, (1, 5): 8}
        evaluate = lambda team: (table.get(tuple(sorted(team)), 0),)
        best, _ = optimize.search([1, 2, 3, 4, 5], evaluate, size=2, restarts=0, starts=[(1, 2)])
        self.assertEqual(best, (1, 5))

    def test_bounded_seeds_change_nothing_but_the_battles(self):
        # per-seed wins from a fixed pseudo-random table (no `random`): with per_seed the search stops a team once its
        # remaining seeds cannot reach the wins it needs, and resumes it if asked again with a lower bar. The result
        # and every full score must not change, and no (team, seed) battle may be played twice
        def table(pool, seeds):
            x, out = 12345, {}
            for team in itertools.combinations(sorted(pool), 3):
                row = []
                for _ in range(seeds):
                    x = (1103515245 * x + 12345) % 2 ** 31
                    row.append(int((x >> 8) % 3 == 0))
                out[team] = row
            return out

        resumed = 0
        for size_pool in (6, 8, 10, 12):
            pool = list(range(1, size_pool + 1))
            wins = table(pool, 5)
            plays = []

            def full(team):
                row = wins[tuple(sorted(team))]
                return sum(row), 5 * sum(team), 0

            def per_seed(team):
                for i, w in enumerate(wins[tuple(sorted(team))]):
                    plays.append((tuple(sorted(team)), i))
                    yield w, sum(team), 0
            bounded = lambda team: full(team)
            bounded.per_seed, bounded.seeds = per_seed, 5
            a, sa = optimize.search(pool, full, size=3)
            b, sb = optimize.search(pool, bounded, size=3)
            self.assertEqual(a, b)
            self.assertTrue(set(sb) <= set(sa) and all(sa[t] == sb[t] for t in sb))
            self.assertEqual(len(plays), len(set(plays)))  # no seed played twice
            self.assertLess(len(plays), 5 * len(sa))
            # a team stopped, then resumed: its seeds are not one run in the play log
            for j, (t, i) in enumerate(plays):
                if i and plays[j - 1] != (t, i - 1):
                    resumed += 1
        self.assertGreater(resumed, 0)  # the resume path ran

    def test_a_stopped_team_resumes_at_its_next_seed(self):
        # the climb from (1, 2) (5 wins) asks (1, 3) for 5 wins: it loses seed 0 and stops. The climb from (3, 4)
        # (0 wins) asks again with a lower bar: (1, 3) must go on from seed 1, not replay seed 0
        rows = {(1, 2): [1] * 5, (3, 4): [0] * 5, (1, 3): [0, 0, 0, 0, 1]}
        plays = []

        def per_seed(team):
            for i, w in enumerate(rows.get(tuple(sorted(team)), [0] * 5)):
                plays.append((tuple(sorted(team)), i))
                yield w, 0, 0
        ev = lambda team: None
        ev.per_seed, ev.seeds = per_seed, 5
        best, scores = optimize.search([1, 2, 3, 4], ev, size=2, restarts=1, starts=[(1, 2), (3, 4)])
        self.assertEqual(best, (1, 2))
        self.assertEqual(len(plays), len(set(plays)))  # no seed played twice
        at = [j for j, p in enumerate(plays) if p[0] == (1, 3)]
        self.assertEqual(len(at), 5)
        self.assertGreater(at[1] - at[0], 1)  # stopped after seed 0, resumed later
        self.assertEqual(scores[(1, 3)], (1, 0, 0))

    def test_repeated_heroes_and_bad_starts(self):
        evaluate, calls = additive({1: 1, 2: 2, 3: 3})
        best, scores = optimize.search([1, 2, 3, 2, 1], evaluate, size=2)
        self.assertEqual(best, (2, 3))
        self.assertTrue(all(len(set(t)) == 2 for t in scores))
        self.assertEqual(optimize.windows([1, 2, 1, 3], 2), [(1, 2), (2, 3), (1, 3)])
        for bad in ([(1,)], [(1, 1)], [(1, 9)], [(1, 2, 3)]):
            with self.assertRaises(ValueError):
                optimize.search([1, 2, 3], evaluate, size=2, starts=bad)

    def test_ties_go_to_the_earlier_hero_and_runs_repeat(self):
        evaluate, _ = additive({1: 1, 2: 1, 3: 1})
        first = optimize.search([3, 1, 2], evaluate, size=2)
        self.assertEqual(first[0], (3, 1))
        self.assertEqual(first, optimize.search([3, 1, 2], additive({1: 1, 2: 1, 3: 1})[0], size=2))

    def test_failed_teams_rank_last_and_budget_stops(self):
        def evaluate(team):
            return None if 1 in team else (len(team),)
        best, scores = optimize.search([1, 2, 3], evaluate, size=2)
        self.assertEqual(best, (2, 3))
        self.assertEqual(scores[(1, 2)], optimize.FAILED)
        best, scores = optimize.search([1, 2, 3], evaluate, size=2, budget=0)
        self.assertIsNone(best)
        self.assertEqual(scores, {})
        best, scores = optimize.search([1, 2, 3], evaluate, size=2, budget=2)
        self.assertEqual(len(scores), 2)  # the first two starts, (1, 2) and (2, 3)
        self.assertEqual(best, (2, 3))


class Placement(unittest.TestCase):
    def test_swaps_reach_the_best_order(self):
        # score: how many heroes sit in their favourite slot
        want = {"a": 2, "b": 0, "c": 1}
        best, scores = optimize.place(("a", "b", "c"), lambda o: (sum(want[h] == i for i, h in enumerate(o)),))
        self.assertEqual(best, ("b", "c", "a"))
        self.assertEqual(scores[best], (3,))

    def test_keeps_the_given_order_on_ties_and_respects_budget(self):
        self.assertEqual(optimize.place((1, 2, 3), lambda o: (0,))[0], (1, 2, 3))
        best, scores = optimize.place((1, 2, 3), lambda o: (o[0],), budget=2)
        self.assertEqual(len(scores), 2)
        self.assertEqual(best, (2, 1, 3))


class Roster(unittest.TestCase):
    def test_roster_entries_win_over_defaults(self):
        roster = {2: {"tid": 2, "level": 140, "quality": 6}}
        self.assertEqual(optimize.heroes_for([1, 2], 100, 4, roster),
                         [{"tid": 1, "level": 100, "quality": 4}, {"tid": 2, "level": 140, "quality": 6}])
        self.assertIsNot(optimize.heroes_for([2], roster=roster)[0], roster[2])  # a copy: the engine can't alter it


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_capacity_and_a_short_search(self):
        lua = host.new_runtime()
        host.load(lua)
        self.assertEqual(optimize.capacity(200201, [1, 2, 3, 4, 5], runtime=lambda: lua), 5)
        evaluate = optimize.engine_evaluator(200201, [1, 2], runtime=lambda: lua)
        best, scores = optimize.search([1, 2, 3, 4, 5, 6], evaluate, size=5, budget=25)  # the 6 starts need 6
        self.assertEqual(len(best), 5)
        self.assertEqual(scores[best], evaluate(list(best)))  # the same team scores the same again

    def test_roster_levels_reach_the_battle_and_bad_fields_are_refused(self):
        import json
        import tempfile
        from tools.optimize import load_roster
        from gamelab.sim.rng import battle_seeds
        team = [1, 2, 3, 4, 5]
        low = optimize.engine_evaluator(102105, battle_seeds(2))(team)
        high = optimize.engine_evaluator(102105, battle_seeds(2), roster={
            t: {"tid": t, "level": 116, "quality": 4} for t in team})(team)
        self.assertGreater(high, low)  # level 116 beats the default 100 on this group
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump([{"tid": 1, "levle": 100}], f)
        with self.assertRaises(Exception):
            load_roster(f.name)


if __name__ == "__main__":
    unittest.main()
