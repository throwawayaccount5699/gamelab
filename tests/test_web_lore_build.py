"""The version-5 store and the lore build part (WEB-4 step 6) on invented rows and fakes: no engine, no game data."""
import contextlib
import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from gamelab.paths import REPO_ROOT
from gamelab.web import build, lore, store
from tests.test_web_heroes_build import V1
from tools import web

OTHER = ("stages", "enemies", "heroes", "hero_stats", "attrs", "hero_skills", "glossary", "names", "coverage",
         "replays", "meta", "synergy")


def digest(db, table):
    h = hashlib.sha256()
    for row in db.execute(f"SELECT * FROM {table} ORDER BY 1, 2"):
        h.update(repr(row).encode())
    return h.hexdigest()


def t(en, f=None, status="en"):
    out = {"en": en, "status": status, "sm": status, "sf": status}
    if f is not None:
        out["f"] = f
    return out


def data(tag="a"):
    """A `lore.read_all` result of the shape the readers return, with invented text."""
    return {
        "chapters": [{"id": 1, "name": t("C" + tag), "order": t("o"), "text": t("x"), "tip": t("")}],
        "lines": [
            {"id": 10001, "chapter": 1, "type": 2, "name": t("L1"),
             "steps": [{"task": 1, "step": 1, "story": t("s1"), "detail": t("d1"),
                        "plots": [{"id": 500, "kind": "k", "des": t("pd"), "outline": {"en": "ol", "status": "en"}}]}]},
            {"id": 10002, "chapter": 1, "type": 2, "name": t("L2"),
             "steps": [{"task": 1, "step": 1, "story": t(""), "detail": t(""),
                        "plots": [{"id": 500, "kind": "k", "des": t("pd"), "outline": {"en": "", "status": "empty"}},
                                  {"id": 600, "kind": "j", "des": t("p6"), "outline": {"en": "", "status": "empty"}}]}]},
        ],
        "dialogue": [
            {"id": 50002, "plot": 500, "n": 2, "speaker": t("Sp"), "text": t("m", "f"), "gendered": True, "choice": 7,
             "dgender": False, "plain": "miss"},
            {"id": 50001, "plot": 500, "n": 1, "speaker": t("Sp"), "text": t("hi"), "gendered": False, "choice": 0,
             "dgender": False, "plain": "en"},
            {"id": 70001, "plot": 700, "n": 1, "speaker": t("Sp"), "text": t("lone"), "gendered": False, "choice": 0,
             "dgender": False, "plain": "en"},
        ],
        "choices": [
            {"choice": 7, "i": 1, "text": t("yes"), "empty": False, "statements": [3], "last": 0, "next": 0},
            {"choice": 8, "i": 1, "text": t("no"), "empty": False, "statements": [], "last": 0, "next": 0},
        ],
        "plots": {500: {"skip": t("sk"), "kind": "k", "mode": "M", "file": "F"}},
        "heroes": {1: [{"id": 1, "default": True, "trust": 0, "story": t("hs")},
                       {"id": 2, "default": False, "trust": 30, "story": t("hs2")}], 2: []},
        "long_story": {},
        "archive": {
            "groups": [{"key": "G", "order": 1, "zone": 3, "name": t("Grp"), "zone_name": t("Zone")}],
            "texts": [{"id": 90, "type": "G", "order": 1, "has_rows": True,
                       "pages": [{"order": 1, "title": t("T"), "content": t("body <link=Kk>l</link>")}]}],
            "items": [{"id": 91, "type": "G", "has_row": False, "content": None}],
            "cases": [{"id": 92, "name": t("Cn"), "text": t("ct")}],
            "td_ids": 1, "td_outside": 0},
    }


def unlisted():
    """A `lore.read_unlisted` result with invented rows: plot 500 also has indexed rows (`data()`), 800 and 900 do not."""
    def row(pid, n, text, choice=0, stem="F_1"):
        return {"id": pid * 100 + n, "plot": pid, "n": n, "speaker": t("Us"), "text": text, "gendered": False,
                "choice": choice, "dgender": False, "plain": "en", "file": stem}
    return {"files": [{"stem": "F_1", "rows": 4, "options": 3, "choices": 2, "season": 209}], "pack_season": 208,
            "rows": [row(500, 50, t("late")), row(800, 1, t("he", "she")), row(800, 2, t("gone", status="miss"), 31),
                     row(900, 1, t("5", status="plain"))],
            "choices": [{"choice": 31, "i": 1, "text": t("opt"), "empty": False, "statements": [], "last": 0, "next": 0}],
            "choices_missing": 0, "choices_unused": 1}


