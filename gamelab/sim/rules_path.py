"""The battle AI's path search: ed.AStarPath:Search, the hexes a unit walks to get a target in range.

Why: the AI ranks candidate targets by the length of this path (rules_ai.better_target), so targeting and movement
both depend on it. READ IN CODE, game_module1 105780-106490 (unluac line numbers): a straight-line walk towards the
target first, then A* over the battle area with a binary heap (Framework/Init.lua, Src_Framework_Extends_Heap). On the
device the same search can run in C++ (`ed.AStarPathCpp` when IsInjectCppMath()); the hosted engine runs this Lua
original (`SwitchInjectCppMath(false)`, gamelab.sim.host), and the port is checked against that (tools.check_path).

The map is an input: `MapQueries` answers the five BattleMapMgr questions the search asks (walkable, only
destructible blocks, skill block between two cells, the neighbours of a cell, the cached path for a key), the way
the other ports take RNG draws. Cache writes are returned, not applied.

The heap is ported as it is, because the search changes a node's f after pushing it without moving it in the heap:
which node comes out next depends on the exact array layout, not only on f.
"""
from gamelab.sim.rules_target import oddr_distance, oddr_to_cube


def cube_to_oddr(x, y):
    """BattleHexgonUtil.ConvertCoordinateCubeToOddR: (x + (y - (y & 1)) // 2, y).
    shortcut: the game memoises this under the key x * 1000 + y, which could collide for far-apart cells; battle
    maps are small enough that it never does."""
    return x + (y - (y & 1)) // 2, y


def offset_oddr(x, y, ox, oy):
    """BattleHexgonUtil.CalcOddRByCubeOffset: the odd-r cell at cube offset (ox, oy) from (x, y)."""
    cx, cy, _ = oddr_to_cube(x, y)
    return cube_to_oddr(cx + ox, cy + oy)


def normalize(x, y, z):
    """ed.edcNormalizeXYZ: the hex direction of a cube vector (game_base ~56450-56547). (0, 0, 0) gives (1, 0, -1)."""
    if x == 0 and y == 0 and z == 0:
        return 1, 0, -1
    a, b, c = 0, 0, 0
    if y < x:
        if z < x:
            a = 1
            if abs(y) > abs(z):
                b = -1
            else:
                c = -1
        else:
            c = 1
            if abs(x) > abs(y):
                a = -1
            else:
                b = -1
    elif z < y:
        b = 1
        if abs(x) > abs(z):
            a = -1
        else:
            c = -1
    else:
        c = 1
        if abs(x) > abs(y):
            a = -1
        else:
            b = -1
    return a, b, c


class Heap:
    """Heap.valueheap with a cmp: a 1-based binary min-heap whose sift loops move only on a strict cmp."""

    def __init__(self, less):
        self.a = [None]
        self.less = less

    def __len__(self):
        return len(self.a) - 1

    def _cmp(self, i, j):
        return self.less(self.a[i], self.a[j])

    def _swap(self, i, j):
        self.a[i], self.a[j] = self.a[j], self.a[i]

    def _up(self, i):
        p = i // 2
        while i > 1 and self._cmp(i, p):
            self._swap(i, p)
            i = p
            p = i // 2

    def _down(self, i):
        n = len(self)
        c = i * 2
        while n >= c:
            if n >= c + 1 and self._cmp(c + 1, c):
                c += 1
            if not self._cmp(c, i):
                break
            self._swap(i, c)
            i = c
            c = i * 2

    def push(self, v):
        self.a.append(v)
        self._up(len(self))

    def pop(self):
        v = self.a[1]
        self._swap(1, len(self))
        self.a.pop()
        self._down(1)
        return v


class Node:
    __slots__ = ("x", "y", "f", "g", "h", "opened", "closed", "parent")

    def __init__(self, x, y):
        self.x, self.y, self.f, self.g, self.h = x, y, 0, 0, None
        self.opened = self.closed = False
        self.parent = None


class MapQueries:
    """What the search asks ed.BattleMapMgr. Each method returns the engine's answer for its arguments."""

    def walkable(self, x, y):  # IsWalkable(x, y, unitIgnoreBlock, true)
        raise NotImplementedError

    def only_destructible(self, x, y):  # IsOnlyDestructibleBlock(x, y)
        raise NotImplementedError

    def skill_block(self, x1, y1, x2, y2):  # IsSkillBlockBetweenPositions(x1, y1, x2, y2, basicAtkBlockConfig)
        raise NotImplementedError

    def neighbours(self, x, y):  # GetBattleAreaNeighbour(x, y): [(x, y), ...] or None
        raise NotImplementedError

    def cached(self, key):  # GetCachePath(key): a path (possibly empty) or None
        raise NotImplementedError


