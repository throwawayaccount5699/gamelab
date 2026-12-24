"""Run again the saved stages the account has not yet passed, and only those (OPT-65, part 3).

    .venv/bin/python -m tools.rerun plan   --acct NAME [--lines L[,L]] [--next N] [-- stage_pngs options]
    .venv/bin/python -m tools.rerun run    --acct NAME [--lines L[,L]] [--next N] [-- stage_pngs options]
    .venv/bin/python -m tools.rerun report --acct NAME [--lines L[,L]] [--next N]

Why: when the search changes, only the stages the account has not yet passed are worth searching again; the results of
stages already passed stay as they are. This command reads from the login which stages those are. It is thin on purpose:
it selects the stages and hands the list to `tools.stage_pngs.main`. It owns no search, no key and no file format. A new
search writes `<stage>-<key>.json` under a key that hashes the code (READ IN CODE tools/stage_pngs.py `result_key`,
`code_digest`), so a result file saved earlier is never overwritten.

Rules (ours; each is a rule of this tool, not a client fact):
- a stage is saved when a result file of the account holds it: a row of `gamelab.web.data.saved_entries` over
  `tools.frontier.lineup_dirs()` whose stage is an integer, whose recorded account is the account's
  (`gamelab.accounts.result_is_of`), whose `inputs.what_if` is empty and which has no `inputs.battle` (a `--battle`
  run is a mode battle, not a stage). A stage in several files counts once;
- a stage is passed when it is before `first + point` of its line, the rule of `tools.frontier.cleared_counts`
  (mirrored here: that function counts verdicts and gives no position; READ IN CODE tools/frontier.py). `curStageID`
  is not read, so a finished line gives no stage; when it differs from `first + point` on a line with points, one
  line says so. A line the login does not list is at its first stage. A passed stage is never handed to
  `tools.stage_pngs`;
- the scope is the lines in progress (`tools.frontier.classify_lines`: points above 0, and a regular line or a line
  of the current phase), or the lines `--lines` names by their StageLineType (a line not in progress is allowed and
  marked). Not-passed saved stages of every other line are counted and listed, not run;
- `--next N` takes the first N not-passed saved stages of each line in scope, in stage order;
- a saved stage on no line of the season's catalog is counted on a line of its own and never run.

`plan` prints the counts, one line per line with line-relative stage numbers, then calls
`stage_pngs.main([stages..., "--plan", "--acct", NAME, options after --])`, which prints how many are saved under
today's key, how many it would search and the time range. It plays, draws and writes nothing. `run` makes the same
selection and calls `stage_pngs.main` without `--plan`: that searches, so it is run only when the maintainer asked
for it (AGENTS.md, "The maintainer decides runs"). The options after `--` reach `tools.stage_pngs` unchanged; a Stage
ID, `--acct` or `--uid` there is refused (the command selects the stages and the account), and so is `--rerun` under
`plan` (it would count every stage as one to search). With no `--effort` (and no `--fit`) after `--`,
`tools.stage_pngs` uses its default effort (`tools.lineup.DEFAULT_EFFORT`), which is a bigger pass than a saved
result of a lower effort: one line says so and counts the selected stages whose result files of the account are all
of a lower effort (`inputs.effort`; a file with no effort or with `custom` is not counted as lower). Result files
that cannot be read are counted on a line of their own (`unreadable files: k`, as `tools.frontier report` counts
them); a stage whose only file is unreadable is not saved.

`report` reads only. Over the stages in scope it takes, per stage, the newest result file of the account (by the
file's modification time, then its name) whose `inputs.key` is `time` (OPT-65 part 1) and counts: stages with such a
file, with a winner, won on every seed; on the stages where two or more teams win every seed, how often the fastest
winning row is not the one with the most damage, and the median seconds a battle it saves. All of these read the
same rows (`scored_rows`): per ranked team its `placed` row when the search placed it, else its `ranking` row, and
the artifact rows of its placed order, which are the rows `gamelab.web.data.winners` chooses from. Only the least
time and the most damage are taken over them, so no key is built here. And, when placed rows carry `twin_cases`
(OPT-65 part 2), which case gave the best ranked twins team its squares and how often the stage's best team (the
first of `winners`, the reader the site uses) holds no twins hero. ASSUMED: the `twin_cases`
shape is the one the plan states for part 2 (a list of {"between", "placements", "slots", ...} on a placed row); no
such row exists yet, so that part is tested on synthetic rows only.

The output is counts, line numbers (StageLineType) and line-relative stage numbers: no uid and no absolute Stage ID
of its own (the Stage IDs are in the argument list given to `tools.stage_pngs`, whose output is its own). Exit code
0 when the counts are printed (also for nothing to run), 1 when there is no login or no template (the reason on
stderr), 2 for a bad option, an unknown account or an unknown line. The account context comes from
`tools.frontier.load_context`; the lupa host and the captures load there, so the pure functions below run with no
game data.
"""
import argparse
import statistics
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.accounts import result_is_of  # noqa: E402
from tools import frontier  # noqa: E402

