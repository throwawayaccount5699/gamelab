"""tools.synergy (WEB-3 step 1): the statistic, the reader and `measure` on a hand-built store with invented ids."""
import contextlib
import io
import json
import itertools
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools import synergy

SCHEMA = """
CREATE TABLE runs (run_id TEXT PRIMARY KEY, started_at);
CREATE TABLE battles (battle_key TEXT PRIMARY KEY, team_key, seed, result, error, units, damage);
CREATE TABLE sightings (battle_key, run_id, pid, seq, source, site, stage, line);
"""


class Store:
    def __init__(self, folder):
        self.path = Path(folder) / "battles.db"
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        self.n = 0

    def run(self, run_id, started):
        if started is not None:
            self.db.execute("INSERT INTO runs VALUES (?,?)", (run_id, started))

    def add(self, stage, run_id, team, seed=1, result=1, site="team", source="optimizer", line=2, error=None):
        self.n += 1
        key = f"b{self.n}"
        self.db.execute("INSERT INTO battles VALUES (?,?,?,?,?,NULL,NULL)",
                        (key, "-".join(map(str, sorted(team))), seed, result, error))
        self.db.execute("INSERT INTO sightings VALUES (?,?,?,?,?,?,?,?)",
                        (key, run_id, 1, self.n, source, site, stage, line))

    def search(self, stage, run_id, heroes, k, f, seed=1, skip=0, **kw):
        """Every k-subset of `heroes` with result 1 (win) when f(team) else 2; skip drops the last `skip` teams."""
        teams = list(itertools.combinations(heroes, k))
        for t in teams[:len(teams) - skip]:
            self.add(stage, run_id, t, seed=seed, result=1 if f(t) else 2, **kw)

    def place(self, stage, run_id, units, damage, seed=1, team="1-2-3-4-5", error=None):
        """One `screen` battle: `units` is [[kind, id, square]]; its damage is `damage`."""
        self.n += 1
        key = f"b{self.n}"
        self.db.execute("INSERT INTO battles VALUES (?,?,?,?,?,?,?)",
                        (key, team, seed, 1, error, json.dumps(units), damage))
        self.db.execute("INSERT INTO sightings VALUES (?,?,?,?,?,?,?,?)",
                        (key, run_id, 1, self.n, "optimizer", "screen", stage, 2))

    def commit(self):
        if self.db is None:
            return
        self.db.commit()
        self.db.close()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.s = Store(tmp.name)

    def read(self):
        self.s.commit()
        from tools.nearby import open_ro
        db = open_ro(self.s.path)
        self.addCleanup(db.close)
        return synergy.read_searches(db)


H7 = [101, 102, 103, 104, 105, 106, 107]
H8 = H7 + [108]


class TestEffects(unittest.TestCase):
    def test_additive_has_zero_synergy(self):
        w = [0.1, 0.2, 0.05, 0.3, 0.0, 0.15, 0.25]
        y = [sum(w[i] for i in c) for c in itertools.combinations(range(7), 5)]
        m, up, syn = synergy.effects(7, 5, y)
        self.assertLess(max(abs(s) for s in syn), 1e-12)
        self.assertAlmostEqual(m, sum(y) / len(y))

    def test_one_pair_bonus(self):
        b = 0.3
        y = [b if (0 in c and 1 in c) else 0.0 for c in itertools.combinations(range(7), 5)]
        _, up, syn = synergy.effects(7, 5, y)
        pairs = list(itertools.combinations(range(7), 2))
        self.assertAlmostEqual(syn[pairs.index((0, 1))], b / 15, places=12)
        for h in range(7):
            self.assertLess(abs(sum(s for s, p in zip(syn, pairs) if h in p)), 1e-12)

    def test_n14_k5_bonus(self):
        b = 1.0
        y = [b if (3 in c and 9 in c) else 0.0 for c in itertools.combinations(range(14), 5)]
        _, _, syn = synergy.effects(14, 5, y)
        pairs = list(itertools.combinations(range(14), 2))
        self.assertAlmostEqual(syn[pairs.index((3, 9))], 6 * b / 13, places=12)

    def test_all_zero_and_k4(self):
        _, up, syn = synergy.effects(7, 5, [0.0] * 21)
        self.assertEqual((set(up), set(syn)), ({0.0}, {0.0}))
        y = [0.1 * (0 in c) for c in itertools.combinations(range(6), 4)]
        _, up, syn = synergy.effects(6, 4, y)
        self.assertLess(max(abs(s) for s in syn), 1e-12)
        self.assertGreater(up[0], 0)


