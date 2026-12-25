"""SRV-19: `tools/today_sheet.py`, `gamelab/web/today.py` and `tools.today sheet`.

Synthetic only: the logins and panel replies are plain values, the config readers of `tools.modes` are replaced by hand-made
tables, the saved teams are the made-up files of tests/test_web_modes.py, and the children of `--verify` are a function.
Every id, uid, name and time is invented."""
import contextlib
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
from tests.test_web_modes import HERO_A, HERO_B, hunt as hunt_file, lineup, roster_file
from tests import test_today as tt
from tools import info, modes, today, today_rows, today_sheet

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


def register(work, name):
    """The key file that makes `<work>/modes/<name>` an account (gamelab.web.modes.registered). Empty: only its name is read."""
    (work / "keys").mkdir()
    (work / "keys" / f"{name}.uid").touch()


def schedule(sid, opens, closes=0):
    return NS(id=sid, openTs=opens, closeTs=closes, modifiedActiveTs=0, modifiedDebriefTs=0, spanID=0)


def a_user(done=0, season_open=DAY0 - 19 * DAY, schedules=None):
    if schedules is None:
        schedules = [schedule(501, DAY0 - 8 * DAY), schedule(900, OPENED)]
    return NS(uid=UID, base=NS(enterSeasonTs=season_open), schedules=schedules,
              idolTower=NS(baseInfos=[NS(id=1, maxFinishedFloor=done)]))


def a_panel(calendar=((DAY0, 31), (DAY0 + DAY, 32)), entries=((31, 2, ()),), ms=PANEL_MS, season=SEASON):
    return NS(bossCalendars=[NS(startTs=t, bossGroup=g) for t, g in calendar], dreamBoss=NS(seasonType=season, groups=[
        NS(bossGroup=g, level=level, recvdDamageRewardIDs=list(got)) for g, level, got in entries])), ms, "f"


def a_tower(done, ms=PANEL_MS):
    return NS(trialBaseInfos=[NS(id=1, maxFinishedFloor=done)]), ms, "f"


