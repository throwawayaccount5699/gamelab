"""The best Dream Hunt split over teams that are scored already, without a battle (OPT-64).

    python -m tools.hunt_mix best FILE... [--top K] [--out-dir DIR] [--attempts N] [--undated]
        [--inputs STATE] [--fresh-only]

Why: the climb of `tools.modes dream-hunt` moves one unit at a time from one start and never joins teams of two splits.
A split scores as a sum over fields of a number of one field and one team (docs/sim/optimizer.md "Dream Hunt (OPT-47)",
"Recombination"), so the best split over any set of scored teams is an exact selection, `team_split.recombine`.

FILE is a result of `dream-hunt` (its best, start and final splits count) or a team library `x.teams.jsonl`; the library
beside a named result is read too. Two weeks are refused, and entries on another seed list than most teams have are left
out. Libraries of different account states are joined: the state of the newest login is the reference, or `--inputs`, and a
team that reads otherwise under it (`fresh`) is a candidate that needs a re-score. A result without a library has no known
state and counts only with `--undated`. What is left out is counted by reason. A team's
value is its mean `reach_ms` over the seeds; the splits are then shown with the best-of-N attempt as `dream-hunt` shows it.

`--out-dir` gets `mix-1.json` to `mix-K.json`, `--teams` files for `dream-hunt --budget 0`; `source.scores` in them is what
that run must find for each field. It starts no engine and reads no account.
Exit codes: 0, 1 when there is no split, 2 for bad use or files that do not go together.
"""
import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # run as a file: the repository first

from gamelab.paths import InsideRepoError, ensure_outside_repo  # noqa: E402
from tools import team_split  # noqa: E402

LIBRARY = ".teams.jsonl"
NAMES = ("kills", "cost_ms", "points", "reach_ms")
WEEK = ("group", "std_level", "attribute_rule")


class Refused(Exception):
    """Files that do not go together, or a bad argument: exit 2."""


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _ints(v):
    return isinstance(v, list) and all(map(_int, v))


def read_team(doc):
    """(heroes, squares, artifact) of a saved team, or None when it is not one."""
    if isinstance(doc, dict) and _ints(doc.get("heroes")) and doc["heroes"] and _ints(doc.get("squares")) \
            and _int(doc.get("artifact")) and len(set(doc["heroes"])) == len(doc["heroes"]):
        return tuple(doc["heroes"]), tuple(doc["squares"]), doc["artifact"]
    return None


def read_entries(rows, seeds):
    """The per-seed entries as tuples, or None when they are not one entry of four numbers per seed."""
    if not isinstance(rows, list) or len(rows) != len(seeds):
        return None
    if not all(isinstance(e, list) and len(e) == len(NAMES)
               and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in e) for e in rows):
        return None
    return tuple(map(tuple, rows))


def read_head(doc):
    """(week, seeds) of a result or a library header, or None."""
    if isinstance(doc, dict) and all(_int(doc.get(k)) for k in WEEK) and _ints(doc.get("seeds")) and doc["seeds"]:
        return tuple(doc[k] for k in WEEK), tuple(doc["seeds"])
    return None


def read_state(doc):
    """`state`, `label` and `login_ms` of a library header, or None."""
    if doc.get("library") == 1 and isinstance(doc.get("inputs"), str):
        return {"state": doc["inputs"], "label": None, "login_ms": None}
    if doc.get("library") == 2 and all(isinstance(doc.get(k), str) for k in ("state", "common")) \
            and all(isinstance(doc.get(k), dict) for k in ("heroes", "artifacts")):
        return {"state": doc["state"], "label": {k: doc[k] for k in ("common", "heroes", "artifacts")},
                "login_ms": doc["login_ms"] if _int(doc.get("login_ms")) else None}
    return None


def read_split(doc, seeds):
    """[(team, entries)] in field order of a split of a result (`teams` and `scores`), or None."""
    teams, scores = doc.get("teams"), doc.get("scores")
    if not isinstance(teams, list) or not isinstance(scores, list) or not teams or len(teams) != len(scores):
        return None
    out = []
    for t, rows in zip(teams, scores):
        plain = [[e.get(k) for k in NAMES] if isinstance(e, dict) else e for e in rows] if isinstance(rows, list) else None
        team, entries = read_team(t), read_entries(plain, seeds)
        if team is None or entries is None:
            return None
        out.append((team, entries))
    return out


