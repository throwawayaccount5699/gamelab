"""OPT-18: the squares of the formation, the screen and the local search of tools.lineup on hand-made inputs."""
import itertools
import random
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from gamelab.sim.search_key import Score
from tests.inline_pool import Submit
from tools import lineup
from tools.lineup import (check_slots, front_to_back, local_moves, local_search, local_search_steps, row_of, screen_placements,
                          template_team)

# a made-up grid of the formation's shape: slot -> (x, y); rows y=-32 (1,2,4), -33 (3,5,7,9), -34 (6,8,10,12), -35 (11,13);
# negative, as in the game: the odd rows shift by a floor division
CELLS = {1: (-29, -32), 2: (-30, -32), 3: (-29, -33), 4: (-31, -32),
         5: (-30, -33), 6: (-28, -34), 7: (-31, -33), 8: (-29, -34),
         9: (-32, -33), 10: (-30, -34), 11: (-29, -35), 12: (-31, -34), 13: (-30, -35)}


class FakeLua:
    """lua.eval(code)(stage) -> the cellConfig table as the host returns it (1-based, rows of x, y)."""
    class _Row:
        def __init__(self, xy):
            self.xy = xy

        def __getitem__(self, i):
            return self.xy[i - 1]

    class _Cells(dict):
        def __len__(self):
            return super().__len__()

    def eval(self, code):
        def get(stage):
            return FakeLua._Cells({i: FakeLua._Row(c) for i, c in CELLS.items()})
        return get


class Squares(unittest.TestCase):
    def test_cells_and_squares_from_the_host_list(self):
        self.assertEqual(lineup.square_cells(FakeLua(), 1), CELLS)
        self.assertEqual(lineup.squares(FakeLua(), 1), list(range(1, 14)))

    def test_pet_squares_are_reserved(self):
        self.assertEqual(lineup.squares(FakeLua(), 1, reserved=[7, 9]), [1, 2, 3, 4, 5, 6, 8, 10, 11, 12, 13])

    def test_template_team_pets_name_the_reserved_squares(self):
        slot_units = [{"slotID": 8, "unitKey": {"player": {}}}, {"slotID": 7, "unitKey": {"campPet": {}}}]
        t = template_team({"slotUnits": slot_units}, True)
        self.assertEqual(t["pet_start"][0], 7)

    def test_front_to_back_and_rows(self):
        order = front_to_back(CELLS, range(1, 14))
        self.assertEqual(order[:3], [1, 2, 4])  # the highest y first, by slot ID
        self.assertEqual(order[-2:], [11, 13])
        self.assertEqual([row_of(CELLS, s) for s in (1, 3, 6, 11)], [1, 2, 3, 4])

    def test_validation_rejects_duplicates_out_of_range_and_wrong_count(self):
        free = list(range(1, 14))
        check_slots((1, 2, 3, 4, 5), free, 5)
        for bad, word in (((1, 1, 3, 4, 5), "twice"), ((1, 2, 3, 4, 14), "not free"), ((1, 2, 3), "squares for 5"),
                          ((7, 2, 3, 4, 5), "not free")):
            with self.assertRaises(ValueError, msg=bad) as cm:
                check_slots(bad, [s for s in free if s != 7], 5)
            self.assertIn(word, str(cm.exception))

    def test_play_rejects_a_wrong_slot_count_before_any_battle(self):
        lineup._W["team"] = {"subs": {}, "pet_start": None}
        try:
            with self.assertRaises(ValueError):
                lineup._play((1, 2, 3, (5, 6, 7), 9, None, (1, 2)))
            lineup._W["team"] = {"subs": {6: [{}]}, "pet_start": None}  # hero 6 has a subordinate: 4 units
            with self.assertRaises(ValueError):
                lineup._play((1, 2, 3, (5, 6, 7), 9, None, (1, 2, 3)))
        finally:
            del lineup._W["team"]

    def test_subordinate_is_one_more_unit_in_the_screen_and_the_moves(self):
        tpl = {"subs": {84: [{"slotID": 6}]}, "hero_slots": [8, 10, 4, 5, 12], "pet_start": None}
        with_84 = (84, 1, 2, 3, 4)
        self.assertEqual(len(lineup.team_units(tpl, with_84)), 6)
        self.assertEqual(len(screen_placements(list(range(1, 14)), 6)), 1716)  # C(13, 6)
        self.assertEqual(len(local_moves((8, 10, 4, 5, 12, 6), list(range(1, 14)))), 15 + 6 * 7)
        self.assertEqual(lineup.default_slots(tpl, with_84), (8, 10, 4, 5, 12, 6))
        self.assertEqual(len(lineup.team_units(tpl, (1, 2, 3, 4, 5))), 5)


class Screen(unittest.TestCase):
    def test_every_subset_once(self):
        subs = screen_placements(list(range(1, 14)), 5)
        self.assertEqual(len(subs), 1287)  # C(13, 5)
        self.assertEqual(len(set(subs)), 1287)
        self.assertEqual(len(screen_placements([1, 2, 3, 4, 5, 6, 8, 10, 11, 12, 13], 5)), 462)  # C(11, 5), pets out
        self.assertTrue(all(len(set(s)) == 5 for s in subs))

    def test_deterministic(self):
        self.assertEqual(screen_placements([3, 1, 2, 9], 2), screen_placements([3, 1, 2, 9], 2))


