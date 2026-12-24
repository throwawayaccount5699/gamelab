"""tools.raid (OPT-60 step 2): the day, phase and unlock rules, the level-cut arithmetic, `floors` and `show`.
Step 3: `check` (the wrapper on a stub `ed`, the rows and the six lines, with a stand-in for the engine) and
`reference` (stand-ins for the capture readers, the host and `modes.rebuild`; a hand-built schema for the fields).
Step 5: the units of the field effect, the pure parts of the search (`spread`, `placements`, `score`, `funnel`, the
artifact rule, a team's placements) on made-up tables, and `search`, `validate` and `report` with stand-ins for the
engine's inputs and the pool of processes.

Synthetic: every table below is made up by hand (schedule 703, raid 4, groups 311 to 332, standard levels 9001 on,
heroes 1 to 6, artifacts 7 to 9, two boards); none is a row of the game. The twins' ids are read from
`lineup.TWIN_HEROES`, where the search reads them. Real data (skips without the hot-update pack): `floors` reads
every unlock condition of the pack's config.
"""
import contextlib
import datetime
import hashlib
import io
import itertools
import json
import os
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools import lineup, modes, raid

OPEN = modes.day_ts(datetime.date(2030, 1, 1))   # a made-up schedule: 21 days from 2030-01-01 00:00 UTC
CLOSE = OPEN + 21 * modes.DAY
NO_LIMIT = {"races": frozenset(), "jobs": frozenset(), "allow": frozenset(), "count": None, "types": ()}


def cond(last, after=None, schedule=703):
    text = f"ed.ConditionX.ScheduleOpenedDays({schedule})<={last}"
    return text if after is None else f"{text} and ed.ConditionX.ScheduleOpenedDays({schedule})>{after}"


def group(gid, enemy_level, **over):
    g = {"mode": 81, "fields": 1, "field": gid * 10, "enemy_level": enemy_level, "max_heroes": 3, "effects": [91],
         "monsters": 5, "npcs": 0, "limit_array": 0, "limits": dict(NO_LIMIT), "rule": 2, "camp_pet": False}
    g.update(over)
    return g


def make_cfg(std_days=21, factors=(99999, 99999)):
    """Raid 4 on schedule 703: 3 phases of 7 days, 2 floors each (groups 3P1 and 3P2), a standard level per day
    whose lower limit rises by 10 a day from 610, and an older schedule 650 of raid 3 with no floor group."""
    floors, groups = {}, {}
    for p in (1, 2, 3):
        for n in (1, 2):
            gid = 300 + p * 10 + n
            floors[4000 + p * 100 + n] = (p, n, gid, cond(p * 7, None if p == 1 else (p - 1) * 7))
            groups[gid] = group(gid, 990 + p * 80 + n * 10)
    old = {3101: (1, 1, 211, cond(7, schedule=650))}
    return {"raids": {4: {"std": {d: 9000 + d for d in range(1, std_days + 1)}, "floors": floors,
                          "phases": {1: (0, 7), 2: (7, 7), 3: (14, 7)}},
                      3: {"std": {d: 8000 + d for d in range(1, 8)}, "floors": old, "phases": {1: (0, 7)}}},
            "schedules": {703: 4, 650: 3},
            "std": {**{9000 + d: (600 + 10 * d, 960, *factors) for d in range(1, 22)},
                    **{8000 + d: (500, 900, 99999, 99999) for d in range(1, 8)}},
            "groups": groups}


class Unlock(unittest.TestCase):
    def test_the_edges_of_the_two_forms(self):
        self.assertTrue(raid.unlocked(cond(7), 7, 703))
        self.assertFalse(raid.unlocked(cond(7), 8, 703))
        self.assertTrue(raid.unlocked(cond(7), 1, 703))
        self.assertFalse(raid.unlocked(cond(21, 14), 14, 703))
        self.assertTrue(raid.unlocked(cond(21, 14), 15, 703))
        self.assertTrue(raid.unlocked(cond(21, 14), 21, 703))
        self.assertFalse(raid.unlocked(cond(21, 14), 22, 703))

    def test_a_third_form_raises_naming_the_string(self):
        for text in ("true", "ed.ConditionX.IsSeasonPhase(2)", cond(7) + " or " + cond(21, 14),
                     "ed.ConditionX.ScheduleOpenedDays(703)>7 and ed.ConditionX.ScheduleOpenedDays(703)<=14",
                     cond(14, 7) + " and ed.ConditionX.ScheduleOpenedDays(703)>3",
                     "ed.ConditionX.ScheduleOpenedDays(703)<7", ""):
            with self.assertRaises(ValueError) as e:
                raid.unlocked(text, 5, 703)
            self.assertIn(repr(text), str(e.exception))

    def test_another_schedule_id_raises(self):
        with self.assertRaises(ValueError) as e:
            raid.unlocked(cond(7, schedule=702), 5, 703)
        self.assertIn("702", str(e.exception))
        with self.assertRaises(ValueError):   # the two terms of one condition name two schedules
            raid.unlocked("ed.ConditionX.ScheduleOpenedDays(703)<=14 and ed.ConditionX.ScheduleOpenedDays(702)>7",
                          9, 703)


class Schedule(unittest.TestCase):
    RAID_OF = {650: 3, 703: 4, 702: 5}

    def test_no_schedule_of_the_mode_in_the_login(self):
        with self.assertRaises(ValueError) as e:
            raid.raid_schedule(self.RAID_OF, {9: (OPEN, 0)}, OPEN + 5)
        self.assertIn("the login has no Stellar Ascent schedule", str(e.exception))

    def test_one_closed(self):
        for when in (OPEN - 1, CLOSE, CLOSE + 5):
            with self.assertRaises(ValueError) as e:
                raid.raid_schedule(self.RAID_OF, {703: (OPEN, CLOSE)}, when)
            self.assertIn("none is open at", str(e.exception))
            self.assertIn("UTC: give --date", str(e.exception))
        self.assertEqual(raid.raid_schedule(self.RAID_OF, {703: (OPEN, CLOSE)}, CLOSE - 1), (703, 4, OPEN, CLOSE))

    def test_two_open_the_latest_wins(self):
        entries = {650: (OPEN - 50 * modes.DAY, 0), 702: (OPEN, CLOSE), 703: (OPEN - modes.DAY, CLOSE)}
        self.assertEqual(raid.raid_schedule(self.RAID_OF, entries, OPEN + 5), (702, 5, OPEN, CLOSE))

    def test_close_zero_is_no_end(self):
        self.assertEqual(raid.raid_schedule(self.RAID_OF, {650: (OPEN, 0)}, OPEN + 900 * modes.DAY),
                         (650, 3, OPEN, 0))


class Floors(unittest.TestCase):
    def test_open_floors_are_the_phase_sorted_by_display_floor(self):
        floors = make_cfg()["raids"][4]["floors"]
        self.assertEqual(raid.open_floors(floors, 8, 703), [(1, 4201, 2, 321), (2, 4202, 2, 322)])
        self.assertEqual(raid.open_floors(floors, 22, 703), [])

    def test_open_floors_of_two_phases_raise(self):
        floors = {1: (1, 1, 311, cond(7)), 2: (2, 1, 321, cond(14))}   # the second lacks its lower bound
        with self.assertRaises(ValueError) as e:
            raid.open_floors(floors, 5, 703)
        self.assertIn("more than one phase", str(e.exception))
        self.assertEqual(raid.open_floors(floors, 9, 703), [(1, 2, 2, 321)])

    def test_phase_and_last_day(self):
        phases = {1: (0, 7), 2: (7, 7), 3: (14, 7)}
        self.assertEqual([raid.phase_of(phases, d) for d in (1, 7, 8, 14, 15, 21, 30)], [1, 1, 2, 2, 3, 3, 3])
        self.assertEqual([raid.last_day(phases, p) for p in (1, 2, 3)], [7, 14, 21])
        self.assertIsNone(raid.phase_of({}, 3))


class LevelCut(unittest.TestCase):
    def test_no_unit_one_unit_two_and_three(self):
        self.assertEqual(raid.level_cut(1000, [], []), (0, (0.02 * (240 - 1000)) * -1))
        self.assertEqual(raid.level_cut(1000, [700], [15]), (0.1 * 2, (0.02 * (940 - 1000)) * -1))
        self.assertEqual(raid.level_cut(1000, [700, 720], [15, 16]), (0.1 * 2.5, (0.02 * (950.0 - 1000)) * -1))
        # the third unit, the lowest of each list, changes nothing
        self.assertEqual(raid.level_cut(1000, [700, 720, 10], [15, 16, 1]), raid.level_cut(1000, [700, 720], [15, 16]))

    def test_the_engines_own_values_bit_for_bit(self):
        self.assertEqual(raid.level_cut(1060, [681, 681, 681], [15, 15, 15]), (0.2, 2.7800000000000002))
        self.assertEqual(raid.level_cut(1150, [903] * 3, [17] * 3), (0.4, 0.14))

    def test_levels_and_qualities_are_sorted_separately(self):
        # the highest level and the highest quality belong to different units; a third unit is below both
        got = raid.level_cut(1200, [900, 800, 100], [13, 17, 2])
        self.assertEqual(got, (0.1 * (15.0 - 13), (0.02 * ((850.0 + 240) - 1200)) * -1))
        self.assertEqual(raid.level_cut(1200, [800, 900], [17, 13]), raid.level_cut(1200, [900, 800], [13, 17]))

    def test_no_bonus_below_quality_13_and_no_cut_at_or_above_the_enemy(self):
        self.assertEqual(raid.level_cut(900, [700, 700], [10, 12]), (0, 0))
        self.assertEqual(raid.level_cut(940, [700, 700], [13, 13]), (0, 0))

    def test_lists_of_two_lengths_raise(self):
        with self.assertRaises(ValueError):
            raid.level_cut(900, [700, 700], [13])

    def test_damage_factor(self):
        self.assertEqual(raid.damage_factor(0.4, 1.0), 0)
        self.assertEqual(raid.damage_factor(0.4, 2.78), 0)
        self.assertEqual(raid.damage_factor(0, 0), 1)
        self.assertEqual(raid.damage_factor(0.4, 0), 1.4)
        self.assertEqual(raid.damage_factor(0, 0.25), 0.75)

    def test_std_clamp_below_inside_above(self):
        self.assertEqual(raid.std_clamp(700, 860, 960), 860)
        self.assertEqual(raid.std_clamp(900, 860, 960), 900)
        self.assertEqual(raid.std_clamp(1000, 860, 960), 960)
        self.assertEqual(raid.std_clamp(860, 860, 960), 860)


class FloorCounts(unittest.TestCase):
    def test_a_full_config(self):
        lines, problems = raid.floor_counts(make_cfg())
        self.assertEqual(problems, [])
        self.assertEqual(lines[0], "unlock conditions read: 7 of 7")
        self.assertTrue(lines[1].startswith("floors with a group in the pack: 6 of 7; playable shape (mode 81, "))
        self.assertTrue(lines[1].endswith(": 6 of 6"))
        self.assertEqual(lines[2], "phase table agrees with the unlock conditions: 28 of 28 raid-days")
        self.assertEqual(lines[3], "raid 3: 0 of 1 floors resolve (no group in the pack), field effect 91 on 0 of 0, "
                                   "standard levels read 7 of 7")
        self.assertEqual(lines[4], "raid 4: 6 of 6 floors resolve, field effect 91 on 6 of 6, standard levels read "
                                   "21 of 21")

    def test_each_rule_the_reader_does_not_know_is_a_problem_that_names_the_floor(self):
        cases = (("monsters", 4, "4 enemies"), ("max_heroes", 5, "MaxHeroNumber is 5"), ("mode", 73, "Mode is 73"),
                 ("fields", 2, "2 fields"), ("npcs", 2, "NPC"), ("camp_pet", True, "camp pet"),
                 ("limit_array", 1, "LimitArray"), ("limits", {**NO_LIMIT, "races": frozenset({2})}, "limit"),
                 ("limits", "BattleGroup 331: BattlePrLimit FormationType 'X', not read here", "FormationType"),
                 ("enemy_level", 0, "no EnemyLevel"), ("field", 77, "BattleField 3310"))
        for key, value, text in cases:
            cfg = make_cfg()
            cfg["groups"][331][key] = value
            lines, problems = raid.floor_counts(cfg)
            self.assertEqual(len(problems), 1, key)
            self.assertIn("raid 4 floor 4301 (phase 3, floor 1)", problems[0])
            self.assertIn(text, problems[0])
            self.assertIn("raid 4: 5 of 6 floors resolve", lines[4])

    def test_an_unread_condition_a_missing_group_and_a_compress_factor(self):
        cfg = make_cfg()
        cfg["raids"][4]["floors"][4102] = (1, 2, 312, "true")
        lines, problems = raid.floor_counts(cfg)
        self.assertEqual(lines[0], "unlock conditions read: 6 of 7")
        self.assertIn("raid 4 floor 4102", problems[0])
        self.assertIn("'true'", problems[0])
        cfg = make_cfg()
        del cfg["groups"][322]
        lines, problems = raid.floor_counts(cfg)
        self.assertIn("BattleGroup 322 is not in the pack", problems[0])
        self.assertIn("raid 4: 5 of 6 floors resolve", lines[4])
        cfg = make_cfg(factors=(99999, 5))
        lines, problems = raid.floor_counts(cfg)
        self.assertIn("standard levels read 0 of 21", lines[4])
        self.assertIn("UpperCompressFactorEp 5", problems[0])
        cfg = make_cfg()
        cfg["raids"][4]["phases"][2] = (7, 6)   # the table ends phase 2 a day before the conditions do
        lines, problems = raid.floor_counts(cfg)
        self.assertEqual(lines[2], "phase table agrees with the unlock conditions: 27 of 28 raid-days")
        self.assertIn("raid 4 day 14", problems[0])

    def test_a_field_without_the_effect_resolves_and_is_not_counted_as_having_it(self):
        cfg = make_cfg()
        cfg["groups"][311].update(effects=[], field=5)
        lines, problems = raid.floor_counts(cfg)
        self.assertEqual(problems, [])
        self.assertIn("raid 4: 6 of 6 floors resolve, field effect 91 on 5 of 6", lines[4])


def account(heroes=((700, 17), (650, 17), (640, 14)), entries=None):
    entries = {703: (OPEN, CLOSE)} if entries is None else entries
    user = SimpleNamespace(schedules=[SimpleNamespace(id=i, openTs=a, closeTs=b) for i, (a, b) in entries.items()],
                           heroes=[SimpleNamespace(tid=i + 1, epLevel=e, quality=q, gs=1000 - 10 * i)
                                   for i, (e, q) in enumerate(heroes)], fairies=[])
    return {"user": user, "note": "account test", "user_dir": "/captures/login-1", "user_ms": OPEN * 1000,
            "name": None, "uid": 1}


