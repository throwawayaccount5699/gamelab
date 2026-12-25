"""Split an account's heroes and artifacts over the five Dream Hunt fields (OPT-47 D, step 13b).

Why: the server ranks the whole battle, and heroes and artifacts are shared across the five teams, so the best team
per field is not separable. This module is the search over the split. It is pure: it knows nothing of the engine,
reads no file and no clock, and iterates only over tuples and lists in a fixed order, so the same input gives the
same output. The caller passes `score(field, team)`, which returns `(kills, cost, points, reach)` as means over the
seeds, or `None` when a seed failed.

Evidence for the rules it relies on:
- Heroes and nonzero artifacts are unique across the five teams: confirming the client's "used in another team" tip
  moves the hero or artifact out of the other team, nothing is shared (READ IN CODE: hu_game_module5 33540-33740
  `AnotherTeamHeroConfirmTip`, hu_game_common2 236152-236368 `InitSelectTids`, 236930-236982 `SetFairyId`). Artifact
  id 0 (none) may repeat (READ IN CODE: only `fairyID > 0` is read; ASSUMED for the preset path). The recorded
  battles hold distinct heroes and artifacts across teams in 12 of 12 (MEASURED).
- The server's record is the plain sum of the five round entries (MEASURED, 12 of 12 battles).

Two keys, both over the list of the five fields' scores:
- `rank_key` is the server's order on sums: (kills, -total time, points). ASSUMED: kills before time. The week-best
  is the record with less time and fewer points in 8 of 8 comparisons (MEASURED), which shows time
  ranks above points; the client's rank view shows kills and total time (READ IN CODE: hu_game_module8.lua
  127425-127475) but the sort is on the server, so kills over time is not confirmed.
- `reach_key` is `-sum(reach)`: the default climbing key. ASSUMED: a heuristic of this tool, not a game rule. Per
  battle `reach` is the time when killed, else the time plus the missing damage share of that time. It exists
  because `rank` is flat between kills: moving a hero from a field that overkills to one that is short raises time,
  and `rank` refuses it at every step toward a second kill.

Best of N (OPT-47). The server keeps the best of a day's attempts, and one attempt is one seed played on all five
fields (the record is the per-seed sum, MEASURED 12 of 12). When `score` returns one entry per seed, in the same seed
order on every field, `attempts` reads column s over the fields as attempt s, and `best_rank(n)` and `best_reach(n)`
rank a state by its median best-of-n attempt among the sampled ones (`best_of_index`; ASSUMED a fair estimator).
Taking each field's best seed would join five different attempts, so it is never done. `improve` treats a score as
opaque, so the per-(field, team) cache stays valid.

Teams are `(heroes tuple, squares tuple, artifact int)`. Squares hold one per hero, then one per subordinate unit in
hero order (`subs` is `{hero: number of subordinate units}`, missing means 0). Fields are indexed 0..n-1 in the
order of `free`, `teams` and the `field` argument of `score` and `allowed`.

shortcut: a swap gives the incoming hero's subordinates the lowest free squares, not the best ones; the `squares`
moves fix placement afterwards.
"""

from tools.lineup import local_moves

KINDS = ("swap", "bench", "artifact", "squares")


def rank_key(scores):
    """The server's order on the five fields' scores: (sum kills, -sum cost, sum points). ASSUMED (module docstring)."""
    return (sum(s[0] for s in scores), -sum(s[1] for s in scores), sum(s[2] for s in scores))


def reach_key(scores):
    """The default climbing key, `-sum(reach)`. ASSUMED: a heuristic of this tool, not a game rule."""
    return -sum(s[3] for s in scores)


def _columns(scores):
    """The attempts of `scores` (one sequence of per-seed entries per field) as one list of entries per seed."""
    if not scores:
        raise ValueError("no fields")
    n = len(scores[0])
    if n < 1:
        raise ValueError("a field with no entries")
    if any(len(f) != n for f in scores):
        raise ValueError("fields with different entry counts")
    return [[f[i] for f in scores] for i in range(n)]


def attempts(scores):
    """One `(rank_key, reach_key)` pair per seed: the key of that seed's entry taken from every field."""
    return [(rank_key(c), reach_key(c)) for c in _columns(scores)]


