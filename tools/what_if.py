"""Upgrade what-ifs for tools.lineup (OPT-20): play a roster hero as if the player had upgraded it, and rank the
single upgrade steps of a team by what they change in the battle.

Why: a stage that no team wins may be lost by a margin one upgrade closes, and the player wants to know which one
before spending. Research on the hosted engine (the game's own battle code):
- `Hero.level` does nothing above 300 (UnitLevel AddBase is flat from 300; MEASURED: hero 133 has the same host ATK
  at level 300 and at three higher levels). The lever is `Hero.epLevel` (UnitEpLevel, up to 3000): MEASURED, hero 133 epLevel
  +10 raises its host ATK. READ IN CODE (game_common1.lua:395730-395807, IsEpKnightCanUpgrade): a hero
  may be upgraded while `epLevel - Knight.epLv < Param Knight_KnightLevelLimit` (10), so the useful ceiling is
  Knight.epLv + 10; going past it is not rejected here (the engine plays it), it is warned.
- Gems ("charms"): `Hero.gemIDs`, id = `<hero><position 1-3><quality, 2 digits><series*10+8, 3 digits>` (READ IN
  CODE: Gem config rows, e.g. 133112088 = hero 133, position 1, quality 12, series 8). Qualities 2,4,5,6,8,9 have
  series 0; 10-12 series 1/8/9/16/30; series 99 rows have GemEnable false. GemAttribs (hu_game_module1.lua:155451-
  155574) adds the GemSeriesTeam set bonus when all three share a series above 0. 0-3 gems are all valid. The quality
  the player can forge is gated by the Idol Tower floor (GemForging[job][quality].Condition,
  `IdolTowerFinishedMaxFloor()>=N`: q4 11, q5 16, q6 21, q8 31, q9 36, q10 41, q11 51, q12 56).
- Exclusive equipment (EX): `exclusiveActivated` + `exclusiveLevel` 0-29 (Exclusive.MaxLevel 29, no stat row at
  30); activation needs quality >= Param QualityUnlock_Exclusive (11); ExclusiveAttribs (hu_game_module1.lua:
  155364-155443) is read only when activated (47440-47448).
- Quality up to Unit.MaxQuality; awakenLevel 0-2 needs quality >= QualityUnlock_AwakeSkill (13) and masteryLevel
  0-3 quality >= QualityUnlock_MasterySkill (9); both only unlock skills (MasteryAttribs is empty).
- Costs are flat triples [asset type, id, amount]: 1001 a currency (`Dn_User.currencies`, by type), 1 an item
  (`Dn_User.items`, by tid), 29 a CostGroup (not resolved here, said so). Costs resolved: epLevel (UnitEpLevel
  UpToCost per level), EX (ExclusiveHeroLevel UpgradeCosts + CommonMaterialCost per level, the activation as the
  level 0 row: ASSUMED), gems (GemForging Cost once per changed position: ASSUMED, recycling and NeedPrev's consumed
  lower gems not counted). Quality, awakening and mastery costs are not resolved.
- A single seed misleads, so a flip scores every
  candidate on `--flip-seeds` seeds, (wins, damage) like the search.

A spec is `HERO:field=value[,field=value...]` (`--what-if`, repeatable): `133:epLevel=+10` (relative),
`133:exclusiveLevel=20`, `133:exclusiveActivated=1`, `133:gems=12:8` (quality 12, series 8 on all three positions;
`12:8/12:8/10:1` per position; `none`), `133:quality=13,awakenLevel=1,masteryLevel=3`. It is applied to the roster
hero before the search, so every phase plays it. `--flip` (OPT-20) plays each single-step candidate of every hero of a
team on its own: epLevel +2, +5 and +10 (steps, not every +1..+10, to save battles), EX activation and the levels
5, 10, 15, 20, 25, 29 above the hero's, gems at each higher quality (series 0 up to 9; the hero's GemHero.Recommend
series from 10), quality +1 up to 13 (the awakening step at 13), awakening +1, mastery 3; `--flip-down` adds gems
none and one quality lower.
"""
import re
from dataclasses import dataclass, field

