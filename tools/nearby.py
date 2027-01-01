"""Nearby winners first (OPT-44): the winning teams of the stages next to a stage, as a reduced hero pool.

Why: the winners of neighbouring stages on one line are mostly the same heroes. A search over the 7 or 9 heroes most
frequent in their best teams plays 21 or 126 teams instead of the full phase 1, and `tools.stage_pngs --pool` takes
exactly such a pool (tools/lineup.py: `--pool` makes the hero pool exactly the heroes given, in that order).

Three commands:
- `backtest` asks, for every stage that played at least 1,500 distinct teams at site `team`, whether the pool built
  from its lower neighbours held one of its winners. It reads the history store (`<work>/history/battles.db`) with a
  read-only URI, never through `tools.history.Store` (which runs the schema script), in one pass over the sightings.
- `plan` prints, per stage, the sources and the teams per rung. It reads the store by stage (`sightings_by_stage`,
  never by `battle_key`: no index) and starts no process.
- `run` plays the ladder: per stage, ascending, a `tools.stage_pngs <stage> --pool ... --place 0` child per rung, then
  the plain command as the fallback. The children write the share folder and the history store (they merge their
  spool before they exit, so the next stage sees a win); this module itself only reads the store. It adds no
  game file and changes no existing tool.

Definitions (READ IN CODE: tools/history.py schema):
- a win is a stored battle with `result = 1` and no `error`, sighted with source `optimizer`;
- a stage is the text in `sightings.stage`; only all-digit text counts, error rows and losses are ignored;
- a hero set is the heroes (`units` rows of kind `hero`) of a battle, order ignored; its entry keeps the order and
  the damage of its highest-damage win;
- only site `team` counts: a rung plays pool order on the template's squares (`--place 0`), nothing else;
- a source of a stage is a stage within `--span` ids (lower or higher; `backtest` lower only), of the same line (the
  `sightings.line` column), with a win at site `team`, of any size; nearest first, lower before higher on a tie, at most `--sources`, never the stage itself;
- `backtest` targets played at least 1,500 distinct teams at site `team`, have a team-site win and a source;
- `backtest` prints a third line, the chained count: stages walk in ascending order and each sees only what the ladder
  would have left behind (the winners inside the winning rung's pool).

    .venv/bin/python -m tools.nearby plan STAGE [STAGE ...] [--redo] [same options]   # starts nothing
    .venv/bin/python -m tools.nearby run STAGE [...] [--fallback full|none] [common options] [-- fallback options]
    .venv/bin/python -m tools.nearby backtest [--pool-size 7,9] [--span 10] [--sources 3] [--shortlist 20] [--history-dir DIR]
"""
import argparse
import collections
import json
import math
import sqlite3
import sys
import time
import urllib.parse
from pathlib import Path

MIN_POOL = 5  # a team is five heroes; a smaller pool cannot hold one
FULL_TEAMS = 1500  # played at least 1,500 distinct teams at site `team` (backtest targets)

Team = collections.namedtuple("Team", "key order damage")  # key: sorted hero ids; order: played order


def open_ro(path):
    """The store at `path` (a file), read-only. Raises FileNotFoundError when it is missing."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"no store at {path}")
    return sqlite3.connect(f"file:{urllib.parse.quote(str(path.resolve()))}?mode=ro", uri=True, timeout=60)


def _heroes(units):
    return tuple(u[1] for u in json.loads(units) if u[0] == "hero")


def _add(teams, units, damage):
    order = _heroes(units)
    key = tuple(sorted(order))
    best = teams.get(key)
    if best is None or (damage or 0) > best.damage:
        teams[key] = Team(key, order, damage or 0)


def winning_teams(db, stage, uid=None):
    """{key: Team}: one entry per hero set with a win sighted at `stage` by the optimizer at site `team`, read through
    the (stage, source) index. A rung plays pool order on the template's squares, which is site `team` only. A stage
    that is not all digits has none. `uid` (the chosen account) keeps only that account's battles."""
    stage = str(stage)
    teams = {}
    if not stage.isdigit():
        return teams
    q = ("SELECT b.units, b.damage FROM sightings s JOIN battles b ON b.battle_key = s.battle_key "
         "WHERE s.stage = ? AND s.source = 'optimizer' AND s.site = 'team' AND b.result = 1 AND b.error IS NULL")
    args = (stage,)
    if uid is not None:
        q += " AND b.uid = ?"
        args += (uid,)
    for units, damage in db.execute(q, args):
        _add(teams, units, damage)
    return teams


