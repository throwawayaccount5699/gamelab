"""The story pages (WEB-4 step 9) on an invented lore cache: no game files, no engine, no language table."""
import json
import tempfile
import time
import unittest
from types import SimpleNamespace

from gamelab.web import build, lore_pages, server, store
from tests.test_web_lore_build import data, data_unlisted, t, unlisted

NO = {"en": "", "status": "empty"}


def story_data():
    d = data()
    d["chapters"].append({"id": 2, "name": t("Second", status="miss"), "order": t("o"), "text": t(""), "tip": t("")})
    named = {"id": 20001, "chapter": 2, "type": 1, "name": t("Named"), "steps": []}
    lost = {"id": 20002, "chapter": 2, "type": 1, "name": t("zz", status="miss"), "steps": []}
    branch = {"id": 20003, "chapter": 2, "type": 2, "name": t("Br"),
              "steps": [{"task": 1, "step": 1, "story": t("only text"), "detail": t(""), "plots": []},
                        {"task": 1, "step": 2, "story": t("tell"), "detail": t(""),
                         "plots": [{"id": 800, "kind": "k", "des": t("pdes"), "outline": {"en": "outline here", "status": "en"}},
                                   {"id": 500, "kind": "k", "des": t("pd"), "outline": NO}]}]}
    d["lines"] += [lost, named, branch]
    row = lambda i, sp, text, choice=0: {"id": i, "plot": i // 100, "n": i % 100, "speaker": sp, "text": text,
                                         "gendered": False, "choice": choice, "dgender": False, "plain": "en"}
    d["dialogue"] = [
        row(50001, t("Ann"), t("hello"), 7), row(50002, t("Ann", status="miss"), t("masc", "wmn")),
        row(50003, NO, t("narration")), row(50004, t("Ann"), t("in branch"))]
    d["choices"] = [
        {"choice": 7, "i": 1, "text": t("yes"), "empty": False, "statements": [50004, 90001], "last": 0, "next": 0},
        {"choice": 7, "i": 2, "text": t("no"), "empty": False, "statements": [], "last": 0, "next": 0},
        {"choice": 7, "i": 3, "text": t("none here"), "empty": False, "statements": [90002], "last": 0, "next": 0}]
    d["plots"][800] = {"skip": t("sk"), "kind": "k", "mode": "M", "file": "F"}
    return d


