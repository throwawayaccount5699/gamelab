"""tools.share_image layout, tools.formation_card and tools.hero_art on hand-made data (no game data)."""
import contextlib
import io
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import formation_card as fc
from tools import hero_art
from tests.test_card_rules import rec, tables
from tools import card_rules, share_card, share_image, stage_pngs
from tools.share_image import artifact_label, check_team, layout
from gamelab.web.board import world


class ShareImage(unittest.TestCase):
    def test_artifact_label_prefers_english_name(self):
        self.assertEqual(artifact_label((8005, 23, "cfg"), {}), "Artifact 8005 lv 23: cfg")
        self.assertEqual(artifact_label((8005, 23, "cfg"), {"8005": "Wind"}), "Artifact 8005 lv 23: Wind")
        self.assertEqual(artifact_label((7, 1, ""), {}), "Artifact 7 lv 1")
        self.assertEqual(artifact_label(None, {}), "")

    def test_layout_shape_is_json_ready(self):
        units = [(97, 4, -21.0, -19.8, False, "a"), (5001, 7, -20.0, -21.5, True, "")]
        got = layout(8200901, 3, "90-1", (97, 124), 1, 2.5e12, units)
        self.assertEqual(json.loads(json.dumps(got)), got)
        self.assertEqual(got["units"][1], {"tid": 5001, "slot": 7, "x": -20.0, "y": -21.5, "pet": True, "name": ""})
        self.assertIsNone(got["artifact"])
        self.assertNotIn("enemies", got)

    def test_layout_extras_add_art_levels_and_enemies(self):
        units = [(97, 4, -21.0, -19.8, False, "a"), (5001, 7, -20.0, -21.5, True, "")]
        extras = {"art": {97: {"icon": "UI/Icon/Hero/h97.png", "faction": "f", "job": "j"}},
                  "heroes": {97: {"level": 444, "ep_level": 550, "quality": 9}}, "knight_max": 240,
                  "frames": {9: ("UI/Sprites/Common/bg.png", "UI/Sprites/Common/strip.png")},
                  "enemies": [{"tid": 8, "x": -19.0, "y": -13.2, "level": 300}], "artifact_icon": "UI/Icon/Fairy/a.png"}
        got = layout(1, 1, "1", (97,), 1, 1.0, units, (8005, 23, "n"), extras)
        self.assertEqual(json.loads(json.dumps(got)), got)
        self.assertEqual((got["units"][0]["level"], got["units"][0]["quality"], got["units"][0]["icon"]),
                         (790, 9, "UI/Icon/Hero/h97.png"))
        self.assertEqual(got["units"][0]["frame"], "UI/Sprites/Common/bg.png")
        self.assertNotIn("level", got["units"][1])
        self.assertEqual(got["enemies"], [{"tid": 8, "x": -19.0, "y": -13.2, "level": 300}])
        self.assertEqual(got["artifact"]["icon"], "UI/Icon/Fairy/a.png")


