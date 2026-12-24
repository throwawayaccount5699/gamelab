"""The version-2 store and the heroes build part on invented rows and fakes (no engine, no game data)."""
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.web import build, store
from gamelab.web.clientlua import ClientError
from tools import web

V1 = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE stages (stage INTEGER PRIMARY KEY, season INTEGER, line INTEGER, number INTEGER, kind TEXT, side TEXT,
                     side_tag TEXT, grp INTEGER, rule INTEGER, chapter INTEGER);
CREATE TABLE enemies (stage INTEGER PRIMARY KEY, json TEXT NOT NULL);
CREATE TABLE names (kind TEXT, id INTEGER, name TEXT, status TEXT, codename TEXT, PRIMARY KEY (kind, id));
CREATE TABLE coverage (kind TEXT, status TEXT, n INTEGER, PRIMARY KEY (kind, status));
CREATE TABLE replays (battle_key TEXT, engine_digest TEXT, pack_hash TEXT, kind TEXT, result INTEGER, damage REAL,
                      battle_secs REAL, at TEXT);
"""


def hero(i, mq=2):
    return {"id": i, "codename": f"c{i}", "name_src": "n", "title_src": "t", "desc_src": "d", "tag": 1, "job": 2,
            "rarity": 3, "damage_type": "AD", "melee": False, "max_quality": mq, "gallery": True, "enable_time": 5,
            "subs": []}


def grid(h, q):
    return {"base": {"ATK": 1}, "keys": ["ATK"], "rows": [[1, 0, 10, 9, 1], [10, 0, 11, 10, 2]]}


def text_of(src):
    return {"src": src, "en": "English " + src, "status": "en"}


def profile(h):
    return build.hero_profile(h, text_of)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def v1_file(self, version=1, extra=True):
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.executescript(V1)
        if extra:
            raw.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
            raw.execute("INSERT INTO replays VALUES ('k2','e','p','kind',0,2.0,3.0,'now')")
            raw.execute("INSERT INTO enemies VALUES (5, '{}')")
        raw.execute(f"PRAGMA user_version={version}")
        raw.commit()
        raw.close()


class Upgrade(Base):
    def counts(self, db):
        return [db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("replays", "enemies")]

    def test_version_1_upgrades_in_place_and_a_second_open_changes_nothing(self):
        self.v1_file()
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual(self.counts(db), [2, 1])
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"heroes", "hero_stats", "attrs", "hero_skills", "glossary"} <= tables)
        schema = db.execute("SELECT group_concat(sql) FROM sqlite_master").fetchone()[0]
        db.close()
        db = store.open_store(self.dir)
        self.assertEqual(self.counts(db), [2, 1])
        self.assertEqual(db.execute("SELECT group_concat(sql) FROM sqlite_master").fetchone()[0], schema)
        db.close()

    def test_version_2_upgrades_in_place_and_keeps_every_row(self):
        self.v1_file(version=2)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.executescript(store.HERO_SCHEMA)
        raw.execute("INSERT INTO heroes VALUES (1, '{}')")
        raw.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        raw.commit()
        raw.close()
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual(self.counts(db), [2, 1])
        self.assertEqual([db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                          for t in ("heroes", "hero_stats", "hero_skills", "glossary")], [1, 1, 0, 0])
        db.close()

    def test_failed_version_2_upgrade_leaves_version_2(self):
        self.v1_file(version=2)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.executescript(store.HERO_SCHEMA)
        raw.execute("CREATE TABLE glossary (x)")  # in the way: the second CREATE fails after the first succeeded
        raw.commit()
        raw.close()
        with self.assertRaises(sqlite3.OperationalError):
            store.open_store(self.dir)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual({r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                         & {"hero_skills"}, set())
        raw.close()

    def test_failed_upgrade_leaves_version_1(self):
        self.v1_file()
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.execute("CREATE TABLE attrs (x)")  # in the way: the upgrade's CREATE fails half-way
        raw.commit()
        raw.close()
        with self.assertRaises(sqlite3.OperationalError):
            store.open_store(self.dir)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual({r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                         & {"heroes", "hero_stats"}, set())
        raw.close()

    def test_other_versions_are_refused(self):
        self.v1_file(version=8, extra=False)
        with self.assertRaisesRegex(store.StoreError, "move the file aside"):
            store.open_store(self.dir)
        (self.dir / "site.db").unlink()
        self.v1_file(version=0, extra=False)  # tables but version 0
        with self.assertRaisesRegex(store.StoreError, "move the file aside"):
            store.open_store(self.dir)

    def test_missing_key_is_not_stale(self):
        db = store.open_store(self.dir)
        store.set_meta(db, pack_hash="a", engine_digest="b")
        self.assertEqual(store.stale(db, pack_hash="a", engine_digest="b", probe_version=1), [])
        self.assertEqual(store.stale(db, pack_hash="z", engine_digest="b"), [("pack_hash", "a", "z")])
        db.close()


class Clear(Base):
    def setUp(self):
        super().setUp()
        self.db = store.open_store(self.dir)
        self.addCleanup(self.db.close)
        d = self.db
        d.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        d.execute("INSERT INTO enemies VALUES (5, '{}')")
        d.execute("INSERT INTO stages VALUES (5,1,1,1,'k','l','t',1,1,1)")
        d.execute("INSERT INTO heroes VALUES (1, '{}')")
        d.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        d.execute("INSERT INTO attrs VALUES ('ATK', '{}')")
        for kind in ("unit", "faction"):
            d.execute("INSERT INTO names VALUES (?, 1, 'x', 'en', '')", (kind,))
            d.execute("INSERT INTO coverage VALUES (?, 'en', 1)", (kind,))
        store.set_meta(d, pack_hash="p", heroes_version=1, heroes_grid="{}")
        d.commit()

    def n(self, t, where=""):
        return self.db.execute(f"SELECT COUNT(*) FROM {t} {where}").fetchone()[0]

    def test_heroes_part_clears_heroes_only(self):
        store.clear_build(self.db, "heroes")
        self.assertEqual([self.n(t) for t in ("heroes", "hero_stats", "attrs")], [0, 0, 0])
        self.assertEqual(self.n("names", "WHERE kind='faction'") + self.n("coverage", "WHERE kind='faction'"), 0)
        self.assertEqual([self.n("enemies"), self.n("stages"), self.n("replays"), self.n("names"), self.n("coverage")],
                         [1, 1, 1, 1, 1])
        self.assertEqual(set(store.get_meta(self.db)), {"pack_hash"})

    def test_stages_part_clears_stages_only(self):
        store.clear_build(self.db, "stages")
        self.assertEqual([self.n("enemies"), self.n("stages"), self.n("names", "WHERE kind='unit'")], [0, 0, 0])
        self.assertEqual([self.n("heroes"), self.n("names"), self.n("replays")], [1, 1, 1])
        self.assertEqual(set(store.get_meta(self.db)), {"heroes_version", "heroes_grid"})

    def test_everything_but_replays(self):
        store.clear_build(self.db)
        self.assertEqual([self.n(t) for t in ("heroes", "hero_stats", "attrs", "enemies", "names", "coverage", "meta")],
                         [0] * 7)
        self.assertEqual(self.n("replays"), 1)

    def test_stale_version_or_grid_clears_the_heroes_part_with_one_line(self):
        lines = []
        mine = {"heroes_version": str(build.HEROES_VERSION), "heroes_grid": build.heroes_grid_meta()}
        store.set_meta(self.db, **mine)
        self.assertFalse(build.reset_if_stale(self.db, lambda d: self.fail("cleared"), lines.append))
        store.set_meta(self.db, heroes_grid="{}")
        self.assertTrue(build.reset_if_stale(self.db, lambda d: store.clear_build(d, "heroes"), lines.append))
        self.assertEqual(len(lines), 1)
        self.assertEqual(self.n("heroes"), 0)
        self.assertEqual(self.n("enemies"), 1)  # stages untouched


class BuildHeroes(Base):
    def setUp(self):
        super().setUp()
        self.db = store.open_store(self.dir)
        self.addCleanup(self.db.close)
        self.out = []

    def run_build(self, heroes, grid_fn=grid, **kw):
        return build.build_heroes(self.db, heroes, profile, grid_fn, out=self.out.append, **kw)

    def test_build_and_resume(self):
        hs = [hero(1, 2), hero(2, 1)]
        self.assertEqual(self.run_build(hs), (2, 2, {}))
        self.assertEqual(self.db.execute("SELECT hero, quality FROM hero_stats ORDER BY 1, 2").fetchall(),
                         [(1, 1), (1, 2), (2, 1)])
        doc = json.loads(self.db.execute("SELECT json FROM heroes WHERE id=1").fetchone()[0])
        self.assertEqual(doc["name"], {"en": "English n", "status": "en"})  # the source text is not stored
        calls = []
        self.run_build(hs, lambda h, q: calls.append((h["id"], q)) or grid(h, q))
        self.assertEqual(calls, [])
        self.assertIn("0 heroes to build", self.out)

    def test_hero_with_some_qualities_is_rebuilt_whole(self):
        hs = [hero(1, 3)]
        self.run_build(hs)
        self.db.execute("DELETE FROM hero_stats WHERE hero=1 AND quality=3")
        self.db.commit()
        calls = []
        self.assertEqual(self.run_build(hs, lambda h, q: calls.append(q) or grid(h, q)), (1, 1, {}))
        self.assertEqual(calls, [1, 2, 3])
        # a hero with stats and no heroes row is rebuilt too
        self.db.execute("DELETE FROM heroes")
        self.db.commit()
        self.assertEqual(self.run_build(hs), (1, 1, {}))

    def test_client_error_is_counted_by_text_and_leaves_the_hero_unbuilt(self):
        def bad(h, q):
            if h["id"] == 2 and q == 2:
                raise ClientError("x" * 300)
            return grid(h, q)
        self.assertEqual(self.run_build([hero(1), hero(2)], bad), (1, 2, {"x" * 100: 1}))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM hero_stats WHERE hero=2").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM heroes WHERE id=2").fetchone()[0], 0)
        self.assertEqual(self.run_build([hero(1), hero(2)]), (2, 2, {}))  # the next run builds it

    def test_only_limits_the_scope(self):
        self.assertEqual(self.run_build([hero(1), hero(2)], only={2}), (1, 1, {}))
        self.assertEqual(self.db.execute("SELECT id FROM heroes").fetchall(), [(2,)])

    def test_reader_sees_rows_while_the_builder_has_a_transaction_open(self):
        self.run_build([hero(1)])
        self.db.execute("INSERT INTO heroes VALUES (99, '{}')")  # uncommitted
        reader = store.open_store(self.dir, create=False)
        try:
            self.assertEqual([r[0] for r in reader.execute("SELECT id FROM heroes")], [1])
        finally:
            reader.close()
        self.db.rollback()

    def test_attrs_counts(self):
        def row(key, has, status):
            return {"key": key, "has_row": has, "tips": {"src": "s", "en": "e", "status": status},
                    "label": {"src": "", "en": "", "status": "empty"}}
        got = build.store_attrs(self.db, [row("A", True, "en"), row("B", True, "miss"), row("C", False, "empty")])
        self.assertEqual(got, (3, 1, 1, 1))
        stored = json.loads(self.db.execute("SELECT json FROM attrs WHERE key='A'").fetchone()[0])
        self.assertNotIn("src", stored["tips"])

    def test_totals(self):
        self.run_build([hero(1), hero(2, 1)])
        rows, stat = build.hero_totals(self.db)
        self.assertEqual((rows, stat["name"]["en"]), (6, 2))


class RebuildOtherPack(Base):
    """`--rebuild --part X` on a cache of another pack clears every part: one pack_hash covers both."""

    def setUp(self):
        super().setUp()
        db = store.open_store(self.dir)
        db.execute("INSERT INTO enemies VALUES (5, '{}')")
        db.execute("INSERT INTO stages (stage) VALUES (5)")
        db.execute("INSERT INTO heroes VALUES (1, '{}')")
        db.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        db.execute("INSERT INTO attrs VALUES ('ATK', '{}')")
        db.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        store.set_meta(db, pack_hash="OLD", engine_digest="e", probe_version=build.PROBE_VERSION,
                       heroes_version=build.HEROES_VERSION, heroes_grid=build.heroes_grid_meta())
        db.commit()
        db.close()

    def run_rebuild(self, part, pack="NEW"):
        seen = {}

        def stub(name):
            def run(args, db, want):
                seen[name] = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                              for t in ("enemies", "stages", "heroes", "hero_stats", "attrs", "replays")}
                return 0
            return run
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value=pack), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch.object(web, "_stages_part", stub("stages")), \
                mock.patch.object(web, "_heroes_part", stub("heroes")), redirect_stderr(err):
            code = web.main(["build", "--dir", str(self.dir), "--part", part, "--rebuild"])
        return code, seen, err.getvalue()

    def test_heroes_part_rebuild_clears_the_stage_rows_of_the_old_pack_too(self):
        code, seen, err = self.run_rebuild("heroes")
        self.assertEqual(code, 0)
        self.assertEqual(seen["heroes"], {"enemies": 0, "stages": 0, "heroes": 0, "hero_stats": 0, "attrs": 0, "replays": 1})
        self.assertIn("clears every part", err)

    def test_stages_part_rebuild_clears_the_hero_rows_of_the_old_pack_too(self):
        code, seen, err = self.run_rebuild("stages")
        self.assertEqual(code, 0)
        self.assertEqual(seen["stages"], {"enemies": 0, "stages": 0, "heroes": 0, "hero_stats": 0, "attrs": 0, "replays": 1})
        self.assertIn("clears every part", err)

    def test_the_same_pack_still_clears_only_the_chosen_part(self):
        code, seen, err = self.run_rebuild("heroes", pack="OLD")
        self.assertEqual(seen["heroes"], {"enemies": 1, "stages": 1, "heroes": 0, "hero_stats": 0, "attrs": 0, "replays": 1})
        self.assertNotIn("clears every part", err)
        code, seen, err = self.run_rebuild("stages", pack="OLD")
        self.assertEqual(seen["stages"]["enemies"], 0)


def args(**kw):
    base = dict(part=None, stage=None, limit=None, hero=None, rebuild=False, dir=None)
    base.update(kw)
    return SimpleNamespace(**base)


class Cli(Base):
    def test_which_part(self):
        self.assertEqual(web._build_part(args()), ("all", None))
        self.assertEqual(web._build_part(args(stage=[1])), ("stages", None))
        self.assertEqual(web._build_part(args(limit=3)), ("stages", None))
        self.assertEqual(web._build_part(args(hero=[1])), ("heroes", None))
        self.assertEqual(web._build_part(args(part="all", stage=[1], hero=[1])), ("all", None))
        for bad in (args(part="heroes", stage=[1]), args(part="heroes", limit=1), args(part="stages", hero=[1]),
                    args(stage=[1], hero=[1])):
            self.assertIsNotNone(web._build_part(bad)[1])

    def test_usage_errors_exit_2_before_anything_opens(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(web.main(["build", "--dir", str(self.dir), "--part", "heroes", "--stage", "5"]), 2)
            self.assertEqual(web.main(["build", "--dir", str(self.dir), "--part", "stages", "--hero", "5"]), 2)
        self.assertFalse((self.dir / "site.db").exists())

    def test_cache_of_another_pack_exits_2(self):
        db = store.open_store(self.dir)
        store.set_meta(db, pack_hash="old", engine_digest="e")
        db.commit()
        db.close()
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value="new"), \
                mock.patch("tools.history.engine_digest", return_value="e"), redirect_stderr(err):
            self.assertEqual(web.main(["build", "--dir", str(self.dir), "--part", "heroes"]), 2)
        self.assertIn("another pack_hash", err.getvalue())

    def heroes_part(self, hs, stat_grid, **kw):
        """Run `_heroes_part` on fakes; (exit code, printed text, db)."""
        db = store.open_store(self.dir)
        self.addCleanup(db.close)
        from gamelab.web import clientlua, heroes
        fake = SimpleNamespace()
        out = io.StringIO()
        with mock.patch("gamelab.names.load_table", return_value=None), \
                mock.patch.object(clientlua, "open_text_runtime", return_value=(fake, (), None)), \
                mock.patch.object(heroes, "hero_rows", return_value=hs), \
                mock.patch.object(heroes, "new_runtime", return_value=fake), \
                mock.patch.object(heroes, "label_rows", return_value=[]), \
                mock.patch.object(heroes, "attr_rows", return_value=[]), \
                mock.patch.object(heroes, "calc", return_value={"attribs": {"ATK": 1}}), \
                mock.patch.object(heroes, "_text", side_effect=lambda lua, text, src: text_of(src) | {"status": "miss"}), \
                mock.patch.object(heroes, "stat_grid", side_effect=lambda lua, tid, q: stat_grid(tid, q)), \
                redirect_stdout(out), redirect_stderr(out):
            code = web._heroes_part(args(**kw), db, {"pack_hash": "p", "engine_digest": "e"})
        return code, out.getvalue(), db

    def test_unknown_hero_exits_2_and_changes_nothing(self):
        db = store.open_store(self.dir)
        db.execute("INSERT INTO heroes VALUES (7, '{}')")
        store.set_meta(db, heroes_version="0", heroes_grid="{}")  # stale: a rebuild would wipe the heroes part
        db.commit()
        db.close()
        code, out, db = self.heroes_part([hero(1)], lambda t, q: grid(None, q), hero=[999])
        self.assertEqual(code, 2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM heroes WHERE id=7").fetchone()[0], 1)
        self.assertEqual(store.get_meta(db)["heroes_version"], "0")
        self.assertNotIn("clearing", out)

    def test_a_client_error_while_reading_labels_or_attributes_exits_1(self):
        from gamelab.web import heroes

        def boom(*a, **k):
            raise ClientError("client broke")
        db = store.open_store(self.dir)
        self.addCleanup(db.close)
        from gamelab.web import clientlua
        fake = SimpleNamespace()
        out = io.StringIO()
        with mock.patch("gamelab.names.load_table", return_value=None), \
                mock.patch.object(clientlua, "open_text_runtime", return_value=(fake, (), None)), \
                mock.patch.object(heroes, "hero_rows", return_value=[hero(1)]), \
                mock.patch.object(heroes, "new_runtime", return_value=fake), \
                mock.patch.object(heroes, "label_rows", return_value=[]), \
                mock.patch.object(heroes, "calc", boom), \
                redirect_stdout(out), redirect_stderr(out):
            code = web._heroes_part(args(), db, {"pack_hash": "p", "engine_digest": "e"})
        self.assertEqual(code, 1)
        self.assertIn("client broke", out.getvalue())

    def test_unknown_hero_exits_2(self):
        code, out, _ = self.heroes_part([hero(1)], lambda t, q: grid(None, q), hero=[999])
        self.assertEqual(code, 2)
        self.assertIn("no such hero: [999]", out)

    def test_no_language_table_says_so_and_every_text_is_miss(self):
        code, out, db = self.heroes_part([hero(1, 1)], lambda t, q: grid(None, q))
        self.assertEqual(code, 0)
        self.assertIn("no language table", out)
        self.assertIn("heroes: 1 of 1 built (errors 0)", out)
        self.assertIn("hero text: name en 0, title en 0, description en 0", out)
        self.assertEqual(json.loads(db.execute("SELECT json FROM heroes").fetchone()[0])["name"]["status"], "miss")

    def test_a_grid_error_exits_1(self):
        def bad(t, q):
            raise ClientError("boom")
        code, out, _ = self.heroes_part([hero(1, 1)], bad)
        self.assertEqual(code, 1)
        self.assertIn("1 x boom", out)


if __name__ == "__main__":
    unittest.main()
