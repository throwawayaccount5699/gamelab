"""gamelab.web.store and gamelab.web.build on invented rows and a fake probe (no engine, no game data)."""
import contextlib
import io
import json
from unittest import mock
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamelab.langdb import build as lang_build, parse, text_key
from gamelab.names import Text
from gamelab.paths import InsideRepoError, REPO_ROOT
from gamelab.web import build, store
from gamelab.web.probe import ProbeError
from tools import web

try:
    from lupa import lua54
except ImportError:  # pragma: no cover
    lua54 = None

CATALOG = {7: {"lines": [{"line": 3, "first": 100, "last": 102, "kind": "regular AFK", "side": "left",
                          "side_tag": "ASSUMED"}]}}


def stages(*ids):
    return [{"id": i, "season": 7, "line": 3, "grp": 1000 + i, "rule": 4, "chapter": 55} for i in ids]


def fake_probe(fail=()):
    calls = []

    def probe(lua, grp, rule):
        calls.append((lua, grp))
        if grp in fail:
            raise ProbeError(f"boom {grp}")
        return {"units": [{"tid": grp}], "squares": {"7": [1, 2]}, "hero_cell_ok": True}
    probe.calls = calls
    return probe


class Counter_:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f"runtime{self.n}"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.db = store.open_store(self.dir)
        self.addCleanup(self.db.close)
        self.out = []


