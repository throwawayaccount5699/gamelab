"""Read the boards of a collected lineup picture: the lattice, the board finder, the grouping (OPT-53 step 11).

Why: the collected pictures hold no hero name as text, and their portraits are not the game's art, so the game's icons
cannot name them. The same hero is the same pixels in every board of the pictures, so a script finds the boards and
groups equal portraits, and each group is named once (MEASURED, probe, 1 picture each: a logo template found 10 of 10
boards; 60 occupied squares fell into 24 groups, none mixed, by eye).

Geometry. Every board carries the artist's logo in one fixed cell, and the other cells follow from the squares the site
cache stores (`squares` meta key, {square: [x, y]}): `lattice`. A template of the logo (cut by `tools.examples
template`) finds the boards; its picture's width and hex pitch give the scale of another picture.

The logo search has no numpy: the sum of absolute differences at every position is built one template pixel at a time
with whole-image Pillow operations, on a half-size grey copy, and each candidate is then measured in full colour.

Every function is pure (PIL is imported inside) but `read_picture`, which opens one file.
"""
import array
import hashlib
import math

LOGO = 0.68          # logo patch side, in pitches
STEPS = (0.94, 0.97, 1.0, 1.03, 1.06)
MATCH = 22.0         # a board's logo: mean absolute RGB difference below this (MEASURED, probe: boards 0.0 to 20.1)
COARSE = 40.0        # the half-size grey search keeps candidates below this, for `MATCH` to decide
MIN_PITCH = 24.0     # a smaller picture is not read
PITCH = 40           # portraits are cut after resampling to this pitch
CORE = 24            # side of the compared patch at `PITCH`; a stored patch has one more pixel on each side
SIDE = CORE + 2
BLANK = 8.0          # a patch with less luminance spread is empty, measured inside `MARGIN`
# the patch's corners reach the hex's border, so the spread is taken inside them (MEASURED on 77 boards, 1 run: empty
# cells 0.1 to 6.9 there, occupied 9.3 and more; over the whole patch empty cells reach 15)
MARGIN = 4
JOIN = 16.0


def lattice(squares):
    """`({square: (dx, dy)}, (dx, dy) of the artifact cell)`: offsets from the logo cell in pitches, `dx` to the right
    and `dy` down, from {square: (x, y)}. A row's cells stand at `x + 0.5 * (y & 1)`, the greatest `y` is the top row,
    and a row is sqrt(3) / 2 of a pitch high. The logo is one cell left of the lowest row's leftmost square, the
    artifact one further."""
    cells = {int(q): (x + 0.5 * (y & 1), y) for q, (x, y) in squares.items()}
    low = min(y for _, y in cells.values())
    logo = min(u for u, y in cells.values() if y == low) - 1
    return {q: (u - logo, (low - y) * math.sqrt(3) / 2) for q, (u, y) in sorted(cells.items())}, (-1.0, 0.0)


def difference(a, b):
    """Mean absolute difference of two RGB images of one size, 0 to 255."""
    from PIL import ImageChops
    return sum(ImageChops.difference(a, b).tobytes()) / (a.width * a.height * 3)


def cut_logo(image, at, pitch):
    """The logo patch of side `LOGO` pitches around `at` in an RGB image."""
    half = round(LOGO * pitch / 2)
    x, y = round(at[0]), round(at[1])
    if not (half <= x <= image.width - half and half <= y <= image.height - half):
        raise ValueError("the logo patch is not inside the picture")
    return image.crop((x - half, y - half, x + half, y + half))


