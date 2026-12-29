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

`improve` is one climb by single moves from one start; `recombine` joins teams scored in any run with no battle; `converge`
goes round both until neither helps (OPT-64).

shortcut: a swap gives the incoming hero's subordinates the lowest free squares, not the best ones; the `squares`
moves fix placement afterwards.
"""

import bisect
import math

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


def mean_reach(entries):
    """The mean `reach` of a score's per-seed entries: the number a split's fields add up, lower is better."""
    return math.fsum(e[3] for e in entries) / len(entries)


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


ROUND = 20000   # nodes of the first round of `recombine`
PRICED = 200    # rows of a field that `_prices` takes at a time


def _priced(rows, price):
    """The lowest (value + the prices of its units, index) of `rows`."""
    return min((r[0] + sum([price[u] for u in r[4]]), i) for i, r in enumerate(rows))


def _prices(fields, n, worst):
    """A price of 0 or more for each of the `n` units (heroes and artifacts), for `_cut`, which is right for any prices and
    cuts more the better they are: units that several fields want grow dearer, step by step (a subgradient climb of the
    Lagrangian bound). It works on the best rows of each field, and adds those that all prices so far make the best."""
    best, price = (-math.inf, [0.0] * n), [0.0] * n
    some = [rows[:PRICED] for rows in fields]
    for _ in range(4):
        scale, still, high = 1.0, 0, (-math.inf, price)
        for _ in range(120):
            low = [_priced(rows, price) for rows in some]
            bound = math.fsum([w for w, _ in low]) - math.fsum(price)
            if bound > high[0]:
                high, still = (bound, price), 0
            else:
                still += 1
                if still % 8 == 0:
                    scale /= 2
            more = [-1] * n   # by how much each unit is wanted more than once; a free one that is not wanted stays free
            for rows, (_, i) in zip(some, low):
                for u in rows[i][4]:
                    more[u] += 1
            more = [m if m > 0 or p > 0 else 0 for m, p in zip(more, price)]
            if not any(more):
                break
            step = scale * max(worst - bound, 1.0) / sum(m * m for m in more)
            price = [max(0.0, p + step * m) for p, m in zip(price, more)]
        price, grown, bound = high[1], [], -math.fsum(high[1])
        for rows, had in zip(fields, some):
            order = sorted((r[0] + sum([price[u] for u in r[4]]), i) for i, r in enumerate(rows))
            bound += order[0][0]
            seen = {r[1] for r in had}
            grown.append(had + [rows[i] for _, i in order[:PRICED] if rows[i][1] not in seen])
        some = grown
        if bound > best[0]:
            best = bound, price
    return best[1]


def _cut(fields, n, worst):
    """(`fields` of `recombine` without rows that are in no selection of value `worst` or better, in the same order and each
    with its priced value as the last item; the sum P of all prices).

    Why no such selection loses a row: let every unit have a price p >= 0. A selection uses each unit at most once, so the
    prices of its units sum to at most P, the sum of all prices, and its value is at least the sum over its rows of (value +
    prices of the row's units) - P. Of each other field that term is at least the lowest of the field. So a row r of field f
    is only in selections of value at least (value + prices of r) + the lowest of every other field - P. When that is above
    `worst`, r can go. This holds for any prices, so a poor `_prices` makes the cut small and never wrong. The search uses the
    same bound on its way: for the rows chosen so far and, of each field left, the lowest of the rows that still fit."""
    price = _prices(fields, n, worst)
    paid, fields = math.fsum(price), [[(*r[:5], r[0] + sum([price[u] for u in r[4]])) for r in rows] for rows in fields]
    low = [min(r[5] for r in rows) for rows in fields]
    rest = math.fsum(low) - paid
    return [[r for r in rows if r[5] - lowest + rest <= worst + 1e-6] for rows, lowest in zip(fields, low)], paid


def recombine(cands, value, top=1, max_nodes=2000000, skip=None):
    """The best splits over teams that are scored already, without a battle (OPT-64): a split's score is a sum over fields
    of a number of one field and one team (module docstring), so this is an exact selection of one team per field with no
    hero and no nonzero artifact twice.

    `cands` is one list of (team, score) per field; a `None` score is skipped. `value(score)` is a number, lower is better.
    Of the teams of a field with the same heroes and artifact only the best squares are kept. A selection for which
    `skip(teams)` is true is passed over. Returns a dict: `best`, the
    `top` best selections, best first (each `{teams, scores, value}`; at equal value the earlier team in (value, team) order,
    field by field), `proven` (False when `max_nodes` ended the search), `nodes`, `field_best` (each field's best value)
    and `bound`, their sum. ValueError: a hero twice in a team, a field without a scored team.

    The search runs in rounds of more and more nodes. A round that does not end gives the value that the `top` best have at
    most, `_cut` takes out the teams that cannot reach it, and the next round begins anew on the rest (OPT-64: the
    libraries of one week had grown until one long search did not end)."""
    if top < 1:
        raise ValueError(f"top must be at least 1, got {top}")
    bits, fields = {}, []
    for f, rows in enumerate(cands):
        kept = {}
        for (heroes, squares, artifact), score in rows:
            team = (tuple(heroes), tuple(squares), artifact)
            same = frozenset(team[0])
            if len(same) < len(team[0]):
                raise ValueError(f"field {f + 1}: a hero twice in the team {list(team[0])}")
            if score is None:
                continue
            row = (value(score), team, score)
            if (same, artifact) not in kept or row[:2] < kept[same, artifact][:2]:
                kept[same, artifact] = row
        if not kept:
            raise ValueError(f"field {f + 1}: no team with a score")
        rows = []
        for row in sorted(kept.values(), key=lambda r: r[:2]):
            units = [bits.setdefault(x, len(bits)) for x in
                     [("hero", h) for h in row[1][0]] + [("artifact", a) for a in row[1][2:] if a]]
            rows.append((*row, sum(1 << u for u in units), units, row[0]))
        fields.append(rows)
    low = [rows[0][0] for rows in fields]
    best, nodes, proven, stop, paid, worst = [], 0, True, 0, 0.0, math.inf

    def go(chosen, fields):
        """Branch on the first of `fields`, the rows that still fit the `chosen` ones, best team first: selections come in
        tie order, so an equal one never displaces."""
        nonlocal nodes, proven
        if not fields:
            if skip is not None and skip(tuple(r[1] for r in chosen)):
                return
            total = math.fsum(r[0] for r in chosen)
            at = next((i for i, b in enumerate(best) if total < b["value"]), len(best))
            best.insert(at, {"teams": tuple(r[1] for r in chosen), "scores": [r[2] for r in chosen], "value": total})
            del best[top:]
            return
        rest = [rows[0][0] for rows in fields[1:]]
        for row in fields[0]:
            full = len(best) == top
            low = math.fsum([*(r[0] for r in chosen), row[0], *rest])
            if full and low >= best[-1]["value"] or low > worst + 1e-6:
                return
            if nodes >= stop:
                proven = False
                return
            nodes += 1
            left = []   # of each later field, without the rows that alone would lift the sum to the worst kept one
            for rows, first in zip(fields[1:], rest):
                if full:
                    rows = rows[:bisect.bisect_right(rows, first + best[-1]["value"] - low + 1e-6, key=lambda r: r[0])]
                rows = [r for r in rows if not r[3] & row[3]]
                if not rows:
                    break
                left.append(rows)
            else:
                if paid and math.fsum([*(r[5] for r in chosen), row[5], *(min([r[5] for r in rows]) for rows in left)]) - paid \
                        > (min(worst, best[-1]["value"]) if len(best) == top else worst) + 1e-6:
                    continue
                go([*chosen, row], left)
            if not proven:
                return
    size, found = ROUND, []
    while True:
        stop = max_nodes if max_nodes - nodes < 5 * size else nodes + size   # the last round is the longest
        best, proven = [], True
        go([], fields)
        if proven:
            break
        found = min(found, best, key=lambda b: (-len(b), [x["value"] for x in b]))
        if stop == max_nodes:
            best = found
            break
        if len(found) == top:
            worst = found[-1]["value"]
            fields, paid = _cut(fields, len(bits), worst)
        size *= 4
    return {"best": best, "proven": proven, "nodes": nodes, "field_best": low, "bound": math.fsum(low)}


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
            min_heroes=None, should_stop=None, order=None, ahead=None, cache=None):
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
    and cut at the budget (`_next_misses`), so that a caller can play them in parallel (`tools.score_pool`, ENV-12).

    `cache` (default None, an empty one) is the caller's {(field, team): score}: a team in it costs nothing, the start
    included, and each miss is stored in it; `evaluated` lists this call's misses only."""
    start = tuple((tuple(h), tuple(s), a) for h, s, a in start)
    bench, spare = tuple(bench), tuple(spare)
    check_start(start, free, subs, allowed, max_heroes, bench, spare, min_heroes)
    cache = {} if cache is None else cache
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


class _Spent(Exception):
    pass


class _OneField:
    """The part of a (field, team) cache that belongs to field `f`, for a climb of that field alone (there field 0)."""
    def __init__(self, cache, f):
        self.cache, self.f = cache, f

    def __contains__(self, pair):
        return (self.f, pair[1]) in self.cache

    def __getitem__(self, pair):
        return self.cache[self.f, pair[1]]

    def __setitem__(self, pair, s):
        self.cache[self.f, pair[1]] = s


def _same(a, b):
    """Whether two teams hold the same heroes and artifact: the squares are left to the climb."""
    return a[2] == b[2] and set(a[0]) == set(b[0])


def converge(starts, usable, artifacts, free, subs, score, allowed, key, rank, budget, cost, kinds=KINDS, max_heroes=None,
             min_heroes=None, should_stop=None, ahead=None, patience=3, field_budget=None, value=mean_reach, cache=None,
             stale=None):
    """Climb from several starts until nothing helps: no single move, no recombination of the teams scored, and no
    `patience` restarts in a row. `usable` (heroes) and `artifacts` are all a climb may field, in a fixed order; what a split
    does not hold is its bench and spare. The other arguments are `improve`'s; all climbs share one cache.

    0. Every start is scored, as in `improve` outside the budget. A team that scores None is dropped (`failed_starts`).
    1. Field phase: the team of each field and start climbs alone against everything usable, with at most `field_budget`
       battles each (default: an equal share of half the budget), so each field gets a good team conflicts ignored.
    2. The best recombination by `value` climbs with every move kind to a local optimum. While the recombination of what is
       scored by then has a lower value and was not climbed from yet, that one climbs.
    3. Restart from the best recombination that has other heroes or another artifact in two or more fields than every
       optimum so far and was not climbed from. A restart whose optimum does not raise `key` counts against `patience`.
    One field (Dream Realm, Primal Lord): the starts climb in order, until `patience` in a row bring nothing.

    `cache` {(field, team): score} holds scores that count as this run's; it is copied. `stale` holds scores of an older
    account state: such a team is a candidate of a recombination only, and each stale team of a selection is scored anew
    before the selection is used (`freshened`, and `freshened_changed` of them scored otherwise). Teams of either that break
    a rule of this run are left out (`unusable`).

    Returns `improve`'s dict and `start`, the first start that scored on every field, else the first recombination
    (`final` is the best optimum by `key`, `best` the best state by `rank`, `accepted` has the moves
    of the climbs of whole splits, `recombine: fields a, b` and `restart k`), `restarts`, `idle` (the last ones in a row
    that brought nothing), `optima`, `field_best` and
    `bound` (the best values of the teams scored, conflicts ignored, and their sum), `proven` (False when a recombination hit
    its node cap) and the counts. `stop`: `converged`, `budget` or `interrupted`. ValueError as `improve`, and for a field
    without a scored team."""
    starts = list(dict.fromkeys(tuple((tuple(h), tuple(s), a) for h, s, a in start) for start in starts))
    usable, artifacts, n = tuple(dict.fromkeys(usable)), tuple(dict.fromkeys(a for a in artifacts if a)), len(free)
    if not starts:
        raise ValueError("no start")

    def of(limit, f):
        return [limit[f] if isinstance(limit, (list, tuple)) else limit] if limit is not None else None

    def rest(teams):
        held, arts = {h for t in teams for h in t[0]}, {t[2] for t in teams}
        return tuple(h for h in usable if h not in held), tuple(a for a in artifacts if a not in arts)

    def owned(team):
        for h in team[0]:
            if h not in usable:
                raise ValueError(f"hero {h} is not usable")
        if team[2] and team[2] not in artifacts:
            raise ValueError(f"artifact {team[2]} is not usable")

    def fits(f, team):
        try:
            owned(team)
            check_start((team,), (free[f],), subs, lambda _, h: allowed(f, h), of(max_heroes, f), (), (), of(min_heroes, f))
        except ValueError:
            return False
        return True
    for start in starts:
        check_start(start, free, subs, allowed, max_heroes, (), (), min_heroes)
        for team in start:
            owned(team)
    given = [cache or {}, stale or {}]
    cache, stale = ({k: s for k, s in part.items() if fits(*k)} for part in given)
    n_unusable = sum(map(len, given)) - len(cache) - len(stale)
    stale = {k: s for k, s in stale.items() if k not in cache and s is not None}
    library = bool(cache or stale)
    count = {"failed": 0, "failed_starts": 0, "unusable": n_unusable, "freshened": 0, "freshened_changed": 0, "restarts": 0,
             "idle": 0}
    used, evaluated, accepted, optima, begun, proven = 0, [], [], [], [], True
    best = final = None

    def stopping():
        return should_stop is not None and should_stop()

    def play(f, team):
        s = score(f, team)
        if (f, team) in stale and not stopping():
            count["freshened"] += 1
            count["freshened_changed"] += s != stale.pop((f, team))
        return s

    def get(f, team):
        nonlocal used
        if (f, team) not in cache:
            s = play(f, team)
            if stopping():
                raise _Interrupted
            cache[f, team] = s
            evaluated.append((f, team, s))
            used += cost
        return cache[f, team]

    def note(teams):
        """Keep the split when it is the best by `rank` so far."""
        nonlocal best
        scores = [cache[f, t] for f, t in enumerate(teams)]
        if best is None or rank(scores) > rank(best[1]):
            best = (teams, scores)
        return scores

    def select(skip=None, old=True):
        """The best recombination, all of it scored in this run, or None; `old`: with the stale teams as candidates."""
        nonlocal proven
        while True:
            cands = [[] for _ in free]
            for part in (cache, stale if old else {}):
                for (f, team), s in part.items():
                    cands[f].append((team, s))
            got = recombine(cands, value, skip=skip)
            proven = proven and got["proven"]
            if not got["best"]:
                return None
            teams = got["best"][0]["teams"]
            todo = [(f, t) for f, t in enumerate(teams) if (f, t) in stale and (f, t) not in cache]
            if not todo:
                note(teams)
                return teams
            if ahead is not None:
                ahead(todo[:max(0, budget - used) // cost])
            for f, t in todo:
                if used + cost > budget:
                    raise _Spent
                count["failed"] += get(f, t) is None

    def climb(teams, limit, f=None):
        """`improve` from `teams` with at most `limit` battles, of field `f` alone when given."""
        nonlocal used
        res = improve(teams, *rest(teams), free if f is None else (free[f],), subs,
                      play if f is None else lambda _, t: play(f, t), allowed if f is None else lambda _, h: allowed(f, h),
                      key, rank, max(0, min(limit, budget - used)), cost, kinds,
                      max_heroes if f is None else of(max_heroes, f), min_heroes if f is None else of(min_heroes, f),
                      should_stop, ahead=ahead if f is None or ahead is None else lambda p: ahead([(f, t) for _, t in p]),
                      cache=cache if f is None else _OneField(cache, f))
        used += res["battles"]
        evaluated.extend((i if f is None else f, t, s) for i, t, s in res["evaluated"])
        count["failed"] += res["failed"]
        if n == 1 or f is None:
            accepted.extend(res["accepted"])
            for x in ("best", "final"):
                note(res[x]["teams"])
        if res["stop"] == "interrupted":
            raise _Interrupted
        return res

    def optimum(teams):
        """Climb a whole split to its local optimum; whether that one raises the best `key` (it is `final` then)."""
        nonlocal final
        begun.append(teams)
        res = climb(teams, budget if n > 1 or field_budget is None else field_budget)
        better = final is None or key(res["final"]["scores"]) > key(final[1])
        if better:
            final = (res["final"]["teams"], res["final"]["scores"])
        if res["stop"] == "budget":
            raise _Spent
        optima.append({"teams": res["final"]["teams"], "key": key(res["final"]["scores"]),
                       "value": math.fsum(map(value, res["final"]["scores"]))})
        return better

    def step(text, a, b):
        x, y = ([cache[f, t] for f, t in enumerate(teams)] for teams in (a, b))
        accepted.append({"move": text, "key": [key(x), key(y)], "rank": [rank(x), rank(y)]})

    def settle(teams):
        """Climb, recombine and climb again until the recombination brings nothing; whether an optimum raised `key`."""
        better = optimum(teams)
        while True:
            at, new = optima[-1], select()
            if (new is None or math.fsum(value(cache[f, t]) for f, t in enumerate(new)) >= at["value"]
                    or any(all(map(_same, new, b)) for b in begun)):
                return better
            step("recombine: fields " + ", ".join(str(f + 1) for f in range(n) if new[f] != at["teams"][f]), at["teams"], new)
            better = optimum(new) or better

    def seen_before(teams):
        return (any(all(map(_same, teams, b)) for b in begun)
                or any(sum(not _same(*p) for p in zip(teams, o["teams"])) < 2 for o in optima))

    if ahead is not None:
        ahead([p for p in dict.fromkeys((f, t) for start in starts for f, t in enumerate(start)) if p not in cache])
    try:
        for f, team in dict.fromkeys((f, t) for start in starts for f, t in enumerate(start)):
            count["failed_starts"] += get(f, team) is None
    except _Interrupted:
        raise ValueError("interrupted before the start was scored") from None
    start_battles, used = used, 0
    whole = [s for s in starts if all(cache[f, t] is not None for f, t in enumerate(s))]
    for start in whole:
        note(start)
    begin = whole[0] if whole else select(old=False)   # ValueError for a field without a scored team
    if begin is None:
        raise ValueError("no split of the teams of the starts that scored")
    stop = "converged"
    try:
        if n == 1:
            cut = False
            for i, teams in enumerate(dict.fromkeys(([select()] if library else []) + whole)):
                if i and count["idle"] >= patience:
                    break
                if i:
                    count["restarts"] += 1
                    step(f"restart {i}", final[0], teams)
                try:
                    count["idle"] = 0 if optimum(teams) else count["idle"] + 1
                except _Spent:
                    if field_budget is None or budget - used < field_budget:
                        raise
                    cut = True
                    count["idle"] += 1
            stop = "budget" if cut else stop
        else:
            jobs = [(f, t) for f in range(n) for t in dict.fromkeys(s[f] for s in starts) if cache[f, t] is not None]
            share = budget // 2 // len(jobs) if field_budget is None else field_budget
            for f, team in jobs:
                climb((team,), share, f)
            teams = select()
            if teams != begin:
                step("recombine: fields " + ", ".join(str(f + 1) for f in range(n) if teams[f] != begin[f]), begin, teams)
            settle(teams)
            while count["idle"] < patience:
                teams = select(seen_before)
                if teams is None:
                    break
                count["restarts"] += 1
                step(f"restart {count['restarts']}", final[0], teams)
                count["idle"] = 0 if settle(teams) else count["idle"] + 1
    except _Spent:
        stop = "budget"
    except (_Interrupted, KeyboardInterrupt):
        stop = "interrupted"
    select(old=False)   # what a stopped climb scored last may join too
    if final is None:
        final = best
    fresh = [[value(s) for (g, _), s in cache.items() if g == f and s is not None] for f in range(n)]
    low = [min(v) for v in fresh]

    def state(x):
        bench, spare = rest(x[0])
        return {"teams": x[0], "bench": bench, "spare": spare, "scores": x[1]}
    return {"start": state((begin, [cache[f, t] for f, t in enumerate(begin)])), "final": state(final), "best": state(best),
            "accepted": accepted, "battles": used, "start_battles": start_battles, "stop": stop,
            "evaluated": evaluated, "optima": optima, "field_best": low, "bound": math.fsum(low),
            "proven": proven, "teams_scored": sum(map(len, fresh)), **count}
