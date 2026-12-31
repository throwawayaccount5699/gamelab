"""`/synergy` and the hero page's "Works with" section on an invented synergy cache (no game data, no engine)."""
import itertools
import json
import unittest
from unittest import mock
from urllib.parse import parse_qs

from gamelab.web import build, store, synergy_pages
from tests.test_web_hero_pages import Base, CJK, XSS
from tests.web_nav import nav_links


def cell(v, lo=None, hi=None):
    return {"value": v, "lo": v - 0.01 if lo is None else lo, "hi": v + 0.01 if hi is None else hi, "stages": 10}


def pool_doc(ids, informative, pair_value=0.02, flat=False, lines=None, extra=None):
    n = len(ids)
    pairs = list(itertools.combinations(range(n), 2))
    pc = []
    for k in range(len(pairs)):
        v = pair_value * (1 if k % 2 == 0 else -1)
        pc.append(cell(v, -0.5, 0.5) if flat else cell(v))
    heroes = [cell(0.05 * (n - i)) for i in range(n)]
    doc = {"heroes_ids": ids, "stages": informative + 5, "winning": informative + 2, "informative": informative,
           "heroes": heroes, "pairs": pc, "lines": lines if lines is not None else {},
           "agree": {"lines": ["2", "3"], "agree": 3, "of": len(pairs)},
           "backtest": {"top": 20, "targets": 9, "hits": {"uplift": 5, "pairs": 6, "won": 8}, "lines": {}},
           "won_most": {"all": {"stages": informative, "teams": [["-".join(map(str, ids[:3])), 7]]}}}
    doc.update(extra or {})
    return doc


SQUARES = {"complete": 40, "other": 3, "tied": 0, "front": [15, 10, 5, 10], "chance": [9.6, 7.1, 8.4, 14.9], "one_row": 1,
           "heroes_ok": 6, "one_pos": 0, "positions_ok": 5, "share": 0.7, "min_screens": 10, "min_placed": 10}


def seed_synergy(db, pools=None, summary=True, squares=SQUARES):
    """Pool A: heroes 1, 2, 4, 5 (30 informative stages, line 2 with 12, line 3 with 4); pool B: heroes 2, 6, 7, 8 (20)."""
    pools = pools or [pool_doc([1, 2, 4, 5], 30, lines={"2": dict(pool_doc([1, 2, 4, 5], 12), informative=12),
                                                        "3": dict(pool_doc([1, 2, 4, 5], 4), informative=4)}),
                      pool_doc([2, 6, 7, 8], 20)]
    with db:
        db.execute("DELETE FROM synergy")
        keys = []
        for d in pools:
            k = build.pool_key(d["heroes_ids"])
            keys.append(k)
            db.execute("INSERT INTO synergy VALUES (?, ?)", (k, json.dumps(d)))
        if squares is not None:
            db.execute("INSERT INTO synergy VALUES ('squares', ?)", (json.dumps(squares),))
        if summary:
            db.execute("INSERT INTO synergy VALUES ('summary', ?)",
                       (json.dumps({"counts": {"searches": 5, "stages": 4}, "top": 20, "pools": keys}),))
    return keys


