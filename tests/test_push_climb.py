"""OPT-81: `push climb`, its searches faked, on the fakes of tests/test_push_run.py (no game data).

The line starts at P, far from the stage with two fields and from the stages that the hash audits (`AUDITED` is the next
one). `self.rule` gives a battle's result, `self.secs` its seconds.
"""
import contextlib
import importlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab import luajit, push as gp
from gamelab.learn import budget
from gamelab.paths import REPO_ROOT
from tests import test_ladder_cli as tlc
from tests import test_hard_search as ths
from tests import test_push_run as tpr
from tests.test_push_extend import C, D
from tools import history, ladder, lineup, push, records, stage_pngs, winprob

A, B, B_FIRST = tpr.A, tpr.B, tlc.B_FIRST
P, AUDITED = tlc.FIRST + 20, 7135
FRESH = winprob.fresh_seeds(10, (7, 8))
ALL = (7, 8, FRESH[0])  # what a lineup that is no last winner plays
TEAMS = {A: (1, 5), B: (1, 6), C: (1, 7)}
NAMES = ({str(h): f"Hero {i}" for i, h in enumerate(tlc.H)}, {})
OTHER, THIRD = (tlc.H[6], *A[1:]), (A[1], A[0], tlc.H[6], *A[3:])  # A, B, C and D are the same five heroes, these are not
PART, START_RUN, PLAY = push.PART, history.start_run, lineup._play  # before a test replaces them
GONE = (tlc.H[5], *A[1:])  # with a hired hero whose hire has ended


class Base(tpr.Base):
    def setUp(self):
        super().setUp()
        self.ctx["progress"][1] = {"cur": P, "point": P - tlc.FIRST}
        self.secs = lambda stage, hero, seed: {A[0]: 5, B[0]: 6}.get(hero, 7)
        test, host = self, self.host_class

        class SecsHost(host):
            def run(self, lua, msg, ults=None):
                return dict(super().run(lua, msg, ults), battleSecs=test.secs(*test.current))
        self.host_class = SecsHost
        self.day = ""  # a part of the key of a saved search
        for p in (mock.patch.object(stage_pngs, "_context", lambda args: {}),
                  mock.patch.object(stage_pngs, "stage_infos", self.infos),
                  mock.patch.object(stage_pngs, "english_names", lambda: NAMES)):
            p.start()
            self.addCleanup(p.stop)

    def path(self, stage, full):
        return self.root / "work" / "lineup" / f"{stage}-{'full' if full else 'short'}{self.day}.json"

    def infos(self, stages, args, ctx):
        return [{"stage": s, "path": self.path(s, args.search_budget is None)} for s in stages]

    def climb(self, *argv, ahead=4, workers=16):
        rc, out, err = self.go("climb", "--ahead", str(ahead), "--workers", str(workers), *argv)
        self.assertEqual(len(self.played), len(set(self.played)), "a battle was played twice")
        self.assertNotIn("wall", out + err)
        return rc, out, err

    def at(self, stage):
        """[(first hero, seed)] of the battles on a stage, in any order."""
        return sorted((h, x) for s, h, x in self.played if s == stage)

    def accepted(self):
        """{stage: (first hero, by)} of what the file counts as covered."""
        doc = self.file()
        heroes = {r["id"]: r["units"][0][1] for r in doc["lineups"]}
        by = {(p["lineup"], p["stage"]): p.get("accept", {}).get("by") for p in doc["played"]}
        return {s: (heroes[i], by[i, s]) for s, i in gp.covered_by(doc).items()}

    @staticmethod
    def form(team, turn):
        """(first hero, squares) of a team on squares turned by so many places."""
        return team[0], (*tpr.SQ[turn:], *tpr.SQ[:turn])

    def squares(self, stage, rows):
        """One run of an older state whose square search played `rows` [(team, turn, seconds, results on the seeds 7 and 8)]."""
        self.store({stage: {}}, state="older", engine="older")
        with records.open_store(self.root / "history") as st:
            for k, (team, turn, secs, results) in enumerate(rows):
                units = json.dumps([["hero", h, x] for h, x in zip(team, self.form(team, turn)[1])])
                for seed, result in zip((7, 8), results):
                    key = f"sq{self.n}-{k}-{seed}"
                    st.db.execute("INSERT INTO battles (battle_key, pack_hash, engine_digest, seed, ults, buff_id, buff_level, uid, "
                                  "account_state, artifact_id, units, hero_blobs, result, damage, battle_secs) VALUES "
                                  "(?,'older','older',?,'\"backstage\"',98,3,?,'older',?,?,'[]',?,1,?)",
                                  (key, seed, tlc.UID, tpr.ART, units, result, secs))
                    st.db.execute("INSERT INTO sightings (battle_key, run_id, pid, seq, source, site, stage, line) "
                                  "VALUES (?,?,1,?,'optimizer','search',?,1)", (key, f"run{self.n}", 100 * k + seed, str(stage)))
            st.db.commit()

    def lose(self, *lost):
        """Every battle is won but those on the (stage, first hero) of `lost`."""
        self.rule = lambda stage, hero, seed: 2 if (stage, hero) in lost else 1


class Climb(Base):
    def test_ten_easy_stages_take_ten_battles_in_one_pass(self):
        self.store(tpr.won(1, start=P))
        rc, out, _ = self.climb(ahead=11)
        self.assertEqual(rc, 0)
        self.assertEqual(self.at(P), sorted((A[0], x) for x in ALL))  # picked there by a search: every seed
        self.assertEqual(sorted(b for b in self.played if b[0] > P), [(P + i, A[0], 7) for i in range(1, 11)])
        self.assertIn("in 1 passes", out)
        self.assertIn("11 of 11 stages accepted, 10 on one battle and 1 on every seed", self.last(out))
        self.assertIn("11 of 11 stages ahead covered by 1 lineups", out)

    def test_the_same_command_again_plays_nothing(self):
        self.store({P: TEAMS})
        self.lose((P + 2, A[0]), *((P + 3, t[0]) for t in (A, B, C)))
        first = self.climb()[1]
        before = self.plan_file.read_bytes()
        rc, out, _ = self.climb()
        self.assertEqual((rc, self.played, self.last(out)), (0, [], self.last(first)))
        self.assertEqual(self.plan_file.read_bytes(), before)

    def test_a_loss_plays_the_reserves_on_that_stage_only_and_the_winner_every_seed(self):
        self.store({P: TEAMS})
        self.lose((P + 2, A[0]))
        rc, _, _ = self.climb(ahead=5)
        self.assertEqual(rc, 0)
        self.assertEqual({(s, h) for s, h, _ in self.played if h != A[0]}, {(P + 2, B[0]), (P + 2, C[0])})
        self.assertEqual(self.at(P + 2), sorted([(A[0], 7), (C[0], 7), *((B[0], x) for x in ALL)]))
        self.assertEqual(self.accepted(), {P: (A[0], "seeds"), P + 1: (A[0], "seconds"), P + 2: (B[0], "seeds"),
                                           P + 3: (A[0], "seconds"), P + 4: (A[0], "seconds")})

    def test_a_reserve_that_loses_a_seed_gives_way_to_the_next_one(self):
        for seed in (8, FRESH[0]):
            with self.subTest(fresh=seed != 8):
                self.plan_file.unlink(missing_ok=True)
                self.store({P: TEAMS})
                self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or (h, x) == (B[0], seed)) else 1
                self.assertEqual(self.climb(ahead=2)[0], 0)
                self.assertEqual(self.accepted()[P + 1], (C[0], "seeds"))

    def test_a_slow_win_plays_every_seed_there_only(self):
        self.store(tpr.won(1, start=P))
        self.secs = lambda stage, hero, seed: 40 if stage == P + 1 else 5
        rc, out, _ = self.climb()
        self.assertEqual((rc, self.at(P + 1)), (0, sorted((A[0], x) for x in ALL)))
        self.assertEqual([self.at(P + i) for i in (2, 3)], [[(A[0], 7)]] * 2)
        self.assertIn("below the level of 95%: stage 22 (91.0%)", self.last(out))

    def test_all_lose_stops_the_line_and_names_the_stage_and_the_other_line_goes_on(self):
        self.ctx["progress"][2] = {"cur": B_FIRST, "point": 1}
        self.ctx["catalog"]["lines"][1]["category"] = 1
        self.store({P: {A: (1, 5), B: (1, 6)}, **tpr.won(1, start=B_FIRST)})
        self.lose((P + 1, A[0]), (P + 1, B[0]))
        rc, out, _ = self.climb(ahead=3)
        self.assertEqual(rc, 0)
        one, two = out.splitlines()[-2:]
        self.assertIn("regular AFK: 1 of 3 stages accepted", one)
        self.assertIn("stage 22 needs a search: 2 lineups tried, none won every seed", one)
        self.assertIn("regular Phantimal: 3 of 3 stages accepted", two)
        self.assertNotIn(P + 1, self.accepted())

    def test_nothing_is_played_beyond_the_window(self):
        self.store(tpr.won(1, start=P))
        self.lose((P + 1, A[0]))
        self.climb(ahead=8, workers=3)
        self.assertEqual({s for s, _, _ in self.played}, {P, P + 1, P + 2})
        self.plan_file.unlink()
        self.rule = lambda *a: 1
        self.assertIn("in 3 passes", self.climb(ahead=8, workers=3)[1])

    def test_a_line_without_a_winner_below_needs_a_search(self):
        self.store({P: {A: (2, 90)}})
        rc, out, _ = self.climb()
        self.assertEqual((rc, self.played), (0, []))
        self.assertIn("0 of 4 stages accepted", self.last(out))
        self.assertIn("stage 21 needs a search: no lineup to carry", self.last(out))

    def test_a_stage_with_a_search_of_its_own_gives_the_reserves(self):
        self.store({P: {A: (1, 5)}, P + 1: {A: (2, 90), D: (1, 9)}})
        self.assertEqual(self.climb()[0], 0)
        self.assertEqual(self.at(P + 1), sorted((D[0], x) for x in ALL))  # the store has A's loss of today

    def test_twenty_reserves_at_the_most(self):
        self.store({P: TEAMS, P + 1: {A: (2, 90)}})
        self.lose(*((P + 1, t[0]) for t in (B, C)))
        with mock.patch("tools.push.RESERVES", 1):
            self.climb()
        self.assertEqual(self.at(P + 1), [(B[0], 7)])

    def test_a_stage_of_several_fields_is_left_out_and_said(self):
        self.ctx["progress"][1] = {"cur": tlc.MULTI - 1, "point": 8}
        self.store(tpr.won(1, start=tlc.MULTI - 1))
        out = self.climb(ahead=3)[1]
        self.assertEqual({s for s, _, _ in self.played}, {tlc.MULTI - 1, tlc.MULTI + 1})
        self.assertIn("2 of 3 stages accepted", self.last(out))
        self.assertIn("of several fields, left out: stage 10", self.last(out))

    def test_the_stages_passed_since_cost_nothing_again(self):
        self.store(tpr.won(1, start=P))
        self.climb(ahead=5)
        self.ctx["progress"][1] = {"cur": P + 2, "point": 22}
        rc, out, _ = self.climb(ahead=4)  # the last one is new
        self.assertEqual((rc, self.played), (0, [(P + 5, A[0], 7)]))


