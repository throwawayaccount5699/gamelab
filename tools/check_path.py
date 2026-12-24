"""Check gamelab.sim.rules_path against the game's own engine: every ed.AStarPath:Search call, path and cache writes.

Why: the AI's target choice and every move follow this path (rules_ai, rules_path), so a port that picks another of
two equally short paths moves units differently. RECORDER wraps the default `ed.AStarPath.Search` and records the
searcher's fields (extraHexgonPosOffsets, _extraHexgonPosRadius, _basicAtkExtraRadius), the arguments, the path it
returns and the paths it hands to BattleMapMgr:SetCachePath. While a search runs it also records every answer the
map gives (IsWalkable, IsOnlyDestructibleBlock, IsSkillBlockBetweenPositions, GetBattleAreaNeighbour, GetCachePath).
Each call is replayed through rules_path with those answers as the map; a question the engine never asked counts
as a difference.

SIM-8: rules_path ports the Lua original, and the host's default is now the device's open-list order, so this tool loads
with the native path off and compares rules_path with the Lua original.

    .venv/bin/python -m tools.check_path [--every 20] [--seeds 2]

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
from collections import Counter

from gamelab.sim import host, rules_path
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
PATH_CALLS = {}
local P, M = ed.AStarPath, ed.BattleMapMgr
local FR = nil
local function k(...) local t = {...} for i = 1, #t do t[i] = string.format('%d', t[i]) end return table.concat(t, ',') end
local function pairs_of(list)
  if not list then return false end
  local out = {}
  for i = 1, #list do out[i] = {list[i][1], list[i][2]} end
  return out
end
local function wrap(name, tag, n, conv)
  local f = M[name]
  M[name] = function(self, ...)
    local r = f(self, ...)
    if FR then FR.q[tag .. k(select(1, ...), select(2, ...), n > 2 and select(3, ...) or nil,
      n > 3 and select(4, ...) or nil)] = conv(r) end
    return r
  end
end
local function bool(r) return r and true or false end
wrap('IsWalkable', 'W:', 2, bool)
wrap('IsOnlyDestructibleBlock', 'D:', 2, bool)
wrap('IsSkillBlockBetweenPositions', 'B:', 4, bool)
wrap('GetBattleAreaNeighbour', 'N:', 2, pairs_of)
local get, set = M.GetCachePath, M.SetCachePath
M.GetCachePath = function(self, key, ...)
  local r = get(self, key, ...)
  if FR then FR.q['C:' .. k(key)] = pairs_of(r) end
  return r
end
M.SetCachePath = function(self, key, path, ...)
  if FR then FR.writes[#FR.writes + 1] = {key, pairs_of(path)} end
  return set(self, key, path, ...)
end
-- Ai:SearchPath, the AI's wrapper: which searches it makes and what it returns.
AISP_CALLS = {}
local AF = nil
local AI = ed.Ai
local aisp = AI.SearchPath
AI.SearchPath = function(self, from, to, radius, ...)
  local sx, sy = M:BattlePositionToOddR(from[1], from[2])
  local tx, ty = M:BattlePositionToOddR(to[1], to[2])
  local fr = {start = {sx, sy}, target = {tx, ty}, radius = radius, valid = M:IsBattleAreaValid(sx, sy) and true or false,
    searches = {}, own = (self.SearchPath ~= AI.SearchPath) and true or false}
  local outer = AF
  AF = fr
  local path, flag, extra = aisp(self, from, to, radius, ...)
  AF = outer
  fr.out = pairs_of(path)
  fr.flag = flag == nil and 'nil' or (flag and true or false)
  if not outer and #AISP_CALLS < 200000 then AISP_CALLS[#AISP_CALLS + 1] = fr end
  return path, flag, extra
end
local cb = P.ComeBackBattleArea
P.ComeBackBattleArea = function(self, x, y, ...)
  local r = cb(self, x, y, ...)
  if AF then AF.come_back = {x, y, pairs_of(r)} end
  return r
end
local search = P.Search
P.Search = function(self, sx, sy, tx, ty, radius, flag, ...)
  local offs = {}
  for i, o in ipairs(self.extraHexgonPosOffsets or {}) do offs[i] = {o.x, o.y} end
  local fr = {args = {sx, sy, tx, ty, radius}, flag = flag and true or false, offs = offs,
    extra = self._extraHexgonPosRadius or 0, basic_extra = self._basicAtkExtraRadius or 0, q = {}, writes = {},
    own = (self.Search ~= P.Search) and true or false, nested = FR ~= nil}
  local outer = FR
  FR = fr
  local out = search(self, sx, sy, tx, ty, radius, flag, ...)
  FR = outer
  fr.out = pairs_of(out)
  if AF then AF.searches[#AF.searches + 1] = {args = {sx, sy, tx, ty, radius}, flag = flag and true or false, out = fr.out} end
  if #PATH_CALLS < 200000 then PATH_CALLS[#PATH_CALLS + 1] = fr end
  return out
end
"""


class Asked(Exception):
    pass


