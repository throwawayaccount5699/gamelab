"""Example teams for the Dream Realm climb (OPT-53 steps 9, 11 and 12). Rows and reader: `gamelab/learn/examples.py`;
the picture reading and the label rules: `gamelab/learn/pictures.py`.
Everything read from a picture is game data and stays outside the repository.

    .venv/bin/python -m tools.examples check FILE
    .venv/bin/python -m tools.examples template PICTURE --at X,Y --pitch P --out PNG
    .venv/bin/python -m tools.examples scan PICTURE... --template PNG --out DIR [--squares JSON] [--library DIR]
        [--join T] [--jobs N]
    .venv/bin/python -m tools.examples reference --out DIR
    .venv/bin/python -m tools.examples apply SCAN --labels A --second B [--resolved R] --out FILE [--pictures DIR]
    .venv/bin/python -m tools.examples stats FILE [--boards PICTURE]

`check` prints `rows: N valid` (exit 0) or the first error with its line (exit 1). `template` cuts the logo patch around
`--at` and writes `<PNG>.json` beside it with the pitch and the picture's width. `scan` writes `scan.json`, the group
sheets `groups-<n>.png` and one `overlay-<picture>.png` per picture with boards into `--out`; `--squares` is a file
{square: [x, y]} (default: the site cache's). A picture is named in `scan.json` by its last three path parts
(`<boss>/<phase>/<file>`). Pictures are read in up to four processes and grouped in one, in path order, so the output
does not depend on the number of processes or the order of the arguments.

Labelling. `reference` writes `reference-heroes-<n>.png` (every unit, with its id and name) and
`reference-artifacts-<n>.png`. The group sheets of `scan` show portraits in another art style: name each group after the
character, hair and colours. A labels file gives every group of the sheets one label:

    {"version": 1, "labels": {"<group id>": <label>, ...}}

    {"unit": 12}             a hero, by the id on the reference sheets
    {"unit": 34, "of": 12}   a second unit and its hero ("of" may be left out: the game's data says whose it is)
    {"artifact": 56}         an artifact (the groups marked `art` on the sheets take this or a state)
    {"state": "dim"}         a greyed portrait. A greyed group is `dim` even when it holds several heroes.
    {"state": "mixed"}       a full-colour group that holds more than one character
    {"state": "empty"}       no portrait
    {"state": "unknown"}     cannot be named

`apply` takes two independent readings: a group they differ on takes the label of `--resolved` when it names it, else
`unknown`. A label for a group the scan does not use is counted and ignored; a group with no label is refused. It writes
the rows to `--out`, and beside it `doubtful.json` and an enlarged crop of each board not read. `stats` prints counts;
`--boards` prints one picture's boards with names, on the terminal only. All need the site cache (`--site`).

Exit: 0 done, 1 `apply` met a boss folder with no Dream Realm unit, 2 a bad option or file.
"""
import argparse
import collections
import contextlib
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from gamelab import paths
from gamelab.learn import examples, pictures

PER_SHEET = 20
SHOWN = 6


NO_SITE = "no site cache with what is needed: build it with python -m tools.web build"


@contextlib.contextmanager
def read_only(path):
    """The sqlite file, read-only."""
    import sqlite3
    from urllib.parse import quote
    con = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=60)
    try:
        yield con
    finally:
        con.close()


