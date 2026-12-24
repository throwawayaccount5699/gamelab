"""Capture coverage: which frames of the captures in hand decode with no unknown field, and which IDs they carry.

Why: PROTO-8 turns the catalog's status column into a measured fact. This is the measuring library plus
the command (`main`, the catalog comparison, `--update`).

    python -m tools.capture_coverage                          # measure, compare with the catalog, exit 1 on a failure
    python -m tools.capture_coverage --update --as-of DATE    # also write statuses, evidence markers and Totals

Roots are read from the main work folder even when GAMELAB_WORK_DIR points elsewhere (as `tools.check_stage` does):
`captures/streams/*`, `records/sessions/*`, `modes/state/*`. Schema sets: `igame/Pb/igame.pbe` and each distinct
`igame-hotupdate-*/Pb/igame.pbe`. Requests sent by the hosted client count as C->S evidence (the game's own Lua
encodes them).

A frame counts as clean when all six hold (plan, "What decodes with no unknown field means"):
1. its stream splits as `len:u32be` with no bytes left over;
2. `codec.open_body` opens the body (flag, AES, zlib);
3. the protobuf runtime parses it as its channel's envelope: gate `cs.Up` / `cs.Dn` / `push.Push`, world map
   `aoi.Up_Union` / `aoi.Notify_Union` / `aoi.Dn_Union` / `aoi.Push_Union`;
4. the envelope names a message, or is one of three ID-less shapes (refusal, extra-only push, control frame);
5. `gamelab.strict.unknown_sites` finds nothing at any depth;
6. every `bytes` value that has a rule in BYTES_RULES passes it (`gamelab.strict.bytes_sites`).
Open enum numbers and `bytes` values with no rule are counted apart, never failures (strict.py).
shortcut: inner messages add no ID to the rows seen, and their enum numbers are not counted.

Channels (READ IN CODE: transport.md, `gamelab.server.aoi`, `gamelab.server.replay`): a game-framed stream is
`aoi` when its first up frame is the aoi login, any up frame has the notify kind (flag bits 0x06 == 0x02), or any
up frame holds a member only `aoi.Up_Union` has (`_aoi_member`; a capture that starts mid-stream has no login),
else `gate`. Contract, rule `aoi-member` (control frames are skipped):
- members 10 and 12..15 are `aoi.Up_Union` only: READ IN CODE (igame.pbe, both schema sets): cs.Up's members are
  11 (`conn`), 1000 (`bvb`) and 1001 upward;
- an empty member 11 is the aoi heartbeat, never a gate `conn` request: READ IN CODE (the four Lua conn send
  sites, `SendHeart`, `SendAuthentication`, `SendSdkLogin` and `SendLogin` in hu_game_base, each fill a body);
- MEASURED over 105 game connections: it matches the one mid-stream aoi connection (all empty member 11) and changes
  no other.
Connections whose file name holds an own-server address are counted as channel `own`: they must
decode but never add (ID, direction) evidence. TLS, HTTP, other and empty streams are counted, not decoded.

Schema sets: the caller gives several; a folder's set is the largest one under which all its frames are clean
(ASSUMED: captures carry no build marker, plan "Schema per capture"). The counts under every set are kept.

Writes (`--update` only): the catalog doc, whose marker says that a message was decoded (`decoded: yes`), never how often
or in which capture, and `catalog/first-seen.tsv` in the work folder (`--work`, else `gamelab.paths.work_dir()`), which
says for each message in which capture, stream and frame it was first seen, and in how many frames and captures. The second is checked with `ensure_outside_repo()`; the first is not, as it holds no game
data: `--doc` must be the committed `docs/protocol/messages.md` or a path outside the repo (tests use a temporary
file); `main` refuses any other path inside the repo.

Privacy: nothing here keeps a stream file name, an address, a uid or a payload value. An instance is
(folder, leading stream number, direction, frame index); failures carry message names and field numbers only.
"""
import argparse
import hashlib
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

from google.protobuf import message_factory
from google.protobuf.message import DecodeError

from gamelab import paths, strict, wire
from gamelab.framing import FrameError, Framing
from gamelab.server import aoi as aoi_mod
from gamelab.server import codec
from gamelab.server.replay import OWN_SERVER

