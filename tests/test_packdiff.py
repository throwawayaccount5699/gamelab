"""SIM-20: `tools.packdiff` on made-up packs in a temporary folder."""
import contextlib
import hashlib
import io
import json
import os
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from gamelab import hotfix, packs, packscope, paths
from gamelab.sim import host
from tests.test_hotfix import adopt
from tools import history, history_replay, packdiff, packtrace

FILES = {"Src/game_base.luae": "base", "Pb/igame.pbe": "schema", "Config/A.luae": "a", "Config/B.luae": "b",
         "Src/Battle/C.luae": "c", "Src/UI/View.luae": "view", "Tolua/t.luae": "t"}


IN_USE = "afk-work-hotupdate"  # packs.folder("hotupdate") beside the work folder


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        (self.top / "work").mkdir()
        self.hist = self.top / "history"
        patch = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.top / "work"),
                                             "GAMELAB_HISTORY_DIR": str(self.hist)})
        patch.start()
        self.addCleanup(patch.stop)

    def pack(self, name, files=FILES, rows=None, **more):
        """A work folder with a decoded pack; `rows` replaces the manifest's entries."""
        root = self.top / name / "igame"
        for n, text in files.items():
            (root / n).parent.mkdir(parents=True, exist_ok=True)
            (root / n).write_text(text, encoding="utf-8")
        root.mkdir(parents=True, exist_ok=True)
        if rows is None:
            rows = [{"name": n, "sha256": hashlib.sha256(t.encode()).hexdigest()} for n, t in files.items()]
        (root / "manifest.json").write_text(json.dumps({"build": name, **more, "entries": rows}), encoding="utf-8")
        return str(self.top / name)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = packdiff.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def hash(self, folder):
        return packs.manifest_hash(folder)


class Report(Case):
    def last(self, a, b):
        code, text, _ = self.run_main("report", "--a", a, "--b", b)
        self.assertEqual(code, 0)
        return text.splitlines()[-1]

    def test_the_same_folder_twice(self):
        a = self.pack("a")
        self.assertEqual(self.last(a, a), "same battle key: yes")

    def test_equal_entries_under_other_manifest_bytes(self):
        a, b = self.pack("a"), self.pack("b", mixed={"entries": ["x"]})
        self.assertNotEqual(self.hash(a), self.hash(b))
        self.assertEqual(self.last(a, b), "same battle key: yes")

    def test_a_change_in_the_left_out_classes_only(self):
        a, b = self.pack("a"), self.pack("b", {**FILES, "Src/UI/View.luae": "new", "jsone/n": "n"})
        code, text, _ = self.run_main("report", "--a", a, "--b", b)
        self.assertIn("entries: same 6, changed 1, added 1, removed 0\n", text)
        self.assertIn("differ in the left-out classes: 2; outside them: 0\n", text)
        self.assertTrue(text.endswith("same battle key: yes\n"))

    def test_counts_go_from_a_to_b_and_no_name_is_printed(self):
        files = {**FILES, "Config/A.luae": "2", "Src/Battle/C.luae": "2", "Src/game_base.luae": "2", "New/x": "x",
                 "New/y": "y"}
        del files["Config/B.luae"]
        a, b = self.pack("a"), self.pack("b", files)
        _, text, _ = self.run_main("report", "--a", a, "--b", b)
        self.assertIn("entries: same 3, changed 3, added 2, removed 1\n", text)
        self.assertIn("bundles and schema 1, battle scripts 1, config 2, other 2 (start-up files not told apart", text)
        self.assertTrue(text.endswith("same battle key: no (6 entries differ outside the left-out classes)\n"), text)
        self.assertNotIn("luae", text)

    def test_one_entry(self):
        self.assertEqual(self.last(self.pack("a"), self.pack("b", {**FILES, "Config/A.luae": "2"})),
                         "same battle key: no (1 entry differs outside the left-out classes)")

    def test_start_up_files_when_both_packs_were_scanned(self):
        a, b = self.pack("a"), self.pack("b", {**FILES, "Config/A.luae": "2", "Config/B.luae": "2"})
        for folder in (a, b):
            path = packtrace.scan_path(self.hash(folder))
            self.assertIn("not told apart", self.run_main("report", "--a", a, "--b", b)[1])
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"start": {"found": ["Config/A.luae"]}}), encoding="utf-8")
        self.assertIn("bundles and schema 0, start-up files 1, battle scripts 0, config 1, other 0\n",
                      self.run_main("report", "--a", a, "--b", b)[1])

    def test_a_missing_or_broken_manifest(self):
        a = self.pack("a")
        self.assertEqual(self.run_main("report", "--a", a, "--b", str(self.top / "none"))[0], 3)
        (self.top / "a" / "igame" / "manifest.json").write_text("{", encoding="utf-8")
        code, _, err = self.run_main("key", "--pack", a)
        self.assertEqual(code, 3)
        self.assertIn(a, err)


    def test_an_entry_name_not_in_normal_form(self):
        a = self.pack("a")
        bad = self.pack("bad", rows=[{"name": "Config/A.luae", "sha256": "1"},
                                     {"name": "Src/UI/../Battle/x.luae", "sha256": "2"}])
        for argv in (("report", "--a", a, "--b", bad), ("report", "--a", bad, "--b", a, "--names", "left-out-changed"),
                     ("audit", "--a", a, "--b", bad, "--sample", "1"), ("key", "--pack", bad)):
            code, text, err = self.run_main(*argv)
            self.assertEqual((code, text), (1, ""), argv)
            self.assertIn("1 entry names of the pack are not in normal form", err)


