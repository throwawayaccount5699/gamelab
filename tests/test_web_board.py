"""WEB-9 step 1: where a square stands and the short number form (the drawing itself: webui/test). Invented ids and names; no game data."""
import math
import subprocess
import sys
import unittest
from pathlib import Path

from gamelab.web import board


class ShortTest(unittest.TestCase):
    def test_short(self):
        for v, want in [(0, "0"), (99.5, "99"), (12345.5, "12,345"), (99999.9, "99,999"), (1e5, "100K"),
                        (99999999, "99,999K"), (1e8, "100M"), (1.25e11, "125B"), (2.02e13, "20,200B"), (2.0262e13, "20,262B"),
                        (1e14, "100T"), (-1500, "-1500"), (1234, "1234"), (9999, "9999"), (1.25e9, "1250M"), (5e15, "5000T"), (-1.5e5, "-150K")]:
            self.assertEqual(board.short(v), want, v)

    def test_short_missing(self):
        for v in (None, float("nan"), float("inf"), -math.inf, "x"):
            self.assertEqual(board.short(v), "-")
            self.assertEqual(board.full(v), "-")

    def test_full(self):
        self.assertEqual(board.full(12345.5), "12,345.5")
        self.assertEqual(board.full(1234567), "1,234,567")
        self.assertEqual(board.full(2.50), "2.5")
        self.assertEqual(board.full(0.001), "0")
        self.assertEqual(board.full(-1.256), "-1.26")


class WorldTest(unittest.TestCase):
    def test_a_square_row_and_a_row_up(self):
        self.assertEqual(board.world((0, 0)), (0.0, 0.0))
        self.assertAlmostEqual(board.world((3, 2))[0], 3 * math.sqrt(3) * board.world((0, 1))[1] / 1.5)
        self.assertGreater(board.world((0, 1))[1], 0)

    def test_negative_odd_row(self):
        x, _ = board.world((2, -3))  # row -3 is odd: shifted half a hex
        self.assertAlmostEqual(x, board.HEX_R * math.sqrt(3) * 2.5)
        x, _ = board.world((2, -2))
        self.assertAlmostEqual(x, board.HEX_R * math.sqrt(3) * 2)


class ImportTest(unittest.TestCase):
    def test_no_heavy_imports(self):
        code = ("import sys, gamelab.web.board; bad = [m for m in ('lupa', 'PIL', 'tools.share_image', "
                "'tools.hero_art', 'tools.lineup') if m in sys.modules]; print(bad)")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           cwd=Path(__file__).parent.parent)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr)


if __name__ == "__main__":
    unittest.main()
