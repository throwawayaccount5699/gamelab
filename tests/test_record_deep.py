"""tools.record_deep on hand-built records (no game data): the every-number rows, the labels, the summary (SIM-19)."""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import packs
from gamelab.sim import host
from tests.test_records import POOL, Base, cls, dn_own, dn_query, record, up_query
from tools import history, record_deep, records


def shape(o):
    return {"result": o.result, "damage": o.damage, "battleSecs": o.battleSecs, "btSvrVersion": o.btSvrVersion,
            "rounds": [{"result": r.result, "damage": r.damage} for r in o.rounds]}


class Deep(Base):
    """A temporary store with the table, `load` to harvest records and `go` to run the check with a fake play."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ)  # main sets GAMELAB_WORK_DIR and the history folder
        p.start()
        self.addCleanup(p.stop)
        self.hist = self.root / "history"
        self.store.close()
        self.store = record_deep.open_store(self.hist)
        self.addCleanup(self.store.close)
        self.log = []

    def load(self, *recs):
        self.run_h(self.folder("c", [up_query(r.id, 2 + i) for i, r in enumerate(recs)],
                               [dn_query(r, 2 + i) for i, r in enumerate(recs)]))

    def play_as(self, result=1, damage=5, version=7, **extra):
        def play(m):
            self.log.append(m)
            return {"result": result, "damage": damage, "battleSecs": 30, "btSvrVersion": version,
                    "rounds": [{"result": 0, "damage": 0}] * len(m.input.rounds), **extra}
        return play

    def boom(self, m):
        self.log.append(m)
        raise RuntimeError("x" * 600)

    def go(self, play=None, digest="d", pack="p", shape=shape, **kw):
        return record_deep.check(self.store, cls("msg.BtRecord"), cls("msg.BtMsg"), play or self.play_as(), shape,
                                 digest, pack, **kw)

    def checks(self):
        return {r[0]: r[1:] for r in self.store.db.execute(
            "SELECT record_id, verdict, same_version, max_version, error FROM record_checks")}

    def deep(self):
        return {r[0]: (r[1], r[2], json.loads(r[3])) for r in self.store.db.execute(
            "SELECT record_id, leaves, differ, diffs FROM record_deep")}

    def summary(self, versions=None, digest="d", pack="p"):
        return record_deep.summary(self.store, digest, pack, versions)

    def six(self):
        """2 equal, 1 exact with a number off, 1 winner, 1 error, 1 never played."""
        self.load(record("a", mode=14), record("b"), record("c", version=90), record("e", mode=96), record("f"),
                  record("g", mode=20))
        self.store.db.execute("DELETE FROM records WHERE record_id = 'g'")
        plays = iter([self.play_as(version=100), self.play_as(version=100), self.play_as(verifySecs=9),
                      self.play_as(damage=6), self.boom])
        self.go(lambda m: next(plays)(m))
        self.run_h(self.root / "streams" / "c")  # stores g again, unplayed

    def cli(self, *argv, play=None):
        """(exit code or SystemExit code, stdout, stderr) of main with a fake engine."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=POOL), \
                mock.patch.object(host, "new_runtime", return_value=object()), mock.patch.object(host, "load"), \
                mock.patch.object(host, "run", side_effect=lambda lua, m: shape_play(m)), \
                mock.patch.object(history, "engine_digest", return_value="d"), \
                mock.patch.object(records.hotfix, "versions", return_value=records.of_pack("p")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = record_deep.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()


def shape_play(m):
    """An engine output equal to `record()`'s in every number, from the message `host.lua_shape` gives; the round inputs
    are echoed as the engine does."""
    return {"result": 1, "damage": 5, "battleSecs": 30, "btSvrVersion": 7,
            "rounds": [{"Input": r, "result": 0, "damage": 0} for r in m["input"]["rounds"]]}


