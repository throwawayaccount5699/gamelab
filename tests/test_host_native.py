"""Synthetic: host.ASTAR_NATIVE, the native A* open list (SIM-8) on a stub Heap and a stub Search. No game files."""
import unittest


def mirror_open(ops, tie_h=True, every_pop=False, stable=True):
    """Python mirror of the native open list. ops: ("push", name, f, h), ("pop",), ("setf", name, f).
    The switches take one piece away (a mutant): ties by f only, a sort at every pop, an unstable order for equals."""
    nodes, by, dirty, out = [], {}, False, []

    def before(a, b):
        if a["f"] != b["f"]:
            return a["f"] > b["f"]
        if not tie_h:
            return not stable
        if a["h"] != b["h"]:
            return a["h"] > b["h"]
        return not stable
    for op in ops:
        if op[0] == "push":
            by[op[1]] = {"name": op[1], "f": op[2], "h": op[3]}
            nodes.append(by[op[1]])
            dirty = True
        elif op[0] == "setf":
            by[op[1]]["f"] = op[2]
        else:
            if not nodes:
                out.append(None)
                continue
            if dirty or every_pop:
                for i in range(1, len(nodes)):
                    v, j = nodes[i], i - 1
                    while j >= 0 and before(v, nodes[j]):
                        nodes[j + 1] = nodes[j]
                        j -= 1
                    nodes[j + 1] = v
                dirty = False
            out.append(nodes.pop()["name"])
    return out


DRIVE = """
local nodes = {}
function DRIVE(ops)  -- ops against Heap.valueheap{cmp=...}: Push(h, x) / h:Pop(); the pop order comes back
  local h = Heap.valueheap{cmp = function(a, b) return a.f < b.f end}
  local out = {}
  for _, op in ipairs(ops) do
    if op[1] == 'push' then
      local nd = {name = op[2], f = op[3], h = op[4]}; nodes[op[2]] = nd; h.Push(h, nd)
    elseif op[1] == 'setf' then nodes[op[2]].f = op[3]
    else local nd = h:Pop(); out[#out + 1] = nd and nd.name or false end
  end
  return out
end
"""


class AStarNative(unittest.TestCase):
    def fresh(self, search_body="return DRIVE(...)"):
        """A bare runtime with a stub Heap and a stub Search, then ASTAR_NATIVE run on it."""
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        self.host = host
        lua = self.lua = lua54.LuaRuntime()
        lua.execute("MARK = function() end; Heap = {valueheap = MARK}")
        lua.execute(DRIVE)
        lua.execute("ed = {AStarPath = {Search = function(...) %s end}}" % search_body)
        lua.execute(host.ASTAR_NATIVE)
        return lua

    def run_ops(self, ops, lua=None):
        lua = lua or self.fresh()
        out = lua.eval("ed.AStarPath.Search")(lua.table_from([lua.table_from(list(o)) for o in ops]))
        return [out[i] or None for i in range(1, len([o for o in ops if o[0] == "pop"]) + 1)]

    def push_pop(self, nodes, pops, lua=None):
        return self.run_ops([("push",) + n for n in nodes] + [("pop",)] * pops, lua)

    def test_1_distinct_f_pops_ascending(self):
        self.assertEqual(self.push_pop([("a", 5, 0), ("b", 2, 0), ("c", 9, 0), ("d", 1, 0)], 4), ["d", "b", "a", "c"])

    def test_2_equal_f_smaller_h_first(self):
        self.assertEqual(self.push_pop([("a", 3, 7), ("b", 3, 2), ("c", 3, 5)], 3), ["b", "c", "a"])

    def test_3_equal_f_and_h_last_pushed_first(self):
        self.assertEqual(self.push_pop([("A", 3, 3), ("B", 3, 3)], 2), ["B", "A"])

    def test_4_in_place_update_is_not_resorted(self):
        ops = [("push", "A", 5, 0), ("push", "B", 4, 0), ("push", "C", 3, 0), ("pop",), ("setf", "A", 1), ("pop",),
               ("push", "D", 9, 0), ("pop",), ("pop",)]
        self.assertEqual(self.run_ops(ops), ["C", "B", "A", "D"])
        self.assertEqual(mirror_open(ops), ["C", "B", "A", "D"])

    def test_5_length_without_self_and_method_forms(self):
        lua = self.fresh("""
          local h = Heap.valueheap{}
          h.Push(h, {f = 2, h = 0}); h:Push({f = 1, h = 0})
          local a = h.length()
          local x = h.Pop(h); local y = h:Pop()
          return a, h.length(), x.f, y.f""")
        self.assertEqual(tuple(lua.eval("ed.AStarPath.Search")()), (2, 0, 1, 2))

    def test_6_empty_list(self):
        lua = self.fresh("local h = Heap.valueheap{}; return h.length(), h:Pop()")
        n, nd = lua.eval("ed.AStarPath.Search")()
        self.assertEqual((n, nd), (0, None))
        self.assertEqual(self.run_ops([("push", "a", 1, 1), ("pop",), ("pop",)]), ["a", None])

    def test_7_marker_restored_after_return_and_after_error(self):
        lua = self.fresh()
        self.assertEqual(self.push_pop([("a", 1, 1)], 1, lua), ["a"])
        self.assertTrue(lua.eval("Heap.valueheap == MARK"))
        lua = self.fresh("local h = Heap.valueheap{}; h:Push({f = 1, h = 1}); error('boom: ' .. tostring(h.length()), 0)")
        with self.assertRaises(Exception) as cm:
            lua.eval("ed.AStarPath.Search")()
        self.assertIn("boom: 1", str(cm.exception))
        self.assertTrue(lua.eval("Heap.valueheap == MARK"))

    def test_8_nested_search(self):
        lua = self.fresh("""
          local h = Heap.valueheap{}
          h:Push({f = 3, h = 0, n = 'x'}); h:Push({f = 1, h = 0, n = 'y'})
          local inner = 0
          if not NESTED then NESTED = true; inner = ed.AStarPath.Search() end
          local a, b = h:Pop().n, h:Pop().n
          return a .. b, inner""")
        a, inner = lua.eval("ed.AStarPath.Search")()
        self.assertEqual(a, "yx")
        self.assertEqual(inner, "yx")
        self.assertTrue(lua.eval("Heap.valueheap == MARK"))

    def test_9_outside_search_is_the_marker(self):
        self.assertTrue(self.fresh().eval("Heap.valueheap == MARK"))

    def test_10_big_sorts_are_counted(self):
        nodes = [("n%d" % i, 100 - i, 0) for i in range(24)]
        lua = self.fresh()
        self.assertEqual(self.push_pop(nodes, 1, lua), ["n23"])
        self.assertEqual(self.host.astar_big_sorts(lua), 1)
        lua = self.fresh()
        self.assertEqual(self.push_pop(nodes[:23], 1, lua), ["n22"])
        self.assertEqual(self.host.astar_big_sorts(lua), 0)

    def test_11_mutants_are_caught(self):
        scenarios = {
            "ties by f only": (dict(tie_h=False), [("push", "a", 3, 2), ("push", "b", 3, 7), ("pop",), ("pop",)]),
            "sort at every pop": (dict(every_pop=True), [("push", "A", 5, 0), ("push", "B", 4, 0), ("push", "C", 3, 0),
                                                         ("pop",), ("setf", "A", 1), ("pop",)]),
            "unstable equals": (dict(stable=False), [("push", "A", 3, 3), ("push", "B", 3, 3), ("pop",), ("pop",)]),
        }
        for name, (sw, ops) in scenarios.items():
            real = self.run_ops(ops)
            self.assertEqual(real, mirror_open(ops), name)
            self.assertNotEqual(real, mirror_open(ops, **sw), name)


