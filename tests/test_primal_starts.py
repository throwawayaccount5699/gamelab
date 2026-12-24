"""tools.primal_starts (OPT-59 step B2): the stored shared lineups, their pet, the pet-keeping swap, the pet squares
and the expected best of k tries.

Synthetic: stores built in a temp folder with `tools.records.SCHEMA`, unit rows written by hand with small made-up ids.
Real data (skipped without the work folder's history store or without a type-3 entry in it): every stored type-3 entry
of every group comes back or is counted as skipped, and every one that comes back parses.
"""
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

from gamelab import paths
from tools import primal_starts as ps
from tools import records


def hero(tid, square):
    return ["hero", tid, square, None]


def second(tid, square, of):
    return ["sub", tid, square, of]


def pet(tid, square):
    return ["pet", tid, square, None]


def pet_unit(tid, square):
    return ["sub", tid, square, None]


def one_team(*rows, team=1):
    return [[team, [list(r) for r in rows]]]


class StoreCase(unittest.TestCase):
    def folder(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def store(self, rows, sightings=None):
        """A store with `rows` (type, id, sha, group, damage, units[, artifacts]) and one sighting per row unless
        `sightings` {sha: count} says otherwise."""
        path = self.folder() / "battles.db"
        con = sqlite3.connect(path)
        con.executescript(records.SCHEMA)
        for type_, id_, sha, grp, damage, units, *arts in rows:
            con.execute("INSERT INTO share_lineups VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (type_, id_, sha, None, grp, 1, 0, damage, 1000 + damage, 0, len(units), json.dumps(units),
                         json.dumps(arts[0] if arts else [0] * len(units)), "[]"))
        for sha in dict.fromkeys(r[2] for r in rows):
            for frame in range((sightings or {}).get(sha, 1)):
                con.execute("INSERT INTO share_sightings VALUES (?,?,?,?,?,?)", (sha, "cap", "s", frame, 0, 100 + frame))
        con.commit()
        con.close()
        return path


class ShareEntriesTests(StoreCase):
    U = one_team(hero(1, 3), hero(2, 4))

    def test_two_sightings_of_one_entry_are_one_entry_seen_twice(self):
        path = self.store([(3, 22, "a" * 64, 700, 50, self.U, [9])], {"a" * 64: 2})
        got, skipped = ps.share_entries(path, 700)
        self.assertEqual(skipped, 0)
        self.assertEqual(got, [{"sha": "a" * 8, "damage": 50, "ts": 1050, "units": self.U, "artifacts": [9], "seen": 2}])

    def test_one_entry_stored_under_two_request_ids_is_one_entry(self):
        path = self.store([(3, 22, "a" * 64, 700, 50, self.U), (3, 23, "a" * 64, 700, 50, self.U)])
        got, skipped = ps.share_entries(path, 700)
        self.assertEqual(([e["sha"] for e in got], skipped), (["a" * 8], 0))
        self.assertEqual(got[0]["seen"], 1)

    def test_entries_of_another_type_or_group_are_not_returned(self):
        path = self.store([(3, 22, "a" * 64, 700, 50, self.U), (1, 22, "b" * 64, 700, 90, self.U),
                           (6, 22, "c" * 64, 700, 90, self.U), (3, 22, "d" * 64, 701, 90, self.U)])
        got, skipped = ps.share_entries(path, 700)
        self.assertEqual(([e["sha"] for e in got], skipped), (["a" * 8], 0))

    def test_highest_damage_first_and_equal_damage_by_sha(self):
        path = self.store([(3, 22, "c" * 64, 700, 50, self.U), (3, 22, "b" * 64, 700, 70, self.U),
                           (3, 22, "a" * 64, 700, 50, self.U), (3, 22, "d" * 64, 700, 60, self.U)])
        got, _ = ps.share_entries(path, 700)
        self.assertEqual([(e["damage"], e["sha"][0]) for e in got], [(70, "b"), (60, "d"), (50, "a"), (50, "c")])

    def test_damage_above_2_to_the_53_is_kept_exactly(self):
        big = 2 ** 53 + 1
        path = self.store([(3, 22, "a" * 64, 700, big, self.U)])
        self.assertEqual(ps.share_entries(path, 700)[0][0]["damage"], big)

    def test_two_team_entry_is_skipped_and_counted(self):
        two = [[1, [hero(1, 3)]], [2, [hero(2, 3)]]]
        path = self.store([(3, 22, "a" * 64, 700, 90, two), (3, 22, "b" * 64, 700, 50, self.U),
                           (3, 22, "c" * 64, 700, 40, [])])
        got, skipped = ps.share_entries(path, 700)
        self.assertEqual(([e["sha"] for e in got], skipped), (["b" * 8], 2))

    def test_only_two_team_entries_is_an_empty_list_with_its_count(self):
        two = [[1, [hero(1, 3)]], [2, [hero(2, 3)]]]
        self.assertEqual(ps.share_entries(self.store([(3, 22, "a" * 64, 700, 90, two)]), 700), ([], 1))

    def test_no_store_no_tables_no_entry_each_name_their_cause_and_the_harvest(self):
        bare = self.folder() / "bare.db"
        sqlite3.connect(bare).close()
        paths_ = (self.folder() / "none.db", bare, self.store([(3, 22, "a" * 64, 701, 50, self.U)]))
        texts = []
        for path, cause in zip(paths_, ("no history store", "no share tables", "holds none")):
            with self.assertRaises(ValueError) as cm:
                ps.share_entries(path, 700)
            texts.append(str(cm.exception))
            self.assertIn(cause, texts[-1])
            self.assertIn("python -m tools.records harvest", texts[-1])
            self.assertIn("group 700", texts[-1])
        self.assertEqual(len(set(texts)), 3)

    def test_store_is_not_modified(self):
        path = self.store([(3, 22, "a" * 64, 700, 50, self.U)], {"a" * 64: 3})
        before = path.read_bytes()
        ps.share_entries(path, 700)
        with self.assertRaises(ValueError):
            ps.share_entries(path, 999)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["battles.db"])

    def test_missing_store_is_not_created(self):
        path = self.folder() / "none.db"
        with self.assertRaises(ValueError):
            ps.share_entries(path, 700)
        self.assertFalse(path.exists())