class Previous(Base):
    """A stage without a stored row ahead tries the winners of the stages below it, also those already passed."""

    def assert_tried(self, *heroes):
        rc, out, _ = self.climb(ahead=1)
        self.assertEqual((rc, {h for _, h, _ in self.played}), (0, set(heroes)))
        return out

    def assert_passes_on_every_seed(self):
        self.assertNotIn("needs a search", self.assert_tried(A[0]))
        self.assertEqual(self.at(P), sorted((A[0], x) for x in ALL))
        self.assertEqual(self.accepted(), {P: (A[0], "seeds")})

    def test_a_winner_below_the_position_is_tried_on_every_seed_before_a_search(self):
        self.store(tpr.won(1, start=P - 3))
        self.assert_passes_on_every_seed()

    def test_so_is_one_of_an_older_account_state_and_engine(self):
        self.store(tpr.won(1, start=P - 3), state="older", engine="older")
        self.assert_passes_on_every_seed()

    def test_the_rows_of_another_account_are_never_used(self):
        with mock.patch.object(tlc, "UID", 5):
            self.store(tpr.won(1, start=P - 1))
        self.assertIn("needs a search: no lineup to carry", self.assert_tried())

    def test_the_nearest_stage_first_then_the_fastest_and_no_more_than_the_reserves(self):
        self.store({P - 1: {B: (1, 9), C: (1, 8), D: (2, 1)}, P - 2: {A: (1, 1)}})
        self.rule = lambda *a: 2
        with mock.patch("tools.push.RESERVES", 2):
            self.assertIn("2 lineups tried", self.assert_tried(B[0], C[0]))
        self.assertEqual(self.played[0][1], C[0])
        self.assertIn("3 lineups tried", self.assert_tried(A[0]))

    def test_a_stage_below_with_an_older_win_fills_up_the_reserves(self):
        self.store({P: TEAMS})
        self.store({P - 1: {D: (1, 5)}}, state="older")
        self.lose(*((P + 1, t[0]) for t in (A, B, C)))
        self.assertEqual(self.climb(ahead=2)[0], 0)
        self.assertEqual(self.accepted()[P + 1], (D[0], "seeds"))

    def test_an_older_win_is_no_result_of_today(self):
        self.store(tpr.won(1, start=P - 1), state="older")
        self.rule = lambda *a: 2
        out = self.assert_tried(A[0])
        self.assertIn("0 of 1 stages accepted", self.last(out))
        self.assertIn("stored battles reproduced 0 of 0", out)
        self.assertEqual([p["stored"] for p in self.file()["played"]], [None])
        self.assertEqual((self.climb(ahead=1)[0], self.played), (0, []))

    def test_a_lineup_with_a_hero_not_owned_today_is_left_out(self):
        self.store({P - 1: {(tlc.H[5], *A[1:]): (1, 1), A: (1, 5)}})
        self.assert_tried(A[0])


class Earlier(Base):
    """The wins of an earlier climb, as `tools.history` stores them, once its stages are passed and out of the plan file."""

    def setUp(self):
        super().setUp()
        self.world.meta.update(pack_hash="p", seed_list=[7, 8])
        real = tlc.make_team

        def no_pet():  # a formation here has none, and the host would add the template's: a played row has its formation's id
            mine = real()["self"]
            units = [u for u in mine["slotUnits"] if "campPet" not in u["unitKey"]]
            return lineup.template_team({**mine, "slotUnits": units}, False)
        p = mock.patch.object(tlc, "make_team", no_pet)
        p.start()
        self.addCleanup(p.stop)
        self.store(tpr.won(1, start=P))
        self.fill(P + 1, "a", heroes=OTHER)
        self.lose(*((P + i, A[0]) for i in range(1, 5)))
        with mock.patch.object(lineup, "history_run", lambda args, tool, argv, meta, stages: START_RUN(tool, argv, meta(), stages)), \
                mock.patch.object(lineup, "history_finish", lambda run: run.finish()):
            self.climb(ahead=4)
        self.assertEqual(self.accepted()[P + 3], (OTHER[0], "seconds"))
        self.ctx["progress"][1] = {"cur": P + 4, "point": 24}

    def again(self, **today):
        self.ctx["today"].update(today)
        self.world.meta.update({"uid": self.ctx["today"]["uid"], "account_state": self.ctx["today"]["state"]})
        rc, out, _ = self.climb(ahead=1)
        self.assertEqual(rc, 0)
        return self.last(out)

    def test_a_record_team_is_still_a_reserve_further_up(self):
        for state in ("st", "new"):
            with self.subTest(state):
                self.assertIn("1 of 1 stages accepted", self.again(state=state))
                self.assertEqual(self.accepted()[P + 4], (OTHER[0], "seeds"))

    def test_the_nearest_stage_comes_first_whoever_played_it(self):
        self.store({P + 2: {D: (1, 1)}})
        with mock.patch.object(push, "RESERVES", 1):
            self.again()
        self.assertEqual({h for h, _ in self.at(P + 4)}, {OTHER[0]})

    def test_the_climb_of_another_account_gives_none(self):
        self.assertIn("needs a search: no lineup to carry", self.again(uid=5))
        self.assertEqual(self.played, [])


class Reserves(Base):
    """Which lineups are tried first on a stage that the last winner lost: one reserve, so the order shows."""

    def tried(self, stage, *argv, reserves=1, **more):
        with mock.patch("tools.push.RESERVES", reserves):
            self.assertEqual(self.climb(*argv, **more)[0], 0)
        return {h for h, _ in self.at(stage)}

    def test_the_nearest_search_comes_before_an_older_one_with_more_winners_than_reserves(self):
        self.store({P: {A: (1, 5), C: (1, 6)}})
        self.store({P + 2: {B: (1, 5), D: (1, 6)}})
        self.lose((P + 2, A[0]), (P + 4, A[0]), (P + 4, C[0]))
        self.assertEqual(self.tried(P + 4, ahead=5), {A[0], B[0]})
        self.assertEqual(self.accepted()[P + 4], (B[0], "seeds"))

    def test_a_winner_that_only_the_file_has_there_comes_before_the_stored_ones_further_down(self):
        self.store({P: {A: (1, 5), C: (1, 6), D: (1, 7)}})
        self.lose((P + 2, A[0]), (P + 2, C[0]), (P + 4, A[0]))
        self.tried(P + 2, reserves=2, ahead=4)
        self.assertEqual(self.tried(P + 4, ahead=5), {A[0], D[0]})

    def test_so_does_one_that_was_accepted_there_on_one_battle(self):
        self.store({P: {A: (1, 5), C: (1, 6), D: (1, 7)}})
        self.secs = lambda stage, hero, seed: 15
        self.lose((P + 2, A[0]), (P + 2, C[0]), (P + 4, D[0]))
        self.tried(P + 2, reserves=2, ahead=3)
        self.assertEqual(self.tried(P + 4, ahead=5), {A[0], D[0]})

    def test_a_stored_winner_that_was_not_accepted_there_comes_after_the_others_of_its_stage(self):
        self.store({P: {A: (1, 5)}, P + 1: {B: (1, 5), C: (1, 6), D: (1, 7)}})
        self.rule = lambda s, h, x: 2 if (s, h) in ((P + 1, A[0]), (P + 3, C[0])) or (s, h, x) == (P + 1, B[0], 8) else 1
        self.tried(P + 1, reserves=2, ahead=2)
        self.assertEqual(self.tried(P + 3, ahead=4), {C[0], D[0]})

    def test_one_that_only_lacks_the_other_seeds_there_keeps_its_place(self):
        self.store({P: {A: (1, 5)}, P + 1: {B: (1, 5), C: (1, 6), D: (1, 9)}})
        self.lose((P + 1, A[0]), (P + 3, B[0]))
        self.tried(P + 1, reserves=2, ahead=2)  # C wins the first seed, and B is accepted
        self.assertEqual(self.tried(P + 3, ahead=4), {B[0], C[0]})

    def test_none_is_played_while_a_stage_below_is_not_decided(self):
        self.store({P: TEAMS})
        self.secs = lambda stage, hero, seed: 40 if (stage, hero) == (P + 1, A[0]) else 5 if hero == B[0] else 6
        self.rule = lambda s, h, x: 2 if h == A[0] and (s == P + 2 or (s, x) == (P + 1, 8)) else 1
        self.assertEqual(self.tried(P + 2, reserves=2, ahead=3), {A[0], B[0]})
        self.assertEqual(self.accepted()[P + 2], (B[0], "seconds"))

    def test_what_is_left_of_a_cut_pass_waits_for_the_stages_below(self):
        self.store({P: TEAMS})
        self.lose((P + 2, A[0]))
        real = ladder.play_stages

        def four(tasks, *a):  # A on the three stages, then one of the two reserves on the last one
            for x in real(tasks, *a):
                yield x
                left.pop()
                if not left:
                    raise KeyboardInterrupt
        left = [1] * 4
        with mock.patch.object(ladder, "play_stages", four), mock.patch.object(push, "PART", 1):
            self.assertEqual(self.climb(ahead=3)[0], 130)
        rows = {r["id"]: r["units"][0][1] for r in self.file()["lineups"]}
        one, = {rows[p["lineup"]] for p in self.file()["played"] if p["stage"] == P + 2} - {A[0]}
        # a higher level asks A for every seed on P + 1, where it loses one; the reserve that has played then goes on from there
        self.secs = lambda stage, hero, seed: 5 if hero == one else 7
        self.rule = lambda s, h, x: 2 if h == A[0] and s > P else 1
        self.assertEqual(self.climb("--accept", "1", ahead=3)[0], 0)
        self.assertEqual([self.accepted()[P + i][0] for i in (1, 2)], [one] * 2)
        self.assertEqual({h for h, _ in self.at(P + 2)}, {one})

    def test_a_lineup_planned_as_the_last_winner_but_tried_as_a_reserve_plays_every_seed(self):
        real = ladder.stage_task

        def moved(world, row, group, rows, *a, **k):
            task, facts = real(world, row, group, rows, *a, **k)
            hero = {r["id"]: r["units"][0][1] for r in rows}
            return task, [{**f, "exact": f["exact"] and (row[0], hero[f["id"]]) not in ((P, A[0]), (P + 1, B[0]))} for f in facts]
        self.store({P: {A: (1, 5), B: (1, 6)}})
        with mock.patch.object(ladder, "stage_task", moved):
            self.assertEqual(self.tried(P + 1, reserves=2, ahead=2), {A[0]})
        self.assertEqual(self.accepted(), {P: (B[0], "seeds"), P + 1: (A[0], "seeds")})


