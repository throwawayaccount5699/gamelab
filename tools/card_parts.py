"""The pieces of a share-picture hero card, drawn with PIL (OPT-56 step 5): hero card, charm line, plate, stars, portraits.

Why: the share picture draws what the game's hero icon draws, with the charm line under it, and a saved result is drawn
by the same code as a new one (`tools.share_card`, step 6). Nothing is read at import and PIL is imported inside the
functions: a `Parts(art_root, frames, tables)` object takes the art folder (`tools.hero_art` layout, config paths in lower
case), the parsed `card_frames.json` (`tools.card_tables.frames`, or None) and the tables of `tools.card_tables.read`
(the shape is in its docstring). Units are the dicts of `tools.card_rules.build_card` (`look`, `portrait`,
`card_portrait`, `faction`, `name`, `tid`). Whatever art a call could not find is added, once, to `parts.missing`, and
the call still returns an image, so a machine without the art draws fallback shapes (the caller decides to refuse).

Layer order, back to front (READ IN CODE hu_game_common1.lua 376431-376900 for what each shows; the prefab children
order is in `card_frames.json`): shadow, quality background, portrait, bottom strip (below quality 12), the two "+"
tips (3, 5, 7, 9, 11), front frame (12 up; the sprite is bigger than the body: it overhangs), stars, charm, faction
icon, level. Geometry is the prefab's: `frames["card"]["children"]` rectangles (y up, a 118 x 166 body) and
`frames["frame_bg_rect"]`; with no frames file the background and portrait fill the body, no front frame is drawn
and `card_frames.json` is listed as missing.

MEASURED (1 screenshot of the client, card scale 1.275 px per card unit, from the OPT-56 options stage): the colour
curve (`game_tone`), the portrait scale and offset, the star size, pitch and height, the charm circle, the front frame
drawn at its sprite's own size. ASSUMED: the level font (a serif stands in for the game's), the shadow (a blurred
box), the faction disc (drawn), the tier text colours, the plate, and the charm line's look (our wording).
shortcut: no 9-slice, sprites are stretched to the prefab rectangles.
"""
from pathlib import Path

from tools.formation_card import Art, Fonts, find_fonts, outlined

COMMON = "UI/Sprites/Common/"  # a bare sprite name (the frames file's) is a Common atlas sprite
SS = 2  # supersampling of the card, then LANCZOS down
CARD_W, CARD_H = 118.0, 166.0
PAD_X, PAD_Y = 20.0, 38.0  # card units around the body that hold the overhang
THRESHOLDS = (4, 6, 8, 10)
# portrait (MEASURED, 6 of 7 heroes by template match): 0.975 u per source pixel, centred, 5 u above the body centre.
PORTRAIT_SCALE = 0.975
PORTRAIT_DY = 5.0
# stars (MEASURED): a 63 x 65 sprite drawn 31 u wide, 19.2 u apart, centred, 140.5 u above the body bottom.
STAR_W, STAR_PITCH, STAR_Y = 31.0, 19.2, 140.5
CHARM_C, CHARM_D = (21.0, 52.0), 33.0  # centre (u, u above the bottom), diameter
LINE_ICON = 30  # the charm line's icon, px
LINE_TEXT = 18  # the charm line's smallest text, px
LINE_INK = (58, 44, 40, 255)


def card_pad(body_w):
    """(pad_x, pad_y, body_h) in pixels: `hero_card`'s image is (body_w + 2 pad_x) x (body_h + 2 pad_y) and the body
    sits at (pad_x, pad_y), so a layout centres or aligns the body, not the frame."""
    s = body_w / CARD_W
    return round(PAD_X * s), round(PAD_Y * s), round(CARD_H * s)


def _oetf(v):
    x = v / 255
    return round(255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055))


def game_tone(img):
    """The art as the game shows it: each RGB byte v becomes 255 * sRGB_OETF(v / 255), the sRGB encoding applied once
    more to bytes that are already sRGB (alpha unchanged). MEASURED (1 screenshot, 10 flat patches x 3 channels): mean
    abs error 2.3 against 47.3 for the plain art. The same curve holds for the ASTC portraits and the atlas sprites;
    the atlas sprite read from the APK equals the decoded PNG, so it is how the client draws these textures. Text is
    drawn after and stays as is."""
    from PIL import Image
    lut = [_oetf(v) for v in range(256)]
    r, g, b, a = img.convert("RGBA").split()
    return Image.merge("RGBA", (r.point(lut), g.point(lut), b.point(lut), a))