class Story(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = store.open_store(self.tmp.name)
        self.addCleanup(self.db.close)
        build.build_lore(self.db, story_data(), {}, {"pack_hash": "p"})
        self.db.commit()
        self.app = SimpleNamespace(db=self.db, banners=[])

    def line(self, lid, q=None):
        return lore_pages.line_page(self.app, lid, q or {})

    def test_an_untranslated_line_name_shows_line_id(self):
        page = lore_pages.chapter_page(self.app, 2, {})
        self.assertIn(">line 20002</a>", page)
        self.assertNotIn("zz", page)
        self.assertIn("<h2>line 20002</h2>", self.line(20002))

    def test_chapter_lists_lines_by_type_named_first(self):
        page = lore_pages.chapter_page(self.app, 2, {})
        self.assertLess(page.index("Main lines"), page.index("Branch lines"))
        self.assertLess(page.index(">Named</a>"), page.index(">line 20002</a>"))
        self.assertIn("3 story lines.", page)

    def test_a_plot_with_a_summary_and_no_dialogue_shows_the_summary(self):
        page = self.line(20003)
        self.assertIn("outline here", page)
        self.assertEqual(self.db.execute("SELECT json FROM lore_plots WHERE plot=800").fetchone()[0].count('"n"'), 0)

    def test_gender_f_changes_a_gendered_line(self):
        self.assertIn("masc", self.line(20003, {}))
        self.assertNotIn("wmn", self.line(20003, {}))
        self.assertIn("wmn", self.line(20003, {"g": ["f"]}))
        self.assertNotIn("masc", self.line(20003, {"g": ["f"]}))
        self.assertIn("?g=f", self.line(20003))

    def test_speaker_miss_and_empty_speaker(self):
        page = self.line(20003)
        self.assertIn("speaker 50002", page)
        self.assertRegex(page, r'<p class="dline" data-row="50003" data-status="en">narration</p>')  # an empty speaker shows no speaker
        self.assertIn('<b class="speaker">Ann</b>', page)

    def test_a_choice_lists_its_options_and_only_statements_of_its_own_plot(self):
        page = self.line(20003)
        self.assertEqual(page.count("in branch"), 1)  # under its option only, not in the main list too
        self.assertIn("alternatives", page)
        self.assertIn("<li>yes", page)
        self.assertIn("<li>no</li>", page)
        self.assertLess(page.index("hello"), page.index('<ol class="choice">'))
        self.assertIn("<li>none here<p class=\"muted\">branch not in this plot</p></li>", page)
        self.assertNotIn("<li>no<p", page)  # an option with no branch rows has no marker
        self.assertLess(page.index('<ol class="choice">'), page.index("masc"))  # the options follow their row

    def test_a_step_with_no_plot_shows_its_text_alone(self):
        page = self.line(20003)
        self.assertIn("<p>only text</p>", page)
        self.assertIn("Step 1.1", page)

    def test_every_dialogue_page_says_the_order_is_by_line_id(self):
        self.assertIn("line-id order", self.line(20003))

    def test_story_page_counts_come_from_the_rows(self):
        page = lore_pages.story_page(self.app, {})
        self.assertIn("2 chapters, 5 story lines.", page)
        self.db.execute("DELETE FROM lore_docs WHERE kind='line' AND id='20002'")
        self.assertIn("2 chapters, 4 story lines.", lore_pages.story_page(self.app, {}))
        self.assertIn(">chapter 2</a>", page)  # an untranslated chapter name

    def test_routes(self):
        for path, code in (("/lore/story", 200), ("/lore/chapter/1", 200), ("/lore/line/20003", 200),
                           ("/lore/chapter/99", 404), ("/lore/line/99", 404), ("/lore/line/x", 404)):
            self.assertEqual(server.route(self.app, path, {})[0], code, path)

    def test_no_rows_names_the_build_command(self):
        db = store.open_store(self.tmp.name + "/empty")
        self.addCleanup(db.close)
        app = SimpleNamespace(db=db, banners=[])
        for page in (lore_pages.story_page(app, {}),):
            self.assertIn("build --part lore", page)

    def test_a_large_line_renders_quickly(self):
        d = story_data()
        d["dialogue"] += [{"id": 60000 + i, "plot": 600, "n": i, "speaker": t("S"), "text": t("x" * 40),
                           "gendered": False, "choice": 0, "dgender": False, "plain": "en"} for i in range(1, 100)]
        build.build_lore(self.db, d, {}, {})
        start = time.time()
        self.assertGreater(len(self.line(10002)), 5000)
        self.assertLess(time.time() - start, 1.0)

    def test_text_is_escaped(self):
        d = story_data()
        d["dialogue"][0]["text"] = t("<script>alert(1)</script>")
        build.build_lore(self.db, d, {}, {})
        self.assertNotIn("<script>", self.line(20003))


def br(d):
    return next(ln for ln in d["lines"] if ln["id"] == 20003)


def story_db(tweak):
    """(app, cleanup list) over a cache built from `story_data()` after `tweak(data)`."""
    tmp = tempfile.TemporaryDirectory()
    db = store.open_store(tmp.name)
    d = story_data()
    tweak(d)
    build.build_lore(db, d, {}, {"pack_hash": "p"})
    db.commit()
    return SimpleNamespace(db=db, banners=[]), (tmp, db)


class Untranslated(unittest.TestCase):
    """A miss or placeholder is shown as the not-translated note, never hidden as "no text"."""

    def make(self, tweak):
        app, (tmp, db) = story_db(tweak)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.close)
        return app

    def test_a_step_story_or_detail_miss_shows_the_note(self):
        def tw(d):
            br(d)["steps"][0]["story"] = t("zz", status="miss")
            br(d)["steps"][0]["detail"] = t("yy", status="placeholder")
        app = self.make(tw)
        page = lore_pages.line_page(app, 20003, {})
        self.assertEqual(page.count(lore_pages.NOT_TRANSLATED), 2)
        self.assertNotIn("no text in the cache", page)
        self.assertNotIn("zz", page)

    def test_no_text_in_the_cache_only_when_the_step_has_none(self):
        def tw(d):
            br(d)["steps"][0]["story"] = t("", status="empty")
        self.assertIn("no text in the cache", lore_pages.line_page(self.make(tw), 20003, {}))

    def test_a_plot_description_miss_shows_the_note(self):
        def tw(d):
            br(d)["steps"][1]["plots"][0]["des"] = t("zz", status="miss")
        page = lore_pages.line_page(self.make(tw), 20003, {})
        self.assertRegex(page, r"<h4>Plot 800 <span class=\"muted\"><span class=\"muted\">" + lore_pages.NOT_TRANSLATED)

    def test_an_outline_miss_on_a_plot_with_no_dialogue_shows_the_note(self):
        def tw(d):
            br(d)["steps"][1]["plots"][0]["outline"] = {"en": "", "status": "miss"}
        page = lore_pages.line_page(self.make(tw), 20003, {})
        self.assertRegex(page, r'<p class="summary"><span class="muted">' + lore_pages.NOT_TRANSLATED)
        self.assertNotIn("outline here", page)

    def test_chapter_text_and_tip_miss_show_the_note(self):
        def tw(d):
            d["chapters"][0]["text"] = t("zz", status="miss")
            d["chapters"][0]["tip"] = t("yy", status="placeholder")
        page = lore_pages.chapter_page(self.make(tw), 1, {})
        self.assertEqual(page.count(lore_pages.NOT_TRANSLATED), 2)

    def test_an_empty_chapter_text_shows_nothing(self):
        page = lore_pages.chapter_page(self.make(lambda d: None), 1, {})
        self.assertNotIn(lore_pages.NOT_TRANSLATED, page)


