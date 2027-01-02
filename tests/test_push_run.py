"""OPT-68: `run` and `report` of tools.push, on fakes (no game data).

The account, the world, the pool and the history run are those of tests/test_ladder_cli.py; the ladder's
`play_stages` and `_play_stage` are the real ones on the fake host, whose result is `self.rule(stage, first hero,
seed)`. The store is a hand-made SQLite file. As there, every id is 1,000 or more and every printed count below: `go`
fails a test whose output holds a number of 1,000 or more.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import sqlite3
import unittest
from unittest import mock

from gamelab import push as gp
from gamelab.paths import REPO_ROOT
from tests import test_ladder_cli as tlc
from tests import test_ladder_engine as tle
from tests import test_lineup_history as tlh
from tools import history, ladder, lineup, push, winprob

H, POS, FIRST, SQ, ART = tlc.H, tlc.POS, tlc.FIRST, tlc.SQ, tlc.ART
A, B = H[:5], (H[1], H[0], H[2], H[3], H[4])  # the first hero tells the host which lineup plays
HELD = winprob.fresh_seeds(3, (7, 8))


class Base(tlc.LadderBase):
    def setUp(self):
        super().setUp()
        self.ctx["acc"]["user"].heroes = [tlh.Hero(tid=h, level=3) for h in H]
        self.rule = lambda stage, hero, seed: 1
        self.plan_file = self.root / "push" / "acct1" / "plan.json"
        self.played, self.current, self.n = [], None, 0
        test, real = self, lineup._play

        class RuleHost(tle.Host):
            def run(self, lua, msg, ults=None):
                stage, hero, seed = test.current
                result = test.rule(stage, hero, seed)
                if result is None:
                    raise RuntimeError("engine broke")
                return dict(super().run(lua, msg, ults), result=result)
        self.host_class = RuleHost

        def play(task):
            test.current = task[0], task[3][0], task[4]
            test.played.append(test.current)
            return real(task)
        p = mock.patch.object(lineup, "_play", play)
        p.start()
        self.addCleanup(p.stop)

    def store(self, table, state="st", engine=None, damage=107, finished=True):
        """One search run: `table` {stage: {team: (result, secs)}} on the seed 7."""
        self.n += 1
        folder = self.root / "history"
        folder.mkdir(exist_ok=True)
        con = sqlite3.connect(folder / "battles.db")
        con.executescript(history._SCHEMA)
        engine, run = engine or history.engine_digest(), f"run{self.n}"
        con.execute("INSERT INTO runs (run_id, tool, started_at, uid, account_state, pack_hash, engine_digest, ults, "
                    "buff, options, seed_list, stages, finished_at) VALUES (?,'lineup',?,?,?,'p',?,'\"backstage\"',"
                    "'[97,3,\"template\"]','{}','[7,8]',?,?)",
                    (run, self.n, tlc.UID, state, engine, json.dumps({s: 1 for s in table}),
                     self.n + 1 if finished else None))
        seq = 0
        for stage, teams in table.items():
            for team, (result, secs) in teams.items():
                seq += 1
                sha = [hashlib.sha256(self.world.roster[h]).hexdigest() for h in team]
                con.execute("INSERT INTO battles (battle_key, pack_hash, engine_digest, seed, ults, buff_id, buff_level, "
                            "uid, account_state, artifact_id, units, hero_blobs, result, damage, battle_secs) "
                            "VALUES (?,'p',?,7,'\"backstage\"',97,3,?,?,?,?,?,?,?,?)",
                            (f"{run}-{seq}", engine, tlc.UID, state, ART,
                             json.dumps([["hero", h, s] for h, s in zip(team, SQ)]), json.dumps(sha), result, damage, secs))
                con.execute("INSERT INTO sightings (battle_key, run_id, pid, seq, source, site, stage, line) "
                            "VALUES (?,?,1,?,'optimizer','team',?,1)", (f"{run}-{seq}", run, seq, str(stage)))
        con.commit()
        con.close()

    def go(self, command, *argv, out_dir=True):
        out, err = io.StringIO(), io.StringIO()
        extra = ("--out-dir", str(self.root / "push")) if out_dir else ()
        self.played.clear()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = push.main([command, "--acct", "acct1", *extra, *argv])
            except SystemExit as e:
                rc = e.code
        text = out.getvalue() + err.getvalue()
        for folder in (REPO_ROOT, self.root):  # a folder's name may hold a number of its own
            text = text.replace(str(folder), "")
        text = re.sub(r"\b\d{4}-\d\d-\d\d\b", "", text)  # a date is no id
        big = [n for n in re.findall(r"\d+", text) if int(n) >= 1000]
        self.assertEqual(big, [], "an id was printed")
        return rc, out.getvalue(), err.getvalue()

    def run_(self, *argv, ahead=3):
        return self.go("run", "--ahead", str(ahead), *argv)

    def file(self):
        with open(self.plan_file, encoding="utf-8") as f:
            return gp.check_doc(json.load(f))

    def segments(self):
        return [(s["status"], s["first"] - FIRST + 1, s["last"] - FIRST + 1, s["unverified"])
                for s in self.file()["lines"][0]["segments"]]

    def last(self, out):
        return out.splitlines()[-1]


def won(n, team=A, secs=33, start=POS):
    return {s: {team: (1, secs)} for s in range(start, start + n)}


class Run(Base):
    def test_every_stage_plays_every_seed_and_the_last_line_counts_them(self):
        self.store(won(3))
        rc, out, _ = self.run_()
        self.assertEqual(rc, 0)
        self.assertEqual(self.last(out), "push plan of acct1: 3 of 3 stages ahead covered by 1 lineups; test battles won "
                                         "6 of 6; stored battles reproduced 3 of 3")
        self.assertIn("to play: 3 stages, 9 battles", out)  # the count comes before the battles
        self.assertLess(out.index("to play:"), out.index("played: 3 stages, 9 battles in 1 passes"))
        self.assertEqual(sorted(self.played), sorted((s, A[0], x) for s in range(POS, POS + 3) for x in (7, 8, HELD[0])))
        self.assertEqual([p.name for p in self.plan_file.parent.iterdir()], ["plan.json"])

    def test_a_host_error_is_not_reported_as_a_lost_test_battle(self):
        self.store(won(2))
        self.rule = lambda stage, hero, seed: None if (stage, seed) == (POS, 8) else 2 if (stage, seed) == (POS + 1, 8) else 1
        out = self.run_(ahead=2)[1]
        self.assertIn("a lineup lost a test battle on stage 6", out)

    def test_the_battles_are_logged_at_site_push_with_source_transfer(self):
        self.store(won(1))
        self.run_(ahead=1)
        (tool, argv, _, stages), = self.runs
        self.assertEqual((tool, argv[0], stages), ("push", "run", {POS: 1}))
        lines = [json.loads(x) for f in (self.root / "history" / "spool").glob("*.jsonl")
                 for x in f.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(x["source"], x["site"]) for x in lines if x["k"] == "battle"], [("transfer", "push")] * 3)
        self.assertIsNotNone(self.finished[-1])

    def test_history_off_logs_nothing(self):
        self.store(won(1))
        self.assertEqual(self.run_("--history", "off", ahead=1)[0], 0)
        self.assertEqual((self.runs, self.finished), ([], [None]))
        self.assertFalse((self.root / "history" / "spool").exists())

    def test_the_same_run_twice_plays_nothing(self):
        self.store(won(3))
        first = self.run_()[1]
        before = self.plan_file.read_bytes()
        rc, out, _ = self.run_()
        self.assertEqual((rc, self.played), (0, []))
        self.assertIn("to play: 0 stages, 0 battles", out)
        self.assertEqual(self.last(out), self.last(first))
        self.assertEqual(self.plan_file.read_bytes(), before)
        self.assertEqual(len(self.runs), 1)

    def test_a_lost_stage_ends_the_segment_and_the_cover_is_made_again(self):
        # A is the plan of all three; it loses a test seed on the second, where B wins
        self.store({POS: {A: (1, 33)}, POS + 1: {A: (1, 33), B: (1, 40)}, POS + 2: {A: (1, 33)}})
        self.rule = lambda stage, hero, seed: 2 if (stage, hero, seed) == (POS + 1, A[0], 8) else 1
        rc, out, _ = self.run_()
        self.assertEqual(rc, 0)
        self.assertIn("pass 2: 1 stages, 3 battles", out)
        self.assertEqual(self.segments(), [("covered", 5, 5, []), ("covered", 6, 6, []), ("covered", 7, 7, [])])
        self.assertEqual(self.last(out), "push plan of acct1: 3 of 3 stages ahead covered by 2 lineups; test battles won "
                                         "7 of 8; stored battles reproduced 3 of 4")  # B's row says 40 s
        self.assertIn("a lineup lost a test battle on stage 6", out)
        self.assertEqual(len(self.played), len(set(self.played)))  # no pair twice
        self.run_()
        self.assertEqual(self.played, [])  # the lost pair is not played again either

    def test_an_open_stage_prints_the_search_and_starts_none(self):
        self.store(won(3))
        self.rule = lambda stage, hero, seed: 2 if stage == POS + 1 else 1
        with mock.patch("tools.stage_pngs.main", side_effect=AssertionError("a search was started")), \
                mock.patch.object(lineup, "main", side_effect=AssertionError("a search was started")):
            rc, out, _ = self.run_()
        self.assertEqual(rc, 0)
        self.assertIn("  stage 6: open, no stored lineup wins (1 stage)", out)
        self.assertIn("tools.stage_pngs STAGE --acct acct1 (STAGE: the Stage ID of stage 6 of line 1", out)
        self.assertIn("2 of 3 stages ahead covered by 1 lineups; test battles won 4 of 6", self.last(out))

    def test_an_unverified_stage_is_played_and_then_verified(self):
        self.store({**won(1), **won(1, start=POS + 2)})
        rc, out, _ = self.run_()
        self.assertEqual(rc, 0)
        self.assertIn("(3 stages, 33.0 s a stage, 1 unverified)", out)
        self.assertEqual(self.segments(), [("covered", 5, 7, [])])
        self.assertIn("3 of 3 stages ahead covered by 1 lineups; test battles won 6 of 6; stored battles reproduced 2 of 2",
                      self.last(out))

    def test_a_stage_of_several_fields_is_neither_crossed_nor_played(self):
        self.store({s: {A: (1, 33), B: (1, 33)} for s in (tlc.MULTI - 1, tlc.MULTI + 1)})
        rc, _, _ = self.go("run", *[x for s in (-1, 0, 1) for x in ("--stage", str(tlc.MULTI + s))])
        self.assertEqual(rc, 0)
        self.assertEqual([s[0] for s in self.segments()], ["covered", "unknown", "covered"])
        self.assertNotIn(tlc.MULTI, {s for s, _, _ in self.played})
        self.assertEqual(len(self.played), 6)

    def test_an_interrupt_keeps_what_was_played_and_a_restart_goes_on(self):
        self.store(won(3))
        real = ladder.play_stages

        def one_stage(tasks, *a):
            yield from real(tasks[:1], *a)
            raise KeyboardInterrupt
        with mock.patch.object(ladder, "play_stages", one_stage):
            rc, out, err = self.run_()
        self.assertEqual(rc, 130)
        self.assertIn("interrupted", err)
        self.assertEqual(len(self.file()["played"]), 1)
        self.assertIn("1 of 3 stages ahead covered by 1 lineups; test battles won 2 of 2", self.last(out))
        self.assertEqual(len(self.finished), 1)  # the history run is merged
        rc, out, _ = self.run_()
        self.assertEqual((rc, len(self.played)), (0, 6))
        self.assertIn("played before with today's inputs: 1 pairs", out)
        self.assertIn("3 of 3 stages", self.last(out))

    def test_only_the_lineups_of_covered_stages_count(self):
        self.store({POS: {A: (1, 33)}, POS + 1: {B: (1, 33)}})
        rc, out, _ = self.run_("--max-battles", "3", ahead=2)
        self.assertEqual(rc, 1)
        self.assertIn("1 of 2 stages ahead covered by 1 lineups", self.last(out))

    def test_a_host_error_is_never_a_win_and_is_played_again(self):
        self.store(won(2))
        self.rule = lambda stage, hero, seed: None if (stage, seed) == (POS, 8) else 1
        rc, out, _ = self.run_(ahead=2)
        self.assertEqual(rc, 3)
        self.assertIn("battles with a host error: 1; stages that failed: 0", out)
        self.assertIn("1 of 2 stages ahead covered by 1 lineups; test battles won 3 of 4", self.last(out))
        self.assertEqual(self.segments()[0][0], "open")
        self.rule = lambda *a: 1
        rc, out, _ = self.run_(ahead=2)
        self.assertEqual((rc, {s for s, _, _ in self.played}), (0, {POS}))
        self.assertIn("2 of 2 stages", self.last(out))

    def test_a_failed_stage_is_counted_and_not_in_the_file(self):
        self.store(won(2))
        real = ladder._play_stage

        def fails(task):
            if task["stage"] == POS:
                raise RuntimeError("made up")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", fails):
            rc, out, err = self.run_(ahead=2)
        self.assertEqual(rc, 3)
        self.assertIn("stages that failed: 1", out)
        self.assertIn("a stage failed: RuntimeError", err)
        self.assertEqual([p["stage"] for p in self.file()["played"]], [POS + 1])

    def test_a_newer_login(self):
        self.store(won(3))
        self.run_()
        self.ctx["today"]["login_ms"] = self.world.meta["login_ms"] = 12  # nothing played changed
        self.run_()
        self.assertEqual((self.played, self.file()["inputs"]["login_ms"]), ([], 12))
        self.ctx["today"]["state"] = self.world.meta["account_state"] = "new"
        rc, out, _ = self.run_()
        self.assertEqual((rc, len(self.played)), (0, 9))
        self.assertIn("stored battles reproduced 0 of 0", self.last(out))  # the stored rows are of the old state

    def test_an_older_login_leaves_the_file(self):
        self.store(won(3))
        self.ctx["today"]["login_ms"] = self.world.meta["login_ms"] = 12
        self.run_(ahead=2)
        before = self.plan_file.read_bytes()
        self.ctx["today"]["login_ms"] = self.world.meta["login_ms"] = 11
        for command in ("run", "extend"):
            rc, out, err = self.go(command, "--ahead", "3")
            self.assertEqual((rc, out, self.played), (1, "", []))
            self.assertIn("the plan file is of a later login than this run's: it stays as it is", err)
        self.assertEqual(self.plan_file.read_bytes(), before)

    def test_a_lineup_only_the_file_knows_does_not_cross_a_stage_of_several_fields(self):
        self.store({s: {A: (1, 33)} for s in (tlc.MULTI - 1, tlc.MULTI + 1)})
        argv = [x for s in (-1, 0, 1) for x in ("--stage", str(tlc.MULTI + s))]
        self.go("run", *argv)
        want = self.segments()
        self.store({s: {B: (2, 90)} for s in (tlc.MULTI - 1, tlc.MULTI + 1)}, state="st")
        con = sqlite3.connect(self.root / "history" / "battles.db")
        con.execute("DELETE FROM sightings WHERE run_id = 'run1'")  # the store no longer holds A
        con.commit()
        con.close()
        self.assertEqual(self.go("run", *argv)[0], 0)
        self.assertEqual((self.segments(), want[1][0]), (want, "unknown"))

    def test_a_changed_hero_plays_only_the_stages_that_field_it(self):
        c = (*A[:4], H[6])
        self.store({POS: {A: (1, 33)}, POS + 1: {c: (1, 33)}})
        self.run_(ahead=2)
        self.world.roster[H[6]] = tlh.Hero(tid=H[6], level=9).SerializeToString()
        self.assertEqual(self.run_(ahead=2)[0], 0)
        self.assertEqual({s for s, _, _ in self.played}, {POS + 1})

    def test_a_changed_buff_or_seed_plays_again(self):
        self.store(won(1))
        self.run_(ahead=1)
        self.world.seeds = [7, 9]
        self.run_(ahead=1)
        self.assertEqual(sorted({x for _, _, x in self.played}), sorted({7, 9, HELD[0]}))
        self.world.meta["buff"] = [97, 3, "computed"]
        self.run_(ahead=1)
        self.assertEqual(len(self.played), 3)

    def test_a_stored_battle_that_differs_is_counted_and_no_failure(self):
        self.store(won(2), damage=5)
        rc, out, _ = self.run_(ahead=2)
        self.assertEqual(rc, 0)
        self.assertIn("stored battle differs: 2", out)
        self.assertIn("stored battles reproduced 0 of 2", self.last(out))

    def test_a_stored_battle_of_other_inputs_is_not_compared(self):
        self.store(won(1), engine="d" * 16)
        self.assertIn("1 of 1 stages ahead covered by 1 lineups; test battles won 2 of 2; stored battles reproduced 0 of 0",
                      self.last(self.run_(ahead=1)[1]))

    def test_a_lineup_that_cannot_stand_as_stored_is_not_played(self):
        self.store({POS: {A: (1, 33), B: (1, 40)}})
        real = push.formation_units

        def refuse(units, tpl):
            if units[0][1] == A[0]:
                raise ValueError("other extra units")
            return real(units, tpl)
        with mock.patch.object(push, "formation_units", refuse):
            rc, out, _ = self.run_(ahead=1)
        self.assertEqual((rc, {h for _, h, _ in self.played}), (0, {B[0]}))
        self.assertIn("lineups that cannot stand on a stage as stored: 1", out)

    def test_refused_and_usage(self):
        rc, _, err = self.go("run", "--out-dir", str(REPO_ROOT / "test-push-inside-repo"), out_dir=False)
        self.assertEqual(rc, 2)
        self.assertIn("inside the source tree", err)
        for argv in (("--workers", "0"), ("--held-out", "-1"), ("--held-out", "x"), ("--stage", str(POS), "--all")):
            with self.subTest(argv):
                self.assertEqual(self.go("run", *argv)[0], 2)
        self.assertFalse(hasattr(self, "loaded"))
        self.assertFalse((REPO_ROOT / "test-push-inside-repo").exists())

    def test_no_store_and_no_line_in_progress(self):
        rc, _, err = self.run_()
        self.assertEqual(rc, 1)
        self.assertIn("no history store", err)
        self.store(won(1))
        self.ctx["progress"] = {}
        rc, _, err = self.run_()
        self.assertEqual(rc, 1)
        self.assertIn("no line in progress", err)
        self.assertFalse(self.plan_file.exists())


class HeldOut(Base):
    def test_none_plays_none_and_has_no_bound(self):
        self.store(won(2))
        rc, out, _ = self.run_("--held-out", "0", ahead=2)
        self.assertEqual((rc, sorted({x for _, _, x in self.played})), (0, [7, 8]))
        self.assertNotIn("held-out:", out)

    def test_a_loss_ends_no_segment_and_names_its_stage(self):
        self.store(won(3))
        self.rule = lambda stage, hero, seed: 2 if (stage, seed) == (POS + 1, HELD[0]) else 1
        rc, out, _ = self.run_()
        self.assertEqual((rc, self.segments()), (0, [("covered", 5, 7, [])]))
        low = winprob.estimate([1, 1, 2])["low"]
        self.assertIn(f"    held-out: 2 of 3 won; at least {int(low * 1000) / 10:.1f}% a battle (95%); lost on stage 6\n", out)
        self.assertIn("3 of 3 stages ahead covered by 1 lineups; test battles won 6 of 6", self.last(out))

    def test_the_bound_at_none_and_all_won(self):
        self.store(won(3))
        self.rule = lambda stage, hero, seed: 2 if seed == HELD[0] else 1
        self.assertIn("held-out: 0 of 3 won; at least 0.0% a battle (95%); lost on stages 5, 6, 7", self.run_()[1])
        self.plan_file.unlink()
        self.rule = lambda *a: 1
        self.assertIn("held-out: 3 of 3 won; at least 29.2% a battle (95%)\n", self.run_()[1])

    def test_the_seeds_are_fresh_the_same_and_only_the_missing_ones_play(self):
        self.store(won(1))
        self.world.seeds = [7, HELD[0]]  # a search seed of the scheme is never held out
        self.run_(ahead=1)
        ln = self.file()["lines"][0]
        self.assertEqual((ln["seeds"], ln["held_out"]), ([7, HELD[0]], [HELD[1]]))
        self.run_("--held-out", "2", ahead=1)
        self.assertEqual([x for _, _, x in self.played], [HELD[2]])
        self.assertFalse(set(self.file()["lines"][0]["held_out"]) & {7, HELD[0]})
        self.run_("--held-out", "1", ahead=1)
        self.assertEqual((self.played, [b["seed"] for b in self.file()["played"][0]["held_out"]]), ([], [HELD[1]]))


class Report(Base):
    def cache(self, login_ms=11):
        (self.root / "web").mkdir()
        con = sqlite3.connect(self.root / "web" / "site.db")
        con.execute("CREATE TABLE meta (key, value)")
        con.executemany("INSERT INTO meta VALUES (?,?)", [("account_name", "acct1"), ("account_login_ms", str(login_ms))])
        con.execute("CREATE TABLE names (kind, id, name, status, codename)")
        con.executemany("INSERT INTO names VALUES (?,?,?,?,?)",
                        [("unit", h, f"Name {'abcdefg'[i]}", "en", "x") for i, h in enumerate(H[:4])]
                        + [("artifact", ART, "Made Up", "en", "x")])
        con.commit()
        con.close()

    def test_it_reads_the_file_and_loads_no_game(self):
        self.store(won(3))
        run = self.run_()[1]
        del self.loaded
        rc, out, _ = self.go("report")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), [
            "regular AFK: at stage 5; stages in the plan: 3",
            "  stages 5 to 7: lineup 1 (3 stages, 33.0 s a stage)",
            "    held-out: 3 of 3 won; at least 29.2% a battle (95%)",
            self.last(run)])
        self.assertFalse(hasattr(self, "loaded"))

    def test_an_earlier_login_is_said(self):
        self.store(won(1))
        self.run_(ahead=1)
        self.cache(login_ms=12)
        self.assertIn("of an earlier login", self.go("report")[1])
        (self.root / "web" / "site.db").unlink()
        os.rmdir(self.root / "web")
        self.cache(login_ms=11)
        self.assertNotIn("earlier login", self.go("report")[1])

    def test_show_names_the_lineups(self):
        self.store(won(1))
        self.run_(ahead=1)
        rc, _, err = self.go("report", "--show")
        self.assertEqual(rc, 1)
        self.assertIn("no site cache", err)
        self.cache()
        rc, out, _ = self.go("report", "--show")
        self.assertEqual(rc, 0)
        self.assertIn("lineup 1: Name a sq 8, Name b sq 10, Name c sq 4, Name d sq 5, an unnamed unit sq 12 | artifact "
                      "Made Up", out)

    def test_no_file_and_a_broken_one(self):
        for text in (None, "{", "{}"):
            if text is not None:
                self.plan_file.parent.mkdir(parents=True, exist_ok=True)
                self.plan_file.write_text(text, encoding="utf-8", newline="\n")
            rc, _, err = self.go("report")
            self.assertEqual(rc, 1)
            self.assertIn("no valid plan file", err)

    def test_an_unreadable_site_cache_exits_1(self):
        self.store(won(1))
        self.run_(ahead=1)
        (self.root / "web").mkdir()
        (self.root / "web" / "site.db").write_bytes(b"no database " * 50)
        rc, _, err = self.go("report")
        self.assertEqual(rc, 1)
        self.assertIn("the site cache cannot be read", err)


if __name__ == "__main__":
    unittest.main()
