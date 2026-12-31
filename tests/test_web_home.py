"""The facts of the Home screen (`gamelab.web.home`) on the made-up sheets, teams and plans of tests/test_web_today.py and
tests/test_web_upgrades.py (invented ids)."""
import contextlib
import io
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from gamelab.web import home, today, ui
from tests import test_web_today as tt
from tests import test_web_upgrades as tu
from tests.test_web_modes import hunt, in_full, lineup
from tests.test_web_today import ACCT, DAY, DAY0, HUNT_STD, LOGIN, NOW, STD, event, realm, sheet, tower, week

FRESH = (LOGIN + 9) * 1000
SWEEP = {"floors": (), "sweep": [33, 35]}
PANEL = [("stage-line", "AFK stages"), ("dura", "Dura's Trials: Test Treasure"), ("legend-trial", "Legend Trial: Test Tower of Dawn"),
         ("stellar-ascent", "Stellar Ascent"), ("dream-realm", "Dream Realm"), ("dream-hunt", "Dream Hunt"), ("primal-lord", "Primal Lord")]


def line(**kw):
    return {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": 7, "line": 2, "kind": "AFK", "first": 501, "done": 2, "cap": 40,
            "source": "login", "source_ms": LOGIN * 1000, **kw}


def units():
    return {"dura-4": {"unit": "dura-4", "season": 900123, "done": 32, "cap": 35, "source": "login", "source_ms": LOGIN * 1000},
            "legend-1": {"unit": "legend-1", "season": 7, "done": 59, "cap": 80, "source": "login", "source_ms": LOGIN * 1000}}


class Fx(tt.Fx):
    def setUp(self):
        super().setUp()
        self.up = self.root.parent / "upgrades"
        self.app.upgrades_root = self.up
        self.app.site._pack = "p"

    def plan(self, **more):
        """A plan of today's account, login and season, with the changes `more`."""
        doc = {**tu.undecided(), "acct": ACCT, "stamp": {"login_ms": LOGIN * 1000, "pack_hash": "p"}, "season_span": [NOW - DAY, NOW + 9 * DAY + 60], **more}
        (self.up / ACCT).mkdir(parents=True, exist_ok=True)
        (self.up / ACCT / "plan.json").write_text(json.dumps(doc), encoding="utf-8")
        return doc

    def model(self, doc=None, now=NOW):
        """(the model as a reader of its JSON gets it, what stderr got)."""
        if doc is not None:
            self.write(doc)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = home.model(self.app, now)
        read = json.loads(json.dumps(got, allow_nan=False))
        self.assertEqual(read, got)  # no tuple and no key that is not a text
        return got, err.getvalue()

    def realm_team(self, name="realm-a.json", boss=4001):
        self.put(ACCT, name, in_full(lineup("dream-realm", boss, 9e11, std=STD, login=FRESH)))

    def hunt_team(self):
        self.put(ACCT, "hunt-a.json", hunt(group=1, std=HUNT_STD, stop="local optimum"))


class Plain(Fx):
    def test_the_whole_model_is_plain_data_without_markup(self):
        self.teams()
        called = {**tu.CALLED, "pet:2": "Bramble & Co", "1:11": "Blue 'Dust'"}
        self.plan(called=called)
        got, err = self.model(sheet([line(), realm(), tower(), week()], events={"read": True, "why": "", "days": 7, "rows": [
            event("closes: Fair & Square (id 1)", DAY0 + 2 * DAY)]}))
        self.assertEqual((err, got["broken"]), ("", []))
        text = json.dumps(got)
        self.assertNotIn("<", text)
        self.assertNotRegex(text, r"&\w+;|&#")
        self.assertEqual((got["upgrade"]["first"]["name"], got["upgrade"]["first"]["cost"]), ("Bramble & Co", "30 Blue 'Dust'"))
        self.assertEqual(got["ends"][0]["text"], "Fair & Square")

    def test_importing_it_loads_no_engine_no_picture_library_and_no_tool(self):
        """`gamelab.web.levels` reads one table of `tools.formation_card`, a module without imports of its own kind; nothing else may come."""
        code = ("import sys, gamelab.web.home; print(sorted(m for m in sys.modules if m.split('.')[0] in ('lupa', 'PIL', 'tools') "
                "and m not in ('tools', 'tools.formation_card')))")
        r = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], capture_output=True, text=True)
        self.assertEqual((r.stdout, r.stderr), ("[]\n", ""))


