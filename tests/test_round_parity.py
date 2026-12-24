import unittest

from gamelab.sim import host


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class RoundParity(unittest.TestCase):
    def test_device_rounding_reaches_the_injected_helpers_and_changes_nothing_here(self):
        from gamelab.sim.rng import battle_seeds
        from tools import round_parity
        team = [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)]
        a, b = round_parity.runtime(False), round_parity.runtime(True)
        seed = battle_seeds(1)[0]
        self.assertEqual(host.run(a, host.stage(a, 102105, team, seed=seed)),
                         host.run(b, host.stage(b, 102105, team, seed=seed)))
        # the tool loads the Lua originals (native_hex=False, SIM-7), so the injected helpers do call CubeRound and
        # the device rounding is reached; on this battle it changes nothing
        self.assertGreater(b.globals().V1_CALLS, 0)
        self.assertEqual(b.globals().V1_CHANGED, 0)


if __name__ == "__main__":
    unittest.main()
