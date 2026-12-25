"""Check gamelab.sim.rules_mana against the game's own engine: every Skill:VictimGainMp call and every cast cost.

Why: count over everything (AGENTS.md section 5). RECORDER wraps the default `ed.Skill.VictimGainMp` and
`ed.Skill.Start` in the hosted engine. For a hit it records the caster's and victim's inputs (the victim's own
GetVictimMPCoef() value, as the engine computes it) and the mana the engine then gives the victim (its first SetMp in
the call, minus its mana at that moment). For a cast it records the caster's mana and the value Start passes to
SetMp. Each is replayed through rules_mana and compared bit for bit. Units whose hero script overrides SetMp
(flowermelee, for one, passes 0) are replayed through the port in rules_mana.own_set_mp; only SetMp overrides that
are not ported are skipped. `--probe zero-cast` forces a nonzero mana and cost on "zero" casters (see PROBE).

    .venv/bin/python -m tools.check_mana [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_mana
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
MANA_CALLS = {}
local U, S = ed.Unit, ed.Skill
local WATCH = nil  -- {unit = u, frame = fr}: the first SetMp on that unit during the call
local setmp = U.SetMp
local function own_setmp(u) return u.SetMp ~= nil and u.SetMp ~= U.SetMp end  -- a hero script handles its mana
-- The loaded hero or skill script function f is, or wraps (ed.override's first upvalue), as "script.function"; "?"
-- when none is. Only for the breakdown tools.check_mana prints.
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
-- ed.override(orig, new) (game_base 53966-53986) returns a closure with two upvalues: new, then orig. True when f is
-- exactly one such closure over `default`.
local function only_wrapper(f, default, fn)
  if type(f) ~= 'function' then return false end
  local _, new = debug.getupvalue(f, 1)
  local _, orig = debug.getupvalue(f, 2)
  return (fn == nil or new == fn) and type(new) == 'function' and orig == default and debug.getupvalue(f, 3) == nil
end
-- The unit's own SetMp, when it is one the port models: 'zero' (one of the nine goblin / flower / hj hero scripts below:
-- a single ed.override closure over the default that passes 0 whatever the value, decompiled Heroes/*.lua SetMp:
-- goblinarcherarrow 98-106, goblinmeleebar 136-144, goblinarcherbullet 133-141, goblinmagemage 168-176,
-- goblinmeleeaxe 122-130, goblinmagesupport 212-220, flowermelee 471-479, hjwarriorelite 704-712 (installed 727-733 only
-- for name hjwarrior), hjhunterelite 78-86 (720-726, hjhunter)) or 'none' (a BattleObjectUnit's class SetMp, an
-- empty function, game_module1 148264-148267: the default is never called). '' otherwise.
local ZERO = {'goblinarcherarrow', 'goblinmeleebar', 'goblinarcherbullet', 'goblinmagemage', 'goblinmeleeaxe',
              'goblinmagesupport', 'flowermelee', 'hjwarriorelite', 'hjhunterelite'}
local function ported(u)
  if not own_setmp(u) then return '' end
  for _, n in ipairs(ZERO) do
    local h = ed.battlehero and ed.battlehero[n]
    if h and h.SetMp and only_wrapper(u.SetMp, U.SetMp, h.SetMp) then return 'zero' end
  end
  if u.what == 'BattleObjectUnit' and ed.BattleObjectUnit and rawequal(u.SetMp, ed.BattleObjectUnit.SetMp) then return 'none' end
  return ''
end
PORTED_SETMP = ported
local function owner(u) return own_setmp(u) and hook_owner(u.SetMp) or '' end
local function single(u) return own_setmp(u) and only_wrapper(u.SetMp, U.SetMp) or false end
U.SetMp = function(self, v, ...)
  if WATCH and WATCH.unit == self and WATCH.frame.arg == nil then WATCH.frame.arg, WATCH.frame.mp_at = v, self.mp end
  return setmp(self, v, ...)
end
local function push(fr) if #MANA_CALLS < 300000 then MANA_CALLS[#MANA_CALLS + 1] = fr end end
local vg = S.VictimGainMp
S.VictimGainMp = function(self, victim, lost, ...)
  local c, E = self.caster, ed.BattleEngine
  local ca, va = c.attribs, victim.attribs
  local fr = {kind = 'victim', lost = lost, VictimMP = self.info.VictimMP or false,
    caster = {camp = c.camp, ATK = ca.ATK, MpD = ca.MpD, useSkillAttribs = c.useSkillAttribs and true or false,
              modeLevelSuppressCoef = c.modeLevelSuppressCoef or 0},
    victim = {camp = victim.camp, addMpCoef = victim.addMpCoef, victim_mp_coef = victim:GetVictimMPCoef(),
              MpP = va.MpP, AllMpRatio = va.AllMpRatio, VictimMpRatio = va.VictimMpRatio,
              influenceID = victim.influenceID or 0},
    ctx = {nonrandom = E:IsNonrandomPattern() and true or false}, alive = victim:IsAlive() and true or false,
    own_setmp = own_setmp(victim), own_owner = owner(victim), single = single(victim), ported = ported(victim)}
  local k = c.modeLevelSuppressCoef
  if k and k ~= 0 then fr.ctx.ep_suppress = ed.getEpLevelSuppressCoefAToB(c, victim, k, 0.01) end
  local outer = WATCH
  WATCH = {unit = victim, frame = fr}
  local r = table.pack(vg(self, victim, lost, ...))
  WATCH = outer
  push(fr)
  return table.unpack(r, 1, r.n)
end
local th = U.TakeHeal
U.TakeHeal = function(self, value, kind, caster, ...)
  if kind ~= 'mp' or not self:IsAlive() then return th(self, value, kind, caster, ...) end
  BUFF_PAUSE = true
  local s = self:GetSupportCoef(caster, 'mp')
  BUFF_PAUSE = false
  local fx = self.buff_effects or {}
  local fr = {kind = 'take_mp', value = value, AllMpRatio = self.attribs.AllMpRatio, support = s,
              group = ed.BattleEngine:GetBattleGroupId(), uncontrollable = fx.uncontrollable and true or false,
              from_other = (caster ~= nil and caster ~= self) and true or false, own_setmp = own_setmp(self),
              own_owner = owner(self), single = single(self), ported = ported(self)}
  local outer = WATCH
  WATCH = {unit = self, frame = fr}
  local r = table.pack(th(self, value, kind, caster, ...))
  WATCH = outer
  push(fr)
  return table.unpack(r, 1, r.n)
end
local st = S.Start
S.Start = function(self, ...)
  local fr = {kind = 'cast', cost = self.info.CostMP or 0, own_setmp = own_setmp(self.caster),
        own_owner = owner(self.caster), single = single(self.caster), ported = ported(self.caster)}
  local outer = WATCH
  WATCH = {unit = self.caster, frame = fr}
  local r = table.pack(st(self, ...))
  WATCH = outer
  push(fr)
  return table.unpack(r, 1, r.n)
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute("BUFF_PAUSE = false")
    host.trusted(lua, RECORDER)
    return lua


MUTATE = False


def replay(c):
    """-> "match", "skipped: ...", "unsupported: ..." or "differ: ..."."""
    kind = "" if MUTATE else (c.get("ported") or "")  # MUTATE strips the recorded field (the mutation check)
    if c.get("own_setmp") and not c.get("ported"):
        return "skipped: the unit overrides SetMp (a hero script handles its mana)"
    if kind == "none":  # satisfied by construction: the recorder hooks only the default SetMp, which an empty SetMp never
        # reaches, so arg is always None here (READ IN CODE, not measured; --mutate only shows the stripped port expects a call)
        # the unit's SetMp is empty: nothing reaches the default, whatever the call computes
        return "match" if c.get("arg") is None else f"differ: {c['kind']} SetMp reached the default ({c['arg']!r})"
    if c["kind"] == "take_mp":
        d = rules_mana.take_mp(c["value"], {"AllMpRatio": c.get("AllMpRatio")}, c["support"], c["group"],
                               c["uncontrollable"], c["from_other"])
        engine = c.get("arg")
        want = None if d is None else rules_mana.own_set_mp(kind, c["mp_at"] + d)
    elif c["kind"] == "cast":
        if c.get("arg") is None and not c.get("ported"):
            return "skipped: Start made no SetMp on its caster"
        # mp_at is missing when the engine made no SetMp: the stripped port then expects one and differs
        engine, want = c.get("arg"), rules_mana.own_set_mp(kind, rules_mana.cast_cost(c.get("mp_at", 0), c["cost"]))
        if want is not None and engine is not None and want == engine:
            return "match"
        return f"differ: cast {want!r}, engine {engine!r}"
    else:
        try:
            gain = rules_mana.victim_gain(c["lost"], {"VictimMP": c.get("VictimMP") or 0}, c["caster"],
                                          dict(c["victim"], alive=c["alive"]), c["ctx"])
        except rules_mana.Unsupported as e:
            return f"unsupported: {e}"
        engine = c.get("arg")
        want = None if gain is None else rules_mana.own_set_mp(kind, c["mp_at"] + gain)
    # compare the value passed to SetMp itself: mp_at + the change, as the engine computes it
    if want is None or engine is None:
        return "match" if want is None and engine is None else f"differ: {c['kind']} {want!r}, engine {engine!r}"
    if want != want and engine != engine:  # NaN mana on both sides (the summon finding on the issue)
        return "match"
    return "match" if want == engine else f"differ: {c['kind']} SetMp {want!r}, engine {engine!r}"


# --probe zero-cast: before a "zero" caster's Skill:Start, set its mp to 500 and the skill's CostMP to 100 (restored
# after), so the default would receive 400 while the unit's wrapper passes 0. A plain run only sees mp 0, cost 0, where
# both agree. Every other number is the engine's own.
PROBE = r"""
PROBED = 0
local S = ed.Skill
local inner = S.Start
S.Start = function(self, ...)
  local c = self.caster
  if PROBED < 200 and PORTED_SETMP(c) == 'zero' and self.info then
    PROBED = PROBED + 1
    local old = self.info.CostMP
    c.mp, self.info.CostMP = 500, 100
    local r = table.pack(inner(self, ...))
    self.info.CostMP = old
    return table.unpack(r, 1, r.n)
  end
  return inner(self, ...)