class Records(Base):
    """Where the last winner lost, the stage's own record teams are tried beside the reserves, on the record's squares."""
    MOVED = tuple(reversed(tpr.SQ))

    def setUp(self):
        super().setUp()
        self.store(tpr.won(1, start=P))

    def test_a_record_team_passes_a_stage_that_every_reserve_lost_and_goes_on(self):
        self.fill(P + 1, "a", heroes=OTHER, squares=self.MOVED)
        self.lose((P + 1, A[0]))
        rc, out, _ = self.climb(ahead=3)
        self.assertEqual((rc, self.at(P + 1)), (0, sorted([(A[0], 7), *((OTHER[0], x) for x in ALL)])))
        self.assertEqual(self.accepted(), {P: (A[0], "seeds"), P + 1: (OTHER[0], "seeds"), P + 2: (A[0], "seconds")})
        row, = (r for r in self.file()["lineups"] if r["units"][0][1] == OTHER[0])
        self.assertEqual(([u[:3] for u in row["units"]], row["artifact"]),
                         ([["hero", h, s] for h, s in zip(OTHER, self.MOVED)], tlc.ART2))
        self.assertIn("1 stage passed by a record's team", self.last(out))
        again = self.climb(ahead=3)[1]
        self.assertEqual((self.last(again), self.played), (self.last(out), []))

    def test_the_stages_it_is_carried_to_count_too(self):
        self.fill(P + 1, "a", heroes=OTHER)
        self.lose(*((P + i, A[0]) for i in (1, 2)))
        out = self.climb(ahead=3)[1]
        self.assertEqual(self.accepted()[P + 2], (OTHER[0], "seconds"))
        self.assertIn("2 stages passed by a record's team", self.last(out))

    def test_it_plays_in_the_same_pass_as_the_reserves(self):
        self.store({P: TEAMS})
        self.fill(P + 1, "a", heroes=OTHER)
        self.lose((P + 1, A[0]), (P + 1, B[0]), (P + 1, C[0]))
        out = self.climb(ahead=2)[1]
        self.assertIn("pass 2: 1 stages, 3 battles", out)
        self.assertIn("in 3 passes", out)
        self.assertEqual(self.accepted()[P + 1], (OTHER[0], "seeds"))

    def test_one_that_loses_the_fresh_seed_passes_nothing(self):
        self.fill(P + 1, "a", heroes=OTHER)
        self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or x == FRESH[0]) else 1
        out = self.climb(ahead=2)[1]
        self.assertIn("stage 22 needs a search: 2 lineups tried", self.last(out))
        self.assertNotIn("record", self.last(out))

    def test_one_that_won_the_first_seed_beside_the_accepted_one_is_a_reserve_further_up(self):
        self.fill(P + 1, "a", heroes=OTHER)
        self.fill(P + 1, "b", heroes=THIRD)
        self.secs = lambda stage, hero, seed: 5 if hero == OTHER[0] else 6
        self.lose((P + 1, A[0]), (P + 2, A[0]), (P + 2, OTHER[0]))
        self.assertEqual(self.climb(ahead=3)[0], 0)
        self.assertEqual([self.accepted()[P + i] for i in (1, 2)], [(OTHER[0], "seeds"), (THIRD[0], "seeds")])

    def test_one_that_lost_the_first_seed_is_none(self):
        self.fill(P + 1, "a", heroes=OTHER)
        self.fill(P + 1, "b", heroes=THIRD)
        self.lose((P + 1, A[0]), (P + 1, OTHER[0]), (P + 2, A[0]), (P + 2, THIRD[0]))
        self.climb(ahead=3)
        self.assertEqual(self.at(P + 2), sorted([(A[0], 7), (THIRD[0], 7)]))

    def test_what_is_never_played(self):
        self.fill(P + 1, "unowned", heroes=(9999, *A[1:]))
        self.fill(P + 1, "expired", heroes=GONE)
        self.fill(P + 1, "teams", heroes=OTHER, teams=2)
        self.fill(P + 2, "group", heroes=THIRD)  # another stage's group, as that of another mode
        self.lose((P + 1, A[0]))
        out = self.climb(ahead=2)[1]
        self.assertEqual(self.at(P + 1), [(A[0], 7)])
        self.assertIn("stage 22 needs a search: 1 lineup tried", self.last(out))

    def test_no_more_than_the_limit_the_best_copied_first_and_one_lineup_once(self):
        self.fill(P + 1, "a", heroes=THIRD, wins=1)
        self.fill(P + 1, "b", "c", heroes=OTHER, wins=4)
        self.lose((P + 1, A[0]), (P + 1, OTHER[0]), (P + 1, THIRD[0]))
        with mock.patch.object(push, "RECORDS", 1):
            self.climb(ahead=2)
        self.assertEqual(self.at(P + 1), [(A[0], 7), (OTHER[0], 7)])
        self.climb(ahead=2)
        self.assertEqual(self.at(P + 1), [(THIRD[0], 7)])

    def test_a_line_without_any_winner_starts_with_the_record_teams(self):
        self.ctx["progress"][1] = {"cur": tpr.POS, "point": 4}
        self.fill(tpr.POS, "a", heroes=OTHER)
        self.fill(tpr.POS, "b", heroes=THIRD)
        self.lose((tpr.POS, OTHER[0]))
        self.assertEqual(self.climb(ahead=1)[0], 0)
        self.assertEqual(self.at(tpr.POS), sorted([(OTHER[0], 7), *((THIRD[0], x) for x in ALL)]))
        self.assertEqual(self.accepted(), {tpr.POS: (THIRD[0], "seeds")})