class Check(Deep):
    def test_01_open_store_twice_and_records_open_store(self):
        record_deep.open_store(self.hist).close()
        st = records.open_store(self.hist)
        self.addCleanup(st.close)
        self.assertEqual(st.db.execute("SELECT COUNT(*) FROM record_deep").fetchone()[0], 0)

    def test_02_the_older_check_is_not_disturbed(self):
        self.load(record("a"))
        c = records.check(self.store, cls("msg.BtRecord"), cls("msg.BtMsg"), self.play_as(), "d", "p")
        self.assertEqual((c["checked"], self.checks()["a"][0]), (1, "exact"))

    def test_03_equal_play(self):
        self.load(record("a"))
        self.go()
        self.assertEqual(self.checks()["a"], ("exact", 1, 100, None))
        self.assertEqual(self.deep()["a"], (7, 0, []))  # 3 at the top, 2 per round
        self.assertEqual(self.store.db.execute("SELECT * FROM record_checks").fetchone(),
                         ("a", "d", "p", "exact", 100, 100, 1, 7, 1, 5, 30, None))

    def test_04_exact_with_another_number_off(self):
        self.load(record("a"))
        self.go(self.play_as(verifySecs=9))
        self.assertEqual(self.checks()["a"][0], "exact")
        self.assertEqual(self.deep()["a"], (8, 1, [["verifySecs", 9, None]]))

    def test_05_a_raise_is_error_without_a_deep_row(self):
        self.load(record("a"))
        self.go()
        self.assertEqual(list(self.deep()), ["a"])
        self.go(self.boom, rerun=True)
        self.assertEqual(self.deep(), {})
        verdict, *_, err = self.checks()["a"]
        self.assertEqual((verdict, len(err)), ("error", 500))

    def test_06_second_run_plays_nothing(self):
        self.load(record("a"), record("b"))
        self.assertEqual(self.go()["played"], 2)
        c = self.go()
        self.assertEqual((c["records"], c["played"], c["already"], len(self.log)), (2, 0, 2, 2))

    def test_07_a_row_of_the_older_check_is_played_once(self):
        self.load(record("a"))
        records.check(self.store, cls("msg.BtRecord"), cls("msg.BtMsg"), self.play_as(), "d", "p")
        self.assertEqual([self.go()["played"], self.go()["played"]], [1, 0])
        self.assertEqual(list(self.deep()), ["a"])

    def test_08_error_rows_need_rerun(self):
        self.load(record("a"))
        self.go(self.boom)
        self.assertEqual(self.go()["played"], 0)
        self.assertEqual(self.go(rerun=True)["played"], 1)
        self.assertEqual((self.checks()["a"][0], list(self.deep())), ("exact", ["a"]))

    def test_09_versions(self):
        self.load(record("a"), record("b", version=90), record("c"))
        c = self.go(versions={90})
        self.assertEqual((c["records"], c["played"], len(self.log), list(self.deep())), (1, 1, 1, ["b"]))
        s = self.summary({90})
        self.assertEqual((s["records"], s["equal"], s["by_version"]), (1, 1, {90: [1, 1]}))
        self.assertEqual(self.summary({100})["not_compared"], 2)

    def test_10_refresh_labels(self):
        ids = ("exact", "winner", "no", "error")
        self.load(*(record(i) for i in ids), record("unverifiable", version=90))
        plays = {"error": self.boom, "exact": self.play_as(), "no": self.play_as(result=2),
                 "winner": self.play_as(damage=6), "unverifiable": self.play_as(result=2)}
        order = iter(sorted(plays))
        self.go(lambda m: plays[next(order)](m))
        self.assertEqual({k: v[:3] for k, v in self.checks().items()},
                         {**{i: (i, 1, 100) for i in ids}, "unverifiable": ("unverifiable", 0, 100)})
        self.run_h(self.folder("n", [], [dn_own(record("own", version=200), 9)]))  # a later harvest raises the top
        n = len(self.log)
        self.assertEqual(self.go()["played"], 0)
        self.assertEqual(len(self.log), n)
        want = (1, 5, 30, [])
        got = {"exact": want, "winner": (1, 6, 30, []), "no": (2, 5, 30, []), "unverifiable": (2, 5, 30, []),
               "error": None}
        self.assertEqual({k: v[:3] for k, v in self.checks().items()},
                         {k: (records.verdict_of(got[k], want, False), 0, 200) for k in got})
        self.assertEqual(self.checks()["no"][0], "unverifiable")
        # and back: the record's own version is the top again
        self.assertEqual(record_deep.refresh_labels(self.store.db, "d", "p", 100), 5)
        self.assertEqual({k: v[0] for k, v in self.checks().items()},
                         {k: records.verdict_of(got[k], want, k != "unverifiable") for k in got})
        self.assertEqual(record_deep.refresh_labels(self.store.db, "d", "p", 100), 0)

    def test_the_hotfix_files_records_have_rows_of_their_own(self):
        self.load(record("a"), record("b", version=90))
        pack, modes = records.hotfix.Versions(90, "with", "plain"), []

        def play(m, *mode):
            modes.append(mode)
            return self.play_as()(m)
        self.go(play, pack="plain")
        self.assertEqual((self.go(play, pack=pack)["played"], modes), (1, [(), (), ("auto",)]))
        for table in ("record_checks", "record_deep"):
            rows = self.store.db.execute(f"SELECT record_id, pack_hash FROM {table} ORDER BY 1, 2").fetchall()
            self.assertEqual([tuple(r) for r in rows], [("a", "plain"), ("b", "plain"), ("b", "with")])
        self.assertEqual(self.go(play, pack=pack)["played"], 0)
        s = self.summary(pack=pack)
        self.assertEqual((s["equal"], s["not_compared"]), (2, 0))
        self.assertEqual(record_deep.refresh_labels(self.store.db, "d", pack, 200), 2)

    def test_11_summary(self):
        self.six()
        s = self.summary()
        self.assertEqual(s, {
            "records": 6, "verdicts": {"exact": 3, "winner": 1, "unverifiable": 0, "no": 0, "error": 1},
            "equal": 2, "differ": 2, "differ_exact": 1, "not_compared": 2,
            "by_mode": {14: [1, 1], 17: [1, 2], 96: [0, 1]}, "by_version": {90: [0, 1], 100: [2, 3]},
            "paths": [["damage", 1], ["verifySecs", 1]], "label": [2, 4], "engine_versions": [7, 100]})

    def test_12_lines(self):
        self.six()
        self.assertEqual(record_deep.lines(self.summary()), [
            "checked: exact 3, winner 1, unverifiable 0, no 0, error 1; sum 5 of 6 stored records",
            "every number: 2 of 6 stored records equal; 2 differ (1 of them exact); 2 not compared",
            "every number by mode: 14: 1 of 1, 17: 1 of 2, 96: 0 of 1",
            "every number by server version: 90: 0 of 1, 100: 2 of 3",
            "most common differing numbers: damage in 1 records, verifySecs in 1 records",
            "version label: engine 7, 100; equal 2 of 4"])
        self.assertEqual(record_deep.lines(self.summary(digest="other"))[2:], [
            "every number by mode: none", "every number by server version: none",
            "most common differing numbers: none", "version label: engine none; equal 0 of 0"])

    def test_13_diffs_are_capped(self):
        self.load(record("a"))
        self.go(self.play_as(**{f"k{i}": 1 for i in range(150)}))
        _, differ, diffs = self.deep()["a"]
        self.assertEqual((differ, len(diffs)), (150, 100))

    def test_14_a_dict_value_is_stored_by_type_name(self):
        self.load(record("a"))
        self.go(self.play_as(verifySecs={1: 2, "a": 3}), shape=lambda o: {**shape(o), "verifySecs": 5})
        self.assertEqual(self.deep()["a"][2], [["verifySecs", "dict", 5]])

    def test_15_other_digest_or_pack_is_not_counted(self):
        self.load(record("a"))
        self.go()
        for kw in ({"digest": "x"}, {"pack": "x"}):
            s = self.summary(**kw)
            self.assertEqual((s["records"], sum(s["verdicts"].values()), s["equal"], s["not_compared"], s["label"]),
                             (1, 0, 0, 1, [0, 0]))

    def test_16_paths_drop_the_index_and_count_once_per_record(self):
        self.load(record("a", rounds=4), record("b", rounds=4))

        def play(m):
            out = self.play_as()(m)
            out["rounds"] = [{"x": 1} if i in (0, 3) else {} for i in range(4)]
            return out
        self.go(play)
        self.assertEqual(self.deep()["a"][1], 2)
        self.assertEqual(self.summary()["paths"], [["rounds[].x", 2]])

    def test_17_main(self):
        new = self.root / "new"
        rc, out, _ = self.cli("--dir", str(new), "check")
        self.assertEqual((rc, out.splitlines()), (0, ["records: 0", "played: 0", "already: 0"]))
        self.assertFalse(new.exists())
        self.load(record("a"))
        rc, out, _ = self.cli("--dir", str(self.hist), "check", "--bt-version", "55")
        self.assertEqual((rc, out), ("no stored record of bt_version [55]; stored: [100]", ""))
        rc, _, err = self.cli("--dir", str(self.hist), "check", "--bt-version", "x")
        self.assertEqual(rc, 2)
        self.assertIn("--bt-version", err)
        rc, out, _ = self.cli("--dir", str(self.hist), "check")
        self.assertEqual((rc, out.splitlines()[:5]), (0, [
            "records: 1", "played: 1", "already: 0",
            "checked: exact 1, winner 0, unverifiable 0, no 0, error 0; sum 1 of 1 stored records",
            "every number: 1 of 1 stored records equal; 0 differ (0 of them exact); 0 not compared"]))
        with mock.patch.object(host, "available", return_value=False), self.assertRaises(SystemExit) as cm:
            record_deep.main(["--dir", str(self.hist), "check"])
        self.assertIn("no decoded pack in", str(cm.exception))

    def test_18_both_rows_or_none(self):
        self.load(record("a"))
        real = self.store.db

        class Failing:
            def __getattr__(self, name):
                return getattr(real, name)

            def execute(self, sql, *a):
                if sql.startswith("INSERT OR REPLACE INTO record_checks"):
                    raise sqlite3.OperationalError("disk I/O error")
                return real.execute(sql, *a)
        self.store.db = Failing()
        with self.assertRaises(sqlite3.OperationalError):
            self.go()
        self.store.db = real
        self.assertEqual((self.deep(), self.checks(), real.in_transaction), ({}, {}, False))


