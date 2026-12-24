"""Design A of the share picture: a board with the team standing on its squares, the enemy strip, the artifact, and the
hero cards with the charm line under each (OPT-56 step 6).

    python -m tools.share_card sample [--out PATH]

Why: one drawer for every share picture. `draw(card, out, ...)` takes the card dict of `tools.card_rules.build_card`
(`title`, `result`, `artifact`, `footer`, `heroes`, `units`, `enemies`; optional `note`, and `squares`, the own squares
as cells) and the pieces of `tools.card_parts`; a new result and a redrawn old one are drawn the same way.

Layout (ported from the OPT-56 options stage, design A; compared there with a client screenshot): the 13 own squares pale
tan, occupied ones outlined green, the enemy's red, the field's border faint; cropped to the used area. Geometry from
`tools.formation_card` (HEX_R, PITCH_X, PITCH_Y); cell to world: x = (col + (row & 1) / 2) PITCH_X, y = row PITCH_Y, the
lattice `tools.card_rules.cell_of` inverts. The tilt (0.74) is ours. Busts stand on their tiles, back to front: the unit
on the nearer row is drawn last. Under each hero card: name, tier, the charm line (`Parts.set_line`), then the
thumbnails of a pair. A unit whose square is not saved (`cell` None) is not on the board: it sits in a row under the
board with its portrait, label and "square not saved".
ASSUMED: the plate's look (the game's plate art is not in the work folder); the tier colours; the wording of the charm
line and of "square not saved". shortcut: flat cut-outs with a faded lower edge, no perspective.

The PNG carries the text chunk `gamelab-card`, compact JSON (`read_manifest` returns it, or None):
  {design "A", version 1, size [w, h], squares n (the own squares of the board), enemies n, units [{tid, kind, slot, placed, portrait}], cards [{tid, frame,
  charm, stars, set}], sources, missing n}. `portrait` is the first 8 hex digits of the SHA-256 of the art path, so the
manifest names no asset and no account: no uid, no login time, no path. `missing` is a count of art files not found.
The file is written to a temporary name and renamed.
"""
import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path

from tools.formation_card import HEX_R, PITCH_X, PITCH_Y, gradient

W = 1080
TILE_MAX = 190.0
TILT = 0.74
SS = 3
CREAM, INK = (244, 238, 226), (60, 44, 40)
GREEN, RED = (120, 220, 120), (236, 96, 64)
CARD_BODY = 168
PER_ROW = 5
THUMB = 56
MIN_TEXT = 18
CHUNK = "gamelab-card"
NOT_SAVED = "square not saved"
SAMPLE_NOTE = "sample sheet: not a saved team"
HIGH = {10: (236, 140, 255), 11: (236, 140, 255), 12: (96, 206, 236), 13: (84, 140, 255), 14: (150, 90, 255),
        15: (255, 90, 110), 16: (255, 150, 64), 17: (255, 214, 64)}  # one hue per tier from 10 up (ASSUMED)
EDGE_DIRS = [(PITCH_X / 2, PITCH_Y), (PITCH_X, 0), (PITCH_X / 2, -PITCH_Y), (-PITCH_X / 2, -PITCH_Y), (-PITCH_X, 0),
             (-PITCH_X / 2, PITCH_Y)]


# ---- manifest

def portrait_id(path):
    """First 8 hex digits of the SHA-256 of an art path ("" when there is none)."""
    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:8] if path else ""


def read_manifest(path):
    """The `gamelab-card` manifest of a PNG as a dict, or None when the file has no such chunk."""
    from PIL import Image
    with Image.open(path) as im:
        text = (getattr(im, "text", None) or im.info).get(CHUNK)
    return json.loads(text) if text else None


def _save(img, out, manifest):
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text(CHUNK, json.dumps(manifest, separators=(",", ":"), ensure_ascii=True))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    img.convert("RGB").save(tmp, format="PNG", pnginfo=info)
    os.replace(tmp, out)


# ---- geometry

def world(cell):
    col, row = cell
    return ((col + (row & 1) * 0.5) * PITCH_X, row * PITCH_Y)


