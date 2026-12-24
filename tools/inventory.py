"""Inventory a game build (.ipa, .apk/.xapk, or a Windows install folder): what is in it, and what to look at.

    python -m tools.inventory                      # every build in afk-game/, output to afk-work/inventory
    python -m tools.inventory <build> ... [--out <folder>]

For each file: path, size, sha256, and a kind recognized from its name and first bytes. Recognized kinds are
the IL2CPP metadata (and its version), the IL2CPP binary (libil2cpp.so / GameAssembly.dll / UnityFramework),
Lua source and bytecode (with its version), Unity asset bundles, .proto text, descriptor sets and DEX files.
Mach-O binaries are checked for FairPlay encryption (cryptid != 0). An encrypted one is reported and
skipped, never decrypted (AGENTS.md hard rules).

Writes <out>/inventory-<build>.json (paths and hashes of game files: work folder only) and prints counts per kind.
This is step 1 of every goal (docs/design.md, "Order of work").
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import zipfile
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import default_builds, ensure_outside_repo, where, work_dir  # noqa: E402

IL2CPP_META_MAGIC = b"\xaf\x1b\xb1\xfa"  # 0xFAB11BAF little-endian
IL2CPP_BINARY_NAMES = {"libil2cpp.so", "gameassembly.dll", "unityframework"}
LC_ENCRYPTION_INFO, LC_ENCRYPTION_INFO_64 = 0x21, 0x2C
ZIP_SUFFIXES = (".ipa", ".apk", ".xapk", ".apks", ".zip", ".obb")


def macho_encrypted(data):
    """True/False for a Mach-O (thin or fat) with/without a non-zero cryptid; None if not Mach-O."""
    def thin(off):
        magic = data[off:off + 4]
        if magic not in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
            return None
        is64 = magic == b"\xcf\xfa\xed\xfe"
        ncmds = struct.unpack_from("<I", data, off + 16)[0]
        pos = off + (32 if is64 else 28)
        for _ in range(ncmds):
            if pos + 8 > len(data):
                return None
            cmd, size = struct.unpack_from("<II", data, pos)
            if cmd in (LC_ENCRYPTION_INFO, LC_ENCRYPTION_INFO_64):
                return struct.unpack_from("<I", data, pos + 16)[0] != 0
            if size < 8:
                return None
            pos += size
        return False

    if data[:4] == b"\xca\xfe\xba\xbe" and len(data) > 8:
        n = struct.unpack_from(">I", data, 4)[0]
        if n > 32:  # a Java class file shares this magic
            return None
        results = [thin(struct.unpack_from(">I", data, 8 + 20 * i + 8)[0]) for i in range(n)]
        known = [r for r in results if r is not None]
        return any(known) if known else None
    return thin(0)


def classify(name, head):
    base = name.rsplit("/", 1)[-1].lower()
    info = {}
    if head[:4] == IL2CPP_META_MAGIC:
        info["metadata_version"] = struct.unpack_from("<i", head, 4)[0] if len(head) >= 8 else None
        return "il2cpp-metadata", info
    if base == "global-metadata.dat":
        return "il2cpp-metadata-unrecognized", info  # renamed magic or obfuscated: lead LD-2
    if base in IL2CPP_BINARY_NAMES:
        return "il2cpp-binary", info
    if head[:4] == b"\x1bLua":
        info["lua_version"] = hex(head[4]) if len(head) > 4 else None
        return "lua-bytecode", info
    if head[:3] == b"\x1bLJ":
        return "luajit-bytecode", info
    if base.endswith(".lua") or base.endswith(".lua.txt") or base.endswith(".lua.bytes"):
        return "lua-file", info
    if head[:7] == b"UnityFS" or head[:8] == b"UnityWeb" or head[:8] == b"UnityRaw":
        return "unity-bundle", info
    if base.endswith(".proto"):
        return "proto-text", info
    if base.endswith((".pb", ".desc", ".protoset")):
        return "descriptor-set?", info
    if head[:4] == b"dex\n":
        return "dex", info
    if head[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe") and "/" in name and ".app/" in name:
        return "macho", info
    return "other", info


def _record(name, size, sha, head, full=None):
    kind, info = classify(name, head)
    if kind in ("macho", "il2cpp-binary") and full is not None:
        enc = macho_encrypted(full)
        if enc is not None:
            info["fairplay_encrypted"] = enc
    return {"path": name, "size": size, "sha256": sha, "kind": kind, **info}


def _wants_full(name, head):
    base = name.rsplit("/", 1)[-1].lower()
    return base in IL2CPP_BINARY_NAMES or (head[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe") and ".app/" in name)


def scan_zip(zf, prefix=""):
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = prefix + info.filename
        with zf.open(info) as f:
            data = f.read() if info.filename.lower().endswith(ZIP_SUFFIXES) else None
            if data is not None:  # a split APK inside an .xapk
                import io
                with zipfile.ZipFile(io.BytesIO(data)) as inner:
                    yield from scan_zip(inner, name + "!/")
                continue
            h = hashlib.sha256()
            head = f.read(64)
            h.update(head)
            full = bytearray(head) if _wants_full(name, head) else None
            while chunk := f.read(1 << 20):
                h.update(chunk)
                if full is not None:
                    full += chunk
        yield _record(name, info.file_size, h.hexdigest(), head, bytes(full) if full is not None else None)


def scan_dir(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            p = os.path.join(dirpath, fn)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            with open(p, "rb") as f:
                head = f.read(64)
                h = hashlib.sha256(head)
                full = bytearray(head) if _wants_full(rel, head) else None
                while chunk := f.read(1 << 20):
                    h.update(chunk)
                    if full is not None:
                        full += chunk
            yield _record(rel, os.path.getsize(p), h.hexdigest(), head, bytes(full) if full is not None else None)


def inventory(path):
    path = Path(path)
    if path.is_dir():
        return list(scan_dir(path))
    with zipfile.ZipFile(path) as zf:
        return list(scan_zip(zf))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("builds", nargs="*", help="default: every build in the game folder")
    ap.add_argument("--out", help="default: inventory/ in the work folder")
    args = ap.parse_args(argv)
    print(where())
    builds = args.builds or default_builds()
    out = ensure_outside_repo(args.out) if args.out else work_dir("inventory")
    out.mkdir(parents=True, exist_ok=True)
    for b in builds:
        rows = inventory(b)
        target = out / f"inventory-{Path(b).name}.json"
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rows, f, indent=1, sort_keys=True)
        counts = Counter(r["kind"] for r in rows)
        print(f"{Path(b).name}: {len(rows)} files -> {target}")
        for kind, n in sorted(counts.items()):
            print(f"  {kind:32} {n}")
        for r in rows:
            if r["kind"] == "il2cpp-metadata":
                print(f"  metadata version {r.get('metadata_version')} ({r['path']})")
            if r.get("fairplay_encrypted"):
                print(f"  FairPlay-encrypted: {r['path']}: not usable; the project does not decrypt it (AGENTS.md)")


if __name__ == "__main__":
    main()
