"""SIM-20: `tools.packdiff` on made-up packs in a temporary folder."""
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import packs, packscope, paths
from gamelab.sim import host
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


if __name__ == "__main__":
    unittest.main()
