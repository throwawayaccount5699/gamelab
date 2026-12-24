"""One hit, as the game's Lua resolves it: skill power, then the stages of `ed.Unit:TakeDamage`.

Why: the hosted engine (gamelab.sim.host) runs the game's own code, but a calculator and the optimizer (OPT) need the
formulas as plain Python they can read and change. Each function here ports one Lua method and keeps its operand
order, because reordering float operations changes the last bit. `tools.check_hits` feeds every call the engine makes
in a set of battles to these functions and counts exact matches (docs/sim/rules.md, "Damage" rows).

Sources: the other group's spec (IMPORTED, analysis/combat_formulas.md, sections 1 to 7), re-read against the
decompiled `game_module1.lua` methods named in each docstring (READ IN CODE, iOS 1.8.21).

A unit is a dict: attribs (final attribute values, missing keys read as 0), camp ("player", "enemy", "neutral"),
hp, level, tid, tag_id, influenceID. ctx holds what the engine reads from BattleEngine and config:
  mode_category, pattern (enum names), hex_distance, unit_tags {tag_id: UnitTag row}, and, when the attacker has
  modeLevelSuppressCoef, level_suppress (the results of ed.getLevelSuppressCoefAToB and getEpLevelSuppressCoefAToB);
  in boss patterns (nonrandom), outer_score (BattleEngine:GetCampTeamOuterScore of the attacker's camp).
Paths that need tables or helpers not ported yet raise Unsupported, so a caller never gets a silently wrong number.
"""
import math

BIAS = [-0.01, -0.0092, -0.0083, -0.0075, -0.0067, -0.0058, -0.005, -0.0042, -0.0033, -0.0025, -0.0017, -0.0008, 0,
        0.0008, 0.0017, 0.0025, 0.0033, 0.0042, 0.005, 0.0058, 0.0067, 0.0075, 0.0083, 0.0092, 0.01]  # in the Lua source
PVE_ENEMY_CRIT = {"Stage", "IdolTower", "DreamBoss", "MegaBoss", "Disaster"}  # Unit:GetDmgCritical: coef 1.03


class Unsupported(Exception):
    """The input takes a path this module does not port yet."""


def attr(u, k):
    return u["attribs"].get(k) or 0


def softcap(x):
    """DmgP - DmgD below -90, shared by CalDmgUpRule and CalDmgDownRule."""
    return x if x >= -90 else 10 * (x + 90) / (-x - 40) - 90


def power(ratio, plus_attr, caster, basic, team_atk=None):
    """ed.Skill:Power. ratio, plus_attr: the Skill row's PlusRatio and PlusAttr; caster is the unit read
    (PlusAttrUnit picks the caster, the hit target, or the skill's own target). team_atk:
    GetCampTeamAttribute(camp, "ATK"). Power is 0 only when PlusRatio is 0 or PlusAttr is the empty string; a row
    with no PlusAttr (nil) still gets the level terms, with the attribute read as 0 (MEASURED, tools.check_power)."""
    if ratio == 0 or plus_attr == "":
        return 0
    ratio = ratio or 0
    if plus_attr == "TeamATK":
        return team_atk * ratio
    base, lv_coef = (0, 0) if basic else (ratio * 30, ratio * 1.5)
    value = attr(caster, plus_attr) if plus_attr else 0
    return base + lv_coef * (caster.get("level") or 0) + ratio * value


