"""Hero uplift and pair synergy from the complete searches in the history store (WEB-3 step 1).

Why: the optimizer's phase 1 plays every k-hero team of a pool on one seed, so a stored search is a full factorial
design: every two-hero test among the pool's heroes already exists, on every stage the pool was searched. This module
reads those searches and measures, with no new battle, how much a hero adds and how much a pair adds beyond its two
heroes' own averages. Nothing here plays a battle; the engine owns every outcome (READ IN CODE: tools/history.py
schema; tools/nearby.py reads the store the same way, read-only, never through `tools.history.Store`).

Definitions (ASSUMED as definitions; the algebra is MEASURED exact on hand-made cases in tests/test_synergy.py):
- a group is the sightings of one stage and run with source `optimizer`, site `team`, no error, a result;
  its heroes are split from `team_key` on `-`; k is the one team size (mixed sizes: not a search);
- a seed of a group is complete when its teams are every k-subset of the group's n heroes, n >= k + 2; a search is a
  group with a complete seed, and its outcome y of a team is the mean win over its complete seeds;
- per stage the newest search is kept (`runs.started_at`, an integer, then `run_id`; a run with no `runs` row or a NULL start sorts oldest);
- m is the mean of y, m_i the mean over teams with hero i, m_ij over teams with both. Uplift of i is m_i - m;
  synergy of (i, j) is (m_ij - m) - ((n-1)/(n-2)) * ((m_i - m) + (m_j - m));
- a pool is the frozen hero set of a search. A stage is informative when at least 20 teams win and 20 lose
  (a win is y > 0.5; a battle wins when `result == 1`, READ IN CODE tools/history.py docstring). A pool's value is
  the mean over its informative stages;
- its interval is value +- 1.96 standard errors of a delete-one-block jackknife, a block being (line, stage // 10)
  (a text stage is its own block). `shortcut:` 1.96, not a t quantile. None with fewer than 2 blocks.

    .venv/bin/python -m tools.synergy measure [--history-dir DIR]... [--json PATH] [--verbose] [--top N]

Default output holds counts only; hero ids appear with --verbose and in the --json file (in the work folder).

`squares` reads the optimizer's `screen` sightings (WEB-3 step 7): a screen plays every subset of the free squares for
one team, one seed and one hero order (READ IN CODE, docs/sim/optimizer.md "Squares of the formation"). It is complete
when its hero-square sets number 1,287, 792 or 462 (C(13,5), C(12,5), C(11,5)), it has one battle for each set and no
subordinate unit; only `hero` units define a placement (a pet is another unit of the same battle). A run whose battle keys
equal those of another run of the same screen only sighted the same battles again and is dropped; a run with other battles
is its own screen. The hero's square follows its place in the order (heroes fill the squares front to back), so a hero's best
row is confounded with that place; `positions` repeats the count by place. Per screen the battles are ranked by damage (rank 1 is the
most, ties share the mean rank); the best front-row count is the one with the lowest mean rank, and the best row of a
hero is the row with the lowest mean rank among rows holding it at least 10 times. The row of a square is the table in
the same section. ASSUMED as definitions; a front-row count or a row that ties takes the lowest number.

    .venv/bin/python -m tools.synergy squares [--history-dir DIR]... [--json PATH]
"""
import argparse
import collections
import itertools
import json
import math
import sys
from pathlib import Path

Z = 1.96  # shortcut: normal quantile, not a t quantile
MIN_SIDE = 20  # an informative stage has at least this many winning and this many losing teams
MIN_POOL_INFORMATIVE = 20  # `measure` prints a full block for pools with at least this many informative stages
MIN_LINE_INFORMATIVE = 10  # a line gets its own table with at least this many informative stages
SCREEN_SIZES = (1287, 792, 462)  # C(13,5), C(12,5), C(11,5): the square sets of a complete screen
ROW_OF = {sq: row for row, sqs in enumerate(((1, 2, 4), (3, 5, 7, 9), (6, 8, 10, 12), (11, 13)), 1) for sq in sqs}
MIN_PLACED = 10  # placements of a hero on a row, in one screen, before that row can be its best
MIN_SCREENS = 10  # screens of a hero before it counts toward "one best row"
ONE_ROW_SHARE = 0.7  # a hero has one best row when one row is best on at least this share of its screens

