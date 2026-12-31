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

from gamelab import upgrade as up
from gamelab.web import modes_pages, server
from gamelab.web import upgrades as page
from tests import test_frontier as tf
from tests import test_upgrade_plan as tp
from tests import test_upgrade_value as tv
from tests import test_web_ladder as _wl
from tests.test_web_ladder import ACCT, CJK, LOGIN, text
from tests.web_nav import nav_links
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
PARTS = ["claim", "now", "trade", "what_if", "held", "blocked", "income", "holds", "records", "days"]
LOCKED = {"target": "pet:3", "to": 4, "advance": True, "short": {}, "why": "locked (x)"}
NOW, DAY = LOGIN // 1000 + 3600, 86400
ORDER = ["claim", "now", "trade", "whatif", "wait", "blocked", "notcounted", "holds", "records"]


def dress(made, **more):
    plan = made[1]
    return {**plan, "version": 1, "called": CALLED, "valued": [], "checked": made[2], "acct": ACCT, "season": 7, "season_span": [NOW - 50 * DAY, NOW + 9 * DAY + 60],
            "stamp": {"login_ms": LOGIN, "pack_hash": "p", "state": "s"}, "newer_pack": None, "notes": [], "fronts": FRONTS, **more}


def undecided(held=160, **more):
    """Two of four pets can be raised; every pet's advance waits."""
    return dress(tp.make(tp.AT, tp.spend(held, 2)), **more)


def section(html_, ident):
    m = re.search(rf'<section class="sec" id="{ident}">.*?</section>', html_, re.S)
    return m and m.group(0)


def said(html_):
    return re.sub(r"\s+", " ", text(html_)).replace(" ,", ",").replace(" .", ".")


def abouts(plan):
    return [r["about"] for r in plan["fresh"]["reasons"]]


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
            return server.route(app or self.app(), "/upgrades", {})[2].decode("utf-8"), err.getvalue()


    def props(self, d=None, app=None):
        """(the props of the document, what stderr got); the document is plain JSON."""
        if d is not None:
            self.write(d)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            doc = page.upgrades_doc(app or self.app())
        self.assertEqual((doc["page"], doc["title"], json.loads(json.dumps(doc))), ("Upgrades", "Upgrades", doc))
        return doc["props"], err.getvalue()

    def plan(self, d=None, app=None):
        """The facts of a plan that can be read whole."""
        got, err = self.props(d, app)
        self.assertEqual((err, got["plan"]["lost"]), ("", []))
        return got["plan"]