class NoSheet(Fx):
    def test_no_sheet_is_one_sentence_and_the_upgrade_stands(self):
        self.plan()
        got, err = self.model()
        self.assertEqual(err, "web: no day sheet: no sheet file\n")
        self.assertEqual([s["kind"] for s in got["steps"]], [])
        self.assertEqual((got["more"], got["panel"], got["ready"], got["open"], got["date"], got["reset"], got["ends"]), (0, [], 0, 0, None, None, None))
        self.assertEqual(got["said"], "Today's targets are not known yet. They appear after the next login is read.")
        self.assertEqual((got["upgrade"]["first"]["name"], got["days_left"]), ("Bramble (Wilder)", 9))
        self.assertIsNone(got["freshness"]["login"])

    def test_a_sheet_that_no_guard_can_read_is_none(self):
        with mock.patch.object(today, "_Day", side_effect=KeyError("x")):
            got, err = self.model(sheet())
        self.assertEqual((got["panel"], got["steps"]), ([], []))
        self.assertEqual(err, "web: no day sheet: a sheet that cannot be read (KeyError)\n")


class Steps(Fx):
    def kinds(self, doc=None, now=NOW):
        got, err = self.model(doc, now)
        self.assertEqual(err, "")
        return [(s["kind"], s["mode"], s["state"]) for s in got["steps"]], got

    def test_the_order(self):
        """Ready, a sweep, a search not finished, an older team; in one group the panel's order, whatever closes first."""
        self.plan()
        self.realm_team()
        self.hunt_team()
        self.put(ACCT, "lord.json", {**tt.lord(best=9e11, boss=22, share=0.6), "login_ms": LOGIN * 1000 - 1, "stop": "local optimum"})
        self.put(ACCT, "dura-4132.json", lineup("dura", 4132, 8e9, login=FRESH))
        lord = {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "group": 8022, "schedule": 700, "closes": DAY0 + 2 * DAY,
                "source_ms": LOGIN * 1000}
        stale, swept, open_ = ("play", "primal-lord", "stale"), ("sweep", "dura", "sweep"), ("play", "dura", "unfinished")
        got, model = self.kinds(sheet([lord, realm(), tower(**SWEEP)]))
        self.assertEqual((got, model["steps"][1]["sweep"], model["more"]), ([("play", "dream-realm", "ready"), swept], [33, 35], 1))
        got, _ = self.kinds(sheet([lord, tower(floors=((33, 4132), (34, 4133))), tower(**SWEEP)]))
        self.assertEqual(got, [swept, open_])
        got, model = self.kinds(sheet([tower(sweep=[33, 34], floors=((35, 4134),))]))  # no team for the floor after them: the sweep still stands first
        self.assertEqual((got, [r["state"] for r in model["panel"] if r["mode"] == "dura"], model["ready"]), ([swept], ["sweep"], 1))
        got, model = self.kinds(sheet([lord, tower(floors=((33, 4132), (34, 4133)))]))
        self.assertEqual(got, [open_, stale])
        self.assertRegex(model["steps"][1]["reason"], r"\. Not tested since your login of \d+ Oct, but it may still win\.$")
        got, _ = self.kinds(sheet([week(closes=DAY0 + DAY), realm(closes=DAY0 + 2 * DAY)]))
        self.assertEqual([x[1] for x in got], ["dream-realm", "dream-hunt"])

    def test_a_target_that_tests_found_no_team_for_is_ordered_by_the_team_it_has(self):
        """A tower that is blocked further up still has a team for its next floor."""
        self.put(ACCT, "dura-4132.json", lineup("dura", 4132, 8e9, login=FRESH))
        self.put(ACCT, "dura-4133.json", in_full(lineup("dura", 4133, 8e9, wins=0, login=FRESH)))
        self.put(ACCT, "lord.json", {**tt.lord(best=9e11, boss=22, share=0.6), "login_ms": LOGIN * 1000 - 1, "stop": "local optimum"})
        lord = {"mode": "primal-lord", "date": "2024-10-04", "boss": 22, "boss_unit": 901, "closes": DAY0 + 2 * DAY, "source_ms": LOGIN * 1000}
        got, _ = self.kinds(sheet([lord, tower(floors=((33, 4132), (34, 4133)))]))
        self.assertEqual(got, [("play", "dura", "unfinished"), ("play", "primal-lord", "stale")])
        self.put(ACCT, "dura-4132.json", lineup("dura", 4132, 8e9, wins=2, login=LOGIN * 1000 - 1))  # an older team that lost one
        self.realm_team()
        got, _ = self.kinds(sheet([lord, tower(floors=((33, 4132),)), realm()]))
        self.assertEqual(got, [("play", "dream-realm", "ready"), ("play", "dura", "stale")])

    def test_a_target_without_an_attempt_left_is_no_step(self):
        self.realm_team()
        self.hunt_team()
        spent = {"left": 0, "max": 10, "state": "at most"}
        got, model = self.kinds(sheet([realm(attempts=spent), week()]))
        self.assertEqual([x[1] for x in got], ["dream-hunt"])
        self.assertEqual(((model["ready"], model["open"]), {r["mode"]: r["state"] for r in model["panel"]}["dream-realm"]), ((2, 2), "done"))
        got, model = self.kinds(sheet([realm(attempts=spent), week(attempts=spent)]))
        self.assertEqual((got, model["said"]), ([], "Nothing left to play today."))
        got, _ = self.kinds(sheet([realm(attempts={**spent, "state": "refilled"})]))
        self.assertEqual([x[1] for x in got], ["dream-realm"])

    def test_the_parts_of_a_step(self):
        self.realm_team()
        step = self.kinds(sheet([realm()]))[1]["steps"][0]
        self.assertEqual({k: step[k] for k in ("title", "link", "closes", "sweep")}, {
            "title": "Dream Realm: Test Harvester, Endless", "link": "/modes/acct1/realm-a", "closes": None, "sweep": None})
        self.assertIn("billion damage", step["reason"])
        self.assertEqual([len(t) for t in step["teams"]], [2])
        self.assertEqual(set(step["teams"][0][0]), {"id", "name", "face", "href"})

    def test_at_most_two_and_the_other_targets_are_counted_without_the_purchase(self):
        self.plan()
        self.realm_team()
        self.realm_team("realm-b.json", 4002)
        got, model = self.kinds(sheet([realm(), realm(boss=4002), tower(**SWEEP), tower(**SWEEP), week()]))
        self.assertEqual((len(got), model["more"]), (2, 2))  # the week has no team
        got, model = self.kinds(sheet([realm()]))
        self.assertEqual((got, model["more"]), ([("play", "dream-realm", "ready")], 0))
        self.assertIsNotNone(model["upgrade"]["first"])

    def test_a_target_without_a_team_is_no_step(self):
        got, model = self.kinds(sheet([realm(), week(), tower()]))
        self.assertEqual((got, model["said"], model["open"]), ([], "No team to play yet.", 3))
        got, model = self.kinds(sheet([tower(floors=())]))
        self.assertEqual((got, model["said"]), ([], "Nothing left to play today."))

    def test_a_stage_line(self):
        doc = lineup("x", 503, 5e9, login=LOGIN * 1000)
        self.app.site.saved = lambda stages: [{"file": "3.json", "stage": 503, "inputs": doc["inputs"], "doc": doc["stages"]["503"]}]
        got, model = self.kinds(sheet([line()]))
        step = model["steps"][0]
        self.assertEqual((got, step["title"], step["link"], step["reason"]),
                         ([("play", "stage-line", "unfinished")], "AFK stages, stage 3", "/stage/503", "Won 3 of 3 test battles."))
        self.assertEqual(model["panel"][0]["reach"], 3)
        self.assertEqual(model["panel"][0]["link"], "/today")


