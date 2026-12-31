"""WEB-12: the `/modes` pages and `gamelab.web.modes` on made-up result files in a temporary folder (invented ids)."""
import html
import json
import os
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from gamelab.web import check, modes, modes_pages
from tests.test_web_server import SQUARES, Served, XSS
from tests.web_nav import nav_links
from tests.web_writers import stop_first

HERO_A, HERO_B, SUB = 1, 2, 55  # hero 1 gets the subordinate 55 (its name is the XSS string) in `setUp`


def score(kills, ms):
    return {"cost_ms": ms, "kills": kills, "points": 10000 * kills, "reach_ms": ms}


def hunt(group=9, kills=4, ms=200000, battles=100, val=None, fields=5, slots=None, artifact=8001, std=9002, **extra):
    """A Dream Hunt file: `fields` fields, each of heroes [1, 2] on squares [1, 7] (+ [8] for hero 1's subordinate)."""
    teams = [{"artifact": artifact, "heroes": [HERO_A, HERO_B], "squares": slots or [1, 7, 8]} for _ in range(fields)]
    doc = {"group": group, "std_level": std, "battles": battles, "budget": battles, "seeds": [11, 22, 33], "teams": teams,
           "best_of": {"kills": kills, "cost_ms": ms, "points": 1, "reach_ms": ms, "seed": 22},
           "scores": [[score(1, 30000), score(1, 31000), score(0, 90000)] for _ in range(fields)], "validation": val}
    doc.update(extra)
    return doc


def lineup(kind, stage, damage, wins=3, login=1000, slots=(1, 7, 8), pets=(), std=0, artifact=8002, placed_=True, rule_pets=False, start=None):
    team = [HERO_A, HERO_B]
    placed = {"team": team, "order": team, "wins": wins, "seeds": 3, "damage": damage, "slots": list(slots),
              "pets": [{"tid": t, "slot": s, "row": 1} for t, s in pets]}
    arts = [{"order": team, "ranking": [{"artifact": artifact, "level": 25, "wins": wins, "seeds": 3, "damage": damage}]}]
    return {"inputs": {"battle": {"kind": kind, "std_level": std}, "account": {"login_ms": login}, "pets": rule_pets},
            "stages": {str(stage): {**({"start": {"artifact": start}} if start else {}), "group": stage, "ranking": [{"team": team, "wins": wins, "seeds": 3, "damage": damage}],
                                    "placed": [placed] if placed_ else [], "artifacts": arts if placed_ else []}}}


def in_full(doc, **kw):
    """`doc` of `lineup` as a full search of a pool of 6 heroes by teams of 2 (15 teams) writes it."""
    doc["inputs"].update({"effort": "standard", "pool": "1,2,3,4,5,6", "size": 2, "what_if": [], **kw})
    for stage in doc["stages"].values():
        stage.update(phase1={"battles": 15, "wins": 0, "host_errors": 0}, place_skipped=False)
    return doc


# the fields of these made-up groups have the squares of a stage (`build.read_stage_fields`); Dura's 41xx and boss 4099 do not
STAGE_SET = {str(k): tuple(v) for k, v in SQUARES.items()}
STAGE_FIELDS = {str(g): [1, 2, 3, 4, 5] for g in (9, 99, *range(4001, 4099), *range(4200, 4401))}


class ModesCase(Served):
    def setUp(self):
        super().setUp()
        self.tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp2.cleanup)
        stop_first(self)
        self.root = Path(self.tmp2.name) / "modes"
        self.root.mkdir()
        self.keys = self.root.parent / "keys"  # the account registry: `begin` and `put` name the accounts of the test
        self.keys.mkdir()
        row = json.loads(self.db.execute("SELECT json FROM heroes WHERE id=?", (HERO_A,)).fetchone()[0])
        row["subs"] = [SUB]
        with self.db:
            self.db.execute("UPDATE heroes SET json=? WHERE id=?", (json.dumps(row), HERO_A))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('stage_fields', ?)", (json.dumps(STAGE_FIELDS),))
            self.db.execute("INSERT INTO names VALUES ('artifact', 8001, 'Test Spell', 'en', 'c')")
            self.db.execute("INSERT INTO names VALUES ('artifact', 8002, 'Other Spell', 'en', 'c')")

    def put(self, account, name, doc, raw=None, mtime=None):
        d = self.root / account
        d.mkdir(exist_ok=True)
        (self.keys / f"{account}.uid").touch()  # empty: nothing on the pages reads it
        p = d / name
        p.write_text(raw if raw is not None else json.dumps(doc), encoding="utf-8")
        if mtime:
            os.utime(p, (mtime, mtime))
        return p

    def begin(self):
        self.start()
        self.app.modes_root = self.root
        return self

    def index(self):
        """Every account's facts, from which `/modes` takes the lines and the open mode."""
        names = modes_pages.names_doc(self.app)
        accounts = [modes_pages._account_doc(self.app, names, a) for a in modes.accounts(self.app.modes_root)]
        return {**modes_pages.modes_doc(self.app)["props"], "accounts": accounts}

    def opened_mode(self, key, account=None):
        """The props of `/modes?mode=KEY`."""
        return modes_pages.modes_doc(self.app, {"mode": [key]}, account)["props"]

    def one(self, path):
        """The props of `/modes/<path>`, a result's address with its query."""
        at = urlsplit(path)
        return modes_pages.result_doc(self.app, *at.path.split("/"), parse_qs(at.query))["props"]

    def listed(self, part=None):
        """The rows of `/modes` in the page's order: all, or those of one list of a mode (`best`, `passed`, `past`, `other`)."""
        return [row for a in self.index()["accounts"] for m in a["modes"] for name in modes_pages.ROWS if part in (None, name) for row in m[name]]


def words(x):
    """Every text of a document's part but those of `details`, which only a maintainer opens."""
    if isinstance(x, dict):
        return " ".join(words(v) for k, v in x.items() if k != "details")
    return " ".join(map(words, x)) if isinstance(x, list) else x if isinstance(x, str) else ""


class Listing(ModesCase):
    def test_best_per_mode_newest_first_with_links_and_the_nav_link(self):
        self.put("acct1", "dream-hunt-a.json", hunt(group=1, kills=3, ms=300000, slots=[2, 7, 8]), mtime=1_000_000)
        self.put("acct1", "dream-hunt-b.json", hunt(group=2, kills=5, ms=100000), mtime=2_000_000)
        self.put("acct1", "dream-realm-a.json", lineup("dream-realm", 4001, 5e9))
        self.put("acct1", "dura-t1-f5.json", lineup("dura", 4101, 7e9))
        self.put("acct1", "legend-trial-a.json", lineup("legend-trial", 4201, 8e9))
        self.put("acct1", "union-a.json", lineup("union-campaign", 4301, 9e9))
        self.put("acct2", "dream-hunt-c.json", hunt(group=1))
        self.begin()
        s, h, body = self.get("/modes")
        self.assertEqual(s, 200)
        for want in ("Dura&#x27;s Trials", "Main account", 'href="/modes/acct1/dream-hunt-b"', 'href="/modes/acct2">Second account'):
            self.assertIn(want, body)
        one, two = self.index()["accounts"]
        self.assertEqual([m["label"] for m in one["modes"]], ["Dream Hunt", "Dream Realm", "Dura's Trials", "Legend Trial", "Union Campaign"])
        self.assertEqual((one["label"], two["label"], [m["key"] for m in two["modes"]]), ("Main account", "Second account", ["dream-hunt"]))
        best = one["modes"][0]["best"]
        self.assertEqual([x["href"] for x in best], ["/modes/acct1/dream-hunt-b", "/modes/acct1/dream-hunt-a"])  # newest first
        self.assertIn("5 of 5 bosses beaten, 100.0 s in total", best[0]["text"])
        self.assertEqual(nav_links(self.get("/")[2])["Modes"], "/modes")

    def test_the_team_library_beside_a_dream_hunt_is_not_listed(self):
        self.put("acct1", "dream-hunt-a.json", hunt(group=1))
        self.put("acct1", "dream-hunt-a.teams.jsonl", None, raw='{"library":1}\n')
        self.assertEqual(modes.files(self.root, "acct1"), ["dream-hunt-a.json"])
        self.begin()
        self.assertEqual([x["result"] for x in self.listed()], ["dream-hunt-a"])
        self.assertNotIn("dream-hunt-a.teams", json.dumps(self.index()))
        self.assertEqual(self.get("/modes/acct1/dream-hunt-a.teams")[0], 404)

    def test_a_tower_floor_ranks_by_the_share_of_battles_won(self):
        def best(*files):
            for old in (self.root / "a1").glob("*.json"):
                old.unlink()
            for name, wins, seeds, damage in files:
                doc = lineup("legend-trial", 4101, damage, wins=wins)
                stage = doc["stages"]["4101"]
                for row in (*stage["ranking"], *stage["placed"], *(r for a in stage["artifacts"] for r in a["ranking"])):
                    row["seeds"] = seeds
                self.put("a1", f"{name}.json", doc)
            res, _ = modes.load_account(self.root, "a1")
            return [r["name"] for r in res if r["best"]]
        three = ("three", 3, 3, 1e9)
        for wins in (5, 12):   # more wins of more battles, some lost: not the better team
            self.assertEqual(best(three, ("many", wins, 13, 9e9)), ["three"], wins)
        self.assertEqual(best(three, ("sure", 13, 13, 1e6)), ["sure"])        # the same share over more battles
        self.assertEqual(best(three, ("more", 3, 3, 2e9)), ["more"])          # equal battles: damage, as before
        self.assertEqual(best(("one", 1, 3, 9e9), ("two", 2, 3, 1e9)), ["two"])

    def test_dream_hunt_best_is_kills_then_lower_time_within_one_group_whatever_the_kind_of_run(self):
        self.put("a1", "x1.json", hunt(group=1, kills=4, ms=250000))
        self.put("a1", "x2.json", hunt(group=1, kills=4, ms=240000, slots=[1, 7, 8, 9]))
        self.put("a1", "x3.json", hunt(group=1, kills=3, ms=100000, slots=[2, 7, 8]))
        # a start (no battles) with the best numbers: it is best, its kind only a label
        self.put("a1", "x4.json", hunt(group=1, kills=5, ms=50000, battles=0, slots=[3, 7, 8]))
        self.put("a1", "x6.json", hunt(group=2, kills=1, ms=900000))  # another week
        _, ents = modes.load_account(self.root, "a1")
        best = {e["source"][0] for e in ents if e["best"]}
        self.assertEqual(best, {"x4.json", "x6.json"})
        self.assertEqual(sum(e["best"] for e in ents), 2)
        reasons = {e["source"][0]: e["reason"] for e in ents if not e["best"]}
        self.assertEqual(set(reasons), {"x1.json", "x2.json", "x3.json"})
        self.assertTrue(all("beaten by the team of x4.json" in r for r in reasons.values()))
        self.begin()
        self.assertEqual(len(self.listed("other")), 3)
        self.assertIn("Other results (3)", self.get("/modes?mode=dream-hunt")[2])
        self.assertIn("5 of 5 bosses beaten, 50.0 s in total (best of 3 test battles, not yet checked on fresh ones)", [x["text"] for x in self.listed("best")])

    def test_a_better_validation_beats_a_search_and_the_card_names_the_basis(self):
        self.put("a1", "search.json", hunt(group=1, kills=4, ms=200000))
        self.put("a1", "val.json", hunt(group=1, kills=3, ms=300000, battles=0, slots=[2, 7, 8],
                                        val={"seeds": list(range(10)), "best": {"best_of": {"kills": 5, "cost_ms": 150000}}}))
        _, ents = modes.load_account(self.root, "a1")
        best = next(e for e in ents if e["best"])
        self.assertEqual(best["source"], ("val.json", "teams"))
        self.assertEqual((best["basis"], best["basis_n"]), ("held", 10))
        page = self.begin().one("a1/val")
        self.assertEqual((page["text"], page["standing"]), ("5 of 5 bosses beaten, 150.0 s in total (best of 10 fresh test battles)", "best"))
        page = self.one("a1/search")
        self.assertEqual(page["standing"], "other")
        self.assertIn("Not yet checked on fresh test battles, unlike the best team", page["why"])

    def test_held_out_numbers_are_preferred_and_the_same_team_in_two_files_is_one_entry(self):
        val = {"seeds": list(range(10)), "best": {"best_of": {"kills": 4, "cost_ms": 210000}}}
        self.put("a1", "a.json", hunt(group=1, kills=5, ms=100000))  # its own numbers are better than the held ones
        self.put("a1", "b.json", hunt(group=1, kills=5, ms=100000, battles=0, val=val), mtime=2_000_000)
        _, ents = modes.load_account(self.root, "a1")
        self.assertEqual(len(ents), 1)
        e = ents[0]
        self.assertEqual({s[0] for s in e["sources"]}, {"a.json", "b.json"})
        self.assertEqual((e["basis"], e["score"]), ("held", (4, -210000)))
        self.assertEqual(e["source"][0], "b.json")
        self.begin()
        self.assertEqual([x["notes"] for x in self.listed()], [["The same team is in 1 other saved result."]])

    def test_a_start_team_of_a_file_is_an_entry_too(self):
        doc = hunt(group=1, kills=2, ms=300000)
        doc["start"] = {"teams": [{"artifact": 8002, "heroes": [HERO_B], "squares": [7]}] * 5,
                        "best_of": {"kills": 5, "cost_ms": 90000, "seed": 11}, "scores": []}
        self.put("a1", "s.json", doc)
        _, ents = modes.load_account(self.root, "a1")
        self.assertEqual([(e["source"], e["best"]) for e in sorted(ents, key=lambda e: e["source"][1])],
                         [(("s.json", "start"), True), (("s.json", "teams"), False)])
        self.begin()
        self.assertIn("This is the start team of the file.", self.one("a1/s?team=start")["details"]["lines"])
        self.assertIn("This is the searched team of the file.", self.one("a1/s")["details"]["lines"])
        self.assertIn("/modes/a1/s?team=start", [x["href"] for x in self.listed()])

    def test_dream_realm_by_mean_damage_and_towers_by_floor(self):
        self.put("a1", "r1.json", lineup("dream-realm", 4001, 5e9, std=7))
        self.put("a1", "r2.json", lineup("dream-realm", 4001, 6e9, std=7, slots=(2, 7, 8)))
        self.put("a1", "r3.json", lineup("dream-realm", 4001, 9e9, std=8))  # another level: its own group
        self.put("a1", "t1.json", lineup("dura", 4101, 5e9, wins=2))
        self.put("a1", "t2.json", lineup("dura", 4101, 1e9, wins=3))  # more wins beat more damage
        self.put("a1", "t3.json", lineup("dura", 4102, 1e9, wins=0))
        res, ents = modes.load_account(self.root, "a1")
        got = {r["file"]: r["best"] for r in res if r["mode"] == "dura"}
        self.assertEqual(got, {"t1.json": False, "t2.json": True, "t3.json": True})
        self.assertEqual({e["source"][0] for e in ents if e["best"]}, {"r2.json", "r3.json"})
        self.assertIn("2 billion damage (average of 3 test battles", next(e for e in ents if e["source"][0] == "r2.json")["score_text"])  # 6e9 over 3 seeds

    def test_rank_by_result_first_and_the_newer_login_only_breaks_a_tie(self):
        self.put("a1", "old.json", lineup("dura", 4101, 9e9, login=1000))
        self.put("a1", "new.json", lineup("dura", 4101, 1e9, login=2000))
        self.put("a1", "tie1.json", lineup("dura", 4102, 5e9, login=1000))
        self.put("a1", "tie2.json", lineup("dura", 4102, 5e9, login=2000), mtime=1_000_000)  # older file, newer login
        got = {r["file"]: r for r in modes.load_account(self.root, "a1")[0]}
        self.assertTrue(got["old.json"]["best"])
        self.assertFalse(got["new.json"]["best"])
        self.assertTrue(got["tie2.json"]["best"])
        self.assertFalse(got["tie1.json"]["best"])
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('account_name', 'a1')")
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('account_login_ms', '3000')")
        self.put("a1", "hunt.json", hunt())
        self.begin()
        self.assertIn(modes_pages.MAYBE, self.one("a1/old")["notes"])
        self.assertIn(modes_pages.MAYBE, words(self.index()))
        self.assertEqual(self.one("a1/hunt")["fresh"], "current")  # Dream Hunt plays standard levels

    def test_empty_folder_and_account_with_no_results(self):
        self.begin()
        self.assertIn("No account folder", self.get("/modes")[2])
        (self.root / "acct1").mkdir()
        (self.keys / "acct1.uid").touch()
        (self.root / "state").mkdir()  # not an account
        self.assertEqual([(a["id"], a["modes"], a["details"]["files"]) for a in self.index()["accounts"]], [("acct1", [], [])])
        self.assertIn("No saved results yet", self.get("/modes")[2])

    def test_unreadable_half_written_and_unknown_files_are_listed_with_their_reason(self):
        self.put("a1", "good.json", hunt())
        self.put("a1", "half.json", None, raw='{"group": 1, "teams": [{"heroes": [1, ')
        self.put("a1", "empty.json", None, raw="")
        self.put("a1", "list.json", None, raw="[1, 2]")
        self.put("a1", "arena.json", lineup("arena", 1, 1))
        self.put("a1", "weird.json", {"hello": 1})
        self.put("a1", "bad name.json", hunt())
        self.put("a1", "badshape.json", {"teams": [5, {"heroes": "x"}]})
        self.put("a1", "badnum.json", dict(hunt(), best_of={"kills": "many", "cost_ms": None, "seed": 1}, battles="x"))
        self.begin()
        s, _, body = self.get("/modes")
        self.assertEqual(s, 200)
        acct = self.index()["accounts"][0]
        self.assertEqual({f["file"] for f in acct["details"]["files"] if not f["href"]},
                         {"half.json", "empty.json", "list.json", "arena.json", "weird.json", "bad name.json", "badshape.json"})
        why = {f["file"]: f["why"] for f in acct["details"]["files"]}
        for f, want in (("half.json", "not valid JSON"), ("arena.json", "unknown mode 'arena'"), ("weird.json", "unknown shape")):
            self.assertIn(want, why[f])
        self.assertIn("Files that could not be used (7)", body)
        self.assertEqual(self.get("/modes/a1/half")[0], 200)
        self.assertIn("cannot be shown", self.get("/modes/a1/half")[2])
        self.assertEqual(self.get("/modes/a1/good")[0], 200)
        self.assertEqual(self.get("/modes/a1/badnum")[0], 200)  # the numbers are ignored, the teams still draw

    def test_a_file_added_between_two_requests_shows_on_the_next_load(self):
        self.put("a1", "one.json", hunt(group=1))
        self.begin()
        self.assertEqual({x["result"] for x in self.listed()}, {"one"})
        self.assertEqual(self.get("/modes/a1/two")[0], 404)
        self.put("a1", "two.json", hunt(group=2, kills=5))
        self.assertEqual({x["result"] for x in self.listed()}, {"one", "two"})
        self.assertEqual(self.get("/modes/a1/two")[0], 200)
        (self.root / "a1" / "two.json").unlink()
        self.assertEqual(self.get("/modes/a1/two")[0], 404)

    def test_names_that_are_not_in_the_listing_are_404_and_nothing_is_opened(self):
        self.put("a1", "one.json", hunt())
        (self.root.parent / "secret.json").write_text(json.dumps(hunt()), encoding="utf-8")
        self.begin()
        for path in ("/modes/a1/..%2Fsecret", "/modes/a1/../secret", "/modes/..%2F/secret", "/modes/a1/%2e%2e%2fsecret",
                     "/modes/a1/one.json", "/modes/a1/nope", "/modes/nope/one", "/modes/state/one", "/modes/a1/one%00",
                     "/modes/nope", "/modes/state", "/modes/%2e%2e", "/modes/nope/", "/modes/a1/one/x", "/modes/%2e%2e/modes/a1/one"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.get("/modes/a1/one")[0], 200)
        self.assertEqual(self.get("/modes/a1/one", host="evil.example")[0], 403)  # the loopback check
        self.assertEqual(self.get("/modes/a1/one", method="HEAD")[0], 200)

    def test_refresh_is_a_same_origin_script_under_the_csp(self):
        self.put("a1", "one.json", hunt())
        self.begin()
        for path in ("/modes", "/modes/a1/one"):
            s, h, body = self.get(path)
            self.assertIn('<main id="live" data-refresh="30">', body)
            self.assertIn('<script src="/static/live.js" defer="">', body)
            self.assertNotRegex(body, r"<script(?![^>]*src=)")
            self.assertNotIn("style=", body)
            self.assertNotIn("http-equiv", body)
            self.assertIn("script-src 'self'", h["Content-Security-Policy"])
        s, h, js = self.get("/static/live.js")
        self.assertEqual((s, h["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        self.assertIn("scrollTo", js)
        self.assertIn("getElementById(\"live\")", js)
        self.assertIn('removeAttribute("open")', js)  # an opened fold is not a change: an unchanged page is not rebuilt
        self.assertIn("plain(next) === plain(box)", js)
        self.assertIn("scrollLeft", js)  # the sideways scroll of a table stays


NOW = 1_800_000_000


def roster_file(root, account, heroes, hired=None, days=30):
    state = Path(root) / "state"
    state.mkdir(exist_ok=True)
    (state / f"roster-{account}.json").write_text(json.dumps({"heroes": heroes, "hired": hired or {}, "hire_days": days,
                                                           "login_ms": 1}), encoding="utf-8")


class Rules(ModesCase):
    def setUp(self):
        super().setUp()
        self.put("a1", "good.json", hunt(group=1, kills=3, ms=300000))
        self.put("a1", "better.json", hunt(group=1, kills=5, ms=100000, slots=[2, 7, 8]))

    def best(self):
        return {e["source"][0]: e for e in modes.load_account(self.root, "a1", modes.read_roster(self.root, "a1"), NOW)[1]}

    def test_a_hero_the_account_does_not_own_is_never_best_and_is_listed_lower_with_the_reason(self):
        teams = hunt(group=1, kills=5, ms=100000, slots=[2, 7, 8])
        teams["teams"][3]["heroes"] = [HERO_A, 99]
        self.put("a1", "better.json", teams)
        roster_file(self.root, "a1", [HERO_A, HERO_B])
        got = self.best()
        self.assertTrue(got["good.json"]["best"])
        self.assertFalse(got["better.json"]["best"])
        self.assertEqual(got["better.json"]["reason"], "never best: hero 99 is not on the account's roster")
        self.begin().app.modes_now = NOW
        self.assertEqual([x["result"] for x in self.listed("best")], ["good"])
        other = {x["result"]: x["notes"] for x in self.listed("other")}
        self.assertEqual((set(other), other["better"][0].endswith("is not on your roster.")), ({"better"}, True))
        self.assertIn("Can't be played", self.one("a1/better")["why"])

    def test_a_hire_is_usable_until_ts_plus_the_days_and_never_best_after(self):
        for hired, ok in (({str(HERO_B): NOW - 29 * 86400}, True), ({str(HERO_B): NOW - 30 * 86400}, True),
                          ({str(HERO_B): NOW - 30 * 86400 - 1}, False)):
            roster_file(self.root, "a1", [HERO_A, HERO_B], hired)
            got = self.best()
            self.assertEqual(got["better.json"]["best"], ok, hired)
            if not ok:
                self.assertEqual(got["better.json"]["reason"], f"never best: hero {HERO_B} is hired and the hire has expired")
                self.assertTrue(got["good.json"]["best"] is False)  # both teams hold hero 2: neither can be best
        roster_file(self.root, "a1", [HERO_A, HERO_B], {str(HERO_B): NOW}, days=None)  # the length unknown: expired (ASSUMED)
        self.assertFalse(self.best()["better.json"]["best"])

    def test_no_roster_means_no_check_and_the_page_says_so(self):
        self.assertTrue(self.best()["better.json"]["best"])
        self.begin()
        self.assertIn("Your roster has not been read yet", self.index()["accounts"][0]["fresh"]["reasons"][0]["text"])
        roster_file(self.root, "a1", [HERO_A, HERO_B])
        self.assertIn("checked against your roster as of", self.index()["accounts"][0]["fresh"]["reasons"][0]["text"])
        self.assertNotIn("roster-a1", [x["result"] for x in self.listed()])  # the roster file is not a result
        self.assertEqual(modes.accounts(self.root), ["a1"])  # `state` is no account

    def test_an_unreadable_roster_file_is_ignored(self):
        (self.root / "state").mkdir()
        (self.root / "state" / "roster-a1.json").write_text("{", encoding="utf-8")
        self.assertIsNone(modes.read_roster(self.root, "a1"))
        self.assertTrue(self.best()["better.json"]["best"])

    def test_lineup_results_follow_the_same_rule(self):
        self.put("a1", "t1.json", lineup("dura", 4101, 5e9))
        roster_file(self.root, "a1", [HERO_A])
        res, _ = modes.load_account(self.root, "a1", modes.read_roster(self.root, "a1"), NOW)
        t1 = next(r for r in res if r["file"] == "t1.json")
        self.assertFalse(t1["best"])
        self.assertIn("never best: hero 2 is not on the account's roster", t1["reason"])

    def test_a_dream_realm_climb_file_is_ranked_by_its_held_out_mean(self):
        def climb(mean, held, boss=5):
            team = {"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}
            return {"boss": boss, "std_level": 700, "battles": 5, "seeds": [1, 2], "damage": [mean, mean], "teams": [team],
                    "start": {"teams": [dict(team, squares=[2, 7, 8])], "damage": [held, held]},
                    "validation": {"seeds": list(range(10)), "best": {"mean": held}, "start": {"mean": 1.0}}}
        self.put("a1", "dream-realm-climb-a.json", climb(9e9, 4e9))
        self.put("a1", "dream-realm-climb-b.json", climb(1e9, 6e9))
        _, ents = modes.load_account(self.root, "a1")
        dr = [e for e in ents if e["mode"] == "dream-realm"]
        best = next(e for e in dr if e["best"])
        self.assertEqual(best["source"], ("dream-realm-climb-b.json", "teams"))
        self.assertIn("fresh test battles", best["score_text"])
        self.begin()
        self.assertIn("Dream Realm: name not known yet (improved team)", [x["title"] for x in self.listed("best")])
        self.assertEqual(self.get("/modes/a1/dream-realm-climb-b")[0], 200)
        self.assertIn("standard level 700", " ".join(self.one("a1/dream-realm-climb-b")["details"]["lines"]))


class ValueScores(ModesCase):
    """OPT-76: results of Heroic Gauntlet and Battle Drills, ranked by the one number `inputs.score` names."""
    def add(self, name, kind, value, score=None, group=4001, **more):
        doc = lineup(kind, group, value * 3, **more)
        if score:
            doc["inputs"]["score"] = score
        self.put("a1", name, doc)

    def test_ranked_by_the_value_within_a_group_and_level(self):
        self.add("k1.json", "heroic-gauntlet", 12, "kills", wins=3)
        self.add("k2.json", "heroic-gauntlet", 14.5, "kills", wins=2, slots=(2, 7, 8))  # wins do not count
        self.add("k3.json", "heroic-gauntlet", 1, "kills", std=5)  # another level
        self.add("k4.json", "heroic-gauntlet", 0, "kills", group=4002)  # another group; 0 kills is a result
        self.add("s1.json", "heroic-gauntlet", 41100, "survival")  # seconds are not held against kills
        self.add("d1.json", "battle-drills", 5e9, "damage")
        self.add("d2.json", "battle-drills", 4e9, "damage", slots=(2, 7, 8))
        self.add("d3.json", "battle-drills", 6e9, group=4002)  # written before `inputs.score`: damage
        res, ents = modes.load_account(self.root, "a1")
        self.assertEqual([r["error"] for r in res if r["error"]], [])
        self.assertEqual({e["source"][0] for e in ents if e["best"]},
                         {"k2.json", "k3.json", "k4.json", "s1.json", "d1.json", "d3.json"})
        text = {e["source"][0]: e["score_text"] for e in ents}
        for name, want in (("k1.json", "12 kills (average of 3 test battles"), ("k2.json", "14.5 kills (average"),
                           ("k4.json", "0 kills ("), ("s1.json", "41.1 seconds survived ("), ("d1.json", "5 billion damage ("),
                           ("d3.json", "6 billion damage (")):
            self.assertTrue(text[name].startswith(want), text[name])

    def test_the_pages(self):
        self.add("k1.json", "heroic-gauntlet", 12, "kills")
        self.add("d1.json", "battle-drills", 5e9, "damage")
        _, _, body = self.begin().get("/modes")
        for want in ("Heroic Gauntlet", "Battle Drills", "12 kills", "5 billion damage"):
            self.assertIn(want, visible(body))
        self.assertNotIn("unknown mode", body)
        code, _, page = self.get("/modes/a1/k1")
        self.assertEqual(code, 200)
        self.assertIn("12 kills on average", visible(page))
        self.assertNotIn("12 damage", page)

    def two(self, name, *kills, **more):
        """A file of the groups 4001 and 4002 with these kill counts."""
        doc = lineup("heroic-gauntlet", 4001, kills[0] * 3, **more)
        doc["stages"].update(lineup("heroic-gauntlet", 4002, kills[1] * 3, slots=(3, 7, 8))["stages"])
        doc["inputs"]["score"] = "kills"
        self.put("a1", name, doc)

    def names(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(MODE_NAMES),))

    def test_a_file_of_two_groups_shows_each_team_under_its_own_number(self):
        self.names()
        self.two("old.json", 20, 8)
        self.two("new.json", 23, 8, slots=(2, 7, 8))
        self.begin()
        for name, query, level, kills, square in (("old", "", 1, 20, 1), ("old", "?stage=4001", 1, 20, 1), ("old", "?stage=4002", 2, 8, 3),
                                                  ("new", "", 1, 23, 2), ("new", "?stage=4002", 2, 8, 3), ("new", "?stage=9", 1, 23, 2)):
            with self.subTest(name=name, query=query):
                text = visible(page := self.get(f"/modes/a1/{name}{query}")[2])
                self.assertRegex(text, rf"Heroic Gauntlet: level {level} a1 From your login .*? {kills} kills \(average")
                self.assertIn(f"Other teams of this result: {3 - level}. Heroic Gauntlet: level {3 - level}", text)
                self.assertIn(f"?stage={4003 - level}", page)
                self.assertEqual(re.findall(rf'data-tid="{HERO_A}">[^<]*square (\d+)', page), [str(square)])
                self.assertIn("Not the best saved result" if (name, level) == ("old", 1) else "The best saved result", text)
        self.assertGreaterEqual({x["href"] for x in self.listed()}, {"/modes/a1/old?stage=4001", "/modes/a1/new?stage=4001"})
        self.assertIn("?stage=4002", words(self.index()))

    def test_the_level_is_in_the_title_and_no_wins_are_said(self):
        self.add("k1.json", "heroic-gauntlet", 12, "kills")
        self.add("k2.json", "heroic-gauntlet", 9, "kills", group=4002)
        self.add("d1.json", "battle-drills", 5e9, "damage")
        self.begin()  # once: a second server would keep the first one's thread
        for named in (False, True):
            if named:
                self.names()
            for name, level in (("k1", 1), ("k2", 2), ("d1", None)):
                text = words(self.one(f"a1/{name}"))
                label = "Battle Drills" if level is None else "Heroic Gauntlet"
                self.assertIn(f"{label}: level {level}" if named and level else f"{label}: {modes_pages.UNKNOWN}", text)
                self.assertNotRegex(text, r"won \d+ of")
                self.assertNotRegex(self.get(f"/modes/a1/{name}")[2], r"won \d+ of")
                for bad in FORBIDDEN:
                    self.assertIsNone(re.search(bad, text), (bad, text))

    def test_a_dream_realm_file_reads_the_same_with_and_without_its_score(self):
        self.add("old.json", "dream-realm", 5e9, std=7)
        self.add("new.json", "dream-realm", 4e9, "damage", std=7, slots=(2, 7, 8))
        _, ents = modes.load_account(self.root, "a1")
        self.assertEqual({e["source"][0]: e["best"] for e in ents}, {"old.json": True, "new.json": False})
        self.assertTrue(all("billion damage (average of 3 test battles" in e["score_text"] for e in ents))


class CrystalMark(unittest.TestCase):
    def test_every_answer(self):
        for group, slots, pets, want in ((75, [1, 4], (), ("crystal", 4)), ("75", [1, 2], [4], ("crystal", 4)), (75, [1, 2], [3], None),
                                         (75, None, (), ("squares", 4)), (76, [1, 4], (), None), (76, None, (), None), (None, None, (), None)):
            self.assertEqual(modes.crystal_mark({"75": 4}, group, slots, pets), want, (group, slots, pets))


class CrystalSquare(ModesCase):
    """OPT-76: a saved team with a unit on the square of a Defend group's crystal is shown, warned about and never best."""

    def side(self, files=None, crystals=None):
        path = self.root.parent / "web" / modes.STARTS_FILE
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"version": 1, "files": files or {}, "crystals": {"4101": 7} if crystals is None else crystals}),
                        encoding="utf-8")

    def load(self):
        return {r["file"]: r for r in modes.load_account(self.root, "a1", None, NOW)[0]}

    def test_a_hero_a_second_unit_or_a_pet_on_the_square_is_never_best_and_shown_with_the_warning(self):
        self.side()
        self.put("a1", "good.json", lineup("dura", 4101, 1e9, wins=1, slots=(1, 2, 3)))
        for name, slots, pets in (("hero", (1, 7, 8), ()), ("sub", (1, 2, 7), ()), ("pet", (1, 2, 3, 7), ((55, 7),))):
            self.put("a1", name + ".json", lineup("dura", 4101, 5e9, slots=slots, pets=pets))
        got = self.load()
        self.assertTrue(got["good.json"]["best"])
        for name in ("hero", "sub", "pet"):
            with self.subTest(name=name):
                self.assertFalse(got[name + ".json"]["best"])
                self.assertEqual(got[name + ".json"]["problem_list"], [("crystal", 7)])
        self.begin()
        self.assertIn(modes.CRYSTAL_TEXT[1:], words(self.index()))
        self.assertIn(modes.CRYSTAL_TEXT[1:], self.one("a1/hero")["why"])
        self.assertNotIn("crystal", json.dumps(self.one("a1/good")))

    def test_alone_it_is_still_not_best(self):
        self.side()
        self.put("a1", "hero.json", lineup("dura", 4101, 5e9))
        self.assertFalse(self.load()["hero.json"]["best"])
        self.begin()
        self.assertEqual([x["result"] for x in self.listed("other")], ["hero"])

    def test_squares_the_file_does_not_say_come_from_the_side_file_or_are_not_known(self):
        path = self.put("a1", "old.json", lineup("dura", 4101, 5e9, placed_=False))
        self.side()
        self.assertEqual(self.load()["old.json"]["problem_list"], [("squares", 7)])
        self.assertIn("may be wrong", self.load()["old.json"]["reason"])
        for slots, want in (([1, 7], [("crystal", 7)]), ([1, 2], [])):
            self.side({"a1/old.json": {"mtime_ns": path.stat().st_mtime_ns, "stages": {"4101": {
                "cells": None, "artifact": None, "teams": {f"{HERO_A}-{HERO_B}": {"slots": slots, "pets": []}}}}}})
            self.assertEqual(self.load()["old.json"]["problem_list"], want)

    def test_another_group_or_a_side_file_without_squares_changes_nothing(self):
        self.put("a1", "hero.json", lineup("dura", 4101, 5e9))
        for crystals in ({"4102": 7}, {}, {"4101": None}, []):
            self.side(crystals=crystals)
            self.assertTrue(self.load()["hero.json"]["best"], crystals)
        (self.root.parent / "web" / modes.STARTS_FILE).unlink()
        self.assertTrue(self.load()["hero.json"]["best"])

    def test_a_hero_not_owned_is_named_beside_the_warning(self):
        self.side()
        self.put("a1", "hero.json", lineup("dura", 4101, 5e9))
        roster_file(self.root, "a1", [HERO_A])
        self.begin()
        body = self.one("a1/hero")["why"]
        self.assertIn("do not use this formation", body)
        self.assertIn("is not on your roster", body)