def line_of(db, stage):
    """The line column of `stage`'s sightings (the smallest, as text), or None when the store has none."""
    row = db.execute("SELECT MIN(line) FROM sightings WHERE stage = ?", (str(stage),)).fetchone()
    return None if row is None else row[0]


def sources(get, stage, span=10, count=3, lower_only=False, line=None):
    """Up to `count` stages near `stage` that hold a win: `get(x)` gives `(line, teams)` or None for stage id `x`.
    Within `span` ids, never `stage` itself, nearest first, lower before higher on a tie; `lower_only` drops the higher
    ones. A source of another line is out (`line`, else the line of the nearest stage that holds a win)."""
    cands = [(abs(d), d > 0, stage + d) for d in range(-span, span + 1) if d and not (lower_only and d > 0)]
    out = []
    for _, _, x in sorted(cands):
        if x < 1:
            continue
        got = get(x)
        if not got or not got[1]:
            continue
        if line is None:
            line = got[0]
        if got[0] == line:
            out.append((x, got[1]))
            if len(out) == count:
                break
    return out


def shortlist(srcs, top=20):
    """Up to `top` hero sets: nearest source first; within a source by highest damage, then key. One entry per hero
    set (the nearest source's wins)."""
    seen, out = set(), []
    for _, teams in srcs:
        for t in sorted(teams.values(), key=lambda t: (-t.damage, "-".join(map(str, t.key)))):
            if t.key not in seen:
                seen.add(t.key)
                out.append(t)
                if len(out) == top:
                    return out
    return out


def reduced_pool(short, m):
    """The `m` heroes most frequent in the shortlist (ties by hero id), ordered by majority pairwise precedence in the
    played orders, then frequency, then id. Fewer than `m` heroes gives a smaller pool; fewer than 5, none."""
    freq = collections.Counter(h for t in short for h in set(t.order))
    chosen = [h for h, _ in sorted(freq.items(), key=lambda x: (-x[1], x[0]))][:m]
    if len(chosen) < MIN_POOL:
        return []
    before = collections.Counter()  # (a, b): teams in which a is played before b
    for t in short:
        o = [h for h in t.order if h in chosen]
        for i, a in enumerate(o):
            for b in o[i + 1:]:
                before[(a, b)] += 1
    score = {h: sum(before[(h, g)] > before[(g, h)] for g in chosen if g != h) for h in chosen}
    return sorted(chosen, key=lambda h: (-score[h], -freq[h], h))


def read_all(db, uid=None):
    """One pass over the optimizer's sightings: ({stage: (line, {key: Team} of wins at any site)},
    {stage: set of team_keys played at site `team`}, {stage: {key: Team} of wins at site `team`}). Stages that are not
    all digits, error rows and losses are ignored. `uid` keeps only that account's battles."""
    wins, played, team_wins = {}, collections.defaultdict(set), {}
    q = ("SELECT s.stage, s.line, s.site, b.team_key, b.damage, CASE WHEN b.result = 1 THEN b.units END "
         "FROM sightings s JOIN battles b ON b.battle_key = s.battle_key "
         "WHERE s.source = 'optimizer' AND b.error IS NULL")
    if uid is not None:
        q += " AND b.uid = ?"
    for stage, line, site, team_key, damage, units in db.execute(q, () if uid is None else (uid,)):
        if not str(stage).isdigit():
            continue
        x = int(stage)
        if site == "team":
            played[x].add(team_key)
        if units is not None:
            w = wins.setdefault(x, (line, {}))
            if line is not None and (w[0] is None or str(line) < str(w[0])):
                wins[x] = w = (line, w[1])
            _add(w[1], units, damage)
            if site == "team":
                _add(team_wins.setdefault(x, {}), units, damage)
    return wins, played, team_wins


