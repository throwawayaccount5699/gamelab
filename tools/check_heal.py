"""Check gamelab.sim.rules_heal against the game's own engine: every Unit:TakeHeal(v, "hp") call.

Why: count over everything (AGENTS.md section 5). RECORDER wraps the default `ed.Unit.TakeHeal` for kind "hp" on a
live unit, records the heal, the unit's heal coefficient (its own GetSupportCoef(caster)), hp, unheal, the caster's
onlycureself, whether any buff on either unit overrides a heal hook or the caster is a commander, and the first
value passed to the unit's SetHp during the call, with the unit's hp at that moment (the heal event TakeHeal fires
first can heal it again); each call is replayed through rules_heal.take_heal_hp.

    .venv/bin/python -m tools.check_heal [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_heal
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
HEAL_CALLS = {}
local U, B = ed.Unit, ed.Buff
local HOOKS = {'MakeHealMulti', 'MakeHealDivision', 'OnHealMulti', 'OnHealDivision'}
local function overridden(u)
  if not u then return false end
  for _, b in ipairs(u.buff_list or {}) do
    if not b.isRemoved then for _, k in ipairs(HOOKS) do if b[k] ~= B[k] then return k, b.info and b.info.ID end end end
  end
  return false
end
-- The loaded hero or skill script function f is, or wraps (ed.override's first upvalue), as "script.function"; "?"
-- when none is (a unit class's own method). Only for the breakdown tools.check_heal prints.
local function hook_owner(f)
  local cands = {f}
  if type(f) == 'function' then
    local _, n = debug.getupvalue(f, 1)
    if type(n) == 'function' then cands[2] = n end
  end
  local found = {}
  for _, reg in ipairs({ed.battlehero or {}, ed.battleSkill or {}}) do
    for name, m in pairs(reg) do
      if type(m) == 'table' then
        for k, v in pairs(m) do
          for _, c in ipairs(cands) do if v == c then found[#found + 1] = name .. '.' .. tostring(k) end end
        end
      end
    end
  end
  table.sort(found)
  return found[1] or '?'
end
-- ed.override(orig, new) (game_base 53966-53986) returns a closure with two upvalues: new, then orig. True when f
-- is exactly one such closure over `default` and the script's function `fn`.
local function only_wrapper(f, default, fn)
  if type(f) ~= 'function' then return false end
  local _, new = debug.getupvalue(f, 1)
  local _, orig = debug.getupvalue(f, 2)
  return new == fn and orig == default and debug.getupvalue(f, 3) == nil
end
-- The unit's own SetHp, when it is one of the ported wrappers (a single ed.override closure over the default):
-- 'sk' (Heroes/sk.lua SetHp 811-826, installed 2762-2765) or 'wheel_1852' (SkillScripts/wheel_1852.lua SetHp
-- 103-128, installed on the camp's parasite hero, 70-77). nil otherwise.
local function ported_sethp(u)
  local h, s = ed.battlehero and ed.battlehero.sk, ed.battleSkill and ed.battleSkill.wheel_1852
  if h and h.SetHp and only_wrapper(u.SetHp, U.SetHp, h.SetHp) then return 'sk' end
  if s and s.SetHp and only_wrapper(u.SetHp, U.SetHp, s.SetHp) then return 'wheel_1852' end
  return nil
end
PORTED_SETHP = ported_sethp
local WATCH = nil
local sethp = U.SetHp
U.SetHp = function(self, v, ...)
  if WATCH and WATCH.unit == self and WATCH.frame.arg == nil then WATCH.frame.arg, WATCH.frame.hp_at = v, self.hp
    WATCH.frame.cantdie = (self.ult_cantdie and self.resurrection == 1) and true or false end
  return sethp(self, v, ...)
end
local th = U.TakeHeal
U.TakeHeal = function(self, value, kind, caster, ...)
  if (kind ~= nil and kind ~= 'hp') or not self:IsAlive() then return th(self, value, kind, caster, ...) end
  local fx, cfx = self.buff_effects or {}, caster and caster.buff_effects or {}
  local o1, id1 = overridden(self)
  local o2, id2 = false, nil
  if not o1 then o2, id2 = overridden(caster) end
  local fr = {value = value, hp = self.hp, support = self:GetSupportCoef(caster), unheal = fx.unheal and true or false,
    only_self = cfx.onlycureself and true or false, self_heal = (caster == self) and true or false,
    over = o1 or o2 or false, over_id = id1 or id2 or 0, over_side = o1 and 'unit' or 'caster',
    commander = (caster and caster.what == 'BattleCommanderUnit') and true or false,
    own_sethp = (self.SetHp ~= U.SetHp) and true or false,
    own_owner = (self.SetHp ~= U.SetHp) and hook_owner(self.SetHp) or '', own_ported = ported_sethp(self) or ''}
  local outer = WATCH
  WATCH = {unit = self, frame = fr}
  local r = table.pack(th(self, value, kind, caster, ...))
  WATCH = outer
  if #HEAL_CALLS < 300000 then HEAL_CALLS[#HEAL_CALLS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    host.trusted(lua, RECORDER)
    return lua


MUTATE = False


def replay(c):
    if c["over"]:
        return f"skipped: a buff overrides {c['over']}"
    if c["commander"]:
        return "skipped: commander caster"
    if c["own_sethp"] and not c["own_ported"]:
        return "skipped: the unit overrides SetHp"
    # hp at the SetHp call: the heal event TakeHeal fires just before it can heal the unit again (nested TakeHeal)
    hp = c.get("hp_at", c["hp"])
    # sk's SetHp floors a negative value at 1 while its ult_cantdie and resurrection are set (field read at the call);
    # wheel_1852's only has side effects. Stripping the field (MUTATE) is the mutation check.
    cantdie = c["own_ported"] == "sk" and c.get("cantdie") and not MUTATE
    want = rules_heal.take_heal_hp(c["value"], hp, c["support"], c["unheal"], c["only_self"], c["self_heal"], cantdie)
    got = c.get("arg")
    if want is None or got is None:
        return "match" if want is None and got is None else f"differ: {want!r}, engine {got!r}"
    return "match" if want == got else f"differ: SetHp {want!r}, engine {got!r}"


# --probe sk: wraps TakeHeal on units whose SetHp is sk's wrapper (the first 3 per battle) to set ult_cantdie and
# resurrection = 1 and heal -(hp*10 + 1000), so the floor at 1 (Heroes/sk.lua SetHp 811-826) is reached. Every
# other number is still the engine's own. A plain run never has cantdie set during a heal.
PROBE = r"""
PROBED = 0
local U = ed.Unit
local inner = U.TakeHeal
U.TakeHeal = function(self, value, kind, caster, ...)
  if PROBED < 3 and (kind == nil or kind == 'hp') and self:IsAlive() and PORTED_SETHP(self) == 'sk' then
    PROBED = PROBED + 1
    self.ult_cantdie, self.resurrection = true, 1
    value = -(self.hp * 10 + 1000)
  end
  return inner(self, value, kind, caster, ...)
