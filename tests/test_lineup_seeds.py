"""OPT-26: record formations as placement candidates (tools/lineup_seeds.py): synthetic cases, then the real store."""
import copy
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.paths import REPO_ROOT, InsideRepoError
from tests.test_records import CELLS13, FREE13, hero_units, put_lineup, put_record
from tests.inline_pool import Submit
from tools import history, lineup
from tools import lineup_seeds as ls
from tools import records

TPL = {"hero_slots": [8, 10, 4, 5, 12, 1], "subs": {}, "pet_start": None}
OWNED = set(range(1, 30))
ALL = list(range(1, 14))  # every square: no reserved pet squares


def form(bt_id, units, teams=1, source="record", grp=9):
    return (bt_id, source, grp, teams, units)


def cands(forms, tpl=TPL, owned=OWNED, pool=(), free=FREE13, pets_of=None):
    return ls.candidates(forms, tpl, free, CELLS13, owned, pool, pets_of)


class PoolOrder(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(ls.pool_order([3, 1, 2], [1, 2, 3]), (1, 2, 3))
        self.assertEqual(ls.pool_order([3, 1, 2], [7, 8]), (1, 2, 3))
        self.assertEqual(ls.pool_order([9, 3, 1, 2], [3, 1]), (3, 1, 2, 9))
        self.assertEqual(ls.pool_order([1, 2, 3], [3, 1, 2]), (3, 1, 2))


class Candidates(unittest.TestCase):
    def test_none(self):
        self.assertEqual(cands([]), ([], {}))

    def test_same_units_collapse(self):
        c, cases = cands([form("a", hero_units(1, 2, 3, 4, 5)), form("b", hero_units(1, 2, 3, 4, 5), source="list")])
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0].sources, 2)
        self.assertEqual(cases, {"ok": 2})

    def test_other_order_same_squares(self):
        a = hero_units(1, 2, 3, 4, 5)
        b = [a[1], a[0], a[2], a[3], a[4]]
        c, _ = cands([form("a", a), form("b", b)])
        self.assertEqual(len(c), 2)
        self.assertEqual(len({x.team for x in c}), 1)

    def test_other_squares_same_heroes(self):
        a = hero_units(1, 2, 3, 4, 5)
        b = [["hero", u[1], s, None] for u, s in zip(a, (1, 2, 3, 6, 9))]
        c, _ = cands([form("a", a), form("b", b)])
        self.assertEqual(len(c), 2)
        self.assertEqual(len({x.team for x in c}), 1)

    def test_multi_team(self):
        _, cases = cands([form("a", hero_units(1, 2, 3, 4, 5), teams=2), form("b", hero_units(1, 2, 3, 4, 5), teams=0)])
        self.assertEqual(cases, {"multi_team": 2})

    def test_fit_failures_counted(self):
        forms = [form("u", hero_units(1, 2, 3, 4, 99)),
                 form("t", hero_units(1, 2, 3, 4, 5) + [["hero", 6, 1, None], ["hero", 7, 2, None]]),
                 form("b", [["other", 0, 1, None]]),
                 form("s", [["hero", 1, 99, None]])]
        c, cases = cands(forms, owned=set(range(1, 8)))
        self.assertEqual(c, [])
        self.assertEqual(cases, {"unowned": 1, "too_many": 1, "bad_units": 1, "bad_squares": 1})

    def test_owned_outside_pool(self):
        c, _ = cands([form("a", hero_units(9, 2, 7, 4, 5))], pool=[5, 4, 2])
        self.assertEqual(c[0].team, (5, 4, 2, 7, 9))
        self.assertEqual(c[0].order, (9, 2, 7, 4, 5))

    def test_config_subordinate_slots(self):
        tpl = {"hero_slots": [8, 10, 4, 5, 12], "subs": {2: [{"slotID": 13, "unitKey": {"subordinate": {"tid": 99}}}]}, "pet_start": None}
        units = hero_units(1, 2, 3, 4, 5) + [["sub", 99, 6, 2]]
        c, _ = cands([form("a", units)], tpl=tpl)
        self.assertEqual(len(c[0].slots), 6)  # n + 1
        self.assertEqual(c[0].slots[5], 6)
        self.assertEqual(c[0].pets, ())

    def test_pet_and_pet_subordinate(self):
        units = hero_units(1, 2, 3, 4, 5) + [["pet", 50, 6, None], ["sub", 51, 9, None]]
        c, _ = cands([form("a", units)], free=ALL, pets_of=lambda team: (60, 61))
        self.assertEqual(len(c[0].slots), 7)  # n + 2
        self.assertEqual(c[0].slots[5:], (6, 9))
        self.assertEqual(c[0].pets, (60, 61))

    def test_pet_only(self):
        units = hero_units(1, 2, 3, 4, 5) + [["pet", 50, 6, None], ["sub", 51, 9, None]]
        c, _ = cands([form("a", units)], free=ALL, pets_of=lambda team: (60,))
        self.assertEqual(len(c[0].slots), 6)  # n + 1: the formation's pet subordinate is dropped
        self.assertEqual(c[0].slots[5], 6)
        self.assertEqual(c[0].pets, (60,))

    def test_team_without_pet(self):
        c, _ = cands([form("a", hero_units(1, 2, 3, 4, 5))], free=ALL, pets_of=lambda team: ())
        self.assertEqual(len(c[0].slots), 5)
        self.assertEqual(c[0].pets, ())

    def test_no_pet_units_fills_lowest_free(self):
        c, _ = cands([form("a", hero_units(1, 2, 3, 4, 5))], free=ALL, pets_of=lambda team: (60, 61))
        self.assertEqual(c[0].slots, (8, 10, 4, 5, 12, 1, 2))

    def test_pet_units_for_team_without_pets_dropped(self):
        units = hero_units(1, 2, 3, 4, 5) + [["pet", 50, 6, None], ["sub", 51, 9, None]]
        c, cases = cands([form("a", units)], free=ALL, pets_of=lambda team: ())
        self.assertEqual(cases, {"ok": 1})
        self.assertEqual((c[0].slots, c[0].pets), ((8, 10, 4, 5, 12), ()))

    def test_pet_tid_matched_by_role(self):
        units = hero_units(1, 2, 3, 4, 5) + [["pet", 999, 6, None]]
        c, _ = cands([form("a", units)], free=ALL, pets_of=lambda team: (60,))
        self.assertEqual((c[0].slots[5], c[0].pets), (6, (60,)))

    def test_pets_of_none_gives_n_slots(self):
        units = hero_units(1, 2, 3, 4, 5) + [["pet", 50, 6, None]]
        c, _ = cands([form("a", units)], free=ALL, pets_of=None)
        self.assertEqual((len(c[0].slots), c[0].pets), (5, ()))

    def test_order_independent_pure_and_counts(self):
        a, b = hero_units(1, 2, 3, 4, 5), hero_units(2, 3, 4, 5, 6)
        forms = [form("a", a), form("b", b), form("c", a), form("d", b, teams=2), form("e", [["other", 0, 1, None]])]
        before = copy.deepcopy(forms)
        r = cands(forms)
        self.assertEqual(forms, before)
        self.assertEqual(r, cands(list(reversed(forms))))
        c, cases = r
        self.assertEqual(sum(cases.values()), len(forms))
        self.assertEqual(sum(x.sources for x in c), cases.get("ok", 0))


