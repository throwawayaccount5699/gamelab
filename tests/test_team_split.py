"""Tests of tools.team_split with synthetic teams and a fake scorer (no engine, no game data)."""

import unittest

from tools import team_split as ts

POWER = {1: 1, 2: 2, 3: 5, 4: 10, 5: 3, 6: 4}
WEIGHT = [2, 1]


def fake_score(calls=None, bad=None, power=POWER, weight=WEIGHT):
    def score(field, team):
        if calls is not None:
            calls.append((field, team))
        if bad is not None and bad(field, team):
            return None
        total = sum(power[h] for h in team[0]) * weight[field]
        return (0, 100 - total, total, 100 - total)
    return score


def allow_all(field, hero):
    return True


FREE = [(1, 2, 3, 4), (1, 2, 3, 4)]


def two_teams():
    return (((1, 2), (1, 2), 0), ((4, 3), (1, 2), 0))


def run(start=None, bench=(), spare=(), free=FREE, subs=None, score=None, allowed=allow_all, budget=1000, cost=1,
        kinds=ts.KINDS, key=ts.reach_key, rank=ts.rank_key, max_heroes=None, should_stop=None):
    return ts.improve(start or two_teams(), bench, spare, free, subs or {}, score or fake_score(), allowed, key,
                      rank, budget, cost, kinds, max_heroes, None, should_stop)


class CheckStartTests(unittest.TestCase):
    def bad(self, teams, **kw):
        a = dict(free=FREE, subs={}, allowed=allow_all, max_heroes=5, bench=(), spare=())
        a.update(kw)
        with self.assertRaises(ValueError):
            ts.check_start(teams, a["free"], a["subs"], a["allowed"], a["max_heroes"], a["bench"], a["spare"])

    def test_valid(self):
        ts.check_start(two_teams(), FREE, {}, allow_all, 5, (7,), (9,))

    def test_team_count(self):
        self.bad(two_teams()[:1])

    def test_hero_in_two_teams(self):
        self.bad((((1, 2), (1, 2), 0), ((2, 3), (1, 2), 0)))

    def test_hero_twice_in_team(self):
        self.bad((((1, 1), (1, 2), 0), ((4, 3), (1, 2), 0)))

    def test_hero_on_bench(self):
        self.bad(two_teams(), bench=(1,))

    def test_artifact_in_two_teams_but_zero_repeats(self):
        self.bad((((1, 2), (1, 2), 7), ((4, 3), (1, 2), 7)))
        ts.check_start((((1, 2), (1, 2), 0), ((4, 3), (1, 2), 0)), FREE, {}, allow_all, 5, (), ())

    def test_artifact_also_spare(self):
        self.bad((((1, 2), (1, 2), 7), ((4, 3), (1, 2), 0)), spare=(7,))

    def test_team_size(self):
        self.bad((((), (), 0), ((4, 3), (1, 2), 0)))
        self.bad(two_teams(), max_heroes=1)

    def test_squares_count(self):
        self.bad(two_teams(), subs={1: 1})

    def test_square_twice_or_outside(self):
        self.bad((((1, 2), (1, 1), 0), ((4, 3), (1, 2), 0)))
        self.bad((((1, 2), (1, 9), 0), ((4, 3), (1, 2), 0)))

    def test_not_allowed(self):
        self.bad(two_teams(), allowed=lambda f, h: h != 3)

    def test_start_scores_none(self):
        with self.assertRaises(ValueError):
            run(score=fake_score(bad=lambda f, t: f == 1))