def best_of_index(s, n):
    """Place, from the top, of the median best-of-`n` result among `s` sampled attempts."""
    for name, v in (("s", s), ("n", n)):
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"{name} must be an integer, got {v!r}")
        if v < 1:
            raise ValueError(f"{name} must be at least 1, got {v}")
    return min(s - 1, int(s * (1 - 0.5 ** (1 / n))))


def ranked(scores):
    """The seed indexes, best attempt first by rank; equal ranks keep seed order."""
    ranks = [a[0] for a in attempts(scores)]
    return sorted(range(len(ranks)), key=lambda i: ranks[i], reverse=True)


def best_rank(n):
    """A key function of `scores`: the attempt rank at `best_of_index(S, n)` in `ranked` order."""
    best_of_index(1, n)

    def key(scores):
        a = attempts(scores)
        return a[ranked(scores)[best_of_index(len(a), n)]][0]
    return key


def best_reach(n):
    """A key function of `scores`: the reach key at `best_of_index(S, n)` of the reach keys sorted from the top."""
    best_of_index(1, n)

    def key(scores):
        r = sorted((x[1] for x in attempts(scores)), reverse=True)
        return r[best_of_index(len(r), n)]
    return key


def _units(team, subs):
    return len(team[0]) + sum(subs.get(h, 0) for h in team[0])


def check_start(teams, free, subs, allowed, max_heroes, bench, spare, min_heroes=None):
    """Raise ValueError, naming the first rule a start breaks. `max_heroes` and `min_heroes` are an int or one int per
    field (a `None` entry: no minimum), or None."""
    if len(teams) != len(free):
        raise ValueError(f"{len(teams)} teams for {len(free)} fields")
    on_bench = list(bench)
    seen = {}
    for i, (heroes, squares, artifact) in enumerate(teams):
        if not heroes:
            raise ValueError(f"field {i + 1}: no heroes")
        if max_heroes is not None:
            m = max_heroes[i] if isinstance(max_heroes, (list, tuple)) else max_heroes
            if len(heroes) > m:
                raise ValueError(f"field {i + 1}: {len(heroes)} heroes, at most {m}")
        if min_heroes is not None:
            m = min_heroes[i] if isinstance(min_heroes, (list, tuple)) else min_heroes
            if m is not None and len(heroes) < m:
                raise ValueError(f"field {i + 1}: {len(heroes)} heroes, at least {m}")
        for h in heroes:
            if h in seen:
                raise ValueError(f"hero {h} in field {seen[h] + 1} and field {i + 1}" if seen[h] != i
                                 else f"hero {h} twice in field {i + 1}")
            seen[h] = i
            if h in on_bench:
                raise ValueError(f"hero {h} in field {i + 1} and on the bench")
            if not allowed(i, h):
                raise ValueError(f"hero {h} not allowed on field {i + 1}")
        if len(squares) != _units(teams[i], subs):
            raise ValueError(f"field {i + 1}: {len(squares)} squares for {_units(teams[i], subs)} units")
        for k, sq in enumerate(squares):
            if sq in squares[:k]:
                raise ValueError(f"field {i + 1}: square {sq} used twice")
            if sq not in free[i]:
                raise ValueError(f"field {i + 1}: square {sq} is not free")
    if len(set(on_bench)) != len(on_bench):
        raise ValueError("a hero twice on the bench")
    art = {}
    for i, t in enumerate(teams):
        a = t[2]
        if a:
            if a in art:
                raise ValueError(f"artifact {a} in field {art[a] + 1} and field {i + 1}")
            art[a] = i
            if a in spare:
                raise ValueError(f"artifact {a} in field {i + 1} and spare")


def _replace_hero(team, pos, new, field_free, subs):
    """`team` with the hero at `pos` replaced by `new` on the same square; the outgoing hero's subordinate squares are
    freed and the incoming hero's take the lowest free squares. None when they do not fit."""
    heroes, squares, artifact = team
    n = len(heroes)
    blocks = []
    k = n
    for h in heroes:
        c = subs.get(h, 0)
        blocks.append(list(squares[k:k + c]))
        k += c
    blocks[pos] = []
    hs = list(squares[:n])
    used = set(hs)
    for b in blocks:
        used.update(b)
    need = subs.get(new, 0)
    got = [s for s in sorted(field_free) if s not in used][:need]
    if len(got) < need:
        return None
    blocks[pos] = got
    nh = list(heroes)
    nh[pos] = new
    return (tuple(nh), tuple(hs) + tuple(s for b in blocks for s in b), artifact)