class Recorded(rules_path.MapQueries):
    def __init__(self, q):
        self.q = q

    def _get(self, key):
        if key not in self.q:
            raise Asked(key)
        return self.q[key]

    def walkable(self, x, y):
        return self._get(f"W:{x},{y}")

    def only_destructible(self, x, y):
        return self._get(f"D:{x},{y}")

    def skill_block(self, x1, y1, x2, y2):
        return self._get(f"B:{x1},{y1},{x2},{y2}")

    def neighbours(self, x, y):
        r = self._get(f"N:{x},{y}")
        return [tuple(p) for p in seq(r)] if r is not False else None

    def cached(self, key):
        r = self._get(f"C:{key}")
        return [tuple(p) for p in seq(r)] if r is not False else None


def seq(v):
    """A recorded Lua list: host.to_py gives [] or {} for an empty table."""
    return list(v) if isinstance(v, list) else []


def path_of(v):
    return None if v is False else [tuple(p) for p in seq(v)]


def replay(c):
    if c["own"]:
        return "skipped: the searcher overrides Search"
    if c["nested"]:
        return "skipped: nested search"
    sx, sy, tx, ty, radius = c["args"]
    q = c["q"] if isinstance(c["q"], dict) else {}
    try:
        got, writes = rules_path.search(sx, sy, tx, ty, radius, c["flag"], [tuple(o) for o in seq(c["offs"])],
                                        c["extra"], c["basic_extra"], Recorded(q))
    except Asked as e:
        return f"differ: the port asks {e} which the engine did not"
    want = path_of(c["out"])
    if got != want:
        return f"differ: path {got}, engine {want}"
    want_w = [(w[0], path_of(w[1]) or []) for w in seq(c["writes"])]
    if writes != want_w:
        return f"differ: cache writes {writes}, engine {want_w}"
    return "match"


def replay_ai(c):
    """One Ai:SearchPath call: the same searches in the same order, and the same answer."""
    if c["own"]:
        return "skipped: the AI overrides SearchPath"
    made = seq(c["searches"])
    calls = iter(made)

    def search(start, target, radius, flag):
        try:
            s = next(calls)
        except StopIteration:
            raise Asked("a search the engine did not make") from None
        if (list(s["args"]), s["flag"]) != ([*start, *target, radius], flag):
            raise Asked(f"search {start}->{target} r{radius} flag {flag}; engine {s['args']} flag {s['flag']}")
        return path_of(s["out"])

    def come_back(start):
        cb = c.get("come_back")
        if not cb or list(cb[:2]) != list(start):
            raise Asked(f"ComeBackBattleArea{start}, which the engine did not call")
        return path_of(cb[2])

    try:
        path, flag = rules_path.ai_search_path(tuple(c["start"]), tuple(c["target"]), c["radius"], c["valid"], search,
                                               come_back)
    except Asked as e:
        return f"differ: {e}"
    if next(calls, None) is not None:
        return "differ: the engine made more searches"
    want_flag = None if c["flag"] == "nil" else c["flag"]
    if (path, flag) != (path_of(c["out"]), want_flag):
        return f"differ: {(path, flag)}, engine {(path_of(c['out']), want_flag)}"
    return "match"


def runtime():
    lua = host.new_runtime()
    host.load(lua, native_path=False)
    lua.execute(RECORDER)
    return lua


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    a = ap.parse_args(argv)
    lua = runtime()
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, n, failed, notes, ai = Counter(), {}, 0, 0, Counter(), Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().PATH_CALLS = lua.table()
                lua.globals().AISP_CALLS = lua.table()
                try:
                    host.run(lua, host.stage(lua, g, team, seed=seed))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                for c in host.to_py(lua.globals().PATH_CALLS):
                    k = replay(c)
                    count[k.split(":")[0]] += 1
                    notes["no path"] += c["out"] is False
                    notes["from cache"] += any(str(key).startswith("C:") and v is not False
                                               for key, v in (c["q"] if isinstance(c["q"], dict) else {}).items())
                    notes["large unit"] += bool(seq(c["offs"]))
                    if not k.startswith("match"):
                        first.setdefault(k[:240], (g, seed))
                for c in host.to_py(lua.globals().AISP_CALLS):
                    k = replay_ai(c)
                    ai[k.split(":")[0]] += 1
                    ai["second search"] += len(seq(c["searches"])) > 1
                    ai["outside the area"] += not c["valid"]
                    if not k.startswith("match"):
                        first.setdefault(k[:240], (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed)")
    print(f"AStarPath:Search: matched {count['match']} of {total} ({count['differ']} differ, {count['skipped']} "
          f"skipped); {notes['no path']} found no path, {notes['from cache']} answered from the path cache, "
          f"{notes['large unit']} for units covering several hexes")
    print(f"Ai:SearchPath: matched {ai['match']} of {ai['match'] + ai['differ'] + ai['skipped']} ({ai['differ']} "
          f"differ, {ai['skipped']} skipped); {ai['second search']} searched again through destructible blocks, "
          f"{ai['outside the area']} started outside the battle area")
    for k, where in list(first.items())[:6]:
        print(f"  first {k} (group, seed {where})")
    return 1 if count["differ"] or ai["differ"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
