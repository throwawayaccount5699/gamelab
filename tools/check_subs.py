"""Count the subordinate units the engine puts where the request says (OPT-58 step 3).

    .venv/bin/python -m tools.check_subs [CAPTURE_DIR ...] --acct NAME --stage S

Why: `Unit.SubordinateID` lists one or more units for a hero (hero 90: 5021 and 5027), and `tools.lineup` places every
one of them (`lineup.sub_units`). That holds only if the engine spawns exactly one unit of each tid, on the square the
request gave. This tool asks the engine itself: for each hero of the account's roster whose `Unit` row has a
subordinate it plays one battle (`tools.share_image.units_on_field`: the template's heroes after it, the stage's group
and rule) with every subordinate unit on a square chosen here (the highest free of 1-13, descending, never a hero or
pet start square), reads the player's units at battle start, and gives each requested unit one verdict (`verdict`).

Output: per hero the config count and the `ok` count, then `Unit rows with subordinates: N of M; with two or more: K`,
`heroes with subordinates on the roster: R`, `subordinate units on the square the request gave: A of B`. Exit 0 only
when A equals B and B is above 0; 1 when a unit is not `ok`; 2 for usage, an unknown stage, no template, no roster
hero with a subordinate (0 of 0) or a team that cannot be placed. Names the
account, never a uid. Writes nothing (no history is logged).

Folders default to every folder of `captures/streams` of the main work folder; the runtime reads the work folder
`GAMELAB_WORK_DIR` names (the hot-update pack with `GAMELAB_WORK_DIR=<hot-update work folder>`).
"""
import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import accounts, lineup  # noqa: E402


def verdict(tid, square, field):
    """`ok` (exactly one unit of `tid` on the field, on `square`), `moved` (one, elsewhere), `missing` (none) or `twice`
    (more than one); `field` is [(tid, slot), ...]. A unit of another tid on `square` does not count."""
    at = [slot for t, slot in field if t == tid]
    if not at:
        return "missing"
    if len(at) > 1:
        return "twice"
    return "ok" if at[0] == square else "moved"


def team_of(hero, template_heroes, size):
    """`hero`, then the template's own heroes that are not it, up to `size` heroes (no hero twice)."""
    return [hero] + [h for h in template_heroes if h != hero][:size - 1]


def request_squares(tmpl, team):
    """One square per unit of `lineup.team_units(tmpl, team)`: the heroes on the template's hero slots, each subordinate
    unit on the highest square of 1-13 that no hero and no pet start square holds, descending. ValueError when none."""
    heroes = list(tmpl["hero_slots"][:len(team)])
    held = set(heroes) | set(tmpl.get("pet_start") or ())
    free = [s for s in range(13, 0, -1) if s not in held]
    subs = lineup.sub_units(tmpl, team)
    if len(subs) > len(free):
        raise ValueError(f"{len(subs)} subordinate units, {len(free)} free squares")
    return heroes + free[:len(subs)]


def unit_rows(lua):
    """(rows of the `Unit` config, [(hero id, number of SubordinateID entries)] of the rows that have any)."""
    out = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('Unit') end)
      local rows, n = {}, 0
      for id, r in pairs(ed.getDataTable('Unit')) do
        n = n + 1
        local s = r.SubordinateID
        if s and #s > 0 then rows[#rows + 1] = {id, #s} end
      end
      return n, rows
    end""")()
    total, rows = out
    return int(total), sorted((int(r[1]), int(r[2])) for r in (rows[i] for i in range(1, len(rows) + 1)))


def _default_dirs():
    from tools import capture_coverage
    streams = capture_coverage.main_work() / "captures" / "streams"
    return [str(p) for p in sorted(streams.iterdir()) if p.is_dir()] if streams.is_dir() else []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("captures", nargs="*", help="capture folders (default: every folder of captures/streams)")
    ap.add_argument("--stage", type=int, required=True)
    accounts.add_argument(ap)
    args = ap.parse_args(argv)
    name, uid = accounts.resolve(ap, args.acct)
    dirs = args.captures or _default_dirs()
    if not dirs:
        print("no capture folders", file=sys.stderr)
        return 2

    def say(text):
        print(str(text).replace(str(uid), "<uid>"), file=sys.stderr)
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import share_image
    try:
        acc = accounts.read_account(dirs, host.pool(), codec.request_key(), acct=name)
    except accounts.AccountError as e:
        say(e)
        return 2
    if acc["up"] is None:
        print("no template (stage.startBattleRound) of the account in the captures", file=sys.stderr)
        return 2
    cfg = host.new_runtime()
    host.load(cfg)
    try:
        group, rule, _, _ = lineup.stage_rows([args.stage], cfg)[args.stage]
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    total, rows = unit_rows(cfg)
    roster = {h.tid for h in acc["user"].heroes}
    played = [(h, n) for h, n in rows if h in roster]
    tpl = host.lua_shape(acc["up"].fields[0].self)
    base = lineup.template_team(tpl, lineup.use_camp_pet(cfg, rule))
    lookup = lineup.subordinate_tids(cfg)
    tpl_heroes = [u["unitKey"]["player"]["hid"] for u in tpl["slotUnits"] if "player" in u["unitKey"]]
    if not played:
        print("no roster hero has a subordinate in the Unit config", file=sys.stderr)
        return 2
    a = b = 0
    for hero, n in played:
        team = team_of(hero, tpl_heroes, len(base["hero_slots"]))
        tmpl = lineup.template_team(tpl, lineup.use_camp_pet(cfg, rule))
        try:
            lineup.add_config_subs(tmpl, cfg, team)
            slots = request_squares(tmpl, team)
            units = share_image.units_on_field(dirs, args.stage, team, uid=uid, slots=slots, seeds=1)[0]
        except (ValueError, RuntimeError) as e:
            say(e)
            return 2
        field = [(u[0], u[1]) for u in units]
        asked = {(h, u["unitKey"]["subordinate"]["tid"]): s
                 for s, (h, u) in zip(slots[len(team):], lineup.sub_units(tmpl, team))}
        got = []
        for tid in lookup(hero):
            v = verdict(tid, asked[(hero, tid)], field)
            got.append(v)
        ok = got.count("ok")
        a, b = a + ok, b + len(got)
        bad = ", ".join(f"{t} {v}" for t, v in zip(lookup(hero), got) if v != "ok")
        print(f"hero {hero}: config {n}, ok {ok}" + (f" ({bad})" if bad else ""))
    print(f"Unit rows with subordinates: {len(rows)} of {total}; with two or more: {sum(1 for _, n in rows if n > 1)}")
    print(f"heroes with subordinates on the roster: {len(played)}")
    print(f"subordinate units on the square the request gave: {a} of {b}")
    return 0 if a == b and b > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
