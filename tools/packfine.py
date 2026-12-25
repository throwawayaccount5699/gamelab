"""How two script packs differ below the level of files: config rows, bundle modules, schema files (SIM-20).

    .venv/bin/python -m tools.packfine fine --a hotupdate --b v125010

Why: `gamelab.packscope` keys a pack by the bytes of its files, so one new row in a table or one moved line in a
bundle gives another key. This report says how much of such a change is content. It is a report only: nothing here
enters the key, and equal counts here are no proof that two packs play the same battle.

Every pack is read once, in a child process with GAMELAB_WORK_DIR on its folder, into
`WORK/packscope/<manifest hash>/fine.json`; a file made by the same version of this module is used again (`--again`
reads anew). A pack is known by its manifest: `tools.packdiff key --verify` is the check that the files still match it.

- **Config tables**, by their rows as the client's own reader gives them, in a runtime started on that pack. READ IN
  CODE (Framework/Init, `ed.ConfigManager`, `ed.IndexManager`): `ed.getDataTable` and `ed.getIndexTable` load a file
  and hand out a proxy. An array field of a row is stored as an offset into `Config/Array` of the same pack and
  resolved when the field is read, so a table is only ever read in its own pack's runtime, and `Config/Array` is no
  table of its own here. Numbers are written exactly, integer and float apart.
  The sharded battle tables (`ed.getBattleIndexPrewarnList`) are one table each: their keys come from the client's
  index map and their rows from `ed.lookupBattleConfig`, so a row that moves to another shard is no change. A row in a
  shard that the index does not name counts too, under its shard.
  A file the client's reader finds no table for under the file's own name (the variants of other release channels,
  and files that register another name) is `by bytes only`: its manifest hash, with arrays not resolved.
- **Bundle modules**: every function a bundle's main chunk defines, by code, constants, upvalue places and nested
  functions, from the Lua 5.4 bytecode. Line numbers, the source name and local names are left out: an edit moves the
  lines of every module below it. The main chunk itself is compared without its functions. Modules have no name here,
  so they are matched by content; `differ` is the larger number without an equal one on either side.
- **Schema**: the files that `msg.BtMsg` imports, directly or not, and the enum files `host._enums` reads.

`blocked by` lists what differs outside the left-out classes, with the files no part above reads (by bytes). The last
line names the client's startup hotfix file that each pack has (`gamelab.hotfix`). Such a file patches battle code and
data and lies outside every pack: both packs are read without it, and nothing of it is compared.

Names of tables and files stay in fine.json; the terminal gets counts (docs/data-policy.md).

Exit codes: 0 compared, also when the packs differ; 1 a pack could not be read whole (a bundle the walker cannot
finish, a runtime of another pack); 2 a usage error; 3 no decoded pack in the folder.
"""
import argparse
import collections
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from gamelab import hotfix, packs, packscope
from gamelab.paths import REPO_ROOT, ensure_outside_repo, work_dir
from gamelab.sim import host
from tools import compare_pkg, packtrace
from tools.modes import quiet

ARRAY = "Config/Array.luae"
BUNDLES = [f"Src/{b}.luae" for b in host.BUNDLES]
# The parts of a Lua 5.4 bytecode header this walker is written for: signature, version, format, check bytes, and the
# sizes of an instruction, an integer and a float. Two test numbers (16 bytes) and the main chunk's upvalue count follow.
LUA_HEADER = b"\x1bLua\x54\x00\x19\x93\r\n\x1a\n\x04\x08\x08"


class Unreadable(Exception):
    """A pack that cannot be read whole; the message holds no entry name."""


# --- bundles ---------------------------------------------------------------------------------------------------------

class _Reader:
    def __init__(self, data, pos):
        self.data, self.pos = data, pos

    def take(self, n):
        self.pos += n
        if self.pos > len(self.data):
            raise Unreadable("the bytecode ends early")
        return self.data[self.pos - n:self.pos]

    def byte(self):
        return self.take(1)[0]

    def size(self):
        x = 0
        while True:
            c = self.byte()
            x = x << 7 | c & 0x7f
            if c & 0x80:
                return x

    def string(self):
        n = self.size()
        return self.take(n - 1) if n else None


