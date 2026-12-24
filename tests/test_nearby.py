"""tools.nearby (OPT-44 step 1): shortlist, reduced pool and backtest on a synthetic store with made-up hero ids."""
import contextlib
import hashlib
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from tools import nearby

SCHEMA = """
CREATE TABLE battles (battle_key TEXT PRIMARY KEY, team_key, units, result, damage, error, uid);
CREATE TABLE sightings (battle_key, run_id, pid, seq, source, site, stage, line, record_id);
CREATE INDEX sightings_by_stage ON sightings (stage, source);
"""


class Store:
    def __init__(self, folder):
        self.path = Path(folder) / "battles.db"
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        self.n = 0

    def add(self, stage, heroes, result=1, damage=10, site="team", source="optimizer", line=2, error=None,
            uid=None):
        self.n += 1
        key = f"b{self.n}"
        units = json.dumps([["hero", h, i + 1] for i, h in enumerate(heroes)])
        team = "-".join(str(h) for h in sorted(heroes))
        self.db.execute("INSERT INTO battles VALUES (?,?,?,?,?,?,?)",
                        (key, team, units, result, damage, error, uid))
        self.db.execute("INSERT INTO sightings VALUES (?,?,?,?,?,?,?,?,?)",
                        (key, "r", 1, self.n, source, site, stage, line, None))

    def close(self):
        if self.db is not None:
            self.db.commit()
            self.db.close()
            self.db = None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = Store(self.tmp.name)
        self.table = {}  # no registry unless a test sets one: the paths and queries as before
        reg = mock.patch("gamelab.accounts.load", side_effect=lambda *a, **k: self.table)
        reg.start()
        self.addCleanup(reg.stop)

    def run_cli(self, *args, **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nearby.main(list(args), **kw)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def ro(self):
        self.s.close()
        db = nearby.open_ro(self.s.path)
        self.addCleanup(db.close)
        return db


class TestWinningTeams(Base):
    def test_ignores_losses_errors_text_and_other_sources(self):
        self.s.add("100", [1, 2, 3, 4, 5], result=0)
        self.s.add("100", [1, 2, 3, 4, 6], error="boom")
        self.s.add("100", [1, 2, 3, 4, 7], source="transfer")
        self.s.add("100", [1, 2, 3, 4, 8])
        db = self.ro()
        self.assertEqual(list(nearby.winning_teams(db, 100)), [(1, 2, 3, 4, 8)])
        self.assertEqual(nearby.winning_teams(db, "dream-realm"), {})

    def test_same_set_two_orders_is_one_entry_with_best_damage(self):
        self.s.add("100", [5, 4, 3, 2, 1], damage=5)
        self.s.add("100", [1, 2, 3, 4, 5], damage=9)
        t = nearby.winning_teams(self.ro(), 100)
        self.assertEqual(len(t), 1)
        self.assertEqual(t[(1, 2, 3, 4, 5)].order, (1, 2, 3, 4, 5))

    def test_other_team_size_keeps_its_heroes(self):
        self.s.add("100", [1, 2, 3, 4])
        self.assertEqual(list(nearby.winning_teams(self.ro(), 100)), [(1, 2, 3, 4)])

    def test_site_filter(self):
        self.s.add("100", [1, 2, 3, 4, 5], site="search")
        db = self.ro()
        self.assertEqual(nearby.winning_teams(db, 100), {})


class TestSources(unittest.TestCase):
    def get_of(self, spec):
        return lambda x: spec.get(x)

    def test_nearest_first_lower_on_tie_never_itself(self):
        t = {(1, 2, 3, 4, 5): 1}
        get = self.get_of({x: (2, t) for x in (95, 98, 99, 100, 101, 102)})
        self.assertEqual([x for x, _ in nearby.sources(get, 100, 10, 4)], [99, 101, 98, 102])

    def test_span_count_and_lower_only(self):
        t = {(1, 2, 3, 4, 5): 1}
        get = self.get_of({x: (2, t) for x in (85, 90, 91, 111)})
        self.assertEqual([x for x, _ in nearby.sources(get, 100, 10, 3)], [91, 90])
        self.assertEqual([x for x, _ in nearby.sources(get, 100, 10, 1)], [91])
        self.assertEqual([x for x, _ in nearby.sources(get, 100, 11, 5, lower_only=True)], [91, 90])

    def test_other_line_and_empty_are_out(self):
        t = {(1, 2, 3, 4, 5): 1}
        get = self.get_of({99: (3, t), 98: (2, {}), 97: (2, t), 96: (2, t)})
        self.assertEqual([x for x, _ in nearby.sources(get, 100, 10, 3, line=2)], [97, 96])
        self.assertEqual([x for x, _ in nearby.sources(get, 100, 10, 3)], [99])


class TestPool(unittest.TestCase):
    def T(self, *order, damage=1):
        return nearby.Team(tuple(sorted(order)), order, damage)

    def test_shortlist_order_and_dedup(self):
        a = {(1, 2, 3, 4, 5): self.T(1, 2, 3, 4, 5, damage=1), (1, 2, 3, 4, 6): self.T(1, 2, 3, 4, 6, damage=9)}
        b = {(1, 2, 3, 4, 5): self.T(5, 4, 3, 2, 1, damage=99), (1, 2, 3, 4, 7): self.T(1, 2, 3, 4, 7, damage=2)}
        got = nearby.shortlist([(99, a), (98, b)], 3)
        self.assertEqual([t.key for t in got], [(1, 2, 3, 4, 6), (1, 2, 3, 4, 5), (1, 2, 3, 4, 7)])
        self.assertEqual(got[1].order, (1, 2, 3, 4, 5))
        self.assertEqual(len(nearby.shortlist([(99, a), (98, b)], 2)), 2)

    def test_frequency_ties_by_id_and_precedence_order(self):
        short = [self.T(30, 10, 20, 40, 50), self.T(30, 20, 10, 40, 60), self.T(10, 30, 20, 40, 70)]
        # frequency: 10,20,30,40 in 3 teams each; the rest in one; m=5 takes 50 by id
        self.assertEqual(nearby.reduced_pool(short, 5), [30, 10, 20, 40, 50])
        self.assertEqual(nearby.reduced_pool(short, 4), [])  # fewer than 5 heroes: none

    def test_small_pools(self):
        self.assertEqual(nearby.reduced_pool([self.T(1, 2, 3, 4)], 7), [])
        self.assertEqual(len(nearby.reduced_pool([self.T(1, 2, 3, 4, 5, 6)], 9)), 6)
        self.assertEqual(nearby.reduced_pool([], 7), [])


class TestBacktest(Base):
    def fill(self, stage, n, win, line=2, site="team"):
        for i in range(n):  # n distinct teams, none won
            self.s.add(str(stage), [1000 + i, 2000 + i, 3000 + i, 4000 + i, 5000 + i], result=0, line=line)
        if win:
            self.s.add(str(stage), win, line=line, site=site)

    def test_hits_and_misses(self):
        self.fill(100, 3, [1, 2, 3, 4, 5])
        self.fill(101, 3, [1, 2, 3, 4, 5])  # source 100 holds it: hit
        self.fill(102, 3, [9, 8, 7, 6, 5])  # source pool {1..5}: miss
        hits, n, _ = nearby.backtest(self.ro(), (5, 7), min_teams=3)
        # 100 has no lower source: not a target; 101 hits; 102 (sources 101, 100) misses
        self.assertEqual((hits, n), ({5: 1, 7: 1}, 2))

    def test_search_site_win_is_no_source_anywhere(self):
        self.fill(100, 3, [1, 2, 3, 4, 5], site="search")
        self.fill(101, 3, [1, 2, 3, 4, 5])
        db = self.ro()
        self.assertEqual(nearby.winning_teams(db, 100), {})
        self.assertEqual(nearby.backtest(db, (5,), min_teams=3), ({5: 0}, 0, {5: 0, "neither": 0}))

    def test_small_source_counts_and_small_stage_is_walked_not_counted(self):
        self.fill(100, 0, [1, 2, 3, 4, 5])  # one played team, won: a source
        self.fill(101, 0, [1, 2, 3, 4, 5])  # below min_teams: not counted, but a source for 102
        self.fill(102, 3, [1, 2, 3, 4, 5])
        self.assertEqual(nearby.backtest(self.ro(), (5,), min_teams=3), ({5: 1}, 1, {5: 1, "neither": 0}))

    def test_chained_differs_from_unchained(self):
        x, y = [10, 11, 12, 13, 14], [1, 2, 3, 4, 5]
        self.s.add("100", x, damage=1)
        self.s.add("101", x, damage=1)
        self.s.add("101", y, damage=9)
        self.s.add("102", y, damage=1)
        self.assertEqual(nearby.backtest(self.ro(), (5,), min_teams=1), ({5: 2}, 2, {5: 1, "neither": 1}))

    def test_same_pool_second_size_not_tried(self):
        self.s.add("100", [1, 2, 3, 4, 5])
        self.s.add("101", [9, 8, 7, 6, 5])
        # sources give a 5-hero pool for both sizes; the second is skipped, the stage is neither
        self.assertEqual(nearby.backtest(self.ro(), (5, 6), min_teams=1),
                         ({5: 0, 6: 0}, 1, {5: 0, 6: 0, "neither": 1}))

    def test_other_line_and_out_of_span_excluded(self):
        self.fill(100, 3, [1, 2, 3, 4, 5], line=3)
        self.fill(80, 3, [1, 2, 3, 4, 5])
        self.fill(101, 3, [1, 2, 3, 4, 5])
        hits, n, _ = nearby.backtest(self.ro(), (5,), min_teams=3)
        self.assertEqual(hits, {5: 0})

    def test_empty_store(self):
        self.assertEqual(nearby.backtest(self.ro(), (7, 9)), ({7: 0, 9: 0}, 0, {7: 0, 9: 0, "neither": 0}))

    def test_nonnumeric_stage_ignored(self):
        self.fill("dream-realm", 3, [1, 2, 3, 4, 5])
        self.assertEqual(nearby.backtest(self.ro(), (5,), min_teams=1), ({5: 0}, 0, {5: 0, "neither": 0}))


class TestCli(Base):
    def test_missing_store_exits_2(self):
        code, _, err = self.run_cli("backtest", "--history-dir", str(Path(self.tmp.name) / "none"))
        self.assertEqual(code, 2)
        self.assertIn("no store", err)

    def test_no_optimizer_sightings_zero_of_zero(self):
        self.s.add("100", [1, 2, 3, 4, 5], source="transfer")
        self.s.close()
        code, out, _ = self.run_cli("backtest", "--history-dir", self.tmp.name)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["rung 7: a winning team in 0 of 0", "rung 9: 0 of 0",
                                              "chained: rung 7 won 0, rung 9 won 0, neither 0 of 0"])

    def test_pool_size_parsing(self):
        self.s.close()
        h = ["--history-dir", self.tmp.name]
        self.assertEqual(self.run_cli("backtest", "--pool-size", "7,9", *h)[0], 0)
        for bad in ("9,7", "7,7", "4", "", "a", "7,,9"):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_cli("backtest", "--pool-size", bad, *h)[0], 2)

    def test_top_is_gone(self):
        self.s.close()
        self.assertEqual(self.run_cli("backtest", "--top", "5", "--history-dir", self.tmp.name)[0], 2)

    def test_span_sources_top_below_one_exit_2(self):
        self.s.close()
        for opt in ("--span", "--sources", "--shortlist"):
            for v in ("0", "-1"):
                with self.subTest(opt=opt, v=v):
                    self.assertEqual(self.run_cli("backtest", opt, v, "--history-dir", self.tmp.name)[0], 2)

    def test_store_bytes_unchanged(self):
        self.s.add("100", [1, 2, 3, 4, 5])
        self.s.close()
        before = digest(self.s.path)
        self.assertEqual(self.run_cli("backtest", "--history-dir", self.tmp.name)[0], 0)
        self.assertEqual(digest(self.s.path), before)
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["battles.db"])


