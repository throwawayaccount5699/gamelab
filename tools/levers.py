"""OPT-45 step 3: the account-wide upgrade catalog, as lever specs applied to a copy of the battle input.

Why: a stage line stops at a blocker no saved team beats. Before the player spends, the question is which upgrade of
the whole account (not one hero, as `tools.what_if` does) would flip it. A lever names one such upgrade; `apply`
turns it into a changed copy of the `BtData` and the roster, with its gate (can the player take that step now) and
its cost (as vectors, never converted between currencies). This module plays no battle and reads no account file:
the config comes from the hosted engine (`load_rules`), the account from the caller (`LeverContext`).

Spec grammar (`parse`, canonical `text`), one lever per spec:
  none                        nothing changes (the baseline)
  resonance=+N                every roster hero becomes max(own epLevel, Knight.epLv + N)
  gear:JOB=max | gear:JOB=+N  season gear (EquipEp) of one class, `max` being the client's forge; `gear:all=...` takes
                              every class on the account
  basegear:JOB=+N | =max      base gear (Equip) of one class
  pet:CAMP=+N                 camp pet level (CAMP = the UnitCamp number)
  artifact:TID=+N             artifact level (TID = a fairy id, or `played` for the team's artifact)
  days=+N                     days waited: the daily buff of N days later
  hero:<what_if spec>         one hero through tools.what_if, e.g. `hero:7:epLevel=+10`
JOB is a UnitJob number or name (tank soldier mage support archer ranger); N is a whole number of at least 1; a
missing value, `+0`, a negative, text, an unknown kind and (for gear) a class the account does not have are errors.

Gear is the client's forge (READ IN CODE, hu_game_common2.lua, `ed.EquipUtils` / `EpEquipData`): each slot has its own
chain. The next row is the row at `NextLevelID`, else at `NextLevelID` plus the row's millions prefix (EquipEp ids
are `<season prefix>000000 + n`; MEASURED from config: 6,912 of 6,912 non-terminal EquipEp rows resolve through the
prefix and 0 directly; Equip rows resolve directly). A slot keeps its job and position along the chain.
  - Target: the forge offers the piece at the account's forging level L, not the next chain row. `GetForgingEquip`
    (80440-80668) builds the target from job, position and L = `EquipForgingLevelEp[GetForgingLevel(true)].ForgingLevel`
    (`GetForgingLevel`, 80290-80384: the sum of the knight heroes' epLevel, their level when absent, / 5, floored to a
    multiple of 5, 1 when that is 0, else min(Param Knight_MaxEpLevel, it); 1 when the knight is not open); a slot at or
    above L is not offered a piece. MEASURED: `EquipIndexEp.ID[job][position][RequireLevel]` is the row itself on 6,948
    of 6,948 EquipEp rows, so the target is the slot's own chain row whose `RequireLevel` is L.
  - Price: the target row's whole `ForgingCost`, once per slot, however many rows it jumps. `CastingEnoughToForging`
    (84906-84972) reads `EquipEp.ForgingCost` of the piece's own tid, the price button shows the target's
    (`_showForging`, 179856-179894), and the request `Forge(job, position, 0, target tid)` sends the target tid
    (180108-180122). That the server charges what the client checks is ASSUMED (no forge reply read yet). No refund is
    priced: recycling is its own request.
  - Not used: `NextLevelInnerKnightLimit`, `CanEnhanceMaxLevel`, `EnoughToEnhance` and `GetUpToNextAssets` have no
    call site outside each other (MEASURED, grep over every `hu_*.lua`), so neither their gate nor `UpToTotalCost`
    prices a gear step.
  - `max` moves each slot below L to the row at L; a slot at or above L stays; when no row of the chain has
    `RequireLevel` exactly L the slot stays with a warning. With nothing to move it is valid, changes nothing and says
    "no step open". `+N` (the step's own reading of "a slot already above the target stays", ASSUMED: the class's
    target is its lowest slot's chain position + N; every slot below it walks up to it) is a probe: it is open only when
    every moved slot lands on L, else it is applied and "locked (the forge offers only the piece at the forging level)";
    a `+N` that runs past a chain's last row is an error.
  - Base gear (Equip): `GetForgingEquip` serves both tables; its gate is not read, so a requested step is priced at the
    target row and reported "not evaluated" and `max` plays nothing.
  - shortcut: when the piece at L is not affordable the client offers the top piece of a lower section above the
    worn level (the loop at the end of `GetForgingEquip`); not modelled. `max` always means the piece at L.
Resonance (READ IN CODE, hu_game_common1.lua): the level a hero may reach is capped by `SeasonPhase.Level` of the
current phase (`GetMaxEpTimeStampKnightLevel(false)`, 390756-390812) and Param Knight_MaxEpLevel; a hero may train
while `epLevel - Knight.epLv < Knight_KnightLevelLimit` (`IsEpKnightCanUpgrade`, 396378-396393; the gap is Param
Knight_KnightLevelLimit, 396419), see "Resonance beyond the gap" below. The
cost is per knight hero (`GetLevelUpCost`, 393900-393978, and the bulk loop over `GetKnightHeroes`, 396613 on):
`UnitEpLevel.UpToTotalCost` of the target minus that of its own level, summed over the knight heroes only (the
pentagram level then reaches every hero: `AddPentagramEpLevel`, 395850-395869). Rule `UseEpGrowth` (module1 47040): when the
caller passes the stage rule's flags in `ctx.rule` and it is false, the gate is "locked (rule UseEpGrowth is false)".
No rule is read for gear (none found in `EpEquipsAttribs` callers; ASSUMED always read).

Pet (READ IN CODE, hu_game_common1.lua): a step from level L to L+1 is open when (a) if L+1 starts a new phase
(`CheckPetIsPhaseUp`, 255988-256016), `CampPetPhase[camp][phase of L+1].PhaseUnlockCondition` holds
(`CheckPetPhaseUnlock`, 256018-256042 and the caller at 257428; the grammar is `true` or `IsSeasonPhase(n)` joined by
` or `, `IsSeasonPhase(n)` is `GetSeasonPhase() == n`, 84909-84917; any other text is "not evaluated"), and (b) the
gap holds (`IsReachLevelGap`, 257328-257385): not `LevelLimit(camp, phase of L+1) <= L - lowest level of all pets`.
The other pets stay as they are, so a +N is open only for the steps the gap allows (the lowest pet itself has gap 0,
and its own rise lifts the lowest level only up to the next-lowest pet). The cost of reaching level l is
`CampPetLevel[camp][l].UpToCost` (`GetNowShowPetLevelUpCost`, 257030-257059), summed over the steps. Rule `UseCampPet`
false in `ctx.rule` makes the gate "locked".
Artifact (READ IN CODE, hu_game_module6.lua `IsMeetFairyKnightLevelUp`, 185526-185566): the step to level l is open
when `FairyLevel[tid][l].UnlockKnightLevel` (0 or absent: open) <= Knight.epLv + 240 (`GetMnMaxKnightLevel`, 185568)
for a season artifact (`Fairy.SeasonType` not the default season `Mn`), else <= Knight.lv. `GetKnightEpLevel` reads
`knightEpLevel`, set from `Knight.epLv` at login (`InitKnightInfo`, 395630-395660) and, after any change of the knight
heroes, from the epLevel of the last of them in epLevel-descending order, i.e. the lowest (`_sortKnight`, 395906-395975).
The level is capped by `Fairy.MaxLevel`; the cost of level l is `FairyLevel[tid][l].UpToCost`, summed from
the next level to the target (READ IN CODE, `GetLevelUpCost`, hu_game_module6.lua 184108-184175). `Result.artifact` holds {tid: new level}, because the evaluator's artifact swap replaces the
data's fairies.
Days: `phase_buff.phase_buff` at `ctx.now + N days` replaces the daily buff (`apply_buff`); on a regular line (2, 3), when
no row is due, or when the buff does not change, it is valid with no change and the note "no effect" (not offered).
Hero: `what_if.apply` on the roster hero; its change lines carry hero ids and levels, so they go to `Result.detail`
(verbose only) and `changes` holds a count.
Resonance beyond the gap: a hero trains while `epLevel - Knight.epLv < gap`, so one round reaches Knight.epLv + gap.
MEASURED (8 of 8 captured logins): Knight.epLv equals the lowest epLevel of the knight heroes, as the client's
`_sortKnight` computes it, so a larger +N is reached by levelling the knight heroes in turn and is gated on the phase cap
alone. The server's own rule for Knight.epLv was not read.

Hero quality, awakening and mastery costs (READ IN CODE, hu_game_common1.lua, the client's hero data class): each step
is charged separately and a several-step cost is the sum of its steps (`GetSkillUpgradeCost` 390562-390624 prices one
step: the `Cost` of `MasteryLevel[hero][masteryLevel + 1]` (level read at 388142-388151) or of `Awake[hero][awakenLevel
+ 1]` (388190-388197), as a list of triples; a quality step is `UnitQuality[hero].UpCost[quality + 1]` (`GetGrowUpCost`
386880-386941, which takes exactly one triple, else no cost; the multi-step form 394029-394087 is `TotalUpCost` of the
target minus that of the start). Here a quality, awakening or mastery rise from level a to b is the sum of the rows
a+1..b (for quality, `UpCost`; MEASURED on the pack for one hero: the sum of the `UpCost` rows equals the `TotalUpCost`
difference). A missing row, a hero with no Awake rows, a row that is not a triple (quality) and a CostGroup row stay
unresolved. That the several steps are bought one after the other (no discount for a batch) is ASSUMED.
Gate values: `open`, `locked (why)`, `not evaluated (why)`. A cost row of an asset type other than 1 (item) and
1001 (currency) goes to `unresolved`, never into a balance (as `tools.what_if`). The apply never mutates its inputs.
"""
import math
import re
from dataclasses import dataclass, field