Classified = namedtuple("Classified", "kind own port")
PoolSet = namedtuple("PoolSet", "name pool size")  # size: number of messages, to prefer the larger set

SHAPES = ("refusal", "extra-only push", "control")
HTTP_TOKENS = (b"GET ", b"POST ", b"PUT ", b"HEAD ", b"DELETE ", b"OPTIONS ", b"PATCH ", b"CONNECT ", b"HTTP/")
NOTIFY_BITS = 0x02
KIND_MASK = 0x06
AOI_ONLY_MEMBERS = (10, 12, 13, 14, 15)  # aoi.Up_Union req members that cs.Up has no field for

ENVELOPES = {  # channel -> kind -> (message name, oneof name)
    "gate": {"req": ("cs.Up", "req"), "reply": ("cs.Dn", "reply"), "push": ("push.Push", "body")},
    "aoi": {"req": ("aoi.Up_Union", "req"), "notify": ("aoi.Notify_Union", "req"),
            "reply": ("aoi.Dn_Union", "reply"), "push": ("aoi.Push_Union", "reply")},
}
BYTES_RULES = {  # (message, field) -> what the bytes hold, for gamelab.strict.bytes_sites
    ("aoi.Action", "details"): ("message", "aoi_client.DetailAction"),
    # the selector's enum members are CachedMsgType_None/Dn/Push = 0/1/2: READ IN CODE (enumx_enumx.proto, both sets)
    ("conn.Dn_CachedMsg", "bin"): ("message_by", "type", {"CachedMsgType_Dn": "cs.Dn", "CachedMsgType_Push": "push.Push"}),
    ("msg.ZoneFog", "fogs"): ("bits", "fogsNum"),
}
AOI_PREFIX = {"req": "aoi", "notify": "aoi-notify", "reply": "aoi-dn", "push": "aoi-push"}


def _split(data):
    """(frames, leftover bytes) of a `len:u32be` stream; frames are bodies. FrameError when the length is absurd."""
    fr = Framing("len:u32be")
    return [b for _, b in fr.feed(data)], fr.pending


def _first_opens(data, key):
    try:
        frames, _ = _split(data)
        if not frames:
            return False
        codec.open_body(frames[0], key)
        return True
    except (FrameError, codec.CodecError):
        return False


def _port(name):
    m = re.search(r"\.(\d+)_(?:up|dn)\.bin$", name)
    return int(m.group(1)) if m else None


def classify(up_bytes, dn_bytes, name, key):
    """`Classified(kind, own, port)`: kind is gate, aoi, tls, http, other, empty or damaged; own is True for a
    connection to our own server (by `name`); port is the server port read from the file name, or None."""
    own = any(s in name for s in OWN_SERVER)
    port = _port(name)
    if not up_bytes and not dn_bytes:
        return Classified("empty", own, port)
    if _first_opens(up_bytes, key) or _first_opens(dn_bytes, key):
        try:
            for data in (up_bytes, dn_bytes):
                frames, left = _split(data)
                if left:
                    return Classified("damaged", own, port)
                for body in frames:
                    codec.open_body(body, key)
        except (FrameError, codec.CodecError):
            return Classified("damaged", own, port)
        return Classified("aoi" if _is_aoi(up_bytes, key) else "gate", own, port)
    for data in (up_bytes, dn_bytes):
        if len(data) >= 2 and 0x14 <= data[0] <= 0x17 and data[1] == 0x03:
            return Classified("tls", own, port)
    for data in (up_bytes, dn_bytes):
        if data.startswith(HTTP_TOKENS):
            return Classified("http", own, port)
    return Classified("other", own, port)


def _is_aoi(up_bytes, key):
    frames, _ = _split(up_bytes)
    for n, body in enumerate(frames):
        flag, _, data = codec.open_body(body, key)
        if flag & codec.CONTROL:
            continue
        if flag & KIND_MASK == NOTIFY_BITS:
            return True
        if n == 0 and aoi_mod.is_aoi(data):
            return True
        if _aoi_member(data):
            return True
    return False


