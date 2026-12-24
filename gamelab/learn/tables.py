"""Stored damage tables for the move-order back-test (OPT-53 step 7). Pure: rows in, tables out, no file and no engine.

Why: a boss search that scored every team of its pool left a full table of team to damage in the history store. That
table is a free test bed for a climb: a lookup is a dictionary read, so a climb from 30 starts costs milliseconds and
the count of lookups to the best team is exact.

A table is a dict `{team: damage}`, a team being the ascending tuple of its hero ids. It is complete when it holds
every k-subset of the heroes it names. The most-played seed of a search is the one with the most teams (ties go to
the seed that sorts first by `repr`, so the pick never depends on row order).
"""
import math
from itertools import combinations

STARTS = 30  # teams a back-test climbs from, at equal strides through the sorted teams


def pick_seed(rows):
    """`rows` are `(seed, team, damage)`. Returns `{team: damage}` of the seed with most teams; a team seen twice in
    that seed keeps the larger damage (so the result does not depend on row order). `{}` for no rows."""
    by_seed = {}
    for seed, team, damage in rows:
        t = by_seed.setdefault(seed, {})
        team = tuple(sorted(team))
        if team not in t or damage > t[team]:
            t[team] = damage
    if not by_seed:
        return {}
    seed = sorted(by_seed, key=lambda s: (-len(by_seed[s]), repr(s)))[0]
    return by_seed[seed]


def is_complete(table, k=5):
    """True when `table` holds every k-subset of its heroes, and no team of another size."""
    if not table:
        return False
    heroes = sorted({h for t in table for h in t})
    return all(len(t) == k for t in table) and len(table) == math.comb(len(heroes), k)


def bench_order(table, pool=None):
    """The heroes of `table` in the order a climb benches them: the run's own `pool` option (a list of ids) first,
    in its order, then any other hero of the table ascending; with no pool, ascending ids."""
    heroes = sorted({h for t in table for h in t})
    order = [h for h in (pool or []) if h in heroes]
    order = list(dict.fromkeys(order))
    return order + [h for h in heroes if h not in order]


def starts(table, n=STARTS):
    """`n` teams at equal strides through the sorted teams (`teams[i * (len // n)]`); None when there are fewer
    than `n` teams."""
    teams = sorted(table)
    if len(teams) < n:
        return None
    step = len(teams) // n
    return [teams[i * step] for i in range(n)]


def teams_of(heroes, k=5):
    return list(combinations(sorted(heroes), k))