class Show(unittest.TestCase):
    def run_show(self, argv, cfg=None, acc=None, now=OPEN + 16 * modes.DAY + 3600, subs=None):
        """`subs` {hero: its subordinate unit tids} stands in for the config's `Unit.SubordinateID` (none)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(raid, "_config", return_value=(None, cfg or make_cfg())), \
                mock.patch.object(raid, "_account", return_value=acc or account()), \
                mock.patch.object(raid.lineup, "subordinate_tids", return_value=lambda h: (subs or {}).get(h, ())), \
                mock.patch.object(raid, "_now", return_value=now), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = raid.main(["show", "captures", *argv])
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_a_given_date(self):
        # day 16: lower limit 760, so the roster is at 760, 760, 760; phase 3 floors have enemy levels 1240 and 1250
        code, lines, err = self.run_show(["--date", "2030-01-16"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[0], "account test; login of login-1, 2030-01-01 00:00 UTC")
        self.assertEqual(lines[1], "Stellar Ascent 2030-01-16: schedule 703 (raid 4) opened 2030-01-01 00:00 UTC, "
                                   "closes 2030-01-22 00:00 UTC, day 16, phase 3")
        self.assertEqual(lines[2], "  standard level 9016: season level 760 to 960 (shown 1000 to 1200)")
        self.assertEqual(lines[3], "  roster: 3 heroes; after the clamp the highest season levels are 760, 760 and "
                                   "the highest qualities 17, 17")
        self.assertEqual(lines[4], "  floor 1 (enemy level 1240): the level cut is total")
        self.assertEqual(lines[5], "  floor 2 (enemy level 1250): the level cut is total")
        self.assertEqual(lines[6], "  day 16 (2030-01-16), season level 760 to 960: floors that can be damaged: none "
                                   "(0 of 2)")
        self.assertEqual(len(lines), 6 + 6 + 1)   # one line per remaining day, 16 to 21
        self.assertEqual(lines[-1], "UNVERIFIED: mode 81 has no reference battle")

    def test_the_default_is_the_last_day_of_the_open_phase(self):
        # two heroes above the cap play at 960 (shown 1200): floor 1 is 40 levels above, floor 2 exactly 50
        heroes = ((1000, 17), (990, 15), (10, 13))
        code, lines, _ = self.run_show([], acc=account(heroes))
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "Stellar Ascent 2030-01-21, the last day of phase 3 (default): schedule 703 "
                                   "(raid 4) opened 2030-01-01 00:00 UTC, closes 2030-01-22 00:00 UTC, day 21, phase 3")
        self.assertIn("season levels are 960, 960 and the highest qualities 17, 15", lines[3])
        self.assertEqual(lines[4], "  floor 1 (enemy level 1240): damage x0.260 (cut 0.80, quality bonus 0.30)")
        self.assertEqual(lines[5], "  floor 2 (enemy level 1250): the level cut is total")
        self.assertEqual(lines[6], "  day 21 (2030-01-21), season level 810 to 960: floors that can be damaged: 1 "
                                   "(1 of 2)")
        self.assertEqual(len(lines), 8)
        # in phase 1 the default is day 7
        code, lines, _ = self.run_show([], now=OPEN + 5)
        self.assertIn("Stellar Ascent 2030-01-07, the last day of phase 1 (default)", lines[1])

    def test_a_floor_without_the_effect_has_no_cut(self):
        cfg = make_cfg()
        cfg["groups"][331]["effects"] = []
        code, lines, _ = self.run_show(["--date", "2030-01-16"], cfg=cfg)
        self.assertEqual(lines[4], "  floor 1 (enemy level 1240): damage x1.000 (no field effect 91)")
        self.assertIn("floors that can be damaged: 1 (1 of 2)", lines[6])

    def test_a_compress_factor_other_than_99999_stops_naming_it(self):
        code, lines, err = self.run_show(["--date", "2030-01-16"], cfg=make_cfg(factors=(5, 99999)))
        self.assertEqual((code, lines), (1, []))
        self.assertIn("LowerCompressFactorEp 5 is not 99999", err)
        self.assertIn("StdLv 9016", err)

    def test_a_day_past_the_standard_levels_stops_naming_the_day(self):
        code, lines, err = self.run_show(["--date", "2030-01-20"], cfg=make_cfg(std_days=19))
        self.assertEqual((code, lines), (1, []))
        self.assertIn("no standard level for day 20", err)
        # a day that has its level still stops when a later day of the phase has none
        code, lines, err = self.run_show(["--date", "2030-01-18"], cfg=make_cfg(std_days=19))
        self.assertEqual((code, lines), (1, []))
        self.assertIn("no standard level for day 20", err)

    def test_a_date_outside_the_schedule_exits_1_naming_the_option(self):
        for date in ("2029-12-31", "2030-01-22"):
            code, lines, err = self.run_show(["--date", date])
            self.assertEqual((code, lines), (1, []))
            self.assertIn("give --date", err)
        code, lines, err = self.run_show([], now=CLOSE + 5)   # no date, and none open now
        self.assertEqual(code, 1)
        self.assertIn("give --date", err)

    def test_a_login_without_the_schedule_and_a_floor_that_does_not_resolve_stop(self):
        code, _, err = self.run_show(["--date", "2030-01-16"], acc=account(entries={9: (OPEN, 0)}))
        self.assertEqual(code, 1)
        self.assertIn("the login has no Stellar Ascent schedule", err)
        cfg = make_cfg()
        cfg["groups"][332]["npcs"] = 2
        code, lines, err = self.run_show(["--date", "2030-01-16"], cfg=cfg)
        self.assertEqual((code, lines), (1, []))
        self.assertIn("floor 2: BattleGroup 332: the field has NPC units", err)

    def test_bad_arguments_exit_2_before_any_runtime(self):
        for argv in (["--acct", "one", "--uid", "5"], ["--date", "01-16"], ["--date", "2030-02-30"],
                     ["--date", "2030-1-16"], ["--account-from", "auto", "--account-from", "none"]):
            with mock.patch.object(raid, "_config", side_effect=AssertionError("a runtime was started")), \
                    mock.patch.object(raid, "_account", side_effect=AssertionError("the account was read")), \
                    contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                raid.main(["show", "captures", *argv])
            self.assertEqual(e.exception.code, 2, argv)
            self.assertTrue(err.getvalue())


class FloorsCommand(unittest.TestCase):
    def run_floors(self, cfg):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(raid, "_config", return_value=(None, cfg)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = raid.main(["floors"])
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_exit_0_when_full_and_1_naming_the_first_floor_when_not(self):
        code, lines, err = self.run_floors(make_cfg())
        self.assertEqual((code, err, len(lines)), (0, "", 5))
        cfg = make_cfg()
        cfg["groups"][312]["monsters"] = 6
        cfg["groups"][331]["npcs"] = 1
        code, lines, err = self.run_floors(cfg)
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 5)   # the counts are printed either way
        self.assertIn("raid 4 floor 4102 (phase 1, floor 2)", err)
        self.assertIn("6 enemies", err)
        self.assertIn("(1 more)", err)

    def test_another_pack_is_refused_before_any_runtime(self):
        with mock.patch.object(raid.lineup, "need_hotupdate_pack", side_effect=lambda what, fail: fail(what)), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
            raid.main(["floors"])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("stellar-ascent", err.getvalue())


class Reader(unittest.TestCase):
    def stub_ed(self):
        """A Lua runtime whose `ed` answers the reader's lookups over made-up tables."""
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute("""
            local T = {
              TowerRaid = {[4] = {StdLvIDs = {9001, 9002}}, [5] = {StdLvIDs = {}}},
              TowerRaidFloor = {[4] = {
                [4101] = {Phase = 1, DisplayFloor = 1, BattleGroupID = 311, UnlockCondition = 'first'},
                [4102] = {Phase = 1, DisplayFloor = 2, BattleGroupID = 312, UnlockCondition = 'second'},
                [4103] = {Phase = 1, DisplayFloor = 3, BattleGroupID = 313, UnlockCondition = 'third'}}},
              TowerRaidPhase = {[4] = {{StartDays = 0, RemainingDays = 2}, {StartDays = 2, RemainingDays = 3}}},
              Schedule = {[703] = {Type = 58, ParamID = 4}, [702] = {Type = 17, ParamID = 9}},
              StdLv = {[9001] = {LowerLimitEp = 610, UpperLimitEp = 960, LowerCompressFactorEp = 99999,
                                 UpperCompressFactorEp = 7},
                       [9003] = {LowerLimitEp = 1, UpperLimitEp = 2, LowerCompressFactorEp = 3,
                                 UpperCompressFactorEp = 4}},
              BattleAttrRule = {[2] = {UseCampPet = false}, [6] = {UseCampPet = true}},
            }
            local B = {
              BattleGroup = {[311] = {FieldIDs = {3110}, Mode = 81}, [313] = {FieldIDs = {55, 56}, Mode = 73}},
              BattleField = {
                [3110] = {EnemyLevel = 920, MaxHeroNumber = 3, EffectList = {91, 4}, MonsterIDList = {1, 1, 2, 2, 3},
                          NPCList = {}, LimitArray = {}, PrLimitArray = {}},
                [55] = {MaxHeroNumber = 5, MonsterIDList = {1}, NPCList = {8, 3}, LimitArray = {1, 2, 3}}},
            }
            loaded = {}
            ed = {ConfigMgr = {LoadConfigFile = function(self, n) loaded[#loaded + 1] = n end}}
            ed.getDataTable = function(n) return T[n] end
            ed.lookupBattleConfig = function(t, c, id)
              local r = B[t] and B[t][id]
              if r == nil then return nil end
              if c == nil then return r end
              return r[c]
            end
            ed.GetBattleModeCategory = function(m) return m == 81 and 51 or nil end
            ed.getDefaultAttrRuleID = function(g, m, c) return g == 313 and 6 or 2, c end
            enum = {FormationPrLimit = {}}
        """)
        return lua

    def test_the_reader_returns_the_tables_and_only_the_groups_the_config_holds(self):
        cfg = raid.read_raid_config(self.stub_ed())
        self.assertEqual(cfg["schedules"], {703: 4})
        self.assertEqual(cfg["std"], {9001: (610, 960, 99999, 7)})   # 9002 has no row; 9003 is not named
        self.assertEqual(cfg["raids"][4]["std"], {1: 9001, 2: 9002})
        self.assertEqual(cfg["raids"][5], {"std": {}, "floors": {}, "phases": {}})
        self.assertEqual(cfg["raids"][4]["phases"], {1: (0, 2), 2: (2, 3)})
        self.assertEqual(cfg["raids"][4]["floors"], {4101: (1, 1, 311, "first"), 4102: (1, 2, 312, "second"),
                                                     4103: (1, 3, 313, "third")})
        self.assertEqual(sorted(cfg["groups"]), [311, 313])
        self.assertEqual(cfg["groups"][311], {
            "mode": 81, "fields": 1, "field": 3110, "enemy_level": 920, "max_heroes": 3, "effects": [91, 4],
            "monsters": 5, "npcs": 0, "limit_array": 0, "limits": NO_LIMIT, "rule": 2, "camp_pet": False})
        g = cfg["groups"][313]
        self.assertEqual((g["mode"], g["fields"], g["field"], g["enemy_level"], g["effects"], g["monsters"],
                          g["npcs"], g["limit_array"], g["rule"], g["camp_pet"]),
                         (73, 2, 55, 0, [], 1, 2, 3, 6, True))
        self.assertIsNone(raid.shape_problem(cfg["groups"][311]))
        self.assertIn("Mode is 73", raid.shape_problem(g))


def rule_play(cfg, change=None):
    """A stand-in for the engine that follows the rules: every unit at the clamp, the two values `level_cut` of
    them, damage 0 under a total cut and above 0 otherwise, nothing stored on a floor without the effect.
    `change(group, kind, got, seen)` may return another (got, seen) or raise; kind is below, inside, above or rule."""
    def play(group, heroes, std, rule=0):
        g = cfg["groups"][group]
        lower, upper = cfg["std"][std][:2]
        units = [{"common": True, "epLevel": raid.std_clamp(h["epLevel"], lower, upper), "quality": h["quality"]}
                 for h in heroes]
        seen, cut = None, 0
        if 91 in g["effects"]:
            bonus, cut = raid.level_cut(g["enemy_level"], [u["epLevel"] for u in units], [u["quality"] for u in units])
            seen = {"dmgadd": bonus, "dmglow": cut, "units": units}
        got = (2, 0) if cut >= 1 else (1, 500 + heroes[0]["quality"])
        kind = "rule" if rule else {13: "below", 15: "inside", 17: "above"}[heroes[0]["quality"]]
        if change is not None:
            return change(group, kind, got, seen) or (got, seen)
        return got, seen
    return play


def at(group, kind, new):
    """A `change` for `rule_play`: `new(got, seen)` for the one battle (group, kind), the rule's answer for the rest."""
    return lambda g, k, got, seen: new(got, seen) if (g, k) == (group, kind) else None


def boom(got, seen):
    raise RuntimeError("Lua: boom")


FULL = ["host: 18 of 18 battles played, 0 failures",
        "standard level: 54 of 54 units at the clamp",
        "field effect 91: 18 of 18 battles at the rule's two values",
        "total cut: damage 0 in 13 of 13 battles",
        "partial or no cut: damage above 0 in 5 of 5 battles",
        "rule 0 equals the default rule: 6 of 6 floors"]


class CheckRules(unittest.TestCase):
    def test_the_three_teams(self):
        self.assertEqual(raid.check_heroes("below", 743, 960),
                         [{"tid": t, "level": 240, "quality": 13, "epLevel": 0} for t in (1, 2, 3)])
        self.assertEqual([(h["epLevel"], h["quality"]) for h in raid.check_heroes("inside", 743, 960)], [(753, 15)] * 3)
        self.assertEqual([(h["epLevel"], h["quality"]) for h in raid.check_heroes("above", 743, 960)], [(1010, 17)] * 3)

    def test_the_floors_with_the_standard_level_of_the_last_day_of_their_phase(self):
        self.assertEqual(raid.check_floors(make_cfg(), 4), [
            (1, 1, 4101, 311, 9007, 670, 960), (1, 2, 4102, 312, 9007, 670, 960),
            (2, 1, 4201, 321, 9014, 740, 960), (2, 2, 4202, 322, 9014, 740, 960),
            (3, 1, 4301, 331, 9021, 810, 960), (3, 2, 4302, 332, 9021, 810, 960)])
        cfg = make_cfg()
        del cfg["groups"][321]   # a floor without a group in the pack is left out, not refused
        self.assertEqual([f[3] for f in raid.check_floors(cfg, 4)], [311, 312, 322, 331, 332])

    def test_what_stops_before_any_battle(self):
        cases = ((8, None, "no raid 8"), (3, None, "none of its 1 floors has a group in the pack"),
                 (4, lambda c: c["groups"][322].update(npcs=1), "raid 4 phase 2 floor 2: BattleGroup 322: the field "
                                                                "has NPC units"),
                 (4, lambda c: c["std"].update({9014: (740, 960, 99999, 5)}), "UpperCompressFactorEp 5"),
                 (4, lambda c: c["raids"][4]["std"].pop(21), "no standard level for day 21"),
                 (4, lambda c: c["raids"][4]["phases"].pop(2), "TowerRaidPhase has no phase 2"))
        for number, change, text in cases:
            cfg = make_cfg()
            if change:
                change(cfg)
            with self.assertRaises(ValueError) as e:
                raid.check_floors(cfg, number)
            self.assertIn(text, str(e.exception))

    def test_the_stored_values_go_through_level_cut_with_units_that_are_not_common_left_out(self):
        units = [{"common": True, "epLevel": 700, "quality": 15}, {"common": False, "epLevel": 999, "quality": 30},
                 {"common": True, "epLevel": 720, "quality": 16}]
        bonus, cut = raid.level_cut(1000, [700, 720], [15, 16])
        self.assertTrue(raid.effect_equal(True, 1000, {"dmgadd": bonus, "dmglow": cut, "units": units}))
        other = raid.level_cut(1000, [700, 999, 720], [15, 30, 16])   # what counting the third unit would give
        self.assertNotEqual(other, (bonus, cut))
        self.assertFalse(raid.effect_equal(True, 1000, {"dmgadd": other[0], "dmglow": other[1], "units": units}))
        # a subordinate the engine lists as a common unit counts, with the level and quality it carries
        twice = units + [{"common": True, "epLevel": 720, "quality": 16}]
        with_sub = raid.level_cut(1000, [700, 720, 720], [15, 16, 16])
        self.assertNotEqual(with_sub, (bonus, cut))
        self.assertTrue(raid.effect_equal(True, 1000, {"dmgadd": with_sub[0], "dmglow": with_sub[1], "units": twice}))
        # compared with ==: a value one float step away is not the rule's
        self.assertFalse(raid.effect_equal(True, 1000, {"dmgadd": bonus + 1e-12, "dmglow": cut, "units": units}))
        self.assertFalse(raid.effect_equal(True, 1000, {"dmglow": cut, "units": units}))   # a value not stored
        # no common unit listed: the rule's values for none
        self.assertTrue(raid.effect_equal(True, 1000, {"dmgadd": 0, "dmglow": (0.02 * (240 - 1000)) * -1, "units": []}))

    def test_nothing_stored_on_a_floor_with_the_effect_is_not_equal(self):
        self.assertFalse(raid.effect_equal(True, 1000, None))
        self.assertTrue(raid.effect_equal(False, 1000, None))    # a floor without the effect counts when nothing is
        self.assertFalse(raid.effect_equal(False, 1000, {"dmgadd": 0, "dmglow": 0, "units": []}))

    def test_rows_and_lines_of_a_host_that_follows_the_rules(self):
        cfg = make_cfg()
        rows = raid.check_rows(cfg, raid.check_floors(cfg, 4), rule_play(cfg))
        self.assertEqual(len(rows), 24)
        self.assertEqual([r["kind"] for r in rows[:4]], ["below", "inside", "above", "rule"])
        self.assertEqual([(r["rule"], r["want_ep"], r["heroes"], r["effect"], r["enemy_level"]) for r in rows[:4]],
                         [(0, 670, 3, True, 1080), (0, 680, 3, True, 1080), (0, 960, 3, True, 1080),
                          (2, 680, 3, True, 1080)])
        self.assertEqual(raid.check_counts(rows), (FULL, []))


