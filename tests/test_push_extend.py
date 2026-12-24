"""OPT-68: `extend`, `backtest --follow`, the battle limit of `run`, and a run with a smaller scope that keeps
the rest of the plan file. On the fakes of tests/test_push_run.py and tests/test_push_plan.py (no
game data).
"""
import unittest
from unittest import mock

from gamelab import push as gp
from tests import test_ladder_cli as tlc
from tests import test_lineup_history as tlh
from tests import test_push_plan as tpp
from tests import test_push_run as tpr
from tools import ladder, lineup, push

POS, A, B, HELD = tpr.POS, tpr.A, tpr.B, tpr.HELD
B_FIRST = tlc.B_FIRST


def table(*stages):
    """A `push.Table` of stages 1, 2, ...: each is {lineup: seconds of its win, or None for a loss}."""
    return push.Table({i: {x: v is not None for x, v in row.items()} for i, row in enumerate(stages, 1)},
                      {i: {x: v for x, v in row.items() if v is not None} for i, row in enumerate(stages, 1)}, {})


class Follow(unittest.TestCase):
    def go(self, k, *stages):
        f = push.follow(list(range(1, len(stages) + 1)), table(*stages), k)
        return f.lineups, f.searched, f.battles, f.missing

    def test_one_search_carries_to_the_end(self):
        row = {"a": 5, "b": 6, "c": None}
        self.assertEqual(self.go(1, row, row, row), (["a"], [1], 3 + 2, 0))
        self.assertEqual(self.go(2, row, row, row), (["a"], [1], 3 + 4, 0))  # equally far: the faster one

    def test_equally_far_and_fast_goes_to_the_smaller_id(self):
        row = {"b": 5, "a": 5}
        self.assertEqual(self.go(2, row, row)[0], ["a"])

    def test_the_furthest_wins_and_the_stage_where_the_last_stops_is_searched(self):
        got = self.go(2, {"a": 5, "b": 6, "c": 7}, {"a": None, "b": 6, "c": 7}, {"a": 5, "b": None, "c": 7},
                      {"a": 5, "b": 6, "c": 7})
        # 3 searched; a loses at once (1), b wins one and loses (2); 3 searched; a and c play the last (2)
        self.assertEqual(got, (["b", "a"], [1, 3], 3 + 1 + 2 + 3 + 2, 0))

    def test_every_candidate_loses_at_the_first_stage(self):
        self.assertEqual(self.go(1, {"a": 5, "b": 9}, {"a": None, "b": 5}), (["a", "b"], [1, 2], 2 + 1 + 2, 0))

    def test_after_an_open_stage_the_last_candidates_play_on(self):
        self.assertEqual(self.go(1, {"a": 5}, {"a": None}, {"a": 5}), (["a", "a"], [1, 2], 1 + 1 + 1 + 1, 0))

    def test_no_winner_at_all_searches_every_stage(self):
        self.assertEqual(self.go(5, {"a": None}, {"a": None}), ([], [1, 2], 2, 0))

    def test_a_lineup_without_a_stored_row_counts_as_lost_and_is_named(self):
        self.assertEqual(self.go(1, {"a": 5}, {"b": 5}), (["a", "b"], [1, 2], 3, 1))


class FollowCommand(tpp.Base):
    def test_the_line_and_usage(self):
        self.run_row({tpp.FIRST + i: {tpp.A: (1, 5), tpp.B: (2, 90)} for i in range(3)})
        code, out, _ = self.run_("backtest", "--engine", tpp.ENG, "--follow", "5")
        self.assertEqual((code, out.splitlines()[1:]),
                         (0, ["line 1: 1 lineup, 1 of 3 stages searched (0 without a stored winner), 4 lead-seed battles against 6"]))
        for k in ("0", "-1", "x"):
            self.assertEqual(self.run_("backtest", "--engine", tpp.ENG, "--follow", k)[0], 2)
        self.assertEqual(self.loads, 0)

    def test_the_searched_stages_without_a_stored_winner_are_counted(self):
        self.run_row({tpp.FIRST: {tpp.A: (1, 5)}, tpp.FIRST + 1: {tpp.A: (2, 90)}, tpp.FIRST + 2: {tpp.A: (1, 5)}})
        self.assertIn("2 of 3 stages searched (1 without a stored winner), 4 lead-seed battles against 3",
                      self.run_("backtest", "--engine", tpp.ENG, "--follow", "1")[1])