def data_unlisted(tag="a"):
    return {**data(tag), "unlisted": unlisted()}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def n(self, db, table):
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class Rows(Base):
    def test_rows_of_every_kind_and_no_source_strings(self):
        docs, plots, unused = build.lore_rows(data())
        kinds = sorted({d[0] for d in docs})
        self.assertEqual(kinds, ["case", "chapter", "group", "hero", "item", "line", "text"])
        self.assertEqual(unused, 1)  # choice 8 is named by no row
        self.assertEqual([p[0] for p in plots], [500, 600, 700])
        self.assertEqual({p[0]: p[1] for p in plots}, {500: 1, 600: 1, 700: None})
        self.assertEqual({p[0]: p[2] for p in plots}, {500: "k", 600: "", 700: ""})
        blob = " ".join(d[4] for d in docs) + " ".join(p[3] for p in plots)
        for key in ('"sm"', '"sf"'):
            self.assertNotIn(key, blob)

    def test_no_stored_string_holds_chinese_not_even_for_a_miss(self):
        d = data()
        d["chapters"][0]["name"] = {"en": "中文名", "status": "miss", "f": "中", "sm": "miss", "sf": "miss"}
        d["lines"][0]["steps"][0]["story"] = {"en": "占位", "status": "placeholder"}
        d["archive"]["cases"][0]["text"] = {"en": "未译 <key:x>", "status": "miss"}
        d["dialogue"][0]["text"] = {"en": "话", "status": "miss", "f": "她"}
        d["plots"][500]["skip"] = {"en": "略", "status": "miss"}
        d["lines"][0]["steps"][0]["plots"][0]["outline"] = {"en": "纲", "status": "miss"}
        docs, plots, _ = build.lore_rows(d)

        def strings(v):
            if isinstance(v, str):
                yield v
            elif isinstance(v, dict):
                for k, x in v.items():
                    yield k
                    yield from strings(x)
            elif isinstance(v, list):
                for x in v:
                    yield from strings(x)
        found = [s for row in docs for s in strings(json.loads(row[4]))] + \
                [s for row in plots for s in strings(json.loads(row[3]))]
        self.assertTrue(found)
        from gamelab.names import CJK
        self.assertEqual([s for s in found if CJK.search(s)], [])
        name = json.loads(next(r for r in docs if r[0] == "chapter")[4])["name"]
        self.assertEqual(name, {"en": "", "status": "miss"})  # the status stays, the text does not
        story = json.loads(next(r for r in docs if r[0] == "line")[4])["steps"][0]["story"]
        self.assertEqual(story, {"en": "", "status": "placeholder"})

    def test_plot_lines_are_ordered_by_id_and_carry_their_choices(self):
        _, plots, _ = build.lore_rows(data())
        doc = json.loads(plots[0][3])
        self.assertEqual([r["n"] for r in doc["lines"]], [1, 2])
        self.assertEqual(doc["lines"][1]["text"], {"en": "m", "f": "f", "status": "en"})
        self.assertEqual(list(doc["choices"]), ["7"])
        self.assertEqual(doc["skip"]["en"], "sk")
        lone = json.loads(plots[2][3])
        self.assertEqual((lone["skip"], lone["mode"]), (None, None))

    def test_plot_used_by_two_steps_has_one_row_and_the_first_chapter(self):
        d = data()
        d["lines"].append({"id": 20001, "chapter": 2, "type": 2, "name": t("L3"),
                           "steps": [{"task": 1, "step": 1, "story": t(""), "detail": t(""),
                                      "plots": [{"id": 500, "kind": "k", "des": t("pd"),
                                                 "outline": {"en": "", "status": "empty"}}]}]})
        _, plots, _ = build.lore_rows(d)
        self.assertEqual([p[0] for p in plots].count(500), 1)
        self.assertEqual(dict((p[0], p[1]) for p in plots)[500], 1)

    def test_link_keys(self):
        self.assertEqual(build.lore_link_keys(data()), ["Kk"])

    def test_unlisted_rows_one_per_plot_and_one_summary(self):
        docs, plots, _ = build.lore_rows(data_unlisted())
        un = [d for d in docs if d[0] == "unlisted"]
        self.assertEqual([(d[1], d[2]) for d in un], [("500", "F_1"), ("800", "F_1"), ("900", "F_1")])
        doc = json.loads(un[1][4])
        self.assertEqual([r["n"] for r in doc["lines"]], [1, 2])
        self.assertEqual(list(doc["choices"]), ["31"])
        self.assertEqual(doc["lines"][0]["text"], {"en": "he", "f": "she", "status": "en"})
        self.assertEqual(doc["lines"][1]["text"], {"en": "", "status": "miss"})  # a miss is stored empty
        sm = json.loads(next(d for d in docs if d[0] == "unlisted_summary")[4])
        self.assertEqual((sm["rows"], sm["plots"], sm["english"], sm["plain"], sm["not_translated"], sm["pack_season"]),
                         (4, 3, 2, 1, 1, 208))
        self.assertEqual((sm["options"], sm["choices"], sm["choices_unused"]), (3, 2, 1))
        self.assertEqual(len(plots), 3)  # lore_plots is untouched: no unlisted plot enters it
        self.assertEqual([p[0] for p in plots], [500, 600, 700])

    def test_data_without_unlisted_writes_neither_kind(self):
        docs, _, _ = build.lore_rows(data())
        self.assertEqual([d for d in docs if d[0].startswith("unlisted")], [])

    def test_link_keys_include_the_unlisted_texts(self):
        d = data_unlisted()
        d["unlisted"]["rows"][0]["text"] = t("see <link=Uu>x</link>")
        self.assertEqual(build.lore_link_keys(d), ["Kk", "Uu"])