class Synergy(Base):
    def seeded(self):
        super().seeded()
        self.keys = [k[5:] for k in seed_synergy(self.db)]  # the pool ids, without "pool/"
        with self.db:  # hero 4 has a codename only; heroes 5 to 8 are in no table at all
            self.db.execute("INSERT INTO names VALUES ('unit', 4, '中文', 'miss', 'code4')")

    def props(self, query="", make=synergy_pages.synergy_doc):
        return make(self.app, parse_qs(query))["props"]

    def says(self, query=""):
        return self.props(query)["says"]

    def links(self, name, query=""):
        got = self.props(query)[name]
        return {o["label"]: o["href"] for o in got}, next(o["label"] for o in got if o["on"])

    def test_default_is_the_pool_with_the_most_informative_stages_and_the_other_is_selectable(self):
        other = f"/synergy?pool={self.keys[1]}"
        self.assertEqual(self.links("groups"), ({"4 heroes, 30 stages": "/synergy", "4 heroes, 20 stages": other}, "4 heroes, 30 stages"))
        self.assertIn("Measured over 30 stages with 4 of your heroes.", self.says())
        self.assertIn("Measured over 20 stages with 4 of your heroes.", self.says(f"pool={self.keys[1]}"))

    def test_each_choice_keeps_the_other_where_the_other_group_has_it(self):
        lines = {k: dict(pool_doc([1, 2, 4, 5], 12), informative=12) for k in ("2", "3")}
        a, b = (k[5:] for k in seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, lines=lines), pool_doc([2, 6, 7, 8], 20, lines={"2": lines["2"]})]))
        self.assertEqual(list(self.links("groups", "line=2")[0].values()), ["/synergy?line=2", f"/synergy?pool={b}&line=2"])
        self.assertEqual(list(self.links("groups", "line=3")[0].values()), ["/synergy?line=3", f"/synergy?pool={b}"])
        self.assertEqual(list(self.links("lines", f"pool={b}")[0].values()), [f"/synergy?pool={b}", f"/synergy?pool={b}&line=2"])

    def test_a_pool_with_fewer_than_twenty_informative_stages_is_not_offered(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30), pool_doc([2, 6, 7, 8], 19), pool_doc([3, 9, 10, 11], 0)])
        self.assertEqual(self.links("groups")[0], {"4 heroes, 30 stages": "/synergy"})
        self.assertEqual((self.pairs(3)["state"], self.pairs(3)["least"]), ("small", 20))
        self.assertIn("fewer than 20 stages that count, too small to measure", self.page("/hero/3"))

    def test_unknown_pool_or_line_gives_the_default_never_500(self):
        for q in ("pool=zzz", "pool=" + "0" * 12, "line=99", "line=abc", "pool=../x&line=%00", "line="):
            self.assertIn("over 30 stages", self.says(q), q)

    def test_a_line_below_ten_informative_stages_is_not_offered(self):
        self.assertEqual(self.links("lines"), ({"All": "/synergy", "line 2": "/synergy?line=2"}, "All"))
        self.assertIn("over 12 stages", self.says("line=2"))
        self.assertIn("over 30 stages", self.says("line=3"))

    def test_a_line_has_the_name_it_has_on_the_page_of_the_stage_lines(self):
        with self.db:
            for stage, line, season in ((11, 2, 101), (12, 7, 101)):
                self.db.execute("INSERT INTO stages (stage, season, line, number, kind) VALUES (?, ?, ?, 1, 'regular AFK')", (stage, season, line))
            store.set_meta(self.db, seasons=json.dumps({"101": {"title": "First Tale", "name": "Season 1"}}))
        self.assertIn("AFK stages, line 1 of 2, First Tale, Season 1", self.links("lines")[0])

    def test_wording_and_the_chance_note(self):
        body = self.page("/synergy")
        self.assertIn("Points say how much more often teams win with both heroes than each hero", body)
        self.assertNotIn("bonus", body.lower())
        self.assertEqual(self.props()["chance"], "Of 6 pairs, about 0.3 would stand here by chance.")
        seed_synergy(self.db, [pool_doc(list(range(1, 15)), 25)])
        self.assertEqual(self.props()["chance"], "Of 91 pairs, about 4.5 would stand here by chance.")

    def test_names_codename_and_id_never_chinese_and_everything_escaped(self):
        body = self.page("/synergy")
        self.assertIn("code4 (id 4)", body)  # in the names table with no English name
        self.assertIn("hero 5", body)  # in no table at all
        self.assertIn("Hero1", body)
        for path in ("/synergy", f"/synergy?pool={self.keys[1]}", "/hero/1", "/hero/2"):
            b = self.page(path)
            self.assertNotRegex(b, CJK, path)
            self.assertNotIn(XSS, b, path)

    def test_a_game_derived_string_is_escaped(self):
        with self.db:
            self.db.execute("UPDATE heroes SET json = ? WHERE id = 1",
                            (json.dumps({"id": 1, "codename": "c", "name": {"en": XSS, "status": "en"}}),))
        body = self.page("/synergy")
        self.assertNotIn(XSS, body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_the_pairs_the_heroes_and_the_table_of_all(self):
        got = self.props()
        first = got["together"][0]
        self.assertEqual(([h["name"] for h in first["heroes"]], first["points"], first["range"], first["same"]), (["Hero1", "code2 (id 2)"], "+2.00", "+1.00 to +3.00", "2 of 2"))
        self.assertEqual([len(got[k]) for k in ("together", "apart")], [3, 3])
        self.assertTrue(all(r["points"] == "-2.00" for r in got["apart"]))
        self.assertEqual([(h["hero"]["name"], h["points"], h["clear"]) for h in got["heroes"]][:2], [("Hero1", "+20.00", True), ("code2 (id 2)", "+15.00", True)])
        self.assertEqual(got["teams"], {"stages": 30, "rows": [{"heroes": [{"name": "Hero1", "href": "/hero/1", "face": None}, {"name": "code2 (id 2)", "href": "/hero/2", "face": None}, {"name": "code4 (id 4)", "href": None, "face": None}], "won": 7}]})
        self.assertEqual(got["all"]["rows"][0]["cells"], [{"points": "", "clear": False}, {"points": "+2.00", "clear": True}, {"points": "-2.00", "clear": True}, {"points": "+2.00", "clear": True}])

    def test_newer_searches_are_said_in_one_plain_sentence(self):
        self.assertIsNone(self.props()["newer"])
        with mock.patch.object(synergy_pages, "store_changed", lambda app: True):
            for make in (synergy_pages.synergy_doc, synergy_pages.guide_doc):
                self.assertEqual(self.props(make=make)["newer"], "Newer searches are not counted here yet.")

    def test_no_pair_differs_from_zero(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, flat=True)])
        self.assertIn("No pair is clearly better together here.", self.page("/synergy"))
        self.assertEqual([self.pairs(1)["group"][k] for k in ("together", "apart")], [[], []])
        self.assertIn("No pair of this hero is clearly better or worse.", self.page("/hero/1"))

    def test_no_synergy_rows_both_pages_show_the_build_command(self):
        with self.db:
            self.db.execute("DELETE FROM synergy")
        for path in ("/synergy", "/hero/1"):
            self.assertIn("tools.web build --part synergy", self.page(path))

    def pairs(self, hero):
        return synergy_pages.works_with(self.app, hero)

    def test_hero_section_searched_hero_and_a_hero_in_two_pools(self):
        got = self.pairs(2)  # in both groups: the one with more stages
        g = got["group"]
        self.assertEqual((got["state"], g["heroes"], g["stages"], g["href"]), ("in", 4, 30, f"/synergy?pool={self.keys[0]}"))
        self.assertEqual((g["points"], g["range"]), ("+15.00", "+14.00 to +16.00"))
        self.assertEqual([(p["hero"], p["points"]) for p in g["together"] + g["apart"]], [
            ({"name": "Hero1", "href": "/hero/1", "face": None}, "+2.00"), ({"name": "hero 5", "href": None, "face": None}, "+2.00"), ({"name": "code4 (id 4)", "href": None, "face": None}, "-2.00")])
        body = self.page("/hero/2")
        self.assertIn("Strong together", body)
        self.assertIn("Better apart", body)

    def test_hero_not_searched(self):
        self.assertEqual((self.pairs(3)["state"], self.pairs(3)["group"]), ("not", None))
        self.assertIn("This hero has not been searched yet", self.page("/hero/3"))

    def test_verdict_follows_the_figures_both_ways(self):
        def bt(u, p, w, total):
            return {"top": 20, "targets": total, "hits": {"uplift": u, "pairs": p, "won": w}}
        v = synergy_pages.verdict
        self.assertIn("Taking the teams that won most did best (8 of 9)", v(bt(5, 6, 8, 9))[0])
        self.assertIn("Ranking them by heroes and pairs did best (9 of 12)", v(bt(5, 9, 8, 12))[0])
        self.assertIn("Ranking teams by their single heroes did best", v(bt(9, 6, 8, 12))[0])
        self.assertIn("tie for best (7 of 12)", v(bt(7, 7, 3, 12))[0])
        self.assertIn("All three ways tie", v(bt(6, 6, 6, 12))[0])
        ceil = v(bt(77, 77, 76, 78))[0]
        self.assertIn("this test cannot tell them apart", ceil)
        adv = synergy_pages.verdict_advice
        self.assertIn("teams that keep winning were the best guide", adv(bt(5, 6, 8, 9)))
        self.assertIn("heroes and pairs together were the best guide", adv(bt(5, 9, 8, 12)))
        self.assertIn("the single heroes were the best guide", adv(bt(9, 6, 8, 12)))
        self.assertIn("no way of picking teams was better", adv(bt(77, 77, 76, 78)))
        self.assertIn("no way of picking teams was better", adv(bt(6, 6, 6, 12)))

    def test_pages_say_which_ranking_won_or_that_it_is_a_tie(self):
        body = self.page("/synergy")
        self.assertIn("Taking the teams that won most did best (8 of 9)", body)
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, extra={"backtest": {"top": 20, "targets": 78, "lines": {},
                                                                              "hits": {"uplift": 77, "pairs": 77, "won": 76}}})])
        body = self.page("/synergy")
        self.assertIn("this test cannot tell them apart", body)
        self.assertNotIn("did best", body)
        guide = self.page("/guide")
        self.assertIn("no way of picking teams was better", guide)
        self.assertNotIn("best guide", guide)

    def test_lines_sort_numerically_and_a_search_without_a_line_is_labelled(self):
        lines = {k: dict(pool_doc([1, 2, 4, 5], 12), informative=12) for k in ("10", "9", "dura", "")}
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, lines=lines, extra={"won_most": {
            "all": {"stages": 30, "teams": []}, "": {"stages": 4, "teams": [["1-2-4", 2]]}}})])
        self.assertEqual([*self.links("lines")[0].items()], [("All", "/synergy"), ("line 9", "/synergy?line=9"), ("line 10", "/synergy?line=10"),
                                                            ("no line", "/synergy?line=-"), ("line dura", "/synergy?line=dura")])
        self.assertIn("over 12 stages", self.says("line=-"))
        self.assertEqual([x["title"] for x in self.section(4)["lists"]], ["no line"])  # the only one with a team

    def section(self, n):
        return self.props(make=synergy_pages.guide_doc)["sections"][n - 1]

    def test_a_pool_with_no_lines_does_not_print_an_empty_sign_count(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30)])
        self.assertIsNone(self.props()["together"][0]["same"])
        self.assertEqual(self.section(3)["lists"][0]["rows"][0]["text"], "+2.00 points")

    def test_nav_has_synergy(self):
        self.assertEqual(nav_links(self.page("/heroes"))["Hero synergy"], "/synergy")

    def test_pool_and_hero_helpers(self):
        self.assertEqual(synergy_pages.points(0.0125), "+1.25")
        self.assertEqual(synergy_pages.points(-0.02), "-2.00")
        self.assertEqual(synergy_pages.default_pool({}), None)


