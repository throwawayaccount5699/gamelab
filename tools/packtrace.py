"""Record which files of a script pack the hosted battle engine opens, and check the left-out classes (SIM-20).

    .venv/bin/python -m tools.packtrace scan --pack hotupdate --battles 20

Why: `gamelab.packscope.LEFT_OUT` says which pack entries no battle reads. This is the check of that list. It starts
the engine on the pack, replays stored battles of the pack, and records every path the engine's Lua opens or probes.

`--pack` is a name of `gamelab.packs.names()` or a work folder that holds a decoded pack in `igame/`. The work is done
in a child process with GAMELAB_WORK_DIR on that folder, because the host caches one pack per process. The battles are
the first N, by key, with a result, of this pack and this tree's engine digest; the store is opened read-only and
nothing is logged to it. Paths go to `WORK/packscope/<manifest hash>/scan.json`, the terminal gets counts and class
names only (docs/data-policy.md). Two scans of one pack with the same arguments write the same bytes. A scan replaces
the one before it, and says so when that one had played more battles.

The recorder (`recording`) replaces `gamelab.sim.host.new_runtime` in this process, so every runtime has it before any
game code runs, also the runtimes `tools.lineup` starts after a host error. READ IN CODE (gamelab/sim/host.py): the
engine's Lua reaches files through `io.open` and through `require`, whose pack searcher uses `io.open` as well. Counted:

- `left-out classes opened`: paths in a class of LEFT_OUT, opened or only probed.
- `outside the pack`: paths outside `igame/`, and files that were found but are not an entry of the manifest (no pack
  key could see them change).
- `other loaders`: any use of `loadfile`, `dofile`, `io.lines`, `io.input`, `io.popen` or `package.loadlib`, a
  `require` answered by a searcher other than the preload table and the host's pack searcher, and a `require` after
  the list of searchers was changed.

The bundles and the schema file are read by the Python side, not by Lua: they are added from `host.BUNDLES`.

Exit codes: 0 all three counts are 0 and every replayed battle equals its stored outcome; 1 when not; 2 a usage error;
3 no decoded pack in the folder.
"""
import argparse
import collections
import contextlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from gamelab import packs, packscope
from gamelab.paths import REPO_ROOT, ensure_outside_repo, work_dir
from gamelab.sim import host
from tools import compare_pkg, history, history_replay
from tools.modes import quiet

START = "start-up"
BATTLES = "battles"
SCHEMA = "Pb/igame.pbe"

# Runs right after host.new_runtime: only the host's own PRELUDE has run, which opens nothing. The host's pack searcher
# is then the Lua function at place 2 of package.searchers; the others but the preload one are Lua's own (C functions).
_RECORDER = r"""
return function(opened, other)
  local open, require, pack, unpack = io.open, require, table.pack, table.unpack
  io.open = function(p, ...)
    local r = pack(open(p, ...))
    p = tostring(p)
    opened(utf8.len(p) and p or '/not utf-8', r[1] ~= nil)
    return unpack(r, 1, r.n)
  end
  local function count(t, k, name)
    local f = t[k]
    t[k] = function(...) other(name); return f(...) end
  end
  count(_G, 'loadfile', 'loadfile')
  count(_G, 'dofile', 'dofile')
  count(io, 'lines', 'io.lines')
  count(io, 'input', 'io.input')
  count(io, 'popen', 'io.popen')
  count(package, 'loadlib', 'package.loadlib')
  local list, mine = package.searchers, {}
  for i, s in ipairs(list) do
    if i > 1 and not (i == 2 and debug.getinfo(s, 'S').what == 'Lua') then
      list[i] = function(name, ...)
        local r = pack(s(name, ...))
        if type(r[1]) == 'function' then other('require ' .. tostring(name)) end
        return unpack(r, 1, r.n)
      end
    end
    mine[i] = list[i]
  end
  _G.require = function(...)
    local same = package.searchers == list and #list == #mine
    for i = 1, #mine do same = same and list[i] == mine[i] end
    if not same then other('changed searchers') end
    return require(...)
  end
end
"""


