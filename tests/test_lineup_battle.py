"""OPT-32 step 2: `tools.lineup --battle GROUP[:RULE]` on the fake world of tests/test_lineup_main.py.

Synthetic: `group_info`, `group_cells` and `host.default_ults` are patched (no game config); the checks are the ones
before any battle (what is rejected) and what an accepted run hands to the workers (the profiled BtData, the group as
the stage key, no daily buff, ults from the group's default).
"""
import contextlib
import io
import os
import unittest
from unittest import mock

from gamelab.sim import host, search_key
from tests import test_lineup_main as tm
from tests.test_lineup_history import Base
from tests.test_lineup_squares import CELLS
from tools import lineup

MODE, STD = 14, 3
INFO = {10: (MODE, 1), 11: (MODE, 1), 12: (MODE, 1), 20: (15, 1), 30: (MODE, 2), 31: (MODE, 3)}
ULTS = {10: "auto", 11: "auto", 12: "backstage", 20: "auto"}


STAGE_ARGV = tm.base_argv


def battle_argv(out):
    """base_argv without --stage and --buff-date (a battle run takes neither)."""
    a = STAGE_ARGV(out)
    for flag in ("--stage", "--buff-date"):
        i = a.index(flag)
        del a[i:i + 2]
    return a


def go(*extra, seen=None, patch=()):
    """tools.lineup.main on the fakes with `extra` argv: (rc, stdout, stderr, document); SystemExit is returned as rc."""
    profiled = []
    spy = lambda data, mode, std: profiled.append((mode, std)) or _strip(data)

    def init(work, data_bytes, *a, **k):
        if seen is not None:
            seen.append(tm.BtData.FromString(data_bytes))
        return tm.fake_init(work, data_bytes, *a, **k)

    patches = ((lineup, "group_info", lambda lua, g: INFO.get(g, (None, 0))),
               (lineup, "group_cells", lambda lua, g, f=1: dict(CELLS)),
               (host, "default_ults", lambda lua, g: (ULTS[g], INFO[g][0])),
               (lineup, "battle_profile", spy), (lineup, "_init", init), (tm, "base_argv", battle_argv),
               (lineup, "need_hotupdate_pack", lambda what, fail: None), *patch)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            rc, out, doc = tm.run(extra, patches=patches)
        except SystemExit as e:
            rc, out, doc = e.code, "", None
    return rc, out, err.getvalue(), doc, profiled


def _strip(data):
    d = type(data).FromString(data.SerializeToString())
    del d.self.players[0].buffs[:]
    return d


class Accepted(unittest.TestCase):
    def test_one_group(self):
        seen = []
        rc, out, _, doc, profiled = go("--battle", "10", "--std-level", str(STD), seen=seen)
        self.assertEqual(rc, 0)
        self.assertEqual(profiled, [(MODE, STD)])
        self.assertEqual(len(seen[0].self.players[0].buffs), 0)  # profiled, and no daily buff put back
        self.assertIn("a battle run plays no daily buff", out)
        i = doc["inputs"]
        self.assertEqual(i["battle"], {"kind": "battle", "std_level": STD, "mode": MODE})
        self.assertEqual(i["stages"], [10])
        self.assertEqual(i["ults"], "auto")
        self.assertEqual(i["buff"]["mode"], "none")
        self.assertEqual(list(doc["stages"]), ["10"])

    def test_rule_with_camp_pets_reserves_pet_squares(self):
        rc, out, _, doc, _ = go("--battle", "10:9")
        self.assertEqual(rc, 0)
        self.assertIn("(10, 9)", out)
        self.assertIn("squares, stage 10: 13 in the map design, 11 free after the pets' [7, 13]", out)

    def test_two_groups_and_kind(self):
        rc, _, _, doc, _ = go("--battle", "10", "--battle", "11:2", "--battle-kind", "dream")
        self.assertEqual(rc, 0)
        self.assertEqual(doc["inputs"]["stages"], [10, 11])
        self.assertEqual(doc["inputs"]["battle"]["kind"], "dream")

    def test_plan(self):
        rc, out, _, doc, _ = go("--battle", "10", "--plan")
        self.assertEqual(rc, 0)
        self.assertIn("plan: effort", out)
        self.assertIn("ults auto", out)

    def test_explicit_ults_wins(self):
        rc, _, _, doc, _ = go("--battle", "10", "--battle", "12", "--ults", "auto")
        self.assertEqual(rc, 0)
        self.assertEqual(doc["inputs"]["ults"], "auto")

    def test_seed_from_auto_is_none(self):
        rc, out, _, _, _ = go("--battle", "10")
        self.assertEqual(rc, 0)
        self.assertNotIn("record candidates", out)


