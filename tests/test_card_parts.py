"""tools.card_parts on synthetic art: made-up paths, solid-colour PNGs, no game data."""
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

from tools import card_parts as cp
from tools.hero_art import TEN

SPRITES = {"ui/sprites/common/bg1.png": (200, 80, 80, 255), "ui/sprites/common/frame1.png": (250, 220, 90, 255),
           "ui/sprites/common/c6.png": (80, 160, 220, 255), "ui/sprites/common/cs.png": (160, 80, 220, 255),
           "ui/sprites/common/star.png": (255, 255, 120, 255), "ui/sprites/common/fac.png": (90, 90, 90, 255),
           "ui/icon/hero/h1.png": (60, 140, 90, 255), "ui/icon/logo/l7.png": (20, 20, 20, 255)}
# made-up geometry: the child names are the identifiers the code looks up (tools.hero_art.TEN), the numbers are invented
FRAMES = {"card": {"size": [90, 120], "children": [{"name": n, "rect": [i, i, 40 + 3 * i, 60 + 4 * i]}
                                                   for i, n in enumerate(TEN)]},
          "frames": {"12": "frame1"}}
TABLES = {"charm_sprites": {"4": "UI/Sprites/Common/c6.png", "6": "UI/Sprites/Common/c6.png",
                            "8": "UI/Sprites/Common/c6.png", "10": "UI/Sprites/Common/c6.png",
                            "series": "UI/Sprites/Common/cs.png"},
          "icon": {"bg": {"12": "UI/Sprites/Common/bg1.png"}}}


def make_art(root, skip=()):
    for rel, col in SPRITES.items():
        if rel in skip:
            continue
        p = Path(root, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (40, 40), col).save(p)


def unit(**look):
    lk = {"level": 990, "quality": 12, "bg": "UI/Sprites/Common/bg1.png", "strip": None, "plus": None, "frame": "12",
          "frame_sprite": "frame1", "charm": 6, "stars": 3, "star_sprite": "UI/Sprites/Common/star.png", **look}
    return {"tid": 1, "kind": "hero", "name": "Hero", "portrait": "UI/Icon/Hero/h1.png",
            "card_portrait": "UI/Icon/Hero/h1.png", "faction": "UI/Sprites/Common/fac.png", "look": lk}


def sline(kind, name=None, logo=None, tier="VI", gems=(1, 2, 3), charm=6):
    return {"charm": charm, "set": {"kind": kind, "series": 7, "name": name, "logo": logo, "tier": tier, "gems": list(gems)}}