FIELDS = ("epLevel", "exclusiveLevel", "exclusiveActivated", "quality", "awakenLevel", "masteryLevel", "gems")
GEM_QUALITIES = (2, 4, 5, 6, 8, 9, 10, 11, 12)  # READ IN CODE (Gem config): the qualities that have rows
EP_STEPS = (2, 5, 10)
EX_LEVELS = (5, 10, 15, 20, 25, 29)
MAX_HERO_QUALITY_STEP = 13  # `quality +1 up to 13` (awakening unlocks there)


class WhatIfError(ValueError):
    """A spec that the game's config rules out (or that does not parse)."""


# ---- gem ids ----------------------------------------------------------------------------------------------------

def gem_id(hero, pos, quality, series):
    """READ IN CODE (Gem rows): hero, position 1-3, quality (2 digits), series*10+8 (3 digits): 133, 1, 12, 8 ->
    133112088."""
    return hero * 1_000_000 + pos * 100_000 + quality * 1000 + series * 10 + 8


def decode_gem(gid):
    """-> (hero, position, quality, series) of a gem id (the inverse of gem_id)."""
    return gid // 1_000_000, (gid // 100_000) % 10, (gid // 1000) % 100, (gid % 1000 - 8) // 10


# ---- the rules from the config ----------------------------------------------------------------------------------

@dataclass
class HeroRules:
    max_quality: int
    job: int
    ex_max: int  # Exclusive.MaxLevel
    gems: frozenset  # the enabled Gem ids of the hero
    recommend: tuple  # GemHero.Recommend, in config order


@dataclass
class Rules:
    """What the config says about the heroes in play. `ep_cost(level)` and `ex_cost(hero, level)` give the flat
    triples of the cost to reach that level (None when the config has no row); `forge[job][quality]` is
    (Idol Tower floor or None, NeedPrev, flat triples)."""
    heroes: dict
    forge: dict = field(default_factory=dict)
    ep_cost: object = None
    ex_cost: object = None
    ep_max: int = 3000
    unlock_ex: int = 11
    unlock_awake: int = 13
    unlock_mastery: int = 9
    knight_gap: int = 10


@dataclass
class Context:
    """The account: Idol Tower floor, Knight.epLv and the balances ({(type, id): amount}); each may be None."""
    floor: int = None
    knight_ep: int = None
    balances: dict = field(default_factory=dict)


def triples(flat):
    flat = list(flat or ())
    return [tuple(int(x) for x in flat[i:i + 3]) for i in range(0, len(flat) - len(flat) % 3, 3)]


def floor_of(condition):
    """`ed.ConditionX.IdolTowerFinishedMaxFloor()>=36` -> 36; `true` -> 0; anything else None."""
    c = (condition or "").strip()
    if c == "true":
        return 0
    m = re.search(r">=\s*(\d+)", c)
    return int(m.group(1)) if m else None


_LUA_LOAD = """function(names)
  for n in string.gmatch(names, '[^,]+') do pcall(function() ed.ConfigMgr:LoadConfigFile(n) end) end
end"""
_LUA_HERO = """function(tid)
  local u = config.UnitTable[tid]
  local e = config.ExclusiveTable[tid]
  if not u then return nil end
  local g, rec = {}, {}
  for id, r in pairs(config.GemTable) do
    if r.HeroID == tid and r.GemEnable then g[#g + 1] = id end
  end
  table.sort(g)
  local gh = config.GemHeroTable[tid]
  if gh and gh.Recommend then for i = 1, #gh.Recommend do rec[#rec + 1] = gh.Recommend[i] end end
  return u.MaxQuality or 0, u.UnitJob or 0, e and e.MaxLevel or -1, table.concat(g, ','), table.concat(rec, ',')
end"""
_LUA_FORGE = """function()
  local o = {}
  for job, rows in pairs(config.GemForgingTable) do
    for q, r in pairs(rows) do
      local c = {}
      for i = 1, #(r.Cost or {}) do c[#c + 1] = r.Cost[i] end
      o[#o + 1] = job .. ';' .. q .. ';' .. tostring(r.Condition) .. ';' .. tostring(r.NeedPrev) .. ';' .. table.concat(c, ',')
    end
  end
  table.sort(o)
  return table.concat(o, '\\n')
end"""
_LUA_PARAM = """function(n)
  local r = config.ParamTable[enum.ParamName[n]]
  return r and r.Value or -1
end"""
_LUA_EP = """function(level)
  local r = config.UnitEpLevelTable[level]
  if not r then return nil end
  local c = {}
  for i = 1, #(r.UpToCost or {}) do c[#c + 1] = r.UpToCost[i] end
  return table.concat(c, ',')
end"""
_LUA_EX = """function(tid, level)
  local t = config.ExclusiveHeroLevelTable[tid]
  local r = t and t[level]
  if not r then return nil end
  local c = {}
  for _, k in ipairs({'UpgradeCosts', 'CommonMaterialCost'}) do
    for i = 1, #(r[k] or {}) do c[#c + 1] = r[k][i] end
  end
  return table.concat(c, ',')
end"""