class Panel(Fx):
    def panel(self, doc):
        got, err = self.model(doc)
        self.assertEqual(err, "")
        return got["panel"]

    def test_one_row_a_mode_in_a_fixed_order_whatever_its_state(self):
        closed = {"mode": "dream-hunt", "date": "2024-10-04", "step": "closed", "why": "x", "closed": True}
        legend = {"mode": "legend-trial", "date": "2024-10-04", "unit": "legend-1", "season": 7, "tower": 1, "group": 4258, "done": 59, "cap": 61, "last": 200,
                  "source": "login", "source_ms": LOGIN * 1000, "sweep": None, "next_unlock": None, "floors": [[60, 4259], [61, 4260]]}
        first = self.panel(sheet([realm(), tower(unit="dura-4"), closed, line()], units=units()))
        self.assertEqual([(r["mode"], r["name"]) for r in first], PANEL)
        self.assertEqual([(r["done"], r["cap"], r["state"]) for r in first],
                         [(2, 40, "missing"), (32, 35, "missing"), (59, 80, "closed"), (None, None, "closed"), (None, None, "missing"),
                          (None, None, "closed"), (None, None, "closed")])
        self.teams()
        second = self.panel(sheet([week(), legend, line(done=40), tower(unit="dura-4", floors=(), done=35), realm()], units=units()))
        self.assertEqual([(r["mode"], r["name"]) for r in second], PANEL)
        self.assertEqual([r["state"] for r in second][:4], ["done", "done", "missing", "closed"])
        self.assertEqual(second[2]["cap"], 61)
        self.assertEqual({r["link"] for r in first if r["state"] == "closed"}, {"/modes"})

    def test_a_target_that_is_not_known(self):
        lacking = {"mode": "dura", "date": "2024-10-04", "step": "tower", "why": "x"}
        rows = self.panel(sheet([lacking], units=units()))
        self.assertEqual([(r["name"], r["state"]) for r in rows if r["mode"] == "dura"], [("Dura's Trials: Test Treasure", "unresolved")])
        rows = self.panel(sheet([lacking]))
        self.assertEqual([(r["name"], r["state"], r["done"]) for r in rows if r["mode"] == "dura"], [("Dura's Trials", "unresolved", None)])

    def test_how_far_the_teams_of_a_tower_reach(self):
        self.teams()
        self.assertEqual([r["reach"] for r in self.panel(sheet([tower()])) if r["mode"] == "dura"], [34])
        self.assertEqual([r["reach"] for r in self.panel(sheet([tower(floors=((33, 4132), (34, 4133)))])) if r["mode"] == "dura"], [34])
        self.assertEqual([r["reach"] for r in self.panel(sheet([tower(floors=((35, 4134),))])) if r["mode"] == "dura"], [None])

    def test_the_counts_are_those_of_today(self):
        self.teams()
        for doc in (sheet(), sheet([realm(), {"mode": "dura", "date": "2024-10-04"}, tower(floors=())])):
            html_ = self.page(doc)[0]
            got = self.model()[0]
            self.assertIn(f'<p class="figure">{got["ready"]} of {got["open"]}<small> ready</small></p>', html_)