class PathCacheOff(unittest.TestCase):
    def test_cache_functions_are_empty_and_the_rest_untouched(self):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        lua = lua54.LuaRuntime()
        lua.execute("""ed = {BattleMapMgr = {class = {
          GetCachePath = function() return 'x' end, SetCachePath = function() return 'x' end,
          ClearCachePath = function() return 'x' end, IsWalkable = function() return 'w' end}}}""")
        lua.execute(host.PATH_CACHE_OFF)
        M = lua.eval("ed.BattleMapMgr.class")
        for name in ("GetCachePath", "SetCachePath", "ClearCachePath"):
            f = M[name]
            self.assertEqual(f(), None, name)
            self.assertEqual(f(M, "key"), None, name)
            self.assertEqual(f(M, "key", lua.table_from([1, 2])), None, name)
        self.assertEqual(M.IsWalkable(), "w")
        self.assertTrue(lua.globals().HOST_PATH_CACHE_OFF)


def lcg_stream(seed=987654321):
    state = seed
    while True:
        state = (state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        yield ((state >> 11) / (1 << 53) - 0.5) * 20


def xfma(a, b, c):
    from fractions import Fraction
    r = Fraction(a) * Fraction(b) + Fraction(c)
    if r == 0:  # IEEE sign of an exact zero: -0.0 only when the product and c are both zeros of negative sign
        p = a * b
        return p + c if p == 0 and c == 0 else 0.0
    return float(r)


def mirror_vec(name, a, fused=True):
    """Python mirror of Vector3Util with an exact fma; fused=False is the plain-arithmetic mutant."""
    from math import sqrt
    f = xfma if fused else (lambda x, y, z: x * y + z)
    if name in ("distanceXYZ", "sqrDistanceXYZ"):
        dx, dy, dz = a[0] - a[3], a[1] - a[4], a[2] - a[5]
        s = f(dz, dz, f(dx, dx, dy * dy))
        return sqrt(s) if name == "distanceXYZ" else s
    if name == "dotXYZ":
        return f(a[2], a[5], f(a[0], a[3], a[1] * a[4]))
    if name == "sqrMagnitude":
        return f(a[2], a[2], f(a[0], a[0], a[1] * a[1]))
    if name == "crossY":
        return f(a[2], a[3], -(a[0] * a[5]))
    return (f(a[1], a[5], -(a[2] * a[4])), f(a[2], a[3], -(a[0] * a[5])), f(a[0], a[4], -(a[1] * a[3])))


class Vector3Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        cls.lua = lua54.LuaRuntime()
        cls.lua.execute(host.FMA)
        cls.lua.execute(host.VECTOR3_NATIVE)
        cls.V = cls.lua.globals().Vector3Util

    def call(self, name, args):
        n = 3 if name == "sqrMagnitude" else 6
        r = self.V[name](*args[:n])
        return tuple(r) if isinstance(r, tuple) else r

    def test_1_matches_the_exact_fma_mirror_and_mutant_differs(self):
        g = lcg_stream()
        inputs = [[next(g) for _ in range(6)] for _ in range(20000)]
        for name in ("distanceXYZ", "sqrDistanceXYZ", "dotXYZ", "sqrMagnitude", "crossY", "cross"):
            n = 3 if name == "sqrMagnitude" else 6
            bad = [a for a in inputs if self.call(name, a) != mirror_vec(name, a[:n] + [0] * (6 - n))]
            self.assertEqual(bad, [], name)
            mutant = sum(1 for a in inputs if mirror_vec(name, a[:n] + [0] * (6 - n), fused=False)
                         != mirror_vec(name, a[:n] + [0] * (6 - n)))
            self.assertGreater(mutant, 0, name)
        self.assertEqual(self.V.version, 1)
        self.assertIsNone(self.V.angle)

    def test_5_arguments_are_read_from_the_top_of_the_stack(self):
        # luaL_checknumber(L, -6 ... -1): extra leading values are ignored, fewer than six raise
        g = lcg_stream(5)
        for name in ("distanceXYZ", "sqrDistanceXYZ", "dotXYZ", "crossY", "cross", "sqrMagnitude"):
            n = 3 if name == "sqrMagnitude" else 6
            for _ in range(50):
                a = [next(g) for _ in range(n)]
                base = self.V[name](*a)
                base = tuple(base) if isinstance(base, tuple) else base
                for extra in (1, 2):
                    r = self.V[name](*([next(g) for _ in range(extra)] + a))
                    self.assertEqual(tuple(r) if isinstance(r, tuple) else r, base, (name, extra))
            with self.assertRaises(Exception, msg=name):
                self.V[name](*[1.0] * (n - 1))
            with self.assertRaises(Exception, msg=name):
                self.V[name]()

    def test_6_integer_arguments_give_floats_and_zero_keeps_its_sign(self):
        from math import copysign
        names = ("distanceXYZ", "sqrDistanceXYZ", "dotXYZ", "sqrMagnitude", "crossY", "cross")
        for name in names:
            n = 3 if name == "sqrMagnitude" else 6
            r = self.V[name](*[1] * n)
            for v in (tuple(r) if isinstance(r, tuple) else (r,)):
                self.assertEqual(self.lua.eval("math.type")(v), "float", name)
        # crossY = fma(z1, x2, -(x1 * z2)): (-0.0 * ...) cases, float and integer arguments
        self.assertEqual(copysign(1.0, self.V.crossY(0.0, 0, -1.0, 0.0, 0, 1.0)), -1.0)
        self.assertEqual(copysign(1.0, self.V.crossY(0, 0, -1, 0, 0, 1)), -1.0)
        # signed zeros against the IEEE mirror, sign included
        zs = (0.0, -0.0, 1.0, -1.0)
        for name in names:
            n = 3 if name == "sqrMagnitude" else 6
            for k in range(4 ** n):
                a = [zs[(k >> (2 * i)) & 3] for i in range(n)]
                got = self.V[name](*a)
                want = mirror_vec(name, a + [0] * (6 - n))
                got, want = (tuple(got), tuple(want)) if isinstance(want, tuple) else ((got,), (want,))
                self.assertEqual([copysign(1.0, v) for v in got], [copysign(1.0, v) for v in want], (name, a))
                self.assertEqual(got, want, (name, a))

    def test_2_hand_values(self):
        self.assertEqual(self.V.distanceXYZ(0, 0, 0, 3, 4, 0), 5.0)
        self.assertEqual(tuple(self.V.cross(1, 0, 0, 0, 1, 0)), (0, 0, 1))
        self.assertEqual(self.V.crossY(1, 0, 0, 0, 0, 1), -1.0)
        self.assertEqual(self.V.sqrMagnitude(1, 2, 2), 9.0)


INJECT_STUB = """
NAMES6 = {'DistanceXYZ', 'SqrDistanceXYZ', 'DotXYZ', 'CrossY', 'CrossXYZ', 'SqrMagnitude'}
Vector3, Other = {}, {}
_INJECT_CPP_FUNC_MAP = {}
ORG, NEW = {}, {}
for i, n in ipairs(NAMES6) do
  ORG[n] = function() return 'org' .. n end; NEW[n] = function() return 'new' .. n end
  Vector3[n] = ORG[n]
  _INJECT_CPP_FUNC_MAP[#_INJECT_CPP_FUNC_MAP + 1] = {tb = Vector3, name = n, orgFunc = ORG[n], newFunc = NEW[n]}
end
Other.Foo = function() return 'foo' end
_INJECT_CPP_FUNC_MAP[#_INJECT_CPP_FUNC_MAP + 1] = {tb = Other, name = 'Foo', orgFunc = Other.Foo, newFunc = function() end}
Quaternion = {LookRotationXYZW = function() return Vector3.DistanceXYZ() end,
              ToEulerXYZ = function() error('inner', 0) end}
"""


class Vector3Inject(unittest.TestCase):
    def fresh(self, setup=""):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        lua = lua54.LuaRuntime()
        lua.execute(INJECT_STUB + setup)
        self.host = host
        return lua

    def test_3_inject_and_regions(self):
        lua = self.fresh()
        lua.execute(self.host.VECTOR3_INJECT)
        self.assertTrue(lua.eval("(function() for _, n in ipairs(NAMES6) do if Vector3[n] ~= NEW[n] then return false end end return true end)()"))
        self.assertTrue(lua.eval("Other.Foo() == 'foo'"))
        self.assertEqual(lua.eval("Quaternion.LookRotationXYZW()"), "orgDistanceXYZ")  # inside a region: the originals
        self.assertEqual(lua.eval("Vector3.DistanceXYZ()"), "newDistanceXYZ")  # after it: the natives again
        with self.assertRaises(Exception) as cm:
            lua.eval("Quaternion.ToEulerXYZ")()
        self.assertIn("inner", str(cm.exception))
        self.assertEqual(lua.eval("Vector3.DistanceXYZ()"), "newDistanceXYZ")
        lua.execute("""
          HOST_VEC3_REGION(Quaternion, 'LookRotationXYZW')  -- wraps the wrapper: nested
          Quaternion.Probe = function() Quaternion.LookRotationXYZW(); return Vector3.DistanceXYZ() end
          HOST_VEC3_REGION(Quaternion, 'Probe')""")
        self.assertEqual(lua.eval("Quaternion.Probe()"), "orgDistanceXYZ")  # inner exit did not restore early
        self.assertEqual(lua.eval("Vector3.DistanceXYZ()"), "newDistanceXYZ")
        with self.assertRaises(Exception) as cm:
            lua.execute("HOST_VEC3_REGION(Quaternion, 'Missing')")
        self.assertIn("no function", str(cm.exception))

    def test_3_wrong_entry_counts_raise(self):
        lua = self.fresh("table.remove(_INJECT_CPP_FUNC_MAP, 1)")
        with self.assertRaises(Exception) as cm:
            lua.execute(self.host.VECTOR3_INJECT)
        self.assertIn("expected 6", str(cm.exception))
        lua = self.fresh("_INJECT_CPP_FUNC_MAP[#_INJECT_CPP_FUNC_MAP + 1] = {tb = Vector3, name = 'Seventh', "
                         "orgFunc = function() end, newFunc = function() end}")
        with self.assertRaises(Exception) as cm:
            lua.execute(self.host.VECTOR3_INJECT)
        self.assertIn("unknown", str(cm.exception))

    def test_4_regions_wrap_every_function_field(self):
        lua = self.fresh("ed = {SmoothPathLua = {A = function() return Vector3.DistanceXYZ() end, B = function() end, "
                         "n = 5, t = {}}}")
        lua.execute(self.host.VECTOR3_INJECT)
        orig = lua.eval("ed.SmoothPathLua.A")
        lua.execute(self.host.VECTOR3_REGIONS)
        self.assertNotEqual(lua.eval("ed.SmoothPathLua.A"), orig)
        self.assertEqual(lua.eval("ed.SmoothPathLua.A()"), "orgDistanceXYZ")
        self.assertEqual(lua.eval("ed.SmoothPathLua.n"), 5)
        self.assertEqual(lua.eval("type(ed.SmoothPathLua.t)"), "table")


MAP_STUB = """
local pre = ed and ed.edgeOrder
ed = {draws = 0, nextdraw = 0.7, blocked = {}, calls = {}, edgeOrder = pre}
ed.rand = function() ed.draws = ed.draws + 1; return ed.nextdraw end
ed.BattleHexgonUtil = {CalcDistByCoordinateOddR = function(c1, r1, c2, r2) return math.abs(c1 - c2) + math.abs(r1 - r2) end}
local cls = {}
cls.ClearCachePath = function(self) self.cleared = (self.cleared or 0) + 1 end
cls.InitBattleMapData = function(self)
  self._battleAreas = {[1] = {[1] = true, [2] = true}, [2] = {[1] = true}}
  self._battleAreaEdgeHexHash = ed.edgeOrder or {[2] = {[1] = true}, [1] = {[2] = true, [1] = true}}
  self._blockDatas, self._blockNumberDatas = {}, {}
  self._blockChangePlan, self._blockNumberChangePlan = {}, {}
end
cls.DoAddBlock = function(self, col, row, group)  -- the Lua original: counts any key
  local k = col * 10000 + row
  local g = self._blockDatas[k]; if not g then g = {}; self._blockDatas[k] = g end
  g[group] = (g[group] or 0) + 1
  self._blockNumberDatas[k] = (self._blockNumberDatas[k] or 0) + 1
end
cls.DoRemoveBlock = function() end
cls.AddBlockTrend = function() end
cls.GetNearestEdgePosition = function() end
cls.IsMoveBlock = function(self, c, r, ignore, flag)
  ed.calls[#ed.calls + 1] = {c, r, flag}
  return ed.blocked[c * 10000 + r] == true
end
ed.BattleMapMgr = {class = cls}
"""


class MapNative(unittest.TestCase):
    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        self.host = host
        self.lua = lua54.LuaRuntime()

    def make(self, stub=MAP_STUB, init=True):
        self.lua.execute(stub)
        self.lua.execute(self.host.MAP_NATIVE)(self.lua.eval("ed.BattleMapMgr.class"))
        self.lua.execute("M = ed.BattleMapMgr.class; self = {}; setmetatable(self, {__index = M})")
        if init:
            self.lua.execute("self:InitBattleMapData()")

    def ev(self, src):
        return self.lua.eval(src)

    def test_remove_of_a_group_never_added_leaves_zero_not_minus_one(self):
        self.make()
        self.lua.execute("self:DoRemoveBlock(1, 1, 'g')")
        self.assertEqual(self.ev("self._blockNumberDatas[10001]"), None)
        self.lua.execute("self:DoAddBlock(1, 1, 'a'); self:DoRemoveBlock(1, 1, 'g')")
        self.assertEqual(self.ev("self._blockNumberDatas[10001]"), 1)

    def test_add_twice_remove_three_times(self):
        self.make()
        self.lua.execute("self:DoAddBlock(1, 1, 'g'); self:DoAddBlock(1, 1, 'g'); self:DoRemoveBlock(1, 1, 'g')")
        self.assertEqual(self.ev("self._blockDatas[10001].g"), 1)
        self.lua.execute("self:DoRemoveBlock(1, 1, 'g')")
        self.assertEqual(self.ev("self._blockDatas[10001].g"), None)
        self.assertEqual(self.ev("self._blockNumberDatas[10001]"), 0)
        self.lua.execute("self:DoRemoveBlock(1, 1, 'g')")
        self.assertEqual(self.ev("self._blockNumberDatas[10001]"), 0)

    def test_add_remove_trend_outside_the_area_create_no_entry(self):
        self.make()
        self.lua.execute("self:DoAddBlock(9, 9, 'g'); self:DoRemoveBlock(9, 9, 'g'); self:AddBlockTrend(8, 8, 9, 9, 'g')")
        self.assertEqual(self.ev("next(self._blockDatas)"), None)
        self.assertEqual(self.ev("next(self._blockNumberDatas)"), None)
        self.assertEqual(self.ev("next(self._blockChangePlan)"), None)
        self.assertEqual(self.ev("next(self._blockNumberChangePlan)"), None)

    def test_trend_equal_ends_clears_once_and_changes_no_plan(self):
        self.make()
        self.lua.execute("self:AddBlockTrend(1, 1, 1, 1, 'g')")
        self.assertEqual(self.ev("self.cleared"), 1)
        self.assertEqual(self.ev("next(self._blockChangePlan)"), None)

    def test_trend_with_one_end_outside_changes_only_the_inside_end(self):
        self.make()
        self.lua.execute("self:AddBlockTrend(9, 9, 1, 2, 'g')")  # from outside to inside
        self.assertEqual(self.ev("self._blockNumberChangePlan[10002]"), 1)
        self.assertEqual(self.ev("self._blockChangePlan[10002].g"), 1)
        self.assertEqual(self.ev("self._blockNumberChangePlan[90009]"), None)
        self.lua.execute("self:AddBlockTrend(1, 1, 9, 9, 'g')")  # from inside to outside
        self.assertEqual(self.ev("self._blockNumberChangePlan[10001]"), -1)
        self.assertEqual(self.ev("self._blockChangePlan[10001].g"), -1)

    def test_trend_with_a_nil_argument_returns_without_clearing(self):
        self.make()
        self.lua.execute("self:AddBlockTrend(1, 1, nil, 2, 'g'); self:AddBlockTrend(1, 1, 1, 2, nil)")
        self.assertEqual(self.ev("self.cleared"), None)

    def test_remove_block_trend_original_gets_the_same_rules(self):
        stub = MAP_STUB.replace("ed.BattleMapMgr = {class = cls}", """
cls.RemoveBlockTrend = function(self, c1, r1, c2, r2, group) return self:AddBlockTrend(c2, r2, c1, r1, group) end
ed.BattleMapMgr = {class = cls}""")
        self.make(stub)
        self.lua.execute("self:RemoveBlockTrend(9, 9, 1, 1, 'g')")  # c1,r1 = (9,9) outside; reversed ends: from (1,1) to (9,9)
        self.assertEqual(self.ev("self._blockNumberChangePlan[10001]"), -1)
        self.assertEqual(self.ev("self._blockNumberChangePlan[90009]"), None)

    def test_edge_cells_are_visited_row_then_column_whatever_the_insertion_order(self):
        for src in ("{[2] = {[1] = true}, [1] = {[2] = true, [1] = true}}", "{[1] = {[1] = true, [2] = true}, [2] = {[1] = true}}"):
            self.lua = type(self.lua)()
            self.lua.execute("ed = {edgeOrder = %s}" % src)
            self.lua.execute(MAP_STUB)
            self.lua.execute(self.host.MAP_NATIVE)(self.lua.eval("ed.BattleMapMgr.class"))
            self.lua.execute("M = ed.BattleMapMgr.class; self = setmetatable({}, {__index = M}); self:InitBattleMapData()")
            self.lua.execute("self:GetNearestEdgePosition(0, 0)")
            order = [(c[1], c[2]) for c in self.ev("ed.calls").values()]
            self.assertEqual(order, [(1, 1), (2, 1), (1, 2)])

    def test_equal_distance_draw_under_half_takes_the_later_one(self):
        # free edge cells (1,2) and (2,1) at equal distance from (0,0): order (2,1) then (1,2)
        for draw, want in ((0.4, [1, 2]), (0.5, [2, 1])):
            self.lua = type(self.lua)()
            self.make()
            self.lua.execute("ed.nextdraw = %s; ed.blocked[10001] = true" % draw)
            r = self.ev("self:GetNearestEdgePosition(0, 0)")
            self.assertEqual([r[1], r[2]], want, draw)

    def test_one_draw_per_call_before_any_distance_and_all_blocked_gives_the_default(self):
        self.make()
        self.lua.execute("ed.blocked[10001] = true; ed.blocked[10002] = true; ed.blocked[20001] = true")
        r = self.ev("self:GetNearestEdgePosition(0, 0)")
        self.assertEqual([r[1], r[2]], [-9, -11])
        self.assertEqual(self.ev("ed.draws"), 1)

    def test_is_move_block_gets_true_as_the_fourth_argument(self):
        self.make()
        self.lua.execute("self:GetNearestEdgePosition(0, 0)")
        self.assertEqual({bool(c[3]) for c in self.ev("ed.calls").values()}, {True})
        self.assertEqual(self.ev("#ed.calls"), 3)

    def test_before_init_add_is_a_noop_and_nearest_edge_draws_nothing(self):
        self.make(init=False)
        self.lua.execute("self._blockDatas, self._blockNumberDatas = {}, {}; self:DoAddBlock(1, 1, 'g')")
        self.assertEqual(self.ev("next(self._blockDatas)"), None)
        r = self.ev("self:GetNearestEdgePosition(0, 0)")
        self.assertEqual([r[1], r[2]], [-9, -11])
        self.assertEqual(self.ev("ed.draws"), 0)

    def test_a_missing_method_raises_at_install(self):
        self.lua.execute(MAP_STUB.replace("cls.IsMoveBlock = function", "cls.Unused = function"))
        with self.assertRaises(Exception) as cm:
            self.lua.execute(self.host.MAP_NATIVE)(self.lua.eval("ed.BattleMapMgr.class"))
        self.assertIn("BattleMapMgr has no function IsMoveBlock", str(cm.exception))

    def test_init_raises_without_area_tables_or_cells(self):
        self.make(init=False)
        self.lua.execute("M0 = M; self2 = setmetatable({}, {__index = M})")
        for body in ("self._battleAreas = nil", "self._battleAreas = {}"):
            self.lua = type(self.lua)()
            self.lua.execute(MAP_STUB.replace("self._battleAreas = {[1] = {[1] = true, [2] = true}, [2] = {[1] = true}}", body))
            self.lua.execute(self.host.MAP_NATIVE)(self.lua.eval("ed.BattleMapMgr.class"))
            with self.assertRaises(Exception):
                self.lua.execute("local s = setmetatable({}, {__index = ed.BattleMapMgr.class}); s:InitBattleMapData()")

    def test_mutant_with_unconditional_decrement_fails(self):
        mutant = self.host.MAP_NATIVE.replace("if c and c > 0 then", "if true then c = c or 0")
        self.assertNotEqual(mutant, self.host.MAP_NATIVE)
        self.lua.execute(MAP_STUB)
        self.lua.execute(mutant)(self.lua.eval("ed.BattleMapMgr.class"))
        self.lua.execute("self = setmetatable({}, {__index = ed.BattleMapMgr.class}); self:InitBattleMapData(); self._blockDatas[10001] = {}")
        self.lua.execute("self:DoRemoveBlock(1, 1, 'g')")
        self.assertEqual(self.ev("self._blockNumberDatas[10001]"), -1)  # the mutant goes to -1; the real one leaves it nil


def f32_exact(fr):
    """The float32 nearest to the exact Fraction `fr` (ties to even), by comparing the neighbours of the float32
    nearest the double."""
    import struct
    from fractions import Fraction
    c = struct.unpack("<I", struct.pack("<f", float(fr)))[0]
    best = None
    for bits in (c - 1, c, c + 1):
        v = struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]
        d = abs(Fraction(v) - fr)
        if best is None or d < best[0] or (d == best[0] and bits % 2 == 0):
            best = (d, v, bits)
    return best[1]


