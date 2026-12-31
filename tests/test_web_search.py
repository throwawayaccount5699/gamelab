"""gamelab.web.search, the document maker and the index builder, on an invented cache (invented texts; no game files)."""
import contextlib
import copy
import datetime
import io
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from gamelab.names import CJK
from gamelab.web import build, search, search_pages, server, store, ui
from tests.test_web_hero_pages import XSS, attr, profile, seed_heroes, seed_skills, tx
from tests.test_web_lore_build import data as lore_data_base, t, unlisted
from tests.test_web_synergy_pages import seed_synergy
from tools import web

NOW = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)


def lore_data():
    d = copy.deepcopy(lore_data_base())
    d["chapters"] = [{"id": 1, "name": t("Quillfeather"), "order": t("o"), "text": t("Chapter text zorbel"),
                      "tip": t("Chapter tip plimm")}]
    d["lines"][0]["name"] = t("Frostwake")
    d["heroes"] = {1: [{"id": 1, "default": True, "trust": 0, "story": t("first fable")},
                       {"id": 2, "default": False, "trust": 30, "story": t("second tale", "second tale she")},
                       {"id": 3, "default": False, "trust": 0, "story": t("lost wolf", status="miss")}], 2: []}
    d["archive"]["texts"][0]["pages"] = [{"order": 1, "title": t("Pagetitle"), "content": t("Pagebody <link=Alpha></link>")}]
    d["archive"]["items"] = [{"id": 91, "type": "G", "has_row": True, "content": t("Itemstory")}]
    d["archive"]["cases"] = [{"id": 92, "name": t("Casename"), "text": t("Casetext")},
                             {"id": 93, "name": t("x", status="miss"), "text": t("hidden clue", status="miss")}]
    d["unlisted"] = unlisted()
    return d


def seed_stages(db):
    with db:
        db.execute("INSERT INTO stages VALUES (101, 7, 3, 1, 'regular AFK', 'left', 'ASSUMED', 1000, 4, 55)")
        db.execute("INSERT INTO stages VALUES (102, 7, 3, 2, 'regular AFK', 'left', 'ASSUMED', 1001, 4, 56)")
        for sid, tids in ((101, (5001, 5002)), (102, (5002,))):
            db.execute("INSERT INTO enemies VALUES (?, ?)", (sid, json.dumps({"units": [{"tid": t_} for t_ in tids]})))
        db.executemany("INSERT INTO names VALUES ('unit', ?, ?, ?, ?)",
                       [(5001, "Grimhound", "en", "c1"), (5002, "gone", "miss", "c2")])
        store.set_meta(db, zone_groups=json.dumps({"55": {"name": "Mistvale", "status": "en", "season": 7},
                                                   "56": {"name": "", "status": "miss", "season": 7}}))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = store.open_store(self.tmp.name)
        self.addCleanup(self.db.close)
        self.app = SimpleNamespace(db=self.db, banners=[], site=None)

    def docs(self, kind=None):
        return [d for d in search.docs(self.app) if kind is None or d[0] == kind]

    def stored(self):
        return self.db.execute("SELECT kind, url, title, body FROM search ORDER BY rowid").fetchall()

    def seed_all(self):
        seed_heroes(self.db)
        seed_skills(self.db)
        seed_stages(self.db)
        seed_synergy(self.db)
        build.build_lore(self.db, lore_data(), {}, {"pack_hash": "p"})
        self.db.commit()

    def kinds(self, rows):
        return {r[0] for r in rows}


class Rows(Base):
    def test_an_empty_cache_gives_no_documents(self):
        self.assertEqual(self.docs(), [])
        counts = search.build_index(self.db, NOW)
        self.assertEqual(counts, dict.fromkeys(search.KINDS, 0))
        self.assertEqual(self.stored(), [])
        meta = store.get_meta(self.db)
        self.assertEqual((meta["search_version"], meta["search_built_at"]), (str(search.SEARCH_VERSION), "2026-01-02T03:04:05Z"))
        self.assertEqual(json.loads(meta["search_source"])["rows"]["heroes"], 0)

    def test_a_cache_with_no_lore_synergy_or_unlisted_rows_skips_those_kinds(self):
        seed_heroes(self.db)
        seed_skills(self.db)
        seed_stages(self.db)
        got = self.kinds(self.docs())
        self.assertEqual(got, {"hero", "skill", "glossary", "stat", "stage"})
        build.build_lore(self.db, {**lore_data_base(), }, {}, {"pack_hash": "p"})  # lore, but no unlisted rows at all
        got = self.kinds(self.docs())
        self.assertTrue({"chapter", "line", "story", "archive", "dialogue"} <= got)
        self.assertFalse({"unlisted", "guide"} & got)

    def test_every_kind_is_made_from_a_full_cache(self):
        self.seed_all()
        counts = search.build_index(self.db, NOW)
        self.assertEqual({k for k, n in counts.items() if not n}, set(), counts)
        self.assertEqual(sum(counts.values()), len(self.stored()))

    def test_a_miss_text_is_absent_from_the_index(self):
        self.seed_all()
        text = " ".join(" ".join(r[2:]) for r in self.docs())
        for hidden in ("lost wolf", "hidden clue", "gone", "中文"):
            self.assertNotIn(hidden, text)
        self.assertIn("Grimhound", text)
        self.assertIn("first fable", text)

    def test_a_link_with_no_inner_text_is_indexed_as_the_glossary_label(self):
        seed_heroes(self.db)
        seed_skills(self.db)
        self.db.execute("UPDATE hero_skills SET json=replace(json, 'Mastery text EP', 'Mastery <link=Alpha></link> ep')")
        body = [d for d in self.docs("skill") if d[1] == "/hero/1#skills"][0][3]
        self.assertIn("Mastery Alpha tip ep", body)
        lore = [d for d in self._lore_docs("archive") if d[1].startswith("/lore/archive/G")][0][3]
        self.assertIn("Pagebody Alpha tip", lore)

    def _lore_docs(self, kind):
        self.db.execute("INSERT OR REPLACE INTO glossary VALUES ('Alpha', ?)",
                        (json.dumps({"kind": "tip", "table": "t", "pic": None, "en": "Alpha tip", "status": "en"}),))
        build.build_lore(self.db, lore_data(), {}, {"pack_hash": "p"})
        return self.docs(kind)

    def test_text_is_plain_decoded_and_free_of_control_characters(self):
        seed_heroes(self.db)
        seed_skills(self.db)
        self.db.execute("UPDATE heroes SET json=replace(json, 'Desc1', 'D\\u0007e\\u0002sc  &amp; <b>x</b>\\n\\ty') WHERE id=1")
        body = self.docs("hero")[0][3]
        self.assertIn("Title1", body)
        self.assertIn("Desc &amp; <b>x</b> y", body)  # stored text is plain; its `<` and `&` are only escaped for the page
        self.assertFalse(any(c in body for c in "\x07\x02\t"))
        self.assertEqual(body.split("\n"), ["Title1", "Desc &amp; <b>x</b> y"])
        skill = [d for d in self.docs("skill") if d[1] == "/hero/2?text=mn#skills"][0][3]  # the text outside the season
        self.assertIn("Other hero A & B < C", skill)
        self.assertNotIn("&amp;", skill)
        self.assertIn("Hits for 6 with Alpha and Pic", [d for d in self.docs("skill") if d[1] == "/hero/1#skills"][0][3])
        for d in self.docs():
            self.assertNotIn("\x02", d[2] + d[3])
            self.assertNotIn("\x03", d[2] + d[3])

    def test_account_rows_are_never_indexed(self):
        self.seed_all()
        self.db.execute("INSERT INTO account VALUES (1, ?)", (json.dumps({"note": "zzaccountzz", "hero": 1}),))
        self.db.execute("INSERT INTO meta VALUES ('account_state', 'zzaccountzz')")
        search.build_index(self.db, NOW)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM search WHERE search MATCH 'zzaccountzz'").fetchone()[0], 0)
        self.assertFalse(any("zzaccountzz" in " ".join(r) for r in self.stored()))

    def test_hidden_hero_pages_have_no_skill_or_story_documents(self):
        self.seed_all()
        self.db.execute("DELETE FROM heroes WHERE id=2")
        self.assertNotIn("/hero/2", {d[1].partition("#")[0] for d in self.docs("skill") + self.docs("story")})
        self.assertIn("/hero/1", {d[1].partition("#")[0] for d in self.docs("skill") + self.docs("story")})