def draw_order(cells):
    """Indices of `cells` from the farthest row to the nearest (the nearer unit is drawn last, so it stands in front);
    ties keep their order."""
    return sorted(range(len(cells)), key=lambda i: -world(cells[i])[1])


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def hex_corners(cx, cy, r_px, tilt):
    return [(cx + r_px * math.sin(math.radians(60 * k)), cy - r_px * math.cos(math.radians(60 * k)) * tilt) for k in range(6)]


def key(p):
    return (round(p[0] / (PITCH_X / 2)), round(p[1] / PITCH_Y))


# ---- small drawing helpers (PIL inside)

class _Ctx:
    def __init__(self, parts):
        self.parts = parts

    def font(self, size, serif=False, italic=False):
        return self.parts.fonts(italic)(max(size, MIN_TEXT), serif=serif)

    def fit(self, d, text, size, max_w, serif=False):
        f = self.font(size, serif)
        while getattr(f, "size", MIN_TEXT) > MIN_TEXT and d.textlength(text, font=f) > max_w:
            f = self.font(f.size - 1, serif)
        return f

    def tier_ring(self, q):
        if not q:
            return (190, 170, 120)
        if q >= 10:
            return HIGH.get(q, (255, 214, 64))
        bg = ((self.parts.tables or {}).get("icon") or {}).get("bg", {}).get(str(q))
        im = self.parts.get(bg)
        return self.parts._mean_color(im, 0.0, True) if im is not None else (190, 170, 120)

    def tier_dark(self, look):
        return tuple(round(v * 0.62) for v in self.tier_ring(look.get("quality")))

    def tier_light(self, look):
        return tuple(round(v + (255 - v) * 0.3) for v in self.tier_ring(look.get("quality")))


def put(img, layer, x, y):
    x, y = round(x), round(y)
    x0, y0 = max(0, -x), max(0, -y)
    x1, y1 = min(layer.width, img.width - x), min(layer.height, img.height - y)
    if x1 > x0 and y1 > y0:
        img.alpha_composite(layer.crop((x0, y0, x1, y1)), (x + x0, y + y0))


def ss_layer(size, fn):
    from PIL import Image, ImageDraw
    w, h = max(1, round(size[0])), max(1, round(size[1]))
    big = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    fn(ImageDraw.Draw(big), SS)
    return big.resize((w, h), Image.LANCZOS)


def rrect(img, box, radius, fill=None, outline=None, width=0):
    x0, y0, x1, y1 = box
    pad = 2

    def f(d, k):
        d.rounded_rectangle((pad * k, pad * k, (pad + x1 - x0) * k, (pad + y1 - y0) * k), radius=radius * k, fill=fill,
                            outline=outline, width=width * k)
    put(img, ss_layer((x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), f), x0 - pad, y0 - pad)


def ellipse(img, box, fill):
    x0, y0, x1, y1 = box
    ox, oy = int(x0) - 2, int(y0) - 2

    def f(d, k):
        d.ellipse(((x0 - ox) * k, (y0 - oy) * k, (x1 - ox) * k, (y1 - oy) * k), fill=fill)
    put(img, ss_layer((int(x1 - x0) + 5, int(y1 - y0) + 5), f), ox, oy)


def wrap(d, text, f, max_w, lines=2):
    out, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= max_w or not cur:
            cur = t
        else:
            out.append(cur)
            cur = w
    out.append(cur)
    return out[:lines] if len(out) <= lines else out[:lines - 1] + [" ".join(out[lines - 1:])]


def footer_lines(d, text, font):
    """The footer's lines, each no wider than the card's inside (W - 80 px); a word wider than that stays alone."""
    return wrap(d, text, font, W - 80, lines=4)


def make_bust(parts, unit, h):
    """The cut-out with its lower edge faded into the tile (alpha ramps to 0 over the bottom 30 %)."""
    from PIL import Image, ImageChops
    bust = parts.unit_portrait(unit, round(h * 0.78), h, "bust")
    fade = round(h * 0.30)
    ramp = Image.new("L", bust.size, 255)
    px = ramp.load()
    for y in range(bust.height - fade, bust.height):
        t = (bust.height - 1 - y) / fade
        v = round(255 * t * t * (3 - 2 * t))
        for x in range(bust.width):
            px[x, y] = v
    bust.putalpha(ImageChops.multiply(bust.getchannel("A"), ramp))
    return bust


def alpha_rect(bust, ox, oy):
    box = bust.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox() or (0, 0, bust.width, bust.height)
    return (ox + box[0], oy + box[1], ox + box[2], oy + box[3])


