"""The stage board as inline SVG and HTML, and the short number form (WEB-9 step 1).

Why: the stage page shows the enemy lineup and the winning team on a hex board like the share PNG
(`tools.share_card.draw`), but as links and selectable text, not a picture. No image is generated here: the page
holds SVG built from the stored cells, and the portraits are `<image href="/art/unit/<id>">` that the server answers
(`gamelab.web.art`). Geometry is imported from `tools.formation_card` (`HEX_R`, `PITCH_X`, `TILT`, `lattice`,
`Projection`), read-only, so the page and the PNG cannot drift apart; that module loads PIL only inside `draw`.
This module imports no lupa, PIL, `tools.share_image`, `tools.hero_art` or `tools.lineup`.

- **Positions.** A cell is odd-r `(col, row)`: world x = sqrt(3) * HEX_R * (col + 0.5 * (row & 1)), world y = 1.5 * HEX_R *
  row, as `pages._xy` and as the lineup's stored `pos` (MEASURED: 54,316 of 54,316 tiles). Python's
  `&` makes a negative odd row odd, as the lattice needs. MEASURED 1 run: 50 of 50 pet units of 25
  saved winning battles stand at the first tick on their slot's cell (the history store, current pack, the engine's own
  first tick); heroes 155 of 155, subordinate heroes 6 of 6.
- **Short numbers.** `short` follows the client's `ed.numberFormat35`, English branch (READ IN CODE
  WORK/decompiled/hu_game_base.lua 39497-39533): checked from the top, T (divide by 1e12) from 1e14, B (1e9) from 1e11,
  M (1e6) from 1e8, K (1e3) from 1e5; math.floor of the scaled value, with the thousands separator kept (`99,999K`);
  below 1e5 the client uses `addThousandsSeparator`, which adds no separator under 10,000 (`1250M`, `9999`), (hu_game_base.lua 39925-39952) and we floor to an integer. The
  client's battle-statistics damage label (`HeroDataItem`, WORK/decompiled/hu_game_module2.lua 282058, with the pet's
  282516) and the hero detail's attribute values (`HeroDetailAttributesView`, hu_game_module3.lua 97076) call
  `ed.numberFormat35`; the other formats (24 on combat power and guild screens, 46 on guild bosses) are not used here.
  The sign is kept by working on the magnitude (ours; the client's floor would round -99.5 to -100).
- The markup has no `style=` and no `<style`, so the CSP (`style-src 'self'`) holds; colour is in `static/board.css`.
  MEASURED (WebKit screenshots at 1280 px, WEB-9 steps 5 to 7): a browser draws SVG `<image href="/art/...">` under
  `img-src 'self'`.
- **Text size.** A CSS `font-size` beats the `font-size` attribute, and `site.css` sets 5px on every `svg text`, so the
  size is set as an attribute on the token's `<g>` and `board.css` gives `svg.field text` `font-size: inherit`: the text
  takes the computed size, and `textLength` (which is computed from it) stays a shrink, never a stretch.
"""
import html
import math

from tools.formation_card import HEX_R, PITCH_X, TILT, Projection, lattice

WIDTH = 1080  # the card's default width
HALF_W, FACE_H = 90, 248  # a hero portrait is 180 by 248 px (MEASURED: spui_herohead_84.png); a twin's half is 90 wide
NO_DATA = '<p class="muted">no board data</p>'


def esc(text):
    return html.escape(str(text), quote=True)


def _sep(n):
    """The client's `addThousandsSeparator`: a number under 10,000 in magnitude comes back unchanged (hu_game_base.lua 39925-39952)."""
    return f"{n:,}" if n >= 10000 else str(n)


def short(v):
    """The client's short number (module docstring); `-` for None, NaN and infinity."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(v):
        return "-"
    a, sign = abs(v), "-" if v < 0 else ""
    for limit, div, suffix in ((1e14, 1e12, "T"), (1e11, 1e9, "B"), (1e8, 1e6, "M"), (1e5, 1e3, "K")):
        if a >= limit:
            return f"{sign}{_sep(math.floor(a / div))}{suffix}"
    n = math.floor(a)
    return f"{sign if n else ''}{_sep(n)}"


def full(v):
    """Thousands separators, at most 2 decimals, trailing zeros dropped; `-` for None, NaN and infinity."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(v):
        return "-"
    text = f"{v:,.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def world(cell):
    """World (x, y) of an odd-r cell (col, row), as `pages._xy` with size HEX_R."""
    col, row = cell
    return HEX_R * math.sqrt(3) * (col + 0.5 * (row & 1)), HEX_R * 1.5 * row


