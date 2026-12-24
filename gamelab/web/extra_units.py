"""Labels for the units a hero brings along, and the twins' halves of one portrait (WEB-12, point 2).

Why: the game gives some heroes a second unit (`Unit.SubordinateID`, the cache's `heroes.subs`), and the mode pages must say
which unit is which. A rule names every such unit from the cache; a small table holds the labels that cannot be read from the
game's text. Evidence for the table:
- MEASURED (the site cache): the names table gives units 84 and 5016 the same name ("Elijah & Lailah", codenames
  `twinsbro` and `twinssis`) and the art map gives both the same file (`spui_herohead_84.png`, 180 by 248 px: a blue-haired
  twin on the left, a pink-haired one on the right, looked at in the picture). 84, the hero you
  place, is Elijah (blue hair); 5016 is Lailah (pink hair). So each token is drawn from its own half of that one portrait.
- MEASURED (same cache): units 5021 and 5027 (Zanie's turrets) have the same codename (`dwarfshooterturrettall`), the same
  portrait and no English name; the game does not tell them apart. They are "Turret 1" and "Turret 2" in the order the
  hero's `subs` list gives them (ASSUMED to be the order of their squares in a saved lineup).
- MEASURED: unit 5013 has codename `scorpionillusion` and the portrait of its hero, Phraesto (76): "<hero>'s illusion".
- Any other extra unit: "<hero>'s second unit".
"""

TWINS = {84: {"name": "Elijah", "half": "l", "ring": "blue"}, 5016: {"name": "Lailah", "half": "r", "ring": "pink"}}
TURRETS = {5021: "Turret 1", 5027: "Turret 2"}
ILLUSIONS = (5013,)
UNKNOWN = "name not known yet"


def fixed_name(tid):
    """The name of a unit whose label does not depend on a hero (a turret; Phraesto's illusion), else None. The stage page uses it
    where the cache has no English name, so such a unit is not drawn as "an unnamed unit" (WEB-12)."""
    if tid in TURRETS:
        return TURRETS[tid]
    return "Phraesto's illusion" if tid in ILLUSIONS else None


def describe(tid, hero_name=None, is_extra=False):
    """{"name", "half" (l, r or None), "ring" (blue, pink or None)} for a unit of a team; "name" is None when the unit has no
    rule here (a hero, which the cache names, or a unit with no hero to belong to)."""
    if tid in TWINS:
        return dict(TWINS[tid])
    if tid in TURRETS:
        return {"name": TURRETS[tid], "half": None, "ring": None}
    if is_extra:
        who = hero_name or "a hero"
        return {"name": f"{who}'s illusion" if tid in ILLUSIONS else f"{who}'s second unit", "half": None, "ring": None}
    return {"name": None, "half": None, "ring": None}