class Key(Case):
    def test_a_pack_that_gets_no_key(self):
        row = {"name": "Config/A.luae", "sha256": "1"}
        for rows in ([], [row, row], [row, {"name": "Config/B.luae", "error": "x"}]):
            a = self.pack("a", rows=rows)
            code, text, err = self.run_main("key", "--pack", a, "--register")
            self.assertEqual((code, text), (1, ""))
            self.assertTrue(err)
        self.assertFalse(self.hist.exists())

    def test_nothing_is_written_without_register(self):
        code, text, _ = self.run_main("key", "--pack", self.pack("a"), "--verify")
        self.assertEqual(code, 0)
        self.assertIn("(6 entries in the key, 1 left out)", text)
        self.assertIn("files on disk: 6 of 6 equal to the manifest; differ 0, missing 0, not in the manifest 0", text)
        self.assertFalse(self.hist.exists())

    def test_register_twice_then_an_equal_pack(self):
        a, b = self.pack(IN_USE), self.pack("b")
        self.assertIn("\nregistered; packs with this key: 1\n",
                      self.run_main("key", "--pack", "hotupdate", "--register")[1])
        self.assertIn("already registered; packs with this key: 1\n",
                      self.run_main("key", "--pack", a, "--register")[1])
        self.assertIn("\nregistered; packs with this key: 2\n", self.run_main("key", "--pack", b, "--register")[1])
        self.assertEqual(packscope.canon(self.hist, self.hash(b)), self.hash(a))

    def test_a_new_pack_before_the_pack_in_use(self):
        new = self.pack("new")
        for _ in range(2):  # without a pack in use, then with one that is not registered
            code, _, err = self.run_main("key", "--pack", new, "--register")
            self.assertEqual(code, 1)
            self.assertIn("Register it first: tools.packdiff key --pack hotupdate --register", err)
            use = self.pack(IN_USE)
        (Path(use) / "igame/Config/A.luae").write_text("edited", encoding="utf-8")  # it cannot be verified
        for pack in ("hotupdate", new):
            self.assertEqual(self.run_main("key", "--pack", pack, "--register")[0], 1)
        self.assertFalse(self.hist.exists())
        self.pack(IN_USE)
        for pack in ("hotupdate", new):
            self.assertEqual(self.run_main("key", "--pack", pack, "--register")[0], 0)
        for pack in (use, new):
            self.assertEqual(packscope.canon(self.hist, self.hash(pack)), self.hash(use))

    def test_each_fault_of_the_files_alone_stops_the_registration(self):
        for name, text, said in (("Config/A.luae", "edited", "5 of 6 equal to the manifest; differ 1, missing 0, not in the manifest 0"),
                                 ("Config/B.luae", None, "5 of 6 equal to the manifest; differ 0, missing 1, not in the manifest 0"),
                                 ("Config/New.luae", "new", "6 of 6 equal to the manifest; differ 0, missing 0, not in the manifest 1")):
            use = self.pack(IN_USE)
            path = Path(use) / "igame" / name
            path.unlink() if text is None else path.write_text(text, encoding="utf-8")
            for flag in ("--verify", "--register"):
                code, out, _ = self.run_main("key", "--pack", use, flag)
                self.assertEqual(code, 1, name)
                self.assertIn(said, out)
            self.assertFalse(self.hist.exists())

    def test_a_hotfix_folder_changes_no_line(self):
        a = self.pack("a", build="hotupdate-1234")
        before = self.run_main("key", "--pack", a, "--verify")
        self.assertEqual(before[0], 0)
        adopt(Path(a))
        self.assertEqual(self.run_main("key", "--pack", a, "--verify"), before)

    def test_verify_finds_what_the_manifest_does_not_say(self):
        a = self.pack("a")
        root = self.top / "a" / "igame"
        (root / "Src/UI/View.luae").write_text("left out", encoding="utf-8")
        (root / "Config/.DS_Store").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_main("key", "--pack", a, "--verify")[0], 0)
        (root / "Config/A.luae").write_text("edited", encoding="utf-8")
        (root / "Config/B.luae").unlink()
        (root / "Config/New.luae").write_text("new", encoding="utf-8")
        code, text, _ = self.run_main("key", "--pack", a, "--register")  # it verifies without being asked
        self.assertEqual(code, 1)
        self.assertIn("4 of 6 equal to the manifest; differ 1, missing 1, not in the manifest 1", text)
        self.assertFalse(self.hist.exists())

    def test_a_link_in_the_pack_is_not_verified_whatever_its_name(self):
        for name in ("Config/A.luae", "Config/.hidden", "Config/New.luae", "Src/UI/Linked", "manifest.json"):
            with self.subTest(name=name):
                a = self.pack(name.replace("/", "-").replace(".", "-").lower())
                path, there = Path(a) / "igame" / name, self.top / "outside"
                if path.exists():
                    there.write_bytes(path.read_bytes())   # the same bytes: the hash alone would let it pass
                    path.unlink()
                path.symlink_to(there)
                code, text, _ = self.run_main("key", "--pack", a, "--verify")
                self.assertEqual(code, 1)
                self.assertIn("differ 0, missing 0, not in the manifest 1", text)

    def test_an_unusable_table_is_not_overwritten(self):
        self.hist.mkdir()
        (self.hist / packscope.TABLE).write_text("x", encoding="utf-8")
        self.assertEqual(self.run_main("key", "--pack", self.pack("a"), "--register")[0], 1)
        self.assertEqual((self.hist / packscope.TABLE).read_text(encoding="utf-8"), "x")


class Carry(Case):
    def setUp(self):
        super().setUp()
        # No GAMELAB_WORK_DIR: the work folders are the ones beside the checkout, here a made-up one.
        del os.environ["GAMELAB_WORK_DIR"]
        patch = mock.patch.object(paths, "main_checkout", lambda: self.top / "checkout")
        patch.start()
        self.addCleanup(patch.stop)
        self.now, self.equal, self.third = (self.pack(IN_USE), self.pack("equal"),
                                            self.pack("third", {**FILES, "Config/A.luae": "2"}))

    def store(self):
        self.hist.mkdir()
        db = sqlite3.connect(self.hist / "battles.db")
        db.execute("CREATE TABLE battles (battle_key, pack_hash)")
        for folder, n in ((self.now, 1200), (self.equal, 30), (self.third, 4)):
            db.executemany("INSERT INTO battles VALUES (?, ?)", [(i, self.hash(folder)) for i in range(n)])
        db.executemany("INSERT INTO battles VALUES (?, ?)", [(1, None), (2, "")])
        db.commit()
        db.close()

    def test_no_table_then_equal_packs(self):
        self.store()
        code, text, _ = self.run_main("carry")
        self.assertEqual(code, 0)
        self.assertTrue(text.endswith("stored battles 1,236; of this pack and its equals 1,200; set aside 36\n"))
        for folder in (self.now, self.equal, self.third):
            self.run_main("key", "--pack", folder, "--register")
        text = self.run_main("carry")[1]
        self.assertTrue(text.endswith("stored battles 1,236; of this pack and its equals 1,230; set aside 6\n"))
        self.assertIn(f"pack {self.hash(self.now)} of folder {IN_USE}, packs with its key: 2\n", text)

    def test_the_pack_it_reports_on(self):
        self.store()
        base = self.pack(paths.WORK_DIR_NAME, {**FILES, "Config/A.luae": "base"})  # never the default
        third = f"pack {self.hash(self.third)} of folder third, "
        self.assertIn(f"of folder {IN_USE}, ", self.run_main("carry")[1])
        self.assertIn(third, self.run_main("carry", "--pack", self.third)[1])
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": self.third}):
            self.assertIn(third, self.run_main("carry")[1])
            self.assertIn(f"of folder {IN_USE}, ", self.run_main("carry", "--pack", "hotupdate")[1])
            self.assertIn("of folder afk-work, ", self.run_main("carry", "--pack", base)[1])

    def test_no_store_and_no_pack(self):
        self.assertEqual(self.run_main("carry")[0], 2)
        self.assertFalse(self.hist.exists())
        (Path(self.now) / "igame" / "manifest.json").unlink()
        self.assertEqual(self.run_main("carry")[0], 3)


