"""rules_path on hand-made maps (no game files)."""
import unittest

from gamelab.sim import rules_path as R
from gamelab.sim.rules_target import oddr_to_cube

DIRS = [(1, -1, 0), (1, 0, -1), (0, 1, -1), (-1, 1, 0), (-1, 0, 1), (0, -1, 1)]


class Grid(R.MapQueries):
    """A w x h odd-r board; `blocked` cells are not walkable. No skill blocks, empty cache."""

    def __init__(self, w, h, blocked=(), cache=None):
        self.w, self.h, self.blocked, self.cache = w, h, set(blocked), cache or {}

    def inside(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h

    def walkable(self, x, y):
        return self.inside(x, y) and (x, y) not in self.blocked

    def only_destructible(self, x, y):
        return False

    def skill_block(self, x1, y1, x2, y2):
        return False

    def neighbours(self, x, y):
        cx, cy, _ = oddr_to_cube(x, y)
        out = [R.cube_to_oddr(cx + dx, cy + dy) for dx, dy, _ in DIRS]
        return [p for p in out if self.inside(*p)]

    def cached(self, key):
        return self.cache.get(key)


def run(m, s, t, radius=1, flag=False, basic_extra=2):
    return R.search(*s, *t, radius, flag, [], 0, basic_extra, m)


class TestHelpers(unittest.TestCase):
    def test_cube_round_trip(self):
        for x in range(-3, 4):
            for y in range(-3, 4):
                cx, cy, _ = oddr_to_cube(x, y)
                self.assertEqual(R.cube_to_oddr(cx, cy), (x, y))

    def test_normalize(self):
        self.assertEqual(R.normalize(0, 0, 0), (1, 0, -1))
        self.assertEqual(R.normalize(3, -1, -2), (1, 0, -1))  # |y| < |z|: z steps
        self.assertEqual(R.normalize(3, -2, -1), (1, -1, 0))
        self.assertEqual(R.normalize(-2, 3, -1), (-1, 1, 0))  # |x| > |z|: x steps back

    def test_heap_pops_in_order(self):
        h = R.Heap(lambda a, b: a < b)
        for v in (5, 3, 8, 1, 3):
            h.push(v)
        self.assertEqual([h.pop() for _ in range(5)], [1, 3, 3, 5, 8])


class TestSearch(unittest.TestCase):
    def test_already_in_range(self):
        self.assertEqual(run(Grid(5, 5), (2, 2), (3, 2)), ([(2, 2)], []))

    def test_straight_walk_and_cache_write(self):
        path, writes = run(Grid(8, 3), (0, 1), (6, 1), basic_extra=0)
        self.assertEqual(path, [(0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (5, 1)])
        self.assertEqual(writes, [(1 * 10000 + 601, path)])  # keys x * 100 + y; negative when flag

    def test_detour_around_a_wall(self):
        wall = [(3, 0), (3, 1), (3, 2), (3, 3)]
        path, _ = run(Grid(7, 6, wall), (1, 2), (5, 2))
        self.assertEqual(path[0], (1, 2))
        self.assertTrue(all(p not in wall for p in path))
        self.assertLessEqual(R.oddr_distance(*path[-1], 5, 2), 3)  # radius 1 + basic extra 2

    def test_no_path_caches_empty_both_ways(self):
        wall = [(3, y) for y in range(5)]
        path, writes = run(Grid(7, 5, wall), (1, 2), (5, 2), basic_extra=0)
        self.assertIsNone(path)
        self.assertEqual(writes, [(102 * 10000 + 502, []), (502 * 10000 + 102, [])])

    def test_cached_answer(self):
        key = 102 * 10000 + 502
        self.assertEqual(run(Grid(7, 5, cache={key: [(1, 2), (2, 2)]}), (1, 2), (5, 2), basic_extra=0),
                         ([(1, 2), (2, 2)], []))
        self.assertEqual(run(Grid(7, 5, cache={key: []}), (1, 2), (5, 2), basic_extra=0), (None, []))



class TestAiSearchPath(unittest.TestCase):
    def test_outside_the_area_comes_back(self):
        self.assertEqual(R.ai_search_path((9, 9), (1, 1), 1, False, None, lambda s: [(5, 5)]), ([(5, 5)], None))

    def test_second_search_only_when_the_first_fails(self):
        calls = []

        def search(s, t, r, flag):
            calls.append(flag)
            return None if not flag else [s]
        self.assertEqual(R.ai_search_path((0, 0), (3, 0), 1, True, search, None), ([(0, 0)], True))
        self.assertEqual(calls, [False, True])
        self.assertEqual(R.ai_search_path((0, 0), (3, 0), 1, True, lambda *a: [(0, 0)], None), ([(0, 0)], False))

    def test_flag_stays_set_when_both_fail(self):
        self.assertEqual(R.ai_search_path((0, 0), (3, 0), 1, True, lambda *a: None, None), (None, True))


if __name__ == "__main__":
    unittest.main()