class Lower(Base):
    """Where the last winner, the reserves and the record teams lost: the formations that won every search seed on a stage below, on
    the squares where they won. `squares` stores them as a square search does, which no list of winners holds."""

    def setUp(self):
        super().setUp()
        self.store(tpr.won(1, start=P))

    def climb(self, *argv, ahead=2, workers=16):  # one first hero may play on several squares
        return self.go("climb", "--ahead", str(ahead), "--workers", str(workers), *argv)

    def tried(self):
        """{(first hero, squares)} that the file holds on the stage above the start."""
        rows = {r["id"]: (r["units"][0][1], tuple(u[2] for u in r["units"])) for r in self.file()["lineups"]}
        return {rows[p["lineup"]] for p in self.file()["played"] if p["stage"] == P + 1}

    def test_the_nearest_stage_first_then_the_fastest_and_no_more_than_the_limits(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1)), (C, 1, 8, (1, 1)), (D, 1, 1, (1, 2))])  # D lost a seed
        self.squares(P - 3, [(C, 2, 1, (1, 1))])
        self.squares(P - 4, [(D, 2, 1, (1, 1))])
        self.lose(*((P + 1, t[0]) for t in (A, B, C, D)))
        # A won every seed on P itself, so it is the first one of the list, and P the first stage
        before = {self.form(A, 0)}
        for limit, stages, new in ((2, 9, {self.form(C, 1)}), (3, 9, {self.form(B, 1)}), (9, 3, {self.form(C, 2)}),
                                   (9, 9, {self.form(D, 2)})):
            with mock.patch.object(push, "LOWER", limit), mock.patch.object(push, "LOWER_STAGES", stages):
                self.assertEqual(self.climb()[0], 0)
            self.assertEqual(self.tried() - before, new)
            before |= new

    def test_they_play_only_after_the_others_lost_and_then_a_search_is_named(self):
        self.squares(P - 1, [(D, 1, 9, (1, 1))])
        self.fill(P + 1, "a", heroes=OTHER)
        self.lose((P + 1, A[0]))
        self.assertEqual(self.climb()[0], 0)
        self.assertEqual(self.accepted()[P + 1], (OTHER[0], "seeds"))
        self.assertNotIn(D[0], {h for h, _ in self.at(P + 1)})
        self.plan_file.unlink()
        self.lose(*((P + 1, t[0]) for t in (A, D, OTHER)))
        out = self.climb()[1]
        self.assertEqual(self.played[-1], (P + 1, D[0], 7))
        self.assertIn("stage 22 needs a search: 3 lineups tried", self.last(out))
        self.assertEqual((self.climb()[0], self.played), (0, []))

    def test_what_is_never_played(self):
        self.squares(P - 1, [(GONE, 1, 1, (1, 1))])
        with mock.patch.object(tlc, "UID", 5):
            self.squares(P - 2, [(B, 1, 1, (1, 1))])
        self.squares(P + 2, [(C, 1, 1, (1, 1))])  # a stage above
        self.lose((P + 1, A[0]))
        self.climb()
        self.assertEqual(self.at(P + 1), [(A[0], 7)])

    def test_the_winner_plays_ten_fresh_seeds_goes_on_as_the_last_winner_and_a_rerun_plays_nothing(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1)), (C, 1, 9, (1, 1))])
        self.rule = lambda s, h, x: 2 if (s == P + 1 and (h == A[0] or h == C[0] and x == 8) or s > P + 1 and h == A[0]
                                          or (s, x) == (P + 1, FRESH[4])) else 1
        rc, out, _ = self.climb(ahead=4)
        self.assertEqual(rc, 0)
        self.assertEqual(self.at(P + 1), sorted([(A[0], 7), (C[0], 7), (C[0], 8), *((B[0], x) for x in (7, 8, *FRESH))]))
        self.assertEqual(self.accepted()[P + 1], (B[0], "seeds"))
        self.assertEqual([self.accepted()[P + i] for i in (2, 3)], [(B[0], "seconds")] * 2)
        self.assertIn("1 stage passed on squares of a lower stage: stage 22 (won 9 of 10 fresh battles)", self.last(out))
        again = self.climb(ahead=4)[1]
        self.assertEqual((self.played, self.last(again)), ([], self.last(out)))

    def test_a_weak_winner_gives_way_to_the_next_one_and_the_best_is_kept_and_named(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1)), (C, 1, 9, (1, 1)), (D, 1, 9, (1, 1))])
        self.secs = lambda stage, hero, seed: {C[0]: 6, D[0]: 7}.get(hero, 5)
        b, c, d = B[0], C[0], D[0]
        for wins, hero, text, fresh in (({b: 2, c: 5, d: 9}, c, "won 5 of 10 fresh battles)", 2),
                                        ({b: 2, c: 4, d: 3}, c, "won 4 of 10 fresh battles, weak)", 3),
                                        ({b: 0, c: 1, d: 0}, c, "won 1 of 10 fresh battles, weak)", 3)):
            with self.subTest(wins):
                self.plan_file.unlink(missing_ok=True)
                self.rule = lambda s, h, x: 1 if s != P + 1 or h != A[0] and x in (7, 8, *FRESH[:wins[h]]) else 2
                rc, out, _ = self.climb()
                self.assertEqual((rc, self.accepted()[P + 1]), (0, (hero, "seeds")))
                self.assertIn(f"lower stage: stage 22 ({text}", self.last(out))
                self.assertEqual(sum(x == FRESH[9] for _, _, x in self.played), fresh)
                again = self.climb()[1]
                self.assertEqual((self.played, self.last(again)), ([], self.last(out)))

    def test_the_battle_limit_cuts_the_pass_and_the_same_command_goes_on(self):
        self.squares(P - 1, [(B, n, 9, (1, 1)) for n in (1, 2, 3, 4)])
        self.lose((P + 1, A[0]), (P + 1, B[0]))
        rc, out, _ = self.climb("--max-battles", "6")  # three at the start, A, and two of the four
        self.assertEqual((rc, len(self.played), len(self.tried())), (1, 6, 3))
        self.assertIn("stage 22 is not finished", self.last(out))
        rc, out, _ = self.climb("--max-battles", "6")
        self.assertEqual((rc, self.at(P + 1)), (0, [(B[0], 7)] * 2))
        self.assertIn("stage 22 needs a search: 5 lineups tried", self.last(out))

    def cuts(self):
        """Yields each way to cut a climb: a battle limit of n, or Ctrl-C after n tasks came back; until n cuts nothing any more."""
        real = ladder.play_stages
        for n in range(1, 30):
            self.plan_file.unlink(missing_ok=True)
            yield f"limit {n}", self.climb("--max-battles", str(n))[0]
        for n in range(1, 30):
            left = [n]

            def some(tasks, *a):
                for x in real(tasks, *a):
                    yield x
                    left[0] -= 1
                    if not left[0]:
                        raise KeyboardInterrupt
            self.plan_file.unlink(missing_ok=True)
            with mock.patch.object(ladder, "play_stages", some), mock.patch.object(push, "PART", 1):
                yield f"Ctrl-C {n}", self.climb()[0]

    def test_a_climb_cut_among_the_reserves_takes_the_reserve_of_an_uncut_one(self):
        self.store({P: {**TEAMS, D: (1, 8), OTHER: (1, 9)}})
        self.secs = lambda stage, hero, seed: 9 - [A[0], B[0], C[0], D[0], OTHER[0]].index(hero)  # the last one is the fastest
        self.lose((P + 1, B[0]))  # the last winner: the store has an older and slower time of A
        want = self.climb()[1]
        self.assertEqual(self.accepted()[P + 1], (OTHER[0], "seeds"))
        for how, _ in self.cuts():
            with self.subTest(how):
                self.assertEqual(self.last(self.climb()[1]), self.last(want))
                self.assertEqual(self.accepted()[P + 1], (OTHER[0], "seeds"))

    def test_a_climb_cut_anywhere_ends_as_an_uncut_one_and_not_with_a_weak_winner(self):
        self.squares(P - 1, [(t, n, 9, (1, 1)) for n in (1, 2) for t in (B, C, D, OTHER)])
        b, c = B[0], C[0]  # B is the fastest and weak, C wins every battle; the others win one or none
        self.secs = lambda stage, hero, seed: {c: 8, b: 5}.get(hero, 6)
        self.rule = lambda s, h, x: 1 if s != P + 1 or h == c or h == b and x in (7, 8, FRESH[0]) or (h, x) == (D[0], 7) else 2
        want = self.last(self.climb()[1])
        self.assertIn("stage 22 (won 10 of 10 fresh battles)", want)
        cut = set()
        for how, rc in self.cuts():
            with self.subTest(how):
                cut.add(rc)
                rc, out, _ = self.climb()
                self.assertEqual((rc, self.accepted()[P + 1][0], self.last(out)), (0, c, want))
                self.assertEqual((self.climb()[0], self.played), (0, []))
        self.assertEqual(cut, {0, 1, 130})

    def test_a_former_last_winner_that_won_further_up_does_not_start_their_pass(self):
        self.store({P + 1: {C: (1, 5), D: (1, 6)}})
        self.squares(P - 1, [(OTHER, n, 9, (1, 1)) for n in (1, 2, 3, 4)])
        self.secs = lambda stage, hero, seed: 40 if (stage, hero) == (P + 3, A[0]) else 5
        # the first pass plays A on every stage, and it wins the first seed on P + 3, slowly; C goes on from P + 1, where A is no reserve
        self.lose((P + 1, A[0]), (P + 2, A[0]))
        with mock.patch.object(push, "RESERVES", 1):
            self.assertEqual(self.climb(ahead=4)[0], 0)
        self.assertEqual([self.accepted()[P + i][0] for i in (1, 2, 3)], [C[0], C[0], A[0]])
        self.assertEqual({h for h, _ in self.at(P + 3)}, {A[0]})
        self.assertEqual((self.climb(ahead=4)[0], self.played), (0, []))

    def test_nor_does_it_when_it_is_weak_there(self):
        self.store({P + 1: {C: (1, 5), D: (1, 6)}})
        self.squares(P - 1, [(OTHER, n, 9, (1, 1)) for n in (1, 2, 3, 4)])
        self.secs = lambda stage, hero, seed: 40 if (stage, hero) == (P + 3, A[0]) else 5
        weak = {(P + 3, A[0], x) for x in FRESH[1:]}
        for lost, winner in (((), C[0]), ((C[0],), D[0]), ((C[0], D[0]), OTHER[0])):  # the last winner, the reserve, then the formations
            with self.subTest(winner), mock.patch.object(push, "RESERVES", 1):
                self.plan_file.unlink(missing_ok=True)
                self.rule = lambda s, h, x: 2 if h == A[0] and s in (P + 1, P + 2) or s == P + 3 and h in lost or (s, h, x) in weak else 1
                self.assertEqual(self.climb(ahead=4)[0], 0)
                self.assertEqual(self.accepted()[P + 3][0], winner)
                self.assertEqual({h for h, _ in self.at(P + 3)}, {A[0], *lost, winner})
                self.assertEqual((self.climb(ahead=4)[0], self.played), (0, []))

    def test_a_weak_winner_gives_way_also_when_the_task_of_the_last_winner_or_of_a_reserve_raises(self):
        self.store({P + 1: {C: (1, 5), D: (1, 6)}})
        self.squares(P - 1, [(OTHER, n, 9, (1, 1)) for n in (1, 2, 3, 4)])
        self.secs = lambda stage, hero, seed: 40 if (stage, hero) == (P + 3, A[0]) else 5
        weak = {(P + 3, A[0], x) for x in FRESH[1:]}
        for broken, lost, winner in ((C[0], (), D[0]), (C[0], (D[0],), OTHER[0]), (D[0], (C[0],), OTHER[0])):
            with self.subTest(broken=broken, winner=winner), mock.patch.object(push, "RESERVES", 1):
                self.plan_file.unlink(missing_ok=True)
                self.rule = lambda s, h, x: 2 if h == A[0] and s in (P + 1, P + 2) or s == P + 3 and h in lost or (s, h, x) in weak else 1
                with self.raises(broken, stage=P + 3):
                    rc, out, err = self.climb(ahead=5)
                self.assertEqual((rc, err.count("a stage failed")), (3, 1))
                self.assertEqual(self.accepted()[P + 3][0], winner)
                self.assertIn(P + 4, self.accepted())  # the line goes on
                self.assertNotIn("weak", self.last(out))
                self.assertEqual((self.climb(ahead=5)[0], self.played), (0, []))

    def test_after_a_host_error_a_cut_climb_takes_the_formation_of_an_uncut_one(self):
        self.store({P: {A: (1, 5), OTHER: (1, 9)}})
        self.squares(P - 1, [(C, 1, 8, (1, 1)), (D, 1, 9, (1, 1))])  # C is tried first, D is the faster one on the stage
        self.secs = lambda stage, hero, seed: {D[0]: 5, C[0]: 8}.get(hero, 6)
        for bad, lost in ((A[0], OTHER[0]), (OTHER[0], A[0])):  # the last winner has the host error, or the reserve
            self.rule = lambda s, h, x: 1 if s != P + 1 else {bad: None, lost: 2}.get(h, 1)
            for limits in ((), (6,), (6, 1), (6, 1, 1)):  # three at the start, A, the reserve and one of the two formations
                with self.subTest(bad=bad, limits=limits):
                    self.plan_file.unlink(missing_ok=True)
                    for n in limits:
                        self.assertEqual(self.climb("--max-battles", str(n))[0] & 1, 1)
                    self.climb()
                    self.assertEqual(self.accepted()[P + 1], (D[0], "seeds"))
                    before = self.plan_file.read_bytes()
                    self.assertEqual((self.climb()[0], self.played, self.plan_file.read_bytes()), (0, [], before))

    def test_a_winner_of_the_first_seed_with_a_host_error_stays_a_reserve_further_up_after_a_cut(self):
        self.fill(P, "a", heroes=OTHER)
        self.fill(P, "b", heroes=D)
        self.secs = lambda stage, hero, seed: 5 if hero == OTHER[0] else 6  # OTHER is judged first on P, and has its host error there
        self.rule = lambda s, h, x: 2 if h == A[0] or (s, h) == (P + 1, D[0]) else None if (s, h, x) == (P, OTHER[0], 8) else 1
        for n in (99, *range(1, 14)):
            with self.subTest(n):
                self.plan_file.unlink(missing_ok=True)
                self.climb("--max-battles", str(n))
                self.climb()
                self.assertEqual({s: h for s, (h, _) in self.accepted().items()}, {P: D[0], P + 1: OTHER[0]})

    def test_a_host_error_in_a_battle_that_decides_nothing_keeps_the_winner_in_a_rerun(self):
        self.squares(P - 1, [(C, 1, 8, (1, 1)), (D, 1, 9, (1, 1))])
        self.secs = lambda stage, hero, seed: {D[0]: 5, C[0]: 8}.get(hero, 6)
        for wins, winner in ((9, D[0]), (3, C[0])):  # D has a host error, and then wins enough of the others or is weak
            with self.subTest(wins=wins):
                self.plan_file.unlink(missing_ok=True)
                self.rule = lambda s, h, x: 1 if s != P + 1 or h == C[0] else 2 if h == A[0] else None if x == FRESH[9] else (
                    1 if x in (7, 8, *FRESH[:wins]) else 2)
                self.assertEqual((self.climb()[0], self.accepted()[P + 1]), (3, (winner, "seeds")))
                before = self.plan_file.read_bytes()
                self.assertEqual((self.climb()[0], self.played, self.plan_file.read_bytes()), (0, [], before))

    def test_a_host_error_is_played_again_when_nobody_else_won_also_after_two_cuts(self):
        self.squares(P - 1, [(C, 1, 8, (1, 1)), (D, 1, 9, (1, 1))])
        self.rule = lambda s, h, x: 1 if s != P + 1 or h == C[0] and x == 7 else None if h == A[0] else 2
        for n in (5, 1):  # three at the start, A and C; then D
            self.climb("--max-battles", str(n))
        self.assertEqual(self.at(P + 1), [(D[0], 7)])
        self.rule = lambda s, h, x: 1 if s != P + 1 or h == A[0] else 2
        self.assertEqual(self.climb()[0], 0)
        self.assertEqual(self.at(P + 1), [(A[0], 7), (C[0], 8)])
        self.assertEqual(self.accepted()[P + 1], (A[0], "seconds"))

    def test_a_winner_of_every_search_seed_with_a_host_error_on_the_fresh_one_plays_further_up_after_a_cut(self):
        self.store({P: {C: (1, 40)}})
        self.fill(P + 1, "a", heroes=D)
        self.fill(P + 1, "b", heroes=OTHER)
        self.secs = lambda stage, hero, seed: {D[0]: 5, C[0]: 6}.get(hero, 7)  # D is judged first on P + 1; OTHER takes the one reserve's place
        self.rule = lambda s, h, x: (2 if (s, h) == (P + 1, A[0]) or s == P + 2 and h != D[0] else
                                     None if (s, h, x) == (P + 1, D[0], FRESH[0]) else 1)
        with mock.patch.object(push, "RESERVES", 1):
            for n in (99, *range(1, 20)):
                with self.subTest(n):
                    self.plan_file.unlink(missing_ok=True)
                    self.climb("--history", "off", "--max-battles", str(n), ahead=3)
                    self.climb("--history", "off", ahead=3)
                    self.assertEqual({s: h for s, (h, _) in self.accepted().items()}, {P: A[0], P + 1: C[0], P + 2: D[0]})

    def test_a_formation_with_a_host_error_waits_after_a_cut_while_another_one_is_judged(self):
        self.squares(P - 1, [(C, 1, 8, (1, 1)), (D, 1, 9, (1, 1))])
        self.secs = lambda stage, hero, seed: 5 if hero == D[0] else 8
        self.rule = lambda s, h, x: 1 if s != P + 1 or h == C[0] else 2 if h == A[0] else None
        self.climb("--max-battles", "6")  # three at the start, A, C and D
        self.assertEqual(self.at(P + 1), sorted((h, 7) for h in (A[0], C[0], D[0])))
        self.rule = lambda s, h, x: 1  # the error does not come back, and D would be the faster one
        self.assertEqual(self.climb()[0], 0)
        self.assertEqual(self.at(P + 1), sorted((C[0], x) for x in (8, *FRESH)))
        self.assertEqual(self.accepted()[P + 1], (C[0], "seeds"))

    def test_a_weak_winner_with_a_host_error_is_played_again_and_may_be_weak_no_more(self):
        self.squares(P - 1, [(D, 1, 9, (1, 1))])
        wins, last = FRESH[:push.WEAK - 1], [None]
        self.rule = lambda s, h, x: (1 if s != P + 1 or h == D[0] and x in (7, 8, *wins) else
                                     last[0] if (h, x) == (D[0], FRESH[9]) else 2)
        rc, out, _ = self.climb()
        self.assertEqual((rc, self.accepted()[P + 1]), (3, (D[0], "seeds")))
        self.assertIn("won 4 of 10 fresh battles, weak)", self.last(out))
        last[0] = 1
        rc, out, _ = self.climb()
        self.assertEqual((rc, self.at(P + 1)), (0, sorted((D[0], x) for x in (7, 8, *FRESH))))
        self.assertIn("won 5 of 10 fresh battles)", self.last(out))

    def test_a_weak_winner_stays_named_after_run_and_extend(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1))])
        self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or x in FRESH[1:]) else 1
        out = self.climb(ahead=3)[1]
        self.assertIn("stage 22 (won 1 of 10 fresh battles, weak)", self.last(out))
        for command, ahead in (("run", 3), ("run", 2), ("extend", 3)):  # the stage of one battle plays two more
            with self.subTest(command, ahead=ahead):
                rc, _, _ = self.go(command, "--ahead", str(ahead))
                self.assertEqual((rc, len([b for b in self.played if b[0] < P + 2 or b[2] not in (8, FRESH[0])])), (0, 0))
                rc, again, _ = self.climb(ahead=3)
                self.assertEqual((rc, self.played), (0, []))
                self.assertIn("stage 22 (won 1 of 10 fresh battles, weak)", self.last(again))

    def raises(self, *heroes, stage=P + 1):
        """Every task with a lineup of these first heroes on the stage raises."""
        real = ladder._play_stage

        def play(task):
            if task["stage"] == stage and {f["team"][0] for f in task["formations"]} & set(heroes):
                raise RuntimeError("made up")
            return real(task)
        return mock.patch.object(ladder, "_play_stage", play)

    def test_a_task_of_them_that_raises_every_time_does_not_hold_up_the_stage(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1)), (C, 1, 9, (1, 1))])
        self.lose((P + 1, A[0]), (P + 1, C[0]))
        with self.raises(B[0]):
            for played in ([(A[0], 7), (C[0], 7)], []):  # the second time only the one that raises is left
                with mock.patch.object(push, "PART", 1):
                    rc, out, err = self.climb()
                self.assertEqual((rc, self.at(P + 1), err.count("a stage failed")), (3, played, 1))
                self.assertIn("stage 22 needs a search: 2 lineups tried", self.last(out))
                self.assertIn("a host error left formations of lower stages undecided on stage 22", self.last(out))
        self.lose((P + 1, A[0]), (P + 1, C[0]))
        out = self.climb()[1]
        self.assertEqual(self.accepted()[P + 1], (B[0], "seeds"))
        self.assertNotIn("host error", out)

    def test_nor_does_one_that_raises_on_the_other_seeds(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1)), (C, 1, 9, (1, 1))])
        self.secs = lambda stage, hero, seed: 5 if hero == B[0] else 7
        self.lose((P + 1, A[0]))
        real = ladder._play_stage

        def play(task):  # B is the fastest, and its ten fresh battles raise
            if task["stage"] == P + 1 and len(task["seeds"]) == 10 and task["formations"][0]["team"][0] == B[0]:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", play):
            rc, out, _ = self.climb()
        self.assertEqual((rc, self.accepted()[P + 1]), (3, (C[0], "seeds")))

    def test_nor_one_that_won_the_stage_today_behind_the_reserves(self):
        self.squares(P - 1, [(B, 0, 9, (1, 1))])
        self.store({P + 1: {B: (1, 30), C: (1, 5)}})
        self.lose((P + 1, A[0]), (P + 1, C[0]))
        real = ladder._play_stage

        def play(task):  # B wins the first seed, and its other battles raise
            if task["stage"] == P + 1 and task["formations"][0]["team"][0] == B[0] and task["seeds"] != [7]:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", play), mock.patch.object(push, "RESERVES", 1):
            rc, out, _ = self.climb()
        self.assertEqual(rc, 3)
        self.assertIn("stage 22 needs a search", self.last(out))

    def test_a_host_error_of_one_of_them_does_not_keep_the_stage_from_a_search(self):
        self.squares(P - 1, [(B, 1, 9, (1, 1))])
        self.rule = lambda s, h, x: 1 if s == P else None if h == B[0] else 2
        rc, out, _ = self.climb()
        self.assertEqual(rc, 3)
        self.assertIn("stage 22 needs a search", self.last(out))