from tools import phase_buff, what_if

JOBS = {"tank": 1, "soldier": 2, "mage": 3, "support": 4, "archer": 5, "ranger": 6}  # READ IN CODE: enumx UnitJob
JOB_NAMES = {v: k for k, v in JOBS.items()}
KINDS = ("none", "resonance", "gear", "basegear", "pet", "artifact", "days", "hero")


class LeverError(ValueError):
    """A spec that does not parse or a step the config rules out."""


@dataclass(frozen=True)
class Lever:
    kind: str
    target: object = None  # gear/basegear: UnitJob number or "all"; pet: camp; artifact: tid or "played"
    amount: int = None  # the N of `+N`
    maximum: bool = False  # `max`
    spec: str = None  # hero: the canonical what_if spec


def _job(text, spec):
    t = text.strip().lower()
    if t in JOBS:
        return JOBS[t]
    if t.isdigit() and int(t) in JOB_NAMES:
        return int(t)
    raise LeverError(f"{spec!r}: unknown class {text!r} (one of {', '.join(JOBS)} or 1-6)")


def _plus(text, spec, allow_max=False):
    t = text.strip()
    if t == "max" and allow_max:
        return None, True
    m = re.fullmatch(r"\+(\d+)", t)
    if not m:
        raise LeverError(f"{spec!r}: value must be '+N' with N a whole number of 1 or more"
                         + (" or 'max'" if allow_max else "") + f", not {text!r}")
    n = int(m.group(1))
    if n < 1:
        raise LeverError(f"{spec!r}: '+0' changes nothing, the step must be at least +1")
    return n, False


def parse(text):
    """-> Lever from a spec text; LeverError when the text is not in the grammar (module docstring)."""
    spec = (text or "").strip()
    if spec == "none":
        return Lever("none")
    if spec.startswith("hero:"):
        try:
            tid, edits = what_if.parse_spec(spec[5:])
        except what_if.WhatIfError as e:
            raise LeverError(f"{spec!r}: {e}") from None
        return Lever("hero", spec=what_if.spec_text(tid, edits))
    head, eq, value = spec.partition("=")
    kind, colon, target = head.partition(":")
    kind = kind.strip()
    if kind not in KINDS or kind in ("none", "hero"):
        raise LeverError(f"{spec!r}: unknown lever kind {kind!r} (one of {', '.join(KINDS)})")
    if not eq or not value.strip():
        raise LeverError(f"{spec!r}: no value (write {kind}{':X' if kind in ('gear', 'basegear', 'pet', 'artifact') else ''}=+N)")
    if kind in ("resonance", "days"):
        if colon:
            raise LeverError(f"{spec!r}: {kind} takes no target")
        return Lever(kind, amount=_plus(value, spec)[0])
    if not colon or not target.strip():
        raise LeverError(f"{spec!r}: {kind} needs a target ({kind}:X=+N)")
    target = target.strip()
    if kind in ("gear", "basegear"):
        if target == "all" and kind == "gear":
            job = "all"
        else:
            job = _job(target, spec)
        n, mx = _plus(value, spec, allow_max=True)
        return Lever(kind, job, n, mx)
    if kind == "pet":
        if not target.isdigit():
            raise LeverError(f"{spec!r}: pet camp must be a number")
        return Lever(kind, int(target), _plus(value, spec)[0])
    if not (target.isdigit() or target == "played"):
        raise LeverError(f"{spec!r}: artifact must be a fairy id or 'played'")
    return Lever(kind, int(target) if target.isdigit() else target, _plus(value, spec)[0])


def text(lever):
    """The canonical spec text of a Lever (`parse(text(x)) == x`)."""
    k = lever.kind
    if k == "none":
        return "none"
    if k == "hero":
        return "hero:" + lever.spec
    value = "max" if lever.maximum else f"+{lever.amount}"
    if k in ("resonance", "days"):
        return f"{k}={value}"
    t = lever.target
    if k in ("gear", "basegear"):
        t = t if t == "all" else JOB_NAMES[t]
    return f"{k}:{t}={value}"