def search(sx, sy, tx, ty, radius, flag, extra_offsets, extra_radius, basic_extra_radius, m):
    """ed.AStarPath:Search(sx, sy, tx, ty, radius, flag) -> (path, cache_writes).

    path: [(x, y), ...] from the start cell, or None. extra_offsets: the unit's extraHexgonPosOffsets as cube
    (x, y) pairs (cells a large unit also covers), extra_radius: _extraHexgonPosRadius, basic_extra_radius:
    _basicAtkExtraRadius (the Ctor's basicAtkExtraRadius minus extra_radius). cache_writes: [(key, path)] the search
    hands to BattleMapMgr:SetCachePath, an empty list for "no path"."""
    def dist(x1, y1, x2, y2):
        return oddr_distance(x1, y1, x2, y2)

    def reach(x, y, full):  # _ReachTarget
        d = dist(x, y, tx, ty)
        if full:
            return d <= radius + extra_radius + basic_extra_radius and not m.skill_block(x, y, tx, ty)
        return d <= radius + extra_radius

    def can_move(x, y):  # _IsHexCanMove
        if flag and m.only_destructible(x, y):
            return True
        return bool(m.walkable(x, y)) or dist(x, y, sx, sy) <= extra_radius

    def walkable(x, y):  # _IsWalkable
        if not can_move(x, y):
            return False
        for ox, oy in extra_offsets or ():
            if not can_move(*offset_oddr(x, y, ox, oy)):
                return False
        return True

    def cache_key(a, b):
        k = a * 10000 + b
        return -k if flag else k

    path = [(sx, sy)]
    if reach(sx, sy, True):
        return path, []
    writes = []
    k1 = k2 = None
    if basic_extra_radius <= 1:
        k1, k2 = sx * 100 + sy, tx * 100 + ty
        hit = m.cached(cache_key(k1, k2))
        if hit is not None:
            return (list(hit) if hit else None), []
    x, y = sx, sy
    tc = oddr_to_cube(tx, ty)
    while True:  # straight towards the target while the next hex is walkable
        c = oddr_to_cube(x, y)
        d = normalize(tc[0] - c[0], tc[1] - c[1], tc[2] - c[2])
        x, y = cube_to_oddr(c[0] + d[0], c[1] + d[1])
        if not walkable(x, y):
            break
        path.append((x, y))
        if reach(x, y, True):
            if k1 is not None:
                writes.append((cache_key(k1, k2), list(path)))
            return path, writes
    heap = Heap(lambda a, b: a.f < b.f)
    grid = {}

    def node_at(x, y):
        n = grid.get((x, y))
        if n is None:
            n = grid[(x, y)] = Node(x, y)
        return n

    prev = None
    for i, (px, py) in enumerate(path):
        n = node_at(px, py)
        n.g = i
        n.h = dist(px, py, tx, ty)
        n.f = n.g + n.h
        n.parent = prev
        n.opened = True
        heap.push(n)
        prev = n
    fwd = rev = None
    while len(heap) > 0:
        n = heap.pop()
        n.closed = True
        if reach(n.x, n.y, True):
            cur = n.parent if (n.x, n.y) == (tx, ty) else n  # GetReversePath
            rev = []
            while cur is not None:
                rev.append((cur.x, cur.y))
                cur = cur.parent
            fwd = rev[::-1]
            break
        for nx, ny in m.neighbours(n.x, n.y) or ():
            if not walkable(nx, ny) and not reach(nx, ny, False):
                continue
            nb = node_at(nx, ny)
            if nb.closed:
                continue
            g = n.g + dist(n.x, n.y, nx, ny)
            if nb.opened and not g < nb.g:
                continue
            nb.g = g
            if nb.h is None:
                nb.h = dist(nx, ny, tx, ty)
            nb.f = nb.g + nb.h
            nb.parent = n
            if not nb.opened:
                heap.push(nb)
                nb.opened = True
    if k1 is not None:
        writes.append((cache_key(k1, k2), fwd or []))
        writes.append((cache_key(k2, k1), rev or []))
    return (fwd if fwd else None), writes


def ai_search_path(start, target, radius, start_valid, search, come_back):
    """Ai:SearchPath(from, to, radius) -> (path, through_destructible) (game_module1 107777-107842, READ IN CODE).

    start, target: odd-r cells (the world positions through BattleMapMgr:BattlePositionToOddR). When the start cell
    is outside the battle area (`start_valid` false) the answer is `come_back(start)` (AStarPath:ComeBackBattleArea,
    one cell) and no flag. Else search(start, target, radius, flag) with flag false, then, when that finds no path,
    again with flag true (only-destructible blocks count as walkable). The flag returned is true as soon as the first
    search failed, also when the second one fails too."""
    if not start_valid:
        return come_back(start), None
    path = search(start, target, radius, False)
    if path is None:
        return search(start, target, radius, True), True
    return path, False