def field_with_stage():
    """A --stage run (the stock argv) given --battle-field: (rc, stdout, stderr)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            rc, out, _ = tm.run(("--battle-field", "2"), patches=((lineup, "need_hotupdate_pack", lambda w, f: None),))
        except SystemExit as e:
            rc, out = e.code, ""
    return rc, out, err.getvalue()


class Rejected(unittest.TestCase):
    def reject(self, *argv, text=None):
        rc, out, err, _, _ = go(*argv)
        self.assertNotIn(rc, (0, None), (rc, out, err))
        self.assertTrue(text in str(rc) + err if text else True, (rc, err))
        self.assertNotIn("teams x", out)  # nothing was played

    def test_neither(self):
        self.reject(text="exactly one of")

    def test_repeated_group(self):
        self.reject("--battle", "10", "--battle", "10:3", text="given twice")

    def test_unknown_group(self):
        self.reject("--battle", "99", text="not in the game's config")

    def test_more_than_one_field(self):
        self.reject("--battle", "30", text="2 fields")
        self.reject("--battle", "30", text="--battle-field")  # OPT-47 step 9: the message names the option

    def test_field_below_one_exits_2(self):
        for k in ("0", "-1"):
            with self.subTest(k=k):
                rc, out, err, _, _ = go("--battle", "30", "--battle-field", k)
                self.assertEqual(rc, 2, err)
                self.assertNotIn("teams x", out)

    def test_field_above_the_count_names_group_and_count(self):
        rc, out, err, _, _ = go("--battle", "30", "--battle-field", "3")
        self.assertEqual(rc, 2, err)
        self.assertIn("BattleGroup 30 has 2 fields", err)
        self.assertNotIn("teams x", out)

    def test_field_above_the_first_groups_count_names_the_first(self):
        rc, out, err, _, _ = go("--battle", "30", "--battle", "31", "--battle-field", "3")
        self.assertEqual(rc, 2, err)
        self.assertIn("BattleGroup 30 has 2 fields", err)
        self.assertNotIn("teams x", out)

    def test_field_with_stage_exits_2(self):
        rc, out, err = field_with_stage()
        self.assertEqual(rc, 2, err)
        self.assertNotIn("teams x", out)

    def test_different_modes(self):
        self.reject("--battle", "10", "--battle", "20", text="different BattleGroup.Mode")

    def test_different_default_ults(self):
        self.reject("--battle", "10", "--battle", "12", text="default ults differ")

    def test_negative_std_level(self):
        self.reject("--battle", "10", "--std-level", "-1", text="--std-level")

    def test_buff_date(self):
        self.reject("--battle", "10", "--buff-date", "now", text="--buff-date")

    def test_seed_from_records(self):
        self.reject("--battle", "10", "--seed-from", "records", text="--seed-from records")

    def test_malformed_specs(self):
        for spec in ("1:", ":0", "a:b", "1:2:3"):
            with self.subTest(spec=spec):
                self.reject("--battle", spec, text="GROUP or GROUP:RULE")

    def test_both_and_std_level_with_stage(self):
        # a stage argv: the main test's own base_argv (it has --stage 1), with the battle flags added
        for extra, text in ((("--battle", "10"), "exactly one of"), (("--std-level", "2"), "--std-level goes with")):
            with self.subTest(extra=extra):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    try:
                        rc, _, _ = tm.run(extra)
                    except SystemExit as e:
                        rc = e.code
                self.assertNotIn(rc, (0, None))
                self.assertIn(text, str(rc) + err.getvalue())


def losing_run(lua, msg, ults=None):
    """Teams holding hero 3 lose with the highest damage; the others win with a little."""
    units = msg["input"]["rounds"][0]["self"]["slotUnits"]
    heroes = {u["unitKey"]["player"]["hid"] for u in units if "player" in u["unitKey"]}
    return {"result": 2 if 3 in heroes else 1, "damage": (1000 if 3 in heroes else 0) + sum(heroes), "battleSecs": 1}


def score_init(work, data_bytes, team, roster_bytes, ults="backstage", log=None, score="win"):
    tm.fake_init(work, data_bytes, team, roster_bytes, ults, log)
    lineup._W["score"] = score


def run_score(*extra, patch=()):
    patches = ((lineup, "group_info", lambda lua, g: INFO.get(g, (None, 0))),
               (lineup, "group_cells", lambda lua, g, f=1: dict(CELLS)),
               (host, "default_ults", lambda lua, g: (ULTS[g], INFO[g][0])),
               (lineup, "battle_profile", lambda data, mode, std: _strip(data)), (lineup, "_init", score_init),
               (host, "run", losing_run), (tm, "base_argv", battle_argv),
               (lineup, "need_hotupdate_pack", lambda what, fail: None), *patch)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            rc, out, doc = tm.run(("--battle", "10", "--size", "2", "--place", "0", "--artifacts", "none", *extra),
                                  patches=patches)
        except SystemExit as e:
            rc, out, doc = e.code, "", None
    return rc, out, err.getvalue(), doc


class Score(unittest.TestCase):
    def teams(self, *extra):
        rc, out, err, doc = run_score("--pool", "1,2,3", *extra)
        self.assertEqual(rc, 0, err)
        return out, [r["team"] for r in doc["stages"]["10"]["ranking"]]

    def test_damage_ranks_the_loser_first_and_win_last(self):
        _, by_damage = self.teams("--score", "damage")
        _, by_win = self.teams()
        self.assertEqual(by_damage[0], [2, 3])
        self.assertEqual(by_win[0], [1, 2])  # the winner leads; the highest-damage loser comes after it
        self.assertEqual(by_win[1:], [[2, 3], [1, 3]])

    def test_damage_place_when_resolves_to_always(self):
        out, _ = self.teams("--score", "damage", "--effort", "quick")
        self.assertEqual(out.count("--score damage: --place-when resolves to always"), 1)
        rc, out, _, doc = run_score("--score", "damage", "--pool", "1,2,3", "--place-when", "always")
        self.assertEqual(rc, 0)
        self.assertNotIn("resolves to always", out)

    def test_history_row_keeps_the_true_result(self):
        tm.fake_init("w", tm.make_data().SerializeToString(), tm.make_team(), {}, "backstage")
        rows = []
        lineup._W.update(score="damage", roster={t: tm._Hero(t).SerializeToString() for t in range(1, 9)})
        with mock.patch.object(lineup, "_log", lambda *a: rows.append(a[-2])), \
                mock.patch.object(host, "run", losing_run), \
                mock.patch.object(lineup, "group_cells", lambda lua, g, f=1: dict(CELLS)):
            res = lineup._play((10, 10, 0, (3, 1), 5))
        self.assertEqual(res[3], 1)
        self.assertEqual(rows[0]["result"], 2)

    def test_reject(self):
        for argv, text in ((("--score", "damage", "--place-when", "needed"), "--place-when needed"),
                           (("--pool", "1,2,3", "--extra", "1"), "--extra"),
                           (("--pool", ""), "--pool"), (("--pool", "1,1,2"), "twice"),
                           (("--pool", "1,x,2"), "--pool"), (("--pool", "1,2,99"), "not on the account"),
                           (("--pool", "1,2"), "fewer than --size")):
            with self.subTest(argv=argv):
                rc, out, err, _ = run_score(*argv, "--size", "3") if argv[0] == "--pool" and argv[1] == "1,2" else run_score(*argv)
                self.assertNotIn(rc, (0, None))
                self.assertIn(text, str(rc) + err)
                self.assertNotIn("teams x", out)

    def test_pool_of_exactly_size_is_one_team(self):
        rc, _, err, doc = run_score("--pool", "4,5")
        self.assertEqual(rc, 0, err)
        self.assertEqual([r["team"] for r in doc["stages"]["10"]["ranking"]], [[4, 5]])


CATEGORY = {}  # mode -> (its output counts kills, `RealFail`), for `ScoreLua`


class ScoreLua(tm.FakeLua):
    def eval(self, code):
        return CATEGORY.__getitem__ if "RealFail" in code else super().eval(code)


def value_run(lua, msg, ults=None):
    """Three teams of two of heroes 1 to 3: the one that loses has the most kills, the slowest the least damage."""
    out = losing_run(lua, msg, ults)
    heroes = frozenset(u["unitKey"]["player"]["hid"] for u in msg["input"]["rounds"][0]["self"]["slotUnits"]
                       if "player" in u["unitKey"])
    kill, ms = {frozenset((1, 2)): (0, 90000), frozenset((1, 3)): (9, 1000)}.get(heroes, (4, 30000))
    return {**out, "rounds": [{"battleMs": ms}], "ext": {"eliteChallenge": {"kill": kill}}}


class ValueScore(unittest.TestCase):
    """OPT-76: `--score kills` and `--score survival`, one number of the battle each."""
    def setUp(self):
        self.enterContext(mock.patch.dict(CATEGORY, {MODE: (True, False)}, clear=True))
        self.played = []

    def go(self, *argv, run=value_run):
        def play(lua, msg, ults=None):
            self.played.append(msg)
            return run(lua, msg, ults)
        return run_score("--pool", "1,2,3", *argv,
                         patch=((host, "new_runtime", lambda: ScoreLua()), (host, "run", play)))

    def test_each_ranks_by_its_own_number(self):
        for score, want in (("kills", [([1, 3], 9), ([2, 3], 4), ([1, 2], 0)]),  # a kill count of 0 is a result
                            ("survival", [([1, 2], 90000), ([2, 3], 30000), ([1, 3], 1000)])):
            rc, _, err, doc = self.go("--score", score)
            self.assertEqual(rc, 0, err)
            rows = doc["stages"]["10"]["ranking"]
            self.assertEqual([(r["team"], r["damage"] / r["seeds"]) for r in rows], want)
            self.assertTrue(all(r["wins"] == r["seeds"] for r in rows))
            self.assertEqual(doc["inputs"]["score"], score)

    def test_the_lines_name_the_number(self):
        for score, unit in (("kills", "9.0 kills"), ("survival", "90.0 s survived")):
            rc, out, err, _ = self.go("--score", score, "--place", "1", "--place-search", "all")
            self.assertEqual(rc, 0, err)
            self.assertRegex(out, rf"  \d of \d wins, {unit}: \[")
            self.assertRegex(out, rf"placed .* wins, {unit} \(pool order \d, {unit}\)")
            self.assertNotRegex(out, r"damage \d|\d\.\dB")
        self.assertRegex(self.go("--score", "damage")[1], r"wins, damage 0\.0B: \[")

    def test_several_groups_of_one_mode(self):
        for score, first in (("kills", [1, 3]), ("survival", [1, 2])):
            rc, _, err, doc = self.go("--battle", "11", "--score", score)
            self.assertEqual(rc, 0, err)
            self.assertEqual({s: d["ranking"][0]["team"] for s, d in doc["stages"].items()}, {"10": first, "11": first})

    def test_place_when_resolves_to_always(self):
        for score in ("kills", "survival"):
            rc, out, err, _ = self.go("--score", score, "--effort", "quick")
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.count(f"--score {score}: --place-when resolves to always"), 1)

    def test_fit_plan(self):
        real = tm.run
        own = ("--place", "--place-top", "--place-moves", "--pet-top", "--artifacts")  # --fit sets these itself

        def without(argv):
            return [a for i, a in enumerate(argv) if a not in own and (not i or argv[i - 1] not in own)]

        def run(argv, patches):
            return real(without(argv), patches=(*patches, (tm, "base_argv", lambda out: without(battle_argv(out)))))
        for score in ("kills", "survival"):
            with mock.patch.object(tm, "run", run):
                rc, out, err, _ = self.go("--score", score, "--fit", "60", "--plan")
            self.assertEqual(rc, 0, err)
            self.assertIn(f"--score {score}: --place-when resolves to always", out)
            self.assertEqual(self.played, [])

    def test_refused_before_any_battle(self):
        facts = {"plain": (False, False), "lost": (True, True)}
        for score, cat, argv, text in (
                ("kills", "plain", (), "no kill count"), ("survival", "lost", (), "won or lost"),
                ("kills", None, ("--place-when", "needed"), "--place-when needed"),
                ("survival", None, ("--place-when", "needed"), "--place-when needed")):
            with self.subTest(score=score, argv=argv):
                CATEGORY[MODE] = facts.get(cat, (True, False))
                rc, _, err, _ = self.go("--score", score, *argv)
                self.assertEqual(rc, 2)
                self.assertIn(text, err)
        CATEGORY[MODE] = facts["plain"]
        self.assertEqual(self.go("--score", "survival")[0], 0)  # survival needs no kill count, only no loss
        CATEGORY[MODE] = facts["lost"]
        self.played.clear()
        self.assertEqual(self.go("--score", "kills")[0], 0)
        self.assertTrue(self.played)

    def test_refused_with_a_stage(self):
        for score in ("kills", "survival"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), mock.patch.object(host, "run", side_effect=AssertionError), \
                    self.assertRaises(SystemExit) as e:
                tm.run(("--score", score))
            self.assertEqual(e.exception.code, 2)
            self.assertIn(f"--score {score} goes with --battle", err.getvalue())

    def test_the_kill_count_of_an_output(self):
        for out, want in (({"ext": {"eliteChallenge": {"kill": 0}}}, 0), ({"ext": {"gymChallenge": {"kill": 7}}}, 7)):
            self.assertEqual(lineup.kills(out), want)
        for out in ({}, {"ext": None}, {"ext": {"eliteChallenge": {}}}, {"ext": {"eliteChallenge": None}}):
            with self.assertRaisesRegex(ValueError, "no kill count"):
                lineup.kills(out)


class TimedBattle(Base):
    """OPT-65 step 1.3: `_battle` is `_play` plus the battle's time; `_play` keeps its five values."""
    OUT = {"result": 1, "damage": 107, "battleSecs": 41, "rounds": [{"battleMs": 40000}, {"battleMs": 1100}]}

    def engine(self, out):
        self.host.run = lambda lua, msg, ults=None: dict(out)

    def test_ms_is_the_sum_of_battle_ms_over_the_rounds(self):
        self.engine(self.OUT)
        self.assertEqual(lineup._battle(self.task()), (1, (1, 2, 3, 4, 5), 7, 1, 107, 41100))
        self.assertEqual(lineup._play(self.task()), (1, (1, 2, 3, 4, 5), 7, 1, 107))  # as before: five values
        self.engine({**self.OUT, "result": 2})
        self.assertEqual(lineup._battle(self.task())[3:], (2, 107, 41100))  # a loss reports its time; the Score drops it
        self.assertEqual(search_key.total([lineup._battle(self.task())[3:]]), search_key.Score(0, 0, 107))

    def test_output_without_rounds_or_without_battle_ms_is_0_ms(self):
        for out in ({"result": 1, "damage": 5}, {"result": 1, "damage": 5, "rounds": []},
                    {"result": 1, "damage": 5, "rounds": [{}, {"battleMs": None}]}):
            self.engine(out)
            self.assertEqual(lineup._battle(self.task())[3:], (1, 5, 0), out)

    def test_host_error_is_no_result_no_damage_no_time(self):
        self.engine(self.OUT)
        lineup._battle(self.task())
        self.assertEqual(lineup._W["out"]["rounds"], self.OUT["rounds"])  # the engine's output of the last battle
        self.host.fail = True
        self.host.run = type(self.host).run.__get__(self.host)
        self.assertEqual(lineup._battle(self.task()), (1, (1, 2, 3, 4, 5), 7, None, 0, 0))
        self.assertIsNone(lineup._W["out"])  # not the output of the battle before
        self.assertEqual(lineup._play(self.task()), (1, (1, 2, 3, 4, 5), 7, None, 0))

    def test_a_field_the_config_lacks_is_a_host_error_with_no_time(self):
        self.engine(self.OUT)
        with mock.patch.object(lineup, "field_npcs", side_effect=RuntimeError("no such field")):
            self.assertEqual(lineup._battle(self.task(group=77)), (1, (1, 2, 3, 4, 5), 7, None, 0, 0))
        self.assertIsNone(lineup._W["out"])

    def test_out_is_none_while_the_battle_runs(self):
        seen = []
        lineup._W["out"] = {"stale": True}

        def run(lua, msg, ults=None):
            seen.append(lineup._W["out"])
            return dict(self.OUT)
        self.host.run = run
        lineup._battle(self.task())
        self.assertEqual(seen, [None])
        self.assertEqual(lineup._W["out"], self.OUT)

    def test_a_refused_placement_raises_and_leaves_no_output(self):
        self.engine(self.OUT)
        lineup._battle(self.task())
        with self.assertRaises(ValueError):
            lineup._battle(self.task(slots=(1, 1, 2, 3, 4)))  # a stacked square
        self.assertIsNone(lineup._W["out"])

    def test_damage_score_is_a_win_with_no_time_whatever_the_engine_says(self):
        lineup._W["score"] = "damage"
        for result in (1, 2, 0):
            self.engine({**self.OUT, "result": result})
            self.assertEqual(lineup._battle(self.task())[3:], (1, 107, 0), result)
            self.assertEqual(lineup._W["out"]["result"], result)  # the engine's own output is kept as it was
        self.host.fail = True
        self.host.run = type(self.host).run.__get__(self.host)
        self.assertEqual(lineup._battle(self.task())[3:], (None, 0, 0))  # a host error stays a host error
        lineup._W["score"] = "win"
        self.host.fail = False
        self.engine(self.OUT)
        self.assertEqual(lineup._battle(self.task())[3:], (1, 107, 41100))

    def test_a_value_score_is_a_win_with_its_number_and_the_log_keeps_the_battle(self):
        self.open()
        out = {**self.OUT, "result": 2, "ext": {"eliteChallenge": {"kill": 0}}}
        self.engine(out)
        for score, value in (("kills", 0), ("survival", 41100)):
            lineup._W["score"] = score
            self.assertEqual(lineup._battle(self.task())[3:], (1, value, 0), score)
        self.assertEqual([(b["result"], b["damage"]) for b in self.battles()], [(2, 107)] * 2)
        self.host.fail = True
        self.host.run = type(self.host).run.__get__(self.host)
        for score in ("kills", "survival"):
            lineup._W["score"] = score
            self.assertEqual(lineup._battle(self.task())[3:], (None, 0, 0), score)

    def test_an_output_without_a_kill_count_is_one_failed_battle(self):
        self.open()
        self.engine(self.OUT)
        lineup._W["score"] = "kills"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(lineup._battle(self.task())[3:], (None, 0, 0))
        self.assertEqual(len(self.battles()), 1)
        self.assertIsNone(self.battles()[0]["result"])

    def test_the_site_wrappers_carry_the_time(self):
        self.engine(self.OUT)
        slots = (8, 10, 4, 5, 12)
        want = (1, (1, 2, 3, 4, 5), slots, 7, 1, 107, 41100)
        self.assertEqual(lineup._play_slots((1, 1, 2, (1, 2, 3, 4, 5), slots, 7)), want)
        self.assertEqual(lineup._play_search((1, 1, 2, (1, 2, 3, 4, 5), slots, 7, "pet-search")), want)
        self.assertEqual(lineup._play_artifact(((31, 2), 1, 1, 2, (1, 2, 3, 4, 5), 7, slots)),
                         ((31, 2), 1, (1, 2, 3, 4, 5), 7, 1, 107, 41100))
        self.assertEqual(lineup._evaluate(1, 1, 2, (7, 8))((1, 2, 3, 4, 5)), search_key.Score(2, 82200, 214))