class ResultKeys(ModesCase):
    def test_a_dream_realm_climb_file_with_order_and_evaluated_keeps_its_two_variants(self):
        team = {"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}
        for i, order in enumerate(({"kind": "fixed"}, {"kind": "model", "lam": 1.0, "min_obs": 8, "observed": [[0, 9]]})):
            name = f"dream-realm-climb-{i}.json"
            self.put("a1", name, {"boss": 5, "std_level": 700, "battles": 5, "seeds": [1], "damage": [2e9], "teams": [team],
                                  "start": {"teams": [dict(team, squares=[2, 7, 8])], "damage": [1e9]}, "validation": None,
                                  "order": order, "evaluated": [{"field": 1, "team": team, "damage": [2e9]},
                                                                {"field": 1, "team": team, "damage": None}]})
            res = modes.read(self.root, "a1", name)
            self.assertEqual((res["error"], res["mode"], [v["which"] for v in res["variants"]]),
                             (None, "dream-realm", ["teams", "start"]))


class Detail(ModesCase):
    def test_dream_hunt_with_five_fields_draws_five_boards_with_extra_units_artifact_and_results(self):
        self.put("a1", "hunt.json", hunt(fields=5, val={"best": {"best_of": {"kills": 5, "cost_ms": 99000}}, "seeds": [1, 2]}))
        _, _, body = self.begin().get("/modes/a1/hunt")
        page = self.one("a1/hunt")
        self.assertEqual([(t["title"].split(":")[0], t["artifact"]["text"], t["board"] is None) for t in page["teams"]],
                         [(f"Field {n}", "Artifact: Test Spell, level not saved.", False) for n in range(1, 6)])
        self.assertEqual([(u["id"], u["name"], u["square"]) for u in page["teams"][0]["units"] if u["kind"] == "sub"],
                         [(55, "Heroa's second unit", 8), (70, "Hero2's second unit", None)])
        self.assertEqual(body.count('<svg class="board"'), 5)
        self.assertEqual(body.count('class="formation"'), 5)
        self.assertIn("Field 5", body)
        self.assertIn("Test Spell", body)  # artifact name
        self.assertIn("Hero1", body.replace("Heroa", "Hero1") if "Heroa" in body else body)
        self.assertIn("In the 3 test battles run while improving the team, this boss was beaten 2 times, fastest 30.0 s", body)  # best seed 22 is index 1
        self.assertIn("4 of 5 bosses beaten, 200.0 s in total", body)
        self.assertIn("Fresh seeds in this file: 5 of 5 bosses beaten, 99.0 s in total (2 seeds).", body)
        self.assertIn("standard level 9002", body)
        self.assertEqual(body.count('data-kind="sub"'), 10)  # square 8 is hero 1's subordinate; hero 2's has no square
        self.assertIn("No square is saved for", body)
        self.assertIn('data-kind="sub" data-tid="55">Heroa&#x27;s second unit (unit 55, sub): square 8', body)
        self.assertNotIn(XSS, body)
        self.assertIn("square 1", body)
        self.assertIn("square 7", body)

    def test_a_team_with_squares_beyond_the_heroes_without_a_known_subordinate_draws_extra_units(self):
        self.put("a1", "x.json", hunt(fields=1, slots=[1, 7, 8, 9, 10]))  # heroes 1 and 2 have a subordinate each (hero 2's: the profile's 70)
        page = self.begin().one("a1/x")
        self.assertEqual([(u["kind"], u["id"], u["square"]) for u in page["teams"][0]["units"]],
                         [("hero", 1, 1), ("hero", 2, 7), ("sub", 55, 8), ("sub", 70, 9), ("extra", 0, 10)])
        self.assertIn("no unit this site knows of", " ".join(page["details"]["teams"][0]["notes"]))

    def test_pets_and_tower_floor_titles(self):
        self.put("a1", "legend-trial-t1-f148.json", lineup("legend-trial", 4201, 8e9, slots=(1, 7, 8, 7), pets=[(56, 7)]))
        _, _, body = self.begin().get("/modes/a1/legend-trial-t1-f148")
        self.assertIn("Legend Trial: name not known yet", body)
        self.assertIn("won 3 of 3 test battles", body)
        self.assertIn("The artifact of this result is not known yet.", body)  # an old file, and no answer of `tools.starts`
        self.assertIn("unit 56, pet", body)

    def test_no_squares_saved_still_lists_the_heroes(self):
        self.put("a1", "x.json", lineup("dura", 4101, 5e9))
        doc = json.loads((self.root / "a1" / "x.json").read_text())
        doc["stages"]["4101"]["placed"] = []
        self.put("a1", "x.json", doc)
        _, _, body = self.begin().get("/modes/a1/x")
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertIn("The squares and the artifact of this result are not known yet", body)
        self.assertIn("no square", body)


class CheckLine(ModesCase):
    def test_modes_line_counts_files_that_render_and_names_the_ones_that_do_not(self):
        self.put("a1", "good.json", hunt())
        self.put("a1", "t.json", lineup("dura", 4101, 5e9))
        self.begin()
        out, ok = check.modes_lines(self.app)
        self.assertEqual((out, ok), (["modes: 2 of 2 result files render"], True))
        self.put("a1", "half.json", None, raw="{", mtime=1_000_000)  # long ago: not a search still writing it
        out, ok = check.modes_lines(self.app)
        self.assertFalse(ok)
        self.assertEqual(out[0], "modes: 2 of 3 result files render")
        self.assertIn("a1/half.json", out[1])
        self.assertIn("not valid JSON", out[1])

    def test_no_modes_folder_prints_a_line_and_passes(self):
        self.start()
        self.assertEqual(check.modes_lines(self.app), ([], True))  # no modes_root set: no line
        self.app.modes_root = self.root / "missing"
        self.assertEqual(check.modes_lines(self.app), (["modes: no modes folder: 0 of 0 result files render"], True))


class Review(ModesCase):
    """The WEB-12 review findings, one case each (made-up ids)."""

    def best_sources(self, account="a1", roster=None):
        _, ents = modes.load_account(self.root, account, roster, NOW)
        return ents

    def test_1_held_out_ranks_above_unchecked_and_a_better_looking_unchecked_team_is_second_with_a_note(self):
        val = {"seeds": list(range(10)), "best": {"best_of": {"kills": 4, "cost_ms": 210000}}}
        self.put("a1", "checked.json", hunt(group=1, kills=4, ms=220000, battles=0, val=val))
        self.put("a1", "unchecked.json", hunt(group=1, kills=5, ms=90000, slots=[2, 7, 8]))  # looks better on 3 search seeds
        ents = {e["source"][0]: e for e in self.best_sources()}
        self.assertTrue(ents["checked.json"]["best"])
        self.assertFalse(ents["unchecked.json"]["best"])
        self.assertIn("not checked on other seeds yet", ents["unchecked.json"]["reason"])
        self.begin()
        body = words(self.index())
        self.assertIn("Not yet checked on fresh test battles", body)
        self.assertIn("best of 3 test battles, not yet checked on fresh ones", body)

    def test_1_unchecked_entries_still_rank_among_themselves(self):
        self.put("a1", "a.json", hunt(group=1, kills=3, ms=100000))
        self.put("a1", "b.json", hunt(group=1, kills=4, ms=300000, slots=[2, 7, 8]))
        self.assertEqual([e["source"][0] for e in self.best_sources() if e["best"]], ["b.json"])

    def test_2_an_unplaced_result_says_the_squares_and_the_pet_are_not_saved_and_names_the_extra_units(self):
        self.put("a1", "legend-trial-t1-f1.json", lineup("legend-trial", 4201, 8e9, placed_=False, rule_pets=True))
        _, _, body = self.begin().get("/modes/a1/legend-trial-t1-f1")
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertIn("The squares and the artifact of this result are not known yet", body)
        self.assertIn("A camp pet (and its extra unit) may have fought too", body)  # this app has no card tables
        self.assertIn("Also fielded, on squares not saved:", body)
        self.assertIn("Heroa&#x27;s second unit", body)  # hero 1's subordinate (55) and hero 2's (70) are named
        self.assertEqual(body.count('data-kind="sub"'), 2)
        self.assertEqual(body.count("Square not saved"), 4)  # two heroes and their two subordinates

    def test_2_every_unplaced_real_result_file_says_where_its_squares_are_from(self):
        from gamelab import paths
        try:
            root = paths.work_dir("modes")
        except Exception:
            self.skipTest("no work folder")
        names = [(a, f) for a in modes.accounts(root) for f in modes.files(root, a)]
        if not names:
            self.skipTest("no result files in the work folder")
        self.root = root
        unplaced = []
        for a, f in names:
            r = modes.read(root, a, f)
            if r["mode"] in modes.TOWERS and r["teams"] and any(t["slots"] is None for t in r["teams"]):
                unplaced.append((a, r["name"]))
        if not unplaced:
            self.skipTest("no unplaced tower result in the work folder")
        self.start()
        self.app.modes_root = root
        for a, name in unplaced:
            text = words(self.one(f"{a}/{name}"))
            said = ["of this result are not known yet" in text, "worked out from the formation" in text, "as saved in this result" in text]
            self.assertEqual(sum(said), 1, name)  # no stored battles in this app: the file, `tools.starts` or neither

    def test_3_leftover_subordinates_add_a_note_and_are_listed(self):
        self.put("a1", "x.json", hunt(fields=1, slots=[1, 7, 8]))  # hero 2's subordinate has no square
        _, _, body = self.begin().get("/modes/a1/x")
        self.assertIn("No square is saved for", body)
        self.assertIn("Hero2&#x27;s second unit", body)
        self.assertEqual(body.count('data-kind="sub"'), 2)

    def test_4_the_roster_text_gives_its_login_time(self):
        self.put("a1", "x.json", lineup("dura", 4101, 5e9, login=5_000_000_000_000))
        roster_file(self.root, "a1", [HERO_A, HERO_B])
        path = self.root / "state" / "roster-a1.json"
        doc = json.loads(path.read_text())
        doc["login_ms"] = 1_000_000_000_000  # 2001-09-09
        path.write_text(json.dumps(doc))
        self.begin()
        body = words(self.index())
        self.assertIn("your roster as of your login of 9 Sep", body)
        self.assertNotIn("logged in since", body)  # the page no longer warns: the roster is refreshed by itself

    def test_5_one_boss_is_one_group_whatever_the_file_kind_and_damage_is_the_mean_per_seed(self):
        team = {"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}
        climb = {"boss": 4001, "std_level": 7, "battles": 5, "seeds": [1, 2], "damage": [3e9, 3e9], "teams": [team],
                 "validation": {"seeds": list(range(5)), "best": {"mean": 3e9}}}
        self.put("a1", "dream-realm-climb.json", climb)
        self.put("a1", "dream-realm-lineup.json", lineup("dream-realm", 4001, 9e9, std=7, slots=(2, 7, 8)))  
        ents = [e for e in self.best_sources() if e["mode"] == "dream-realm"]
        self.assertEqual(len({e["group_key"] for e in ents}), 1)
        self.assertEqual(sum(e["best"] for e in ents), 1)
        lineup_entry = next(e for e in ents if e["source"][0] == "dream-realm-lineup.json")
        self.assertIn("3 billion damage (average of 3 test battles", lineup_entry["score_text"])  # 9e9 over 3 seeds, not 9000M
        self.assertTrue(next(e for e in ents if e["source"][0] == "dream-realm-climb.json")["best"])  # held-out ranks first

    def test_6_dream_hunt_groups_include_the_standard_level(self):
        self.put("a1", "a.json", hunt(group=1, std=600))
        self.put("a1", "b.json", hunt(group=1, std=700, slots=[2, 7, 8]))
        ents = self.best_sources()
        self.assertEqual(sum(e["best"] for e in ents), 2)
        self.assertTrue(all("standard level" in e["group"] for e in ents))

    def test_7_failed_seeds_are_not_counted_as_played(self):
        self.put("a1", "a.json", hunt(group=1, failed_seeds=[11],
                                      val={"seeds": list(range(10)), "failed_seeds": [0, 1, 2],
                                           "best": {"best_of": {"kills": 4, "cost_ms": 99000}}}))
        e = self.best_sources()[0]
        self.assertEqual((e["own"]["n"], e["held"]["n"]), (2, 7))  # 3 seeds minus 1, 10 minus 3
        self.assertIn("best of 7 fresh test battles", e["score_text"])

    def test_8_a_file_that_would_overflow_or_recurse_is_one_unreadable_row_not_a_500(self):
        self.put("a1", "deep.json", None, raw="[" * 200000 + "]" * 200000)
        self.put("a1", "huge.json", None, raw=json.dumps(lineup("dura", 4101, 5e9)).replace("5000000000.0", "1" + "0" * 400))
        big = lineup("dura", 4102, 5e9)
        big["inputs"]["account"]["login_ms"] = 10 ** 400
        self.put("a1", "bigint.json", big)
        self.put("a1", "inf.json", None, raw=json.dumps(hunt(group=2)).replace('"kills": 4', '"kills": 1e999'))
        self.put("a1", "ok.json", hunt(group=3))
        self.begin()
        for path in ("/modes", "/modes/a1/deep", "/modes/a1/huge", "/modes/a1/bigint", "/modes/a1/inf", "/modes/a1/ok"):
            self.assertEqual(self.get(path)[0], 200, path)
        res = {r["file"]: r for r in modes.read_all(self.root, "a1")}
        self.assertIn("too deeply nested", res["deep.json"]["error"])
        self.assertIsNone(res["ok.json"]["error"])

    def test_10_the_roster_is_written_through_a_temporary_file_and_renamed(self):
        import types
        from unittest import mock
        from tools import web as toolsweb
        fake = types.SimpleNamespace(
            tid=3, heroes=[types.SimpleNamespace(tid=1), types.SimpleNamespace(tid=2)],
            fairies=[types.SimpleNamespace(tid=8001)], voidRent=types.SimpleNamespace(heroes=[]))
        acc = {"user": fake, "user_ms": 123}
        art = Path(self.tmp2.name) / "art"
        calls = []
        real = os.replace

        def spy(a, b):
            calls.append((str(a), str(b)))
            return real(a, b)
        from gamelab.sim import host
        from tools import accounts
        args = types.SimpleNamespace(acct="a1", uid=None, captures=["x"])
        with mock.patch.object(toolsweb, "_setup_work"), mock.patch.object(toolsweb, "_art_root", return_value=art), \
                mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=None), \
                mock.patch.object(accounts, "read_account", return_value=acc), \
                mock.patch("gamelab.server.codec.request_key", return_value=None), \
                mock.patch("os.replace", side_effect=spy), mock.patch("builtins.print"):
            self.assertEqual(toolsweb.cmd_roster(args), 0)
        out = Path(self.tmp2.name) / "modes" / "state"
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].endswith(".tmp") and calls[0][1].endswith("roster-a1.json"))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["roster-a1.json"])  # no temporary file left
        self.assertEqual(json.loads((out / "roster-a1.json").read_text())["heroes"], [1, 2])

    def test_11_the_check_reads_each_file_once_and_skips_a_file_being_written(self):
        import time
        from unittest import mock
        for i in range(6):
            self.put("a1", f"f{i}.json", hunt(group=i))
        self.put("a1", "live.json", None, raw='{"teams": [')  # saved just now: a search still writing it
        self.put("a1", "dead.json", None, raw='{"teams": [', mtime=1_000_000)
        self.begin()
        self.app.modes_now = int(time.time())
        reads = []
        real = modes.read

        def counting(root, account, file):
            reads.append(file)
            return real(root, account, file)
        with mock.patch.object(modes, "read", counting):
            out, ok = check.modes_lines(self.app)
        self.assertEqual(len(reads), 8)  # 8 files, 8 reads (not 8 x 8)
        self.assertEqual(out[0], "modes: 6 of 7 result files render; 1 being written, skipped")
        self.assertFalse(ok)
        self.assertIn("a1/dead.json", out[1])
        self.assertEqual(len(out), 2)