class FormHeroes(unittest.TestCase):
    def test_cases(self):
        forms = [form("a", hero_units(5, 2, 3, 4, 40)), form("b", hero_units(2, 3, 4, 5, 6)),
                 form("c", hero_units(21, 22, 23, 24, 25), teams=2),
                 form("d", [["sub", 3, 1, 2], ["pet", 4, 2, None], ["hero", 3, 1, None]])]
        self.assertEqual(ls.form_heroes(forms, set(range(1, 30))), [2, 3, 4, 5, 6])
        self.assertEqual(ls.form_heroes([], OWNED), [])


class LoadFormations(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = Path(self._t.name)

    def test_no_db_creates_nothing(self):
        d = self.root / "history"
        self.assertEqual(ls.load_formations([9], d), [])
        self.assertEqual(ls.load_formations(None, d), [])
        self.assertFalse(d.exists())
        d.mkdir()
        self.assertEqual(ls.load_formations([9], d), [])
        self.assertEqual(list(d.iterdir()), [])

    def test_groups_and_records_win(self):
        d = self.root / "history"
        with records.open_store(d) as st:
            put_lineup(st.db, "a", 9, hero_units(1, 2, 3, 4, 5))
            put_record(st.db, "a", 9, hero_units(1, 2, 3, 4, 5))
            put_lineup(st.db, "b", 3, hero_units(1, 2, 3, 4, 5))
            st.db.commit()
        got = ls.load_formations([9], d)
        self.assertEqual([(f[0], f[1], f[2]) for f in got], [("a", "record", 9)])
        self.assertEqual(ls.load_formations([], d), [])
        self.assertEqual(ls.load_formations(iter([]), d), [])
        self.assertEqual([f[0] for f in ls.load_formations([3, 9], d)], ["b", "a"])
        self.assertEqual([f[0] for f in ls.load_formations(None, d)], ["b", "a"])

    def test_read_only_store_missing_a_table_is_not_touched(self):
        d = self.root / "history"
        d.mkdir()
        db = d / "battles.db"
        con = sqlite3.connect(db)  # a store without the records tables
        con.execute("CREATE TABLE lineups (bt_id TEXT, grp INT, teams INT, units TEXT)")
        con.commit()
        con.close()
        os.utime(db, (1_000_000, 1_000_000))
        before = (db.read_bytes(), db.stat().st_mtime_ns)
        self.assertEqual(ls.load_formations([9], d), [])
        self.assertEqual(ls.load_formations(None, d), [])
        self.assertEqual((db.read_bytes(), db.stat().st_mtime_ns), before)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["battles.db"])  # no journal or wal left behind

    def test_inside_repo(self):
        with self.assertRaises(InsideRepoError):
            ls.load_formations([9], REPO_ROOT / "tmp-seeds")


class FormsDigest(unittest.TestCase):
    base = [form("a", hero_units(1, 2, 3, 4, 5)), form("b", hero_units(2, 3, 4, 5, 6))]

    def test_cases(self):
        d = ls.forms_digest(self.base)
        self.assertRegex(d, r"^[0-9a-f]{16}$")
        self.assertEqual(d, ls.forms_digest(list(reversed(self.base))))
        self.assertEqual(d, ls.forms_digest([form("x", self.base[0][4], source="list"), form("y", self.base[1][4])]))
        self.assertEqual(d, ls.forms_digest(self.base + [form("c", hero_units(1, 2, 3, 4, 5))]))
        moved = hero_units(1, 2, 3, 4, 5)
        moved[0][2] = 1
        self.assertNotEqual(d, ls.forms_digest([form("a", moved), self.base[1]]))
        self.assertNotEqual(d, ls.forms_digest([form("a", hero_units(1, 2, 3, 4, 9)), self.base[1]]))
        self.assertNotEqual(d, ls.forms_digest([form("a", self.base[0][4], teams=2), self.base[1]]))
        self.assertNotEqual(d, ls.forms_digest(self.base + [form("c", hero_units(7, 8, 9, 10, 11))]))
        self.assertRegex(ls.forms_digest([]), r"^[0-9a-f]{16}$")


class Digests(unittest.TestCase):
    def test_code_digest_follows_seed_files(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "tools").mkdir()
            for rel in (*ls.SEED_FILES, "tools/lineup.py"):
                (root / rel).write_bytes(b"x")
            d = ls.code_digest(root)
            self.assertRegex(d, r"^[0-9a-f]{16}$")
            (root / "tools/lineup.py").write_bytes(b"changed")
            self.assertEqual(d, ls.code_digest(root))
            for rel in ls.SEED_FILES:
                (root / rel).write_bytes(b"y")
                self.assertNotEqual(ls.code_digest(root), d)
                (root / rel).write_bytes(b"x")
                self.assertEqual(ls.code_digest(root), d)

    def test_key_part(self):
        self.assertIsNone(ls.key_part([], 3))
        k = ls.key_part([form("a", hero_units(1, 2, 3, 4, 5))], 3)
        self.assertEqual(set(k), {"from", "max", "forms", "code"})
        self.assertEqual((k["from"], k["max"]), ("records", 3))


class FakeLua:
    """`add_config_subs` asks `look(h)` for the config subordinate: hero 2 has tid 5002."""
    def eval(self, src):
        return lambda h: "5002" if h == 2 else ""


def prep_tpl(pet_start):
    unit = {"slotID": 8, "unitKey": {"player": {"uid": 1, "hid": 1}}}
    return {"self": {"slotUnits": [unit]}, "uid": 1, "pet_start": pet_start, "hero_slots": [8, 10, 4, 5, 12], "subs": {}}