class Replays(Case):
    """`audit` and `control` with a made-up store and a replay that opens files; the child runs in this process."""

    def setUp(self):
        super().setUp()
        bundles = {f"Src/{b}.luae": "x" for b in host.BUNDLES}
        self.files = {**FILES, **bundles}
        self.a = self.pack("a", self.files)
        self.b = self.pack("b", {**self.files, "Src/UI/View.luae": "new"})  # the same key
        self.c = self.pack("c", {**self.files, "Src/Battle/C.luae": "new"})  # another key
        for folder in (self.a, self.b, self.c):
            (Path(folder) / "keys").mkdir()
        self.reads = lambda row: {"Config/A.luae": True, "Src/Battle/C.luae": True}
        self.kinds = lambda row: "same"
        self.others, self.played, self.trace = (), [], None
        real = packtrace.recording

        @contextlib.contextmanager
        def recording():
            with real() as self.trace:
                yield self.trace
        for patch in (mock.patch.object(packtrace, "recording", recording),
                      mock.patch.object(history_replay, "replay", self.replay),
                      mock.patch.object(packdiff.subprocess, "run", self.child)):
            patch.start()
            self.addCleanup(patch.stop)

    def child(self, cmd, check, cwd, env):
        self.assertTrue(check)
        with mock.patch.dict(os.environ, env):
            self.assertEqual(packdiff.main(cmd[3:]), 0)

    def replay(self, store, rows):
        row, = rows  # one call a battle, or a load of an earlier battle would hide a read
        self.played.append((row["battle_key"], os.environ["GAMELAB_WORK_DIR"]))
        for name, found in self.reads(row).items():
            self.trace.add(name, found)
        self.trace.others[self.trace.phase].update(self.others)
        return [(row, self.kinds(row), None, {})]

    def store(self, *battles):
        """One row per (key, team, hero ids), of pack a and this engine."""
        self.hist.mkdir()
        cols = history_replay._COLS.split(", ") + ["engine_digest", "team_key", "units"]
        db = sqlite3.connect(self.hist / "battles.db")
        db.execute(f"CREATE TABLE battles ({', '.join(cols)})")
        good = {"pack_hash": self.hash(self.a), "engine_digest": history.engine_digest(), "result": 1}
        rows = [{**good, "battle_key": k, "team_key": t, "units": json.dumps([["hero", h, 1] for h in heroes])}
                for k, t, heroes in battles]
        rows += [{**rows[0], "battle_key": f"0{i}", **other} for i, other in enumerate(
            ({"pack_hash": "x"}, {"engine_digest": "x"}, {"result": None}))]
        for row in rows:
            db.execute(f"INSERT INTO battles VALUES ({', '.join('?' * len(cols))})", [row.get(c) for c in cols])
        db.commit()
        db.close()

    def audit(self, b=None, n=3):
        return self.run_main("audit", "--a", self.a, "--b", b or self.b, "--sample", str(n))

    def control(self, b=None, tid=7, n=2):
        return self.run_main("control", "--a", self.a, "--b", b or self.c, "--tid", str(tid), "--sample", str(n))


class Audit(Replays):
    def setUp(self):
        super().setUp()
        self.store(("k1", "t1", [1]), ("k2", "t1", [1]), ("k3", "t1", [1]), ("k4", "t2", [7]), ("k5", "t3", [7]))

    def test_all_equal_and_spread_over_the_teams(self):
        code, text, _ = self.audit(n=4)
        self.assertEqual(code, 0, text)
        self.assertTrue(text.endswith(
            "left-out classes opened: 0; outside the pack: 0; other loaders: 0\n"
            "carried battles replayed on the other pack: 4 of 4 equal; left-out classes opened: 0\n"), text)
        self.assertIn("battles of 3 teams", text)
        self.assertEqual(self.played, [(k, self.b) for k in ("k1", "k4", "k5", "k2")])

    def test_unequal_keys_or_the_same_pack_play_nothing(self):
        for b, why in ((self.c, "the battle keys differ"), (self.a, "the same pack")):
            code, text, _ = self.audit(b)
            self.assertEqual((code, self.played), (1, []))
            self.assertIn(why, text)

    def test_a_sample_of_none_is_a_usage_error(self):
        for n in (0, -1):
            with self.assertRaises(SystemExit) as e:
                self.audit(n=n)
            self.assertEqual(e.exception.code, 2)

    def test_fewer_rows_than_asked(self):
        code, text, _ = self.audit(n=50)
        self.assertEqual(code, 0)
        self.assertIn("50 battles asked, 5 stored of pack a and this engine\n", text)
        self.assertIn("5 of 5 equal", text)

    def test_nothing_stored_and_no_store(self):
        with sqlite3.connect(self.hist / "battles.db") as db:
            db.execute("DELETE FROM battles")
        db.close()
        code, text, _ = self.audit()
        self.assertEqual((code, self.played), (1, []))
        self.assertIn("nothing played: no stored battle", text)
        (self.hist / "battles.db").unlink()
        self.assertEqual(self.audit()[0], 2)

    def test_a_replay_that_is_not_equal(self):
        for kind, lost in (("differ", False), ("raises", False), ("hash differs", True), ("not rebuilt", True),
                           ("not logged", True)):
            self.kinds = lambda row: kind if row["battle_key"] == "k1" else "same"
            code, text, _ = self.audit()
            self.assertEqual(code, 1, kind)
            self.assertIn(f"{kind} 1", text)
            self.assertIn("2 of 3 equal", text)
            self.assertEqual("not replayed as stored: 1\n" in text, lost, kind)

    def test_a_forbidden_read(self):
        self.reads = lambda row: {"Src/UI/View.luae": False}
        code, text, _ = self.audit()
        self.assertEqual(code, 1)
        self.assertIn("classes opened: Src/UI/ 1\n", text)
        self.assertNotIn("View", text)
        self.assertTrue(text.endswith("3 of 3 equal; left-out classes opened: 1\n"))
        self.reads = lambda row: {"/elsewhere": True}
        self.assertEqual(self.audit()[0], 1)
        self.reads, self.others = lambda row: {"Config/A.luae": True}, ("dofile",)
        self.assertEqual(self.audit()[0], 1)

    def test_pack_b_without_its_keys(self):
        (Path(self.b) / "keys").rmdir()
        code, text, _ = self.audit()
        self.assertEqual(code, 0)
        self.assertIn("pack b has no keys folder", text)

    def test_a_test_pack_in_the_packs_folder_is_pointed_out(self):
        files = {**self.files, "Src/UI/View.luae": "new"}
        for name, said in (("packs/mine", True), ("packs/v125010", False), ("packscope/mine", False)):
            code, text, _ = self.audit(self.pack(name, files))
            self.assertEqual(code, 0)
            self.assertEqual("move a test pack to WORK/packscope/\n" in text, said, name)

    def test_the_names_for_the_test_pack(self):
        code, text, _ = self.run_main("report", "--a", self.a, "--b", self.b, "--names", "left-out-changed")
        self.assertEqual((code, text), (0, "Src/UI/View.luae\n"))
        self.assertEqual(self.run_main("report", "--a", self.a, "--b", self.c, "--names", "left-out-changed")[1], "")


