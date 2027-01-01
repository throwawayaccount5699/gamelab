"""Learned move order: the back-test on the stored tables (OPT-53 step 7).

Why: `python -m tools.modes` and the stage tools climb a team by one-hero swaps in a fixed order. Step 5's
`MoveOrder` reorders those moves from the run's own lookups. This command measures, with no new battle, whether it
saves lookups, on the damage tables the history store already holds, and prints the bar the win tables set for a
learned ranker of stage teams.

    .venv/bin/python -m tools.learn backtest [--history-dir DIR] [--json PATH]

Damage tables (READ IN CODE: tools/history.py schema; MEASURED, probe, one run): a table is a (stage, run) at site
`team`, source `optimizer`, whose run `options` hold `"score": "damage"`; its seed is the most-played one, and it is
complete when it holds every 5-subset of its heroes. Bench order is the run's `pool` option, else ascending ids.
Starts are 30 teams at equal strides through the sorted teams. Each climb is the real `team_split.improve` with
cost 1 and the table as the scorer. The lines are printed twice: with `kinds=("bench",)`, and with
the climb's default kinds (`team_split.KINDS`: one field, so no swaps) and 5 made-up spare artifacts. The tables know
neither squares nor artifacts, so those moves can never pay off there: the second set measures what the order costs
when they are in the pass. The climbs run in up to 4 processes. A climb is counted when it plays the table's best team and
the lookups are the scores it took up to then (the start included). Model order is `MoveOrder(log damage, lam,
min_obs)`. The leave-one-table-out line picks `lam` in 0.3, 1, 3 and `min_obs` in 4, 8, 12 on the other tables
(ties to the earlier setting) and reports the held-out table.

Win tables: the pool with most stages among `synergy.read_searches`; the counts of `synergy.backtest` (teams that won
most on the other lines, top 5, 20 and 60), the winners among the stage's own record lineups (`records`, mode 17 =
campaign, MEASURED 9,017 of 9,017 rows; the stage's group from its battles), and `nearby.backtest`. No learned ranker
for stage teams is built: the bar is the won-most count at 20.

Order of teams (OPT-80; `gamelab.learn.rank` and `split` hold the definitions):

    .venv/bin/python -m tools.learn export --out FILE [--season N] [--history-dir DIR] [--site FILE]
    .venv/bin/python -m tools.learn rank FILE [--scores FILE]... [--search-order FILE]... [--missing N] [--played]
                                              [--json PATH]

`export` writes the complete searches of one pool to one JSON file: the pool with the most searches in the season `--season`
(default: the newest one that has a search). Its searches of other seasons are in the file too, because a saved model learned from
them; each says its season, and a line never reads the history of another season. The file holds every team's win, seconds and
damage on the phase-1 seed (the first of the run's seed list), the stage's enemy units and the pool's hero attributes
(from the site's store); and the enemy units of every stage of their lines, so that `tools.learn_net order` can order a
stage that was never searched. `rank` counts on how many searches an order finds a team of each level within 20 to 400
battles, always with the simple order, `won most` and the speed order on the same searches. `tools.learn_net` writes the
files of scores, and the order files of `tools.lineup --search-order`, which are read here as a search reads them and
judged on the last fifth of each line. A file made on another split, or by a model that learned from the test, is
refused; each is listed by its file name. `--missing N` keeps the newest N earlier stages from the built-in orders (an
order file is written with the same option); `--played` counts in the order a search plays, with its teams drawn by lot.

    .venv/bin/python -m tools.learn order --search-order speed|simple|FILE --pool H,H,... --stage N [--stage N]... [--size 5]

`order` writes the order of `tools.lineup --search-order` for these stages, as the store gives it now, to
WORK/learn/orders/<its hash>.json and prints the path: for a run on a machine without the store (`scripts/pc.py`), which could use no
budget otherwise. A stage that must be played in full is left out. The stages' lines are read from the
pack in use (`GAMELAB_WORK_DIR`, as for the search).

    .venv/bin/python -m tools.learn audit [--history-dir DIR]

`audit` judges the budget of `tools.lineup --search-budget` (SIM-23, `gamelab.learn.budget`) on the stages that were played in full for
it: in how many the budget would have missed the best team (first seed, phase 1), and how much slower its best team is. It
plays no battle: a run's `options` in the store hold the teams in the order of the budget. With `--search-further on` the budget goes
on as the search does, until one of its best teams wins every seed. `shortcut:` the full search played the other seeds of its own
best teams only, so a team that it did not play there counts as a winner by its first seed.

The stores are opened read-only (`nearby.open_ro`); `--json` and `--out` refuse a path inside the repository. Exit: 0
done, 1 no store or file, 2 a bad option or another split.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import hashlib
import itertools
import json
import math
import os
import sys

from gamelab import packs, paths
from gamelab.learn import budget, rank, split, tables as T
from gamelab.learn.order import MoveOrder
from tools import team_split

BUDGETS = (60, 150, 300)
GRID = [(lam, mo) for lam in (0.3, 1.0, 3.0) for mo in (4, 8, 12)]
CAMPAIGN_MODE = 17
TOPS = (5, 20, 60)
FREE = [tuple(range(1, 14))]
SPARE = (901, 902, 903, 904, 905)  # made-up artifact ids
JOBS = 4
OTHER_SEASON = "its season is not in the file of scores"


def read_damage_tables(db):
    """`([{run, stage, pool, table, complete}], counts)`: every damage table of the store, in (run_id, stage) order."""
    found = []
    runs = db.execute("SELECT run_id, options FROM runs ORDER BY run_id").fetchall()
    for run_id, options in runs:
        try:
            opts = json.loads(options or "null") or {}
        except ValueError:
            continue
        if not isinstance(opts, dict) or opts.get("score") != "damage":
            continue
        pool = [int(x) for x in str(opts.get("pool") or "").split(",") if x.strip().isdigit()]
        by_stage = collections.defaultdict(list)
        q = ("SELECT s.stage, b.seed, b.team_key, b.damage FROM sightings s JOIN battles b ON b.battle_key = s.battle_key "
             "WHERE s.run_id = ? AND s.site = 'team' AND s.source = 'optimizer' AND b.error IS NULL "
             "AND b.damage IS NOT NULL ORDER BY s.stage, b.battle_key")
        for stage, seed, team_key, damage in db.execute(q, (run_id,)):
            try:
                team = tuple(int(h) for h in team_key.split("-"))
            except (ValueError, AttributeError):
                continue
            by_stage[stage].append((seed, team, damage))
        for stage in sorted(by_stage, key=str):
            table = T.pick_seed(by_stage[stage])
            found.append({"run": run_id, "stage": stage, "pool": pool, "table": table,
                          "complete": T.is_complete(table)})
    counts = collections.Counter(tables=len(found))
    for t in found:
        counts["complete" if t["complete"] else "incomplete"] += 1
    return found, counts


def climb(table, start, bench, order=None, kinds=("bench",)):
    """`(lookups to the best team or None, ended at the best)` for one climb from `start` on `table`."""
    best = max(table.values())

    def score(f, team):
        return table[tuple(sorted(team[0]))]

    st = ((tuple(start), tuple(range(1, 6)), 0),)
    spare = SPARE if "artifact" in kinds else ()
    r = team_split.improve(st, tuple(bench), spare, FREE, {}, score, lambda f, h: True, lambda sc: sc[0],
                           lambda sc: sc[0], 10 ** 9, 1, kinds=kinds, order=order)
    first = next((i + 1 for i, (_, _, s) in enumerate(r["evaluated"]) if s >= best), None)
    return first, r["best"]["scores"][0] >= best


def run_table(t, model, lam=1.0, min_obs=8, kinds=("bench",)):
    """`[within 60, 150, 300, ends at best, climbs]` for the complete table `t` (a `read_damage_tables` entry)."""
    table = t["table"]
    out = [0, 0, 0, 0, 0]
    bench_all = T.bench_order(table, t["pool"])
    for start in T.starts(table):
        bench = [h for h in bench_all if h not in start]
        order = None
        if model:
            order = MoveOrder(lambda s: math.log(max(s, 1)), lam, min_obs).order
        first, ended = climb(table, start, bench, order, kinds)
        for i, b in enumerate(BUDGETS):
            out[i] += first is not None and first <= b
        out[3] += ended
        out[4] += 1
    return out


def sum_runs(rows):
    return [sum(r[i] for r in rows) for i in range(5)]


def backtest_tables(found, out, jobs=JOBS):
    usable = []
    counts = collections.Counter()
    for t in found:
        if not t["complete"]:
            counts["incomplete"] += 1
        elif T.starts(t["table"]) is None:
            counts["too small"] += 1
        else:
            usable.append(t)
    out(f"damage tables: {len(found)} (usable {len(usable)}, incomplete {counts['incomplete']}, "
        f"fewer than {T.STARTS} teams {counts['too small']})")
    result = {"tables": len(found), "usable": len(usable)}
    if not usable:
        return result
    sets = (("bench", ("bench",)), ("default", team_split.KINDS))
    args = []  # (table, model, lam, min_obs, kinds)
    for _, kinds in sets:
        args += [(t, False, 1.0, 8, kinds) for t in usable]
        args += [(t, True, 1.0, 8, kinds) for t in usable]
        if len(usable) >= 2:
            args += [(t, True, *g, kinds) for g in GRID for t in usable if g != (1.0, 8)]
    if jobs > 1:
        with concurrent.futures.ProcessPoolExecutor(jobs) as pool:
            done = list(pool.map(run_table, *zip(*args)))
    else:
        done = [run_table(*a) for a in args]
    got = {(a[4], a[1], a[2], a[3], a[0]["run"], a[0]["stage"]): r for a, r in zip(args, done)}

    for name, kinds in sets:
        if name == "default":
            out(f"with the climb's default moves ({', '.join(kinds)}; one field, so no swap): the tables know neither "
                "squares nor artifacts, so those moves never pay off and only the cost of the order shows")
            res = result["default_kinds"] = {}
        else:
            out("with hero changes from the bench only:")
            res = result
        def per(model, lam=1.0, min_obs=8):
            return [got[(kinds, model, lam, min_obs, t["run"], t["stage"])] for t in usable]
        for key, model in (("fixed", False), ("model", True)):
            tot = sum_runs(per(model))
            label = "fixed order" if not model else "model order (lam 1, min_obs 8)"
            out(f"{label}: best within {BUDGETS[0]} lookups {tot[0]}, {BUDGETS[1]} {tot[1]}, {BUDGETS[2]} {tot[2]} "
                f"of {tot[4]}; ends at the best {tot[3]} of {tot[4]}")
            res[key] = tot
        if len(usable) >= 2:
            grid = {g: per(True, *g) for g in GRID}
            held = 0
            picks = []
            for i in range(len(usable)):
                g = max(GRID, key=lambda s: (sum(grid[s][j][1] for j in range(len(usable)) if j != i), -GRID.index(s)))
                held += grid[g][i][1]
                picks.append({"lam": g[0], "min_obs": g[1], "within150": grid[g][i][1]})
            n = sum(r[4] for r in per(True))
            out(f"leave-one-table-out (lam, min_obs chosen on the other tables): best within {BUDGETS[1]} lookups "
                f"{held} of {n}")
            res["leave_one_out"] = {"within150": held, "of": n, "picks": picks}
        else:
            out("leave-one-table-out: not run (needs two usable tables)")
    return result


def pool_group(searches):
    groups = collections.defaultdict(list)
    for s in searches:
        groups[(s.heroes, s.k)].append(s)
    if not groups:
        return None
    return max((groups[k] for k in sorted(groups)), key=len)


def record_hits(db, group):
    """`(stages with records, stages where a record team wins, median record teams inside the pool)` over the
    targets of `group` (stages with a winning team). A record team is the hero set of a mode 17 record of the
    stage's battle group; it wins when its team of the pool has `y > 0.5`."""
    import itertools
    rec = collections.defaultdict(collections.Counter)
    for grp, units in db.execute("SELECT grp, units FROM records WHERE mode = ?", (CAMPAIGN_MODE,)):
        rec[grp][tuple(sorted(u[1] for u in json.loads(units) if u[0] == "hero"))] += 1
    have = hit = 0
    inside = []
    for s in group:
        if not any(v > 0.5 for v in s.y):
            continue
        row = db.execute("SELECT b.grp FROM sightings s JOIN battles b ON b.battle_key = s.battle_key "
                         "WHERE s.stage = ? AND s.source = 'optimizer' LIMIT 1", (str(s.stage),)).fetchone()
        r = rec.get(row[0]) if row else None
        if not r:
            continue
        have += 1
        y = dict(zip(itertools.combinations(s.heroes, s.k), s.y))
        c = [t for t in sorted(r) if t in y]
        inside.append(len(c))
        hit += any(y[t] > 0.5 for t in c)
    inside.sort()
    return have, hit, (inside[len(inside) // 2] if inside else None)


def backtest_wins(db, out):
    from tools import nearby, synergy
    searches, _ = synergy.read_searches(db)
    group = pool_group(searches)
    result = {}
    if group is None:
        out("win tables: 0 searches")
        return result
    won, targets = [], 0
    for top in TOPS:
        bt = synergy.backtest(group, top)
        if bt is None:
            out("won-most list: not run (the pool was searched on one line only)")
            return result
        won.append(bt["hits"]["won"])
        targets = bt["targets"]
    out(f"win tables: the pool of {len(group[0].heroes)} heroes, {len(group)} stages")
    out(f"teams that won most on the other lines hold a winner within the top {', '.join(map(str, TOPS))}: "
        f"{', '.join(map(str, won))} of {targets}")
    have, hit, med = record_hits(db, group)
    out(f"record lineups of the same stage hold a winner on {hit} of {have} stages with records "
        f"(median {med} record teams in the pool)")
    hits, ntargets, _ = nearby.backtest(db)
    out(f"nearby rungs ({', '.join(str(m) for m in sorted(hits))} heroes): "
        f"{', '.join(str(hits[m]) for m in sorted(hits))} of {ntargets}")
    out(f"learned ranker for stages: none (bar: {won[TOPS.index(20)]} of {targets} at 20)")
    result.update({"won_most": won, "targets": targets, "records": [hit, have, med], "nearby": [hits, ntargets]})
    return result


def read_searches(db, stages=None, every_engine=False):
    """Every complete search of the store, or of `stages` alone: `[{stage, run, line, started, state, pool, k, win, secs, damage}]`, the results
    of the phase-1 seed aligned to the teams in key order. A stage that the stock engine and LuaJIT both searched with one pool
    counts with the stock engine's searches alone, unless `every_engine`."""
    runs, jit = {}, set()
    for r, seeds, started, state, engine in db.execute(
            "SELECT run_id, seed_list, started_at, account_state, json_extract(options, '$.engine') FROM runs"):
        runs[r] = json.loads(seeds or "[]"), started, state
        if engine:
            jit.add(r)
    groups = {}
    q = ("SELECT s.stage, s.run_id, s.line, b.seed, b.team_key, b.result, b.battle_secs, b.damage FROM sightings s "
         "JOIN battles b ON b.battle_key = s.battle_key WHERE s.source = 'optimizer' AND s.site = 'team' "
         "AND b.error IS NULL AND b.result IS NOT NULL")
    if stages is not None:
        q += f" AND s.stage IN ({','.join('?' * len(stages))})"
    for stage, run, line, seed, team, result, secs, damage in db.execute(q, [str(s) for s in stages or ()]):
        seeds, started, state = runs.get(run, ([], None, None))
        if not seeds or seed != seeds[0] or not str(stage).isdigit():
            continue
        g = groups.setdefault((int(stage), run), {"stage": int(stage), "run": run, "line": line, "started": started,
                                                  "state": state, "teams": {}})
        g["teams"][team] = (int(result == 1), secs or 0, damage or 0)
    found = []
    for _, g in sorted(groups.items()):
        teams = {tuple(sorted(int(h) for h in t.split("-"))): r for t, r in g.pop("teams").items()}
        pool = sorted({h for t in teams for h in t})
        k = len(next(iter(teams)))
        if len(pool) < k + 2 or not T.is_complete(teams, k):
            continue
        rows = [teams[t] for t in sorted(teams)]
        found.append(dict(g, pool=pool, k=k, win=[r[0] for r in rows], secs=[r[1] for r in rows],
                          damage=[r[2] for r in rows]))
    stock = {(s["stage"], *s["pool"], s["k"]) for s in found if s["run"] not in jit}
    return [s for s in found if every_engine or s["run"] not in jit or (s["stage"], *s["pool"], s["k"]) not in stock]


def stage_orders(order, stages, pool, size, season_of, folder=None):
    """`{stage: (team indices in key order, best first, or None; why a budget must not be used, or None)}` for `stages`
    {stage: its line}. `order` is one of `rank.ORDERS` or a file of scores. Only complete searches of this pool and size
    count, and as history only those of earlier stages of the line in the stage's season (`season_of(stage)`)."""
    from tools import history as hist, nearby
    scores, other, sure = None, set(), False
    if order not in rank.ORDERS:
        scores, seasons, sure = budget.read_order(order, pool, size)
        other = {s for s in stages if season_of(s) not in seasons}
        scores = {s: v for s, v in scores.items() if s not in other}
    try:
        db = nearby.open_ro(hist.history_dir(folder, cli=True) / "battles.db")
    except FileNotFoundError:
        return {s: ((scores or {}).get(s), OTHER_SEASON if s in other else None if sure and s in scores else "no stored search")
                for s in stages}

    def read(ids):
        return [s for s in read_searches(db, ids) if s["pool"] == sorted(pool) and s["k"] == size]
    out = {}
    with contextlib.closing(db):
        ids = collections.defaultdict(set)
        for line, stage in db.execute("SELECT DISTINCT line, stage FROM sightings WHERE source = 'optimizer' AND site = 'team'"):
            if str(stage).isdigit():
                ids[line].add(int(stage))
        for stage, line in stages.items():
            season = season_of(stage)
            earlier = [s for s in sorted(ids[line], reverse=True) if s < stage and season is not None and season_of(s) == season]
            past = []
            while earlier and len({s["stage"] for s in past}) < rank.WINDOW:
                past += read(earlier[:rank.WINDOW])
                earlier = earlier[rank.WINDOW:]
            why = OTHER_SEASON if stage in other else (f"fewer than {rank.NEAR} earlier searches of its line in this season" if len(past) < rank.NEAR else
                   "not in the file of scores" if scores is not None and stage not in scores else None)
            out[stage] = (scores.get(stage) if scores is not None else rank.stage_order(order, past, stage)), why
    return out


def write_order(a, out):
    """The command `order`."""
    from gamelab.sim import host
    from tools import lineup, phase_buff
    pool, lua = sorted(int(h) for h in a.pool.split(",")), host.new_runtime()
    host.load(lua)
    lines = {s: r[2] for s, r in lineup.stage_rows(a.stage, lua).items()}
    scores, name = {}, budget.label(a.search_order)

    def season_of(stage):
        return phase_buff.stage_season_line(lua, stage)[0]
    for stage, (best, why) in stage_orders(a.search_order, lines, pool, a.size, season_of, a.history_dir).items():
        if why:
            out(f"stage {stage}: left out, {why}")
        else:
            place = {team: i for i, team in enumerate(best)}
            scores[str(stage)] = [len(best) - place[team] for team in range(len(best))]
    if not scores:
        print("no stage has an order that a budget may use", file=sys.stderr)
        return 1
    data = json.dumps({"pool": pool, "size": a.size, "checked": True, "from": name, "part": None, "missing": 0,
                       "seasons": sorted({season_of(int(s)) for s in scores}), "scores": scores,
                       **({"model": name.partition(" model ")[2]} if " model " in name else {})}).encode()
    path = packs.main_work() / "learn" / "orders" / f"{hashlib.sha256(data).hexdigest()[:16]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    out(str(path))
    return 0


def as_played(s, teams, opts, lost):
    """The teams (places in key order) that the budget of `opts` plays of an audited search `s`, whose teams are `teams` in the order of
    the budget. `lost`: those that lost a battle on any seed."""
    n = opts["search_budget"]
    while opts.get("search_further") != "off" and n < len(teams):
        best = sorted((t for t in teams[:n] if s["win"][t]), key=lambda t: (s["secs"][t], -s["damage"][t]))[:opts["top"]]
        if set(best) - lost:
            break
        n += opts["search_budget"]
    return teams[:n]


def audit(db, out):
    """The report of `audit`; returns `{(order, budget): counts}`."""
    kept = {}
    for run, options in db.execute("SELECT run_id, options FROM runs WHERE options LIKE '%\"audit\"%'"):
        opts = json.loads(options)
        for stage, teams in opts["audit"].items():
            # "file HASH model DIGEST": a file is written anew every few stages, its model stays, so the model is judged
            _, by_model, model = opts["search_order"].partition(" model ")
            kept[int(stage), run] = (f"model {model}" if by_model else opts["search_order"], opts["search_budget"]), teams, opts
    found = {(s["stage"], s["run"]): s for s in read_searches(db, sorted({s for s, _ in kept}), True)} if kept else {}
    done = {k: found[k] for k in kept if k in found}
    out(f"{len(kept)} audited stage searches, {len(done)} of them complete in the store")
    result = collections.defaultdict(lambda: {"audits": 0, "won": 0, "missed": 0, "no winner found": 0, "slower": []})
    for k, s in done.items():
        name, teams, opts = kept[k]
        place = {"-".join(map(str, t)): i for i, t in enumerate(itertools.combinations(s["pool"], s["k"]))}
        teams = as_played(s, teams, opts, {place[t] for (t,) in db.execute(
            "SELECT DISTINCT b.team_key FROM sightings s JOIN battles b ON b.battle_key = s.battle_key WHERE s.stage = ? "
            "AND s.run_id = ? AND s.source = 'optimizer' AND s.site = 'team' AND b.result != 1", (str(k[0]), k[1]))})
        c, good = result[name], rank.levels(s)
        c["audits"] += 1
        if good is None:
            continue
        c["won"] += 1
        if good["Q3"] & set(teams):
            continue
        c["missed"] += 1
        won = [s["secs"][i] for i in teams if s["win"][i]]
        if won:
            c["slower"].append(min(won) - min(s["secs"][i] for i in good["Q3"]))
        else:
            c["no winner found"] += 1
    for (order, teams), c in sorted(result.items()):
        slow = sorted(c["slower"])
        out(f"order {order}, budget {teams}: best team missed in {c['missed']} of {c['won']} audits with a winner "
            f"({c['audits']} audits); no winner found in {c['no winner found']}"
            + (f"; in the others the best team found is slower by {slow[len(slow) // 2]} s (median), {slow[-1]} s (most)" if slow else ""))
    return dict(result)


def export(db, site, season=None):
    """The file of `export`: the searches of the main pool of `season` (default: the newest with a search) with their
    stage's place, enemies, and the pool's heroes. None without a search in the season."""
    found = read_searches(db)
    place = {stage: rest for stage, *rest in site.execute("SELECT stage, season, line, number FROM stages")}
    if season is None:
        season = max((place[s["stage"]][0] for s in found if s["stage"] in place), default=None)
    pools = collections.Counter((tuple(s["pool"]), s["k"]) for s in found if s["stage"] in place and place[s["stage"]][0] == season)
    if not pools:
        return None
    pool, k = max(sorted(pools), key=pools.get)
    enemies = dict(site.execute("SELECT stage, json FROM enemies"))

    def units(stage):
        return [{"tid": u["tid"], "cell": u["cell"], "level": u["level"], "stats": {a: v for a, v in u["attribs"].items() if v}}
                for u in json.loads(enemies[stage])["units"]]
    searches, missing = [], 0
    for s in found:
        if tuple(s.pop("pool")) != pool or s.pop("k") != k:
            continue
        if s["stage"] not in place or s["stage"] not in enemies:
            missing += 1
            continue
        searches.append(dict(s, season=place[s["stage"]][0], number=place[s["stage"]][2], enemies=units(s["stage"])))
    lines = {tuple(place[s["stage"]][:2]) for s in searches}
    stages = {st: {"season": year, "line": line, "number": n, "enemies": units(st)}
              for st, (year, line, n) in sorted(place.items()) if (year, line) in lines and st in enemies}
    heroes = {h: json.loads(j) for h, j in site.execute("SELECT id, json FROM heroes")}
    keep = ("damage_type", "job", "melee", "rarity", "tag")
    return {"complete": len(found), "missing": missing, "season": season, "pool": list(pool), "k": k, "searches": searches,
            "stages": stages, "heroes": {h: {a: v for a, v in d.items() if a in keep} for h, d in heroes.items()}}


def places_of(searches, orders):
    """`{index: {level: battles}}` for `{index: order}`."""
    return {i: {q: rank.battles(o, good) for q, good in rank.levels(searches[i]).items()} for i, o in orders.items()}


def rank_orders(searches, files, out, orders=None, missing=0, teams=None):
    """Print and return the counts of the simple orders and of each file of scores, on the same searches. `orders`:
    {name: {stage: order}}, counted on the late test. `teams`: count in the order a search plays (`budget.sequence`)."""
    parts, digest = split.parts(searches), split.digest(searches)
    for f in files:
        if f["split"] != digest:
            raise ValueError(f"{f['name']}: made on split {f['split']}, these searches are split {digest}")
    def places(found):
        if teams:
            index = {t: i for i, t in enumerate(teams)}
            found = {i: [index[t] for t in budget.sequence([teams[n] for n in o], searches[i]["stage"])]
                     for i, o in found.items()}
        return places_of(searches, found)
    goal = rank.targets(searches, rank.history(searches))
    hist = rank.history(searches, missing)
    known = [i for i in goal if hist[i][0]]
    simple = {i: rank.simple_orders(searches, *hist[i]) for i in known}
    base = {"simple order": places({i: o[0] for i, o in simple.items()}),
            "won most": places({i: o[1] for i, o in simple.items()}),
            "speed order": places({i: rank.speed_order(searches, hist[i][1]) for i in known})}
    others = [s["win"] for s in searches if s["line"] not in split.HELD_LINES]
    if others:
        most = rank.order([sum(c) for c in zip(*others)])
        base["won most on other lines"] = places({i: most for i in goal if searches[i]["line"] in split.HELD_LINES})
    names = [*base, *(f["name"] for f in files), *(orders or ())]
    if len(set(names)) < len(names):
        raise ValueError("two orders have the same name: " + ", ".join(sorted({n for n in names if names.count(n) > 1})))
    index = {split.name(s): i for i, s in enumerate(searches)}
    tests = {"block": [p for p in parts if p.startswith("block")], "lines": ["lines"], "late": ["late"]}
    result = {"split": digest, "searches": len(searches), "targets": len(goal)}
    out(f"split {digest}: {len(searches)} searches, {len(goal)} with a winner and three earlier searches on their line")
    for test, names in tests.items():
        held = {i for p in names for i in parts[p]["test"]}
        twins = {i for p in names for i in parts[p]["twins"]}
        rows = dict(base)
        for f in files:
            if test in f["scores"]:
                got = {index[n]: s for n, s in f["scores"][test].items()}
                lack = [i for i in goal if i in held and i not in got]
                if lack:
                    raise ValueError(f"{f['name']}: no scores for {len(lack)} test searches of {test}")
                rows[f["name"]] = places({i: rank.order(got[i]) for i in goal if i in held})
        for name, got in (orders or {}).items():
            use = [i for i in goal if i in held]
            lack = {searches[i]["stage"] for i in use} - set(got)
            if test == "late" and lack:
                raise ValueError(f"{name}: no scores for {len(lack)} test stages")
            if test == "late":
                rows[name] = places({i: got[searches[i]["stage"]] for i in use})
        for what, use in (("all", held), ("without twins", held - twins)):
            use = [i for i in goal if i in use]
            out(f"{test}, {what}: {len(use)} searches; found within {', '.join(map(str, rank.BUDGETS))} battles")
            for name, at in rows.items():
                if use and all(i in at for i in use):
                    c = rank.count([at[i] for i in use])
                    result.setdefault(test, {}).setdefault(what, {"of": len(use)})[name] = c
                    out(f"  {name:26} " + "  ".join(f"{q} " + " ".join(f"{n:4}" for n in c[q]) for q in rank.LEVELS))
    return result


def main_order(a, out):
    from tools import history as hist, nearby
    try:
        if a.cmd == "export":
            store = nearby.open_ro(hist.history_dir(a.history_dir, cli=True) / "battles.db")
            site = nearby.open_ro(a.site or paths.work_dir("web") / "site.db")
            with contextlib.closing(store), contextlib.closing(site):
                data = export(store, site, a.season)
            if data is None:
                print("no complete search in the store" + (f" for season {a.season}" if a.season is not None else ""), file=sys.stderr)
                return 1
            with open(a.out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, separators=(",", ":"))
            out(f"{data['complete']} complete searches; {len(data['searches'])} of the main pool of season {data['season']}, "
                f"{len(data['pool'])} heroes, written, {data['missing']} without enemy units; split {split.digest(data['searches'])}")
            return 0
        with open(a.data, encoding="utf-8") as f:
            data = json.load(f)
        searches = data["searches"]
        files, orders = [], []
        for path in a.scores:
            with open(path, encoding="utf-8") as f:
                files.append(dict(json.load(f), name=os.path.splitext(os.path.basename(path))[0]))  # one model, two seeds
        for path in a.search_order:
            with open(path, encoding="utf-8") as f:
                orders.append((path, json.load(f)))
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1
    try:
        split.need_season(data)
        digest, found = split.digest(searches), {}
        for path, doc in orders:
            name = os.path.splitext(os.path.basename(path))[0]
            if doc.get("part") != "late" or doc.get("split") != digest or doc.get("missing", 0) != a.missing:
                raise ValueError(f"{name}: not an order of a model of the part late of split {digest}, with {a.missing} stages missing")
            if name in found:
                raise ValueError(f"two orders have the same name: {name}")
            found[name] = budget.read_scores(path, data["pool"], data["k"])
        teams = list(itertools.combinations(data["pool"], data["k"])) if a.played else None
        result = rank_orders(searches, files, out, found, a.missing, teams)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, indent=1, sort_keys=True)
            f.write("\n")
    return 0


def main(argv=None, out=print):
    ap = argparse.ArgumentParser(prog="tools.learn", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backtest", help="model order against fixed order on the stored damage tables")
    b.add_argument("--history-dir", help="history folder (default <work>/history)")
    b.add_argument("--json", help="write the counts here (outside the repo)")
    e = sub.add_parser("export", help="the complete searches of the main pool as one file, for a learned order")
    e.add_argument("--season", type=int, help="the season whose pool with the most searches is taken (default: the newest with a search)")
    e.add_argument("--history-dir", help="history folder (default <work>/history)")
    e.add_argument("--site", help="the site's store (default <work>/web/site.db)")
    e.add_argument("--out", required=True, help="the file to write (outside the repo)")
    r = sub.add_parser("rank", help="battles an order needs to find the best team, beside the simple order")
    r.add_argument("data", help="the file `export` wrote")
    r.add_argument("--scores", action="append", default=[], help="a file of scores by tools.learn_net (repeatable)")
    r.add_argument("--search-order", action="append", default=[],
                   help="an order file by tools.learn_net order, of a model trained with --part late (repeatable)")
    r.add_argument("--missing", type=int, default=0, help="keep the newest N earlier stages from the built-in orders")
    r.add_argument("--played", action="store_true", help="count in the order a search plays, with the teams drawn by lot")
    r.add_argument("--json", help="write the counts here (outside the repo)")
    o = sub.add_parser("order", help="the order of a stage search as a file, for a machine without the store")
    o.add_argument("--search-order", required=True, metavar="speed|simple|FILE", help="as in tools.lineup")
    o.add_argument("--pool", required=True, help="the hero ids of the search, separated by commas")
    o.add_argument("--stage", type=int, action="append", required=True, help="Stage ID (repeatable)")
    o.add_argument("--size", type=int, default=5, help="heroes of a team")
    o.add_argument("--history-dir", help="history folder (default <work>/history)")
    u = sub.add_parser("audit", help="how often the budget of a stage search would have missed the best team")
    u.add_argument("--history-dir", help="history folder (default <work>/history)")
    a = ap.parse_args(argv)
    if getattr(a, "missing", 0) < 0:
        ap.error("--missing counts stages, 0 or more")
    target = a.out if a.cmd == "export" else getattr(a, "json", None)
    if target:
        try:
            paths.ensure_outside_repo(target)
        except paths.InsideRepoError as err:
            print(err, file=sys.stderr)
            return 2
    if a.cmd == "order":
        try:
            return write_order(a, out)
        except (OSError, ValueError) as err:
            print(err, file=sys.stderr)
            return 2
    if a.cmd in ("export", "rank"):
        return main_order(a, out)
    from tools import history as hist, nearby
    path = hist.history_dir(a.history_dir, cli=True) / "battles.db"
    try:
        db = nearby.open_ro(path)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1
    if a.cmd == "audit":
        with contextlib.closing(db):
            audit(db, out)
        return 0
    with db:
        found, _ = read_damage_tables(db)
        result = {"damage": backtest_tables(found, out)}
        result["wins"] = backtest_wins(db, out)
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, indent=1, sort_keys=True, default=str)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
