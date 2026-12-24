"""gamelab.packs: which pack plays which battle version, and where a pack's folder is."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import packs, paths


def make_pack(folder, *files):
    for rel in files:
        p = Path(folder, "igame", rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")


class PackOf(unittest.TestCase):
    def test_version_125010_has_its_own_pack(self):
        self.assertEqual(packs.pack_of(125010), "v125010")

    def test_every_other_version_plays_on_the_hot_update_pack(self):
        for v in (126008, 125003, 0):
            self.assertEqual(packs.pack_of(v), "hotupdate")

    def test_names_start_with_the_default_and_are_folder_safe(self):
        self.assertEqual(packs.names()[0], "hotupdate")
        for n in packs.names():
            self.assertRegex(n, r"^[a-z0-9][a-z0-9-]*$")

    def test_real_registry(self):
        self.assertEqual(packs.names(), ["hotupdate", "v125010"])


class Folder(unittest.TestCase):
    def test_folders(self):
        w = Path("/x/afk-work")
        self.assertEqual(packs.folder("hotupdate", w), Path("/x/afk-work-hotupdate"))
        self.assertEqual(packs.folder("v125010", w), w / "packs" / "v125010")
        with self.assertRaises(ValueError):
            packs.folder("nosuch", w)


class Available(unittest.TestCase):
    def test_needs_both_files(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(packs.available(Path(d, "missing")))
            make_pack(Path(d, "one"), "Src/game_base.luae")
            self.assertFalse(packs.available(Path(d, "one")))
            make_pack(Path(d, "two"), "Pb/igame.pbe")
            self.assertFalse(packs.available(Path(d, "two")))
            make_pack(Path(d, "both"), "Src/game_base.luae", "Pb/igame.pbe")
            self.assertFalse(packs.available(Path(d, "both")))  # no request key yet
            Path(d, "both", "keys").mkdir()
            Path(d, "both", "keys", "request.key").write_bytes(b"k")
            self.assertTrue(packs.available(Path(d, "both")))


class ManifestHash(unittest.TestCase):
    def test_empty_without_a_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(packs.manifest_hash(d), "")

    def test_equals_lineup_pack_hash_under_that_work_folder(self):
        try:
            from tools import lineup
        except ImportError:
            self.skipTest("lineup needs lupa")
        with tempfile.TemporaryDirectory() as d:
            make_pack(d, "manifest.json")
            Path(d, "igame", "manifest.json").write_bytes(b'{"a": 1}')
            with mock.patch.dict(os.environ, {paths.WORK_DIR_ENV: d}):
                self.assertEqual(packs.manifest_hash(d), lineup.pack_hash())
            self.assertRegex(packs.manifest_hash(d), r"^[0-9a-f]{16}$")


if __name__ == "__main__":
    unittest.main()