class Control(Replays):
    def setUp(self):
        super().setUp()
        self.store(("k1", "t1", [1]), ("k4", "t2", [7, 1]), ("k5", "t3", [1, 7]))

    def test_the_entry_was_read_in_every_battle_with_the_hero(self):
        self.kinds = lambda row: "same" if row["battle_key"] == "k4" else "differ"  # the packs do differ
        code, text, _ = self.control(n=5)
        self.assertEqual(code, 0, text)
        self.assertIn("5 battles asked, 2 stored of pack a and this engine that field hero 7\n", text)
        self.assertTrue(text.endswith("outcomes equal to the store: 1 of 2\nkeys differ; a differing entry was read "
                                      "in 2 of 2 battles that field the unit\n"), text)
        self.assertEqual(self.played, [("k4", self.c), ("k5", self.c)])

    def test_the_entry_was_not_read_in_all(self):
        self.reads = lambda row: {"Src/Battle/C.luae" if row["battle_key"] == "k4" else "Config/A.luae": True}
        code, text, _ = self.control()
        self.assertEqual(code, 1)
        self.assertIn("read in 1 of 2 battles", text)

    def test_an_entry_that_is_gone_counts_when_it_was_looked_for(self):
        files = dict(self.files)
        del files["Src/Battle/C.luae"]
        gone = self.pack("gone", files)
        self.reads = lambda row: {"Src/Battle/C.luae": False}
        self.assertEqual(self.control(gone)[0], 0)

    def test_a_differing_bundle_is_read_by_every_battle_that_started(self):
        other = self.pack("d", {**self.files, "Src/App.luae": "new"})
        self.assertEqual(self.control(other)[0], 0)
        self.reads, self.kinds = lambda row: {}, lambda row: "not rebuilt"
        code, text, _ = self.control(other)
        self.assertEqual(code, 1)
        self.assertIn("read in 0 of 2 battles", text)

    def test_equal_keys_play_nothing(self):
        code, text, _ = self.control(self.b)
        self.assertEqual((code, self.played), (1, []))
        self.assertIn("the battle keys are equal", text)

    def test_no_stored_battle_fields_the_hero(self):
        code, text, _ = self.control(tid=99)
        self.assertEqual((code, self.played), (1, []))
        self.assertIn("nothing played: no stored battle of pack a and this engine fields hero 99\n", text)

    def test_a_hero_that_pack_b_does_not_have(self):
        self.kinds = lambda row: "raises"  # what the host does with a hero of no config row
        code, text, _ = self.control()
        self.assertIn("raises 2\n", text)
        self.assertIn("outcomes equal to the store: 0 of 2\n", text)
        self.assertEqual(code, 0)