def _aoi_member(data):
    """True if an up frame holds a request only `aoi.Up_Union` has: a member 10, 12..15, or an empty member 11 (the
    heartbeat). cs.Up's members are 11 (`conn.Up_Union`, never empty), 1000 and 1001 upward, so a mid-stream aoi
    connection (no login, no notify) is told from a gate one by its own frames."""
    try:
        return any(n in AOI_ONLY_MEMBERS or (n == 11 and v == b"") for n, _, v in wire.parse(data))
    except wire.WireError:
        return False


def _kind(channel, direction, flag):
    if direction == "up":
        return "notify" if channel == "aoi" and flag & KIND_MASK == NOTIFY_BITS else "req"
    return "push" if flag & KIND_MASK == KIND_MASK else "reply"


def _member(msg, oneof_name):
    """(field descriptor, value) of the member set in the oneof `oneof_name`, or None."""
    oneof = msg.DESCRIPTOR.oneofs_by_name.get(oneof_name)
    which = msg.WhichOneof(oneof_name) if oneof is not None else None
    return (msg.DESCRIPTOR.fields_by_name[which], getattr(msg, which)) if which else None


def ids(msg, channel, kind):
    """The catalog IDs of one parsed frame, as a list; the ID-less shapes come back by name (SHAPES); `[]` means
    the frame names nothing, which is a failure. kind: req, notify, reply, push, or control (msg may be None).
    Gate: `module/action`; `push/n`, plus `push/n/m` when the push's message has a `body` oneof. World map:
    `aoi/n`, `aoi-dn/n`, `aoi-notify/n`, `aoi-push/n`."""
    if kind == "control":
        return ["control"]
    _, oneof = ENVELOPES[channel][kind]
    top = _member(msg, oneof)
    if channel == "aoi":
        return [f"{AOI_PREFIX[kind]}/{top[0].number}"] if top else []
    if kind == "push":
        if top is None:
            return ["extra-only push"] if msg.HasField("extra") else []
        out = [f"push/{top[0].number}"]
        inner = _member(top[1], "body") if top[0].message_type is not None else None
        if inner:
            out.append(f"push/{top[0].number}/{inner[0].number}")
        return out
    if top is None:
        return ["refusal"] if kind == "reply" and msg.HasField("error") else []
    action = _member(top[1], "body")
    return [f"{top[0].number}/{action[0].number}"] if action else []


class Stats:
    """What one folder measured under one schema set."""

    def __init__(self):
        self.channels = {c: Counter() for c in ("gate", "aoi", "own")}  # connections, frames, clean, failure kinds
        self.failures = []   # (kind, stream number, direction, frame index, sites)
        self.ids = {}        # (id, direction) -> {frames, clean, first}; official connections only
        self.shapes = Counter()
        self.enum_values = Counter()   # (message, field, enum) -> values outside the enum
        self.enum_frames = 0
        self.bytes = Counter()   # (site, verdict) -> bytes values; official connections only

    @property
    def clean(self):
        return not any(c["open"] + c["parse"] + c["no ID"] + c["unknown"] + c["bytes"] for c in self.channels.values())

    @property
    def failed_frames(self):
        return sum(c["frames"] - c["clean"] for c in self.channels.values())


class FolderResult:
    def __init__(self, name):
        self.name = name
        self.chosen = None     # name of the chosen set, None when there is no set
        self.stats = {}        # set name -> Stats
        self.fits = False      # True when the chosen set is clean

    @property
    def best(self):
        return self.stats.get(self.chosen)


class Result:
    def __init__(self, set_names):
        self.set_names = list(set_names)
        self.folders = {}
        self.others = Counter()   # (kind, port) -> streams, for tls, http, other, empty
        self.damaged = []         # (folder, stream number)

    def total(self, channel, set_name=None):
        """Sum of one channel's counter over all folders: under each folder's chosen set, or under `set_name`."""
        out = Counter()
        for f in self.folders.values():
            s = f.stats.get(set_name) if set_name else f.best
            if s is not None:
                out.update(s.channels[channel])
        return out

    def ids(self):
        """(id, direction) -> {frames, clean, folders, first}, over each folder's chosen set. `first` is
        (folder, stream number, direction, frame index) in folder, stream and frame order."""
        out = {}
        for f in self.folders.values():
            s = f.best
            for k, v in (s.ids.items() if s else ()):
                o = out.setdefault(k, {"frames": 0, "clean": 0, "folders": set(), "first": None})
                o["frames"] += v["frames"]
                o["clean"] += v["clean"]
                o["folders"].add(f.name)
                if o["first"] is None or v["first"][:2] < o["first"][:2] or (
                        v["first"][:2] == o["first"][:2] and v["first"][3] < o["first"][3]):
                    o["first"] = v["first"]
        return out

    def shapes_total(self):
        """ID-less shapes (SHAPES) seen under each folder's chosen set, as a plain dict."""
        out = Counter()
        for f in self.folders.values():
            out.update(f.best.shapes if f.best else {})
        return dict(out)

    def failures(self):
        return [(f.name, *x) for f in sorted(self.folders.values(), key=lambda f: f.name)
                if f.best for x in f.best.failures]

    def unfit(self):
        return sorted(f.name for f in self.folders.values() if f.chosen is not None and not f.fits)