def readers(std=None):
    """The three config readers of `tools.modes`, replaced."""
    stack = contextlib.ExitStack()
    for name, value in (("read_dream_config", lambda lua, group, season: (REALM.get(group), STD if std is None else std)),
                        ("read_hunt_config", lambda lua: (HUNT_ROWS, HUNT_WEEKS)),
                        ("read_idol_config", lambda lua: (PERIOD, FLOORS, [900]))):
        stack.enter_context(mock.patch.object(modes, name, value))
    stack.enter_context(mock.patch.object(today_sheet, "read_sweep", lambda lua: SWEEP))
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
                                      "levels": 3, "group": 31, "note": "", "source_ms": PANEL_MS})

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

    def test_the_progress_is_the_newer_of_login_and_panel(self):
        for ms, done, source in ((PANEL_MS, 1, PANEL_MS), (LOGIN_MS - 1, 0, LOGIN_MS), (LOGIN_MS, 0, LOGIN_MS)):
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

        def newest_reply(dirs, module, body, pool=None, key=None, usable=None, uid=None):
            print("4 folders left out")
            os.write(1, b"the game's Lua\n")
            return self.replies["dream-realm" if module == "dreamBoss" else "dura"]

        def child(argv, env):
            return self.child(argv, env) if run is None or argv[2] == "tools.almanac" else run(argv, env)

        load = info.Loaded("one", self.logins, None, tt.POOL, [Path("/made-up/a")], b"k")
        with readers(), mock.patch.object(info, "load", lambda args: setattr(self, "asked", args) or load), \
                mock.patch.object(modes, "newest_reply", newest_reply), \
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
            "  2024-10-04 Dream Realm: boss 3102, level 2 of 3, standard level 920; attempts 2 of 3: 2 billion damage (average of 3 test "
            "battles, not yet checked on fresh ones), r",
            "  2024-10-04 Dura's Trials: tower 1, floors 1 to 2; saved teams for 1 of 2, the next one floor 1: won 3 of 3 "
            "test battles, f",
            "  2024-10-04 Dream Hunt: week 2 of 3, group 62, standard level 72: no saved team",
            "  2024-10-06 00:00 UTC closes: Raid (id 9)",
            "events closing within 7 days: 1",
            "battle rows: 3 of 3 modes resolved; with a saved team for the day's target: 2 of 3",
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
        self.assertEqual((len(lines), lines[-2]),
                         (15, "battle rows: 3 of 3 modes resolved; with a saved team for the day's target: 0 of 3"))
        self.assertIn("(ASSUMED: cycle)", lines[8])

    def test_no_panel_and_a_closed_mode_are_counted_and_not_resolved(self):
        code, lines, _ = self.run_main("--acct", "one", "--days", "1", panel=None,
                                       logins=[(LOGIN_MS, a_user(schedules=[schedule(900, OPENED)]))])
        self.assertEqual(code, 0)
        self.assertEqual((lines[2], lines[4], lines[-2]), (
            "  2024-10-04 Dream Realm: not resolved: no Dream Realm panel reply in the folders read",
            "  2024-10-04 Dream Hunt: no Dream Hunt schedule is open",
            "battle rows: 1 of 3 modes resolved; with a saved team for the day's target: 0 of 1"))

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

    def test_the_sheet_file(self):
        self.put("r.json", lineup("dream-realm", 3102, 6e9, std=920))
        self.assertEqual(self.run_main()[0], 0)
        doc = self.sheet()
        self.assertEqual((doc["version"], doc["account"], doc["days"], doc["now"], doc["newest_login"], doc["next_daily"],
                          doc["next_weekly"]), (1, "one", 2, NOW, DAY0 + HOUR, DAY0 + DAY, tt.MON0))
        self.assertEqual([(r["mode"], r["date"]) for r in doc["rows"]],
                         [(m, f"2024-10-0{d}") for d in (4, 5) for m in today_sheet.MODES])
        self.assertNotIn("team", doc["rows"][0])  # the page joins at the time it is asked for
        self.assertEqual([r["name"] for r in doc["counters"]], ["T_Alpha", "T_Beta"])
        self.assertEqual(doc["events"]["rows"], [{"kind": "closes", "time": DAY0 + 2 * DAY, "type": "T", "id": 9,
                                                  "text": "closes: Raid (id 9)"}])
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
        self.assertEqual((code, lines[-3]), (1, "events closing within 7 days: not read (exit 3)"))
        self.assertEqual((self.sheet()["events"]["read"], self.sheet()["events"]["rows"], len(self.sheet()["rows"])), (False, [], 6))
        self.events_exit, self.events = 0, '{"events": [{}'
        self.assertEqual(self.run_main()[0], 1)
        self.assertEqual(self.sheet()["events"]["why"], "not read (JSONDecodeError)")

    def test_at_most_8_events_and_30_lines(self):
        self.events = [an_event("closes", DAY0 + n * HOUR, f"closes: E{n} (id {n})") for n in range(12)]
        self.events += [an_event("opens", DAY0, "opens: F"), an_event("season ends", DAY0, "the season ends")]
        _, lines, _ = self.run_main()
        self.assertEqual((len([x for x in lines if " closes: E" in x]), lines[-3]),
                         (8, "events closing within 7 days: 13 (5 not shown)"))
        self.assertFalse([x for x in lines if "opens: F" in x])
        _, lines, _ = self.run_main("--acct", "one", "--days", "7")
        self.assertEqual((len(lines), len([x for x in lines if " closes: E" in x])), (30, 4))
        many = today_sheet.sheet_lines(["a", "b"], [{"mode": "dura", "date": "2024-10-04", "why": "x"}] * 35, self.sheet()["events"], "f")
        self.assertEqual((len(many), many[26]), (30, "  +11 more rows (the detail file has every row)"))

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
        self.assertEqual((code, lines[-2:]), (0, ["  dream-hunt: closed, not compared",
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
    def test_the_sheet_resolves_or_says_why_for_every_registered_account(self):
        """No count is fixed: each row of the first day has its key or a reason."""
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
                self.assertEqual([r["mode"] for r in rows], list(today_sheet.MODES))
                self.assertTrue(set(today_sheet.read_sweep(got.cfg)) >= set(modes.read_idol_config(got.cfg)[0]))
                for row in rows:
                    self.assertNotEqual(today_sheet.row_key(row) is None, "why" not in row)
                    self.assertIsNone(re.search(str(got.logins[-1][1].uid), json.dumps(row)))
        if not checked:
            self.skipTest("no registered account with a login in the work folder")


if __name__ == "__main__":
    unittest.main()
