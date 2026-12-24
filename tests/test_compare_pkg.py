import json
import tempfile
import unittest
from pathlib import Path

from tests.test_pkg import KEY, container, encrypt, index
from tools import compare_pkg, decode_pkg


class ComparePkg(unittest.TestCase):
    def test_compare_and_counts(self):
        old = {"Src/a.luae": "1", "Src/b.luae": "2", "Pb/igame.pbe": "3", "Config/x.luae": "4"}
        new = {"Src/a.luae": "1", "Src/b.luae": "9", "Pb/igame.pbe": "3", "Src/c.luae": "5"}
        result = compare_pkg.compare(old, new)
        self.assertEqual(result, {"Config/x.luae": "removed", "Pb/igame.pbe": "same", "Src/a.luae": "same",
                                  "Src/b.luae": "changed", "Src/c.luae": "added"})
        per = compare_pkg.counts(result)
        self.assertEqual(per["Src"], {"same": 1, "changed": 1, "added": 1})
        self.assertEqual(per["Config"], {"removed": 1})

    def test_failed_entries_are_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "manifest.json"
            p.write_text(json.dumps({"entries": [{"name": "a", "sha256": "x"}, {"name": "b", "error": "bad"}]}))
            self.assertEqual(compare_pkg.load(p), {"a": "x", "b": None})
        result = compare_pkg.compare({"a": None, "b": "1", "c": None}, {"a": "1", "b": None, "d": None})
        self.assertEqual(result, {"a": "unknown", "b": "unknown", "c": "unknown", "d": "unknown"})


class DecodeFolder(unittest.TestCase):
    """A folder holding igame.pkg + igame.pkg.bin (the Android hot update, LD-12) decodes like a build."""

    def test_folder_pack(self):
        e1, e2 = encrypt(container(b"\x1bLuaT one")), encrypt(container(b"two"))
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "pack", Path(d) / "out"
            src.mkdir()
            out.mkdir()
            (src / "igame.pkg").write_bytes(e1 + e2)
            (src / "igame.pkg.bin").write_bytes(index([("Src/a.luae", 0, len(e1)), ("Pb/b", len(e1), len(e2))]))
            entries, total, ok, failed, kinds = decode_pkg.decode_build(src, out.resolve(), KEY)
            self.assertEqual((len(entries), total, sum(failed.values())), (2, len(e1) + len(e2), 0))
            self.assertEqual(kinds, {"lua 5.4 bytecode": 1, "other": 1})
            self.assertEqual((out / "Pb" / "b").read_bytes(), b"two")
            self.assertEqual(len(compare_pkg.load(out / "manifest.json")), 2)


if __name__ == "__main__":
    unittest.main()