KEY_TIME = "time"  # `inputs.key` of a result ranked by (wins, lower time, damage): OPT-65 part 1
CASE_WORDS = {1: "one", 2: "two", 3: "three"}


# ---- pure: which stages are saved, which are passed, the selection ---------------------------------------------------

def own_entries(entries, uid, unlabelled=None):
    """The `saved_entries` rows that make a stage saved for `uid`: an integer stage, the account's own result, no
    what-if and no `--battle`."""
    for e in entries:
        inputs = e["inputs"] if isinstance(e["inputs"], dict) else {}
        if not isinstance(e["stage"], int) or isinstance(e["stage"], bool):
            continue
        if inputs.get("what_if") or inputs.get("battle") is not None:
            continue
        acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        if result_is_of(acc, uid, unlabelled):
            yield e


def saved_stages(entries, uid, unlabelled=None):
    """The set of Stage IDs with a result of the account."""
    return {e["stage"] for e in own_entries(entries, uid, unlabelled)}


def select(progress, catalog, phase, saved, lines=None, next_n=None):
    """The counts and the stage list. `progress` is {line: {"cur", "point"}} (frontier.read_progress), `catalog` as
    tools.stage_lines.build_catalog, `phase` the current phase number or None, `saved` the set of saved Stage IDs,
    `lines` the StageLineTypes of `--lines` or None (the lines in progress), `next_n` the `--next` number or None.
    Returns {"saved", "passed", "not_passed", "in_scope", "other", "off_catalog", "named", "lines": [{"line", "kind",
    "in_progress", "left" (not passed on the line), "count", "first", "last" (line-relative numbers of the stages
    taken)}], "others": [{"line", "kind", "count"}], "mismatch" (lines with points whose `cur` is not `first +
    point`), "stages": [Stage ID]}. Raises ValueError for a line of `lines` that the catalog does not hold, or one
    given twice."""
    rows = {r["line"]: r for r in catalog["lines"] if r["first"] is not None}
    live = [row["line"] for row, _, _ in frontier.classify_lines(progress, catalog, phase)[0]]
    if lines is None:
        scope = live
    else:
        if len(set(lines)) != len(lines):
            raise ValueError("--lines: a line is given twice")
        unknown = [n for n in lines if n not in rows]
        if unknown:
            raise ValueError(f"--lines: no stage line {', '.join(map(str, unknown))} in the catalog of season "
                             f"{catalog['season']} (lines: {', '.join(map(str, sorted(rows)))})")
        scope = sorted(lines)
    left, passed, off = {}, 0, 0
    for s in sorted(saved):
        row = next((r for r in rows.values() if r["first"] <= s <= r["last"]), None)
        if row is None:
            off += 1
            continue
        p = progress.get(row["line"])
        # Passed is before `first + point`, as frontier.cleared_counts has it (mirrored: it returns counts, not a
        # position). `cur` is not read. ASSUMED: on a finished line the login keeps curStageID at the last stage
        # with point equal to the line's count; frontier.line_position
        # trusts a curStageID on the line and would hand that passed stage over again.
        pos = row["first"] + max(0, p["point"]) if p else row["first"]
        if s < pos:
            passed += 1
        else:
            left.setdefault(row["line"], []).append(s)
    out_lines, stages = [], []
    for n in scope:
        mine = left.get(n, [])
        take = mine if next_n is None else mine[:next_n]
        first = rows[n]["first"]
        out_lines.append({"line": n, "kind": rows[n]["kind"], "in_progress": n in live, "left": len(mine),
                          "count": len(take), "first": take[0] - first + 1 if take else None,
                          "last": take[-1] - first + 1 if take else None})
        stages += take
    others = [{"line": n, "kind": rows[n]["kind"], "count": len(v)} for n, v in sorted(left.items()) if n not in scope]
    in_scope = sum(x["left"] for x in out_lines)
    not_passed = sum(len(v) for v in left.values())
    mismatch = sum(1 for n, p in progress.items()
                   if n in rows and p["point"] > 0 and p["cur"] != rows[n]["first"] + p["point"])
    return {"saved": passed + not_passed, "passed": passed, "not_passed": not_passed, "in_scope": in_scope,
            "other": not_passed - in_scope, "off_catalog": off, "named": lines is not None, "lines": out_lines,
            "others": others, "mismatch": mismatch, "stages": stages}