def backtest(db, sizes=(7, 9), span=10, count=3, top=20, min_teams=FULL_TEAMS, uid=None):
    """(hits {m: n}, targets, chained {m: won, "neither": n}).
    Sources: lower stages of the same line with a team-site win, of any size. Targets: stages that played `min_teams`
    distinct teams at site `team`, with a team-site win and a source. A hit is a target winner whose heroes all lie in
    the pool. Chained: stages walk in ascending order and each sees only what the ladder would have left behind, the
    winners inside the pool of the rung that won it (all of its team-site winners when no rung did)."""
    wins, played, team_wins = read_all(db, uid)
    line = {x: wins[x][0] for x in team_wins}
    full = {x: (line[x], team_wins[x]) for x in team_wins}
    hits = {m: 0 for m in sizes}
    targets = 0
    for x in sorted(full):
        srcs = sources(full.get, x, span, count, lower_only=True, line=line[x])
        if not srcs or len(played[x]) < min_teams:
            continue
        targets += 1
        short = shortlist(srcs, top)
        for m in sizes:
            pool = set(reduced_pool(short, m))
            hits[m] += any(set(k) <= pool for k in full[x][1])
    chained = {m: 0 for m in sizes}
    chained["neither"] = 0
    known = {}
    for x in sorted(full):
        srcs = sources(known.get, x, span, count, lower_only=True, line=line[x])
        w = full[x][1]
        if not srcs:
            known[x] = (line[x], w)
            continue
        short = shortlist(srcs, top)
        won, last = None, None
        for m in sizes:
            pool = set(reduced_pool(short, m))
            if not pool or pool == last:
                continue
            last = pool
            inside = {k: t for k, t in w.items() if set(k) <= pool}
            if inside:
                won = m
                known[x] = (line[x], inside)
                break
        if won is None:
            known[x] = (line[x], w)
        if len(played[x]) >= min_teams:
            chained[won if won is not None else "neither"] += 1
    return hits, targets, chained


def _sizes(text):
    try:
        sizes = [int(p) for p in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r}: want integers like 7,9") from None
    if any(s < MIN_POOL for s in sizes) or sizes != sorted(set(sizes)):
        raise argparse.ArgumentTypeError(f"{text!r}: want strictly rising sizes of at least {MIN_POOL}")
    return sizes


def _pos(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError(f"{text}: want 1 or more")
    return n


def _store_path(history):
    from tools import history as hist
    return hist.history_dir(history, cli=True) / "battles.db"


def ladder(get, stage, line, sizes, span=10, count=3, top=20):
    """(source stage ids nearest first, [(m, pool)]) for `stage`. `get(x)` gives `(line, teams)` or None. One pool per
    size, rising; a pool that is empty or holds the same heroes as the one before is dropped. No rung: no sources
    are reported (a source of one 4-hero team gives no pool). `run` (step 4) calls this too."""
    srcs = sources(get, stage, span, count, line=line)
    short = shortlist(srcs, top)
    rungs, last = [], None
    for m in sizes:
        pool = reduced_pool(short, m)
        if not pool or (last is not None and set(pool) == last):
            continue
        last = set(pool)
        rungs.append((m, pool))
    return ([x for x, _ in srcs] if rungs else []), rungs


def _stage(text):
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"{text!r}: want a stage number")
    return int(text)


def _set_work_dir():
    """As tools.stage_pngs `_context`: with GAMELAB_WORK_DIR unset, the hot-update work folder when it exists."""
    import os
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)


def _config_lines(stages):
    """{stage: line} from the game config (`lineup.stage_rows`, the value stored in `sightings.line`). SystemExit
    from an unknown stage or a group with several fields passes through."""
    from gamelab.sim import host
    from tools import lineup
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    return {s: row[2] for s, row in lineup.stage_rows(stages).items()}


def _share_dir(stage, name=None):
    """`work_dir("share")/<stage>`, with the account's folder between when the registry names one."""
    from tools import accounts
    return accounts.area(name, "share") / str(stage)


def _png_count(share_dir, stage):
    d = Path(share_dir(stage))
    return len(list(d.glob("*.png"))) if d.is_dir() else 0


def stage_ladder(a, stage, line, cache=None):
    """`ladder` for one stage on a store opened now (so a win merged by an earlier stage is seen) and closed again.
    No store file: no source."""
    path = _store_path(a.history_dir)
    if not path.is_file():
        return [], []
    db = open_ro(path)
    cache = {} if cache is None else cache
    line = str(line)

    def get(x):
        if x not in cache:
            ln = line_of(db, x)
            cache[x] = None if ln is None or str(ln) != line else (line, winning_teams(db, x, getattr(a, "uid", None)))
        return cache[x]
    try:
        return ladder(get, stage, line, a.pool_size, a.span, a.sources, a.shortlist)
    finally:
        db.close()