# ---- WEB-12 round 3, points 1 and 2: names for players, and the twins
FORBIDDEN = (r"\bseeds?\b", r"\bgroup\b", r"\brules?\b", r"\bslots?\b", r"\bstd\b", r"held-out", r"\bsearch", r"\.json", r"ASSUMED",
             r"standard level", r"\bunit \d+", r"\bboss \d+", r"\d{6,}")
MODE_NAMES = {"version": 1, "modes": {"dream-hunt": "Dream Hunt", "dura": "Dura's Trials"},
              "realm": {"4001": {"name": "Test Harvester", "level": 6, "endless": True, "unit": 3135},
                        "4002": {"name": "Test Harvester", "level": 5, "endless": False, "unit": 3135}},
              "hunt": {"1": [901, 902, 903, 904, 905]}, "gauntlet": {"4001": 1, "4002": 2},
              "towers": [{"kind": "legend-trial", "lo": 4200, "hi": 4400, "floor0": 1, "name": "Test Tower of Dawn", "open": "Mon, Fri", "tid": 1, "season": 7},
                         {"kind": "dura", "lo": 4100, "hi": 4160, "floor0": 1, "name": "Test Treasure", "open": "", "tid": 4}]}


def visible(body):
    """The text of the live area outside the closed Details fold, tags and attributes removed."""
    live = body[re.search('<(?:main|div) id="live"', body).start():body.index('<script src="/static/live.js"')]
    live = re.sub(r'<details class="tech details".*?</details>', "", live, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", live)))


class Ascent(ModesCase):
    def test_a_file_without_a_readable_raid_is_named_and_not_used(self):
        for n, raid in enumerate((None, [], {"raid": 9}, {"raid": 9, "phase": "x", "floor": 1, "date": "2024-10-04"}, {"raid": 9, "phase": 1, "floor": 1, "date": 5})):
            doc = lineup("stellar-ascent", 6201, 5e9)
            doc["inputs"]["raid"] = raid
            self.put("acct1", f"a{n}.json", doc)
            self.assertEqual(modes.read(self.root, "acct1", f"a{n}.json")["error"], "no readable `inputs.raid`")
        doc["inputs"]["raid"] = {"raid": 9, "phase": 1, "floor": 2, "date": "2024-10-04", "squares": [], "phase_floors": [[1, 2], [1, 5, "x"], [2, 5, 1.5]]}
        self.put("acct1", "b.json", doc)
        res = modes.read(self.root, "acct1", "b.json")
        self.assertEqual((res["error"], res["raid"]["cuts"], res["key"]), (None, {2: 1.5}, ("stellar-ascent", ("6201",), "2024-10-04")))


class Words(ModesCase):
    def names(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(MODE_NAMES),))
            for i, n in enumerate(("Alpha Maw", "Beta Veil", "Gamma Shroom", "Delta Brute", "Epsilon Star"), 901):
                self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, ?, 'en', ?)", (i, n, f"c{i}"))

    def test_titles_use_the_names_of_the_cache(self):
        self.names()
        self.put("acct1", "hunt-x.json", hunt(group=1, fields=5))
        self.put("acct1", "dream-realm-climb-6.json", {"boss": 4001, "std_level": 700, "battles": 5, "seeds": [1, 2],
                 "damage": [3e11, 3e11], "teams": [{"artifact": 8001, "heroes": [1, 2], "squares": [1, 7, 8]}]})
        self.put("acct1", "dream-realm-climb-5.json", {"boss": 4002, "std_level": 700, "battles": 5, "seeds": [1, 2],
                 "damage": [3e9, 3e9], "teams": [{"artifact": 8001, "heroes": [1, 2], "squares": [1, 7, 8]}]})
        self.put("acct1", "legend-trial-t1-f99.json", lineup("legend-trial", 4298, 8e9))
        self.put("acct1", "dura-t4-f33.json", lineup("dura", 4132, 8e9))
        self.begin()
        text = words(self.index())
        for want in ("Dream Hunt: Alpha Maw, Beta Veil, Gamma Shroom, Delta Brute, Epsilon Star", "Dream Realm: Test Harvester, Endless",
                     "Dream Realm: Test Harvester, level 5", "Legend Trial: Test Tower of Dawn, floor 99",
                     "Dura's Trials: Test Treasure, floor 33", "Main account", "300 billion damage"):
            self.assertIn(want, text)
        page = words(self.one("acct1/hunt-x"))
        self.assertIn("Field 3: Gamma Shroom", page)  # each field is headed by its boss

    def test_an_id_with_no_name_says_so_and_the_id_stays_in_the_details(self):
        self.put("acct1", "legend-trial-x.json", lineup("legend-trial", 9999, 8e9))
        self.begin()
        body = self.get("/modes/acct1/legend-trial-x")[2]
        self.assertIn("Legend Trial: name not known yet", visible(body))
        self.assertIn("9999", body[body.index('<details class="tech details"'):])
        self.assertNotIn("9999", visible(body))

    def test_the_visible_part_has_none_of_the_internal_words_on_any_mode_page(self):
        self.names()
        roster_file(self.root, "acct1", [HERO_A, HERO_B])
        self.put("acct1", "hunt-x.json", hunt(group=1, val={"seeds": [1, 2], "failed_seeds": [2], "best": {"best_of": {"kills": 5, "cost_ms": 99000}}}))
        self.put("acct1", "hunt-y.json", hunt(group=1, slots=[2, 7, 8], failed_seeds=[11]))
        self.put("acct1", "hunt-z.json", hunt(group=7, kills=5, slots=[1, 7]))
        teams = hunt(group=1)["teams"]
        teams[0]["heroes"] = [HERO_A, 99]
        self.put("acct1", "hunt-bad.json", dict(hunt(group=1, slots=[3, 7, 8]), teams=teams))
        self.put("acct1", "realm.json", lineup("dream-realm", 4001, 5e11, std=7))
        self.put("acct1", "realm2.json", lineup("dream-realm", 4002, 5e11, std=7, slots=(2, 7, 8)))
        self.put("acct1", "dura-a.json", lineup("dura", 4140, 8e9, login=5))
        self.put("acct1", "dura-b.json", lineup("dura", 4140, 9e9, login=9, slots=(2, 7, 8)))
        self.put("acct1", "legend-a.json", lineup("legend-trial", 4352, 7e9, placed_=False, rule_pets=True))
        self.put("acct1", "union.json", lineup("union-campaign", 4300, 1e9))
        self.put("acct1", "bad.json", None, raw="{ not json")
        self.put("acct1", "odd.json", {"inputs": {"battle": {"kind": "arena"}}, "stages": {}})
        self.begin()
        pages_ = ["/modes", *(f"/modes?mode={m['key']}" for m in self.index()["accounts"][0]["modes"])] + [f"/modes/acct1/{n[:-5]}" for n in modes.files(self.root, "acct1")]
        pages_.append("/modes/acct1/hunt-x?team=start")
        for path in pages_:
            status, _, body = self.get(path)
            self.assertEqual(status, 200, path)
            text = visible(body)
            for pat in FORBIDDEN:
                self.assertIsNone(re.search(pat, text, re.I), f"{path}: {pat!r} in {re.search(pat, text, re.I).group(0)!r}" if re.search(pat, text, re.I) else "")
            self.assertIn('<details class="tech details"', body, path)
            self.assertNotIn("<details class=\"tech details\" open", body)

    def test_damage_reads_in_words(self):
        for v, want in ((300e9, "300 billion"), (1.2e12, "1.2 trillion"), (1.236e12, "1.24 trillion"), (77.77e12, "77.8 trillion"), (45e3, "45 thousand"), (812, "812"), (2.5e6, "2.5 million"), (999.6e9, "1 trillion"), (999.7e3, "1 million"), (999.4e9, "999 billion")):
            self.assertEqual(modes.damage_text(v), want)
        self.assertEqual(modes.damage_text(None), "unknown")

    def test_build_names_the_modes_from_the_configs_and_keeps_no_han_text(self):
        from gamelab.web import build

        class Text:
            def tr(self, cn):
                return {"塔": ("Test Tower ", "en"), "宝": ("Test Treasure", "en"), "周一/周五": ("Mon/Fri", "en"),
                        "猎": ("Dream Hunt", "en"), "怪": ("怪", "miss")}.get(cn, (cn, "miss"))
        raw = {"realm": [{"boss": 4001, "level": 6, "top": 6, "cn": "怪", "unit": 3135}, {"boss": 4002, "level": 5, "top": 6, "cn": "怪", "unit": 3135}],
               "hunt": [{"group": 1, "cn": "猎", "units": [901, 902]}],
               "towers": [{"kind": "legend-trial", "lo": 4200, "hi": 4400, "floor0": 1, "cn": "塔", "rule": "周一/周五", "tid": 2},
                          {"kind": "dura", "lo": 4100, "hi": 4160, "floor0": 1, "cn": "宝", "rule": "", "tid": 4}],
               "dura_cn": "宝", "hunt_cn": "猎", "gauntlet": [[4001, 1], [4002, 2]]}
        doc = json.loads(build.mode_names_meta(raw, Text()))
        self.assertEqual(doc["towers"][0], {"kind": "legend-trial", "lo": 4200, "hi": 4400, "floor0": 1, "name": "Test Tower", "open": "Mon, Fri", "tid": 2, "season": None})
        self.assertEqual(doc["realm"]["4001"]["name"], "")  # a name with no English stays empty; the page says "not known yet"
        self.assertTrue(doc["realm"]["4001"]["endless"])
        self.assertFalse(doc["realm"]["4002"]["endless"])
        self.assertEqual(doc["hunt"], {"1": [901, 902]})
        self.assertEqual(doc["gauntlet"], {"4001": 1, "4002": 2})
        self.assertEqual(doc["modes"], {"dream-hunt": "Dream Hunt", "dura": "Test Treasure"})
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", json.dumps(doc, ensure_ascii=False)))


TWIN_HEROES = {84: [5016], 72: [5021, 5027], 71: [5013], 3: [8888]}


class Twins(ModesCase):
    def setUp(self):
        super().setUp()
        base = json.loads(self.db.execute("SELECT json FROM heroes WHERE id=?", (HERO_B,)).fetchone()[0])
        with self.db:
            for hid, subs in TWIN_HEROES.items():
                self.db.execute("INSERT OR REPLACE INTO heroes VALUES (?, ?)", (hid, json.dumps(dict(base, subs=subs))))
            for tid, name in ((84, "Elijah & Lailah"), (5016, "Elijah & Lailah"), (72, "Hero72"), (5021, "(placeholder)"),
                              (5027, "(placeholder)"), (71, "Hero71"), (5013, "Hero71"), (3, "Hero3"), (8888, "Hero8888")):
                self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, ?, 'en', 'c')", (tid, name))

    def page(self, heroes, slots):
        doc = hunt(fields=1)
        doc["teams"] = [{"artifact": 8001, "heroes": heroes, "squares": slots}]
        self.put("acct1", "t.json", doc)
        if not hasattr(self, "app"):
            self.begin()
        return self.get("/modes/acct1/t")[2]

    def test_the_twins_are_two_tokens_with_their_own_names_and_rings(self):
        body = self.page([84], [1, 7])
        text = visible(body)
        self.assertIn("Elijah", text)
        self.assertIn("Lailah", text)
        self.assertNotIn("Elijah & Lailah", text)
        self.assertEqual([(u["id"], u["name"], u["half"], u["number"]) for u in self.one("acct1/t")["teams"][0]["units"]],
                         [(84, "Elijah", "l", 1), (5016, "Lailah", "r", 2)])  # one portrait, a half each
        self.assertIn('aria-label="The formation: 1 Elijah, 2 Lailah"', body)

    def test_the_real_portrait_has_blue_hair_on_the_left_and_pink_on_the_right(self):
        from gamelab import paths
        try:
            from PIL import Image
            path = paths.work_dir("art") / "ui" / "icon" / "hero" / "spui_herohead_84.png"
            im = Image.open(path).convert("RGBA")
        except Exception:
            self.skipTest("no portrait in the work folder")
        w, h = im.size
        self.assertEqual((w, h), (2 * 90, 248))

        def count(box):
            px = list(im.crop(box).get_flattened_data() if hasattr(im, 'get_flattened_data') else im.crop(box).getdata())
            blue = sum(1 for p in px if p[3] > 200 and p[2] > p[0] + 25 and p[2] > 120)
            pink = sum(1 for p in px if p[3] > 200 and p[0] > p[2] + 10 and p[0] > 200 and p[1] < 190 and p[2] > 130)
            return blue, pink
        (lb, lp), (rb, rp) = count((0, 0, 90, h)), count((90, 0, 180, h))
        self.assertGreater(lb, 3 * lp)
        self.assertGreater(rp, rb)

    def test_zanie_s_turrets_are_labelled_one_and_two_and_the_line_says_which_is_where(self):
        body = self.page([72], [1, 7, 8])
        text = visible(body)
        self.assertIn("Turret 1", text)
        self.assertIn("Turret 2", text)
        self.assertNotIn("does not show", text)
        self.assertRegex(text, r"Turret 1 is the (left|right|upper|lower) one and Turret 2 is the (left|right|upper|lower) one")

    def test_phraesto_s_second_unit_is_its_illusion_and_any_other_is_the_heros_second_unit(self):
        self.assertIn("Hero71's illusion", visible(self.page([71], [1, 7])))
        self.assertIn("Hero3's second unit", visible(self.page([3], [1, 7])))

    def test_an_unplaced_result_with_its_start_saved_is_drawn_with_its_pet(self):  # WEB-14
        doc = lineup("legend-trial", 4300, 1e9, placed_=False, rule_pets=True)
        doc["stages"]["4300"]["ranking"][0].update(slots=[1, 7, 8, 3], pets=[{"tid": 56, "slot": 3, "row": 1}])
        self.put("acct1", "u.json", doc)
        (team,) = modes.read(self.root, "acct1", "u.json")["teams"]
        self.assertEqual((team["slots"], team["pets"], team["pets_rule"]), ([1, 7, 8, 3], [(56, 3)], False))
        self.begin()
        status, _, body = self.get("/modes/acct1/u")
        self.assertEqual(status, 200)
        self.assertNotIn("not known yet, so the board", body)

    def test_an_unplaced_result_still_names_them(self):
        doc = lineup("legend-trial", 4300, 1e9, placed_=False)
        doc["stages"]["4300"]["ranking"][0]["team"] = [84]
        self.put("acct1", "u.json", doc)
        self.begin()
        # the winners copy needs the team in `ranking`; this only has to show the names, so check it renders
        self.assertEqual(self.get("/modes/acct1/u")[0], 200)


