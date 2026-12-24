"""Look inside a build's Unity asset bundles for Lua scripts and protobuf schemas (leads LD-7 and LD-3).

    python -m tools.scan_bundles                   # every build in afk-game/, output to afk-work/bundles
    python -m tools.scan_bundles <build> ... [--out <folder>] [--unity-version 2021.3.48f1]

tools.inventory only sees the bundle files themselves. The scripts and schemas a game ships as TextAssets sit
inside them, so this opens each UnityFS bundle with UnityPy (pinned in pyproject.toml) and classifies every
TextAsset's container path and first bytes with inventory.classify. A file can pack several bundles back to back
(each iOS 1.8.21 `.lpak` holds many, 10,869 in 116 files; UnityPy reads only the first), so split_bundles cuts a
file at the sizes the UnityFS headers give, and every bundle is opened on its own. Some builds blank the engine version in
the bundle header ("0.0.0" on iOS 1.8.21), so the version from UnityFramework's strings is passed as a fallback.

Writes <out>/bundles-<build>.json (asset paths and sizes only, no contents: work folder only) and prints counts
of object types and TextAsset kinds. Every object's raw bytes, whatever its type, also go through
find_descriptors.scan_binary, since a schema can sit in a MonoBehaviour byte array as well as a TextAsset.
A bundle that fails to load, or an object that fails to read, is reported and counted, never skipped silently.
"""
import argparse
import json
import os
import sys
import zipfile
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import default_builds, ensure_outside_repo, where, work_dir  # noqa: E402
from tools.find_descriptors import scan_binary  # noqa: E402
from tools.inventory import classify  # noqa: E402


def bundles_in(path):
    """Yield (name, bytes) for every Unity bundle in a build zip or folder, found by its magic."""
    if isinstance(path, (str, os.PathLike)) and Path(path).is_dir():
        path = Path(path)
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames.sort()
            for fn in sorted(filenames):
                p = Path(dirpath, fn)
                with open(p, "rb") as f:
                    if classify(fn, f.read(8))[0] == "unity-bundle":
                        f.seek(0)
                        yield p.relative_to(path).as_posix(), f.read()
        return
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            with zf.open(info) as f:
                if classify(info.filename, f.read(8))[0] == "unity-bundle":
                    yield info.filename, zf.read(info)


def split_bundles(data):
    """[(offset, bytes)] for each UnityFS bundle packed back to back in data, cut at the size each header gives.

    Header: "UnityFS\\0", u32be format, two C strings (player and engine version), i64be total bundle size. The
    sizes must chain exactly to the end of the file; anything else raises ValueError rather than guess.
    """
    parts, pos = [], 0
    while pos < len(data):
        if data[pos:pos + 8] != b"UnityFS\0":
            raise ValueError(f"no UnityFS header at offset {pos} of {len(data)}")
        p = pos + 12
        for _ in range(2):
            p = data.index(b"\0", p, p + 256) + 1  # ValueError if the version string has no end
        size = int.from_bytes(data[p:p + 8], "big")
        if size < p + 8 - pos or pos + size > len(data):
            raise ValueError(f"bundle at offset {pos} claims {size} bytes; {len(data) - pos} remain")
        parts.append((pos, data[pos:pos + size]))
        pos += size
    return parts


def scan_env(bundle, env):
    """One row per object; TextAssets also get a kind from their container path and first bytes."""
    paths = {obj.path_id: p for p, obj in env.container.items()}
    for obj in env.objects:
        row = {"bundle": bundle, "type": obj.type.name, "path_id": obj.path_id}
        try:
            found = [f.name for _, _, f in scan_binary(obj.get_raw_data())]
            if found:
                row["descriptors"] = found
            if obj.type.name == "TextAsset":
                data = obj.read()
                script = data.m_Script.encode("utf-8", "surrogateescape") if isinstance(data.m_Script, str) else bytes(data.m_Script)
                name = paths.get(obj.path_id) or data.m_Name
                row.update(name=name, size=len(script), kind=classify(name, script[:64])[0])
        except Exception as e:  # one unreadable object must not hide the rest of its bundle
            row["error"] = f"{type(e).__name__}: {e}"
        yield row


def scan_build(build):
    import UnityPy  # only this tool needs it; the rest of the suite stays standard library
    rows, errors = [], []
    for name, data in bundles_in(build):
        try:  # only UnityFS packs bundles back to back; UnityWeb/UnityRaw files go to UnityPy whole, as before
            parts = split_bundles(data) if data.startswith(b"UnityFS\0") else [(0, data)]
        except ValueError as e:  # a file whose headers do not chain is reported whole, never half-scanned
            errors.append({"bundle": name, "error": f"split: {e}"})
            continue
        for offset, part in parts:
            label = name if len(parts) == 1 else f"{name}@{offset}"
            try:
                rows.extend(scan_env(label, UnityPy.load(part)))
            except Exception as e:  # a bundle UnityPy cannot read is a finding (maybe encrypted), not a crash
                errors.append({"bundle": label, "error": f"{type(e).__name__}: {e}"})
    return rows, errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("builds", nargs="*", help="default: every build in the game folder")
    ap.add_argument("--out", help="default: bundles/ in the work folder")
    ap.add_argument("--unity-version", default="2021.3.48f1", help="fallback when a bundle header blanks it")
    args = ap.parse_args(argv)
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = args.unity_version
    print(where())
    out = ensure_outside_repo(args.out) if args.out else work_dir("bundles")
    out.mkdir(parents=True, exist_ok=True)
    for b in args.builds or default_builds():
        rows, errors = scan_build(b)
        target = out / f"bundles-{Path(b).name}.json"
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"objects": rows, "errors": errors}, f, indent=1, sort_keys=True)
        bundles = {r["bundle"] for r in rows} | {e["bundle"] for e in errors}
        print(f"{Path(b).name}: {len(bundles)} bundles, {len(errors)} unreadable, {len(rows)} objects -> {target}")
        for t, n in Counter(r["type"] for r in rows).most_common(12):
            print(f"  {t:32} {n}")
        print("  TextAsset kinds:", dict(Counter(r["kind"] for r in rows if "kind" in r)))
        print("  protobuf descriptors in any object:", sum(len(r.get("descriptors", ())) for r in rows))
        print("  objects not read:", sum("error" in r for r in rows))


if __name__ == "__main__":
    main()