def plan_lines(sel):
    """The lines `plan` and `run` print before `tools.stage_pngs` is called: the counts, then one line per line."""
    scope = "lines named by --lines" if sel["named"] else "lines in progress"
    out = [f"saved stages of the account: {sel['saved']}; passed, left as they are: {sel['passed']}; not passed: "
           f"{sel['not_passed']} ({scope}: {sel['in_scope']}; other lines: {sel['other']}, not run)"]
    for x in sel["lines"]:
        head = f"  line {x['line']} ({x['kind']})" + ("" if x["in_progress"] else ", not in progress")
        if not x["count"]:
            out.append(f"{head}: no saved stage that is not passed")
            continue
        cut = f" (the first {x['count']} of {x['left']} not passed)" if x["count"] < x["left"] else ""
        out.append(f"{head}: stages {x['first']} to {x['last']} of the line, {x['count']} stages{cut}")
    for x in sel["others"]:
        out.append(f"  line {x['line']} ({x['kind']}), not in scope: {x['count']} stages not passed, not run")
    if sel["off_catalog"]:
        out.append(f"saved stages on no line of the season's catalog: {sel['off_catalog']} (not counted above, not "
                   f"run)")
    if sel["mismatch"]:
        out.append(f"curStageID differs from first + point on {sel['mismatch']} lines of the login: the points decide "
                   f"which stages are passed")
    return out


def lower_effort_stages(entries, uid, stages, order, default, unlabelled=None):
    """How many of `stages` hold only result files of the account whose `inputs.effort` is an effort before
    `default` in `order` (the efforts, smallest first). A file with no effort, or with one not in `order` (`custom`),
    is not lower, so its stage is not counted."""
    rank = {name: i for i, name in enumerate(order)}
    want, lower = set(stages), {}
    for e in own_entries(entries, uid, unlabelled):
        if e["stage"] in want:
            eff = e["inputs"].get("effort")
            below = isinstance(eff, str) and rank.get(eff, len(rank)) < rank[default]
            lower[e["stage"]] = lower.get(e["stage"], True) and below
    return sum(lower.values())


def effort_line(count, total, order, default):
    """The line `plan` and `run` print when nothing after `--` names the effort."""
    below = order[:list(order).index(default)]
    hint = f" (-- --effort {below[-1]} gives a pass of that size)" if below else ""
    return (f"effort: none named after --, so tools.stage_pngs uses its default, {default}; {count} of {total} "
            f"selected stages hold only saved files of a lower effort{hint}")


