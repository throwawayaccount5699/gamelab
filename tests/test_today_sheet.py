"""SRV-19: `tools/today_sheet.py`, `gamelab/web/today.py` and `tools.today sheet`.

Synthetic only: the logins and panel replies are plain values, the config readers of `tools.modes` are replaced by hand-made
tables, the saved teams are the made-up files of tests/test_web_modes.py, and the children of `--verify` are a function.
Every id, uid, name and time is invented."""
import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab.web import modes as saved
from gamelab.web import today as web_today
from tests.test_web_modes import HERO_A, HERO_B, hunt as hunt_file, in_full, lineup, roster_file
from tests import test_today as tt
from tools import almanac, info, modes, today, today_rows, today_sheet

DAY, HOUR = 86400, 3600
DAY0 = 20000 * DAY       # 2024-10-04 00:00 UTC
NOW = DAY0 + 5 * HOUR
LOGIN_MS = (DAY0 + HOUR) * 1000
PANEL_MS = LOGIN_MS + 60000
UID = 11111111
SEASON = 7
# group -> [(boss, reward ids) per level]; the standard-level rows by season day
REALM = {31: [(3101, [1]), (3102, [2]), (3103, [3])], 32: [(3201, [4])]}
STD = {n: (900 + n, "true") for n in range(1, 41)}
HUNT_ROWS, HUNT_WEEKS = {501: (2, 0, 0)}, {2: {1: (61, 71, 0), 2: (62, 72, 0), 3: (63, 73, 0)}}
PERIOD = {n: 1 + n % 2 for n in range(1, 40)}
FLOORS = {1: {1: (401, "true", None), 2: (402, "true", None), 3: (403, "x", 12), 4: (404, "x", 14)},
          2: {1: (411, "true", None), 2: (412, "true", None)}}
SWEEP = {}  # {schedule day: the last floor that can be swept}
OPENED = DAY0 - 9 * DAY  # day 10 of Dura's Trials on DAY0: tower 1


# Legend Trial of season 7: 4 towers, floors 1 to 3 open, floor 4 from season day 21 on (DAY0, a Friday, is season day 20)
def day_names(*days):
    return "/".join("\u5468" + "\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u65e5"[d - 1] for d in days)


CLOSED_LEGEND = {"season": SEASON, "towers": {}, "phases": [], "opened": 0, "rules": {}}
LEGEND = {"season": SEASON, "opened": DAY0 - 19 * DAY, "phases": [{"phase": 1, "open": DAY0 - 19 * DAY, "close": DAY0 + 90 * DAY, "lines": []}],
          "towers": {t: {n: (5000 + 100 * t + n, 1, "true" if n < 4 else "ed.ConditionX.EpActiveDays()>=21") for n in range(1, 5)}
                     for t in (1, 2, 3, 4)},
          "rules": {1: day_names(1, 5, 7), 2: day_names(3, 6, 7), 3: day_names(2, 5, 7), 4: day_names(4, 6, 7)}}


# Stellar Ascent: raid 9 by schedule 800, two phases of 2 days (READ IN CONFIG: the shape), floors 1 to 3 each
def raid_cond(phase):
    return "ed.ConditionX.ScheduleOpenedDays(800)<=2" if phase == 1 else "ed.ConditionX.ScheduleOpenedDays(800)<=4 and ed.ConditionX.ScheduleOpenedDays(800)>2"


NO_RAID = {"raids": {}, "schedules": {}, "std": {}, "groups": {}}
NO_LORD = {"bosses": {}, "schedules": {}, "units": {}}
# Primal Lord: boss 22 by schedule 700, which has two days before the fighting and is over after five
LORD = {"bosses": {22: {"group": 8022}, 23: {"group": 8023}}, "schedules": {700: (22, 2, 5), 701: (23, 0, 3)}, "units": {22: 901, 23: None}}
RAID = {"raids": {9: {"std": {}, "phases": {1: (0, 2), 2: (2, 2)},
                      "floors": {100 * p + n: (p, n, 6000 + 100 * p + n, raid_cond(p)) for p in (1, 2) for n in (1, 2, 3)}}},
        "schedules": {800: 9}, "std": {}, "groups": {}}


def register(work, name):
    """The key file that makes `<work>/modes/<name>` an account (gamelab.web.modes.registered). Empty: only its name is read."""
    (work / "keys").mkdir()
    (work / "keys" / f"{name}.uid").touch()


def schedule(sid, opens, closes=0):
    return NS(id=sid, openTs=opens, closeTs=closes, modifiedActiveTs=0, modifiedDebriefTs=0, spanID=0)


def a_user(done=0, season_open=DAY0 - 19 * DAY, schedules=None, lines=()):
    if schedules is None:
        schedules = [schedule(501, DAY0 - 8 * DAY), schedule(900, OPENED)]
    return NS(uid=UID, base=NS(enterSeasonTs=season_open), schedules=schedules,
              idolTower=NS(baseInfos=[NS(id=1, maxFinishedFloor=done)]),
              stages=[NS(season=SEASON, stageLineInfos=[NS(type=t, curStageID=cur, point=n) for t, cur, n in lines])],
              heroes=[], fairies=[NS(tid=8001, level=1)], jobEquips=[], epEquip=NS(jobEquips=[]), avatar=NS(gender=1, curSlotID=1, slotSets=[]),
              campTalent=NS(campTalents=[]), campPet=NS(campPets=[]), magicTalent=NS(talents=[]))


def a_panel(calendar=((DAY0, 31), (DAY0 + DAY, 32)), entries=((31, 2, ()),), ms=PANEL_MS, season=SEASON):
    return NS(bossCalendars=[NS(startTs=t, bossGroup=g) for t, g in calendar], dreamBoss=NS(seasonType=season, groups=[
        NS(bossGroup=g, level=level, recvdDamageRewardIDs=list(got)) for g, level, got in entries])), ms, "f"


def a_tower(done, ms=PANEL_MS):
    return NS(trialBaseInfos=[NS(id=1, maxFinishedFloor=done)]), ms, "f"


def readers(std=None, legend=None, raids=None, lords=None):
    """The three config readers of `tools.modes`, replaced."""
    stack = contextlib.ExitStack()
    for name, value in (("read_dream_config", lambda lua, group, season: (REALM.get(group), STD if std is None else std)),
                        ("read_hunt_config", lambda lua: (HUNT_ROWS, HUNT_WEEKS)),
                        ("read_idol_config", lambda lua: (PERIOD, FLOORS, [900]))):
        stack.enter_context(mock.patch.object(modes, name, value))
    stack.enter_context(mock.patch.object(today_sheet, "read_sweep", lambda lua: SWEEP))
    stack.enter_context(mock.patch.object(today_sheet.raid, "read_raid_config", lambda lua: raids or NO_RAID))
    stack.enter_context(mock.patch.object(today, "_others", lambda got, user, now, days: None))
    stack.enter_context(mock.patch.object(today_sheet, "read_lines", lambda lua, season: ({"lines": []}, [])))
    stack.enter_context(mock.patch.object(today_sheet, "read_lord", lambda lua: lords or NO_LORD))
    stack.enter_context(mock.patch.object(today_sheet, "read_legend", lambda lua: CLOSED_LEGEND if legend is None else legend))
    return stack


def day(n=0):
    return modes.datetime.date(2024, 10, 4 + n)


class Realm(unittest.TestCase):
    def row(self, reply=None, user=None, date=None, std=None):
        with readers(std):
            return today_sheet.realm(reply or a_panel(), None, user or a_user(), date or day())

    def refused(self, step, **kw):
        row = self.row(**kw)
        self.assertEqual((row["mode"], row["step"], "boss" in row, "closed" in row), ("dream-realm", step, False, False))
        return row["why"]

    def test_the_ids_of_a_day(self):
        self.assertEqual(self.row(), {"mode": "dream-realm", "date": "2024-10-04", "boss": 3102, "std_level": 920, "level": 2,
                                      "levels": 3, "group": 31, "note": "", "source_ms": PANEL_MS, "next": {"boss": 3103, "std_level": 920, "level": 3}})

    def test_the_level_above_is_next_unless_the_level_is_the_last(self):
        self.assertIsNone(self.row(a_panel(entries=((31, 3, ()),)))["next"])
        self.assertIsNone(self.row(a_panel(calendar=((DAY0, 32),)))["next"])  # one level only
        row = self.row(a_panel(entries=()))  # the server names no level of this boss: level 1, and 2 after it
        self.assertEqual((row["level"], row["next"]["level"], row["next"]["boss"]), (1, 2, 3102))
        self.assertIn(", then level 2: boss 3102", today_sheet.row_line({**row, "team": None, "none": ("unsaved", "x")}))

    def test_every_reward_received_is_the_next_level(self):
        self.assertEqual(self.row(a_panel(entries=((31, 2, (2,)),)))["boss"], 3103)

    def test_no_panel_reply(self):
        with readers():
            row = today_sheet.realm(None, None, a_user(), day())
        self.assertEqual((row["step"], row["why"]), ("panel", "no Dream Realm panel reply in the folders read"))

    def test_past_the_calendar_is_the_cycle_and_says_so(self):
        row = self.row(date=day(2))
        self.assertEqual((row["group"], row["note"]), (31, "ASSUMED: cycle"))

    def test_before_the_calendars_first_entry(self):
        self.assertIn("before the first calendar entry", self.refused("calendar", date=modes.datetime.date(2024, 10, 3)))

    def test_no_season_open_time_in_the_login(self):
        self.assertIn("no season open time", self.refused("season", user=a_user(season_open=0)))

    def test_no_season_in_the_reply(self):
        self.assertIn("names no season", self.refused("season", reply=a_panel(season=0)))

    def test_a_standard_level_that_is_not_displayed(self):
        self.assertIn("is not 'true'", self.refused("standard", std={**STD, 20: (920, "false")}))

    def test_a_group_the_config_lacks_and_a_level_outside_it(self):
        self.refused("config", reply=a_panel(calendar=((DAY0, 99),)))
        self.refused("level", reply=a_panel(entries=((31, 9, ()),)))


class Dura(unittest.TestCase):
    def row(self, reply=None, user=None, when=NOW):
        with readers():
            return today_sheet.dura(user or a_user(), reply, None, when, LOGIN_MS)

    def test_the_open_floors_above_the_finished_one(self):
        row = self.row(when=NOW + 2 * DAY)  # day 12: floor 3 opens
        self.assertEqual({k: row[k] for k in ("date", "tower", "day", "done", "cap", "floors", "next_unlock", "source_ms")},
                         {"date": "2024-10-06", "tower": 1, "day": 12, "done": 0, "cap": 3,
                          "floors": [[1, 401], [2, 402], [3, 403]], "next_unlock": None, "source_ms": LOGIN_MS})

    def test_at_its_cap_no_floor_and_the_date_of_the_next(self):
        row = self.row(user=a_user(done=2))
        self.assertEqual((row["floors"], row["next_unlock"], "why" in row), ([], "2024-10-06", False))
        self.assertIn("no open floor above 2 until 2024-10-06", today_sheet.row_line({**row, "team": None, "none": None, "teams": []}))

    def test_a_tower_with_no_later_floor(self):
        row = self.row(user=a_user(done=4), when=NOW + 4 * DAY)
        self.assertEqual((row["floors"], row["next_unlock"]), ([], None))

    def test_the_progress_is_the_newer_of_login_and_panel_and_at_equal_times_the_higher(self):
        for ms, done, source in ((PANEL_MS, 1, PANEL_MS), (LOGIN_MS - 1, 0, LOGIN_MS), (LOGIN_MS, 1, LOGIN_MS)):
            row = self.row(a_tower(1, ms))
            self.assertEqual((row["done"], row["source_ms"]), (done, source), ms)

    def test_the_floors_to_sweep_are_no_targets(self):
        """The day is 12, floors 1 to 3 are open; per (finished floor, limit) the swept floors and the targets."""
        for done, limit, sweep, floors in ((0, 2, [1, 2], [3]), (1, 2, [2, 2], [3]),  # finished below the limit
                                           (2, 2, None, [3]), (3, 2, None, []), (0, 0, None, [1, 2, 3]),  # at it, above it, none
                                           (0, 3, [1, 3], []), (0, 9, [1, 9], []), (3, 9, [4, 9], [])):  # at the cap, above it
            with mock.patch.dict(SWEEP, {12: limit}):
                row = self.row(user=a_user(done=done), when=NOW + 2 * DAY)
            self.assertEqual((row["sweep"], [n for n, _g in row["floors"]]), (sweep, floors), (done, limit))
            self.assertEqual(today_sheet.row_key(row)[-2:], (done + 1, 3) if done < 3 else (0, 0), (done, limit))

    def test_a_day_without_a_sweep_row(self):
        with mock.patch.dict(SWEEP, {11: 2, 13: 2}):
            row = self.row(when=NOW + 2 * DAY)
        self.assertEqual((row["sweep"], len(row["floors"])), (None, 3))

    def test_the_line_names_the_sweep(self):
        def line(done, limit, when=NOW + 2 * DAY):
            with mock.patch.dict(SWEEP, {n: limit for n in range(1, 40)}):
                row = self.row(user=a_user(done=done), when=when)
            return today_sheet.row_line({**row, "team": None, "none": ("unsaved", "no saved team"), "teams": []}).split("Trials: ")[1]
        self.assertTrue(line(0, 2).startswith("tower 1, sweep floors 1 to 2 in the game, no battle needed, then floor 3"))
        self.assertTrue(line(1, 2).startswith("tower 1, sweep floor 2 in the game, no battle needed, then floor 3"))
        self.assertNotIn("sweep", line(2, 2))
        self.assertEqual(line(0, 2, NOW), "tower 1, sweep floors 1 to 2 in the game, no battle needed: no open floor above 2 until 2024-10-06")

    def test_no_open_schedule_is_closed(self):
        row = self.row(user=a_user(schedules=[schedule(900, OPENED, NOW)]))
        self.assertEqual((row["step"], row["closed"]), ("closed", True))

    def test_a_day_without_a_tower(self):
        row = self.row(user=a_user(schedules=[schedule(900, DAY0 - 99 * DAY)]))
        self.assertEqual((row["step"], "closed" in row), ("tower", False))