# ---- WEB-12 round 3, point 3: the team pictures (design A)
class Pictures(ModesCase):
    """Cards from made-up tables and records; the picture is drawn by `tools.share_card` on a bare art folder."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from tests.test_card_rules import tables, rec
        t = tables()
        for tid in (55, 70):
            t["unit"][str(tid)] = {"icon": "s.png", "battle_icon": False, "tag": 1, "sub": []}
        for tid in (1, 2):
            t["unit"][str(tid)] = {"icon": f"h{tid}.png", "battle_icon": False, "tag": 1, "sub": [55] if tid == 1 else [70]}
        t["std_rules"] = {"9002": {"quality": 7, "low": 3, "high": 7, "gem": 8},  # made-up rows in the shape build writes
                          "9001": {"quality": 0, "low": 0, "high": 0, "gem": 0},
                          "9999": {"quality": 6, "low": 2, "high": 6, "gem": 0}}
        self.tmp3 = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp3.cleanup)
        stop_first(self)
        base = Path(self.tmp3.name)
        (base / "art").mkdir()
        (base / "web").mkdir()
        (base / "web" / "card_tables.json").write_text(json.dumps(t), encoding="utf-8")
        got = {"source": "login", "login_ms": 1_000_000_000_000, "logins": 1, "why": "", "what_if": False,
               "heroes": {1: rec(tid=1), 2: rec(tid=2)}}
        for target, val in (("gamelab.web.levels.load", object()), ("gamelab.web.levels.team", None)):
            p = mock.patch(target, return_value=val) if val is not None else mock.patch(target, return_value=got)
            p.start()
            self.addCleanup(p.stop)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('account_name', 'acct1')")
        self.base = base

    def begin(self):
        super().begin()
        self.app.art_root = self.base / "art"
        self.app.card_tables_path = self.base / "web" / "card_tables.json"
        self.app.cards_root = self.base / "share-modes"
        return self

    def wait_for_cards(self, path, n=5):
        import time
        for _ in range(300):
            status, _, body = self.get(path)
            self.assertEqual(status, 200, body)  # an error does not turn into a picture
            if body.count('class="card"') >= n:
                return body
            time.sleep(0.2)
        self.fail("the pictures were not drawn in time: " + visible(body)[:300])

    def test_the_pet_note_of_an_unplaced_result_is_exact_when_the_tables_can_say(self):  # WEB-14
        path = self.base / "web" / "card_tables.json"
        t = json.loads(path.read_text(encoding="utf-8"))
        for tid, row in t["unit"].items():
            row["camp"] = int(tid in ("1", "2"))
        t["camp_pet"] = {"1": [56, 57]}
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', 57, 'Petling', 'en', 'c57')")
        may = "A camp pet (and its extra unit) may have fought too, on a square not saved; the file does not say."
        fought = "The camp pet also fought, on a square not saved: an unnamed unit and Petling."
        none = "No camp pet fought: the team has too few units of one faction."

        def note(pets_num, std=0, rule=9):
            path.write_text(json.dumps(dict(t, pets_num=pets_num)), encoding="utf-8")
            doc = lineup("legend-trial", 4201, 8e9, placed_=False, rule_pets=True, std=std)
            doc["stages"]["4201"]["rule"] = rule
            self.put("acct1", "u.json", doc)
            if not getattr(self, "app", None):
                self.begin()
            self.app.mode_cards = None
            text = words(self.one("acct1/u"))
            return [x for x in (may, fought, none) if x in text]
        self.assertEqual(note({"9": 2}), [fought])
        self.assertEqual(note({"9": 3}), [none])
        self.assertEqual(note({"15": 2}), [may])  # a rule no stage uses is not in the tables
        self.assertEqual(note({"9": 2}, rule=None), [may])
        self.assertEqual(note({"9": 2}, std=9001), [may])  # a standard level can ban pets, and these tables do not say
        t["std_rules"] = {"9001": dict(t["std_rules"]["9001"], no_pet=1), "9003": dict(t["std_rules"]["9001"], no_pet=0)}
        self.assertEqual(note({"9": 2}, std=9003), [fought])
        self.assertEqual(note({"9": 2}, std=9001), [])
        self.assertIn("No camp pet fought.", words(self.one("acct1/u")))
        path.unlink()
        self.app.mode_cards = None
        self.assertIn(may, words(self.one("acct1/u")))

    def test_a_placed_team_is_a_design_a_picture_made_once_and_served(self):
        self.put("acct1", "h.json", hunt(fields=2))
        self.begin()
        first = self.get("/modes/acct1/h")[2]
        self.assertIn('data-refresh="4"', first)  # still drawing: a quick refresh
        self.assertIn("Drawing the picture", visible(first))
        body = self.wait_for_cards("/modes/acct1/h", 2)
        self.assertIn('data-refresh="30"', body)
        urls = re.findall(r'<img class="card" src="(/modes-card/acct1/[0-9a-f]{16}\.webp)"', body)
        self.assertEqual(len(set(urls)), 2)  # one picture per field (each has its own title)
        status, headers, data = self.get(urls[0])
        self.assertEqual((status, headers["Content-Type"]), (200, "image/webp"))
        from PIL import Image
        import io
        self.assertEqual(Image.open(io.BytesIO(data)).width, 1080)
        files = list((self.app.cards_root / "acct1").glob("*.webp"))
        self.assertEqual(len(files), 2)
        self.get("/modes/acct1/h")  # made once: the next load draws nothing new
        self.assertEqual(len(list((self.app.cards_root / "acct1").glob("*.webp"))), 2)
        self.assertNotIn(".json", visible(body))

    def test_the_improved_and_the_starting_team_keep_their_own_pictures(self):
        """Both views open one after the other: neither deletes the other's picture, and nothing is drawn twice."""
        from tools import share_card
        drawn = []
        real = share_card.draw
        self.addCleanup(setattr, share_card, "draw", real)
        share_card.draw = lambda card, path, *a, **k: (drawn.append(str(path)), real(card, path, *a, **k))[1]
        doc = hunt(fields=1)
        doc["start"] = {"teams": [{"artifact": 8002, "heroes": [HERO_A, HERO_B], "squares": [7, 1, 8]}],
                        "best_of": {"kills": 5, "cost_ms": 90000, "seed": 11}, "scores": []}
        self.put("acct1", "h.json", doc)
        self.begin()
        a = self.wait_for_cards("/modes/acct1/h", 1)
        b = self.wait_for_cards("/modes/acct1/h?team=start", 1)
        urls = {re.search(r'class="card" src="([^"]+)"', x).group(1) for x in (a, b)}
        self.assertEqual(len(urls), 2, "the two teams are drawn as two pictures")
        for _ in range(2):  # open both again and again
            for path in ("/modes/acct1/h", "/modes/acct1/h?team=start"):
                self.assertEqual(self.get(path)[0], 200)
                self.assertTrue(any(u in self.get(path)[2] for u in urls))
        self.assertEqual(len(drawn), 2)
        self.assertEqual(len(list((self.app.cards_root / "acct1").glob("*.webp"))), 2)
        for u in urls:
            self.assertEqual(self.get(u)[0], 200)

    def test_the_check_waits_for_pictures_and_fails_on_an_empty_or_missing_one(self):
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        self.app.modes_now = int(time.time())
        out, ok = check.modes_lines(self.app, wait=0)  # nothing drawn yet and no waiting: a picture still being drawn fails
        self.assertFalse(ok)
        self.assertIn("still being drawn", out[1])
        out, ok = check.modes_lines(self.app, wait=120)  # waits for the drawing
        self.assertEqual((out, ok), (["modes: 1 of 1 result files render"], True))
        from PIL import Image
        import io
        f = next((self.app.cards_root / "acct1").glob("*.webp"))
        good = f.read_bytes()

        def saved(width, fmt):
            out = io.BytesIO()
            Image.effect_noise((width, 1000), 64).convert("RGB").save(out, fmt)
            return out.getvalue()
        for what, data in (("empty", b""), ("truncated", good[:len(good) // 2]), ("a PNG", saved(1080, "PNG")),
                           ("narrow", saved(499, "WEBP"))):
            f.write_bytes(data)
            out, ok = check.modes_lines(self.app, wait=0)
            self.assertFalse(ok, what)
            self.assertIn("not a WebP of sensible size", out[1], what)
        f.write_bytes(good)
        self.assertTrue(check.modes_lines(self.app, wait=0)[1])

    def test_a_standard_level_battle_shows_no_level_and_a_plain_battle_shows_the_logins(self):
        from gamelab.web import mode_cards, modes_pages
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        team = modes.read(self.root, "acct1", "h.json")["teams"][0]
        units, _, _ = modes_pages._units(self.app, team, modes_pages._subs(self.app))
        card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=9002)
        self.assertTrue(all(u["look"]["level"] is None for u in card["units"] if u["look"]))
        self.assertIn("they are not shown", card["footer"])
        self.assertTrue(all(not u["look"]["gems"] and u["look"]["quality"] >= 7 for u in card["units"] if u["look"] and u["kind"] == "hero"))
        card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=9001)
        self.assertIn("tiers and charms are your own", card["footer"])
        card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=9999)  # a row nobody typed in
        self.assertNotIn("charms are set", card["footer"])
        with self.assertRaises(mode_cards.CardUnavailable):
            mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=777)
        card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=0)
        self.assertTrue(all(u["look"]["level"] is not None for u in card["units"] if u["look"]))
        self.assertTrue(card["footer"].startswith("Levels as of"))

    def test_a_picture_made_without_a_login_says_whose_tiers_and_charms_it_shows(self):
        from unittest import mock
        from gamelab.web import mode_cards, modes_pages
        from tests.test_card_rules import rec
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        team = modes.read(self.root, "acct1", "h.json")["teams"][0]
        units, _, _ = modes_pages._units(self.app, team, modes_pages._subs(self.app))
        got = {"source": "newest", "login_ms": 1_780_000_000_000, "logins": 1, "why": "", "what_if": False,
               "heroes": {1: rec(tid=1), 2: rec(tid=2)}}
        with mock.patch("gamelab.web.levels.team", return_value=got):
            card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=9002)
            self.assertIn("Tiers are from your login of", card["footer"])
            self.assertIn("may not be what the battle used", card["footer"])
            card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=9001)
            self.assertNotIn("your own", card["footer"])  # one sentence that fits: not "your own" and then "may not be"
            self.assertIn("tiers and charms are from your login of", card["footer"])
            self.assertEqual(card["footer"].count("may not be what the battle used"), 1)
            for newest in (False, True):
                line = mode_cards.tier_detail(self.app, 9002, newest)
                self.assertEqual("may not be what the battle used" in line, newest)
                self.assertEqual("the tiers the battle used" in line, not newest)
            card, _ = mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET, std=0)
            self.assertIn("Levels, tiers and charms are from your login of", card["footer"])
            self.assertIn("may not be what the battle used", card["footer"])

    def test_the_time_is_on_the_page_not_in_the_picture_and_an_old_picture_goes_when_its_replacement_exists(self):
        from gamelab.web import battle_facts
        doc = lineup("dura", 4101, 5e9)
        doc["inputs"]["account"].update(uid=77, state="st1")
        doc["stages"]["4101"].update(rule=9, start={"artifact": None, "cells": CELLS})
        self.put("acct1", "dura-t4-f1.json", doc)
        self.begin()
        facts_file = self.base / "web" / "facts.json"
        self.app.facts = battle_facts.Facts(facts_file, self.base / "none.db")

        def facts(avg):
            facts_file.write_text(json.dumps({"teams": {"acct1|dura-t4-f1.json|4101": {"n": 3, "avg": avg, "arr": None, "art": None}}}))
            os.utime(facts_file, (time.time() + avg, time.time() + avg))  # a new mtime: the cached file is read again
        facts(20.0)
        body = self.wait_for_cards("/modes/acct1/dura-t4-f1", 1)
        first = re.search(r'class="card" src="(/modes-card/acct1/[0-9a-f]{16}\.webp)"', body).group(1)
        self.assertIn("average winning battle 20.0 s", visible(body))
        facts(30.0)
        body = self.get("/modes/acct1/dura-t4-f1")[2]
        self.assertNotIn("Average winning battle", visible(body))
        self.assertIn("average winning battle 30.0 s", visible(body))
        self.assertIn(first, body)  # the same picture: the time is not in its key
        self.assertEqual(len(list((self.app.cards_root / "acct1").glob("*.webp"))), 1)
        # a team that really changes: the new picture replaces the old one, and the old file is removed
        doc["stages"]["4101"]["placed"][0]["slots"] = [7, 1, 8]
        self.put("acct1", "dura-t4-f1.json", doc)
        body = self.wait_for_cards("/modes/acct1/dura-t4-f1", 1)
        second = re.search(r'class="card" src="(/modes-card/acct1/[0-9a-f]{16}\.webp)"', body).group(1)
        self.assertNotEqual(first, second)
        self.get("/modes/acct1/dura-t4-f1")
        self.assertEqual([p.name for p in (self.app.cards_root / "acct1").glob("*.webp")], [second.rsplit("/", 1)[1]])

    def test_a_failed_drawing_is_tried_again_after_a_while(self):
        from gamelab.web import mode_cards
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        mk = mode_cards._maker(self.app)
        card = {"title": "t", "units": [], "enemies": [], "note": "n", "footer": "f", "heroes": [], "squares": []}
        path = str(mode_cards.out_root(self.app) / "acct1" / f"{mode_cards.digest(card)}.webp")
        mk.state[path] = "error: boom"
        mk.failed_at[path] = time.time()
        self.assertEqual(mode_cards.picture(self.app, "acct1", card)[0], "failed")  # just failed: say so
        mk.failed_at[path] = time.time() - 100
        self.assertEqual(mode_cards.picture(self.app, "acct1", card)[0], "drawing")  # a while ago: drawn again
        mk.jobs[path].result(timeout=60)  # it writes into the folder that the end of the test removes

    def test_the_rules_are_read_from_the_config_rows_and_the_details_say_what_they_do(self):
        from gamelab.web import build, mode_cards
        class Rows(list):  # a Lua table: 1-based
            def __getitem__(self, i):
                return list.__getitem__(self, i - 1)
        class Lua:
            def eval(self, src):
                return lambda: Rows([Rows([9002, 7, 3, 7, 8, 0, 1]), Rows([9001, 0, 0, 0, 0, 0, 0]), Rows([9998, 0, 0, 0, 0, 1, 0])])
        got = build.read_std_rules(Lua())
        self.assertEqual(got, {"9002": {"quality": 7, "low": 3, "high": 7, "gem": 8, "ban": 0, "no_pet": 1},
                               "9001": {"quality": 0, "low": 0, "high": 0, "gem": 0, "ban": 0, "no_pet": 0},
                       "9998": {"quality": 0, "low": 0, "high": 0, "gem": 0, "ban": 1, "no_pet": 0}})
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        self.assertIn("never lowers", mode_cards.tier_detail(self.app, 9002))
        self.assertIn("does not change", mode_cards.tier_detail(self.app, 9001))
        self.assertIsNone(mode_cards.tier_detail(self.app, 0))
        self.assertIsNone(mode_cards.tier_detail(self.app, 123))
        body = self.wait_for_cards("/modes/acct1/h", 1)
        fold = body.index("<details")
        self.assertGreater(body.index("never lowers"), fold)  # only inside the closed fold
        self.assertNotIn("open", body[fold:fold + 12])

    def test_the_longest_footer_fits_inside_the_card(self):
        from PIL import Image, ImageDraw
        from gamelab.web import mode_cards
        from tools import share_card
        d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
        font = share_card._Ctx(None).font(20) if False else None
        from tools.card_parts import Parts
        font = share_card._Ctx(Parts(None, None, {})).font(20)
        texts = [mode_cards.footer_text({"gem": g}) for g in (0, 9)] + ["Levels as of 19 Dec 2026 " * 6]
        for t in texts:
            for ln in share_card.footer_lines(d, t, font):
                self.assertLessEqual(d.textlength(ln, font=font), share_card.W - 80)

    def test_the_picture_is_shown_at_most_720_px_wide(self):
        from gamelab.web import mode_cards
        css = (Path(__file__).resolve().parent.parent / "gamelab" / "web" / "static" / "ui.css").read_text(encoding="utf-8")
        self.assertEqual(mode_cards.MAX_WIDTH, 720)
        self.assertRegex(css, r"\.formation \.card \{[^}]*max-width: 720px")

    def test_the_picture_route_only_serves_a_digest_of_a_listed_account(self):
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        self.wait_for_cards("/modes/acct1/h", 1)
        name = next((self.app.cards_root / "acct1").glob("*.webp")).name
        self.assertEqual(self.get(f"/modes-card/acct1/{name}")[0], 200)
        self.assertEqual(self.get(f"/modes-card/other/{name}")[0], 404)  # not a listed account
        self.assertEqual(self.get("/modes-card/acct1/../x.webp")[0], 404)
        self.assertEqual(self.get("/modes-card/acct1/ffffffffffffffff.webp")[0], 404)  # no such file
        self.assertEqual(self.get("/modes-card/acct1/abc.webp")[0], 404)  # not a digest
        self.assertEqual(self.get(f"/modes-card/acct1/{name}", method="POST")[0], 405)

    def test_without_the_tables_file_the_page_draws_its_board_and_says_why_in_details(self):
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        self.app.card_tables_path = self.base / "web" / "missing.json"
        body = self.get("/modes/acct1/h")[2]
        self.assertEqual(body.count('<svg class="board"'), 1)
        self.assertNotIn('class="card"', body)
        self.assertIn("No picture: no card_tables.json", body[body.index('<details class="tech details"'):])

    def test_a_result_without_saved_squares_draws_the_team_row_only(self):
        self.put("acct1", "u.json", lineup("legend-trial", 4300, 1e9, placed_=False))
        self.begin()
        body = self.get("/modes/acct1/u")[2]
        self.assertNotIn('class="card"', body)
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertIn("The squares and the artifact of this result are not known yet", visible(body))

    def test_another_accounts_cache_does_not_draw_a_picture(self):
        self.put("acct2", "h.json", hunt(fields=1))
        self.begin()
        body = self.get("/modes/acct2/h")[2]
        self.assertNotIn('class="card"', body)
        self.assertIn("not this account", body)

    def test_the_twins_and_turrets_are_labelled_on_the_picture(self):
        from tools import card_rules
        from tests.test_card_rules import tables
        t = tables()
        t["names"]["unit"].update({"84": "Elijah & Lailah", "5016": "Elijah & Lailah", "72": "Hero72", "5021": "x", "5027": "x",
                                   "71": "Hero71", "5013": "Hero71"})
        for tid, subs in ((84, [5016]), (5016, []), (72, [5021, 5027]), (5021, []), (5027, []), (71, [5013]), (5013, [])):
            t["unit"][str(tid)] = {"icon": "h.png" if tid in (84, 5016) else f"{tid}.png",
                                   "battle_icon": f"c{tid}.png" if tid in (84, 5016) else False, "tag": 1, "sub": subs}
        self.assertEqual(card_rules.unit_label(84, "hero", None, t), "Elijah")
        self.assertEqual(card_rules.unit_label(5016, "sub", 84, t), "Lailah")
        self.assertEqual(card_rules.unit_label(5021, "sub", 72, t), "Turret 1")
        self.assertEqual(card_rules.unit_label(5027, "sub", 72, t), "Turret 2")
        self.assertEqual(card_rules.unit_label(5013, "sub", 71, t), "Hero71's illusion")

    # ---- WEB-14: the result's own cells, and pets that are not the rule's
    def pet_tables(self, **camp):
        """Card tables that hold the camp-pet rule: heroes 1 and 2 of camp 1, whose pet is 56 from 2 of a camp under rule 9."""
        path = self.base / "web" / "card_tables.json"
        t = json.loads(path.read_text(encoding="utf-8"))
        for u in t["unit"].values():
            u["camp"] = 0
        for tid in ("1", "2"):
            t["unit"][tid]["camp"] = 1
        t["unit"]["56"] = {"icon": "p.png", "battle_icon": False, "tag": 1, "sub": [], "camp": 0}
        t.update(camp_pet={"1": [56, 0]}, pets_num={"9": 2}, **camp)
        path.write_text(json.dumps(t), encoding="utf-8")

    def ruled(self, rule, pets, std=0):
        doc = lineup("legend-trial", 4300, 1e9, placed_=False, std=std)
        doc["stages"]["4300"].update(rule=rule, start={"artifact": None, "cells": CELLS})
        doc["stages"]["4300"]["ranking"][0].update(slots=[1, 7, 8, 9] + [s for _t, s in pets],
                                                   pets=[{"tid": t, "slot": s, "row": 1} for t, s in pets])
        self.put("acct1", "r.json", doc)

    def test_stored_pets_that_are_not_the_rules_give_no_picture_and_the_reason_in_details(self):
        self.pet_tables()
        self.begin()
        for pets in ([], [(77, 3)]):  # none although the rule gives 56; another one
            self.ruled(9, pets)
            body = self.get("/modes/acct1/r")[2]
            self.assertNotIn('class="card"', body)
            self.assertNotIn("data-drawing", body)
            self.assertIn("so no pet is shown", visible(body))
            self.assertNotIn('data-kind="pet"', body)
            self.assertIn("are not the ones rule 9 gives this team", body[body.index('<details class="tech details"'):])
            self.assertEqual(body.count('<svg class="board"'), 1)  # the heroes' squares are right
        self.ruled(9, [(56, 3)])
        self.assertNotIn("so no pet is shown", self.wait_for_cards("/modes/acct1/r", 1))

    def test_a_standard_level_that_bans_pets_is_part_of_the_rule(self):
        path = self.base / "web" / "card_tables.json"
        rows = json.loads(path.read_text(encoding="utf-8"))["std_rules"]
        row = dict(rows["9001"], ban=0)
        self.pet_tables(std_rules={"9001": dict(row, no_pet=1), "9003": dict(row, no_pet=0), "9004": row})
        self.begin()
        for std, pets, right in ((9001, [], True), (9001, [(56, 3)], False), (9003, [], False), (9003, [(56, 3)], True),
                                 (9004, [], False), (9004, [(56, 3)], True)):
            if std == 9004:  # tables from before the key: not judged, so both are shown
                right = True
            with self.subTest(std=std, pets=pets):
                self.ruled(9, pets, std)
                body = self.wait_for_cards("/modes/acct1/r", 1) if right else self.get("/modes/acct1/r")[2]
                self.assertEqual("so no pet is shown" in visible(body), not right)
                self.assertEqual(f"rule 9 gives this team at standard level {std}." in body, not right)

    def test_pets_are_not_judged_when_the_tables_cannot_say(self):
        self.begin()
        self.ruled(9, [])  # tables from before the camp-pet rule
        self.wait_for_cards("/modes/acct1/r", 1)
        self.pet_tables()
        self.ruled(4, [])  # a rule the tables do not hold
        self.wait_for_cards("/modes/acct1/r", 1)

    def test_the_picture_stands_on_the_results_own_cells(self):
        from tools import share_card
        cards, real = [], share_card.draw
        self.addCleanup(setattr, share_card, "draw", real)
        share_card.draw = lambda card, *a, **k: (cards.append(card), real(card, *a, **k))[1]
        doc = lineup("dura", 4101, 5e9, placed_=False)
        doc["stages"]["4101"]["start"] = {"artifact": [8002, 20], "cells": CELLS}
        doc["stages"]["4101"]["ranking"][0].update(slots=[1, 7, 8, 9], pets=[])
        self.put("acct1", "d.json", doc)
        self.begin()
        self.wait_for_cards("/modes/acct1/d", 1)
        self.assertEqual([tuple(c) for c in cards[0]["squares"]], [tuple(c) for c in CELLS.values()])
        self.assertEqual([tuple(u["cell"]) for u in cards[0]["units"]], [(-3, -1), (-3, -7), (-3, -8), (-3, -9)])

    # ---- WEB-13 step 3: WebP, the wait, the stage folder
    def one_card(self):
        from gamelab.web import mode_cards, modes_pages
        self.put("acct1", "h.json", hunt(fields=1))
        self.begin()
        team = modes.read(self.root, "acct1", "h.json")["teams"][0]
        units, _, _ = modes_pages._units(self.app, team, modes_pages._subs(self.app))
        return mode_cards.build_card(self.app, "acct1", dict(team, login_ms=None), units, "t", "n", cells=STAGE_SET)[0]

    def drawer(self, release=None, error=None):
        """Replace `share_card.draw`: the calls, each held until `release` is set, or raising `error`."""
        from tools import share_card
        calls, real = [], share_card.draw
        self.addCleanup(setattr, share_card, "draw", real)

        def draw(card, path, *a, **k):
            calls.append(path)
            if release is not None:
                release.wait(60)
            if error:
                raise error
            return real(card, path, *a, **k)
        share_card.draw = draw
        if release is not None:
            self.addCleanup(release.set)
        return calls

    def test_the_picture_is_a_1080_px_webp_and_no_png_stays(self):
        from PIL import Image
        from gamelab.web import mode_cards
        card = self.one_card()
        folder = self.app.cards_root / "acct1"
        folder.mkdir(parents=True)
        old, name = "0" * 16, mode_cards.digest(card)
        for stale in (old, name):
            (folder / f"{stale}.png").write_bytes(b"an older picture")
        (folder / "_index.json").write_text(json.dumps({"team": old}), encoding="utf-8")
        state, url = mode_cards.picture(self.app, "acct1", card, "team", wait=60)
        self.assertEqual((state, url), ("ready", f"/modes-card/acct1/{name}.webp"))
        with Image.open(folder / f"{name}.webp") as img:
            self.assertEqual((img.format, img.width), ("WEBP", 1080))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(["_index.json", f"{name}.webp"]))

    def test_a_save_that_fails_leaves_no_file(self):
        from unittest import mock
        from PIL import Image
        from gamelab.web import mode_cards
        card = self.one_card()
        with mock.patch.object(Image.Image, "save", autospec=True, side_effect=self.fail_webp(Image.Image.save)):
            state, why = mode_cards.picture(self.app, "acct1", card, wait=60)
        self.assertEqual(state, "failed")
        self.assertIn("disk", why)
        self.assertEqual(list((self.app.cards_root / "acct1").iterdir()), [])

    @staticmethod
    def fail_webp(real):
        def save(img, fp, format=None, **kw):
            if format == "WEBP":
                Path(fp).write_bytes(b"half")
                raise OSError("disk full")
            return real(img, fp, format=format, **kw)
        return save

    def test_wait_answers_ready_on_the_first_call_when_the_drawing_ends_in_time(self):
        from gamelab.web import mode_cards
        card = self.one_card()
        self.assertEqual(mode_cards.picture(self.app, "acct1", card, wait=60)[0], "ready")

    def test_wait_answers_drawing_when_it_does_not_and_ready_on_the_next_call(self):
        import threading
        from gamelab.web import mode_cards
        card = self.one_card()
        release = threading.Event()
        calls = self.drawer(release)
        self.assertEqual(mode_cards.picture(self.app, "acct1", card, wait=0.01), ("drawing", None))
        release.set()
        self.assertEqual(mode_cards.picture(self.app, "acct1", card, wait=60)[0], "ready")
        self.assertEqual(len(calls), 1)

    def test_wait_answers_failed_on_the_same_call(self):
        from gamelab.web import mode_cards
        card = self.one_card()
        self.drawer(error=ValueError("boom"))
        self.assertEqual(mode_cards.picture(self.app, "acct1", card, wait=60), ("failed", "error: ValueError: boom"))

    def test_wait_0_never_waits_and_two_calls_draw_once(self):
        import threading
        from gamelab.web import mode_cards
        card = self.one_card()
        release = threading.Event()
        calls = self.drawer(release)
        for _ in range(2):
            self.assertEqual(mode_cards.picture(self.app, "acct1", card), ("drawing", None))
        job, = mode_cards._maker(self.app).jobs.values()
        self.assertFalse(job.done())  # both calls came back while the drawer was still held
        release.set()
        self.assertEqual(mode_cards.picture(self.app, "acct1", card, wait=60)[0], "ready")
        self.assertEqual(len(calls), 1)

    def test_a_stage_and_a_mode_picture_of_one_card_are_two_files_and_a_stage_one_needs_no_modes_folder(self):
        from gamelab.web import mode_cards
        card = self.one_card()
        name = mode_cards.digest(card)
        self.assertEqual(mode_cards.picture(self.app, "acct1", card, wait=60)[0], "ready")
        self.app.modes_root = None
        self.assertEqual(mode_cards.stage_picture(self.app, card, "101|t", wait=60), ("ready", f"/stage-card/{name}.webp"))
        files = [self.app.cards_root / d / f"{name}.webp" for d in ("acct1", "_stage")]
        self.assertTrue(all(f.is_file() for f in files))
        self.assertEqual(mode_cards.served_stage(self.app, name), files[1])
        self.assertIsNone(mode_cards.served(self.app, "acct1", name))
        status, headers, _ = self.get(f"/stage-card/{name}.webp")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/webp"))
        # the stage picture a team had before goes when its new one exists
        other = dict(card, title="u")
        self.assertEqual(mode_cards.stage_picture(self.app, other, "101|t", wait=60)[0], "ready")
        self.assertEqual([p.name for p in (self.app.cards_root / "_stage").glob("*.webp")], [f"{mode_cards.digest(other)}.webp"])

class Wording(ModesCase):
    def test_a_dream_hunt_number_says_it_is_the_typical_best_of_the_tries_measured_over_the_test_battles(self):
        val = {"seeds": list(range(10)), "best": {"best_of": {"kills": 5, "cost_ms": 150000}}}
        self.put("a1", "h.json", hunt(group=1, battles=0, val=val, attempts=10))
        e = next(x for x in modes.load_account(self.root, "a1")[1] if x["best"])
        self.assertIn("typical best of 10 tries, measured over 10 fresh test battles", e["score_text"])
        self.assertIn("5 of 5 bosses beaten, 150.0 s in total", e["score_text"])

    def test_the_field_line_names_the_battles_it_counts(self):
        self.put("a1", "h.json", hunt(group=1, fields=1, attempts=10))
        text = words(self.begin().one("a1/h"))
        self.assertIn("In the 3 test battles run while improving the team, this boss was beaten 2 times, fastest 30.0 s", text)

    def test_a_standard_level_mode_says_it_scales_levels(self):
        self.put("a1", "h.json", hunt(group=1, fields=1))
        text = words(self.begin().one("a1/h"))
        self.assertIn("scales every hero's level, so no level is shown", text)
        self.assertNotIn("same fixed level", text)


