"""Formation optimizer (OPT-1): the team from a hero pool with the highest win rate against one PvE BattleGroup.

Why: the goal is "given an enemy formation and a hero pool, find high-win-rate compositions by running the
simulator" (AGENTS.md). The game's own engine runs headless (gamelab.sim.host), so a team is scored by playing it:
n seeds (tools.optimize uses gamelab.sim.rng.battle_seeds) give n battles with different `ed.rand` streams (LD-5), and the score is (wins, total damage, minus total
battle time). Damage breaks ties between equal win counts (what BtOutput.damage counts is ASSUMED to be the player
side's damage; a win reaches the same total, MEASURED), then the shorter battles win.

Search, deterministic (no `random`, no set iteration; AGENTS.md section 7), OPT-13:
1. starts: the pool's cyclic windows of `size` consecutive heroes (pool[i:i+size], wrapping), so every hero is in
   `size` start teams; each is played;
2. climb from the best start: steepest ascent over single swaps (replace one member with one non-member), moving to
   the best-scoring neighbour while it beats the current team;
3. restarts: climb again from each of the next `restarts` best starts not yet climbed or reached (default 2).
Ties go to the earlier hero in the pool. No battle is played twice (cache keyed by the members in pool order).
A `budget` caps the number of distinct teams played; when it runs out the best team seen so far is returned.
Bounded seeds: an evaluator with `per_seed` (engine_evaluator) yields one battle at a time, and the search stops a
neighbour once its remaining seeds cannot reach the wins it needs to beat the best team so far. The stopped team keeps
its battles; asked again with a lower bar, it resumes at the next seed. That never changes the result, only the
battles played.
Why not greedy (OPT-1..OPT-9): it built the team from partial teams, which
were ranked by damage alone.

A field deploys only as many player units as its position list holds (`#playerPosConfig.desList`, after sorting the
team by slot; READ IN CODE, game_module1 81699-81990), and heroes in the battle message that do not deploy still
change the result. So the team size is the field's capacity, measured by `capacity()` from the
heroes the engine placed (BtOutput rounds[1].Input.self.slotUnits; `selfDyns` also counts summoned units), and by
default only heroes that will deploy are sent. Whether the game's own battle message carries undeployed heroes is
not established (ASSUMED either way), so tools.optimize --keep-roster searches full-size teams instead.

Placement (OPT-2): the slot order changes the result. place() searches the order of one team
by swapping two slots at a time, first improvement, until no swap helps; tools.optimize runs it on the best teams.
shortcut: composition is searched with members in pool order, and only then placed; a team that wins only in some
other order can be missed in the first phase.
shortcut: local search, not exhaustive: the result is the best of 1 + `restarts` local optima of the swap
neighbourhood.

Ultimates (OPT-7): Wild battles (BattleGroup.Mode 2 and 7, category Wild) have
`BattleModeCategory.TapUlt` on: the player's units ult only when tapped, and a built battle carries no taps.
The game never runs a Wild battle backstage
(`enumx.BackStageBattleType` has only Stage and GuildHuntRally); the client plays it, and with the auto button on
the engine taps each ult when it is ready. So the evaluators play `ults="auto"` by default (gamelab.sim.host.run:
"auto", "backstage" or "taps"). ASSUMED: the player keeps auto on.
PvE only, offline: it plays the game's config monsters, never another player's team.
"""
FAILED = (-1, 0, 0)  # a team whose battle the host cannot run ranks below any played team
CUT = (-2, 0, 0)  # a team stopped early: it cannot reach the wins asked for (not a score; never kept in scores)


class BudgetSpent(Exception):
    pass


def windows(pool, size):
    """The default starts: pool[i:i+size] for each i, wrapping round, members in pool order, without repeats."""
    pool = list(dict.fromkeys(pool))
    n = min(size, len(pool))
    out = []
    for i in range(len(pool)):
        team = tuple(sorted((pool[(i + j) % len(pool)] for j in range(n)), key=pool.index))
        if team not in out:
            out.append(team)
    return out


