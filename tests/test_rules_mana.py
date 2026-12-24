import unittest

from gamelab.sim import host, rules_mana as M

CASTER = {"camp": 1, "ATK": 1000, "MpD": 0}
VICTIM = {"camp": -1, "addMpCoef": 1, "victim_mp_coef": 1, "MpP": 0, "AllMpRatio": 0, "VictimMpRatio": 0}


class Synthetic(unittest.TestCase):
    def test_victim_gain(self):
        self.assertEqual(M.victim_gain(500, {"VictimMP": 1}, CASTER, VICTIM, {}), 0.5 * 32.5)
        self.assertEqual(M.victim_gain(9000, {"VictimMP": 1}, CASTER, VICTIM, {}), 4 * 32.5)  # capped at 4x
        self.assertIsNone(M.victim_gain(500, {"VictimMP": 0}, CASTER, VICTIM, {}))
        same = dict(VICTIM, camp=1)
        self.assertIsNone(M.victim_gain(500, {"VictimMP": 1}, CASTER, same, {"nonrandom": True}))
        rich = dict(VICTIM, MpP=300)  # MpP - MpD capped at +1.25
        self.assertEqual(M.victim_gain(1000, {"VictimMP": 1}, CASTER, rich, {}), 32.5 * 2.25)
        self.assertIsNone(M.victim_gain(500, {"VictimMP": 1}, CASTER, dict(VICTIM, alive=False), {}))  # dead: nothing
        with self.assertRaises(M.Unsupported):
            M.victim_gain(500, {"VictimMP": 1}, dict(CASTER, modeLevelSuppressCoef=1), VICTIM, {})

    def test_take_mp(self):
        self.assertEqual(M.take_mp(100, {"AllMpRatio": 0.5}, 1.2, 1), 100 * 1.5 * 1.2)
        self.assertEqual(M.take_mp(100, {"AllMpRatio": -3}, 1.2, 1), 0)  # ratio floored at -1
        self.assertEqual(M.take_mp(100, {}, 1.2, 511213), 100)  # groups 511211-511215 ignore the support coef
        self.assertIsNone(M.take_mp(-50, {}, 1, 1, uncontrollable=True, from_other=True))
        self.assertEqual(M.take_mp(-50, {}, 1, 1, uncontrollable=True, from_other=False), -50)

    def test_cast_cost(self):
        self.assertEqual(M.cast_cost(1000, 1000), 0)

    def test_own_set_mp(self):
        self.assertEqual(M.own_set_mp("", 12.5), 12.5)
        self.assertEqual(M.own_set_mp("zero", 12.5), 0)  # the nine hero scripts pass 0 whatever the value
        self.assertIsNone(M.own_set_mp("none", 12.5))  # an empty SetMp never reaches the default

    def test_replay_ported_setmp(self):
        from tools import check_mana
        zero = {"kind": "victim", "lost": 500, "VictimMP": 1, "caster": CASTER, "victim": VICTIM, "ctx": {}, "alive": True,
                "own_setmp": True, "ported": "zero", "mp_at": 10, "arg": 0}
        self.assertEqual(check_mana.replay(zero), "match")
        self.assertTrue(check_mana.replay(dict(zero, ported="")).startswith("skipped"))
        self.assertTrue(check_mana.replay(dict(zero, arg=26.25)).startswith("differ"))
        cast = {"kind": "cast", "cost": 100, "own_setmp": True, "ported": "none"}
        self.assertEqual(check_mana.replay(cast), "match")
        self.assertTrue(check_mana.replay(dict(cast, mp_at=100, arg=0)).startswith("differ"))
        check_mana.MUTATE = True  # stripping the port makes the same calls differ
        try:
            self.assertTrue(check_mana.replay(zero).startswith("differ"))
            self.assertTrue(check_mana.replay(cast).startswith("differ"))
        finally:
            check_mana.MUTATE = False


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_call_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_mana
        lua = check_mana.runtime()
        host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        kinds = [check_mana.replay(c) for c in host.to_py(lua.globals().MANA_CALLS)]
        self.assertIn("match", kinds)
        self.assertEqual([k for k in kinds if k.startswith("differ")], [])


if __name__ == "__main__":
    unittest.main()