class Probe(unittest.TestCase):
    """The wrapper on a stub `ed`: a script table that appears only when "loaded", three units of which one is not a
    common unit, and a battle-start logic that sets the two values and returns three values, one of them nil."""

    def stub(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute("""
            calls, asked = 0, {}
            local units = {
              {epLevel = 700, quality = 15, IsCommonUnit = function() return true end},
              {epLevel = 999, quality = 30, IsCommonUnit = function() return nil end},
              {epLevel = 720, quality = 16, IsCommonUnit = function() return 1 end}}
            ed = {BattleEngine = {ForEachAliveUnit = function(self, camp) asked[#asked + 1] = camp; return units end}}
            function load_script()
              ed.battleSkill = {Tower_lvadddmgbuff = {RunBattleStartLogic = function(base, unit, extra)
                calls = calls + 1
                base(unit)
                unit.dmgadd, unit.dmglow = 0.25, 1.0
                return 'a', nil, extra
              end}}
            end
            function start(extra)
              local unit = {}
              local a, b, c = ed.battleSkill.Tower_lvadddmgbuff.RunBattleStartLogic(function(u) u.base = true end,
                                                                                    unit, extra)
              return unit.base, a, b, c
            end
        """)
        return lua

    def test_nothing_to_wrap_before_the_script_is_loaded(self):
        lua = self.stub()
        self.assertIs(raid.install_probe(lua), False)
        self.assertIsNone(lua.globals().RAID_CHECK_SEEN)

    def test_the_wrapper_stores_the_values_and_the_units_and_passes_the_results_on(self):
        from gamelab.sim import host
        lua = self.stub()
        lua.globals().load_script()
        self.assertIs(raid.install_probe(lua), True)
        self.assertEqual(lua.globals().start("x"), (True, "a", None, "x"))   # the original ran, its results kept
        seen = host.to_py(lua.globals().RAID_CHECK_SEEN)
        self.assertEqual(seen, {"dmgadd": 0.25, "dmglow": 1.0, "units": [
            {"common": True, "epLevel": 700, "quality": 15}, {"common": False, "epLevel": 999, "quality": 30},
            {"common": True, "epLevel": 720, "quality": 16}]})
        self.assertEqual(list(lua.globals().asked.values()), [1])   # the player's side
        # the stored values are the rule's for the two common units, the third left out
        self.assertEqual(raid.level_cut(1000, [700, 720], [15, 16]), (0.25, 1.0))
        self.assertTrue(raid.effect_equal(True, 1000, seen))

    def test_a_second_install_wraps_nothing_more(self):
        lua = self.stub()
        lua.globals().load_script()
        self.assertTrue(raid.install_probe(lua))
        self.assertTrue(raid.install_probe(lua))
        lua.globals().start("x")
        self.assertEqual((lua.globals().calls, len(lua.globals().asked)), (1, 1))


class Player(unittest.TestCase):
    WARM = (311, ["hero"], 9007, 0)

    def make(self, battle, probe=True, warm=WARM, runtimes=("rt2", "rt3")):
        """(player or the exception of its start, events) with `_check_battle` and the runtime builders replaced."""
        from gamelab.sim import host
        events = []

        def check_battle(lua, group, heroes, std, rule, seed):
            events.append(("battle", lua, group, std, rule, seed))
            return battle(lua, group)

        def install(lua):
            events.append(("probe", lua))
            return probe

        made = iter(runtimes)
        patches = [mock.patch.object(raid, "_check_battle", check_battle),
                   mock.patch.object(raid, "install_probe", install),
                   mock.patch.object(host, "new_runtime", lambda: next(made)),
                   mock.patch.object(host, "load", lambda lua: events.append(("load", lua)))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        try:
            return raid._Player("rt1", warm, 77), events
        except raid.CheckError as e:
            return e, events

    def test_the_warm_up_battle_comes_before_the_wrapper(self):
        play, events = self.make(lambda lua, group: ((1, 5), None))
        self.assertEqual(events, [("battle", "rt1", 311, 9007, 0, 77), ("probe", "rt1")])
        self.assertEqual(play(312, ["h"], 9008, 2), ((1, 5), None))
        self.assertEqual(events[2:], [("battle", "rt1", 312, 9008, 2, 77)])

    def test_a_host_error_rebuilds_the_runtime_and_installs_the_wrapper_again(self):
        def battle(lua, group):
            if group == 666:
                raise RuntimeError("Lua: x")
            return (1, 5), None
        play, events = self.make(battle)
        del events[:]
        with self.assertRaises(RuntimeError):
            play(666, ["h"], 9008)
        self.assertEqual(events, [("battle", "rt1", 666, 9008, 0, 77), ("load", "rt2"),
                                  ("battle", "rt2", 311, 9007, 0, 77), ("probe", "rt2")])
        self.assertEqual(play.lua, "rt2")
        play(312, ["h"], 9008)
        self.assertEqual(events[-1], ("battle", "rt2", 312, 9008, 0, 77))

    def test_a_failed_warm_up_or_no_script_after_it_stops(self):
        def fails(lua, group):
            raise ValueError("no BattleGroup 311 in the game's config")
        got, _ = self.make(fails)
        self.assertIsInstance(got, raid.CheckError)
        self.assertIn("the warm-up battle (BattleGroup 311) failed: no BattleGroup 311", str(got))
        got, _ = self.make(lambda lua, group: ((1, 5), None), probe=False)
        self.assertIsInstance(got, raid.CheckError)
        self.assertIn("did not load the effect script", str(got))

    def test_a_raid_without_the_effect_has_no_warm_up_and_no_wrapper(self):
        play, events = self.make(lambda lua, group: ((1, 5), None), warm=None)
        self.assertEqual(events, [])
        play(312, ["h"], 9008)
        self.assertEqual(events, [("battle", "rt1", 312, 9008, 0, 77)])

    def test_one_battle_sets_the_standard_level_and_the_rule_and_reads_what_was_stored(self):
        from gamelab.sim import host
        sent = []

        def run(lua, msg, ults=None):
            sent.append((dict(msg["data"]), ults))
            lua.globals().RAID_CHECK_SEEN = {"dmgadd": 0.5} if msg["data"]["attrRuleID"] else None
            return {"result": 1, "damage": 40} if msg["data"]["attrRuleID"] else {}

        lua = mock.Mock()
        lua.globals.return_value = SimpleNamespace(RAID_CHECK_SEEN="left over")
        with mock.patch.object(host, "stage", lambda lua, g, heroes, seed: {"data": {"stdLvID": 0, "attrRuleID": 0,
                                                                                    "groupID": g, "seed": seed}}), \
                mock.patch.object(host, "run", run), mock.patch.object(host, "to_py", dict), \
                mock.patch.object(host, "default_ults", return_value=("auto", 81)):
            self.assertEqual(raid._check_battle(lua, 311, ["h"], 9007, 0, 77), ((0, 0), None))
            self.assertEqual(raid._check_battle(lua, 311, ["h"], 9007, 2, 77), ((1, 40), {"dmgadd": 0.5}))
        self.assertEqual(sent, [({"stdLvID": 9007, "attrRuleID": 0, "groupID": 311, "seed": 77}, "auto"),
                                ({"stdLvID": 9007, "attrRuleID": 2, "groupID": 311, "seed": 77}, "auto")])


class Check(unittest.TestCase):
    def run_check(self, change=None, cfg=None, argv=("--raid", "4"), player=None):
        cfg = cfg or make_cfg()
        made = []

        def make_player(lua, warm, seed):
            made.append((warm, seed))
            if player is not None:
                return player()
            return rule_play(cfg, change)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(raid, "_config", return_value=(None, cfg)), \
                mock.patch.object(raid, "_Player", make_player), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = raid.main(["check", *argv])
        return code, out.getvalue().splitlines(), err.getvalue(), made

    def test_a_host_that_follows_the_rules_is_full(self):
        code, lines, err, made = self.run_check()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[0], "raid 4: 6 floors, seed 2654435761; a floor's battles: below, inside, above, and "
                                   "inside under the default rule")
        self.assertEqual(lines[1:], FULL)
        # the warm-up battle: the inside team of the first floor that has the effect, under rule 0
        self.assertEqual(made, [((311, raid.check_heroes("inside", 670, 960), 9007, 0), 2654435761)])
        code, lines, _, made = self.run_check(argv=("--raid", "4", "--seed", "77"))
        self.assertEqual((code, made[0][1]), (0, 77))
        self.assertIn("seed 77;", lines[0])

    def test_each_line_that_is_not_full_exits_1_naming_the_first_battle(self):
        def off_clamp(got, seen):   # the third unit a level below the clamp: not one of the rule's two highest
            units = seen["units"][:2] + [dict(seen["units"][2], epLevel=seen["units"][2]["epLevel"] - 1)]
            return got, dict(seen, units=units)
        cases = (
            (at(321, "above", boom), {0: "host: 17 of 18 battles played, 1 failures",
                                      1: "standard level: 51 of 54 units at the clamp",
                                      2: "field effect 91: 17 of 18 battles at the rule's two values",
                                      4: "partial or no cut: damage above 0 in 4 of 4 battles"},
             "phase 2 floor 1 (BattleGroup 321), above: host failure: Lua: boom"),
            (at(322, "rule", boom), {0: "host: 18 of 18 battles played, 1 failures",
                                     5: "rule 0 equals the default rule: 5 of 6 floors"},
             "phase 2 floor 2 (BattleGroup 322), rule: host failure: Lua: boom"),
            (at(312, "inside", off_clamp), {1: "standard level: 53 of 54 units at the clamp"},
             "phase 1 floor 2 (BattleGroup 312), inside: 2 of 3 units at season level 680 (the engine has [679, 680])"),
            (at(312, "inside", lambda got, seen: (got, dict(seen, units=seen["units"][:2]))),
             {1: "standard level: 53 of 54 units at the clamp"}, "2 of 3 units at season level 680"),
            (at(331, "above", lambda got, seen: (got, dict(seen, dmgadd=seen["dmgadd"] + 0.1))),
             {2: "field effect 91: 17 of 18 battles at the rule's two values"},
             "phase 3 floor 1 (BattleGroup 331), above: the engine has ("),
            (at(311, "below", lambda got, seen: (got, None)),
             {1: "standard level: 51 of 54 units at the clamp",
              2: "field effect 91: 17 of 18 battles at the rule's two values",
              3: "total cut: damage 0 in 12 of 12 battles"}, "(nothing was stored)"),
            (at(311, "below", lambda got, seen: ((2, 7), seen)), {3: "total cut: damage 0 in 12 of 13 battles"},
             "phase 1 floor 1 (BattleGroup 311), below: damage 7 under a cut of"),
            (at(322, "rule", lambda got, seen: ((1, 999), seen)), {5: "rule 0 equals the default rule: 5 of 6 floors"},
             "phase 2 floor 2 (BattleGroup 322): rule 0 gives result and damage (2, 0), rule 2 gives (1, 999)"),
        )
        for change, differ, text in cases:
            code, lines, err, _ = self.run_check(change)
            want = list(FULL)
            for i, line in differ.items():
                want[i] = line
            self.assertEqual(lines[1:], want, text)
            self.assertEqual(code, 1, text)
            self.assertIn("raid: not full: ", err)
            self.assertIn(text, err)

    def test_a_partial_cut_with_no_damage_is_reported_and_not_a_failure(self):
        code, lines, err, _ = self.run_check(at(331, "above", lambda got, seen: ((2, 0), seen)))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[5], "partial or no cut: damage above 0 in 4 of 5 battles")
        self.assertEqual(lines[1:5] + lines[6:], FULL[:4] + FULL[5:])

    def test_a_floor_without_the_effect_counts_when_nothing_was_stored(self):
        cfg = make_cfg()
        cfg["groups"][311].update(effects=[], field=5)
        code, lines, err, made = self.run_check(cfg=cfg)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[2], "standard level: 45 of 45 units at the clamp; 3 battles on floors without field "
                                   "effect 91: units not read")
        self.assertEqual(lines[3], "field effect 91: 18 of 18 battles at the rule's two values (3 on floors without "
                                   "the effect: no value stored)")
        self.assertEqual(lines[4:6], ["total cut: damage 0 in 11 of 11 battles",
                                      "partial or no cut: damage above 0 in 7 of 7 battles"])
        self.assertEqual(made[0][0][0], 312)   # the warm-up is on the first floor that has the effect
        # a value stored on such a floor is not the rule's
        code, lines, err, _ = self.run_check(
            at(311, "inside", lambda got, seen: (got, {"dmgadd": 0, "dmglow": 0, "units": []})), cfg=cfg)
        self.assertEqual(code, 1)
        self.assertIn("field effect 91: 17 of 18 battles", lines[3])
        self.assertIn("stored a value on a floor without field effect 91", err)

    def test_a_raid_without_the_effect_plays_with_no_warm_up(self):
        cfg = make_cfg()
        for g in cfg["groups"].values():
            g["effects"] = []
        code, lines, _, made = self.run_check(cfg=cfg)
        self.assertEqual((code, made), (0, [(None, 2654435761)]))
        self.assertEqual(lines[2], "standard level: 0 of 0 units at the clamp; 18 battles on floors without field "
                                   "effect 91: units not read")
        self.assertEqual(lines[4], "total cut: damage 0 in 0 of 0 battles")

    def test_what_the_reader_does_not_know_stops_before_any_battle(self):
        def never():
            raise AssertionError("a battle was set up")
        code, lines, err, made = self.run_check(argv=("--raid", "8"), player=never)
        self.assertEqual((code, lines, made), (1, [], []))
        self.assertIn("raid: TowerRaidFloor has no raid 8", err)
        cfg = make_cfg()
        cfg["groups"][332]["npcs"] = 2
        code, lines, err, made = self.run_check(cfg=cfg, player=never)
        self.assertEqual((code, lines, made), (1, [], []))
        self.assertIn("raid 4 phase 3 floor 2: BattleGroup 332: the field has NPC units", err)

    def test_a_warm_up_that_fails_exits_1(self):
        def player():
            raise raid.CheckError("the warm-up battle (BattleGroup 311) failed: Lua: x")
        code, lines, err, _ = self.run_check(player=player)
        self.assertEqual((code, lines), (1, []))
        self.assertIn("raid: the warm-up battle (BattleGroup 311) failed", err)

    def test_bad_arguments_exit_2_before_any_runtime(self):
        for argv in ([], ["--raid", "0"], ["--raid", "x"], ["--raid", "4", "--seed", "1"],
                     ["--raid", "4", "--seed", "4294967296"], ["--raid", "4", "--seed", "x"], ["--raid", "4", "extra"]):
            with mock.patch.object(raid, "_config", side_effect=AssertionError("a runtime was started")), \
                    contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                raid.main(["check", *argv])
            self.assertEqual(e.exception.code, 2, argv)
            self.assertTrue(err.getvalue())


class Reference(unittest.TestCase):
    """`reference` with stand-ins for the capture readers, the host and `modes.rebuild`: one made-up battle of mode
    81 (group 512, result 1, damage 900) in the first folder."""
    ACC = {"data": object(), "up": SimpleNamespace(fields=[SimpleNamespace(self=object())]), "user": object()}

    def battle(self, frame=4):
        d = SimpleNamespace(mode=81, groupID=512, attrRuleID=0, stdLvID=9001, seed=3)
        return ("cap-a", Path("s_dn.bin"), frame, "p", d, SimpleNamespace(result=1, damage=900))

    def run_reference(self, battles, rebuilt=("ok", (1, 900)), ran=None, read=None, dirs=("w/cap-a", "w/cap-b")):
        """(exit code, printed lines, the calls in order)"""
        from gamelab.sim import host
        order = []

        def need(what, fail):
            order.append(("pack", what))

        def new_runtime():
            order.append("runtime")
            return mock.Mock()

        def own_battles(ds, pool, key, wanted, uid=None):
            order.append(("battles", tuple(ds), tuple(wanted)))
            return battles if list(ds) == [dirs[0]] else []

        def read_account(ds, pool, key, **kw):
            order.append(("login", tuple(ds), kw))
            return read() if read is not None else self.ACC

        def run(lua, msg, ults=None):
            order.append("run")
            return ran() if ran is not None else {"result": 1, "damage": 900}

        def rebuild(acc, data0, cfg, tpl_self, o, d):
            order.append("rebuild")
            return rebuilt

        out = io.StringIO()
        with mock.patch.object(host, "available", return_value=True), \
                mock.patch.object(host, "pool", return_value=mock.MagicMock()), \
                mock.patch.object(host, "new_runtime", new_runtime), mock.patch.object(host, "load"), \
                mock.patch.object(host, "run", run), mock.patch.object(host, "lua_shape", return_value={}), \
                mock.patch.object(raid.codec, "request_key", return_value=b"k"), \
                mock.patch.object(raid.lineup, "need_hotupdate_pack", need), \
                mock.patch("tools.replay_battles.battle_msg", return_value=object()), \
                mock.patch("google.protobuf.message_factory.GetMessageClass"), \
                mock.patch.object(modes, "own_battles", own_battles), \
                mock.patch.object(raid.accounts, "read_account", read_account), \
                mock.patch.object(raid.lineup, "play_account", return_value=(object(), {})), \
                mock.patch.object(modes, "rebuild", rebuild), \
                mock.patch.object(raid, "profile_differences", return_value=["self", "items"]), \
                contextlib.redirect_stdout(out):
            code = raid.main(["reference", *dirs])
        return code, out.getvalue().splitlines(), order

    def test_no_battle_is_unverified_and_starts_no_runtime(self):
        code, lines, order = self.run_reference([])
        self.assertEqual((code, lines), (0, ["mode 81 (Stellar Ascent): 0 own battles recorded: UNVERIFIED"]))
        self.assertEqual(order, [("pack", "stellar-ascent"), ("battles", ("w/cap-a",), (81,)),
                                 ("battles", ("w/cap-b",), (81,))])

    def test_one_equal_battle(self):
        code, lines, order = self.run_reference([self.battle()])
        self.assertEqual((code, lines), (0, ["mode 81 (Stellar Ascent): host on the server's input equals the server "
                                             "in 1 of 1; rebuilt from the template and the login: 1 of 1"]))
        # the folder's own login, never another folder's or today's
        self.assertIn(("login", ("w/cap-a",), {"account_from": "none"}), order)
        self.assertEqual(order.count("run"), 1)
        self.assertEqual(order.count("rebuild"), 1)

    def test_one_rebuilt_battle_that_differs_names_the_fields(self):
        code, lines, _ = self.run_reference([self.battle()], rebuilt=("ok", (2, 100)))
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["  cap-a #4 group 512: rebuilt differs; BtData fields that differ from the profile: "
                                 "self, items",
                                 "mode 81 (Stellar Ascent): host on the server's input equals the server in 1 of 1; "
                                 "rebuilt from the template and the login: 0 of 1"])

    def test_the_host_on_the_servers_input_differs_or_fails(self):
        code, lines, _ = self.run_reference([self.battle()], ran=lambda: {"result": 1, "damage": 5})
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["  cap-a #4 group 512: host on the server's input differs",
                                 "mode 81 (Stellar Ascent): host on the server's input equals the server in 0 of 1; "
                                 "rebuilt from the template and the login: 1 of 1"])

        def fails():
            raise RuntimeError("Lua: x")
        code, lines, order = self.run_reference([self.battle(4), self.battle(9)], ran=fails)
        self.assertEqual(code, 1)
        self.assertEqual(lines[:2], ["  cap-a #4 group 512: host on the server's input failed",
                                     "  cap-a #9 group 512: host on the server's input failed"])
        self.assertIn("equals the server in 0 of 2; rebuilt from the template and the login: 2 of 2", lines[2])
        self.assertEqual(order.count("runtime"), 3)   # the config runtime, and a fresh one after the failure

    def test_a_folder_with_no_login_counts_no_template(self):
        def no_login():
            raise raid.accounts.registry.AccountError("no login in the folders read")
        for read in (no_login, lambda: {**self.ACC, "data": None}):
            code, lines, order = self.run_reference([self.battle()], read=read)
            self.assertEqual(code, 1)
            self.assertEqual(lines, ["mode 81 (Stellar Ascent): host on the server's input equals the server in 1 of "
                                     "1; rebuilt from the template and the login: 0 of 1; not rebuilt: no template 1"])
            self.assertNotIn("rebuild", order)

    def test_a_battle_the_rebuild_refuses_is_counted_by_its_reason(self):
        code, lines, _ = self.run_reference([self.battle(4), self.battle(9)], rebuilt=("no roster hero", None))
        self.assertEqual(code, 1)
        self.assertTrue(lines[-1].endswith("rebuilt from the template and the login: 0 of 2; not rebuilt: no roster "
                                           "hero 2"))

    def test_another_pack_is_refused_before_any_file_is_read(self):
        with mock.patch.object(raid.lineup, "need_hotupdate_pack", side_effect=lambda what, fail: fail(what)), \
                mock.patch.object(modes, "own_battles", side_effect=AssertionError("a capture was read")), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
            raid.main(["reference", "w/cap-a"])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("stellar-ascent", err.getvalue())


class ProfileFields(unittest.TestCase):
    """The field names `reference` prints, on a hand-built schema (tests/stage_schema): a template of stage 7 with
    heroes 1 and 2, and a server message for group 512 with heroes 8 and 9 and artifact 4."""

    def setUp(self):
        from tests.stage_schema import classes
        cls = classes()
        self.hero = cls("msg.Hero")
        self.profile = cls("msg.BtData")(mode=81, seed=1, groupID=7)
        me = self.profile.self.players.add(uid=5)
        me.heroes.add(tid=1, level=10)
        me.heroes.add(tid=2, level=20)
        me.fairies.add(tid=3, level=1)
        self.server = cls("msg.BtData")(mode=81, seed=99, groupID=512)
        me = self.server.self.players.add(uid=5)
        me.heroes.add(tid=8, level=30)
        me.heroes.add(tid=9, level=40)
        me.fairies.add(tid=4, level=6)
        self.roster = {t: self.hero(tid=t, level=lv) for t, lv in ((1, 10), (2, 20), (8, 30), (9, 40))}

    def names(self, artifact=(4, 6)):
        return raid.data_differences(self.server, raid.played_data(self.profile, self.server, [8, 9], self.roster,
                                                                   artifact))

    def test_the_rebuilds_own_changes_are_not_differences(self):
        before = self.profile.SerializeToString()
        self.assertEqual(self.names(), [])
        self.assertEqual(self.profile.SerializeToString(), before)   # the profile is not changed
        self.server.attrRuleID = 0   # the message names no rule: the rebuild's default rule is not a difference
        self.assertEqual(self.names(), [])

    def test_the_names_of_the_fields_that_differ_in_field_order(self):
        self.server.influenceID = 3
        self.assertEqual(self.names(), ["influenceID"])
        self.roster[9] = self.hero(tid=9, level=41)   # the login's hero is not the server's
        self.assertEqual(self.names(), ["self", "influenceID"])
        self.server.realUID = 8
        self.assertEqual(self.names(), ["self", "influenceID", "realUID"])

    def test_without_a_recorded_artifact_the_templates_stays(self):
        self.assertEqual(self.names(artifact=None), ["self"])
        del self.server.self.players[0].fairies[:]
        self.server.self.players[0].fairies.add(tid=3, level=1)
        self.assertEqual(self.names(artifact=None), [])

    def test_profile_differences_reads_the_team_and_the_artifact_level_from_the_login(self):
        acc = {"user": SimpleNamespace(heroes=list(self.roster.values()),
                                       fairies=[SimpleNamespace(tid=4, level=6), SimpleNamespace(tid=3, level=1)])}
        d = self.server
        seen = []

        def profile(data0, mode, std):
            seen.append((data0, mode, std))
            return self.profile

        with mock.patch.object(raid.lineup, "battle_profile", profile), \
                mock.patch.object(modes, "recorded_team", return_value=([8, 9], {}, {}, [None, None], 4)), \
                mock.patch.object(type(d), "stdLvID", 9001, create=True):
            self.assertEqual(raid.profile_differences(acc, "template", object(), d), [])
            acc["user"].fairies[0].level = 7   # the login's artifact level is not the server's
            self.assertEqual(raid.profile_differences(acc, "template", object(), d), ["self"])
        self.assertEqual(seen[0], ("template", 81, 9001))


TWIN, TWIN_SUB = next(iter(lineup.TWIN_HEROES.items()))   # the twins hero and its unit, as tools.lineup names them
ROW = {i + 1: (i, 0) for i in range(10)}                  # a made-up board: ten squares in one row
BOARD = {1: (0, 0), 2: (1, 0), 3: (2, 0), 4: (0, -1), 5: (1, -1)}   # another: three squares in front, two behind


def sub_unit(tid):
    return {"slotID": 0, "unitKey": {"subordinate": {"tid": tid}}}


class EffectUnits(unittest.TestCase):
    def test_a_high_hero_with_a_subordinate_gives_both_of_the_two_values(self):
        units = raid.effect_units([(2, 900, 14), (1, 800, 17)], lambda t: (5,) if t == 2 else ())
        self.assertEqual(units, [(900, 14), (900, 14), (800, 17)])
        self.assertEqual(sorted((e for e, _ in units), reverse=True)[:2], [900, 900])
        self.assertEqual(sorted((q for _, q in units), reverse=True)[:2], [17, 14])   # sorted separately
        self.assertEqual(raid.level_cut(1200, *zip(*units)), raid.level_cut(1200, [900, 900], [17, 14]))
        self.assertNotEqual(raid.level_cut(1200, *zip(*units)), raid.level_cut(1200, [900, 800], [14, 17]))

    def test_a_hero_with_two_subordinates_counts_three_times(self):
        self.assertEqual(raid.effect_units([(3, 700, 15), (4, 600, 13)], lambda t: (8, 9) if t == 3 else ()),
                         [(700, 15)] * 3 + [(600, 13)])

    def test_without_subordinates_the_list_is_the_heroes(self):
        heroes = [(1, 700, 17), (2, 650, 17), (3, 640, 14)]
        self.assertEqual(raid.effect_units(heroes, lambda t: ()), [(e, q) for _, e, q in heroes])
        self.assertEqual(raid.effect_units([], lambda t: (1,)), [])


class ShowUnits(unittest.TestCase):
    def lines(self, heroes, subs):
        return Show.run_show(self, [], acc=account(heroes), subs=subs)[1]

    def test_a_roster_without_subordinates_prints_what_it_printed(self):
        # the lines of Show.test_the_default_is_the_last_day_of_the_open_phase, with and without the count given
        heroes = ((1000, 17), (990, 15), (10, 13))
        lines = self.lines(heroes, {})
        self.assertIn("  roster: 3 heroes; after the clamp the highest season levels are 960, 960 and the highest "
                      "qualities 17, 15", lines)
        self.assertIn("  floor 1 (enemy level 1240): damage x0.260 (cut 0.80, quality bonus 0.30)", lines)
        pick = raid.pick_day(make_cfg(), {703: (OPEN, CLOSE)}, None, OPEN + 16 * modes.DAY)
        self.assertEqual(raid.show_lines(make_cfg(), pick, list(heroes)),
                         raid.show_lines(make_cfg(), pick, list(heroes), 3))
        self.assertEqual(lines[1:], raid.show_lines(make_cfg(), pick, list(heroes)))

    def test_subordinates_are_counted_and_the_floor_lines_say_what_the_numbers_are(self):
        # one hero above the cap and two far below: alone it leaves the mean at 885, with its unit at 960
        heroes = ((1000, 17), (10, 13), (5, 13))
        self.assertIn("  floor 1 (enemy level 1240): the level cut is total", self.lines(heroes, {}))
        lines = self.lines(heroes, {1: (900,)})
        self.assertEqual(lines[3], "  roster: 3 heroes, 4 units with their subordinates; after the clamp the highest "
                                   "season levels are 960, 960 and the highest qualities 17, 17")
        self.assertEqual(lines[4], "  floor 1 (enemy level 1240): damage at most x0.280 (the least cut 0.80 and the "
                                   "highest quality bonus 0.40 any team can have)")
        self.assertEqual(lines[5], "  floor 2 (enemy level 1250): the level cut is total")
        self.assertIn("floors that can be damaged: 1 (1 of 2)", lines[6])