def read_library(path, left):
    """{name, week, seeds, state, label, login_ms, rows: [(field from 0, team, entries)], splits: []} of a library, or None
    without a header; `state` names the account state and `label` holds its parts, None in version 1, which has one digest.
    A line that is no team is counted in `left`; it may be the last one of a run that was killed."""
    lines = path.read_bytes().split(b"\n")
    docs = []
    for line in lines[:-1] if not lines[-1] else lines:
        try:
            docs.append(json.loads(line))
        except (ValueError, RecursionError):
            docs.append(None)
    head = read_head(docs[0]) if docs else None
    state = head and read_state(docs[0])
    if not state:
        left["files that are no Dream Hunt result or library"] += 1
        return None
    rows = []
    for doc in docs[1:]:
        team = read_team(doc)
        if team is None or not _int(doc.get("field")) or doc["field"] < 1 or "entries" not in doc:
            left["library lines that hold no team"] += 1
        elif doc["entries"] is None:
            left["teams whose battle failed"] += 1
        elif (entries := read_entries(doc["entries"], head[1])) is None:
            left["library lines that hold no team"] += 1
        else:
            rows.append((doc["field"] - 1, team, entries))
    return {"name": path.name, "week": head[0], "seeds": head[1], **state, "rows": rows, "splits": []}


def read_result(path, library, left):
    """As `read_library`, of a result file: `splits` are its best, start and final. Its state is that of the `library`
    beside it when the result says it has one and the two agree, else None."""
    try:
        doc = json.loads(path.read_bytes())
    except (ValueError, RecursionError):
        doc = None
    head = read_head(doc)
    splits = head and [(tag, read_split(part, head[1])) for tag, part in
                       (("best", doc), ("start", doc.get("start")), ("final", doc.get("final"))) if isinstance(part, dict)]
    if not splits or any(s is None or len(s) != len(splits[0][1] or ()) for _, s in splits):
        left["files that are no Dream Hunt result or library"] += 1
        return None
    own = doc.get("library")
    dated = library and isinstance(own, dict) and (library["week"], library["seeds"]) == head \
        and own.get("state", own.get("inputs", library["state"])) == library["state"]
    return {"name": path.name, "week": head[0], "seeds": head[1],
            **{k: library[k] if dated else None for k in ("state", "label", "login_ms")},
            "rows": [(f, t, e) for _, s in splits for f, (t, e) in enumerate(s)],
            "splits": [(tag, tuple(t for t, _ in s)) for tag, s in splits]}


def read_files(names, left):
    """The sources of the named files and of the libraries beside them, each file once, in order."""
    got, seen = [], set()

    def once(path):
        new = path.resolve() not in seen
        seen.add(path.resolve())
        return new
    libraries = {}

    def library(path):
        if once(path):
            libraries[path.resolve()] = read_library(path, left)
            if libraries[path.resolve()]:
                got.append(libraries[path.resolve()])
        return libraries[path.resolve()]
    for path in map(Path, names):
        if not path.is_file():
            raise Refused(f"{path}: no such file")
        if path.name.endswith(LIBRARY):
            library(path)
        elif once(path):
            beside = path.with_name(path.name.removesuffix(".json") + LIBRARY)
            result = read_result(path, library(beside) if beside.is_file() else None, left)
            if result:
                got.append(result)
    return got


def reference(sources, inputs, out):
    """The source whose account state the lines are held against, or None when no source has a state: `inputs` by name, else
    the state of the newest login, else the first one named."""
    known = [s for s in sources if s["state"]]
    if inputs is not None:
        found = next((s for s in known if s["state"] == inputs), None)
        if found is None:
            raise Refused(f"--inputs {inputs}: no file has it")
        return found
    times = [s["login_ms"] for s in known if s["login_ms"] is not None]
    if times:
        newest = [s for s in known if s["login_ms"] == max(times)]
        if len({s["state"] for s in newest}) > 1:
            raise Refused("two account states of one login, pick one with --inputs: "
                          + "; ".join(f"{s['state']} ({s['name']})" for s in newest))
        return newest[0]
    if len({s["state"] for s in known}) > 1:
        out("account state: the order of the states is unknown, the first file named is the reference")
    return known[0] if known else None


