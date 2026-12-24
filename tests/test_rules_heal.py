import unittest

from gamelab.sim import host, rules_heal as H


class Synthetic(unittest.TestCase):
    def test_take_heal_hp(self):
        self.assertEqual(H.take_heal_hp(100, 500, 1.5), 650)  # full heal passed on; SetHp caps it
        self.assertIsNone(H.take_heal_hp(100, 500, 1, unheal=True))
        self.assertIsNone(H.take_heal_hp(100, 500, 1, caster_only_cures_self=True, self_heal=False))
        self.assertEqual(H.take_heal_hp(100, 500, 1, caster_only_cures_self=True, self_heal=True), 600)

    def test_sk_sethp_floor(self):
        # sk's SetHp wrapper: a negative value reaches the default SetHp as 1 while it cannot die
        self.assertEqual(H.take_heal_hp(-100, 50, 1, cant_die=True), 1)
        self.assertEqual(H.take_heal_hp(-100, 50, 1), -50)
        self.assertEqual(H.take_heal_hp(100, 50, 1, cant_die=True), 150)


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_heal_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_heal
        lua = check_heal.runtime()
        for g in (104146, 105087):
            host.run(lua, host.stage(lua, g, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                     seed=battle_seeds(1)[0]))
        kinds = [check_heal.replay(c) for c in host.to_py(lua.globals().HEAL_CALLS)]
        self.assertIn("match", kinds)
        self.assertEqual([k for k in kinds if k.startswith("differ")], [])


if __name__ == "__main__":
    unittest.main()