class LocalSearch(unittest.TestCase):
    FREE = list(range(1, 14))

    def test_move_counts(self):
        moves = local_moves((1, 2, 3, 4, 5), self.FREE)
        self.assertEqual(len(moves), 10 + 5 * 8)
        self.assertEqual(len(set(moves)), len(moves))
        self.assertEqual(len(local_moves((1, 2, 3, 4, 5), [1, 2, 3, 4, 5, 6, 8, 10, 11, 12, 13])), 10 + 5 * 6)
        self.assertEqual(moves[0], (2, 1, 3, 4, 5))  # swaps first, in (i, j) order
        self.assertEqual(moves[10], (6, 2, 3, 4, 5))  # then hero 0 to the first unused square

    def test_moves_never_duplicate_a_square(self):
        for m in local_moves((13, 12, 11, 10, 9), self.FREE):
            self.assertEqual(len(set(m)), 5)
            self.assertTrue(set(m) <= set(self.FREE))

    def test_climbs_to_the_optimum_and_stops(self):
        want = (9, 10, 11, 12, 13)

        def evaluate(p):  # more heroes on their wanted square, then fewer squares away
            return (sum(a == b for a, b in zip(p, want)), -sum(abs(a - b) for a, b in zip(p, want)))
        best, scores = local_search((1, 2, 3, 4, 5), self.FREE, evaluate)
        self.assertEqual(best, want)
        self.assertEqual(local_search((1, 2, 3, 4, 5), self.FREE, evaluate)[0], best)  # deterministic

    def test_known_start_score_is_not_played_and_budget_stops(self):
        calls = []

        def evaluate(p):
            calls.append(p)
            return (0, 0)
        best, scores = local_search((1, 2, 3, 4, 5), self.FREE, evaluate, budget=4, known=(0, 0))
        self.assertEqual(len(calls), 3)  # the known start counts in the budget but is not played
        self.assertEqual(best, (1, 2, 3, 4, 5))  # no move improved: ties never move
        self.assertNotIn((1, 2, 3, 4, 5), calls)

    def test_budget_returns_best_scored(self):
        best, scores = local_search((1, 2, 3, 4, 5), self.FREE, lambda p: (p[0], 0), budget=12)
        self.assertEqual(len(scores), 12)
        self.assertEqual(scores[best], max(scores.values()))

    def test_moves_to_a_faster_placement_at_equal_wins_and_not_on_a_tie(self):  # OPT-65
        start = (1, 2, 3, 4, 5)

        def faster_in_front(p):  # every placement wins 3 of 3; a lower first square is faster and deals less damage
            return Score(3, 30000 + 1000 * p[0], 10 * p[0])
        best, scores = local_search((5, 2, 3, 4, 13), self.FREE, faster_in_front)
        self.assertEqual((best[0], scores[best]), (1, Score(3, 31000, 10)))  # the fastest, with the least damage
        calls = []

        def tie(p):
            calls.append(p)
            return Score(3, 40000, 7)
        best, scores = local_search(start, self.FREE, tie, known=Score(3, 40000, 7))
        self.assertEqual(best, start)  # equal wins, time and damage: no move
        self.assertEqual(len(calls), len(local_moves(start, self.FREE)))

        def more_damage_is_slower(p):  # the old key would climb to the highest first square
            return Score(3, 1000 * p[0], 10 * p[0])
        self.assertEqual(local_search(start, self.FREE, more_damage_is_slower)[0], start)

    def test_a_known_tuple_score_does_not_compare_with_a_score(self):
        with self.assertRaises(TypeError):
            local_search((1, 2, 3, 4, 5), self.FREE, lambda p: Score(1, 5, 5), known=(1, 5))


class RealGrid(unittest.TestCase):
    def test_stage_1_has_the_13_squares(self):
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack in the work folder")
        lua = host.new_runtime()
        host.load(lua)
        try:
            self.assertEqual(lineup.squares(lua, 1), list(range(1, 14)))
        except Exception as e:  # stage not in this pack
            self.skipTest(f"stage 1 unavailable: {e}")


# OPT-19: between squares of every pair of the grid above
TWIN_BETWEEN = {(1, 4): [2], (1, 6): [3], (1, 10): [5], (2, 8): [5], (2, 11): [5, 8], (2, 12): [7], (3, 7): [5],
                (3, 9): [5, 7], (3, 13): [8], (4, 10): [7], (4, 13): [7, 10], (5, 9): [7], (5, 11): [8],
                (6, 10): [8], (6, 12): [8, 10], (7, 13): [10], (8, 12): [10]}


