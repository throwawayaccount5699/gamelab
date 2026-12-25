"""SRV-19: the page `/today` (`gamelab.web.today`) on made-up sheets, saved teams and a made-up cache (invented ids).

The sheets are written by hand in the shape of `tools.today_sheet.sheet_doc`; one test makes them with it. Nothing is read
from the work folder but in the last class."""
import contextlib
import io
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab.web import modes, pages, today
from tests.test_web_modes import FORBIDDEN, HERO_A, HERO_B, MODE_NAMES, ModesCase, hunt, lineup, roster_file, visible
from tests.test_web_server import XSS

DAY, HOUR = 86400, 3600
DAY0 = 20000 * DAY  # 2024-10-04 00:00 UTC
NOW = DAY0 + 10 * HOUR
LOGIN = DAY0 + 2 * HOUR
ACCT = "acct1"
STD, HUNT_STD = 700777, 700888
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
    return {"version": 1, "account": ACCT, "days": 2, "rows": rows, "counters": [], "now": LOGIN + 60, "clock": "machine clock",
            "clock_behind": 0, "newest_login": LOGIN, "newest_state": LOGIN, "next_daily": DAY0 + DAY, "next_weekly": DAY0 + 3 * DAY,
            "events": {"read": True, "why": "", "days": 7, "rows": []}, **kw}


class Fx(ModesCase):
    def setUp(self):
        super().setUp()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(MODE_NAMES),))
            for i, n in enumerate(("Alpha Maw", "Beta Veil", "Gamma Shroom", "Delta Brute", "Epsilon Star"), 901):
                self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, ?, 'en', ?)", (i, n, f"c{i}"))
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

    def words(self, doc=None):
        return visible(self.page(doc)[0])

    def teams(self):
        self.put(ACCT, "realm-a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN + 9) * 1000))
        self.put(ACCT, "hunt-a.json", hunt(group=1, std=HUNT_STD))
        for floor in (4132, 4133):
            self.put(ACCT, f"dura-{floor}.json", lineup("dura", floor, 8e9, login=(LOGIN + 9) * 1000))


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
        self.refused("not a version 1 sheet", sheet(version=2))
        self.refused("no counters", sheet(counters=None))
        self.refused("a row without a mode", sheet([{"mode": "arena", "date": "2024-10-04"}]))
        self.refused("cannot be drawn", sheet([{"mode": "dream-realm", "date": "2024-10-04"}]))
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

    def test_a_sheet_without_today(self):
        self.app.modes_now = NOW + 2 * DAY
        html_, err = self.page(sheet())
        self.assertIn('data-old="1"', html_)
        self.assertIn("This sheet has no row for today (6 Oct). Make a new one: <code>python -m tools.today sheet --acct acct1</code>.", html_)
        self.assertNotIn("<section", html_)
        self.assertEqual(err, "")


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
        self.assertIn("tested at another one", self.words())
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

    def test_the_next_floor_shows_its_heroes_when_it_stands_alone(self):
        self.put(ACCT, "a.json", lineup("dura", 4132, 8e9))
        html_, _ = self.page(sheet([tower(floors=((33, 4132), (34, 4133)))]))
        self.assertIn("<h4>Floor 33</h4>", html_)
        self.assertEqual(html_.count('<div class="mini-team">'), 1)
        self.put(ACCT, "b.json", lineup("dura", 4133, 8e9))  # a run of floors has them in its row
        html_, _ = self.page()
        self.assertNotIn("<h4>Floor 33</h4>", html_)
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
        self.assertIn('data-login="old"', self.page(sheet(newest_login=DAY0 - 1))[0])
        self.assertNotIn('data-login="old"', self.page(sheet(newest_login=DAY0))[0])

    def test_a_result_made_before_the_newest_login_is_flagged(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, login=(LOGIN - 1) * 1000))
        self.assertEqual(self.words(sheet([realm(), tower()])).count("Made before your last level-up."), 2)
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=LOGIN * 1000))
        self.assertEqual(self.words().count("Made before your last level-up."), 1)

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


class Upgrade(Fx):
    PLAN = {"timeline": []}
    LIST = '<section class="up" id="now"><h2>Buy now</h2><ol>' + "".join(f"<li><b>Step {n}</b></li>" for n in range(5)) + "</ol></section>"

    def part(self, plan=PLAN, refusal=None, now=LIST):
        with mock.patch.object(today.upgrades, "load", lambda root, name: (plan, None if plan else "x")), \
                mock.patch.object(today.upgrades, "_refusal", mock.Mock(side_effect=refusal if isinstance(refusal, Exception) else None,
                                                                         return_value=refusal)), \
                mock.patch.object(today.upgrades, "_Words", lambda app, plan: None), \
                mock.patch.object(today.upgrades, "_now", lambda w, plan: now):
            return part(self.page(sheet())[0], "upgrade")

    def test_the_first_three_steps(self):
        got = self.part()
        self.assertEqual(re.findall("Step ([0-9])", got), ["0", "1", "2"])
        self.assertIn('<a href="/upgrades">', got)

    def test_a_refused_plan_shows_its_sentence_and_no_step(self):
        got = self.part(refusal=("season", "The season of this plan is not running now."))
        self.assertIn('data-refused="season">The season of this plan is not running now.', got)
        self.assertNotIn("Step", got)

    def test_a_plan_of_an_older_login_says_so_in_plain_words(self):
        """With the real refusal, whose text this depends on."""
        from tests import test_web_upgrades as tu
        plan = tu.undecided()
        made = plan["stamp"]["login_ms"]
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [("account_login_ms", str(made + 60000)), ("account_name", ACCT)])
        with mock.patch.object(today.upgrades, "load", lambda root, name: (plan, None)):
            got = part(self.page(sheet())[0], "upgrade")
        self.assertIn(f'data-refused="login">This plan is from an older login ({today.levels.ms_text(made)}). '
                      "It will be made again after the next upgrade run.</p>", got)
        self.assertNotIn("<code>", got)
        self.assertNotIn("<li>", got)

    def test_no_plan_a_broken_one_and_nothing_to_buy(self):
        self.assertIn("There is no upgrade plan yet.", self.part(plan=None))
        self.assertIn("could not be read", self.part(refusal=KeyError("x")))
        self.assertIn("Nothing to buy now.", self.part(now="<section><p>Nothing.</p></section>"))

    def test_the_real_functions_on_a_made_up_plan(self):
        from tests import test_web_upgrades as tu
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