class Variants(Base):
    def test_a_female_text_and_an_mn_text_go_into_a_second_document_with_only_the_differences(self):
        self.seed_all()
        story = {d[1]: d for d in self.docs("story")}
        self.assertEqual(set(story), {"/hero/1#stories", "/hero/1?g=f#stories"})
        self.assertEqual(story["/hero/1#stories"][3], "first fable\nsecond tale")
        self.assertEqual(story["/hero/1?g=f#stories"][3], "second tale she")
        skill = {d[1]: d for d in self.docs("skill")}
        self.assertIn("/hero/1?text=mn#skills", skill)
        self.assertIn("Hits for 5 with Alpha", skill["/hero/1?text=mn#skills"][3])
        self.assertNotIn("Hits for 6", skill["/hero/1?text=mn#skills"][3])
        self.assertIn("Hits for 6 with Alpha", skill["/hero/1#skills"][3])
        self.assertNotIn("Hits for 5 with", skill["/hero/1#skills"][3])
        self.assertIn("/hero/2?text=mn#skills", skill)  # mn and ep differ for hero 2 too: its own variant
        dialogue = {d[1]: d[3] for d in self.docs("dialogue")}
        self.assertIn("Sp: m", dialogue["/lore/plot/500"])
        self.assertIn("Sp: f", dialogue["/lore/plot/500?g=f"])
        self.assertNotIn("Sp: hi", dialogue["/lore/plot/500?g=f"])

    def test_no_text_is_in_two_documents_of_one_page(self):
        self.seed_all()
        by_page = {}
        for kind, url, title, body in self.docs():
            if kind in ("skill", "story", "dialogue", "line", "chapter"):
                by_page.setdefault((kind, url.split("?")[0]), []).append(set(body.split("\n")))
        for key, bodies in by_page.items():
            if len(bodies) == 2:
                self.assertFalse(bodies[0] & bodies[1], key)

    def test_a_text_that_does_not_differ_has_no_variant_document(self):
        seed_heroes(self.db)
        seed_skills(self.db)
        self.db.execute("UPDATE hero_skills SET json=replace(json, 'Other hero A & B < C', 'Other hero EP') WHERE hero=2")
        self.assertNotIn("/hero/2?text=mn#skills", {d[1] for d in self.docs("skill")})


