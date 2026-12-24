import json
import unittest
from pathlib import Path

from gamelab.sim.engine import PlaceholderRules, run_battle, units_from_json
from gamelab.sim.rng import CANDIDATES, DotNetRandom, EdRand, UnityXorshift128, f32

FIXTURE = Path(__file__).parent / "fixtures" / "battle_example.json"


def battle(rng_name="dotnet", reverse=False):
    spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
    units = units_from_json(spec["units"])
    if reverse:
        units.reverse()
    return run_battle(units, CANDIDATES[rng_name](spec["seed"]), PlaceholderRules(), spec["max_turns"])


class Determinism(unittest.TestCase):
    def test_same_input_same_digest(self):
        for name in CANDIDATES:
            a, b = battle(name), battle(name)
            self.assertEqual(a.digest, b.digest)
            self.assertIn(a.winner, (0, 1))

    def test_input_order_does_not_matter(self):
        self.assertEqual(battle().digest, battle(reverse=True).digest)

    def test_generators_differ(self):
        self.assertNotEqual(battle("dotnet").digest, battle("unity").digest)


class Generators(unittest.TestCase):
    def test_streams_repeat_per_seed_and_stay_in_range(self):
        for cls in (DotNetRandom, UnityXorshift128):
            a, b = cls(42), cls(42)
            xs = [a.range_int(10, 20) for _ in range(1000)]
            self.assertEqual(xs, [b.range_int(10, 20) for _ in range(1000)])
            self.assertTrue(all(10 <= x < 20 for x in xs))
            self.assertEqual(set(xs), set(range(10, 20)))
            v = [cls(7).value() for _ in range(3)]
            self.assertTrue(all(0.0 <= x <= 1.0 for x in v))

    def test_dotnet_matches_published_values(self):
        # new System.Random(0).Next() x3 on .NET Framework / Mono / IL2CPP (the legacy seeded algorithm)
        r = DotNetRandom(0)
        self.assertEqual([r.next_int() for _ in range(3)], [1559595546, 1755192844, 1649316166])

    def test_dotnet_extreme_seeds(self):
        for seed in (0, -1, 2**31 - 1, -(2**31)):
            self.assertTrue(0 <= DotNetRandom(seed).next_int() < 2**31 - 1)

    def test_f32_rounds(self):
        self.assertEqual(f32(0.1), 0.10000000149011612)


class EdRandTest(unittest.TestCase):
    def test_vectors_and_zero_seed(self):
        r = EdRand(20261130)
        self.assertEqual([r.value() for _ in range(4)],
                         [0.3575758730633619, 0.9220032881625705, 0.5191458222622389, 0.013682010578289008])
        self.assertEqual(EdRand(0).seed, 1)
        self.assertEqual(EdRand(None).value(), EdRand(1).value())

    def test_same_draws_as_lua_5_4(self):
        # the algorithm as read in the game's code, run in a real Lua 5.4 VM: int64 wrap first, then doubles
        from lupa import lua54
        lua = lua54.LuaRuntime()
        draws = lua.eval("""function(seed, n)
          local M, s, out = 4.240255675E9, seed, {}
          if not s or s == 0 then s = 1 end
          for i = 1, n do s = math.abs(s * s) % M; out[i] = s / M end
          return out end""")
        for seed in (20261130, 7, -5, 2**32 + 12345, 3037000500, 2**62 + 1, 123456789012345, 0.5):
            r = EdRand(seed)
            t = draws(seed, 100)  # read by index: Lua's next() order is unspecified
            self.assertEqual([t[i] for i in range(1, 101)], [r.value() for _ in range(100)], seed)


if __name__ == "__main__":
    unittest.main()


class BattleSeeds(unittest.TestCase):
    def test_spread_distinct_and_never_degenerate(self):
        from gamelab.sim.rng import EdRand, battle_seeds
        seeds = battle_seeds(200)
        self.assertEqual(seeds, battle_seeds(200))  # same every run
        self.assertEqual(len(set(seeds)), 200)
        self.assertTrue(all(1 < s < 2**32 for s in seeds))
        self.assertEqual([EdRand(s).value() for s in (0, 1)], [1 / EdRand.M] * 2)  # why 0 and 1 are excluded
        first = [EdRand(s).value() for s in seeds]
        self.assertGreater(min(first), 1e-6)  # no near-zero start, unlike seeds 2, 3, ...
