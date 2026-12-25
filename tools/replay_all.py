"""Replay every recorded battle, one child process per pack, and print one total (SIM-13).

Why: the hosted engine runs one pack per process and a battle reproduces only on the pack of its battle-server
version (`gamelab.packs`), so the total needs one `tools.replay_battles --captures --pack NAME` child per pack, each
with `GAMELAB_WORK_DIR` set to that pack's folder. This parent starts them, checks that they enumerated the same
battles, and merges their output into the line shapes `scripts/pr_gate.replay_counts` reads. A missing pack is "not
played" and counts against the total. The line under the exact total sums the children's battles equal in every number
and the numbers they compared (SIM-19, `tools.replay_battles.deep_diffs`).

    .venv/bin/python -m tools.replay_all [--work DIR] [--streams captures|records]

`--streams records` replays the battles in the streams of the record fetches (`tools.fetch_records`, WORK/records/sessions)
instead of those of the captures.

Exit 0 when every enumerated battle was played, 1 when some had no pack. Evidence: docs/sim/rules.md "Scripts by
battle-server version".
"""
import argparse
import ast
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix, packs  # noqa: E402
from tools import capture_coverage  # noqa: E402

STREAMS = {parts[0]: parts for parts in capture_coverage.ROOT_PARTS if parts[0] in ("captures", "records")}
TREE = Path(__file__).resolve().parent.parent
CHILD = [sys.executable, "-m", "tools.replay_battles"]


def run_child(name, folder, root, work):
    """One pack's replay: (returncode, stdout, stderr). The child is told the main work folder: a hot-update folder has the
    same name beside every one."""
    p = subprocess.run(CHILD + ["--captures", "--root", str(root), "--pack", name, "--main", str(work)], cwd=TREE,
                       text=True, capture_output=True, env=dict(os.environ, GAMELAB_WORK_DIR=str(folder)))
    return p.returncode, p.stdout, p.stderr


def run_children(jobs):
    """Run [(name, folder, root, work)] side by side; results in job order."""
    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as ex:
        return list(ex.map(lambda j: run_child(*j), jobs))


def parse(out):
    """A child's output as a dict, or None when a required line is absent."""
    lines = out.splitlines()
    try:
        a = next(i for i, l in enumerate(lines) if l.startswith("captures: "))
        b = next(i for i, l in enumerate(lines) if l.startswith("gate streams with battles: "))
        e = int(re.search(r"battles (\d+) \(", lines[b]).group(1))
        m = re.match(r"^(\d+) recorded battles; btSvrVersion counts (\{.*\}); current (\d+|None)$", lines[b + 1])
        counts = ast.literal_eval(m.group(2))
        by = next(i for i, l in enumerate(lines) if l == "by btSvrVersion")
        msg = next(i for i, l in enumerate(lines) if l == "by message")
        mode = next(i for i, l in enumerate(lines) if l == "by mode")
        emode = next(i for i, l in enumerate(lines) if l.startswith("enumerated by mode "))
        modes = ast.literal_eval(lines[emode][len("enumerated by mode "):])
        mine = next(i for i, l in enumerate(lines) if re.match(r"^\d+ of \d+ recorded battles reproduce exactly$", l))
        t = re.match(r"^(\d+) of (\d+) recorded", lines[mine])
        deep = next(filter(None, (re.match(r"^(\d+) of (\d+) recorded battles equal in every number "
                                           r"\((\d+) numbers compared\)$", l) for l in lines)))
        d, deep_of, leaves = map(int, deep.groups())
        pl = next(re.match(r"^played (\d+) of (\d+) enumerated battles; not played (\d+)", l)
                  for l in lines if l.startswith("played "))
    except (StopIteration, AttributeError, ValueError, SyntaxError, IndexError):
        return None
    hot = next((l for l in lines if l.startswith("hotfix file: ")), None)  # only of a pack that has one
    rows = {}
    for l in lines[by + 1:msg]:
        r = re.match(r"^  (\d+): (\d+) of (\d+) reproduce exactly", l)
        if r:
            rows[int(r.group(1))] = l
    mrows = {}
    for l in lines[mode + 1:emode]:
        r = re.match(r"^  (\d+): (\d+) of (\d+) reproduce exactly(?: \((\d+) errors\))?$", l)
        if r:
            mrows[int(r.group(1))] = (int(r.group(2)), int(r.group(3)), int(r.group(4) or 0))
    if not mode < emode < mine or not isinstance(modes, dict):
        return None
    # the rows must say what the rest of the output says: the played battles and the exact ones
    if (sum(v[1] for v in mrows.values()) != int(t.group(2)) or sum(v[0] for v in mrows.values()) != int(t.group(1))
            or any(m not in modes or v[1] > modes[m] for m, v in mrows.items())):
        return None
    if int(pl.group(1)) != int(t.group(2)) or int(pl.group(2)) != e:
        return None
    if deep_of != int(t.group(2)) or d > int(t.group(1)):
        return None
    return {"header": lines[a:b + 1], "E": e, "counts": counts, "current": m.group(3),
            "nonmatch": [l for l in lines[b + 2:by] if not l.endswith(": match")], "rows": rows,
            "modes": modes, "mrows": mrows, "m": int(t.group(1)), "n": int(t.group(2)),
            "d": d, "leaves": leaves, "hotfix": hot}