class Spread(unittest.TestCase):
    def test_twelve_of_720_are_distinct_and_the_same_twice(self):
        got = raid.spread(720, 12)
        self.assertEqual(len(set(got)), 12)
        self.assertTrue(all(0 <= i < 720 for i in got))
        self.assertEqual(got, raid.spread(720, 12))
        self.assertEqual(got, [0, 449, 178, 627, 356, 85, 534, 263, 712, 441, 170, 619])
        self.assertEqual(raid.stride(720), 449)   # the step: the first number at or above 720 x 0.618.. coprime to 720
        self.assertEqual(raid.spread(720, 48)[:12], got)   # a longer sample starts with the shorter one

    def test_more_than_there_are_is_all_of_them_in_order(self):
        self.assertEqual(raid.spread(5, 9), [0, 1, 2, 3, 4])
        self.assertEqual(raid.spread(5, 5), [0, 1, 2, 3, 4])
        self.assertEqual(raid.spread(0, 3), [])

    def test_every_count_gives_distinct_indices(self):
        for n in range(2, 60):
            got = raid.spread(n, n - 1)
            self.assertEqual(len(set(got)), n - 1, n)
            self.assertTrue(all(0 <= i < n for i in got), n)


class Placements(unittest.TestCase):
    FREE = list(range(1, 11))

    def test_ten_squares_and_three_units(self):
        got = raid.placements(self.FREE, 3, 1000)
        self.assertEqual(len(got), 720)
        self.assertEqual(got, list(itertools.permutations(self.FREE, 3)))

    def test_a_limit_gives_the_sample_and_then_the_extras_not_in_it(self):
        every = list(itertools.permutations(self.FREE, 3))
        sample = raid.placements(self.FREE, 3, 100)
        self.assertEqual(sample, [every[i] for i in raid.spread(720, 100)])
        self.assertEqual(len(set(sample)), 100)
        outside = next(p for p in every if p not in sample)
        got = raid.placements(self.FREE, 3, 100, [sample[5], outside, list(outside), sample[0]])
        self.assertEqual(got, sample + [outside])   # no duplicate, the extras last
        self.assertEqual(raid.placements(self.FREE, 3, 1000, [outside]), every)

    def test_the_position_of_a_permutation_without_listing_them(self):
        every = list(itertools.permutations("abcde", 3))
        self.assertEqual([raid.perm_at("abcde", 3, i) for i in range(len(every))], every)

    def test_more_units_than_squares_raises(self):
        with self.assertRaises(ValueError):
            raid.placements([1, 2, 3], 4, 10)
        self.assertEqual(len(raid.placements([1, 2, 3], 3, 10)), 6)


class Score(unittest.TestCase):
    def test_the_key(self):
        self.assertEqual(raid.score([(1, 500, 40000), (2, 70, 90000), (1, 30, 50000)]), (2, -90000, 600))
        # a win in 40 s beats a win in 50 s with more damage
        self.assertGreater(raid.score([(1, 100, 40000)]), raid.score([(1, 900, 50000)]))
        # 2 wins beat 1 faster win
        self.assertGreater(raid.score([(1, 1, 50000), (1, 1, 50000)]), raid.score([(1, 999, 1000), (2, 999, 90000)]))
        # with 0 wins more damage first, whatever the time
        self.assertGreater(raid.score([(2, 50, 90000)]), raid.score([(2, 40, 10000)]))

    def test_a_host_failure_is_a_loss_with_no_damage_and_no_time(self):
        self.assertEqual(raid.score([(None, 0, 0)]), (0, 0, 0))
        self.assertEqual(raid.score([(None, 77, 5), (1, 10, 30)]), (1, -30, 10))
        self.assertEqual(raid.score([]), (0, 0, 0))


LOSS = (2, 0, 90000)


def player(table, log=None):
    """A `play` over a made-up table {(team, placement) or (team, placement, seed): entry}; anything else is LOSS."""
    def play(tasks):
        if log is not None:
            log.extend(tasks)
        return [table.get(t[:3], table.get(t[:2], LOSS)) for t in tasks]
    return play


class Funnel(unittest.TestCase):
    FREE = list(range(1, 11))
    TEAMS = ["one", "two", "three"]

    def run_funnel(self, table, top, final=4, seeds=(11,), screen=6, log=None, teams=None):
        return raid.funnel(teams or self.TEAMS, lambda t: raid.placements(self.FREE, 3, screen),
                           lambda t: raid.placements(self.FREE, 3, 1000), player(table, log), list(seeds), top, final)

    def outside(self):
        """A placement the screen of 6 does not hold."""
        sample = raid.placements(self.FREE, 3, 6)
        return sample, next(p for p in itertools.permutations(self.FREE, 3) if p not in sample)

    def test_a_best_placement_outside_the_screen_is_found_when_the_team_is_placed(self):
        sample, best = self.outside()
        table = {("two", best): (1, 500, 30000)}
        table.update({("two", p): (2, 50, 90000) for p in sample})    # in the screen "two" only deals the most
        table.update({(t, p): (2, 10, 90000) for t in ("one", "three") for p in sample})
        log = []
        ranked, screen, counts = self.run_funnel(table, top=1, log=log)
        self.assertEqual(ranked[0][:3], ("two", best, (1, -30000, 500)))
        self.assertEqual(screen, {"one": (0, 0, 10), "two": (0, 0, 50), "three": (0, 0, 10)})
        self.assertEqual(counts, {"screen": 18, "place": 714, "confirm": 0, "host_failures": 0})
        self.assertEqual(len(log), len(set(log)))   # a (team, placement, seed) is played once
        self.assertEqual(len(log), 18 + 714)

    def test_a_best_team_whose_screen_is_all_losses_is_missed(self):
        # the documented limit: "three" wins on one placement, but its six screened placements deal nothing
        sample, best = self.outside()
        table = {("three", best): (1, 500, 30000)}
        table.update({(t, p): (2, 10, 90000) for t in ("one", "two") for p in sample})
        ranked, screen, _ = self.run_funnel(table, top=2)
        self.assertEqual(screen["three"], (0, 0, 0))
        self.assertNotIn("three", [e[0] for e in ranked])
        self.assertEqual(ranked[0][2][0], 0)                       # the funnel finds no win
        found = self.run_funnel(table, top=3)[0]                   # placed, it would have been found
        self.assertEqual(found[0][:2], ("three", best))

    def test_equal_scores_keep_team_order_then_placement_order(self):
        every = list(itertools.permutations(self.FREE, 3))
        ranked, screen, counts = self.run_funnel({}, top=2, final=3)
        self.assertEqual([e[:2] for e in ranked], [("one", every[0]), ("one", every[1]), ("two", every[0])])
        self.assertEqual(counts["place"], 2 * 714)
        # a later team that is better comes first; among the equal ones the order stays
        table = {("three", p): (2, 5, 90000) for p in every}
        ranked, _, _ = self.run_funnel(table, top=2, final=3)
        self.assertEqual([e[:2] for e in ranked], [("three", every[0]), ("three", every[1]), ("one", every[0])])

    def test_the_final_ranking_follows_the_key_over_every_seed(self):
        every = list(itertools.permutations(self.FREE, 3))
        a, b, c, d = every[:4]
        table = {("one", a): (1, 900, 50000),                       # slower, more damage
                 ("one", b): (1, 100, 40000),                       # faster
                 ("two", c): (1, 100, 10000),                       # the fastest on the first seed ...
                 ("two", c, 22): (2, 999, 90000),                   # ... but it loses the second
                 ("three", d): (2, 70, 90000)}
        ranked, _, counts = self.run_funnel(table, top=3, final=5, seeds=(11, 22))
        self.assertEqual([e[:3] for e in ranked[:4]], [("one", b, (2, -80000, 200)), ("one", a, (2, -100000, 1800)),
                                                       ("two", c, (1, -10000, 1099)), ("three", d, (0, 0, 140))])
        self.assertEqual(ranked[2][3], [(1, 100, 10000), (2, 999, 90000)])
        self.assertEqual(counts["confirm"], 5)   # five entries, one more seed each

    def test_a_host_failure_counts_as_a_loss_and_in_host_failures(self):
        every = list(itertools.permutations(self.FREE, 3))
        table = {("one", every[0], 11): (None, 0, 0), ("two", every[0]): (2, 1, 90000),
                 ("two", every[0], 22): (None, 0, 0)}
        ranked, screen, counts = self.run_funnel(table, top=3, final=2, seeds=(11, 22))
        self.assertEqual(counts["host_failures"], 2)
        self.assertEqual(ranked[0][:3], ("two", every[0], (0, 0, 1)))
        self.assertEqual(ranked[0][3], [(2, 1, 90000), (None, 0, 0)])

    def test_at_most_two_entries_of_a_team_among_the_finalists(self):
        every = list(itertools.permutations(self.FREE, 3))
        table = {("one", p): (1, 100 - i, 30000) for i, p in enumerate(every[:5])}   # five winning placements
        table[("two", every[9])] = (2, 80, 90000)
        ranked, _, _ = self.run_funnel(table, top=3, final=4)
        self.assertEqual([e[:2] for e in ranked], [("one", every[0]), ("one", every[1]), ("two", every[9]),
                                                   ("two", every[0])])
        self.assertEqual(Counter(e[0] for e in self.run_funnel(table, top=3, final=6)[0]),
                         {"one": 2, "two": 2, "three": 2})

    def test_a_wrong_number_of_entries_raises(self):
        with self.assertRaises(ValueError):
            raid.funnel(["one"], lambda t: [(1, 2, 3)], lambda t: [(1, 2, 3)], lambda tasks: [], [11], 1, 1)


class FirstSeed(unittest.TestCase):
    TEAMS = [(1, 2, 3), (1, 2, 4), (1, 3, 4)]
    FREE = list(range(1, 6))

    def test_first_holds_the_screen_and_the_place_stage_in_the_order_played(self):
        table = {((1, 2, 4), (3, 1, 2)): (1, 7, 30000), ((1, 3, 4), (1, 2, 3)): (None, 0, 0)}

        def run(**kw):
            log = []
            got = raid.funnel(self.TEAMS, lambda t: raid.placements(self.FREE, 3, 4),
                              lambda t: raid.placements(self.FREE, 3, 100), player(table, log), [11, 22, 33], 2,
                              3, **kw)
            return got, log
        first = {}
        got, log = run(first=first)
        self.assertEqual((got, log), run())   # nothing else changes
        counts = got[2]
        self.assertEqual(len(first), counts["screen"] + counts["place"])
        self.assertGreater(counts["confirm"], 0)
        self.assertEqual(list(first), [t[:2] for t in log[:len(first)]])
        self.assertEqual({t[2] for t in log[:len(first)]}, {11})
        self.assertEqual({k: e for k, e in first.items() if e != LOSS}, {k: table[k] for k in table if k in first})
        self.assertEqual(first[(1, 3, 4), (1, 2, 3)], (None, 0, 0))

    def test_first_keeps_the_first_seeds_entries_when_the_seeds_differ(self):
        first = {}
        _, _, counts = raid.funnel(self.TEAMS, lambda t: raid.placements(self.FREE, 3, 4),
                                   lambda t: raid.placements(self.FREE, 3, 100),
                                   lambda tasks: [(2, seed, 90000) for _, _, seed in tasks], [11, 22, 33], 2, 3, first)
        self.assertGreater(counts["confirm"], 0)
        self.assertEqual({e[1] for e in first.values()}, {11})

    def test_search_floor_passes_it_on_without_the_artifact_battles(self):
        first = {}
        res = raid.search_floor(self.TEAMS, lambda t: raid.placements(self.FREE, 3, 4),
                                lambda t: raid.placements(self.FREE, 3, 100), player({}), [11, 22], 1, 2,
                                (7, 3), [(8, 2)], first)
        self.assertEqual(len(first), res["counts"]["screen"] + res["counts"]["place"])
        self.assertEqual(res["counts"]["artifact"], 2)


class TwinCases(unittest.TestCase):
    TPL = {"subs": {TWIN: [sub_unit(TWIN_SUB)]}}
    TWINS, PLAIN = (1, TWIN, 2), (1, 2, 4)

    def cases(self, cells, best=(), twins=True):
        """`twin_cases` of the place lists of both teams on a board; `best` {(team, placement): entry}, else LOSS."""
        teams = [self.PLAIN] + [self.TWINS] * twins
        lists = {t: raid.team_lists(self.TPL, cells, sorted(cells), t, 6, 10 ** 6, 1) for t in teams}
        first = {(t, p): dict(best).get((t, p), LOSS) for t in teams for p in lists[t][1]}
        got = raid.twin_cases(first, lambda t: lists[t][2], teams[1:], lambda t: lineup.team_units(self.TPL, t))
        return got, lists

    def test_the_pairs_of_a_board(self):
        self.assertEqual(raid.between_pairs(ROW, sorted(ROW)), {"1": 16, "2": 14, "3": 12, "more": 30})
        self.assertEqual(raid.between_pairs(BOARD, sorted(BOARD)), {"1": 2, "2": 0, "3": 0, "more": 0})

    def test_a_best_placement_with_the_second_other_unit_between_is_the_best_of_one(self):
        lists = self.cases(ROW)[1]
        classes = dict(lists[self.TWINS][2])
        slots = classes["link", 1, (2,)][5][3]
        got, _ = self.cases(ROW, {(self.TWINS, slots): (1, 9, 41000)})
        self.assertEqual(got["cases"][1]["best"], {"team": list(self.TWINS), "slots": list(slots), "between": [2],
                                                   "result": 1, "damage": 9, "ms": 41000})
        # the row board has pairs with two between, and a team of three has two others
        self.assertEqual([(r["between"], r["exist"]) for r in got["cases"]],
                         [(0, True), (1, True), (2, True), (3, False)])
        one = sum(len(flat(classes["link", 1, (i,)])) for i in (0, 2))
        two = len(flat(classes["link", 1, (0, 2)]))
        self.assertEqual([r["battles"] for r in got["cases"]], [5040 - one - two, one, two, 0])
        self.assertGreater(two, 0)
        self.assertEqual(got["cases"][3], {"between": 3, "exist": False, "battles": 0, "best": None})
        self.assertEqual({k: got["without"][k] for k in ("between", "exist", "battles")},
                         {"between": None, "exist": True, "battles": 720})
        self.assertIsNone(got["without"]["best"]["between"])
        self.assertEqual(got["cases"][0]["best"]["between"], [])

    def test_a_board_without_a_pair_with_two_between_has_no_case_two(self):
        got, _ = self.cases(BOARD)
        self.assertEqual(got["cases"][2], {"between": 2, "exist": False, "battles": 0, "best": None})
        self.assertEqual([r["battles"] for r in got["cases"]], [112, 8, 0, 0])

    def test_a_case_exists_by_the_board_even_when_no_battle_of_it_was_played(self):
        classes = raid.team_lists(self.TPL, ROW, sorted(ROW), self.TWINS, 6, 50, 1)[2]
        alone = next(p for p in itertools.permutations(sorted(ROW), 4) if p not in raid.linked_by(classes))
        got = raid.twin_cases({(self.TWINS, alone): LOSS}, lambda t: classes, [self.TWINS],
                              lambda t: lineup.team_units(self.TPL, t))
        self.assertEqual([(r["exist"], r["battles"]) for r in got["cases"]],
                         [(True, 1), (True, 0), (True, 0), (False, 0)])
        self.assertIsNone(got["cases"][1]["best"])

    def test_a_tie_keeps_the_first_played_and_a_failure_is_best_only_alone(self):
        got, lists = self.cases(BOARD)
        self.assertEqual(got["without"]["best"]["slots"], list(lists[self.PLAIN][1][0]))
        every = lists[self.PLAIN][1]
        failed = (None, 0, 0)
        got, _ = self.cases(BOARD, {(self.PLAIN, every[0]): failed})
        self.assertEqual((got["without"]["battles"], got["without"]["best"]["slots"], got["without"]["best"]["result"]),
                         (60, list(every[1]), 2))
        got, _ = self.cases(BOARD, {(self.PLAIN, p): failed for p in every})
        self.assertEqual((got["without"]["battles"], got["without"]["best"]["result"]), (60, None))

    def test_the_best_team_that_was_not_placed(self):
        teams = [(1, 2, 3), (1, 2, 4), (1, 3, 4)]
        first = {(teams[0], (1, 2, 3)): (2, 50, 9000), (teams[1], (1, 2, 3)): (2, 10, 9000),
                 (teams[1], (1, 3, 2)): (2, 30, 8000), (teams[2], (1, 2, 3)): (2, 20, 9000)}
        screen = {teams[0]: (0, 0, 50), teams[1]: (0, 0, 30), teams[2]: (0, 0, 20)}
        self.assertEqual(raid.left_out(teams, screen, 1, first),
                         {"teams": 2, "best": {"team": [1, 2, 4], "result": 2, "damage": 30, "ms": 8000}})
        self.assertEqual(raid.left_out(teams, screen, 3, first), {"teams": 0, "best": None})

    def test_a_finalist_of_three_units_has_all_its_placements_covered(self):
        screen, place, classes = raid.team_lists(self.TPL, ROW, list(ROW), self.PLAIN, 12, 1000, 1)
        self.assertEqual(raid.coverage(classes, screen, place, 720),
                         {"placements": 720, "screen": 12, "place": 720, "classes": []})


class FirstFailure(unittest.TestCase):
    def test_the_first_of_many_failures_is_kept_within_a_call_and_over_calls(self):
        first = {}
        play = raid.first_failure(lambda tasks: [(None, 0, 0, ("Error", f"seed {t[2]}")) if t[2] > 1 else LOSS
                                                 for t in tasks], first)
        tasks = [((1, 2, 3), (1, 2, 3), seed) for seed in (1, 2, 3, 4)]
        self.assertEqual(play(tasks), [LOSS] + [(None, 0, 0)] * 3)
        want = {"team": [1, 2, 3], "slots": [1, 2, 3], "seed": 2, "type": "Error", "message": "seed 2"}
        self.assertEqual(first, want)
        play(tasks[2:])
        self.assertEqual(first, want)


class Artifacts(unittest.TestCase):
    def test_another_artifact_leads_only_when_strictly_better(self):
        base = (2, -80000, 500)
        got = raid.artifact_ranking((7, 3), base, [((9, 1), base), ((8, 2), base)])
        self.assertEqual(got, [((7, 3), base), ((8, 2), base), ((9, 1), base)])   # ties: the template's, then the id
        better = (2, -80000, 501)
        got = raid.artifact_ranking((7, 3), base, [((9, 1), better), ((8, 2), better), ((6, 1), (1, -1, 9999))])
        self.assertEqual([a for a, _ in got], [(8, 2), (9, 1), (7, 3), (6, 1)])

    def floor(self, bonus, arts=((8, 2), (9, 1))):
        def play(tasks):
            return [(1, 100 + (bonus.get(t[3][0], 0) if len(t) > 3 else 0), 40000) for t in tasks]
        return raid.search_floor(["one", "two"], lambda t: [(1, 2, 3)], lambda t: [(1, 2, 3), (2, 1, 3)], play,
                                 [11, 22], 2, 2, (7, 3), list(arts))

    def test_the_best_entry_keeps_the_templates_artifact_on_a_tie(self):
        res = self.floor({})
        self.assertEqual(res["best"], ("one", (1, 2, 3), None, (2, -80000, 200)))
        self.assertEqual(res["counts"], {"screen": 2, "place": 2, "confirm": 2, "host_failures": 0, "artifact": 4,
                                         "total": 10})
        self.assertEqual([a for a, _ in res["artifacts"]], [(7, 3), (8, 2), (9, 1)])

    def test_the_best_entry_takes_a_strictly_better_artifact(self):
        res = self.floor({9: 5})
        self.assertEqual(res["best"], ("one", (1, 2, 3), (9, 1), (2, -80000, 210)))
        self.assertEqual(self.floor({9: -5})["best"][2], None)   # a worse one never replaces it
        self.assertEqual(self.floor({}, arts=())["counts"]["artifact"], 0)