def crit(dmg, dfn, src, ctx, rand, crit_arg=None, surely=False):
    """Unit:CalDmgCritical -> (dmg, is_crit). One draw unless the pattern is Organ."""
    if src.get("influenceID", 0) > 0:
        raise Unsupported("fixProbability needs RedInfluenceParam")
    extra = crit_arg if isinstance(crit_arg, (int, float)) and not isinstance(crit_arg, bool) else 0
    p = min(max((attr(src, "CRIT") + extra) / 100 - attr(dfn, "RES") / 100, 0), 1)
    is_crit = ctx.get("pattern") != "Organ" and p > rand()
    if surely:
        is_crit = True
    if isinstance(crit_arg, bool):
        is_crit = crit_arg
    rate = src.get("lancer_rate")  # lancer's Atk3_GetDmgCritical applies (SArg0; Heroes/lancer.lua 265-352): its own
    lancer = isinstance(rate, (int, float)) and not isinstance(rate, bool)  # coefficient, never the PVE 1.03
    if src["camp"] == "enemy" and ctx.get("mode_category") in PVE_ENEMY_CRIT and not lancer:
        coef = 1.03
    else:  # ed.calculateCritCoef
        d = attr(src, "CritP") / 100 - attr(dfn, "CritD") / 100
        if lancer:
            d += min(max(attr(src, "CRIT") / 100 - attr(dfn, "RES") / 100, 0), 1) * rate * 100
        coef = 1.5 + (max(d, -0.3) if d < 0 else min(d, 1.5))
    return dmg * (coef if is_crit else 1), is_crit


def tag_restrain(src, dfn, ctx):
    """Unit:GetTagRestrain: the UnitTag row of the attacker's tag names two tags it does extra damage to."""
    row = ctx["unit_tags"].get(src.get("tag_id"))
    if dfn.get("tag_id") is not None and row:
        if dfn["tag_id"] == row.get("TagID1"):
            return row["DmgCoef1"]
        if dfn["tag_id"] == row.get("TagID2"):
            return row["DmgCoef2"]
    return 1


def up_rule(dmg, dtype, dfn, src, ctx, rand):
    """Unit:CalDmgUpRule. One draw (the +-2.5% spread) when dmg > 0."""
    if src and src.get("modeLevelSuppressCoef"):
        # shortcut: the two helper results come from the caller (ctx["level_suppress"]); port
        # getLevelSuppressCoefAToB / getEpLevelSuppressCoefAToB and the RedLevel table when a caller has no engine
        if "level_suppress" not in ctx:
            raise Unsupported("level suppression needs RedLevel")
        lv, ep = ctx["level_suppress"]
        dmg = (1 + max(-0.8, lv)) * dmg
        dmg = (1 + max(-0.93, ep)) * dmg
    if ctx.get("guildSuppressCoef", 0) > 0:
        raise Unsupported("guild suppression is not ported")
    if ctx.get("mode_category") in ("Duel", "Tournament"):
        raise Unsupported(f"{ctx['mode_category']} hero tables are not ported")
    if src and dmg > 0 and dtype != "lostHp":
        dmg = dmg * tag_restrain(src, dfn, ctx)
    if dmg > 0:
        r = rand()
        if src and src["camp"] == "player" and ctx.get("nonrandom"):
            # boss patterns: the draw is bent so its mean is BIAS[team score]
            # shortcut: the score comes from the caller (ctx["outer_score"], GetCampTeamOuterScore), not ported
            if "outer_score" not in ctx:
                raise Unsupported("the non-random pattern needs GetCampTeamOuterScore")
            b = BIAS[min(max(math.floor(ctx["outer_score"]), 0), 24)]
            p = 0.5 + b / 0.025
            t = 1 - p
            dmg = dmg * (1 + (-0.025 + r / t * 0.025 if r < t else (r - t) / p * 0.025))
        else:
            dmg = dmg * (1 + (r * 2 * 0.025 - 0.025))  # this order, not (2r - 1) * 0.025
        if dfn["hp"] / dfn["attribs"]["HP"] < 0.5:
            dmg = dmg * ((100 + attr(src, "HalfHp")) / 100)
        x = softcap(attr(src, "DmgP") - attr(dfn, "DmgD")) / 100
        if x > 0:
            dmg = dmg * (1 + x)
    return dmg


def down_rule(dmg, dfn, src, ctx):
    """Unit:CalDmgDownRule: BLOCK on ranged hits, then the negative part of DmgP - DmgD.
    shortcut: CalIgnoreDmgDownRule taken as the identity (its default); check_hits skips units that override it."""
    if dmg > 0:
        if ctx["hex_distance"] > 1:
            dmg = dmg * min(max(100 - max(attr(dfn, "BLOCK"), 0), 10) / 100, 1)
        x = softcap(attr(src, "DmgP") - attr(dfn, "DmgD")) / 100
        if x < 0:
            dmg = dmg * (1 + x)
    return dmg


