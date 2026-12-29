"""Tests of tools.team_split with synthetic teams and a fake scorer (no engine, no game data)."""

import itertools
import math
import random
import unittest
import unittest.mock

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


def team(*heroes, squares=(1, 2, 3, 4, 5), artifact=0):
    return heroes, squares[:len(heroes)], artifact


def brute(cands, top):
    """The answer of `recombine` by trying everything: the values and the teams of the `top` best selections."""
    fields = []
    for rows in cands:
        kept = {}
        for t, s in rows:
            if s is not None:
                k = (frozenset(t[0]), t[2])
                kept[k] = min(kept.get(k, (s, t)), (s, t))
        fields.append(sorted(kept.values()))
    found = []
    for pick in itertools.product(*fields):
        heroes = [h for _, t in pick for h in t[0]]
        arts = [t[2] for _, t in pick if t[2]]
        if len(set(heroes)) == len(heroes) and len(set(arts)) == len(arts):
            found.append((math.fsum(s for s, _ in pick), pick))
    return [(v, tuple(t for _, t in pick)) for v, pick in sorted(found)[:top]]


def climbed(seed, splits=4, heroes=90, artifacts=18, fields=5):
    """Made-up libraries as climbs leave them: every team tried on the way, for each field alone and for whole splits. The
    fields like many of the same heroes, so the best teams of the fields share them."""
    r = random.Random(seed)
    liked = r.sample(range(heroes), 14)
    cost = [[r.uniform(0, 1500) if h in liked and r.random() < .7 else r.uniform(1000, 9000) for h in range(heroes)]
            for _ in range(fields)]
    extra = [[r.uniform(0, 3000) for _ in range(artifacts + 1)] for _ in range(fields)]
    base, got = [r.uniform(3000, 20000) for _ in range(fields)], [{} for _ in range(fields)]

    def score(f, t):
        k = (tuple(sorted(t[0])), t[1])
        if k not in got[f]:
            got[f][k] = int(base[f] + sum(cost[f][h] for h in t[0]) + extra[f][t[1]] + r.uniform(0, 2500))
        return got[f][k]

    def climb(f, t, held, taken):
        while True:
            now = score(f, t)
            tries = [(t[0][:i] + (h,) + t[0][i + 1:], t[1]) for i in range(5) for h in range(heroes) if h not in t[0] and h not in held]
            tries += [(t[0], a) for a in range(1, artifacts + 1) if a not in taken]
            r.shuffle(tries)
            better = next((u for u in tries if score(f, u) < now), None)
            if better is None:
                return t
            t = better
    for _ in range(splits):
        hs, arts = r.sample(range(heroes), 5 * fields), r.sample(range(1, artifacts + 1), fields)
        split = [(tuple(hs[5 * f:5 * f + 5]), arts[f]) for f in range(fields)]
        for f in range(fields):
            climb(f, split[f], (), ())
        for f in range(fields):
            others = split[:f] + split[f + 1:]
            split[f] = climb(f, split[f], {h for t in others for h in t[0]}, {t[1] for t in others})
    return [[(team(*t[0], squares=(1, 2, 3, 4, 5), artifact=t[1]), v) for t, v in g.items()] for g in got]