class ImproveTests(unittest.TestCase):
    def test_two_swap_optimum(self):
        r = run(kinds=("swap",))
        self.assertEqual(r["stop"], "local optimum")
        self.assertEqual(len(r["accepted"]), 2)
        self.assertEqual(set(r["final"]["teams"][0][0]), {4, 3})
        self.assertEqual(r["final"]["teams"][1][0], (1, 2))

    def test_all_kinds_same_optimum_and_deterministic(self):
        a = run()
        b = run()
        self.assertEqual(a, b)
        self.assertEqual(len(a["accepted"]), 2)

    def test_budget_zero_is_start_only(self):
        r = run(budget=0)
        self.assertEqual(r["stop"], "budget")
        self.assertEqual(r["battles"], 0)
        self.assertEqual(r["best"]["teams"], two_teams())
        self.assertEqual(r["accepted"], [])

    def test_budget_smaller_than_one_move(self):
        r = run(budget=3, cost=3)  # a swap changes two fields: 2 misses * 3 = 6
        self.assertEqual(r["stop"], "budget")
        self.assertEqual(r["accepted"], [])

    def test_budget_ends_mid_pass(self):
        r = run(budget=4, cost=1, kinds=("swap",))
        self.assertEqual(r["stop"], "budget")
        self.assertLessEqual(r["battles"], 4)
        self.assertEqual(len(r["accepted"]), 1)

    def test_ties_keep_state(self):
        r = run(score=fake_score(power={h: 1 for h in POWER}))
        self.assertEqual(r["accepted"], [])
        self.assertEqual(r["final"]["teams"], two_teams())

    def test_empty_bench_spare_single_kind(self):
        for k in ts.KINDS:
            r = run(kinds=(k,))
            self.assertIn(r["stop"], ("local optimum", "budget"))

    def test_swap_not_allowed_not_yielded(self):
        teams = two_teams()
        out = list(ts.moves(teams, (), (), FREE, {}, lambda f, h: not (f == 0 and h == 4), ("swap",)))
        self.assertTrue(all("<-> field 2 4" not in m[0] for m in out))
        self.assertEqual(len(out), 2)

    def test_move_text_is_one_based(self):
        out = list(ts.moves(two_teams(), (), (), FREE, {}, allow_all, ("swap",)))
        self.assertTrue(out and all(m[0].startswith("swap field 1 ") and "<-> field 2 " in m[0] for m in out))
        self.assertTrue(all(0 in m[4] and 1 in m[4] for m in out))

    def test_swap_subordinates_without_free_square_not_yielded(self):
        free = [(1, 2, 3), (1, 2, 3, 4)]
        # hero 4 has two subordinates on field 2; moving it to field 1 needs 2 free squares, only 1 (square 3) is free
        subs = {4: 2}
        teams = (((1, 2), (1, 2), 0), ((4,), (1, 2, 3), 0))
        out = list(ts.moves(teams, (), (), free, subs, allow_all, ("swap",)))
        self.assertEqual([m for m in out if "<-> field 2 4" in m[0]], [])

    def test_swap_subordinate_squares(self):
        free = [(1, 2, 3, 4), (1, 2, 3, 4)]
        subs = {4: 1}
        teams = (((1,), (1,), 0), ((4,), (2, 3), 0))
        out = list(ts.moves(teams, (), (), free, subs, allow_all, ("swap",)))
        self.assertEqual(len(out), 1)
        t0, t1 = out[0][1]
        self.assertEqual(t0, ((4,), (1, 2), 0))   # takes hero 1's square, lowest free for its subordinate
        self.assertEqual(t1, ((1,), (2,), 0))     # outgoing hero's subordinate square freed

    def test_no_npc_square(self):
        # square 4 is held by an NPC (outside `free`); hero 4 has one subordinate, so its team needs two squares
        free = [(1, 2, 3), (1, 2, 3)]
        subs = {4: 1}
        teams = (((1, 2), (1, 2), 0), ((4,), (1, 2), 0))
        seen = 0
        for m in ts.moves(teams, (5,), (9,), free, subs, allow_all, ts.KINDS):
            seen += 1
            for i, t in enumerate(m[1]):
                self.assertTrue(set(t[1]) <= set(free[i]), (m[0], t))
        self.assertGreater(seen, 0)
        r = run(start=teams, free=free, subs=subs, bench=(5,), spare=(9,))
        for i, t in enumerate(r["final"]["teams"]):
            self.assertTrue(set(t[1]) <= set(free[i]))

    def test_should_stop_before_a_move_charges_nothing(self):
        calls = []
        r = run(score=fake_score(calls), should_stop=lambda: len(calls) >= 4)
        self.assertEqual((r["stop"], r["failed"]), ("interrupted", 0))
        self.assertEqual(r["start_battles"], 2)
        self.assertEqual(len(calls), 4)
        self.assertEqual(r["battles"], 1)          # the 4th score finished while stopping: not charged

    def test_score_taken_while_stopping_is_not_charged(self):
        calls, flag = [], [False]

        def score(field, team):
            calls.append((field, team))
            if len(calls) == 5:
                flag[0] = True
                return None
            return fake_score()(field, team)
        r = run(score=score, should_stop=lambda: flag[0])
        self.assertEqual((r["stop"], r["failed"], r["battles"]), ("interrupted", 0, 2))

    def test_keyboard_interrupt_after_the_start_ends_the_search(self):
        calls = []

        def score(field, team):
            if len(calls) == 5:
                raise KeyboardInterrupt
            return fake_score(calls)(field, team)
        r = run(score=score)
        self.assertEqual((r["stop"], r["failed"], r["battles"]), ("interrupted", 0, 3))

    def test_interrupt_before_the_start_is_scored_raises(self):
        with self.assertRaises(ValueError):
            run(should_stop=lambda: True)

    def test_min_heroes(self):
        with self.assertRaises(ValueError):
            ts.check_start(two_teams(), FREE, {}, allow_all, 5, (), (), [3, None])
        ts.check_start(two_teams(), FREE, {}, allow_all, 5, (), (), [2, None])

    def test_cache_untouched_fields_cost_zero(self):
        calls = []
        start = (((1, 2), (1, 2), 0), ((4, 3), (1, 2), 0), ((5, 6), (1, 2), 0))
        free = [FREE[0]] * 3
        r = ts.improve(start, (), (), free, {}, fake_score(calls, weight=[2, 1, 1]), allow_all, ts.reach_key,
                       ts.rank_key, 1000, 1, ("squares",))
        # no repeated (field, team) was ever scored twice
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(r["battles"] + r["start_battles"], len(calls))

    def test_rank_best_when_key_rejects(self):
        # key refuses everything; rank sees a better state among the candidates
        r = run(key=lambda sc: 0, kinds=("swap",))
        self.assertEqual(r["accepted"], [])
        self.assertEqual(r["final"]["teams"], two_teams())
        self.assertNotEqual(r["best"]["teams"], two_teams())
        self.assertGreater(ts.rank_key(r["best"]["scores"]), ts.rank_key(r["final"]["scores"]))

    def test_none_for_one_team(self):
        r = run(score=fake_score(bad=lambda f, t: f == 1 and t[1] == (2, 1)), kinds=("squares",))
        self.assertGreater(r["failed"], 0)
        self.assertEqual(r["stop"], "local optimum")

    def test_artifact_moves(self):
        teams = (((1, 2), (1, 2), 7), ((4, 3), (1, 2), 0))
        out = list(ts.moves(teams, (), (8,), FREE, {}, allow_all, ("artifact",)))
        self.assertEqual(out[0][1][0][2], 0)          # swap with the empty team
        self.assertEqual(out[0][1][1][2], 7)
        self.assertEqual([m[3] for m in out[1:]], [(7,), ()])   # spare 8 replaces 7, which returns in its place; 8 into empty
        self.assertEqual(out[2][1][1][2], 8)

    def test_bench_move_returns_outgoing_to_bench(self):
        out = list(ts.moves(two_teams(), (7, 8), (), FREE, {}, allow_all, ("bench",)))
        self.assertEqual(out[0][1][0][0], (7, 2))
        self.assertEqual(out[0][2], (1, 8))

    def test_reach_and_rank_keys(self):
        sc = [(1, 10.0, 5.0, 3.0), (0, 20.0, 1.0, 4.0)]
        self.assertEqual(ts.rank_key(sc), (1, -30.0, 6.0))
        self.assertEqual(ts.reach_key(sc), -7.0)