def plan(stages, a, lines, share_dir, out=print):
    """Print one line per stage and the totals; start nothing. Returns (skipped, with a ladder, with no source)."""
    skipped = laddered = nosource = fallback_only = 0
    for stage in sorted(stages):
        n = _png_count(share_dir, stage)
        if n and not a.redo:
            skipped += 1
            out(f"{stage}: skipped ({n} PNGs)")
            continue
        if n:  # --redo: a rung would make stage_pngs delete the PNGs of the other key
            fallback_only += 1
            out(f"{stage}: has {n} PNGs: fallback only")
            continue
        srcs, rungs = stage_ladder(a, stage, lines[stage])
        if not rungs:
            nosource += 1
            out(f"{stage}: no source")
            continue
        laddered += 1
        out(f"{stage}: sources {', '.join(map(str, srcs))}; "
            + ", ".join(f"rung {m}: {math.comb(len(pool), 5)} teams" for m, pool in rungs))
    out(f"{len(stages)} stages: {skipped} skipped, {laddered} with a ladder, {nosource} with no source"
        + (f", {fallback_only} fallback only" if fallback_only else ""))
    return skipped, laddered, nosource


# --- run ---------------------------------------------------------------------------------------------------------

# options forwarded verbatim to every child: (flag, takes a list of values, repeatable)
COMMON = ("--captures", "--seeds", "--top", "--ults", "--buff-date", "--workers", "--uid", "--acct", "--account",
          "--account-from", "--min-wins")
REFUSED_IN_TAIL = COMMON + ("--pool", "--plan", "--history")


def _common_argv(a):
    out = []
    if a.captures:
        out += ["--captures", *a.captures]
    for flag, val in (("--seeds", a.seeds), ("--top", a.top), ("--ults", a.ults), ("--buff-date", a.buff_date),
                      ("--workers", a.workers), ("--acct", getattr(a, "acct", None)),
                      ("--uid", None if getattr(a, "acct", None) else a.uid), ("--account", a.account),
                      ("--min-wins", a.min_wins)):
        if val is not None:
            out += [flag, str(val)]
    for v in a.account_from or []:
        out += ["--account-from", v]
    return out


def _check_tail(ap, tail, fallback):
    """The options after `--` go to the fallback only: exit 2 for anything it cannot take."""
    if not tail:
        return
    if fallback == "none":
        ap.error("options after -- reach only the fallback, and --fallback none runs none")
    for tok in tail:
        flag = tok.split("=", 1)[0]
        if flag in REFUSED_IN_TAIL:
            ap.error(f"{flag} after --: {'a common option goes before --' if flag in COMMON else 'run sets it itself'}")
    from tools import lineup
    tp = argparse.ArgumentParser(prog="tools.nearby run -- ...", allow_abbrev=False)
    tp.add_argument("--rerun", action="store_true")
    lineup.add_run_options(tp)
    tp.parse_args(tail)


def _index_state(path):
    try:
        st = Path(path).stat()
        return Path(path).read_bytes(), st.st_mtime_ns
    except OSError:
        return None


def _call_stage(call, argv, env, index_path):
    """(exit status ok and index fresh and valid?, files listed) of one child call; a failed call gives (False, [])."""
    before = _index_state(index_path)
    code = call(argv, env)
    if code != 0:
        return False, []
    after = _index_state(index_path)
    if after is None or after == before:
        return False, []
    try:
        files = json.loads(after[0].decode("utf-8")).get("files")
    except (ValueError, AttributeError):
        return False, []
    if not isinstance(files, list):
        return False, []
    return True, files


