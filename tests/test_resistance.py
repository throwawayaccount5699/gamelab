import unittest

from gamelab.sim import host


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class Resistance(unittest.TestCase):
    def test_unit_resistance_never_resists(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_resistance
        lua = check_resistance.runtime()
        for g in (102105, 102180):
            host.run(lua, host.stage(lua, g, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                     seed=battle_seeds(1)[0]))
        c = check_resistance.counts(lua)
        self.assertGreater(c["calls"], 0)
        self.assertEqual((c["resisted"], c["draws"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