class Kinds(Base):
    def setUp(self):
        super().setUp()
        self.seed_all()

    def test_documents_of_the_page_kinds(self):
        by = {k: {d[1]: d for d in self.docs(k)} for k in search.KINDS}
        self.assertEqual(by["hero"]["/hero/1"][2:], ("Hero1", "Title1\nDesc1"))
        self.assertEqual(by["hero"]["/hero/2"][2:], ("code2 (id 2)", "Desc2"))  # name and title not translated
        self.assertIn("/glossary#k-Alpha", by["glossary"])
        self.assertNotIn("/glossary#k-Pic", by["glossary"])  # picture-only
        stat = by["stat"]["/stats#attr-ATK"]
        self.assertEqual(stat[2], XSS)
        self.assertEqual(stat[3], XSS + "\nAbout ATK")
        self.assertNotIn("/stats#attr-NOROW", by["stat"])
        self.assertNotIn("/stats#attr-ZERO", by["stat"])
        self.assertEqual(by["chapter"]["/lore/chapter/1"][2:], ("Quillfeather", "Chapter text zorbel\nChapter tip plimm"))
        self.assertIn("first fable", by["story"]["/hero/1#stories"][3])
        self.assertEqual(by["archive"]["/lore/cases#case-1"][2:], ("Casename", "Casename\nCasetext"))
        self.assertTrue(any(u.startswith("/lore/archive/G") and "#text-" in u for u in by["archive"]))

    def test_a_glossary_entry_is_titled_with_the_word_it_explains(self):
        with self.db:
            self.db.execute("""UPDATE glossary SET json=json_set(json, '$.word', 'burning') WHERE key='Alpha'""")
        self.assertEqual({d[1]: d[2] for d in self.docs("glossary")}["/glossary#k-Alpha"], "burning")

    def test_line_documents_hold_step_texts_and_plot_summaries(self):
        line = {d[1]: d for d in self.docs("line")}["/lore/line/1001"]
        self.assertEqual(line[2], "Frostwake")
        self.assertEqual(line[3].split("\n"), ["s1", "d1", "pd", "ol"])

    def test_dialogue_rows_options_and_skip_text(self):
        d = {x[1]: x for x in self.docs("dialogue")}
        self.assertEqual(d["/lore/plot/500"][2], "Conversation 500")
        self.assertEqual(d["/lore/plot/500"][3].split("\n"), ["Sp: hi", "Sp: m", "yes", "sk"])  # the miss row is absent
        self.assertIn("/lore/plot/700", d)
        self.assertNotIn("/lore/plot/600", d)  # no row at all

    def test_unlisted_plots_have_the_note_in_the_title(self):
        d = {x[1]: x for x in self.docs("unlisted")}
        self.assertEqual(set(u.split("?")[0] for u in d), {"/lore/unlisted/500", "/lore/unlisted/800", "/lore/unlisted/900"})
        for x in d.values():
            self.assertTrue(x[2].endswith("(not yet listed in the game)"), x[2])
        self.assertIn("Us: he", d["/lore/unlisted/800"][3])
        self.assertIn("Us: she", d["/lore/unlisted/800?g=f"][3])

    def test_stage_and_line_documents(self):
        d = {x[1]: x for x in self.docs("stage")}
        self.assertEqual(d["/stage/101"][2], "Stage 101")
        body = d["/stage/101"][3].split("\n")
        self.assertEqual(body[:2], ["regular AFK, left (ASSUMED; our label)", "stage 1"])
        self.assertIn("Grimhound (id 5001)", body)
        self.assertIn("c2 (id 5002)", body)  # a name that is not English shows as the page shows it
        self.assertEqual(body[-1], "Mistvale")
        self.assertNotIn("gone", d["/stage/101"][3])
        self.assertEqual(d["/line/3"][3].split("\n"), ["regular AFK, left (ASSUMED; our label)", "Mistvale"])

    def test_the_index_is_made_without_drawing_a_page(self):
        with mock.patch.object(ui, "render", side_effect=AssertionError("a machine that builds the cache may have no Node")):
            self.assertEqual(len(self.docs("guide")), 8)

    def test_guide_sections_and_the_default_synergy_page(self):
        g = {x[1]: x for x in self.docs("guide")}
        self.assertEqual([u for u in g if u.startswith("/guide")], [f"/guide#s{i}" for i in range(1, 8)])
        self.assertTrue(g["/guide#s1"][2].startswith("1. What decides a win"))
        self.assertIn("Which heroes you take matters more", g["/guide#s1"][3])
        self.assertNotIn("What decides a win", g["/guide#s1"][3])
        self.assertNotIn("Limits", g["/guide#s5"][3])
        self.assertIn("/synergy", g)
        self.assertTrue(g["/synergy"][3])
        self.db.execute("DELETE FROM synergy")
        self.assertEqual(self.docs("guide"), [])