class Parts(Base):
    """A stage's reserves are played as several tasks."""

    def setUp(self):
        super().setUp()
        self.store({P: {**TEAMS, D: (1, 8), OTHER: (1, 9)}})
        self.sent, self.broken, self.climbers = [], None, []
        real, report = ladder._play_stage, push.Climber.report

        def play(task):
            self.sent.append((task["stage"], len(task["formations"])))
            if len(self.sent) == self.broken:
                raise RuntimeError("made up")
            return real(task)
        for p in (mock.patch.object(ladder, "_play_stage", play), mock.patch.object(push, "PART", 2),
                  mock.patch.object(push.Climber, "report", lambda run: self.climbers.append(run) or report(run))):
            p.start()
            self.addCleanup(p.stop)
        self.lose((P + 1, A[0]), (P + 1, B[0]))

    def counts(self):
        run = self.climbers[-1]
        return run.stages_played, run.battles_played, run.failed, run.battles_lost

    def test_the_parts_give_what_one_task_gives(self):
        out = self.climb(ahead=2)[1]
        self.assertEqual(self.sent, [(P, 1), (P + 1, 1), (P + 1, 2), (P + 1, 2), (P + 1, 1)])
        self.assertIn("pass 2: 1 stages, 4 battles", out)
        self.assertEqual(self.counts(), (4, 10, 0, 0))
        doc, played = self.file(), sorted(self.played)
        self.plan_file.unlink()
        self.sent.clear()
        again = self.climb(ahead=2, workers=1)[1]  # no more parts than workers
        self.assertIn((P + 1, 4), self.sent)
        self.assertEqual((self.last(again), sorted(self.played)), (self.last(out), played))
        self.assertEqual({**self.file(), "inputs": 0}, {**doc, "inputs": 0})

    def test_a_part_that_fails_ends_the_stage_and_the_others_are_kept(self):
        for self.broken in (3, 4):  # the first one, the last one
            with self.subTest(self.broken):
                self.plan_file.unlink(missing_ok=True)
                self.sent.clear()
                rc, out, err = self.climb(ahead=2)
                self.assertEqual((rc, err.count("a stage failed")), (3, 1))
                self.assertIn("stage 22 had a host error, nothing decided", self.last(out))
                self.assertEqual(self.counts(), (3, 6, 1, 2))
                self.assertNotIn(P + 1, self.accepted())
                self.assertEqual(len([p for p in self.file()["played"] if p["stage"] == P + 1]), 3)

    def test_two_parts_that_fail_are_one_stage(self):
        real = ladder._play_stage

        def fails(task):
            if task["stage"] == P + 1 and len(task["formations"]) == 2:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", fails):
            rc, _, err = self.climb(ahead=2)
        self.assertEqual((rc, err.count("a stage failed"), self.counts()), (3, 1, (2, 4, 1, 4)))

    def test_at_least_four_lineups_in_a_part(self):
        for lineups, workers, sizes in ((1, 16, [1]), (7, 16, [7]), (8, 16, [4, 4]), (9, 16, [5, 4]), (35, 2, [18, 17]),
                                        (35, 16, [5, 5, 5, 4, 4, 4, 4, 4])):
            with mock.patch.object(push, "PART", PART):
                got = push.parts({"stage": 1, "seeds": [7], "formations": list(range(lineups))}, workers)
            self.assertEqual([len(t["formations"]) for t in got], sizes)
            self.assertEqual(sorted(f for t in got for f in t["formations"]), list(range(lineups)))
            self.assertEqual({(t["stage"], *t["seeds"]) for t in got}, {(1, 7)})


class File(Base):
    """What the plan file counts as covered, and what a climb makes of a file that holds more than its own pairs."""

    def test_a_stage_that_no_lineup_passed_is_not_covered(self):
        self.store({P: {A: (1, 5), B: (1, 6)}})
        self.rule = lambda s, h, x: 1 if s == P else None if h == A[0] else 2 if x == FRESH[0] else 1
        out = self.climb(ahead=2)[1]
        self.assertIn("1 of 2 stages accepted", self.last(out))
        self.assertEqual(set(self.accepted()), {P})
        self.assertIn("1 of 2 stages ahead covered", out)

    def test_run_goes_on_from_a_file_with_a_stage_of_no_winner(self):
        for ahead, more in ((4, ()), (4, ("--max-battles", "3")), (2, ()), (1, ("--max-battles", "3"))):
            with self.subTest(ahead=ahead, more=more):
                self.plan_file.unlink(missing_ok=True)
                self.store({P: {A: (1, 5)}, P + 1: {A: (2, 90)}, P + 3: {D: (1, 5)}})
                self.lose((P + 1, A[0]))
                self.climb(workers=2)
                rc, _, err = self.run_(*more, ahead=ahead)
                self.assertIn(rc, (0, 1), err)
                self.assertEqual(self.file()["lines"][0]["segments"][-1]["last"], P + 3)

    def test_a_raised_level_also_judges_the_stages_above_the_one_where_the_line_stops(self):
        self.store(tpr.won(1, start=P))
        self.lose((P + 1, A[0]))
        self.climb()
        self.assertEqual(set(self.accepted()), {P, P + 2, P + 3})
        self.climb("--accept", "1")
        self.assertEqual(set(self.accepted()), {P})

    def test_of_two_accepted_lineups_the_last_winner_goes_on(self):
        self.store({P: {B: (1, 5)}, P + 1: {A: (1, 5)}})  # A has the smaller id
        self.run_(ahead=2)
        self.store({P + 1: {B: (1, 1)}})
        self.run_(ahead=2)
        self.assertEqual(self.played, [(P + 1, B[0], x) for x in (7, 8, tpr.HELD[0])])
        self.climb(ahead=3)
        self.assertEqual({s: h for s, (h, _) in self.accepted().items()}, {P: B[0], P + 1: B[0], P + 2: B[0]})

    def test_a_stored_winner_beyond_the_end_that_cannot_be_made_is_left_out(self):
        self.store({P: {A: (1, 5)}, P + 3: {D: (1, 5)}})
        self.lose((P + 1, A[0]))
        real = push.formation_units

        def refuse(units, tpl):
            if units[0][1] == D[0]:
                raise ValueError("made up")
            return real(units, tpl)
        with mock.patch.object(push, "formation_units", refuse):
            rc = self.climb(workers=2)[0]
        self.assertEqual((rc, set(self.accepted())), (0, {P}))
        self.assertEqual(self.file()["lines"][0]["segments"][-1]["lineup"], None)


class Day(Base):
    """`--when DATE` is also the day of the daily buff, unless `--buff-date` names one."""

    def test_the_battles_play_the_buff_of_that_day(self):
        self.store(tpr.won(1, start=P))
        real, seen, day = records._setup, [], ("--when", "2026-12-05")
        with mock.patch.object(records, "_setup", lambda args: seen.append(args.buff_date) or real(args)):
            for command in ("run", "extend", "climb"):
                for argv in (day, ("--when", "1700000000"), (*day, "--buff-date", "template"), (*day, "--buff-date", "now"), (),
                             ("--buff-date", "2026-12-06")):
                    self.go(command, "--ahead", "1", "--workers", "1", *argv)
                self.assertEqual(seen, ["auto@2026-12-05", "auto@1700000000", "template", "now", "auto", "2026-12-06"], command)
                seen.clear()

    def test_pairs_of_another_days_buff_are_dropped_and_said_in_one_line(self):
        self.store(tpr.won(1, start=P))
        for command in ("climb", "run", "extend"):
            with self.subTest(command):
                self.plan_file.unlink(missing_ok=True)
                self.world.meta["buff"] = [97, 3, "template"]
                self.climb(ahead=2)
                self.assertNotIn("another day's buff", self.go(command, "--ahead", "2", "--workers", "1")[1])
                pairs = len(self.file()["played"])
                self.world.meta["buff"] = [98, 3, "template"]
                out = self.go(command, "--ahead", "2", "--workers", "1")[1]
                self.assertEqual(out.count(f"another day's buff and left out of this plan: {pairs} pairs"), 1, out)


class Level(Base):
    def test_usage(self):
        for p in ("0", "1.01", "-1", "nan", "x"):
            self.assertEqual(self.climb("--accept", p)[0], 2, p)
        self.assertEqual(self.go("climb", "--stage", str(P))[0], 2)
        self.assertFalse(hasattr(self, "loaded"))

    def test_luajit_is_refused_before_the_game_loads(self):
        with mock.patch.object(luajit, "selected", return_value=True):
            rc, _, err = self.climb()
        self.assertEqual(rc, 2)
        self.assertIn("LuaJIT", err)
        self.assertFalse(hasattr(self, "loaded"))

    def test_level_1_plays_every_seed_and_a_raised_level_only_the_others(self):
        self.store(tpr.won(1, start=P))
        self.climb(ahead=3)
        self.climb("--accept", "1", ahead=3)
        self.assertEqual(sorted(self.played), sorted((P + i, A[0], x) for i in (1, 2) for x in ALL[1:]))
        self.assertEqual({by for _, by in self.accepted().values()}, {"seeds"})