# ---- pure: the report over the results under the time key ------------------------------------------------------------

def timed_docs(entries, uid, stages, unlabelled=None):
    """{stage: stage document} for the stages of `stages` that have a result of the account with `inputs.key ==
    "time"`: the newest such file (the entry's `mtime`, then its file name)."""
    want, best = set(stages), {}
    for e in own_entries(entries, uid, unlabelled):
        if e["stage"] not in want or e["inputs"].get("key") != KEY_TIME:
            continue
        rank = (e.get("mtime", 0), e["file"])
        if e["stage"] not in best or rank > best[e["stage"]][0]:
            best[e["stage"]] = (rank, e["doc"])
    return {s: doc for s, (_, doc) in best.items()}


def scored_rows(doc):
    """The scored rows of a stage document's ranked teams, each as {"team", "wins", "seeds", "damage"} plus "ms" when
    the row has it: per team its `placed` row when the search placed it (else its `ranking` row), then the rows of
    the artifact phase for its placed order. These are the rows `gamelab.web.data.winners` chooses a team's score
    from; every count of `report_counts` reads them, so a team that wins every seed only with an artifact counts
    the same way in each."""
    out = []
    for r in doc["ranking"]:
        p = next((p for p in doc.get("placed", []) if sorted(p["team"]) == sorted(r["team"])), None)
        srcs = [p or r]
        if p:
            a = next((a for a in doc.get("artifacts", []) if a["order"] == p["order"]), None)
            srcs += a["ranking"] if a else []
        for src in srcs:
            row = {"team": r["team"], "wins": src["wins"], "seeds": r["seeds"], "damage": src["damage"]}
            if "ms" in src:
                row["ms"] = src["ms"]
            out.append(row)
    return out


def report_counts(stages, docs, twin_ids=()):
    """The counts of `report` over `stages` (the stages in scope) and `docs` (`timed_docs`). `twin_ids` are the hero
    ids that make a team a twins team. Returns {"stages", "timed", "malformed", "winner", "all_seeds", "multi",
    "differ", "median" (seconds a battle, None when `differ` is 0), "twin_stages", "cases" ({between: stages}, 0 =
    none of the cases), "no_twins"}. "winner", "all_seeds" and "multi" read the same rows (`scored_rows`): a winner
    is a row with a win, "all_seeds" a row that wins every seed, "multi" two or more teams with such a row; over
    those rows the fastest is the one with the least `ms` and "the most damage" the one with the most, so no key
    is built here. A document whose rows that win every seed carry no `ms` is counted as malformed: under the time
    key every scored row has it."""
    from gamelab.web.data import winners
    c = Counter()
    saved_secs, cases = [], Counter()
    for s in stages:
        doc = docs.get(s)
        if doc is None:
            continue
        try:
            win = winners(doc, 0)
            rows = scored_rows(doc)
            full = [r for r in rows if r["seeds"] and r["wins"] == r["seeds"]]
            fast = min(full, key=lambda r: (r["ms"], -r["damage"]), default=None)
            most = max(full, key=lambda r: (r["damage"], -r["ms"]), default=None)
            placed = [p for p in doc.get("placed", []) if p.get("twin_cases")]
            best = next((p for w in win for p in placed if sorted(p["team"]) == sorted(w["team"])), None)
            case = None if best is None else next(
                (k["between"] for k in best["twin_cases"] if k.get("placements") and k.get("slots") is not None
                 and k.get("slots") == best.get("slots")), 0)
        except (KeyError, TypeError, AttributeError):
            c["malformed"] += 1
            continue
        c["timed"] += 1
        c["winner"] += any(r["wins"] >= 1 for r in rows)
        c["all_seeds"] += bool(full)
        if len({tuple(sorted(r["team"])) for r in full}) >= 2:
            c["multi"] += 1
            if fast["ms"] < most["ms"]:
                c["differ"] += 1
                saved_secs.append((most["ms"] - fast["ms"]) / 1000 / most["seeds"])
        if placed:
            c["twin_stages"] += 1
            if case is not None:
                cases[case] += 1
            c["no_twins"] += bool(win) and not set(win[0]["team"]) & set(twin_ids)
    return {"stages": len(stages), **{k: c[k] for k in ("timed", "malformed", "winner", "all_seeds", "multi", "differ",
                                                        "twin_stages", "no_twins")},
            "median": statistics.median(saved_secs) if saved_secs else None, "cases": dict(sorted(cases.items()))}