def E(k, c, p=0, r=None):
    return (k, c, p, c if r is None else r)


class BestOfNTests(unittest.TestCase):
    def test_attempt_is_one_seed_over_fields(self):
        a = [E(1, 10), E(0, 10)]
        b = [E(0, 10), E(1, 10)]
        self.assertEqual([x[0][0] for x in ts.attempts([a, b])], [1, 1])
        self.assertEqual(ts.best_rank(10)([a, b])[0], 1)

    def test_n_decides_between_states(self):
        x = [[E(1, 10)] * 3]
        y = [[E(2, 10), E(0, 10), E(0, 10)]]
        self.assertGreater(ts.best_rank(10)(y), ts.best_rank(10)(x))
        self.assertGreater(ts.best_rank(1)(x), ts.best_rank(1)(y))

    def test_tie_breaks_and_seed_order(self):
        self.assertEqual(ts.ranked([[E(1, 20), E(1, 10)]]), [1, 0])

    def test_tie_points(self):
        self.assertEqual(ts.ranked([[E(1, 10, 1), E(1, 10, 5)]]), [1, 0])

    def test_tie_equal_keeps_seed_order(self):
        self.assertEqual(ts.ranked([[E(1, 10, 1), E(1, 10, 1), E(1, 10, 1)]]), [0, 1, 2])

    def test_reach_from_other_seed(self):
        sc = [[E(1, 10, 0, 50), E(0, 20, 0, 5)]]
        self.assertEqual(ts.ranked(sc)[0], 0)
        self.assertEqual(ts.best_rank(10)(sc)[0], 1)
        self.assertEqual(ts.best_reach(10)(sc), -5)

    def test_index_table(self):
        table = {(1, 1): 0, (2, 1): 1, (3, 1): 1, (4, 1): 2, (3, 10): 0, (10, 10): 0, (14, 10): 0, (15, 10): 1,
                 (30, 10): 2, (29, 20): 0, (30, 20): 1}
        for (s, n), v in table.items():
            self.assertEqual(ts.best_of_index(s, n), v, (s, n))

    def test_single_seed(self):
        sc = [[E(1, 10)], [E(0, 5)]]
        for n in (1, 3, 100):
            self.assertEqual(ts.best_rank(n)(sc), ts.rank_key([E(1, 10), E(0, 5)]))
            self.assertEqual(ts.best_reach(n)(sc), ts.reach_key([E(1, 10), E(0, 5)]))

    def test_improve_with_per_seed_scores(self):
        base = fake_score()
        calls = []

        def score(field, team):
            s = base(field, team)
            calls.append((field, team))
            return None if s is None else (s, E(s[0], s[1] + 1, s[2] + 1), E(s[0], s[1] + 2, s[2] + 2))
        r = ts.improve(two_teams(), (), (), FREE, {}, score, allow_all, ts.best_reach(10), ts.best_rank(10), 1000, 3)
        self.assertEqual(r["battles"], (len(calls) - 2) * 3)
        self.assertEqual(r["start_battles"], 6)
        rank = ts.best_rank(10)
        self.assertGreaterEqual(rank(r["best"]["scores"]), rank(r["final"]["scores"]))
        self.assertGreaterEqual(rank(r["best"]["scores"]), rank(ts.improve(
            two_teams(), (), (), FREE, {}, score, allow_all, ts.best_reach(10), ts.best_rank(10), 0, 3)["best"]["scores"]))

    def test_rejects_n(self):
        for n in (0, -1, True, 1.5, "2", None):
            with self.assertRaises(ValueError):
                ts.best_rank(n)
            with self.assertRaises(ValueError):
                ts.best_reach(n)
            with self.assertRaises(ValueError):
                ts.best_of_index(3, n)

    def test_rejects_s(self):
        for s in (0, -2, False, 2.0):
            with self.assertRaises(ValueError):
                ts.best_of_index(s, 1)

    def test_rejects_fields(self):
        for bad in ([], [[]], [[E(1, 1)], []], [[E(1, 1)], [E(1, 1), E(1, 1)]]):
            for fn in (ts.attempts, ts.ranked, ts.best_rank(2), ts.best_reach(2)):
                with self.assertRaises(ValueError):
                    fn(bad)

