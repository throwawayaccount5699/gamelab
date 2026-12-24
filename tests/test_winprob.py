"""tools.winprob: steps 1 and 2 (counting, statistics, seeds) and step 4 (`teams`) on hand-built inputs, no game data."""
import json
import math
import os
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

from tests import test_recheck as rc  # the module, so its test classes are not collected here
from tests.test_lineup_history import Base
from tools import lineup
from tools import winprob as wp

End = namedtuple("End", "start_ms reply")


def play_by(table):
    """A fake `play`: the item's result per ults setting, or an exception when the entry is an Exception."""
    def play(item, ults):
        v = table[item][ults]
        if isinstance(v, Exception):
            raise v
        return v
    return play


class FollowedBy(unittest.TestCase):
    def test_accepted_and_refused(self):
        self.assertEqual(wp.followed_by([End(1, object()), End(2, None)]), {1: "win", 2: "refused"})

    def test_two_ends_for_one_start(self):
        for ends in ([End(1, None), End(1, object())], [End(1, object()), End(1, None)]):
            self.assertEqual(wp.followed_by(ends), {1: "win"})
        self.assertEqual(wp.followed_by([End(1, None), End(1, None)]), {1: "refused"})


class CountPredictions(unittest.TestCase):
    def test_counts(self):
        both = lambda v: {"auto": v, "backstage": v}
        table = {"a": both(1), "b": both(2), "c": both(2), "d": both(1), "e": {"auto": 1, "backstage": 2}}
        rows = [("win", False, "a"), ("refused", False, "b"), ("none", True, "c"), ("none", False, "d"),
                ("win", False, "e"), ("win", False, None)]
        c = wp.count_predictions(rows, play_by(table))
        self.assertEqual((c["total"], c["apart"], c["win"], c["refused"], c["none"], c["backstage"]),
                         (5, 1, 2, 1, 2, 1))
        self.assertEqual((c["agree"], c["agree_win"], c["agree_loss"], c["agree_backstage"]), (4, 2, 2, 3))
        self.assertEqual(wp.starts_text(c), [
            "captured stage starts: 5; followed by an accepted end 2, a refused end 1, no end 2; backstage 1",
            "not played (no request or no data): 1",
            "host on the start's own seed: 4 of 5 captured stage starts give what followed "
            "(wins 2 of 2, losses 2 of 3); errors 0",
            "same result with ults backstage: 3 of 5"])

    def test_no_request_is_not_played(self):
        played = []
        c = wp.count_predictions([("win", False, None)], lambda i, u: played.append(i))
        self.assertEqual((c["apart"], c["total"], played), (1, 0, []))

    def test_host_error_is_not_agreeing_and_run_goes_on(self):
        table = {"a": {"auto": RuntimeError("x"), "backstage": 1}, "b": {"auto": 1, "backstage": RuntimeError("y")}}
        c = wp.count_predictions([("win", False, "a"), ("win", False, "b")], play_by(table))
        self.assertEqual((c["total"], c["agree"], c["error"], c["agree_backstage"]), (2, 1, 1, 1))

    def test_zero_starts_prints_nothing_and_exits_1(self):
        self.assertEqual(wp.count_predictions([], lambda i, u: 1)["total"], 0)
        out, err = [], []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(wp, "read_rows", return_value=[]), \
                mock.patch("tools.check_stage._switch_to_hotupdate"), mock.patch("gamelab.sim.host.available", lambda: True), \
                mock.patch("gamelab.server.codec.request_key", lambda: b"k"), mock.patch("gamelab.sim.host.pool", lambda: None):
            (Path(d) / "s1").mkdir()
            (Path(d) / "s1" / "a_dn.bin").write_bytes(b"")
            self.assertEqual(wp.starts(argv_root=d, out=out.append, err=err.append), 1)
        self.assertEqual(out, [])
        self.assertIn("no captured stage start", err[0])

    def test_missing_pack_exits_1_with_reason(self):
        err = []
        with mock.patch("tools.check_stage._switch_to_hotupdate"), mock.patch("gamelab.sim.host.available", lambda: False):
            self.assertEqual(wp.starts(out=lambda m: None, err=err.append), 1)
        self.assertIn("no decoded pack", err[0])

    def test_missing_key_and_captures_exit_1_with_reason(self):
        err = []
        with mock.patch("tools.check_stage._switch_to_hotupdate"), mock.patch("gamelab.sim.host.available", lambda: True), \
                mock.patch("gamelab.server.codec.request_key", lambda: None):
            self.assertEqual(wp.starts(out=lambda m: None, err=err.append), 1)
        self.assertIn("request key", err[0])
        err.clear()
        with tempfile.TemporaryDirectory() as d, mock.patch("tools.check_stage._switch_to_hotupdate"), \
                mock.patch("gamelab.sim.host.available", lambda: True), mock.patch("gamelab.server.codec.request_key", lambda: b"k"):
            self.assertEqual(wp.starts(argv_root=d, out=lambda m: None, err=err.append), 1)
        self.assertIn("no captures", err[0])