def name_lines(name):
    """One or two lines: a name over 10 characters with a space splits at the space nearest the middle."""
    words = name.split()
    if len(name) <= 10 or len(words) < 2:
        return [name]
    cut = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(name) / 2))
    return [" ".join(words[:cut]), " ".join(words[cut:])]


def _label(unit):
    return str(unit.get("name") or f"unit {unit['tid']}")


def _token(unit, kind, cx, cy, tile_w):
    pet = bool(unit.get("pet"))
    w = tile_w * (0.66 if pet else 0.8)
    h = tile_w * (0.46 if pet else 0.5)
    x, y = cx - w / 2, cy + tile_w * 0.12 - h
    name, tid = _label(unit), int(unit["tid"])
    fs = max(11.0, h * 0.2)  # the name's size; the level text takes it too (it is set on the token's <g>)
    lines = name_lines(name)
    ring = unit.get("ring")
    out = [f'<g class="tok {kind}{" pet" if pet else ""}{f" ring-{esc(ring)}" if ring else ""}" data-tid="{tid}" font-size="{fs:.1f}">',
           f'<title>{esc(unit.get("title") or name)}</title>',
           f'<rect class="tb" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{w / 10:.1f}"/>']
    if unit.get("frame"):  # the quality background of an own hero (WEB-10; the card draws none for an enemy)
        out.append(f'<image class="frm" href="{esc(unit["frame"])}" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" '
                   f'height="{h:.1f}" preserveAspectRatio="xMidYMid slice"/>')
    if unit.get("face") and unit.get("half") in ("l", "r"):  # one portrait of two units: each token shows its own half
        vx = 0 if unit["half"] == "l" else HALF_W
        out.append(f'<svg class="face half" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                   f'viewBox="{vx} 0 {HALF_W} {FACE_H}" preserveAspectRatio="xMidYMid slice">'
                   f'<image href="{esc(unit["face"])}" x="0" y="0" width="{2 * HALF_W}" height="{FACE_H}"/></svg>')
    elif unit.get("face"):
        out.append(f'<image class="face" href="{esc(unit["face"])}" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" '
                   f'height="{h:.1f}" preserveAspectRatio="xMidYMid slice"/>')
    if ring:
        out.append(f'<rect class="rg" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{w / 10:.1f}"/>')
    out.append(f'<rect class="ns" x="{x:.1f}" y="{y + h - fs * 1.2 * len(lines) - 4:.1f}" width="{w:.1f}" '
               f'height="{fs * 1.2 * len(lines) + 4:.1f}"/>')
    if unit.get("fac"):
        fsz = max(10.0, h * 0.3)
        out.append(f'<image class="fac" href="{esc(unit["fac"])}" x="{x + 4:.1f}" y="{y + 4:.1f}" width="{fsz:.1f}" '
                   f'height="{fsz:.1f}"/>')
    for i, line in enumerate(lines):
        fit = ""
        if len(line) > 12:  # shrink to the token, never stretch
            fit = f' textLength="{min(w - 8, 0.55 * fs * len(line)):.1f}" lengthAdjust="spacingAndGlyphs"'
        ty = y + h - fs * 1.2 * (len(lines) - i - 0.5) - 2 + fs * 0.35
        out.append(f'<text class="nm" x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle"{fit}>'
                   f'{esc(line)}</text>')
    if unit.get("level"):
        out.append(f'<text class="lv" x="{x + w - 5:.1f}" y="{y + max(9.0, h * 0.23) + 3:.1f}" '
                   f'text-anchor="end">Lvl. {esc(unit["level"])}</text>')
    out.append("</g>")
    html_out = "".join(out)
    if unit.get("href"):
        html_out = f'<a href="{esc(unit["href"])}">{html_out}</a>'
    return html_out


