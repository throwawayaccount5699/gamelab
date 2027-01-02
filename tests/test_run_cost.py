"""OPT-28 step 1: tools.run_cost battle counts, time estimate and rates file.

Synthetic cases carry hand-computed numbers (each comment shows the sum). The real-data test reads the history store
(`work_dir()/history/battles.db`, skipped when missing) and, for every finished `tools.lineup` run, builds the shape
from what the store holds and checks `count` against the played battles per site. Derived, not read from options:
stages = distinct stages of the run's sightings; teams = distinct team keys among a stage's `team` battles (phase 1
plays every team); artifacts = distinct artifact ids among its `artifact` battles; per placed team the screen size is
C(free, units) with units = the team's unit count in its screen battles and free = distinct squares those battles
use, and a team whose screen played more than that has the extra as twin placements (checked 0 to 34, and that the
run's twin_teams counts them). Artifacts and free squares come from the played battles themselves, so those two are a
consistency check of the formula, not an independent forecast; teams, seeds, top, place and the search bound are.
"""
import itertools
import json
import math
import sqlite3
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from gamelab import paths
from tests import test_hard_search, test_lineup_main as world
from tools import lineup, lineup_seeds, run_cost

DEFAULT = {"seeds": 3, "phase1_seeds": 1, "top": 20, "place": 3, "place_search": "squares", "place_top": 10,
           "place_moves": 100, "size": 5}
SHAPE = {"stages": 1, "teams": 462, "screen": [1287] * 3, "artifacts": 12, "twin_teams": 1}


class CountTest(unittest.TestCase):
    def test_team_site(self):
        c = run_cost.count(SHAPE, DEFAULT)["team"]
        self.assertEqual(c["battles"], 502)  # 462 x 1 + 20 x 2: phase 2 takes over the first seed

    def test_squares_sites(self):
        c = run_cost.count(SHAPE, DEFAULT)
        self.assertEqual(c["screen"]["battles"], 3861)  # 3 x C(13,5) = 3 x 1287
        self.assertEqual(c["screen"]["at_most"], 3861 + 34)  # one team with twins
        self.assertIsNone(c["search"]["battles"])
        self.assertEqual(c["search"]["at_most"], 9900)  # 3 teams x (1 + 10) starts x 100 moves x 3 seeds
        self.assertEqual(c["search"]["tasks"], 99)  # 33 starts x 3 seeds: a round plays every active start's seeds
        self.assertEqual(c["artifact"]["battles"], 108)  # 3 x 12 x 3
        self.assertNotIn("all", c)
        self.assertNotIn("swap", c)

    def test_two_stages_phase1_equals_seeds(self):
        o = dict(DEFAULT, phase1_seeds=3, top=4, place=0)
        c = run_cost.count({"stages": 2, "teams": 10, "screen": [], "artifacts": 0}, o)
        self.assertEqual(c["team"]["battles"], 60)  # 2 x 10 x 3, nothing left for phase 2

    def test_top_above_teams(self):
        c = run_cost.count({"stages": 1, "teams": 5, "screen": [10] * 3, "artifacts": 2}, DEFAULT)
        self.assertEqual(c["team"]["battles"], 15)  # 5 x 1 + min(20, 5) x 2
        self.assertEqual(c["artifact"]["battles"], 18)  # placed min(3, 20, 5) = 3; 3 x 2 x 3

    def test_place_zero(self):
        c = run_cost.count(SHAPE, dict(DEFAULT, place=0))
        self.assertEqual(list(c), ["team"])

    def test_place_above_top(self):
        c = run_cost.count({"stages": 1, "teams": 100, "screen": [7] * 2, "artifacts": 1},
                           dict(DEFAULT, place=10, top=2))
        self.assertEqual(c["screen"]["battles"], 14)
        self.assertEqual(c["artifact"]["battles"], 6)  # placed min(10, 2, 100) = 2; 2 x 1 x 3
        self.assertEqual(c["search"]["at_most"], 2 * 11 * 100 * 3)

    def test_all(self):
        o = dict(DEFAULT, place_search="all", size=3, place=2)
        c = run_cost.count({"stages": 1, "teams": 50, "screen": [], "artifacts": 1}, o)
        self.assertEqual(c["all"]["battles"], 36)  # 2 teams x 3! x 3 seeds
        self.assertEqual(c["artifact"]["battles"], 6)
        self.assertNotIn("screen", c)

    def test_swap_not_exact(self):
        o = dict(DEFAULT, place_search="swap", place=2)
        c = run_cost.count({"stages": 1, "teams": 50, "screen": [], "artifacts": 0}, o)
        self.assertEqual(c["swap"]["battles"], 150)  # 2 teams x about 25 orders x 3 seeds
        self.assertEqual(c["swap"]["note"], "about 25 orders a team, not exact")
        self.assertEqual(c["swap"]["tasks"], 2)
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 4), 4, "reference")
        self.assertTrue(any("about 25 orders a team, not exact" in x for x in lines))

    def test_place_when_needed(self):
        c = run_cost.count(SHAPE, dict(DEFAULT, place_when="needed"))
        for s, n in (("screen", 3 * 3895), ("search", 9900), ("artifact", 108)):
            self.assertEqual((c[s]["battles"], c[s]["at_most"]), (0, n))
        self.assertEqual(c["team"]["battles"], 502)
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
        self.assertTrue(any(x.startswith("artifact: 0, or 108") for x in lines), lines)

    def test_the_confirmations_are_bounded_and_in_no_time(self):  # OPT-82
        opts = dict(DEFAULT, place_when="needed", lower=[4, 0], seed_from="records", seed_max=3, pet_search="squares", pet_top=2)
        shape = dict(SHAPE, records=[8], record_teams=[5], pet_screen=[55] * 3)
        c = run_cost.count(shape, opts)
        each = 8 + 3 * 100 + 4 + 3895 + 33 * 100 + 9 * 100  # record, record-search, lower, screen, search, pet-search
        self.assertEqual((c["confirm"]["battles"], c["confirm"]["at_most"]), (0, each * 10))
        secs = run_cost.estimate(c, run_cost.REFERENCE_RATES, 8)
        self.assertEqual(secs["sites"]["confirm"], (0, 0))
        self.assertTrue(any(x.startswith(f"confirm: 0, or {each * 10:,} battles, no estimate (only") for x in run_cost.format_plan(c, secs, 8, "x")))
        for other in (dict(opts, place_when="always"), dict(opts, place_search="all"), dict(opts, place=0)):
            self.assertNotIn("confirm", run_cost.count(shape, other))

    def test_battles_beside_a_phase_have_their_share_of_its_time(self):
        now = [0.0]
        prog = run_cost.Progress(interval=0, mono=lambda: now[0], wall=lambda: now[0])
        prog.phase("screen", 9, tasks=4)
        prog.tick(6)
        prog.tick(2, site="confirm")
        now[0] = 8.0
        self.assertEqual(prog.cost()["sites"], {"screen": {"battles": 6, "seconds": 6.0, "tasks": 4},
                                                "confirm": {"battles": 2, "seconds": 2.0, "tasks": 4}})

    def test_place_when_always_is_default(self):
        self.assertEqual(run_cost.count(SHAPE, dict(DEFAULT, place_when="always")), run_cost.count(SHAPE, DEFAULT))

    def test_zero_teams(self):
        c = run_cost.count({"stages": 1, "teams": 0, "screen": [], "artifacts": 5}, DEFAULT)
        self.assertEqual(c["team"]["battles"], 0)
        self.assertEqual(list(c), ["team"])
        self.assertEqual(run_cost.estimate(c, run_cost.REFERENCE_RATES, 8)["total"], (0, 0))


