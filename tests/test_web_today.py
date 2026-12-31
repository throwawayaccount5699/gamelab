"""SRV-19: the page `/today` (`gamelab.web.today`) on made-up sheets, saved teams and a made-up cache (invented ids).

The facts are read from the document (`today_doc`); `Drawn` holds the few tests of the page that React draws from it.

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

from gamelab.web import home, modes, modes_pages, pages, server, today
from tests import test_web_upgrades as tu
from tests.test_history import _dead_pid
from tests.test_web_modes import FORBIDDEN, HERO_A, HERO_B, MODE_NAMES, START, ModesCase, hunt, in_full, lineup, lord, roster_file, visible
from tests.test_web_server import XSS
from tests.web_nav import nav_links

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


def _day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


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
            return server.route(self.app, "/today", {})[2].decode("utf-8"), err.getvalue()

    def doc(self, doc=None):
        """The document of the page (`today.today_doc`); what stderr got is in `self.err`."""
        if doc is not None:
            self.write(doc)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = today.today_doc(self.app, {}, self.app.modes_now)
        self.err = err.getvalue()
        return got

    def props(self, doc=None):
        """What the document says of the sheet."""
        return self.doc(doc)["props"]["sheet"]

    def cards(self, doc=None):
        """The cards of the first day."""
        return self.props(doc)["days"][0]["cards"]

    def card(self, doc=None):
        got, = self.cards(doc)
        return got

    def count(self, doc=None, day=0):
        """(ready, open, {state: the titles of its targets}) of a day."""
        got = self.props(doc)["counts"][day]
        return got["ready"], got["open"], {x["state"]: x["targets"] for x in got["rest"]}

    def about(self, doc=None):
        """What the reasons are about why the sheet may be off."""
        return [x["about"] for x in self.props(doc)["reasons"]]

    def plain(self, props):
        """Asserts that no id, file name, seed or standard level is in what a player reads; gives that text."""
        text = "\n".join(texts(without(props)))
        for pattern in FORBIDDEN:
            self.assertIsNone(re.search(pattern, text, re.I), pattern)
        return text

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


NOT_READ = ("details", "href", "face", "command", "result", "fix")  # addresses, commands and the closed fold


def texts(value):
    """Every text of a document that a player reads."""
    if isinstance(value, str):
        yield value
    for x in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from texts(x)


def without(value):
    if isinstance(value, dict):
        return {k: without(v) for k, v in value.items() if k not in NOT_READ}
    return [without(x) for x in value] if isinstance(value, list) else value


class Document(Fx):
    def test_the_whole_document_is_plain_data(self):
        """No markup and nothing escaped."""
        self.teams()
        with self.db:
            self.db.execute("UPDATE names SET name = 'Tom & Jerry''s' WHERE kind = 'unit' AND id = 901")
        others = {"rows": [{"name": "Fair & Square", "closes": DAY0 + 3 * DAY, "why": "none"}], "quiet": 4}
        doc = self.doc(sheet(others=others, counters=[counter("boxes & bags", 2)], events={"read": True, "why": "", "days": 7, "rows": [
            event("closes: Fair & Square (id 1)", DAY0 + 2 * DAY)]}))
        self.assertEqual((doc["page"], doc["title"], set(doc["props"])), ("Today", "Today", {"account", "command", "refresh", "seconds", "notes", "sheet"}))
        self.assertEqual(json.loads(json.dumps(doc, allow_nan=False)), doc)  # no tuple and no key that is not a text
        text = json.dumps(doc["props"])
        self.assertNotRegex(text, r"<|&\w+;|&#")
        for want in ("Fair & Square", "Boxes & bags", "Tom & Jerry's"):
            self.assertIn(want, text)
        cards = doc["props"]["sheet"]["days"][0]["cards"]
        self.assertEqual([(c["mode"], c["state"]) for c in cards], [("dura", "unfinished"), ("dream-realm", "unfinished"), ("dream-hunt", "unfinished")])

    def test_a_minute_later_it_is_the_same(self):
        """A page that changes every minute is drawn anew every minute: it holds when the reset is, not how long until then."""
        doc = self.doc(sheet(counters=[counter("boxes", 2)]))
        self.app.modes_now = NOW + 60
        self.assertEqual(self.doc(), doc)
        self.assertEqual(self.props()["reset"], DAY0 + DAY)

    def test_a_target_has_no_team_only_when_no_part_of_it_has_one(self):
        self.teams()
        rows = [realm(), realm(boss=4002, next={"boss": 4001, "std_level": STD, "level": 6}), realm(boss=4002), tower(), tower(floors=((35, 4134),)),
                tower(floors=(), sweep=[33, 34]), {"mode": "dura", "date": "2024-10-04", "step": "tower", "why": "x"}]
        self.assertEqual([c["bare"] for c in self.cards(sheet(rows))], [False, True, True, False, False, False, True])

    def test_no_sheet(self):
        doc = self.doc()
        self.assertEqual(doc["props"], {"account": "Main account", "command": "python -m tools.today sheet --acct acct1", "refresh": None, "seconds": 30, "notes": [], "sheet": None})

    def test_the_line_of_the_roster_refresh(self):
        self.write(sheet())
        for got, want in (({"state": "running"}, (True, None, "Updating your heroes from your latest login. This page updates by itself.")),
                          ({"state": "failed", "error": "a <b> & 'c'"}, (False, "a <b> & 'c'", "Your heroes could not be updated from your latest login."))):
            self.app.refresher = NS(status=lambda *a, got=got: got)
            self.assertEqual(tuple(self.doc()["props"]["refresh"].values()), want)

    def test_a_time_that_no_calendar_has_is_not_in_it(self):
        for key, name in (("newest_login", "login"), ("next_daily", "time of the next reset")):
            for at in (-10 ** 30, 10 ** 30):
                got = self.props(sheet(**{key: at}))
                self.assertEqual((got["reset"], got["reasons"][-1]["text"]), (DAY0 + DAY, f"This could not be read: {name}."))


PLAY, RESETS = ("days", "counts"), ("claims", "reset")  # the keys of a part


class Nothing(Fx):
    def refused(self, want, doc=None):
        got = self.doc(doc)["props"]
        self.assertIsNone(got["sheet"])
        self.assertIn("python -m tools.today sheet --acct", got["command"])
        self.assertRegex(self.err, r"\Aweb: no day sheet: [^\n]+\n\Z")
        self.assertIn(want, self.err)

    def test_no_file_another_accounts_or_a_bad_one(self):
        self.refused("no sheet file")
        self.refused("another account's sheet", sheet(account="other"))
        for version in (today.VERSION + 1, 0, None, "x"):
            self.refused("not a sheet of version 2 or older", sheet(version=version))
        with mock.patch.object(today, "reasons", mock.Mock(side_effect=KeyError("x"))):  # what no guard of a part catches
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

    def test_a_sheet_without_today_shows_its_last_day_below_a_reason(self):
        self.teams()
        self.app.modes_now = NOW + 3 * DAY
        got = self.props(sheet([realm(), tower(), realm("2024-10-05", attempts={"left": 7, "max": 10, "state": "seen"})]))
        self.assertEqual((self.err, got["details"]["login"]), ("", "2024-10-04 02:00 UTC"))
        self.assertEqual(got["reasons"], [{"about": "old", "text": "Today's targets are not known yet. These are from 5 Oct, "
                                                                  "so bosses, floors and counts may have changed."}])  # no word on the reset
        day, = got["days"]  # and no Tomorrow
        self.assertEqual((day["day"], day["date"], [c["mode"] for c in day["cards"]]), ("plan", "2024-10-05", ["dream-realm"]))
        self.assertEqual(day["cards"][0]["battles"][0]["teams"][0]["href"], "/modes/acct1/realm-a")
        self.assertIsNone(day["cards"][0]["attempts"])  # their reset has passed
        self.app.modes_now = NOW - 3 * DAY  # every day of it is still to come
        got = self.props(sheet())["days"][0]
        self.assertEqual((got["day"], got["date"]), ("plan", "2024-10-04"))

    def test_a_sheet_without_any_day(self):
        got = self.props(sheet([]))
        self.assertEqual((self.err, got["days"], got["counts"]), ("", [], []))
        self.assertEqual(got["reasons"], [{"about": "old", "text": "Today's targets are not known yet."}])

    def test_rows_that_cannot_be_drawn_are_counted_and_the_others_stand(self):
        bad = [{"mode": "dura", "date": "2024-10-04"}, realm("someday"), {"mode": "arena", "date": "2024-10-04"}, 7, {**week(), "week": None, "weeks": {}}]
        del bad[4]["week"]  # joined, but its card has no title
        for now, stale in ((NOW + 3 * DAY, ["old", "rows"]), (NOW, ["rows"])):
            self.app.modes_now = now
            for rows, said in ((bad[:1], "1 target"), (bad[1:2], "1 target"), (bad[2:4], "2 targets"), (bad[4:], "1 target"),
                               (bad, "5 targets")):
                with self.subTest((stale, rows)):
                    got = self.props(sheet([realm(), *rows]))
                    self.assertEqual([x["about"] for x in got["reasons"]], stale)
                    self.assertEqual(got["reasons"][-1]["text"], f"{said} could not be shown.")
                    self.assertEqual([c["mode"] for c in got["days"][0]["cards"]], ["dream-realm"])
                    self.assertEqual(self.err, f"web: {len(rows)} of {len(rows) + 1} rows of the day sheet cannot be drawn\n")
        self.assertEqual(self.props(sheet(bad[4:]))["days"][0]["said"], "This part could not be shown.")

    def broken(self, doc, key, name, what):
        """The document of `doc` is the good sheet's but for the reasons, the Details and the part `key`, which is None."""
        good, got = self.props(sheet(counters=[counter("boxes", 2)])), self.props(doc)
        self.assertRegex(self.err, rf"\Aweb: the {what} of the day sheet cannot be drawn \(\w+\)\n\Z")
        self.assertEqual(got["reasons"], [{"about": "part", "text": f"This could not be read: {name}."}])
        self.assertIsNone(got[key])
        same = set(good) - {key, "reasons", "details", "freshness"}
        self.assertEqual({k: got[k] for k in same}, {k: good[k] for k in same})

    def test_broken_events_leave_the_other_parts(self):
        for events in (None, [], {"read": True}, {"read": True, "days": 7, "rows": [{}]},
                       {"read": True, "days": 7, "rows": [{"kind": "other", "type": "T", "id": 1, "time": NOW}]}):  # Details alone reads its text
            with self.subTest(events):
                self.broken(sheet(counters=[counter("boxes", 2)], events=events), "ends", "events", "events")

    def test_broken_counters_leave_the_other_parts(self):
        for counters in (None, {"a": 1}, [{}], [counter("boxes", 2), counter("gifts", 2, max=None)], [counter("gifts", "x")]):
            with self.subTest(counters):
                self.broken(sheet(counters=counters), "claims", "counts left to claim", "counters")
        self.assertEqual(self.props(sheet(counters=None, events=None))["reasons"][0]["text"], "This could not be read: events, counts left to claim.")

    def test_a_broken_reset_time_is_midnight_utc_and_named(self):
        good = self.props(sheet())
        for at in ("x", [], 1.5):
            with self.subTest(at):
                got = self.props(sheet(next_daily=at))
                self.assertEqual((self.err, got["reasons"]), ("", [{"about": "part", "text": "This could not be read: time of the next reset."}]))
                self.assertEqual({**got, "reasons": [], "freshness": good["freshness"]}, good)
        self.assertEqual(good["reset"], NOW + 14 * HOUR)

    def test_a_wrong_type_under_any_key_never_hides_the_page(self):
        good = self.props(sheet())
        shown = {"rows": ("list of battles", PLAY), "newest_login": ("login", PLAY), "counters": ("counts left to claim", RESETS),
                 "events": ("events", ("ends",)), "next_daily": ("time of the next reset", ()),
                 "roster": ("changes of the roster", ())}
        for key in sheet():
            if key in ("version", "account"):
                continue  # not a sheet, or not this account's: `test_no_file_another_accounts_or_a_bad_one`
            for value in ("x", None, [7], {"a": 1}, 1.5, -10 ** 30, 10 ** 30):
                with self.subTest(key=key, value=value):
                    got = self.props({**sheet(), key: value})
                    name, parts = shown.get(key, ("", ()))
                    same = set(good) - {*parts, "reasons", "details", "freshness"}
                    self.assertEqual({k: got[k] for k in same}, {k: good[k] for k in same})
                    if value == "x" and name:
                        self.assertIn(f"This could not be read: {name}.", [x["text"] for x in got["reasons"]])
                    if not name:
                        self.assertEqual(got["reasons"], [])

    def test_no_count_of_an_old_sheet_is_exact(self):
        doc = sheet(counters=[counter("boxes", 2, kind="weekly", reset=DAY0 + 6 * DAY)])
        self.assertEqual(self.props(doc)["claims"], [{"text": "Boxes (this week)", "count": {"left": 2, "max": 5, "said": "exact"}, "unsure": False}])
        self.app.modes_now = NOW + 3 * DAY
        self.assertEqual(self.props(doc)["claims"][0]["count"]["said"], "at most")

    def test_a_newer_login_than_the_sheets_is_a_reason_and_no_count_is_exact(self):
        doc = sheet(counters=[counter("boxes", 2)])

        def said(props):
            return props["days"][0]["cards"][1]["attempts"], props["claims"][0]["count"]["said"]
        fresh = self.props(doc)
        self.assertEqual((fresh["reasons"], said(fresh)), ([], ({"left": 7, "max": 10, "said": "exact"}, "exact")))
        self.newest(LOGIN + HOUR)
        got = self.props(doc)
        self.assertEqual(got["reasons"], [{"about": "login", "text": "You have logged in since the targets were made (4 Oct), so bosses, floors and "
                                                                    "counts may have changed."}])
        self.assertEqual(said(got), ({"left": 7, "max": 10, "said": "at most"}, "at most"))
        self.newest(LOGIN)
        with mock.patch.object(today.upgrades, "_roster_login", lambda app, name: (LOGIN + HOUR) * 1000):  # before the cache is rebuilt
            self.assertEqual(self.about(doc), ["login"])
        self.newest(LOGIN, "other")
        self.assertIn("Your newest login is not known", self.props(doc)["reasons"][0]["text"])

    def test_every_reason_is_named(self):
        self.newest(DAY0 + 2 * HOUR)
        self.assertEqual(self.about(sheet([realm(), {"mode": "dura", "date": "2024-10-04"}], newest_login=DAY0 - HOUR)), ["reset", "login", "rows"])


