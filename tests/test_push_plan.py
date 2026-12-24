"""OPT-68: `tools.push plan` and `backtest` on a hand-made SQLite store (no game data).

The account is a hand-made `frontier.load_context` result and the stage map a hand-made one, so the scope, the choice
of the run, the counts and the printed text are the real code. Every id, level, square and digest is made up.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.paths import REPO_ROOT
from tests.test_ladder_engine import TEAM_SQ
from tools import accounts, frontier, history, ladder, lineup, push, records

UID, OTHER = 770077, 880088
A, B, C = (301, 302, 303, 304, 305), (311, 312, 313, 314, 315), (301, 302, 303, 304, 316)
FIRST, OFF = 7001, 8001  # the first stages of the line in progress and of the one that is not
HEROES = sorted({*A, *B, *C})
ENG = "e" * 16


class Hero:
    def __init__(self, tid):
        self.tid = tid

    def SerializeToString(self):
        return b"hero %d" % self.tid


SHA = {h: hashlib.sha256(Hero(h).SerializeToString()).hexdigest() for h in HEROES}


def row(kind, line, first, last):
    return {"first": first, "last": last, "line": line, "kind": kind, "category": 1, "phases": [1], "caps": {}}


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name).resolve() / "history"
        self.position, self.progress = FIRST, True
        self.several, self.expired, self.loads = set(), [], 0
        self.n = 0
        env = {k: v for k, v in os.environ.items() if k != history.HISTORY_ENV}
        for p in (mock.patch.dict(os.environ, {**env, history.HISTORY_ENV: str(self.dir)}, clear=True),
                  mock.patch.object(accounts, "resolve", lambda *a: None),
                  mock.patch.object(accounts, "hire_days", lambda lua: 7),
                  mock.patch.object(accounts, "expired_hires", lambda *a: self.expired),
                  mock.patch.object(history, "engine_digest", lambda: ENG),
                  mock.patch.object(frontier, "load_context", self.load),
                  mock.patch.object(records, "stage_map", self.stage_map),
                  mock.patch.object(ladder, "play_stages", self.never),
                  mock.patch.object(lineup, "history_run", self.never)):
            p.start()
            self.addCleanup(p.stop)

    def never(self, *a, **k):
        self.fail("a battle or a history run was started")

    def load(self, args, err):
        self.loads += 1
        progress = {1: {"cur": self.position, "point": self.position - FIRST}} if self.position > FIRST else {
            1: {"cur": FIRST, "point": 0}}
        if self.progress and self.position == FIRST:
            progress = {1: {"cur": FIRST, "point": 1}}  # a line at 0 points is not in progress; `cur` decides
        return {"today": {"uid": UID, "state": "st", "login_ms": 1, "pack_hash": "pack"}, "now": 1, "phase": 1,
                "progress": progress if self.progress else {}, "lua": None, "buff_for": lambda s: (None, None, "none"),
                "catalog": {"season": 1, "lines": [row("made up", 1, FIRST, FIRST + 9), row("other", 4, OFF, OFF + 4)]},
                "data": SimpleNamespace(seed=7),
                "acc": {"user": SimpleNamespace(heroes=[Hero(h) for h in HEROES])}}

    def stage_map(self, lua):
        return {s: [(s, 2, 1 if s < OFF else 4, 2 if s in self.several else 1)]
                for s in [*range(FIRST, FIRST + 10), *range(OFF, OFF + 5)]}

    def db(self):
        self.dir.mkdir(exist_ok=True)
        con = sqlite3.connect(self.dir / "battles.db")
        con.executescript(history._SCHEMA)
        return con

    def run_row(self, table, at=1, tool="lineup", uid=UID, pack="pack", engine=ENG, buff=(None, None, "none"),
                ults="backstage", state="st", line=1, what_if=None, seed=7, blobs=None, extra_seed=None, finished=True,
                damage=5):
        """One search run: `table` {stage: {team: (result, secs)}} on its first seed; `extra_seed` {stage: {team:
        (result, secs)}} on its second."""
        self.n += 1
        run = f"run{self.n}"
        con = self.db()
        con.execute("INSERT INTO runs (run_id, tool, started_at, uid, account_state, pack_hash, engine_digest, ults, "
                    "buff, options, seed_list, stages, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (run, tool, at, uid, state, pack, engine, json.dumps(ults), json.dumps(buff),
                     json.dumps({"what_if": what_if}), json.dumps([seed, 8]), json.dumps({s: line for s in table}),
                     at + 1 if finished else None))
        seq = 0
        for sd, tab in ((seed, table), (8, extra_seed or {})):
            for stage, teams in tab.items():
                for team, (result, secs) in teams.items():
                    seq += 1
                    key = f"{run}-{seq}"
                    con.execute(
                        "INSERT INTO battles (battle_key, pack_hash, engine_digest, seed, ults, buff_id, buff_level, uid, "
                        "account_state, artifact_id, units, hero_blobs, result, damage, battle_secs, error) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (key, pack, engine, sd, json.dumps(ults), buff[0], buff[1], uid, state, 30,
                         json.dumps([["hero", h, s] for h, s in zip(team, TEAM_SQ)]),
                         json.dumps(blobs or [SHA[h] for h in team]), result, damage, secs,
                         "made up" if result is None else None))
                    con.execute("INSERT INTO sightings (battle_key, run_id, pid, seq, source, site, stage, line) "
                                "VALUES (?,?,1,?,'optimizer','team',?,?)", (key, run, seq, str(stage), line))
        con.commit()
        con.close()

    def run_(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = push.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def plan(self, *argv):
        return self.run_("plan", "--acct", "acct1", *argv)


def won(*stages, team=A, secs=20):
    return {s: {team: (1, secs)} for s in stages}


class Plan(Base):
    def test_the_fewest_lineups_and_the_fastest(self):
        # A wins every stage in 20 s; B the first and third in 5 s
        self.run_row({FIRST: {A: (1, 20), B: (1, 5)}, FIRST + 1: {A: (1, 20), B: (2, 90)},
                      FIRST + 2: {A: (1, 20), B: (1, 5)}})
        before = (self.dir / "battles.db").read_bytes()
        code, out, _ = self.plan("--ahead", "3")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "made up: at stage 1; stages in scope: 3; with stored battles: 3; of today's account state, engine and buff: 3",
            "  stages 1 to 3: lineup 1 (3 stages, 20.0 s a stage)",
            "  lineup changes: 0; with the fastest lineup of each stage: 2",
            "search runs of these stages: 1; left out: none",
            "push plan of acct1: 3 of 3 stages ahead covered by 1 lineups in the stored battles (nothing played)"])
        self.assertEqual((self.dir / "battles.db").read_bytes(), before)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["battles.db"])
        code, out, _ = self.plan("--ahead", "3", "--change-cost", "0")
        self.assertIn("  stage 1: lineup 1 (1 stage, 5.0 s a stage)\n  stage 2: lineup 2 (1 stage, 20.0 s a stage)\n"
                      "  stage 3: lineup 1 (1 stage, 5.0 s a stage)\n  lineup changes: 2;", out)
        self.assertIn("covered by 2 lineups", out)

    def test_open_unknown_and_unverified_stages(self):
        self.run_row({**won(FIRST, FIRST + 2, FIRST + 5), FIRST + 3: {A: (2, 90)}, FIRST + 4: {A: (2, 90)}})
        code, out, _ = self.plan("--ahead", "8")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[1:6], [
            "  stages 1 to 3: lineup 1 (3 stages, 20.0 s a stage, 1 unverified)",
            "  stages 4 to 5: open, no stored lineup wins (2 stages)",
            "  stage 6: lineup 1 (1 stage, 20.0 s a stage)",
            "  stages 7 to 8: unknown, no finished search (2 stages)",
            "  lineup changes: 0; with the fastest lineup of each stage: 0"])
        self.assertIn("4 of 8 stages ahead covered by 1 lineups", out)

    def test_a_small_newest_search_hides_no_other_one(self):
        self.run_row({FIRST: {A: (1, 20), B: (2, 90)}}, at=5)
        self.run_row({FIRST: {B: (2, 90)}}, at=9)
        _, out, _ = self.plan("--ahead", "1")
        self.assertIn("stage 1: lineup 1 (1 stage, 20.0 s a stage)", out)
        self.assertIn("search runs of these stages: 2; left out: none\n", out)  # B twice, the same: no disagreement

    def test_two_results_of_the_same_inputs_are_counted_and_a_loss_counts(self):
        self.run_row(won(FIRST), at=5)
        self.run_row({FIRST: {A: (2, 90)}}, at=9)
        _, out, _ = self.plan("--ahead", "1")
        self.assertIn("stage 1: open", out)
        self.assertIn("stored battles of the same inputs that disagree: 1\n", out)

    def test_an_interrupted_search_hides_no_other_one_and_alone_leaves_the_stage_unknown(self):
        lost = {FIRST: {B: (2, 90)}, FIRST + 1: {B: (2, 90)}}
        self.run_row(won(FIRST), at=5)
        self.run_row(lost, at=9, finished=False)
        _, out, _ = self.plan("--ahead", "2")
        self.assertIn("of today's account state, engine and buff: 1\n", out)
        self.assertIn("stage 1: lineup 1", out)
        self.assertIn("stage 2: unknown", out)
        self.run_row({FIRST + 1: {B: (2, 90)}}, at=10)
        self.assertIn("stage 2: open", self.plan("--ahead", "2")[1])

    def test_a_winner_of_an_interrupted_search_is_a_candidate(self):
        self.run_row(won(FIRST), finished=False)
        self.assertIn("1 of 1 stages ahead covered by 1 lineups", self.plan("--ahead", "1")[1])

    def test_an_earlier_search_adds_candidates_until_a_finished_one_of_today_has_a_winner(self):
        self.run_row({FIRST: {A: (1, 20), B: (1, 5)}}, at=5, state="old")
        self.run_row({FIRST: {B: (2, 90)}}, at=9, finished=False)
        self.assertIn("stage 1: lineup 1 (1 stage, 20.0 s a stage)", self.plan("--ahead", "1")[1])  # B lost today
        self.run_row({FIRST: {B: (2, 90)}}, at=10)
        self.assertIn("stage 1: lineup 1 (1 stage, 20.0 s a stage)", self.plan("--ahead", "1")[1])
        self.run_row({FIRST: {C: (1, 50)}}, at=11)
        self.assertIn("stage 1: lineup 1 (1 stage, 50.0 s a stage)", self.plan("--ahead", "1")[1])

    def test_the_hint_counts_the_targets_of_extend(self):
        self.run_row(won(FIRST))
        self.run_row(won(FIRST + 1, team=B), state="old")  # covered by an earlier winner, and a target
        self.run_row({FIRST + 2: {C: (2, 90)}})  # a small finished search: A was not in it
        self.run_row({FIRST + 3: {A: (2, 90)}})  # A has lost there: no target
        self.assertIn("  stages without a winner of today's inputs: 2; before any search, python -m tools.push extend",
                      self.plan("--ahead", "4")[1])

    def test_an_earlier_loss_does_not_keep_a_lineup_from_crossing_an_unknown_stage(self):
        self.run_row(won(FIRST, FIRST + 2))
        self.run_row({FIRST + 1: {A: (2, 90)}}, state="old", finished=False)
        self.assertIn("stages 1 to 3: lineup 1 (3 stages, 20.0 s a stage, 1 unverified)", self.plan("--ahead", "3")[1])
        self.run_row({FIRST + 1: {A: (2, 90)}}, finished=False)  # a loss of today does
        self.assertIn("stage 2: unknown", self.plan("--ahead", "3")[1])

    def test_a_host_error_keeps_a_finished_search_of_today(self):
        self.run_row({FIRST: {A: (1, 5), B: (None, None)}, FIRST + 1: {B: (None, None)}})
        self.assertIn("of today's account state, engine and buff: 1\n", self.plan("--ahead", "2")[1])

    def test_stages_that_are_not_in_the_plan_are_not_shown_in_a_segment(self):
        self.run_row({**won(FIRST, FIRST + 1, FIRST + 5), FIRST + 7: {A: (2, 90)}, FIRST + 9: {A: (2, 90)}})
        _, out, _ = self.plan(*[x for i in (0, 1, 5, 7, 9) for x in ("--stage", str(FIRST + i))])
        self.assertIn("  stages 1 to 2: lineup 1 (2 stages, 20.0 s a stage)\n  stage 6: lineup 1 (1 stage, 20.0 s a stage)\n"
                      "  stage 8: open, no stored lineup wins (1 stage)\n  stage 10: open, no stored lineup wins (1 stage)\n"
                      "  lineup changes: 0;", out)
        self.assertIn("3 of 5 stages ahead covered by 1 lineups", out)

    def test_a_newer_run_without_battles_of_the_stage_does_not_hide_the_older_one(self):
        self.run_row(won(FIRST), at=5)
        self.run_row({FIRST: {}}, at=9)
        self.assertIn("1 of 1 stages ahead covered", self.plan("--ahead", "1")[1])

    def test_only_the_first_seed_counts(self):
        self.run_row({FIRST: {A: (2, 90)}}, extra_seed=won(FIRST))
        self.assertIn("stage 1: open", self.plan("--ahead", "1")[1])

    def test_other_runs_are_left_out_and_counted(self):
        self.run_row(won(FIRST), at=1)
        lost = {FIRST: {A: (2, 90)}}
        self.run_row(lost, at=2, buff=(97, 3, "computed"))
        self.run_row(lost, at=3, uid=OTHER)
        self.run_row(lost, at=4, pack="old")
        self.run_row(lost, at=5, ults="auto")
        self.run_row(lost, at=6, what_if=["made up"])
        self.run_row(lost, at=7, tool="records")  # no search run: not counted at all
        self.run_row({OFF: {A: (1, 5)}}, at=8, uid=OTHER)  # no stage in scope
        code, out, _ = self.plan("--ahead", "1")
        self.assertEqual(code, 0)
        self.assertIn("search runs of these stages: 6; left out: a what-if 1; another account 1; another buff or ults 2; "
                      "another pack 1", out)
        self.assertIn("1 of 1 stages ahead covered", out)

    def test_an_earlier_state_engine_or_hero_is_a_candidate_but_not_of_today(self):
        self.run_row(won(FIRST))
        self.run_row(won(FIRST + 1), state="old")
        self.run_row(won(FIRST + 2), engine="d" * 16)
        self.run_row(won(FIRST + 3), blobs=["old"] * 5)
        _, out, _ = self.plan("--ahead", "4")
        self.assertIn("with stored battles: 4; of today's account state, engine and buff: 1", out)
        self.assertIn("4 of 4 stages ahead covered by 1 lineups", out)

    def test_an_expired_hire_is_no_candidate(self):
        self.expired = [316]
        self.run_row({FIRST: {C: (1, 5), A: (1, 20)}, FIRST + 1: {C: (1, 5)}})
        _, out, _ = self.plan("--ahead", "2")
        self.assertIn("stage 1: lineup 1 (1 stage, 20.0 s a stage)", out)
        self.assertIn("stage 2: open", out)
        self.assertIn("lineups with a hero not owned today: 1", out)

    def test_a_stored_host_error_is_no_win(self):
        self.run_row({FIRST: {A: (None, None), B: (1, 30)}, FIRST + 1: {A: (None, None)}})
        _, out, _ = self.plan("--ahead", "2")
        self.assertIn("stage 1: lineup 1 (1 stage, 30.0 s a stage)", out)
        self.assertIn("stage 2: open", out)

    def test_a_stage_of_several_fields_is_left_out(self):
        self.several = {FIRST + 1}
        self.run_row(won(FIRST, FIRST + 1))
        _, out, _ = self.plan("--ahead", "2")
        self.assertIn("with stored battles: 1;", out)
        self.assertIn("of several fields, left out: 1", out)
        self.assertIn("stage 2: unknown", out)

    def test_the_scope(self):
        self.position = FIRST + 4
        self.run_row(won(*range(FIRST, FIRST + 10)))
        self.run_row(won(OFF, OFF + 1), line=4)
        _, out, _ = self.plan("--all")
        self.assertIn("at stage 5; stages in scope: 6;", out)
        self.assertIn("stages 5 to 10: lineup 1", out)
        _, out, _ = self.plan("--stage", str(FIRST + 1), "--stage", str(OFF))
        self.assertIn("  stage 2: lineup 1", out)
        self.assertIn("  stage 1: lineup 1", out)  # the same lineup on the other line keeps its number
        self.assertIn("2 of 2 stages ahead covered by 1 lineups", out)

    def test_a_line_not_in_progress(self):
        self.run_row(won(OFF, OFF + 1), line=4)
        code, out, _ = self.plan("--lines", "4", "--ahead", "2")
        self.assertEqual(code, 0)
        self.assertIn("other: at stage 1 (the line is not in progress: its first stage); stages in scope: 2;", out)
        code, _, err = self.plan("--lines", "9")
        self.assertEqual(code, 2)
        self.assertIn("no stage line 9", err)
        self.progress = False
        code, out, err = self.plan()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no line in progress", err)

    def test_usage_errors_before_the_game_loads(self):
        for argv, text in ((("--stage", str(FIRST), "--ahead", "3"), "--stage"), (("--ahead", "3", "--all"), "--all"),
                           (("--ahead", "0"), "--ahead"), (("--change-cost", "-1"), "--change-cost"),
                           (("--change-cost", "nan"), "--change-cost"), (("--change-cost", "x"), "--change-cost"),
                           (("--out-dir", "x"), "--out-dir")):
            with self.subTest(argv):
                code, _, err = self.plan(*argv)
                self.assertEqual(code, 2)
                self.assertIn(text, err)
        self.assertEqual(self.loads, 0)

    def test_the_output_holds_no_uid_hero_or_stage_id(self):
        self.run_row({**won(FIRST, FIRST + 1), FIRST + 2: {B: (2, 90)}})
        self.run_row(won(FIRST), uid=OTHER)
        self.run_row(won(OFF), line=4)
        text = "".join("".join(self.plan("--lines", "1,4", "--ahead", "5", *x)[1:])
                       for x in ((), ("--change-cost", "0")))
        text += "".join(self.run_("backtest", "--engine", ENG)[1:])
        numbers = {int(x) for x in re.findall(r"\d+", text)}
        self.assertFalse(numbers & {UID, OTHER, *HEROES, *range(FIRST, FIRST + 10), *range(OFF, OFF + 5)})
        self.assertNotIn("push:", text)


class Store(Base):
    def each(self):
        yield "plan", ("plan", "--acct", "acct1")
        yield "backtest", ("backtest", "--engine", ENG)

    def test_no_store(self):
        for name, argv in self.each():
            with self.subTest(name):
                code, out, err = self.run_(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(f"push {name}: no history store", err)
        self.assertFalse(self.dir.exists())

    def test_a_store_without_the_tables(self):
        self.dir.mkdir()
        (self.dir / "battles.db").touch()
        for name, argv in self.each():
            with self.subTest(name):
                code, _, err = self.run_(*argv)
                self.assertEqual(code, 1)
                self.assertIn("no battle tables", err)
        self.assertEqual(self.loads, 0)

    def test_a_store_inside_the_repository_is_refused(self):
        with mock.patch.dict(os.environ, {history.HISTORY_ENV: str(REPO_ROOT / "test-history-inside-repo")}):
            for name, argv in self.each():
                with self.subTest(name):
                    self.assertEqual(self.run_(*argv)[0], 2)
        self.assertFalse((REPO_ROOT / "test-history-inside-repo").exists())


class Backtest(Base):
    def bt(self, *argv, engine=ENG):
        return self.run_("backtest", "--engine", engine, *argv)

    def test_every_line_of_the_engine_without_a_game_load(self):
        self.run_row({FIRST: {A: (1, 20), B: (1, 5)}, FIRST + 1: {A: (1, 5), B: (1, 20)}})
        self.run_row({OFF: {A: (1, 5)}, OFF + 1: {A: (2, 90)}, OFF + 2: {B: (1, 5)}}, line=4)
        self.run_row(won(OFF + 3), line=4, engine="d" * 16)
        code, out, _ = self.bt("--buff", "none")
        self.assertEqual((code, out.splitlines()), (0, [
            "search runs left out: none",
            "line 1: 2 stages, fewest lineups 1, lineups winning all 2, per-stage fastest changes 1",
            "line 4: 3 stages, fewest lineups 2, lineups winning all 0, per-stage fastest changes 1, open stages 1"]))
        self.assertEqual(self.loads, 0)

    def test_a_tie_of_seconds_keeps_the_lineup_in_play(self):
        self.run_row({FIRST: {A: (1, 5), B: (1, 6)}, FIRST + 1: {A: (1, 5), B: (1, 5)}, FIRST + 2: {A: (1, 6), B: (1, 5)}})
        self.assertIn("per-stage fastest changes 1", self.bt()[1])

    def test_the_newest_run_counts_and_others_are_left_out(self):
        self.run_row({FIRST: {A: (2, 90)}}, at=1)
        self.run_row(won(FIRST), at=3)
        self.run_row({FIRST: {A: (2, 90)}}, at=9, buff=(97, 3, "computed"))
        self.run_row({FIRST: {A: (2, 90)}}, at=2, uid=OTHER)
        self.run_row({FIRST: {A: (2, 90)}}, at=9, what_if=["made up"])
        _, out, _ = self.bt()
        self.assertEqual(out.splitlines(), [
            "search runs left out: a what-if 1; another account, pack or ults 1; another buff 1",
            "line 1: 1 stages, fewest lineups 1, lineups winning all 1, per-stage fastest changes 0"])

    def test_the_newest_finished_run_counts(self):
        self.run_row(won(FIRST), at=1)
        self.run_row({FIRST: {A: (2, 90)}}, at=9, finished=False)
        self.assertIn("line 1: 1 stages, fewest lineups 1,", self.bt()[1])

    def test_no_run_of_the_engine(self):
        self.run_row(won(FIRST), buff=(97, 3, "computed"))
        for engine in (ENG, "0" * 16):
            code, out, err = self.bt(engine=engine)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("no search run of this engine digest", err)

    def test_usage(self):
        self.assertEqual(self.run_("backtest")[0], 2)
        self.assertEqual(self.bt("--buff", "97")[0], 2)


if __name__ == "__main__":
    unittest.main()