def flat(strata):
    return [p for s in strata for p in s]


class LinkClasses(unittest.TestCase):
    TPL = {"subs": {TWIN: [sub_unit(TWIN_SUB)]}}
    TEAM = (TWIN, 1, 2)   # the twins are units 0 and 3, the others 1 and 2
    SEVEN = list(ROW)[:7]

    def test_the_classes_are_the_placements_the_client_links_by_the_units_it_links(self):
        units = lineup.team_units(self.TPL, self.TEAM)
        self.assertEqual([x[1:] for x in lineup.twin_heroes(self.TPL, self.TEAM)], [(0, 3)])
        classes = raid.link_classes(ROW, self.SEVEN, 4, ((0, 3),))
        # in order of first appearance: both others, the first alone, the second alone
        self.assertEqual([key for key, _ in classes], [("link", 0, (1, 2)), ("link", 0, (1,)), ("link", 0, (2,))])
        of = {}
        for key, strata in classes:
            for p in flat(strata):
                self.assertNotIn(p, of)   # disjoint
                of[p] = key
        every = list(itertools.permutations(self.SEVEN, 4))
        self.assertEqual(len(every), 840)
        self.assertEqual(set(of), {p for p in every if lineup.twin_link(ROW, p, units, 0, 3)[2]})
        for p in every:
            linked = lineup.twin_link(ROW, p, units, 0, 3)[2]
            self.assertEqual(sorted(linked), [units[i] for i in of[p][2]] if p in of else [], p)

    def test_strata_are_the_ordered_pairs_and_keep_the_permutations_order(self):
        every = list(itertools.permutations(self.SEVEN, 4))
        for _, strata in raid.link_classes(ROW, self.SEVEN, 4, ((0, 3),)):
            self.assertEqual(len({(s[0][0], s[0][3]) for s in strata}), len(strata))
            for s in strata:
                self.assertEqual(len({(p[0], p[3]) for p in s}), 1)
                self.assertEqual(s, sorted(s, key=every.index))
            self.assertEqual([s[0] for s in strata], sorted((s[0] for s in strata), key=every.index))

    def test_a_longer_line_with_one_square_filled_is_in_the_one_unit_class(self):
        classes = dict(raid.link_classes(ROW, self.SEVEN, 4, ((0, 3),)))
        self.assertIn((1, 2, 7, 4), flat(classes["link", 0, (1,)]))   # squares 2 and 3 between, 3 empty
        self.assertIn((1, 7, 3, 4), flat(classes["link", 0, (2,)]))
        self.assertIn((1, 3, 2, 4), flat(classes["link", 0, (1, 2)]))

    def test_a_unit_beyond_a_gap_in_the_line_is_linked(self):
        gap = {1: (0, 0), 2: (1, 0), 3: (3, 0), 4: (4, 0), 5: (0, 5)}   # no square at (2, 0)
        classes = dict(raid.link_classes(gap, list(gap), 4, ((0, 3),)))
        self.assertIn((1, 3, 5, 4), flat(classes["link", 0, (1,)]))

    def test_the_twins_the_other_way_round_are_another_stratum(self):
        strata = dict(raid.link_classes(ROW, self.SEVEN, 4, ((0, 3),)))["link", 0, (1,)]
        one, = [i for i, s in enumerate(strata) if (1, 2, 5, 3) in s]
        two, = [i for i, s in enumerate(strata) if (3, 2, 5, 1) in s]
        self.assertNotEqual(one, two)

    def test_no_twins_or_a_twins_hero_without_its_unit_has_no_class(self):
        self.assertEqual(raid.link_classes(ROW, self.SEVEN, 3, ()), [])
        for tpl, team in ((self.TPL, (1, 2, 4)), ({"subs": {}}, self.TEAM)):
            got = raid.team_lists(tpl, ROW, self.SEVEN, team, 6, 50, 1)
            self.assertEqual(got, (raid.placements(self.SEVEN, 3, 6), raid.placements(self.SEVEN, 3, 50), []))


class Cover(unittest.TestCase):
    STRATA = [["a"], ["b", "c"], ["d", "e", "f", "g", "h", "i", "j"]]

    def test_one_round_takes_one_of_every_stratum(self):
        got = raid.cover(self.STRATA, 1)
        self.assertEqual([sum(p in s for p in got) for s in self.STRATA], [1, 1, 1])
        self.assertEqual(len(got), 3)
        self.assertEqual(raid.cover(self.STRATA, 1), got)
        # the position moves from stratum to stratum
        same = [list(range(7))] * 7
        self.assertEqual(sorted(raid.cover(same, 1)), list(range(7)))

    def test_more_rounds_take_more_and_none_twice(self):
        got = raid.cover(self.STRATA, 3)
        self.assertEqual([sum(p in s for p in got) for s in self.STRATA], [1, 2, 3])
        self.assertEqual(len(set(got)), 6)
        self.assertEqual(got[:3], raid.cover(self.STRATA, 1))
        self.assertEqual(raid.cover(self.STRATA, 3), got)
        self.assertEqual(raid.cover(self.STRATA, 0), [])
        every = raid.cover(self.STRATA, 10 ** 6)
        self.assertEqual((len(every), sorted(every)), (10, list("abcdefghij")))
        self.assertEqual(raid.cover([], 3), [])


class TeamLists(unittest.TestCase):
    TPL = {"subs": {TWIN: [sub_unit(TWIN_SUB)], 3: [sub_unit(900), sub_unit(901)]}}
    FREE = list(ROW)
    TEAM = (1, TWIN, 2)   # the twins are units 1 and 3, the others 0 and 2

    def lists(self, team=TEAM, screen=6, place_max=1000, link_screen=1, cache=None):
        return raid.team_lists(self.TPL, ROW, self.FREE, team, screen, place_max, link_screen, cache)

    def test_a_twins_teams_lists_are_the_sample_and_then_its_classes(self):
        self.assertEqual(lineup.team_units(self.TPL, self.TEAM), [1, TWIN, 2, TWIN])
        screen, place, classes = self.lists()
        self.assertEqual(classes, raid.link_classes(ROW, self.FREE, 4, ((1, 3),)))
        self.assertEqual({key for key, _ in classes}, {("link", 1, (0,)), ("link", 1, (2,)), ("link", 1, (0, 2))})
        spread = raid.placements(self.FREE, 4, 6)
        covers = [p for _, strata in classes for p in raid.cover(strata, 1)]
        self.assertEqual(screen, spread + [p for p in covers if p not in spread])
        second = flat(dict(classes)["link", 1, (2,)])
        self.assertGreaterEqual(len(set(screen) & set(second)), 1)   # 0 before the classes
        sample = raid.placements(self.FREE, 4, 1000)
        linked = {p for _, strata in classes for p in flat(strata)}
        self.assertEqual(place[:1000], sample)
        self.assertEqual(set(place), set(sample) | linked)
        self.assertEqual(len(place), len(set(place)))

    def test_a_limit_at_the_count_gives_every_placement_once(self):
        every = list(itertools.permutations(self.FREE, 4))
        for limit in (5040, 6000):
            self.assertEqual(self.lists(place_max=limit)[1], every)

    def test_a_larger_link_screen_holds_the_smaller_ones_list(self):
        one, two = self.lists()[0], self.lists(link_screen=2)[0]
        self.assertLess(set(one), set(two))

    def test_a_team_of_three_units_has_no_class_and_all_its_placements_placed(self):
        screen, place, classes = self.lists(team=(1, 2, 4), screen=12)
        self.assertEqual((len(screen), classes), (12, []))
        self.assertEqual(place, list(itertools.permutations(self.FREE, 3)))
        self.assertEqual(len(place), 720)
        self.assertEqual(len(self.lists(team=(1, 2, 3))[0][0]), 5)   # two subordinates

    def test_teams_of_one_shape_share_the_cached_lists(self):
        cache = {}
        a = self.lists(team=(1, 2, 4), cache=cache)
        for x, y in zip(a, self.lists(team=(2, 4, 5), cache=cache)):
            self.assertIs(x, y)
        for other in (dict(screen=7), dict(place_max=999), dict(link_screen=2), dict(team=(1, 2, TWIN))):
            self.assertIsNot(self.lists(**{"team": (1, 2, 4), "cache": cache, **other}), a)


    def test_twins_at_another_place_in_the_team_have_lists_of_their_own(self):
        cache = {}
        for team, twins in (((1, TWIN, 2), (1, 3)), ((TWIN, 1, 2), (0, 3)), ((1, 2, TWIN), (2, 3))):
            got = self.lists(team=team, cache=cache)
            self.assertEqual(got[2], raid.link_classes(ROW, self.FREE, 4, (twins,)))
            self.assertEqual(got, self.lists(team=team))


class Coverage(unittest.TestCase):
    def setUp(self):
        tpl = {"subs": {TWIN: [sub_unit(TWIN_SUB)]}}
        self.screen, self.place, self.classes = raid.team_lists(tpl, ROW, list(ROW), (1, TWIN, 2), 6, 1000, 1)

    def test_full_lists_have_no_problem(self):
        cov = raid.coverage(self.classes, self.screen, self.place, 5040)
        self.assertIsNone(raid.coverage_problem(cov))
        self.assertEqual((cov["placements"], cov["screen"], cov["place"]),
                         (5040, len(self.screen), len(set(self.screen) | set(self.place))))
        self.assertEqual([c["key"] for c in cov["classes"]], [key for key, _ in self.classes])
        for c, (_, strata) in zip(cov["classes"], self.classes):
            self.assertEqual((c["exist"], c["place"]), (len(flat(strata)), len(flat(strata))))
            self.assertEqual(c["screen"], len(set(self.screen) & set(flat(strata))))
        self.assertIsNone(raid.coverage_problem(raid.coverage([], [(1, 2, 3)], [(1, 2, 3)], 720)))

    def test_a_class_cut_from_the_screen_or_a_placement_cut_from_the_place_list_is_named(self):
        every = flat(dict(self.classes)["link", 1, (2,)])
        cut = [p for p in self.screen if p not in every]
        text = raid.coverage_problem(raid.coverage(self.classes, cut, self.place, 5040))
        self.assertIn(f"units [2] (0 of its {len(every)} placements in the screen, {len(every)} in the place", text)
        short = [p for p in self.place if p != every[-1]]
        text = raid.coverage_problem(raid.coverage(self.classes, self.screen, short, 5040))
        self.assertIn("units [2] (", text)
        self.assertIn(f"{len(every) - 1} in the place stage", text)


class FunnelVersion(unittest.TestCase):
    # sha256 of the lists the funnel plays on the two made-up boards, by version
    DIGEST = {2: "2264169895d7281cc5d63ed11eb7fdedbd5e2548fc6ea2d163c57bae00a6a9fa"}

    def test_the_planned_lists_are_those_of_the_version(self):
        tpl = {"subs": {TWIN: [sub_unit(TWIN_SUB)]}}
        lists = [raid.team_lists(tpl, cells, sorted(cells), team, 6, 50, 1)[:2]
                 for cells in (ROW, BOARD) for team in ((1, 2, 4), (1, TWIN, 2))]
        got = hashlib.sha256(json.dumps(lists).encode("utf-8")).hexdigest()
        self.assertEqual(got, self.DIGEST.get(raid.FUNNEL), "the funnel plays other placements than version "
                         f"{raid.FUNNEL}'s: raise raid.FUNNEL and record the new digest under it")


class PoolAndFloors(unittest.TestCase):
    HEROES = [(1, 14, 500), (2, 17, 300), (3, 17, 900), (4, 16, 100), (5, 16, 100), (6, 13, 9999)]

    def test_the_pool_is_ordered_by_quality_then_gs_then_id(self):
        self.assertEqual(raid.pick_pool(self.HEROES, set(), size=5), [3, 2, 4, 5, 1])
        self.assertEqual(raid.pick_pool(self.HEROES, set(), size=30), [3, 2, 4, 5, 1, 6])

    def test_the_with_heroes_lead_and_count_in_the_size(self):
        self.assertEqual(raid.pick_pool(self.HEROES, set(), with_=[6, 1], size=4), [6, 1, 3, 2])
        self.assertEqual(raid.pick_pool(self.HEROES, set(), with_=[], size=3), [3, 2, 4])
        # the default: the twins when the account owns them
        self.assertEqual(raid.pick_pool(self.HEROES + [(TWIN, 13, 1)], set(), size=3), [TWIN, 3, 2])
        self.assertEqual(raid.pick_pool(self.HEROES, set(), size=3), [3, 2, 4])

    def test_a_given_pool_is_taken_as_it_is(self):
        self.assertEqual(raid.pick_pool(self.HEROES, set(), pool=[6, 1, 4]), [6, 1, 4])

    def test_what_is_refused(self):
        cases = ((dict(pool=[1, 2, 77]), "--pool hero 77 is not on the account's roster"),
                 (dict(pool=[1, 2, 88]), "--pool hero 88 is a hired hero whose hire has expired"),
                 (dict(with_=[77]), "--with hero 77 is not on the account's roster"),
                 (dict(with_=[88]), "--with hero 88 is a hired hero whose hire has expired"),
                 (dict(with_=[1, 2, 3], size=2), "more than --pool-size 2"),
                 (dict(size=2), "fewer than a team of 3"))
        for kw, text in cases:
            with self.assertRaises(ValueError) as e:
                raid.pick_pool(self.HEROES, {88}, **kw)
            self.assertIn(text, str(e.exception))
        with self.assertRaises(ValueError):
            raid.pick_pool(self.HEROES[:2], set())

    def test_floors(self):
        self.assertEqual([raid.parse_floors(t) for t in ("1", "12", "3-7", "5-5")], [(1, 1), (12, 12), (3, 7), (5, 5)])
        for text in ("0", "13", "5-3", "a-b", "", "1-", "1-13", "-2"):
            with self.assertRaises(ValueError):
                raid.parse_floors(text)
        floors = [(1, 4301, 3, 331), (2, 4302, 3, 332)]
        self.assertEqual(raid.pick_floors(floors, None), floors)
        self.assertEqual(raid.pick_floors(floors, (2, 2)), floors[1:])
        with self.assertRaises(ValueError) as e:
            raid.pick_floors(floors, (1, 3))
        self.assertIn("the open phase has floors 1-2", str(e.exception))

    def test_the_seeds_are_the_templates_then_the_checks_own(self):
        from gamelab.sim import rng
        own = rng.battle_seeds(4)
        self.assertEqual(raid.seed_list(11, 5), [11] + own)
        self.assertEqual(raid.seed_list(own[1], 4), [own[1], own[0], own[2], own[3]])   # none twice
        self.assertEqual(raid.seed_list(11, 1), [11])

    def test_the_plan_counts(self):
        sizes = [(12, 708)] * 3 + [(40, 1030)]
        self.assertEqual(raid.plan_counts(sizes, 5, 2, 8, 3),
                         {"screen": 76, "place": 1738, "confirm": 16, "artifact": 15, "total": 1845})
        self.assertEqual(raid.plan_counts(sizes, 5, 8, 8, 0)["confirm"], 32)


class Worker(unittest.TestCase):
    def test_a_battle_is_the_result_the_damage_and_the_time_of_the_taps_output(self):
        task = (3, 331, 2, (1, 2, 3), 11, None, (4, 5, 6))
        tap = SimpleNamespace(last={"rounds": [{"battleMs": 30000}, {"battleMs": 12000}, {}]})
        with mock.patch.dict(lineup._W, {"host": tap}), \
                mock.patch.object(lineup, "_play", return_value=(3, (1, 2, 3), 11, 1, 500)) as play:
            self.assertEqual(raid._battle(task), (1, 500, 42000))
            play.assert_called_once_with(task)
        tap.last = None   # after a host error the tap holds nothing
        with mock.patch.dict(lineup._W, {"host": tap}), \
                mock.patch.object(lineup, "_play", return_value=(3, (1, 2, 3), 11, None, 0)):
            self.assertEqual(raid._battle(task), (None, 0, 0, None))

    def test_a_failed_battle_brings_the_error_lineups_play_swallowed(self):
        """The real `lineup._play` on stand-in messages: both places where it catches a host error."""
        engine = mock.MagicMock()
        worker = {"host": engine, "lua": mock.MagicMock(), "data": mock.MagicMock(), "hero": mock.MagicMock(),
                  "roster": mock.MagicMock(), "team": {"pet_start": False, "self": {}, "subs": {}}}
        task = (3, 331, 2, (1, 2, 3), 11, None, (4, 5, 6))
        with mock.patch.dict(lineup._W, clear=True), \
                mock.patch.object(lineup, "_init_worker", side_effect=lambda: lineup._W.update(worker)), \
                mock.patch.object(lineup, "split_slots"), mock.patch.object(lineup, "slot_units", return_value=[]), \
                mock.patch.object(lineup, "field_npcs") as npcs:
            raid._init_search()
            npcs.side_effect = KeyError("no field")
            self.assertEqual(raid._battle(task), (None, 0, 0, ("KeyError", "'no field'")))
            npcs.side_effect, npcs.return_value = None, []
            lineup._W["lua"] = engine.new_runtime.return_value
            engine.new_runtime.return_value.eval.side_effect = RuntimeError("line one\n\tline two " + "x" * 300)
            name, text = raid._battle(task)[3]
            self.assertEqual((name, text[:20], len(text)), ("RuntimeError", "line one line two xx", 200))
            with mock.patch.object(lineup, "_play", return_value=(3, (1, 2, 3), 11, None, 0)):
                self.assertEqual(raid._battle(task), (None, 0, 0, None))   # an old error is not kept

    def test_the_initializer_is_lineups_and_then_the_tap(self):
        from tools import frontier
        with mock.patch.dict(lineup._W, {"host": "the host"}), mock.patch.object(lineup, "_init_worker") as init:
            raid._init_search("work", b"data", {"subs": {}}, {}, "auto")
            init.assert_called_once_with("work", b"data", {"subs": {}}, {}, "auto")
            self.assertIsInstance(lineup._W["host"], frontier._Tap)
            self.assertEqual(lineup._W["host"]._host, "the host")

    def test_the_runner_sends_lineup_tasks_in_order(self):
        made = []

        class Pool:
            def __init__(self, workers, initializer=None, initargs=()):
                made.append((workers, initializer, initargs))

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                made.append("closed")

            def map(self, fn, jobs, chunksize=1):
                return [(fn.__name__, job) for job in jobs]

        with mock.patch.object(raid, "ProcessPoolExecutor", Pool):
            with raid._runner(("init", "args"), 3) as play:
                got = play(4, 331, 2, [((1, 2, 3), (7, 8, 9), 11), ((1, 2, 4), (7, 8, 9), 22, (5, 6))])
        self.assertEqual(made, [(3, raid._init_search, ("init", "args")), "closed"])
        self.assertEqual(got, [("_battle", (4, 331, 2, (1, 2, 3), 11, None, (7, 8, 9))),
                               ("_battle", (4, 331, 2, (1, 2, 4), 22, (5, 6), (7, 8, 9)))])

    def test_the_engine_inputs(self):
        from gamelab.sim import host
        fairy = SimpleNamespace(tid=7, level=3)
        data = SimpleNamespace(seed=11, self=SimpleNamespace(players=[SimpleNamespace(fairies=[fairy])]))
        hero = SimpleNamespace(tid=1, SerializeToString=lambda: b"hero-1")
        acc = {"data": data, "note": "account test", "up": SimpleNamespace(fields=[SimpleNamespace(self="tpl")]),
               "user": SimpleNamespace(heroes=[hero], fairies=[fairy, SimpleNamespace(tid=8, level=2)])}
        team = {"subs": {}}
        ults = {331: "auto", 332: "auto", 340: "backstage"}
        with mock.patch.object(lineup, "play_account", return_value=(data, {"heroes": "same"})), \
                mock.patch.object(host, "lua_shape", return_value={"fairies": [{"fairyID": 7}]}), \
                mock.patch.object(lineup, "template_team", return_value=team) as template, \
                mock.patch.object(lineup, "add_config_subs") as subs, \
                mock.patch.object(host, "default_ults", side_effect=lambda lua, g: (ults[g], 81)), \
                mock.patch.object(lineup, "artifact_rows", return_value={7: (4, "a"), 8: (4, "b")}), \
                mock.patch.object(lineup, "battle_profile",
                                  return_value=SimpleNamespace(SerializeToString=lambda: b"profile")) as profile, \
                mock.patch.object(lineup, "account_info", return_value={"uid": 1}), \
                mock.patch.object(lineup, "group_cells", side_effect=lambda lua, g: {1: (g, 0)}), \
                mock.patch("gamelab.paths.work_dir", return_value=Path("/work")):
            prep = raid._prepare("lua", acc, [1, 2, 3], [331, 332], 9021)
            with self.assertRaises(ValueError) as e:
                raid._prepare("lua", acc, [1, 2, 3], [331, 340], 9021)
            self.assertIn("default ults differ", str(e.exception))
            with self.assertRaises(ValueError) as e:
                raid._prepare("lua", {**acc, "data": None}, [1, 2, 3], [331], 9021)
            self.assertIn("no stage.startBattleRound of account test", str(e.exception))
        template.assert_called_with({"fairies": [{"fairyID": 7}]}, False)   # no camp pet
        subs.assert_called_with(team, "lua", [1, 2, 3])
        profile.assert_called_with(data, 81, 9021)
        self.assertEqual(prep["init"], ("/work", b"profile", team, {1: b"hero-1"}, "auto"))
        self.assertEqual((prep["template"], prep["owned"], prep["season_of"], prep["seed"], prep["ults"]),
                         ((7, 3), {7: 3, 8: 2}, {7: 4, 8: 4}, 11, "auto"))
        self.assertEqual(prep["cells"], {331: {1: (331, 0)}, 332: {1: (332, 0)}})
        self.assertEqual(prep["account"], {"uid": 1})


