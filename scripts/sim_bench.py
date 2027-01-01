"""Speed of the simulator before and after a change, refused when one battle differs (SPEED).

    .venv/bin/python scripts/sim_bench.py engine [--battles N] [--base REV_OR_DIR]      # CPU ms a recorded battle
    .venv/bin/python scripts/sim_bench.py engine [--battles N] --luajit                 # the same: LuaJIT against the stock engine
    .venv/bin/python scripts/sim_bench.py search CAPTURE... [--base REV_OR_DIR]         # wall seconds a site of one search

"New" is this checkout as it is, "base" a revision of it or another folder with the code. A setting is compared as a folder
too: a copy of the tree with that setting in it. Without --base only this checkout is measured. With --luajit both are this checkout: "base"
on the stock engine, "new" on LuaJIT (gamelab/luajit).

Why: the machine's load changes the CPU time of the same battle by a factor of 2 (MEASURED), so runs that did not take
turns say nothing. And a faster engine that plays another battle is no gain.

engine: each tree has a child process of its own, because two versions of `gamelab.sim.host` do not fit in one. Only one of
them works at a time: the parent sends one battle, waits for the answer, then asks the other. Each battle is played once
in each tree unmeasured (it loads its config tables), then base, new, new, base. That gives two pairs of neighbours a
battle, and each pair one ratio base/new: above 1 means the new code is faster. The digest covers every output of every
play. The battles are the `.pb` files below WORK/battles, evenly spread; both trees play them on the pack in WORK/igame.
How small a gain it sees: the same code against itself gave medians from 0.964 to 1.015 with the default 6 battles (MEASURED,
7 runs), so a gain below 5% needs --battles 30 and more than one run, and one below 1% is not seen by it.

search: `tools.lineup` with --history off on the account and battle template of the CAPTURE folders, always the same stage,
pool and options (SEARCH), 4 workers. With --base it runs base, new, new, base, one at a time. The digest covers the result JSON
without `inputs.cost`, which holds the measured seconds.

No team, account or result is printed. Nothing is written outside a temporary folder.
Exit codes: 0 measured; 1 the outputs differ, so there is no ratio; 2 nothing was measured (a tree's process ended, or a
tree plays one battle in two ways), or bad use.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import statistics
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gamelab import luajit, paths  # noqa: E402

# The children start with `-c` in the folder of their tree, so `gamelab` and `tools` come from there. What the engine prints is
# dropped: it may name an account's heroes.
ENGINE = """
import hashlib, json, os, sys, time
answers = os.fdopen(os.dup(1), "w")
os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
from google.protobuf import message_factory
from gamelab.sim import host
cls = message_factory.GetMessageClass(host.pool().FindMessageTypeByName("msg.BtMsg"))
def runtime():
    lua = host.new_runtime()
    host.load(lua)
    return lua
engine = sys.modules.get("gamelab.luajit")  # not in every base
if engine:
    engine.may_play = True
lua = runtime()
for line in sys.stdin:
    with open(line.rstrip("\\n"), "rb") as f:
        battle = host.lua_shape(cls.FromString(f.read()))
    start = time.process_time()
    try:
        out = host.run(lua, battle)
        ms = 1000 * (time.process_time() - start)
        text = json.dumps(out, sort_keys=True, default=str)
    except RuntimeError as e:  # the engine is left inside the battle
        ms, text, lua = None, f"failed: {e}", runtime()
    print(json.dumps([ms, hashlib.sha256(text.encode()).hexdigest()]), file=answers, flush=True)
"""

# The stage is always the same, the pool is seven common heroes. Pairs of heroes keep the screen of squares small (78 battles
# where five heroes have 792). 4 workers, whatever the machine. The template's own buff, because the daily one changes with the date.
SEARCH = ("--stage 8200100 --pool 1,2,3,4,5,6,7 --size 2 --top 4 --place 1 --place-when always --place-search squares --place-top 2 "
          "--place-moves 20 --artifacts none --account-from none --buff-date template --seed-from none --history off "
          "--workers 4").split()
# `maybe_save` gets the exact seconds of each site. Replacing it also keeps this small search out of the stored rates.
SEARCH_CHILD = """
import json, sys
from tools import lineup, run_cost
def keep(cost, *_):
    with open(sys.argv[1], "w") as f:
        json.dump({k: v["seconds"] for k, v in cost["sites"].items()}, f)
run_cost.maybe_save = keep
sys.exit(lineup.main(sys.argv[2:]))
"""


class Stop(Exception):
    pass


def unpack(base, folder):
    """The folder with the code of `base`: itself, or the revision's files put into `folder`."""
    if Path(base).is_dir():
        return Path(base).resolve()
    p = subprocess.run(["git", "archive", base], cwd=ROOT, capture_output=True)
    if p.returncode:
        raise Stop(f"--base {base}: no folder and no revision")
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
        t.extractall(folder, filter="data")
    return Path(folder)


def environment():
    """Both trees read the work folder of this checkout, wherever they lie."""
    return {**os.environ, "GAMELAB_WORK_DIR": str(paths.work_dir())}


def ask(child, path):
    try:
        child.stdin.write(f"{path}\n")
        child.stdin.flush()
        line = child.stdout.readline()
    except BrokenPipeError:
        line = ""
    if not line:
        raise Stop("a tree's process ended early: its error is above")
    return json.loads(line)