def _csv(s):
    return [int(x) for x in str(s or "").split(",") if x != ""]


def load_rules(lua, tids):
    """Rules for the heroes `tids` from the hosted engine's config tables (READ IN CODE: Unit.MaxQuality and
    UnitJob, Exclusive.MaxLevel, Gem, GemHero.Recommend, GemForging, UnitEpLevel, ExclusiveHeroLevel, Param)."""
    lua.eval(_LUA_LOAD)("Unit,Exclusive,ExclusiveHeroLevel,Gem,GemHero,GemForging,Param,UnitEpLevel")
    get = lua.eval(_LUA_HERO)
    heroes = {}
    for t in tids:
        r = get(t)
        if r is not None:
            heroes[t] = HeroRules(int(r[0]), int(r[1]), int(r[2]), frozenset(_csv(r[3])), tuple(_csv(r[4])))
    forge = {}
    for line in str(lua.eval(_LUA_FORGE)()).splitlines():
        job, q, cond, prev, cost = line.split(";")
        forge.setdefault(int(job), {})[int(q)] = (floor_of(cond), prev == "true", _csv(cost))
    param = lua.eval(_LUA_PARAM)
    ep, ex = lua.eval(_LUA_EP), lua.eval(_LUA_EX)
    ep_max = int(lua.eval("""function() local m = 0 for k in pairs(config.UnitEpLevelTable) do if k > m then m = k end end
      return m end""")())

    def ep_cost(level):
        r = ep(level)
        return None if r is None else _csv(r)

    def ex_cost(hero, level):
        r = ex(hero, level)
        return None if r is None else _csv(r)
    return Rules(heroes, forge, ep_cost, ex_cost, ep_max, int(param("QualityUnlock_Exclusive")),
                 int(param("QualityUnlock_AwakeSkill")), int(param("QualityUnlock_MasterySkill")),
                 int(param("Knight_KnightLevelLimit")))


def balances_of(user):
    """{(1001, currency type): amount, (1, item tid): amount} of a Dn_User."""
    out = {(1001, c.type): c.amount for c in user.currencies}
    out.update({(1, i.tid): i.amount for i in user.items})
    return out


def account_context(user):
    floors = [b.maxFinishedFloor for b in user.idolTower.baseInfos]
    # the client's GetIdolTowerFinishedMaxFloor starts at 0 and returns 0 for an empty list
    return Context(max(floors, default=0), user.knight.epLv or None, balances_of(user))


# ---- specs ------------------------------------------------------------------------------------------------------

def _gem_part(text):
    m = re.fullmatch(r"(\d+)(?::(\d+))?", text)
    if not m:
        raise WhatIfError(f"gems: {text!r} is not quality:series")
    return int(m.group(1)), (int(m.group(2)) if m.group(2) is not None else None)


