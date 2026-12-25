"""Check gamelab.sim.rules_hit against the game's own engine, one damage stage at a time.

Why: a ported formula is only as good as the number of real calls it reproduces (AGENTS.md section 5, "count over
everything"). The hosted engine (gamelab.sim.host) plays real battles. RECORDER wraps four `ed.Unit` methods
(CalDmgCritical, CalDmgUpRule, CalDmgDownRule, CalDmgDefence) to snapshot each call's inputs, its `ed.rand` draws and
its result; BUFF_RECORDER does the same for the default ed.Buff damage hooks, the shield hook and
Unit:GetSupportCoef. Each stage is then run through rules_hit with the same inputs and draws, and compared bit for bit. Each
stage gets the engine's own input, so a buff hook or hero script between stages cannot hide or cause a mismatch.

    .venv/bin/python -m tools.check_hits [--every N | --groups GROUP,...] [--seeds N] [--teams TIDS,...]
    .venv/bin/python -m tools.check_hits --probe wheel1304   # forced-state probe of wheel_1304's crit wrapper
    .venv/bin/python -m tools.check_hits --probe lockhp      # forced-state probe of buff 4005037's hp lock
    .venv/bin/python -m tools.check_hits --probe greenmage   # forced-state probe of buff 3601's multiplier
    .venv/bin/python -m tools.check_hits --probe lancer      # forced-state probe of lancer's GetDmgCritical wrapper
    .venv/bin/python -m tools.check_hits --groups <the 12 phase-1 groups of raid 9> --teams 1-3,4-6 --level 200 --quality 15 --ep-level 700 --seeds 2
                                         # OPT-60: Stellar Ascent floors, whose field effect sets MakeHpLossMulti and MakeHpLossDivision

Battles: each hero team against every n-th single-field PvE BattleGroup, n seeds from
gamelab.sim.rng.battle_seeds (spread over uint32; 1..n would start the RNG near 0). Battles the host cannot finish
(view code it does not provide) are counted and listed, not compared.
Prints "stage: matched N of M (U unsupported, S skipped, D differ)"; exit status 1 if any call differs. Skipped: calls whose unit overrides a hook the port takes
as its default (see rules_hit). Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
import copy
from collections import Counter

from gamelab.sim import host, rules_hit
from gamelab.sim.rng import battle_seeds

RECORDER = r"""
HITS, HIT_STACK = {}, {}
local U, raw_rand = ed.Unit, ed.rand
ed.rand = function(...)
  local r = raw_rand(...)  -- the innermost open TakeDamage frame and the stage frames above it see the draw: a frame
  -- holds its own draws only, not those of a TakeDamage call nested in it (outside any TakeDamage: every frame)
  local j = 1
  for i = #HIT_STACK, 1, -1 do if HIT_STACK[i].stage == 'TakeDamage' then j = i; break end end
  for i = j, #HIT_STACK do local fr = HIT_STACK[i]; fr.draws[#fr.draws + 1] = r end
  return r
end
local function name_of(t, v, prefix)  -- enum keys come as Prefix_Name; the engine compares the values
  for k, x in pairs(t) do if x == v then return (k:gsub('^' .. (prefix or '') .. '_', '')) end end
end
local function own(u, k) return u[k] ~= nil and u[k] ~= U[k] end  -- a hero class overrides the Unit default
function HIT_SNAP(u)
  if not u then return nil end
  local a = {}; for k, v in pairs(u.attribs) do if type(v) == 'number' then a[k] = v end end
  return {attribs = a, camp = name_of(ed.BattleCamp, u.camp), foecamp = name_of(ed.BattleCamp, u.foecamp),
          hp = u.hp, level = u.level, tid = u.tid,
          tag_id = u.tag_id, influenceID = u.influenceID or 0, modeLevelSuppressCoef = u.modeLevelSuppressCoef,
          what = u.what, useSkillAttribs = u.useSkillAttribs and true or false,
          ignoreDef = u.buff_effects and u.buff_effects.ignoreDef and true or false,
          own_down = own(u, 'CalIgnoreDmgDownRule'), own_def = own(u, 'CalIgnoreDefDivision'),
          own_crit = own(u, 'GetDmgCritical')}
end
HIT_OWN = own
function HIT_CTX(self, src)
  local E = ed.BattleEngine
  local tags = {}
  local row = src and src.tag_id and ed.getDataTable('UnitTag')[src.tag_id]  -- rows are lazy proxies: copy the fields
  if row then tags[src.tag_id] = {TagID1 = row.TagID1, TagID2 = row.TagID2, DmgCoef1 = row.DmgCoef1, DmgCoef2 = row.DmgCoef2} end
  local ctx = {mode_category = name_of(enum.BattleModeCategory, E:GetModeCategory(), 'BattleModeCategory'),
               pattern = name_of(enum.BtPatternType, E:GetPatternType(), 'BtPatternType'),
               nonrandom = E:IsNonrandomPattern() and true or false,
               guildSuppressCoef = E.guildSuppressCoef or 0, unit_tags = tags,
               hex_distance = src and ed.edhDistance(self.hexgonPosition, src.hexgonPosition) or 0}
  if src and ctx.nonrandom then ctx.outer_score = E:GetCampTeamOuterScore(src.camp) end  -- not ported either
  local k_ls = src and src.modeLevelSuppressCoef
  if k_ls and k_ls ~= 0 then  -- not ported: rules_hit takes the engine's own helper results (no draws)
    ctx.level_suppress = {ed.getLevelSuppressCoefAToB(src, self, k_ls), ed.getEpLevelSuppressCoefAToB(src, self, k_ls, 0.016)}
  end
  return ctx