class Legend(unittest.TestCase):
    def user(self, levels=((1, 1), (2, 0), (3, 2), (4, 3)), opened=(), season=SEASON):
        user = a_user()
        user.tower = NS(towers=[NS(typ=t, level=n) for t, n in levels], openTypes=list(opened), seasonType=season)
        return user

    def reply(self, levels, opened=(), ms=PANEL_MS, season=SEASON):
        return NS(seasonType=season, towerEntries=[NS(tower=NS(typ=t, level=n), isOpen=t in opened) for t, n in levels]), ms, "f"

    def rows(self, user=None, reply=None, when=NOW, tables=LEGEND, login_ms=LOGIN_MS - DAY * 1000, stated=()):
        return today_sheet.legend(user or self.user(), reply, tables, when, login_ms, stated)

    def test_the_weekdays_of_a_text(self):
        self.assertEqual(today_sheet.weekdays(day_names(1, 5, 7)), {1, 5, 7})
        self.assertEqual(today_sheet.weekdays("\u5468\u5929"), {7})
        for text in ("", None, "every day", day_names(1) + "/x", day_names(1) + day_names(2)):
            with self.assertRaises(ValueError):
                today_sheet.weekdays(text)

    def test_a_text_without_weekdays_is_a_reason_and_never_open_by_guess(self):
        tables = {**LEGEND, "rules": {**LEGEND["rules"], 2: "soon"}}
        rows = self.rows(tables=tables)
        self.assertEqual([(r.get("tower"), r.get("step")) for r in rows], [(1, None), (None, "days"), (3, None)])
        del tables["rules"][4]
        self.assertEqual([r.get("step") for r in self.rows(tables=tables)].count("days"), 2)
        self.assertEqual([r.get("tower") for r in self.rows(self.user(opened=(2,)), tables=tables, login_ms=LOGIN_MS)], [2])  # the server says

    def test_a_weekday_has_its_towers_and_sunday_all_four(self):
        for n, want in ((0, [1, 3]), (1, [2, 4]), (2, [1, 2, 3, 4]), (3, [1]), (4, [3]), (5, [2]), (6, [4])):
            for at in (DAY0 + n * DAY, DAY0 + (n + 1) * DAY - 60):  # 00:00 and 23:59 UTC
                rows = self.rows(when=at)
                self.assertEqual([r["tower"] for r in rows], want, n)
                self.assertEqual({r["date"] for r in rows}, {day(n).isoformat()})

    def test_the_servers_flag_of_that_day_decides(self):
        self.assertEqual([(r["tower"], r["by"]) for r in self.rows(self.user(opened=(4,)), login_ms=LOGIN_MS)], [(4, "server")])
        reply = self.reply(((1, 2), (2, 0)), opened=(1, 2))
        self.assertEqual([r["tower"] for r in self.rows(self.user(opened=(4,)), reply, login_ms=LOGIN_MS)], [1, 2])  # the newer of the two
        self.assertEqual([r["by"] for r in self.rows(self.user(opened=(4,)), reply, when=NOW + DAY)], ["weekday"] * 2)

    def test_the_floors_of_a_day_are_those_of_its_season_day(self):
        now, later = self.rows()[0], self.rows(when=DAY0 + 2 * DAY)[0]
        self.assertEqual((now["done"], now["cap"], now["floors"]), (1, 3, [[2, 5102], [3, 5103]]))
        self.assertEqual((later["cap"], later["floors"][-1]), (4, [4, 5104]))

    def test_at_the_cap_there_is_no_floor(self):
        row = self.rows(self.user(((1, 3), (3, 0))))[0]
        self.assertEqual((row["floors"], row["group"]), ([], 5103))
        self.assertIn("tower 1: no open floor above 3 yet", today_sheet.row_line({**row, "team": None, "none": None, "teams": []}))
        self.assertEqual(today_sheet.row_key(row), (SEASON, 1, 3, 3, 0, 0))

    def test_no_phase_an_unknown_unlock_text_and_a_config_that_is_not_read(self):
        self.assertEqual({r["step"] for r in self.rows(tables={**LEGEND, "phases": []})}, {"tower"})
        odd = {**LEGEND, "towers": {1: {1: (1, 1, "true"), 2: (2, 1, "Moon()")}}}
        self.assertIn("unknown TowerFloor UnlockCondition", self.rows(tables=odd)[0]["why"])
        row, = self.rows(tables=ValueError("not LimitHeroRaces"))
        self.assertEqual((row["step"], "closed" in row), ("config", False))
        row, = self.rows(tables=CLOSED_LEGEND)
        self.assertTrue(row["closed"])

    def test_the_newest_of_login_panel_and_stated_floor_wins_and_at_equal_times_the_higher(self):
        old, mid, new = 1000, 2000, 3000
        for login, panel, stated, want in (((new, 1), (mid, 2), (old, 3), (1, "login")), ((old, 1), (new, 2), (mid, 3), (2, "panel")),
                                           ((old, 1), (mid, 2), (new, 3), (3, "stated")), ((new, 1), (new, 2), (new, 0), (2, "panel")),
                                           ((new, 1), (new, 0), (new, 3), (3, "stated"))):
            row = self.rows(self.user(((1, login[1]),)), self.reply(((1, panel[1]),), ms=panel[0]), login_ms=login[0], stated={"legend-1": (*stated, SEASON)})[0]
            self.assertEqual((row["done"], row["source"], row["unit"]), (*want, "legend-1"))

    def test_a_login_of_another_season_counts_as_none(self):
        user = self.user(((1, 90),), opened=(4,), season=1)
        self.assertEqual({r["step"] for r in self.rows(user, login_ms=LOGIN_MS)}, {"progress"})
        self.assertEqual(self.rows(user, self.reply(((1, 90),), season=1), stated={"legend-1": (5, 2, SEASON)})[0]["done"], 2)

    def test_a_stated_floor_of_another_season_or_from_before_the_login_is_not_used(self):
        other = self.user(((1, 90),), opened=(1,), season=1)
        self.assertEqual(self.rows(other, login_ms=LOGIN_MS, stated={"legend-1": (LOGIN_MS + 1, 2, 1)})[0]["step"], "progress")
        unlisted = self.user(((3, 2),), opened=(1,))  # the login is of this season and does not list tower 1
        self.assertEqual(self.rows(unlisted, login_ms=LOGIN_MS, stated={"legend-1": (LOGIN_MS - 1, 2, SEASON)})[0]["step"], "progress")
        self.assertEqual(self.rows(unlisted, login_ms=LOGIN_MS, stated={"legend-1": (LOGIN_MS + 1, 2, SEASON)})[0]["done"], 2)

    def test_the_units_hold_every_tower_open_or_not(self):
        with readers(legend=LEGEND):
            got = today_sheet.units(NS(cfg=None), (LOGIN_MS, self.user()), {"dura": None}, NOW, {"dura-1": (PANEL_MS, 1, OPENED), "dura-2": (PANEL_MS, 1, OPENED - DAY)})
        self.assertEqual({k: (v["done"], v["cap"], v["source"]) for k, v in got.items()},
                         {"legend-1": (1, 3, "login"), "legend-2": (0, 3, "login"), "legend-3": (2, 3, "login"), "legend-4": (3, 3, "login"),
                          "dura-1": (1, 2, "stated"), "dura-2": (0, 2, "login")})


class Ascent(unittest.TestCase):
    USER = a_user(schedules=[schedule(800, DAY0 - 2 * DAY, DAY0 + 2 * DAY)])

    def rows(self, n=0, reply=None, stated=(), user=None, cfg=RAID, when=None):
        return today_sheet.ascent(user or self.USER, reply, cfg, modes.day_ts(day(n)) if when is None else when, stated)

    def reply(self, floor, number=9, ms=PANEL_MS):
        return NS(towerRaid=NS(id=number, finishedFloor=floor)), ms, "f"

    def test_the_floors_of_the_open_phase(self):
        row, = self.rows()
        self.assertEqual({k: row[k] for k in ("mode", "unit", "raid", "phase", "day", "done", "source", "cap", "floors", "closes")},
                         {"mode": "stellar-ascent", "unit": "ascent-9-2", "raid": 9, "phase": 2, "day": 3, "done": 0, "source": "", "cap": 3,
                          "floors": [[1, 6201], [2, 6202], [3, 6203]], "closes": DAY0 + 2 * DAY})

    def test_its_unit_can_be_stated(self):
        counters = {"rows": [], **dict.fromkeys(("now", "clock", "clock_behind", "newest_login", "newest_state", "next_daily", "next_weekly"), 1)}
        doc = today_sheet.sheet_doc("one", self.rows(), counters, {}, 1, {})
        self.assertEqual(doc["units"]["ascent-9-2"], {"unit": "ascent-9-2", "season": 9, "done": 0, "cap": 3, "source": "", "source_ms": 0})

    def test_no_open_raid_is_no_row(self):
        self.assertEqual(self.rows(2), [])  # it closes at 00:00 of that day
        self.assertEqual(self.rows(user=a_user()), [])
        self.assertEqual(self.rows(cfg=NO_RAID), [])

    def test_it_is_judged_at_the_time_and_not_at_midnight(self):
        noon = DAY0 + DAY // 2
        user = a_user(schedules=[schedule(800, noon - 2 * DAY, noon)])
        self.assertEqual([len(self.rows(user=user, when=t)) for t in (noon - 2 * DAY - 1, noon - 2 * DAY, noon - 1, noon)], [0, 1, 1, 0])
        row, = self.rows(user=user, when=noon - 1)
        self.assertEqual((row["day"], row["phase"], row["closes"]), (3, 2, noon))

    def test_a_config_that_cannot_be_read_is_a_row(self):
        for rows, mode in ((self.rows(cfg=ValueError("odd table")), "stellar-ascent"), (today_sheet.lord(a_user(), ValueError("odd table"), NOW), "primal-lord"),
                           (today_sheet.lines(a_user(), ValueError("odd table"), SEASON, NOW), "stage-line")):
            self.assertEqual([(r["mode"], r["step"], r["why"]) for r in rows], [(mode, "config", "odd table")])

    def test_a_day_that_is_not_read_says_why(self):
        row, = self.rows(user=a_user(schedules=[schedule(800, DAY0 - 9 * DAY)]))
        self.assertEqual((row["step"], "closed" in row), ("raid", False))
        self.assertIn("no floor of raid 9 is open", row["why"])

    def test_the_progress_of_the_panel_and_of_the_maintainer(self):
        for reply, stated, want in ((self.reply(201), (), (1, "panel")), (self.reply(103), (), (0, "panel")), (self.reply(0), (), (0, "panel")),
                                    (self.reply(203, number=8), (), (0, "")), (self.reply(201), {"ascent-9-2": (PANEL_MS + 1, 2, 9)}, (2, "stated")),
                                    (None, {"ascent-9-1": (PANEL_MS, 2)}, (0, "")), (self.reply(203), (), (3, "panel"))):
            row, = self.rows(reply=reply, stated=stated)
            self.assertEqual((row["done"], row["source"]), want)
            self.assertEqual([f for f, _g in row["floors"]], list(range(want[0] + 1, 4)))

    def test_the_key_the_command_prints(self):
        text = ("Stellar Ascent 2024-10-04: schedule 800 (raid 9) opened 2024-10-02 00:00 UTC, closes 2024-10-06 00:00 UTC, day 3, phase 2\n"
                "  standard level 5: x\n  floor 1 (enemy level 9): y\n  floor 2 (enemy level 9): y\n  floor 3 (enemy level 9): y\n")
        self.assertEqual(today_sheet.shown_key("stellar-ascent", text), today_sheet.row_key(self.rows()[0]))


