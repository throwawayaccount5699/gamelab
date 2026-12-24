"""`/synergy` and the hero page's "Works with" section on an invented synergy cache (no game data, no engine)."""
import itertools
import json
import unittest

from gamelab.web import build, store, synergy_pages
from tests.test_web_hero_pages import Base, CJK, XSS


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

    def test_default_is_the_pool_with_the_most_informative_stages_and_the_other_is_selectable(self):
        body = self.page("/synergy")
        self.assertIn("30 informative stages", body)
        self.assertIn("Shown here: 30 informative stages", body)
        other = f"/synergy?pool={self.keys[1]}"
        self.assertIn(other, body)
        self.assertIn("Shown here: 20 informative stages", self.page(other))

    def test_a_pool_with_fewer_than_twenty_informative_stages_is_not_offered(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30), pool_doc([2, 6, 7, 8], 19), pool_doc([3, 9, 10, 11], 0)])
        body = self.page("/synergy")
        self.assertEqual(body.count("pool of 4"), 1)  # the only pool offered is shown, not linked
        self.assertIn("searched only in pools too small to measure (fewer than 20 informative stages)", self.page("/hero/3"))
        self.assertNotIn("not in any complete search", self.page("/hero/3"))

    def test_unknown_pool_or_line_gives_the_default_never_500(self):
        for q in ("pool=zzz", "pool=" + "0" * 12, "line=99", "line=abc", "pool=../x&line=%00", "line="):
            body = self.page("/synergy?" + q)
            self.assertIn("Shown here: 30 informative stages", body, q)

    def test_a_line_below_ten_informative_stages_is_not_offered(self):
        body = self.page("/synergy")
        self.assertIn("line=2", body)
        self.assertNotIn("line=3", body)
        self.assertIn("Shown here: 12 informative stages", self.page("/synergy?line=2"))
        self.assertIn("Shown here: 30 informative stages", self.page("/synergy?line=3"))

    def test_wording_and_the_chance_note(self):
        body = self.page("/synergy")
        self.assertIn("points of win share beyond what the two heroes' own averages predict", body)
        self.assertNotIn("bonus", body.lower())
        self.assertIn("about 0.3 of 6 intervals would exclude zero by chance", body)
        ids = list(range(1, 15))
        with self.db:
            self.db.execute("DELETE FROM synergy")
        seed_synergy(self.db, [pool_doc(ids, 25)])
        self.assertIn("about 4.5 of 91 intervals would exclude zero by chance", self.page("/synergy"))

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

    def test_pair_cells_carry_a_class(self):
        body = self.page("/synergy")
        for cls in ("syn-above", "syn-below"):
            self.assertIn(cls, body)
        self.assertIn("+2.00", body)

    def test_no_pair_differs_from_zero(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, flat=True)])
        self.assertIn("No pair differs from zero here", self.page("/synergy"))
        self.assertIn("No pair of this hero differs from zero", self.page("/hero/1"))

    def test_no_synergy_rows_both_pages_show_the_build_command(self):
        with self.db:
            self.db.execute("DELETE FROM synergy")
        for path in ("/synergy", "/hero/1"):
            self.assertIn("tools.web build --part synergy", self.page(path))

    def test_hero_section_searched_hero_and_a_hero_in_two_pools(self):
        body = self.page("/hero/2")  # in both pools: the pool with more informative stages
        self.assertIn("In the pool of 4 heroes (30 informative stages)", body)
        self.assertIn("Pairs above zero", body)
        self.assertIn("Pairs below zero", body)
        self.assertLessEqual(body.count("<li>"), 6 + 0 * body.count("<li>"))
        self.assertIn(f"/synergy?pool={self.keys[0]}", body)

    def test_hero_not_searched(self):
        self.assertIn("not in any complete search", self.page("/hero/3"))
        self.assertNotIn("too small to measure", self.page("/hero/3"))

    def test_verdict_follows_the_figures_both_ways(self):
        def bt(u, p, w, total):
            return {"top": 20, "targets": total, "hits": {"uplift": u, "pairs": p, "won": w}}
        v = synergy_pages.verdict
        self.assertIn("Taking the teams that won most did best (8 of 9)", v(bt(5, 6, 8, 9))[0])
        self.assertIn("Ranking by uplift and pair synergy did best (9 of 12)", v(bt(5, 9, 8, 12))[0])
        self.assertIn("Ranking by hero uplift alone did best", v(bt(9, 6, 8, 12))[0])
        self.assertIn("tie for best at 7 of 12", v(bt(7, 7, 3, 12))[0])
        self.assertIn("All three rankings tie", v(bt(6, 6, 6, 12))[0])
        ceil = v(bt(77, 77, 76, 78))[0]
        self.assertIn("at the ceiling and the test cannot tell them apart", ceil)
        adv = synergy_pages.verdict_advice
        self.assertIn("teams that keep winning are the best guide", adv(bt(5, 6, 8, 9)))
        self.assertIn("pair synergy did best", adv(bt(5, 9, 8, 12)))
        self.assertIn("uplift alone did best", adv(bt(9, 6, 8, 12)))
        self.assertIn("no reason to prefer one guide", adv(bt(77, 77, 76, 78)))
        self.assertIn("no reason to prefer one guide", adv(bt(6, 6, 6, 12)))

    def test_pages_say_which_ranking_won_or_that_it_is_a_tie(self):
        body = self.page("/synergy")
        self.assertIn("Taking the teams that won most did best (8 of 9)", body)
        self.assertNotIn("predicts more than the pair numbers", body)
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, extra={"backtest": {"top": 20, "targets": 78, "lines": {},
                                                                              "hits": {"uplift": 77, "pairs": 77, "won": 76}}})])
        body = self.page("/synergy")
        self.assertIn("ceiling", body)
        self.assertNotIn("did best", body)
        guide = self.page("/guide")
        self.assertIn("no reason to prefer one guide", guide)
        self.assertNotIn("best guide", guide)

    def test_lines_sort_numerically_and_a_search_without_a_line_is_labelled(self):
        lines = {k: dict(pool_doc([1, 2, 4, 5], 12), informative=12) for k in ("10", "9", "dura", "")}
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, lines=lines, extra={"won_most": {
            "all": {"stages": 30, "teams": []}, "": {"stages": 4, "teams": [["1-2-4", 2]]}}})])
        body = self.page("/synergy")
        order = [body.index(f'line={x}"') for x in ("9", "10", "dura")]
        self.assertEqual(order, sorted(order))
        self.assertIn("no line", body)
        self.assertIn('line=-"', body)
        self.assertIn("Shown here: 12 informative stages", self.page("/synergy?line=-"))
        self.assertNotIn("line </", body)
        guide = self.page("/guide")
        self.assertLess(guide.index("line 9"), guide.index("line 10"))
        self.assertIn("<h3>no line</h3>", guide)

    def test_a_pool_with_no_lines_does_not_print_an_empty_sign_count(self):
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30)])
        self.assertNotIn("(- lines", self.page("/guide"))
        self.assertNotIn("None lines", self.page("/guide"))
        self.assertNotIn("lines with the same sign)", self.page("/guide"))

    def test_nav_has_synergy(self):
        self.assertIn('<a href="/synergy">Synergy</a>', self.page("/heroes"))

    def test_pool_and_hero_helpers(self):
        self.assertEqual(synergy_pages.points(0.0125), "+1.25")
        self.assertEqual(synergy_pages.points(-0.02), "-2.00")
        self.assertEqual(synergy_pages.default_pool({}), None)


