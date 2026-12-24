"""SIM-20: `tools.almanac` and `tools.almanac_rows`, the opening and closing rules, `check`,
`list` and what an event is about, the ledger, and `diff` of two packs.

Synthetic: every row, id, uid and time is made up, the messages are plain objects and the client's tables are
hand-written Lua tables in a bare runtime. `Real` runs `check` and `diff` on the work folder and skips without one."""
import contextlib
import io
import json
import os
import re
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from tools import almanac, info
from tools import almanac_rows as rows
from tools.almanac_rows import DAY, Labels, Sighting, close_time, explain, open_times

T0 = 20000 * DAY  # a midnight, UTC
NONE = {}


def open_row(schedules=(1,), kind=rows.BY_DATE, start=0, interval=0, days=0, expires=0, condition="true", enabled=True):
    return {"IsEnable": enabled, "ScheduleType": kind, "StartDate": start, "IntervalDays": interval, "StartDays": days,
            "ExpireTs": expires, "Condition": condition, "ScheduleIDs": tuple(schedules)}


def schedule_row(days=7, endless=False):
    return {"Type": 1, "EndDays": days, "IsEndless": endless, "ParamID": 1}


def tables(opens, schedules=None):
    return {"ScheduleOpen": dict(enumerate(opens, 101)), "Schedule": {1: schedule_row()} if schedules is None
            else schedules}


def login(entries=(), ids=(), season=0, revival=0, current=0, items=()):
    """A login: `entries` are (schedule id, open, close), `ids` the open rows listed, `items` (id, amount)."""
    return types.SimpleNamespace(
        items=[types.SimpleNamespace(tid=i, amount=n) for i, n in items],
        schedules=[types.SimpleNamespace(id=i, openTs=o, closeTs=c) for i, o, c in entries], scheduleOpenIDs=list(ids),
        base=types.SimpleNamespace(enterSeasonTs=season, currentSeason=current),
        revival=types.SimpleNamespace(openTs=revival))


def check(tabs, *logins):
    """(lines, good) of `check` over (time, login) pairs."""
    return rows.check_lines("one", tabs, list(logins), {1: "Arena"})


class OpenTimes(unittest.TestCase):
    def test_a_date_exactly_at_lo_and_at_hi(self):
        row = open_row(start=T0)
        for lo, hi, want in ((T0, T0 + 9, [T0]), (T0 - 9, T0, [T0]), (T0 + 1, T0 + 9, []), (T0 - 9, T0 - 1, [])):
            self.assertEqual(open_times(row, lo, hi, NONE), (want, ""))

    def test_an_interval_of_7_days_that_started_two_years_back(self):
        week, start = 7 * DAY, T0 - 104 * 7 * DAY
        row = open_row(start=start, interval=7)
        self.assertEqual(open_times(row, T0, T0 + 2 * week, NONE), ([T0, T0 + week, T0 + 2 * week], ""))
        self.assertEqual(open_times(row, T0 + 1, T0 + week - 1, NONE), ([], ""))
        self.assertEqual(open_times(row, start - week, start, NONE), ([start], ""))  # none before the start

    def test_no_date_and_no_days_opens_on_its_condition_and_is_not_dated(self):
        self.assertEqual(open_times(open_row(), 0, T0, NONE), ([], rows.NOT_DATED))
        self.assertEqual(open_times(open_row(kind=rows.BY_USER), 0, T0, NONE), ([], rows.USER))

    def test_a_disabled_row_is_no_event(self):
        self.assertEqual(open_times(open_row(start=T0, enabled=False), T0, T0, NONE), ([], rows.DISABLED))

    def test_days_after_an_anchor(self):
        row = open_row(kind=rows.BY_WAR_ZONE, days=8)
        self.assertEqual(open_times(row, T0, T0 + 9 * DAY, {rows.BY_WAR_ZONE: T0}), ([T0 + 8 * DAY], ""))
        self.assertEqual(open_times(row, T0, T0 + DAY, {rows.BY_WAR_ZONE: T0}), ([], ""))
        self.assertEqual(open_times(row, T0, T0, NONE), ([], rows.NOT_READ))
        self.assertEqual(open_times(open_row(kind=rows.BY_REVIVAL), 0, T0, {rows.BY_REVIVAL: 0}), ([], rows.EMPTY))

    def test_the_anchors_of_a_login(self):
        self.assertEqual(rows.anchors_of(login(season=T0 + 3601, revival=T0 + 5)),
                         {rows.BY_WAR_ZONE: T0, rows.BY_REVIVAL: T0 + 5})
        self.assertEqual(rows.anchors_of(types.SimpleNamespace()), {})
        for entered in (T0, T0 + DAY - 1):  # 00:00:00 and 23:59:59
            self.assertEqual(rows.anchors_of(login(season=entered))[rows.BY_WAR_ZONE], T0)

    def test_the_servers_opening_is_an_anchor_beside_the_user_record(self):
        row = open_row(kind=rows.BY_SERVER, days=2)
        for opened, want in ((T0 + 5, ([T0 + 5 + 2 * DAY], "")), (0, ([], rows.EMPTY))):
            anchors = rows.anchors_of(almanac.Login(login(season=T0), opened))
            self.assertEqual(anchors[rows.BY_WAR_ZONE], T0)
            self.assertEqual(open_times(row, T0, T0 + 9 * DAY, anchors), want)
        self.assertEqual(open_times(row, T0, T0 + 9 * DAY, rows.anchors_of(login())), ([], rows.NOT_READ))


    def test_a_login_that_lacks_an_anchor_field_prints_not_read(self):
        bare = types.SimpleNamespace(schedules=login([(1, T0, T0 + 7 * DAY)]).schedules, scheduleOpenIDs=[])
        for kind in (rows.BY_SERVER, rows.BY_WAR_ZONE, rows.BY_REVIVAL):
            lines, good = check(tables([open_row(kind=kind)]), (T0, bare))
            self.assertIn("open time stated by the pack: 0 of 1 (anchor not read 1)", lines)
            self.assertTrue(good)


class CloseTime(unittest.TestCase):
    def test_days_after_the_opening_or_no_end(self):
        self.assertEqual(close_time(T0, schedule_row(7)), T0 + 7 * DAY)
        self.assertEqual(close_time(T0, schedule_row(7, endless=True)), 0)


class Explain(unittest.TestCase):
    def why(self, opens, opened=T0, anchors=NONE):
        return explain(Sighting(1, opened, (0,), opened), tables(opens), anchors)

    def test_each_rule(self):
        self.assertEqual(self.why([open_row(start=T0)]), rows.DATE)
        self.assertEqual(self.why([open_row(start=T0 - 14 * DAY, interval=7)]), rows.INTERVAL)
        self.assertEqual(self.why([open_row(kind=rows.BY_WAR_ZONE, days=2)], anchors={rows.BY_WAR_ZONE: T0 - 2 * DAY}),
                         rows.ANCHOR)

    def test_each_reason(self):
        self.assertEqual(self.why([open_row(kind=rows.BY_USER)]), rows.USER)
        self.assertEqual(self.why([open_row(kind=rows.BY_SERVER)]), rows.NOT_READ)
        self.assertEqual(self.why([open_row(kind=rows.BY_REVIVAL)], anchors={rows.BY_REVIVAL: 0}), rows.EMPTY)
        self.assertEqual(self.why([open_row(schedules=(2,), start=T0)]), rows.NO_ROW)

    def test_a_schedule_listed_by_two_open_rows(self):
        two = [open_row(start=T0 - 30 * DAY), open_row(start=T0)]
        self.assertEqual(self.why(two), rows.DATE)
        self.assertEqual(self.why(two, opened=T0 + 1), rows.CONTRADICTION)

    def test_an_entry_whose_only_row_is_disabled(self):
        self.assertEqual(self.why([open_row(start=T0, enabled=False)]), rows.CONTRADICTION)

    def test_a_row_met_late_opens_at_its_start_date(self):
        tabs, late = tables([open_row(start=T0)]), T0 + 3 * DAY
        self.assertTrue(check(tabs, (T0 - 1, login()), (late, login([(1, T0, T0 + 7 * DAY)], [101])))[1])
        lines, good = check(tabs, (T0 - 1, login()), (late, login([(1, late, late + 7 * DAY)], [101])))
        self.assertFalse(good)
        self.assertIn("contradictions: 1", lines)


