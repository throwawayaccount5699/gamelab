"""Start files for a Dream Hunt search that the climb does not reach by itself (OPT-63).

Why: the split search moves one unit at a time (`lineup.local_moves`), so it has no placement seeds for the twins,
whose link needs both of them and the ally between on one line at once (docs/sim/optimizer.md, "Dream Hunt mode
brief", field 8). `twins` writes such starts as `--teams` files of `tools.modes dream-hunt`: the base with one, two
and three allies between the twins, and the base without the twins. It plays no battle and reads no account: whether
every hero and artifact is owned is checked by `tools.modes dream-hunt --teams FILE --show`.

`lineup.twin_placements` is not reused: it stops at two squares between, counts a taken square between as one, and
fills the squares in unit order. Here every square between is free and holds an ally, and of all placements the one that
moves the fewest units of the base is taken, so that a comparison with the base changes little else.

The twins are one hero of the team and two units on the field (`lineup.TWIN_HEROES`, READ IN CODE), so `--without A,B`
fits only a team with room for one hero more; a full team takes `--without A`.
"""
import argparse
import itertools
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import lineup, modes, team_split  # noqa: E402

ALLIES = (1, 2, 3)   # how many allies between the twins, one file each
ANY_ID = range(1 << 31)   # `hunt_read_teams` wants a roster and the owned artifacts: no account is read here


def units_of(heroes, subs):
    """[(hero, None or the tid of its subordinate)]: the heroes, then their subordinates in `lineup.sub_units` order;
    `subs(hero)` gives the tids (`lineup.subordinate_tids`). A team's squares are in this order."""
    return [(h, None) for h in heroes] + [(h, t) for h in heroes for t in subs(h)]


def fill(cells, free, base, fixed):
    """A square per unit: `fixed` {unit index: square} first, then each other unit on its square of `base` when that is
    free and unused, else on the first unused free square from the front. ValueError when no square is left."""
    used, slots = set(fixed.values()), [fixed.get(i) for i in range(len(base))]
    for i, q in enumerate(base):
        if i not in fixed and q in free and q not in used:
            slots[i] = q
            used.add(q)
    for i, q in enumerate(slots):
        if q is None:
            q = next((z for z in lineup.front_to_back(cells, free) if z not in used), None)
            if q is None:
                raise ValueError(f"{len(base)} units for {len(free)} free squares")
            slots[i] = q
            used.add(q)
    return tuple(slots)


def between(cells, free, base, twins, allies, carry, k, pins):
    """The placement with exactly `k` of the unit indexes `allies`, `carry` among them, on the squares between the
    `twins` (Elijah's and Lailah's unit index), every one of those squares free, and `pins` {unit index: square} held.
    The one that moves the fewest units of `base`, then the lowest squares; None when there is none."""
    best = None
    for a, b in itertools.permutations(free, 2):
        mid = lineup.line_between(cells, a, b)
        if len(mid) != k or not set(mid) <= set(free):
            continue
        for inner in itertools.permutations(allies, k):
            fixed = {twins[0]: a, twins[1]: b, **dict(zip(inner, mid)), **pins}
            # a pin that moved a unit off the line, or put a second one on a square of it
            if any(fixed[i] != q for i, q in zip(inner, mid)) or len(set(fixed.values())) < len(fixed):
                continue
            if carry not in inner:
                continue
            slots = fill(cells, free, base, fixed)
            key = (sum(x != y for x, y in zip(slots, base)), slots)
            best = key if best is None or key < best else best
    return best and best[1]


def twin_field(teams):
    """(index of the first team that holds the twins, their hero), or None."""
    return next(((i, h) for i, t in enumerate(teams) for h in t[0] if h in lineup.TWIN_HEROES), None)


def check(teams, fields, subs, allowed):
    """`team_split.check_start` of a whole start, as `tools.modes dream-hunt` runs it: ValueError for a hero in two
    teams or twice in one, too many or too few heroes, an artifact in two teams, a square used twice or not free."""
    order = sorted(fields)
    limits = [fields[f]["limits"] for f in order]
    team_split.check_start(
        teams, [fields[f]["free"] for f in order], {h: len(subs(h)) for t in teams for h in t[0]},
        lambda i, h: h not in fields[order[i]]["npc"] and allowed(h, limits[i]),
        [min(modes.hunt_max_heroes(x) or modes.HUNT_TEAM_MAX, modes.HUNT_TEAM_MAX) for x in limits], (), (),
        [modes.hunt_min_heroes(x) for x in limits])


