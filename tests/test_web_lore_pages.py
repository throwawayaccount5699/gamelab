"""gamelab.web.lore_pages and the lore check line on an invented lore cache (no game files, no engine)."""
import copy
import json
import re
import tempfile
import unittest
from types import SimpleNamespace

from gamelab.web import build, check, hero_pages, lore_pages, server, store
from tests.test_web_lore_build import data, t

XSS = "<script>alert(1)</script>"


def lore_data(xss=XSS):
    d = data()
    d["heroes"] = {1: [{"id": 1, "default": True, "trust": 0, "story": t("first " + xss)},
                       {"id": 2, "default": False, "trust": 30, "story": t("second", "second she")},
                       {"id": 3, "default": False, "trust": 0, "story": t("lost", status="miss")}], 2: [], }
    d["archive"]["groups"] = [
        {"key": 'G&"<x>', "order": 1, "zone": 3, "name": t("Grp " + xss), "zone_name": t("Zone")},
        {"key": "H", "order": 2, "zone": 3, "name": t("Second"), "zone_name": t("Zone")},
        {"key": "J", "order": 3, "zone": 4, "name": t("Third"), "zone_name": None}]
    d["archive"]["texts"] = [
        {"id": 90, "type": 'G&"<x>', "order": 1, "has_rows": True,
         "pages": [{"order": 1, "title": t("T1"), "content": t("body <style=highlight>hl</style> <player_name>")},
                   {"order": 2, "title": t("", status="empty"), "content": t("men", "women")}]},
        {"id": 91, "type": "H", "order": 1, "has_rows": True,
         "pages": [{"order": 1, "title": t("T3"), "content": t("gone", status="miss")}]}]
    d["archive"]["items"] = [{"id": 5, "type": 'G&"<x>', "has_row": True, "content": t("item story")},
                             {"id": 6, "type": 'G&"<x>', "has_row": False, "content": None}]
    d["archive"]["cases"] = [{"id": 1, "name": t("Case one"), "text": t("case text")},
                             {"id": 2, "name": t("x", status="miss"), "text": t("x", status="miss")}]
    return d


def seed(db, d=None):
    build.build_lore(db, d or lore_data(), {}, {"pack_hash": "p"})
    db.commit()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = store.open_store(self.tmp.name)
        self.addCleanup(self.db.close)
        self.app = SimpleNamespace(db=self.db, banners=[])


