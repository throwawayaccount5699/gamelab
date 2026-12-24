"""Decode the client's UI art into PNGs under WORK/art/, for tools.share_image (OPT-14).

    python -m tools.hero_art icons  <folder pulled from the device's data/ui/icon/> [...]
    python -m tools.hero_art sprites <.lpak or .bundle> [...] [--match REGEX]
    python -m tools.hero_art frames [--apk PATH]

Why: the formation card draws what the game's hero icon draws (`ed.HeroIcon`, prefab `pbui_common_hero_icon`,
READ IN CODE, game_common1): the portrait `Unit.IconSquare` (`HeroData:GetIcon`; a skin's `SkinHeroListIcon` when
the hero wears one), the faction `UnitTag.Icon` by `Unit.HeroTagID` (`GetTagIcon`), the class `Job.Icon` by
`Unit.UnitJob` (`GetJobIcon`), and the quality frame (`ed.HeroIconConfig.QualityBg` / `QualityIcon`, indexed by
quality). The artifact's icon is `Fairy.Icon`. Those config paths have two homes:

- `UI/Icon/...` (portraits, artifacts) are downloaded loose files: on the Android device under
  `/data/data/<package>/files/data/ui/icon/<folder>/<name>.png` (the config path, lower case), pulled with
  `adb pull` (docs/emulator.md). They are not PNGs: "AST", u16 width, u16 height, u8 format, u32 raw size, then an
  LZ4 block of raw ASTC blocks, rows bottom-up. Format 13 is ASTC 6x6 in all 755 hero and fairy files (MEASURED:
  the raw size equals ceil(w/6) * ceil(h/6) * 16 in every one; the block size is chosen from the raw size, so
  another format byte with another block size still decodes). The C# side calls a native loader
  (`IGameRuntime.load_astc_texture`, `CommonUtils.LoadAstcTexture`, Android dump); the layout above is measured, not
  read in that native code.
- `UI/Sprites/<Atlas>/...` (frames, faction and class icons) are sprites packed in a Unity SpriteAtlas inside the
  APK's `.lpak` packs (UnityFS bundles back to back; LD-7). The `Common` atlas is in
  `assets/aa/Android/pre_install_unmanaged_assets_aa_module_GeneralRes.lpak` of `split_UnityDataAssetPack.apk`, in
  two variants (scale 1.00 and 0.75); the larger sprite is kept. Written as `WORK/art/ui/sprites/<atlas>/<name>.png`,
  the atlas name being the sprite's `SpriteAtlas` name (`Common`); a sprite in no atlas goes to `loose/`.

`frames` (OPT-56) reads the hero card's geometry and the tier -> frame sprite table from the prefabs in the asset pack
(`split_UnityDataAssetPack.apk`, or the `.apks` that holds it) and writes `WORK/art/card_frames.json`; see `frames`.
The prefab and child names in that code (`CARD`, `MAXRE`, `TEN`) are identifiers looked up in the pack at run time, not data.

So a config path maps to `WORK/art/<path, lower case>` either way (`art_file`). Everything written stays in the
work folder (game art; AGENTS.md hard rules).
"""
import argparse
import io
import json
import math
import re
import struct
import sys
import warnings
import zipfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ASTC_BLOCKS = ((4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5), (8, 6), (8, 8), (10, 5), (10, 6), (10, 8), (10, 10),
               (12, 10), (12, 12))


def ast_header(data):
    """(width, height, format, raw size, payload offset) of an "AST" file; ValueError if it is not one."""
    if data[:3] != b"AST" or len(data) < 12:
        raise ValueError("not an AST texture")
    w, h, fmt, raw = struct.unpack_from("<HHBI", data, 3)
    if not (w and h and raw):
        raise ValueError(f"empty AST texture ({w}x{h}, {raw} bytes)")
    return w, h, fmt, raw, 12


def astc_block(w, h, raw):
    """The ASTC block size whose block count for a w x h image is raw / 16 bytes (the smallest such block)."""
    for bx, by in ASTC_BLOCKS:
        if math.ceil(w / bx) * math.ceil(h / by) * 16 == raw:
            return bx, by
    raise ValueError(f"no ASTC block size gives {raw} bytes for {w}x{h}")


