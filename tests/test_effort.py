"""OPT-28 step 2: `--effort` and `--place-when` (tools.lineup, tools.stage_pngs). Synthetic, no game data."""
import argparse
import contextlib
import io
import unittest

from gamelab.sim.search_key import Score
from tools import lineup
from tools import stage_pngs as sp

# result_key of OLD_OPTS before OPT-28, frozen here: computed for a made-up stage with later code that still gave
# the key of the code before it
OLD_OPTS = {"extra": 0, "seeds": 3, "ults": "backstage", "phase1_seeds": 1, "top": 20, "size": 5, "place": 3,
            "place_search": "squares", "place_top": 10, "place_moves": 100, "artifacts": None, "account": "newest"}
OLD_KEY = "6e127fb3496c"


def parse(argv=()):
    ap = argparse.ArgumentParser()
    lineup.add_run_options(ap)
    return lineup.resolve_effort(ap.parse_args(list(argv)))


def key(opts):
    return sp.result_key(8200100, opts, (1, 2, "m"), "t", "d", "p", "c", True, {"uid": 1})


class Effort(unittest.TestCase):
    def test_thorough_is_todays_defaults_and_keeps_the_key(self):
        ns = parse(["--effort", "thorough"])
        self.assertEqual(ns.effort, "thorough")
        self.assertEqual((ns.place_when, ns.place_search, ns.place, ns.place_top, ns.place_moves),
                         ("always", "squares", 3, 10, 100))
        opts = {a: getattr(ns, a) for a in lineup.RESULT_OPTIONS}
        del opts["what_if"], opts["score"], opts["pool"], opts["battle_field"], opts["search_order"], opts["search_budget"], opts["search_further"]  # left out of the key at their defaults
        self.assertEqual(opts["place_when"], "always")
        del opts["place_when"]  # what stage_pngs.main does for `always`
        # OPT-27 adds pet_search/pet_top to RESULT_OPTIONS on purpose (pet stage on by default, so every saved result
        # goes stale); the non-pet part of thorough must still equal the old defaults and the old key.
        self.assertEqual(opts, {**OLD_OPTS, "pet_search": "squares", "pet_top": 2})
        del opts["pet_search"], opts["pet_top"]
        self.assertEqual(key(opts), OLD_KEY)

    def test_default_is_standard_and_effort_is_not_in_run_argv(self):
        ns = parse()
        self.assertEqual((ns.effort, ns.place_when, ns.place_top), ("standard", "needed", 10))
        argv = lineup.run_argv(ns)
        self.assertNotIn("--effort", argv)
        self.assertEqual(argv[argv.index("--place-when") + 1], "needed")
        self.assertNotIn("effort", lineup.RESULT_OPTIONS)
        self.assertEqual(parse(argv).effort, "standard")  # the five values round-trip

    def test_quick(self):
        ns = parse(["--effort", "quick"])
        self.assertEqual((ns.effort, ns.place, ns.place_top, ns.place_moves), ("quick", 1, 2, 20))

    def test_explicit_value_wins_and_reads_custom(self):
        ns = parse(["--effort", "quick", "--place", "3"])
        self.assertEqual((ns.place, ns.place_top, ns.effort), (3, 2, "custom"))
        self.assertEqual(parse(["--effort", "quick", "--place", "1"]).effort, "quick")  # same value: not custom

    def test_unknown_effort_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse(["--effort", "fast"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse(["--place-when", "sometimes"])


class TeamsToPlace(unittest.TestCase):
    R = [(("a",), Score(3, 90000, 9)), (("b",), Score(2, 500, 8)), (("c",), Score(1, 500, 7)), (("d",), Score(0, 0, 1))]

    def test_always_takes_the_best_place(self):
        self.assertEqual(lineup.teams_to_place(self.R, 3, "always", 3), [("a",), ("b",), ("c",)])

    def test_needed_skips_a_stage_won_every_seed(self):
        self.assertEqual(lineup.teams_to_place(self.R, 3, "needed", 3), [])

    def test_needed_skips_whatever_the_time_of_the_best(self):  # OPT-65: the time decides no placement
        for ms in (0, 3000, 270000):
            r = [(("a",), Score(3, ms, 9)), (("b",), Score(2, 1, 8))]
            self.assertEqual(lineup.teams_to_place(r, 3, "needed", 3), [], ms)
            self.assertEqual(lineup.teams_to_place(r, 3, "always", 3), [("a",), ("b",)], ms)

    def test_a_tuple_score_raises(self):  # a caller still on (wins, damage) is not read as a Score
        with self.assertRaises(AttributeError):
            lineup.teams_to_place([(("a",), (3, 9))], 3, "needed", 3)
        with self.assertRaises(AttributeError):
            lineup.pets_to_search([(1, ("a",), ("a",), (3, 9), 1, (1,), 3)], "needed", 3)

    def test_needed_places_when_best_wins_two_of_three(self):
        r = [(("a",), Score(2, 9, 9)), (("b",), Score(1, 8, 8)), (("c",), Score(0, 0, 7))]
        self.assertEqual(lineup.teams_to_place(r, 3, "needed", 3), lineup.teams_to_place(r, 3, "always", 3))

    def test_needed_with_one_seed(self):
        self.assertEqual(lineup.teams_to_place([(("a",), Score(1, 5, 9))], 3, "needed", 1), [])
        self.assertEqual(lineup.teams_to_place([(("a",), Score(0, 0, 9))], 3, "needed", 1), [("a",)])

    def test_place_zero_places_nothing(self):
        r = [(("a",), Score(0, 0, 9))]
        self.assertEqual(lineup.teams_to_place(r, 0, "always", 3), [])
        self.assertEqual(lineup.teams_to_place(r, 0, "needed", 3), [])

    def test_phase2_host_error_counts_as_a_loss(self):
        # _battle results (stage, team, seed, res, damage, ms); res None = host error, so 2 wins of 3 seeds
        res = [(1, ("a",), None, 1, 5, 40), (1, ("a",), None, 1, 5, 40), (1, ("a",), None, None, 0, 0)]
        ranked = lineup._rank(res)
        self.assertEqual(ranked[0][1], Score(2, 80, 10))
        self.assertEqual(lineup.teams_to_place(ranked, 3, "needed", 3), [("a",)])


if __name__ == "__main__":
    unittest.main()
