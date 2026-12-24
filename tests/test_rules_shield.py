import unittest

from gamelab.sim import host, rules_shield as S


class Synthetic(unittest.TestCase):
    def test_change_shield(self):
        self.assertEqual(S.change_shield(100, False, 0, 0, 1.5, 0, 0), (150, 150, 150))
        self.assertEqual(S.change_shield(100, False, 0, 0, 1, 50, 20), (180, 180, 180))  # 1.5 * 1.2
        self.assertEqual(S.change_shield(100, True, 50, 120, 1, 0, 0), (120, 120, 70))  # capped at shield_max
        self.assertEqual(S.change_shield(-100, False, 30, 30, 1, 0, 0), (1, 1, -29))  # floor at 1 before scaling
        self.assertIsNone(S.change_shield(100, False, 0, 0, 1, 0, 0, unshield=True))
        self.assertEqual(S.change_shield(0, False, 0.5, 0.5, 1, 0, 0), (1, 1, 0.5))  # 0 is a change: floor to 1
        self.assertIsNone(S.change_shield(None, False, 0.5, 0.5, 1, 0, 0))
        self.assertIsNone(S.change_shield(100, False, 0, 0, 1, 0, 0, has_type=False))
        self.assertEqual(S.change_shield(100, False, 0, 0, 1, 2000, 0)[2], 1000)  # factor clamped at 10


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_change_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_shield_gain
        lua = check_shield_gain.runtime()
        for g in (102105, 104146, 105087):
            host.run(lua, host.stage(lua, g, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 16)][:5],
                                     seed=battle_seeds(1)[0]))
        kinds = [check_shield_gain.replay(c) for c in host.to_py(lua.globals().SHIELD_CALLS)]
        self.assertEqual([k for k in kinds if k.startswith("differ")], [])


if __name__ == "__main__":
    unittest.main()