def scrub(line):
    """`line` with every absolute path cut down to its last component."""
    return re.sub(r"(?:/[^\s/'\"]+)+", lambda m: m.group(0).rsplit("/", 1)[1], line)


def where(name):
    return ("afk-work-hotupdate beside the work folder" if name == packs.DEFAULT
            else f"packs/{name} in the work folder")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", help="the main work folder (default: beside the checkout)")
    ap.add_argument("--streams", choices=sorted(STREAMS), default="captures",
                    help="whose recorded battles: the captures' (default) or the record fetches'")
    args = ap.parse_args(argv)
    work = Path(os.path.abspath(args.work)) if args.work else capture_coverage.main_work()
    root = work.joinpath(*STREAMS[args.streams])
    if not work.is_dir():
        sys.exit("replay_all: the work folder is not a folder")
    if not root.is_dir():
        sys.exit("replay_all: the work folder has no {1} folder under {0}".format(*STREAMS[args.streams]))
    names = packs.names(work)
    folders = {n: packs.folder(n, work) for n in names}
    have = [n for n in names if packs.available(folders[n])]
    if not have:
        sys.exit("replay_all: no pack is available: " + "; ".join(f"{n} ({where(n)})" for n in names))
    results = run_children([(n, folders[n], root, work) for n in have])
    got = {}
    for n, (rc, so, se) in zip(have, results):
        if rc != 0:
            last = next((l for l in reversed((se.strip() or so.strip()).splitlines()) if l.strip()), "")
            sys.exit(f"replay_all: pack {n}: {scrub(last)}")
        p = parse(so)
        if p is None:
            sys.exit(f"replay_all: pack {n}: output does not parse")
        vs = [v for v in p["counts"] if packs.pack_of(v, work) == n]
        if p["n"] != sum(p["counts"][v] for v in vs) or set(p["rows"]) != set(vs):
            sys.exit(f"replay_all: pack {n} did not play exactly its own battles")
        got[n] = p
    first = got[have[0]]
    for n in have[1:]:
        p = got[n]
        if (p["header"], p["counts"], p["current"], p["modes"]) != (first["header"], first["counts"],
                                                                     first["current"], first["modes"]):
            sys.exit(f"replay_all: packs {have[0]} and {n} enumerated different battles")
    E, counts = first["E"], first["counts"]
    out = list(first["header"])
    out.append(f"{E} recorded battles; btSvrVersion counts {dict(sorted(counts.items()))}; current {first['current']}")
    rows, M, P, nopack = {}, 0, 0, []
    for n in names:
        vs = sorted(v for v in counts if packs.pack_of(v, work) == n)
        vtxt = ", ".join(map(str, vs))
        if n in got:
            p = got[n]
            h = packs.manifest_hash(folders[n]) or "no-manifest"
            out.append(f"pack {n} {h}: {p['m']} of {p['n']} reproduce exactly "
                       + (f"(btSvrVersion {', '.join(map(str, sorted(p['rows'])))})" if p["n"] else "(no battle)"))
            if p["hotfix"]:
                out.append(f"  {hotfix.pack_hash(folders[n])} with its {p['hotfix']}")
            out.extend(p["nonmatch"])
            rows.update(p["rows"])
            M += p["m"]
            P += p["n"]
        else:
            k = sum(counts[v] for v in vs)
            out.append(f"pack {n}: MISSING ({where(n)}); {k} battles not played" + (f" (btSvrVersion {vtxt})" if k else ""))
            for v in vs:
                rows[v] = f"  {v}: 0 of {counts[v]} reproduce exactly (no pack)"
            if k:
                nopack.append(n)
    missing_total = sum(counts[v] for v in counts if packs.pack_of(v, work) not in got)
    if P + missing_total != E:
        sys.exit("replay_all: played plus no-pack battles is not the enumerated total")
    out.append("by btSvrVersion")
    out.extend(rows[v] for v in sorted(rows))
    out.append("by mode")
    for mo in sorted(first["modes"]):
        a, b, e = (sum(got[n]["mrows"].get(mo, (0, 0, 0))[i] for n in got) for i in range(3))
        k = first["modes"][mo] - b
        out.append(f"  {mo}: {a} of {first['modes'][mo]} reproduce exactly" + (f" ({e} errors)" if e else "")
                   + ("" if k == 0 else " (no pack)" if b == 0 else f" ({k} no pack)"))
    out.append(f"{M} of {E} recorded battles reproduce exactly")
    out.append(f"{sum(p['d'] for p in got.values())} of {E} recorded battles equal in every number "
               f"({sum(p['leaves'] for p in got.values())} numbers compared)")
    out.append(f"played {P} of {E} enumerated battles; not played {E - P}"
               + (f" (no pack: {', '.join(nopack)})" if nopack else ""))
    print("\n".join(out))
    return 0 if P == E else 1


if __name__ == "__main__":
    sys.exit(main())
