"""Check the device's native helpers, run under emulation, against the formulas the host uses (SIM-10).

Why: gamelab.sim.native maps the device's library (the Android libigame.so; the iOS UnityFramework is the reference build) into an emulator. `selfcheck`, on the iOS UnityFramework, is step 1's proof that the emulator
runs the game's own pure helpers and agrees with what the host and the hosted Lua compute:

    sample_round_v1                       against floor(v + 0.5 + 1e-8)  (READ IN CODE: LD-6, SIM-7)
    calcDistByCoordinateOddR,
    convertCoordinateOddRToCube,
    convertCoordinateCubeToOddR           against the hosted Lua ed.BattleHexgonUtil functions of the same names

calcDistByCoordinateOddR: the hosted Lua original memoises on key (lo*1000+..)*10000+hi, which collides inside the
game's own coordinate range, so the native is compared with the uncached Lua reference (ConvertCoordinateOddRToCube
on both cells, then CalcDistByCoordinateCube); the memoised original's misses are printed as an informational line.

`modules` (step 2) runs each of the six game `luaopen_*` through the Lua C API shim, prints the module's function count
and non-function fields, then compares the emulated natives with the stand-ins the host installs, N of N each:

    Vector3Util  distanceXYZ sqrDistanceXYZ dotXYZ sqrMagnitude crossY cross   against host.VECTOR3_NATIVE
    BattleHexgonUtil  OddRToBattlePosition BattlePositionToCube BattlePositionToOddR   against host.HEX_NATIVE
    BattleHexgonUtil  CalcDistByCoordinateOddR   against the uncached Lua reference (see above)

Equality is by type and value (integer against float counts as a difference). SetCurrentlyUsedVersion(1) is called
first, as the game does (READ IN CODE: hu_game_base 47465-47467). The fixed collision case (0,1,0,5) then (0,0,10,5)
in one runtime has the same memo key 10005 (READ IN CODE: hu_game_base 47023-47068): the native gives two distances,
the memoised Lua original repeats the first.

Inputs are a fixed linear-congruential sequence (plus exact halves for the rounding), so a run is repeatable. A short
count is reported as it is. Needs the iOS binary for `selfcheck` (GAMELAB_NATIVE_BINARY) and the Android APK for `modules` (GAMELAB_NATIVE_APK; either, or the work folder; `--build` picks) and, for the hex rows,
the decoded hot-update pack (run with GAMELAB_WORK_DIR=../afk-work-hotupdate). Nothing is written.

    .venv/bin/python -m tools.check_native selfcheck
    .venv/bin/python -m tools.check_native modules

`battles` (step 4) replays recorded battles with the device's natives leading (native.load_device(compare=True)), and
beside every call of a Vector3, hex or map native runs the host's side and compares the two: the host's stand-ins
(host.VECTOR3_NATIVE and the host.HEX_NATIVE helpers, five since step 7b), else the game's Lua original. One line per function,
`family.name: equal N of M (classes ...)`, a total (the three `sp.` rows are the native SmoothPath against host.SMOOTH_NATIVE, step 7g), the Quaternion call counts (not compared), the line `native calls with no host side: {global.name: n}`,
the functions that differ in each battle, up to 5 samples per differing function, and
`outcomes equal step 3: K of N`: how many battles end as the recorded outcome, which is what step 3's device run
reproduced for the 34 current battles. Step 5 adds `astar.Search`: each device searcher has a Lua ed.AStarPath twin
(host.ASTAR_NATIVE's open list) and every Search is compared with it, path cell by cell; the map rows gain
`twin N of M` (calls the twins made, kept out of the main columns). The first 200 mismatches per function go to
WORK/native/mismatch/<function>.jsonl (battle label and numbers only; strings are not written).

    .venv/bin/python -m tools.check_native battles <_dn.bin gate streams> [--current-only]

`records` (step 6) plays the stored stage records (tools.records) in host mode and, for those the host does not
reproduce exactly, again in device mode. The store is opened read-only (sqlite `mode=ro`) and nothing is written to it.
`--not-exact-under DIGEST` takes only the records whose `record_checks` row under that engine digest is not `exact`
(all records without it). Verdicts are tools.records' own (`verdict_of`: exact, winner, no, unverifiable, error;
today's version is the store's `max_bt_version`). A host error in either mode is that mode's `error`, and the next
record gets a new runtime. Output: candidates, the host verdict counts, a host-verdict by device-verdict matrix and
`device exact E of N` (N = host non-exact records, error included). A missing store, or a digest with no rows, stops
with exit code 1.

    .venv/bin/python -m tools.check_native records --dir ../afk-work/history --not-exact-under <digest>
"""
import argparse
import math
import sys
from math import floor