class EntryPetsTests(unittest.TestCase):
    def test_pet_and_its_unit(self):
        u = one_team(hero(1, 3), pet_unit(60, 7), pet(50, 8), hero(2, 4))
        self.assertEqual(ps.entry_pets(u), (50, [8, 7]))

    def test_pet_with_no_unit(self):
        self.assertEqual(ps.entry_pets(one_team(hero(1, 3), pet(50, 2))), (50, [2, None]))

    def test_no_pet(self):
        self.assertEqual(ps.entry_pets(one_team(hero(1, 3), hero(2, 4))), (None, []))

    def test_no_pet_with_an_ownerless_unit_lists_no_square(self):
        self.assertEqual(ps.entry_pets(one_team(hero(1, 3), pet_unit(60, 7))), (None, []))

    def test_a_heros_second_unit_is_never_the_pets_unit(self):
        u = one_team(hero(1, 3), second(70, 13, 1), pet(50, 8))
        self.assertEqual(ps.entry_pets(u), (50, [8, None]))
        u = one_team(hero(1, 3), second(70, 13, 1), pet(50, 8), pet_unit(60, 7))
        self.assertEqual(ps.entry_pets(u), (50, [8, 7]))

    def test_two_pet_units_keep_the_first(self):
        u = one_team(pet(50, 8), pet(51, 9), pet_unit(60, 7), pet_unit(61, 6))
        self.assertEqual(ps.entry_pets(u), (50, [8, 7]))

    def test_another_team_count_is_refused(self):
        for units in ([], [[1, [pet(50, 8)]], [2, [pet(51, 8)]]]):
            with self.assertRaisesRegex(ValueError, "teams"):
                ps.entry_pets(units)