def fresh(source, team, ref):
    """Whether a battle of `team` scored under the state of `source` reads the same under that of `ref`."""
    if ref is None or source["state"] == ref["state"]:
        return True
    a, b = source["label"], ref["label"]
    if not a or not b or a["common"] != b["common"]:
        return False
    units = [("heroes", str(h)) for h in team[0]] + ([("artifacts", str(team[2]))] if team[2] else [])
    return all(b[part].get(k) is not None and a[part].get(k) == b[part][k] for part, k in units)


def agree(sources, inputs, undated, left, out=print):
    """(the sources that go together, their reference): `Refused` for two weeks, the rest counted in `left`."""
    weeks = {}
    for s in sources:
        weeks.setdefault(s["week"], s["name"])
    if len(weeks) > 1:
        raise Refused("the files are of different weeks: " + "; ".join(
            "group %d, std level %d, rule %d" % w + f" ({name})" for w, name in weeks.items()))
    if not undated:
        left["results without a known account state (--undated)"] += sum(s["state"] is None for s in sources)
        sources = [s for s in sources if s["state"] is not None]
    count = Counter()
    for s in sources:
        count[s["seeds"]] += len(s["rows"])
    if count:
        seeds = count.most_common(1)[0][0]
        left["teams on another seed list"] += sum(len({r[:2] for r in s["rows"]}) for s in sources if s["seeds"] != seeds)
        sources = [s for s in sources if s["seeds"] == seeds]
    return sources, reference(sources, inputs, out)


def join(sources, ref, fresh_only, left):
    """({field from 0: {team: entries}}, {(field, team)} of the stale ones). A team in two states keeps the score of
    the reference, else a fresh one, else that of the first file named."""
    library, stale, state_of, two, stale_left = {}, set(), {}, set(), set()
    rows = [(s, f, team, entries, fresh(s, team, ref)) for s in sources for f, team, entries in s["rows"]]
    for s, f, team, entries, ok in sorted(rows, key=lambda r: (not r[4], not ref or r[0]["state"] != ref["state"])):   # stable
        if fresh_only and not ok:
            stale_left.add((f, team))
            continue
        kept = library.setdefault(f, {}).setdefault(team, entries)
        if state_of.setdefault((f, team), s["state"]) != s["state"]:
            two.add((f, team))
        elif kept != entries:
            left["scores that differ from an earlier one of the same team and state"] += 1
        if not ok and state_of[f, team] == s["state"]:
            stale.add((f, team))
    left["teams of an older account state (--fresh-only)"] += len(stale_left - set(state_of))
    left["second scores: teams scored in two account states"] += len(two)
    return library, stale


def best_state(sources, library):
    """(value, file, which split) of the best split a file holds, by the entries of `library`; None without one."""
    found = [(math.fsum(team_split.mean_reach(library[f][t]) for f, t in enumerate(teams)), s["name"], tag)
             for s in sources for tag, teams in s["splits"] if all(t in library.get(f, ()) for f, t in enumerate(teams))]
    return min(found, key=lambda x: x[0], default=None)


def totals(scores, seeds):
    """Per seed the sums over the fields: the attempt of that seed."""
    return [{"seed": sd, **{k: sum(e[i] for e in col) for i, k in enumerate(NAMES)}}
            for sd, col in zip(seeds, team_split._columns(scores))]


def write_mix(folder, k, mix, week, seeds, state, older, proven):
    doc = {"teams": [{"heroes": list(h), "squares": list(q), "artifact": a} for h, q, a in mix["teams"]],
           "seeds": list(seeds),
           "source": {"tool": "tools.hunt_mix best", "place": k, "proven": proven, "mean_reach_ms": mix["value"],
                      "state": state, "older_fields": older, **dict(zip(WEEK, week)),
                      "scores": [[dict(zip(NAMES, e)) for e in s] for s in mix["scores"]]}}
    path = ensure_outside_repo(folder / f"mix-{k}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")