class Nested(unittest.TestCase):
    def page(self, rows, options):
        def tw(d):
            d["dialogue"] = [{"id": 60000 + n, "plot": 600, "n": n, "speaker": t("S"), "text": t(f"row{n}"),
                              "gendered": False, "choice": c, "dgender": False, "plain": "en"} for n, c in rows]
            d["choices"] = [{"choice": c, "i": i, "text": t(f"opt{c}{i}"), "empty": False, "statements": st, "last": 0,
                             "next": 0} for c, i, st in options]
        app, (tmp, db) = story_db(tw)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.close)
        return lore_pages.plot_page(app, 600, {})

    def test_a_branch_row_that_names_a_choice_shows_its_own_options(self):
        page = self.page([(1, 11), (2, 12), (3, 0), (4, 0)],
                         [(11, 1, [60002]), (11, 2, [60004]), (12, 1, [60003])])
        for n in (1, 2, 3, 4):
            self.assertEqual(page.count(f" row{n}</p>"), 1, n)
        self.assertLess(page.index("opt111"), page.index("row2"))
        self.assertLess(page.index("row2"), page.index("opt121"))
        self.assertLess(page.index("opt121"), page.index("row3"))

    def test_branches_that_loop_back_are_each_shown_once(self):
        page = self.page([(1, 11), (2, 12)], [(11, 1, [60002]), (12, 1, [60001])])
        self.assertEqual(page.count(" row1</p>"), 1)
        self.assertEqual(page.count(" row2</p>"), 1)
        self.assertIn("branch returns to row 60001", page)


