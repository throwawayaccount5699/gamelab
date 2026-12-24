"""How a unit's AI picks its target, first part: comparing two candidates (SIM-1, "Target selection").

Why: `Skill:SelectTarget` keeps the AI's target in most calls (TargetPriority `target`: 9,123 of 11,741 over every
50th check group, MEASURED), so the AI's own choice drives most targeting. The AI searches candidates with paths
(`Ai:SearchNearestTargetWithSearchPath`, game_module1 107555-107729) and keeps the best by `Ai:_CompareTargetData`
(game_module1 ~107448-107480, READ IN CODE, iOS 1.8.21), ported here; tools.check_ai checks every call.
The path search each candidate's distance comes from is rules_path (ed.AStarPath:Search); the candidate loop around
it is search_nearest. shortcut: what follows the choice (a destructible block in the way as the target,
OptimizePath, TryRemoveStartPoint) and `Ai:SearchPath` itself (which search, the destructible fallback) are not
ported; their results are inputs.
"""


def better_target(best, cand):
    """Ai:_CompareTargetData(best, cand) -> True when cand replaces best. Data: {priorityLevel, distance (path hexes),
    sqrWorldDistance}. A higher priority wins; at equal priority the shorter path wins, then the shorter squared world
    distance; within 1e-5 the later candidate wins (the test is `cand - best < 1e-5`)."""
    if best is None:
        return True
    if cand["priorityLevel"] > best["priorityLevel"]:
        return True
    if cand["priorityLevel"] == best["priorityLevel"]:
        if cand["distance"] == best["distance"]:
            return cand["sqrWorldDistance"] - best["sqrWorldDistance"] < 1e-5
        return cand["distance"] - best["distance"] < 1e-5
    return False


def can_select(cand, owner_camp, neutral_camp, is_owner=False, taunter=None, pursue_is_cand=False):
    """Ai:CanSelectTarget(cand) -> (selectable, priorityLevel) (game_module1 107481-107555, READ IN CODE; the control
    flow is mangled in the decompile, so tools.check_ai checks it against every engine call).

    cand: {camp, untargetable, lowPriority, lowPriorityToE}. taunter: None when the owner is not taunted, "cand" when
    the candidate is the taunter, "other" otherwise. Not selectable: untargetable, neutral, the owner itself, or anyone
    but the taunter. Priority -1 for a candidate with lowPriority (unless it is an ally with lowPriorityToE) or an
    enemy without lowPriority that has lowPriorityToE; 1 for the unit the owner pursues; else 0."""
    if cand.get("untargetable") or cand["camp"] == neutral_camp or is_owner:
        return False, None
    if taunter == "other":
        return False, None
    same = cand["camp"] == owner_camp
    low, low_e = cand.get("lowPriority"), cand.get("lowPriorityToE")
    priority = 0
    if not (same and low_e):
        if low or (not same and low_e):
            priority = -1
    if pursue_is_cand:
        priority = 1
    return True, priority


DESTRUCTIBLE_PENALTY = 99999  # added to the path length when the path only exists through destructible blocks


def keep_decimal(x, n):
    """ed.edpKeepDecimal(x, n): floor(x * 10^n) / 10^n, n floored and at least 0 (game_base 58350-58383)."""
    import math
    p = 10.0 ** max(0, math.floor(n))
    return math.floor(x * p) / p


def search_nearest(owner_pos, candidates):
    """Ai:SearchNearestTargetWithSearchPath's choice (game_module1 107555-107729, READ IN CODE) -> (index of the
    chosen candidate or None, the target data built for each candidate that has a path, in order).

    candidates, in ForEachAliveUnit(foecamp) order: {ok, priority (CanSelectTarget), path_len (None when
    Ai:SearchPath found none), destructible (the path only exists through destructible blocks), step (world (x, y)
    of the path's second cell, None for a one-cell path), pos (the candidate's world position)}.
    A candidate is searched only if selectable and its priority is at least the floor, which starts at -233 and
    becomes the priority of the latest candidate that had a path (not of the best one). distance = path length
    (+ 99999 through destructible blocks); sqrWorldDistance = keep_decimal((x - ox)^2 + (y - oy)^2, 2) to the path's
    second cell, or to the candidate when the path has one cell. Kept by better_target."""
    floor_, best, best_i, built = -233, None, None, []
    for i, c in enumerate(candidates):
        if not c["ok"] or not floor_ <= c["priority"]:
            continue
        if c["path_len"] is None:
            continue
        x, y = c["step"] if c["step"] is not None else c["pos"]
        data = {"priorityLevel": c["priority"],
                "distance": c["path_len"] + (DESTRUCTIBLE_PENALTY if c["destructible"] else 0),
                "sqrWorldDistance": keep_decimal((x - owner_pos[0]) ** 2 + (y - owner_pos[1]) ** 2, 2)}
        floor_ = c["priority"]
        built.append(data)
        if better_target(best, data):
            best, best_i = data, i
    return best_i, built


def target_after_search(unit, destructible, blocker, can_cast_from_before):
    """The target SearchNearestTargetWithSearchPath sets after choosing `unit` (game_module1 107683-107703, READ IN
    CODE). When its path exists only through destructible blocks (`destructible`), `blocker` is the unit on the first
    destructible cell of the path (`_GetDestructibleTargetInPath`, 107731-107777: FindUnitByHexgonPosition on that
    cell; None when no cell is destructible), and `can_cast_from_before` says whether the basic skill can reach `unit`
    from the cell before it (`_CanCastTargetAtHexPosition`). The blocker becomes the target unless there is none or
    the unit can be reached from there."""
    if not destructible or blocker is None or can_cast_from_before:
        return unit
    return blocker


def try_remove_start_point(path, first_pos, second_pos, owner_pos, owner_hex, close_to_center):
    """Ai:TryRemoveStartPoint(path) (game_module1 107850-107916) -> the walk path. With more than one cell, the first
    is dropped when the owner is within 0.75 world units of it (squared distance < 0.5625), or when the owner already
    lies between the first and second cells: (first - owner) . (second - owner) <= 0 (first_pos, second_pos: their
    world positions). The decompile computes both offsets but shows only the distance test; the dot-product test is
    MEASURED (tools.check_ai: it fits every call, the distance test alone misses 114 of 936 at --every 200). Whether
    a dot product of exactly 0 counts is ASSUMED: `<` gives the same result on every call (8,123 have exactly 0). With one cell, it is dropped when it is the owner's own
    hex cell and the owner stands close to its centre (`edhPosCloseToHexCenter`). The decompile shows only the x
    compared; y is compared too (MEASURED: same x, other y, close: kept in 7 of 7 calls at --every 200)."""
    path = list(path)
    if len(path) > 1:
        fx, fy = first_pos[0] - owner_pos[0], first_pos[1] - owner_pos[1]
        sx, sy = second_pos[0] - owner_pos[0], second_pos[1] - owner_pos[1]
        if fx ** 2 + fy ** 2 < 0.5625 or fx * sx + fy * sy <= 0:
            path.pop(0)
    elif len(path) == 1 and tuple(path[0]) == tuple(owner_hex) and close_to_center:
        path.pop(0)
    return path
