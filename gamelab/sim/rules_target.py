"""Target selection, first part: hex distance and the selector scores (SIM-1, "Target selection").

Why: `Skill:SelectTarget` ranks candidates with a scoring function from `ed.TargetSelectors`, named by the skill
row's TargetPriority; the highest score wins. Over every 50th check group `target` (score 0: keep the AI's target)
was used in 9,123 of 11,741 calls, then nearest 1,422, current_target 437, farthest 242, maxhp 217, weakest 132,
self 95 (MEASURED, 1 run). Each function ports one Lua function, operand order kept; tools.check_targets checks every
call the hosted engine makes.

Sources: decompiled scripts (READ IN CODE, iOS 1.8.21): `ed.BattleHexgonUtil` `ConvertCoordinateOddRToCube`
(game_base 46637-46672), `CalcDistByCoordinateCube` (46851-46868), `CalcDistByCoordinateOddR` (46810-46849);
`ed.TargetSelectors` (game_module1 114927-115185).
A unit is a dict: pos (x, y) odd-r, extra (list of (x, y): the other hexes a big unit covers), hp, attribs {HP}.
"""


def oddr_to_cube(x, y):
    """Odd-r offset to cube: (x - (y - (y & 1)) // 2, y, -cx - y). Integer coordinates."""
    cx = x - (y - (y & 1)) // 2
    return cx, y, -cx - y


def oddr_distance(x1, y1, x2, y2):
    """Hex distance between two odd-r cells: (|dx| + |dy| + |dz|) // 2 in cube coordinates."""
    a, b = oddr_to_cube(x1, y1), oddr_to_cube(x2, y2)
    return (abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])) // 2


def cube_distance(a, b):
    """BattleHexgonUtil.CalcDistByCoordinateCube: (|dx| + |dy| + |dz|) // 2."""
    return (abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])) // 2


def surrounded_score(cube, others):
    """The `surrounded` / `surrounded_by_ally` selectors (game_module1 ~115400-115560): for each unit in `others`
    (cube positions, in the engine's ForEachAliveUnit order: the opposing camp for `surrounded`, the candidate's own
    camp, itself included, for `surrounded_by_ally`) at distance d, add 0.1^k for every k from 1 to 10 with k >= d.
    The sum is built in that order, so the float result matches the engine's exactly."""
    score = 0
    for o in others:
        d = cube_distance(o, cube)
        for k in range(1, 11):
            if k >= d:
                score = score + 0.1 ** k
    return score


def _distances(unit, caster_pos):
    cells = [unit["pos"]] + list(unit.get("extra") or [])
    return [oddr_distance(c[0], c[1], caster_pos[0], caster_pos[1]) for c in cells]


BY_FIELD = {  # selectors that read one value of the candidate: (field, sign)
    "minhp": ("hp", -1), "maxmp": ("mp", 1), "minmp": ("mp", -1), "maxattrhp": ("HP", 1), "minattrhp": ("HP", -1),
    "maxdef": ("ARM", 1), "mindef": ("ARM", -1), "maxatk": ("ATK", 1), "minatk": ("ATK", -1),
    "maxdmg": ("dmg_done", 1), "mindmg": ("dmg_done", -1), "maxheal": ("heal_done", 1),
    "maxbeardmg": ("dmg_taken", 1), "minbeardmg": ("dmg_taken", -1),
}


def _field(unit, f):
    if f in ("HP", "ARM", "ATK"):
        return unit["attribs"][f]
    return unit[f]


def score(name, unit, caster_pos, is_ai_target=False, caster_camp=None, is_caster=False, rand=None):
    """ed.TargetSelectors[name](unit, skill) for the selectors ported here; higher is chosen first.

    unit may also hold: mp, gs, level, cube (its cube position), start (odd-r hex at battle start), dmg_done,
    heal_done and dmg_taken (its battledata GetDamage / GetHeal / GetBearDamage), and for the surrounded selectors
    `around`: the cube positions of the units it counts, in the engine's order. caster_camp is the camp number
    (player 1, enemy -1); rand draws ed.rand for `random`."""
    if name in ("target", "self"):
        return 0
    if name == "nearest":
        return max(-d for d in _distances(unit, caster_pos))
    if name == "farthest":
        return max(_distances(unit, caster_pos))
    if name == "current_target":
        return score("nearest", unit, caster_pos) + (1000 if is_ai_target else 0)
    if name == "maxhp":
        return unit["hp"]
    if name == "weakest":
        return -unit["hp"] / unit["attribs"]["HP"]
    if name == "strongest":
        return unit["hp"] / unit["attribs"]["HP"]
    if name in BY_FIELD:
        f, sign = BY_FIELD[name]
        v = _field(unit, f)
        return v if sign > 0 else -v
    if name in ("maxgs", "mings"):
        # Lua `gs or level or 0`: 0 is true in Lua, so a GS of 0 is kept; only a missing value falls through
        v = next((x for x in (unit.get("gs"), unit.get("level")) if x is not None), 0)
        return v if name == "maxgs" else -v
    if name == "selffirst":
        return 100 if is_caster else 1
    if name in ("front", "back"):
        c = unit["cube"]
        d = (c[1] - c[2]) if name == "front" else (c[2] - c[1])
        return d * caster_camp + 9999
    if name in ("front_start", "back_start"):
        _, y, z = oddr_to_cube(*unit["start"])
        v = (y - z + y * 0.01) if name == "front_start" else (z - y - y * 0.01)
        return v * caster_camp + 9999
    if name == "random":
        return rand()
    if name in ("surrounded", "surrounded_by_ally"):
        return surrounded_score(unit["cube"], unit["around"])
    raise KeyError(f"selector {name} is not ported")


PORTED = ("target", "self", "nearest", "farthest", "current_target", "maxhp", "weakest", "strongest", "selffirst",
          "front", "back", "front_start", "back_start", "maxgs", "mings", "random", "surrounded",
          "surrounded_by_ally") + tuple(BY_FIELD)
