"""How many battles an order of teams needs to find the best team of a stage (OPT-80). Pure: rows in, counts out.

Why: a complete search plays every team of a pool. An order that puts the best team early lets a search stop early,
and a stored complete search says exactly how early, with no new battle. A learned order counts only beside the simple
one of this module, on the same searches.

A search is a dict with `line`, `stage`, `run`, and one list per result, aligned to the teams in team-key order:
`win` (0 or 1), `secs` and `damage`; and its `season`, for a line of the same name
in another season is another line. A team ranks by today's rule (`gamelab.sim.search_key`): win, less time, more damage.
`shortcut:` the store holds whole seconds, not the engine's milliseconds, so a tie on time goes to damage.

Levels: Q0 any winner; Q1 a winner within 10% or 3 s of the fastest; Q2 a winner with the fastest time; Q3 the best team.

The simple order of a search uses the searches of the same line on an earlier stage, in (stage, run) order: wins in the
last three, then their mean `value`, then wins on the previous 50 stages. `won most` leaves out the middle key. A search
with fewer than three such searches, or without a winner, is no target. Ties go to the team key.

The speed order is the mean, over the searches on the previous 50 stages, of `speed`: 1 for the fastest winner of a search,
less for a slower one, 0 for a loss.
"""
import collections
import math

LEVELS = ("Q0", "Q1", "Q2", "Q3")
BUDGETS = (20, 50, 100, 200, 400)
NEAR, WINDOW = 3, 50
BATTLE_SECS = 90
ORDERS = ("speed", "simple")  # the orders that need no training


def key(win, secs, damage):
    """Larger is better."""
    return (win, -secs if win else 0, damage)


def value(win, secs):
    """0 for a loss, 1 for a win at the time limit, 2 for an instant win."""
    return 2 - secs / BATTLE_SECS if win else 0.0


def levels(s):
    """`{level: set of team indices}` of a search, or None when no team wins."""
    won = [i for i, w in enumerate(s["win"]) if w]
    if not won:
        return None
    fast = min(s["secs"][i] for i in won)
    keys = {i: key(1, s["secs"][i], s["damage"][i]) for i in won}
    best = max(keys.values())
    return {"Q0": set(won),
            "Q1": {i for i in won if s["secs"][i] <= max(fast * 1.1, fast + 3)},
            "Q2": {i for i in won if s["secs"][i] == fast},
            "Q3": {i for i in won if keys[i] == best}}


def order(*scores):
    """Team indices, best first: by the first list of scores, then the next; ties go to the team key (the index)."""
    return sorted(range(len(scores[0])), key=lambda i: tuple(-s[i] for s in scores))


def battles(ordered, good):
    """Battles played up to the first team of the set `good`."""
    return next(n for n, i in enumerate(ordered, 1) if i in good)


def history(searches, missing=0):
    """Per search `(near, window)`: the indices of the last three searches on an earlier stage of its line in its
    season, and of every search on the previous 50 stages. Never the stage itself nor a later one, and never a stage that is
    only `asked` for and has no results. `missing`: without the newest so many of the earlier stages, as an old file of scores is."""
    lines = collections.defaultdict(list)
    for i in sorted(range(len(searches)), key=lambda i: (searches[i]["stage"], searches[i]["run"])):
        lines[searches[i].get("season"), searches[i]["line"]].append(i)
    out = [None] * len(searches)
    for idx in lines.values():
        for i in idx:
            before = [j for j in idx if searches[j]["stage"] < searches[i]["stage"] and not searches[j].get("asked")]
            stages = sorted({searches[j]["stage"] for j in before})
            stages = set(stages[:len(stages) - missing][-WINDOW:]) if missing < len(stages) else ()
            window = [j for j in before if searches[j]["stage"] in stages]
            out[i] = (window[-NEAR:], window)
    return out


def targets(searches, hist):
    return [i for i, s in enumerate(searches) if len(hist[i][0]) == NEAR and any(s["win"])]


def _sum(searches, idx, get):
    return [sum(c) for c in zip(*(get(searches[j]) for j in idx))]


def simple_orders(searches, near, window):
    """`(the simple order, won most)` from the history of one search."""
    wins = _sum(searches, near, lambda s: s["win"])
    mean = [round(v / len(near), 9) for v in
            _sum(searches, near, lambda s: [value(w, t) for w, t in zip(s["win"], s["secs"])])]
    long = _sum(searches, window, lambda s: s["win"])
    return order(wins, mean, long), order(wins, long)


def count(places):
    """`{level: [searches found within each budget]}` from one `{level: battles}` per search."""
    return {q: [sum(p[q] <= b for p in places) for b in BUDGETS] for q in LEVELS}


def speed(s):
    """Per team of a search: 1 for its fastest winner, 1/e for one 8 s slower, 0 for a loss."""
    fast = min((t for w, t in zip(s["win"], s["secs"]) if w), default=0)
    return [math.exp(-(t - fast) / 8) if w else 0.0 for w, t in zip(s["win"], s["secs"])]


def speed_order(searches, window):
    return order([round(v / len(window), 9) for v in _sum(searches, window, speed)])


def stage_order(name, past, stage):
    """The teams of `stage` by the order `name` (`ORDERS`), from the searches `past` of its line; only those on earlier
    stages count. None with fewer than three of them."""
    before = sorted((s for s in past if s["stage"] < stage), key=lambda s: (s["stage"], s["run"]))
    if len(before) < NEAR:
        return None
    near, window = history([*before, dict(before[0], stage=stage, run="")])[-1]
    if name == "simple":
        return simple_orders(before, near, window)[0]
    return speed_order(before, window)