def to_f32(x):
    import struct
    return struct.unpack("<f", struct.pack("<f", x))[0]


class SmoothNative(unittest.TestCase):
    """SIM-10 step 7d: host.SMOOTH_NATIVE, part 1 (create, destroy, setWaypoints, setLoop, pathLength). Synthetic; the
    device comparison is the MODULES rows of tools.check_native."""

    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        self.host = host
        self.lua = self.runtime(host.SMOOTH_NATIVE)
        self.SP = self.lua.globals().SmoothPath

    def runtime(self, smooth):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute(self.host.FMA)
        lua.execute(self.host.VECTOR3_NATIVE)
        lua.execute(smooth)
        return lua

    def length(self, pts, lua=None, loop=None):
        lua = lua or self.lua
        SP = lua.globals().SmoothPath
        h = SP.create()
        SP.setWaypoints(h, lua.table_from(pts, recursive=True))
        if loop is not None:
            SP.setLoop(h, loop)
        return SP.pathLength(h)

    def test_fma32_matches_the_exact_fraction_on_20000_inputs_and_built_ties(self):
        from fractions import Fraction
        g = lcg_stream(77)
        fma = self.lua.globals().HOST_FMA32
        cases = []
        for i in range(20000):
            a, b, c = (to_f32(next(g) * (1 << (i % 7))) for _ in range(3))
            cases.append((a, b, c))
        for j in range(1, 200):  # a*b is a float32 in [1, 2); c = 2**-24 is exactly half a float32 spacing there
            a = 1 + j / 2 ** 11
            cases.append((a, a, 2.0 ** -24))
            cases.append((-a, a, -(2.0 ** -24)))
        for e in range(70, 100, 5):  # a tie that a tiny c breaks, below the double sum's precision
            cases.append((1 + 2.0 ** -12, 1 + 2.0 ** -12, 2.0 ** -e))
            cases.append((1 + 2.0 ** -12, 1 + 2.0 ** -12, -(2.0 ** -e)))
        bad = [(a, b, c) for a, b, c in cases if fma(a, b, c) != f32_exact(Fraction(a) * Fraction(b) + Fraction(c))]
        self.assertEqual(bad, [])
        # rounding the double result again is wrong on a tie that the double sum has already rounded
        naive = [(a, b, c) for a, b, c in cases if to_f32(a * b + c) != f32_exact(Fraction(a) * Fraction(b) + Fraction(c))]
        self.assertGreater(len(naive), 0)

    def test_every_returned_number_is_a_float32_and_a_mutant_without_rounding_differs(self):
        g = lcg_stream(5)
        rows = [[[next(g) * 3 for _ in range(3)] + [0.0] for _ in range(2 + i % 6)] for i in range(300)]
        mutant = self.runtime(self.host.SMOOTH_NATIVE.replace(
            'local function f32(x) return (unpack("f", pack("f", x))) end', "local function f32(x) return x end"))
        differ = 0
        for pts in rows:
            v = self.length(pts)
            self.assertEqual(to_f32(v), v)
            differ += self.length(pts, mutant) != v
        self.assertGreater(differ, 0)

    def test_hand_values_measured_on_the_device(self):
        # MEASURED: the emulated native gives these (tools.check_native modules, 2-knot paths on one axis and one slanted)
        self.assertEqual(self.length([[0, 0, 0, 0], [10, 0, 0, 0]]), 10.0)
        self.assertEqual(self.length([[1, 2, 3, 0], [4, 6, 3, 0]]), 5.0)
        self.assertEqual(self.length([[0, 0, 0, 0], [0, 0, 0, 0]]), 0.0)

    def test_a_missing_roll_and_a_non_number_are_zero(self):
        full = [[1.5, 2.5, 3.5, 0.0], [4.25, 6.0, 1.0, 0.0], [7.0, 1.0, 2.0, 0.0]]
        short = [[1.5, 2.5, 3.5], [4.25, 6.0, 1.0], [7.0, 1.0, 2.0]]
        junk = [[1.5, 2.5, 3.5, "abc"], [4.25, 6.0, 1.0, True], [7.0, 1.0, 2.0, {}]]
        self.assertEqual(self.length(short), self.length(full))
        self.assertEqual(self.length(junk), self.length(full))
        self.assertEqual(self.length([[1.5, "2.5", 3.5, 0.0], [4.25, 6.0, 1.0, 0.0], [7.0, 1.0, 2.0, 0.0]]), self.length(full))
        self.assertEqual(self.length([[1.5, "x", 3.5, 0.0], [4.25, 6.0, 1.0, 0.0]]), self.length([[1.5, 0.0, 3.5, 0.0], [4.25, 6.0, 1.0, 0.0]]))

    def test_set_waypoints_appends_and_pathlength_twice_agrees(self):
        SP, lua = self.SP, self.lua
        h = SP.create()
        SP.setWaypoints(h, lua.table_from([[0, 0, 0, 0], [3, 4, 0, 0]], recursive=True))
        first = SP.pathLength(h)
        self.assertEqual(SP.pathLength(h), first)
        SP.setWaypoints(h, lua.table_from([[6, 8, 0, 0]], recursive=True))
        self.assertEqual(SP.pathLength(h), self.length([[0, 0, 0, 0], [3, 4, 0, 0], [6, 8, 0, 0]]))
        self.assertNotEqual(SP.pathLength(h), first)

    def test_set_loop_nil_and_false_are_not_looped_and_anything_else_raises_on_length(self):
        pts = [[0, 0, 0, 0], [3, 4, 0, 0], [6, 1, 0, 0]]
        base = self.length(pts)
        self.assertEqual(self.length(pts, loop=False), base)
        h = self.SP.create()
        self.SP.setWaypoints(h, self.lua.table_from(pts, recursive=True))
        self.SP.setLoop(h, None)
        self.assertEqual(self.SP.pathLength(h), base)
        for v in (True, 0, "no"):  # lua_toboolean: only nil and false are false
            with self.assertRaisesRegex(Exception, "looped SmoothPath is not ported"):
                self.length(pts, loop=v)

    def test_fewer_than_two_waypoints_destroyed_and_unported_functions_raise(self):
        with self.assertRaises(Exception):
            self.length([[1, 2, 3, 0]])
        h = self.SP.create()
        with self.assertRaises(Exception):
            self.SP.pathLength(h)
        self.SP.setWaypoints(h, self.lua.table_from([[0, 0, 0, 0], [1, 0, 0, 0]], recursive=True))
        self.SP.destroy(h)
        with self.assertRaisesRegex(Exception, "destroyed"):
            self.SP.pathLength(h)
        with self.assertRaisesRegex(Exception, "SmoothPath.printWaypoints is not ported"):
            self.SP.printWaypoints(self.SP.create(), 1.0, 0.0, 1.0, 0.0)
        self.assertEqual(sorted(k for k, _ in self.SP.items()), sorted(
            ["create", "destroy", "setWaypoints", "setLoop", "pathLength", "evaluatePositionXYZByDistance",
             "evaluateOrientationForwardByDistance", "printWaypoints"]))