class Prepare(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = Path(self._t.name) / "history"
        with records.open_store(self.d) as st:
            put_record(st.db, "a", 9, hero_units(1, 2, 3, 4, 5) + [["pet", 50, 6, None]])
            put_record(st.db, "b", 9, hero_units(1, 3, 4, 5, 6))
            put_record(st.db, "c", 3, hero_units(1, 3, 4, 5, 6))
            st.db.commit()
        self.rows = {1: (9, 77, "l", "n")}

    def run_prepare(self, tpl):
        calls = []

        def team_pets(lua, team, rule, subs=()):
            calls.append((tuple(team), rule, tuple(subs)))
            return (60,)
        with mock.patch.object(lineup, "team_pets", team_pets):
            out = ls.prepare(FakeLua(), self.rows, tpl, {1: ALL}, {1: CELLS13}, OWNED, [], 3, self.d)
        return out, calls

    def test_pets_and_subordinates(self):
        tpl = prep_tpl((6, 7))
        (c, cases, key), calls = self.run_prepare(tpl)
        self.assertEqual(cases, {1: {"ok": 2}})
        self.assertEqual(sorted(len(x.slots) for x in c[1]), [6, 7])  # 5 heroes + 1 pet; with hero 2's subordinate 7
        self.assertEqual(sorted(tpl["subs"]), [2])
        self.assertEqual(tpl["subs"][2][0]["unitKey"]["subordinate"]["tid"], 5002)
        self.assertTrue(all(c_[1] == 77 for c_ in calls))
        self.assertIn(((1, 2, 3, 4, 5), 77, (5002,)), calls)
        self.assertEqual(key["from"], "records")

    def test_no_pet_start_no_pets_and_repeat(self):
        tpl = prep_tpl(None)
        first, calls = self.run_prepare(tpl)
        self.assertEqual(calls, [])
        self.assertEqual([c.pets for c in first[0][1]], [(), ()])
        second, _ = self.run_prepare(tpl)  # the same tpl again: nothing added twice
        self.assertEqual(first, second)
        self.assertEqual(sorted(tpl["subs"]), [2])
        self.assertEqual(first[2], ls.key_part(ls.load_formations([9], self.d), 3))

    def test_no_forms_no_key(self):
        self.rows = {1: (4, 77, "l", "n")}
        (c, cases, key), _ = self.run_prepare(prep_tpl(None))
        self.assertEqual((c, cases), ({1: []}, {1: {}}))
        self.assertIsNone(key)


# ---- step 5: score and merge ----
from gamelab.sim import search_key
from gamelab.sim.search_key import Score
from tests.test_lineup_history import Base
from tools import run_cost

RESERVED = [q for q in ALL if q not in (7, 13)]  # the template's pet start squares are not free for n slots
FREE = {1: RESERVED, 2: RESERVED}
FREE_ALL = {1: ALL, 2: ALL}
SEEDS = (3, 4, 5)
ROWS = {1: (1, 2, "l", "n")}
ROWS2 = {1: (1, 2, "l", "n"), 2: (5, 6, "l", "n")}
A, B, C = (1, 2, 3, 4, 5), (1, 2, 3, 4, 6), (1, 2, 3, 4, 7)
INFO_KEYS = {"formations", "cases", "candidates", "duplicates", "played", "won", "won_all", "searched", "search_better",
             "new", "replaced", "kept", "lost", "ranking_rows", "battles", "orders"}


class SquareHost:
    """A win iff the first hero stands on a square >= 10 (and, with `only`, the seed is `only`); damage grows with that
    square. With `ms` (first hero's square -> the battle's milliseconds) the output has one round with that time
    (OPT-65); without it no round, so every battle takes 0 ms."""
    def __init__(self, only=None, ms=None):
        self.only = only
        self.ms = ms

    def lua_shape(self, d):
        return {"seed": d.seed}

    def run(self, lua, msg, ults=None):
        units = [u for u in msg["input"]["rounds"][0]["self"]["slotUnits"] if "player" in u["unitKey"]]
        sq = units[0]["slotID"]
        seed = msg["data"]["seed"]
        win = sq >= 10 and (self.only is None or seed == self.only)
        out = {"result": 1 if win else 2, "damage": 10 * sq + seed, "battleSecs": 1}
        if self.ms:
            out["rounds"] = [{"battleMs": self.ms(sq)}]
        return out

    def new_runtime(self):
        return mock.Mock()

    def load(self, lua):
        pass


class Ex(Submit):
    def __init__(self):
        self.calls = []

    def map(self, fn, tasks, chunksize=None):
        tasks = list(tasks)
        self.calls.append((fn, tasks))
        return [fn(t) for t in tasks]


def cand(team, slots, order=None, sources=1, pets=()):
    return ls.Candidate(tuple(team), tuple(order or team), tuple(slots), tuple(pets), sources)


WIN = (12, 10, 4, 5, 8)    # first hero on 12: wins every seed
LOSE = (8, 10, 4, 5, 12)   # first hero on 8: loses every seed
BEST = (12, 10, 4, 5, 8)   # first hero on the highest free square: no neighbour scores higher


class Scoring(Base):
    def setUp(self):
        super().setUp()
        self.host.run = SquareHost().run
        self.ex = Ex()
        self.prog = run_cost.Progress(interval=0, stream=io.StringIO())

    def score(self, cs, stages=None, seed_max=0, budget=10, place_when="always", cases=None, rows=ROWS, seeds=SEEDS,
              search=lineup.search_rounds, free=FREE):
        args = dict(cands=cs, cases=cases if cases is not None else {s: {"ok": len(v)} for s, v in cs.items()})
        before = copy.deepcopy(args)
        out = ls.score(self.ex, lineup._play_slots, search, self.prog, args["cands"], args["cases"],
                       list(cs) if stages is None else stages, rows, free, seeds, seed_max, budget, place_when)
        self.assertEqual(args, before)
        return out

    def merge(self, scored, info, placed=(), ranked=None, rows=ROWS, seeds=SEEDS, free=None):
        args = dict(scored=scored, placed=list(placed), ranked=ranked if ranked is not None else {s: [] for s in rows},
                    info=info)
        before = copy.deepcopy(args)
        out = ls.merge(self.ex, lineup._play_slots, self.prog, scored, args["placed"], args["ranked"], rows,
                       lineup._W["team"], seeds, info, free=free)
        self.assertEqual(args, before)
        return out

    def both(self, cs, placed=(), ranked=None, **kw):
        mfree = kw.pop("mfree", None)
        scored, info = self.score(cs, **kw)
        return self.merge(scored, info, placed, ranked, rows=kw.get("rows", ROWS), seeds=kw.get("seeds", SEEDS),
                          free=mfree)

    def fns(self):
        return [f for f, _ in self.ex.calls]

    def check_unique(self, placed, ranked):
        self.assertEqual(len({(p[0], p[1]) for p in placed}), len(placed))
        self.assertEqual(len({(p[0], p[2]) for p in placed}), len(placed))
        for s, t, o, sc, n, sl, b in placed:
            self.assertIn(t, dict(ranked[s]))
            self.assertEqual(sorted(o), sorted(t))

    def test_no_candidates_no_pool_call(self):
        placed, ranked = [(1, A, A, Score(1, 0, 5), 2, LOSE, 6)], {1: [(A, Score(1, 0, 5))]}
        for cs in ({}, {1: []}):
            scored, info = self.score(cs, seed_max=2)
            self.assertEqual(scored, {})
            p2, r2, info2 = self.merge(scored, info, placed, ranked)
            self.assertEqual((p2, r2), (placed, ranked))
            self.assertEqual(ls.stages_to_play(cs, ranked, "always", 3), [])
        self.assertEqual(self.ex.calls, [])
        self.assertEqual(self.prog.cost()["sites"], {})

    def test_info_exists_only_with_formations(self):
        _, info = self.score({}, cases={1: {}})
        self.assertEqual(info, {})
        _, info = self.score({}, cases={1: {"multi_team": 2}})
        self.assertEqual(set(info), {1})
        self.assertEqual(set(info[1]), INFO_KEYS)
        self.assertEqual((info[1]["formations"], info[1]["played"], info[1]["candidates"]), (2, False, 0))

    def test_stages_to_play_always_and_needed(self):
        cs = {1: [cand(A, WIN)], 2: [cand(B, WIN)], 3: []}
        ranked = {1: [(A, Score(3, 270000, 9))], 2: [(B, Score(2, 1, 9)), (C, Score(0, 0, 1))], 3: []}
        self.assertEqual(ls.stages_to_play(cs, ranked, "always", 3), [1, 2])
        self.assertEqual(ls.stages_to_play(cs, ranked, "needed", 3), [2])  # stage 1 is won, whatever its time
        self.assertEqual(ls.stages_to_play(cs, {}, "needed", 3), [1, 2])
        with self.assertRaises(AttributeError):  # a ranking still of (wins, damage) tuples is not read as a Score
            ls.stages_to_play(cs, {1: [(A, (3, 9))]}, "needed", 3)

    def test_needed_skips_a_won_stage(self):
        cs = {1: [cand(A, WIN)], 2: [cand(B, WIN)]}
        ranked = {1: [(A, Score(3, 0, 9))], 2: [(B, Score(2, 0, 9))]}
        stages = ls.stages_to_play(cs, ranked, "needed", 3)
        scored, info = self.score(cs, stages=stages, rows=ROWS2, place_when="needed")
        self.assertEqual(set(scored), {2})
        self.assertEqual({t[0] for t in self.ex.calls[0][1]}, {2})
        self.assertEqual((info[1]["played"], info[2]["played"], info[1]["battles"]), (False, True, 0))

    def test_record_tasks_and_score(self):
        cs = [cand(A, WIN), cand(A, LOSE, order=(2, 1, 3, 4, 5))]
        scored, _ = self.score({1: cs})
        (fn, tasks), = self.ex.calls
        self.assertIs(fn, lineup._play_slots)
        self.assertEqual(tasks, [(1, 1, 2, c.order, c.slots, seed, "record") for c in cs for seed in SEEDS])
        self.assertEqual([e[2] for e in scored[1]],
                         [Score(3, 0, sum(120 + s for s in SEEDS)), Score(0, 0, sum(80 + s for s in SEEDS))])
        self.assertEqual([e[1:2] + e[3:] for e in scored[1]], [(WIN, 1, 3), (LOSE, 1, 3)])

    def test_needed_search_skipped_when_a_candidate_wins_every_seed(self):
        cs = {1: [cand(A, LOSE), cand(B, WIN)], 2: [cand(A, LOSE)]}
        _, info = self.score(cs, seed_max=2, budget=4, place_when="needed", rows=ROWS2)
        self.assertEqual((info[1]["searched"], info[2]["searched"]), (0, 1))
        _, info = self.score(cs, seed_max=2, budget=4, place_when="always", rows=ROWS2)
        self.assertEqual((info[1]["searched"], info[2]["searched"]), (2, 1))

    def test_seed_max_zero_and_above_the_candidate_count(self):
        cs = {1: [cand(A, LOSE), cand(B, LOSE)]}
        _, info = self.score(cs, seed_max=0)
        self.assertEqual((info[1]["searched"], self.fns()), (0, [lineup._play_slots]))
        self.ex.calls.clear()
        self.score(cs, seed_max=5, budget=1)
        _, info = self.score(cs, seed_max=5, budget=1)
        self.assertEqual(info[1]["searched"], 2)

    def test_best_per_stage_ties_to_the_earlier(self):
        seen = []

        def stub(ex, starts, prog, site=None):
            seen.append((starts, site))
            return [(st[4], {st[4]: st[8]}) for st in starts]
        cs = [cand(A, (11, 10, 4, 5, 8)), cand(B, (12, 10, 4, 5, 8)), cand(C, (8, 10, 4, 5, 12))]
        self.score({1: cs}, seed_max=1, search=stub)
        self.assertEqual([st[3] for st in seen[0][0]], [B])
        tie = [cand(A, WIN), cand(B, WIN), cand(C, WIN)]
        self.score({1: tie}, seed_max=2, search=stub)
        self.assertEqual([st[3] for st in seen[1][0]], [A, B])
        self.assertEqual(seen[1][1], "record-search")
        own = Score(3, 0, sum(120 + s for s in SEEDS))
        self.assertEqual(seen[1][0][0], (1, 1, 2, A, WIN, FREE[1], SEEDS, 10, own))
        self.assertEqual(len(seen), 2)  # one call per score, none for seed_max 0

    def test_budget_one_plays_nothing_in_the_search(self):
        scored, info = self.score({1: [cand(A, LOSE)]}, seed_max=1, budget=1)
        self.assertEqual(self.fns(), [lineup._play_slots])
        self.assertEqual((info[1]["searched"], info[1]["search_better"]), (1, 0))
        self.assertEqual(scored[1][0][1:2] + scored[1][0][3:], (LOSE, 1, 3))

    def test_better_search_result_taken(self):
        scored, info = self.score({1: [cand(A, LOSE)]}, seed_max=1, budget=None)
        c, slots, sc, n, b = scored[1][0]
        self.assertNotEqual(slots, LOSE)
        self.assertEqual(sc.wins, 3)
        self.assertEqual((info[1]["search_better"], info[1]["won"], info[1]["won_all"]), (1, 1, 1))
        self.assertGreater(n, 1)
        self.assertEqual(b, n * 3)
        self.assertEqual(info[1]["battles"], b)

    def test_equal_search_result_not_taken(self):
        own = Score(3, 0, sum(120 + s for s in SEEDS))

        def equal(ex, starts, prog, site=None):
            return [((1, 2, 3, 4, 5), {st[4]: st[8], (1, 2, 3, 4, 5): st[8]}) for st in starts]

        def better(ex, starts, prog, site=None):
            high = Score(own.wins, own.ms, own.damage + 1)
            return [((1, 2, 3, 4, 5), {st[4]: st[8], (1, 2, 3, 4, 5): high}) for st in starts]
        scored, info = self.score({1: [cand(A, WIN)]}, seed_max=1, search=equal)
        self.assertEqual((scored[1][0][1], scored[1][0][3], info[1]["search_better"]), (WIN, 2, 0))
        scored, info = self.score({1: [cand(A, WIN)]}, seed_max=1, search=better)
        self.assertEqual((scored[1][0][1], scored[1][0][2], info[1]["search_better"]), ((1, 2, 3, 4, 5), Score(3, 0, own.damage + 1), 1))
        scored, info = self.score({1: [cand(A, BEST)]}, seed_max=1, budget=100)  # nothing improves: really played
        self.assertEqual((scored[1][0][1], info[1]["search_better"]), (BEST, 0))

    def test_candidate_with_pet_squares_is_searched_over_all_squares(self):
        slots = (13, 10, 4, 5, 8, 1)
        scored, info = self.score({1: [cand(A, slots, pets=(9001,))]}, seed_max=1, budget=100, free=FREE_ALL)
        tasks = [t for f, ts in self.ex.calls if f is lineup._play_search for t in ts]
        self.assertTrue(tasks)
        self.assertTrue(all(len(t[4]) == 6 and t[6] == "record-search" for t in tasks))
        self.assertTrue({7, 13} <= {t[4][5] for t in tasks})  # the pet square moves over squares no hero held
        self.assertIn(1, {t[4][0] for t in tasks})  # a hero moves onto the pet's square
        self.assertEqual(scored[1][0][1], slots)

    def test_replaced_kept_on_a_tie_kept_when_lower(self):
        tie = Score(3, 0, sum(120 + s for s in SEEDS))
        for existing, expect in ((Score(0, 0, 10), "replaced"), (tie, "kept"), (Score(3, 0, 10 ** 6), "kept")):
            with self.subTest(existing=existing):
                row = (1, A, A, existing, 4, LOSE, 12)
                p2, r2, info = self.both({1: [cand(A, WIN, order=(5, 4, 3, 2, 1))]}, placed=[row],
                                         ranked={1: [(A, existing)]})
                self.assertEqual(len(p2), 1)
                self.assertEqual({k: info[1][k] for k in ("new", "replaced", "kept", "lost")},
                                 {"new": 0, "replaced": 0, "kept": 0, "lost": 0, expect: 1})
                s, t, o, sc, n, sl, b = p2[0]
                self.assertEqual((n, b), (5, 15))  # placements and battles are added either way
                if expect == "replaced":
                    self.assertEqual((o, sc, sl), ((5, 4, 3, 2, 1), tie, WIN))
                    self.assertEqual(info[1]["orders"], [(5, 4, 3, 2, 1)])
                else:
                    self.assertEqual((o, sc, sl), (A, existing, LOSE))
                    self.assertEqual(info[1]["orders"], [])
                self.assertEqual(r2, {1: [(A, existing)]})
                self.check_unique(p2, r2)

    def test_new_with_one_win(self):
        self.host.run = SquareHost(only=4).run
        p2, r2, info = self.both({1: [cand(A, WIN)]})
        self.assertEqual([p[:2] for p in p2], [(1, A)])
        self.assertEqual(p2[0][3].wins, 1)
        self.assertEqual((info[1]["new"], info[1]["lost"], info[1]["won"], info[1]["won_all"]), (1, 0, 1, 0))
        self.assertEqual(info[1]["orders"], [A])
        self.assertEqual([t for t, _ in r2[1]], [A])
        self.assertEqual(info[1]["ranking_rows"], 1)
        self.check_unique(p2, r2)

    def test_lost_with_no_win_has_no_row_and_no_ranking_battle(self):
        p2, r2, info = self.both({1: [cand(A, LOSE)]})
        self.assertEqual((p2, r2), ([], {1: []}))
        self.assertEqual((info[1]["lost"], info[1]["new"], info[1]["ranking_rows"], info[1]["battles"]), (1, 0, 0, 3))
        self.assertEqual(list(self.prog.cost()["sites"]), ["record"])

    def test_ranked_appended_team_plays_no_record_team_battle(self):
        p2, r2, info = self.both({1: [cand(A, WIN)]}, ranked={1: [(A, Score())]})
        self.assertEqual([p[:2] for p in p2], [(1, A)])
        self.assertEqual(r2, {1: [(A, Score())]})
        self.assertEqual(self.fns(), [lineup._play_slots])
        self.assertEqual((info[1]["new"], info[1]["ranking_rows"], info[1]["battles"]), (1, 0, 3))

    def test_unranked_appended_team_joins_the_ranking_sorted_existing_first_on_ties(self):
        tpl = lineup._W["team"]
        tie = Score(0, 0, sum(80 + s for s in SEEDS))  # what B scores on the template's squares: a loss
        old = [(C, Score(3, 0, 1)), ((1, 2, 3, 4, 8), tie), ((1, 2, 3, 4, 9), Score())]
        old_row = (1, C, C, Score(3, 0, 1), 2, LOSE, 6)
        p2, r2, info = self.both({1: [cand(B, WIN)]}, placed=[old_row], ranked={1: old})
        self.assertEqual([p[:2] for p in p2], [(1, C), (1, B)])  # appended after the old rows
        (fn, tasks) = self.ex.calls[-1]
        self.assertEqual(tasks, [(1, 1, 2, B, lineup.default_slots(tpl, B), s, "record-team") for s in SEEDS])
        self.assertEqual([t for t, _ in r2[1]], [C, (1, 2, 3, 4, 8), B, (1, 2, 3, 4, 9)])
        self.assertEqual(dict(r2[1])[B], tie)
        self.assertEqual((info[1]["ranking_rows"], info[1]["battles"]), (1, 6))
        self.check_unique(p2, r2)

    def test_ranking_row_on_default_squares_when_they_fit_the_stage(self):
        tpl = lineup._W["team"]
        p2, r2, info = self.both({1: [cand(B, WIN)]}, mfree={1: ALL})
        self.assertEqual(self.ex.calls[-1][1], [(1, 1, 2, B, lineup.default_slots(tpl, B), s, "record-team")
                                                for s in SEEDS])
        self.assertNotIn("ranking_own", info[1])
        self.assertNotIn("own_teams", info[1])
        self.assertNotIn("record squares", ls.summary_lines(info, 3, 0)[0])

    def test_ranking_row_on_the_record_squares_when_default_squares_are_off_the_stage(self):
        tpl = lineup._W["team"]
        default = lineup.default_slots(tpl, B)
        own = (11, 10, 4, 5, 9)  # wins; not the template's squares
        off = [q for q in default if q not in own][0]
        free = {1: [q for q in ALL if q != off]}  # the stage lacks one of the template's squares
        order = (6, 1, 2, 3, 4)  # the record's own unit order differs from the pool-ordered team B
        p2, r2, info = self.both({1: [cand(B, own, order=order)]}, mfree=free)
        self.assertEqual(self.ex.calls[-1][1], [(1, 1, 2, order, own, s, "record-team") for s in SEEDS])
        self.assertEqual((info[1]["ranking_own"], info[1]["own_teams"]), (1, [B]))
        self.assertEqual((info[1]["ranking_rows"], info[1]["battles"]), (1, 6))
        self.assertEqual([t for t, _ in r2[1]], [B])
        self.assertIn("1 ranking rows, 1 on the record squares;", ls.summary_lines(info, 3, 0)[0])
        self.check_unique(p2, r2)

    def test_two_candidates_of_one_team_give_one_row(self):
        cs = [cand(A, (11, 10, 4, 5, 8)), cand(A, BEST, order=(2, 1, 3, 4, 5)), cand(A, BEST, order=(3, 1, 2, 4, 5))]
        p2, r2, info = self.both({1: cs})
        self.assertEqual(len(p2), 1)
        self.assertEqual((p2[0][2], p2[0][5]), ((2, 1, 3, 4, 5), BEST))  # the best, the first of equals
        self.assertEqual((p2[0][4], p2[0][6]), (3, 9))
        self.assertEqual((info[1]["new"], info[1]["candidates"], info[1]["won"]), (1, 3, 3))
        self.check_unique(p2, r2)

    def test_two_stages_do_not_mix(self):
        cs = {1: [cand(A, WIN)], 2: [cand(B, LOSE)]}
        p2, r2, info = self.both(cs, rows=ROWS2)
        self.assertEqual([p[:2] for p in p2], [(1, A)])
        self.assertEqual([t for t, _ in r2[1]], [A])
        self.assertEqual(r2[2], [])
        self.assertEqual((info[1]["won"], info[2]["won"], info[1]["new"], info[2]["lost"]), (1, 0, 1, 1))
        self.assertEqual({t[0] for t in self.ex.calls[-1][1]}, {1})
        self.check_unique(p2, r2)

    def test_host_error_is_a_loss(self):
        def boom(lua, msg, ults=None):
            raise RuntimeError("x")
        self.host.run = boom
        scored, info = self.score({1: [cand(A, WIN)]})
        self.assertEqual(scored[1][0][2], Score())
        _, r2, info2 = self.merge(scored, info)
        self.assertEqual((r2, info2[1]["won"], info2[1]["lost"]), ({1: []}, 0, 1))

    # --- OPT-65: the time in the candidates' scores ---

    def test_score_sums_the_time_of_the_won_seeds_only(self):
        self.host.run = SquareHost(only=4, ms=lambda sq: 700 * sq).run
        scored, _ = self.score({1: [cand(A, WIN), cand(B, LOSE)]})
        self.assertEqual([e[2] for e in scored[1]], [Score(1, 8400, sum(120 + s for s in SEEDS)),
                                                     Score(0, 0, sum(80 + s for s in SEEDS))])

    def test_the_faster_candidate_starts_the_search_and_is_the_teams_row(self):
        seen = []

        def stub(ex, starts, prog, site=None):
            seen.append(starts)
            return [(st[4], {st[4]: st[8]}) for st in starts]
        slow, fast = (13, 10, 4, 5, 8), (11, 10, 4, 5, 8)
        self.host.run = SquareHost(ms=lambda sq: 1000 * sq).run  # square 11 is faster than 13, with less damage
        cs = [cand(A, slow), cand(B, fast), cand(A, fast, order=(2, 1, 3, 4, 5))]
        scored, info = self.score({1: cs}, seed_max=1, search=stub)
        self.assertEqual([st[3] for st in seen[0]], [B])  # equal wins: the faster first, although it has less damage
        p2, _, _ = self.merge(scored, info)
        self.assertEqual([(p[1], p[2], p[5]) for p in p2], [(A, (2, 1, 3, 4, 5), fast), (B, B, fast)])
        self.assertEqual(p2[0][3], Score(3, 3 * 11000, sum(110 + s for s in SEEDS)))

    def test_merge_replaces_a_placed_row_only_by_a_greater_score(self):
        self.host.run = SquareHost(ms=lambda sq: 40000).run
        own = Score(3, 120000, sum(120 + s for s in SEEDS))  # what the candidate scores: 3 wins of 40 s
        cases = ((Score(3, 150000, 10 ** 9), "replaced"),   # equal wins, the row is slower: its damage does not keep it
                 (Score(3, 120000, own.damage - 1), "replaced"),  # equal wins and time: more damage
                 (own, "kept"),                              # an exact tie does not move
                 (Score(3, 90000, 1), "kept"),               # the row is faster
                 (Score(2, 1, 10 ** 9), "replaced"))         # fewer wins lose to any time
        for existing, expect in cases:
            with self.subTest(existing=existing):
                row = (1, A, A, existing, 4, LOSE, 12)
                p2, _, info = self.both({1: [cand(A, WIN, order=(5, 4, 3, 2, 1))]}, placed=[row],
                                        ranked={1: [(A, existing)]})
                self.assertEqual({k: info[1][k] for k in ("replaced", "kept")},
                                 {"replaced": 0, "kept": 0, expect: 1})
                self.assertEqual(p2[0][3], own if expect == "replaced" else existing)

    def test_scores_of_tools_lineup_and_of_this_module_are_one_class(self):
        # `python -m tools.lineup` holds tools/lineup.py twice (`__main__` and `tools.lineup`): a score class defined
        # there would exist twice and refuse to compare. Both take it from gamelab.sim.search_key.
        import importlib.util
        self.assertIs(ls.search_key, search_key)
        self.assertIs(lineup.Score, Score)
        spec = importlib.util.spec_from_file_location("lineup_as_main", lineup.__file__)
        twin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(twin)
        self.assertIsNot(twin._rank, lineup._rank)
        rows = [(1, A, 3, 1, 50, 40000)]
        (_, main_score), = twin._rank(rows)
        (_, tool_score), = lineup._rank(rows)
        self.host.run = SquareHost(ms=lambda sq: 30000).run
        scored, info = self.score({1: [cand(A, WIN)]}, seeds=(3,))
        own = scored[1][0][2]
        self.assertIs(type(main_score), type(own))
        self.assertEqual(main_score, tool_score)
        self.assertGreater(own, main_score)  # the faster one, made in this module, against one made in the `__main__` copy
        p2, _, info2 = self.merge(scored, info, placed=[(1, A, A, main_score, 1, LOSE, 1)],
                                  ranked={1: [(A, main_score)]}, seeds=(3,))
        self.assertEqual((p2[0][3], info2[1]["replaced"]), (own, 1))
        with self.assertRaises(TypeError):  # a placed row still holding a (wins, damage) tuple does not compare
            self.merge(scored, info, placed=[(1, A, A, (1, 50), 1, LOSE, 1)], ranked={1: [(A, main_score)]}, seeds=(3,))

    def test_sites_in_the_spool_and_the_cost_equals_the_info(self):
        self.open()
        cs = {1: [cand(B, LOSE)]}
        scored, info = self.score(cs, seed_max=1, budget=4)
        p2, r2, info2 = self.merge(scored, info)
        self.spool.close()
        self.assertEqual({b["site"] for b in self.battles()}, {"record", "record-search", "record-team"})
        self.assertEqual(lineup._W["site"], "team")
        cost = self.prog.cost()["sites"]
        self.assertEqual(set(cost), {"record", "record-search", "record-team"})
        total = sum(v["battles"] for v in cost.values())
        self.assertEqual(total, sum(i["battles"] for i in info2.values()))
        self.assertEqual(total, len(self.battles()))
        self.assertEqual(info2[1]["battles"], 3 + cost["record-search"]["battles"] + 3)
        self.check_unique(p2, r2)

    def test_won_stages(self):
        scored, _ = self.score({1: [cand(A, WIN)], 2: [cand(B, LOSE)]}, rows=ROWS2)
        self.assertEqual(ls.won_stages(scored, 3), {1})
        self.assertEqual(ls.won_stages(scored, 4), set())
        self.assertEqual(ls.won_stages({}, 3), set())

    def test_info_counts(self):
        cs = [cand(A, WIN, sources=3), cand(B, LOSE)]
        scored, info = self.score({1: cs}, cases={1: {"ok": 4, "multi_team": 1}})
        i = info[1]
        self.assertEqual((i["formations"], i["candidates"], i["duplicates"], i["played"]), (5, 2, 2, True))
        self.assertEqual((i["won"], i["won_all"], i["searched"], i["battles"]), (1, 1, 0, 6))
        _, _, info2 = self.merge(scored, info)
        self.assertEqual((info2[1]["new"], info2[1]["lost"], info2[1]["ranking_rows"], info2[1]["battles"]), (1, 1, 1, 9))
        self.assertEqual(set(info2[1]), INFO_KEYS)

    def test_summary_lines_counts_only(self):
        _, _, info = self.both({1: [cand(A, WIN)]}, cases={1: {"ok": 1}})
        lines = ls.summary_lines(info, 3, 1.2)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("records, stage 1: 1 formations (cases ok 1); 1 candidates; own squares: "
                                            "1 win at least 1 of 3 seeds, 1 win all; searched 0 (0 better); placed: "
                                            "1 new, 0 replaced, 0 kept, 0 lost; 1 ranking rows; 6 battles, 1s"))
        for hero_text in ("(1, 2", "[1, 2", "1, 2, 3"):
            self.assertNotIn(hero_text, lines[0])
        _, info = self.score({1: [cand(A, WIN)]}, stages=[], cases={1: {"ok": 1}})
        self.assertEqual(ls.summary_lines(info, 3, 0),
                         ["records, stage 1: 1 formations (cases ok 1); 1 candidates; not played, a team wins every seed"])
        _, info = self.score({}, cases={1: {"multi_team": 1}})
        self.assertIn("none played", ls.summary_lines(info, 3, 0)[0])