class Index(Base):
    def test_the_index_is_replaced_whole_and_can_be_searched(self):
        self.seed_all()
        counts = search.build_index(self.db, NOW)
        first = self.stored()
        self.assertEqual(search.build_index(self.db, NOW), counts)
        self.assertEqual(self.stored(), first)
        self.assertEqual(self.db.execute("SELECT kind FROM search WHERE search MATCH ? ORDER BY rowid", ('"zorbel"',)).fetchall(),
                         [("chapter",)])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM search WHERE search MATCH ?", ('"ener"*',)).fetchone()[0], 0)
        src = json.loads(store.get_meta(self.db)["search_source"])
        self.assertEqual(src["rows"]["stages"], 2)
        self.assertEqual(set(src), {"rows", "built_at", "synergy_store"})

    def test_a_failure_while_making_rows_leaves_the_old_index(self):
        self.seed_all()
        search.build_index(self.db, NOW)
        before, meta = self.stored(), store.get_meta(self.db)
        with mock.patch.object(search, "_stages", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
            search.build_index(self.db, NOW)
        self.assertEqual(self.stored(), before)
        self.assertEqual(store.get_meta(self.db), meta)

    def test_a_row_holding_cjk_is_refused_with_a_count_and_the_old_rows_stay(self):
        seed_heroes(self.db)
        search.build_index(self.db, NOW)
        before, meta = self.stored(), store.get_meta(self.db)
        self.db.execute("UPDATE heroes SET json=replace(json, 'Title1', ?) WHERE id=1", ("T中",))
        self.db.execute("UPDATE heroes SET json=replace(json, 'Desc3', ?) WHERE id=3", ("Dカ",))
        with self.assertRaises(search.SearchError) as ctx:
            search.build_index(self.db, NOW)
        self.assertEqual(ctx.exception.cjk, 2)
        self.assertIn("2 of", str(ctx.exception))
        self.assertNotIn("中", str(ctx.exception))  # the message names a kind and a url, never a text
        self.assertEqual(self.stored(), before)
        self.assertEqual(store.get_meta(self.db), meta)

    def test_build_index_holds_no_cjk_for_a_miss_text_with_chinese(self):
        seed_heroes(self.db)  # hero 2's name and title are Chinese with status miss
        self.assertEqual(search.build_index(self.db, NOW)["hero"], 3)
        self.assertFalse(any(CJK.search(r[2] + r[3]) for r in self.stored()))

    def test_a_character_and_attribute_with_extra_keys_are_still_made(self):
        seed_heroes(self.db)
        with self.db:
            self.db.execute("INSERT INTO attrs VALUES ('Q-1', ?)", (json.dumps(attr("Q-1", name="Odd key")),))
            self.db.execute("INSERT INTO heroes VALUES (9, ?)", (json.dumps(profile(9, 1, title=tx("T9"), desc=tx(""))),))
        urls = {d[1] for d in self.docs("stat")} | {d[1] for d in self.docs("hero")}
        self.assertIn("/stats", urls)  # no anchor for a key that is not [A-Za-z0-9_]+
        self.assertEqual({d[3] for d in self.docs("hero") if d[1] == "/hero/9"}, {"T9"})


class Query(Base):
    def setUp(self):
        super().setUp()
        with self.db:
            for row in (("hero", "/hero/1", "Zephyr", "Harnesses the energy of storms"),
                        ("hero", "/hero/2", "Mender", "Heals allies with calm energy and light"),
                        ("glossary", "/glossary#k-A", "A", "Pure light shines"),
                        ("hero", "/hero/3", "Titleonly", ""),
                        ("stage", "/stage/1", "Stage 1", "regular energy light")):
                self.db.execute("INSERT INTO search (kind, url, title, body) VALUES (?, ?, ?, ?)", row)
            store.set_meta(self.db, search_version=search.SEARCH_VERSION)

    def urls(self, q, **kw):
        return [r[1] for r in search.find(self.db, q, **kw)["rows"]]

    def test_empty_or_blank_query_does_no_search(self):
        for q in ("", "   ", "\t\n", None, "- ! ?", '"'):
            got = search.find(self.db, q)
            self.assertEqual((got["state"], got["rows"], got["counts"]), ("empty", [], {}), q)

    def test_hostile_queries_never_raise(self):
        for q in ('"', "AND", "a AND", "(", "body:", "NEAR(", "*", "it's", "-", "x" * 5000, "\u4e2d\u6587" * 40,
                  'a"b', "title : x", "^x", "x OR y", "NOT", "{x}", "a\x00b", "\x02\x03"):
            got = search.find(self.db, q)
            self.assertIn(got["state"], ("ok", "empty"), q)
            self.assertIsInstance(got["rows"], list)

    def test_a_prefix_matches_and_two_terms_need_both(self):
        self.assertEqual(set(self.urls("ener")), {"/hero/1", "/hero/2", "/stage/1"})
        self.assertEqual(set(self.urls("energy light")), {"/hero/2", "/stage/1"})
        self.assertEqual(self.urls("energy zzzz"), [])
        self.assertEqual(search.find(self.db, "energy")["counts"], {"hero": 2, "stage": 1})

    def test_the_title_weighs_more_than_the_body(self):
        with self.db:
            self.db.execute("INSERT INTO search (kind, url, title, body) VALUES ('hero', '/hero/9', 'Energy', 'x')")
        self.assertEqual(self.urls("energy")[0], "/hero/9")

    def test_a_title_only_match_still_returns_a_snippet(self):
        got = search.find(self.db, "titleonly")
        self.assertEqual(got["rows"], [("hero", "/hero/3", "Titleonly", "Titleonly")])
        row = search.find(self.db, "storms")["rows"][0]
        self.assertIn("\x02storms\x03", row[3])
        self.assertIn("Harnesses", search.find(self.db, "zephyr")["rows"][0][3])  # no hit in the body: its start

    def test_an_unknown_kind_means_all_and_a_known_kind_filters_and_pages(self):
        self.assertEqual(search.find(self.db, "energy", kind="nope")["total"], 3)
        got = search.find(self.db, "energy", kind="hero")
        self.assertEqual((got["total"], {r[0] for r in got["rows"]}), (2, {"hero"}))
        self.assertEqual(len(search.find(self.db, "energy", per=2)["rows"]), 2)
        self.assertEqual(len(search.find(self.db, "energy", per=2, page=2)["rows"]), 1)
        self.assertEqual(search.find(self.db, "energy", per=2, page=9)["rows"], [])

    def test_terms_are_cut_and_the_notes_say_so(self):
        match, terms, notes = search.parse_query(" ".join(f"w{i}" for i in range(12)))
        self.assertEqual((len(terms), match.count('"*'), len(notes)), (8, 8, 1))
        match, terms, notes = search.parse_query("a" * 300)
        self.assertEqual((len(terms[0]), len(notes)), (200, 1))
        self.assertEqual(search.parse_query('say "hi" ! -')[0], '"say"* """hi"""*')

    def test_a_sqlite_error_gives_an_error_result(self):
        class Boom:
            def execute(self, sql, *a):
                if "sqlite_master" in sql or "FROM meta" in sql:
                    return self_db.execute(sql, *a)
                raise sqlite3.OperationalError("fts5: syntax error near x")
        self_db = self.db
        got = search.find(Boom(), "energy")
        self.assertEqual(got["state"], "error")
        self.assertIn("OperationalError", got["message"])
        self.assertEqual((got["rows"], got["counts"]), ([], {}))

    def test_no_index_gives_not_built_on_every_older_file_and_a_new_one(self):
        self.assertEqual(search.find(sqlite3.connect(":memory:"), "x")["state"], "not_built")
        for version in (5, 6):
            with tempfile.TemporaryDirectory() as d:
                db = store.open_store(d)
                with db:
                    db.execute("DROP TABLE search")
                    if version == 5:
                        db.execute("DROP TABLE account")
                    db.execute(f"PRAGMA user_version={version}")
                self.assertEqual(search.find(db, "x")["state"], "not_built", version)
                db.close()
        with tempfile.TemporaryDirectory() as d:  # a version 7 file whose index was never built
            db = store.open_store(d)
            self.assertEqual(search.find(db, "x")["state"], "not_built")
            db.close()


class Pages(Base):
    def setUp(self):
        super().setUp()
        with self.db:
            for i in range(7):
                self.db.execute("INSERT INTO search (kind, url, title, body) VALUES ('hero', ?, ?, ?)",
                                (f"/hero/{i}", f"Hero {i}", f"Wields the energy of storm {i}"))
            for i in range(120):
                self.db.execute("INSERT INTO search (kind, url, title, body) VALUES ('dialogue', ?, ?, ?)",
                                (f"/lore/plot/{i}", f"Plot {i}", f"Sp: a line of energy {i}"))
            for row in (("dialogue", "/lore/plot/5?g=f", "Plot 5", "Sp: she says zork"),
                        ("skill", "/hero/1?text=mn", "Hero 1 (skills)", "A <b> & c zork"),
                        ("stage", "/stage/1", "Stage 1", "plain")):
                self.db.execute("INSERT INTO search (kind, url, title, body) VALUES (?, ?, ?, ?)", row)
            store.set_meta(self.db, search_version=search.SEARCH_VERSION, search_source=search.source(self.db))

    def get(self, q=None, **kw):
        query = {k: [str(v)] for k, v in kw.items()}
        if q is not None:
            query["q"] = [q]
        status, _, body = server.route(self.app, "/search", query)
        return status, body.decode()

    def props(self, q, **kw):
        return search_pages.search_doc(self.app, {"q": [q]} | {k: [str(v)] for k, v in kw.items()})["props"]

    def test_without_q_only_the_form(self):
        got = self.props("")
        self.assertEqual((got["says"], got["kinds"], got["groups"], got["rows"], got["pager"]), (None, [], [], [], None))
        status, body = self.get()
        self.assertEqual(status, 200)
        self.assertIn('<input type="search" maxLength="200" name="q" value=""/>', body)
        self.assertNotIn("<mark>", body)
        self.assertEqual(self.get("   ")[0], 200)

    def test_all_kinds_show_counts_the_top_five_and_a_link_to_the_kind(self):
        got = self.props("energy")
        self.assertEqual(got["says"], "127 results for energy.")
        self.assertEqual([(k["label"], k["count"], k["on"], k["href"]) for k in got["kinds"]], [
            ("All kinds", "127", True, "/search?q=energy"), ("Heroes", "7", False, "/search?q=energy&kind=hero"),
            ("Dialogue", "120", False, "/search?q=energy&kind=dialogue")])  # the table's order
        self.assertEqual([(g["name"], g["count"], len(g["rows"]), g["href"]) for g in got["groups"]], [
            ("Heroes", "7", 5, "/search?q=energy&kind=hero"), ("Dialogue", "120", 5, "/search?q=energy&kind=dialogue")])
        self.assertIn({"text": "energy", "mark": True}, got["groups"][0]["rows"][0]["text"])
        self.assertIn("<mark>energy</mark>", self.get("energy")[1])
        self.assertIsNone(self.props("zork")["groups"][0]["href"])  # every hit is already shown

    def test_a_kind_view_pages_fifty_at_a_time(self):
        got = self.props("energy", kind="dialogue")
        self.assertEqual((got["says"], len(got["rows"]), got["pager"]["page"], got["pager"]["last"]), ("120 results in Dialogue for energy.", 50, 1, 3))
        self.assertEqual(got["pager"]["next"], "/search?q=energy&kind=dialogue&page=2")
        self.assertEqual(len(self.props("energy", kind="dialogue", page=3)["rows"]), 20)
        self.assertIn("page 2", search_pages.search_doc(self.app, {"q": ["energy"], "kind": ["dialogue"], "page": ["2"]})["title"])

    def test_one_result_is_singular(self):
        self.assertEqual(self.props("plain")["says"], "1 result for plain.")

    def test_no_results_says_so_with_200(self):
        got = self.props("qqqqzzzz")
        self.assertEqual((got["says"], got["kinds"]), ("No results for qqqqzzzz.", []))
        self.assertEqual(self.get("qqqqzzzz")[0], 200)
        self.assertEqual(self.get("- !")[0], 200)

    def test_an_empty_kind_says_how_many_hits_the_others_have(self):
        got = self.props("energy", kind="stat")
        self.assertEqual(got["says"], "No result in Attributes for energy. 127 results in other kinds.")
        self.assertEqual([(k["label"], k["count"], k["on"]) for k in got["kinds"]],
                         [("All kinds", "127", False), ("Heroes", "7", False), ("Attributes", "0", True), ("Dialogue", "120", False)])

    def test_a_page_past_the_end_or_zero_or_not_a_number_is_404(self):
        for kw in (dict(kind="dialogue", page=4), dict(page=0), dict(page="x"), dict(page=2), dict(page=-1),
                   dict(kind="hero", page=2), dict(page=99999999999)):
            self.assertEqual(self.get("energy", **kw)[0], 404, kw)
        self.assertEqual(self.get("qqqqzzzz", page=2)[0], 404)
        self.assertEqual(self.get(None, page="x")[0], 404)
        self.assertEqual(self.get("energy", kind="nope")[0], 200)  # an unknown kind means all kinds

    def test_the_query_is_echoed_escaped(self):
        status, body = self.get("<script>alert(1)</script>")
        self.assertEqual(status, 200)
        self.assertNotIn("<script>", body)
        self.assertIn("&lt;script&gt;", body)
        status, body = self.get('"><b>x')
        self.assertNotIn("<b>x", body)

    def test_a_body_with_markup_characters_is_escaped_in_the_snippet(self):
        status, body = self.get("zork", kind="skill")
        self.assertIn("A &lt;b&gt; &amp; c <mark>zork</mark>", body)
        self.assertNotIn("<b> &", body)

    def test_variant_results_are_labelled(self):
        _, body = self.get("zork")
        self.assertIn('/lore/plot/5?g=f">Plot 5</a><span class="muted"> (female text)</span>', body)
        self.assertIn('(text outside the season)', body)
        self.assertNotIn("(female text)", self.get("plain")[1])

    def test_no_index_names_the_build_on_a_new_file_and_on_version_5_and_6_files(self):
        def check(db):
            app = SimpleNamespace(db=db, banners=[], site=None)
            status, _, body = server.route(app, "/search", {"q": ["x"]})
            self.assertEqual(status, 200)
            self.assertIn("tools.web build --part search", body.decode())
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)  # version 7, never built
            check(db)
            db.close()
        for version, upgrade in ((5, False), (6, True)):
            with tempfile.TemporaryDirectory() as d:
                db = store.open_store(d, upgrade=upgrade)  # the opener of serve and check, a version-5 file
                if version == 6:
                    with db:
                        db.execute("DROP TABLE search")
                        db.execute("PRAGMA user_version=6")
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], version)
                check(db)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], version)
                db.close()
        db = store.open_store(self.tmp.name, create=False, upgrade=False)  # the real opener of serve, on a file at 7
        db.close()

    def test_an_index_older_than_the_cache_gets_a_banner(self):
        self.assertNotIn("since the search was built", self.get("energy")[1])
        with self.db:
            self.db.execute("INSERT INTO stages VALUES (1, 7, 3, 1, 'k', 's', 't', 1, 4, 5)")
        status, body = self.get("energy")
        self.assertEqual(status, 200)
        self.assertIn("since the search was built", body)
        self.assertIn("since the search was built", self.get("qqqqzzzz")[1])

    def test_every_page_has_the_search_box_in_the_nav(self):
        nav = self.get("x")[1].split("</nav>")[0]
        form = re.search('<form class="search"[^>]*>', nav)[0]
        self.assertIn('action="/search"', form)
        self.assertIn('method="get"', form)
        self.assertIn('name="q"', nav)

    @pytest.mark.usefixtures("can_draw")
    def test_the_search_page_never_loads_lupa_or_the_host(self):
        code = (
            "import sys, tempfile\nfrom types import SimpleNamespace\n"
            "from gamelab.web import server, store, search\n"
            "d = tempfile.mkdtemp(); db = store.open_store(d)\n"
            "db.execute(\"INSERT INTO search (kind, url, title, body) VALUES ('hero', '/hero/1', 'T', 'energy')\")\n"
            "store.set_meta(db, search_version=search.SEARCH_VERSION, search_source=search.source(db)); db.commit()\n"
            "app = SimpleNamespace(db=db, banners=[], site=None)\n"
            "print(server.route(app, '/search', {'q': ['energy']})[0], server.route(app, '/search', {'q': ['energy'], 'kind': ['hero']})[0])\n"
            "print('lupa' in sys.modules, 'gamelab.sim.host' in sys.modules)\n")
        import os
        import subprocess
        import sys
        from gamelab.paths import REPO_ROOT
        env = dict(os.environ, GAMELAB_WORK_DIR=self.tmp.name)
        p = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-1500:])
        self.assertEqual(p.stdout.split("\n")[:2], ["200 200", "False False"])