class ResultKey(unittest.TestCase):
    def ns(self, *argv):
        import argparse
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        ns = ap.parse_args(list(argv))
        lineup.resolve_effort(ns)
        return ns

    def key(self, ns):
        from tools import stage_pngs
        return stage_pngs.result_key(10, stage_pngs._opts(ns), (1, 2, "none"), "t", "d", "p")

    def test_default_key_is_the_key_before(self):
        from tools import stage_pngs
        ns = self.ns()
        before = {a: getattr(ns, a) for a in lineup.RESULT_OPTIONS if a not in ("score", "pool", "battle_field", "what_if")}
        if before["place_when"] == "always":
            del before["place_when"]
        self.assertEqual(self.key(ns), stage_pngs.result_key(10, before, (1, 2, "none"), "t", "d", "p"))
        self.assertNotIn("score", stage_pngs._opts(ns))

    def test_score_and_pool_change_the_key(self):
        base = self.key(self.ns())
        damage = self.key(self.ns("--score", "damage"))
        pool = self.key(self.ns("--pool", "1,2,3,4,5"))
        self.assertEqual(len({base, damage, pool}), 3)

    def test_run_argv_and_history_options(self):
        ns = self.ns("--score", "damage", "--pool", "1,2,3,4,5")
        argv = lineup.run_argv(ns)
        self.assertEqual(argv[argv.index("--score") + 1], "damage")
        self.assertEqual(argv[argv.index("--pool") + 1], "1,2,3,4,5")
        self.assertNotIn("--score", lineup.run_argv(self.ns()))
        self.assertEqual(lineup.non_default_options(ns), {"score": "damage", "pool": "1,2,3,4,5"})
        self.assertEqual(lineup.non_default_options(self.ns()), {})

    def test_json_inputs(self):
        rc, _, _, doc = run_score("--pool", "1,2,3", "--score", "damage")
        self.assertEqual((doc["inputs"]["score"], doc["inputs"]["pool"]), ("damage", "1,2,3"))
        rc, _, _, doc = run_score("--pool", "1,2,3")
        self.assertNotIn("score", doc["inputs"])