PET = dict(DEFAULT, pet_search="squares", pet_top=2)
PET_SHAPE = dict(SHAPE, pet_screen=[55] * 3)


class PetCountTest(unittest.TestCase):  # OPT-27 step 4
    def test_standard(self):
        c = run_cost.count(PET_SHAPE, PET)
        self.assertEqual((c["pet-screen"]["battles"], c["pet-screen"]["at_most"]), (None, 165))  # 3 x 55
        self.assertEqual((c["pet-search"]["battles"], c["pet-search"]["at_most"]), (None, 2700))  # 3 x 3 x 100 x 3
        self.assertEqual(c["pet-search"]["tasks"], 27)  # 3 x 3 x 3
        self.assertEqual(list(c), ["team", "screen", "search", "pet-screen", "pet-search", "artifact"])

    def test_pet_top_zero_has_no_screen(self):
        c = run_cost.count(PET_SHAPE, dict(PET, pet_top=0))
        self.assertNotIn("pet-screen", c)
        self.assertEqual(c["pet-search"]["at_most"], 900)  # 3 x 1 x 100 x 3

    def test_quick(self):
        c = run_cost.count(dict(SHAPE, pet_screen=[55]), dict(PET, place=1, place_top=2, place_moves=20))
        self.assertEqual((c["pet-screen"]["at_most"], c["pet-search"]["at_most"]), (55, 180))  # 1 x 3 x 20 x 3

    def test_no_pet_sites(self):
        for name, shape, o in (("off", PET_SHAPE, dict(PET, pet_search="off")),
                               ("absent", PET_SHAPE, DEFAULT),
                               ("all", PET_SHAPE, dict(PET, place_search="all")),
                               ("swap", PET_SHAPE, dict(PET, place_search="swap")),
                               ("place 0", PET_SHAPE, dict(PET, place=0)),
                               ("empty", dict(SHAPE, pet_screen=[]), PET),
                               ("no key", SHAPE, PET)):
            c = run_cost.count(shape, o)
            self.assertFalse({"pet-screen", "pet-search"} & set(c), name)

    def test_needed(self):
        c = run_cost.count(PET_SHAPE, dict(PET, place_when="needed"))
        self.assertEqual((c["pet-screen"]["battles"], c["pet-screen"]["at_most"]), (0, 165))
        self.assertEqual((c["pet-search"]["battles"], c["pet-search"]["at_most"]), (0, 2700))
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
        self.assertTrue(any(x.startswith("pet-screen: 0, or 165 battles") for x in lines), lines)

    def test_always_prints_at_most(self):
        c = run_cost.count(PET_SHAPE, PET)
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
        self.assertTrue(any(x.startswith("pet-search: at most 2,700 battles") for x in lines), lines)

    def test_rates_file_without_the_new_sites(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rates.json"
            run_cost.save_rates(path, "a:8", {"team": 2.0})
            rates, src = run_cost.load_rates(path, "a:8")
        self.assertEqual(src, "measured on this machine")
        self.assertEqual((rates["pet-screen"], rates["pet-search"]), (run_cost.REFERENCE_WS,) * 2)
        c = run_cost.count(PET_SHAPE, PET)
        self.assertGreater(run_cost.estimate(c, rates, 8)["sites"]["pet-search"][1], 0)


REC = dict(DEFAULT, seed_from="records", seed_max=3)
REC_SHAPE = dict(SHAPE, records=[8], record_teams=[5])


class RecordCountTest(unittest.TestCase):  # OPT-26 step 4
    def test_standard(self):
        c = run_cost.count(REC_SHAPE, REC)
        self.assertEqual(c["record"], {"battles": 24, "at_most": 24, "tasks": 24})  # 8 x 3
        r = c["record-search"]  # min(3, 8) = 3 starts
        self.assertEqual((r["battles"], r["at_most"], r["tasks"]), (None, 900, 9))  # 3 x 100 x 3; 3 x 3
        t = c["record-team"]
        self.assertEqual((t["battles"], t["at_most"]), (None, 15))  # 5 x 3
        a = c["artifact"]
        self.assertEqual((a["battles"], a["at_most"], a["tasks"]), (108, 288, 288))  # 3x12x3; + 5 x 12 x 3 = 180
        self.assertEqual(list(c), ["team", "record", "record-search", "screen", "search", "record-team", "artifact"])

    def test_order_with_pets(self):
        c = run_cost.count(dict(REC_SHAPE, pet_screen=[55] * 3), dict(REC, pet_search="squares", pet_top=2))
        self.assertEqual(list(c), ["team", "record", "record-search", "screen", "search", "pet-screen", "pet-search",
                                   "record-team", "artifact"])

    def test_seed_max_zero_has_no_search(self):
        c = run_cost.count(REC_SHAPE, dict(REC, seed_max=0))
        self.assertNotIn("record-search", c)
        self.assertEqual(c["record"]["battles"], 24)

    def test_starts_are_capped_per_stage(self):
        c = run_cost.count(dict(REC_SHAPE, stages=2, records=[2, 5], record_teams=[2, 4]), REC)
        self.assertEqual(c["record-search"]["at_most"], 5 * 100 * 3)  # min(3,2) + min(3,5) = 5 starts
        self.assertEqual(c["record-search"]["tasks"], 15)

    def test_no_record_sites(self):
        for name, shape, o in (("none", REC_SHAPE, dict(REC, seed_from="none")),
                               ("absent", REC_SHAPE, DEFAULT),
                               ("zero", dict(REC_SHAPE, records=[0]), REC),
                               ("place 0", REC_SHAPE, dict(REC, place=0)),
                               ("all", REC_SHAPE, dict(REC, place_search="all")),
                               ("swap", REC_SHAPE, dict(REC, place_search="swap")),
                               ("no key", SHAPE, REC)):
            c = run_cost.count(shape, o)
            self.assertFalse({"record", "record-search", "record-team"} & set(c), name)
            if name not in ("place 0", "all", "swap"):
                self.assertEqual(c["artifact"]["at_most"], 108, name)

    def test_needed(self):
        c = run_cost.count(REC_SHAPE, dict(REC, place_when="needed"))
        self.assertEqual((c["record"]["battles"], c["record"]["at_most"]), (0, 24))
        self.assertEqual((c["record-search"]["battles"], c["record-team"]["battles"]), (0, 0))
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
        self.assertTrue(any(x.startswith("record: 0, or 24 battles") for x in lines), lines)

    def test_format_plan_artifact_range(self):
        c = run_cost.count(REC_SHAPE, REC)
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
        self.assertTrue(any(x.startswith("artifact: 108 to 288 battles") for x in lines), lines)

    def test_rates_file_without_the_new_sites(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rates.json"
            run_cost.save_rates(path, "a:8", {"team": 2.0})
            rates, _ = run_cost.load_rates(path, "a:8")
        for s in ("record", "record-search", "record-team"):
            self.assertEqual(rates[s], run_cost.REFERENCE_WS)
        c = run_cost.count(REC_SHAPE, REC)
        self.assertGreater(run_cost.estimate(c, rates, 8)["sites"]["record-search"][1], 0)


class EstimateTest(unittest.TestCase):
    def test_workers_and_tasks(self):
        c = {"team": {"battles": 522, "at_most": 522, "tasks": 522},
             "search": {"battles": None, "at_most": 9900, "tasks": 33}}
        rates = {"team": 1.0, "search": 2.0}
        e = run_cost.estimate(c, rates, 1)
        self.assertEqual(e["sites"]["team"], (522.0, 522.0))  # one worker: 522 x 1.0 / 1
        self.assertEqual(e["sites"]["search"], (0.0, 19800.0))  # 9900 x 2.0 / 1
        e = run_cost.estimate(c, rates, 64)
        self.assertEqual(e["sites"]["team"][1], 522 / 64)
        self.assertEqual(e["sites"]["search"][1], 9900 * 2.0 / 33)  # 33 tasks cap the 64 workers
        self.assertAlmostEqual(e["total"][1], 522 / 64 + 600.0)

    def test_reference(self):
        self.assertEqual(run_cost.REFERENCE_WS, 1.1)
        c = run_cost.count(SHAPE, DEFAULT)
        e = run_cost.estimate(c, run_cost.REFERENCE_RATES, 1)
        self.assertAlmostEqual(e["sites"]["team"][0], 502 * 1.1)


class RatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "run_cost" / "rates.json"
        self.addCleanup(self.tmp.cleanup)

    def test_missing_file(self):
        rates, src = run_cost.load_rates(self.path, "a:8")
        self.assertEqual((rates, src), (run_cost.REFERENCE_RATES, "reference"))

    def test_other_host_only(self):
        run_cost.save_rates(self.path, "other:4", {"team": 2.0})
        rates, src = run_cost.load_rates(self.path, "a:8")
        self.assertEqual((rates, src), (run_cost.REFERENCE_RATES, "reference"))

    def test_unreadable_json(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        rates, src = run_cost.load_rates(self.path, "a:8")
        self.assertEqual(src, "reference")
        run_cost.save_rates(self.path, "a:8", {"team": 2.0})  # a corrupt file is replaced, not fatal
        self.assertEqual(run_cost.load_rates(self.path, "a:8")[0]["team"], 2.0)

    def test_save_then_load_averages(self):
        run_cost.save_rates(self.path, "a:8", {"team": 1.0})
        rates, src = run_cost.load_rates(self.path, "a:8")
        self.assertEqual((rates["team"], rates["screen"], src), (1.0, 1.1, "measured on this machine"))
        run_cost.save_rates(self.path, "a:8", {"team": 2.0, "screen": 0.5})
        run_cost.save_rates(self.path, "other:4", {"team": 9.0})
        rates, _ = run_cost.load_rates(self.path, "a:8")
        self.assertEqual((rates["team"], rates["screen"]), (1.5, 0.5))  # (1.0 + 2.0) / 2; a new site as measured
        self.assertEqual(json.loads(self.path.read_text())["other:4"]["team"], 9.0)

    def test_refuses_path_in_repo(self):
        with self.assertRaises(paths.InsideRepoError):
            run_cost.save_rates(paths.REPO_ROOT / "rates.json", "a:8", {"team": 1.0})


class FormatTest(unittest.TestCase):
    def test_lines(self):
        c = run_cost.count(SHAPE, DEFAULT)
        lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
        self.assertTrue(lines[0].startswith("team: 502 battles"))
        self.assertTrue(any(x.startswith("search: at most 9,900") for x in lines))
        self.assertIn("8 workers", lines[-1])
        self.assertIn("rates: reference", lines[-1])


class BoundAndHostTest(unittest.TestCase):
    def test_screen_bound_is_printed_as_at_most(self):
        for bound, word in ((False, "screen: 3,861 to 3,895"), (True, "screen: at most 3,895")):
            c = run_cost.count(dict(SHAPE, screen_bound=bound), DEFAULT)
            lines = run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")
            self.assertTrue(any(x.startswith(word + " battles") for x in lines), lines)

    def lines_of(self, shape, opts=DEFAULT):
        c = run_cost.count(shape, opts)
        return c, run_cost.format_plan(c, run_cost.estimate(c, run_cost.REFERENCE_RATES, 8), 8, "reference")

    def test_screen_open_is_a_range(self):  # OPT-29 step 4
        one = {"stages": 1, "teams": 5, "screen": [462], "screen_open": [1287], "artifacts": 0}
        opts = dict(DEFAULT, place=1)
        c, lines = self.lines_of(one, opts)
        self.assertEqual((c["screen"]["battles"], c["screen"]["at_most"]), (462, 1287))
        self.assertTrue(any(x.startswith("screen: 462 to 1,287 battles") for x in lines), lines)
        c, lines = self.lines_of(one, dict(opts, place_when="needed"))
        self.assertTrue(any(x.startswith("screen: 0, or 3,861 battles") for x in lines), lines)
        c, lines = self.lines_of(dict(one, screen_bound=True), opts)
        self.assertTrue(any(x.startswith("screen: at most 1,287 battles") for x in lines), lines)
        c = run_cost.count(dict(one, twin_teams=2), opts)["screen"]  # twins add to the upper count only
        self.assertEqual((c["battles"], c["at_most"], c["tasks"]), (462, 1287 + 68, 1287 + 68))
        c = run_cost.count(dict(one, screen_open=[]), opts)["screen"]  # empty: as without
        self.assertEqual((c["battles"], c["at_most"]), (462, 462))

    def test_plan_shape_flags_mixed_unit_counts(self):
        from unittest import mock
        from tools import lineup
        for sizes, flag in (([5, 5], False), ([5, 6], True)):
            with mock.patch.object(lineup, "team_units", side_effect=lambda tpl, t: range(t)), \
                    mock.patch.object(lineup, "twin_heroes", return_value=[]):
                shape = lineup.plan_shape(None, sizes, [1], {1: list(range(13))}, 20, 1, 0)
            self.assertEqual(shape["screen_bound"], flag)
            self.assertEqual(shape["screen"], [math.comb(13, max(sizes))])

    def test_host_key_does_not_depend_on_the_node_name(self):
        from unittest import mock
        keys = set()
        for node in ("a.local", "b-5g.lan"):
            with mock.patch("platform.node", return_value=node):
                keys.add(run_cost.host_key())
        self.assertEqual(len(keys), 1)
        self.assertNotIn("local", keys.pop())

    def test_host_key_parts(self):
        from unittest import mock
        with mock.patch("platform.machine", return_value="arm64"), mock.patch("os.cpu_count", return_value=10), \
                mock.patch("os.sysconf", side_effect=lambda n: {"SC_PAGE_SIZE": 16384, "SC_PHYS_PAGES": 2**20}[n]):
            self.assertEqual(run_cost.host_key(), "arm64:10:16GiB")
        with mock.patch("platform.machine", return_value="x86_64"), mock.patch("os.cpu_count", return_value=4), \
                mock.patch("os.sysconf", side_effect=ValueError):
            self.assertEqual(run_cost.host_key(), "x86_64:4")

    def test_the_rates_of_the_two_engines_are_kept_apart(self):
        from unittest import mock
        from gamelab import luajit
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rates.json"
            with mock.patch.object(luajit, "selected", return_value=False):
                stock = run_cost.host_key()
            self.assertNotIn("luajit", stock)  # an entry of the time before SIM-23 is the stock engine's
            run_cost.save_rates(path, stock, {"team": 2.0})
            with mock.patch.object(luajit, "selected", return_value=True):
                self.assertEqual(run_cost.load_rates(path, run_cost.host_key())[1], "reference")
                run_cost.save_rates(path, run_cost.host_key(), {"team": 0.5})
                self.assertEqual(run_cost.load_rates(path, run_cost.host_key())[0]["team"], 0.5)
            self.assertEqual(run_cost.load_rates(path, stock)[0]["team"], 2.0)


class RecordSitesCheckTest(unittest.TestCase):
    """The per-run record check of RealRunsTest, on synthetic runs (no store)."""
    OPTS = dict(REC, place_when="needed")
    RECS = [2, 5]

    def run_check(self, played, opts=None, recs=None):
        opts = opts or self.OPTS
        recs = self.RECS if recs is None else recs
        c = run_cost.count(dict(REC_SHAPE, stages=len(recs), records=recs, record_teams=[1] * len(recs)), opts)
        check_record_sites(self, defaultdict(int, played), c, recs, opts)
        return c

    def test_needed_accepts_whole_stages(self):
        c = self.run_check({})
        self.assertEqual(c["record"]["battles"], 0)
        for n in (0, 2 * 3, 5 * 3, 7 * 3):  # none, stage 1, stage 2, both
            self.run_check({"record": n})

    def test_needed_rejects_a_partial_stage_or_too_many(self):
        for n in (1, 7, 22):
            with self.assertRaises(AssertionError, msg=n):
                self.run_check({"record": n})

    def test_needed_search_and_team_stay_at_most(self):
        c = run_cost.count(dict(REC_SHAPE, stages=2, records=self.RECS, record_teams=[1, 1]), self.OPTS)
        self.run_check({"record": 6, "record-search": c["record-search"]["at_most"]})
        with self.assertRaises(AssertionError):
            self.run_check({"record": 6, "record-team": c["record-team"]["at_most"] + 1})

    def test_always_needs_the_exact_count(self):
        o = dict(REC, place_when="always")
        self.run_check({"record": 21}, o)
        for n in (0, 6, 15):
            with self.assertRaises(AssertionError):
                self.run_check({"record": n}, o)



def check_record_sites(tc, played, c, recs, opts, run_id=""):
    """OPT-26: the played record battles against `c` (`run_cost.count`). Always: the sum of the stages' own counts
    (`recs` candidates x seeds each). Under `--place-when needed` `count` sets `battles` 0, but a stage plays its candidates
    unless a ranked team already wins every seed, so the played number is the sum over some of the stages (0 and
    `at_most` included); search and team stay at most `at_most`."""
    cr = c.get("record", {"battles": 0, "at_most": 0})
    if opts.get("place_when") == "needed":
        sums = {0}
        for n in recs:
            sums |= {x + n * opts["seeds"] for x in sums}
        tc.assertIn(played["record"], sums, f"{run_id}: record {played['record']} not a sum of whole stages {recs}")
        tc.assertLessEqual(played["record"], cr["at_most"], f"{run_id}: record")
    else:
        tc.assertEqual(played["record"], cr["battles"], run_id)
    for s, more in (("record-search", 2), ("record-team", 1)):  # idle workers play ahead in a search, up to as much again
        tc.assertLessEqual(played[s], more * c.get(s, {"at_most": 0})["at_most"], f"{run_id}: {s}")


class StoredRuns(unittest.TestCase):
    """No tests of its own: the comparison that RealRunsTest and TwinScreenTest share."""

    def finished_runs(self, con):
        return con.execute("SELECT run_id, options, argv FROM runs WHERE tool = 'lineup' AND finished_at IS NOT NULL"
                           " AND options IS NOT NULL AND json_extract(options, '$.search_budget') IS NULL").fetchall()

    def ends_early(self, run_id, opts, played, teams, artifacts, recs, rec_teams):
        """Whether a run fits `run_cost.count` whose stages end their placement at the first full win (OPT-82). Nothing tells how much of a
        screen it left out, so its teams count with the most that a stage has room for: 13 squares, a camp pet of two units. The sites
        `team` and `record` are exact as ever, the others at most."""
        placed = sum(min(opts["place"], opts["top"], n) for n in teams)
        shape = {"stages": len(teams), "teams": max(teams), "stage_teams": teams, "artifacts": artifacts, "records": recs, "record_teams": rec_teams,
                 "screen": [max(math.comb(13, k) for k in range(14))] * placed, "twin_teams": placed,
                 "pet_screen": [math.perm(13 - opts["size"], 2)] * placed}
        c = run_cost.count(shape, {**opts, "lower": [lineup_seeds.LOWER] * len(teams) if opts["lower_formations"] == "on" else []})
        check_record_sites(self, played, c, recs, opts, run_id)
        most = {s: n["at_most"] * (2 if s in ("search", "pet-search", "record-search") else 1) for s, n in c.items()}  # idle workers play ahead
        good = played["team"] == c["team"]["battles"] and all(n <= most.get(s, 0) for s, n in played.items())
        if not good:
            print(f"{run_id}: at most {most}, played {dict(played)}")
        return good

    def matching(self, con, runs):
        """How many of `runs` played what `run_cost.count` says; prints each one that did not."""
        ok = runs_with_pets = runs_with_records = 0
        for run_id, options, argv in runs:
            opts = json.loads(options)
            self.assertIn(opts["place_search"], ("squares", "all", "swap"))
            played = defaultdict(int)
            teams, arts, screen = defaultdict(set), defaultdict(set), defaultdict(lambda: defaultdict(list))
            rec_units, rec_teams = defaultdict(lambda: defaultdict(int)), defaultdict(set)  # OPT-26, per stage
            for site, stage, tkey, art, units in con.execute(
                    "SELECT s.site, s.stage, b.team_key, b.artifact_id, b.units FROM sightings s"
                    " JOIN battles b USING (battle_key) WHERE s.run_id = ?", (run_id,)):
                played[site] += 1
                if site == "team":
                    teams[stage].add(tkey)
                elif site == "artifact":
                    arts[stage].add(art)
                elif site == "record":
                    rec_units[stage][units] += 1
                    rec_teams[stage].add(tkey)
                elif site == "screen":
                    # as tools.lineup does: camp pets (kind "pet") hold squares and are no unit of the team
                    screen[stage][tkey].append([u for u in json.loads(units) if u[0] != "pet"])
            if set(played) == {"flip"}:  # `--flip --team` ranks changes to one given team: no search, so nothing to estimate
                args = json.loads(argv)
                self.assertTrue({"--flip", "--team"} <= set(args), f"{run_id}: only flip battles, but no --flip --team")
                ok += 1
                continue
            stages = sorted(teams)
            if "lower_formations" in opts:
                for s in stages:  # each candidate is played exactly `seeds` times
                    self.assertEqual(set(rec_units[s].values()) - {opts["seeds"]}, set(), f"{run_id}: record seeds")
                ok += self.ends_early(run_id, opts, played, [len(teams[s]) for s in stages], max(len(arts[s]) for s in stages),
                                      [len(rec_units[s]) for s in stages], [len(rec_teams[s]) for s in stages])
                continue
            n_teams = {len(teams[s]) for s in stages}
            n_arts = {len(arts[s]) for s in stages} or {0}
            self.assertEqual((len(n_teams), len(n_arts)), (1, 1), f"{run_id}: stages differ")
            sizes, twin_teams = [], 0
            for s in stages:
                for tkey, battles in screen[s].items():
                    units = len(battles[0])
                    free = len({u[2] for b in battles for u in b})
                    base = math.comb(free, units)
                    extra = len(battles) - base
                    self.assertTrue(0 <= extra <= run_cost.TWIN_AT_MOST, f"{run_id}: screen extra {extra}")
                    sizes.append(base)
                    twin_teams += extra > 0
            shape = {"stages": len(stages), "teams": n_teams.pop(), "screen": sizes, "artifacts": n_arts.pop(),
                     "twin_teams": twin_teams}
            # OPT-27 pet sites: per team with pet battles, the screen is perm(spare, pets) - 1 (spare = the stage's
            # distinct squares in the run minus the team's other units)
            pet_screen, pet_teams = [], set()
            by_team = defaultdict(lambda: {"pet-screen": 0, "pet-search": 0, "pets": 0, "others": 0})
            squares = defaultdict(set)
            for site, stage, tkey, units in con.execute(
                    "SELECT s.site, s.stage, b.team_key, b.units FROM sightings s JOIN battles b USING (battle_key)"
                    " WHERE s.run_id = ? AND s.site IN ('screen', 'pet-screen', 'pet-search')", (run_id,)):
                us = json.loads(units)
                squares[stage].update(u[2] for u in us)
                if site != "screen":
                    t = by_team[(stage, tkey)]
                    t[site] += 1
                    t["pets"] = sum(u[0] == "pet" for u in us)
                    t["others"] = sum(u[0] != "pet" for u in us)
            for (stage, tkey), t in sorted(by_team.items()):
                expect = math.perm(max(0, len(squares[stage]) - t["others"]), t["pets"]) - 1
                pet_screen.append(expect)
                want = 0 if opts.get("pet_top", 0) == 0 else expect
                self.assertEqual(t["pet-screen"], want, f"{run_id}: pet-screen of {tkey}")
            if opts.get("pet_search", "off") != "squares":
                self.assertEqual(by_team, {}, f"{run_id}: pet battles without --pet-search squares")
                self.assertEqual((played["pet-screen"], played["pet-search"]), (0, 0))
            if pet_screen:
                runs_with_pets += 1
                self.assertLessEqual(len(pet_screen), shape["stages"] * min(opts["place"], opts["top"], shape["teams"]))
                shape["pet_screen"] = pet_screen
            recorded = opts.get("seed_from") == "records"
            if recorded:
                for s in stages:  # each candidate is played exactly `seeds` times
                    self.assertEqual(set(rec_units[s].values()) - {opts["seeds"]}, set(), f"{run_id}: record seeds")
                shape["records"] = [len(rec_units[s]) for s in stages]
                shape["record_teams"] = [len(rec_teams[s]) for s in stages]
            else:
                self.assertEqual((played["record"], played["record-search"], played["record-team"]), (0, 0, 0))
            runs_with_records += recorded and sum(shape.get("records", ())) > 0
            c = run_cost.count(shape, opts)
            if not opts.get("place", 0):  # nothing is placed (SIM-18): no placement site is counted, none is played
                self.assertEqual(set(c), {"team"})
                c = {**c, **{k: {"battles": 0, "at_most": 0} for k in ("screen", "artifact", "search")}}
                self.assertEqual((played["all"], played["swap"]), (0, 0), f"{run_id}: placement battles without place")
            if recorded:
                check_record_sites(self, played, c, shape.get("records", ()), opts, run_id)
            if pet_screen:
                self.assertLessEqual(played["pet-search"], 2 * c["pet-search"]["at_most"])
            else:
                self.assertEqual((played["pet-screen"], played["pet-search"]), (0, 0))
            if opts.get("place_when") == "needed":  # nothing is played unless a team needs it: 0, or the full count
                # with twin teams the played screen is the exact base count plus 0 to 34 twin placements per team
                placed_ok = ((played["screen"] == 0 or sum(sizes) <= played["screen"] <= c["screen"]["at_most"])
                             and (played["artifact"] <= c["artifact"]["at_most"]
                                  and played["artifact"] % (shape["artifacts"] * opts["seeds"] or 1) == 0
                                  if recorded else played["artifact"] in (0, c["artifact"]["at_most"])))
            else:  # "always", or absent in older runs: every placement battle is played (the twins' number is the field's)
                placed_ok = (c["screen"]["battles"] <= played["screen"] <= c["screen"]["at_most"]
                             and (c["artifact"]["battles"] <= played["artifact"] <= c["artifact"]["at_most"]
                                  if recorded else played["artifact"] == c["artifact"]["battles"]))
            for site in ("all", "swap"):  # the whole-order and swap searches: exactly the counted battles, or none
                if site in c:
                    placed_ok = placed_ok and played[site] in (0, c[site]["at_most"]) \
                        and (opts.get("place_when") == "needed" or played[site] == c[site]["battles"])
                else:
                    placed_ok = placed_ok and played[site] == 0
            # before SIM-23 phase 2 played the seeds of phase 1 again
            again = shape["stages"] * min(opts["top"], shape["teams"]) * min(opts["phase1_seeds"], opts["seeds"])
            good = (played["team"] in (c["team"]["battles"], c["team"]["battles"] + again) and placed_ok
                    and played["search"] <= 2 * c["search"]["at_most"])
            if not good:
                print(f"{run_id}: counted {c}, played {dict(played)}")
            ok += good
        print(f"{ok} of {len(runs)} runs: counts match")
        print(f"runs with pet sites: {runs_with_pets}")
        print(f"runs with record sites: {runs_with_records}")
        return ok


class RealRunsTest(StoredRuns):
    def test_counts_match_played(self):
        wd = paths.work_dir()  # the store as the tools find it; tests/conftest.py points GAMELAB_HISTORY_DIR elsewhere
        db = (wd if (wd / "captures").is_dir() else paths.main_checkout().parent / paths.WORK_DIR_NAME) \
            / "history" / "battles.db"
        if not db.exists():
            self.skipTest(f"no history store at {db}")
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        runs = self.finished_runs(con)
        if not runs:
            self.skipTest("no finished lineup run in the store")
        self.assertEqual(self.matching(con, runs), len(runs))


class EarlyRunTest(StoredRuns):
    """A run of the made-up world whose placement ends at its first full win (OPT-82), from the history it logs."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        losing = [[*u, None] for u in test_hard_search.LOSES]
        doc = test_hard_search.Main().run_("--history", "on", "--place-moves", "60", "--seed-max", "0", env={"GAMELAB_HISTORY_DIR": tmp.name},
                                           patches=[(lineup, "captures_digest", lambda *a: "d")],
                                           setup=lambda _: world.store(("a", losing))(Path(tmp.name)))[2]
        self.sites = doc["inputs"]["cost"]["sites"]
        self.con = sqlite3.connect(Path(tmp.name) / "battles.db")
        self.addCleanup(self.con.close)

    def matches(self):
        runs = self.finished_runs(self.con)
        self.assertEqual(len(runs), 1)
        return self.matching(self.con, runs) == 1

    def more(self, site):
        """One more battle of `site` than the run played, of a team that it has."""
        self.con.execute("INSERT INTO sightings (battle_key, run_id, pid, seq, source, site, stage) SELECT battle_key, run_id, 0, 0, source, ?, stage "
                         "FROM sightings LIMIT 1", (site,))

    def test_it_is_judged_and_fits(self):
        self.assertTrue({"team", "record", "screen", "confirm"} <= set(self.sites), self.sites)
        self.assertTrue(self.matches())

    def test_a_wrong_number_of_team_or_record_battles_is_refused(self):
        self.more("team")
        self.assertFalse(self.matches())
        self.con.rollback()
        self.more("record")
        with self.assertRaises(AssertionError):
            self.matches()

    def test_more_than_the_most_is_refused(self):
        self.more("swap")  # a site that this run does not have
        self.assertFalse(self.matches())


class TwinScreenTest(StoredRuns):
    """A made-up run in a database in memory: one stage, one team of 6 units (the twins 1 and 6), a field of 8 free
    squares, one seed. The screen is C(8,6) = 28 battles plus the field's twin placements."""
    OPTS = dict(DEFAULT, seeds=1, top=1, place=1, place_when="always")

    def matches(self, twins, opts=None, artifacts=1):
        """Whether the run matches with `twins` twin placements and `artifacts` artifact battles (1 is right)."""
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript("CREATE TABLE runs (run_id, tool, options, argv, finished_at);"
                          "CREATE TABLE battles (battle_key INTEGER PRIMARY KEY, team_key, artifact_id, units);"
                          "CREATE TABLE sightings (run_id, battle_key, site, stage);")
        con.execute("INSERT INTO runs VALUES ('r', 'lineup', ?, '[]', 1)", (json.dumps(opts or self.OPTS),))
        orders = list(itertools.combinations(range(1, 9), 6))
        orders += [o[::-1] for o in orders[:twins]]  # another order on squares the screen already has
        for site, slots in ([("team", orders[0])] * 2 + [("screen", o) for o in orders]
                            + [("artifact", orders[0])] * artifacts):
            units = json.dumps([["hero", i, sq] for i, sq in enumerate(slots, 1)])
            key = con.execute("INSERT INTO battles (team_key, artifact_id, units) VALUES ('t', 1, ?)", (units,)).lastrowid
            con.execute("INSERT INTO sightings VALUES ('r', ?, ?, 's')", (key, site))
        return self.matching(con, self.finished_runs(con)) == 1

    def test_twin_placements_follow_the_field(self):  # 34 only on the 13 squares of a stage; 14 on a field of 9
        for when in ("always", "needed"):
            for twins in (0, 14, 26):
                self.assertTrue(self.matches(twins, dict(self.OPTS, place_when=when)), (when, twins))

    def test_a_wrong_artifact_count_is_still_refused(self):
        self.assertFalse(self.matches(14, artifacts=2))


if __name__ == "__main__":
    unittest.main()