class Fresh(Fx):
    def reasons(self, doc=None, now=NOW):
        got = self.model(doc, now)[0]
        return [r["about"] for r in got["freshness"]["reasons"]], got

    def test_the_login_as_a_number_and_no_reason(self):
        self.plan()
        about, got = self.reasons(sheet())
        self.assertEqual((about, got["freshness"]["login"], got["date"], got["today"]), ([], LOGIN, "2024-10-04", True))

    def test_every_reason_in_plain_words(self):
        self.plan()
        self.newest(LOGIN + 3600)
        about, got = self.reasons(sheet([realm(), 7]))
        self.assertEqual(about, ["login", "rows", "plan-login"])
        text = " ".join(r["text"] for r in got["freshness"]["reasons"])
        self.assertIn("You have logged in since. Some of it may be done.", text)
        for word in ("sheet", "row", "python", "cache", "seed", "pack", ACCT):
            self.assertNotIn(word, text)
        self.newest(LOGIN, "other")
        self.assertIn("Your newest login is not known.", self.reasons()[1]["freshness"]["reasons"][0]["text"])
        about, got = self.reasons(now=NOW + 3 * DAY)
        self.assertEqual((about[0], got["today"], got["date"]), ("old", False, "2024-10-04"))
        self.assertIn("These are from 4 Oct.", got["freshness"]["reasons"][0]["text"])

    def test_a_login_before_the_last_reset_is_the_usual_morning(self):
        self.plan()
        self.newest(DAY0 - 3600)
        with mock.patch.object(today.upgrades, "_roster_login", lambda app, name: 0):
            about = self.reasons(sheet(newest_login=DAY0 - 3600))[0]
        self.assertNotIn("reset", about)
        self.assertNotIn("login", about)

    def test_the_label_is_never_the_folders_name(self):
        self.assertEqual(self.model(sheet())[0]["account"], "Main account")
        self.app.site.name = "acct2"
        self.write(sheet(account="acct2"), name="acct2")
        got = self.model()[0]
        self.assertEqual(got["account"], "Second account")
        self.assertNotIn("acct2", json.dumps(got))