class Order(Deep):
    def ids(self):
        """The ids of the played records in play order (`load_n` gives each its own seed)."""
        return [self.by_seed[m.data.seed] for m in self.log]

    def load_n(self, *specs):
        recs = []
        for i, (rid, kw) in enumerate(specs):
            r = record(rid, **kw)
            r.data.seed = 1000 + i
            recs.append(r)
        self.by_seed = {r.data.seed: r.id for r in recs}
        self.load(*recs)

    def four(self):
        """`a`, `b` and `d` exercise the same things, `c` another mode and hero. Returns (cover, rest)."""
        self.load_n(("a", {}), ("b", {}), ("c", {"mode": 20, "hero": 12}), ("d", {}))
        return ["a", "c"], sorted(["b", "d"], key=record_deep._id_hash)

    def test_01_shard_of(self):
        ids = [f"id{i}" for i in range(200)]
        got = [record_deep.shard_of(i, 7) for i in ids]
        self.assertEqual(set(got), set(range(7)))
        self.assertEqual(got, [record_deep.shard_of(i, 7) for i in ids])
        self.assertEqual({record_deep.shard_of(i, 1) for i in ids}, {0})

    def test_02_shards_play_every_record_once(self):
        self.load_n(*((f"r{i}", {}) for i in range(12)))
        cs = [self.go(shard=(i, 3)) for i in (1, 2, 3)]
        self.assertEqual(sorted(self.ids()), sorted(f"r{i}" for i in range(12)))
        self.assertEqual((sum(c["records"] for c in cs), sum(c["played"] for c in cs)), (12, 12))

    def test_03_bad_shards(self):
        for bad in ("0/3", "4/3", "3", "a/b", "1/0", "1/65"):
            rc, _, err = self.cli("--dir", str(self.hist), "check", "--shard", bad)
            self.assertEqual(rc, 2, bad)
            self.assertIn("--shard", err)

    def test_04_things(self):
        units = json.dumps([["hero", 11, 1, None], ["pet", 31, 2, None], ["sub", 21, 3, 11]])
        fixed = {("mode", 17), ("version", 100), ("backstage", 1), ("teams", 2)}
        self.assertEqual(record_deep.things(17, 100, 1, 2, units, 7),
                         fixed | {("hero", 11), ("pet", 31), ("sub", 21), ("artifact", 7)})
        for none in (0, None):
            self.assertEqual(record_deep.things(17, 100, 1, 2, "[]", none), fixed)

    def test_05_cover_order(self):
        cover, rest = record_deep.cover_order({"D": {1}, "C": {4}, "B": {3, 4}, "A": {1, 2, 3}})
        self.assertEqual((cover, rest), (["A", "B"], sorted("CD", key=record_deep._id_hash)))
        self.assertEqual(record_deep.cover_order({"y": {1, 2}, "x": {1, 2}}), (["x"], ["y"]))
        self.assertEqual(record_deep.cover_order({}), ([], []))

    def test_06_the_cover_is_played_first(self):
        cover, rest = self.four()
        c = self.go(order="cover")
        self.assertEqual(self.ids(), cover + rest)
        self.assertEqual((c["cover"], c["things"]), (2, 8))  # 2 modes, 2 heroes, version, backstage, teams, artifact

    def test_07_cover_only(self):
        cover, _ = self.four()
        self.assertEqual(self.go(cover_only=True)["played"], 2)
        self.assertEqual(self.ids(), cover)
        self.assertEqual(self.go(cover_only=True)["played"], 0)
        self.assertEqual(self.go(cover_only=True, rerun=True)["played"], 2)
        self.assertEqual(self.ids(), cover * 2)

    def test_08_a_checked_cover_record_is_not_played(self):
        cover, rest = self.four()
        self.go(cover_only=True)
        self.store.db.execute("DELETE FROM record_checks WHERE record_id = 'c'")
        self.log.clear()
        c = self.go(order="cover")
        self.assertEqual(self.ids(), ["c"] + rest)
        self.assertEqual((c["cover"], c["already"]), (len(cover), 1))

    def test_09_cover_flags_of_main(self):
        self.four()
        rc, _, err = self.cli("--dir", str(self.hist), "check", "--order", "id", "--cover-only")
        self.assertEqual(rc, 2)
        self.assertIn("--cover-only", err)
        rc, out, _ = self.cli("--dir", str(self.hist), "check", "--cover-only")
        self.assertEqual((rc, out.splitlines()[:4]), (0, ["records: 4", "played: 2", "already: 0",
                                                          "cover: 2 records cover 8 things"]))
        self.assertNotIn("cover:", self.cli("--dir", str(self.hist), "check")[1])

    def test_10_id_order(self):
        self.load_n(("c", {}), ("a", {"mode": 20}), ("b", {}))
        self.go()
        self.assertEqual(self.ids(), ["a", "b", "c"])


