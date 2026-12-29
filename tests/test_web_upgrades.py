"""OPT-69: `gamelab.web.upgrades`, the page `/upgrades`. The plans are made by `gamelab.upgrade.Planner` from the invented
tables of tests/test_upgrade_plan.py and dressed as `tools.upgrades plan` writes them; the cache is the one of
tests/test_web_ladder.py. No server is started. One test renders the plan of the site's account and is skipped without."""
import ast
import contextlib
import copy
import io
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab.web import modes_pages, pages, server
from gamelab.web import upgrades as page
from tests import test_frontier as tf
from tests import test_upgrade_plan as tp
from tests import test_upgrade_value as tv
from tests import test_web_ladder as _wl
from tests.test_web_ladder import ACCT, CJK, LOGIN, text
from tools import web

CALLED = {"pet:1": "Ashling (Lightbearer)", "pet:2": "Bramble (Wilder)", "pet:3": "Cinder (Mauler)", "pet:4": "Dusk (Graveborn)",
          "pet:5": "Ember (Celestial/Hypogean)", "artifact:801": "Test Spell", "artifact:802": "Other Spell", "1:11": "Blue Dust",
          "1:12": "Red Dust", "1:21": "Green Dust", "1001:7": "Coins"}
FRONTS = [{"name": "tower 1", "kind": "pet", "records": "", "sources": [
    {"name": "own Legend Trial winners", "fresh": False, "counts": {"pet:1": 6, "none": 2}}],
    "rows": [{"target": "pet:1", "name": "Lightbearer", "teams": 1234, "of": 5678, "levels": [3, 5, 7], "own": 4}]}]
VALUED = [{"front": "Phantimal", "stage": 101, "shown": "44", "lever": "pet:2=+4", "flipped": 1, "advanced": 1, "verdict": "confirmed",
           "held_out": {"lever": {"wins": 9, "n": 10, "low": 0.6}, "none": {"wins": 1, "n": 10, "low": 0.0}}}]
EARLIER = [{"name": "tower 1 floors 8 to 9", "pays": {"1:11": 700}, "files": ["f"]}]
LOCKED = {"target": "pet:3", "to": 4, "advance": True, "short": {}, "why": "locked (x)"}
NOW, DAY = LOGIN // 1000 + 3600, 86400
ORDER = ["claim", "now", "trade", "whatif", "wait", "blocked", "notcounted", "records", "days"]


def dress(made, **more):
    plan = made[1]
    return {**plan, "version": 1, "called": CALLED, "valued": [], "checked": made[2], "acct": ACCT, "season": 7, "season_span": [NOW - 50 * DAY, NOW + 9 * DAY + 60],
            "stamp": {"login_ms": LOGIN, "pack_hash": "p", "state": "s"}, "newer_pack": None, "notes": [], "fronts": FRONTS, **more}


def undecided(held=160, **more):
    """Two of four pets can be raised; every pet's advance waits."""
    return dress(tp.make(tp.AT, tp.spend(held, 2)), **more)


def section(html_, ident):
    m = re.search(rf'<section class="[^"]*" id="{ident}">.*?</section>', html_, re.S)
    return m and m.group(0)


def said(html_):
    return re.sub(r"\s+", " ", text(html_)).replace(" ,", ",").replace(" .", ".")


class Fx(_wl.Fx):
    def setUp(self):
        super().setUp()
        self.up = Path(self._tmp.name) / "upgrades"
        self.login()
        self.clock(NOW)

    def clock(self, now):
        patch = mock.patch.object(modes_pages, "_now", lambda app: now)
        patch.start()
        self.addCleanup(patch.stop)

    def login(self, ms=LOGIN, name=ACCT):
        self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [("account_login_ms", str(ms)), ("account_name", name)])

    def app(self, root=True, **kw):
        app = self.make(root=False, **kw)
        if root:
            app.upgrades_root = self.up
        return app

    def write(self, d=None, raw=None, name=ACCT):
        (self.up / name).mkdir(parents=True, exist_ok=True)
        (self.up / name / "plan.json").write_bytes(json.dumps(d).encode() if raw is None else raw)

    def get(self, d=None, app=None):
        """(the page, what stderr got)."""
        if d is not None:
            self.write(d)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return page.upgrades_page(app or self.app()), err.getvalue()