end
"""


def probe(a):
    lua = runtime()
    lua.execute(PROBE)
    gids = check_hits.groups(lua, a.every)[:40]
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    tally = Counter()
    for team in teams:
        for g in gids:
            lua.globals().MANA_CALLS = lua.table()
            lua.globals().PROBED = 0
            try:
                host.run(lua, host.stage(lua, g, team, seed=battle_seeds(1)[0]))
            except (RuntimeError, ValueError):
                tally["failed"] += 1
                lua = runtime()
                lua.execute(PROBE)
                continue
            for c in host.to_py(lua.globals().MANA_CALLS):
                if c["kind"] != "cast" or c.get("ported") != "zero" or c.get("cost") != 100:
                    continue
                tally["forced casts"] += 1
                tally["engine passed 0"] += c.get("arg") == 0 and c.get("mp_at") == 500
                global MUTATE
                for MUTATE in (False, True):
                    tally["mutated " * MUTATE + replay(c).split(":")[0]] += 1
    MUTATE = False
    print(f"--probe zero-cast: {tally['forced casts']} forced casts ({tally['engine passed 0']} passed 0 at mp 500, "
          f"{tally['failed']} battles failed): {tally['match']} match, {tally['differ']} differ; "
          f"port stripped: {tally['mutated match']} match, {tally['mutated differ']} differ")
    return 1 if tally["differ"] or not tally["forced casts"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--mutate", action="store_true", help="strip the recorded SetMp port (calls on ported units then differ)")
    ap.add_argument("--probe", choices=["zero-cast"], help="give zero-kind casters mana 500 and cost 100 before each cast")
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    global MUTATE
    MUTATE = a.mutate
    if a.probe:
        return probe(a)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed, gains = Counter(), {}, 0, 0, Counter()
    by_reason, by_owner = Counter(), Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().MANA_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().MANA_CALLS):
                    kind = replay(c)
                    count[c["kind"], kind.split(":")[0]] += 1
                    if kind.startswith("skipped"):
                        by_reason[c["kind"], kind] += 1
                        by_owner[c["kind"], c["own_owner"] or "-", "single override" if c.get("single") else "other"] += 1
                    if c["kind"] == "victim" and c.get("arg") is not None:
                        gains["victim"] += 1
                    if c["kind"] == "cast" and c.get("cost"):
                        gains["cast"] += 1
                    if c["kind"] == "take_mp" and c.get("value"):
                        gains["take_mp"] += 1
                    if kind != "match":
                        first.setdefault(kind[:160], (g, seed))
    print(f"{n} battles ran ({failed} failed)")
    for k, label in (("victim", "VictimGainMp"), ("take_mp", "TakeHeal mp"), ("cast", "cast cost")):
        m = sum(v for (kk, _), v in count.items() if kk == k)
        print(f"{label}: matched {count[k, 'match']} of {m} ({count[k, 'differ']} differ, "
              f"{count[k, 'unsupported']} unsupported, {count[k, 'skipped']} skipped; "
              f"{gains[k]} {'gave mana' if k == 'victim' else 'with a nonzero cost' if k == 'cast' else 'nonzero'})")
    for (k, why), v in sorted(by_reason.items()):
        print(f"  skipped {k}: {v}: {why}")
    for (k, o, sg), v in sorted(by_owner.items(), key=lambda t: (t[0][0], -t[1])):
        print(f"  skipped {k} by (script function, hook): {o} SetMp [{sg}] {v}")
    for kind, where in list(first.items())[:12]:
        print(f"  first {kind} (group, seed {where})")
    return 1 if any(k == "differ" for _, k in count) else 0


if __name__ == "__main__":
    raise SystemExit(main())