def recording():
    """(msgs, teams, patches): every message given to host.run and every team handed to _init, over a run."""
    msgs, teams = [], []

    def run(lua, msg, ults=None):
        msgs.append(msg)
        return losing_run(lua, msg, ults)

    def init(work, data_bytes, team, *a, **k):
        teams.append(team)
        return tm.fake_init(work, data_bytes, team, *a, **k)
    return msgs, teams, ((host, "run", run), (lineup, "_init", init))


def play(*extra):
    msgs, teams, rec = recording()
    patches = ((lineup, "group_info", lambda lua, g: INFO.get(g, (None, 0))),
               (lineup, "group_cells", lambda lua, g, f=1: dict(CELLS)),
               (host, "default_ults", lambda lua, g: (ULTS.get(g, "auto"), INFO[g][0])),
               (lineup, "battle_profile", lambda data, mode, std: _strip(data)),
               (tm, "base_argv", battle_argv), (lineup, "need_hotupdate_pack", lambda what, fail: None), *rec)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc, out, doc = tm.run(("--size", "2", "--place", "0", "--artifacts", "none", "--pool", "1,2,3", *extra),
                              patches=patches)
    return rc, doc, msgs, teams


class BattleField(unittest.TestCase):
    """OPT-47 step 9a: the field index rides in the team template (`team["field"]`, only above 1)."""

    def test_no_option_and_k1_are_the_run_before(self):
        rc0, doc0, msgs0, teams0 = play("--battle", "10")
        rc1, doc1, msgs1, teams1 = play("--battle", "10", "--battle-field", "1")
        self.assertEqual((rc0, rc1), (0, 0))
        self.assertTrue(msgs0)
        for t in teams0 + teams1:
            self.assertNotIn("field", t)
        self.assertEqual(msgs0, msgs1)

    def test_k2_on_a_two_field_group(self):
        rc, doc, msgs, teams = play("--battle", "30", "--battle-field", "2")
        self.assertEqual(rc, 0)
        self.assertTrue(msgs)
        for t in teams:
            self.assertEqual(t["field"], 2)
        for m in msgs:
            r, = m["input"]["rounds"]
            self.assertEqual((r["roundID"], r["self"]["teamID"], r["oppo"]["monster"]["teamID"]), (2, 2, 2))

    def test_json_field_only_with_k(self):
        _, none, _, _ = play("--battle", "10")
        self.assertNotIn("field", none["inputs"]["battle"])
        self.assertNotIn("battle_field", none["inputs"])
        _, two, _, _ = play("--battle", "30", "--battle-field", "2")
        self.assertEqual(two["inputs"]["battle"]["field"], 2)
        self.assertEqual(two["inputs"]["battle_field"], 2)

    def test_k1_is_no_option(self):
        _, none, _, _ = play("--battle", "10")
        _, one, _, _ = play("--battle", "10", "--battle-field", "1")
        for d in (none, one):
            d["inputs"].pop("cost", None)  # measured seconds differ run to run
        self.assertEqual(one["inputs"], none["inputs"])
        self.assertNotIn("battle_field", one["inputs"])
        self.assertNotIn("field", one["inputs"]["battle"])

    def test_result_key(self):
        ns = ResultKey().ns
        k = ResultKey().key
        base, two, three = k(ns()), k(ns("--battle-field", "2")), k(ns("--battle-field", "3"))
        self.assertEqual(len({base, two, three}), 3)
        self.assertNotIn("battle_field", lineup.non_default_options(ns()))