class Audit(Base):
    def setUp(self):
        super().setUp()
        self.ctx["progress"][1] = {"cur": AUDITED - 1, "point": 34}
        self.store({AUDITED - 1: TEAMS})

    def test_the_audited_stage_plays_the_other_seeds_and_ten_fresh_ones(self):
        self.rule = lambda s, h, x: 2 if (s, x) == (AUDITED, FRESH[0]) else 1
        rc, out, _ = self.climb(ahead=2)
        self.assertEqual((rc, self.at(AUDITED)), (0, sorted((A[0], x) for x in (7, 8, *FRESH))))
        self.assertEqual(self.accepted()[AUDITED], (A[0], "seconds"))
        self.assertIn("audited: 1 stage, lost 1 of 11 battles", self.last(out))
        self.assertEqual(self.climb(ahead=2)[0::2], (0, mock.ANY))
        self.assertEqual(self.played, [])

    def test_a_search_seed_lost_in_an_audit_loses_the_stage(self):
        self.rule = lambda s, h, x: 2 if (s, h, x) == (AUDITED, A[0], 8) else 1
        rc, out, _ = self.climb(ahead=2)
        self.assertEqual((rc, self.accepted()[AUDITED]), (0, (B[0], "seeds")))
        self.assertIn("audited: 1 stage, lost 1 of 11 battles", self.last(out))

    def test_an_audit_that_loses_fresh_battles_decides_nothing(self):
        self.squares(AUDITED - 1, [(D, 1, 9, (1, 1))])
        self.rule = lambda s, h, x: 2 if s == AUDITED and x in FRESH[1:] else 1
        out = self.climb(ahead=2)[1]
        self.assertEqual((self.accepted()[AUDITED], {h for h, _ in self.at(AUDITED)}), ((A[0], "seconds"), {A[0]}))
        self.assertIn("lost 9 of 11 battles", self.last(out))

    def test_an_audit_whose_stage_fails_is_sent_once_a_run(self):
        real = ladder._play_stage

        def fails(task):
            if task["stage"] == AUDITED and 7 not in task["seeds"]:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", fails):
            rc, out, err = self.climb("--max-battles", "100", ahead=3)
        self.assertEqual((rc, err.count("a stage failed")), (3, 1))
        self.assertIn("3 of 3 stages accepted", self.last(out))
        self.assertEqual((self.climb(ahead=3)[0], self.at(AUDITED)), (0, sorted((A[0], x) for x in (8, *FRESH))))


class Stops(Base):
    def setUp(self):
        super().setUp()
        self.store(tpr.won(1, start=P))

    def test_an_interrupt_keeps_what_was_accepted_and_the_rest_is_played_later(self):
        real = ladder.play_stages

        def three(tasks, *a):
            yield from real(tasks[:3], *a)
            raise KeyboardInterrupt
        with mock.patch.object(ladder, "play_stages", three):
            rc, _, err = self.climb(ahead=6)
        self.assertEqual(rc, 130)
        self.assertIn("push climb: interrupted", err)
        rc, out, _ = self.climb(ahead=6)
        self.assertEqual((rc, sorted(self.played)), (0, [(P + i, A[0], 7) for i in (3, 4, 5)]))

    def test_the_battle_limit(self):
        rc, out, err = self.climb("--max-battles", "4", ahead=3)
        self.assertEqual((rc, len(self.played)), (1, 4))  # the start, and one stage
        self.assertIn("limit of 4 battles", err)
        self.assertIn("2 of 3 stages accepted", self.last(out))
        self.assertIn("stage 23 is not finished", self.last(out))
        self.assertEqual((self.climb(ahead=3)[0], self.played), (0, [(P + 2, A[0], 7)]))

    def test_two_lines_use_up_the_limit_together(self):
        self.ctx["progress"][2] = {"cur": B_FIRST + 2, "point": 3}
        self.ctx["catalog"]["lines"][1]["category"] = 1
        self.store(tpr.won(1, start=B_FIRST + 2))
        for stage in (P - 1, B_FIRST + 1):
            self.squares(stage, [(t, n, 9, (1, 1)) for n in (1, 2, 3) for t in (B, C, D)])
        self.rule = lambda s, h, x: 1 if s in (P, B_FIRST + 2) else 2
        every = self.go("climb", "--ahead", "2")
        self.assertEqual((every[0], len(self.played)), (0, 26))  # of each line three at the start, one that loses, and nine
        for n in range(8, 26):  # below 8 a start of three battles may not fit
            with self.subTest(n):
                self.plan_file.unlink()
                rc, _, err = self.go("climb", "--ahead", "2", "--max-battles", str(n))
                self.assertEqual((rc, len(self.played)), (1, n))
                self.assertIn(f"limit of {n} battles", err)
                rc, out, _ = self.go("climb", "--ahead", "2")
                self.assertEqual((rc, len(self.played), out.splitlines()[-2:]), (0, 26 - n, every[1].splitlines()[-2:]))

    def test_a_line_whose_battles_do_not_fit_leaves_the_limit_to_the_other_line(self):
        self.ctx["progress"][2] = {"cur": B_FIRST + 2, "point": 3}
        self.ctx["catalog"]["lines"][1]["category"] = 1
        self.store({B_FIRST + 2: {A: (1, 5), OTHER: (1, 9)}})
        self.squares(P - 1, [(C, 1, 9, (1, 1))])
        self.squares(B_FIRST + 1, [(t, 1, 9, (1, 1)) for t in (B, C, D)])
        # one line: A loses, C wins and needs ten fresh battles at once; the other: A and OTHER lose, then B, C and D win one each
        self.rule = lambda s, h, x: 1 if s in (P, B_FIRST + 2) or (s == P + 1 and h == C[0]) or (
            s == B_FIRST + 3 and h in (B[0], C[0], D[0]) and x == 7) else 2
        rc, _, err = self.go("climb", "--ahead", "2", "--max-battles", "18")
        self.assertEqual((rc, len([s for s, _, _ in self.played if s < B_FIRST]), len([s for s, _, _ in self.played if s >= B_FIRST])),
                         (1, 6, 11))
        self.assertIn("limit of 18 battles", err)
        self.assertEqual((self.go("climb", "--ahead", "2")[0], len(self.played)), (0, 10))

    def test_a_host_error_is_never_a_win_nor_a_reason_to_search(self):
        self.rule = lambda s, h, x: None if s == P + 1 else 1
        rc, out, _ = self.climb()
        self.assertEqual(rc, 3)
        self.assertNotIn("needs a search", out)
        self.assertIn("stage 22 had a host error, nothing decided", self.last(out))
        self.assertNotIn(P + 1, self.accepted())
        self.rule = lambda *a: 1
        self.assertEqual((self.climb()[0], self.played), (0, [(P + 1, A[0], 7)]))

    def test_a_host_error_of_a_stored_winner_beyond_the_end_covers_nothing_in_a_rerun(self):
        self.store({P: {A: (1, 5)}, P + 2: {A: (1, 5)}})
        self.rule = lambda s, h, x: {P + 1: 2, P + 2: None}.get(s, 1)
        self.assertEqual(self.climb(ahead=3)[0], 3)
        before = self.plan_file.read_bytes()
        self.assertEqual((self.climb(ahead=3)[0], self.played, set(self.accepted())), (0, [], {P}))
        self.assertEqual(self.plan_file.read_bytes(), before)

    def test_a_rerun_plays_a_host_error_of_a_former_last_winner_again_before_it_names_a_search(self):
        self.store({P: {A: (1, 9), C: (1, 5)}, P + 1: {B: (1, 5), D: (1, 6), C: (1, 7)}})
        # C starts, and plays P + 1 before it loses P; there it is the third reserve
        lost = {(P, C[0], 8), *((P + 1, t[0], 7) for t in (A, B, D))}
        self.rule = lambda *b: None if b == (P + 1, C[0], 7) else 2 if b in lost else 1
        with mock.patch.object(push, "RESERVES", 2):
            for _ in range(3):
                rc, out, _ = self.climb(ahead=2)
                self.assertEqual((rc, (C[0], 7) in self.at(P + 1)), (3, True))
                self.assertIn("stage 22 had a host error, nothing decided", self.last(out))
            self.rule = lambda *b: 2 if b in lost else 1
            self.assertEqual(self.climb(ahead=2)[0], 0)
        self.assertEqual(self.accepted()[P + 1], (C[0], "seeds"))

    def test_a_host_error_at_the_start_of_a_line_lets_the_others_play_before_one_is_judged(self):
        self.store({P: {A: (1, 5), B: (1, 6)}})
        self.fill(P + 1, "a", heroes=OTHER)
        self.assertEqual(self.go("extend", "--ahead", "2", "--max-battles", "2")[0], 1)
        self.assertEqual(self.at(P + 1), sorted([(A[0], 7), (B[0], 7)]))
        self.ctx["progress"][1] = {"cur": P + 1, "point": 21}  # the line starts where both won the first seed
        self.secs = lambda stage, hero, seed: 5 if hero == OTHER[0] else 6
        self.rule = lambda s, h, x: None if h == A[0] else 1
        self.assertEqual(self.climb(ahead=1)[0], 3)
        self.assertEqual(self.accepted(), {P + 1: (OTHER[0], "seeds")})
        self.assertNotIn((B[0], 8), self.at(P + 1))

    def test_a_failed_stage_is_not_played_again_in_the_run(self):
        real = ladder._play_stage

        def fails(task):
            if task["stage"] == P + 1:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", fails):
            rc, out, err = self.climb()
        self.assertEqual((rc, err.count("a stage failed")), (3, 1))
        self.assertNotIn("needs a search", out)

    def test_a_lineup_that_cannot_stand_there_is_lost_without_a_battle(self):
        real = ladder.stage_task

        def moved(world, row, *a, **k):
            task, facts = real(world, row, *a, **k)
            return task, [{**f, "exact": f["exact"] and row[0] != P + 1} for f in facts]
        with mock.patch.object(ladder, "stage_task", moved):
            rc, out, _ = self.climb()
        self.assertEqual((rc, self.at(P + 1)), (0, []))
        self.assertIn("stage 22 needs a search: 1 lineup tried", self.last(out))

    def test_run_goes_on_from_the_file_by_its_own_rule(self):
        self.climb(ahead=3)
        self.rule = lambda s, h, x: 2 if (s, x) == (P + 1, 8) else 1
        rc, out, _ = self.run_(ahead=3)
        self.assertEqual((rc, sorted({(s, x) for s, _, x in self.played})),
                         (0, sorted((P + i, x) for i in (1, 2) for x in ALL[1:])))
        self.assertEqual(set(self.accepted()), {P, P + 2})