class Check(unittest.TestCase):
    def test_the_lines(self):
        tabs = tables([open_row(start=T0), open_row((2,), rows.BY_USER), open_row((3,), start=T0, enabled=False)],
                      {1: schedule_row(), 2: schedule_row(endless=True)})
        user = login([(1, T0, T0 + 7 * DAY), (2, T0 + 5, 0)], [101])
        lines, good = check(tabs, (T0 - DAY, login()), (T0 + DAY, user), (T0 + 2 * DAY, user))
        self.assertEqual(lines, [
            "one: 3 logins read",
            "rows read: 3, disabled 1",
            "close time by the rule: 2 of 2 (endless 1)",
            "open time stated by the pack: 1 of 2 (no anchor: by user 1)",
            "  by rule: date 1, interval 0, anchor 0",
            "dated rows in the login window that fired: 1 of 1 (pending 0, expired unmet 0, unexplained 0)",
            "contradictions: 0"])
        self.assertTrue(good)

    def test_an_entry_that_closes_exactly_at_the_logins_time(self):
        lines, good = check(tables([open_row(start=T0)]), (T0 + 7 * DAY, login([(1, T0, T0 + 7 * DAY)], [101])))
        self.assertIn("close time by the rule: 1 of 1 (endless 0)", lines)
        self.assertTrue(good)

    def test_no_end_on_a_row_that_is_not_endless(self):
        lines, good = check(tables([open_row(start=T0)]), (T0, login([(1, T0, 0)], [101])))
        self.assertIn("close time by the rule: 0 of 1 (endless 0)", lines)
        self.assertEqual(lines[-2:], ["contradictions: 1",
                                      f"  Arena (schedule 1): opened {T0}, closes 0, the rule gives {T0 + 7 * DAY}"])
        self.assertFalse(good)

    def test_two_logins_that_disagree_on_the_close_time(self):
        good = login([(1, T0, T0 + 7 * DAY)], [101])
        self.assertFalse(check(tables([open_row(start=T0)]), (T0, good), (T0 + 1, login([(1, T0, T0 + DAY)])))[1])

    def test_a_schedule_with_no_schedule_row(self):
        lines, good = check(tables([open_row(start=T0)], {2: schedule_row()}), (T0, login([(1, T0, T0)], [101])))
        self.assertIn("close time by the rule: 0 of 1 (endless 0; no Schedule row 1)", lines)
        self.assertTrue(good)

    def test_a_missing_row_is_newer_than_the_pack_only_from_a_login_with_an_id_above_the_packs(self):
        tabs = tables([], {1: schedule_row(), 5: schedule_row()})
        old, new = login([(2, T0, T0)]), login([(2, T0, T0), (3, T0, T0), (6, T0, T0)])
        for logins, text in ((((T0, old), (T0 + 1, new)), "newer than the pack 2; no Schedule row 1"),
                             (((T0, old),), "no Schedule row 1"),
                             (((0, new),), "no Schedule row 3")):
            self.assertIn(f" (endless 0; {text})", check(tabs, *logins)[0][2])

    def test_a_login_with_no_schedules_and_one_login_only(self):
        lines, good = check(tables([open_row(start=T0)]), (T0 + 1, login()))
        self.assertIn("close time by the rule: 0 of 0 (endless 0)", lines)
        self.assertIn("open time stated by the pack: 0 of 0", lines)
        self.assertTrue(good)

    def test_at_most_five_contradictions_are_named(self):
        opens = [open_row((i,), start=T0) for i in range(1, 8)]
        entries = [(i, T0, 0) for i in range(1, 8)]
        lines, _ = check(tables(opens, {i: schedule_row() for i in range(1, 8)}), (T0, login(entries)))
        self.assertEqual((lines[-7], lines[-1], len(lines)), ("contradictions: 7", "  +2 more", 13))


class Dated(unittest.TestCase):
    def judge(self, row, *logins):
        what, late = rows.judge_dated(tables([row]), list(logins))
        return dict(what), len(late)

    def test_a_disabled_row_inside_the_window_is_not_counted(self):
        self.assertEqual(self.judge(open_row(start=T0, enabled=False), (T0 - 1, login()), (T0 + 1, login())), ({}, 0))

    def test_a_row_outside_the_window_is_not_counted(self):
        for start in (T0 - 2, T0 + 2):
            self.assertEqual(self.judge(open_row(start=start), (T0 - 1, login()), (T0 + 1, login())), ({}, 0))

    def test_not_listed_before_and_after_its_expiry(self):
        seen = [(T0, login()), (T0 + 5, login())]
        for expires, condition, want in ((T0 + 6, "true", rows.PENDING), (T0 + 5, "f(1)", rows.UNMET),
                                         (T0 + 5, "false", rows.UNMET), (T0 + 5, "true", rows.UNEXPLAINED)):
            row = open_row(start=T0, expires=expires, condition=condition)
            self.assertEqual(self.judge(row, *seen), ({want: 1}, 0))
        self.assertFalse(check(tables([row]), *seen)[1])  # an unexplained row

    def test_expire_0_is_never_expired(self):
        row = open_row(start=T0, expires=0)
        self.assertEqual(self.judge(row, (T0, login()), (T0 + 900 * DAY, login())), ({rows.PENDING: 1}, 0))

    def test_first_listed_after_its_expiry_is_a_contradiction(self):
        row = open_row(start=T0, expires=T0 + 5)
        self.assertEqual(self.judge(row, (T0, login()), (T0 + 5, login()), (T0 + 6, login(ids=[101]))),
                         ({rows.FIRED: 1}, 1))
        self.assertEqual(self.judge(row, (T0, login()), (T0 + 6, login(ids=[101]))), ({rows.FIRED: 1}, 0))


