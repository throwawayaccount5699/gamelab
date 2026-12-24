"""Which actions of the protocol carry a battle, and in what role (PROTO-11).

Why: the battle simulator needs to know which requests start or end a battle and which replies and pushes carry its
data, per mode. The schemas answer the first half: `cs.Up`, `cs.Dn` and `push.Push` list every action (tools.catalog,
PROTO-4), and a message's field types say which battle types it holds. READ IN CODE (schemas in WORK/protos, the
shared battle messages are in `cs_common`, each feature's union refers to them).

    python -m tools.battle_catalog actions [WORK/protos]

prints one line per action whose payload reaches a battle type, `ID dir module.action role types`, sorted by ID,
then a summary. Roles are read off the types, not the names (a name match would be ASSUMED):

- C->S `end` if the payload reaches `BtEndBattleRound`, or `BtOutput` without `BtArg`; else `start` if it reaches
  `BtArg` or `BtField`; else `other`.
- C->S actions of the `gm` module (developer commands) are `other` whatever they reach (maintainer decision
  2026-12-16: `gm.setBtRecordRecommend` carries a `BtMsg` but starts no battle).
- S->C and push: `record` if it reaches `BtRecord`; else `whole` if `BtMsg`; else `data+output` (both `BtData` and
  `BtOutput`); else `data`; else `output` (only when it reaches `BtOutput`); else `other`.

    python -m tools.battle_catalog measured [--root DIR]    # BtData in the official captures, by action and mode
    python -m tools.battle_catalog tables [--all-columns]   # config columns that hold BattleGroup ids, by mode

`measured` reads every official gate stream (own-server streams are never read) and counts each `msg.BtData` by the
module and action field it arrived under and its `mode`; it also checks `BtData.mode` against the config's
`BattleGroup.Mode(groupID)` in the hosted engine. `tables` walks every config table in the hosted runtime and
prints the columns whose name looks like a battle group (`Battle...Group`, case-insensitive) and whose integer values are
`BattleGroup` ids, with the mode of each. Both run on the hot-update pack when GAMELAB_WORK_DIR is unset, as
tools.recheck does (LD-12).

    python -m tools.battle_catalog rows --protos DIR [--root DIR]   # the table rows of docs/protocol/battles.md
    python -m tools.battle_catalog check [DOC] [--protos DIR]       # the doc against itself and the schemas

`rows` prints one row per `enumx.BattleMode` member. Its Evidence names the messages that carried a mode, not how often:
the doc is public, so the counts go to `catalog/battle-seen.tsv` in the work folder. `check` is the structural test of the committed doc.

The `gm` rule (maintainer decision 2026-12-16): the module's actions are developer commands, so every C->S action of
`gm` is `other`. Two of them reach battle types, `gm.setBtRecordRecommend` (a `BtMsg`) and
`gm.delayDisasterAutoBattle` (`BtArg`, `BtField`). On the hot-update schemas (1463096) C->S therefore reads
start 61, end 35, other 2 (98 actions). The plan's table, start 62 and other 1, missed the second one.

shortcut: the role rule is a type heuristic, not a measurement of what the client sends. A push is listed once, by its
`push.Push` body field, whatever the module message inside it holds (the inner `push/<n>/<m>` rows are not listed).
"""
import argparse
import os
import re
import sys
from collections import Counter
from pathlib import Path

from tools import catalog
from gamelab.paths import ensure_outside_repo, work_dir

KEYS = ("BtData", "BtOutput", "BtMsg", "BtRecord", "BtArg", "BtField", "BtEndBattleRound")
KEY_TYPES = {f"msg.{k}": k for k in KEYS}


def reach(msgs, type_name, _seen=None):
    """The key types (short names) that `type_name` contains at any depth, itself included. Cycles end."""
    seen = set() if _seen is None else _seen
    if type_name in seen:
        return set()
    seen.add(type_name)
    out = {KEY_TYPES[type_name]} if type_name in KEY_TYPES else set()
    entry = msgs.get(type_name)
    if entry:
        for f in entry[0].fields:
            if f.type_name:
                out |= reach(msgs, f.type_name.lstrip("."), seen)
    return out