class Search(Base):
    """`--searches N`: the process of `tools.stage_pngs` is faked, the file it saves and its rows in the store are made
    here. `self.found` gives a search's result: {(stage, whether it is the full one): (ranking, placed, more)}, a row
    being (team, wins of 2)."""
    ALL_LOSE = ((A, 0), (B, 0)), ((C, 1),), {}
    PART = ((A, 0),), ((C, 1),), {"searched": {"played": 200, "of": 300, "order": "speed"}}

    def setUp(self):
        super().setUp()
        self.started, self.found, self.code = [], {}, 0
        self.store(tpr.won(1, start=P))
        test = self

        class Child:
            def __init__(self, argv, **kw):
                self.argv, self.stage = argv, int(argv[3])
                self.full = "--search-order" in argv
                test.started.append((self.stage - tlc.FIRST + 1, "full" if self.full else "short"))

            def wait(self):
                if callable(test.code):
                    test.code()
                if not test.code:
                    test.save(self.stage, self.full)
                return test.code

            def poll(self):
                return 0
        self.child = Child
        p = mock.patch.object(push.subprocess, "Popen", lambda *a, **k: self.child(*a, **k))
        p.start()
        self.addCleanup(p.stop)

    def save(self, stage, full):
        ranking, placed, more = self.found[stage, full]
        row = lambda t, wins: {"team": list(t), "wins": wins, "seeds": 2, "damage": 5}  # noqa: E731
        doc = {"ranking": [row(*r) for r in ranking], "placed": [{**row(*r), "order": list(r[0])} for r in placed],
               "artifacts": [], "phase1": {"battles": 9, "wins": 0, "host_errors": 0}, "place_skipped": not placed, **more}
        part = budget.played(doc.get("searched")) and not any(w == 2 for _, w in (*ranking, *placed))
        path = self.path(stage, full)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"inputs": {}, "stages": {} if part else {str(stage): doc},
                                    **({"partial": {str(stage): doc}} if part else {})}), encoding="utf-8")
        self.store({stage: {t: (1 if w else 2, 5) for t, w in ranking}})

    def search(self, *argv, n=3, ahead=3):
        self.started.clear()
        return self.climb("--searches", str(n), *argv, ahead=ahead)

    def climb(self, *argv, ahead=4, workers=16):
        rc, out, err = self.go("climb", "--ahead", str(ahead), "--workers", str(workers), *argv)
        self.assertEqual(len(self.played), len(set(self.played)), "a battle was played twice")
        return rc, out, err

    def test_without_the_option_no_search_starts(self):
        self.lose((P + 1, A[0]))
        out = self.climb()[1]
        self.assertEqual(self.started, [])
        self.assertIn("stage 22 needs a search: 1 lineup tried", self.last(out))

    def test_a_winner_is_a_new_reserve_and_the_climb_goes_on(self):
        self.lose((P + 1, A[0]), (P + 2, A[0]))
        self.found[P + 1, False] = ((B, 2), (A, 0)), (), {"searched": {"played": 200, "of": 300, "order": "speed"}}
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started), (0, [(22, "short")]))
        self.assertEqual(self.accepted(), {P: (A[0], "seeds"), P + 1: (B[0], "seeds"), P + 2: (B[0], "seconds")})
        self.assertIn("3 of 3 stages accepted", self.last(out))
        self.assertEqual((self.search()[0], self.started, self.played), (0, [], []))

    def test_a_lineup_that_lost_a_seed_beside_its_host_error_is_not_played_again_and_the_stage_is_searched(self):
        self.store({P: {C: (1, 1)}})
        c = {7: None, 8: 1, FRESH[0]: 2}
        self.rule = lambda s, h, x: c[x] if h == C[0] else 2
        rc, out, _ = self.climb(ahead=1)
        self.assertEqual((rc, self.at(P)), (3, sorted([(A[0], 7), *((C[0], x) for x in ALL)])))
        self.assertIn("stage 21 needs a search: 2 lineups tried", self.last(out))
        rc, again, _ = self.climb(ahead=1)
        self.assertEqual((rc, self.played, self.last(again)), (0, [], self.last(out)))
        self.found[P, False] = self.found[P, True] = self.ALL_LOSE
        self.search(ahead=1)
        self.assertEqual(self.started[:1], [(21, "short")])

    def test_the_command_of_a_search(self):
        self.lose((P + 1, A[0]))
        self.found.update({(P + 1, False): self.PART, (P + 1, True): self.ALL_LOSE})
        seen, child = [], self.child
        self.child = lambda argv, **kw: seen.append((argv, kw["cwd"])) or child(argv, **kw)
        self.search("--account-from", "none")
        rest = ["--seeds", "3", "--ults", "backstage", "--buff-date", "auto", "--workers", "16", "--lower-formations", "off",
                "--ended-hires", str(GONE[0]), "--account-from", "none"]
        tool = [sys.executable, "-m", "tools.stage_pngs", str(P + 1), "--no-pictures", "--acct", "acct1"]
        self.assertEqual(seen, [([*tool, *rest], str(REPO_ROOT)), ([*tool, "--search-order", "speed", *rest], str(REPO_ROOT))])

    def test_the_saved_file_is_looked_up_with_the_options_that_the_search_reads(self):
        keys = []

        def infos(stages, args, ctx, shared=True):
            keys.append((stages, ctx["opts"], args.acct, args.account_from, args.seed_from, args.captures))
            return [{"stage": P, "path": Path("x"), "saved": True}]
        args = push.build_parser().parse_args(["climb", "--acct", "acct1", "--account-from", "none", "--captures", "cap"])
        args.workers = 4
        store = self.root / "store"
        store.mkdir()
        (store / "battles.db").touch()
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(store)}), \
                mock.patch.object(stage_pngs, "stage_infos", infos), mock.patch.object(stage_pngs, "_run"), \
                mock.patch.object(stage_pngs, "_context", lambda a: {"opts": stage_pngs._opts(a), "caps": []}), \
                contextlib.redirect_stdout(io.StringIO()):
            for full in (False, True):
                searches = push.Searches(args, args.captures)
                searches.path(P, full)
                stage_pngs.main(searches.argv(P, full)[3:])
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(keys[2], keys[3])
        self.assertEqual([k[1].get("search_budget") for k in keys], [200, 200, None, None])
        self.assertNotEqual(keys[0], keys[2])

    def test_a_short_search_without_a_winner_is_followed_by_the_full_one_which_counts_as_the_same(self):
        self.lose((P + 1, A[0]))
        self.found.update({(P + 1, False): self.PART, (P + 1, True): self.ALL_LOSE})
        rc, out, _ = self.search(n=1)
        self.assertEqual((rc, self.started), (0, [(22, "short"), (22, "full")]))
        self.assertIn("stage 22 is the wall", out)

    def test_a_short_search_that_went_on_to_every_team_is_the_full_one(self):
        self.lose((P + 1, A[0]))
        self.found[P + 1, False] = *self.ALL_LOSE[:2], {"searched": {"played": 300, "of": 300, "order": "speed"}}
        out = self.search()[1]
        self.assertEqual(self.started, [(22, "short")])
        self.assertIn("stage 22 is the wall", out)

    def test_the_wall_report_and_a_rerun_that_costs_nothing(self):
        self.lose((P + 1, A[0]))
        self.found.update({(P + 1, False): self.PART, (P + 1, True): self.ALL_LOSE})
        _, out, _ = self.search()
        self.assertIn("stage 22 is the wall: the best team won 1 of 2 seeds (order: Hero 2, Hero 0, Hero 1, Hero 3, Hero 4)", out)
        commands = [x.split("-m ")[1].split(" (")[0].split() for x in out.splitlines() if x.startswith("    ") and " -m " in x]
        self.assertGreater(len(commands), 2)
        for module, *argv in commands:
            text = io.StringIO()
            head = argv[:1] if module == "tools.ladder" else []
            with contextlib.redirect_stdout(text), self.assertRaises(SystemExit):
                importlib.import_module(module).main([*head, "--help"])
            for option in (x for x in argv if x.startswith("--")):
                self.assertIn(option, text.getvalue(), module)
        before = self.plan_file.read_bytes()
        rc, again, _ = self.search()
        self.assertEqual((rc, self.started, self.played), (0, [], []))
        self.assertIn("stage 22 is the wall", again)
        self.assertEqual(self.plan_file.read_bytes(), before)

    def test_the_line_stops_at_the_wall_and_the_other_line_goes_on_with_a_search_of_its_own(self):
        self.ctx["progress"][2] = {"cur": B_FIRST, "point": 1}
        self.ctx["catalog"]["lines"][1]["category"] = 1
        self.store(tpr.won(1, start=B_FIRST))
        self.lose((P + 1, A[0]), (B_FIRST + 1, A[0]))
        self.found.update({(P + 1, False): self.PART, (P + 1, True): self.ALL_LOSE,
                           (B_FIRST + 1, False): (((B, 2),), (), {})})
        rc, out, _ = self.search(n=2)
        self.assertEqual((rc, len(self.started)), (0, 3))
        self.assertIn("regular AFK: 1 of 3 stages accepted", out)
        self.assertIn("regular Phantimal: 3 of 3 stages accepted", out)

    def test_no_more_stages_than_asked_are_searched(self):
        self.lose((P + 1, A[0]), (P + 2, A[0]), (P + 2, B[0]))
        self.found[P + 1, False] = ((B, 2),), (), {}
        rc, out, _ = self.search(n=1)
        self.assertEqual((rc, self.started), (0, [(22, "short")]))
        self.assertIn("stage 23 needs a search", out)

    def test_what_is_never_a_wall(self):
        error = {"phase1": {"battles": 9, "wins": 0, "host_errors": 1}}
        artifact = {"artifacts": [{"order": list(C), "ranking": [
            {"artifact": 2, "level": 10, "wins": 1, "seeds": 2, "damage": 5, "host_errors": 1}]}]}
        for name, full in (("partial", self.PART), ("without its placement", (self.ALL_LOSE[0], (), {})),
                           ("host errors", (*self.ALL_LOSE[:2], error)),
                           ("a host error with another artifact", (*self.ALL_LOSE[:2], artifact))):
            with self.subTest(name):
                self.plan_file.unlink(missing_ok=True)
                for x in (False, True):
                    self.path(P + 1, x).unlink(missing_ok=True)
                self.lose((P + 1, A[0]))
                self.found.update({(P + 1, False): self.PART, (P + 1, True): full})
                rc, out, _ = self.search()
                self.assertEqual((rc, self.started), (0, [(22, "short"), (22, "full")]))
                self.assertNotIn("wall", out)
                self.assertIn("stage 22 is not decided", out)
                self.assertEqual((self.search()[0], self.started), (0, []))

    def test_a_search_that_fails_passes_its_exit_code_on_and_is_no_wall(self):
        self.lose((P + 1, A[0]))
        for code, rc in ((1, 1), (4, 4), (-9, 137)):
            self.code = code
            got, out, err = self.search()
            self.assertEqual((got, self.started), (rc, [(22, "short")]))
            self.assertNotIn("wall", out)
            self.assertIn(f"the search ended with exit code {rc}", err)
            self.assertNotIn(P + 1, self.accepted())

    def test_an_interrupted_search_exits_130_and_the_same_command_goes_on(self):
        self.lose((P + 1, A[0]))

        def interrupt():
            self.code = 130
            raise KeyboardInterrupt
        self.code = interrupt
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started), (130, [(22, "short")]))
        self.assertNotIn("wall", out)
        self.code, self.found[P + 1, False] = 0, (((B, 2),), (), {})
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started, set(self.accepted())), (0, [(22, "short")], {P, P + 1, P + 2}))
        self.assertNotIn(P, {s for s, _, _ in self.played})

    def test_a_result_that_is_not_saved_is_no_wall_and_no_endless_loop(self):
        self.lose((P + 1, A[0]))
        with mock.patch.object(self.__class__, "save", lambda *a: None):
            rc, out, _ = self.search()
        self.assertEqual((rc, self.started), (0, [(22, "short"), (22, "full")]))
        self.assertIn("stage 22 is not decided", out)

    def test_a_stage_won_only_on_searched_squares_is_passed_and_counted_and_not_carried(self):
        self.lose((P + 1, A[0]))
        self.found[P + 1, False] = ((A, 0),), ((C, 2),), {}
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started), (0, [(22, "short")]))
        self.assertEqual(self.accepted(), {P: (A[0], "seeds"), P + 2: (A[0], "seconds")})
        self.assertIn("2 of 3 stages accepted", self.last(out))
        self.assertIn("1 stage passed by a search alone (on searched squares, with another artifact or a record's team), not carried: stage 22", self.last(out))
        self.assertNotIn("needs a search", out)
        self.assertEqual((self.search()[0], self.started, self.played), (0, [], []))

    def test_a_search_winner_that_loses_the_fresh_seed_is_no_wall_and_passes_nothing(self):
        self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or x == FRESH[0]) else 1
        self.found.update({(P + 1, x): (((B, 2),), (), {}) for x in (False, True)})
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started), (0, [(22, "short"), (22, "full")]))
        self.assertIn("stage 22 is not decided", out)
        self.assertNotIn(P + 1, self.accepted())

    def assert_not_decided(self, why, *result):
        self.found.update({(P + 1, x): result for x in (False, True)})
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started), (0, [(22, "short"), (22, "full")]))
        self.assertIn("1 of 3 stages accepted", out)
        self.assertNotIn("passed by a search", out)
        self.assertIn("stage 22 is not decided: " + why, out)

    def test_a_winner_with_an_expired_hire_passes_nothing(self):
        self.lose((P + 1, A[0]))
        self.assert_not_decided("only a team with a hero whose hire has ended won", ((GONE, 1), (A, 0)), ((GONE, 2),), {})

    def test_another_winner_beside_it_passes_the_stage(self):
        self.lose((P + 1, A[0]))
        self.found[P + 1, False] = ((GONE, 2), (A, 0)), ((C, 2),), {}
        self.assertIn("1 stage passed by a search alone", self.search()[1])

    def test_a_winner_on_its_own_squares_that_the_climb_did_not_play_passes_nothing(self):
        self.lose((P + 1, A[0]))
        with mock.patch.object(self, "store"):  # the search's battles do not reach the history store
            self.assert_not_decided("a team won every seed there that the climb did not play", ((OTHER, 2), (A, 0)), (), {})

    def test_a_team_of_a_record_that_wins_on_those_squares_passes_the_stage(self):
        self.lose((P + 1, A[0]))
        self.found[P + 1, False] = ((OTHER, 2), (A, 0)), ((OTHER, 2),), {"records": {"orders": [list(OTHER)], "ranking_rows": 1}}
        with mock.patch.object(self, "store"):  # such a row is none of site `team`
            self.assertIn("1 stage passed by a search alone", self.search()[1])

    def test_no_wall_while_more_teams_won_the_first_seed_than_were_tried(self):
        self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or x == 8) else 1
        two = {"phase1": {"battles": 9, "wins": 2, "host_errors": 0}}
        self.assert_not_decided("more teams won the first seed there (2) than were tried on the others (1)",
                                ((OTHER, 1),), ((OTHER, 1),), two)
        self.store({P + 1: {THIRD: (1, 9)}})  # the climb tries the one that the search did not rank
        rc, out, _ = self.search()
        self.assertEqual((rc, self.started, {h for h, _ in self.at(P + 1)}), (0, [], {THIRD[0]}))
        self.assertIn("stage 22 is the wall", out)

    def test_a_record_team_in_the_ranking_is_none_of_the_teams_tried(self):
        self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or x == 8) else 1
        self.assert_not_decided("more teams won the first seed there (2)", ((OTHER, 1), (THIRD, 0)), ((OTHER, 1),), {
            "phase1": {"battles": 9, "wins": 2, "host_errors": 0}, "records": {"orders": [list(THIRD)], "ranking_rows": 1}})

    def test_after_a_search_only_its_stage_is_read_again(self):
        self.lose((P + 1, A[0]), (P + 2, A[0]))
        self.found[P + 1, False] = ((B, 2), (A, 0)), (), {}
        read, real = [], push.stage_rows
        with mock.patch.object(push, "stage_rows", lambda db, stage, *a: read.append(stage) or real(db, stage, *a)):
            rc, _, _ = self.search()
        self.assertEqual((rc, self.started, read), (0, [(22, "short")], [P, P + 1, P + 2, P + 1]))
        self.assertEqual(set(self.accepted()), {P, P + 1, P + 2})

    def test_a_record_team_that_lost_here_hides_no_win_of_the_search_on_other_squares(self):
        self.fill(P + 1, "a", heroes=OTHER)
        self.lose((P + 1, A[0]), (P + 1, OTHER[0]))
        self.found[P + 1, False] = ((OTHER, 2), (A, 0)), ((OTHER, 2),), {"records": {"orders": [list(OTHER)], "ranking_rows": 1}}
        with mock.patch.object(self, "store"):  # such a row is none of site `team`
            self.assertIn("1 stage passed by a search alone", self.search()[1])

    def test_a_record_team_is_none_of_the_teams_that_the_search_had_to_rule_out(self):
        self.fill(P + 1, "a", heroes=THIRD)
        self.rule = lambda s, h, x: 2 if s == P + 1 and (h == A[0] or x == 8) else 1
        self.assert_not_decided("more teams won the first seed there (2) than were tried on the others (1)",
                                ((OTHER, 1),), ((OTHER, 1),), {"phase1": {"battles": 9, "wins": 2, "host_errors": 0}})

    def test_a_search_starts_only_after_the_formations_of_lower_stages_lost(self):
        self.squares(P - 1, [(D, 1, 9, (1, 1))])
        self.lose((P + 1, A[0]))
        self.assertEqual((self.search()[0], self.started, self.accepted()[P + 1]), (0, [], (D[0], "seeds")))
        self.plan_file.unlink()
        self.lose((P + 1, A[0]), (P + 1, D[0]))
        self.found[P + 1, False] = ((B, 2), (A, 0)), (), {}
        played = []
        self.code = lambda: played.extend(self.at(P + 1)) or setattr(self, "code", 0)
        self.assertEqual((self.search()[0], self.started), (0, [(22, "short")]))
        self.assertEqual(played, [(A[0], 7), (D[0], 7)])
        self.assertEqual(self.accepted()[P + 1], (B[0], "seeds"))

    def test_a_task_of_them_that_raises_lets_the_search_start_and_makes_no_wall(self):
        self.squares(P - 1, [(D, 1, 9, (1, 1))])
        self.lose(*((P + 1, t[0]) for t in (A, B, C, D)))
        self.found[P + 1, False] = self.found[P + 1, True] = self.ALL_LOSE
        real = ladder._play_stage

        def play(task):
            if task["stage"] == P + 1 and task["formations"][0]["team"][0] == D[0]:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", play):
            for started in ([(22, "short")], []):
                rc, out, _ = self.search()
                self.assertEqual((rc, self.started), (3, started))
                self.assertNotIn("wall", out)
                self.assertIn("stage 22 is not decided: its search found no winner, but not every formation was played; a host error left "
                              "formations of lower stages undecided on stage 22", out)
        self.assertIn("stage 22 is the wall", self.search()[1])

    def test_a_formation_of_a_lower_stage_that_lost_hides_no_win_of_a_record_team_with_its_heroes(self):
        self.squares(P - 1, [(OTHER, 1, 9, (1, 1))])
        self.lose((P + 1, A[0]), (P + 1, OTHER[0]))
        self.found[P + 1, False] = ((OTHER, 2), (A, 0)), ((OTHER, 2),), {"records": {"orders": [list(OTHER)], "ranking_rows": 1}}
        with mock.patch.object(self, "store"):  # such a row is none of site `team`
            self.assertIn("1 stage passed by a search alone", self.search()[1])

    def test_a_formation_of_a_lower_stage_that_a_search_by_hand_found_passes_the_stage(self):
        self.lose((P + 1, A[0]))  # it also wins on the template's squares, where the climb did not play it
        self.found[P + 1, False] = ((OTHER, 2), (A, 0)), ((OTHER, 2),), {"lower": {"orders": [list(OTHER)], "ranking_rows": 1}}
        with mock.patch.object(self, "store"):  # such a row is none of site `team`
            self.assertIn("1 stage passed by a search alone", self.search()[1])

    def test_without_the_option_the_saved_searches_still_count(self):
        self.lose((P + 1, A[0]))
        self.found[P + 1, False] = ((A, 0),), ((C, 2),), {}
        first = self.last(self.search()[1])
        self.started.clear()
        rc, out, _ = self.climb(ahead=3)
        self.assertEqual((rc, self.started, self.played, self.last(out)), (0, [], [], first))
        self.assertIn("2 of 3 stages accepted", first)

    def test_a_climb_for_another_day_reads_no_saved_search(self):
        self.lose((P + 1, A[0]))
        with mock.patch.object(push.Searches, "path", side_effect=AssertionError("looked up with today's clock")):
            self.assertIn("stage 22 needs a search", self.climb("--when", "2027-01-01", ahead=3)[1])

    def test_a_new_day_before_or_during_the_search_does_not_hide_its_file(self):
        self.lose((P + 1, A[0]))
        self.found[P + 1, False] = ((A, 0),), ((C, 2),), {}
        start, child = push.Searches.start, self.child

        def next_day(*a):
            self.day = "-2"
            return start(*a)

        class Late(child):
            def wait(self_):
                code = super().wait()
                self.day = "-3"
                return code
        self.child = Late
        with mock.patch.object(push.Searches, "start", next_day):
            out = self.search()[1]
        self.assertEqual(self.started, [(22, "short")])
        self.assertIn("1 stage passed by a search alone", out)

    def test_the_winners_of_a_search_are_reserves_further_up_in_the_same_run(self):
        self.ctx["progress"][1] = {"cur": AUDITED - 1, "point": 34}
        self.store(tpr.won(1, start=AUDITED - 1))
        up = AUDITED + 1  # its reserves are looked up below before the audit loses the stage there
        self.rule = lambda s, h, x: 2 if (s, h) in ((up, A[0]), (up, C[0])) or (s, h, x) == (AUDITED, A[0], 8) else 1
        self.found[AUDITED, False] = ((B, 2), (C, 2)), (), {}
        with mock.patch.object(push, "RESERVES", 1):  # so B is not played on the searched stage: C has the smaller id
            rc, _, _ = self.search()
        self.assertEqual((rc, len(self.started)), (0, 1))
        self.assertEqual((self.accepted()[AUDITED], self.accepted()[up]), ((C[0], "seeds"), (B[0], "seeds")))

    def test_what_was_played_is_in_the_file_before_the_saved_searches_are_read(self):
        self.store({P: {A: (1, 5), B: (1, 6)}})
        self.lose((P + 1, A[0]), (P + 1, B[0]))
        with mock.patch.object(stage_pngs, "_context", side_effect=SystemExit("no context")):
            self.assertEqual(self.climb(ahead=2)[0], "no context")
        self.assertEqual(len(self.played), 5)
        self.assertEqual(sum(len(p["battles"] + p["held_out"]) for p in self.file()["played"]), 5)
        self.assertEqual((self.climb(ahead=2)[0], self.played), (0, []))

    def test_usage(self):
        for argv in (("--searches", "-1"), ("--searches", "1", "--history", "off"),
                     ("--searches", "1", "--when", "2027-01-01")):
            self.assertEqual(self.climb(*argv)[0], 2, argv)
        self.assertFalse(hasattr(self, "loaded"))

    def test_a_climb_loses_no_stage_to_an_ended_hire_whatever_its_buff_date(self):
        """OPT-82: here the search is the real `tools.lineup` in the made-up world of tests/test_lineup_main.py, at noon of a day on
        which a hire ended at 06:00. Only hero 6 wins there, on one square: every other hero leaves a team that wins."""
        now, hire = ths.NOON, ths.NOON - 6 * 3600 - 30 * ths.DAY
        self.ctx["now"] = now
        self.lose((P + 1, A[0]))
        test = self

        class Real(self.child):
            def wait(self):
                given = [x for o in ("--buff-date", "--ended-hires", "--lower-formations") if o in self.argv
                         for x in (o, self.argv[self.argv.index(o) + 1])]
                doc = ths.Main().run_("--place-moves", "60", *given, stages=(self.stage,), patches=[
                    *ths.hired(hero, start=hire), (lineup, "_play", PLAY),
                    (ths.phase_buff, "time", SimpleNamespace(time=lambda: now)),
                    (ths.phase_buff, "resolve", lambda *a: ("none", None, "none", None))])[2]
                path = test.path(self.stage, self.full)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(doc), encoding="utf-8")
                return 0
        self.child = Real
        for argv in ((), ("--buff-date", "2024-10-04"), ("--buff-date", "2024-09-20"), ("--buff-date", "now"), ("--buff-date", "template")):
            lost = []
            for hero in range(1, 9):
                self.ctx["acc"]["user"].voidRent.heroes[2:] = [SimpleNamespace(heroID=hero, ts=hire)]
                for x in (self.plan_file, self.path(P + 1, False), self.path(P + 1, True)):
                    x.unlink(missing_ok=True)
                rc, out, _ = self.search(*argv, ahead=2)
                self.assertEqual((rc, self.started[:1]), (0, [(22, "short")]), out)
                if "1 stage passed by a search alone" not in out:
                    lost.append(hero)
            with self.subTest(argv=argv):
                self.assertEqual(lost, [6])


if __name__ == "__main__":
    unittest.main()
