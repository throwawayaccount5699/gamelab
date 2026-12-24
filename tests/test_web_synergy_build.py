"""The version-4 store and the synergy build part (WEB-3 step 4) on a hand-built history store with invented ids."""
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from gamelab.web import build, store
from tests.test_synergy import H7, Store
from tests.test_web_heroes_build import V1, args
from tools import web

TABLES = ("stages", "enemies", "heroes", "hero_stats", "attrs", "hero_skills", "glossary", "names", "coverage",
          "replays", "meta")


def digest(db, table):
    h = hashlib.sha256()
    for row in db.execute(f"SELECT * FROM {table} ORDER BY 1, 2"):
        h.update(repr(row).encode())
    return h.hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.dir = root / "web"
        self.hist = root / "history"
        self.hist.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(self.hist)}))

    def history(self, stages=("100", "101")):
        s = Store(self.hist)
        for i, st in enumerate(stages):
            s.search(st, "r1", H7, 5, lambda t, i=i: 101 in t and (i == 0 or 102 in t))
        s.commit()

    def seed(self, pack="p"):
        db = store.open_store(self.dir)
        db.execute("INSERT INTO enemies VALUES (5, '{}')")
        db.execute("INSERT INTO stages (stage) VALUES (5)")
        db.execute("INSERT INTO heroes VALUES (1, '{}')")
        db.execute("INSERT INTO hero_stats VALUES (1, 1, '{}')")
        db.execute("INSERT INTO hero_skills VALUES (1, '{}')")
        db.execute("INSERT INTO glossary VALUES ('k', '{}')")
        db.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        db.execute("INSERT INTO synergy VALUES ('summary', '{\"old\": 1}')")
        store.set_meta(db, pack_hash=pack, engine_digest="e", heroes_version="9", synergy_version="0")
        db.commit()
        return db

    def run_main(self, *argv, pack="p", parts=None):
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value=pack), \
                mock.patch("tools.history.engine_digest", return_value="e"), redirect_stderr(err), redirect_stdout(err):
            for name, code in (parts or {}).items():
                self.enterContext(mock.patch.object(web, name, lambda a, d, w, code=code: code))
            code = web.main(["build", "--dir", str(self.dir), *argv])
        return code, err.getvalue()

    def counts(self):
        db = store.open_store(self.dir)
        try:
            return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES + ("synergy",)}
        finally:
            db.close()

    def keys(self):
        db = store.open_store(self.dir)
        try:
            return [r[0] for r in db.execute("SELECT key FROM synergy ORDER BY key")]
        finally:
            db.close()


class Upgrade(Base):
    def test_version_3_keeps_every_row_and_gains_the_table(self):
        self.dir.mkdir()
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.executescript(V1 + store.HERO_SCHEMA + store.SKILLS_SCHEMA)
        raw.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        raw.execute("INSERT INTO enemies VALUES (5, '{}')")
        raw.execute("INSERT INTO heroes VALUES (1, '{}')")
        raw.execute("INSERT INTO hero_skills VALUES (1, '{}')")
        raw.execute("INSERT INTO glossary VALUES ('k', '{}')")
        raw.execute("INSERT INTO meta VALUES ('pack_hash', 'p')")
        raw.execute("PRAGMA user_version=3")
        raw.commit()
        before = {t: digest(raw, t) for t in TABLES}
        raw.close()
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual({t: digest(db, t) for t in TABLES}, before)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM synergy").fetchone()[0], 0)
        db.close()

    def test_a_failed_upgrade_leaves_version_3(self):
        self.dir.mkdir()
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.executescript(V1 + store.HERO_SCHEMA + store.SKILLS_SCHEMA)
        raw.execute("CREATE TABLE synergy (x)")  # in the way
        raw.execute("PRAGMA user_version=3")
        raw.commit()
        raw.close()
        with self.assertRaises(sqlite3.OperationalError):
            store.open_store(self.dir)
        raw = sqlite3.connect(str(self.dir / "site.db"))
        self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0], 3)
        raw.close()