class TestPlan(Base):
    def setUp(self):
        super().setUp()
        self.share = Path(self.tmp.name) / "share"
        self.share.mkdir()

    def win(self, stage, heroes, line=2):
        self.s.add(str(stage), heroes, line=line)

    def plan(self, *args, lines=None, store=True):
        self.s.close()
        launched = []
        lk = lines or (lambda stages: {x: 2 for x in stages})
        with mock.patch("subprocess.run", side_effect=lambda *a, **k: launched.append(a)), \
                mock.patch("subprocess.Popen", side_effect=lambda *a, **k: launched.append(a)):
            r = self.run_cli("plan", *args, "--history-dir", self.tmp.name, lines=lk,
                             share_dir=lambda st: self.share / str(st))
        self.assertEqual(launched, [])  # the launcher is never called
        return r

    def test_ladder_skipped_and_no_source_lines(self):
        for x in (900274, 900276, 900270):
            self.win(x, [1, 2, 3, 4, 5, 6, 7, 8, 9])
        (self.share / "88").mkdir()
        (self.share / "88" / "1.png").write_bytes(b"x")
        code, out, _ = self.plan("900275", "90", "88")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "88: skipped (1 PNGs)", "90: no source",
            "900275: sources 900274, 900276, 900270; rung 7: 21 teams, rung 9: 126 teams",
            "3 stages: 1 skipped, 1 with a ladder, 1 with no source"])

    def test_redo_plans_a_stage_with_pngs(self):
        self.win(99, [1, 2, 3, 4, 5, 6, 7])
        (self.share / "100").mkdir()
        (self.share / "100" / "1.png").write_bytes(b"x")
        out = self.plan("100", "--redo", "--pool-size", "7")[1]
        self.assertIn("100: has 1 PNGs: fallback only", out)  # never a rung: it would delete the drawings
        self.assertIn("1 fallback only", out.splitlines()[-1])
        self.assertEqual(self.plan("100", "--redo", "--pool-size", "7")[0], 0)

    def test_exit_2_cases(self):
        for args in (["100", "100"], ["a"], [], ["100", "--seeds", "3"], ["100", "--wor"]):
            with self.subTest(args=args):
                self.assertEqual(self.plan(*args)[0], 2)

    def test_lookup_rejection_exits_2_with_message(self):
        def bad(stages):
            raise SystemExit("stage 5 is not in the Stage config")
        code, _, err = self.plan("5", lines=bad)
        self.assertEqual(code, 2)
        self.assertIn("not in the Stage config", err)

    def test_no_store_is_no_source(self):
        s2 = Path(self.tmp.name) / "empty"
        s2.mkdir()
        self.s.close()
        code, out, _ = self.run_cli("plan", "100", "--history-dir", str(s2), lines=lambda st: {x: 2 for x in st},
                                    share_dir=lambda st: self.share / str(st))
        self.assertEqual((code, out.splitlines()[0]), (0, "100: no source"))

    def test_line_must_match_and_higher_is_a_source_lower_first_on_tie(self):
        self.win(99, [1, 2, 3, 4, 5, 6, 7], line=3)
        self.win(101, [1, 2, 3, 4, 5, 6, 7])
        self.win(98, [1, 2, 3, 4, 5, 6, 7])
        self.win(102, [1, 2, 3, 4, 5, 6, 7])
        out = self.plan("100", "--pool-size", "7", "--sources", "3")[1]
        self.assertIn("100: sources 101, 98, 102;", out)  # 99 is line 3; 98 before 102 on a tie

    def test_four_hero_source_is_no_source(self):
        self.win(99, [1, 2, 3, 4])
        self.assertEqual(self.plan("100")[1].splitlines()[0], "100: no source")

    def test_pool_size_5_is_one_team_and_seven_heroes_make_one_rung(self):
        self.win(99, [1, 2, 3, 4, 5, 6, 7])
        self.assertIn("rung 5: 1 teams", self.plan("100", "--pool-size", "5")[1])
        out = self.plan("100")[1]
        self.assertIn("100: sources 99; rung 7: 21 teams\n", out)
        self.assertNotIn("rung 9", out)

    def test_store_bytes_unchanged(self):
        self.win(99, [1, 2, 3, 4, 5, 6, 7])
        self.s.close()
        before = digest(self.s.path)
        self.plan("100")
        self.assertEqual(digest(self.s.path), before)


