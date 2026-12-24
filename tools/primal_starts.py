"""The pure parts of the Primal Lord search (OPT-59 step B2): the stored shared lineups as starts, the pet of a
shared lineup, the replacement that keeps it, the pet squares, and the expected best of a day's tries.

Why a module of its own: `tools.primal` (the mode's adapter) starts the hosted engine; nothing here does. No engine, no
Lua, no clock: every function is a function of its arguments, and `share_entries` only reads the history store.

Why these parts:

- **The starts are the top players' own teams.** The mode's shared lineups are `share_lineups` rows of type 3 for the
  boss's battle group (`tools.records`, harvested from the captures' `topX` replies). `modes.hunt_share_entries` returns
  one list only, the newest sighting; the same group's entries are spread over several lists, so `share_entries` returns
  every distinct one (`entry_sha`). MEASURED (a store, read-only): 8 distinct entries of one group, 8 of 8
  hold one team, 7 of 8 list a `pet` unit and 6 of those 7 a unit of the pet.
- **The pet follows the team's camps** (`lineup.team_pets`, READ IN CODE tools/lineup.py: the camp with most heroes).
  `modes.hunt_share_spec` replaces a hero the account lacks by its strongest free hero, which can change the camp
  count and so the pet. `keep_pet` tries the
  other free heroes on the replaced positions and takes the first that brings the entry's pet back. The fill stays a
  heuristic of this tool (ASSUMED, as `hunt_share_spec` says of its own).
- **The pet stands on reserved squares.** A team of the climb holds the squares of its heroes and their second units
  only; the pet and its unit stand on two squares the scorer writes into the template's `pet_start` (`lineup.split_slots`,
  READ IN CODE). `reserve_pets` picks them, `pet_candidates` lists what a pet pass tries afterwards.
  `shortcut:` two squares are reserved even for a team with no pet or a one-unit pet.
- **The game ranks the best single battle**, and the seed spread is wide when a team's time of death varies, so a
  result carries `expected_best`: the mean of the best of k tries drawn from the seeds played (k = 3, a day's free
  attempts). `shortcut:` draws with replacement from the played seeds, an estimate that never exceeds the best seed.

Unit rows are `tools.records.formation_units`' (READ IN CODE): `[kind, id, square, superior]`, kind hero|sub|pet|other;
a hero's second unit is a `sub` with its hero as superior, a pet's own unit a `sub` with superior None. An entry's
`units` is the stored JSON `[[teamID, [unit row, ...]], ...]`, its `artifacts` one artifact id or 0 per team.
"""
import json
import math
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import history  # noqa: E402

SHARE_TYPE = 3  # the share_lineup type of the mode's lists (MEASURED: the `topX` requests of 3 capture folders, OPT-59 B0)
HARVEST = "python -m tools.records harvest CAPTURE_STREAMS_DIR"
PET_NOT_KEPT = "pet not kept"


def share_entries(path, group):
    """(entries, skipped): every distinct entry (`entry_sha`) of type 3 for battle group `group` in the history store
    `path` (default `<history>/battles.db` of the main work folder, `history.history_dir(cli=True)`), read-only, as
    {"sha": first 8 hex digits, "damage", "ts", "units", "artifacts", "seen": its sightings}, the highest damage first,
    then by `entry_sha`. An entry that does not hold exactly one team is left out and counted in `skipped`. ValueError,
    each naming its cause and the harvest that fills the store, for no store, no share tables and no entry of the group.
    No uid and no record id is read."""
    db = Path(path) if path else history.history_dir(cli=True) / "battles.db"
    why = f"no shared lineup of type {SHARE_TYPE} for group {group}"
    if not db.is_file():
        raise ValueError(f"{why}: no history store at {db.name} ({HARVEST} makes it)")
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        rows = con.execute(
            "SELECT l.entry_sha, l.damage, l.ts, l.units, l.artifacts, "
            "(SELECT COUNT(*) FROM share_sightings s WHERE s.entry_sha = l.entry_sha) "
            "FROM share_lineups l WHERE l.type=? AND l.grp=? ORDER BY l.entry_sha, l.id", (SHARE_TYPE, group)).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            raise ValueError(f"{why}: the history store has no share tables ({HARVEST} adds them)") from None
        raise
    finally:
        con.close()
    if not rows:
        raise ValueError(f"{why}: the history store holds none ({HARVEST} of a capture that opened the mode's shared "
                         f"lineups stores them)")
    found, skipped, seen = [], 0, set()
    for sha, damage, ts, units, artifacts, sightings in rows:
        if sha in seen:  # the same entry stored under a second request id
            continue
        seen.add(sha)
        units = json.loads(units)
        if len(units) != 1:
            skipped += 1
            continue
        found.append((-(damage or 0), sha, {"sha": sha[:8], "damage": damage, "ts": ts, "units": units,
                                            "artifacts": json.loads(artifacts), "seen": sightings}))
    found.sort(key=lambda r: r[:2])
    return [r[2] for r in found], skipped


def _team(units):
    """The unit rows of the one team of an entry's `units`; ValueError for any other team count."""
    if len(units) != 1:
        raise ValueError(f"share entry: {len(units)} teams, the mode plays one")
    return units[0][1]


