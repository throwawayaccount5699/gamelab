"""Decode the game's script pack (igame.pkg) and .jsone configs into the work folder (LD-7, LD-3).

    python -m tools.decode_pkg [<build.ipa>] [--out <folder>]     # default: the IPA in afk-game/, WORK/igame
    python -m tools.decode_pkg <folder> --out <folder>            # a pack outside a build: igame.pkg + igame.pkg.bin

Why: the Lua scripts, the config tables (as Lua) and the protobuf schemas (Pb/igame.pbe) ship only inside
Data/Raw/igame.pkg, and a few configs as Data/Raw/*.jsone (iOS 1.8.21). The format is in gamelab/pkg.py.
Decoding is allowed by maintainer decision (docs/design.md, "Imported work"). The key is read from
WORK/keys/asset.key, never from the repository; without it the tool stops and says where to put it.

Writes every pack entry under <out>/<entry name> (the names come from the index and may not escape <out>), each
.jsone as <out>/jsone/<name>.json, and <out>/manifest.json (name, sizes and sha256 of each payload: work folder
only). A folder in place of a build is read the same way: the hot-update pack that the Android client downloads
into its data folder (`files/data/igame.pkg`, LD-12) has the same format. Prints counts and checks that the index tiles the pack exactly. Exits 1 if any entry fails.
"""
import argparse
import hashlib
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import pkg  # noqa: E402
from gamelab.paths import default_builds, ensure_outside_repo, where, work_dir  # noqa: E402

LUA54 = b"\x1bLuaT"


def key_file():
    return work_dir("keys") / "asset.key"


def read_key():
    path = key_file()
    if not path.is_file():
        sys.exit(f"no key: put the asset key in {path} (docs/design.md, \"Imported work\"). It is never committed.")
    return path.read_bytes().strip()


def raw_members(zf):
    """{file name in Data/Raw/: zip member name} for one IPA."""
    out = {}
    for name in zf.namelist():
        parts = PurePosixPath(name).parts
        if len(parts) >= 3 and parts[-3:-1] == ("Data", "Raw"):
            out[parts[-1]] = name
    return out


def tiling_gaps(entries, total):
    """How far the entries are from covering [0, total) once each, in offset order (0 means exact)."""
    pos = gaps = 0
    for _, offset, size in sorted(entries, key=lambda e: e[1]):
        gaps += abs(offset - pos)
        pos = offset + size
    return gaps + abs(total - pos)


def safe_target(out, name):
    target = (out / name).resolve()
    if out != target and out not in target.parents:  # names come from the pack; never write outside out
        raise pkg.PkgError(f"entry name escapes the output folder: {name!r}")
    return target


def read_inputs(build):
    """(index bytes, pack bytes, {name: .jsone bytes}) from an IPA or from a folder holding the pack."""
    build = Path(build)
    if build.is_dir():
        files = {p.name: p for p in build.iterdir() if p.is_file()}
        if "igame.pkg" not in files or "igame.pkg.bin" not in files:
            sys.exit(f"{build}: no igame.pkg and igame.pkg.bin in the folder")
        jsone = {n: p.read_bytes() for n, p in files.items() if n.endswith(".jsone")}
        return files["igame.pkg.bin"].read_bytes(), files["igame.pkg"].read_bytes(), jsone
    with zipfile.ZipFile(build) as zf:
        raw = raw_members(zf)
        if "igame.pkg" not in raw or "igame.pkg.bin" not in raw:
            sys.exit(f"{build}: no Data/Raw/igame.pkg and igame.pkg.bin")
        jsone = {n: zf.read(m) for n, m in raw.items() if n.endswith(".jsone")}
        return zf.read(raw["igame.pkg.bin"]), zf.read(raw["igame.pkg"]), jsone


def decode_build(build, out, key):
    index_bytes, blob, jsone = read_inputs(build)
    unknown, entries = pkg.read_index(index_bytes)
    manifest, ok, failed, kinds = [], Counter(), Counter(), Counter()
    for name, offset, size in entries:
        top = name.split("/")[0] if "/" in name else "."
        row = {"name": name, "size": size}
        try:
            if offset + size > len(blob):
                raise pkg.PkgError(f"entry {offset}+{size} runs past the pack ({len(blob)} bytes)")
            _, _, payload = pkg.decode(blob[offset:offset + size], key)
            target = safe_target(out, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            row.update(payload=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            kinds["lua 5.4 bytecode" if payload.startswith(LUA54) else "other"] += 1
            ok[top] += 1
        except pkg.PkgError as e:
            row["error"] = str(e)
            failed[top] += 1
        manifest.append(row)
    for name, data in sorted(jsone.items()):
        row = {"name": f"jsone/{name}", "size": len(data)}
        try:
            _, _, payload = pkg.decode(data, key)
            target = out / "jsone" / (Path(name).stem + ".json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            json.loads(payload)
            row.update(payload=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            ok["jsone"] += 1
        except (pkg.PkgError, ValueError) as e:
            row["error"] = str(e)
            failed["jsone"] += 1
        manifest.append(row)
    with open(out / "manifest.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"build": Path(build).name, "index_unknown_field": unknown, "entries": manifest}, f, indent=1)
    return entries, len(blob), ok, failed, kinds


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("build", nargs="?", help="an .ipa, or a folder holding igame.pkg and igame.pkg.bin; "
                    "default: the .ipa in the game folder")
    ap.add_argument("--out", help="default: igame/ in the work folder")
    args = ap.parse_args(argv)
    print(where())
    key = read_key()
    build = args.build or next((b for b in default_builds() if str(b).endswith(".ipa")), None)
    if build is None:
        sys.exit("no .ipa in the game folder")
    out = ensure_outside_repo(args.out) if args.out else work_dir("igame")
    out.mkdir(parents=True, exist_ok=True)
    entries, total, ok, failed, kinds = decode_build(build, out, key)
    print(f"{Path(build).name}: {len(entries)} pack entries, {sum(ok.values())} decoded, {sum(failed.values())} failed")
    print(f"  index tiles the pack ({total} bytes): {'exactly' if tiling_gaps(entries, total) == 0 else 'NO'}")
    print(f"  payloads: {dict(kinds)}")
    for top in sorted(ok.keys() | failed.keys()):
        print(f"  {top:<12} ok {ok[top]:>6}  failed {failed[top]:>4}")
    print(f"  -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
