"""Replay the battles in a captured gate session through the hosted engine and count how many reproduce (SIM-2).

    GAMELAB_WORK_DIR=<work folder whose igame/ is the pack the battles ran on> \\
        python -m tools.replay_battles <gate _dn.bin stream> [...] [--save] [--current-only] [--units] [--deep]

Why: the SIM goal is "given recorded battle inputs, reproduce the recorded outcome". The server's replies carry
both. Every reply message that holds a `msg.BtData` (the battle input: mode, seed, group, both sides) next to a
`msg.BtOutput` (the server's result: winner, damage, seconds, per-round results) is a recorded battle. That covers
`cs_common.Dn_AutoBattle`, `Dn_EndBattle`, `Dn_TeamAutoBattle` and `msg.BtRecord`, wherever a module wraps them.
Each one is rebuilt as the `msg.BtMsg` the server's verifier runs (data, plus the round inputs that BtOutput
echoes in `rounds[].Input`), run through `gamelab.sim.host` (the game's own battle Lua), and compared on result,
damage, battle seconds, and each round's result and damage. Exact equality only. It also prints how many A* open
lists of 24 or more nodes the runtimes sorted (SIM-8: where the host's stable sort is a shortcut).

Every capture at once (SIM-12): `--captures` walks `--root` (default WORK/captures/streams of the main work folder),
takes each official gate connection (own-server streams are never replayed; they are opened only to classify them), and replays all their battles. A damaged
official stream, no gate stream, or a gate stream that fails to read stops the run with a one-line message. Run it
once per pack, each on its own work folder; `python -m tools.replay_all` does that and prints one total
(`--pack NAME` selects a pack's battles, `GAMELAB_WORK_DIR` the pack's folder).

A stream number is -1 when a file name has no leading digits, so two such streams of one folder would share a tag.

Streams come from `tools.pcap_streams` on an own-session capture (`tools.emu capture`, PROTO-5); frames are opened
with the LD-9 key, and replies are parsed with the game's own `cs.Dn` / `push.Push` from the work folder's schemas.
Run it with the work folder whose `igame/` is the pack the client ran: on a device that is the hot update (LD-12).
`btSvrVersion` (in BtOutput) says which battle-server version produced a result. A battle reproduces on the
pack of its version: run with that pack's work folder and `--bt-version V` (repeatable; only those versions are
played and counted; SIM-11). The report counts versions apart.
When the pack has the client's startup hotfix file (`gamelab.hotfix`), the battles of the file's version label play with
it and the others without, each kind in a runtime of its own; a line then says in how many battles the engine's version
label equals the server's (SIM-22).
`--current-only` counts only the most common version in the capture. `--units` lists, for each battle that differs,
the units whose end state (hp%, mp%, damage dealt, heal done; BtOutputRound selfDyns / oppoDyns) differs, which
narrows down where a battle went its own way. `--save` writes each battle (a BtMsg with the
server's output) to WORK/battles/<stream>/<frame>-<n>.pb, n counting the battles within one frame. Prints counts and per-battle lines with no player data.
The line `D of M recorded battles equal in every number (L numbers compared)` counts the exact battles whose whole
output message equals the server's, field by field (SIM-19). Two fields have a rule of their own, "version label" and
"control": see `deep_diffs`. Only counts are printed without `--deep`, which lists the differing numbers.
"""
import argparse
import gc
import hashlib
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix, packs  # noqa: E402
from gamelab.framing import Framing  # noqa: E402
from gamelab.paths import work_dir  # noqa: E402
from gamelab.server import codec  # noqa: E402

PUSH = 0x06


def message_fields(desc):
    """The fields of a message type that a walk goes down: the ones that hold a message and are no map."""
    return [f for f in desc.fields if f.message_type is not None and not f.message_type.GetOptions().map_entry]