class Upgrade(Base):
    def seeded(self, version):
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.executescript(V1 + store.HERO_SCHEMA + store.SKILLS_SCHEMA + (store.SYNERGY_SCHEMA if version >= 4 else ""))
        raw.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        raw.execute("INSERT INTO enemies VALUES (5, '{}')")
        raw.execute("INSERT INTO heroes VALUES (1, '{}')")
        raw.execute("INSERT INTO hero_skills VALUES (1, '{}')")
        raw.execute("INSERT INTO glossary VALUES ('k', '{}')")
        raw.execute("INSERT INTO meta VALUES ('pack_hash', 'p')")
        if version >= 4:
            raw.execute("INSERT INTO synergy VALUES ('summary', '{}')")
        raw.execute(f"PRAGMA user_version={version}")
        raw.commit()
        before = {t: digest(raw, t) for t in OTHER if t != "synergy" or version >= 4}
        raw.close()
        return before

    def test_version_4_upgrades_with_every_other_table_equal(self):
        before = self.seeded(4)
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual({t: digest(db, t) for t in before}, before)
        self.assertEqual((self.n(db, "lore_docs"), self.n(db, "lore_plots")), (0, 0))
        db.close()

    def test_version_3_upgrades_to_7(self):
        before = self.seeded(3)
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual({t: digest(db, t) for t in before}, before)
        self.assertEqual(self.n(db, "synergy"), 0)
        db.close()

    def test_failed_upgrade_leaves_version_4(self):
        self.seeded(4)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.execute("CREATE TABLE lore_plots (x)")  # in the way, after lore_docs was created
        raw.commit()
        raw.close()
        with self.assertRaises(sqlite3.OperationalError):
            store.open_store(self.dir)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0], 4)
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='lore_docs'").fetchone()[0], 0)
        raw.close()

    def test_version_8_is_refused(self):
        self.seeded(4)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.execute("PRAGMA user_version=8")
        raw.commit()
        raw.close()
        with self.assertRaisesRegex(store.StoreError, "move the file aside"):
            store.open_store(self.dir)