class Nothing(Fx):
    def refused(self, got):
        html_, err = got
        self.assertRegex(html_, "No upgrade plan yet|The upgrade plan could not be read, so no purchase is shown")
        self.assertIn("<code>python -m tools.upgrades all --acct", html_)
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
        self.assertLess(got.index("From your login"), got.index("<section"))
        plan = self.plan()
        self.assertEqual(([k for k in plan if k in PARTS], [k for k in PARTS if plan[k] is None]), (PARTS, []))
        self.assertEqual(plan["claim"], {"rewards": 2, "pays": "60 Blue Dust"})
        self.assertEqual((plan["login"], plan["fresh"]["reasons"], plan["follow"]), (page.levels.ms_text(LOGIN), [], True))
        self.assertIsNone(self.plan(undecided())["claim"])

    def test_the_document_without_a_plan_names_the_account_and_the_command(self):
        nothing, label = {"state": "none", "text": None, "seconds": 30}, "Main account"
        self.assertEqual(self.props()[0], {"state": "none", "label": label, "account": ACCT, "command": f"python -m tools.upgrades all --acct {ACCT}", "refresh": nothing, "plan": None})
        self.assertEqual(self.props(app=self.app(name=None))[0],
                         {"state": "none", "label": label, "account": "", "command": "python -m tools.upgrades all --acct NAME", "refresh": nothing, "plan": None})
        self.write(raw=b"{")
        self.assertEqual(self.props()[0]["state"], "unreadable")
        app = self.app()
        app.hosted = "2026-01-02 03:04"
        self.assertIsNone(self.props(app=app)[0]["refresh"]["seconds"])  # a hosted copy does not ask for itself again

    def test_buy_now_says_where_to_stop(self):
        items = self.plan(undecided())["now"]["items"]
        self.assertEqual((len(items), items[0]["name"], items[0]["from"], items[0]["to"], items[0]["cost"]), (4, "Bramble (Wilder)", 0, 3, "30 Blue Dust"))
        self.assertRegex(said(section(self.get()[0], "now")), r"Bramble \(Wilder\) Level 0 to 3 .*? Blue Dust 30 Stop at level 3\.")

    def test_each_step_has_its_own_costs_and_picture(self):
        d = undecided(timeline=[{"kind": "claim", "rows": [1], "pays": {}}, {"kind": "play", "name": "x", "pays": {"1:11": 90}}, *undecided()["timeline"]])
        with mock.patch.object(page._Words, "icon", lambda _w, key: key and f"/art/{key}"):
            items = self.plan(d)["now"]["items"]
        self.assertEqual([(x["kind"], x["icon"], x["costs"]) for x in items[:2]],
                         [("play", None, []), ("buy", "/art/pet:2", [{"name": "Blue Dust", "amount": "30"}])])

    def test_buy_now_says_which_upgrade_it_sets_back(self):
        back = {"target": "pet:4", "frm": 1, "to": 2, "material": "1:11", "need": 5000, "short": 4, "without": None}
        want = {"name": "Dusk (Graveborn)", "from": 1, "to": 2, "material": "Blue Dust", "need": 5000, "short": 4, "without": 0}
        self.assertEqual(self.plan(undecided(set_back=back))["now"]["set_back"], want)
        self.assertIn("needs 5,000 Blue Dust. After this list you are 4 short, and you could pay it now.", said(self.get()[0]))
        self.assertEqual(self.plan(undecided(set_back={**back, "without": 3}))["now"]["set_back"], {**want, "without": 3})
        self.assertIsNone(self.plan(undecided())["now"]["set_back"])

    def test_the_steps_to_buy_are_plain_data_that_the_page_draws(self):
        d = undecided(called={**CALLED, "pet:2": "Bramble & <Co>"})
        items = page.now_items(page._Words(self.app(), d), d)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0], {"kind": "buy", "name": "Bramble & <Co>", "from": 0, "to": 3, "cost": "30 Blue Dust", "pays": None,
                                    "why": "it puts no undecided upgrade out of reach"})
        self.assertIn('<h3>Bramble &amp; &lt;Co&gt;</h3><p class="figure">Level 0 <b>to</b> 3</p>', section(self.get(d)[0], "now"))
        d["timeline"] = [{"kind": "claim", "rows": [1], "pays": {}}, {"kind": "resonance", "from": 4, "to": 6, "cost": {"1:11": 1200}, "pays": {"1:12": 3}},
                         {"kind": "play", "name": "regular Phantimal 41 to 43", "pays": {"1:11": 90}}]
        self.assertEqual(page.now_items(page._Words(self.app(), d), d), [
            {"kind": "resonance", "name": "Resonance", "from": 4, "to": 6, "cost": "1,200 Blue Dust", "pays": "3 Red Dust", "why": ""},
            {"kind": "play", "name": "Phantimal 41 to 43", "from": None, "to": None, "cost": None, "pays": "90 Blue Dust", "why": ""}])
        with self.assertRaises(KeyError):  # so that the page says it cannot draw "Claim first" of a list with a broken step
            page.claim_step({"timeline": [{"kind": "claim"}, {}]})

    def test_a_reason_says_all_your_teams_only_when_the_count_is_all_of_them(self):
        """Every source agreeing means that most teams of each one do (`gamelab.upgrade.named`), not that all do."""
        def why(sources, reason=up.AGREE_EARLIER, **more):
            step = {"kind": "buy", "target": "artifact:801", "to": 5, "cost": {"1:11": 1}, "why": reason, "advance": False}
            fronts = [{"name": "stage lines", "kind": "artifact", "rows": [],
                       "sources": [{"name": n, "fresh": False, "counts": c} for n, c in sources]}, *FRONTS]  # FRONTS: a Phantom only 6 of 8 use
            d = undecided(**{"timeline": [step], "fronts": fronts, **more})
            return page.now_items(page._Words(self.app(), d), d)[0]["why"]
        plan, saved = ("own push plan", {"artifact:801": 5}), ("own saved winners ahead", {"artifact:801": 8, "artifact:802": 1, "none": 1})
        self.assertEqual(why([plan]), "all your saved teams use it (they are from an earlier login), and so do most stored records")
        self.assertEqual(why([plan], up.AGREE_NOW), "all your saved teams use it, and so do most stored records")
        self.assertEqual(why([plan, saved]), "8 of 10 teams in your saved winners on the stages ahead use it (they are from an earlier login), "
                                             "and so do most stored records")
        self.assertEqual(why([saved, plan], up.AGREE_NOW),
                         "8 of 10 teams in your saved winners on the stages ahead use it, and so do most stored records")
        for fronts in ([], [{"name": "x"}], [None], [{"kind": "artifact", "sources": [{"name": "x", "counts": {"artifact:801": "y"}}]}]):  # no count to give
            self.assertEqual(why([], up.AGREE_NOW, fronts=fronts), "most of your saved teams use it, and so do most stored records")

    def test_what_is_undecided_or_held_is_never_a_recommendation(self):
        d = undecided()
        plan, got = self.plan(d), self.get(d)[0]
        self.assertTrue(plan["held"]["items"])
        buys = [(x["name"], x["to"]) for x in plan["now"]["items"]]
        for h in plan["held"]["items"]:
            self.assertNotIn((h["name"], h["to"]), buys)
        self.assertNotIn(CALLED["pet:1"], dict(buys))  # its advance waits
        self.assertEqual(plan["held"]["command"], f"python -m tools.upgrades value --acct {ACCT} --plan")
        self.assertEqual(plan["trade"][0]["why"], page.WHY[d["why"]["pet"]])
        self.assertEqual(len(re.findall("<ol", got)), 1)
        self.assertIn("<ol", section(got, "now"))
        for ident in ("trade", "wait"):
            self.assertNotRegex(section(got, ident), "<ol|[Ss]top at level|<strong")

    def test_the_trade_and_its_facts(self):
        (x,) = self.plan(undecided(earlier=[{**EARLIER[0], "pays": {"1:12": 4}}]))["trade"]
        self.assertEqual((x["family"], x["count"], x["can"], x["any"], x["level"]), ("Phantom", 4, 2, True, 3))
        self.assertEqual((len(x["names"]), x["pick"]), (4, ["Bramble (Wilder)", "Cinder (Mauler)"]))
        want = {"material": "Blue Dust", "left": 40, "short": 20, "need": 60, "name": None, "level": 7, "before": 0,
                "next": {"reward": "the reward for 2 season stages (2 away)", "amount": 30, "proof": "no saved win reaches it", "covers": True},
                "also": [{"material": "Red Dust", "need": 5, "have": 2, "later": 4}]}
        self.assertEqual(x["trade"], want)
        got = said(section(self.get()[0], "trade"))
        self.assertIn("Any 2 of these 4 can go to level 3 now", got)
        self.assertIn("Buying all 4 now would leave 40 Blue Dust, 20 short of the 60 that then takes one Phantom to level 7.", got)
        d = undecided()
        next(x for x in d["rounds"] if x["runs"])["runs"]["pet"]["trade"]["row"] = None
        self.assertIsNone(self.plan(d)["trade"][0]["trade"]["next"])
        self.assertIn("No reward with Blue Dust is left this season.", said(section(self.get(d)[0], "trade")))

    def test_what_if_rows_show_their_verdict_and_their_label(self):
        for verdict, shown in page.VERDICT.items():
            with self.subTest(verdict):
                (row,) = self.plan(undecided(valued=[{**VALUED[0], "verdict": verdict}]))["what_if"]["rows"]
                self.assertEqual(row, {"stage": 101, "name": "Phantimal 44", "upgrade": "Bramble (Wilder), 4 levels more", "verdict": verdict,
                                       "said": shown, "with": {"wins": 9, "of": 10}, "without": {"wins": 1, "of": 10}})
        got = section(self.get()[0], "whatif")
        self.assertIn("These battles are played with upgrades you do not have.", got)
        self.assertIn("They are not results of your account.", got)
        self.assertIsNone(self.plan(undecided())["what_if"])
        (row,) = self.plan(undecided(valued=[{**VALUED[0], "verdict": "new"}]))["what_if"]["rows"]
        self.assertEqual((row["verdict"], row["said"]), ("not known", "not known"))  # a word of the list, whatever the file says
        (row,) = self.plan(undecided(valued=[{**VALUED[0], "advanced": 0}]))["what_if"]["rows"]
        self.assertEqual(row["said"], "holds up, but an earlier stage still stops you, so it is not in the list")
        bare = {k: v for k, v in VALUED[0].items() if k != "held_out"}
        (row,) = self.plan(undecided(valued=[bare]))["what_if"]["rows"]
        self.assertEqual((row["with"], row["without"]), (None, None))

    def test_a_confirmed_lever_that_cannot_be_paid_whole_says_what_it_needs(self):
        plan = self.plan(dress(tp.make(tp.AT, tp.spend(160, 2), valued=[tp.row(tp.P5, 7)]), valued=VALUED))
        self.assertIn({"name": "Ember (Celestial/Hypogean)", "to": 7, "why": "you cannot pay the whole now, 3 Red Dust short"}, plan["what_if"]["whole"])
        self.assertNotIn("what-if battles confirm it", [x["why"] for x in plan["now"]["items"]])

    def test_a_confirmed_lever_that_waits_behind_another_does_not_say_you_cannot_pay(self):
        d = dress(tp.make(tp.AT, tp.spend(95, 2), valued=[tp.row(tp.P5, 7, 2, 9), tp.row(tp.P2, 3, 1, 5)]), valued=VALUED)
        rows = {x["name"]: x["why"] for x in self.plan(d)["what_if"]["whole"]}
        self.assertIn("cannot pay the whole now", rows[CALLED["pet:5"]])
        self.assertEqual(rows[CALLED["pet:2"]], "you can pay it, but it would spend what Ember (Celestial/Hypogean) needs")

    def test_a_cost_without_a_name_shows_its_amount(self):
        d = undecided()
        d["called"] = {k: v for k, v in CALLED.items() if k != "1:11"}
        self.assertEqual(self.plan(d)["now"]["items"][0]["cost"], "30 of an unnamed item")

    def test_a_valued_buy_names_what_if_battles(self):
        d = dress(tp.make({tp.P1: 3, tp.P2: 0}, tp.spend(160, 5), valued=[tp.row(tp.P2, 3, 1, 2)]))
        self.assertTrue(any(s.get("valued") for s in d["timeline"]))
        self.assertIn("what-if battles confirm it", [x["why"] for x in self.plan(d)["now"]["items"]])

    def test_earlier_income_is_apart_from_proven_income(self):
        proven = {"kind": "play", "name": "regular Phantimal 41 to 43", "pays": {"1:11": 90}, "files": ["f"]}
        plan = self.plan(undecided(earlier=EARLIER, timeline=[proven, *undecided()["timeline"]]))
        self.assertEqual(plan["income"], [{"name": "Legend Trial tower 1 floors 8 to 9", "pays": "700 Blue Dust"}])
        self.assertEqual((plan["now"]["items"][0]["name"], plan["now"]["items"][0]["pays"]), ("Phantimal 41 to 43", "90 Blue Dust"))
        self.assertNotIn("700 Blue Dust", json.dumps({**plan, "income": None}))
        got = section(self.get()[0], "notcounted")
        self.assertIn("from an earlier login", got)

    def test_blocked_says_on_what(self):
        short = {"target": "pet:2", "to": 4, "advance": True, "short": {"1:12": 3}, "why": "short", "nearest": {"1:12": {
            "source": "tower", "tower": 1, "at": 12, "ahead": 2, "amount": 6, "proof": "won on an earlier login or pack, needs a fresh run"}}}
        got = self.plan(undecided(blocked=[short, LOCKED, {**short, "nearest": {}}], ends={"pet:4": "unresolved cost: x", "pet:3": "locked"},
                                  not_offered=[{"target": "pet:4", "for": ["pet:1"]}, {"target": "pet:5", "for": ["pet:1"]}],
                                  no_levels={"pet": ["pet:3"], "artifact": []}))["blocked"]
        reward = {"reward": "Legend Trial tower 1 floor 12 (2 away)", "amount": 6, "proof": "your saved win is from an earlier login, so it is not counted"}
        row = {"name": "Bramble (Wilder)", "icon": None, "from": 3, "to": 4, "short": "3 Red Dust", "why": None}
        self.assertEqual(got, {
            "items": [{**row, "next": [{"material": "Red Dust", "reward": reward}]},
                      {"name": "Cinder (Mauler)", "icon": None, "from": 3, "to": 4, "short": None, "why": "locked in the game for now", "next": []},
                      {**row, "next": [{"material": "Red Dust", "reward": None}]}],
            "ends": [{"name": "Dusk (Graveborn)", "why": "its price is not known"}],
            "idle": [{"names": ["Dusk (Graveborn)", "Ember (Celestial/Hypogean)"], "for": ["Ashling (Lightbearer)"]}],
            "no_levels": [["Cinder (Mauler)"]]})
        self.assertIn("No reward with Red Dust is left this season.", said(section(self.get()[0], "blocked")))
        self.assertIsNone(self.plan(undecided(blocked=[], ends={}, not_offered=[], no_levels={}))["blocked"])

    def test_the_records_beside_ours(self):
        self.assertEqual(self.plan(undecided())["records"], [{
            "where": "Legend Trial tower 1", "family": "Phantom",
            "teams": [{"source": "saved Legend Trial winners", "fresh": False, "uses": [
                {"name": "Ashling (Lightbearer)", "teams": 6, "of": 8}, {"name": None, "teams": 2, "of": 8}]}],
            "records": [{"name": "Ashling (Lightbearer)", "teams": 1234, "of": 5678, "levels": [3, 5, 7], "own": 4}]}])
        got = section(self.get()[0], "records")
        self.assertIn("Ashling (Lightbearer): 1,234 of 5,678, level 3 / 5 / 7, <strong>yours 4</strong>", got)
        self.assertIn("they do not decide", got)
        self.assertEqual(self.plan(undecided(fronts=[]))["records"], [])
        self.assertIn("Not read yet", section(self.get()[0], "records"))

    def test_days_left_are_counted_at_the_request(self):
        for passed, want in ((0, "9 days"), (8 * DAY, "1 day"), (9 * DAY, "0 days")):
            self.clock(NOW + passed)
            left = int(want.split()[0])
            self.assertEqual(self.plan(undecided())["days"], {"left": left, "date": [{"text": page._day(NOW + 9 * DAY + 60)}]})
            self.assertRegex(said(self.get()[0]), rf"\b{want} left in the season")
            self.assertEqual(page.days_left(undecided(), NOW + passed), left)
        for now, d in ((NOW + 10 * DAY, undecided()), (NOW - 51 * DAY, undecided()), (NOW, undecided(season_span=[]))):
            self.assertIsNone(page.days_left(d, now))

    def flagged(self, about, d, app=None):
        """The reasons as one text: they are about `about`, and the plan is whole beside them. The page has them in one banner above it."""
        plan = self.plan(d, app)
        self.assertEqual(" ".join(dict.fromkeys(a for a in abouts(plan) if a != "site")), about)  # `site`: the site's own banners
        self.assertEqual((plan["login"], plan["follow"]), (page.levels.ms_text(d["stamp"]["login_ms"]), not {"check", "season"} & set(about.split())))
        self.assertTrue(plan["now"]["items"] and plan["trade"] and plan["held"] and plan["records"])
        got = self.get(app=app)[0]
        note = re.search('<details class="fresh".*?</details>', got).group(0)
        self.assertIn(f"<strong>{plan['fresh']['warning']}</strong>", note)
        self.assertLess(got.index(note), got.index("<section"))
        self.assertNotIn('class="stale"', got)  # one line on age a page
        self.assertEqual("The plan as it was made. Do not buy from it." in got, not plan["follow"])
        texts = " ".join(r["text"] for r in plan["fresh"]["reasons"])
        self.assertIn(texts, said(note))
        return texts

    def test_a_plan_that_failed_its_check_is_shown_with_a_warning(self):
        d = undecided()
        n = d["checked"]["buys"]
        self.assertGreater(n, 0)
        self.assertEqual((abouts(self.plan(d)), self.plan(d)["fresh"]["warning"]), ([], None))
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
        for change, title, gone in (({"earlier": [{}]}, "Rewards not counted", ("notcounted",)), ({"fronts": [{"name": "x"}]}, "Your teams and the records", ("records",)),
                                    ({"held_back": [{}]}, "Wait with these", ("wait",)),
                                    ({"timeline": [{"kind": "buy"}], "checked": {"buys": 1, "ok": 1, "fails": []}}, "Buy now", ("now",))):
            with self.subTest(title):
                got, err = self.get({**whole, **change})
                plan = self.props()[0]["plan"]
                self.assertEqual(([page.PARTS[k] for k in plan["lost"]], [plan[k] for k in plan["lost"]]), ([title], [None]))
                self.assertEqual(plan["fresh"]["reasons"], [{"about": "part", "text": "A part of it cannot be drawn."}])
                self.assertEqual(got.count("This part could not be shown."), 1)
                self.assertRegex(err, rf"\Aweb: a part of the upgrade plan cannot be drawn: {title} \(\w+\)\n\Z")
                if title == "Rewards not counted":  # the one sentence of another part that reads the same rows is left out
                    self.assertIn("Level 7 also needs 5 Red Dust: after the list above you have 2.</li>", section(got, "trade"))
                    parts["trade"] = parts["trade"].replace(" Stages and floors you won with an earlier login would pay 0, not counted.", "")
                    self.assertEqual(section(got, "trade"), parts.pop("trade"))
                for ident, body in parts.items():
                    if ident in gone:
                        self.assertIn("This part could not be shown.", section(got, ident))
                    else:
                        self.assertEqual(section(got, ident), body, ident)

    def test_what_an_old_plan_does_not_say_is_a_reason_and_its_list_stands(self):
        d = undecided()
        for change, about, want in (({"season_span": []}, "season", "does not say which season"),
                                    ({"season_span": [None, "x"]}, "season", "does not say which season"),
                                    ({"stamp": {}}, "login pack", "does not say which login"),
                                    ({"stamp": {"login_ms": LOGIN}}, "pack", "does not say which game version")):
            with self.subTest(change):
                plan = self.plan({**d, **change})
                self.assertEqual(abouts(plan), about.split())
                self.assertIn(want, plan["fresh"]["reasons"][0]["text"])
                self.assertEqual(plan["login"], page.levels.ms_text({**d, **change}["stamp"].get("login_ms")))
                self.assertEqual([{k: v for k, v in x.items() if k not in ("icon", "costs")} for x in plan["now"]["items"]], page.now_items(page._Words(self.app(), d), d))
                self.assertIn("Make a new plan: <code>", self.get()[0].split('data-key="details"')[1])
        plan = self.props({**d, "timeline": [{}]})[0]["plan"]
        self.assertEqual(abouts(plan), ["check", "part"])
        self.assertTrue(plan["trade"] and plan["records"])

    def test_a_plan_of_an_older_login_is_shown_with_a_banner(self):
        self.login(LOGIN + 60000)
        got = self.flagged("login", undecided())
        self.assertIn("You have logged in since this plan was made", got)
        self.assertIn("some steps may already be bought", got)
        later = undecided(stamp={"login_ms": LOGIN + 60000, "pack_hash": "p"})
        self.assertEqual(abouts(self.plan(later)), [])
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
        self.assertEqual(abouts(self.plan(undecided(), app)), [])  # no file: the site's login
        for ms in (LOGIN - 60000, LOGIN, None, "x"):
            roster(ms)
            self.assertEqual(abouts(self.plan(undecided(), app)), [], ms)
        for raw in ("{", "[]", "[" * 200000):
            path.write_text(raw, encoding="utf-8")
            plan = self.plan(undecided(), app)
            self.assertEqual((abouts(plan), len(plan["now"]["items"])), ([], 4))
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
        self.assertEqual(self.props(app=app)[0]["refresh"], {"state": "running", "text": "Updating your heroes from your latest login. "
                                                             "This page updates by itself.", "seconds": 4})
        state.update(state="failed", error="no <login> & no file")
        self.assertEqual(self.props(app=app)[0]["refresh"], {
            "state": "failed", "text": "Your heroes could not be updated from your latest login: no <login> & no file.", "seconds": 30})
        self.assertIn("no &lt;login&gt; &amp; no file.", self.get(app=app)[0])
        state.update(state="idle")
        got = self.get(app=app)[0]
        self.assertNotIn("Updating your heroes", got)
        self.assertIn('id="live" data-refresh="30"', got)  # an open page sees the new login by itself

    def test_what_is_held_is_what_the_list_leaves(self):
        d = undecided()
        plan = self.plan(d)
        self.assertEqual({x["name"]: x["left"] for x in plan["holds"]}, {CALLED[k]: n for k, n in d["balance"].items()})
        self.assertIn("after every step above", said(section(self.get()[0], "holds")))

    def test_the_line_on_age(self):
        def fresh(*sources, hosted=None, passed=0):
            return page.fresh(NS(hosted=hosted, banners=[]), [(n, ms, "r") for n, ms in sources], LOGIN // 1000 + passed, None, [])

        def line(*sources, **kw):
            return "".join(x["text"] for x in fresh(*sources, **kw)["line"])
        noon = LOGIN // 86400000 * 86400000 + 43200000
        for days, want in ((0, "today"), (1, "yesterday"), (6, "6 days ago")):
            self.assertEqual(line(("plan", LOGIN), passed=days * DAY), f"From your login {want}.")
        copy, at = fresh(("plan", LOGIN), hosted="x", passed=9 * DAY), (LOGIN // 1000 + 9 * DAY) // DAY * DAY  # a stored page has dates and no age
        self.assertEqual(copy["line"], [{"text": "Copy of "}, {"text": page._day(at), "at": at}, {"text": ". "}, {"text": "From your login "},
                                        {"text": f"on {page._day(LOGIN / 1000)}", "at": LOGIN // 1000}, {"text": "."}])
        self.assertEqual((copy["later"], fresh(("plan", LOGIN))["later"]), (at, None))
        self.assertEqual(line(("plan", LOGIN - 2 * DAY * 1000), ("list", LOGIN)), "From your login today, the plan 2 days ago.")
        self.assertEqual(line(("plan", noon - 1000), ("list", noon)), "From your login today, the plan from an earlier one that day.")
        self.assertEqual(line(("plan", None), ("list", LOGIN)), "From your login today; the plan does not say its login.")
        self.assertEqual(line(("plan", None)), "It is not known which login this is from.")
        old = page.fresh(NS(hosted=None, banners=["Made with an older pack."]), [("plan", LOGIN, "r")], LOGIN // 1000)
        self.assertEqual((old["warning"], old["reasons"]), (page.SITE_OLD, [{"about": "site", "text": "Made with an older pack."}]))

    def test_a_plan_of_another_season_is_shown_with_a_banner(self):
        for now in (NOW + 10 * DAY, NOW - 51 * DAY):
            self.clock(now)
            self.flagged("season", undecided())
            self.assertIsNone(self.plan()["days"])

    def test_another_pack_and_a_newer_pack_whose_tables_differ_are_named(self):
        self.flagged("pack", undecided(), self.app(pack="q"))
        newer = "NEWER PACK: text"
        self.assertIn("it changes the costs", self.flagged("pack", undecided(newer_pack=newer, newer_tables="differ")))
        for unknown in ("unknown", None):
            self.assertIn("could not be compared", self.flagged("pack", undecided(newer_pack=newer, newer_tables=unknown)))
        plan = self.plan(undecided(newer_pack=newer, newer_tables="equal"))
        self.assertEqual((abouts(plan), plan["fresh"]["warning"], len(plan["now"]["items"])), (["newer"], None, 4))  # said in the fold, without colour
        self.assertIn("are the same there.", self.get()[0])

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
        self.assertNotRegex(got, r"<script>alert|<[^>]*\s(style|on\w+)=")
        self.assertEqual(self.plan()["now"]["items"][0]["name"], bad)  # the document escapes nothing: who draws it does
        self.assertNotRegex(json.dumps(self.plan()), "&lt;|&amp;|<(?!/?script>)")
        got, err = self.get(json.loads(json.dumps(d).replace(json.dumps(bad), '"\\u4e2d\\u6587"')))
        self.assertEqual(err, "")
        self.assertNotRegex(got, CJK)
        self.assertIn("an unnamed Phantom", got)
        self.assertIn("an unnamed item", got)
        self.assertNotRegex(json.dumps(self.props()[0], ensure_ascii=False), CJK)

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
        self.assertIn('id="now"', got[2].decode("utf-8"))
        self.assertEqual(nav_links(got[2].decode("utf-8"))["Upgrades"], "/upgrades")

    def test_it_imports_no_engine_and_no_tool(self):
        seen = set()
        for node in ast.walk(ast.parse(Path(page.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                seen |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                seen |= {f"{node.module}.{a.name}" for a in node.names}
        self.assertEqual({s for s in seen if "." in s}, {"collections.Counter", "pathlib.Path", "gamelab.web.levels", "gamelab.web.art", "gamelab.web.hero_pages", "gamelab.web.pages",
                                                         "gamelab.web.modes", "gamelab.web.modes_pages", "gamelab.web.home", "gamelab.web.today"})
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
        self.assertIn("what-if battles confirm it", [x["why"] for x in self.plan(app=self.app(name=plan["acct"]))["now"]["items"]])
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
            self.assertIn("You have logged in since this plan was made", old)
            self.assertEqual(re.findall("<section.*?</section>", old, re.S), re.findall("<section.*?</section>", got, re.S))


if __name__ == "__main__":
    unittest.main()