def run_ordered(order, bench=(5, 6), **kw):
    a = dict(start=two_teams(), bench=bench, spare=(), free=FREE, subs={}, score=fake_score(), allowed=allow_all,
             key=ts.reach_key, rank=ts.rank_key, budget=1000, cost=1, kinds=ts.KINDS, max_heroes=None,
             min_heroes=None, should_stop=None)
    a.update(kw)
    return ts.improve(a["start"], a["bench"], a["spare"], a["free"], a["subs"], a["score"], a["allowed"], a["key"],
                      a["rank"], a["budget"], a["cost"], a["kinds"], a["max_heroes"], a["min_heroes"],
                      a["should_stop"], order=order)


class OrderArgTests(unittest.TestCase):
    def test_identity_order_equals_none(self):
        for kinds in (ts.KINDS, ("bench",), ("swap",)):
            a = run_ordered(None, kinds=kinds)
            b = run_ordered(lambda cands, teams, cache: list(cands), kinds=kinds)
            self.assertEqual(a, b)

    def test_reversed_order_still_reaches_optimum_and_is_seen(self):
        seen = []

        def rev(cands, teams, cache):
            seen.append((len(cands), teams, dict(cache)))
            return list(reversed(cands))

        r = run_ordered(rev, kinds=("bench",))
        self.assertGreater(len(seen), 1)
        self.assertEqual(seen[0][1], two_teams())
        self.assertEqual(set(r["final"]["teams"][0][0]) | set(r["final"]["teams"][1][0]), {4, 3, 5, 6})

    def test_bad_lists_raise(self):
        for bad in (lambda c, t, k: list(c)[:-1], lambda c, t, k: list(c) + [c[0]],
                    lambda c, t, k: [c[0]] * len(c), lambda c, t, k: list(c)[:-1] + [("x", t, (), (), (0,))]):
            with self.assertRaises(ValueError):
                run_ordered(bad, kinds=("bench",))

    def test_exception_propagates(self):
        def boom(cands, teams, cache):
            raise KeyError("boom")

        with self.assertRaises(KeyError):
            run_ordered(boom)

    def test_budget_applies_to_ordered_list(self):
        first = []

        def rev(cands, teams, cache):
            first.append(cands[-1][0])
            return list(reversed(cands))

        r = run_ordered(rev, kinds=("bench",), budget=1)
        self.assertEqual(r["stop"], "budget")
        self.assertLessEqual(r["battles"], 1)
        self.assertEqual(len(r["evaluated"]), 2 + r["battles"])

    def test_should_stop_honoured(self):
        n = [0]

        def stop():
            n[0] += 1
            return n[0] > 4

        r = run_ordered(lambda c, t, k: list(c), should_stop=stop)
        self.assertEqual(r["stop"], "interrupted")

    def test_evaluated_holds_start_and_none_scores(self):
        bad = lambda f, t: f == 0 and 5 in t[0]
        r = run_ordered(lambda c, t, k: list(c), kinds=("bench",), score=fake_score(bad=bad))
        ev = r["evaluated"]
        self.assertEqual([(f, t) for f, t, s in ev[:2]], [(0, two_teams()[0]), (1, two_teams()[1])])
        self.assertTrue(any(s is None for f, t, s in ev))
        self.assertEqual(len(ev), len({(f, t) for f, t, s in ev}))
        self.assertEqual(len(ev), r["start_battles"] + r["battles"])

    def test_evaluated_without_order_too(self):
        self.assertEqual(len(run_ordered(None)["evaluated"]), 2 + run_ordered(None)["battles"])