class RealData(unittest.TestCase):
    """The stored formations against the real account and templates: properties only, skipped without the pack, a
    store with formations, or captures with a login."""

    def test_candidates_of_every_single_field_group(self):
        import argparse
        import os
        from gamelab.sim import host
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        env = {"GAMELAB_WORK_DIR": str(hot)} if hot.is_dir() and not os.environ.get("GAMELAB_WORK_DIR") else {}
        self.addCleanup(host._files.cache_clear)  # the pool is cached per process, not per work folder
        self.addCleanup(host.pool.cache_clear)
        host._files.cache_clear()
        host.pool.cache_clear()
        with mock.patch.dict(os.environ, env):
            if not host.available():
                self.skipTest("no decoded pack")
            os.environ.pop("GAMELAB_HISTORY_DIR", None)  # tests/conftest.py points it at an empty folder
            if not records._store_exists():
                self.skipTest("no history store")
            forms = ls.load_formations(None, history.history_dir(cli=True))  # opens it as the CLI does
            if not forms:
                self.skipTest("no stored formations")
            from gamelab import accounts as registry
            known = registry.load()  # several accounts: the first registered one is played
            args = argparse.Namespace(captures=None, uid=None, acct=min(known) if known else None, account="newest",
                                      buff_date="auto", seeds=3, ults="backstage", history="off", stage=None)
            try:
                w = records._setup(args)
            except SystemExit as e:
                self.skipTest(f"no usable captures: {e}")
            total = made = ok = groups = with_pets = 0
            for grp in sorted({f[2] for f in forms}):
                rows = records.single_field(w.smap.get(grp))
                if not rows:
                    continue
                gf = [f for f in forms if f[2] == grp]
                try:
                    prep = w.stage(rows[0], gf)
                except SystemExit as e:
                    self.skipTest(f"stage {rows[0]} cannot be prepared: {e}")
                tpl, pets_of = prep["tpl"], prep["pets_of"]
                cs, cases = ls.candidates(gf, tpl, prep["free"], prep["cells"], w.owned, [], pets_of)
                groups += 1
                total += len(gf)
                made += len(cs)
                ok += cases.get("ok", 0)
                with_pets += sum(1 for c in cs if c.pets)
                self.assertEqual(sum(cases.values()), len(gf), grp)
                self.assertEqual(sum(c.sources for c in cs), cases.get("ok", 0), grp)
                for c in cs:
                    lineup.split_slots(tpl, c.order, c.slots, c.pets)
                    self.assertEqual(sorted(c.team), sorted(c.order))
                want = set()
                for f in gf:
                    if f[3] != 1:
                        continue
                    r = records.fit(f[4], tpl, prep["free"], prep["cells"], w.owned,
                                    records._pets(f[4], w.owned, pets_of))
                    if r["case"] == "ok":
                        want.add((r["team"], r["slots"]))
                self.assertEqual({(c.order, c.slots) for c in cs}, want, grp)
            if not groups:
                self.skipTest("no single-field group among the formations")
            print(f"record candidates: {made} from {total} formations in {groups} groups (ok {ok}); "
                  f"with pet squares {with_pets}")