def find_logo(image, logo, limit=MATCH):
    """[(difference, x, y)] of the places (top left corners) where `logo` matches `image`, best first, at least one logo
    apart."""
    from PIL import Image, ImageMath
    grey, small = image.convert("L").reduce(2), logo.convert("L").reduce(2)
    tw, th = small.size
    w, h = grey.width - tw + 1, grey.height - th + 1
    if w < 1 or h < 1:
        return []
    total = Image.new("I", (w, h), 0)
    values = small.tobytes()
    for j in range(th):
        for i in range(tw):
            v = values[j * tw + i]
            step = grey.crop((i, j, i + w, j + h)).point([abs(p - v) for p in range(256)])
            total = ImageMath.lambda_eval(lambda a: a["t"] + a["s"], t=total, s=step)
    sums = array.array("i", total.tobytes())
    near = sorted((s, k // w, k % w) for k, s in enumerate(sums) if s < COARSE * tw * th)
    tried, found = [], []
    for _, y, x in near:
        if any(abs(x - kx) < tw and abs(y - ky) < th for kx, ky in tried):
            continue
        tried.append((x, y))
        best = min(((difference(image.crop((xx, yy, xx + logo.width, yy + logo.height)), logo), yy, xx)
                    for yy in range(max(0, 2 * y - 3), min(image.height - logo.height, 2 * y + 3) + 1)
                    for xx in range(max(0, 2 * x - 3), min(image.width - logo.width, 2 * x + 3) + 1)), default=None)
        if best and best[0] < limit:
            found.append((best[0], best[2], best[1]))
    keep = []
    for d, x, y in sorted(found, key=lambda f: (f[0], f[2], f[1])):
        if all(abs(x - kx) >= logo.width or abs(y - ky) >= logo.height for _, kx, ky in keep):
            keep.append((d, x, y))
    return keep


def find_boards(image, logo, template_pitch, template_width):
    """`(pitch, [(match, x, y)])`: the scale and the logo centres, in the picture's pixels, in reading order. The pitch
    is None for a picture too small to read; the list is empty with no match. The scale is the width over the template
    picture's width, refined by `STEPS`: the step with the least mean of its best matches, as many as the step with the
    most has (a missing one counts `MATCH`)."""
    from PIL import Image
    guess = image.width / template_width
    if guess * STEPS[-1] * template_pitch < MIN_PITCH:
        return None, []
    tries = []
    for step in STEPS:
        s = guess * step
        size = (round(image.width / s), round(image.height / s))
        scaled = image.resize(size, Image.LANCZOS)
        fx, fy = image.width / size[0], image.height / size[1]
        tries.append((s, [(d, (x + logo.width / 2) * fx, (y + logo.height / 2) * fy)
                          for d, x, y in find_logo(scaled, logo)]))
    most = max(len(f) for _, f in tries)
    if not most:
        return (None if guess * template_pitch < MIN_PITCH else guess * template_pitch), []
    s, found = min(tries, key=lambda t: (sum(d for d, _, _ in t[1]) + MATCH * (most - len(t[1])), abs(t[0] - guess)))
    pitch = s * template_pitch
    if pitch < MIN_PITCH:
        return None, []
    rows = []
    for board in sorted(found, key=lambda f: f[2]):
        if rows and board[2] - rows[-1][0][2] < pitch / 2:
            rows[-1].append(board)
        else:
            rows.append([board])
    return pitch, [b for row in rows for b in sorted(row, key=lambda f: f[1])]


def cut_cells(image, pitch, logos, squares):
    """Per logo centre, `{square or "artifact": patch bytes or "empty"}`, or None for a board with a cell outside the
    picture. A patch is `SIDE` x `SIDE` RGB at `PITCH`."""
    from PIL import Image, ImageStat
    offsets, artifact = lattice(squares)
    f = PITCH / pitch
    big = image.resize((round(image.width * f), round(image.height * f)), Image.LANCZOS)
    out = []
    for x, y in logos:
        cells = {}
        for name, (dx, dy) in [*offsets.items(), ("artifact", artifact)]:
            left = round(x * f + dx * PITCH) - SIDE // 2
            top = round(y * f + dy * PITCH) - SIDE // 2
            if left < 0 or top < 0 or left + SIDE > big.width or top + SIDE > big.height:
                cells = None
                break
            patch = big.crop((left, top, left + SIDE, top + SIDE))
            flat = ImageStat.Stat(patch.crop((MARGIN, MARGIN, SIDE - MARGIN, SIDE - MARGIN)).convert("L")).stddev[0] < BLANK
            cells[name] = "empty" if flat else patch.tobytes()
        out.append(cells)
    return out


def read_picture(path, logo_size, logo_bytes, template_pitch, template_width, squares):
    """One picture, for a worker process: {"status": "read" | "too small" | "no board", "pitch", "cut_off", "boards":
    [{"logo", "match", "cells"}]}. ValueError, by name, for a file that is not a picture."""
    from PIL import Image
    try:
        with Image.open(path) as opened:
            image = opened.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValueError(f"{path}: not a picture") from None
    logo = Image.frombytes("RGB", logo_size, logo_bytes)
    pitch, found = find_boards(image, logo, template_pitch, template_width)
    out = {"status": "too small" if pitch is None else "no board", "pitch": pitch, "cut_off": 0, "boards": []}
    if found:
        cells = cut_cells(image, pitch, [(x, y) for _, x, y in found], squares)
        out["boards"] = [{"logo": [round(x, 1), round(y, 1)], "match": round(d, 1), "cells": c}
                         for (d, x, y), c in zip(found, cells) if c is not None]
        out["cut_off"] = sum(c is None for c in cells)
        if out["boards"]:
            out["status"] = "read"
    return out


def patch_image(data):
    from PIL import Image
    return Image.frombytes("RGB", (SIDE, SIDE), data)


def patch_id(data):
    return hashlib.sha1(data).hexdigest()[:10]


class Groups:
    """Equal portraits of one kind. A patch joins the group whose first patch is nearest, least over shifts of one pixel,
    when that difference is under `join`; otherwise it starts a group. A group made later can be nearer still, so
    `settle` then puts every patch with the nearest of all first patches: a scan that loads the first patches again
    (`--library`) gives the same result."""

    def __init__(self, join=JOIN):
        self.join = join
        self.windows = {}        # id: the nine CORE windows of the first patch
        self.first = {}          # id: the first patch's bytes
        self.members = {}        # id: the patches of this scan, in order

    def known(self, data, gid=None):
        gid = gid or patch_id(data)
        image = patch_image(data)
        self.first[gid] = data
        self.windows[gid] = [image.crop((i, j, i + CORE, j + CORE)) for j in range(3) for i in range(3)]
        return gid

    def distance(self, data, gid):
        core = patch_image(data).crop((1, 1, 1 + CORE, 1 + CORE))
        return min(difference(core, w) for w in self.windows[gid])

    def nearest(self, data):
        """`(difference, id)` of the nearest group, or None with no group."""
        core = patch_image(data).crop((1, 1, 1 + CORE, 1 + CORE))
        return min(((min(difference(core, w) for w in ws), gid) for gid, ws in self.windows.items()), default=None)

    def add(self, data):
        best = self.nearest(data)
        if not (best and best[0] < self.join):
            self.known(data)

    def settle(self, patches):
        """The group id of each of `patches` (all of them given to `add` before), in order; fills `members`."""
        ids = [self.nearest(data)[1] for data in patches]
        self.members = {}
        for gid in self.first:
            got = [data for data, g in zip(patches, ids) if g == gid]
            if got:
                self.members[gid] = got
        return ids


# ---- the labels of the groups (OPT-53 step 12); the format is in tools/examples.py ------------------------------

STATES = ("empty", "dim", "unknown", "mixed")
TEAM = 5


def parse_labels(doc, units, sub_of, artifacts):
    """{group id: ("unit", id, hero id or None) | ("artifact", id) | ("state", s)} from a labels document. `units` is
    the set of known unit ids, `sub_of` {second unit id: its hero}, `artifacts` the known artifact ids. ValueError names
    what is wrong."""
    if not isinstance(doc, dict) or set(doc) != {"version", "labels"} or doc["version"] != 1 \
            or not isinstance(doc["labels"], dict):
        raise ValueError('not {"version": 1, "labels": {group: label}}')
    out = {}
    for gid, label in doc["labels"].items():
        if not isinstance(label, dict):
            raise ValueError(f"group {gid}: the label is not an object")
        extra = sorted(set(label) - {"unit", "of", "artifact", "state"})
        if extra:
            raise ValueError(f"group {gid}: unknown key {extra[0]!r}")
        keys = set(label)
        if keys == {"state"} and label["state"] in STATES:
            out[gid] = ("state", label["state"])
        elif keys == {"artifact"} and type(label["artifact"]) is int:
            if label["artifact"] not in artifacts:
                raise ValueError(f"group {gid}: unknown artifact {label['artifact']}")
            out[gid] = ("artifact", label["artifact"])
        elif keys in ({"unit"}, {"unit", "of"}) and all(type(v) is int for v in label.values()):
            uid = label["unit"]
            if uid not in units:
                raise ValueError(f"group {gid}: unknown unit {uid}")
            if "of" in label and label["of"] != sub_of.get(uid):
                raise ValueError(f"group {gid}: unit {uid} is not a second unit of {label['of']}")
            out[gid] = ("unit", uid, sub_of.get(uid))
        else:
            raise ValueError(f'group {gid}: a label is {{"unit"}}, {{"unit", "of"}}, {{"artifact"}} or '
                             f'{{"state": {"|".join(STATES)}}}')
    return out


def decide(groups, first, second, ruling):
    """`({group: label}, {groups the two readings agree on})` for the scan's `groups` ({id: {"kind"}}): the readings'
    label when they agree, else the ruling's, else unknown. ValueError for a group a reading has no label for, and for
    a label of the wrong kind."""
    out, agreed = {}, set()
    for gid in sorted(groups):
        for which, reading in (("--labels", first), ("--second", second)):
            if gid not in reading:
                raise ValueError(f"{which} has no label for group {gid}")
        for reading in (first, second, ruling):
            kind = reading.get(gid, ("state",))[0]
            if kind != "state" and (kind == "artifact") != (groups[gid]["kind"] == "artifact"):
                raise ValueError(f"group {gid}: a {groups[gid]['kind']} group cannot take the label {kind!r}")
        if first[gid] == second[gid]:
            out[gid] = first[gid]
            agreed.add(gid)
        else:
            out[gid] = ruling.get(gid, ("state", "unknown"))
    return out, agreed


def read_board(board, labels):
    """`(units, artifact id, None)` for a board of `scan.json`, or `(None, None, reason)`. `units` is the row's
    [[kind, id, square, superior]] in square order; greyed and empty cells are left out."""
    units, artifact = [], 0
    for square, gid in sorted(board["squares"].items(), key=lambda kv: int(kv[0])):
        label = ("state", "empty") if gid == "empty" else labels[gid]
        if label[0] == "unit":
            units.append(["hero" if label[2] is None else "sub", label[1], int(square), label[2]])
        elif label[1] in ("unknown", "mixed"):
            return None, None, label[1]
    if board["artifact"] != "empty":
        label = labels[board["artifact"]]
        if label[0] == "artifact":
            artifact = label[1]
        elif label[1] in ("unknown", "mixed"):
            return None, None, label[1]
    ids = [u[1] for u in units]
    if len(set(ids)) != len(ids):
        return None, None, "a unit twice"
    heroes = {u[1] for u in units if u[0] == "hero"}
    if any(u[0] == "sub" and u[3] not in heroes for u in units):
        return None, None, "a second unit without its hero"
    if len(heroes) != TEAM:
        return None, None, f"not {TEAM} heroes"
    return units, artifact, None