def defence(dmg, dtype, dfn, src):
    """Unit:CalDmgDefence: dmg * ATK / (ATK + 3 * effective ARM or MR); Holy and lostHp ignore defence.
    shortcut: no ignoreDef buffs, useSkillAttribs or CalIgnoreDefDivision override; check_hits skips those."""
    atk, pt = attr(src, "ATK"), attr(src, "PT")
    d = 0
    if dtype == "AD":
        d = attr(dfn, "ARM") * (1 - pt / 100)
    elif dtype == "AP":
        d = attr(dfn, "MR") * (1 - pt / 100)
    d = max(d, 0)
    ign = min(0, dmg)
    den = atk + 3 * d
    if math.fabs(den) <= 1:
        den = 1
    return (dmg - ign) * (atk / den) + ign


# --- buff hooks inside Unit:TakeDamage (the default ed.Buff methods; hero and skill buffs may override them) ---
# TakeDamage runs, per buff in list order: the attacker's MakeDamageMulti then MakeHpLossMulti; the defender's
# OnDamagedMulti then OnHpLossMulti; (up rule); the defender's OnDamagedDivision then OnHpLossDivision; the
# attacker's MakeDamageDivision then MakeHpLossDivision; (down rule, defence); the defender's OnDamagedShield until
# dmg <= 0. READ IN CODE (game_module1 142776-143841). Each hook is checked on its own by tools.check_hits.


def support_coef(owner, caster, kind, coop_b, coop_n):
    """Unit:GetSupportCoef (game_module1 141407-141528). kind None or "heal": the owner's HEAL and ONLYHEAL times
    the caster's CURE and ONLYCURE, clamped to [0, 2.5]; "shield": HEAL times CURE only; anything else ("buff"): 1.
    Then x (1 + clamp((CoopB - CoopN)/100, -0.98, 1.5)), CoopB the owner camp's team value, CoopN the opposing
    camp's (enemy for a player unit, player otherwise), both from BattleEngine:GetCampTeamAttribute (caller's)."""
    s = 1
    c = caster["attribs"] if caster else {}
    if kind is None or kind == "heal":
        a = (attr(owner, "HEAL") + 100) / 100
        b = attr(owner, "ONLYHEAL") / 100
        cure = ((c.get("CURE") or 0) + 100) / 100
        only = (c.get("ONLYCURE") or 0) / 100
        s = s * max(min(2.5, (a + b) * (cure + only)), 0)
    elif kind == "shield":
        a = (attr(owner, "HEAL") + 100) / 100
        cure = ((c.get("CURE") or 0) + 100) / 100
        s = s * max(min(2.5, a * cure), 0)
    return s * (1 + max(min(1.5, (coop_b - coop_n) / 100), -0.98))


def buff_make_multi(dmg, value, s):
    """Buff:MakeDamageMulti / MakeHpLossMulti: value is info.MakeDmgMulti / MakeHpLossMulti, s the owner's
    GetSupportCoef(caster, "buff"). Never lowers damage."""
    return dmg * max(1 + value * s, 1)


def buff_division(dmg, value):
    """Buff:MakeDamageDivision / MakeHpLossDivision: value is info.MakeDmgDivision / MakeHpLossDivision."""
    return dmg * min(max(1 - value, 0), 1)


def buff_on_multi(dmg, value):
    """Buff:OnDamagedMulti / OnHpLossMulti: value is info.TakeDmgMulti / TakeHpLossMulti (no support coef)."""
    return dmg * max(1 + value, 1)


def buff_on_division(dmg, value, s):
    """Buff:OnDamagedDivision / OnHpLossDivision: value is info.TakeDmgDivision / TakeHpLossDivision, s as in
    buff_make_multi. One buff keeps at least 20% of the hit, unless its own value alone cuts deeper."""
    return dmg * min(max(1 - value * s, min(1 - value, 0.2)), 1)


