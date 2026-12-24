"""Check gamelab.sim.rules_lifesteal against the game's own engine: every Skill:TakeEffectOn hit.

Why: count over everything (AGENTS.md section 5). RECORDER wraps the default `ed.Skill.TakeEffectOn` and, inside
each call, records the target's `lost` (from its Unit:TakeDamage result), the caster's LFS, the skill's
GetSkillLfsRatio() and every heal the caster gives itself (`TakeHeal(v, "hp", caster)` on the caster). The heal
rules_lifesteal expects must be among those self-heals; no lifesteal expected is a match whatever else heals.

    .venv/bin/python -m tools.check_lifesteal [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_lifesteal
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
LS_CALLS = {}
local U, S = ed.Unit, ed.Skill
local FRAME = nil
local td = U.TakeDamage
U.TakeDamage = function(self, ...)
  local out = td(self, ...)
  if FRAME and self == FRAME.target and out then FRAME.lost = out.lost end
  return out
end
local th = U.TakeHeal
U.TakeHeal = function(self, value, kind, caster, ...)
  if FRAME and self == FRAME.caster and caster == self and (kind == nil or kind == 'hp') then
    FRAME.heals[#FRAME.heals + 1] = value
  end
  return th(self, value, kind, caster, ...)
end
local teo = S.TakeEffectOn
S.TakeEffectOn = function(self, target, ...)
  local c = self.caster
  local fr = {target = target, caster = c, heals = {}, lfs = c and c.attribs.LFS or false,
              ratio = self:GetSkillLfsRatio()}
  local outer = FRAME
  FRAME = fr
  local r = table.pack(teo(self, target, ...))
  FRAME = outer
  fr.target, fr.caster = nil, nil
  if #LS_CALLS < 300000 then LS_CALLS[#LS_CALLS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay(c):
    want = rules_lifesteal.lifesteal(c.get("lost"), c.get("lfs") or 0, c["ratio"])
    heals = c.get("heals") or []
    if want is None:
        return "match (none expected)"
    return "match" if want in heals else f"differ: expected {want!r}, self-heals {heals[:4]!r}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed = Counter(), {}, 0, 0
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().LS_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().LS_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    if k.startswith("differ"):
                        first.setdefault(k[:200], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"TakeEffectOn: {total} hits; lifesteal expected and found {count['match']}, none expected "
          f"{count['match (none expected)']}, differ {count['differ']}")
    for k, where in list(first.items())[:8]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