def run(stages, a, lines, share_dir, call, tail, env, out=print):
    """The ladder per stage, then the fallback. Returns the counts dict; prints the summary on the way out (also on
    an interrupt, which it re-raises)."""
    base = [sys.executable, "-m", "tools.stage_pngs"]
    common = _common_argv(a)
    n = collections.Counter()
    sizes = list(a.pool_size)

    def summary():
        rungs = ", ".join(f"rung {m} won {n[m]}" for m in sizes)
        out(f"skipped {n['skipped']}, {rungs}, short or full search won {n['full']}, no winner {n['none']}, "
            f"not searched in full {n['nofull']}, failed {n['failed']}; calls failed {n['calls_failed']}")
    try:
        for stage in sorted(stages):
            if _png_count(share_dir, stage) and not a.redo:
                n["skipped"] += 1
                out(f"{stage}: skipped")
                continue
            index_path = Path(share_dir(stage)) / "index.json"
            # a stage that holds PNGs never gets a rung: stage_pngs removes the PNGs of any other key (sync_folder)
            srcs, rungs = ([], []) if _png_count(share_dir, stage) else stage_ladder(a, stage, lines[stage])
            last_failed, outcome = False, None

            def attempt(argv):
                nonlocal last_failed
                ok, files = _call_stage(call, argv, env, index_path)
                last_failed = not ok
                if not ok:
                    n["calls_failed"] += 1
                return ok and bool(files)
            for m, pool in rungs:
                if attempt(base + [str(stage), "--pool", ",".join(str(h) for h in pool), "--place", "0"] + common):
                    outcome = m
                    break
            if outcome is None and a.fallback == "full":
                if attempt(base + [str(stage)] + common + tail):
                    outcome = "full"
                elif not last_failed:
                    outcome = "none"
            elif outcome is None:
                outcome = "failed" if last_failed else "nofull"
            if outcome is None:
                outcome = "failed"
            n[outcome] += 1
            out(f"{stage}: {outcome if outcome in ('full', 'none', 'nofull', 'failed') else f'rung {outcome} won'}")
    except KeyboardInterrupt:
        summary()
        raise
    summary()
    return n


def _add_common(sp):
    from tools import accounts
    sp.add_argument("--pool-size", type=_sizes, default=[7, 9], help="rising sizes, default 7,9")
    sp.add_argument("--span", type=_pos, default=10)
    sp.add_argument("--sources", type=_pos, default=3)
    sp.add_argument("--shortlist", type=_pos, default=20)
    sp.add_argument("--history-dir", help="history folder (default: <work>/history)")
    accounts.add_argument(sp)


def _main_run(ap, a, tail, lines, share_dir, call):
    import os
    import subprocess
    _check_tail(ap, tail, a.fallback)
    if len(set(a.stages)) != len(a.stages):
        ap.error("a stage is given twice")
    _set_work_dir()
    if not adopted(share_dir):
        return 2
    try:
        cfg = (lines or _config_lines)(sorted(a.stages))
    except SystemExit as e:
        print(f"nearby: {e.code}", file=sys.stderr)
        return 2
    from tools import history as hist
    base = hist.history_dir(a.history_dir, cli=True)
    if hist._spool_only(base):
        print(f"nearby: {base} is spool-only: a win is never merged there, so the next stage could not see it",
              file=sys.stderr)
        return 2
    share = share_dir or (lambda stage: _share_dir(stage, a.name))
    # one clock reading for every child, resolved as tools.stage_pngs does (lines 253-256): each child would read its own
    if a.buff_date in (None, "auto"):
        a.buff_date = f"auto@{int(time.time())}"
    elif a.buff_date == "now":
        a.buff_date = str(int(time.time()))
    env = dict(os.environ)
    if a.history_dir:
        env["GAMELAB_HISTORY_DIR"] = str(base)
    if call is None:
        root = Path(__file__).resolve().parents[1]

        def call(argv, env):
            return subprocess.call(argv, env=env, cwd=root)
    if a.redo and a.fallback == "none" and any(_png_count(share, x) for x in a.stages):
        print("nearby: --redo with --fallback none: a stage that holds PNGs gets no rung (a reduced pool would delete "
              "its drawings), so it would do nothing", file=sys.stderr)
        return 2
    todo = [x for x in sorted(a.stages) if a.redo or not _png_count(share, x)]
    if todo:  # one cheap call that checks every option the children share, before any search
        pre = ([sys.executable, "-m", "tools.stage_pngs", str(todo[0])] + _common_argv(a)
               + (tail if a.fallback == "full" else []) + ["--plan"])
        if call(pre, env) != 0:
            print("nearby: the preflight (tools.stage_pngs --plan) failed: nothing was searched", file=sys.stderr)
            return 2
    n = run(a.stages, a, cfg, share, call, tail if a.fallback == "full" else [], env)
    return 1 if n["calls_failed"] else 0


def adopted(share_dir):
    """True when the default share folder may be used: no registry, or its one-account layout is already moved
    (`tools.accounts adopt`). Prints the reason and gives False otherwise. An injected `share_dir` (a test) is not
    the work folder's and is not checked."""
    from gamelab import accounts as registry
    if share_dir is not None:
        return True
    try:
        registry.require_adopted()
    except registry.AccountError as e:
        print(f"nearby: {e}", file=sys.stderr)
        return False
    return True