def parse_spec(text):
    """`133:epLevel=+10,quality=13` -> (133, [(field, relative, value)]); a gems value is None (none) or a list of
    (quality, series or None) per position (one entry is used for all three). Syntax only; the rules are `apply`."""
    hero, sep, rest = text.partition(":")
    if not sep or not hero.strip().isdigit() or not rest:
        raise WhatIfError(f"{text!r}: expected HERO:field=value[,field=value]")
    edits = []
    for part in rest.split(","):
        name, eq, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if not eq or name not in FIELDS:
            raise WhatIfError(f"{text!r}: unknown field {name!r} (one of {', '.join(FIELDS)})")
        if any(e[0] == name for e in edits):
            raise WhatIfError(f"{text!r}: {name} twice")
        if name == "gems":
            if value == "none":
                edits.append((name, False, None))
                continue
            parts = [_gem_part(p) for p in value.split("/")]
            if len(parts) not in (1, 3):
                raise WhatIfError(f"gems: one quality:series for all three positions, or three joined with '/'")
            edits.append((name, False, parts))
        elif name == "exclusiveActivated":
            if value.lower() not in ("1", "0", "true", "false"):
                raise WhatIfError(f"exclusiveActivated: {value!r} is not 1/0/true/false")
            edits.append((name, False, value.lower() in ("1", "true")))
        else:
            if not re.fullmatch(r"[+-]?\d+", value):
                raise WhatIfError(f"{name}: {value!r} is not a whole number")
            if value[0] in "+-" and name != "epLevel" and name != "exclusiveLevel":
                raise WhatIfError(f"{name}: a relative value only for epLevel and exclusiveLevel")
            edits.append((name, value[0] in "+-", int(value)))
    return int(hero), edits


def spec_text(tid, edits):
    """The canonical text of parsed edits (what the result key and the report carry)."""
    def one(name, rel, v):
        if name == "gems":
            return "none" if v is None else "/".join(f"{q}" if s is None else f"{q}:{s}" for q, s in v)
        if name == "exclusiveActivated":
            return str(int(v))
        return f"{v:+d}" if rel else str(v)
    return f"{tid}:" + ",".join(f"{n}={one(n, r, v)}" for n, r, v in edits)


def gem_state(hero):
    return list(hero.gemIDs)


def gem_quality(ids):
    """The lowest quality of three gems (0 when fewer than three are worn: the set is not full)."""
    qs = [decode_gem(g)[2] for g in ids]
    return min(qs) if len(qs) == 3 else 0


def _build_gems(tid, parts, hr):
    """gem ids of the per-position (quality, series) parts, checked against the hero's enabled Gem rows."""
    parts = parts * 3 if len(parts) == 1 else parts
    ids = []
    for pos, (q, s) in enumerate(parts, 1):
        if s is None:
            if q >= 10:
                raise WhatIfError(f"gems: quality {q} needs a series (series 1/8/9/16/30 exist at 10-12; the hero's"
                                  f" recommended: {sorted({decode_gem(g)[3] for g in hr.recommend})})")
            s = 0
        if s == 99:
            raise WhatIfError("gems: series 99 is GemEnable=false in the Gem config")
        g = gem_id(tid, pos, q, s)
        if g not in hr.gems:
            raise WhatIfError(f"gems: id {g} (quality {q}, series {s}, position {pos}) is not an enabled Gem row of"
                              f" hero {tid}")
        ids.append(g)
    return ids


@dataclass
class Applied:
    """What an edit did: change lines, warnings, the cost (resolved {(type, id): amount}) and what is not resolved."""
    changes: list
    warnings: list
    cost: dict
    unresolved: list
    gem_quality: int = None  # the quality of the gems worn after, when the edit set gems
    forgeable: bool = None


def _add(cost, flat, times=1):
    for t, i, a in triples(flat):
        cost[(t, i)] = cost.get((t, i), 0) + a * times