Search = collections.namedtuple("Search", "stage line run_id started heroes k y")  # y aligned to combinations(heroes, k)


def stage_key(text):
    """int when the stage text is all digits, else the text."""
    text = str(text)
    return int(text) if text.isdigit() else text


def block_of(line, stage):
    return (str(line), stage // 10 if isinstance(stage, int) else stage)


class UsageError(ValueError):
    """A bad option value: the only error `main` turns into exit 2."""


def newest(found):
    """(searches, stages, multi): the newest search per stage (`started_at` is an integer in the store; a run with no
    `runs` row or a NULL start sorts oldest, then `run_id`), sorted by line and stage; the stage count; and the number
    of stages that had more than one search."""
    best, seen = {}, collections.Counter()
    for s in found:
        seen[s.stage] += 1
        cur = best.get(s.stage)
        if cur is None or _age(s) > _age(cur):
            best[s.stage] = s
    return (sorted(best.values(), key=lambda s: (str(s.line), str(s.stage))), len(best),
            sum(1 for n in seen.values() if n > 1))


def _age(s):
    return (s.started is not None, s.started or 0, s.run_id)


def read_searches(db):
    """(searches, counts): `read_all` reduced to the newest search per stage; `counts` has groups, searches (complete
    groups), incomplete, mixed, bad, stages, multi."""
    found, counts = read_all(db)
    best, counts["stages"], counts["multi"] = newest(found)
    return best, counts


def read_all(db):
    """(every complete search, counts): one pass over the optimizer's team-site sightings in `db`. A group whose
    `team_key` is not hero ids joined by `-` is unusable: counted in `bad` and `incomplete`, never an error."""
    q = ("SELECT s.stage, s.run_id, s.line, b.seed, b.team_key, b.result FROM sightings s "
         "JOIN battles b ON b.battle_key = s.battle_key "
         "WHERE s.source = 'optimizer' AND s.site = 'team' AND b.error IS NULL AND b.result IS NOT NULL")
    groups = {}
    for stage, run_id, line, seed, team, result in db.execute(q):
        g = groups.get((stage, run_id))
        if g is None:
            g = groups[(stage, run_id)] = [line, {}]
        elif line is not None and (g[0] is None or str(line) < str(g[0])):
            g[0] = line
        g[1].setdefault(seed, {})[team] = 1 if result == 1 else 0
    started = {}
    try:
        started = dict(db.execute("SELECT run_id, started_at FROM runs"))
    except Exception:  # no runs table: every run sorts oldest
        pass
    counts = collections.Counter(groups=len(groups))
    found = []
    for (stage, run_id), (line, seeds) in groups.items():
        s = _search(stage, run_id, line, seeds, started.get(run_id))
        if s == "mixed":
            counts["mixed"] += 1
            counts["incomplete"] += 1
        elif s == "bad":
            counts["bad"] += 1
            counts["incomplete"] += 1
        elif s is None:
            counts["incomplete"] += 1
        else:
            counts["searches"] += 1
            found.append(s)
    return found, counts


def _search(stage, run_id, line, seeds, started):
    try:
        teams = {t: tuple(int(h) for h in t.split("-")) for sd in seeds.values() for t in sd}
    except (ValueError, AttributeError):
        return "bad"
    sizes = {len(v) for v in teams.values()}
    if len(sizes) != 1:
        return "mixed" if len(sizes) > 1 else None
    k = sizes.pop()
    heroes = tuple(sorted({h for v in teams.values() for h in v}))
    n = len(heroes)
    if n < k + 2:
        return None
    need = math.comb(n, k)
    full = [sd for sd in seeds.values() if len(sd) == need]
    if not full:
        return None
    key = {"-".join(map(str, c)): i for i, c in enumerate(itertools.combinations(heroes, k))}
    y = [0.0] * need
    for sd in full:
        for t, r in sd.items():
            y[key[t]] += r
    return Search(stage_key(stage), "" if line is None else str(line), run_id, started, heroes, k,
                  [v / len(full) for v in y])


_PLANS = {}


def _plan(n, k):
    """Per team (in combinations order): its hero indices and its pair indices; and the pair list."""
    got = _PLANS.get((n, k))
    if got is None:
        pairs = list(itertools.combinations(range(n), 2))
        pid = {p: i for i, p in enumerate(pairs)}
        teams = [(c, [pid[p] for p in itertools.combinations(c, 2)]) for c in itertools.combinations(range(n), k)]
        got = _PLANS[(n, k)] = (teams, pairs)
    return got


def effects(n, k, y):
    """(m, uplift, synergy) for a full k-of-n design: `y` is aligned to combinations(range(n), k). uplift is a list of
    n, synergy a list over combinations(range(n), 2)."""
    teams, pairs = _plan(n, k)
    m = sum(y) / len(y)
    hs, ps = [0.0] * n, [0.0] * len(pairs)
    hc, pc = [0] * n, [0] * len(pairs)
    for (c, pids), v in zip(teams, y):
        for h in c:
            hs[h] += v
            hc[h] += 1
        for p in pids:
            ps[p] += v
            pc[p] += 1
    up = [hs[i] / hc[i] - m for i in range(n)]
    f = (n - 1) / (n - 2)
    syn = [(ps[p] / pc[p] - m) - f * (up[i] + up[j]) for p, (i, j) in enumerate(pairs)]
    return m, up, syn


def jackknife(rows):
    """[(value, se or None, stages)] per coordinate; `rows` is [(block, vector)]. se from a delete-one-block jackknife."""
    if not rows:
        return []
    width = len(rows[0][1])
    tot, cnt = [0.0] * width, len(rows)
    per = {}
    for b, v in rows:
        s, c = per.setdefault(b, [[0.0] * width, 0])
        for i, x in enumerate(v):
            s[i] += x
            tot[i] += x
        per[b][1] = c + 1
    out = []
    nb = len(per)
    for i in range(width):
        value = tot[i] / cnt
        se = None
        if nb >= 2:
            th = [(tot[i] - s[i]) / (cnt - c) for s, c in per.values()]
            mean = sum(th) / nb
            se = math.sqrt((nb - 1) / nb * sum((t - mean) ** 2 for t in th))
        out.append((value, se, cnt))
    return out


def _cell(value, se, stages):
    lo = hi = None
    if se is not None:
        lo, hi = value - Z * se, value + Z * se
    return {"value": value, "lo": lo, "hi": hi, "stages": stages}


def excludes_zero(c):
    return c["lo"] is not None and (c["lo"] > 0 or c["hi"] < 0)


def _table(rows, n):
    """{"heroes": [cell]*n, "pairs": [cell]*C(n,2)} from [(block, uplift + synergy vector)]."""
    jk = jackknife(rows)
    cells = [_cell(*j) for j in jk] if jk else [_cell(0.0, None, 0)] * (n + n * (n - 1) // 2)
    return {"heroes": cells[:n], "pairs": cells[n:]}


def pool_table(searches):
    """{pool (sorted hero tuple): table}. Each table holds stages, winning, informative, the hero and pair cells over
    informative stages, the same per line (>= MIN_LINE_INFORMATIVE informative stages) and the sign agreement between
    the two lines with most informative stages ({"lines": [a, b], "agree": N, "of": M} or None)."""
    by_pool = collections.defaultdict(list)
    for s in searches:
        by_pool[s.heroes].append(s)
    out = {}
    for pool, group in by_pool.items():
        n = len(pool)
        rows = []
        winning = 0
        for s in group:
            wins = sum(1 for v in s.y if v > 0.5)
            winning += wins > 0
            if wins >= MIN_SIDE and len(s.y) - wins >= MIN_SIDE:
                _, up, syn = effects(n, s.k, s.y)
                rows.append((s.line, block_of(s.line, s.stage), up + syn))
        t = {"heroes_ids": list(pool), "stages": len(group), "winning": winning, "informative": len(rows)}
        t.update(_table([(b, v) for _, b, v in rows], n))
        per_line = collections.defaultdict(list)
        for line, b, v in rows:
            per_line[line].append((b, v))
        t["lines"] = {ln: dict(informative=len(r), **_table(r, n))
                      for ln, r in sorted(per_line.items()) if len(r) >= MIN_LINE_INFORMATIVE}
        t["agree"] = _agree(per_line, n)
        out[pool] = t
    return out


def won_most(searches, lines=None):
    """(wins, stages): per team (a tuple of hero ids, ascending), the number of `searches` it won, and the number of
    searches counted. `lines` limits it to those lines (default all). A search is one stage; a win is y > 0.5."""
    wins = collections.Counter()
    stages = 0
    for s in searches:
        if lines is not None and s.line not in lines:
            continue
        stages += 1
        for c, v in zip(itertools.combinations(s.heroes, s.k), s.y):
            if v > 0.5:
                wins[c] += 1
    return wins, stages


def backtest(group, top=20):
    """Back-test of one pool's searches (`group`, all of one hero set and team size). Targets are the stages with a
    winning team. For each line, three rankings of every team are trained on the pool's stages of every other line
    (stages with no winner count, as zeros): summed uplift; uplift plus the synergies of the team's pairs; stages won.
    Ties go to the ascending tuple of hero ids (combinations of the sorted heroes come in that order, so the team index
    is the tie rule). A hit is a target stage that some top-`top` team wins. Returns None when the pool has one line,
    else {"lines": {line: targets}, "targets": N, "hits": {"uplift": a, "pairs": b, "won": c}, "top": top}."""
    group = list(group)
    by_line = collections.defaultdict(list)
    for s in group:
        by_line[s.line].append(s)
    if len(by_line) < 2:
        return None
    pool, k = group[0].heroes, group[0].k
    n = len(pool)
    teams, pairs = _plan(n, k)
    nt, npair = len(teams), len(pairs)
    sums, wsum, count = {}, {}, {}
    for ln, ss in by_line.items():
        v, w = [0.0] * (n + npair), [0] * nt
        for s in ss:
            _, up, syn = effects(n, k, s.y)
            for i, x in enumerate(up + syn):
                v[i] += x
            for i, y in enumerate(s.y):
                w[i] += y > 0.5
        sums[ln], wsum[ln], count[ln] = v, w, len(ss)
    hits = collections.Counter()
    targets = 0
    per_line = {}
    for ln, ss in sorted(by_line.items()):
        tg = [s for s in ss if any(v > 0.5 for v in s.y)]
        if not tg:
            continue
        others = [o for o in by_line if o != ln]
        cnt = sum(count[o] for o in others)
        tot = [sum(sums[o][i] for o in others) / cnt for i in range(n + npair)]
        won = [sum(wsum[o][i] for o in others) for i in range(nt)]
        up_s = [round(sum(tot[h] for h in c), 12) for c, _ in teams]
        pr_s = [round(u + sum(tot[n + p] for p in ps), 12) for u, (_, ps) in zip(up_s, teams)]
        tops = {}
        for name, sc in (("uplift", up_s), ("pairs", pr_s), ("won", won)):
            tops[name] = sorted(range(nt), key=lambda i: (-sc[i], i))[:top]
        for s in tg:
            for name, tp in tops.items():
                hits[name] += any(s.y[i] > 0.5 for i in tp)
        targets += len(tg)
        per_line[ln] = len(tg)
    return {"lines": per_line, "targets": targets, "top": top,
            "hits": {k_: hits[k_] for k_ in ("uplift", "pairs", "won")}}


def backtest_line(bt, top=20):
    if bt is None:
        return "back-test: not run (the pool was searched on one line only)"
    h = bt["hits"]
    return (f"back-test, top {top} from the other lines: uplift {h['uplift']}, uplift and pairs {h['pairs']}, "
            f"teams that won most {h['won']} of {bt['targets']}")


def won_most_top(group, size=50):
    """{"all": [[team, wins]...], line: [...]}: the `size` teams that won most, overall and per line (ties by team)."""
    out = {}
    for name, lines in [("all", None)] + [(ln, {ln}) for ln in sorted({s.line for s in group})]:
        wins, stages = won_most(group, lines)
        top = sorted(wins.items(), key=lambda kv: (-kv[1], kv[0]))[:size]
        out[name] = {"stages": stages, "teams": [["-".join(map(str, c)), w] for c, w in top]}
    return out


def _agree(per_line, n):
    top = sorted(per_line, key=lambda ln: (-len(per_line[ln]), ln))[:2]
    if len(top) < 2:
        return None
    a, b = (_table(per_line[ln], n)["pairs"] for ln in top)
    agree = sum(1 for x, y in zip(a, b) if x["value"] * y["value"] > 0)
    return {"lines": top, "agree": agree, "of": len(a)}


def report_lines(pool, t, verbose=False):
    """The Outcome lines for one pool with a full block."""
    n = len(pool)
    pairs = t["pairs"]
    hero_ex = sum(excludes_zero(c) for c in t["heroes"])
    above = sum(excludes_zero(c) and c["value"] > 0 for c in pairs)
    below = sum(excludes_zero(c) and c["value"] < 0 for c in pairs)
    ag = t["agree"]
    agree = f"{ag['agree']} of {ag['of']}" if ag else "not measured (fewer than two lines)"
    lines = [f"pool of {n}: {t['stages']} stages, {t['winning']} with a winning team, {t['informative']} informative"]
    if verbose:
        lines[0] += " (heroes " + ",".join(map(str, pool)) + ")"
    lines.append(f"hero uplift: {hero_ex} of {n} intervals exclude zero")
    lines.append(f"pair synergy: {above + below} of {len(pairs)} intervals exclude zero (above {above}, below {below}); "
                 f"sign agrees between the two largest lines for {agree}")
    return lines


def measure(stores, json_path=None, verbose=False, out=print, top=20):
    from tools.nearby import open_ro
    found, counts = [], collections.Counter()
    for path in stores:
        db = open_ro(path)
        try:
            f, c = read_all(db)
        finally:
            db.close()
        found += f
        counts.update(c)
    # newest per stage across every store; the counts are recomputed from the merged result
    counts["searches"] = len(found)
    searches, counts["stages"], counts["multi"] = newest(found)
    tables = pool_table(searches)
    groups = collections.defaultdict(list)
    for s in searches:
        groups[s.heroes].append(s)
    for pool, t in tables.items():  # validate before anything is printed
        if t["informative"] >= MIN_POOL_INFORMATIVE:
            teams = math.comb(len(pool), groups[pool][0].k)
            if top > teams:
                raise UsageError(f"--top {top} is more than the {teams} teams of a pool of {len(pool)}")
    out(f"complete searches: {counts['searches']} over {counts['stages']} stages")
    out(f"groups: {counts['groups']}, incomplete: {counts['incomplete']} (mixed sizes {counts['mixed']}), "
        f"stages searched more than once: {counts['multi']}"
        + (f"; unusable team_key: {counts['bad']}" if counts["bad"] else ""))
    small = []
    for pool, t in sorted(tables.items(), key=lambda kv: (-kv[1]["informative"], kv[0])):
        if t["informative"] >= MIN_POOL_INFORMATIVE:
            for line in report_lines(pool, t, verbose):
                out(line)
            t["backtest"] = backtest(groups[pool], top)
            t["won_most"] = won_most_top(groups[pool])
            out(backtest_line(t["backtest"], top))
        else:
            small.append(t)
    if small:
        out(f"other pools: {len(small)} with fewer than {MIN_POOL_INFORMATIVE} informative stages "
            f"({sum(t['stages'] for t in small)} stages)")
    if json_path:
        from gamelab.paths import ensure_outside_repo
        p = ensure_outside_repo(json_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        doc = {"counts": dict(counts), "pools": [dict(t, pool="-".join(map(str, pool))) for pool, t in tables.items()]}
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
        out(f"wrote {p}")
    return tables, counts


def mean_ranks(damage):
    """Ranks of `damage` (rank 1 is the most; equal values share the mean of their ranks); None when all are equal."""
    order = sorted(range(len(damage)), key=lambda i: -damage[i])
    rank = [0.0] * len(damage)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and damage[order[j + 1]] == damage[order[i]]:
            j += 1
        for t in range(i, j + 1):
            rank[order[t]] = (i + j) / 2 + 1
        i = j + 1
    return None if len(set(damage)) == 1 else rank


def _lowest(means):
    """The key with the lowest mean (ties: the lowest key); None when `means` is empty."""
    return min(means, key=lambda k: (means[k], k)) if means else None


def read_screens(db):
    """({(stage, run_id, team_key, seed, hero order): cell}, battles): the optimizer's `screen` sightings with a damage
    and no error. A cell is {"sets": {square set: (squares in hero order, damage)}, "keys": {battle_key}, "sub": bool};
    a repeated square set keeps its largest damage, `sub` is true when any battle of the group has a subordinate unit."""
    q = ("SELECT s.stage, s.run_id, b.team_key, b.seed, b.units, b.damage, s.battle_key FROM sightings s "
         "JOIN battles b ON b.battle_key = s.battle_key "
         "WHERE s.source = 'optimizer' AND s.site = 'screen' AND b.error IS NULL AND b.damage IS NOT NULL")
    out, n = {}, 0
    for stage, run_id, team, seed, units, damage, bkey in db.execute(q):
        units = json.loads(units)
        hero = [u for u in units if u[0] == "hero"]
        key = (stage, run_id, team, seed, tuple(u[1] for u in hero))
        cell = out.setdefault(key, {"sets": {}, "keys": set(), "sub": False})
        _put(cell, tuple(u[2] for u in hero), damage)
        cell["keys"].add(bkey)
        cell["sub"] = cell["sub"] or any(u[0] == "sub" for u in units)
        n += 1
    return out, n


def _put(cell, squares, damage):
    old = cell["sets"].get(frozenset(squares))
    if old is None or damage > old[1] or (damage == old[1] and squares < old[0]):
        cell["sets"][frozenset(squares)] = (squares, damage)


def merge_screens(into, other):
    """Add the groups of `other` to `into` with one rule, whatever the order of the stores: a square set keeps its largest
    damage (the smaller squares tuple on a tie), battle keys are united, `sub` is true if either has one."""
    for key, cell in other.items():
        mine = into.setdefault(key, {"sets": {}, "keys": set(), "sub": False})
        for sq, damage in cell["sets"].values():
            _put(mine, sq, damage)
        mine["keys"] |= cell["keys"]
        mine["sub"] = mine["sub"] or cell["sub"]
    return into


def drop_repeats(screens):
    """(screens, dropped): per screen (stage, team, seed, hero order) a run whose battle_key set was already seen for that
    screen is the same battles sighted again and is dropped; runs with other battles are kept as their own screens."""
    seen, kept, dropped = set(), {}, 0
    for key in sorted(screens, key=lambda k: tuple(str(x) for x in k)):
        sig = (key[0], key[2], key[3], key[4], frozenset(screens[key]["keys"]))
        if sig in seen:
            dropped += 1
            continue
        seen.add(sig)
        kept[key] = screens[key]
    return kept, dropped


CHANCE_TRIALS = 2000
CHANCE_SEED = 20261217


def chance_split(shapes, trials=CHANCE_TRIALS):
    """Expected best front-row counts [0..3] if damage ranks were random. `shapes` is {(n0, n1, n2, n3): screens}, the
    battles of a screen with that many heroes in the front row. Each shape is shuffled `trials` times with one fixed-seed
    generator (shapes in sorted order); the group with the lowest mean rank wins, ties go to the lower count.
    `shortcut:` a sampled null, not the exact probability (about 1 point of share of error at 2,000 trials)."""
    import random
    rng = random.Random(CHANCE_SEED)
    out = [0.0] * 4
    for shape, screens in sorted(shapes.items()):
        total = sum(shape)
        ranks = list(range(1, total + 1))
        wins = [0] * 4
        for _ in range(trials):
            rng.shuffle(ranks)
            i, best, bm = 0, None, None
            for c, size in enumerate(shape):
                if size:
                    m = sum(ranks[i:i + size]) / size
                    if bm is None or m < bm:
                        best, bm = c, m
                    i += size
            wins[best] += 1
        for c in range(4):
            out[c] += screens * wins[c] / trials
    return out


def is_complete(cell):
    """A complete screen: 1,287, 792 or 462 square sets of its hero units, one battle for each, and no subordinate unit
    (a subordinate takes a square of its own, so its screen is a different search)."""
    return len(cell["sets"]) in SCREEN_SIZES and len(cell["keys"]) == len(cell["sets"]) and not cell["sub"]


def screen_stats(screens):
    """The squares counts of `read_screens`' groups (after `drop_repeats`). Returns a dict: screens, complete, other (groups
    that are not complete), tied (complete, all damage equal), front (best front-row count -> screens), front_ties
    (screens where two counts had equal means), chance (expected `front` if ranks were random), heroes and positions
    (hero or place in the hero order -> {screens, best: row -> screens}), one_row / heroes_ok and one_pos / positions_ok
    (those with MIN_SCREENS screens, and of them with one row best on ONE_ROW_SHARE of them)."""
    st = {"screens": len(screens), "complete": 0, "other": 0, "tied": 0, "front": collections.Counter(),
          "front_ties": 0, "heroes": {}, "positions": {}}
    shapes = collections.Counter()
    for key, cell in sorted(screens.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        if not is_complete(cell):
            st["other"] += 1
            continue
        st["complete"] += 1
        rows = list(cell["sets"].values())
        rank = mean_ranks([d for _, d in rows])
        if rank is None:
            st["tied"] += 1
            continue
        by_front = collections.defaultdict(list)
        for (sq, _), r in zip(rows, rank):
            by_front[sum(ROW_OF.get(x) == 1 for x in sq)].append(r)
        shapes[tuple(len(by_front.get(c, ())) for c in range(4))] += 1
        means = {c: sum(v) / len(v) for c, v in by_front.items()}
        best = _lowest(means)
        st["front"][best] += 1
        st["front_ties"] += sum(1 for v in means.values() if v == means[best]) > 1
        for i, hero in enumerate(key[4]):
            by_row = collections.defaultdict(list)
            for (sq, _), r in zip(rows, rank):
                by_row[ROW_OF.get(sq[i], 0)].append(r)
            means = {row: sum(v) / len(v) for row, v in by_row.items() if len(v) >= MIN_PLACED}
            for tab, who in ((st["heroes"], hero), (st["positions"], i)):
                h = tab.setdefault(who, {"screens": 0, "best": collections.Counter()})
                h["screens"] += 1
                if means:
                    h["best"][_lowest(means)] += 1
    st["chance"] = chance_split(shapes)
    for tab, ok, one in ((st["heroes"], "heroes_ok", "one_row"), (st["positions"], "positions_ok", "one_pos")):
        good = [h for h in tab.values() if h["screens"] >= MIN_SCREENS]
        st[ok] = len(good)
        st[one] = sum(1 for h in good if max(h["best"].values(), default=0) >= ONE_ROW_SHARE * h["screens"])
    return st


def squares_counts(st):
    """The counts of `screen_stats` with no hero id: what the site stores and the guide states."""
    return {"complete": st["complete"], "other": st["other"], "tied": st["tied"], "front": [st["front"][c] for c in range(4)],
            "chance": [round(x, 1) for x in st["chance"]], "one_row": st["one_row"], "heroes_ok": st["heroes_ok"],
            "one_pos": st["one_pos"], "positions_ok": st["positions_ok"], "share": ONE_ROW_SHARE,
            "min_screens": MIN_SCREENS, "min_placed": MIN_PLACED}


def squares_line(st):
    f = st["front"]
    return (f"complete square screens: {st['complete']}; best front-row count "
            + ", ".join(f"{c} on {f[c]}" for c in range(4))
            + f"; one best row on {round(ONE_ROW_SHARE * 100)}% of screens for {st['one_row']} of {st['heroes_ok']} heroes")


def squares(stores, json_path=None, out=print):
    from tools.nearby import open_ro
    screens, battles = {}, 0
    for path in stores:
        db = open_ro(path)
        try:
            s, n = read_screens(db)
        finally:
            db.close()
        merge_screens(screens, s)
        battles += n
    screens, dropped = drop_repeats(screens)
    st = screen_stats(screens)
    out(f"screen groups: {st['screens']} from {battles} battles ({dropped} runs that only sighted the same battles again "
        f"were dropped); not complete (another size, a subordinate unit, or more battles than square sets): {st['other']}; "
        f"complete with every damage equal (no best): {st['tied']}; front-row counts tied: {st['front_ties']}")
    out(squares_line(st))
    out("by chance alone (damage ranks shuffled, fixed seed, "
        f"{CHANCE_TRIALS} per screen shape): best front-row count " + ", ".join(f"{c} on {st['chance'][c]:.0f}" for c in range(4))
        + f"; one best row by position in the hero order: {st['one_pos']} of {st['positions_ok']} positions")
    if json_path:
        from gamelab.paths import ensure_outside_repo
        p = ensure_outside_repo(json_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        doc = {k: v for k, v in st.items() if k not in ("heroes", "positions")}
        for name in ("heroes", "positions"):
            doc[name] = {str(h): {"screens": v["screens"], "best": dict(v["best"])} for h, v in st[name].items()}
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, indent=1, sort_keys=True, default=dict)
        out(f"wrote {p}")
    return st

def main(argv=None, out=print):
    ap = argparse.ArgumentParser(prog="tools.synergy", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="uplift and pair synergy of the complete searches")
    m.add_argument("--history-dir", action="append", help="history folder (repeatable; default <work>/history)")
    m.add_argument("--json", help="write the full table here (outside the repo)")
    m.add_argument("--verbose", action="store_true", help="print hero ids")
    m.add_argument("--top", type=int, default=20, help="teams in each back-test ranking (default 20)")
    q = sub.add_parser("squares", help="what the stored square screens say about rows")
    q.add_argument("--history-dir", action="append", help="history folder (repeatable; default <work>/history)")
    q.add_argument("--json", help="write the counts here (outside the repo)")
    a = ap.parse_args(argv)
    if a.cmd == "measure" and a.top < 1:
        print("--top must be 1 or more", file=sys.stderr)
        return 2
    from tools import history as hist
    dirs = a.history_dir or [None]
    stores = [hist.history_dir(d, cli=True) / "battles.db" for d in dirs]
    for p in stores:
        if not Path(p).is_file():
            print(f"no store at {p}", file=sys.stderr)
            return 2
    if a.cmd == "squares":
        squares(stores, a.json, out)
        return 0
    try:
        measure(stores, a.json, a.verbose, out, a.top)
    except UsageError as e:
        print(e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