def entry_pets(units):
    """(pet tid or None, [the pet's square, its unit's square or None]) of an entry's `units`: the first unit of kind
    `pet`, and the first `sub` whose superior is None (a hero's second unit names its hero). (None, []) with no pet."""
    team = _team(units)
    pet = next((u for u in team if u[0] == "pet"), None)
    if pet is None:
        return None, []
    sub = next((u for u in team if u[0] == "sub" and u[3] is None), None)
    return pet[1], [pet[2], sub[2] if sub else None]


def entry_for_mapping(entry):
    """The entry as `modes.hunt_share_spec` takes it: {"units": [[1, rows]], "artifacts": [...]}, team id 1 whatever
    the stored one, with the heroes and the heroes' second units only. The pet and its unit are dropped here, so the
    mapping writes no note about them (`entry_pets` reads them). A copy: `entry` is not changed."""
    rows = [list(u) for u in _team(entry["units"]) if u[0] == "hero" or (u[0] == "sub" and u[3] is not None)]
    return {"units": [[1, rows]], "artifacts": list(entry["artifacts"])}


def keep_pet(heroes, replaced, candidates, pets_of, want):
    """(heroes, note): the mapped team `heroes` with at most one replacement changed so that its camp pet is `want`,
    the entry's pet tid. `replaced` are the positions in `heroes` that hold a replacement, `candidates` the free heroes,
    strongest first, `pets_of(heroes)` the pet tids a team fields (the pet first; `LordScorer.pets_of`).
    `(heroes, None)` when the team's pet is already `want`, when `want` is None, or when nothing was replaced. Else every
    replaced position in order, every candidate in order: the first single swap whose team fields `want` comes back
    with the note `(position, old hero, new hero)`. When none does: the team as given, with the note `PET_NOT_KEPT`."""
    heroes = tuple(heroes)
    if want is None or not replaced or tuple(pets_of(heroes))[:1] == (want,):
        return heroes, None
    for pos in replaced:
        for c in candidates:
            if c in heroes:
                continue
            team = heroes[:pos] + (c,) + heroes[pos + 1:]
            if tuple(pets_of(team))[:1] == (want,):
                return team, (pos, heroes[pos], c)
    return heroes, PET_NOT_KEPT


def reserve_pets(listed, used, free):
    """(a, b): two distinct squares for the pet and its unit. The `listed` ones (`entry_pets`, a recorded battle, a
    result file) that are squares of `free` and not in `used` (the team's own squares), in their order, filled up with
    the highest squares of `free` not in `used`. ValueError when fewer than two squares are left."""
    taken = set(used)
    left = [q for q in sorted(set(free), reverse=True) if q not in taken]
    keep = []
    for q in list(listed or ()) + left:
        if q in left and q not in keep:
            keep.append(q)
    if len(keep) < 2:
        raise ValueError(f"pet squares: {len(left)} free squares are left beside the team, the pet and its unit need 2")
    return tuple(keep[:2])


def pet_candidates(free, used, pets, current):
    """The placements `(a, b)` a pet pass tries, ascending: `a` the pet's square, `b` its unit's. `free` are the field's
    free squares, `used` the team's own, `pets` the number of pet units the team fields (or the tids themselves),
    `current` the pair in place (or None). Two units: every ordered pair of distinct squares of `free` not in `used`,
    without `current`. One unit: every such square but the current one as `a`; `b`, which only reserves a square, is
    then the current other square when it is still free (so the heroes' squares change as little as possible), else the
    current pet square, else the highest one left. No unit: []."""
    n = pets if isinstance(pets, int) else len(pets)
    if n not in (0, 1, 2):
        raise ValueError(f"pet squares: {n} pet units, a team fields 0, 1 or 2")
    taken = set(used)
    left = [q for q in sorted(set(free)) if q not in taken]
    cur = tuple(current or ())
    if n == 0:
        return []
    if n == 2:
        return [(a, b) for a in left for b in left if a != b and (a, b) != cur]
    out = []
    for a in left:
        if cur[:1] == (a,):
            continue
        rest = [q for q in cur[1:2] + cur[:1] + tuple(reversed(left)) if q in left and q != a]
        if rest:
            out.append((a, rest[0]))
    return out


def expected_best(values, k):
    """The mean of the largest of `k` draws with replacement from `values`: with the values sorted ascending x_1..x_n,
    the sum of x_i * ((i / n) ** k - ((i - 1) / n) ** k). Computed as x_n minus the sum of (x_(i+1) - x_i) * (i / n) ** k,
    the same sum rearranged, which is exact for equal values and never above the largest. ValueError for no value and
    for a `k` that is not a whole number of at least 1."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"expected best: k must be a whole number of at least 1, got {k!r}")
    xs = sorted(values)
    n = len(xs)
    if not n:
        raise ValueError("expected best: no value")
    return float(xs[-1] - math.fsum((xs[i] - xs[i - 1]) * (i / n) ** k for i in range(1, n)))


def stats(values, k):
    """{"mean", "best", "expected_best"} of the damage of one team over its seeds, `expected_best` for `k` tries."""
    best = expected_best(values, k)
    return {"mean": math.fsum(values) / len(values), "best": max(values), "expected_best": best}
