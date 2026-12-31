"""The story pages (WEB-4 step 9) on an invented lore cache: no game files, no engine, no language table."""
import json
import re
import tempfile
import time
import unittest
from types import SimpleNamespace

from gamelab.web import build, lore_pages, richtext, server, store, ui
from tests.test_web_lore_build import data, data_unlisted, t, unlisted

NO = {"en": "", "status": "empty"}


def rid(plot, n):
    """The id of a dialogue row, as the build makes it."""
    return plot * 100 + n


def story_data():
    d = data()
    d["chapters"].append({"id": 2, "name": t("Second", status="miss"), "order": t("o"), "text": t(""), "tip": t("")})
    named = {"id": 2001, "chapter": 2, "type": 1, "name": t("Named"), "steps": []}
    lost = {"id": 2002, "chapter": 2, "type": 1, "name": t("zz", status="miss"), "steps": []}
    branch = {"id": 2003, "chapter": 2, "type": 2, "name": t("Br"),
              "steps": [{"task": 1, "step": 1, "story": t("only text"), "detail": t(""), "plots": []},
                        {"task": 1, "step": 2, "story": t("tell"), "detail": t(""),
                         "plots": [{"id": 800, "kind": "k", "des": t("pdes"), "outline": {"en": "outline here", "status": "en"}},
                                   {"id": 500, "kind": "k", "des": t("pd"), "outline": NO}]}]}
    d["lines"] += [lost, named, branch]
    row = lambda i, sp, text, choice=0: {"id": i, "plot": i // 100, "n": i % 100, "speaker": sp, "text": text,
                                         "gendered": False, "choice": choice, "dgender": False, "plain": "en"}
    d["dialogue"] = [
        row(rid(500, 1), t("Ann"), t("hello"), 7), row(rid(500, 2), t("Ann", status="miss"), t("masc", "wmn")),
        row(rid(500, 3), NO, t("narration")), row(rid(500, 4), t("Ann"), t("in branch"))]
    d["choices"] = [
        {"choice": 7, "i": 1, "text": t("yes"), "empty": False, "statements": [rid(500, 4), rid(900, 1)], "last": 0, "next": 0},
        {"choice": 7, "i": 2, "text": t("no"), "empty": False, "statements": [], "last": 0, "next": 0},
        {"choice": 7, "i": 3, "text": t("none here"), "empty": False, "statements": [rid(900, 2)], "last": 0, "next": 0}]
    d["plots"][800] = {"skip": t("sk"), "kind": "k", "mode": "M", "file": "F"}
    return d


MISS = [{"kind": "muted", "nodes": ["not translated"]}]


def talks(doc):
    """The conversations of a document, by plot id."""
    p = doc["props"]
    return {c["id"]: c for c in p.get("conversations") or [c for s in p.get("steps", ()) for c in s["conversations"]]}


def said(rows):
    """[(row id, text)] of the rows in the order of the page, answers included."""
    out = []
    for r in rows:
        out.append((r["row"], richtext.to_text(r["text"])))
        for o in r.get("options", ()):
            out += [("answer", richtext.to_text(o["text"])), *said(o["rows"]), *([("note", o["note"])] if "note" in o else [])]
    return out


class Cached(unittest.TestCase):
    def cache(self, d=None):
        """The app over a cache built from `d`."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = store.open_store(tmp.name)
        self.addCleanup(db.close)
        build.build_lore(db, story_data() if d is None else d, {}, {"pack_hash": "p"})
        db.commit()
        return SimpleNamespace(db=db, banners=[])

    def changed(self, tweak):
        d = story_data()
        tweak(d)
        return self.cache(d)

    def drawn(self, doc):
        """The document, whose page is drawn too: a fact that does not fit its shape is an error."""
        ui.render(doc)
        return doc


class Story(Cached):
    def setUp(self):
        self.app = self.cache()
        self.db = self.app.db

    def line(self, lid, **q):
        return self.drawn(lore_pages.line_doc(self.app, lid, {k: [v] for k, v in q.items()}))

    def chapter(self, cid, **q):
        return self.drawn(lore_pages.chapter_doc(self.app, cid, {k: [v] for k, v in q.items()}))

    def test_a_name_is_the_heading_and_the_tab_of_its_page(self):
        doc, part = self.chapter(1), self.line(1001)
        name = richtext.to_text(doc["props"]["heading"])
        self.assertEqual(doc["title"], name)
        self.assertNotRegex(name, "[0-9]")
        self.assertEqual(part["title"], f"{richtext.to_text(part['props']['heading'])}, {name}")
        self.assertEqual(part["props"]["back"], [{"href": "/lore/chapter/1?g=m#line-1001", "name": doc["props"]["heading"]}])

    def test_without_a_name_a_part_is_counted_in_reading_order(self):
        self.assertEqual((self.chapter(2)["title"], self.line(2002)["title"]), ("Chapter 2", "Chapter 2, part 2"))
        self.assertEqual(self.line(2003)["title"], "Br, Chapter 2")
        self.assertNotIn("zz", json.dumps(self.chapter(2)))

    def test_a_chapter_lists_what_can_be_read_and_the_rest_apart(self):
        p = self.chapter(2)["props"]
        self.assertEqual(p["note"], "3 story parts.")
        self.assertEqual([(s["heading"], [(e["name"], e["href"], e["note"]) for e in s["entries"]]) for s in p["sections"]],
                         [(["Branch stories"], [(["Br"], "/lore/line/2003?g=m", "2 steps")])])
        self.assertEqual(p["silent"], [{"name": ["Named"], "note": "no text"}, {"name": ["Chapter 2, part 2"], "note": "no text"}])
        row = p["sections"][0]["entries"][0]["id"]
        self.assertTrue(self.line(2003)["props"]["back"][0]["href"].endswith("#" + row))

    def test_a_part_of_which_nothing_is_translated_says_so(self):
        def tw(d):
            br(d)["steps"] = [{"task": 1, "step": 1, "story": t("zz", status="miss"), "detail": t(""), "plots": []}]
        self.app = self.changed(tw)
        self.assertEqual(self.chapter(2)["props"]["silent"][2], {"name": ["Br"], "note": "not translated"})

    def test_main_parts_come_first_and_types_without_a_name_last(self):
        def tw(d):
            for lid, kind in ((2007, 9), (2008, 3), (2009, 1)):
                d["lines"].append({**br(d), "id": lid, "type": kind, "name": t(f"odd{kind}")})
        self.app = self.changed(tw)
        sections = self.chapter(2)["props"]["sections"]
        self.assertEqual([(s["heading"], [e["name"] for e in s["entries"]]) for s in sections],
                         [(["Main story"], [["odd1"]]), (["Branch stories"], [["Br"]]), (["Other parts"], [["odd9"], ["odd3"]])])
        self.assertNotIn("type 9", json.dumps(self.chapter(2)))
        # previous and next follow this order and step over the parts without a text
        turn = lambda lid: tuple((self.line(lid)["props"].get(k) or {}).get("href") for k in ("previous", "next"))
        self.assertEqual([turn(i) for i in (2009, 2003, 2007, 2008)], [
            (None, "/lore/line/2003?g=m"), ("/lore/line/2009?g=m", "/lore/line/2007?g=m"),
            ("/lore/line/2003?g=m", "/lore/line/2008?g=m"), ("/lore/line/2007?g=m", None)])

    def test_a_plot_with_a_summary_and_no_dialogue_is_its_summary_alone(self):
        plot = talks(self.line(2003))[800]
        self.assertEqual((plot["summary"], plot["rows"]), ([["pdes"], ["outline here"]], []))
        self.assertEqual(self.db.execute("SELECT json FROM lore_plots WHERE plot=800").fetchone()[0].count('"n"'), 0)
        self.db.execute("UPDATE lore_plots SET json=json_set(json, '$.skip', NULL) WHERE plot=800")
        self.assertEqual(talks(self.line(2003))[800].keys(), {"id", "summary", "rows"})  # no heading that opens an empty page

    def test_a_step_or_a_plot_that_holds_nothing_is_left_out(self):
        def tw(d):
            br(d)["steps"][0]["story"] = NO
            p = br(d)["steps"][1]["plots"][0]
            p["des"] = p["outline"] = NO
            d["plots"][800]["skip"] = NO
        self.app = self.changed(tw)
        doc = self.line(2003)
        self.assertEqual([s["name"] for s in doc["props"]["steps"]], ["Step 1.2"])
        self.assertEqual(list(talks(doc)), [500])
        self.assertEqual(self.line(2002)["props"]["steps"], [])
        self.assertIn("This part has no text.", ui.render(self.line(2002)))

    def test_gender_f_changes_a_gendered_line_and_every_link(self):
        for g, there, gone in (("m", "masc", "wmn"), ("f", "wmn", "masc")):
            doc = self.line(2003, g=g)
            self.assertIn(there, json.dumps(doc))
            self.assertNotIn(gone, json.dumps(doc))
            self.assertEqual(doc["props"]["toggle"], {"path": "/lore/line/2003", "shown": g})
            self.assertEqual(set(re.findall(r'"href": "[^"]*[?&]g=(.)', json.dumps([doc, self.chapter(2, g=g)]))), {g})
        self.assertNotIn("toggle", self.chapter(2)["props"])  # nothing there differs

    def test_speaker_miss_and_empty_speaker(self):
        rows = {r["row"]: r for r in talks(self.line(2003))[500]["rows"]}
        self.assertEqual(rows[rid(500, 1)]["speaker"], ["Ann"])
        self.assertEqual(rows[rid(500, 2)]["speaker"], [{"kind": "muted", "nodes": ["speaker not translated"]}])
        self.assertNotIn("speaker", rows[rid(500, 3)])

    def test_a_choice_lists_its_options_and_only_statements_of_its_own_plot(self):
        self.assertEqual(said(talks(self.line(2003))[500]["rows"]), [
            (rid(500, 1), "hello"), ("answer", "yes"), (rid(500, 4), "in branch"), ("answer", "no"), ("answer", "none here"), ("note", lore_pages.ELSEWHERE),
            (rid(500, 2), "masc"), (rid(500, 3), "narration")])

    def test_how_to_read_is_said_once_a_page_and_only_with_dialogue(self):
        self.assertEqual(self.line(2003)["props"]["note"], f"{lore_pages.ORDER_NOTE} {lore_pages.BRANCH_NOTE}")
        page = ui.render(self.line(2003))
        self.assertEqual((page.count(lore_pages.ORDER_NOTE), page.count(lore_pages.BRANCH_NOTE)), (1, 1))
        self.assertNotIn("note", self.line(2002)["props"])

    def test_each_conversation_is_a_link_that_says_what_opens(self):
        plot = talks(self.line(2003, g="f"))[500]
        self.assertEqual((plot["name"], plot["href"]), ("Conversation 500", "/lore/plot/500?g=f"))
        self.assertIn('id="plot-500"><h3><a href="/lore/plot/500?g=f">Conversation 500</a></h3>', ui.render(self.line(2003, g="f")))

    def test_story_page_counts_come_from_the_rows(self):
        story = lambda: self.drawn(lore_pages.story_doc(self.app, {}))["props"]["sections"][0]
        self.assertEqual((story()["note"], [e["name"] for e in story()["entries"]][1], [e["note"] for e in story()["entries"]]),
                         ("2 chapters, 5 story parts.", ["Chapter 2"], ["2 parts", "3 parts"]))
        self.db.execute("DELETE FROM lore_docs WHERE kind='line' AND id='2002'")
        self.assertEqual(story()["note"], "2 chapters, 4 story parts.")

    def test_routes(self):
        for path, code in (("/lore/story", 200), ("/lore/chapter/1", 200), ("/lore/line/2003", 200),
                           ("/lore/chapter/99", 404), ("/lore/line/99", 404), ("/lore/line/x", 404)):
            self.assertEqual(server.route(self.app, path, {})[0], code, path)

    def test_a_large_line_is_read_quickly(self):
        d = story_data()
        d["dialogue"] += [{"id": 60000 + i, "plot": 600, "n": i, "speaker": t("S"), "text": t("x" * 40),
                           "gendered": False, "choice": 0, "dgender": False, "plain": "en"} for i in range(1, 100)]
        build.build_lore(self.db, d, {}, {})
        start = time.time()
        doc = lore_pages.line_doc(self.app, 1002, {})
        self.assertEqual(len(talks(doc)[600]["rows"]), 99)
        self.assertLess(time.time() - start, 1.0)

    def test_text_is_escaped(self):
        d = story_data()
        d["dialogue"][0]["text"] = t("a & <script>alert(1)</script>")
        build.build_lore(self.db, d, {}, {})
        page = ui.render(self.line(2003))
        self.assertIn("a &amp; alert(1)", page)
        self.assertNotIn("<script", page)


def br(d):
    return next(ln for ln in d["lines"] if ln["id"] == 2003)


class Untranslated(Cached):
    """A miss or placeholder is said to be not translated, never hidden as "no text"."""

    def line(self, tweak):
        return self.drawn(lore_pages.line_doc(self.changed(tweak), 2003, {}))

    def test_a_step_story_or_detail_miss_shows_the_note(self):
        def tw(d):
            br(d)["steps"][0]["story"] = t("zz", status="miss")
            br(d)["steps"][0]["detail"] = t("yy", status="placeholder")
        doc = self.line(tw)
        self.assertEqual(doc["props"]["steps"][0]["texts"], [MISS, MISS])
        self.assertNotIn("zz", json.dumps(doc))

    def test_a_description_or_outline_miss_shows_the_note(self):
        def tw(d):
            br(d)["steps"][1]["plots"][0].update(des=t("zz", status="miss"), outline={"en": "", "status": "miss"})
        self.assertEqual(talks(self.line(tw))[800]["summary"], [MISS, MISS])

    def test_chapter_text_and_tip_miss_show_the_note(self):
        def tw(d):
            d["chapters"][0]["text"] = t("zz", status="miss")
            d["chapters"][0]["tip"] = t("yy", status="placeholder")
        self.assertEqual(lore_pages.chapter_doc(self.changed(tw), 1, {})["props"]["texts"], [MISS, MISS])

    def test_an_empty_chapter_text_shows_nothing(self):
        self.assertNotIn("not translated", json.dumps(lore_pages.chapter_doc(self.cache(), 1, {})))


class Nested(Cached):
    def rows(self, rows, options):
        def tw(d):
            d["dialogue"] = [{"id": rid(600, n), "plot": 600, "n": n, "speaker": t("S"), "text": t(f"row{n}"),
                              "gendered": False, "choice": c, "dgender": False, "plain": "en"} for n, c in rows]
            d["choices"] = [{"choice": c, "i": i, "text": t(f"opt{c}{i}"), "empty": False, "statements": st, "last": 0,
                             "next": 0} for c, i, st in options]
        return said(talks(self.drawn(lore_pages.plot_doc(self.changed(tw), 600, {})))[600]["rows"])

    def test_a_branch_row_that_names_a_choice_shows_its_own_options(self):
        self.assertEqual(self.rows([(1, 11), (2, 12), (3, 0), (4, 0)], [(11, 1, [rid(600, 2)]), (11, 2, [rid(600, 4)]), (12, 1, [rid(600, 3)])]), [
            (rid(600, 1), "row1"), ("answer", "opt111"), (rid(600, 2), "row2"), ("answer", "opt121"), (rid(600, 3), "row3"), ("answer", "opt112"), (rid(600, 4), "row4")])

    def test_branches_that_loop_back_are_each_shown_once(self):
        self.assertEqual(self.rows([(1, 11), (2, 12)], [(11, 1, [rid(600, 2)]), (12, 1, [rid(600, 1)])]), [
            (rid(600, 1), "row1"), ("answer", "opt111"), (rid(600, 2), "row2"), ("answer", "opt121"), ("note", lore_pages.RETURNS)])


class Outline(Cached):
    def test_an_outline_and_the_skip_text_stand_with_the_dialogue_of_the_same_plot(self):
        app = self.cache()
        plot = talks(lore_pages.line_doc(app, 1001, {}))[500]
        self.assertIn(["ol"], plot["summary"])
        self.assertEqual((plot["skip"], len(plot["rows"]) > 0), (["sk"], True))
        page = ui.render(lore_pages.line_doc(app, 1001, {}))
        self.assertLess(page.index("<p>ol</p>"), page.index('class="dline"'))
        self.assertEqual(talks(lore_pages.plot_doc(app, 500, {}))[500]["skip"], ["sk"])


class Talk(Cached):
    """Plots no step lists: 120 invented plots of kind `kz` (ids 9000..9119), one of kind `ky`; the story data's own
    unlisted plot 700 has kind ``."""

    def setUp(self):
        d = story_data()
        for i in range(120):
            d["dialogue"].append({"id": (9000 + i) * 100 + 1, "plot": 9000 + i, "n": 1, "speaker": t("S"),
                                  "text": t(f"talk {9000 + i}", "her" if i == 60 else None), "gendered": False, "choice": 0, "dgender": False,
                                  "plain": "en"})
            d["plots"][9000 + i] = {"skip": t(""), "kind": "kz", "mode": "M", "file": "F"}
        d["dialogue"].append({"id": 950001, "plot": 9500, "n": 1, "speaker": t("S"), "text": t("other kind"),
                              "gendered": False, "choice": 0, "dgender": False, "plain": "en"})
        d["dialogue"].append({"id": 70001, "plot": 700, "n": 1, "speaker": t("S"), "text": t("no head"),
                              "gendered": False, "choice": 0, "dgender": False, "plain": "en"})
        d["plots"][9500] = {"skip": t(""), "kind": "ky", "mode": "M", "file": "F"}
        self.app = self.cache(d)
        self.db = self.app.db

    def talk(self, ch, kind, **q):
        doc = lore_pages.talk_doc(self.app, ch, kind, {k: [v] for k, v in q.items()})
        return doc and self.drawn(doc)

    def test_fifty_a_page_in_id_order(self):
        self.assertEqual([list(talks(self.talk(0, "kz", page=str(n)))) for n in (1, 2, 3)],
                         [list(range(9000, 9050)), list(range(9050, 9100)), list(range(9100, 9120))])
        doc = self.talk(0, "kz", page="3")
        self.assertEqual((doc["title"], doc["props"]["heading"]), ("Conversations: kz, page 3 of 3", "Conversations: kz"))
        self.assertEqual(doc["props"]["notes"], ["120 conversations that no story part lists.", lore_pages.ORDER_NOTE])

    def test_a_bad_page_number_is_404(self):
        for bad in ("0", "-1", "x", "4", "1.5", "99999999999"):
            self.assertIsNone(self.talk(0, "kz", page=bad), bad)
            self.assertEqual(server.route(self.app, "/lore/talk/0/kz", {"page": [bad]})[0], 404, bad)
        self.assertEqual(server.route(self.app, "/lore/talk/0/kz", {"page": ["3"]})[0], 200)

    def test_an_unknown_kind_or_chapter_is_404(self):
        for ch, kind in ((0, "nope"), (77, "kz"), (1, "kz")):  # chapter 1 exists, but no plot of that group is unlisted
            self.assertIsNone(self.talk(ch, kind))
            self.assertEqual(server.route(self.app, f"/lore/talk/{ch}/{kind}", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/talk/x/kz", {})[0], 404)

    def test_the_groups_are_listed_on_the_story_page(self):
        other = lore_pages.story_doc(self.app, {})["props"]["sections"][1]
        self.assertEqual((other["heading"], other["note"]), (["Other conversations"], "122 conversations that no story part lists."))
        self.assertEqual([(e["name"], e["href"], e["note"]) for e in other["entries"]], [
            (["ky"], "/lore/talk/0/ky?g=m", "1 conversation"), (["kz"], "/lore/talk/0/kz?g=m", "120 conversations"),
            (["Without a kind"], "/lore/talk/0/-?g=m", "1 conversation")])  # plot 700: no head, so no kind (path segment `-`)
        self.assertEqual(list(talks(self.talk(0, "-"))), [700])  # the listed plots 500 and 800 have no kind group here
        self.assertEqual([e["id"] for e in other["entries"]][1], self.talk(0, "kz")["props"]["back"][0]["href"].partition("#")[2])

    def test_plot_page(self):
        doc = self.drawn(lore_pages.plot_doc(self.app, 9001, {}))
        self.assertEqual((doc["title"], said(talks(doc)[9001]["rows"])), ("Conversation 9001", [(900101, "talk 9001")]))
        self.assertNotIn("name", talks(doc)[9001])  # the heading of the page says it
        self.assertIsNone(lore_pages.plot_doc(self.app, 123456, {}))
        self.assertEqual(server.route(self.app, "/lore/plot/123456", {})[0], 404)
        self.assertEqual(server.route(self.app, "/lore/plot/9001", {})[0], 200)

    def test_the_way_back_opens_the_page_that_holds_the_plot_at_the_plot(self):
        for pid, page in ((9000, ""), (9049, ""), (9050, "page=2&"), (9119, "page=3&")):
            back = lore_pages.plot_doc(self.app, pid, {"g": ["f"]})["props"]["back"]
            self.assertEqual([b["href"] for b in back], [f"/lore/talk/0/kz?{page}g=f#plot-{pid}"])
            self.assertIn(pid, talks(self.talk(0, "kz", page=page[5:-1] or "1")))
        listed = lore_pages.plot_doc(self.app, 500, {})["props"]["back"]
        self.assertIn({"href": "/lore/line/2003?g=m#plot-500", "name": ["Br"]}, listed)
        self.assertEqual(len(listed), len(lore_pages.listed_plots(self.app)[500]))

    def test_the_switch_on_a_list_keeps_its_page_and_marks_the_choice(self):
        doc = self.talk(0, "kz", page="2", g="f")
        self.assertEqual(doc["props"]["toggle"], {"path": "/lore/talk/0/kz", "page": 2, "shown": "f"})
        self.assertIn('<a class="on" href="/lore/talk/0/kz?page=2&amp;g=f" aria-current="true">female</a>', ui.render(doc))
        self.assertNotIn("toggle", self.talk(0, "kz", page="3")["props"])  # no text of that page differs

    def test_a_long_group_has_first_last_and_every_tenth_page_above_and_below(self):
        d = story_data()
        d["dialogue"] = [{"id": (7000 + i) * 100 + 1, "plot": 7000 + i, "n": 1, "speaker": t("S"), "text": t("x"),
                          "gendered": False, "choice": 0, "dgender": False, "plain": "en"} for i in range(50 * 23)]
        d["plots"].update({7000 + i: {"skip": t(""), "kind": "kz", "mode": "M", "file": "F"} for i in range(50 * 23)})
        build.build_lore(self.db, d, {}, {})
        at = lambda n: f"/lore/talk/0/kz?{f'page={n}&' if n > 1 else ''}g=f"
        doc = self.talk(0, "kz", page="12", g="f")
        self.assertEqual(doc["props"]["pager"], {"page": 12, "last": 23, "previous": at(11), "next": at(13),
                                                 "jumps": [{"page": n, "href": at(n)} for n in (1, 10, 20, 23)]})
        self.assertEqual(ui.render(doc).count('class="pager"'), 2)
        self.assertEqual([k in self.talk(0, "kz", page=n)["props"]["pager"] for n in ("1", "23") for k in ("previous", "next")], [False, True, True, False])


class Unlisted(Cached):
    """`/lore/unlisted` and `/lore/unlisted/<plot>` (WEB-7 step 3) on invented rows: plots 500 (also indexed), 800 and 900."""

    def setUp(self):
        self.app = self.cache(data_unlisted())
        self.db = self.app.db

    def page(self, **q):
        doc = lore_pages.unlisted_doc(self.app, {k: [v] for k, v in q.items()})
        return doc and self.drawn(doc)

    def test_female_text_with_g_f(self):
        self.assertEqual([said(talks(self.page(g=g))[800]["rows"])[0][1] for g in "mf"], ["he", "she"])
        self.assertEqual(self.page(g="f")["props"]["toggle"], {"path": "/lore/unlisted", "shown": "f"})

    def test_bad_page_numbers_and_unknown_plot_are_404(self):
        for q in ("0", "-1", "x", "2", "1.5"):
            self.assertIsNone(self.page(page=q), q)
        self.assertIsNotNone(self.page(page="1"))
        self.assertIsNone(lore_pages.unlisted_plot_doc(self.app, 1234, {}))
        self.assertIsNone(lore_pages.unlisted_plot_doc(self.app, 600, {}))  # a stored plot, but not an unlisted one

    def test_no_summary_row_names_the_build_command_and_is_200(self):
        self.db.execute("DELETE FROM lore_docs WHERE kind LIKE 'unlisted%'")
        self.assertIn("tools.web build --part lore", self.page()["props"]["command"])
        self.assertEqual(self.page()["title"], "Not yet listed in the game")
        self.assertIsNone(lore_pages.unlisted_plot_doc(self.app, 800, {}))

    def test_a_missing_choice_is_said_in_the_details(self):
        self.assertNotIn("in no config file", json.dumps(self.page()))
        doc = json.loads(self.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted_summary'").fetchone()[0])
        doc["choices_missing"] = 3
        self.db.execute("UPDATE lore_docs SET json=? WHERE kind='unlisted_summary'", (json.dumps(doc),))
        self.assertIn("3 choice ids that these rows name are in no config file and not in the index", " ".join(self.page()["props"]["details"]))

    def test_a_summary_with_zero_rows(self):
        self.db.execute("DELETE FROM lore_docs WHERE kind='unlisted'")
        self.assertEqual((self.page()["props"]["notes"], self.page()["props"]["conversations"]), (["This version of the game has none."], []))

    def test_a_not_translated_row_shows_the_note_and_never_the_source(self):
        doc = self.drawn(lore_pages.unlisted_plot_doc(self.app, 800, {}))
        self.assertEqual(talks(doc)[800]["rows"][1]["text"], MISS)
        self.assertNotIn("gone", json.dumps(doc))

    def test_every_heading_says_that_it_is_not_listed(self):
        self.assertEqual([c["name"] for c in self.page()["props"]["conversations"]],
                         [f"Conversation {i} (not yet listed in the game)" for i in (500, 800, 900)])
        one = lore_pages.unlisted_plot_doc(self.app, 800, {})
        self.assertEqual((one["title"], one["props"]["heading"]), ("Not yet listed in the game: conversation 800",) * 2)
        self.assertEqual(one["props"]["back"], [{"href": "/lore/unlisted?g=m#plot-800", "name": ["Not yet listed in the game"]}])

    def test_the_text_is_plain_and_how_it_is_known_stands_in_the_details(self):
        p = self.page()["props"]
        self.assertTrue(p["notes"][0].startswith("4 lines of dialogue in 3 conversations are in the game's files, but the game does not list them"))
        self.assertEqual(p["notes"][1], "2 lines are in English, 1 have nothing to translate, 1 are not translated.")
        self.assertNotRegex(" ".join(p["notes"]), "index|config|pack|ASSUMED")
        details = " ".join(p["details"])
        for want in ("Config file F_1", "season 209", "latest stage season is 208", "unreleased season is ASSUMED", "only through its index"):
            self.assertIn(want, details)

    def test_a_plot_also_in_the_index_links_to_it(self):
        self.assertEqual({i: c.get("other") for i, c in talks(self.page(g="f")).items()}, {500: "/lore/plot/500?g=f", 800: None, 900: None})

    def test_other_pages_do_not_change(self):
        self.assertNotIn("late", json.dumps(lore_pages.plot_doc(self.app, 500, {})))  # the unindexed row is not in the plot's own page
        self.assertEqual(lore_pages.talk_groups(self.app).get((1, "k")), None)
        self.assertEqual([r[0] for r in self.db.execute("SELECT plot FROM lore_plots ORDER BY plot")], [500, 600, 700])

    def test_fifty_plots_a_page(self):
        d = data_unlisted()
        base = unlisted()["rows"][3]
        d["unlisted"]["rows"] = [{**base, "id": (1000 + i) * 100 + 1, "plot": 1000 + i, "n": 1} for i in range(120)]
        build.build_lore(self.db, d, {}, {})
        self.assertEqual([len(self.page(page=str(n))["props"]["conversations"]) for n in (1, 2, 3)], [50, 50, 20])
        self.assertIsNone(self.page(page="4"))
        self.assertEqual(lore_pages.unlisted_plot_doc(self.app, 1070, {})["props"]["back"][0]["href"], "/lore/unlisted?page=2&g=m#plot-1070")


if __name__ == "__main__":
    unittest.main()