class HotupdatePack(unittest.TestCase):
    """`need_hotupdate_pack`: unset proceeds on the hot-update folder, that folder proceeds, another exits 2."""

    def check(self, env_value):
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            hot = Path(tmp) / "afk-work-hotupdate"
            hot.mkdir()
            other = Path(tmp) / "elsewhere"
            other.mkdir()
            env = {} if env_value is None else {"GAMELAB_WORK_DIR": str(hot if env_value == "hot" else other)}
            fails = []
            with mock.patch.dict("os.environ", env, clear=False), \
                    mock.patch("gamelab.packs.folder", return_value=hot), \
                    mock.patch("gamelab.paths.hotupdate_work_dir", return_value=hot), \
                    mock.patch("tools.capture_coverage.main_work", return_value=Path(tmp)):
                if env_value is None:
                    os.environ.pop("GAMELAB_WORK_DIR", None)
                lineup.need_hotupdate_pack("--battle-field", fails.append)
            return fails

    def test_unset_proceeds(self):
        self.assertEqual(self.check(None), [])

    def test_hotupdate_folder_proceeds(self):
        self.assertEqual(self.check("hot"), [])

    def test_other_folder_refuses_naming_the_pack(self):
        from gamelab import packs
        fails = self.check("other")
        self.assertEqual(len(fails), 1)
        self.assertIn(packs.DEFAULT, fails[0])