def _function(r):
    """(digest of the function without its nested ones, [digest of each nested function]) from reader `r`."""
    h = hashlib.sha256()
    r.string(), r.size(), r.size()  # source, first and last line
    h.update(r.take(3))  # parameters, vararg, stack size
    n = r.size()
    h.update(b"C%d:" % n + r.take(4 * n))
    n = r.size()
    h.update(b"K%d:" % n)
    for _ in range(n):
        t = r.byte()
        h.update(bytes([t]))
        if t in (0x03, 0x13):  # integer, float
            h.update(r.take(8))
        elif t in (0x04, 0x14):  # short and long string
            s = r.string()
            h.update(b"-" if s is None else b"%d:" % len(s) + s)
        elif t not in (0x00, 0x01, 0x11):  # nil, false, true
            raise Unreadable(f"unknown constant type {t:#x}")
    n = r.size()
    h.update(b"U%d:" % n + r.take(3 * n))
    kids = [_whole(*_function(r)) for _ in range(r.size())]
    r.take(r.size())  # line of each instruction, then absolute lines, locals and upvalue names
    for _ in range(r.size()):
        r.size(), r.size()
    for _ in range(r.size()):
        r.string(), r.size(), r.size()
    for _ in range(r.size()):
        r.string()
    return h.hexdigest(), kids


def _whole(own, kids):
    return hashlib.sha256(" ".join([own, *kids]).encode()).hexdigest()


def bundle_modules(data):
    """(digest of the main chunk without its functions, [digest of each function it defines]) of compiled Lua 5.4
    bytes. Raises Unreadable unless the walk ends at the last byte."""
    start = len(LUA_HEADER) + 16 + 1
    if data[:len(LUA_HEADER)] != LUA_HEADER:
        raise Unreadable("not the Lua 5.4 bytecode this walker reads")
    r = _Reader(data, start)
    out = _function(r)
    if r.pos != len(data):
        raise Unreadable(f"{len(data) - r.pos} bytes are left after the main chunk")
    return out


# --- config tables ---------------------------------------------------------------------------------------------------