def field_svg(foes, squares, team):
    """The board. `foes` and `team`: lists of dicts {tid, cell, name, level, face, fac, title, href, pet}, `face` and
    `fac` the portrait and faction URLs or None; `squares`: {slot: cell} or None (foes only: no square outlines);
    cells are (col, row). No points gives the "no board data" paragraph."""
    foes, team = list(foes or []), list(team or [])
    sq = sorted({tuple(c) for c in (squares or {}).values()}, key=lambda c: (world(c)[1], world(c)[0]))
    pts = sorted({world(tuple(u["cell"])) for u in foes + team} | {world(c) for c in sq})
    if not pts:
        return NO_DATA
    span_x = max(p[0] for p in pts) - min(p[0] for p in pts) + 2 * HEX_R
    span_y = (max(p[1] for p in pts) - min(p[1] for p in pts) + 2 * HEX_R) * TILT
    scale = min(WIDTH * 150 / 1080 / PITCH_X, (WIDTH - 100) / span_x)
    top = 0.6 * scale * PITCH_X
    box = (50, top, WIDTH - 50, top + span_y * scale + 1)
    proj = Projection.fit(pts, box, max_scale=scale)
    tile_w = proj.scale * PITCH_X
    height = box[3] + 0.4 * tile_w

    def poly(kind, cell):
        corners = proj.hexagon(*world(cell), HEX_R * 0.95)
        return (f'<polygon class="hex {kind}" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in corners)}"/>')

    lat = []
    for x, y in lattice(pts, 3):
        corners = proj.hexagon(x, y, HEX_R * 0.97)
        if all(0 <= cx <= WIDTH and 0 <= cy <= height for cx, cy in corners):
            lat.append("M" + "L".join(f"{cx:.1f},{cy:.1f}" for cx, cy in corners) + "Z")
    out = [f'<svg class="field" viewBox="0 0 {WIDTH} {height:.0f}" role="img" aria-label="battle board" '
           f'data-foes="{len(foes)}" data-own="{len(team)}">', f'<path class="lat" d="{"".join(lat)}"/>']
    for kind, cells in (("foe", {tuple(u["cell"]) for u in foes}), ("sq", set(sq)), ("own", {tuple(u["cell"]) for u in team})):
        out += [poly(kind, c) for c in sorted(cells, key=lambda c: (world(c)[1], world(c)[0]))]
    tokens = [(u, "foe") for u in foes] + [(u, "own") for u in team]
    # back to front: larger world y is further up the screen and drawn first; ties break on content, not input order
    tokens.sort(key=lambda t: (-world(tuple(t[0]["cell"]))[1], world(tuple(t[0]["cell"]))[0], t[1],
                               int(t[0]["tid"]), _label(t[0]), str(t[0].get("level"))))
    for unit, kind in tokens:
        cx, cy = proj(*world(tuple(unit["cell"])))
        out.append(_token(unit, kind, cx, cy, tile_w))
    out.append("</svg>")
    return "".join(out)


def _card(unit):
    tid, name = int(unit["tid"]), _label(unit)
    inner = []
    if unit.get("frame"):
        inner.append(f'<img class="frame" src="{esc(unit["frame"])}" alt="" loading="lazy">')
    if unit.get("face"):
        half = f" half-{unit['half']}" if unit.get("half") in ("l", "r") else ""
        inner.append(f'<img class="face{half}" src="{esc(unit["face"])}" alt="" loading="lazy">')
    if unit.get("fac"):
        inner.append(f'<img class="fac" src="{esc(unit["fac"])}" alt="" loading="lazy">')
    if unit.get("level"):
        inner.append(f'<span class="lv">Lvl. {esc(unit["level"])}</span>')
    inner.append(f'<span class="nm">{esc(name)}</span>')
    body = "".join(inner)
    if unit.get("href"):
        body = f'<a href="{esc(unit["href"])}">{body}</a>'
    ring = f" ring-{esc(unit['ring'])}" if unit.get("ring") else ""
    return f'<div class="hcard{" pet" if unit.get("pet") else ""}{ring}" data-tid="{tid}" title="{esc(unit.get("title") or name)}">{body}</div>'


def team_html(cards, artifact=None):
    """The team row: one `hcard` per unit (pets and subs marked `pet` when the card says so), `data-heroes` the count
    of units that are not pets. `artifact`: {name, level, icon (URL or None), template (True: the stage's standard one; nothing extra is shown)}."""
    cards = list(cards or [])
    out = [f'<div class="team" data-heroes="{sum(1 for c in cards if not c.get("pet"))}">']
    if artifact:
        icon = f'<img src="{esc(artifact["icon"])}" alt="" loading="lazy">' if artifact.get("icon") else ""
        lvl = f' <span class="lv">+{esc(artifact["level"])}</span>' if artifact.get("level") else ""
        out.append(f'<div class="artifact">{icon}<span class="nm">{esc(artifact.get("name") or "artifact")}</span>{lvl}</div>')
    out += [_card(c) for c in cards]  # the placed order
    out.append("</div>")
    return "".join(out)