class Store(Base):
    def test_schema_wal_and_version(self):
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        names = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                 if not r[0].startswith("search_")}  # the shadow tables of the FTS5 table
        self.assertEqual(names, {"meta", "stages", "enemies", "names", "coverage", "replays", "heroes", "hero_stats",
                                 "attrs", "hero_skills", "glossary", "synergy", "lore_docs", "lore_plots", "account",
                                 "search"})
        self.assertEqual([r[1] for r in self.db.execute("PRAGMA table_info(search)")], ["kind", "url", "title", "body"])

    def test_fts5_is_available_and_matches_a_prefix_without_accents(self):
        self.db.execute("INSERT INTO search VALUES ('hero', '/hero/1', 'Invented Name', 'The energy of the Cafe')")
        self.assertEqual(self.db.execute("SELECT url FROM search WHERE search MATCH ?", ('"ener"*',)).fetchall(), [("/hero/1",)])
        self.assertEqual(self.db.execute("SELECT url FROM search WHERE search MATCH ?", ('"café"',)).fetchall(), [("/hero/1",)])

    def test_clear_build_empties_the_search_table_and_keeps_its_meta_through_the_stages_clear(self):
        keys = {k: "x" for k in store.SEARCH_META}
        for part, table_empty, meta_kept in ((None, True, False), ("search", True, False), ("stages", False, True)):
            with self.db:
                self.db.execute("DELETE FROM search")
                self.db.execute("INSERT INTO search VALUES ('hero', '/hero/1', 'T', 'B')")
                store.set_meta(self.db, **keys)
            store.clear_build(self.db, part)
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM search").fetchone()[0], 0 if table_empty else 1, part)
            self.assertEqual(set(keys) <= set(store.get_meta(self.db)), meta_kept, part)

    def test_other_user_version_raises_move_aside(self):
        d = Path(self.tmp.name) / "other"
        d.mkdir()
        raw = sqlite3.connect(str(d / "site.db"))
        raw.execute("PRAGMA user_version=8")
        raw.execute("CREATE TABLE x (a)")
        raw.commit()
        raw.close()
        with self.assertRaisesRegex(store.StoreError, "move the file aside"):
            store.open_store(d)

    def old_file(self, d, version, rows=True):
        """A hand-made file of `version` 1 to 6 (the schemas of that version) with a row in a table of each."""
        raw = sqlite3.connect(str(d / "site.db"))
        raw.executescript(store.SCHEMA)
        raw.execute("INSERT INTO meta VALUES ('pack_hash', 'P')")
        if version >= 2:
            raw.executescript(store.HERO_SCHEMA)
            raw.execute("INSERT INTO heroes VALUES (1, '{}')")
        if version >= 3:
            raw.executescript(store.SKILLS_SCHEMA)
        if version >= 4:
            raw.executescript(store.SYNERGY_SCHEMA)
        if version >= 5:
            raw.executescript(store.LORE_SCHEMA)
        if version >= 6:
            raw.executescript(store.ACCOUNT_SCHEMA)
            raw.execute("INSERT INTO account VALUES (1, '{}')")
        raw.execute(f"PRAGMA user_version={version}")
        raw.commit()
        raw.close()

    @staticmethod
    def dump(d):
        raw = sqlite3.connect(str(d / "site.db"))
        try:
            return raw.execute("PRAGMA user_version").fetchone()[0], list(raw.iterdump())
        finally:
            raw.close()

    def test_a_version_6_file_with_rows_keeps_every_row_and_gets_the_search_table(self):
        d = Path(self.tmp.name) / "six"
        d.mkdir()
        self.old_file(d, 6)
        before = self.dump(d)[1]
        db = store.open_store(d)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM search").fetchone()[0], 0)
        db.close()
        after = self.dump(d)[1]
        self.assertTrue(all(line in after for line in before if line.startswith("INSERT")))

    def test_every_version_1_to_6_file_upgrades_to_7_and_without_the_upgrade_serve_and_check_leave_6_alone(self):
        for version in range(1, 7):
            d = Path(self.tmp.name) / f"v{version}"
            d.mkdir()
            self.old_file(d, version)
            db = store.open_store(d, create=False, upgrade=False)  # serve, check, the usage checks
            db.close()
            kept = {1: 5, 2: 5, 3: 5, 4: 5, 5: 5, 6: 6}[version]  # a file below 5 still becomes 5; 5 and 6 are not touched
            self.assertEqual(self.dump(d)[0], kept, version)
            db = store.open_store(d, create=False, upgrade=None)  # build, until its usage checks are over
            db.close()
            self.assertEqual(self.dump(d)[0], kept, version)
            db = store.open_store(d)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7, version)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM search").fetchone()[0], 0)
            db.close()

    def test_a_schema_with_a_module_that_does_not_exist_raises_store_error_and_changes_nothing(self):
        bad = "CREATE VIRTUAL TABLE search USING no_such_module_fts(kind, url, title, body);"
        d = Path(self.tmp.name) / "six"
        d.mkdir()
        self.old_file(d, 6)
        before = self.dump(d)
        with mock.patch.object(store, "SEARCH_SCHEMA", bad), self.assertRaisesRegex(store.StoreError, "FTS5"):
            store.open_store(d)
        self.assertEqual(self.dump(d), before)
        n = Path(self.tmp.name) / "new"
        with mock.patch.object(store, "SEARCH_SCHEMA", bad), self.assertRaisesRegex(store.StoreError, "FTS5"):
            store.open_store(n)
        raw = sqlite3.connect(str(n / "site.db"))
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], 0)
        raw.close()

    def test_inside_repo_refused(self):
        with self.assertRaises(InsideRepoError):
            store.open_store(REPO_ROOT / "tests" / "site-cache")

    def test_stale_names_what_differs_and_new_file_is_not_stale(self):
        self.assertEqual(store.stale(self.db, pack_hash="a", engine_digest="b", probe_version=1), [])
        store.set_meta(self.db, pack_hash="a", engine_digest="b", probe_version=1)
        self.assertEqual(store.stale(self.db, pack_hash="a", engine_digest="b", probe_version=1), [])
        self.assertEqual(store.stale(self.db, pack_hash="z", engine_digest="b", probe_version=1),
                         [("pack_hash", "a", "z")])

    def test_clear_build_keeps_replays(self):
        build.build_stages(self.db, stages(100), CATALOG, fake_probe(), Counter_(), out=self.out.append)
        self.db.execute("INSERT INTO replays VALUES ('k','e','p','kind',1,2.0,3.0,'now')")
        self.db.commit()
        store.clear_build(self.db)
        for t in ("stages", "enemies", "names", "coverage", "meta", "heroes", "hero_stats", "attrs"):
            self.assertEqual(self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0, t)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM replays").fetchone()[0], 1)

    def test_reader_sees_rows_while_a_writer_has_a_transaction_open(self):
        build.build_stages(self.db, stages(100), CATALOG, fake_probe(), Counter_(), out=self.out.append)
        self.db.execute("INSERT INTO enemies VALUES (999, '{}')")  # uncommitted
        reader = store.open_store(self.dir, create=False)
        try:
            self.assertEqual([r[0] for r in reader.execute("SELECT stage FROM enemies")], [100])
        finally:
            reader.close()
        self.db.rollback()


