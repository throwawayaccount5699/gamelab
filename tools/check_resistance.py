"""Does anything ever resist a control effect in the hosted engine? (SIM-1, "Status effects")

Why: `Buff:CheckResistance` (game_module1 112778-112829) asks the buff owner's `Unit:CheckResistance(caster)`
(game_module1 145307-145335), and the stagger check (`CheckThump`) uses the same method. In the decompiled iOS 1.8.21
scripts that method computes `|PRFC - level| * 0.2` through `ed.fixProbability` when the caster's PRFC is below the
target's level, then returns false whatever it computed: no draw, no resistance. This tool counts, over the check
battles, every default `Unit:CheckResistance` call, how many returned true, how many computed a probability first,
and how many `ed.rand` draws happened inside, so the reading is measured rather than trusted to the decompiler.

    .venv/bin/python -m tools.check_resistance [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse

from gamelab.sim import host
from gamelab.sim.rng import battle_seeds
from tools import check_hits

PROBE = """
RES = {calls = 0, resisted = 0, draws = 0, computed = 0, buff_calls = 0}
local U, B, R = ed.Unit, ed.Buff, ed.rand
local DEPTH = 0
ed.rand = function(...) if DEPTH > 0 then RES.draws = RES.draws + 1 end return R(...) end
local f = U.CheckResistance
U.CheckResistance = function(self, src, ...)
  DEPTH = DEPTH + 1
  local out = f(self, src, ...)
  DEPTH = DEPTH - 1
  RES.calls = RES.calls + 1
  if out then RES.resisted = RES.resisted + 1 end
  if src and src.attribs and (src.attribs.PRFC or 0) - self:GetLevel() < 0 then RES.computed = RES.computed + 1 end
  return out
end
local bc = B.CheckResistance
B.CheckResistance = function(self, ...) RES.buff_calls = RES.buff_calls + 1 return bc(self, ...) end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(PROBE)
    return lua


def counts(lua):
    return host.to_py(lua.globals().RES)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    total = {"calls": 0, "resisted": 0, "draws": 0, "computed": 0, "buff_calls": 0}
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
    print(f"{n} battles ({failed} failed); Unit:CheckResistance calls {total['calls']}, resisted {total['resisted']}, "
          f"with a probability computed first {total['computed']}, ed.rand draws inside {total['draws']}; "
          f"Buff:CheckResistance calls {total['buff_calls']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