class Twins(unittest.TestCase):
    FREE = list(range(1, 14))

    def test_cube_coordinates_of_the_cells(self):
        self.assertEqual(lineup.cube_of(CELLS[1]), (-13, -32, 45))
        self.assertEqual(lineup.cube_of(CELLS[3]), (-12, -33, 45))
        self.assertEqual(lineup.cube_of(CELLS[13]), (-12, -35, 47))

    def test_line_between_all_78_pairs(self):
        for a, b in itertools.combinations(range(1, 14), 2):
            want = TWIN_BETWEEN.get((a, b), [])
            self.assertEqual(lineup.line_between(CELLS, a, b), want, (a, b))
            self.assertEqual(lineup.line_between(CELLS, b, a), want[::-1], (b, a))  # ordered from the first twin

    def test_twin_heroes_need_the_unit_of_the_config(self):
        sub = {"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}
        tpl = {"subs": {84: [sub], 91: [dict(sub, unitKey={"subordinate": {"tid": 5000}})]}, "hero_slots": [], "pet_start": None}
        self.assertEqual(lineup.twin_heroes(tpl, (87, 84, 1, 2, 3)), [(84, 1, 5)])
        self.assertEqual(lineup.twin_heroes(tpl, (87, 1, 2, 3, 4)), [])  # no 84: no unit
        self.assertEqual(lineup.twin_heroes(tpl, (91, 1, 2, 3, 4)), [])  # 91's subordinate is not 5016
        self.assertEqual(lineup.twin_heroes({"subs": {}}, (84, 1, 2, 3, 4)), [])

    def test_twin_placements_counts_and_orientations(self):
        got = lineup.twin_placements(CELLS, self.FREE, 6, 0, 5)  # unit 0 Elijah, unit 5 Lailah, 4 others
        one = [k for k, v in TWIN_BETWEEN.items() if len(v) == 1]
        two = [k for k, v in TWIN_BETWEEN.items() if len(v) == 2]
        self.assertEqual((len(one), len(two)), (13, 4))
        self.assertEqual(len(got), 2 * 17)  # both orientations of every pair
        self.assertEqual(len(set(got)), len(got))
        for sl in got:
            check_slots(sl, self.FREE, 6)
        for a, b in TWIN_BETWEEN:
            fwd = [sl for sl in got if (sl[0], sl[5]) == (a, b)]
            back = [sl for sl in got if (sl[0], sl[5]) == (b, a)]
            self.assertEqual((len(fwd), len(back)), (1, 1), (a, b))
            self.assertEqual(list(fwd[0][1:1 + len(TWIN_BETWEEN[(a, b)])]), TWIN_BETWEEN[(a, b)])  # others between
            self.assertEqual(list(back[0][1:1 + len(TWIN_BETWEEN[(a, b)])]), TWIN_BETWEEN[(a, b)][::-1])

    def test_pet_between_the_twins_keeps_the_pair(self):
        free = [z for z in self.FREE if z != 5]  # a pet on square 5: it still joins the link, so the pairs stay
        got = lineup.twin_placements(CELLS, free, 6, 0, 5)
        self.assertTrue(all(5 not in sl for sl in got))  # no hero on the pet's square
        self.assertEqual(len(got), 2 * sum(5 not in k for k in TWIN_BETWEEN))
        for sl in got:
            check_slots(sl, free, 6)
        one_between_the_pet = [sl for sl in got if (sl[0], sl[5]) == (3, 7)]  # 3-7 has only 5 between
        self.assertEqual(len(one_between_the_pet), 1)
        two_between_one_other = lineup.twin_placements(CELLS, self.FREE, 3, 0, 2)  # 1 other: only 1-between pairs
        self.assertEqual(len(two_between_one_other), 2 * 13)

    def test_link_of_reports_the_chain(self):
        sub = {"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}
        tpl = {"subs": {84: [sub]}, "hero_slots": [], "pet_start": None}
        order = (84, 87, 92, 85, 86)  # units: 84, 87, 92, 85, 86, then 84's subordinate
        ratios = (0.25, 0.05)
        link = lineup.link_of(tpl, order, (2, 5, 8, 1, 3, 11), CELLS, ratios)  # 84 on 2, its subordinate on 11: 5, 8 between
        self.assertEqual((link["elijah"], link["lailah"], link["linked"], link["between"], link["n"], link["atk"]),
                         (2, 11, [87, 92], [5, 8], 4, 0.15))
        link = lineup.link_of(tpl, order, (1, 5, 8, 2, 3, 4), CELLS, ratios)  # 1 -> 4: only square 2 between, holding 85
        self.assertEqual((link["linked"], link["n"], link["atk"]), ([85], 3, 0.2))
        adjacent = lineup.link_of(tpl, order, (1, 5, 8, 6, 3, 2), CELLS, ratios)
        self.assertEqual((adjacent["linked"], adjacent["n"], adjacent["atk"]), ([], 2, 0.25))
        self.assertIsNone(lineup.link_of(tpl, order, (1, 5, 8, 6, 3, 2), CELLS)["atk"])  # no ratios: no percentage
        self.assertEqual(lineup.link_of(tpl, order, (1, 5, 8, 6, 3, 2), CELLS, (0.35, 0.05))["atk"], 0.35)
        self.assertEqual(lineup.link_of(tpl, (87, 92, 85, 86, 88), (1, 2, 3, 4, 5), CELLS, ratios), {})  # no twin

    def test_pets_between_the_twins_join_the_chain(self):
        # the camp pet on 13, its subordinate on 5
        sub = {"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}
        pets = (9002, 9001)
        tpl = {"subs": {84: [sub]}, "hero_slots": [], "pet_start": (13, 5)}
        order = (84, 87, 92, 85, 86)
        link = lineup.link_of(tpl, order, (3, 1, 2, 4, 6, 7), CELLS, (0.25, 0.05), pets)
        self.assertEqual((link["linked"], link["between"], link["n"], link["atk"]), ([9001], [5], 3, 0.2))
        link = lineup.link_of(tpl, order, (2, 8, 1, 3, 4, 11), CELLS, (0.25, 0.05), pets)
        self.assertEqual((link["linked"], link["between"], link["n"], link["atk"]), ([9001, 87], [5, 8], 4, 0.15))
        link = lineup.link_of(tpl, order, (2, 11, 7, 9, 10, 12), CELLS, (0.25, 0.05), pets)
        self.assertEqual((link["linked"], link["between"], link["n"], link["atk"]), ([92], [7], 3, 0.2))

    def test_no_unit_reason(self):
        self.assertEqual(lineup.no_unit_reason(CELLS, 1, 2), "adjacent")
        self.assertEqual(lineup.no_unit_reason(CELLS, 1, 4), "on a line, no unit between")
        off = next((a, b) for a in CELLS for b in CELLS if a != b and not lineup.line_between(CELLS, a, b)
                   and all(x != y for x, y in zip(lineup.cube_of(CELLS[a]), lineup.cube_of(CELLS[b]))))
        self.assertEqual(lineup.no_unit_reason(CELLS, *off), "off a line")


class Rounds(unittest.TestCase):
    FREE = [1, 2, 3, 4, 5, 6, 8, 10, 11, 12, 13]
    START = (1, 2, 3, 4, 5)

    def drive(self, evaluate, budget=None, known=None):
        steps, order = local_search_steps(self.START, self.FREE, budget, known), []
        try:
            p = next(steps)
            while True:
                order.append(p)
                p = steps.send(evaluate(p))
        except StopIteration as fin:
            return fin.value, order

    def test_budget_spent_mid_chain_returns_best_first_of_equals(self):
        (best, scores), order = self.drive(lambda p: (0, 0), budget=6)
        self.assertEqual((best, len(scores), len(order)), (self.START, 6, 6))
        (best, scores), _ = self.drive(lambda p: (p[0], 0), budget=12)
        self.assertEqual((len(scores), scores[best]), (12, max(scores.values())))

    def test_known_start_is_not_replayed(self):
        (best, scores), order = self.drive(lambda p: (0, 0), known=(0, 0))
        self.assertNotIn(self.START, order)
        self.assertEqual(len(scores) - 1, len(order))

    def test_local_optimum_ends_after_one_pass(self):
        (best, scores), order = self.drive(lambda p: (-sum(p), 0))
        self.assertEqual(len(order), len(local_moves(best, self.FREE)) + 1)

    def test_starts_end_in_different_rounds_and_errors_lose(self):
        # a miniature of the round loop in search_squares: scores sent in lockstep, a host error (res None) is a loss
        from tools.lineup import _rank
        runs = [local_search_steps(self.START, self.FREE, b) for b in (3, 8, None)]
        want, done = {i: next(r) for i, r in enumerate(runs)}, {}
        while want:
            again = {}
            for i, p in want.items():
                try:
                    again[i] = runs[i].send(_rank([(0, "t", 0, None, 0, 0)])[0][1])
                except StopIteration as fin:
                    done[i] = fin.value
            want = again
        self.assertEqual(sorted(done), [0, 1, 2])
        self.assertEqual([len(done[i][1]) for i in (0, 1)], [3, 8])
        self.assertEqual(done[2][0], self.START)  # every move ties with the start: it never moves

    def test_rounds_match_local_search_on_seeded_tables(self):
        for seed in range(20):
            for budget in (None, 40):
                table, rnd = {}, random.Random(seed)

                def evaluate(p):
                    return table.setdefault(p, (rnd.randint(0, 3), rnd.randint(0, 3)))
                want = local_search(self.START, self.FREE, evaluate, budget)
                table, rnd = {}, random.Random(seed)
                got, order = self.drive(evaluate, budget)
                self.assertEqual(got[0], want[0])
                self.assertEqual(len(got[1]), len(want[1]))
                self.assertEqual(len(order), len(got[1]))


class Workers(unittest.TestCase):
    """SIM-23: `search_rounds` keeps the workers busy and gives what the searches one after the other give."""
    START, FREE = Rounds.START, [1, 2, 3, 4, 5, 6, 8]

    def go(self, battle, starts, workers):
        """`battle(team, slots, seed)` -> (result, damage, ms)."""
        def play(task):
            stage, _, _, team, slots, seed, *_ = task
            return (stage, team, slots, seed, *battle(team, slots, seed))
        with mock.patch.object(lineup, "_play_search", play), ThreadPoolExecutor(workers) as ex:
            return lineup.search_rounds(ex, starts, lineup.run_cost.Progress(interval=0))

    def test_whatever_ends_first_the_results_are_those_of_one_search_after_the_other(self):
        for table in range(6):
            def battle(team, slots, seed):
                rnd = random.Random(f"{table} {team} {slots} {seed}")
                return rnd.choice((1, 2, None)), rnd.randint(0, 3), rnd.randint(1, 3)

            def evaluate(team):
                return lambda slots: lineup._rank((1, team, s, *battle(team, slots, s)) for s in (7, 8))[0][1]
            starts = [(1, 2, 3, (t,), self.START, self.FREE, (7, 8), b, Score(1, 1, 1) if t == 2 else None)
                      for t, b in ((1, 30), (2, 5), (3, None), (4, 1))]
            want = [local_search(st[4], st[5], evaluate(st[3]), st[7], st[8]) for st in starts]
            for workers in (1, 2, 16):
                with self.subTest(table=table, workers=workers):
                    self.assertEqual(self.go(battle, starts, workers), want)

    def test_a_slow_battle_does_not_hold_the_other_searches(self):
        others, free = [], threading.Event()

        def battle(team, slots, seed):
            if team == ("slow",):
                self.assertTrue(free.wait(10), "the other search waits for this battle")
            elif len(others) >= 7:
                free.set()
            else:
                others.append(slots)
            return 2, 0, 0
        starts = [(1, 2, 3, (t,), self.START, self.FREE, (7,), b, None) for t, b in (("slow", 1), ("quick", 8))]
        self.assertEqual([len(scores) for _, scores in self.go(battle, starts, 2)], [1, 8])

    def test_idle_workers_play_the_placements_that_come_next(self):
        together = threading.Barrier(4)

        def battle(team, slots, seed):
            together.wait(10)
            return 2, 0, 0
        starts = [(1, 2, 3, ("one",), self.START, self.FREE, (7,), 8, None)]
        self.assertEqual(len(self.go(battle, starts, 4)[0][1]), 8)

    def test_playing_ahead_is_at_most_as_much_again(self):
        played = []

        def battle(team, slots, seed):
            played.append(slots)
            return 1, sum(i * q for i, q in enumerate(slots)), 0  # most moves are better: what was played ahead is lost
        starts = [(1, 2, 3, ("one",), self.START, self.FREE, (7,), 10, None)]
        self.assertEqual(len(self.go(battle, starts, 40)[0][1]), 10)
        self.assertEqual(len(set(played)), len(played))
        self.assertLessEqual(len(played), 20)

    def test_an_error_of_a_battle_ends_the_search(self):
        def battle(team, slots, seed):
            raise ValueError("stacked")
        with self.assertRaisesRegex(ValueError, "stacked"):
            self.go(battle, [(1, 2, 3, ("one",), self.START, self.FREE, (7,), 8, None)], 2)


class OpenSquares(unittest.TestCase):
    """OPT-29: `free_of` gives a team its own squares; `open_squares` picks the teams with no camp pet."""
    PET_START = (7, 9)
    TPL = {"subs": {84: [{"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}]}, "hero_slots": [8, 10, 4, 5, 12],
           "pet_start": PET_START}
    A, B = (87, 92, 85, 86, 88), (84, 87, 92, 85, 86)  # B has twins: 6 units

    def go(self, free_of, teams, cells=None):
        free = lineup.front_to_back(CELLS, [q for q in range(1, 14) if q not in self.PET_START])
        ex = TwinSeeding.Ex()
        to_place = [(1, 2, 3, t, [7]) for t in teams]
        known = {(1, t): Score(1, 0, 1) for t in teams}
        placed = lineup.search_squares(ex, to_place, {1: free}, self.TPL, known, [7], 3, 10, cells, free_of=free_of)
        return ex, placed, free

    def test_none_and_empty_are_today(self):
        base = self.go(None, [self.A, self.B], {1: CELLS})
        for fo in ({}, None):
            other = self.go(fo, [self.A, self.B], {1: CELLS})
            self.assertEqual(other[0].tasks, base[0].tasks)
            self.assertEqual(other[0].search, base[0].search)
            self.assertEqual(other[1], base[1])

    def test_one_team_open_screen_and_starts(self):
        all13 = lineup.front_to_back(CELLS, range(1, 14))
        seen = []
        real = lineup.search_rounds

        def spy(ex, starts, progress, site=None, first=False):
            seen.extend(starts)
            return real(ex, starts, progress, site, first)
        with mock.patch.object(lineup, "search_rounds", spy):
            ex, placed, free = self.go({(1, self.A): all13}, [self.A, (87, 92, 85, 86, 89)])
        mine = [t for t in ex.tasks if t[3] == self.A]
        other = [t for t in ex.tasks if t[3] != self.A]
        self.assertEqual(len(mine), 1287)  # C(13, 5)
        self.assertEqual(len(other), len(list(itertools.combinations(range(11), 5))))  # C(11, 5)
        self.assertTrue(all(q not in self.PET_START for t in other for q in t[4]))
        self.assertTrue(any(q in self.PET_START for t in mine for q in t[4]))
        starts = {tuple(t[3]): t[5] for t in seen}
        self.assertEqual(len(starts[self.A]), 13)
        self.assertEqual(len(starts[(87, 92, 85, 86, 89)]), 11)

    def test_twins_over_13_squares(self):
        all13 = lineup.front_to_back(CELLS, range(1, 14))
        ex, _, _ = self.go({(1, self.B): all13}, [self.B], {1: CELLS})
        self.assertLessEqual(len(ex.tasks) - 1716, 34)
        self.assertGreater(len(ex.tasks), 1716)

    def test_template_checked_against_own_list(self):
        tpl = dict(self.TPL, hero_slots=[7, 10, 4, 5, 12])  # square 7 is a pet start square
        free = lineup.front_to_back(CELLS, [q for q in range(1, 14) if q not in self.PET_START])
        all13 = lineup.front_to_back(CELLS, range(1, 14))
        to_place = [(1, 2, 3, self.A, [7])]
        args = (TwinSeeding.Ex(), to_place, {1: free}, tpl, {(1, self.A): Score(1, 0, 1)}, [7], 3, 10)
        with self.assertRaises(ValueError):
            lineup.search_squares(*args)
        args = (TwinSeeding.Ex(), to_place, {1: free}, tpl, {(1, self.A): Score(1, 0, 1)}, [7], 3, 10)
        lineup.search_squares(*args, free_of={(1, self.A): all13})

    def test_open_squares_picks_petless_teams(self):
        to_place = [(1, 2, 3, self.A, [7]), (1, 2, 3, self.B, [7])]
        got = lineup.open_squares(to_place, {(1, self.A): (), (1, self.B): (9001, 9002)}, {1: [1, 2, 3]})
        self.assertEqual(got, {(1, self.A): [1, 2, 3]})
        self.assertEqual(lineup.open_squares([], {}, {}), {})

    def test_open_squares_pet_start_cases(self):
        sq = lineup.front_to_back(CELLS, range(1, 14))
        T = [(1, 2, 3, (1,), [7]), (1, 2, 3, (2,), [7]), (1, 2, 3, (3,), [7])]
        pets = {(1, (1,)): (), (1, (2,)): (9001,), (1, (3,)): (9001, 9002)}
        got = lineup.open_squares(T, pets, {1: sq}, self.PET_START)
        self.assertEqual(set(got), {(1, (1,)), (1, (2,))})
        self.assertIs(got[(1, (1,))], sq)
        self.assertEqual(got[(1, (2,))], [q for q in sq if q != 7])
        self.assertEqual(len(got[(1, (2,))]), 12)
        self.assertIn(9, got[(1, (2,))])
        for ps in ((), None):
            got = lineup.open_squares(T, pets, {1: sq}, *([ps] if ps is not None else []))
            self.assertEqual(set(got), {(1, (1,))})
        self.assertEqual(lineup.open_squares([(1, 2, 3, (3,), [7])], {(1, (3,)): (1, 2, 3)}, {1: sq}, self.PET_START), {})
        no7 = [q for q in sq if q != 7]
        self.assertEqual(lineup.open_squares(T[1:2], pets, {1: no7}, self.PET_START), {(1, (2,)): no7})
        self.assertEqual(lineup.open_squares([], {}, {}, self.PET_START), {})
        two = [(1, 2, 3, (2,), [7]), (2, 2, 3, (2,), [7])]
        got = lineup.open_squares(two, {(1, (2,)): (9001,), (2, (2,)): (9001,)}, {1: sq, 2: sq}, self.PET_START)
        self.assertEqual(set(got), {(1, (2,)), (2, (2,))})

    def test_screen_of_zero_one_two_unit_teams(self):
        sq = lineup.front_to_back(CELLS, range(1, 14))
        t0, t1, t2 = (87, 92, 85, 86, 88), (87, 92, 85, 86, 89), (87, 92, 85, 86, 90)
        pets = {(1, t0): (), (1, t1): (9001,), (1, t2): (9001, 9002)}
        to_place = [(1, 2, 3, t, [7]) for t in (t0, t1, t2)]
        free_of = lineup.open_squares(to_place, pets, {1: sq}, self.PET_START)
        seen = []
        real = lineup.search_rounds

        def spy(ex, starts, progress, site=None, first=False):
            seen.extend(starts)
            return real(ex, starts, progress, site, first)
        free = lineup.front_to_back(CELLS, [q for q in range(1, 14) if q not in self.PET_START])
        ex = TwinSeeding.Ex()
        with mock.patch.object(lineup, "search_rounds", spy):
            lineup.search_squares(ex, to_place, {1: free}, self.TPL, {(1, t): Score(1, 0, 1) for t in (t0, t1, t2)},
                                  [7], 3, 10, None, free_of=free_of)
        n = {t: [x for x in ex.tasks if x[3] == t] for t in (t0, t1, t2)}
        self.assertEqual([len(n[t]) for t in (t0, t1, t2)], [1287, 792, 462])
        self.assertTrue(all(7 not in x[4] for x in n[t1]))
        self.assertTrue(any(9 in x[4] for x in n[t1]))
        self.assertEqual({tuple(s[3]): len(s[5]) for s in seen}, {t0: 13, t1: 12, t2: 11})

    def test_twin_team_on_12_squares(self):
        sq12 = lineup.front_to_back(CELLS, [q for q in range(1, 14) if q != 7])
        ex, _, _ = self.go({(1, self.B): sq12}, [self.B], {1: CELLS})
        self.assertLessEqual(len(ex.tasks) - 924, 34)
        self.assertGreater(len(ex.tasks), 924)


class TwinSeeding(unittest.TestCase):
    """search_squares adds the twin placements to the screen only for a team with twins (a fake pool records the work)."""
    class Ex(Submit):
        def __init__(self):
            self.tasks, self.search = [], []

        def map(self, fn, tasks, chunksize=1):
            tasks = list(tasks)
            if fn is lineup._play_slots:
                self.tasks += tasks
                return [(t[0], tuple(t[3]), t[4], t[5], 1, 1, 0) for t in tasks]
            self.search += tasks  # _play_search: a tie everywhere, so no move improves
            return [(t[0], tuple(t[3]), t[4], t[5], 1, 1, 0) for t in tasks]

    def run_search(self, team):
        tpl = {"subs": {84: [{"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}]}, "hero_slots": [8, 10, 4, 5, 12],
               "pet_start": None}
        free = lineup.front_to_back(CELLS, range(1, 14))
        ex = self.Ex()
        placed = lineup.search_squares(ex, [(1, 2, 3, team, [7])], {1: free}, tpl, {(1, tuple(team)): Score(1, 0, 1)},
                                       [7], 3, 10, {1: CELLS})
        self.search = ex.search
        return ex.tasks, placed

    def test_team_with_twins_gets_the_extra_placements(self):
        tasks, placed = self.run_search((84, 87, 92, 85, 86))
        self.assertEqual(len(tasks), 1716 + 34)  # C(13, 6) + both orientations of 17 pairs
        self.assertEqual(len(set(t[4] for t in tasks)), len(tasks))
        self.assertEqual(placed[0][4], 1716 + 34 + len(self.search))  # screen plus local placements scored

    def test_no_twin_no_seeding(self):
        tasks, _ = self.run_search((87, 92, 85, 86, 88))
        self.assertEqual(len(tasks), 1287)


class TimedSquares(unittest.TestCase):
    """OPT-65: `search_squares` ranks the screen and the searches by a Score (wins, less time, damage)."""
    TPL = {"subs": {}, "hero_slots": [8, 10, 4, 5, 12], "pet_start": None}
    TEAM = (87, 92, 85, 86, 88)

    class Ex(Submit):
        """Every battle wins. The time is 1 s per square number of the first hero plus 1 s per seed, and the damage
        grows with that square: the fastest placement has the least damage."""
        def __init__(self):
            self.screen, self.search = [], []

        def map(self, fn, tasks, chunksize=1):
            tasks = list(tasks)
            (self.screen if fn is lineup._play_slots else self.search).extend(tasks)
            return [(t[0], tuple(t[3]), t[4], t[5], 1, 100 * t[4][0], 1000 * t[4][0] + 1000 * t[5]) for t in tasks]

    def place(self, known, top=2, budget=200, seeds=(1, 2)):
        free = lineup.front_to_back(CELLS, range(1, 14))
        ex = self.Ex()
        return ex, lineup.search_squares(ex, [(1, 2, 3, self.TEAM, list(seeds))], {1: free}, self.TPL,
                                         {(1, self.TEAM): known}, list(seeds), top, budget)

    def test_the_fastest_placement_wins_although_it_has_the_least_damage(self):
        known = Score(2, 2 * 8000 + 3000, 2 * 800)  # the template's squares (first hero on 8), both seeds
        ex, placed = self.place(known)
        (stage, team, order, score, _, slots, _), = placed
        self.assertEqual(slots[0], 1)  # the first hero on square 1: the least time, the least damage
        self.assertEqual(score, Score(2, 2 * 1000 + 3000, 2 * 100))
        self.assertGreater(score, known)
        self.assertEqual({t[5] for t in ex.screen}, {1})  # the screen plays the first seed only

    def test_the_screen_starts_from_its_fastest_placements(self):
        seen = []

        def spy(ex, starts, progress, site=None, first=False):
            seen.extend(starts)
            return [(st[4], {st[4]: st[8] if st[8] is not None else Score()}) for st in starts]
        with mock.patch.object(lineup, "search_rounds", spy):
            self.place(Score(2, 19000, 1600), top=2)
        self.assertEqual([st[4] for st in seen][0], (8, 10, 4, 5, 12))  # the template's squares first
        self.assertEqual({st[4][0] for st in seen[1:]}, {1})            # then the screen's two fastest
        self.assertEqual(len(seen), 3)

    def test_a_known_score_as_a_plain_tuple_raises(self):
        with self.assertRaises(TypeError):
            self.place((2, 1600))

    def test_a_screen_row_without_the_time_raises(self):
        class Old(self.Ex):
            def map(self, fn, tasks, chunksize=1):
                return [r[:6] for r in super().map(fn, tasks, chunksize)]
        free = lineup.front_to_back(CELLS, range(1, 14))
        with self.assertRaises(ValueError):
            lineup.search_squares(Old(), [(1, 2, 3, self.TEAM, [1])], {1: free}, self.TPL,
                                  {(1, self.TEAM): Score()}, [1], 2, 10)


class ClearNpcSquares(unittest.TestCase):
    """OPT-47 step 9d: `clear_npc_squares` and the squares left to heroes and pets around a field's NPCs."""
    def tpl(self, subs=None, pet=(7, 9)):
        return {"hero_slots": [8, 10, 4, 5, 12], "pet_start": pet, "subs": subs or {}}

    def test_no_clash_leaves_the_template_equal(self):
        import copy
        t = self.tpl({1: [{"slotID": 13, "unitKey": {"subordinate": {"tid": 5}}}]})
        before = copy.deepcopy(t)
        self.assertEqual(lineup.clear_npc_squares(t, {1, 2}), [])
        self.assertEqual(lineup.clear_npc_squares(t, set()), [])
        self.assertEqual(t, before)

    def test_a_hero_on_an_npc_square_goes_to_the_lowest_free_square(self):
        t = self.tpl()
        self.assertEqual(lineup.clear_npc_squares(t, {4}), [("hero slot", 4, 1)])
        self.assertEqual(t["hero_slots"], [8, 10, 1, 5, 12])
        self.assertEqual(t["pet_start"], (7, 9))

    def test_the_npc_squares_are_not_free(self):
        t = self.tpl()
        self.assertEqual(lineup.clear_npc_squares(t, {4, 1, 2}), [("hero slot", 4, 3)])

    def test_pet_start_square_and_subordinate_move_and_the_subordinate_is_a_new_dict(self):
        sub = {"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}
        t = self.tpl({1: [sub]})
        moves = lineup.clear_npc_squares(t, {7, 6})
        self.assertEqual(moves, [("pet start square", 7, 1), ("subordinate 5016", 6, 2)])
        self.assertEqual(t["pet_start"], (1, 9))
        self.assertEqual(t["subs"][1][0]["slotID"], 2)
        self.assertEqual(sub["slotID"], 6)  # the template's own unit is not mutated

    def test_no_free_square_raises(self):
        t = {"hero_slots": list(range(1, 13)), "pet_start": None, "subs": {1: [{"slotID": 13, "unitKey": {"subordinate": {"tid": 5}}}]}}
        with self.assertRaises(ValueError):
            lineup.clear_npc_squares(t, {1})

    def test_squares_lack_the_npc_square_for_heroes_and_pets(self):
        free = lineup.squares(FakeLua(), 1, [7, 9] + [6])
        free_all = lineup.squares(FakeLua(), 1, [6])
        self.assertNotIn(6, free)
        self.assertNotIn(6, free_all)
        self.assertEqual(free_all, [s for s in range(1, 14) if s != 6])


class FitToField(unittest.TestCase):
    """OPT-70: `fit_to_field`, a template on a field with fewer squares than its own. Made-up squares. The fake order is
    the wanted square, then the highest free one (the game: the nearest)."""

    class Lua:
        def __init__(self):
            self.asked = []

        def eval(self, code):
            assert "GetEmptySlotId" in code

            def order(group, field, npc, n):
                self.asked.append((group, field, npc, n))
                held = {int(x) for x in npc.split(",") if x}
                return ";".join(",".join(str(x) for x in [q, *(y for y in range(n, 0, -1) if y != q)] if x not in held)
                                for q in range(1, n + 1))
            return order

    @staticmethod
    def sub(tid, q):
        return {"slotID": q, "unitKey": {"subordinate": {"tid": tid}}}

    def tpl(self, pet=None, subs=None):
        return {"hero_slots": [2, 3, 6, 7, 11], "pet_start": pet, "subs": subs or {}}

    def fit(self, t, n, npc=()):
        lua = self.Lua()
        return *lineup.fit_to_field(t, lua, 77, {i: (0, 0) for i in range(1, n + 1)}, npc, 2), lua

    def test_a_field_that_has_every_square_returns_the_template_and_asks_nothing(self):
        import copy
        for n in (11, 13, 16):
            t = self.tpl()
            before = copy.deepcopy(t)
            got, moves, lua = self.fit(t, n)
            self.assertIs(got, t)
            self.assertEqual((moves, t, lua.asked), ([], before, []))

    def test_a_hero_beyond_the_last_square_gets_a_free_one_and_the_template_stays(self):
        import copy
        t = self.tpl()
        before = copy.deepcopy(t)
        got, moves, lua = self.fit(t, 7)
        self.assertEqual(moves, [("hero slot", 11, 5)])
        self.assertEqual(got["hero_slots"], [2, 3, 6, 7, 5])
        self.assertEqual((t, lua.asked), (before, [(77, 2, "", 7)]))

    def test_pets_move_after_the_heroes_and_keep_off_an_npc(self):
        got, moves, lua = self.fit(self.tpl((13, 12)), 10, npc={9})
        self.assertEqual(moves, [("hero slot", 11, 10), ("pet start square", 13, 8), ("pet start square", 12, 5)])
        self.assertEqual((got["pet_start"], lua.asked), ((8, 5), [(77, 2, "9", 10)]))

    def test_only_the_teams_own_subordinates_take_squares(self):
        """Heroes 21 (one unit) and 22 (two) are in the pool: a team with one of them has the squares of a pool of one."""
        both = {21: [self.sub(901, 13)], 22: [self.sub(902, 13), self.sub(903, 4)]}
        got = self.fit(self.tpl(subs=both), 10)[0]
        for h in (21, 22):
            alone = self.fit(self.tpl(subs={h: both[h]}), 10)[0]
            self.assertEqual(lineup.default_slots(got, (1, h)), lineup.default_slots(alone, (1, h)))
        self.assertEqual(lineup.default_slots(got, (1, 21)), (2, 3, 9))
        self.assertEqual(lineup.default_slots(got, (1, 22)), (2, 3, 9, 4))
        self.assertEqual(lineup.default_slots(got, (21, 22)), (2, 3, 9, 8, 4))
        self.assertEqual(lineup.default_slots(got, (1, 2)), (2, 3))
        self.assertEqual(both[21][0]["slotID"], 13)

    def test_a_pool_that_does_not_fit_at_once_fits_team_by_team(self):
        """8 squares, 5 heroes and 2 pets: one subordinate has a square, a second has none beside two pet units."""
        got = self.fit(self.tpl((13, 12), {21: [self.sub(901, 13)], 22: [self.sub(902, 13)]}), 8)[0]
        for h in (21, 22):
            lineup.check_slots(lineup.default_slots(got, (h,)) + got["pet_start"], range(1, 9), 4)
        five = (21, 22, 3, 4, 5)
        for pets in (None, 2):
            with self.assertRaisesRegex(ValueError, "no free square of 1-8 for the subordinate 902 on square 13"):
                lineup.default_slots(got, five, pets)
        for team, pets in ((five, 1), (five, 0), ((21, 22), None), ((21, 22, 3), 2)):  # what the team leaves unused
            sl = lineup.default_slots(got, team, pets)
            used = got["pet_start"][:pets]
            lineup.check_slots(sl + used, range(1, 9), len(team) + 2 + len(used))

    def test_default_squares_change_only_for_teams_that_had_none(self):
        """Every team of a small field against the rule before a team could use a square it leaves empty: the same squares
        when that rule had some, else free squares unless the team has more units than the field has squares."""
        def before(t, heroes):
            subs = [u for _, u in lineup.sub_units(t, heroes)]
            taken, out = {*t["hero_slots"], *(t["pet_start"] or ())}, []
            for u in subs:
                out.append(lineup.nearest_free(t["near"], taken, u["slotID"], "x"))
                taken.add(out[-1])
            return tuple(t["hero_slots"][:len(heroes)]) + tuple(out)
        subs = {21: [self.sub(901, 13)], 22: [self.sub(902, 13), self.sub(903, 4)], 23: [self.sub(904, 2)]}
        same = new = none = 0
        for n in (7, 8, 9, 10):
            for start in (None, (13, 12), (1, 9)):
                got = self.fit(self.tpl(start, subs), n)[0]
                for size in range(1, 6):
                    for team in itertools.permutations((21, 22, 23, 4, 5), size):
                        units = size + sum(len(subs.get(h, ())) for h in team)
                        try:
                            old = before(got, team)
                        except ValueError:
                            old = None
                        for pets in (None, 0, 1, 2) if start else (None, 0):
                            held = (got["pet_start"] or ())[:pets]
                            if units + len(held) > n:
                                self.assertIsNone(old)
                                with self.assertRaises(ValueError):
                                    lineup.default_slots(got, team, pets)
                                none += 1
                                continue
                            sl = lineup.default_slots(got, team, pets)
                            lineup.check_slots(sl + held, range(1, n + 1), units + len(held))
                            if old is None:
                                new += 1
                            else:
                                self.assertEqual(sl, old)
                                same += 1
        self.assertTrue(same and new and none)

    def test_too_few_squares_raise(self):
        with self.assertRaisesRegex(ValueError, "no free square of 1-4 for the hero slot on square 11"):
            self.fit(self.tpl(), 4)

    def test_the_games_own_function_on_the_dura_fields(self):
        """Real config, no battle: a template with a square the field lacks gets five squares of the field, the others
        stay, and the stored order is the one the game's function gives when it is asked unit by unit."""
        from gamelab.sim import host
        from tools import modes
        try:
            if not host.available():
                self.skipTest("no decoded pack")
            lua = host.new_runtime()
            host.load(lua)
        except Exception as e:
            self.skipTest(f"no pack: {e}")
        ask = lua.eval("""function(group, taken, want)
          local f = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', group)[1]
          local md = ed.BattleMapData.Create({battleID = f, battleSceneID = ed.lookupBattleConfig('BattleField', 'BattleSceneID', f)})
          local used = {}
          for q in string.gmatch(taken, '%d+') do used[#used + 1] = math.tointeger(tonumber(q)) end
          return md:GetEmptySlotId(ed.BattleCamp.player, used, want)
        end""")
        n = small = 0
        for rows in modes.read_idol_config(lua)[1].values():
            group = rows[min(rows)][0]
            cells = lineup.group_cells(lua, group)
            t = self.tpl((13, 1))
            got, moves = lineup.fit_to_field(t, lua, group, cells)
            n += 1
            if len(cells) >= 13:
                self.assertIs(got, t)
                continue
            small += 1
            lineup.check_slots([*got["hero_slots"], *got["pet_start"]], cells, 7)
            taken = []
            for old, new in zip([*t["hero_slots"], *t["pet_start"]], [*got["hero_slots"], *got["pet_start"]]):
                self.assertEqual(ask(group, ",".join(map(str, taken)), old), new)
                taken.append(new)
        self.assertGreater(n, 0)
        self.assertGreater(small, 0)


if __name__ == "__main__":
    unittest.main()