# ---- the rules from the config ----------------------------------------------------------------------------------

@dataclass
class Row:
    job: int
    pos: int
    nxt: int  # NextLevelID as in the config (0 = last row)
    require: int  # RequireLevel (1 if absent)
    cost: list  # ForgingCost, flat triples


class Chains:
    """The rows of EquipEp or Equip and the chain each slot walks (the module docstring's next-row rule)."""

    def __init__(self, rows):
        self.rows = rows
        self._next = {}
        for rid, r in rows.items():
            self._next[rid] = self._resolve(rid, r)
        pointed = {n for n in self._next.values() if n is not None}
        self._depth = {}
        for rid in sorted(rows):
            if rid in pointed:
                continue
            d, cur = 0, rid
            while cur is not None and cur not in self._depth:
                self._depth[cur] = d
                d, cur = d + 1, self._next.get(cur)

    def _resolve(self, rid, r):
        if not r.nxt:
            return None
        if r.nxt in self.rows:
            return r.nxt
        pre = rid // 1_000_000 * 1_000_000
        return r.nxt + pre if r.nxt + pre in self.rows else None

    def next(self, rid):
        return self._next.get(rid)

    def depth(self, rid):
        return self._depth.get(rid)

    def roots(self):
        return sorted(r for r, d in self._depth.items() if d == 0)

    def broken(self):
        """Ids whose NextLevelID is set but names no row."""
        return sorted(r for r, n in self._next.items() if n is None and self.rows[r].nxt)


@dataclass
class Rules:
    ep_gear: Chains
    base_gear: Chains
    ep_total: dict  # resonance level -> UpToTotalCost flat
    forge_level: dict  # forging section -> ForgingLevel (EquipForgingLevelEp)
    phases: dict = field(default_factory=dict)  # season -> [(OpenTs, CloseTs, Level)] in config order
    knight_max_ep: int = None  # Param Knight_MaxEpLevel
    equip_upgrade: int = None  # Param Equip_UpgradeLevel
    knight_gap: int = 10  # Param Knight_KnightLevelLimit
    pet_levels: dict = field(default_factory=dict)  # camp -> {level: (PhaseID, UpToCost flat)}
    pet_phases: dict = field(default_factory=dict)  # (camp, phase) -> (LevelLimit, PhaseUnlockCondition)
    fairy_info: dict = field(default_factory=dict)  # tid -> (Fairy.MaxLevel, Fairy.SeasonType)
    fairy_levels: dict = field(default_factory=dict)  # tid -> {level: (UnlockKnightLevel, UpToCost flat)}
    default_season: int = 1  # enum.SeasonType.Mn, the season of the default (knight-level) artifacts
    what_if: object = None  # a tools.what_if.Rules for the heroes of `hero:` levers (what_if.load_rules)
    hero_cost: object = None  # (kind, hero, level) -> flat triples of that one step, or None; kind quality|masteryLevel|awakenLevel

    @property
    def ep_max(self):
        return max(self.ep_total, default=0)


@dataclass
class LeverContext:
    """The account for the levers. `knight_heroes`: tids of the knight heroes (None = unknown, () = knight not open).
    `phase_cap`: SeasonPhase.Level of the current phase (None = not known: the caller has no season or clock).
    `rule`: BattleAttrRule flags of the stage, e.g. {"UseEpGrowth": True}."""
    knight_ep: int = None
    knight_heroes: tuple = None
    balances: dict = field(default_factory=dict)
    phase_cap: int = None
    rule: dict = None
    knight_level: int = None  # Knight.lv (default-season artifacts)
    season_phase: int = None  # the current season phase's index (IsSeasonPhase)
    fairies: dict = None  # {tid: level} of the account's artifacts (None = unknown)
    played_artifact: int = None  # the team's artifact (`artifact:played`)
    floor: int = None  # Idol Tower floor, for `hero:` levers
    season: int = None
    now: int = None  # epoch seconds
    buff_config: dict = None  # phase_buff.load_config(lua, season)
    stage_line: int = None  # Stage.StageLineType of the stage played
    server_open: int = None

    def what_if_ctx(self):
        return what_if.Context(self.floor, self.knight_ep, self.balances)


def context_of(user, rules=None, season=None, now=None, rule=None, played_artifact=None, buff_config=None,
               stage_line=None):
    """LeverContext from a Dn_User (`knight`, balances, fairies, Idol Tower floor); the phase cap and phase index need
    `season` and `now` (epoch seconds)."""
    known = rules is not None and season is not None and now is not None
    wi = what_if.account_context(user)
    return LeverContext(user.knight.epLv or None, tuple(user.knight.heroTids), wi.balances,
                        phase_cap(rules, season, now) if known else None, rule, user.knight.lv or None,
                        phase_index(rules, season, now) if known else None, {f.tid: f.level for f in user.fairies},
                        played_artifact, wi.floor, season, now, buff_config, stage_line)


def phase_index(rules, season, now):
    """`ed.GetSeasonPhase`: the 1-based index of the first phase row with OpenTs <= now and (now <= CloseTs or it is the
    last row), None for a season with no rows."""
    rows = rules.phases.get(season)
    if not rows:
        return None
    return next((i for i, (o, c, _) in enumerate(rows, 1) if now >= o and (now <= c or i == len(rows))), None)


def phase_cap(rules, season, now):
    """`GetMaxEpTimeStampKnightLevel(false)`: the Level of the phase with OpenTs <= now <= CloseTs, else of the last
    row; None for a season with no rows."""
    rows = rules.phases.get(season)
    if not rows:
        return None
    for o, c, level in rows:
        if o <= now <= c:
            return level
    return rows[-1][2]


