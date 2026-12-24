"""Time in a battle: the fixed tick and how skill cooldowns drain (SIM-1, "Skills / cooldowns").

Why: the battle is real time in fixed steps, not turns. A calculator or the optimizer needs to know how fast each
unit's skills come back. Each function ports one Lua method, operand order kept, and tools.check_cooldowns checks
every call the hosted engine makes against it.

Sources: the other group's spec (IMPORTED, analysis/combat_formulas.md section 11), re-read against the decompiled
`game_module1.lua` (READ IN CODE, iOS 1.8.21): `BattleEngine.tick_interval = 0.125` (game_module1 76574) and
`Unit:UpdateSkill` (game_module1 156741-156852).
"""
TICK = 0.125  # seconds per BattleEngine:Tick; Unit:Update(dt) gets this dt


def haste(dt, attribs):
    """Unit:UpdateSkill's drain for one tick: dt * ((HAST + 100) / 100), HAST missing reads as 0."""
    return dt * (((attribs.get("HAST") or 0) + 100) / 100)


def cooldown_drain(dt, attribs, last_skill_basic):
    """-> (global cooldown drain, drain passed to a basic skill's Update, drain passed to any other skill's Update).

    The basic attack drains faster by (ATKHAST + 100) / 100; the unit's global cooldown drains at the basic rate when
    its last skill was the basic one, else at the plain rate."""
    h = haste(dt, attribs)
    atk = ((attribs.get("ATKHAST") or 0) + 100) / 100
    return (h * atk if last_skill_basic else h), h * atk, h


def init_cd(info):
    """Skill:Reset: a skill starts the battle with InitCD seconds to wait (0 if the row has none)."""
    return info.get("InitCD") or 0


def cast_cd(cd, is_player, is_basic, ticks, influence=None):
    """Skill:Start sets the cooldown to `ed.fixEnemyCd(info.CD, skill, caster.influenceID)` (game_base 53860-53916):
    the row's CD, except for a non-player caster with an influenceID on a non-basic skill once the battle has run
    `influence[30]` seconds (ticks >= that * 8), when it is CD * (1 + influence[31]). influence: {30: v, 31: v} from
    RedInfluenceParam, or None when the caster has no influenceID."""
    if not influence or is_player or is_basic:
        return cd
    if ticks < (influence.get(30) or 0) * 8:
        return cd
    return cd * (1 + (influence.get(31) or 0))


def finish_cd(cd, pve_manual_skill):
    """Skill:Finish: in PvE battle logic the unit's manual skill (its ultimate) waits at least 5 s after it ends."""
    return max(cd, 5) if pve_manual_skill else cd