def report_lines(sel, rep):
    """The lines `report` prints: counts only."""
    scope = "lines named by --lines" if sel["named"] else "lines in progress"
    out = [f"stages in scope: {rep['stages']} on {len(sel['lines'])} lines ({scope})",
           f"with a result under the time key: {rep['timed']} of {rep['stages']}; with a winner: {rep['winner']}; won "
           f"on every seed: {rep['all_seeds']}",
           f"fastest winner differs from the team with the most damage on {rep['differ']} of {rep['multi']} stages "
           f"with two or more teams winning every seed; median seconds saved a battle: "
           + ("-" if rep["median"] is None else f"{rep['median']:.1f}")]
    if rep["malformed"]:
        out.append(f"results under the time key that could not be read as a stage document: {rep['malformed']}")
    if rep["twin_stages"]:
        cases = ", ".join(f"{CASE_WORDS.get(k, k)} between {rep['cases'].get(k, 0)}" for k in (1, 2, 3))
        out.append(f"twin cases on {rep['twin_stages']} stages; the best twins team stands on the squares of: {cases}, "
                   f"none of the cases {rep['cases'].get(0, 0)}; the best team has no twins on {rep['no_twins']}")
    return out


# ---- the command ---------------------------------------------------------------------------------------------------

def read_entries(dirs):
    """(rows, unreadable): every `saved_entries` row of the folders `dirs`, each with `mtime` (its file's modification
    time, ns), and how many files of those folders could not be read as a result."""
    from gamelab.web.data import saved_entries
    out, seen, unreadable = [], {}, 0
    for d in dirs:
        rows, _, bad = saved_entries(d)
        unreadable += bad
        for e in rows:
            path = Path(d) / e["file"]
            if path not in seen:
                seen[path] = path.stat().st_mtime_ns
            out.append(dict(e, mtime=seen[path]))
    return out, unreadable