class Limit(tpr.Base):
    def test_the_limit_stops_keeps_and_a_new_run_goes_on(self):
        self.store(tpr.won(3))
        rc, out, err = self.run_("--max-battles", "7")  # 3 battles a stage: two stages fit
        self.assertEqual((rc, len(self.played)), (1, 6))
        self.assertIn("stopped at the limit of 7 battles; what was played is saved", err)
        self.assertIn("2 of 3 stages ahead covered", self.last(out))
        self.assertEqual(len(self.finished), 1)
        rc, out, err = self.run_("--max-battles", "7")
        self.assertEqual((rc, len(self.played), err.count("limit")), (0, 3, 0))
        self.assertIn("3 of 3 stages ahead covered", self.last(out))

    def test_the_limit_counts_over_the_passes(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}})
        self.rule = lambda stage, hero, seed: 2 if hero == A[0] else 1
        rc, _, err = self.run_("--max-battles", "3", ahead=1)
        self.assertEqual((rc, len(self.played)), (1, 3))
        self.assertIn("limit", err)
        self.assertEqual(self.run_("--max-battles", "3", ahead=1)[0], 0)
        self.assertEqual({h for _, h, _ in self.played}, {B[0]})

    def test_a_limit_below_one_stage_plays_nothing_and_exactly_enough_is_no_limit(self):
        self.store(tpr.won(1))
        rc, _, err = self.run_("--max-battles", "2", ahead=1)
        self.assertEqual((rc, self.played, self.runs), (1, [], []))
        self.assertIn("--max-battles 3 is the least that works", err)
        self.assertNotIn("the same command", err)
        self.assertEqual(self.run_("--max-battles", "3", ahead=1)[0], 0)
        self.assertEqual(self.run_("--max-battles", "0")[0], 2)

    def test_the_battles_of_a_failed_stage_count(self):
        self.store({s: {A: (1, 33), B: (1, 40)} for s in range(POS, POS + 2)})
        with mock.patch.object(ladder, "_play_stage", side_effect=RuntimeError("made up")):
            rc, _, err = self.run_("--max-battles", "6", ahead=2)
        self.assertEqual((rc, err.count("a stage failed")), (3, 2))  # A on both stages is 6; B does not start
        self.assertIn("stopped at the limit of 6 battles", err)

    def test_a_host_error_goes_before_the_limit(self):
        self.store(tpr.won(2))
        self.rule = lambda *a: None
        self.assertEqual(self.run_("--max-battles", "3", ahead=2)[0], 3)


class Scope(tpr.Base):
    def setUp(self):
        super().setUp()
        self.ctx["progress"][2] = {"cur": B_FIRST, "point": 1}
        self.ctx["catalog"]["lines"][1]["category"] = 1  # a regular line: in progress in every phase
        self.store({**tpr.won(4), **tpr.won(3, start=B_FIRST)})
        self.assertEqual(self.go("run", "--ahead", "4")[0], 0)
        self.full = self.file()

    def test_a_line_outside_the_scope_stays(self):
        rc, out, _ = self.go("run", "--lines", "1", "--ahead", "4")
        self.assertEqual((rc, self.played), (0, []))
        self.assertEqual(self.file(), self.full)
        self.assertIn("stages of the plan file outside this scope: 4; kept: 4", out)
        self.assertIn("4 of 4 stages ahead covered by 1 lineups; test battles won 8 of 8", self.last(out))
        self.assertNotIn("Phantimal", out)
        self.assertIn("7 of 8 stages ahead covered by 1 lineups", self.last(self.go("report")[1]))

    def test_the_later_stages_of_a_line_in_scope_stay_and_do_not_play(self):
        rc, out, _ = self.go("run", "--lines", "1", "--ahead", "2")
        self.assertEqual((rc, self.played, self.file()), (0, [], self.full))
        self.assertIn("kept: 6", out)
        self.assertIn("2 of 2 stages ahead covered by 1 lineups; test battles won 4 of 4", self.last(out))

    def test_another_number_of_held_out_seeds_changes_only_the_scope(self):
        self.go("run", "--lines", "1", "--ahead", "4", "--held-out", "0")
        one, two = self.file()["lines"]
        self.assertEqual((one["held_out"], two), ([], self.full["lines"][1]))
        self.go("run", "--lines", "2", "--ahead", "1", "--held-out", "0")
        self.assertEqual(self.file()["lines"][1], self.full["lines"][1])  # its other stages keep theirs

    def test_a_line_whose_hero_changed_is_not_kept(self):
        self.world.roster[A[0]] = tlh.Hero(tid=A[0], level=9).SerializeToString()
        rc, out, _ = self.go("run", "--lines", "1", "--ahead", "4")
        self.assertEqual((rc, len(self.played)), (0, 12))
        self.assertIn("outside this scope: 4; kept: 0; the others are passed, or their inputs or the change cost are not "
                      "today's", out)
        self.assertEqual([ln["line"] for ln in self.file()["lines"]], [1])

    def test_another_account_state_or_change_cost_keeps_nothing(self):
        self.go("run", "--lines", "1", "--ahead", "4", "--change-cost", "5")
        self.assertEqual([ln["line"] for ln in self.file()["lines"]], [1])
        self.go("run", "--ahead", "4")
        self.ctx["today"]["state"] = self.world.meta["account_state"] = "new"
        self.go("run", "--lines", "1", "--ahead", "4")
        self.assertEqual([ln["line"] for ln in self.file()["lines"]], [1])

    def test_the_stages_passed_since_are_cut_off_a_kept_line(self):
        self.ctx["progress"][2] = {"cur": B_FIRST + 1, "point": 1}
        rc, out, _ = self.go("run", "--lines", "1", "--ahead", "4")
        self.assertEqual((rc, self.played), (0, []))
        self.assertIn("outside this scope: 4; kept: 3", out)
        two = self.file()["lines"][1]
        self.assertEqual((two["position"], [s["number"] for s in two["stages"]], two["segments"][0]["first"]),
                         (2, [2, 3, 4], B_FIRST + 1))

    def test_an_interrupted_file_keeps_its_unplayed_line(self):
        self.plan_file.unlink()
        self.go("run", "--ahead", "4", "--max-battles", "6")  # two stages of the first line
        before = self.file()["lines"][1]
        rc, _, _ = self.go("run", "--lines", "1", "--ahead", "4")
        self.assertEqual((rc, len(self.played)), (0, 6))
        self.assertEqual(self.file()["lines"][1], before)