class Store(unittest.TestCase):
    """`all` and `summary` on a work folder with made pack folders, SQL rows and `run_children` patched."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        self.work = Path(t.name) / "afk-work"
        self.hist = self.work / "history"
        self.work.mkdir()
        for p in (mock.patch.object(packs, "BY_BT_VERSION", {6: "v6"}), mock.patch.dict(os.environ),
                  mock.patch.object(history, "engine_digest", return_value="d")):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop(history.HISTORY_ENV, None)
        self.jobs = []

    def make(self, name):
        d = packs.folder(name, self.work)
        (d / "igame" / "Src").mkdir(parents=True)
        (d / "igame" / "Pb").mkdir(parents=True)
        (d / "keys").mkdir()
        for f in ("igame/Src/game_base.luae", "igame/Pb/igame.pbe", "keys/request.key"):
            (d / f).write_bytes(b"k")
        (d / "igame" / "manifest.json").write_text(f'{{"n": "{name}"}}', encoding="utf-8", newline="\n")
        return packs.manifest_hash(d)

    def put(self, *rows, table=True):
        """Rows (record_id, bt_version, pack hash or None for no check, verdict, diffs, mode or 17)."""
        with (record_deep.open_store if table else records.open_store)(self.hist) as st:
            for rid, ver, pack, verdict, diffs, *mode in rows:
                st.db.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (rid, 99, ver, 1, *(mode or [17]), 7, 3, 4, 1, 0, "[]", None, 1, 5, 30, "x"))
                if pack is not None:
                    st.db.execute("INSERT INTO record_checks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                  (rid, "d", pack, verdict, ver, 9, 0, 6, 1, 5, 30, None))
                    if table:
                        st.db.execute("INSERT INTO record_deep VALUES (?,?,?,?,?,?)",
                                      (rid, "d", pack, 20, len(diffs), json.dumps(diffs)))

    def run_main(self, *argv, rcs=None):
        """(exit code, output lines); the children's jobs go to self.jobs, their exit codes from `rcs` {shard: code}."""
        def fake(jobs):
            self.jobs += jobs
            return [(rcs or {}).get(j[2][j[2].index("--shard") + 1], 0) for j in jobs]
        out = io.StringIO()
        with mock.patch.object(record_deep, "run_children", fake), contextlib.redirect_stdout(out):
            rc = record_deep.main([*argv, "--work", str(self.work)])
        self.assertNotIn(self.tmp, out.getvalue())
        return rc, out.getvalue().splitlines()

    ZEROS = ["engine d", "0 of 0 stored records reproduce exactly", "0 of 0 stored records equal in every number",
             "differ 0 (0 of them exact)", "most common differing numbers: none",
             "checked 0 of 0 on this engine; not checked 0", "version label: equal 0 of 0"]

    def two_packs(self):
        self.make("hotupdate")
        self.make("v6")
        self.put(*((f"r{i}", v, None, None, None) for i, v in enumerate((5, 7, 7, 6, 6))))

    def test_01_children_per_pack(self):
        self.two_packs()
        rc, out = self.run_main("all", "--jobs", "2")
        self.assertEqual((rc, out[:2]), (0, ["pack hotupdate: 3 stored records, 2 processes",
                                             "pack v6: 2 stored records, 2 processes"]))
        want = []
        for name, versions in (("hotupdate", ["--bt-version", "5", "--bt-version", "7"]), ("v6", ["--bt-version", "6"])):
            for i in (1, 2):
                want.append((name, packs.folder(name, self.work),
                             ["--dir", str(self.hist.resolve()), "check", "--order", "cover", "--shard", f"{i}/2",
                              *versions], self.work.resolve() / "logs" / "record_deep" / f"{name}-{i}of2.log"))
        self.assertEqual(self.jobs, want)

    def test_02_no_more_children_than_records(self):
        self.make("hotupdate")
        self.make("v6")
        self.put(*((f"r{i}", v, None, None, None) for i, v in enumerate((7, 7, 7, 6))))
        self.run_main("all", "--jobs", "8")
        self.assertEqual([(j[0], j[2][j[2].index("--shard") + 1]) for j in self.jobs],
                         [("hotupdate", "1/3"), ("hotupdate", "2/3"), ("hotupdate", "3/3"), ("v6", "1/1")])

    def test_03_a_pack_without_records(self):
        self.make("hotupdate")
        self.make("v6")
        self.put(("a", 7, None, None, None))
        rc, out = self.run_main("all")
        self.assertEqual((rc, [j[0] for j in self.jobs]), (0, ["hotupdate"]))
        self.assertFalse([x for x in out if "v6" in x])

    def test_04_a_missing_pack(self):
        self.make("hotupdate")
        self.put(("a", 7, None, None, None), ("b", 6, None, None, None))
        rc, out = self.run_main("all")
        self.assertEqual((rc, [j[0] for j in self.jobs]), (1, ["hotupdate"]))
        self.assertIn("pack v6: MISSING (packs/v6 in the work folder); 1 stored records not checked", out)

    def test_05_a_child_that_fails(self):
        self.two_packs()
        rc, out = self.run_main("all", "--jobs", "2", rcs={"2/2": 3})
        self.assertEqual(rc, 1)
        self.assertIn("pack hotupdate shard 2/2: exit 3 (log hotupdate-2of2.log)", out)
        self.assertEqual(out[-1], "version label: equal 0 of 0")

    def test_06_flags_reach_every_child(self):
        self.two_packs()
        self.run_main("all", "--jobs", "2", "--cover-only", "--rerun")
        self.assertEqual([j[2][-2:] for j in self.jobs], [["--cover-only", "--rerun"]] * 4)

    def test_07_a_record_counts_on_its_own_pack(self):
        hot, v6 = self.make("hotupdate"), self.make("v6")
        self.put(("a", 6, hot, "exact", []), ("b", 6, v6, "exact", []))
        _, out = self.run_main("summary")
        self.assertIn(f"pack v6 {v6}: exact 1 of 2; every number 1 of 2; not checked 1", out)
        self.assertIn("checked 1 of 2 on this engine; not checked 1", out)

    def test_08_no_store_and_no_table(self):
        for cmd in ("summary", "all"):
            self.assertEqual(self.run_main(cmd), (0, self.ZEROS))
        self.assertEqual((self.jobs, list(self.work.iterdir())), ([], []))
        hot = self.make("hotupdate")
        self.put(("a", 7, hot, "exact", []), table=False)
        rc, out = self.run_main("summary")
        self.assertEqual((rc, out[1:4]), (0, [f"pack hotupdate {hot}: exact 1 of 1; every number 0 of 1; not checked 0",
                                              "1 of 1 stored records reproduce exactly",
                                              "0 of 1 stored records equal in every number"]))

    def test_09_summary_does_not_write(self):
        for table in (False, True):
            self.put((f"r{table}", 7, "x", "exact", []), table=table)
            db = self.hist / "battles.db"
            before = (db.stat().st_size, db.stat().st_mtime_ns, db.read_bytes())
            self.run_main("summary")
            self.assertEqual((db.stat().st_size, db.stat().st_mtime_ns, db.read_bytes()), before)
            self.assertEqual([p.name for p in self.hist.iterdir() if p.is_file()], ["battles.db"])

    def test_10_bad_jobs(self):
        for bad in ("0", "65", "x"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                record_deep.main(["all", "--jobs", bad, "--work", str(self.work)])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("--jobs", err.getvalue())

    def test_11_no_path_is_printed(self):
        self.make("hotupdate")  # v6 is missing, a child fails: every kind of line; run_main asserts each output too
        self.put(("a", 7, None, None, None), ("b", 6, None, None, None))
        _, out = self.run_main("all", rcs={"1/1": 3})
        self.assertEqual(len([x for x in out if "MISSING" in x or "exit 3" in x]), 2)
        self.assertNotIn(self.tmp, "\n".join(out))
        self.assertFalse([x for x in out if str(self.work.resolve()) in x])

    def test_12_the_totals(self):
        hot, v6 = self.make("hotupdate"), self.make("v6")
        self.put(("a", 7, hot, "exact", []), ("b", 7, hot, "exact", []), ("d", 6, v6, "exact", []),
                 ("c", 5, hot, "exact", [["rounds[3].damage", 1, 2], ["rounds[0].damage", 1, 2]]))
        self.assertEqual(self.run_main("summary"), (0, [
            "engine d",
            f"pack hotupdate {hot}: exact 3 of 3; every number 2 of 3; not checked 0",
            f"pack v6 {v6}: exact 1 of 1; every number 1 of 1; not checked 0",
            "4 of 4 stored records reproduce exactly",
            "3 of 4 stored records equal in every number",
            "differ 1 (1 of them exact); by mode: 17: 1; by server version: 5: 1",
            "most common differing numbers: rounds[].damage in 1 records",
            "checked 4 of 4 on this engine; not checked 0",
            "version label: equal 1 of 4"]))

    def test_13_the_differ_line_by_mode_and_version(self):
        hot, v6 = self.make("hotupdate"), self.make("v6")
        off = [["damage", 1, 2]]
        self.put(("a", 7, hot, "exact", [], 94), ("b", 7, hot, "exact", off, 94), ("c", 7, hot, "winner", off, 20),
                 ("d", 6, v6, "exact", off, 94), ("e", 6, v6, "exact", [], 20))
        line = "differ 3 (2 of them exact); by mode: 94: 2, 20: 1; by server version: 7: 2, 6: 1"
        for cmd in ("summary", "all"):
            self.assertIn(line, self.run_main(cmd)[1])

    def test_14_a_child_gets_its_packs_work_folder(self):
        log = Path(self.tmp) / "x.log"
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": "other"}), \
                mock.patch.object(record_deep.subprocess, "run", return_value=mock.Mock(returncode=3)) as run:
            self.assertEqual(record_deep.run_children([("v6", self.work / "packs" / "v6", ["check"], log)]), [3])
        self.assertEqual(run.call_args.kwargs["env"]["GAMELAB_WORK_DIR"], str(self.work / "packs" / "v6"))


if __name__ == "__main__":
    unittest.main()