# read(kind, name, row): kind "data" or "index" for one file, "sharded" for a battle table. Calls row(tag and key, text)
# per row and returns nil, or why the table cannot be read. `pairs` honours the proxies' __pairs, and every value is
# read as t[k], which resolves array fields. No metatable: a plain table, the same object for every row that shares it.
_READER = r"""
return function(row)
  local type, pairs, fmt, concat, sort = type, pairs, string.format, table.concat, table.sort
  local mtype, getmt = math.type, debug.getmetatable
  local strings, shared
  local function atom(v)
    local t = type(v)
    if t == 'string' then
      local s = strings[v]
      if not s then
        s = utf8.len(v) and 's' .. #v .. ':' .. v
          or 'x' .. #v .. ':' .. v:gsub('.', function(c) return fmt('%02x', c:byte()) end)
        strings[v] = s
      end
      return s
    elseif t == 'number' then
      if mtype(v) == 'integer' then return 'i' .. v .. ';' end
      return v == v and fmt('f%a;', v) or 'fnan;'
    elseif t == 'boolean' then return v and 'T' or 'F' end
    error('a ' .. t .. ' in a row', 0)
  end
  local function text(v, depth)
    if type(v) ~= 'table' then return atom(v) end
    local s = shared[v]
    if s then return s end
    if depth > 12 then error('nested too deep', 0) end
    local keys, back, n, out, c = {}, {}, 0, {'{'}, 1
    for k in pairs(v) do local a = atom(k); n = n + 1; keys[n] = a; back[a] = k end
    sort(keys)
    for i = 1, n do
      local x = v[back[keys[i]]]
      if x ~= nil then out[c + 1] = keys[i]; out[c + 2] = text(x, depth + 1); c = c + 2 end
    end
    out[c + 1] = '}'
    s = concat(out)
    if not getmt(v) then shared[v] = s end
    return s
  end
  local mgr = ed.ConfigMgr
  -- A manager that finds nothing under the file's name hands out its own bookkeeping table instead of a table of rows.
  local function data(name)
    mgr:UnloadConfigFile(name)  -- a table read at start-up may have been replaced since by a file of the same table
    local t = ed.getDataTable(name)
    if type(t) ~= 'table' or t == mgr.configMap[name] then error('no table under its name', 0) end
    return t
  end
  local function index(name)
    local t = ed.getIndexTable(name)
    if type(t) ~= 'table' or t == ed.IndexMgr.configMap[name] or t == mgr.configMap[name] then
      error('no index under its name', 0)
    end
    return t
  end
  local maps = {}
  local function each_row(t) for k in pairs(t) do row(atom(k), text(t[k], 1)) end end
  local read = {data = function(name) each_row(data(name)); mgr:UnloadConfigFile(name) end,
                index = function(name) each_row(index(name)) end}
  function read.sharded(name)
    local shards = {}
    for k, suffix in pairs(maps[name].map) do
      shards[suffix] = shards[suffix] or {}
      shards[suffix][k] = true
    end
    for suffix, keys in pairs(shards) do
      strings, shared = {}, {}
      local path = maps[name].path .. suffix
      local there = mgr:IsConfigExist(path)
      if there then
        local t = data(path)
        for k in pairs(t) do
          if not keys[k] then row('u' .. atom(suffix) .. atom(k), text(t[k], 1)) end
        end
      end
      for k in pairs(keys) do
        local r = ed.lookupBattleConfig(name, nil, k)
        row(atom(k), r == nil and 'N' or text(r, 1))
      end
      if there then mgr:UnloadConfigFile(path) end
    end
  end
  -- The sharded tables: {name = {map = {key = suffix}, path = the shards' name without the suffix, index = file}}.
  for _, file in ipairs(ed.getBattleIndexPrewarnList({})) do
    local name = file:gsub('%.SplitIndex$', ''):gsub('Index$', '')
    local map = ed.GetBattleSplitIndexMap(name)
    local path = name .. '.Split.' .. name
    if not map then
      local t = config[name .. 'Table']
      map, path = t and t[name], name .. '.' .. name
    end
    maps[name] = {map = map, path = path, index = file}
  end
  local function shards(each)
    for name, m in pairs(maps) do
      local seen = {}
      for _, suffix in pairs(m.map or {}) do seen[m.path .. suffix] = true end
      each(name, m.index)
      for path in pairs(seen) do each(name, path) end
    end
  end
  return shards, function(kind, name)
    strings, shared = {}, {}
    local ok, e = pcall(read[kind], name)
    if not ok then return tostring(e) end
  end
end
"""


def _digest(pairs):
    """One sha256 over (key, digest) pairs of text, in any order."""
    return hashlib.sha256(json.dumps(sorted(pairs)).encode()).hexdigest()


def config_tables(lua, folder, entries):
    """{table name: {"rows": n, "digest": d}, or {"bytes": d, "why": text}} of the pack in work folder `folder`.
    `lua` is a loaded runtime of that same pack (Unreadable when it is another's), `entries` the pack's {name: sha256}.
    A sharded table is named "<name> (sharded)", any other by its file."""
    if os.path.realpath(str(lua.globals().DECODED)) != os.path.realpath(Path(folder) / "igame"):
        raise Unreadable("the runtime was started on another pack: array fields would come from the wrong Config/Array")
    files = {n[len("Config/"):-len(".luae")].replace("/", "."): n for n in entries
             if n.startswith("Config/") and n.endswith(".luae") and n != ARRAY}
    rows, out, sharded = [], {}, collections.defaultdict(list)
    shards, read = lua.execute(_READER)(
        lambda key, text: rows.append((key, hashlib.sha256(text.encode()).hexdigest())))
    shards(lambda name, file: sharded[name].append(file))

    def one(kind, name, of):
        rows.clear()
        why = read(kind, name)
        if why is None:
            return {"rows": len(rows), "digest": _digest(rows)}
        return {"bytes": _digest((n, entries[files[n]]) for n in of if n in files), "why": why}

    # The sharded tables first: a plain file of the same table replaces the client's index map when it loads.
    for name, of in sorted(sharded.items()):
        if any(n in files for n in of):
            out[f"{name} (sharded)"] = one("sharded", name, of)
    for name in sorted(set(files) - {n for of in sharded.values() for n in of}):
        kind, arg = ("index", name[:-len("_Index")]) if name.endswith("_Index") else ("data", name)
        out[name] = one(kind, arg, [name])
    return out