class Ahead(unittest.TestCase):
    """`ahead` and its lines at T0, a midnight."""
    COND = "f(1)"

    def tables(self, *opens, days=7, heroes=(), seasons=(), phases=()):
        """`heroes` are (id, release, wish) of enabled heroes, `seasons` (id, close), `phases` ((season, n), close)."""
        return {"ScheduleOpen": dict(enumerate(opens, 101)), "Schedule": {i: schedule_row(days) for i in range(1, 6)},
                "Unit": {h[0]: {"UnitType": rows.HERO, "Enable": True, "Script": "x"} for h in heroes},
                "UnitTime": {h[0]: {"EnableTime": h[1], "WishHeroTime": h[2]} for h in heroes}, "Item": {},
                "Season": {i: {"CloseTs": c} for i, c in seasons},
                "SeasonPhase": {i: {"CloseTs": c} for i, c in phases}}

    def ahead(self, tabs, user=None, days=45, now=T0, at=None):
        self.events = rows.ahead(tabs, {1: "Arena"}, now, days, (now if at is None else at, user) if user else None)
        return [(e.kind, (e.time - T0) / DAY, e.id) for e in self.events]

    def lines(self, tabs, user=None, days=45, now=T0, labels=Labels(), at=None):
        self.ahead(tabs, user, days, now, at)
        return rows.list_lines("one", self.events, now, days, (now, user) if user else None, labels,
                               len(rows.unreleased(tabs)), (["detail: x"], "pack p read t"))

    def test_the_days_between_are_those_of_the_utc_dates(self):
        late = T0 + DAY - 60  # 23:59
        for ts, want in ((late, "today"), (T0, "today"), (late + 120, "tomorrow"), (T0 - 1, "yesterday"),
                         (T0 + 2 * DAY, "in 2 days"), (T0 - DAY - 1, "2 days ago")):
            self.assertEqual(rows.days_from(ts, late), want)

    def test_days_0_1_and_400(self):
        tabs = self.tables(open_row(start=T0), open_row((2,), start=T0 + DAY), open_row((3,), start=T0 + 400 * DAY),
                           open_row((4,), start=T0 + 400 * DAY + 1))
        first, second = (rows.OPENS, 0, 1), (rows.OPENS, 1, 2)
        self.assertEqual(self.ahead(tabs, days=0), [first])
        self.assertEqual(self.ahead(tabs, days=1), [first, second])
        self.assertEqual(self.ahead(tabs, days=400), [first, second, (rows.CLOSES, 7, 1), (rows.CLOSES, 8, 2),
                                                      (rows.OPENS, 400, 3)])

    def test_before_the_first_dated_row_and_with_no_login(self):
        lines = self.lines(self.tables(open_row(start=T0 + 50 * DAY)), days=45)
        self.assertIn("no login at or before that time", lines[0])
        self.assertEqual(lines[-1], "ahead: 0 rows; pack p read t")

    def test_a_row_that_opens_and_closes_inside_the_window_is_two_lines(self):
        lines = self.lines(self.tables(open_row(start=T0 + DAY)), login())
        self.assertEqual(lines[2:4], [
            "  2024-10-05 00:00 UTC, tomorrow: opens: Arena, until 2024-10-12 00:00 UTC (id 1)",
            "  2024-10-12 00:00 UTC, in 8 days: closes: Arena (id 1)"])
        self.assertFalse(any(rows.NOT_EVALUATED in line for line in lines))
        self.assertEqual(lines[-1], "ahead: 2 rows; pack p read t")

    def test_a_condition_that_is_not_evaluated_is_marked_and_a_false_one_is_no_event(self):
        zone = [open_row((i,), start=T0 + DAY, condition="IsUserInEp(1) and IsZoneUnlocked(1,1)") for i in (1, 2)]
        lines = self.lines(self.tables(*zone, open_row((3,), start=T0 + DAY, condition="false")), login(), days=1)
        self.assertEqual([x.endswith(f"({rows.NOT_EVALUATED})") for x in lines[2:4]], [True, True])
        self.assertTrue(any(x.startswith(f"{rows.NOT_EVALUATED}: ") for x in lines))
        self.assertEqual(lines[-1], "ahead: 2 rows; pack p read t")

    def test_a_disabled_row_is_not_listed_even_when_the_login_lists_its_id(self):
        off = [open_row(start=T0 + DAY, enabled=False), open_row(start=T0 - DAY, expires=T0 + DAY, enabled=False)]
        for ids in ((), (101, 102)):
            self.assertEqual(self.ahead(self.tables(*off), login(ids=ids)), [])

    def test_an_opening_the_login_already_lists_is_not_listed_again(self):
        self.assertEqual(self.ahead(self.tables(open_row(start=T0)), login([(1, T0, T0 + 7 * DAY)], [101])),
                         [(rows.CLOSES, 7, 1)])

    def test_an_id_listed_with_no_entry_prints_nothing(self):
        row = open_row(start=T0 - 9 * DAY, expires=T0 + DAY)  # opened and closed again
        self.assertEqual(self.ahead(self.tables(row), login(ids=[101])), [])

    def test_open_now_comes_from_the_entries_and_their_close_time(self):
        user = login([(1, T0 - 7 * DAY, T0), (2, T0 - DAY, 0), (3, T0 - DAY, T0 + 1)], [101, 102, 103, 104, 105])
        self.assertEqual(self.lines(self.tables(), user)[1], "open now by that login: 2 events, 1 of them with no end")

    def test_a_row_that_comes_back_is_listed_again_though_its_id_is_listed(self):
        row = open_row(start=T0 - 7 * DAY, interval=7, condition=self.COND)
        user = login([(1, T0, T0 + 7 * DAY)], [101])  # only this occurrence is left out
        self.assertEqual(self.ahead(self.tables(row), user, days=14),
                         [(rows.CLOSES, 7, 1), (rows.OPENS, 7, 1), (rows.CLOSES, 14, 1), (rows.OPENS, 14, 1)])
        lines = self.lines(self.tables(row), user, days=14)
        self.assertEqual(sum("again every 7 days" in x for x in lines), 1)
        self.assertTrue(any(x.startswith("not printed: 2 later") for x in lines))
        self.assertEqual(lines[-1], "ahead: 4 rows; pack p read t")

    def test_a_row_that_never_opened_and_still_can(self):
        def may(row, user, at=None):
            return self.ahead(self.tables(row), user, days=0, at=at)

        row = open_row((1, 2), start=T0 - 3 * DAY, expires=T0 + 60 * DAY, condition=self.COND)
        self.assertEqual(may(row, login()), [(rows.MAY_OPEN, 60, 101)])  # once for its two schedules
        text = rows.event_text(self.events[0])
        self.assertIn("may still open until 2024-12-03 00:00 UTC: Arena", text)
        self.assertIn("back-dated to 2024-10-01 00:00 UTC", text)
        self.assertNotIn("open already", text)
        # the login is older than its start: open by the calendar
        self.assertEqual(may(row, login(), at=T0 - 4 * DAY), [(rows.OPENED, -3, 1), (rows.OPENED, -3, 2)])
        self.assertEqual(may(row, login(ids=[101])), [])
        self.assertEqual(may(row, None), [])  # no login: nothing is known about it
        for expires in (0, T0):
            self.assertEqual(may(open_row(start=T0 - 3 * DAY, expires=expires), login()), [])

    def test_heroes(self):
        tabs = self.tables(heroes=((7, T0 + DAY, T0 + 99 * DAY), (8, T0 - 9 * DAY, T0 + 2 * DAY)))
        tabs["Unit"].update({9: {"UnitType": rows.HERO, "Enable": False, "Script": "x"},
                             10: {"UnitType": rows.HERO, "Enable": False, "Script": None},
                             11: {"UnitType": 3, "Enable": False, "Script": "x"}})
        tabs["UnitTime"][11] = {"EnableTime": T0 + DAY, "WishHeroTime": T0 + DAY}
        lines = self.lines(tabs, login(), labels=Labels({8: "Eight"}))
        self.assertEqual(lines[2:5], ["  2024-10-05 00:00 UTC, tomorrow: hero 7 is released",
                                      "  2024-10-06 00:00 UTC, in 2 days: Eight can be put on the wish list",
                                      "not dated: 1 heroes in the pack and not released"])

    def test_items_that_end(self):
        tabs = self.tables()
        end = T0 + 2 * DAY
        tabs["Item"] = {i: {"FadeType": kind, "FadeParam": at} for i, kind, at in (
            (1, 7, end), (2, 7, end), (3, 7, end), (4, 1, end), (5, 3, end), (6, 8, end), (7, None, 0), (8, 7, T0 - 1),
            (9, 7, T0 + 46 * DAY))}
        bag = login(items=[(1, 3), (3, 0), *((i, 1) for i in range(4, 11))])  # 2 not in the bag, 3 used up, 10 no row
        self.assertEqual(self.ahead(tabs, bag), [(rows.EXPIRES, 2, 1)])
        self.assertEqual(rows.event_text(self.events[0]), "item 1 expires")
        self.assertEqual(self.lines(tabs, bag, labels=Labels(items={1: "Ticket"}))[2],
                         "  2024-10-06 00:00 UTC, in 2 days: Ticket (item 1) expires")
        self.assertEqual(self.ahead(tabs, bag, days=2), [(rows.EXPIRES, 2, 1)])
        self.assertEqual(self.ahead(tabs, bag, days=1), [])
        self.assertEqual(self.ahead(tabs), [])  # no login, no bag

    def test_the_ends_of_the_logins_season_and_of_its_phases_but_the_last(self):
        tabs = self.tables(seasons=((5, T0 + 9 * DAY), (6, T0 + 8 * DAY)),
                           phases=(((5, 3), T0 + 9 * DAY - 1), ((5, 1), T0 - DAY), ((5, 2), T0 + 5 * DAY - 1),
                                   ((6, 1), T0 + DAY), ((6, 2), T0 + 2 * DAY)))
        lines = self.lines(tabs, login(current=5))
        self.assertEqual(lines[2:4], ["  2024-10-08 23:59 UTC, in 4 days: phase 2 of the season ends",
                                      "  2024-10-13 00:00 UTC, in 9 days: the season ends"])
        self.assertEqual(lines[-1], "ahead: 2 rows; pack p read t")

    def test_a_row_that_comes_back_and_opened_after_the_login_is_open_now(self):
        row = open_row(start=T0 - 14 * DAY, interval=7)
        now, opened = T0 + 3 * DAY, (rows.OPENED, 0, 1)
        self.assertEqual(self.ahead(self.tables(row), login(), days=1, now=now, at=T0 - DAY), [opened])
        self.assertEqual(rows.event_rows(self.events, now)[0], [
            "  2024-10-04 00:00 UTC, 3 days ago: open now by the calendar: Arena, until 2024-10-11 00:00 UTC; opened "
            "after the login (id 1)"])
        self.assertEqual(self.ahead(self.tables(row), login(), days=1, now=now, at=T0), [])  # the login knows better
        entry = login([(1, T0, T0 + 7 * DAY)])
        self.assertEqual(self.ahead(self.tables(row), entry, days=1, now=now, at=T0 - DAY), [])
        self.assertEqual(self.ahead(self.tables(row, days=3), login(), days=1, now=now, at=T0 - DAY), [])  # just closed
        self.assertEqual(self.ahead(self.tables(row), None, days=1, now=now), [])
        self.assertEqual(self.ahead(self.tables(row), login(), days=0, now=T0, at=T0 - DAY), [(rows.OPENS, 0, 1)])

    def test_a_dated_row_that_opened_after_the_login_is_open_now(self):
        row, now = open_row(start=T0), T0 + 3 * DAY  # no expiry
        self.assertEqual(self.ahead(self.tables(row), login(), now=now, at=T0 - DAY),
                         [(rows.OPENED, 0, 1), (rows.CLOSES, 7, 1)])
        self.assertIn("opened after the login", rows.event_text(self.events[0]))
        self.assertEqual(self.ahead(self.tables(row), login(ids=[101]), now=now, at=T0 - DAY), [])
        self.assertEqual(self.ahead(self.tables(row), login(), now=now, at=T0), [])
        self.assertEqual(self.ahead(self.tables(row), login(), now=T0 + 7 * DAY, at=T0 - DAY), [])  # closed again

    def test_one_line_for_one_kind_at_one_time_and_at_most_40_lines(self):
        same = self.lines(self.tables(open_row((1,), start=T0), open_row((1, 1), start=T0)), days=1)
        self.assertTrue(same[1].endswith("(id 1, 1, 1)"), same)
        tabs = self.tables(*[open_row(start=T0 + n * 60) for n in range(50)])
        lines = self.lines(tabs, login(), days=1)
        self.assertEqual(len(lines), 40)
        shown = sum(": opens: " in x for x in lines)
        self.assertIn(f"  +{50 - shown} more", lines)

    def test_types_in_words(self):
        self.assertEqual([rows.words(t) for t in ("TavernPool", "BossRace", "type 99", "?")],
                         ["Recruitment pool", "Boss race", "Type 99", "?"])
        self.assertEqual([rows.title(*x) for x in (("BossRace", "Big Hunt"), ("Mall", "Red Box"), ("Mall", ""))],
                         ["Big Hunt", "Red Box (shop offer)", "Shop offer"])


