"""Benchmark the formation search against exhaustive search on cases where teams differ (OPT-9).

    .venv/bin/python -m tools.opt_bench [--case NAME ...] [--workers 10] [--restarts 0,2]
    .venv/bin/python -m tools.opt_bench --group 102206 --pool 1-10 --level 112 --seeds 5   # screen a group
    .venv/bin/python -m tools.opt_bench --case w206 --live   # replay the search in one runtime against the cache

Why: OPT-1..4 measured the search on groups 102105 and 102180. Since OPT-7 plays ultimates (`ults` auto), up to 226 of
252 teams win 3 of 3 there and every winner deals the same damage (the enemies' total), so only battle time orders
the top and "found the best team" says little. The cases below are later groups of the same Wild progression,
where few teams of the pool win (findings, OPT-9, for the spread each one shows).

For each case every team of the pool is played on every seed (all cores, one Lua runtime per worker process), and
each battle's (won, damage, ms) is cached in WORK/opt-bench/ (one JSON per case, keyed by its parameters and the
decoded pack and the engine-driving code, pack_id; never in the repository). Then, from the cache:
- the spread: teams per win count, distinct scores, how many teams tie at the top;
- gamelab.sim.optimize.search (tools.optimize's composition phase) with each --restarts value, and the battles it
  played, bounded seed by seed as optimize.engine_evaluator plays them. Teams are read from the cache; a team not in
  it (a partial team of the OPT-1..9 greedy start, in caches written then) is played on demand and cached;
- tools.lineup's ranking, emulated: every team on the first seed, the best `LINEUP_TOP` replayed on all seeds, by
  (wins, damage), the way its phases 1 and 2 rank (on the cached battles: Wild groups have no stage template to run
  the tool on; lineup_pick lists the differences).
Every method's team is ranked among all teams by the same keys: (wins, damage), which "found the best team" counts,
the full score (wins, damage, -ms) the search optimizes, and wins alone.
The search and the screening are deterministic, so reading the cache gives the scores a live run would, provided a
battle does not depend on what the runtime played before; --live checks that by replaying the search in one runtime.
shortcut: slot order is not searched (tools.optimize --place, OPT-2/OPT-8); composition only, in pool order.
PvE only, offline: the game's config monsters (AGENTS.md, hard rules).
"""
import argparse
import hashlib
import itertools
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import luajit  # noqa: E402
from gamelab.sim import optimize  # noqa: E402
from gamelab.sim.rng import battle_seeds  # noqa: E402

LINEUP_TOP = 20  # tools.lineup --top default
SAVE_EVERY = 500  # teams between cache writes during an exhaustive run
# Wild groups past the point where hero level 112 stops winning (OPT-9 screening, findings). IDs only, no config.
CASES = {
    "w105": dict(group=102105, pool="1-10", level=112, seeds=3),  # OPT-1..7 reference: most teams win
    "w204": dict(group=102204, pool="1-10", level=112, seeds=5),
    "w212": dict(group=102212, pool="1-10", level=112, seeds=5),
    "w304": dict(group=102304, pool="1-10", level=112, seeds=5),
    "w312": dict(group=102312, pool="1-10", level=112, seeds=5),
    "w441": dict(group=102441, pool="1-10", level=112, seeds=5),
    "w304-15": dict(group=102304, pool="1-15", level=112, seeds=5),
    "w312-15": dict(group=102312, pool="1-15", level=112, seeds=5),
}
DEFAULT = ["w204", "w212", "w304", "w312", "w441", "w304-15", "w312-15"]


def parse_pool(text):
    from tools.optimize import parse_pool as parse
    return parse(text)


def case_key(c, pack):
    """File name for a case's cache: its parameters and the decoded pack plus engine code (pack_id), so a change in
    any of them starts afresh."""
    raw = json.dumps({**c, "pack": pack}, sort_keys=True)
    return f"g{c['group']}-{hashlib.sha256(raw.encode()).hexdigest()[:12]}.json"


ENGINE_CODE = ["gamelab/sim/host.py", "gamelab/sim/rng.py"]


