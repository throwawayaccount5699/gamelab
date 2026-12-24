"""WEB-9 step 1: the board drawing and the short number form. Invented ids and names; no game data."""
import math
import re
import subprocess
import sys
import unittest
from pathlib import Path

from gamelab.web import board
from gamelab.web.pages import _xy
from tools.formation_card import HEX_R


def foe(tid, cell, name="Orc", **kw):
    return dict(tid=tid, cell=cell, name=name, face=f"/art/unit/{tid}", fac=f"/art/faction/{tid}", **kw)


def tokens(svg):
    return re.findall(r'<g class="tok ([^"]*)" data-tid="(\d+)"[^>]*>', svg)


class ShortTest(unittest.TestCase):
    def test_short(self):
        for v, want in [(0, "0"), (99.5, "99"), (12345.5, "12,345"), (99999.9, "99,999"), (1e5, "100K"),
                        (99999999, "99,999K"), (1e8, "100M"), (1.25e11, "125B"), (3.03e13, "30,300B"), (3.0363e13, "30,363B"),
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
    def test_world_matches_pages(self):
        for cell in [(0, 0), (3, 2), (-7, -10), (2, -3), (-4, -1), (5, 7)]:
            x, y = board.world(cell)
            ex, ey = _xy(cell[0], cell[1], HEX_R)
            self.assertAlmostEqual(x, ex)
            self.assertAlmostEqual(y, ey)

    def test_negative_odd_row(self):
        x, _ = board.world((2, -3))  # row -3 is odd: shifted half a hex
        self.assertAlmostEqual(x, HEX_R * math.sqrt(3) * 2.5)
        x, _ = board.world((2, -2))
        self.assertAlmostEqual(x, HEX_R * math.sqrt(3) * 2)


class FieldTest(unittest.TestCase):
    def test_no_points(self):
        self.assertIn("no board data", board.field_svg([], None, []))
        self.assertIn("no board data", board.field_svg([], {}, []))

    def test_squares_none_draws_foes_only(self):
        svg = board.field_svg([foe(1, (0, 0))], None, [])
        self.assertEqual(tokens(svg), [("foe", "1")])
        self.assertNotIn("hex sq", svg)
        self.assertIn('data-foes="1" data-own="0"', svg)
        self.assertEqual(svg.count("hex foe"), 1)

    def test_squares_outlined(self):
        svg = board.field_svg([foe(1, (0, 0))], {"1": (2, 2), "2": (3, 2)}, [])
        self.assertEqual(svg.count("hex sq"), 2)

    def test_same_tid_twice(self):
        svg = board.field_svg([foe(7, (0, 0)), foe(7, (1, 0))], None, [])
        self.assertEqual(tokens(svg), [("foe", "7"), ("foe", "7")])

    def test_eight_foes(self):
        foes = [foe(10 + i, (i % 4, i // 4)) for i in range(8)]
        svg = board.field_svg(foes, None, [])
        self.assertEqual(len(tokens(svg)), 8)
        self.assertIn('data-foes="8"', svg)

    def test_face_none(self):
        u = foe(1, (0, 0))
        u["face"] = None
        svg = board.field_svg([u], None, [])
        self.assertNotIn('<image class="face"', svg)
        self.assertIn('<image class="fac"', svg)
        self.assertIn('<image class="face"', board.field_svg([foe(1, (0, 0))], None, []))

    def test_level(self):
        for lvl in (None, 0):
            self.assertNotIn("Lvl.", board.field_svg([], None, [foe(1, (0, 0), level=lvl)]))
        self.assertIn("Lvl. 80", board.field_svg([], None, [foe(1, (0, 0), level=80)]))

    def test_frame_image_before_the_face_with_the_tokens_box(self):
        svg = board.field_svg([], {}, [foe(1, (0, 0), frame="/art/frame/3", level=7)])
        face = re.search(r'<image class="face"[^>]* x="([^"]*)" y="([^"]*)" width="([^"]*)" height="([^"]*)"', svg).groups()
        frm = re.search(r'<image class="frm" href="/art/frame/3" x="([^"]*)" y="([^"]*)" width="([^"]*)" height="([^"]*)"', svg)
        self.assertEqual(frm.groups(), face)
        self.assertEqual(svg.count('class="frm"'), 1)
        self.assertLess(svg.index('class="frm"'), svg.index('class="face"'))
        self.assertIn("Lvl. 7", svg)
        self.assertNotIn('class="frm"', board.field_svg([], {}, [foe(1, (0, 0))]))
        self.assertNotIn('class="frm"', board.field_svg([], {}, [foe(1, (0, 0), frame=None)]))

    def test_frame_url_is_escaped(self):
        svg = board.field_svg([], {}, [foe(1, (0, 0), frame='/a"><script>')])
        self.assertNotIn("<script>", svg)

    def test_escaping(self):
        evil = '<script>alert("x")</script> & \'q\''
        svg = board.field_svg([foe(1, (0, 0), name=evil)], None, [])
        self.assertNotIn("<script", svg)
        self.assertIn("&lt;script&gt;", svg)
        self.assertNotIn('"x"', svg)

    def test_empty_name(self):
        svg = board.field_svg([foe(42, (0, 0), name="")], None, [])
        self.assertIn("unit 42", svg)

    def test_long_name_fits(self):
        for name in ("A" * 26, "Abcdefghij Klmnopqrstuvwxyz"):
            svg = board.field_svg([foe(1, (0, 0), name=name)], None, [])
            w = float(re.search(r'<rect class="tb"[^>]* width="([\d.]+)"', svg).group(1))
            lens = [float(m) for m in re.findall(r'textLength="([\d.]+)"', svg)]
            self.assertTrue(lens and all(n <= w - 8 + 0.05 for n in lens), (lens, w))

    def test_name_split(self):
        self.assertEqual(board.name_lines("Short"), ["Short"])
        self.assertEqual(board.name_lines("Elder Dragon Knight"), ["Elder Dragon", "Knight"])
        self.assertEqual(board.name_lines("Averyveryverylongname"), ["Averyveryverylongname"])
        svg = board.field_svg([foe(1, (0, 0), name="Elder Dragon Knight")], None, [])
        self.assertEqual(svg.count('class="nm"'), 2)

    def test_back_to_front(self):
        # row 3 has the larger world y: it is further up the screen and drawn first; the team unit three rows
        # below the foe at row 0 is drawn last
        front = foe(2, (0, 3))
        low = dict(tid=9, cell=(0, -3), name="Own", face=None, fac=None)
        svg = board.field_svg([foe(1, (0, 0)), front], None, [low])
        order = [t for _, t in tokens(svg)]
        self.assertEqual(order, ["2", "1", "9"])

    def test_input_order(self):
        foes = [foe(1, (0, 0)), foe(2, (1, 0)), foe(3, (0, 1)), foe(1, (2, 2))]
        team = [dict(tid=5, cell=(1, 3), name="A", face=None, fac=None), dict(tid=6, cell=(2, 3), name="B", face=None, fac=None)]
        sq = {"1": (1, 3), "2": (2, 3)}
        a = board.field_svg(foes, sq, team)
        b = board.field_svg(foes[::-1], dict(reversed(list(sq.items()))), team[::-1])
        self.assertEqual(a, b)

    def test_href_wraps_token(self):
        svg = board.field_svg([foe(1, (0, 0), href="/hero/1?a=b&c=d")], None, [])
        self.assertIn('<a href="/hero/1?a=b&amp;c=d"><g class="tok foe"', svg)

    def test_pet_class(self):
        svg = board.field_svg([], {"1": (0, 0)}, [dict(tid=3, cell=(0, 0), name="P", pet=True, face=None, fac=None)])
        self.assertIn('class="tok own pet"', svg)

    def test_no_forbidden_markup(self):
        svg = board.field_svg([foe(1, (0, 0), name="Orc", level=3)], {"1": (2, 2)},
                              [dict(tid=5, cell=(2, 2), name="Hero", level=9, face="/art/unit/5", fac=None)])
        for bad in ("style=", "<style", "<script", "http"):
            self.assertNotIn(bad, svg)
        html = board.team_html([dict(tid=5, name="Hero", level=9, face="/art/unit/5", frame="/art/frame/3")],
                               dict(name="Orb", level=4, icon="/art/fairy/2"))
        for bad in ("style=", "<style", "<script", "http"):
            self.assertNotIn(bad, html)


def _nums(text):
    return [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", text)]


def _attr(tag, name):
    return float(re.search(rf'\b{name}="(-?[\d.]+)"', tag).group(1))


def _box(tag):
    return tuple(_attr(tag, k) for k in ("x", "y", "width", "height"))


def _centre(points):
    pts = [tuple(map(float, c.split(","))) for c in points.split()]
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), pts


def _inside(x, y, box, eps=0.06):
    return box[0] - eps <= x <= box[0] + box[2] + eps and box[1] - eps <= y <= box[1] + box[3] + eps


def own(tid, cell, name="Hero", pet=False, **kw):
    return dict(tid=tid, cell=cell, name=name, pet=pet, face=f"/art/unit/{tid}", fac=f"/art/faction/{tid}", level=kw.pop("level", 40), **kw)


def drawing_inputs():
    """The three inputs of WEB-9 step 5: 5 foes alone; a full board with a team; odd negative rows and columns at +-9."""
    five = ([foe(i, (i, 0), level=3) for i in range(5)], None, [])
    foes = [foe(10 + i, (i % 4, i // 4), name="Elder Dragon Knight" if i % 2 else "Orc", level=50) for i in range(8)]
    sq = {str(i + 1): (i % 5, 3 + i // 5) for i in range(13)}
    team = [own(100 + i, sq[str(i + 1)], name="Long Hero Name" if i % 2 else "Hero") for i in range(5)] + \
           [own(200 + i, sq[str(6 + i)], name="Faithful Pet Of Doom", pet=True) for i in range(2)]
    edge = ([foe(1, (-9, -9), level=1), foe(2, (9, 9), level=2), foe(3, (-9, 9)), foe(4, (9, -9)), foe(5, (-3, -1))],
            {"1": (9, 7), "2": (-9, -7)}, [own(7, (9, 7)), own(8, (-9, -7), pet=True)])
    return {"five foes": five, "full board": (foes, sq, team), "odd negative cells at 9": edge}


def check_drawing(svg, foes, squares, team):
    """Every property of the drawing of one board; returns the list of failures, empty when it is drawn right."""
    bad = []
    vb = _nums(re.search(r'viewBox="([^"]*)"', svg).group(1))
    view = (vb[0], vb[1], vb[2], vb[3])
    hexes = {}
    for kind, pts in re.findall(r'<polygon class="hex (\w+)" points="([^"]*)"', svg):
        cx, cy, corners = _centre(pts)
        hexes.setdefault(kind, []).append((cx, cy))
        for x, y in corners:
            if not _inside(x, y, view):
                bad.append(f"hex {kind} corner {x},{y} outside the viewBox")
    toks = re.findall(r'<g class="tok (foe|own)[^"]*" data-tid="\d+"[^>]*>(.*?)</g>', svg)
    if len(toks) != len(foes) + len(team):
        bad.append(f"{len(toks)} tokens for {len(foes) + len(team)} units")
    for kind, body in toks:
        tb = _box(re.search(r'<rect class="tb"[^>]*>', body).group(0))
        if not (_inside(tb[0], tb[1], view) and _inside(tb[0] + tb[2], tb[1] + tb[3], view)):
            bad.append(f"tb {tb} outside the viewBox")
        for fac in re.findall(r'<image class="fac"[^>]*>', body):
            f = _box(fac)
            if not (_inside(f[0], f[1], tb) and _inside(f[0] + f[2], f[1] + f[3], tb)):
                bad.append(f"fac {f} outside tb {tb}")
        for lv in re.findall(r'<text class="lv"[^>]*>', body):
            if not _inside(_attr(lv, "x"), _attr(lv, "y"), tb):
                bad.append(f"lv anchor outside tb {tb}")
        w = tb[2]
        cx = tb[0] + w / 2
        # the token's centre: x from the box; y from the box and the tile (w is 0.8 or 0.66 of the tile)
        tile = w / 0.8 if abs(tb[3] / w - 0.5 / 0.8) < 1e-2 else w / 0.66
        cy = tb[1] + tb[3] - 0.12 * tile
        if not any(abs(hx - cx) <= 0.2 and abs(hy - cy) <= 0.2 for hx, hy in hexes.get(kind, [])):
            bad.append(f"no hex {kind} centred on token at {cx:.1f},{cy:.1f}")
    m = re.search(r'<path class="lat" d="([^"]*)"', svg)
    cells = {tuple(u["cell"]) for u in list(foes) + list(team)} | {tuple(c) for c in (squares or {}).values()}
    lat = [h for h in (m.group(1).split("M") if m else []) if h]
    centres = []
    for h in lat:
        if not h.endswith("Z"):
            bad.append("lattice hexagon not closed")
        corners = h[:-1].split("L")
        if len(corners) != 6:
            bad.append(f"lattice polygon with {len(corners)} corners")
        cx, cy, pts = _centre(" ".join(corners))
        centres.append((cx, cy))
        for x, y in pts:
            if not _inside(x, y, view):
                bad.append(f"lattice corner {x},{y} outside the viewBox")
    if len(lat) < len(cells):
        bad.append(f"{len(lat)} lattice hexagons for {len(cells)} cells")
    for hx, hy in hexes.get("foe", []):
        if not any(abs(hx - cx) <= 0.2 and abs(hy - cy) <= 0.2 for cx, cy in centres):
            bad.append(f"no lattice hexagon on the foe cell at {hx:.1f},{hy:.1f}")
    return bad


class DrawingTest(unittest.TestCase):
    """WEB-9 step 5: how a token is drawn inside its rectangle is a property of `board.py`, not of the check."""

    def draw(self, name):
        foes, sq, team = drawing_inputs()[name]
        return board.field_svg(foes, sq, team), foes, sq, team

    def test_every_property_holds_on_each_input(self):
        for name in drawing_inputs():
            svg, foes, sq, team = self.draw(name)
            self.assertEqual(check_drawing(svg, foes, sq, team), [], name)
            self.assertIn('<image class="fac"', svg)
            self.assertIn("Lvl.", svg)

    def test_u1_no_lattice_path_fails(self):
        for name in drawing_inputs():
            svg, foes, sq, team = self.draw(name)
            for broken in (re.sub(r'<path class="lat" d="[^"]*"/>', "", svg),
                           re.sub(r'(<path class="lat" d=")[^"]*', r"\1M0,0L1,1L2,2Z", svg)):
                bad = check_drawing(broken, foes, sq, team)
                self.assertTrue(bad, name)
        print("U1 shown failure:", bad[:2])

    def test_u2_faction_icon_outside_its_token_fails(self):
        for name in ("full board", "odd negative cells at 9"):
            svg, foes, sq, team = self.draw(name)
            broken = re.sub(r'(<image class="fac"[^>]*?) x="[-\d.]+"', r'\1 x="-9999"', svg, count=1)
            bad = check_drawing(broken, foes, sq, team)
            self.assertTrue(any("fac" in b for b in bad), name)
            lv = re.sub(r'(<text class="lv" x=")[-\d.]+', r"\1-9999", svg, count=1)
            self.assertTrue(any("lv" in b for b in check_drawing(lv, foes, sq, team)), name)
        print("U2 shown failure:", bad[:2])


class TeamTest(unittest.TestCase):
    def test_team_html(self):
        cards = [dict(tid=5, name="Hero"), dict(tid=6, name="Pet", pet=True), dict(tid=7, name="<b>", level=5)]
        out = board.team_html(cards, None)
        self.assertIn('<div class="team" data-heroes="2">', out)
        self.assertEqual(out.count('class="hcard'), 3)
        self.assertEqual(out.count('class="hcard pet"'), 1)
        self.assertNotIn("<b>", out)
        self.assertNotIn("artifact", out)

    def test_artifact(self):
        out = board.team_html([], dict(name="Orb", level=4, icon=None, template=True))
        self.assertIn("Orb", out)
        self.assertIn("+4", out)
        self.assertNotIn("template", out)  # WEB-13: nothing follows the name and level
        self.assertIn('data-heroes="0"', out)


class ImportTest(unittest.TestCase):
    def test_no_heavy_imports(self):
        code = ("import sys, gamelab.web.board; bad = [m for m in ('lupa', 'PIL', 'tools.share_image', "
                "'tools.hero_art', 'tools.lineup') if m in sys.modules]; print(bad)")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           cwd=Path(__file__).parent.parent)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr)


if __name__ == "__main__":
    unittest.main()