class Trace:
    """What the recorded runtimes opened. `phase` is where new opens are filed; a caller sets it between battles.

    opens    {phase: {path: found}}: a pack file by its manifest name, anything else by its absolute path. A path is
             there once per phase, and found when any of its opens was.
    others   {phase: set of other loaders used}
    """

    def __init__(self, phase=START):
        self.phase = phase
        self.opens = collections.defaultdict(dict)
        self.others = collections.defaultdict(set)

    def add(self, name, found):
        got = self.opens[self.phase]
        got[name] = got.get(name, False) or bool(found)

    def install(self, lua, root):
        """Put the recorder into runtime `lua`, whose pack is the folder `root`."""
        root = os.path.normpath(root)

        def opened(path, found):
            full = os.path.normpath(os.path.abspath(path))
            inside = full.startswith(root + os.sep)
            self.add(full[len(root) + 1:].replace(os.sep, "/") if inside else full, found)

        lua.execute(_RECORDER)(opened, lambda what: self.others[self.phase].add(what))

    def paths(self, *phases):
        """{path: found} over `phases` (default: all)."""
        out = {}
        for p in phases or list(self.opens):
            for name, found in self.opens.get(p, {}).items():
                out[name] = out.get(name, False) or found
        return out

    def problems(self, entries, *phases):
        """{"left_out", "outside", "others"}: sorted lists over `phases` (default: all), all empty when the recording
        supports LEFT_OUT. `entries` holds the manifest's entry names."""
        got = self.paths(*phases)
        return {"left_out": sorted(n for n in got if packscope.left_out(n)),
                "outside": sorted(n for n, found in got.items() if os.path.isabs(n) or (found and n not in entries)),
                "others": sorted(set().union(*(self.others.get(p, ()) for p in phases or list(self.others))))}


@contextlib.contextmanager
def recording():
    """Yields a Trace that every runtime made by `host.new_runtime` inside the block reports to. Those runtimes play the
    pack alone, without its startup hotfix file: what is recorded describes the pack."""
    trace, real = Trace(), host.new_runtime

    def new_runtime(miss_cache=None, hotfix=None):
        lua = real(miss_cache, hotfix="off")
        trace.install(lua, str(host.igame_dir()))
        return lua

    host.new_runtime = new_runtime
    try:
        yield trace
    finally:
        host.new_runtime = real


def problems_line(problems):
    """The three counts of `Trace.problems` in one line."""
    return (f"left-out classes opened: {len(problems['left_out'])}; outside the pack: {len(problems['outside'])}; "
            f"other loaders: {len(problems['others'])}")


def pack_folder(pack):
    """The work folder of `--pack`: a pack name, else a path."""
    return packs.folder(pack, work_dir()) if pack in packs.names() else Path(pack).expanduser().resolve()


def decoded(folder):
    """True when `folder` holds a decoded pack the host can start, with its manifest."""
    d = Path(folder) / "igame"
    return all((d / p).is_file() for p in ("Src/game_base.luae", SCHEMA, "manifest.json"))


def scan_path(manifest_hash, work=None):
    """Where the scan of a pack is written. `work` is the main work folder (default: the one in use)."""
    return ensure_outside_repo(Path(work or work_dir()) / "packscope" / manifest_hash / "scan.json")


