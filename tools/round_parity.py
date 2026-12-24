"""Does the hosted engine round hex positions the way a device does? (LD-6)

Why: on a device, 13 hex helpers in `BattleHexgonUtil` (`BattlePositionToCube`, `CubeRing`, ...) are replaced by
native C++ (`InjectCppMathFunc`, game_base 47175-47244), and the Lua then sets the native rounding to version 1:
`sample_round(x) = floor(x + 0.5 + 1e-8)` (LD-6, READ IN CODE). The host runs the Lua originals, whose `CubeRound`
rounds with `floor(x + 0.5)` (game_base 46236-46966). The two differ for x within 1e-8 below a .5 boundary.

SIM-7: `host.load` now replaces three of the helpers with the native arithmetic (HEX_NATIVE, which no longer calls
`CubeRound`). Both runtimes here load with `native_hex=False`, the Lua originals, so this tool still compares those
with the device rounding; it says nothing about the host's default (SIM-7 measures that against recorded battles).

This tool plays each check battle twice: as the host runs it, and with CubeRound rounding by the native v1 rule
whenever it runs inside one of the 13 injected functions (as a device would; Lua callers of CubeRound outside them
run Lua on a device too). It prints how many battle outputs are identical and, inside the injected functions and
anywhere, how many CubeRound coordinates sit where the two rules differ and how many results v1 changed.

    .venv/bin/python -m tools.round_parity [--every 20] [--seeds 2]

shortcut: only the rounding is modelled; the rest of each native function is ASSUMED to compute as its Lua original.
Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse

from gamelab.sim import host
from gamelab.sim.rng import battle_seeds
from tools import check_hits

INJECTED = ["ConvertCoordinateCubeToOddR", "ConvertCoordinateOddRToCube", "RotationDirToHexgonDir",
            "CalcDistByCoordinateCube", "CalcDistByCoordinateOddR", "CalcOddRByCubeOffset", "OddRToBattlePosition",
            "BattlePositionToCube", "BattlePositionToOddR", "CubeRing", "CubeSpiral", "GetLineHexgons",
            "GetCoordinateRangeByOddR"]  # the InjectCppMathFunc list, game_base 47175-47244

COUNT = """
ROUND_CALLS, ROUND_EDGE = 0, 0
local H, floor = ed.BattleHexgonUtil, math.floor
local f = H.CubeRound
H.CubeRound = function(x, y, z, ...)
  ROUND_CALLS = ROUND_CALLS + 1
  for _, v in ipairs({x, y, z}) do if floor(v + 0.5) ~= floor(v + 0.5 + 1e-8) then ROUND_EDGE = ROUND_EDGE + 1 end end
  return f(x, y, z, ...)
end
"""
DEVICE = """
local H, floor, abs = ed.BattleHexgonUtil, math.floor, math.abs
NATIVE_DEPTH, V1_CALLS, V1_CHANGED, V1_EDGE = 0, 0, 0, 0
for _, k in ipairs(INJECTED) do
  local f = H[k]
  H[k] = function(...)
    NATIVE_DEPTH = NATIVE_DEPTH + 1
    local r = table.pack(f(...))
    NATIVE_DEPTH = NATIVE_DEPTH - 1
    return table.unpack(r, 1, r.n)
  end
end
local lua_round = H.CubeRound
H.CubeRound = function(x, y, z)
  if NATIVE_DEPTH == 0 then return lua_round(x, y, z) end
  V1_CALLS = V1_CALLS + 1
  local function r(v) return floor(v + 0.5 + 1e-8) end  -- native sample_round v1 (LD-6)
  for _, v in ipairs({x, y, z}) do if floor(v + 0.5) ~= r(v) then V1_EDGE = V1_EDGE + 1 end end
  local rx, ry, rz = r(x), r(y), r(z)
  local dx, dy, dz = abs(rx - x), abs(ry - y), abs(rz - z)
  if dx > dy and dx > dz then rx = -ry - rz elseif dy > dz then ry = -rx - rz else rz = -rx - ry end
  local lx, ly, lz = lua_round(x, y, z)
  if lx ~= rx or ly ~= ry or lz ~= rz then V1_CHANGED = V1_CHANGED + 1 end
  return rx, ry, rz
end
"""


def runtime(device):
    """A hosted engine: device=False counts CubeRound inputs at the boundary; True rounds as a device would."""
    lua = host.new_runtime()
    host.load(lua, native_hex=False)
    if device:
        lua.globals().INJECTED = lua.table_from(INJECTED)
        lua.execute(DEVICE)
    else:
        lua.execute(COUNT)
    return lua


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    host_lua, dev_lua = runtime(False), runtime(True)
    totals = {"calls": 0, "edge": 0, "v1": 0, "changed": 0, "v1_edge": 0}

    def drain():
        g, d = host_lua.globals(), dev_lua.globals()
        totals["calls"] += g.ROUND_CALLS
        totals["edge"] += g.ROUND_EDGE
        totals["v1"] += d.V1_CALLS
        totals["changed"] += d.V1_CHANGED
        totals["v1_edge"] += d.V1_EDGE

    gids = check_hits.groups(host_lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    same = differ = result_differs = failed = 0
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                try:
                    x = host.run(host_lua, host.stage(host_lua, g, team, seed=seed))
                    y = host.run(dev_lua, host.stage(dev_lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    drain()
                    host_lua, dev_lua = runtime(False), runtime(True)
                    continue
                if x == y:
                    same += 1
                else:
                    differ += 1
                    result_differs += x["result"] != y["result"]
    drain()
    print(f"battle outputs identical: {same} of {same + differ} ({differ} differ, {result_differs} with a different "
          f"result; {failed} failed)")
    print(f"CubeRound inside injected functions: {totals['v1']} calls, {totals['v1_edge']} coordinates where the two "
          f"rules differ, {totals['changed']} results rounded differently by v1")
    print(f"CubeRound anywhere (host run): {totals['calls']} calls, {totals['edge']} coordinates where the two rules "
          "differ (outside the injected functions a device runs the same Lua)")
    return 1 if differ else 0


if __name__ == "__main__":
    raise SystemExit(main())