class Stored(Case):
    """A made-up store of pack a, with every input `history.rebuild` reads."""

    def setUp(self):
        super().setUp()
        self.a, self.b = self.pack("a"), self.pack("b", {**FILES, "Config/A.luae": "2"})
        self.out = self.top / "work" / "cmp" / "sample.jsonl"
        history.Store(self.hist).close()
        self.db = sqlite3.connect(self.hist / "battles.db", isolation_level=None)
        self.addCleanup(self.db.close)
        self.blobs = {k: self.blob(d) for k, d in (
            ("data", b"data"), ("team", history.canon({"subs": {}, "self": {"x": b"1"}}).encode()))}

    def blob(self, data):
        self.db.execute("INSERT OR IGNORE INTO blobs VALUES (?, 'x', ?)", (history.sha(data), data))
        return history.sha(data)

    def battle(self, key, heroes, line=2, result=1, stage=5, seen=True, **more):
        row = {"battle_key": key, "input_hash": f"i-{key}", "pack_hash": self.hash(self.a), "engine_digest": "e", "grp": 9,
               "rule": 4, "seed": 7, "ults": '"backstage"', "artifact_swap": 0, "team_key": "t",
               "units": json.dumps([["hero", t, i + 1] for i, t in enumerate(heroes)] + [["sub", 900, 12]]),
               "hero_blobs": json.dumps([self.blob(f"hero {t}".encode()) for t in heroes]),
               "data_blob": self.blobs["data"], "team_blob": self.blobs["team"], "result": result, "damage": 100,
               "battle_secs": 30, **more}
        self.db.execute(f"INSERT INTO battles ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        if seen:
            self.sighting(key, line, stage)

    def sighting(self, key, line, stage):
        self.db.execute("INSERT INTO sightings (battle_key, stage, line) VALUES (?, ?, ?)", (key, stage, line))

    def sample(self, *more, out=None):
        return self.run_main("sample", "--pack", self.a, "--out", str(out or self.out), *more)

    def read(self):
        head, *rows = [json.loads(x) for x in self.out.read_text(encoding="utf-8").splitlines()]
        return head, rows

    def keys(self):
        return [r["battle_key"] for r in self.read()[1]]


class Sample(Stored):
    def test_sample_without_a_store(self):
        self.db.close()
        (self.hist / "battles.db").unlink()
        self.assertEqual(self.sample()[0], 2)
        self.assertFalse(self.out.exists())

    def test_sample_without_a_row_of_the_pack(self):
        self.battle("k1", [1], pack_hash="other")
        self.assertEqual(self.sample()[0], 1)
        self.assertFalse(self.out.exists())

    def test_sample_of_no_pack(self):
        self.assertEqual(self.run_main("sample", "--pack", str(self.top / "none"), "--out", str(self.out))[0], 3)

    def test_sample_per_none_is_a_usage_error(self):
        for n in ("0", "-1", "x"):
            with self.assertRaises(SystemExit) as e:
                self.sample("--per", n)
            self.assertEqual(e.exception.code, 2)

    def test_sample_takes_the_first_by_key_of_each_line_hero_and_result(self):
        for key in ("k5", "k3", "k1", "k4", "k2"):  # stored in another order than by key
            self.battle(key, [1])
        self.battle("l2", [1], result=2)
        self.battle("l1", [1], result=0)
        self.battle("l3", [1], result=2)
        self.battle("m9", [1], line="other")
        self.battle("m8", [1, 7])  # hero 7 has this battle only
        code, text, _ = self.sample("--per", "2")
        self.assertEqual(code, 0)
        self.assertEqual(self.keys(), ["k1", "k2", "l1", "l2", "m8", "m9"])
        self.assertRegex(text, r"^sample: 6 battles of 10 with a result, 2 lines, 2 heroes, 4 wins and 2 losses; 0\.0 MB\n$")

    def test_sample_reads_the_store_in_parts(self):
        for i in range(7):
            self.battle(f"k{i}", [1])
        with mock.patch.object(packdiff, "READ_ROWS", 3):
            self.sample()
        self.assertEqual(self.keys(), [f"k{i}" for i in range(7)])

    def test_sample_without_blobs_or_with_an_error(self):
        self.battle("k1", [1], data_blob=None)
        self.battle("k2", [1], team_blob="gone")
        self.battle("k3", [1], hero_blobs='["gone"]')
        self.battle("k4", [1], hero_blobs=None)
        self.battle("k5", [1], result=None, error="x")
        self.battle("k6", [1])
        code, text, _ = self.sample("--per", "1")  # the ones without input take no place
        self.assertEqual((code, self.keys()), (0, ["k6"]))
        self.assertIn("no input: 4 battles", text)
        self.assertIn("1 battles of 5 with a result", text)
        self.assertEqual(self.read()[0]["no_input"], 4)

    def test_sample_a_missing_line_is_its_own_stratum(self):
        self.battle("k1", [1])
        self.battle("k2", [1], line=None)
        self.battle("k3", [1], seen=False)
        self.sample("--per", "1")
        self.assertEqual([(r["battle_key"], r["line"]) for r in self.read()[1]], [("k1", 2), ("k2", None)])
        self.sample("--again")
        self.assertEqual([(r["battle_key"], r["line"], r["stage"]) for r in self.read()[1]],
                         [("k1", 2, 5), ("k2", None, 5), ("k3", None, None)])

    def test_sample_the_first_sighting_gives_line_and_stage(self):
        self.battle("k1", [1], line=3, stage=8)
        self.sighting("k1", 2, 9)
        self.sample()
        self.assertEqual((self.read()[1][0]["line"], self.read()[1][0]["stage"]), (3, 8))

    def test_sample_inside_the_repository(self):
        self.battle("k1", [1])
        out = paths.REPO_ROOT / "sample.jsonl"
        self.assertEqual(self.sample(out=out)[0], 2)
        self.assertFalse(out.exists())

    def test_sample_over_another_file(self):
        self.battle("k1", [1])
        self.out.parent.mkdir()
        self.out.write_text("mine", encoding="utf-8")
        code, _, err = self.sample()
        self.assertEqual((code, self.out.read_text(encoding="utf-8")), (2, "mine"))
        self.assertIn("--again", err)
        self.assertEqual(self.sample("--again")[0], 0)
        self.assertEqual(self.keys(), ["k1"])

    def test_sample_twice_is_byte_equal(self):
        for i in range(5):
            self.battle(f"k{i}", [3, 1, 2], result=1 + i % 2)
        self.sample()
        first = self.out.read_bytes()
        self.assertEqual(self.sample()[0], 0)
        self.sample("--again")
        self.assertEqual(self.out.read_bytes(), first)
        self.assertEqual([p.name for p in self.out.parent.iterdir()], ["sample.jsonl"])

    def test_sample_holds_each_blob_once(self):
        self.battle("k1", [1, 2])
        self.battle("k2", [2, 3])
        self.sample()
        self.assertEqual([len(r["blobs"]) for r in self.read()[1]], [4, 1])


class Compare(Stored):
    """`compare` with a fake play function: no engine and no child."""

    def setUp(self):
        super().setUp()
        self.battle("k3", [1, 7], line=3)
        self.battle("k1", [1])
        self.battle("k2", [7], result=2)
        self.battle("k4", [7], seen=False)
        self.sample()
        self.new, self.old, self.calls, self.packs, self.modes = {}, {}, [], {}, []
        patch = mock.patch.object(packdiff, "play_on", self.play)
        patch.start()
        self.addCleanup(patch.stop)

    def play(self, side, rows, blobs, children):
        folder = side.folder
        self.modes.append(side.mode)
        self.calls.append((str(folder), [r["battle_key"] for r in rows]))
        self.assertEqual({sha for r in rows for sha in packdiff._blob_names(r)}, set(blobs))
        other = self.new if str(folder) == self.b else self.old
        return {"pack": self.packs.get(str(folder), side.pack), "battles": {
            r["battle_key"]: {**{k: r[k] for k in ("result", "damage", "battle_secs", "error")}, "verdict": "same",
                              **other.get(r["battle_key"], {})} for r in rows}}

    def compare(self, *more, a=None, b=None):
        return self.run_main("compare", "--sample", str(self.out), "--a", a or self.a, "--b", b or self.b,
                             "--out", str(self.top / "work/out"), *more)

    def report(self):
        return json.loads((self.top / "work/out/report.json").read_text(encoding="utf-8"))

    def test_compare_a_pack_with_itself(self):
        for b in (self.a, self.pack("copy", rows=json.loads((Path(self.a) / "igame/manifest.json").read_text())["entries"],
                                    build="a")):  # the same folder, then a copy with the same manifest
            code, _, err = self.compare(b=b)
            self.assertEqual((code, self.calls), (1, []))
            self.assertIn(f"nothing played: a and b are the same pack, {self.hash(self.a)} (--same", err)
        code, _, err = self.compare("--same")
        self.assertEqual((code, self.calls), (1, []))
        self.assertIn("--same is for one pack twice", err)
        code, text, _ = self.compare("--same", b=self.a)
        self.assertEqual(code, 0)
        self.assertTrue(text.endswith("compare: 4 battles; old pack against the store: 4 of 4 equal "
                                      "(today's engine 0 of 0, older engines 4 of 4); new against old: 4 equal, 0 winner flips, "
                                      "0 other result, 0 damage differs, 0 time only; errors: old 0, new 0; old pack "
                                      f"{self.hash(self.a)}, new pack {self.hash(self.a)}: the same pack twice, a control "
                                      "run\n"), text)
        self.assertEqual({x["outcome"] for x in self.report()["battles"]}, {"equal"})
        self.assertTrue(self.report()["finished"])

    def test_compare_each_outcome(self):
        no = {"result": None, "damage": 0, "battle_secs": None, "error": "x", "verdict": "raises"}
        self.new = {"k1": {"result": 2, "verdict": "differ"}, "k2": {"result": 1}, "k3": {"damage": 75}, "k4": {"battle_secs": 31}}
        code, text, _ = self.compare("--heroes", "7,1,99")
        self.assertEqual(code, 0)
        self.assertEqual([x["outcome"] for x in self.report()["battles"]],
                         ["win to loss", "loss to win", "damage differs", "time only"])
        self.assertTrue(text.startswith(
            "hero 7: played 3, errors old 0 new 0 both 0, equal 0, flips 1 (win to loss 0, loss to win 1), damage differs 1\n"
            "hero 1: played 2, errors old 0 new 0 both 0, equal 0, flips 1 (win to loss 1, loss to win 0), damage differs 1\n"
            "hero 99: played 0, errors old 0 new 0 both 0, equal 0, flips 0 (win to loss 0, loss to win 0), damage differs 0\n"), text)
        self.assertTrue(text.endswith("older engines 4 of 4); new against old: 0 equal, 2 winner flips, 0 other result, 1 damage differs, 1 time only; "
            f"errors: old 0, new 0; old pack {self.hash(self.a)}, new pack {self.hash(self.b)}\n"), text)
        self.assertEqual((self.report()["pack_a"], self.report()["pack_b"]), (self.hash(self.a), self.hash(self.b)))
        self.assertIn("largest damage difference 25.0%", text)
        lines = self.report()["lines"]
        self.assertEqual([(x["line"], x["played"], x["damage differs"]) for x in lines], [(2, 2, 0), (3, 1, 1), (None, 1, 0)])
        self.new, self.old = {"k1": no, "k2": {"result": 0}}, {"k3": no}
        code, text, _ = self.compare()
        self.assertEqual(code, 4)
        self.assertTrue(self.report()["finished"])
        self.assertTrue(text.splitlines()[-2].startswith("warning: 1 battles fail on the new pack and not on the old one"))
        total = self.report()["total"]
        self.assertEqual((total["played"], total["errors a"], total["errors b"], total["other result"], total["equal"],
                          total["a equals the store"]), (4, 1, 1, 1, 1, 3))
        self.assertIn("1 equal, 0 winner flips, 1 other result, 0 damage differs, 0 time only; errors: old 1, new 1;", text)
        self.assertIn("\n  2: played 2, errors old 0 new 1 both 0, equal 0, win to loss 0, loss to win 0, other result 1, ", text)
        self.assertEqual([x["outcome"] for x in self.report()["battles"]], ["error", "other result", "error", "equal"])

    def test_compare_errors_and_the_exit_code(self):
        no = {"result": None, "damage": 0, "battle_secs": None, "error": "x", "verdict": "raises"}
        for old, new, want in (({}, {"k1": no}, 4), ({"k1": no}, {}, 0), ({"k1": no}, {"k1": no}, 5),
                               ({"k1": no}, {"k2": no}, 4), ({"k1": no}, {"k1": no, "k2": no}, 4)):
            self.old, self.new = old, new
            code, text, _ = self.compare()
            self.assertEqual((code, "warning: 1 battles" in text), (want, want == 4))
            self.assertIn(f"errors: old {len(old)}, new {len(new)};", text)

    def test_compare_battles_that_fail_are_told_apart_from_equal_ones(self):
        no = {"result": None, "damage": 0, "battle_secs": None, "error": "x", "verdict": "raises"}
        self.old, self.new = {"k1": no, "k2": no}, {"k1": no, "k4": no}
        code, text, _ = self.compare("--heroes", "1,7")
        self.assertEqual(code, 4)
        self.assertTrue(text.startswith("hero 1: played 2, errors old 1 new 1 both 1, equal 1, flips 0 "), text)
        self.assertIn("\nhero 7: played 3, errors old 1 new 1 both 0, equal 1, flips 0 ", text)
        self.assertIn("\n  1: played 2, errors old 1 new 1 both 1, equal 1, ", text)
        self.assertIn("errors: old 2, new 2; 3 battles could not be compared (both packs 1, old only 1, new only 1); "
                      "old pack ", text.splitlines()[-1])

    def test_compare_battles_that_fail_on_both_packs_are_no_clean_comparison(self):
        no = {"result": None, "damage": 0, "battle_secs": None, "error": "x", "verdict": "raises"}
        self.assertEqual(self.compare()[0], 0)
        self.assertNotIn("could not be compared", self.compare()[1])
        self.old = self.new = {"k1": no}
        code, text, _ = self.compare()
        self.assertEqual((code, self.report()["finished"]), (5, True))
        self.assertIn("; 1 battles could not be compared (both packs 1, old only 0, new only 0); ", text.splitlines()[-1])
        self.assertNotIn("warning", text)

    def test_compare_heroes_with_errors_come_first(self):
        no = {"result": None, "damage": 0, "battle_secs": None, "error": "x", "verdict": "raises"}
        self.battle("k5", [9])
        self.sample("--again")
        self.new = {"k2": {"result": 1}, "k5": no}
        lines = self.compare()[1].splitlines()
        at = lines.index("by hero, most errors first, then flips, then difference:")
        self.assertEqual([x.split(":")[0].strip() for x in lines[at + 1:at + 4]], ["9", "7", "1"])
        self.assertIn("played 1, errors old 0 new 1 both 0, equal 0", lines[at + 1])

    def test_compare_counts_battles_with_another_input(self):
        self.new = {k: {"verdict": "hash differs"} for k in ("k1", "k2")}
        self.old = {"k3": {"verdict": "hash differs"}}
        self.assertIn("input differs: old 1, new 2;", self.compare()[1])
        total = self.report()["total"]
        self.assertEqual((total["input differs a"], total["input differs b"]), (1, 2))

    def test_compare_a_child_on_another_pack(self):
        for side, other, both in ((self.b, self.a, "0 of 4"), (self.a, self.b, "0 of 4")):
            self.packs = {side: self.hash(other)}
            code, text, _ = self.compare()
            self.assertEqual((code, self.report()["finished"]), (1, False))
            self.assertIn(f"unfinished: 1 children for pack {self.hash(side)} played on pack {self.hash(other)}\n"
                          f"unfinished: {both} battles have both answers\ncompare: 0 battles;", text)

    def test_compare_files_that_are_not_the_manifests(self):
        for folder in (self.a, self.b):
            path = Path(folder) / "igame/Config/B.luae"
            path.write_text("edited", encoding="utf-8")
            code, _, err = self.compare()
            self.assertEqual((code, self.calls), (1, []))
            self.assertIn(f"unfinished, nothing played: the files of pack {self.hash(folder)} are not those of its "
                          "manifest: differ 1, missing 0, not in the manifest 0", err)
            path.write_text("b", encoding="utf-8")

    def test_compare_files_that_change_during_the_run(self):
        play = self.play
        for name, said in (("Config/B.luae", "are not those of its manifest: differ 1"),
                           ("manifest.json", "is another one now")):
            path = Path(self.b) / "igame" / name
            whole = path.read_bytes()

            def change(side, *rest):
                answer = play(side, *rest)
                if str(side.folder) == self.b:
                    path.write_bytes(whole + b" ")
                return answer
            with mock.patch.object(packdiff, "play_on", change):
                code, text, _ = self.compare("--workers", "1")
            path.write_bytes(whole)
            self.assertEqual((code, self.report()["finished"]), (1, False), name)
            self.assertIn(said, text)
            self.assertIn("compare: 4 battles;", text)

    def test_compare_ends_its_children_when_it_is_interrupted(self):
        ended, started = [], threading.Event()

        def play(side, rows, blobs, children):
            if str(side.folder) == self.a:
                self.assertTrue(started.wait(10))
                raise KeyboardInterrupt
            started.set()
            end = time.monotonic() + 10
            while not children.stopped and time.monotonic() < end:
                time.sleep(0.01)
            ended.append(children.stopped)
        with mock.patch.object(packdiff, "play_on", play):
            self.assertEqual(self.compare("--workers", "2")[0], 1)
        self.assertEqual(ended, [True])

    def test_compare_prints_the_tables_before_its_last_line(self):
        self.battle("k5", [5, 6])
        self.battle("k6", [6])
        self.sample("--again")
        self.new = {"k2": {"result": 1}, "k3": {"damage": 75}, "k5": {"damage": 50}}
        code, text, _ = self.compare()
        self.assertEqual(code, 0)
        lines = text.splitlines()
        row = ("  {}: played {}, errors old 0 new 0 both 0, equal {}, win to loss 0, loss to win {}, other result 0, "
               "damage differs {}, time only 0, largest {}%").format
        self.assertEqual(lines[:-2], [
            "by line:", row(2, 4, 2, 1, 1, "50.0"), row(3, 1, 0, 0, 1, "25.0"), row("no line", 1, 1, 0, 0, "0.0"),
            "by hero, most errors first, then flips, then difference:", row(7, 3, 1, 1, 1, "25.0"),
            row(5, 1, 0, 0, 1, "50.0"), row(6, 2, 1, 0, 1, "50.0"), row(1, 2, 1, 0, 1, "25.0")])
        self.assertTrue(lines[-1].startswith("compare: 6 battles;"))

    def test_compare_tells_todays_engine_from_older_ones(self):
        for key in ("n1", "n2", "n3"):
            self.battle(key, [1], engine_digest=history.engine_digest())
        self.sample("--again")
        self.old = {k: {"verdict": "differ"} for k in ("k1", "k2", "n3")}
        text = self.compare()[1]
        self.assertIn("old pack against the store: 4 of 7 equal (today's engine 2 of 3, older engines 2 of 4); new", text)
        self.assertEqual(self.report()["a_against_the_store"], {"today's engine": {"played": 3, "equal": 2},
                                                               "older engines": {"played": 4, "equal": 2}})

    def test_compare_a_sample_of_another_pack(self):
        code, _, err = self.compare(a=self.b, b=self.a)
        self.assertEqual((code, self.calls), (1, []))
        self.assertIn("the sample is of pack", err)

    def test_compare_a_damaged_or_missing_sample(self):
        whole = self.out.read_text(encoding="utf-8").splitlines(keepends=True)
        for text in ("", "x", whole[0], "".join(whole[:-1]), whole[0] + "".join(whole[2:]) + whole[-1], None):
            self.out.unlink() if text is None else self.out.write_text(text, encoding="utf-8")
            self.assertEqual((self.compare()[0], self.calls), (1, []), text)

    def test_compare_with_a_pack_that_is_not_decoded(self):
        (Path(self.b) / "igame/Src/game_base.luae").unlink()
        for b in (self.b, str(self.top / "none")):
            self.assertEqual((self.compare(b=b)[0], self.calls), (3, []))

    def test_compare_interrupted(self):
        play = self.play

        def stop(folder, rows, blobs, children):
            if rows[0]["battle_key"] == "k3":
                raise KeyboardInterrupt
            return play(folder, rows, blobs, children)
        handlers = signal.getsignal(signal.SIGTERM)
        with mock.patch.object(packdiff, "play_on", stop), mock.patch.object(packdiff, "CHUNK", 1):
            code, text, _ = self.compare("--workers", "1")
        self.assertEqual(code, 1)
        self.assertFalse(self.report()["finished"])
        self.assertEqual([x["key"] for x in self.report()["battles"]], ["k1", "k2"])
        self.assertIn("unfinished: the run was interrupted\nunfinished: 2 of 4 battles have both answers\ncompare: 2 "
                      "battles;", text)
        self.assertIs(signal.getsignal(signal.SIGTERM), handlers)

    def test_compare_a_child_that_dies(self):
        play = self.play
        with mock.patch.object(packdiff, "play_on",
                               lambda side, *rest: play(side, *rest) if str(side.folder) == self.a else None):
            code, text, _ = self.compare()
        self.assertEqual((code, self.report()["finished"]), (1, False))
        self.assertIn("unfinished: 0 of 4", text)

    def test_compare_usage_errors(self):
        for more in (("--workers", "0"), ("--workers", "-2"), ("--heroes", "1,x"), ("--heroes", "")):
            with self.assertRaises(SystemExit) as e:
                self.compare(*more)
            self.assertEqual((e.exception.code, self.calls), (2, []))

    def test_compare_out_inside_the_repository(self):
        code = self.run_main("compare", "--sample", str(self.out), "--a", self.a, "--b", self.b, "--out",
                             str(paths.REPO_ROOT / "out"))[0]
        self.assertEqual((code, self.calls), (2, []))

    def test_compare_the_report_does_not_depend_on_the_order_of_play(self):
        self.compare("--workers", "1")
        first = (self.top / "work/out/report.json").read_bytes()
        self.assertEqual([x["key"] for x in self.report()["battles"]], ["k1", "k2", "k3", "k4"])
        play = self.play

        def slow(folder, rows, *rest):
            time.sleep(0.05 * (4 - int(rows[0]["battle_key"][1])))
            return play(folder, rows, *rest)
        with mock.patch.object(packdiff, "play_on", slow), mock.patch.object(packdiff, "CHUNK", 1):
            self.compare("--workers", "8")
        self.assertEqual(len(self.calls), 2 + 8)
        self.assertEqual((self.top / "work/out/report.json").read_bytes(), first)

    def adopted(self):
        """Pack a with a startup hotfix file, and the sample of it."""
        self.a = self.pack("a", build="hotupdate-1234")
        self.battle("h1", [1])
        self.battle("h2", [7], result=2)
        self.sample("--again")
        adopt(Path(self.a))

    def test_the_file_on_one_side_of_the_same_pack(self):
        self.adopted()
        code, text, err = self.compare("--hotfix-b", "auto", b=self.a)
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(set(self.modes)), ["auto", "off"])
        plain, both = self.hash(self.a), hotfix.pack_hash(self.a, "auto")
        self.assertTrue(text.endswith(f"old pack {plain}, new pack {both}; new pack with its hotfix file\n"), text)
        r = self.report()
        self.assertEqual((r["pack_a"], r["pack_b"], r["hotfix_a"], r["hotfix_b"]), (plain, both, "off", "auto"))

    def test_the_default_is_the_pack_alone(self):
        self.adopted()
        code, _, err = self.compare(b=self.a)
        self.assertEqual((code, self.calls), (1, []))
        self.assertIn("are the same pack", err)

    def test_a_pack_without_a_file(self):
        code, _, err = self.compare("--hotfix-b", "auto")
        self.assertEqual((code, self.calls), (1, []))
        self.assertIn("pack b has no hotfix file", err)

    def test_a_file_that_changes_during_the_run(self):
        self.adopted()
        play = self.play

        def change(side, *rest):
            answer = play(side, *rest)
            (Path(self.a) / "hotfix" / hotfix.FILE).write_bytes(b"other")
            return answer
        with mock.patch.object(packdiff, "play_on", change):
            code, text, _ = self.compare("--hotfix-b", "auto", "--workers", "1", b=self.a)
        self.assertEqual((code, self.report()["finished"]), (1, False))
        self.assertIn("unfinished: the hotfix file in", text)

    def fights(self, change_with, change_without):
        """`compare --control 143` where side b's damage is moved by these amounts in the fights with and without it."""
        asked = []

        def ask(side, question, children, what):
            asked.append(question)
            on_b = str(side.folder) == self.b
            return {"pack": side.pack, "fights": [
                [{"damage": 5 + on_b * change, "btSvrVersion": on_b}] * 3 for change in (change_with, change_without)]}
        with mock.patch.object(packdiff, "ask_child", ask):
            code, text, _ = self.compare("--control", "143", "--control-group", "9")
        self.assertEqual(asked, [{"control": [143, 9]}] * 2)
        return code, next(x for x in text.splitlines() if x.startswith("control"))

    def test_the_control_holds(self):
        self.assertEqual(self.fights(1, 0), (0, "control, hero 143: 3 of 3 fights with it differ, 3 of 3 without it are "
                                                "equal; errors 0: holds"))
        self.assertTrue(self.report()["control"]["holds"])

    def test_the_control_does_not_hold(self):
        for change in ((0, 0), (1, 1)):
            code, line = self.fights(*change)
            self.assertEqual(code, 1)
            self.assertIn("does NOT hold", line)

    def test_a_control_without_answers(self):
        with mock.patch.object(packdiff, "ask_child", lambda *a: None):
            code, text, _ = self.compare("--control", "143", "--control-group", "9")
        self.assertEqual(code, 1)
        self.assertIn("errors 6: does NOT hold", text)

    def test_a_control_of_one_pack_or_of_a_mate(self):
        self.assertEqual(self.compare("--same", "--control", "143", "--control-group", "9", b=self.a)[0], 1)
        self.assertIn("go together", self.compare("--control", "143")[2])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.compare("--control", "7", "--control-group", "9")
        self.assertEqual(self.calls, [])