class RealStarts(unittest.TestCase):
    def test_followed_counts_add_up(self):
        from gamelab.paths import WORK_DIR_NAME, main_checkout
        streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not streams.is_dir() or not any(streams.glob("*/*_dn.bin")):
            self.skipTest("no captures")
        with mock.patch.dict(os.environ):
            from tools import check_stage
            check_stage._switch_to_hotupdate()
            from gamelab.server import codec
            from gamelab.sim import host
            if not host.available() or codec.request_key() is None:
                self.skipTest("no pack or key")
            dns = sorted(d for s in sorted(streams.glob("*")) if s.is_dir() for d in s.glob("*_dn.bin"))
            rows = wp.read_rows(dns, host.pool(), codec.request_key())
            c = wp.count_predictions(rows, lambda i, u: 0)  # a stand-in play: only the followed counts are asserted
            self.assertEqual(c["win"] + c["refused"] + c["none"], c["total"])
            self.assertEqual(c["total"] + c["apart"], len(rows))


REF = [(0, 30, 0, 0.115703), (30, 30, 0.884297, 1), (15, 30, 0.312970, 0.687030), (1, 10, 0.002529, 0.445016),
       (5, 10, 0.187086, 0.812914), (29, 30, 0.827831, 0.999156), (0, 1, 0, 0.975), (1, 1, 0.025, 1),
       (0, 3, 0, 0.707598), (3, 3, 0.292402, 1), (50, 100, 0.398321, 0.601679)]


class Interval(unittest.TestCase):
    def test_reference_values(self):
        for k, n, lo, hi in REF:
            low, high = wp.clopper_pearson(k, n)
            self.assertAlmostEqual(low, lo, delta=1e-6, msg=(k, n))
            self.assertAlmostEqual(high, hi, delta=1e-6, msg=(k, n))

    def test_rejects(self):
        for k, n in ((-1, 5), (6, 5), (0, 0), (1, -1), (1.0, 5), (1, 5.0), ("1", 5), (True, 5), (None, 5)):
            with self.assertRaises(ValueError, msg=(k, n)):
                wp.clopper_pearson(k, n)
        for conf in (0, 1, -0.5, 95, "0.9", None, True):
            with self.assertRaises(ValueError, msg=conf):
                wp.clopper_pearson(3, 10, conf)

    def test_symmetry_and_monotone(self):
        for n in (1, 2, 7, 30):
            prev = (-1, -1)
            for k in range(n + 1):
                low, high = wp.clopper_pearson(k, n)
                lo2, hi2 = wp.clopper_pearson(n - k, n)
                self.assertAlmostEqual(low, 1 - hi2, delta=1e-9)
                self.assertAlmostEqual(high, 1 - lo2, delta=1e-9)
                self.assertGreaterEqual(low, prev[0])
                self.assertGreaterEqual(high, prev[1])
                self.assertLessEqual(low, k / n)
                self.assertGreaterEqual(high, k / n)
                prev = (low, high)

    def test_exact_coverage_at_n20(self):
        n = 20
        iv = [wp.clopper_pearson(k, n) for k in range(n + 1)]
        for i in range(1, 100):
            p = i / 100
            cover = math.fsum(math.comb(n, k) * p ** k * (1 - p) ** (n - k)
                              for k in range(n + 1) if iv[k][0] <= p <= iv[k][1])
            self.assertGreaterEqual(cover, 0.95 - 1e-12, msg=p)

    def test_large_n_is_fast(self):
        import time
        # CPU time: wall time fails on a busy machine (1.4 to 2.2 s wall against 0.40 s CPU, 2026-12-22)
        t = time.process_time()
        low, high = wp.clopper_pearson(5000, 10000)
        self.assertLess(time.process_time() - t, 1.0)
        self.assertLess(low, 0.5)
        self.assertGreater(high, 0.5)

    def test_confidence_changes_width(self):
        a, b = wp.clopper_pearson(5, 10, 0.90), wp.clopper_pearson(5, 10, 0.99)
        self.assertGreater(a[0], b[0])
        self.assertLess(a[1], b[1])


class Attempts(unittest.TestCase):
    def test_values(self):
        self.assertEqual(wp.attempts(5, 10, 0.25, 0.8), (2.0, 1 / 0.8, 4.0))

    def test_zero_wins(self):
        self.assertEqual(wp.attempts(0, 30, 0.0, 0.1157), (None, 1 / 0.1157, None))

    def test_low_zero_only(self):
        self.assertEqual(wp.attempts(1, 10, 0.0, 0.4), (10.0, 2.5, None))


class Seeds(unittest.TestCase):
    def test_deterministic_distinct_in_range(self):
        s = wp.fresh_seeds(500)
        self.assertEqual(s, wp.fresh_seeds(500))
        self.assertEqual(len(set(s)), 500)
        self.assertTrue(all(2 <= x < 2 ** 32 for x in s))

    def test_exclude_and_prefix_and_empty(self):
        s = wp.fresh_seeds(20)
        t = wp.fresh_seeds(20, exclude=s[:5])
        self.assertTrue(set(s[:5]).isdisjoint(t))
        self.assertEqual(wp.fresh_seeds(0), [])
        self.assertEqual(wp.fresh_seeds(40)[:20], s)
        self.assertEqual(wp.fresh_seeds(40, exclude=s[:5])[:20], t)

    def test_rejects(self):
        for n in (-1, 1.5, "3", None, True):
            with self.assertRaises(ValueError):
                wp.fresh_seeds(n)