def apply(hero, edits, rules, ctx):
    """Apply parsed `edits` to a copy of the msg.Hero `hero`, validating against `rules` (the config rules in the
    module docstring) -> (new Hero, Applied). Raises WhatIfError on a rule the config breaks; epLevel past the
    Knight gap and a gem quality the account cannot forge are warnings only."""
    tid = hero.tid
    hr = rules.heroes.get(tid)
    if hr is None:
        raise WhatIfError(f"hero {tid} is not in the Unit config")
    st = {"epLevel": hero.epLevel, "exclusiveLevel": hero.exclusiveLevel, "exclusiveActivated": hero.exclusiveActivated,
          "quality": hero.quality, "awakenLevel": hero.awakenLevel, "masteryLevel": hero.masteryLevel,
          "gems": gem_state(hero)}
    old = dict(st)
    for name, rel, v in edits:
        if name == "gems":
            st["gems"] = [] if v is None else _build_gems(tid, v, hr)
        else:
            st[name] = st[name] + v if rel else v
    warnings = []
    q = st["quality"]
    if not 1 <= q <= hr.max_quality:
        raise WhatIfError(f"{tid} quality {q}: must be 1 to Unit.MaxQuality {hr.max_quality}")
    if not 1 <= st["epLevel"] <= rules.ep_max:
        raise WhatIfError(f"{tid} epLevel {st['epLevel']}: must be 1 to {rules.ep_max} (UnitEpLevel)")
    if not 0 <= st["exclusiveLevel"] <= hr.ex_max:
        raise WhatIfError(f"{tid} exclusiveLevel {st['exclusiveLevel']}: must be 0 to {hr.ex_max}"
                          f" (Exclusive.MaxLevel; level {hr.ex_max + 1} has no stat row)")
    if st["exclusiveActivated"] and q < rules.unlock_ex:
        raise WhatIfError(f"{tid}: exclusive activation needs quality {rules.unlock_ex} (QualityUnlock_Exclusive),"
                          f" quality is {q}")
    if not 0 <= st["awakenLevel"] <= 2:
        raise WhatIfError(f"{tid} awakenLevel {st['awakenLevel']}: must be 0 to 2")
    if st["awakenLevel"] and q < rules.unlock_awake:
        raise WhatIfError(f"{tid}: awakenLevel {st['awakenLevel']} needs quality {rules.unlock_awake}"
                          f" (QualityUnlock_AwakeSkill), quality is {q}")
    if not 0 <= st["masteryLevel"] <= 3:
        raise WhatIfError(f"{tid} masteryLevel {st['masteryLevel']}: must be 0 to 3")
    if st["masteryLevel"] and q < rules.unlock_mastery:
        raise WhatIfError(f"{tid}: masteryLevel {st['masteryLevel']} needs quality {rules.unlock_mastery}"
                          f" (QualityUnlock_MasterySkill), quality is {q}")
    if st["exclusiveLevel"] and not st["exclusiveActivated"]:
        warnings.append(f"{tid}: exclusiveLevel {st['exclusiveLevel']} is read only when activated"
                        " (ExclusiveAttribs): no effect until exclusiveActivated=1")
    if ctx.knight_ep is not None and st["epLevel"] > ctx.knight_ep + rules.knight_gap and st["epLevel"] > old["epLevel"]:
        warnings.append(f"{tid}: epLevel {st['epLevel']} is past Knight.epLv {ctx.knight_ep} + {rules.knight_gap}"
                        " (IsEpKnightCanUpgrade): the client would not let the player train it")
    gq = forgeable = None
    if sorted(st["gems"]) != sorted(old["gems"]):  # the same gems in another list order are no change
        gq = gem_quality(st["gems"]) if st["gems"] else 0
        forgeable = True
        for g in st["gems"]:
            if g in old["gems"]:
                continue
            gqx = decode_gem(g)[2]
            row = rules.forge.get(hr.job, {}).get(gqx)
            need = row[0] if row else None
            if need is not None and ctx.floor is not None and need > ctx.floor:
                forgeable = False
        if not forgeable:
            warnings.append(f"{tid}: gem quality {max(decode_gem(g)[2] for g in st['gems'])} is not forgeable at the"
                            f" account's Idol Tower floor {ctx.floor} (GemForging condition)")
    new = type(hero)()
    new.CopyFrom(hero)
    new.epLevel, new.exclusiveLevel, new.exclusiveActivated = st["epLevel"], st["exclusiveLevel"], st["exclusiveActivated"]
    new.quality, new.awakenLevel, new.masteryLevel = q, st["awakenLevel"], st["masteryLevel"]
    del new.gemIDs[:]
    new.gemIDs.extend(st["gems"])
    changes = [f"{tid} {k} {_show(old[k])} -> {_show(st[k])}" for k in FIELDS[:-1] if st[k] != old[k]]
    if sorted(st["gems"]) != sorted(old["gems"]):  # the same gems in another list order are no change
        changes.append(f"{tid} gems {old['gems']} -> {st['gems']}")
    cost, unresolved = {}, []
    if st["epLevel"] > old["epLevel"]:
        for n in range(old["epLevel"] + 1, st["epLevel"] + 1):
            c = rules.ep_cost(n) if rules.ep_cost else None
            if c is None:
                unresolved.append(f"epLevel {n}: no UnitEpLevel row")
            _add(cost, c)
    if st["exclusiveActivated"] and (not old["exclusiveActivated"] or st["exclusiveLevel"] > old["exclusiveLevel"]):
        first = old["exclusiveLevel"] + 1 if old["exclusiveActivated"] else 0
        for n in range(first, st["exclusiveLevel"] + 1):
            c = rules.ex_cost(tid, n) if rules.ex_cost else None
            if c is None:
                unresolved.append(f"exclusive level {n}: no row")
            _add(cost, c)
    old_at = {decode_gem(o)[1]: o for o in old["gems"]}  # by the position in the id, not the list index
    for g in st["gems"]:
        o = old_at.get(decode_gem(g)[1])
        if g != o and o is not None and decode_gem(g)[2] == decode_gem(o)[2]:
            unresolved.append(f"gem {g}: same-quality series change, cost not resolved")
        if g != o and (o is None or decode_gem(g)[2] > decode_gem(o)[2]):
            row = rules.forge.get(hr.job, {}).get(decode_gem(g)[2])
            if row is None:
                unresolved.append(f"gem quality {decode_gem(g)[2]}: no GemForging row")
            else:
                _add(cost, row[2])
    for k in ("quality", "awakenLevel", "masteryLevel"):
        if st[k] > old[k]:
            unresolved.append(f"{k} cost not resolved")
    for (t, i), a in list(cost.items()):
        if t not in (1001, 1):  # CostGroup (29) and any other type: kept as text, never summed with a balance
            unresolved.append(f"asset type {t} id {i} x{a} not resolved" + (" (CostGroup)" if t == 29 else ""))
            del cost[(t, i)]
    return new, Applied(changes, warnings, cost, unresolved, gq, forgeable)