def _streams(folder):
    """[(file name of the up file, stream number, up bytes, dn bytes)] for the connections in a folder."""
    bases = {}
    for p in Path(folder).iterdir():
        for suf in ("_up.bin", "_dn.bin"):
            if p.name.endswith(suf):
                bases.setdefault(p.name[:-len(suf)], {})[suf] = p
    out = []
    for base in sorted(bases):
        files = bases[base]
        read = lambda s: files[s].read_bytes() if s in files else b""  # noqa: E731
        num = base.split("_")[0]
        out.append((base, int(num) if num.isdigit() else -1, read("_up.bin"), read("_dn.bin")))
    return out


def _frames(up, dn, key):
    """[(direction, index, flag, data, open error)] of a game-framed stream."""
    out = []
    for direction, raw in (("up", up), ("dn", dn)):
        for i, body in enumerate(_split(raw)[0]):
            try:
                flag, _, data = codec.open_body(body, key)
                out.append((direction, i, flag, data, None))
            except codec.CodecError:
                out.append((direction, i, body[:1] and body[0], b"", "open"))
    return out


_classes = {}


def _cls(pool, name):
    k = (id(pool), name)
    if k not in _classes:
        try:
            _classes[k] = (pool, message_factory.GetMessageClass(pool.FindMessageTypeByName(name)))
        except KeyError:
            _classes[k] = (pool, None)
    return _classes[k][1]


def _run_stream(stats, folder, num, channel, official, frames, pool):
    ch = stats.channels["gate" if channel == "gate" and official else "aoi" if channel == "aoi" and official else "own"]
    ch["connections"] += 1
    for direction, i, flag, data, err in frames:
        ch["frames"] += 1
        kinds, sites, msg, found, kind = [], [], None, [], _kind(channel, direction, flag)
        if err:
            kinds.append("open")
        elif flag & codec.CONTROL:
            kind = "control"
        else:
            cls = _cls(pool, ENVELOPES[channel][kind][0])
            try:
                if cls is None:
                    raise DecodeError("message not in this set")
                msg = cls()
                msg.ParseFromString(data)
            except DecodeError:
                kinds.append("parse")
        if not kinds:
            found = ids(msg, channel, kind)
            if not found:
                kinds.append("no ID")
            if msg is not None:
                sites = strict.unknown_sites(msg)
                if sites:
                    kinds.append("unknown")
                enums = strict.open_enum_sites(msg)
                for site in enums:
                    stats.enum_values[site] += 1
                stats.enum_frames += bool(enums)
                bsites = strict.bytes_sites(msg, BYTES_RULES, lambda n: _cls(pool, n))
                for site, verdict, inner in bsites:
                    if official:
                        stats.bytes[(site, verdict)] += 1
                    if verdict == "unknown":
                        sites = sites + [(f"{site}>{name}", nums) for name, nums in inner]
                    elif verdict not in ("clean", "no rule"):
                        sites = sites + [(f"{site}: {verdict}", ())]
                if any(v not in ("clean", "no rule") for _, v, _ in bsites):
                    kinds.append("bytes")
        for k in kinds:
            ch[k] += 1
        if kinds:
            stats.failures.append((kinds[0] if len(kinds) == 1 else "+".join(kinds), num, direction, i, sites))
        else:
            ch["clean"] += 1
        for x in found:
            if x in SHAPES:
                stats.shapes[x] += not kinds
            elif official:   # a frame with an ID counts for it clean or not: promotion needs every one clean
                v = stats.ids.setdefault((x, direction), {"frames": 0, "clean": 0, "first": None})
                v["frames"] += 1
                v["clean"] += not kinds
                if v["first"] is None:
                    v["first"] = (folder, num, direction, i)


