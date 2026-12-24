import unittest

from gamelab.sim import host, rules_stagger as S


class Synthetic(unittest.TestCase):
    def test_threshold(self):
        self.assertEqual(S.threshold(None, 0), 0.16)
        self.assertEqual(S.threshold(25, 0), 0.25)  # ThumpCondition is a percentage
        self.assertEqual(S.threshold(0, 2), 0.16 + 0.07)  # not positive: the default
        with self.assertRaises(S.Unsupported):
            S.threshold(25, 0, influence_id=3)

    def test_staggers(self):
        self.assertTrue(S.staggers(200, 1000, None, 0))  # 0.2 > 0.16
        self.assertFalse(S.staggers(160, 1000, None, 0))  # must exceed
        self.assertFalse(S.staggers(500, 1000, None, 0, uncontrollable=True))
        self.assertFalse(S.staggers(500, 1000, None, 0, multi_damaged=True))
        self.assertFalse(S.staggers(500, 1000, None, 0, birth_or_fall=True))


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_check_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_stagger
        lua = check_stagger.runtime()
        for g in (102105, 104146):
            host.run(lua, host.stage(lua, g, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                     seed=battle_seeds(1)[0]))
        kinds = [check_stagger.replay(c) for c in host.to_py(lua.globals().TH_CALLS)]
        self.assertIn("match", kinds)
        self.assertEqual([k for k in kinds if k != "match"], [])


if __name__ == "__main__":
    unittest.main()