_LUA_LOAD = """function(names)
  for n in string.gmatch(names, '[^,]+') do pcall(function() ed.ConfigMgr:LoadConfigFile(n) end) end
end"""
_LUA_ROWS = """function(t)
  local tb = config[t .. 'Table']
  local ids, o = {}, {}
  for id, r in pairs(tb) do if type(id) == 'number' and type(r) == 'table' then ids[#ids + 1] = id end end
  table.sort(ids)
  local function csv(a)
    local c = {}
    for i = 1, #(a or {}) do c[#c + 1] = a[i] end
    return table.concat(c, ',')
  end
  for _, id in ipairs(ids) do
    local r = tb[id]
    o[#o + 1] = table.concat({id, r.Job or 0, r.Position or 0, r.NextLevelID or 0, r.RequireLevel or 1,
                              csv(r.ForgingCost)}, ';')
  end
  return table.concat(o, '\\n')
end"""
_LUA_EP = """function()
  local o = {}
  for l, r in pairs(config.UnitEpLevelTable) do
    if type(l) == 'number' and type(r) == 'table' then
      local c = {}
      for i = 1, #(r.UpToTotalCost or {}) do c[#c + 1] = r.UpToTotalCost[i] end
      o[#o + 1] = l .. ';' .. table.concat(c, ',')
    end
  end
  return table.concat(o, '\\n')
end"""
_LUA_FORGE = """function()
  local o = {}
  for l, r in pairs(config.EquipForgingLevelEpTable) do
    if type(l) == 'number' and type(r) == 'table' then o[#o + 1] = l .. ';' .. tostring(r.ForgingLevel) end
  end
  return table.concat(o, '\\n')
end"""
_LUA_PHASE = """function()
  local o = {}
  for s, rows in pairs(config.SeasonPhaseTable) do
    if type(s) == 'number' and type(rows) == 'table' then
      for i = 1, #rows do o[#o + 1] = s .. ';' .. i .. ';' .. rows[i].OpenTs .. ';' .. rows[i].CloseTs .. ';' .. rows[i].Level end
    end
  end
  return table.concat(o, '\\n')
end"""
_LUA_PET = """function()
  local o = {}
  for c, rows in pairs(config.CampPetLevelTable) do
    if type(c) == 'number' and type(rows) == 'table' then
      for l, r in pairs(rows) do
        if type(l) == 'number' and type(r) == 'table' then
          local cs = {}
          for i = 1, #(r.UpToCost or {}) do cs[#cs + 1] = r.UpToCost[i] end
          o[#o + 1] = table.concat({'L', c, l, r.PhaseID, table.concat(cs, ',')}, '\\t')
        end
      end
    end
  end
  for c, rows in pairs(config.CampPetPhaseTable) do
    if type(c) == 'number' and type(rows) == 'table' then
      for ph, r in pairs(rows) do
        if type(ph) == 'number' and type(r) == 'table' then
          o[#o + 1] = table.concat({'P', c, ph, r.LevelLimit, tostring(r.PhaseUnlockCondition)}, '\\t')
        end
      end
    end
  end
  return table.concat(o, '\\n')
end"""
_LUA_FAIRY = """function()
  local o = {}
  for t, r in pairs(config.FairyTable) do
    if type(t) == 'number' and type(r) == 'table' then
      o[#o + 1] = table.concat({'F', t, r.MaxLevel or 0, tostring(r.SeasonType)}, '\\t')
    end
  end
  for t, rows in pairs(config.FairyLevelTable) do
    if type(t) == 'number' and type(rows) == 'table' then
      for l, r in pairs(rows) do
        if type(l) == 'number' and type(r) == 'table' then
          local cs = {}
          for i = 1, #(r.UpToCost or {}) do cs[#cs + 1] = r.UpToCost[i] end
          o[#o + 1] = table.concat({'L', t, l, r.UnlockKnightLevel or 0, table.concat(cs, ',')}, '\\t')
        end
      end
    end
  end
  return table.concat(o, '\\n')
end"""
_LUA_PARAM = """function(n)
  local r = config.ParamTable[enum.ParamName[n]]
  return r and r.Value or -1
end"""


def _csv(s):
    return [int(x) for x in str(s or "").split(",") if x != ""]


def _chains(lua, table_name):
    rows = {}
    for line in str(lua.eval(_LUA_ROWS)(table_name)).splitlines():
        i, job, pos, nxt, req, cost = line.split(";")
        rows[int(i)] = Row(int(job), int(pos), int(nxt), int(req), _csv(cost))
    return Chains(rows)


_LUA_HERO_COST = """function(kind, tid, level)
  local t, f = 'UnitQuality', 'UpCost'
  if kind == 'masteryLevel' then t, f = 'MasteryLevel', 'Cost' elseif kind == 'awakenLevel' then t, f = 'Awake', 'Cost' end
  local v = ed.lookupDataTable(t, f, tid, level)
  if v == nil then return nil end
  local c = {}
  for i = 1, #v do c[#c + 1] = v[i] end
  return table.concat(c, ',')
end"""


def load_rules(lua):
    """Rules from the hosted engine's config tables (READ IN CODE: EquipEp, Equip, UnitEpLevel, EquipForgingLevelEp,
    SeasonPhase, Param); `lua` is a runtime with the pack loaded (`host.new_runtime()` then `host.load`)."""
    lua.eval(_LUA_LOAD)("Equip,EquipEp,UnitEpLevel,EquipForgingLevelEp,SeasonPhase,Param,CampPetLevel,CampPetPhase,"
                        "Fairy,FairyLevel,UnitQuality,MasteryLevel,Awake")
    ep = {int(a): _csv(b) for a, b in (ln.split(";") for ln in str(lua.eval(_LUA_EP)()).splitlines())}
    forge = {int(a): int(b) for a, b in (ln.split(";") for ln in str(lua.eval(_LUA_FORGE)()).splitlines())}
    phases = {}
    for ln in str(lua.eval(_LUA_PHASE)()).splitlines():
        s, i, o, c, lv = (int(x) for x in ln.split(";"))
        phases.setdefault(s, []).append((i, o, c, lv))
    phases = {s: [(o, c, lv) for _, o, c, lv in sorted(r)] for s, r in phases.items()}
    param = lua.eval(_LUA_PARAM)

    def p(name):
        v = param(name)
        return None if v is None or v < 0 else int(v)
    pet_levels, pet_phases, fairy_info, fairy_levels = {}, {}, {}, {}
    for ln in str(lua.eval(_LUA_PET)()).splitlines():
        k, a, b, c, d = ln.split("\t")
        if k == "L":
            pet_levels.setdefault(int(a), {})[int(b)] = (int(c), _csv(d))
        else:
            pet_phases[(int(a), int(b))] = (int(c), d)
    for ln in str(lua.eval(_LUA_FAIRY)()).splitlines():
        k, a, b, c, *d = ln.split("\t")
        if k == "F":
            fairy_info[int(a)] = (int(b), int(float(c)))
        else:
            fairy_levels.setdefault(int(a), {})[int(b)] = (int(float(c)), _csv(d[0] if d else ""))
    mn = int(float(lua.eval("function() return tostring(enum.SeasonType.Mn) end")()))
    hc = lua.eval(_LUA_HERO_COST)

    def hero_cost(kind, hero, level):
        r = hc(kind, hero, level)
        return None if r is None else _csv(r)
    return Rules(_chains(lua, "EquipEp"), _chains(lua, "Equip"), ep, forge, phases, p("Knight_MaxEpLevel"),
                 p("Equip_UpgradeLevel"), p("Knight_KnightLevelLimit") or 10, pet_levels, pet_phases, fairy_info,
                 fairy_levels, mn, hero_cost=hero_cost)


# ---- results ----------------------------------------------------------------------------------------------------