class Outline(unittest.TestCase):
    def test_an_outline_shows_above_the_dialogue_of_the_same_plot(self):
        app, (tmp, db) = story_db(lambda d: None)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.close)
        page = lore_pages.line_page(app, 10001, {})  # plot 500: outline "ol" and dialogue
        self.assertIn('<p class="summary">ol</p>', page)
        self.assertLess(page.index('<p class="summary">ol</p>'), page.index('class="dline"'))

    def test_skip_text_shows_on_the_plot(self):
        app, (tmp, db) = story_db(lambda d: None)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.close)
        self.assertIn("Skip text: sk", lore_pages.line_page(app, 10001, {}))
        self.assertIn("Skip text: sk", lore_pages.plot_page(app, 500, {}))

    def test_a_type_without_a_name_is_labelled_type_n(self):
        app, (tmp, db) = story_db(lambda d: d["lines"].append(
            {"id": 20009, "chapter": 2, "type": 9, "name": t("odd"), "steps": []}))
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.close)
        self.assertIn("<h2>type 9 lines</h2>", lore_pages.chapter_page(app, 2, {}))


class Talk(unittest.TestCase):
    """Plots no step lists: 120 invented plots of kind `kz` (ids 9000..9119), one of kind `ky`; the story data's own
    unlisted plot 700 has kind ``."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = store.open_store(self.tmp.name)
        self.addCleanup(self.db.close)
        d = story_data()
        for i in range(120):
            d["dialogue"].append({"id": (9000 + i) * 100 + 1, "plot": 9000 + i, "n": 1, "speaker": t("S"),
                                  "text": t(f"talk {9000 + i}"), "gendered": False, "choice": 0, "dgender": False,
                                  "plain": "en"})
            d["plots"][9000 + i] = {"skip": t(""), "kind": "kz", "mode": "M", "file": "F"}
        d["dialogue"].append({"id": 950001, "plot": 9500, "n": 1, "speaker": t("S"), "text": t("other kind"),
                              "gendered": False, "choice": 0, "dgender": False, "plain": "en"})
        d["dialogue"].append({"id": 70001, "plot": 700, "n": 1, "speaker": t("S"), "text": t("no head"),
                              "gendered": False, "choice": 0, "dgender": False, "plain": "en"})
        d["plots"][9500] = {"skip": t(""), "kind": "ky", "mode": "M", "file": "F"}
        build.build_lore(self.db, d, {}, {"pack_hash": "p"})
        self.db.commit()
        self.app = SimpleNamespace(db=self.db, banners=[])

    def talk(self, ch, kind, **q):
        return lore_pages.talk_page(self.app, ch, kind, {k: [v] for k, v in q.items()})

    def test_fifty_a_page_in_id_order(self):
        p1, p3 = self.talk(0, "kz"), self.talk(0, "kz", page="3")
        self.assertEqual(p1.count('<div class="plot">'), 50)
        self.assertLess(p1.index("Plot 9000<"), p1.index("Plot 9049<"))
        self.assertNotIn("Plot 9050<", p1)
        self.assertEqual(p3.count('<div class="plot">'), 20)  # 120 plots: 50, 50, 20
        self.assertIn("page 3 of 3", p3)
        self.assertIn("line-id order", p1)

    def test_a_bad_page_number_is_404(self):
        for bad in ("0", "-1", "x", "", "4", "1.5", "99999999999"):
            if bad == "":
                continue  # an empty value is read as absent, as every other page does
            self.assertIsNone(self.talk(0, "kz", page=bad), bad)
            self.assertEqual(server.route(self.app, "/lore/talk/0/kz", {"page": [bad]})[0], 404, bad)
        self.assertEqual(server.route(self.app, "/lore/talk/0/kz", {"page": ["3"]})[0], 200)

    def test_an_unknown_kind_or_chapter_is_404(self):
        self.assertIsNone(self.talk(0, "nope"))
        self.assertIsNone(self.talk(77, "kz"))
        self.assertEqual(server.route(self.app, "/lore/talk/77/kz", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/talk/0/nope", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/talk/x/kz", {})[0], 404)

    def test_a_plot_with_no_chapter_goes_under_no_chapter(self):
        page = self.talk(0, "ky")
        self.assertIn("Plot 9500<", page)
        self.assertIn("chapter unknown (no step lists these), ky", page)
        story = lore_pages.story_page(self.app, {})
        self.assertIn('href="/lore/talk/0/kz?g=m"', story)
        self.assertIn("chapter unknown (no step lists these), no kind", story)  # plot 700: no head, so no kind (path segment `-`)
        self.assertIn("Plot 700<", self.talk(0, "-"))

    def test_a_group_with_no_plots_is_404(self):
        self.assertIsNone(self.talk(1, "kz"))  # chapter 1 exists, but no plot of that group is unlisted
        self.assertIsNone(self.talk(0, "kz", page="4"))
        self.assertEqual(server.route(self.app, "/lore/talk/1/kz", {})[0], 404)

    def test_a_listed_plot_is_on_no_talk_page(self):
        self.assertNotIn("Plot 500<", self.talk(0, "-"))
        self.assertNotIn("Plot 800<", self.talk(0, "-"))

    def test_plot_page(self):
        page = lore_pages.plot_page(self.app, 9001, {})
        self.assertIn("talk 9001", page)
        self.assertIn("no story step lists it", page)
        self.assertIn("listed by", lore_pages.plot_page(self.app, 500, {}))
        self.assertIn('href="/lore/line/20003?g=m"', lore_pages.plot_page(self.app, 500, {}))
        self.assertIsNone(lore_pages.plot_page(self.app, 123456, {}))
        self.assertEqual(server.route(self.app, "/lore/plot/123456", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/plot/9001", {})[0], 200)

    def test_gender_link_and_page_links(self):
        page = self.talk(0, "kz", page="2", g="f")
        self.assertIn("?page=1&amp;g=f", page)
        self.assertIn("?page=3&amp;g=f", page)
        self.assertIn("<b>2</b>", page)

    def test_a_long_group_links_its_first_last_and_nearby_pages(self):
        d = story_data()
        d["dialogue"] = [{"id": (7000 + i) * 100 + 1, "plot": 7000 + i, "n": 1, "speaker": t("S"), "text": t("x"),
                          "gendered": False, "choice": 0, "dgender": False, "plain": "en"} for i in range(50 * 20)]
        d["plots"].update({7000 + i: {"skip": t(""), "kind": "kz", "mode": "M", "file": "F"} for i in range(50 * 20)})
        build.build_lore(self.db, d, {}, {})
        page = self.talk(0, "kz", page="10")
        for n in (1, 7, 8, 9, 11, 12, 13, 20):
            self.assertIn(f"?page={n}&amp;g=m", page, n)
        self.assertIn("<b>10</b>", page)
        self.assertNotIn("?page=5&amp;g=m", page)
        self.assertIn("&hellip;", page)


class Unlisted(unittest.TestCase):
    """`/lore/unlisted` and `/lore/unlisted/<plot>` (WEB-7 step 3) on invented rows: plots 500 (also indexed), 800 and 900."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = store.open_store(self.tmp.name)
        self.addCleanup(self.db.close)
        build.build_lore(self.db, data_unlisted(), {}, {"pack_hash": "p"})
        self.db.commit()
        self.app = SimpleNamespace(db=self.db, banners=[])

    def page(self, q=None):
        return lore_pages.unlisted_page(self.app, q or {})

    def test_female_text_with_g_f(self):
        self.assertIn("</b> she</p>", self.page({"g": ["f"]}))
        self.assertNotIn("</b> she</p>", self.page())
        self.assertIn("</b> he</p>", self.page())

    def test_bad_page_numbers_and_unknown_plot_are_404(self):
        for q in ("0", "-1", "x", "2", "1.5"):
            self.assertIsNone(self.page({"page": [q]}), q)
        self.assertIsNotNone(self.page({"page": ["1"]}))
        self.assertIsNone(lore_pages.unlisted_plot_page(self.app, 12345, {}))
        self.assertIsNone(lore_pages.unlisted_plot_page(self.app, 600, {}))  # a stored plot, but not an unlisted one

    def test_no_summary_row_names_the_build_command_and_is_200(self):
        self.db.execute("DELETE FROM lore_docs WHERE kind LIKE 'unlisted%'")
        page = self.page()
        self.assertIn("tools.web build --part lore", page)
        self.assertIn("<h1>Not yet listed in the game</h1>", page)
        self.assertIsNone(lore_pages.unlisted_plot_page(self.app, 800, {}))

    def test_a_missing_choice_is_said_on_the_page(self):
        self.assertNotIn("in no config file", self.page())
        doc = json.loads(self.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted_summary'").fetchone()[0])
        doc["choices_missing"] = 3
        self.db.execute("UPDATE lore_docs SET json=? WHERE kind='unlisted_summary'", (json.dumps(doc),))
        self.assertIn("3 choice ids that these rows name are in no config file and not in the index", self.page())

    def test_a_summary_with_zero_rows(self):
        self.db.execute("DELETE FROM lore_docs WHERE kind='unlisted'")
        self.assertIn("this pack has no dialogue outside the index", self.page())

    def test_a_not_translated_row_shows_the_note_and_never_the_source(self):
        page = lore_pages.unlisted_plot_page(self.app, 800, {})
        self.assertIn(lore_pages.NOT_TRANSLATED, page)
        self.assertNotIn("gone", page)

    def test_marking_on_every_h1_and_every_plot_heading(self):
        for page in (self.page(), lore_pages.unlisted_plot_page(self.app, 800, {})):
            self.assertRegex(page, r"<h1>Not yet listed in the game")
            self.assertEqual(page.count("<h4>Plot "), page.count("(not yet listed in the game)</span></h4>"))
        self.assertEqual(self.page().count("<h4>Plot "), 3)

    def test_the_paragraph_says_what_the_client_cannot_do_and_that_the_season_is_assumed(self):
        page = self.page()
        self.assertIn("4 dialogue rows in 3 conversations, held by 1 config file", page)
        self.assertIn("The client reads a dialogue row only through its index, so it cannot show these", page)
        self.assertIn("season 209", page)
        self.assertIn("latest stage season is 208", page)
        self.assertIn("unreleased season is ASSUMED", page)
        self.assertIn("2 rows have English text, 1 are plain text, 1 are not translated", page)

    def test_a_plot_also_in_the_index_links_to_it(self):
        page = lore_pages.unlisted_plot_page(self.app, 500, {})
        self.assertIn('href="/lore/plot/500?g=m"', page)
        self.assertIn("The other rows of this plot are in the index", page)
        self.assertNotIn("/lore/plot/", lore_pages.unlisted_plot_page(self.app, 800, {}))

    def test_other_pages_do_not_change(self):
        story = lore_pages.plot_page(self.app, 500, {})
        self.assertNotIn("late", story)  # the unindexed row is not in the plot's own page
        self.assertEqual(lore_pages.talk_groups(self.app).get((1, "k")), None)
        self.assertEqual([r[0] for r in self.db.execute("SELECT plot FROM lore_plots ORDER BY plot")], [500, 600, 700])

    def test_the_lore_and_story_pages_link_to_it(self):
        self.assertIn('<a href="/lore/unlisted?g=m">Not yet listed in the game</a></td><td class="n">3</td>',
                      lore_pages.lore_page(self.app, {}))
        self.assertIn('href="/lore/unlisted?g=m"', lore_pages.story_page(self.app, {}))

    def test_fifty_plots_a_page(self):
        d = data_unlisted()
        base = unlisted()["rows"][3]
        d["unlisted"]["rows"] = [{**base, "id": (1000 + i) * 100 + 1, "plot": 1000 + i, "n": 1} for i in range(120)]
        build.build_lore(self.db, d, {}, {})
        self.assertEqual([self.page({"page": [str(n)]}).count("<h4>Plot ") for n in (1, 2, 3)], [50, 50, 20])
        self.assertIsNone(self.page({"page": ["4"]}))


if __name__ == "__main__":
    unittest.main()