class Rest(Fx):
    def test_the_first_upgrade_and_what_comes_before_it(self):
        play = {"kind": "play", "name": "tower 1 floors 8 to 9", "pays": {"1:11": 90}, "files": ["f"]}
        claim = {"kind": "claim", "rows": [1, 2], "pays": {"1:11": 60}}
        steps = tu.undecided()["timeline"]
        self.plan(timeline=[claim, play, *steps])
        got = self.model(sheet())[0]["upgrade"]
        self.assertEqual(got, {"first": {"kind": "buy", "name": "Bramble (Wilder)", "from": 0, "to": 3, "cost": "30 Blue Dust", "pays": None,
                                         "why": got["first"]["why"], "costs": [["Blue Dust", "30"]], "icon": None},
                               "after": ["Test Tower of Dawn floors 8 to 9"], "claim": 2, "said": None, "link": "/upgrades"})

    def test_a_plan_that_must_not_be_followed_shows_no_purchase(self):
        for more, about in (({"checked": {}}, "plan-check"), ({"season_span": []}, "plan-season")):
            self.plan(**more)
            got = self.model(sheet())[0]
            self.assertEqual((got["upgrade"]["first"], got["upgrade"]["claim"], got["upgrade"]["said"]),
                             (None, 0, "No purchase to follow until a new plan is made."))
            self.assertIn(about, [r["about"] for r in got["freshness"]["reasons"]])

    def test_no_plan_and_nothing_to_buy(self):
        self.assertEqual(self.model(sheet())[0]["upgrade"]["said"], "No upgrade plan yet.")
        self.plan(timeline=[], checked={"ok": 0, "buys": 0, "fails": []})
        self.assertEqual(self.model(sheet())[0]["upgrade"]["said"], "Nothing to buy now.")

    def test_days_left_the_reset_and_the_soonest_ends(self):
        self.plan()
        rows = [event(f"closes: Made-up Fair {n} (id 1)", DAY0 + n * DAY) for n in (4, 1, 3, 2)]
        got = self.model(sheet(events={"read": True, "why": "", "days": 7, "rows": rows}))[0]
        self.assertEqual(got["ends"], [{"text": f"Made-up Fair {n}", "time": DAY0 + n * DAY, "days": n} for n in (1, 2, 3, 4)])
        self.assertEqual((got["days_left"], got["reset"]), (9, DAY0 + DAY))
        self.assertEqual(self.model(now=NOW + DAY)[0]["reset"], DAY0 + 2 * DAY)
        self.assertIsNone(self.model(sheet(events={"read": False, "why": "x", "days": 7, "rows": []}))[0]["ends"])

    def test_a_broken_part_costs_only_itself(self):
        self.plan()
        self.teams()
        good = self.model(sheet())[0]
        cases = {"ends": lambda: self.write(sheet(events=[])), "upgrade": lambda: self.plan(timeline=[{"kind": "buy"}], checked={"ok": 1, "buys": 1, "fails": []}),
                 "days_left": lambda: mock.patch.object(today.upgrades, "days_left", side_effect=KeyError("x"))}
        for part, spoil in cases.items():
            with self.subTest(part):
                self.write(sheet())
                self.plan()
                patch = spoil() or contextlib.nullcontext()
                with patch if hasattr(patch, "__enter__") else contextlib.nullcontext():
                    got, err = self.model()
                self.assertEqual(got["broken"], [part])
                self.assertRegex(err, rf"\Aweb: a part of Home cannot be read: {part} \(\w+\)\n\Z")
                same = set(good) - {part, "broken", "freshness"} - ({"season_ends"} if part == "days_left" else set())
                self.assertEqual({k: got[k] for k in same}, {k: good[k] for k in same})
        untitled = {k: v for k, v in week().items() if k != "week"}  # joined, but it has no title
        got = self.model(sheet([realm(), 7, untitled, tower()]))[0]
        self.assertEqual(([r["mode"] for r in got["steps"]], got["open"]), (["dura", "dream-realm"], 2))

    def test_a_number_or_a_name_that_is_wrong_does_not_cost_the_page(self):
        self.teams()
        self.plan(season_span=[0, 10**30])
        doc = sheet([line(), realm(), line(cap=10**30)], events={"read": True, "why": "", "days": 7, "rows": [event("closes: <b>Fair</b> (id 1)", DAY0 + 2 * DAY)]})
        got, _ = self.model({**doc, "now": None})
        self.assertEqual((got["freshness"]["made"], got["season_ends"], got["open"]), (None, None, 2))
        self.assertIn("&lt;b&gt;Fair&lt;/b&gt;", ui.render(home.home_doc(self.app)))

    def test_what_was_used_before_the_reset_does_not_count_after_it(self):
        spent = {"left": 0, "max": 3, "state": "seen"}
        ready = [self.model(sheet([realm(attempts=spent)], next_daily=at))[0]["ready"] for at in (NOW + 60, NOW - 60)]
        self.assertEqual(ready, [1, 0])

    def test_an_account_is_named_the_same_on_every_page(self):
        self.assertEqual([home._label(n) for n in ("acct1", "acct2", "acct3", None)], ["Main account", "Second account", "Account 3", "Main account"])

    def test_the_modes_without_a_simulation(self):
        rows = [{"name": "Made-up Fair", "why": "none", "closes": DAY0 + 3 * DAY}, {"name": "", "why": "card", "closes": 0}]
        got, err = self.model(sheet(others={"rows": rows, "quiet": 2}))
        self.assertEqual((err, [(x["name"], x["text"], x["closes"]) for x in got["others"]]), (
            "", [("Made-up Fair", "No simulation yet.", DAY0 + 3 * DAY), ("An event", "It comes to Today when your next login is read.", None)]))