class TestReader(Base):
    def test_complete_search_and_k4(self):
        self.s.search("100", "r1", H7, 5, lambda t: 101 in t)
        self.s.search("101", "r1", H7[:6], 4, lambda t: True)
        found, counts = self.read()
        self.assertEqual((counts["searches"], counts["stages"], counts["incomplete"]), (2, 2, 0))
        self.assertEqual(sorted(s.k for s in found), [4, 5])

    def test_mixed_sizes_not_a_search(self):
        self.s.search("100", "r1", H7, 5, lambda t: True)
        self.s.add("100", "r1", (101, 102, 103, 104))
        found, counts = self.read()
        self.assertEqual((found, counts["mixed"], counts["incomplete"], counts["searches"]), ([], 1, 1, 0))

    def test_missing_team_is_incomplete(self):
        self.s.search("100", "r1", H7, 5, lambda t: True, skip=1)
        found, counts = self.read()
        self.assertEqual((found, counts["incomplete"]), ([], 1))

    def test_too_few_heroes_is_incomplete(self):
        self.s.search("100", "r1", H7[:6], 5, lambda t: True)
        found, counts = self.read()
        self.assertEqual((found, counts["incomplete"]), ([], 1))

    def test_two_complete_seeds_mean_and_partial_ignored(self):
        self.s.search("100", "r1", H7, 5, lambda t: True, seed=1)
        self.s.search("100", "r1", H7, 5, lambda t: 101 in t, seed=2)
        self.s.search("100", "r1", H7, 5, lambda t: False, seed=3, skip=2)
        found, _ = self.read()
        y = found[0].y
        teams = list(itertools.combinations(H7, 5))
        self.assertEqual([v for v, t in zip(y, teams) if 101 in t][0], 1.0)
        self.assertEqual({v for v, t in zip(y, teams) if 101 not in t}, {0.5})

    def test_newest_search_per_stage_and_missing_run_oldest(self):
        self.s.run("r1", 20260101)
        self.s.run("r2", 20260201)
        self.s.search("100", "r1", H7, 5, lambda t: True)
        self.s.search("100", "r2", H7, 5, lambda t: False)
        self.s.search("100", "r0", H7, 5, lambda t: True)  # no runs row
        self.s.search("200", "r0", H7, 5, lambda t: True)
        self.s.search("200", "r1", H7, 5, lambda t: False)
        found, counts = self.read()
        by = {s.stage: s for s in found}
        self.assertEqual((by[100].run_id, by[200].run_id), ("r2", "r1"))
        self.assertEqual((counts["searches"], counts["stages"], counts["multi"]), (5, 2, 2))

    def test_dated_run_next_to_run_without_a_row(self):
        self.s.run("r1", 5)
        self.s.search("100", "r1", H7, 5, lambda t: True)
        self.s.search("100", "r9", H7, 5, lambda t: False)  # no runs row: oldest, no TypeError
        found, _ = self.read()
        self.assertEqual(found[0].run_id, "r1")

    def test_malformed_team_key_is_unusable_not_an_error(self):
        self.s.search("100", "r1", H7, 5, lambda t: True)
        self.s.db.execute("INSERT INTO battles VALUES ('bad','x-y-z',1,1,NULL,NULL,NULL)")
        self.s.db.execute("INSERT INTO sightings VALUES ('bad','r2',1,1,'optimizer','team','200',2)")
        found, counts = self.read()
        self.assertEqual((len(found), counts["bad"], counts["incomplete"]), (1, 1, 1))

    def test_ignored_rows(self):
        self.s.search("100", "r1", H7, 5, lambda t: True)
        self.s.add("100", "r1", (101, 102, 103, 104, 108), error="boom")
        self.s.add("100", "r1", (101, 102, 103, 104, 109), result=None)
        self.s.add("100", "r1", (101, 102, 103, 104, 110), site="screen")
        self.s.add("100", "r1", (101, 102, 103, 104, 111), source="transfer")
        found, counts = self.read()
        self.assertEqual((counts["searches"], found[0].heroes), (1, tuple(H7)))

    def test_text_stage_kept_and_block(self):
        self.s.search("dura", "r1", H7, 5, lambda t: True, line="dura")
        found, _ = self.read()
        self.assertEqual(found[0].stage, "dura")
        self.assertEqual(synergy.block_of("dura", "dura"), ("dura", "dura"))
        self.assertEqual(synergy.block_of(2, 123), ("2", 12))
        self.assertEqual(synergy.stage_key("0012"), 12)


