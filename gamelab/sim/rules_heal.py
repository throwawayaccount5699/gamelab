"""Healing: what `Unit:TakeHeal(v, "hp", caster)` does to a unit's HP (SIM-1, "Status effects").

Why: heals decide whether units survive, and they run through one function with buff hooks, like damage. Ported
here on the default path (operand order kept); tools.check_heal checks every call the hosted engine makes.

Source: decompiled `game_module1.lua` (READ IN CODE, iOS 1.8.21): `Unit:TakeHeal` 141533-141888; the default buff
heal hooks `MakeHealMulti`, `MakeHealDivision`, `OnHealMulti`, `OnHealDivision` return their input (111760-111778).
"""


def take_heal_hp(value, hp, support, unheal=False, caster_only_cures_self=False, self_heal=False, cant_die=False):
    """-> the value passed to SetHp, or None when the heal is refused. value is the heal before scaling; support is
    the unit's GetSupportCoef(caster) (kind nil: the heal formula). The default heal hooks leave it unchanged. The
    unit refuses it while `unheal`, or when the caster has `onlycureself` and heals another unit. SetHp gets
    hp + the full heal: the cap at max HP is SetHp's own (the capped amount only goes to the heal statistics).
    shortcut: the default path only; a caller must not pass commander casters or units and buffs that override a
    heal hook (tools.check_heal skips and counts them).
    cant_die: the unit's own SetHp is Heroes/sk.lua's wrapper (811-826) with its `ult_cantdie` and `resurrection`
    == 1 set: a negative value reaches the default SetHp as 1. wheel_1852's SetHp wrapper (103-128) only has side
    effects, so it needs no argument."""
    value = value * support
    if unheal or (caster_only_cures_self and not self_heal):
        return None
    hp_new = hp + value
    return 1 if cant_die and hp_new < 0 else hp_new
