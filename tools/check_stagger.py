"""Check gamelab.sim.rules_stagger against the game's own engine: every Unit:CheckThump call.

Why: count over everything (AGENTS.md section 5). RECORDER wraps the default `ed.Unit.CheckThump` and records the
hit's lost HP, the unit's max HP, its current skill's ThumpCondition, its thumpResistanceLevel and influenceID,
multi-damaged state, Birth/Fall state and uncontrollable flag, and whether the engine called Unit:Thump; each call is
replayed through rules_stagger.staggers.

    .venv/bin/python -m tools.check_stagger [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_stagger
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
TH_CALLS = {}
local U = ed.Unit
local FR = nil
local th = U.Thump
U.Thump = function(self, ...) if FR and FR.unit == self then FR.thumped = true end return th(self, ...) end
local ct = U.CheckThump
U.CheckThump = function(self, lost, src, ...)
  local cs = self.current_skill
  local fr = {unit = self, lost = lost, HP = self.attribs.HP, tc = cs and cs.info and cs.info.ThumpCondition or false,
    lvl = self.thumpResistanceLevel or 0, infl = self.influenceID or 0, multi = self.multiDamaged_state and true or false,
    birthfall = (self.state == ed.emUnitState_Birth or self.state == ed.emUnitState_Fall) and true or false,
    unctrl = self.buff_effects.uncontrollable and true or false, thumped = false}
  local outer = FR
  FR = fr
  local r = table.pack(ct(self, lost, src, ...))
  FR = outer
  fr.unit = nil
  if #TH_CALLS < 300000 then TH_CALLS[#TH_CALLS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay(c):
    try:
        got = rules_stagger.staggers(c["lost"], c["HP"], c.get("tc") or None, c["lvl"], c["multi"], c["birthfall"],
                                     c["unctrl"], c["infl"])
    except rules_stagger.Unsupported as e:
        return f"unsupported: {e}"
    return "match" if got == c["thumped"] else f"differ: predicted {got}, engine {c['thumped']} ({c})"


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
                lua.globals().TH_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().TH_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    notes["staggered"] += c["thumped"]
                    notes["skill threshold"] += bool(c.get("tc"))
                    notes["resistance level > 0"] += c["lvl"] > 0
                    if not k.startswith("match"):
                        first.setdefault(k[:220], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"CheckThump: matched {count['match']} of {total} ({count['differ']} differ, {count['unsupported']} "
          f"unsupported); {notes['staggered']} staggered, {notes['skill threshold']} with a skill ThumpCondition, "
          f"{notes['resistance level > 0']} with resistance level above 0")
    for k, where in list(first.items())[:6]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
