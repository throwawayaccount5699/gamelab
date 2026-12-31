"""gamelab.web.lore_pages and the lore check line on an invented lore cache (no game files, no engine)."""
import json
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
from urllib.parse import unquote

from gamelab.web import build, check, hero_pages, lore_pages, server, store, ui
from tests.test_web_lore_build import data, t

XSS = "<script>alert(1)</script>"
KEY = 'G&"<x>'
MISS = {"kind": "muted", "nodes": ["not translated"]}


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

    def props(self, make, *args, **q):
        """The props of a document, whose page is drawn too: a fact that does not fit its shape is an error."""
        doc = make(self.app, *args, {k: [v] for k, v in q.items()})
        ui.render(doc)
        return doc["props"]

    def test_the_front_names_each_part_that_has_a_page_and_no_count(self):
        entries = self.props(lore_pages.lore_doc, g="f")["sections"][0]["entries"]
        self.assertEqual([(e["name"], e["href"]) for e in entries],
                         [(["Story"], "/lore/story?g=f"), (["Archive"], "/lore/archive?g=f"), (["Investigation log"], "/lore/cases?g=f"),
                          (["Glossary"], "/glossary"), (["Hero stories"], "/heroes"), ([lore_pages.UNLISTED_TITLE], "/lore/unlisted?g=f")])
        self.assertNotRegex(" ".join(e["note"] for e in entries), "[0-9]")

    def test_only_a_visitor_reads_that_the_rest_is_by_invitation(self):
        self.assertNotIn("invitation", str(self.props(lore_pages.lore_doc)["texts"]))
        self.app.public = True
        self.assertIn("by invitation", str(self.props(lore_pages.lore_doc)["texts"]))

    def test_a_document_for_visitors_names_no_closed_page(self):
        self.app.public = True
        text = json.dumps([lore_pages.lore_doc(self.app, {}), lore_pages.story_doc(self.app, {}), lore_pages.archive_doc(self.app, {})])
        for word in ("ero stories", "/hero", "nlisted", "ot yet listed", "tools.", "account"):
            self.assertNotIn(word, text)
        self.assertEqual(len(lore_pages.lore_doc(self.app, {})["props"]["sections"][0]["entries"]), 4)

    def test_the_switch_stands_only_where_a_text_differs(self):
        self.assertEqual(self.props(lore_pages.group_doc, KEY, g="f")["toggle"], {"path": "/lore/archive/G%26%22%3Cx%3E", "shown": "f"})
        for make in (lore_pages.lore_doc, lore_pages.archive_doc, lore_pages.story_doc):
            self.assertNotIn("toggle", self.props(make))
        self.assertIsNone(self.props(lore_pages.cases_doc)["toggle"])

    def test_every_link_carries_the_choice_and_leads_back_to_its_row(self):
        for g in "mf":
            row = self.props(lore_pages.archive_doc, g=g)["sections"][0]["entries"][0]
            self.assertEqual(row["href"], f"/lore/archive/G%26%22%3Cx%3E?g={g}")
            back = self.props(lore_pages.group_doc, KEY, g=g)["back"][0]["href"]
            self.assertEqual(back.partition("#")[0], f"/lore/archive?g={g}")
            self.assertEqual(unquote(back.partition("#")[2]), row["id"])
            for make in (lore_pages.archive_doc, lore_pages.story_doc, lore_pages.cases_doc):
                self.assertEqual(self.props(make, g=g)["back"], [{"href": f"/lore?g={g}", "name": ["Lore"]}])

    def stories(self, hero=1, g="m"):
        return lore_pages.stories_facts(self.app, hero, g, lambda code: f"/hero/{hero}?q=2&g={code}#stories")

    def test_gender_g_f_gives_female_and_anything_else_male(self):
        _, _, _, d = lore_pages.docs(self.app, "hero")[0]
        self.assertEqual([self.stories(g=g)["stories"][1]["text"] for g in "mf"], [["second"], ["second she"]])
        self.assertEqual([lore_pages.gender(q) for q in ({}, {"g": ["m"]}, {"g": ["female"]}, {"g": [""]}, {"g": ["F"]}, {"g": ["f"]})], [*"mmmmmf"])
        self.assertEqual(lore_pages.group_doc(self.app, KEY, {"g": ["f"]})["props"]["texts"][0]["pages"][1], {"text": ["women"]})
        self.assertEqual(lore_pages.group_doc(self.app, KEY, {"g": ["x"]})["props"]["texts"][0]["pages"][1], {"text": ["men"]})

    def test_no_gender_switch_where_no_story_differs(self):
        d = lore_data()
        d["heroes"][1][1]["story"] = t("second")
        self.db.execute("DELETE FROM lore_docs")
        seed(self.db, d)
        for g in "mf":
            self.assertEqual((len(self.stories(g=g)["stories"]), self.stories(g=g)["options"]), (3, None))

    def test_one_differing_story_has_the_switch_and_it_changes_only_that_story(self):
        male, female = self.stories(), self.stories(g="f")
        self.assertEqual(male["options"], [{"label": "Male", "on": True, "href": "/hero/1?q=2&g=None#stories"}, {"label": "Female", "on": False, "href": "/hero/1?q=2&g=f#stories"}])
        self.assertEqual([o["on"] for o in female["options"]], [False, True])
        self.assertEqual([a != b for a, b in zip(male["stories"], female["stories"], strict=True)], [False, True, False])

    def test_differs_by_gender_asks_what_the_page_shows(self):
        same, differs = {"en": "a", "status": "en"}, {"en": "a", "f": "b", "status": "en"}
        for texts, want in (([], False), ([same], False), ([None, same, differs], True),
                            ([{"en": "a", "f": "a", "status": "en"}], False),
                            ([{"en": "", "f": "b", "status": "miss"}], False)):
            self.assertIs(lore_pages.differs_by_gender(texts), want, texts)

    def test_a_shared_link_key_is_the_skills_row_on_skills_pages_and_the_lore_row_on_lore_pages(self):
        tip = lambda en: json.dumps({"kind": "tip", "table": "t", "pic": None, "en": en, "status": "en"})
        self.db.execute("INSERT INTO glossary VALUES ('Both', ?)", (tip("skills text"),))
        self.db.execute("INSERT INTO glossary VALUES ('Sk', ?)", (tip("only skills"),))
        self.db.execute("INSERT INTO lore_docs VALUES ('link', 'Both', '', 0, ?)", (tip("lore text"),))
        self.db.execute("INSERT INTO lore_docs VALUES ('link', 'Lo', '', 1, ?)", (tip("only lore"),))
        site, lore = hero_pages.load_glossary(self.app)[0], lore_pages.links(self.app)[0]
        self.assertEqual((site["Both"]["en"], site["Sk"]["en"], site["Lo"]["en"]), ("skills text", "only skills", "only lore"))
        self.assertEqual((lore["Both"]["en"], lore["Sk"]["en"], lore["Lo"]["en"]), ("lore text", "only skills", "only lore"))
        texts = [n["text"] for n in hero_pages.glossary_doc(self.app)["props"]["nameless"]]
        self.assertEqual(texts, [["skills text"], ["only lore"], ["only skills"]])
        self.assertEqual(hero_pages.load_glossary(self.app)[1]["Both"], "skills text")
        self.assertEqual(lore_pages.links(self.app)[1]["Both"], "lore text")

    def test_unlock_wording_follows_the_stored_rule(self):
        self.assertEqual([x["unlock"] for x in self.stories()["stories"]], ["open from the start", "opens at trust 30", "opens at trust 0 (no reward row names it)"])

    def test_a_hero_with_no_story_row_or_an_empty_list(self):
        for hid in (2, 3, 99):
            self.assertEqual((self.stories(hid)["state"], self.stories(hid)["stories"]), ("none", []))

    def test_a_miss_shows_the_not_translated_wording_and_no_source(self):
        self.assertIn([{"kind": "muted", "nodes": [hero_pages.NOT_TRANSLATED]}], [x["text"] for x in self.stories()["stories"]])
        self.assertEqual(self.props(lore_pages.group_doc, "H")["texts"], [{"name": ["T3"], "pages": [{"text": [MISS]}]}])
        self.assertEqual(self.props(lore_pages.cases_doc)["cases"][1], {"name": ["Case 2"], "text": [MISS]})

    def test_the_cases_page_is_its_document_drawn(self):
        doc = lore_pages.cases_doc(self.app, {"g": ["f"]})
        self.assertEqual((doc["page"], doc["title"], len(doc["props"]["cases"])), ("LoreCases", "Investigation log", 2))
        status, _, body = server.route(self.app, "/lore/cases", {"g": ["f"]})
        page = body.decode()
        self.assertEqual((status, page.count("<h1>Investigation log</h1>"), page.count('<section class="sec"><h2>')), (200, 1, 2))
        self.db.execute("""UPDATE lore_docs SET json=json_set(json, '$.text.f', 'her text') WHERE kind='case' AND id='1'""")
        self.assertIn('<a href="/lore/cases?g=m">male</a><a class="on" href="/lore/cases?g=f" aria-current="true">female</a></div>', server.route(self.app, "/lore/cases", {"g": ["f"]})[2].decode())
        self.db.execute("DELETE FROM lore_docs WHERE kind='case'")
        self.assertIn('<p class="muted">No case is stored.</p>', server.route(self.app, "/lore/cases", {})[2].decode())

    def test_an_empty_title_is_left_out_and_is_not_a_miss(self):
        text = self.props(lore_pages.group_doc, KEY)["texts"][0]
        self.assertEqual((text["name"], text["pages"][1]), (["T1"], {"text": ["men"]}))

    def test_a_group_is_told_apart_by_its_zone(self):
        doc = lore_pages.group_doc(self.app, "H", {})
        self.assertEqual((doc["title"], doc["props"]["heading"], doc["props"]["zone"]), ("Second, Zone", ["Second"], ["Zone"]))
        self.assertEqual(lore_pages.group_doc(self.app, "J", {})["title"], "Third, Zone 2")

    def test_every_stored_string_is_escaped(self):
        for path in ("/lore", "/lore/archive", "/lore/archive/G%26%22%3Cx%3E"):
            self.assertNotIn("<script>", server.route(self.app, path, {})[2].decode())
        self.assertNotIn("script", json.dumps(self.stories()))  # an unknown tag is dropped
        self.db.execute("UPDATE lore_docs SET json=replace(json, 'second', 'a & \\\"q\\\"') WHERE kind='hero'")
        self.assertEqual(self.stories()["stories"][1]["text"], ['a & "q"'])  # React escapes it
        self.assertNotIn('G&"<x>', json.dumps(lore_pages.archive_doc(self.app, {})))  # a key is quoted wherever it stands

    def test_markup_of_lore_text_is_nodes_by_the_rules(self):
        self.assertEqual(self.props(lore_pages.group_doc, KEY)["texts"][0]["pages"][0]["text"],
                         ["body ", {"kind": "highlight", "nodes": ["hl"]}, " ", {"kind": "player", "nodes": ["Traveler"]}])

    def test_a_link_stays_only_where_the_entry_explains_the_word(self):
        for i, (key, en, pic) in enumerate((("Title", "Clue <u>Deduction</u>", None), ("Long", "It burns for a while", None), ("Pic", "", "a.png"))):
            self.db.execute("INSERT INTO lore_docs VALUES ('link', ?, '', ?, ?)", (key, i, json.dumps(
                {"kind": "tip", "table": "t", "pic": pic, "en": en, "status": "en" if en else "empty"})))
        text = "<link=Title>a <style=highlight>long</style> sentence</link> <link=Long>burning</link> <link=Pic>rule</link>"
        got = lore_pages.rich(self.app, t(text), "m")
        self.assertEqual(got, ["a ", {"kind": "highlight", "nodes": ["long"]}, " sentence", " ", {"kind": "link", "key": "Long", "nodes": ["burning"]},
                               " ", {"kind": "link", "key": "Pic", "nodes": ["rule"]}])

    def test_unknown_group_is_none_and_the_route_404s(self):
        self.assertIsNone(lore_pages.group_doc(self.app, "nope", {}))
        self.assertEqual(server.route(SimpleNamespace(db=self.db, banners=[]), "/lore/archive/nope", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/archive/G%26%22%3Cx%3E", {})[0], 200)
        self.assertEqual(server.route(self.app, "/lore/archive/G%26%22%3Cx%3E/extra", {})[0], 404)

    def test_groups_are_listed_under_their_zone_with_what_they_hold(self):
        sections = self.props(lore_pages.archive_doc)["sections"]
        self.assertEqual([s["heading"] for s in sections], [["Zone"], ["Zone 2"]])
        self.assertEqual([[e["note"] for e in s["entries"]] for s in sections], [["1 text on 2 pages, 1 item story", "1 text"], ["no text"]])
        self.assertNotIn("href", sections[1]["entries"][0])  # nothing to open

    def test_no_text_in_a_group_says_so(self):
        self.assertEqual((self.props(lore_pages.group_doc, "J")["texts"], self.props(lore_pages.group_doc, "J")["items"]), ([], []))
        self.assertIn("No texts in this group.", server.route(self.app, "/lore/archive/J", {})[2].decode())

    def test_an_item_without_a_row_is_counted_and_says_so(self):
        self.assertEqual(self.props(lore_pages.group_doc, KEY)["items"], [["item story"], [{"kind": "muted", "nodes": ["no text"]}]])

    def test_a_cjk_run_is_attributed_to_its_kind(self):
        d = lore_data()
        d["heroes"][1][0]["story"] = t("中文片段")
        self.db.execute("DELETE FROM lore_docs")
        seed(self.db, d)
        self.assertEqual(check._field(self.app, "中文片段"), "lore_docs.hero")


class NoRows(Base):
    def test_every_page_says_that_nothing_is_stored_and_the_command_to_the_owner_alone(self):
        for make in (lore_pages.lore_doc, lore_pages.archive_doc, lore_pages.cases_doc, lore_pages.story_doc):
            self.app.public = False
            self.assertIn("--part lore", make(self.app, {})["props"]["command"])
            self.app.public = True
            self.assertEqual(make(self.app, {})["props"].keys(), {"heading", "note", "sections"})
        self.assertIn("--part lore", lore_pages.stories_facts(self.app, 1, "m", str)["command"])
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

    def only_stories(self):
        """The check draws a hero page of its stories alone: no full one is needed."""
        def doc(app, hero, query):
            got = lore_pages.stories_facts(app, hero, lore_pages.gender(query), lambda g: "/")
            return {"page": "Stories", "title": "x", "props": {"stories": got}}
        draw = check.ui.render
        for p in (mock.patch.object(hero_pages, "hero_doc", doc),
                  mock.patch.object(check.ui, "render", lambda page: json.dumps(page) if page["page"] == "Stories" else draw(page))):
            p.start()
            self.addCleanup(p.stop)

    def test_the_line_counts_the_stored_rows_and_rendered_pages(self):
        self.app.site = None
        self.only_stories()
        st = self.render(lore_data(""))
        lines, ok = check.lore_lines(self.app, st, [{"id": 1}])
        self.assertEqual(lines[0], "lore: hero stories 2 of 3 on 1 of 1 hero pages; archive 2 of 3 pages of 2 texts; "
                                   "item stories 1 of 2; cases 1 of 2; markup: 0 unknown tags; links: 0 of 0 keys resolve")
        self.assertTrue(ok, lines)
        self.assertEqual(st["pages"], 2 * (3 + 3) + 10 + 2)  # three fixed pages and three groups, both genders; the story pages (10); hero both

    def story(self, d=None, tweak=None):
        self.only_stories()
        st = self.render(d or lore_data(""))
        if tweak:
            tweak(st)
        return check.story_lines(self.app, st)

    def test_the_story_line_counts_every_stored_plot_on_a_line_or_talk_page(self):
        lines, ok = self.story()
        self.assertEqual(lines, ["story: 1 of 1 chapters and 2 of 2 story lines render; 3 of 3 plots on a page; "
                                 "dialogue 3 of 3 lines in English"])
        self.assertTrue(ok)

    def test_a_plot_that_holds_nothing_counts_when_its_own_page_says_so(self):
        d = lore_data("")
        d["dialogue"], d["plots"] = [], {}
        for line in d["lines"]:
            for step in line["steps"]:
                for p in step["plots"]:
                    p["des"] = p["outline"] = {"en": "", "status": "empty"}
        d["dialogue"] = [r for r in lore_data("")["dialogue"] if r["plot"] == 700]
        lines, ok = self.story(d)
        self.assertRegex(lines[0], r"; ([2-9]) of \1 plots on a page")
        self.assertTrue(ok, lines)

    def test_a_plot_no_page_shows_fails_the_story_line(self):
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
        with mock.patch.object(lore_pages, "talk_groups", side_effect=RuntimeError("x")):
            lines, ok = self.story()
        self.assertFalse(ok)
        self.assertIn("  failed: story pages: RuntimeError", lines)
        with mock.patch.object(lore_pages, "line_doc", side_effect=KeyError("x")):
            lines, ok = self.story()
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith("  failed: line 1001: KeyError") for l in lines), lines)

    def test_a_story_page_that_fails_to_render_fails_the_line(self):
        lines, ok = self.story(tweak=lambda st: st["story"]["failed"].append(("line 1", "KeyError")))
        self.assertFalse(ok)
        self.assertIn("  failed: line 1: KeyError", lines)

    def test_an_unknown_tag_in_a_shown_text_fails_the_line(self):
        self.only_stories()
        d = lore_data("")
        d["archive"]["cases"][0]["text"] = t("odd <zz>tag</zz>")
        st = self.render(d)
        lines, ok = check.lore_lines(self.app, st, [{"id": 1}])
        self.assertIn("markup: 2 unknown tags", lines[0])
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