def moves(teams, bench, spare, free, subs, allowed, kinds):
    """Yield `(text, teams, bench, spare, changed fields)` in the fixed order: swap, bench, artifact, squares (the
    ones named in `kinds`), each kind in loop order."""
    for kind in kinds:
        if kind not in KINDS:
            raise ValueError(f"unknown move kind {kind!r}")
    n = len(teams)
    if "swap" in kinds:
        for i in range(n):
            for j in range(i + 1, n):
                for a in range(len(teams[i][0])):
                    for b in range(len(teams[j][0])):
                        ha, hb = teams[i][0][a], teams[j][0][b]
                        if not (allowed(i, hb) and allowed(j, ha)):
                            continue
                        ti = _replace_hero(teams[i], a, hb, free[i], subs)
                        tj = _replace_hero(teams[j], b, ha, free[j], subs)
                        if ti is None or tj is None:
                            continue
                        nt = list(teams)
                        nt[i], nt[j] = ti, tj
                        yield (f"swap field {i + 1} {ha} <-> field {j + 1} {hb}", tuple(nt), bench, spare, (i, j))
    if "bench" in kinds:
        for i in range(n):
            for a in range(len(teams[i][0])):
                for k, hb in enumerate(bench):
                    if not allowed(i, hb):
                        continue
                    ti = _replace_hero(teams[i], a, hb, free[i], subs)
                    if ti is None:
                        continue
                    ha = teams[i][0][a]
                    nb = list(bench)
                    nb[k] = ha
                    nt = list(teams)
                    nt[i] = ti
                    yield (f"bench field {i + 1} {ha} -> {hb}", tuple(nt), tuple(nb), spare, (i,))
    if "artifact" in kinds:
        for i in range(n):
            for j in range(i + 1, n):
                if teams[i][2] != teams[j][2]:
                    nt = list(teams)
                    nt[i] = (teams[i][0], teams[i][1], teams[j][2])
                    nt[j] = (teams[j][0], teams[j][1], teams[i][2])
                    yield (f"artifact field {i + 1} {teams[i][2]} <-> field {j + 1} {teams[j][2]}", tuple(nt), bench, spare,
                           (i, j))
        for i in range(n):
            for k, s in enumerate(spare):
                old = teams[i][2]
                ns = list(spare)
                if old:
                    ns[k] = old
                else:
                    del ns[k]
                nt = list(teams)
                nt[i] = (teams[i][0], teams[i][1], s)
                yield (f"artifact field {i + 1} {old} -> {s}", tuple(nt), bench, tuple(ns), (i,))
    if "squares" in kinds:
        for i in range(n):
            for c in local_moves(teams[i][1], free[i]):
                nt = list(teams)
                nt[i] = (teams[i][0], tuple(c), teams[i][2])
                yield (f"squares field {i + 1} {teams[i][1]} -> {tuple(c)}", tuple(nt), bench, spare, (i,))


class _Interrupted(Exception):
    pass


def _next_misses(cands, cache, left, cost):
    """The (field, team) pairs a pass over `cands` scores while no move is accepted, in order: the ones not in `cache`,
    up to the first move whose misses do not fit in `left` battles (the budget rule of `improve`)."""
    pairs = {}
    for _, nt, _, _, changed in cands:
        miss = [(f, nt[f]) for f in changed if (f, nt[f]) not in cache and (f, nt[f]) not in pairs]
        if (len(pairs) + len(miss)) * cost > left:
            break
        pairs.update(dict.fromkeys(miss))
    return list(pairs)