class Guide(Synergy):
    def how(self, title):
        return " ".join(d["text"] for d in self.props(make=synergy_pages.guide_doc)["details"] if d["title"] == title)

    def test_seven_sections_with_their_ids_and_numbers_from_the_cache(self):
        body = self.page("/guide")
        for i in range(1, 8):
            self.assertIn(f'id="s{i}"', body)
            self.assertIn(f'href="#s{i}"', body)
        one = self.section(1)
        self.assertEqual((one["title"], one["finding"]), ("1. What decides a win", "Which heroes you take matters more than which pairs they make."))
        self.assertEqual(one["says"][0], "One hero moves the result by +5.00 to +20.00 points, one pair by -2.00 to +2.00.")
        for want in ("Over 9 stages", "by single heroes found one on 5", "by heroes and pairs on 6", "on the other lines on 8", "did best (8 of 9)"):
            self.assertIn(want, self.how("What decides a win"))
        self.assertTrue(all(len(self.section(i)["says"]) <= 2 for i in range(1, 8)))

    def test_a_finding_follows_the_numbers(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, pair_value=0.5)])
        self.assertEqual(self.section(1)["finding"], "Which pairs you take matters more than which single heroes.")
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, flat=True, extra={"heroes": [cell(0.01, -0.1, 0.1)] * 4, "won_most": {}, "winning": 35})])
        self.assertEqual([self.section(i)["finding"] for i in (2, 3, 4, 5)], [synergy_pages.NOTHING] * 3 + ["Each of the 35 searched stages has a winning team."])
        self.assertEqual([self.section(i)["lists"] for i in (2, 3)], [[], []])

    def test_section_two_and_four_have_their_lists(self):
        self.assertEqual(self.section(2)["finding"], "4 of 4 heroes clearly help the teams they are in.")
        self.assertEqual(self.section(2)["lists"][0]["rows"][0], {"heroes": [{"name": "Hero1", "href": "/hero/1", "face": None}], "join": "", "text": "+20.00 points (+19.00 to +21.00)"})
        self.assertEqual(self.section(4)["finding"], "One team won 7 of 30 stages. Try the teams that win most first.")
        self.assertEqual((self.section(4)["lists"][0]["title"], self.section(4)["lists"][0]["rows"][0]["text"]), ("line 2", "won 7 of 30 stages"))

    def test_section_seven_states_the_squares_counts_and_claims_no_per_hero_rule(self):
        s, how = self.section(7), self.how("Squares")
        self.assertEqual((s["finding"], s["says"]), (synergy_pages.NOTHING, ["One row was best on at least 70% of the screens for 1 of 6 heroes.",
                         "The best number of heroes in the front row was 0 on 15, 1 on 10, 2 on 5, 3 on 10, of 40 screens."]))
        for want in ("40 complete screens are stored; 3 groups were not used", "the expected split is 0 on 10, 1 on 7, 2 on 8, 3 on 15", "The largest gap is +5 screens at count 0",
                     "so the spread is not offered as a finding", "cannot be told apart here", "0 of 5 places had one best row", "does not say which squares suit a given enemy"):
            self.assertIn(want, how)

    def test_section_seven_follows_the_figures(self):
        seed_synergy(self.db, squares=dict(SQUARES, one_row=5, front=[0, 0, 0, 40]))
        self.assertEqual(self.section(7)["finding"], "Most heroes had one row that was best on most of their screens, in these screens only.")
        seed_synergy(self.db, squares=dict(SQUARES, heroes_ok=0, one_row=0))
        self.assertEqual((self.section(7)["finding"], self.section(7)["says"][0]), (synergy_pages.NOTHING, "No hero stood in 10 complete screens."))
        seed_synergy(self.db, squares=dict(SQUARES, front=[0, 0, 0, 0], complete=0))
        self.assertIn("No complete screen has a best front row to report.", self.section(7)["says"])

    def test_section_seven_without_the_row_says_to_build(self):
        seed_synergy(self.db, squares=None)
        self.assertEqual((self.section(7)["id"], self.section(7)["finding"]), ("s7", "The squares have not been counted yet."))
        self.assertIn("tools.web build --part synergy", self.how("Squares"))

    def test_section_five_states_the_no_winner_count_and_no_invented_total(self):
        s, how = self.section(5), self.how("Where composition did not help")
        self.assertEqual(s["finding"], "On 3 of 35 searched stages no team of these 4 heroes won.")
        self.assertEqual(s["says"], ["That does not rule out a win on another try, on other squares, with other heroes or at other levels."])
        for want in ("one placement of squares", "Only the 4 heroes searched are covered", "no share of the roster is given", "fewer than 20 stages that count, or never"):
            self.assertIn(want, how)

    def test_nav_has_guide_and_the_page_is_safe(self):
        self.assertEqual(nav_links(self.page("/heroes"))["Formation guide"], "/guide")
        body = self.page("/guide")
        self.assertNotRegex(body, CJK)
        self.assertNotIn(XSS, body)
        self.assertNotIn("bonus", body.lower())

    def test_guide_lists_only_intervals_that_exclude_zero_and_says_about_chance(self):
        self.assertEqual([x["title"] for x in self.section(3)["lists"]], ["Keep together", "Keep apart"])
        self.assertIn("About 0.3 would stand here by chance", self.section(3)["says"][0])
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, flat=True)])
        self.assertEqual((self.section(3)["finding"], self.section(3)["lists"]), (synergy_pages.NOTHING, []))

    def test_no_rows_shows_the_build_command(self):
        with self.db:
            self.db.execute("DELETE FROM synergy")
        self.assertIn("tools.web build --part synergy", self.page("/guide"))

    def test_an_escaped_name(self):
        with self.db:
            self.db.execute("UPDATE heroes SET json = ? WHERE id = 1",
                            (json.dumps({"id": 1, "codename": "c", "name": {"en": XSS, "status": "en"}}),))
        body = self.page("/guide")
        self.assertNotIn(XSS, body)
        self.assertIn("&lt;script&gt;", body)


if __name__ == "__main__":
    unittest.main()