def _show(v):
    return int(v) if isinstance(v, bool) else v


def affordable(applied, balances):
    """True when every resolved cost is covered and nothing is unresolved, False when a resolved one is not,
    None when it could be but something is not resolved."""
    if any(balances.get(k, 0) < a for k, a in applied.cost.items()):
        return False
    return None if applied.unresolved else True


def cost_text(applied, balances):
    parts = [f"{'currency' if t == 1001 else 'item'} {i} x{a:,} (have {balances.get((t, i), 0):,})"
             for (t, i), a in sorted(applied.cost.items())]
    if applied.unresolved:
        parts.append("not resolved: " + "; ".join(sorted(set(applied.unresolved))))
    return "; ".join(parts) or "free"


def short_cost(applied, balances):
    parts = [f"{i}:{a:,}{'' if balances.get((t, i), 0) >= a else '!'}" for (t, i), a in sorted(applied.cost.items())]
    if applied.unresolved:
        parts.append("+?")
    return ", ".join(parts) or "-"


def apply_specs(roster, specs, rules, ctx):
    """Apply the spec texts to {tid: Hero} (in place, in order) -> [(spec, Applied)]. Raises WhatIfError."""
    out = []
    for text in specs:
        tid, edits = parse_spec(text)
        if tid not in roster:
            raise WhatIfError(f"{text!r}: hero {tid} is not in the account's roster")
        roster[tid], applied = apply(roster[tid], edits, rules, ctx)
        out.append((spec_text(tid, edits), applied))
    return out


def check_syntax(specs):
    """Parse every spec (no config needed) -> the canonical texts, sorted (the result key's). One spec per hero: the
    specs are applied in this sorted order, so two on one hero could apply in another order than given;
    put several fields in one spec instead (133:quality=13,awakenLevel=1)."""
    parsed = [parse_spec(s) for s in specs]
    tids = [t for t, _ in parsed]
    dup = sorted({t for t in tids if tids.count(t) > 1})
    if dup:
        raise WhatIfError(f"one --what-if per hero (several fields go in one spec, comma-separated): {dup}")
    return sorted(spec_text(t, e) for t, e in parsed)