class TestJackknife(unittest.TestCase):
    def test_fewer_than_two_blocks_gives_no_interval(self):
        got = synergy.jackknife([("a", [1.0]), ("a", [3.0])])
        self.assertEqual(got, [(2.0, None, 2)])
        self.assertIsNone(synergy._cell(*got[0])["lo"])
        self.assertFalse(synergy.excludes_zero(synergy._cell(*got[0])))

    def test_interval(self):
        got = synergy.jackknife([("a", [1.0]), ("b", [3.0]), ("c", [2.0])])
        value, se, n = got[0]
        self.assertAlmostEqual(value, 2.0)
        self.assertAlmostEqual(se, 0.5773502691896257)  # sqrt(1/3) for the mean of 1, 2, 3
        self.assertEqual(n, 3)


def fake(stage, line, winners, heroes=tuple(H8), k=5):
    """A Search over a full design where exactly the teams in `winners` (tuples of ids) win."""
    ws = set(winners)
    y = [1.0 if c in ws else 0.0 for c in itertools.combinations(heroes, k)]
    return synergy.Search(stage, line, "r", None, tuple(heroes), k, y)


class TestBacktest(unittest.TestCase):
    T = list(itertools.combinations(H8, 5))

    def test_one_line_only_has_no_backtest(self):
        g = [fake(1, "a", [self.T[3]]), fake(2, "a", [self.T[4]])]
        self.assertIsNone(synergy.backtest(g))
        self.assertIn("one line only", synergy.backtest_line(None))

    def test_line_without_target_is_skipped(self):
        g = [fake(1, "a", [self.T[3]]), fake(2, "b", [self.T[3]]), fake(3, "c", [])]
        bt = synergy.backtest(g, top=3)
        self.assertEqual(bt["lines"], {"a": 1, "b": 1})
        self.assertEqual(bt["targets"], 2)

    def test_tie_at_the_cut_goes_to_the_lower_tuple(self):
        # train line b: only the last team wins; every other team ties at 0 wins, so top 2 = last team, T[0]
        last = self.T[-1]
        hit = synergy.backtest([fake(1, "a", [self.T[0]]), fake(2, "b", [last])], top=2)
        miss = synergy.backtest([fake(1, "a", [self.T[1]]), fake(2, "b", [last])], top=2)
        self.assertEqual(hit["hits"]["won"], 1)  # line a's winner is T[0]: in; line b's winner (last) is out
        self.assertEqual(miss["hits"]["won"], 0)  # line a's winner is T[1]: cut by the tie rule

    def test_planted_team_wins_everywhere(self):
        planted = (101, 102, 104, 105, 107)
        decoy = {"a": (101, 102, 103), "b": (104, 105, 106), "c": (106, 107, 108)}
        g = []
        for i, ln in enumerate("abc" * 3):
            ds = [c for c in self.T if set(decoy[ln]) <= set(c)]
            g.append(fake(i, ln, ds + [planted]))
        bt = synergy.backtest(g, top=3)
        self.assertEqual(bt["targets"], 9)
        self.assertEqual(bt["hits"]["won"], 9)
        self.assertLess(bt["hits"]["uplift"], 9)
        w, n = synergy.won_most(g)
        self.assertEqual((w[planted], n), (9, 9))
        w, n = synergy.won_most(g, {"a"})
        self.assertEqual((w[planted], n), (3, 3))

    def test_top_must_fit(self):
        for bad in ("0", "-3"):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(synergy.main(["measure", "--top", bad]), 2)


