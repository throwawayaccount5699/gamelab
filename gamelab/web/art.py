"""The art map of the stage board (WEB-9 step 2): which portrait file belongs to which id, and how the server finds it.

Why: the stage page draws each unit's portrait as an `<image>` whose `src` is `/art/<kind>/<id>`. No path may come from
a request, so the build stores the config paths in the site cache (meta key `art`, JSON) and the server looks the id up in
that map, then opens the file under the art root (`<main work folder>/art`, game files decoded by the maintainer; never
in the repo). Same rule as WEB-6's `pic_file`. Standard library only: no lupa, no PIL, none of the tools that need them.

Kinds: `unit` (portrait), `faction`, `fairy` (artifact icon), `frame` (quality background), `strip` (quality bottom strip).
The config paths are the client's own (`tools.share_image.art_rows`, `quality_frames`, `fairy_icon`); the file name on disk
is the lower-cased path (READ IN CODE tools/share_image.py; MEASURED in the plan: 975 of 975 unit paths are ASCII).

`python -m gamelab.web.art --count [--dir WORK/web]` prints how many of the cache's ids have a file (read-only).
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

VERSION = 1
KINDS = ("unit", "faction", "fairy", "frame", "strip")
MAX_BYTES = 4 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def clean(path):
    """`path` when it is a safe relative `.png` path, else ""."""
    if not isinstance(path, str) or not path or not path.isascii():
        return ""
    if not path.lower().endswith(".png") or ".." in path or "\\" in path or path.startswith("/"):
        return ""
    return path


def art_meta(units, fairies, frames, level_base):
    """The JSON text for meta key `art`. `units` is `{tid: {"icon", "faction", ...}}` (share_image.art_rows), `fairies`
    `{id: icon}`, `frames` `{quality: (background, strip)}`; every path goes through `clean`."""
    out = {"version": VERSION, "unit": {}, "faction": {}, "fairy": {}, "frame": {}, "strip": {}, "level_base": level_base}
    for tid, row in sorted(units.items()):
        out["unit"][str(tid)] = clean((row or {}).get("icon"))
        out["faction"][str(tid)] = clean((row or {}).get("faction"))
    for fid, icon in sorted(fairies.items()):
        out["fairy"][str(fid)] = clean(icon)
    for q, pair in sorted(frames.items()):
        bg, strip = pair
        out["frame"][str(q)] = clean(bg)
        out["strip"][str(q)] = clean(strip)
    return json.dumps(out, sort_keys=True)


def load(db):
    """The map from meta key `art`, or None when the key is missing, is not JSON, or is another version."""
    row = db.execute("SELECT value FROM meta WHERE key = 'art'").fetchone()
    if not row:
        return None
    try:
        art = json.loads(row[0])
    except (TypeError, ValueError):
        return None
    if not isinstance(art, dict) or art.get("version") != VERSION:
        return None
    return art


def rel(art, kind, ident):
    """The stored relative path for `kind` and `ident`, or None (unknown kind or id, or an empty path)."""
    if not art or kind not in KINDS:
        return None
    table = art.get(kind)
    if not isinstance(table, dict):
        return None
    return clean(table.get(str(ident))) or None


def png_state(root, rel_path):
    """(state, file) of `root/rel_path` lower-cased: `ok` with the file; `missing` when there is no root or nothing is at
    the path; `refused` for anything else the server will not serve: a path that is not a safe relative `.png` path
    (`clean`), a symlink out of the root, a non-file, a file over 4 MiB, one shorter than 24 bytes, or whose first 8 bytes
    are not the PNG signature or bytes 12 to 16 are not `IHDR` (WEB-6's rule, which `server.pic_state` uses too)."""
    if root is None:
        return "missing", None
    if not clean(rel_path):
        return "refused", None
    try:
        base = Path(root).resolve()
        lexical = Path(root) / rel_path.lower()
        if not os.path.lexists(lexical):
            return "missing", None
        target = lexical.resolve()
        target.relative_to(base)
        if not target.is_file() or target.stat().st_size > MAX_BYTES:
            return "refused", None
        with open(target, "rb") as f:
            head = f.read(24)
    except (OSError, ValueError):
        return "refused", None
    if len(head) < 24 or head[:8] != PNG_SIGNATURE or head[12:16] != b"IHDR":
        return "refused", None
    return "ok", target


def png_file(root, rel_path):
    """The file of `png_state` when it is `ok`, else None."""
    return png_state(root, rel_path)[1]


def url(art, root, kind, ident):
    """`/art/<kind>/<id>` when the id has a path and its file passes `png_file`, else None."""
    path = rel(art, kind, ident)
    if path is None or png_file(root, path) is None:
        return None
    return f"/art/{kind}/{int(ident)}"


def of(app, kind, ident):
    """The address of a picture for a page of `app`; None without a map, a path or a file."""
    amap = getattr(app, "art", None)
    return url(amap, getattr(app, "art_root", None), kind, ident) if amap else None


def count(db_path, root):
    """The coverage lines for `--count`, or None when the cache has no `art` key."""
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        art = load(db)
        if art is None:
            return None
        ids, tiles = set(), []
        for (blob,) in db.execute("SELECT json FROM enemies"):
            tiles += [u["tid"] for u in json.loads(blob).get("units", []) if "tid" in u]
        ids = set(tiles)
        heroes = [r[0] for r in db.execute("SELECT id FROM heroes")]
        arts = [r[0] for r in db.execute("SELECT id FROM names WHERE kind = 'artifact'")]
    finally:
        db.close()

    def have(kind, ident):
        return url(art, root, kind, ident) is not None

    frames = list(art["frame"])
    return [
        f"enemy units {sum(have('unit', i) for i in ids)} of {len(ids)} ids, "
        f"{sum(have('unit', i) for i in tiles)} of {len(tiles)} tiles",
        f"heroes {sum(have('unit', i) for i in heroes)} of {len(heroes)}",
        f"artifacts {sum(have('fairy', i) for i in arts)} of {len(arts)}",
        f"frames {sum(have('frame', q) for q in frames)} of {len(frames)}",
    ]


def main(argv=None):
    from gamelab import paths
    from gamelab.web import store
    ap = argparse.ArgumentParser(prog="python -m gamelab.web.art")
    ap.add_argument("--count", action="store_true", help="file coverage of the art map for the cache's ids")
    ap.add_argument("--dir", help="site folder (default: web/ beside the history store)")
    args = ap.parse_args(argv)
    if not args.count:
        ap.error("nothing to do: give --count")
    file = store.site_dir(args.dir) / "site.db"
    if not file.is_file():
        print(f"no site cache at {file}")
        return 1
    lines = count(file, paths.work_dir("art"))
    if lines is None:
        print("not built")
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
