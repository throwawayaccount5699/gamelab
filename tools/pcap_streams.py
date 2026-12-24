"""Split a packet capture into one raw byte stream per TCP connection and direction, for tools.decode_frames.

    python -m tools.pcap_streams <capture.pcap> [--port 10000] [--out DIR]

Why: decode_frames reads one direction of one connection, and this workstation has no Wireshark/tshark. A capture
of the iPhone over USB (`rvictl -s <UDID>`, then `tcpdump -i rvi0 -w`) is classic pcap. Each stream is written as
`<n>_<client>-<server>_<up|dn>.bin` (up = client to server, the side that opened the connection) into
captures/streams/ in the work folder. Captures and streams are game traffic: never committed.

TCP is put back together by sequence number, keeping the first copy of each byte (retransmissions dropped).
shortcut: no handling of sequence wrap-around past 4 GiB or of missing segments (a gap is reported and the stream
stops there); fine for one session, revisit if a stream reports a gap.
"""
import argparse
import struct
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import ensure_outside_repo, work_dir  # noqa: E402

# link type -> bytes before the IP header (None: read from the packet)
LINK_NULL, LINK_EN10MB, LINK_RAW, LINK_LOOP, LINK_RAW2 = 0, 1, 101, 108, 12
LINK_PKTAP = (149, 258)  # Apple PKTAP: macOS tcpdump on rvi0 writes 149 (MEASURED, 1 capture)


def packets(data):
    """(link type, packet bytes) for each packet of a classic pcap or pcapng file. macOS tcpdump on rvi0 writes a
    classic header followed by pcapng blocks (MEASURED, 1 capture), so both are read in one pass.

    Classic pcap: a record whose captured length runs past the end of the file is not a packet, and reading stops
    there. A capture pulled while tcpdump still writes it (`tools.emu capture peek`) can end inside a record; the
    finished captures all end on a whole one (MEASURED, 39 of 39 classic captures), so they read as
    before."""
    if data[:4] == b"\x0a\x0d\x0d\x0a":
        yield from _pcapng(data, 0)
        return
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        e = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        e = ">"
    else:
        raise ValueError(f"not a pcap or pcapng file (magic {magic.hex()})")
    if data[24:28] == b"\x0a\x0d\x0d\x0a":
        yield from _pcapng(data, 24)
        return
    link = struct.unpack(e + "I", data[20:24])[0]
    pos = 24
    while pos + 16 <= len(data):
        incl = struct.unpack(e + "I", data[pos + 8:pos + 12])[0]
        if pos + 16 + incl > len(data):  # cut record: the file was read while it was being written
            return
        yield link, data[pos + 16:pos + 16 + incl]
        pos += 16 + incl


