"""Draw a formation the way the game's formation screen shows it (OPT-14), from a tools.share_image layout.

What the game draws (the reference is one screenshot of the formation screen):
- **The board** is the battle field seen from a tilted camera: hexes are pointy-top in world space, rows run left to
  right on screen and are squashed vertically. Measured on that screenshot: a tile is about 150 px wide and rows are
  about 85 px apart, for world pitches of 1.905 (a row) and 1.65 (between rows), so the vertical scale is ~0.65 of the
  horizontal one (MEASURED, 1 screenshot; perspective ignored: shortcut). World x is drawn right and world y up;
  the player's tiles have green outlines, the enemy's are red-orange, toward the upper right on that stage.
- **A unit** stands on its tile with a level badge above it: the faction icon (`UnitTag.Icon` by `Unit.HeroTagID`)
  and "Lvl. N". The game draws the 3D model; the card draws the hero's square icon instead (no 3D here: shortcut).
- **The hero icon** (`ed.HeroIcon`, prefab `pbui_common_hero_icon`, READ IN CODE, game_common1; the same icon
  lists the team in the Records, share-rank and battle-info views via `ed.CommonTeamFormationCell`): portrait
  `Unit.IconSquare`, a quality background and bottom strip (`ed.HeroIconConfig.QualityBg` / `QualityIcon`, by
  quality; tools.share_image reads both from the client's own table in the hosted runtime and passes the paths
  as each unit's `frame` and `strip`), the faction icon, the level.
- **The level** is `display_level`, the icon's level setter (`HeroIcon._setLevel`, READ IN CODE, game_common1):
  in a season it is `LimitEpLevelDisplay(epLevel)` = `Knight_MaxLevel` (Param 301) + `epLevel` (or + the
  `displayEpLevel` override when one is set), plus `fakeLevel`; else `displayLevel` or `level`, capped at
  `Knight_MaxLevel` for the player's own heroes (`LimitMnLevelDisplay`). The formation screen agrees in 6 of 6
  heroes on 1 screenshot (MEASURED). shortcut: "in a season" (`HeroData:IsUseEp`, the client's season state) is
  taken as `epLevel > 0`.
- **The artifact** sits in a red tab at the bottom left of the board with its icon (`Fairy.Icon`) and "+level".

Art comes from `WORK/art/` (tools.hero_art); any missing file falls back to plain shapes and names.

OPT-56: the picture itself is now drawn by `tools.share_card.draw` (design A, with `tools.card_parts`); this module
keeps what they and the site share: the board geometry (`HEX_R`, `PITCH_X`, `lattice`, `Projection`), `display_level`,
`Art`, the fonts and `gradient`.
"""
import math
from pathlib import Path

PITCH_X = 1.905  # world distance between neighbours in a row (MEASURED: slot coordinates, OPT-6)
PITCH_Y = 1.65  # world distance between rows
HEX_R = 1.1  # pointy-top hex circumradius: PITCH_X = sqrt(3) R, PITCH_Y = 1.5 R
TILT = 0.65  # screen y scale against x (MEASURED on the formation screenshot, see the docstring)

BG_TOP, BG_BOTTOM = (38, 30, 58), (92, 64, 96)
CREAM, INK = (244, 238, 226), (60, 44, 40)
GREEN, RED = (120, 220, 120), (236, 96, 64)


def display_level(level, ep_level, knight_max, display_ep_level=None, display_lv=None, fake_level=0, own=True):
    """The level `HeroIcon._setLevel` shows (module docstring). `display_ep_level`, `display_lv`, `fake_level` are
    the client's overrides (None / 0 when unset); `own` the player's own hero (the out-of-season cap applies)."""
    def mn():
        lv = display_lv if display_lv is not None else level
        return min(lv, knight_max) if own else lv
    if (display_ep_level or 0) > 0 or (ep_level or 0) > 0:
        if display_ep_level is None:
            lv = knight_max + ep_level
        elif display_ep_level == 0:
            lv = mn()
        else:
            lv = knight_max + display_ep_level
        return lv + (fake_level or 0)
    return mn()