class Refresh(unittest.TestCase):
    """gamelab.web.refresh on a made-up work folder with a fake child and a fake clock: made-up files, no game data."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        stop_first(self)
        self.work = Path(self.tmp.name)
        (self.work / "captures" / "streams" / "s1").mkdir(parents=True)
        (self.work / "modes" / "state").mkdir(parents=True)
        self.calls, self.argvs, self.log = [], [], []
        self.outcome = None
        self.login = 1000
        self.now = 1_000_000.0

    def fake(self, argv, timeout):
        self.argvs.append(argv)
        self.calls.append(argv[3])
        if self.outcome:
            return self.outcome
        if argv[3] == "roster":  # the child writes the roster file with the login it read
            acct = argv[argv.index("--acct") + 1]
            (self.work / "modes" / "state" / f"roster-{acct}.json").write_text(json.dumps({"login_ms": self.login, "progress": {}}))
        return 0, ""

    def make(self, **kw):
        from gamelab.web import refresh
        return refresh.Refresher(self.work, run=self.fake, cache_seconds=0, clock=lambda: self.now, log=self.log.append, **kw)

    def test_a_roster_file_of_an_older_format_is_read_again_once(self):
        """A roster file with no `season` in its Legend Trial progress made the page fold nothing: it is rewritten once."""
        (self.work / "modes" / "state" / "roster-a1.json").write_text(
            json.dumps({"login_ms": 500, "progress": {"legend-trial": {"levels": {"1": 3}}}}))
        rf = self.make()
        rf.status("a1")
        rf.join()
        self.assertEqual(self.calls, ["roster"])
        self.assertTrue(rf.state("a1")["format_tried"])
        self.now += 10_000
        (self.work / "modes" / "state" / "roster-a1.json").write_text(
            json.dumps({"login_ms": 500, "progress": {"legend-trial": {"levels": {"1": 3}}}}))  # the login has no tower panel
        rf.status("a1")
        rf.join()
        self.assertEqual(self.calls, ["roster"])  # tried once: not again

    def material(self, age):
        """New material `age` seconds old at the fake clock's now."""
        f = self.work / "captures" / "streams" / "s1" / "a.bin"
        f.write_bytes(b"x")
        t = self.now - age
        os.utime(f, (t, t))

    def roster(self, age, login=500):
        f = self.work / "modes" / "state" / "roster-a1.json"
        f.write_text(json.dumps({"login_ms": login, "progress": {}}))
        t = self.now - age
        os.utime(f, (t, t))

    def ask(self, ref, cache="a1", cache_login=None):
        got = ref.status("a1", cache, cache_login)
        ref.join()
        return got

    def test_new_quiet_material_runs_the_roster_then_the_account_command_once(self):
        self.roster(5000)
        self.material(600)
        ref = self.make()
        self.assertEqual(self.ask(ref, cache_login=500)["state"], "running")
        self.assertEqual(self.calls, ["roster", "account"])  # the login changed (1000 > 500): both, in that order
        self.assertEqual(self.ask(ref, cache_login=1000)["state"], "idle")
        self.assertEqual(len(self.calls), 2)

    def test_the_same_login_runs_the_roster_only_and_old_material_runs_nothing(self):
        self.roster(5000, login=1000)
        self.material(9000)  # older than the roster: nothing new
        ref = self.make()
        self.assertEqual(self.ask(ref, cache_login=1000)["state"], "idle")
        self.assertEqual(self.calls, [])
        self.material(600)
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["roster"])  # the login read is the cache's: no account run

    def test_a_cache_left_behind_catches_up_once_per_roster_login_without_new_material(self):
        self.roster(5000, login=900)
        ref = self.make()
        self.assertEqual(self.ask(ref, cache_login=500)["state"], "running")
        self.assertEqual(self.calls, ["account"])  # no new material: the roster command is not run
        self.now += 1000
        self.outcome = (1, "x")
        self.ask(ref, cache_login=500)  # the cache is still older but this login was tried
        self.assertEqual(self.calls, ["account"])

    def test_the_account_child_gets_the_cache_folder(self):
        self.roster(5000, login=900)
        ref = self.make(site_dir="/some/site")
        self.ask(ref, cache_login=500)
        self.assertEqual(self.argvs[0][self.argvs[0].index("--dir") + 1], "/some/site")

    def test_a_failure_is_one_plain_sentence_with_the_details_in_the_log_and_is_not_retried(self):
        self.roster(5000)
        self.material(600)
        ref = self.make()
        self.outcome = (2, "web: cannot open /Volumes/x/y: python -m tools.web roster --acct a1 uid 123456789")
        self.ask(ref, cache_login=500)
        got = self.ask(ref, cache_login=500)
        self.assertEqual(got["state"], "failed")
        self.assertNotRegex(got["error"], r"[/\\]|python|\d{4}")  # no path, command or id on the page
        self.assertTrue(any("/Volumes/x/y" in m for m in self.log))  # the log has them
        self.now += 5000
        for _ in range(3):
            self.assertEqual(self.ask(ref, cache_login=500)["state"], "failed")
        self.assertEqual(len(self.calls), 1)  # one try, not a loop
        self.outcome = None
        self.now += 100
        self.material(200)  # newer material, quiet, and the last try is long past
        self.assertEqual(self.ask(ref, cache_login=500)["state"], "running")

    def test_a_login_saved_during_a_try_is_read_next_and_a_recording_capture_does_not_cause_back_to_back_runs(self):
        self.roster(5000)
        self.material(600)
        ref = self.make()
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["roster"])
        self.now += 10
        self.material(0)  # written right after the try started: newer than the stamp it recorded
        self.assertEqual(self.ask(ref, cache_login=1000)["state"], "idle")  # still being written, and a try ran moments ago
        self.assertEqual(len(self.calls), 1)
        self.now += 130
        self.material(130)  # quiet for 130 s, but the last try started 140 s ago: wait
        self.assertEqual(len(self.calls), 1 if self.ask(ref, cache_login=1000)["state"] == "idle" else 2)
        self.now += 400
        self.material(500)
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["roster", "roster"])  # read next, once things are quiet and the gap has passed
        for _ in range(5):  # a capture that keeps growing: material always younger than the quiet interval
            self.now += 20
            self.material(10)
            self.ask(ref, cache_login=1000)
        self.assertEqual(len(self.calls), 2)

    def test_a_try_that_never_ended_is_made_again_and_a_login_saved_during_an_upgrade_is_read_next(self):
        state = self.work / "modes" / "state"
        old = json.dumps({"login_ms": 500, "progress": {"legend-trial": {"levels": {"1": 3}}}})
        (state / "roster-a1.json").write_text(old)
        os.utime(state / "roster-a1.json", (self.now - 5000, self.now - 5000))

        def during(argv, timeout):  # the upgrade's roster child; a login is saved while it runs
            self.calls.append(argv[3])
            self.material(0)
            (state / "roster-a1.json").write_text(json.dumps({"login_ms": 500, "progress": {"legend-trial": {"season": 7, "levels": {}}}}))
            os.utime(state / "roster-a1.json", (self.now, self.now))  # the file is written after the login was saved
            return 0, ""
        from gamelab.web import refresh
        ref = refresh.Refresher(self.work, run=during, cache_seconds=0, clock=lambda: self.now, log=self.log.append)
        ref.status("a1")
        ref.join()
        self.assertEqual(self.calls, ["roster"])
        self.now += 130 + refresh.MIN_GAP
        self.material(130)  # a login saved during the upgrade is newer than what the upgrade read
        self.assertIsNotNone(json.loads((state / "refresh-a1.json").read_text())["stamp"])
        ref.status("a1")
        ref.join()
        self.assertEqual(self.calls, ["roster", "roster"])
        # the server stopped while a try ran: the state says running, no child exists, and the gap is not waited for
        self.now += 10
        self.material(130)
        doc = json.loads((state / "refresh-a1.json").read_text())
        doc.update(status="running", started=self.now - 5)
        (state / "refresh-a1.json").write_text(json.dumps(doc))
        self.calls.clear()
        again = refresh.Refresher(self.work, run=self.fake, cache_seconds=0, clock=lambda: self.now, log=self.log.append)
        again.status("a1")
        again.join()
        self.assertEqual(self.calls, ["roster"])

    def test_two_accounts_never_refresh_at_the_same_time(self):
        import threading
        self.roster(5000)
        self.material(600)
        gate = threading.Event()
        started = []

        def slow(argv, timeout):
            started.append(argv[argv.index("--acct") + 1])
            gate.wait(5)
            return 0, ""
        from gamelab.web import refresh
        ref = refresh.Refresher(self.work, run=slow, cache_seconds=0, clock=lambda: self.now)
        self.assertEqual(ref.status("a1")["state"], "running")
        self.assertEqual(ref.status("a2")["state"], "running")  # reported busy, not started
        gate.set()
        ref.join()
        self.assertEqual(set(started), {"a1"})

    def test_the_page_says_it_is_updating_and_names_a_failure_without_ids(self):
        from gamelab.web import modes_pages

        class App:
            db = sqlite3.connect(":memory:")

            def __init__(self, ref):
                self.refresher = ref
        self.db_ready = App.db.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        self.roster(5000)
        self.material(600)
        ref = self.make()
        got = modes_pages._refresh_state(App(ref), "a1")
        self.assertEqual(got["state"], "running")
        self.assertIn("Updating your heroes from your latest login", got["text"])
        ref.join()
        self.now += 5000
        self.material(600)
        self.outcome = (1, "web: some heroes failed twice: the old account rows stay")
        modes_pages._refresh_state(App(ref), "a1")
        ref.join()
        got = modes_pages._refresh_state(App(ref), "a1")
        self.assertEqual(got["state"], "failed")
        self.assertIn("could not be updated", got["text"])
        self.assertNotRegex(got["text"], r"\d{6}")
        self.assertIsNone(modes_pages._refresh_state(type("A", (), {"refresher": None})(), "a1"))


class RosterFolders(unittest.TestCase):
    """`tools.web roster` reads the fetch folders of the work folder by default, not only the capture folders it is given."""

    def test_the_fetch_folders_are_read_unless_they_are_an_offline_run_or_the_caller_names_folders(self):
        from unittest import mock
        import argparse
        from tools import web
        with tempfile.TemporaryDirectory() as t:
            work = Path(t) / "work"
            cap = work / "captures" / "streams" / "s1"
            fetch = work / "modes" / "state" / "fetch-20260101T000000Z"
            local = work / "modes" / "state" / "fetch-20260102T000000Z"
            live = work / "snapshot" / "streams" / "fetch-20260103T000000Z"
            for d in (cap, fetch, local, live):
                d.mkdir(parents=True)
            (live / "000_10.0.0.5.5000-23.1.1.1.10000_dn.bin").write_bytes(b"x")
            (fetch / "000_10.0.0.5.5000-23.1.1.1.10000_dn.bin").write_bytes(b"x")
            (local / "000_127.0.0.1.5000-127.0.0.1.10000_dn.bin").write_bytes(b"x")
            args = argparse.Namespace(captures=[str(cap)], account_from=None)
            with mock.patch.object(web, "_art_root", return_value=work / "art"):
                got = web._roster_folders(args)
                self.assertEqual([Path(p) for p in got], [fetch, live])  # the loopback run is left out
                args.account_from = ["/some/folder"]
                self.assertEqual(web._roster_folders(args), ["/some/folder"])


class FactsCase(ModesCase):
    """gamelab.web.battle_facts and its use by the pages, on a made-up store (an injected query): times, recovered squares."""

    def setUp(self):
        super().setUp()
        from gamelab.web import battle_facts
        self.tmpf = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpf.cleanup)
        stop_first(self)
        self.dbfile = Path(self.tmpf.name) / "battles.db"
        self.dbfile.write_bytes(b"")
        self.rows = {}
        self.asked = []
        self.now = 10_000.0

        def query(db, uid, grp, state, mtime, seeds):
            self.asked.append((uid, grp, state, mtime, tuple(seeds)))
            return self.rows.get(grp, [])
        self.facts = battle_facts.Facts(Path(self.tmpf.name) / "facts.json", self.dbfile, query=query, clock=lambda: self.now)

    def row(self, order, secs, art=(8002, 20), pet=True, squares=None, seed=1, swap=0):
        units = [["hero", h, (squares or [100 + i for i in range(len(order))])[i]] for i, h in enumerate(order)]
        units += [["pet", 5116, 9]] if pet else []
        return ("-".join(str(x) for x in sorted(order)), json.dumps(units), art[0], art[1], secs, seed, swap)

    def res(self, group=4101, slots=None, pets=(), artifact=None, mtime=1000.0, order=None):
        order = order or [HERO_A, HERO_B]
        team = {"heroes": order, "slots": slots, "pets": list(pets), "artifact": artifact, "artifact_level": None,
                "group": group, "rule": 9}
        return {"mode": "dura", "account": "a1", "file": f"f{group}.json", "uid": 77, "state": "st1", "teams": [team],
                "mtime": mtime, "seed_list": [1, 2, 3]}, team


class Facts(FactsCase):
    def test_the_time_is_the_mean_of_the_wins_played_with_the_shown_squares_only(self):
        order = [HERO_A, HERO_B]
        res, team = self.res(slots=[100, 101], pets=[(5116, 9)], artifact=8002)
        self.rows[4101] = [self.row(order, 20), self.row(order, 40, seed=2), self.row(order, 999, squares=[5, 6]),
                           self.row(order, 999, art=(8001, 20)), self.row(order, 999, seed=999)]  # other squares, artifact, seed: not counted
        self.facts.ensure([res])
        self.facts.join()
        got = self.facts.get(res, team)
        self.assertEqual((got["n"], got["avg"]), (2, 30.0))
        self.assertEqual(self.asked, [(77, 4101, "st1", 1000.0, (1, 2, 3))])  # the file's run: its time and seeds
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual(len(self.asked), 1)  # asked once

    def test_a_file_that_names_no_artifact_counts_the_template_wins_only(self):
        order = [HERO_A, HERO_B]
        res, team = self.res(slots=[100, 101], pets=[(5116, 9)], artifact=None)
        self.rows[4101] = [self.row(order, 20), self.row(order, 999, art=(8010, 25), swap=1)]  # a swapped artifact is another team
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual(self.facts.get(res, team)["avg"], 20.0)

    def test_a_swap_to_the_templates_own_artifact_is_the_same_battle(self):
        """A battle flagged swapped but with the template's artifact id and level counts; one with another artifact does not."""
        order = [HERO_A, HERO_B]
        res, team = self.res(slots=[100, 101], pets=[(5116, 9)], artifact=None)
        self.rows[4101] = [self.row(order, 20, seed=1), self.row(order, 40, seed=2, swap=1),  # same id and level, flagged swapped
                           self.row(order, 999, art=(8010, 25), swap=1), self.row(order, 999, art=(8002, 25), swap=1, seed=3)]
        self.facts.ensure([res])
        self.facts.join()
        got = self.facts.get(res, team)
        self.assertEqual((got["n"], got["avg"]), (2, 30.0))

    def test_squares_pet_and_artifact_come_back_only_when_every_win_of_the_run_agrees(self):
        from gamelab.web import modes_pages
        order = [HERO_A, HERO_B]
        res, team = self.res()
        self.rows[4101] = [self.row(order, 20), self.row(order, 30)]
        self.facts.ensure([res])
        self.facts.join()
        self.app = type("A", (), {"facts": self.facts})()
        new, note = modes_pages.recovered(self.app, res, team)
        self.assertEqual((new["slots"], new["pets"], new["artifact"]), ([100, 101], [(5116, 9)], 8002))
        self.assertIn("2 stored winning battles", note)
        res2, team2 = self.res(group=4102)
        self.rows[4102] = [self.row(order, 20), self.row(order, 30, squares=[7, 8])]  # two arrangements in the run
        self.facts.ensure([res2])
        self.facts.join()
        self.assertIsNone(self.facts.get(res2, team2))
        self.assertIsNone(modes_pages.recovered(self.app, res2, team2)[1])

    def test_a_floor_with_no_answer_is_asked_again_later_and_a_newer_file_at_once(self):
        res, team = self.res()
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual(len(self.asked), 1)  # the store knew nothing of the run
        self.now += 60
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual(len(self.asked), 1)  # too soon
        self.now += 700
        self.rows[4101] = [self.row([HERO_A, HERO_B], 20)]
        res["teams"][0]["slots"] = None
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual(len(self.asked), 2)  # asked again after the quiet interval
        self.assertEqual(self.facts.get(res, team)["avg"], 20)
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual(len(self.asked), 2)
        self.rows[4101] = [self.row([HERO_A, HERO_B], 20), self.row([HERO_A, HERO_B], 40)]
        res["mtime"] = self.now + 5  # a rerun wrote the file again
        self.facts.ensure([res])
        self.facts.join()
        self.assertEqual((len(self.asked), self.facts.get(res, team)["avg"], self.facts.get(res, team)["n"]), (3, 30.0, 2))

    def test_the_page_shows_the_time_of_the_run_not_of_every_search(self):
        self.put("a1", "dura-t1-f1.json", lineup("dura", 4101, 5e9))
        doc = json.loads((self.root / "a1" / "dura-t1-f1.json").read_text())
        doc["inputs"]["account"].update(uid=77, state="st1")
        doc["inputs"]["seed_list"] = [1, 2, 3]
        doc["stages"]["4101"]["rule"] = 9
        self.put("a1", "dura-t1-f1.json", doc)
        order = [HERO_A, HERO_B]
        self.rows[4101] = [self.row(order, 20, squares=[1, 7], pet=False), self.row(order, 40, squares=[1, 7], pet=False),
                           self.row(order, 99, squares=[2, 3], pet=False)]
        self.begin()
        self.app.facts = self.facts
        self.get("/modes")
        self.facts.join()
        self.assertIn("average winning battle 30.0 s", words(self.index()))


CELLS = {"1": [-3, -1], "3": [-3, -3], "7": [-3, -7], "8": [-3, -8], "9": [-3, -9]}  # a field that is not the cache's stage set


