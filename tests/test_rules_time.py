import unittest

from gamelab.sim import host, rules_time as T


class Synthetic(unittest.TestCase):
    def test_haste_and_attack_haste(self):
        a = {"HAST": 20, "ATKHAST": 50}
        self.assertEqual(T.haste(T.TICK, a), 0.125 * 1.2)
        gcd, basic, other = T.cooldown_drain(T.TICK, a, last_skill_basic=True)
        self.assertEqual((gcd, basic, other), (0.125 * 1.2 * 1.5, 0.125 * 1.2 * 1.5, 0.125 * 1.2))
        self.assertEqual(T.cooldown_drain(T.TICK, a, last_skill_basic=False)[0], 0.125 * 1.2)
        self.assertEqual(T.cooldown_drain(T.TICK, {}, False), (0.125, 0.125, 0.125))  # missing attributes read as 0


    def test_cooldown_resets(self):
        self.assertEqual(T.init_cd({"InitCD": 4}), 4)
        self.assertEqual(T.init_cd({}), 0)
        inf = {30: 10, 31: 0.5}  # after 10 s, enemy non-basic cooldowns x1.5
        self.assertEqual(T.cast_cd(6, is_player=False, is_basic=False, ticks=79, influence=inf), 6)
        self.assertEqual(T.cast_cd(6, is_player=False, is_basic=False, ticks=80, influence=inf), 9)
        self.assertEqual(T.cast_cd(6, is_player=True, is_basic=False, ticks=80, influence=inf), 6)
        self.assertEqual(T.cast_cd(6, is_player=False, is_basic=True, ticks=80, influence=inf), 6)
        self.assertEqual(T.cast_cd(6, False, False, 80, None), 6)
        self.assertEqual((T.finish_cd(2, True), T.finish_cd(7, True), T.finish_cd(2, False)), (5, 7, 2))


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_update_skill_call_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_cooldowns
        lua = check_cooldowns.runtime()
        out = host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                       seed=battle_seeds(1)[0]))
        calls = host.to_py(lua.globals().CD_CALLS)
        self.assertGreater(len(calls), 0)
        self.assertEqual([check_cooldowns.replay(c) for c in calls if check_cooldowns.replay(c) != "match"], [])
        self.assertEqual(sum(r["battleMs"] for r in out["rounds"]) % 125, 0)


if __name__ == "__main__":
    unittest.main()