def lattice(points, margin=1):
    """World centres of the hex tiles covering `points` [(x, y)] plus `margin` tiles around, on the lattice the
    points lie on (rows PITCH_Y apart, every other row shifted by half a pitch)."""
    if not points:
        return []
    x0, y0 = points[0]
    rows = {round((y - y0) / PITCH_Y) for _, y in points}
    out = []
    for j in range(min(rows) - margin, max(rows) + margin + 1):
        shift = (j % 2) * PITCH_X / 2
        y = y0 + j * PITCH_Y
        # the tiles of this row between the leftmost and rightmost point (any row) plus the margin
        lo = math.floor((min(p[0] for p in points) - x0 - shift) / PITCH_X) - margin
        hi = math.ceil((max(p[0] for p in points) - x0 - shift) / PITCH_X) + margin
        out.extend((x0 + shift + i * PITCH_X, y) for i in range(lo, hi + 1))
    return out


class Projection:
    """World (x, y) -> screen px: x right, y up, y squashed by TILT; `scale` px per world unit."""

    def __init__(self, xmin, ymax, scale, left, top):
        self.xmin, self.ymax, self.scale, self.left, self.top = xmin, ymax, scale, left, top

    @classmethod
    def fit(cls, points, box, max_scale=None):
        """The largest projection (at most `max_scale` px a world unit) that puts every world point of `points`
        (with a hex around it) in box (left, top, right, bottom), centred."""
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        w = max(xs) - min(xs) + 2 * HEX_R
        h = (max(ys) - min(ys) + 2 * HEX_R) * TILT
        left, top, right, bottom = box
        scale = min((right - left) / w, (bottom - top) / h, max_scale or math.inf)
        # centre the field in the box
        left += ((right - left) - w * scale) / 2 + HEX_R * scale
        top += ((bottom - top) - h * scale) / 2 + HEX_R * TILT * scale
        return cls(min(xs), max(ys), scale, left, top)

    def __call__(self, x, y):
        return (self.left + (x - self.xmin) * self.scale, self.top + (self.ymax - y) * self.scale * TILT)

    def hexagon(self, x, y, r=HEX_R):
        """Screen corners of the pointy-top hex at world (x, y)."""
        return [self(x + r * math.sin(math.radians(60 * k)), y + r * math.cos(math.radians(60 * k)))
                for k in range(6)]


class Art:
    """Loads WORK/art files by config path (tools.hero_art layout); None when absent."""

    def __init__(self, root):
        self.root = Path(root) if root else None
        self._cache = {}

    def get(self, config_path):
        if not config_path or self.root is None:
            return None
        if config_path not in self._cache:
            from PIL import Image
            f = self.root / config_path.lower()
            try:
                self._cache[config_path] = Image.open(f).convert("RGBA") if f.is_file() else None
            except (OSError, ValueError):  # a corrupt or partial file: draw without it
                self._cache[config_path] = None
        return self._cache[config_path]


class Fonts:
    def __init__(self, serif=None, sans=None):
        from PIL import ImageFont
        self.serif, self.sans, self._f = serif, sans or serif, {}
        self._default = ImageFont.load_default()

    def __call__(self, size, serif=True):
        from PIL import ImageFont
        path = self.serif if serif else self.sans
        if not path:
            return self._default
        key = (path, size)
        if key not in self._f:
            self._f[key] = ImageFont.truetype(path, size)
        return self._f[key]


def find_fonts():
    # a serif with lining figures (Georgia's old-style "900" reads as "goo")
    serif = next((p for p in ("/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
                              "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf") if Path(p).is_file()), None)
    sans = next((p for p in ("/System/Library/Fonts/Hiragino Sans GB.ttc", "/System/Library/Fonts/PingFang.ttc",
                             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc") if Path(p).is_file()), None)
    return Fonts(serif or sans, sans or serif)


def outlined(d, xy, text, font, fill=(255, 255, 255), stroke=(40, 28, 30), width=2, anchor="la"):
    d.text(xy, text, font=font, fill=fill, stroke_width=width, stroke_fill=stroke, anchor=anchor)


def fit_font(d, text, fonts, size, max_w, serif=True, floor=10):
    f = fonts(size, serif)
    while size > floor and d.textlength(text, font=f) > max_w:
        size -= 1
        f = fonts(size, serif)
    return f


def gradient(w, h, top, bottom):
    from PIL import Image
    col = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        col.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return col.resize((w, h)).convert("RGBA")