class Fake:
    """A stand-in for the launcher: records argv and env, and plays a script of exit statuses/effects."""

    def __init__(self, share, script=None, store=None):
        self.share, self.script, self.calls, self.store = share, script or (lambda argv, n: ("win", 0)), [], store

    def __call__(self, argv, env):
        self.calls.append((argv, env))
        kind, code = self.script(argv, len(self.calls))
        if "--plan" in argv:
            return code
        stage = argv[argv.index("tools.stage_pngs") + 1] if "tools.stage_pngs" in argv else argv[argv.index("-m") + 2]
        d = self.share / stage
        d.mkdir(exist_ok=True)
        if kind == "win":
            for f in d.glob("*.png"):  # sync_folder: every PNG not kept is removed
                f.unlink()
            (d / "1.png").write_bytes(b"x")
            (d / "index.json").write_text(json.dumps({"key": "k", "files": ["1.png"]}), encoding="utf-8")
        elif kind == "empty":
            (d / "index.json").write_text(json.dumps({"key": "k", "files": [] if len(self.calls) else 0}), encoding="utf-8")
        elif kind == "notjson":
            (d / "index.json").write_text("{", encoding="utf-8")
        elif kind == "notlist":
            (d / "index.json").write_text(json.dumps({"files": "x"}), encoding="utf-8")
        return code

    def argvs(self):
        return [" ".join(a[a.index("tools.stage_pngs") + 1:]) for a, _ in self.calls]