def engine(trees, count, engines):
    files = sorted((paths.work_dir() / "battles").rglob("*.pb"))
    if not files:
        raise Stop("no recorded battle (*.pb) below the work folder's battles/")
    count = min(count, len(files))
    files = [files[i * len(files) // count] for i in range(count)]
    turns = list(trees) + (["base", "new", "new", "base"] if "base" in trees else ["new", "new"])
    digests = {name: hashlib.sha256() for name in trees}
    times, ratios, differ, played = {name: [] for name in trees}, [], 0, 0
    unsteady = dict.fromkeys(trees, 0)
    children = {name: subprocess.Popen([sys.executable, "-c", ENGINE], cwd=folder, text=True,
                                       env={**environment(), **engines.get(name, {})}, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE) for name, folder in trees.items()}
    try:
        for path in files:
            answers = [(name, *ask(children[name], path)) for name in turns]
            for name, _, digest in answers:
                digests[name].update(digest.encode())
            differ += len({digest for _, _, digest in answers}) > 1
            for name in trees:
                unsteady[name] += len({digest for n, _, digest in answers if n == name}) > 1
            if any(ms is None for _, ms, _ in answers):
                continue
            played += 1
            measured = answers[len(trees):]
            for name, ms, _ in measured:
                times[name].append(ms)
            if "base" in trees:
                (_, a, _), (_, b, _), (_, c, _), (_, d, _) = measured
                ratios += [a / b, d / c]
    finally:
        for child in children.values():
            with contextlib.suppress(BrokenPipeError):  # it ended before it read its last line
                child.stdin.close()
            child.stdout.close()
            child.wait()
    print(f"{played} of {count} battles played")
    for name in trees:
        speed = f"{statistics.mean(times[name]):.1f} ms a battle, " if times[name] else ""
        print(f"{name}: {speed}digest {digests[name].hexdigest()[:16]}")
    if any(unsteady.values()):
        raise Stop("one tree plays the same battle in more than one way, so it cannot be compared: "
                   + ", ".join(f"{name} in {n} of {count} battles" for name, n in unsteady.items() if n))
    if differ:
        print(f"DIFFERENT outputs in {differ} of {count} battles: no comparison")
        return 1
    if not played:
        raise Stop("no battle could be played: nothing was measured")
    if ratios:
        low, median, high = statistics.quantiles(ratios, n=4, method="inclusive")
        print(f"ratio base/new: median {median:.3f}, quartiles {low:.3f} to {high:.3f}, {len(ratios)} pairs")
    return 0


def one_search(folder, captures, tmp):
    """({site: seconds}, sha256 of the result) of one search with the code in `folder`."""
    cost, result = tmp / "cost.json", tmp / "result.json"
    for old in (cost, result):
        old.unlink(missing_ok=True)
    p = subprocess.run([sys.executable, "-c", SEARCH_CHILD, str(cost), *captures, *SEARCH, "--json", str(result)], cwd=folder,
                       env=environment(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if p.returncode or not cost.is_file() or not result.is_file():
        raise Stop(f"the search failed (exit {p.returncode}); run tools.lineup on the captures to see why")
    doc = json.loads(result.read_text(encoding="utf-8"))
    del doc["inputs"]["cost"]
    return json.loads(cost.read_text()), hashlib.sha256(json.dumps(doc).encode()).hexdigest()


def search(trees, captures, tmp):
    runs = {name: [] for name in trees}
    for name in ("base", "new", "new", "base") if "base" in trees else ("new",):
        runs[name].append(one_search(trees[name], captures, tmp))
    for name, done in runs.items():
        for _, digest in done:
            print(f"{name}: sha256 {digest}")
    if len({digest for done in runs.values() for _, digest in done}) > 1:
        print("DIFFERENT results: no comparison")
        return 1
    costs = {name: [{**cost, "all sites": sum(cost.values())} for cost, _ in done] for name, done in runs.items()}
    for site in costs["new"][0]:
        new = [cost[site] for cost in costs["new"]]
        line = f"new {statistics.mean(new):.1f} s"
        if "base" in trees:
            base = [cost[site] for cost in costs["base"]]
            line = (f"base {statistics.mean(base):.1f} s, {line}, ratio base/new {sum(base) / sum(new):.3f}"
                    f" (pairs {base[0] / new[0]:.3f}, {base[1] / new[1]:.3f})")
        print(f"{site}: {line}")
    return 0


def positive(text):
    if int(text) < 1:
        raise ValueError
    return int(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("engine")
    p.add_argument("--battles", type=positive, default=6, metavar="N")
    against = p.add_mutually_exclusive_group()
    against.add_argument("--base", metavar="REV_OR_DIR")
    against.add_argument("--luajit", action="store_true", help="LuaJIT against the stock engine, both of this checkout")
    p = sub.add_parser("search")
    p.add_argument("captures", nargs="+", metavar="CAPTURE", help="folder of capture streams with a login and a stage battle")
    p.add_argument("--base", metavar="REV_OR_DIR")
    a = ap.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="sim_bench_") as tmp:
            trees = {"base": unpack(a.base, Path(tmp) / "base")} if a.base else {}
            trees["new"] = ROOT
            if a.cmd == "search":
                return search(trees, [str(Path(c).resolve()) for c in a.captures], Path(tmp))
            engines = {}
            if a.luajit:
                trees = {"base": ROOT, **trees}
                engines = {"base": {luajit.VARIABLE: "lua54"}, "new": {luajit.VARIABLE: "luajit"}}
            return engine(trees, a.battles, engines)
    except Stop as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