def site_query(folder, query):
    """`query(connection)` on the site cache of `folder` (default: the main work folder's)."""
    import sqlite3
    from gamelab.web import store
    db = store.site_dir(folder) / "site.db"
    if not db.is_file():
        raise ValueError(NO_SITE)
    try:
        with read_only(db) as con:
            return query(con)
    except (sqlite3.DatabaseError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError(NO_SITE) from None


def site_squares():
    """The `squares` meta key of the site cache."""
    return site_query(None, lambda con: json.loads(dict(con.execute("SELECT key, value FROM meta"))["squares"]))


def read_site(folder):
    """What the label commands read from the site cache: `units` {id: English name} (the heroes and their second units),
    `sub_of` {second unit: hero}, `artifacts` {id: name}, `art` (the art map), `realm` {BossID: {"name", "unit"}} and
    `squares`."""
    def query(con):
        meta = dict(con.execute("SELECT key, value FROM meta"))
        units, sub_of = {}, {}
        for hid, doc in con.execute("SELECT id, json FROM heroes ORDER BY id"):
            row = json.loads(doc)
            name = (row.get("name") or {}).get("en") or row.get("codename") or str(hid)
            units[hid] = name
            for sid in row.get("subs") or []:
                sub_of[int(sid)] = hid
                units.setdefault(int(sid), name)
        names = dict(con.execute("SELECT id, name FROM names WHERE kind = 'artifact'"))
        art = json.loads(meta["art"])
        return {"units": units, "sub_of": sub_of, "art": art,
                "artifacts": {int(i): names.get(int(i), "") for i in art["fairy"]},
                "realm": {int(k): v for k, v in json.loads(meta["mode_names"])["realm"].items()},
                "squares": {int(k): v for k, v in json.loads(meta["squares"]).items()}}
    return site_query(folder, query)


def tiles(out, stem, items):
    """Sheets of 40 (5 x 8, 1000 x 1920 px): each item is (caption lines, picture file or None)."""
    from PIL import Image, ImageDraw, ImageFont
    wide, high, per = 200, 240, 40
    for n in range(0, len(items), per):
        page = items[n:n + per]
        sheet = Image.new("RGB", (5 * wide, ((len(page) + 4) // 5) * high), "white")
        draw = ImageDraw.Draw(sheet)
        for k, (lines, file) in enumerate(page):
            x, y = (k % 5) * wide, (k // 5) * high
            if file:
                with Image.open(file) as opened:
                    im = opened.convert("RGBA")
                scale = min(180 / im.width, 186 / im.height)
                im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
                back = Image.new("RGBA", im.size, (90, 90, 100, 255))
                sheet.paste(Image.alpha_composite(back, im).convert("RGB"), (x + (wide - im.width) // 2, y + 2))
            else:
                draw.text((x + wide // 2, y + 90), "no picture", fill="gray", anchor="mm")
            for row, text in enumerate(lines):
                size = 20
                while size > 10 and draw.textlength(text, font=ImageFont.load_default(size=size)) > wide - 6:
                    size -= 1
                draw.text((x + wide // 2, y + 190 + row * 23), text, fill="black",
                          font=ImageFont.load_default(size=size), anchor="ma")
            draw.rectangle((x, y, x + wide - 1, y + high - 1), outline="silver")
        sheet.save(out / f"{stem}-{n // per + 1}.png", "PNG")


def reference(args):
    from gamelab.web import art
    out = paths.ensure_outside_repo(args.out)
    site = read_site(args.site)
    root = Path(args.art) if args.art else paths.work_dir() / "art"

    def icon(kind, ident):
        rel = art.rel(site["art"], kind, ident)
        file = root / rel.lower() if rel else None
        return file if file and file.is_file() else None

    units = []
    for uid, name in sorted(site["units"].items()):
        of = site["sub_of"].get(uid)
        units.append(([f"{uid}" + (f" (second unit of {of})" if of else ""), name], icon("unit", uid)))
    seen, artifacts, bare = set(), [], 0
    for aid, name in sorted(site["artifacts"].items()):
        file = icon("fairy", aid)
        if file is None:
            bare += 1
        elif file not in seen:       # ids that share an icon cannot be told apart: the smallest stands for them
            seen.add(file)
            artifacts.append(([str(aid), name], file))
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("reference-*.png"):
        old.unlink()
    tiles(out, "reference-heroes", units)
    tiles(out, "reference-artifacts", artifacts)
    print(f"units: {len(units)} ({sum(f is None for _, f in units)} with no picture); artifacts: {len(artifacts)} "
          f"pictures ({bare} ids with no picture file)")
    return 0


def no_twice(pairs):
    keys = [k for k, _ in pairs]
    for k in keys:
        if keys.count(k) > 1:
            raise ValueError(f"{k!r} is there twice")
    return dict(pairs)


def read_labels(path, site):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=no_twice)
        return pictures.parse_labels(doc, site["units"], site["sub_of"], site["artifacts"])
    except (OSError, ValueError) as e:
        raise ValueError(f"{Path(path).name}: {e}") from None


def picture_facts(path):
    """(boss, phase, date, file name) of a picture path `<boss>/<phase>/<...>-<YYYY-MM-DD>.<ext>`."""
    parts = path.split("/")
    date = re.search(r"-(\d{4}-\d\d-\d\d)\.[^.]+$", parts[-1])
    if len(parts) != 3 or parts[1] not in examples.PHASES or not date:
        raise ValueError(f"{path}: not <boss>/<phase>/<name>-<YYYY-MM-DD>.<ext>")
    return parts[0], parts[1], date.group(1), parts[2]


def crop_board(image, board, pitch, squares):
    """The board's cells, three times their size."""
    from PIL import Image
    offsets, artifact = pictures.lattice(squares)
    cells = [*offsets.values(), artifact, (0, 0)]
    x, y = board["logo"]
    box = (max(0, round(x + (min(c[0] for c in cells) - 0.7) * pitch)),
           max(0, round(y + (min(c[1] for c in cells) - 0.7) * pitch)),
           min(image.width, round(x + (max(c[0] for c in cells) + 0.7) * pitch)),
           min(image.height, round(y + (max(c[1] for c in cells) + 0.7) * pitch)))
    part = image.crop(box)
    return part.resize((part.width * 3, part.height * 3), Image.LANCZOS)


def apply(args):
    from PIL import Image
    out = paths.ensure_outside_repo(args.out)
    site = read_site(args.site)
    scan_file = Path(args.scan) / "scan.json" if Path(args.scan).is_dir() else Path(args.scan)
    try:
        doc = json.loads(scan_file.read_text(encoding="utf-8"))
        groups, pics = doc["groups"], doc["pictures"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError(f"{scan_file.name}: not a scan ({type(e).__name__})") from None
    facts = [picture_facts(p["path"]) for p in pics]
    first, second = read_labels(args.labels, site), read_labels(args.second, site)
    ruling = read_labels(args.resolved, site) if args.resolved else {}
    labels, agreed = pictures.decide(groups, first, second, ruling)

    rows, doubtful, crops = [], [], []
    folder = Path(args.pictures) if args.pictures else paths.work_dir() / "top-lineups" / "Dream Realm"
    for pic, (boss, phase, date, name) in zip(pics, facts):
        units = sorted({v["unit"] for v in site["realm"].values() if v["name"] == boss})
        for k, board in enumerate(pic["boards"], 1):
            team, artifact, reason = pictures.read_board(board, labels)
            if not units:
                reason = "unknown boss"
            if reason is None:
                rows.append({"mode": "dream-realm", "boss": boss, "boss_units": units, "phase": phase, "date": date,
                             "picture": name, "board": k, "units": team, "artifact": artifact, "whose": "other"})
                continue
            crop = f"doubtful-{Path(name).stem}-{k}.png"
            doubtful.append({"picture": pic["path"], "board": k, "reason": reason, "crop": crop})
            file = folder / pic["path"]
            try:
                with Image.open(file) as opened:
                    image = opened.convert("RGB")
            except (OSError, ValueError):
                raise ValueError(f"{file}: the picture cannot be found or read (--pictures)") from None
            crops.append((crop, crop_board(image, board, pic["pitch"], site["squares"])))

    examples.write(out, rows)
    for old in out.parent.glob("doubtful-*.png"):
        old.unlink()
    for name, image in crops:
        image.save(out.parent / name, "PNG")
    with open(out.parent / "doubtful.json", "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doubtful, indent=1, sort_keys=True) + "\n")

    reasons = collections.Counter(d["reason"] for d in doubtful)
    used = collections.Counter(g for p in pics for b in p["boards"] for g in b["squares"].values() if g != "empty")
    heroes = [g for g in groups if groups[g]["kind"] == "square"]
    print(f"pictures read: {doc['counts']['read']} of {doc['counts']['pictures']}")
    print(f"boards: {len(rows)} read, {len(doubtful)} doubtful"
          + (f" ({', '.join(f'{r}: {n}' for r, n in sorted(reasons.items()))})" if reasons else ""))
    print(f"clusters: two readings agree {len(agreed)} of {len(groups)}")
    print(f"portraits: two readings agree {sum(g in agreed for g in heroes)} of {len(heroes)}")
    print(f"squares: two readings agree {sum(n for g, n in used.items() if g in agreed)} of {sum(used.values())}")
    print(f"labels not used by this scan: {len({*first, *second, *ruling} - set(groups))}")
    if set(ruling) & agreed:
        print(f"rulings on groups the two readings agree on, not used: {len(set(ruling) & agreed)}")
    return 1 if reasons["unknown boss"] else 0


def shared_teams(history_dir, realm):
    """{boss unit: [{hero: square}]} from the stored shared Dream Realm lineups; {} with no store or no such table."""
    import sqlite3
    from tools import history, modes
    db = (Path(history_dir) if history_dir else history.history_dir(cli=True)) / "battles.db"
    out = collections.defaultdict(list)
    if not db.is_file():
        return out
    try:
        with read_only(db) as con:
            got = con.execute("SELECT grp, units FROM share_lineups WHERE type = ?",
                              (modes.FETCH_SHARES["dream-realm"],)).fetchall()
    except sqlite3.OperationalError:
        return out
    for grp, units in got:
        if grp in realm:
            out[realm[grp]["unit"]].append({u[1]: u[2] for _, us in json.loads(units) for u in us if u[0] == "hero"})
    return out


def table_units(history_dir, realm):
    """The boss units with a complete stored damage table (`tools.learn`)."""
    import sqlite3
    from tools import history, learn
    db = (Path(history_dir) if history_dir else history.history_dir(cli=True)) / "battles.db"
    if not db.is_file():
        return set()
    try:
        with read_only(db) as con:
            tables, _ = learn.read_damage_tables(con)
    except sqlite3.OperationalError:
        return set()
    return {realm[int(t["stage"])]["unit"] for t in tables if t["complete"] and int(t["stage"]) in realm}


def stats(args):
    rows = examples.read(args.file)
    site = read_site(args.site)
    if args.boards:
        want = Path(args.boards).name
        for r in sorted((r for r in rows if r["picture"] == want), key=lambda r: r["board"]):
            names = [f"{site['units'].get(u[1], u[1])}{' (second unit)' if u[0] == 'sub' else ''} @{u[2]}"
                     for u in r["units"]]
            art = site["artifacts"].get(r["artifact"], r["artifact"]) if r["artifact"] else "none"
            print(f"board {r['board']}: {', '.join(names)}; artifact: {art}")
        return 0
    bosses = collections.defaultdict(list)
    for r in rows:
        bosses[r["boss"]].append(r)
    for boss, got in sorted(bosses.items()):
        heroes = {u[1] for r in got for u in r["units"] if u[0] == "hero"}
        print(f"{boss}: pictures {len({r['picture'] for r in got})}, boards {len(got)}, distinct heroes {len(heroes)}")
    covered = {u for r in rows for u in r["boss_units"]}
    tables = table_units(args.history_dir, site["realm"])
    print(f"bosses with a stored table: {len(tables & covered)} of {len(tables)}")
    shares = shared_teams(args.history_dir, site["realm"])
    same = squares = of = 0
    for r in rows:
        stored = [t for u in r["boss_units"] for t in shares.get(u, [])]
        if not stored:
            continue
        of += 1
        mine = {u[1]: u[2] for u in r["units"] if u[0] == "hero"}
        same += any(set(t) == set(mine) for t in stored)
        squares += any(t == mine for t in stored)
    print(f"boards whose heroes equal a stored shared lineup of the same boss: {same} of {of} (squares equal: {squares})")
    return 0


def read_squares(path):
    try:
        squares = site_squares() if path is None else json.loads(Path(path).read_text(encoding="utf-8"))
        squares = {int(q): (int(x), int(y)) for q, (x, y) in squares.items()}
    except (OSError, TypeError, AttributeError) as e:
        raise ValueError(f"the squares cannot be read ({type(e).__name__})") from None
    if not squares:
        raise ValueError("the squares are empty")
    return squares


def template(args):
    from PIL import Image
    out = paths.ensure_outside_repo(args.out)
    try:
        x, y = (float(v) for v in args.at.split(","))
    except ValueError:
        raise ValueError("--at is X,Y") from None
    if not args.pitch > 0:
        raise ValueError("--pitch is above 0")
    with Image.open(args.picture) as opened:
        image = opened.convert("RGB")
    logo = pictures.cut_logo(image, (x, y), args.pitch)
    out.parent.mkdir(parents=True, exist_ok=True)
    logo.save(out, "PNG")
    side = {"pitch": args.pitch, "width": image.width}
    with open(f"{out}.json", "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(side, sort_keys=True) + "\n")
    print(f"template: {logo.width} x {logo.height}, pitch {args.pitch:g}, picture width {image.width}")
    return 0


def read_template(path):
    from PIL import Image
    try:
        with Image.open(path) as opened:
            logo = opened.convert("RGB")
        side = json.loads(Path(f"{path}.json").read_text(encoding="utf-8"))
        return logo, float(side["pitch"]), int(side["width"])
    except (OSError, KeyError, TypeError) as e:
        raise ValueError(f"{Path(path).name}: not a template with its side file ({type(e).__name__})") from None


def scan(args):
    out = paths.ensure_outside_repo(args.out)
    library = paths.ensure_outside_repo(args.library) if args.library else None
    logo, pitch, width = read_template(args.template)
    squares = read_squares(args.squares)
    named = {}
    for p in args.pictures:
        full = Path(p).resolve()
        name = "/".join(full.parts[-3:])
        if named.setdefault(name, full) != full:
            raise ValueError(f"two pictures are named {name}")
    stems = [full.stem for full in named.values()]
    if len(set(stems)) != len(stems):
        raise ValueError("two pictures share a file name")
    names = sorted(named)
    work = [(str(named[n]), logo.size, logo.tobytes(), pitch, width, squares) for n in names]
    jobs = max(1, min(args.jobs, 4, len(work)))
    if jobs == 1:
        read = [pictures.read_picture(*w) for w in work]
    else:
        with ProcessPoolExecutor(jobs) as pool:
            read = list(pool.map(pictures.read_picture, *zip(*work)))

    groups = {"square": pictures.Groups(args.join), "artifact": pictures.Groups(args.join)}
    if library and library.is_dir():
        from PIL import Image
        for kind, g in groups.items():
            for f in sorted(library.glob(f"{kind}-*.png")):
                with Image.open(f) as im:
                    if im.size != (pictures.SIDE, pictures.SIDE):
                        raise ValueError(f"{f.name}: not a library patch")
                    g.known(im.convert("RGB").tobytes(), f.stem.split("-", 1)[1])
    boards = [b for pic in read for b in pic["boards"]]
    patches = {"square": [], "artifact": []}
    for board in boards:
        for name, c in board["cells"].items():
            if c != "empty":
                kind = "artifact" if name == "artifact" else "square"
                patches[kind].append(c)
                groups[kind].add(c)
    ids = {kind: iter(g.settle(patches[kind])) for kind, g in groups.items()}
    for board in boards:
        got = {name: c if c == "empty" else next(ids["artifact" if name == "artifact" else "square"])
               for name, c in board.pop("cells").items()}
        board["artifact"] = got.pop("artifact")
        board["squares"] = {str(q): v for q, v in got.items()}

    out.mkdir(parents=True, exist_ok=True)
    for old in (*out.glob("groups-*.png"), *out.glob("overlay-*.png")):
        old.unlink()
    if library:
        library.mkdir(parents=True, exist_ok=True)
        for kind, g in groups.items():
            for gid in g.members:
                if not (library / f"{kind}-{gid}.png").is_file():
                    pictures.patch_image(g.first[gid]).save(library / f"{kind}-{gid}.png", "PNG")
    counts = {"pictures": len(read), "cut_off": sum(p["cut_off"] for p in read),
              **{s.replace(" ", "_"): sum(p["status"] == s for p in read) for s in ("read", "too small", "no board")}}
    doc = {"version": 1, "counts": counts,
           "pictures": [{"path": n, **p, "pitch": None if p["pitch"] is None else round(p["pitch"], 2)}
                        for n, p in zip(names, read)],
           "groups": {gid: {"kind": kind, "size": len(m)} for kind, g in groups.items() for gid, m in g.members.items()}}
    with open(out / "scan.json", "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    sheets(out, groups)
    for n, p in zip(names, read):
        if p["boards"]:
            overlay(out / f"overlay-{named[n].stem}.png", named[n], p, squares)
    print(f"pictures read: {counts['read']} of {counts['pictures']}; too small: {counts['too_small']}; "
          f"no board: {counts['no_board']}; boards cut off by an edge: {counts['cut_off']}")
    print(f"boards: {sum(len(p['boards']) for p in read)}; groups: {len(groups['square'].members)} square, "
          f"{len(groups['artifact'].members)} artifact")
    return 0


def sheets(out, groups):
    """`groups-<n>.png`: per group its id and up to six patches, four times their size: the first, the last, and those
    farthest from the first."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=28)
    rows = []
    for kind, g in groups.items():
        for gid, members in g.members.items():
            far = sorted(range(1, len(members) - 1), key=lambda i: (-g.distance(members[i], gid), i))
            shown = [0] + ([len(members) - 1] if len(members) > 1 else []) + far
            rows.append((f"{gid} {'art ' if kind == 'artifact' else ''}x{len(members)}",
                         [members[i] for i in shown[:SHOWN]]))
    big, left = pictures.SIDE * 4, 340
    for n in range(0, len(rows), PER_SHEET):
        page = rows[n:n + PER_SHEET]
        sheet = Image.new("RGB", (left + SHOWN * (big + 4), len(page) * (big + 6)), "white")
        draw = ImageDraw.Draw(sheet)
        for r, (label, patches) in enumerate(page):
            draw.text((8, r * (big + 6) + big // 2 - 16), label, fill="black", font=font)
            for k, data in enumerate(patches):
                sheet.paste(pictures.patch_image(data).resize((big, big), Image.LANCZOS),
                            (left + k * (big + 4), r * (big + 6)))
        sheet.save(out / f"groups-{n // PER_SHEET + 1}.png", "PNG")


def overlay(path, picture, read, squares):
    """The picture with each board's cells outlined and numbered (square ids; the board's number on its logo)."""
    from PIL import Image, ImageDraw, ImageFont
    with Image.open(picture) as opened:
        image = opened.convert("RGB")
    draw = ImageDraw.Draw(image)
    offsets, artifact = pictures.lattice(squares)
    pitch = read["pitch"]
    half = pictures.CORE / 2 / pictures.PITCH * pitch
    small, large = ImageFont.load_default(size=11), ImageFont.load_default(size=22)
    for k, board in enumerate(read["boards"], 1):
        x, y = board["logo"]
        draw.text((x, y), str(k), fill="yellow", font=large, anchor="mm", stroke_width=2, stroke_fill="black")
        for name, (dx, dy) in [*offsets.items(), ("A", artifact)]:
            cx, cy = x + dx * pitch, y + dy * pitch
            empty = (board["artifact"] if name == "A" else board["squares"][str(name)]) == "empty"
            draw.rectangle((cx - half, cy - half, cx + half, cy + half), outline="gray" if empty else "lime")
            draw.text((cx - half + 1, cy - half), str(name), fill="white", font=small, stroke_width=1,
                      stroke_fill="black")
    image.save(path, "PNG")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.examples", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check a file of example rows").add_argument("file")
    t = sub.add_parser("template", help="cut the logo patch")
    t.add_argument("picture")
    t.add_argument("--at", required=True, help="the logo's centre, X,Y")
    t.add_argument("--pitch", type=float, required=True, help="the hex pitch in pixels")
    t.add_argument("--out", required=True)
    s = sub.add_parser("scan", help="find the boards and group their portraits")
    s.add_argument("pictures", nargs="+")
    s.add_argument("--template", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--squares", help="a JSON file (default: the site cache)")
    s.add_argument("--library", help="keeps each group's first patch, so its id stays")
    s.add_argument("--join", type=float, default=pictures.JOIN)
    s.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    r = sub.add_parser("reference", help="sheets of the game's portraits and artifact icons")
    r.add_argument("--out", required=True)
    r.add_argument("--art", help="the folder of the game's icons (default: the work folder's art)")
    a = sub.add_parser("apply", help="turn a scan and two labellings into example rows")
    a.add_argument("scan", help="the folder `scan` wrote, or its scan.json")
    a.add_argument("--labels", required=True)
    a.add_argument("--second", required=True)
    a.add_argument("--resolved")
    a.add_argument("--out", required=True)
    a.add_argument("--pictures", help="the collection's folder (default: the work folder's)")
    c = sub.add_parser("stats", help="counts over a file of rows")
    c.add_argument("file")
    c.add_argument("--boards", help="print one picture's boards with names")
    c.add_argument("--history-dir")
    for command in (r, a, c):
        command.add_argument("--site", help="the site cache's folder")
    args = ap.parse_args(argv)
    if args.command != "check":
        commands = {"template": template, "scan": scan, "reference": reference, "apply": apply, "stats": stats}
        try:
            return commands[args.command](args)
        except (ValueError, OSError, paths.InsideRepoError) as e:
            print(f"examples: {e}", file=sys.stderr)
            return 2
    try:
        rows = examples.read(args.file)
    except ValueError as e:
        print(f"examples: {e}", file=sys.stderr)
        return 1
    print(f"rows: {len(rows)} valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