def twin_starts(teams, fields, cells, subs, allowed, carry, without=(), keep=()):
    """({"twins-1": teams, ..., "no-twins": teams}, [line]) from the base `teams` (`modes.hunt_read_teams`), the week's
    `fields` (`modes.hunt_fields`), `cells` {field: {square: cell}}, `subs(hero)` and
    `allowed(hero, limits)`. The base and every start pass `check`. `keep` = ((hero, square), ...)
    of the twins' team. The lines name every unit a taken square moved and every file that is not made. ValueError, by
    name, for a base or an option that gives no valid start."""
    at, twin = twin_field(teams)
    field, (heroes, squares, art) = at + 1, teams[at]
    free = fields[field]["free"]
    allies = [h for h in heroes if h != twin]
    if carry is None:
        raise ValueError(f"which hero of field {field} deals the damage needs a battle to know: name it with "
                         f"--carry-hero, one of {allies}")
    if carry not in allies:
        raise ValueError(f"--carry-hero {carry}: not an ally of the twins on field {field} {allies}")
    for h, q in keep:
        if h not in allies:
            raise ValueError(f"--keep {h}:{q}: hero {h} is not an ally of the twins on field {field} {allies}")
        if q not in free:
            raise ValueError(f"--keep {h}:{q}: square {q} is not a free square of field {field} {list(free)}")
    if len({h for h, _ in keep}) < len(keep) or len({q for _, q in keep}) < len(keep):
        raise ValueError("--keep: a hero or a square is named twice")

    lines, fixed_teams = [], []
    for i, (hs, sq, a) in enumerate(teams, 1):
        units = units_of(hs, subs)
        if sq is not None and len(sq) != len(units):
            raise ValueError(f"field {i}: {len(sq)} squares for {len(units)} units (heroes, then subordinates)")
        old = sq or (None,) * len(units)
        new = fill(cells[i], fields[i]["free"], old, {})
        lines += [f"field {i}: unit {u[0] if u[1] is None else u[1]} from square {x} to {y}, {x} is not free"
                  for u, x, y in zip(units, old, new) if x is not None and x != y]
        fixed_teams.append((hs, new, a))
    check(fixed_teams, fields, subs, allowed)

    def with_team(team):
        got = fixed_teams[:at] + [team] + fixed_teams[at + 1:]
        check(got, fields, subs, allowed)
        return got

    base, units, out = fixed_teams[at][1], units_of(heroes, subs), {}
    twins = (units.index((twin, None)), units.index((twin, lineup.TWIN_HEROES[twin])))
    pins = {heroes.index(h): q for h, q in keep}
    inner = [heroes.index(h) for h in allies]
    for k in ALLIES:
        args = (cells[field], free, base, twins, inner, heroes.index(carry), k)
        slots = between(*args, pins)
        if slots is None and pins and between(*args, {}) is not None:
            raise ValueError(f"--keep {' '.join(f'{h}:{q}' for h, q in keep)}: with {k} between, a twin or an ally "
                             f"between needs a kept square or hero on field {field}")
        if slots is None:
            lines.append(f"twins-{k}: skipped, field {field} has no line with {k} free squares between and an ally for "
                         "each")
            continue
        out[f"twins-{k}"] = with_team((heroes, slots, art))
    if without:
        for h in without:
            if any(h in t[0] for t in teams):
                raise ValueError(f"--without: hero {h} is already in a team")
            if h in fields[field]["npc"]:
                raise ValueError(f"--without: hero {h} is the NPC of field {field}")
        most = modes.hunt_max_heroes(fields[field]["limits"]) or modes.HUNT_TEAM_MAX
        if len(set(without)) < len(without) or len(allies) + len(without) > min(most, modes.HUNT_TEAM_MAX):
            raise ValueError(f"--without {','.join(map(str, without))}: the twins are one hero, and field {field} has "
                             f"room for {min(most, modes.HUNT_TEAM_MAX) - len(allies)} beside its {len(allies)} others")
        # the first takes the hero's place and square, the second the square of the hero's unit
        team = [without[0] if h == twin else h for h in heroes] + list(without[1:])
        was = dict(zip(units, base))
        was[(without[0], None)] = was[units[twins[0]]]
        if len(without) > 1:
            was[(without[1], None)] = was[units[twins[1]]]
        slots = fill(cells[field], free, [was.get(u) for u in units_of(team, subs)],
                     {team.index(h): q for h, q in keep})
        out["no-twins"] = with_team((tuple(team), slots, art))
    return out, lines