def search(pool, evaluate, size=5, budget=None, restarts=2, starts=None):
    """pool: hero keys in preference order (ties go to the earlier one; repeats are dropped). evaluate(team) -> a
    score tuple (higher is better, e.g. (wins, damage, -ms)) or None. With `evaluate.per_seed` set (an iterator of
    one (won, damage, ms) per seed, None for a battle the host cannot run) and `evaluate.seeds` (their number), the
    score is (wins, damage, -ms) and a team is played seed by seed, stopped once it cannot win enough to matter.
    starts: the full teams to climb from (default windows(pool, size)); the climb runs from the best start, then from
    each of the next `restarts` best starts. Returns (best team, {team: score}) with teams as tuples in pool order;
    teams stopped early are not in the dict."""
    pool = list(dict.fromkeys(pool))
    order = {h: i for i, h in enumerate(pool)}
    n = min(size, len(pool))
    per_seed = getattr(evaluate, "per_seed", None)
    scores, partial = {}, {}  # partial: a stopped team's [its per_seed iterator, wins, damage, ms, seeds played]

    def key(team):
        return tuple(sorted(team, key=order.__getitem__))

    def rank(t):
        return scores[t], [-order[h] for h in t]

    def score(team, need=None):
        k = key(team)
        if k in scores:
            return scores[k]
        if k not in partial and budget is not None and len(scores) + len(partial) >= budget:
            raise BudgetSpent
        if per_seed is None:
            scores[k] = evaluate(list(k)) or FAILED
            return scores[k]
        p = partial.setdefault(k, [None, 0, 0, 0, 0])
        if p[0] is None:
            p[0] = iter(per_seed(list(k)))
        while p[4] < evaluate.seeds:
            if need is not None and p[1] + evaluate.seeds - p[4] < need:
                return CUT  # the rest of the seeds cannot reach `need` wins
            b = next(p[0], None)
            if b is None:  # the host could not run it
                del partial[k]
                scores[k] = FAILED
                return FAILED
            p[1], p[2], p[3], p[4] = p[1] + b[0], p[2] + b[1], p[3] + b[2], p[4] + 1
        del partial[k]
        scores[k] = (p[1], p[2], -p[3])
        return scores[k]

    def climb(team):
        while True:
            bar, step = score(team), None
            for i in range(n):
                for h in pool:
                    if h not in team:
                        cand = team[:i] + [h] + team[i + 1:]
                        s = score(cand, bar[0])
                        if s > bar:
                            bar, step = s, cand
            if step is None:
                return key(team)
            team = step

    if starts is None:
        starts = windows(pool, size)
    for t in starts:
        if len(t) != n or len(set(t)) != n or any(h not in order for h in t):
            raise ValueError(f"start {t}: needs {n} different heroes from the pool")
    starts = [key(t) for t in starts]
    try:
        for t in starts:
            score(t)
        done = set()
        for _ in range(restarts + 1):
            fresh = [t for t in starts if t not in done]
            if not fresh:
                break
            start = max(fresh, key=rank)
            done.add(start)
            done.add(climb(list(start)))  # the optimum reached: not a start again
    except BudgetSpent:
        pass
    if not scores:  # budget too small to play one team
        return None, scores
    return max(scores, key=rank), scores


def place(team, evaluate, budget=None):
    """The slot order of `team` (slot i = position i in the list) with the best score: pairwise swaps from the given
    order, first improvement, ties keep the earlier order. Returns (best order, {order: score})."""
    scores = {}

    def score(order):
        if order not in scores:
            if budget is not None and len(scores) >= budget:
                raise BudgetSpent
            scores[order] = evaluate(list(order)) or FAILED
        return scores[order]

    best = tuple(team)
    try:
        improved = True
        while improved:
            improved, current = False, score(best)
            for i in range(len(best)):
                for j in range(i + 1, len(best)):
                    cand = list(best)
                    cand[i], cand[j] = cand[j], cand[i]
                    if score(tuple(cand)) > current:
                        best, improved = tuple(cand), True
                        break
                if improved:
                    break
    except BudgetSpent:
        best = max(scores, key=lambda o: scores[o]) if scores else best
    return best, scores


def heroes_for(tids, level=100, quality=4, roster=None):
    """msg.Hero dicts for `tids`: the roster's entry (its own level, quality, equips...) when it has one (OPT-4),
    else {tid, level, quality}."""
    roster = roster or {}
    return [dict(roster[t]) if t in roster else {"tid": t, "level": level, "quality": quality} for t in tids]


def capacity(group_id, tids, level=100, quality=4, runtime=None, roster=None, ults="auto"):
    """How many of `tids` (in slot order) the field deploys: the placed player heroes in one battle's output."""
    from gamelab.sim import host
    lua = runtime() if runtime else host.new_runtime()
    if not runtime:
        host.load(lua)
    heroes = heroes_for(tids, level, quality, roster)
    out = host.run(lua, host.stage(lua, group_id, heroes, seed=1), ults=ults)
    placed = out["rounds"][0]["Input"]["self"]["slotUnits"]
    return sum(u["unitKey"].get("player", {}).get("hid") in tids for u in placed)


def engine_evaluator(group_id, seeds, level=100, quality=4, runtime=None, roster=None, ults="auto"):
    """evaluate(team of hero tids) for search(): plays the team against `group_id` once per seed in the hosted
    engine, ultimates fired as `ults` says (host.run), and returns (wins, damage, -ms). evaluate.per_seed(team) plays
    the same battles one at a time, for search() to stop early; evaluate.battles counts the battles played. A battle
    the host cannot run makes the team score None (FAILED) and starts a fresh runtime."""
    from gamelab.sim import host

    def fresh():
        lua = host.new_runtime()
        host.load(lua)
        return lua

    make = runtime or fresh
    state = {"lua": make()}
    victory = dict(host._enums()[".enumx.BattleResult"])["BattleResult_Victory"]

    def per_seed(tids):
        heroes = heroes_for(tids, level, quality, roster)
        for seed in seeds:
            try:
                out = host.run(state["lua"], host.stage(state["lua"], group_id, heroes, seed=seed), ults=ults)
            except (RuntimeError, ValueError):  # the engine is left mid-battle (host caveat)
                state["lua"] = make()
                return
            evaluate.battles += 1
            yield (int(out["result"] == victory), out.get("damage") or 0,
                   sum(r.get("battleMs") or 0 for r in out["rounds"]))

    def evaluate(tids):
        battles = list(per_seed(tids))
        if len(battles) < len(seeds):
            return None
        return sum(b[0] for b in battles), sum(b[1] for b in battles), -sum(b[2] for b in battles)

    evaluate.per_seed, evaluate.seeds, evaluate.battles = per_seed, len(seeds), 0
    return evaluate
