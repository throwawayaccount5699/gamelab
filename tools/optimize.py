"""Find the team from a hero pool with the highest win rate against one PvE BattleGroup (OPT-1).

Plays teams in the game's own engine (gamelab.sim.host) with gamelab.sim.optimize.search; see that module for the
method and its shortcuts. Needs WORK/igame (tools.decode_pkg). Nothing is written; offline, PvE only.

    .venv/bin/python -m tools.optimize --group 200201 --pool 1-15 [--seeds 5] [--size 5] [--budget 200]
    .venv/bin/python -m tools.optimize --group 200201 --roster WORK/rosters/mine.json   # OPT-4

A roster is a JSON list of msg.Hero objects (at least `tid`; `level`, `quality`, equips... as the schema names
them), checked against the game's descriptor before any battle. It is the player's own data: keep it in the work
folder, never in the repository. Without --pool the pool is the roster's heroes in file order.

Ultimates (OPT-7): Stage and GuildHuntRally groups are played backstage, every other group with the client's auto-ult
button (host.default_ults; --ults overrides). The mode and the choice are printed first.

Prints the best team, its wins out of the seeds, how many teams were played, and the next best full teams.
"""
import argparse
import time

from gamelab.sim import optimize
from gamelab.sim.rng import battle_seeds


def parse_pool(text):
    """'1-5,9,12-13' -> [1, 2, 3, 4, 5, 9, 12, 13], in the order given (the order breaks ties)."""
    out = []
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out += list(range(int(lo), int(hi or lo) + 1))
    return out


def load_roster(path):
    """{tid: msg.Hero dict} from a JSON list, each checked against the game's schema (a misspelt field raises)."""
    import json
    from gamelab.sim import host
    heroes = json.loads(open(path, encoding="utf-8").read())
    if not isinstance(heroes, list) or not all(isinstance(h, dict) and "tid" in h for h in heroes):
        raise SystemExit(f"{path}: expected a JSON list of hero objects, each with a tid")
    host.build({"data": {"self": {"players": [{"heroes": heroes}]}}})  # raises on a field the schema lacks
    return {h["tid"]: h for h in heroes}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--group", type=int, required=True, help="a single-field BattleGroup ID")
    ap.add_argument("--pool", help="hero tids, e.g. 1-15 or 3,7,9-12; earlier wins ties (default: the roster)")
    ap.add_argument("--roster", help="JSON list of msg.Hero objects: each hero's own level, quality, equips")
    ap.add_argument("--seeds", type=int, default=5, help="battles per team, seeds from rng.battle_seeds (default 5)")
    ap.add_argument("--size", type=int, default=5)
    ap.add_argument("--level", type=int, default=100)
    ap.add_argument("--quality", type=int, default=4)
    ap.add_argument("--budget", type=int, help="most distinct teams and slot orders to play, both phases together (teams stopped early included)")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--restarts", type=int, default=2,
                    help="climb again from the next N best start teams (default 2; OPT-13)")
    ap.add_argument("--place", type=int, default=3, help="search the slot order of the N best teams (0: off)")
    ap.add_argument("--ults", choices=["auto", "backstage", "taps"],
                    help="who fires the player's ultimates (gamelab.sim.host.run): auto, the client's auto button; "
                         "backstage, the game's offline battle; taps, only the message's taps, so none (OPT-1..4). "
                         "Default from the group's mode (host.default_ults): backstage for Stage and GuildHuntRally, "
                         "else auto")
    ap.add_argument("--keep-roster", action="store_true",
                    help="search teams of --size even when the field deploys fewer: the undeployed heroes stay in "
                         "the battle message and still affect it (whether the game sends them is not established)")
    a = ap.parse_args(argv)
    roster = load_roster(a.roster) if a.roster else None
    if not a.pool and not roster:
        ap.error("give --pool, --roster or both")
    pool = parse_pool(a.pool) if a.pool else list(roster)
    seeds = battle_seeds(a.seeds)
    start = time.monotonic()  # reporting only; the search never reads a clock
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    ults, mode = host.default_ults(lua, a.group)
    if a.ults:
        ults = a.ults
    print(f"group {a.group}: BattleGroup mode {mode}, ultimates: {ults}" + (" (--ults)" if a.ults else " (default)"))
    a.ults = ults
    cap = optimize.capacity(a.group, pool[:a.size], a.level, a.quality, roster=roster, ults=a.ults)
    size = a.size if a.keep_roster else min(a.size, cap)
    print(f"field deploys {cap} player unit(s): searching teams of {size}"
          + (" (--keep-roster: the rest stay in the message)" if size > cap else ""))
    evaluate = optimize.engine_evaluator(a.group, seeds, a.level, a.quality, roster=roster, ults=a.ults)
    tried = set()

    def per_seed(team):
        tried.add(tuple(team))
        return evaluate.per_seed(team)

    counted = lambda team: evaluate(team)
    counted.per_seed, counted.seeds = per_seed, evaluate.seeds
    best, scores = optimize.search(pool, counted, size, a.budget, a.restarts)
    played = len(tried)
    failed = sum(s == optimize.FAILED for s in scores.values())
    print(f"group {a.group}, pool {len(pool)} heroes, {a.seeds} seeds: played {played} teams, "
          f"{len(scores) - failed} on every seed ({evaluate.battles} battles; the rest stopped once they could not "
          f"win enough{f', {failed} failed' if failed else ''}) "
          f"in {time.monotonic() - start:.0f} s")
    if best is None:
        print("budget too small to play a full team")
        return 1
    full = sorted((t for t in scores if len(t) == len(best)), key=lambda t: scores[t], reverse=True)
    print(f"best {list(best)}: won {scores[best][0]} of {a.seeds}, damage {scores[best][1]}, "
          f"{-scores[best][2] / 1000 / a.seeds:.1f} s per battle")
    for t in [t for t in full if t != best][:a.top - 1]:
        print(f"  {list(t)}: won {scores[t][0]} of {a.seeds}, damage {scores[t][1]}, "
              f"{-scores[t][2] / 1000 / a.seeds:.1f} s per battle")
    if failed:
        print(f"{failed} teams could not be played (host errors)")
    if a.place:
        engine = optimize.engine_evaluator(a.group, seeds, a.level, a.quality, roster=roster, ults=a.ults)
        left = None if a.budget is None else max(a.budget - played, 0)  # --budget caps both phases together
        placed = []
        for t in ([best] + [t for t in full if t != best])[:a.place]:
            if left == 0:
                print("  budget spent: placement stopped")
                break
            # the start order is the pool order composition already played: reuse its score
            evaluate = lambda o, t=t: scores[t] if tuple(o) == t else engine(o)
            order, tried = optimize.place(t, evaluate, None if left is None else left + 1)
            if left is not None:
                left = max(left - (len(tried) - 1), 0)
            placed.append((tried[order], order, len(tried)))
        placed.sort(key=lambda p: p[0], reverse=True)
        print("slot order search (slot 1 first):")
        for sc, order, n in placed:
            print(f"  {list(order)}: won {sc[0]} of {a.seeds}, damage {sc[1]}, "
                  f"{-sc[2] / 1000 / a.seeds:.1f} s per battle ({n} orders played)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