def read_week(group):
    """(`modes.hunt_fields`, {field: `lineup.group_cells`}, `lineup.subordinate_tids`, `modes.allowed` as a function
    of hero and limits) of BattleGroup `group` from the config of the hot-update pack. No battle."""
    from gamelab.sim import host
    lineup.need_hotupdate_pack("hunt_starts", lambda msg: sys.exit(f"hunt_starts: {msg}"))
    if not host.available():
        sys.exit(f"hunt_starts: no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    cfg = host.new_runtime()
    host.load(cfg)
    fields = modes.hunt_fields(cfg, group)
    units = modes.read_units(cfg)
    return (fields, {k: lineup.group_cells(cfg, group, k) for k in fields}, lineup.subordinate_tids(cfg),
            lambda hero, limits: modes.allowed(hero, limits, units))


def twins(args, out=print):
    """The `twins` command: every file or none. Returns the exit code, 2 for a base or an option refused."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    folder = Path(args.out_dir)
    try:
        ensure_outside_repo(folder)
        fields, cells, subs, allowed = read_week(args.group)
        teams = modes.hunt_read_teams(args.teams, len(fields), ANY_ID, ANY_ID,
                                      [fields[f]["npc"] for f in sorted(fields)])
        if twin_field(teams) is None:
            out(f"{args.teams}: no team holds the twins, nothing written")
            return 0
        starts, lines = twin_starts(teams, fields, cells, subs, allowed, args.carry_hero, args.without, args.keep)
        paths = {name: folder / f"{Path(args.teams).stem}-{name}.json" for name in starts}
        there = [str(p) for p in paths.values() if p.exists()]
        if there:
            raise ValueError(f"already there, nothing written: {', '.join(there)}")
    except (ValueError, InsideRepoError) as e:
        print(f"hunt_starts: {e}", file=sys.stderr)
        return 2
    for line in lines:
        out(line)
    folder.mkdir(parents=True, exist_ok=True)
    at = twin_field(teams)[0]
    for name, got in starts.items():
        with open(paths[name], "x", encoding="utf-8", newline="\n") as f:
            json.dump({"teams": [modes._team_json(t) for t in got]}, f, indent=1)
            f.write("\n")
        out(f"{paths[name]}: field {at + 1} heroes {list(got[at][0])} on squares {list(got[at][1])}")
    return 0


def _ids(text):
    got = tuple(int(x) for x in text.split(","))
    if not 1 <= len(got) <= 2:
        raise ValueError(text)
    return got


def _keep(text):
    hero, square = text.split(":")
    return int(hero), int(square)


def parser():
    ap = argparse.ArgumentParser(prog="python -m tools.hunt_starts", description=__doc__.split("\n")[0])
    p = ap.add_subparsers(dest="cmd", required=True).add_parser("twins", help="starts with and without the twins")
    p.add_argument("--teams", required=True, metavar="FILE", help="the base: a --teams file in this week's field order")
    p.add_argument("--group", required=True, type=int, help="the week's battle group (`tools.modes dream-hunt --show`)")
    p.add_argument("--out-dir", required=True, metavar="DIR")
    p.add_argument("--carry-hero", type=int, metavar="HERO", help="the damage dealer: always between the twins")
    p.add_argument("--without", type=_ids, default=(), metavar="A[,B]", help="also a start with these for the twins")
    p.add_argument("--keep", type=_keep, action="append", default=[], metavar="HERO:SQUARE",
                   help="hold an ally of the twins on a square in every file (repeatable); for a mirror skill, "
                        "square 10 is for an ally next to the caster, not for the caster")
    return ap


def main(argv=None):
    return twins(parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