end
"""


def probe(a):
    """Forced-state run: every sk call with cantdie set is replayed, with and without the field."""
    global MUTATE
    lua = runtime()
    lua.execute(PROBE)
    gids = check_hits.groups(lua, a.every)[:40]
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    tally = Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(1):
                lua.globals().HEAL_CALLS = lua.table()
                lua.globals().PROBED = 0
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    tally["failed"] += 1
                    lua = runtime()
                    lua.execute(PROBE)
                    continue
                for c in host.to_py(lua.globals().HEAL_CALLS):
                    if c["own_ported"] != "sk" or not c.get("cantdie") or c.get("arg") is None:
                        continue
                    tally["forced calls"] += 1
                    tally["engine passed 1"] += c["arg"] == 1
                    for MUTATE in (False, True):
                        tally["mutated " * MUTATE + replay(c).split(":")[0]] += 1
    MUTATE = False
    print(f"--probe sk: {tally['forced calls']} calls with cantdie set ({tally['engine passed 1']} floored to 1 by the engine, "
          f"{tally['failed']} battles failed): {tally['match']} match, {tally['differ']} differ; "
          f"field stripped: {tally['mutated match']} match, {tally['mutated differ']} differ")
    return 1 if tally["differ"] or not tally["forced calls"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--mutate", action="store_true", help="strip the recorded cantdie field (makes calls differ under --probe sk, none on a plain run)")
    ap.add_argument("--probe", choices=["sk"], help="force sk units into cantdie and heal them a negative value")
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    global MUTATE
    MUTATE = a.mutate
    if a.probe:
        return probe(a)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed, notes = Counter(), {}, 0, 0, Counter()
    by_buff, by_unit = Counter(), Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().HEAL_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().HEAL_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    if k.startswith("skipped"):
                        notes[k] += 1
                        if c["over"]:
                            by_buff[c["over_id"], c["over"], c["over_side"]] += 1
                        elif c["own_sethp"]:
                            by_unit[c["own_owner"]] += 1
                    notes["support != 1"] += c["support"] != 1
                    notes[f"ported SetHp wrapper {c['own_ported']}"] += bool(c["own_ported"]) and k == "match"
                    notes["refused"] += k == "match" and c.get("arg") is None
                    if k.startswith("differ"):
                        first.setdefault(k[:200], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"TakeHeal hp: matched {count['match']} of {total} ({count['differ']} differ, {count['skipped']} skipped; "
          f"{notes['support != 1']} with a heal coefficient other than 1, {notes['refused']} refused)")
    for k, v in notes.items():
        if k.startswith("skipped") or (k.startswith("ported") and v):
            print(f"  {k}: {v}")
    if by_buff:
        print("  skipped for a buff override, by (buff ID, hook, whose buff):",
              ", ".join(f"{i} {k} {side} {v}" for (i, k, side), v in by_buff.most_common()))
    if by_unit:
        print("  skipped for a unit SetHp override, by script function:",
              ", ".join(f"{u} {v}" for u, v in by_unit.most_common()))
    for k, where in list(first.items())[:8]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
