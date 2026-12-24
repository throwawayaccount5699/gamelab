"""The version-3 store, the skills build part and `tools.web build --part skills` on invented rows and fakes (no engine,
no game data)."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.web import build, store
from gamelab.web.clientlua import ClientError
from tests.test_web_hero_pages import seed_skills, tx
from tests.test_web_heroes_build import args, hero
from tools import web


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def n(self, db, t, where=""):
        return db.execute(f"SELECT COUNT(*) FROM {t} {where}").fetchone()[0]


class Clear(Base):
    def setUp(self):
        super().setUp()
        self.db = store.open_store(self.dir)
        self.addCleanup(self.db.close)
        d = self.db
        d.execute("INSERT INTO enemies VALUES (5, '{}')")
        d.execute("INSERT INTO heroes VALUES (1, '{}')")
        d.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        d.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        d.execute("INSERT INTO names VALUES ('faction', 1, 'x', 'en', '')")
        seed_skills(d)
        store.set_meta(d, pack_hash="p", heroes_version=1, skills_version=1, skills_season=108)
        d.commit()

    def test_skills_part_clears_skills_only(self):
        store.clear_build(self.db, "skills")
        self.assertEqual([self.n(self.db, t) for t in ("hero_skills", "glossary")], [0, 0])
        self.assertEqual([self.n(self.db, t) for t in ("enemies", "heroes", "hero_stats", "names", "replays")], [1] * 5)
        self.assertEqual(set(store.get_meta(self.db)), {"pack_hash", "heroes_version"})

    def test_heroes_and_stages_parts_leave_the_skills_alone(self):
        store.clear_build(self.db, "heroes")
        store.clear_build(self.db, "stages")
        self.assertEqual([self.n(self.db, t) for t in ("hero_skills", "glossary")], [2, 3])
        self.assertEqual(set(store.get_meta(self.db)), {"skills_version", "skills_season"})

    def test_everything_but_replays(self):
        store.clear_build(self.db)
        self.assertEqual([self.n(self.db, t) for t in ("hero_skills", "glossary", "heroes", "meta")], [0] * 4)
        self.assertEqual(self.n(self.db, "replays"), 1)

    def test_a_stale_skills_version_or_season_clears_the_skills_part_only(self):
        lines = []
        store.set_meta(self.db, **build.skills_meta(108))
        self.assertFalse(build.reset_skills_if_stale(self.db, lambda d: self.fail("cleared"), 108, lines.append))
        # a cache built before 7b: entries without `kind`, an older skills_version: rebuilt, never read with a default
        store.set_meta(self.db, skills_version="0")
        self.assertTrue(build.reset_skills_if_stale(self.db, lambda d: store.clear_build(d, "skills"), 108, lines.append))
        self.assertEqual(len(lines), 1)
        self.assertEqual([self.n(self.db, "hero_skills"), self.n(self.db, "glossary")], [0, 0])
        self.assertEqual([self.n(self.db, "heroes"), self.n(self.db, "enemies")], [1, 1])
        store.set_meta(self.db, **build.skills_meta(108))
        self.assertTrue(build.reset_skills_if_stale(self.db, lambda d: None, 109, lines.append))  # another season


class BuildSkills(Base):
    def setUp(self):
        super().setUp()
        self.db = store.open_store(self.dir)
        self.addCleanup(self.db.close)

    def test_build_and_resume(self):
        calls = []

        def doc_of(h):
            calls.append(h["id"])
            return {"skills": [], "season": {}}
        out = []
        self.assertEqual(build.build_skills(self.db, [hero(1), hero(2)], doc_of, out=out.append), (2, 2, {}))
        self.assertEqual(build.build_skills(self.db, [hero(1), hero(2)], doc_of, out=out.append), (2, 2, {}))
        self.assertEqual(calls, [1, 2])  # the second run skipped both
        self.assertEqual(out, ["2 heroes to build", "0 heroes to build"])

    def test_only_limits_the_scope(self):
        got = build.build_skills(self.db, [hero(1), hero(2)], lambda h: {"skills": [], "season": {}}, only={2},
                                 out=lambda t: None)
        self.assertEqual(got, (1, 1, {}))

    def test_a_client_error_is_counted_by_text_and_leaves_the_hero_unbuilt(self):
        def doc_of(h):
            if h["id"] == 2:
                raise ClientError("boom " + "x" * 200)
            return {"skills": [], "season": {}}
        built, total, errors = build.build_skills(self.db, [hero(1), hero(2)], doc_of, out=lambda t: None)
        self.assertEqual((built, total), (1, 2))
        self.assertEqual(list(errors.values()), [1])
        self.assertEqual(len(list(errors)[0]), 100)
        self.assertEqual(self.n(self.db, "hero_skills"), 1)

    def test_glossary_is_replaced_and_counted_by_kind(self):
        build.store_glossary(self.db, {"A": {"kind": "tip"}, "B": {"kind": "none"}})
        self.assertEqual(build.store_glossary(self.db, {"C": {"kind": "picture"}, "D": {"kind": "tip"}}),
                         {"picture": 1, "tip": 1})
        self.assertEqual(self.n(self.db, "glossary"), 2)
        docs, gl = build.load_skill_docs(self.db)
        self.assertEqual((docs, sorted(gl)), ({}, ["C", "D"]))


class RebuildOtherPack(Base):
    """`--rebuild --part skills` on a cache of another pack clears every part, as for the other parts."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(web, "_search_part", return_value=0))  # this fixture's rows are not real documents: the index step has its own tests
        db = store.open_store(self.dir)
        db.execute("INSERT INTO enemies VALUES (5, '{}')")
        db.execute("INSERT INTO stages (stage) VALUES (5)")
        db.execute("INSERT INTO heroes VALUES (1, '{}')")
        db.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        db.execute("INSERT INTO attrs VALUES ('ATK', '{}')")
        db.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        seed_skills(db)
        store.set_meta(db, pack_hash="OLD", engine_digest="e", probe_version=build.PROBE_VERSION,
                       heroes_version=build.HEROES_VERSION, heroes_grid=build.heroes_grid_meta(),
                       **build.skills_meta(108))
        db.commit()
        db.close()

    def run_rebuild(self, part, pack="NEW", extra=()):
        seen = {}

        def stub(name):
            def run(a, db, want):
                seen[name] = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                              for t in ("enemies", "stages", "heroes", "hero_stats", "attrs", "hero_skills", "glossary",
                                        "replays")}
                return 0
            return run
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value=pack), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch.object(web, "_stages_part", stub("stages")), \
                mock.patch.object(web, "_heroes_part", stub("heroes")), \
                mock.patch.object(web, "_skills_part", stub("skills")), redirect_stderr(err):
            code = web.main(["build", "--dir", str(self.dir), "--part", part, "--rebuild", *extra])
        return code, seen, err.getvalue()

    def test_skills_part_rebuild_of_another_pack_clears_every_part(self):
        # heroes are cleared too, so a skills build has nothing to read: the usage check says so before clearing
        code, seen, err = self.run_rebuild("skills")
        self.assertEqual(code, 2)
        self.assertIn("`.venv/bin/python -m tools.web build --rebuild --part all`", err)
        self.assertEqual(self.n_all(), {"enemies": 1, "stages": 1, "heroes": 1, "hero_stats": 1, "attrs": 1,
                                        "hero_skills": 2, "glossary": 3, "replays": 1})

    def n_all(self):
        db = store.open_store(self.dir)
        try:
            return {t: self.n(db, t) for t in ("enemies", "stages", "heroes", "hero_stats", "attrs", "hero_skills",
                                               "glossary", "replays")}
        finally:
            db.close()

    def clears_skills_too(self, part):
        code, seen, err = self.run_rebuild(part)
        self.assertEqual(code, 0)
        self.assertEqual((seen[part]["hero_skills"], seen[part]["glossary"], seen[part]["replays"]), (0, 0, 1), part)
        self.assertIn("clears every part", err)

    def test_stages_part_rebuild_clears_the_skills_of_the_old_pack_too(self):
        self.clears_skills_too("stages")

    def test_heroes_part_rebuild_clears_the_skills_of_the_old_pack_too(self):
        self.clears_skills_too("heroes")

    def test_the_same_pack_clears_only_the_skills_part(self):
        code, seen, err = self.run_rebuild("skills", pack="OLD")
        self.assertEqual(code, 0)
        self.assertEqual(seen["skills"], {"enemies": 1, "stages": 1, "heroes": 1, "hero_stats": 1, "attrs": 1,
                                          "hero_skills": 0, "glossary": 0, "replays": 1})
        self.assertNotIn("clears every part", err)

    def test_all_runs_the_three_parts_in_order(self):
        order = []
        for name in ("_stages_part", "_heroes_part", "_skills_part", "_synergy_part", "_lore_part"):
            self.enterContext(mock.patch.object(web, name, lambda a, d, w, name=name: order.append(name) or 0))
        with mock.patch("tools.lineup.pack_hash", return_value="OLD"), \
                mock.patch("tools.history.engine_digest", return_value="e"):
            self.assertEqual(web.main(["build", "--dir", str(self.dir)]), 0)
        self.assertEqual(order, ["_stages_part", "_heroes_part", "_skills_part", "_synergy_part", "_lore_part"])