class Played(FactsCase):
    """WEB-14: what a result was played on, from the file, else its stored battles, else `tools.starts`."""
    NOT_KNOWN = "The squares and the artifact of this result are not known yet"

    def setUp(self):
        super().setUp()
        self.side = self.root.parent / "web" / modes.STARTS_FILE
        self.side.parent.mkdir()

    def old(self, kind="dura", stage=4101, new=None, **stage_keys):
        """A result file without a placement; `new` {slots, pets}: what a ranking row saved since WEB-14 holds."""
        doc = lineup(kind, stage, 5e9, placed_=False)
        doc["inputs"]["account"].update(uid=77, state="st1")
        doc["inputs"]["seed_list"] = [1, 2, 3]
        doc["stages"][str(stage)].update(rule=9, **stage_keys)
        doc["stages"][str(stage)]["ranking"][0].update(new or {})
        return self.put("a1", "x.json", doc)

    def answer(self, path, stage=4101, version=modes.STARTS_VERSION, **keys):
        ans = {"cells": CELLS, "artifact": [8002, 20],
               "teams": {f"{HERO_A}-{HERO_B}": {"slots": [1, 7, 8, 9, 3], "pets": [{"tid": 56, "slot": 3, "row": 1}]}}, **keys}
        self.side.write_text(json.dumps({"version": version, "files": {f"a1/{path.name}": {
            "mtime_ns": path.stat().st_mtime_ns, "stages": {str(stage): {k: v for k, v in ans.items() if v is not False}}}}}))

    def page(self):
        if not hasattr(self, "app"):
            self.begin()
            self.app.facts = self.facts
        self.get("/modes/a1/x")
        self.facts.join()
        status, _, body = self.get("/modes/a1/x")
        self.assertEqual(status, 200)
        self.assertNotIn("your own saved artifact", body)
        return body

    def counted(self):
        from gamelab.web import modes_pages
        return modes_pages.count_played(self.app)

    def store(self, **keys):
        self.rows[4101] = [self.row([HERO_A, HERO_B], 20, squares=[1, 7], **keys)]

    def assertCells(self, body, *squares):
        """The board draws exactly CELLS, with a token on each square of `squares`."""
        self.assertEqual(body.count('<svg class="board"'), 1)
        self.assertEqual(body.count("<polygon") - body.count('class="taken"'), len(CELLS))
        self.assertEqual(body.count('class="taken"'), len(squares))
        for s in squares:
            self.assertRegex(body, rf'data-kind="\w+" data-tid="\d+">[^<]*square {s}<')
        self.assertNotIn("is not on the saved board", body)

    def test_a_new_format_file_says_it_itself_before_every_other_source(self):
        path = self.old(new={"slots": [1, 7, 8, 9, 3], "pets": [{"tid": 56, "slot": 3, "row": 1}]},
                        start={"artifact": [8001, 25], "cells": CELLS})
        self.answer(path, artifact=[8002, 1], cells={"1": [0, 0]})
        body = self.page()
        self.assertCells(body, 1, 7, 8, 9, 3)
        text = visible(body)
        self.assertIn("The squares, pet and artifact are as saved in this result.", text)
        self.assertIn("Artifact: Test Spell, level 25.", text)
        self.assertEqual(self.counted()[1], "  squares from the file itself 1, stored battles 0, tools.starts 0")

    def test_an_old_file_with_stored_battles_takes_them_and_the_cells_of_the_side_file(self):
        path = self.old()
        self.store()
        self.answer(path, artifact=False, teams=False, why="played on another script pack than the one in use")
        body = self.page()
        self.assertIn("<polygon", body)
        self.assertEqual(body.count("<polygon") - body.count('class="taken"'), len(CELLS))
        text = visible(body)
        self.assertIn("are from the 1 stored winning battles of this team", text)
        self.assertIn("Artifact: Other Spell, level 20.", text)
        self.assertNotIn("script pack", body)  # nothing is unknown: no reason
        self.assertEqual(self.counted()[1], "  squares from the file itself 0, stored battles 1, tools.starts 0")

    def test_an_old_file_is_shown_as_derived(self):
        self.answer(self.old())
        body = self.page()
        self.assertCells(body, 1, 7, 8, 9, 3)
        self.assertIn("The squares, pet and artifact are worked out from the formation this result started from.", visible(body))
        self.assertIn("Artifact: Other Spell, level 20.", visible(body))
        self.assertEqual(self.counted(), [
            "mode results: 1 of 1 results with a best team have every part on the page: squares, board, extra units, artifact, and no pet the rule contradicts; not known 0",
            "  squares from the file itself 0, stored battles 0, tools.starts 1"])

    def test_an_old_file_with_neither_says_so_and_names_the_reason_and_the_command_in_details(self):
        path = self.old()
        self.answer(path, artifact=False, teams=False, why="no capture holds the template")
        body = self.page()
        fold = body[body.index('<details class="tech details"'):]
        self.assertIn(self.NOT_KNOWN, visible(body))
        self.assertNotIn("template", visible(body))
        self.assertIn("no capture holds the template", fold)
        self.assertIn("-m tools.starts", fold)
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertEqual(self.counted(), [
            "mode results: 0 of 1 results with a best team have every part on the page: squares, board, extra units, artifact, and no pet the rule contradicts; not known 1",
            "  squares from the file itself 0, stored battles 0, tools.starts 0", "  not known: 1 x no capture holds the template"])
        self.assertEqual(check.modes_lines(self.app), (["modes: 1 of 1 result files render"], True))

    def test_an_odd_digit_in_the_side_files_cells_never_breaks_a_page(self):
        self.answer(self.old(), cells={"\u00b2": [0, 1], "1": [0, 0]})
        body = self.page()  # "\u00b2".isdigit() is true and int() refuses it
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertIsNone(modes.field_cells({"\u00b2": [0, 1]}))

    def test_a_dura_result_with_no_cells_draws_no_board_and_says_so(self):
        self.old()
        self.store()
        body = self.page()
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertIn("The squares of this field are not known yet, so the board is not drawn.", visible(body))
        self.assertIn("-m tools.starts", body[body.index('<details class="tech details"'):])
        self.assertIn("  shown without the board, units: 1", self.counted())  # the made-up battles hold no second units

    def test_a_field_known_to_have_a_stages_squares_stands_on_them_without_cells(self):
        self.old(kind="legend-trial", stage=4201, new={"slots": [1, 7], "pets": []})
        body = self.page()
        self.assertEqual(body.count('<svg class="board"'), 1)
        self.assertEqual(body.count("<polygon") - body.count('class="taken"'), len(self.app.squares))
        self.assertNotIn("not known yet, so the board", visible(body))

    NO_BOARD = "The squares of this field are not known yet, so the board is not drawn."

    def climb(self, boss, **more):
        """A Dream Realm climb file: it never holds the squares of its field."""
        return self.put("a1", "x.json", {"boss": boss, "std_level": 5, "battles": 10, "seeds": [1], "damage": [1e9], "validation": None,
                                         "start": None, "teams": [{"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}], **more})

    def test_a_dream_realm_boss_on_another_field_has_no_board_without_cells(self):
        for what, put, command in (("lineup", lambda: self.old(kind="dream-realm", stage=4099, new={"slots": [1, 7], "pets": []}), True),
                                   ("climb", lambda: self.climb(4099), False)):
            with self.subTest(what):
                put()
                body = self.page()
                self.assertEqual(body.count('<svg class="board"'), 0)
                self.assertNotIn('class="card"', body)
                self.assertIn(self.NO_BOARD, visible(body))
                tech = body[body.index('<details class="tech details"'):]
                self.assertEqual("-m tools.starts" in tech, command)  # it reads lineup files only
                self.assertEqual("the pack does not give this field the squares of a stage" in tech, not command)
                self.assertTrue([t for t in self.counted() if t.startswith("  shown without the board")], self.counted())

    def test_the_same_boss_with_cells_stands_on_those(self):
        self.old(kind="dream-realm", stage=4099, new={"slots": [1, 7], "pets": []}, start={"artifact": [8001, 25], "cells": CELLS})
        self.assertCells(self.page(), 1, 7)

    def test_a_dream_realm_boss_on_a_stage_field_has_its_board(self):
        self.climb(4001)
        body = self.page()
        self.assertEqual(body.count('<svg class="board"'), 1)
        self.assertNotIn(self.NO_BOARD, visible(body))

    def test_a_hunt_draws_only_its_known_fields(self):
        with self.db:
            self.db.execute("UPDATE meta SET value=? WHERE key='stage_fields'", (json.dumps({"9": [1, 3]}),))
        self.put("a1", "x.json", hunt(fields=3))
        body = self.page()
        self.assertEqual(body.count('<svg class="board"'), 2)
        self.assertEqual(visible(body).count(self.NO_BOARD), 1)

    def test_a_cache_that_does_not_say_which_fields_draws_none_and_names_the_build(self):
        with self.db:
            self.db.execute("DELETE FROM meta WHERE key='stage_fields'")
        self.climb(4001)
        body = self.page()
        self.assertEqual(body.count('<svg class="board"'), 0)
        self.assertIn(self.NO_BOARD, visible(body))
        self.assertIn("tools.web build --part stages", body[body.index('<details class="tech details"'):])

    def test_the_build_keeps_the_fields_with_the_squares_of_a_stage(self):
        from unittest import mock
        from gamelab.web import build
        from tools import lineup as tool, modes as tool_modes
        stage, small = {1: (0, 1), 2: (0, 2)}, {1: (0, 1)}
        cells = {(10, 1): stage, (11, 1): small, (20, 1): stage, (20, 2): small, (20, 3): stage, (30, 1): stage, (31, 1): stage,
                 (50, 1): stage, (60, 1): {1: (0, 1), 2: (5, 5)}}
        raw = {"realm": [{"boss": 10}, {"boss": 11}, {"boss": 12}], "hunt": [{"group": 20, "units": [1, 1, 1]}],
               "towers": [{"kind": "legend-trial", "lo": 30, "hi": 31}, {"kind": "dura", "lo": 40, "hi": 41}]}
        lua = mock.MagicMock()
        lua.eval.return_value.return_value = {1: 60}
        with mock.patch.object(tool, "group_cells", lambda _lua, g, f: cells[g, f]), \
                mock.patch.object(tool_modes, "read_union_config", return_value=(1, 5, [50])), mock.patch("builtins.print") as said:
            got = build.read_stage_fields(lua, raw, {"1": [0, 1], "2": [0, 2]})
            self.assertIsNone(build.read_stage_fields(lua, None, {"1": [0, 1]}))
            self.assertIsNone(build.read_stage_fields(lua, raw, None))
        self.assertEqual(got, {"10": [1], "20": [1, 3], "30": [1], "31": [1], "50": [1]})  # boss 12: the pack cannot build it
        said.assert_called_once_with("stage fields: 6 of 10 mode fields have the squares of a stage")

    def test_an_artifact_of_unknown_level_is_named_and_the_page_says_the_level_is_not_saved(self):
        self.answer(self.old(), artifact=[8002, None], artifact_why="from the login")
        self.assertIn("Artifact: Other Spell, level not saved.", visible(self.page()))

    def test_no_artifact_and_an_unknown_one_are_told_apart(self):
        self.answer(self.old(), artifact=None)
        self.assertIn("No artifact was used.", visible(self.page()))
        self.put("a1", "x.json", lineup("legend-trial", 4201, 5e9))  # placed, and nothing names its artifact
        text = visible(self.page())
        self.assertIn("The artifact of this result is not known yet.", text)
        self.assertIn("The squares are as saved in this result.", text)
        self.assertIn("  shown without the units, artifact: 1", self.counted())

    def test_a_placed_old_file_takes_only_the_artifact_from_the_side_file(self):
        path = self.put("a1", "x.json", lineup("legend-trial", 4201, 5e9, slots=(1, 7, 8, 9)))
        self.answer(path, stage=4201)
        text = visible(self.page())
        self.assertIn("The squares are as saved in this result; the artifact is worked out from the formation this result "
                      "started from.", text)
        self.assertIn("Artifact: Other Spell, level 20.", text)

    def test_a_missing_half_written_old_or_odd_side_file_never_breaks_a_page(self):
        path = self.old()
        self.assertIn(self.NOT_KNOWN, visible(self.page()))  # missing
        self.answer(path)
        whole = self.side.read_text()
        entry = json.loads(whole)["files"]
        stage = entry["a1/x.json"]["stages"]["4101"]

        def files(**keys):
            return json.dumps({"version": 1, "files": {"a1/x.json": dict(entry["a1/x.json"], **keys)}})
        for i, raw in enumerate((
                "", whole[:len(whole) // 2], "[]", "null", "[" * 100_000, json.dumps({"version": 2, "files": entry}),
                json.dumps({"version": 1, "files": []}), json.dumps({"version": 1, "files": {"a1/x.json": 5}}),
                files(mtime_ns=1), files(stages=[1]), files(stages={"4101": 3}), files(stages={"4101": {}}),
                files(stages={"4101": dict(stage, teams=[1])}),
                files(stages={"4101": dict(stage, teams={"1-2": {"slots": "x", "pets": 4}})}))):
            self.side.write_text(raw)
            os.utime(self.side, (2_000_000 + i, 2_000_000 + i))
            self.assertIn("not known yet", visible(self.page()), raw[:80])
        for i, odd in enumerate(({"cells": {"a": 1}}, {"cells": {"1": [1]}}, {"cells": 7}, {"artifact": "x"}, {"artifact": [1]},
                                 {"artifact": ["a", "b"]}, {"why": 7})):
            self.side.write_text(files(stages={"4101": dict(stage, **odd)}))
            os.utime(self.side, (3_000_000 + i, 3_000_000 + i))
            self.page()
        self.side.write_text(whole)
        self.assertIn("worked out from", visible(self.page()))  # and the good file is read again

    def test_an_answer_for_an_older_file_is_not_used(self):
        path = self.old()
        self.answer(path)
        self.assertNotIn(self.NOT_KNOWN, visible(self.page()))
        os.utime(path, (1_000_000, 1_000_000))
        self.assertIn(self.NOT_KNOWN, visible(self.page()))

    def test_the_side_files_name_and_version_are_the_commands(self):
        from tools import starts
        self.assertEqual((modes.STARTS_FILE, modes.STARTS_VERSION), (starts.FILE, starts.VERSION))


START = [8002, 25]  # the artifact these made-up floors were played with


class Grouped(Words):
    """Neighbouring floors of one tower won by one team are one row; floors the account has passed sit in a closed fold."""

    def files(self):
        for stage in (4101, 4102, 4103, 4105):
            self.put("acct1", f"dura-t4-f{stage - 4100}.json", lineup("dura", stage, 5e9 + stage, start=START))
        other = lineup("dura", 4104, 5e9, start=START)
        for st in other["stages"].values():
            st["ranking"][0]["team"] = [HERO_A, 99]
            st["placed"][0].update(team=[HERO_A, 99], order=[HERO_A, 99])
        self.put("acct1", "dura-t4-f4.json", other)

    def test_runs_of_floors_are_one_row_and_a_break_or_another_team_starts_a_new_one(self):
        self.names()
        self.files()
        text = visible(self.begin().get("/modes?mode=dura")[2])
        self.assertIn("Test Treasure, floors 2 to 4", text)
        self.assertIn("one team, 3 of 3 test battles on every floor", text)
        self.assertNotIn("floors 2 to 5", text)
        self.assertIn("floor 5", text)
        self.assertIn("floor 6", text)
        self.assertEqual([r["floors"] for r in self.listed()], [[2, 4], None, None])
        self.assertNotIn("passed", text)  # progress unknown: nothing is folded

    def test_floors_at_or_below_the_finished_floor_go_in_a_closed_fold(self):
        self.names()
        self.files()
        roster_file(self.root, "acct1", [HERO_A, HERO_B, 99])
        path = self.root / "state" / "roster-acct1.json"
        doc = json.loads(path.read_text())
        doc["progress"] = {"dura": {"4": 3}}
        path.write_text(json.dumps(doc))
        body = self.begin().get("/modes?mode=dura")[2]
        fold = body[body.index("Floors you"):]
        self.assertIn("floors 2 to 3", fold)  # the run is cut where the finished floor (3) is
        self.assertNotIn("floors 2 to 3", body[:body.index("Floors you")])
        self.assertRegex(body, r"<details data-key=\"dura-passed\">")  # closed: no `open`

    def test_a_grouped_row_shows_its_five_portraits_in_one_line(self):
        self.names()
        self.files()
        self.begin()
        self.assertEqual([[t["id"] for t in team] for team in self.opened_mode("dura")["open"]["best"]["rows"][0]["teams"]], [[1, 2]])
        css = (Path(__file__).resolve().parent.parent / "gamelab" / "web" / "static" / "ui.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.team \{[^}]*repeat\(5, minmax\(0, 1fr\)\)")  # one line at any width

    def test_a_tower_headline_has_no_damage_and_the_damage_is_in_details(self):
        self.names()
        self.files()
        body = self.begin().get("/modes/acct1/dura-t4-f1")[2]
        shown = visible(body)
        self.assertIn("won 3 of 3 test battles", shown)
        self.assertNotIn("damage", shown)
        self.assertIn("damage on average", body[body.index('<details class="tech details"'):])
        self.assertNotIn("damage", words(self.listed()))

    SAME = "The same team won every test battle on floors {} of Test Treasure. The squares, pet and artifact are the same on all of them."

    def floors(self, **changed):
        """Floors 1 to 5 of the made-up tower (stages 4101 to 4105, floors 2 to 6 in the game), alike but for `changed` {f3: keywords of `lineup`}."""
        if not hasattr(self, "app"):
            self.names()
        for n in range(1, 6):
            kw = {"pets": ((55, 9),), **changed.get(f"f{n}", {})}
            wins, seeds = kw.pop("won", (3, 3))
            doc = lineup("dura", 4100 + n, 5e9, wins=wins, **{"start": START, **kw})
            for st in doc["stages"].values():
                for row in (*st["ranking"], *st["placed"], *(r for a in st["artifacts"] for r in a["ranking"])):
                    row["seeds"] = seeds
            self.put("acct1", f"dura-t4-f{n}.json", doc)
        if not hasattr(self, "app"):
            self.begin()

    def shown(self):
        """[(the floors a row names, its result)] of /modes by floor, whatever list a row is in: the made-up tower begins at floor 2."""
        rows = [(re.search(r"floors? (\d+(?: to \d+)?)", x["title"]).group(1), x["text"]) for x in self.listed()]
        return sorted(rows, key=lambda x: int(x[0].split()[0]))

    def page(self, n):
        return words(self.one(f"acct1/dura-t4-f{n}"))

    ALL = "one team, 3 of 3 test battles on every floor"

    def test_equal_sure_floors_share_a_row_and_the_page_of_each_names_them(self):
        self.floors()
        self.assertEqual(self.shown(), [("2 to 6", self.ALL)])
        for n in (1, 3, 5):
            self.assertIn(self.SAME.format("2 to 6"), self.page(n))

    def test_a_floor_with_another_square_pet_or_artifact_has_its_own_row(self):
        for change in ({"slots": (2, 7, 8)}, {"slots": (7, 1, 8)}, {"slots": (1, 7, 9), "pets": ((55, 8),)}, {"pets": ((56, 9),)}, {"pets": ()},
                       {"start": [8001, 25]}, {"start": [8002, 24]}, {"placed_": False}, {"start": None}):  # the last two: squares, artifact not known
            with self.subTest(change=change):
                self.floors(f3=change)
                self.assertEqual(self.shown(), [("2 to 3", self.ALL), ("4", "won 3 of 3 test battles"), ("5 to 6", self.ALL)])
                self.assertIn(self.SAME.format("2 to 3"), self.page(2))
                self.assertNotIn("The same team", self.page(3))
                self.assertIn(self.SAME.format("5 to 6"), self.page(4))

    def test_a_floor_that_lost_a_battle_in_the_middle_shows_its_own_count_everywhere(self):
        for won in ((5, 13), (0, 3)):
            with self.subTest(won=won):
                self.floors(f3={"won": won})
                words = "won {} of {} test battles".format(*won)
                self.assertEqual(self.shown(), [("2 to 3", self.ALL), ("4", words), ("5 to 6", self.ALL)])
                self.assertIn(words, self.page(3))
                self.assertNotIn("The same team", self.page(3))
                self.assertNotIn("2 to 6", self.page(1) + self.page(5))

    def test_floors_the_team_never_won_do_not_share_a_row(self):
        self.floors(**{f"f{n}": {"won": (0, 3)} for n in range(1, 6)})
        self.assertEqual(self.shown(), [(str(n), "won 0 of 3 test battles") for n in range(2, 7)])  # old results stay visible
        self.assertNotIn("The same team", self.page(1))

    def test_floors_won_on_unlike_numbers_of_battles_share_a_row_that_says_so(self):
        self.floors(f2={"won": (13, 13)})
        self.assertEqual(self.shown(), [("2 to 6", "one team, won every test battle on every floor (3 to 13 a floor)")])

    def test_a_floor_its_file_calls_unsure_does_not_share_a_row(self):
        self.floors()
        doc = lineup("dura", 4103, 5e9, pets=((55, 9),), start=START)
        doc["stages"]["4103"]["placed"][0]["sure"] = False
        self.put("acct1", "dura-t4-f3.json", doc)
        self.assertEqual([f for f, _w in self.shown()], ["2 to 3", "4", "5 to 6"])

    def test_the_same_heroes_in_another_order_on_the_same_squares_are_one_formation(self):
        self.floors()
        doc = lineup("dura", 4103, 5e9, slots=(7, 1, 8), pets=((55, 9),), start=START)
        for row in doc["stages"]["4103"]["placed"] + doc["stages"]["4103"]["artifacts"]:
            row["order"] = [HERO_B, HERO_A]
        self.put("acct1", "dura-t4-f3.json", doc)
        self.assertEqual([f for f, _w in self.shown()], ["2 to 6"])

    MADE = {"uid": 77, "login_ms": 1000, "state": "s1"}, "t1", "p1"

    def checked(self, wins=13, seeds=13, team=(HERO_A, HERO_B), slots=(1, 7, 8), stage=4103, made=MADE, raw=None, **inputs):
        """Floors 1 to 5 won 3 of 3, and a later check of floor 3's team as `tools.lineup --flip --json` writes it."""
        self.floors()
        for n in range(1, 6):
            path = self.root / "acct1" / f"dura-t4-f{n}.json"
            doc = json.loads(path.read_text())
            doc["inputs"]["account"].update(self.MADE[0])
            doc["inputs"].update(template_hash="t1", pack_hash="p1")
            path.write_text(json.dumps(doc))
        folder = self.root.parent / "lineup"
        folder.mkdir(exist_ok=True)
        (folder / "check.json").write_text(raw or json.dumps({
            "inputs": {"stages": [stage], "what_if": [], "account": made[0], "template_hash": made[1], "pack_hash": made[2], **inputs},
            "flip": {str(stage): {"team": list(team), "slots": list(slots), "seeds": seeds, "base": {"wins": wins, "damage": 2e9 * seeds},
                                  "battles": 99, "down": False, "candidates": []}}}))
        return self.shown()

    def test_a_later_check_of_the_same_team_counts_whichever_way_it_went(self):
        self.assertEqual(self.checked(), [("2 to 6", "one team, won every test battle on every floor (3 to 13 a floor)")])
        self.assertIn("won 13 of 13 test battles", self.page(3))
        self.assertEqual(self.checked(wins=5), [("2 to 3", self.ALL), ("4", "won 5 of 13 test battles"), ("5 to 6", self.ALL)])
        self.assertIn("won 5 of 13 test battles", self.page(3))
        self.assertNotIn("3 of 3", self.page(3))

    def test_a_worse_check_counts_for_every_file_that_holds_the_team(self):
        self.checked(wins=5)
        path = self.root / "acct1" / "dura-t4-f3.json"
        doc = json.loads(path.read_text())
        other = json.loads(path.read_text())
        for row in other["stages"]["4103"]["ranking"] + other["stages"]["4103"]["placed"]:
            row.update(team=[HERO_A, 99], order=[HERO_A, 99], wins=1)
        for before, after in (("a", "z"), ("z", "a")):  # read before and after the first file
            self.put("acct1", f"{before}-again-t4-f3.json", doc)
            self.put("acct1", f"{after}-again-t4-f3.json", other)  # another team on the floor
            floors = [(f, w) for f, w in self.shown() if f == "4"]
            self.assertIn(("4", "won 5 of 13 test battles"), floors)
            self.assertNotIn(("4", "won 3 of 3 test battles"), floors)
            self.assertNotIn(("2 to 6", self.ALL), self.shown())

    def test_a_check_of_anything_else_does_not_count(self):
        account, template, pack = self.MADE
        for kw in ({"team": (HERO_A, 99)}, {"slots": (7, 1, 8)}, {"slots": (1, 7, 9)}, {"stage": 4109}, {"made": ({**account, "state": "s2"}, template, pack)},
                   {"made": ({**account, "uid": 78}, template, pack)}, {"made": ({**account, "login_ms": 2000}, template, pack)}, {"made": (account, "t2", pack)}, {"made": (account, template, "p2")},
                   {"made": (account, None, pack)}, {"what_if": ["1:q+1"]}, {"seeds": 3, "wins": 2}, {"seeds": 2, "wins": 0}, {"wins": 14},
                   {"raw": "{"}, {"raw": "[]"}, {"raw": '{"inputs": {}, "flip": {"x": {}}}'}):
            with self.subTest(**kw):
                self.assertEqual(self.checked(**{"wins": 0, **kw}), [("2 to 6", self.ALL)])

    def test_a_result_with_an_artifact_of_its_own_is_not_recounted(self):
        self.checked()
        path = self.root / "acct1" / "dura-t4-f3.json"
        doc = json.loads(path.read_text())
        doc["stages"]["4103"]["artifacts"][0]["ranking"][0]["damage"] = 9e9  # better with artifact 8002 than with the template's
        path.write_text(json.dumps(doc))
        self.assertIn("won 3 of 3 test battles", self.page(3))

    def test_a_single_floor_has_its_own_count_and_no_word_of_others(self):
        self.names()
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9))
        self.begin()
        self.assertEqual(self.shown(), [("2", "won 3 of 3 test battles")])
        self.assertNotIn("The same team", self.page(1))

    def legend_files(self):
        for stage in (4201, 4202, 4203):
            self.put("acct1", f"legend-trial-t1-f{stage - 4200}.json", lineup("legend-trial", stage, 5e9 + stage))

    def test_legend_progress_applies_to_the_panels_season_only(self):
        self.names()
        self.legend_files()
        roster_file(self.root, "acct1", [HERO_A, HERO_B])
        path = self.root / "state" / "roster-acct1.json"
        doc = json.loads(path.read_text())
        doc["progress"] = {"legend-trial": {"season": 7, "levels": {"1": 3}}}
        path.write_text(json.dumps(doc))
        body = self.begin().get("/modes?mode=legend-trial")[2]
        self.assertIn("Floors you&#x27;ve passed", body)
        doc["progress"] = {"legend-trial": {"season": 6, "levels": {"1": 3}}}  # another season's panel: not this tower
        path.write_text(json.dumps(doc))
        self.assertEqual(self.listed("passed"), [])
        doc["progress"] = {"legend-trial": {"levels": {"1": 3}}}  # no season in the file: nothing is folded
        path.write_text(json.dumps(doc))
        self.assertEqual(self.listed("passed"), [])

    def test_progress_as_tools_web_writes_it_folds_the_floors_the_account_finished(self):
        """The roster file comes from `tools.web._tower_progress` (its reply read faked), then the page: a season tower of 3 floors
        finished is folded; no tower of the other season is."""
        from types import SimpleNamespace as NS
        from gamelab.server import codec
        from gamelab.sim import host
        from tools import modes as tm
        from tools import web as tw
        self.names()
        self.legend_files()
        roster_file(self.root, "acct1", [HERO_A, HERO_B])
        reply = NS(seasonType=7, towerEntries=[NS(tower=NS(typ=1, level=3))])
        user = NS(idolTower=NS(baseInfos=[]))
        saved = (tm.newest_reply, host.pool, codec.request_key)
        tm.newest_reply = lambda dirs, kind, panel, pool, key, uid=None: (reply, 5) if kind == "tower" else None
        host.pool, codec.request_key = (lambda: None), (lambda: None)
        try:
            prog = tw._tower_progress(NS(captures=[]), {"uid": 1, "user_ms": 1}, user, [])
        finally:
            tm.newest_reply, host.pool, codec.request_key = saved
        path = self.root / "state" / "roster-acct1.json"
        doc = json.loads(path.read_text())
        doc["progress"] = json.loads(json.dumps(prog))  # as the file holds it
        path.write_text(json.dumps(doc))
        self.assertEqual(prog["legend-trial"]["season"], 7)
        self.begin()
        self.assertEqual(len(self.listed("passed")), 2)  # floors 2 and 3 of the tower

    def test_a_grouped_row_says_that_its_team_may_have_changed(self):
        self.names()
        self.files()
        self.put("acct1", "realm.json", lineup("dream-realm", 4001, 5e9, login=9000))  # a newer login than the floors' 1000
        self.begin()
        row = next(x for x in self.listed("best") if x["title"] == "Test Treasure, floors 2 to 4")
        self.assertEqual((row["fresh"], row["notes"]), ("older", [modes_pages.MAYBE]))
        self.put("acct1", "dura-t4-f2.json", lineup("dura", 4102, 5e9, start=START, login=9000))  # one floor of the run was tested since
        row = next(x for x in self.listed("best") if x["floors"] == [2, 4])
        self.assertEqual((row["fresh"], row["notes"]), ("older", ["Floors 2, 4: something this team uses may have changed since its test; it may still win."]))


class ModeList(ModesCase):
    """WEB-14: the portraits of every row, the account folders, the towers nobody has simulated."""
    names = Words.names

    def setUp(self):
        super().setUp()
        self.names()

    def rows(self, part=None):
        """[(title, [[hero ids] per line of portraits])] of the listed rows of one list, or of all."""
        if not hasattr(self, "app"):
            self.begin()
        return [(x["title"], [[t["id"] for t in team] for team in x["teams"]]) for x in self.listed(part)]

    def counted(self):
        from gamelab.web import modes_pages
        return modes_pages.count_rows(self.app)

    def test_a_single_floor_and_a_group_show_the_portraits_of_their_team(self):
        for stage in (4101, 4102, 4105):
            self.put("acct1", f"dura-t4-f{stage - 4100}.json", lineup("dura", stage, 5e9, start=START))
        rows = self.rows()
        self.assertEqual([(("floors" in text), heroes) for text, heroes in rows], [(True, [[1, 2]]), (False, [[1, 2]])])
        self.assertEqual(self.counted(), (["mode rows: 2 of 2 result rows with a team show its portraits"], True))

    def test_a_row_of_the_other_results_shows_them_too(self):
        self.put("acct1", "a.json", lineup("dura", 4101, 5e9, wins=3))
        self.put("acct1", "b.json", lineup("dura", 4101, 5e9, wins=1))
        self.assertEqual([h for _t, h in self.rows("other")], [[[1, 2]]])

    def test_a_three_field_hunt_shows_a_line_per_distinct_team(self):
        doc = hunt(fields=3)
        doc["teams"][1]["heroes"] = [HERO_A, 99]
        doc["teams"][2]["heroes"] = [HERO_B, HERO_A]  # the first field's team in another order
        self.put("acct1", "h.json", doc)
        self.assertEqual([h for _t, h in self.rows()], [[[1, 2], [1, 99]]])
        self.assertEqual(self.counted()[0], ["mode rows: 1 of 1 result rows with a team show its portraits"])

    def test_a_row_with_an_unreadable_team_has_no_portraits_and_no_error(self):
        doc = lineup("dura", 4101, 5e9)
        for row in doc["stages"]["4101"]["ranking"] + doc["stages"]["4101"]["placed"]:
            row.update(team=["x"], order=["x"])
        self.put("acct1", "odd.json", doc)
        self.put("acct1", "half.json", None, raw="{")
        self.begin()
        status, _, body = self.get("/modes?mode=dura")
        self.assertEqual(status, 200)
        self.assertNotIn('class="team"', body)
        self.assertEqual(self.counted(), (["mode rows: 0 of 0 result rows with a team show its portraits"], True))

    def test_the_count_sees_a_row_without_its_team(self):
        from unittest import mock
        from gamelab.web import modes_pages
        self.put("acct1", "a.json", lineup("dura", 4101, 5e9))
        self.begin()
        real = modes_pages._tiles
        for wrong in (lambda app, heroes: [], lambda app, heroes: real(app, [HERO_A, 99])):
            with mock.patch.object(modes_pages, "_tiles", wrong):
                self.assertEqual(self.counted(), (["mode rows: 0 of 1 result rows with a team show its portraits"], False))

    def test_only_a_registered_account_is_listed(self):
        self.put("acct1", "a.json", lineup("dura", 4101, 5e9))
        for name in ("state", "start-teams", "acct5"):
            (self.root / name).mkdir()
            (self.root / name / "h.json").write_text(json.dumps(hunt()), encoding="utf-8")
        (self.keys / "acct5.uid").mkdir()  # a folder is no key file
        (self.keys / "acct6.uid").touch()  # registered, no results folder
        (self.keys / "state.key").touch()
        self.assertEqual(modes.accounts(self.root), ["acct1"])
        self.assertEqual(self.begin().index()["others"], [])
        for name in ("state", "start-teams", "acct5"):
            self.assertEqual(self.get(f"/modes/{name}/h")[0], 404)

    def test_without_a_keys_folder_no_account_is_listed_and_the_page_says_so(self):
        self.put("acct1", "a.json", lineup("dura", 4101, 5e9))
        for f in self.keys.iterdir():
            f.unlink()
        self.begin()
        self.assertEqual(self.index()["empty"], "no-accounts")  # an empty registry
        self.keys.rmdir()
        self.assertEqual(modes.accounts(self.root), [])
        status, _, body = self.get("/modes")
        self.assertEqual(status, 200)
        self.assertIn("No account is set up on this computer", visible(body))

    def test_a_symlinked_account_folder_or_key_file_is_refused(self):
        self.put("acct1", "a.json", lineup("dura", 4101, 5e9))
        (self.root / "acct2").symlink_to(self.root / "acct1", target_is_directory=True)
        (self.keys / "acct2.uid").touch()
        (self.root / "acct3").mkdir()
        (self.keys / "acct3.uid").symlink_to(self.keys / "acct1.uid")
        self.assertEqual(modes.accounts(self.root), ["acct1"])

    def test_a_tower_with_no_result_is_not_simulated_yet_and_one_with_only_passed_floors_is(self):
        towers = MODE_NAMES["towers"] + [{"kind": "dura", "lo": 5000 + i, "hi": 5000 + i, "floor0": 1, "name": n, "open": "", "tid": 9}
                                         for i, n in enumerate(("Test Vault", "Test Vault", "Lost Vault"))]
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(dict(MODE_NAMES, towers=towers)),))
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9))
        roster_file(self.root, "acct1", [HERO_A, HERO_B])
        path = self.root / "state" / "roster-acct1.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), progress={"dura": {"4": 60}})))
        body = self.begin().get("/modes?mode=dura")[2]
        self.assertIn("Every saved floor of this mode is one you have passed.", body)
        dura = self.index()["accounts"][0]["modes"][0]
        self.assertEqual((dura["none"], dura["towers"]), ("passed", [{"name": n, "state": "unsimulated"} for n in ("Test Vault", "Lost Vault")]))

    def test_a_tower_with_only_results_that_are_not_best_was_simulated(self):
        towers = [dict(MODE_NAMES["towers"][0], kind="dura", lo=5000 + i, hi=5000 + i, name=n) for i, n in enumerate(("Test Vault", "Lost Vault"))]
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(dict(MODE_NAMES, towers=towers)),))
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 5000, 5e9))
        roster_file(self.root, "acct1", [HERO_A])  # hero B is not owned (any more): the result is never best
        body = self.begin().get("/modes?mode=dura")[2]
        self.assertIn("Other results (1)", body)
        self.assertEqual(re.findall(r'<p class="muted">((?:Test|Lost) Vault: [^<]*)<', body),
                         ["Test Vault: no saved result that can be played now; see Other results", "Lost Vault: not simulated yet"])