def role(direction, keys, pkg=None):
    if direction == "C→S" and pkg == "gm":  # developer commands: never a battle start or end
        return "other"
    if direction == "C→S":
        if "BtEndBattleRound" in keys or ("BtOutput" in keys and "BtArg" not in keys):
            return "end"
        return "start" if keys & {"BtArg", "BtField"} else "other"
    if "BtRecord" in keys:
        return "record"
    if "BtMsg" in keys:
        return "whole"
    if {"BtData", "BtOutput"} <= keys:
        return "data+output"
    if "BtData" in keys:
        return "data"
    return "output" if "BtOutput" in keys else "other"


def actions(msgs):
    """[(id text, dir, module.action, role, sorted key types, module)] for the actions that reach a key type."""
    out = []
    for mod, act, d, name, typ, pkg, _file in catalog.rows(msgs):
        if d == "push" and not isinstance(act, int):  # inner push action: its outer message is listed already
            continue
        if typ not in msgs:  # a scalar payload
            continue
        keys = reach(msgs, typ)
        if keys:
            out.append((f"{mod}/{act}" if mod != "push" else f"push/{act}", d, name, role(d, keys, pkg),
                        sorted(keys), pkg))
    return out


def render(acts):
    return [f"{i} {d} {n} {r} {','.join(k)}" for i, d, n, r, k, _ in acts]


def summary(acts):
    lines = []
    for d in ("C→S", "S→C", "push"):
        sub = [a for a in acts if a[1] == d]
        roles = {}
        for a in sub:
            roles[a[3]] = roles.get(a[3], 0) + 1
        mods = len({a[5] for a in sub})
        lines.append(f"{d}: {len(sub)} actions in {mods} modules; "
                     + ", ".join(f"{r} {n}" for r, n in sorted(roles.items())))
    lines.append(f"battle actions: {len(acts)}")
    return lines


# ---- measured: BtData in the captures -------------------------------------------------------------------------

def bt_data_in(m, path=()):
    """(path of field names, BtData) for every sub-message of type `msg.BtData` at any depth, repeated fields and
    map values included. Never descends into a BtData itself."""
    for f, v in m.ListFields():
        if f.message_type is None:
            continue
        if f.message_type.GetOptions().map_entry:
            vf = f.message_type.fields_by_name["value"]
            kids = list(v.values()) if vf.message_type is not None else []
            typ = vf.message_type.full_name if vf.message_type is not None else None
        else:
            kids = list(v) if f.label == f.LABEL_REPEATED else [v]  # protobuf 5.29 has no is_repeated
            typ = f.message_type.full_name
        for x in kids:
            if typ == "msg.BtData":
                yield path + (f.name,), x
            else:
                yield from bt_data_in(x, path + (f.name,))


def action_of(path):
    """(module field, action field) a BtData arrived under: the first two field names of its path."""
    return path[0], (path[1] if len(path) > 1 else "")


def count_bt_data(msgs, paths=None):
    """Counter of (module, action, mode) over the given decoded cs.Dn / push.Push messages, and a list of every
    BtData's (mode, groupID). `paths`, if given, is filled with {(module, action, mode): the BtData's path below the
    action field, as a dotted string}."""
    counts, seen = Counter(), []
    for m in msgs:
        for path, d in bt_data_in(m):
            key = action_of(path) + (d.mode,)
            counts[key] += 1
            seen.append((d.mode, d.groupID))
            if paths is not None:
                paths.setdefault(key, ".".join(path[2:]))
    return counts, seen


class CatalogError(Exception):
    """A run that stops with one line (exit 2)."""


def _stream_messages(stream, pool, key):
    from google.protobuf import message_factory
    from gamelab.framing import Framing
    from gamelab.server import codec
    from tools.replay_battles import PUSH
    dn = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Dn"))
    push = message_factory.GetMessageClass(pool.FindMessageTypeByName("push.Push"))
    for _, body in Framing("len:u32be").feed(Path(stream).read_bytes()):
        flag, _, data = codec.open_body(body, key)
        yield (push if flag & PUSH == PUSH else dn).FromString(data)


def use_hotupdate_pack():
    """The hot-update pack when GAMELAB_WORK_DIR is unset (tools.recheck does the same)."""
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)


def mode_of_group(lua):
    """A function gid -> BattleGroup.Mode (None for an unknown group), read by the game's own config lookup."""
    look = lua.eval("function(gid) return ed.lookupBattleConfig('BattleGroup', 'Mode', gid) end")
    cache = {}

    def f(gid):
        if gid not in cache:
            v = look(gid)
            cache[gid] = int(v) if v is not None else None
        return cache[gid]
    return f