@unittest.skipIf(Image is None, "Pillow is not installed")
class Parts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.art = self.tmp.name
        make_art(self.art)

    def parts(self, frames=FRAMES, art="default"):
        return cp.Parts(self.art if art == "default" else art, frames, TABLES)

    def test_no_art_root_every_function_returns_an_image(self):
        p = cp.Parts(None, None, TABLES)
        u = unit()
        self.assertIsInstance(p.hero_card(u, 120), Image.Image)
        self.assertIsInstance(p.plate(u, 56), Image.Image)
        self.assertIsInstance(p.unit_portrait(u, 50, 60), Image.Image)
        self.assertIsInstance(p.unit_portrait(u, 50, 60, "round"), Image.Image)
        self.assertIsInstance(p.star_row(3, "x.png", 100), Image.Image)
        self.assertIsInstance(p.charm_icon(6, 30), Image.Image)
        self.assertIsInstance(p.set_line(sline("plain", tier="VI"), 190), Image.Image)
        self.assertTrue(p.missing)

    def test_no_frames_file_no_front_frame_and_listed(self):
        p = self.parts(frames=None)
        with_frames = self.parts().hero_card(unit(), 120)
        without = p.hero_card(unit(), 120)
        self.assertIn("card_frames.json", p.missing)
        self.assertEqual(without.size, with_frames.size)
        self.assertNotEqual(without.tobytes(), with_frames.tobytes())
        self.assertNotIn("UI/Sprites/Common/frame1.png", p.missing)  # not asked for: no front frame

    def test_five_kinds(self):
        p = self.parts()
        self.assertIsNone(p.set_line(sline("none"), 190))
        for look in (sline("partial", gems=[1, 2]), sline("set", "Seven", "UI/Icon/Logo/l7.png"), sline("mixed"),
                     sline("plain")):
            im = p.set_line(look, 190)
            self.assertIsInstance(im, Image.Image)
            self.assertLessEqual(im.width, 190)
        self.assertEqual(p.missing, [])

    def test_set_without_logo_file_is_name_only_and_listed(self):
        p = self.parts()
        with_logo = p.set_line(sline("set", "Seven", "UI/Icon/Logo/l7.png"), 190)
        gone = self.parts()
        no = gone.set_line(sline("set", "Seven", "UI/Icon/Logo/absent.png"), 190)
        self.assertIn("UI/Icon/Logo/absent.png", gone.missing)
        self.assertLess(no.width, with_logo.width)
        self.assertEqual(no.width + cp.LINE_ICON + 6, with_logo.width)

    def test_text_only_when_no_charm_icon(self):
        p = self.parts()
        with_icon = p.set_line(sline("mixed", charm=6), 190)
        text_only = p.set_line(sline("mixed", charm=None), 190)
        self.assertEqual(text_only.width + cp.LINE_ICON + 6, with_icon.width)
        self.assertIsInstance(p.set_line(sline("plain", charm=None), 190), Image.Image)

    def test_long_name_wraps_tier_and_stays_inside(self):
        from PIL import ImageDraw
        p = self.parts()
        font = p.fonts()(cp.LINE_TEXT)
        probe = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
        name, tier = "SixteenLettersNm", "VI++"
        # a width where the name fits beside the icon but "name tier" does not (the plan's 190 px with this font)
        max_w = round(probe.textlength(name, font=font)) + cp.LINE_ICON + 6 + 2
        look = sline("set", name, "UI/Icon/Logo/l7.png", tier=tier)
        im = p.set_line(look, max_w)
        wide = p.set_line(look, 1000)
        self.assertLessEqual(im.width, max_w)
        self.assertGreaterEqual(im.height, round(cp.LINE_TEXT * 1.25) * 2)  # two lines
        self.assertLess(wide.height, im.height)  # one line when it fits
        self.assertLessEqual(p.set_line(look, 190).width, 190)

    def test_body_widths(self):
        p = self.parts()
        for w in (104, 120, 168):
            px, py, bh = cp.card_pad(w)
            im = p.hero_card(unit(), w)
            self.assertEqual(im.size, (w + 2 * px, bh + 2 * py))

    def test_stars_zero_and_six(self):
        p = self.parts()
        self.assertIsNone(p.star_row(0, "UI/Sprites/Common/star.png", 100))
        row = p.star_row(6, "UI/Sprites/Common/star.png", 150)
        self.assertEqual(row.width, 150)
        self.assertIsInstance(p.hero_card(unit(stars=0), 120), Image.Image)
        self.assertIsInstance(p.hero_card(unit(stars=6), 120), Image.Image)

    def test_level_digits(self):
        p = self.parts()
        sizes = {p.hero_card(unit(level=n), 120).size for n in (3, 4, 990, 1240)}
        self.assertEqual(len(sizes), 1)

    def test_corrupt_png_is_absent(self):
        Path(self.art, "ui/sprites/common/bg1.png").write_bytes(b"not a png")
        p = self.parts()
        self.assertIsInstance(p.hero_card(unit(), 120), Image.Image)
        self.assertIn("UI/Sprites/Common/bg1.png", p.missing)

    def test_charm_icon_table_empty_lists_it_and_still_draws(self):
        p = cp.Parts(self.art, FRAMES, {**TABLES, "charm_sprites": {}})
        self.assertIsInstance(p.charm_icon(6, 30), Image.Image)
        self.assertIn("charm icon 6", p.missing)
        self.assertIsInstance(p.hero_card(unit(), 120), Image.Image)

    def test_missing_is_listed_once(self):
        p = cp.Parts(self.art, FRAMES, TABLES)
        p.get("ui/icon/none.png")
        p.get("ui/icon/none.png")
        self.assertEqual(p.missing.count("ui/icon/none.png"), 1)

    def test_no_pil_at_import(self):
        import subprocess
        import sys
        out = subprocess.run([sys.executable, "-c", "import tools.card_parts, sys; print('PIL' in sys.modules)"],
                             capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, "False")


if __name__ == "__main__":
    unittest.main()