class About(unittest.TestCase):
    """What a schedule is about, by its parameter."""
    TABLES = {"HeroUpReward": {1: {"HeroID": 7}}, "TavernPool": {1: {"TavernUpHeroID": 8}, 2: {"TavernUpHeroID": 0}},
              "GRaid": {1: {"GRaidMapID": 3, "StdLvID": 40}, 2: {"GRaidMapID": 4, "StdLvID": 41}},
              "GymChallenge": {30: {}}, "TowerRaid": {5: {}}, "MallSchedule": {77: {}}, "FishMarketConfig": {1: {}},
              "GymChallengeBattle": {(30, s, f): {"BattleGroupID": 10 * s + f} for s in (1, 2, 3) for f in (1, 2)},
              "EliteChallenge": {(1, 1): {"BattleGroupID": 11}, (1, 2): {"BattleGroupID": 99}}}

    def about(self, type_name, param, sid=77):
        return rows.about(type_name, sid, param, self.TABLES, {7: "Seven"}, {3: "Meadow", 4: ""},
                          {11, 12, 21, 22, 31, 32})

    def test_each_resolver(self):
        for type_name, param, want in (
                ("HeroUpReward", 1, "Seven"), ("TavernPool", 1, "hero 8"), ("TavernPool", 2, ""),
                ("GRaid", 1, "map Meadow"), ("GRaid", 2, "map 4"),
                ("TowerRaid", 5, "raid 5"),
                ("GymChallenge", 30, "enemy in the pack: 6 of 6 groups"),
                ("EliteChallenge", 1, "enemy in the pack: 1 of 2 groups"), ("FishMarket", 1, "")):
            self.assertEqual(self.about(type_name, param)[:2], (True, want), type_name)
        self.assertEqual(self.about("GRaid", 1)[2], "level row 40")  # for the detail file only

    def test_the_shop_offers_go_by_the_schedules_own_id(self):
        self.assertEqual(self.about("Mall", 0), (True, "", ""))
        self.assertFalse(self.about("Mall", 77, sid=1)[0])

    def test_a_parameter_with_no_row(self):
        self.assertEqual(self.about("GRaid", 9), (False, "parameter 9, not described in the pack", ""))

    def test_a_type_with_no_table_and_one_the_enum_lacks(self):
        for type_name in ("WzArena", "type 99"):
            self.assertEqual(self.about(type_name, 9), (False, "parameter 9", ""))

    def test_types_that_carry_no_parameter(self):
        self.assertEqual({self.about(t, 0) for t in rows.NO_PARAMETER}, {(None, "", "no parameter")})

    def test_the_tables_a_type_needs(self):
        self.assertEqual(rows.param_spec(["GymChallenge", "GuildWar", "Maze", "type 99"]),
                         {"GymChallenge": (), "GymChallengeBattle": ("BattleGroupID",), "GuildWarSpan": ()})
        self.assertEqual((len(rows.PARAM_TABLES), sum(k == v for k, v in rows.PARAM_TABLES.items())), (26, 20))

    def test_a_name_that_already_says_it(self):
        event = rows.Event(rows.CLOSES, T0, 1, "TavernPool", 1, "", {})
        for name, want in (("Seven Up", "closes: Seven Up (id 1)"), ("Sale", "closes: Sale - Seven (id 1)")):
            self.assertEqual(rows.event_text(event, Labels({}, {1: name}, {1: "Seven"})), want)