@dataclass
class Result:
    """What a lever did: change lines (counts only, no hero ids), warnings, the resolved cost {(type, id): amount},
    what is not resolved, the gate text and a note ("no step open")."""
    changes: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    cost: dict = field(default_factory=dict)
    unresolved: list = field(default_factory=list)
    gate: str = "open"
    note: str = ""
    detail: list = field(default_factory=list)  # verbose lines that name heroes and levels (hero levers)
    open_steps: int = None  # pet, artifact: how many of the requested steps are open, counted from the first
    artifact: dict = field(default_factory=dict)  # {tid: new level} of an artifact lever


def _copy(msg):
    c = type(msg)()
    c.CopyFrom(msg)
    return c


def _add_diff(cost, unresolved, hi, lo, what):
    """cost += hi - lo per asset (the client's GetUpToNextAssets / GetLevelUpCost); None rows are unresolved."""
    if hi is None or lo is None:
        unresolved.append(f"{what}: no UpToTotalCost row")
        return
    have = {(t, i): a for t, i, a in what_if.triples(lo)}
    for t, i, a in what_if.triples(hi):
        d = a - have.get((t, i), 0)
        if d:
            cost[(t, i)] = cost.get((t, i), 0) + d


def _add_forge_cost(cost, unresolved, row_cost, what):
    """cost += the row's whole ForgingCost per asset (the forge's price); an empty row is unresolved, never free."""
    trip = what_if.triples(row_cost) if row_cost else []
    if not trip:
        unresolved.append(f"{what}: no ForgingCost row")
        return
    for t, i, a in trip:
        cost[(t, i)] = cost.get((t, i), 0) + a


def _settle(res):
    for (t, i), a in list(res.cost.items()):
        if t not in (1001, 1):  # CostGroup (29) and any other type: kept as text, never summed with a balance
            res.unresolved.append(f"asset type {t} id {i} x{a} not resolved" + (" (CostGroup)" if t == 29 else ""))
            del res.cost[(t, i)]
        elif a < 0:
            res.unresolved.append(f"asset type {t} id {i}: negative amount {a}")
            del res.cost[(t, i)]


def forging_level(rules, ctx, roster):
    """-> (L, None), the level of the piece the forge offers (`EquipForgingLevelEp[GetForgingLevel(true)].ForgingLevel`),
    or (None, why) when the account's knight heroes or a config row are missing. See the module docstring."""
    if ctx.knight_heroes is None:
        return None, "knight heroes of the account unknown"
    m = rules.knight_max_ep
    if m is None:
        return None, "Param Knight_MaxEpLevel missing"
    if not ctx.knight_heroes:  # IsKnightOpen false: GetForgingLevel returns 1
        f = 1
    else:
        missing = [t for t in ctx.knight_heroes if t not in roster]
        if missing:
            return None, f"{len(missing)} knight heroes are not in the roster"
        total = sum(roster[t].epLevel or roster[t].level for t in ctx.knight_heroes)
        x = math.floor(total / 5 / 5) * 5
        x = 1 if x == 0 else min(m, x)
        f = rules.forge_level.get(x)
        if f is None:
            return None, "no EquipForgingLevelEp row for the knight heroes' level"
    return f, None


# ---- apply ------------------------------------------------------------------------------------------------------

def _apply_resonance(lever, roster, rules, ctx, res):
    if ctx.knight_ep is None:
        raise LeverError("resonance: the account's Knight.epLv is not known")
    target = ctx.knight_ep + lever.amount
    if target > rules.ep_max or target not in rules.ep_total:
        raise LeverError(f"resonance +{lever.amount}: level {target} is past the UnitEpLevel table (to {rules.ep_max})")
    new, moved = dict(roster), 0
    for tid, h in roster.items():
        if h.epLevel < target:
            h2 = _copy(h)
            h2.epLevel = target
            new[tid] = h2
            moved += 1
    res.changes.append(f"resonance: {moved} of {len(roster)} roster heroes raised to {target}")
    if not moved:
        res.note = "no step open"
    if ctx.knight_heroes is None:
        res.unresolved.append("resonance cost: the knight heroes are unknown")
    else:
        for t in ctx.knight_heroes:
            if t not in roster:
                res.unresolved.append("resonance cost: a knight hero is not in the roster")
                continue
            own = roster[t].epLevel
            if own < target:
                _add_diff(res.cost, res.unresolved, rules.ep_total.get(target), rules.ep_total.get(own),
                          f"resonance {own} -> {target}")
    why = []
    if ctx.rule is not None and ctx.rule.get("UseEpGrowth") is False:
        res.gate = "locked (rule UseEpGrowth is false: the stage reads no resonance)"
        return new
    caps = [c for c in (ctx.phase_cap, rules.knight_max_ep) if c is not None]
    if ctx.phase_cap is None:
        why.append("the current phase's level cap is not known")
    if caps and target > min(caps):
        res.gate = f"locked (level {target} is above the cap {min(caps)})"
    elif why:
        res.gate = "not evaluated (" + "; ".join(why) + ")"
    return new


def _walk(chains, rid, steps):
    for _ in range(steps):
        rid = chains.next(rid)
        if rid is None:
            return None
    return rid


def _apply_gear(lever, data, roster, rules, ctx, res):
    base = lever.kind == "basegear"
    chains = rules.base_gear if base else rules.ep_gear
    player = data.self.players[0]
    entries = list(player.jobEquips if base else player.epJobEquips)
    label = "base gear" if base else "gear"
    if lever.target == "all":
        entries = list(entries)
    else:
        entries = [e for e in entries if e.job == lever.target]
        if not entries:
            raise LeverError(f"{text(lever)}: the account has no {JOB_NAMES[lever.target]} {label}")
    level, why = (None, "the base gear gate is not read") if base else forging_level(rules, ctx, roster)
    moved = steps = off = 0
    for e in entries:
        slots = list(e.slotEquips)
        for s in slots:
            if s.equipID not in chains.rows:
                raise LeverError(f"{text(lever)}: equip {s.equipID} is not in the {'Equip' if base else 'EquipEp'} config")
        if not slots:
            continue
        floor = min(chains.depth(s.equipID) for s in slots)
        for s in slots:
            old = s.equipID
            if lever.maximum:
                new_id = old
                if level is not None and chains.rows[old].require < level:
                    cur = old
                    while chains.next(cur) is not None and chains.rows[chains.next(cur)].require <= level:
                        cur = chains.next(cur)
                    if chains.rows[cur].require == level:
                        new_id = cur
                    else:
                        res.warnings.append(f"{label} {old}: no row at the forging level {level}")
            else:
                want = floor + lever.amount - chains.depth(old)
                if want <= 0:
                    continue
                new_id = _walk(chains, old, want)
                if new_id is None:
                    raise LeverError(f"{text(lever)}: {want} steps from a slot run past the last row of its chain")
            if new_id == old:
                continue
            s.equipID = new_id
            moved += 1
            steps += chains.depth(new_id) - chains.depth(old)
            _add_forge_cost(res.cost, res.unresolved, chains.rows[new_id].cost, f"{label} {old} -> {new_id}")
            off += level is None or chains.rows[new_id].require != level
    if not base and not lever.maximum and moved and level is not None and off:
        res.gate = "locked (the forge offers only the piece at the forging level)"
    if res.gate == "open" and level is None and (moved or lever.maximum):
        res.gate = f"not evaluated ({why})"
    if lever.maximum and not moved:
        res.note = "no step open"
    res.changes.append(f"{label} {lever.target if lever.target == 'all' else JOB_NAMES[lever.target]}:"
                       f" {moved} slots moved, {steps} steps in all")
    return roster