class Stages(Base):
    def run_build(self, probe, new, **kw):
        return build.build_stages(self.db, stages(100, 101, 102), CATALOG, probe, new, out=self.out.append, **kw)

    def test_rows_numbers_and_lineups(self):
        self.assertEqual(self.run_build(fake_probe(), Counter_()), (3, 3, {}))
        self.assertEqual(self.db.execute("SELECT * FROM stages WHERE stage=101").fetchone(),
                         (101, 7, 3, 2, "regular AFK", "left", "ASSUMED", 1101, 4, 55))
        self.assertEqual(json.loads(self.db.execute("SELECT json FROM enemies WHERE stage=102").fetchone()[0])
                         ["units"], [{"tid": 1102}])

    def test_stage_on_no_line_has_no_number(self):
        row = build.stage_record({"id": 5, "season": 7, "line": 9, "grp": 1, "rule": 2, "chapter": None}, CATALOG)
        self.assertEqual(row, (5, 7, 9, None, None, None, None, 1, 2, None))

    def test_resumable_second_run_builds_nothing(self):
        self.run_build(fake_probe(), Counter_())
        p = fake_probe()
        self.assertEqual(self.run_build(p, Counter_()), (3, 3, {}))
        self.assertEqual(p.calls, [])
        self.assertIn("0 to build", self.out)

    def test_stage_and_limit(self):
        p = fake_probe()
        self.assertEqual(self.run_build(p, Counter_(), only={101, 102}, limit=1), (1, 2, {}))
        self.assertEqual([g for _, g in p.calls], [1101])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM stages").fetchone()[0], 3)

    def test_failed_probe_retried_once_on_fresh_runtime_then_counted_not_dropped(self):
        p, new = fake_probe(fail={1101}), Counter_()
        stored, total, errors = self.run_build(p, new)
        self.assertEqual((stored, total, errors), (2, 3, {"boom 1101": 1}))
        used = [lua for lua, g in p.calls if g == 1101]
        self.assertEqual(len(used), 2)
        self.assertNotEqual(used[0], used[1])  # the second try ran on a fresh runtime
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM enemies WHERE stage=101").fetchone()[0], 0)
        # the next run builds it again
        p2 = fake_probe()
        self.assertEqual(self.run_build(p2, Counter_()), (3, 3, {}))
        self.assertEqual([g for _, g in p2.calls], [1101])

    def test_error_text_cut_at_100_characters(self):
        def probe(lua, grp, rule):
            raise ProbeError("x" * 300)
        _, _, errors = build.build_stages(self.db, stages(100), CATALOG, probe, Counter_(), out=self.out.append)
        self.assertEqual(list(errors), ["x" * 100])

    def test_progress_every_500(self):
        many = [{"id": i, "season": 7, "line": 3, "grp": i, "rule": 4, "chapter": None} for i in range(1, 1202)]
        build.build_stages(self.db, many, CATALOG, fake_probe(), Counter_(), out=self.out.append)
        self.assertEqual([o for o in self.out if o.startswith("  ")],
                         ["  500 of 1201 lineups", "  1000 of 1201 lineups"])


