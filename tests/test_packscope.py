"""SIM-20: the classes of pack entries that no battle reads, the key over the others, and the table of keys."""
import contextlib
import hashlib
import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import packscope
from gamelab.paths import MARKER, InsideRepoError

K, OTHER = "0123456789abcdef", "f" * 16


ODD = ("Src/UI/../Battle/x.luae", "Src/UI/..", "Src/UI/./x.luae", "Src/UI//x.luae", "Src/UI/", "Src/UI/a\\..\\x.luae",
       "/Src/UI/x.luae", "../Src/UI/x.luae", "", None, 7)


class LeftOut(unittest.TestCase):
    def test_every_class_holds_its_own_entries(self):
        for c in packscope.LEFT_OUT:
            name = c + "Deep/Made.luae" if c.endswith("/") else c
            self.assertEqual(packscope.left_out(name), c)

    def test_what_a_battle_may_read_stays_in(self):
        for name in ("Src/Gameplay/Made.luae", "Src/Battle/Made.luae", "Src/Framework/Init.luae", "Src/App.luae",
                     "Config/Made.luae", "Tolua/tolua.luae", "Pb/igame.pbe", "Src/game_base.luae"):
            self.assertIsNone(packscope.left_out(name), name)

    def test_an_unknown_or_similar_name_stays_in(self):
        for name in ("", "Src", "Src/UI", "Src/UIMade/a.luae", "src/ui/a.luae", "X/Src/UI/a.luae", "Src/Main.luae2",
                     "Src/Main.lua", "Made/new.luae", "jsone"):
            self.assertIsNone(packscope.left_out(name), name)

    def test_a_name_not_in_normal_form_is_in_no_class(self):
        for name in ODD:
            self.assertIsNone(packscope.left_out(name), name)

    def test_a_change_of_the_classes_needs_a_new_rules_number(self):
        digest = hashlib.sha256("\n".join(packscope.LEFT_OUT).encode()).hexdigest()[:16]
        self.assertEqual((packscope.RULES, digest), (1, "b7263fae88de9ccd"), "raise RULES when LEFT_OUT changes, then pin both here")


class Key(unittest.TestCase):
    PACK = [("Config/A.luae", "1"), ("Src/Battle/B.luae", "2"), ("Src/UI/C.luae", "3")]

    def test_only_what_is_not_left_out_moves_the_key(self):
        key = packscope.battle_key(self.PACK)
        self.assertRegex(key, "^[0-9a-f]{16}$")
        self.assertEqual(packscope.battle_key(reversed(self.PACK)), key)
        for same in (self.PACK[:2], self.PACK[:2] + [("Src/UI/C.luae", "9")], self.PACK + [("jsone/new", "4")]):
            self.assertEqual(packscope.battle_key(same), key)
        for other in (self.PACK[1:], [("Config/A.luae", "9")] + self.PACK[1:], self.PACK + [("New/a.luae", "4")],
                      [("Config/A2.luae", "1")] + self.PACK[1:]):
            self.assertNotEqual(packscope.battle_key(other), key)

    def test_another_rules_number_gives_another_key(self):
        key = packscope.battle_key(self.PACK)
        with mock.patch.object(packscope, "RULES", packscope.RULES + 1):
            self.assertNotEqual(packscope.battle_key(self.PACK), key)

    def test_a_pack_that_gets_no_key(self):
        for bad in ([], self.PACK + [self.PACK[0]], self.PACK + [("Config/D.luae", None)],
                    self.PACK + [("Src/UI/D.luae", None)], self.PACK + [("Config/D.luae", "")]):
            with self.assertRaises(packscope.PackKeyError):
                packscope.battle_key(bad)


    def test_a_name_not_in_normal_form_gets_no_key(self):
        for name in ODD:
            with self.assertRaisesRegex(packscope.PackKeyError, "1 entry names .* not in normal form"):
                packscope.battle_key(self.PACK + [(name, "4")])
        packscope.battle_key(self.PACK + [("Src/..a/.b/c..luae", "4")])  # dots inside a part are fine