def count_streams(streams, pool, key, paths=None):
    """(counts, seen, missing) over the official gate streams `(folder, number, dn path)`. `missing` counts those
    whose `_dn.bin` does not exist: they hold no downstream to read and are reported, not skipped silently."""
    counts, seen, missing = Counter(), [], 0
    for folder, num, dn in streams:
        if not dn.is_file():
            missing += 1
            continue
        try:
            c, s = count_bt_data(_stream_messages(dn, pool, key), paths)
        except Exception as e:  # named, never swallowed: the run stops
            raise CatalogError(f"reading {folder} {num:03d} failed: {type(e).__name__}") from e
        counts.update(c)
        seen += s
    return counts, seen, missing


def measure_captures(root, host):
    """(counts, seen, paths, missing) over every official gate stream under `root`. See count_bt_data and
    count_streams. Own-server streams are dropped by replay_battles.capture_streams (tools.capture_coverage.classify)."""
    from gamelab.server import codec
    from tools import capture_coverage as cc
    from tools import replay_battles
    use_hotupdate_pack()
    if not host.available():
        raise CatalogError(f"no decoded pack in {host.igame_dir()}")
    key = codec.request_key()
    if key is None:
        raise CatalogError("no request key (codec.request_key() found none in WORK/keys)")
    root = Path(root) if root else cc.main_work() / "captures" / "streams"
    if not root.is_dir():
        raise CatalogError(f"{root} is not a folder of capture folders")
    streams, _counts, _ports, damaged = replay_battles.capture_streams(root, key)
    if damaged:
        raise CatalogError("damaged official streams: " + ", ".join(f"{f} {n:03d}" for f, n in damaged))
    paths = {}
    counts, seen, missing = count_streams(streams, host.pool(), key, paths)
    return counts, seen, paths, missing


def cmd_measured(root, out=print):
    from gamelab.sim import host
    try:
        counts, seen, _paths, missing = measure_captures(root, host)
    except CatalogError as e:
        print(e, file=sys.stderr)
        return 2
    lua = host.new_runtime()
    host.load(lua)
    mode_of = mode_of_group(lua)
    pairs = {}
    for (mod, act, mode), n in sorted(counts.items()):
        pairs.setdefault((mod, act), []).append((mode, n))
    for (mod, act), ms in pairs.items():
        out(f"{mod}.{act}: " + ", ".join(f"mode {m} x {n}" for m, n in ms))
    out(f"pairs (module, action, mode): {len(counts)}")
    out(f"modes with a recorded BtData: {len({k[2] for k in counts})}")
    out(f"BtData: {len(seen)}")
    out(f"gate streams with no _dn.bin: {missing}")
    out(f"BtData.mode equals BattleGroup.Mode(groupID): {sum(mode_of(g) == m for m, g in seen)} of {len(seen)}")
    return 0


# ---- tables: config columns that hold BattleGroup ids ---------------------------------------------------------

GROUP_COL = re.compile(r"Battle\w*Group", re.I)
CANDIDATE_COL = re.compile(r"BossID|BossGroupID|GroupID")
DEPTH, BUDGET = 5, 400_000


def walk_columns(root, kids, mode_of, all_columns=False, depth=DEPTH, budget=BUDGET):
    """Walk one config table to `depth` with at most `budget` visits. kids(v) is [(key, value)] for a table, None
    for a scalar. Returns ({(column, candidate): Counter of mode}, truncated). A column is the nearest string key
    above a value, so a list column and a nested row count under their column's name. An integer value counts
    when mode_of(value) is a mode, so a value that is no group id is not counted."""
    out, left = {}, [budget]
    truncated = [False]

    def go(v, col, d):
        if left[0] <= 0:
            truncated[0] = True
            return
        left[0] -= 1
        k = kids(v)
        if k is None:
            if col and isinstance(v, int) and not isinstance(v, bool):
                cand = None
                if GROUP_COL.search(col):
                    cand = False
                elif all_columns and CANDIDATE_COL.search(col):
                    cand = True
                if cand is not None:
                    mode = mode_of(v)
                    if mode is not None:
                        out.setdefault((col, cand), Counter())[mode] += 1
            return
        if d >= depth:
            return
        for key, x in k:
            go(x, key if isinstance(key, str) else col, d + 1)

    go(root, None, 0)
    return out, truncated[0]