# ---- the flip ---------------------------------------------------------------------------------------------------

def _gem_options(tid, hr, above=None, below=None):
    """[(quality, series)] of the full gem sets of hero `tid` that exist: series 0 up to quality 9, the Recommend
    series at 10-12 (only those with all three positions enabled in the Gem config)."""
    rec = {}
    for g in hr.recommend:
        _, _, q, s = decode_gem(g)
        if s not in rec.setdefault(q, []):
            rec[q].append(s)
    out = []
    for q in GEM_QUALITIES:
        if (above is not None and q <= above) or (below is not None and q >= below):
            continue
        for s in ([0] if q < 10 else rec.get(q, [])):
            if all(gem_id(tid, p, q, s) in hr.gems for p in (1, 2, 3)):
                out.append((q, s))
    return out


def gem_sets(tid, hr):
    """[(quality, series)] of every full charm set of hero `tid`: all three positions enabled in the Gem config, whether
    the game recommends the series or not, by quality, then series."""
    ids = {decode_gem(g)[2:] for g in hr.gems}
    return sorted((q, s) for q, s in ids if all(gem_id(tid, p, q, s) in hr.gems for p in (1, 2, 3)))


def candidates(hero, rules, down=False):
    """The single-step candidates for one hero as [(label, edits)], edits as parse_spec's. Counts: epLevel 3 (or
    fewer at the cap), EX activation when quality allows and not activated (+ the levels of EX_LEVELS above the
    current), gems at each higher quality (+ none and one lower with `down`), quality +1 (and +awakening when it
    reaches 13), awakening +1 at 13+, mastery 3 (quality >= 9)."""
    hr = rules.heroes[hero.tid]
    out = []
    for n in EP_STEPS:
        if hero.epLevel + n <= rules.ep_max:
            out.append((f"epLevel +{n}", [("epLevel", True, n)]))
    if hero.quality >= rules.unlock_ex:
        act = hero.exclusiveActivated
        if not act:
            out.append(("EX activate", [("exclusiveActivated", False, True)]))
        for lv in EX_LEVELS:
            if lv <= hr.ex_max and (lv > hero.exclusiveLevel or not act):
                out.append((f"EX level {lv}", [("exclusiveActivated", False, True), ("exclusiveLevel", False, lv)]))
    cur = gem_quality(list(hero.gemIDs))
    for q, s in _gem_options(hero.tid, hr, above=cur):
        out.append((f"gems q{q} s{s}", [("gems", False, [(q, s)])]))
    if down:
        if hero.gemIDs:
            out.append(("gems none", [("gems", False, None)]))
            lower = _gem_options(hero.tid, hr, below=cur) if cur else []
            if lower:
                q, s = lower[-1]
                out.append((f"gems q{q} s{s} (lower)", [("gems", False, [(q, s)])]))
    q = hero.quality
    if q < MAX_HERO_QUALITY_STEP and q + 1 <= hr.max_quality:
        out.append((f"quality {q + 1}", [("quality", False, q + 1)]))
        if q + 1 >= rules.unlock_awake and hero.awakenLevel < 1:
            out.append((f"quality {q + 1} + awaken 1", [("quality", False, q + 1), ("awakenLevel", False, 1)]))
    if q >= rules.unlock_awake and hero.awakenLevel < 2:
        out.append((f"awaken {hero.awakenLevel + 1}", [("awakenLevel", False, hero.awakenLevel + 1)]))
    if q >= rules.unlock_mastery and hero.masteryLevel < 3:
        out.append(("mastery 3", [("masteryLevel", False, 3)]))
    return out