class RecombineTests(unittest.TestCase):
    def best(self, cands, **kw):
        got = ts.recombine(cands, lambda s: s, **kw)
        return [(b["value"], b["teams"]) for b in got["best"]], got

    def test_equal_to_trying_everything(self):
        none = some = 0
        for seed in range(60):
            r = random.Random(seed)
            cands = [[(team(*r.sample(range(1, 31 if seed % 4 else 15), r.randint(2, 5)), squares=tuple(r.sample(range(1, 9), 5)),
                            artifact=r.randint(0, 9)), r.choice((None, *range(5, 40), r.random() * 40)))
                      for _ in range(r.randint(6, 11))] + [(team(100 + f), 45)] * (seed % 4 > 0) for f in range(5)]
            want = brute(cands, 3)
            for top in (1, 3):
                with self.subTest(seed=seed, top=top):
                    got, doc = self.best(cands, top=top)
                    self.assertEqual(got, want[:top])
                    self.assertTrue(doc["proven"])
            none, some = none + (not want), some + bool(want)
        self.assertGreaterEqual(some, 40)                       # and the libraries without a split are compared too
        self.assertGreater(none, 0)

    def small(self, seed):
        """Five fields of up to 9 teams, whose best teams share heroes and artifacts; whole and broken values, and ties."""
        r = random.Random(seed)
        return [[(team(*r.sample(range(1, 25), r.randint(1, 4)), squares=(1, 2, 3, 4), artifact=r.randint(0, 9)),
                  r.choice((r.randint(5, 20), r.random() * 30))) for _ in range(r.randint(5, 9))] for _ in range(5)]

    def test_rounds_that_do_not_end_give_the_same_as_trying_everything(self):
        cuts, real = [], ts._cut

        def cut(fields, n, worst):
            left, paid = real(fields, n, worst)
            cuts.append(sum(map(len, fields)) - sum(map(len, left)))
            return left, paid
        for seed in range(150):
            cands = self.small(seed)
            want = brute(cands, 3)
            for top in (1, 3):
                with self.subTest(seed=seed, top=top), unittest.mock.patch.object(ts, "ROUND", 4), \
                        unittest.mock.patch.object(ts, "PRICED", 2), unittest.mock.patch.object(ts, "_cut", cut):
                    got, doc = self.best(cands, top=top)
                    self.assertEqual((got, doc["proven"]), (want[:top], True))
        self.assertGreater(sum(n > 0 for n in cuts), 100)     # it did cut, and not once or twice

    def test_the_cut_loses_no_split_whatever_the_prices_are(self):
        cut = 0
        for seed in range(150):
            r = random.Random(seed)
            rows = [[(v, t, v, 0, [*t[0], *([30 + t[2]] if t[2] else [])]) for t, v in x] for x in self.small(seed)]
            want = brute([[(x[1], x[0]) for x in f] for f in rows], 10 ** 6)
            if not want:
                continue
            worst = want[min(len(want) - 1, r.choice((0, 0, 2, 9)))][0]
            for prices in ([0.0] * 40, [r.uniform(0, 9) for _ in range(40)], [r.choice((0.0, 50.0)) for _ in range(40)],
                           ts._prices(rows, 40, worst)):
                with unittest.mock.patch.object(ts, "_prices", return_value=prices):
                    left, _ = ts._cut(rows, 40, worst)
                cut += sum(map(len, rows)) - sum(map(len, left))
                for value, teams in want:
                    if value <= worst:
                        self.assertTrue(all(t in [x[1] for x in f] for t, f in zip(teams, left)), (seed, value, worst))
        self.assertGreater(cut, 1000)

    def test_skip_and_the_cut_go_together(self):
        for seed in range(60):
            cands = self.small(seed)
            skip = lambda teams: sum(t[0][0] for t in teams) % 3 > 0
            want = [x for x in brute(cands, 10 ** 6) if not skip(x[1])][:2]
            with unittest.mock.patch.object(ts, "ROUND", 4):
                self.assertEqual(self.best(cands, top=2, skip=skip)[0], want)

    def test_libraries_as_climbs_leave_them_are_searched_to_the_end(self):
        cands = climbed(2)
        self.assertGreater(min(map(len, cands)), 5000)
        with unittest.mock.patch.object(ts, "ROUND", 2000000):  # one round, no cut: the search of before
            before = ts.recombine(cands, float)
        self.assertEqual((before["proven"], before["nodes"]), (False, 2000000))
        after = ts.recombine(cands, float)
        self.assertTrue(after["proven"])
        self.assertLess(after["nodes"], 200000)
        self.assertLess(after["best"][0]["value"], before["best"][0]["value"])   # the good split came too late for it
        self.assertEqual(after["bound"], before["bound"])

    def test_an_empty_field_raises_by_number(self):
        for rows in ([], [(team(3), None)]):
            with self.assertRaisesRegex(ValueError, "field 2: no team with a score"):
                self.best([[(team(1), 5)], rows])

    def test_no_split_is_an_empty_list_and_proven(self):
        got, doc = self.best([[(team(1, 2), 5)], [(team(2, 3), 5)]])
        self.assertEqual((got, doc["proven"], doc["bound"]), ([], True, 10))

    def test_artifact_zero_repeats_and_no_other_does(self):
        self.assertEqual(self.best([[(team(1), 5)], [(team(2), 5)]])[0], [(10, (team(1), team(2)))])
        self.assertEqual(self.best([[(team(1, artifact=7), 5)], [(team(2, artifact=7), 5)]])[0], [])
        # an artifact and a hero of the same number are two things
        self.assertEqual(len(self.best([[(team(7), 5)], [(team(2, artifact=7), 5)]])[0]), 1)

    def test_a_hero_twice_in_a_team_raises(self):
        with self.assertRaisesRegex(ValueError, "field 1: a hero twice"):
            self.best([[(team(4, 4), 5)]])

    def test_one_field_gives_its_best_team(self):
        self.assertEqual(self.best([[(team(1), 5), (team(2), 4), (team(3), None)]])[0], [(4, (team(2),))])

    def test_the_node_cap_gives_the_best_so_far(self):
        cands = [[(team(1), 1), (team(2), 2)], [(team(1), 1), (team(3), 9)]]
        got, doc = self.best(cands, max_nodes=2)                # 1 + 9 is found, 2 + 1 is not reached
        self.assertEqual((got, doc["proven"], doc["nodes"]), ([(10, (team(1), team(3)))], False, 2))
        self.assertEqual(self.best(cands)[0], [(3, (team(2), team(1)))])

    def test_lists_and_tuples_of_a_team_are_one_and_the_best_squares_stay(self):
        a, b = ((1, 2), (1, 2), 0), ([1, 2], [1, 2], 0)
        self.assertEqual(self.best([[(b, 5), (a, 5)]], top=3)[0], [(5, (a,))])
        self.assertEqual(self.best([[(((1, 2), (1, 2), 0), 5), (((2, 1), (4, 3), 0), 4)]], top=3)[0],
                         [(4, (((2, 1), (4, 3), 0),))])

    def test_a_tie_goes_to_the_earlier_team(self):
        self.assertEqual(self.best([[(team(2), 5), (team(1), 5)]], top=2)[0], [(5, (team(1),)), (5, (team(2),))])

    def test_skip_passes_selections_over(self):
        rnd, most = random.Random(3), 0
        for _ in range(20):
            cands = [[(team(*rnd.sample(range(1, 16), 2), squares=(1, 2)), rnd.randint(1, 50)) for _ in range(8)] for _ in range(3)]
            every = ts.recombine(cands, float, 10 ** 6)["best"]
            skip = lambda teams: sum(t[0][0] for t in teams) % 3 > 0
            left = [b for b in every if not skip(b["teams"])]
            self.assertEqual([b["value"] for b in ts.recombine(cands, float, 2, skip=skip)["best"]], [b["value"] for b in left[:2]])
            most = max(most, len(left))
        self.assertGreater(most, 2)

    def test_top_below_one_raises(self):
        with self.assertRaises(ValueError):
            self.best([[(team(1), 5)]], top=0)


