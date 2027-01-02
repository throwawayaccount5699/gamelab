"""OPT-82: under `--place-when needed` the placement of a stage ends at its first full win that holds on fresh seeds, and the winning
formations of lower stages come first. Made-up battles throughout; `first=False` is the search as it was, and as `--place-when always`
still plays it. `holds` says what the fresh battles of a full win give: True and False all won or all lost, None as the world has it."""
import argparse
import contextlib
import hashlib
import io
import itertools
import json
import random
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.sim import host, search_key
from gamelab.sim.rng import battle_seeds
from gamelab.sim.search_key import Score
from tests import test_lineup_main as world
from tests.inline_pool import Submit
from tests.test_lineup_history import UID
from tests.test_lineup_squares import CELLS
from tools import accounts, history, lineup, lineup_seeds, phase_buff, push, run_cost, stage_pngs, winprob

FREE = [1, 2, 4, 3, 5, 7]
SEEDS = [7, 8]
TEAMS = [(1, 2, 3), (4, 5, 6)]
TPL = {"subs": {}, "hero_slots": [3, 5, 7], "pet_start": None}


class Inline(Submit):
    """A pool of one worker in this process."""
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def map(self, fn, tasks, chunksize=1):
        return [fn(t) for t in tasks]


def table(number, chance):
    """A made-up battle: (stage, team, squares, seed) -> (result, damage, ms), the same whenever it is asked."""
    def battle(stage, team, slots, seed):
        rnd = random.Random(f"{number} {stage} {tuple(team)} {tuple(slots)} {seed}")
        return 1 if rnd.random() < chance else rnd.choice((2, None)), rnd.randint(0, 9), rnd.randint(1, 9)
    return battle


class Log(list):
    """The battles of the test seeds; `fresh` those of the confirmations."""
    def __init__(self):
        self.fresh = []


def played(battle, call, workers=1, delay=0.0, holds=True):
    """(what `call(pool)` returns, the `Log` of (site, stage, team, squares, seed) in the order played)."""
    log = Log()

    def play(site):
        def one(task):
            s, _, _, team, slots, seed, *more = task
            time.sleep(random.random() * delay)
            at = (more[0] if more else site, s, tuple(team), tuple(slots), seed)
            (log.fresh if at[0] == "confirm" else log).append(at)
            if at[0] == "confirm" and holds is not None:
                return (s, team, slots, seed, 1 if holds else 2, 5, 5)
            return (s, team, slots, seed, *battle(s, team, slots, seed))
        return one
    with mock.patch.multiple(lineup, _play_slots=play("screen"), _play_search=play("search")), (Inline() if workers == 1 else ThreadPoolExecutor(workers)) as ex:
        return call(ex), log


def known(battle, stage, team, slots):
    return lineup.search_key.total(battle(stage, team, slots, x) for x in SEEDS)


def squares(battle, first, stages=(1,), top=2, budget=12, **how):
    place = [(s, 9, 9, t, SEEDS) for s in stages for t in TEAMS]
    start = {(s, t): known(battle, s, t, TPL["hero_slots"]) for s in stages for t in TEAMS}
    return played(battle, lambda ex: lineup.search_squares(ex, place, dict.fromkeys(stages, FREE), TPL, start, SEEDS, top, budget,
                                                            first=first and lineup.Held(SEEDS)),
                  **how)


def full(placed, stage=1):
    return [p for p in placed if p[0] == stage and p[3].wins == len(SEEDS)]


def on(win, others=(2, 5, 9)):
    """The battle that only `win(team, slots)` wins."""
    return lambda stage, team, slots, seed: (1, 1, 1) if win(stage, tuple(team), tuple(slots)) else others


class Squares(unittest.TestCase):
    @property
    def order(self):
        return lineup.in_turns([(1, 9, 9, t, sl) for t in TEAMS for sl in lineup.screen_placements(FREE, 3)])

    def test_a_stage_won_in_the_screen_plays_no_local_search(self):
        won = (TEAMS[1], (2, 4, 5))
        placed, log = squares(on(lambda s, t, sl: (t, sl) == won), True)
        self.assertEqual({x[0] for x in log}, {"screen"})
        self.assertEqual([(p[1], p[5]) for p in full(placed)], [won])
        other, = (p for p in placed if p[1] == TEAMS[0])
        self.assertEqual((other[3], tuple(other[5])), (Score(0, 0, 10), (3, 5, 7)))  # it keeps the template's squares
        self.assertEqual(sum(p[4] for p in placed), [(x[3], x[4]) for x in self.order].index(won) + 1)  # what was played beyond is in no count

    def test_the_first_in_the_order_wins_and_not_the_fastest(self):
        battle = lambda stage, team, slots, seed: (1, 1, 1 + sum(slots))  # noqa: E731  every placement wins
        placed, _ = squares(battle, True)
        self.assertEqual([(p[1], p[5]) for p in full(placed) if p[4]], [(self.order[0][3], self.order[0][4])])

    def test_the_teams_take_turns_and_the_squares_come_by_lot(self):
        today = [(s, 9, 9, t, sl) for s in (1, 2) for t in TEAMS for sl in lineup.screen_placements(FREE, 3)]
        order = lineup.in_turns(today)
        self.assertEqual(sorted(order), sorted(today))
        self.assertEqual([x[0] for x in order], [1] * 40 + [2] * 40)
        self.assertEqual([x[3] for x in order[:40]], TEAMS * 20)
        self.assertNotEqual([x[4] for x in order[:40:2]], lineup.screen_placements(FREE, 3))
        self.assertEqual(order, lineup.in_turns(today))
        self.assertEqual(order[0][4], (1, 3, 5))  # the same on every machine and Python version

    def test_without_a_full_win_every_placement_of_before_is_played_and_the_result_is_the_same(self):
        seen = 0
        for n in range(60):
            battle = table(n, 0.12)
            (new, log), (old, before) = squares(battle, True), squares(battle, False)
            if full(new):
                continue
            seen += 1
            more = sum(x[0] == "screen" for x in log) - sum(x[0] == "screen" for x in before)  # the other seeds of a first win
            self.assertEqual([p[:6] for p in new], [p[:6] for p in old])
            self.assertEqual(sum(p[6] for p in new), sum(p[6] for p in old) + more)
            self.assertEqual({x[:4] for x in log}, {x[:4] for x in before})
        self.assertGreater(seen, 10)

    def test_whenever_the_old_search_finds_a_full_win_so_does_this_one(self):
        wins, searched = 0, 0
        for n in range(300):
            battle = table(n, random.Random(n).choice((0.03, 0.08, 0.15, 0.3)))
            (new, log), (old, _) = squares(battle, True), squares(battle, False)
            self.assertGreaterEqual(bool(full(new)), bool(full(old)), n)
            wins += bool(full(old))
            searched += bool(full(new)) and any(x[0] == "search" for x in log)
            for p in full(new):  # the row says what its battles were
                self.assertEqual(p[3], known(battle, 1, p[1], p[5]))
        self.assertGreater(wins, 80)
        self.assertGreater(searched, 25)

    def test_the_result_does_not_depend_on_the_workers_or_on_the_time_of_a_battle(self):
        for n in range(25):
            battle = table(n, random.Random(n).choice((0.05, 0.1, 0.3)))
            want = squares(battle, True, (1, 2))[0]
            for workers in (1, 4, 32):
                with self.subTest(table=n, workers=workers):
                    self.assertEqual(squares(battle, True, (1, 2), workers=workers, delay=0.001)[0], want)

    def test_one_stage_stops_and_the_other_goes_on(self):
        win = on(lambda s, t, sl: s == 1 and sl == (1, 4, 7))
        placed, log = squares(win, True, (1, 2))
        self.assertTrue(full(placed, 1))
        self.assertFalse(full(placed, 2))
        self.assertEqual({x[1] for x in log if x[0] == "search"}, {2})
        self.assertEqual([p[:6] for p in placed if p[0] == 2], [p[:6] for p in squares(win, False, (2,))[0]])