class TestRun(Base):
    def setUp(self):
        super().setUp()
        self.share = Path(self.tmp.name) / "share"
        self.share.mkdir()

    def win(self, stage, heroes=(1, 2, 3, 4, 5, 6, 7, 8, 9), line=2):
        self.s.add(str(stage), list(heroes), line=line)

    def reset(self):
        shutil.rmtree(self.share)
        self.share.mkdir()

    def go(self, *args, fake=None, tail=(), history=True):
        self.s.close()
        fake = fake or Fake(self.share)
        argv = ["run", *args] + (["--history-dir", self.tmp.name] if history else [])
        if tail:
            argv += ["--", *tail]
        r = self.run_cli(*argv, lines=lambda st: {x: 2 for x in st}, share_dir=lambda st: self.share / str(st),
                         call=fake)
        return r, fake

    def test_rung_7_wins_one_call_after_preflight(self):
        self.win(99)
        (code, out, _), f = self.go("100")
        self.assertEqual(code, 0)
        self.assertEqual(len(f.calls), 2)
        self.assertTrue(f.calls[0][0][-1] == "--plan")
        self.assertTrue(f.argvs()[1].startswith("100 --pool 1,2,3,4,5,6,7 --place 0"))
        self.assertIn("rung 7 won 1", out.splitlines()[-1])
        self.assertIn("calls failed 0", out)

    def test_rung_7_loses_rung_9_wins(self):
        self.win(99)
        f = Fake(self.share, lambda argv, n: ("empty", 0) if n == 2 else ("win", 0))
        (code, out, _), f = self.go("100", fake=f)
        self.assertEqual((code, len(f.calls)), (0, 3))
        self.assertIn("rung 9 won 1", out)

    def test_both_lose_fallback_wins_or_loses(self):
        self.win(99)
        f = Fake(self.share, lambda argv, n: ("win", 0) if n == 4 else ("empty", 0))
        (code, out, _), f = self.go("100", fake=f)
        self.assertEqual((code, len(f.calls)), (0, 4))
        self.assertIn("full search won 1", out)
        self.assertNotIn("--pool", f.argvs()[3])
        self.reset()
        f = Fake(self.share, lambda argv, n: ("empty", 0))
        (code, out, _), f = self.go("100", fake=f)
        self.assertIn("no winner 1", out)

    def test_no_source_and_no_store_go_to_the_fallback_only(self):
        (code, out, _), f = self.go("100")
        self.assertEqual(len(f.calls), 2)
        self.assertNotIn("--pool", f.argvs()[1])
        s2 = Path(self.tmp.name) / "none"
        s2.mkdir()
        f = Fake(self.share)
        r = self.run_cli("run", "101", "--history-dir", str(s2), lines=lambda st: {x: 2 for x in st},
                         share_dir=lambda st: self.share / str(st), call=f)
        self.assertEqual(len(f.calls), 2)
        self.assertNotIn("--pool", f.argvs()[1])

    def test_fallback_none(self):
        (code, out, _), f = self.go("100", "--fallback", "none")
        self.assertEqual(len(f.calls), 1)  # the preflight only
        self.assertIn("not searched in full 1", out)

    def test_failed_calls(self):
        self.win(99)
        f = Fake(self.share, lambda argv, n: ("none", 1) if n == 2 else ("win", 0))
        (code, out, _), f = self.go("100", fake=f)
        self.assertEqual((code, len(f.calls)), (1, 3))
        self.assertIn("rung 9 won 1", out)
        self.assertIn("calls failed 1", out)
        for kind in ("none", "notjson", "notlist"):  # exit 0 with no index / bad index
            with self.subTest(kind=kind):
                self.reset()
                f = Fake(self.share, lambda argv, n, k=kind: (k, 0) if n > 1 else ("win", 0))
                (code, out, _), f = self.go("100", "--fallback", "none", fake=f)
                self.assertEqual(code, 1)
                self.assertIn("failed 1; calls failed 2", out)  # both rungs failed

    def test_unchanged_index_is_a_failed_call(self):
        self.win(99)
        d = self.share / "100"
        d.mkdir()
        (d / "index.json").write_text(json.dumps({"files": []}), encoding="utf-8")
        f = Fake(self.share, lambda argv, n: ("same", 0))
        (code, out, _), f = self.go("100", "--fallback", "none", fake=f)
        self.assertEqual(code, 1)
        self.assertIn("failed 1; calls failed 2", out)

    def test_last_call_failed_stage_is_failed(self):
        f = Fake(self.share, lambda argv, n: ("none", 1) if n > 1 else ("win", 0))
        (code, out, _), f = self.go("100", fake=f)
        self.assertEqual(code, 1)
        self.assertIn("failed 1", out)

    def test_chain_next_stage_sees_the_win(self):
        self.win(99)
        s = self

        def script(argv, n):
            if "--plan" not in argv and argv[argv.index("tools.stage_pngs") + 1] == "100":
                db = sqlite3.connect(s.s.path)  # the child merges its win into the store
                st = Store.__new__(Store)
                st.db, st.n, st.path = db, 1000, s.s.path
                st.add("100", [1, 2, 3, 4, 5, 6, 7, 8, 9])
                st.close()
            return ("win", 0)
        (code, out, _), f = self.go("101", "100", fake=Fake(self.share, script))
        # preflight, rung 7 of 100, rung 7 of 101; 100 ran first
        self.assertEqual([a.split()[0] for a in f.argvs()], ["100", "100", "101"])
        self.assertIn("rung 7 won 2", out)
        plan_after = self.run_cli("plan", "102", "--history-dir", self.tmp.name, lines=lambda st: {x: 2 for x in st},
                                  share_dir=lambda st: self.share / str(st))[1]
        self.assertIn("102: sources 100, 99", plan_after)

    def test_skip_and_redo_and_no_preflight_when_all_skipped(self):
        d = self.share / "100"
        d.mkdir()
        (d / "1.png").write_bytes(b"x")
        (code, out, _), f = self.go("100")
        self.assertEqual((code, f.calls), (0, []))
        self.assertIn("skipped 1", out)
        (code, out, _), f = self.go("100", "--redo")
        self.assertGreater(len(f.calls), 0)

    def test_stage_with_pngs_never_gets_a_rung_under_redo(self):
        self.win(99)
        d = self.share / "100"
        d.mkdir()
        (d / "old.png").write_bytes(b"x")  # a full search's drawing
        (code, out, _), f = self.go("100", "--redo")
        self.assertEqual(code, 0)
        self.assertTrue(all("--pool" not in a for a, _ in f.calls))
        self.assertEqual(len(f.calls), 2)  # preflight and the fallback
        self.assertIn("full search won 1", out)

    def test_redo_with_fallback_none_and_pngs_exits_2_before_any_call(self):
        d = self.share / "100"
        d.mkdir()
        (d / "old.png").write_bytes(b"x")
        (code, _, err), f = self.go("100", "--redo", "--fallback", "none")
        self.assertEqual((code, f.calls), (2, []))
        self.assertIn("PNGs", err)
        (d / "old.png").unlink()  # no PNGs: --redo is a no-op for the rule
        self.assertEqual(self.go("100", "--redo", "--fallback", "none")[0][0], 0)

    def test_buff_date_is_resolved_once_for_every_child(self):
        self.win(99)
        for given, prefix in ((None, "auto@"), ("now", "")):
            self.reset()
            extra = ["--buff-date", given] if given else []
            (code, _, _), f = self.go("100", "101", *extra)
            vals = {a[a.index("--buff-date") + 1] for a, _ in f.calls}
            self.assertEqual(len(vals), 1, vals)
            v = vals.pop()
            self.assertTrue(v.startswith(prefix) and v[len(prefix):].isdigit(), v)
        self.reset()
        (code, _, _), f = self.go("100", "--buff-date", "2026-12-01")
        self.assertEqual({a[a.index("--buff-date") + 1] for a, _ in f.calls}, {"2026-12-01"})

    def test_history_option_is_refused(self):
        for cmd in ("run", "plan", "backtest"):
            code, _, err = self.run_cli(cmd, *(["100"] if cmd != "backtest" else []), "--history", "on")
            self.assertEqual(code, 2)
            self.assertIn("--history-dir", err)

    def test_forwarding(self):
        self.win(99)
        (code, out, _), f = self.go("100", "--captures", "A", "B", "--account-from", "auto", "--account-from", "none",
                                    "--seeds", "3", "--workers", "2", fake=None)
        for argv, env in f.calls:
            self.assertIn("--captures A B", " ".join(argv))
            self.assertIn("--account-from auto --account-from none", " ".join(argv))
            self.assertIn("--seeds 3", " ".join(argv))
        self.assertTrue(all(e["GAMELAB_HISTORY_DIR"].endswith(Path(self.tmp.name).name) for _, e in f.calls))

    def test_tail_reaches_the_fallback_only(self):
        self.win(99)
        f = Fake(self.share, lambda argv, n: ("empty", 0) if n in (2, 3) else ("win", 0))
        (code, out, _), f = self.go("100", fake=f, tail=("--extra", "2", "--effort", "quick"))
        a = f.argvs()
        self.assertIn("--plan", f.calls[0][0])
        self.assertIn("--extra 2 --effort quick", a[0])  # preflight carries it (fallback full)
        self.assertNotIn("--extra", a[1] + a[2])
        self.assertIn("--extra 2 --effort quick", a[3])

    def test_tail_rejected(self):
        for tail in (["--pool", "1,2,3,4,5"], ["--plan"], ["--history", "x"], ["--seeds", "3"], ["--captures", "A"],
                     ["--see", "3"], ["3"], ["--workers", "2"], ["--min-wins", "2"]):
            with self.subTest(tail=tail):
                (code, _, _), f = self.go("100", tail=tail)
                self.assertEqual((code, f.calls), (2, []))
        (code, _, _), f = self.go("100", "--fallback", "none", tail=["--extra", "2"])
        self.assertEqual((code, f.calls), (2, []))

    def test_preflight_failure_exits_2_and_nothing_else_runs(self):
        self.win(99)
        f = Fake(self.share, lambda argv, n: ("none", 3))
        (code, _, _), f = self.go("100", fake=f)
        self.assertEqual((code, len(f.calls)), (2, 1))
        (code, _, _), f = self.go("100", "--fallback", "none", fake=Fake(self.share, lambda a, n: ("none", 3)),
                                  tail=())
        self.assertEqual(code, 2)

    def test_spool_only_refuses_run_but_not_plan(self):
        (Path(self.tmp.name) / "SPOOL_ONLY").write_text("", encoding="utf-8")
        (code, _, err), f = self.go("100")
        self.assertEqual((code, f.calls), (2, []))
        self.assertIn("spool-only", err)
        self.assertEqual(self.run_cli("plan", "100", "--history-dir", self.tmp.name, lines=lambda st: {x: 2 for x in st},
                                      share_dir=lambda st: self.share / str(st))[0], 0)

    def test_duplicate_and_lookup_errors_exit_2(self):
        (code, _, _), f = self.go("100", "100")
        self.assertEqual((code, f.calls), (2, []))

    def test_interrupt_summary_counts_the_first_stage(self):
        def script(argv, n):
            if n >= 3:
                raise KeyboardInterrupt
            return ("win", 0)
        self.s.close()
        out = io.StringIO()
        f = Fake(self.share, script)
        with contextlib.redirect_stdout(out), self.assertRaises(KeyboardInterrupt):
            nearby.main(["run", "100", "101", "--history-dir", self.tmp.name], lines=lambda st: {x: 2 for x in st},
                        share_dir=lambda st: self.share / str(st), call=f)
        self.assertIn("full search won 1", out.getvalue())

    def test_store_bytes_unchanged(self):
        self.win(99)
        self.s.close()
        before = digest(self.s.path)
        self.go("100")
        self.assertEqual(digest(self.s.path), before)


