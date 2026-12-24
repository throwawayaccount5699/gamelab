"""tools.check_hits: the hero teams it plays (OPT-60 step 4).

Why: the damage hooks MakeHpLossMulti and MakeHpLossDivision are only checked with a nonzero value when a battle
sets one, and the Stellar Ascent field effect sets them from the heroes' quality and season level. `parse_teams` gives
the teams of `--teams` that quality, level and season level; with none of the options the teams are the ones the tool
has always played. Synthetic inputs only: no engine is started (`runtime` is replaced), so this runs on a bare runner.
"""
import contextlib
import io
import unittest
from unittest import mock

from tools import check_hits as C


class Stop(Exception):
    """Raised in place of the engine start: everything a test looks at happens before it."""


def run_main(argv):
    """main(argv) up to the engine start. Returns (exit code or None, stderr, the calls of parse_teams)."""
    err = io.StringIO()
    with mock.patch.object(C, "runtime", side_effect=Stop) as runtime, \
            mock.patch.object(C, "parse_teams", wraps=C.parse_teams) as parse, contextlib.redirect_stderr(err):
        try:
            C.main(argv)
        except Stop:
            return None, err.getvalue(), parse.call_args_list
        except SystemExit as e:
            if runtime.called:
                raise AssertionError("the engine was started before the exit")
            return e.code, err.getvalue(), parse.call_args_list
    raise AssertionError("main returned without starting the engine")


class ParseTeams(unittest.TestCase):
    def test_no_option_gives_the_teams_main_built_inline(self):
        spec = "1-5,6-10,11-15"
        inline = [[{"tid": t, "level": 100, "quality": 4} for t in range(int(lo), int(hi) + 1)]
                  for lo, hi in (r.split("-") for r in spec.split(","))]
        self.assertEqual(C.parse_teams(spec), inline)
        self.assertEqual([len(t) for t in inline], [5, 5, 5])

    def test_quality_and_ep_level_are_set_on_every_hero(self):
        teams = C.parse_teams("1-3,4-6", level=240, quality=17, ep_level=670)
        self.assertEqual([[h["tid"] for h in t] for t in teams], [[1, 2, 3], [4, 5, 6]])
        for h in (h for t in teams for h in t):
            self.assertEqual(h, {"tid": h["tid"], "level": 240, "quality": 17, "epLevel": 670})

    def test_ep_level_is_left_out_when_not_given_and_zero_is_kept(self):
        self.assertTrue(all("epLevel" not in h for t in C.parse_teams("1-5") for h in t))
        self.assertEqual([h["epLevel"] for h in C.parse_teams("1-2", ep_level=0)[0]], [0, 0])

    def test_level_or_quality_below_one_raises(self):
        for kw in ({"level": 0}, {"level": -1}, {"quality": 0}, {"quality": -3}):
            with self.assertRaises(ValueError, msg=kw):
                C.parse_teams("1-5", **kw)

    def test_a_bad_range_raises_naming_the_text(self):
        for spec, bad in (("5-1", "5-1"), ("1-5,9-6", "9-6"), ("a-b", "a-b"), ("1-x", "1-x"), ("7", "7"),
                          ("1-2-3", "1-2-3"), ("1-5,", ""), ("", "")):
            with self.assertRaises(ValueError, msg=spec) as cm:
                C.parse_teams(spec)
            self.assertIn(repr(bad), str(cm.exception), spec)

    def test_a_range_of_one_hero_is_a_team(self):
        self.assertEqual(C.parse_teams("7-7"), [[{"tid": 7, "level": 100, "quality": 4}]])


class Options(unittest.TestCase):
    def test_no_option_passes_the_default_teams_and_nothing_else(self):
        code, _, calls = run_main([])
        self.assertIsNone(code)
        self.assertEqual(calls, [mock.call("1-5,6-10,11-15")])

    def test_the_three_options_reach_parse_teams(self):
        code, _, calls = run_main(["--teams", "1-3,4-6", "--level", "240", "--quality", "17", "--ep-level", "670"])
        self.assertIsNone(code)
        self.assertEqual(calls, [mock.call("1-3,4-6", level=240, quality=17, ep_level=670)])
        code, _, calls = run_main(["--quality", "17", "--ep-level", "670"])
        self.assertEqual(calls, [mock.call("1-5,6-10,11-15", quality=17, ep_level=670)])

    def test_ep_level_zero_is_passed_not_dropped(self):
        code, _, calls = run_main(["--ep-level", "0"])
        self.assertIsNone(code)
        self.assertEqual(calls, [mock.call("1-5,6-10,11-15", ep_level=0)])

    def test_zero_or_negative_level_or_quality_exits_2(self):
        for argv in (["--level", "0"], ["--level", "-1"], ["--quality", "0"], ["--quality", "-3"]):
            code, err, _ = run_main(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("1 or more", err, argv)

    def test_probe_sets_its_own_teams(self):
        code, _, calls = run_main(["--probe", "lockhp", "--teams", "1-3"])
        self.assertIsNone(code)
        self.assertEqual(calls, [mock.call(C.PROBE_TEAMS)])
        teams = C.parse_teams(C.PROBE_TEAMS)
        self.assertEqual(len(teams), 40)
        self.assertTrue(all(h["level"] == 100 and h["quality"] == 4 and "epLevel" not in h for t in teams for h in t))

    def test_probe_refuses_the_three_options(self):
        for opt in (["--level", "240"], ["--quality", "17"], ["--ep-level", "670"], ["--ep-level", "0"]):
            code, err, calls = run_main(["--probe", "lockhp", *opt])
            self.assertEqual(code, 2, opt)
            self.assertIn("--probe", err, opt)
            self.assertEqual(calls, [], opt)

    def test_a_bad_range_exits_2_naming_the_text(self):
        for spec in ("5-1", "a-b", "7", "1-5,x-9"):
            code, err, _ = run_main(["--teams", spec])
            self.assertEqual(code, 2, spec)
            self.assertIn(repr(spec.split(",")[-1]), err, spec)


if __name__ == "__main__":
    unittest.main()