def pack_id():
    """The decoded pack (its manifest: every Lua chunk's sha256) and the Python that drives the engine: host.py holds
    the Lua stand-ins (PRELUDE and the injected helpers), rng.py the seeds, optimize.heroes_for builds the heroes.
    shortcut: this file and the rest of optimize.py (the search itself) are left out (every edit would replay the
    benchmark); a change to _battles needs WORK/opt-bench/ cleared."""
    import inspect
    from gamelab.sim import host
    h = hashlib.sha256()
    m = host.igame_dir() / "manifest.json"
    h.update(m.read_bytes() if m.exists() else str(host.igame_dir()).encode())
    root = Path(__file__).resolve().parent.parent
    for f in ENGINE_CODE:
        h.update((root / f).read_bytes())
    h.update(inspect.getsource(optimize.heroes_for).encode() + luajit.digest())  # no digest for the stock engine
    return h.hexdigest()[:12]


def score(battles):
    """Per-seed [(won, damage, ms)] -> the optimizer's score (wins, damage, -ms); None (a host error) -> FAILED."""
    if battles is None:
        return optimize.FAILED
    return (sum(b[0] for b in battles), sum(b[1] for b in battles), -sum(b[2] for b in battles))


def spread(scores):
    """{team: score} -> how well a case separates teams."""
    wins = Counter(s[0] for s in scores.values())
    top_w = max(wins)
    best = max(scores.values())
    return {"teams": len(scores), "wins": dict(sorted(wins.items(), reverse=True)), "win_levels": len(wins),
            "top_wins": top_w, "tie_top_wins": wins[top_w],
            "tie_top_wins_damage": sum(s[:2] == best[:2] for s in scores.values()),
            "distinct_scores": len(set(scores.values())), "tie_top_score": sum(s == best for s in scores.values())}


def rank(scores, team, key=lambda s: s):
    """1 + the number of teams that score strictly higher than `team` under `key`."""
    mine = key(scores[team])
    return 1 + sum(key(s) > mine for s in scores.values())


def lineup_pick(battles, teams, top=LINEUP_TOP):
    """tools.lineup's phases 1-2, emulated on cached battles {team: [(won, damage, ms)] per seed}: rank `teams` (in
    pool order, as itertools.combinations gives them) by their first seed (won, damage), keep `top`, rerank those by
    (wins, damage) over all seeds. First-seed ties keep pool order (stable sort); phase-2 ties keep the first-seed
    order (tools.lineup._rank sorts stably over phase 2 played in phase-1 order).
    Differences from tools.lineup (the emulation reads the cache): its first seed is the captured battle's seed, then
    battle_seeds(n-1), and its battles are backstage, here battle_seeds(n) and the case's ults; a host error is a
    loss with no damage there, never picked here (none occurred in the benchmark). Since OPT-65 `tools.lineup --score
    win` ranks by wins, then the lower battle time of the won seeds, then damage; this emulation has no time."""
    ok = [t for t in teams if battles.get(t) is not None]
    first = sorted(ok, key=lambda t: (battles[t][0][0], battles[t][0][1]), reverse=True)[:top]
    return max(first, key=lambda t: score(battles[t])[:2])  # max keeps the first of equals


# ---- worker side: one Lua runtime per process ----
_W = {}


def _init(work):
    luajit.may_play = True  # a comparison; it writes no history
    if work:
        os.environ["GAMELAB_WORK_DIR"] = work


def _battles(task):
    """(group, team, level, quality, seeds, ults) -> (team, [(won, damage, ms)] per seed, or None on a host error)."""
    from gamelab.sim import host
    group, team, level, quality, seeds, ults = task
    if "lua" not in _W:
        _W["lua"] = host.new_runtime()
        host.load(_W["lua"])
        _W["win"] = dict(host._enums()[".enumx.BattleResult"])["BattleResult_Victory"]
    out = []
    for seed in seeds:
        lua = _W["lua"]
        try:
            r = host.run(lua, host.stage(lua, group, optimize.heroes_for(team, level, quality), seed=seed), ults=ults)
        except (RuntimeError, ValueError):  # the engine is left mid-battle: a fresh runtime for the next task
            del _W["lua"]
            return tuple(team), None
        out.append((int(r["result"] == _W["win"]), r.get("damage") or 0,
                    sum(x.get("battleMs") or 0 for x in r["rounds"])))
    return tuple(team), out


