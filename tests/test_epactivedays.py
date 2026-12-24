"""OPT-63: the `EpActiveDays()>=N` unlock rule of the Legend Trial's TowerFloor rows (made-up ids, no game data)."""
import unittest

from tools import modes

D = 86400
OPEN = 100 * D + 7 * 3600          # a season opening on day 100 at 07:00 UTC
COND = "ed.ConditionX.EpActiveDays()>=%d"


class EpActiveDays(unittest.TestCase):
    def test_n_met(self):
        days = modes.season_days(OPEN, OPEN + 37 * D)        # the open day is day 1, so 37 days later is day 38
        self.assertEqual(days, 38)
        self.assertTrue(modes.unlocked(COND % 38, 3, days))

    def test_one_day_short(self):
        days = modes.season_days(OPEN, OPEN + 36 * D + 3600)
        self.assertEqual(days, 37)
        self.assertFalse(modes.unlocked(COND % 38, 3, days))

    def test_day_boundary(self):
        mid = (100 + 37) * D                                  # 00:00 UTC of day 38
        self.assertEqual(modes.season_days(OPEN, mid - 1), 37)
        self.assertEqual(modes.season_days(OPEN, mid), 38)
        self.assertEqual(modes.season_days(OPEN, OPEN), 1)
        self.assertEqual(modes.season_days(OPEN, 100 * D + 6 * 3600), 1)   # before the 07:00 open: same midnight
        self.assertEqual(modes.season_days(OPEN, 99 * D), 0)               # the season opens later

    def test_missing_input_is_closed_and_counted(self):
        self.assertIsNone(modes.season_days(0, OPEN))
        self.assertFalse(modes.unlocked(COND % 1, 3, None))
        self.assertTrue(modes.unlocked("true", 3, None))
        towers = {1: {1: (1, 0, "true"), 2: (2, 0, COND % 5)}, 3: {1: (3, 0, COND % 1)}}
        self.assertEqual(modes.count_conditions(towers, None), (3, 3, 2, None))
        self.assertEqual(modes.count_conditions(towers, 9), (3, 3, 0, None))
        self.assertEqual(modes.legend_cap(towers[1], 3, None), 1)
        self.assertEqual(modes.legend_cap(towers[1], 3, 5), 2)

    def test_joined_terms(self):
        cond = f"ed.ConditionX.IsSeasonPhase(2) or {COND % 10}"
        self.assertTrue(modes.unlocked(cond, 2, 1))          # the phase term holds
        self.assertTrue(modes.unlocked(cond, 3, 10))         # the days term holds
        self.assertFalse(modes.unlocked(cond, 3, 9))
        self.assertFalse(modes.unlocked(cond, 3, None))

    def test_unknown_string_still_raises(self):
        for bad in ("ed.ConditionX.EpActiveDays()>38", "ed.ConditionX.EpActiveDays()>=x", "ed.ConditionX.Level()>=5",
                    f"{COND % 3} and true", "false"):
            with self.assertRaises(ValueError) as cm:
                modes.unlocked(bad, 3, 99)
            self.assertIn(repr(bad), str(cm.exception))
        # the count is real: an unreadable row is not read, and the first error is kept for the caller to name
        read, total, undecided, err = modes.count_conditions({1: {1: (1, 0, "true"), 2: (2, 0, "false")}}, 5)
        self.assertEqual((read, total, undecided), (1, 2, 0))
        self.assertIn("'false'", str(err))


if __name__ == "__main__":
    unittest.main()
