import unittest

from gamelab.sim import host


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class CheckSim(unittest.TestCase):
    def test_all_recorders_together_one_battle(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_sim
        lua = check_sim.runtime()
        check_sim.fresh_tables(lua)
        host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        g, seen, bad = lua.globals(), set(), []
        for name, replay, label in check_sim.TABLES:
            for c in host.to_py(g[name]):
                seen.add(name)
                k = check_sim.kind_of(replay(c))
                if k == "differ":
                    bad.append((label(c), replay(c)))
        self.assertEqual(bad, [])
        self.assertTrue({"HITS", "CD_CALLS", "DODGE_CALLS", "POWER_CALLS"} <= seen)
        res, order = check_sim.counters(lua)
        self.assertEqual((res["resisted"], order["bad"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
