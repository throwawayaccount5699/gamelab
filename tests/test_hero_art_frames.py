"""tools.hero_art frames: the pure rules on hand-made dicts (no pack, no UnityPy)."""
import json
import tempfile
import unittest
from pathlib import Path

from tools import hero_art as ha
from tools.hero_art import FramesError


def rect(**kw):
    return {"anchor_min": [0, 0], "anchor_max": [1, 1], "pos": [0, 0], "size": [0, 0], "pivot": [0.5, 0.5], **kw}


def card(shift=0.0, where="x"):
    kids = [{"name": ha.CARD, "parent": None, "active": True, **rect(size=[100, 160])}]
    kids += [{"name": n, "parent": ha.CARD, "active": True, **rect(pos=[shift if n == ha.TEN[8] else 0, 0])}
             for n in ha.TEN]
    return {"where": where, "root": rect(size=[100.0, 160.0]), "children": kids}


def found(**kw):
    sprites = {("cab", 1 + k): {f"s{k}"} for k in range(1, 8)}
    mx = {k: [{"bg": rect(size=[2, 2]), "ptr": (1, 1 + k), "cab": "cab"}] for k in range(1, 8)}
    return {"sprites": sprites, "pid": {}, "cards": [card()], "max": mx, **kw}


class Rules(unittest.TestCase):
    def test_quality_key(self):
        self.assertEqual([ha.quality_key(k) for k in (1, 6, 7)], ["12", "17", "wing"])
        with self.assertRaises(FramesError):
            ha.quality_key(8)

    def test_agree(self):
        self.assertEqual(ha.agree([card(where="a"), card(where="b")])[0]["where"], "a")
        inst, counts = ha.agree([card(5.7, "a"), card(0, "b"), card(0, "c")])
        self.assertEqual((inst["where"], counts), ("b", [2, 1]))

    def test_tie_and_empty_exit(self):
        with self.assertRaisesRegex(FramesError, "no majority"):
            ha.agree([card(), card(5.7)])
        with self.assertRaisesRegex(FramesError, "not found"):
            ha.agree([])

    def test_resolve_sprite(self):
        by_cab = {("C", 5): {"x"}, ("C", 6): {"x", "y"}}
        by_pid = {5: {"x"}, 6: {"x", "y"}, 7: {"z"}}
        self.assertEqual(ha.resolve_sprite((2, 5), "C", by_cab, by_pid, "t"), "x")
        self.assertEqual(ha.resolve_sprite((2, 7), "D", by_cab, by_pid, "t"), "z")  # path id only
        with self.assertRaisesRegex(FramesError, "no name"):
            ha.resolve_sprite((2, 9), "C", by_cab, by_pid, "t")
        with self.assertRaisesRegex(FramesError, "2 names"):
            ha.resolve_sprite((2, 6), "C", by_cab, by_pid, "t")

    def test_rects(self):
        c = ha.resolved_rects(card())
        kid = next(k for k in c["children"] if k["name"] == ha.TEN[0])
        self.assertEqual(kid["rect"], [0.0, 0.0, 100.0, 160.0])

    def test_build_frames(self):
        with tempfile.TemporaryDirectory() as d:
            doc, files = ha.build_frames(found(), d)
            self.assertEqual((files, len(doc["card"]["children"])), (0, 10))
            self.assertEqual(doc["frames"], {"12": "s1", "13": "s2", "14": "s3", "15": "s4", "16": "s5", "17": "s6", "wing": "s7"})
            p = Path(d, "ui", "sprites", "common")
            p.mkdir(parents=True)
            (p / "s1.png").write_bytes(b"x")
            self.assertEqual(ha.build_frames(found(), d)[1], 1)
            json.dumps(doc)

    def test_build_errors(self):
        f = found()
        del f["max"][3]
        with self.assertRaisesRegex(FramesError, "max3"):
            ha.build_frames(f, ".")
        f = found()
        f["sprites"][("cab", 3)] = {"a", "b"}
        with self.assertRaisesRegex(FramesError, "2 names"):
            ha.build_frames(f, ".")
        f = found()
        f["sprites"].pop(("cab", 3))
        with self.assertRaisesRegex(FramesError, "no name"):
            ha.build_frames(f, ".")
        f = found(cards=[])
        with self.assertRaisesRegex(FramesError, "not found"):
            ha.build_frames(f, ".")

    def test_unloadable_bundle_skipped_and_counted(self):
        class Env:
            objects = []

        def load(b):
            if b.endswith(b"bad"):
                raise ValueError("bad bundle")
            return Env()

        skipped = [0]
        ha.scan_pack(b"UnityFS\x00ok" + b"UnityFS\x00bad" + b"UnityFS\x00ok2", load, skipped, found())
        self.assertEqual(skipped[0], 1)

    def test_output_inside_repo_refused(self):
        from gamelab.paths import REPO_ROOT, ensure_outside_repo
        with self.assertRaises(Exception):
            ensure_outside_repo(REPO_ROOT / "card_frames.json")

    def test_missing_pack_exits_1(self):
        self.assertEqual(ha.main(["frames", "--apk", "/nonexistent/pack.apk"]), 1)


if __name__ == "__main__":
    unittest.main()
