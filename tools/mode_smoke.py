"""Which battle modes the hosted engine accepts, and with which kind of opponent (SIM-15).

Why: the roadmap counted a battle that ended at 0 seconds with no enemy unit as "plays". A mode whose groups name no
monster has nothing to fight without a team opponent (READ IN CONFIG: every `BattleMonsterWave.MonsterIDList` entry
of mode 87's waves is 0; MEASURED, it fights in 6 of 6 groups with a team opponent). This tool
asks, per mode, whether a battle is a fight (a unit on each side and time passing), against the group's own waves
(attempt A) or, only when A shows no enemy, against the same team as a second player (attempt B, the shape of the
recorded mode-11 battles: MEASURED, OPT-42).

The top of this file is the pure core: sampling, classifying, building the team-opponent message and the verdicts.
Below it are the engine driver and the command (`python -m tools.mode_smoke`, SIM-15).

The count means "the engine accepts the mode with this kind of opponent". It is not parity, and the mirror opponent
is synthetic.

shortcut: one plain team (`TEAM`, heroes 1 to 5 at level 100, quality 4) and one seed for every group. A group that
fights with this team may not fight with another, and a group that does not may with another.

shortcut: the team opponent is a copy of the own player (heroes, level, quality), as a second player with another
uid. The server's real opponents for these modes were never recorded; a mode that fights against its own mirror may
not fight against what the server sends.
"""
import argparse
import contextlib
import copy
import io
import json
import os
import re
import sys
from pathlib import Path

# shortcut: heroes 1 to 5, level 100, quality 4, one team for every group (ASSUMED to be enough to start a fight)
TEAM = [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)]

CAUSE_MAX = 100


