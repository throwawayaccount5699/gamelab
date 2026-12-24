"""Split a captured TCP stream into frames and show each frame's protobuf body without needing a schema.

    python -m tools.decode_frames <stream.bin> --framing "len:u32be,id:u16be" [--len-includes-header] [--limit N]
    python -m tools.decode_frames <stream.bin> --game [--limit N]

--game reads the game's own transport (docs/protocol/transport.md): `len:u32be`, then the body is opened by
gamelab.server.codec (flag, AES with WORK/keys/request.key, signature, zlib) and named by catalog ID
"module/action". Push frames (flag kind 0x06) are `push.Push {1 svrSeq, 2 extra, oneof body from 11}` and are
named "push/n" like the catalog. Streams come from tools.pcap_streams.

<stream.bin> holds the raw bytes of ONE direction of ONE TCP connection (e.g. Wireshark "Follow TCP stream",
"Show data as raw", saved). Captures are game traffic: keep them in the work folder, never in the repository.

Use it to answer LD-4 (try header specs until every frame parses and none is left over) and to collect message IDs
for docs/protocol/messages.md. It prints a per-ID count summary at the end, which is safe to quote in docs.
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import wire  # noqa: E402
from gamelab.framing import FrameError, Framing  # noqa: E402
from gamelab.server import codec  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stream")
    ap.add_argument("--framing")
    ap.add_argument("--game", action="store_true", help="the game's transport and body layout (see above)")
    ap.add_argument("--len-includes-header", action="store_true")
    ap.add_argument("--id-field", default="id")
    ap.add_argument("--limit", type=int, default=0, help="print at most N frames (0 = all)")
    ap.add_argument("--summary-only", action="store_true")
    args = ap.parse_args(argv)
    if args.game:
        return game(args)
    if not args.framing:
        ap.error("--framing or --game is required")
    fr = Framing(args.framing, args.len_includes_header)
    data = Path(args.stream).read_bytes()
    try:
        frames = fr.feed(data)
    except FrameError as e:
        print(f"framing failed: {e}", file=sys.stderr)
        return 1
    counts, not_pb = Counter(), 0
    for i, (header, body) in enumerate(frames):
        counts[header.get(args.id_field)] += 1
        try:
            text = wire.format_raw(wire.decode_raw(body), indent=1)
        except wire.WireError as e:
            not_pb += 1
            text = f"  not protobuf ({e})"
        if not args.summary_only and (not args.limit or i < args.limit):
            print(f"#{i} {header} {len(body)} bytes\n{text}")
    print(f"\n{len(frames)} frames, {fr.pending} bytes left over, {not_pb} bodies not protobuf")
    for mid, n in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        print(f"  {args.id_field}={mid}: {n}")
    return 0 if fr.pending == 0 and not_pb == 0 else 1


def push_frame(body, key):
    """A push frame -> the same dict as codec.decode_request, id "push/n", svrSeq from Push field 1."""
    flag, sign, data = codec.open_body(body, key)
    out = {"flag": flag, "cliSeq": 0, "svrSeq": 0, "id": None, "payload": b"", "sign": sign}
    try:
        for num, _, val in wire.parse(data):
            if num == 1:
                out["svrSeq"] = val
            elif num >= 11:
                out["id"], out["payload"] = f"push/{num}", val
    except wire.WireError as e:
        raise codec.CodecError(f"push.Push does not parse: {e}") from e
    if out["id"] is None:
        out["id"] = "push/extra-only"  # svrSeq and extra, no body (MEASURED, 1 capture)
    return out


def game(args):
    fr = Framing("len:u32be")
    frames = fr.feed(Path(args.stream).read_bytes())
    key = codec.request_key()
    counts, bad = Counter(), 0
    for i, (_, body) in enumerate(frames):
        try:
            m = push_frame(body, key) if body and body[0] & 0x06 == 0x06 else codec.decode_request(body, key)
        except codec.CodecError as e:
            bad += 1
            counts["(not decoded)"] += 1
            if not args.summary_only:
                print(f"#{i} flag {body[:1].hex()} {len(body)} bytes: {e}")
            continue
        mid = m["id"]
        counts[mid] += 1
        if args.summary_only or (args.limit and i >= args.limit):
            continue
        p = m["payload"]
        text = f"  value {p}" if isinstance(p, int) else (
            wire.format_raw(wire.decode_raw(p), indent=1) if wire.try_parse(p) is not None else f"  {p[:64].hex()}")
        print(f"#{i} {mid} flag {m['flag']:#04x} cliSeq {m['cliSeq']} svrSeq {m['svrSeq']} {len(body)} bytes\n{text}")
    print(f"\n{len(frames)} frames, {fr.pending} bytes left over, {bad} not decoded")
    for mid, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {mid}: {n}")
    return 0 if fr.pending == 0 and bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
