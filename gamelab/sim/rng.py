"""The game's battle random number generator (EdRand), other candidate generators, and float32 arithmetic.

EdRand is the game's own: `ed.srand` / `ed.rand` in the battle Lua (LD-5, iOS 1.8.21). READ IN CODE: decompiled
`Src/game_base.luae`, unluac lines 37826-37880 (`btSeedModer`, `random_seed`, `rand`, `srand`). The battle calls
`ed.srand(seed)` with the seed from the server's battle message before it starts (IMPORTED, the other group's
analysis/engine_host_spike.md). Draws are floats in [0, 1); callers map them, so EdRand offers only value().

The other generators below are CANDIDATES from published definitions, kept for comparison; none is used by the
battle code as far as LD-5 found.

- DotNetRandom: System.Random seeded with an int. In IL2CPP builds this is the classic Knuth subtractive generator
  from the .NET Framework reference source (Random.cs). READ IN CODE: referencesource.microsoft.com, Random.cs.
- UnityXorshift128: UnityEngine.Random after InitState(seed). Unity documents it as Xorshift128. The seeding
  constant (1812433253) and the float mapping below are the widely reported reimplementation. ASSUMED until it is
  compared with the engine.
- Lua math.random (xoshiro256** in 5.4) is used by the game's non-battle helpers (`ed.getRandom`), not by `ed.rand`.

The candidates share next_u32() / range_int() / value(); EdRand has value() only.
"""
import struct

U32 = 0xFFFFFFFF


def f32(x):
    """Round a Python float (double) to IEEE float32, as C# `float` arithmetic does after each operation.

    shortcut: rounding after each operation is exact only for +, -, *, / of float32 inputs (double rounding is
    harmless for those). If the game uses Mathf/transcendental functions or fixed point, see LD-6.
    """
    return struct.unpack("<f", struct.pack("<f", x))[0]


class EdRand:
    """`ed.rand`: seed = |seed * seed| % M, then return seed / M, with M = 4240255675.0 (`btSeedModer`).

    In Lua 5.4 the first square of an integer seed is an int64 multiply that wraps; `% M` then gives a float, so
    every later square is a double. Python reproduces both: the wrap by hand, the doubles natively. A square is
    never the minimum int64 (its power of two would be odd), so `abs` cannot meet Lua's one difference there.
    Checked against a real Lua 5.4 VM in tests/test_sim.py.
    """
    M = 4240255675.0

    def __init__(self, seed=None):
        self.srand(seed)

    def srand(self, seed):
        self.seed = seed if seed else 1  # `ed.srand(nil or 0)` logs an error and uses 1

    def value(self):
        sq = self.seed * self.seed
        if isinstance(sq, int):
            sq = (sq + 2**63) % 2**64 - 2**63  # int64 wraparound
        self.seed = abs(sq) % self.M
        return self.seed / self.M


def battle_seeds(n):
    """n battle seeds for checks and the optimizer: spread over the uint32 range like the server's
    (`msg.BtData.seed`), the same every run, never 0 or 1.

    Why not 1..n: `ed.rand` squares its seed, so 0 and 1 are fixed points (every draw is 1/M) and a small seed gives
    draws near 0 until its square passes M (MEASURED with EdRand: seed 2 draws 9.4e-10, 3.8e-09, 6.0e-08, 1.5e-05).
    Battles on such seeds crit on nearly every early hit. Seed i = 2654435761 * i mod 2**32 (Knuth's multiplicative
    hash), i = 1, 2, ...; values below 2 are skipped (none occur for i < 2**32)."""
    out, i = [], 1
    while len(out) < n:
        s = (2654435761 * i) % 2**32
        if s > 1:
            out.append(s)
        i += 1
    return out


class DotNetRandom:
    MBIG = 2147483647
    MSEED = 161803398

    def __init__(self, seed):
        seed = int(seed)
        subtraction = 2147483647 if seed == -2147483648 else abs(seed)
        mj = self.MSEED - subtraction
        sa = [0] * 56
        sa[55] = mj
        mk = 1
        for i in range(1, 55):
            ii = (21 * i) % 55
            sa[ii] = mk
            mk = mj - mk
            if mk < 0:
                mk += self.MBIG
            mj = sa[ii]
        for _ in range(4):
            for i in range(1, 56):
                sa[i] -= sa[1 + (i + 30) % 55]
                if sa[i] < 0:
                    sa[i] += self.MBIG
        self._sa, self._inext, self._inextp = sa, 0, 21

    def _sample_int(self):
        inext = self._inext + 1
        if inext >= 56:
            inext = 1
        inextp = self._inextp + 1
        if inextp >= 56:
            inextp = 1
        ret = self._sa[inext] - self._sa[inextp]
        if ret == self.MBIG:
            ret -= 1
        if ret < 0:
            ret += self.MBIG
        self._sa[inext] = ret
        self._inext, self._inextp = inext, inextp
        return ret

    def next_int(self):
        """Random.Next(): 0 <= n < int.MaxValue."""
        return self._sample_int()

    def next_u32(self):
        return self._sample_int()

    def value(self):
        """Random.NextDouble()."""
        return self._sample_int() * (1.0 / self.MBIG)

    def range_int(self, lo, hi):
        """Random.Next(lo, hi), hi exclusive, for ranges up to int.MaxValue."""
        if hi <= lo:
            return lo
        return int(self.value() * (hi - lo)) + lo


class UnityXorshift128:
    def __init__(self, seed):
        x = seed & U32
        y = (x * 1812433253 + 1) & U32
        z = (y * 1812433253 + 1) & U32
        w = (z * 1812433253 + 1) & U32
        self._s = [x, y, z, w]

    def next_u32(self):
        x, y, z, w = self._s
        t = (x ^ (x << 11)) & U32
        new_w = (w ^ (w >> 19) ^ t ^ (t >> 8)) & U32
        self._s = [y, z, w, new_w]
        return new_w

    def value(self):
        """Random.value: float32 in [0, 1]. ASSUMED mapping (23 low bits over 2^23 - 1)."""
        return f32((self.next_u32() & 0x7FFFFF) / 8388607.0)

    def range_int(self, lo, hi):
        """Random.Range(int lo, int hi), hi exclusive. ASSUMED: lo + next % (hi - lo)."""
        if hi <= lo:
            return lo
        return lo + self.next_u32() % (hi - lo)


CANDIDATES = {"dotnet": DotNetRandom, "unity": UnityXorshift128}