class Names(unittest.TestCase):
    TABLE = parse(lang_build([(text_key("甲"), "Quuxa"), (text_key("乙"), "Zed")]))

    def test_file_first_then_table_then_placeholder_and_miss(self):
        rows = [{"id": 1, "name": "a", "cn": "甲"}, {"id": 2, "name": "b", "cn": "乙"},
                {"id": 3, "name": "c", "cn": "丙"}, {"id": 4, "name": "d", "cn": "占位"}, {"id": 5, "name": "e", "cn": ""},
                {"id": 6, "name": "f", "cn": "plain"}]
        got = build.name_rows("unit", rows, Text(self.TABLE, ("占位",)), {"2": "Hand fixed"})
        self.assertEqual([(r[1], r[2], r[3]) for r in got],
                         [(1, "Quuxa", "en"), (2, "Hand fixed", "en"), (3, "丙", "miss"), (4, "占位", "placeholder"),
                          (5, "", "empty"), (6, "plain", "plain")])
        self.assertEqual(got[0][0], "unit")
        self.assertEqual(got[0][4], "a")

    def test_no_language_table_is_miss(self):
        got = build.name_rows("artifact", [{"id": 1, "cn": "甲"}, {"id": 2, "cn": "x"}], None, {})
        self.assertEqual([r[3] for r in got], ["miss", "plain"])

    def test_store_names_counts(self):
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            rows = build.name_rows("unit", [{"id": 1, "name": "a", "cn": "甲"}], Text(self.TABLE), {})
            self.assertEqual(dict(build.store_names(db, "unit", rows)), {"en": 1})
            self.assertEqual(db.execute("SELECT * FROM coverage").fetchall(), [("unit", "en", 1)])
            db.close()


class ZoneGroups(unittest.TestCase):
    """The `zone_groups` meta key (WEB-7 step 1): invented rows and names."""
    TABLE = parse(lang_build([(text_key("甲"), "Vale")]))
    ROWS = [{"id": 5, "season": 101, "cn": "甲"}, {"id": 6, "season": None, "cn": "乙"}, {"id": 7, "season": 108, "cn": "ok"},
            {"id": 8, "season": 108, "cn": ""}]

    def test_names_kept_only_for_shown_statuses_and_no_han_is_stored(self):
        got = json.loads(build.zone_group_meta(self.ROWS, Text(self.TABLE)))
        self.assertEqual(got["5"], {"name": "Vale", "status": "en", "season": 101})
        self.assertEqual(got["6"], {"name": "", "status": "miss", "season": None})
        self.assertEqual(got["7"], {"name": "ok", "status": "plain", "season": 108})
        self.assertEqual(got["8"], {"name": "", "status": "empty", "season": 108})
        self.assertNotRegex(build.zone_group_meta(self.ROWS, Text(self.TABLE)), "[⺀-鿿]")

    def test_no_language_table_is_miss_with_empty_names(self):
        got = json.loads(build.zone_group_meta(self.ROWS, None))
        self.assertEqual([got[k]["status"] for k in ("5", "6", "7", "8")], ["miss", "miss", "plain", "empty"])
        self.assertEqual(got["5"]["name"], "")
        self.assertNotRegex(build.zone_group_meta(self.ROWS, None), "[⺀-鿿]")

    @unittest.skipIf(lua54 is None, "lupa not installed")
    def test_read_zone_groups_and_a_missing_table(self):
        lua = lua54.LuaRuntime()
        lua.execute("""CFG = {ZoneGroup = {[9] = {SeasonType = 3, ZoneGroupName = 'x'}, [2] = {ZoneGroupName = 'y'}, [4] = {SeasonType = 3}}}
          ed = {ConfigMgr = {LoadConfigFile = function() end}, getDataTable = function(n) return CFG[n] end}""")
        self.assertEqual(build.read_zone_groups(lua), [{"id": 2, "season": None, "cn": "y"},
                                                       {"id": 4, "season": 3, "cn": ""}, {"id": 9, "season": 3, "cn": "x"}])
        lua.execute("CFG = {}")
        self.assertEqual(build.read_zone_groups(lua), [])

    def test_no_zone_group_rows_report_and_store_nothing_over_a_good_key(self):
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, zone_groups='{"5": {"name": "Vale", "status": "en", "season": 1}}')
            db.commit()
            with mock.patch("builtins.print") as pr:
                self.assertFalse(build.store_zone_groups(db, [], Text(self.TABLE)))
            self.assertIn("did not load", pr.call_args[0][0])
            self.assertIn("Vale", store.get_meta(db)["zone_groups"])
            self.assertTrue(build.store_zone_groups(db, self.ROWS, Text(self.TABLE)))
            self.assertEqual(sorted(json.loads(store.get_meta(db)["zone_groups"])), ["5", "6", "7", "8"])
            db.close()

    def test_rebuild_of_stages_removes_the_key_and_of_heroes_keeps_it(self):
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, zone_groups="{}")
            db.commit()
            store.clear_build(db, "heroes")
            self.assertEqual(store.get_meta(db).get("zone_groups"), "{}")
            store.clear_build(db, "stages")
            self.assertNotIn("zone_groups", store.get_meta(db))
            db.close()