def buff_shield(dmg, dtype, shield, shield_type):
    """Buff:OnDamagedShield -> (dmg passed on, shield left, absorbed). Holy and non-positive hits pass; a typed
    shield ("AD"/"AP") only takes its own type. A shield at or below 0 after the hit is removed by the engine and
    the overflow passes on. The owner's shield_value drops by `absorbed` (to 0 when <= ed.epsilon)."""
    if dtype == "Holy" or dmg <= 0:
        return dmg, shield, 0
    if shield > 0 and (shield_type == "common" or (dtype and dtype == shield_type)):
        absorbed = min(dmg, shield)
        shield = shield - dmg
        return (-shield if shield <= 0 else 0), shield, absorbed
    return dmg, shield, 0


def immune(dtype, dfn, src):
    """Unit:TakeDamage's immunity gate -> "invulnerable", "imu" or None. READ IN CODE (game_module1 142813-142976;
    the hot update's copy, hu_game_module1 144020-144183, is the same): after OnDamageAttempt, an `invulnerable`
    defender takes nothing from an enemy (src.foecamp == its camp); from anyone else (an ally, or no attacker) it
    takes nothing either, unless it is not neutral and also `compatible`, and then the type check below still runs.
    Then by damage type: AD with `pimu`, AP with `mimu`, Holy with `himu` -> nothing (the engine returns
    {lost = 0, reason = "imu"}); any other type passes. Both paths return before the crit roll: no draws, no bCrit.
    dfn["imu"] holds the defender's buff_effects flags (invulnerable, compatible, pimu, mimu, himu) as booleans
    with Lua truthiness (any non-nil, non-false value is True; the recorder converts them); camps are
    ed.BattleCamp names ("player", "enemy", "neutral", "both").
    shortcut: on the "imu" path the Lua also logs the hit (ed.btLog.takeDamage) and adds dmg to the defender's
    battledata (AddBearDamage); the port does not track either, as neither changes `lost`."""
    fx = dfn.get("imu") or {}
    if fx.get("invulnerable"):
        foe = src is not None and dfn.get("camp") == src.get("foecamp")
        if foe or dfn.get("camp") == "neutral" or not fx.get("compatible"):
            return "invulnerable"
    if fx.get({"AD": "pimu", "AP": "mimu", "Holy": "himu"}.get(dtype)):
        return "imu"
    return None


def lock_hp(dmg, mode, share, hp, max_hp):
    """Buff 4005037's OnFinalDamaged wrapper (Wheel-mode scripts) on the default result dmg -> dmg; hp and max_hp
    are the owner's hp and attribs.HP, share its lockhp_hp / keephp_hp (0.7 in wheel_1809). READ IN CODE
    (decompiled unluac lines): mode "lock", SkillScripts/wheel_common_lockhp.lua lockhp_OnFinalDamaged 163-208 and
    wheel_1809.lua 308-346: 0 when share >= hp/HP, then capped at max(hp - HP x share, 0). Mode "keep",
    wheel_common_keephp.lua 232-346: x 0.05 / 0.2 / 0.4 / 0.6 / 0.7 / 0.8 / 0.9 for the first k in 1..7 with
    share >= hp/HP - 0.05k; then 0 when share >= hp/HP x 2, else capped at max(0, hp - HP x (share x 0.5))."""
    if mode == "lock":
        if share >= hp / max_hp:
            dmg = 0
        if dmg > hp - max_hp * share:
            dmg = max(hp - max_hp * share, 0)  # Lua math.max: the first argument on a tie, as Python's max
        return dmg
    for step, coef in ((0.05, 0.05), (0.1, 0.2), (0.15, 0.4), (0.2, 0.6), (0.25, 0.7), (0.3, 0.8), (0.35, 0.9)):
        if share >= hp / max_hp - step:
            dmg = dmg * coef
            break
    if share >= hp / max_hp * 2:
        return 0
    if dmg > hp - max_hp * (share * 0.5):
        return max(0, hp - max_hp * (share * 0.5))
    return dmg