def own_plate(cx, unit):
    """The slim plate: dark bar with 'Lvl. N' in the tier colour, the faction icon over its left end, the charm icon on
    it, star pips under. Returns (RGBA, anchor x)."""
    from PIL import Image, ImageDraw
    parts = cx.parts
    look = unit.get("look") or {}
    nf, lf = cx.font(20, True, True), cx.font(18, True, True)
    probe = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    num = str(look["level"]) if look.get("level") is not None else ""
    lw = probe.textlength("Lvl.", font=lf) + 3
    tw = lw + probe.textlength(num, font=nf)
    bar_h, fr = 28, 16
    bar_w = round(18 + tw + 7) if num else 0  # no level: no capsule, only the faction disc with the stars under it
    left = fr if num else 28
    pip_w = bar_w - 6 if num else 52
    charm = parts.charm_icon(look.get("charm"), 26) if look.get("charm") is not None else None
    fac = parts.get(unit.get("faction"))
    pips_h = 12 if look.get("stars") else 0
    top = (charm.height - 3) if charm is not None else 0
    wid = left + bar_w if num else 2 * left
    hei = top + fr + bar_h // 2 + (pips_h + 3 if pips_h else 0) + 6
    by = top + fr - bar_h // 2 + 2
    cy = by + bar_h // 2

    def shapes(d, k):
        if num:
            d.rounded_rectangle((left * k, by * k, (left + bar_w) * k, (by + bar_h) * k), radius=bar_h // 2 * k, fill=(26, 18, 30, 190))
        d.ellipse(((left - fr) * k, (cy - fr) * k, (left + fr) * k, (cy + fr) * k), fill=(240, 245, 250, 255),
                  outline=(160, 180, 190, 255), width=k)
    out = ss_layer((wid, hei), shapes)
    if fac is not None:
        s = 2 * fr - 8
        out.alpha_composite(fac.resize((s, s), Image.LANCZOS), (left - s // 2, cy - s // 2))
    if charm is not None:
        out.alpha_composite(charm, (left - charm.width // 2, 0))
    if num:
        col = cx.tier_light(look)
        d = ImageDraw.Draw(out)
        d.text((left + 18, cy + 8), "Lvl.", font=lf, fill=col + (255,), anchor="ls")
        d.text((left + 18 + lw, cy + 9), num, font=nf, fill=col + (255,), anchor="ls")
    if pips_h:
        row = parts.star_row(look["stars"], look.get("star_sprite"), pip_w, size=pips_h)
        if row is not None:
            out.alpha_composite(row, (left + 3 if num else left - row.width // 2, by + bar_h + 1))
    return out, wid / 2


def enemy_plate(cx, e):
    from PIL import Image
    fac = cx.parts.get(e.get("faction"))

    def f(d, k):
        d.rounded_rectangle((0, 0, 41 * k, 27 * k), radius=13 * k, fill=(70, 24, 22, 205), outline=(255, 150, 100, 255), width=2 * k)
    out = ss_layer((42, 28), f)
    if fac is not None:
        out.alpha_composite(fac.resize((22, 22), Image.LANCZOS), (10, 3))
    return out, 21


def enemy_groups(enemies):
    seen = {}
    for e in enemies:
        g = seen.setdefault(e["tid"], [e["tid"], e.get("name") or str(e["tid"]), e.get("portrait"), 0])
        g[3] += 1
    return [tuple(g) for g in seen.values()]


def strip_layout(cx, groups, probe):
    f = cx.font(20)
    lines, cur, x = [], [], 0
    for g in groups:
        label = g[1] + (f" x{g[3]}" if g[3] > 1 else "")
        w = 48 + 8 + probe.textlength(label, font=f) + 26
        if cur and x + w > W - 100:
            lines.append(cur)
            cur, x = [], 0
        cur.append((g, label, x))
        x += w
    if cur:
        lines.append(cur)
    return lines


# ---- the drawing

def _draw(card, art_root=None, frames=None, tables=None):
    """(image, manifest, faces covered, parts): the drawing of `draw`; `faces covered` counts the faces a nearer
    figure, plate or label overlaps (the layout check)."""
    from PIL import Image, ImageDraw
    from tools.card_parts import Parts
    parts = Parts(art_root, frames, tables or {})
    cx = _Ctx(parts)
    units, enemies = card.get("units") or [], card.get("enemies") or []
    placed = [u for u in units if u.get("cell") is not None]
    unplaced = [u for u in units if u.get("cell") is None]
    en_placed = [e for e in enemies if e.get("cell") is not None]
    squares = [tuple(c) for c in card.get("squares") or ()]
    own_cells = set(squares) | {tuple(u["cell"]) for u in placed}
    en_cells = {tuple(e["cell"]) for e in en_placed}
    probe0 = ImageDraw.Draw(Image.new("RGBA", (4, 4)))

    # board geometry: the playable area is every lattice tile in the box the used tiles span
    used = [world(c) for c in own_cells | en_cells]
    field_pts, scale, left, xmin, ymax, ymin = {}, 1.0, 0.0, 0.0, 0.0, 0.0
    if used:
        xs0, xs1 = min(p[0] for p in used), max(p[0] for p in used)
        ys0, ys1 = min(p[1] for p in used), max(p[1] for p in used)
        field = set()
        for row in range(round(ys0 / PITCH_Y), round(ys1 / PITCH_Y) + 1):
            shift = (row & 1) * 0.5 * PITCH_X
            for col in range(round((xs0 - shift) / PITCH_X) - 1, round((xs1 - shift) / PITCH_X) + 2):
                p = (col * PITCH_X + shift, row * PITCH_Y)
                if xs0 - 1e-6 <= p[0] <= xs1 + 1e-6:
                    field.add(key(p))
        field_pts = {key(world(c)): world(c) for c in own_cells | en_cells}
        for k in field:
            field_pts.setdefault(k, (k[0] * PITCH_X / 2, k[1] * PITCH_Y))
        pts = list(field_pts.values())
        xmin, xmax = min(p[0] for p in pts), max(p[0] for p in pts)
        ymax, ymin = max(p[1] for p in pts), min(p[1] for p in pts)
        tiles_w = (xmax - xmin) / PITCH_X + 1.05
        scale = min(TILE_MAX / PITCH_X, (W - 40) / (tiles_w * PITCH_X))
        left = W / 2 - ((xmax + xmin) / 2 - xmin) * scale
    top_ref = [0]

    def P(x, y):
        return (left + (x - xmin) * scale, top_ref[0] + (ymax - y) * scale * TILT)

    r_px = HEX_R * scale
    bust_h = round(PITCH_X * scale * 0.85)
    note = card.get("note")
    groups = enemy_groups(enemies)
    strip = strip_layout(cx, groups, probe0) if groups else []
    strip_top = 176 + (32 if note else 0)
    strip_h = (len(strip) * 56 + 40) if strip else 0
    board_top = strip_top + strip_h + (10 if strip else 0)
    if used:
        head = bust_h + (105 if any(world(u["cell"])[1] == ymax for u in placed) else 45)
        top_ref[0] = board_top + head
        last_feet = P(0, ymin)[1]
        art = card.get("artifact")
        tab_h = 120 if art else 0
        board_bottom = round(last_feet + r_px * TILT + 50 + tab_h)
    else:
        art, tab_h, board_bottom = card.get("artifact"), 0, board_top
    # units without a saved square: a row of portraits under the board
    un_lines = []
    cur, x = [], 0
    lf_un = cx.font(18)
    for u in unplaced:
        lab = u.get("label") or u.get("name") or str(u["tid"])
        w = THUMB + 10 + max(probe0.textlength(lab, font=lf_un), probe0.textlength(NOT_SAVED, font=lf_un)) + 24
        if cur and x + w > W - 80:
            un_lines.append(cur)
            cur, x = [], 0
        cur.append((u, lab, x))
        x += w
    if cur:
        un_lines.append(cur)
    un_top = board_bottom
    un_h = (34 + len(un_lines) * (THUMB + 12) + 14) if un_lines else 0
    panel_top = un_top + un_h

    heroes = [u for u in units if u["kind"] == "hero"]
    px, py, bh = _pad(CARD_BODY)
    subs_of = {}
    for u in units:
        if u["kind"] == "sub":
            subs_of.setdefault(u["hero"], []).append(u)
    rows = [heroes[i:i + PER_ROW] for i in range(0, len(heroes), PER_ROW)]
    slot = (W - 60) / PER_ROW
    lines_of = {h["tid"]: parts.set_line(h.get("look") or {}, round(slot - 14)) for h in heroes}
    row_heights = []
    for r in rows:
        line_h = max((lines_of[h["tid"]].height + 6 if lines_of[h["tid"]] is not None else 0 for h in r), default=0)
        th = max((1 + len(subs_of[h["tid"]]) if subs_of.get(h["tid"]) else 0 for h in r), default=0) * (THUMB + 6)
        row_heights.append(bh + 104 + line_h + th + 14)
    H = panel_top + 74 + sum(row_heights) + 90
    img = gradient(W, H, (38, 30, 58), (92, 64, 96))
    d = ImageDraw.Draw(img)
    manifest_units, manifest_cards = [], []

    title = card.get("title") or "Share card"
    tf = cx.font(48, True)
    tw = d.textlength(title, font=tf)
    rrect(img, (round((W - tw) / 2 - 40), 30, round((W + tw) / 2 + 40), 100), 35, fill=(24, 18, 30, 200))
    d.text((W / 2, 65), title, font=tf, fill=(250, 244, 230), anchor="mm")
    res = card.get("result")
    if res:
        per_run = (res.get("damage") or 0) / max(1, res.get("seeds") or 1)
        sub = f"Line {res.get('line')}  ·  won {res.get('wins')} of {res.get('seeds')} runs  ·  {per_run / 1e9:,.0f}B damage"
        d.text((W / 2, 130), sub, font=cx.font(22), fill=(220, 206, 230), anchor="mm")
    if note:
        d.text((W / 2, 158), note, font=cx.fit(d, note, 20, W - 60), fill=(250, 214, 140), anchor="mm")

    if strip:
        rrect(img, (30, strip_top, W - 30, strip_top + strip_h), 22, fill=(70, 24, 22, 215), outline=(255, 150, 100, 255), width=2)
        d.text((52, strip_top + 8), "Enemy", font=cx.font(20, True), fill=(255, 190, 150))
        for li, line in enumerate(strip):
            yy = strip_top + 34 + li * 56
            for g, label, x in line:
                img.alpha_composite(parts.unit_portrait({"portrait": g[2], "name": g[1]}, 48, 48, "round"), (round(52 + x), yy))
                d.text((52 + x + 56, yy + 24), label, font=cx.font(20), fill=(255, 236, 220), anchor="lm")

    figs, covers = [], []
    if used:
        bh_px = round(board_bottom - board_top)
        k = SS
        layer = Image.new("RGBA", (W * k, max(1, bh_px) * k), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)

        def poly(p, fill=None, outline=None, width=0, r=0.95):
            c0, c1 = P(*p)
            cs = hex_corners(c0, c1 - board_top, r_px * r, TILT)
            ld.polygon([(x * k, y * k) for x, y in cs], fill=fill, outline=outline, width=width * k)

        for kk, p in field_pts.items():
            c0, c1 = P(*p)
            cs = hex_corners(c0, c1 - board_top, r_px, TILT)
            for i in range(6):
                if key((p[0] + EDGE_DIRS[i][0], p[1] + EDGE_DIRS[i][1])) not in field_pts:
                    a, b = cs[i], cs[(i + 1) % 6]
                    ld.line([(a[0] * k, a[1] * k), (b[0] * k, b[1] * k)], fill=(235, 225, 210, 70), width=2 * k)
        for c in own_cells:
            poly(world(c), fill=(236, 214, 170, 150), outline=(250, 242, 224, 190), width=2)
        for c in en_cells:
            poly(world(c), fill=(232, 90, 60, 105), outline=RED + (255,), width=4)
        for c in {tuple(u["cell"]) for u in placed}:
            poly(world(c), outline=GREEN + (255,), width=4)
        put(img, layer.resize((W, max(1, bh_px)), Image.LANCZOS), 0, board_top)

        items = [("own", u) for u in placed] + [("enemy", e) for e in en_placed]
        for i in draw_order([tuple(t[1]["cell"]) for t in items]):
            kind, u = items[i]
            c0, c1 = P(*world(u["cell"]))
            pet = kind == "own" and u["kind"] == "pet"
            h = round(bust_h * (0.7 if pet else 1.0))
            bust = make_bust(parts, u, h)
            half = PITCH_X * scale / 2
            ellipse(img, (c0 - half * 0.7, c1 - 6, c0 + half * 0.7, c1 + 24), (20, 10, 20, 120))
            ox, oy = round(c0 - bust.width / 2), round(c1 + 14 - bust.height)
            put(img, bust, ox, oy)
            rect = alpha_rect(bust, ox, oy)
            w_, h_ = rect[2] - rect[0], rect[3] - rect[1]
            figs.append({"kind": kind, "unit": u, "rect": rect, "pet": pet, "cx": c0,
                         "face": (rect[0] + w_ * 0.22, rect[1] + h_ * 0.02, rect[2] - w_ * 0.22, rect[1] + h_ * 0.40)})
        pair_heroes = set(subs_of)
        for i, f in enumerate(figs):
            u = f["unit"]
            if f["pet"]:
                pl = None
            elif f["kind"] == "enemy":
                pl, ax = enemy_plate(cx, u)
            else:
                pl, ax = own_plate(cx, u)
            top_y = f["rect"][1]
            if pl is not None:
                x, y = round(f["cx"] - ax), top_y - pl.height + 4
                put(img, pl, x, y)
                covers.append(((x, y, x + pl.width, y + pl.height), i, "plate"))
                top_y = y
            if f["kind"] == "own" and (u["kind"] in ("sub", "pet") or u["tid"] in pair_heroes):
                text = u["label"] if u["kind"] != "pet" else f"{u['label']} (pet)"
                lf = cx.fit(d, text, 18, 120)
                lines = wrap(d, text, lf, 120)
                lw = max(d.textlength(t, font=lf) for t in lines)
                r = (round(f["cx"] - lw / 2 - 7), top_y - 22 * len(lines) - 6, round(f["cx"] + lw / 2 + 7), top_y - 2)
                rrect(img, r, 9, fill=(24, 18, 30, 215))
                for j, t in enumerate(lines):
                    d.text((f["cx"], r[1] + 11 + 22 * j), t, font=lf, fill=(255, 244, 225), anchor="mm")
                covers.append((r, i, "label"))
    covered = 0
    for i, f in enumerate(figs):
        if any(overlap(f["face"], r) for r, j, _ in covers if j != i) or any(
                overlap(f["face"], g["rect"]) for g in figs[i + 1:]):
            covered += 1

    if art and used:
        tab = (0, board_bottom - tab_h - 10, 300, board_bottom - 8)
        name = art.get("name") or "Artifact"
        one_line = art.get("level") is None  # no level line under the name: the name is centred beside the icon, on a box that fits it
        if one_line:
            name_font = cx.font(30)
            tab = (0, tab[1], max(300, round(132 + d.textlength(name, font=name_font) + 28)), tab[3])
        rrect(img, tab, 26, fill=(200, 70, 62, 255), outline=(250, 232, 220, 255), width=4)
        icon = parts.get(art.get("icon"))
        if icon is not None:
            ic = icon.copy()
            ic.thumbnail((100, 100))
            img.alpha_composite(ic, (22, tab[1] + (tab_h - ic.height) // 2))
        if art.get("level") is not None:  # a result file that does not save the artifact's level draws no "+"
            parts.outlined_text(img, (tab[2] - 16, tab[3] - 14), f"+{art['level']}", cx.font(40, True), width=3, anchor="rd")
        if one_line:
            parts.outlined_text(img, (132, (tab[1] + tab[3]) // 2), name, name_font, width=2, anchor="lm")
        else:
            parts.outlined_text(img, (132, tab[1] + 22), name, cx.fit(d, name, 22, 170), width=2)

    if un_lines:
        d.text((40, un_top + 6), "Squares not saved", font=cx.font(20, True), fill=(250, 214, 140))
        for li, line in enumerate(un_lines):
            yy = un_top + 34 + li * (THUMB + 12)
            for u, lab, x in line:
                img.alpha_composite(parts.unit_portrait(u, THUMB, THUMB, "round"), (round(40 + x), yy))
                d.text((40 + x + THUMB + 10, yy + THUMB / 2 - 11), lab, font=lf_un, fill=(255, 244, 225), anchor="lm")
                d.text((40 + x + THUMB + 10, yy + THUMB / 2 + 11), NOT_SAVED, font=lf_un, fill=(250, 214, 140), anchor="lm")

    rrect(img, (0, panel_top, W, H + 40), 40, fill=CREAM + (255,))
    d.text((40, panel_top + 22), "Team", font=cx.font(30, True), fill=INK)
    y = panel_top + 74
    for r, rh in zip(rows, row_heights):
        for i, h in enumerate(r):
            bx = round(30 + i * slot + (slot - CARD_BODY) / 2)
            img.alpha_composite(parts.hero_card(h, CARD_BODY), (bx - px, y - py))
            look = h.get("look") or {}
            tier = look.get("tier") or ""
            nm = h.get("name") or str(h["tid"])
            cxm = bx + CARD_BODY / 2
            nf = cx.fit(d, nm, 24, slot - 6)
            tier_y = y + bh + 62
            if d.textlength(nm, font=nf) > slot - 6:
                nf = cx.font(20)
                for kk, ln in enumerate(wrap(d, nm, nf, slot - 6)):
                    d.text((cxm, y + bh + 20 + 23 * kk), ln, font=nf, fill=INK, anchor="ma")
                tier_y = y + bh + 70
            else:
                d.text((cxm, y + bh + 28), nm, font=nf, fill=INK, anchor="ma")
            d.text((cxm, tier_y), tier, font=cx.fit(d, tier, 22, slot - 6), fill=cx.tier_dark(look), anchor="ma")
            ty = y + bh + 100
            line = lines_of[h["tid"]]
            if line is not None:
                img.alpha_composite(line, (round(cxm - line.width / 2), ty))
                ty += line.height + 6
            for t in ([h] + subs_of.get(h["tid"], []) if subs_of.get(h["tid"]) else []):
                th = parts.unit_portrait(t, THUMB, THUMB, "round")
                ellipse(img, (bx + 2, ty - 3, bx + THUMB + 8, ty + THUMB + 3), (250, 214, 140, 255))
                img.alpha_composite(th, (bx + 5, ty))
                lab = t.get("label") or ""
                lf = cx.fit(d, lab, 18, CARD_BODY - THUMB - 14)
                lines = wrap(d, lab, lf, CARD_BODY - THUMB - 14)
                for kk, ln in enumerate(lines):
                    d.text((bx + THUMB + 14, ty + THUMB / 2 + (kk - (len(lines) - 1) / 2) * 21), ln, font=lf, fill=INK, anchor="lm")
                ty += THUMB + 6
            manifest_cards.append({"tid": h["tid"], "frame": look.get("frame"), "charm": look.get("charm"),
                                   "stars": look.get("stars") or 0, "set": (look.get("set") or {}).get("kind", "none")})
        y += rh
    ff = cx.font(20)
    foot = footer_lines(d, card.get("footer") or "", ff)
    for kk, ln in enumerate(foot):  # a long footer wraps inside the card; the last line keeps its place
        d.text((40, H - 50 - 24 * (len(foot) - 1 - kk)), ln, font=ff, fill=INK)

    for u in units:
        manifest_units.append({"tid": u["tid"], "kind": u["kind"], "slot": u.get("slot"), "placed": u.get("cell") is not None,
                               "portrait": portrait_id(u.get("portrait") or u.get("card_portrait"))})
    manifest = {"design": "A", "version": 1, "size": [W, H], "squares": len(own_cells), "enemies": len(enemies), "units": manifest_units, "cards": manifest_cards,
                "sources": card.get("sources"), "missing": len(parts.missing)}
    return img, manifest, covered, parts


def _pad(body_w):
    from tools.card_parts import card_pad
    return card_pad(body_w)


def draw(card, out, art_root=None, frames=None, tables=None):
    """Draw design A for `card` to the PNG `out` (outside the repository; written under a temporary name and renamed)
    with the manifest embedded; returns the manifest."""
    from gamelab.paths import ensure_outside_repo
    ensure_outside_repo(out)
    img, manifest, _, _ = _draw(card, art_root, frames, tables)
    _save(img, out, manifest)
    return manifest


# ---- the sample sheet

KINDS = (("set", "set"), ("mixed", "mixed"), ("plain", "plain"), ("partial", "fewer than three"), ("none", "none"))
NO_CACHE = "no site cache at {path}: run `.venv/bin/python -m tools.web build` first"


def sample_cases(pools):
    """Seven gemIDs lists from {series: [charm ids]} of one hero (series 0 holds the plain charms), by the plan: two
    full sets, two of one set plus one of another, two of a set plus one plain, three plain, two charms, none.
    Raises ValueError when the hero has charms of fewer than two sets or fewer than three plain ones."""
    sets = sorted(s for s in pools if s and pools[s])
    plain = pools.get(0, [])
    if len(sets) < 2 or len(plain) < 3:
        raise ValueError("a hero needs charms of two sets and three plain ones")
    a, b = pools[sets[0]][0], pools[sets[1]][0]
    return [[a] * 3, [b] * 3, [a, a, b], [b, b, plain[0]], plain[:3], plain[:2], []]


def _site_cache():
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    paths = [Path(work_dir()) / "web" / "site.db", main_checkout().parent / WORK_DIR_NAME / "web" / "site.db"]
    return next((p for p in paths if p.is_file()), paths[-1])


def default_sample_out():
    """`work_dir("share")/sample-opt56.png`: the sample sheet goes where the work folder in use keeps its pictures."""
    from gamelab.paths import work_dir
    return Path(work_dir("share")) / "sample-opt56.png"


def sample(out=None):
    """Draw the sample sheet; prints the sample line and returns the exit code (2 when the site cache or its login
    list is missing)."""
    import sqlite3
    from gamelab.paths import ensure_outside_repo
    from gamelab.sim import host
    from gamelab.web import levels
    from tools import card_rules, card_tables
    from tools.share_image import default_art
    from tools.stage_pngs import english_text
    cache = _site_cache()
    if not cache.is_file():
        print("share_card: " + NO_CACHE.format(path=cache), file=sys.stderr)
        return 2
    db = sqlite3.connect(f"file:{cache}?mode=ro", uri=True)
    try:
        lv = levels.load(db)
        squares = json.loads(dict(db.execute("SELECT key, value FROM meta")).get("squares") or "null")
    finally:
        db.close()
    if lv is None or not squares:
        print("share_card: the site cache has no login list or squares: run `.venv/bin/python -m tools.web account "
              "<captures>` and `.venv/bin/python -m tools.web build` first", file=sys.stderr)
        return 2
    out = Path(out) if out else default_sample_out()
    ensure_outside_repo(out)
    art = default_art()
    lua = host.new_runtime()
    host.load(lua)
    tables = card_tables.read(lua, english_text())
    frames = card_tables.frames(art)
    card_tables.attach_frames(tables, frames)
    pools = card_tables.hero_pools(lua, tables)
    heroes, cases = [], []
    for tid in sorted(lv.newest):
        if tid in pools and str(tid) in tables["unit"] and len(heroes) < 7:
            try:
                cases.append(sample_cases(pools[tid]))
            except ValueError:
                continue
            heroes.append(tid)
    if len(heroes) < 7:
        print(f"share_card: only {len(heroes)} heroes of the newest login have charms of two sets and three plain ones",
              file=sys.stderr)
        return 2
    records = {t: {**lv.newest[t], "gemIDs": cases[i][i]} for i, t in enumerate(heroes)}
    units = [("hero", t, i + 1, squares[str(i + 1)]) for i, t in enumerate(heroes)]
    card = card_rules.build_card(units, records, tables, title="Charm line sample", sources={"squares": "sample", "records": "sample"},
                                 footer="Sample sheet")
    card["note"] = SAMPLE_NOTE
    card["squares"] = [tuple(c) for c in squares.values()]
    manifest = draw(card, out, art, frames, tables)
    kinds = [(u["look"] or {})["set"] for u in card["units"]]
    count = {k: sum(x["kind"] == k for x in kinds) for k, _ in KINDS}
    from tools.card_parts import Parts
    parts = Parts(art, frames, tables)
    logos = [x["logo"] for x in kinds if x["kind"] == "set"]
    found = sum(parts.get(x) is not None for x in logos if x)
    print(f"sample: {len(manifest['cards'])} of {len(kinds)} charm cases drawn (" +
          ", ".join(f"{label} {count[k]}" for k, label in KINDS if count[k]) + f"); logos {found} of {len(logos)}")
    print(out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Share picture design A.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="draw the sample sheet of charm cases")
    s.add_argument("--out", help="default: <work folder>/share/sample-opt56.png")
    args = ap.parse_args(argv)
    return sample(args.out)


if __name__ == "__main__":
    sys.exit(main())