class Seasons(unittest.TestCase):
    """The `seasons` meta key (WEB-13 step 1): invented rows and names."""
    TABLE = parse(lang_build([(text_key("甲"), "Alpha"), (text_key("乙"), "Beta Run")]))

    @staticmethod
    def row(i, name="x", title="y", open=0, close=0, cc=0):
        return {"id": i, "name_cn": name, "title_cn": title, "open": open, "close": close, "client_close": cc}

    def test_english_kept_and_miss_placeholder_han_stored_empty(self):
        rows = [self.row(1, "甲", "乙"), self.row(2, "丙", "丁")]
        got = json.loads(build.season_meta(rows, 1, Text(self.TABLE)))
        self.assertEqual((got["1"]["name"], got["1"]["name_status"], got["1"]["title"]), ("Alpha", "en", "Beta Run"))
        self.assertEqual((got["2"]["name"], got["2"]["name_status"]), ("", "miss"))
        none = build.season_meta(rows, 1, None)
        self.assertEqual(json.loads(none)["1"]["name"], "")
        self.assertNotRegex(none, "[⺀-鿿]")
        self.assertNotRegex(build.season_meta(rows, 1, Text(self.TABLE)), "[⺀-鿿]")
        with mock.patch.object(Text, "tr", return_value=("宽", "placeholder")):
            ph = json.loads(build.season_meta(rows, 1, Text(self.TABLE)))
        self.assertEqual((ph["1"]["name"], ph["1"]["name_status"]), ("", "placeholder"))

    def test_zero_dates_and_close_before_open_are_not_counted(self):
        rows = [self.row(1, open=0, close=0), self.row(2, open=50, close=40), self.row(3, open=10, close=20)]
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            with mock.patch("builtins.print") as pr:
                self.assertTrue(build.store_seasons(db, rows, 1, None))
            self.assertIn("3 rows", pr.call_args[0][0])
            self.assertTrue(pr.call_args[0][0].endswith("with start and end 1"))
            db.close()

    def test_odd_times_are_stored_as_zero(self):
        rows = [self.row(1, open=1.5, close=-3, cc=True), self.row(2, open="9", close=None, cc=7.0)]
        got = json.loads(build.season_meta(rows, None, None))
        self.assertEqual((got["1"]["open"], got["1"]["close"], got["1"]["client_close"]), (0, 0, 0))
        self.assertEqual((got["2"]["open"], got["2"]["close"], got["2"]["client_close"]), (0, 0, 7))

    @unittest.skipIf(lua54 is None, "lupa not installed")
    def test_read_seasons_skips_bad_keys_and_values_and_missing_table(self):
        lua = lua54.LuaRuntime()
        lua.execute("""CFG = {Season = {[9] = {Name = 'n', SeasonTitle = 't', OpenTs = 5, CloseTs = 'x', ClientCloseTs = true},
                                       [2] = {Name = 4}, ['k'] = {Name = 'z'}, [3] = 'row'}}
          enum = {SeasonType = {Mn = 2}}
          ed = {ConfigMgr = {LoadConfigFile = function() end}, getDataTable = function(n) return CFG[n] end}""")
        rows, main = build.read_seasons(lua)
        self.assertEqual(main, 2)
        self.assertEqual(rows, [{"id": 2, "name_cn": "", "title_cn": "", "open": 0, "close": 0, "client_close": 0},
                                {"id": 9, "name_cn": "n", "title_cn": "t", "open": 5, "close": 0, "client_close": 0}])
        lua.execute("CFG = {}; enum = {}")
        self.assertEqual(build.read_seasons(lua), ([], None))

    def test_no_rows_report_and_leave_a_good_key(self):
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, seasons='{"5": {"name": "Vale"}}')
            db.commit()
            with mock.patch("builtins.print") as pr:
                self.assertFalse(build.store_seasons(db, [], None, None))
            self.assertIn("did not load", pr.call_args[0][0])
            self.assertIn("Vale", store.get_meta(db)["seasons"])
            db.close()

    def test_main_flag(self):
        rows = [self.row(1), self.row(2)]
        self.assertEqual([v["main"] for v in json.loads(build.season_meta(rows, None, None)).values()], [None, None])
        got = json.loads(build.season_meta(rows, 1, None))
        self.assertEqual((got["1"]["main"], got["2"]["main"]), (True, False))

    def test_rebuild_of_stages_removes_the_key_and_of_heroes_keeps_it(self):
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, seasons="{}")
            db.commit()
            store.clear_build(db, "heroes")
            self.assertEqual(store.get_meta(db).get("seasons"), "{}")
            store.clear_build(db, "stages")
            self.assertNotIn("seasons", store.get_meta(db))
            db.close()