class Estimate(unittest.TestCase):
    def test_errors_left_out(self):
        e = wp.estimate([1, 2, None, 1, 0, None])
        self.assertEqual((e["n"], e["wins"], e["errors"]), (4, 2, 2))
        self.assertEqual(e["p"], 0.5)
        low, high = wp.clopper_pearson(2, 4)
        self.assertEqual((e["low"], e["high"]), (low, high))
        self.assertEqual(e["attempts"], wp.attempts(2, 4, low, high))

    def test_no_played_seed(self):
        e = wp.estimate([None, None])
        self.assertEqual((e["n"], e["errors"], e["p"], e["attempts"]), (0, 2, None, None))
        self.assertEqual(wp.estimate([])["n"], 0)

    def test_confidence_passed_on(self):
        self.assertEqual(wp.estimate([1, 0], 0.5)["low"], wp.clopper_pearson(1, 2, 0.5)[0])


class Compare(unittest.TestCase):
    def check(self, pairs, want):
        got = wp.compare(pairs)
        self.assertEqual(got[0], want[0])
        for a, b in zip(got[1:3], want[1:3]):
            self.assertAlmostEqual(a, b, delta=1e-4)
        self.assertEqual(got[3], want[3])

    def test_reference_values(self):
        self.check([(10, 20, 10, 20)], (1, 0.0, 0.0, 0))
        self.check([(15, 20, 5, 20)], (1, -3.1623, 10.0, 1))
        self.check([(15, 20, 5, 20), (5, 20, 15, 20)], (2, 0.0, 20.0, 2))
        self.check([(0, 10, 0, 10), (3, 10, 6, 20)], (1, 0.0, 0.0, 0))
        self.check([(2, 10, 9, 30), (20, 40, 12, 20)], (2, 0.9495, 0.9119, 0))

    def test_empty_and_all_uninformative(self):
        self.assertEqual(wp.compare([]), (0, 0.0, 0.0, 0))
        self.assertEqual(wp.compare([(0, 5, 0, 5), (5, 5, 5, 5)]), (0, 0.0, 0.0, 0))


def fake_work(t):
    """A module-level stand-in for `winprob._work` that a worker process can import: every matched team gets 2 wins of
    3 seeds and no engine is touched."""
    recs = []
    for w, verdict, rows in t["row"]:
        recs.append(wp.team_record(w, {"key": rows[0]["battle_key"], "kind": "same"},
                                   [[s, 1 if i < 2 else 0, 100] for i, s in enumerate(wp.fresh_seeds(3, t["seed_list"]))],
                                   t["confidence"]))
    return dict(played=4, reused=0, errors=0, unmatched=0, not_replayed={}, excluded=0, pairs=[], records=recs,
                est=[wp.estimate([1, 1, 0], t["confidence"]) for _ in recs])