# --- schema ----------------------------------------------------------------------------------------------------------

def schema_files(files):
    """{file name: digest} of the FileDescriptorProtos in `files` that define or are imported by `msg.BtMsg`, directly
    or not, and of the enum files `host._enums` reads. Comments are left out."""
    by = {f.name.removeprefix(host.VENDORED): f for f in files}
    todo = [n for n, f in by.items() if f.package == "msg" and any(m.name == "BtMsg" for m in f.message_type)]
    if not todo:
        raise Unreadable("the schema has no msg.BtMsg")
    seen = set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        if n not in by:
            raise Unreadable("a schema file that msg.BtMsg needs is not in the pack")
        seen.add(n)
        todo += [d.removeprefix(host.VENDORED) for d in by[n].dependency]
    out = {}
    for n in seen | {n for n in by if n.startswith(("enumx/", "enumc/", "errorx/"))}:
        f = type(by[n]).FromString(by[n].SerializeToString())
        f.ClearField("source_code_info")
        out[n] = hashlib.sha256(f.SerializeToString(deterministic=True)).hexdigest()
    return out


# --- one pack --------------------------------------------------------------------------------------------------------

def reader():
    """The version of the reader: a fine.json made by another one is not used again."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]


def fine_path(pack, work=None):
    """Where the reading of a pack is kept. `work` is the main work folder (default: the one in use)."""
    return ensure_outside_repo(packtrace.scan_path(pack, work).with_name("fine.json"))


def stored(path, pack):
    """The reading at `path` when it is of `pack` and of this version of the reader, else None."""
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
        return body if (body["pack"], body["reader"]) == (pack, reader()) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_here(pack, out):
    """Read the pack of GAMELAB_WORK_DIR, which must be `pack`, in this process and write `out`."""
    folder = work_dir()
    if packs.manifest_hash(folder) != pack:
        raise Unreadable(f"this process runs on pack {packs.manifest_hash(folder) or '(none)'}, asked was {pack}")
    root = host.igame_dir()
    entries = compare_pkg.load(root / "manifest.json")
    bad = sum(1 for sha in entries.values() if not sha)
    if bad:
        raise Unreadable(f"{bad} entries of the pack have no sha256: they did not decode")
    bundles = {}
    for name in BUNDLES:
        try:
            main, modules = bundle_modules((root / name).read_bytes())
        except (OSError, Unreadable) as e:
            raise Unreadable(f"bundle {BUNDLES.index(name) + 1} of {len(BUNDLES)} cannot be walked to its end: "
                             f"{e if isinstance(e, Unreadable) else type(e).__name__}") from e
        bundles[name] = {"main": main, "modules": modules}
    schema = schema_files(host._files())
    with quiet():
        lua = host.new_runtime(hotfix="off")
        host.load(lua)
        lua.execute("collectgarbage('generational')")  # the rows are garbage at once
        config = config_tables(lua, folder, entries)
    out = ensure_outside_repo(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"pack": pack, "reader": reader(), "bundles": bundles, "schema": schema, "config": config}, f,
                  indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, out)


def readings(folders, again=False):
    """The readings of the packs in `folders`, in order; the missing ones are made side by side, one child each."""
    hashes = [packs.manifest_hash(f) for f in folders]
    paths = {h: fine_path(h) for h in hashes}
    children = []
    for h, folder in dict(zip(hashes, folders)).items():
        if again or stored(paths[h], h) is None:
            children.append(subprocess.Popen(
                [sys.executable, "-m", "tools.packfine", "here", "--pack", h, "--out", str(paths[h])],
                cwd=REPO_ROOT, env={**os.environ, "GAMELAB_WORK_DIR": str(folder)}))
    try:
        failed = [c.wait() for c in children]
    finally:
        for c in children:
            if c.poll() is None:
                c.terminate()
    out = [stored(paths[h], h) for h in hashes]
    if any(failed) or None in out:
        raise Unreadable("a pack was not read whole, nothing compared")
    return out


# --- the report ------------------------------------------------------------------------------------------------------

def without_twin(a, b):
    """(items of `a`, items of `b`) with no equal one on the other side, each item matched once."""
    a, b = collections.Counter(a), collections.Counter(b)
    return (a - b).total(), (b - a).total()


def differing(a, b):
    """The names whose values differ, or that only one of the two dicts has."""
    return {n for n in a.keys() | b.keys() if a.get(n) != b.get(n)}


def unread(entries_a, entries_b):
    """Counter of differing entries that no part of the report reads, by "battle scripts" or "other files"; the
    left-out classes are not counted."""
    names = (n for n, kind in compare_pkg.compare(entries_a, entries_b).items() if kind != "same")
    return collections.Counter(
        "battle scripts" if n.startswith("Src/Battle/") else "other files" for n in names
        if not (packscope.left_out(n) or n in BUNDLES or n == packtrace.SCHEMA
                or n.startswith("Config/") and n.endswith(".luae")))


def report(a, b, others=()):
    """The lines of the comparison of two readings. `others` is the Counter of `unread`."""
    others = collections.Counter(others)
    tables = differing(a["config"], b["config"])
    by_bytes = {n for x in (a, b) for n, t in x["config"].items() if "bytes" in t}
    ka, kb = a["config"].keys(), b["config"].keys()
    lines = [f"config tables: {len(ka)} in a, {len(kb)} in b; changed {len(tables & ka & kb)}, added {len(kb - ka)}, "
             f"removed {len(ka - kb)}; by bytes only {len(by_bytes)} ({len(tables & by_bytes)} differ)"]
    mods = [[m for x in r["bundles"].values() for m in x["modules"]] for r in (a, b)]
    lone = without_twin(*mods)
    mains = sum(a["bundles"][n]["main"] != b["bundles"][n]["main"] for n in BUNDLES)
    lines.append("bundle modules with an equal twin: " + ", ".join(
        f"{len(m) - x:,} of {len(m):,} in {side}" for m, x, side in zip(mods, lone, "ab"))
        + f"; main chunks differ: {mains} of {len(BUNDLES)}")
    schema = differing(a["schema"], b["schema"])
    lines.append(f"schema files: {len(a['schema'])} in a, {len(b['schema'])} in b; differ {len(schema)}")
    lines.append(f"config tables differ: {len(tables)}; bundle modules differ: {max(lone)}; "
                 f"schema: {'differs' if schema else 'same'}")
    blocks = [("config tables", len(tables)), ("bundle modules", max(lone)), ("bundle main chunks", mains),
              ("schema files", len(schema)), *sorted(others.items())]
    lines.append("blocked by: " + (", ".join(f"{k} {n}" for k, n in blocks if n) or "nothing"))
    return lines


def hotfix_line(folders):
    """The line about the startup hotfix files of packs a and b, by the start of their sha256."""
    files = [hotfix.selected(f, "auto") for f in folders]
    return ("hotfix file: " + ", ".join(f"{side} {f.sha256[:16] if f else 'none'}" for side, f in zip("ab", files))
            + ("; not covered by any pack key" if any(files) else ""))


def cmd_fine(args):
    folders = [packtrace.pack_folder(p) for p in (args.a, args.b)]
    for folder in folders:
        if not packtrace.decoded(folder):
            print(f"no decoded pack in {folder} (igame/ with its manifest.json)", file=sys.stderr)
            return 3
    a, b = readings(folders, args.again)
    others = unread(*(compare_pkg.load(f / "igame" / "manifest.json") for f in folders))
    print("\n".join(report(a, b, others)))
    print(hotfix_line(folders))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.packfine", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pack_help = f"one of {', '.join(packs.names())}, or a pack's work folder"
    p = sub.add_parser("fine", help="compare two packs by config rows, bundle modules and schema files")
    p.add_argument("--a", required=True, help=pack_help)
    p.add_argument("--b", required=True, help=pack_help)
    p.add_argument("--again", action="store_true", help="read both packs anew (about a minute)")
    p.set_defaults(run=cmd_fine)
    p = sub.add_parser("here", help="the child of fine: read the pack of GAMELAB_WORK_DIR, in this process")
    p.add_argument("--pack", required=True, help="its manifest hash")
    p.add_argument("--out", required=True)
    p.set_defaults(run=lambda args: read_here(args.pack, args.out) or 0)
    args = ap.parse_args(argv)
    try:
        return args.run(args)
    except (Unreadable, hotfix.HotfixError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