class AheadArgTests(unittest.TestCase):
    """ENV-12: `ahead` is a hint. It names the pass's cache misses in order, cut at the budget, and changes
    nothing in the result."""

    def go(self, **kw):
        calls, hints = [], []
        a = dict(start=two_teams(), bench=(5, 6), spare=(8,), free=FREE, subs={}, score=fake_score(calls),
                 allowed=allow_all, key=ts.reach_key, rank=ts.rank_key, budget=1000, cost=1)
        a.update(kw)
        if "bad" in a:
            a["score"] = fake_score(calls, a.pop("bad"))
        plain = ts.improve(**a)
        n = len(calls)
        got = ts.improve(**a, ahead=lambda pairs: hints.append((len(calls) - n, list(pairs))))
        self.assertEqual(got, plain)
        self.assertEqual(calls[:n], calls[n:])
        return plain, calls[:n], hints

    def test_each_pass_is_announced_in_the_order_it_is_scored(self):
        r, calls, hints = self.go()
        self.assertGreater(len(r["accepted"]), 1)
        self.assertEqual(len(hints), len(r["accepted"]) + 1)                 # each pass, so after each accepted move
        self.assertEqual(hints[0][0], 2)                                     # after the start's two scores
        for (at, pairs), (end, _) in zip(hints, hints[1:] + [(len(calls), None)]):
            self.assertEqual(pairs[:end - at], calls[at:end])                # what was scored is a prefix of the hint
            self.assertEqual(len(set(pairs)), len(pairs))
        self.assertEqual(hints[-1][1], calls[hints[-1][0]:])                 # the last pass is scored to its end

    def test_the_hint_ends_where_the_budget_does(self):
        for budget in range(0, 12):
            r, calls, hints = self.go(budget=budget, cost=2)
            for at, pairs in hints:
                self.assertLessEqual(2 * (at - 2 + len(pairs)), budget)
            if r["stop"] == "budget":
                self.assertEqual(hints[-1][1], calls[hints[-1][0]:])

    def test_none_scores_and_an_order_and_a_stop(self):
        r, _, _ = self.go(bad=lambda f, t: f == 0 and 5 in t[0])
        self.assertGreater(r["failed"], 0)
        _, calls, hints = self.go(order=lambda c, t, k: list(reversed(c)))
        self.assertEqual(calls[2], hints[0][1][0])                           # the hint follows the returned order
        r, _, _ = self.go(should_stop=iter([False] * 9 + [True] + [False] * 9 + [True]).__next__)
        self.assertEqual(r["stop"], "interrupted")

    def test_ctrl_c_in_the_hint_ends_the_search_as_one_in_a_score(self):
        def stop(pairs):
            raise KeyboardInterrupt
        r = ts.improve(two_teams(), (5,), (), FREE, {}, fake_score(), allow_all, ts.reach_key, ts.rank_key, 9, 1,
                       ahead=stop)
        self.assertEqual((r["stop"], r["battles"]), ("interrupted", 0))


if __name__ == "__main__":
    unittest.main()