class Errors(unittest.TestCase):
    def test_an_error_cancels_the_battles_that_wait(self):
        given = []

        class Pool:
            _max_workers = 4

            def submit(self, fn, task):
                given.append(Future())
                if len(given) == 1:
                    given[0].set_exception(RuntimeError("a worker died"))
                return given[-1]
        order = [(1, 9, 9, t, sl) for t in TEAMS for sl in lineup.screen_placements(FREE, 3)]
        with self.assertRaisesRegex(RuntimeError, "a worker died"):
            lineup.first_wins(Pool(), order, SEEDS, run_cost.Progress(interval=0), lineup.Held(SEEDS))
        self.assertGreater(len(given), 1)
        self.assertTrue(all(f.cancelled() for f in given[1:]))


class Rounds(unittest.TestCase):
    """`search_rounds(first=True)`, which the pets and the record candidates use too."""
    def go(self, battle, starts, **how):
        return played(battle, lambda ex: lineup.search_rounds(ex, starts, run_cost.Progress(interval=0), first=lineup.Held(SEEDS)), **how)

    def starts(self, stages=(1, 1, 1, 2), budget=20, first=None):
        rnd = random.Random(3)
        return [(s, 9, 9, (i,), tuple(rnd.sample(FREE, 3)), FREE, SEEDS, budget, first) for i, s in enumerate(stages)]

    def test_the_winner_has_the_fewest_scored_placements_then_the_earlier_start(self):
        found = 0
        for n in range(150):
            battle, starts = table(n, 0.2), self.starts()
            alone = []  # (placements scored up to the first full win, start) of each start by itself
            for i, st in enumerate(starts[:3]):
                _, scores = lineup.local_search(st[4], FREE, lambda p: known(battle, 1, (i,), p), 20)
                at = next((k for k, sc in enumerate(scores.values(), 1) if sc.wins == 2), None)
                alone += [(at, i)] if at else []
            for workers, delay in ((1, 0), (4, 0.0005), (32, 0.0005)) if n < 30 else ((1, 0),):
                got, _ = self.go(battle, starts, workers=workers, delay=delay)
                wins = [(len(scores), i) for i, (best, scores) in enumerate(got[:3]) if scores and scores[best].wins == 2]
                self.assertEqual(wins, [min(alone)] if alone else [], (n, workers))
                if wins:
                    self.assertEqual([len(sc) for _, sc in got[:3]], [min(len(sc), wins[0][0] - (i > wins[0][1])) for i, (_, sc) in enumerate(got[:3])])
            found += bool(alone)
        self.assertGreater(found, 50)

    def test_a_win_cancels_what_was_not_begun(self):
        starts = self.starts((1, 1), 200)
        _, log = self.go(on(lambda s, t, sl: t == (0,) and sl == starts[0][4]), starts)
        self.assertLessEqual(len(log), 10)  # of 400: the other start goes on while the win is confirmed

    def test_a_later_start_has_no_score_when_the_first_placement_wins(self):
        starts = self.starts((1, 1))
        got, _ = self.go(on(lambda s, t, sl: True), starts)
        self.assertEqual([len(scores) for _, scores in got], [1, 0])

    def test_the_pet_stage_ends_at_its_first_full_win(self):
        tpl = {**TPL, "pet_start": (9, 7)}
        placed = [(1, t, t, Score(0, 0, 10), 5, (1, 2, 4), 5) for t in TEAMS]
        pets = {(1, t): (11,) for t in TEAMS}

        def go(win, first):
            return played(on(win), lambda ex: lineup.search_pets(ex, placed, tpl, pets, {1: [*FREE, 9]}, SEEDS, 2, 10, {1: (9, 9)},
                                                             first=first and lineup.Held(SEEDS)))
        (new, info), log = go(lambda s, t, sl: sl[3] == 5, True)
        row = full(new)
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0][5][3], 5)
        self.assertEqual(info[1, row[0][2]]["final"].wins, 2)
        self.assertLess(len(log), len(go(lambda s, t, sl: sl[3] == 5, False)[1]))
        never = lambda s, t, sl: False  # noqa: E731
        self.assertEqual(go(never, True)[0], go(never, False)[0])


