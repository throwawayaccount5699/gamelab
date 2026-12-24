"""tools.share_card on hand-made cards (made-up ids, no art): layout cases, the embedded manifest and the sample command."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

from tests.test_card_rules import rec, tables
from tools import card_rules as cr
from tools import share_card as sc

T = tables()
LATTICE = [(c, r) for r in range(2, 6) for c in range(0, 4)][:13]  # 13 made-up squares


def records(*tids, **kw):
    return {t: rec(tid=t, gemIDs=[5, 6, 7], **kw) for t in tids}


def build(units, recs=None, **kw):
    kw.setdefault("title", "Stage 1")
    kw.setdefault("footer", "Levels as of 1 Jan 2026")
    return cr.build_card(units, recs if recs is not None else records(1, 2, 3), T, **kw)


@unittest.skipIf(Image is None, "Pillow is not installed")
class Draw(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "card.png"

    def draw(self, card, art=None):
        return sc.draw(card, self.out, art, None, T)

    def test_one_hero(self):
        m = self.draw(build([("hero", 2, 1, (1, 3))], records(2)))
        self.assertEqual((len(m["units"]), len(m["cards"])), (1, 1))
        self.assertEqual(m["cards"][0]["set"], "set")

    def test_thirteen_units_on_all_squares(self):
        units = [("hero", 1, 1, LATTICE[0]), ("sub", 11, 2, LATTICE[1]), ("hero", 2, 3, LATTICE[2]),
                 ("hero", 3, 4, LATTICE[3]), ("sub", 21, 5, LATTICE[4]), ("sub", 22, 6, LATTICE[5])]
        units += [("pet", 12, 7 + i, LATTICE[6 + i]) for i in range(7)]
        card = build(units)
        card["squares"] = LATTICE
        m = self.draw(card)
        self.assertEqual((len(m["units"]), all(u["placed"] for u in m["units"])), (13, True))

    def test_neighbours_one_row_and_two_rows(self):
        for cells in ([(1, 3), (2, 3)], [(1, 3), (1, 4)]):
            card = build([("hero", 2, 1, cells[0]), ("hero", 3, 2, cells[1])], records(2, 3))
            img, m, covered, _ = sc._draw(card, None, None, T)
            self.assertEqual(len(m["units"]), 2)
            self.assertEqual(covered, 0, cells)

    def test_nearer_is_drawn_last(self):
        self.assertEqual(sc.draw_order([(0, 2), (0, 5), (0, 3)]), [1, 2, 0])
        self.assertEqual(sc.draw_order([(0, 3), (1, 3)]), [0, 1])  # a tie keeps its order

    def test_long_name_no_portrait_no_artifact_no_enemies_a_pet(self):
        t = {**T, "names": {**T["names"], "unit": {**T["names"]["unit"], "2": "A Hero Name Over Twelve"}}}
        card = cr.build_card([("hero", 2, 1, (1, 3)), ("pet", 12, 2, (2, 3))], records(2), t, title="t")
        with tempfile.TemporaryDirectory() as empty:
            m = sc.draw(card, self.out, empty, None, t)  # an art folder with no portrait files
        self.assertGreater(m["missing"], 0)
        self.assertEqual((card["artifact"], m["enemies"]), (None, 0))
        self.assertEqual([u["kind"] for u in m["units"]], ["hero", "pet"])

    def test_enemies_and_artifact(self):
        card = build([("hero", 2, 1, (1, 3))], records(2), enemies=[(12, (3, 1)), (12, (4, 1))], artifact=(900, 5))
        self.assertEqual(self.draw(card)["enemies"], 2)

    def test_an_artifact_without_a_level_draws_a_box_that_holds_its_long_name(self):
        from PIL import Image
        card = build([("hero", 2, 1, (1, 3))], records(2), artifact=(900, None))
        card["artifact"]["name"] = "A Very Long Spell Name That Needs More Room"
        self.draw(card)
        wide = Image.open(self.out)
        card2 = build([("hero", 2, 1, (1, 3))], records(2), artifact=(900, 5))
        self.draw(card2)
        plain = Image.open(self.out)
        self.assertEqual(wide.size[0], 1080)

        def red_right(im):  # the tab's right edge: the last red pixel (200, 70, 62) on the rows of the tab
            px = im.convert("RGB")
            best = 0
            for y in range(px.height):
                for x in range(px.width - 1, best, -1):
                    if px.getpixel((x, y)) == (200, 70, 62):
                        best = x
                        break
            return best
        self.assertGreater(red_right(wide), 300)  # widened past the 300 px box
        self.assertLessEqual(red_right(plain), 300)  # with a level line the box is as before

    def test_a_plate_without_a_level_draws_no_capsule(self):
        from tools.card_parts import Parts
        cx = sc._Ctx(Parts(None, None, T))
        look = {"level": 7, "quality": 9, "stars": 0, "charm": None}
        with_level, _ = sc.own_plate(cx, {"look": look, "faction": None})
        none, ax = sc.own_plate(cx, {"look": dict(look, level=None), "faction": None})

        def dark(im):  # pixels of the capsule's dark fill
            return sum(1 for r, g, b, a in im.convert("RGBA").getdata() if r < 60 and g < 60 and b < 60 and a > 100)
        self.assertGreater(dark(with_level), 100)
        self.assertEqual(dark(none), 0)
        self.assertLess(none.width, with_level.width)
        self.assertEqual(ax, none.width / 2)

    def test_six_and_seven_cards_wrap_at_five(self):
        def height(n):
            card = build([("hero", 2, 1, (1, 3))], records(2))
            hero = card["units"][0]
            card["units"] = [{**hero, "tid": 100 + i, "slot": i + 1} for i in range(n)]
            card["heroes"] = [u["tid"] for u in card["units"]]
            return sc._draw(card, None, None, T)[1]
        m5, m6, m7 = height(5), height(6), height(7)
        self.assertEqual((len(m6["cards"]), len(m7["cards"])), (6, 7))
        self.assertEqual(m6["size"][1], m7["size"][1])
        self.assertGreater(m6["size"][1], m5["size"][1])

    def test_two_units_without_a_square(self):
        card = build([("hero", 1, 1, (1, 3)), ("sub", 11, 2, None), ("pet", 12, 3, None)], records(1))
        m = self.draw(card)
        self.assertEqual([u["placed"] for u in m["units"]], [True, False, False])
        with_none = sc._draw(card, None, None, T)[1]["size"][1]
        placed = sc._draw(build([("hero", 1, 1, (1, 3)), ("sub", 11, 2, (2, 3)), ("pet", 12, 3, (3, 3))], records(1)),
                          None, None, T)[1]["size"][1]
        self.assertNotEqual(with_none, placed)

    def test_width_is_1080(self):
        self.draw(build([("hero", 2, 1, (1, 3))], records(2)))
        with Image.open(self.out) as im:
            self.assertEqual(im.width, 1080)

    def test_manifest_round_trip_and_content(self):
        card = build([("hero", 1, 1, (1, 3)), ("sub", 11, 2, (2, 3))], records(1),
                     sources={"squares": "engine", "records": "played"})
        m = self.draw(card)
        self.assertEqual(sc.read_manifest(self.out), m)
        self.assertEqual((m["design"], m["version"]), ("A", 1))
        self.assertEqual(m["sources"], {"squares": "engine", "records": "played"})
        self.assertEqual(len(m["units"][0]["portrait"]), 8)
        text = Image.open(self.out).text["gamelab-card"]
        self.assertNotIn("png", text)  # no path
        self.assertNotIn(" ", text)  # compact JSON
        self.assertEqual(sorted(m["cards"][0]), ["charm", "frame", "set", "stars", "tid"])

    def test_manifest_counts_the_board_squares(self):
        card = build([("hero", 2, 1, (1, 3))], records(2))
        self.assertEqual(self.draw(card)["squares"], 1)  # the occupied cell only
        card["squares"] = LATTICE
        self.assertEqual(self.draw(card)["squares"], 13)
        self.assertEqual(sc.read_manifest(self.out)["squares"], 13)

    def test_portrait_id(self):
        import hashlib
        self.assertEqual(sc.portrait_id("a/b.png"), hashlib.sha256(b"a/b.png").hexdigest()[:8])
        self.assertEqual(sc.portrait_id(None), "")

    def test_read_manifest_without_chunk_is_none(self):
        Image.new("RGB", (4, 4)).save(self.out)
        self.assertIsNone(sc.read_manifest(self.out))

    def test_atomic_write_leaves_no_temporary_file(self):
        self.draw(build([("hero", 2, 1, (1, 3))], records(2)))
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["card.png"])

    def test_failed_write_keeps_the_old_file(self):
        self.out.write_bytes(b"old")
        with mock.patch.object(sc, "_draw", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.draw(build([("hero", 2, 1, (1, 3))], records(2)))
        self.assertEqual(self.out.read_bytes(), b"old")

    def test_out_inside_repository_raises(self):
        from gamelab.paths import REPO_ROOT
        with self.assertRaises(Exception):
            sc.draw(build([("hero", 2, 1, (1, 3))], records(2)), REPO_ROOT / "card.png", None, None, T)
        self.assertFalse((REPO_ROOT / "card.png").exists())


class Sample(unittest.TestCase):
    def test_cases_by_plan(self):
        pools = {0: [1, 2, 3], 7: [5, 6], 8: [8]}
        cases = sc.sample_cases(pools)
        kinds = [cr.charm_set(c, T)["kind"] for c in cases]
        self.assertEqual(kinds, ["set", "set", "mixed", "mixed", "plain", "partial", "none"])
        with self.assertRaises(ValueError):
            sc.sample_cases({0: [1, 2, 3], 7: [5]})

    def test_default_output_follows_the_work_folder_share(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": d}):
            self.assertEqual(sc.default_sample_out().resolve(), (Path(d) / "share" / "sample-opt56.png").resolve())

    def test_no_site_cache_exits_2(self):
        err = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(sc, "_site_cache", return_value=Path(d) / "site.db"), \
                mock.patch("sys.stderr") as se:
            se.write.side_effect = err.append
            self.assertEqual(sc.sample(Path(d) / "x.png"), 2)
        self.assertIn("tools.web build", "".join(err))


if __name__ == "__main__":
    unittest.main()