def sample(ids, n):
    """Sorted unique ids; `None` or `n >= len` gives all, `1` the first, else evenly spaced from first to last."""
    ids = sorted(set(ids))
    if n is None or n >= len(ids):
        return ids
    if n <= 1:
        return ids[:1]
    return [ids[(len(ids) - 1) * i // (n - 1)] for i in range(n)]


def classify(out):
    """One battle output as a class: fight, no enemy, ended at 0 s, no own unit, stalled, no output.

    `stalled`: both sides on the field and time passing, but the sum of `stat.damage` over both sides' units is 0
    (MEASURED: mode 4, group 103, seed 12345, attempt A: 90 s, enemy at full HP)."""
    if not isinstance(out, dict) or not out.get("rounds"):
        return "no output"
    if len(out["rounds"]) > 1:  # a multi-field battle: each round by the same rule, seconds from the round's battleMs
        for i, r in enumerate(out["rounds"], 1):
            c = _round_class(r, (r.get("battleMs") or 0) // 1000)
            if c != "fight":
                return f"round {i}: {c}"
        return "fight"
    return _round_class(out["rounds"][0], out.get("battleSecs") or 0)


def _round_class(r, secs):
    enemy, own = len(r.get("oppoDyns") or []), len(r.get("selfDyns") or [])
    if enemy == 0:
        return "no enemy"
    if secs <= 0:
        return "ended at 0 s"
    if own < 1:
        return "no own unit"
    dmg = sum((u.get("stat") or {}).get("damage") or 0 for u in (r.get("oppoDyns") or []) + (r.get("selfDyns") or []))
    return "fight" if dmg > 0 else "stalled"


def cause(text):
    """The first `; ` part of an error, digit runs as N, cut to CAUSE_MAX characters."""
    return re.sub(r"\d+", "N", str(text).split("; ")[0])[:CAUSE_MAX]


def team_dict(msg, uid=2):
    """A built wave message as the raw dict for `host.build`, with the same team as a second player: the opponent is
    `data.oppo.players` and the round's `oppo.team`, no monster. The input is not changed."""
    msg = copy.deepcopy(msg)
    data, rnds = msg["data"], msg["input"]["rounds"]
    me = data["self"]["players"][0]
    me["uid"] = 1
    foe = copy.deepcopy(me)
    foe["uid"] = uid
    foe["isLeader"] = False
    out_rounds = []
    for rnd in rnds:
        own_team = rnd["self"]
        for s in own_team["slotUnits"]:
            s["unitKey"]["player"]["uid"] = 1
        foe_team = copy.deepcopy(own_team)
        for s in foe_team["slotUnits"]:
            s["unitKey"]["player"]["uid"] = uid
        out_rounds.append({"roundID": rnd.get("roundID", 1), "fieldTid": rnd["fieldTid"],
                           "sceneID": rnd["sceneID"], "self": own_team, "oppo": {"team": foe_team}})
    keep = ("mode", "seed", "groupID")
    return {
        "data": {**{k: data[k] for k in keep if k in data},
                 "self": {"players": [me]}, "oppo": {"players": [foe]}},
        "input": {"rounds": out_rounds},
    }


def needs_team(a, monsterless):
    """Whether attempt A calls for attempt B: no enemy, or an error in a group that names no monster."""
    return (a == "no enemy" or (a.startswith("round ") and a.endswith(": no enemy"))
            or (a.startswith("error") and monsterless))


def group_verdict(a, b):
    """(kind, cause): `waves` when A fought, `team` when only B did, else `none` with a cause (B's beside A's).
    b is None when B was not tried."""
    if a == "fight":
        return "waves", None
    if b == "fight":
        return "team", None
    return "none", a if b is None else f"{a} | team: {b}"


def mode_verdict(kinds):
    """`waves`, `team`, `mixed` (some fight, some do not, or both opponent kinds) or `none` for one mode's groups."""
    kinds = list(kinds)
    if not kinds:
        raise ValueError("a mode with no group has no verdict")
    s = set(kinds)
    if s == {"waves"}:
        return "waves"
    if s == {"team"}:
        return "team"
    if s == {"none"}:
        return "none"
    return "mixed"


def _rows(gs):
    """(group, kind, cause, pending kind) for rows of 3 or 4 items; a row of 3 has the strict kind as its pending kind."""
    return [(r[0], r[1], r[2], r[3] if len(r) > 3 else r[1]) for r in gs]


def summary(results, label="single-field"):
    """Lines for `results`: {mode: [(group, kind, cause[, pending kind]), ...]}.

    Line 1 counts modes by strict verdict (`mode_verdict`): `waves` and `team` mean every sampled group fights with
    that one opponent kind; `mixed` means the groups differ (both kinds, or some do not fight); `none` means no
    group fights. A mode whose groups all fight with both kinds is `mixed`, so line 1's "fight" count leaves it out:
    its per-mode line says `(n of n fight)`. Line 2 counts the same with the pending host rules. One line follows
    for each mode that is not `waves`."""
    rows = {m: _rows(gs) for m, gs in sorted(results.items())}
    verdicts = {m: mode_verdict(r[1] for r in gs) for m, gs in rows.items()}
    pverdicts = {m: mode_verdict(r[3] for r in gs) for m, gs in rows.items()}
    count = {v: sum(1 for x in verdicts.values() if x == v) for v in ("waves", "team", "mixed", "none")}
    fought = count["waves"] + count["team"]
    pfought = sum(1 for x in pverdicts.values() if x in ("waves", "team"))
    groups = [r for gs in rows.values() for r in gs]
    gfight = sum(1 for r in groups if r[1] != "none")
    gp = sum(1 for r in groups if r[3] != "none")
    lines = [f"fight: {fought} of {len(rows)} {label} modes, every sampled group with one opponent kind "
             f"(waves {count['waves']}, team {count['team']}); mixed {count['mixed']} (opponent kinds differ or a "
             f"group does not fight); none {count['none']} (no group fights)",
             f"with pending host rules: {pfought} of {len(rows)}",
             f"groups: {gfight} of {len(groups)} sampled fight"
             + (f"; with pending host rules {gp} of {len(groups)}" if gp != gfight else "")]
    for m, v in verdicts.items():
        if v == "waves":
            continue
        gs = rows[m]
        kinds = ", ".join(f"{k} {n}" for k in ("waves", "team", "none")
                          if (n := sum(1 for r in gs if r[1] == k)))
        fights = sum(1 for r in gs if r[1] != "none")
        line = f"mode {m}: {kinds} ({fights} of {len(gs)} fight)"
        causes = {}
        for r in gs:
            if r[1] == "none":
                causes[r[2]] = causes.get(r[2], 0) + 1
        if causes:
            line += "; no fight: " + "; ".join(f"{n} x {c}" for c, n in sorted(causes.items()))
        pf = sum(1 for r in gs if r[3] != "none")
        if pf != fights:
            line += f"; with pending host rules {pf} of {len(gs)} fight"
        lines.append(line)
    return lines


# ---- engine driver -------------------------------------------------------------------------------------------------

SEED_MAX = 4294967295


# Host rules the engine does not have yet: a log key and its evidence. They are applied in memory by `pending_rules`
# and counted on their own line; `gamelab/sim/host.py` is not changed.
PENDING = {
    "have no script for hero commonguildHuntRally":
        "Mode 98 (GuildHuntRally): the unit script file `commonguildHuntRally` registers under the key "
        "`GuildHuntRally`, so the lookup by file name is nil: the only one of 617 hero scripts that does this "
        "(MEASURED, one run). The engine's branch for a nil script only logs (READ IN CODE, "
        "WORK/decompiled/hu_game_module1.lua:131100-131190). With the log line treated as handled, 41 of 42 groups "
        "fight their own waves and 1 fights only against the mirror team, so under `--all` mode 98 is `mixed` and "
        "its pending mode line reads 0 of 1 (MEASURED, one run, `--mode 98 --all`; see findings.md).",
}


@contextlib.contextmanager
def pending_rules(handled=None):
    """Add the PENDING keys to `host.ENGINE_HANDLED` (or `handled`) and take out only the ones this call added."""
    if handled is None:
        from gamelab.sim import host
        handled = host.ENGINE_HANDLED
    added = [k for k in PENDING if k not in handled]
    for k in added:
        handled[k] = PENDING[k]
    try:
        yield
    finally:
        for k in added:
            handled.pop(k, None)


def all_pending(error):
    """True when every `; ` part of a full error text ends with a PENDING key, as the end of the log line: the script
    name after `hero ` must be exactly the key's, not a longer one that starts with it."""
    return bool(error) and all(any(part.rstrip().endswith(k) for k in PENDING) for part in error.split("; "))


class Runner:
    """Plays messages in one hosted runtime. After any error the runtime is dropped and a new one loaded: a Lua error
    leaves it mid-battle (the `gamelab.sim.host` docstring). `new` returns a loaded runtime."""

    def __init__(self, new):
        self.new, self.fresh, self.last_error = new, 0, None
        self.lua = new()

    def play(self, fn):
        """fn(lua) returns a BtOutput; the result is its class, or `error: <cause>`."""
        self.last_error = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return classify(fn(self.lua))
        except Exception as e:
            self.last_error = str(e)
            self.lua = self.new()
            self.fresh += 1
            return "error: " + cause(e)


def new_loaded():
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    return lua


def groups_by_mode(lua, multi=False):
    """{mode: [group ids]} for the BattleGroups with one field (a round fought by one team), from the engine's split
    index map and its config lookups. `multi`: the groups with more than one field instead."""
    rows = lua.eval("""function(multi)
      local L, out = ed.lookupBattleConfig, {}
      for gid in pairs(ed.GetBattleSplitIndexMap('BattleGroup')) do
        local fields = L('BattleGroup', 'FieldIDs', gid)
        if fields ~= nil and ((#fields > 1) == multi) and #fields >= 1 then out[#out + 1] = {gid, L('BattleGroup', 'Mode', gid)} end
      end
      return out
    end""")(multi)
    out = {}
    for i in range(1, len(rows) + 1):
        gid, mode = rows[i][1], rows[i][2]  # a Lua table unpacks to its keys, so index it
        if mode is not None:
            out.setdefault(int(mode), []).append(int(gid))
    return {m: sorted(g) for m, g in sorted(out.items())}


def multi_groups_by_mode(lua):
    """{mode: [group ids]} for the BattleGroups with more than one field (SIM-16): one round per field."""
    return groups_by_mode(lua, multi=True)


def monsterless(lua, group):
    """True when every MonsterIDList entry of every wave of the group's field is 0 (READ IN CONFIG)."""
    return bool(lua.eval("""function(gid)
      local L = ed.lookupBattleConfig
      local fields = L('BattleGroup', 'FieldIDs', gid)
      for k = 1, #fields do
        local waves = L('BattleField', 'MonsterWaveIDs', fields[k])
        for i = 1, #waves do
          local ids = L('BattleMonsterWave', 'MonsterIDList', waves[i])
          if ids ~= nil then
            for j = 1, #ids do if ids[j] ~= 0 then return false end end
          end
        end
      end
      return true
    end""")(group))


def attempt_a(lua, group, seed):
    from gamelab.sim import host
    ults, _ = host.default_ults(lua, group)
    return host.run(lua, host.stage(lua, group, TEAM, seed), ults=ults)


def attempt_b(lua, group, seed):
    from gamelab.sim import host
    ults, _ = host.default_ults(lua, group)
    return host.run(lua, host.build(team_dict(host.stage(lua, group, TEAM, seed))), ults=ults)


def _all_played(out, n):
    """`out`, or ValueError `rounds: k of n played` when it has another round count."""
    played = len(out.get("rounds") or [])
    if played != n:
        raise ValueError(f"rounds: {played} of {n} played")
    return out


def attempt_a_multi(lua, group, seed):
    """Attempt A for a multi-field group: `TEAM` in every round against each field's own waves.

    shortcut: the same plain team fights every round (a real player would field a different team per round)."""
    from gamelab.sim import host
    from tools import multi_field
    ults, _ = host.default_ults(lua, group)
    _, fs = multi_field.fields(lua, group)
    out = host.run(lua, multi_field.message(lua, group, TEAM, [{"slotUnits": multi_field.team_units(TEAM)}] * len(fs),
                                            seed), ults=ults)
    return _all_played(out, len(fs))


def attempt_b_multi(lua, group, seed):
    """Attempt B for a multi-field group: every round against the same team as a second player."""
    from gamelab.sim import host
    from tools import multi_field
    ults, _ = host.default_ults(lua, group)
    _, fs = multi_field.fields(lua, group)
    msg = multi_field.message(lua, group, TEAM, [{"slotUnits": multi_field.team_units(TEAM)}] * len(fs), seed)
    return _all_played(host.run(lua, host.build(team_dict(msg)), ults=ults), len(fs))


def attempt(runner, fn, pending=True):
    """(strict result, pending result). An error whose every part is a PENDING key is played again inside
    `pending_rules`; every other result is the same in both."""
    r = runner.play(fn)
    if pending and r.startswith("error") and all_pending(runner.last_error):
        with pending_rules():
            return r, runner.play(fn)
    return r, r


def evaluate_group(runner, group, seed, is_monsterless, a=attempt_a, b=attempt_b, pending=True):
    """(kind, cause, pending kind) for one group. B runs only when `needs_team`; a group whose own monsters fail
    stays a failure. The strict kind never counts a fight that needed a pending rule."""
    ra, pa = attempt(runner, lambda lua: a(lua, group, seed), pending)
    ml = is_monsterless(runner.lua, group) if (needs_team(ra, True) or needs_team(pa, True)) else False
    rb = pb = None
    if needs_team(ra, ml):
        rb, pb = attempt(runner, lambda lua: b(lua, group, seed), pending)
    kind, why = group_verdict(ra, rb)
    if pa == ra and pb == rb:
        return kind, why, kind
    if needs_team(pa, ml) and pb is None:
        _, pb = attempt(runner, lambda lua: b(lua, group, seed), pending)
    return kind, why, group_verdict(pa, pb if needs_team(pa, ml) else None)[0]


def run_modes(runner, modes, seed, pending=True, **attempts):
    """{mode: [(group, kind, cause, pending kind)]} for {mode: [group ids]}. `attempts`: `a` and `b` for
    `evaluate_group` (the multi-field ones)."""
    return {m: [(g, *evaluate_group(runner, g, seed, monsterless, pending=pending, **attempts)) for g in gs]
            for m, gs in sorted(modes.items())}


def use_hotupdate_pack():
    """Point GAMELAB_WORK_DIR at the hot-update pack when it is unset, as tools.recheck does."""
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.mode_smoke",
                                 description="Which battle modes the hosted engine accepts, and with which opponent")
    ap.add_argument("--per-mode", type=int, help="groups sampled per mode (default 3)")
    ap.add_argument("--fields", choices=("single", "multi"), default="single",
                    help="single: groups with one field (default); multi: groups with several fields, one round "
                         "per field (SIM-16)")
    ap.add_argument("--all", action="store_true", help="every single-field group of the chosen modes")
    ap.add_argument("--mode", type=int, action="append", default=[], help="only this mode (repeatable)")
    ap.add_argument("--seed", type=int, default=12345, help="battle seed (default 12345)")
    ap.add_argument("--no-pending", action="store_true", help="do not play failures again with the pending host rules")
    ap.add_argument("--json", dest="json_path", help="write the results to this file (outside the repository)")
    args = ap.parse_args(argv)

    def refuse(msg):
        print(msg, file=sys.stderr)
        return 2

    if args.per_mode is not None and args.per_mode < 1:
        return refuse("--per-mode must be at least 1")
    if args.per_mode is not None and args.all:
        return refuse("--per-mode cannot be combined with --all")
    if not 0 <= args.seed <= SEED_MAX:
        return refuse(f"--seed must be between 0 and {SEED_MAX}")
    json_path = None
    if args.json_path:
        from gamelab.paths import InsideRepoError, ensure_outside_repo
        try:
            json_path = ensure_outside_repo(Path(args.json_path).expanduser())
        except InsideRepoError as e:
            return refuse(str(e).splitlines()[0])
    use_hotupdate_pack()
    from gamelab import packs
    from gamelab.paths import work_dir
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    runner = Runner(new_loaded)
    multi = args.fields == "multi"
    modes = multi_groups_by_mode(runner.lua) if multi else groups_by_mode(runner.lua)
    wanted = sorted(set(args.mode))
    missing = [m for m in wanted if m not in modes]
    if missing:
        return refuse(f"no {'multi' if multi else 'single'}-field group for mode {', '.join(map(str, missing))}")
    n = None if args.all else (args.per_mode or 3)
    chosen = {m: sample(modes[m], n) for m in (wanted or modes)}
    if multi:
        results = run_modes(runner, chosen, args.seed, pending=not args.no_pending,
                            a=attempt_a_multi, b=attempt_b_multi)
    else:
        results = run_modes(runner, chosen, args.seed, pending=not args.no_pending)
    lines = [f"pack: {packs.manifest_hash(work_dir())}", f"seed: {args.seed}",
             "opponent: the engine's own waves, or a synthetic mirror team where those give no enemy; "
             "this is acceptance, not parity"] + (summary(results, "multi-field") if multi else summary(results))
    print("\n".join(lines))
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(json_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"lines": lines, "results": {str(m): gs for m, gs in results.items()}}, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