class Cli(Base):
    def test_which_part(self):
        self.assertEqual(web._build_part(args(part="skills")), ("skills", None))
        self.assertEqual(web._build_part(args(part="skills", hero=[1])), ("skills", None))
        self.assertEqual(web._build_part(args(part="all", hero=[1])), ("all", None))
        for bad in (args(part="skills", stage=[1]), args(part="skills", limit=1)):
            self.assertIsNotNone(web._build_part(bad)[1])

    def seeded(self, heroes=True, stale=False):
        db = store.open_store(self.dir)
        if heroes:
            db.execute("INSERT INTO heroes VALUES (1, '{}')")
        db.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        seed_skills(db)
        store.set_meta(db, pack_hash="OLD" if stale else "p", engine_digest="e", skills_version="0")
        db.commit()
        db.close()

    def run_main(self, *argv):
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value="p"), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                redirect_stderr(err), redirect_stdout(err):
            code = web.main(["build", "--dir", str(self.dir), *argv])
        return code, err.getvalue()

    def counts(self):
        db = store.open_store(self.dir)
        try:
            return (self.n(db, "hero_skills"), self.n(db, "glossary"), store.get_meta(db).get("skills_version"))
        finally:
            db.close()

    def test_skills_with_an_empty_heroes_table_exits_2_naming_the_rebuild_and_clears_nothing(self):
        self.seeded(heroes=False)
        for extra in ((), ("--rebuild",)):
            code, out = self.run_main("--part", "skills", *extra)
            self.assertEqual(code, 2)
            self.assertIn("tools.web build --rebuild --part all", out)
        self.assertEqual(self.counts(), (2, 3, "0"))  # not even the stale skills_version cleared it

    def test_an_unknown_hero_exits_2_and_clears_nothing(self):
        self.seeded()
        code, out = self.run_main("--part", "skills", "--rebuild", "--hero", "999")
        self.assertEqual(code, 2)
        self.assertIn("no such hero", out)
        self.assertEqual(self.counts(), (2, 3, "0"))

    def test_a_rebuild_that_would_clear_the_heroes_is_refused_before_clearing(self):
        self.seeded(stale=True)
        code, out = self.run_main("--part", "skills", "--rebuild")
        self.assertEqual(code, 2)
        self.assertIn("would clear them", out)
        self.assertEqual(self.counts(), (2, 3, "0"))

    def test_a_cache_of_another_pack_without_rebuild_exits_2(self):
        self.seeded(stale=True)
        code, out = self.run_main("--part", "skills")
        self.assertEqual(code, 2)
        self.assertIn("another pack_hash", out)

    def skills_part(self, hs, **kw):
        """Run `_skills_part` on fakes; (exit code, printed text, db)."""
        db = store.open_store(self.dir)
        self.addCleanup(db.close)
        from gamelab.web import clientlua, heroes, skills
        fake = SimpleNamespace()
        out = io.StringIO()
        doc = kw.pop("doc", lambda lua, text, tid, season: [])
        glossary = kw.pop("glossary", lambda lua, text, keys: {})
        with mock.patch("gamelab.names.load_table", return_value=None), \
                mock.patch.object(clientlua, "open_text_runtime", return_value=(fake, (), None)), \
                mock.patch.object(heroes, "hero_rows", return_value=hs), \
                mock.patch.object(skills, "pack_season", return_value=108), \
                mock.patch.object(skills, "season_keys", return_value=[101]), \
                mock.patch.object(skills, "hero_skills", side_effect=doc), \
                mock.patch.object(skills, "season_skills", return_value={}), \
                mock.patch.object(skills, "glossary", side_effect=glossary), \
                redirect_stdout(out), redirect_stderr(out):
            code = web._skills_part(args(**kw), db, {"pack_hash": "p", "engine_digest": "e"})
        return code, out.getvalue(), db

    def test_a_good_run_prints_the_counts_and_stores_the_meta(self):
        self.seeded()
        db = store.open_store(self.dir)
        db.execute("DELETE FROM hero_skills")
        db.execute("DELETE FROM glossary")
        db.commit()
        db.close()
        row = {"SkillID": 1, "name": tx("n"), "simple": tx("s"), "mn": tx("a <link=K>k</link>"), "ep": tx("b")}
        code, out, db = self.skills_part(
            [hero(1)], doc=lambda lua, text, tid, season: [dict(row)],
            glossary=lambda lua, text, keys: {k: {"kind": "picture", "table": None, "pic": "p", "src": "", "en": "",
                                                  "status": "empty"} for k in keys})
        self.assertEqual(code, 0, out)
        self.assertIn("skills: 1 of 1 heroes (errors 0)", out)
        self.assertIn("glossary: 1 entries (tip 0, picture only 1, none 0)", out)
        self.assertEqual(store.get_meta(db)["skills_season"], "108")
        stored = json.loads(db.execute("SELECT json FROM hero_skills WHERE hero=1").fetchone()[0])
        self.assertNotIn("src", json.dumps(stored))

    def test_a_client_error_in_a_hero_exits_1(self):
        self.seeded()

        def boom(*a):
            raise ClientError("client broke")
        code, out, _ = self.skills_part([hero(1)], doc=boom)
        self.assertEqual(code, 1)
        self.assertIn("skills: 0 of 1 heroes (errors 1)", out)
        self.assertIn("1 x client broke", out)

    def test_a_client_error_reading_the_glossary_exits_1(self):
        self.seeded()

        def boom(*a):
            raise ClientError("glossary broke")
        code, out, _ = self.skills_part([hero(1)], glossary=boom)
        self.assertEqual(code, 1)
        self.assertIn("glossary broke", out)

    def test_a_client_error_reading_the_heroes_exits_1(self):
        self.seeded()
        from gamelab.web import clientlua, heroes
        db = store.open_store(self.dir)
        self.addCleanup(db.close)
        out = io.StringIO()
        with mock.patch("gamelab.names.load_table", return_value=None), \
                mock.patch.object(clientlua, "open_text_runtime", return_value=(SimpleNamespace(), (), None)), \
                mock.patch.object(heroes, "hero_rows", side_effect=ClientError("no heroes")), \
                redirect_stdout(out), redirect_stderr(out):
            code = web._skills_part(args(), db, {})
        self.assertEqual(code, 1)

    def test_a_stale_version_clears_and_rebuilds_the_skills_part_only(self):
        self.seeded()
        code, out, db = self.skills_part([hero(1)])
        self.assertEqual(code, 0)
        self.assertIn("clearing and rebuilding the skills part", out)
        self.assertEqual(self.n(db, "heroes"), 1)  # the heroes part is untouched
        self.assertEqual(self.n(db, "hero_skills"), 1)  # rebuilt: one hero of the fake pack

    def test_hero_filter_builds_only_those_heroes(self):
        db = store.open_store(self.dir)
        db.executemany("INSERT INTO heroes VALUES (?, '{}')", [(1,), (2,)])
        db.commit()
        db.close()
        code, out, db = self.skills_part([hero(1), hero(2)], hero=[2])
        self.assertEqual(code, 0)
        self.assertEqual([r[0] for r in db.execute("SELECT hero FROM hero_skills")], [2])

    def test_unknown_hero_inside_the_part_exits_2_and_changes_nothing(self):
        self.seeded()
        code, out, db = self.skills_part([hero(1)], hero=[999])
        self.assertEqual(code, 2)
        self.assertEqual(self.n(db, "hero_skills"), 2)
        self.assertEqual(store.get_meta(db)["skills_version"], "0")
        self.assertNotIn("clearing", out)


if __name__ == "__main__":
    unittest.main()