class Nothing(Fx):
    def refused(self, got):
        html_, err = got
        self.assertIn("There is no upgrade plan to show", html_)
        self.assertNotIn("<section", html_)
        self.assertRegex(err, r"\Aweb: no upgrade plan: [^\n]+\n\Z")
        return err

    def test_no_root_no_file_or_another_accounts(self):
        self.assertIn("no plan file", self.refused(self.get()))
        self.assertIn("no upgrades folder is set", self.refused(self.get(undecided(), self.app(root=False))))
        self.assertIn("another account", self.refused(self.get(undecided(acct="other"))))
        self.assertIn("no account name", self.refused(self.get(undecided(), self.app(name=None))))
        self.assertIn("no account name", self.refused(self.get(undecided(), self.app(name=".."))))

    def test_a_bad_file(self):
        good = undecided()
        for what, raw in {"version": json.dumps({**good, "version": 2}).encode(), "cut": json.dumps(good).encode()[:-9],
                          "empty": b"", "not UTF-8": b"\xff{}", "list": b"[]", "deep": b"[" * 200000,
                          "no timeline": json.dumps({**good, "timeline": None}).encode()}.items():
            with self.subTest(what):
                self.write(raw=raw)
                self.refused(self.get())
        self.assertEqual(self.get(good)[1], "")