def measure(folders, pools, key):
    """Measure folders of `*_up.bin` / `*_dn.bin` streams under `pools`, a list of `PoolSet`. Returns a `Result`."""
    result = Result([p.name for p in pools])
    seen = Counter(Path(f).name for f in folders)
    dups = sorted(n for n, c in seen.items() if c > 1)
    if dups:
        raise ValueError(f"capture folders with the same name under different roots: {', '.join(dups)}")
    for folder in sorted(Path(f) for f in folders):
        fr = result.folders[folder.name] = FolderResult(folder.name)
        game = []
        for name, num, up, dn in _streams(folder):
            c = classify(up, dn, name + "_up.bin", key)
            if c.kind == "damaged":
                result.damaged.append((folder.name, num))
            elif c.kind in ("gate", "aoi"):
                game.append((num, c.kind, not c.own, _frames(up, dn, key)))
            else:
                result.others[(c.kind, c.port)] += 1
        for ps in pools:
            st = fr.stats[ps.name] = Stats()
            for num, channel, official, frames in game:
                _run_stream(st, folder.name, num, channel, official, frames, ps.pool)
        if not pools:
            continue
        fits = [p for p in pools if fr.stats[p.name].clean]
        if fits:
            fr.chosen, fr.fits = max(fits, key=lambda p: p.size).name, True
        else:
            fr.chosen = min(pools, key=lambda p: (fr.stats[p.name].failed_frames, -p.size)).name
    return result


# ---- the command -------------------------------------------------------------------------------------------------

ROOT_PARTS = (("captures", "streams"), ("records", "sessions"), ("modes", "state"))
FIRST_SEEN = ("catalog", "first-seen.tsv")   # in the work folder: it names captures, so it never goes in the catalog
DIRECTION = {"up": "C\u2192S", "dn": "S\u2192C"}


def _n(v):
    return f"{v:,}"


def main_work():
    """The main work folder (beside the checkout), whatever GAMELAB_WORK_DIR says: captures, keys and schemas are read here."""
    return paths.main_checkout().parent / paths.WORK_DIR_NAME


def work_key(work):
    """The request key from `work/keys/request.key` (LD-9), or None."""
    path = Path(work, "keys", "request.key")
    return path.read_bytes().strip() if path.is_file() else None


def skip_reasons(work=None):
    """What the work folder lacks to run the command: no captures, no request key, no igame.pbe (empty if it can run)."""
    work = Path(work) if work else main_work()
    out = []
    if not roots(work):
        out.append(f"no capture folders in {work}")
    if work_key(work) is None:
        out.append("no request key in keys/")
    if not (Path(work, "igame", "Pb", "igame.pbe").is_file() or any(work.glob("igame-hotupdate-*/Pb/igame.pbe"))):
        out.append("no igame.pbe schema set")
    return out


def roots(work):
    return [d for parts in ROOT_PARTS for d in sorted(Path(work, *parts).glob("*")) if d.is_dir()]


def _count_messages(files):
    def walk(m):
        return 1 + sum(walk(n) for n in m.nested_type)
    return sum(walk(m) for f in files for m in f.message_type)


def schema_sets(work):
    """[PoolSet] of the distinct (by sha256) igame.pbe files in `work`, the shipped one first. Names are
    `<folder>:<12-char hash prefix>`; size is the message count."""
    import struct
    from google.protobuf import descriptor_pb2
    from gamelab.client import hosted
    out, seen = [], set()
    paths_ = [Path(work, "igame", "Pb", "igame.pbe")] + sorted(Path(work).glob("igame-hotupdate-*/Pb/igame.pbe"))
    for p in paths_:
        if not p.is_file():
            continue
        data = p.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        pos, files = 0, []
        while pos < len(data):
            n, = struct.unpack_from("<I", data, pos)
            files.extend(descriptor_pb2.FileDescriptorSet.FromString(data[pos + 4:pos + 4 + n]).file)
            pos += 4 + n
        out.append(PoolSet(f"{p.parents[1].name}:{digest[:12]}", hosted.pool_from(p), _count_messages(files)))
    return out