class Luck(unittest.TestCase):
    """A full win ends a search only when it holds: 8 of at most 10 battles on seeds of its own."""
    @staticmethod
    def chances(number):
        """A made-up world where each placement has a true chance to win: (battle, chance(stage, team, squares))."""
        def chance(stage, team, slots):
            rnd = random.Random(f"{number} {stage} {tuple(team)} {tuple(slots)}")
            return rnd.choice((0, 0, 0.1, 0.3, 0.5, 0.7)) if rnd.random() < 0.95 or number % 3 == 0 else rnd.choice((0.9, 1))

        def battle(stage, team, slots, seed):
            rnd = random.Random(f"{number} {stage} {tuple(team)} {tuple(slots)} {seed}")
            return 1 if rnd.random() < chance(stage, team, slots) else 2, rnd.randint(0, 9), rnd.randint(1, 9)
        return battle, chance

    def test_the_seeds_are_none_that_another_battle_uses(self):
        for n in (1, 3, 15, 30):
            tests = [7, *battle_seeds(n - 1)]
            fresh = lineup.Held(tests).seeds
            self.assertEqual(len(set(fresh)), 10)
            self.assertFalse(set(fresh) & {*tests, *battle_seeds(14), *winprob.fresh_seeds(100, tests)})  # the climb's are of winprob
        self.assertEqual(lineup.Held([battle_seeds(16)[15]]).seeds, [battle_seeds(25)[i] for i in (14, *range(16, 25))])

    def test_it_stops_at_the_eighth_win_or_the_third_loss(self):
        for results, want in (("1" * 10, (8, 8)), ("000", (0, 3)), ("0101111111", (8, 10)), ("1111111000", (7, 10)), ("1101011", (5, 8)),
                              ("11111110101", (8, 9))):
            held, at, n = lineup.Held(SEEDS), ("k",), 0
            results = results.ljust(12, "0")
            while ks := held.next(at):
                self.assertEqual(held.next(at), [])  # they are being played
                for k in reversed(ks):
                    held.add(at, k, 1 if results[k] == "1" else None)
                n += len(ks)
            self.assertEqual((held.row(at), n), ({"confirm": {"wins": want[0], "seeds": want[1]}}, want[1]), results)
            self.assertEqual(held.sure(at), want[0] == 8)

    def test_a_lucky_first_win_does_not_end_the_search_and_a_held_one_does(self):
        order = Squares().order
        lucky, good = (order[3][3], order[3][4]), (order[20][3], order[20][4])
        held = lineup.Held(SEEDS)

        def battle(stage, team, slots, seed):
            at = tuple(team), tuple(slots)
            return 1 if at == good or at == lucky and seed in SEEDS else 2, 1, 1
        place = [(1, 9, 9, t, SEEDS) for t in TEAMS]
        start = {(1, t): Score(0, 0, 2) for t in TEAMS}
        placed, log = played(battle, lambda ex: lineup.search_squares(ex, place, {1: FREE}, TPL, start, SEEDS, 2, 12, first=held), holds=None)
        self.assertEqual({x[0] for x in log}, {"screen"})
        self.assertEqual(sum(p[4] for p in placed), 21)
        rows = {p[1]: p for p in placed}
        self.assertEqual((rows[good[0]][5], held.row((1, *good))), (good[1], {"confirm": {"wins": 8, "seeds": 8}}))
        self.assertEqual((rows[lucky[0]][5], held.row((1, *lucky))), (lucky[1], {"confirm": {"wins": 0, "seeds": 3}}))  # its row stays a full win
        self.assertEqual(rows[lucky[0]][3].wins, 2)
        self.assertEqual(len(log.fresh), 11)

    def test_when_none_holds_the_placements_and_the_result_are_those_of_the_full_search(self):
        lucky = 0
        for n in range(60):
            battle = table(n, random.Random(n).choice((0.1, 0.3, 0.6)))
            (new, log), (old, before) = squares(battle, True, holds=False), squares(battle, False)
            self.assertEqual([p[:6] for p in new], [p[:6] for p in old])
            self.assertLessEqual({x for x in before}, {x for x in log})
            lucky += bool(log.fresh)
            self.assertEqual(len(log.fresh), len(set(log.fresh)))  # no placement is confirmed twice
        self.assertGreater(lucky, 30)

    def test_the_result_and_what_it_says_do_not_depend_on_the_workers(self):
        def go(n, **how):
            held, battle = lineup.Held(SEEDS), self.chances(n)[0]
            place = [(s, 9, 9, t, SEEDS) for s in (1, 2) for t in TEAMS]
            start = {(s, t): known(battle, s, t, TPL["hero_slots"]) for s in (1, 2) for t in TEAMS}
            placed = played(battle, lambda ex: lineup.search_squares(ex, place, {1: FREE, 2: FREE}, TPL, start, SEEDS, 2, 12, first=held),
                            holds=None, **how)[0]
            return placed, [held.row((p[0], p[2], tuple(p[5]))) for p in placed], held.lucky
        for n in range(25):
            want = go(n)
            for workers in (1, 4, 32):
                with self.subTest(world=n, workers=workers):
                    self.assertEqual(go(n, workers=workers, delay=0.001), want)

    def test_no_stage_is_lost_and_the_winner_is_not_worse(self):
        wins, old_chance, new_chance = 0, [], []
        for n in range(300):
            battle, chance = self.chances(n)
            (new, _), (old, _) = squares(battle, True, holds=None), squares(battle, False)
            held = lineup.Held(SEEDS)
            if not full(old):
                continue
            wins += 1
            self.assertTrue(full(new), n)

            def sure(p):
                return sum(battle(1, p[1], p[5], x)[0] == 1 for x in held.seeds) >= 8  # the same answer as with the early stop
            best = lambda rows, key: max(rows, key=key)  # noqa: E731
            a, b = best(full(old), lambda p: p[3]), best(full(new), lambda p: (sure(p), p[3]))
            old_chance.append(chance(1, a[1], a[5]))
            new_chance.append(chance(1, b[1], b[5]))
        self.assertGreater(wins, 200)
        self.assertGreater(sum(new_chance), sum(old_chance))

    def test_two_starts_that_wait_for_one_confirmation(self):
        at = (1, 2, 4)
        starts = [(1, 9, 9, (0,), at, FREE, SEEDS, 20, None)] * 2
        for holds, workers in ((True, 1), (True, 4), (False, 1), (False, 4)):
            got, log = played(on(lambda s, t, sl: sl == at), lambda ex: lineup.search_rounds(
                ex, starts, run_cost.Progress(interval=0), first=lineup.Held(SEEDS)), workers=workers, delay=0.001, holds=holds)
            self.assertEqual([len(sc) for _, sc in got], [1, 0] if holds else [13, 13])
            self.assertEqual(len(log.fresh), 8 if holds else 3)

    def test_the_held_win_is_the_best_of_its_start_and_not_a_faster_lucky_one(self):
        lucky, good = (1, 2, 4), (2, 1, 4)
        held = lineup.Held(SEEDS)

        def battle(s, t, sl, seed):
            return 1 if sl == good or sl == lucky and seed in SEEDS else 2, 1, 1 if sl == lucky else 9
        (got,), _ = played(battle, lambda ex: lineup.search_rounds(ex, [(1, 9, 9, (0,), lucky, FREE, SEEDS, 20, None)],
                                                                 run_cost.Progress(interval=0), first=held), holds=None)
        self.assertEqual(got[0], good)

    def test_the_pets_go_on_after_a_lucky_win_and_keep_it_unless_one_holds(self):
        tpl, pets = {**TPL, "pet_start": (9, 7)}, {(1, t): (11,) for t in TEAMS}
        placed = [(1, TEAMS[0], TEAMS[0], Score(2, 20, 10), 5, (1, 2, 4), 5), (1, TEAMS[1], TEAMS[1], Score(0, 0, 10), 5, (1, 2, 4), 5)]
        for holds in (False, True):
            held = lineup.Held(SEEDS)
            for k in held.next((1, TEAMS[0], (1, 2, 4))):
                held.add((1, TEAMS[0], (1, 2, 4)), k, 2)
            self.assertEqual(lineup.pets_to_search(placed, "needed", 2, held), [1])
            (new, _), log = played(on(lambda s, t, sl: sl[3] == 5), lambda ex: lineup.search_pets(
                ex, placed, tpl, pets, {1: [*FREE, 9]}, SEEDS, 2, 10, {1: (9, 9)}, first=held), holds=holds)
            self.assertTrue(log.fresh)
            self.assertEqual([p[5][3] == 5 for p in new].count(True), int(holds))  # a second lucky win does not take its place
            self.assertEqual(held.row((1, TEAMS[0], (1, 2, 4, 9))), {"confirm": {"wins": 0, "seeds": 3}})

    def test_what_was_judged_ahead_of_the_winner_is_forgotten(self):
        order = Squares().order[:12]
        for workers in (1, 4, 32):
            held = lineup.Held(SEEDS)
            (_, won), _ = played(on(lambda s, t, sl: True), lambda ex: lineup.first_wins(ex, order, (), run_cost.Progress(interval=0), held),
                                 workers=workers, delay=0.001)
            self.assertEqual(won, {1: (1, order[0][3], order[0][4])})
            self.assertEqual(held.got, {won[1]: [True] * 8})


# ---- lower stages ----------------------------------------------------------------------------------------------------

LINE = 7  # the line of every stage of the made-up world of tests.test_lineup_main, where hero 6 on square 1 wins
UNITS = [["hero", 6, 1], ["hero", 1, 8], ["hero", 2, 10], ["hero", 3, 4], ["hero", 4, 5], ["pet", 9001, 7]]


def moved(*pairs, units=UNITS):
    """`units` with other squares or heroes: (place, hero or None, square or None)."""
    out = [list(u) for u in units]
    for i, tid, square in pairs:
        out[i][1:] = [tid or out[i][1], square or out[i][2]]
    return out


LOSES = moved((0, None, 2))


