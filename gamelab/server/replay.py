"""Answer requests that have no handler with the live server's reply from the maintainer's own captures (SRV-8).

    python -m gamelab.server.offline --port 10000 --replay WORK/captures/streams/<capture> [...]

Why: on a warm start the resumed client opens panels (`crisis_incident.openPanel` first, SRV-6) that no handler
answers yet. The maintainer's own sessions (PROTO-5, `tools.emu capture`) hold the official server's reply to each
of those requests for that account. Maintainer decision (2026-12-01, SRV-8): the offline server may answer from
them. The store is built at run time from WORK and is never committed; hand-written handlers take precedence.

How: for each gate connection to the official server in a capture's streams folder (from `tools.pcap_streams`),
requests (up) and replies (down) are opened with the LD-9 key and paired by cliSeq (the client matches them the
same way, messages.md "Pairs"). The store keeps, per request ID, the reply's own ID (which differs for 7 actions,
PROTO-4) and its payload, a message or a scalar. A later capture overwrites an earlier one. Skipped: `conn` (11),
whose handlers sign and sequence it (SRV-1, SRV-6), refusals (`error` only), pushes, the world map, and
connections to the offline server itself (10.0.2.2 or 127.0.0.1 in the stream name).

shortcut: the reply is the one the live server gave at capture time; it is not adapted to the request's fields or
to anything the session changed since. ASSUMED good enough to open panels; not for actions with effects.
"""
from pathlib import Path

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import codec

OWN_SERVER = ("10.0.2.2.", "127.0.0.1.")
CONN = 11
ENVELOPE = range(1, 6)  # cs.Dn: cliSeq, svrSeq, svrMs, error, extra


def _frames(path):
    return [body for _, body in Framing("len:u32be").feed(Path(path).read_bytes())]


def _reply(body, key):
    """(cliSeq, reply ID, payload) of a cs.Dn response frame, or None for a push, a refusal or a conn reply."""
    flag, _, data = codec.open_body(body, key)
    if flag & 0x06 == 0x06:
        return None
    fields = wire.parse(data)
    cli_seq = next((v for n, _, v in fields if n == 1), None)
    for num, wt, val in fields:
        if num in ENVELOPE or wt != 2 or num == CONN:
            continue
        inner = wire.parse(val)
        if len(inner) == 1:
            action, _, payload = inner[0]
            return cli_seq, f"{num}/{action}", payload
    return None


def load(stream_dirs, key):
    """{request ID: (reply ID, payload)} from the gate connections in the given tools.pcap_streams folders."""
    store = {}
    for d in stream_dirs:
        for up in sorted(Path(d).glob("*_up.bin")):
            if any(s in up.name for s in OWN_SERVER):
                continue
            dn = up.with_name(up.name.replace("_up.bin", "_dn.bin"))
            if not dn.is_file():
                continue
            try:
                requests = {}
                for body in _frames(up):
                    req = codec.decode_request(body, key)
                    requests[req["cliSeq"]] = req["id"]
                if not requests or not any(i.startswith(f"{CONN}/") for i in requests.values()):
                    continue  # not a gate connection (the world map, HTTP, TLS)
                for body in _frames(dn):
                    r = _reply(body, key)
                    if r and r[0] in requests:
                        store[requests[r[0]]] = (r[1], r[2])
            except (codec.CodecError, wire.WireError, ValueError):
                continue  # another protocol on this connection
    return store
