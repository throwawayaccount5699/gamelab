import unittest

from gamelab.sim import host, rules_dodge as D


def draws(*rs):
    return iter(rs).__next__


class Synthetic(unittest.TestCase):
    def test_unit_dodges(self):
        self.assertTrue(D.unit_dodges(30, 10, draws(0.19)))  # p = 0.2
        self.assertFalse(D.unit_dodges(30, 10, draws(0.2)))  # strictly below
        self.assertFalse(D.unit_dodges(10, 30, draws(0.0)))  # p floored at 0, still one draw
        self.assertFalse(D.unit_dodges(90, 0, draws(), no_dodge=True))  # NoDodge: no draw at all

    def test_skill_dodged(self):
        never = lambda: self.fail("must not ask the target")  # noqa: E731
        self.assertFalse(D.skill_dodged(0, "ATK", True, False, never))
        self.assertFalse(D.skill_dodged(1, "ATK", False, False, never))
        self.assertTrue(D.skill_dodged(1, "ATK", True, True, never))  # blinded caster always misses
        self.assertTrue(D.skill_dodged(1, "ATK", True, False, lambda: True))


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_dodge_check_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_dodge
        lua = check_dodge.runtime()
        host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        kinds = [check_dodge.replay(c) for c in host.to_py(lua.globals().DODGE_CALLS)]
        self.assertIn("match", kinds)
        self.assertEqual([k for k in kinds if k != "match"], [])


if __name__ == "__main__":
    unittest.main()