class Page(Fx):
    def test_the_parts_in_order_and_the_route(self):
        self.write(sheet())
        status, head, body = self.get("/today")
        self.assertEqual((status, head["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertEqual(re.findall(r'class="part(?: details)?" id="(\w+)"', body), ["play", "tomorrow", "ends", "resets", "upgrade", "details"])
        for ident in re.findall('href="#(\\w+)"', body):  # a jump link never leads nowhere
            self.assertIn(f'id="{ident}"', body)
        self.assertEqual(nav_links(self.get("/modes")[2])["Today"], "/today")
        self.assertIn('data-refresh="30"', body)

    def test_head_and_get_only(self):
        self.write(sheet())
        self.assertEqual(self.get("/today", "HEAD")[0], 200)
        for method in ("POST", "PUT", "DELETE"):
            self.assertIn(self.get("/today", method)[0], (404, 405), method)

    def test_a_card_per_mode_with_its_best_team(self):
        self.teams()
        dura, realm_, hunt_ = self.cards(sheet())
        self.assertEqual((self.err, [c["mode"] for c in (realm_, dura, hunt_)]), ("", ["dream-realm", "dura", "dream-hunt"]))
        self.assertEqual([c["title"] for c in (realm_, dura, hunt_)], ["Dream Realm: Test Harvester, Endless", "Dura's Trials: Test Treasure, floors 33 to 35",
                                                                       "Dream Hunt: week 3 of 9"])
        self.assertEqual(realm_["attempts"], {"left": 7, "max": 10, "said": "exact"})
        team, = realm_["battles"][0]["teams"]
        self.assertEqual((team["kind"], team["href"], len(team["fields"]), team["fields"][0]["title"]), ("best", "/modes/acct1/realm-a", 1, None))
        self.assertIn("300 billion damage", team["text"])
        self.assertEqual([(h["id"], h["name"], h["face"]) for h in team["fields"][0]["heroes"]][0], (HERO_A, "Heroa", None))
        run, = dura["tower"]["rows"]  # two floors with one team
        self.assertEqual((run["title"], run["text"], run["floors"], len(run["teams"])),
                         ("Test Treasure, floors 33 to 34", "one team, 3 of 3 test battles on every floor", 2, 1))
        self.assertEqual(dura["tower"]["lacking"], [{"floors": "Floor 35", "text": "No saved team yet.", "unusable": []}])
        team, = hunt_["battles"][0]["teams"]
        self.assertIn("4 of 5 bosses beaten", team["text"])
        self.assertEqual((len(team["fields"]), team["fields"][2]["title"]), (5, "Field 3: Gamma Shroom"))
        for link in ("/modes/acct1/realm-a", "/modes/acct1/hunt-a", run["href"]):
            self.assertEqual(self.get(link)[0], 200)

    def battle(self, doc=None):
        return self.card(doc)["battles"][0]

    def test_no_saved_team(self):
        a, b = self.cards(sheet([realm(), week()]))
        self.assertEqual([(c["battles"][0]["none"], c["battles"][0]["teams"]) for c in (a, b)], [("No saved team yet.", [])] * 2)
        self.assertEqual(b["battles"][0]["bosses"][:2], ["Alpha Maw", "Beta Veil"])

        def shown(doc=None):
            got = self.battle(doc)
            return got["none"], [(t["kind"], t["href"]) for t in got["teams"]]
        self.put(ACCT, "other.json", lineup("dream-realm", 4001, 9e11, std=STD + 1))
        none, teams = shown(sheet([realm()]))
        self.assertIn("tested at another one", none)
        self.assertEqual(teams, [("other-strength", "/modes/acct1/other")])  # shown, and not as the best team
        self.assertIn("saved at another standard level only (1): other.json", self.props()["details"]["rows"][0]["team"])
        self.put(ACCT, "h.json", hunt(group=1, std=HUNT_STD + 1, kills=0))
        self.assertEqual(shown(sheet([week()]))[1], [])  # a try without a kill is no team
        self.put(ACCT, "h2.json", hunt(group=1, std=HUNT_STD + 2))
        self.assertEqual(shown()[1], [("other-strength", "/modes/acct1/h2")])
        self.assertIn(": h2.json", self.props()["details"]["rows"][0]["team"])
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        roster_file(self.root, ACCT, [HERO_A], {HERO_B: 1})
        none, teams = shown(sheet([realm()]))
        self.assertIn("a hired hero whose hire has run out", none)
        self.assertEqual(teams, [("unusable", "/modes/acct1/a")])

    def test_a_refilled_count_is_not_told_as_exact(self):
        rows = [realm(attempts={"left": 10, "max": 10, "state": "refilled"})]
        got = self.props(sheet(rows, counters=[counter("gifts", 5, state="refilled"), counter("boxes", 2, state="at most")]))
        self.assertEqual(got["days"][0]["cards"][0]["attempts"], {"left": 10, "max": 10, "said": "up to"})
        self.assertEqual([(c["text"], c["count"]["left"], c["count"]["said"]) for c in got["claims"]], [("Gifts", 5, "up to"), ("Boxes", 2, "at most")])

    def test_a_target_without_an_attempt_left_is_done(self):
        """Whatever its team, and only on the sheet's word: DESIGN.md, "When a target is Done"."""
        lacking = {"mode": "dream-realm", "date": "2024-10-04", "step": "panel", "why": "x"}
        for row in (realm(), lacking, week()):
            for state, left, ready in (("seen", 0, 1), ("at most", 0, 1), ("refilled", 0, 0), ("seen", 1, 0), ("seen", None, 0), ("seen", False, 0)):
                with self.subTest(row=row, state=state, left=left):
                    got = {**row, "state": today.MISSING, "attempts": {"left": left, "max": 10, "state": state}}
                    self.assertEqual(today.tally([got])[:2], (ready, 1))
        for attempts in (None, 5, {}):
            self.assertEqual(today.tally([{**realm(), "state": today.MISSING, "attempts": attempts}])[0], 0)
        spent = {**realm(), "state": today.MISSING, "attempts": {"left": 0, "max": 10, "state": "seen"}}
        self.assertEqual(today.tally([spent], False)[0], 0)  # their reset has passed
        self.assertEqual(today.tally([{**spent, "state": None}])[:2], (0, 0))  # a closed mode is no target
        doc = sheet([realm(attempts=spent["attempts"]), week()])
        got = self.props(doc)
        self.assertEqual(got["counts"][0], {"day": "today", "date": "2024-10-04", "ready": 1, "open": 2, "rest": [
            {"state": "missing", "targets": ["Dream Hunt: week 3 of 9"]}]})
        self.assertEqual([(c["state"], c["attempts"] and c["attempts"]["left"]) for c in got["days"][0]["cards"]], [("done", 0), ("missing", None)])
        self.app.modes_now = NOW + DAY
        self.assertEqual(self.count()[:2], (0, 2))
        self.assertEqual(self.cards()[0]["state"], "missing")

    def test_a_target_read_before_the_login_or_the_last_reset_says_when(self):
        old = DAY0 - 6 * DAY + HOUR
        got = self.cards(sheet([realm(source_ms=old * 1000), tower(source_ms=old * 1000), week()]))
        self.assertEqual([c["read"] for c in got], [{"what": "Your progress", "at": old}, {"what": "This boss", "at": old}, None])
        self.assertEqual(self.card(sheet([realm(source_ms=(LOGIN - 60) * 1000)]))["read"]["at"], LOGIN - 60)
        self.assertEqual({c["read"] for c in self.cards(sheet())}, {None})

    def test_what_the_reasons_say_the_cards_do_not_repeat(self):
        self.app.modes_now = NOW + DAY  # the login is of the day before
        rows = [realm("2024-10-05"), tower("2024-10-05"), week("2024-10-05")]
        got = self.props(sheet(rows))
        self.assertIn("before the last daily reset", got["reasons"][0]["text"])
        self.assertEqual({c["read"] for c in got["days"][0]["cards"]}, {None})
        rows[0]["source_ms"] -= 3 * DAY * 1000  # older than that login: no reason says this
        self.assertEqual([c["read"] is None for c in self.cards(sheet(rows))], [True, False, True])

    def test_dream_hunts_week_never_says_it_may_have_changed(self):
        self.assertIsNone(self.card(sheet([week(source_ms=(LOGIN - 9 * DAY) * 1000)]))["read"])

    def test_a_dream_hunt_team_without_a_kill_is_only_in_details(self):
        self.put(ACCT, "h.json", hunt(group=1, std=HUNT_STD, kills=0))
        got = self.battle(sheet([week()]))
        self.assertEqual((got["none"], got["teams"]), ("No team with a kill yet.", []))
        self.assertIn("no team with a kill yet (closest try: 0 of 5 bosses beaten", self.props()["details"]["rows"][0]["team"])

    def test_the_next_floor_shows_its_heroes_once_alone_or_in_a_run(self):
        self.put(ACCT, "a.json", lineup("dura", 4132, 8e9, start=START))
        row, = self.card(sheet([tower(floors=((33, 4132), (34, 4133)))]))["tower"]["rows"]
        self.assertEqual((row["title"], row["label"], len(row["teams"])), ("Dura's Trials: Test Treasure, floor 33", "Floor 33", 1))
        self.put(ACCT, "b.json", lineup("dura", 4133, 8e9, start=START))  # a run of floors has them in its row
        row, = self.card()["tower"]["rows"]
        self.assertEqual((row["label"], len(row["teams"])), ("Floors 33 to 34", 1))

    def test_a_hire_that_ends_today_is_no_team_for_tomorrow(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        self.put(ACCT, "b.json", lineup("dream-realm", 4002, 9e11, std=STD))
        roster_file(self.root, ACCT, [HERO_A], {HERO_B: DAY0 + 20 * HOUR - 30 * DAY})
        now, tomorrow = (d["cards"][0]["battles"][0] for d in self.props(sheet([realm(), realm("2024-10-05", 4002)]))["days"])
        self.assertEqual((now["none"], [t["kind"] for t in now["teams"]], [t["kind"] for t in tomorrow["teams"]]), (None, ["best"], ["unusable"]))
        self.assertIn("a hired hero whose hire has run out", tomorrow["none"])

    def test_a_floor_never_won_has_no_team_and_its_try_is_in_details(self):
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, wins=0))
        got = self.props(sheet([tower(floors=((33, 4132),))]))
        text = self.plain(got)
        self.assertEqual(got["days"][0]["cards"][0]["tower"]["lacking"], [{"floors": "Floor 33", "text": "No winning team yet.", "unusable": []}])
        self.assertNotIn("won 0 of 3", text)
        self.assertIn("floor 33: no winning team yet (closest try: won 0 of 3 test battles, f)", got["details"]["rows"][0]["team"])
        self.put(ACCT, "g.json", lineup("dura", 4132, 8e9, wins=2))
        self.assertEqual(self.card()["tower"]["rows"][0]["text"], "won 2 of 3 test battles")

    def test_a_roster_that_was_not_read_is_said(self):
        self.assertIsNone(self.props(sheet([realm()]))["freshness"]["warn"])
        (self.root / "state" / f"roster-{ACCT}.json").unlink()
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        got = self.props()
        self.assertEqual((got["freshness"]["warn"], got["days"][0]["cards"][0]["battles"][0]["teams"][0]["kind"]),
                         ("Your roster has not been read, so your teams are not fully checked against it.", "best"))
        self.assertRegex(got["freshness"]["rows"][-1]["text"], "Your roster has not been read yet, so heroes are not checked|hired heroes are not checked")

    def test_a_result_saved_between_two_requests_shows(self):
        self.assertEqual(self.battle(sheet([realm()]))["none"], "No saved team yet.")
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD))
        self.assertIn("300 billion damage", self.battle()["teams"][0]["text"])

    def test_a_start_team_links_to_itself(self):
        doc = hunt(group=1, std=HUNT_STD, kills=2)
        doc["start"] = {"teams": [{"artifact": 8002, "heroes": [HERO_B], "squares": [7]}] * 5,
                        "best_of": {"kills": 5, "cost_ms": 90000, "seed": 11}, "scores": []}
        self.put(ACCT, "s.json", doc)
        self.assertEqual(self.battle(sheet([week()]))["teams"][0]["href"], "/modes/acct1/s?team=start")

    def test_no_open_floor(self):
        for unlock in ("2024-10-06", None):
            got = self.card(sheet([tower(floors=(), next_unlock=unlock)]))
            self.assertEqual((got["tower"]["open"], got["tower"]["sweep"], got["tower"]["next_unlock"], got["state"]), (False, None, unlock, "done"))

    def test_floors_to_sweep_have_no_team_line(self):
        doc = sheet([tower(sweep=[33, 34], floors=((35, 4134),)), tower("2024-10-05", sweep=[36, 36], floors=())])
        now, tomorrow = (d["cards"][0]["tower"] for d in self.props(doc)["days"])
        self.assertEqual((now["sweep"], [x["floors"] for x in now["lacking"]]), ([33, 34], ["Floor 35"]))
        self.assertEqual((tomorrow["sweep"], tomorrow["open"], tomorrow["lacking"]), ([36, 36], False, []))
        for row in (tower(sweep=None), tower()):  # a sheet written before this has no `sweep`
            self.assertIsNone(self.card(sheet([row]))["tower"]["sweep"])

    def test_a_row_that_is_not_resolved_says_why_in_words(self):
        why = {"mode": "dream-realm", "date": "2024-10-04"}
        for step, want in (("panel", "do not hold this mode's screen yet"), ("calendar", "does not hold this day"),
                           ("season", "when the season began"), ("standard", "does not show the strength"),
                           ("other", "could not be worked out")):
            got = self.props(sheet([{**why, "step": step, "why": "give --boss-group 123"}]))
            card, = got["days"][0]["cards"]
            self.assertIn(want, card["why"], step)
            self.assertEqual((card["state"], card["battles"]), ("unresolved", []))
            self.assertNotIn("--boss-group", self.plain(got))
            self.assertIn("give --boss-group 123", got["details"]["rows"][0]["ids"])

    def test_a_closed_mode_has_no_card(self):
        closed = {"mode": "dream-hunt", "date": "2024-10-04", "step": "closed", "why": "x", "closed": True}
        self.assertEqual([c["mode"] for c in self.cards(sheet([realm(), closed]))], ["dream-realm"])
        got = self.props(sheet([closed]))["days"][0]
        self.assertEqual((got["cards"], got["said"]), ([], "None of these modes is open."))

    def test_the_assumed_cycle_is_said(self):
        self.assertEqual([self.card(sheet([realm(note=note)]))["assumed"] for note in ("ASSUMED: cycle", "")], [["calendar"], []])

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
        tower_, boss = self.cards(sheet([self.legend(), realm()]))
        self.assertEqual((self.err, tower_["title"], tower_["standing"]), ("", "Legend Trial: Test Tower of Dawn, floors 60 to 61", None))
        self.assertEqual(tower_["progress"], {"what": "floor", "done": 59, "source": "login", "at": LOGIN,
                                              "command": "python -m tools.today at --acct acct1 legend-1=FLOOR"})
        self.assertEqual(self.count(), (0, 2, {"missing": [tower_["title"], boss["title"]]}))

        def standing():
            return self.cards()[0]["standing"]
        login = (LOGIN + 9) * 1000
        self.put(ACCT, "a.json", lineup("legend-trial", 4259, 8e9, login=login, start=START))
        self.assertEqual(standing(), "Ready teams for floor 60. Floor 61 has no ready team yet: the tests ended before it.")
        self.assertEqual({k: len(v) for k, v in self.count()[2].items()}, {"unfinished": 1, "missing": 1})
        self.put(ACCT, "b.json", lineup("legend-trial", 4260, 8e9, wins=2, login=(LOGIN - 9) * 1000))
        self.assertIn("Floor 61 has no ready team: closest try won 2 of 3 test battles, before your last login.", standing())
        self.put(ACCT, "b.json", lineup("legend-trial", 4260, 8e9, wins=2, login=login))
        self.assertIn("closest try won 2 of 3 test battles. It was not a full round of tests.", standing())
        self.put(ACCT, "b.json", in_full(lineup("legend-trial", 4260, 8e9, wins=2, login=login)))
        self.assertIn("Floor 61 has no ready team: a full round of tests found none (closest try won 2 of 3 test battles).", standing())
        self.assertEqual(self.count(), (0, 2, {"blocked": [tower_["title"]], "missing": [boss["title"]]}))
        self.put(ACCT, "b.json", lineup("legend-trial", 4260, 8e9, login=login, start=START))
        got = self.cards()[0]
        self.assertEqual((got["standing"], got["state"]), ("A ready team for every open floor.", "ready"))
        self.assertEqual([x["text"] for x in got["tower"]["rows"]], ["one team, 3 of 3 test battles on every floor"])
        self.plain(self.props())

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
        got = self.card(sheet([row]))
        self.assertEqual((got["title"], got["closes"], got["standing"]),
                         ("Stellar Ascent: raid 9, phase 3, floors 1 to 3", DAY0 + DAY, None))
        self.assertEqual(got["progress"], {"what": "floor", "done": None, "source": None, "at": None,  # nobody said it
                                           "command": "python -m tools.today at --acct acct1 ascent-9-3=FLOOR"})
        self.assertEqual((got["tower"]["rows"], got["tower"]["uncompared"], got["read"]), ([], False, None))  # the file is of another day
        self.ascent_file(1)
        self.ascent_file(2)
        self.put(ACCT, "stellar-ascent-2024-10-04-p3-f03.json", '{"inputs"')
        got = self.props()
        card, = got["days"][0]["cards"]
        self.assertEqual((self.err, card["state"], card["tower"]["uncompared"]), ("", "blocked", True))
        self.assertIn("Floor 2 is the highest with a team that won every test, and beating it also clears the floors below it. Ready teams for floors 1 to 2. Floor 3 has no ready team: no team of yours can do damage here", card["standing"])
        self.assertIn("Stellar Ascent: raid 9, phase 3, floor 2", [x["title"] for x in card["tower"]["rows"]])
        self.assertEqual(got["details"]["unread"], ["stellar-ascent-2024-10-04-p3-f03.json"])
        self.plain(got)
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
        got = self.props(sheet(others={"rows": rows, "quiet": 4}))
        self.assertEqual((self.err, got["others"]["quiet"]), ("", 4))
        self.assertEqual([(x["name"], x["opens"], x["closes"]) for x in got["others"]["rows"]], [
            ("Test Maze", None, DAY0 + 3 * DAY), ("An event", None, DAY0 + 4 * DAY), ("Arena" + XSS, None, None), ("Far", None, None),
            ("Night Maze", NOW + 3600, None), ("Begun Maze", None, None)])
        said = [x["text"] for x in got["others"]["rows"]]
        self.assertEqual((said[0], said[1], said[4], said[5]), ("No simulation yet.", "A new event that has not been read yet, so no simulation.",
                                                                "It gets a card here when the targets are made again.", "No card for it yet."))
        self.assertIn("no team can be tested ahead of them", said[2])
        self.plain(got["others"])
        self.assertIsNone(self.props(sheet())["others"])  # a sheet of an older version
        for bad in (5, {"rows": [{}], "quiet": 0}):
            got = self.props(sheet(others=bad))
            self.assertEqual((got["others"], got["reasons"][0]["text"], len(got["days"][0]["cards"])), (None, "This could not be read: list of other modes.", 3))

    def test_a_stage_line(self):
        row = {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": 7, "line": 2, "kind": "AFK", "first": 501, "done": 2, "cap": 40,
               "source": "login", "source_ms": LOGIN * 1000}
        entries = []

        def tested(n, wins, login=LOGIN * 1000):
            doc = lineup("x", 500 + n, 5e9, wins=wins, login=login)
            entries.append({"file": f"{n}.json", "stage": 500 + n, "inputs": doc["inputs"], "doc": doc["stages"][str(500 + n)]})
        self.app.site.saved = lambda stages: [x for x in entries if x["stage"] in stages]
        got = self.card(sheet([row]))
        self.assertEqual((got["title"], got["progress"]), ("AFK stages, stage 3", {
            "what": "stage", "done": 2, "source": "login", "at": LOGIN, "command": "python -m tools.today at --acct acct1 line-2=STAGE"}))
        self.assertEqual((got["bare"], got["line"]["reach"]), (True, "Stage 3: not tested yet."))
        tested(3, 2)
        tested(4, 3)
        tested(5, 0)
        got = self.card()
        line = got["line"]
        self.assertEqual((self.err, got["bare"], line["href"], line["passed"]), ("", False, "/line/2", False))
        self.assertEqual(line["reach"], "Your teams reach stage 4 without a gap. Stage 5: no winning team found yet.")
        self.assertEqual({k: v for k, v in line["team"].items() if k != "heroes"}, {
            "stage": 3, "counts": True, "href": "/stage/503", "text": "won 2 of 3 test battles, so not ready yet"})
        self.assertEqual([tuple(x.values()) for x in line["next"]], [
            ("3", 1, "won 2 of 3 test battles, so not ready yet"), ("4", 1, "won 3 of 3 test battles"), ("5", 1, "no winning team found yet"),
            ("6 to 12", 7, "not tested yet")])
        self.assertEqual(self.count(), (0, 1, {"unfinished": ["AFK stages, stage 3"]}))
        self.plain(self.props())

        def told():
            return [(x["stages"], x["text"]) for x in self.card()["line"]["next"]]
        for x in entries:
            x["inputs"]["account"]["login_ms"] -= 9
        self.assertIn("won 3 of 3 test battles, from your login of", dict(told())["4"])
        tested(4, 0)
        self.assertIn("won 3 of 3 test battles; the tests with your newest login found no winning team, from your login of", dict(told())["4"])
        entries.clear()
        for n in range(3, 20):
            tested(n, 3, LOGIN * 1000 - 5)
        self.assertEqual(self.card()["line"]["reach"], "Your teams reach stage 19 without a gap. Stage 20: not tested yet.")
        self.assertIn("won 3 of 3 test battles, from your login of", dict(told())["3 to 12"])
        got = self.card(sheet([{**row, "done": 40}]))
        self.assertEqual((got["line"], got["state"], got["bare"]), ({"href": "/line/2", "passed": True, "reach": None, "team": None, "next": []}, "done", False))
        lacking = {"mode": "stage-line", "date": "2024-10-04", "kind": "AFK", "step": "line", "why": "x"}
        got = self.card(sheet([lacking]))
        self.assertEqual((got["title"], got["why"][:35]), ("AFK stages", "Your login does not list these stag"))

    def test_primal_lord(self):
        row = {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "group": 8022, "schedule": 700, "closes": DAY0 + 2 * DAY,
               "source_ms": LOGIN * 1000, "attempts": {"left": 2, "max": 3, "state": "seen"}}
        got = self.card(sheet([row]))
        self.assertEqual((got["title"], got["attempts"], got["closes"], got["assumed"], got["battles"][0]["none"]),
                         ("Primal Lord: Alpha Maw", {"left": 2, "max": 3, "said": "exact"}, DAY0 + 2 * DAY, ["closes"], "No saved team yet."))
        self.assertEqual(self.count(), (0, 1, {"missing": ["Primal Lord: Alpha Maw"]}))
        self.put(ACCT, "old.json", {**lord(best=9e11, boss=22, share=0.6), "login_ms": LOGIN * 1000 - 1, "stop": "local optimum"})
        self.put(ACCT, "other.json", lord(best=95e10, boss=23))
        team, = self.battle()["teams"]
        self.assertIn("900 billion damage as the typical best of 3 tries", team["text"])
        self.assertIn("with the boss at 60% of its health", team["text"])
        self.assertIn("from your login of", team["aged"])
        self.assertEqual(list(self.count()[2]), ["stale"])
        self.put(ACCT, "new.json", {**lord(best=4e11, boss=22, share=0.4), "login_ms": LOGIN * 1000, "stop": "budget"})
        team, = self.battle()["teams"]
        self.assertIn("400 billion damage", team["text"])  # of the newest login, though the older one made more
        self.assertEqual((self.err, list(self.count()[2])), ("", ["unfinished"]))
        self.plain(self.props())
        self.put(ACCT, "new.json", {**lord(best=4e11, boss=22, share=0.4), "login_ms": LOGIN * 1000, "stop": "local optimum"})
        self.assertEqual(self.count(), (1, 1, {}))
        self.assertEqual(self.card(sheet([{**row, "boss_unit": None}]))["title"], f"Primal Lord: {modes_pages.UNKNOWN}")

    def test_a_stated_floor_and_a_tower_at_its_cap(self):
        (self.today / f"{ACCT}-progress.json").write_text(json.dumps({"version": 1, "units": {"legend-1": {"ms": NOW * 1000, "floor": 60, "season": 7}}}))
        got = self.card(sheet([self.legend()]))
        self.assertEqual((got["title"], got["progress"]["done"], got["progress"]["source"], got["progress"]["at"]),
                         ("Legend Trial: Test Tower of Dawn, floor 61", 60, "stated", NOW))
        (self.today / f"{ACCT}-progress.json").write_text("{")
        got = self.props()
        self.assertEqual(got["days"][0]["cards"][0]["title"], "Legend Trial: Test Tower of Dawn, floors 60 to 61")
        self.assertIn("the file of stated floors cannot be read", got["details"]["stated"])
        got = self.card(sheet([self.legend(floors=())]))
        self.assertEqual((got["title"], got["tower"]["open"]), ("Legend Trial: Test Tower of Dawn", False))

    def test_the_boss_level_after_the_kill(self):
        self.teams()
        got = self.card(sheet([realm(boss=4002, next={"boss": 4001, "std_level": STD, "level": 6})]))
        now, after = got["battles"]
        self.assertEqual((got["title"], got["state"], now["boss"], now["none"]), ("Dream Realm: Test Harvester, level 5", "missing", None, "No saved team yet."))
        self.assertEqual((after["boss"], after["state"], [t["kind"] for t in after["teams"]]), ("Test Harvester, Endless", "unfinished", ["best"]))

    def test_where_the_search_of_a_level_starts(self):
        """`tools.starts write` names its files by their kind; a level with one from a shared lineup needs no word."""
        doc = sheet([realm(boss=4002, level=1, next={"boss": 4001, "std_level": STD, "level": 2})])
        example, strongest = today.START["example"], today.START["strongest"]
        folder = self.root / ACCT / "starts-2024-10-04"
        def said():
            got = [b["start"] for b in self.card(doc)["battles"]]
            self.assertEqual(self.err, "")
            return [x for x in got if x]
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
        self.assertEqual([b["start"] for b in self.card()["battles"]], [example, None])
        real = Path.iterdir
        with mock.patch.object(Path, "iterdir", lambda p: (_ for _ in ()).throw(PermissionError()) if p == folder else real(p)):
            self.assertEqual(said(), [])  # it cannot be read

    def test_a_boss_team_from_before_the_login_is_shown_with_a_note(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        team, = self.battle(sheet([realm()]))["teams"]
        self.assertEqual((team["kind"], team["aged"]), ("best", "from your login of 4 Oct, not tested again since; it may still win"))
        self.put(ACCT, "b.json", lineup("dream-realm", 4001, 1e11, std=STD, login=(LOGIN + 9) * 1000, slots=(2, 7, 8)))
        old, new = self.battle()["teams"]
        self.assertEqual((old["aged"], new["kind"], new["aged"], new["limit"]), (team["aged"], "newest-login", None, False))
        self.assertIn("33.3 billion damage", new["text"])

    def test_a_file_that_names_no_login_says_so(self):
        self.put(ACCT, "a.json", {"boss": 4001, "std_level": STD, "battles": 5, "seeds": [1], "damage": [3e11], "stop": "budget",
                                  "teams": [{"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}]})
        self.assertIn("from a file that does not name its login, not tested again since; it may still win", self.battle(sheet([realm()]))["teams"][0]["aged"])

    def test_a_search_that_ended_on_its_limit(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN + 9) * 1000))
        got = self.battle(sheet([realm()]))
        self.assertEqual((got["state"], got["teams"][0]["limit"], list(self.count()[2])), ("unfinished", True, ["unfinished"]))

    def test_a_team_that_cannot_be_played_is_no_blocker(self):
        self.put(ACCT, "a.json", in_full(lineup("legend-trial", 4259, 8e9, login=(LOGIN + 9) * 1000)))
        roster_file(self.root, ACCT, [HERO_A])
        got = self.card(sheet([self.legend()]))
        self.assertEqual((got["standing"], got["state"]),
                         ("Floor 60 has no ready team that you can play. The saved team has a hero that is not on your roster.", "missing"))

    def test_a_row_of_a_mode_this_page_does_not_know_is_counted(self):
        got = self.props(sheet([{"mode": "moon-walk", "date": "2024-10-04"}, realm()]))
        self.assertEqual((self.err, [c["mode"] for c in got["days"][0]["cards"]]), ("web: 1 of 2 rows of the day sheet cannot be drawn\n", ["dream-realm"]))
        self.assertEqual(got["reasons"], [{"about": "rows", "text": "1 target could not be shown."}])
        rows = [tower(), self.legend(), week(), {**tower(), "mode": "stellar-ascent", "raid": 9, "phase": 2, "unit": "ascent-9-2", "season": 9, "source": ""},
                {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "closes": DAY0 + DAY, "source_ms": 1},
                {"mode": "stage-line", "date": "2024-10-04", "kind": "", "step": "config", "why": "x"}, realm()]
        self.assertEqual(([c["mode"] for c in self.cards(sheet(rows))], self.err), (sorted((r["mode"] for r in rows), key=today.KNOWN.index), ""))  # every mode of `KNOWN` has a card
        self.assertEqual({r["mode"] for r in rows}, set(today.KNOWN))

    def test_what_closed_since_the_sheet_is_not_shown_or_counted(self):
        raid = {**tower(), "mode": "stellar-ascent", "raid": 9, "phase": 2, "unit": "ascent-9-2", "season": 9, "source": ""}
        for closes, shown in ((NOW + 1, 2), (NOW, 1), (0, 2)):
            got = self.props(sheet([realm(), {**raid, "closes": closes}]))
            self.assertEqual((len(got["days"][0]["cards"]), got["counts"][0]["open"], got["reasons"]), (shown, shown, []))

    def test_a_value_of_the_file_that_the_page_uses_itself_is_no_team(self):
        got = self.cards(sheet([realm(), {"mode": "dura", "date": "2024-10-04", "step": "tower", "why": "x", "near": 5, "team": 6}]))
        self.assertEqual((self.err, len(got)), ("", 2))

    def test_the_attempts_of_another_day_are_at_most(self):
        for date, want in (("2024-10-04", "exact"), ("2024-10-03", "at most")):
            self.assertEqual(self.card(sheet([realm(date, attempts={"left": 7, "max": 10, "state": "seen"})]))["attempts"], {"left": 7, "max": 10, "said": want})

    def crystals(self, **squares):
        path = self.root.parent / "web" / modes.STARTS_FILE
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"version": 1, "files": {}, "crystals": {k[1:]: v for k, v in squares.items()}}), encoding="utf-8")

    def test_a_team_on_the_crystals_square_stays_visible_and_never_counts(self):
        self.crystals(g4132=7, g4001=7)
        login = LOGIN * 1000
        self.put(ACCT, "floor.json", in_full(lineup("dura", 4132, 8e9, login=login)))
        self.put(ACCT, "realm.json", lineup("dream-realm", 4001, 9e11, std=STD, login=login))
        said = "The saved team stands on the crystal's square, so its result is wrong. Do not use it; it has to be run again."
        lack, = self.card(sheet([tower(floors=[(33, 4132)])]))["tower"]["lacking"]
        self.assertEqual((lack["text"], [(x["floor"], x["href"]) for x in lack["unusable"]]), (said, [(33, f"/modes/{ACCT}/floor")]))
        self.assertEqual((self.count()[:2], list(self.count()[2])), ((0, 1), ["missing"]))
        got = self.battle(sheet([realm()]))
        self.assertEqual((got["none"], [(t["kind"], t["href"]) for t in got["teams"]]), (said, [("unusable", f"/modes/{ACCT}/realm")]))
        self.assertEqual((self.count()[:2], list(self.count()[2])), ((0, 1), ["missing"]))
        doc = lineup("dura", 4132, 8e9, login=login, placed_=False)  # it names no squares
        self.put(ACCT, "floor.json", doc)
        self.assertEqual(self.card(sheet([tower(floors=[(33, 4132)])]))["tower"]["lacking"][0]["text"], "The squares of the saved team are not known, and one square of "
                         "this battle is the crystal's, so its result may be wrong.")
        self.assertEqual(self.count()[:2], (0, 1))
        self.put(ACCT, "good.json", lineup("dura", 4132, 1e9, login=login, slots=(1, 6, 8)))  # another team beside it that may be used
        self.assertEqual(self.count(), (1, 1, {}))

    def test_a_stage_team_that_must_not_be_used(self):
        row = {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": 7, "line": 2, "kind": "AFK", "first": 501, "done": 2, "cap": 3,
               "source": "login", "source_ms": LOGIN * 1000}
        doc = lineup("x", 503, 5e9, login=LOGIN * 1000)
        self.app.site.saved = lambda stages: [{"file": "a.json", "stage": 503, "inputs": doc["inputs"], "doc": doc["stages"]["503"]}]
        self.assertEqual(self.count(sheet([row])), (1, 1, {}))
        self.crystals(g503=7)
        got = self.card()["line"]["team"]
        self.assertEqual((got["counts"], got["stage"]), (False, 3))
        self.assertIn("won 3 of 3 test battles, but not a team to use: the saved team stands on the crystal's square", got["text"])
        self.assertEqual((self.count()[:2], list(self.count()[2]), self.card()["bare"]), ((0, 1), ["missing"], True))
        self.crystals()
        roster_file(self.root, ACCT, [HERO_A], {HERO_B: DAY0 + 20 * HOUR - 30 * DAY})  # the hire ends tonight
        self.assertEqual(self.count(sheet([row, {**row, "date": "2024-10-05"}])), (1, 1, {}))
        self.assertEqual((self.count(day=1)[:2], list(self.count(day=1)[2])), ((0, 1), ["missing"]))
        self.assertIn("not a team to use: the saved team has a hired hero whose hire has run out", self.props()["days"][1]["cards"][0]["line"]["team"]["text"])
        roster_file(self.root, ACCT, [HERO_A])
        self.assertIn("not a team to use: the saved team has a hero that is not on your roster", self.card(sheet([row]))["line"]["team"]["text"])

    def test_many_floors_and_files_draw_in_a_second(self):
        rows = [self.legend(floors=[(n, 4199 + n) for n in range(k, k + 60)], unit=f"legend-{k}") for k in (1, 41, 81, 121)]
        for n in range(300):
            self.put(ACCT, f"f{n}.json", lineup("legend-trial", 4200 + n % 180, 8e9, wins=n % 4))
        self.write(sheet(rows))
        self.page()
        start = time.perf_counter()
        self.assertIn(" ready", self.page()[0])
        self.assertLess(time.perf_counter() - start, 1)

    def test_tomorrow_is_a_day_of_its_own(self):
        now, tomorrow = self.props(sheet())["days"]
        self.assertEqual((now["day"], tomorrow["day"], tomorrow["date"]), ("today", "tomorrow", "2024-10-05"))
        self.assertEqual([(c["title"], c["attempts"]) for c in tomorrow["cards"]], [("Dream Realm: Test Harvester, level 5", None)])
        self.assertEqual(len(self.props(sheet([realm()]))["days"]), 1)

    def test_one_minute_before_and_at_midnight(self):
        self.write(sheet([realm(attempts={"left": 7, "max": 10, "state": "seen"}), realm("2024-10-05", 4002)]))
        for now, title, attempts, about in ((DAY0 + DAY - 60, "Dream Realm: Test Harvester, Endless", 7, []),
                                            (DAY0 + DAY, "Dream Realm: Test Harvester, level 5", None, ["reset"])):
            self.app.modes_now = now
            got = self.props()
            card = got["days"][0]["cards"][0]
            self.assertEqual((card["title"], card["attempts"] and card["attempts"]["left"], [x["about"] for x in got["reasons"]]), (title, attempts, about))
            self.assertEqual(got["reset"], DAY0 + DAY if attempts else DAY0 + 2 * DAY)

    def test_a_login_before_the_last_reset_is_a_reason(self):
        for at in (DAY0 - 1, DAY0):
            self.newest(at)
            self.assertEqual("reset" in self.about(sheet(newest_login=at)), at < DAY0)

    def test_an_unchecked_hunt_team_with_kills_at_another_level_is_not_missed_behind_a_checked_one_without(self):
        none = {"best": {"best_of": {"kills": 0, "cost_ms": 1}}, "seeds": [4]}
        self.put(ACCT, "checked.json", hunt(group=1, std=HUNT_STD + 1, kills=0, val=none))
        self.put(ACCT, "kills.json", hunt(group=1, std=HUNT_STD + 1, kills=4, slots=[2, 7, 8]))
        entries = modes.classify(modes.read_all(self.root, ACCT), None, NOW)
        self.assertEqual([x["source"][0] for x in entries if x["best"]], ["checked.json"])  # why `best` alone misses it
        self.assertEqual([(t["kind"], t["href"]) for t in self.battle(sheet([week()]))["teams"]], [("other-strength", "/modes/acct1/kills")])

    def flags(self, doc=None):
        """(the boss team's `aged`, the notes of the floors, what the tower's card says of its age)."""
        floors, boss = self.cards(doc)
        return boss["battles"][0]["teams"][0]["aged"] is not None, [x["note"] for x in floors["tower"]["rows"]], "not tested again since" in floors["standing"]

    def test_a_result_made_before_the_newest_login_is_flagged(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, login=(LOGIN - 1) * 1000))
        self.assertEqual(self.flags(sheet([realm(), tower()])), (True, ["Made before your last level-up."], True))
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=LOGIN * 1000))
        self.assertEqual(self.flags(), (False, ["Made before your last level-up."], True))

    def test_a_result_of_an_older_login_that_changed_nothing_is_not_flagged(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        self.put(ACCT, "f.json", lineup("dura", 4132, 8e9, login=(LOGIN - 1) * 1000))
        then = {"common": LOGIN * 1000 - 5000, "heroes": {str(h): LOGIN * 1000 - 5000 for h in (HERO_A, HERO_B)}, "artifacts": {"8002": LOGIN * 1000 - 5000}}
        roster = {"key": "0" * 16, "since": then}
        self.assertEqual(self.flags(sheet([realm(), tower()], roster=roster)), (False, [""], False))
        then["heroes"][str(HERO_B)] = LOGIN * 1000
        self.assertEqual(self.flags(sheet([realm(), tower()], roster=roster)), (True, ["Made before your last level-up."], True))

    def test_a_sheet_of_an_older_version_is_drawn_with_a_reason(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=LOGIN * 1000))
        old = sheet([realm()], version=1)
        del old["roster"]
        got = self.props(old)
        self.assertEqual((self.err, [x["about"] for x in got["reasons"]]), ("", ["version"]))
        self.assertIn("made by an older version of this site", got["reasons"][0]["text"])
        self.assertEqual(got["days"], self.props(sheet([realm()]))["days"])

    def test_a_sheet_whose_roster_cannot_be_read_says_so_and_is_drawn(self):
        self.put(ACCT, "a.json", lineup("dream-realm", 4001, 9e11, std=STD, login=(LOGIN - 1) * 1000))
        for bad in (None, {"since": {"common": 1}}):
            got = self.props(sheet([realm()], roster=bad))
            self.assertEqual(got["reasons"], [{"about": "part", "text": "This could not be read: changes of the roster."}])
            self.assertIn("not tested again since", got["days"][0]["cards"][0]["battles"][0]["teams"][0]["aged"])
        self.assertEqual(self.about(sheet([realm()])), [])

    def test_what_ends_soon(self):
        rows = [event("closes: Made-up Raid - part 3 (id 99000005)", DAY0 + 2 * DAY), event("item 55 expires", DAY0 + DAY, "expires"),
                event("the season ends", NOW + 60, "season ends"), event("opens: New (id 5)", DAY0 + DAY, "opens"),
                event("closes: Gone (id 6)", NOW), event("closes: Far (id 7)", NOW + 7 * DAY + 1),
                event("closes: Made-up Fair (id 99000001)", DAY0 + 3 * DAY), event("closes: Made-up Fair (id 99000002)", DAY0 + 3 * DAY),
                event("closes: Made-up Climb - enemy in the pack: 3 of 3 groups (id 99000003)", DAY0 + 4 * DAY),
                event("closes: Made-up Stall - parameter 12 (id 99000004) (condition not evaluated)", DAY0 + 5 * DAY)]
        got = self.props(sheet(events={"read": True, "why": "", "days": 7, "rows": rows}))["ends"]
        self.assertEqual((got["days"], [tuple(x.values()) for x in got["rows"]]), (7, [
            ("The season ends", NOW + 60, 0), ("An item in your bag expires", DAY0 + DAY, 1), ("Made-up Raid, part 3", DAY0 + 2 * DAY, 2),
            ("Made-up Fair", DAY0 + 3 * DAY, 3), ("Made-up Climb", DAY0 + 4 * DAY, 4), ("Made-up Stall", DAY0 + 5 * DAY, 5)]))

        doc = {"events": {"read": True, "days": 7, "rows": rows}}
        self.assertEqual(today.ends(doc, NOW)[:2], [("The season ends", NOW + 60, 0), ("An item in your bag expires", DAY0 + DAY, 1)])
        # a mode without a simulation that closes stands among them, unless an event says it, and up to three weeks ahead
        maze = [{"name": n, "closes": at} for n, at in (("Maze", DAY0 + 20 * DAY), ("Made-up Raid", DAY0 + 2 * DAY), ("Far", DAY0 + 30 * DAY), ("Open", None))]
        self.assertEqual(today.ends(doc, NOW, maze)[2:], [*today.ends(doc, NOW)[2:], ("Maze", DAY0 + 20 * DAY, 20)])
        self.assertEqual(today.ends({"events": {"read": True, "days": 7, "rows": []}}, NOW), [])
        self.assertIsNone(today.ends({"events": {"read": False}}, NOW))

    def test_an_event_without_a_name_is_an_event(self):
        rows = [event("closes: ? (id 1)", DAY0 + DAY), event("closes: ? (id 2)", DAY0 + DAY), event("", DAY0 + 2 * DAY), event("closes: Who? (id 3)", DAY0 + 3 * DAY)]
        got = self.props(sheet(events={"read": True, "why": "", "days": 7, "rows": rows}))["ends"]["rows"]
        self.assertEqual([(x["text"], x["days"]) for x in got], [("An event", 1), ("An event", 2), ("Who?", 3)])

    def test_the_entries_of_one_open_mode_are_one_line(self):
        """One line and one reason a mode; an entry of an earlier phase says nothing when there is one of now."""
        def row(name, why, closes=0, opens=0):
            return {"name": name, "why": why, "closes": closes, "opens": opens}
        rows = [row("Apex", "past", DAY0 + 9 * DAY), row("Story", "none", DAY0 + 2 * DAY), row("Apex", "start"), row("Story", "none", DAY0 + 4 * DAY),
                row("?", "new", DAY0 + DAY), row("", "new", DAY0 + 2 * DAY), row("Old", "past"), row("Maze", "none", DAY0 + DAY), row("Maze", "none"),
                row("Climb", "card", DAY0 + 5 * DAY, NOW + 60), row("Climb", "none", DAY0 + DAY, DAY0), row("Fair", "none", 0, NOW + 90), row("Fair", "none", 0, NOW + 60),
                row("Gone", "none", NOW), row("Gone", "start")]
        got = self.props(sheet(others={"rows": rows, "quiet": 0}))["others"]["rows"]
        why = today.WHY_NOT
        self.assertEqual([tuple(x.values()) for x in got], [
            ("Apex", why["start"], None, None), ("Story", why["none"], None, DAY0 + 4 * DAY),
            ("An event", why["new"], None, DAY0 + DAY), ("An event", why["new"], None, DAY0 + 2 * DAY),  # two events, for all that is known
            ("Old", why["past"], None, None), ("Maze", why["none"], None, None),  # the end of one of them is not known
            ("Climb", why["none"], None, DAY0 + 5 * DAY), ("Fair", why["none"], NOW + 60, None), ("Gone", why["start"], None, None)])

    def test_an_event_that_opens_again_as_it_closes_does_not_end(self):
        at = DAY0 + 2 * DAY
        rows = [event("closes: Made-up Maze (id 1)", at), event("opens: Made-up Maze (id 1)", at, "opens"),
                event("closes: Made-up Fair (id 2)", at), event("opens: Made-up Fair (id 2)", at + 1, "opens"),
                event("closes: Made-up Climb (id 3)", at), event("opens: Made-up Raid (id 4)", at, "opens")]
        for row in rows:
            row["id"] = int(row["text"][-2])
        got = self.props(sheet(events={"read": True, "why": "", "days": 7, "rows": rows}))["ends"]["rows"]
        self.assertEqual([x["text"] for x in got], ["Made-up Fair", "Made-up Climb"])

    def test_events_not_read_and_none(self):
        none = {"read": False, "why": "not read (exit 3)", "days": 7, "rows": []}
        got = self.props(sheet(events=none))
        self.assertEqual((got["ends"], got["details"]["events"]), ({"days": None, "rows": None}, {"why": "not read (exit 3)", "rows": []}))
        self.assertEqual(self.props(sheet())["ends"], {"days": 7, "rows": []})

    def test_claims_and_chores(self):
        rows = [counter("free gifts", 3), counter("battles", 9, "Mode A", "attempt"), counter("done", 0), counter("sweeps", 2, "Union Campaign"),
                counter("gifts", 1, "Mode B", "chore", "weekly", DAY0 + 3 * DAY, open="not read"), counter("boxes", 4, reset=NOW, state="at most")]
        got = self.props(sheet(counters=rows))["claims"]
        self.assertEqual([(c["text"], c["count"] and c["count"]["left"], c["unsure"]) for c in got], [
            ("Free gifts", 3, False), ("Union Campaign: sweeps", 2, False), ("Mode B: gifts (this week)", 1, True), ("Boxes", None, False)])
        self.assertEqual(self.props(sheet(next_daily=None))["claims"], [])

    def test_a_name_with_a_chinese_character_is_replaced(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', 901, ?, 'miss', 'c')", (HAN,))
        rows = [event(f"closes: {HAN} (id 1)", DAY0 + DAY)]
        got = self.props(sheet([week()], events={"read": True, "why": "", "days": 7, "rows": rows}))
        self.assertNotIn(HAN[0], json.dumps(got, ensure_ascii=False))
        self.assertEqual(got["ends"]["rows"][0]["text"], "An event whose name is not in English")

    def test_no_id_file_name_seed_or_standard_level_outside_details(self):
        self.teams()
        rows = [event("closes: Raid (id 99000006)", DAY0 + DAY)]
        lacking = [realm("2024-10-05", 4009123), tower("2024-10-05", ((1, 4999123),)), week("2024-10-05", group=4077123)]
        got = self.props(sheet(sheet()["rows"][:3] + lacking, events={"read": True, "why": "", "days": 7, "rows": rows}))
        text, details = self.plain(got), json.dumps(got["details"])
        self.assertIn("name not known yet", text)
        for ident in (STD, HUNT_STD, 4001, 4132, 4009123, 99000006):
            self.assertNotIn(str(ident), text)
            self.assertIn(str(ident), details)
        self.assertIn("realm-a.json", details)
        self.assertIn("(searched by the row tools.modes dream-realm of scripts/pc.py)", details)


class Freshness(Fx):
    """The one line on age (DESIGN.md, section 8)."""

    def line(self, doc=None, plan=None, reasons=()):
        up = {"plan": plan is not None, "login": plan or None, "reasons": [{"about": x, "text": "x"} for x in reasons], "follow": True, "costs": True,
              "steps": [], "command": ""}
        with mock.patch.object(today, "_upgrade", lambda *_a: up):
            got = self.props(doc)["freshness"]
        return "".join(x["text"] for x in got["line"]), got["warn"]

    def test_the_line_names_the_newest_login_and_the_oldest_by_name(self):
        day = DAY
        for plan, want in ((None, "From your login today."), (LOGIN, "From your login today."),
                           (LOGIN - 60, "From your login today, the upgrade plan from an earlier one that day."),
                           (LOGIN - day, "From your login today, the upgrade plan yesterday."),
                           (LOGIN + 60, "From your login today, today's targets from an earlier one that day."),
                           (0, "From your login today; the upgrade plan does not say its login.")):
            with self.subTest(plan):
                self.assertEqual(self.line(sheet(), plan), (want, None))
        self.app.modes_now = NOW + day
        self.assertEqual(self.line(sheet([realm("2024-10-05")])), ("From your login yesterday.", None))  # the usual morning is no warning
        self.assertEqual(self.line(sheet([realm("2024-10-05")], newest_login=0))[0], "It is not known which login this is from.")

    def test_the_gravest_case_gives_the_sentence(self):
        self.assertIn("plan failed its own check", self.line(sheet(), LOGIN, ["login", "check"])[1])
        self.assertEqual(self.line(sheet(), LOGIN, ["pack", "login"])[1], "Some steps may be done.")
        self.newest(LOGIN + HOUR)
        self.assertEqual(self.line(sheet(), LOGIN, ["login"])[1], "You have logged in since. Some of it may be done.")
        self.assertEqual(self.line(sheet([realm(), 7]), LOGIN, ["check"])[1], "Some targets could not be shown.")
        self.app.modes_now = NOW + 3 * DAY
        self.assertEqual(self.line(sheet())[1], "Today's targets are not known yet. These are from 5 Oct.")

    def test_a_hosted_copy_names_dates_and_no_age(self):
        self.app.hosted = "4 Oct 2024"
        got = self.doc(sheet(events={"read": True, "why": "", "days": 7, "rows": [event("closes: Fair (id 1)", DAY0 + 2 * DAY)]}))["props"]
        self.assertEqual((got["seconds"], got["sheet"]["freshness"]["line"], got["sheet"]["freshness"]["later"]), (None, [
            {"text": "Copy of "}, {"text": "4 Oct", "at": DAY0}, {"text": ". "}, {"text": "From your login "}, {"text": "on 4 Oct", "at": LOGIN}, {"text": "."}], DAY0))
        self.assertEqual([d["title"] for d in got["sheet"]["days"]], ["Planned for 4 Oct", "Planned for 5 Oct"])
        self.assertEqual(got["sheet"]["ends"]["rows"][0]["days"], None)
        body = self.page()[0]
        for key, at in (("play", DAY0), ("tomorrow", DAY0 + DAY)):  # both days are open without a script
            self.assertIn(f'id="{key}" data-key="today-{key}" data-day="{at}" open=""', body)
        self.assertIn(f'data-only="{DAY0}"', body)
        self.assertNotRegex(re.sub("<[^>]+>", " ", body[body.index("<main"):body.index('id="details"')].replace("<h1>Today", "")), r"(?i)today|tomorrow|days? ago")


class Drawn(Fx):
    """The page as React draws it."""

    def test_this_module_writes_no_markup(self):
        self.assertNotRegex(Path(today.__file__).read_text(encoding="utf-8"), r"</[a-z]|<(img|br|a |p>)|html\.escape")

    def test_the_cards_stand_in_the_order_of_homes_panel(self):
        self.assertEqual(today.KNOWN, home.MODES)

    def test_the_sentences_that_the_page_makes_of_the_facts(self):
        self.teams()
        self.newest(LOGIN + HOUR)
        rows = [realm(attempts={"left": 7, "max": 10, "state": "seen"}, closes=DAY0 + DAY), tower(sweep=[31, 32], unit="dura-4", source="login"), week(),
                realm("2024-10-05", 4002)]
        text = self.words(sheet(rows, counters=[counter("boxes", 2)], events={"read": True, "why": "", "days": 7, "rows": [
            event("closes: Made-up Fair (id 1)", DAY0 + DAY)]}, others={"rows": [{"name": "Test Maze", "closes": DAY0 + 3 * DAY, "why": "none"}], "quiet": 4}))
        for want in ("From your login today. You have logged in since. Some of it may be done. How fresh is this?", "0 of 3 ready 3 Search not finished",
                     "Free attempts left: at most 7 of 10 .", "Open until 5 Oct, 00:00 UTC.", "You have finished floor 32, as of your login of 4 Oct. Further by now?",
                     "Sweep floors 31 to 32 in the game, no battle needed.", "Floors 33 to 34 : one team, 3 of 3 test battles on every floor", "Floor 35: No saved team yet.",
                     "Field 3: Gamma Shroom", "Tomorrow, 5 Oct", "Test Maze No simulation yet. until 7 Oct, 00:00 UTC", "Not listed: 4 open shops",
                     "Made-up Fair 5 Oct, 00:00 UTC tomorrow", "No upgrade plan yet.", "Before the reset at 00:00 UTC Days are UTC days.",
                     "Boxes at most 2 of 5"):
            self.assertIn(want, text)

    def test_a_minute_later_nothing_of_the_page_is_put_in_anew(self):
        """P19: static/live.js compares what is in #live; the countdown is outside of it."""
        first = self.page(sheet(counters=[counter("boxes", 2)]))[0]
        self.app.modes_now = NOW + 60
        self.assertEqual(self.page()[0], first)
        self.assertLess(first.index('<span id="reset" data-at="0">at 00:00 UTC</span>'), first.index('<div id="live" data-refresh="30">'))

    def test_a_card_has_the_meter_the_bosses_and_the_number_of_a_team(self):
        self.teams()
        climb, boss = self.cards(sheet([tower(), realm()]))
        self.assertEqual((climb["meter"], climb["foes"]), ({"done": 32, "cap": 35, "reach": 34}, []))
        self.assertEqual((boss["meter"], len(boss["foes"])), (None, 1))
        team = {"text": "12 billion damage (average of 10)", "result": 1, "fields": []}
        for text, want in ((team["text"], {"value": "12", "unit": "billion damage", "note": "Average of 10."}),
                           ("5.5 trillion damage as the typical best of 3 tries (average 5 (at most 6) trillion) (measured over 20 battles)", {
                               "value": "5.5", "unit": "trillion damage as the typical best of 3 tries", "note": "Average 5 (at most 6) trillion. Measured over 20 battles."}),
                           ("won 3 of 3 test battles", None)):
            self.assertEqual(today._Day.drawn(mock.Mock(), {"mode": "dura"}, {**team, "text": text}, "fresh")["figure"], want)

    def test_only_a_target_without_a_team_has_the_dashed_edge(self):
        """P25: a tower with teams and one floor without."""
        self.teams()
        cards = re.findall(r'<article class="target( bare)?[^"]*" data-mode="([a-z-]+)"', self.page(sheet([tower(), realm(boss=4002)]))[0])
        self.assertEqual(cards, [("", "dura"), (" bare", "dream-realm")])

    def test_a_saved_date_is_named_and_a_hero_has_the_full_name(self):
        """P20 and P26."""
        self.teams()
        with self.db:
            self.db.execute("UPDATE names SET name = 'Tom & Florabelle' WHERE kind = 'unit' AND id = ?", (HERO_A,))
            self.db.execute("INSERT OR REPLACE INTO heroes (id, json) VALUES (?, '{}')", (HERO_A,))
        body = self.page(sheet([tower()]))[0]
        self.assertRegex(body, r"Saved \d+ [A-Z][a-z]{2}\.")
        self.assertRegex(body, f'<a href="/hero/{HERO_A}"><span class="blank"></span><b>Tom &amp; Flora\u00adbelle</b></a>')

    def test_a_command_is_in_the_details_fold_alone(self):
        self.put(ACCT, "a.json", lineup("dura", 4132, 8e9, login=LOGIN * 1000))
        before, details = self.page(sheet([tower(unit="dura-4", source="login")]))[0].split('id="details"')
        self.assertNotIn("<code>", before)
        self.assertNotIn("tools.", before)
        for command in ("tools.today sheet", "tools.today at --acct acct1 dura-4=FLOOR", "tools.upgrades all"):
            self.assertIn(command, details)

    def test_no_sheet(self):
        body = visible(self.page()[0])
        self.assertIn("Today's targets are not known yet. They appear after the next login is read.", body)
        self.assertIn("python -m tools.today sheet --acct acct1", body)

    def test_every_string_is_escaped_and_there_is_no_style_and_no_script_of_its_own(self):
        rows = [realm(note=XSS, attempts={"left": 1, "max": 2, "state": XSS}), {"mode": "dura", "date": "2024-10-04", "step": XSS, "why": XSS},
                tower(unit=XSS, source="login", floors=())]
        self.app.banners = [XSS]
        self.app.refresher = NS(status=lambda *a: {"state": "failed", "error": XSS})
        body, err = self.page(sheet(rows, counters=[counter(XSS, 1, XSS.upper()), counter(XSS, 1)], events={
            "read": True, "why": XSS, "days": 7, "rows": [event(XSS, DAY0 + DAY)]}, others={"rows": [{"name": XSS, "closes": 0, "why": "none"}], "quiet": 0}))
        self.assertEqual(err, "")
        self.assertIn("&lt;", body)
        for bad in (XSS, XSS.upper(), "style="):
            self.assertNotIn(bad, body)
        self.assertEqual(re.findall("<script[^>]*>", body), ['<script src="/static/live.js" defer="">', '<script src="/static/reset.js" defer="">'])


class Runner(Fx):
    """The paragraph of the daily runner (OPT-75), from the file that scripts/daily.py writes."""

    def setUp(self):
        super().setUp()
        self.today.mkdir(parents=True, exist_ok=True)
        self.lock = open(self.today / f"{ACCT}-daily.lock", "a", encoding="utf-8")
        self.addCleanup(self.lock.close)
        fcntl.flock(self.lock, fcntl.LOCK_EX)

    def note(self, raw=None, **kw):
        doc = {"version": 1, "pid": _dead_pid(), "state": "running", "since": NOW * 1000, "run": "d1004-lt-2-f7-a1",
               "text": "a made-up sentence", "fix": None, "check": None, "login": None, **kw}
        (self.today / f"{ACCT}-run.json").write_bytes(json.dumps(doc).encode() if raw is None else raw)
        got = self.props(sheet())
        self.assertEqual(len(got["days"]), 2)
        return got["runner"]

    def test_every_state(self):
        for state in today.RUNNER:
            got = self.note(state=state, fix="scripts/pc.py parity", login={"at": 1, "ok": False, "text": "the login failed"})
            self.assertEqual({k: got[k] for k in ("state", "fix", "login")}, {"state": state, "fix": "scripts/pc.py parity", "login": "the login failed"})
            for text in ("since 2024-10-04 10:00 UTC", "run d1004-lt-2-f7-a1", "a made-up sentence"):
                self.assertIn(text, got["text"])

    def test_a_runner_that_is_gone(self):
        self.lock.close()  # the number in the file may be another process's by now
        for state in ("running", "held", "waiting", "no-answer", "idle"):
            got = self.note(state=state)
            self.assertEqual(got["state"], "stopped")
            self.assertIn(f"left no word. It was {state}: a made-up sentence", got["text"])
            self.assertRegex(got["fix"], "run --detach$")
        self.assertEqual(self.note(state="idle", pid=None)["state"], "idle")  # `once` ends so
        (self.today / f"{ACCT}-daily.lock").unlink()
        self.assertEqual(self.note(state="running")["state"], "stopped")

    def test_what_it_says_is_escaped_and_without_a_chinese_character(self):
        got = self.note(text=XSS + HAN, fix=XSS, run=XSS, login={"at": 1, "ok": True, "text": XSS + HAN})
        self.assertEqual(got["login"], XSS + "??")
        self.assertNotIn(XSS, self.page()[0])

    def test_no_file_or_a_bad_one(self):
        self.assertIsNone(self.props(sheet())["runner"])
        for raw in (b"", b"[]", b"{", b"\xff"):
            self.assertIsNone(self.note(raw=raw), raw)
        for bad in ({"version": 2}, {"state": "else"}, {"state": []}, {"login": 3}, {"text": None, "run": 3}):
            self.assertIsNone(self.note(**bad), bad)


class Upgrade(Fx):
    PLAN = {"timeline": [], "stamp": {}}
    ITEMS = [{"kind": "play", "name": f"Step {n}", "from": None, "to": None, "cost": None, "pays": "nothing", "why": ""} for n in range(5)]

    def up(self, plan=PLAN, reasons=(), items=ITEMS):
        broken = isinstance(reasons, Exception)
        with mock.patch.object(today.upgrades, "load", lambda root, name: (plan, None if plan else "x")), \
                mock.patch.object(today.upgrades, "_reasons", mock.Mock(side_effect=reasons if broken else None, return_value=reasons)), \
                mock.patch.object(today.upgrades, "_Words", lambda app, plan: None), \
                mock.patch.object(today.upgrades, "now_items", lambda w, plan: items):
            return self.props(sheet())["upgrade"]

    def test_the_first_three_steps(self):
        self.assertEqual(self.up(), {"plan": True, "login": None, "reasons": [], "follow": True, "costs": True, "steps": self.ITEMS[:3], "command": "python -m tools.upgrades all --acct acct1"})

    def real(self, plan, ms=None, now=None, pack="p"):
        """(the facts with the real functions of `/upgrades`, the amber sentence, the section as it is drawn); the site's newest login is `ms`, else the plan's."""
        self.app.modes_now = now or tu.NOW
        self.app.site._pack = pack
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [
                ("account_login_ms", str(ms or plan["stamp"]["login_ms"])), ("account_name", ACCT)])
        with mock.patch.object(today.upgrades, "load", lambda root, name: (plan, None)), \
                mock.patch.object(today.upgrades, "_roster_login", lambda app, name: 0):
            got = self.props(sheet([realm(_day(self.app.modes_now))], newest_login=self.app.modes_now, next_daily=None))
            drawn = self.page()[0]
        return got["upgrade"], got["freshness"]["warn"], drawn[drawn.index('id="upgrade"'):drawn.index('id="details"')]

    def test_every_reason_is_said_and_a_plan_not_to_be_followed_shows_no_purchase(self):
        plan = tu.undecided()
        made = plan["stamp"]["login_ms"]
        facts, _warn, fresh = self.real(plan)
        self.assertEqual((facts["login"], facts["reasons"], facts["follow"], facts["costs"], len(facts["steps"])), (made // 1000, [], True, True, 3))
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
                told, warn, drawn = got
                self.assertEqual(([x["about"] for x in told["reasons"]], told["follow"], told["steps"]), ([about], about not in ("check", "season"), facts["steps"]))
                self.assertIn(want, told["reasons"][0]["text"])
                self.assertEqual(warn, home.SHORT.get("plan-" + about, home.SAID["plan-" + about]) if want != "does not know the newest login" else "Your newest login is not known. Some of it may be done.")
                self.assertEqual(drawn.count("<li>"), 3 if told["follow"] else 0)
                self.assertEqual("No purchase to follow until a new plan is made." in drawn, not told["follow"])
                self.assertEqual("It may have changed." in drawn, about == "pack")
                self.assertNotIn("python", drawn)

    def test_an_old_plan_whose_steps_cannot_be_drawn_says_so(self):
        plan = tu.undecided()
        plan["timeline"] = [{"kind": "buy"}]
        told, warn, _drawn = self.real(plan)
        self.assertEqual((told["plan"], told["steps"], told["reasons"][0]["about"]), (True, None, "check"))
        self.assertEqual(warn, "The upgrade plan could not be read, so no purchase is shown.")

    def test_no_plan_a_broken_one_and_nothing_to_buy(self):
        self.assertEqual([(got["plan"], got["steps"]) for got in (self.up(plan=None), self.up(reasons=KeyError("x")), self.up(items=[]))],
                         [(False, None), (True, None), (True, [])])

    def test_the_real_functions_on_a_made_up_plan(self):
        plan = tu.undecided()
        w = today.upgrades._Words(self.app, plan)
        steps = today.upgrades.now_items(w, plan)
        self.assertEqual((len(steps), steps[0]["kind"], steps[0]["from"] < steps[0]["to"]), (4, "buy", True))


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