class Table(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "history"
        self.path = self.dir / packscope.TABLE

    def alone(self, pack):
        self.assertEqual((packscope.same(self.dir, pack), packscope.canon(self.dir, pack)), ({pack}, pack))

    def test_no_table(self):
        self.alone("p1")
        self.assertFalse(self.dir.exists())

    def test_equal_packs_and_a_third_with_another_key(self):
        for pack, key in (("p9", K), ("p1", K), ("p5", OTHER)):
            self.assertTrue(packscope.register(self.dir, pack, key, "p9"))
        for pack in ("p9", "p1"):
            self.assertEqual(packscope.same(self.dir, pack), {"p1", "p9"})
            self.assertEqual(packscope.canon(self.dir, pack), "p9")  # registered first
        self.alone("p5")
        self.alone("never registered")
        self.assertEqual([p.name for p in self.dir.iterdir()], [packscope.TABLE])  # no temporary file is left

    def test_a_pack_registered_twice_keeps_its_place(self):
        for pack in ("p1", "p2"):
            packscope.register(self.dir, pack, K, "p1")
        before = self.path.read_bytes()
        self.assertFalse(packscope.register(self.dir, "p1", K, "p1"))
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(packscope.PackKeyError):
            packscope.register(self.dir, "p1", OTHER, "p1")
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_table_that_cannot_be_used(self):
        packscope.register(self.dir, "p1", K, "p1")
        packscope.register(self.dir, "p2", K, "p1")
        good = json.loads(self.path.read_text(encoding="utf-8"))
        for text in ("", "not json", "[]", "{}", '{"rules": 1, "packs": {"p1": "k"}}', json.dumps({**good, "rules": 2})):
            self.path.write_text(text, encoding="utf-8")
            self.alone("p1")
            with self.assertRaises(packscope.PackKeyError):
                packscope.register(self.dir, "p3", K, "p1")
            self.assertEqual(self.path.read_text(encoding="utf-8"), text)  # never overwritten

    def test_null_or_malformed_keys_make_no_packs_equal(self):
        for key in (None, "", "None", 1234567890123456, K.upper(), K + "\n", K[:15], [K]):
            self.dir.mkdir(exist_ok=True)
            self.path.write_text(json.dumps({"rules": packscope.RULES, "packs": {
                p: {"key": key, "n": n} for n, p in enumerate(("p1", "p2"), 1)}}), encoding="utf-8")
            self.alone("p1")
            self.alone("p2")
            self.path.unlink()
            with self.assertRaises(packscope.PackKeyError):
                packscope.register(self.dir, "p1", key, "p1")
            self.assertFalse(self.path.exists())

    def test_the_pack_in_use_is_the_first_of_its_equals_in_every_order(self):
        for order in itertools.permutations(("use", "new", "newer")):
            for pack in order * 2:
                with contextlib.suppress(packscope.PackKeyError):
                    packscope.register(self.dir, pack, K, "use")
                self.assertEqual(packscope.canon(self.dir, "use"), "use", order)
            self.assertEqual(packscope.same(self.dir, "use"), {"use", "new", "newer"})
            self.path.unlink()

    def test_no_other_pack_before_the_pack_in_use(self):
        for in_use in ("use", ""):
            with self.assertRaisesRegex(packscope.PackKeyError, "first"):
                packscope.register(self.dir, "new", K, in_use)
        self.assertFalse(self.dir.exists())

    def test_a_pack_in_use_that_comes_after_an_equal_one(self):
        packscope.register(self.dir, "old", K, "old")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(packscope.PackKeyError, "registered before the pack in use.*"
                                    "delete the table and register again"):
            packscope.register(self.dir, "use", K, "use")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(packscope.register(self.dir, "use", OTHER, "use"))  # with another key it is first of its own

    def test_a_folder_inside_a_source_tree_is_refused(self):
        tree = self.dir.parent / "tree"
        tree.mkdir()
        (tree / MARKER).touch()
        with self.assertRaises(InsideRepoError):
            packscope.register(tree / "history", "p1", K, "p1")
        self.assertEqual([p.name for p in tree.iterdir()], [MARKER])

    def test_the_table_deleted_is_the_pack_alone_again(self):
        packscope.register(self.dir, "p1", K, "p1")
        packscope.register(self.dir, "p2", K, "p1")
        self.path.unlink()
        self.alone("p2")


if __name__ == "__main__":
    unittest.main()