class ComparePlay(Stored):
    """What the child does, up to the engine: `history_replay.replay` is made up."""

    def test_compare_rebuilds_from_the_sample_as_from_the_store(self):
        self.battle("k1", [1, 2])
        self.battle("k2", [2], stage=6)
        self.sample()
        _, rows, blobs = packdiff.read_sample(self.out)
        want = [history.rebuild(mock.Mock(db=self.db), k) for k in ("k1", "k2")]
        got = []

        def replay(store, rows):
            got.extend(history.rebuild(store, r["battle_key"]) for r in rows)
            line = {"result": 1, "damage": 5, "battle_secs": 9, "error": None, "units": "x"}
            return [(rows[0], "differ", None, line), (rows[1], "not logged", "Error: x", None)]
        with mock.patch.object(history_replay, "replay", replay), \
                mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": self.b}):
            out = packdiff.play_here(rows, blobs)
        self.assertEqual(got, want)
        self.assertEqual(out["pack"], self.hash(self.b))
        self.assertEqual(out["battles"], {
            "k1": {"result": 1, "damage": 5, "battle_secs": 9, "error": None, "verdict": "differ"},
            "k2": {"result": None, "damage": None, "battle_secs": None, "error": "Error: x", "verdict": "not logged"}})

    def test_the_control_fights(self):
        made, fought = [], []

        def stage(lua, group, heroes, seed):
            return [h["tid"] for h in heroes], seed

        def run(lua, msg, ults):
            fought.append((lua, *msg))
            if msg == ([143, 5, 12, 31, 44], 2):
                raise RuntimeError("made up")
            return {"damage": msg[1]}
        with mock.patch.object(host, "new_runtime", lambda: made.append(1) or len(made)), \
                mock.patch.object(host, "load"), mock.patch.object(host, "stage", stage), \
                mock.patch.object(host, "run", run), mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": self.b}), \
                contextlib.redirect_stderr(io.StringIO()):
            got = packdiff.control_here(143, 9)
        self.assertEqual(got, {"pack": self.hash(self.b), "fights": [
            [{"damage": 1}, None, {"damage": 3}], [{"damage": 1}, {"damage": 2}, {"damage": 3}]]})
        self.assertEqual([x[0] for x in fought], [1, 1, 2, 2, 2, 2])
        self.assertEqual({tuple(x[1]) for x in fought}, {(143, 5, 12, 31, 44), (7, 5, 12, 31, 44)})

    def test_compare_a_real_child_says_which_pack_it_is_on(self):
        for folder in (self.a, self.b):  # no battle, so no engine
            self.assertEqual(packdiff.play_on(packdiff.Side(Path(folder), "off", ""), [], {}, packdiff.Children()),
                             {"pack": self.hash(folder), "battles": {}})

    def test_compare_starts_the_child_on_the_pack_without_the_history(self):
        seen = {}

        class Children:
            stopped, code = False, 0

            def run(self, cmd, env):
                seen.update(cmd=cmd, env=env, ask=json.loads(Path(cmd[-2]).read_text(encoding="utf-8")))
                Path(cmd[-1]).write_text('{"k1": 1}', encoding="utf-8")
                return self.code
        side = packdiff.Side(Path(self.b), "auto", "")
        self.assertEqual(packdiff.play_on(side, ["row"], {"s": "00"}, Children()), {"k1": 1})
        self.assertEqual((seen["env"]["GAMELAB_WORK_DIR"], seen["ask"]), (self.b, {"rows": ["row"], "blobs": {"s": "00"}}))
        self.assertNotIn("GAMELAB_HISTORY_DIR", seen["env"])
        self.assertEqual(seen["env"]["GAMELAB_HOTFIX"], "auto")
        Children.code = 3
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(packdiff.play_on(side, ["row"], {}, Children()), None)
        self.assertIn("code 3: 1 battles", err.getvalue())

    def test_compare_stop_ends_the_running_child_and_starts_no_other(self):
        children = packdiff.Children()
        codes = []
        thread = threading.Thread(target=lambda: codes.append(
            children.run([sys.executable, "-c", "import time; time.sleep(60)"], dict(os.environ))))
        thread.start()
        while not children.running:
            time.sleep(0.01)
        children.stop()
        thread.join(30)
        self.assertEqual(len(codes), 1)
        self.assertNotEqual(codes[0], 0)
        self.assertIsNone(children.run([sys.executable, "-c", ""], dict(os.environ)))


if __name__ == "__main__":
    unittest.main()