class TestMeasure(Base):
    def make(self, count=24):
        """`count` informative stages on 8 heroes; the pair (101, 102) wins together, 101 alone does a bit."""
        for i in range(count):
            self.s.search(str(100 + i), "r1", H8, 5, lambda t, i=i: (101 in t and 102 in t) or (103 in t and 104 in t and i % 2),
                          line=2 + i // 12)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = synergy.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_measure_prints_lines_and_json(self):
        self.make()
        self.s.commit()
        js = Path(self.dir) / "out" / "t.json"
        code, out, _ = self.run_cli("measure", "--history-dir", str(self.dir), "--json", str(js))
        self.assertEqual(code, 0)
        self.assertIn("complete searches: 24 over 24 stages", out)
        self.assertIn("pool of 8: 24 stages, 24 with a winning team, 24 informative", out)
        self.assertIn("hero uplift:", out)
        self.assertIn("pair synergy:", out)
        self.assertNotIn("101", "\n".join(l for l in out.splitlines() if not l.startswith("wrote ")))  # no hero id without --verbose
        self.assertTrue(js.is_file())

    def test_verbose_shows_ids(self):
        self.make()
        self.s.commit()
        _, out, _ = self.run_cli("measure", "--history-dir", str(self.dir), "--verbose")
        self.assertIn("101,102", out)

    def test_top_larger_than_team_count_exits_2(self):
        self.make()
        self.s.commit()
        code, _, err = self.run_cli("measure", "--history-dir", str(self.dir), "--top", "999")
        self.assertEqual(code, 2)
        self.assertIn("--top 999", err)

    def test_backtest_line_printed(self):
        self.make()
        self.s.commit()
        _, out, _ = self.run_cli("measure", "--history-dir", str(self.dir), "--top", "5")
        self.assertIn("back-test, top 5 from the other lines: uplift", out)
        self.assertIn(" of 24\n", out)

    def test_top_too_big_prints_nothing(self):
        self.make()
        self.s.commit()
        code, out, err = self.run_cli("measure", "--history-dir", str(self.dir), "--top", "999")
        self.assertEqual((code, out), (2, ""))

    def test_malformed_team_key_exits_0_and_is_counted(self):
        self.make()
        self.s.db.execute("INSERT INTO battles VALUES ('bad','x-y-z',1,1,NULL,NULL,NULL)")
        self.s.db.execute("INSERT INTO sightings VALUES ('bad','rz',1,1,'optimizer','team','900',2)")
        self.s.commit()
        code, out, _ = self.run_cli("measure", "--history-dir", str(self.dir))
        self.assertEqual(code, 0)
        self.assertIn("unusable team_key: 1", out)

    def test_same_stage_in_two_stores(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        s2 = Store(other.name)
        self.s.run("ra", 1)
        s2.run("rb", 2)
        self.s.search("100", "ra", H7, 5, lambda t: True)
        s2.search("100", "rb", H7, 5, lambda t: False)
        self.s.commit()
        s2.commit()
        code, out, _ = self.run_cli("measure", "--history-dir", str(self.dir), "--history-dir", other.name)
        self.assertEqual(code, 0)
        self.assertIn("complete searches: 2 over 1 stages", out)
        self.assertIn("stages searched more than once: 1", out)

    def test_small_pool_gets_one_count_line(self):
        self.make(count=5)
        self.s.commit()
        _, out, _ = self.run_cli("measure", "--history-dir", str(self.dir))
        self.assertIn("other pools: 1 with fewer than 20 informative stages (5 stages)", out)
        self.assertNotIn("pool of 8", out)

    def test_no_store_exits_2(self):
        code, _, err = self.run_cli("measure", "--history-dir", str(self.dir / "nope"))
        self.assertEqual(code, 2)
        self.assertIn("nope", err)

    def test_empty_store(self):
        self.s.commit()
        code, out, _ = self.run_cli("measure", "--history-dir", str(self.dir))
        self.assertEqual(code, 0)
        self.assertIn("complete searches: 0 over 0 stages", out)

    def test_json_inside_repo_refused(self):
        self.make()
        self.s.commit()
        from gamelab.paths import InsideRepoError, REPO_ROOT
        with self.assertRaises(InsideRepoError):
            synergy.measure([self.s.path], str(REPO_ROOT / "x.json"), out=lambda *_: None)

    def test_lines_and_agreement(self):
        self.make(count=24)
        self.s.commit()
        from tools.nearby import open_ro
        db = open_ro(self.s.path)
        found, _ = synergy.read_searches(db)
        db.close()
        t = synergy.pool_table(found)[tuple(H8)]
        self.assertEqual(sorted(t["lines"]), ["2", "3"])
        self.assertEqual(t["agree"]["of"], 28)
        self.assertGreater(t["agree"]["agree"], 20)
        pairs = list(itertools.combinations(range(8), 2))
        self.assertGreater(t["pairs"][pairs.index((0, 1))]["value"], 0)


SQUARE_ORDER = (1, 2, 4, 3, 5, 7, 9, 6, 8, 10, 12, 11, 13)  # front to back, the table of docs/sim/optimizer.md
HEROES5 = (11, 12, 13, 14, 15)


class TestSquares(Base):
    def screen(self, stage, run="r1", damage=None, free=SQUARE_ORDER[:11], extra=(), heroes=HEROES5, take=None, with_sub=False):
        """A screen over the subsets of `free` squares: hero i stands on the i-th square of the subset, front to back.
        `damage(subset)` defaults to 1000 per hero in the front row; `extra` units ride in every battle; `with_sub` puts a
        subordinate on the first free square the heroes do not hold, as the optimizer does."""
        front = (1, 2, 4)
        dm = damage or (lambda sub: 1000 * sum(q in front for q in sub))
        subsets = list(itertools.combinations(free, 5))[:take]
        for i, sub in enumerate(subsets):
            ordered = sorted(sub, key=SQUARE_ORDER.index)
            units = [["hero", h, q] for h, q in zip(heroes, ordered)] + [list(x) for x in extra]
            if with_sub:
                units.append(["sub", 90, next(q for q in free if q not in sub)])
            self.s.place(stage, run, units, dm(ordered) * 10000 + i)

    def stats(self, repeats=False):
        if self.s.db:
            self.s.commit()
            self.s.db = None
        from tools.nearby import open_ro
        db = open_ro(self.s.path)
        self.addCleanup(db.close)
        screens, _ = synergy.read_screens(db)
        if repeats:
            screens, self.dropped = synergy.drop_repeats(screens)
        return synergy.screen_stats(screens)

    def test_complete_screen_best_front_row_count(self):
        self.screen("100")
        st = self.stats()
        self.assertEqual((st["complete"], st["other"], st["tied"]), (1, 0, 0))
        self.assertEqual([st["front"][c] for c in range(4)], [0, 0, 0, 1])
        self.assertIn("complete square screens: 1; best front-row count 0 on 0, 1 on 0, 2 on 0, 3 on 1;", synergy.squares_line(st))

    def test_back_is_best(self):
        self.screen("100", damage=lambda sub: -1000 * sum(q in (1, 2, 4) for q in sub))
        front = self.stats()["front"]
        self.assertEqual([front[c] for c in range(4)], [1, 0, 0, 0])

    def test_sizes_792_and_462_are_complete_and_other_sizes_counted_not_used(self):
        self.screen("100", free=SQUARE_ORDER[:12])
        self.screen("101", take=100)
        st = self.stats()
        self.assertEqual((st["complete"], st["other"]), (1, 1))

    def test_a_pet_unit_does_not_change_the_shape(self):
        self.screen("100", extra=[("pet", 91, 12)])
        st = self.stats()
        self.assertEqual((st["complete"], st["other"]), (1, 0))
        self.assertEqual(st["front"][3], 1)

    def test_a_subordinate_screen_is_not_complete_even_with_792_hero_sets(self):
        self.screen("100", free=SQUARE_ORDER[:12], with_sub=True)  # the sub takes the 6th free square: 792 hero sets, 792 battles
        self.screen("101", free=SQUARE_ORDER[:12])
        st = self.stats()
        self.assertEqual((st["complete"], st["other"]), (1, 1))

    def test_a_twin_battle_makes_more_battles_than_square_sets(self):
        self.screen("100")
        self.s.place("100", "r1", [["hero", h, q] for h, q in zip(HEROES5, SQUARE_ORDER[:5])], 123)
        st = self.stats()
        self.assertEqual((st["complete"], st["other"]), (0, 1))

    def test_all_tied_screen_has_no_best(self):
        self.screen("100", damage=lambda sub: 0)
        self.s.db.execute("UPDATE battles SET damage = 7")
        st = self.stats()
        self.assertEqual((st["complete"], st["tied"], sum(st["front"].values())), (1, 1, 0))

    def test_a_hero_with_under_ten_screens_is_left_out(self):
        for i in range(9):
            self.screen(str(100 + i))
        st = self.stats()
        self.assertEqual((st["complete"], st["heroes_ok"], st["one_row"]), (9, 0, 0))
        self.assertTrue(synergy.squares_line(st).endswith("for 0 of 0 heroes"))

    def test_one_best_row_for_a_hero_on_ten_screens(self):
        for i in range(10):  # the first hero does best on row 2
            self.screen(str(100 + i), damage=lambda sub: 5 if sub[0] in (3, 5, 7, 9) else 0)
        st = self.stats()
        self.assertEqual(st["heroes_ok"], 5)
        self.assertGreaterEqual(st["one_row"], 1)
        self.assertEqual(st["heroes"][11]["best"], {2: 10})

    def test_a_run_that_sighted_the_same_battles_again_is_dropped(self):
        self.screen("100", run="r1")
        self.s.db.execute("INSERT INTO sightings SELECT battle_key, 'r2', pid, seq + 100000, source, site, stage, line "
                          "FROM sightings")
        self.assertEqual(self.stats()["complete"], 2)
        st = self.stats(repeats=True)
        self.assertEqual((st["complete"], self.dropped), (1, 1))

    def test_a_run_with_other_battles_is_its_own_screen(self):
        self.screen("100", run="r1")
        self.screen("100", run="r2")
        st = self.stats(repeats=True)
        self.assertEqual((st["complete"], self.dropped), (2, 0))

    def test_merging_stores_does_not_depend_on_their_order(self):
        def cell(damage, keys):
            return {"sets": {frozenset((1, 2)): ((1, 2), damage), frozenset((3, 4)): ((4, 3), 5)}, "keys": set(keys), "sub": False}
        k = ("100", "r1", "1-2", 1, (11, 12))
        a, b = {k: cell(7, "ab")}, {k: cell(9, "bc")}
        ab = synergy.merge_screens(synergy.merge_screens({}, a), b)
        ba = synergy.merge_screens(synergy.merge_screens({}, b), a)
        self.assertEqual(ab, ba)
        self.assertEqual(ab[k]["sets"][frozenset((1, 2))], ((1, 2), 9))
        self.assertEqual(ab[k]["keys"], set("abc"))

    def test_chance_split_is_deterministic_and_follows_the_group_sizes(self):
        shapes = {(252, 630, 360, 45): 3}
        one = synergy.chance_split(shapes, trials=300)
        self.assertEqual(one, synergy.chance_split(shapes, trials=300))
        self.assertAlmostEqual(sum(one), 3)
        self.assertGreater(one[3], one[1])  # the smallest group has the widest spread of means, so it wins most often
        self.assertEqual(synergy.chance_split({(0, 0, 0, 7): 2}, trials=5), [0.0, 0.0, 0.0, 2.0])

    def test_positions_are_counted_beside_heroes(self):
        for i in range(10):
            self.screen(str(100 + i))
        st = self.stats()
        self.assertEqual(sorted(st["positions"]), [0, 1, 2, 3, 4])
        self.assertEqual(st["positions_ok"], 5)
        self.assertEqual(len(st["chance"]), 4)

    def test_a_battle_with_an_error_or_no_damage_is_not_read(self):
        self.screen("100")
        self.s.db.execute("UPDATE battles SET error = 'x' WHERE battle_key = 'b1'")
        self.s.db.execute("UPDATE battles SET damage = NULL WHERE battle_key = 'b2'")
        self.assertEqual(self.stats()["other"], 1)

    def test_no_screens_exits_0_with_zero_counts(self):
        self.s.commit()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = synergy.main(["squares", "--history-dir", str(self.dir)])
        self.assertEqual(code, 0)
        self.assertIn("complete square screens: 0; best front-row count 0 on 0, 1 on 0, 2 on 0, 3 on 0; "
                      "one best row on 70% of screens for 0 of 0 heroes", out.getvalue())

    def test_cli_json_stays_outside_the_repo_and_has_counts(self):
        self.screen("100")
        self.s.commit()
        js = self.dir / "out" / "sq.json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(synergy.main(["squares", "--history-dir", str(self.dir), "--json", str(js)]), 0)
        doc = json.loads(js.read_text())
        self.assertEqual(doc["complete"], 1)
        from gamelab.paths import InsideRepoError, REPO_ROOT
        with self.assertRaises(InsideRepoError):
            synergy.squares([self.s.path], str(REPO_ROOT / "x.json"), out=lambda *_: None)


if __name__ == "__main__":
    unittest.main()