class Ledger(unittest.TestCase):
    """`forecast`'s records and `score`'s verdicts. The forecasts are written at T0."""
    STAMP = {"acct": "one", "pack": "aa", "read": T0, "clock": T0}

    def records(self, *opens, days=45, user=None, have=(), written=T0, **stamp):
        tabs = {"ScheduleOpen": dict(enumerate(opens, 101)), "Schedule": {1: schedule_row()}, "Unit": {},
                "UnitTime": {}, "Season": {}, "SeasonPhase": {}, "Item": {}}
        events = rows.ahead(tabs, {1: "Arena"}, written, days, (written - DAY, user) if user else None)
        self.opens = tabs["ScheduleOpen"]
        new, self.known, self.refused = rows.new_records(events, have, written, **{**self.STAMP, **stamp})
        return rows.parse_ledger("".join(json.dumps(r) + "\n" for r in new))[0]

    def judge(self, record, *logins, now=T0 + 99 * DAY, opens=None):
        """The verdict by the table `opens`, by default the one of the last `records`."""
        return rows.judge_record(record, list(logins), now, self.opens if opens is None else opens)

    def verdict(self, record, *logins, **more):
        return self.judge(record, *logins, **more)[0]

    def test_a_row_met_three_days_late_is_true(self):
        record = self.records(open_row(start=T0 + DAY, expires=T0 + 9 * DAY))[0]
        late = login([(1, T0 + DAY, T0 + 8 * DAY)], [101])
        self.assertEqual(self.verdict(record, (T0 + 2 * DAY, login()), (T0 + 4 * DAY, late)), rows.TRUE)

    def test_a_listed_row_shows_that_it_opened_and_not_when(self):
        record = self.records(open_row(start=T0 + DAY, expires=T0 + 9 * DAY))[0]
        for day in (2, 40):
            self.assertEqual(self.judge(record, (T0 + day * DAY, login(ids=[101]))), (rows.UNSEEN, rows.NO_TIME))

    def test_a_date_that_is_wrong_by_some_days_is_never_true(self):
        real = login([(1, T0 + 9 * DAY, T0 + 16 * DAY)], [101])
        for shift, want in ((-1, rows.FALSE), (0, rows.TRUE), (1, rows.FALSE), (3, rows.FALSE)):
            record = self.records(open_row(start=T0 + (9 + shift) * DAY))[0]
            self.assertEqual(self.verdict(record, (T0 + 13 * DAY, real)), want, shift)
            self.assertEqual(self.verdict(record, (T0 + 40 * DAY, login(ids=[101]))), rows.UNSEEN, shift)

    def test_a_missing_row_is_false_only_by_a_login_inside_its_span(self):
        for condition, want in (("true", rows.FALSE), ("f(1)", rows.WAITING)):
            record = self.records(open_row(start=T0 + DAY, expires=T0 + 9 * DAY, condition=condition))[0]
            inside, late = (T0 + 8 * DAY - 1, login()), (T0 + 9 * DAY, login())
            self.assertEqual(self.verdict(record, now=T0 + 8 * DAY - 1), rows.WAITING)
            self.assertEqual(self.judge(record), (rows.UNSEEN, rows.NO_LOGIN))
            self.assertEqual(self.judge(record, (T0 + 8 * DAY, login()), late), (rows.UNSEEN, rows.NO_LOGIN))
            self.assertEqual(self.verdict(record, inside, now=T0 + 8 * DAY - 1), want)
        self.assertEqual(self.judge(record, inside, late), (rows.UNSEEN, rows.NOT_EVALUATED))

    def test_a_login_after_the_expiry_and_before_the_close_proves_nothing(self):
        record = self.records(open_row(start=T0 + DAY, expires=T0 + 3 * DAY))[0]
        self.assertEqual(self.judge(record, (T0 + 3 * DAY, login())), (rows.UNSEEN, rows.NO_LOGIN))
        self.assertEqual(self.verdict(record, (T0 + 3 * DAY - 1, login())), rows.FALSE)

    def test_a_row_that_may_still_open_is_never_false(self):
        record = self.records(open_row(start=T0 - 2 * DAY, expires=T0 + 9 * DAY), user=login())[-1]
        self.assertEqual(record["kind"], rows.MAY_OPEN)
        self.assertEqual(self.verdict(record, (T0 + DAY, login())), rows.WAITING)
        self.assertEqual(self.judge(record, (T0 + DAY, login()), (T0 + 9 * DAY, login())),
                         (rows.UNSEEN, rows.NOT_OPENED))
        self.assertEqual(self.verdict(record, (T0 + DAY, login(ids=[101]))), rows.TRUE)

    def test_a_wrong_open_time_is_false_though_the_row_is_listed(self):
        record = self.records(open_row(start=T0 + DAY))[0]
        self.assertEqual(self.verdict(record, (T0 + 60, login(ids=[101])), (T0 + DAY, login(ids=[101]))), rows.FALSE)
        moved = login([(1, T0 + DAY + 60, T0 + 9 * DAY)], [101])
        self.assertEqual(self.verdict(record, (T0 + 2 * DAY, moved)), rows.FALSE)

    def test_an_entry_seen_after_the_span_is_another_opening(self):
        record = self.records(open_row(start=T0 + DAY))[0]
        again = login([(1, T0 + 19 * DAY, T0 + 26 * DAY)], [101])
        self.assertEqual(self.judge(record, (T0 + 20 * DAY, again)), (rows.UNSEEN, rows.NO_TIME))

    def test_an_entry_of_another_row_of_the_schedule_makes_no_forecast_false(self):
        older, newer = open_row(start=T0 + DAY), open_row(start=T0 + 5 * DAY)
        opens = {101: older, 102: newer}
        first, second = [r for r in self.records(older, newer) if r["kind"] == rows.OPENS]
        close = [r for r in self.records(older, newer) if r["kind"] == rows.CLOSES][1]
        old = (1, T0 + DAY, T0 + 8 * DAY)
        listed, not_listed = (T0 + 6 * DAY, login([old], [101, 102])), (T0 + 6 * DAY, login([old], [101]))
        self.assertEqual(self.verdict(first, listed, opens=opens), rows.TRUE)
        self.assertEqual(self.judge(second, listed, opens=opens), (rows.UNSEEN, rows.NO_TIME))
        self.assertEqual(self.judge(second, not_listed, opens=opens), (rows.UNSEEN, rows.OTHER))
        self.assertEqual(self.judge(close, listed, opens=opens), (rows.UNSEEN, rows.NOT_SHOWN))
        moved = (T0 + 6 * DAY, login([(1, T0 + 5 * DAY + 60, 0)], [101, 102]))  # no row gives this time
        self.assertEqual([self.verdict(r, moved, opens=opens) for r in (second, close)], [rows.FALSE] * 2)
        for r in (second, close):  # its own row, moved by a newer pack, is no other opening
            again = {**opens, 102: open_row(start=T0 + 5 * DAY + 60)}
            self.assertEqual(self.verdict(r, moved, opens=again), rows.FALSE)

    def test_a_forecast_whose_own_row_is_not_in_the_table_is_not_false_by_a_moved_time(self):
        opens = {101: open_row(start=T0 + DAY), 102: open_row(start=T0 + 5 * DAY, condition="f(1)")}
        mine = [r for r in self.records(*opens.values()) if r["detail"]["row"] == 102]
        self.assertEqual([r["kind"] for r in mine], [rows.OPENS, rows.CLOSES])
        seen = (T0 + 6 * DAY, login([(1, T0 + DAY, T0 + 8 * DAY)], [101]))
        for r, reason in zip(mine, (rows.NOT_EVALUATED, rows.NOT_SHOWN)):
            self.assertEqual(self.judge(r, seen, opens=opens), (rows.UNSEEN, reason))
            self.assertEqual(self.judge(r, seen, opens=NONE), (rows.UNSEEN, rows.NO_OPEN_ROW))
            self.assertEqual(self.verdict(r, seen, opens={102: opens[102]}), rows.FALSE)  # no row explains the entry

    def test_a_closing_a_login_gave_is_not_judged_by_another_opening(self):
        close = {**self.records(open_row(start=T0 + DAY))[1], "rule": "", "detail": {"opens": T0 + DAY}}
        other = (T0 + 3 * DAY, login([(1, T0 + 2 * DAY, T0 + 9 * DAY)]))
        self.assertEqual(self.judge(close, other), (rows.UNSEEN, rows.NOT_SHOWN))

    def test_a_login_exactly_at_the_opening_may_list_the_row(self):
        record = self.records(open_row(start=T0 + DAY))[0]
        self.assertEqual(self.judge(record, (T0 + DAY, login(ids=[101]))), (rows.UNSEEN, rows.NO_TIME))
        self.assertEqual(self.verdict(record, (T0 + DAY - 1, login(ids=[101]))), rows.FALSE)

    def test_a_login_at_the_expiry_settles_it_before_the_close(self):
        for condition, reason in (("true", rows.NO_LOGIN), ("f(1)", rows.NOT_EVALUATED)):
            record = self.records(open_row(start=T0 + DAY, expires=T0 + 3 * DAY, condition=condition))[0]
            at = T0 + 3 * DAY
            self.assertEqual(self.judge(record, (at, login()), now=at), (rows.UNSEEN, reason))
            self.assertEqual(self.verdict(record, now=at), rows.WAITING)

    def test_an_occurrence_is_judged_inside_its_span(self):
        for condition, want in (("true", rows.FALSE), ("f(1)", rows.UNSEEN)):
            record = self.records(open_row(start=T0 - 6 * DAY, interval=7, condition=condition), days=1)[0]
            entry = login([(1, T0 + DAY, T0 + 8 * DAY)], [101])
            self.assertEqual(self.verdict(record, (T0 + 8 * DAY - 1, entry)), rows.TRUE)
            self.assertEqual(self.verdict(record, (T0 + 2 * DAY, login(ids=[101]))), want)  # its id says nothing
            self.assertEqual(self.verdict(record, (T0 + 8 * DAY, login())), rows.UNSEEN)
            self.assertEqual(self.verdict(record, now=T0 + 2 * DAY), rows.WAITING)

    def test_a_closing_is_judged_on_the_close_time(self):
        close = self.records(open_row(start=T0 + DAY))[1]
        self.assertEqual(close["kind"], rows.CLOSES)
        for closes, want in ((T0 + 8 * DAY, rows.TRUE), (T0 + 9 * DAY, rows.FALSE)):
            self.assertEqual(self.verdict(close, (T0 + 2 * DAY, login([(1, T0 + DAY, closes)]))), want)
        self.assertEqual(self.judge(close, (T0 + 20 * DAY, login(ids=[101]))), (rows.UNSEEN, rows.NO_LOGIN))
        one, other = (login([(1, T0 + DAY, T0 + n * DAY)]) for n in (8, 9))  # two logins that disagree
        self.assertEqual(self.verdict(close, (T0 + 2 * DAY, one), (T0 + 3 * DAY, other)), rows.FALSE)

    def test_a_closing_whose_opening_moved_is_false(self):
        close = self.records(open_row(start=T0 + 10 * DAY))[1]
        moved = login([(1, T0 + 11 * DAY, T0 + 18 * DAY)], [101])
        self.assertEqual(self.judge(close, (T0 + 15 * DAY, moved)),
                         (rows.FALSE, f"a login gives the open time {T0 + 11 * DAY}"))
        self.assertEqual(self.judge(close, (T0 + 17 * DAY, moved)), (rows.UNSEEN, rows.NO_LOGIN))  # not in its span

    def test_the_overlapping_occurrence_of_a_row_that_comes_back_is_no_moved_opening(self):
        row = open_row(start=T0 + DAY, interval=5)  # it is open for 7 days
        close = next(r for r in self.records(row, days=20) if r["kind"] == rows.CLOSES
                     and r["detail"]["opens"] == T0 + 6 * DAY)
        for opened, want in ((T0 + DAY, rows.UNSEEN), (T0 + 2 * DAY, rows.FALSE)):
            seen = (T0 + 7 * DAY, login([(1, opened, opened + 7 * DAY)]))
            self.assertEqual(self.verdict(close, seen, opens={101: row}), want)

    def test_only_a_later_login_is_evidence_and_a_time_ahead_is_not_due(self):
        record = self.records(open_row(start=T0, expires=0))[0]
        self.assertEqual(self.verdict(record, (T0, login([(1, T0, 0)], [101])), now=T0 + DAY), rows.WAITING)
        self.assertEqual(self.verdict(record, now=T0 - 1), rows.LATER)

    def test_a_hero_time_is_shown_by_no_login(self):
        record = {**self.records(open_row(start=T0))[0], "kind": rows.RELEASED, "rule": "", "detail": {}}
        self.assertEqual(self.verdict(record, (T0 + DAY, login())), rows.UNSEEN)
        self.assertEqual(self.verdict({**record, "kind": rows.EXPIRES}, (T0 + DAY, login())), rows.UNSEEN)

    def test_a_back_test_is_counted_apart_from_a_real_forecast(self):
        row, seen = open_row(start=T0 + DAY), [(T0 + 2 * DAY, login([(1, T0 + DAY, T0 + 8 * DAY)]))]
        early = self.records(row, days=1, pack="aa", clock=T0)  # run at the time it is written as of
        late = self.records(row, days=1, pack="bb", clock=T0 + 1)
        ahead = self.records(open_row(start=T0 + 9 * DAY), days=9, pack="cc", clock=T0 + 1)[:1]
        self.assertEqual([rows.back_test(r) for r in early + late + ahead], [False, True, True])

        def last(records):
            return rows.score_lines("one", records, 0, seen, T0 + 3 * DAY, NONE)[0][-3:]

        self.assertEqual(last(early + late + ahead), [
            "  written ahead of time: due 1: true 1, false 0, not observable 0; pending 0, not due yet 0",
            "  back-tests: due 1: true 1, false 0, not observable 0; pending 0, not due yet 1",
            "forecasts due 2: true 2, false 0, not observable 0; pending 0"])
        self.assertIn("ahead of time: due 0: true 0,", last(late)[0])  # a back-test adds nothing to the real count

    def test_a_back_test_does_not_hide_a_real_forecast(self):
        row = open_row(start=T0 + DAY)

        def write(have, clock):
            new = self.records(row, days=1, have=have, clock=clock)
            return new, self.known

        real, past = write([], T0)[0], write([], T0 + 1)[0]
        self.assertEqual(write(past, T0), (real, 0))  # a back-test, then a real one
        for have, clock in ((real, T0 + 1), (real, T0), (past, T0 + 1), (past + real, T0), (past + real, T0 + 1)):
            self.assertEqual(write(have, clock), ([], 1))

    def test_an_event_with_both_records_is_judged_once_as_the_real_one(self):
        row = open_row(start=T0 + DAY)
        seen = [(T0 + 2 * DAY, login([(1, T0 + n * DAY, T0 + (n + 7) * DAY) for n in (1, 2)]))]
        real, past = self.records(row, days=1), self.records(row, days=1, clock=T0 + 1)
        other = self.records(open_row(start=T0 + 2 * DAY), days=2, clock=T0 + 1)  # only a back-test
        for records in (real + past + other, past + other + real):  # the two orders of lines in the file
            lines, _ = rows.score_lines("one", records, 0, seen, T0 + 3 * DAY, NONE)
            self.assertIn("2 forecasts from 1 packs", lines[0])
            self.assertEqual(lines[1], "second records of an event, not counted: 1 (a real forecast goes before a "
                                       "back-test)")
            self.assertEqual(lines[-3:], [
                "  written ahead of time: due 1: true 1, false 0, not observable 0; pending 0, not due yet 0",
                "  back-tests: due 1: true 1, false 0, not observable 0; pending 0, not due yet 0",
                "forecasts due 2: true 2, false 0, not observable 0; pending 0"])
        lines, _ = rows.score_lines("one", past + other, 0, seen, T0, NONE)
        self.assertFalse(any("second records" in x for x in lines))

    def test_a_ledger_line_with_no_clock_is_not_read(self):
        lacking = json.dumps({k: v for k, v in self.records(open_row(start=T0))[0].items() if k != "clock"})
        self.assertEqual(rows.parse_ledger(lacking), ([], 1))  # neither one nor the other: not read

    def test_a_forecast_is_written_once_per_pack_and_scored_for_each(self):
        row = open_row(start=T0 + DAY)
        first = self.records(row, days=1)
        self.assertEqual((self.records(row, days=1, have=first), self.known), ([], 1))
        both = first + self.records(row, days=1, have=first, pack="bb", read=T0 + 5)
        self.assertEqual(len(both), 2)
        lines, good = rows.score_lines("one", both, 0, [(T0 + 2 * DAY, login([(1, T0 + DAY, 0)]))], T0 + 3 * DAY, NONE)
        self.assertEqual(lines[-1], "forecasts due 2: true 2, false 0, not observable 0; pending 0")
        self.assertIn("revised by a newer pack: 0 of 1 that it forecasts too", lines)
        self.assertTrue(good)

    def test_a_newer_pack_that_moves_a_time_revises_the_older_one(self):
        both = (self.records(open_row(start=T0 + DAY), days=2)
                + self.records(open_row(start=T0 + 2 * DAY), days=2, pack="bb", read=T0 + 5))
        self.assertEqual(rows.revisions(both), (1, 1))
        real = (T0 + 3 * DAY, login([(1, T0 + 2 * DAY, T0 + 9 * DAY)], [101]))
        # the older is scored as written
        lines, good = rows.score_lines("one", both, 0, [real], T0 + 4 * DAY, self.opens)
        self.assertEqual(lines[-1], "forecasts due 2: true 1, false 1, not observable 0; pending 0")
        self.assertEqual(lines[-4], "  false: Arena opens 2024-10-05 00:00 UTC (id 1, open row 101, by date): a login "
                                    f"gives the open time {T0 + 2 * DAY}")
        self.assertFalse(good)

    def test_of_two_packs_read_at_one_time_none_revises_the_other(self):
        both = (self.records(open_row(start=T0 + DAY), days=2)
                + self.records(open_row(start=T0 + 2 * DAY), days=2, pack="bb"))
        self.assertEqual(rows.revisions(both), (0, 0))

    def test_a_time_before_the_writing_time_is_refused_and_an_open_event_is_no_forecast(self):
        past = rows.Event(rows.OPENS, T0 - 1, 1, "Arena", 1, rows.DATE, {"row": 101})
        self.assertEqual(rows.new_records([past, past._replace(kind=rows.OPENED)], [], T0, **self.STAMP), ([], 0, 1))
        self.assertEqual(self.records(open_row(start=T0 - 8 * DAY + 1), days=0, user=login()), [])

    def test_an_empty_ledger_and_a_line_cut_off(self):
        lines, good = rows.score_lines("one", [], 0, [], T0, NONE)
        self.assertEqual((lines[-1], good), ("forecasts due 0: true 0, false 0, not observable 0; pending 0", True))
        line = json.dumps(self.records(open_row(start=T0))[0])
        records, bad = rows.parse_ledger(f"{line}\n{line[:40]}\n\n{line}\n[1]\n{{}}\n")
        self.assertEqual((len(records), bad), (2, 3))
        self.assertIn("ledger lines that could not be read: 3", rows.score_lines("one", records, bad, [], T0, NONE)[0])

    def test_a_record_that_lacks_what_score_reads_is_an_unreadable_line(self):
        dated = open_row(start=T0 - 2 * DAY, expires=T0 + 9 * DAY)
        opening, close = self.records(open_row(start=T0 + DAY))
        may = self.records(dated, user=login())[-1]
        hero = {**opening, "kind": rows.RELEASED, "rule": "", "detail": {}}
        from_login = {**close, "rule": "", "detail": {"opens": T0}}
        whole = [opening, close, may, hero, from_login, {**hero, "kind": rows.PHASE_END, "id": [5, 1]},
                 {**opening, "detail": {**opening["detail"], "closes": None}}]
        self.assertEqual(rows.parse_ledger("\n".join(map(json.dumps, whole))), (whole, 0))
        lacking = [{**r, "detail": {k: v for k, v in r["detail"].items() if k != gone}} for r, keys in (
            (opening, ("row", "closes", "expires", "condition")), (close, ("row", "opens")),
            (may, ("row", "since", "condition")), (from_login, ("opens",))) for gone in keys]
        lacking += [{k: v for k, v in opening.items() if k != gone} for gone in opening if gone != "param"]
        lacking += [{**opening, k: v} for k, v in (
            ("detail", None), ("detail", []), ("time", "1"), ("time", 1e99), ("id", {}), ("id", [[1]]), ("kind", []),
            ("kind", "x"), ("rule", "x"), ("read", None), ("type", 5))]
        lacking += [{**opening, "detail": {**opening["detail"], k: v}}
                    for k, v in (("condition", None), ("closes", "1"))]
        for record in lacking:
            self.assertEqual(rows.parse_ledger(json.dumps(record)), ([], 1), record)


