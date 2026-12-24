"""Stagger ("thump"): whether a hit is heavy enough to stagger the unit it lands on (SIM-1, "Status effects").

Source: decompiled `game_module1.lua` `Unit:CheckThump` (READ IN CODE, iOS 1.8.21, 142651-142727). The threshold
is the defender's current skill's ThumpCondition / 100 (0.16 when the skill has none or it is not positive), plus
0.035 per `thumpResistanceLevel`, through `ed.fixThumpCond` (identity without an influenceID). The decompiler shows
a jump over the `/ 100`; the measured engine divides (tools.check_stagger: dividing predicts every call, the raw
value misses 26 of 4,311). A stagger needs lost / HP above the threshold, the unit not in multi-damaged state, not
in its Birth or Fall state, not uncontrollable, and the resistance check to fail, which it always does in this
build (docs/sim/rules.md "Control resistance").
"""


class Unsupported(Exception):
    """The input takes a path this module does not port yet."""


def threshold(thump_condition, resistance_level, influence_id=0):
    """The lost/HP ratio a hit must exceed to stagger."""
    if influence_id and influence_id > 0:
        raise Unsupported("fixThumpCond with an influenceID")
    base = thump_condition / 100 if thump_condition and thump_condition / 100 > 0 else 0.16
    return base + 0.035 * (resistance_level or 0)


def staggers(lost, max_hp, thump_condition, resistance_level, multi_damaged=False, birth_or_fall=False,
             uncontrollable=False, influence_id=0):
    """Unit:CheckThump(lost, src) -> True when it calls Unit:Thump."""
    if multi_damaged:
        return False  # the unit runs MultiDamaged instead
    if not lost / max_hp > threshold(thump_condition, resistance_level, influence_id):
        return False
    return not (birth_or_fall or uncontrollable)