class Lord(unittest.TestCase):
    def rows(self, *schedules, when=NOW):
        return today_sheet.lord(a_user(schedules=list(schedules)), LORD, when, LOGIN_MS)

    def test_the_open_boss_with_its_last_day(self):
        row, = self.rows(schedule(700, DAY0 - 3 * DAY, 0))
        self.assertEqual(row, {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "group": 8022, "schedule": 700,
                               "closes": DAY0 + 2 * DAY, "source_ms": LOGIN_MS})

    def test_closed_is_no_row(self):
        for opened in (DAY0 - DAY, DAY0 - 5 * DAY):  # before the fighting days and after them
            self.assertEqual(self.rows(schedule(700, opened, 0)), [])
        self.assertEqual(self.rows(), [])

    def test_two_open_bosses_say_why(self):
        row, = self.rows(schedule(700, DAY0 - 3 * DAY, 0), schedule(701, DAY0 - DAY, 0))
        self.assertEqual((row["step"], "closed" in row), ("boss", False))

    def test_the_key_the_command_prints(self):
        text = ("Primal Lord: boss 22 (server boss, season 7), group 8022, attribute rule 1, ultimates auto\n"
                "  window: 2024-10-03 00:00 to 2024-10-06 00:00 UTC (schedule 700), day 2 of 3 at 2024-10-04 00:00 UTC\n")
        row, = self.rows(schedule(700, DAY0 - 3 * DAY, 0))
        self.assertEqual(today_sheet.shown_key("primal-lord", text), today_sheet.row_key(row))


def a_line(line, first, last, category=1, phases=(), caps=None, kind="regular AFK"):
    return {"line": line, "first": first, "last": last, "category": category, "phases": list(phases), "caps": caps or {}, "kind": kind}


# season 7: a regular line that phase 2 opens to its stage 6, one with no cap, and two lines of a phase
LINES = {"lines": [a_line(2, 11, 19, caps={1: 13, 2: 16}), a_line(3, 21, 24, kind="regular Phantimal"),
                   a_line(4, 31, 39, 2, (1,), kind="Season Apex"), a_line(5, 41, 49, 2, (2,), kind="Season Apex")]}, [{"phase": 2, "open": DAY0 - DAY, "close": DAY0 + 90 * DAY, "lines": []}]


class Lines(unittest.TestCase):
    def rows(self, *lines, stated=()):
        return today_sheet.lines(a_user(lines=lines), LINES, SEASON, NOW, LOGIN_MS, stated)

    def test_the_lines_in_progress(self):
        a, b = self.rows((2, 13, 2), (3, 24, 3), (4, 35, 4), (5, 41, 0))
        self.assertEqual({k: a[k] for k in ("mode", "unit", "season", "line", "kind", "first", "done", "cap", "source", "source_ms")},
                         {"mode": "stage-line", "unit": "line-2", "season": SEASON, "line": 2, "kind": "AFK", "first": 11, "done": 2,
                          "cap": 6, "source": "login", "source_ms": LOGIN_MS})
        self.assertEqual((b["unit"], b["done"], b["cap"]), ("line-3", 3, 4))
        self.assertEqual([r["line"] for r in self.rows((2, 11, 0), (3, 24, 3), (5, 43, 2))], [3, 5])  # what was not started is no target

    def test_the_key_of_a_line(self):
        self.assertEqual([today_sheet.row_key(r) for r in self.rows((2, 13, 2))], [(2, 11, 2, 6), None])  # the second line says why it has none

    def test_a_line_at_its_end(self):
        row, _ = self.rows((2, 17, 6), (3, 24, 3))
        self.assertEqual((row["done"], row["cap"]), (6, 6))

    def test_a_line_the_login_does_not_list_says_so(self):
        known, missing = self.rows((2, 13, 2))
        self.assertEqual((known["line"], missing["step"], missing["kind"]), (2, "line", "Phantimal"))

    def test_a_stated_stage(self):
        for ms, season, want in ((LOGIN_MS + 1, SEASON, (4, "stated")), (LOGIN_MS - 1, SEASON, (2, "login")), (LOGIN_MS + 1, 6, (2, "login"))):
            row, _ = self.rows((2, 13, 2), (3, 24, 3), stated={"line-2": (ms, 4, season)})
            self.assertEqual((row["done"], row["source"]), want)


class Others(unittest.TestCase):
    NAMES = {1: ("Maze", "Test Maze"), 2: ("WzArena", "Test Arena"), 3: ("Shop", "Test Shop (store)"), 4: ("BossRace", "Dream Hunt"), 5: ("Maze", "Closed Maze")}

    def of(self, *entries, newer=None, lines=(), **kw):
        asked = []
        got = today_sheet.others(a_user(schedules=[schedule(*e) for e in entries]), self.NAMES, lambda: asked.append(1) or newer or {}, NOW, lines, **kw)
        return got, len(asked)

    def test_each_open_mode_is_named_once_with_its_reason(self):
        got, asked = self.of((2, DAY0, 0), (1, DAY0, DAY0 + 9 * DAY), (3, DAY0, 0), (4, DAY0, 0), (5, DAY0 - DAY, DAY0), lines=[("Season Apex stages", "start")])
        self.assertEqual(got, {"quiet": 1, "rows": [
            {"name": "Test Maze", "opens": 0, "closes": DAY0 + 9 * DAY, "why": "none"}, {"name": "Test Arena", "opens": 0, "closes": 0, "why": "people"},
            {"name": "Season Apex stages", "opens": 0, "closes": 0, "why": "start"}, {"name": "Arena", "opens": 0, "closes": 0, "why": "people"},
            {"name": "Union Campaign", "opens": 0, "closes": 0, "why": "unsure"}]})
        self.assertEqual(asked, 0)  # no other pack is read when this one knows every entry

    def test_an_event_this_pack_does_not_know(self):
        entries = ((1, DAY0, 0), (77, DAY0, DAY0 + DAY), (78, DAY0, DAY0 + 2 * DAY), (79, DAY0, DAY0 + 2 * DAY))
        got, asked = self.of(*entries, newer={77: ("AcademyWorld", "New War"), 78: ("Mall", "New Offer"), 1: ("Maze", "Other Name")})
        self.assertEqual((asked, got["quiet"]), (1, 1))
        self.assertEqual([(r["name"], r["why"]) for r in got["rows"][:3]], [("New War", "people"), ("", "new"), ("Test Maze", "none")])

    def test_the_newest_pack_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(today_sheet.newer_names(tmp), {})
            for name, at in (("old", 1000), ("new", 2000)):
                folder = Path(tmp) / "packscope" / name / "igame"
                (folder / "Config").mkdir(parents=True)
                (folder / "Config" / "Schedule.luae").touch()
                (folder / "manifest.json").touch()
                os.utime(folder / "manifest.json", (at, at))
            seen = []

            def run(argv, env):
                seen.append(Path(env["GAMELAB_WORK_DIR"]).name)
                return 0, '[[77, ["Maze", "New Maze"]]]\n'
            self.assertEqual(today_sheet.newer_names(tmp, run), {77: ("Maze", "New Maze")})
            self.assertEqual(seen, ["new"])
            for reply in ((3, ""), (0, "{"), (0, "[3]")):
                self.assertEqual(today_sheet.newer_names(tmp, lambda argv, env, reply=reply: reply), {})

    def test_the_lines_that_have_no_card(self):
        idle, past, unknown = ("Season Apex stages", "start"), ("Season Apex stages", "past"), ("Stage line 77", "line")
        for lines, want in ((((5, 41, 0),), [idle]), ((), [idle]), (((5, 43, 2),), []), (((4, 35, 4), (5, 43, 2)), [past]),
                            (((4, 31, 0), (5, 43, 2), (77, 9, 1)), [unknown])):
            self.assertEqual(today_sheet.line_notes(a_user(lines=lines), LINES, SEASON, NOW), want)
        self.assertEqual(today_sheet.line_notes(a_user(), ValueError("odd table"), SEASON, NOW), [])

    def test_what_opens_later_is_named_with_its_time(self):
        later, night = DAY0 + DAY - 60, DAY0 + DAY
        entries = ((1, later, 0), (3, later, 0), (4, night, 0), (2, night, 0))
        got = lambda **kw: [(r["name"], r["opens"], r["why"]) for r in self.of(*entries, **kw)[0]["rows"][:-2]]
        self.assertEqual(got(), [("Test Maze", later, "none")])
        self.assertEqual(got(days=2), [("Test Maze", later, "none"), ("Test Arena", night, "people")])  # Dream Hunt has a row from 00:00 on
        self.assertEqual(got(days=2, starts={4: night + 60})[-1], ("Dream Hunt", night + 60, "card"))
        self.assertEqual(self.of(*entries)[0]["quiet"], 0)

    def test_a_mode_with_results_but_without_a_card(self):
        got = today_sheet.others(a_user(schedules=[schedule(8, DAY0, 0)]), {8: ("GRaid", "Test Drills")}, dict, NOW)
        self.assertEqual((got["rows"][0]["name"], got["rows"][0]["why"]), ("Test Drills", "modes"))

    def test_one_config_that_cannot_be_read_costs_its_own_row_only(self):
        replies = dict.fromkeys(("dream-realm", "dura"))
        for module, name, mode in ((today_sheet.raid, "read_raid_config", "stellar-ascent"), (today_sheet, "read_lord", "primal-lord"), (today_sheet, "read_lines", "stage-line")):
            with readers(), mock.patch.object(module, name, mock.Mock(side_effect=ValueError("odd table"))):
                rows = today_sheet.targets(NS(cfg=None), (LOGIN_MS, a_user()), replies, NOW, 1)
            self.assertEqual([r["mode"] for r in rows if r.get("why") == "odd table"], [mode])
            self.assertGreater(len(rows), 3)

    def test_what_starts_battles_is_not_left_out(self):
        self.assertFalse({"MiniStory", "GuildVault", today_sheet.TRIAL} & today_sheet.QUIET)

    def test_a_page_of_quests_with_trial_stages(self):
        tables = {"Schedule": {1: {"ParamID": 5, "Name": "a"}, 2: {"ParamID": 6, "Name": "b"}, 3: {"ParamID": 5, "Name": "c"},
                               4: {"ParamID": None, "Name": "d"}}, "MilestoneQuestHeroTrial": {5: {}}, "MilestoneQuestHeroTrialQuest": {9: {"ScheduleID": 4}}}
        with (mock.patch.object(almanac, "read_tables", lambda cfg, spec, lacking: tables), mock.patch.object(almanac, "_english", lambda: str),
              mock.patch.object(today_sheet.info, "schedule_types", lambda cfg, pool: {1: "QuestManager", 2: "QuestManager", 3: "Shop", 4: "QuestManager"})):
            self.assertEqual([k for k, _name in today_sheet.schedule_names(None, None).values()], [today_sheet.TRIAL, "QuestManager", "Shop", today_sheet.TRIAL])

    def test_when_the_battles_of_a_mode_start(self):
        user = a_user(schedules=[schedule(501, DAY0), schedule(700, DAY0), schedule(1, DAY0)])
        with readers(lords=LORD), mock.patch.dict(HUNT_ROWS, {501: (2, 5, 10)}):
            self.assertEqual(today_sheet.battle_starts(None, user), {501: DAY0 + 5 * DAY, 700: DAY0 + 2 * DAY})


