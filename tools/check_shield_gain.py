"""Check gamelab.sim.rules_shield against the game's own engine: every Buff:ChangeShieldValue call.

Why: count over everything (AGENTS.md section 5). RECORDER wraps the default `ed.Buff.ChangeShieldValue` and records
the value, the cap flag, the buff's shield and shield_max before, the owner's GetSupportCoef(caster, "shield"), the
owner's ONLYSHIELD and unshield, the caster's ONLYADDSHIELD, whether the buff has a ShieldType, whether the caster is
a commander, and the buff's shield and shield_max after; each call is replayed through rules_shield.change_shield.

    .venv/bin/python -m tools.check_shield_gain [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_shield
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
SHIELD_CALLS = {}
BUFF_PAUSE = false
local B = ed.Buff
local f = B.ChangeShieldValue
B.ChangeShieldValue = function(self, v, cap, ...)
  local o, c = self.owner, self.caster
  local fr = {v = v or false, cap = cap and true or false, shield = self.shield or 0, shield_max = self.shield_max or 0,
    support = (o and c) and o:GetSupportCoef(c, 'shield') or false, only_shield = o and o.attribs.ONLYSHIELD or false,
    only_add = c and c.attribs.ONLYADDSHIELD or false, unshield = (o and o.buff_effects.unshield) and true or false,
    has_type = self.info.ShieldType ~= nil, commander = (c and c.what == 'BattleCommanderUnit') and true or false,
    no_caster = c == nil}
  local r = table.pack(f(self, v, cap, ...))
  fr.shield_after, fr.max_after = self.shield or 0, self.shield_max or 0
  if #SHIELD_CALLS < 300000 then SHIELD_CALLS[#SHIELD_CALLS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay(c):
    if c["commander"]:
        return "skipped: commander caster"
    if c["no_caster"]:
        return "skipped: no caster"
    v = None if c["v"] is False else c["v"]  # the recorder sends Lua nil as false; 0 is a real change
    got = rules_shield.change_shield(v, c["cap"], c["shield"], c["shield_max"], c["support"],
                                     c.get("only_shield") or 0, c.get("only_add") or 0, c["unshield"], c["has_type"])
    want = (c["shield_after"], c["max_after"])
    if got is None:
        return "match" if want == (c["shield"], c["shield_max"]) else f"differ: no change, engine {want!r}"
    return "match" if got[:2] == want else f"differ: {got[:2]!r}, engine {want!r} (in {c})"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed, notes = Counter(), {}, 0, 0, Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().SHIELD_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().SHIELD_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    notes["capped"] += c["cap"]
                    notes["support != 1"] += c["support"] not in (1, False)
                    if not k.startswith("match"):
                        first.setdefault(k[:220], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"ChangeShieldValue: matched {count['match']} of {total} ({count['differ']} differ, {count['skipped']} "
          f"skipped); {notes['capped']} in cap mode, {notes['support != 1']} with a shield coefficient other than 1")
    for k, where in list(first.items())[:6]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