# ---- OPT-47 step 9d: the run around a field's NPC ----
NPC = {10: ((20, 7020, 8),), 11: ((21, 7021, 10),)}  # group -> field_npcs (the template's first hero is on 8, the second on 10)


def npc_patch(table=NPC):
    return (lineup, "field_npcs", lambda lua, g, k=1: table.get(g, ()))


def go_npc(*extra, table=NPC, free_all=None, teams=None, more=()):
    """`go` with `field_npcs` patched; `free_all` / `teams` collect what the run handed to the pet search and the workers."""
    patch = [npc_patch(table), *more]
    if free_all is not None:
        real = lineup.search_pets
        patch.append((lineup, "search_pets", lambda *a, **k: free_all.append(a[4]) or real(*a, **k)))
    if teams is not None:
        patch.append((lineup, "_init", lambda work, d, team, *a, **k: teams.append(team) or tm.fake_init(work, d, team, *a, **k)))
    return go(*extra, patch=patch)


class NpcRun(unittest.TestCase):
    def test_no_npc_prints_and_writes_nothing_more(self):
        rc, out, err, doc, _ = go("--battle", "10")
        self.assertEqual(rc, 0)
        self.assertNotIn("NPC", out)
        self.assertNotIn("npcs", doc["inputs"]["battle"])

    def test_free_squares_lack_the_npc_square_for_heroes_and_pets(self):
        all_ = []
        rc, out, err, doc, _ = go_npc("--battle", "10", free_all=all_)
        self.assertEqual(rc, 0, err)
        line = next(x for x in out.splitlines() if x.startswith("squares, stage 10"))
        self.assertIn("10 free", line)  # 13 squares less the pets' 7 and 13 and the NPC's 8
        self.assertNotIn(8, eval(line.split("front to back ")[1].split(";")[0]))
        self.assertTrue(all_, "the pet search ran")
        self.assertTrue(all(8 not in f for d in all_ for f in d.values()))

    def test_template_hero_on_the_npc_square_is_moved(self):
        teams = []
        rc, _, err, _, _ = go_npc("--battle", "10", teams=teams)
        self.assertEqual(rc, 0, err)
        self.assertEqual(teams[0]["hero_slots"], [1, 10, 4, 5, 12])
        teams.clear()
        go_npc("--battle", "10", table={}, teams=teams)  # no clash: the template is as it was
        self.assertEqual(teams[0]["hero_slots"], [8, 10, 4, 5, 12])

    def test_two_groups_avoid_both_squares_and_each_reserves_only_its_own(self):
        all_, teams = [], []
        rc, out, err, _, _ = go_npc("--battle", "10", "--battle", "11", free_all=all_, teams=teams)
        self.assertEqual(rc, 0, err)
        self.assertEqual(teams[0]["hero_slots"], [1, 2, 4, 5, 12])
        free = {int(x.split("stage ")[1].split(":")[0].split(",")[0]): eval(x.split("front to back ")[1].split(";")[0])
                for x in out.splitlines() if x.startswith("squares, stage")}
        self.assertNotIn(8, free[10])
        self.assertIn(10, free[10])
        self.assertNotIn(10, free[11])
        self.assertIn(8, free[11])
        self.assertEqual({k: (8 in v, 10 in v) for d in all_ for k, v in d.items()}, {10: (False, True), 11: (True, False)})

    def test_team_slots_on_an_npc_square_exit_before_any_battle(self):
        from tools import what_if
        ran = []
        more = [(what_if, "load_rules", lambda lua, t: {}), (what_if, "account_context", lambda u: mock.Mock(floor=0, knight_ep=0, balances={})),
                (lineup, "run_flips", lambda *a, **k: ran.append(1) or {}), (lineup, "history_run", lambda *a, **k: ran.append(1))]
        rc, out, err, _, _ = go_npc("--battle", "10", "--flip", "--team", "1,2,3,4,5", "--slots", "8,2,3,4,5", more=more)
        self.assertNotIn(rc, (0, None))
        self.assertIn("square 8", str(rc) + err)
        self.assertEqual(ran, [])
        rc, _, err, _, _ = go_npc("--battle", "10", "--flip", "--team", "1,2,3,4,5", "--slots", "6,2,3,4,5", more=more)
        self.assertEqual(rc, 0, err)  # a square that is no NPC's is accepted

    def test_each_field_npcs_refusal_exits_2_with_nothing_played(self):
        ran = []

        def refuse(lua, g, k=1):
            raise ValueError("BattleGroup 10 field 1 (BattleField 5): NPCNotCount is false")
        rc, out, err, _, _ = go("--battle", "10", patch=[(lineup, "field_npcs", refuse),
                                                         (lineup, "history_run", lambda *a, **k: ran.append(1))])
        self.assertEqual(rc, 2)
        self.assertIn("NPCNotCount", err)
        self.assertEqual(ran, [])
        self.assertNotIn("teams x", out)

    def test_the_crystals_square_is_kept_free_of_every_unit(self):
        """OPT-76: heroes, pets and the template's own units stay off it; the crystal is no NPC of the run's JSON."""
        all_, teams = [], []
        crystal = (lineup, "defend_squares", lambda lua, g: (8,))
        rc, out, err, doc, _ = go_npc("--battle", "10", table={}, free_all=all_, teams=teams, more=[crystal])
        self.assertEqual(rc, 0, err)
        self.assertIn("crystal, group 10: on square 8", out)
        self.assertEqual(teams[0]["hero_slots"], [1, 10, 4, 5, 12])
        self.assertTrue(all_ and all(8 not in f for d in all_ for f in d.values()))
        placed = [q for p in doc["stages"]["10"]["placed"] for q in p["slots"]]
        self.assertTrue(placed)
        self.assertNotIn(8, placed)
        self.assertIn("moved off the square of an NPC or the crystal: hero slot", out)
        self.assertNotIn("npcs", doc["inputs"]["battle"])
        self.assertEqual(doc["inputs"]["battle"]["crystals"], {"10": 8})

    def test_the_crystals_square_and_an_npcs_are_both_kept_free(self):
        rc, out, err, _, _ = go_npc("--battle", "10", more=[(lineup, "defend_squares", lambda lua, g: (4,))])
        self.assertEqual(rc, 0, err)
        free = eval(next(x for x in out.splitlines() if x.startswith("squares, stage 10")).split("front to back ")[1].split(";")[0])
        self.assertFalse({4, 8} & set(free))

    def test_team_slots_on_the_crystals_square_exit_before_any_battle(self):
        from tools import what_if
        more = [(what_if, "load_rules", lambda lua, t: {}), (what_if, "account_context", lambda u: mock.Mock(floor=0, knight_ep=0, balances={})),
                (lineup, "defend_squares", lambda lua, g: (8,)), (lineup, "run_flips", mock.Mock(side_effect=AssertionError("played")))]
        rc, _, err, _, _ = go_npc("--battle", "10", "--flip", "--team", "1,2,3,4,5", "--slots", "8,2,3,4,5", table={}, more=more)
        self.assertIn("square 8", str(rc) + err)

    def test_a_defend_group_without_its_square_exits_2(self):
        def refuse(lua, g):
            raise ValueError("BattleGroup 10: pattern Defend without the square")
        rc, out, err, _, _ = go("--battle", "10", patch=[(lineup, "defend_squares", refuse)])
        self.assertEqual(rc, 2)
        self.assertIn("pattern Defend", err)
        self.assertNotIn("teams x", out)

    def test_plan_prints_the_npc_line_and_plays_nothing(self):
        ran = []
        rc, out, err, _, _ = go_npc("--battle", "10", "--plan", free_all=ran)
        self.assertEqual(rc, 0, err)
        self.assertIn("NPC, group 10: static unit 20 (unit 7020) on square 8, not counted in the team", out)
        self.assertEqual(ran, [])
        self.assertNotIn("NPC", go("--battle", "10", "--plan")[1])

    def test_json_holds_the_npcs_only_when_a_group_has_one(self):
        _, _, _, doc, _ = go_npc("--battle", "10", "--battle", "11", table={10: NPC[10]})
        self.assertEqual(doc["inputs"]["battle"]["npcs"], {"10": [[20, 7020, 8]]})  # group 11 has none
        _, _, _, doc, _ = go_npc("--battle", "10", table={})
        self.assertNotIn("npcs", doc["inputs"]["battle"])
        self.assertNotIn("crystals", doc["inputs"]["battle"])  # no Defend group: the file is the one before OPT-76

    def test_a_hero_with_the_npc_unit_id_leaves_the_pool(self):
        table = {10: ((20, 3, 8),)}
        rc, out, err, _, _ = go_npc("--battle", "10", "--plan", table=table)
        self.assertEqual(rc, 0, err)
        self.assertIn("hero 3 leaves the pool", out)
        self.assertNotRegex(out, r"pool \d+ heroes[^\n]*\b3\b")
        rc, out, _, _, _ = go_npc("--battle", "10", "--plan", "--pool", "1,2,3,4,5,6", "--size", "5", table=table)
        self.assertEqual(rc, 0)
        self.assertIn("hero 3 leaves the pool", out)
        self.assertIn("pool 5 heroes", out)

    def test_team_holding_an_npc_hero_exits_2(self):
        rc, out, err, _, _ = go_npc("--battle", "10", "--flip", "--team", "3,1,2,4,5", table={10: ((20, 3, 8),)})
        self.assertEqual(rc, 2)
        self.assertIn("hero 3", err)

    def test_a_pool_left_too_small_exits_2_naming_the_hero(self):
        rc, out, err, _, _ = go_npc("--battle", "10", "--pool", "1,2,3,4,5", "--size", "5", table={10: ((20, 3, 8),)})
        self.assertEqual(rc, 2)
        self.assertIn("[3]", err)
        self.assertNotIn("teams x", out)


if __name__ == "__main__":
    unittest.main()
