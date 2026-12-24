"""Mana: what a hit gives the unit it lands on, and what a cast costs (SIM-1, "when skills fire").

Why: a unit casts its ultimate when its mana is full, and mana comes from hits and casts. Each function ports one Lua method, operand order
kept; tools.check_mana checks every call the hosted engine makes.

Sources: decompiled `game_module1.lua` (READ IN CODE, iOS 1.8.21): `Skill:VictimGainMp` (123994-124135),
`Skill:Start` (the CostMP step, 118833-118980); `ed.fixGainMp` (game_base, ending 53916 region).
"""


class Unsupported(Exception):
    """The input takes a path this module does not port yet."""


def victim_gain(lost, skill, caster, victim, ctx):
    """Skill:VictimGainMp(victim, lost) -> the mana the victim gains (before SetMp), or None for no gain.

    skill: {VictimMP}. caster: {camp, ATK, MpD, useSkillAttribs, modeLevelSuppressCoef}. victim: {camp, addMpCoef,
    victim_mp_coef (its GetVictimMPCoef()), MpP, AllMpRatio, VictimMpRatio, influenceID, alive (default True)}.
    A dead victim gets nothing (the engine checks IsAlive before SetMp). ctx: {nonrandom,
    ep_suppress (ed.getEpLevelSuppressCoefAToB(caster, victim, k, 0.01) when the caster has a suppress coefficient)}."""
    if caster["camp"] == victim["camp"] and ctx.get("nonrandom"):
        return None
    if not skill.get("VictimMP"):
        return None
    if caster.get("useSkillAttribs"):
        raise Unsupported("useSkillAttribs: the power attribute is not ported")
    v = max(0, min(4, lost / caster["ATK"])) * 32.5
    v = v * skill["VictimMP"]
    v = v * victim["addMpCoef"]
    v = v * victim["victim_mp_coef"]
    p = min(max((victim.get("MpP") or 0) / 100 - (caster.get("MpD") or 0) / 100, -0.9), 1.25)
    v = v * (1 + p + (victim.get("AllMpRatio") or 0) + (victim.get("VictimMpRatio") or 0))
    if caster.get("modeLevelSuppressCoef"):
        if "ep_suppress" not in ctx:
            raise Unsupported("level suppression needs the engine's helper")
        v = (1 + max(ctx["ep_suppress"], -0.8)) * v
    if v > 0:
        if (victim.get("influenceID") or 0) > 0:
            raise Unsupported("fixGainMp with an influenceID (decompiled branch unreliable)")
        if not victim.get("alive", True):
            return None
        return v
    return None


def cast_cost(mp, cost_mp):
    """Skill:Start: the value passed to SetMp, mp - CostMP."""
    return mp - cost_mp


def take_mp(value, attribs, support, group_id, uncontrollable=False, from_other=False):
    """Unit:TakeHeal(value, "mp", caster) on a live unit -> the value passed to SetMp as a delta, or None when the
    unit refuses it (game_module1 141533-141600). A gain is scaled by 1 + max(AllMpRatio, -1) and by the unit's
    GetSupportCoef(caster, "mp") (`support`), except in BattleGroups 511211-511215 where that coefficient is 1. A
    loss from another unit is refused while the unit is uncontrollable."""
    if value and value > 0:
        value = value * (1 + max(attribs.get("AllMpRatio") or 0, -1))
        if 511211 <= group_id <= 511215:
            support = 1
        value = value * support
    if value < 0 and from_other and uncontrollable:
        return None
    return value


def own_set_mp(kind, value):
    """The value a unit's own SetMp passes to the default SetMp, or None when it never calls it. `kind` is what the
    unit's SetMp is: "" (the default: value unchanged); "zero" (a single ed.override closure over the default that
    calls it with 0 whatever the value, whether the call is a cast cost, a hit's gain or a TakeHeal; decompiled
    Heroes/goblinarcherarrow 98-106, goblinmeleebar 136-144, goblinarcherbullet 133-141, goblinmagemage 168-176,
    goblinmeleeaxe 122-130, goblinmagesupport 212-220, flowermelee 471-479, hjwarriorelite 704-712 and hjhunterelite
    78-86); "none" (a BattleObjectUnit's class SetMp is an empty function, game_module1 148264-148267). The default
    SetMp (game_module1 135343-135375) then clamps to [0, MP], skips a rise under noAddMp and fires the unit mp event;
    0 is a no-op clamp, so the port stops at the value it receives (MEASURED by tools.check_mana)."""
    if kind == "zero":
        return 0
    if kind == "none":
        return None
    return value