def entry(floor, team, slots, seed, art=None):
    """The made-up engine of the command tests: floor 2 is under a total cut; on floor 1 a team with hero 1 wins
    when hero 1 stands on square 1, the faster the lower the second hero's square, and an artifact adds damage."""
    if floor == 2:
        return 2, 0, 90000
    return (1 if 1 in team and slots[0] == 1 else 2, 100 * sum(team) + slots[1] + (5 if art else 0),
            40000 + 1000 * slots[1])


class Commands(unittest.TestCase):
    """`search` and `validate` on the made-up config (make_cfg: day 21, phase 3, floors 1 and 2 with enemy levels
    1240 and 1250), a made-up account, board and engine. No test here: the classes below hold them."""
    HEROES = ((1000, 17), (990, 15), (10, 13), (5, 13))   # day 21: 960, 960, 810, 810 after the clamp
    NAME = "stellar-ascent-2030-01-21-p3-f01.json"
    ACCOUNT = {"uid": 1, "login_ms": 5000, "template_ms": 4000}

    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_cmd(self, argv=(), play=entry, heroes=None, subs=None, cmd="search", hired=(), refuse=None,
                prep=None, pack="pack"):
        """(exit code or ("exit", code), printed lines, stderr, what the engine was asked for) of a command. `subs`
        {hero: its subordinate unit tids}; `hired` the heroes whose hire has expired; `refuse` the text with which
        the engine's inputs refuse; `prep` replaces some of them; `pack` is the pack's hash."""
        subs = subs or {}
        log = []
        prep = {"init": ("init",), "account": dict(self.ACCOUNT), "ults": "auto", "owned": {7: 3, 8: 2},
                "template": (7, 3),
                **(prep or {}), "team": {"subs": {h: [sub_unit(t) for t in tids] for h, tids in subs.items()}},
                "season_of": {7: 1, 8: 1}, "seed": 11}

        def prepare(lua, acc, pool, groups, std):
            log.append(("prepare", tuple(pool), tuple(groups), std))
            if refuse:
                raise ValueError(refuse)
            return dict(prep, cells={g: BOARD for g in groups})

        @contextlib.contextmanager
        def runner(init, workers):
            log.append(("pool", init, workers))
            yield lambda floor, group, rule, tasks: [log.append((floor, group, rule, t)) or play(floor, *t)
                                                     for t in tasks]

        def expired(acc, when, cfg=None):
            acc["user"].heroes[:] = [h for h in acc["user"].heroes if h.tid not in hired]
            acc.update(hired_ending=[], hired_left_out=list(hired))
            return list(hired)

        argv = [cmd, "captures", *argv] + (["--out-dir", str(self.dir)] if cmd == "search" else [])
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(raid, "_config", return_value=(None, make_cfg())), \
                mock.patch.object(raid, "_account", return_value=account(heroes or self.HEROES)), \
                mock.patch.object(raid, "_now", return_value=OPEN + 16 * modes.DAY + 3600), \
                mock.patch.object(raid.lineup, "subordinate_tids", return_value=lambda h: subs.get(h, ())), \
                mock.patch.object(raid.accounts, "leave_out_expired_hires", expired), \
                mock.patch.object(raid, "_prepare", prepare), mock.patch.object(raid, "_runner", runner), \
                mock.patch.object(raid.lineup, "pack_hash", return_value=pack), \
                mock.patch.dict(os.environ, {"GAMELAB_KEEP_AWAKE": "0", "GAMELAB_WORKERS": "2"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = raid.main(argv)
            except SystemExit as e:
                code = ("exit", e.code)
        return code, out.getvalue().splitlines(), err.getvalue(), log

    def battles(self, log):
        return [x for x in log if x[0] not in ("prepare", "pool")]


class SearchCommand(Commands):
    def test_one_floor_is_searched_and_one_is_checked(self):
        code, lines, err, log = self.run_cmd()
        self.assertEqual((code, err), (0, ""))
        # what show prints, then the pool and the plan
        self.assertEqual(lines[0], "account test; login of login-1, 2030-01-01 00:00 UTC")
        self.assertIn("Stellar Ascent 2030-01-21, the last day of phase 3 (default)", lines[1])
        self.assertIn("  floor 2 (enemy level 1250): the level cut is total", lines)
        self.assertIn("pool: 4 heroes [1, 2, 3, 4], 4 units with their subordinates; 4 teams of 3, 0 with the twins; "
                      "5 seeds [11, 2654435761, 1013904226, 3668339987, 2027808452]; 1 other artifacts [8]", lines)
        self.assertIn("  floor 1 (enemy level 1240): least cut of the pool 0.80; screen 48, place at most 192, "
                      "confirm at most 32, artifact 5: at most 277 battles", lines)
        self.assertIn("  floor 2 (enemy level 1250): least cut of the pool 1.00: not searched, 1 battle to check that "
                      "the level cut is total", lines)
        self.assertIn("at most 278 battles: 1 floors to search, 1 to check; 2 workers (GAMELAB_WORKERS); ults auto",
                      lines)
        # the engine: the day's standard level, the pool, both floors' groups, one pool of processes
        self.assertEqual(log[:2], [("prepare", (1, 2, 3, 4), (331, 332), 9021), ("pool", ("init",), 2)])
        # the floor the skip rule leaves out is played first: the three highest heroes on the first squares
        battles = self.battles(log)
        self.assertEqual(battles[0], (2, 332, 2, ((1, 2, 3), (1, 2, 3), 11)))
        self.assertEqual(len(battles), 1 + 277)
        self.assertEqual(len(set(battles)), len(battles))
        self.assertTrue(all(b[:3] == (1, 331, 2) for b in battles[1:]))
        floor = [x for x in lines if x.startswith("floor ")]
        self.assertEqual(floor[0], "floor 2 (enemy level 1250): least cut of the pool 1.00: the level cut is total "
                                   "(1 battle: damage 0)")
        self.assertEqual(len(floor), 2)
        self.assertTrue(floor[1].startswith(
            "floor 1: best [1, 3, 4] on [1, 2, 3], artifact 8 (replaces the template's 7): 5 of 5 wins, mean "
            "winning time 42.0 s; teams with a winning placement in the screen: 3 of 4; host failures 0; battles "
            "277, "), floor[1])
        self.assertTrue(floor[1].endswith(" per second"))
        self.assertEqual(lines[-3:], [f"saved {(self.dir / self.NAME).resolve()}",
                                      "floors with a team that wins at least one seed: 1 of 1 searched now, 0 of 0 "
                                      "already saved; highest: 1",
                                      "UNVERIFIED: mode 81 has no reference battle"])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [self.NAME])   # no file for the floor left out

    def test_the_file(self):
        self.run_cmd()
        doc = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))
        inputs = doc["inputs"]
        self.assertEqual(inputs["battle"], {"kind": "stellar-ascent", "std_level": 9021, "mode": 81})
        self.assertEqual({k: inputs[k] for k in ("account", "seeds", "size", "pets", "ults", "key", "pack_hash",
                                                 "captures")},
                         {"account": self.ACCOUNT, "seeds": 5, "size": 3, "pets": False, "ults": "auto", "key": "time",
                          "pack_hash": "pack", "captures": ["captures"]})
        self.assertEqual(inputs["seed_list"][0], 11)
        part = inputs["raid"]
        # the cut, bonus and factor are the best team's own (960, 810, 810), not the pool's least cut
        bonus, cut = raid.level_cut(1240, [960, 810, 810], [17, 13, 13])
        self.assertEqual((part["bonus"], part["cut"], part["factor"]), (bonus, cut, 0))
        self.assertGreater(cut, 1)
        self.assertEqual(part["phase_floors"], [[1, 1240, raid.level_cut(1240, [960, 960], [17, 15])[1]],
                                                [2, 1250, raid.level_cut(1250, [960, 960], [17, 15])[1]]])
        self.assertEqual({k: v for k, v in part.items() if k not in ("bonus", "cut", "factor", "phase_floors")}, {
            "raid": 4, "schedule": 703, "date": "2030-01-21", "day": 21, "phase": 3, "floor": 1, "group": 331,
            "enemy_level": 1240, "baseline": 810, "cap": 960, "squares": {str(k): list(v) for k, v in BOARD.items()},
            "between_pairs": {"1": 2, "2": 0, "3": 0, "more": 0},
            "unverified": "mode 81 has no reference battle", "pool": [1, 2, 3, 4], "funnel": raid.FUNNEL,
            "screen": 12, "link_screen": 1, "top": 8, "place_max": 1000, "final": 8,
            "battles": {"screen": 48, "place": 192, "confirm": 32, "artifact": 5, "total": 277}, "host_failures": 0,
            "first_failure": None})
        self.assertEqual(list(doc["stages"]), ["331"])
        stage = doc["stages"]["331"]
        self.assertEqual({k: stage[k] for k in ("line", "name", "group", "rule")},
                         {"line": "stellar-ascent", "name": "331", "group": 331, "rule": 2})
        self.assertEqual(stage["best"], {"team": [1, 3, 4], "order": [1, 3, 4], "slots": [1, 2, 3], "artifact": 8,
                                         "level": 2, "wins": 5, "seeds": 5, "damage": 5 * (800 + 2 + 5),
                                         "ms": 5 * 42000, "between": None})
        self.assertEqual(stage["ranking"][0], {"team": [1, 3, 4], "wins": 5, "seeds": 5, "damage": 5 * 802,
                                               "ms": 5 * 42000})
        self.assertEqual([r["team"] for r in stage["ranking"]], [[1, 3, 4], [1, 2, 4], [1, 2, 3], [2, 3, 4]])
        self.assertEqual(len(stage["placed"]), 8)
        self.assertEqual(stage["placed"][0], {"team": [1, 3, 4], "order": [1, 3, 4], "slots": [1, 2, 3], "wins": 5,
                                              "seeds": 5, "damage": 5 * 802, "ms": 5 * 42000, "pets": [],
                                              "between": None})
        self.assertIsNone(stage["twins"])   # no twins in the pool
        self.assertEqual(stage["coverage"], [{"team": r["team"], "placements": 60, "screen": 12, "place": 60,
                                              "classes": []} for r in stage["ranking"]])
        self.assertEqual(stage["not_placed"], {"teams": 0, "best": None})
        self.assertEqual(Counter(tuple(p["team"]) for p in stage["placed"]),
                         {(1, 3, 4): 2, (1, 2, 4): 2, (1, 2, 3): 2, (2, 3, 4): 2})
        self.assertEqual(stage["artifacts"], [{"order": [1, 3, 4], "ranking": [
            {"artifact": 8, "level": 2, "wins": 5, "damage": 5 * 807, "ms": 5 * 42000},
            {"artifact": 7, "level": 3, "wins": 5, "damage": 5 * 802, "ms": 5 * 42000}]}])

    def test_a_second_run_skips_the_floor_and_redo_writes_the_same_bytes(self):
        self.run_cmd()
        first = (self.dir / self.NAME).read_bytes()
        code, lines, _, log = self.run_cmd()
        self.assertEqual(code, 0)
        self.assertIn(f"floor 1: the result file {self.NAME} exists: skipped (--redo searches the floor again)", lines)
        self.assertEqual(len(self.battles(log)), 1)   # the check battle of the floor left out, nothing else
        self.assertEqual(lines[-2], "floors with a team that wins at least one seed: 0 of 0 searched now, 1 of 1 "
                                    "already saved; highest: 1")
        code, lines, _, log = self.run_cmd(["--redo"])
        self.assertEqual((code, len(self.battles(log))), (0, 278))
        self.assertEqual((self.dir / self.NAME).read_bytes(), first)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [self.NAME])   # no temporary file is left

    def rewrite(self, change, name=None):
        """The saved file of floor 1 after `change(doc)`, written to `name`."""
        doc = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))
        change(doc)
        (self.dir / (name or self.NAME)).write_text(json.dumps(doc), encoding="utf-8", newline="\n")

    def test_a_file_made_with_other_inputs_stops_the_run_naming_the_field(self):
        self.run_cmd()
        path = self.dir / self.NAME
        first = path.read_bytes()
        cases = (("pool", dict(argv=["--pool", "1,2,3"])), ("screen", dict(argv=["--screen", "13"])),
                 ("link_screen", dict(argv=["--link-screen", "2"])),
                 ("top", dict(argv=["--top", "3"])), ("seeds", dict(argv=["--seeds", "2"])),
                 ("place_max", dict(argv=["--place-max", "20"])), ("final", dict(argv=["--final", "3"])),
                 ("artifacts", dict(argv=["--artifacts", "none"])), ("pack_hash", dict(pack="other")),
                 ("account", dict(prep={"account": {**self.ACCOUNT, "uid": 2}})),
                 ("login", dict(prep={"account": {**self.ACCOUNT, "login_ms": 5001}})),
                 ("template", dict(prep={"account": {**self.ACCOUNT, "template_ms": 4001}})))
        for field, kw in cases:
            for plan in ((), ("--plan",)):
                with self.subTest(field=field, plan=plan):
                    code, lines, err, log = self.run_cmd(**{**kw, "argv": [*kw.get("argv", ()), *plan]})
                    self.assertEqual(code, 2)
                    self.assertIn(f"floor 1: the result file {self.NAME} differs from this run in: {field}", lines)
                    self.assertIn("give another --out-dir, or --redo", err)
                    self.assertEqual([x[0] for x in log], ["prepare"])   # not even the check battle of floor 2
                    self.assertEqual(path.read_bytes(), first)
        code, _, _, log = self.run_cmd(["--screen", "13", "--redo"])
        self.assertEqual(code, 0)
        self.assertGreater(len(self.battles(log)), 1)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["inputs"]["raid"]["screen"], 13)
        self.assertEqual([p.name for p in self.dir.iterdir()], [self.NAME])

    def test_a_file_of_another_funnel_stops_the_run_and_redo_replaces_it(self):
        def without(doc):
            for k in ("funnel", "link_screen"):
                del doc["inputs"]["raid"][k]
        cases = ((without, "funnel, link_screen"), (lambda d: d["inputs"]["raid"].update(funnel=1), "funnel"),
                 (lambda d: d["inputs"]["raid"].update(link_screen=2), "link_screen"))
        self.run_cmd()
        first = (self.dir / self.NAME).read_bytes()
        for change, names in cases:
            with self.subTest(names=names):
                self.rewrite(change)
                for argv in (["--plan"], []):
                    code, lines, _, log = self.run_cmd(argv)
                    self.assertEqual((code, self.battles(log)), (2, []))
                    self.assertIn(f"floor 1: the result file {self.NAME} differs from this run in: {names}", lines)
                code, _, _, log = self.run_cmd(["--redo"])
                self.assertEqual((code, len(self.battles(log))), (0, 278))
                self.assertEqual((self.dir / self.NAME).read_bytes(), first)
        part = json.loads(first)["inputs"]["raid"]
        self.assertEqual((part["funnel"], part["link_screen"]), (raid.FUNNEL, 1))
        doc = json.loads(first)
        run = doc["inputs"]["raid"]
        self.assertEqual(raid.saved_differences(doc, doc["inputs"], run, 331, {(7, 3), (8, 2)}), [])

    def test_a_file_that_cannot_be_read_or_lacks_a_field_stops_the_run(self):
        path = self.dir / self.NAME
        for data in (b"", b"{", b"\xff\xfe"):
            path.write_bytes(data)
            code, lines, _, log = self.run_cmd()
            self.assertEqual((code, self.battles(log), path.read_bytes()), (2, [], data))
            self.assertIn(f"floor 1: the result file {self.NAME} cannot be read (", "\n".join(lines))
        for text in ("[]", "{}", '{"inputs": 3, "stages": []}'):
            path.write_text(text, encoding="utf-8")
            code, lines, _, _ = self.run_cmd()
            self.assertEqual(code, 2)
            self.assertIn("in: account, login, template, pack_hash, seeds, funnel, pool, screen, link_screen, top, "
                          "place_max, final, artifacts, best", "\n".join(lines))
        self.assertEqual(self.run_cmd(["--redo"])[0], 0)
        for change, field in ((lambda d: d["inputs"]["raid"].pop("top"), "top"),
                              (lambda d: d["stages"]["331"].pop("best"), "best")):
            self.run_cmd(["--redo"])
            self.rewrite(change)
            code, lines, _, _ = self.run_cmd()
            self.assertEqual(code, 2)
            self.assertIn(f"floor 1: the result file {self.NAME} differs from this run in: {field}", lines)
        # a file from before `first_failure` is as good as a new one
        self.run_cmd(["--redo"])
        self.rewrite(lambda d: d["inputs"]["raid"].pop("first_failure"))
        self.assertEqual(self.run_cmd()[0], 0)

    def test_the_closing_line_counts_the_saved_floors_apart(self):
        heroes = ((1000, 17), (990, 17), (980, 15), (970, 15))
        cfg = make_cfg()
        cfg["groups"][332]["enemy_level"] = 1245   # both floors can be damaged
        both = "stellar-ascent-2030-01-21-p3-f02.json"

        def play(floor, *rest):
            return entry(1, *rest)

        def run(*argv, play=play):
            with mock.patch(f"{__name__}.make_cfg", return_value=cfg):
                code, lines, err, log = self.run_cmd(argv, play=play, heroes=heroes)
            self.assertEqual((code, err), (0, ""))
            return lines[-2].removeprefix("floors with a team that wins at least one seed: "), len(self.battles(log))
        self.assertEqual(run("--floors", "2")[0], "1 of 1 searched now, 0 of 0 already saved; highest: 2")
        self.assertTrue((self.dir / both).is_file())
        # floor 1 is lost now, and the highest is the saved floor 2
        self.assertEqual(run(play=lambda *_: (2, 5, 90000))[0], "0 of 1 searched now, 1 of 1 already saved; highest: 2")
        self.assertEqual(run(), ("0 of 0 searched now, 1 of 2 already saved; highest: 2", 0))

    def test_the_templates_artifact_stays_on_a_tie_and_with_none_tried(self):
        code, lines, _, _ = self.run_cmd(play=lambda floor, team, slots, seed, art=None: entry(floor, team, slots,
                                                                                                seed))
        self.assertIn("floor 1: best [1, 3, 4] on [1, 2, 3], artifact 7 (the template's): 5 of 5 wins",
                      "\n".join(lines))
        best = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))["stages"]["331"]["best"]
        self.assertEqual((best["artifact"], best["level"]), (None, None))
        code, lines, _, log = self.run_cmd(["--artifacts", "none", "--redo"])
        self.assertEqual(len(self.battles(log)), 278 - 5)
        self.assertIn("artifact 7 (the template's)", "\n".join(lines))

    def test_a_skip_rule_that_is_wrong_stops_before_any_search(self):
        for got, text in (((2, 5, 90000), "damage 5 under a least cut of 1.00"),
                          ((None, 0, 0), "the check battle failed in the host")):
            code, lines, err, log = self.run_cmd(
                play=lambda floor, *rest, got=got: got if floor == 2 else entry(floor, *rest))
            self.assertEqual(code, 1)
            self.assertIn("raid: the skip rule is wrong on floor 2: " + text, err)
            self.assertEqual(len(self.battles(log)), 1)
            self.assertEqual(list(self.dir.iterdir()), [])
            self.assertFalse([x for x in lines if x.startswith("floor ")])
        # damage 0 is what the rule says, whatever the battle's result
        code, _, _, _ = self.run_cmd(play=lambda floor, *rest: (1, 0, 90000) if floor == 2 else entry(floor, *rest))
        self.assertEqual(code, 0)

    def test_a_host_failure_is_counted_and_exits_1(self):
        def play(floor, team, slots, seed, art=None):
            return (None, 0, 0) if (floor, team, slots) == (1, (2, 3, 4), (5, 4, 3)) else entry(floor, team, slots,
                                                                                               seed, art)
        code, lines, _, _ = self.run_cmd(play=play)
        self.assertEqual(code, 1)
        self.assertIn("; host failures 1; battles 277, ", "\n".join(lines))
        self.assertIn("  host failures 1, the first: [2, 3, 4] on [5, 4, 3], seed 11: unknown error", lines)
        doc = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))
        self.assertEqual(doc["inputs"]["raid"]["host_failures"], 1)

    def test_the_first_host_failure_is_printed_and_stored(self):
        def failing(bad):
            def play(floor, team, slots, seed, art=None):
                if floor == 1 and bad(team, slots):
                    return None, 0, 0, ("RuntimeError", f"broken by {team}")
                return entry(floor, team, slots, seed, art)
            return play

        def stored():
            return json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))["inputs"]["raid"]
        _, lines, _, _ = self.run_cmd()
        self.assertFalse([x for x in lines if "the first:" in x])
        self.assertIsNone(stored()["first_failure"])
        # one
        code, lines, _, _ = self.run_cmd(["--redo"], play=failing(lambda t, p: (t, p) == ((2, 3, 4), (5, 4, 3))))
        self.assertEqual(code, 1)
        self.assertIn("  host failures 1, the first: [2, 3, 4] on [5, 4, 3], seed 11: RuntimeError: broken by "
                      "(2, 3, 4)", lines)
        self.assertEqual((stored()["host_failures"], stored()["first_failure"]),
                         (1, {"team": [2, 3, 4], "slots": [5, 4, 3], "seed": 11, "type": "RuntimeError",
                              "message": "broken by (2, 3, 4)"}))
        # many: every battle of two teams; the first played is kept
        code, lines, _, log = self.run_cmd(["--redo"], play=failing(lambda t, p: t in ((1, 2, 4), (2, 3, 4))))
        bad = [b[3] for b in self.battles(log) if b[0] == 1 and b[3][0] in ((1, 2, 4), (2, 3, 4))]
        self.assertGreater(len(bad), 1)
        self.assertEqual(code, 1)
        self.assertEqual(len([x for x in lines if "the first:" in x]), 1)
        self.assertEqual(stored()["host_failures"], len(bad))
        self.assertEqual((stored()["first_failure"]["team"], stored()["first_failure"]["slots"]),
                         ([1, 2, 4], list(bad[0][1])))

    def test_a_plan_plays_nothing(self):
        code, lines, err, log = self.run_cmd(["--plan"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([x[0] for x in log], ["prepare"])   # no pool of processes, no battle
        self.assertIn("at most 278 battles: 1 floors to search, 1 to check", "\n".join(lines))
        self.assertTrue(lines[-1].startswith("sleep: "))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_options_reach_the_search(self):
        code, lines, _, log = self.run_cmd(["--floors", "1", "--pool", "4,2,1", "--screen", "3", "--top", "1",
                                            "--final", "1", "--seed", "5", "--seed", "9", "--place-max", "20"])
        self.assertEqual(code, 0)
        self.assertEqual(log[0], ("prepare", (4, 2, 1), (331,), 9021))
        battles = self.battles(log)
        self.assertEqual({b[3][2] for b in battles}, {5, 9})
        # one team: 3 screened, 20 placed of which 3 were screened, 1 entry on the other seed, 1 artifact on both
        self.assertEqual(len(battles), 3 + 17 + 1 + 2)
        self.assertIn("pool: 3 heroes [4, 2, 1], 3 units", "\n".join(lines))
        part = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))["inputs"]
        self.assertEqual((part["seed_list"], part["raid"]["pool"], part["raid"]["place_max"]), ([5, 9], [4, 2, 1], 20))
        self.assertEqual(len(part["raid"]["phase_floors"]), 2)   # every floor of the phase, whatever --floors

    def test_subordinate_units_count_in_the_skip_rule_and_in_the_files_own_numbers(self):
        # one hero above the cap, three far below: only with its subordinate unit is floor 1 open (show's case)
        heroes = ((1000, 17), (10, 13), (5, 13), (4, 13))
        code, lines, _, _ = self.run_cmd(["--plan"], heroes=heroes)
        self.assertEqual(code, 0)
        self.assertIn("at most 2 battles: 0 floors to search, 2 to check", "\n".join(lines))
        code, lines, err, log = self.run_cmd(heroes=heroes, subs={1: (900,)})
        self.assertEqual((code, err), (0, ""))
        text = "\n".join(lines)
        self.assertIn("pool: 4 heroes [1, 2, 3, 4], 5 units with their subordinates", text)
        self.assertIn("floor 1 (enemy level 1240): least cut of the pool 0.80; screen ", text)
        # the check battle: the hero's unit takes a fourth square
        self.assertEqual(self.battles(log)[0], (2, 332, 2, ((1, 2, 3), (1, 2, 3, 4), 11)))
        doc = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))
        best = doc["stages"]["331"]["best"]
        self.assertIn(1, best["team"])
        self.assertEqual(len(best["slots"]), 4)   # three heroes, then the subordinate unit
        bonus, cut = raid.level_cut(1240, [960, 810, 810, 960], [17, 13, 13, 17])
        self.assertEqual((doc["inputs"]["raid"]["bonus"], doc["inputs"]["raid"]["cut"]), (bonus, cut))
        self.assertEqual((bonus, cut), raid.level_cut(1240, [960, 960], [17, 17]))
        self.assertEqual(doc["inputs"]["raid"]["factor"], raid.damage_factor(bonus, cut))

    def twins_cmd(self, *argv):
        """`search` on a pool of heroes 1 to 3 and the twins."""
        return self.run_cmd(["--pool", f"1,2,3,{TWIN}", "--screen", "2", "--top", "4", *argv],
                            heroes=self.HEROES + ((700, 13),) * (TWIN - 4),   # the roster up to the twins' id
                            subs={TWIN: (TWIN_SUB,)})

    # the board has one line with a square between: per class (either other unit alone) the two ways round, each with
    # the outside unit on one of 2 squares
    TWINS_LINE = ("    twins: 3 teams, 6 link classes, each with 2 or more placements in the screen and all of its "
                  "placements in the place stage (at most 8 a team); other placements of a twins team: a sample of ")

    def test_a_twins_team_is_screened_on_every_link_class_and_set_beside_the_best_without(self):
        code, lines, err, log = self.twins_cmd()
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"pool: 4 heroes [1, 2, 3, {TWIN}], 5 units with their subordinates; 4 teams of 3, 3 with the "
                      "twins", "\n".join(lines))
        free = [1, 2, 3, 4, 5]
        classes = raid.link_classes(BOARD, free, 4, ((2, 3),))
        self.assertEqual([key for key, _ in classes], [("link", 2, (0,)), ("link", 2, (1,))])
        want = raid.placements(free, 4, 2, [p for _, strata in classes for p in raid.cover(strata, 1)])
        self.assertEqual(len(want), 2 + 4)
        # the screen: hero 1 to 3's team on 2 placements, then three twins teams on 6 each
        screen = self.battles(log)[1:1 + 2 + 3 * 6]
        for team in ((1, 2, TWIN), (1, 3, TWIN), (2, 3, TWIN)):
            self.assertEqual([b[3][1] for b in screen if b[3][0] == team], want)
        line = next(x for x in lines if x.startswith("  best with the twins: "))
        self.assertIn(f"best with the twins: [1, 3, {TWIN}] on [1, 2, ", line)
        self.assertIn("; best without: [1, 2, 3] on [1, 2, 3]: 5 of 5 wins, mean winning time 42.0 s", line)
        # without the twins in the pool there is no such line
        self.assertFalse([x for x in self.run_cmd(["--redo"])[1] if "twins:" in x])

    def test_what_was_played_is_printed_and_stored(self):
        code, lines, err, log = self.twins_cmd("--top", "2")
        self.assertEqual((code, err), (0, ""))
        doc = json.loads((self.dir / self.NAME).read_text(encoding="utf-8"))
        stage = doc["stages"]["331"]
        self.assertEqual(doc["inputs"]["raid"]["between_pairs"], {"1": 2, "2": 0, "3": 0, "more": 0})
        twins = stage["twins"]
        self.assertEqual(twins["heroes"], [TWIN])
        self.assertEqual([r["exist"] for r in twins["cases"]], [True, True, False, False])
        battles = [b[3] for b in self.battles(log) if b[0] == 1]
        counts = doc["inputs"]["raid"]["battles"]
        self.assertEqual(sum(r["battles"] for r in (*twins["cases"], twins["without"])),
                         counts["screen"] + counts["place"])
        self.assertEqual(twins["without"]["battles"], len({b[1] for b in battles if b[0] == (1, 2, 3)}))
        line, = [x for x in lines if x.startswith("  twins by heroes between, first seed: 0: ")]
        one = twins["cases"][1]
        self.assertIn(f"; 1: {one['best']['team']} on {one['best']['slots']} damage "
                      f"{one['best']['damage']} with {one['best']['between']} between, {one['battles']} battles; "
                      "2: no such squares; "
                      "3: no such squares; without the twins: [1, 2, 3] on ", line)
        # who stands between the twins: in every final entry and in the best
        for row in (*stage["placed"], stage["best"]):
            if TWIN not in row["team"]:
                self.assertIsNone(row["between"])
                continue
            at = dict(zip(row["slots"], [*row["team"], TWIN]))
            i = row["team"].index(TWIN)
            line_ = lineup.line_between(BOARD, row["slots"][i], row["slots"][3])
            self.assertEqual(row["between"], [at[q] for q in line_ if q in at])
        self.assertTrue({"team", "order", "slots", "artifact", "level", "wins", "seeds", "damage", "ms"}
                        <= set(stage["best"]))
        self.assertEqual([c["team"] for c in stage["coverage"]], [r["team"] for r in stage["ranking"]])
        for c in stage["coverage"]:
            if TWIN in c["team"]:
                self.assertEqual((c["placements"], c["place"]), (120, 120))
                self.assertEqual(c["classes"], [{"between": [h], "exist": 4, "screen": 2, "place": 4}
                                                for h in c["team"][:2]])
        missed = stage["not_placed"]
        self.assertEqual(missed["teams"], 2)
        n = 120 if TWIN in stage["best"]["team"] else 60
        links = " (every one of its 8 link placements)" if n == 120 else ""
        self.assertIn(f"  placed 2 of 4 teams; placements of the best team played: {n} of {n}{links}; the best "
                      f"team not placed: {missed['best']['team']}, first seed "
                      + raid.entry_text(*(missed["best"][k] for k in ("result", "damage", "ms"))), lines)
        data = (self.dir / self.NAME).read_bytes()
        self.assertEqual(self.twins_cmd("--top", "2", "--redo")[0], 0)
        self.assertEqual((self.dir / self.NAME).read_bytes(), data)

    def test_a_pool_without_the_twins_has_no_line_on_them(self):
        lines = self.run_cmd()[1]
        self.assertFalse([x for x in lines if "twins by heroes" in x])
        self.assertIn("  placed 4 of 4 teams; placements of the best team played: 60 of 60; the best team not placed: "
                      "none", lines)

    def test_the_plan_counts_the_link_classes(self):
        code, lines, err, log = self.twins_cmd("--plan")
        self.assertEqual((code, err, self.battles(log)), (0, "", []))
        at = next(i for i, x in enumerate(lines) if x.startswith("  floor 1 ") and "; screen " in x)
        self.assertIn("; screen 20, place at most 400, ", lines[at])   # 2 + 3 x 6; 58 + 3 x 114
        self.assertEqual(lines[at + 1], self.TWINS_LINE + "112 of 112")
        lines = self.twins_cmd("--plan", "--place-max", "10")[1]
        rest = [p for p in raid.placements([1, 2, 3, 4, 5], 4, 10)
                if not lineup.line_between(BOARD, p[2], p[3]) or not set(p[:2]) & {2}]
        self.assertIn(self.TWINS_LINE + f"{len(rest)} of 112", lines)
        self.assertFalse([x for x in self.run_cmd(["--plan"])[1] if "    twins:" in x])

    def test_a_class_the_funnel_would_miss_stops_the_run_before_any_battle(self):
        real = raid.team_lists

        def dropped(*args, **kw):
            screen, place, classes = real(*args, **kw)
            gone = flat(classes[-1][1]) if classes else []
            return [p for p in screen if p not in gone], place, classes
        for argv in ((), ("--plan",)):
            with mock.patch.object(raid, "team_lists", dropped):
                code, _, err, log = self.twins_cmd(*argv)
            self.assertEqual((code, self.battles(log)), (1, []))
            self.assertIn("raid: floor 1: the funnel would not play the link class of units [1] (0 of its 4", err)
            self.assertIn(f" of team [1, 2, {TWIN}]", err)
            self.assertEqual(list(self.dir.iterdir()), [])

    def test_bad_arguments_exit_2_before_any_runtime(self):
        inside = str(Path(raid.__file__).resolve().parent / "results")
        cases = (["--pool", "1,2,3", "--pool-size", "5"], ["--pool", "1,2,3", "--with", "1"],
                 ["--pool", "1,2,2,3"], ["--pool", "1,2"], ["--pool", "1,x,3"], ["--pool-size", "2"],
                 ["--with", "1,1"], ["--with", "1,2,3,4", "--pool-size", "3"],
                 ["--screen", "0"], ["--link-screen", "0"], ["--top", "0"], ["--final", "0"],
                 ["--place-max", "0"], ["--seeds", "0"],
                 ["--workers", "0"], ["--seed", "5", "--seeds", "2"], ["--seed", "5", "--seed", "5"],
                 ["--seed", "1"], ["--floors", "0"], ["--floors", "13"], ["--floors", "5-3"], ["--floors", "a-b"],
                 ["--out-dir", inside], ["--acct", "one", "--uid", "5"], ["--redo", "--plan"],
                 ["--date", "2030-1-16"], ["--artifacts", "x"])
        for argv in cases:
            with mock.patch.object(raid, "_config", side_effect=AssertionError("a runtime was started")), \
                    mock.patch.object(raid, "_account", side_effect=AssertionError("the account was read")), \
                    contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                raid.main(["search", "captures", *argv] + ([] if "--out-dir" in argv else ["--out-dir",
                                                                                           str(self.dir)]))
            self.assertEqual(e.exception.code, 2, argv)
            self.assertTrue(err.getvalue())

    def test_a_pool_hero_the_account_cannot_field_exits_2_before_any_battle(self):
        cases = ((["--pool", "1,2,77"], (), "--pool hero 77 is not on the account's roster"),
                 (["--with", "77"], (), "--with hero 77 is not on the account's roster"),
                 (["--pool", "1,2,3"], (2,), "--pool hero 2 is a hired hero whose hire has expired"),
                 (["--pool-size", "3"], (2, 3), "the pool has 2 heroes, fewer than a team of 3"),
                 (["--floors", "3"], (), "--floors 3-3: the open phase has floors 1-2"))
        for argv, hired, text in cases:
            code, lines, err, log = self.run_cmd(argv, hired=hired)
            self.assertEqual(code, ("exit", 2), argv)
            self.assertIn(text, err)
            self.assertEqual((lines, log), ([], []))   # nothing printed, no engine input read, no battle

    def test_a_day_or_a_template_that_refuses_exits_1(self):
        code, _, err, log = self.run_cmd(["--date", "2030-02-16"])
        self.assertEqual((code, log), (1, []))
        self.assertIn("give --date", err)

        code, lines, err, log = self.run_cmd(refuse="no stage.startBattleRound of account test")
        self.assertEqual((code, lines, self.battles(log)), (1, [], []))
        self.assertIn("raid: no stage.startBattleRound of account test", err)
        code, _, err, log = self.run_cmd(["--artifacts", "99"])   # an artifact the account does not own
        self.assertEqual(code, 1)
        self.assertIn("artifacts not owned: [99]", err)
        self.assertEqual(self.battles(log), [])