class Pages(Base):
    def setUp(self):
        super().setUp()
        seed(self.db)

    def test_index_counts_come_from_the_stored_rows(self):
        page = lore_pages.lore_page(self.app, {})
        self.assertIn('<td class="n">3</td><td>1 of 2 heroes have stories', page)
        self.assertIn('<td class="n">2</td><td>texts in 3 groups, 3 pages', page)
        self.assertIn("of 2 gallery items", page)
        self.db.execute("DELETE FROM lore_docs WHERE kind='case' AND id='2'")
        self.assertIn('<td class="n">1</td><td>cases</td>', lore_pages.lore_page(self.app, {}))

    def test_gender_g_f_gives_female_and_anything_else_male(self):
        _, _, _, d = lore_pages.docs(self.app, "hero")[0]
        f = lore_pages.stories_section(self.app, 1, {"g": ["f"]})
        self.assertIn("second she", f)
        for q in ({}, {"g": ["m"]}, {"g": ["female"]}, {"g": [""]}, {"g": ["F"]}):
            page = lore_pages.stories_section(self.app, 1, q)
            self.assertNotIn("second she", page, q)
            self.assertIn("second", page)
        self.assertIn("women", lore_pages.group_page(self.app, "G&\"<x>", {"g": ["f"]}))
        self.assertNotIn("women", lore_pages.group_page(self.app, "G&\"<x>", {"g": ["x"]}))

    def test_the_gender_link_is_urlencoded_and_replaces_g(self):
        page = lore_pages.stories_section(self.app, 1, {"x": ["a&g=m"], "g": ["m"]})
        self.assertIn('href="/hero/1?x=a%26g%3Dm&amp;g=f"', page)
        page = lore_pages.stories_section(self.app, 1, {"g": ["f"], "q": ["2", "3"], "t": ['"><x']})
        self.assertIn('href="/hero/1?q=2&amp;q=3&amp;t=%22%3E%3Cx&amp;g=m"', page)
        self.assertEqual(page.count("g="), page.count('&amp;g=m"'))

    def test_a_shared_link_key_is_the_skills_row_on_skills_pages_and_the_lore_row_on_lore_pages(self):
        tip = lambda en: json.dumps({"kind": "tip", "table": "t", "pic": None, "en": en, "status": "en"})
        self.db.execute("INSERT INTO glossary VALUES ('Both', ?)", (tip("skills text"),))
        self.db.execute("INSERT INTO glossary VALUES ('Sk', ?)", (tip("only skills"),))
        self.db.execute("INSERT INTO lore_docs VALUES ('link', 'Both', '', 0, ?)", (tip("lore text"),))
        self.db.execute("INSERT INTO lore_docs VALUES ('link', 'Lo', '', 1, ?)", (tip("only lore"),))
        site, lore = hero_pages.load_glossary(self.app)[0], lore_pages.links(self.app)[0]
        self.assertEqual((site["Both"]["en"], site["Sk"]["en"], site["Lo"]["en"]), ("skills text", "only skills", "only lore"))
        self.assertEqual((lore["Both"]["en"], lore["Sk"]["en"], lore["Lo"]["en"]), ("lore text", "only skills", "only lore"))
        self.assertIn("skills text", hero_pages.glossary_page(self.app))
        self.assertNotIn("lore text", hero_pages.glossary_page(self.app))
        self.assertEqual(hero_pages.load_glossary(self.app)[1]["Both"], "skills text")
        self.assertEqual(lore_pages.links(self.app)[1]["Both"], "lore text")

    def test_unlock_wording_follows_the_stored_rule(self):
        page = lore_pages.stories_section(self.app, 1, {})
        self.assertIn("Story 1 <span", page)
        self.assertIn("open from the start", page)
        self.assertIn("opens at trust 30", page)
        self.assertIn("opens at trust 0 (no reward row names it)", page)
        self.assertIn("3 stories, in the client", page)

    def test_a_hero_with_no_story_row_or_an_empty_list(self):
        for hid in (2, 3, 99):
            self.assertIn("no stories in the cache", lore_pages.stories_section(self.app, hid, {}))

    def test_a_miss_shows_the_not_translated_wording_and_no_source(self):
        page = lore_pages.stories_section(self.app, 1, {})
        self.assertIn(hero_pages.NOT_TRANSLATED, page)
        self.assertNotIn("lost", page)
        self.assertNotIn("gone", lore_pages.group_page(self.app, "H", {}))
        self.assertIn(hero_pages.NOT_TRANSLATED, lore_pages.cases_page(self.app, {}))

    def test_an_empty_title_is_not_a_miss(self):
        page = lore_pages.group_page(self.app, 'G&"<x>', {})
        self.assertIn('<h3><span class="muted">no title</span></h3>', page)

    def test_every_stored_string_is_escaped(self):
        for page in (lore_pages.stories_section(self.app, 1, {}), lore_pages.archive_page(self.app, {}),
                     lore_pages.group_page(self.app, 'G&"<x>', {}), lore_pages.lore_page(self.app, {})):
            self.assertNotIn("<script>", page)
        self.assertNotIn("script", lore_pages.stories_section(self.app, 1, {}))  # an unknown tag is dropped
        self.db.execute("UPDATE lore_docs SET json=replace(json, 'second', 'a & \\\"q\\\"') WHERE kind='hero'")
        page = lore_pages.stories_section(self.app, 1, {})
        self.assertIn("a &amp; &quot;q&quot;", page)
        arch = lore_pages.archive_page(self.app, {})
        self.assertIn("/lore/archive/G%26%22%3Cx%3E?g=m", arch)  # a key is quoted in the link and the markup escaped
        self.assertNotIn('G&"<x>', arch)

    def test_markup_of_lore_text_is_rendered_by_the_rules(self):
        page = lore_pages.group_page(self.app, 'G&"<x>', {})
        self.assertIn('<b class="hl">hl</b>', page)
        self.assertIn('<span class="ours">', page)

    def test_unknown_group_is_none_and_the_route_404s(self):
        self.assertIsNone(lore_pages.group_page(self.app, "nope", {}))
        self.assertEqual(server.route(SimpleNamespace(db=self.db, banners=[]), "/lore/archive/nope", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/archive/G%26%22%3Cx%3E", {})[0], 200)
        self.assertEqual(server.route(self.app, "/lore/archive/G%26%22%3Cx%3E/extra", {})[0], 404)

    def test_groups_are_listed_under_their_zone_with_a_name_or_the_id(self):
        page = lore_pages.archive_page(self.app, {})
        self.assertIn("<h2>Zone</h2>", page)
        self.assertIn("<h2>zone 4</h2>", page)
        self.assertEqual(page.count("<h2>Zone</h2>"), 1)

    def test_no_text_in_a_group_says_so(self):
        self.assertIn("no texts or item stories", lore_pages.group_page(self.app, "J", {}))

    def test_item_without_a_row(self):
        self.assertIn("no story row in the cache", lore_pages.group_page(self.app, 'G&"<x>', {}))

    def test_a_cjk_run_is_attributed_to_its_kind(self):
        d = lore_data()
        d["heroes"][1][0]["story"] = t("中文片段")
        self.db.execute("DELETE FROM lore_docs")
        seed(self.db, d)
        self.assertEqual(check._field(self.app, "中文片段"), "lore_docs.hero")


class NoRows(Base):
    def test_every_page_names_the_build_command(self):
        for page in (lore_pages.lore_page(self.app, {}), lore_pages.archive_page(self.app, {}),
                     lore_pages.cases_page(self.app, {}), lore_pages.stories_section(self.app, 1, {})):
            self.assertIn("--part lore", page)
        self.assertEqual(server.route(self.app, "/lore/archive/x", {})[0], 404)

    def test_check_says_not_built_and_fails(self):
        lines, ok = check.lore_lines(self.app, {"lore_blocks": {}, "lore_hero_blocks": {}, "lore_failures": []}, [])
        self.assertEqual((lines[0].startswith("lore: not built"), ok), (True, False))


class CheckLine(Base):
    def render(self, d=None):
        self.db.execute("DELETE FROM lore_docs")
        seed(self.db, d)
        st = {"pages": 0, "cjk_pages": 0, "fields": {}, "lore_failures": [], "lore_blocks": {}, "lore_hero_blocks": {}}
        check._render_lore(self.app, st, lambda page: None, [{"id": 1, "max_quality": 3}])
        return st

    def test_the_line_counts_the_stored_rows_and_rendered_pages(self):
        self.app.site = None
        hero_pages_page = lambda app, hid, q: lore_pages.stories_section(app, hid, q)  # no full hero page needed
        orig = hero_pages.hero_page
        hero_pages.hero_page = hero_pages_page
        self.addCleanup(setattr, hero_pages, "hero_page", orig)
        st = self.render(lore_data(""))
        lines, ok = check.lore_lines(self.app, st, [{"id": 1}])
        self.assertEqual(lines[0], "lore: hero stories 2 of 3 on 1 of 1 hero pages; archive 2 of 3 pages of 2 texts; "
                                   "item stories 1 of 2; cases 1 of 2; markup: 0 unknown tags; links: 0 of 0 keys resolve")
        self.assertTrue(ok, lines)
        self.assertEqual(st["pages"], 2 * (3 + 3) + 10 + 2)  # three fixed pages and three groups, both genders; the story pages (10); hero both

    def story(self, d=None, tweak=None):
        orig = hero_pages.hero_page
        hero_pages.hero_page = lambda app, hid, q: lore_pages.stories_section(app, hid, q)
        self.addCleanup(setattr, hero_pages, "hero_page", orig)
        st = self.render(d or lore_data(""))
        if tweak:
            tweak(st)
        return check.story_lines(self.app, st)

    def test_the_story_line_counts_every_stored_plot_on_a_line_or_talk_page(self):
        lines, ok = self.story()
        self.assertEqual(lines, ["story: 1 of 1 chapters and 2 of 2 story lines render; 3 of 3 plots on a page; "
                                 "dialogue 3 of 3 lines in English"])
        self.assertTrue(ok)

    def test_a_plot_no_page_shows_fails_the_story_line(self):
        from unittest import mock
        # no talk page is rendered, so plot 700 (no step lists it) is on no page, and neither is its dialogue row
        with mock.patch.object(lore_pages, "talk_groups", return_value={}):
            lines, ok = self.story()
        self.assertFalse(ok)
        self.assertIn("2 of 3 plots on a page", lines[0])
        self.assertIn("dialogue 2 of 2 lines in English", lines[0])
        self.assertIn("  1 of 3 stored dialogue rows are on no page", lines)

    def test_dialogue_is_counted_from_the_rendered_pages(self):
        d = lore_data("")
        d["dialogue"][0]["text"] = t("gone", status="miss")  # stored as empty text with its status: the page shows the note
        lines, ok = self.story(d)
        self.assertEqual(lines[0].split("; ")[-1], "dialogue 2 of 3 lines in English")
        self.assertTrue(ok)

    def test_an_exception_in_a_story_page_is_a_failed_line_not_a_crash(self):
        from unittest import mock
        with mock.patch.object(lore_pages, "talk_groups", side_effect=RuntimeError("x")):
            lines, ok = self.story()
        self.assertFalse(ok)
        self.assertIn("  failed: story pages: RuntimeError", lines)
        with mock.patch.object(lore_pages, "line_page", side_effect=KeyError("x")):
            lines, ok = self.story()
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith("  failed: line 10001: KeyError") for l in lines), lines)

    def test_a_story_page_that_fails_to_render_fails_the_line(self):
        lines, ok = self.story(tweak=lambda st: st["story"]["failed"].append(("line 1", "KeyError")))
        self.assertFalse(ok)
        self.assertIn("  failed: line 1: KeyError", lines)

    def test_an_unknown_tag_in_a_shown_text_fails_the_line(self):
        orig = hero_pages.hero_page
        hero_pages.hero_page = lambda app, hid, q: lore_pages.stories_section(app, hid, q)
        self.addCleanup(setattr, hero_pages, "hero_page", orig)
        d = lore_data("")
        d["archive"]["cases"][0]["text"] = t("odd <zz>tag</zz>")
        st = self.render(d)
        lines, ok = check.lore_lines(self.app, st, [{"id": 1}])
        self.assertIn("markup: 2 unknown tags", lines[0])
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