def decode_ast(data):
    """An "AST" file's bytes -> PIL RGBA image."""
    import lz4.block
    import texture2ddecoder
    from PIL import Image
    w, h, _fmt, raw, off = ast_header(data)
    bx, by = astc_block(w, h, raw)
    try:
        blocks = lz4.block.decompress(data[off:], uncompressed_size=raw)
    except lz4.block.LZ4BlockError as e:
        raise ValueError(f"bad LZ4 block: {e}") from e
    if len(blocks) != raw:  # the decoder would read past a short buffer
        raise ValueError(f"LZ4 block gave {len(blocks)} bytes, the header says {raw}")
    px = texture2ddecoder.decode_astc(blocks, w, h, bx, by)
    return Image.frombytes("RGBA", (w, h), px, "raw", "BGRA").transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def art_file(config_path, art=None):
    """WORK/art/<config path in lower case> (both homes use it); None for an empty path."""
    if not config_path:
        return None
    if art is None:
        from gamelab.paths import work_dir
        art = work_dir("art")
    return Path(art) / config_path.lower()


def icon_rel(folder, f):
    """The parts of file `f` below `ui/icon/`, lower case: below `folder` when it is the `icon` folder itself,
    else `folder` is taken as one of its sub-folders (a pulled `hero/`)."""
    folder, f = Path(folder), Path(f)
    rel = f.relative_to(folder).parts
    if folder.name.lower() == "icon":
        return tuple(p.lower() for p in rel)
    return tuple(p.lower() for p in (folder.name, *rel))


def icons(folders, art):
    """Decode every AST file under each folder (a pulled `ui/icon/` or one of its sub-folders) to art/ui/icon/..."""
    done = bad = 0
    for folder in map(Path, folders):
        for f in sorted(folder.rglob("*.png")):
            out = Path(art, "ui", "icon", *icon_rel(folder, f))
            try:
                img = decode_ast(f.read_bytes())
            except (ValueError, RuntimeError) as e:
                print(f"skip {f}: {e}", file=sys.stderr)
                bad += 1
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            img.save(out)
            done += 1
    return done, bad


def sprites(files, art, match=None):
    """Export the atlas sprites of each .lpak/.bundle to art/ui/sprites/<atlas>/<name>.png, the larger variant kept."""
    import warnings
    import UnityPy
    from UnityPy import config
    config.FALLBACK_UNITY_VERSION = "2022.3.0f1"  # the bundles carry a blanked "5.x.x" version (LD-7)
    warnings.simplefilter("ignore")
    want = re.compile(match) if match else None
    best = {}  # out path -> pixel count written
    for f in map(Path, files):
        data = f.read_bytes()
        offs = [m.start() for m in re.finditer(b"UnityFS\x00", data)] + [len(data)]
        for a, b in zip(offs, offs[1:]):
            try:
                objs = UnityPy.load(data[a:b]).objects
            except Exception as e:  # noqa: BLE001 - one unreadable bundle must not stop the pack
                print(f"skip bundle at {f.name}+{a}: {e}", file=sys.stderr)
                continue
            for o in objs:
                if o.type.name != "Sprite":
                    continue
                s = o.read()
                if want and not want.search(s.m_Name):
                    continue
                try:
                    sa = s.m_SpriteAtlas
                    atlas = sa.read().m_Name if sa is not None and sa.m_PathID else "loose"
                    img = s.image
                except Exception as e:  # noqa: BLE001
                    print(f"skip sprite {s.m_Name}: {e}", file=sys.stderr)
                    continue
                out = Path(art, "ui", "sprites", atlas.lower(), s.m_Name.lower() + ".png")
                if best.get(out, 0) >= img.width * img.height:
                    continue
                best[out] = img.width * img.height
                out.parent.mkdir(parents=True, exist_ok=True)
                img.save(out)
    return len(best)


# ---- frames (OPT-56 step 4)