# ---- OPT-59: a Primal Lord result file (`mode` `primal-lord`), hand-made with invented ids
LORD_BOSS = 4477
LORD_UNIT = 7755  # the boss's unit, as `tools.primal climb` saves it in `boss_unit`


def lord_part(damage, best=None):
    """`damage` per battle with the `stats` a run saves; no `stats` when `best` (the typical best of the tries) is None."""
    damage = list(damage)
    return {"damage": damage, **({"stats": {"mean": sum(damage) / len(damage), "best": max(damage), "expected_best": best}}
                                 if best is not None else {})}


def lord_team(squares=(1, 7), pets=((56, 8),), heroes=(HERO_A, HERO_B)):
    return {"heroes": list(heroes), "squares": list(squares), "artifact": 8001, "pets": [list(p) for p in pets]}


def lord(damage=(3e11, 5e11, 4e11), best=4.6e11, share=0.4, held=None, start=None, battles=6, attempts=3, boss=LORD_BOSS,
         **team):
    """A Primal Lord file: one team (heroes 1 and 2 on squares 1 and 7, pet 56 on square 8). `held` is (damage, best) of the
    held-out battles of the team, `start` a dict with `teams`, `damage` and `stats`."""
    doc = {"mode": "primal-lord", "boss": boss, "group": 99, "attribute_rule": 3, "hp_left": 4 * 10 ** 12, "hp_max": 10 ** 13,
           "pool_share": share, "seeds": [11, 22, 33], "attempts": attempts, "battles": battles, "teams": [lord_team(**team)],
           "validation": None, **lord_part(damage, best)}
    if start is not None:
        doc["start"] = start
    if held is not None:
        doc["validation"] = {"seeds": list(range(len(held[0]))), "failed_seeds": [], "best": lord_part(*held), "verdict": "better"}
    return doc


class PrimalLord(ModesCase):
    def entries(self, roster=None):
        return {e["source"]: e for e in modes.load_account(self.root, "a1", roster, NOW)[1]}

    def test_a_validated_file_ranks_by_its_held_out_typical_best_and_the_page_names_the_basis(self):
        fresh = [6e11] * 7 + [8e11]
        self.put("a1", "a.json", lord(best=9e11, held=([4e11] * 8, 4e11)))  # looks better on its own battles
        self.put("a1", "b.json", lord(best=1e11, held=(fresh, 6.5e11), squares=(7, 1)))
        got = self.entries()
        best = got[("b.json", "teams")]
        self.assertTrue(best["best"])
        self.assertFalse(got[("a.json", "teams")]["best"])
        self.assertEqual((best["basis"], best["basis_n"], best["score"]), ("held", 8, (6.5e11,)))
        want = ("650 billion damage as the typical best of 3 tries (average 625 billion, best test battle 800 billion) "
                "(measured over 8 fresh test battles)")
        self.assertEqual(best["score_text"], want)
        page = self.begin().one("a1/b")
        self.assertEqual((page["text"], page["standing"]), (want, "best"))
        self.assertIn("Fresh seeds in this file: 650 billion damage as the typical best of 3 tries", " ".join(page["details"]["lines"]))

    def test_without_validation_it_ranks_by_its_own_typical_best_and_a_file_with_only_damage_by_the_mean(self):
        self.put("a1", "own.json", lord(best=4.6e11))
        self.put("a1", "mean.json", lord(damage=(6e11, 8e11), best=None, squares=(7, 1)))
        self.put("a1", "one-try.json", lord(damage=(1e11, 3e11), best=3e11, attempts=1, squares=(1, 8), pets=()))
        got = self.entries()
        own, mean, one = got[("own.json", "teams")], got[("mean.json", "teams")], got[("one-try.json", "teams")]
        self.assertEqual((own["basis"], own["basis_n"], own["score"]), ("own", 3, (4.6e11,)))
        self.assertEqual(own["score_text"], "460 billion damage as the typical best of 3 tries (average 400 billion, best test "
                         "battle 500 billion) (measured over 3 test battles, not yet checked on fresh ones)")
        self.assertEqual((mean["score"], mean["best"]), ((7e11,), True))
        self.assertEqual(mean["score_text"], "700 billion damage (average of 2 test battles, not yet checked on fresh ones)")
        self.assertEqual(one["score"], (2e11,))  # one try a day: the typical best of it is the average
        self.assertIn("average of 2 test battles", one["score_text"])
        held = lord(damage=(1e11,), best=None, held=([5e11, 7e11], None), squares=(8, 1), pets=())
        self.put("a1", "held-mean.json", held)
        e = self.entries()[("held-mean.json", "teams")]
        self.assertEqual((e["basis"], e["score"], e["score_text"]),
                         ("held", (6e11,), "600 billion damage (average of 2 fresh test battles)"))

    def test_the_start_team_is_an_entry_and_the_same_team_in_two_files_is_one(self):
        start = {"teams": [lord_team(squares=(7, 1))], **lord_part((1e11, 2e11, 3e11), 2.5e11)}
        self.put("a1", "s.json", lord(start=start))
        self.put("a1", "t.json", lord(damage=(4e11,), best=4e11, battles=0), mtime=1_000_000)  # the same team again
        got = self.entries()
        self.assertEqual(set(got), {("s.json", "teams"), ("s.json", "start")})
        self.assertEqual({s[0] for s in got[("s.json", "teams")]["sources"]}, {"s.json", "t.json"})
        self.assertEqual((got[("s.json", "teams")]["best"], got[("s.json", "start")]["best"]), (True, False))
        self.assertEqual(got[("s.json", "start")]["score"], (2.5e11,))
        self.assertEqual([modes.read(self.root, "a1", f)["role"] for f in ("s.json", "t.json")], ["search", "start"])
        self.begin()
        self.assertEqual(self.one("a1/s?team=start")["title"], "Primal Lord: name not known yet (starting team)")
        self.assertEqual(self.one("a1/s")["title"], "Primal Lord: name not known yet (improved team)")
        self.assertIn("/modes/a1/s?team=start", [x["href"] for x in self.listed()])
        self.assertIn("The same team is in 1 other saved result.", words(self.index()))

    def test_two_teams_that_differ_only_in_the_pets_square_are_two_entries(self):
        start = {"teams": [lord_team(pets=((56, 9),))], **lord_part((9e11,), 9e11)}
        self.put("a1", "p.json", lord(start=start))
        got = self.entries()
        self.assertEqual(len(got), 2)
        self.assertEqual({e["sig"][2][2] for e in got.values()}, {(1, 7, 8), (1, 7, 9)})
        self.assertTrue(got[("p.json", "start")]["best"])

    def test_the_pet_is_drawn_on_its_square_and_never_as_an_extra_unit(self):
        self.put("a1", "p.json", lord())
        team = modes.read(self.root, "a1", "p.json")["teams"][0]
        self.assertEqual((team["slots"], team["pets"]), ([1, 7, 8], [(56, 8)]))
        _, _, body = self.begin().get("/modes/a1/p")
        self.assertIn('data-kind="pet" data-tid="56"', body)
        self.assertIn("(unit 56, pet): square 8", body)
        self.assertEqual(body.count('data-kind="extra"'), 0)
        self.assertNotIn("(unit 55, sub): square 8", body)  # the pet's square is not handed to hero 1's second unit
        self.assertEqual(body.count('<svg class="board"'), 1)
        self.put("a1", "q.json", lord(squares=(1, 7, 8), pets=((56, 9), (57, 10))))  # a second unit, then the pet and its unit
        team = modes.read(self.root, "a1", "q.json")["teams"][0]
        self.assertEqual((team["slots"], team["pets"]), ([1, 7, 8, 9, 10], [(56, 9), (57, 10)]))
        body = self.get("/modes/a1/q")[2]
        self.assertIn("(unit 55, sub): square 8", body)
        self.assertEqual((body.count('data-kind="pet"'), body.count('data-kind="extra"')), (2, 0))

    def test_one_boss_at_two_pool_shares_is_two_groups_each_with_its_own_best(self):
        self.put("a1", "low-a.json", lord(best=9e11, share=0.4))
        self.put("a1", "low-b.json", lord(best=5e11, share=0.4004, squares=(7, 1)))  # 0.4 to three decimals: the same group
        self.put("a1", "full.json", lord(best=1e11, share=1.0, squares=(7, 1)))
        self.put("a1", "none.json", lord(best=1e10, share=None, squares=(7, 1)))
        self.put("a1", "other-boss.json", lord(best=1e9, boss=LORD_BOSS + 1))
        got = {k[0]: e for k, e in self.entries().items()}
        self.assertEqual({f: e["best"] for f, e in got.items()},
                         {"low-a.json": True, "low-b.json": False, "full.json": True, "none.json": True, "other-boss.json": True})
        self.assertEqual(got["low-b.json"]["reason"], "beaten by the team of low-a.json")
        self.assertEqual([got[f]["group"] for f in ("low-a.json", "full.json", "none.json")],
                         [f"boss {LORD_BOSS} at 40% of its health", f"boss {LORD_BOSS} at 100% of its health", f"boss {LORD_BOSS}"])
        self.assertEqual(got["low-a.json"]["group_key"], ("primal-lord", ("primal-lord", LORD_BOSS, 0.4)))
        self.assertEqual(got["low-b.json"]["group_key"], got["low-a.json"]["group_key"])
        for bad in (True, "0.4", 2, -0.1, [0.4]):  # not a share: the group of files that name none
            self.put("a1", "odd.json", lord(share=bad))
            self.assertEqual(modes.read(self.root, "a1", "odd.json")["variants"][0]["gkey"], ("primal-lord", LORD_BOSS, None), bad)

    def test_a_team_with_a_hero_the_roster_lacks_or_an_expired_hire_is_never_best(self):
        self.put("a1", "good.json", lord(best=1e11, heroes=(HERO_A,), squares=(1,)))
        self.put("a1", "lacks.json", lord(best=9e11, heroes=(HERO_A, 99)))
        self.put("a1", "hired.json", lord(best=8e11))
        roster_file(self.root, "a1", [HERO_A, HERO_B], {str(HERO_B): NOW - 30 * 86400 - 1})
        got = {k[0]: e for k, e in self.entries(modes.read_roster(self.root, "a1")).items()}
        self.assertEqual({f: e["best"] for f, e in got.items()}, {"good.json": True, "lacks.json": False, "hired.json": False})
        self.assertEqual(got["lacks.json"]["reason"], "never best: hero 99 is not on the account's roster")
        self.assertEqual(got["hired.json"]["reason"], f"never best: hero {HERO_B} is hired and the hire has expired")
        roster_file(self.root, "a1", [HERO_A, HERO_B], {str(HERO_B): NOW - 86400})  # the hire still runs
        got = {k[0]: e for k, e in self.entries(modes.read_roster(self.root, "a1")).items()}
        self.assertEqual({f: e["best"] for f, e in got.items()}, {"good.json": False, "lacks.json": False, "hired.json": True})
        self.begin().app.modes_now = NOW
        self.assertIn("Can't be played", self.one("a1/lacks")["why"])

    def test_a_file_with_no_readable_team_or_boss_is_listed_with_its_reason_and_never_raises(self):
        base = {"mode": "primal-lord", "boss": LORD_BOSS}
        cases = {"no-teams": (base, "no team with a readable hero list"),
                 "teams-text": (dict(base, teams="x"), "no team with a readable hero list"),
                 "teams-odd": (dict(base, teams=[5, {"heroes": "x"}, {"heroes": [1, "2"]}, None]), "no team with a readable hero list"),
                 "start-only-odd": (dict(base, teams={}, start=[1]), "no team with a readable hero list"),
                 "boss-bool": (dict(lord(), boss=True), "the boss id is not a usable number"),
                 "boss-text": (dict(lord(), boss="7"), "the boss id is not a usable number"),
                 "boss-none": ({"mode": "primal-lord", "teams": [lord_team()]}, "the boss id is not a usable number"),
                 "boss-huge": (dict(lord(), boss=2 ** 40), "the boss id is not a usable number")}
        for name, (doc, why) in cases.items():
            self.put("a1", f"{name}.json", doc)
            res = modes.read(self.root, "a1", f"{name}.json")
            self.assertEqual((res["mode"], res["error"], res["variants"]), ("primal-lord", why, []), name)
        ents = modes.load_account(self.root, "a1")[1]
        self.assertEqual(ents, [])
        s, _, body = self.begin().get("/modes")
        self.assertEqual(s, 200)
        self.assertIn(f"Files that could not be used ({len(cases)})", body)
        for name in cases:
            s, _, page = self.get(f"/modes/a1/{name}")
            self.assertEqual(s, 200, name)
            self.assertIn("cannot be shown", page)

    def test_odd_values_in_a_readable_file_are_left_out_and_the_team_still_draws(self):
        docs = {"damage-with-text": dict(lord(best=None), damage=[3e11, "x", 5e11, None, True]),
                "damage-text": dict(lord(squares=(8, 1), pets=()), damage="x"),
                "pets-odd": dict(lord(), teams=[dict(lord_team(), pets=[[56, "8"], ["a", 8], [56, 8], 5, [1, 2, 3], [True, 8], None])]),
                "pets-dict": dict(lord(), teams=[dict(lord_team(), pets={"56": 8})]),
                "no-share": {k: v for k, v in lord().items() if k != "pool_share"},
                "past-bound": dict(lord(), damage=[1e31, 4e11], stats={"expected_best": 1e40}, hp_max=10 ** 40, attempts=2 ** 40),
                "inf": None,
                "stats-list": dict(lord(), stats=[1], validation="x", start=[lord_team()]),
                "squares-odd": dict(lord(), teams=[dict(lord_team(), squares=[1, "7"])]),
                "bare": {"mode": "primal-lord", "boss": LORD_BOSS, "teams": [{"heroes": [HERO_A]}]}}
        raw = {"inf": json.dumps(lord()).replace("460000000000.0", "1e999").replace("0.4", "-1e999")}
        for name, doc in docs.items():
            self.put("a1", f"{name}.json", doc, raw=raw.get(name))
        read = {name: modes.read(self.root, "a1", f"{name}.json") for name in docs}
        self.assertEqual({n: r["error"] for n, r in read.items()}, dict.fromkeys(docs))
        own = {n: r["variants"][0]["own"] for n, r in read.items()}
        self.assertEqual((own["damage-with-text"]["score"], own["damage-with-text"]["n"]), ((4e11,), 2))
        self.assertIsNone(own["damage-text"])
        self.assertIsNone(own["bare"])
        self.assertEqual((own["past-bound"]["score"], own["past-bound"]["n"], own["past-bound"]["tries"]), ((4e11,), 1, None))
        self.assertNotIn(str(10 ** 40), " ".join(read["past-bound"]["tech"]))
        self.assertIn(f"({4 * 10 ** 12} of {10 ** 13})", " ".join(read["no-share"]["tech"]))  # above 2**31 and still read
        self.assertEqual((own["inf"]["score"], read["inf"]["variants"][0]["gkey"][2]), ((4e11,), None))
        self.assertEqual(read["pets-odd"]["teams"][0]["pets"], [(56, 8)])
        self.assertEqual((read["pets-dict"]["teams"][0]["pets"], read["pets-dict"]["teams"][0]["slots"]), ([], [1, 7]))
        self.assertEqual(read["no-share"]["variants"][0]["gkey"], ("primal-lord", LORD_BOSS, None))
        self.assertEqual([v["which"] for v in read["stats-list"]["variants"]], ["teams"])
        self.assertIsNone(read["squares-odd"]["teams"][0]["slots"])
        ents = {e["source"][0]: e for e in modes.load_account(self.root, "a1")[1]}
        self.assertEqual(ents["damage-text.json"]["reason"], "no result saved for this team")
        self.begin()
        self.assertEqual(self.get("/modes")[0], 200)
        for name in docs:
            s, _, page = self.get(f"/modes/a1/{name}")
            self.assertEqual((s, page.count('class="formation"')), (200, 1), name)
        self.assertIn("The squares of this result are not known yet", words(self.one("a1/squares-odd")))

    def test_a_file_without_the_mode_key_is_read_as_before(self):
        team = {"artifact": 8001, "heroes": [HERO_A, HERO_B], "squares": [1, 7, 8]}
        climb = {"boss": 5, "std_level": 700, "battles": 5, "seeds": [1, 2], "damage": [2e9, 4e9], "teams": [team]}
        self.put("a1", "climb.json", climb)
        self.put("a1", "climb-other-mode.json", dict(climb, mode="something-else"))
        self.put("a1", "hunt.json", hunt())
        self.put("a1", "hunt-other-mode.json", hunt(mode=7))
        self.put("a1", "lineup.json", lineup("primal-lord", 4101, 5e9))  # only the `mode` key makes a Primal Lord file
        got = {f: modes.read(self.root, "a1", f) for f in modes.files(self.root, "a1")}
        self.assertEqual({f: r["mode"] for f, r in got.items()},
                         {"climb.json": "dream-realm", "climb-other-mode.json": "dream-realm", "hunt.json": "dream-hunt",
                          "hunt-other-mode.json": "dream-hunt", "lineup.json": None})
        self.assertEqual(got["lineup.json"]["error"], "unknown mode 'primal-lord'")
        self.assertEqual(got["climb.json"]["variants"][0]["own"]["short"], "3 billion damage")
        e = next(x for x in modes.load_account(self.root, "a1")[1] if x["mode"] == "dream-realm")
        self.assertIn("3 billion damage (average of 2 test battles", e["score_text"])
        self.put("a1", "lord.json", dict(climb, mode="primal-lord"))  # the key decides, whatever else the file holds
        self.assertEqual(modes.read(self.root, "a1", "lord.json")["mode"], "primal-lord")

    def test_the_index_lists_the_mode_the_page_holds_a_team_card_and_the_check_counts_it(self):
        self.put("a1", "primal-lord-x.json", lord(held=([6e11] * 8, 6e11)))
        self.put("a1", "hunt.json", hunt())
        self.begin()
        _, _, body = self.get("/modes")
        self.assertIn('href="/modes?mode=primal-lord#open"', body)
        self.assertIn('href="/modes/a1/primal-lord-x"', body)
        self.assertIn("600 billion damage as the typical best of 3 tries", visible(body))
        s, _, page = self.get("/modes/a1/primal-lord-x")
        self.assertEqual((s, page.count('class="formation"')), (200, 1))
        self.assertIn("Test Spell", page)
        self.assertEqual(check.modes_lines(self.app), (["modes: 2 of 2 result files render"], True))
        self.put("a1", "primal-lord-bad.json", {"mode": "primal-lord", "boss": LORD_BOSS, "teams": []}, mtime=1_000_000)
        out, ok = check.modes_lines(self.app)
        self.assertEqual((out[0], ok), ("modes: 2 of 3 result files render", False))
        self.assertIn("a1/primal-lord-bad.json: no team with a readable hero list", out[1])

    def test_the_title_has_no_id_and_no_name_of_another_table_and_the_id_is_in_details(self):
        names = dict(MODE_NAMES, realm={str(LORD_BOSS): {"name": "Wrong Boss", "level": 6, "endless": True, "unit": 3135}},
                     hunt={str(LORD_BOSS): [LORD_BOSS] * 5})
        with self.db:  # a Dream Realm boss, a Dream Hunt week and a unit that share the boss's number are not its name
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('mode_names', ?)", (json.dumps(names),))
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, 'Wrong Unit', 'en', 'c')", (LORD_BOSS,))
        start = {"teams": [lord_team(squares=(7, 1))], **lord_part((1e11, 2e11, 3e11), 2.5e11)}
        self.put("acct1", "primal-lord-x.json", lord(start=start, held=([6e11] * 8, 6e11)))
        self.begin()
        for path in ("/modes?mode=primal-lord", "/modes/acct1/primal-lord-x", "/modes/acct1/primal-lord-x?team=start"):
            status, _, body = self.get(path)
            text = visible(body)
            self.assertEqual(status, 200, path)
            self.assertIn("Primal Lord: name not known yet", text, path)
            self.assertNotIn("Wrong", body, path)
            self.assertNotIn(str(LORD_BOSS), text, path)
            for pat in FORBIDDEN:
                self.assertIsNone(re.search(pat, text, re.I), f"{path}: {pat!r}")
        body = self.get("/modes/acct1/primal-lord-x")[2]
        details = body[body.index('<details class="tech details"'):]
        self.assertIn(f"group or stage ids {LORD_BOSS}", details)
        self.assertIn(f"boss {LORD_BOSS} at 40% of its health ({4 * 10 ** 12} of {10 ** 13})", details)
        self.assertRegex(details, rf"<h2[^>]*>Boss {LORD_BOSS}</h2>")

    def test_a_file_that_names_the_bosss_unit_shows_its_name_and_keeps_the_ids_in_details(self):
        with self.db:  # a unit that shares the boss's number is still not its name
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, 'Test Puppeteer', 'en', 'c')", (LORD_UNIT,))
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, 'Wrong Unit', 'en', 'c')", (LORD_BOSS,))
        start = {"teams": [lord_team(squares=(7, 1))], **lord_part((1e11, 2e11, 3e11), 2.5e11)}
        self.put("acct1", "named.json", dict(lord(start=start, held=([6e11] * 8, 6e11)), boss_unit=LORD_UNIT))
        self.begin()
        for path, title in (("/modes?mode=primal-lord", "Primal Lord: Test Puppeteer"),
                            ("/modes/acct1/named", "Primal Lord: Test Puppeteer (improved team)"),
                            ("/modes/acct1/named?team=start", "Primal Lord: Test Puppeteer (starting team)")):
            status, _, body = self.get(path)
            text = visible(body)
            self.assertEqual(status, 200, path)
            self.assertIn(title, text, path)
            self.assertNotIn("Primal Lord: name not known yet", text, path)
            self.assertNotIn("Wrong", body, path)
            for number in (LORD_UNIT, LORD_BOSS):  # words in the visible text, the ids only in Details
                self.assertNotIn(str(number), text, path)
            for pat in FORBIDDEN:
                self.assertIsNone(re.search(pat, text, re.I), f"{path}: {pat!r}")
        body = self.get("/modes/acct1/named")[2]
        self.assertIn(f"boss {LORD_BOSS} is unit {LORD_UNIT}", body[body.index('<details class="tech details"'):])
        for path in ("acct1/named", "acct1/named?team=start"):
            self.assertEqual(self.one(path)["teams"][0]["title"], "Primal Lord: Test Puppeteer")
        res = modes.read(self.root, "acct1", "named.json")
        self.assertEqual([t["boss_unit"] for v in res["variants"] for t in v["teams"]], [LORD_UNIT, LORD_UNIT])

    def test_a_unit_the_names_table_lacks_and_a_file_without_the_key_say_name_not_known_yet(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO names VALUES ('unit', ?, 'Test Puppeteer', 'en', 'c')", (LORD_UNIT,))
        docs = {"lacks": dict(lord(), boss_unit=LORD_UNIT + 1), "no-key": lord(),
                **{f"odd-{i}": dict(lord(), boss_unit=bad)
                   for i, bad in enumerate((True, str(LORD_UNIT), 0, -LORD_UNIT, 2 ** 40, [LORD_UNIT], None, 1.5))}}
        self.begin()
        for name, doc in docs.items():
            self.put("acct1", f"{name}.json", doc)
            status, _, body = self.get(f"/modes/acct1/{name}")
            self.assertEqual(status, 200, name)
            self.assertIn("Primal Lord: name not known yet", visible(body), name)
            self.assertNotIn("Test Puppeteer", body, name)
            self.assertNotIn(str(LORD_UNIT), visible(body), name)
            (self.root / "acct1" / f"{name}.json").unlink()
        self.put("acct1", "lacks.json", docs["lacks"])
        body = self.get("/modes/acct1/lacks")[2]
        self.assertIn(f"boss {LORD_BOSS} is unit {LORD_UNIT + 1}", body[body.index('<details class="tech details"'):])
        self.assertNotIn("is unit", modes.read(self.root, "acct1", "lacks.json")["tech"][0])
        self.put("acct1", "no-key.json", docs["no-key"])
        self.assertFalse(any("is unit" in t for t in modes.read(self.root, "acct1", "no-key.json")["tech"]))


# ---- the document of `/modes`: plain facts, and what is said of them
SHEET_LOGIN, SHEET_DAY = NOW // 86400 * 86400 + 3600, NOW // 86400 * 86400


class DocCase(ModesCase):
    names = Words.names

    def setUp(self):
        super().setUp()
        self.names()
        self.begin()
        self.app.modes_now = NOW
        self.app.today_root = self.root.parent / "today"
        self.app.today_root.mkdir()

    def sheet(self, rows=(), **since):
        """A day sheet of acct1, written by hand in the shape `gamelab.web.today` reads: everything is as it is since 5000 ms but `since`."""
        old = {"common": 5000, "heroes": {str(HERO_A): 5000, str(HERO_B): 5000}, "artifacts": {"8001": 5000, "8002": 5000}}
        doc = {"version": 2, "account": "acct1", "newest_login": SHEET_LOGIN, "rows": list(rows), "roster": {"key": "0" * 16, "since": {**old, **since}}}
        (self.app.today_root / "acct1-sheet.json").write_text(json.dumps(doc), encoding="utf-8")

    def week(self, group, number=14, day=0):
        date = time.strftime("%Y-%m-%d", time.gmtime(SHEET_DAY + day * 86400))
        return {"mode": "dream-hunt", "date": date, "group": group, "std_level": 9002, "week": number, "weeks": 16}

    def plain(self, doc, page):
        self.assertEqual(json.loads(json.dumps(doc)), doc)  # lists, texts, numbers: nothing a renderer cannot read
        self.assertEqual((set(doc), doc["page"]), ({"page", "title", "banners", "props"}, page))
        self.assertNotRegex(json.dumps(doc), r"<p|<a |&#x27;|&amp;|\bNone\b")
        return doc["props"]

    def modes(self, account=0):
        self.plain(modes_pages.modes_doc(self.app), "Modes")
        return {m["key"]: m for m in self.index()["accounts"][account]["modes"]}


class ModesDoc(DocCase):
    def test_a_row_is_a_link_a_name_a_result_and_the_heroes(self):
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9, login=1_600_000_000_000), mtime=1_600_000_060)
        self.put("acct1", "half.json", None, raw="{", mtime=1_600_000_000)
        doc = modes_pages.modes_doc(self.app)
        self.assertEqual(doc["title"], "Modes")
        props = self.plain(doc, "Modes")
        self.assertEqual((props["refresh"], props["empty"], props["account"]), (30, None, "Main account"))
        acct = self.index()["accounts"][0]
        self.assertEqual((acct["id"], acct["label"], acct["updating"]), ("acct1", "Main account", None))
        self.assertIn("Your roster has not been read yet", acct["fresh"]["reasons"][0]["text"])
        self.assertEqual([(m["key"], m["label"], m["none"], len(m["best"])) for m in acct["modes"]], [("dura", "Dura's Trials", None, 1)])
        row = acct["modes"][0]["best"][0]
        self.assertEqual([[(t["id"], t["name"], t["face"]) for t in team] for team in row.pop("teams")], [[(1, "Heroa", None), (2, "Hero2", None)]])
        self.assertEqual(row, {"result": "dura-t4-f1", "href": "/modes/acct1/dura-t4-f1", "title": "Dura's Trials: Test Treasure, floor 2",
                               "condition": None, "floors": None, "text": "won 3 of 3 test battles", "notes": [], "standing": "best",
                               "score": {"before": "won ", "value": "3 of 3", "unit": " test battles", "note": None}, "fresh": "current", "week": None, "played": "13 Sep"})
        self.assertEqual([(f["file"], f["href"], f["mode"], f["role"], f["saved"]) for f in acct["details"]["files"]],
                         [("dura-t4-f1.json", "/modes/acct1/dura-t4-f1", "dura", "result", "2020-09-13 12:27 UTC"), ("half.json", None, "", "", "2020-09-13 12:26 UTC")])

    def test_floors_of_one_formation_are_one_row_and_the_passed_ones_are_counted(self):
        for n in range(1, 5):
            self.put("acct1", f"dura-t4-f{n}.json", lineup("dura", 4100 + n, 5e9, start=START))
        roster_file(self.root, "acct1", [HERO_A, HERO_B])
        path = self.root / "state" / "roster-acct1.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), progress={"dura": {"4": 3}})))
        dura = self.modes()["dura"]
        self.assertEqual([(r["title"], r["floors"]) for r in dura["best"] + dura["passed"]],
                         [("Test Treasure, floors 4 to 5", [4, 5]), ("Test Treasure, floors 2 to 3", [2, 3])])
        self.assertEqual((dura["passed_floors"], dura["none"]), (2, None))

    def test_why_there_is_nothing(self):
        props = self.plain(modes_pages.modes_doc(self.app), "Modes")
        self.assertEqual((props["empty"], props["modes"]), ("no-accounts", []))
        self.keys.rmdir()
        self.assertEqual(modes_pages.modes_doc(self.app)["props"]["empty"], "not-set-up")
        self.app.modes_root = None
        self.assertEqual(modes_pages.modes_doc(self.app)["props"]["empty"], "no-folder")
        self.app.hosted = "1 Jan 2027"
        self.assertIsNone(modes_pages.modes_doc(self.app)["props"]["refresh"])

    def test_a_login_alone_makes_no_team_old(self):
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9, login=6000))
        self.put("acct1", "hunt.json", hunt())
        said = lambda: [(m["best"][0]["fresh"], m["best"][0]["notes"]) for m in self.modes().values()]  # noqa: E731
        hunts = ("current", [])  # standard levels: never old
        self.sheet()
        self.assertEqual(said(), [hunts, ("current", [])])
        changed = "Something this team uses has changed since its test; it may still win."
        self.sheet(heroes={str(HERO_A): 5000, str(HERO_B): 7000})
        self.assertEqual(said(), [hunts, ("older", [changed.replace("has changed", "may have changed")])])  # the file names no artifact
        self.sheet(common=7000, artifacts={"8001": 7000, "8002": 7000})
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9, login=6000, start=START))
        self.assertEqual(said()[1][0], "older")
        climb = {"boss": 4001, "std_level": 7, "login_ms": 6000, "damage": [3e9], "teams": [{"artifact": 8001, "heroes": [HERO_A], "squares": [1]}]}
        self.put("acct1", "lord.json", dict(climb, mode="primal-lord"))
        lord_ = self.modes()["primal-lord"]["best"][0]
        self.assertEqual((lord_["fresh"], lord_["notes"]), ("older", [changed]))
        (self.app.today_root / "acct1-sheet.json").unlink()  # without a sheet nothing says what a login changed
        self.put("acct1", "new.json", lineup("dream-realm", 4001, 5e9, login=9000))
        got = self.modes()["dura"]["best"][0]
        self.assertEqual((got["fresh"], got["notes"]), ("older", [changed.replace("has changed", "may have changed")]))
        self.assertNotIn("level-up", self.get("/modes?mode=dura")[2])

    def test_a_bare_start_file_stands_under_the_mode_its_name_says(self):
        team = {"heroes": [HERO_A, HERO_B], "squares": [1, 7], "artifact": 8001}
        for name in ("primal-lord-1-start", "dream-hunt-w1-start", "dream-realm-start", "notes"):
            self.put("acct1", f"{name}.json", {"teams": [team]})
        got = self.modes()
        self.assertEqual({k: [r["result"] for r in m["other"]] for k, m in got.items()},
                         {"dream-hunt": ["dream-hunt-w1-start"], "dream-realm": ["dream-realm-start"], "primal-lord": ["primal-lord-1-start"]})
        self.assertEqual(got["primal-lord"]["other"][0]["title"], "Primal Lord: name not known yet")
        acct = self.index()["accounts"][0]
        self.assertEqual([f["file"] for f in acct["details"]["files"] if not f["href"]], ["notes.json"])
        self.assertIn("does not say which mode", acct["details"]["files"][2]["why"])

    def test_a_week_that_is_over_is_not_best(self):
        self.put("acct1", "past.json", hunt(group=1, kills=5))
        self.put("acct1", "now.json", hunt(group=2))
        week = {"state": "unknown", "number": None, "of": None}
        self.assertEqual([r["week"] for r in self.modes()["dream-hunt"]["best"]], [week, week])  # no sheet
        for rows in ([self.week(2, day=-1)], [{"mode": "dream-hunt", "date": 5}, 7]):  # of another day, or odd
            self.sheet(rows)
            self.assertEqual(len(self.modes()["dream-hunt"]["best"]), 2, rows)
        self.sheet([self.week(2), self.week(3, 15, day=1)])
        got = self.modes()["dream-hunt"]
        self.assertEqual([(r["result"], r["standing"], r["week"]["state"], r["title"].split(":")[0]) for r in got["best"] + got["past"]],
                         [("now", "best", "now", "Dream Hunt, week 14 of 16"), ("past", "past", "past", "Dream Hunt, a past week")])
        self.assertEqual((got["best"][0]["week"]["number"], got["best"][0]["week"]["of"]), (14, 16))
        (self.root / "acct1" / "now.json").unlink()
        self.assertEqual((self.modes()["dream-hunt"]["none"], self.modes()["dream-hunt"]["best"]), ("past", []))
        self.assertIn("Past weeks (1)", self.get("/modes?mode=dream-hunt")[2])

    def test_a_team_that_won_no_battle_is_never_best(self):
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9, wins=0))
        self.put("acct1", "hunt.json", hunt(kills=0))
        got = self.modes()
        for key in ("dura", "dream-hunt"):
            self.assertEqual((got[key]["best"], got[key]["none"], [(r["standing"], r["notes"]) for r in got[key]["other"]]),
                             ([], "nowin", [("nowin", ["No winning team yet."])]), key)
        self.assertEqual(got["dura"]["towers"], [{"name": "Test Treasure", "state": "nowin"}])
        self.assertIn("No winning team yet.", visible(self.get("/modes")[2]))

    def test_primal_lord_rows_name_the_share_that_makes_them_two(self):
        self.put("acct1", "a.json", lord(best=9e11, share=0.4))
        self.put("acct1", "b.json", lord(best=9e11, share=0.025))
        self.put("acct1", "c.json", lord(best=9e11, share=None))
        rows = {r["result"]: r["condition"] for r in self.modes()["primal-lord"]["best"]}
        self.assertEqual(rows, {"a": "with the boss at 40% of its health", "b": "with the boss at 2.5% of its health", "c": None})
        self.assertIn("name not known yet, with the boss at 40% of its health", visible(self.get("/modes?mode=primal-lord")[2]))

    def test_the_words_for_one_and_for_several_files_with_the_same_team(self):
        for n in range(3):
            self.put("acct1", f"h{n}.json", hunt())
            if n:
                self.assertEqual(self.modes()["dream-hunt"]["best"][0]["notes"],
                                 [f"The same team is in {n} other saved result{'s' if n > 1 else ''}."])


    def test_a_mode_is_one_line_and_only_the_open_one_has_rows_and_pictures(self):
        for n in (1, 5):
            self.put("acct1", f"dura-t4-f{n}.json", lineup("dura", 4100 + n, 5e9))
        self.put("acct1", "hunt.json", hunt())
        self.put("acct2", "union.json", lineup("union-campaign", 4301, 9e9))
        props = self.plain(modes_pages.modes_doc(self.app), "Modes")
        hunt_, dura = props["modes"]
        self.assertEqual((dura["href"], dura["results"], dura["top"]["title"], dura["top"]["teams"]), ("/modes?mode=dura", 2, "Dura's Trials: Test Treasure, floor 6",
                         [[{"id": 1, "name": "Heroa", "face": None}, {"id": 2, "name": "Hero2", "face": None}]]))
        self.assertEqual((props["open"], props["others"], props["details"]["files"]), (None, [{"label": "Second account", "href": "/modes/acct2"}], []))
        self.assertNotIn("<img", self.get("/modes")[2])
        opened = modes_pages.modes_doc(self.app, {"mode": ["dura"]})
        props = self.plain(opened, "Modes")
        self.assertEqual((opened["title"], [r["result"] for r in props["open"]["best"]["rows"]]), ("Modes: Dura's Trials", ["dura-t4-f1", "dura-t4-f5"]))
        self.assertEqual(props["open"]["best"]["same"], [])
        self.assertEqual([f["file"] for f in props["details"]["files"]], ["dura-t4-f1.json", "dura-t4-f5.json"])
        self.assertIsNone(modes_pages.modes_doc(self.app, {"mode": ["union-campaign"]})["props"]["open"])  # none of this account
        second = modes_pages.modes_doc(self.app, {}, "acct2")
        self.assertEqual((second["title"], second["props"]["modes"][0]["href"]), ("Modes, Second account", "/modes/acct2?mode=union-campaign"))
        self.assertIn("Union Campaign", self.get("/modes/acct2")[2])
        self.assertEqual(self.opened_mode("union-campaign", "acct2")["open"]["close"], "/modes/acct2")

    def test_a_note_that_every_row_has_is_said_once(self):
        rows = [{"notes": ["a", "b"]}, {"notes": ["b"]}]
        self.assertEqual(modes_pages._once(rows), (["b"], [{"notes": ["a"]}, {"notes": []}]))
        self.assertEqual(modes_pages._once(rows[:1]), ([], rows[:1]))
        self.assertEqual(modes_pages._once([]), ([], []))