end
local originals = {}
-- TakeDamage frame -> its defender. TakeDamage calls self:CalDmgCritical first thing after its immunity gate
-- (game_module1 142980), so reaching it marks the innermost open TakeDamage frame of the same unit `past_gate`.
-- A unit with its own CalDmgCritical reaches this wrapper only if its override calls the default.
HIT_GATE = setmetatable({}, {__mode = 'k'})
HIT_UNITS = setmetatable({}, {__mode = 'k'})
HIT_SKILL = setmetatable({}, {__mode = 'k'})
for _, k in ipairs({'CalDmgCritical', 'CalDmgUpRule', 'CalDmgDownRule', 'CalDmgDefence'}) do
  local f = U[k]; originals[k] = f
  U[k] = function(self, dmg, dtype, src, skill, crit_arg)
    if k == 'CalDmgCritical' then
      for i = #HIT_STACK, 1, -1 do
        local o = HIT_STACK[i]
        if o.stage == 'TakeDamage' then
          if HIT_GATE[o] == self then o.past_gate = true end
          break
        end
      end
    end
    local fr = {stage = k, dmg = dmg, dtype = dtype, dfn = HIT_SNAP(self), src = HIT_SNAP(src), draws = {},
                crit_arg = crit_arg, surely = skill and skill.surelyCrit and true or false, ctx = HIT_CTX(self, src)}
    if k == 'CalDmgCritical' and fr.src and fr.src.own_crit and HIT_LANCER then
      -- the TakeDamage recorder's lancer_crit (defined below, global HIT_LANCER): read at this call's entry
      local rate = HIT_LANCER(src, self)
      if rate ~= nil then fr.src.lancer_rate = rate end  -- nil: another override, replay skips it
    end
    HIT_STACK[#HIT_STACK + 1] = fr
    local out, flag = f(self, dmg, dtype, src, skill, crit_arg)
    HIT_STACK[#HIT_STACK] = nil
    fr.out, fr.flag = out, flag
    HITS[#HITS + 1] = fr
    return out, flag
  end
end
"""


# The default ed.Buff damage hooks and Unit:GetSupportCoef. A buff or unit class that overrides one never reaches the
# wrapper (unless it calls the default itself), so every recorded call is the default formula on real inputs.
# The support coefficient a hook uses is recomputed with the owner's own method, with recording paused.
BUFF_RECORDER = r"""
local B, U = ed.Buff, ed.Unit
BUFF_PAUSE = false
local VALUE = {MakeDamageMulti = 'MakeDmgMulti', MakeHpLossMulti = 'MakeHpLossMulti',
  OnDamagedMulti = 'TakeDmgMulti', OnHpLossMulti = 'TakeHpLossMulti',
  MakeDamageDivision = 'MakeDmgDivision', MakeHpLossDivision = 'MakeHpLossDivision',
  OnDamagedDivision = 'TakeDmgDivision', OnHpLossDivision = 'TakeHpLossDivision'}
local USES_S = {MakeDamageMulti = true, MakeHpLossMulti = true, OnDamagedDivision = true, OnHpLossDivision = true}
for k, field in pairs(VALUE) do
  local f = B[k]
  B[k] = function(self, dmg, dtype, other, skill)
    local fr = {stage = k, dmg = dmg, dtype = dtype, value = self.info[field]}
    if USES_S[k] then BUFF_PAUSE = true; fr.s = self.owner:GetSupportCoef(self.caster, 'buff'); BUFF_PAUSE = false end
    local out = f(self, dmg, dtype, other, skill)
    fr.out = out; HITS[#HITS + 1] = fr
    return out
  end
end
local shield = B.OnDamagedShield
B.OnDamagedShield = function(self, dmg, dtype, ...)
  local fr = {stage = 'OnDamagedShield', dmg = dmg, dtype = dtype, shield = self.shield,
              shield_type = self.info.ShieldType, value_before = self.owner.shield_value, epsilon = ed.epsilon}
  local out = shield(self, dmg, dtype, ...)
  fr.out, fr.shield_after, fr.value_after = out, self.shield, self.owner.shield_value
  HITS[#HITS + 1] = fr
  return out
end
local support = U.GetSupportCoef
U.GetSupportCoef = function(self, caster, kind)
  local out = support(self, caster, kind)
  if BUFF_PAUSE then return out end
  local E, C = ed.BattleEngine, ed.BattleCamp
  local opp = (self.camp == C.player and C.enemy) or C.player  -- as the Lua does
  local function a(u, k) return u and u.attribs[k] or nil end
  HITS[#HITS + 1] = {stage = 'GetSupportCoef', kind = kind or 'nil', out = out,
    owner = {HEAL = a(self, 'HEAL'), ONLYHEAL = a(self, 'ONLYHEAL')},
    caster = caster and {CURE = a(caster, 'CURE'), ONLYCURE = a(caster, 'ONLYCURE')} or false,
    coop_b = E:GetCampTeamAttribute(self.camp, 'CoopB', true, true),
    coop_n = E:GetCampTeamAttribute(opp, 'CoopN', true, true)}
  return out
end
"""
# Whole Unit:TakeDamage calls on the default path: inputs, both units' live buffs (each buff's values, its support
# coefficient and whether it overrides any hook TakeDamage calls), the draws of the whole call and its result.
# rules_hit.take_damage replays the calls where nothing is overridden; the rest are counted as skipped with a reason.
TD_RECORDER = r"""
local B, U = ed.Buff, ed.Unit
local HOOKS = {'OnDamagedEvent', 'OnMakeDamageEvent', 'MakeDamageMulti', 'MakeHpLossMulti', 'OnDamagedMulti',
  'OnHpLossMulti', 'MakeDamageIncrease', 'OnDamagedDivision', 'OnHpLossDivision', 'MakeDamageDivision',
  'MakeHpLossDivision', 'OnDamagedDecrease', 'OnDamagedShield', 'OnFinalDamaged'}
-- Which unit's buffs TakeDamage calls each hook on (game_module1 143006-143547): the attacker's for the Make* hooks
-- and OnMakeDamageEvent, the defender's for the On* hooks. A buff overriding a hook of the other side changes
-- nothing in this hit.
local ATTACKER_HOOKS = {OnMakeDamageEvent = true, MakeDamageMulti = true, MakeHpLossMulti = true,
  MakeDamageIncrease = true, MakeDamageDivision = true, MakeHpLossDivision = true}
local UNIT_HOOKS = {'CalDmgCritical', 'GetDmgCritical', 'CalDmgUpRule', 'CalDmgDownRule', 'CalIgnoreDmgDownRule',
  'CalDmgDefence', 'CalIgnoreDefDivision', 'CalIgnoreDamageDivision', 'OnDamageAttempt', 'GetSupportCoef',
  'SuccessMakeDamage', 'MakeDamageMultiByCommander', 'GetSummonHero'}
-- Buff 4005032 (Wheel-mode scripts wheel_common_playergrowth, wheel_common_equalbattle, wheel_1949) wraps
-- OnDamagedMulti and OnDamagedDivision with the script's InitBuff_onDamagedMulti / InitBuff_onDamagedDivision: the
-- default result times the script's Func_GetDmgCoef(buff) when that is above 1 (Multi) or below 1 (Division);
-- wheel_1949's Multi returns the default result when the attacker's tid is 17 or 1. The script is the one whose two
-- functions are the hooks' single ed.override wrappers (only_wrapper); modules stay loaded from earlier battles, so
-- "every loaded script with this buff ID" is not the one that installed the buff. Anything else stays an override.
local WHEEL_BUFF, WHEEL_HOOKS = 4005032, {OnDamagedMulti = true, OnDamagedDivision = true}
-- Buff 905 (Heroes/lion.lua) wraps OnFinalDamaged: while the owner's lion_atk3 skill has remainUseTimes > 0, a hit
-- of at least hp - 1 is cut to 0 (and spends a use). The remaining uses are read at TakeDamage entry.
local LION_BUFF = 905
-- Buffs whose MakeDamageIncrease wrapper returns the default result unchanged (side effects only): 2807 (firefox:
-- adds its fire buff to the target), 205 (ella: an extra hit on the target, which the nested check catches).
local INCREASE_IDENTITY = {[2807] = true, [205] = true}
-- 40051011 (SkillScripts/effect_skill_101) wraps MakeDamageMulti, spawns projectiles (later, separate hits) and
-- returns the default result: identity for lost.
local MULTI_IDENTITY = {[40051011] = true}
-- 116100 (Heroes/icespecter.lua, atk2_globalBuff) wraps OnDamagedEvent, whose result TakeDamage ignores: it slows the
-- attacker (buff 116101, HAST) after this hit's damage is fixed. Identity for lost.
local EVENT_IDENTITY = {[116100] = true}
-- 4106 (Heroes/magicarcher.lua) and 104201 (Heroes/fogmeleeele.lua) wrap the attacker's OnMakeDamageEvent, whose
-- result TakeDamage ignores too (game_module1 143038-143049). Identity for lost (side effects only).
local MAKE_EVENT_IDENTITY = {[4106] = true, [104201] = true}
-- Defender OnDamagedDivision wrappers of the specter shape (default result x (1 - v) on hits of one damage type):
-- 141000 (Heroes/diesea*.lua, Atk3_buff_OnDamagedDivision: AP, v = relatedSkill SArg0; SkillScripts/
-- lsduel_dieseaundead.lua, buff_OnDamagedDivision: AP, v = buff.ap_dmgdown_value) and 106001 (Heroes/ybttank.lua,
-- atk2_buff_OnDamagedDivision: AD, v = buff.atk2_dmg_down_coef, plus a view effect).
local function div_cut(b)
  local id = b.info and b.info.ID
  if id == 141000 then
    if b.ap_dmgdown_value then return 'AP', b.ap_dmgdown_value end
    local r = b.relatedSkill
    if r and r.info and r.info.SArg0 then return 'AP', r.info.SArg0 end
  elseif id == 106001 and b.atk2_dmg_down_coef then
    return 'AD', b.atk2_dmg_down_coef
  end
  return nil
end
-- 4406 (Heroes/freysiea.lua, ult_hastdmgbuff) wraps MakeDamageMulti and MakeDamageDivision: on hits of a basic
-- skill, the default result x (1 + h x the caster's skill_ult SArg6), where h = ATKHAST + HAST of the buff's caster:
-- in MakeDamageMulti when h > 0, in MakeDamageDivision when h < 0. The factor is read at TakeDamage entry. Only the
-- attacker's Make* hooks run in TakeDamage, so on the defender the buff changes nothing.
local FREY_BUFF, FREY_HOOKS = 4406, {MakeDamageMulti = true, MakeDamageDivision = true}
-- 405 (Heroes/lady.lua) wraps MakeDamageMulti: the default result x (1 + lady_ult SArg5) while the caster's
-- currentPeriod is 1, the hit's skill is the caster's own (CasterID) and the target's hp/HP >= lady_ult SArg4.
local LADY_BUFF = 405
-- Specter buffs 116901 / 116902 (Heroes/*specter*.lua) wrap OnDamagedDivision: the default result x (1 -
-- buff.customDamageValue) on hits of one damage type. Which type depends on the hero script that installed the buff,
-- not on the buff ID, so the script is read from the caster's skill keys (<script>_atk4). groundspecterhigh adds a
-- facing-based block (geometry) and stays an override.
local SPECTER_BUFFS = {[116901] = true, [116902] = true}
local SPECTER_TYPE = {firespecter = 'AP', sandspecter = 'AP', waterspecter = 'AP', windspecter = 'AP',
  firespecterhigh = 'AP', woodspecterhigh = 'AP', waterspecterhigh = 'AP',
  woodspecter = 'AD', icespecter = 'AD', groundspecter = 'AD'}
local function specter_type(b)
  local c = b.caster
  for k in pairs(c and c.skills or {}) do
    local name = type(k) == 'string' and k:match('^(.-)_atk4$')
    if name and SPECTER_TYPE[name] then return SPECTER_TYPE[name] end
  end
  return nil
end
-- 145001 (Heroes/seameleefish.lua, Atk3_buff_OnFinalDamaged 173-211) wraps OnFinalDamaged: drains the caster's mp
-- and may call SetTimer(-1), then returns the default result. Identity for lost. Buff:SetTimer with a value <= 0
-- only sets `timer` (game_module1 112713-112718), so the buff is not removed in the middle of the call; a stacked
-- (twice-wrapped) copy drains twice and still returns the default result. 145202 (Heroes/seamage.lua
-- Atk3_buff_OnFinalDamaged 250-288, installed by Atk3_Update at 219-237; Heroes/seashell.lua 458-496, installed by
-- Atk3_TakeEffectOn at 425-444) is the same function with another SArg name (atk_lost_mp): identity too.
-- Accepted only when every nested wrapper on the hook is a single ed.override closure over the next one (the last
-- over the default) whose function is that buff's script's Atk3_buff_OnFinalDamaged (final_identity, below);
-- anything else stays an override.
local FINAL_IDENTITY = {[145001] = {'seameleefish'}, [145202] = {'seamage', 'seashell'}}
-- 4103 (Heroes/magicarcher.lua, Ult_MakeDamageMulti 861-885, installed on the bird by Ult_CustomUpdate 741-846)
-- wraps MakeDamageMulti: the default result x (1 + buff.dmgcoef) on hits of a basic skill. Read at TakeDamage entry.
-- The row has StackAndRefresh, so a second ult returns the same buff and wraps the hook again; only a hook wrapped
-- once (only_wrapper) is ported, anything else stays an override.
local ARCHER_BUFF = 4103
-- ed.override(orig, new) (game_base 53966-53986) returns a closure with two upvalues: new, then orig. True when f
-- is exactly one such closure over the default hook `default` and the script's function `fn`.
local function only_wrapper(f, default, fn)
  if type(f) ~= 'function' then return false end
  local _, new = debug.getupvalue(f, 1)
  local _, orig = debug.getupvalue(f, 2)
  return new == fn and orig == default and debug.getupvalue(f, 3) == nil
end
-- True when buff b's OnFinalDamaged is a chain of ed.override closures, each over one of FINAL_IDENTITY's scripts'
-- Atk3_buff_OnFinalDamaged, ending at the default hook.
local function final_identity(b)
  local names = b.info and FINAL_IDENTITY[b.info.ID]
  if not names then return false end
  local f = b.OnFinalDamaged
  for _ = 1, 64 do
    if f == B.OnFinalDamaged then return true end
    if type(f) ~= 'function' or debug.getupvalue(f, 3) ~= nil then return false end
    local _, new = debug.getupvalue(f, 1)
    local _, orig = debug.getupvalue(f, 2)
    local ok = false
    for _, name in ipairs(names) do
      local m = ed.battlehero and ed.battlehero[name]
      if m and new ~= nil and new == m.Atk3_buff_OnFinalDamaged then ok = true end
    end
    if not ok then return false end
    f = orig
  end
  return false
end
local function archer_mult(b, skill)
  local m = ed.battlehero and ed.battlehero.magicarcher
  if not (m and only_wrapper(b.MakeDamageMulti, B.MakeDamageMulti, m.Ult_MakeDamageMulti)) then return nil end
  return (b.dmgcoef and skill and skill:IsBasicSkill()) and 1 + b.dmgcoef or false
end
-- 1904 (Heroes/fireblade.lua, atk3_buff_OnFinalDamaged 2986-3129, installed at 430-440 and 2873-2883) wraps
-- OnFinalDamaged: a hit of at least caster.hp - 1 is cut to 0 if the caster has more than one stone, the first
-- stone not standing has a position, the caster has fireblade_atk3 and a currentStone, and AddBuff of the
-- invulnerable buff (atk3_invulnerableBuff, 1905) succeeds; otherwise the default result. `fireblade_stand` says
-- whether all of it holds at TakeDamage entry. Unit:AddBuff (game_module1 134172-134477) fails only for a dead unit
-- and a ClearOnCasterDeath row, a ShieldType row on an unshield unit, or a control effect listed in
-- Buff.negative_effects (then on an uncontrollable unit, or on a resistance roll, which a self-cast buff never makes):
-- the row is checked for those here and the call left as an override if any could apply. The defender is alive
-- (TakeDamage returns at once otherwise) and the buff is self-cast; another caster is left as an override too.
local FIREBLADE_BUFF = 1904
local function fireblade_addbuff_safe()
  local id = ed.battlehero and ed.battlehero.fireblade and ed.battlehero.fireblade.atk3_invulnerableBuff
  local row = id and ed.getDataTable('SkillBuff')[id]
  if not row or row.ShieldType then return false end
  for _, e in ipairs(row.ControlEffects or {}) do
    if ed.Buff.negative_effects[e] then return false end
  end
  return true
end
local function fireblade_stand(b)
  local c = b.caster
  if c ~= b.owner or c.AddBuff ~= U.AddBuff or not fireblade_addbuff_safe() then return nil end
  local list = c.stoneList
  if not list or #list <= 1 then return false end
  local stone
  for i = 1, #list do if not list[i].isStand then stone = list[i]; break end end
  return (stone and stone.position and c.skills and c.skills['fireblade_atk3'] and c.currentStone) and true or false
end
-- 40282000 (SkillScripts/camppet_monster.lua 98-140 and camptalent_ep2monster.lua 88-120, OnDamagedDivision;
-- installed by each script's Update 13-50) cuts the default result by x (1 - v) when the attacker has a camp other
-- than the owner's and is not that mode's core unit (camppet: iscampPetPowerUnit or IsCampPet(); camptalent:
-- is_camptalent_core); v is the owner's <script>_dmgdown_value, 0.3 when unset. Both scripts give the buff the same
-- ID, so the script is the one whose function is the hook's single ed.override wrapper (only_wrapper); the row has
-- StackAndRefresh too, so a twice-wrapped hook, or one with any other wrapper, stays an override.
local CAMP_BUFF = 40282000
local CAMP_SCRIPTS = {'camppet_monster', 'camptalent_ep2monster'}
local function camp_cut(b, src)
  local found
  for _, name in ipairs(CAMP_SCRIPTS) do
    local m = ed.battleSkill and ed.battleSkill[name]
    if m and m.OnDamagedDivision and only_wrapper(b.OnDamagedDivision, B.OnDamagedDivision, m.OnDamagedDivision) then
      found = name
    end
  end
  if not found then return nil end
  local o = b.owner
  if not (o and src and src.camp and src.camp ~= o.camp) then return false end
  if found == 'camppet_monster' then
    if src.iscampPetPowerUnit or (src.IsCampPet and src:IsCampPet()) then return false end
  elseif src.is_camptalent_core then return false end
  return o[found .. '_dmgdown_value'] or 0.3
end
local WHEEL_SCRIPTS = {'wheel_common_playergrowth', 'wheel_common_equalbattle', 'wheel_1949'}
-- -> coefficient, multi_off (wheel_1949 and an attacker of tid 17 or 1); nil when no single script wraps the hooks
local function wheel_coef(b, src)
  for _, name in ipairs(WHEEL_SCRIPTS) do
    local m = ed.battleSkill and ed.battleSkill[name]
    if m and m.Func_GetDmgCoef and only_wrapper(b.OnDamagedMulti, B.OnDamagedMulti, m.InitBuff_onDamagedMulti)
        and only_wrapper(b.OnDamagedDivision, B.OnDamagedDivision, m.InitBuff_onDamagedDivision) then
      return m.Func_GetDmgCoef(b), name == 'wheel_1949' and src ~= nil and (src.tid == 17 or src.tid == 1)
    end
  end
  return nil
end
-- 4005037 wraps OnFinalDamaged with a script's lockhp_OnFinalDamaged, which keeps the owner's hp above a share of
-- its HP. wheel_common_lockhp (163-208; installed by skill_Update 18-110 at 59-71) and wheel_1809 (308-346, the
-- share fixed at 0.7; installed at 69-85): 0 when share >= hp/HP, then capped at max(hp - HP x share, 0);
-- lockhp skips both once the owner's lockhp_end is set (identity). wheel_common_keephp (232-346; installed at
-- 58-70 and 85-97): the default result x 0.05 / 0.2 / 0.4 / 0.6 / 0.7 / 0.8 / 0.9 when share >= hp/HP - 0.05 /
-- 0.1 / ... / 0.35 (the first that holds), 0 when share >= hp/HP x 2, else capped at max(0, hp - HP x share x
-- 0.5). share is the owner's lockhp_hp / keephp_hp. The owner must be the defender; ported only when the hook is
-- a single ed.override closure over the default and the script's function, nil (override) otherwise.
local LOCKHP_BUFF = 4005037
local LOCKHP_SCRIPTS = {'wheel_common_lockhp', 'wheel_1809', 'wheel_common_keephp'}
local function lock_hp(b, u)
  for _, name in ipairs(LOCKHP_SCRIPTS) do
    local m = ed.battleSkill and ed.battleSkill[name]
    if m and m.lockhp_OnFinalDamaged and only_wrapper(b.OnFinalDamaged, B.OnFinalDamaged, m.lockhp_OnFinalDamaged) then
      local o = b.owner
      if o ~= u then return nil end
      if name == 'wheel_1809' then return {mode = 'lock', share = 0.7} end
      if name == 'wheel_common_lockhp' and o.lockhp_end then return false end
      local lock = name == 'wheel_common_lockhp'
      local x
      if lock then x = o.lockhp_hp else x = o.keephp_hp end
      if type(x) ~= 'number' then return nil end
      return {mode = lock and 'lock' or 'keep', share = x}
    end
  end
  return nil
end
-- 3601 (Heroes/greenmage.lua, atk2_MakeDamageMulti 436-461, installed by atk2_TakeEffectOn 384-434 at 422-429,
-- once per buff: greenmageAtk2Overrided) wraps MakeDamageMulti: the default result x (1 + buff.greenAtkDmgMulti, 0.12
-- when unset) on hits of a basic skill. Read at TakeDamage entry.
local GREEN_BUFF = 3601
local function green_mult(b, skill)
  local m = ed.battlehero and ed.battlehero.greenmage
  if not (m and only_wrapper(b.MakeDamageMulti, B.MakeDamageMulti, m.atk2_MakeDamageMulti)) then return nil end
  if not (skill and skill:IsBasicSkill()) then return false end
  local v = b.greenAtkDmgMulti
  if v == nil or v == false then v = 0.12 end
  return 1 + v
end
local function buffs(u, skill, target, attacker, src)
  local out = {}
  for _, b in ipairs(u and u.buff_list or {}) do
    if not b.isRemoved then
      local over, wheel, lion, lady, specter, frey, cut
      local others = false
      local archer, fireblade, camp, lock, green = false, false, false, false, false
      for _, k in ipairs(HOOKS) do
        if b[k] ~= B[k] and (ATTACKER_HOOKS[k] or false) == attacker then
          if WHEEL_HOOKS[k] and b.info and b.info.ID == WHEEL_BUFF then wheel = true
          elseif k == 'OnFinalDamaged' and b.info and b.info.ID == LION_BUFF then lion = true
          elseif k == 'MakeDamageIncrease' and b.info and INCREASE_IDENTITY[b.info.ID] then -- identity for lost
          elseif k == 'MakeDamageMulti' and b.info and MULTI_IDENTITY[b.info.ID] then -- identity for lost
          elseif k == 'OnDamagedEvent' and b.info and EVENT_IDENTITY[b.info.ID] then -- identity for lost
          elseif k == 'OnMakeDamageEvent' and b.info and MAKE_EVENT_IDENTITY[b.info.ID] then -- identity for lost
          elseif k == 'MakeDamageMulti' and b.info and b.info.ID == LADY_BUFF and target then lady = true
          elseif FREY_HOOKS[k] and b.info and b.info.ID == FREY_BUFF then frey = true
          elseif k == 'OnDamagedDivision' and b.info and SPECTER_BUFFS[b.info.ID] and specter_type(b) then specter = true
          elseif k == 'OnDamagedDivision' and div_cut(b) then cut = true
          elseif k == 'OnFinalDamaged' and final_identity(b) then -- identity for lost
          elseif k == 'MakeDamageMulti' and b.info and b.info.ID == ARCHER_BUFF and archer_mult(b, skill) ~= nil then
            archer = archer_mult(b, skill)
          elseif k == 'OnFinalDamaged' and b.info and b.info.ID == FIREBLADE_BUFF and fireblade_stand(b) ~= nil then
            fireblade = fireblade_stand(b)
          elseif k == 'OnDamagedDivision' and b.info and b.info.ID == CAMP_BUFF and camp_cut(b, src) ~= nil then
            camp = camp_cut(b, src)
          elseif k == 'OnFinalDamaged' and b.info and b.info.ID == LOCKHP_BUFF and lock_hp(b, u) ~= nil then
            lock = lock_hp(b, u)
          elseif k == 'MakeDamageMulti' and b.info and b.info.ID == GREEN_BUFF and green_mult(b, skill) ~= nil then
            green = green_mult(b, skill)
          else others = k end
        end
      end
      local lady_mult = false
      if lady then
        local c = b.caster
        local sk = c and c.skills and c.skills['lady_ult']
        if c and c.currentPeriod == 1 and sk and skill and skill.info and skill.info.CasterID == c.info.ID
            and sk.info.SArg4 <= target.hp / target.attribs.HP then
          lady_mult = 1 + sk.info.SArg5
        end
      end
      local frey_multi, frey_division = false, false
      if frey and target then
        local c, h = b.caster, 0
        local ult = c and c.skill_ult
        if ult and skill and skill:IsBasicSkill() then
          h = (c.attribs.ATKHAST or 0) + (c.attribs.HAST or 0)
        end
        if h > 0 then frey_multi = 1 + h * ult.info.SArg6 elseif h < 0 then frey_division = 1 + h * ult.info.SArg6 end
      end
      local lion_uses = false
      if lion then
        local sk = b.owner and b.owner.skills and b.owner.skills['lion_atk3']
        local n = sk and sk.remainUseTimes
        lion_uses = type(n) == 'number' and n or 0
      end
      over = others
      local coef, multi_off = false, false
      if wheel then
        local c, off = wheel_coef(b, src)
        if c ~= nil then coef, multi_off = c, off
        elseif not over then over = 'OnDamagedMulti (no single Wheel script wraps both hooks)' end
      end
      local i = b.info
      BUFF_PAUSE = true
      local s = b.owner:GetSupportCoef(b.caster, 'buff')
      BUFF_PAUSE = false
      out[#out + 1] = {id = b.info and b.info.ID or false, over = over or false, wheel_coef = coef,
        wheel_multi_off = multi_off, lock_hp = lock, green_mult = green, lion_uses = lion_uses,
        lady_mult = lady_mult, archer_mult = archer, fireblade_stand = fireblade, camp_cut = camp, frey_multi = frey_multi, frey_division = frey_division, specter_type = (specter and specter_type(b)) or (cut and select(1, div_cut(b))) or false,
        specter_cdv = (specter and b.customDamageValue) or (cut and select(2, div_cut(b))) or false, s = s, shield = b.shield or 0, ShieldType = i.ShieldType,
        MakeDmgMulti = i.MakeDmgMulti, MakeHpLossMulti = i.MakeHpLossMulti, TakeDmgMulti = i.TakeDmgMulti,
        TakeHpLossMulti = i.TakeHpLossMulti, TakeDmgDivision = i.TakeDmgDivision,
        TakeHpLossDivision = i.TakeHpLossDivision, MakeDmgDivision = i.MakeDmgDivision,
        MakeHpLossDivision = i.MakeHpLossDivision}
    end
  end
  return out
end
-- GetSupportCoef is not called by TakeDamage itself, only by the default buff hooks (as owner:GetSupportCoef(caster,
-- 'buff')), and buffs() reads each buff's `s` through the unit's own method, override included.
-- Which unit TakeDamage calls each other unit hook on (game_module1 142776-143841, and inside CalDmgCritical 141940,
-- CalDmgDownRule 142485, CalDmgDefence 142553): the defender's own or the attacker's own. SuccessMakeDamage is
-- called only on the attacker's GetSummonHero() ('hero'; hu_game_module1 144811-144820), after lost = min(hp, dmg)
-- (144807). The default GetSummonHero (142425-142446) climbs config.summoner while config.is_summoned and the
-- summoner is a Unit, reading config only, so the recorder calls it at entry to find that unit; a unit with its own
-- GetSummonHero is an attacker override. The defender's own SuccessMakeDamage is not reached in this hit (unless
-- it is that unit).
local UNIT_HOOK_SIDE = {OnDamageAttempt = 'dfn', CalDmgCritical = 'dfn', CalDmgUpRule = 'dfn', CalDmgDownRule = 'dfn',
  CalDmgDefence = 'dfn', GetDmgCritical = 'src', CalIgnoreDmgDownRule = 'src', CalIgnoreDefDivision = 'src',
  CalIgnoreDamageDivision = 'src', MakeDamageMultiByCommander = 'src', GetSummonHero = 'src',
  SuccessMakeDamage = 'hero'}
-- windspecter (Heroes/windspecter.lua 391-422, ult_CalDmgDownRule) wraps its own CalDmgDownRule: while its ult's
-- orginBuff is set, a positive hit from an attacker more than 2 hexes away is scaled by 1 - ult SArg2 (ult_value2)
-- before the default down rule. The factor is read at TakeDamage entry: false when it does not apply, nil when the
-- unit is not a windspecter.
local function windspecter_pre(u, src)
  local sk = u and u.skills and u.skills['windspecter_ult']
  if not sk then return nil end
  if sk.orginBuff and src and src.hexgonPosition and u.hexgonPosition
      and ed.edhDistance(u.hexgonPosition, src.hexgonPosition) > 2 then
    return 1 - sk.info.SArg2
  end
  return false
end
-- The loaded hero or skill script function a unit's own hook is, or wraps (ed.override's first upvalue), as
-- "script.function"; "?" when none is (a unit class's own method). For the breakdown check_hits prints.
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
-- wheel_1304 (SkillScripts/wheel_1304.lua, unit_CalDmgCritical 237-273, installed by skill_Update 13-215 on every
-- live hero of camp 1, 37-54) wraps the defender's CalDmgCritical: it keeps only the default's damage and returns
-- dmg + HP x 0.15 when the hit's skill is the attacker's manualSkill (raw ==, so nil == nil counts), + HP x 0.3 more
-- when also the defender's tid is not 44 and the attacker's ultimecount is 1, with crit_arg as the crit flag (not
-- the roll). Read at TakeDamage entry; ported only when the hook is exactly one ed.override closure over the default
-- (only_wrapper), nil otherwise.
local function wheel1304_crit(u, src, skill)
  local m = ed.battleSkill and ed.battleSkill.wheel_1304
  local f = m and m.unit_CalDmgCritical
  if not (f and src and only_wrapper(u.CalDmgCritical, U.CalDmgCritical, f)) then
    return nil
  end
  local manual = skill == src.manualSkill
  return {manual = manual, second = manual and u.tid ~= 44 and src.ultimecount == 1}
end
-- SuccessMakeDamage wrappers that do something only on hits of one of the unit's skills, and otherwise just call the
-- original (the empty Unit default: lines 62152-62154 of game_module1 in the hosted bytecode's own debug info,
-- hu_game_module1 143963-143966 in the hot update's decompile):
-- crewshop (Heroes/crewshop.lua, SuccessMakeDamage 197-229, installed by Init_hero 360-453 at 371-376): AddBuff
-- on the target when the skill is the unit's skill_ult; giantgolemnew (Heroes/giantgolemnew.lua, SuccessMakeDamage
-- 37-94, installed by Init_hero 305-385 at 329-334 when the unit has giantgolemnew_atk2): KnockUp and AddBuff on
-- the target when the skill is that one (raw ==). Unit:AddBuff fires BattleEngine:AddBuffEventToAll and
-- MaxHpChangeEventToAll (hu_game_module1, Unit:AddBuff ending 135652), so what those hits do to the defender's
-- IsAlive / invulnerable checks after the call (144821-144838) is not bounded here: only the other hits are ported,
-- as identity for lost, and only when the hook is a single wrapper (only_wrapper). The skill test is made at
-- TakeDamage entry; ASSUMED: no hook in between replaces the unit's skill_ult or skills table.
local SMD_IDENTITY = {
  crewshop = function(u, skill) return not (u.skill_ult and u.skill_ult == skill) end,
  giantgolemnew = function(u, skill) return u.skills['giantgolemnew_atk2'] ~= skill end}
local function smd_identity(u, skill)
  for _, name in ipairs({'crewshop', 'giantgolemnew'}) do
    local m = ed.battlehero and ed.battlehero[name]
    if m and only_wrapper(u.SuccessMakeDamage, U.SuccessMakeDamage, m.SuccessMakeDamage) then
      return SMD_IDENTITY[name](u, skill) and name .. '.SuccessMakeDamage'
    end
  end
  return false
end
-- The other SuccessMakeDamage wrappers on the summon hero act on every hit (killer's field_SuccessMakeDamage: AddBuff
-- 4007011 on the target; parasite's: Atk2_LFSAndShield heals and shields its side) or on the skill the identity
-- table above leaves out (crewshop's ult, giantgolemnew's atk2: AddBuff, KnockUp). Each calls the original first and
-- then acts, and TakeDamage ignores the return value: it returns {lost = min(hp, dmg)}, fixed before the call
-- (hu_game_module1 144807-144812, 145042-145043), so the wrapper reaches the result only through the two checks that
-- follow the call (IsAlive, buff_effects.invulnerable; 144813-144831). The rest of what TakeDamage reads after it
-- (the defender's hp in SetHp, GetSuperiorUnit, battledata sums, stagger draws) never changes the returned lost.
-- Ported only with the state the recorder snapshots right after the call (fr.post, below), and only when the hook
-- is the single wrapper (only_wrapper) in an instance field (rawget), which the recorder can swap for a per-call one.
local SMD_POST = {
  {'crewshop', 'SuccessMakeDamage'}, {'giantgolemnew', 'SuccessMakeDamage'}, {'parasite', 'SuccessMakeDamage'},
  {'killer', 'field_SuccessMakeDamage'}}
local function smd_post(u)
  if rawget(u, 'SuccessMakeDamage') == nil then return false end
  for _, e in ipairs(SMD_POST) do
    local m = (ed.battlehero and ed.battlehero[e[1]]) or (ed.battleSkill and ed.battleSkill[e[1]])
    local f = m and m[e[2]]
    if f and only_wrapper(u.SuccessMakeDamage, U.SuccessMakeDamage, f) then return e[1] .. '.' .. e[2] .. ' (post state)' end
  end
  return false
end
-- lancer (Heroes/lancer.lua, Atk3_GetDmgCritical 265-352, installed at 1366-1369 when the unit
-- has lancer_atk3) wraps the attacker's GetDmgCritical, which CalDmgCritical calls on every hit (no draw; game_module1
-- 143195-143210 in the hot update's hu_game_module1). When the unit has lancer_atk3 and the hex distance
-- (lancer.GetDistance: edcDistance minus both units' _extraHexgonPosRadius) to the target is above 1 it returns
-- 1.5 + clamp(CritP/100 - CritD/100 + min(max(CRIT/100 - RES/100, 0), 1) x SArg0 x 100, -0.3, 1.5) (the crit
-- coefficient, with no PVE 1.03 case and no crit_arg term); otherwise it returns the default's result. Read at
-- TakeDamage entry (ASSUMED: no unit moves before CalDmgCritical); ported only when the hook is a single ed.override
-- closure over the default (only_wrapper). The result is the rate SArg0 when it applies, false when it passes through
-- to the default, nil (stays an override) otherwise.
local function lancer_crit(u, dfn)
  local m = ed.battlehero and ed.battlehero.lancer
  local f = m and m.Atk3_GetDmgCritical
  if not (f and dfn and only_wrapper(u.GetDmgCritical, U.GetDmgCritical, f)) then return nil end
  local sk = u.skills and u.skills['lancer_atk3']
  if sk and m.GetDistance(u, dfn) > 1 then return sk.info[m.atk3_critprate] end
  return false
end
HIT_LANCER = lancer_crit  -- the stage recorder (RECORDER) reuses it
-- The first unit hook the unit overrides on this side and the port does not cover -> hook, owning script function.
-- Ported wrappers are appended to `ported` by function name (check_hits counts them on matched calls).
local function unit_over(u, side, src, skill, ported, dfn)
  if not u then return false end
  for _, k in ipairs(UNIT_HOOKS) do
    local done = (k == 'CalDmgDownRule' and side == 'dfn' and windspecter_pre(u, nil) ~= nil)
      or (k == 'CalDmgCritical' and side == 'dfn' and HIT_OWN(u, k) and wheel1304_crit(u, src, skill) ~= nil
          and 'wheel_1304.unit_CalDmgCritical')
      or (k == 'GetDmgCritical' and side == 'src' and HIT_OWN(u, k) and lancer_crit(u, dfn) ~= nil
          and 'lancer.Atk3_GetDmgCritical')
      or (k == 'SuccessMakeDamage' and side == 'hero' and HIT_OWN(u, k) and (smd_identity(u, skill) or smd_post(u)))
    if type(done) == 'string' then ported[#ported + 1] = done end
    if k ~= 'GetSupportCoef' and not done and (UNIT_HOOK_SIDE[k] or side) == side and HIT_OWN(u, k) then
      return k, hook_owner(u[k])
    end
  end
  return false
end
local td = U.TakeDamage
local SMD_WRAP = setmetatable({}, {__mode = 'k'})  -- a per-call SuccessMakeDamage wrapper -> the hook it wraps
U.TakeDamage = function(self, dmg, dtype, src, skill, crit_arg, ...)
  if PROBE_PRE then PROBE_PRE(self, src, skill) end  -- set by a --probe, before the entry state is recorded
  -- every open TakeDamage frame gets a record of this inner call: who called it, how many of the frame's own draws
  -- were made, and the call-site names between the inner call and that frame (a name list: SuccessMakeDamage in it
  -- means the frame's lost was already fixed). The walk goes from the innermost open frame outwards; a stack level
  -- whose function is the original TakeDamage is the boundary of the next open frame.
  local open = {}
  for i = #HIT_STACK, 1, -1 do if HIT_STACK[i].stage == 'TakeDamage' then open[#open + 1] = HIT_STACK[i] end end
  if #open > 0 then
    -- the caller: the nearest function on the stack (up to the innermost open TakeDamage frame) that is the `new`
    -- function of an ed.override chain on a live buff hook of an open frame's units (script, the line it is defined
    -- on, the hook; the hosted bytecode has no line numbers), else the function that called TakeDamage. A unit's
    -- own TakeDamage override that tail-calls the default sits between, so the first level is not always it.
    local hookfn = {}
    for _, fr in ipairs(open) do
      for _, u in ipairs(HIT_UNITS[fr] or {}) do
        for _, b in ipairs(u.buff_list or {}) do
          for _, k in ipairs(HOOKS) do
            local f = b[k]
            for _ = 1, 64 do
              if type(f) ~= 'function' or f == B[k] then break end
              local _, new = debug.getupvalue(f, 1)
              local _, orig = debug.getupvalue(f, 2)
              if new ~= nil then hookfn[new] = k end
              f = orig
            end
          end
        end
      end
    end
    local fi = debug.getinfo(2, 'Sf')
    local caller, hook = fi and (fi.short_src .. ':' .. fi.linedefined) or '?', nil
    for lvl = 2, 200 do
      local info = debug.getinfo(lvl, 'Sf')
      if not info or info.func == td then break end
      if hookfn[info.func] then
        hook = hookfn[info.func]
        caller = info.short_src .. ':' .. info.linedefined .. ' ' .. hook
        break
      end
    end
    local k, names = 1, {}
    for lvl = 2, 200 do
      local info = debug.getinfo(lvl, 'nf')
      if not info then break end
      if info.func == td then
        local fr = open[k]
        fr.nested = true
        fr.inner = fr.inner or {}
        fr.inner[#fr.inner + 1] = {caller = caller, hook = hook or false, own_draws = #fr.draws,
                                   chain = table.concat(names, ' < ')}
        k, names = k + 1, {}
        if k > #open then break end
      elseif info.name then names[#names + 1] = info.name end
    end
    for j = k, #open do open[j].nested = true end  -- stack walk fell short: counted as nested, no record
  end
  local fx = self.buff_effects or {}
  local fr = {stage = 'TakeDamage', dmg = dmg, dtype = dtype, dfn = HIT_SNAP(self), src = HIT_SNAP(src), draws = {},
    crit_arg = crit_arg, surely = skill and skill.surelyCrit and true or false, ctx = HIT_CTX(self, src),
    src_buffs = buffs(src, skill, self, true), dfn_buffs = buffs(self, nil, nil, false, src), nested = false,
    live = self:IsAlive() and not self:IsFieldNpc() and not self:IsUnitCarrier() and true or false,
    over = false, over_by = false, unit_ported = {}}
  if not fr.live then  -- why not (the engine's own order: dead, field NPC, carrier) and who called, for the breakdown
    fr.why = not self:IsAlive() and 'dead' or self:IsFieldNpc() and 'field NPC' or 'unit carrier'
    local ci = debug.getinfo(2, 'Sn')
    fr.caller = ci and ((ci.name or '?') .. ' ' .. ci.short_src .. ':' .. ci.linedefined) or '?'
  end
  -- the summon hero's SuccessMakeDamage may be a per-call wrapper an open outer frame installed: look at the real hook
  -- (this frame installs its own over it below and puts the outer's back after the call)
  local hero = src and src.GetSummonHero and not HIT_OWN(src, 'GetSummonHero') and src:GetSummonHero()
  local smd0 = hero and rawget(hero, 'SuccessMakeDamage')
  local touched = smd0 and SMD_WRAP[smd0]
  if touched then rawset(hero, 'SuccessMakeDamage', touched) end
  -- the first overriding unit hook, defender first: (hook, owning script function, side) for the breakdown
  local k, by = unit_over(self, 'dfn', src, skill, fr.unit_ported)
  if k then fr.over, fr.over_by = k, {by, k, 'dfn'} else
    k, by = unit_over(src, 'src', src, skill, fr.unit_ported, self)
    if k then fr.over, fr.over_by = k, {by, k, 'src'} else
      k, by = unit_over(hero, 'hero', src, skill, fr.unit_ported)
      if k then fr.over, fr.over_by = k, {by, k, 'hero'} end
    end
  end
  fr.dfn.down_pre = windspecter_pre(self, src) or false
  fr.dfn.crit_add = wheel1304_crit(self, src, skill) or false
  if fr.src then fr.src.lancer_rate = src and lancer_crit(src, self) or false end
  -- the immunity flags TakeDamage reads after OnDamageAttempt (rules_hit.immune); a unit's own OnDamageAttempt
  -- could change them first, so the replay skips calls where it is overridden
  fr.dfn.imu = {invulnerable = fx.invulnerable and true or false, compatible = fx.compatible and true or false,
    pimu = fx.pimu and true or false, mimu = fx.mimu and true or false, himu = fx.himu and true or false}
  fr.own_attempt = HIT_OWN(self, 'OnDamageAttempt') and true or false
  -- past_gate (set by the CalDmgCritical wrapper) is conclusive when true, and when false only if the unit does not
  -- override CalDmgCritical (gate_seen)
  fr.past_gate, fr.gate_seen = false, not HIT_OWN(self, 'CalDmgCritical')
  HIT_GATE[fr] = self
  HIT_UNITS[fr] = {self, src}
  HIT_SKILL[fr] = skill
  HIT_STACK[#HIT_STACK + 1] = fr
  -- a ported post-state wrapper: swap the hero's hook for one that calls it and then snapshots the defender's state
  -- (fr.post), the two checks the engine makes right after the call
  local swapped
  for _, l in ipairs(fr.unit_ported) do swapped = swapped or l:find('(post state)', 1, true) end
  if swapped and hero and smd0 then
    local real = rawget(hero, 'SuccessMakeDamage')
    local w = function(h, d, ...)
      local r = real(h, d, ...)
      if d == self then
        fr.post = {alive = self:IsAlive() and true or false,
                   invulnerable = (self.buff_effects or {}).invulnerable and true or false}
      end
      return r
    end
    SMD_WRAP[w] = real
    rawset(hero, 'SuccessMakeDamage', w)
    touched = true
  end
  -- put the hook back only if it is still what this frame left there: game code can wrap the hero's
  -- SuccessMakeDamage during the call (vampire, beargirl, godbow), and restoring would drop that new hook. A hook
  -- wrapped on top of ours stays; ours passes through. The restore also runs when td raises.
  local mine = touched and rawget(hero, 'SuccessMakeDamage')
  local ok, out = pcall(td, self, dmg, dtype, src, skill, crit_arg, ...)
  if touched and rawget(hero, 'SuccessMakeDamage') == mine then rawset(hero, 'SuccessMakeDamage', smd0) end
  if not ok then error(out, 0) end
  HIT_STACK[#HIT_STACK] = nil
  HIT_GATE[fr] = nil
  HIT_UNITS[fr] = nil
  HIT_SKILL[fr] = nil
  fr.lost, fr.bCrit, fr.reason = out and out.lost, out and out.bCrit, out and out.reason
  HITS[#HITS + 1] = fr
  return out
end
-- State after the attacker's MakeDamageIncrease hooks: TakeDamage runs them after CalDmgUpRule and before the
-- defender's Division hooks and CalDmgDownRule (game_module1 143187-143247). A frame with an inner TakeDamage takes a
-- second snapshot (defender, attacker, context, both units' buffs) when its CalDmgDownRule is reached, the first
-- observable point after the Division hooks, which are the default's and change nothing on the way. Recording
-- paused: buffs() asks GetSupportCoef. A unit with its own CalDmgDownRule does not reach this wrapper: no snapshot.
local down = U.CalDmgDownRule
U.CalDmgDownRule = function(self, ...)
  local o
  for i = #HIT_STACK, 1, -1 do if HIT_STACK[i].stage == 'TakeDamage' then o = HIT_STACK[i]; break end end
  if o and o.inner and not o.late and HIT_GATE[o] == self then
    local src, skill = HIT_UNITS[o][2], HIT_SKILL[o]
    BUFF_PAUSE = true
    local d = HIT_SNAP(self)
    d.down_pre = windspecter_pre(self, src) or false
    d.crit_add = o.dfn.crit_add
    local fx = self.buff_effects or {}
    o.late = {alive = self:IsAlive() and true or false, invulnerable = fx.invulnerable and true or false,
              dfn = d, src = HIT_SNAP(src), ctx = HIT_CTX(self, src), src_buffs = buffs(src, skill, self, true),
              dfn_buffs = buffs(self, nil, nil, false, src)}
    BUFF_PAUSE = false
  end
  return down(self, ...)
end
"""
# Buff fields the recorder sets for ported wrappers; false when the wrapper does not apply to that hit
WRAPPER_FIELDS = ("wheel_coef", "lion_uses", "lady_mult", "frey_multi", "frey_division", "specter_cdv",
                  "archer_mult", "camp_cut", "fireblade_stand", "lock_hp", "green_mult",
                  "wheel_multi_off")
HIT_STAGES = ("CalDmgCritical", "CalDmgUpRule", "CalDmgDownRule", "CalDmgDefence")
TD_STAGES = ("TakeDamage",)
BUFF_STAGES = ("GetSupportCoef", "MakeDamageMulti", "MakeHpLossMulti", "OnDamagedMulti", "OnHpLossMulti",
               "OnDamagedDivision", "OnHpLossDivision", "MakeDamageDivision", "MakeHpLossDivision", "OnDamagedShield")


def install(lua):
    host.trusted(lua, RECORDER)
    host.trusted(lua, BUFF_RECORDER)
    host.trusted(lua, TD_RECORDER)


def take(lua):
    """The calls recorded since the last take(), as Python dicts (lists by index)."""
    g = lua.globals()
    hits = host.to_py(g.HITS)
    g.HITS = lua.table()
    return hits


def replay_buff(h):
    """One recorded buff hook or GetSupportCoef call through rules_hit -> ("match" | "differ", detail)."""
    st, dmg, v = h["stage"], h.get("dmg"), h.get("value") or 0
    if st == "GetSupportCoef":
        kind = None if h["kind"] == "nil" else h["kind"]
        caster = {"attribs": h["caster"]} if h.get("caster") else None
        got = rules_hit.support_coef({"attribs": h.get("owner") or {}}, caster, kind, h["coop_b"], h["coop_n"])
        want = h["out"]
    elif st in ("MakeDamageMulti", "MakeHpLossMulti"):
        got, want = rules_hit.buff_make_multi(dmg, v, h["s"]), h["out"]
    elif st in ("OnDamagedMulti", "OnHpLossMulti"):
        got, want = rules_hit.buff_on_multi(dmg, v), h["out"]
    elif st in ("OnDamagedDivision", "OnHpLossDivision"):
        got, want = rules_hit.buff_on_division(dmg, v, h["s"]), h["out"]
    elif st in ("MakeDamageDivision", "MakeHpLossDivision"):
        got, want = rules_hit.buff_division(dmg, v), h["out"]
    else:
        out, left, absorbed = rules_hit.buff_shield(dmg, h.get("dtype"), h["shield"], h.get("shield_type"))
        value = h["value_before"] - absorbed if absorbed else h["value_before"]
        if absorbed and value <= h["epsilon"]:
            value = 0
        got, want = (out, left, value), (h["out"], h["shield_after"], h["value_after"])
    return ("match", None) if got == want else ("differ", f"got {got!r}, engine {want!r}")


def gate_stop(h):
    """(port, engine) verdicts on whether a TakeDamage call stopped at the immunity gate; engine is None when the
    recorder cannot tell (the defender overrides CalDmgCritical and its override never reached the default), or when
    the defender overrides OnDamageAttempt, which runs before the gate and may change the flags recorded at entry.
    Only for calls that get to the gate: a live unit and dmg > 0."""
    port = rules_hit.immune(h.get("dtype"), h["dfn"], h["src"]) is not None
    engine = (not h["past_gate"]) if (h["past_gate"] or h["gate_seen"]) and not h["own_attempt"] else None
    return port, engine


def gate_check(h):
    """A disagreement on the gate as a differ detail, else None. Runs before any skip reason, so a skip never
    hides one; an engine reason "imu" the port does not give is one too."""
    if not (h["live"] and h["dmg"] > 0):
        return None
    port, engine = gate_stop(h)
    if engine is not None and port != engine:
        return f"immunity gate: port {'stops' if port else 'passes'}, engine {'stops' if engine else 'passes'}"
    if engine is not None and h.get("reason") == "imu" and rules_hit.immune(h.get("dtype"), h["dfn"], h["src"]) != "imu":
        return "engine took the type-immunity path, the port did not"
    return None


def buff_over(h):
    """(buff ID, hook) of the first attacker or defender buff that overrides a hook TakeDamage calls on it, or None.
    The ID names the wrapper to port next (the per-buff table check_hits prints)."""
    late = h.get("late") or {}  # the buffs a nested hit left, which the port reads from the Division hooks on
    buffs = [(h.get("src_buffs") or []) + (h.get("dfn_buffs") or []), (late.get("src_buffs") or []) +
             (late.get("dfn_buffs") or [])]
    return next(((b["id"], b["over"]) for b in buffs[0] + buffs[1] if b["over"]), None)


# Call-site names that, on the stack between an inner TakeDamage and its outer one, mean the outer's `lost` was
# already fixed (TakeDamage fixes it before SuccessMakeDamage, game_module1 / hu_game_module1 144807-144838)
AFTER_LOST = {"SuccessMakeDamage"}


LATE_HOOKS = {"MakeDamageIncrease"}  # hooks whose inner TakeDamage calls are replayed with h["late"] (rules_hit `late`)


def inner_records(h):
    """The TakeDamage calls started inside this one, as (caller, when, hook) with when "before" or "after" the
    outer's lost was fixed, or "unknown". "before": the caller is a buff hook of the outer's units (every hook in
    HOOKS runs before `lost = min(hp, dmg)`, game_module1 142776-143841); "after": SuccessMakeDamage is on the stack
    between the two; "unknown": neither (or the recorder's stack walk fell short, caller "?")."""
    inner = h.get("inner") or []
    out = []
    for i in (inner.values() if isinstance(inner, dict) else inner):
        after = AFTER_LOST & set(i["chain"].split(" < "))
        out.append((i["caller"], "after" if after else "before" if i.get("hook") else "unknown", i.get("hook") or None))
    return out or ([("?", "unknown", None)] if h["nested"] else [])


def inner_calls(h):
    return [(c, w) for c, w, _ in inner_records(h)]


def nested_skip(h, late_ok=False):
    """Skip reason for a call with an inner TakeDamage. Before the outer's lost was fixed (or at an unknown point)
    the inner hit can change the hp and shields the port read at entry; with late_ok, an inner call in a LATE_HOOKS
    hook does not skip when the recorder took the post-hook snapshot h["late"], which the port reads from that hook
    on (rules_hit.take_damage `late`). After lost (SuccessMakeDamage on the stack) the engine still returns lost 0 if
    the inner hit killed the defender or made it invulnerable (game_module1 143614-143631) and no snapshot is taken
    there, so those calls are skipped too (none occur today). The outer's own draws are separate from the inner's
    (the recorder keeps each frame's own)."""
    for caller, when, hook in inner_records(h):
        if when == "unknown":
            return "nested TakeDamage, point unknown"
        if when == "after":
            return f"nested TakeDamage after lost ({hook or caller})"
        if not (late_ok and hook in LATE_HOOKS and h.get("late")):
            return (f"nested TakeDamage in {hook}, no post-hook snapshot" if hook in LATE_HOOKS
                    else f"nested TakeDamage before lost ({hook})")
    return None


def replay_take_damage(h):
    """One whole Unit:TakeDamage call through rules_hit.take_damage, on the default path only. On the immunity
    path (rules_hit.immune) only the defender's OnDamageAttempt runs before the engine returns, so only a call that
    nests or overrides that hook is skipped there (a defender that is not live returns before it: see below); the
    port's path must also match the engine's
    (reason "imu" on a type immunity, none when invulnerable)."""
    src = h["src"]
    if not h["live"]:
        # dead, field NPC and unit carrier all return {lost = 0} at the top of the default TakeDamage, before any
        # hook, gate or draw (hu_game_module1 143982-144006; base game_module1 142776-142800,
        # the code the host runs), whatever the attacker: the port's result and the
        # engine's must both be (0, no bCrit, no reason) with no draw
        lost, crit = rules_hit.take_damage(h["dmg"], h.get("dtype"), h["dfn"], src, h["ctx"], None, [], [], live=False)
        want = (h.get("lost") or 0, h.get("bCrit"), h.get("reason"), not h["draws"])
        got = (lost, crit, None, True)
        return ("match", None) if got == want else ("differ", f"not live ({h.get('why')}): got {got!r}, engine {want!r}")
    gate = gate_check(h)
    if gate:
        return "differ", gate
    imu = h["live"] and h["dmg"] > 0 and rules_hit.immune(h.get("dtype"), h["dfn"], src)
    if imu:
        reason = (nested_skip(h)
                  or ("unit overrides OnDamageAttempt" if h["own_attempt"] else None)
                  or ("unit overrides CalDmgCritical (gate not observable)" if gate_stop(h)[1] is None else None))
        if reason:
            return "skipped", reason
        lost, crit = rules_hit.take_damage(h["dmg"], h.get("dtype"), h["dfn"], src, h["ctx"], None, [], [])
        got = (lost, crit, imu == "imu", True)  # the port draws nothing before the gate
        want = (h.get("lost") or 0, h.get("bCrit"), h.get("reason") == "imu", not h["draws"])
        return ("match", None) if got == want else ("differ", f"immune {imu}: got {got!r}, engine {want!r}")
    reason = (("no attacker" if src is None else None) or nested_skip(h, True)
              or (f"unit overrides {h['over']}" if h["over"] else None)
              or ("commander attacker" if src and src.get("what") == "BattleCommanderUnit" else None)
              or (f"buff overrides {buff_over(h)[1]}" if buff_over(h) else None)
              or ("defence hook, ignoreDef or useSkillAttribs" if src and (src["ignoreDef"] or src["useSkillAttribs"])
                  else None))
    if reason:
        return "skipped", reason
    ctx = h["ctx"]
    tags = ctx["unit_tags"]
    ctx["unit_tags"] = dict(enumerate(tags, 1)) if isinstance(tags, list) else tags
    draws = iter(h["draws"])
    late = h.get("late") if h["nested"] else None
    if late:
        tags = late["ctx"]["unit_tags"]
        late["ctx"]["unit_tags"] = dict(enumerate(tags, 1)) if isinstance(tags, list) else tags
        late = dict(late, src_buffs=late.get("src_buffs") or [], dfn_buffs=late.get("dfn_buffs") or [])
    try:
        lost, crit = rules_hit.take_damage(h["dmg"], h.get("dtype"), h["dfn"], src, ctx, draws.__next__,
                                           h.get("src_buffs") or [], h.get("dfn_buffs") or [],
                                           h.get("crit_arg"), h["surely"], late, h.get("post"))
    except rules_hit.Unsupported as e:
        return "unsupported", str(e)
    # more engine draws than the port are expected: after HP loss, CheckThump/CheckResistance may draw (stagger);
    # the port's draws are checked as the first ones of the call by taking them in order
    # the engine's bCrit by Lua truthiness: wheel_1304 returns crit_arg itself, and a numeric 0 is true in Lua;
    # bool() would make it false
    want = (h.get("lost") or 0, (h.get("bCrit") is not None and h.get("bCrit") is not False) if h.get("lost") else None)
    return ("match", None) if (lost, crit) == want else ("differ", f"got {(lost, crit)!r}, engine {want!r}")


def replay(h):
    """Run one recorded call through rules_hit -> ("match" | "differ" | "unsupported" | "skipped", detail)."""
    if h["stage"] in BUFF_STAGES:
        return replay_buff(h)
    if h["stage"] in TD_STAGES:
        return replay_take_damage(h)
    dfn, src, ctx, stage = h["dfn"], h["src"], h["ctx"], h["stage"]
    tags = ctx["unit_tags"]  # to_py makes {[1] = row} a list
    ctx["unit_tags"] = dict(enumerate(tags, 1)) if isinstance(tags, list) else tags
    draws = iter(h["draws"])
    rand = draws.__next__
    try:
        if src is None:
            return "skipped", "no attacker"
        if stage == "CalDmgCritical":
            if src["own_crit"] and "lancer_rate" not in src:  # lancer's wrapper is ported (src["lancer_rate"])
                return "skipped", "GetDmgCritical overridden by something other than lancer.Atk3_GetDmgCritical"
            got = list(rules_hit.crit(h["dmg"], dfn, src, ctx, rand, h.get("crit_arg"), h["surely"]))
            want = [h["out"], bool(h.get("flag"))]
        elif stage == "CalDmgUpRule":
            got, want = rules_hit.up_rule(h["dmg"], h.get("dtype"), dfn, src, ctx, rand), h["out"]
        elif stage == "CalDmgDownRule":
            if src["own_down"]:
                return "skipped", "CalIgnoreDmgDownRule overridden"
            got, want = rules_hit.down_rule(h["dmg"], dfn, src, ctx), h["out"]
        else:
            if src["own_def"] or src["ignoreDef"] or src["useSkillAttribs"]:
                return "skipped", "defence hook, ignoreDef or useSkillAttribs"
            got, want = rules_hit.defence(h["dmg"], h.get("dtype"), dfn, src), h["out"]
    except rules_hit.Unsupported as e:
        return "unsupported", str(e)
    if next(draws, None) is not None:
        return "differ", "fewer draws than the engine"
    return ("match", None) if got == want else ("differ", f"got {got!r}, engine {want!r}")
    # StopIteration from rand() (more draws than the engine) propagates: a port bug, not a data case


RANGES = [(1000, 20000), (100000, 110000), (200000, 212000), (300000, 310000)]  # where single-field groups live
FIND = """function(lo, hi) local o = {}
  for g = lo, hi do local ok, f = pcall(ed.lookupBattleConfig, 'BattleGroup', 'FieldIDs', g)
    if ok and f and #f == 1 then o[#o + 1] = g end end
  return o end"""


def groups(lua, every):
    """Every `every`-th single-field BattleGroup ID in RANGES, in ID order."""
    find, out = lua.eval(FIND), []
    for lo, hi in RANGES:
        t = find(lo, hi)
        out += [t[i] for i in range(1, len(t) + 1)][::every]
    return out


def parse_teams(spec, level=100, quality=4, ep_level=None):
    """The --teams text as hero teams: one team per comma-separated tid range `lo-hi`, every hero a msg.Hero dict
    with `level` and `quality`, and `epLevel` (the season level) only when `ep_level` is given (0 is kept). ValueError
    naming the text for a range that is not two numbers or has its bounds swapped, and for a level or quality below 1."""
    if level < 1 or quality < 1:
        raise ValueError(f"level {level}, quality {quality}: both must be 1 or more")
    extra = {} if ep_level is None else {"epLevel": ep_level}
    teams = []
    for r in spec.split(","):
        try:
            lo, hi = (int(x) for x in r.split("-"))
        except ValueError:
            raise ValueError(f"--teams: {r!r} is not a tid range lo-hi") from None
        if hi < lo:
            raise ValueError(f"--teams: {r!r} has its bounds swapped")
        teams.append([{"tid": t, "level": level, "quality": quality, **extra} for t in range(lo, hi + 1)])
    return teams


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    install(lua)
    return lua


# --probe wheel1304: forced state for wheel_1304's CalDmgCritical wrapper, whose HP adds the plain run barely
# exercises (its hits are mostly lethal, and the attacker's ultimecount is never 1 there). After each stage is set
# up, wheel_1304's skill_Update is wrapped so that the boss's ultimecount stays 1 and the camp-1 heroes get HP x 10
# once; every number is then still the engine's own, only the state is forced. Group 104644 (where the script
# runs), 40 teams of tids 1-200 in fives, 1 seed. The probe also replays each wrapper call with `manual` (and so
# `second`) off and with `second` off, to show the checker catches a port without them.
PROBE_GROUP, PROBE_TEAMS = 104644, ",".join(f"{lo}-{lo + 4}" for lo in range(1, 200, 5))
WHEEL1304_PROBE = r"""
local m = ed.battleSkill and ed.battleSkill.wheel_1304
if not m or m.probe_patched then return end
m.probe_patched = true
local orig = m.skill_Update
m.skill_Update = function(o, self, ...)
  local r = orig(o, self, ...)
  if self.moouboss then self.moouboss.ultimecount = 1 end
  if not self.probe_big then
    self.probe_big = true
    for _, u in ipairs(ed.BattleEngine:ForEachAliveHeroUnit(1)) do
      u.attribs.HP = u.attribs.HP * 10; u.hp = u.attribs.HP
    end
  end
  return r
end
"""


# --probe lockhp: forced state for buff 4005037's OnFinalDamaged (wheel_common_lockhp), whose share (0.15 in group
# 104644, the only group of the plain run that has it) never binds there: the locked unit stays near full hp.
# wheel_common_lockhp's skill_Update is wrapped so that, after each update, the locked unit's lockhp_hp is set to
# its hp/HP - 1e-6 (not below 0); the wrapper then caps the next hit at hp - HP x share (about 1e-6 x HP) or, once
# hp is at or below share x HP, zeroes it, with the engine's own numbers. Same group and teams as wheel1304. Each
# matched call with the field is replayed with the field stripped. The module loads with the first battle that uses
# it, so a fresh runtime's first battle runs unpatched.
LOCKHP_PROBE = r"""
local m = ed.battleSkill and ed.battleSkill.wheel_common_lockhp
if not m or m.probe_patched then return end
m.probe_patched = true
local orig = m.skill_Update
m.skill_Update = function(o, self, ...)
  local r = orig(o, self, ...)
  local u = self.lockhp_unit
  if u then u.lockhp_hp = math.max(u.hp / u.attribs.HP - 1e-6, 0) end
  return r
end
"""
# --probe greenmage: forced state for buff 3601's MakeDamageMulti (Heroes/greenmage.lua), whose two hits in the plain
# run are lethal, so lost = min(hp, dmg) hides the factor. greenmage's atk2_TakeEffectOn is wrapped so that, the
# first time it runs in a battle, every live unit of the other camp gets HP x 10 (hp set to it). Group 206666, 40
# teams of tids 1-200 in fives, 1 seed; teams without greenmage add nothing. greenmage's Init_hero copies the
# module's atk2_TakeEffectOn into the skill at setup (decompiled greenmage.lua 1736-1740), and the probe patches the
# module after host.stage, so in a fresh runtime the first greenmage battle runs unpatched.
GREEN_PROBE = r"""
local m = ed.battlehero and ed.battlehero.greenmage
if not m then return end
PROBE_GREEN_DONE = false
if m.probe_patched then return end
m.probe_patched = true
local orig = m.atk2_TakeEffectOn
m.atk2_TakeEffectOn = function(o, self, target, ...)
  local r = orig(o, self, target, ...)
  if not PROBE_GREEN_DONE and self.caster then
    PROBE_GREEN_DONE = true
    local C = ed.BattleCamp
    local other = self.caster.camp == C.player and C.enemy or C.player
    for _, u in ipairs(ed.BattleEngine:ForEachAliveUnit(other)) do
      u.attribs.HP = u.attribs.HP * 10; u.hp = u.attribs.HP
    end
  end
  return r
end
"""
# --probe lancer: forced state for Heroes/lancer.lua's Atk3_GetDmgCritical, whose two hits in the plain run give
# the wrapper little to show (its coefficient only matters on a crit that does not kill). The units exist only once
# the battle runs, so the recorder calls PROBE_PRE (when set) at the top of each TakeDamage, which gives each defender
# HP x 1000 (hp set to it) at its first hit and every skill a unit with lancer_atk3 hits with surelyCrit (TakeDamage
# reads it, game_module1 143180-143185 of the hot update's decompile), so every lancer hit crits and few kill. Group
# 303097 (where lancer shows), 40 teams of tids 1-200 in fives, 1 seed. Each matched call where the wrapper applies is
# replayed with its rate stripped.
LANCER_PROBE = r"""
PROBE_PRE = function(self, src, skill)
  if not self.probe_big then
    self.probe_big = true
    self.attribs.HP = self.attribs.HP * 1000; self.hp = self.attribs.HP
  end
  if skill and src and src.skills and src.skills['lancer_atk3'] then skill.surelyCrit = true end
end
"""
PROBES = {"wheel1304": (PROBE_GROUP, WHEEL1304_PROBE), "lockhp": (PROBE_GROUP, LOCKHP_PROBE),
          "greenmage": (206666, GREEN_PROBE), "lancer": (303097, LANCER_PROBE)}


def reaches(h, hook):
    """True when a TakeDamage call got as far as a ported wrapper's hook: CalDmgCritical (and every buff hook,
    which all come after it) only past the immunity gate with dmg > 0; SuccessMakeDamage only when lost > 0.
    shortcut: OnFinalDamaged wrappers (lion_uses, fireblade_stand) count once past the gate, although shields may
    have taken dmg to 0 before that hook."""
    if hook == "SuccessMakeDamage":
        return (h.get("lost") or 0) > 0
    return h["dmg"] > 0 and h["past_gate"]


def probe_mutations(h, tally, probe="wheel1304"):
    """--probe: on a matched call that reached the wrapper, replay it with the wrapper's field switched off (lockhp,
    greenmage) or the adds switched off (wheel1304)."""
    if probe == "lancer":
        rate = (h["src"] or {}).get("lancer_rate")
        if isinstance(rate, (int, float)) and not isinstance(rate, bool) and reaches(h, "CalDmgCritical"):
            tally["wrapper calls matched"] += 1
            tally["crit"] += bool(h.get("bCrit"))
            tally["rate stripped: differ"] += replay(dict(copy.deepcopy(h), src=dict(h["src"], lancer_rate=False)))[0] == "differ"
        return
    if probe in ("lockhp", "greenmage"):
        field, side = ("lock_hp", "dfn_buffs") if probe == "lockhp" else ("green_mult", "src_buffs")
        if not reaches(h, "CalDmgCritical") or not any(b.get(field) is not None and b.get(field) is not False
                                                  for b in h.get(side) or []):
            return
        tally["wrapper calls matched"] += 1
        if probe == "lockhp":  # which branch: share >= hp/HP zeroes the hit, else the cap may apply
            tally["share >= hp/HP"] += any(isinstance(b.get(field), dict) and b[field]["share"] >= h["dfn"]["hp"] /
                                           h["dfn"]["attribs"]["HP"] for b in h.get(side) or [])
        g = copy.deepcopy(h)
        for b in g.get(side) or []:
            b[field] = False
        tally["field stripped: differ"] += replay(g)[0] == "differ"
        return
    add = h["dfn"].get("crit_add")
    if not (isinstance(add, dict) and reaches(h, "CalDmgCritical")):
        return
    tally["wrapper calls matched"] += 1
    tally["with both adds"] += bool(add.get("manual") and add.get("second"))
    for name, off in (("manual off", {"manual": False, "second": False}), ("second off", {"second": False})):
        if name == "second off" and not add.get("second"):
            continue
        g = copy.deepcopy(h)
        g["dfn"]["crit_add"] = dict(add, **off)
        tally[f"{name}: differ"] += replay(g)[0] == "differ"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=100, help="take every n-th single-field BattleGroup (default 100)")
    ap.add_argument("--groups", help="comma-separated BattleGroup IDs instead of --every")
    ap.add_argument("--seeds", type=int, default=2, help="seeds per battle, from rng.battle_seeds (default 2)")
    ap.add_argument("--teams", default="1-5,6-10,11-15", help="hero tid ranges, one team each; level 100, quality 4")
    ap.add_argument("--level", type=int, help="level of every hero (default 100)")
    ap.add_argument("--quality", type=int, help="quality of every hero (default 4)")
    ap.add_argument("--ep-level", type=int, help="epLevel (season level) of every hero (default: not set)")
    ap.add_argument("--probe", choices=sorted(PROBES), help="forced-state probe (see *_PROBE); sets the battles")
    a = ap.parse_args(argv)
    given = {k: v for k, v in (("level", a.level), ("quality", a.quality), ("ep_level", a.ep_level)) if v is not None}
    if a.probe:
        if given:
            ap.error("--probe sets its own teams: it takes no --level, --quality or --ep-level")
        a.groups, a.teams, a.seeds = str(PROBES[a.probe][0]), PROBE_TEAMS, 1
    try:
        teams = parse_teams(a.teams, **given)
    except ValueError as e:
        ap.error(str(e))
    probe = Counter()
    lua = runtime()
    gids = [int(g) for g in a.groups.split(",")] if a.groups else groups(lua, a.every)
    count, first, failed, cats, nonzero, skips = Counter(), {}, Counter(), Counter(), Counter(), Counter()
    imu, gate, by_buff, by_unit, wrapped = Counter(), Counter(), Counter(), Counter(), Counter()
    by_inner, post_mut, lancer_mut, stage_mut = Counter(), Counter(), Counter(), Counter()
    unlive, unlive_dmg, unlive_mut = Counter(), {}, Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                try:
                    st = host.stage(lua, g, team, seed=seed)
                    if a.probe:
                        lua.execute(PROBES[a.probe][1])
                    host.run(lua, st)
                except (RuntimeError, ValueError) as e:  # the engine is left mid-battle: start a new one (host caveat)
                    failed[str(e).split(";")[0][:100]] += 1
                    lua = runtime()
                    continue
                for h in take(lua):
                    kind, detail = replay(h)
                    count[h["stage"], kind] += 1
                    first.setdefault((h["stage"], kind, detail), (g, seed, team[0]["tid"]))
                    stage_rate = (h.get("src") or {}).get("lancer_rate") if h["stage"] == "CalDmgCritical" else None
                    if kind == "match" and isinstance(stage_rate, (int, float)) and not isinstance(stage_rate, bool):
                        stage_mut["CalDmgCritical matched with lancer_rate"] += 1  # mutation: rate stripped
                        stage_mut["rate stripped: differ"] += replay(
                            dict(copy.deepcopy(h), src=dict(h["src"], lancer_rate=False)))[0] == "differ"
                        if a.probe == "lancer":
                            stage_mut["crit"] += bool(h.get("flag"))
                    if kind == "skipped" and h["stage"] in TD_STAGES:
                        skips[detail.split(" overrides ")[0] + " overrides" if " overrides " in detail else detail] += 1
                        if detail.startswith("buff overrides"):
                            by_buff[buff_over(h)] += 1
                        if detail.startswith("unit overrides") and h.get("over_by"):
                            by_unit[tuple(h["over_by"])] += 1
                    if h["stage"] in TD_STAGES and not h["live"]:
                        key = (h["why"], h["caller"], h.get("dtype"), h.get("lost"), h.get("bCrit"), h.get("reason"),
                               len(h["draws"]), kind)
                        unlive[key] += 1
                        unlive_dmg.setdefault(key, set()).add(h["dmg"])
                        if kind == "match":  # mutation: the same call replayed as if the defender were live
                            mk, md = replay(dict(copy.deepcopy(h), live=True))
                            unlive_mut[f"{mk}: {md}"] += 1
                    if h["stage"] in TD_STAGES:
                        for caller, when in inner_calls(h):
                            by_inner[caller, when, kind] += 1
                    if h["stage"] == "GetSupportCoef":
                        nonzero[h["stage"]] += h["out"] != 1
                    elif h["stage"] in TD_STAGES:
                        if kind == "match":  # wrappers that ran with a field that changed something to check
                            if reaches(h, "CalDmgCritical"):
                                for b in (h.get("src_buffs") or []) + (h.get("dfn_buffs") or []):
                                    wrapped.update(k for k in WRAPPER_FIELDS
                                                   if b.get(k) is not None and b.get(k) is not False)
                            wrapped.update(f for f in h.get("unit_ported") or []  # ported unit hook wrappers
                                           if reaches(h, f.split(".")[-1].replace("unit_", "").split(" ")[0]))
                            rate = (h["src"] or {}).get("lancer_rate")
                            if isinstance(rate, (int, float)) and not isinstance(rate, bool) and reaches(h, "CalDmgCritical"):
                                lancer_mut["applies (matched)"] += 1
                                lancer_mut["rate stripped: differ"] += replay(
                                    dict(copy.deepcopy(h), src=dict(h["src"], lancer_rate=False)))[0] == "differ"
                            if h.get("post"):  # post-state replay: the state is forced alive, not invulnerable
                                post_mut["matched with the post state"] += 1
                                post_mut["defender dead or invulnerable after it"] += not (
                                    h["post"]["alive"] and not h["post"]["invulnerable"])
                                forced = dict(copy.deepcopy(h), post={"alive": True, "invulnerable": False})
                                post_mut["forced alive, not invulnerable: differ"] += replay(forced)[0] == "differ"
                                dead = dict(forced, post={"alive": False, "invulnerable": False})
                                post_mut["forced dead (the check can fail): differ"] += replay(dead)[0] == "differ"
                            if a.probe:
                                probe_mutations(h, probe, a.probe)
                        if h["live"] and h["dmg"] > 0:
                            path = rules_hit.immune(h.get("dtype"), h["dfn"], h["src"])
                            if path:
                                imu[path, kind] += 1
                            port, engine = gate_stop(h)
                            gate[port, engine] += 1
                    elif h["stage"] in BUFF_STAGES:
                        nonzero[h["stage"]] += bool(h.get("value") or h.get("shield"))
                    else:
                        cats[h["ctx"]["mode_category"]] += 1
    n = len(teams) * len(gids) * a.seeds
    print(f"{n - sum(failed.values())} of {n} battles ran ({len(gids)} groups); calls by mode category: {dict(cats)}")
    for st in HIT_STAGES + BUFF_STAGES + TD_STAGES:
        m = sum(v for (s, _), v in count.items() if s == st)
        extra = ", {} {}".format(nonzero[st], "not 1" if st == "GetSupportCoef" else "with a nonzero buff value") \
            if st in BUFF_STAGES else ""
        print(f"{st}: matched {count[st, 'match']} of {m} ({count[st, 'unsupported']} unsupported, "
              f"{count[st, 'skipped']} skipped, {count[st, 'differ']} differ{extra})")
    if imu:
        print("  TakeDamage on the immunity path:", ", ".join(f"{p} {k} {n}" for (p, k), n in sorted(imu.items())))
    if gate:
        name = {True: "stops", False: "passes", None: "unknown"}
        print("  TakeDamage immunity gate (port/engine):",
              ", ".join(f"{name[p]}/{name[e]} {n}" for (p, e), n in sorted(gate.items(), key=str)))
    if skips:
        print("  TakeDamage skipped by reason:", ", ".join(f"{r} {n}" for r, n in skips.most_common()))
    if wrapped:
        print("  TakeDamage matched with a wrapper that ran (field set), by field:",
              ", ".join(f"{k} {n}" for k, n in wrapped.most_common()))
    if by_buff:
        print("  TakeDamage skipped for a buff override, by (buff, hook):",
              ", ".join(f"{i} {k} {n}" for (i, k), n in by_buff.most_common()))
    if by_unit:
        print("  TakeDamage skipped for a unit override, by (script function, hook, side):",
              ", ".join(f"{u} {k} {side} {n}" for (u, k, side), n in by_unit.most_common()))
    if lancer_mut:
        print("  lancer GetDmgCritical wrapper (src lancer_rate):", ", ".join(f"{k} {n}" for k, n in lancer_mut.items()))
    if stage_mut:
        print("  lancer GetDmgCritical wrapper, CalDmgCritical stage (src lancer_rate):", ", ".join(f"{k} {n}" for k, n in stage_mut.items()))
    if post_mut:
        print("  SuccessMakeDamage post-state wrappers (rules_hit `post`):", ", ".join(f"{k} {n}" for k, n in post_mut.items()))
    if unlive:
        print("  TakeDamage on a defender that is not live, by (why, function defined at, dtype, lost, bCrit, reason, draws, result), "
              "with the damages seen:")
        for k, n in unlive.most_common():
            dm = sorted(unlive_dmg[k])
            print(f"    {n} x {k}: dmg {dm[:6]}{' ...' if len(dm) > 6 else ''}")
        print("    mutation (live=False not honoured):", ", ".join(f"{k} {n}" for k, n in unlive_mut.items()))
    if by_inner:
        print("  nested TakeDamage, one row per inner call, by (caller, before/after the outer's lost):")
        rows = sorted({(c, w) for c, w, _ in by_inner})
        for c, w in sorted(rows, key=lambda r: -sum(v for (c2, w2, _), v in by_inner.items() if (c2, w2) == r)):
            print(f"    {c} {w}: " + ", ".join(f"{k} {by_inner[c, w, k]}" for k in ("match", "differ", "skipped", "unsupported")
                                               if by_inner[c, w, k]))
    if a.probe:
        print(f"  probe {a.probe}:", ", ".join(f"{k} {n}" for k, n in probe.items()))
    for (st, kind, detail), where in first.items():
        if kind != "match":
            print(f"  first {st} {kind} (group, seed, first tid {where}): {detail}")
    for e, v in failed.most_common():
        print(f"  {v} battles failed: {e}")
    return 1 if any(k == "differ" for _, k in count) else 0


if __name__ == "__main__":
    raise SystemExit(main())