class Served(unittest.TestCase):
    def test_get_and_head_over_http_and_the_route_runs_under_the_lock(self):
        import http.client
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            db = store.open_store(tmp, check_same_thread=False)
            with db:
                db.execute("INSERT INTO search (kind, url, title, body) VALUES ('hero', '/hero/1', 'T', 'energy storm')")
                store.set_meta(db, search_version=search.SEARCH_VERSION, search_source=search.source(db), pack_hash="p", engine_digest="e")
            app = server.App(db, SimpleNamespace(pack="p", engine="e"), tmp)
            srv = server.make_server(app, 0)
            th = threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True)
            th.start()
            try:
                for method in ("GET", "HEAD"):
                    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                    c.putrequest(method, "/search?q=ener", skip_host=True)
                    c.putheader("Host", f"127.0.0.1:{srv.server_port}")
                    c.endheaders()
                    r = c.getresponse()
                    body = r.read()
                    self.assertEqual(r.status, 200, method)
                    self.assertEqual(bool(body), method == "GET")
                    self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
                    c.close()
                out = {}

                def get():
                    try:
                        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                        c.putrequest("GET", "/search?q=ener", skip_host=True)
                        c.putheader("Host", f"127.0.0.1:{srv.server_port}")
                        c.endheaders()
                        r = c.getresponse()
                        out["status"], out["body"] = r.status, r.read()
                        c.close()
                    except BaseException as e:  # reported by the test below
                        out["error"] = e
                t = threading.Thread(target=get, daemon=True)
                with app.lock:  # a request waits while the lock is held: the query shares the connection under it
                    t.start()
                    t.join(0.5)
                    alive = t.is_alive()
                try:
                    t.join(10)
                finally:
                    self.assertTrue(alive, "the reply came before the lock was released")
                self.assertFalse(t.is_alive())
                self.assertNotIn("error", out, out.get("error"))
                self.assertEqual(out["status"], 200)
                self.assertTrue(out["body"])
            finally:
                srv.shutdown()
                srv.server_close()
                th.join()
                with app.lock:
                    db.close()

    def test_close_cache_waits_for_the_lock_and_a_late_request_answers_500(self):
        import http.client
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            db = store.open_store(tmp, check_same_thread=False)
            with db:
                db.execute("INSERT INTO search (kind, url, title, body) VALUES ('hero', '/hero/1', 'T', 'energy storm')")
                store.set_meta(db, search_version=search.SEARCH_VERSION, search_source=search.source(db), pack_hash="p", engine_digest="e")
            app = server.App(db, SimpleNamespace(pack="p", engine="e"), tmp)
            srv = server.make_server(app, 0)
            th = threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True)
            th.start()
            try:
                t = threading.Thread(target=server.close_cache, args=(app, db), daemon=True)
                with app.lock:
                    t.start()
                    t.join(0.3)
                    alive = t.is_alive()
                t.join(10)
                self.assertTrue(alive, "close_cache did not wait for the lock")
                self.assertFalse(t.is_alive())
                for path in ("/heroes", "/search?q=ener"):
                    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                    c.putrequest("GET", path, skip_host=True)
                    c.putheader("Host", f"127.0.0.1:{srv.server_port}")
                    c.endheaders()
                    r = c.getresponse()
                    body = r.read()
                    c.close()
                    if path == "/heroes":
                        self.assertEqual((r.status, b"(ProgrammingError)" in body), (500, True))
                    else:  # `/search` answers its own page; only a reply is pinned
                        self.assertTrue(r.status)
                server.close_cache(app, db)  # a second close does not raise
            finally:
                srv.shutdown()
                srv.server_close()
                th.join()


