import unittest

from gamelab.sim import host


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class TurnOrder(unittest.TestCase):
    def test_units_update_in_list_order(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_turn_order
        lua = check_turn_order.runtime()
        host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        c = check_turn_order.counts(lua)
        self.assertGreater(c["multi"], 0)
        self.assertEqual(c["bad"], 0)


if __name__ == "__main__":
    unittest.main()