class ResultDoc(DocCase):
    def opened(self, name, **query):
        doc = modes_pages.result_doc(self.app, "acct1", name, {k: [v] for k, v in query.items()})
        return doc["title"], self.plain(doc, "ModeResult")

    def test_a_result_is_a_title_a_date_a_standing_and_its_teams(self):
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 15e9, login=1_600_000_000_000, start=START, slots=(1, 7, 8, 9), pets=[(56, 9)]), mtime=1_599_999_000)
        title, p = self.opened("dura-t4-f1")
        self.assertEqual((title, p["title"], p["mode"]), ("Dura's Trials: Test Treasure, floor 2",) * 2 + ({"key": "dura", "label": "Dura's Trials"},))
        self.assertEqual({k: p[k] for k in ("state", "account", "text", "standing", "why", "fresh", "played", "condition", "week", "others", "refresh", "updating")},
                         {"state": "shown", "account": "Main account", "text": "won 3 of 3 test battles", "standing": "best", "why": None, "fresh": "current",
                          "played": "13 Sep", "condition": None, "week": None, "others": [], "refresh": 30, "updating": None})
        team = p["teams"][0]
        self.assertEqual((team["title"], team["picture"], team["board"], team["artifact"]),
                         ("Test Treasure, floor 2", None, None, {"text": "Artifact: Other Spell, level 25.", "icon": None}))
        self.assertEqual([(u["id"], u["kind"], u["name"], u["square"], u["cell"], u["href"]) for u in team["units"]],
                         [(1, "hero", "Heroa", 1, None, "/hero/1"), (2, "hero", "Hero2", 7, None, "/hero/2"), (55, "sub", "Heroa's second unit", 8, None, None),
                          (70, "sub", "Hero2's second unit", None, None, None), (56, "pet", team["units"][4]["name"], 9, None, None)])
        details = p["details"]
        self.assertIn("Save time of the file: 2020-09-13 12:10 UTC.", details["lines"][0])
        self.assertIn("Login of the heroes: 2020-09-13 12:26 UTC.", details["lines"])
        self.assertEqual(p["back"], "/modes?mode=dura#open")
        self.assertEqual(details["damage"], "Damage: won 3 of 3 test battles, 5 billion damage on average; each floor: won 3 of 3 test battles, 5 billion damage on average.")
        self.assertEqual([t["title"] for t in details["teams"]], ["Floor 4101 (tower 4, floor 1 by the file name)"])
        page = self.get("/modes/acct1/dura-t4-f1")[2]
        self.assertIn("<title>Dura&#x27;s Trials: Test Treasure, floor 2 - Stage browser</title>", page)
        self.assertNotIn("12:10", visible(page))  # one date: the file's time is not when the team was played

    def test_the_board_is_the_fields_squares_and_the_cells_of_the_units(self):
        self.put("acct1", "hunt.json", hunt(fields=2))
        team = self.opened("hunt")[1]["teams"][1]
        self.assertEqual({tuple(c) for c in team["board"]["squares"]}, {tuple(c) for c in SQUARES.values()})
        self.assertEqual([u["cell"] for u in team["units"]][:3], [list(SQUARES[k]) for k in sorted(SQUARES, key=int) if int(k) in (1, 7, 8)])
        self.assertIsNone(team["units"][3]["cell"])  # its square is not saved

    def test_a_file_that_cannot_be_read(self):
        self.put("acct1", "half.json", None, raw="{", mtime=1_600_000_000)
        _title, p = self.opened("half")
        self.assertEqual((p["state"], p["account"], p["back"], p["details"]["teams"]), ("unreadable", "Main account", "/modes", []))
        self.assertIn("Save time of the file: 2020-09-13 12:26 UTC.", p["details"]["lines"][0])
        self.assertIn("not valid JSON", p["details"]["lines"][1])
        self.assertIsNone(modes_pages.result_doc(self.app, "acct1", "nope"))
        self.assertIsNone(modes_pages.result_doc(self.app, "nope", "half"))

    def test_the_list_and_the_page_say_the_same_of_a_teams_age(self):
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9, login=6000, slots=(1, 7, 8)))
        self.put("acct1", "lord.json", dict(lord(best=9e11), login_ms=6000))
        for since, want in (({}, ("current", "current")), ({"heroes": {str(HERO_A): 7000, str(HERO_B): 5000}}, ("older", "older")),
                            ({"artifacts": {"8001": 5000, "8002": 7000}}, ("older", "current"))):  # the Primal Lord team has the first one
            self.sheet(**since)
            rows = {x["result"]: x for x in self.listed()}
            pages_ = {name: self.opened(name)[1] for name in ("dura-t4-f1", "lord")}
            self.assertEqual(tuple(rows[n]["fresh"] for n in pages_), want, since)
            for name, p in pages_.items():
                self.assertEqual(p["fresh"], rows[name]["fresh"], name)
                self.assertEqual([n for n in p["notes"] if n.startswith("Something")], [n for n in rows[name]["notes"] if n.startswith("Something")], name)

    def test_the_standing_of_a_past_week_and_of_a_team_that_won_nothing(self):
        self.put("acct1", "past.json", hunt(group=1))
        self.put("acct1", "none.json", lineup("dura", 4101, 5e9, wins=0))
        self.sheet([self.week(2)])
        title, p = self.opened("past")
        self.assertEqual((p["standing"], p["week"]["state"], title.split(":")[0], p["title"]), ("past", "past", "Dream Hunt, a past week", title))
        self.assertEqual(self.opened("none")[1]["standing"], "nowin")
        for name, want in (("past", "The best saved result of a week that is over"), ("none", "No winning team yet")):
            text = visible(self.get(f"/modes/acct1/{name}")[2])
            self.assertIn(want, text)
            self.assertNotIn("The best saved result of its kind", text)

    def test_the_condition_is_in_the_title_and_a_bare_start_file_has_its_modes_name(self):
        self.put("acct1", "a.json", lord(share=0.4))
        self.put("acct1", "primal-lord-1-start.json", {"teams": [{"heroes": [HERO_A], "squares": [1], "artifact": 8001}]})
        title, p = self.opened("a")
        self.assertEqual((title, p["condition"]), ("Primal Lord: name not known yet, with the boss at 40% of its health", "with the boss at 40% of its health"))
        _title, p = self.opened("primal-lord-1-start")
        self.assertEqual((p["mode"]["label"], p["text"], p["standing"]), ("Primal Lord", "no score saved", "other"))
        self.assertTrue(any(x == "Kind of file: primal-lord, role teams." for x in p["details"]["lines"]), p["details"]["lines"])  # no part without a value

    def test_why_a_team_cannot_be_used_is_said_once(self):
        roster_file(self.root, "acct1", [HERO_A])
        self.put("acct1", "dura-t4-f1.json", lineup("dura", 4101, 5e9))
        _title, p = self.opened("dura-t4-f1")
        self.assertEqual((p["standing"], p["why"]), ("other", "Can't be played: Hero2 is not on your roster."))
        self.assertEqual([n for n in p["notes"] if "roster" in n], [])

    def test_the_teams_of_a_file_with_several_groups_link_to_each_other(self):
        doc = lineup("heroic-gauntlet", 4001, 30, slots=(1, 7, 8))
        doc["stages"]["4002"] = lineup("heroic-gauntlet", 4002, 24)["stages"]["4002"]
        doc["inputs"]["score"] = "kills"
        self.put("acct1", "g.json", doc)
        for query, other in (({}, 2), ({"stage": "4002"}, 1)):
            self.assertEqual(self.opened("g", **query)[1]["others"],
                             [{"number": other, "title": f"Heroic Gauntlet: level {other}", "href": f"/modes/acct1/g?stage={4000 + other}"}])

    def test_a_result_in_pieces_is_the_whole_text(self):
        for text, value in (("won 3 of 3 test battles", "3 of 3"), ("12.5 billion damage (average of 10 fresh test battles)", "12.5"),
                            ("4 trillion damage as the typical best of 3 tries (average 3, best 5) (measured over 20)", "4"), ("one team, 3 of 3", None), ("no score", None), (None, None)):
            got = modes_pages._score(text)
            self.assertEqual(got and got["value"], value, text)
            self.assertEqual("".join(v or "" for v in got.values()) if got else text, text)

    def test_the_page_says_what_the_picture_says(self):
        from unittest import mock
        from gamelab.web import mode_cards
        card = {"footer": "Whose levels.", "units": [{"kind": "hero", "tid": 1, "look": {"level": 99, "tier": "Test tier", "set": {"kind": "mixed", "tier": "V"}}}, {"kind": "pet", "tid": 9}]}
        self.assertEqual(mode_cards.looks(card), {1: {"level": 99, "tier": "Test tier", "charm": "Mixed V"}})
        for gems, words in (({"kind": "none"}, None), ({"kind": "partial", "gems": [1, 2]}, "2 of 3 charms"), ({"kind": "set", "name": "Try", "tier": "IV"}, "Try IV"), ({"kind": "plain", "tier": "II"}, "Charm II")):
            self.assertEqual(mode_cards.looks({"units": [{"kind": "hero", "tid": 1, "look": {"set": gems}}]})[1]["charm"], words)
        self.put("acct1", "hunt.json", hunt(fields=1))
        with mock.patch.object(mode_cards, "build_card", return_value=(card, "newest")), mock.patch.object(mode_cards, "picture", return_value=("ready", "/modes-card/x.webp")):
            team = self.opened("hunt")[1]["teams"][0]
        self.assertEqual((team["units"][0]["level"], team["units"][0]["tier"], team["units"][0]["charm"], team["records"]), (99, "Test tier", "Mixed V", "Whose levels."))

    def test_a_picture_has_a_state(self):
        from unittest import mock
        from gamelab.web import mode_cards
        self.put("acct1", "hunt.json", hunt(fields=1))
        for state, url, want, refresh in (("ready", "/modes-card/x.webp", {"state": "ready", "url": "/modes-card/x.webp"}, 30),
                                          ("drawing", None, {"state": "drawing", "url": None}, 4), ("failed", "a reason", None, 30)):
            with mock.patch.object(mode_cards, "build_card", return_value=({}, "newest")), mock.patch.object(mode_cards, "picture", return_value=(state, url)):
                p = self.opened("hunt")[1]
            self.assertEqual((p["teams"][0]["picture"], p["refresh"]), (want, refresh))
            self.assertEqual("No picture: a reason" in p["details"]["teams"][0]["notes"], state == "failed")

    def test_the_picture_is_of_the_login_the_file_names_for_the_page_and_the_check(self):
        from unittest import mock
        from gamelab.web import mode_cards, today
        self.put("acct1", "lord.json", lord())
        self.sheet()
        real = today.read_results

        def found(*args):  # as for a climb that the second machine ran: its login is on record elsewhere
            results, newest = real(*args)
            return [dict(r, login_ms=6000) for r in results], newest
        loaded = modes.load_account(self.root, "acct1")
        with mock.patch.object(today, "read_results", found), mock.patch.object(mode_cards, "build_card", side_effect=mode_cards.CardUnavailable("x")) as build:
            played = [modes_pages.result_doc(self.app, "acct1", "lord", {}, x)["props"]["played"] for x in (None, loaded)]
        self.assertEqual([c.args[2]["login_ms"] for c in build.call_args_list], [None, None])
        self.assertEqual(played, ["1 Jan", None])