class Page(Fx):
    def test_the_order_of_the_sections(self):
        got, err = self.get(undecided(valued=VALUED, earlier=EARLIER, blocked=[LOCKED], timeline=[
            {"kind": "claim", "rows": [1, 2], "pays": {"1:11": 60}}, *undecided()["timeline"]]))
        self.assertEqual((re.findall(r'<section [^>]*id="(\w+)"', got), err), (ORDER, ""))
        self.assertIn("2 season stage rewards you have reached and not claimed: 60 Blue Dust.", said(section(got, "claim")))
        self.assertLess(got.index("as of the login of"), got.index("<section"))

    def test_buy_now_says_where_to_stop(self):
        got = self.get(undecided())[0]
        rows = [said(x) for x in re.findall("<li>(.*?)</li>", section(got, "now"))]
        self.assertEqual(len(rows), 4)
        self.assertRegex(rows[0], r"Bramble \(Wilder\) 0 &rarr; 3, stop at level 3\s?\. Costs 30 Blue Dust\.")

    def test_what_is_undecided_or_held_is_never_a_recommendation(self):
        d = undecided()
        got = self.get(d)[0]
        self.assertEqual(len(re.findall("<ol", got)), 1)
        self.assertIn("<ol", section(got, "now"))
        self.assertTrue(d["held_back"])
        buys = said(section(got, "now"))
        for h in d["held_back"]:
            self.assertNotIn(f"{CALLED[h['target']]} {h['to'] - 1} &rarr; {h['to']}", buys)
        self.assertNotIn(CALLED["pet:1"], buys)  # its advance waits
        for ident in ("trade", "wait"):
            self.assertIn('class="up wait"', section(got, ident))
            self.assertNotRegex(section(got, ident), "<ol|stop at level|<strong")
        self.assertIn("Do not buy these yet.", section(got, "wait"))
        self.assertIn("not decided", section(got, "trade"))

    def test_the_trade_sentence_and_its_facts(self):
        got = said(section(self.get(undecided(earlier=[{**EARLIER[0], "pays": {"1:12": 4}}]))[0], "trade"))
        self.assertIn("Any 2 of these 4 can go to level 3 now", got)
        self.assertIn("The list above takes Bramble (Wilder) and Cinder (Mauler)", got)
        self.assertIn("Buying all 4 now would leave 40 Blue Dust, 20 short of the 60 that then takes one Phantom to level 7.", got)
        self.assertIn("With 2 of them every Phantom can still reach its last level.", got)
        self.assertIn("The next reward that would cover it: the reward for 2 season stages (2 away), 30 Blue Dust; no saved win "
                      "reaches it.", got)
        self.assertIn("Level 7 also needs 5 Red Dust: you have 2. Stages and floors you won with an earlier login would pay 4, not "
                      "counted.", got)
        d = undecided()
        next(x for x in d["rounds"] if x["runs"])["runs"]["pet"]["trade"]["row"] = None
        self.assertIn("No reward with Blue Dust is left this season.", said(section(self.get(d)[0], "trade")))

    def test_what_if_rows_show_their_verdict_and_their_label(self):
        for verdict, shown in page.VERDICT.items():
            with self.subTest(verdict):
                got = section(self.get(undecided(valued=[{**VALUED[0], "verdict": verdict}]))[0], "whatif")
                self.assertIn("<h2>What if</h2>", got)
                self.assertIn("What-if battles", got)
                self.assertIn("They are not results of your account.", got)
                self.assertRegex(said(got), rf"Phantimal 44\s+Bramble \(Wilder\), 4 levels more\s+{shown}\s+9 of 10\s+1 of 10")
        self.assertIsNone(section(self.get(undecided())[0], "whatif"))
        blocked = self.get(undecided(valued=[{**VALUED[0], "advanced": 0}]))[0]
        self.assertIn("holds up, but an earlier stage still stops you, so it is not in the list", blocked)
        bare = {k: v for k, v in VALUED[0].items() if k != "held_out"}
        self.assertIn('<td class="n">-</td>', section(self.get(undecided(valued=[bare]))[0], "whatif"))

    def test_a_confirmed_lever_that_cannot_be_paid_whole_says_what_it_needs(self):
        d = dress(tp.make(tp.AT, tp.spend(160, 2), valued=[tp.row(tp.P5, 7)]), valued=VALUED)
        got = self.get(d)[0]
        self.assertIn("Ember (Celestial/Hypogean) to level 7: you cannot pay the whole now, 3 Red Dust short", section(got, "whatif"))
        self.assertNotIn("what-if battles confirm it", section(got, "now"))

    def test_a_confirmed_lever_that_waits_behind_another_does_not_say_you_cannot_pay(self):
        d = dress(tp.make(tp.AT, tp.spend(95, 2), valued=[tp.row(tp.P5, 7, 2, 9), tp.row(tp.P2, 3, 1, 5)]), valued=VALUED)
        rows = {said(x).split(" to level")[0]: said(x) for x in re.findall("<li>(.*?)</li>", section(self.get(d)[0], "whatif"))}
        self.assertIn("cannot pay the whole now", rows[CALLED["pet:5"]])
        self.assertIn("you can pay it, but it would spend what Ember (Celestial/Hypogean) needs", rows[CALLED["pet:2"]])
        self.assertNotIn("cannot pay", rows[CALLED["pet:2"]])

    def test_a_cost_without_a_name_shows_its_amount(self):
        d = undecided()
        d["called"] = {k: v for k, v in CALLED.items() if k != "1:11"}
        self.assertIn("Costs 30 of an unnamed item.", said(section(self.get(d)[0], "now")))

    def test_a_valued_buy_names_what_if_battles(self):
        d = dress(tp.make({tp.P1: 3, tp.P2: 0}, tp.spend(160, 5), valued=[tp.row(tp.P2, 3, 1, 2)]))
        self.assertTrue(any(s.get("valued") for s in d["timeline"]))
        self.assertIn("Why: what-if battles confirm it.", said(section(self.get(d)[0], "now")))

    def test_earlier_income_is_apart_from_proven_income(self):
        proven = {"kind": "play", "name": "regular Phantimal 41 to 43", "pays": {"1:11": 90}, "files": ["f"]}
        got = self.get(undecided(earlier=EARLIER, timeline=[proven, *undecided()["timeline"]]))[0]
        self.assertIn("700 Blue Dust", section(got, "notcounted"))
        self.assertIn("from an earlier login", section(got, "notcounted"))
        self.assertIn('class="up wait"', section(got, "notcounted"))
        self.assertEqual(got.count("700 Blue Dust"), 1)
        self.assertIn("Play Phantimal 41 to 43", said(section(got, "now")))
        self.assertNotIn("90 Blue Dust", section(got, "notcounted"))

    def test_blocked_says_on_what(self):
        short = {"target": "pet:2", "to": 4, "advance": True, "short": {"1:12": 3}, "why": "short", "nearest": {"1:12": {
            "source": "tower", "tower": 1, "at": 12, "ahead": 2, "amount": 6, "proof": "won on an earlier login or pack, needs a fresh run"}}}
        got = said(section(self.get(undecided(blocked=[short, LOCKED, {**short, "nearest": {}}]))[0], "blocked"))
        self.assertIn("Bramble (Wilder) 3 &rarr; 4: 3 Red Dust short. Next reward with Red Dust: Legend Trial tower 1 floor 12 (2 away), "
                      "6; your saved win is from an earlier login, so it is not counted.", got)
        self.assertIn("Cinder (Mauler) 3 &rarr; 4: locked in the game for now.", got)
        self.assertIn("No reward with Red Dust is left this season.", got)

    def test_the_records_beside_ours(self):
        got = section(self.get(undecided())[0], "records")
        self.assertIn("Ashling (Lightbearer): 1,234 of 5,678, level 3 / 5 / 7, <b>yours 4</b>", got)
        self.assertIn("saved Legend Trial winners (earlier login): Ashling (Lightbearer) 6 of 8 and no Phantom 2 of 8", got)
        self.assertIn("they do not decide", got)
        self.assertIn("Not read yet", section(self.get(undecided(fronts=[]))[0], "records"))

    def test_days_left_are_counted_at_the_request(self):
        for passed, want in ((0, "9 days"), (8 * DAY, "1 day"), (9 * DAY, "0 days")):
            self.clock(NOW + passed)
            self.assertRegex(said(section(self.get(undecided())[0], "days")), rf"{want}\b(?!s)")

    def flagged(self, about, d, app=None):
        """The text of the page: one banner with the reasons `about`, the login and the command, and the whole plan below it."""
        got, err = self.get(d, app)
        self.assertEqual(err, "")
        self.assertEqual(re.findall('data-stale="([a-z ]+)"', got), [about])
        note = re.search('<p class="banner" data-stale.*?</p>', got).group(0)
        self.assertIn(f"This plan is from the login of {page.levels.ms_text(d['stamp']['login_ms'])}.", note)
        self.assertIn(f"<code>python -m tools.upgrades all --acct {ACCT}</code>", note)
        self.assertLess(got.index(note), got.index("<section"))
        w = page._Words(app or self.app(), d)
        for part in (page._now(w, d), page._trade(w, d), page._held(w, d, ACCT), page._records(w, d)):
            self.assertIn("<section", part)
            self.assertIn(part, got)
        return said(got)

    def test_a_plan_that_failed_its_check_is_shown_with_a_warning(self):
        d = undecided()
        n = d["checked"]["buys"]
        self.assertGreater(n, 0)
        self.assertNotIn('class="banner"', self.get(d)[0])
        for change in ({"fails": ["x"]}, {"ok": n - 1}, {"ok": n - 1, "buys": n - 1}, {"fails": None}, {"ok": None, "buys": None}):
            got = self.flagged("check", {**d, "checked": {**d["checked"], **change}})
            self.assertIn("Warning: this plan failed its own check", got)
            self.assertIn("Do not buy from it", got)
        self.flagged("check", {**d, "timeline": [*d["timeline"], d["timeline"][-1]]})

    def test_every_reason_is_named_not_the_first_only(self):
        self.login(LOGIN + 60000)
        self.clock(NOW + 10 * DAY)
        got = self.flagged("check login season pack", undecided(checked={}, newer_pack="x", newer_tables="differ"), self.app(pack="q"))
        for want in ("failed its own check", "it changes the costs", "You have logged in since", "season of this plan is not running", "another game version"):
            self.assertIn(want, got)

    def test_two_pack_reasons_are_both_named_and_never_contradict(self):
        app = self.app(pack="q")
        for tables, want in (("differ", "it changes the costs"), ("unknown", "could not be compared")):
            got = self.flagged("pack", undecided(newer_pack="x", newer_tables=tables), app)
            self.assertIn("made with another game version than the site holds", got)
            self.assertIn(want, got)
        got = self.flagged("pack", undecided(newer_pack="x", newer_tables="equal"), app)
        self.assertIn("made with another game version than the site holds", got)
        self.assertNotIn("the same there", got)

    def test_a_part_that_cannot_be_drawn_leaves_the_others_and_is_said(self):
        whole = undecided()
        parts = {i: section(self.get(whole)[0], i) for i in ORDER}
        for change, title, gone in (({"earlier": [{}]}, "Rewards not counted", ()), ({"fronts": [{"name": "x"}]}, "Your teams and the records", ("records",)),
                                    ({"held_back": [{}]}, "Wait with these", ("wait",)),
                                    ({"timeline": [{"kind": "buy"}], "checked": {"buys": 1, "ok": 1, "fails": []}}, "Buy now", ("now",))):
            with self.subTest(title):
                got, err = self.get({**whole, **change})
                self.assertEqual(re.findall('data-stale="([a-z ]+)"', got), ["part"])
                self.assertIn("A part of it cannot be drawn.", got)
                self.assertIn(f'The part "{title}" of this plan cannot be drawn.', got)
                self.assertRegex(err, rf"\Aweb: a part of the upgrade plan cannot be drawn: {title} \(\w+\)\n\Z")
                if title == "Rewards not counted":  # the one sentence of another part that reads the same rows is left out
                    self.assertIn("Level 7 also needs 5 Red Dust: you have 2.</li>", section(got, "trade"))
                    parts["trade"] = parts["trade"].replace(" Stages and floors you won with an earlier login would pay 0, not counted.", "")
                    self.assertEqual(section(got, "trade"), parts.pop("trade"))
                for ident, body in parts.items():
                    self.assertEqual(section(got, ident), None if ident in gone else body, ident)

    def test_what_an_old_plan_does_not_say_is_a_reason_and_its_list_stands(self):
        d = undecided()
        for change, about, want in (({"season_span": []}, "season", "does not say which season"),
                                    ({"season_span": [None, "x"]}, "season", "does not say which season"),
                                    ({"stamp": {}}, "login pack", "does not say which login"),
                                    ({"stamp": {"login_ms": LOGIN}}, "pack", "does not say which game version")):
            with self.subTest(change):
                self.write({**d, **change})
                got, err = self.get()
                self.assertEqual((re.findall('data-stale="([a-z ]+)"', got), err), ([about], ""))
                self.assertIn(want, got)
                self.assertIn("Make a new plan: <code>", got)
                self.assertEqual(section(got, "now"), page._now(page._Words(self.app(), d), d))
        got = self.get({**d, "timeline": [{}]})[0]
        self.assertEqual(re.findall('data-stale="([a-z ]+)"', got), ["check part"])
        self.assertIsNotNone(section(got, "trade"))
        self.assertIsNotNone(section(got, "records"))

    def test_a_plan_of_an_older_login_is_shown_with_a_banner(self):
        self.login(LOGIN + 60000)
        got = self.flagged("login", undecided())
        self.assertIn("You have logged in since this plan was made", got)
        self.assertIn("some steps may already be bought", got)
        later = undecided(stamp={"login_ms": LOGIN + 60000, "pack_hash": "p"})
        self.assertNotIn("data-stale", self.get(later)[0])
        self.login(name="other")
        self.assertIn("does not know the newest login", self.flagged("login", undecided()))
        self.db.execute("DELETE FROM meta WHERE key LIKE 'account_%'")
        self.flagged("login", undecided())

    def test_a_newer_login_in_the_roster_file_counts_before_the_cache_is_rebuilt(self):
        app = self.app()
        app.modes_root = Path(self._tmp.name) / "modes"
        path = app.modes_root / "state" / f"roster-{ACCT}.json"
        path.parent.mkdir(parents=True)

        def roster(ms):
            path.write_text(json.dumps({"heroes": [1], "login_ms": ms}), encoding="utf-8")
        self.assertNotIn("data-stale", self.get(undecided(), app)[0])  # no file: the site's login
        for ms in (LOGIN - 60000, LOGIN, None, "x"):
            roster(ms)
            self.assertNotIn("data-stale", self.get(undecided(), app)[0], ms)
        for raw in ("{", "[]", "[" * 200000):
            path.write_text(raw, encoding="utf-8")
            got, err = self.get(undecided(), app)
            self.assertEqual((err, "data-stale" in got, 'id="now"' in got), ("", False, True))
        roster(LOGIN + 60000)
        self.assertIn(page.levels.ms_text(LOGIN + 60000), self.flagged("login", undecided(), app))
        self.login(LOGIN + 120000)  # the later of the two, whichever it is
        self.assertIn(page.levels.ms_text(LOGIN + 120000), self.flagged("login", undecided(), app))

    def test_opening_the_page_starts_the_roster_refresh(self):
        asked, state = [], {"state": "running", "error": None}
        app = self.app()
        app.refresher = NS(status=lambda *a: asked.append(a) or state)
        for d in (None, undecided()):  # without a plan too
            got = self.get(d, app)[0]
            self.assertIn("Updating your heroes from your latest login", got)
            self.assertIn('id="live" data-refresh="4"', got)
        self.assertEqual(asked, [(ACCT, ACCT, LOGIN)] * 2)
        state.update(state="idle")
        got = self.get(app=app)[0]
        self.assertNotIn("Updating your heroes", got)
        self.assertIn('id="live" data-refresh="30"', got)  # an open page sees the new login by itself

    def test_a_plan_of_another_season_is_shown_with_a_banner(self):
        for now in (NOW + 10 * DAY, NOW - 51 * DAY):
            self.clock(now)
            self.assertNotIn("Days left", self.flagged("season", undecided()))

    def test_another_pack_and_a_newer_pack_whose_tables_differ_are_named(self):
        self.flagged("pack", undecided(), self.app(pack="q"))
        newer = "NEWER PACK: text"
        self.assertIn("it changes the costs", self.flagged("pack", undecided(newer_pack=newer, newer_tables="differ")))
        for unknown in ("unknown", None):
            self.assertIn("could not be compared", self.flagged("pack", undecided(newer_pack=newer, newer_tables=unknown)))
        got = self.get(undecided(newer_pack=newer, newer_tables="equal"))[0]
        self.assertIn('data-stale="newer"', got)
        self.assertIn('id="now"', got)
        self.assertNotIn("data-stale", self.get(undecided())[0])

    def test_a_tag_in_any_value_never_appears_raw(self):
        """One value or key of a plan with every section at a time."""
        tag = "<img src=x>"
        claim = {"kind": "claim", "rows": [1, 2], "pays": {"1:11": 60}}
        play = {"kind": "play", "name": "regular Phantimal 41 to 43", "pays": {"1:11": 90}, "files": ["f"]}
        reson = {"kind": "resonance", "from": 1, "to": 2, "cost": {"1:11": 1}, "pays": {"1:12": 1}}
        near = {"1:12": {"source": "tower", "tower": 1, "at": 12, "ahead": 2, "amount": 6, "proof": "p"}}
        made = undecided(valued=VALUED, earlier=EARLIER, newer_pack="x", newer_tables="equal", blocked=[
            LOCKED, {"target": "pet:2", "to": 4, "advance": True, "short": {"1:12": 3}, "why": "short", "nearest": near}],
            pending=[{"target": "pet:5", "to": 7, "short": {"1:12": 3}, "why": "short", "behind": None},
                     {"target": "pet:2", "to": 3, "short": {}, "why": "waits", "behind": "pet:5"}],
            ends={"pet:4": "locked"}, not_offered=[{"target": "pet:4", "for": ["pet:1"]}], no_levels={"pet": ["pet:3"]},
            set_back={"target": "pet:4", "frm": 1, "to": 2, "material": "1:11", "need": 5, "short": 4, "without": 3})
        made = json.loads(json.dumps({**made, "timeline": [claim, play, reson, *made["timeline"]]}))
        got, err = self.get(made)
        self.assertEqual((re.findall(r'<section [^>]*id="(\w+)"', got), err), (ORDER, ""))

        def spots(x):
            """Each container and key of a value, at any depth."""
            for k in list(x) if isinstance(x, dict) else range(len(x)):
                yield x, k
                if isinstance(x[k], (dict, list)):
                    yield from spots(x[k])
        app, drawn = self.app(), 0
        for box, k in list(spots(made)):
            for as_key in (False, True) if isinstance(box, dict) else (False,):
                before = list(box.items()) if as_key else box[k]
                if as_key:
                    box[tag] = box.pop(k)
                else:
                    box[k] = tag
                got, err = self.get(made, app)
                self.assertNotIn("<img", got, (k, as_key))
                drawn += err == ""
                if as_key:
                    box.clear()
                    box.update(before)
                else:
                    box[k] = before
        self.assertGreater(drawn, 100)  # most of them are drawn, not refused as unreadable
        self.assertIn('id="now"', self.get(made, app)[0])

    def test_every_string_is_escaped_and_nothing_chinese_or_inline(self):
        bad = '<script>alert("x")</script>'
        d = undecided(valued=[{**VALUED[0], "front": bad, "lever": bad, "verdict": bad}], earlier=[{**EARLIER[0], "name": bad}],
                      called={k: bad for k in CALLED}, newer_pack=bad, newer_tables="equal")
        d["fronts"] = copy.deepcopy(FRONTS)
        d["fronts"][0].update(name=bad)
        d["fronts"][0]["sources"][0]["name"] = bad
        d["fronts"][0]["rows"][0].update(target="pet:99", name=bad)
        d["why"] = {k: bad for k in d["why"]}
        got, err = self.get(d)
        self.assertEqual(err, "")
        self.assertIn("&lt;script&gt;", got)
        self.assertNotRegex(got, r"<script>alert|style=|\son\w+=")
        got, err = self.get(json.loads(json.dumps(d).replace(json.dumps(bad), '"\\u4e2d\\u6587"')))
        self.assertEqual(err, "")
        self.assertNotRegex(got, CJK)
        self.assertIn("an unnamed Phantom", got)
        self.assertIn("an unnamed item", got)

    def test_the_games_words(self):
        d = undecided(valued=VALUED, earlier=EARLIER)
        got = said(self.get(d)[0].split("</nav>")[1]).replace("python -m tools.upgrades", "")
        self.assertNotRegex(got, r"(?i)\bpets?\b|contender|shortfall|\bchain|\blever|\bfront|vestige|\b1:1\d\b|801")