class Bench:
    """One case: its cache of battles, filled by `exhaustive` and by `evaluate` on demand."""

    def __init__(self, name, c, cache_dir):
        self.name, self.c = name, c
        self.pool = parse_pool(c["pool"])
        self.seeds = list(battle_seeds(c["seeds"]))
        self.path = Path(cache_dir) / case_key(c, pack_id())
        self.battles = {}
        raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else None
        if raw is not None and raw.get("seeds") == self.seeds:  # other seeds: ignore the cache
            self.battles = {tuple(int(x) for x in k.split(",")): (None if v is None else [tuple(b) for b in v])
                            for k, v in raw["battles"].items()}

    def save(self):
        """Write to a temporary file, then replace: an interrupt never leaves a truncated cache."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"case": self.c, "pack": pack_id(), "seeds": self.seeds,
                       "battles": {",".join(map(str, t)): b for t, b in sorted(self.battles.items())}}, f)
        os.replace(tmp, self.path)

    def task(self, team):
        c = self.c
        return c["group"], list(team), c["level"], c.get("quality", 4), self.seeds, c["ults"]

    def exhaustive(self, ex):
        """Every team of `size` from the pool, members in pool order; returns the number of battles played now."""
        todo = [t for t in itertools.combinations(self.pool, self.c["size"]) if t not in self.battles]
        for i, (team, b) in enumerate(ex.map(_battles, [self.task(t) for t in todo], chunksize=4), 1):
            self.battles[team] = b
            if i % SAVE_EVERY == 0:  # an interrupted run keeps what it played
                self.save()
        if todo:
            self.save()
        return len(todo) * len(self.seeds)

    def teams(self):
        return list(itertools.combinations(self.pool, self.c["size"]))

    def full(self):
        return {t: score(self.battles[t]) for t in self.teams() if t in self.battles}

    def battles_of(self, team):
        """The cached battles of `team`, else played here (and cached)."""
        key = tuple(team)
        if key not in self.battles:
            self.battles[key] = _battles(self.task(key))[1]
            self.new = True
        return self.battles[key]

    def evaluate(self, team):
        """For search(): the cached score, else the battles played here."""
        return score(self.battles_of(team))

    def evaluator(self):
        """evaluate for search() with per_seed, as optimize.engine_evaluator: the battles one seed at a time, so the
        search stops teams early as it would live; self.played counts the battles a live run would play."""
        def per_seed(team):
            for b in self.battles_of(team) or [None]:  # a host error: nothing to yield, as the engine stops
                if b is None:
                    return
                self.played += 1
                yield b
        evaluate = self.evaluate
        f = lambda team: evaluate(team)
        f.per_seed, f.seeds = per_seed, len(self.seeds)
        return f

    played = 0


def resolve(name, c):
    """Fill in a case's defaults: ults from the group's mode (host.default_ults), size from the field (capacity)."""
    from gamelab.sim import host
    c = {"quality": 4, "size": 5, **c}
    if c.get("ults") is None:
        lua = host.new_runtime()
        host.load(lua)
        c["ults"] = host.default_ults(lua, c["group"])[0]
    pool = parse_pool(c["pool"])
    cap = optimize.capacity(c["group"], pool[:c["size"]], c["level"], c["quality"], ults=c["ults"])
    c["size"] = min(c["size"], cap)
    return c


def run_case(b, restarts, out=print):
    """Spread, then search and lineup against exhaustive, from the cache. Returns one result row per method."""
    full = b.full()
    sp = spread(full)
    best = max(full.values())
    out(f"{b.name}: group {b.c['group']}, pool {b.c['pool']} ({len(b.pool)}), level {b.c['level']}, "
        f"{len(b.seeds)} seeds, ults {b.c['ults']}, teams of {b.c['size']}: {sp['teams']} teams")
    out(f"  teams by wins: {sp['wins']}; {sp['win_levels']} win levels, {sp['tie_top_wins']} at the top win count "
        f"({sp['top_wins']}), {sp['tie_top_wins_damage']} at the top (wins, damage), {sp['tie_top_score']} at the top"
        f" full score; {sp['distinct_scores']} distinct scores")
    rows = []
    for r in restarts:
        b.new, b.played = False, 0
        team, scores = optimize.search(b.pool, b.evaluator(), b.c["size"], None, r)
        if b.new:
            b.save()
        rows.append(dict(case=b.name, method=f"search r{r}", team=team, battles=b.played))
    # lineup replays its phase-1 seed in phase 2 (tools/lineup.py phase2 over `seeds`): teams + top x seeds battles
    rows.append(dict(case=b.name, method="lineup ranking, emulated", team=lineup_pick(b.battles, b.teams()),
                     battles=sp["teams"] + min(LINEUP_TOP, sp["teams"]) * len(b.seeds)))
    for row in rows:  # every method ranked by the same keys: (wins, damage), the full score, wins alone
        s = full[row["team"]]
        row.update(rank=rank(full, row["team"], lambda x: x[:2]), rank_full=rank(full, row["team"]),
                   rank_wins=rank(full, row["team"], lambda x: x[0]), wins=s[0], best_wins=best[0],
                   dmg_gap=1 - s[1] / best[1] if best[1] else 0.0)
        out(f"  {row['method']}: {list(row['team'])} wins {row['wins']} of {len(b.seeds)} (best {row['best_wins']}),"
            f" rank by (wins, damage) {row['rank']} of {sp['teams']}, by full score {row['rank_full']}, by wins"
            f" {row['rank_wins']}, damage {1 - row['dmg_gap']:.1%} of the best team's, {row['battles']} battles")
    return sp, rows


def live_check(b):
    """Replay the default search in one fresh runtime, battle after battle, and compare every score it played on all
    seeds with the cache (written by the workers in combination order). Returns (equal, compared)."""
    evaluate = optimize.engine_evaluator(b.c["group"], b.seeds, b.c["level"], b.c["quality"], ults=b.c["ults"])
    _, scores = optimize.search(b.pool, evaluate, b.c["size"])
    known = [t for t in scores if t in b.battles]
    return sum(scores[t] == score(b.battles[t]) for t in known), len(known)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", action="append", choices=sorted(CASES), help=f"named case (default {DEFAULT})")
    ap.add_argument("--group", type=int, help="an ad-hoc case instead: single-field BattleGroup ID")
    ap.add_argument("--pool", default="1-10", help="with --group (also --level, --seeds, --ults)")
    ap.add_argument("--level", type=int, default=112)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--ults", choices=["auto", "backstage", "taps"], help="default: from the group's mode")
    ap.add_argument("--restarts", default="0,2", help="search restarts to measure, comma-separated")
    ap.add_argument("--workers", type=int, default=None,
                    help="worker processes (default: run_cost.default_workers: GAMELAB_WORKERS, else min(cores, half the memory / 256 MiB))")
    ap.add_argument("--live", action="store_true", help="also replay the default search in one runtime")
    a = ap.parse_args(argv)
    if a.workers is None:  # OPT-28 step 6
        from tools import run_cost
        try:
            a.workers = run_cost.default_workers()
        except run_cost.WorkersError as e:
            sys.exit(str(e))
    adhoc = [f for f in ("pool", "level", "seeds", "ults") if getattr(a, f) != ap.get_default(f)]
    if adhoc and not a.group:
        ap.error(f"--{', --'.join(adhoc)} need --group (named cases fix their own)")
    from gamelab.paths import work_dir
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    if a.group:
        cases = {f"g{a.group}": dict(group=a.group, pool=a.pool, level=a.level, seeds=a.seeds, ults=a.ults)}
    else:
        cases = {n: CASES[n] for n in (a.case or DEFAULT)}
    luajit.may_play = True
    restarts = [int(x) for x in a.restarts.split(",")]
    cache_dir = work_dir("opt-bench")
    results = []
    with ProcessPoolExecutor(a.workers, initializer=_init, initargs=(os.environ.get("GAMELAB_WORK_DIR"),)) as ex:
        for name, c in cases.items():
            t0 = time.monotonic()  # reporting only
            b = Bench(name, resolve(name, c), cache_dir)
            played = b.exhaustive(ex)
            print(f"{name}: exhaustive {played} battles played now in {time.monotonic() - t0:.0f} s "
                  f"({a.workers} workers; cache {b.path})")
            t1 = time.monotonic()
            _, rows = run_case(b, restarts)
            print(f"  search and lineup from the cache: {time.monotonic() - t1:.0f} s")
            results += rows
            if a.live:
                t2 = time.monotonic()
                eq = live_check(b)
                print(f"  live search (one runtime): {eq[0]} of {eq[1]} worker-played teams equal the cache,"
                      f" {time.monotonic() - t2:.0f} s")
    for method in dict.fromkeys(r["method"] for r in results):
        rows = [r for r in results if r["method"] == method]
        print(f"{method} found the best team by (wins, damage) in {sum(r['rank'] == 1 for r in rows)} of {len(rows)}"
              f" cases (by full score {sum(r['rank_full'] == 1 for r in rows)}), "
              f"the best win count in {sum(r['wins'] == r['best_wins'] for r in rows)} of {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
