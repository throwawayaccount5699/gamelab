import unittest

from gamelab.sim import host


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class BattleEnds(unittest.TestCase):
    def test_a_won_battle_ends_with_the_enemy_wiped_out(self):
        from tools import battle_ends
        lua = battle_ends.runtime()
        victory = dict(host._enums()[".enumx.BattleResult"])["BattleResult_Victory"]
        out = host.run(lua, host.stage(lua, 200201, [{"tid": 1, "level": 100, "quality": 4}], seed=battle_ends.SEEDS[0]))
        self.assertEqual(battle_ends.classify(lua, out), (victory, victory, True, False, False))


if __name__ == "__main__":
    unittest.main()