class Wiring(Fx):
    def test_no_line_of_the_module_ends_in_a_space(self):
        self.assertNotRegex(Path(page.__file__).read_text(encoding="utf-8"), r"(?m)[ \t]$")

    def test_the_route_and_the_link(self):
        self.write(undecided())
        app = self.app()
        with app.lock:
            got = server.route(app, "/upgrades", {})
        self.assertIn('id="now"', got if isinstance(got, str) else str(got))
        self.assertIn('<a href="/upgrades">Upgrades</a>', pages.layout("x", ""))

    def test_it_imports_no_engine_and_no_tool(self):
        seen = set()
        for node in ast.walk(ast.parse(Path(page.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                seen |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                seen |= {f"{node.module}.{a.name}" for a in node.names}
        self.assertEqual({s for s in seen if "." in s}, {"collections.Counter", "pathlib.Path", "gamelab.web.levels", "gamelab.web.pages",
                                                         "gamelab.web.modes", "gamelab.web.modes_pages"})
        self.assertFalse(any(s.split(".")[0] == "tools" for s in seen))

    def test_serve_sets_the_root_and_check_does_not(self):
        source = Path(web.__file__).read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"app\.upgrades_root = (.*?)  #", source), ['work_dir("upgrades")'])
        serve = source[source.index("def cmd_serve("):]
        self.assertIn("app.upgrades_root", serve[:serve.index("\ndef ", 1)])


class FromTheSearch(Fx):
    def test_the_real_output_of_rank_goes_through_value_and_plan_to_the_page(self):
        """The two sides are the code itself: `frontier rank --lever` on its fake pool writes the document, and only its
        `inputs`, which name the login and the code, are those of the plan's fixture."""
        fx = tf.ExplicitLevers()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.wins = lambda block, order: fx.pet_level(block) == 9 and order == fx.PET
        code, out, err = fx.rank("--lever", "pet:2=+3", "--held-out", "10")
        name, doc = fx.doc
        self.assertEqual((code, name), (0, "rank-levers.json"), out + err)
        doc = json.loads(json.dumps(doc))
        (pair,) = doc["pairs"]
        self.assertIsInstance(pair["shown"], str)
        doc["inputs"] = {**tv.INPUTS, "buffs": {str(pair["stage"]): tp.INPUTS["buffs"]["100"]}}
        out, valued = tv.value(doc)[1:]
        self.assertEqual([(r["lever"], r["shown"], r["verdict"], r["advanced"] > 0) for r in valued["pairs"]],
                         [("pet:2=+3", pair["shown"], "confirmed", True)], out)
        rc, out, plan = tp.Command().run_plan([("valued.json", valued)])
        self.assertEqual((rc, plan["checked"]["fails"], plan["checked"]["valued"], plan["timeline"][0]["target"]), (0, [], 3, "pet:2"), out)
        self.login(plan["stamp"]["login_ms"], plan["acct"])
        self.clock(200)
        self.write(plan, name=plan["acct"])
        got, err = self.get(app=self.app(name=plan["acct"], pack=plan["stamp"]["pack_hash"]))
        self.assertEqual(err, "")
        self.assertIn("Why: what-if battles confirm it.", said(section(got, "now")))
        self.assertRegex(said(section(got, "whatif")), rf"{pair['shown']} .*holds up 10 of 10 0 of 10")


class RealData(Fx):
    def test_the_plans_of_the_work_folder_are_drawn(self):
        from gamelab.paths import hotupdate_work_dir
        root = hotupdate_work_dir() / "upgrades"
        plans = {f.parent.name: json.loads(f.read_text(encoding="utf-8")) for f in root.glob("*/plan.json")} if root.is_dir() else {}
        plans = {k: d for k, d in plans.items() if d.get("season_span")}
        if not plans:
            self.skipTest("no plan of tools.upgrades in the work folder, or only older ones without the season's days")
        for name, d in plans.items():
            self.login(d["stamp"]["login_ms"], name)
            self.clock(d["season_span"][0])
            app = self.make(root=False, name=name, pack=d["stamp"]["pack_hash"])
            app.upgrades_root = root
            got, err = self.get(app=app)
            self.assertEqual(err, "")
            self.assertIn('id="now"', got)
            self.assertNotRegex(got, CJK)
            self.login(d["stamp"]["login_ms"] + 60000, name)  # a later login: the same plan below a banner
            old, err = self.get(app=app)
            self.assertEqual(err, "")
            self.assertIn("login", re.search('data-stale="([a-z ]+)"', old).group(1))
            self.assertEqual(re.findall("<section.*?</section>", old, re.S), re.findall("<section.*?</section>", got, re.S))


if __name__ == "__main__":
    unittest.main()
