"""Shield creation: how much a shield buff gains when it is granted or topped up (SIM-1, "Status effects").

Source: decompiled `game_module1.lua` `Buff:ChangeShieldValue(v, cap)` (READ IN CODE, iOS 1.8.21, 112349-112475).
How shields absorb damage is rules_hit.buff_shield. tools.check_shield_gain checks every call.
"""


def change_shield(v, cap, shield, shield_max, support, only_shield, only_add_shield, unshield=False, has_type=True):
    """-> (shield, shield_max, added) after Buff:ChangeShieldValue, or None when nothing changes.

    No change for v nil (Lua's `if v then` accepts 0, so a change of 0 still runs the floor below), a buff with no
    ShieldType, or an owner with `unshield`. If shield + v <= 1, v becomes
    1 - shield, before scaling. Then v * support (the owner's GetSupportCoef(caster, "shield")) * clamp((100 +
    owner ONLYSHIELD)/100, 0, 10) * clamp((100 + caster ONLYADDSHIELD)/100, 0, 10). With cap, v is cut to
    max(shield_max - shield, 0) when it would pass shield_max and only shield grows; without, both grow by v.
    shortcut: a commander caster (MakeShieldDivisionByCommander) is not ported; tools.check_shield_gain skips it."""
    if v is None or v is False or not has_type or unshield:
        return None
    if shield + v <= 1:
        v = -shield + 1
    k1 = min(max(((only_shield or 0) + 100) / 100, 0), 10)
    k2 = min(max(((only_add_shield or 0) + 100) / 100, 0), 10)
    v = v * support
    v = v * k1
    v = v * k2
    if cap:
        if shield + v > shield_max:
            v = max(shield_max - shield, 0)
        return shield + v, shield_max, v
    return shield + v, shield_max + v, v