class FormationCard(unittest.TestCase):
    def test_display_level_follows_the_icon_setter(self):
        self.assertEqual(fc.display_level(444, 550, 240), 790)  # season: knight max + epLevel
        self.assertEqual(fc.display_level(444, 550, 240, fake_level=5), 795)
        self.assertEqual(fc.display_level(444, 550, 240, display_ep_level=100), 340)
        self.assertEqual(fc.display_level(444, 550, 240, display_ep_level=0), 240)  # out-of-season path, capped
        self.assertEqual(fc.display_level(200, 0, 240), 200)
        self.assertEqual(fc.display_level(444, 0, 240), 240)  # own hero capped at knight max
        self.assertEqual(fc.display_level(444, 0, 240, own=False), 444)
        self.assertEqual(fc.display_level(100, 0, 240, display_lv=150), 150)

    def test_art_skips_corrupt_files(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "ui" / "icon" / "a.png"
            f.parent.mkdir(parents=True)
            f.write_bytes(b"\x89PNG broken")
            self.assertIsNone(fc.Art(d).get("UI/Icon/a.png"))
            self.assertIsNone(fc.Art(d).get("UI/Icon/missing.png"))

    def test_lattice_holds_the_points_and_its_rows_alternate(self):
        pts = [(-21.0, -19.8), (-18.1, -21.45), (-17.15, -23.1)]
        tiles = fc.lattice(pts, 0)
        for x, y in pts:
            self.assertTrue(any(abs(x - tx) < 0.1 and abs(y - ty) < 1e-9 for tx, ty in tiles), (x, y))
        rows = sorted({round(y, 6) for _, y in fc.lattice(pts, 1)})
        self.assertEqual(len(rows), 5)  # 3 rows + 1 margin row each side

    def test_projection_x_right_y_up_squashed(self):
        p = fc.Projection.fit([(0, 0), (2, 2)], (0, 0, 1000, 1000), max_scale=100)
        (x0, y0), (x1, y1) = p(0, 0), p(2, 2)
        self.assertAlmostEqual(x1 - x0, 200)
        self.assertAlmostEqual(y0 - y1, 200 * fc.TILT)  # y up on screen, scaled by the tilt
        corners = p.hexagon(0, 0)
        self.assertEqual(len(corners), 6)
        self.assertAlmostEqual(min(c[1] for c in corners), y0 - fc.HEX_R * 100 * fc.TILT)  # pointy top


class HeroArt(unittest.TestCase):
    def test_astc_block_from_raw_size(self):
        self.assertEqual(hero_art.astc_block(180, 248, 20160), (6, 6))  # ceil(180/6) * ceil(248/6) * 16
        self.assertEqual(hero_art.astc_block(8, 8, 64), (4, 4))
        with self.assertRaises(ValueError):
            hero_art.astc_block(10, 10, 17)

    def test_decode_ast_void_extent_block(self):
        import lz4.block
        blk = b"\xfc\xfd\xff\xff\xff\xff\xff\xff" + struct.pack("<4H", 0xFFFF, 0, 0, 0xFFFF)  # constant red
        raw = blk * 4  # 12 x 7 at 6x6: 2 x 2 blocks
        data = b"AST" + struct.pack("<HHBI", 12, 7, 13, len(raw)) + lz4.block.compress(raw, store_size=False)
        im = hero_art.decode_ast(data)
        self.assertEqual(im.size, (12, 7))
        self.assertEqual(im.getpixel((11, 6)), (255, 0, 0, 255))
        with self.assertRaises(ValueError):
            hero_art.decode_ast(b"\x89PNG....")
        head = b"AST" + struct.pack("<HHBI", 12, 7, 13, len(raw))
        with self.assertRaises(ValueError):  # corrupt LZ4
            hero_art.decode_ast(head + b"\xff" * 8)
        with self.assertRaises(ValueError):  # short block: fewer bytes than the header says
            hero_art.decode_ast(head + lz4.block.compress(raw[:32], store_size=False))
        with self.assertRaises(ValueError):  # zero size
            hero_art.decode_ast(b"AST" + struct.pack("<HHBI", 0, 7, 13, 64) + b"\x00" * 8)

    def test_icon_rel_and_art_file(self):
        self.assertEqual(hero_art.icon_rel("x/Hero", "x/Hero/A.png"), ("hero", "a.png"))
        self.assertEqual(hero_art.icon_rel("x/icon", "x/icon/hero/a.png"), ("hero", "a.png"))
        self.assertEqual(hero_art.art_file("UI/Icon/Hero/A.png", "/w/art"), Path("/w/art/ui/icon/hero/a.png"))
        self.assertIsNone(hero_art.art_file("", "/w/art"))


class CheckTeam(unittest.TestCase):
    OWNED, SLOTS = {1, 2, 3, 4, 5, 6}, [10, 11, 12, 13, 14]

    def test_rejected(self):
        for team, word in (([], "empty"), ([1, 2, 1], "hero 1"), ([1, 99], "hero 99"),
                           ([1, 2, 3, 4, 5, 6], "6 heroes")):
            with self.subTest(team=team), self.assertRaises(ValueError) as cm:
                check_team(team, self.OWNED, self.SLOTS)
            self.assertIn(word, str(cm.exception))

    def test_accepted_and_order_kept(self):
        for team in ([5, 3, 1, 2, 4], [3, 1], [6]):
            with self.subTest(team=team):
                got = list(team)
                self.assertIsNone(check_team(got, self.OWNED, self.SLOTS))
                self.assertEqual(got, team)


def at(cell, dx=0.0):
    x, y = world(cell)
    return x + dx, y


class Render(unittest.TestCase):
    """`render` with `units_on_field` patched to hand-made units: no battle is played."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.d / "work")})
        env.start()
        self.addCleanup(env.stop)
        self.out = self.d / "out" / "card.png"

    def field(self, units, heroes=None, enemies=(), res=1, quality=10, **extras):
        heroes = {1: {"level": 100, "ep_level": 5, "quality": quality, "record": rec(tid=1, quality=quality, gemIDs=[5, 6, 7])}} \
            if heroes is None else heroes
        ex = {"enemies": list(enemies), "heroes": heroes, "art": {}, "knight_max": 240, "frames": {}, "artifact_icon": None,
              "buff": "none", "tables": tables(), "login_ms": 1_700_000_000_000, **extras}
        return mock.patch.object(share_image, "units_on_field", return_value=(
            units, (res, 2e9), (3, "3-1"), (900, 5, "Relic"), [(7, res, 2e9), (8, 2, 1e9)], ex))

    def render(self, units, art=None, **kw):
        with self.field(units, **kw), contextlib.redirect_stdout(io.StringIO()) as buf:
            got = share_image.render(["c"], 1, [1], self.out, art=art or self.d / "no-art")
        return got, buf.getvalue()

    def test_pair_hero_and_its_sub_are_hero_and_sub(self):
        (data, runs, art, missing, root, buff, names), _ = self.render(
            [(1, 1, *at((2, 3)), False, "a"), (11, 2, *at((3, 3)), False, "b")])
        m = share_card.read_manifest(self.out)
        self.assertEqual([(u["kind"], u["tid"], u["slot"], u["placed"]) for u in m["units"]],
                         [("hero", 1, 1, True), ("sub", 11, 2, True)])
        self.assertEqual((len(m["cards"]), m["sources"]), (1, {"squares": "engine", "records": "played"}))
        self.assertEqual(m["cards"][0]["set"], "set")
        self.assertEqual(missing, m["missing"])
        self.assertGreater(missing, 0)  # no art folder: drawn with fallbacks, counted

    def test_camp_pet_and_its_subordinate_are_pets(self):
        self.render([(1, 1, *at((2, 3)), False, "a"), (12, 5, *at((4, 3)), True, "p"), (22, 6, *at((5, 3)), True, "q")])
        self.assertEqual([u["kind"] for u in share_card.read_manifest(self.out)["units"]], ["hero", "pet", "pet"])

    def test_cells_records_and_footer(self):
        t = tables()
        units = [(1, 1, *at((2, 3)), False, "a"), (11, 2, *at((3, 3)), False, "b")]
        card, off = share_image.build_card([1], units, [{"tid": 2, "x": at((5, 1))[0], "y": at((5, 1))[1]}], t,
                                           {1: rec(tid=1, gemIDs=[1, 2, 3])}, (900, 5), [(7, 1, 2e9), (8, 2, 1e9)], 3, "3-1",
                                           1_700_000_000_000)
        self.assertEqual([u["cell"] for u in card["units"]], [[2, 3], [3, 3]])
        self.assertEqual(card["enemies"][0]["cell"], [5, 1])
        self.assertEqual(card["units"][0]["look"]["set"]["kind"], "plain")  # the record's charms
        self.assertEqual((off, card["footer"], card["title"]), (0, "Levels as of 14 Nov 2023", "Stage 3-1"))
        self.assertEqual(card["result"], {"line": 3, "wins": 1, "seeds": 2, "damage": 3e9})
        self.assertEqual(card["squares"], [(2, 3), (3, 3)])

    def test_cards_follow_the_team_order(self):
        units = [(1, 1, *at((2, 3)), False, "a"), (3, 4, *at((3, 3)), False, "b"), (2, 2, *at((4, 3)), False, "c"),
                 (12, 5, *at((5, 3)), True, "p"), (21, 6, *at((6, 3)), False, "s")]
        t = tables()
        recs = {h: rec(tid=h) for h in (1, 2, 3)}
        card, _ = share_image.build_card([3, 1, 2], units, [], t, recs, None, [(7, 1, 1.0)], 3, "3-1", None)
        self.assertEqual(card["heroes"], [3, 1, 2])
        self.assertEqual([u["kind"] for u in card["units"]], ["hero", "hero", "hero", "sub", "pet"])

    def test_a_new_picture_and_a_redraw_draw_the_same_board(self):
        squares = {str(i): [i % 4, 2 + i // 4] for i in range(1, 14)}  # the player's 13 squares of the stage's map
        units = [(1, 1, *at((2, 3)), False, "a"), (11, 2, *at((3, 3)), False, "b")]
        foes = [{"tid": 2, "x": at((5, 1))[0], "y": at((5, 1))[1]}]
        recs = {1: rec(tid=1)}
        new, _ = share_image.build_card([1], units, foes, tables(), recs, None, [(7, 1, 1.0)], 3, "3-1", None, squares)
        old = card_rules.build_card([("hero", 1, 1, (2, 3)), ("sub", 11, 2, (3, 3))], recs, tables(), [(2, (5, 1))],
                                    "Stage 3-1", {"line": 3, "wins": 1, "seeds": 1, "damage": 1.0}, None, {})
        old["squares"] = [tuple(c) for c in squares.values()]  # redraw_cards: the site cache's squares row
        self.assertEqual(sorted(new["squares"]), sorted(old["squares"]))
        outs = []
        for card in (new, old):
            _, manifest, _, _ = share_card._draw(card, None, None, tables())
            outs.append((manifest["size"], manifest["squares"]))
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(outs[0][1], 13)

    def test_render_uses_the_stage_squares_for_the_board(self):
        squares = {str(i): [i % 4, 2 + i // 4] for i in range(1, 14)}
        with self.field([(1, 1, *at((2, 3)), False, "a")], squares=squares), contextlib.redirect_stdout(io.StringIO()):
            share_image.render(["c"], 1, [1], self.out, art=self.d / "no-art")
        self.assertEqual(share_card.read_manifest(self.out)["squares"], 13)

    def test_without_stage_squares_the_board_holds_the_occupied_cells(self):
        _, text = self.render([(1, 1, *at((2, 3)), False, "a"), (11, 2, *at((3, 3)), False, "b")])
        self.assertEqual(share_card.read_manifest(self.out)["squares"], 2)

    def test_off_centre_units_are_counted_and_printed(self):
        _, text = self.render([(1, 1, *at((2, 3), 0.5), False, "a")])
        self.assertIn("1 units stand more than 0.25", text)
        _, text = self.render([(1, 1, *at((2, 3), 0.1), False, "a")])
        self.assertNotIn("stand more than", text)

    def test_hero_missing_from_the_login_raises(self):
        with self.assertRaises(ValueError):
            self.render([(1, 1, *at((2, 3)), False, "a")], heroes={})
        self.assertFalse(self.out.exists())

    def test_no_art_folder_with_a_peak_quality_still_draws(self):
        (_, _, _, missing, _, _, _), _ = self.render([(1, 1, *at((2, 3)), False, "a")], quality=12)
        self.assertTrue(self.out.is_file())
        self.assertGreater(missing, 0)

    def test_res_none_raises_before_any_file_is_written(self):
        with self.assertRaises(RuntimeError):
            self.render([(1, 1, *at((2, 3)), False, "a")], res=None)
        self.assertFalse(self.out.exists())

    def test_no_language_table_gives_config_names(self):
        seen = []
        with mock.patch.object(stage_pngs, "english_text", return_value=None), \
                mock.patch("tools.card_tables.read", side_effect=lambda lua, text=None: seen.append(text) or {}):
            share_image.read_tables(object())
        self.assertEqual(seen, [None])


class CodeFiles(unittest.TestCase):
    def test_result_key_files_are_the_five_it_holds_today(self):
        self.assertEqual(stage_pngs.CODE_FILES, ("tools/lineup.py", "tools/share_image.py", "tools/phase_buff.py",
                                                 "tools/formation_card.py", "tools/what_if.py"))


if __name__ == "__main__":
    unittest.main()