def can_hold(desc, key, hit, _known={}):
    """Whether a message of type `desc`, or a message below one, can be of a type that `hit` is true for. Read from the
    schemas, once per type and `key` (a name for `hit`).

    Why: a walk of every reply for the few messages of one type went into every field of every message. MEASURED on
    the captures of this build (1,969 reply streams): 451,170 calls of `find_battles`, 58% of the time of
    `tools.lineup.scan_captures`; most replies have no field that leads to a battle, by their type."""
    got = _known.get((desc, key))
    if got is None:
        below, todo = {}, [desc]
        while todo:
            d = todo.pop()
            if d not in below:
                below[d] = [f.message_type for f in message_fields(d)]
                todo += below[d]
        yes, grew = {d for d in below if hit(d)}, True
        while grew:
            grew = False
            for d, kids in below.items():
                if d not in yes and any(k in yes for k in kids):
                    yes.add(d)
                    grew = True
        for d in below:  # each type below `desc` has all that is below it in `below` too, so its answer is final
            _known[(d, key)] = d in yes
        got = _known[(desc, key)]
    return got


def _battle_fields(desc):
    """(name of the BtData field, name of the BtOutput field) when the type has both as singular fields, else None."""
    fields = {f.message_type.full_name: f for f in desc.fields
              if f.message_type is not None and f.label != f.LABEL_REPEATED}
    d, o = fields.get("msg.BtData"), fields.get("msg.BtOutput")
    return (d.name, o.name) if d and o else None


def _battle_plan(desc, _plans={}):
    """(the type's own battle fields or None, {number of a field that can lead to a battle: whether it is repeated})."""
    plan = _plans.get(desc)
    if plan is None:
        down = {f.number: f.label == f.LABEL_REPEATED for f in message_fields(desc)
                if can_hold(f.message_type, "battle", _battle_fields)}
        plan = _plans[desc] = (_battle_fields(desc), down)
    return plan


def find_battles(m, path=""):
    """(path, BtData, BtOutput) for every sub-message of m that has both set as singular fields."""
    own, down = _battle_plan(m.DESCRIPTOR)
    if own and m.HasField(own[0]) and m.HasField(own[1]):
        yield path, getattr(m, own[0]), getattr(m, own[1])
    if not down:
        return
    for f, v in m.ListFields():
        repeated = down.get(f.number)
        if repeated is None:
            continue
        for i, x in enumerate(v if repeated else [v]):
            yield from find_battles(x, f"{path}.{f.name}" + (f"[{i}]" if repeated else ""))


def battle_msg(bt_msg_cls, data, output):
    """The BtMsg the verifier runs: the input data and the round inputs BtOutput echoes."""
    msg = bt_msg_cls()
    msg.data.CopyFrom(data)
    for r in output.rounds:
        msg.input.rounds.add().CopyFrom(r.Input)
    return msg


def outcome_of_proto(o):
    return (o.result, o.damage, o.battleSecs, [(r.result, r.damage) for r in o.rounds])


def outcome_of_engine(out):
    """The same tuple from the engine's BtOutput (Lua table as Python; absent proto3 fields read as 0)."""
    return (out.get("result", 0), out.get("damage", 0), out.get("battleSecs", 0),
            [(r.get("result", 0), r.get("damage", 0)) for r in out.get("rounds", [])])


def unit_key(k):
    """A msg.UnitKey (message or the engine's dict) as a short comparable string: kind and ids."""
    if not isinstance(k, dict):
        from google.protobuf import json_format
        k = json_format.MessageToDict(k, preserving_proto_field_name=True)
    kind = next(iter(k), "?")
    v = k.get(kind)
    if not isinstance(v, dict):  # a scalar key (staticUnitID, duelHeroCard)
        return f"{kind}:{v}"
    if "hid" in v or "tid" in v:
        return f"{kind}:{v.get('hid', v.get('tid'))}"
    # monster: every scalar field, defaults (0) left out on both sides: the server's message omits them, the engine's
    # table (host.lua_shape) has them
    return f"{kind}:" + "/".join(f"{f}={x}" for f, x in sorted(v.items()) if not isinstance(x, dict) and x)