class ValidateCommand(Commands):
    ARGV = ["--floors", "1", "--pool", "1,2,3,4", "--screens", "2,60", "--top", "1"]

    @staticmethod
    def one_win(floor, team, slots, seed, art=None):
        """One winning placement in the whole table; elsewhere a team deals the less the higher its ids."""
        if (team, slots) == ((2, 3, 4), (5, 4, 3)):
            return 1, 0, 30000
        return 2, 100 - 10 * sum(team), 90000

    def test_the_funnel_is_ranked_against_the_whole_table(self):
        code, lines, err, log = self.run_cmd(self.ARGV, play=self.one_win, cmd="validate")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("floor 1 (enemy level 1240): the table is 240 battles", lines)
        battles = self.battles(log)
        self.assertEqual(len(battles), 240)                       # 4 teams x 60 placements, the first seed
        self.assertEqual({b[3][2] for b in battles}, {11})
        self.assertEqual(len(set(battles)), 240)
        self.assertTrue(lines[-4].startswith("floor 1: 240 battles, host failures 0, "))
        self.assertEqual(lines[-3:], [
            "floor 1: the table's best: [2, 3, 4] on [5, 4, 3]: a win in 30.0 s",
            "screen 2: rank of the funnel's best team in the exhaustive ranking: 2 of 4; the funnel finds a win: no; "
            "its best placement ranks 1 of 60 of that team's",
            "screen 60: rank of the funnel's best team in the exhaustive ranking: 1 of 4; the funnel finds a win: "
            "yes; its best placement ranks 1 of 60 of that team's"])
        self.assertFalse([x for x in lines if "link" in x])       # no twins team: no link value, one line a size
        self.assertEqual(list(self.dir.iterdir()), [])            # it writes nothing

    def test_no_win_in_the_table(self):
        code, lines, _, _ = self.run_cmd(self.ARGV, play=lambda floor, team, *rest: (2, sum(team), 90000),
                                         cmd="validate")
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "screen 60: rank of the funnel's best team in the exhaustive ranking: 1 of 4; the "
                                    "funnel finds a win: none exists; its best placement ranks 1 of 60 of that team's")
        self.assertEqual(lines[-3], "floor 1: the table's best: [2, 3, 4] on [1, 2, 3]: damage 9")

    TPL = {"subs": {TWIN: [sub_unit(TWIN_SUB)]}}
    TWINS, PLAIN = (1, TWIN, 2), (1, 2, 4)

    def table_lines(self, best, sizes=(6,), links=(1,), place_max=50):
        """`validate_lines` on the row board with a made-up table: `best` {(team, placement): damage}, elsewhere 1."""
        free = list(ROW)
        teams, cache = [self.PLAIN, self.TWINS], {}

        def all_of(t):
            return raid.placements(free, len(lineup.team_units(self.TPL, t)), 10 ** 6)

        def lists_of(t, m, j):
            return raid.team_lists(self.TPL, ROW, free, t, m, place_max, j, cache)
        table = {(t, p, 11): (2, best.get((t, p), 1), 90000) for t in teams for p in all_of(t)}
        lines = raid.validate_lines(4, teams, [self.TWINS], lambda t: lineup.team_units(self.TPL, t), table, 11, sizes,
                                    links, lists_of, all_of, 1, 8)
        return lines, lists_of

    def test_a_best_placement_with_the_second_other_unit_between_is_found_at_link_1(self):
        strata = dict(raid.link_classes(ROW, list(ROW), 4, ((1, 3),)))["link", 1, (2,)]
        # every placement of the class is good, the last of one stratum best
        best = {(self.TWINS, p): 50 for p in flat(strata)}
        top = strata[3][-1]
        best[self.TWINS, top] = 60
        lines, _ = self.table_lines(best, links=(1, 2))
        self.assertEqual(lines, [
            f"floor 4: the table's best: {list(self.TWINS)} on {list(top)}: damage 60",
            *(f"screen 6, link {j}: rank of the funnel's best team in the exhaustive ranking: 1 of 2; the funnel finds "
              "a win: none exists; its best placement ranks 1 of 5040 of that team's" for j in (1, 2)),
            f"  team {list(self.TWINS)}: best of 5040 placements has [2] between the twins; its best with nobody "
            f"between ranks {len(best) + 1} of 5040"])

    def test_the_link_value_decides_the_screen_list(self):
        _, lists_of = self.table_lines({})
        one, two = lists_of(self.TWINS, 6, 1)[0], lists_of(self.TWINS, 6, 2)[0]
        slots = next(p for p in two if p not in one)
        # the best placement of the table is in the screen at link 2 only; the other team leads without it
        best = {(self.TWINS, slots): 60, **{(self.PLAIN, p): 50 for p in raid.placements(list(ROW), 3, 6)}}
        lines, _ = self.table_lines(best, links=(1, 2))
        self.assertEqual([x.split(";")[0].rsplit(": ", 1)[1] for x in lines[1:3]], ["2 of 2", "1 of 2"])

    def test_a_best_placement_in_neither_list_ranks_2(self):
        _, lists_of = self.table_lines({})
        screen, place, _ = lists_of(self.TWINS, 6, 1)
        outside = next(p for p in itertools.permutations(list(ROW), 4) if p not in {*screen, *place})
        lines, _ = self.table_lines({(self.TWINS, outside): 60, (self.TWINS, screen[0]): 50})
        self.assertTrue(lines[0].endswith(f" on {list(outside)}: damage 60"))
        self.assertTrue(lines[1].endswith("; its best placement ranks 2 of 5040 of that team's"), lines[1])
        self.assertEqual(lines[2], f"  team {list(self.TWINS)}: best of 5040 placements has nobody between the twins; "
                                   "its best with nobody between ranks 1 of 5040")

    def test_a_twins_pool_has_a_line_per_size_and_link_value(self):
        argv = ["--floors", "1", "--pool", f"1,2,{TWIN}", "--screens", "2,6", "--link-screens", "1,2"]
        code, lines, err, log = self.run_cmd(argv, cmd="validate", heroes=self.HEROES + ((700, 13),) * (TWIN - 4),
                                             subs={TWIN: (TWIN_SUB,)})
        self.assertEqual((code, err, len(self.battles(log))), (0, "", 120))
        self.assertEqual([x.split(": ")[0] for x in lines if x.startswith("screen ")],
                         ["screen 2, link 1", "screen 2, link 2", "screen 6, link 1", "screen 6, link 2"])
        self.assertIn("; screens [2, 6], link screens [1, 2], top 8, ", "\n".join(lines))
        self.assertEqual(len([x for x in lines if x.startswith(f"  team [1, 2, {TWIN}]: best of 120 placements")]), 1)

    def test_a_table_above_the_limit_is_refused_naming_the_count(self):
        code, lines, err, log = self.run_cmd(self.ARGV + ["--table-max", "239"], cmd="validate")
        self.assertEqual(code, ("exit", 2))
        self.assertIn("floor 1: the table is 240 battles, above --table-max 239", err)
        self.assertEqual(self.battles(log), [])
        self.assertEqual([x[0] for x in log], ["prepare"])        # no pool of processes
        # a team with a subordinate has 120 placements on these 5 squares, not 60
        code, lines, _, _ = self.run_cmd(self.ARGV, cmd="validate", subs={1: (900,)})
        self.assertIn("floor 1 (enemy level 1240): the table is 420 battles", lines)

    def test_a_host_failure_exits_1(self):
        code, lines, _, _ = self.run_cmd(self.ARGV, cmd="validate",
                                         play=lambda floor, team, slots, *rest: (None, 0, 0) if slots == (1, 2, 3)
                                         else (2, 1, 90000))
        self.assertEqual(code, 1)
        self.assertIn("floor 1: 240 battles, host failures 4, ", "\n".join(lines))

    def test_bad_arguments_exit_2_before_any_runtime(self):
        for argv in (["--pool", "1,2,3"], ["--floors", "1"], ["--floors", "1", "--pool", "1,2"],
                     ["--floors", "13", "--pool", "1,2,3"], self.ARGV + ["--screens", "0,6"],
                     self.ARGV + ["--screens", "6,6"], self.ARGV + ["--screens", ""], self.ARGV + ["--top", "0"],
                     self.ARGV + ["--link-screens", ""], self.ARGV + ["--link-screens", "0"],
                     self.ARGV + ["--link-screens", "1,1"],
                     self.ARGV + ["--table-max", "0"], self.ARGV + ["--workers", "0"],
                     self.ARGV + ["--acct", "one", "--uid", "5"]):
            with mock.patch.object(raid, "_config", side_effect=AssertionError("a runtime was started")), \
                    mock.patch.object(raid, "_account", side_effect=AssertionError("the account was read")), \
                    contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                raid.main(["validate", "captures", *argv])
            self.assertEqual(e.exception.code, 2, argv)
            self.assertTrue(err.getvalue())


