"""Synthetic: host.HEX_NATIVE, the native arithmetic of three BattleHexgonUtil helpers (SIM-7). No game files."""
import struct
import unittest
from fractions import Fraction
from math import floor


def f32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


SQ3 = f32(3 ** 0.5)
CQ, CY, CR = f32(3 ** 0.5 / 3), f32(-1 / 3), f32(2 / 3)


def exact_fma(a, b, c):
    return float(Fraction(a) * Fraction(b) + Fraction(c))  # Fraction -> float rounds to nearest even


def rnd(v):
    return floor(v + 0.5 + 1e-8)


def unfused_cube(x, y, size):
    """BattlePositionToCube as the scripts have it (hu_game_base 47129-47160, 46469-46477): double constants, no fused
    multiply-add, and plain rounding to the nearest."""
    return mirror_cube(x, y, size, native=False)


def mirror_cube(x, y, size, native=True, fused=True, eps=True):
    """Python mirror of the native BattlePositionToCube: float32-valued constants, exact fma, doubles elsewhere.
    The switches take one piece away (a mutant); native=False is the script's version."""
    cq, cy, cr = (CQ, CY, CR) if native else (3 ** 0.5 * 0.3333333333333333, -0.3333333333333333, 0.6666666666666666)
    q = (exact_fma(x, cq, y * cy) if fused and native else x * cq + y * cy) / size
    r = (y * cr) / size
    s = -q - r
    f = rnd if (native and eps) else (lambda v: floor(v + 0.5))
    rq, rr, rs = f(q), f(r), f(s)
    dq, dr, ds = abs(rq - q), abs(rr - r), abs(rs - s)
    if dq > dr and dq > ds:
        rq = -rr - rs
    elif dr > ds:
        rr = -rq - rs
    else:
        rs = -rq - rr
    return rq, rr, rs