if __name__ == "__main__":
    unittest.main()


class TestAccount(Base):
    """ENV-2 step 6: --acct, the per-account share folder, the uid filter of the store queries."""
    TABLE = {"acct1": 1001, "acct2": 2002}

    def registry(self, table):
        self.table = table

    def test_two_accounts_and_no_choice_exit_2_before_any_search(self):
        self.registry(self.TABLE)
        self.s.add("99", [1, 2, 3, 4, 5, 6, 7, 8, 9], uid=1001)
        self.s.close()
        calls = []
        for argv in (["run", "100"], ["plan", "100"], ["backtest"]):
            code, _, err = self.run_cli(*argv, "--history-dir", self.tmp.name, lines=lambda st: {x: 2 for x in st},
                                        share_dir=lambda st: Path(self.tmp.name) / str(st),
                                        call=lambda *a: calls.append(a) or 0)
            self.assertEqual(code, 2)
            self.assertIn("acct1, acct2", err)
            self.assertNotIn("1001", err)
        self.assertEqual(calls, [])

    def test_unregistered_uid_refused_when_a_registry_exists(self):
        self.registry(self.TABLE)
        code, _, err = self.run_cli("run", "100", "--uid", "777", "--history-dir", self.tmp.name)
        self.assertEqual(code, 2)
        self.assertIn("not registered", err)
        self.assertNotIn("777", err)

    def test_with_an_empty_registry_uid_works_as_before(self):  # review fix 3
        self.s.close()
        seen = []
        code, _, err = self.run_cli("run", "100", "--uid", "777", "--history-dir", self.tmp.name,
                                    lines=lambda st: {x: 2 for x in st}, share_dir=lambda st: Path(self.tmp.name) / str(st),
                                    call=lambda argv, env: seen.append(argv) or 1)
        self.assertNotIn("not registered", err)
        self.assertTrue(seen)
        for argv in seen:
            self.assertEqual(argv[argv.index("--uid") + 1], "777")
            self.assertNotIn("--acct", argv)
        self.registry(self.TABLE)  # the same uid with a registry that does not hold it
        self.assertEqual(self.run_cli("run", "100", "--uid", "777", "--history-dir", self.tmp.name)[0], 2)

    def test_a_flat_layout_with_a_registry_is_refused_naming_adopt(self):  # review fix 1
        self.registry(self.TABLE)
        work = Path(self.tmp.name) / "work"
        (work / "share" / "123").mkdir(parents=True)
        self.s.close()
        for cmd in ("plan", "run"):
            with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}):
                code, _, err = self.run_cli(cmd, "100", "--acct", "acct1", "--history-dir", self.tmp.name,
                                            lines=lambda st: {x: 2 for x in st}, call=lambda *a: self.fail("started"))
            self.assertEqual(code, 2, cmd)
            self.assertIn("tools.accounts adopt", err)
        # an adopted work folder goes on
        (work / "share" / "123").rmdir()
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}):
            self.assertEqual(self.run_cli("plan", "100", "--acct", "acct1", "--history-dir", self.tmp.name,
                                          lines=lambda st: {x: 2 for x in st})[0], 0)

    def test_acct_and_uid_are_exclusive(self):
        self.registry(self.TABLE)
        code, _, err = self.run_cli("run", "100", "--uid", "1001", "--acct", "acct1")
        self.assertEqual(code, 2)

    def test_queries_filter_by_uid_and_none_means_all(self):
        self.s.add("99", [1, 2, 3, 4, 5, 6, 7, 8, 9], uid=1001)
        self.s.add("99", [11, 12, 13, 14, 15, 16, 17, 18, 19], uid=2002)
        self.s.close()
        db = nearby.open_ro(self.s.path)
        self.assertEqual(len(nearby.winning_teams(db, 99)), 2)
        self.assertEqual(len(nearby.winning_teams(db, 99, 1001)), 1)
        self.assertEqual(len(nearby.read_all(db)[2][99]), 2)
        self.assertEqual(len(nearby.read_all(db, 2002)[2][99]), 1)
        db.close()

    def test_children_get_the_name_not_both_and_the_share_folder_is_the_account_s(self):
        self.registry(self.TABLE)
        self.s.close()
        seen = []
        shares = []

        def share(st):
            shares.append(st)
            return Path(self.tmp.name) / "s" / str(st)
        self.run_cli("run", "100", "--acct", "acct2", "--history-dir", self.tmp.name,
                     lines=lambda st: {x: 2 for x in st}, share_dir=share, call=lambda argv, env: seen.append(argv) or 1)
        self.assertTrue(seen)
        for argv in seen:
            self.assertIn("--acct", argv)
            self.assertEqual(argv[argv.index("--acct") + 1], "acct2")
            self.assertNotIn("--uid", argv)
        self.assertEqual(nearby._share_dir(5, "acct2").parts[-2:], ("acct2", "5"))
        self.assertEqual(nearby._share_dir(5).parts[-2:], ("share", "5"))

    def test_plan_with_acct_writes_nothing(self):
        self.registry(self.TABLE)
        self.s.close()
        before = sorted(p.name for p in Path(self.tmp.name).iterdir())
        code, _, _ = self.run_cli("plan", "100", "--acct", "acct1", "--history-dir", self.tmp.name,
                                  lines=lambda st: {x: 2 for x in st}, share_dir=lambda st: Path(self.tmp.name) / str(st))
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), before)
