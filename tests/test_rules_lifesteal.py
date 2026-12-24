import unittest

from gamelab.sim import host, rules_lifesteal as L


class Synthetic(unittest.TestCase):
    def test_lifesteal(self):
        self.assertEqual(L.lifesteal(1000, 20, 1.5), 300)
        self.assertIsNone(L.lifesteal(0, 20, 1))
        self.assertIsNone(L.lifesteal(4, 20, 1))  # 0.8 is not above 1
        self.assertIsNone(L.lifesteal(1000, None, 1))


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_hit_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_lifesteal
        lua = check_lifesteal.runtime()
        host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        kinds = [check_lifesteal.replay(c) for c in host.to_py(lua.globals().LS_CALLS)]
        self.assertTrue(kinds)
        self.assertEqual([k for k in kinds if k.startswith("differ")], [])


if __name__ == "__main__":
    unittest.main()
