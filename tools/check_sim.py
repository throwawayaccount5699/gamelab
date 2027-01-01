"""Every per-call SIM check in one pass: all recorders in one hosted engine, one summary table.

Why: a change to the simulator must be checked against everything already confirmed (AGENTS.md section 6), and
the fourteen checkers each load an engine and replay the same battles. This tool installs all of their recorders
in one runtime (each wraps the function as it finds it, so they chain), plays each check battle once, and replays
every recorded call through the checker's own `replay` function. The counts per check match what each checker
reports on its own (SIM-8: it loads with the native path off, so all its checks run on the Lua-original path search, while
the host's default is the device order), except that a few recorders call engine methods to read their inputs, which other recorders
then also see as real calls (for example GetSupportCoef); those are replayed too.

    .venv/bin/python -m tools.check_sim [--every 20] [--seeds 2]

Prints one row per check: matched, differ, skipped or unsupported. Exit status 1 if anything differs. Needs
WORK/igame (tools.decode_pkg). Nothing is written. Recorded battles are separate: tools.replay_battles.
"""
import argparse
from collections import Counter

from gamelab import luajit
from gamelab.sim import host, rules_target
from gamelab.sim.rng import battle_seeds
from tools import (check_ai, check_cooldowns, check_dodge, check_heal, check_hits, check_lifesteal, check_mana,
                   check_path, check_power, check_resistance, check_shield_gain, check_stagger, check_targets,
                   check_turn_order)

# (Lua table the recorder fills, replay function, how to name the check for one recorded call)
TABLES = [
    ("HITS", check_hits.replay, lambda c: c["stage"]),
    ("CD_CALLS", check_cooldowns.replay, lambda c: "UpdateSkill"),
    ("CD_EVENTS", check_cooldowns.replay_event, lambda c: f"Skill:{c['event'].capitalize()}"),
    ("MANA_CALLS", check_mana.replay, lambda c: f"mana {c['kind']}"),
    ("TARGET_CALLS", check_targets.replay, lambda c: f"selector {c['name']}"),
    ("AI_CALLS", check_ai.replay, lambda c: "Ai:_CompareTargetData"),
    ("SEARCH_CALLS", check_ai.replay_search, lambda c: "Ai:SearchNearestTargetWithSearchPath"),
    ("HEAL_CALLS", check_heal.replay, lambda c: "TakeHeal hp"),
    ("LS_CALLS", check_lifesteal.replay, lambda c: "lifesteal"),
    ("TH_CALLS", check_stagger.replay, lambda c: "CheckThump"),
    ("DODGE_CALLS", check_dodge.replay, lambda c: "CheckDodge"),
    ("SHIELD_CALLS", check_shield_gain.replay, lambda c: "ChangeShieldValue"),
    ("POWER_CALLS", check_power.replay, lambda c: "Skill:Power"),
    ("PATH_CALLS", check_path.replay, lambda c: "AStarPath:Search"),
    ("AISP_CALLS", check_path.replay_ai, lambda c: "Ai:SearchPath"),
]


def runtime():
    lua = host.new_runtime()
    host.load(lua, native_path=False)
    check_hits.install(lua)  # hit stages, buff hooks, whole TakeDamage; defines BUFF_PAUSE
    lua.globals().PORTED = lua.table_from(rules_target.PORTED)
    for code in (check_cooldowns.RECORDER, check_mana.RECORDER, check_targets.RECORDER, check_ai.RECORDER,
                 check_heal.RECORDER, check_lifesteal.RECORDER, check_stagger.RECORDER, check_dodge.RECORDER,
                 check_shield_gain.RECORDER, check_power.RECORDER, check_path.RECORDER, check_resistance.PROBE, check_turn_order.PROBE):
        host.trusted(lua, code)
    return lua


def fresh_tables(lua):
    g = lua.globals()
    for name, _, _ in TABLES:
        g[name] = lua.table()


def counters(lua):
    return check_resistance.counts(lua), check_turn_order.counts(lua)


def kind_of(result):
    if isinstance(result, tuple):  # check_hits.replay returns (kind, detail)
        result = result[0]
    if result.startswith("match"):
        return "match"
    if result.startswith("differ"):
        return "differ"
    return "skipped" if result.startswith("skipped") else "unsupported"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    luajit.may_play = True  # a comparison with the rules in Python; it stores nothing
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed = Counter(), {}, 0, 0
    res_total, order_total = Counter(), Counter()

    def drain(rt):
        r, o = counters(rt)
        res_total.update(r)
        order_total.update(o)

    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                fresh_tables(lua)
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    drain(lua)
                    lua = runtime()
                    continue
                n += 1
                gl = lua.globals()
                for name, replay, label in TABLES:
                    for c in host.to_py(gl[name]):
                        check = label(c)
                        k = kind_of(replay(c))
                        count[check, k] += 1
                        if k == "differ":
                            first.setdefault(check, (g, seed))
    drain(lua)
    print(f"{n} battles ran ({failed} failed)")
    checks = sorted({c for c, _ in count})
    width = max(len(c) for c in checks)
    print(f"{'check':<{width}}  {'matched':>9} {'of':>9} {'differ':>7} {'skipped':>8} {'unsupported':>11}")
    for c in checks:
        total = sum(count[c, k] for k in ("match", "differ", "skipped", "unsupported"))
        print(f"{c:<{width}}  {count[c, 'match']:>9} {total:>9} {count[c, 'differ']:>7} {count[c, 'skipped']:>8} "
              f"{count[c, 'unsupported']:>11}")
    print(f"control resistance: {res_total['calls']} checks, {res_total['resisted']} resisted, "
          f"{res_total['draws']} draws inside")
    ticks = order_total["ok"] + order_total["bad"]
    print(f"turn order: {order_total['ok']} of {ticks} ticks in unit_list order")
    for c, where in first.items():
        print(f"  first differ in {c} (group, seed {where})")
    bad = any(k == "differ" for _, k in count) or res_total["resisted"] or order_total["bad"]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
