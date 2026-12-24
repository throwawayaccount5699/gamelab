"""Check gamelab.sim.rules_target against the game's own engine: every call of the ported target selectors.

Why: count over everything (AGENTS.md section 5). RECORDER wraps `ed.TargetSelectors[name]` for the names in
rules_target.PORTED and records the candidate's hex and extra hexes, the caster's hex (`skill:GetCasterHexgonPosition()`),
whether the candidate is the caster AI's target, its hp and max HP, and the score the engine returned. Each call is
replayed through rules_target.score and compared exactly.

    .venv/bin/python -m tools.check_targets [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_target
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
TARGET_CALLS, TARGET_DRAWS = {}, nil
local T, R = ed.TargetSelectors, ed.rand
ed.rand = function(...) local r = R(...) if TARGET_DRAWS then TARGET_DRAWS[#TARGET_DRAWS + 1] = r end return r end
for _, name in ipairs(PORTED) do
  local f = T[name]
  T[name] = function(unit, skill, ...)
    local outer, mine = TARGET_DRAWS, {}
    TARGET_DRAWS = mine
    local out = f(unit, skill, ...)
    TARGET_DRAWS = outer  -- draws after this call are not this call's
    if #TARGET_CALLS < 300000 then
      local cp = skill and skill.GetCasterHexgonPosition and skill:GetCasterHexgonPosition()
      local extra = {}
      for i, p in ipairs(unit.extraHexgonPositions or {}) do extra[i] = {p.x, p.y} end
      local ai = skill and skill.caster and skill.caster.ai
      local bd, cube, st = unit.battledata, unit.cubePosition, unit.battleStart_hexgonPosition
      local fr = {name = name, out = out, pos = {unit.hexgonPosition.x, unit.hexgonPosition.y},
        extra = extra, caster = cp and {cp.x, cp.y} or false, hp = unit.hp, HP = unit.attribs.HP,
        is_ai_target = (ai and ai.target == unit) and true or false, mp = unit.mp or false,
        ARM = unit.attribs.ARM or false, ATK = unit.attribs.ATK or false, gs = unit.gs or false, level = unit.level or false,
        cube = cube and {cube[1], cube[2], cube[3]} or false, start = st and {st.x, st.y} or false,
        caster_camp = skill and skill.caster and skill.caster.camp or false,
        is_caster = (skill and skill.caster == unit) and true or false,
        dmg_done = bd and bd:GetDamage() or false, heal_done = bd and bd:GetHeal() or false,
        dmg_taken = bd and bd:GetBearDamage() or false, draws = mine}
      if st then local a, b, c = ed.edcHexToCubeNoTable(st.x, st.y) fr.start_cube = {a, b, c} end
      if name == 'surrounded' or name == 'surrounded_by_ally' then
        local camp = (name == 'surrounded') and -unit.camp or unit.camp
        local around = {}
        for _, u in ipairs(ed.BattleEngine:ForEachAliveUnit(camp)) do
          local p = u.cubePosition
          around[#around + 1] = {p[1], p[2], p[3]}
        end
        fr.around = around
      end
      TARGET_CALLS[#TARGET_CALLS + 1] = fr
    end
    return out
  end
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.globals().PORTED = lua.table_from(rules_target.PORTED)
    lua.execute(RECORDER)
    return lua


def none_if_false(v):
    """The recorder sends Lua nil as false; a real 0 must stay 0 (Lua treats 0 as true)."""
    return None if v is False or v is None else v


def replay(c):
    unit = {"pos": tuple(c["pos"]), "extra": [tuple(p) for p in c.get("extra") or []], "hp": c.get("hp"),
            "attribs": {"HP": c.get("HP"), "ARM": c.get("ARM") or 0, "ATK": c.get("ATK") or 0},
            "mp": c.get("mp") or 0, "gs": none_if_false(c.get("gs")), "level": none_if_false(c.get("level")),
            "cube": tuple(c["cube"]) if c.get("cube") else None, "start": tuple(c["start"]) if c.get("start") else None,
            "dmg_done": c.get("dmg_done") or 0, "heal_done": c.get("heal_done") or 0, "dmg_taken": c.get("dmg_taken") or 0,
            "around": [tuple(p) for p in c.get("around") or []]}
    caster = tuple(c["caster"]) if c.get("caster") else None
    if caster is None and c["name"] in ("nearest", "farthest", "current_target"):
        return "skipped: no caster position"
    if c.get("start_cube") and tuple(c["start_cube"]) != rules_target.oddr_to_cube(*c["start"]):
        return f"differ: start cube {rules_target.oddr_to_cube(*c['start'])!r}, engine {c['start_cube']!r}"
    draws = iter(c.get("draws") or [])
    try:
        got = rules_target.score(c["name"], unit, caster, c["is_ai_target"], c.get("caster_camp") or 0,
                                 c.get("is_caster"), draws.__next__)
    except StopIteration:
        return "differ: the port draws more than the engine"
    if next(draws, None) is not None:
        return "differ: the port draws fewer than the engine"
    return "match" if got == c["out"] else f"differ: {c['name']} {got!r}, engine {c['out']!r}"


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
                lua.globals().TARGET_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().TARGET_CALLS):
                    kind = replay(c)
                    count[c["name"], kind.split(":")[0]] += 1
                    if kind != "match":
                        first.setdefault(kind[:160], (g, seed))
    print(f"{n} battles ran ({failed} failed)")
    for name in rules_target.PORTED:
        m = sum(v for (k, _), v in count.items() if k == name)
        print(f"  {name}: matched {count[name, 'match']} of {m} ({count[name, 'differ']} differ, "
              f"{count[name, 'skipped']} skipped)")
    for kind, where in list(first.items())[:10]:
        print(f"  first {kind} (group, seed {where})")
    return 1 if any(k == "differ" for _, k in count) else 0


if __name__ == "__main__":
    raise SystemExit(main())