class Build(Base):
    def test_the_build_stores_summary_and_pools_and_meta_and_reads_the_store_read_only(self):
        self.history()
        stat = os.stat(self.hist / "battles.db")
        code, out = self.run_main("--part", "synergy")
        self.assertEqual(code, 0, out)
        self.assertIn("complete searches: 2 over 2 stages", out)
        keys = self.keys()
        self.assertEqual(keys[0], "pool/" + hashlib.sha256(",".join(map(str, H7)).encode()).hexdigest()[:12])
        self.assertEqual(keys[1:], ["squares", "summary"])
        self.assertEqual(build.pool_key(reversed(H7)), keys[0])
        db = store.open_store(self.dir)
        sq = json.loads(db.execute("SELECT json FROM synergy WHERE key='squares'").fetchone()[0])
        db.close()
        self.assertEqual((sq["complete"], sq["front"], sq["chance"]), (0, [0, 0, 0, 0], [0.0, 0.0, 0.0, 0.0]))
        db = store.open_store(self.dir)
        meta = store.get_meta(db)
        db.close()
        self.assertEqual(meta["synergy_store"], f"{stat.st_size}:{stat.st_mtime_ns}")
        self.assertNotIn("pack_hash", meta)  # the synergy part stamps no pack or engine
        after = os.stat(self.hist / "battles.db")
        self.assertEqual((after.st_size, after.st_mtime_ns), (stat.st_size, stat.st_mtime_ns))

    def test_a_second_build_replaces_never_appends(self):
        self.history()
        self.run_main("--part", "synergy")
        first = self.counts()
        code, _ = self.run_main("--part", "synergy")
        self.assertEqual((code, self.counts()), (0, first))
        (self.hist / "battles.db").unlink()
        self.history(("100", "101", "102"))
        self.run_main("--part", "synergy")
        db = store.open_store(self.dir)
        n = db.execute("SELECT json FROM synergy WHERE key='summary'").fetchone()[0]
        db.close()
        self.assertIn('"stages": 3', n)
        self.assertEqual(self.counts()["synergy"], first["synergy"])

    def test_a_failing_measurement_leaves_the_old_rows_and_exits_1(self):
        self.history()
        self.seed().close()
        with mock.patch("tools.synergy.measure", side_effect=sqlite3.DatabaseError("boom")):
            code, out = self.run_main("--part", "synergy")
        self.assertEqual(code, 1)
        self.assertIn("old rows stay", out)
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("SELECT json FROM synergy").fetchall(), [('{"old": 1}',)])
        db.close()


class Usage(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(web, "_search_part", return_value=0))  # this fixture's rows are not real documents: the index step has its own tests

    def test_no_history_store_exits_2_and_clears_nothing(self):
        self.seed().close()
        before = self.counts()
        for extra in ((), ("--rebuild",)):
            code, out = self.run_main("--part", "synergy", *extra)
            self.assertEqual(code, 2)
            self.assertIn("no history store", out)
        self.assertEqual(self.counts(), before)

    def test_all_without_a_store_is_skipped_and_keeps_the_exit_code(self):
        self.seed().close()
        for stage_code in (0, 1):
            code, out = self.run_main(parts={"_stages_part": stage_code, "_heroes_part": 0, "_skills_part": 0, "_lore_part": 0})
            self.assertEqual(code, stage_code)
            self.assertIn("synergy: no history store, skipped", out)

    def test_stage_limit_and_hero_with_the_synergy_part_exit_2_and_clear_nothing(self):
        self.history()
        self.seed().close()
        before = self.counts()
        for extra in (("--stage", "5"), ("--limit", "1"), ("--hero", "1")):
            code, out = self.run_main("--part", "synergy", "--rebuild", *extra)
            self.assertEqual(code, 2, extra)
            self.assertIn("takes no", out)
        self.assertEqual(self.counts(), before)
        self.assertIsNotNone(web._build_part(args(part="synergy"))[0])
        self.assertIsNotNone(web._build_part(args(part="synergy", hero=[1]))[1])

    def test_a_cache_of_another_pack_works_without_rebuild_and_never_writes_pack_hash(self):
        self.history()
        self.seed(pack="OLD").close()
        before = self.counts()
        code, out = self.run_main("--part", "synergy", pack="NEW")
        self.assertEqual(code, 0, out)
        after = self.counts()
        self.assertEqual({k: v for k, v in after.items() if k not in ("synergy", "meta")},
                         {k: v for k, v in before.items() if k not in ("synergy", "meta")})
        db = store.open_store(self.dir)
        meta = store.get_meta(db)
        db.close()
        self.assertEqual((meta["pack_hash"], meta["engine_digest"]), ("OLD", "e"))


