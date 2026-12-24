"""Tests of gamelab.learn.order with made-up heroes and a fake cache (no engine, no game data)."""

import copy
import inspect
import itertools
import math
import unittest

from gamelab.learn import order as order_mod
from gamelab.learn.order import MoveOrder
from tools import team_split

HERO_VALUE = {1: 0.0, 2: 1.0, 3: 5.0, 4: 2.0, 5: -3.0, 6: 0.5}


def team(heroes, art=0):
    return (tuple(heroes), (1,) * len(heroes), art)


def cand(nt, changed, text="m", kind="bench"):
    return (f"{kind} {text}", tuple(nt), (), (), tuple(changed))


def cache_of(field, teams, f=lambda t: sum(HERO_VALUE[h] for h in t[0])):
    return {(field, t): f(t) for t in teams}


def many_teams():
    out = []
    for a in (1, 2, 3, 4):
        for b in (2, 5, 6):
            for c in (1, 4, 6):
                if len({a, b, c}) == 3:
                    out.append(team((a, b, c)))
    return out


class OrderTests(unittest.TestCase):
    def test_empty_candidates(self):
        self.assertEqual(MoveOrder(float).order([], (team((1, 2)),), {}), [])

    def test_below_min_obs_same_list(self):
        cur = (team((1, 2)), team((4, 6)))
        cands = [cand((team((3, 2)), cur[1]), (0,), "a"), cand((cur[0], team((5, 6))), (1,), "b"),
                 cand((team((6, 2)), cur[1]), (0,), "c")]
        cache = cache_of(0, [cur[0], team((2, 3))])
        self.assertEqual(MoveOrder(float, min_obs=8).order(cands, cur, cache), cands)

    def test_model_puts_good_hero_first(self):
        cur = (team((1, 2, 6)),)
        cache = cache_of(0, many_teams())
        cache[(0, cur[0])] = sum(HERO_VALUE[h] for h in cur[0][0])
        cands = [cand((team((5, 2, 6)),), (0,), "bad"), cand((team((1, 2, 4)),), (0,), "mid"),
                 cand((team((3, 2, 6)),), (0,), "good")]
        cache = {k: v for k, v in cache.items() if k[1] not in [c[1][0] for c in cands]}
        out = MoveOrder(float, lam=0.01).order(cands, cur, cache)
        self.assertEqual([c[0].split()[1] for c in out], ["good", "mid", "bad"])

    def test_cached_none_goes_last(self):
        cur = (team((1, 2)),)
        c1, c2, c3 = (cand((team((3, 2)),), (0,), "none"), cand((team((4, 2)),), (0,), "x"),
                      cand((team((6, 2)),), (0,), "y"))
        cache = {(0, team((3, 2))): None}
        out = MoveOrder(float).order([c1, c2, c3], cur, cache)
        self.assertEqual([c[0].split()[1] for c in out], ["x", "y", "none"])

    def test_two_field_swap_sums_both_fields(self):
        cur = (team((1, 2, 6)), team((1, 2, 6)))
        cache = {}
        for f in (0, 1):
            cache.update(cache_of(f, many_teams()))
        for f in (0, 1):
            cache[(f, cur[f])] = sum(HERO_VALUE[h] for h in cur[f][0])
        one = cand((team((5, 2, 6)), cur[1]), (0,), "one")
        two = cand((team((3, 2, 6)), team((3, 2, 6))), (0, 1), "two")
        three = cand((team((3, 2, 6)), cur[1]), (0,), "three")
        for c in (one, two, three):
            for f in c[4]:
                cache.pop((f, c[1][f]), None)
        out = MoveOrder(float, lam=0.01).order([one, three, two], cur, cache)
        self.assertEqual([c[0].split()[1] for c in out], ["two", "three", "one"])

    def test_hero_moves_sort_inside_their_kind_and_square_moves_keep_their_place(self):
        cur = (team((1, 2, 6)),)
        cache = cache_of(0, many_teams())
        sq1 = cand(((cur[0][0], (2, 1, 3), 0),), (0,), "sq1", "squares")
        sq2 = cand(((cur[0][0], (3, 1, 2), 0),), (0,), "sq2", "squares")
        worse = cand((team((5, 2, 6)),), (0,), "worse")
        better = cand((team((3, 2, 6)),), (0,), "better")
        cache = {k: v for k, v in cache.items() if k[1] not in (worse[1][0], better[1][0], sq1[1][0], sq2[1][0])}
        out = MoveOrder(float, lam=0.01).order([worse, better, sq1, sq2], cur, cache)
        self.assertEqual([c[0].split()[1] for c in out], ["better", "worse", "sq1", "sq2"])

    def test_square_moves_keep_their_order_when_the_current_teams_are_off_the_model(self):
        # field 2's current team scores far above what its heroes predict: that residual must not reorder squares
        cur = (team((1, 2, 6)), team((1, 2, 6)))
        cache = {}
        for f in (0, 1):
            cache.update(cache_of(f, many_teams()))
        cache[(0, cur[0])], cache[(1, cur[1])] = -20.0, 40.0
        moved = (cur[0][0], (2, 1, 3), 0)
        cands = [cand((moved, cur[1]), (0,), "f1", "squares"), cand((cur[0], moved), (1,), "f2", "squares"),
                 cand((moved, moved), (0, 1), "both", "squares")]
        out = MoveOrder(float).order(cands, cur, cache)
        self.assertEqual([c[0].split()[1] for c in out], ["f1", "f2", "both"])

    def test_default_kinds_try_every_hero_move_before_a_square_move(self):
        # both current teams score far above what their heroes predict, so no hero move beats the measured score
        free = (tuple(range(1, 14)),) * 2
        cur = (team((1, 2, 6)), team((4, 5, 6)))
        cache = {}
        for f in (0, 1):
            cache.update(cache_of(f, many_teams()))
            cache[(f, cur[f])] = 100.0
        cands = list(team_split.moves(cur, (3,), (7,), free, {}, lambda f, h: True, team_split.KINDS))
        out = MoveOrder(float).order(cands, cur, cache)
        kinds = [c[0].split()[0] for c in out]
        self.assertEqual([k for k, _ in itertools.groupby(kinds)], list(team_split.KINDS))
        squares = [c for c in cands if c[0].startswith("squares")]
        self.assertEqual(out[-len(squares):], squares)

    def test_default_kinds_reach_a_planted_best_in_no_more_lookups_than_fixed(self):
        heroes = range(1, 11)
        w = {h: 0.3 * ((h * 7) % 11) for h in heroes}
        worst = sorted(heroes, key=lambda h: w[h])
        start = tuple(sorted(worst[:5]))

        def damage(hs):
            return round(100 * math.exp(sum(w[h] for h in hs)))

        def lookups(order):
            r = team_split.improve(((start, (1, 2, 3, 4, 5), 0),), [h for h in worst if h not in start], (901, 902),
                                   [tuple(range(1, 14))], {}, lambda f, t: damage(t[0]), lambda f, h: True,
                                   lambda s: s[0], lambda s: s[0], 10 ** 9, 1, order=order)
            top = max(damage(t) for t in itertools.combinations(heroes, 5))
            return next(i + 1 for i, (_, _, s) in enumerate(r["evaluated"]) if s >= top)

        fixed = lookups(None)
        model = lookups(MoveOrder(lambda s: math.log(max(s, 1))).order)
        self.assertLessEqual(model, fixed)

    def test_passes_counts_only_passes_with_a_fitted_model(self):
        m = MoveOrder(float)
        m.order([], (team((1, 2)),), {(0, team((1, 2))): 1.0})
        self.assertEqual(m.info()["passes"], 0)
        m.order([], (team((1, 2, 6)),), cache_of(0, many_teams()))
        self.assertEqual(m.info()["passes"], 1)

    def test_artifact_is_a_feature(self):
        cur = (team((1, 2, 6)),)
        arts = {0: 0.0, 7: 4.0, 8: -4.0}
        cache = {}
        for i, t in enumerate(many_teams()):
            a = (0, 7, 8)[i % 3]
            tt = team(t[0], a)
            cache[(0, tt)] = sum(HERO_VALUE[h] for h in t[0]) + arts[a]
        cache[(0, cur[0])] = sum(HERO_VALUE[h] for h in cur[0][0])
        hi = cand((team((1, 2, 6), 7),), (0,), "hi")
        lo = cand((team((1, 2, 6), 8),), (0,), "lo")
        cache.pop((0, hi[1][0]), None)
        cache.pop((0, lo[1][0]), None)
        out = MoveOrder(float, lam=0.01).order([lo, hi], cur, cache)
        self.assertEqual([c[0].split()[1] for c in out], ["hi", "lo"])

    def test_non_finite_value_raises(self):
        cur = (team((1, 2)),)
        for bad in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                MoveOrder(lambda s: bad).order([cand((team((3, 2)),), (0,))], cur, {(0, cur[0]): 1.0})

    def test_no_mutation_and_deterministic(self):
        cur = (team((1, 2, 6)),)
        cache = cache_of(0, many_teams())
        cands = [cand((team((5, 2, 6)),), (0,), "a"), cand((team((3, 2, 6)),), (0,), "b")]
        c0, k0 = copy.deepcopy(cands), copy.deepcopy(cache)
        a = MoveOrder(float).order(cands, cur, cache)
        b = MoveOrder(float).order(cands, cur, cache)
        self.assertEqual(cands, c0)
        self.assertEqual(cache, k0)
        self.assertEqual(a, b)

    def test_source_has_no_random_or_set_iteration(self):
        src = inspect.getsource(order_mod)
        self.assertNotIn("import random", src)
        self.assertNotIn("set(", src)
        self.assertNotIn("{h for", src)

    def test_info(self):
        m = MoveOrder(float)
        m.order([], (team((1, 2)),), cache_of(0, many_teams()))
        self.assertEqual(m.info()["observed"], [[0, len(many_teams())]])


if __name__ == "__main__":
    unittest.main()