# ---- OPT-26 step 3: options, check, key -------------------------------------------------------------------------
import argparse  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
import sys  # noqa: E402

from tools import stage_pngs as sp  # noqa: E402


def _ap():
    ap = argparse.ArgumentParser()
    lineup.add_run_options(ap)
    return ap


def _parse(argv=(), flip=False):
    ap = _ap()
    ns = ap.parse_args(list(argv))
    lineup.resolve_effort(ns)
    if flip:
        ns.flip = True
    return ap, ns


def _rejects(case, argv, flip=False):
    ap, ns = _parse(argv, flip)
    with case.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()):
        lineup.check_seed_options(ap, ns)
    case.assertEqual(cm.exception.code, 2)


def _accepts(case, argv, flip=False):
    ap, ns = _parse(argv, flip)
    lineup.check_seed_options(ap, ns)


def _resolved(argv, flip=False):
    ap, ns = _parse(argv, flip)
    lineup.check_seed_options(ap, ns)
    return ns


class SeedFromDefault(unittest.TestCase):
    """OPT-30 step 7: --seed-from auto (the default) resolves after resolve_effort."""

    def test_default_records(self):
        ns = _resolved([])
        self.assertEqual((ns.seed_from, ns.seed_from_default), ("records", True))
        for e in lineup.EFFORTS:
            ns = _resolved(["--effort", e])
            self.assertEqual((ns.seed_from, ns.seed_from_default), ("records", True), e)
        _resolved([]).seed_from  # a namespace without `flip` (stage_pngs)

    def test_default_none_without_error(self):
        for argv, flip in ((["--place", "0"], False), (["--place-search", "all"], False),
                           (["--place-search", "swap"], False), ([], True)):
            ns = _resolved(argv, flip)
            self.assertEqual((ns.seed_from, ns.seed_from_default), ("none", True), argv)

    def test_explicit(self):
        ns = _resolved(["--seed-from", "none"])
        self.assertEqual((ns.seed_from, ns.seed_from_default), ("none", False))
        ns = _resolved(["--seed-from", "records"])
        self.assertEqual((ns.seed_from, ns.seed_from_default), ("records", False))
        _rejects(self, ["--seed-from", "records", "--place", "0"])
        _rejects(self, ["--seed-from", "records"], flip=True)

    def test_fit(self):
        ap = _ap()
        ns = ap.parse_args(["--fit", "30"])
        lineup.check_fit(ap, ns)
        lineup.resolve_effort(ns)
        lineup.check_seed_options(ap, ns)
        self.assertEqual(ns.seed_from, "records")

    def test_stage_pngs_resolves_before_the_work_folder(self):
        seen = []

        def boom(*a, **k):
            raise AssertionError("work folder touched")
        with mock.patch.object(sp, "_context", lambda args: seen.append(args.seed_from) or (_ for _ in ()).throw(KeyError)):
            with self.assertRaises(KeyError):
                sp.main(["1"])
            with self.assertRaises(KeyError):
                sp.main(["1", "--place", "0"])
        self.assertEqual(seen, ["records", "none"])

    def test_fetched_groups(self):
        import sqlite3, tempfile
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(ls.fetched_groups({1}, 7, Path(t)), set())  # no store
            con = sqlite3.connect(Path(t) / "battles.db")
            con.execute("CREATE TABLE other (x)")
            con.commit()
            self.assertEqual(ls.fetched_groups({1}, 7, Path(t)), set())  # no table
            con.execute("CREATE TABLE record_fetches (grp, session, svr_ms, listed, queried)")
            con.execute("INSERT INTO record_fetches VALUES (1, 's', 5, 1, 1)")
            con.commit()
            self.assertEqual(ls.fetched_groups({1}, 7, Path(t)), set())  # a table without `live`: nothing counts
            con.execute("DROP TABLE record_fetches")
            con.execute("CREATE TABLE record_fetches (grp, session, svr_ms, listed, queried, live)")
            con.execute("INSERT INTO record_fetches VALUES (1, 's', 5, 1, 1, 1)")
            con.execute("INSERT INTO record_fetches VALUES (2, 's', 5, 1, 1, 0)")   # a --to run: not fetched
            con.execute("INSERT INTO record_fetches VALUES (3, 'u', 5, 1, 1, 1)")   # a session of another account
            con.execute("INSERT INTO record_fetches VALUES (4, 'v', 5, 1, 1, 1)")   # a session with no account row
            con.commit()
            self.assertEqual(ls.fetched_groups({1, 2}, 7, Path(t)), set())  # no account table: nothing counts
            con.execute("CREATE TABLE record_fetch_accounts (session TEXT PRIMARY KEY, uid INTEGER)")
            con.execute("INSERT INTO record_fetch_accounts VALUES ('s', 7)")
            con.execute("INSERT INTO record_fetch_accounts VALUES ('u', 8)")
            con.commit()
            con.close()
            self.assertEqual(ls.fetched_groups({1, 2, 3, 4}, 7, Path(t)), {1})
            self.assertEqual(ls.fetched_groups({1, 2, 3, 4}, 8, Path(t)), {3})
            self.assertEqual(ls.fetched_groups({1, 2, 3, 4}, 9, Path(t)), set())


class SeedOptionsCheck(unittest.TestCase):
    def test_rejected(self):
        _rejects(self, ["--seed-max", "-1"])
        _rejects(self, ["--seed-from", "records", "--place", "0"])
        _rejects(self, ["--seed-from", "records", "--place-search", "all"])
        _rejects(self, ["--seed-from", "records", "--place-search", "swap"])
        _rejects(self, ["--seed-from", "records"], flip=True)

    def test_accepted(self):
        _accepts(self, ["--seed-max", "0"])
        _accepts(self, ["--seed-max", "0", "--seed-from", "records"])
        _accepts(self, [], flip=True)  # none with --flip
        for e in lineup.EFFORTS:
            _accepts(self, ["--seed-from", "records", "--effort", e])
        _accepts(self, ["--seed-from", "records", "--pet-search", "off"])
        _accepts(self, ["--seed-from", "records"])  # a namespace without `flip` (stage_pngs)

    def test_with_fit(self):
        ap = _ap()
        ap.add_argument("--rerun", action="store_true")
        ns = ap.parse_args(["--seed-from", "records", "--fit", "30"])
        lineup.check_fit(ap, ns)
        lineup.resolve_effort(ns)
        lineup.check_seed_options(ap, ns)

    def test_both_mains_check_before_the_work_folder(self):
        def boom(*a, **k):
            raise AssertionError("touched the work folder before the check")
        bad = ["--seed-from", "records", "--place", "0"]
        with mock.patch.object(lineup.run_cost, "workers_why", boom), mock.patch.object(sp, "_context", boom), \
                mock.patch.object(sp.run_cost, "default_workers", boom), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                lineup.main(["cap", "--stage", "1", *bad])
            self.assertEqual(cm.exception.code, 2)
            with self.assertRaises(SystemExit) as cm:
                sp.main(["1", *bad])
            self.assertEqual(cm.exception.code, 2)


class SeedOptionsHistory(unittest.TestCase):
    def test_not_result_options(self):
        self.assertEqual(lineup.RUN_OPTIONS[-2:], (("--seed-from", "seed_from"), ("--seed-max", "seed_max")))
        self.assertNotIn("seed_from", lineup.RESULT_OPTIONS)
        self.assertNotIn("seed_max", lineup.RESULT_OPTIONS)

    def test_run_argv_round_trip(self):
        _, ns = _parse(["--seed-from", "records", "--seed-max", "5"])
        out = lineup.run_argv(ns)
        self.assertEqual(out[-4:], ["--seed-from", "records", "--seed-max", "5"])
        back = _ap().parse_args(out)
        self.assertEqual((back.seed_from, back.seed_max), ("records", 5))
        _, ns0 = _parse(["--seed-from", "none"])
        back = _ap().parse_args(lineup.run_argv(ns0))
        self.assertEqual((back.seed_from, back.seed_max), ("none", 3))
        _, nsd = _parse([])  # OPT-30 step 7: the default resolves to records and the round trip carries it
        lineup.resolve_seed_from(nsd)
        self.assertTrue(nsd.seed_from_default)
        back = _ap().parse_args(lineup.run_argv(nsd))
        self.assertEqual((back.seed_from, back.seed_max), ("records", 3))

    def test_history_meta_options(self):
        acc = {"uid": 1, "state": "s", "login_ms": 2}
        with mock.patch.object(sp, "code_digest", return_value="c"), mock.patch.object(lineup, "pack_hash", return_value="p"):
            _, none_ns = _parse([])
            m0 = lineup._history_meta(acc, "t", "d", "backstage", (1, 2), none_ns, [1])["options"]
            self.assertEqual(m0, {**{a: getattr(none_ns, a) for a in lineup.RESULT_OPTIONS}, "lower_formations": "on"})
            _, rec = _parse(["--seed-from", "records", "--seed-max", "2"])
            m1 = lineup._history_meta(acc, "t", "d", "backstage", (1, 2), rec, [1])["options"]
            self.assertEqual({k: v for k, v in m1.items() if k not in ("seed_from", "seed_max")},
                             {**{a: getattr(rec, a) for a in lineup.RESULT_OPTIONS}, "lower_formations": "on"})
            self.assertEqual((m1["seed_from"], m1["seed_max"]), ("records", 2))


class SeedKey(unittest.TestCase):
    OPTS = {"extra": 0, "seeds": 3}
    F = [form("a", hero_units(1, 2, 3, 4, 5), grp=9), form("b", hero_units(1, 2, 3, 4, 6), grp=9),
         form("c", hero_units(7, 8, 9, 10, 11), grp=4)]

    def k(self, seed):
        return sp.result_key(1, self.OPTS, (1, 2, "m"), "t", "d", "p", "c", True, {"uid": 1}, seed)

    def args(self, m=3, frm="records"):
        return argparse.Namespace(seed_from=frm, seed_max=m)

    def test_none_and_empty_keep_the_key(self):
        base = sp.result_key(1, self.OPTS, (1, 2, "m"), "t", "d", "p", "c", True, {"uid": 1})
        self.assertEqual(self.k(None), base)
        self.assertEqual(self.k({}), base)
        self.assertNotEqual(self.k({"from": "records"}), base)

    def test_each_part_changes_the_key(self):
        s = {"from": "records", "max": 3, "forms": "f", "code": "c"}
        for part, v in (("max", 4), ("forms", "g"), ("code", "d")):
            self.assertNotEqual(self.k(s), self.k({**s, part: v}), part)

    def test_seed_key(self):
        self.assertIsNone(sp.seed_key(self.args(frm="none"), 9, self.F))
        self.assertIsNone(sp.seed_key(self.args(), 77, self.F))  # no formation in the group: the `none` key
        k9 = sp.seed_key(self.args(), 9, self.F)
        self.assertEqual(k9["max"], 3)
        self.assertNotEqual(sp.seed_key(self.args(5), 9, self.F)["max"], k9["max"])
        dup = self.F + [form("z", hero_units(1, 2, 3, 4, 5), source="list", grp=9)]
        self.assertEqual(self.k(sp.seed_key(self.args(), 9, dup)), self.k(k9))
        new = self.F + [form("n", hero_units(1, 2, 3, 4, 7), grp=9)]
        self.assertNotEqual(self.k(sp.seed_key(self.args(), 9, new)), self.k(k9))
        other = self.F + [form("n", hero_units(1, 2, 3, 4, 7), grp=4)]  # another group's formation
        self.assertEqual(self.k(sp.seed_key(self.args(), 9, other)), self.k(k9))

    def context(self, **load):
        """`_context` of a run with record seeds, everything but the read of the formations faked; its printed lines."""
        args = argparse.Namespace(seed_from="records", seed_max=3, captures=[Path("c")], uid=None, account="newest",
                                  buff_date="x")
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(sp.lineup_seeds, "load_formations", **load))
            stack.enter_context(mock.patch("gamelab.sim.host.available", return_value=True))
            stack.enter_context(mock.patch("gamelab.sim.host.pool", return_value=[]))
            stack.enter_context(mock.patch("gamelab.server.codec.request_key", return_value=b""))
            stack.enter_context(mock.patch.object(lineup, "resolve_account_folders", return_value=["auto"]))
            stack.enter_context(mock.patch.object(sp.accounts, "read_account", return_value={
                    "data": mock.MagicMock(), "user": 0, "up": 0, "deployed": 0, "note": "",
                    "name": "a", "uid": 1}))
            stack.enter_context(mock.patch("gamelab.accounts.require_adopted"))
            stack.enter_context(mock.patch("gamelab.accounts.load", return_value={}))
            stack.enter_context(mock.patch.object(lineup, "play_account", return_value=(None, None)))
            stack.enter_context(mock.patch.object(lineup, "account_info"))
            stack.enter_context(mock.patch.object(lineup, "print_account"))
            stack.enter_context(mock.patch.object(lineup, "template_hash", return_value="t"))
            stack.enter_context(mock.patch.object(lineup, "captures_digest", return_value="d"))
            stack.enter_context(mock.patch.object(lineup, "pack_hash", return_value="p"))
            stack.enter_context(mock.patch.object(sp, "code_digest", return_value="c"))
            stack.enter_context(mock.patch.object(sp, "_opts", return_value={}))
            stack.enter_context(mock.patch("tools.phase_buff.template_buff"))
            stack.enter_context(mock.patch.object(sp, "stage_infos", side_effect=AssertionError("searched")))
            stack.enter_context(contextlib.redirect_stdout(out))
            self.assertIs(sp._context(args)["record_forms"], load["return_value"])
        return out.getvalue().splitlines()

    def test_store_error_exits_before_any_search(self):
        for exc in (InsideRepoError("inside"), RuntimeError("bad store")):
            with self.assertRaises(SystemExit) as cm:
                self.context(side_effect=exc)
            self.assertEqual(str(cm.exception), str(exc))

    def test_one_line_says_what_was_read(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": t}):
            lines = [x for x in self.context(return_value=self.F) if x.startswith("record formations")]
        self.assertEqual(lines, ["record formations: 2 groups, 3 formations, newest fetch none"])