def unit_diffs(out, o):
    """Per round and side, the units whose end state differs: (round, side, unit, engine, server) with each state
    (hpPct, mpPct, damage, heal). Units only one side reports are listed with None for the other, also in a round
    only one side has."""
    from itertools import zip_longest
    rows = []
    for r_i, (er, sr) in enumerate(zip_longest(out.get("rounds", []), list(o.rounds)), 1):
        for side in ("selfDyns", "oppoDyns"):
            srv = {unit_key(x.unitKey): (x.dyn.pct.hpPct, x.dyn.pct.mpPct, x.stat.damage, x.stat.heal)
                   for x in (getattr(sr, side) if sr is not None else [])}
            eng = {}
            for x in (er or {}).get(side, []):
                pct, st = (x.get("dyn") or {}).get("pct") or {}, x.get("stat") or {}
                eng[unit_key(x.get("unitKey") or {})] = (pct.get("hpPct", 0), pct.get("mpPct", 0),
                                                         st.get("damage", 0), st.get("heal", 0))
            for u in sorted(set(srv) | set(eng)):
                if srv.get(u) != eng.get(u):
                    rows.append((r_i, side, u, eng.get(u), srv.get(u)))
    return rows


def _is_default(v):
    """Whether v is what an unset proto3 field reads as: None, 0, False, an empty text or list, or a dict of defaults."""
    if isinstance(v, dict):
        return all(_is_default(x) for x in v.values())
    if isinstance(v, (int, float)):
        return v == 0
    return v is None or (isinstance(v, (list, tuple, str, bytes)) and len(v) == 0)


def deep_diffs(out, want):
    """Every number of the battle output compared: `(leaves, diffs)`, the count of leaves compared and a list of
    `(path, engine value, server value)` in walk order. `out` is the engine's output (`host.run`), `want` the server's
    message as `host.lua_shape` gives it. An absent value equals its type's default; lists compare by position.

    Two fields have a rule of their own:
    - version label: `btSvrVersion` is left out, the engine writes its pack's `ed.battleCheckVersion` there
      (docs/sim/rules.md "Every-number verdict");
    - control: left out while the engine's value is absent, the verifier path (`ed.RunBattleLogically`) never assigns it.

    shortcut: a sub-message that is set but holds only defaults equals an absent one."""
    leaves, diffs = 0, []

    def walk(a, b, path):
        nonlocal leaves
        for kind, empty in ((dict, {}), ((list, tuple), [])):
            if not isinstance(a, kind) and not isinstance(b, kind):
                continue
            if any(not isinstance(x, kind) and not _is_default(x) for x in (a, b)):
                leaves += 1
                diffs.append((path, a, b))
                return
            a, b = (x if isinstance(x, kind) else empty for x in (a, b))
            if kind is dict:
                for k in sorted(set(a) | set(b), key=str):
                    walk(a.get(k), b.get(k), f"{path}.{k}" if path else str(k))
                return
            if len(a) != len(b):
                diffs.append((path + ".len", len(a), len(b)))
            for i in range(max(len(a), len(b))):
                walk(a[i] if i < len(a) else None, b[i] if i < len(b) else None, f"{path}[{i}]")
            return
        if path == "btSvrVersion" or (path == "control" and _is_default(a)):
            return
        leaves += 1
        if a != b and not (_is_default(a) and _is_default(b)):
            diffs.append((path, a, b))

    walk(out, want, "")
    return leaves, diffs


def capture_streams(root, key):
    """Every official gate connection under `root` (SIM-12): `(streams, counts, other_ports, damaged)`.

    streams: (folder name, stream number, Path of the connection's `_dn.bin`, which may not exist) in folder-name
    then stream order. counts: connections by kind (gate, aoi, tls, http, other, empty, damaged), with every
    connection to our own server under "own server" whatever its kind. other_ports: sorted ports of official
    `other` connections. damaged: (folder name, stream number) of official damaged connections."""
    from tools import capture_coverage as cc
    streams, damaged, ports, counts = [], [], set(), Counter()
    for folder in sorted(p for p in Path(root).iterdir() if p.is_dir()):
        try:
            conns = cc._streams(folder)
        except OSError as e:
            sys.exit(f"--captures: reading folder {folder.name} failed: {type(e).__name__}")
        for base, num, up, dn in conns:
            try:
                c = cc.classify(up, dn, base + "_up.bin", key)
            except Exception as e:  # named, never swallowed: the run stops
                sys.exit(f"--captures: classifying {folder.name} {num:03d} failed: {type(e).__name__}")
            if c.own:
                counts["own server"] += 1
                continue
            counts[c.kind] += 1
            if c.kind == "gate":
                streams.append((folder.name, num, folder / (base + "_dn.bin")))
            elif c.kind == "damaged":
                damaged.append((folder.name, num))
            elif c.kind == "other":
                ports.add(c.port)
    return streams, counts, sorted(ports), damaged