def py_kids(v):
    """kids() for dicts and lists (the synthetic tables of the tests)."""
    if isinstance(v, dict):
        return list(v.items())
    if isinstance(v, (list, tuple)):
        return list(enumerate(v, 1))
    return None


def lua_kids(lua):
    """kids() for the hosted runtime's tables. Iterated with Lua's own `pairs`: a config table is lazy (it has a
    `__pairs` metamethod), and lupa's `.items()` would show its raw cache instead of its rows."""
    from lupa import lua54
    pairs = lua.eval("function(t) local o = {} for k, v in pairs(t) do o[#o + 1] = {k, v} end return o end")

    def kids(v):
        if lua54.lua_type(v) != "table":
            return None
        return [(kv[1], kv[2]) for kv in pairs(v).values()]
    return kids


VARIANT = re.compile(r"_(early|gray|official)$")


def cause_of(e):
    """First line of an error, digits replaced by N: the key tables that fail to load are grouped by."""
    return re.sub(r"\d+", "N", (str(e).splitlines() or [type(e).__name__])[0])[:160]


def scan_tables(names, load, get, mode_of, all_columns=False, kids=py_kids):
    """({(table, column, candidate): Counter of mode}, [truncated tables], [(table, cause) that did not load]).
    load(name) loads a table (may raise); get(name) returns its root or None."""
    found, truncated, failed = {}, [], []
    for name in names:
        cause = None
        try:
            load(name)
            root = get(name)
            if root is None:
                cause = "LoadConfigFile left no config table of that name"
        except Exception as e:
            root, cause = None, cause_of(e)
        if root is None:
            failed.append((name, cause))
            continue
        cols, cut = walk_columns(root, kids, mode_of, all_columns)
        for (col, cand), c in cols.items():
            found[(name, col, cand)] = c
        if cut:
            truncated.append(name)
    return found, truncated, failed


