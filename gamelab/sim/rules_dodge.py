"""Dodge: whether a basic attack misses (SIM-1). It draws from the battle RNG, so a port must draw exactly as the
engine does.

Source: decompiled `game_module1.lua` (READ IN CODE, iOS 1.8.21): `Skill:CheckDodge` (~123958-123992) and
`Unit:CheckDodge` (141903-141938). tools.check_dodge checks every call, draws included.
"""


class Unsupported(Exception):
    """The input takes a path this module does not port yet."""


def unit_dodges(dodg, hit, rand, no_dodge=False, influence_id=0):
    """Unit:CheckDodge(skill): no dodge (and no draw) for a NoDodge skill; else p = max(0, DODG - HIT) / 100, one
    draw r, p through ed.fixProbability (identity without an influenceID), dodged when r < p."""
    if no_dodge:
        return False
    p = max(0, dodg - hit) / 100
    r = rand()
    if influence_id and influence_id > 0:
        raise Unsupported("fixProbability with an influenceID")
    return r < p


def skill_dodged(plus_ratio, plus_attr, basic, caster_blind, target_dodges):
    """Skill:CheckDodge(target): False for a skill with PlusRatio <= 0 or no PlusAttr, or a non-basic skill; True when
    the caster is blinded; else target_dodges() (Unit:CheckDodge)."""
    if plus_ratio <= 0 or not plus_attr:
        return False
    if not basic:
        return False
    if caster_blind:
        return True
    return target_dodges()