class Hunt(unittest.TestCase):
    def row(self, *schedules, when=NOW):
        with readers():
            return today_sheet.hunt(a_user(schedules=list(schedules)), None, when, LOGIN_MS)

    def test_the_week(self):
        row = self.row(schedule(501, DAY0 - 8 * DAY))
        self.assertEqual({k: row[k] for k in ("group", "std_level", "schedule", "span", "week", "weeks", "source_ms")},
                         {"group": 62, "std_level": 72, "schedule": 501, "span": 2, "week": 2, "weeks": 3,
                          "source_ms": LOGIN_MS})

    def test_no_open_schedule_is_closed(self):
        for schedules in ((), (schedule(501, NOW + 1),), (schedule(501, DAY0, NOW),)):
            row = self.row(*schedules)
            self.assertEqual((row["step"], row["closed"], "group" in row), ("closed", True, False))

    def test_the_debrief_is_closed_and_before_the_start_day_the_line_says_when_it_opens(self):
        opened = DAY0 - 8 * DAY
        with mock.patch.dict(HUNT_ROWS, {501: (2, 5, 10)}):  # active from day 5, debrief from day 10
            entry = schedule(501, opened, opened + 13 * DAY)
            for when, why in ((opened + 5 * DAY - 1, f"Dream Hunt opens on {day(-3)}"),
                              (opened + 10 * DAY, "Dream Hunt is over: it is in its debrief days")):
                row = self.row(entry, when=when)
                self.assertEqual((row.get("closed"), row.get("why"), "group" in row), (True, why, False))
                self.assertIn(why, today_sheet.row_line({**row, "team": None, "none": None}))
            for when in (opened + 5 * DAY, opened + 10 * DAY - 1):
                self.assertEqual(self.row(entry, when=when)["week"], 1)

    def test_a_week_past_the_last_is_a_gap_and_not_closed(self):
        row = self.row(schedule(501, DAY0 - 30 * DAY))
        self.assertEqual((row["step"], "closed" in row), ("week", False))


class Join(unittest.TestCase):
    REALM_ROW = {"mode": "dream-realm", "date": "2024-10-04", "boss": 3102, "std_level": 920}
    HUNT_ROW = {"mode": "dream-hunt", "date": "2024-10-04", "group": 62, "std_level": 72}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "modes"
        (self.root / "one").mkdir(parents=True)
        register(self.root.parent, "one")

    def put(self, name, doc):
        text = doc if isinstance(doc, str) else json.dumps(doc)
        (self.root / "one" / name).write_text(text, encoding="utf-8", newline="\n")

    def join(self, row, now=NOW):
        return web_today.join([row], saved.read_all(self.root, "one"), saved.read_roster(self.root, "one"), now)[0]

    def test_no_saved_file(self):
        for row in (self.REALM_ROW, self.HUNT_ROW):
            got = self.join(row)
            self.assertEqual((got["team"], got["none"]), (None, ("unsaved", "no saved team")))

    def test_two_files_for_one_boss_give_the_read_models_best(self):
        self.put("a.json", lineup("dream-realm", 3102, 5e9, std=920))
        self.put("b.json", lineup("dream-realm", 3102, 6e9, std=920, slots=(2, 7, 8)))
        got = self.join(self.REALM_ROW)
        self.assertEqual((got["team"]["name"], got["none"], got["team"]["fields"][0]["slots"]), ("b", None, [2, 7, 8]))
        self.assertIn("2 billion damage", got["team"]["text"])

    def test_the_same_boss_at_another_standard_level_is_not_joined_and_is_named(self):
        self.put("a.json", lineup("dream-realm", 3102, 5e9, std=919))
        self.put("other.json", lineup("dream-realm", 3101, 5e9, std=918))
        got = self.join(self.REALM_ROW)
        self.assertEqual((got["team"], got["none"]), (None, ("level", "saved at another standard level only (1)")))

    def test_the_week_of_dream_hunt(self):
        self.put("old.json", hunt_file(group=61, std=71))
        self.assertEqual(self.join(self.HUNT_ROW)["none"][0], "unsaved")
        self.put("h.json", hunt_file(group=62, std=72))
        self.assertEqual(self.join(self.HUNT_ROW)["team"]["name"], "h")

    def test_an_expired_hire_or_a_missing_hero_is_not_joined(self):
        self.put("a.json", lineup("dream-realm", 3102, 5e9, std=920))
        self.put("f.json", lineup("dura", 401, 5e9))
        floors = {"mode": "dura", "date": "2024-10-04", "floors": [[1, 401]]}
        roster_file(self.root, "one", [HERO_A], {HERO_B: NOW - 31 * DAY})
        for row in (self.REALM_ROW, floors):
            got = self.join(row)
            self.assertEqual((got["team"], got["none"][0]), (None, "expired"))
        roster_file(self.root, "one", [HERO_A], {HERO_B: NOW - 29 * DAY})
        self.assertEqual(self.join(self.REALM_ROW)["team"]["name"], "a")
        roster_file(self.root, "one", [HERO_A])
        self.assertEqual([self.join(row)["none"][0] for row in (self.REALM_ROW, floors)], ["missing"] * 2)

    def test_a_hire_that_ends_before_tomorrow_is_not_joined_to_tomorrows_row(self):
        self.put("a.json", lineup("dream-realm", 3102, 5e9, std=920))
        self.put("f.json", lineup("dura", 401, 5e9))
        roster_file(self.root, "one", [HERO_A], {HERO_B: DAY0 + 20 * HOUR - 30 * DAY})  # ends today at 20:00
        floors = {"mode": "dura", "floors": [[1, 401]]}
        rows = [{**row, "date": f"2024-10-0{d}"} for row in (self.REALM_ROW, floors) for d in (4, 5)]
        got = web_today.join(rows, saved.read_all(self.root, "one"), saved.read_roster(self.root, "one"), NOW)
        self.assertEqual([(r["team"] and r["team"]["name"], r["none"] and r["none"][0]) for r in got],
                         [("a", None), (None, "expired"), ("f", None), (None, "expired")])

    def test_a_floor_counts_from_one_won_battle(self):
        self.put("f1.json", lineup("dura", 401, 5e9, wins=0))
        row = {"mode": "dura", "date": "2024-10-04", "floors": [[1, 401]]}
        got = self.join(row)
        self.assertEqual((got["team"], got["none"]),
                         (None, ("nowin", "no winning team yet (closest try: won 0 of 3 test battles, f1)")))
        self.put("f2.json", lineup("dura", 401, 4e9, wins=1))
        self.assertEqual(self.join(row)["team"]["text"], "won 1 of 3 test battles")
        roster_file(self.root, "one", [HERO_A])  # a winning team that cannot be played is told as such
        self.assertEqual(self.join(row)["none"][0], "missing")
        self.put("r.json", lineup("dream-realm", 3102, 5e9, std=920, wins=0))  # damage is the score there
        roster_file(self.root, "one", [HERO_A, HERO_B])
        self.assertEqual(self.join(self.REALM_ROW)["team"]["name"], "r")

    def test_a_dream_hunt_team_counts_from_one_beaten_boss(self):
        self.put("zero.json", hunt_file(group=62, std=72, kills=0))
        got = self.join(self.HUNT_ROW)
        self.assertEqual((got["team"], got["none"][0]), (None, "nokill"))
        self.assertIn("no team with a kill yet (closest try: 0 of 5 bosses beaten", got["none"][1])
        self.assertIn("a saved team for the day's target: 0 of 1", today_sheet.count_line([got]))
        self.put("one.json", hunt_file(group=62, std=72, kills=1, slots=[2, 7, 8]))
        self.assertEqual(self.join(self.HUNT_ROW)["team"]["name"], "one")
        self.put("zero.json", hunt_file(group=62, std=72, kills=0, val={"best": {"best_of": {"kills": 0, "cost_ms": 1}}, "seeds": [4]}))
        self.assertEqual(self.join(self.HUNT_ROW)["team"]["name"], "one")  # a checked team without a kill does not hide it
        roster_file(self.root, "one", [HERO_A])
        self.assertEqual(self.join(self.HUNT_ROW)["none"][0], "missing")

    def test_a_file_being_written(self):
        self.put("half.json", json.dumps(lineup("dream-realm", 3102, 5e9, std=920))[:-20])
        self.assertEqual(self.join(self.REALM_ROW)["none"][0], "unsaved")
        self.put("a.json", lineup("dream-realm", 3102, 5e9, std=920))
        self.assertEqual(self.join(self.REALM_ROW)["team"]["name"], "a")

    def test_floors_by_their_battle_group_and_the_row_by_the_next_floor(self):
        self.put("f2.json", lineup("dura", 402, 5e9))
        self.put("legend.json", lineup("legend-trial", 401, 5e9))  # the same number in another mode
        row = {"mode": "dura", "date": "2024-10-04", "floors": [[1, 401], [2, 402]]}
        got = self.join(row)
        self.assertEqual([(t[0], t[2] and t[2]["name"]) for t in got["teams"]], [(1, None), (2, "f2")])
        self.assertEqual((got["team"], got["none"][0]), (None, "unsaved"))
        self.put("f1.json", lineup("dura", 401, 5e9, wins=2))
        self.assertEqual(self.join(row)["team"]["text"], "won 2 of 3 test battles")

    def test_no_open_floor_and_an_unresolved_row_have_no_team_and_no_reason(self):
        for row in ({"mode": "dura", "date": "2024-10-04", "floors": []},
                    {"mode": "dream-realm", "date": "2024-10-04", "step": "panel", "why": "x"}):
            got = self.join(row)
            self.assertEqual((got["team"], got["none"]), (None, None))


def an_event(kind, at, text, ident=9):
    return {"kind": kind, "time": at, "type": "T", "id": ident, "text": text, "note": "", "detail": {}}


def shown(row):
    """What `tools.modes MODE --show` prints for a resolved row, cut to the lines that hold its key."""
    if row["mode"] == "dream-realm":
        return (f"1 hired hero left out\nDream Realm {row['date']}: group {row['group']} (calendar; f, reply of x UTC)\n"
                f"  server level None, level played {row['level']} (why); 3 levels\n  BossID {row['boss']}\n"
                f"  std level {row['std_level']} (day 20 of season 7, row 20)\n  team limits: none; team size 5\n")
    if row["mode"] == "dream-hunt":
        return (f"Dream Hunt: schedule {row['schedule']}, span {row['span']}, week {row['week']} at x UTC\n"
                f"  group {row['group']}, std level {row['std_level']}, attribute rule 2 (the mode's default)\n")
    floors = [[n, 0] for n in range(row["done"] + 1, row["cap"] + 1)]  # the command knows no sweep
    return (f"Dura's Trials {row['date']}: schedule {row['schedule']} opened x UTC, day {row['day']} (UTC+0)\n"
            f"  tower {row['tower']} (IdolTowerPeriod day 10), cap {row['cap']} floors\n"
            f"  finished floor {row['done']} of tower {row['tower']} (login of f, x UTC)\n"
            + (f"  floors {floors[0][0]}-{floors[-1][0]}\n  floors 1-2 (2): no limit; 9 allowed owned heroes: [1]\n"
               if floors else "0 floors open: tower 1 is at its cap until day 12\n"))