def best(args, out=print):
    left = Counter()
    sources = read_files(args.files, left)
    sources, ref = agree(sources, args.inputs, args.undated, left, out)
    library, stale = join(sources, ref, args.fresh_only, left)
    if sources:
        week, seeds = sources[0]["week"], sources[0]["seeds"]
        out(f"hunt-mix: group {week[0]}, std level {week[1]}, rule {week[2]}, {len(seeds)} seeds, {len(sources)} sources")
        out("library: " + ", ".join(f"field {f + 1}: {len(library.get(f, ()))} teams"
                                      for f in range(max(library, default=-1) + 1)))
        if ref:
            out(f"account state: {ref['state']} ({ref['name']}); {len(stale)} teams are of an older state")
    for reason, n in left.items():
        if n:
            out(f"left out: {n} {reason}")
    if not library:
        out("no scored team to choose from")
        return 1
    try:
        got = team_split.recombine([list(library.get(f, {}).items()) for f in range(max(library) + 1)],
                                   team_split.mean_reach, args.top)
    except ValueError as e:
        out(f"no split: {e}")
        return 1
    out(f"bound: {got['bound'] / 1000:.1f} s, the best team of each field: "
        + ", ".join(f"{v / 1000:.1f}" for v in got["field_best"]))
    proven = "proven" if got["proven"] else "not proven: the search was cut"
    if not got["best"]:
        out(f"no split without a hero or an artifact twice ({proven})")
        return 1
    out(f"best: {got['best'][0]['value'] / 1000:.1f} s mean ({proven}, {got['nodes']} nodes)")
    state = best_state(sources, library)
    if state:
        out(f"best input state: {state[0] / 1000:.1f} s mean, {state[1]} ({state[2]})")
        out(f"recombination better than every input state: {'yes' if got['best'][0]['value'] < state[0] else 'no'}")
    pick = team_split.best_of_index(len(seeds), args.attempts)
    rescore = 0
    for k, mix in enumerate(got["best"], 1):
        tot, order = totals(mix["scores"], seeds), team_split.ranked(mix["scores"])
        top = tot[order[pick]]
        older = [f + 1 for f, t in enumerate(mix["teams"]) if (f, t) in stale]
        rescore += bool(older)
        out(f"mix {k}: {mix['value'] / 1000:.1f} s mean; best of {args.attempts} = attempt {pick + 1} of {len(seeds)}: "
            f"({top['kills']} kills, {top['cost_ms']} ms); attempts: "
            + "; ".join(f"{tot[i]['kills']} kills {tot[i]['cost_ms']} ms seed {tot[i]['seed']}" for i in order)
            + f"; teams from an older state: {len(older)} of {len(mix['teams'])}")
        if args.out_dir:
            write_mix(Path(args.out_dir), k, mix, week, seeds, ref and ref["state"], older, got["proven"])
    if args.out_dir:
        out(f"written: {len(got['best'])} files mix-K.json in {args.out_dir}")
    out(f"splits that need a re-score, with a team from an older state: {rescore} of {len(got['best'])}")
    return 0


def _positive(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def parser():
    ap = argparse.ArgumentParser(prog="python -m tools.hunt_mix", description=__doc__.split("\n")[0])
    p = ap.add_subparsers(dest="cmd", required=True).add_parser("best", help="the best splits over the teams of the files")
    p.add_argument("files", nargs="+", metavar="FILE", help="results of tools.modes dream-hunt, or their x.teams.jsonl")
    p.add_argument("--top", type=_positive, default=1, metavar="K", help="how many splits (default 1)")
    p.add_argument("--out-dir", metavar="DIR", help="write mix-1.json to mix-K.json there, outside the repository")
    p.add_argument("--attempts", type=_positive, default=10, metavar="N", help="show the best of N attempts (default 10)")
    p.add_argument("--undated", action="store_true", help="count results without a team library too")
    p.add_argument("--inputs", metavar="STATE", help="the account state that counts as today's, by its name in a library "
                                                     "(default: that of the newest login)")
    p.add_argument("--fresh-only", action="store_true", help="leave out the teams of an older account state")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.out_dir:
            ensure_outside_repo(args.out_dir)
        return best(args)
    except (Refused, InsideRepoError) as e:
        print(f"hunt-mix: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
