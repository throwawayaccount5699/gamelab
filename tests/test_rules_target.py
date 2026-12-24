import unittest

from gamelab.sim import host, rules_target as T


class Synthetic(unittest.TestCase):
    def test_oddr_distance(self):
        self.assertEqual(T.oddr_distance(0, 0, 0, 0), 0)
        self.assertEqual(T.oddr_distance(0, 0, 1, 0), 1)
        self.assertEqual(T.oddr_distance(0, 0, 0, 1), 1)  # odd row shifted right: (0,1) touches (0,0)
        self.assertEqual(T.oddr_distance(0, 0, 3, 0), 3)
        self.assertEqual(T.oddr_distance(2, 2, 0, 0), T.oddr_distance(0, 0, 2, 2))

    def test_scores(self):
        far = {"pos": (4, 0), "extra": [(1, 0)], "hp": 50, "attribs": {"HP": 200}}
        self.assertEqual(T.score("nearest", far, (0, 0)), -1)  # the closest covered hex counts
        self.assertEqual(T.score("farthest", far, (0, 0)), 4)
        self.assertEqual(T.score("current_target", far, (0, 0), is_ai_target=True), 999)
        self.assertEqual((T.score("maxhp", far, None), T.score("weakest", far, None)), (50, -0.25))
        self.assertEqual(T.score("target", far, None), 0)
        with self.assertRaises(KeyError):
            T.score("maxatk", far, None)


    def test_more_selectors(self):
        u = {"pos": (0, 0), "hp": 50, "attribs": {"HP": 200, "ARM": 30, "ATK": 70}, "mp": 400, "gs": None,
             "level": 90, "cube": (1, 2, -3), "start": (2, 3), "dmg_done": 10, "heal_done": 5, "dmg_taken": 7}
        self.assertEqual(T.score("strongest", u, None), 0.25)
        self.assertEqual((T.score("minhp", u, None), T.score("maxmp", u, None), T.score("minmp", u, None)), (-50, 400, -400))
        self.assertEqual((T.score("maxdef", u, None), T.score("minatk", u, None)), (30, -70))
        self.assertEqual((T.score("maxgs", u, None), T.score("mings", u, None)), (90, -90))  # gs missing: level
        self.assertEqual(T.score("maxgs", dict(u, gs=0), None), 0)  # a GS of 0 is kept (true in Lua)
        self.assertEqual((T.score("maxdmg", u, None), T.score("maxheal", u, None), T.score("minbeardmg", u, None)),
                         (10, 5, -7))
        self.assertEqual(T.score("selffirst", u, None, is_caster=True), 100)
        self.assertEqual(T.score("front", u, None, caster_camp=-1), (2 - -3) * -1 + 9999)
        self.assertEqual(T.score("back", u, None, caster_camp=1), (-3 - 2) + 9999)
        _, y, z = T.oddr_to_cube(2, 3)
        self.assertEqual(T.score("front_start", u, None, caster_camp=1), y - z + y * 0.01 + 9999)
        self.assertEqual(T.score("random", u, None, rand=iter([0.3]).__next__), 0.3)


    def test_surrounded(self):
        me = (0, 0, 0)
        self.assertEqual(T.surrounded_score(me, []), 0)
        one_adjacent = sum(0.1 ** k for k in range(1, 11))  # d = 1: every k from 1 to 10
        self.assertEqual(T.surrounded_score(me, [(1, -1, 0)]), one_adjacent)
        far = T.surrounded_score(me, [(3, -3, 0)])  # d = 3: k from 3 to 10
        self.assertAlmostEqual(far, sum(0.1 ** k for k in range(3, 11)))
        u = {"pos": (0, 0), "cube": me, "around": [me, (1, -1, 0)]}  # by_ally counts the unit itself at d = 0
        self.assertEqual(T.score("surrounded_by_ally", u, None), T.surrounded_score(me, [me, (1, -1, 0)]))


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_selector_call_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_targets
        lua = check_targets.runtime()
        host.run(lua, host.stage(lua, 102105, [{"tid": t, "level": 100, "quality": 4} for t in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        kinds = [check_targets.replay(c) for c in host.to_py(lua.globals().TARGET_CALLS)]
        self.assertIn("match", kinds)
        self.assertEqual([k for k in kinds if k.startswith("differ")], [])


if __name__ == "__main__":
    unittest.main()