class Doc(Fx):
    """The words of the page, as the document that React draws."""

    def setUp(self):
        super().setUp()
        self.app.modes_now, self.app.banners = NOW, []

    def props(self, doc=None, hosted=None, now=NOW):
        if doc is not None:
            self.write(doc)
        self.app.hosted, self.app.modes_now = hosted, now
        with contextlib.redirect_stderr(io.StringIO()):
            return home.home_doc(self.app)["props"]

    @staticmethod
    def line(got):
        return "".join(x["text"] for x in got["fresh"]["line"])

    def test_the_live_page_says_ages_and_the_copy_dates_with_their_time(self):
        self.plan(stamp={"login_ms": (LOGIN - 3 * DAY) * 1000, "pack_hash": "p"})
        self.realm_team()
        doc = sheet(events={"read": True, "why": "", "days": 7, "rows": [event("closes: Made-up Fair (id 1)", DAY0 + 2 * DAY)]})
        live = self.props(doc)
        self.assertEqual((self.line(live), live["day"]), ("From your login today, the upgrade plan 3 days ago.", {"title": "Do now", "at": None, "next": False}))
        self.assertEqual(live["ends"][0]["when"], [{"text": "6 Oct (in 2 days)"}])
        self.assertEqual((live["ends"][0]["near"], live["season"]["days"], live["season"]["when"][1]), (True, 9, {"text": "13 Oct"}))
        self.assertEqual(live["panel"]["closed"], "Closed today")
        self.assertNotIn('"at": 1', json.dumps(live))
        copy = self.props(hosted="4 Oct 2024")
        self.assertEqual(self.line(copy), "Copy of 4 Oct. From your login on 4 Oct, the upgrade plan on 1 Oct.")
        self.assertEqual([x["at"] for x in copy["fresh"]["line"] if "at" in x], [DAY0, LOGIN, LOGIN - 3 * DAY])
        self.assertEqual(copy["day"], {"title": "Planned for 4 Oct", "at": DAY0, "next": True})
        self.assertRegex(copy["panel"]["summary"], r"ready on 4 Oct\. Resets at 00:00 UTC\.")
        self.assertEqual((copy["panel"]["closed"], copy["ends"][0]["near"], copy["season"]["days"]), ("Closed on 4 Oct", False, None))
        self.assertNotRegex(json.dumps({k: v for k, v in copy.items() if k != "details"}), r"(?<!/)today|[Tt]omorrow|\bnow\b|days ago")

    def test_a_copy_says_what_is_left_by_its_date(self):
        done = sheet([tower(floors=())])
        self.assertEqual(self.props(done)["said"], "Nothing left to play today.")
        copy = self.props(hosted="4 Oct 2024")
        self.assertEqual(copy["said"], "Nothing left to play on 4 Oct.")
        self.plan(timeline=[], checked={"ok": 0, "buys": 0, "fails": []})
        self.assertEqual((self.props()["upgrade"]["said"], self.props(hosted="4 Oct 2024")["upgrade"]["said"]), ("Nothing to buy now.", "Nothing to buy."))

    def test_the_gravest_reason_makes_the_line_amber_and_the_others_are_in_its_fold(self):
        self.plan(checked={}, stamp={"login_ms": LOGIN * 1000, "pack_hash": "other"})
        got = self.props(sheet())
        self.assertEqual((got["fresh"]["amber"], got["fresh"]["also"]), (
            "The upgrade plan failed its own check, so no purchase is shown.", [home.SAID["plan-pack"]]))
        self.assertEqual((got["upgrade"]["name"], got["upgrade"]["claim"]), (None, None))
        self.plan()
        why = self.props()["upgrade"]["note"]
        self.assertFalse(self.props()["upgrade"]["changed"])
        self.plan(stamp={"login_ms": LOGIN * 1000, "pack_hash": "other"})
        up = self.props()["upgrade"]
        self.assertEqual((up["costs"], up["note"]), ([{"name": "Blue Dust", "amount": "30"}], why))
        self.assertTrue(up["changed"])  # said at the price, beside why
        self.plan(stamp={"pack_hash": "p"})
        self.assertEqual(self.line(self.props()), "From your login today; the upgrade plan does not say its login.")
        self.plan()
        self.assertIsNone(self.props()["fresh"]["amber"])
        (self.up / ACCT / "plan.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.props()["fresh"]["amber"], home.SAID["plan-read"])

    def test_an_old_sheet_is_a_warning_on_the_live_site_only(self):
        self.realm_team()
        live = self.props(sheet(), now=NOW + 3 * DAY)
        self.assertEqual((live["day"]["title"], live["fresh"]["amber"]), ("Planned for 5 Oct", "Today's targets are not known yet. These are from 5 Oct."))
        self.assertIsNone(self.props(hosted="7 Oct 2024", now=NOW + 3 * DAY)["fresh"]["amber"])

    def test_the_makers_words_are_in_details_alone(self):
        self.app.banners = ["This cache was built with another pack hash (a, now b): run the build again."]
        self.plan()
        got = self.props(sheet())
        self.assertIn("another pack hash", got["details"]["notes"][0])
        rest = json.dumps({k: v for k, v in got.items() if k != "details"})
        for word in ("python", "pack", "cache", "sheet", "seed", ACCT):
            self.assertNotIn(word, rest)
        self.assertEqual(home.home_doc(self.app)["banners"], [])

    def test_the_headline_says_what_to_do(self):
        said = lambda doc: self.props(doc)["headline"]  # noqa: E731
        self.assertEqual(said(sheet([])), "Today's targets are not known yet")
        self.assertEqual(said(sheet([tower(done=60, cap=60, floors=())])), "Nothing left to play today")
        self.assertEqual(said(sheet([realm()])), "No team to play yet")
        self.assertEqual(said(sheet([tower(**SWEEP)])), "Sweep three floors")
        self.assertEqual(said(sheet([tower(sweep=[33, 33], floors=())])), "Sweep one floor")
        self.realm_team()
        self.assertEqual(said(sheet([realm(), tower(**SWEEP)])), "Play Dream Realm, then sweep three floors")
        self.assertEqual(said(sheet([tower(**SWEEP), tower(sweep=[7, 7], floors=(), unit="dura-5")])), "Sweep three floors, then one floor more")
        self.put(ACCT, "dura-4132.json", lineup("dura", 4132, 8e9, login=FRESH))
        self.assertEqual(said(sheet([tower(floors=((33, 4132), (34, 4133)))])), "Play floor 33")
        both = [tower(unit=f"dura-{n}", floors=((n, 4132),)) for n in (4, 5)]
        got = re.fullmatch(r"Play floor \d of (.+), then floor \d of (.+)", said(sheet(both, units=units())))
        self.assertNotEqual(got[1], got[2])  # two floors, each with its tower
        lines = [{"kind": "play", "mode": "stage-line", "title": "AFK stages, stage 3", "next": 3, "tower": None, "of": f"AFK stages, line {n} of 2"} for n in (1, 2)]
        self.assertEqual(home._headline(lines, None), "Play stage 3 of AFK stages, line 1 of 2, then stage 3 of AFK stages, line 2 of 2")

    def test_a_step_in_its_parts(self):
        self.realm_team()
        play, sweep = self.props(sheet([realm(), tower(unit="dura-4", done=32, cap=60, **SWEEP)], units=units()))["steps"]
        self.assertEqual([(x["kind"], x["title"], x["sub"], x["meter"], len(x["team"])) for x in (play, sweep)], [
            ("play", "Play Dream Realm", "Test Harvester, Endless", None, 2),
            ("sweep", "Sweep Test Treasure", "Dura's Trials, floors 33 to 35", {"done": 32, "cap": 60, "reach": 35}, 0)])
        self.assertIsNone(sweep["reason"])

    def test_the_panel_in_its_parts(self):
        self.teams()
        rows = self.props(sheet([realm(attempts={"left": 2, "max": 3, "state": "seen"}), week(), tower(unit="dura-4", done=32, cap=60), line()], units=units()))["panel"]["rows"]
        self.assertEqual([r["group"] for r in rows], ["line", "dura", "legend", *["other"] * 4])
        by = {r["name"]: r for r in rows}
        self.assertEqual({k: by["Test Treasure"][k] for k in ("meter", "reach")}, {"meter": {"done": 32, "cap": 60, "reach": 34}, "reach": "Teams to floor 34"})
        self.assertEqual((by["AFK stages"]["meter"], by["AFK stages"]["team"]), ({"done": 2, "cap": 40, "reach": None}, []))
        self.assertEqual((by["Test Tower of Dawn"]["state"], by["Test Tower of Dawn"]["team"]), ("closed", []))
        boss = by["Dream Realm: Test Harvester"]
        self.assertEqual(boss["figure"]["unit"], "billion damage")
        self.assertRegex(boss["note"], r"^Endless\. .*2 of 3 free attempts left\.")
        self.assertEqual(len(boss["team"]), 2)

    def test_numbers_that_do_not_fit_together_are_not_drawn(self):
        for done, cap in ((5, 4), (-1, 4), (0, 0), (None, 4), (1, None), (1, 10**30), (True, 4)):
            self.assertIsNone(home._meter(done, cap), (done, cap))
        self.assertEqual([home._meter(2, 4, r)["reach"] for r in (None, 1, 2, 3, 9)], [None, None, None, 3, 4])

    def test_two_hours_later_a_copy_is_the_same_page(self):
        self.plan()
        self.teams()
        self.write(sheet())
        self.assertEqual(self.props(hosted="4 Oct 2024"), self.props(hosted="4 Oct 2024", now=NOW + 7200))

    def test_every_sentence_of_the_page_draws(self):
        self.plan()
        self.teams()
        for doc in (sheet(), sheet([]), sheet([realm(), 7]), sheet(events=[])):
            for hosted in (None, "4 Oct 2024"):
                self.props(doc, hosted)
                with contextlib.redirect_stderr(io.StringIO()):
                    html = ui.render(home.home_doc(self.app))
                self.assertEqual(html.count("<h1"), 1)


if __name__ == "__main__":
    unittest.main()