PACK = "split_UnityDataAssetPack.apk"
CARD = "pbui_common_hero_icon"
MAXRE = re.compile(r"^pbui_hero_icon_component_quality_max([1-7])_gray$")
# The ten children of the card whose rectangles the share picture needs.
TEN = ["bg_shadow", "bg_quality_hero", "herohead_group", "img_herohead", "bg_herohead_quality",
       "bg_quality_toptip", "bg_quality_toptip_b", "bg_quality_front", "spui_hero_faction_human", "text_level_num"]


class FramesError(ValueError):
    """A rule of `frames` broke: the command prints the message and exits 1, nothing is written."""


def quality_key(k):
    """Frame table key of component prefab max<k>: k + 11 for 1..6, `wing` for 7 (READ IN CODE hu_game_common1.lua
    374076-374580: quality 12 -> max1 ... 17 -> max6, glory wing -> max7)."""
    if not 1 <= k <= 7:
        raise FramesError(f"no quality for max{k}")
    return "wing" if k == 7 else str(k + 11)


def variant_key(inst):
    """The ten children's values without `active` (a scene may switch a child on or off)."""
    d = {c["name"]: c for c in inst["children"]}
    return json.dumps([{k: v for k, v in d[n].items() if k != "active"} for n in TEN], sort_keys=True)


def agree(instances):
    """(instance, [count per variant]): the card prefab occurs only as instances nested in other prefabs and scene
    overrides move a few children, so the variant most instances share is used, and it must be a strict majority
    (a tie, or no majority, raises FramesError)."""
    if not instances:
        raise FramesError(f"prefab {CARD}: not found")
    groups = {}
    for i in instances:
        groups.setdefault(variant_key(i), []).append(i)
    ranked = sorted(groups.values(), key=lambda v: -len(v))  # stable: ties keep first-found order
    if len(ranked[0]) * 2 <= len(instances):
        raise FramesError(f"prefab {CARD}: no majority variant ({[len(v) for v in ranked]} of {len(instances)})")
    return ranked[0][0], [len(v) for v in ranked]


def resolve_sprite(ptr, cab, by_cab, by_pid, label):
    """Name of the Sprite a pointer `(file id, path id)` names: matched on (external CAB name, path id), else on path
    id alone. No name, or two names, raises FramesError."""
    _, pid = ptr
    names = by_cab.get((cab, pid), set()) if cab else set()
    if not names:
        names = by_pid.get(pid, set())
    if not names:
        raise FramesError(f"{label}: sprite pointer {ptr} resolves to no name")
    if len(names) > 1:
        raise FramesError(f"{label}: sprite pointer {ptr} resolves to {len(names)} names {sorted(names)}")
    return next(iter(names))


def resolved_rects(card):
    """Add `rect` [left, bottom, right, top] in card pixels (root 0,0 .. size, y up) to each child; a child's parent
    is found by name, the root's own placement is dropped."""
    size = card["root"]["size"]
    rects = {CARD: (0.0, 0.0, size[0], size[1])}
    for c in card["children"]:
        if c["parent"] is None:
            c["rect"] = [0.0, 0.0, size[0], size[1]]
            continue
        l, b, r, t = rects[c["parent"]]
        pw, ph = r - l, t - b
        amin, amax, p, sz, pv = c["anchor_min"], c["anchor_max"], c["pos"], c["size"], c["pivot"]
        w = (amax[0] - amin[0]) * pw + sz[0]
        h = (amax[1] - amin[1]) * ph + sz[1]
        px = l + (amin[0] + (amax[0] - amin[0]) * pv[0]) * pw + p[0]
        py = b + (amin[1] + (amax[1] - amin[1]) * pv[1]) * ph + p[1]
        x0, y0 = px - pv[0] * w, py - pv[1] * h
        rects.setdefault(c["name"], (x0, y0, x0 + w, y0 + h))
        c["rect"] = [round(x0, 3), round(y0, 3), round(x0 + w, 3), round(y0 + h, 3)]
    return card