class Art(unittest.TestCase):
    """The `art` meta key (WEB-9 step 3): invented rows on a fake config runtime."""

    @staticmethod
    def fake_lua():
        lua = lua54.LuaRuntime()
        lua.execute("""
          T = {Unit = {IconSquare = {[1] = 'ui/a.png', [2] = 'ui/B.png'}, HeroTagID = {[1] = 5}, UnitJob = {[1] = 9}},
               UnitTag = {Icon = {[5] = 'ui/tag.png'}}, Job = {Icon = {[9] = 'ui/job.png'}},
               Fairy = {Icon = {[7] = 'ui/orb.png'}}, Param = {Value = {[3] = 80}}}
          ed = {ConfigMgr = {LoadConfigFile = function() end},
                lookupDataTable = function(t, c, k) return T[t][c][k] end,
                HeroIconConfig = {QualityBg = {[1] = 'ui/q1.png'}, QualityIcon = {[1] = 'ui/s1.png'}}}
          enum = {ParamName = {Knight_MaxLevel = 3}}""")
        return lua

    @unittest.skipIf(lua54 is None, "lupa not installed")
    def test_read_art_uses_the_cards_helpers(self):
        units, fairies, frames, base = build.read_art(self.fake_lua(), [1, 2], [7])
        self.assertEqual(units[1], {"icon": "ui/a.png", "faction": "ui/tag.png", "job": "ui/job.png"})
        self.assertEqual(units[2]["icon"], "ui/B.png")
        self.assertEqual((fairies, frames, base), ({7: "ui/orb.png"}, {1: ("ui/q1.png", "ui/s1.png")}, 80))
        from gamelab.web import art
        got = json.loads(art.art_meta(units, fairies, frames, base))
        self.assertEqual((got["unit"]["2"], got["faction"]["2"], got["fairy"]["7"], got["frame"]["1"]),
                         ("ui/B.png", "", "ui/orb.png", "ui/q1.png"))

    def test_stages_rebuild_clears_and_rewrites_the_key_and_heroes_leaves_it(self):
        from gamelab.web import art
        meta = art.art_meta({1: {"icon": "ui/a.png"}}, {}, {}, 0)
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, art=meta)
            db.commit()
            store.clear_build(db, "heroes")
            self.assertEqual(store.get_meta(db)["art"], meta)
            store.clear_build(db, "stages")
            self.assertNotIn("art", store.get_meta(db))
            store.set_meta(db, art=art.art_meta({1: {"icon": "ui/a.png"}}, {}, {}, 0))  # a second run: same value
            self.assertEqual(store.get_meta(db)["art"], meta)
            db.close()