def stored_battles(db, pack_hash, engine, n):
    """The first `n` stored battles with a result of one pack and engine digest, by key, as history_replay takes them."""
    cur = db.execute(f"SELECT {history_replay._COLS} FROM battles WHERE pack_hash=? AND engine_digest=? "
                     f"AND result IS NOT NULL ORDER BY battle_key LIMIT ?", (pack_hash, engine, n))
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _played(path):
    """The battles played in the scan at `path`; 0 when there is none that can be read."""
    try:
        return int(json.loads(Path(path).read_text(encoding="utf-8"))["battles"]["played"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def _split(got):
    return {"found": sorted(n for n, f in got.items() if f), "absent": sorted(n for n, f in got.items() if not f)}


def scan_here(store, battles, out):
    """The scan of the pack in GAMELAB_WORK_DIR, in this process: prints the counts, writes `out`, returns the exit
    code. `store` is the battles.db to read."""
    folder = work_dir()
    pack, engine = packs.manifest_hash(folder), history.engine_digest()
    entries = set(compare_pkg.load(host.igame_dir() / "manifest.json"))
    rows, results, note = [], [], ""
    with recording() as trace:
        with quiet():
            host.load(host.new_runtime())
        for name in [f"Src/{b}.luae" for b in host.BUNDLES] + [SCHEMA]:  # the Python side's own reads
            trace.add(name, True)
        trace.phase = BATTLES
        if battles and not Path(store).is_file():
            note = "no history store, start-up only"
        elif battles:
            db = sqlite3.connect(f"{Path(store).resolve().as_uri()}?mode=ro", uri=True)
            try:
                rows = stored_battles(db, pack, engine, battles)
                results = history_replay.replay(SimpleNamespace(db=db), rows)
            finally:
                db.close()
            if len(rows) < battles:
                note = f"{battles} asked, {len(rows)} stored for this pack and engine"
        else:
            note = "none asked, start-up only"
    start = _split(trace.paths(START))
    new = _split({n: f for n, f in trace.paths(BATTLES).items() if n not in trace.opens[START]})
    kinds = collections.Counter(kind for _, kind, _, _ in results)
    problems = trace.problems(entries)
    body = {"pack": pack, "engine": engine, "start": start,
            "battles": {"asked": battles, "played": len(rows), "verdicts": dict(kinds), **new}, **problems}
    out = ensure_outside_repo(out)
    before = _played(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(body, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, out)
    print(f"pack {pack}, engine {engine}")
    print(f"start-up: {len(start['found']) + len(start['absent'])} paths "
          f"(found {len(start['found'])}, absent {len(start['absent'])})")
    print(f"battles: {kinds['same']} of {len(rows)} equal to the stored outcome" + (f" ({note})" if note else ""))
    bad = ", ".join(f"{k} {v}" for k, v in sorted(kinds.items()) if k != "same")
    if bad:
        print(f"not equal: {bad}")
    print(f"new paths in the battles: {len(new['found']) + len(new['absent'])} "
          f"(found {len(new['found'])}, absent {len(new['absent'])})")
    if before > len(rows):
        print(f"this scan replaced a fuller one: {before} battles before, {len(rows)} now")
    classes = collections.Counter(packscope.left_out(n) for n in problems["left_out"])
    if classes:
        print("classes opened: " + ", ".join(f"{c} {k}" for c, k in sorted(classes.items())))
    print(problems_line(problems))
    return 1 if bad or any(problems.values()) else 0


def _count(text):
    n = int(text)
    if n < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.packtrace", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan", help="record the engine's start-up and N stored battles on one pack")
    p.add_argument("--pack", required=True, help=f"one of {', '.join(packs.names())}, or a pack's work folder")
    p.add_argument("--battles", type=_count, default=20, metavar="N", help="stored battles to replay (default 20)")
    p.add_argument("--dir", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    p = sub.add_parser("here", help="the child of scan: the pack of GAMELAB_WORK_DIR, in this process")
    p.add_argument("--store", required=True)
    p.add_argument("--battles", type=_count, required=True)
    p.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "here":
        return scan_here(args.store, args.battles, args.out)
    folder = pack_folder(args.pack)
    if not decoded(folder):
        print(f"no decoded pack in {folder} (igame/ with its manifest.json)", file=sys.stderr)
        return 3
    store = history.history_dir(args.dir, cli=True) / "battles.db"
    out = scan_path(packs.manifest_hash(folder))
    return subprocess.run([sys.executable, "-m", "tools.packtrace", "here", "--store", str(store),
                           "--battles", str(args.battles), "--out", str(out)],
                          cwd=REPO_ROOT, env={**os.environ, "GAMELAB_WORK_DIR": str(folder)}).returncode


if __name__ == "__main__":
    sys.exit(main())
