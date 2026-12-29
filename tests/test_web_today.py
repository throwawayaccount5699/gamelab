"""SRV-19: the page `/today` (`gamelab.web.today`) on made-up sheets, saved teams and a made-up cache (invented ids).

The sheets are written by hand in the shape of `tools.today_sheet.sheet_doc`; one test makes them with it. Nothing is read
from the work folder but in the last class."""
import contextlib
import fcntl
import io
import json
import re
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab.web import modes, modes_pages, pages, today
from tests import test_web_upgrades as tu
from tests.test_web_modes import FORBIDDEN, HERO_A, HERO_B, MODE_NAMES, START, ModesCase, hunt, in_full, lineup, lord, roster_file, visible
from tests.test_web_server import XSS

DAY, HOUR = 86400, 3600
DAY0 = 20000 * DAY  # 2024-10-04 00:00 UTC
NOW = DAY0 + 10 * HOUR
LOGIN = DAY0 + 2 * HOUR
ACCT = "acct1"
STD, HUNT_STD = 700777, 700888
ROSTER = {"key": "0" * 16, "since": {"common": LOGIN * 1000, "heroes": {}, "artifacts": {}}}
HAN = "\u4e2d\u6587"


def realm(date="2024-10-04", boss=4001, **kw):
    return {"mode": "dream-realm", "date": date, "boss": boss, "std_level": STD, "level": 6, "levels": 6, "group": 4000123,
            "note": "", "source_ms": LOGIN * 1000, **kw}


def week(date="2024-10-04", **kw):
    return {"mode": "dream-hunt", "date": date, "group": 1, "std_level": HUNT_STD, "schedule": 501123, "span": 2, "week": 3, "weeks": 9,
            "source_ms": LOGIN * 1000, **kw}


def tower(date="2024-10-04", floors=((33, 4132), (34, 4133), (35, 4134)), **kw):
    return {"mode": "dura", "date": date, "tower": 4, "schedule": 900123, "day": 10, "done": 32, "cap": 35, "source_ms": LOGIN * 1000,
            "floors": [list(f) for f in floors], "next_unlock": None, **kw}


def counter(noun, left, mode="idle", role="claim", kind="daily", reset=DAY0 + DAY, **kw):
    return {"name": "T_X", "mode": mode, "noun": noun, "role": role, "kind": kind, "state": "seen", "left": left, "max": 5, "lost": left,
            "seen_ms": LOGIN * 1000, "next_refresh": reset, "open": "open", "mode_closes": None, **kw}


def event(text, at, kind="closes"):
    return {"kind": kind, "time": at, "type": "T", "id": 99000006, "text": text}


def sheet(rows=None, **kw):
    if rows is None:
        rows = [realm(attempts={"left": 7, "max": 10, "state": "seen"}), tower(), week(), realm("2024-10-05", 4002)]
    return {"version": today.VERSION, "account": ACCT, "roster": ROSTER, "days": 2, "rows": rows, "counters": [], "now": LOGIN + 60, "clock": "machine clock",
            "clock_behind": 0, "newest_login": LOGIN, "newest_state": LOGIN, "next_daily": DAY0 + DAY, "next_weekly": DAY0 + 3 * DAY,
            "events": {"read": True, "why": "", "days": 7, "rows": []}, **kw}


