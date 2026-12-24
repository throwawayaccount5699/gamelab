"""Check gamelab.sim.rules_dodge against the game's own engine: every Skill:CheckDodge call, draws included.

Why: dodge draws from the battle RNG, so a port that draws a different number of times shifts every later draw.
RECORDER wraps the default `ed.Skill.CheckDodge` and records the skill's PlusRatio, PlusAttr, basic flag and NoDodge,
the caster's blind flag and HIT, the target's DODG and influenceID, every ed.rand draw made during the call and the
result; each call is replayed through rules_dodge with the same draws and must use exactly as many.

    .venv/bin/python -m tools.check_dodge [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_dodge
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
DODGE_CALLS = {}
local S, R = ed.Skill, ed.rand
local FR = nil
ed.rand = function(...) local r = R(...) if FR then FR.draws[#FR.draws + 1] = r end return r end
local cd = S.CheckDodge
S.CheckDodge = function(self, target, ...)
  local i, c = self.info, self.caster
  local fr = {plus_ratio = i.PlusRatio, plus_attr = i.PlusAttr and true or false, basic = self:IsBasicSkill() and true or false,
    no_dodge = i.NoDodge and true or false, blind = c.buff_effects.blind and true or false, HIT = c.attribs.HIT,
    DODG = target.attribs.DODG, infl = target.influenceID or 0, draws = {},
    own = (target.CheckDodge ~= ed.Unit.CheckDodge) and true or false}
  local outer = FR
  FR = fr
  local out = cd(self, target, ...)
  FR = outer
  fr.out = out and true or false
  if #DODGE_CALLS < 300000 then DODGE_CALLS[#DODGE_CALLS + 1] = fr end
  return out
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay(c):
    if c["own"]:
        return "skipped: the target overrides CheckDodge"
    draws = iter(c.get("draws") or [])
    try:
        got = rules_dodge.skill_dodged(c["plus_ratio"], c["plus_attr"], c["basic"], c["blind"],
                                       lambda: rules_dodge.unit_dodges(c.get("DODG") or 0, c.get("HIT") or 0,
                                                                       draws.__next__, c["no_dodge"], c["infl"]))
    except rules_dodge.Unsupported as e:
        return f"unsupported: {e}"
    except StopIteration:
        return "differ: the port draws more than the engine"
    if next(draws, None) is not None:
        return "differ: the port draws fewer than the engine"
    return "match" if got == c["out"] else f"differ: {got}, engine {c['out']}"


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
                lua.globals().DODGE_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().DODGE_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    notes["dodged"] += c["out"]
                    notes["drew"] += bool(c.get("draws"))
                    notes["chance > 0"] += (c.get("DODG") or 0) > (c.get("HIT") or 0)
                    if not k.startswith("match"):
                        first.setdefault(k[:200], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"CheckDodge: matched {count['match']} of {total} ({count['differ']} differ, {count['skipped']} skipped, "
          f"{count['unsupported']} unsupported); {notes['drew']} drew, {notes['chance > 0']} with DODG above HIT, "
          f"{notes['dodged']} dodged")
    for k, where in list(first.items())[:6]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
