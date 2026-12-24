"""Lifesteal: the heal an attacker gets after a hit (SIM-1, "Status effects").

Source: decompiled `game_module1.lua` `Skill:TakeEffectOn` (READ IN CODE, iOS 1.8.21, ~124713-124733): after the hit,
if the target lost HP, the caster heals `lost * (LFS / 100) * skill:GetSkillLfsRatio()` through
`caster:TakeHeal(h, "hp", caster)`, only when that is above 1. tools.check_lifesteal checks every hit.
"""


def lifesteal(lost, lfs, lfs_ratio):
    """-> the heal the caster gets, or None (no heal when lost <= 0 or the amount is not above 1). LFS missing reads
    as 0. The heal then goes through TakeHeal (rules_heal), so it is scaled by the caster's heal coefficient."""
    if not lost or lost <= 0:
        return None
    h = lost * ((lfs or 0) / 100) * lfs_ratio
    return h if h > 1 else None