def fill(folder, *runs):
    """A store with one search run per (stage, line, [(units, seconds)] that won its three seeds, uid)."""
    with history.Store(folder) as st:
        for n, (stage, line, forms, uid) in enumerate(runs):
            st.db.execute("INSERT INTO runs (run_id, tool, uid, stages, seed_list, options, started_at) VALUES (?, 'lineup', ?, ?, '[1,2,3]', '{}', ?)",
                          (f"r{n}", uid, json.dumps({str(stage): line}), str(n)))
            for k, (units, secs) in enumerate(forms):
                for seed in (1, 2, 3):
                    key = f"{n}-{k}-{seed}"
                    st.db.execute("INSERT INTO battles (battle_key, uid, seed, units, artifact_id, result, battle_secs) VALUES (?, ?, ?, ?, 30, 1, ?)",
                                  (key, uid, seed, json.dumps(units), secs))
                    st.db.execute("INSERT INTO sightings (battle_key, run_id, pid, seq, source, site, stage) VALUES (?, ?, 1, ?, 'optimizer', 'search', ?)",
                                  (key, f"r{n}", 10 * k + seed, str(stage)))


class Lower(unittest.TestCase):
    """`lineup_seeds.lower_formations`: which formations, in which order."""
    def ask(self, *runs, rows=None, owned=range(1, 9), free=CELLS, season=lambda s: 1, path=None):
        tpl = lineup.template_team(world._Up().fields[0].self, True)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(lineup, "use_camp_pet", return_value=True):
            if runs:
                fill(Path(tmp), *runs)
            rows = rows or {50: (1, 2, LINE, "t")}
            out, left = lineup_seeds.lower_formations(world.FakeLua(), rows, tpl, dict.fromkeys(rows, list(free)), set(owned), range(1, 7), UID, 3,
                                                      season, path=path or tmp)
        return [(c.order, c.slots) for c in out.get(50, ())], left.get(50)

    @staticmethod
    def of(units):
        return tuple(u[1] for u in units if u[0] == "hero"), tuple(u[2] for u in units)

    def test_the_nearest_stage_first_then_the_fastest_and_each_once(self):
        a, b, c = UNITS, moved((1, None, 9)), moved((1, None, 11))
        got, left = self.ask((48, LINE, [(a, 5), (c, 1)], UID), (49, LINE, [(b, 9), (a, 20)], UID))
        self.assertEqual((got, left), ([self.of(b), self.of(a), self.of(c)], 0))

    def test_never_of_a_higher_stage_the_stage_itself_another_line_season_or_account(self):
        got = self.ask((51, LINE, [(UNITS, 1)], UID), (50, LINE, [(UNITS, 1)], UID), (49, LINE + 1, [(UNITS, 1)], UID),
                       (48, LINE, [(UNITS, 1)], UID + 1), (47, "battle", [(UNITS, 1)], UID), (7, LINE, [(UNITS, 1)], UID),
                       season=lambda s: s // 10 or None)
        self.assertEqual(got, ([], 0))

    def test_what_cannot_stand_there_is_left_out_and_counted(self):
        bad = {"unowned": moved((1, 99, None)), "square": moved((1, None, 14)), "pet": UNITS[:-1], "other pet": moved((5, 9002, None)),
               "two on one": moved((1, None, 1)), "subordinate": [*UNITS[:-1], ["sub", 5007, 6], UNITS[-1]]}
        got, left = self.ask((49, LINE, [*((u, 1) for u in bad.values()), (UNITS, 9)], UID))
        self.assertEqual((got, left), ([self.of(UNITS)], len(bad)))

    def test_a_subordinate_of_a_hero_is_a_unit_with_a_square_of_its_own(self):
        units = [*UNITS[:-1], ["sub", 5001, 6], UNITS[-1]]
        with mock.patch.dict(world.SUBS, {1: 5001}):
            self.assertEqual(self.ask((49, LINE, [(units, 1), (UNITS, 2)], UID)), ([self.of(units)], 1))
            self.assertEqual(Main().run_(setup=Main.lower((units, 1)))[2]["stages"]["50"]["placed"][0]["slots"], [u[2] for u in units])

    def test_at_most_so_many_of_so_many_stages_that_have_some(self):
        runs = [(s, LINE, [(moved((1, None, q)), q) for q in (9, 11)], UID) for s in (49, 47)]
        runs += [(48, LINE, [], UID), (46, LINE, [(moved((1, None, 12)), 1)], UID)]
        with mock.patch.object(lineup_seeds, "LOWER_STAGES", 2):
            self.assertEqual([sl[1] for _, sl in self.ask(*runs)[0]], [9, 11])
        with mock.patch.object(lineup_seeds, "LOWER", 1):
            self.assertEqual([sl[1] for _, sl in self.ask(*runs)[0]], [9])
        self.assertEqual([sl[1] for _, sl in self.ask(*runs)[0]], [9, 11, 12])
        self.assertEqual((lineup_seeds.LOWER, lineup_seeds.LOWER_STAGES), (300, 10))

    def test_no_store_or_one_that_only_spools_gives_none(self):
        self.assertEqual(self.ask(), ([], None))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.ask(path=Path(tmp) / "none"), ([], None))
            self.assertFalse((Path(tmp) / "none").exists())
            sqlite3.connect(Path(tmp) / "battles.db").close()
            self.assertEqual(self.ask(path=tmp), ([], None))
            fill(Path(tmp), (49, LINE, [(UNITS, 1)], UID))
            self.assertEqual(len(self.ask(path=tmp)[0]), 1)
            (Path(tmp) / "SPOOL_ONLY").touch()
            self.assertEqual(self.ask(path=tmp), ([], None))