def flip(ex, play_hero, stage, group, rule, team, slots, seeds, roster, rules, ctx, down=False):
    """Play every single-step candidate of every hero of `team` on `seeds`, plus the base (`play_hero` is
    tools.lineup._play_hero, which the pool's workers can run) ->
    (base, rows): base = (wins, damage), rows = [dict(hero, change, wins, seeds, damage, delta, cost, afford,
    forgeable, applied, errors, new: the changed msg.Hero bytes)] best first by (wins, damage), then hero and label (deterministic)."""
    jobs = [(None, "base", None, None)]
    for tid in team:
        for label, edits in candidates(roster[tid], rules, down):
            try:
                new, ap = apply(roster[tid], edits, rules, ctx)
            except WhatIfError:
                continue  # a candidate the rules reject is not offered
            jobs.append((tid, label, new.SerializeToString(), ap))
    tasks, owner = [], []
    for j, (tid, _, blob, _) in enumerate(jobs):
        for seed in seeds:
            play = (stage, group, rule, tuple(team), seed) if slots is None else \
                (stage, group, rule, tuple(team), seed, None, tuple(slots))
            tasks.append((tid, blob, play))
            owner.append(j)
    res = list(ex.map(play_hero, tasks, chunksize=2))
    score = [[0, 0, 0] for _ in jobs]
    for j, r in zip(owner, res):
        score[j][0] += r[3] == 1
        score[j][1] += r[4]
        score[j][2] += r[3] is None
    base_w, base_d, _ = score[0]
    rows = []
    for (tid, label, new, ap), (w, d, err) in list(zip(jobs, score))[1:]:
        rows.append({"hero": tid, "change": label, "wins": w, "seeds": len(seeds), "damage": d,
                     "delta": d / base_d - 1 if base_d else None, "afford": affordable(ap, ctx.balances),
                     "forgeable": ap.forgeable, "past_gap": any("Knight.epLv" in x for x in ap.warnings),
                     "cost": short_cost(ap, ctx.balances), "cost_full": cost_text(ap, ctx.balances), "errors": err, "new": new})
    rows.sort(key=lambda r: (-r["wins"], -r["damage"], r["hero"], r["change"]))
    return (base_w, base_d), rows, len(tasks)


def print_flip(stage, team, base, rows, n_seeds, battles, seconds, top=10):
    bw, bd = base
    print(f"flip, stage {stage}, team {list(team)}: base {bw} of {n_seeds} wins, damage {bd / n_seeds / 1e9:,.1f}B;"
          f" {len(rows)} candidates, {battles} battles, {seconds:.0f}s")
    print(f"  {'hero':>5} {'change':26} {'wins':>6} {'damage':>9} {'vs base':>8}  flags  cost (id:amount, ! = short)")
    for r in rows[:top]:
        flags = ("F" if r["forgeable"] is False else "") + ("G" if r["past_gap"] else "") + \
                {True: "", False: "$", None: "?"}[r["afford"]] + ("E" if r["errors"] else "")
        delta = "n/a" if r["delta"] is None else f"{r['delta']:+.1%}"
        print(f"  {r['hero']:>5} {r['change']:26} {r['wins']:>3}/{r['seeds']:<2} {r['damage'] / r['seeds'] / 1e9:>8,.1f}B"
              f" {delta:>8}  {flags:5}  {r['cost']}")
    print("  flags: F gem quality not forgeable at the account's Idol Tower floor, G past the Knight epLv gap,"
          " $ cost exceeds a balance, ? cost not fully resolved, E host errors")


def add_options(ap):
    ap.add_argument("--flip", action="store_true", help="OPT-20: play every single-step upgrade of each hero of the"
                    " best placed team (or --team) and rank them (docs/sim/optimizer.md)")
    ap.add_argument("--flip-seeds", type=int, default=4, help="seeds per flip candidate (default 4)")
    ap.add_argument("--flip-down", action="store_true", help="also try the gems removed / one quality lower")
    ap.add_argument("--flip-top", type=int, default=10, help="candidates printed (all are in --json)")
    ap.add_argument("--team", help="flip this team (comma-separated hero ids) instead of searching; with --slots")
    ap.add_argument("--slots", help="squares of --team, one per unit (heroes, then subordinates), plus the pet and its subordinate"
                                  " when the stage plays pets")


def parse_ints(text, what):
    try:
        return [int(x) for x in text.split(",")]
    except ValueError:
        raise SystemExit(f"{what}: comma-separated whole numbers, not {text!r}")