class Diff(unittest.TestCase):
    """`diff_lines` of two made-up packs."""

    def pack(self, opens, days=7, releases=NONE, seasons=NONE):
        return {"ScheduleOpen": opens, "Schedule": {i: schedule_row(days) for i in (1, 2)},
                "Unit": {i: {"UnitType": rows.HERO if i < 90 else 3} for i in releases},
                "UnitTime": {i: {"EnableTime": t} for i, t in releases.items()},
                "Season": {i: {"CloseTs": t} for i, t in seasons.items()}, "SeasonPhase": {}, "Item": {}}

    def diff(self, old, new, old_files=(), new_files=(), read=T0):
        return rows.diff_lines(old, new, {1: "Arena", 2: "Mall"}, set(old_files), set(new_files), read)

    def test_the_same_pack_adds_nothing(self):
        one = self.pack({101: open_row(start=T0 + DAY)}, releases={7: T0}, seasons={5: T0})
        self.assertEqual(self.diff(one, one, ["A"], ["A"]), [
            "open rows: 1 -> 1; added 0, gone 0", "dated rows added: 0", "other rows added: not dated 0, disabled 0",
            "rows switched on: 0, off: 0", "rows whose time changed: 0",
            "heroes that gained a release time: 0; release time moved: 0",
            "seasons and phases added: 0; end moved: 0", "tables that are new: 0",
            "look-ahead: 1 days, from when the new pack was read to its last dated row, 2024-10-05 00:00 UTC"])

    def test_a_disabled_row_and_one_with_no_date_are_no_dated_rows(self):
        new = self.pack({101: open_row((1, 2), start=T0 + DAY), 102: open_row(start=T0 + 9 * DAY, enabled=False),
                         103: open_row(kind=rows.BY_USER), 104: open_row(),
                         105: open_row(start=T0 + 3 * DAY, interval=7)})
        lines = self.diff(self.pack({}), new)
        self.assertEqual(lines[:4], [
            "open rows: 0 -> 5; added 5, gone 0",
            "dated rows added: 2, from 2024-10-05 00:00 UTC to 2024-10-07 00:00 UTC",
            "  their schedules by type: Arena 2, Mall 1", "other rows added: not dated 2, disabled 1"])
        self.assertIn("look-ahead: 1 days", lines[-1])  # neither the disabled row nor the one that comes back

    def test_a_row_whose_condition_is_false_does_not_extend_the_look_ahead(self):
        new = self.pack({101: open_row(start=T0 + DAY), 102: open_row(start=T0 + 9 * DAY, condition="false")})
        self.assertIn("look-ahead: 1 days", self.diff(self.pack({}), new)[-1])

    def test_an_older_pack_as_the_new_one(self):
        lines = self.diff(self.pack({101: open_row(start=T0)}, releases={7: T0}), self.pack({}), ["A", "B"], ["A"])
        self.assertEqual((lines[0], lines[1]), ("open rows: 1 -> 0; added 0, gone 1", "dated rows added: 0"))
        self.assertEqual(lines[-1], "look-ahead: 0 days, no dated row starts after the new pack was read")

    def test_what_moved(self):
        old = {i: open_row(start=T0) for i in range(101, 108)}
        new = {i: open_row(start=T0 + DAY) for i in range(101, 108)}
        lines = self.diff(self.pack(old), self.pack(new))
        at = lines.index("rows whose time changed: 7")
        self.assertEqual(lines[at + 1], f"  open row 101: StartDate {T0} -> {T0 + DAY}")
        self.assertEqual(lines[at + 6], "  +2 more")
        one = {101: open_row(start=T0)}
        longer = self.diff(self.pack(one), self.pack(one, days=8))
        self.assertIn("  open row 101: its schedules or their length", longer)
        off = {101: open_row(start=T0 + DAY, enabled=False)}
        for a, b, want in ((one, off, "rows switched on: 0, off: 1"), (off, one, "rows switched on: 1, off: 0")):
            lines = self.diff(self.pack(a), self.pack(b))
            self.assertIn(want, lines)
            self.assertIn("rows whose time changed: 0", lines)

    def test_heroes_seasons_and_tables(self):
        old = self.pack({}, releases={7: 0, 8: T0}, seasons={5: T0})
        new = self.pack({}, releases={7: T0, 8: T0 + DAY, 9: T0, 99: T0}, seasons={5: T0 + DAY, 6: T0})
        lines = self.diff(old, new, ["A"], ["A", "C", "B"], read=None)
        self.assertEqual(lines[-4:], ["heroes that gained a release time: 2 (7, 9); release time moved: 1",
                                      "seasons and phases added: 1; end moved: 1", "tables that are new: 2: B, C",
                                      "look-ahead: not known, the new pack has no manifest"])
        many = self.diff(old, new, [], [f"T{i}" for i in range(30)])
        self.assertTrue(any(x.startswith("tables that are new: 30: ") and x.endswith(", +5 more") for x in many))