class Main(unittest.TestCase):
    """`tools.lineup` from the command line to the saved file."""
    def run_(self, *argv, stages=(50,), setup=None, patches=(), env=None):
        args = lambda out: [x for a in world_argv(out) for x in (  # noqa: E731
            [a] if a != "1" else [str(stages[0]), *(y for s in stages[1:] for y in ("--stage", str(s)))])]
        world_argv = lambda out: ["caps", "--stage", "1", *BASE(out)[3:-4], "--json", str(out), "--workers", "2"]  # noqa: E731
        BASE = world.base_argv
        with mock.patch.object(world, "base_argv", args):
            return world.run(["--place-when", "needed", *argv], env=env, setup=setup, patches=patches)

    @staticmethod
    def lower(*forms):
        return lambda folder: fill(folder, (49, LINE, list(forms), UID))

    def test_a_win_of_a_lower_formation_ends_the_stage(self):
        rc, text, doc = self.run_(setup=self.lower((LOSES, 1), (UNITS, 5), (moved((1, None, 9)), 9)))
        st = doc["stages"]["50"]
        self.assertEqual(rc, 0)
        self.assertEqual(set(doc["inputs"]["cost"]["sites"]), {"team", "lower", "confirm", "artifact"})
        self.assertEqual({k: st["lower"][k] for k in ("formations", "left_out", "tried", "won")},
                         {"formations": 3, "left_out": 0, "tried": 2, "won": 1})
        self.assertIn("stage 50 placement: skipped, a formation of a lower stage wins every seed", text)
        self.assertIn("lower stages, stage 50: 2 of 3 formations played", text)
        self.assertIn("lower: 0, or ", text)  # the plan
        self.assertIn(" (those of the lower stage)", text)
        row, = st["placed"]
        self.assertEqual((row["order"], row["slots"], row["wins"]), ([6, 1, 2, 3, 4], [u[2] for u in UNITS], 3))
        self.assertEqual(stage_pngs.winners(st)[0]["slots"], row["slots"])
        self.assertEqual(stage_pngs.winners(st)[0]["wins"], 3)
        self.assertEqual(len(st["artifacts"]), 1)
        with tempfile.TemporaryDirectory() as tmp:  # what `tools.push climb` reads in this file
            (Path(tmp) / "saved.json").write_text(json.dumps(doc), encoding="utf-8")
            what, best, _ = push.read_search(Path(tmp) / "saved.json", 50, {})
        self.assertEqual((what, best["slots"]), ("passed", row["slots"]))

    def test_a_hero_outside_the_pool_is_ranked_too_so_that_the_winner_is_found(self):
        units = moved((1, 7, None))
        _, _, doc = self.run_(setup=self.lower((units, 1)))
        st = doc["stages"]["50"]
        self.assertEqual(st["lower"]["ranking_rows"], 1)
        self.assertEqual(stage_pngs.winners(st)[0]["order"], [6, 7, 2, 3, 4])

    def test_off_and_always_play_none(self):
        setup = self.lower((UNITS, 1))
        for argv in (("--lower-formations", "off"), ("--place-when", "always")):
            with self.subTest(argv=argv):
                _, text, doc = self.run_(*argv, setup=setup)
                self.assertNotIn("lower", doc["inputs"]["cost"]["sites"])
                self.assertNotIn("lower", doc["stages"]["50"])
                self.assertNotIn("lower", text)
        self.assertEqual(world.norm_doc(self.run_("--place-when", "always", setup=setup)[2])["stages"],
                         world.norm_doc(self.run_("--place-when", "always", "--lower-formations", "off")[2])["stages"])

    def test_formations_that_lose_leave_the_search_as_it_is(self):
        _, text, doc = self.run_(setup=self.lower((LOSES, 1)))
        none = self.run_("--lower-formations", "off")[2]["stages"]["50"]
        st = doc["stages"]["50"]
        self.assertEqual((st["lower"]["tried"], st["lower"]["won"], st["lower"]["battles"]), (1, 0, 1))
        self.assertEqual(st["placed"], none["placed"])
        self.assertIn("stage 50 placement: needed", text)

    def test_the_artifacts_are_for_the_rows_that_win_every_seed(self):
        st = self.run_("--place-moves", "60")[2]["stages"]["50"]
        won = [p["order"] for p in st["placed"] if p["wins"] == 3]
        self.assertEqual((len(st["placed"]), len(won)), (2, 1))
        self.assertEqual([a["order"] for a in st["artifacts"]], won)
        self.assertEqual(stage_pngs.winners(st)[0]["order"], won[0])
        lost = self.run_(patches=[(host, "run", lambda lua, msg, ults=None: {**world.fake_run(lua, msg), "result": 2})])[2]["stages"]["50"]
        self.assertEqual(len(lost["artifacts"]), 2)

    def test_one_stage_ends_by_a_lower_formation_and_the_other_is_searched(self):
        rows = lambda ids, lua=None: {s: (1, 2, s // 10, "t") for s in ids}  # noqa: E731  two lines of one season
        patches = [(lineup, "stage_rows", rows), (phase_buff, "stage_season_line", lambda lua, s: (1, s // 10))]
        _, _, doc = self.run_(stages=(50, 65), patches=patches, setup=lambda folder: fill(folder, (49, 5, [(UNITS, 1)], UID)))
        self.assertEqual([doc["stages"][s]["lower"]["won"] for s in ("50", "65")], [1, 0])
        self.assertEqual([doc["stages"][s]["place_skipped"] for s in ("50", "65")], [True, False])
        self.assertTrue(doc["stages"]["65"]["placed"])

    def test_the_rows_of_a_search_on_luajit_have_their_battles(self):
        with mock.patch("gamelab.luajit.stamp", return_value={"engine": "luajit x"}):
            for setup in (None, self.lower((UNITS, 1))):
                self.assertTrue(self.run_(setup=setup)[2]["inputs"]["confirmed"])


class Saved(unittest.TestCase):
    """What the saved file says, and who is chosen from it, when the fresh battles of some placements are lost."""
    run_ = Main.run_
    FRESH = lineup.Held([world.make_acc()["data"].seed, *battle_seeds(2)]).seeds if hasattr(lineup, "Held") else []

    def lucky(self, lost):
        """The battles of the made-up world, where `lost({hero: square})` lose the fresh ones."""
        def battle(lua, msg, ults=None):
            out = world.fake_run(lua, msg)
            at = {u["unitKey"]["player"]["hid"]: u["slotID"] for u in msg["input"]["rounds"][0]["self"]["slotUnits"] if "player" in u["unitKey"]}
            self.played += msg["data"]["seed"] in self.FRESH
            return {**out, "result": 2} if msg["data"]["seed"] in self.FRESH and lost(at) else out
        self.played = 0
        return [(host, "run", battle)]

    def test_a_held_lower_formation_follows_a_lucky_one_and_is_chosen(self):
        lucky = moved((1, None, 9))
        _, text, doc = self.run_(setup=Main.lower((lucky, 1), (UNITS, 5)), patches=self.lucky(lambda at: at[1] == 9))
        st = doc["stages"]["50"]
        self.assertEqual({k: st["lower"][k] for k in ("tried", "won", "unconfirmed")}, {"tried": 2, "won": 1, "unconfirmed": 1})
        best = stage_pngs.winners(st)[0]
        self.assertEqual((best["slots"], best["confirm"]), ([u[2] for u in UNITS], {"wins": 8, "seeds": 8}))
        self.assertEqual(doc["inputs"]["cost"]["sites"]["confirm"]["battles"], 11)
        self.assertEqual(self.played, 11)
        self.assertIn("held on 8 of 8 fresh battles", text)

    def test_a_lucky_lower_formation_alone_is_shown_and_leaves_the_result_as_it_is(self):
        everything, argv = self.lucky(lambda at: True), ("--place-top", "0", "--place-moves", "1")
        _, text, doc = self.run_(*argv, setup=Main.lower((UNITS, 5)), patches=everything)
        st = doc["stages"]["50"]
        self.assertIn("stage 50 placement: needed", text)
        self.assertIn("screen", doc["inputs"]["cost"]["sites"])
        self.assertEqual(stage_pngs.winners(st), [])
        shown = next(x for x in st["unconfirmed"] if x["order"] == [6, 1, 2, 3, 4] and x["slots"] == [u[2] for u in UNITS])
        self.assertEqual((shown["wins"], shown["seeds"], shown["confirm"]), (3, 3, {"wins": 0, "seeds": 3}))
        self.assertIn("won every seed and did not hold on fresh ones", text)
        none = self.run_(*argv, "--lower-formations", "off", patches=everything)[2]["stages"]["50"]
        self.assertEqual([st[k] for k in ("ranking", "placed", "artifacts")], [none[k] for k in ("ranking", "placed", "artifacts")])

    def test_a_formation_of_a_lower_stage_and_of_the_screen_is_listed_once(self):
        def battle(lua, msg, ults=None):  # hero 1 on square 9 wins every test seed and no fresh one
            at = {u["unitKey"]["player"]["hid"]: u["slotID"] for u in msg["input"]["rounds"][0]["self"]["slotUnits"] if "player" in u["unitKey"]}
            return {"result": 1 if at.get(1) == 9 and msg["data"]["seed"] not in self.FRESH else 2, "damage": 1, "battleSecs": 1}
        none, listed = [(host, "run", battle)], lambda doc: [(x["order"], x["slots"]) for x in doc["stages"]["50"]["unconfirmed"]]
        screen = listed(self.run_("--lower-formations", "off", patches=none)[2])
        order, slots = screen[0]
        units = [[kind, tid, q] for (kind, _, _), tid, q in zip(UNITS, [*order, UNITS[-1][1]], slots)]
        _, text, doc = self.run_(setup=Main.lower((units, 1)), patches=none)
        self.assertEqual(doc["stages"]["50"]["lower"]["unconfirmed"], 1)
        self.assertCountEqual(listed(doc), screen)
        self.assertIn(f"stage 50: {len(screen)} more formation", text)

    def test_when_none_holds_the_result_is_that_of_the_full_search(self):
        for setup in (None, Main.lower((UNITS, 5)), world.store(("a", [[*u, None] for u in UNITS]))):
            doc = self.run_("--place-moves", "60", setup=setup, patches=self.lucky(lambda at: True))[2]["stages"]["50"]
            with mock.patch.object(lineup, "Held", lambda *a: None):  # the search of before: it is not asked to end early
                full_ = self.run_("--place-moves", "60", "--lower-formations", "off", setup=setup)[2]["stages"]["50"]
            pick = lambda st: [(p["order"], p["slots"], p["wins"], p["ms"]) for p in st["placed"]]  # noqa: E731
            self.assertEqual(pick(doc), pick(full_))
            self.assertEqual([w["slots"] for w in stage_pngs.winners(doc)], [w["slots"] for w in stage_pngs.winners(full_)])

    def test_a_lucky_record_candidate_ends_nothing_and_a_held_one_does(self):
        setup = world.store(("a", [[*u, None] for u in UNITS]))
        _, text, doc = self.run_("--lower-formations", "off", setup=setup)
        self.assertIn("skipped, a record candidate wins every seed", text)
        self.assertEqual(doc["stages"]["50"]["placed"][0]["confirm"], {"wins": 8, "seeds": 8})
        own = {u[1]: u[2] for u in UNITS if u[0] == "hero"}
        _, text, doc = self.run_("--lower-formations", "off", "--place-moves", "60", setup=setup, patches=self.lucky(lambda at: at == own))
        self.assertIn("record-search", doc["inputs"]["cost"]["sites"])
        best = stage_pngs.winners(doc["stages"]["50"])[0]
        self.assertEqual(best["confirm"], {"wins": 8, "seeds": 8})
        self.assertNotEqual(dict(zip(best["order"], best["slots"])), own)

    def test_a_held_row_is_chosen_before_a_faster_one_and_before_another_artifact(self):
        slow = {"team": [1, 2], "order": [1, 2], "slots": [3, 4], "wins": 3, "seeds": 3, "damage": 1, "ms": 90, "confirm": {"wins": 8, "seeds": 9}}
        fast = {"team": [3, 4], "order": [3, 4], "slots": [3, 4], "wins": 3, "seeds": 3, "damage": 1, "ms": 10, "confirm": {"wins": 7, "seeds": 10}}
        rank = lambda r: {**{k: r[k] for k in ("team", "seeds", "damage")}, "wins": 0, "ms": 0}  # noqa: E731
        st = {"ranking": [rank(fast), rank(slow)], "placed": [fast, slow],
              "artifacts": [{"order": [1, 2], "ranking": [{"artifact": 30, "level": 1, "wins": 3, "seeds": 3, "damage": 1, "ms": 5}]}]}
        from gamelab.web import data
        for winners in (stage_pngs.winners, data.winners):
            best, other = winners(st)
            self.assertEqual((best["team"], best["artifact"], best["confirm"]), ([1, 2], None, slow["confirm"]))
            self.assertEqual(other["confirm"], fast["confirm"])
        self.assertEqual(search_key.row_key({**slow, "wins": 2})[0], 2)  # the wins count first

    def test_always_and_a_damage_score_play_no_fresh_battle(self):
        for argv in (("--place-when", "always"), ("--place-when", "always", "--score", "damage")):  # a damage score takes no `needed`
            doc = self.run_(*argv, setup=Main.lower((UNITS, 1)), patches=self.lucky(lambda at: False))[2]
            self.assertEqual(self.played, 0)
            self.assertNotIn("confirm", doc["inputs"]["cost"]["sites"])
            self.assertNotIn('"confirm"', json.dumps(doc["stages"]))

    def test_the_other_placements_are_as_before(self):
        for kind in ("all", "swap"):
            doc = self.run_("--place-search", kind, "--seed-from", "none", patches=self.lucky(lambda at: False))[2]
            self.assertEqual(self.played, 0)
            self.assertTrue(doc["stages"]["50"]["placed"])

    def test_the_fresh_battles_are_not_in_the_history_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = self.run_("--history", "on", setup=lambda _: Main.lower((UNITS, 1))(Path(tmp)), env={"GAMELAB_HISTORY_DIR": tmp},
                            patches=[(lineup, "captures_digest", lambda *a: "d")])[2]
            self.assertEqual(doc["inputs"]["cost"]["sites"]["confirm"]["battles"], 8)
            con = sqlite3.connect(Path(tmp) / "battles.db")
            with contextlib.closing(con):
                seeds = {x for x, in con.execute("SELECT DISTINCT seed FROM battles")}
                sites = {x for x, in con.execute("SELECT DISTINCT site FROM sightings")}
        self.assertFalse(seeds & set(self.FRESH))
        self.assertTrue(sites and "confirm" not in sites)


OTHER = 31  # the artifact that is not the template's


def chancy(number):
    """A made-up battle where every formation has a true chance, and no full win holds: the fresh seeds are lost. In each second
    world a team may win with the other artifact only."""
    def battle(lua, msg, ults=None):
        me, seed = msg["input"]["rounds"][0]["self"], msg["data"]["seed"]
        at = sorted((u["slotID"], u["unitKey"].get("player", {}).get("hid", 0)) for u in me["slotUnits"])
        other = me["fairies"][0]["fairyID"] == OTHER
        rnd = random.Random(f"{number} {at} {other}")
        chance = rnd.choice((0.3, 0.5, 0.7)) if rnd.random() < (0.3, 0.05, 0.01)[number % 3] else 0
        if other and number % 2:
            chance = random.Random(f"{number} {sorted(h for _, h in at)}").choice((0, 0, 1))
        rnd = random.Random(f"{number} {at} {other} {seed}")
        return {"result": 1 if rnd.random() < chance and seed not in Saved.FRESH else 2, "damage": rnd.randint(1, 99), "battleSecs": 1,
                "rounds": [{"battleMs": rnd.randint(1000, 9000)}]}
    return battle


def drawn(st):
    """What a saved stage shows, best first: order, squares, artifact, wins and milliseconds of each team."""
    return [[w[k] for k in ("order", "slots", "artifact", "wins", "ms")] for w in stage_pngs.winners(st, 0)]


class AsBefore(unittest.TestCase):
    """Where nothing holds the result is the one of the search before OPT-82 (commit 80905bb), which `BEFORE` holds as recorded: this
    file's `recorded` was run on that commit. So it does not compare the search with itself."""
    run_ = Main.run_
    BEFORE = {2: "4fb91f601e05e909", 3: "ecf9665e060d4a9d", 7: "0c0bf49686ef175b", 11: "6b7fb63d3a950faa", 15: "a90feb41f04cb05e",
              17: "c778956687a8704c", 23: "fac2dddc14248f18"}  # in 7, 17 and 23 the best has the other artifact, in 11 nothing wins

    def recorded(self, number, *argv):
        forms = [(moved((1, None, 9), (3, None, 11), (4, None, 12 + k % 2), (k % 4, 8 - k % 2, None)), k) for k in range(4)]
        setup = world.store(("a", [[*u, None] for u in UNITS])) if number % 4 == 3 else Main.lower(*forms)
        return self.run_("--size", "3", *argv, setup=setup, patches=[(host, "run", chancy(number))])[2]["stages"]["50"]

    def test_the_result_is_the_recorded_one(self):
        for number, want in self.BEFORE.items():
            with self.subTest(world=number):
                st = self.recorded(number)
                self.assertFalse([p for p in st["placed"] if p.get("confirm", {}).get("wins")])
                self.assertEqual(hashlib.sha256(json.dumps(drawn(st)).encode()).hexdigest()[:16], want)

    def test_another_artifact_wins_where_the_full_win_of_the_template_s_did_not_hold(self):
        fresh = Saved.FRESH

        def battle(lua, msg, ults=None):
            me, seed = msg["input"]["rounds"][0]["self"], msg["data"]["seed"]
            at = {u["unitKey"]["player"]["hid"]: u["slotID"] for u in me["slotUnits"] if "player" in u["unitKey"]}
            other = me["fairies"][0]["fairyID"] == OTHER
            won = other if 1 not in at else not other and at[1] == 1 and seed not in fresh
            return {"result": 1 if won else 2, "damage": 9 if 1 in at else 5, "battleSecs": 1, "rounds": [{"battleMs": 9000 if 1 in at else 1000}]}
        st = self.run_("--lower-formations", "off", "--place", "20", "--top", "20", patches=[(host, "run", battle)])[2]["stages"]["50"]
        self.assertEqual(sorted(a["order"] for a in st["artifacts"]), sorted(p["order"] for p in st["placed"]))  # before: of every placed row
        best = stage_pngs.winners(st)[0]
        self.assertEqual((1 in best["order"], best["artifact"], best["wins"]), (False, OTHER, 3))

    def test_formations_that_did_not_hold_add_no_battle_but_their_tries(self):
        forms = []
        for team in itertools.combinations(range(1, 9), 5):  # other teams than the ranking has
            if {7, 8} & set(team) and len(forms) < 20:
                forms.append(([["hero", h, q] for h, q in zip(team, (1, 8, 10, 4, 5))] + [UNITS[-1]], len(forms)))
        plans, plan = [], run_cost.format_plan

        def battle(lua, msg, ults=None):
            me = msg["input"]["rounds"][0]["self"]
            heroes = {u["unitKey"]["player"]["hid"] for u in me["slotUnits"] if "player" in u["unitKey"]}
            return {"result": 1 if heroes & {7, 8} and msg["data"]["seed"] not in Saved.FRESH else 2, "damage": 1, "battleSecs": 1}

        def go(*argv):
            return self.run_("--place-top", "0", "--place-moves", "1", *argv, setup=Main.lower(*forms), patches=[
                (host, "run", battle), (run_cost, "format_plan", lambda counts, *a: plans.append(counts) or plan(counts, *a))])[2]
        doc, none = go(), go("--lower-formations", "off")
        sites, before = doc["inputs"]["cost"]["sites"], none["inputs"]["cost"]["sites"]
        self.assertEqual(sites["lower"]["battles"], 20 * 3)
        self.assertEqual({k: v["battles"] for k, v in sites.items() if k not in ("lower", "confirm")}, {k: v["battles"] for k, v in before.items()})
        for site, n in sites.items():
            self.assertLessEqual(n["battles"], plans[0][site]["at_most"], site)
        st = doc["stages"]["50"]
        self.assertEqual(drawn(st), drawn(none["stages"]["50"]))
        self.assertEqual((st["lower"]["unconfirmed"], len(st["unconfirmed"])), (20, 20))


DAY = accounts.HIRE_DAY_SECONDS
NOON = 20_000 * DAY + DAY // 2  # of the day 2024-10-04


def hired(*heroes, start=0):
    """(object, name, value) patches: the account of the made-up world with these heroes hired for 30 days from `start`."""
    acc = world.make_acc()
    acc["user"].voidRent = SimpleNamespace(heroes=[SimpleNamespace(heroID=h, ts=start) for h in heroes])
    return [(lineup, "read_account", lambda *a, **k: acc), (accounts, "hire_days", lambda lua: 30)]


class EndedHire(unittest.TestCase):
    """A team with a hero whose hire has ended ends no search: `push climb` reads such a stage as open."""
    run_, lower = Main.run_, staticmethod(Main.lower)

    def verdict(self, doc, ended, stage=50):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "saved.json").write_text(json.dumps(doc), encoding="utf-8")
            return push.read_search(Path(tmp) / "saved.json", stage, {}, ended)

    def passes(self, ended, *argv, patches=(), **how):
        """The stage of a run where the hires of `ended` have ended, which the climb must read as passed."""
        _, text, doc = self.run_("--place-moves", "60", *argv, patches=[*hired(*ended), *patches], **how)
        what, best, why = self.verdict(doc, ended)
        self.assertEqual((what, why), ("passed", None))
        self.assertFalse(set(best["team"]) & set(ended))
        return doc["stages"]["50"], text

    def test_a_formation_of_a_lower_stage_with_one_is_left_out(self):
        st, _ = self.passes([7], setup=self.lower((moved((1, 7, None)), 1)))
        self.assertEqual({k: st["lower"][k] for k in ("formations", "left_out", "won")}, {"formations": 0, "left_out": 1, "won": 0})

    def test_a_record_candidate_with_one_does_not_win_the_stage(self):
        units = [[*u, None] for u in moved((1, 7, None))]
        self.passes([7], "--lower-formations", "off", setup=world.store(("a", units)))

    def test_a_placement_with_one_does_not_win_the_stage(self):
        placed = self.run_("--place-moves", "60", "--lower-formations", "off")[2]["stages"]["50"]["placed"]
        winner = next(p["team"] for p in placed if p["wins"] == 3)
        lonely = next(h for h in winner if any(h not in p["team"] for p in placed))
        st, _ = self.passes([lonely], "--lower-formations", "off")
        self.assertFalse([p for p in st["placed"] if lonely in p["team"]])
        self.assertTrue([r for r in st["ranking"] if lonely in r["team"]])  # the ranking is that of before: the learned orders read it

    def test_a_ranked_team_with_one_does_not_win_the_stage(self):
        def battle(lua, msg, ults=None):
            out = world.fake_run(lua, msg)
            heroes = {u["unitKey"]["player"]["hid"] for u in msg["input"]["rounds"][0]["self"]["slotUnits"] if "player" in u["unitKey"]}
            return {**out, "result": 1 if 5 in heroes else out["result"]}
        st, text = self.passes([5], "--lower-formations", "off", patches=[(host, "run", battle)])
        self.assertEqual(st["ranking"][0]["wins"], 3)
        self.assertFalse(st["place_skipped"])
        self.assertIn("stage 50 placement: needed", text)

    def test_when_every_ranked_team_has_one_nothing_is_placed_and_the_lines_say_so(self):
        _, text, doc = self.run_("--top", "1", "--lower-formations", "off", patches=hired(*range(1, 7)))
        st = doc["stages"]["50"]
        self.assertEqual((st["placed"], st["place_skipped"]), ([], False))
        self.assertIn("stage 50 placement: none, every ranked team has a hero whose hire has ended", text)
        st = self.run_("--top", "1", patches=hired(6), setup=self.lower((moved((0, 7, None)), 1)))[2]["stages"]["50"]
        self.assertEqual(st["lower"]["tried"], 1)  # a formation of a lower stage needs no ranked team

    def test_always_is_as_before(self):
        docs = [world.norm_doc(self.run_("--place-when", "always", patches=p)[2])["stages"] for p in ((), hired(1, 6))]
        self.assertEqual(*docs)

    def test_a_hire_is_judged_on_the_date_of_the_run(self):
        user = SimpleNamespace(heroes=[SimpleNamespace(tid=t) for t in (1, 2)],
                               voidRent=SimpleNamespace(heroes=[SimpleNamespace(heroID=h, ts=NOON - 30 * DAY - late) for h, late in
                                                                ((1, 60), (2, -60), (9, 60))]))  # 1 and 9 ended a minute before that noon
        with mock.patch.object(accounts, "hire_days", return_value=30), mock.patch.object(phase_buff.time, "time", return_value=NOON + DAY):
            for spec, ended in ((str(NOON), [1]), (f"auto@{NOON}", [1]), (str(NOON + 61), [1, 2]), ("2024-10-04", []), ("auto@2024-10-04", []),
                                ("2024-10-05", [1, 2]), ("now", [1, 2]), ("auto", [1, 2]), ("template", [1, 2])):
                with self.subTest(spec=spec):
                    self.assertEqual(lineup.ended_hires(user, spec, None), ended)

    def test_the_hires_that_the_caller_judged_count_and_not_the_date(self):
        user = SimpleNamespace(heroes=[SimpleNamespace(tid=t) for t in (1, 2)], voidRent=SimpleNamespace(heroes=[SimpleNamespace(heroID=1, ts=0)]))
        with mock.patch.object(accounts, "hire_days", return_value=30):
            for given, ended in ((None, [1]), ("none", []), ("2", [2]), ("9,2,1", [1, 2])):  # 9 is not on the roster
                self.assertEqual(lineup.ended_hires(user, str(NOON), None, given), ended)
                self.assertEqual("1 not on the roster" in (lineup.unknown_hires(user, given) or ""), given == "9,2,1")
        st = self.run_("--lower-formations", "off", "--place-moves", "60", "--ended-hires", "1", patches=hired(2))[2]
        self.assertEqual(st["inputs"]["ended_hires"], [1])
        self.assertFalse([p for p in st["stages"]["50"]["placed"] if 1 in p["team"]])
        self.assertNotIn("ended_hires", self.run_("--ended-hires", "none", patches=hired(2))[2]["inputs"])
        self.assertNotIn("ended_hires", self.run_("--place-when", "always", "--ended-hires", "1")[2]["inputs"])

    def test_hires_that_are_not_on_the_roster_are_counted_and_not_named(self):
        for given, said in (("1,98,99", True), ("1", False), ("none", False)):
            text = self.run_("--place", "0", "--ended-hires", given, patches=hired(2))[1]
            self.assertEqual("--ended-hires: 2 not on the roster" in text, said, given)
            self.assertNotRegex(text, r"(hire|roster).*9[89]|9[89].*(hire|roster)")  # in its lines only: a digest or a time may hold a 98

    def test_stage_pngs_and_its_searches_say_it_once(self):
        search, acc = lineup.main, {**world.make_acc(), "name": "acct1"}

        def pngs(argv):
            with mock.patch.object(lineup, "main", search):
                return stage_pngs.main(["50", "51", "--captures", "caps", "--no-pictures", "--place", "0", "--workers", "1", "--history", "off",
                                        "--buff-date", "template", "--account", "template", "--ended-hires", "1,98,99"])
        _, text, _ = world.run(patches=[*hired(2), (lineup, "main", pngs), (accounts, "read_account", lambda *a, **k: acc),
                                        (lineup, "captures_digest", lambda *a: "d")])
        self.assertIn("searched 2 stages", text)
        self.assertEqual(text.count("not on the roster"), 1)
        self.assertEqual(text.count("1 hired hero whose hire has ended"), 2)  # the known one is passed on

    def test_the_saved_search_of_before_the_end_is_not_that_of_after_it(self):
        args = lambda when, day, **k: SimpleNamespace(buff_date=str(NOON + day * DAY), seed_from="none", rerun=False, place_when=when, **k)  # noqa: E731
        acc = world.make_acc()
        acc["user"].voidRent = SimpleNamespace(heroes=[SimpleNamespace(heroID=h, ts=NOON - 30 * DAY) for h in (1, 99)])

        def key(when, day, user=acc["user"], ended_hires=None):
            ctx = {"opts": {"place_when": when}, "tpl_daily": None, "tpl_hash": "", "digest": "", "pack": "", "code": "", "account": None, "user": user}
            return stage_pngs.stage_infos([50], args(when, day, ended_hires=ended_hires), ctx)[0]["key"]
        rows = lambda ids, lua=None: {s: (1, 2, 7, "t") for s in ids}  # noqa: E731
        with mock.patch.object(host, "new_runtime"), mock.patch.object(host, "load"), mock.patch.object(accounts, "hire_days", return_value=30), \
                mock.patch.object(phase_buff, "resolve", return_value=("none", None, "none", None)), \
                mock.patch.object(lineup, "stage_rows", rows), mock.patch.object(lineup, "use_camp_pet", return_value=True):
            self.assertNotEqual(key("needed", -1), key("needed", 1))
            self.assertEqual(key("needed", 1), key("needed", 2))
            self.assertEqual(key("needed", -1), key("needed", 1, world.make_acc()["user"]))  # without an ended hire the key is that of before
            self.assertEqual(key("always", -1), key("always", 1))
            self.assertEqual(key("needed", 1), key("needed", -1, ended_hires="1"))  # what was decided, not who decided it
            self.assertEqual(key("needed", -1), key("needed", 1, ended_hires="none"))


class Options(unittest.TestCase):
    def test_the_ended_hires_are_passed_on_and_read(self):
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        self.assertNotIn("--ended-hires", lineup.run_argv(ap.parse_args([])))
        for text, want in (("none", "none"), ("7,3,7", "3,7")):
            argv = lineup.run_argv(ap.parse_args(["--ended-hires", text]))
            self.assertEqual(argv[argv.index("--ended-hires") + 1], want)
        self.assertNotIn("ended_hires", lineup.RESULT_OPTIONS)  # the key holds them as `ended`
        for bad in ("", "x", "1,"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                ap.parse_args(["--ended-hires", bad])

    def test_it_is_passed_on_and_in_no_key(self):
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        self.assertEqual(ap.parse_args([]).lower_formations, "on")
        argv = lineup.run_argv(ap.parse_args(["--lower-formations", "off"]))
        self.assertEqual(argv[argv.index("--lower-formations") + 1], "off")
        self.assertNotIn("lower_formations", lineup.RESULT_OPTIONS)
        keys = [stage_pngs._opts(lineup.resolve_effort(ap.parse_args(["--lower-formations", x]))) for x in ("on", "off")]
        self.assertEqual(*keys)

    def test_the_count_is_at_most_what_is_played(self):
        opts = dict(seeds=3, phase1_seeds=1, top=20, place=3, place_search="squares", place_top=10, place_moves=100, size=5, lower=[4, 0, 300])
        shape = {"stages": 3, "teams": 50, "screen": [462] * 9, "artifacts": 2}
        c = run_cost.count(shape, {**opts, "place_when": "needed"})
        self.assertEqual(c["lower"], {"battles": 0, "at_most": (4 + 1 + 300 + 1) * 3, "tasks": 306 * 3})
        self.assertEqual(c["screen"]["at_most"], 9 * 462 * 3)
        c = run_cost.count(shape, {**opts, "place_when": "always"})
        self.assertNotIn("lower", c)
        self.assertEqual(c["screen"]["at_most"], 9 * 462)
        self.assertIn("lower", run_cost.SITES)


if __name__ == "__main__":
    unittest.main()