class Settle(unittest.TestCase):
    """The state of a target. The newest login is of `LOGIN_MS`; `old` and `new` are results of before and after it."""
    FLOORS = {"mode": "legend-trial", "date": "2024-10-04", "unit": "legend-1", "done": 1, "source_ms": LOGIN_MS, "floors": [[2, 5102], [3, 5103]]}
    REALM_ROW, HUNT_ROW = Join.REALM_ROW, Join.HUNT_ROW
    setUp, put = Join.setUp, Join.put

    def floor(self, name, group, wins=3, new=True, seeds=3, full=True, **kw):
        doc = lineup("legend-trial", group, 5e9, wins=wins, login=LOGIN_MS if new else LOGIN_MS - 1000, **kw)
        doc = in_full(doc) if full else doc
        for rows in doc["stages"][str(group)].values():
            for row in rows if isinstance(rows, list) else ():
                for x in row.get("ranking", [row]):
                    x["seeds"] = seeds
        self.put(name + ".json", doc)

    def state(self, row=None, now=NOW, stated=()):
        results, newest = web_today.read_results(self.root, "one", LOGIN_MS // 1000)
        self.got, = web_today.join([row or self.FLOORS], results, saved.read_roster(self.root, "one"), now, newest, stated)
        return self.got["state"], self.got["stop"] and {k: v for k, v in self.got["stop"].items() if v}

    def test_a_sure_team_for_every_floor(self):
        self.floor("a", 5102, new=False)
        self.floor("b", 5103)
        self.assertEqual(self.state(), ("stale", {"floor": 2, "age": "old"}))
        self.floor("c", 5102)
        self.assertEqual(self.state(), ("ready", None))
        self.floor("d", 5102, wins=10, seeds=10, new=False)  # the older one won more battles; the newer one is as sure
        self.assertEqual((self.state()[0], self.got["teams"][0][2]["name"]), ("ready", "c"))

    def test_the_first_floor_without_a_team(self):
        self.floor("b", 5103)
        self.assertEqual(self.state(), ("missing", {"floor": 2}))

    def test_the_search_ended_before_a_floor(self):
        self.floor("a", 5102)
        self.assertEqual(self.state(), ("unfinished", {"floor": 3}))

    def test_a_floor_that_did_not_win_every_battle(self):
        self.floor("old", 5102, wins=2, new=False)
        self.assertEqual(self.state(), ("missing", {"floor": 2, "tried": "won 2 of 3 test battles", "wins": 2}))
        self.floor("new", 5102, wins=1)
        tried = {"floor": 2, "tried": "won 1 of 3 test battles", "wins": 1, "new": True}
        self.assertEqual(self.state(), ("blocked", tried))
        self.floor("new", 5102, wins=1, full=False)  # one carried team that lost blocks nothing
        self.assertEqual(self.state(), ("unfinished", tried))
        self.floor("sure", 5102, new=False)  # an older sure team beside a newer failed try
        self.assertEqual(self.state(), ("stale", {"floor": 2, "age": "old"}))
        self.floor("more", 5102, wins=6, seeds=10)  # more won battles, but not all of them
        self.assertEqual(self.got["teams"][0][2]["name"], "sure")

    def test_too_few_battles_are_not_sure_and_block_nothing(self):
        self.floor("a", 5102, wins=2, seeds=2)
        self.assertEqual(self.state()[0], "unfinished")

    def test_what_a_full_search_is(self):
        def full(change=None, **kw):
            doc = in_full(lineup("legend-trial", 5102, 5e9, wins=0), **kw)
            if change:
                change(doc["stages"]["5102"])
            self.put("x.json", doc)
            return saved.read(self.root, "one", "x.json")["full"]
        self.assertTrue(full())
        self.assertTrue(full(effort="thorough"))
        for kw in ({"effort": "quick"}, {"effort": "custom"}, {"what_if": [1]}, {"pool": "1,2"}, {"pool": None}, {"pool": "1,2,3,4,5,6,7"}, {"size": "2"}):
            self.assertFalse(full(**kw), kw)
        for change in (lambda s: s["phase1"].update(battles=14), lambda s: s["phase1"].update(host_errors=1), lambda s: s.update(placed=[]),
                       lambda s: s.pop("phase1")):
            self.assertFalse(full(change))
        self.assertTrue(full(lambda s: s.update(placed=[], place_skipped=True)))

    def test_a_sure_team_that_cannot_be_played_blocks_nothing(self):
        self.floor("a", 5102)
        self.floor("b", 5103)
        roster_file(self.root, "one", [HERO_A], {HERO_B: DAY0 + 20 * HOUR - 30 * DAY})
        self.assertEqual(self.state()[0], "ready")
        self.assertEqual(self.state({**self.FLOORS, "date": "2024-10-05"}), ("missing", {"floor": 2, "none": "expired"}))
        roster_file(self.root, "one", [HERO_A])
        self.assertEqual(self.state(), ("missing", {"floor": 2, "none": "missing"}))

    def test_no_floor_sweep_closed_and_not_resolved(self):
        for extra, want in (({"floors": []}, "done"), ({"floors": [], "sweep": [2, 3]}, "sweep"), ({"why": "x", "step": "days"}, "unresolved"),
                            ({"why": "x", "step": "closed", "closed": True}, None)):
            self.assertEqual(self.state({**self.FLOORS, **extra})[0], want)

    def test_the_states_are_counted_apart(self):
        rows = [{"state": x} for x in ("done", "sweep", "blocked", "ready", "stale", "missing", "unresolved", None, "unfinished", "blocked")]
        ready, count, rest = web_today.tally(rows)
        self.assertEqual((ready, count, {k: len(v) for k, v in rest.items()}),
                         (3, 9, {"unfinished": 1, "blocked": 2, "stale": 1, "missing": 1, "unresolved": 1}))

    def climb(self, name, boss, damage=3e11, stop="local optimum", at=LOGIN_MS // 1000 + 1, slots=(1, 7, 8)):
        self.put(name, {"boss": boss, "std_level": 920, "battles": 5, "seeds": [1, 2], "damage": [damage] * 2, "stop": stop,
                        "teams": [{"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": list(slots)}]})
        os.utime(self.root / "one" / name, (at, at))

    def ran(self, run, name, folder, sha=None):
        """The record of a run on the second machine that wrote `name` and read the login of `folder`."""
        path = self.root.parent / "pc-runs" / run
        path.mkdir(parents=True, exist_ok=True)
        sha = sha or hashlib.sha256((self.root / "one" / name).read_bytes()).hexdigest()
        (path / "live.json").write_text(json.dumps({"files": {}, "fetched": {f"w/modes/one/{name}": sha}}), encoding="utf-8")
        (path / "ticket.json").write_text(json.dumps({"arguments": ["dream-realm", "../streams/a", f"../streams/{folder}", "--date"]}), encoding="utf-8")

    def test_a_climb_names_no_login_and_its_file_time_is_none(self):
        self.assertEqual(self.state(self.REALM_ROW)[0], "missing")
        self.climb("a.json", 3102)
        self.assertEqual((self.state(self.REALM_ROW)[0], self.got["age"]), ("stale", "unknown"))
        self.climb("a.json", 3102, at=LOGIN_MS // 1000 - 1)  # written before that login
        self.assertEqual((self.state(self.REALM_ROW)[0], self.got["age"]), ("stale", "old"))

    def test_the_run_that_wrote_a_climb_names_its_login(self):
        self.climb("a.json", 3102)
        self.ran("r1", "a.json", "fetch-20241004T005958Z")  # 2 s before the newest login
        self.assertEqual((self.state(self.REALM_ROW)[0], self.got["age"]), ("ready", "new"))
        self.ran("r1", "a.json", "fetch-20241003T005958Z")
        self.assertEqual((self.state(self.REALM_ROW)[0], self.got["age"]), ("stale", "old"))
        for folder, sha in (("fetch-20241004T005958Z", "0" * 64), ("android-a1", None)):  # another content, no time in a name
            self.ran("r1", "a.json", folder, sha)
            self.assertEqual((self.state(self.REALM_ROW)[0], self.got["age"]), ("stale", "unknown"))
        (self.root.parent / "pc-runs" / "r1" / "live.json").write_text("[1", encoding="utf-8")
        self.assertEqual(self.got["age"], "unknown")

    def climb_login(self):
        results, newest = web_today.read_results(self.root, "one", LOGIN_MS // 1000)
        return next(r["login_ms"] for r in results if r["name"] == "a"), newest

    def test_a_climb_beside_a_result_of_a_newer_login(self):
        """The climb has the login it was given, and not the time in the folder's name, which is before it."""
        self.climb("a.json", 3102)
        self.climb("b.json", 3102)
        self.ran("r1", "a.json", "fetch-20241004T005958Z")
        self.ran("r2", "b.json", "fetch-20241004T090000Z")
        got, newest = self.climb_login()
        self.assertEqual((got // 1000, newest > LOGIN_MS + HOUR * 1000), (LOGIN_MS // 1000, True))

    def test_the_ledger_names_the_login_of_a_climb(self):
        """Also when the login is in a capture folder, whose name has no time."""
        self.climb("a.json", 3102)
        self.ran("r1", "a.json", "android-a1")
        ledger = self.root.parent / "today" / "one-ledger.json"
        ledger.parent.mkdir(exist_ok=True)
        for more, want in (({"checked": True}, LOGIN_MS), ({"checked": True, "outcome": "failed"}, LOGIN_MS),
                           ({"checked": True, "note": "the day of the run is over"}, LOGIN_MS), ({}, None), ({"outcome": "failed"}, None),
                           ({"note": "login not checked"}, None), ({"checked": 1}, None)):
            ledger.write_text(json.dumps({"version": 1, "runs": [{"name": "r1", "login_ms": LOGIN_MS, "outcome": "done", **more}]}), encoding="utf-8")
            self.assertEqual(self.climb_login()[0], want)
        ledger.write_text("[3", encoding="utf-8")
        self.assertIsNone(self.climb_login()[0])

    def test_a_climb_of_a_newer_login_makes_the_other_results_older(self):
        self.floor("a", 5102)
        self.floor("b", 5103)
        self.assertEqual(self.state()[0], "ready")
        self.climb("c.json", 3102)
        self.ran("r1", "c.json", "fetch-20241004T090000Z")
        self.assertEqual(self.state()[0], "stale")
        self.assertEqual(self.state(self.REALM_ROW)[0], "ready")

    def test_the_team_that_is_shown_is_judged_and_the_fresh_one_stands_beside_it(self):
        self.climb("best.json", 3102, 9e11)
        self.climb("new.json", 3102, 1e11, slots=(2, 7, 8))
        self.ran("r1", "best.json", "fetch-20241003T005958Z")
        self.ran("r2", "new.json", "fetch-20241004T005958Z")
        self.assertEqual((self.state(self.REALM_ROW)[0], self.got["team"]["name"], self.got["fresh"]["name"]), ("stale", "best", "new"))
        self.ran("r1", "best.json", "fetch-20241004T005958Z")
        self.assertEqual((self.state(self.REALM_ROW)[0], self.got["fresh"]), ("ready", None))

    def test_a_climb_that_ended_on_its_limit_is_not_finished(self):
        self.climb("a.json", 3102, stop="budget")
        self.ran("r1", "a.json", "fetch-20241004T005958Z")
        self.assertEqual(self.state(self.REALM_ROW)[0], "unfinished")

    def test_the_level_after_the_kill_needs_a_team_too(self):
        row = {**self.REALM_ROW, "next": {"boss": 3103, "std_level": 920, "level": 3}}
        self.climb("a.json", 3102)
        self.ran("r1", "a.json", "fetch-20241004T005958Z")
        self.assertEqual((self.state(row)[0], self.got["now"], self.got["next"]["team"]), ("missing", "ready", None))
        self.climb("b.json", 3103)
        self.assertEqual((self.state(row)[0], self.got["next"]["age"]), ("stale", "unknown"))
        self.ran("r2", "b.json", "fetch-20241004T005958Z")
        self.assertEqual(self.state(row)[0], "ready")

    def test_a_dream_hunt_team_is_never_stale_but_its_search_ends(self):
        self.put("h.json", {**hunt_file(group=62, std=72), "stop": "budget"})
        self.assertEqual(self.state(self.HUNT_ROW)[0], "unfinished")
        self.put("h.json", {**hunt_file(group=62, std=72), "stop": "local optimum"})
        self.assertEqual(self.state(self.HUNT_ROW)[0], "ready")

    def test_one_newest_login_of_the_sheet_and_the_files(self):
        self.floor("a", 5102)
        self.floor("b", 5103)
        self.put("later.json", lineup("dura", 401, 5e9, login=LOGIN_MS + 5000))
        self.assertEqual(self.state()[0], "stale")


    def ascent(self, floor, cuts=(0, 0, 0), date="2024-10-04", **kw):
        doc = lineup("stellar-ascent", 6200 + floor, 5e9, login=LOGIN_MS, **kw)
        doc["inputs"]["raid"] = {"raid": 9, "phase": 2, "floor": floor, "date": date, "squares": {"1": [0, 0]},
                                 "phase_floors": [[n, 1000, c] for n, c in enumerate(cuts, 1)]}
        self.put(f"stellar-ascent-{date}-p2-f{floor:02d}.json", doc)

    def test_a_raid_counts_the_results_of_its_date_only_and_names_the_first_floor_without_one(self):
        row = {"mode": "stellar-ascent", "date": "2024-10-04", "unit": "ascent-9-2", "raid": 9, "phase": 2, "done": 0, "source_ms": 0,
               "floors": [[1, 6201], [2, 6202], [3, 6203]]}
        for floor in (1, 2, 3):
            self.ascent(floor, date="2024-10-03")
        self.assertEqual((self.state(row)[0], self.got["stop"]["floor"], self.got["none"][0]), ("missing", 1, "unsaved"))
        self.ascent(1)
        self.assertEqual((self.state(row)[0], self.got["stop"]["floor"]), ("unfinished", 2))
        self.ascent(1, cuts=(0, 0.5, 1.2))
        self.ascent(2, cuts=(0, 0.5, 1.2))
        self.assertEqual((self.state(row)[0], self.got["stop"]["cut"], self.got["teams"][2][3][0]), ("blocked", True, "cut"))
        for name in ("stellar-ascent-2024-10-04-p2-f01.json", "stellar-ascent-2024-10-04-p2-f02.json"):  # levels go up: an older login's cut says nothing
            doc = json.loads((self.root / "one" / name).read_text(encoding="utf-8"))
            doc["inputs"]["account"]["login_ms"] -= 1
            self.put(name, doc)
        self.state(row)
        self.assertEqual(self.got["teams"][2][3], web_today.UNSAVED)
        self.ascent(1, cuts=(0, 0.5, 1.2))
        self.ascent(2, cuts=(0, 0.5, 0.9))  # a file of a stronger roster: it is not total for every one
        self.assertEqual(self.state(row)[0], "unfinished")
        self.put("x.json", in_full(json.loads((self.root / "one" / "stellar-ascent-2024-10-04-p2-f01.json").read_text(encoding="utf-8"))))
        self.assertFalse(saved.read(self.root, "one", "x.json")["full"])  # its pool is a part of the roster
        self.ascent(3)
        self.assertEqual(self.state(row)[0], "ready")

    def line(self, rows, done=1, cap=30, stated=()):
        """The joined row of a line whose stage 1 has the ID 501; `rows` are (number, wins, login, in full)."""
        docs = [(n, lineup("x", 500 + n, 5e9, wins=wins, login=ms), full) for n, wins, ms, full in rows]
        entries = [{"file": f"{i}.json", "stage": 500 + n, "inputs": (in_full(d) if full else d)["inputs"], "doc": d["stages"][str(500 + n)]}
                   for i, (n, d, full) in enumerate(docs)]
        row = {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": SEASON, "line": 2, "kind": "AFK", "first": 501,
               "done": done, "cap": cap, "source": "login", "source_ms": LOGIN_MS}
        got, = web_today.join([row], [], None, NOW, LOGIN_MS, stated, web_today.line_tries(entries))
        return got

    def test_a_line_walks_past_a_stage_that_won_some_and_stops_at_one_without_a_winner(self):
        new, old = LOGIN_MS, LOGIN_MS - 5
        got = self.line([(2, 3, new, False), (3, 1, new, False), (4, 3, old, False), (4, 0, new, False), (5, 3, new, False)])
        self.assertEqual((got["state"], got["walk"], got["stop"]["floor"], got["end"][0]), ("unfinished", 2, 3, 4))
        self.assertEqual((got["end"][1]["lost"], got["end"][1]["team"]["login_ms"]), (True, old))  # the older team stays, with its login
        self.assertEqual(got["team"]["team"], [HERO_A, HERO_B])
        self.assertEqual(self.line([(2, 3, new, False), (3, 0, new, True)])["state"], "blocked")
        got = self.line([(2, 3, new, False)])  # nothing was tried on stage 3
        self.assertEqual((got["state"], got["end"][0], got["end"][1]["tried"]), ("unfinished", 3, False))
        got = self.line([(2, 0, old, False)])
        self.assertEqual((got["state"], got["none"][0]), ("missing", "nowin"))
        self.assertEqual(self.line([])["none"], web_today.UNSAVED)

    def test_a_line_is_ready_by_its_next_stages_with_the_newest_login(self):
        rows = [(n, 3, LOGIN_MS, False) for n in range(2, 2 + web_today.AHEAD)]
        got = self.line(rows)
        self.assertEqual((got["state"], got["walk"], got["end"][0], got["stop"]), ("ready", 10, 12, None))
        self.assertEqual(self.line(rows[:3], cap=4)["state"], "ready")  # its end is nearer
        got = self.line([*rows[:4], (6, 3, LOGIN_MS - 5, False), *rows[5:]])
        self.assertEqual((got["state"], got["stop"]["floor"], got["walk"]), ("stale", 6, 10))
        self.assertEqual(self.line(rows[:3], done=4, cap=4)["state"], "done")
        self.assertEqual(self.line(rows[:3], cap=4, stated={"line-2": (LOGIN_MS + 1, 4, SEASON)})["state"], "done")

    def test_a_stage_needs_every_battle_of_at_least_three(self):
        def tries(seeds, wins):
            doc = lineup("x", 502, 5e9, wins=wins, login=LOGIN_MS)
            for r in (doc["stages"]["502"]["ranking"][0], doc["stages"]["502"]["placed"][0], doc["stages"]["502"]["artifacts"][0]["ranking"][0]):
                r["seeds"] = seeds
            return web_today.line_tries([{"file": "a.json", "stage": 502, "inputs": doc["inputs"], "doc": doc["stages"]["502"]}])
        row = {"done": 1, "cap": 2, "first": 501}
        for seeds, wins, state, text in ((3, 3, "ready", "won 3 of 3 test battles"), (3, 2, "unfinished", "won 2 of 3 test battles"),
                                         (2, 2, "unfinished", "won 2 of 2 test battles"), (None, 2, "unfinished", "test battles not recorded")):
            got = dict(row)
            web_today._settle_line(got, tries(seeds, wins), LOGIN_MS)
            self.assertEqual((got["state"], got["team"]["text"]), (state, text))

    def test_a_team_of_a_search_in_part_says_so(self):
        doc = lineup("x", 502, 5e9, wins=3, login=LOGIN_MS)
        doc["stages"]["502"]["searched"] = {"played": 25, "of": 56}
        got = web_today.line_tries([{"file": "a.json", "stage": 502, "inputs": doc["inputs"], "doc": doc["stages"]["502"]}])
        self.assertEqual(got[502][0]["text"], "won 3 of 3 test battles, 25 of 56 teams played")

    def test_a_newer_stated_floor_takes_the_passed_floors_off(self):
        row = {**self.FLOORS, "sweep": [2, 2], "season": 7}
        for ms, floor, left, sweep in ((LOGIN_MS + 1, 2, [3], None), (LOGIN_MS, 2, [2, 3], [2, 2]), (LOGIN_MS + 1, 0, [2, 3], [2, 2]),
                                       (LOGIN_MS + 1, 3, [], None)):
            self.state(row, stated={"legend-1": (ms, floor, 7), "legend-2": (ms, 3, 7)})
            self.assertEqual(([f for f, _g in self.got["floors"]], self.got["sweep"]), (left, sweep), (ms, floor))
        self.state(row, stated={"legend-1": (LOGIN_MS + 1, 3, 6)})  # of another season
        self.assertEqual(len(self.got["floors"]), 2)


class StatedFloors(unittest.TestCase):
    UNITS = {"legend-1": {"done": 5, "cap": 9, "season": 7, "source": "login", "source_ms": LOGIN_MS},
             "dura-2": {"done": None, "cap": 3, "season": 77, "source": "", "source_ms": 0}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "today").mkdir()
        self.sheet(self.UNITS)

    def sheet(self, units):
        doc = {"version": web_today.VERSION, "account": "one", "rows": [], "counters": [], "events": {}, "newest_login": 1, "now": 1, "units": units}
        (self.work / "today" / "one-sheet.json").write_text(json.dumps(doc), encoding="utf-8")

    def at(self, *args, now=NOW):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(today.capture_coverage, "main_work", lambda: self.work), mock.patch.object(today.registry, "load", lambda: {"one": UID}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = today.main(["at", *args], now=now)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def kept(self):
        return web_today.read_progress(self.work / "today", "one")

    def test_a_floor_is_kept_with_its_time_beside_the_others(self):
        self.assertEqual(self.at("--acct", "one", "legend-1=7", "dura-2=3")[:2],
                         (0, ["legend-1: finished floor 7 (was 5)", "dura-2: finished floor 3 (was None)"]))
        self.assertEqual(self.at("--acct", "one", "legend-1=9", now=NOW + 60)[:2], (0, ["legend-1: finished floor 9 (was 7)"]))
        self.assertEqual(self.kept(), ({"legend-1": ((NOW + 60) * 1000, 9, 7), "dura-2": (NOW * 1000, 3, 77)}, ""))

    def test_what_is_refused_and_then_nothing_is_kept(self):
        for bad, why in ((["legend-9=1"], "is not one of: dura-2, legend-1"), (["legend-1=-1"], "0 to 9"), (["legend-1=10"], "0 to 9"),
                         (["legend-1"], "not UNIT=FLOOR"), (["legend-1="], "not UNIT=FLOOR"), (["legend-1=6=7"], "not UNIT=FLOOR"),
                         (["legend-1=6", "legend-1=7"], "given twice"), (["dura-2=1", "legend-1=4"], "--lower")):
            code, lines, err = self.at("--acct", "one", *bad)
            self.assertEqual((code, lines), (2, []), bad)
            self.assertIn(why, err)
        self.assertEqual(self.at("--acct", "one")[0], 2)
        self.assertEqual(self.at("legend-1=6")[0], 2)
        self.assertEqual(self.at("--acct", "two", "legend-1=6")[0], 2)
        self.assertFalse((self.work / "today" / "one-progress.json").exists())

    def test_a_lower_floor_with_the_option(self):
        code, lines, _ = self.at("--acct", "one", "--lower", "legend-1=4")
        self.assertEqual((code, lines[-1]), (0, "/today shows a lower floor after: python -m tools.today sheet --acct one"))
        self.assertEqual(self.at("--acct", "one", "legend-1=5", now=NOW + 1)[0], 0)  # above the floor stated last

    def test_a_floor_of_the_season_before_is_not_the_known_one(self):
        self.at("--acct", "one", "legend-1=9")
        self.sheet({"legend-1": {**self.UNITS["legend-1"], "season": 8, "done": 0}})
        self.assertEqual(self.at("--acct", "one", "legend-1=2", now=NOW + 1)[:2], (0, ["legend-1: finished floor 2 (was 0)"]))

    def test_no_sheet_or_an_old_one(self):
        self.sheet({"legend-1": {"done": 5, "cap": 9, "source": "login", "source_ms": LOGIN_MS}})  # without a season
        self.assertEqual(self.at("--acct", "one", "legend-1=6")[0], 1)
        self.sheet({})
        self.assertEqual(self.at("--acct", "one", "legend-1=6")[0], 1)
        (self.work / "today" / "one-sheet.json").unlink()
        self.assertEqual(self.at("--acct", "one", "legend-1=6")[0], 1)

    def test_a_progress_file_that_cannot_be_read_is_named_and_not_used(self):
        path = self.work / "today" / "one-progress.json"
        for text in ("{", "[]", '{"version": 2, "units": {}}', '{"version": 1, "units": {"a": 3}}', '{"version": 1, "units": {"a": {"ms": 1, "floor": -1, "season": 1}}}', '{"version": 1, "units": {"a": {"ms": 1, "floor": 1}}}'):
            path.write_text(text, encoding="utf-8")
            units, why = self.kept()
            self.assertEqual(units, {})
            self.assertIn("the file of stated floors cannot be read", why)
        self.assertIn("written anew", self.at("--acct", "one", "legend-1=6")[2])
        self.assertEqual(self.kept()[1], "")


class Command(unittest.TestCase):
    """`today.main(["sheet", ...])` with `info.load`, the panel replies and the config readers replaced."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "work"
        (self.work / "modes" / "one").mkdir(parents=True)
        register(self.work, "one")
        roster_file(self.work / "modes", "one", [HERO_A, HERO_B])
        self.children = []
        self.events, self.events_exit = [an_event("closes", DAY0 + 2 * DAY, "closes: Raid (id 9)")], 0

    def put(self, name, doc):
        (self.work / "modes" / "one" / name).write_text(json.dumps(doc), encoding="utf-8", newline="\n")

    def child(self, argv, env):
        """The child of `--verify`: prints the row the sheet's own functions give, as of the date it is asked for. The one
        of the events writes `self.events` to its detail file."""
        if argv[2] == "tools.almanac":
            self.almanac = argv
            if self.events is not None:
                (self.work / "almanac").mkdir(exist_ok=True)
                text = self.events if isinstance(self.events, str) else json.dumps({"events": self.events})
                (self.work / "almanac" / f"list-{argv[-1]}.json").write_text(text, encoding="utf-8")
            return self.events_exit, "a line of its own"
        self.children.append((argv, env))
        with readers():
            when = modes.day_ts(modes.parse_date(argv[argv.index("--date") + 1]))
            rows = today_sheet.targets(NS(cfg=None), self.logins[-1], self.replies, when, 1)
        return 0, shown(next(r for r in rows if r["mode"] == argv[3]))

    def run_main(self, *argv, logins=None, now=NOW, panel=True, tower=None, run=None, sightings=None):
        self.logins = [(LOGIN_MS, a_user())] if logins is None else logins
        self.replies = {"dream-realm": a_panel() if panel is True else panel, "dura": tower}
        sightings = [tt.seen(DAY0 + HOUR, 2), tt.seen(DAY0 + HOUR, 4, tt.MON0 - tt.WEEK, tt.B)] if sightings is None else sightings
        out, err = io.StringIO(), io.StringIO()

        def newest_replies(dirs, wanted, pool=None, key=None, uid=None):
            print("4 folders left out")
            os.write(1, b"the game's Lua\n")
            return {module: self.replies.get({"dreamBoss": "dream-realm", "idolTower": "dura"}.get(module)) for module in wanted}

        def child(argv, env):
            return self.child(argv, env) if run is None or argv[2] == "tools.almanac" else run(argv, env)

        load = info.Loaded("one", self.logins, None, tt.POOL, [Path("/made-up/a")], b"k")
        with readers(), mock.patch.object(info, "load", lambda args: setattr(self, "asked", args) or load), \
                mock.patch.object(modes, "newest_replies", newest_replies), \
                mock.patch.object(modes, "default_state", lambda dirs: []), \
                mock.patch.object(modes, "account_dirs", lambda dirs, *a: dirs), \
                mock.patch.object(today, "read_sightings", lambda *a: today.Read(sightings, 0, 0, 0)), \
                mock.patch.object(today, "client_evaluator", lambda *a: tt.rule), \
                mock.patch.object(today, "schedule_days", lambda lua: {}), \
                mock.patch.object(info, "schedule_types", lambda cfg, pool: {}), \
                mock.patch.object(today_rows, "ROLES", tt.ROLES), mock.patch.object(today_rows, "OPEN_BY", tt.ALWAYS), \
                mock.patch.object(today_sheet, "ATTEMPTS", {"dream-realm": "T_Alpha", "dream-hunt": "T_Timer"}), \
                mock.patch.object(today_sheet, "run_child", child), \
                mock.patch.object(today.capture_coverage, "main_work", lambda: self.work), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = today.main(["sheet", *(argv or ("--acct", "one"))], now=now)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def sheet(self):
        return json.loads((self.work / "today" / "one-sheet.json").read_text(encoding="utf-8"))

    def test_the_lines(self):
        self.put("r.json", lineup("dream-realm", 3102, 6e9, std=920))
        self.put("f.json", lineup("dura", 401, 5e9))
        code, lines, err = self.run_main("--acct", "one", "--days", "1")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [
            "one: now 2024-10-04 05:00 UTC (machine clock); daily reset in 19 h 0 min, weekly in 2 d 19 h",
            "newest login 2024-10-04 01:00 UTC (4 h old), newest state 2024-10-04 01:00 UTC (4 h old); seen since the last "
            "reset: 2 of 2 rows",
            "  2024-10-04 Dream Realm: boss 3102, level 2 of 3, standard level 920, then level 3: boss 3103; attempts 2 of 3: 2 billion damage (average of 3 test "
            "battles, not yet checked on fresh ones), r",
            "  2024-10-04 Dura's Trials: tower 1, floors 1 to 2; saved teams for 1 of 2, the next one floor 1: won 3 of 3 "
            "test battles, f",
            "  2024-10-04 Dream Hunt: week 2 of 3, group 62, standard level 72: no saved team",
            "  2024-10-04 Legend Trial: no tower is open",
            "  2024-10-06 00:00 UTC closes: Raid (id 9)",
            "events closing within 7 days: 1",
            "battle rows: 3 of 4 resolved; with a saved team for the day's target: 2 of 3",
            "open targets ready: 0 of 3 today; from an older login: dura-1 10-04; none yet: dream-realm 10-04, dream-hunt 10-04; "
            "not counted yet: the other open modes",
            "detail: WORK/today/one-sheet.json"])

    def test_attempts_refilled_since_they_were_seen_are_not_told_as_exact(self):
        self.run_main(sightings=[tt.seen(DAY0 - HOUR, 1, DAY0 - DAY)])
        self.assertEqual(self.sheet()["rows"][0]["attempts"]["state"], "refilled")
        lines = self.run_main(sightings=[tt.seen(DAY0 - HOUR, 1, DAY0 - DAY)])[1]
        self.assertIn("; attempts up to 3 of 3 (refilled at the reset, not seen since)", lines[2])

    def test_the_age_of_a_reply_older_than_the_login_or_the_last_reset(self):
        lines = self.run_main("--acct", "one", "--days", "1", panel=a_panel(ms=(DAY0 - 6 * DAY + HOUR) * 1000))[1]
        self.assertIn("; read from a reply of 2024-09-28 01:00 UTC (6 days ago)", lines[2])
        self.assertNotIn("read from", lines[3] + lines[4])
        lines = self.run_main("--acct", "one", "--days", "1", panel=a_panel(ms=LOGIN_MS - 60000))[1]
        self.assertIn("; read from a reply of 2024-10-04 00:59 UTC (today)", lines[2])
        old = [((DAY0 - HOUR) * 1000, a_user())]
        lines = self.run_main("--acct", "one", "--days", "1", logins=old)[1]  # the panel is of today
        self.assertEqual(["; read from a reply of 2024-10-03 23:00 UTC (yesterday)" in x for x in lines[2:5]], [False, True, False])  # Dream Hunt: never

    def test_a_sheet_of_another_time_does_not_replace_the_one_the_site_draws(self):
        self.run_main()
        before = (self.work / "today" / "one-sheet.json").read_bytes()
        lines = self.run_main("--acct", "one", "--at", "2024-10-06")[1]
        self.assertEqual((lines[-1], (self.work / "today" / "one-sheet.json").read_bytes()),
                         ("detail: WORK/today/one-sheet-at.json", before))
        self.assertTrue((self.work / "today" / "one-sheet-at.json").is_file())

    def test_the_live_sessions_are_read_beside_the_captures(self):
        self.assertEqual(self.folders([], live=["fetch-a"]), [])  # without a capture folder it stops as before
        name = "000_10.0.0.2.5000-{}.443_dn.bin"
        for folder, host in (("captures/streams/c", "203.0.113.5"), ("snapshot/streams/fetch-a", "203.0.113.5"),
                             ("snapshot/streams/fetch-b", "127.0.0.1")):
            (self.work / folder).mkdir(parents=True, exist_ok=True)
            (self.work / folder / name.format(host)).write_bytes(b"")
        self.assertEqual(self.folders([]), ["c", "fetch-a"])  # fetch-b: a run against the offline server
        self.assertIn(str(self.work / "snapshot" / "streams" / "fetch-a"), self.almanac)
        self.assertEqual(self.folders([str(self.work / "captures" / "streams" / "c")]), ["c"])

    def folders(self, given, live=()):
        """The names of the folders `info.load` gets."""
        for name in live:
            (self.work / "snapshot" / "streams" / name).mkdir(parents=True)
        self.run_main("--acct", "one", *given)
        return [p.name for p in self.asked.folders]

    def test_the_count_is_the_first_days(self):
        _, lines, _ = self.run_main("--acct", "one", "--days", "3")
        self.assertEqual((len(lines), lines[-3]),
                         (19, "battle rows: 3 of 4 resolved; with a saved team for the day's target: 0 of 3"))
        self.assertIn("(ASSUMED: cycle)", lines[10])

    def test_no_panel_and_a_closed_mode_are_counted_and_not_resolved(self):
        code, lines, _ = self.run_main("--acct", "one", "--days", "1", panel=None,
                                       logins=[(LOGIN_MS, a_user(schedules=[schedule(900, OPENED)]))])
        self.assertEqual(code, 0)
        self.assertEqual((lines[2], lines[4], lines[-3]), (
            "  2024-10-04 Dream Realm: not resolved: no Dream Realm panel reply in the folders read",
            "  2024-10-04 Dream Hunt: no Dream Hunt schedule is open",
            "battle rows: 1 of 4 resolved; with a saved team for the day's target: 0 of 1"))

    def test_no_login(self):
        self.assertEqual(self.run_main(logins=[])[:2], (1, ["one: 0 logins read"]))
        code, lines, _ = self.run_main("--acct", "one", "--at", "2024-10-03")
        self.assertEqual((code, lines), (1, ["one: no login at or before 2024-10-03 00:00 UTC"]))

    def test_an_unknown_account_or_two_and_none_named(self):
        def stop(args):
            raise info.Stop(2, "two accounts")
        with mock.patch.object(info, "load", stop), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(today.main(["sheet"]), 2)

    def test_days_outside_1_to_7(self):
        for n in ("0", "8", "x"):
            self.assertEqual(self.run_main("--acct", "one", "--days", n)[:2], (2, []), n)
        self.assertEqual(self.run_main("--acct", "one", "--days", "7")[0], 0)

    def test_nothing_else_reaches_the_lines_and_no_uid(self):
        with tempfile.TemporaryFile() as f:
            keep = os.dup(1)
            os.dup2(f.fileno(), 1)
            try:
                lines = self.run_main("--acct", "one", "--verify")[1]
            finally:
                os.dup2(keep, 1)
                os.close(keep)
            f.seek(0)
            self.assertEqual(f.read(), b"")
        text = "\n".join(lines)
        for word in ("left out", "Lua", str(UID)):
            self.assertNotIn(word, text)

    def test_the_stated_floors_and_the_towers_in_the_sheet(self):
        root = self.work / "today"
        root.mkdir(exist_ok=True)
        path = root / "one-progress.json"
        path.write_text(json.dumps({"version": 1, "units": {"dura-1": {"ms": NOW * 1000, "floor": 1, "season": OPENED}}}), encoding="utf-8")
        code, lines, err = self.run_main("--acct", "one", "--days", "1", "--verify")
        self.assertEqual((code, err), (0, ""))  # `--verify` leaves the stated floor out: the command does not know it
        self.assertIn("tower 1, floor 2;", lines[3])
        self.assertEqual(self.sheet()["units"]["dura-1"], {"unit": "dura-1", "season": OPENED, "done": 1, "cap": 2, "source": "stated", "source_ms": NOW * 1000})
        path.write_text(json.dumps({"version": 1, "units": {"dura-1": {"ms": LOGIN_MS - 1, "floor": 2, "season": OPENED}, "legend-9": {"ms": NOW * 1000, "floor": 2, "season": 1}}}), encoding="utf-8")
        _, lines, err = self.run_main("--acct", "one", "--days", "1")
        self.assertIn("tower 1, floors 1 to 2", lines[3])
        self.assertIn("or of another season: dura-1 (2, ", err)
        self.assertIn(", legend-9 (2, ", err)
        path.write_text("{", encoding="utf-8")
        self.assertIn("cannot be read", self.run_main("--acct", "one", "--days", "1")[2])

    def test_the_command_reports_a_tower(self):
        text = ("Legend Trial 2024-10-04: season 7 phase 1; progress from x\n  tower 1 (Light): finished floor 0, cap 3\n  floors 2-3\n")
        self.assertEqual(today_sheet.shown_key("legend-trial", text), (7, 1, 0, 3, 2, 3))
        self.assertEqual(today_sheet.shown_key("legend-trial", text.replace("  floors 2-3", "0 floors open: tower 1 has no floor from 4 to 3")), (7, 1, 0, 3, 0, 0))
        self.assertIsNone(today_sheet.shown_key("legend-trial", "0 floors open: no open tower in the reply (give --tower)\n"))

    def test_verify_compares_the_finished_floor_of_a_tower(self):
        row = {"mode": "legend-trial", "date": "2024-10-04", "tower": 1, "season": 7, "done": 2, "cap": 3, "source": "panel", "floors": [[3, 5103]]}

        def verify(done, source="panel"):
            asked = []

            def child(argv, env):
                asked.extend(argv)
                return 0, f"Legend Trial 2024-10-04: season 7 phase 1\n  tower 1 (Light): finished floor {done}, cap 3\n  floors {done + 1}-3\n"
            lines, good = today_sheet.verify([{**row, "source": source}], ["a"], None, child)
            self.assertNotIn("--from-floor", asked)
            return good, lines[0]
        self.assertTrue(verify(2)[0])
        self.assertFalse(verify(1)[0])
        self.assertFalse(verify(0)[0])
        self.assertEqual(verify(1, "login"), (True, "  tower 1: finished floor 2 of the login, 1 of the command's older reply"))

    def test_the_sheet_file(self):
        self.put("r.json", lineup("dream-realm", 3102, 6e9, std=920))
        self.assertEqual(self.run_main()[0], 0)
        doc = self.sheet()
        self.assertEqual((doc["version"], doc["account"], doc["days"], doc["now"], doc["newest_login"], doc["next_daily"],
                          doc["next_weekly"]), (web_today.VERSION, "one", 2, NOW, DAY0 + HOUR, DAY0 + DAY, tt.MON0))
        self.assertEqual([(r["mode"], r["date"]) for r in doc["rows"]],
                         [(m, f"2024-10-0{d}") for d in (4, 5) for m in (*today_sheet.MODES, "legend-trial")])
        self.assertNotIn("team", doc["rows"][0])  # the page joins at the time it is asked for
        self.assertEqual([r["name"] for r in doc["counters"]], ["T_Alpha", "T_Beta"])
        self.assertEqual(doc["events"]["rows"], [{"kind": "closes", "time": DAY0 + 2 * DAY, "type": "T", "id": 9,
                                                  "text": "closes: Raid (id 9)"}])
        self.assertEqual(doc["roster"]["since"], {"common": LOGIN_MS, "heroes": {}, "artifacts": {"8001": LOGIN_MS}})
        self.assertNotIn(str(UID), json.dumps(doc))
        self.assertEqual([p.name for p in (self.work / "today").iterdir()], ["one-sheet.json"])  # no temporary file

    def test_a_counter_without_a_mode_row_and_a_mode_row_without_a_counter(self):
        self.run_main()
        rows = self.sheet()["rows"]
        self.assertEqual([r.get("attempts") for r in rows[:4]],
                         [{"left": 2, "max": 3, "state": "seen"}, None, None, None])  # T_Beta has no row; day 2 has no counts
        self.assertIn("Mode B", [r["mode"] for r in self.sheet()["counters"]])

    def test_no_counter_state_is_a_sheet_without_counters(self):
        code, lines, _ = self.run_main(sightings=[])
        self.assertEqual((code, lines[0], self.sheet()["counters"], self.sheet()["next_daily"]),
                         (0, "one: no counter state in 1 folders (0 left out)", [], None))

    def test_the_events_child(self):
        self.run_main()
        self.assertEqual(self.almanac[1:], ["-m", "tools.almanac", "list", "--days", "7", "--acct", "one"])
        self.run_main("--acct", "one", "--at", "2024-10-04T02:30")
        self.assertEqual(self.almanac[-2:], ["--at", "2024-10-04T02:30"])

    def test_the_events_child_fails_and_the_sheet_is_written(self):
        self.events_exit = 3
        code, lines, _ = self.run_main()
        self.assertEqual((code, lines[-4]), (1, "events closing within 7 days: not read (exit 3)"))
        self.assertEqual((self.sheet()["events"]["read"], self.sheet()["events"]["rows"], len(self.sheet()["rows"])), (False, [], 8))
        self.events_exit, self.events = 0, '{"events": [{}'
        self.assertEqual(self.run_main()[0], 1)
        self.assertEqual(self.sheet()["events"]["why"], "not read (JSONDecodeError)")

    def test_at_most_8_events_and_30_lines(self):
        self.events = [an_event("closes", DAY0 + n * HOUR, f"closes: E{n} (id {n})") for n in range(12)]
        self.events += [an_event("opens", DAY0, "opens: F"), an_event("season ends", DAY0, "the season ends")]
        _, lines, _ = self.run_main()
        self.assertEqual((len([x for x in lines if " closes: E" in x]), lines[-4]),
                         (8, "events closing within 7 days: 13 (5 not shown)"))
        self.assertFalse([x for x in lines if "opens: F" in x])
        _, lines, _ = self.run_main("--acct", "one", "--days", "7")
        self.assertEqual((len(lines), len([x for x in lines if " closes: E" in x])), (30, 0))
        many = today_sheet.sheet_lines(["a", "b"], [{"mode": "dura", "date": "2024-10-04", "why": "x", "state": "unresolved"}] * 35, self.sheet()["events"], "f")
        self.assertEqual((len(many), many[25]), (30, "  +12 more rows (the detail file has every row)"))

    def test_a_chinese_character_in_an_event_is_kept_in_the_file(self):
        self.events = [an_event("closes", DAY0 + DAY, "closes: \u5854 (id 1)")]
        self.run_main()
        self.assertEqual(self.sheet()["events"]["rows"][0]["text"], "closes: \u5854 (id 1)")

    def test_the_machines_clock_behind_the_newest_state(self):
        code, lines, _ = self.run_main(now=DAY0 + HOUR - 300)
        self.assertEqual((code, self.sheet()["clock_behind"]), (0, 300))
        self.assertIn("300 s behind", lines[0])
        code, lines, err = self.run_main(now=DAY0 + HOUR - 301)
        self.assertEqual((code, lines), (1, []))
        self.assertIn("is behind the newest state", err)

    def test_out(self):
        target = self.work.parent / "x" / "s.json"
        code, lines, _ = self.run_main("--acct", "one", "--out", str(target))
        self.assertEqual((code, lines[-1], target.is_file(), (self.work / "today").exists()), (0, f"detail: {target}", True, False))
        inside = Path(today.__file__).resolve().parent / "today_test_out.json"
        for bad in (target.parent, inside):
            self.assertEqual(self.run_main("--acct", "one", "--out", str(bad))[:2], (2, []))
        self.assertFalse(inside.exists())

    def test_no_roster_file_is_said(self):
        (self.work / "modes" / "state" / "roster-one.json").unlink()
        code, _, err = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("no roster file", err)

    def test_verify_all_equal(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(today_sheet.NO_BATTLE, None)
            code, lines, _ = self.run_main("--acct", "one", "--verify", tower=a_tower(1))
        self.assertEqual((code, lines[-1]), (0, "targets equal to the mode commands' own: 3 of 3"))
        self.assertEqual([a[3] for a, _ in self.children], list(today_sheet.MODES))
        for argv, env in self.children:
            self.assertEqual(argv[4:], [str(Path("/made-up/a")), "--date", "2024-10-04", "--show", "--acct", "one"])
            self.assertTrue(env[today_sheet.NO_BATTLE])

    def test_verify_a_closed_mode_is_named_and_not_compared(self):
        code, lines, _ = self.run_main("--acct", "one", "--verify", logins=[(LOGIN_MS, a_user(schedules=[schedule(900, OPENED)]))])
        self.assertEqual((code, lines[-2:]), (0, ["  legend-trial: closed, not compared",
                                                  "targets equal to the mode commands' own: 2 of 2"]))

    def test_verify_compares_the_open_floors_and_names_the_swept_ones(self):
        for limit, said in ((1, "floor 1"), (2, "floors 1 to 2")):
            with mock.patch.dict(SWEEP, {10: limit}):
                code, lines, _ = self.run_main("--acct", "one", "--verify")
            self.assertEqual((code, lines[-2:]), (0, [f"  dura: {said} compared as open, to be swept",
                                                      "targets equal to the mode commands' own: 3 of 3"]))

    def test_verify_at_the_cap(self):
        self.assertEqual(self.run_main("--acct", "one", "--verify", tower=a_tower(2))[1][-1],
                         "targets equal to the mode commands' own: 3 of 3")

    def test_verify_a_child_without_a_key_line(self):
        def run(argv, env):
            return (2, "usage\n") if argv[3] == "dura" else self.child(argv, env)
        code, lines, _ = self.run_main("--acct", "one", "--verify", run=run)
        self.assertEqual((code, lines[-2:]), (1, ["  dura: not read (exit 2)",
                                                  "targets equal to the mode commands' own: 2 of 3"]))

    def test_verify_a_child_that_fails_after_its_key_line_is_compared(self):
        code, lines, _ = self.run_main("--acct", "one", "--verify", run=lambda argv, env: (1, self.child(argv, env)[1]))
        self.assertEqual((code, lines[-1]), (0, "targets equal to the mode commands' own: 3 of 3"))

    def test_verify_another_target(self):
        def run(argv, env):
            code, text = self.child(argv, env)
            return code, text.replace("BossID 3102", "BossID 3103").replace("floors 1-2\n", "floors 1-3\n")
        code, lines, _ = self.run_main("--acct", "one", "--verify", run=run)
        self.assertEqual((code, lines[-1]), (1, "targets equal to the mode commands' own: 1 of 3"))
        self.assertIn("  dream-realm: the sheet has (31, 2, 3102, 920), the command (31, 2, 3103, 920)", lines)

    def test_verify_a_child_that_tried_a_battle(self):
        def run(argv, env):
            Path(env[today_sheet.NO_BATTLE]).write_text("a process outside the tests\n", encoding="utf-8")
            return self.child(argv, env)
        code, lines, _ = self.run_main("--acct", "one", "--verify", run=run)
        self.assertEqual((code, lines[-2:]), (1, ["  battles refused: 1", "targets equal to the mode commands' own: 3 of 3"]))


class RealData(unittest.TestCase):
    def open_towers(self, got):
        """[(UTC day, the towers its flags say are open)] of the logins and tower panels of the config's season."""
        season = today_sheet.read_legend(got.cfg)["season"]
        out = [(today_sheet._day(ms // 1000), {int(t) for t in user.tower.openTypes}) for ms, user in got.logins if user.tower.seasonType == season]
        with contextlib.redirect_stdout(io.StringIO()):
            dirs = modes.account_dirs([*got.folders, *modes.default_state(got.folders)], got.pool, got.key, got.logins[-1][1].uid)
        for d in dirs:
            for path in sorted(Path(d).glob("*_dn.bin")):
                for m in modes.lineup._messages(path, got.pool, got.key, "cs.Dn"):
                    if m.DESCRIPTOR.full_name == "cs.Dn" and m.WhichOneof("reply") == "tower" and m.tower.WhichOneof("body") == "openPanel" \
                            and m.tower.openPanel.seasonType == season:
                        out.append((today_sheet._day(m.svrMs // 1000), {int(x.tower.typ) for x in m.tower.openPanel.towerEntries if x.isOpen}))
        return out

    def test_the_sheet_resolves_or_says_why_for_every_registered_account(self):
        """No count is fixed: each row of the first day has its key or a reason, and every tower screen that was saved has open
        the towers that the weekdays name."""
        from gamelab import accounts as registry
        checked = 0
        for name in registry.load():
            try:
                got = info.load(NS(folders=today.default_folders(), acct=name))
            except info.Stop as e:
                self.skipTest(str(e))
            if not got.logins:
                continue
            checked += 1
            rows = today._targets(got, got.logins[-1], today._panel_replies(got, got.logins[-1][1]), int(time.time()), 1)
            with self.subTest(account=name):
                found, always = list(dict.fromkeys(r["mode"] for r in rows)), {*today_sheet.MODES, "legend-trial"}
                order = [*today_sheet.MODES, "legend-trial", "stellar-ascent", "primal-lord", "stage-line"]  # the others only while there is one to play
                self.assertEqual(found, [m for m in order if m in always or m in found])
                self.assertTrue(set(today_sheet.read_sweep(got.cfg)) >= set(modes.read_idol_config(got.cfg)[0]))
                rules = today_sheet.read_legend(got.cfg)["rules"]
                for when, is_open in self.open_towers(got):
                    self.assertEqual(is_open, {t for t, text in rules.items() if when.isoweekday() in today_sheet.weekdays(text)}, when)
                for row in rows:
                    self.assertNotEqual(today_sheet.row_key(row) is None, "why" not in row)
                    self.assertIsNone(re.search(str(got.logins[-1][1].uid), json.dumps(row)))
        if not checked:
            self.skipTest("no registered account with a login in the work folder")


if __name__ == "__main__":
    unittest.main()