def take_damage(dmg, dtype, dfn, src, ctx, rand, src_buffs, dfn_buffs, crit_arg=None, surely=False, late=None, post=None, live=True):
    """Unit:TakeDamage on the default path -> (lost, is_crit); is_crit is None when nothing is lost, as the engine
    then returns no bCrit. READ IN CODE (game_module1 142776-143841), the order of every step kept:
    dmg = max(0, dmg); (OnDamageAttempt, identity); 0 when `immune`; crit; per attacker buff MakeDamageMulti then
    MakeHpLossMulti; per defender buff OnDamagedMulti then OnHpLossMulti; up rule; (MakeDamageIncrease, identity); per defender buff OnDamagedDivision
    then OnHpLossDivision (CalIgnoreDamageDivision, identity, between them); per attacker buff MakeDamageDivision
    then MakeHpLossDivision; down rule; defence; (OnDamagedDecrease, identity); shields until dmg <= 0;
    (OnFinalDamaged, identity); 0 if dmg <= 0, else lost = min(hp, dmg).
    A buff is a dict of its row's values (MakeDmgMulti, TakeDmgDivision, ...), `s` (its owner's
    GetSupportCoef(caster, "buff")), `shield` and `ShieldType`, and for buff 4005032 `wheel_coef`: its Wheel-mode
    script wraps OnDamagedMulti / OnDamagedDivision and multiplies the default result by Func_GetDmgCoef(buff) when
    that is above 1 / below 1 (SkillScripts/wheel_common_playergrowth); and for buff 905 `lion_uses`: lion's
    OnFinalDamaged cuts a hit of at least hp - 1 to 0 while uses remain (Heroes/lion.lua); and for buff 405 on the
    attacker `lady_mult`: lady's MakeDamageMulti multiplies the default result by it when her conditions hold
    (Heroes/lady.lua; the recorder sends false when they don't); and for specter buffs 116901 / 116902 on the
    defender `specter_type` ("AP"/"AD") and `specter_cdv`: their OnDamagedDivision multiplies the default result by
    1 - customDamageValue on hits of that type (Heroes/*specter*.lua); and for buff 4406 on the attacker
    `frey_multi` / `frey_division`: freysiea's MakeDamageMulti / MakeDamageDivision multiply the default result by it
    (Heroes/freysiea.lua; false unless the caster's haste is above / below 0 on a basic skill); and for buff 4103 on
    the attacker `archer_mult`: magicarcher's bird's MakeDamageMulti multiplies the default result by 1 + dmgcoef on
    a basic skill (Heroes/magicarcher.lua, Ult_MakeDamageMulti; false otherwise); and for buff 40282000 on the
    defender `camp_cut` (v): its OnDamagedDivision multiplies the default result by 1 - v on hits from a unit of
    another camp that is not the mode's core unit (SkillScripts/camppet_monster.lua, camptalent_ep2monster.lua;
    false otherwise); and for buff 1904 on the defender `fireblade_stand`: fireblade's OnFinalDamaged cuts a hit of
    at least hp - 1 to 0 when her stones allow it and AddBuff(1905) cannot fail (Heroes/fireblade.lua; the
    recorder sends true only then, false when the stand does not apply); and for buff 4005037 on the defender
    `lock_hp` ({mode, share}): its Wheel-mode OnFinalDamaged keeps the owner's hp above a share of HP (`lock_hp`;
    false once wheel_common_lockhp's lockhp_end is set); and for buff 4005032 `wheel_multi_off`: wheel_1949's
    OnDamagedMulti returns the default result when the attacker's tid is 17 or 1; and for buff 3601 on the attacker
    `green_mult`: greenmage's MakeDamageMulti multiplies the default result by 1 + greenAtkDmgMulti on a basic skill
    (Heroes/greenmage.lua; false otherwise). Buffs 145001's and 145202's OnFinalDamaged (seameleefish, seamage,
    seashell) return the default result, so they need no field.
    Unit wrappers: dfn["crit_add"], when the defender's CalDmgCritical is wheel_1304's unit_CalDmgCritical
    (SkillScripts/wheel_1304.lua 237-273): a dict {manual, second}; the wrapper keeps the default's damage (its roll
    included), adds HP x 0.15 when `manual` (the hit's skill is the attacker's manualSkill) and HP x 0.3 more when
    `second` (also: defender tid not 44 and the attacker's ultimecount 1), HP the defender's attribs.HP, and returns
    crit_arg as the crit flag, so is_crit is its Lua truthiness, whatever the roll. The attacker's summon hero's
    SuccessMakeDamage runs after lost is fixed and is an identity for lost when it is the empty default, or
    crewshop's / giantgolemnew's wrapper on a hit of a skill other than its ult / atk2 (Heroes/crewshop.lua 197-229,
    Heroes/giantgolemnew.lua 37-94), so it needs no field. The attacker's `lancer_rate` (SArg0) is set when lancer's
    Atk3_GetDmgCritical applies (see `crit`).
    After SuccessMakeDamage the engine returns lost 0 if the defender is no longer alive or has become invulnerable
    (game_module1 143614-143631). shortcut: the port models that only with `late` (below); without it, ASSUMED that
    no hook it allows does it, and tools.check_hits would flag such a call as a differ.
    `post`: {alive, invulnerable} of the defender right after the summon hero's SuccessMakeDamage returned (the
    recorder's per-call wrapper): the engine returns 0 when it is dead or invulnerable then (same rule, applied from
    this snapshot; None: no SuccessMakeDamage override ran, the default does nothing). That hook's return value is
    ignored and `lost` is fixed before it (hu_game_module1 144807-144838, 145042-145043).
    `live`: False when the defender is dead, a field NPC or a unit carrier (IsAlive / IsFieldNpc / IsUnitCarrier,
    checked in that order at the top of the default TakeDamage). READ IN CODE (base game_module1 142776-142800, the code the host runs; hu_game_module1 143982-144006): each
    returns {lost = 0} at once, before the max(0, dmg), OnDamageAttempt, immunity gate and every draw, so the result
    is (0, None) whatever the attacker, damage or buffs are.
    `late`: the state the call reads after the attacker's MakeDamageIncrease hooks returned (default: the entry
    state): a dict with the keys dfn, src, ctx, src_buffs and dfn_buffs, and alive / invulnerable (the defender's
    state then, for the rule above). A hook that starts another
    TakeDamage there (buff 205, Heroes/ella.lua, which returns the default result after hitting the defender) can
    change the defender's hp, buffs and attributes first; the Increase loop runs after the up rule and before the
    defender's OnDamagedDivision hooks (game_module1 143187-143247), so only the steps from there on read `late`.
    shortcut: the default path only. A caller must not pass calls where a unit or buff overrides any of those hooks,
    the attacker is a commander, or a hook starts another TakeDamage other than from MakeDamageIncrease with a
    `late` state (tools.check_hits skips and counts them). On
    the immunity path only the defender's OnDamageAttempt is reached, so there only that override matters."""
    def num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    def v(b, k):
        return b.get(k) or 0

    def wheel(b):  # buff 4005032's coefficient, or None; 0 is a real coefficient (the recorder sends false for none)
        c = b.get("wheel_coef")
        return c if isinstance(c, (int, float)) and not isinstance(c, bool) else None

    if not live:
        return 0, None
    dmg = max(0, dmg)
    if dmg == 0 or immune(dtype, dfn, src):
        return 0, None
    dmg, is_crit = crit(dmg, dfn, src, ctx, rand, crit_arg, surely)
    add = dfn.get("crit_add")
    if isinstance(add, dict):  # wheel_1304's CalDmgCritical wrapper on the defender
        if add.get("manual"):
            dmg = dmg + attr(dfn, "HP") * 0.15
        if add.get("second"):
            dmg = dmg + attr(dfn, "HP") * 0.3
        is_crit = crit_arg is not None and crit_arg is not False  # it returns crit_arg, Lua truthiness
    for b in src_buffs:
        dmg = buff_make_multi(dmg, v(b, "MakeDmgMulti"), b["s"])
        lady = b.get("lady_mult")
        if isinstance(lady, (int, float)) and not isinstance(lady, bool):  # buff 405's wrapper, when it applies
            dmg = dmg * lady
        if num(b.get("frey_multi")):  # buff 4406's wrapper: caster's haste positive, basic skill
            dmg = dmg * b["frey_multi"]
        if num(b.get("archer_mult")):  # buff 4103's wrapper (magicarcher's bird): 1 + dmgcoef on a basic skill
            dmg = dmg * b["archer_mult"]
        if num(b.get("green_mult")):  # buff 3601's wrapper (greenmage): 1 + greenAtkDmgMulti on a basic skill
            dmg = dmg * b["green_mult"]
        dmg = buff_make_multi(dmg, v(b, "MakeHpLossMulti"), b["s"])
    for b in dfn_buffs:
        dmg = buff_on_multi(dmg, v(b, "TakeDmgMulti"))
        if wheel(b) is not None and wheel(b) > 1 and b.get("wheel_multi_off") is not True:  # buff 4005032's wrapper
            dmg = dmg * wheel(b)
        dmg = buff_on_multi(dmg, v(b, "TakeHpLossMulti"))
    dmg = up_rule(dmg, dtype, dfn, src, ctx, rand)
    if late:  # after MakeDamageIncrease (identity for dmg): the state a nested TakeDamage in it left
        dfn, src, ctx, src_buffs, dfn_buffs = (late["dfn"], late["src"], late["ctx"], late["src_buffs"],
                                               late["dfn_buffs"])
    for b in dfn_buffs:
        dmg = buff_on_division(dmg, v(b, "TakeDmgDivision"), b["s"])
        if wheel(b) is not None and wheel(b) < 1:
            dmg = dmg * wheel(b)
        cdv = b.get("specter_cdv")  # specter buffs: x (1 - customDamageValue) on hits of their damage type
        if b.get("specter_type") == dtype and isinstance(cdv, (int, float)) and not isinstance(cdv, bool):
            dmg = dmg * (1 - cdv)
        if num(b.get("camp_cut")):  # buff 40282000: x (1 - v) on hits from another camp's non-core unit
            dmg = dmg * (1 - b["camp_cut"])
        dmg = buff_on_division(dmg, v(b, "TakeHpLossDivision"), b["s"])
    for b in src_buffs:
        dmg = buff_division(dmg, v(b, "MakeDmgDivision"))
        if num(b.get("frey_division")):  # buff 4406's wrapper: caster's haste negative, basic skill
            dmg = dmg * b["frey_division"]
        dmg = buff_division(dmg, v(b, "MakeHpLossDivision"))
    if num(dfn.get("down_pre")) and dmg > 0:  # windspecter's CalDmgDownRule wrapper, before the default rule
        dmg = dmg * dfn["down_pre"]
    dmg = down_rule(dmg, dfn, src, ctx)
    dmg = defence(dmg, dtype, dfn, src)
    for b in dfn_buffs:
        if dmg <= 0:
            break
        dmg = buff_shield(dmg, dtype, b.get("shield") or 0, b.get("ShieldType"))[0]
    for b in dfn_buffs:  # OnFinalDamaged, until dmg <= 0; identity except buffs 905, 1904 and 4005037
        if dmg <= 0:
            break
        lock = b.get("lock_hp")
        if isinstance(lock, dict):  # buff 4005037: Wheel-mode hp lock on the owner (the defender)
            dmg = lock_hp(dmg, lock["mode"], lock["share"], dfn["hp"], dfn["attribs"]["HP"])
        uses = b.get("lion_uses")
        if isinstance(uses, (int, float)) and not isinstance(uses, bool) and uses > 0 and dmg >= dfn["hp"] - 1:
            dmg = 0
        if b.get("fireblade_stand") is True and dmg >= dfn["hp"] - 1:  # buff 1904: fireblade's stone stand
            dmg = 0
    if dmg <= 0:
        return 0, None
    for state in (late, post):  # the defender's state after SuccessMakeDamage (post) or the hook before it (late)
        if state and (state.get("alive") is False or state.get("invulnerable")):
            return 0, None
    return min(dfn["hp"], dmg), is_crit