from gamelab.sim import host, native

N = 20000
HEX = "__ZN5igame16BattleHexgonUtil"


class Lcg:
    def __init__(self, seed):
        self.state = seed

    def next(self):
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        return self.state >> 11

    def unit(self):  # [0, 1)
        return self.next() / (1 << 53)

    def int_in(self, lo, hi):  # inclusive
        return lo + self.next() % (hi - lo + 1)


def _cube_of(x0, x1):
    return native.s32(x0), native.s32(x0 >> 32), native.s32(x1)


def selfcheck():
    machine = native.Machine(native.Image.load(native.binary_path()))
    lua = host.new_runtime()
    host.load(lua, native_hex=False, native_path=False)  # the Lua originals of the hex helpers
    H = lua.eval("ed.BattleHexgonUtil")
    rng = Lcg(20261208)
    rows = []

    ok = 0
    for i in range(N):
        v = float(i // 2 - 4000) + 0.5 if i < 8000 else (rng.unit() - 0.5) * 200
        if 8000 <= i < 10000:  # just either side of a half, where the 1e-8 decides
            v = rng.int_in(-50, 50) + 0.5 + (rng.unit() - 0.5) * 4e-8
        got = native.s32(machine.call(HEX + "15sample_round_v1Ed", doubles=(v,))[0])
        ok += got == floor(v + 0.5 + 1e-8)
    rows.append(("sample_round_v1", ok))

    # the reference is uncached: the Lua original memoises and its key collides (see the docstring)
    def lua_dist(a, b, c, d):
        return H.CalcDistByCoordinateCube(*H.ConvertCoordinateOddRToCube(a, b), *H.ConvertCoordinateOddRToCube(c, d))

    ok = memo_differs = 0
    for _ in range(N):
        a, b, c, d = (rng.int_in(-40, 40) for _ in range(4))
        got = native.s32(machine.call(HEX + "24calcDistByCoordinateOddREiiii", ints=(a, b, c, d))[0])
        ok += got == lua_dist(a, b, c, d)
        memo_differs += H.CalcDistByCoordinateOddR(a, b, c, d) != got
    rows.append(("calcDistByCoordinateOddR", ok))

    ok = 0
    for _ in range(N):
        col, row = rng.int_in(-40, 40), rng.int_in(-40, 40)
        x0, x1, _d = machine.call(HEX + "27convertCoordinateOddRToCubeEii", ints=(col, row))
        ok += _cube_of(x0, x1) == tuple(H.ConvertCoordinateOddRToCube(col, row))
    rows.append(("convertCoordinateOddRToCube", ok))

    ok = 0
    for _ in range(N):
        x, y = rng.int_in(-40, 40), rng.int_in(-40, 40)
        x0, _x1, _d = machine.call(HEX + "27convertCoordinateCubeToOddREii", ints=(x, y))
        ok += (native.s32(x0), native.s32(x0 >> 32)) == tuple(H.ConvertCoordinateCubeToOddR(x, y))
    rows.append(("convertCoordinateCubeToOddR", ok))

    for name, n in rows:
        print(f"{name}: {n} of {N}")
    print(f"memoised Lua original differs: {memo_differs} of {N}")  # informational, not a pass criterion
    return rows


def _typed(values):
    # the type, the value and, for a float zero, its sign (0.0 == -0.0 in Python, but they are different results)
    return tuple((type(v).__name__, v, math.copysign(1.0, v) if isinstance(v, float) and v == 0 else None)
                 for v in values)


def _made(SP, bare, pts):
    h = SP.create()
    SP.setWaypoints(h, bare.table_from(pts, recursive=True))
    return h


def _smooth_rows(machine, rng):
    """SmoothPath part 1 (SIM-10 step 7d): create, setWaypoints, setLoop and pathLength of the native against
    host.SMOOTH_NATIVE, one fresh native object per case, on a bare runtime (as the host runs it, after VECTOR3_NATIVE)."""
    from lupa import lua54
    bare = lua54.LuaRuntime()
    bare.execute(host.FMA)
    bare.execute(host.VECTOR3_NATIVE)
    bare.execute(host.SMOOTH_NATIVE)
    SP = bare.eval("SmoothPath")
    machine = native.Machine(machine.image, lua=bare)  # the table walks of setWaypoints need a Lua runtime
    nat = machine.module_tables()["SmoothPath"]

    def coord():
        return round((rng.unit() - 0.5) * 120, rng.int_in(0, 3)) if rng.int_in(0, 2) else float(rng.int_in(-60, 60))

    def path(count, roll, flat=False):
        pts = [[coord(), coord(), 0.0 if flat else coord(), roll() if roll else 0.0] for _ in range(count)]
        return pts

    def ways(i, count):
        return (2, 3, 4, 5, 9, 13)[i % 6] if count is None else count

    def run(waypoint_lists, loop=("keep",), twice=False):
        """The native and the stand-in each get setWaypoints (once per list), setLoop and pathLength; the answers."""
        out = []
        for side in ("native", "host"):
            vals = []
            if side == "native":
                h = machine.lua_call(nat["create"], ())[0]
                for lst in waypoint_lists:
                    machine.lua_call(nat["setWaypoints"], (h, bare.table_from(lst, recursive=True)))
                if loop != ("keep",):
                    machine.lua_call(nat["setLoop"], (h, loop[0]))
                for _ in range(2 if twice else 1):
                    vals.append(machine.lua_call(nat["pathLength"], (h,))[0])
            else:
                h = SP.create()
                for lst in waypoint_lists:
                    SP.setWaypoints(h, bare.table_from(lst, recursive=True))
                if loop != ("keep",):
                    SP.setLoop(h, loop[0])
                for _ in range(2 if twice else 1):
                    vals.append(SP.pathLength(h))
            out.append(_typed(vals))
        return out[0] == out[1]

    def roll_of():
        return round((rng.unit() - 0.5) * 6, 2)

    def row(label, n, make, **kw):
        ok = sum(run(*make(i), **kw) if isinstance(make(i), tuple) else run(make(i), **kw) for i in range(n))
        return (f"SmoothPath.pathLength {label}", ok, n)

    def mk_plain(i):
        return [path(ways(i, None), None)]

    def mk_roll(i):
        return [path(ways(i, None), roll_of)]

    def mk_flat(i):
        return [path(ways(i, None), None, flat=True)]

    def mk_dup(i):
        pts = path(ways(i, None), None)
        kind = i % 3
        if kind == 0:  # two equal consecutive waypoints
            pts[1] = list(pts[0])
        elif kind == 1:  # all equal
            pts = [list(pts[0]) for _ in pts]
        else:  # collinear
            a, b = pts[0], pts[-1]
            pts = [[a[k] + (b[k] - a[k]) * j / (len(pts) - 1) for k in range(3)] + [0.0] for j in range(len(pts))]
        return [pts]

    def mk_short(i):  # a table of three numbers, or a non-number entry (read as 0)
        pts = path(ways(i, None), None)
        for p in pts[:2]:
            if i % 2:
                del p[3]
            else:
                p[rng.int_in(0, 3)] = ("abc", True, "2.5", {})[i % 4]
        return [pts]

    def mk_again(i):  # setWaypoints twice on the same object
        return [path(2, None), path(ways(i, None), None)]

    rows = [row("plain", 5000, mk_plain),
            row("roll", 2000, mk_roll),
            row("flat z", 1000, mk_flat),
            row("equal or collinear", 1000, mk_dup),
            row("short or non-number entry", 1000, mk_short),
            row("setWaypoints again", 500, mk_again)]
    for label, loop in (("setLoop(nil)", (None,)), ("setLoop(false)", (False,))):
        rows.append(row(label, 500, mk_plain, loop=loop))
    rows.append(row("pathLength twice", 500, mk_plain, twice=True))
    rows.append(row("13 waypoints", 500, lambda i: [path(13, None)]))

    # --- SIM-10 step 7e: the two evaluations by distance, against the native on fresh objects
    def nan_safe(vals):
        return _typed([("nan" if isinstance(v, float) and v != v else v) for v in vals])

    def attempt(fn):
        try:
            return nan_safe(fn())
        except Exception as exc:  # the native's error() and the stand-in's raise both count as "raised"
            return ("raised",)

    def both(pts, fn, dist, up, first):
        """`first`: call pathLength before the evaluation (builds the distance table); returns (native == host)."""
        lists = [pts] if pts else []
        out = []
        for side in ("native", "host"):
            if side == "native":
                h = machine.lua_call(nat["create"], ())[0]
                for lst in lists:
                    machine.lua_call(nat["setWaypoints"], (h, bare.table_from(lst, recursive=True)))
                call = lambda *a: machine.lua_call(nat[fn], (h, *a))
                plen = lambda: machine.lua_call(nat["pathLength"], (h,))[0]
            else:
                h = SP.create()
                for lst in lists:
                    SP.setWaypoints(h, bare.table_from(lst, recursive=True))
                call = lambda *a: _unpack3(getattr(SP, fn)(h, *a))
                plen = lambda: SP.pathLength(h)
            length = None
            if first:
                try:
                    length = plen()
                except Exception:
                    length = None
            d = dist(length) if callable(dist) else dist
            args = (d,) if fn == "evaluatePositionXYZByDistance" else (d, *up)
            out.append(attempt(lambda: call(*args)))
        return out[0] == out[1]

    def _unpack3(t):
        return list(t) if isinstance(t, tuple) else list(t.values()) if hasattr(t, "values") else [t]

    def dist_of(i):
        kind, r = i % 6, rng.unit()
        if kind == 0:
            return lambda length: 0.0
        if kind == 1:
            return lambda length: -round(r * 30, 2)
        if kind == 2:
            return lambda length: ((length or 0.0) * 1.5 + 1.0)
        if kind == 3:
            return lambda length: (length if length is not None else 5.0)
        if kind == 4:
            return lambda length: (length or 20.0) * r
        return lambda length: round((length or 20.0) * r, 3)

    def up_of(i):
        if i % 3 == 0:
            return (0.0, 1.0, 0.0)
        return tuple(round((rng.unit() - 0.5) * 4, 3) if rng.int_in(0, 3) else float(rng.int_in(-1, 1)) for _ in range(3))

    def evals(fn, label, n, make, **kw):
        ok = sum(both(make(i), fn, dist_of(i), up_of(i), kw.get("first", i % 4 != 3)) for i in range(n))
        return (f"SmoothPath.{fn} {label}", ok, n)

    def mk_zero(i):  # a zero-length path: all waypoints equal
        p = path(1, None)[0]
        return [list(p) for _ in range((2, 3, 4, 9)[i % 4])]

    def mk_small(i):  # a tiny extent, so the tangent can fall under the threshold
        pts = path(ways(i, None), None)
        return [[c * 1e-3 for c in p[:3]] + [0.0] for p in pts]

    def mk_count(count):
        return lambda i: path(count, None)

    for fn in ("evaluatePositionXYZByDistance", "evaluateOrientationForwardByDistance"):
        rows.append(evals(fn, "plain", 20000, mk_plain))
        rows.append(evals(fn, "roll", 5000, mk_roll))
        rows.append(evals(fn, "flat z", 2000, mk_flat))
        rows.append(evals(fn, "equal or collinear", 2000, mk_dup))
        rows.append(evals(fn, "zero-length path", 1000, mk_zero))
        rows.append(evals(fn, "tiny path", 2000, mk_small))
        rows.append(evals(fn, "short or non-number entry", 1000, mk_short))
        rows.append(evals(fn, "no pathLength first", 2000, mk_plain, first=False))
        rows.append(evals(fn, "no waypoints", 200, lambda i: []))
        rows.append(evals(fn, "one waypoint", 500, mk_count(1)))
        rows.append(evals(fn, "two waypoints", 2000, mk_count(2)))
    if host.available():  # informational: the Lua original (ed.SmoothPathLua) on the same kind of input, not a pass criterion
        lua = host.new_runtime()
        host.load(lua, native_path=False)
        lua_length = lua.eval("""function(pts)
          local w = {}
          for i, p in ipairs(pts) do w[i] = ed.SmoothPathWaypoint.New(p[1], p[2], p[3], p[4]) end
          return ed.SmoothPathLua.New(w, false):PathLength()
        end""")
        cases = [mk_plain(i)[0] for i in range(1000)]
        same = sum(lua_length(lua.table_from(c, recursive=True)) == SP.pathLength(_made(SP, bare, c)) for c in cases)
        print(f"SmoothPath.pathLength Lua original (ed.SmoothPathLua, informational): {same} of {len(cases)} equal to the stand-in")
    return rows


def modules_check(build="android"):
    from lupa import lua54
    image = native.Image.load(native.binary_path(build))
    machine = native.Machine(image)
    found = machine.module_tables()
    tables = {}
    print(f"{image.format} library sha256 {image.sha256[:12]}; globals registered: {len(found)}")
    for glob in native.MODULE_CLASSES:
        if glob not in found:
            raise native.NativeError(f"no table for {glob} (found {sorted(found)})")
        table = tables[glob] = found[glob]
        fns = sorted(k for k, v in table.items() if isinstance(v, native.CFunction))
        fields = {k: v for k, v in table.items() if not isinstance(v, native.CFunction)}
        print(f"{glob}: {len(fns)} functions; non-function fields: {fields or 'none'}")

    def call(glob, name, *args):
        return machine.lua_call(tables[glob][name], args)

    call("BattleHexgonUtil", "SetCurrentlyUsedVersion", 1)  # as the game does

    rng = Lcg(20261209)
    rows = []

    # Vector3Util against host.VECTOR3_NATIVE, on a bare runtime (as the host runs it, before the Tolua require)
    bare = lua54.LuaRuntime()
    bare.execute(host.FMA)
    bare.execute(host.VECTOR3_NATIVE)
    V = bare.eval("Vector3Util")

    def point(kind):
        a = [(rng.unit() - 0.5) * 60 for _ in range(3)]
        if kind == 1:  # equal points
            return a + a
        if kind == 2:  # zeros
            z = [0.0 if rng.int_in(0, 1) else (rng.unit() - 0.5) * 60 for _ in range(6)]
            return z
        if kind == 3:  # differences near 1e-5
            return a + [x + (rng.unit() - 0.5) * 4e-5 for x in a]
        return a + [(rng.unit() - 0.5) * 60 for _ in range(3)]

    for name in ("distanceXYZ", "sqrDistanceXYZ", "dotXYZ", "sqrMagnitude", "crossY", "cross"):
        ok = 0
        for i in range(5000):
            args = point(i % 6)
            if name == "sqrMagnitude":
                args = args[:3]
            want = V[name](*args)
            want = want if isinstance(want, tuple) else (want,)
            ok += _typed(machine.lua_call(tables["Vector3Util"][name], args)) == _typed(want)
        rows.append((f"Vector3Util.{name}", ok, 5000))

    # BattleHexgonUtil against host.HEX_NATIVE (installed by host.load) and the uncached Lua reference
    lua = host.new_runtime()
    host.load(lua, native_path=False)
    H = lua.eval("ed.BattleHexgonUtil")
    sizes = (0.75, 1.0, 1.25, 1.5, 2.0, 2.5)

    def want_of(fn, *args):
        w = fn(*args)
        return w if isinstance(w, tuple) else (w,)

    ok = 0
    for _ in range(5000):
        args = (rng.int_in(-30, 30), rng.int_in(-30, 30), sizes[rng.int_in(0, 5)])
        ok += _typed(call("BattleHexgonUtil", "OddRToBattlePosition", *args)) == _typed(want_of(H.OddRToBattlePosition, *args))
    rows.append(("BattleHexgonUtil.OddRToBattlePosition", ok, 5000))

    fixed = [(25.331243689560335, 10.125, 1.5), (0.4330126966736504, -0.7499999851482586, 1.0)]
    for name in ("BattlePositionToCube", "BattlePositionToOddR"):
        ok = 0
        for i in range(5000):
            size = sizes[rng.int_in(0, 5)]
            if i < len(fixed):
                args = fixed[i]
            elif i % 3 == 0:
                args = ((rng.unit() - 0.5) * 120, (rng.unit() - 0.5) * 120, size)
            else:  # a hex centre plus a small or one-hex offset
                cx, cy = H.OddRToBattlePosition(rng.int_in(-30, 30), rng.int_in(-30, 30), size)
                span = size * (0.02 if i % 3 == 1 else 1.2)
                args = (cx + (rng.unit() - 0.5) * span, cy + (rng.unit() - 0.5) * span, size)
            ok += _typed(call("BattleHexgonUtil", name, *args)) == _typed(want_of(getattr(H, name), *args))
        rows.append((f"BattleHexgonUtil.{name}", ok, 5000))

    ok = 0
    for _ in range(5000):
        args = tuple(rng.int_in(-30, 30) for _ in range(4))
        ok += _typed(call("BattleHexgonUtil", "CalcDistByCoordinateOddR", *args)) == _typed(want_of(H.CalcDistByCoordinateOddR, *args))
    rows.append(("BattleHexgonUtil.CalcDistByCoordinateOddR", ok, 5000))

    ok = 0  # integers and integral floats: the native converts, the stand-in must return integers either way
    for i in range(5000):
        args = tuple(rng.int_in(-60, 60) for _ in range(2))
        if i % 2:
            args = tuple(float(a) for a in args)
        ok += _typed(call("BattleHexgonUtil", "ConvertCoordinateCubeToOddR", *args)) == _typed(want_of(H.ConvertCoordinateCubeToOddR, *args))
    rows.append(("BattleHexgonUtil.ConvertCoordinateCubeToOddR", ok, 5000))

    rows.extend(_smooth_rows(machine, rng))

    for name, n, total in rows:
        print(f"{name}: {n} of {total}")

    # the colliding pair in one fresh runtime: same memo key, two distances
    fresh = host.new_runtime()
    host.load(fresh, native_hex=False, native_path=False)
    F = fresh.eval("ed.BattleHexgonUtil")
    first, second = (0, 1, 0, 5), (0, 0, 10, 5)
    n1 = call("BattleHexgonUtil", "CalcDistByCoordinateOddR", *first)[0]
    n2 = call("BattleHexgonUtil", "CalcDistByCoordinateOddR", *second)[0]
    m1, m2 = F.CalcDistByCoordinateOddR(*first), F.CalcDistByCoordinateOddR(*second)
    print(f"collision {first} then {second}: native {n1}, {n2}; memoised original {m1}, {m2}")
    assert n1 != n2 and m1 == m2 == n1, "the colliding case did not behave as the plan says"
    standin = host.new_runtime()
    host.load(standin, native_path=False)
    S = standin.eval("ed.BattleHexgonUtil")
    s1, s2 = S.CalcDistByCoordinateOddR(*first), S.CalcDistByCoordinateOddR(*second)
    print(f"collision stand-in: {s1}, {s2}")
    assert (s1, s2) == (n1, n2), "the stand-in does not give the native's two values"

    # type poisoning: the original memo returns the first caller's types for a cell
    mt = fresh.eval("math.type")
    F.ConvertCoordinateCubeToOddR(1.0, 2.0)
    orig_types = tuple(mt(v) for v in F.ConvertCoordinateCubeToOddR(1, 2))
    nat_types = tuple("integer" if type(v) is int else "float" for v in call("BattleHexgonUtil", "ConvertCoordinateCubeToOddR", 1, 2))
    S.ConvertCoordinateCubeToOddR(1.0, 2.0)
    stand_types = tuple(mt(v) for v in S.ConvertCoordinateCubeToOddR(1, 2))
    print(f"type poisoning, a float call then an integer call of one cell: original {orig_types}; native {nat_types}; stand-in {stand_types}")
    assert orig_types == ("float", "float") and nat_types == stand_types == ("integer", "integer")
    return rows


def merge_reports(reports):
    """Add the (stats, per_battle, samples, counts) of several compare-mode devices together."""
    stats, per, samples, counts = {}, {}, {}, {}
    for st, pb, sm, ct in reports:
        for k, v in st.items():
            into = stats.setdefault(k, dict.fromkeys(native.COMPARE_FIELDS, 0))
            for f, n in v.items():
                into[f] += n
        for lab, t in pb.items():
            for k, n in t.items():
                per.setdefault(lab, {})[k] = per.setdefault(lab, {}).get(k, 0) + n
        for k, v in sm.items():
            samples.setdefault(k, []).extend(v)
        for k, n in ct.items():
            counts[k] = counts.get(k, 0) + n
    return stats, per, samples, counts


def format_row(key, v):
    classes = ", ".join(f"{c} {v[c]}" for c in ("value", "type", "nilfalse", "zero", "draws", "error") if v[c])
    note = f"; {v['early']} early (not compared)" if v["early"] else ""
    twin = f"; twin {v['twin_equal']} of {v['twin_calls']}" if v["twin_calls"] else ""
    return f"{key}: equal {v['equal']} of {v['calls']} ({classes or 'no mismatches'}{note}{twin})"


def battles_check(streams, current_only=False, limit=None):
    import gc
    import json
    from collections import Counter
    from pathlib import Path
    from google.protobuf import message_factory
    from gamelab import hotfix
    from gamelab.paths import ensure_outside_repo, work_dir
    from gamelab.server import codec
    from tools import replay_battles as rb

    if not host.available():
        raise native.NativeError(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    bt_msg_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg"))
    found = [(Path(s), *b) for s in streams for b in rb.battles_in(s, pool, key)]
    versions = Counter(o.btSvrVersion for *_, o in found)
    current = versions.most_common(1)[0][0] if versions else None
    if current_only:
        found = [b for b in found if b[-1].btSvrVersion == current]
    if limit:
        found = found[:limit]
    print(f"{len(found)} recorded battles; btSvrVersion counts {dict(versions)}; current {current}; natives: device, compare")
    playing, with_file = {}, hotfix.versions(work_dir())  # one (runtime, device) for each hotfix mode
    devices, reports, equal, errors, labels = [], [], 0, [], []
    for stream, i, path, d, o in found:
        label = f"#{i} {stream.parent.name}"
        labels.append(label)
        mode = with_file.mode(o.btSvrVersion)
        if mode not in playing:
            lua = host.new_runtime(hotfix=mode)
            playing[mode] = lua, native.load_device(lua, compare=True)
            devices.append(playing[mode][1])
        lua, dev = playing[mode]
        dev.set_label(label)
        try:
            out = host.run(lua, host.lua_shape(rb.battle_msg(bt_msg_cls, d, o)))
            same = rb.outcome_of_engine(out) == rb.outcome_of_proto(o)
            equal += same
            print(f"  {label} mode {d.mode} v{o.btSvrVersion}: {'match' if same else 'differ'}", flush=True)
        except Exception as e:  # a Lua error leaves the engine mid-battle: start a new runtime
            errors.append((label, str(e)[:120]))
            print(f"  {label} mode {d.mode} v{o.btSvrVersion}: error ({str(e)[:120]})", flush=True)
            reports.append(dev.compare_report())
            del playing[mode]
    reports += [dev.compare_report() for _, dev in playing.values()]
    stats, per, samples, counts = merge_reports(reports)
    unregistered = sorted({n for x in devices for n in x.unregistered})
    nohost = Counter()
    for x in devices:
        nohost.update(x.no_host_side())
    log_calls = sum(x.machine.log_calls for x in devices)
    for x in devices:  # release the Lua runtimes before the machines: their finalisers must not reach a freed emulator
        x.close()
    lua = dev = None
    playing.clear()
    gc.collect()
    devices.clear()

    rank = {"vector3": 0, "hex": 1, "map": 2, "sp": 3}
    keys = sorted(stats, key=lambda k: (rank.get(k.split(".")[0], 3), k))
    print()
    for k in keys:
        print(format_row(k, stats[k]))
    tot = Counter()
    for v in stats.values():
        tot.update(v)
    print(f"total: equal {tot['equal']} of {tot['calls']} compared calls over {len(stats)} functions "
          f"({sum(1 for v in stats.values() if v['equal'] != v['calls'])} functions differ; {tot['early']} early)")
    if counts:
        print("not compared (call counts): " + ", ".join(f"{k} {n}" for k, n in sorted(counts.items())))
    print("native calls with no host side: " + str(dict(sorted(nohost.items()))))
    print()
    for lab in labels:
        if lab in per:
            print(f"{lab}: differs in " + ", ".join(f"{k} {n}" for k, n in sorted(per[lab].items())))
    outdir = work_dir("native") / "mismatch"
    ensure_outside_repo(outdir)
    if samples:
        outdir.mkdir(parents=True, exist_ok=True)
    for k, rows in sorted(samples.items()):
        with open(outdir / f"{k}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, sort_keys=True) + "\n")
        print(f"samples {k} ({len(rows)} kept, {outdir / (k + '.jsonl')}):")
        for r in rows[:5]:
            print(f"  {r['label']} {r['class']}: args {r['args']} | device {r['dev']} | host {r['host']} | draws {r['draws']}")
    print()
    print(f"unregistered names the Lua read: {len(unregistered)} {unregistered}; native log calls: {log_calls}")
    for label, msg in errors:
        print(f"error in {label}: {msg}")
    print(f"outcomes equal step 3: {equal} of {len(found)}")
    return stats


def records_check(con, digest, load, play_host, play_device, limit=None, log=print, pack=None):
    """Plan step 6 on an open (read-only) store connection `con`. `load(blob) -> (msg, want_outcome)`;
    `play_host(msg)` and `play_device(msg)` return the engine's output dict or raise; `pack` (`hotfix.Versions`) says which
    records play with the pack's hotfix file, "auto" is then their second argument. Returns a dict with candidates,
    host (verdict counts), matrix {host verdict: {device verdict: n}}, device_exact and non_exact.
    Verdicts come from tools.records.verdict_of; nothing is written."""
    from tools import records
    from tools import replay_battles as rb
    pack = records.of_pack(pack)
    row = con.execute("SELECT value FROM record_meta WHERE key='max_bt_version'").fetchone()
    top = int(row[0]) if row is not None else (con.execute("SELECT MAX(bt_version) FROM records").fetchone()[0] or 0)
    where, args = "", ()
    if digest:
        where = " WHERE r.record_id IN (SELECT record_id FROM record_checks WHERE engine_digest = ? AND verdict != 'exact')"
        args = (digest,)
    rows = con.execute("SELECT r.record_id, r.bt_version, b.data FROM records r JOIN blobs b ON b.sha256 = r.blob"
                       + where + " ORDER BY r.record_id", args).fetchall()
    if limit:
        rows = rows[:limit]
    res = {"candidates": len(rows), "host": dict.fromkeys(records.VERDICTS, 0), "matrix": {}, "device_exact": 0,
           "non_exact": 0}

    def verdict(play, msg, want, same, mode):
        try:
            return records.verdict_of(rb.outcome_of_engine(records.play_of(play, msg, mode)), want, same)
        except Exception:  # play drops its runtime itself: the next record starts a new one
            return "error"

    for n, (rid, ver, blob) in enumerate(rows, 1):
        msg, want = load(blob)
        same = ver == top
        hv = verdict(play_host, msg, want, same, pack.mode(ver))
        res["host"][hv] += 1
        if hv != "exact":
            res["non_exact"] += 1
            dv = verdict(play_device, msg, want, same, pack.mode(ver))
            res["matrix"].setdefault(hv, dict.fromkeys(records.VERDICTS, 0))[dv] += 1
            res["device_exact"] += dv == "exact"
        if n % 25 == 0:
            log(f"  {n} of {len(rows)} played", flush=True)
    return res


def print_records(res):
    from tools import records
    print(f"candidates: {res['candidates']}")
    print("host verdicts: " + ", ".join(f"{v} {res['host'][v]}" for v in records.VERDICTS))
    print(f"host non-exact: {res['non_exact']}")
    print("host verdict by device verdict:")
    print("  " + " " * 14 + "".join(f"{v:>14}" for v in records.VERDICTS))
    for h in records.VERDICTS:
        if h in res["matrix"]:
            print("  " + f"{h:<14}" + "".join(f"{res['matrix'][h][v]:>14}" for v in records.VERDICTS))
    print(f"device exact {res['device_exact']} of {res['non_exact']}")


def records_main(dirpath, digest, limit=None):
    import gc
    import sqlite3
    import time
    from urllib.parse import quote
    from google.protobuf import message_factory
    from gamelab import hotfix
    from gamelab.paths import InsideRepoError, work_dir
    from tools import history
    from tools import replay_battles as rb
    if not host.available():
        print(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        return 1
    try:
        db = history.history_dir(dirpath, cli=True) / "battles.db"
    except InsideRepoError as e:
        print(e)
        return 1
    if not db.is_file():
        print(f"no store at {db}")
        return 1
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        try:
            have = digest is None or con.execute("SELECT COUNT(*) FROM record_checks WHERE engine_digest = ?",
                                                 (digest,)).fetchone()[0]
        except sqlite3.OperationalError as e:
            print(f"the store has no records table set: {e}")
            return 1
        if not have:
            print(f"no record_checks rows under engine digest {digest}")
            return 1
        pool = host.pool()
        get = lambda n: message_factory.GetMessageClass(pool.FindMessageTypeByName(n))  # noqa: E731
        rec_cls, msg_cls = get("msg.BtRecord"), get("msg.BtMsg")

        def load(blob):
            rec = rec_cls.FromString(blob)
            return rb.battle_msg(msg_cls, rec.data, rec.output), rb.outcome_of_proto(rec.output)

        box, devices, by_kind = {}, [], {}

        def player(kind):
            def play(m, mode="off"):
                at = kind, mode
                if at not in box:
                    box[at] = host.new_runtime(hotfix=mode)
                    if kind == "device":
                        by_kind[at] = native.load_device(box[at])
                        devices.append(by_kind[at])
                    else:
                        host.load(box[at])
                try:
                    return host.run(box[at], host.lua_shape(m))
                except Exception:  # a Lua error leaves the engine mid-battle
                    box.pop(at, None)
                    dev = by_kind.pop(at, None)
                    if dev is not None:  # release the failed machine now; the next battle builds a new one
                        gc.collect()
                        dev.close()
                        devices.remove(dev)
                    raise
            return play

        t0 = time.monotonic()
        res = records_check(con, digest, load, player("host"), player("device"), limit,
                            pack=hotfix.versions(work_dir()))
        print_records(res)
        print(f"wall time {time.monotonic() - t0:.0f} s")
        box.clear()  # release the Lua runtimes before the machines
        gc.collect()
        for d in devices:
            d.close()
        devices.clear()
        return 0
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["selfcheck", "modules", "battles", "records"])
    ap.add_argument("streams", nargs="*", help="battles: downstream (_dn.bin) gate streams from tools.pcap_streams")
    ap.add_argument("--current-only", action="store_true", help="battles: only the capture's most common btSvrVersion")
    ap.add_argument("--limit", type=int, help="battles, records: stop after this many battles or records")
    ap.add_argument("--dir", help="records: history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    ap.add_argument("--not-exact-under", metavar="DIGEST",
                    help="records: only records whose row under this engine digest is not exact")
    ap.add_argument("--build", choices=["ios", "android"],
                    help="which binary: modules defaults to android (the APK's libigame.so), selfcheck to ios")
    args = ap.parse_args(argv)
    if args.command == "records":
        build = "android"
    elif args.command == "selfcheck":
        if args.build == "android":
            print("selfcheck stays on the iOS UnityFramework: it calls helpers by their C++ names, "
                  "which the library's .dynsym does not carry")
            return 1
        build = "ios"
    else:
        build = args.build or "android"
    if args.command == "records" and args.build == "ios":
        print("records needs the Android libigame.so (device mode)")
        return 1
    if not native.available(build):
        print(f"no {build} binary at {native.binary_path(build)} (set {'GAMELAB_NATIVE_BINARY' if build == 'ios' else 'GAMELAB_NATIVE_APK'})")
        return 1
    if args.command == "selfcheck":
        selfcheck()
    elif args.command == "records":
        return records_main(args.dir, args.not_exact_under, args.limit)
    elif args.command == "modules":
        modules_check(build)
    else:
        if not args.streams:
            print("battles needs at least one gate stream")
            return 1
        battles_check(args.streams, args.current_only, args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
