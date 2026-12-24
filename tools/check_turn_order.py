"""Turn order in the hosted engine: within a tick, do units act in `unit_list` order? (SIM-1, "Turn order")

Why: the battle is real time in fixed 0.125 s ticks, not turns; inside a tick `BattleEngine:Tick` calls each entity's
Update in list order (IMPORTED spec, combat_formulas.md section 11; READ IN CODE, game_module1 Tick). So the order in
which units act within a tick is their order in `unit_list`, with no initiative or speed sort; speed only drains
cooldowns faster (rules_time). PROBE records, for every tick, `unit_list` at the start and the order of the
`Unit:Update` calls during it, and counts ticks whose updates follow that list order (units added during the tick,
such as summons, are ignored). It also counts ticks with at least two updates, so the check is not vacuous.

    .venv/bin/python -m tools.check_turn_order [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse

from gamelab.sim import host
from gamelab.sim.rng import battle_seeds
from tools import check_hits

PROBE = """
ORDER_OK, ORDER_BAD, ORDER_MULTI, ORDER_UPDATES = 0, 0, 0, 0
local E, U = ed.BattleEngine, ed.Unit
local SEEN = nil
local tick = E.Tick
E.Tick = function(self, ...)
  local pos = {}
  for i, u in ipairs(self.unit_list or {}) do pos[u] = i end
  SEEN = {}
  local r = table.pack(tick(self, ...))
  local last, ok = 0, true
  for _, u in ipairs(SEEN) do
    local p = pos[u]
    if p then if p < last then ok = false end last = p end
  end
  if ok then ORDER_OK = ORDER_OK + 1 else ORDER_BAD = ORDER_BAD + 1 end
  if #SEEN >= 2 then ORDER_MULTI = ORDER_MULTI + 1 end
  ORDER_UPDATES = ORDER_UPDATES + #SEEN
  SEEN = nil
  return table.unpack(r, 1, r.n)
end
local upd = U.Update
U.Update = function(self, ...) if SEEN then SEEN[#SEEN + 1] = self end return upd(self, ...) end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(PROBE)
    return lua


def counts(lua):
    g = lua.globals()
    return {"ok": g.ORDER_OK, "bad": g.ORDER_BAD, "multi": g.ORDER_MULTI, "updates": g.ORDER_UPDATES}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    total = {"ok": 0, "bad": 0, "multi": 0, "updates": 0}
    n = failed = 0
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                    n += 1
                except (RuntimeError, ValueError):
                    failed += 1
                    for k, v in counts(lua).items():
                        total[k] += v
                    lua = runtime()
    for k, v in counts(lua).items():
        total[k] += v
    ticks = total["ok"] + total["bad"]
    print(f"{n} battles ({failed} failed); ticks whose unit updates follow unit_list order: {total['ok']} of {ticks} "
          f"({total['bad']} out of order); {total['multi']} ticks with 2 or more updates, "
          f"{total['updates']} unit updates")
    return 1 if total["bad"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