class EntryForMappingTests(unittest.TestCase):
    def entry(self, team=1):
        return {"sha": "ab", "damage": 5, "ts": 6, "seen": 1, "artifacts": [9],
                "units": one_team(hero(1, 3), second(70, 13, 1), pet_unit(60, 7), pet(50, 8), hero(2, 4), team=team)}

    def test_team_id_is_1_whatever_the_stored_id(self):
        for team in (1, 4, 0):
            self.assertEqual([t[0] for t in ps.entry_for_mapping(self.entry(team))["units"]], [1])

    def test_pet_and_its_unit_are_gone_and_hero_second_units_stay(self):
        got = ps.entry_for_mapping(self.entry())
        self.assertEqual(got["units"], [[1, [hero(1, 3), second(70, 13, 1), hero(2, 4)]]])

    def test_only_the_two_keys_of_the_mapping_and_the_artifacts_unchanged(self):
        got = ps.entry_for_mapping(self.entry())
        self.assertEqual(sorted(got), ["artifacts", "units"])
        self.assertEqual(got["artifacts"], [9])

    def test_a_unit_of_another_kind_is_not_taken(self):
        e = self.entry()
        e["units"][0][1].append(["other", 0, 5, None])
        self.assertEqual(ps.entry_for_mapping(e)["units"][0][1], [hero(1, 3), second(70, 13, 1), hero(2, 4)])

    def test_input_is_not_mutated(self):
        e = self.entry(4)
        before = copy.deepcopy(e)
        got = ps.entry_for_mapping(e)
        got["units"][0][1][0][2] = 99
        got["artifacts"].append(1)
        self.assertEqual(e, before)

    def test_another_team_count_is_refused(self):
        e = self.entry()
        e["units"].append([2, [hero(5, 3)]])
        with self.assertRaisesRegex(ValueError, "2 teams"):
            ps.entry_for_mapping(e)


class KeepPetTests(unittest.TestCase):
    @staticmethod
    def pets_of(table, calls=None):
        """`pets_of` from {hero: camp}: the pet of the camp with at least 3 heroes, 500 + camp, with its unit 600."""
        def f(heroes):
            if calls is not None:
                calls.append(tuple(heroes))
            camps = [table[h] for h in heroes]
            best = max(sorted(set(camps)), key=camps.count)
            return (500 + best, 600) if camps.count(best) >= 3 else ()
        return f

    CAMPS = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 1, 8: 1, 9: 3}

    def test_already_the_wanted_pet(self):
        calls = []
        got = ps.keep_pet((1, 2, 3, 4), [3], [7], self.pets_of(self.CAMPS, calls), 501)
        self.assertEqual(got, ((1, 2, 3, 4), None))
        self.assertEqual(calls, [(1, 2, 3, 4)])

    def test_no_wanted_pet(self):
        calls = []
        self.assertEqual(ps.keep_pet((1, 2, 4, 5), [3], [7], self.pets_of(self.CAMPS, calls), None), ((1, 2, 4, 5), None))
        self.assertEqual(calls, [])

    def test_nothing_replaced(self):
        self.assertEqual(ps.keep_pet((1, 2, 4, 5), [], [7], self.pets_of(self.CAMPS), 501), ((1, 2, 4, 5), None))

    def test_first_candidate_that_restores_the_pet_not_the_strongest_that_does_not(self):
        got = ps.keep_pet((1, 2, 4, 5), [2], [6, 9, 7, 8], self.pets_of(self.CAMPS), 501)
        self.assertEqual(got, ((1, 2, 7, 5), (2, 4, 7)))

    def test_two_replaced_positions_the_second_restores_it(self):
        def pets_of(heroes):  # hero 7 restores the pet only on position 3
            return (501,) if tuple(heroes)[3] == 7 else ()
        got = ps.keep_pet((1, 2, 4, 5), [1, 3], [9, 7], pets_of, 501)
        self.assertEqual(got, ((1, 2, 4, 7), (3, 5, 7)))
        got = ps.keep_pet((1, 4, 5, 6, 9), [3, 4], [7, 8], self.pets_of(self.CAMPS), 501)
        self.assertEqual(got, ((1, 4, 5, 6, 9), ps.PET_NOT_KEPT))  # one swap gives two heroes of camp 1, not three

    def test_positions_are_tried_in_the_order_given(self):
        calls = []
        ps.keep_pet((1, 2, 4, 5), [3, 2], [7], self.pets_of({**self.CAMPS, 7: 3}, calls), 501)
        self.assertEqual(calls, [(1, 2, 4, 5), (1, 2, 4, 7), (1, 2, 7, 5)])

    def test_every_candidate_of_a_position_before_the_next_position(self):
        def pets_of(heroes):  # hero 7 restores the pet on position 3 only, hero 8 on position 2 only
            return (501,) if tuple(heroes)[3] == 7 or tuple(heroes)[2] == 8 else ()
        self.assertEqual(ps.keep_pet((1, 2, 4, 5), [2, 3], [7, 8], pets_of, 501), ((1, 2, 8, 5), (2, 4, 8)))

    def test_no_candidate_restores_it(self):
        got = ps.keep_pet([1, 2, 4, 5], [2, 3], [6, 9], self.pets_of(self.CAMPS), 501)
        self.assertEqual(got, ((1, 2, 4, 5), "pet not kept"))
        self.assertEqual(ps.keep_pet((1, 2, 4, 5), [2], [], self.pets_of(self.CAMPS), 501)[1], "pet not kept")

    def test_another_pet_is_not_the_wanted_one(self):
        got = ps.keep_pet((4, 5, 6, 1), [3], [9], self.pets_of(self.CAMPS), 501)
        self.assertEqual(got, ((4, 5, 6, 1), "pet not kept"))

    def test_pets_of_returning_an_empty_tuple(self):
        self.assertEqual(ps.keep_pet((1, 2, 4, 5), [2], [7, 8], lambda heroes: (), 501), ((1, 2, 4, 5), "pet not kept"))
        self.assertEqual(ps.keep_pet((1, 2, 4, 5), [2], [7, 8], lambda heroes: (), None), ((1, 2, 4, 5), None))

    def test_a_candidate_already_in_the_team_is_not_fielded_twice(self):
        calls = []
        got = ps.keep_pet((1, 2, 4, 5), [2], [5, 7], self.pets_of(self.CAMPS, calls), 501)
        self.assertEqual(got, ((1, 2, 7, 5), (2, 4, 7)))
        self.assertNotIn((1, 2, 5, 5), calls)