def build_frames(found, art):
    """(document, files present) from what the scan found: {"sprites": {(cab, path id): {names}}, "pid": {path id:
    {names}}, "cards": [instance], "max": {k: [{"bg", "ptr", "cab"}]}}. Raises FramesError for a missing prefab, a
    child that is not found exactly once, instances that disagree, or a sprite that resolves to no name or two."""
    card, variants = agree(found["cards"])
    card = resolved_rects(json.loads(json.dumps(card)))
    ten = []
    for n in TEN:
        hits = [c for c in card["children"] if c["name"] == n]
        if len(hits) != 1:
            raise FramesError(f"card child {n}: {len(hits)} found")
        ten.append(hits[0])
    frames, rects = {}, {}
    for k in range(1, 8):
        insts = found["max"].get(k)
        if not insts:
            raise FramesError(f"prefab pbui_hero_icon_component_quality_max{k}_gray: not found")
        names = {resolve_sprite(i["ptr"], i["cab"], found["sprites"], found["pid"], f"max{k}") for i in insts}
        if len(names) != 1 or any(i["bg"] != insts[0]["bg"] for i in insts):
            raise FramesError(f"max{k}: instances disagree ({sorted(names)})")
        frames[quality_key(k)] = next(iter(names))
        rects[quality_key(k)] = insts[0]["bg"]
    files = sum(Path(art, "ui", "sprites", "common", n.lower() + ".png").is_file() for n in frames.values())
    doc = {"card": {"size": card["root"]["size"], "children": ten, "instances": len(found["cards"]),
                    "variants": variants},
           "frames": frames, "frame_bg_rect": rects}
    return doc, files


def _v2(x):
    return [round(x.x, 4), round(x.y, 4)]


def _rect_of(t):
    return {"anchor_min": _v2(t.m_AnchorMin), "anchor_max": _v2(t.m_AnchorMax), "pos": _v2(t.m_AnchoredPosition),
            "size": _v2(t.m_SizeDelta), "pivot": _v2(t.m_Pivot)}


def _transform(go):
    for c in go.m_Component:
        o = c.component.read()
        if o.object_reader.type.name in ("RectTransform", "Transform"):
            return o
    return None


def _sprite_ptr(go):
    for c in go.m_Component:
        o = c.component
        if o.type.name != "MonoBehaviour":
            continue
        tt = o.read_typetree()
        if "m_Sprite" in tt and tt["m_Sprite"].get("m_PathID"):
            return tt["m_Sprite"]["m_FileID"], tt["m_Sprite"]["m_PathID"], o.assetsfile
    return None


def _walk(t, parent, acc):
    g = t.m_GameObject.read()
    acc.append((g.m_Name, parent, g.m_IsActive, _rect_of(t)))
    for c in t.m_Children:
        _walk(c.read(), g.m_Name, acc)


def _cab(o):
    af = getattr(o, "assets_file", None) or getattr(o, "assetsfile", None)
    return af.name if af is not None else None


def _collect(objs, found):
    for o in objs:
        tn = o.type.name
        if tn == "Sprite":
            s = o.read()
            found["sprites"].setdefault((_cab(o), o.path_id), set()).add(s.m_Name)
            found["pid"].setdefault(o.path_id, set()).add(s.m_Name)
        elif tn == "GameObject":
            g = o.read()
            if g.m_Name == CARD:
                t = _transform(g)
                acc = []
                _walk(t, None, acc)
                if all(n in [a[0] for a in acc] for n in TEN):
                    found["cards"].append({"root": _rect_of(t), "children": [
                        {"name": n, "parent": p, "active": act, **r} for n, p, act, r in acc]})
            elif MAXRE.match(g.m_Name):
                k = int(MAXRE.match(g.m_Name).group(1))
                t = _transform(g)
                bg = [c.read() for c in t.m_Children if c.read().m_GameObject.read().m_Name == "bg"]
                if len(bg) != 1:
                    raise FramesError(f"{g.m_Name}: {len(bg)} children named bg")
                sp = _sprite_ptr(bg[0].m_GameObject.read())
                if sp is None:
                    raise FramesError(f"{g.m_Name}: bg has no Image sprite")
                fid, pid, af = sp
                found["max"].setdefault(k, []).append({
                    "bg": _rect_of(bg[0]), "ptr": (fid, pid),
                    "cab": None if fid == 0 else Path(af.externals[fid - 1].path).name})