class CardFiles(unittest.TestCase):
    """WEB-13: the pet flag and the templates beside the card tables; made-up ids and hashes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.captures = self.dir / "streams"
        (self.captures / "one").mkdir(parents=True)

    def templates(self, result=None, error=None, captures=None):
        def read():
            if error:
                raise error
            return result
        path = self.dir / "card_templates.json"
        out = io.StringIO()
        with mock.patch("tools.redraw_cards._templates_reader", return_value=read), contextlib.redirect_stdout(out):
            ok = build.store_card_templates(path, self.dir, captures or self.captures)
        return ok, out.getvalue(), path

    def test_templates_round_trip_with_sorted_keys(self):
        ok, out, path = self.templates({
            "hb": {"hero_slots": [1, 2], "pets": [(901, 1)], "pet_start": (1, 13), "artifact": (77, 3)},
            "ha": {"hero_slots": [3], "pets": [], "pet_start": [13, 12], "artifact": None}})
        self.assertTrue(ok)
        self.assertEqual(out, "card templates: 2 templates from 1 capture folders\n")
        text = path.read_text(encoding="utf-8")
        doc = json.loads(text)
        self.assertEqual(doc, {"version": 1, "templates": {
            "ha": {"hero_slots": [3], "pets": [], "pet_start": [13, 12], "artifact": None},
            "hb": {"hero_slots": [1, 2], "pets": [[901, 1]], "pet_start": [1, 13], "artifact": [77, 3]}}})
        self.assertEqual(text, json.dumps(doc, sort_keys=True))

    def test_templates_failure_keeps_the_good_file(self):
        self.templates({"ha": {"hero_slots": [3], "pets": [], "pet_start": [13, 12], "artifact": None}})
        good = (self.dir / "card_templates.json").read_bytes()
        for kw in ({"error": ValueError("bad frame")}, {"result": {}, "captures": self.dir / "missing"}):
            ok, out, path = self.templates(**kw)
            self.assertFalse(ok)
            self.assertTrue(out.startswith("card templates: not written ("), out)
            self.assertEqual(path.read_bytes(), good)

    def tables(self, **kw):
        def camp(lua, rule):
            if rule == 8:
                raise KeyError(rule)
            return rule == 9
        base = {"unit": {}, "gem": {}, "names": {"unit": {}, "artifact": {}}}
        path = self.dir / "card_tables.json"
        out = io.StringIO()
        with mock.patch("tools.card_tables.read", return_value=base), mock.patch.object(build, "read_std_rules", return_value={}), \
                mock.patch("tools.lineup.use_camp_pet", camp), \
                mock.patch("tools.card_tables.pets_num", lambda lua, rule: 3 if camp(lua, rule) else 0), contextlib.redirect_stdout(out):
            self.assertTrue(build.store_card_tables(path, None, None, self.dir, **kw))
            doc = build.card_tables_doc(None, None, self.dir, **kw)
        return doc, json.loads(path.read_text(encoding="utf-8")), out.getvalue()

    def test_no_rules_writes_an_empty_pets_rule(self):
        doc, stored, out = self.tables()
        self.assertEqual((stored["pets_rule"], stored["pets_num"]), ({}, {}))
        self.assertIn("pets rule: 0 rules, 0 with camp pets", out)

    def test_a_rule_whose_lookup_raises_is_left_out(self):
        doc, stored, out = self.tables(rules=[4, 8, 9])
        self.assertEqual(stored["pets_rule"], {"4": False, "9": True})
        self.assertEqual(stored["pets_num"], {"4": 0, "9": 3})
        self.assertIn("pets rule: 2 rules, 1 with camp pets", out)

    def test_the_document_equals_the_stored_file(self):
        doc, stored, _ = self.tables(rules=[9])
        self.assertEqual(json.loads(json.dumps(doc)), stored)

    def test_the_heroes_part_writes_neither_file(self):
        with mock.patch.object(web, "_setup_work"), mock.patch.object(web, "_unknown_ids", return_value=None), \
                mock.patch.object(web, "_heroes_part", return_value=0), mock.patch.object(web, "_search_part", return_value=0), \
                mock.patch("tools.lineup.pack_hash", return_value="p"), mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch.object(build, "store_card_tables") as tables, mock.patch.object(build, "store_card_templates") as templates:
            self.assertEqual(web.main(["build", "--part", "heroes", "--dir", str(self.dir / "site")]), 0)
        tables.assert_not_called()
        templates.assert_not_called()
        self.assertEqual(list((self.dir / "site").glob("card_*")), [])


class Cli(unittest.TestCase):
    def test_dir_inside_repo_exits_2(self):
        self.assertEqual(web.main(["build", "--dir", str(REPO_ROOT / "tests" / "site-cache")]), 2)
        self.assertFalse((REPO_ROOT / "tests" / "site-cache").exists())


if __name__ == "__main__":
    unittest.main()