class Build(Base):
    def setUp(self):
        super().setUp()
        self.db = store.open_store(self.dir)
        self.addCleanup(self.db.close)

    def test_build_stores_rows_meta_and_link_keys_and_a_second_build_equals(self):
        gl = {"Kk": {"kind": "tip"}}
        a = build.build_lore(self.db, data(), gl, {"pack_hash": "p"})
        first = (digest(self.db, "lore_docs"), digest(self.db, "lore_plots"))
        b = build.build_lore(self.db, data(), gl, {"pack_hash": "p"})
        self.assertEqual(a, b)
        self.assertEqual(first, (digest(self.db, "lore_docs"), digest(self.db, "lore_plots")))
        self.assertEqual((self.n(self.db, "lore_docs"), self.n(self.db, "lore_plots")), (10, 3))
        self.assertEqual(store.get_meta(self.db)["lore_version"], str(build.LORE_VERSION))
        self.assertEqual(self.n(self.db, "glossary"), 0)  # the lore part never writes there

    def test_a_failed_build_keeps_the_old_unlisted_rows_and_summary(self):
        build.build_lore(self.db, data_unlisted(), {}, {})
        old = digest(self.db, "lore_docs")
        bad = data_unlisted("b")
        del bad["archive"]["cases"][0]["text"]
        with self.assertRaises(KeyError):
            build.build_lore(self.db, bad, {}, {})
        self.assertEqual(old, digest(self.db, "lore_docs"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM lore_docs WHERE kind='unlisted_summary'").fetchone()[0], 1)

    def test_a_rebuild_without_unlisted_removes_the_old_unlisted_rows(self):
        build.build_lore(self.db, data_unlisted(), {}, {})
        build.build_lore(self.db, data(), {}, {})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM lore_docs WHERE kind LIKE 'unlisted%'").fetchone()[0], 0)

    def test_the_parts_never_remove_each_others_entries_in_either_order(self):
        skills_gl = {"Zz": {"kind": "tip"}, "Kk": {"kind": "picture"}}
        # skills first, lore second
        build.store_glossary(self.db, skills_gl)
        build.build_lore(self.db, data(), {"Kk": {"kind": "tip"}}, {})
        self.assertEqual(sorted(build.load_lore_links(self.db)), ["Kk", "Zz"])
        self.assertEqual(self.n(self.db, "glossary"), 2)
        # skills rebuilt after lore: replaces the glossary whole, the lore entry stays
        build.store_glossary(self.db, {"Yy": {"kind": "none"}})
        links = build.load_lore_links(self.db)
        self.assertEqual(sorted(links), ["Kk", "Yy"])
        self.assertEqual(links["Kk"]["kind"], "tip")
        # lore rebuilt after skills: the skills entries stay
        build.build_lore(self.db, data(), {"Kk": {"kind": "tip"}}, {})
        self.assertEqual([r[0] for r in self.db.execute("SELECT key FROM glossary")], ["Yy"])
        # the lore rows win a shared key
        build.store_glossary(self.db, {"Kk": {"kind": "picture"}})
        self.assertEqual(build.load_lore_links(self.db)["Kk"]["kind"], "tip")
        # clearing lore removes its links and leaves the glossary
        store.clear_build(self.db, "lore")
        self.assertEqual(sorted(build.load_lore_links(self.db)), ["Kk"])
        self.assertEqual(self.db.execute("SELECT json FROM glossary").fetchone()[0], '{"kind": "picture"}')

    def test_a_failed_build_keeps_the_old_rows(self):
        build.build_lore(self.db, data("a"), {}, {})
        old = (digest(self.db, "lore_docs"), digest(self.db, "lore_plots"))
        bad = data("b")
        del bad["archive"]["cases"][0]["text"]
        with self.assertRaises(KeyError):
            build.build_lore(self.db, bad, {}, {})
        self.assertEqual(old, (digest(self.db, "lore_docs"), digest(self.db, "lore_plots")))
        # a failure inside the transaction (a duplicate key) rolls the deletes back too
        dup = data("c")
        dup["chapters"].append(dup["chapters"][0])
        with self.assertRaises(sqlite3.IntegrityError):
            build.build_lore(self.db, dup, {}, {})
        self.assertEqual(old, (digest(self.db, "lore_docs"), digest(self.db, "lore_plots")))
        self.assertEqual(store.get_meta(self.db)["lore_version"], str(build.LORE_VERSION))

    def test_a_different_stored_version_clears_with_one_line(self):
        build.build_lore(self.db, data(), {}, {})
        out = []
        self.assertFalse(build.reset_lore_if_stale(self.db, lambda d: store.clear_build(d, "lore"), out.append))
        store.set_meta(self.db, lore_version=build.LORE_VERSION + 1)
        self.db.commit()
        self.assertTrue(build.reset_lore_if_stale(self.db, lambda d: store.clear_build(d, "lore"), out.append))
        self.assertEqual(len(out), 1)
        self.assertEqual((self.n(self.db, "lore_docs"), self.n(self.db, "lore_plots")), (0, 0))
        self.assertNotIn("lore_version", store.get_meta(self.db))


class Cli(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(web, "_search_part", return_value=0))  # this fixture's rows are not real documents: the index step has its own tests
        # The precondition looks for the language table, which a bare runner lacks (and a machine with a main work folder
        # finds): these tests are about the part's flow, so the table is always "found", and the test that needs
        # none says so.
        self.enterContext(mock.patch("gamelab.names.load_table", return_value=object()))
        db = store.open_store(self.dir)
        db.execute("INSERT INTO enemies VALUES (5, '{}')")
        db.execute("INSERT INTO stages (stage) VALUES (5)")
        db.execute("INSERT INTO heroes VALUES (1, '{}')")
        db.execute("INSERT INTO hero_skills VALUES (1, '{}')")
        db.execute("INSERT INTO glossary VALUES ('k', '{}')")
        db.execute("INSERT INTO synergy VALUES ('summary', '{}')")
        db.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        build.build_lore(db, data(), {}, {})
        store.set_meta(db, pack_hash="OLD", engine_digest="e", probe_version=build.PROBE_VERSION,
                       heroes_version=build.HEROES_VERSION, heroes_grid=build.heroes_grid_meta(),
                       **build.skills_meta(1))
        db.commit()
        db.close()

    def counts(self):
        db = store.open_store(self.dir)
        try:
            return {t: self.n(db, t) for t in ("enemies", "stages", "heroes", "hero_skills", "glossary", "synergy",
                                               "lore_docs", "lore_plots", "replays")}
        finally:
            db.close()

    def run_cli(self, argv, pack="OLD"):
        seen, err, out = {}, io.StringIO(), io.StringIO()

        def lore_stub(a, db, want):
            seen.update({t: self.n(db, t) for t in ("enemies", "heroes", "lore_docs", "lore_plots", "replays")})
            return 0
        with mock.patch("tools.lineup.pack_hash", return_value=pack), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch.object(web, "_lore_part", lore_stub), redirect_stderr(err), redirect_stdout(out):
            code = web.main(["build", "--dir", str(self.dir), *argv])
        return code, seen, err.getvalue()

    def test_rebuild_of_the_same_pack_clears_nothing_before_the_read(self):
        before = self.counts()
        code, seen, err = self.run_cli(["--part", "lore", "--rebuild"])
        self.assertEqual((code, seen["lore_docs"], seen["lore_plots"]), (0, before["lore_docs"], before["lore_plots"]))
        self.assertEqual(self.counts(), before)  # the part replaces its rows itself, in one transaction
        db = store.open_store(self.dir)
        meta = store.get_meta(db)
        db.close()
        self.assertIn("lore_version", meta)
        self.assertNotIn("clears every part", err)

    def test_a_failed_read_under_rebuild_keeps_the_old_rows_and_says_so_truly(self):
        before = self.counts()
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value="OLD"), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch("gamelab.web.lore.open_runtime", return_value=(None, None)), \
                mock.patch("gamelab.web.lore.read_all", side_effect=lore.LoreError("config X did not load")), \
                redirect_stderr(err):
            code = web.main(["build", "--dir", str(self.dir), "--part", "lore", "--rebuild"])
        self.assertEqual(code, 1)
        self.assertIn("old rows stay", err.getvalue())
        self.assertEqual(self.counts(), before)
        db = store.open_store(self.dir)
        self.assertIn("lore_version", store.get_meta(db))
        db.close()

    def test_rebuild_of_another_pack_clears_every_part(self):
        code, seen, err = self.run_cli(["--part", "lore", "--rebuild"], pack="NEW")
        self.assertEqual(code, 0)
        self.assertEqual(seen, {"enemies": 0, "heroes": 0, "lore_docs": 0, "lore_plots": 0, "replays": 1})
        self.assertIn("clears every part", err)

    def test_another_pack_without_rebuild_exits_2_and_changes_nothing(self):
        before = self.counts()
        code, _, err = self.run_cli(["--part", "lore"], pack="NEW")
        self.assertEqual(code, 2)
        self.assertIn("--rebuild", err)
        self.assertEqual(self.counts(), before)

    def test_stage_limit_hero_exit_2_and_clear_nothing(self):
        before = self.counts()
        for extra in (["--stage", "5"], ["--limit", "3"], ["--hero", "1"]):
            code, _, err = self.run_cli(["--part", "lore", "--rebuild", *extra])
            self.assertEqual(code, 2, extra)
            self.assertIn("takes no", err)
            self.assertEqual(self.counts(), before, extra)

    def test_no_language_table_exits_2_and_clears_nothing(self):
        before = self.counts()
        with mock.patch("gamelab.names.load_table", return_value=None):
            code, _, err = self.run_cli(["--part", "lore", "--rebuild"])
        self.assertEqual(code, 2)
        self.assertIn("language table", err)
        self.assertEqual(self.counts(), before)

    def test_an_unreadable_story_leaves_the_old_rows(self):
        before = self.counts()
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value="OLD"), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch("gamelab.web.lore.open_runtime", return_value=(None, None)), \
                mock.patch("gamelab.web.lore.read_all", side_effect=lore.LoreError("config X did not load")), \
                redirect_stderr(err):
            code = web.main(["build", "--dir", str(self.dir), "--part", "lore"])
        self.assertEqual(code, 1)
        self.assertIn("old rows stay", err.getvalue())
        self.assertEqual(self.counts(), before)

    def run_all(self, *argv, stage_code=0, table=None, opener=None):
        out, err = io.StringIO(), io.StringIO()
        for name, code in (("_stages_part", stage_code), ("_heroes_part", 0), ("_skills_part", 0), ("_synergy_part", 0)):
            self.enterContext(mock.patch.object(web, name, lambda a, d, w, code=code: code))
        patches = [mock.patch("tools.lineup.pack_hash", return_value="OLD"),
                   mock.patch("tools.history.engine_digest", return_value="e"),
                   mock.patch("gamelab.names.load_table", return_value=table)]
        if opener:
            patches.append(mock.patch("gamelab.web.lore.open_runtime", side_effect=opener))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            code = web.main(["build", "--dir", str(self.dir), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_a_missing_language_table_under_all_skips_lore_and_keeps_the_exit_code(self):
        before = self.counts()
        for argv in ((), ("--part", "all")):
            for stage_code in (0, 1):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code, _, _ = self.run_all(*argv, stage_code=stage_code)
                self.assertEqual(code, stage_code, argv)
                self.assertEqual(out.getvalue().count("lore: no language table"), 1)
                self.assertIn("skipped", out.getvalue())
                self.assertEqual(err.getvalue(), "")
        self.assertEqual(self.counts(), before)

    def test_a_text_runtime_that_cannot_open_is_a_message_not_a_traceback(self):
        from gamelab.web.clientlua import ClientError
        for exc in (ClientError("no ed"), FileNotFoundError("igame/Config/X.luae")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code, _, _ = self.run_all("--part", "lore", opener=exc, table=object())
            self.assertEqual(code, 1, exc)
            self.assertIn("could not be opened", err.getvalue())
            self.assertIn(type(exc).__name__, err.getvalue())
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.run_all(opener=exc, table=object())[0], 1)  # under all: the same message, exit 1

    def test_all_builds_lore_last(self):
        order = []
        for name in ("_stages_part", "_heroes_part", "_skills_part", "_synergy_part", "_lore_part"):
            self.enterContext(mock.patch.object(web, name, lambda a, d, w, name=name: order.append(name) or 0))
        with mock.patch("tools.lineup.pack_hash", return_value="OLD"), \
                mock.patch("tools.history.engine_digest", return_value="e"):
            self.assertEqual(web.main(["build", "--dir", str(self.dir)]), 0)
        self.assertEqual(order[-1], "_lore_part")


class ServerImports(unittest.TestCase):
    def test_store_and_server_load_without_lupa(self):
        code = ("import sys; sys.modules['lupa'] = None\n"
                "import gamelab.web.store, gamelab.web.server, gamelab.web.data\nprint('ok')")
        r = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