H = tlc.H
C, D = (H[2], H[0], H[1], H[3], H[4]), (H[3], H[0], H[1], H[2], H[4])
GONE = (H[5], *H[:4])  # its first hero's hire has expired


class Extend(tpr.Base):
    def extend(self, *argv, ahead=3):
        return self.go("extend", "--ahead", str(ahead), *argv)

    def two_lines(self):
        self.ctx["progress"][2] = {"cur": B_FIRST, "point": 1}
        self.ctx["catalog"]["lines"][1]["category"] = 1

    def sources(self):
        return [s["source"] for s in self.file()["lines"][0]["segments"]]

    def lead(self):
        """The played battles of the lead seed on the targets, as (stage, first hero)."""
        return sorted((s, h) for s, h, x in self.played if x == 7 and s > POS)

    def rerun_is_the_same(self, ahead):
        before = self.file()
        self.assertEqual(self.run_(ahead=ahead)[0], 0)
        self.assertEqual((self.played, self.file()), ([], before))

    def test_usage(self):
        for k in ("0", "-1", "x"):
            self.assertEqual(self.extend("--follow", k)[0], 2)
        rc, _, err = self.go("extend", "--stage", str(POS))
        self.assertEqual(rc, 2)
        self.assertIn("not --stage", err)
        self.assertFalse(hasattr(self, "loaded"))

    def test_a_lineup_is_carried_to_the_end_and_a_run_after_it_plays_nothing(self):
        self.store(tpr.won(1))
        rc, out, _ = self.extend()
        self.assertEqual(rc, 0)
        self.assertIn("regular AFK: 2 stages without a winner of today's inputs, 1 lineups to carry, at the most 2 "
                      "lead-seed battles\nextend of acct1: 2 stages without a winner of today's inputs, 1 lineups to "
                      "carry, at the most 2 lead-seed battles\n", out)
        self.assertIn("  stages without a winner of today's inputs: 2; before any search", out)
        self.assertIn("pass 2: 3 stages, 7 battles", out)  # the stage below, and the other seeds of the two won ones
        self.assertEqual(sorted(self.played), sorted((s, A[0], x) for s in range(POS, POS + 3) for x in (7, 8, HELD[0])))
        self.assertEqual((self.segments(), self.sources()), ([("covered", 5, 7, [])], ["carried"]))
        self.assertEqual(self.last(out), "regular AFK: carried lineups won 2 of 2 lead-seed battles")
        self.assertEqual([(t, a[0]) for t, a, _, _ in self.runs], [("push", "extend")])
        self.rerun_is_the_same(3)
        self.assertEqual((self.extend()[0], self.played), (0, []))

    def test_no_target_plays_nothing_and_leaves_the_file(self):
        self.store(tpr.won(2))
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, out), (0, "extend of acct1: every stage in scope has a winner of today's inputs, or the "
                                        "lineups to carry have lost there (nothing played); battles of the plan not played "
                                        "yet: 6 "
                                        "(python -m tools.push run)\n"))
        self.assertFalse(self.plan_file.exists())
        self.run_(ahead=2)
        before = self.plan_file.read_bytes(), self.plan_file.stat().st_mtime_ns
        self.assertEqual((self.extend(ahead=2)[0], self.played), (0, []))
        self.assertEqual((self.plan_file.read_bytes(), self.plan_file.stat().st_mtime_ns), before)

    def test_no_stage_below_with_a_winner_of_today_exits_1(self):
        for name, first in (("the first stage is a target", {}), ("a search without a winner", {POS: {A: (2, 90)}})):
            with self.subTest(name):
                if first:
                    self.store(first)
                else:
                    self.store(tpr.won(3), state="old")
                rc, out, err = self.extend()
                self.assertEqual((rc, self.played), (1, []))
                self.assertIn("skipped: no stage below them has a winner of today's inputs", out)
                self.assertIn("no lineup to carry", err)
                self.assertFalse(self.plan_file.exists())

    def test_a_line_with_nothing_to_carry_is_named_and_the_other_extended(self):
        self.two_lines()
        self.store(tpr.won(1, start=B_FIRST))
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual(rc, 0)
        self.assertIn("regular AFK: 2 stages without a winner of today's inputs, skipped:", out)
        self.assertIn("regular Phantimal: 1 stages without a winner of today's inputs, 1 lineups to carry", out)
        self.assertIn("extend of acct1: 3 stages without a winner of today's inputs, 1 lineups to carry, at the most 1 ", out)
        self.assertEqual({s for s, _, _ in self.played}, {B_FIRST, B_FIRST + 1})
        self.assertEqual(self.last(out), "regular Phantimal: carried lineups won 1 of 1 lead-seed battles")

    def test_a_lineup_with_a_hero_not_owned_is_no_candidate_and_k_are_still_taken(self):
        self.store({POS: {GONE: (1, 1), A: (1, 10), B: (1, 20), C: (1, 30)}})
        rc, out, _ = self.extend("--follow", "2", ahead=2)
        self.assertEqual((rc, self.lead()), (0, [(POS + 1, A[0]), (POS + 1, B[0])]))

    def test_the_first_candidate_is_the_one_the_cover_ends_with(self):
        # C covers both stages below, A and B are faster on the last one
        self.store({POS: {C: (1, 60)}, POS + 1: {A: (1, 10), B: (1, 20), C: (1, 60)}})
        rc, out, _ = self.extend("--follow", "1")
        self.assertEqual((rc, [h for s, h in self.lead() if s == POS + 2]), (0, [A[0], C[0]]))
        self.assertIn("2 lineups to carry", out)

    def test_every_carried_lineup_loses_the_first_target_and_plays_the_later_ones(self):
        for state, status in ((None, "unknown"), ("old", "open")):
            with self.subTest(status):
                self.plan_file.unlink(missing_ok=True)
                self.store({POS: {A: (1, 33), B: (1, 40)}})
                if state:
                    self.store({POS + 1: {A: (2, 90)}}, state=state)
                self.rule = lambda stage, hero, seed: 2 if stage == POS + 1 else 1
                rc, out, _ = self.extend(ahead=4)
                self.assertEqual(rc, 0)
                self.assertEqual(self.lead(), sorted((POS + i, h) for i in (1, 2, 3) for h in (A[0], B[0])))
                self.assertEqual(self.segments()[1], (status, 6, 6, []))
                self.assertIn("carried lineups won 4 of 6 lead-seed battles; every one lost on stage 6\n  full search of "
                              "the first without a lineup, not started: .venv/bin/python -m tools.stage_pngs STAGE --acct "
                              "acct1 (STAGE: the Stage ID of stage 6 of line 1", out)
                self.rerun_is_the_same(4)

    def test_only_the_first_lost_stage_gets_the_search_command(self):
        self.store(tpr.won(1))
        self.rule = lambda stage, hero, seed: 1 if stage == POS else 2
        with mock.patch("tools.stage_pngs.main", side_effect=AssertionError("a search was started")), \
                mock.patch.object(lineup, "main", side_effect=AssertionError("a search was started")):
            rc, out, _ = self.extend()
        self.assertEqual(rc, 0)
        self.assertIn("won 0 of 2 lead-seed battles; every one lost on stages 6, 7\n", out)
        self.assertIn("(STAGE: the Stage ID of stage 6 of line 1,", self.last(out))
        self.assertEqual(out.count("tools.stage_pngs"), 1)  # not the report's line for every open stage as well

    def test_the_general_search_line_stays_when_extend_has_none_of_its_own(self):
        self.store({POS: {A: (2, 90)}, POS + 1: {A: (1, 33)}})
        self.rule = lambda stage, hero, seed: 2 if stage == POS else 1
        out = self.extend()[1]
        self.assertNotIn("every one lost", out)
        self.assertIn("full search of an open stage, not started:", out)
        self.assertIn("full search of an open stage, not started:", self.run_()[1])

    def test_a_stage_of_several_fields_is_no_target_and_is_not_crossed(self):
        self.store(tpr.won(1))
        rc, out, _ = self.extend(ahead=7)  # stages 5 to 11; stage 10 has two fields
        self.assertEqual(rc, 0)
        self.assertIn("extend of acct1: 5 stages", out)
        self.assertNotIn(tlc.MULTI, {s for s, _, _ in self.played})
        self.assertEqual([s[:3] for s in self.segments()],
                         [("covered", 5, 9), ("unknown", 10, 10), ("covered", 11, 11)])

    def test_the_phase_cap_ends_the_targets(self):
        self.ctx["phase"] = 1
        self.ctx["catalog"]["lines"][0].update(phases=[1], caps={1: POS + 2})
        self.store(tpr.won(1))
        rc, out, _ = self.go("extend", "--all")
        self.assertEqual((rc, {s for s, _, _ in self.played}), (0, {POS, POS + 1, POS + 2}))

    def test_two_lineups_win_the_same_stages_and_the_cover_decides(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}})
        rc, out, _ = self.extend()
        self.assertEqual((rc, self.segments()), (0, [("covered", 5, 7, [])]))
        got = self.file()["lines"][0]["segments"][0]["lineup"]
        self.assertEqual(got, gp.ID_PREFIX + gp.lineup_id([["hero", h, s] for h, s in zip(A, tpr.SQ)], tpr.ART))
        self.assertEqual({h for _, h, x in self.played if x != 7}, {A[0]})  # the other seeds: the plan's lineup only

    def test_a_lead_win_that_loses_another_seed_is_lost_and_nothing_plays_twice(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}})
        self.rule = lambda stage, hero, seed: 2 if (stage, hero, seed) == (POS + 1, A[0], 8) else 1
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, len(self.played)), (0, len(set(self.played))))
        self.assertIn("2 of 2 stages ahead covered by 1 lineups", out)
        self.assertEqual({h for s, h, x in self.played if x == HELD[0] and s == POS + 1}, {A[0], B[0]})
        self.assertIn("won 2 of 2 lead-seed battles", self.last(out))
        self.assertNotIn("every one lost", out)
        self.rerun_is_the_same(2)

    def test_an_earlier_winner_takes_the_stage_every_carried_lineup_lost(self):
        self.store(tpr.won(1))
        self.store({POS + 1: {B: (1, 20)}}, state="old")
        self.rule = lambda stage, hero, seed: 2 if (stage, hero) == (POS + 1, A[0]) else 1
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, self.segments(), self.sources()),
                         (0, [("covered", 5, 5, []), ("covered", 6, 6, [])], ["stored", "stored"]))
        self.assertEqual({x for s, h, x in self.played if h == B[0]}, {7, 8, HELD[0]})
        self.assertIn("every one lost on stage 6", self.last(out))  # and no search command: B covers it
        self.rerun_is_the_same(2)

    def test_the_limit_in_the_lead_pass_and_the_same_command_goes_on(self):
        self.store(tpr.won(1))
        rc, out, err = self.extend("--max-battles", "2", ahead=4)
        self.assertEqual((rc, len(self.played)), (1, 2))
        self.assertIn("push extend: stopped at the limit of 2 battles", err)
        self.assertEqual([len(p["battles"]) for p in self.file()["played"]], [1, 1])
        self.assertIn("0 of 4 stages ahead covered", self.last(self.go("report")[1]))
        first = {(POS + 1, A[0], 7), (POS + 2, A[0], 7)}
        rc, out, _ = self.extend(ahead=4)
        self.assertEqual((rc, first & set(self.played), len(self.played)), (0, set(), 10))
        self.assertIn("won 3 of 3 lead-seed battles", self.last(out))
        self.rerun_is_the_same(4)

    def test_a_host_error_is_never_a_win(self):
        self.store(tpr.won(1))
        self.rule = lambda stage, hero, seed: None if stage == POS + 1 else 1
        rc, out, _ = self.extend()
        self.assertEqual((rc, self.segments()[1][:3]), (3, ("unknown", 6, 6)))
        self.assertIn("won 1 of 2 lead-seed battles", self.last(out))
        self.assertNotIn("every one lost", out)

    def test_a_failed_stage_loses_every_lineup_of_its_task(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}})
        real = ladder._play_stage

        def fails(task):
            if task["stage"] == POS + 1:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", fails):
            rc, out, err = self.extend()
        self.assertEqual((rc, err.count("a stage failed")), (3, 1))  # not played again for the second lineup
        self.assertNotIn("every one lost", out)

    def test_an_interrupt_keeps_what_was_played(self):
        self.store(tpr.won(1))
        real = ladder.play_stages

        def one_stage(tasks, *a):
            yield from real(tasks[:1], *a)
            raise KeyboardInterrupt
        with mock.patch.object(ladder, "play_stages", one_stage):
            rc, _, err = self.extend()
        self.assertEqual((rc, len(self.file()["played"])), (130, 1))
        self.assertIn("push extend: interrupted", err)
        rc, _, _ = self.extend()
        self.assertEqual((rc, len(self.played)), (0, 8))

    def test_a_lineup_that_cannot_stand_on_a_target_is_lost_without_a_battle(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}})
        real = ladder.stage_task

        def moved(world, row, group, rows, *a, **k):
            task, facts = real(world, row, group, rows, *a, **k)
            for f in facts:
                if f["case"] == "ok" and f["team"][0] == A[0] and row[0] == POS + 1:
                    f["exact"] = False
            return task, facts
        with mock.patch.object(ladder, "stage_task", moved):
            rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, self.lead()), (0, [(POS + 1, B[0])]))
        self.assertIn("lineups that cannot stand on a stage as stored: 1", out)

    def test_it_goes_on_from_the_files_lineups_once_the_searched_stage_is_passed(self):
        self.store(tpr.won(1))
        self.assertEqual(self.extend("--ahead", "7")[0], 0)  # stages 5 to 11; stage 10 has two fields
        before = set(self.played)
        self.ctx["progress"][1] = {"cur": POS + 1, "point": 5}
        rc, out, _ = self.extend("--ahead", "8")  # stages 6 to 13
        self.assertEqual(rc, 0)
        self.assertIn("extend of acct1: 2 stages without a winner of today's inputs, 1 lineups to carry", out)
        self.assertEqual({s for s, _, _ in self.played}, {POS + 7, POS + 8})
        self.assertFalse(before & set(self.played))
        self.assertEqual([s[:3] for s in self.segments()],
                         [("covered", 6, 9), ("unknown", 10, 10), ("covered", 11, 13)])
        self.rerun_is_the_same(8)

    def test_a_lineup_that_lost_a_seed_on_the_base_is_not_carried(self):
        self.store({POS: {A: (1, 10), B: (1, 20)}})
        self.rule = lambda stage, hero, seed: 2 if (stage, hero, seed) == (POS, A[0], 8) else 1
        self.assertEqual(self.run_(ahead=1)[0], 0)
        self.assertEqual((self.extend(ahead=2)[0], self.lead()), (0, [(POS + 1, B[0])]))

    def test_a_stage_with_a_stored_host_error_is_no_target(self):
        self.store({POS: {A: (1, 10)}, POS + 1: {A: (1, 10), B: (None, None)}})
        self.assertIn("extend of acct1: every stage in scope", self.extend(ahead=2)[1])

    def test_a_small_finished_search_of_today_hides_no_earlier_winner(self):
        self.store(tpr.won(1))
        self.store({POS + 1: {B: (1, 20)}}, state="old")
        self.store({POS + 1: {C: (2, 90)}})  # finished, and only one team
        self.rule = lambda stage, hero, seed: 1 if stage == POS or hero == B[0] else 2
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, self.lead()), (0, [(POS + 1, A[0]), (POS + 1, B[0])]))
        self.assertIn("2 of 2 stages ahead covered by 2 lineups", out)
        self.rerun_is_the_same(2)

    def test_the_hint_of_run_counts_the_targets_of_extend(self):
        self.store({POS: {A: (1, 33)}})
        self.store({POS + 1: {B: (1, 20)}}, state="old")  # covered by an earlier winner, and a target
        self.store({POS + 2: {C: (2, 90)}})  # a small finished search of today
        hint = "  stages without a winner of today's inputs: {}; before any search"
        for n in (3, 2):  # then the file holds a lineup that won stage 6
            self.assertIn(f"extend of acct1: {n} stages without a winner", self.extend("--plan", ahead=4)[1])
            out = self.run_("--max-battles", "1", ahead=4)[1]
            self.assertIn(hint.format(n), out)
            self.assertEqual(self.run_(ahead=4)[0], 0)

    def test_the_hint_is_left_out_where_nothing_can_be_carried(self):
        self.store(tpr.won(2), state="old")
        self.assertNotIn("before any search", self.run_("--max-battles", "1", ahead=2)[1])

    def test_a_stage_is_a_target_until_the_lineups_carried_have_lost_there(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}, POS + 1: {A: (2, 90)}})
        self.rule = lambda stage, hero, seed: 1 if stage == POS else 2
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, self.lead()), (0, [(POS + 1, B[0])]))  # A's battle is in the store
        self.assertIn("won 0 of 1 lead-seed battles; every one lost on stage 6", out)
        rc, out, _ = self.extend(ahead=2)
        self.assertEqual((rc, self.played), (0, []))
        self.assertIn("the lineups to carry have lost there (nothing played)", out)

    def test_the_base_moves_past_a_stage_every_carried_lineup_lost(self):
        self.store({POS: {A: (1, 33)}, POS + 1: {A: (2, 90)}, POS + 2: {A: (2, 90), B: (1, 40)}})
        self.assertEqual((self.extend(ahead=4)[0], self.lead()[-1]), (0, (POS + 3, B[0])))
        self.assertNotIn((POS + 3, A[0], 7), self.played)

    def test_an_earlier_loss_is_not_said_to_be_one_of_the_carried_lineups(self):
        self.store(tpr.won(1))
        self.store({POS + 1: {A: (2, 90)}}, state="old", finished=False)
        rc, out, _ = self.extend("--max-battles", "1", ahead=3)
        self.assertEqual(rc, 1)
        self.plan_file.unlink()
        with mock.patch.object(ladder, "play_stages", lambda *a: (x for x in ())):  # nothing comes back
            out = self.extend(ahead=3)[1]
        self.assertIn("carried lineups won 0 of 0 lead-seed battles", out)
        self.assertNotIn("every one lost", out)

    def test_a_pair_won_on_some_seeds_is_no_loss_when_the_fastest_are_picked(self):
        self.store({POS: {A: (1, 10), B: (1, 20), C: (1, 30)}})
        self.assertEqual(self.run_(ahead=1)[0], 0)
        doc = self.file()
        pair, = doc["played"]
        pair["battles"] = pair["battles"][:1]
        push.write_plan(self.plan_file, doc)
        real = gp.cover  # without the cover's own pick, only the K fastest are left
        with mock.patch.object(push.Runner, "next_pass", lambda run: ([[] for _ in run.scope], [])), \
                mock.patch.object(gp, "cover", lambda stages, *a: real(stages, *a) if len(stages) > 1 else []):
            got = []
            with mock.patch.object(push, "extend_counts", lambda run, tasks: got.append(
                    [i for _, ids in run.carry.values() for i in ids]) or ([], False, "")):
                self.extend("--follow", "2", "--plan", ahead=2)
        self.assertEqual(got, [[self.id_of(A), self.id_of(B)]])

    @staticmethod
    def id_of(team):
        return gp.ID_PREFIX + gp.lineup_id([["hero", h, s] for h, s in zip(team, tpr.SQ)], tpr.ART)

    def test_every_row_of_the_table_in_the_module_docstring(self):
        lost, win = (2, 90), (1, 20)
        x = POS + 1  # the stage of the row; A, and with a second lineup carried B, win the stage below
        only_a, a_and_b = {A: (1, 10)}, {A: (1, 10), B: (1, 11)}
        rows = (  # (row, the lineups of the stage below, stored runs (rows, state, finished), rule of a run before,
                  #  status without a winner, candidates of the stage, is it a target)
            (2, only_a, [], lambda s, h, x: 1, "unknown", {A}, False),
            (4, only_a, [({C: win}, "st", True), ({B: win}, "old", True)], None, None, {C}, False),
            (5, only_a, [({C: win}, "st", False), ({B: win}, "old", True)], None, None, {B, C}, False),
            (6, only_a, [({C: lost}, "st", True), ({B: win, C: win}, "old", True)], None, "open", {B}, True),
            (6, only_a, [({C: lost}, "st", True)], None, "open", set(), True),
            (6, only_a, [({A: lost}, "st", True)], None, "open", set(), False),
            (6, a_and_b, [({A: lost}, "st", True)], None, "open", set(), True),
            (6, a_and_b, [({A: lost, B: lost}, "st", True)], None, "open", set(), False),
            (7, only_a, [({B: win, C: lost}, "old", True)], None, "open", {B}, True),
            (7, only_a, [({A: lost}, "old", True)], None, "open", set(), True),
            (7, only_a, [({A: lost}, "st", False), ({B: win}, "old", True)], None, "open", {B}, False),
            (8, only_a, [], None, "unknown", set(), True),
            (8, only_a, [({A: lost, B: win}, "old", False)], None, "unknown", {B}, True),
            (8, only_a, [({A: lost}, "st", False)], None, "unknown", set(), False),
            (8, only_a, [], lambda s, h, x: 1 if s == POS else 2, "unknown", set(), False),
        )

        class Stop(Exception):
            pass
        for n, (row, below, runs, rule, status, candidates, target) in enumerate(rows):
            with self.subTest(row=row, case=n):
                for f in (self.plan_file, self.root / "history" / "battles.db"):
                    f.unlink(missing_ok=True)
                self.store({POS: below})
                for teams, state, finished in reversed(runs):
                    self.store({x: teams}, state=state, finished=finished)
                if rule:
                    self.rule = rule
                    self.assertEqual(self.extend(ahead=2)[0], 0)
                got = {}

                def look(run, tasks):
                    known = {**(run.c.table.wins.get(x) or {}), **run.results().get(x, {})}
                    got["candidates"] = {i for i, won in known.items() if won}
                    got["target"] = x in run.carry[1][0]
                    bare = gp.cover([x], {x: dict.fromkeys(run.c.table.wins[x], False)} if x in run.c.table.wins else {},
                                    {}, None, {})
                    got["status"] = bare[0].lineup
                    raise Stop
                with mock.patch.object(push, "extend_counts", look), self.assertRaises(Stop):
                    self.extend("--plan", ahead=2)
                self.assertEqual(got["candidates"], {self.id_of(t) for t in candidates})
                self.assertEqual(got["target"], target)
                if status:
                    self.assertEqual(got["status"], status)
        # row 3: a win on the lead seed only stays a target and is played on the other seeds
        self.plan_file.unlink()
        (self.root / "history" / "battles.db").unlink()
        self.store(tpr.won(1))
        self.rule = lambda *a: 1
        self.assertEqual(self.extend("--max-battles", "1", ahead=2)[0], 1)
        rc, out, _ = self.extend(ahead=2)
        self.assertIn("1 stages without a winner of today's inputs, 1 lineups to carry, at the most 0 lead-seed", out)
        self.assertEqual((rc, {(s, seed) for s, _, seed in self.played if s == x}), (0, {(x, 8), (x, HELD[0])}))
        # row 1: several fields
        self.plan_file.unlink()
        self.store({tlc.MULTI - 1: {A: win}, tlc.MULTI: {A: win}})
        self.ctx["progress"][1] = {"cur": tlc.MULTI - 1, "point": 8}
        rc, out, _ = self.extend("--plan", ahead=2)
        self.assertEqual(rc, 0)
        self.assertIn("every stage in scope has a winner", out)
        self.assertIn("stage 10: unknown", self.run_("--max-battles", "1", ahead=2)[1])

    def test_held_out_0_and_history_off(self):
        self.store(tpr.won(1))
        rc, _, _ = self.extend("--held-out", "0", "--history", "off")
        self.assertEqual((rc, {x for _, _, x in self.played}, self.runs), (0, {7, 8}, []))

    def test_plan_plays_and_writes_nothing(self):
        self.store(tpr.won(1))
        rc, out, _ = self.extend("--plan")
        self.assertEqual((rc, self.played, self.runs, self.plan_file.exists()), (0, [], [], False))
        self.assertEqual(self.last(out), "extend of acct1: 2 stages without a winner of today's inputs, 1 lineups to "
                                         "carry, at the most 2 lead-seed battles (nothing played)")
        self.run_(ahead=1)
        before = self.plan_file.read_bytes(), self.plan_file.stat().st_mtime_ns
        self.assertEqual(self.extend("--plan")[0], 0)
        self.assertEqual((self.plan_file.read_bytes(), self.plan_file.stat().st_mtime_ns), before)


if __name__ == "__main__":
    unittest.main()