def render_tables(found, truncated, failed):
    lines = []
    for (table, col, cand), c in sorted(found.items()):
        lines.append(f"{table}.{col}{' candidate' if cand else ''}: "
                     + " ".join(f"mode {m} x {n}" for m, n in sorted(c.items())))
    lines += [f"TRUNCATED {t}" for t in sorted(truncated)]
    lines.append(f"tables that did not load: {len(failed)}")
    causes = {}
    for name, cause in failed:
        causes.setdefault(cause, []).append(name)
    for cause, ns in sorted(causes.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lines.append(f"  {len(ns)} x {cause} (e.g. {', '.join(sorted(ns)[:3])})")
    return lines


def run_tables(lua, all_columns=False):
    """scan_tables over every config table of the hosted runtime. A server variant file (`X_early`, `X_gray`,
    `X_official`) loads into the table `X` (MEASURED, 80 of 80 such files), so its root is `config.XTable`."""
    from gamelab.sim import host
    names = sorted(p.stem for p in (host.igame_dir() / "Config").glob("*.luae") if "_Index" not in p.stem)
    mode_of = mode_of_group(lua)
    load = lua.eval("function(n) ed.ConfigMgr:LoadConfigFile(n) end")
    get_ = lua.eval("function(n) return config[n .. 'Table'] end")
    return scan_tables(names, load, lambda n: get_(VARIANT.sub("", n)), mode_of, all_columns, kids=lua_kids(lua))


def cmd_tables(all_columns, out=print):
    from gamelab.sim import host
    use_hotupdate_pack()
    if not host.available():
        print(f"no decoded pack in {host.igame_dir()}", file=sys.stderr)
        return 2
    lua = host.new_runtime()
    host.load(lua)
    for line in render_tables(*run_tables(lua, all_columns)):
        out(line)
    return 0


# ---- rows and check: docs/protocol/battles.md -------------------------------------------------------------------

STATUSES = ("MEASURED", "READ IN CODE", "ASSUMED", "none")
COLUMNS = ("Mode", "Name", "Start request", "BtData in", "Round input", "End request", "Tables", "Status",
           "Evidence")
TOTALS = re.compile(r"^Totals: (\d+) rows; start request MEASURED (\d+), READ IN CODE (\d+), ASSUMED (\d+), "
                    r"none (\d+)\s*$", re.M)
DOC = Path(__file__).resolve().parent.parent / "docs" / "protocol" / "battles.md"
BT_IN = {"BtData", "BtMsg", "BtRecord"}
BATTLE_SEEN = ("catalog", "battle-seen.tsv")   # in the work folder, beside tools.capture_coverage's first-seen.tsv


def enum_members(protos_dir, full_name):
    """[(name, number)] of an enum from the .pb files (full_name like `enumx.BattleMode`)."""
    from gamelab import descriptor
    pkg, _, name = full_name.rpartition(".")
    for pb in sorted(Path(protos_dir).glob("*.pb")):
        f = descriptor.parse_file(pb.read_bytes())
        if f.package == pkg:
            for e in f.enums:
                if e.name == name:
                    return list(e.values)
    raise CatalogError(f"enum {full_name} not found in {protos_dir}")


def norm(s):
    return s.replace("_", "").lower()


def cell(row):
    """`ID` `name` for a catalog row tuple."""
    return f"`{row[0]}/{row[1]}` `{row[3]}`" if row[0] != "push" else f"`push/{row[1]}` `{row[3]}`"


def reply_lookup(msgs):
    """f(module field, action field) -> the catalog row of that S->C or push action, or None."""
    cat = catalog.rows(msgs)
    mod_no = {f.name: f.number for f in catalog.oneof_fields(msgs["cs.Dn"][0], "reply")}
    by_action = {(r[0], r[3].rsplit(".", 1)[1]): r for r in cat if r[2] == "S→C"}
    push = {r[3].split(".", 1)[1]: r for r in cat if r[2] == "push" and isinstance(r[1], int)}
    return lambda modf, actf: push.get(modf) if modf not in mod_no else by_action.get((mod_no[modf], actf))


def captured_ids(msgs, counts):
    """{(id text, mode)} of the replies and pushes the captures show carrying a BtData of that mode."""
    look, out = reply_lookup(msgs), set()
    for modf, actf, mode in counts:
        r = look(modf, actf)
        if r is not None:
            out.add((f"push/{r[1]}" if r[0] == "push" else f"{r[0]}/{r[1]}", mode))
    return out


def build_rows(msgs, members, counts, paths, table_modes, category_of):
    """[[cell x 9]] for every BattleMode member but 0, from the schemas (`msgs`), the measured (module field, action
    field, mode) counts and BtData paths, {mode: Counter of 'Table.Column'}, and category_of(mode) -> name or None."""
    cat = catalog.rows(msgs)
    mod_no = {f.name: f.number for f in catalog.oneof_fields(msgs["cs.Dn"][0], "reply")}
    by_action = {(r[0], r[3].rsplit(".", 1)[1], r[2]): r for r in cat if r[2] != "push"}
    by_pair = {(r[0], r[3], r[2]): r for r in cat if r[2] != "push"}
    push = {r[3].split(".", 1)[1]: r for r in cat if r[2] == "push" and isinstance(r[1], int)}
    acts = {(a[0], a[1]): a for a in actions(msgs)}
    starts = {}
    for r in cat:
        a = acts.get((f"{r[0]}/{r[1]}", r[2]))
        if r[2] == "C→S" and a and a[3] == "start":
            starts.setdefault(norm(r[5]), []).append(r)
    out = []
    for name, mode in members:
        if mode == 0:
            continue
        hits = sorted(k for k in counts if k[2] == mode)
        short = name.split("_", 1)[1] if "_" in name else name
        start, btin, rnd, end, evid = [], [], set(), [], []
        for modf, actf, _ in hits:
            reply = push.get(modf) if modf not in mod_no else by_action.get((mod_no[modf], actf, "S→C"))
            if reply is None:
                continue
            btin.append(cell(reply) + (f" `{paths[(modf, actf, mode)]}`" if paths.get((modf, actf, mode)) else ""))
            rnd.add("record" if modf == "btrecord" else "echo")
            if reply[2] == "S→C":
                req = by_pair.get((reply[0], reply[3], "C→S"))
                kind = acts.get((f"{req[0]}/{req[1]}", "C→S"), (0, 0, 0, None))[3] if req else None
                if modf != "btrecord" and kind == "start":  # the record query is not a start request
                    start.append(cell(req))
                elif modf != "btrecord" and kind == "end":
                    end.append(cell(req))
            evid.append(f"{modf}.{actf}")
        tabs = table_modes.get(mode, Counter())
        tcell = ", ".join(f"`{t} ({n})`" for t, n in sorted(tabs.items(), key=lambda kv: (-kv[1], kv[0]))[:3]) or "-"
        category = category_of(mode)
        if hits:
            status = "MEASURED"
            evidence = "captured reply with BtData of this mode: " + ", ".join(evid)
        elif category and starts.get(norm(category)):
            status = "ASSUMED"
            start = [cell(r) for r in starts[norm(category)]]
            evidence = f"category {category} equals module {starts[norm(category)][0][5]} by name only; no capture, code not read"
        else:
            status = "none"
            evidence = (f"category {category}: no module of that name with a start action; no capture"
                        if category else "no category for this mode; no capture")
        out.append([str(mode), f"`{short}`", "; ".join(dict.fromkeys(start)) or "-",
                    "; ".join(dict.fromkeys(btin)) or "-", ", ".join(sorted(rnd)) or "-",
                    "; ".join(end) or "-", tcell, status, evidence])
    return out


def totals_line(rows):
    c = Counter(r[7] for r in rows)
    return (f"Totals: {len(rows)} rows; start request MEASURED {c['MEASURED']}, READ IN CODE {c['READ IN CODE']}, "
            f"ASSUMED {c['ASSUMED']}, none {c['none']}")


def render_rows(rows):
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return lines + ["", totals_line(rows)]


def parse_doc(text):
    """(rows as lists of cells, line numbers) of the doc's table: every line that starts with `| <digits> |`."""
    rows, nos = [], []
    for i, line in enumerate(text.splitlines(), 1):
        if re.match(r"\|\s*\d+\s*\|", line):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
            nos.append(i)
    return rows, nos


def ids_in(c):
    """[(id text, action name)] of the `ID` `name` pairs of a cell."""
    return [(m.group(1), m.group(2)) for m in re.finditer(r"`((?:push/)?\d+(?:/\d+)?)` `([^`]+)`", c)]


EXCLUDED = re.compile(r"^- `((?:push/)?\d+/\d+)` `([^`]+)`: \S", re.M)
CITE = re.compile(r"hu_\w+ \d+")


def check_doc(text, msgs=None, members=None, captured=None):
    """The violations (strings) of a doc. Structure always; against the schemas when msgs and members are given;
    against the captures when `captured` ({(id, mode)}) is given as well."""
    bad = []
    rows, nos = parse_doc(text)
    if not rows:
        return ["no table rows in the doc"]
    modes = Counter()
    for r, n in zip(rows, nos):
        if len(r) != len(COLUMNS):
            bad.append(f"line {n}: {len(r)} cells, expected {len(COLUMNS)}")
            continue
        modes[r[0]] += 1
        who = f"line {n}: mode {r[0]}"
        if r[7] not in STATUSES:
            bad.append(f"{who}: status {r[7]!r} is none of {', '.join(STATUSES)}")
        if r[7] in ("MEASURED", "READ IN CODE") and r[2] == "-":
            bad.append(f"{who}: {r[7]} but no start request")
        if r[7] == "none" and r[2] != "-":
            bad.append(f"{who}: status none but a start request")
        if r[7] == "none" and (r[3] != "-" or r[5] != "-"):
            bad.append(f"{who}: status none but a BtData in or End request")
        if r[7] == "READ IN CODE" and r[6] == "-":
            bad.append(f"{who}: READ IN CODE but no table")
        if r[7] == "READ IN CODE" and not CITE.search(r[8]):
            bad.append(f"{who}: READ IN CODE but no file:lines citation in Evidence")
        if r[7] == "MEASURED" and not ids_in(r[2]):
            bad.append(f"{who}: MEASURED but the start request is not a backticked `id` `name`")
        if r[7] == "MEASURED" and r[3] == "-":
            bad.append(f"{who}: MEASURED but BtData in is empty")
        if any(not c for c in r):
            bad.append(f"{who}: an empty cell")
    bad += [f"mode {m} appears {n} times" for m, n in sorted(modes.items()) if n > 1]
    whole = [r for r in rows if len(r) == len(COLUMNS)]
    t = TOTALS.search(text)
    if not t:
        bad.append("no Totals line")
    elif tuple(int(x) for x in t.groups()) != tuple(int(x) for x in TOTALS.search(totals_line(whole)).groups()):
        bad.append(f"Totals line says {t.group(0).strip()!r}, the rows say {totals_line(whole)!r}")
    if captured is not None:
        for r in whole:
            if r[7] == "MEASURED":
                for i, _ in ids_in(r[3]):
                    if (i, int(r[0])) not in captured:
                        bad.append(f"mode {r[0]}: MEASURED but {i} with this mode is not among the captured pairs")
    if msgs is not None:
        want = {str(n): name.split("_", 1)[1] if "_" in name else name for name, n in members if n}
        have = {r[0]: r for r in whole}
        bad += [f"mode {m} ({want[m]}) has no row" for m in sorted(set(want) - set(have), key=int)]
        bad += [f"mode {m} is not a BattleMode member" for m in sorted(set(have) - set(want), key=int)]
        for m in sorted(set(want) & set(have), key=int):
            if have[m][1].strip("`") != want[m]:
                bad.append(f"mode {m}: name {have[m][1]} is not `{want[m]}`")
        index = {}
        for r in catalog.rows(msgs):
            index[(f"{r[0]}/{r[1]}", r[2])] = r
        acts = {(a[0], a[1]): a for a in actions(msgs)}
        for r in whole:
            for col, dirs, want_role in ((2, ("C→S",), "start"), (5, ("C→S",), "end"),
                                         (3, ("S→C", "push"), None)):
                for i, name in ids_in(r[col]):
                    hit = next(((i, d) for d in dirs if (i, d) in index), None)
                    if hit is None:
                        bad.append(f"mode {r[0]}: {COLUMNS[col]}: {i} is no {'/'.join(dirs)} action")
                    elif index[hit][3] != name:
                        bad.append(f"mode {r[0]}: {COLUMNS[col]}: {i} is `{index[hit][3]}`, not `{name}`")
                    elif want_role and (acts.get(hit) or (0, 0, 0, "-"))[3] != want_role:
                        bad.append(f"mode {r[0]}: {COLUMNS[col]}: {i} `{name}` has role "
                                   f"{(acts.get(hit) or (0, 0, 0, 'none'))[3]}, not {want_role}")
                    elif want_role is None and not (reach(msgs, index[hit][4]) & BT_IN):
                        bad.append(f"mode {r[0]}: {COLUMNS[col]}: {i} `{name}` reaches no BtData, BtMsg or BtRecord")
        excluded = {i for i, _ in EXCLUDED.findall(text)}
        cited = {i for r in whole for i, _ in ids_in(r[2])}
        starts = {a[0] for a in acts.values() if a[1] == "C→S" and a[3] == "start"}
        for i in sorted(excluded - starts):
            bad.append(f"excluded start action {i} is not a start action of `actions`")
        for a in sorted(acts.values(), key=lambda x: catalog._order(_row_key(x))):
            if a[1] == "C→S" and a[3] == "start" and a[0] not in cited and a[0] not in excluded:
                bad.append(f"start action {a[0]} `{a[2]}` is in no row's Start request and not in the excluded list")
    return bad


def write_counts(path, counts):
    """BATTLE_SEEN: one line per (module, action, mode) of `counts` with its number of BtData."""
    path = ensure_outside_repo(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("module\taction\tmode\tBtData\n")
        f.writelines(f"{mod}\t{act}\t{mode}\t{n}\n" for (mod, act, mode), n in sorted(counts.items()))


def cmd_rows(protos, root, out=print):
    from gamelab.sim import host
    folder = Path(protos)
    if not folder.is_dir() or not any(folder.glob("*.pb")):
        print(f"no .pb schemas in {folder}", file=sys.stderr)
        return 2
    seen_file = work_dir().joinpath(*BATTLE_SEEN)  # before measure_captures points GAMELAB_WORK_DIR at the pack
    try:
        msgs, members = catalog.load(folder), enum_members(folder, "enumx.BattleMode")
        cats = {v: n.split("_", 1)[1] for n, v in enum_members(folder, "enumx.BattleModeCategory")}
        counts, _seen, paths, _missing = measure_captures(root, host)
    except CatalogError as e:
        print(e, file=sys.stderr)
        return 2
    lua = host.new_runtime()
    host.load(lua)
    found, _cut, _failed = run_tables(lua)
    table_modes = {}
    for (t, c, cand), cnt in found.items():
        if not cand:
            for mode, n in cnt.items():
                table_modes.setdefault(mode, Counter())[f"{t}.{c}"] += n
    cat_of = lua.eval("function(m) return ed.GetBattleModeCategory(m) end")

    def category_of(mode):
        v = cat_of(mode)
        return cats.get(int(v)) if v is not None else None
    for line in render_rows(build_rows(msgs, members, counts, paths, table_modes, category_of)):
        out(line)
    write_counts(seen_file, counts)
    return 0


def cmd_check(doc, protos, out=print, captures=True, root=None):
    """Exit 0 when the doc has no violation. With `protos` it is checked against the schemas, and, when `captures`
    is true and the captures can be read, against the captured (module, action, mode) pairs; when they cannot,
    that part is skipped and a line says so."""
    path = Path(doc) if doc else DOC
    if not path.is_file():
        print(f"no doc at {path}", file=sys.stderr)
        return 2
    text = path.read_text(encoding="utf-8")
    msgs = members = captured = None
    if protos:
        folder = Path(protos)
        if not folder.is_dir() or not any(folder.glob("*.pb")):
            print(f"no .pb schemas in {folder}", file=sys.stderr)
            return 2
        try:
            msgs, members = catalog.load(folder), enum_members(folder, "enumx.BattleMode")
        except CatalogError as e:
            print(e, file=sys.stderr)
            return 2
        if captures:
            try:
                from gamelab.sim import host
                counts = measure_captures(root, host)[0]
                captured = captured_ids(msgs, counts)
            except CatalogError as e:
                out(f"captured pairs not checked: {e}")
            except Exception as e:  # no pack, no lupa: the check still runs without them
                out(f"captured pairs not checked: {type(e).__name__}")
        else:
            out("captured pairs not checked: --no-captures")
    bad = check_doc(text, msgs, members, captured)
    for b in bad:
        out(b)
    rows = [r for r in parse_doc(text)[0] if len(r) == len(COLUMNS)]
    c = Counter(r[7] for r in rows)
    of = f" of {sum(1 for _, n in members if n)}" if members else ""
    out(f"battle modes: {len(rows)}{of} rows; start request MEASURED {c['MEASURED']}, "
        f"READ IN CODE {c['READ IN CODE']}, ASSUMED {c['ASSUMED']}, none {c['none']}")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("actions", help="actions whose payload reaches a battle type")
    p.add_argument("protos", nargs="?", help="folder of .pb files (default WORK/protos)")
    p = sub.add_parser("measured", help="BtData in the official captures, by module, action and mode")
    p.add_argument("--root", help="folder of capture folders (default WORK/captures/streams of the main work folder)")
    p = sub.add_parser("tables", help="config columns that hold BattleGroup ids, with their modes")
    p.add_argument("--all-columns", action="store_true", help="also BossID / BossGroupID / GroupID columns")
    p = sub.add_parser("rows", help="the table rows of docs/protocol/battles.md")
    p.add_argument("--protos", required=True, help="folder of .pb files")
    p.add_argument("--root", help="folder of capture folders (default WORK/captures/streams of the main work folder)")
    p = sub.add_parser("check", help="check the doc: structure, and with --protos against the schemas")
    p.add_argument("doc", nargs="?", help="default docs/protocol/battles.md")
    p.add_argument("--protos", help="folder of .pb files")
    p.add_argument("--root", help="capture folders for the captured-pairs check (default as for `measured`)")
    p.add_argument("--no-captures", action="store_true", help="skip the captured-pairs check")
    a = ap.parse_args(argv)
    if a.cmd == "rows":
        return cmd_rows(a.protos, a.root)
    if a.cmd == "check":
        return cmd_check(a.doc, a.protos, captures=not a.no_captures, root=a.root)
    if a.cmd == "measured":
        return cmd_measured(a.root)
    if a.cmd == "tables":
        return cmd_tables(a.all_columns)
    folder = Path(a.protos) if a.protos else work_dir("protos")
    if not folder.is_dir() or not any(folder.glob("*.pb")):
        print(f"no .pb schemas in {folder}", file=sys.stderr)
        return 2
    acts = actions(catalog.load(folder))
    acts.sort(key=lambda x: catalog._order(_row_key(x)))
    print("\n".join(render(acts)))
    print("\n".join(summary(acts)))
    return 0


def _row_key(a):
    """Rebuild the (module, action, dir) head of a catalog row for catalog._order."""
    i, d = a[0], a[1]
    if d == "push":
        return ("push", i.split("/", 1)[1], d)
    m, n = i.split("/")
    return (int(m), int(n), d)


if __name__ == "__main__":
    sys.exit(main())