def battle_digest(d, o):
    """sha256 hex of a battle's BtData and BtOutput, serialized deterministically."""
    return hashlib.sha256(d.SerializeToString(deterministic=True) + b"\0" + o.SerializeToString(deterministic=True)).hexdigest()


def battles_in(stream, pool, key):
    """(frame index, path, BtData, BtOutput) for each recorded battle in one downstream gate stream."""
    from google.protobuf import message_factory
    dn = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Dn"))
    push = message_factory.GetMessageClass(pool.FindMessageTypeByName("push.Push"))
    for i, (_, body) in enumerate(Framing("len:u32be").feed(Path(stream).read_bytes())):
        flag, _, data = codec.open_body(body, key)
        m = (push if flag & PUSH == PUSH else dn).FromString(data)
        for path, d, o in find_battles(m):
            yield i, path, d, o


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("streams", nargs="*", help="downstream (_dn.bin) gate streams from tools.pcap_streams")
    ap.add_argument("--captures", action="store_true",
                    help="replay every official gate stream under --root (SIM-12) instead of listed streams")
    ap.add_argument("--root", type=Path, metavar="DIR",
                    help="with --captures: the folder of capture folders (default: WORK/captures/streams of the "
                         "main work folder)")
    ap.add_argument("--save", action="store_true", help="write each battle to WORK/battles/<stream>/<frame>-<n>.pb")
    ap.add_argument("--current-only", action="store_true", help="only the capture's most common btSvrVersion")
    ap.add_argument("--bt-version", type=int, action="append", metavar="V",
                    help="only battles whose btSvrVersion is V (repeatable); not with --current-only")
    ap.add_argument("--exclude-bt-version", type=int, action="append", metavar="V",
                    help="drop battles whose btSvrVersion is V (repeatable); not with --bt-version or --current-only")
    ap.add_argument("--pack", choices=packs.names(), metavar="NAME",
                    help="only the battles gamelab.packs maps to pack NAME; it selects battles and does not choose "
                         "the folder: set GAMELAB_WORK_DIR to that pack's work folder; not with --bt-version, "
                         "--exclude-bt-version or --current-only")
    ap.add_argument("--main", type=Path, metavar="DIR",
                    help="with --pack: the main work folder whose packs/ says which pack plays a version (default: the one "
                         "GAMELAB_WORK_DIR belongs to)")
    ap.add_argument("--units", action="store_true",
                    help="for each battle that differs, list the units whose end state (hp%%, mp%%, damage, heal) "
                         "differs from the server's")
    ap.add_argument("--deep", action="store_true",
                    help="for each battle whose numbers differ, list the differing numbers")
    ap.add_argument("--natives", choices=("host", "device"), default="host",
                    help="host: the Lua originals and the host's stand-ins (default); device: the Android "
                         "libigame.so's own natives under emulation (SIM-10; read from the APK, see gamelab.sim.native)")
    args = ap.parse_args(argv)
    if args.captures and args.streams:
        ap.error("--captures replaces the listed streams: give one or the other")
    if not args.captures and not args.streams:
        ap.error("give gate streams, or --captures")
    if args.root is not None and not args.captures:
        ap.error("--root needs --captures")
    if args.save and args.captures:
        ap.error("--save cannot be combined with --captures")
    if args.bt_version and args.current_only:
        ap.error("--bt-version and --current-only cannot be combined")
    if args.exclude_bt_version and (args.bt_version or args.current_only):
        ap.error("--exclude-bt-version cannot be combined with --bt-version or --current-only")
    if args.pack and (args.bt_version or args.exclude_bt_version or args.current_only):
        ap.error("--pack cannot be combined with --bt-version, --exclude-bt-version or --current-only")
    from google.protobuf import message_factory
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    if args.natives == "device":
        from gamelab.sim import native
        if not native.available("android"):
            sys.exit("--natives device needs the Android APK with libigame.so: set GAMELAB_NATIVE_APK or put "
                     "split_config.arm64_v8a.apk under WORK/apk-x (see gamelab.sim.native.binary_path)")
        print("natives: device")
    pool, key = host.pool(), codec.request_key()
    bt_msg_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg"))
    tags, lines = {}, []  # captures mode: "folder num" of each stream path, and the lines to print after the counts
    if args.captures:
        from tools import capture_coverage as cc
        root = args.root if args.root is not None else cc.main_work() / "captures" / "streams"
        if not root.is_dir():
            sys.exit(f"--captures: {root} is not a folder of capture folders")
        if key is None:
            sys.exit("--captures: no request key (codec.request_key() found none in WORK/keys)")
        gate, counts, ports, damaged = capture_streams(root, key)
        if damaged:
            sys.exit("--captures: damaged official streams (cut mid-frame or not opening): "
                     + ", ".join(f"{f} {n:03d}" for f, n in damaged))
        if not gate:
            sys.exit(f"--captures: no official gate connection under {root}")
        found, held = [], []
        for folder, num, dn in gate:
            tag = f"{folder} {num:03d}"
            tags[dn] = tag
            try:
                mine = [(dn, *b) for b in battles_in(dn, pool, key)] if dn.is_file() else []
            except Exception as e:  # named, never swallowed: the run stops
                sys.exit(f"--captures: reading {tag} failed: {type(e).__name__}")
            found += mine
            if mine:
                held.append(f"  {tag}: {len(mine)} battles")
        folders = sum(1 for p in root.iterdir() if p.is_dir())
        print(f"captures: {folders} folders, {sum(counts.values())} connections: gate {counts['gate']}, "
              f"own server {counts['own server']}, aoi {counts['aoi']}, tls {counts['tls']}, http {counts['http']}, "
              f"other {counts['other']} (ports {ports}), empty {counts['empty']}")
        for line in held:
            print(line)
        print(f"gate streams with battles: {len(held)} of {counts['gate']}; battles {len(found)} "
              f"({len({battle_digest(b[-2], b[-1]) for b in found})} distinct)")
    else:
        found = [(Path(s), *b) for s in args.streams for b in battles_in(s, pool, key)]
    versions = Counter(o.btSvrVersion for *_, o in found)
    current = versions.most_common(1)[0][0] if versions else None
    # the n of --save's <frame>-<n>.pb counts the battles of a frame before any filter
    in_frame, numbered = Counter(), []
    for b in found:
        numbered.append((*b, in_frame[(b[0], b[1])]))
        in_frame[(b[0], b[1])] += 1
    found = numbered
    enumerated_n = len(found)
    enumerated_modes = Counter(b[3].mode for b in found)
    if args.current_only:
        found = [b for b in found if b[-2].btSvrVersion == current]
    if args.bt_version:
        absent = sorted(set(args.bt_version) - set(versions))
        if absent:
            sys.exit(f"no battle with btSvrVersion {absent} in the streams; versions present: {sorted(versions)}")
        found = [b for b in found if b[-2].btSvrVersion in args.bt_version]
    if args.exclude_bt_version:
        absent = sorted(set(args.exclude_bt_version) - set(versions))
        if absent:
            sys.exit(f"no battle with btSvrVersion {absent} in the streams; versions present: {sorted(versions)}")
        if not set(versions) - set(args.exclude_bt_version):
            sys.exit(f"no battle is left after excluding btSvrVersion {sorted(set(args.exclude_bt_version))}; "
                     f"versions present: {sorted(versions)}")
        found = [b for b in found if b[-2].btSvrVersion not in args.exclude_bt_version]
    if args.pack:
        found = [b for b in found if packs.pack_of(b[-2].btSvrVersion, args.main) == args.pack]
    print(f"{len(found)} recorded battles; btSvrVersion counts {dict(versions)}; current {current}")
    per_version, per_kind, per_mode, luas = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter), {}
    big, devices, t0, errors = 0, [], time.monotonic(), Counter()
    deep_n = leaf_n = label_n = 0
    with_file = hotfix.versions(work_dir())
    for stream, i, path, d, o, n in found:
        msg = battle_msg(bt_msg_cls, d, o)
        if args.save:
            dest = work_dir("battles") / stream.stem / f"{i:05d}-{n:02d}.pb"
            dest.parent.mkdir(parents=True, exist_ok=True)
            full = type(msg).FromString(msg.SerializeToString())
            full.output.CopyFrom(o)
            dest.write_bytes(full.SerializeToString())
        mode = with_file.mode(o.btSvrVersion)
        if mode not in luas:
            lua = host.new_runtime(hotfix=mode)
            if args.natives == "device":
                devices.append(native.load_device(lua))
            else:
                host.load(lua)
            luas[mode] = lua
        lua = luas[mode]
        leaves, diffs = 0, None
        try:
            out = host.run(lua, host.lua_shape(msg))
            got = outcome_of_engine(out)
            leaves, diffs = deep_diffs(out, host.lua_shape(o))
            verdict = "match" if got == outcome_of_proto(o) else "differ"
            label_n += out.get("btSvrVersion", 0) == o.btSvrVersion
        except Exception as e:  # a Lua error leaves the engine mid-battle: start a new runtime
            big += host.astar_big_sorts(lua)  # read it before the runtime is dropped
            verdict, got = "error", str(e)[:120]
            del luas[mode]
            errors[got] += 1
        kind = path.split(".")[1] + "." + path.split(".")[2] if path.count(".") >= 2 else path
        per_version[o.btSvrVersion][verdict] += 1
        per_kind[kind][verdict] += 1
        per_mode[d.mode][verdict] += 1
        deep_n += verdict == "match" and not diffs
        leaf_n += leaves
        unequal = verdict == "match" and bool(diffs)
        print(f"  {tags[stream] + ' ' if tags else ''}#{i} {kind} mode {d.mode} v{o.btSvrVersion}: {verdict}"
              + (f", {len(diffs)} numbers differ" if unequal else "")
              + (f" ({got})" if verdict == "error" and args.natives == "device" else ""))
        if args.units and (verdict == "differ" or unequal):
            for r_i, side, u, e, sv in unit_diffs(out, o):
                print(f"      round {r_i} {side} {u}: engine {e}, server {sv}")
        if args.deep and diffs:
            for where, e, sv in diffs[:40]:
                print(f"      {where}: engine {e!r}, server {sv!r}")
            if len(diffs) > 40:
                print(f"      +{len(diffs) - 40} more")
    for title, table in (("by btSvrVersion", per_version), ("by message", per_kind), ("by mode", per_mode)):
        print(title)
        for k in sorted(table):
            c = table[k]
            print(f"  {k}: {c['match']} of {sum(c.values())} reproduce exactly"
                  + (f" ({c['error']} errors)" if c["error"] else ""))
        if title == "by mode":  # every enumerated battle's mode, so a pack that is not played still gets its rows (SIM-17)
            print(f"enumerated by mode {dict(sorted(enumerated_modes.items()))}")
    total = sum(sum(c.values()) for c in per_version.values())
    print(f"{sum(c['match'] for c in per_version.values())} of {total} recorded battles reproduce exactly")
    print(f"{deep_n} of {total} recorded battles equal in every number ({leaf_n} numbers compared)")
    if args.captures:
        left = versions - Counter(v for v, c in per_version.items() for _ in range(sum(c.values())))
        print(f"played {total} of {enumerated_n} enumerated battles; not played {enumerated_n - total}"
              + (f" (btSvrVersion {dict(sorted(left.items()))})" if enumerated_n > total else ""))
    if with_file.label is not None:
        print(f"hotfix file: plays the battles of btSvrVersion {with_file.label}; version label equal {label_n} of {total}")
    print(f"open lists of 24 or more nodes: {big + sum(map(host.astar_big_sorts, luas.values()))}")
    if args.natives == "device":
        names = sorted({n for d in devices for n in d.unregistered})
        print(f"unregistered names the Lua read: {len(names)} {names}; wall time {time.monotonic() - t0:.0f} s")
        print(f"native log calls: {sum(d.machine.log_calls for d in devices)}; "
              f"registry writes: {sum(d.machine.registry_writes for d in devices)}")
        if devices:
            print(f"library sha256 {devices[0].library}; globals registered: {devices[0].registered}")
        for msg_, n in errors.most_common():
            print(f"  {n} x {msg_}")
        # release the Lua runtimes before the machines: their finalisers must not reach a freed emulator
        for d in devices:
            d.close()
        lua = None
        luas.clear()
        gc.collect()
        devices.clear()
    return 0


if __name__ == "__main__":
    sys.exit(main())