class PlayCommand(Commands):
    ARGV = ["--floors", "1", "--team", "1,2,3", "--slots", "1,2,3"]

    def play_cmd(self, *argv, **kw):
        return self.run_cmd(argv or self.ARGV, cmd="play", **kw)

    def twins_play(self, *slots):
        argv = ["--floors", "1", "--team", f"1,{TWIN},2", "--seeds", "2"]
        return self.play_cmd(*argv, *(x for t in slots for x in ("--slots", t)), subs={TWIN: (TWIN_SUB,)},
                             heroes=self.HEROES + ((700, 13),) * (TWIN - 4))

    def test_a_line_per_slots_in_the_order_given_and_the_same_twice(self):
        argv = ["--floors", "1", "--team", "3,1,2", "--slots", "2,1,4", "--slots", "1,3,2"]
        code, lines, err, log = got = self.play_cmd(*argv, play=lambda floor, team, slots, seed, art=None:
                                                    (1, 7, 40000) if slots[0] == 1 and seed == 11 else (2, 3, 90000))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([x for x in lines if x.startswith("floor ")], [
            "floor 1: [3, 1, 2] on [2, 1, 4]: 0 of 5 wins, no winning time; mean battle time 90.0 s; damage 15 over 5 "
            "seeds; host failures 0",
            "floor 1: [3, 1, 2] on [1, 3, 2]: 1 of 5 wins, mean winning time 40.0 s; mean battle time 80.0 s; damage "
            "19 over 5 seeds; host failures 0"])
        self.assertEqual(log[0], ("prepare", (3, 1, 2), (331,), 9021))
        battles = self.battles(log)
        self.assertEqual(len(battles), 10)
        self.assertEqual([b[3][:2] for b in battles], [((3, 1, 2), (2, 1, 4))] * 5 + [((3, 1, 2), (1, 3, 2))] * 5)
        self.assertEqual([b[3][2] for b in battles[:5]], raid.seed_list(11, 5))
        again = self.play_cmd(*argv, play=lambda floor, team, slots, seed, art=None:
                              (1, 7, 40000) if slots[0] == 1 and seed == 11 else (2, 3, 90000))
        self.assertEqual(again, got)
        self.assertEqual(list(self.dir.iterdir()), [])   # it writes nothing

    def test_a_twins_team_says_who_stands_between(self):
        code, lines, err, _ = self.twins_play("2,1,4,3", "4,1,2,3", "4,1,5,3")
        self.assertEqual((code, err), (0, ""))
        got = [x for x in lines if x.startswith("floor ")]
        for x, slots, who in zip(got, ("2, 1, 4, 3", "4, 1, 2, 3", "4, 1, 5, 3"), ("[1]", "[2]", "nobody")):
            self.assertTrue(x.startswith(f"floor 1: [1, {TWIN}, 2] on [{slots}], between the twins {who}: "), x)
            self.assertTrue(x.endswith(" over 2 seeds; host failures 0"), x)

    def test_a_floor_under_a_total_cut_is_played_as_asked(self):
        code, lines, _, log = self.play_cmd("--floors", "1-2", "--team", "1,2,3", "--slots", "1,2,3", "--seed", "5",
                                            "--seed", "9")
        self.assertEqual(code, 0)
        self.assertEqual([(b[0], b[1], b[3][2]) for b in self.battles(log)],
                         [(1, 331, 5), (1, 331, 9), (2, 332, 5), (2, 332, 9)])
        self.assertIn("floor 2: [1, 2, 3] on [1, 2, 3]: 0 of 2 wins, no winning time; mean battle time 90.0 s; damage "
                      "0 over 2 seeds; host failures 0", lines)

    def test_a_host_failure_is_printed_and_exits_1(self):
        code, lines, _, _ = self.play_cmd(play=lambda floor, team, slots, seed, art=None:
                                          (2, 4, 50000) if seed == 11 else (None, 0, 0, ("RuntimeError", "broken")))
        self.assertEqual(code, 1)
        at = next(i for i, x in enumerate(lines) if x.startswith("floor 1: "))
        self.assertTrue(lines[at].endswith("; mean battle time 50.0 s; damage 4 over 5 seeds; host failures 4"))
        self.assertEqual(lines[at + 1], f"  host failures 4, the first: [1, 2, 3] on [1, 2, 3], seed "
                                        f"{raid.seed_list(11, 2)[1]}: RuntimeError: broken")
        code, lines, _, _ = self.play_cmd(play=lambda *_: (None, 0, 0))
        self.assertEqual(code, 1)
        self.assertIn("no winning time; no battle time; damage 0 over 5 seeds; host failures 5", "\n".join(lines))

    def test_what_the_account_or_the_board_lacks_exits_2_before_any_battle(self):
        cases = ((["--team", "1,2,77", "--slots", "1,2,3"], {}, "--team hero 77 is not on the account's roster"),
                 (["--team", "1,2,3", "--slots", "1,2,3"], {"hired": (2,)},
                  "--team hero 2 is a hired hero whose hire has expired"),
                 (["--team", "1,2,3", "--slots", "1,2,9"], {}, "--slots 1,2,9: floor 1: no square 9 on the board"),
                 (["--team", "1,2,3", "--slots", "1,2,3", "--slots", "1,2"], {}, "2 squares for 3 units"),
                 (["--team", "1,2,3", "--slots", ""], {}, "0 squares for 3 units"),
                 (["--team", "1,2,3", "--slots", "1,2,3"], {"subs": {1: (900,)}},
                  "3 squares for 4 units: expected 4, heroes in --team order, then their subordinate units"))
        for argv, kw, text in cases:
            with self.subTest(argv=argv, kw=kw):
                code, _, err, log = self.play_cmd("--floors", "1", *argv, **kw)
                self.assertEqual((code, self.battles(log)), (("exit", 2), []))
                self.assertNotIn("pool", [x[0] for x in log])
                self.assertIn(text, err)

    def test_bad_arguments_exit_2_before_any_runtime(self):
        floor, team, slots = self.ARGV[:2], self.ARGV[2:4], self.ARGV[4:]
        for argv in (floor + ["--team", "1,2"] + slots, floor + ["--team", "1,2,3,4"] + slots,
                     floor + ["--team", "1,2,2"] + slots, floor + ["--team", "1,x,2"] + slots,
                     floor + team, floor + slots, team + slots,
                     floor + team + ["--slots", "1,a,3"], floor + team + ["--slots", "1,2,2"],
                     self.ARGV + slots, *(["--floors", x] + team + slots for x in ("0", "13", "5-3", "a-b")),
                     self.ARGV + ["--seeds", "0"], self.ARGV + ["--seed", "5", "--seeds", "2"],
                     self.ARGV + ["--seed", "5", "--seed", "5"], self.ARGV + ["--seed", "1"],
                     self.ARGV + ["--seed", "4294967296"], self.ARGV + ["--workers", "0"],
                     self.ARGV + ["--acct", "one", "--uid", "5"]):
            with mock.patch.object(raid, "_config", side_effect=AssertionError("a runtime was started")), \
                    mock.patch.object(raid, "_account", side_effect=AssertionError("the account was read")), \
                    contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                raid.main(["play", "captures", *argv])
            self.assertEqual(e.exception.code, 2, argv)
            self.assertTrue(err.getvalue())


class Report(unittest.TestCase):
    def doc(self, floor, wins, swap=None, phase=3, floors=12):
        """A result file of floor `floor` of a made-up phase of `floors` floors, the top two under a total cut."""
        res = {"ranked": [((1, 2, 3), (4, 5, 6), (wins, -wins * 41500, 900), [])], "screen": {},
               "counts": {"screen": 9, "place": 0, "confirm": 0, "artifact": 0, "total": 9, "host_failures": 0},
               "artifacts": [((7, 3), (wins, -wins * 41500, 900))],
               "best": ((1, 2, 3), (4, 5, 6), swap, (wins, -wins * 41500, 900))}
        run = {"raid": 4, "schedule": 703, "date": "2030-01-21", "day": 21, "phase": phase, "baseline": 810,
               "cap": 960, "pool": [1, 2, 3], "funnel": raid.FUNNEL, "screen": 12, "link_screen": 1, "top": 8,
               "place_max": 1000, "final": 8,
               "phase_floors": [[n, 1000 + 10 * n, 1.2 if n > floors - 2 else 0.09 * n] for n in range(1, floors + 1)]}
        team = (1, 2, 3)
        played = {"between_pairs": {}, "twins": None, "not_placed": {"teams": 0, "best": None},
                  "coverage": {team: {"placements": 720, "screen": 12, "place": 700, "classes": []}},
                  "between": {(team, (4, 5, 6)): None}, "units": {team: list(team)}}
        return raid.floor_doc({"seeds": 5, "seed_list": [1, 2, 3, 4, 5]}, run, floor, 300 + floor, 2,
                              1000 + 10 * floor, BOARD, res, (0.4, 0.25), played)

    def run_report(self, docs, date="2030-01-21"):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            for d in docs:
                r = d["inputs"]["raid"]
                path = Path(tmp) / f"stellar-ascent-{r['date']}-p{r['phase']}-f{r['floor']:02d}.json"
                path.write_text(json.dumps(d), encoding="utf-8", newline="\n")
            out = io.StringIO()
            with mock.patch.object(raid, "_config", side_effect=AssertionError("a runtime was started")), \
                    mock.patch.object(raid, "_account", side_effect=AssertionError("the account was read")), \
                    contextlib.redirect_stdout(out):
                code = raid.main(["report", tmp, "--date", date])
        return code, out.getvalue().splitlines()

    def test_an_empty_folder_has_no_result_of_the_date(self):
        self.assertEqual(self.run_report([]), (1, ["no result of 2030-01-21"]))
        self.assertEqual(self.run_report([self.doc(1, 5)], date="2030-01-20"), (1, ["no result of 2030-01-20"]))

    def test_one_line_per_floor_of_the_phase_and_the_summary(self):
        code, lines = self.run_report([self.doc(2, 5), self.doc(3, 0), self.doc(5, 2, swap=(8, 2))])
        self.assertEqual((code, len(lines)), (0, 13))
        self.assertEqual(lines[0], "floor 1 (enemy level 1010): not searched")
        self.assertEqual(lines[1], "floor 2 (enemy level 1020): damage x1.050, searched: best [1, 2, 3] on [4, 5, 6], "
                                   "the template's artifact: 5 of 5 wins, mean winning time 41.5 s; placements "
                                   "played 700 of 720; UNVERIFIED")
        self.assertEqual(lines[2], "floor 3 (enemy level 1030): damage x1.050, searched: best [1, 2, 3] on [4, 5, 6], "
                                   "the template's artifact: 0 of 5 wins, no winning time; placements played 700 "
                                   "of 720; UNVERIFIED")
        self.assertIn("artifact 8: 2 of 5 wins, mean winning time 41.5 s; placements played 700 of 720; "
                      "UNVERIFIED", lines[4])
        self.assertEqual([x.split(": ", 1)[1] for x in lines[5:10]], ["not searched"] * 5)
        self.assertEqual(lines[10:12], ["floor 11 (enemy level 1110): not played: the level cut is total; UNVERIFIED",
                                        "floor 12 (enemy level 1120): not played: the level cut is total; UNVERIFIED"])
        self.assertEqual(lines[12], "floors with a team that wins at least one seed: 2 of 3 searched; highest: 5")

    def test_a_file_of_another_funnel_version_is_named_and_not_counted(self):
        old, other = self.doc(2, 5), self.doc(3, 5)
        for k in ("funnel", "link_screen"):
            del old["inputs"]["raid"][k]
        for k in ("coverage", "twins", "not_placed"):   # as a file from before the version
            del old["stages"]["302"][k]
        other["inputs"]["raid"]["funnel"] = raid.FUNNEL - 1
        code, lines = self.run_report([old, other, self.doc(1, 5)])
        self.assertEqual((code, len(lines)), (1, 13))
        self.assertEqual(lines[1:3], [f"floor {n}: result file of another funnel version: search it again (--redo)"
                                      for n in (2, 3)])
        self.assertEqual(lines[-1], "floors with a team that wins at least one seed: 1 of 1 searched; highest: 1")

    def test_one_file_gives_the_phases_twelve_lines(self):
        code, lines = self.run_report([self.doc(1, 0)])
        self.assertEqual((code, len(lines)), (0, 13))
        self.assertEqual(sum(x.endswith(": not searched") for x in lines), 9)
        self.assertEqual(lines[-1], "floors with a team that wins at least one seed: 0 of 1 searched; highest: none")

    def test_files_of_two_phases_stop(self):
        code, lines = self.run_report([self.doc(1, 5), self.doc(2, 5, phase=2)])
        self.assertEqual((code, lines), (1, ["the result files of 2030-01-21 are of more than one raid or phase"]))

    def test_files_of_two_phases_and_one_floor_stop(self):
        code, lines = self.run_report([self.doc(1, 5, phase=2), self.doc(1, 5, phase=3)])
        self.assertEqual((code, lines), (1, ["the result files of 2030-01-21 are of more than one raid or phase"]))

    def test_a_date_that_is_not_one_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            raid.main(["report", "folder", "--date", "21-01-2030"])
        self.assertEqual(e.exception.code, 2)


class RealData(unittest.TestCase):
    def test_floors_reads_every_unlock_condition_of_the_pack(self):
        from gamelab.paths import hotupdate_work_dir
        from tools import capture_coverage
        hot = hotupdate_work_dir(capture_coverage.main_work())
        if not (hot / "igame" / "Src" / "game_base.luae").is_file():
            self.skipTest("no hot-update pack")
        out = io.StringIO()
        with mock.patch.dict(os.environ):   # the command points GAMELAB_WORK_DIR at the hot-update folder
            os.environ.pop("GAMELAB_WORK_DIR", None)
            try:
                with contextlib.redirect_stdout(out):
                    code = raid.main(["floors"])
            except ImportError as e:
                self.skipTest(f"no host: {e}")
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "unlock conditions read: 324 of 324")
        self.assertEqual(code, 0)
        in_pack, shaped = lines[1].split("; ")
        self.assertEqual(*map(int, shaped.rsplit(": ", 1)[1].split(" of ")))
        self.assertGreater(int(in_pack.removeprefix("floors with a group in the pack: ").split(" of ")[0]), 0)
        days = lines[2].removeprefix("phase table agrees with the unlock conditions: ").removesuffix(" raid-days")
        self.assertEqual(*map(int, days.split(" of ")))


if __name__ == "__main__":
    unittest.main()