def charm_key_for_quality(q):
    """The icon key of one charm of quality q: the largest of 4, 6, 8, 10 not above it; None below 4."""
    return max((t for t in THRESHOLDS if t <= (q or 0)), default=None)


class Parts:
    """Draws card pieces from `art_root` (None: no art), `frames` (parsed card_frames.json or None) and `tables`."""

    def __init__(self, art_root, frames, tables, tone=True, shadow=True):
        self.art = Art(art_root)
        self.frames = frames or None
        self.tables = tables
        self.tone, self.shadow = tone, shadow
        self.missing = []
        self._toned = {}
        self._fonts = {}
        if self.frames is None:
            self._miss("card_frames.json")

    # ---- art and fonts

    def _miss(self, what):
        if what and what not in self.missing:
            self.missing.append(what)

    def fonts(self, italic=False):
        """`Fonts` of tools.formation_card (call it as fonts(size)); italic: the level's slanted face when present."""
        key = bool(italic)
        if key not in self._fonts:
            base = find_fonts()
            face = "/System/Library/Fonts/Supplemental/Times New Roman Bold Italic.ttf"
            self._fonts[key] = Fonts(face, base.sans) if italic and Path(face).is_file() else base
        return self._fonts[key]

    def get(self, path):
        """The sprite at a config path or Common sprite name (toned unless `tone` is off), or None; an absent or
        corrupt file is listed in `missing`."""
        if not path:
            return None
        if not path.lower().startswith("ui/"):
            path = COMMON + path
        if not path.lower().endswith(".png"):
            path += ".png"
        im = self.art.get(path)
        if im is None:
            self._miss(path)
            return None
        if not self.tone:
            return im
        if path not in self._toned:
            self._toned[path] = game_tone(im)
        return self._toned[path]

    def _rect(self, name):
        """The prefab rectangle [left, bottom, right, top] of a card child, or None without frames."""
        for c in ((self.frames or {}).get("card") or {}).get("children") or ():
            if c["name"] == name:
                return c["rect"]
        return None

    # ---- colours (ASSUMED: from the art, not from the game's text styles)

    @staticmethod
    def _mean_color(im, lift=0.0, saturated=False):
        px = [p for p in im.convert("RGBA").getdata() if p[3] > 200]
        if saturated:
            px = [p for p in px if max(p[:3]) - min(p[:3]) > 60] or px
        if not px:
            return (200, 200, 200)
        c = [sum(p[i] for p in px) / len(px) for i in range(3)]
        return tuple(round(v + (255 - v) * lift) for v in c)

    def tier_color(self, quality):
        """Level-text colour of a quality tier: the background art's colour lifted towards white (white when absent)."""
        bg = (self.tables.get("icon") or {}).get("bg", {}).get(str(quality))
        im = self.get(bg)
        return self._mean_color(im, 0.45) if im is not None else (255, 255, 255)

    # ---- charm and stars

    def charm_icon(self, key, size):
        """The card's charm icon (RGBA size x size) for `key`: 4, 6, 8, 10, 'series', or any quality (floored). None
        for no charm; a transparent square when the file is absent (then listed in `missing`)."""
        from PIL import Image
        if key is None or key == "":
            return None
        if str(key) != "series":
            t = charm_key_for_quality(int(key))
            if t is None:
                return None
            key = t
        size = max(1, round(size))
        path = (self.tables.get("charm_sprites") or {}).get(str(key))
        if not path:
            self._miss(f"charm icon {key}")
        im = self.get(path)
        return Image.new("RGBA", (size, size)) if im is None else im.resize((size, size), Image.LANCZOS)

    def star_row(self, n, sprite, width, size=None, overlap=STAR_PITCH / STAR_W):
        """`n` stars (0 to 6) in a row, centred, fitted into `width` px (each `size` px wide when given); None for 0
        stars, a transparent strip when the sprite is absent."""
        from PIL import Image
        if not n:
            return None
        n = min(n, 6)
        im = self.get(sprite)
        if im is None:
            return Image.new("RGBA", (max(1, round(width)), max(1, round(size or width / 6))))
        asp = im.width / im.height
        sw = size * asp if size else width / (1 + 5 * overlap)
        sw = min(sw, width / (1 + (n - 1) * overlap)) if not size else sw
        star = im.resize((max(1, round(sw)), max(1, round(sw / asp))), Image.LANCZOS)
        out = Image.new("RGBA", (max(1, round(width)), star.height), (0, 0, 0, 0))
        x0 = (width - sw * (1 + (n - 1) * overlap)) / 2
        for i in range(n):
            out.alpha_composite(star, (round(x0 + i * sw * overlap), 0))
        return out

    # ---- portraits

    @staticmethod
    def _alpha_bbox(im):
        return im.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox() or (0, 0, im.width, im.height)

    @staticmethod
    def _mask_round(im):
        from PIL import Image, ImageDraw
        m = Image.new("L", (im.width * 4, im.height * 4), 0)
        ImageDraw.Draw(m).ellipse((0, 0, m.width - 1, m.height - 1), fill=255)
        m = m.resize(im.size, Image.LANCZOS)
        out = im.copy()
        out.putalpha(Image.composite(im.getchannel("A"), Image.new("L", im.size, 0), m))
        return out

    def unit_portrait(self, unit, w, h, crop="bust", card=False):
        """A unit's portrait as RGBA w x h. `card=True` takes the card's portrait (the worn skin's), else the unit's
        own. crop: 'card' (native size scaled by PORTRAIT_SCALE, centred, clipped: the game's herohead), 'bust'
        (opaque part cropped, fitted, bottom aligned), 'round' (circle on the face). No file: a plate with the name's
        first two letters, listed in `missing`."""
        from PIL import Image, ImageDraw
        path = (unit.get("card_portrait") if card else None) or unit.get("portrait") or unit.get("card_portrait")
        im = self.get(path)
        w, h = max(1, round(w)), max(1, round(h))
        if im is None:
            out = Image.new("RGBA", (w, h), (90, 76, 110, 255))
            text = str(unit.get("name") or unit.get("tid"))[:2]
            ImageDraw.Draw(out).text((w / 2, h / 2), text, font=self.fonts()(max(8, min(w, h) // 3)),
                                     fill=(255, 255, 255, 255), anchor="mm")
            return self._mask_round(out) if crop == "round" else out
        if crop == "card":
            u = w / 115.7  # px per card unit (img_herohead is 115.7 u wide)
            pw, ph = max(1, round(im.width * PORTRAIT_SCALE * u)), max(1, round(im.height * PORTRAIT_SCALE * u))
            big = im.resize((pw, ph), Image.LANCZOS)
            out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            x0, y0 = round((w - pw) / 2), round((h - ph) / 2 - (PORTRAIT_DY - 1.0) * u)
            piece = big.crop((max(0, -x0), max(0, -y0), min(pw, w - x0), min(ph, h - y0)))
            out.alpha_composite(piece, (max(0, x0), max(0, y0)))
            return out
        box = self._alpha_bbox(im)
        if crop == "bust":
            c = im.crop(box)
            s = min(w / c.width, h / c.height)
            c = c.resize((max(1, round(c.width * s)), max(1, round(c.height * s))), Image.LANCZOS)
            out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            out.alpha_composite(c, ((w - c.width) // 2, h - c.height))
            return out
        # round: a bust (opaque to the bottom edge) shows its head in the band y 42..192 of 248 (MEASURED on 18
        # portraits), so the square is 150/180 of the width at 0.47 of the height; anything else is cut on the middle of
        # its opaque box with 5% room.
        if box[3] >= 244:
            side, cx, cy = 150 * im.width / 180, (box[0] + box[2]) / 2, 0.47 * im.height
        else:
            side = max(box[2] - box[0], box[3] - box[1]) * 1.05
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        top = cy - side / 2
        c = im.crop((round(cx - side / 2), round(top), round(cx + side / 2), round(top + side)))
        bg = Image.new("RGBA", c.size, (60, 50, 78, 255))
        bg.alpha_composite(c)
        return self._mask_round(bg.resize((w, h), Image.LANCZOS))

    # ---- the hero card

    @staticmethod
    def _paste(canvas, im, rect, s, ox, oy):
        from PIL import Image
        l, b, r, t = rect
        x0, x1 = ox + l * s, ox + r * s
        y0, y1 = oy + (CARD_H - t) * s, oy + (CARD_H - b) * s
        canvas.alpha_composite(im.resize((max(1, round(x1 - x0)), max(1, round(y1 - y0))), Image.LANCZOS),
                               (round(x0), round(y0)))

    @staticmethod
    def _silhouette(im):
        """The filled outer shape of a sprite (L, 255 inside): flood fill from a padded corner over alpha 0, so the
        frame's hole counts as inside."""
        from PIL import Image, ImageDraw
        a = im.getchannel("A").point(lambda v: 255 if v > 0 else 0)
        pad = Image.new("L", (a.width + 4, a.height + 4), 0)
        pad.paste(a, (2, 2))
        ImageDraw.floodfill(pad, (0, 0), 128)
        return pad.point(lambda v: 0 if v == 128 else 255).crop((2, 2, 2 + a.width, 2 + a.height))

    @staticmethod
    def _frame_rect(im):
        """The frame at its sprite's own size, centred on the body and 3.25 u lower (the prefab's `pos`). MEASURED (1
        screenshot): the stretched grey prefab size does not match, the coloured prefabs are not in the APK."""
        cx, cy = CARD_W / 2, CARD_H / 2 - 3.25
        return (cx - im.width / 2, cy - im.height / 2, cx + im.width / 2, cy + im.height / 2)

    def hero_card(self, unit, body_w, show_level=True, show_stars=True, show_charm=True):
        """The game's hero icon for a unit dict with a `look`: RGBA image of (body_w + 2 pad_x) x (body_h + 2 pad_y),
        see `card_pad`. body_w 104, 120 and 168 are the sizes the designs use. Missing art is left out and listed."""
        from PIL import Image, ImageChops, ImageDraw, ImageFilter
        look = unit.get("look") or {}
        s = body_w / CARD_W * SS
        px, py, bh = card_pad(body_w)
        W, H = round(body_w * SS) + 2 * px * SS, bh * SS + 2 * py * SS
        ox, oy = px * SS, py * SS
        cv = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        full = [0.0, 0.0, CARD_W, CARD_H]

        if self.shadow:  # a blurred box on bg_shadow's rectangle (ASSUMED look)
            sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            l, b, r, t = self._rect("bg_shadow") or [-15.0, -25.0, CARD_W + 15, CARD_H + 13]
            ImageDraw.Draw(sh).rounded_rectangle((ox + (l + 14) * s, oy + (CARD_H - t + 14) * s, ox + (r - 14) * s,
                                                  oy + (CARD_H - b - 14) * s), radius=8 * s, fill=(30, 20, 30, 90))
            cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6 * s)))

        body = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bg = self.get(look.get("bg"))
        bg_rect = self._rect("bg_quality_hero") or full
        if bg is not None:
            self._paste(body, bg, bg_rect, s, ox, oy)
        else:
            ImageDraw.Draw(body).rectangle((ox, oy, ox + CARD_W * s, oy + CARD_H * s), fill=(120, 90, 160, 255))
        l, b, r, t = self._rect("img_herohead") or full
        self._paste(body, self.unit_portrait(unit, (r - l) * s, (t - b) * s, "card", card=True), (l, b, r, t), s, ox, oy)
        strip, rect = self.get(look.get("strip")), self._rect("bg_herohead_quality")
        if strip is not None and rect:
            self._paste(body, strip, rect, s, ox, oy)
        for name, p in zip(("bg_quality_toptip", "bg_quality_toptip_b"), look.get("plus") or ()):
            im, rect = self.get(p), self._rect(name)
            if im is not None and rect:
                self._paste(body, im, rect, s, ox, oy)
        fim = self.get(look.get("frame_sprite")) if look.get("frame") and self.frames else None
        mask = Image.new("L", (W, H), 0)
        if fim is not None:
            r2 = self._frame_rect(fim)
            small = self._silhouette(fim).resize((max(1, round((r2[2] - r2[0]) * s)), max(1, round((r2[3] - r2[1]) * s))),
                                                 Image.LANCZOS)
            mask.paste(small, (round(ox + r2[0] * s), round(oy + (CARD_H - r2[3]) * s)))
        elif bg is not None:
            m = Image.new("L", (W, H), 0)
            self._paste_alpha(m, bg.getchannel("A"), bg_rect, s, ox, oy)
            mask = m
        else:
            ImageDraw.Draw(mask).rectangle((ox, oy, ox + CARD_W * s, oy + CARD_H * s), fill=255)
        body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
        cv.alpha_composite(body)
        if fim is not None:
            self._paste(cv, fim, self._frame_rect(fim), s, ox, oy)

        n = look.get("stars") or 0
        if show_stars and n:
            width = STAR_W + 5 * STAR_PITCH
            row = self.star_row(n, look.get("star_sprite"), width * s, size=STAR_W * 65 / 63 * s)
            cv.alpha_composite(row, (round(ox + (CARD_W - width) / 2 * s), round(oy + (CARD_H - STAR_Y) * s - row.height / 2)))
        if show_charm and look.get("charm") is not None:
            ic = self.charm_icon(look["charm"], CHARM_D * s)
            if ic is not None:
                cv.alpha_composite(ic, (round(ox + CHARM_C[0] * s - ic.width / 2),
                                        round(oy + (CARD_H - CHARM_C[1]) * s - ic.height / 2)))
        d = ImageDraw.Draw(cv)
        fac = self.get(unit.get("faction"))
        if fac is not None:  # a light disc (MEASURED colours: fill 240,245,250, rim 160,180,190) then the icon
            cx, cy, rad = 19.0 * s, (CARD_H - 19.5) * s, 13.0 * s
            d.ellipse((ox + cx - rad, oy + cy - rad, ox + cx + rad, oy + cy + rad), fill=(240, 245, 250, 255),
                      outline=(160, 180, 190, 255), width=max(1, round(1.2 * s)))
            side = round(20 * s)
            cv.alpha_composite(fac.resize((side, side), Image.LANCZOS), (round(ox + cx - side / 2), round(oy + cy - side / 2)))
        if show_level and look.get("level") is not None:
            self._level_text(d, look["level"], s, ox + 114.5 * s, oy + (CARD_H - 5) * s)
        return cv.resize((cv.width // SS, cv.height // SS), Image.LANCZOS)

    @staticmethod
    def _paste_alpha(mask, m, rect, s, ox, oy):
        from PIL import Image
        l, b, r, t = rect
        x0, x1 = ox + l * s, ox + r * s
        y0, y1 = oy + (CARD_H - t) * s, oy + (CARD_H - b) * s
        mask.paste(m.resize((max(1, round(x1 - x0)), max(1, round(y1 - y0))), Image.LANCZOS), (round(x0), round(y0)))

    def _fit(self, d, text, fonts, size, max_w, floor=8):
        f = fonts(size)
        while size > floor and d.textlength(text, font=f) > max_w:
            size -= 1
            f = fonts(size)
        return f

    def _level_text(self, d, level, s, right, baseline, big=31):
        """'Lvl.' small and the number large, right aligned, white with a dark outline; shrinks for 3 and 4 digits."""
        fonts = self.fonts(italic=True)
        num = str(level)
        f = self._fit(d, num, fonts, round(big * s), 62 * s)
        lf = fonts(max(8, round(getattr(f, "size", 12) * 0.6)))
        stroke = max(2, round(getattr(f, "size", 12) / 11))
        d.text((right, baseline), num, font=f, fill=(255, 255, 255, 255), stroke_width=stroke, stroke_fill=(40, 28, 30, 255),
               anchor="rs")
        d.text((right - d.textlength(num, font=f) - 3 * s, baseline), "Lvl.", font=lf, fill=(255, 255, 255, 255),
               stroke_width=max(1, stroke - 1), stroke_fill=(40, 28, 30, 255), anchor="rs")

    def outlined_text(self, img, xy, text, font, fill=(255, 255, 255), stroke=(40, 28, 30), width=2, anchor="la"):
        """Outlined text on an image (the helper of tools.formation_card)."""
        from PIL import ImageDraw
        outlined(ImageDraw.Draw(img), xy, text, font, fill=fill, stroke=stroke, width=width, anchor=anchor)

    # ---- the unit plate (design A: above a bust on the board)

    def plate(self, unit, height):
        """The plate above a unit on the board: charm and faction icons, star pips above, 'Lvl. N' in the tier's
        colour. RGBA, `height` px tall, width from the content. A unit with no look (a pet) gets the faction only.
        ASSUMED layout: the game's own plate art is not in the work folder."""
        from PIL import Image, ImageDraw
        look = unit.get("look") or {}
        s = height / 56.0
        fonts = self.fonts(italic=True)
        probe = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
        num = str(look["level"]) if look.get("level") is not None else ""
        f, lf = fonts(round(22 * s)), fonts(round(13 * s))
        tw = probe.textlength(num, font=f) + (probe.textlength("Lvl.", font=lf) + 3 * s if num else 0)
        icon, pad, gap = round(26 * s), round(5 * s), round(3 * s)
        faction = self.get(unit.get("faction"))
        icons = [im for im in (self.charm_icon(look.get("charm"), icon) if look.get("charm") is not None else None,
                               None if faction is None else faction.resize((round(24 * s),) * 2, Image.LANCZOS))
                 if im is not None]
        w = pad * 2 + sum(i.width for i in icons) + gap * len(icons) + round(tw)
        pips_h = round(15 * s) if look.get("stars") else 0
        out = Image.new("RGBA", (max(w, 1), height), (0, 0, 0, 0))
        d = ImageDraw.Draw(out)
        top = pips_h // 2
        d.rounded_rectangle((0, top, out.width - 1, height - 1), radius=round(10 * s), fill=(24, 18, 30, 205),
                            outline=(250, 214, 140, 255), width=max(1, round(1.5 * s)))
        x, cy = pad, top + (height - top) // 2
        for im in icons:
            out.alpha_composite(im, (x, cy - im.height // 2))
            x += im.width + gap
        if num:
            col = self.tier_color(look["quality"]) if look.get("quality") else (255, 255, 255)
            base = cy + getattr(f, "size", 12) * 0.36
            d.text((x, base), "Lvl.", font=lf, fill=col + (255,), stroke_width=1, stroke_fill=(30, 20, 30, 255), anchor="ls")
            d.text((out.width - pad, base), num, font=f, fill=col + (255,), stroke_width=max(1, round(1.5 * s)),
                   stroke_fill=(30, 20, 30, 255), anchor="rs")
        if pips_h:
            row = self.star_row(look["stars"], look.get("star_sprite"), out.width - 2 * pad, size=pips_h)
            out.alpha_composite(row, (pad, 0))
        return out

    # ---- the charm line under a hero card

    def set_line(self, look, max_w):
        """The charm line: an RGBA strip no wider than `max_w`, or None for kind `none`. `look["set"]` is
        `card_rules.charm_set`'s answer.
        partial: "N of 3 charms". set: the set's logo (30 px), its name and the charm tier. mixed: the card's charm icon,
        "Mixed", the tier. plain: the card's charm icon, "Charm", the tier. A set whose logo file is absent shows the
        name only (listed); a mixed or plain with no charm icon (suit quality 0) shows text only. Text is no smaller
        than 18 px; when name and tier do not fit on one line the tier wraps to a second line, and a name that still
        does not fit is cut with an ellipsis."""
        from PIL import Image, ImageDraw
        cs = look.get("set") or {}
        kind = cs.get("kind", "none")
        if kind == "none":
            return None
        icon = None
        if kind == "set":
            name = cs.get("name") or ""
            if cs.get("logo"):
                im = self.get(cs["logo"])
                icon = None if im is None else im.resize((LINE_ICON, LINE_ICON), Image.LANCZOS)
            else:
                self._miss("set logo path")
            tier = cs.get("tier") or ""
        elif kind == "partial":
            name, tier = f"{len(cs.get('gems') or [])} of 3 charms", ""
        else:
            name, tier = ("Mixed" if kind == "mixed" else "Charm"), cs.get("tier") or ""
            if look.get("charm") is not None:
                icon = self.charm_icon(look["charm"], LINE_ICON)
        font = self.fonts()(LINE_TEXT)
        probe = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
        gap = 6
        avail = max_w - ((LINE_ICON + gap) if icon is not None else 0)

        def width(t):
            return probe.textlength(t, font=font)

        def cut(t):
            while len(t) > 1 and width(t) > avail:
                t = t[:-2] + "…"
            return t

        one = f"{name} {tier}".strip()
        lines = [one] if width(one) <= avail else [cut(name)] + ([tier] if tier else [])
        lines = [cut(t) for t in lines]
        lh = round(LINE_TEXT * 1.25)
        text_w = max(width(t) for t in lines)
        h = max(lh * len(lines), LINE_ICON if icon is not None else 0)
        w = min(max_w, round(text_w + ((LINE_ICON + gap) if icon is not None else 0)) + 1)
        out = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
        d = ImageDraw.Draw(out)
        x = 0
        if icon is not None:
            out.alpha_composite(icon, (0, (h - LINE_ICON) // 2))
            x = LINE_ICON + gap
        y = (h - lh * len(lines)) // 2
        for t in lines:
            d.text((x, y), t, font=font, fill=LINE_INK)
            y += lh
        return out
