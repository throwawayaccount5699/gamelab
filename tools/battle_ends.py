"""How battles end in the hosted engine: the result against which side still stands and whether time ran out.

Why: the "End conditions" row of docs/sim/rules.md needs a rule counted over every battle, not read from one. The
engine ends a battle through `BattleEngine:OnBattleEnd(result)`, which passes its argument through the mode-specific
`_ReinterpretBattleResult` (READ IN CODE, game_module1 84230-84690). END_HOOK snapshots, at that call, the live
player and enemy units (not field NPCs or carriers), the time left (`time_limit`, from `ed.DefaultBattleTimeLimit`
= 90 s, game_base 37666) and the result proposed; the battle's output gives the final result. BtOutput's own unit
stats cannot answer this: `hpPct` rounds a 1-HP unit down to 0, and after the run every unit reads dead.

    .venv/bin/python -m tools.battle_ends [--every 20] [--seeds 2] [--teams 1-5,6-10,11-15]

Prints one line per (final result, proposed result, player alive, enemy alive, time out) with its count. Needs
WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host
from tools import check_hits

END_HOOK = """
END_SNAP = {}
local E = ed.BattleEngine
local f = E.OnBattleEnd
E.OnBattleEnd = function(self, res, ...)
  local C, p, e = ed.BattleCamp, 0, 0
  for _, u in ipairs(self.unit_list or {}) do
    if u:IsAlive() and not u:IsFieldNpc() and not u:IsUnitCarrier() then
      if u.camp == C.player then p = p + 1 elseif u.camp == C.enemy then e = e + 1 end
    end
  end
  END_SNAP = {p = p, e = e, proposed = res, time_left = self.time_limit}
  return f(self, res, ...)
end
"""
# spread over uint32: ed.rand from seeds 0 and 1 never moves, and small seeds start near 0 (LD-5; rng.battle_seeds)
SEEDS = [2654435761, 1013904226, 3668340011, 2027808452]


def runtime():
    """A plain hosted engine with END_HOOK only (no hit recorders: they would keep every hit of the scan)."""
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(END_HOOK)
    return lua


def classify(lua, out):
    """(final result, proposed result, player alive, enemy alive, time out) for the battle just run."""
    s = lua.globals().END_SNAP
    tl = s["time_left"]
    return out["result"], s["proposed"], (s["p"] or 0) > 0, (s["e"] or 0) > 0, tl is not None and tl <= 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2, choices=range(1, len(SEEDS) + 1))
    ap.add_argument("--teams", default="1-5,6-10,11-15")
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(int(lo), int(hi) + 1)]
             for lo, hi in (r.split("-") for r in a.teams.split(","))]
    names = {v: n.replace("BattleResult_", "") for n, v in host._enums()[".enumx.BattleResult"]}
    tab, failed, n = Counter(), 0, 0
    for team in teams:
        for g in gids:
            for seed in SEEDS[:a.seeds]:
                lua.globals().END_SNAP = lua.table()
                try:
                    out = host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                tab[classify(lua, out)] += 1
    print(f"{n} battles ({failed} failed)")
    for (res, prop, p, e, out), v in sorted(tab.items(), key=lambda kv: -kv[1]):
        print(f"  {names.get(res, res)} (proposed {names.get(prop, prop)}): player alive {p}, enemy alive {e}, "
              f"time out {out}: {v}")


if __name__ == "__main__":
    main()