def scan_pack(data, load, skipped, found):
    """Collect from every UnityFS bundle of one `.lpak` (bundles back to back); `load(bytes)` returns an environment
    with `.objects`. A bundle that fails to load is counted in `skipped[0]`."""
    offs = [m.start() for m in re.finditer(b"UnityFS\x00", data)] + [len(data)]
    for a, b in zip(offs, offs[1:]):
        try:
            objs = list(load(data[a:b]).objects)
        except Exception:  # noqa: BLE001 - one unreadable bundle must not stop the pack
            skipped[0] += 1
            continue
        _collect(objs, found)


def pack_path(apk=None):
    """The asset pack to read: `apk` (a `split_UnityDataAssetPack.apk` or an `.apks` holding it), else the first
    `apk-x/split_UnityDataAssetPack.apk` that exists under the work folder, then the main one."""
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    if apk:
        return Path(apk)
    for base in (work_dir(), main_checkout().parent / WORK_DIR_NAME):
        if (Path(base) / "apk-x" / PACK).is_file():
            return Path(base) / "apk-x" / PACK
    raise FramesError("no asset pack found: pass --apk PATH")


def frames(apk, art):
    """Write `art/card_frames.json` from the prefabs in the asset pack; returns (document, files present, packs,
    bundles skipped)."""
    import UnityPy
    from UnityPy import config
    from gamelab.paths import ensure_outside_repo
    warnings.simplefilter("ignore")
    config.FALLBACK_UNITY_VERSION = "2022.3.0f1"  # the bundles carry a blanked "5.x.x" version (LD-7)
    found = {"sprites": {}, "pid": {}, "cards": [], "max": {}}
    skipped = [0]
    apk = Path(apk)
    if not apk.is_file():
        raise FramesError(f"asset pack not found: {apk}")
    with zipfile.ZipFile(apk) as z:
        if apk.suffix == ".apks":  # the pack is a member of the bundle
            z = zipfile.ZipFile(io.BytesIO(z.read(PACK)))
        packs = [n for n in z.namelist() if n.endswith(".lpak")]
        for n in packs:
            scan_pack(z.read(n), UnityPy.load, skipped, found)
    doc, files = build_frames(found, art)
    dest = ensure_outside_repo(Path(art) / "card_frames.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    tmp.replace(dest)
    return doc, files, len(packs), skipped[0]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("icons", help="decode pulled `ui/icon` AST files")
    a.add_argument("folders", nargs="+")
    b = sub.add_parser("sprites", help="export atlas sprites from .lpak/.bundle files")
    b.add_argument("files", nargs="+")
    b.add_argument("--match", help="only sprites whose name matches this regex")
    c = sub.add_parser("frames", help="read the card geometry and tier frames from the asset pack's prefabs")
    c.add_argument("--apk", help="split_UnityDataAssetPack.apk, or the .apks holding it (default: WORK/apk-x/)")
    args = ap.parse_args(argv)
    from gamelab.paths import ensure_outside_repo, work_dir
    art = ensure_outside_repo(work_dir("art"))
    if args.cmd == "frames":
        try:
            doc, files, packs, skipped = frames(pack_path(args.apk), art)
        except FramesError as e:
            print(f"frames: {e}", file=sys.stderr)
            return 1
        print(f"packs {packs}, bundles skipped {skipped}, full card instances {doc['card']['instances']} "
              f"(variants {', '.join(map(str, doc['card']['variants']))})")
        print(f"card rectangles: {len(doc['card']['children'])} of {len(TEN)} children read; frames: "
              f"{len(doc['frames'])} of 7 resolved, {files} of 7 sprite files in WORK/art")
        return 0
    if args.cmd == "icons":
        done, bad = icons(args.folders, art)
        print(f"{done} icons decoded, {bad} skipped -> {art / 'ui' / 'icon'}")
    else:
        n = sprites(args.files, art, args.match)
        print(f"{n} sprites -> {art / 'ui' / 'sprites'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