def world(seed, heroes=9, fields=3):
    """A made-up score of one entry per team: each hero has a worth per field, and two pairs of heroes are worth much more
    together, which a climb that changes one hero at a time does not see. `(score, usable)`; lower reach is better."""
    rnd = random.Random(seed)
    worth = {(f, h): rnd.randint(1, 40) for f in range(fields) for h in range(1, heroes + 1)}
    pairs = {(f, *rnd.sample(range(1, heroes + 1), 2)): rnd.randint(40, 90) for f in range(fields)}

    def score(f, team):
        got = sum(worth[f, h] for h in team[0]) + sum(v for (g, a, b), v in pairs.items() if g == f and {a, b} <= set(team[0]))
        return ((0, 1000 - got, got, 1000 - got),)
    return score, tuple(range(1, heroes + 1))


def total(state):
    return sum(s[0][3] for s in state["scores"])


class ConvergeTests(unittest.TestCase):
    FREE = ((1, 2), (1, 2), (1, 2))
    A = (((1, 2), (1, 2), 0), ((3, 4), (1, 2), 0), ((5, 6), (1, 2), 0))
    B = (((7, 8), (1, 2), 0), ((9, 1), (1, 2), 0), ((2, 3), (1, 2), 0))

    def go(self, score, starts=None, usable=range(1, 10), budget=100000, artifacts=(), free=None, allowed=allow_all, cost=1, **kw):
        kw.setdefault("kinds", ("swap", "bench", "artifact"))
        seen = []

        def counted(f, team):
            seen.append((f, team))
            return score(f, team)
        res = ts.converge(starts or [self.A], usable, artifacts, free or self.FREE, {}, counted, allowed, ts.best_reach(1),
                          ts.best_rank(1), budget, cost, max_heroes=5, **kw)
        self.seen = seen
        self.assertEqual(len(seen), len(set(seen)))                        # no team is played twice
        self.assertEqual([(f, t) for f, t, _ in res["evaluated"]], seen)
        self.assertEqual(res["battles"] + res["start_battles"], len(seen) * cost)
        self.assertLessEqual(res["battles"], budget)
        for tag in ("best", "final"):                                      # and the scores are this run's
            x = res[tag]
            ts.check_start(x["teams"], free or self.FREE, {}, allowed, 5, x["bench"], x["spare"])
            self.assertEqual(x["scores"], [score(f, t) for f, t in enumerate(x["teams"])])
        return res

    def test_two_starts_and_restarts_reach_the_best_split(self):
        """20 instances with every split tried: `converge` against one `improve` climb from the first start."""
        both = alone = 0
        for seed in range(20):
            score, usable = world(seed)
            r = {(f, p): score(f, (p, (1, 2), 0))[0][3] for f in range(3) for p in itertools.combinations(usable, 2)}
            best = min(r[0, a] + r[1, b] + r[2, c] for a, b, c in itertools.permutations(itertools.combinations(usable, 2), 3)
                       if len({*a, *b, *c}) == 6)
            res = self.go(score, [self.A, self.B])
            self.assertEqual(res["stop"], "converged")
            both += total(res["best"]) == best
            alone += total(ts.improve(self.A, (7, 8, 9), (), self.FREE, {}, score, allow_all, ts.best_reach(1), ts.best_rank(1),
                                      100000, 1, ("swap", "bench"), 5)["best"]) == best
        self.assertEqual(both, 20)
        self.assertLess(alone, 20)

    def test_no_budget_recombines_the_starts(self):
        want = {(0, (1, 2)): 10, (1, (9, 7)): 10, (2, (5, 6)): 10}

        def score(f, team):
            n = want.get((f, team[0]), 500)
            return ((0, n, 0, n),)
        b = (((3, 4), (1, 2), 0), ((9, 7), (1, 2), 0), ((1, 2), (1, 2), 0))
        res = self.go(score, [self.A, b], budget=0)
        self.assertEqual((res["stop"], res["battles"], res["start_battles"]), ("budget", 0, 6))
        self.assertEqual([t[0] for t in res["best"]["teams"]], [(1, 2), (9, 7), (5, 6)])
        self.assertEqual(res["accepted"][0]["move"], "recombine: fields 2")

    def test_a_start_that_fails_on_a_field_gives_its_other_teams(self):
        score, usable = world(3)
        bad = self.B[1]
        res = self.go(lambda f, t: None if t == bad else score(f, t), [self.B, self.A])
        self.assertEqual((res["failed_starts"], res["stop"]), (1, "converged"))
        with self.assertRaisesRegex(ValueError, "field 2"):
            self.go(lambda f, t: None if f == 1 else score(f, t), [self.A, self.B])

    def test_a_shared_team_is_scored_once(self):
        b = (self.A[0], *(((h, h + 1), (1, 2), 0) for h in (6, 8)))
        self.assertEqual(self.go(world(1)[0], [self.A, b, self.A], budget=0)["start_battles"], 5)

    def test_a_restart_repeats_no_start_and_no_optimum(self):
        for seed in range(6):
            with unittest.mock.patch.object(ts, "improve", side_effect=ts.improve) as improve:
                res = self.go(world(seed)[0], [self.A, self.B], patience=4)
            begun = [c.args[0] for c in improve.call_args_list if len(c.args[0]) == 3]
            units = [tuple((frozenset(t[0]), t[2]) for t in x) for x in begun]
            self.assertEqual(len(units), len(set(units)))
            self.assertEqual(len(begun), len(res["optima"]))
            self.assertGreater(res["restarts"], 0)
            self.assertEqual(sum(a["move"].startswith("restart ") for a in res["accepted"]), res["restarts"])
            for args in improve.call_args_list:                            # every bench is what the climb does not hold
                held = [h for t in args.args[0] for h in t[0]]
                self.assertEqual(sorted(held + list(args.args[1])), list(range(1, 10)))

    def test_patience_0_does_not_restart(self):
        res = self.go(world(2)[0], patience=0)
        self.assertEqual((res["restarts"], res["stop"]), (0, "converged"))

    def test_a_stop_before_and_after_the_starts_are_scored(self):
        with self.assertRaisesRegex(ValueError, "interrupted before"):
            self.go(world(1)[0], should_stop=lambda: True)
        score = world(1)[0]
        for after in (3, 4, 30, 90):
            n = [0]

            def stop():
                n[0] += 1
                return n[0] > after
            res = ts.converge([self.A], range(1, 10), (), self.FREE, {}, score, allow_all, ts.best_reach(1), ts.best_rank(1),
                              10000, 1, should_stop=stop)
            self.assertEqual(res["stop"], "interrupted")
            self.assertLessEqual(total(res["best"]), sum(score(f, t)[0][3] for f, t in enumerate(self.A)))

        def ctrl_c(f, team, calls=[0]):
            calls[0] += 1
            if calls[0] > 40:
                raise KeyboardInterrupt
            return score(f, team)
        res = ts.converge([self.A], range(1, 10), (), self.FREE, {}, ctrl_c, allow_all, ts.best_reach(1), ts.best_rank(1), 10000, 1)
        self.assertEqual(res["stop"], "interrupted")

    def test_a_small_budget_is_kept_and_reported(self):
        for budget in (1, 7, 20, 60, 100):
            self.assertEqual(self.go(world(4)[0], [self.A, self.B], budget=budget, cost=3)["stop"], "budget")

    def test_the_field_phase_uses_the_real_field_numbers(self):
        """The hint names the pairs that are played, and each field has its own free squares and allowed heroes."""
        free, hints = ((1, 2), (3, 4), (5, 6)), []
        start = (((1, 2), (1, 2), 0), ((3, 4), (3, 4), 0), ((5, 6), (5, 6), 0))
        score = world(5)[0]
        self.go(score, [start], free=free, allowed=lambda f, h: (f, h) != (1, 9), ahead=hints.append)
        self.assertEqual({f for f, _ in self.seen}, {0, 1, 2})
        for f, team in [p for h in hints for p in h] + self.seen:
            self.assertEqual(sorted(team[1]), list(free[f]))
            self.assertFalse(f == 1 and 9 in team[0])
        self.assertLessEqual(set(self.seen), {p for h in hints for p in h})
        got = self.go(score, [start], free=free, allowed=lambda f, h: (f, h) != (1, 9))
        self.assertEqual(got, self.go(score, [start], free=free, allowed=lambda f, h: (f, h) != (1, 9), ahead=hints.append))

    def test_artifacts_go_to_one_field_each(self):
        def score(f, team, base=world(6)[0]):
            r = base(f, team)[0][3] - 50 * (team[2] == 70) - 20 * (team[2] == 71)
            return ((0, r, 0, r),)
        res = self.go(score, artifacts=(70, 71))
        self.assertEqual(sorted(t[2] for t in res["best"]["teams"]), [0, 70, 71])

    def test_one_field_climbs_its_starts(self):
        """No recombination: the starts in order until `patience` of them bring nothing, or none is left."""
        score = world(7)[0]
        starts = [(((a, a + 1), (1, 2), 0),) for a in range(1, 9)]
        for patience, most in ((0, 0), (1, 7), (3, 7), (50, 7)):
            res = self.go(score, starts, free=((1, 2),), patience=patience)
            self.assertEqual(res["stop"], "converged")
            self.assertLessEqual(res["restarts"], most)
        self.assertEqual(res["restarts"], 7)
        self.assertEqual(total(res["best"]), min(score(0, (p, (1, 2), 0))[0][3] for p in itertools.combinations(range(1, 10), 2)))
        self.assertEqual(self.go(score, starts, free=((1, 2),), budget=3)["stop"], "budget")

    # ---- scores of an older account state ----

    def stale_world(self):
        score, _ = world(8)
        old = {(f, (p, (1, 2), 0)): ((0, 1, 0, 1),) for f in range(3) for p in itertools.combinations(range(1, 10), 2)}
        return score, old

    def test_an_optimistic_old_score_falls_behind_when_scored_anew(self):
        score, _ = self.stale_world()
        old = {(0, ((8, 9), (1, 2), 0)): ((0, 1, 0, 1),)}
        slow = lambda f, t: ((0, 5000, 0, 5000),) if t[0] == (8, 9) else score(f, t)
        res = self.go(slow, stale=old)
        self.assertEqual((res["freshened"], res["freshened_changed"], res["stop"]), (1, 1, "converged"))
        self.assertNotIn((8, 9), [t[0] for t in res["best"]["teams"]])
        same = {(0, ((8, 9), (1, 2), 0)): score(0, ((8, 9), (1, 2), 0))}
        self.assertEqual(self.go(score, stale=same)["freshened_changed"], 0)

    def test_a_team_in_both_uses_the_score_of_this_run(self):
        score, old = self.stale_world()
        res = self.go(score, cache={k: score(*k) for k in old}, stale=old, budget=0)
        self.assertEqual((len(self.seen), res["freshened"]), (0, 0))
        # and a start and every move of a full library cost nothing
        res = self.go(score, cache={k: score(*k) for k in old}, kinds=("swap", "bench"))
        self.assertLessEqual(len({(f, t) for f, t in self.seen if t[0][0] < t[0][1]}), 0)

    def test_an_old_team_that_fails_now_is_dropped(self):
        score, _ = self.stale_world()
        bad = (0, ((8, 9), (1, 2), 0))
        res = self.go(lambda f, t: None if (f, t) == bad else score(f, t), stale={bad: ((0, 1, 0, 1),)}, kinds=("squares",))
        self.assertEqual((res["failed"], res["stop"]), (1, "converged"))
        self.assertNotIn((8, 9), [t[0] for t in res["best"]["teams"]])

    def test_the_budget_ends_while_old_teams_are_scored(self):
        score, old = self.stale_world()
        for budget in range(1, 12):
            res = self.go(score, stale=old, budget=budget, field_budget=0)
            self.assertEqual((res["stop"], res["battles"]), ("budget", budget))

    def test_only_old_teams_and_one_start_end(self):
        score, old = self.stale_world()
        res = self.go(score, stale=old)
        self.assertEqual(res["stop"], "converged")
        self.assertGreater(res["freshened"], 0)
        res = self.go(score, [self.A[:1]], free=((1, 2),), stale={k: v for k, v in old.items() if k[0] == 0})
        self.assertEqual(res["stop"], "converged")

    def test_a_library_team_that_breaks_a_rule_is_left_out(self):
        score, _ = self.stale_world()
        old = {(0, ((8, 99), (1, 2), 0)): 0, (0, ((8, 9), (1, 7), 0)): 0, (1, ((8, 9), (1, 2), 70)): 0, (1, ((8, 9), (1, 2), 0)): 0}
        old = dict.fromkeys(old, ((0, 1, 0, 1),))
        res = self.go(score, stale=old, cache=old, allowed=lambda f, h: (f, h) != (1, 9))
        self.assertEqual((res["unusable"], res["freshened"]), (8, 0))

    def test_bad_starts_raise(self):
        for starts in ([], [self.A[:2]], [(self.A[0], self.A[0], self.A[2])], [(((1, 99), (1, 2), 0), *self.A[1:])],
                       [(((1, 2), (1, 2), 70), *self.A[1:])]):
            with self.assertRaises(ValueError):
                ts.converge(starts, range(1, 10), (), self.FREE, {}, world(1)[0], allow_all, ts.best_reach(1), ts.best_rank(1), 10, 1)

    def test_twice_is_equal(self):
        self.assertEqual(self.go(world(9)[0], [self.A, self.B]), self.go(world(9)[0], [self.A, self.B]))


if __name__ == "__main__":
    unittest.main()
