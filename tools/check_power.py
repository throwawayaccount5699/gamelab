"""Check rules_hit.power against the game's own engine: every Skill:Power call.

Why: the "Skill power" row of docs/sim/rules.md was READ IN CODE only. RECORDER wraps the default `ed.Skill.Power`
and records the skill row's PlusRatio, PlusAttr (nil, "" or a name), PlusAttrUnit and basic flag, the caster's, the
hit target's and the skill target's PlusAttr attribute and level, the camp team ATK for TeamATK, and the result; each
call is replayed through rules_hit.power with the unit PlusAttrUnit picks.

    .venv/bin/python -m tools.check_power [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_hit
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
POWER_CALLS = {}
local S = ed.Skill
local f = S.Power
S.Power = function(self, a1, target, ...)
  local i, c = self.info, self.caster
  local pa = i.PlusAttr
  local function u(x) if not x then return false end return {attr = (pa and pa ~= '' and x.attribs[pa]) or false, level = x.level or false} end
  local fr = {ratio = i.PlusRatio or false, plus_attr = (pa == nil) and '<nil>' or pa, unit_sel = i.PlusAttrUnit or false,
    basic = self:IsBasicSkill() and true or false, caster = u(c), target = u(target), skill_target = u(self.target),
    team_atk = (pa == 'TeamATK') and ed.BattleEngine:GetCampTeamAttribute(c.camp, 'ATK') or false}
  local out = f(self, a1, target, ...)
  fr.out = out
  if #POWER_CALLS < 300000 then POWER_CALLS[#POWER_CALLS + 1] = fr end
  return out
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay(c):
    sel = c.get("unit_sel")
    unit = c["caster"]
    if sel == "target":
        unit = c["target"]
    elif sel == "skillTarget" and c.get("skill_target"):
        unit = c["skill_target"]
    pa = None if c["plus_attr"] == "<nil>" else c["plus_attr"]
    u = {"attribs": {pa: unit["attr"] or 0} if pa else {}, "level": unit.get("level") or 0}
    got = rules_hit.power(c.get("ratio") or 0, pa, u, c["basic"], c.get("team_atk") or None)
    return "match" if got == c["out"] else f"differ: {got!r}, engine {c['out']!r} (PlusAttr {c['plus_attr']!r})"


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
                lua.globals().POWER_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().POWER_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    notes[f"PlusAttrUnit {c.get('unit_sel') or 'caster'}"] += 1
                    notes[f"PlusAttr {'nil' if c['plus_attr'] == '<nil>' else 'empty' if c['plus_attr'] == '' else 'TeamATK' if c['plus_attr'] == 'TeamATK' else 'named'}"] += 1
                    if k != "match":
                        first.setdefault(k[:200], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"Skill:Power: matched {count['match']} of {total} ({count['differ']} differ); {dict(notes)}")
    for k, where in list(first.items())[:8]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