def choose_account(a):
    """(name, uid) of the account this run is for, `a.acct` and `a.uid` exclusive; (None, None) with no registry and
    no choice, as before. A registry with several accounts and no choice, or a uid it does not hold, raises
    AccountError (exit 2 in main, before any search)."""
    from gamelab import accounts as registry
    uid = getattr(a, "uid", None)
    table = registry.load()
    chosen = registry.pick(table, sorted(table.values()), a.acct, uid)
    if chosen is None:
        return None, None
    name = registry.name_of(table, chosen)
    if name is None:
        if table:  # a registry exists: the share folder needs the account's name
            raise registry.AccountError("the chosen uid is not registered: python -m tools.accounts add NAME")
        return None, chosen  # no registry: --uid works as before
    return name, chosen


def main(argv=None, lines=None, share_dir=None, call=None):
    ap = argparse.ArgumentParser(prog="tools.nearby", description=__doc__.split("\n")[0], allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    bt = sub.add_parser("backtest", allow_abbrev=False,
                        help="how often the reduced pool of the lower neighbours holds a winner")
    _add_common(bt)
    pl = sub.add_parser("plan", allow_abbrev=False, help="the ladder per stage; starts nothing")
    pl.add_argument("stages", nargs="+", type=_stage, metavar="STAGE")
    _add_common(pl)
    pl.add_argument("--redo", action="store_true", help="plan stages that already hold PNGs")
    rn = sub.add_parser("run", allow_abbrev=False, help="the ladder per stage, then the fallback; options after -- "
                        "go to the fallback only")
    rn.add_argument("stages", nargs="+", type=_stage, metavar="STAGE")
    _add_common(rn)
    rn.add_argument("--redo", action="store_true")
    rn.add_argument("--fallback", choices=("full", "none"), default="full")
    rn.add_argument("--captures", nargs="+")
    rn.add_argument("--account-from", action="append")
    for flag, typ in (("--seeds", int), ("--top", int), ("--workers", int), ("--uid", int), ("--min-wins", int),
                      ("--ults", str), ("--buff-date", str), ("--account", str)):
        rn.add_argument(flag, type=typ, default=None)
    argv = list(sys.argv[1:] if argv is None else argv)
    tail = []
    if "--" in argv:
        i = argv.index("--")
        argv, tail = argv[:i], argv[i + 1:]
    if "--history" in argv or any(t.startswith("--history=") for t in argv):
        ap.error("--history is lineup's on|off switch and is not forwarded; the history folder is --history-dir DIR")
    a = ap.parse_args(argv)
    if a.acct is not None and getattr(a, "uid", None) is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if tail and a.cmd != "run":
        ap.error("-- is for run")
    from gamelab import accounts as registry
    try:
        name, uid = choose_account(a)
    except registry.AccountError as e:
        print(f"nearby: {e}", file=sys.stderr)
        return 2
    a.name, a.uid = name, uid
    if name and a.acct is None:
        a.acct = name  # the children and the preflight get the name, never both
    if a.cmd == "run":
        return _main_run(ap, a, tail, lines, share_dir, call)
    if a.cmd == "plan":
        if len(set(a.stages)) != len(a.stages):
            ap.error("a stage is given twice")
        _set_work_dir()
        if not adopted(share_dir):
            return 2
        try:
            cfg = (lines or _config_lines)(sorted(a.stages))
        except SystemExit as e:
            print(f"nearby: {e.code}", file=sys.stderr)
            return 2
        plan(a.stages, a, cfg, share_dir or (lambda stage: _share_dir(stage, a.name)))
        return 0
    try:
        db = open_ro(_store_path(a.history_dir))
    except FileNotFoundError as e:
        print(f"nearby: {e}", file=sys.stderr)
        return 2
    try:
        hits, n, chained = backtest(db, a.pool_size, a.span, a.sources, a.shortlist, uid=a.uid)
    finally:
        db.close()
    for m in a.pool_size:
        print(f"rung {m}: a winning team in {hits[m]} of {n}" if m == a.pool_size[0] else f"rung {m}: {hits[m]} of {n}")
    won = ", ".join(f"rung {m} won {chained[m]}" for m in a.pool_size)
    print(f"chained: {won}, neither {chained['neither']} of {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