def eval_condition(cond, phase):
    """`PhaseUnlockCondition`: True/False for `true` and `IsSeasonPhase(n)` joined by ` or ` (`phase` is the current
    season phase, None when unknown -> None); None for any other text (not evaluated)."""
    t = (cond or "").strip()
    if t == "true":
        return True
    ns = [re.fullmatch(r"ed\.ConditionX\.IsSeasonPhase\((\d+)\)", x.strip()) for x in t.split(" or ")]
    if not t or not all(ns) or phase is None:
        return None
    return any(int(m.group(1)) == phase for m in ns)


def _apply_pet(lever, data, rules, ctx, res):
    pets = list(data.self.players[0].campPets)
    mine = [x for x in pets if x.camp == lever.target]
    levels = rules.pet_levels.get(lever.target)
    if not mine or not levels:
        raise LeverError(f"{text(lever)}: the account has no camp {lever.target} pet")
    pet = mine[0]
    cur, target = pet.lv, pet.lv + lever.amount
    if target not in levels:
        raise LeverError(f"{text(lever)}: level {target} is past the CampPetLevel table (to {max(levels)})")
    others = min((x.lv for x in pets if x is not pet), default=None)
    lv, closed, unknown = cur, None, None
    res.open_steps = 0
    for _ in range(lever.amount):
        nxt = lv + 1
        ph = levels[nxt][0]
        if closed is None:
            if ph != levels[lv][0]:  # CheckPetIsPhaseUp, then CheckPetPhaseUnlock(camp, lv + 1)
                row = rules.pet_phases.get((lever.target, ph))
                ok = eval_condition(row[1], ctx.season_phase) if row else False
                if ok is None:
                    unknown = unknown or f"PhaseUnlockCondition of phase {ph} is not evaluable here"
                elif not ok:
                    closed = f"step to level {nxt}: phase {ph} is not unlocked (PhaseUnlockCondition)"
            row = rules.pet_phases.get((lever.target, ph))
            lowest = lv if others is None else min(lv, others)
            if closed is None and row and row[0] <= lv - lowest:
                closed = f"step to level {nxt}: gap limit {row[0]} reached ({lv - lowest} above the lowest pet)"
            if closed is None:
                res.open_steps += 1
        lv = nxt
    pet.lv = target
    for l in range(cur + 1, target + 1):
        _add_cost(res, levels[l][1])
    res.changes.append(f"pet camp {lever.target}: +{lever.amount} levels, {res.open_steps} of them open")
    if ctx.rule is not None and ctx.rule.get("UseCampPet") is False:
        res.gate = "locked (rule UseCampPet is false: the stage reads no camp pet)"
    elif closed:
        res.gate = f"locked ({closed}; {res.open_steps} of {lever.amount} steps open)"
    elif unknown:
        res.gate = f"not evaluated ({unknown})"


def _add_cost(res, flat):
    for t, i, a in what_if.triples(flat):
        res.cost[(t, i)] = res.cost.get((t, i), 0) + a


def _apply_artifact(lever, data, rules, ctx, res):
    tid = ctx.played_artifact if lever.target == "played" else lever.target
    if tid is None:
        raise LeverError(f"{text(lever)}: no played artifact is known")
    if ctx.fairies is None or tid not in ctx.fairies or tid not in rules.fairy_info:
        raise LeverError(f"{text(lever)}: the account has no such artifact")
    top, season = rules.fairy_info[tid]
    levels = rules.fairy_levels.get(tid, {})
    cur = ctx.fairies[tid]
    target = cur + lever.amount
    if target > top or target not in levels:
        raise LeverError(f"{text(lever)}: level {target} is past the artifact's table (Fairy.MaxLevel {top})")
    if season != rules.default_season:
        knight = None if ctx.knight_ep is None else ctx.knight_ep + 240
    else:
        knight = ctx.knight_level
    res.open_steps, closed = 0, None
    for l in range(cur + 1, target + 1):
        need = levels[l][0]
        if closed is None and knight is not None and need > knight:
            closed = f"step to level {l}: UnlockKnightLevel {need} is above {knight}"
        if closed is None and (knight is not None or not need):
            res.open_steps += 1
        _add_cost(res, levels[l][1])
    if closed:
        res.gate = f"locked ({closed}; {res.open_steps} of {lever.amount} steps open)"
    elif res.open_steps < lever.amount:
        res.gate = "not evaluated (the account's knight level is not known)"
    for f in data.self.players[0].fairies:
        if f.tid == tid:
            f.level = target
    res.artifact = {tid: target}
    res.changes.append(f"artifact: +{lever.amount} levels, {res.open_steps} of them open")


def _apply_days(lever, data, rules, ctx, res):
    if ctx.now is None or ctx.buff_config is None:
        raise LeverError(f"{text(lever)}: needs the clock and the buff config in the context")
    if ctx.stage_line in phase_buff.REGULAR_LINES:
        res.note = "no effect: a regular line has no daily buff"
        return
    now = phase_buff.phase_buff(ctx.buff_config, ctx.now, ctx.season, ctx.server_open)
    then = phase_buff.phase_buff(ctx.buff_config, ctx.now + lever.amount * phase_buff.DAY, ctx.season, ctx.server_open)
    key = lambda b: None if b is None or b.id is None else (b.id, b.param)
    if key(now) == key(then):
        res.note = "no effect: the daily buff does not change"
        return
    phase_buff.apply_buff(data.self.players[0].buffs, then)
    res.changes.append(f"days: the daily buff of {lever.amount} days later")


HERO_STEPS = (("quality", "quality"), ("masteryLevel", "masteryLevel"), ("awakenLevel", "awakenLevel"))


def hero_step_cost(old, new, rules):
    """({(type, id): amount}, [unresolved]) of the quality, mastery and awakening steps from the msg.Hero `old` to
    `new` (the module docstring): the sum of the step rows; a field that did not rise costs nothing."""
    cost, unresolved = {}, []
    for field_, kind in HERO_STEPS:
        a, b = int(getattr(old, field_)), int(getattr(new, field_))
        if b <= a:
            continue
        if rules.hero_cost is None:
            unresolved.append(f"{field_} cost not resolved")
            continue
        for lvl in range(a + 1, b + 1):
            row = rules.hero_cost(kind, int(new.tid), lvl)
            flat = row
            if flat is None or (field_ == "quality" and len(flat) != 3):
                unresolved.append(f"{field_} step {lvl}: no cost row")
                continue
            for t, i, amount in what_if.triples(flat):
                cost[(t, i)] = cost.get((t, i), 0) + amount
    return cost, unresolved