class HexNative(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        from gamelab.sim import host
        cls.lua = lua54.LuaRuntime()
        cls.lua.execute("""
          ed = {BattleHexgonUtil = {}}
          -- the uncached odd-r conversion (hu_game_base.lua 46840)
          ed.BattleHexgonUtil.ConvertCoordinateCubeToOddR = function(x, y) return x + (y - (y & 1)) // 2, y end
        """)
        cls.lua.execute(host.FMA)
        cls.lua.execute(host.HEX_NATIVE)
        cls.H = cls.lua.eval("ed.BattleHexgonUtil")

    def test_odd_r_uses_float32_sqrt3(self):
        self.assertEqual(SQ3, 1.7320507764816284)
        for col, row, size in [(0, 0, 1.0), (3, 5, 2.5), (7, 2, 1.25), (-2, 3, 0.75)]:
            x, y = self.H.OddRToBattlePosition(col, row, size)
            self.assertEqual(x, size * SQ3 * (col + 0.5 * (row & 1)))
            self.assertEqual(y, size * 1.5 * row)
        x, _ = self.H.OddRToBattlePosition(1, 0, 1.0)
        self.assertNotEqual(x, 3 ** 0.5)

    def test_fma_matches_the_exact_one_on_pseudo_random_inputs(self):
        # MEASURED (1 run): 0 misses in 300,000 inputs of this generator, 0 in the 20,000 here; the Dekker
        # product plus two-sum is not proven correctly rounded, so this asserts the count on these inputs, not a theorem
        state = 12345
        def nxt():  # fixed LCG, uniform in [-8, 8)
            nonlocal state
            state = (state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
            return ((state >> 11) / (1 << 53) - 0.5) * 16
        fma = self.lua.globals().HOST_FMA
        bad = [(a, b, c) for a, b, c in ((nxt(), nxt(), nxt()) for _ in range(20000))
               if fma(a, b, c) != exact_fma(a, b, c)]
        self.assertEqual(bad, [])

    def test_fma_float_arguments_and_the_sign_of_zero(self):
        from math import copysign
        fma, mt = self.lua.globals().HOST_FMA, self.lua.eval("math.type")
        z = fma(-1.0, 0.0, -0.0)
        self.assertEqual((z, copysign(1.0, z)), (0.0, -1.0))
        r = fma(1, 2, 3)
        self.assertEqual((r, mt(r)), (5.0, "float"))
        z = fma(2.0, 3.0, -6.0)  # an exact cancel is +0.0
        self.assertEqual((z, copysign(1.0, z)), (0.0, 1.0))
        z = fma(0.0, 1.0, 0.0)
        self.assertEqual(copysign(1.0, z), 1.0)
        z = fma(-0.0, 1.0, -0.0)
        self.assertEqual(copysign(1.0, z), -1.0)

    def test_fma_old_ending_is_a_mutant(self):
        from gamelab.sim import host
        old = host.FMA.replace("local r = t + e\n  if r == 0 then return s end  -- an exact cancel: s is the sign of the fused result (s + 0.0 would turn -0.0 into +0.0)\n  return s + r",
                               "return s + (t + e)")
        self.assertNotEqual(old, host.FMA)
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute(old)
        from math import copysign
        self.assertEqual(copysign(1.0, lua.globals().HOST_FMA(-1.0, 0.0, -0.0)), 1.0)  # the old ending loses the sign

    def test_cube_hand_picked_points(self):
        pts = [(0.0, 0.0, 1.0), (1.7320507764816284, 0.0, 1.0), (2.5, 4.5, 1.0), (-3.3, 7.1, 1.5), (10.0, -6.0, 2.0)]
        for x, y, size in pts:
            self.assertEqual(tuple(self.H.BattlePositionToCube(x, y, size)), mirror_cube(x, y, size), (x, y, size))
            q, r, s = self.H.BattlePositionToCube(x, y, size)
            self.assertEqual(q + r + s, 0)

    # Points found by a deterministic search (exact Fraction fma, float32 constants) where the pieces of the native
    # arithmetic decide the cube; each is asserted against the native result and shown to differ from the mutant.
    def test_float32_constants_move_a_coordinate_across_a_half(self):
        # found by scanning x in ulps around a rounding boundary of q: with the Lua original's double constants q or r
        # falls on the other side of a half than with the float32 ones, so the cube moves by one hex
        x, y, size = 25.331243689560335, 10.125, 1.5
        self.assertEqual(tuple(self.H.BattlePositionToCube(x, y, size)), (7, 5, -12))
        self.assertEqual(unfused_cube(x, y, size), (8, 4, -12))
        self.assertEqual(mirror_cube(x, y, size), (7, 5, -12))

    def test_epsilon_changes_the_cube_where_two_axes_sit_just_below_a_half(self):
        # q = 0.499999995 and r = -0.500000005 both sit within 1e-8 below a half: floor(v + 0.5 + 1e-8) rounds both
        # up, floor(v + 0.5) does not; the fix-up recomputes only the axis farthest from its integer, so the two
        # roundings give different cubes, (1, -1, 0) against (0, 0, 0)
        x, y, size = 0.4330126966736504, -0.7499999851482586, 1.0
        self.assertEqual(tuple(self.H.BattlePositionToCube(x, y, size)), (1, -1, 0))
        self.assertEqual(mirror_cube(x, y, size, eps=False), (0, 0, 0))
        self.assertEqual(unfused_cube(x, y, size), (0, 0, 0))

    def test_native_rounding_takes_a_value_just_below_a_half_up(self):
        self.assertEqual(rnd(0.5), 1)
        self.assertEqual(floor(0.5 - 5e-9 + 0.5), 0)  # the Lua original's rule
        self.assertEqual(rnd(0.5 - 5e-9), 1)

    def test_odd_r_is_integer_typed(self):
        col, row = self.H.BattlePositionToOddR(2.5, 4.5, 1.0)
        q, r, _ = mirror_cube(2.5, 4.5, 1.0)
        self.assertEqual((col, row), (q + (r >> 1), r))
        self.assertTrue(self.lua.eval("math.type")(col) == "integer" and self.lua.eval("math.type")(row) == "integer")

    def test_cube_to_odd_r_is_floor_half_row_and_integer(self):
        mt = self.lua.eval("math.type")
        for r in range(-5, 6):
            q, rr = self.H.ConvertCoordinateCubeToOddR(2, r)
            self.assertEqual((q, rr), (2 + r // 2, r))
            self.assertEqual((mt(q), mt(rr)), ("integer", "integer"))
        a, b = self.H.ConvertCoordinateCubeToOddR(3.0, 4.0)
        self.assertEqual((a, b, mt(a), mt(b)), (5, 4, "integer", "integer"))
        with self.assertRaises(Exception) as cm:
            self.H.ConvertCoordinateCubeToOddR(1.5, 2)
        self.assertIn("no integer representation", str(cm.exception))

    def test_dist_is_uncached_symmetric_and_handles_negative_rows(self):
        D = self.H.CalcDistByCoordinateOddR
        self.assertEqual(D(0, 1, 0, 5), 4)  # the memo key of these two collides in the Lua original
        self.assertEqual(D(0, 0, 10, 5), 13)
        pts = [(0, 0, 0, 0), (3, -4, -2, 5), (-3, -1, 4, -6), (1, 2, 3, 4)]
        for a, b, c, d in pts:
            self.assertEqual(D(a, b, c, d), D(c, d, a, b))
        self.assertEqual(D(2, -3, 2, -3), 0)

        def cube(c, r):
            return c - (r - (r & 1)) // 2, r
        def ref(a, b, c, d):
            q1, r1 = cube(a, b)
            q2, r2 = cube(c, d)
            return max(abs(q1 - q2), abs(r1 - r2), abs(q1 + r1 - q2 - r2))
        for a, b, c, d in pts:
            self.assertEqual(D(a, b, c, d), ref(a, b, c, d))
        self.assertEqual(self.lua.eval("math.type")(D(3.0, 1.0, 0.0, 0.0)), "integer")

    def test_battle_position_to_odd_r_still_returns_integers_after_the_standin(self):
        mt = self.lua.eval("math.type")
        c, r = self.H.BattlePositionToOddR(2.5, 4.5, 1.0)
        self.assertEqual((mt(c), mt(r)), ("integer", "integer"))

    def test_hex_capture_repoints_once_and_raises_otherwise(self):
        from lupa import lua54
        from gamelab.sim import host
        lua = lua54.LuaRuntime()
        lua.execute("""
          orig = function() return 'orig' end
          ed = {BattleHexgonUtil = {ConvertCoordinateCubeToOddR = function() return 'new' end}}
          ed.edcCubeToHex = (function() local o = orig; return function() return o() end end)()
        """)
        lua.execute(host.HEX_CAPTURE)(lua.globals().orig)
        self.assertEqual(lua.eval("ed.edcCubeToHex()"), "new")
        with self.assertRaises(Exception) as cm:  # nothing captures it any more
            lua.execute(host.HEX_CAPTURE)(lua.globals().orig)
        self.assertIn("found 0", str(cm.exception))
        lua.execute("ed.edcCubeToHex = nil")
        with self.assertRaises(Exception) as cm:
            lua.execute(host.HEX_CAPTURE)(lua.globals().orig)
        self.assertIn("no ed.edcCubeToHex", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