def _lines_arg(text):
    try:
        out = [int(p) for p in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a list of stage line numbers (StageLineType), as 2 or 2,3") \
            from None
    if len(set(out)) != len(out):
        raise argparse.ArgumentTypeError("a line is given twice")
    return out


def _next_arg(text):
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError("must be a whole number, 1 or more")
    return n


def check_tail(ap, tail, cmd):
    """The options after `--`, parsed as `tools.stage_pngs` will parse them, or None without any. Exit 2 for an
    option it does not have, a Stage ID, an account, and `--rerun` under `plan`. The parser is a copy of
    stage_pngs.main's (that file is not edited for this): an option added there and not here is refused here."""
    if not tail:
        return None
    if cmd == "report":
        ap.error("-- is for plan and run: report passes nothing on")
    from tools import lineup
    tp = argparse.ArgumentParser(prog=f"tools.rerun {cmd} -- ...")
    tp.add_argument("stages", type=int, nargs="*")
    tp.add_argument("--captures", type=Path, nargs="+")
    tp.add_argument("--rerun", action="store_true")
    tp.add_argument("--min-wins", type=int, default=1)
    tp.add_argument("--art", type=Path)
    tp.add_argument("--plan", action="store_true")
    lineup.add_run_options(tp)
    ns = tp.parse_args(tail)
    if ns.stages:
        ap.error("a Stage ID after --: the command selects the stages")
    if ns.acct is not None or ns.uid is not None:
        ap.error("--acct and --uid after --: the account is the one --acct names before --")
    if ns.rerun and cmd == "plan":
        ap.error("--rerun after -- is for run: under plan every stage would count as one to search")
    try:
        lineup.check_account_from(ns.account_from)
    except ValueError as e:
        ap.error(str(e))
    return ns


def main(argv=None, load=None, entries=None, stage_main=None):
    """`load(args, err)` stands in for `frontier.load_context`, `entries()` for the saved results read from the work
    folders and `stage_main(argv)` for `tools.stage_pngs.main` (tests)."""
    from tools import accounts
    ap = argparse.ArgumentParser(prog="tools.rerun", description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("plan", "the counts, the lines and tools.stage_pngs --plan; plays, draws and writes nothing"),
                       ("run", "the same selection, searched and drawn by tools.stage_pngs (the maintainer decides)"),
                       ("report", "counts over the results under the time key; reads only")):
        sp = sub.add_parser(name, help=text, allow_abbrev=False)
        accounts.add_argument(sp)
        sp.add_argument("--lines", type=_lines_arg, action=accounts._Once, default=None, metavar="L[,L]",
                        help="the stage lines to take (StageLineType; default: the lines in progress)")
        sp.add_argument("--next", type=_next_arg, action=accounts._Once, default=None, metavar="N", dest="next_n",
                        help="only the first N not-passed saved stages of each line")
    argv = list(sys.argv[1:] if argv is None else argv)
    tail = []
    if "--" in argv:
        i = argv.index("--")
        argv, tail = argv[:i], argv[i + 1:]
    a = ap.parse_args(argv)
    if a.acct is None:
        ap.error("--acct NAME is required (python -m tools.accounts list)")
    ns = check_tail(ap, tail, a.cmd)
    dirs = None if entries else frontier.lineup_dirs()  # before the context moves the work folder (as frontier report)
    err = lambda m: print(m, file=sys.stderr)  # noqa: E731
    args = SimpleNamespace(acct=a.acct, uid=None, season=frontier.SEASON, when="now",
                           captures=[str(p) for p in ns.captures] if ns and ns.captures else None,
                           account_from=ns.account_from if ns else None)
    ctx = (load or frontier.load_context)(args, err)
    if ctx is None:
        return 1
    rows, unreadable = (entries(), 0) if entries else read_entries(dirs)
    notes = [f"unreadable files: {unreadable}"] if unreadable else []
    uid, unlabelled = ctx["uid"], ctx.get("unlabelled")
    try:
        sel = select(ctx["progress"], ctx["catalog"], ctx["phase"], saved_stages(rows, uid, unlabelled), a.lines,
                     a.next_n)
    except ValueError as e:
        err(f"rerun: {e}")
        return 2
    if a.cmd == "report":
        from tools.lineup import TWIN_HEROES
        rep = report_counts(sel["stages"], timed_docs(rows, uid, sel["stages"], unlabelled), set(TWIN_HEROES))
        print("\n".join(report_lines(sel, rep) + notes))
        return 0
    print("\n".join(plan_lines(sel) + notes))
    if not sel["stages"]:
        print("nothing to run")
        return 0
    if ns is None or (ns.effort is None and ns.fit is None):
        from tools import lineup
        order = tuple(lineup.EFFORTS)
        print(effort_line(lower_effort_stages(rows, uid, sel["stages"], order, lineup.DEFAULT_EFFORT, unlabelled),
                          len(sel["stages"]), order, lineup.DEFAULT_EFFORT))
    if stage_main is None:
        from tools import stage_pngs
        stage_main = stage_pngs.main
    return stage_main([*map(str, sel["stages"]), *(["--plan"] if a.cmd == "plan" else []), "--acct", a.acct,
                       *tail]) or 0


if __name__ == "__main__":
    sys.exit(main())
