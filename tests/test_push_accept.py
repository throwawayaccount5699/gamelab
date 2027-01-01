"""OPT-81: when a lineup has passed a stage (`gamelab.push.accept`), and the plan file's optional key `accept`."""
import json
import unittest

from gamelab import push
from tests.test_push import INPUTS, L1, L2, ONE, TWO, line, pair

SEEDS, FRESH = [11, 12, 13], [21]
WON = {"level": 0.95, "chance": 0.992, "battles": 1, "by": "seconds"}
ALL = {"level": 0.95, "chance": 0.91, "battles": 4, "by": "seeds"}


def played(results=(1,), held=(), secs=12):
    p = pair(ONE, 101, results, held)
    for b in p["battles"] + p["held_out"]:
        b["secs"] = secs
    return p


def go(p, **more):
    return push.accept(p, SEEDS, FRESH, **more)


class Accept(unittest.TestCase):
    def test_the_seconds_of_the_first_win_give_the_chance(self):
        for secs, chance in ((0, .999), (9.9, .999), (10, .992), (20, .965), (29.9, .965), (30.0, .91), (50, .83), (79.9, .83),
                             (80, .68), (90, .68), (None, .68)):
            with self.subTest(secs):
                self.assertEqual(push.chance(secs), chance)

    def test_one_battle_is_enough_at_the_level_only(self):
        for secs, status in ((9.9, "accepted"), (29.9, "accepted"), (30.0, "more"), (90, "more"), (None, "more")):
            with self.subTest(secs):
                self.assertEqual(go(played(secs=secs)).status, status)
        self.assertEqual(go(played()).accept, WON)
        self.assertEqual(go(played(secs=25), level=0.99).status, "more")

    def test_a_reserve_needs_every_seed_and_the_first_fresh_one(self):
        for results, held, status in (((), (), "more"), ((1,), (), "more"), ((1, 1, 1), (), "more"), ((1, 1, 1), (1,), "accepted")):
            with self.subTest(results=results, held=held):
                self.assertEqual(go(played(results, held, secs=5), reserve=True).status, status)

    def test_one_loss_is_lost(self):
        for results, held in (((2,), ()), ((1, 2), ()), ((1, 1, 1), (2,)), ((1, None, 2), ())):
            with self.subTest(results=results, held=held):
                self.assertEqual(go(played(results, held, secs=40)), ("lost", None))
        self.assertEqual(go(played((1, 2))).status, "lost")  # a fast first win does not save it

    def test_a_fresh_seed_lost_in_an_audit_does_not_undo_a_one_battle_win(self):
        self.assertEqual(go(played((1, 1, 1), (2,))).accept, WON)

    def test_a_host_error_is_not_accepted(self):
        for results, held in (((None,), ()), ((1, None), ()), ((1, 1, 1), (None,))):
            with self.subTest(results=results, held=held):
                self.assertEqual(go(played(results, held, secs=40)), ("error", None))
        self.assertEqual(go(played((1, None))).status, "error")

    def test_a_slow_win_on_every_seed_is_accepted_with_the_chance_of_its_band(self):
        self.assertEqual(go(played((1, 1, 1), (1,), secs=40)).accept, ALL)
        self.assertEqual(go(played((1, 1, 1), (1,), secs=None)).accept["chance"], 0.68)

    def test_level_1_takes_every_seed_as_run_does(self):
        self.assertEqual(go(played(secs=1), level=1.0).status, "more")
        self.assertEqual(go(played((1, 1, 1), (1,), secs=1), level=1.0).accept["by"], "seeds")


class Key(unittest.TestCase):
    """`accept` in the plan file: one stage with one lineup."""

    def doc(self, *pairs):
        return push.plan_doc(INPUTS, [line([push.Segment(ONE, 101, 101)], [101])], [L1, L2], pairs)

    def test_a_stage_accepted_on_one_battle_is_covered(self):
        d = self.doc({**played(), "accept": WON})
        self.assertEqual(d["played"][0]["accept"], WON)
        self.assertEqual(push.covered_by(d), {101: ONE})
        self.assertEqual(push.covered_by(self.doc(played())), {})

    def test_a_file_without_the_key_stays_as_it_was(self):
        d = self.doc(played((1, 1, 1), (1,)))
        self.assertNotIn("accept", d["played"][0])
        self.assertEqual(push.covered_by(d), {101: ONE})

    def test_what_the_battles_do_not_support_is_refused(self):
        self.doc({**played((1, 1, 1), (1,)), "accept": ALL})
        self.doc({**played((1, 1, 1), (2,)), "accept": WON})  # an audit's loss
        other = {**pair(TWO, 101, (1, 2)), "accept": WON}  # not the segment's lineup, so only this check can refuse it
        for name, p in {
                "a loss": other, "an error": {**pair(TWO, 101, (1, None)), "accept": WON},
                "no battle": {**played(()), "accept": WON}, "not every seed": {**played((1, 1)), "accept": ALL},
                "the fresh seed lost": {**played((1, 1, 1), (2,)), "accept": ALL}}.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "accept"):
                self.doc(p)

    def test_what_is_no_acceptance_is_refused(self):
        for bad in (None, {}, [], {**WON, "by": "luck"}, {**WON, "chance": 1.5}, {**WON, "chance": "1"}, {**WON, "level": 0},
                    {**WON, "level": True}, {**WON, "battles": 0}, {**WON, "battles": 2}, {**WON, "level": 0.999}):
            with self.subTest(bad), self.assertRaises(ValueError) as e:
                self.doc({**played(), "accept": bad})
            self.assertNotIn("101", str(e.exception))

    def test_it_reads_back_as_it_was_written(self):
        d = self.doc({**played(), "accept": WON})
        self.assertEqual(push.check_doc(json.loads(json.dumps(d))), d)


if __name__ == "__main__":
    unittest.main()