def improve(start, bench, spare, free, subs, score, allowed, key, rank, budget, cost, kinds=KINDS, max_heroes=None,
            min_heroes=None, should_stop=None, order=None, ahead=None):
    """First-improvement climb from `start` (a tuple of teams).

    The start is scored first and is not counted in `budget`. The search takes the first move whose `key` is
    strictly greater, then restarts from the first kind. Scores are cached by (field, team); each cache miss costs
    `cost` battles. A move whose misses do not fit in what remains ends the search (`budget`); a full pass with no
    accepted move ends it (`local optimum`). A move with a `None` score is rejected and counted.

    Returns a dict: `final` and `best` (each `{teams, bench, spare, scores}`; `best` is the best by `rank` over every
    fully scored state, the earliest on ties), `accepted` (text, key and rank before and after), `battles` used
    after the start, `start_battles`, `failed` (rejected for a `None` score) and `stop`.

    `should_stop` (a callable, default None) is checked before each candidate move and after each score: when it
    returns true the search ends at once with stop `interrupted`, and a score taken while it was true is neither cached
    nor charged. A KeyboardInterrupt after the start ends the search the same way. Before the start is scored either one
    raises ValueError.

    `order` (default None, the fixed order above) is a callable `order(cands, cur_teams, cache)` that gets each
    pass's moves as a list (the tuples `moves` yields), the current teams and the score cache, and returns the same
    moves in the order to try; anything else (shorter, longer, a repeat, a foreign item) is a ValueError, and an
    exception in it propagates. The budget rule and `should_stop` apply to the returned order. `evaluated` lists
    `(field, team, score)` for each cache miss scored, in order, the start first (OPT-53).

    `ahead` (default None) is a hint and changes nothing in the result: before each pass (so after each accepted move
    too) it is called with the list of (field, team) pairs the pass will score if no move is accepted, in that order
    and cut at the budget (`_next_misses`), so that a caller can play them in parallel (`tools.score_pool`, ENV-12)."""
    start = tuple((tuple(h), tuple(s), a) for h, s, a in start)
    bench, spare = tuple(bench), tuple(spare)
    check_start(start, free, subs, allowed, max_heroes, bench, spare, min_heroes)
    cache = {}
    evaluated = []
    used = [0]

    def get(f, t):
        if (f, t) not in cache:
            s = score(f, t)
            if should_stop is not None and should_stop():
                raise _Interrupted
            cache[(f, t)] = s
            evaluated.append((f, t, s))
            used[0] += cost
        return cache[(f, t)]

    try:
        start_scores = [get(f, t) for f, t in enumerate(start)]
    except _Interrupted:
        raise ValueError("interrupted before the start was scored") from None
    for f, s in enumerate(start_scores):
        if s is None:
            raise ValueError(f"the start scores None on field {f + 1}")
    start_battles = used[0]
    used[0] = 0

    cur = (start, bench, spare, start_scores)
    best = cur
    accepted = []
    failed = 0
    stop = None
    try:
        while stop is None:
            progressed = False
            cands = moves(cur[0], cur[1], cur[2], free, subs, allowed, kinds)
            if order is not None:
                cands = list(cands)
                ordered = list(order(cands, cur[0], cache))
                left = {}
                for c in cands:
                    left[id(c)] = left.get(id(c), 0) + 1
                if len(ordered) != len(cands):
                    raise ValueError(f"order returned {len(ordered)} moves for {len(cands)}")
                for c in ordered:
                    if left.get(id(c), 0) < 1:
                        raise ValueError("order returned a move twice or one that was not given")
                    left[id(c)] -= 1
                cands = ordered
            if ahead is not None:
                cands = list(cands)
                ahead(_next_misses(cands, cache, budget - used[0], cost))
            for text, nt, nb, ns, changed in cands:
                if should_stop is not None and should_stop():
                    raise _Interrupted
                miss = [f for f in changed if (f, nt[f]) not in cache]
                if len(miss) * cost > budget - used[0]:
                    stop = "budget"
                    break
                ok = True
                for f in changed:
                    if get(f, nt[f]) is None:
                        ok = False
                        break
                if not ok:
                    failed += 1
                    continue
                sc = [cache[(f, t)] for f, t in enumerate(nt)]
                if rank(sc) > rank(best[3]):
                    best = (nt, nb, ns, sc)
                if key(sc) > key(cur[3]):
                    accepted.append({"move": text, "key": [key(cur[3]), key(sc)], "rank": [rank(cur[3]), rank(sc)]})
                    cur = (nt, nb, ns, sc)
                    progressed = True
                    break
            if stop is None and not progressed:
                stop = "local optimum"
    except (_Interrupted, KeyboardInterrupt):
        stop = "interrupted"

    def state(x):
        return {"teams": x[0], "bench": x[1], "spare": x[2], "scores": x[3]}

    return {"final": state(cur), "best": state(best), "accepted": accepted, "battles": used[0],
            "start_battles": start_battles, "failed": failed, "stop": stop, "evaluated": evaluated}