class Rebuild(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(web, "_search_part", return_value=0))  # this fixture's rows are not real documents: the index step has its own tests

    def test_rebuild_of_the_synergy_part_clears_only_that_part(self):
        self.history()
        self.seed().close()
        before = self.counts()
        code, out = self.run_main("--part", "synergy", "--rebuild")
        self.assertEqual(code, 0, out)
        after = self.counts()
        self.assertEqual({t: after[t] for t in TABLES if t != "meta"}, {t: before[t] for t in TABLES if t != "meta"})
        self.assertGreater(after["synergy"], 0)
        db = store.open_store(self.dir)
        meta = store.get_meta(db)
        db.close()
        self.assertEqual((meta["pack_hash"], meta["heroes_version"]), ("p", "9"))
        self.assertNotIn('"old"', str(self.keys()))

    def test_rebuild_on_another_pack_clears_only_synergy_and_writes_no_pack_hash(self):
        self.history()
        self.seed(pack="OLD").close()
        before = self.counts()
        code, out = self.run_main("--part", "synergy", "--rebuild", pack="NEW")
        self.assertEqual(code, 0, out)
        self.assertNotIn("clears every part", out)
        after = self.counts()
        self.assertEqual({k: v for k, v in after.items() if k not in ("synergy", "meta")},
                         {k: v for k, v in before.items() if k not in ("synergy", "meta")})
        self.assertNotIn('"old"', str(self.keys()))
        db = store.open_store(self.dir)
        meta = store.get_meta(db)
        db.close()
        self.assertEqual(meta["pack_hash"], "OLD")

    def test_a_failed_measurement_under_rebuild_keeps_the_old_rows(self):
        self.history()
        self.seed().close()
        with mock.patch("tools.synergy.measure", side_effect=sqlite3.DatabaseError("boom")):
            code, out = self.run_main("--part", "synergy", "--rebuild")
        self.assertEqual(code, 1)
        self.assertIn("old rows stay", out)
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("SELECT json FROM synergy").fetchall(), [('{"old": 1}',)])
        self.assertEqual(store.get_meta(db)["synergy_version"], "0")
        db.close()

    def test_all_with_rebuild_clears_the_other_parts_but_a_failed_measurement_keeps_the_synergy_rows(self):
        self.history()
        self.seed(pack="OLD").close()
        with mock.patch("tools.synergy.measure", side_effect=sqlite3.DatabaseError("boom")):
            code, out = self.run_main("--rebuild", pack="NEW", parts={"_stages_part": 0, "_heroes_part": 0, "_skills_part": 0, "_lore_part": 0})
        self.assertEqual(code, 1)
        c = self.counts()
        self.assertEqual((c["synergy"], c["enemies"], c["heroes"], c["replays"]), (1, 0, 0, 1))
        db = store.open_store(self.dir)
        self.assertEqual(db.execute("SELECT json FROM synergy").fetchall(), [('{"old": 1}',)])
        self.assertEqual(store.get_meta(db)["synergy_version"], "0")
        db.close()

    def test_the_stages_rebuild_keeps_the_synergy_rows_and_meta(self):
        self.seed().close()
        db = store.open_store(self.dir)
        store.set_meta(db, synergy_store="1:2")
        db.commit()
        store.clear_build(db, "stages")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM synergy").fetchone()[0], 1)
        self.assertEqual(store.get_meta(db)["synergy_store"], "1:2")
        store.clear_build(db, "synergy")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM synergy").fetchone()[0], 0)
        self.assertNotIn("synergy_store", store.get_meta(db))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM enemies").fetchone()[0], 0)  # cleared by the stages call
        db.close()

    def test_the_synergy_part_and_the_store_load_no_lupa(self):
        import subprocess
        import sys
        code = ("import sys; import gamelab.web.store, gamelab.web.build, tools.synergy; "
                "sys.exit(1 if 'lupa' in sys.modules else 0)")
        repo = Path(__file__).resolve().parent.parent
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=repo).returncode, 0)


if __name__ == "__main__":
    unittest.main()
