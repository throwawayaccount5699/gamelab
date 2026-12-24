"""Check gamelab.sim.rules_ai against the game's own engine: every Ai:_CompareTargetData call.

Why: count over everything (AGENTS.md section 5). RECORDER wraps the default `ed.Ai._CompareTargetData` and records
both candidates' priorityLevel, distance and sqrWorldDistance and the engine's answer; each call is replayed through
rules_ai.better_target. It also wraps `Ai:CanSelectTarget` (rules_ai.can_select) and the candidate loop
`Ai:SearchNearestTargetWithSearchPath`: per call, each candidate's CanSelectTarget answer and what `Ai:SearchPath`
returned for it (path length, destructible flag, the world position of the path's second cell) are the inputs to
rules_ai.search_nearest, which must build the same data the engine compared and choose the same candidate.

    .venv/bin/python -m tools.check_ai [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_ai
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
AI_CALLS = {}
local A = ed.Ai
local f = A._CompareTargetData
local function d(t) return t and {priorityLevel = t.priorityLevel, distance = t.distance, sqrWorldDistance = t.sqrWorldDistance} or false end
CAN_CALLS = {}
local cs = A.CanSelectTarget
A.CanSelectTarget = function(self, cand, ...)
  local o = self.owner
  local fx = cand.buff_effects or {}
  local taunt = o:GetBuffEffectRelatedUnit('taunted')
  local fr = {camp = cand.camp, owner_camp = o.camp, neutral = ed.BattleCamp.neutral, is_owner = (cand == o) and true or false,
    untargetable = fx.untargetable and true or false, lowPriority = fx.lowPriority and true or false,
    lowPriorityToE = fx.lowPriorityToE and true or false,
    taunter = (taunt == nil and 'none') or (taunt == cand and 'cand') or 'other',
    pursue = (o:GetBuffEffectRelatedUnit('pursue') == cand) and true or false}
  local ok, pr = cs(self, cand, ...)
  fr.ok, fr.pr = ok and true or false, pr or false
  if #CAN_CALLS < 300000 then CAN_CALLS[#CAN_CALLS + 1] = fr end
  return ok, pr
end
A._CompareTargetData = function(self, best, cand, ...)
  local out = f(self, best, cand, ...)
  if #AI_CALLS < 300000 then AI_CALLS[#AI_CALLS + 1] = {best = d(best), cand = d(cand), out = out and true or false} end
  return out
end
-- The candidate loop: per call, each CanSelectTarget answer, what SearchPath returned for it, and the data the
-- engine compared, in order.
SEARCH_CALLS = {}
local SF = nil
local cs2, sp, cmp2, snt = A.CanSelectTarget, A.SearchPath, A._CompareTargetData, A.SearchNearestTargetWithSearchPath
A.CanSelectTarget = function(self, cand, ...)
  local ok, pr = cs2(self, cand, ...)
  if SF then SF.cands[#SF.cands + 1] = {ok = ok and true or false, priority = pr or false, searched = false,
    pos = {cand.position[1], cand.position[2]}} end
  return ok, pr
end
A.SearchPath = function(self, ...)
  local path, destructible = sp(self, ...)
  if SF and #SF.cands > 0 then
    local c = SF.cands[#SF.cands]
    c.searched = true
    c.path_len = path and #path or false
    c.destructible = destructible and true or false
    if path and path[2] then
      local x, y = ed.BattleMapMgr:OddRToBattlePosition(path[2][1], path[2][2])
      c.step = {x, y}
    else
      c.step = false
    end
  end
  return path, destructible
end
A._CompareTargetData = function(self, best, cand, ...)
  local out = cmp2(self, best, cand, ...)
  if SF then
    SF.compared[#SF.compared + 1] = {data = d(cand), out = out and true or false}
    if out then SF.best_unit, SF.best_destructible = tostring(cand.unit), cand.ignoreDestructibleBlock and true or false end
  end
  return out
end
-- What follows the choice: the blocker on the path, whether the unit can be hit from the cell before it, and the
-- walk path before and after TryRemoveStartPoint.
local gdt, ccth, trsp = A._GetDestructibleTargetInPath, A._CanCastTargetAtHexPosition, A.TryRemoveStartPoint
A._GetDestructibleTargetInPath = function(self, ...)
  local u, x, y = gdt(self, ...)
  if SF then SF.blocker = u and tostring(u) or false end
  return u, x, y
end
A._CanCastTargetAtHexPosition = function(self, ...)
  local r = ccth(self, ...)
  if SF then SF.can_cast = r and true or false end
  return r
end
A.TryRemoveStartPoint = function(self, path, ...)
  if SF and path then
    local o = self.owner
    local before = {}
    for i = 1, #path do before[i] = {path[i][1], path[i][2]} end
    SF.walk_in, SF.owner_hex_x = before, o.hexgonPosition and o.hexgonPosition.x or false
    SF.owner_hex_y = o.hexgonPosition and o.hexgonPosition.y or false
    SF.close = ed.edhPosCloseToHexCenter(o.position) and true or false
    if #path > 0 then local x, y = ed.BattleMapMgr:OddRToBattlePosition(path[1][1], path[1][2]); SF.first_pos = {x, y} end
    if #path > 1 then local x, y = ed.BattleMapMgr:OddRToBattlePosition(path[2][1], path[2][2]); SF.second_pos = {x, y} end
    SF.owner_now = {o.position[1], o.position[2]}
  end
  local out = trsp(self, path, ...)
  if SF and out then
    local after = {}
    for i = 1, #out do after[i] = {out[i][1], out[i][2]} end
    SF.walk_out = after
  end
  return out
end
A.SearchNearestTargetWithSearchPath = function(self, ...)
  local fr = {owner = {self.owner.position[1], self.owner.position[2]}, cands = {}, compared = {},
    own = (getmetatable(self) and self.SearchNearestTargetWithSearchPath ~= A.SearchNearestTargetWithSearchPath) and true or false}
  local outer = SF
  SF = fr
  local r = snt(self, ...)
  fr.target = self.target and tostring(self.target) or false
  SF = outer
  if not outer and #SEARCH_CALLS < 200000 then SEARCH_CALLS[#SEARCH_CALLS + 1] = fr end
  return r
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay_can(c):
    taunter = None if c["taunter"] == "none" else c["taunter"]
    ok, pr = rules_ai.can_select({"camp": c["camp"], "untargetable": c["untargetable"], "lowPriority": c["lowPriority"],
                                  "lowPriorityToE": c["lowPriorityToE"]}, c["owner_camp"], c["neutral"],
                                 c["is_owner"], taunter, c["pursue"])
    want_pr = c["pr"] if c["ok"] else None
    return "match" if (ok, pr) == (c["ok"], want_pr) else f"differ: {(ok, pr)}, engine {(c['ok'], c['pr'])} ({c})"


def replay(c):
    got = rules_ai.better_target(c["best"] or None, c["cand"])
    return "match" if got == c["out"] else f"differ: {got!r}, engine {c['out']!r} ({c['best']} vs {c['cand']})"


def replay_search(c):
    """One SearchNearestTargetWithSearchPath call: the data built for each candidate and the choice."""
    cands = []
    for x in seq(c["cands"]):
        searched = x["searched"]
        cands.append({"ok": x["ok"], "priority": x["priority"] if x["priority"] is not False else None,
                      "path_len": (x.get("path_len") or None) if searched else "not searched",
                      "destructible": x.get("destructible", False),
                      "step": tuple(x["step"]) if searched and x.get("step") else None, "pos": tuple(x["pos"])})
    try:
        i, built = rules_ai.search_nearest(tuple(c["owner"]), cands)
    except TypeError:
        return "differ: the port searches a candidate the engine skipped"
    compared = seq(c["compared"])
    want = [x["data"] for x in compared]
    if built != want:
        return f"differ: built {built}, engine compared {want}"
    wins = [k for k, x in enumerate(compared) if x["out"]]
    searched_with_path = [k for k, x in enumerate(cands) if x["path_len"] not in (None, "not searched") and x["ok"]]
    want_i = None
    if wins:
        n = wins[-1]  # the n-th compared candidate is the last that won
        order = [k for k in searched_with_path]
        want_i = order[n] if n < len(order) else -1
    return "match" if i == want_i else f"differ: chose {i}, engine {want_i}"


def replay_after(c):
    """What follows the choice in one call: the target set, and the walk path after TryRemoveStartPoint."""
    if not c.get("best_unit"):
        return None
    want = c["target"]
    got = rules_ai.target_after_search(c["best_unit"], c.get("best_destructible", False),
                                       c.get("blocker") or None, c.get("can_cast", False))
    if got != want:
        return f"differ: target {'the blocker' if got == c.get('blocker') else 'the unit'}, engine the other"
    if "walk_in" in c:
        path = [tuple(p) for p in seq(c["walk_in"])]
        first = tuple(c["first_pos"]) if c.get("first_pos") else None
        second = tuple(c["second_pos"]) if c.get("second_pos") else None
        after = rules_ai.try_remove_start_point(path, first, second, tuple(c["owner_now"]), (c["owner_hex_x"], c["owner_hex_y"]),
                                                c["close"])
        if after != [tuple(p) for p in seq(c.get("walk_out"))]:
            return f"differ: walk path {after}, engine {c.get('walk_out')}"
    return "match"


def seq(v):
    return list(v) if isinstance(v, list) else []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed, kinds, can, srch, after = Counter(), {}, 0, 0, Counter(), Counter(), Counter(), Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().AI_CALLS = lua.table()
                lua.globals().CAN_CALLS = lua.table()
                lua.globals().SEARCH_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().CAN_CALLS):
                    k = replay_can(c)
                    can[k.split(":")[0]] += 1
                    can[f"priority {c['pr']}"] += bool(c["ok"])
                    if k != "match":
                        first.setdefault(k[:220], (g, seed))
                for c in host.to_py(lua.globals().SEARCH_CALLS):
                    k = replay_search(c)
                    srch[k.split(":")[0]] += 1
                    srch["chose a target"] += any(x["out"] for x in seq(c["compared"]))
                    srch["destructible path"] += any(x.get("destructible") and x.get("path_len") for x in seq(c["cands"]))
                    if k != "match":
                        first.setdefault(k[:220], (g, seed))
                    k2 = replay_after(c)
                    if k2 is not None:
                        after[k2.split(":")[0]] += 1
                        after["blocker became the target"] += bool(c.get("blocker")) and c["target"] == c["blocker"]
                        after["start point removed"] += len(seq(c.get("walk_out"))) < len(seq(c.get("walk_in")))
                        if c.get("second_pos"):
                            o, f, s2 = c["owner_now"], c["first_pos"], c["second_pos"]
                            after["dot exactly 0"] += (f[0] - o[0]) * (s2[0] - o[0]) + (f[1] - o[1]) * (s2[1] - o[1]) == 0
                        if k2 != "match":
                            first.setdefault(k2[:220], (g, seed))
                for c in host.to_py(lua.globals().AI_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    if c["best"]:
                        b, x = c["best"], c["cand"]
                        kinds["priority" if b["priorityLevel"] != x["priorityLevel"] else
                              "distance" if b["distance"] != x["distance"] else "world"] += 1
                    else:
                        kinds["first"] += 1
                    if k != "match":
                        first.setdefault(k[:200], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"_CompareTargetData: matched {count['match']} of {total} ({count['differ']} differ); decided by priority "
          f"{kinds['priority']}, path distance {kinds['distance']}, world distance {kinds['world']}, no best yet "
          f"{kinds['first']}")
    m = can["match"] + can["differ"]
    print(f"CanSelectTarget: matched {can['match']} of {m} ({can['differ']} differ); selectable with priority "
          f"-1 {can['priority -1']}, 0 {can['priority 0']}, 1 {can['priority 1']}")
    m = srch["match"] + srch["differ"]
    print(f"SearchNearestTargetWithSearchPath: matched {srch['match']} of {m} ({srch['differ']} differ); "
          f"{srch['chose a target']} chose a target, {srch['destructible path']} with a path only through destructible blocks")
    print(f"after the choice: matched {after['match']} of {after['match'] + after['differ']} ({after['differ']} differ); "
          f"blocker became the target {after['blocker became the target']}, start point removed "
          f"{after['start point removed']} (dot product exactly 0: {after['dot exactly 0']})")
    for k, where in list(first.items())[:8]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] or can["differ"] or srch["differ"] or after["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