class Fx(ModesCase):
    def setUp(self):
        super().setUp()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(MODE_NAMES),))
            for i, n in enumerate(("Alpha Maw", "Beta Veil", "Gamma Shroom", "Delta Brute", "Epsilon Star"), 901):
                self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, ?, 'en', ?)", (i, n, f"c{i}"))
        self.newest(LOGIN)
        self.today = self.root.parent / "today"
        self.today.mkdir()
        roster_file(self.root, ACCT, [HERO_A, HERO_B])
        self.begin()
        self.app.site.name = ACCT
        self.app.today_root = self.today
        self.app.modes_now = NOW

    def write(self, doc=None, raw=None, name=ACCT):
        (self.today / f"{name}-sheet.json").write_bytes(json.dumps(doc).encode() if raw is None else raw)

    def page(self, doc=None):
        """(the page, what stderr got)."""
        if doc is not None:
            self.write(doc)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return today.today_page(self.app), err.getvalue()

    def newest(self, at, name=ACCT):
        """The newest login the site's cache holds, in seconds."""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [("account_login_ms", str(at * 1000)), ("account_name", name)])

    def words(self, doc=None):
        return visible(self.page(doc)[0])

    def teams(self):
        self.put(ACCT, "realm-a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN + 9) * 1000))
        self.put(ACCT, "hunt-a.json", hunt(group=1, std=HUNT_STD))
        for floor in (4132, 4133):
            self.put(ACCT, f"dura-{floor}.json", lineup("dura", floor, 8e9, login=(LOGIN + 9) * 1000, start=START))


def part(html_, ident):
    return re.search(rf'<section class="part" id="{ident}">.*?(?=<section class="part"|<details class="tech")', html_, re.S).group(0)


class Nothing(Fx):
    def refused(self, want, doc=None):
        html_, err = self.page(doc)
        self.assertIn("There is no sheet for today to show. Run <code>python -m tools.today sheet --acct", html_)
        self.assertNotIn("<section", html_)
        self.assertRegex(err, r"\Aweb: no day sheet: [^\n]+\n\Z")
        self.assertIn(want, err)

    def test_no_file_another_accounts_or_a_bad_one(self):
        self.refused("no sheet file")
        self.refused("another account's sheet", sheet(account="other"))
        for version in (today.VERSION + 1, 0, None, "x"):
            self.refused("not a sheet of version 2 or older", sheet(version=version))
        with mock.patch.object(today, "_banner", mock.Mock(side_effect=KeyError("x"))):  # what no guard of a part catches
            self.refused("cannot be drawn", sheet())
        for raw in (b"", b"{", b"[]", b"\xff{}", b"[" * 200000):
            self.write(raw=raw)
            self.refused("")

    def test_no_root_and_no_account_name(self):
        self.write(sheet())
        self.app.today_root = None
        self.refused("no folder of day sheets is set")
        del self.app.today_root
        self.refused("no folder of day sheets is set")
        self.app.today_root = self.today
        for name in (None, "..", "a/b"):
            self.app.site.name = name
            self.refused("the site has no account name")

    def test_a_sheet_without_today_shows_its_last_day_below_a_banner(self):
        self.teams()
        self.app.modes_now = NOW + 3 * DAY
        html_, err = self.page(sheet([realm(), tower(), realm("2024-10-05", attempts={"left": 7, "max": 10, "state": "seen"})]))
        self.assertEqual(err, "")
        self.assertIn('data-stale="old">This sheet is from the login of 2024-10-04 02:00 UTC. This sheet has no row for today (7 Oct). What stands here is its plan for 5 Oct,', html_)
        self.assertIn("Make a new one: <code>python -m tools.today sheet --acct acct1</code>.", html_)
        play = part(html_, "play")
        self.assertIn("<h2>Plan for 5 Oct</h2>", play)
        self.assertEqual(re.findall(r'data-mode="([\w-]+)"', play), ["dream-realm"])
        self.assertIn('href="/modes/acct1/realm-a"', play)
        self.assertNotIn("Free attempts", play)  # their reset has passed
        self.assertNotIn("Tomorrow", play)
        self.assertNotIn("what the reset refills", html_)  # the counts of a past day are not shown
        self.app.modes_now = NOW - 3 * DAY  # every day of it is still to come
        self.assertIn("<h2>Plan for 4 Oct</h2>", part(self.page(sheet())[0], "play"))

    def test_a_sheet_without_any_day(self):
        html_, err = self.page(sheet([]))
        self.assertEqual(err, "")
        self.assertIn("This sheet has no row for today (4 Oct). Make a new one:", html_)
        self.assertIn("The sheet has no day to show.", part(html_, "play"))

    def test_rows_that_cannot_be_drawn_are_counted_and_the_others_stand(self):
        bad = [{"mode": "dura", "date": "2024-10-04"}, realm("someday"), {"mode": "arena", "date": "2024-10-04"}, 7, {**week(), "week": None, "weeks": {}}]
        del bad[4]["week"]  # joined, but its card has no title
        for now, stale in ((NOW + 3 * DAY, "old rows"), (NOW, "rows")):
            self.app.modes_now = now
            for rows, said in ((bad[:1], "1 row of it"), (bad[1:2], "1 row of it"), (bad[2:4], "2 rows of it"), (bad[4:], "1 row of it"),
                               (bad, "5 rows of it")):
                with self.subTest((stale, rows)):
                    html_, err = self.page(sheet([realm(), *rows]))
                    self.assertEqual(re.findall('class="banner" data-stale="([a-z ]+)"', html_), [stale])
                    self.assertIn(f"{said} could not be drawn. Make a new one: <code>", html_)
                    self.assertEqual(re.findall(r'data-mode="([\w-]+)"', part(html_, "play")), ["dream-realm"])
                    self.assertEqual(err, f"web: {len(rows)} of {len(rows) + 1} rows of the day sheet cannot be drawn\n")
        html_ = self.page(sheet(bad[4:]))[0]
        self.assertIn("Nothing of this day can be drawn.", part(html_, "play"))

    def broken(self, doc, ident, name, what):
        """The page of `doc` is the good sheet's but for the banner and the part `ident`."""
        good = self.page(sheet(counters=[counter("boxes", 2)]))[0]
        html_, err = self.page(doc)
        self.assertEqual(re.findall('class="banner" data-stale="([a-z ]+)"', html_), ["part"])
        self.assertIn(f"Its {name} could not be read. Make a new one: <code>", html_)
        self.assertRegex(err, rf"\Aweb: the {what} of the day sheet cannot be drawn \(\w+\)\n\Z")
        for other in ("play", "ends", "upgrade", "resets"):
            if other == ident:
                self.assertIn("This part of the sheet cannot be drawn.", part(html_, other))
            else:
                self.assertEqual(part(html_, other), part(good, other))
        self.assertIn('<details class="tech"', html_)

    def test_broken_events_leave_the_other_parts(self):
        for events in (None, [], {"read": True}, {"read": True, "days": 7, "rows": [{}]},
                       {"read": True, "days": 7, "rows": [{"kind": "other", "type": "T", "id": 1, "time": NOW}]}):  # Details alone reads its text
            with self.subTest(events):
                self.broken(sheet(counters=[counter("boxes", 2)], events=events), "ends", "events", "events")

    def test_broken_counters_leave_the_other_parts(self):
        for counters in (None, {"a": 1}, [{}], [counter("boxes", 2), counter("gifts", 2, max=None)], [counter("gifts", "x")]):
            with self.subTest(counters):
                self.broken(sheet(counters=counters), "resets", "counts left to claim", "counters")
        html_ = self.page(sheet(counters=None, events=None))[0]
        self.assertIn("Its events and counts left to claim could not be read.", html_)

    def test_a_broken_reset_time_is_midnight_utc_and_named(self):
        good = self.page(sheet())[0]
        for at in ("x", [], 1.5):
            with self.subTest(at):
                html_, err = self.page(sheet(next_daily=at))
                self.assertEqual(err, "")
                self.assertIn('data-stale="part"', html_)
                self.assertIn("Its time of the next reset could not be read.", html_)
                self.assertEqual([part(html_, x) for x in ("play", "resets")], [part(good, x) for x in ("play", "resets")])
        self.assertIn("Resets in 14 h 0 min", html_)

    def test_a_wrong_type_under_any_key_never_hides_the_page(self):
        good = self.page(sheet())[0]
        shown = {"rows": ("list of battles", {"play"}), "newest_login": ("login", {"play"}), "counters": ("counts left to claim", {"resets"}),
                 "events": ("events", {"ends"}), "next_daily": ("time of the next reset", set()),
                 "roster": ("changes of the roster", set())}
        for key in sheet():
            if key in ("version", "account"):
                continue  # not a sheet, or not this account's: `test_no_file_another_accounts_or_a_bad_one`
            for value in ("x", None, [7], {"a": 1}, 1.5, -10 ** 30, 10 ** 30):
                with self.subTest(key=key, value=value):
                    html_ = self.page({**sheet(), key: value})[0]
                    self.assertNotIn("There is no sheet for today", html_)
                    name, parts = shown.get(key, ("", set()))
                    if key == "next_daily" and isinstance(value, int):
                        parts = {"play", "resets"}  # a time, though a strange one
                    for ident in {"play", "ends", "upgrade", "resets"} - parts:
                        self.assertEqual(part(html_, ident), part(good, ident), ident)
                    if value == "x" and name:
                        self.assertIn(f"Its {name} could not be read.", html_)
                    if not name:
                        self.assertNotIn('class="banner"', html_)

    def test_no_count_of_an_old_sheet_is_exact(self):
        doc = sheet(counters=[counter("boxes", 2, kind="weekly", reset=DAY0 + 6 * DAY)])
        self.assertIn("Boxes (this week): <b>2 of 5</b>", self.page(doc)[0])
        self.app.modes_now = NOW + 3 * DAY
        self.assertIn("Boxes (this week): <b>at most 2 of 5</b>", self.page(doc)[0])

    def test_a_newer_login_than_the_sheets_is_in_the_one_banner_and_no_count_is_exact(self):
        doc = sheet(counters=[counter("boxes", 2)])
        fresh = self.page(doc)[0]
        self.assertNotIn('class="banner"', fresh)
        self.assertIn("today: <b>7 of 10</b>", fresh)
        self.assertIn("Boxes: <b>2 of 5</b>", fresh)
        self.newest(LOGIN + HOUR)
        html_ = self.page(doc)[0]
        self.assertEqual(html_.count('class="banner"'), 1)
        self.assertIn('data-stale="login">This sheet is from the login of 2024-10-04 02:00 UTC. You have logged in since it was made '
                      "(2024-10-04 03:00 UTC), so bosses, floors and counts may have changed. Make a new one: <code>python -m tools.today "
                      "sheet --acct acct1</code>.", html_)
        self.assertIn("today: <b>at most 7 of 10</b>", html_)
        self.assertIn("Boxes: <b>at most 2 of 5</b>", html_)
        self.newest(LOGIN)
        with mock.patch.object(today.upgrades, "_roster_login", lambda app, name: (LOGIN + HOUR) * 1000):  # before the cache is rebuilt
            self.assertIn('data-stale="login"', self.page(doc)[0])
        self.newest(LOGIN, "other")
        self.assertIn("The site does not know the newest login of acct1", self.page(doc)[0])

    def test_every_reason_is_in_one_banner(self):
        self.newest(DAY0 + 2 * HOUR)
        html_ = self.page(sheet([realm(), {"mode": "dura", "date": "2024-10-04"}], newest_login=DAY0 - HOUR))[0]
        self.assertEqual(re.findall('class="banner" data-stale="([a-z ]+)"', html_), ["reset login rows"])
        self.assertEqual(html_.count('class="banner"'), 1)


class Page(Fx):
    def test_the_parts_in_order_and_the_route(self):
        self.write(sheet())
        status, head, body = self.get("/today")
        self.assertEqual((status, head["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertEqual(re.findall(r'<section class="part" id="(\w+)"', body), ["play", "ends", "upgrade", "resets"])
        self.assertIn('<a href="/today">Today</a>', self.get("/modes")[2])
        self.assertIn('data-refresh="30"', body)

    def test_head_and_get_only(self):
        self.write(sheet())
        self.assertEqual(self.get("/today", "HEAD")[0], 200)
        for method in ("POST", "PUT", "DELETE"):
            self.assertIn(self.get("/today", method)[0], (404, 405), method)

    def test_a_card_per_mode_with_its_best_team(self):
        self.teams()
        html_, err = self.page(sheet())
        self.assertEqual(err, "")
        play = part(html_, "play")
        self.assertEqual(re.findall(r'data-mode="([\w-]+)"', play[:play.index("<details")]), ["dream-realm", "dura", "dream-hunt"])
        text = visible(html_)
        for want in ("Dream Realm: Test Harvester, Endless", "Free attempts left today: 7 of 10", "300 billion damage",
                     "Dura's Trials: Test Treasure, floors 33 to 35", "one team, 3 of 3 test battles on every floor", "Floor 35: No saved team yet.",
                     "Dream Hunt: week 3 of 9", "4 of 5 bosses beaten", "Field 3: Gamma Shroom"):
            self.assertIn(want, text)
        for link in ("/modes/acct1/realm-a", "/modes/acct1/hunt-a"):
            self.assertIn(f'href="{link}"', play)
            self.assertEqual(self.get(link)[0], 200)
        self.assertEqual(play.count('<div class="mini-team">'), 1 + 1 + 5)  # the boss, one run of floors, five fields

    def test_no_saved_team(self):
        text = self.words(sheet([realm(), week()]))
        self.assertEqual(text.count("No saved team yet."), 2)
        self.assertIn("Bosses: Alpha Maw, Beta Veil", text)
        self.put(ACCT, "other.json", lineup("dream-realm", 4001, 9e11, std=STD + 1))
        html_ = self.page()[0]
        self.assertIn("tested at another one", visible(html_))
        self.assertIn('<a href="/modes/acct1/other">Saved team at another strength</a>', html_)  # shown, and not as the best team
        self.assertNotIn("Best saved team", html_)
        self.put(ACCT, "h.json", hunt(group=1, std=HUNT_STD + 1, kills=0))
        self.assertNotIn("/modes/acct1/h", self.page()[0])  # a try without a kill is no team
        self.put(ACCT, "h2.json", hunt(group=1, std=HUNT_STD + 2))
        self.assertIn('<a href="/modes/acct1/h2">Saved team at another strength</a>', self.page()[0])
        details = self.page()[0].split('<details class="tech"')[1]
        self.assertIn("saved at another standard level only (1): other.json", details)
        self.assertIn(": h2.json", details)
        for name in ("h.json", "h2.json"):
            (self.root / ACCT / name).unlink()
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        roster_file(self.root, ACCT, [HERO_A], {HERO_B: 1})
        self.assertIn("a hired hero whose hire has run out", self.words())

    def test_a_refilled_count_is_not_told_as_exact(self):
        rows = [realm(attempts={"left": 10, "max": 10, "state": "refilled"})]
        text = self.words(sheet(rows, counters=[counter("gifts", 5, state="refilled"), counter("boxes", 2, state="at most")]))
        self.assertIn("Free attempts left today: up to 10 of 10 (refilled at the reset, not seen since).", text)
        self.assertIn("Gifts: up to 5 of 5 (refilled at the reset, not seen since)", text)
        self.assertIn("Boxes: at most 2 of 5", text)

    def test_a_target_read_before_the_login_or_the_last_reset_says_when(self):
        old = (DAY0 - 6 * DAY + HOUR) * 1000
        text = self.words(sheet([realm(source_ms=old), tower(source_ms=old), week()]))
        self.assertIn("This boss was read from the game on 28 Sep, 01:00 UTC (6 days ago). It may have changed since.", text)
        self.assertIn("Your progress was read from the game on 28 Sep", text)
        self.assertNotIn("This week was read", text)
        self.assertIn("This boss was read", self.words(sheet([realm(source_ms=(LOGIN - 60) * 1000)])))
        self.assertNotIn("was read from the game", self.words(sheet()))

    def test_what_the_banner_says_the_cards_do_not_repeat(self):
        self.app.modes_now = NOW + DAY  # the login is of the day before
        rows = [realm("2024-10-05"), tower("2024-10-05"), week("2024-10-05")]
        text = self.words(sheet(rows))
        self.assertIn("before the last daily reset", text)
        self.assertNotIn("was read from the game", text)
        rows[0]["source_ms"] -= 3 * DAY * 1000  # older than that login: the banner does not say this
        self.assertEqual(self.words(sheet(rows)).count("was read from the game"), 1)

    def test_dream_hunts_week_never_says_it_may_have_changed(self):
        self.assertNotIn("was read", self.words(sheet([week(source_ms=(LOGIN - 9 * DAY) * 1000)])))

    def test_a_dream_hunt_team_without_a_kill_is_only_in_details(self):
        self.put(ACCT, "h.json", hunt(group=1, std=HUNT_STD, kills=0))
        html_, _ = self.page(sheet([week()]))
        self.assertIn("No team with a kill yet.", visible(html_))
        self.assertNotIn("Best saved team", html_)
        self.assertIn("no team with a kill yet (closest try: 0 of 5 bosses beaten", html_)

    def test_the_next_floor_shows_its_heroes_once_alone_or_in_a_run(self):
        self.put(ACCT, "a.json", lineup("dura", 4132, 8e9, start=START))
        html_, _ = self.page(sheet([tower(floors=((33, 4132), (34, 4133)))]))
        self.assertIn("Test Treasure, floor 33", visible(html_))
        self.assertEqual(html_.count('<div class="mini-team">'), 1)
        self.put(ACCT, "b.json", lineup("dura", 4133, 8e9, start=START))  # a run of floors has them in its row
        html_, _ = self.page()
        self.assertEqual(html_.count('<div class="mini-team">'), 1)

    def test_a_hire_that_ends_today_is_no_team_for_tomorrow(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        self.put(ACCT, "b.json", lineup("dream-realm", 4002, 9e11, std=STD))
        roster_file(self.root, ACCT, [HERO_A], {HERO_B: DAY0 + 20 * HOUR - 30 * DAY})
        now, tomorrow = self.words(sheet()).split("Tomorrow (5 Oct)")
        self.assertIn("Best saved team", now)
        self.assertNotIn("Best saved team", tomorrow)
        self.assertIn("a hired hero whose hire has run out", tomorrow)

    def test_a_floor_never_won_has_no_team_and_its_try_is_in_details(self):
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, wins=0))
        html_, _ = self.page(sheet([tower(floors=((33, 4132),))]))
        text = visible(html_)
        self.assertIn("Floor 33: No winning team yet.", text)
        self.assertNotIn("won 0 of 3", text)
        self.assertIn("floor 33: no winning team yet (closest try: won 0 of 3 test battles, f)", html_)
        self.put(ACCT, "g.json", lineup("dura", 4132, 8e9, wins=2))
        self.assertIn("won 2 of 3 test battles", self.words())

    def test_a_roster_that_was_not_read_is_said(self):
        self.assertNotIn('data-roster="none"', self.page(sheet())[0])
        (self.root / "state" / f"roster-{ACCT}.json").unlink()
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        text = self.words()
        self.assertIn("Best saved team", text)
        self.assertRegex(text, "Your roster has not been read yet, so heroes are not checked|hired heroes are not checked")

    def test_a_result_saved_between_two_requests_shows(self):
        self.assertIn("No saved team yet.", self.words(sheet([realm()])))
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        self.assertIn("300 billion damage", self.words())

    def test_a_start_team_links_to_itself(self):
        doc = hunt(group=1, std=HUNT_STD, kills=2)
        doc["start"] = {"teams": [{"artifact": 8002, "heroes": [HERO_B], "squares": [7]}] * 5,
                        "best_of": {"kills": 5, "cost_ms": 90000, "seed": 11}, "scores": []}
        self.put(ACCT, "s.json", doc)
        self.assertIn('href="/modes/acct1/s?team=start"', self.page(sheet([week()]))[0])

    def test_no_open_floor(self):
        self.assertIn("You have passed every open floor. The next floor opens on 6 Oct.",
                      self.words(sheet([tower(floors=(), next_unlock="2024-10-06")])))
        self.assertIn("You have passed every open floor. ", self.words(sheet([tower(floors=())])))

    def test_floors_to_sweep_have_no_team_line(self):
        doc = sheet([tower(sweep=[33, 34], floors=((35, 4134),)), tower("2024-10-05", sweep=[36, 36], floors=())])
        now, tomorrow = self.words(doc).split("Tomorrow (5 Oct)")
        self.assertIn("Sweep floors 33 to 34 in the game, no battle needed. Floor 35: No saved team yet.", now)
        self.assertIn("Sweep floor 36 in the game, no battle needed. There is no other open floor.", tomorrow)
        for row in (tower(sweep=None), tower()):  # a sheet written before this has no `sweep`
            self.assertNotIn("Sweep", self.words(sheet([row])))

    def test_a_row_that_is_not_resolved_says_why_in_words(self):
        why = {"mode": "dream-realm", "date": "2024-10-04"}
        for step, want in (("panel", "do not hold this mode's screen yet"), ("calendar", "does not hold this day"),
                           ("season", "when the season began"), ("standard", "does not show the strength"),
                           ("other", "could not be worked out")):
            html_, _ = self.page(sheet([{**why, "step": step, "why": "give --boss-group 123"}]))
            self.assertIn(want, visible(html_), step)
            self.assertNotIn("--boss-group", visible(html_))
            self.assertIn("give --boss-group 123", html_)  # in Details

    def test_a_closed_mode_has_no_card(self):
        closed = {"mode": "dream-hunt", "date": "2024-10-04", "step": "closed", "why": "x", "closed": True}
        html_, _ = self.page(sheet([realm(), closed]))
        self.assertNotIn('data-mode="dream-hunt"', html_)
        self.assertIn("None of these modes is open", self.words(sheet([closed])))

    def test_the_assumed_cycle_is_said(self):
        self.assertIn("We assume that it starts again", self.words(sheet([realm(note="ASSUMED: cycle")])))

    def legend(self, floors=((60, 4259), (61, 4260)), **kw):
        return {"mode": "legend-trial", "date": "2024-10-04", "tower": 1, "season": 7, "unit": "legend-1", "done": 59, "cap": 61, "last": 200,
                "group": 4258, "source": "login", "source_ms": LOGIN * 1000, "sweep": None, "next_unlock": None, "by": "server",
                "floors": [list(f) for f in floors], **kw}

    def stored(self, floor, group, wins=13, seeds=13, login=LOGIN):
        """A file of `tools.floor_teams` (its `stage_doc` and `inputs`): the stored teams of one floor on 3 battles, then 10 fresh ones."""
        team, slots = [HERO_A, HERO_B], [1, 7, 8]
        score = {"wins": wins, "seeds": seeds, "damage": 8e9 * seeds}
        first, sure = [min(wins, 3), 3], wins == seeds >= 13
        fresh = [wins - 3, seeds - 3] if seeds > 3 else None
        self.put(ACCT, f"floor-teams-legend-trial-2024-10-04-t1-f{floor}.json", {
            "inputs": {"tool": "floor_teams", "seeds": 3, "fresh": 10, "seed_list": list(range(1, 14)), "size": 5, "stages": [group], "pets": False,
                       "battle": {"kind": "legend-trial", "std_level": 0, "mode": 1}, "account": {"login_ms": login * 1000}},
            "stages": {str(group): {
                "line": "x", "name": str(group), "group": group, "rule": 1, "start": None, "ranking": [{"team": team, **score}],
                "placed": [{"team": team, "order": team, **score, "orders": 0, "battles": seeds, "slots": slots, "pets": [], "sure": sure}],
                "formations": [{"order": team, "slots": slots, "pets": [], "sources": [], **score, "host_errors": 0, "first": first, "fresh": fresh,
                                "sure": sure}],
                "records": {"formations": 1, "cases": {"ok": 1}, "forms": "0"}}}})

    def test_a_floor_that_a_stored_team_made_sure_is_not_where_a_tower_stops(self):
        three = self.legend(floors=((60, 4259), (61, 4260), (62, 4261)), cap=62)

        def stop(since=None):
            results, newest = today.read_results(self.root, ACCT, LOGIN)
            row, = today.join([three], results, None, NOW, newest, since=since)
            return row["state"], row["stop"] and row["stop"]["floor"]
        self.stored(61, 4260)
        self.assertEqual(stop(), ("missing", 60))  # the floor above it: the stop stays
        self.put(ACCT, "a.json", lineup("legend-trial", 4259, 8e9, login=LOGIN * 1000))
        self.assertEqual(stop(), ("unfinished", 62))  # and is passed over once the floor below is won
        (self.root / ACCT / "a.json").unlink()
        self.stored(60, 4259)  # the floor it stops at
        self.assertEqual(stop(), ("unfinished", 62))
        for wins, seeds in ((12, 13), (2, 3), (0, 3), (3, 3), (8, 8)):  # no sure team; the last two by the word of the file: too few fresh battles
            self.stored(60, 4259, wins, seeds)
            self.assertEqual(stop(), ("unfinished", 60), wins)
        self.put(ACCT, "a.json", lineup("legend-trial", 4259, 8e9, login=LOGIN * 1000))  # the same floor by the ladder, sure
        for wins, seeds in ((12, 13), (2, 3), (3, 3), (8, 8)):
            self.stored(60, 4259, wins, seeds)
            self.assertEqual(stop(), ("unfinished", 62), wins)
        self.put(ACCT, "a.json", lineup("legend-trial", 4259, 8e9, wins=2, login=LOGIN * 1000))
        self.stored(60, 4259)  # and the other way round
        self.assertEqual(stop(), ("unfinished", 62))

    def test_a_stored_team_of_an_older_roster_is_not_sure(self):
        row = self.legend(floors=((60, 4259),), cap=60)
        self.stored(60, 4259, login=LOGIN - 9)
        then = (LOGIN - 9) * 1000
        for hero, want in ((then, "ready"), (LOGIN * 1000, "stale")):
            since = {"common": then, "heroes": {str(HERO_A): then, str(HERO_B): hero}, "artifacts": {"8001": then}}
            results, newest = today.read_results(self.root, ACCT, LOGIN)
            got, = today.join([row], results, None, NOW, newest, since=since)
            self.assertEqual((got["state"], (got["stop"] or {}).get("floor")), (want, None if want == "ready" else 60))

    def test_a_tower_of_legend_trial(self):
        html_, err = self.page(sheet([self.legend(), realm()]))
        text = visible(html_)
        self.assertEqual(err, "")
        for want in ("Legend Trial: Test Tower of Dawn, floors 60 to 61", "Floor 60 has no sure team yet.", "Finished: floor 59, from your login of",
                     "python -m tools.today at --acct acct1 legend-1=FLOOR", "Today: 0 of 2 ready, 2 none yet. None yet: Legend Trial: Test Tower of Dawn, "
                     "floors 60 to 61; Dream Realm: ", "Not counted yet: the other open modes."):
            self.assertIn(want, text)
        login = (LOGIN + 9) * 1000
        self.put(ACCT, "a.json", lineup("legend-trial", 4259, 8e9, login=login, start=START))
        self.assertIn("Sure teams for floor 60. Floor 61 has no sure team yet: the tests ended before it.", self.words())
        self.assertIn("1 not finished, 1 none yet. Not finished: Legend Trial", self.words())
        self.put(ACCT, "b.json", lineup("legend-trial", 4260, 8e9, wins=2, login=(LOGIN - 9) * 1000))
        self.assertIn("Floor 61 has no sure team: closest try won 2 of 3 test battles, before your last login.", self.words())
        self.put(ACCT, "b.json", lineup("legend-trial", 4260, 8e9, wins=2, login=login))
        self.assertIn("closest try won 2 of 3 test battles. It was not a full round of tests.", self.words())
        self.put(ACCT, "b.json", in_full(lineup("legend-trial", 4260, 8e9, wins=2, login=login)))
        text = self.words()
        self.assertIn("Floor 61 has no sure team: a full round of tests found none (closest try won 2 of 3 test battles).", text)
        self.assertIn("Today: 0 of 2 ready, 1 blocked, 1 none yet. Blocked: Legend Trial", text)
        self.put(ACCT, "b.json", lineup("legend-trial", 4260, 8e9, login=login, start=START))
        text = self.words()
        self.assertIn("A sure team for every open floor.", text)
        self.assertRegex(text, "one team, 3 of 3 test battles on every floor")
        for pat in FORBIDDEN:
            self.assertIsNone(re.search(pat, text, re.I), pat)

    def ascent_file(self, floor, date="2024-10-04", **kw):
        doc = lineup("stellar-ascent", 6200 + floor, 8e9, std=920, login=(LOGIN + 9) * 1000, **kw)
        doc["inputs"]["raid"] = {"raid": 9, "phase": 3, "floor": floor, "date": date, "squares": {"1": [-3, 0], "7": [0, 0], "8": [3, 3]},
                                 "phase_floors": [[1, 1000, 0], [2, 1010, 0], [3, 1100, 1.5]]}
        self.put(ACCT, f"stellar-ascent-{date}-p3-f{floor:02d}.json", doc)

    def test_stellar_ascent(self):
        row = {"mode": "stellar-ascent", "date": "2024-10-04", "unit": "ascent-9-3", "raid": 9, "phase": 3, "day": 20, "schedule": 800123,
               "done": 0, "source": "", "source_ms": 0, "cap": 3, "last": 3, "closes": DAY0 + DAY, "sweep": None, "next_unlock": None,
               "floors": [[1, 6201], [2, 6202], [3, 6203]]}
        self.ascent_file(1, date="2024-10-03")
        text = self.words(sheet([row]))
        for want in ("Stellar Ascent: raid 9, phase 3, floors 1 to 3", "Open until 5 Oct, 00:00 UTC.", "Floor 1 has no sure team yet.",
                     "Your floor is not known, so this starts at floor 1. Tell it: python -m tools.today at --acct acct1 ascent-9-3=FLOOR"):
            self.assertIn(want, text)
        self.assertNotIn("won 3 of 3", text)  # the file is of another day
        self.ascent_file(1)
        self.ascent_file(2)
        self.put(ACCT, "stellar-ascent-2024-10-04-p3-f03.json", '{"inputs"')
        html_, err = self.page()
        text = visible(html_)
        self.assertEqual(err, "")
        self.assertIn("Floor 2 is the highest with a sure team, and beating it also clears the floors below it. Sure teams for floors 1 to 2. Floor 3 has no sure team: no team of yours can do damage here", text)
        self.assertIn("Stellar Ascent: raid 9, phase 3, floor 2", text)
        self.assertIn("Today: 0 of 1 ready, 1 blocked. Blocked: Stellar Ascent", text)
        self.assertIn("None of these results could be compared with a real battle of this mode yet", text)
        self.assertNotIn("was read from the game on", text)  # nobody said the progress
        self.assertIn("Result files that cannot be read: stellar-ascent-2024-10-04-p3-f03.json.", html_)
        for pat in FORBIDDEN:
            self.assertIsNone(re.search(pat, text, re.I), pat)
        for path in ("/modes", "/modes/acct1/stellar-ascent-2024-10-04-p3-f02"):
            status, _, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertIn("Stellar Ascent: raid 9, phase 3, floor 2", visible(body))
        self.assertIn("won 3 of 3 test battles", visible(body))
        self.assertNotIn("board is not drawn", visible(body))

    def test_the_other_open_modes(self):
        rows = [{"name": "Test Maze", "closes": DAY0 + 3 * DAY, "why": "none"}, {"name": "", "closes": DAY0 + 4 * DAY, "why": "new"},
                {"name": "Over", "closes": NOW, "why": "none"}, {"name": "Arena" + XSS, "closes": 0, "why": "people"},
                {"name": "Far", "closes": DAY0 + 900 * DAY, "why": "unsure"}, {"name": "Night Maze", "opens": NOW + 3600, "closes": 0, "why": "card"},
                {"name": "Begun Maze", "opens": NOW, "closes": 0, "why": "a new word"}]
        html_, err = self.page(sheet(others={"rows": rows, "quiet": 4}))
        self.assertEqual(err, "")
        self.assertNotIn(XSS, html_)
        text = visible(html_).split("Other open modes")[1].split("Ends soon")[0]
        for want in ("Test Maze : no simulation yet. Open until 7 Oct, 00:00 UTC.", "An event : a new event that has not been read yet, so no simulation. "
                     "Open until 8 Oct, 00:00 UTC.", "no team can be tested ahead of them.", "Far : no simulation yet; whether it is open now was not read.",
                     "Night Maze : it gets a card here with the next sheet. It opens on 4 Oct, 11:00 UTC.", "Begun Maze : no card for it yet. Not listed",
                     "Not listed: 4 open shops, quests, passes, notices, gifts, votes, recruitment pools and other events without battles."):
            self.assertIn(want, text)
        self.assertNotIn("Over", text)
        self.assertEqual(text.count("Open until"), 2)
        for pat in FORBIDDEN:
            self.assertIsNone(re.search(pat, text, re.I), pat)
        self.assertNotIn('id="others"', self.page(sheet())[0])  # a sheet of an older version
        for bad in (5, {"rows": [{}], "quiet": 0}):
            html_, _ = self.page(sheet(others=bad))
            self.assertIn("Its list of other modes could not be read.", visible(html_))
            self.assertEqual(html_.count('data-mode="'), 4)

    def test_a_stage_line(self):
        row = {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": 7, "line": 2, "kind": "AFK", "first": 501, "done": 2, "cap": 40,
               "source": "login", "source_ms": LOGIN * 1000}
        entries = []

        def tested(n, wins, login=LOGIN * 1000):
            doc = lineup("x", 500 + n, 5e9, wins=wins, login=login)
            entries.append({"file": f"{n}.json", "stage": 500 + n, "inputs": doc["inputs"], "doc": doc["stages"][str(500 + n)]})
        self.app.site.saved = lambda stages: [x for x in entries if x["stage"] in stages]
        self.assertIn("AFK stages, stage 3 Finished: stage 2, from your login of", self.words(sheet([row])))
        tested(3, 2)
        tested(4, 3)
        tested(5, 0)
        html_, err = self.page()
        text = visible(html_)
        self.assertEqual(err, "")
        for want in ("Teams up to stage 4, without a gap. Stage 5: no winning team found yet.",
                     "Team for stage 3 : team found, won 2 of 3 test battles, not sure.", "The next 10 stages: Stage 3: team found, won 2 of 3 test battles, not sure "
                     "Stage 4: won 3 of 3 test battles Stage 5: no winning team found yet Stages 6 to 12: not tested yet", "Every stage of this line", "line-2=STAGE", "1 not finished. Not finished: AFK stages, stage 3."):
            self.assertIn(want, text)
        self.assertIn('href="/line/2"', html_)
        self.assertIn('href="/stage/503"', html_)
        for pat in FORBIDDEN:
            self.assertIsNone(re.search(pat, text, re.I), pat)
        for x in entries:
            x["inputs"]["account"]["login_ms"] -= 9
        self.assertIn("Stage 4: won 3 of 3 test battles, from your login of", self.words())
        tested(4, 0)
        self.assertIn("won 3 of 3 test battles; the tests with your newest login found no winning team, from your login of", self.words())
        entries.clear()
        for n in range(3, 20):
            tested(n, 3, LOGIN * 1000 - 5)
        text = self.words()
        self.assertIn("Teams up to stage 19, without a gap. Stage 20: not tested yet.", text)
        self.assertIn("Stages 3 to 12: won 3 of 3 test battles, from your login of", text)
        self.assertIn("You have passed every open stage.", self.words(sheet([{**row, "done": 40}])))
        lacking = {"mode": "stage-line", "date": "2024-10-04", "kind": "AFK", "step": "line", "why": "x"}
        self.assertIn("AFK stages Your login does not list these stages", self.words(sheet([lacking])))

    def test_primal_lord(self):
        row = {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "group": 8022, "schedule": 700, "closes": DAY0 + 2 * DAY,
               "source_ms": LOGIN * 1000, "attempts": {"left": 2, "max": 3, "state": "seen"}}
        text = self.words(sheet([row]))
        for want in ("Primal Lord: Alpha Maw", "Free attempts left today: 2 of 3", "The fighting days end on 6 Oct, 00:00 UTC, if they are counted from "
                     "the opening day, as we assume.", "New teams for this boss are not tested by themselves yet (OPT-74).", "No saved team yet.",
                     "Today: 0 of 1 ready, 1 none yet. None yet: Primal Lord: Alpha Maw."):
            self.assertIn(want, text)
        self.put(ACCT, "old.json", {**lord(best=9e11, boss=22, share=0.6), "login_ms": LOGIN * 1000 - 1, "stop": "local optimum"})
        self.put(ACCT, "other.json", lord(best=95e10, boss=23))
        text = self.words(sheet([row]))
        self.assertIn("900 billion damage as the typical best of 3 tries", text)
        self.assertIn("with the boss at 60% of its health.", text)
        self.assertIn("This team is from your login of", text)
        self.assertIn("Today: 0 of 1 ready, 1 from an older login.", text)
        self.put(ACCT, "new.json", {**lord(best=4e11, boss=22, share=0.4), "login_ms": LOGIN * 1000, "stop": "budget"})
        html_, err = self.page()
        text = visible(html_)
        self.assertEqual(err, "")
        self.assertIn("400 billion damage", text)  # of the newest login, though the older one made more
        self.assertNotIn("900 billion damage", text)
        self.assertIn("Today: 0 of 1 ready, 1 not finished.", text)
        self.put(ACCT, "new.json", {**lord(best=4e11, boss=22, share=0.4), "login_ms": LOGIN * 1000, "stop": "local optimum"})
        self.assertIn("Today: 1 of 1 ready.", self.words())
        for pat in FORBIDDEN:
            self.assertIsNone(re.search(pat, text, re.I), pat)
        self.assertIn(f"Primal Lord: {modes_pages.UNKNOWN}", self.words(sheet([{**row, "boss_unit": None}])))

    def test_a_stated_floor_and_a_tower_at_its_cap(self):
        (self.today / f"{ACCT}-progress.json").write_text(json.dumps({"version": 1, "units": {"legend-1": {"ms": NOW * 1000, "floor": 60, "season": 7}}}))
        text = self.words(sheet([self.legend()]))
        self.assertIn("Test Tower of Dawn, floor 61", text)
        self.assertIn("Finished: floor 60, as you said on", text)
        (self.today / f"{ACCT}-progress.json").write_text("{")
        html_, _ = self.page()
        self.assertIn("floors 60 to 61", visible(html_))
        self.assertIn("the file of stated floors cannot be read", html_)
        text = self.words(sheet([self.legend(floors=())]))
        self.assertIn("Legend Trial: Test Tower of Dawn Finished", text)
        self.assertIn("You have passed every open floor.", text)

    def test_the_boss_level_after_the_kill(self):
        self.teams()
        row = realm(boss=4002, next={"boss": 4001, "std_level": STD, "level": 6})
        html_, _ = self.page(sheet([row]))
        text = visible(html_)
        self.assertIn("Test Harvester, level 5 No saved team yet. After the kill: Test Harvester, Endless Best saved team", text)
        self.assertIn('data-state="missing"', html_)

    def test_where_the_search_of_a_level_starts(self):
        """`tools.starts write` names its files by their kind; a level with one from a shared lineup needs no word."""
        doc = sheet([realm(boss=4002, level=1, next={"boss": 4001, "std_level": STD, "level": 2})])
        example, strongest = today.START["example"], today.START["strongest"]
        folder = self.root / ACCT / "starts-2024-10-04"
        def said():
            html_, err = self.page(doc)
            self.assertEqual(err, "")
            return re.findall(r'<p class="muted" data-start="1">(.*?)</p>', html_)
        self.assertEqual(said(), [])  # no folder
        folder.mkdir(parents=True)
        self.assertEqual(said(), [])
        for names, want in ((["L1-example-0a", "L2-strongest"], [example, strongest]), (["L2-share-0b"], [example]), (["L1-share-0c"], []),
                            (["L20-example-0d"], [])):
            for name in names:
                (folder / f"dream-realm-{name}.json").write_text("{}", encoding="utf-8")
            self.assertEqual(said(), want, names)
        for path in folder.iterdir():
            path.unlink()
        (folder / "dream-realm-L2-mine.json").write_text("{}", encoding="utf-8")  # made by hand: nothing is known of it
        (folder / "dream-realm-L1-strongest.json").write_text("{}", encoding="utf-8")
        (folder / "dream-realm-L1-example-0a.json").write_text("{}", encoding="utf-8")
        self.assertEqual(said(), [example])
        self.assertLess(self.words().index(example), self.words().index("After the kill"))
        real = Path.iterdir
        with mock.patch.object(Path, "iterdir", lambda p: (_ for _ in ()).throw(PermissionError()) if p == folder else real(p)):
            self.assertEqual(said(), [])  # it cannot be read

    def test_a_boss_team_from_before_the_login_is_shown_with_a_note(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        text = self.words(sheet([realm()]))
        self.assertIn("This team is from your login of 2024-10-04 01:59 UTC, not rechecked since; it may still work.", text)
        self.assertIn("Best saved team", text)
        self.assertNotIn("Best team of your newest login", text)
        self.put(ACCT, "b.json", lineup("dream-realm", 4001, 1e11, std=STD, login=(LOGIN + 9) * 1000, slots=(2, 7, 8)))
        text = self.words()
        self.assertRegex(text, "Best saved team.*not rechecked since.*Best team of your newest login ?: 33.3 billion damage")

    def test_a_file_that_names_no_login_says_so(self):
        self.put(ACCT, "a.json", {"boss": 4001, "std_level": STD, "battles": 5, "seeds": [1], "damage": [3e11], "stop": "budget",
                                  "teams": [{"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}]})
        self.assertIn("(login not known), not rechecked since; it may still work", self.words(sheet([realm()])))

    def test_a_search_that_ended_on_its_limit(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN + 9) * 1000))
        text = self.words(sheet([realm()]))
        self.assertIn("The tests ended on their limit of battles", text)
        self.assertIn("Not finished: Dream Realm", text)

    def test_a_team_that_cannot_be_played_is_no_blocker(self):
        self.put(ACCT, "a.json", in_full(lineup("legend-trial", 4259, 8e9, login=(LOGIN + 9) * 1000)))
        roster_file(self.root, ACCT, [HERO_A])
        html_, _ = self.page(sheet([self.legend()]))
        self.assertIn("Floor 60 has no sure team that you can play. The saved team has a hero that is not on your roster.", visible(html_))
        self.assertIn('data-state="missing"', html_)

    def test_a_row_of_a_mode_this_page_does_not_know_is_counted(self):
        html_, err = self.page(sheet([{"mode": "moon-walk", "date": "2024-10-04"}, realm()]))
        self.assertEqual((err, re.findall(r'data-mode="([\w-]+)"', html_)), ("web: 1 of 2 rows of the day sheet cannot be drawn\n", ["dream-realm"]))
        self.assertIn("1 row of it could not be drawn.", visible(html_))
        rows = [tower(), self.legend(), week(), {**tower(), "mode": "stellar-ascent", "raid": 9, "phase": 2, "unit": "ascent-9-2", "season": 9, "source": ""},
                {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "closes": DAY0 + DAY, "source_ms": 1},
                {"mode": "stage-line", "date": "2024-10-04", "kind": "", "step": "config", "why": "x"}, realm()]
        html_, err = self.page(sheet(rows))
        self.assertEqual((err, len(re.findall(r'data-mode="', html_))), ("", len(rows)))  # every mode of `KNOWN` has a card
        self.assertEqual({r["mode"] for r in rows}, set(today.KNOWN))

    def test_what_closed_since_the_sheet_is_not_shown_or_counted(self):
        raid = {**tower(), "mode": "stellar-ascent", "raid": 9, "phase": 2, "unit": "ascent-9-2", "season": 9, "source": ""}
        for closes, shown in ((NOW + 1, 2), (NOW, 1), (0, 2)):
            html_, _ = self.page(sheet([realm(), {**raid, "closes": closes}]))
            self.assertEqual((html_.count('data-mode="stellar-ascent"'), f"Today: 0 of {shown} ready" in visible(html_)), (shown - 1, True))
        self.assertNotIn("could not be drawn", html_)

    def test_a_value_of_the_file_that_the_page_uses_itself_is_no_team(self):
        html_, err = self.page(sheet([realm(), {"mode": "dura", "date": "2024-10-04", "step": "tower", "why": "x", "near": 5, "team": 6}]))
        self.assertEqual((err, html_.count('data-mode="')), ("", 2))

    def test_the_attempts_of_another_day_are_at_most(self):
        for date, want in (("2024-10-04", "Free attempts left today: 7 of 10"), ("2024-10-03", "Free attempts left today: at most 7 of 10")):
            self.assertIn(want, self.words(sheet([realm(date, attempts={"left": 7, "max": 10, "state": "seen"})])))

    def crystals(self, **squares):
        path = self.root.parent / "web" / modes.STARTS_FILE
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"version": 1, "files": {}, "crystals": {k[1:]: v for k, v in squares.items()}}), encoding="utf-8")

    def test_a_team_on_the_crystals_square_stays_visible_and_never_counts(self):
        self.crystals(g4132=7, g4001=7)
        login = LOGIN * 1000
        self.put(ACCT, "floor.json", in_full(lineup("dura", 4132, 8e9, login=login)))
        self.put(ACCT, "realm.json", lineup("dream-realm", 4001, 9e11, std=STD, login=login))
        for doc, link in ((tower(floors=[(33, 4132)]), "floor"), (realm(), "realm")):
            html_, err = self.page(sheet([doc]))
            text = visible(html_)
            self.assertEqual(err, "")
            self.assertIn("The saved team stands on the crystal's square, so its result is wrong. Do not use it; it has to be run again.", text)
            self.assertIn("Today: 0 of 1 ready, 1 none yet.", text)
            self.assertIn(f'href="/modes/{ACCT}/{link}', html_)
            self.assertNotIn("not on your roster", text)
            self.assertNotIn("Best saved team", text)
        doc = lineup("dura", 4132, 8e9, login=login, placed_=False)  # it names no squares
        self.put(ACCT, "floor.json", doc)
        text = self.words(sheet([tower(floors=[(33, 4132)])]))
        self.assertIn("The squares of the saved team are not known, and one square of this battle is the crystal's, so its result may be wrong.", text)
        self.assertIn("Today: 0 of 1 ready", text)
        self.put(ACCT, "good.json", lineup("dura", 4132, 1e9, login=login, slots=(1, 6, 8)))  # another team beside it that may be used
        self.assertIn("Today: 1 of 1 ready", self.words())

    def test_a_stage_team_that_must_not_be_used(self):
        row = {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": 7, "line": 2, "kind": "AFK", "first": 501, "done": 2, "cap": 3,
               "source": "login", "source_ms": LOGIN * 1000}
        doc = lineup("x", 503, 5e9, login=LOGIN * 1000)
        self.app.site.saved = lambda stages: [{"file": "a.json", "stage": 503, "inputs": doc["inputs"], "doc": doc["stages"]["503"]}]
        self.assertIn("Today: 1 of 1 ready", self.words(sheet([row])))
        self.crystals(g503=7)
        text = self.words()
        self.assertIn("Saved team for stage 3 that does not count : won 3 of 3 test battles, but not a team to use: the saved team stands on the crystal's square", text)
        self.assertIn("Today: 0 of 1 ready, 1 none yet.", text)
        self.crystals()
        roster_file(self.root, ACCT, [HERO_A], {HERO_B: DAY0 + 20 * HOUR - 30 * DAY})  # the hire ends tonight
        text = self.words(sheet([row, {**row, "date": "2024-10-05"}]))
        self.assertIn("Today: 1 of 1 ready", text)
        self.assertIn("Tomorrow: 0 of 1 ready, 1 none yet.", text)
        self.assertIn("not a team to use: the saved team has a hired hero whose hire has run out", text)
        roster_file(self.root, ACCT, [HERO_A])
        self.assertIn("not a team to use: the saved team has a hero that is not on your roster", self.words(sheet([row])))

    def test_every_text_of_the_new_parts_is_escaped(self):
        html_, _ = self.page(sheet([self.legend(unit=XSS, source_ms=LOGIN * 1000, floors=())]))
        self.assertNotIn(XSS, html_)
        self.assertIn(pages.html.escape(XSS), html_)

    def test_many_floors_and_files_draw_in_a_second(self):
        rows = [self.legend(floors=[(n, 4199 + n) for n in range(k, k + 60)], unit=f"legend-{k}") for k in (1, 41, 81, 121)]
        for n in range(300):
            self.put(ACCT, f"f{n}.json", lineup("legend-trial", 4200 + n % 180, 8e9, wins=n % 4))
        self.write(sheet(rows))
        self.page()
        start = time.perf_counter()
        self.assertIn(" ready", self.page()[0])
        self.assertLess(time.perf_counter() - start, 1)

    def test_tomorrow_is_a_closed_fold(self):
        html_, _ = self.page(sheet())
        fold = re.search(r'<details class="tomorrow" data-key="today-tomorrow">.*?</details>', html_, re.S).group(0)
        self.assertIn("Tomorrow (5 Oct)", fold)
        self.assertIn("Test Harvester, level 5", fold)
        self.assertNotIn("Free attempts", fold)
        self.assertNotIn('class="tomorrow"', self.page(sheet([realm()]))[0])

    def test_one_minute_before_and_at_midnight(self):
        self.write(sheet())
        self.app.modes_now = DAY0 + DAY - 60
        text = self.words()
        self.assertIn("Dream Realm: Test Harvester, Endless", text.split("Tomorrow")[0])
        self.assertIn("Resets in 1 min", text)
        self.assertNotIn("before the last daily reset", text)
        self.app.modes_now = DAY0 + DAY
        text = self.words()
        self.assertIn("Dream Realm: Test Harvester, level 5", text)
        self.assertNotIn("Endless", text)
        self.assertNotIn("Free attempts left", text)
        self.assertIn("Resets in 24 h 0 min", text)
        self.assertIn("before the last daily reset", text)

    def test_a_login_before_the_last_reset_has_a_banner(self):
        for at in (DAY0 - 1, DAY0):
            self.newest(at)
            self.assertEqual('data-stale="reset"' in self.page(sheet(newest_login=at))[0], at < DAY0)

    def test_an_unchecked_hunt_team_with_kills_at_another_level_is_not_missed_behind_a_checked_one_without(self):
        none = {"best": {"best_of": {"kills": 0, "cost_ms": 1}}, "seeds": [4]}
        self.put(ACCT, "checked.json", hunt(group=1, std=HUNT_STD + 1, kills=0, val=none))
        self.put(ACCT, "kills.json", hunt(group=1, std=HUNT_STD + 1, kills=4, slots=[2, 7, 8]))
        entries = modes.classify(modes.read_all(self.root, ACCT), None, NOW)
        self.assertEqual([x["source"][0] for x in entries if x["best"]], ["checked.json"])  # why `best` alone misses it
        self.assertIn('<a href="/modes/acct1/kills">Saved team at another strength</a>', self.page(sheet([week()]))[0])

    def test_a_result_made_before_the_newest_login_is_flagged(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, login=(LOGIN - 1) * 1000))
        text = self.words(sheet([realm(), tower()]))
        self.assertEqual((text.count("Made before your last level-up."), text.count("not rechecked since; it may still work.")), (1, 2))  # a floor's table has the first
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=LOGIN * 1000))
        self.assertEqual(self.words().count("Made before your last level-up."), 1)

    def test_a_result_of_an_older_login_that_changed_nothing_is_not_flagged(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, login=(LOGIN - 1) * 1000))
        then = {"common": LOGIN * 1000 - 5000, "heroes": {str(h): LOGIN * 1000 - 5000 for h in (HERO_A, HERO_B)}, "artifacts": {"8002": LOGIN * 1000 - 5000}}
        text = self.words(sheet([realm(), tower()], roster={"key": "0" * 16, "since": then}))
        self.assertNotIn("Made before your last level-up.", text)
        self.assertNotIn("not rechecked since", text)
        then["heroes"][str(HERO_B)] = LOGIN * 1000
        text = self.words(sheet([realm(), tower()], roster={"key": "0" * 16, "since": then}))
        self.assertEqual((text.count("Made before your last level-up."), text.count("not rechecked since; it may still work.")), (1, 2))

    def test_a_sheet_of_an_older_version_is_drawn_with_a_note(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=LOGIN * 1000))
        old = sheet([realm()], version=1)
        del old["roster"]
        html_, err = self.page(old)
        self.assertEqual((re.findall('class="banner" data-stale="([a-z ]+)"', html_), err), (["version"], ""))
        self.assertIn("It was made by an older version of this site", html_)
        self.assertEqual(part(html_, "play"), part(self.page(sheet([realm()]))[0], "play"))

    def test_a_sheet_whose_roster_cannot_be_read_says_so_and_is_drawn(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        for bad in (None, {"since": {"common": 1}}):
            text = self.words(sheet([realm()], roster=bad))
            self.assertIn("changes of the roster", text)
            self.assertIn("not rechecked since", text)
        self.assertNotIn("changes of the roster", self.words(sheet([realm()])))

    def test_what_ends_soon(self):
        rows = [event("closes: Made-up Raid - part 3 (id 99000005)", DAY0 + 2 * DAY), event("item 55 expires", DAY0 + DAY, "expires"),
                event("the season ends", NOW + 60, "season ends"), event("opens: New (id 5)", DAY0 + DAY, "opens"),
                event("closes: Gone (id 6)", NOW), event("closes: Far (id 7)", NOW + 7 * DAY + 1),
                event("closes: Made-up Fair (id 99000001)", DAY0 + 3 * DAY), event("closes: Made-up Fair (id 99000002)", DAY0 + 3 * DAY),
                event("closes: Made-up Climb - enemy in the pack: 3 of 3 groups (id 99000003)", DAY0 + 4 * DAY),
                event("closes: Made-up Stall - parameter 12 (id 99000004) (condition not evaluated)", DAY0 + 5 * DAY)]
        html_, _ = self.page(sheet(events={"read": True, "why": "", "days": 7, "rows": rows}))
        got = [re.sub("<[^>]+>", "", x) for x in re.findall("<li>(.*?)</li>", part(html_, "ends"))]
        self.assertEqual(got, ["Made-up Raid - part 3: 6 Oct, 00:00 UTC (in 2 days)", "An item in your bag expires: 5 Oct, 00:00 UTC (tomorrow)",
                               "The season ends: 4 Oct, 10:01 UTC (today)", "Made-up Fair: 7 Oct, 00:00 UTC (in 3 days)",
                               "Made-up Climb: 8 Oct, 00:00 UTC (in 4 days)", "Made-up Stall: 9 Oct, 00:00 UTC (in 5 days)"])

    def test_an_event_that_opens_again_as_it_closes_does_not_end(self):
        at = DAY0 + 2 * DAY
        rows = [event("closes: Made-up Maze (id 1)", at), event("opens: Made-up Maze (id 1)", at, "opens"),
                event("closes: Made-up Fair (id 2)", at), event("opens: Made-up Fair (id 2)", at + 1, "opens"),
                event("closes: Made-up Climb (id 3)", at), event("opens: Made-up Raid (id 4)", at, "opens")]
        for row in rows:
            row["id"] = int(row["text"][-2])
        text = part(self.page(sheet(events={"read": True, "why": "", "days": 7, "rows": rows}))[0], "ends")
        self.assertNotIn("Made-up Maze", text)
        self.assertIn("Made-up Fair", text)
        self.assertIn("Made-up Climb", text)

    def test_events_not_read_and_none(self):
        none = {"read": False, "why": "not read (exit 3)", "days": 7, "rows": []}
        self.assertIn("The list of events could not be read.", self.words(sheet(events=none)))
        self.assertIn("Nothing ends in the next 7 days.", self.words(sheet()))

    def test_claims_and_chores(self):
        rows = [counter("free gifts", 3), counter("battles", 9, "Mode A", "attempt"), counter("done", 0), counter("sweeps", 2, "Union Campaign"),
                counter("gifts", 1, "Mode B", "chore", "weekly", DAY0 + 3 * DAY, open="not read"), counter("boxes", 4, reset=NOW, state="at most")]
        html_, _ = self.page(sheet(counters=rows))
        got = [re.sub("<[^>]+>", "", x) for x in re.findall("<li>(.*?)</li>", part(html_, "resets"))]
        self.assertEqual(got, ["Free gifts: 3 of 5", "Union Campaign: sweeps: 2 of 5",
                               "Mode B: gifts (this week): 1 of 5, if it is open for you", "Boxes"])
        self.assertIn("Resets in 14 h 0 min", html_)
        self.assertIn("Nothing left to claim.", self.words(sheet(next_daily=None)))

    def test_a_name_with_a_chinese_character_is_replaced(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', 901, ?, 'miss', 'c')", (HAN,))
        rows = [event(f"closes: {HAN} (id 1)", DAY0 + DAY)]
        html_, _ = self.page(sheet([week()], events={"read": True, "why": "", "days": 7, "rows": rows}))
        self.assertNotIn(HAN[0], html_)
        self.assertIn("An event whose name is not in English", html_)

    def test_every_string_is_escaped_and_there_is_no_style_and_no_script_of_its_own(self):
        rows = [realm(note=XSS, attempts={"left": 1, "max": 2, "state": XSS}), {"mode": "dura", "date": "2024-10-04", "step": XSS, "why": XSS}]
        html_, err = self.page(sheet(rows, counters=[counter(XSS, 1, XSS.upper()), counter(XSS, 1)], events={
            "read": True, "why": XSS, "days": 7, "rows": [event(XSS, DAY0 + DAY)]}))
        self.assertEqual(err, "")
        self.assertNotIn(XSS, html_)
        self.assertNotIn(XSS.upper(), html_)
        self.assertNotIn("style=", html_)
        self.assertEqual(re.findall("<script[^>]*>", html_), ['<script src="/static/live.js" defer>'])

    def test_no_id_file_name_seed_or_standard_level_outside_details(self):
        self.teams()
        rows = [event("closes: Raid (id 99000006)", DAY0 + DAY)]
        lacking = [realm("2024-10-05", 4009123), tower("2024-10-05", ((1, 4999123),)), week("2024-10-05", group=4077123)]
        html_, _ = self.page(sheet(sheet()["rows"][:3] + lacking, events={"read": True, "why": "", "days": 7, "rows": rows}))
        text = visible(html_)
        for pattern in FORBIDDEN:
            self.assertIsNone(re.search(pattern, text, re.I), pattern)
        self.assertIn("name not known yet", text)
        details = html_[html_.index('<details class="tech"'):]
        for ident in (STD, HUNT_STD, 4001, 4132, 4009123, 99000006):
            self.assertNotIn(str(ident), text)
            self.assertIn(str(ident), details)
        self.assertIn("realm-a.json", details)
        self.assertIn("(searched by the row tools.modes dream-realm of scripts/pc.py)", details)
        self.assertNotIn('<details class="tech" open', html_)


class Runner(Fx):
    """The paragraph of the daily runner (OPT-75), from the file that scripts/daily.py writes."""

    def setUp(self):
        super().setUp()
        self.today.mkdir(parents=True, exist_ok=True)
        self.lock = open(self.today / f"{ACCT}-daily.lock", "a", encoding="utf-8")
        self.addCleanup(self.lock.close)
        fcntl.flock(self.lock, fcntl.LOCK_EX)

    def note(self, raw=None, **kw):
        doc = {"version": 1, "pid": 1, "state": "running", "since": NOW * 1000, "run": "d1004-lt-2-f7-a1", "text": "a made-up sentence",
               "fix": None, "check": None, "login": None, **kw}
        (self.today / f"{ACCT}-run.json").write_bytes(json.dumps(doc).encode() if raw is None else raw)
        html_ = self.page(sheet())[0]
        found = re.search(r'<p class="(\w+)" data-runner="([a-z-]+)">(.*?)</p>', html_)
        self.assertIn('id="play"', html_)
        return (found[1], found[2], found[3], html_) if found else None

    def test_every_state(self):
        for state, css in (("running", "muted"), ("waiting", "muted"), ("idle", "muted"), ("held", "muted"), ("no-answer", "banner"),
                           ("stopped", "banner")):
            got = self.note(state=state, fix="scripts/pc.py parity", login={"at": 1, "ok": False, "text": "the login failed"})
            self.assertEqual(got[:2], (css, state))
            for text in ("since 2024-10-04 10:00 UTC", "run d1004-lt-2-f7-a1", "a made-up sentence", "<code>scripts/pc.py parity</code>",
                         "Last login: the login failed"):
                self.assertIn(text, got[2])
            self.assertLess(got[3].index("data-runner"), got[3].index('id="play"'))

    def test_a_runner_that_is_gone(self):
        self.lock.close()  # the number in the file may be another process's by now
        for state in ("running", "held", "waiting", "no-answer", "idle"):
            got = self.note(state=state)
            self.assertEqual(got[:2], ("banner", "stopped"))
            self.assertIn(f"left no word. It was {state}: a made-up sentence", got[2])
            self.assertIn("run --detach</code>", got[2])
        self.assertEqual(self.note(state="idle", pid=None)[:2], ("muted", "idle"))  # `once` ends so
        (self.today / f"{ACCT}-daily.lock").unlink()
        self.assertEqual(self.note(state="running")[:2], ("banner", "stopped"))

    def test_what_it_says_is_escaped(self):
        got = self.note(text=XSS + HAN, fix=XSS, run=XSS, login={"at": 1, "ok": True, "text": XSS + HAN})
        self.assertNotIn(XSS, got[3])
        self.assertNotIn(HAN, got[3])

    def test_no_file_or_a_bad_one(self):
        self.assertNotIn("data-runner", self.page(sheet())[0])
        for raw in (b"", b"[]", b"{", b"\xff"):
            self.assertIsNone(self.note(raw=raw), raw)
        for bad in ({"version": 2}, {"state": "else"}, {"state": []}, {"login": 3}, {"text": None, "run": 3}):
            self.assertIsNone(self.note(**bad), bad)


class Upgrade(Fx):
    PLAN = {"timeline": []}
    LIST = '<section class="up" id="now"><h2>Buy now</h2><ol>' + "".join(f"<li><b>Step {n}</b></li>" for n in range(5)) + "</ol></section>"

    def part(self, plan=PLAN, reasons=(), now=LIST):
        broken = isinstance(reasons, Exception)
        with mock.patch.object(today.upgrades, "load", lambda root, name: (plan, None if plan else "x")), \
                mock.patch.object(today.upgrades, "_reasons", mock.Mock(side_effect=reasons if broken else None, return_value=reasons)), \
                mock.patch.object(today.upgrades, "_Words", lambda app, plan: None), \
                mock.patch.object(today.upgrades, "_now", lambda w, plan: now):
            return part(self.page(sheet())[0], "upgrade")

    def test_the_first_three_steps(self):
        got = self.part()
        self.assertEqual(re.findall("Step ([0-9])", got), ["0", "1", "2"])
        self.assertIn('<a href="/upgrades">', got)
        self.assertNotIn("banner", got)

    def real(self, plan, ms=None, now=None, pack="p"):
        """The part with the real functions of `/upgrades`; the site's newest login is `ms`, else the plan's."""
        self.app.modes_now = now or tu.NOW
        self.app.site._pack = pack
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [
                ("account_login_ms", str(ms or plan["stamp"]["login_ms"])), ("account_name", ACCT)])
        with mock.patch.object(today.upgrades, "load", lambda root, name: (plan, None)), \
                mock.patch.object(today.upgrades, "_roster_login", lambda app, name: 0):
            return part(self.page(sheet())[0], "upgrade")

    def test_every_reason_shows_its_banner_above_the_first_steps(self):
        plan = tu.undecided()
        made = plan["stamp"]["login_ms"]
        fresh = self.real(plan)
        self.assertNotIn("banner", fresh)
        self.assertEqual(fresh.count("<li>"), 3)
        newer = {**plan, "newer_pack": "x"}
        for about, want, got in (
                ("check", "failed its own check", self.real({**plan, "checked": {}})),
                ("login", "You have logged in since this plan was made", self.real(plan, ms=made + 60000)),
                ("login", "does not know the newest login", self.real(plan, ms="x")),
                ("season", "season of this plan is not running", self.real(plan, now=tu.NOW + 10 * tu.DAY)),
                ("pack", "made with another game version", self.real(plan, pack="q")),
                ("pack", "it changes the costs", self.real({**newer, "newer_tables": "differ"})),
                ("pack", "could not be compared", self.real({**newer, "newer_tables": "unknown"}))):
            with self.subTest(want):
                self.assertEqual(re.findall('class="banner" data-stale="([a-z ]+)"', got), [about])
                self.assertIn(want, got)
                self.assertIn(f"This plan is from the login of {today.levels.ms_text(made)}.", got)
                self.assertIn("<code>python -m tools.upgrades all --acct", got)
                self.assertEqual(re.findall("<li>.*?</li>", got, re.S), re.findall("<li>.*?</li>", fresh, re.S))
                self.assertLess(got.index("banner"), got.index("<ol>"))

    def test_an_old_plan_whose_steps_cannot_be_drawn_keeps_its_banner(self):
        plan = tu.undecided()
        plan["timeline"] = [{"kind": "buy"}]
        got = self.real(plan)
        self.assertIn('data-stale="check"', got)
        self.assertIn("The upgrade plan could not be read.", got)

    def test_no_plan_a_broken_one_and_nothing_to_buy(self):
        self.assertIn("There is no upgrade plan yet.", self.part(plan=None))
        self.assertIn("could not be read", self.part(reasons=KeyError("x")))
        self.assertIn("Nothing to buy now.", self.part(now="<section><p>Nothing.</p></section>"))

    def test_the_real_functions_on_a_made_up_plan(self):
        plan = tu.undecided()
        w = today.upgrades._Words(self.app, plan)
        steps = re.findall("<li>(.*?)</li>", today.upgrades._now(w, plan), re.S)
        self.assertEqual(len(steps), 4)
        self.assertIn("stop at level", steps[0])


class Serve(unittest.TestCase):
    def test_serve_sets_the_folder_the_command_writes_to(self):
        """READ in tools/web.py: the folder is the main work folder's `today`, as `tools.today` writes it."""
        text = Path(pages.__file__).resolve().parents[2].joinpath("tools", "web.py").read_text(encoding="utf-8")
        self.assertIn('app.today_root = work / "today"', text)

    def test_the_sheet_the_command_writes_passes(self):
        from tests import test_today_sheet as ts
        from tools import today_sheet
        with ts.readers():
            rows = today_sheet.targets(NS(cfg=None), (LOGIN * 1000, ts.a_user()), {"dream-realm": ts.a_panel(), "dura": None}, NOW, 2)
        counters = {"rows": [], **{k: 0 for k in ("now", "clock", "clock_behind", "newest_login", "newest_state", "next_daily", "next_weekly")}}
        doc = json.loads(json.dumps(today_sheet.sheet_doc(ACCT, rows, counters, {"read": False, "why": "", "days": 7, "rows": []}, 2)))
        self.assertIs(today.check_doc(doc, ACCT), doc)
        self.assertLessEqual({r["mode"] for r in rows}, set(modes.LABEL))


if __name__ == "__main__":
    unittest.main()
