"""WEB-9 step 2: the art map: path rules, lookups, safe file access, `--count`. Invented ids and paths, synthetic PNG bytes."""
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from gamelab.web import art

PNG = art.PNG_SIGNATURE + b"\x00\x00\x00\rIHDR" + b"\x00" * 8  # 24 bytes: signature, length, IHDR, 8 bytes


def meta_db(value=None):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    if value is not None:
        db.execute("INSERT INTO meta VALUES ('art', ?)", (value,))
    return db


class ArtTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "art"
        (self.root / "icon").mkdir(parents=True)

    def put(self, name, data=PNG):
        (self.root / name).write_bytes(data)

    def test_art_meta_rejects_bad_paths(self):
        bad = ["", None, "icon/héro.png", "icon/a.jpg", "icon/../x.png", "icon\\a.png", "/icon/a.png", "..", 5]
        units = {i: {"icon": p, "faction": "icon/f.png"} for i, p in enumerate(bad)}
        units[99] = {"icon": "icon/Ok_1.PNG", "faction": None}
        got = art.load(meta_db(art.art_meta(units, {1: "icon/a.png", 2: "x.bmp"}, {3: ("icon/bg.png", None)}, 7)))
        self.assertEqual([k for k, v in got["unit"].items() if v], ["99"])
        self.assertEqual(got["unit"]["99"], "icon/Ok_1.PNG")
        self.assertEqual(got["faction"]["0"], "icon/f.png")
        self.assertEqual((got["fairy"]["1"], got["fairy"]["2"]), ("icon/a.png", ""))
        self.assertEqual((got["frame"]["3"], got["strip"]["3"]), ("icon/bg.png", ""))
        self.assertEqual(got["level_base"], 7)

    def test_load(self):
        self.assertIsNone(art.load(meta_db()))
        self.assertIsNone(art.load(meta_db("{not json")))
        self.assertIsNone(art.load(meta_db('{"version": 2, "unit": {}}')))
        self.assertIsNone(art.load(meta_db("[1]")))
        self.assertIsNotNone(art.load(meta_db(art.art_meta({}, {}, {}, 0))))

    def test_rel(self):
        a = art.load(meta_db(art.art_meta({5: {"icon": "icon/a.png", "faction": "icon/f.png"}}, {}, {}, 0)))
        self.assertEqual(art.rel(a, "unit", 5), "icon/a.png")
        self.assertEqual(art.rel(a, "faction", "5"), "icon/f.png")
        self.assertIsNone(art.rel(a, "job", 5))
        self.assertIsNone(art.rel(a, "unit", 6))
        self.assertIsNone(art.rel(None, "unit", 5))

    def test_png_file(self):
        self.put("icon/a.png")
        self.assertEqual(art.png_file(self.root, "icon/A.PNG"), (self.root / "icon/a.png").resolve())
        self.assertIsNone(art.png_file(self.root, "icon/none.png"))
        self.assertIsNone(art.png_file(None, "icon/a.png"))
        self.assertIsNone(art.png_file(self.root, "../a.png"))
        self.put("icon/bad.png", b"GIF89a" + b"\x00" * 20)
        self.assertIsNone(art.png_file(self.root, "icon/bad.png"))
        self.put("icon/big.png", PNG + b"\x00" * art.MAX_BYTES)
        self.assertIsNone(art.png_file(self.root, "icon/big.png"))
        self.put("icon/edge.png", PNG + b"\x00" * (art.MAX_BYTES - len(PNG)))
        self.assertIsNotNone(art.png_file(self.root, "icon/edge.png"))

    def test_symlink_out_refused(self):
        outside = Path(self.tmp.name) / "secret.png"
        outside.write_bytes(PNG)
        os.symlink(outside, self.root / "icon" / "link.png")
        os.symlink(outside.parent, self.root / "dirlink")
        self.assertIsNone(art.png_file(self.root, "icon/link.png"))
        self.assertIsNone(art.png_file(self.root, "dirlink/secret.png"))

    def test_url(self):
        self.put("icon/a.png")
        a = art.load(meta_db(art.art_meta({5: {"icon": "icon/a.png"}, 6: {"icon": "icon/missing.png"}}, {}, {}, 0)))
        self.assertEqual(art.url(a, self.root, "unit", 5), "/art/unit/5")
        self.assertIsNone(art.url(a, self.root, "unit", 6))
        self.assertIsNone(art.url(a, self.root, "unit", 7))
        self.assertIsNone(art.url(a, self.root, "x", 5))
        self.assertIsNone(art.url(a, None, "unit", 5))

    def test_count_cli(self):
        folder = Path(self.tmp.name) / "site"
        folder.mkdir()
        db = sqlite3.connect(folder / "site.db")
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE enemies (stage INTEGER PRIMARY KEY, json TEXT)")
        db.execute("CREATE TABLE heroes (id INTEGER PRIMARY KEY, json TEXT)")
        db.execute("CREATE TABLE names (kind TEXT, id INTEGER, name TEXT, status TEXT, codename TEXT)")
        db.execute("INSERT INTO enemies VALUES (1, '{\"units\": [{\"tid\": 5}, {\"tid\": 5}, {\"tid\": 6}]}')")
        db.execute("INSERT INTO heroes VALUES (5, '{}')")
        db.commit()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(art.main(["--count", "--dir", str(folder)]), 1)
        self.assertEqual(out.getvalue().strip(), "not built")
        db.execute("INSERT INTO meta VALUES ('art', ?)", (art.art_meta({5: {"icon": "icon/a.png"}, 6: {"icon": "icon/b.png"}}, {}, {}, 0),))
        db.commit()
        db.close()
        self.put("icon/a.png")
        lines = art.count(folder / "site.db", self.root)
        self.assertEqual(lines[0], "enemy units 1 of 2 ids, 2 of 3 tiles")
        self.assertEqual(lines[1], "heroes 1 of 1")

    def test_no_heavy_imports(self):
        import subprocess, sys
        code = "import sys, gamelab.web.art; bad = [m for m in ('lupa','PIL','tools.share_image','tools.hero_art','tools.lineup') if m in sys.modules]; print(bad)"
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parent.parent)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr)


if __name__ == "__main__":
    unittest.main()