class Guide(Synergy):
    def test_seven_sections_and_numbers_from_the_cache(self):
        body = self.page("/guide")
        for i in range(1, 8):
            self.assertIn(f'id="s{i}"', body)
        self.assertIn("held a winner on 5", body)  # uplift alone (the fixture's back-test)
        self.assertIn("adding pair synergy, 6", body)
        self.assertIn("on the other lines, 8", body)
        self.assertIn("Over 9 stages", body)
        self.assertNotIn("253", body)

    def test_section_seven_states_the_squares_counts_and_claims_no_per_hero_rule(self):
        body = self.page("/guide")
        self.assertIn("The store holds 40 complete screens; 3 groups were not used", body)
        self.assertIn("was 0 on 15, 1 on 10, 2 on 5, 3 on 10, of 40 screens", body)
        self.assertIn("the expected split is 0 on 10, 1 on 7, 2 on 8, 3 on 15", body)
        self.assertIn("The largest gap is +5 screens at count 0", body)
        self.assertIn("so the spread is not offered as a finding", body)
        self.assertIn("for 1 of 6 heroes with at least 10 screens, so no row is claimed for any hero", body)
        self.assertIn("cannot be told apart here", body)
        self.assertIn("0 of 5 places had one best row", body)
        self.assertIn("does not say which squares suit a given enemy", body)
        self.assertNotIn("most heroes", body)

    def test_section_seven_follows_the_figures(self):
        seed_synergy(self.db, squares=dict(SQUARES, one_row=5, front=[0, 0, 0, 40]))
        body = self.page("/guide")
        self.assertIn("so most heroes had one row that was best on most of their screens", body)
        seed_synergy(self.db, squares=dict(SQUARES, heroes_ok=0, one_row=0))
        self.assertIn("so no per-hero figure is given", self.page("/guide"))
        seed_synergy(self.db, squares=dict(SQUARES, front=[0, 0, 0, 0], complete=0))
        self.assertIn("No complete screen has a best front-row count to report", self.page("/guide"))

    def test_section_seven_without_the_row_says_to_build(self):
        seed_synergy(self.db, squares=None)
        body = self.page("/guide")
        self.assertIn('id="s7"', body)
        self.assertIn("The squares counts are not built", body)

    def test_section_five_states_the_no_winner_count_and_no_invented_total(self):
        body = self.page("/guide")
        self.assertIn("3 of 35 searched stages have no winning team among the teams of these 4 heroes", body)
        self.assertIn("the one seed and the one placement of squares each search used", body)
        for word in ("other seeds", "other squares", "the current engine", "other heroes or levels"):
            self.assertIn(word, body)
        self.assertNotIn("cannot help", body)
        self.assertIn("searched only in pools too small to measure", body)
        self.assertIn("Only the 4 heroes searched are covered", body)
        self.assertIn("do not record how many heroes the account owns", body)
        self.assertNotIn("every other hero was never searched", body)
        self.assertNotIn("120", body)

    def test_nav_has_guide_and_the_page_is_safe(self):
        self.assertIn('<a href="/guide">Guide</a>', self.page("/heroes"))
        body = self.page("/guide")
        self.assertNotRegex(body, CJK)
        self.assertNotIn(XSS, body)
        self.assertNotIn("bonus", body.lower())

    def test_guide_lists_only_intervals_that_exclude_zero_and_says_about_chance(self):
        body = self.page("/guide")
        self.assertIn("Keep together", body)
        self.assertIn("Keep apart", body)
        self.assertIn("about 0.3 would do so by chance alone", body)
        seed_synergy(self.db, [pool_doc([1, 2, 4, 5], 30, flat=True)])
        body = self.page("/guide")
        self.assertIn("No pair differs from zero", body)
        self.assertNotIn("Keep together", body)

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