class ReservePetsTests(unittest.TestCase):
    FREE = tuple(range(1, 14))

    def test_both_listed_squares_usable(self):
        self.assertEqual(ps.reserve_pets([8, 7], {1, 2, 3}, self.FREE), (8, 7))

    def test_one_listed_square_taken_by_a_hero(self):
        self.assertEqual(ps.reserve_pets([8, 7], {8, 2, 3}, self.FREE), (7, 13))
        self.assertEqual(ps.reserve_pets([8, 7], {7, 13, 3}, self.FREE), (8, 12))

    def test_a_pet_with_no_unit_lists_one_square(self):
        self.assertEqual(ps.reserve_pets([2, None], {1, 13}, self.FREE), (2, 12))

    def test_none_listed(self):
        for listed in ([], None, [None, None]):
            self.assertEqual(ps.reserve_pets(listed, {13, 11}, self.FREE), (12, 10))

    def test_a_listed_square_that_is_not_a_free_square(self):
        self.assertEqual(ps.reserve_pets([20, 7], {1}, self.FREE), (7, 13))
        self.assertEqual(ps.reserve_pets([0, 20], {1}, self.FREE), (13, 12))

    def test_the_same_square_listed_twice_is_one_square(self):
        self.assertEqual(ps.reserve_pets([8, 8], {1}, self.FREE), (8, 13))

    def test_fewer_than_two_left_raises(self):
        for used, free in (({1, 2}, (1, 2, 3)), ({1, 2, 3}, (1, 2, 3)), ((), ())):
            with self.assertRaisesRegex(ValueError, "pet squares"):
                ps.reserve_pets([3, 4], used, free)

    def test_exactly_two_left(self):
        self.assertEqual(ps.reserve_pets([], {1}, (1, 2, 3)), (3, 2))