def _doc_direction(id_, direction):
    if direction == "up":
        return DIRECTION["up"]
    return "push" if id_.startswith(("push/", "aoi-push/")) else DIRECTION["dn"]


MARKER = "decoded: yes"   # that, not how often: the catalog is public, the counts go to FIRST_SEEN


def _first_seen(keyed):
    """The text of FIRST_SEEN: one line per message of `keyed` {(ID, direction): what `Result.ids` measured}."""
    out = ["id\tdirection\tcapture\tstream\tside\tframe\tframes\tcaptures"]
    for (id_, direction), v in sorted(keyed.items()):
        folder, num, side, i = v["first"]
        out.append(f"{id_}\t{direction}\t{folder}\t{num:03d}\t{side}\t{i}\t{v['frames']}\t{len(v['folders'])}")
    return "\n".join(out) + "\n"


def _sites(sites):
    return ", ".join(f"{name}[{','.join(map(str, nums))}]" if nums else name for name, nums in sites) or "-"


def main(argv=None):
    from tools import catalog_doc
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--update", action="store_true", help="write statuses, evidence markers and Totals to the catalog")
    ap.add_argument("--as-of", help="YYYY-MM-DD for the Totals paragraph (required with --update)")
    ap.add_argument("--doc", default=str(catalog_doc.DEFAULT_PATH), help="the catalog file (default: the committed one)")
    ap.add_argument("--work", help="the work folder holding the captures and schema sets (default: afk-work/ beside the checkout)")
    a = ap.parse_args(argv)
    if a.update and not a.as_of:
        ap.error("--update needs --as-of YYYY-MM-DD")
    if a.update and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.as_of):
        ap.error("--as-of must be YYYY-MM-DD")

    try:
        strict.require_upb()
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    if a.update:
        try:
            catalog_doc.check_target(a.doc)
            first_seen = paths.ensure_outside_repo(Path(a.work or paths.work_dir(), *FIRST_SEEN))
        except ValueError as e:
            ap.error(str(e))
    work = Path(a.work) if a.work else main_work()
    folders = roots(work)
    if not folders:
        print(f"no captures: {work} holds no capture folders", file=sys.stderr)
        return 1
    key = work_key(work)
    if key is None:
        print("no request key in the work folder's keys/ (LD-9)", file=sys.stderr)
        return 1
    sets = schema_sets(work)
    if not sets:
        print(f"no schema sets: {work} holds no igame.pbe", file=sys.stderr)
        return 1

    try:
        r = measure(folders, sets, key)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    gate, aoi, own = r.total("gate"), r.total("aoi"), r.total("own")

    def frames_line(label, c, suffix):
        print(f"{label}: {_n(c['connections'])} connections, {_n(c['clean'])} of {_n(c['frames'])} {suffix}")

    frames_line("gate", gate, "frames decode with no unknown field")
    frames_line("aoi", aoi, "frames decode with no unknown field")
    frames_line("own server (not evidence)", own, "frames decode")
    for f in sorted(r.folders.values(), key=lambda f: f.name):
        s = f.best
        if s is None:
            continue
        cols = ", ".join(f"{c} {s.channels[c]['connections']} conn {s.channels[c]['clean']}/{s.channels[c]['frames']}"
                         for c in ("gate", "aoi", "own") if s.channels[c]["connections"])
        print(f"  {f.name}: {cols or 'no game streams'}; set {f.chosen}{'' if f.fits else ' (NO SET FITS)'}")

    seen = r.ids()
    keyed = {(i, _doc_direction(i, d)): v for (i, d), v in seen.items()}
    n_aoi = sum(1 for (i, _) in keyed if i.startswith("aoi"))
    text = Path(a.doc).read_text(encoding="utf-8")
    by_key = {(x.id, x.direction): x for x in catalog_doc.rows(text)}
    missing = sorted(k for k in keyed if k not in by_key)
    print(f"rows seen: {_n(len(keyed))} ({_n(len(keyed) - n_aoi)} gate, {_n(n_aoi)} aoi); "
          f"IDs not in the catalog: {_n(len(missing))}")
    for i, d in missing:
        print(f"  not in the catalog: {i} {d}")

    promote = {k: MARKER for k, v in keyed.items() if k in by_key and v["clean"] == v["frames"]}
    behind = [k for k in promote if by_key[k].status in ("SEEN", "SCHEMA")]
    absent = [k for k, x in by_key.items() if x.status == "DECODED" and k not in keyed]
    print(f"catalog: {_n(len(behind))} rows behind")
    print(f"catalog: {_n(len(absent))} DECODED rows not in these captures")

    if sets[0].name.startswith("igame:"):
        g = r.total("gate", sets[0].name)
        print(f"control: shipped schemas leave {_n(g['frames'] - g['clean'])} gate frames with unknown fields")
    enum = Counter()
    for f in r.folders.values():
        if f.best:
            enum.update(f.best.enum_values)
    n_frames = sum(f.best.enum_frames for f in r.folders.values() if f.best)
    print(f"enum numbers outside the schema: {_n(sum(enum.values()))} occurrences in {_n(n_frames)} frames "
          f"({len(enum)} sites, {len({e for _, _, e in enum})} enum)")
    for (m, fld, e), n in sorted(enum.items()):
        print(f"  {m}.{fld} ({e}): {_n(n)} occurrences")
    bytes_c = Counter()
    for f in r.folders.values():
        if f.best:
            bytes_c.update(f.best.bytes)
    total = sum(bytes_c.values())
    clean = sum(n for (_, v), n in bytes_c.items() if v == "clean")
    norule = sum(n for (_, v), n in bytes_c.items() if v == "no rule")
    print(f"bytes values: {_n(clean)} of {_n(total)} decode clean ({_n(norule)} with no rule, {_n(total - clean - norule)} failing)")
    for site in sorted({s_ for s_, _ in bytes_c}):
        per = {v: n for (s_, v), n in bytes_c.items() if s_ == site}
        line = f"  {site}: {_n(per.get('clean', 0))} of {_n(sum(per.values()))}"
        rest = sorted((v, n) for v, n in per.items() if v != "clean")
        if rest:
            line += " (" + ", ".join(f"{_n(n)} {v}" for v, n in rest) + ")"
        print(line)
    shapes = r.shapes_total()
    if shapes:
        print("ID-less shapes: " + ", ".join(f"{_n(n)} {k}" for k, n in sorted(shapes.items())))
    names = {"tls": "TLS", "http": "HTTP", "other": "other binary", "empty": "empty"}
    parts = []
    for kind in ("tls", "http", "other", "empty"):
        n = sum(v for (k, _), v in r.others.items() if k == kind)
        ports = sorted({p for (k, p), v in r.others.items() if k == kind and p is not None})
        extra = f" (port {', '.join(map(str, ports))})" if kind == "other" and ports else ""
        parts.append(f"{_n(n)} {names[kind]}{extra}")
    print(f"other streams: {', '.join(parts)}; damaged game streams: {_n(len(r.damaged))}")

    for folder, num in r.damaged:
        print(f"  DAMAGED: {folder} stream {num:03d}")
    for folder, kind, num, direction, i, sites in r.failures():
        print(f"  FAIL: {folder} {num:03d} {direction} #{i}: {kind} {_sites(sites)}")
    for name in r.unfit():
        print(f"  no schema set fits: {name}")
    bad = bool(r.damaged or r.failures() or r.unfit() or missing)

    if a.update:
        if bad:
            print("not updating: a failure exists", file=sys.stderr)
            return 1
        promoted = catalog_doc.promote(text, promote)
        new = catalog_doc.set_totals(promoted, catalog_doc.counts(catalog_doc.rows(promoted)), a.as_of)
        changed = sum(1 for x, y in zip(text.split("\n"), new.split("\n")) if x != y and x.startswith("| `"))
        if new != text:
            with open(a.doc, "w", encoding="utf-8", newline="\n") as f:
                f.write(new)
        first_seen.parent.mkdir(parents=True, exist_ok=True)
        with open(first_seen, "w", encoding="utf-8", newline="\n") as f:
            f.write(_first_seen(keyed))
        print(f"update: {_n(changed)} rows changed; first seen: {first_seen}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