class Teams(Base):
    """OPT-46 step 4: `tools.winprob teams` on a synthetic store (the builders of test_recheck) and a fake engine whose
    result is a win on an even seed; anchors (seeds 7 and 8) then replay as `same` or `differ`, both accepted."""
    win = staticmethod(rc.Recheck.win)
    fake_init, log_run, tasks, result, simple = rc.Recheck.fake_init, rc.Recheck.log_run, rc.Recheck.tasks, rc.Recheck.result, rc.Recheck.simple

    def setUp(self):
        Base.setUp(self)
        self.hist = Path(self._tmp.name) / "hist"
        self.lineup = Path(self._tmp.name) / "lineup"
        self.lineup.mkdir()
        self.out_dir = Path(self._tmp.name) / "out"
        self.work = Path(self._tmp.name) / "work"
        self.work.mkdir()
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        env.start()
        self.addCleanup(env.stop)
        for p in (mock.patch.object(lineup, "pack_hash", return_value="p"), mock.patch.object(lineup, "_init", self.fake_init)):
            p.start()
            self.addCleanup(p.stop)

    def fresh_run(self, lua, msg, ults=None):
        seed = msg["data"]["seed"]
        return {"result": 1 if seed % 2 == 0 else 0, "damage": 100 + seed, "battleSecs": 33}

    def teams(self, *argv, out=True):
        argv = ["--dir", str(self.lineup), "--history", str(self.hist), *(["--out", str(self.out_dir)] if out else []), *argv]
        if "--workers" not in argv:
            argv = [*argv, "--workers", "1"]  # the fakes of these tests do not reach a worker process
        o, e = [], []
        try:
            with mock.patch.object(self.host, "run", self.fresh_run):
                code = wp.teams(argv, out=o.append, err=e.append)
        except SystemExit as x:
            code = x.code
        return code, "\n".join(o), "\n".join(e)

    def tree(self, *folders):
        return {str(p): p.read_bytes() for f in folders for p in sorted(Path(f).rglob("*")) if p.is_file()}

    def doc(self, name="7-a.json"):
        return json.loads((self.out_dir / name).read_text(encoding="utf-8"))

    def test_rejected_options_exit_2_before_any_battle(self):
        self.simple("7-a.json")
        with mock.patch("tools.history_replay.replay_seeds") as rs:
            for argv in (["--seeds", "0"], ["--seeds", "10001"], ["--seeds", "x"], ["--confidence", "0"],
                         ["--confidence", "1"], ["--confidence", "95"], ["--teams", "0"], ["--limit", "0"],
                         ["--stage", "99"]):
                code, out, err = self.teams(*argv)
                self.assertEqual(code, 2, argv)
            rs.assert_not_called()
        self.assertFalse(self.out_dir.exists())

    def test_out_inside_repo_results_history_share_and_missing_inputs(self):
        self.simple("7-a.json")
        repo = Path(__file__).resolve().parent.parent
        for target in (repo / "winprob_out", self.lineup / "x", self.hist / "x", self.work / "share" / "x"):
            code, out, err = self.teams("--out", str(target), out=False)
            self.assertEqual(code, 2, target)
            self.assertEqual(out, "", target)
        self.assertFalse((repo / "winprob_out").exists())
        code, _, err = self.teams("--history", str(Path(self._tmp.name) / "nohist"))
        self.assertEqual(code, 2)
        self.assertIn("no history store", err)

    def test_missing_results_folder(self):
        code, _, err = wp_run(self, ["--dir", str(self.lineup / "nope"), "--history", str(self.hist), "--out", str(self.out_dir)])
        self.assertEqual(code, 2)
        self.assertIn("no saved results folder", err)

    def test_plan_plays_and_writes_nothing(self):
        self.simple("7-a.json")
        before = self.tree(self.lineup, self.hist)
        with mock.patch("tools.history_replay.replay_seeds") as rs:
            code, out, _ = self.teams("--plan", "--seeds", "4")
        rs.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("selected: 1 results, 1 teams", out)
        self.assertIn("battles: 5", out)
        self.assertFalse(self.out_dir.exists())
        self.assertEqual(self.tree(self.lineup, self.hist), before)

    def test_estimate_file_and_byte_identical_inputs(self):
        self.simple("7-a.json")
        before = self.tree(self.lineup, self.hist)
        code, out, _ = self.teams("--seeds", "6")
        self.assertEqual(code, 0, out)
        self.assertIn("teams estimated: 1 of 1 (not matched 0; anchor not replayed 0)", out)
        self.assertIn("battles played 7, reused 0, errors 0", out)
        self.assertEqual(self.tree(self.lineup, self.hist), before)
        self.assertEqual(sorted(p.name for p in self.out_dir.iterdir()), ["7-a.json"])
        d = self.doc()
        (t,) = d["stages"]["1"]["teams"]
        seeds = wp.fresh_seeds(6, exclude=rc.SEEDS)
        self.assertEqual([r[0] for r in t["seeds"]], seeds)
        wins = sum(s % 2 == 0 for s in seeds)
        self.assertEqual((t["n"], t["wins"], t["errors"], t["saved_wins"], t["order"]), (6, wins, 0, 2, list(rc.HEROES)))
        self.assertEqual((t["low"], t["high"]), wp.clopper_pearson(wins, 6))
        self.assertEqual(t["anchor"]["kind"] in ("same", "differ"), True)
        self.assertEqual((d["seed_scheme"], d["pack_hash"], d["file"]), (wp.SCHEME, "p", "7-a.json"))

    def test_second_run_plays_nothing_and_files_are_identical(self):
        self.simple("7-a.json")
        self.teams("--seeds", "5")
        first = self.tree(self.out_dir)
        code, out, _ = self.teams("--seeds", "5")
        self.assertEqual(code, 0)
        self.assertIn("battles played 0, reused 5", out)
        self.assertEqual(self.tree(self.out_dir), first)
        self.assertFalse(list(self.out_dir.glob("*.tmp")))

    def test_larger_seeds_plays_only_the_new_ones_and_smaller_keeps_the_file(self):
        self.simple("7-a.json")
        self.teams("--seeds", "3")
        code, out, _ = self.teams("--seeds", "5")
        self.assertIn("battles played 3, reused 0", out)  # the anchor and two new seeds
        big = self.tree(self.out_dir)
        direct = Path(self._tmp.name) / "direct"
        self.teams("--seeds", "5", "--out", str(direct))
        self.assertEqual(self.doc(), json.loads((direct / "7-a.json").read_text(encoding="utf-8")))
        code, out, _ = self.teams("--seeds", "2")
        self.assertIn("battles played 0, reused 2", out)
        self.assertEqual(self.tree(self.out_dir), big)

    def test_rerun_plays_again(self):
        self.simple("7-a.json")
        self.teams("--seeds", "3")
        first = self.tree(self.out_dir)
        _, out, _ = self.teams("--seeds", "3", "--rerun")
        self.assertIn("battles played 4", out)
        self.assertEqual(self.tree(self.out_dir), first)

    def test_corrupt_and_other_engine_files_are_replaced_and_counted(self):
        self.simple("7-a.json")
        self.out_dir.mkdir()
        (self.out_dir / "7-a.json").write_text("{nope", encoding="utf-8")
        _, out, _ = self.teams("--seeds", "3")
        self.assertIn("1 corrupt, 0 for another engine or pack", out)
        self.assertEqual(self.doc()["stages"]["1"]["teams"][0]["n"], 3)
        d = self.doc()
        d["engine_digest"] = "x"
        (self.out_dir / "7-a.json").write_text(json.dumps(d), encoding="utf-8")
        _, out, _ = self.teams("--seeds", "3")
        self.assertIn("0 corrupt, 1 for another engine or pack", out)
        self.assertIn("battles played 4", out)

    def test_row_of_another_pack_is_counted_and_not_played(self):
        self.simple("7-a.json")
        with mock.patch.object(lineup, "pack_hash", return_value="q"):
            code, out, _ = self.teams("--seeds", "3")
        self.assertEqual(code, 1)
        self.assertIn("anchor not replayed 1 by kind: other pack 1", out)
        self.assertIn("battles played 0", out)

    def test_team_not_matched(self):
        rank, placed = self.win(wins=1)  # the stored battles have 2 wins on the fake host
        self.result("7-a.json", [rank], [placed])
        self.log_run(["--json", "/w/7-a.json"], self.tasks())
        code, out, _ = self.teams("--seeds", "3")
        self.assertEqual(code, 1)
        self.assertIn("teams estimated: 0 of 1 (not matched 1;", out)
        self.assertIn("stored outcome differs 1", out)

    def test_every_seed_an_error_gives_no_estimate(self):
        self.simple("7-a.json")

        def run(lua, msg, ults=None):
            if msg["data"]["seed"] in rc.SEEDS:
                return {"result": 1, "damage": 100 + msg["data"]["seed"], "battleSecs": 33}
            raise RuntimeError("boom")
        o = []
        with mock.patch.object(self.host, "run", run):
            code = wp.teams(["--dir", str(self.lineup), "--history", str(self.hist), "--out", str(self.out_dir),
                             "--seeds", "3"], out=o.append, err=o.append)
        self.assertEqual(code, 1)
        text = "\n".join(o)
        self.assertIn("teams estimated: 0 of 1", text)
        self.assertIn("errors 3", text)
        (t,) = self.doc()["stages"]["1"]["teams"]
        self.assertEqual((t["n"], t["errors"], t["p"], t["attempts"]), (0, 3, None, None))

    def test_two_teams_and_teams_option(self):
        r1, p1 = self.win(team=rc.HEROES, wins=2)
        r2, p2 = self.win(team=(1, 2, 3, 4, 6), wins=1, dmg=sum(100 + s for s in rc.SEEDS))
        self.result("7-a.json", [r1, r2], [p1, p2])
        self.log_run(["--json", "/w/7-a.json"], self.tasks(), outcome=lambda s: {"result": 1, "damage": 100 + s, "battleSecs": 33})
        self.log_run(["--json", "/w/7-a.json"], self.tasks(heroes=(1, 2, 3, 4, 6)),
                     outcome=lambda s: {"result": 1 if s == 7 else 0, "damage": 100 + s, "battleSecs": 33})
        code, out, _ = self.teams("--plan")
        self.assertIn("selected: 1 results, 2 teams", out)
        code, out, _ = self.teams("--plan", "--teams", "1")
        self.assertIn("selected: 1 results, 1 teams", out)
        self.assertIn("battles: 31", out)

    def test_default_stdout_has_no_ids_or_seeds(self):
        self.simple("7-a.json")
        _, out, _ = self.teams("--seeds", "4")
        for seed in wp.fresh_seeds(4, exclude=rc.SEEDS):
            self.assertNotIn(str(seed), out)
        self.assertNotRegex(out, r"(?i)uid|hid|hero")

    # --- step 5: server-issued seeds beside generated ones
    def test_partial_keeps_teams_below_their_search_seeds(self):
        self.simple("7-a.json")  # 2 wins of 2 seeds: not partial
        code, out, _ = self.teams("--plan", "--partial")
        self.assertIn("selected: 0 results, 0 teams", out)
        rank, placed = self.win(wins=1, dmg=107 + 108)
        self.result("8-b.json", [rank], [placed])
        self.log_run(["--json", "/w/8-b.json"], self.tasks(), outcome=lambda s: {"result": 1 if s == 7 else 0, "damage": 100 + s, "battleSecs": 33})
        _, out, _ = self.teams("--plan", "--partial")
        self.assertIn("selected: 1 results, 1 teams", out)

    def partial_team(self):
        rank, placed = self.win(wins=1, dmg=107 + 108)
        self.result("8-b.json", [rank], [placed])
        self.log_run(["--json", "/w/8-b.json"], self.tasks(),
                     outcome=lambda s: {"result": 1 if s == 7 else 0, "damage": 100 + s, "battleSecs": 33})

    def test_server_seeds_are_kept_apart_and_never_in_the_estimate(self):
        self.partial_team()
        with mock.patch.object(wp, "read_server_seeds", return_value=[901, 902, 903, 904]):
            code, out, _ = self.teams("--partial", "--seeds", "6", "--server-seeds")
            plan = self.teams("--partial", "--seeds", "6", "--server-seeds", "--plan")[1]
        self.assertEqual(code, 0, out)
        self.assertIn("server-issued seeds: 4 distinct", out)
        self.assertIn("battles played 11", out)  # the anchor, 6 generated, 4 server-issued
        self.assertIn("generated vs server-issued: ", out)
        self.assertIn("battles: 11 (6 seeds and 4 server-issued seeds", plan)
        (t,) = self.doc("8-b.json")["stages"]["1"]["teams"]
        self.assertEqual([r[0] for r in t["server_seeds"]], [901, 902, 903, 904])
        self.assertEqual(t["n"], 6)
        gen = wp.fresh_seeds(6, exclude=rc.SEEDS)
        self.assertEqual([r[0] for r in t["seeds"]], gen)
        # the same estimate without the flag, in another folder
        other = Path(self._tmp.name) / "other"
        self.teams("--partial", "--seeds", "6", "--out", str(other))
        t2 = json.loads((other / "8-b.json").read_text(encoding="utf-8"))["stages"]["1"]["teams"][0]
        self.assertEqual({k: t[k] for k in ("seeds", "n", "wins", "errors", "p", "low", "high", "attempts")},
                         {k: t2[k] for k in ("seeds", "n", "wins", "errors", "p", "low", "high", "attempts")})
        self.assertNotIn("server_seeds", t2)

    def test_server_seeds_reused_and_flag_absent_keeps_them(self):
        self.partial_team()
        with mock.patch.object(wp, "read_server_seeds", return_value=[901, 902]):
            self.teams("--partial", "--seeds", "3", "--server-seeds")
            first = self.tree(self.out_dir)
            _, out, _ = self.teams("--partial", "--seeds", "3", "--server-seeds")
        self.assertIn("battles played 0, reused 5", out)
        self.assertEqual(self.tree(self.out_dir), first)
        _, out, _ = self.teams("--partial", "--seeds", "3")
        self.assertIn("battles played 0", out)
        self.assertEqual(self.tree(self.out_dir), first)

    def test_no_server_seeds_is_exit_2_before_any_battle(self):
        self.partial_team()
        with mock.patch.object(wp, "read_server_seeds", return_value=None), \
                mock.patch("tools.history_replay.replay_seeds") as rs:
            code, out, _ = self.teams("--partial", "--server-seeds")
        self.assertEqual(code, 2)
        rs.assert_not_called()

    def test_read_server_seeds_reasons(self):
        err = []
        with mock.patch("gamelab.sim.host.available", lambda: False):
            self.assertIsNone(wp.read_server_seeds(None, err.append))
        self.assertIn("no decoded pack", err[-1])
        with mock.patch("gamelab.sim.host.available", lambda: True), mock.patch("gamelab.server.codec.request_key", lambda: None):
            self.assertIsNone(wp.read_server_seeds(None, err.append))
        self.assertIn("request key", err[-1])
        pool = mock.Mock(side_effect=AssertionError("the pool is built only when there are gate streams"))
        with mock.patch("gamelab.sim.host.available", lambda: True), mock.patch("gamelab.server.codec.request_key", lambda: b"k"), \
                mock.patch("gamelab.sim.host.pool", pool):
            self.assertIsNone(wp.read_server_seeds(Path(self._tmp.name) / "none", err.append))
            self.assertIn("no captures", err[-1])
            empty = Path(self._tmp.name) / "empty"
            empty.mkdir()
            self.assertIsNone(wp.read_server_seeds(empty, err.append))
            self.assertIn("no recorded battle", err[-1])
        pool.assert_not_called()

    # --- step 6: workers and the cost line
    def two_results(self):
        self.simple("7-a.json")
        self.simple("9-c.json", team=(1, 2, 3, 4, 6), tasks=self.tasks(heroes=(1, 2, 3, 4, 6)))

    def serial_pool(self, made):
        class Pool:
            def __init__(self, max_workers):
                made.append(max_workers)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def map(self, f, it):
                return map(f, it)
        return mock.patch.object(wp, "ProcessPoolExecutor", Pool)

    def test_workers_rejected(self):
        self.simple("7-a.json")
        for bad in ("0", "-1", "x", "1.5"):
            code, _, _ = self.teams("--workers", bad)
            self.assertEqual(code, 2, bad)
        self.assertFalse(self.out_dir.exists())

    def test_one_and_two_workers_write_identical_files(self):
        self.two_results()
        made = []
        other = Path(self._tmp.name) / "other"
        with self.serial_pool(made):
            c1, o1, _ = self.teams("--seeds", "4", "--workers", "1")
            c2, o2, _ = self.teams("--seeds", "4", "--workers", "2", "--out", str(other))
        self.assertEqual((c1, c2, made), (0, 0, [2]))  # one worker is in-process, two use the pool
        self.assertEqual(self.tree(self.out_dir).keys() | set(), {str(p) for p in self.out_dir.iterdir()})
        a = {Path(k).name: v for k, v in self.tree(self.out_dir).items()}
        b = {Path(k).name: v for k, v in self.tree(other).items()}
        self.assertEqual(a, b)
        self.assertEqual(sorted(a), ["7-a.json", "9-c.json"])

    def test_a_worker_that_raises_fails_that_result_only(self):
        self.two_results()
        real = wp.play_result

        def play(db, t):
            if list(t["row"][0][0]["order"]) == [1, 2, 3, 4, 6]:
                raise RuntimeError("boom")
            return real(db, t)
        with mock.patch.object(wp, "play_result", play):
            code, out, _ = self.teams("--seeds", "3", "--verbose")
        self.assertEqual(code, 1)
        self.assertIn("teams estimated: 1 of 2", out)
        self.assertIn("results that failed: 1", out)
        self.assertIn("failed (RuntimeError)", out)
        self.assertEqual(sorted(p.name for p in self.out_dir.iterdir()), ["7-a.json"])

    def test_cost_line_and_plan_time_name_the_rates_source(self):
        self.simple("7-a.json")
        code, out, _ = self.teams("--seeds", "3")
        self.assertRegex(out, r"cost: 4 battles in [0-9.]+ s, [0-9.]+ worker-seconds a battle")
        _, out, _ = self.teams("--seeds", "3")
        self.assertRegex(out, r"cost: 0 battles in [0-9.]+ s\n")
        _, out, _ = self.teams("--plan", "--seeds", "3", "--workers", "4")
        self.assertIn("battles: 4", out)
        self.assertIn("(rates: reference)", out)
        self.assertIn("on 1 workers", out)  # one result: no more than one worker is used
        self.assertFalse((self.work / "run_cost").exists())

    def test_plan_names_measured_rates_and_does_not_write_them(self):
        self.simple("7-a.json")
        rates = self.work / "run_cost" / "rates.json"
        rates.parent.mkdir()
        from tools import run_cost
        rates.write_text(json.dumps({run_cost.host_key(): {"team": 2.5}}), encoding="utf-8")
        before = rates.read_bytes()
        _, out, _ = self.teams("--plan", "--seeds", "3", "--workers", "2")
        self.assertIn("(rates: measured on this machine)", out)
        self.assertEqual(rates.read_bytes(), before)
        self.teams("--seeds", "3")
        self.assertEqual(rates.read_bytes(), before)

    # --- review fixes
    def own_seed_result(self, sl, name="8-b.json"):
        rank, placed = self.win(wins=1, dmg=sum(rc.damage(x) for x in sl), seeds=sl)
        self.result(name, [rank], [placed], seeds=sl)
        self.log_run(["--json", f"/w/{name}"], self.tasks(seeds=sl),
                     outcome=lambda x: {"result": 1 if x == sl[0] else 0, "damage": 100 + x, "battleSecs": 33})

    def test_server_seed_equal_to_a_search_seed_is_left_out(self):
        self.own_seed_result([7, 8])
        with mock.patch.object(wp, "read_server_seeds", return_value=[7, 901, 902]):
            code, out, _ = self.teams("--partial", "--seeds", "3", "--server-seeds")
            plan = self.teams("--partial", "--seeds", "3", "--server-seeds", "--plan")[1]
        self.assertEqual(code, 0, out)
        self.assertIn("server-issued seeds: 3 distinct", out)
        self.assertIn("left out because they are the result's own search seed: 1 (over 1 results)", out)
        self.assertIn("battles played 6", out)  # the anchor, 3 generated and the 2 server-issued that are held out
        self.assertIn("battles: 6 (", plan)
        (t,) = self.doc("8-b.json")["stages"]["1"]["teams"]
        self.assertEqual([r[0] for r in t["server_seeds"]], [901, 902])

    def test_stale_server_seed_of_an_older_file_is_dropped(self):
        self.own_seed_result([7, 8])
        with mock.patch.object(wp, "read_server_seeds", return_value=[901, 902]):
            self.teams("--partial", "--seeds", "3", "--server-seeds")
        d = self.doc("8-b.json")
        t = d["stages"]["1"]["teams"][0]
        t["server_seeds"].append([7, 1, 107])  # as a file written before the seed was left out
        (self.out_dir / "8-b.json").write_text(json.dumps(d), encoding="utf-8")
        with mock.patch.object(wp, "read_server_seeds", return_value=[7, 901, 902]):
            _, out, _ = self.teams("--partial", "--seeds", "3", "--server-seeds")
        self.assertIn("battles played 0", out)
        self.assertEqual([r[0] for r in self.doc("8-b.json")["stages"]["1"]["teams"][0]["server_seeds"]], [901, 902])

    def test_a_generated_seed_equal_to_a_search_seed_is_never_played(self):
        first = wp.fresh_seeds(1)[0]
        self.own_seed_result([first, 8])
        code, out, _ = self.teams("--partial", "--seeds", "4")
        self.assertEqual(code, 0, out)
        (t,) = self.doc("8-b.json")["stages"]["1"]["teams"]
        got = [r[0] for r in t["seeds"]]
        self.assertNotIn(first, got)
        self.assertEqual(got, wp.fresh_seeds(4, exclude=[first, 8]))

    def two_team_result(self):
        r1, p1 = self.win(team=rc.HEROES, wins=2)
        r2, p2 = self.win(team=(1, 2, 3, 4, 6), wins=2)
        self.result("7-a.json", [r1, r2], [p1, p2])
        self.log_run(["--json", "/w/7-a.json"], self.tasks() + self.tasks(heroes=(1, 2, 3, 4, 6)))

    def test_rerun_with_a_narrower_selection_keeps_the_other_records(self):
        self.two_team_result()
        self.simple("9-c.json", team=(1, 2, 3, 4, 7), tasks=self.tasks(heroes=(1, 2, 3, 4, 7)))
        self.teams("--seeds", "3")
        full = self.tree(self.out_dir)
        self.assertEqual(len(self.doc()["stages"]["1"]["teams"]), 2)
        _, out, _ = self.teams("--seeds", "3", "--rerun", "--teams", "1", "--limit", "1")
        self.assertIn("battles played 4", out)  # one team: the anchor and 3 seeds
        self.assertEqual(self.tree(self.out_dir), full)  # same results, nothing dropped, 9-c.json kept
        _, out, _ = self.teams("--seeds", "5", "--rerun", "--teams", "1", "--limit", "1")
        teams = self.doc()["stages"]["1"]["teams"]
        self.assertEqual(sorted(t["n"] for t in teams), [3, 5])  # the selected team is replaced, the other kept
        self.assertEqual(json.loads((self.out_dir / "9-c.json").read_text(encoding="utf-8")),
                         json.loads(full[str(self.out_dir / "9-c.json")]))

    def test_confidence_is_per_record_and_mixed_when_they_differ(self):
        self.two_team_result()
        self.teams("--seeds", "3")
        d = self.doc()
        self.assertEqual(d["confidence"], 0.95)
        self.assertEqual({t["confidence"] for t in d["stages"]["1"]["teams"]}, {0.95})
        self.teams("--seeds", "3", "--confidence", "0.9", "--teams", "1")
        d = self.doc()
        self.assertEqual(sorted(t["confidence"] for t in d["stages"]["1"]["teams"]), [0.9, 0.95])
        self.assertEqual(d["confidence"], "mixed")
        self.teams("--seeds", "3", "--confidence", "0.9")
        d = self.doc()
        self.assertEqual((d["confidence"], {t["confidence"] for t in d["stages"]["1"]["teams"]}), (0.9, {0.9}))
        self.assertEqual(d["stages"]["1"]["teams"][0]["low"], wp.clopper_pearson(d["stages"]["1"]["teams"][0]["wins"], 3, 0.9)[0])

    def test_nothing_selected_is_exit_1_with_a_reason(self):
        self.simple("7-a.json")
        code, out, err = self.teams("--min-wins", "99")
        self.assertEqual(code, 1)
        self.assertIn("nothing selected", err)
        self.assertIn("selected: 0 results, 0 teams", out)
        code, _, err = self.teams("--min-wins", "99", "--plan")
        self.assertEqual(code, 1)
        self.assertFalse(self.out_dir.exists())

    def test_failed_result_names_stage_and_file_only_with_verbose(self):
        self.simple("7-a.json")
        with mock.patch.object(wp, "play_result", side_effect=RuntimeError("boom")):
            _, out, _ = self.teams("--seeds", "3")
            _, vout, _ = self.teams("--seeds", "3", "--verbose")
        self.assertIn("results that failed: 1", out)
        self.assertNotIn("7-a.json", out)
        self.assertNotIn("stage 1", out)
        self.assertIn("7-a.json: failed (RuntimeError)", vout)

    def test_a_real_process_pool_of_two_gives_the_files_of_one_process(self):
        self.two_results()
        other = Path(self._tmp.name) / "other"
        with mock.patch.object(wp, "_work", fake_work):  # the engine fakes of these tests do not cross a process
            c1, _, _ = self.teams("--seeds", "3", "--workers", "1")
            c2, o2, _ = self.teams("--seeds", "3", "--workers", "2", "--out", str(other))
        self.assertEqual((c1, c2), (0, 0))
        self.assertIn("teams estimated: 2 of 2", o2)
        a = {Path(k).name: v for k, v in self.tree(self.out_dir).items()}
        b = {Path(k).name: v for k, v in self.tree(other).items()}
        self.assertEqual(sorted(a), ["7-a.json", "9-c.json"])
        self.assertEqual(a, b)

    def test_bands(self):
        e = lambda p, low=None: {"p": p, "low": low}  # noqa: E731
        got = wp.band_counts([e(0), e(0.1), e(0.25), e(0.6), e(0.99), e(1), e(None)])
        self.assertEqual(got, {"0": 1, "0-0.25": 1, "0.25-0.5": 1, "0.5-0.75": 1, "0.75-1": 1, "1": 1})

    def test_write_json_is_atomic_and_skips_identical(self):
        p = Path(self._tmp.name) / "x.json"
        self.assertTrue(wp.write_json(p, {"a": 1}))
        self.assertFalse(wp.write_json(p, {"a": 1}))
        self.assertEqual(p.read_bytes(), b'{\n "a": 1\n}\n')
        self.assertEqual([x.name for x in p.parent.glob("x*")], ["x.json"])


def wp_run(case, argv):
    o, e = [], []
    try:
        code = wp.teams(argv, out=o.append, err=e.append)
    except SystemExit as x:
        code = x.code
    return code, "\n".join(o), "\n".join(e)


if __name__ == "__main__":
    unittest.main()