def _pcapng(data, pos):
    """Enhanced (6) and simple (3) packet blocks; interface link types from description blocks (1)."""
    e, links = "<", []
    while pos + 12 <= len(data):
        if data[pos:pos + 4] == b"\x0a\x0d\x0d\x0a":  # section header: byte order, new interface list
            e = "<" if data[pos + 8:pos + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            links = []
        btype, blen = struct.unpack(e + "II", data[pos:pos + 8])
        if blen < 12:
            raise ValueError(f"pcapng block at {pos} has length {blen}")
        body = data[pos + 8:pos + blen - 4]
        if btype == 1:
            links.append(struct.unpack(e + "H", body[:2])[0])
        elif btype == 6:
            iface, _, _, cap = struct.unpack(e + "IIII", body[:16])
            yield links[iface], body[20:20 + cap]
        elif btype == 3:
            yield links[0], body[4:]
        pos += blen


def ip_payload(link, pkt):
    if link == LINK_EN10MB:
        off = 14
        while pkt[off - 2:off] == b"\x81\x00":  # VLAN tags
            off += 4
        return pkt[off:]
    if link in (LINK_NULL, LINK_LOOP):
        return pkt[4:]
    if link in (LINK_RAW, LINK_RAW2):
        return pkt
    if link in LINK_PKTAP:
        hdr_len, _, dlt = struct.unpack("<III", pkt[:12])  # pth_length, pth_type_next, pth_dlt (bsd/net/pktap.h)
        return ip_payload(dlt, pkt[hdr_len:])
    raise ValueError(f"link type {link} not handled")


def tcp_segments(ip):
    """(src, sport, dst, dport, seq, flags, payload) or None for a non-TCP packet."""
    if not ip:
        return None
    if ip[0] >> 4 == 4:
        ihl = (ip[0] & 15) * 4
        if ip[9] != 6:
            return None
        total = struct.unpack(">H", ip[2:4])[0]
        src, dst, tcp = ".".join(map(str, ip[12:16])), ".".join(map(str, ip[16:20])), ip[ihl:total]
    elif ip[0] >> 4 == 6:
        if ip[6] != 6:  # shortcut: no IPv6 extension headers, add them if a capture shows any
            return None
        plen = struct.unpack(">H", ip[4:6])[0]
        src, dst, tcp = ip[8:24].hex(), ip[24:40].hex(), ip[40:40 + plen]
    else:
        return None
    sport, dport, seq = struct.unpack(">HHI", tcp[:8])
    off = (tcp[12] >> 4) * 4
    return src, sport, dst, dport, seq, tcp[13], tcp[off:]


SYN, FIN, RST = 0x02, 0x01, 0x04


def streams(data, port=None):
    """{(n, client, server): {"up": bytes, "dn": bytes, "gaps": int}} in connection order."""
    conns, order = {}, []
    for link, pkt in packets(data):
        seg = tcp_segments(ip_payload(link, pkt))
        if seg is None:
            continue
        src, sport, dst, dport, seq, flags, payload = seg
        if port is not None and port not in (sport, dport):
            continue
        a, b = (src, sport), (dst, dport)
        key = (a, b) if (a, b) in conns else (b, a) if (b, a) in conns else None
        if key is None:
            # the side that sent the bare SYN is the client; without a SYN (connection older than the capture),
            # the side on `port`, else on the lower port, is the server
            if flags & SYN:
                client_is_src = not flags & 0x10
            else:
                client_is_src = dport == port if port is not None and port in (sport, dport) else dport < sport
            key = (a, b) if client_is_src else (b, a)
            conns[key] = {"up": {}, "dn": {}, "isn": {}}
            order.append(key)
        side = "up" if (a, b) == key else "dn"
        c = conns[key]
        if flags & SYN:
            c["isn"][side] = seq + 1
        if payload:
            c[side].setdefault(seq, payload)
    out = {}
    for n, key in enumerate(order):
        c, rec = conns[key], {"gaps": 0}
        for side in ("up", "dn"):
            # start at the SYN's next seq, else (capture began mid-connection) the lowest observed seq, so an
            # out-of-order later segment seen first does not strand the earlier bytes
            # shortcut: "lowest" is a plain min, so a stream that wraps past 4 GiB mid-capture is not handled
            nxt = c["isn"].get(side)
            if nxt is None and c[side]:
                nxt = min(c[side])
            buf = bytearray()
            for seq in sorted(c[side], key=lambda s: (s - nxt) & 0xFFFFFFFF):
                p = c[side][seq]
                rel = (seq - nxt) & 0xFFFFFFFF
                if rel > 0x7FFFFFFF:  # starts before what we have: overlap
                    skip = (nxt - seq) & 0xFFFFFFFF
                    if skip >= len(p):
                        continue
                    p, rel = p[skip:], 0
                if rel > 0:
                    rec["gaps"] += 1
                    break
                buf += p
                nxt = (nxt + len(p)) & 0xFFFFFFFF
            rec[side] = bytes(buf)
        name = lambda ep: f"{ep[0]}.{ep[1]}" if "." in ep[0] else f"{ep[0][-8:]}.{ep[1]}"  # noqa: E731
        out[(n, name(key[0]), name(key[1]))] = rec
    return out


def write_streams(data, out, port=None):
    """Split the capture bytes `data` and write each connection's `NNN_<client>-<server>_<up|dn>.bin` files into the
    folder `out` (created when missing, never inside the repository). Returns the `streams()` dict."""
    out = ensure_outside_repo(out)
    out.mkdir(parents=True, exist_ok=True)
    found = streams(data, port)
    for (n, client, server), rec in found.items():
        for side in ("up", "dn"):
            (out / f"{n:03d}_{client}-{server}_{side}.bin").write_bytes(rec[side])
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("capture")
    ap.add_argument("--port", type=int, help="keep only connections to or from this port")
    ap.add_argument("--out", help="default: captures/streams/<capture name>/ in the work folder")
    args = ap.parse_args(argv)
    cap = Path(args.capture)
    out = ensure_outside_repo(args.out) if args.out else work_dir(f"captures/streams/{cap.stem}")
    out.mkdir(parents=True, exist_ok=True)
    found = write_streams(cap.read_bytes(), out, args.port)
    for (n, client, server), rec in found.items():
        gap = f", stopped at {rec['gaps']} gap(s)" if rec["gaps"] else ""
        print(f"{n:03d} {client} -> {server}: up {len(rec['up'])} bytes, dn {len(rec['dn'])} bytes{gap}")
    print(f"{len(found)} connections written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