def price_hero(ap_cost, ap_unresolved, old, new, rules):
    """The cost of a `what_if.apply` result with the quality, mastery and awakening steps added: -> (cost, unresolved)
    where the 'not resolved' lines `what_if` leaves for those three fields are replaced by their rows (when `rules`
    has them) and an asset type other than 1 and 1001 (a CostGroup) goes to unresolved."""
    extra, more = hero_step_cost(old, new, rules)
    drop = {f"{f} cost not resolved" for f, _ in HERO_STEPS} if rules.hero_cost is not None else set()
    cost = dict(ap_cost)
    for k, v in extra.items():
        cost[k] = cost.get(k, 0) + v
    unresolved = [u for u in ap_unresolved if u not in drop] + more
    for (t, i), a in list(cost.items()):
        if t not in (1001, 1):
            unresolved.append(f"asset type {t} id {i} x{a} not resolved" + (" (CostGroup)" if t == 29 else ""))
            del cost[(t, i)]
    return cost, unresolved


def _apply_hero(lever, roster, rules, ctx, res):
    tid, edits = what_if.parse_spec(lever.spec)
    if rules.what_if is None:
        raise LeverError(f"{text(lever)}: no what_if rules were loaded (Rules.what_if)")
    if tid not in roster:
        raise LeverError(f"{text(lever)}: the hero is not in the roster")
    try:
        hero, ap = what_if.apply(roster[tid], edits, rules.what_if, ctx.what_if_ctx())
    except what_if.WhatIfError as e:
        raise LeverError(f"{text(lever)}: {e}") from None
    new = dict(roster)
    new[tid] = hero
    res.changes.append(f"hero: {len(ap.changes)} field changes")
    res.detail = list(ap.changes)
    if ap.warnings:
        res.warnings.append(f"{len(ap.warnings)} what_if warnings")
        res.detail += ap.warnings
    res.cost, unresolved = price_hero(ap.cost, ap.unresolved, roster[tid], hero, rules)
    res.unresolved = [re.sub(r"gem \d+:", "gem:", u) for u in unresolved]
    locked, unknown = [], []
    old_ep, new_ep = roster[tid].epLevel, hero.epLevel
    if new_ep > old_ep:
        _knight_rule(tid, new_ep, roster, rules, ctx, locked, unknown)
    if ap.forgeable is False:
        locked.append("gem quality is not forgeable at the account's Idol Tower floor")
    if locked:
        res.gate = "locked (" + "; ".join(locked) + ")"  # one text, the resonance reason first
    elif unknown:
        res.gate = "not evaluated (" + "; ".join(unknown) + ")"
    return new


def _knight_rule(tid, target, roster, rules, ctx, locked, unknown):
    """The client's rule for raising a hero's epLevel (READ IN CODE: `HeroDetailView`, hu_game_module3.lua 63346-63365,
    shows no level button for a non-knight hero while the knight is open; `IsEpKnightCanUpgrade`, hu_game_common1.lua
    396378-396393, allows a step while the gap `Knight_KnightLevelLimit` exceeds `epLevel - Knight.epLv`; the level is
    capped as for resonance). The client tests the level before the step, so the level reached may equal
    Knight.epLv + gap: the limit is the lowest other knight hero plus the gap (Knight.epLv is the lowest knight hero:
    MEASURED over 29 logins). Appends to `locked` or `unknown`."""
    heroes = ctx.knight_heroes
    if heroes is None:
        unknown.append("the knight heroes are unknown")
        return
    if not heroes:  # knight not open: the rule does not apply (ASSUMED: nothing else limits a hero then)
        return
    if tid not in heroes:
        locked.append("not a knight hero")
        return
    others = [t for t in heroes if t != tid]
    if any(t not in roster for t in others):
        unknown.append("a knight hero is not in the roster")
    elif others and target > min(roster[t].epLevel for t in others) + rules.knight_gap:
        locked.append("gap")
    if ctx.phase_cap is None:
        unknown.append("the current phase's level cap is not known")
    elif target > min(c for c in (ctx.phase_cap, rules.knight_max_ep) if c is not None):
        locked.append("cap")


def apply(data, roster, lever, rules, ctx):
    """Apply `lever` to copies of the BtData `data` and the roster {tid: Hero} -> (data', roster', Result). The
    inputs are never changed. Raises LeverError for a step the config rules out (module docstring)."""
    res = Result()
    d = _copy(data)
    if lever.kind == "none":
        return d, dict(roster), res
    new = dict(roster)
    if lever.kind == "resonance":
        new = _apply_resonance(lever, roster, rules, ctx, res)
    elif lever.kind in ("gear", "basegear"):
        new = _apply_gear(lever, d, dict(roster), rules, ctx, res)
    elif lever.kind == "pet":
        _apply_pet(lever, d, rules, ctx, res)
    elif lever.kind == "artifact":
        _apply_artifact(lever, d, rules, ctx, res)
    elif lever.kind == "days":
        _apply_days(lever, d, rules, ctx, res)
    else:
        new = _apply_hero(lever, roster, rules, ctx, res)
    _settle(res)
    return d, new, res


def parse_all(specs):
    """The Levers of a list of spec texts; two with the same canonical text are rejected."""
    out, seen = [], set()
    for s_ in specs:
        lever = parse(s_)
        if text(lever) in seen:
            raise LeverError(f"{s_!r}: the lever {text(lever)!r} is listed twice")
        seen.add(text(lever))
        out.append(lever)
    return out


@dataclass
class Candidates:
    """The default single steps: `levers` are open and change something; `skipped` is [(spec, why)] for each step
    that was considered and left out (a gate that is closed or not evaluated, nothing to change, a step the config
    rules out), so nothing is dropped silently."""
    levers: list = field(default_factory=list)
    skipped: list = field(default_factory=list)