class BuildCli(unittest.TestCase):
    """`tools.web build --part search` and the index step that ends every other build, on hand-made files."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def make(self, version, name="web"):
        d = self.root / name
        d.mkdir()
        raw = sqlite3.connect(str(d / "site.db"))
        raw.executescript(store.SCHEMA + store.HERO_SCHEMA + store.SKILLS_SCHEMA + store.SYNERGY_SCHEMA + store.LORE_SCHEMA)
        if version >= 6:
            raw.executescript(store.ACCOUNT_SCHEMA)
        if version >= 7:
            raw.executescript(store.SEARCH_SCHEMA)
        raw.execute("INSERT INTO heroes VALUES (1, ?)", (json.dumps(profile(1, 1)),))
        raw.execute("INSERT INTO meta VALUES ('pack_hash', 'P')")
        raw.execute("INSERT INTO meta VALUES ('engine_digest', 'E')")
        raw.execute(f"PRAGMA user_version={version}")
        raw.commit()
        raw.close()
        return d

    @staticmethod
    def dump(d):
        raw = sqlite3.connect(str(d / "site.db"))
        try:
            return raw.execute("PRAGMA user_version").fetchone()[0], list(raw.iterdump())
        finally:
            raw.close()

    def main(self, d, *argv, stubs=None, pack="P"):
        out, err = io.StringIO(), io.StringIO()
        stub = lambda a, db, w: 0  # noqa: E731
        patches = [mock.patch("tools.lineup.pack_hash", return_value=pack), mock.patch("tools.history.engine_digest", return_value="E"),
                   mock.patch.object(web, "_synergy_store", return_value=Path("x")),
                   mock.patch("gamelab.names.load_table", return_value=object())]
        for name in ("_stages_part", "_heroes_part", "_skills_part", "_synergy_part", "_lore_part"):
            patches.append(mock.patch.object(web, name, (stubs or {}).get(name, stub)))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = web.main(["build", "--dir", str(d), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_stage_limit_and_hero_with_the_search_part_exit_2_and_change_nothing_from_version_5_and_6(self):
        for version in (5, 6):
            for i, opt in enumerate((["--stage", "1"], ["--limit", "1"], ["--hero", "1"], ["--rebuild", "--stage", "1"])):
                d = self.make(version, f"v{version}-{i}")
                before = self.dump(d)
                code, out, err = self.main(d, "--part", "search", *opt)
                self.assertEqual(code, 2, (version, opt))
                self.assertIn("takes no --stage, --limit or --hero", err)
                self.assertEqual(self.dump(d), before, (version, opt))

    def test_the_search_part_upgrades_an_older_file_to_7_and_builds_the_index(self):
        for version in (5, 6):
            d = self.make(version, f"v{version}")
            code, out, err = self.main(d, "--part", "search")
            self.assertEqual((code, err), (0, ""))
            self.assertRegex(out, r"^search: 1 docs in \d+\.\d s\n$")
            self.assertEqual(self.dump(d)[0], 7)
            raw = sqlite3.connect(str(d / "site.db"))
            self.assertEqual(raw.execute("SELECT kind, url FROM search").fetchall(), [("hero", "/hero/1")])
            raw.close()

    def test_a_search_part_build_needs_no_pack_and_takes_a_cache_of_another_pack(self):
        d = self.make(7)
        with mock.patch("tools.lineup.pack_hash", return_value="OTHER"):
            self.assertEqual(self.main(d, "--part", "search")[0], 0)

    def test_rebuild_of_the_search_part_clears_nothing_before_the_new_rows_are_made(self):
        d = self.make(7)
        self.assertEqual(self.main(d, "--part", "search")[0], 0)
        before = self.dump(d)
        with mock.patch.object(search, "build_index", side_effect=RuntimeError("boom")):
            code, out, err = self.main(d, "--part", "search", "--rebuild")
        self.assertEqual(code, 1)
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("the old index (1 docs) stays", err)
        self.assertEqual(self.dump(d), before)

    def test_a_failed_index_step_keeps_what_the_build_stored_and_the_old_index(self):
        d = self.make(7)
        self.assertEqual(self.main(d, "--part", "search")[0], 0)

        def stages(a, db, w):
            with db:
                db.execute("INSERT INTO stages VALUES (30, 1, 1, 1, 'k', 's', 't', 3000, 9, 9)")
            return 0
        with mock.patch.object(search, "build_index", side_effect=search.SearchError("2 of 9 hold CJK", cjk=2)):
            code, out, err = self.main(d, "--part", "stages", stubs={"_stages_part": stages})
        self.assertEqual(code, 1)
        raw = sqlite3.connect(str(d / "site.db"))
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM stages").fetchone()[0], 1)
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM search").fetchone()[0], 1)
        raw.close()
        self.assertNotIn("search:", out)

    def test_every_other_build_that_ends_with_0_or_1_prints_the_search_line_and_a_usage_error_does_not(self):
        d = self.make(7)
        for part, ret, want_line in (("stages", 0, True), ("heroes", 1, True), ("stages", 2, False)):
            code, out, err = self.main(d, "--part", part, stubs={f"_{part}_part": lambda a, db, w, r=ret: r})
            self.assertEqual(code, max(ret, 0), part)
            self.assertEqual("search: " in out, want_line, (part, ret))

    def test_the_all_part_builds_the_search_index_last(self):
        d = self.make(7)
        order = []
        stubs = {n: (lambda a, db, w, n=n: order.append(n) or 0)
                 for n in ("_stages_part", "_heroes_part", "_skills_part", "_synergy_part", "_lore_part")}
        real = search.build_index

        def spy(db, now=None):
            order.append("search")
            return real(db, now)
        with mock.patch.object(search, "build_index", spy):
            code, out, err = self.main(d, "--part", "all", stubs=stubs)
        self.assertEqual(code, 0)
        self.assertEqual(order, ["_stages_part", "_heroes_part", "_skills_part", "_synergy_part", "_lore_part", "search"])

    def test_the_account_command_does_not_make_the_index_stale(self):
        from gamelab.web import account
        d = self.make(7)
        self.assertEqual(self.main(d, "--part", "search")[0], 0)
        db = store.open_store(d)
        source = search.source(db)
        self.assertFalse(search_pages.stale(db))
        with db:
            db.execute("INSERT INTO account VALUES (1, '{}')")
            store.set_meta(db, **account.meta_of(4, True, 1, 2, "h", "P", "E"))
        self.assertEqual(search.source(db), source)
        self.assertFalse(search_pages.stale(db))
        db.close()


class ReviewFixes(Base):
    """One test for each repaired fault of the build part and the check line (WEB-5)."""

    def test_3_no_fts5_is_exit_2_with_the_file_unchanged_for_build_and_account(self):
        bad = "CREATE VIRTUAL TABLE search USING no_such_module_fts(kind, url, title, body);"
        helper = BuildCli()
        helper.setUp()
        self.addCleanup(helper.tmp.cleanup)
        for version in (5, 6):
            d = helper.make(version, f"v{version}")
            before = helper.dump(d)
            with mock.patch.object(store, "SEARCH_SCHEMA", bad):
                code, out, err = helper.main(d, "--part", "search")
            self.assertEqual(code, 2, version)
            self.assertTrue(err.startswith("web: ") and "FTS5" in err and "Traceback" not in err, err)
            self.assertEqual(helper.dump(d), before)
            # `account`: found out before anything is measured (the measuring part is never reached)
            err = io.StringIO()
            called = []
            with mock.patch.object(store, "FTS5_PROBE", "CREATE VIRTUAL TABLE temp._fts5_probe USING no_such_module_fts(x)"), \
                    mock.patch.object(web, "_account", lambda *a: called.append(1) or 0), contextlib.redirect_stderr(err):
                code = web.main(["account", "none.bin", "--dir", str(d)])
            self.assertEqual((code, called), (2, []), version)
            self.assertIn("FTS5", err.getvalue())
            self.assertEqual(helper.dump(d), before)
        d = helper.make(7, "v7")  # a file already at 7 needs no upgrade: the probe is not asked
        with mock.patch.object(store, "FTS5_PROBE", "CREATE VIRTUAL TABLE temp._fts5_probe USING no_such_module_fts(x)"), \
                mock.patch.object(web, "_account", lambda *a: 0):
            self.assertEqual(web.main(["account", "none.bin", "--dir", str(d)]), 0)

    def test_4_the_failure_message_says_what_is_true_when_a_rebuild_emptied_the_index(self):
        helper = BuildCli()
        helper.setUp()
        self.addCleanup(helper.tmp.cleanup)
        d = helper.make(7)
        self.assertEqual(helper.main(d, "--part", "search")[0], 0)
        with mock.patch.object(search, "build_index", side_effect=RuntimeError("boom")):
            code, out, err = helper.main(d, "--rebuild", pack="NEW")  # another pack: every part is cleared first, the index too
        self.assertEqual(code, 1)
        self.assertIn("there is no index now", err)
        self.assertNotIn("the old index", err)
        self.assertIn("build --part search", err)
        raw = sqlite3.connect(str(d / "site.db"))
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM search").fetchone()[0], 0)
        raw.close()

    def test_5_repeated_terms_are_dropped_in_any_case(self):
        self.assertEqual(search.parse_query("a a a a a a a a")[:2], ('"a"*', ["a"]))
        self.assertEqual(search.parse_query("Ener ener ENER light Light")[1], ["Ener", "light"])
        match, terms, notes = search.parse_query("t a s i w h o m t a")
        self.assertEqual((len(terms), notes), (8, []))
        match, terms, notes = search.parse_query("a a a b c d e f g h i")
        self.assertEqual(terms, list("abcdefgh"))  # the first 8 of the distinct ones
        self.assertEqual(len(notes), 1)

    def test_6_inner_punctuation_makes_a_phrase_and_a_word_keeps_its_prefix(self):
        with self.db:
            for row in (("hero", "/hero/1", "Entry one", "Valen: Safe in the keep"), ("hero", "/hero/2", "Entry two", "Valen's blade is bright"),
                        ("hero", "/hero/3", "Entry three", "It's here"), ("hero", "/hero/4", "Entry four", "It sat. S is a letter")):
                self.db.execute("INSERT INTO search (kind, url, title, body) VALUES (?, ?, ?, ?)", row)
            store.set_meta(self.db, search_version=search.SEARCH_VERSION)
        urls = lambda q: sorted(r[1] for r in search.find(self.db, q)["rows"])  # noqa: E731
        self.assertEqual(search.parse_query("valen's")[0], '"valen\'s"')
        self.assertEqual(urls("valen's"), ["/hero/2"])  # not "Valen: Safe"
        self.assertEqual(urls("it's"), ["/hero/3"])
        self.assertEqual(urls("val"), ["/hero/1", "/hero/2"])  # an ordinary word is still a prefix
        self.assertEqual(search.parse_query('"hi"')[0], '"""hi"""*')
        self.assertEqual(search.parse_query("a-b c.")[0], '"a-b" "c."*')
        for q in ("'s", "valen's's", "a''b", "x-"):
            self.assertIn(search.find(self.db, q)["state"], ("ok", "empty"))

    def test_7_a_shown_name_with_no_body_is_indexed_and_the_archive_zones_are(self):
        d = lore_data()
        d["chapters"].append({"id": 2, "name": t("Lonelychapter"), "order": t("o"), "text": t(""), "tip": t("")})
        d["lines"].append({"id": 29001, "chapter": 2, "type": 2, "name": t("Lonelyline"), "steps": []})
        d["lines"].append({"id": 29002, "chapter": 2, "type": 2, "name": t("hidden name", status="miss"), "steps": []})
        d["archive"]["groups"].append({"key": "Z", "order": 2, "zone": 4, "name": t("Grp2"), "zone_name": t("Second zone", "Second zone she")})
        build.build_lore(self.db, d, {}, {"pack_hash": "p"})
        self.db.commit()
        by = {x[1]: x for x in self.docs()}
        self.assertNotIn("/lore/line/29001", by)  # nothing to read in it: no page of the site links to it
        self.assertEqual(by["/lore/chapter/2"][2:], ("Lonelychapter", ""))
        self.assertNotIn("/lore/line/29002", by)  # a name that is not shown and no body: nothing to find
        self.assertEqual(by["/lore/archive"][2:], ("Archive zones", "Zone\nSecond zone"))
        self.assertEqual(by["/lore/archive?g=f"][3], "Second zone she")

    def test_8_a_stored_version_other_than_the_codes_gives_the_banner(self):
        with self.db:
            self.db.execute("INSERT INTO search (kind, url, title, body) VALUES ('hero', '/hero/1', 'T', 'energy')")
            store.set_meta(self.db, search_version=search.SEARCH_VERSION, search_source=search.source(self.db))
        self.assertIsNone(search.stale_why(self.db))
        self.assertNotIn("another version", server.route(self.app, "/search", {"q": ["energy"]})[2].decode())
        with self.db:
            store.set_meta(self.db, search_version=search.SEARCH_VERSION + 1)
        self.assertEqual(search.stale_why(self.db), "version")
        status, _, body = server.route(self.app, "/search", {"q": ["energy"]})
        self.assertEqual(status, 200)
        self.assertIn("built by another version of the site", body.decode())


if __name__ == "__main__":
    unittest.main()