class Command(unittest.TestCase):
    """`almanac.main` with the readers of `tools.info` replaced."""

    def run_main(self, *argv, **patches):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ))
            stack.enter_context(mock.patch.object(almanac.names, "load_table", lambda: {}))
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(info, name, value))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = almanac.main(list(argv))
        return code, out.getvalue().splitlines(), err.getvalue()

    def cfg(self, schedule="[1] = {Type = 1, EndDays = 7, IsEndless = false, ParamID = 1}"):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute(f"""ed = {{ConfigMgr = {{LoadConfigFile = function() end}}}}
          local t = {{Schedule = {{{schedule}}}, ScheduleOpen = {{[101] = {{IsEnable = true, ScheduleType = 1,
            StartDate = {T0}, IntervalDays = 0, StartDays = 0, ExpireTs = 0, Condition = 'true',
            ScheduleIDs = {{1, 2}}}}}}}}
          function ed.getDataTable(n) return t[n] end""")
        return lua

    def loaded(self, cfg, *logins):
        pool = mock.Mock(FindEnumTypeByName=mock.Mock(side_effect=KeyError))
        return lambda args: info.Loaded("one", list(logins), cfg, pool)

    def test_the_tables_are_read_with_their_arrays(self):
        got = almanac.read_tables(self.cfg())
        self.assertEqual(got, tables([open_row((1, 2), start=T0)]))

    def test_check_exits_0_and_1(self):
        for close, want in ((T0 + 7 * DAY, 0), (T0, 1)):
            got = self.loaded(self.cfg(), (T0 * 1000, login([(1, T0, close)], [101])))
            code, lines, _ = self.run_main("check", load=got)
            self.assertEqual((code, lines[0]), (want, "one: 1 logins read"))

    def describe(self, lua_tables, english, enum=None):
        """`almanac.describe` on schedule 1 of type `enum`, parameter 5, with `lua_tables` as the client's tables."""
        cfg = self.cfg()
        cfg.execute(f"""local more = {{{lua_tables}}}
          function ed.getDataTable(n) return more[n] end
          function ed.lookupBattleConfig(t, f, g) if g ~= 99 then return {{1}} end end""")
        tabs = {"Schedule": {1: {**schedule_row(), "ParamID": 5, "Name": "\u6d4b"}}}
        event = rows.Event(rows.OPENS, T0, 1, enum, 5, "", {"closes": 0})
        with mock.patch.object(almanac, "_english", lambda: english.get), \
                mock.patch.object(almanac, "hero_names", dict):
            labels, *rest = almanac.describe(cfg, tabs, {1: enum}, [event])
        return rows.event_text(event, labels), rest

    def test_names_and_parameters_come_from_the_games_tables(self):
        text = "\u6d4b"  # made up: one Han character
        gym = "GymChallenge = {[5] = {}}, GymChallengeBattle = {[5] = {{{BattleGroupID = 1}, {BattleGroupID = 99}}}}"
        self.assertEqual(self.describe(gym, {text: "Big Fight"}, "GymChallenge"),
                         ("opens: Big Fight - enemy in the pack: 1 of 2 groups, no end (id 1)", [1, 1, []]))
        raid = f"GRaid = {{[5] = {{GRaidMapID = 2, StdLvID = 3}}}}, GRaidMap = {{[2] = {{Name = '{text}'}}}}"
        self.assertEqual(self.describe(raid, {text: "Meadow"}, "GRaid")[0],
                         "opens: Meadow - map Meadow, no end (id 1)")
        said = self.describe(raid, {}, "GRaid")[0]  # no English: our word and the number, never the Han text
        self.assertEqual(said, "opens: Graid - map 2, no end (id 1)")

    def test_a_describing_table_that_did_not_load(self):
        self.assertEqual(self.describe("", {}, "TowerRaid")[1], [0, 1, ["TowerRaid"]])
        got = self.loaded(self.cfg(), (T0 * 1000, login()))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(almanac.capture_coverage, "main_work", lambda: Path(tmp).resolve()), \
                mock.patch.object(almanac.paths, "work_dir", lambda: Path(tmp).resolve()), \
                mock.patch.object(almanac, "read_tables", lambda cfg, spec: {
                    **tables([open_row(start=T0)], {1: {**schedule_row(), "Name": None}}), "UnitTime": {}, "Unit": {},
                    "Season": {}, "SeasonPhase": {}, "Item": {}}), \
                mock.patch.object(almanac, "describe", lambda *a: (Labels(), 0, 1, ["TowerRaid"])):
            code, lines, err = self.run_main("list", "--at", "2024-10-04", load=got)
        self.assertEqual(code, 1)
        self.assertIn("TowerRaid", err)
        self.assertTrue(lines[-1].startswith("ahead: 2 rows; parameters resolved 0 of 1; pack "))

    def test_list_prints_and_writes_the_detail_at_a_given_time(self):
        cfg = self.cfg()
        cfg.execute(f"""local old, more = ed.getDataTable, {{
          Item = {{[4] = {{FadeType = 7, FadeParam = {T0 + DAY}, Name = '\u6d4b'}}}},
          Unit = {{[7] = {{UnitType = 1, Enable = true}}}},
          UnitTime = {{[7] = {{EnableTime = 1, WishHeroTime = {T0 + DAY}}}}},
          Season = {{[5] = {{CloseTs = {T0 + DAY}}}}},
          SeasonPhase = {{[5] = {{{{CloseTs = {T0 + DAY - 1}}}, {{CloseTs = {T0 + DAY}}}}}}}}}
          function ed.getDataTable(n) return more[n] or old(n) end""")
        got = self.loaded(cfg, ((T0 - DAY) * 1000, login(current=5, items=[(4, 1)])),
                          ((T0 + DAY) * 1000, login(ids=[101], current=5)))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(almanac.capture_coverage, "main_work", lambda: Path(tmp).resolve()), \
                mock.patch.object(almanac.paths, "work_dir", lambda: Path(tmp).resolve()):
            code, lines, _ = self.run_main("list", "--days", "1", "--at", "2024-10-04", load=got)
            doc = json.loads((Path(tmp) / "almanac" / "list-one.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertIn("newest login 2024-10-03 00:00 UTC", lines[0])  # not the one after the time asked for
        self.assertEqual([e["kind"] for e in doc["events"]],
                         [rows.OPENS, rows.OPENS, rows.PHASE_END, rows.EXPIRES, rows.SEASON_END, rows.WISHED])
        self.assertTrue(any(x.endswith(": item 4 expires") for x in lines))  # no English name
        self.assertIn("detail: WORK/almanac/list-one.json", lines)
        self.assertEqual(lines[-1], "ahead: 6 rows; parameters resolved 0 of 1; "  # the other has no schedule row
                                    "pack with no manifest read at a time not known")

    def test_forecast_then_score(self):
        now = (T0 + 2 * DAY) * 1000
        cfg = self.cfg()
        cfg.execute("""local old, more = ed.getDataTable, {Unit = {[7] = {UnitType = 1, Enable = true}},
          UnitTime = {[7] = {EnableTime = 1, WishHeroTime = 1}}, Season = {[5] = {CloseTs = 1}},
          SeasonPhase = {[5] = {{CloseTs = 1}}}, Item = {[4] = {FadeType = 7, FadeParam = 1}}}
          function ed.getDataTable(n) return more[n] or old(n) end""")
        load = self.loaded(cfg, (now, login([(1, T0, T0 + 7 * DAY)], [101])))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(almanac.capture_coverage, "main_work", lambda: Path(tmp).resolve()), \
                mock.patch.object(almanac.paths, "work_dir", lambda: Path(tmp).resolve()):
            ledger = Path(tmp) / "almanac" / "ledger.jsonl"
            forecast = ("forecast", "--at", "2024-10-04", "--days", "7")
            self.assertEqual(self.run_main(*forecast, load=load)[0], 3)  # a pack with no manifest has no hash
            (Path(tmp) / "igame").mkdir()
            (Path(tmp) / "igame" / "manifest.json").write_text("{}", encoding="utf-8")
            self.assertEqual(self.run_main("score", load=load)[1][-1][:16], "forecasts due 0:")  # no ledger yet
            code, lines, _ = self.run_main(*forecast, load=load)
            self.assertEqual((code, lines[0][:58]), (0, "one: 3 forecasts written as of 2024-10-04 00:00 UTC for 7 "))
            text = ledger.read_text(encoding="utf-8")
            ledger.write_text(text[:-9], encoding="utf-8")  # the last line is cut off mid-write
            _, lines, _ = self.run_main(*forecast, load=load)
            self.assertIn("ledger lines that could not be read: 1", lines[0])
            self.assertIn("one: 1 forecasts written", lines[1])
            self.assertEqual(len(ledger.read_text(encoding="utf-8").splitlines()), 4)
            code, lines, _ = self.run_main("score", load=load)
        self.assertEqual(code, 0)
        self.assertIn("ledger lines that could not be read: 1", lines)
        self.assertEqual(lines[-1], "forecasts due 3: true 2, false 0, not observable 1; pending 0")

    def test_score_reads_one_account_one_pack_and_the_open_rows(self):
        """The clock that `forecast` stores, the two filters of `score`, and the table that explains an entry."""
        cfg = self.cfg()
        cfg.execute(f"""local old, more = ed.getDataTable, {{Unit = {{[7] = {{UnitType = 1, Enable = true}}}},
          UnitTime = {{[7] = {{EnableTime = 1, WishHeroTime = 1}}}}, Season = {{[5] = {{CloseTs = 1}}}},
          SeasonPhase = {{[5] = {{{{CloseTs = 1}}}}}}, Item = {{[4] = {{FadeType = 7, FadeParam = 1}}}}}}
          local older = {{IsEnable = true, ScheduleType = 1, StartDate = {T0 - 2 * DAY}, IntervalDays = 0,
            StartDays = 0, ExpireTs = 0, Condition = 'true', ScheduleIDs = {{1}}}}
          function ed.getDataTable(n)
            local t = more[n] or old(n)
            if n == 'ScheduleOpen' then t[100] = older end
            return t
          end""")
        entry = login([(1, T0 - 2 * DAY, T0 + 5 * DAY)], [100, 101])  # the older row's
        load = self.loaded(cfg, ((T0 + 2 * DAY) * 1000, entry))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(almanac.capture_coverage, "main_work", lambda: Path(tmp).resolve()), \
                mock.patch.object(almanac.paths, "work_dir", lambda: Path(tmp).resolve()):
            (Path(tmp) / "igame").mkdir()
            (Path(tmp) / "igame" / "manifest.json").write_text("{}", encoding="utf-8")
            at = "2024-10-03"
            self.run_main("forecast", "--at", at, "--days", "2", load=load)
            ledger = Path(tmp) / "almanac" / "ledger.jsonl"
            mine = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(mine)
            self.assertTrue(all(r["written"] == T0 - DAY and r["clock"] > T0 + 99 * DAY for r in mine))
            _, lines, _ = self.run_main("score", load=load)
            self.assertFalse(any("  false:" in x for x in lines), lines)
            self.assertIn("written ahead of time: due 0: ", lines[-3])
            with open(ledger, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({**mine[0], "acct": "two"}) + "\n" + json.dumps({**mine[0], "pack": "bb"}) + "\n")
            n = len(mine)
            _, lines, _ = self.run_main("score", load=load)
            self.assertIn(f"{n + 1} forecasts from 2 packs", lines[0])
            _, lines, _ = self.run_main("score", "--pack", tmp, load=load)
            self.assertIn(f"{n} forecasts from 1 packs", lines[0])

    def test_the_servers_opening_is_read_from_the_login_replies(self):
        def reply(ms, uid, opened, kind="conn"):
            m = mock.Mock(svrMs=ms, WhichOneof=lambda _: kind)
            m.DESCRIPTOR.full_name = "cs.Dn"
            m.found = [types.SimpleNamespace(user=types.SimpleNamespace(uid=uid), svrOpenTs=opened)]
            return m

        replies = [reply(5000, 11, T0), reply(6000, 22, T0 + 1), reply(7000, 11, T0 + 2, kind="stage")]
        users = [types.SimpleNamespace(uid=11, name=n) for n in "abc"]
        got = info.Loaded("one", list(zip((5000, 6000, 7000), users)), None, None, ("d",), b"k")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(almanac.lineup, "account_folders", lambda folders, how: [Path(tmp)]), \
                mock.patch.object(almanac.lineup, "_messages", lambda *a: replies), \
                mock.patch.object(almanac.lineup, "_find", lambda m, name: m.found):
            (Path(tmp) / "x_dn.bin").touch()
            logins = almanac.with_server(got)
        self.assertEqual([(at, u.name, getattr(u, "svrOpenTs", None)) for at, u in logins],
                         [(5, "a", T0), (6, "b", None), (7, "c", None)])  # another uid; another reply

    def run_diff(self, tmp, child):
        """`diff` of the folders `old` and `new` in `tmp`; `child(folder name)` gives (exit code, stdout, stderr)."""
        self.children = []

        def run(cmd, cwd, env, **more):
            self.children.append(Path(env["GAMELAB_WORK_DIR"]).name)
            return types.SimpleNamespace(**dict(zip(("returncode", "stdout", "stderr"), child(self.children[-1]))))

        with mock.patch.object(almanac.subprocess, "run", run):
            return self.run_main("diff", str(Path(tmp) / "old"), str(Path(tmp) / "new"))

    def test_diff_reads_each_pack_in_a_child_of_its_own(self):
        empty = {t: [] for t in rows.AHEAD_TABLES}
        said = {"old": empty, "new": {**empty, "ScheduleOpen": [[101, open_row(start=T0)]], "SeasonPhase": [
            [[5, 1], {"CloseTs": T0}]]}}
        with tempfile.TemporaryDirectory() as tmp:
            for name, tabs in (("old", ("A", "A_Index")), ("new", ("A", "A_Index", "B", "B_Index"))):
                config = Path(tmp) / name / "igame" / "Config"
                (config / "Split").mkdir(parents=True)
                (config / "Split" / f"{name}.luae").touch()
                for t in tabs:
                    (config / f"{t}.luae").touch()
            code, lines, _ = self.run_diff(tmp, lambda n: (0, json.dumps([said[n], [[1, "Arena"]]]), ""))
            self.assertEqual((code, self.children), (0, ["old", "new"]))
            self.assertEqual(lines[0], "OLD: pack with no manifest read at a time not known")
            for want in ("dated rows added: 1, from 2024-10-04 00:00 UTC to 2024-10-04 00:00 UTC",
                         "  their schedules by type: Arena 1", "seasons and phases added: 1; end moved: 0",
                         "tables that are new: 1: B"):
                self.assertIn(want, lines)
            for answer, want in (((3, "", ""), "no decoded pack in"),
                                 ((1, "", "x\nStop: no table\n"), "Stop: no table")):
                code, lines, err = self.run_diff(tmp, lambda n: answer)
                self.assertEqual((code, lines), (3, []))
                self.assertIn(want, err)
                self.assertIn(str(Path(tmp) / "old"), err)

    def test_diff_names_a_folder_with_no_decoded_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, lines, err = self.run_diff(tmp, lambda n: self.fail("no child is started"))
        self.assertEqual((code, lines), (3, []))
        self.assertIn(f"no decoded pack in {Path(tmp) / 'old'}", err)

    def test_list_refuses_days_outside_0_to_400(self):
        for days in ("-1", "401", "x"):
            with self.assertRaises(SystemExit) as e:
                self.run_main("list", "--days", days)
            self.assertEqual(e.exception.code, 2)

    def test_a_table_that_did_not_load(self):
        code, lines, err = self.run_main("check", load=self.loaded(self.cfg(schedule=""), (T0 * 1000, login())))
        self.assertEqual((code, lines), (3, []))
        self.assertIn("Schedule", err)

    def test_no_work_folder_and_no_login(self):
        code, lines, err = self.run_main("check", default_folders=list)
        self.assertEqual((code, lines), (3, []))
        self.assertIn("no capture folder", err)
        self.assertEqual(self.run_main("check", load=self.loaded(None))[0], 3)

    def test_two_accounts_and_no_acct(self):
        two = [(T0, n, "d", types.SimpleNamespace(uid=uid)) for n, uid in enumerate((11111111, 22222222), 1)]
        with mock.patch.object(info.mode_smoke, "use_hotupdate_pack"), \
                mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool"), \
                mock.patch("gamelab.server.codec.request_key", return_value=b"k"), \
                mock.patch.object(info.registry, "load", return_value={"one": 11111111, "two": 22222222}), \
                mock.patch.object(info.lineup, "account_folders", return_value=[]), \
                mock.patch.object(info.lineup, "scan_captures", return_value=(two, [], Counter())):
            code, lines, err = self.run_main("check", default_folders=lambda: [Path("d")])
        self.assertEqual((code, lines), (2, []))
        self.assertIn("--acct", err)

    def test_a_pack_folder_with_no_pack(self):
        code, _, err = self.run_main("check", "--pack", os.path.dirname(__file__), load=self.loaded(None))
        self.assertEqual(code, 3)
        self.assertIn("no decoded pack", err)


class Real(unittest.TestCase):
    def test_check_exits_0_for_every_registered_account_with_a_login(self):
        checked = 0
        for name in info.registry.load():
            with self.subTest(account=name), mock.patch.dict(os.environ):
                try:
                    got = info.load(types.SimpleNamespace(folders=[], acct=name))
                except info.Stop as e:  # no work folder, no decoded pack or no request key
                    self.skipTest(str(e))
                if not got.logins:
                    continue
                checked += 1
                lines = []
                self.assertEqual(almanac.cmd_check(None, got, 0, lines.append), 0, lines)
                closed, entries, newer = re.search(
                    r": (\d+) of (\d+) \(endless \d+(?:; newer than the pack (\d+))?", lines[2]).groups()
                self.assertEqual(int(closed) + int(newer or 0), int(entries), lines[2])
        if not checked:
            self.skipTest("no registered account with a login in the work folder")

    def test_diff_of_the_packs_in_the_work_folder(self):
        work = almanac.capture_coverage.main_work()
        both = [d for d in (work, almanac.paths.hotupdate_work_dir(work)) if (d / "igame" / "Config").is_dir()]
        if len(both) < 2:
            self.skipTest("not two decoded packs beside the repository")

        def counts(old, new):
            lines = []
            self.assertEqual(almanac.cmd_diff(types.SimpleNamespace(old=old, new=new), lines.append), 0)
            added, gone = re.search(r"; added (\d+), gone (\d+)$", lines[2]).groups()
            other = re.search(r"not dated (\d+), disabled (\d+)", "\n".join(lines)).groups()
            dated = re.search(r"dated rows added: (\d+)", "\n".join(lines)).group(1)
            self.assertEqual(int(added), int(dated) + sum(map(int, other)))
            return int(added), int(gone)

        self.assertEqual(counts(both[0], both[0]), (0, 0))
        self.assertEqual(counts(*both), counts(*both[::-1])[::-1])


if __name__ == "__main__":
    unittest.main()