class PetCandidatesTests(unittest.TestCase):
    FREE = tuple(range(1, 14))
    USED = (1, 2, 3, 4, 5)  # 8 squares are left: 6 to 13

    def test_two_units_on_8_unused_squares_is_56_minus_the_current_pair(self):
        got = ps.pet_candidates(self.FREE, self.USED, 2, (13, 12))
        self.assertEqual(len(got), 55)
        self.assertEqual(len(set(got)), 55)
        self.assertNotIn((13, 12), got)
        self.assertIn((12, 13), got)
        self.assertEqual(got, sorted(got))
        self.assertTrue(all(a != b for a, b in got))

    def test_two_units_with_no_current_pair_is_all_56(self):
        self.assertEqual(len(ps.pet_candidates(self.FREE, self.USED, 2, None)), 56)

    def test_one_unit_is_the_unused_singles(self):
        got = ps.pet_candidates(self.FREE, self.USED, 1, (13, 12))
        self.assertEqual([a for a, _ in got], [6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(got, sorted(got))
        self.assertTrue(all(a != b for a, b in got))

    def test_one_unit_keeps_the_reserved_pair_where_it_can(self):
        got = dict(ps.pet_candidates(self.FREE, self.USED, 1, (13, 12)))
        self.assertEqual(got[12], 13)  # the pet moves onto the other reserved square: the pair swaps
        self.assertEqual({b for a, b in got.items() if a != 12}, {12})

    def test_one_unit_whose_other_square_is_gone_takes_the_highest_left(self):
        got = dict(ps.pet_candidates(self.FREE, self.USED + (12,), 1, (13, 12)))
        self.assertEqual(got[6], 13)
        self.assertEqual(dict(ps.pet_candidates(self.FREE, self.USED + (12, 13), 1, (13, 12)))[6], 11)
        self.assertEqual(dict(ps.pet_candidates(self.FREE, self.USED, 1, None))[13], 12)

    def test_no_unit_gives_none(self):
        self.assertEqual(ps.pet_candidates(self.FREE, self.USED, 0, (13, 12)), [])

    def test_current_never_appears(self):
        for cur in ((6, 7), (13, 6), (9, 10)):
            self.assertNotIn(cur, ps.pet_candidates(self.FREE, self.USED, 2, cur))
            self.assertNotIn(cur[0], [a for a, _ in ps.pet_candidates(self.FREE, self.USED, 1, cur)])
            self.assertNotIn(tuple(cur), ps.pet_candidates(self.FREE, self.USED, 2, list(cur)))

    def test_no_square_of_used_appears_and_none_outside_free(self):
        for n in (1, 2):
            got = ps.pet_candidates(self.FREE, self.USED, n, (13, 12))
            self.assertEqual({q for pair in got for q in pair} & set(self.USED), set())
            self.assertLessEqual({q for pair in got for q in pair}, set(self.FREE))

    def test_the_pet_tids_count_as_their_number(self):
        self.assertEqual(ps.pet_candidates(self.FREE, self.USED, (500, 600), (13, 12)),
                         ps.pet_candidates(self.FREE, self.USED, 2, (13, 12)))
        self.assertEqual(ps.pet_candidates(self.FREE, self.USED, (500,), (13, 12)),
                         ps.pet_candidates(self.FREE, self.USED, 1, (13, 12)))
        self.assertEqual(ps.pet_candidates(self.FREE, self.USED, (), (13, 12)), [])

    def test_three_units_are_refused(self):
        with self.assertRaisesRegex(ValueError, "3 pet units"):
            ps.pet_candidates(self.FREE, self.USED, 3, (13, 12))

    def test_too_few_squares_gives_no_placement(self):
        self.assertEqual(ps.pet_candidates((1, 2, 3), (1, 2), 1, None), [])
        self.assertEqual(ps.pet_candidates((1, 2, 3), (1, 2), 2, None), [])


class ExpectedBestTests(unittest.TestCase):
    def close(self, got, want):
        self.assertAlmostEqual(got / want, 1.0, places=12)

    def test_k_1_is_the_mean(self):
        for values in ([3, 1, 2], [10.5, 2.25, 7.0, 7.0], [4e11, 9e11, 5e11]):
            self.close(ps.expected_best(values, 1), sum(values) / len(values))

    def test_one_value_returns_it_for_any_k(self):
        for k in (1, 2, 3, 50):
            self.assertEqual(ps.expected_best([7.5], k), 7.5)

    def test_equal_values_return_that_value(self):
        for k in (1, 3, 7):
            self.assertEqual(ps.expected_best([0.1, 0.1, 0.1], k), 0.1)
            self.assertEqual(ps.expected_best([5e11] * 8, k), 5e11)

    def test_two_values_with_k_2(self):
        a, b = 2.0, 10.0
        self.assertEqual(ps.expected_best([a, b], 2), 0.25 * a + 0.75 * b)
        self.assertEqual(ps.expected_best([b, a], 2), 0.25 * a + 0.75 * b)

    def test_equals_the_sum_the_plan_writes(self):
        values = [5.0, 1.0, 9.0, 4.0, 4.0, 12.0, 7.5, 2.0]
        xs, n = sorted(values), len(values)
        for k in (1, 2, 3, 5):
            want = sum(x * ((i / n) ** k - ((i - 1) / n) ** k) for i, x in enumerate(xs, 1))
            self.close(ps.expected_best(values, k), want)

    def test_equals_the_mean_of_the_best_over_every_draw(self):
        import itertools
        values = [5, 1, 9, 4]
        draws = list(itertools.product(values, repeat=3))
        self.close(ps.expected_best(values, 3), sum(max(d) for d in draws) / len(draws))

    def test_large_k_tends_to_the_maximum(self):
        values = [1.0, 2.0, 3.0, 10.0]
        got = [ps.expected_best(values, k) for k in (1, 2, 4, 8, 16, 64, 256)]
        self.assertEqual(got, sorted(got))
        self.assertTrue(all(g <= 10.0 for g in got))
        self.assertLess(10.0 - got[-1], 1e-9)
        self.assertEqual(ps.expected_best(values, 10 ** 6), 10.0)

    def test_bad_input_raises(self):
        with self.assertRaisesRegex(ValueError, "no value"):
            ps.expected_best([], 3)
        for k in (0, -1, 2.5, 3.0, "3", None, True):
            with self.assertRaisesRegex(ValueError, "whole number"):
                ps.expected_best([1.0, 2.0], k)

    def test_input_order_does_not_matter_and_the_input_is_not_sorted_in_place(self):
        values = [5.0, 1.0, 9.0, 4.0]
        want = ps.expected_best(sorted(values), 3)
        self.assertEqual(ps.expected_best(values, 3), want)
        self.assertEqual(ps.expected_best(values[::-1], 3), want)
        self.assertEqual(values, [5.0, 1.0, 9.0, 4.0])

    def test_whole_numbers_and_tuples_are_taken(self):
        self.assertEqual(ps.expected_best((2, 10), 2), 8.0)

    def test_stats(self):
        got = ps.stats([2.0, 10.0], 2)
        self.assertEqual(got, {"mean": 6.0, "best": 10.0, "expected_best": 8.0})
        self.assertEqual(ps.stats([4], 3), {"mean": 4.0, "best": 4, "expected_best": 4.0})
        self.assertLessEqual(got["mean"], got["expected_best"])
        self.assertLessEqual(got["expected_best"], got["best"])

    def test_stats_refuses_what_expected_best_refuses(self):
        for values, k in (([], 3), ([1.0], 0)):
            with self.assertRaises(ValueError):
                ps.stats(values, k)


class RealStoreTests(unittest.TestCase):
    """Properties of the work folder's own store, read-only. No id, no damage and no lineup is compared or printed."""

    def test_every_stored_type_3_entry_parses(self):
        # conftest points GAMELAB_HISTORY_DIR at a temp folder, so the default path is not the real store: name it.
        path = paths.main_checkout().parent / paths.WORK_DIR_NAME / "history" / "battles.db"
        if not path.is_file():
            self.skipTest("no history store in the work folder")
        con = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=60)
        try:
            groups = dict(con.execute("SELECT grp, COUNT(DISTINCT entry_sha) FROM share_lineups WHERE type=? GROUP BY grp",
                                      (ps.SHARE_TYPE,)).fetchall())
        except sqlite3.OperationalError:
            self.skipTest("the history store has no share tables")
        finally:
            con.close()
        if not groups:
            self.skipTest("the history store holds no type-3 shared lineup")
        for group, n in sorted(groups.items()):
            entries, skipped = ps.share_entries(path, group)  # every distinct entry comes back or is counted
            self.assertEqual(len(entries) + skipped, n)
            self.assertEqual([e["damage"] for e in entries], sorted((e["damage"] for e in entries), reverse=True))
            for e in entries:
                self.assertGreaterEqual(e["seen"], 1)
                self.assertEqual(len(e["artifacts"]), 1)
                tid, squares = ps.entry_pets(e["units"])
                self.assertEqual(len(squares), 0 if tid is None else 2)
                mapped = ps.entry_for_mapping(e)
                self.assertEqual([t[0] for t in mapped["units"]], [1])
                rows = mapped["units"][0][1]
                self.assertTrue(any(u[0] == "hero" for u in rows))
                self.assertTrue(all(u[0] == "hero" or (u[0] == "sub" and u[3] is not None) for u in rows))


if __name__ == "__main__":
    unittest.main()