def candidates(data, roster, rules, ctx, jobs=None, camps=None, buyable_only=False):
    """The default single-step levers (module docstring for the gates): resonance +5, +10, +20; gear `max` for each
    class in `jobs` (UnitJob numbers; default the account's classes) and `all`; pet +5, +10 for each camp in `camps`
    (default the account's); the played artifact +1 and up to its highest open level; days +1, +3, +7. Each is
    applied once; an open lever that changes something is offered, any other goes to `skipped` with its reason. An open
    lever other than `days` whose cost is empty with nothing unresolved is "priced at nothing" and skipped (a step the
    config prices at nothing is not a purchase). With `buyable_only`, an open lever whose cost is unresolved or not
    covered by `ctx.balances` is skipped too ("cost not resolved", "needs saving: ...")."""
    out = Candidates()
    seen = set()

    def consider(spec):
        lever = parse(spec)
        if text(lever) in seen:
            return
        seen.add(text(lever))
        try:
            _, _, res = apply(data, roster, lever, rules, ctx)
        except LeverError as e:
            out.skipped.append((text(lever), str(e)))
            return
        if res.note:  # "no step open", "no effect: ..."
            out.skipped.append((text(lever), res.note))
        elif res.gate != "open":
            out.skipped.append((text(lever), res.gate))
        elif lever.kind != "days" and not res.cost and not res.unresolved:
            out.skipped.append((text(lever), "priced at nothing"))
        elif buyable_only and res.unresolved:
            out.skipped.append((text(lever), "cost not resolved"))
        elif buyable_only and what_if.affordable(res, ctx.balances) is not True:
            out.skipped.append((text(lever), "needs saving: the balances do not cover the cost"))
        else:
            out.levers.append(lever)
        return res

    for n in (5, 10, 20):
        consider(f"resonance=+{n}")
    p = data.self.players[0]
    for j in sorted(jobs if jobs is not None else {e.job for e in p.epJobEquips}):
        consider(f"gear:{JOB_NAMES[j]}=max")
    consider("gear:all=max")
    for c in sorted(camps if camps is not None else {x.camp for x in p.campPets}):
        for n in (5, 10):
            consider(f"pet:{c}=+{n}")
    tid = ctx.played_artifact
    if tid is not None and ctx.fairies and tid in ctx.fairies and tid in rules.fairy_info:
        consider("artifact:played=+1")
        room = rules.fairy_info[tid][0] - ctx.fairies[tid]
        if room > 1:
            try:
                _, _, res = apply(data, roster, Lever("artifact", "played", room), rules, ctx)
                if res.open_steps and res.open_steps > 1:
                    consider(f"artifact:played=+{res.open_steps}")
            except LeverError as e:
                out.skipped.append((f"artifact:played=+{room}", str(e)))
    for n in (1, 3, 7):
        consider(f"days=+{n}")
    return out


def hero_candidates(data, roster, rules, ctx, tids):
    """OPT-45 step 8, `rank --hero-levers`: the single hero-field steps (`what_if.candidates`) of the heroes `tids`
    that are open and buyable now: the gate is open, every cost row resolved and covered by the balances. Anything else
    goes to `skipped` with its reason, so nothing is dropped silently. The levers are named `hero:<what_if spec>`."""
    out = Candidates()
    if rules.what_if is None:
        return out
    seen = set()
    for tid in sorted(tids):
        hero = roster.get(tid)
        if hero is None or tid not in rules.what_if.heroes:
            continue
        for _, edits in what_if.candidates(hero, rules.what_if):
            lever = Lever("hero", spec=what_if.spec_text(tid, edits))
            if text(lever) in seen:
                continue
            seen.add(text(lever))
            try:
                _, _, res = apply(data, roster, lever, rules, ctx)
            except LeverError as e:
                out.skipped.append((text(lever), str(e)))
                continue
            if res.gate != "open":
                out.skipped.append((text(lever), res.gate))
            elif not res.cost and not res.unresolved:
                out.skipped.append((text(lever), "priced at nothing"))
            elif res.unresolved:
                out.skipped.append((text(lever), "cost not resolved"))
            elif what_if.affordable(res, ctx.balances) is not True:
                out.skipped.append((text(lever), "needs saving: the balances do not cover the cost"))
            else:
                out.levers.append(lever)
    return out


def family_templates(data, ctx, jobs=None, camps=None, heroes=()):
    """The step families `cheapest` searches, as spec templates (`{n}` where the step has a size): resonance, season
    gear (the forge, `max`) of all classes and of each class in `jobs` (default the account's), the pet of each camp in
    `camps`, the played artifact, days waited, and `hero:T:epLevel` for each hero in `heroes`."""
    p = data.self.players[0]
    out = ["resonance=+{n}", "gear:all=max"]
    out += [f"gear:{JOB_NAMES[j]}=max" for j in sorted(jobs if jobs is not None else {int(e.job) for e in p.epJobEquips})]
    out += [f"pet:{c}=" + "+{n}" for c in sorted(camps if camps is not None else {int(x.camp) for x in p.campPets})]
    if ctx.played_artifact is not None:
        out.append("artifact:played=+{n}")
    out.append("days=+{n}")
    out += [f"hero:{t}:epLevel=" + "+{n}" for t in sorted(heroes)]
    return out


MAX_OPEN_LIMIT = 2048


def days_left(ctx):
    """The whole days that can be waited and still be in the current season phase: -> (n, why). n is 0 on a regular line
    (no daily buff) or when no day is left, and None (why says so) when the phase end is not known: no clock or buff
    config, no open phase, or the last phase, which has no end (`phase_buff.phase_at`, READ IN CODE: the last phase
    takes every later time). A wait that crosses into the next phase is another rule, so it is not offered."""
    if ctx is None or ctx.now is None or ctx.buff_config is None:
        return None, "needs the clock and the buff config"
    if ctx.stage_line in phase_buff.REGULAR_LINES:
        return 0, "a regular line has no daily buff"
    phases = ctx.buff_config["phases"]
    p = phase_buff.phase_at(phases, ctx.now)
    if p is None:
        return None, "no season phase is open"
    if p["phase"] == max(q["phase"] for q in phases):
        return None, "the last phase has no end"
    return max(0, (p["close"] - phase_buff.epoch(ctx.now)) // phase_buff.DAY), "days left in the current phase"


def max_open(template, data, roster, rules, ctx, limit=MAX_OPEN_LIMIT):
    """The largest N for which `template.format(n=N)` is a valid, open step that changes something (0 when even +1 is
    not): never past a gate, a table's end or a step the config rules out. Found by doubling then bisection; assumes that
    a step open at N is open at every smaller N (a gate closes upward). A template with no `{n}` (`gear:all=max`) is
    one step: 1 when it is open and changes something, else 0. `days=+{n}` is bounded by the days left in the current
    phase (`days_left`; 0 when that is unknown) and needs no change at +1: a longer wait can change the buff when one
    day does not."""
    if template == "days=+{n}":
        return min(days_left(ctx)[0] or 0, limit)

    def ok(n):
        try:
            _, _, res = apply(data, roster, parse(template.format(n=n)), rules, ctx)
        except (LeverError, ValueError):
            return False
        return res.gate == "open" and not res.note and (res.open_steps is None or res.open_steps >= n)
    if not ok(1):
        return 0
    if "{n}" not in template:
        return 1
    lo = 1
    while lo < limit and ok(lo * 2):
        lo *= 2
    hi = min(lo * 2, limit + 1)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo
