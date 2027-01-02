"""OPT-28 step 6: `--fit MINUTES` (run_cost.choose, tools.lineup, tools.stage_pngs). Synthetic, no game data."""
import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_stage_pngs import fake_infos
from tools import lineup, run_cost
from tools import stage_pngs as sp

TOTALS = {"quick": (10, 60), "standard": (30, 600), "thorough": (100, 3000)}  # seconds, (low, high)


def parser(argv):
    ap = argparse.ArgumentParser()
    lineup.add_run_options(ap)
    ns = ap.parse_args(argv)
    return ap, ns


class Choose(unittest.TestCase):
    def test_largest_whose_upper_fits(self):
        self.assertEqual(run_cost.choose(1, TOTALS)[0], "quick")  # 60 s fits exactly
        self.assertEqual(run_cost.choose(10, TOTALS)[0], "standard")
        self.assertEqual(run_cost.choose(49.9, TOTALS)[0], "standard")

    def test_everything_fits_chooses_standard_never_thorough(self):
        self.assertEqual(run_cost.choose(600, TOTALS)[0], "standard")
        self.assertEqual(run_cost.choose(600, {"thorough": (0, 0)})[0], "quick")  # not a candidate

    def test_nothing_fits_runs_quick_and_says_so(self):
        eff, why = run_cost.choose(0.5, TOTALS)
        self.assertEqual(eff, "quick")
        self.assertIn("does not fit", why)


class RealShape(unittest.TestCase):
    """`choose` on totals from `count` + `estimate` of a realistic shape (1 stage, 2,002 teams, screen [462], 12
    artifacts, 10 workers, reference rates), not made-up seconds."""
    SHAPE = {"stages": 1, "teams": 2002, "screen": [462], "artifacts": 12, "twin_teams": 0}

    def totals(self):
        base = {"seeds": 3, "phase1_seeds": 1, "top": 20, "size": 5}
        out = {}
        for name, eff in lineup.EFFORTS.items():
            o = {**base, **eff}
            shape = {**self.SHAPE, "screen": self.SHAPE["screen"] * min(o["place"], 1)}
            c = run_cost.count(shape, o)
            out[name] = tuple(run_cost.estimate(c, run_cost.REFERENCE_RATES, 10)["total"])
        return out

    def test_standard_costs_more_than_quick(self):
        t = self.totals()
        self.assertGreater(t["standard"][1], t["thorough"][1])  # at most: a screen may play every seed (OPT-82)
        self.assertLess(t["quick"][1], t["standard"][1])

    def test_generous_allowance_chooses_standard(self):
        t = self.totals()
        self.assertEqual(run_cost.choose(t["thorough"][1] / 60 + 10, t)[0], "standard")  # never thorough

    def test_tight_allowance_chooses_quick(self):
        t = self.totals()
        self.assertEqual(run_cost.choose((t["quick"][1] + 1) / 60, t)[0], "quick")


class Usage(unittest.TestCase):
    def check(self, argv):
        ap, ns = parser(argv)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            lineup.check_fit(ap, ns)

    def test_conflicts(self):
        for extra in (["--effort", "quick"], ["--place-when", "always"], ["--place-search", "all"], ["--place", "1"],
                      ["--place-top", "2"], ["--place-moves", "5"]):
            self.check(["--fit", "5", *extra])

    def test_pet_options_are_not_effort_options(self):  # OPT-27: --pet-top 0 goes with --fit
        ap, ns = parser(["--fit", "5", "--pet-top", "0", "--pet-search", "off"])
        lineup.check_fit(ap, ns)

    def test_not_positive(self):
        self.check(["--fit", "0"])
        self.check(["--fit", "-3"])

    def test_alone_is_fine_and_leaves_the_key_out(self):
        ap, ns = parser(["--fit", "5"])
        lineup.check_fit(ap, ns)
        lineup.resolve_effort(ns)
        self.assertEqual(ns.effort, "standard")
        self.assertNotIn("fit", lineup.RESULT_OPTIONS)
        self.assertNotIn("--fit", lineup.run_argv(ns))


class Totals(unittest.TestCase):
    def test_no_rates_uses_reference_and_says_so(self):
        ns = parser([])[1]
        lineup.resolve_effort(ns)
        ns.workers = 2
        with tempfile.TemporaryDirectory() as t:
            totals, source = lineup.effort_totals(ns, None, [], [], {}, 5, 0, Path(t) / "rates.json")
        self.assertEqual(set(totals), set(lineup.EFFORTS))
        self.assertIn("reference", source)
        name, lines = lineup.fit_lines(5, totals, source)
        self.assertIn("reference", lines[0])
        self.assertEqual(len(lines), 3)  # the choice, quick, standard


def plan(std, others):
    return {"seconds": {"total": std}, "counts": {}, "lines": [], "rates_source": "reference rates",
            "others": {n: {"seconds": s} for n, s in others.items()}}


PLAN_SET = plan((30, 600), {"quick": (10, 60), "thorough": (100, 3000)})


def run_fit(argv, saved, plan_doc=PLAN_SET):
    """stage_pngs.main with `--fit` on synthetic stages; returns (out, lineup calls, args seen by the key)."""
    calls, keyed = [], []
    with tempfile.TemporaryDirectory() as t:
        by_effort = {}

        def infos_for(effort):
            """`saved` is a list (every effort alike) or {effort: list}: saved results are per effort's keys."""
            flags = saved.get(effort, saved.get("standard")) if isinstance(saved, dict) else saved
            if effort not in by_effort:
                by_effort[effort] = fake_infos(Path(t) / effort, flags)
            return by_effort[effort]

        def fake_lineup(a, on_plan=None, **kw):
            calls.append(a)
            if on_plan:
                on_plan(plan_doc)
            if "--plan" not in a:
                Path(a[a.index("--json") + 1]).write_text(json.dumps({"stages": {}}), encoding="utf-8")
            return 0

        def fake_infos_fn(stages, args, ctx, shared=True):
            keyed.append((args.effort, dict(ctx["opts"])))
            return infos_for(args.effort)

        out = io.StringIO()
        env = {"GAMELAB_WORK_DIR": str(t), "GAMELAB_KEEP_AWAKE": "0", "GAMELAB_PROGRESS_SECS": "0"}
        ctx = {"caps": [], "data": None, "account": None, "tpl_hash": "", "digest": "",
               "opts": {}}
        with mock.patch.dict(os.environ, env), mock.patch.object(sp, "_context", return_value=ctx), \
                mock.patch.object(sp, "stage_infos", fake_infos_fn), mock.patch.object(lineup, "main", fake_lineup), \
                mock.patch.object(sp, "_draw"), contextlib.redirect_stdout(out):
            sp.main(argv)
    return out.getvalue(), calls, keyed


class StagePngs(unittest.TestCase):
    def test_allowance_is_divided_by_stages_to_search(self):
        # per stage: quick <= 60 s, standard <= 600 s, thorough <= 3000 s
        out, calls, _ = run_fit(["1", "2", "3", "--fit", "30"], [False, False, True])  # 2 to search: 15 min each
        # 2 stages to search under each candidate: totals quick 2 min, standard 20 min
        self.assertIn("fit 30 min in all, stages to search: quick 2, standard 2", out)
        self.assertIn("standard: its upper estimate 20m 00s fits", out)

    def test_other_division_changes_the_choice(self):
        out, calls, _ = run_fit(["1", "2", "3", "--fit", "30"], [False, False, False])  # 3 x 10 min = 30: standard fits
        self.assertIn("standard: its upper", out)
        out, calls, _ = run_fit(["1", "2", "3", "--fit", "29"], [False, False, False])  # 30 min does not: quick (6 min)
        self.assertIn("quick: its upper", out)

    def test_generous_allowance_chooses_standard_never_thorough(self):
        out, calls, keyed = run_fit(["1", "--fit", "600"], [False])
        search = [c for c in calls if "--plan" not in c]
        for c in calls:
            self.assertNotIn("--fit", c)
        self.assertEqual(search[0][search[0].index("--effort") + 1], "standard")
        self.assertEqual(keyed[-1][0], "standard")
        self.assertNotIn("thorough", out)

    def test_standard_fully_saved_chooses_standard(self):
        saved = {"standard": [True, True], "quick": [False, False]}
        out, calls, keyed = run_fit(["1", "2", "--fit", "1"], saved)
        self.assertIn("standard: its upper estimate 0s fits", out)
        self.assertEqual(keyed[-1][0], "standard")

    def test_tight_allowance_chooses_quick(self):
        out, calls, keyed = run_fit(["1", "--fit", "2"], [False])  # standard 10 min does not fit, quick 1 min does
        self.assertIn("quick: its upper estimate 1m 00s fits", out)
        self.assertEqual(keyed[-1][0], "quick")

    def test_stages_to_search_are_counted_under_each_efforts_keys(self):
        # standard saved for stage 1 only: 1 stage to search under standard (10 min), 2 under quick (2 min)
        saved = {"standard": [True, False], "quick": [False, False]}
        out, calls, keyed = run_fit(["1", "2", "--fit", "50"], saved)
        self.assertIn("stages to search: quick 2, standard 1", out)
        self.assertEqual(keyed[-1][0], "standard")

    def test_nothing_fits_runs_quick(self):
        out, calls, keyed = run_fit(["1", "--fit", "0.1"], [False])
        self.assertIn("does not fit", out)
        search = [c for c in calls if "--plan" not in c]
        self.assertEqual(search[0][search[0].index("--effort") + 1], "quick")

    def test_nothing_to_search_nothing_to_choose(self):
        out, calls, _ = run_fit(["1", "--fit", "5"], [True])
        self.assertIn("nothing to choose", out)
        self.assertEqual(calls, [])

    def test_fit_not_in_the_key(self):
        _, _, k1 = run_fit(["1", "--fit", "60"], [False])
        ns = lineup.resolve_effort(parser(["--effort", "standard"])[1])
        explicit = sp._opts(ns)
        self.assertEqual(k1[-1][1], explicit)
        self.assertNotIn("fit", explicit)
        args = ("t", "d", "p", "c", True, {"uid": 1})
        self.assertEqual(sp.result_key(1, k1[-1][1], (1, 2, "m"), *args), sp.result_key(1, explicit, (1, 2, "m"), *args))

    def test_usage_error(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            sp.main(["1", "--fit", "5", "--effort", "quick"])


if __name__ == "__main__":
    unittest.main()