class SmoothEvaluate(unittest.TestCase):
    """SIM-10 step 7e: evaluatePositionXYZByDistance and evaluateOrientationForwardByDistance of host.SMOOTH_NATIVE.
    Synthetic hand cases; the device comparison is the MODULES rows of tools.check_native."""

    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        self.host = host
        self.lua = self.runtime(host.SMOOTH_NATIVE)

    def runtime(self, smooth):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute(self.host.FMA)
        lua.execute(self.host.VECTOR3_NATIVE)
        lua.execute(smooth)
        return lua

    PTS = [[0, 0, 0, 0], [5.5, 1, 3, 0.5], [9, -2, 8, 0], [12, 4, 20, 1.5]]

    def made(self, pts=None, lua=None, first=True):
        lua = lua or self.lua
        SP = lua.globals().SmoothPath
        h = SP.create()
        SP.setWaypoints(h, lua.table_from(self.PTS if pts is None else pts, recursive=True))
        if first:
            SP.pathLength(h)
        return SP, h

    def test_values_measured_on_the_device(self):
        # MEASURED: the emulated Android native gives these for PTS (tools.check_native modules, scratch run)
        SP, h = self.made()
        self.assertEqual(SP.pathLength(h), 27.440017700195312)
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, 0)), (0.0, 0.0, 0.0))
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, 5)), (4.261500835418701, 1.2975471019744873, 2.211867570877075))
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, 100)), (12.0, 4.0, 20.0))
        self.assertEqual(tuple(SP.evaluateOrientationForwardByDistance(h, 17.3, 0, 1, 0)),
                         (0.23269164562225342, 0.39837944507598877, 0.8872138261795044))

    def test_distance_edges_negative_beyond_and_exactly_the_length(self):
        SP, h = self.made()
        total = SP.pathLength(h)
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, -3)), tuple(SP.evaluatePositionXYZByDistance(h, 0)))
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, total)), (12.0, 4.0, 20.0))
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, total + 50)), (12.0, 4.0, 20.0))

    def test_a_fresh_object_has_no_distance_table_so_the_end_point_comes_back(self):
        # MEASURED on the device: toNativePathUnits falls back to float(n) until a control-point update has run
        SP, h = self.made(first=False)
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, 3.0)), (12.0, 4.0, 20.0))
        self.assertNotEqual(tuple(SP.evaluatePositionXYZByDistance(h, 3.0)), (0.0, 0.0, 0.0))

    def test_empty_and_single_waypoint_paths(self):
        SP, h = self.made(pts=[], first=False)
        self.assertEqual(tuple(SP.evaluatePositionXYZByDistance(h, 1.0)), (0.0, 0.0, 0.0))
        self.assertEqual(tuple(SP.evaluateOrientationForwardByDistance(h, 1.0, 0.5, 1.0, 0.25)), (0.5, 1.0, 0.25))
        SP, h = self.made(pts=[[1, 2, 3, 0]], first=False)
        with self.assertRaises(Exception):  # the native updates its control points, which needs two waypoints
            SP.evaluatePositionXYZByDistance(h, 1.0)

    def test_a_zero_length_or_short_tangent_returns_the_input_vector(self):
        SP, h = self.made(pts=[[1, 2, 3, 0] for _ in range(3)])
        self.assertEqual(tuple(SP.evaluateOrientationForwardByDistance(h, 1.0, 0.0, 1.0, 0.0)), (0.0, 1.0, 0.0))
        SP, h = self.made(pts=[[0, 0, 0, 0], [0.001, 0, 0, 0]])
        self.assertEqual(tuple(SP.evaluateOrientationForwardByDistance(h, 0.0005, 0.0, 1.0, 0.0)), (0.0, 1.0, 0.0))

    def test_a_straight_path_faces_along_itself_and_roll_does_not_move_the_forward_axis_of_an_upright_path(self):
        SP, h = self.made(pts=[[0, 0, 0, 0], [0, 0, 10, 0]])
        x, y, z = SP.evaluateOrientationForwardByDistance(h, 4.0, 0.0, 1.0, 0.0)
        self.assertAlmostEqual(z, 1.0, places=5)
        self.assertAlmostEqual(x, 0.0, places=5)
        self.assertAlmostEqual(y, 0.0, places=5)

    def test_every_returned_number_is_a_float32_and_a_mutant_without_rounding_differs(self):
        g = lcg_stream(9)
        mutant = self.runtime(self.host.SMOOTH_NATIVE.replace(
            'local function f32(x) return (unpack("f", pack("f", x))) end', "local function f32(x) return x end"))
        differ = 0
        for i in range(200):
            pts = [[next(g) * 3 for _ in range(3)] + [next(g)] for _ in range(2 + i % 5)]
            SP, h = self.made(pts)
            MS, mh = self.made(pts, lua=mutant)
            d = abs(next(g)) * 8
            for got in (tuple(SP.evaluatePositionXYZByDistance(h, d)), tuple(SP.evaluateOrientationForwardByDistance(h, d, 0, 1, 0))):
                for v in got:
                    self.assertEqual(to_f32(v), v)
            differ += tuple(SP.evaluatePositionXYZByDistance(h, d)) != tuple(MS.evaluatePositionXYZByDistance(mh, d))
        self.assertGreater(differ, 0)

    def test_looped_objects_raise_on_both_evaluations(self):
        SP, h = self.made(first=False)
        SP.setLoop(h, True)
        for name, args in (("evaluatePositionXYZByDistance", (1.0,)), ("evaluateOrientationForwardByDistance", (1.0, 0.0, 1.0, 0.0))):
            with self.assertRaisesRegex(Exception, "looped SmoothPath is not ported"):
                SP[name](h, *args)
