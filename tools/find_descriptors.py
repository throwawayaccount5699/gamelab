"""Find protobuf schemas embedded in a build and write them out as .proto files.

    python -m tools.find_descriptors               # every build in afk-game/, output to afk-work/protos
    python -m tools.find_descriptors <file|folder|.apk|.ipa> ... [--out <folder>]

It looks for two encodings of a FileDescriptorProto:
  - raw bytes, as in lua-protobuf .pb files, FileDescriptorSets, or a native binary;
  - base64 text, as C# Google.Protobuf generated code keeps it.
A file that is a stream of (u32le length, FileDescriptorSet) records, as the game's Pb/igame.pbe is, is read by
that framing instead (read_framed_sets), which is exact. IL2CPP stores that code's string literals in
    global-metadata.dat back to back, so the base64 of one file appears as one long run.
A raw candidate starts with field 1 (the file name, ending in ".proto"). It is extended field by field for as long
as it stays a valid FileDescriptorProto, and is kept if it defines at least one message, enum or service.

shortcut: UTF-16 string literals (old metadata versions, memory dumps) are not searched yet.

Writes <out>/<file name>.proto (rendered) and .pb (raw descriptor), both of them game-derived and kept in the work
folder only. Prints counts. The catalog in docs/protocol/messages.md is written by hand from these files.
"""
import argparse
import base64
import binascii
import hashlib
import re
import sys
import zipfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import descriptor  # noqa: E402
from gamelab.paths import default_builds, ensure_outside_repo, where, work_dir  # noqa: E402
from gamelab.wire import WireError, read_field, read_varint  # noqa: E402

B64_RUN = re.compile(rb"[A-Za-z0-9+/]{24,}={0,2}")


def _longest_descriptor(data, start):
    pos, best = start, None
    while pos < len(data):
        try:
            num, wt, _, nxt = read_field(data, pos)
        except WireError:
            break
        if wt not in descriptor.FILE_FIELDS.get(num, ()):
            break
        pos = nxt
        try:
            f = descriptor.parse_file(data[start:pos])
        except (WireError, UnicodeDecodeError, StopIteration):
            continue
        if f.plausible():
            best = (data[start:pos], f)
    return best


def scan_binary(data):
    """Return [(offset, raw descriptor bytes, parsed File)] for raw FileDescriptorProtos in `data`."""
    found, covered = [], -1
    for m in re.finditer(rb"\.proto", data):
        p = m.end()
        if p <= covered:
            continue
        for s in range(max(0, p - 300), p - 6):
            if data[s] != 0x0A:
                continue
            try:
                n, q = read_varint(data, s + 1)
            except WireError:
                continue
            if q + n != p:
                continue
            hit = _longest_descriptor(data, s)
            if hit:  # else keep looking: an earlier byte can match the length by chance (seen in igame.pbe)
                found.append((s, hit[0], hit[1]))
                covered = s + len(hit[0])
                break
    return found


def scan_base64(data):
    """Raw descriptors found inside base64 runs (C# generated code's descriptor strings)."""
    found = []
    for m in B64_RUN.finditer(data):
        run = m.group()
        for i in (j.start() for j in re.finditer(rb"Cg", run)):  # base64 of a leading 0x0A byte
            chunk = run[i:]
            chunk = chunk[: len(chunk) - len(chunk) % 4]
            try:
                raw = base64.b64decode(chunk, validate=True)
            except (binascii.Error, ValueError):
                continue
            hits = scan_binary(raw)
            if hits and hits[0][0] == 0:
                found.extend(hits)
                break
    return found


def read_framed_sets(data):
    """[(offset, raw descriptor, File)] if data is a stream of (u32le length, FileDescriptorSet) records ending
    exactly at its end, else None.

    The game packs its schemas this way (Pb/igame.pbe in igame.pkg, iOS 1.8.21: 214 records, one file each).
    Reading the framing is exact; scanning such a file lets a descriptor run on into the next record, whose length
    bytes can parse as descriptor fields (10 of 214 did).
    """
    found, p = [], 0
    while p < len(data):
        n = int.from_bytes(data[p:p + 4], "little")
        start, end = p + 4, p + 4 + n
        if n == 0 or end > len(data):
            return None
        q = start
        while q < end:
            try:
                num, wt, raw, nxt = read_field(data, q)
                f = descriptor.parse_file(raw) if (num, wt) == (1, 2) and nxt <= end else None
            except (WireError, UnicodeDecodeError, StopIteration):
                return None
            if f is None or not f.plausible():
                return None
            found.append((nxt - len(raw), raw, f))
            q = nxt
        p = end
    return found or None


def scan_bytes(data):
    framed = read_framed_sets(data)
    return framed if framed is not None else scan_binary(data) + scan_base64(data)


def iter_inputs(paths):
    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(x for x in p.rglob("*") if x.is_file()):
                yield str(f), f.read_bytes()
        elif zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as zf:
                for info in zf.infolist():
                    if not info.is_dir():
                        yield f"{p.name}!/{info.filename}", zf.read(info)
        else:
            yield str(p), p.read_bytes()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("inputs", nargs="*", help="default: every build in the game folder")
    ap.add_argument("--out", help="default: protos/ in the work folder")
    args = ap.parse_args(argv)
    print(where())
    inputs = args.inputs or default_builds()
    out = ensure_outside_repo(args.out) if args.out else work_dir("protos")
    out.mkdir(parents=True, exist_ok=True)
    seen, files_scanned, msgs, enums, svcs = set(), 0, 0, 0, 0
    for name, data in iter_inputs(inputs):
        files_scanned += 1
        for _, raw, f in scan_bytes(data):
            h = hashlib.sha256(raw).hexdigest()
            if h in seen:
                continue
            seen.add(h)
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", f.name)
            target = out / safe
            if target.exists():
                target = out / f"{safe[:-6]}.{h[:8]}.proto"
            target.with_suffix(".pb").write_bytes(raw)
            with open(target, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(descriptor.render(f))
            n_msgs = sum(1 for _ in f.all_messages())
            msgs, enums, svcs = msgs + n_msgs, enums + len(f.enums), svcs + len(f.services)
            print(f"{f.name}: {n_msgs} messages, {len(f.enums)} enums, {len(f.services)} services  (in {name})")
    print(f"\n{files_scanned} files scanned, {len(seen)} descriptors, {msgs} messages, {enums} top-level enums, "
          f"{svcs} services -> {out}")


if __name__ == "__main__":
    main()
