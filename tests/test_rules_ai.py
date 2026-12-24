import unittest

from gamelab.sim import host, rules_ai as A


def t(p, d, w):
    return {"priorityLevel": p, "distance": d, "sqrWorldDistance": w}


class Synthetic(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(A.better_target(None, t(0, 5, 1)))
        self.assertTrue(A.better_target(t(0, 1, 1), t(1, 9, 9)))  # priority first
        self.assertFalse(A.better_target(t(1, 9, 9), t(0, 1, 1)))
        self.assertTrue(A.better_target(t(0, 3, 9), t(0, 2, 99)))  # then path distance
        self.assertFalse(A.better_target(t(0, 2, 1), t(0, 3, 1)))
        self.assertTrue(A.better_target(t(0, 2, 4.0), t(0, 2, 3.0)))  # then squared world distance
        self.assertTrue(A.better_target(t(0, 2, 4.0), t(0, 2, 4.0)))  # a tie goes to the later candidate
        self.assertFalse(A.better_target(t(0, 2, 4.0), t(0, 2, 4.1)))


    def test_can_select(self):
        enemy, ally = {"camp": -1}, {"camp": 1}
        self.assertEqual(A.can_select(enemy, 1, 0), (True, 0))
        self.assertEqual(A.can_select(dict(enemy, untargetable=True), 1, 0), (False, None))
        self.assertEqual(A.can_select({"camp": 0}, 1, 0), (False, None))  # neutral
        self.assertEqual(A.can_select(ally, 1, 0, is_owner=True), (False, None))
        self.assertEqual(A.can_select(enemy, 1, 0, taunter="other"), (False, None))
        self.assertEqual(A.can_select(enemy, 1, 0, taunter="cand"), (True, 0))
        self.assertEqual(A.can_select(dict(enemy, lowPriority=True), 1, 0), (True, -1))
        self.assertEqual(A.can_select(dict(enemy, lowPriorityToE=True), 1, 0), (True, -1))
        self.assertEqual(A.can_select(dict(ally, lowPriority=True, lowPriorityToE=True), 1, 0), (True, 0))
        self.assertEqual(A.can_select(dict(enemy, lowPriority=True), 1, 0, pursue_is_cand=True), (True, 1))


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def test_every_compare_matches(self):
        from gamelab.sim.rng import battle_seeds
        from tools import check_ai
        lua = check_ai.runtime()
        host.run(lua, host.stage(lua, 102105, [{"tid": i, "level": 100, "quality": 4} for i in range(1, 6)],
                                 seed=battle_seeds(1)[0]))
        kinds = [check_ai.replay(c) for c in host.to_py(lua.globals().AI_CALLS)]
        self.assertIn("match", kinds)
        self.assertEqual([k for k in kinds if k != "match"], [])


if __name__ == "__main__":
    unittest.main()


class TestSearchNearest(unittest.TestCase):
    def cand(self, **kw):
        c = {"ok": True, "priority": 0, "path_len": 3, "destructible": False, "step": (1.0, 0.0), "pos": (3.0, 0.0)}
        c.update(kw)
        return c

    def test_keep_decimal(self):
        self.assertEqual(A.keep_decimal(2.3456, 2), 2.34)
        self.assertEqual(A.keep_decimal(2.3456, -1), 2.0)

    def test_shorter_path_wins_and_world_distance_uses_second_cell(self):
        i, built = A.search_nearest((0.0, 0.0), [self.cand(path_len=4), self.cand(path_len=2, step=(0.5, 0.5))])
        self.assertEqual(i, 1)
        self.assertEqual(built[1], {"priorityLevel": 0, "distance": 2, "sqrWorldDistance": 0.5})

    def test_destructible_penalty_and_one_cell_path(self):
        i, built = A.search_nearest((0.0, 0.0), [self.cand(destructible=True), self.cand(path_len=1, step=None)])
        self.assertEqual(built[0]["distance"], 3 + A.DESTRUCTIBLE_PENALTY)
        self.assertEqual(built[1]["sqrWorldDistance"], 9.0)  # to the candidate itself
        self.assertEqual(i, 1)

    def test_priority_floor_follows_the_latest_searched_candidate(self):
        # a priority-1 candidate raises the floor, so a later priority-0 one is not searched at all
        i, built = A.search_nearest((0.0, 0.0), [self.cand(priority=1, path_len=9), self.cand(priority=0, path_len=1)])
        self.assertEqual((i, len(built)), (0, 1))
        # no path: the floor stays, and nothing is chosen
        self.assertEqual(A.search_nearest((0.0, 0.0), [self.cand(path_len=None)]), (None, []))


class TestAfterChoice(unittest.TestCase):
    def test_blocker_is_the_target_unless_the_unit_can_be_hit_before_it(self):
        self.assertEqual(A.target_after_search("u", True, "b", False), "b")
        self.assertEqual(A.target_after_search("u", True, "b", True), "u")
        self.assertEqual(A.target_after_search("u", True, None, False), "u")
        self.assertEqual(A.target_after_search("u", False, "b", False), "u")

    def test_start_point_dropped_when_close_or_already_passed(self):
        path = [(0, 0), (1, 0)]
        self.assertEqual(A.try_remove_start_point(path, (0.5, 0.0), (1.5, 0.0), (0.0, 0.0), (9, 9), False),
                         [(1, 0)])  # within 0.75
        self.assertEqual(A.try_remove_start_point(path, (-1.0, 0.0), (1.0, 0.0), (0.0, 0.0), (9, 9), False),
                         [(1, 0)])  # between the first and second cells
        self.assertEqual(A.try_remove_start_point(path, (2.0, 0.0), (3.0, 0.0), (0.0, 0.0), (9, 9), False), path)

    def test_one_cell_path_dropped_only_on_own_cell_near_its_centre(self):
        self.assertEqual(A.try_remove_start_point([(3, 4)], None, None, (0.0, 0.0), (3, 4), True), [])
        self.assertEqual(A.try_remove_start_point([(3, 4)], None, None, (0.0, 0.0), (3, 5), True), [(3, 4)])
        self.assertEqual(A.try_remove_start_point([(3, 4)], None, None, (0.0, 0.0), (3, 4), False), [(3, 4)])
