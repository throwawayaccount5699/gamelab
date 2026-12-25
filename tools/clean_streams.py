"""Capture streams without their login tokens: what a stream file is when it leaves this machine (ENV-9).

    python -m tools.clean_streams check         # clean the gate scope in memory, search it for what was emptied
    python -m tools.clean_streams mirror DIR    # cleaned copies of the scope's stream files, to run readers on

Why: the run-only PC gets the captures, and a login request holds the platform's long-lived token. Nothing that reads
streams there needs a token, so `clean` empties the values of the fields in RULES and leaves everything else of a game
stream. The client also hands the platform token to the chat SDK's login (`sdk_token`) and puts it into web addresses
(`app_token`) (READ IN CODE, game scripts), and nobody can read the bodies and links of that SDK, or TLS. So a file that
is not a game stream is blanked: same length, each byte FILL, but for what a reader uses (READ IN CODE,
`tools.capture_coverage.classify`, `tools.plain_streams`):
- it starts with an HTTP token: kept through the first blank line; without one, the first line; without a line end,
  the token. The query of a request's target is filled too: a web address with a token has it there;
- it starts with a TLS record header: 2 bytes; anything else: nothing, only its length is read.
FILL is 0xFF because four of them are no frame header: a blanked file is still no game stream, and blanking it again
changes nothing. Zeros would read as empty frames.

The files of this machine are never changed: a live login and the signature tests need the tokens.

Evidence:
- the fields: READ IN CODE (schemas `cs_conn_conn`, `aoi_aoi`, `cs_cs`, `cs_risk_risk`): every string or bytes field
  whose name holds "token", in every schema set (tests/test_clean_streams.py ties RULES to the schemas);
- one table for both channels: `cs.Up` has no member 10, and member 11 of `aoi.Up_Union` is the empty heartbeat
  (READ IN CODE, gamelab/server/aoi.py);
- the world-map reconnect (`ed.CrowdManager:ReconnectMsg`) fills the five fields of `aoi.Up_Login`, the only aoi
  message with a token (READ IN CODE, game script and schemas), so the row of member 10 covers it;
- frame kinds: READ IN CODE (gamelab/server/codec.py). MEASURED (1 run over the gate scope): no frame outside KINDS, and
  no token value in any other message or file, raw or in one of the forms of `_forms`.

When a file is refused (Unsure). A file whose first frame header is implausible is TLS, HTTP or another protocol. Once a
whole frame was read, the file is a game stream, and a later header that is implausible means damage: blanking would
lose the frames, and copying could let a token through, encrypted, where no search of the raw bytes finds it. The same
for a frame of a kind that its direction does not have (KINDS): RULES say nothing about it. MEASURED (1 run over the
gate scope): 0 files of either sort.

`check` searches everything that would travel for the emptied values, also URL-encoded, JSON-escaped, in base64 and in
hex, and for those of the account snapshots' streams, which never travel. The limit: a token whose
login was not captured is in no list of values. In a game frame only its field tells it (the schema test), in an HTTP head only a field name: a head that still has one of WORDS makes `check` fail.

A reconnect's reply repeats messages that the client missed: `conn.Dn_CachedMsg.bin` is a plain `cs.Dn`, or a plain
`push.Push` when `type` says so (READ IN CODE, game script: `DecodeMsg`, `DecodePushMsg`). The last row of RULES reaches
the token of such a `cs.Dn`. It empties nothing of a `push.Push`, whose member 11 is a number and which holds no token
field (schemas). A cached reconnect inside a cached reconnect is not followed.

A full stream under another name would travel as it is. `disguised` tells one by its first frame, and `check` fails
for it. The end of the file may cut that frame, or its end may be damaged (zeros, where a copy was interrupted): the
whole AES blocks before that still decrypt, so a token in them can be read, and one readable field is enough. It tells a recorded capture (pcap, pcapng) by its first four bytes. Not told: a copy of an HTTP or TLS stream, a packed
copy, and a game stream without its first bytes.

What a cleaned frame keeps: its place, flag (without the compression bit: zlib's output depends on its version),
signature bytes, `cliSeq`, every other field byte for byte, and the emptied field's tag, so a oneof member stays set.
The signature no longer matches: it cannot be checked without the sign key and the token anyway.

Privacy: nothing here prints a token, a file name or any other value: counts and reasons only.
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.parse
import zlib
from collections import Counter, namedtuple
from pathlib import Path

from gamelab import paths, wire
from gamelab.framing import FrameError, Framing
from gamelab.server import codec

VERSION = 5  # raise it when the cleaned bytes of any file or a verdict of disguised() change: caches of them are keyed by it and by RULES
RULES = (  # (direction, field numbers from the envelope down, message, field name)
    ("up", (11, 1, 3), "conn.Up_SDKLogin", "pToken"),
    ("up", (11, 12, 4), "conn.Up_Login", "iToken"),
    ("up", (11, 10, 6), "conn.Up_Reconnect", "iToken"),
    ("up", (10, 4), "aoi.Up_Login", "iToken"),
    ("up", (1153, 2), "risk.Up_Union", "reportYiDunToken"),
    ("dn", (11, 1, 2), "conn.Dn_SDKLogin", "iToken"),
    ("dn", (11, 10, 2, 2, 11, 1, 2), "conn.Dn_SDKLogin", "iToken"),  # in conn.Dn_CachedMsg.bin, a whole cs.Dn
)
KIND_MASK = 0x06
KNOWN_FLAGS = codec.COMPRESSED | KIND_MASK | codec.CONTROL | codec.SIGNED | codec.ENCRYPTED
KINDS = {"up": (0x00, 0x02), "dn": (0x04, 0x06)}  # (request or response: has the RULES; notify or push: copied)
TOP_MEMBER = 2000  # above every member of the envelopes: the highest is 1162 (schemas)
CAPTURES = (b"\xa1\xb2\xc3\xd4", b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\x3c\x4d", b"\x4d\x3c\xb2\xa1",  # pcap: us, ns; both orders
            b"\x0a\x0d\x0d\x0a")  # pcapng
# what the readers of a mirror need beside the streams, with the hot-update folder beside the work folder (gamelab.packs)
LINKS = ("keys", "igame", "igame-hotupdate-*", "protos", "packs")
FILL = b"\xff"
WORDS = (b"sdk_token", b"app_token", b"access_token", b"token=", b"authorization", b"token")  # searched in lower case

# blanked: streams that blanking changes; heads: HTTP streams, of which the head is kept; unsure: {relative path:
# reason}; values_left: distinct values found, in any form, in files_left files; files: how many were read. Counters of
# files: unframed {(kind, to our own server)}: streams that are not game streams; game_port {kind}: those of them on a
# port that a game stream uses; hits {(kind, "raw" or "encoded")}; words {word}: kept heads that name such a field. A
# kind is game, tls, http, other or, for what is not a stream, file. disguised: files that hold a game stream under
# another name.
Counts = namedtuple("Counts", "streams cleaned fields values blanked heads fields_left values_left files_left files "
                              "unsure unframed game_port hits words disguised")


class Unsure(ValueError):
    """A stream that cannot be judged, so it must not travel. The text holds no value and no file name."""


def side(name):
    """"up" or "dn" for the name or path of a stream file, whatever its case; None for any other file."""
    name = name.lower()
    return "up" if name.endswith("_up.bin") else "dn" if name.endswith("_dn.bin") else None


def _split(data):
    """The frame bodies of a game stream; None when `data` is not one (TLS, HTTP, another protocol, or blanked)."""
    framing = Framing("len:u32be")
    size = framing.header_size
    if int.from_bytes(data[:size].ljust(size, b"\0"), "big") > framing.max_body:
        return None  # whatever follows, for a file that is shorter than a header
    try:
        bodies = [body for _, body in framing.feed(data)]
    except FrameError:
        raise Unsure("a later frame header is not one") from None
    if framing.pending:
        raise Unsure("cut inside a frame")
    return bodies


def _blanked(data):
    """A file that is not a game stream, with only what a reader uses (the docstring's table)."""
    from tools.capture_coverage import HTTP_TOKENS
    if token := next((t for t in HTTP_TOKENS if data.startswith(t)), b""):
        end = re.search(rb"\n\r?\n", data) or re.search(rb"\n", data)
        kept = _without_query(data[:end.end()]) if end else token
    else:
        kept = data[:2] if len(data) >= 2 and 0x14 <= data[0] <= 0x17 and data[1] == 0x03 else b""
    return kept + FILL * (len(data) - len(kept))


def _without_query(head):
    """The HTTP head `head` with FILL for what follows the `?` of a request's target. The `?` stays: it ends the path."""
    line = head[:head.index(b"\n")].rstrip(b"\r")
    end = line.rfind(b" HTTP/")
    end = len(line) if end < 0 else end
    start = line.find(b"?", 0, end) + 1
    if not start or line.startswith(b"HTTP/"):
        return head
    return head[:start] + FILL * (end - start) + head[end:]


def _open(body, key):
    try:
        return codec.open_body(body, key)
    except ValueError as e:  # CodecError, or a key of a wrong length
        raise Unsure(f"a frame does not open: {e}") from None


def _emptied(data, below, values):
    """The message `data` with the fields at the paths `below` emptied; appends what they held to `values`. All other
    bytes are copied as they are, also where another encoder would have written them differently."""
    out, pos = bytearray(), 0
    while pos < len(data):
        num, wire_type, value, end = wire.read_field(data, pos)
        deeper = [path[1:] for path in below if path[0] == num]
        new = value
        if deeper and value and wire_type == wire.LEN:
            if () in deeper:
                values.append(value)
                new = b""
            else:
                new = _emptied(value, deeper, values)
        out += data[pos:end] if new == value else wire.f_bytes(num, new)
        pos = end
    return bytes(out)


def _clean_body(body, direction, key, values):
    flag, sign, data = _open(body, key)
    if flag & codec.CONTROL:
        return body
    ruled, copied = KINDS[direction]
    if flag & KIND_MASK == copied:
        return body
    if flag & KIND_MASK != ruled:
        raise Unsure("a frame of a kind that this direction does not have")
    before = len(values)
    try:
        new = _emptied(data, [path for way, path, *_ in RULES if way == direction], values)
    except wire.WireError as e:
        raise Unsure(f"a frame is not a message: {e}") from None
    if len(values) == before:
        return body
    new = sign + new
    if flag & codec.ENCRYPTED and key:  # without a key only a frame with no whole block opens, and that one is clear
        new = codec.encrypt(key, new)
    return bytes([flag & ~codec.COMPRESSED]) + new


def clean(data, direction, key):
    """(bytes, values): the stream file `data` of `direction` ("up" or "dn") with each token field emptied, and what
    the fields held, one entry per field. A file that is not a game stream comes back blanked, with no values. Unsure
    when that cannot be told or a frame cannot be read. `key` is the request key (codec.request_key), or None."""
    if direction not in KINDS:
        raise ValueError(f"direction {direction!r} is not one of {', '.join(KINDS)}")
    bodies, values = _split(data), []
    if bodies is None:
        return _blanked(data), values
    framing = Framing("len:u32be")
    out = b"".join([framing.encode(_clean_body(body, direction, key, values)) for body in bodies])
    return (out if values else data), values


def _begins(message, total):
    """Whether a message of `total` bytes (None: not known) begins in `message`: its first field is a member that an
    envelope can have, and fits. That field may be cut, and what follows it may be damaged, so neither is judged."""
    try:
        tag, at = wire.read_varint(message, 0)
        number, at = wire.read_varint(message, at) if tag & 7 in (wire.VARINT, wire.LEN) else (0, at)
    except wire.WireError:
        return False
    size = {wire.VARINT: 0, wire.I64: 8, wire.LEN: number, wire.I32: 4}.get(tag & 7)
    return size is not None and 0 < tag >> 3 <= TOP_MEMBER and (total is None or at + size <= total)


def _inflated_start(data):
    """The first bytes that the zlib stream `data` holds, enough for a tag and a number. Byte by byte, because an error
    loses all that the same call has inflated."""
    inflate, out = zlib.decompressobj(), b""
    try:
        for n in range(len(data)):
            out += inflate.decompress(data[n:n + 1])
            if len(out) >= 20:
                break
    except zlib.error:
        pass
    return out


def _damaged_frame(data, size, key):
    """Whether a message begins in the first frame (of `size` bytes) of `data`, which the end of the file cuts or whose
    end is damaged. The whole AES blocks before that decrypt as ever; a part of a block does not, and is left out."""
    flag, rest = data[4], data[5:4 + size]
    if flag & codec.CONTROL:
        return False  # no message, so no token
    if flag & codec.ENCRYPTED and len(rest) < (size - 1) // 16 * 16:
        rest = rest[:len(rest) // 16 * 16]
    message = _open(bytes([flag & ~codec.COMPRESSED]) + rest, key)[2]
    if flag & codec.COMPRESSED:
        return _begins(_inflated_start(message), None)
    return _begins(message, size - 1 - (codec.SIGN_LEN if flag & codec.SIGNED else 0))


def _whole_frame(body, key):
    try:
        flag, _, message = _open(body, key)
    except (Unsure, zlib.error):
        return False
    return bool(flag & codec.CONTROL or wire.try_parse(message))


def disguised(data, key):
    """Whether `data`, the bytes of a file that has not the name of a stream, is a recorded capture (pcap, pcapng) or
    begins with a frame of a game stream: one that opens and is a message, or a control frame. What follows it does not
    matter. A frame that the end of the file cuts, or that does not open or is no message, counts when a message begins
    in it. Without a key, an encrypted frame counts as one. Never raises."""
    if data.startswith(CAPTURES):
        return True
    size = int.from_bytes(data[:4], "big")
    if len(data) < 5 or not 0 < size <= Framing("len:u32be").max_body or data[4] & ~KNOWN_FLAGS:
        return False
    if key is None and data[4] & codec.ENCRYPTED:
        return True
    if size <= len(data) - 4 and _whole_frame(data[4:4 + size], key):
        return True
    try:
        return _damaged_frame(data, size, key)
    except (Unsure, zlib.error):
        return False


def _forms(value):
    """The other spellings of `value` in a text: URL-encoded, JSON-escaped, hex, and base64 of a text that holds it at
    any place (without the characters that its neighbours change)."""
    text = value.decode("latin-1")
    quoted = urllib.parse.quote_from_bytes(value, safe="")
    escaped = json.dumps(text)[1:-1]
    out = {quoted, re.sub("%..", lambda m: m[0].lower(), quoted), urllib.parse.quote_plus(value), escaped,
           escaped.replace("/", "\\/"), value.hex(), value.hex().upper()}
    for before in range(3):
        coded = base64.b64encode(bytes(before) + value).decode()
        coded = coded[(before * 8 + 5) // 6:(before + len(value)) * 8 // 6]
        out |= {coded, coded.replace("+", "-").replace("/", "_")}
    return {form.encode("latin-1") for form in out} - {value, b""}


def _finder(values):
    """A function: a text -> those of `values` that it holds in another form. It looks only at the runs of characters
    that a form can consist of, long enough for one: most of a capture is neither."""
    forms = {form: value for value in values for form in _forms(value)}
    if not forms:
        return lambda text: set()
    chars = b"".join(re.escape(bytes([c])) for c in sorted(set(b"".join(forms))))
    runs = re.compile(b"[" + chars + b"]{%d,}" % min(map(len, forms)))

    def find(text):
        joined = b"\n".join(runs.findall(text))
        return {value for form, value in forms.items() if form in joined} if joined else set()
    return find


def emptied(found, key):
    """The values that cleaning the streams of `found` ({relative path: path}) empties. A stream that cannot be judged
    gives none."""
    values = set()
    for rel, path in found.items():
        if side(rel):
            try:
                values.update(clean(Path(path).read_bytes(), side(rel), key)[1])
            except (Unsure, FileNotFoundError):  # or it went away since the scope was read
                continue
    return values


def holder(values):
    """A function: a text -> whether it holds one of `values`, raw or in one of the forms of _forms()."""
    find = _finder(values)
    return lambda text: any(value in text for value in values) or bool(find(text))


def _is_pack(rel):
    return any(part.startswith("igame") for part in rel.split("/")[:-1])


def check(found, key, private=()):
    """Counts over `found` ({relative path: path}): cleans every stream in memory, then searches the cleaned streams
    (raw and opened) and every other file for the values that were emptied; in the game packs for the value as it is
    only. Game packs are read only when there is a value to look for. `private`: streams that stay here, whose values are
    looked for too."""
    from tools.capture_coverage import classify
    cleaned = blanked = heads = fields_left = 0
    unsure, texts, kinds, values = {}, {}, {}, []
    unframed, words, ports, game_ports = Counter(), Counter(), Counter(), set()
    for rel, path in found.items():
        direction = side(rel)
        if direction is None:
            continue
        data, kinds[rel] = Path(path).read_bytes(), "game"
        of = classify(data, b"", rel.rsplit("/", 1)[-1], None)  # the key is not needed: only its port is read
        texts[rel] = [data]
        try:
            bodies = _split(data)
            new, held = clean(data, direction, key)
            texts[rel] = [new]
            if bodies:
                texts[rel].append(b"\n".join(_open(body, key)[2] for body in _split(new)))
                fields_left += len(clean(new, direction, key)[1])
                game_ports.add(of.port)
        except Unsure as e:
            unsure[rel] = str(e)
            continue
        cleaned += bool(held)
        values += held
        if bodies is None:
            blanked += new != data
            kinds[rel] = of.kind
            unframed[of.kind, of.own] += 1
            ports[of.kind, of.port] += 1
            if of.kind == "http":
                heads += 1
                words.update(word.decode() for word in WORDS if word in new.lower())
    for path in private:
        try:
            values += clean(Path(path).read_bytes(), side(path.name), key)[1]
        except Unsure as e:
            unsure[str(path)] = str(e)
    wanted, find, left, files_left, files, hits, others = set(values), _finder(set(values)), set(), 0, 0, Counter(), 0
    for rel, path in found.items():
        if _is_pack(rel) and rel not in texts and not wanted:
            continue
        files += 1
        parts = texts[rel] if rel in texts else (Path(path).read_bytes(),)
        others += rel not in texts and not _is_pack(rel) and disguised(parts[0], key)
        raw = {value for value in wanted if any(value in part for part in parts)}
        encoded = set() if _is_pack(rel) else set().union(*map(find, parts))
        kind = kinds.get(rel, "file")
        hits.update([(kind, form) for form, some in (("raw", raw), ("encoded", encoded)) if some])
        left |= raw | encoded
        files_left += bool(raw | encoded)
    game_port = Counter()
    for (kind, port), n in ports.items():
        game_port[kind] += n * (port in game_ports)
    return Counts(len(texts), cleaned, len(values), len(wanted), blanked, heads, fields_left, len(left), files_left,
                  files, unsure, unframed, +game_port, hits, words, others)


def _scope(base=None):
    """(folder that holds the work folders, {relative path: path} of the gate scope there), as scripts/pc.py has it."""
    scripts = str(paths.REPO_ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import pc
    import pc_remote
    base = Path(base) if base else pc.mac_base()
    return base, pc_remote.scope_files(base, pc.GATE_INPUTS)[0]


def private_streams(base):
    """The stream files of the live account snapshots (`tools.snapshot`): their logins hold tokens, and they never travel."""
    return [p for p in sorted((base / paths.WORK_DIR_NAME).glob("snapshot/streams/*/*")) if side(p.name)]


def _key(base):
    path = base / paths.WORK_DIR_NAME / "keys" / "request.key"
    return path.read_bytes().strip() if path.is_file() else None


def _print_unsure(reasons):
    for reason, n in sorted(Counter(reasons).items()):
        print(f"  {n} not judged: {reason}", file=sys.stderr)


def _list(counts):
    return ", ".join(f"{name} {n}" for name, n in sorted(counts.items())) or "none"


def cmd_check(base=None):
    base, found = _scope(base)
    c = check(found, _key(base), private_streams(base))
    _print_unsure(c.unsure.values())
    print("not game streams: " + _list({f"{kind}{' to our own server' * own}": n
                                                  for (kind, own), n in c.unframed.items()})
          + f"; on a port of the game: {_list(c.game_port)}")
    print("HTTP heads that name a token field: " + _list(c.words))
    if c.hits:
        print("files with a value: " + _list({f"{kind} {form}": n for (kind, form), n in c.hits.items()}))
    print(f"clean_streams: {c.streams} streams, {c.cleaned} cleaned ({c.fields} fields), {c.blanked} blanked, "
          f"{c.heads} HTTP heads kept, {len(c.unsure)} not judged, "
          f"{c.disguised} under another name; {c.files} files read, {c.files_left} with a value; "
          f"left: {c.fields_left} fields, {c.values_left} of {c.values} values")
    return 1 if c.unsure or c.fields_left or c.values_left or c.words or c.disguised else 0


def cmd_mirror(folder, base=None):
    """Nothing is written unless every stream can be cleaned."""
    folder = paths.ensure_outside_repo(folder)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        print("clean_streams: the folder of a mirror must be new or empty", file=sys.stderr)
        return 2
    base, found = _scope(base)
    key, copies, fields, cleaned, blanked, unsure = _key(base), {}, 0, 0, 0, []
    for rel, path in found.items():
        if side(rel):
            data, mtime = path.read_bytes(), path.stat().st_mtime
            try:
                new, held = clean(data, side(rel), key)
            except Unsure as e:
                unsure.append(str(e))
                continue
            copies[rel] = new, mtime
            cleaned += bool(held)
            blanked += not held and new != data
            fields += len(held)
    if unsure:
        _print_unsure(unsure)
        print(f"clean_streams: nothing written, {len(unsure)} streams not judged", file=sys.stderr)
        return 1
    for rel, (data, mtime) in copies.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        os.utime(target, (mtime, mtime))
    work = folder / paths.WORK_DIR_NAME
    work.mkdir(parents=True, exist_ok=True)
    links = {work / p.name: p for name in LINKS for p in sorted((base / paths.WORK_DIR_NAME).glob(name))}
    if (hot := paths.hotupdate_work_dir(base / paths.WORK_DIR_NAME)).is_dir():
        links[paths.hotupdate_work_dir(work)] = hot
    for link, path in links.items():
        link.symlink_to(path.resolve())
    print(f"clean_streams: {len(copies)} streams written, {cleaned} cleaned ({fields} fields), {blanked} blanked, "
          f"{len(links)} links")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    sub.add_parser("check", help="clean the gate scope in memory and search it for what was emptied; exit 1 when "
                                 "anything is left or a stream cannot be judged")
    sub.add_parser("mirror", help="write cleaned copies of the scope's streams").add_argument("dir", metavar="DIR")
    a = ap.parse_args(argv)
    return cmd_check() if a.verb == "check" else cmd_mirror(a.dir)


if __name__ == "__main__":
    sys.exit(main())
