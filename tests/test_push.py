"""OPT-68: `gamelab.push`, the pure parts of the push plan.

Hand-built tables only (made-up uid, hero, artifact and stage ids); no game data, no engine. The cover is also
compared with a plain enumeration of every plan over small tables."""
import ast
import copy
import itertools
import json
import unittest
from pathlib import Path

from gamelab import push
from gamelab.push import OPEN, UNKNOWN, cover

A, B, C = "aaaa", "bbbb", "cccc"
STAGE, ART = 88000100, 7700077
UNITS = [["hero", 9100001, 3], ["hero", 9100002, 5], ["sub", 9200001, 7], ["pet", 9300001, 11], ["pet", 9300002, 12]]


def table(**won):
    """{stage: {lineup: True}} from `aaaa=(1, 2)`: the stages each lineup wins."""
    out = {}
    for lineup, stages in won.items():
        for s in stages:
            out.setdefault(s, {})[lineup] = True
    return out


def times(wins, **secs):
    """The same seconds for a lineup on every stage it wins."""
    return {s: {x: secs[x] for x in row if x in secs} for s, row in wins.items()}


def short(segments):
    return [tuple(s[:3]) for s in segments]


def every_plan(stages, wins):
    """Every valid plan as a list of (lineup or None, first index, last index)."""
    def go(i):
        if i == len(stages):
            yield []
            return
        row = wins.get(stages[i])
        winners = [x for x, won in (row or {}).items() if won]
        if not winners:
            for rest in go(i + 1):
                yield [(None, i, i)] + rest
        for x in winners:
            for j in range(i, len(stages)):
                inside = wins.get(stages[j])
                if inside is not None and not inside.get(x):
                    break
                if inside is not None:  # a segment ends on a win
                    for rest in go(j + 1):
                        yield [(x, i, j)] + rest
    return go(0)


def price(plan, stages, secs):
    """(segments, stages without a lineup, seconds) of a plan."""
    seconds = sum(90 if x is None else secs.get(stages[k], {}).get(x, 90) for x, i, j in plan for k in range(i, j + 1))
    bare = sum(x is None for x, _, _ in plan)
    return len(plan) - bare, bare, seconds


class PureTest(unittest.TestCase):
    def test_imports_only_the_standard_library_and_the_ladder(self):
        names = set()
        for node in ast.walk(ast.parse(Path(push.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module)
        self.assertEqual(names, {"hashlib", "json", "math", "sys", "fractions", "typing", "gamelab"})


class LineupIdTest(unittest.TestCase):
    def test_is_16_hex_and_stable(self):
        got = push.lineup_id(UNITS, ART)
        self.assertRegex(got, r"\A[0-9a-f]{16}\Z")
        self.assertEqual(push.lineup_id(tuple(map(tuple, UNITS)), ART), got)
        self.assertRegex(push.lineup_id(UNITS, None), r"\A[0-9a-f]{16}\Z")

    def test_everything_that_makes_the_lineup_changes_it(self):
        other = [UNITS[1::-1] + UNITS[2:]]  # the heroes in another order
        for i in range(len(UNITS)):
            for at, value in ((1, 9999999), (2, 1)):
                units = copy.deepcopy(UNITS)
                units[i][at] = value
                other.append(units)
            other.append(UNITS[:i] + UNITS[i + 1:])
        other.append([["hero", *u[1:]] if u[0] == "sub" else u for u in UNITS])
        got = [push.lineup_id(u, ART) for u in [UNITS] + other] + [push.lineup_id(UNITS, x) for x in (None, ART + 1)]
        self.assertEqual(len(set(got)), len(got))

    def test_the_stored_units_and_the_formation_row_are_one_lineup(self):
        row = UNITS[:2] + [["sub", 9200001, 7, 9100001], ["pet", 9300001, 11], ["sub", 9300002, 12, None]]
        self.assertEqual(push.lineup_id(row, ART), push.lineup_id(UNITS, ART))

    def test_rejects_what_is_no_lineup(self):
        for units, art in (([], ART), ([["pet", 1, 2]], ART), ([["other", 1, 2]], ART), ([["hero", 1]], ART),
                           ([["hero", "1", 2]], ART), ([["hero", 1, None]], ART), (UNITS, "7"), (UNITS, True)):
            with self.assertRaises(ValueError):
                push.lineup_id(units, art)


class CoverTest(unittest.TestCase):
    def test_no_stage(self):
        for cost in (None, 0, 5):
            self.assertEqual(cover([], {}, {}, cost), [])

    def test_one_stage(self):
        self.assertEqual(cover([7], table(aaaa=[7]), {7: {A: 30}}), [push.Segment(A, 7, 7, (), "stored")])
        self.assertEqual(short(cover([7], {7: {A: False}}, {})), [(OPEN, 7, 7)])
        self.assertEqual(short(cover([7], {}, {})), [(UNKNOWN, 7, 7)])

    def test_a_stage_nobody_wins_is_open_and_splits_the_cover(self):
        wins = {**table(aaaa=[1, 2, 5]), 3: {}, 4: {A: False, B: False}}
        for cost in (None, 0, 1000):
            self.assertEqual(short(cover([1, 2, 3, 4, 5], wins, {}, cost)),
                             [(A, 1, 2), (OPEN, 3, 3), (OPEN, 4, 4), (A, 5, 5)])

    def test_an_unknown_stage_is_crossed_only_between_two_wins(self):
        self.assertEqual(cover([1, 2, 3, 4], table(aaaa=[1, 4]), {}), [push.Segment(A, 1, 4, (2, 3))])
        self.assertEqual(short(cover([1, 2, 3], table(aaaa=[1], bbbb=[3]), {})),
                         [(A, 1, 1), (UNKNOWN, 2, 2), (B, 3, 3)])
        # nothing on one side of it: at the start, at the end, next to an open stage
        self.assertEqual(short(cover([1, 2, 3], table(aaaa=[2]), {})),
                         [(UNKNOWN, 1, 1), (A, 2, 2), (UNKNOWN, 3, 3)])
        self.assertEqual(short(cover([1, 2, 3, 4], {**table(aaaa=[1, 4]), 3: {}}, {})),
                         [(A, 1, 1), (UNKNOWN, 2, 2), (OPEN, 3, 3), (A, 4, 4)])
        self.assertEqual(cover([1, 2], {**table(aaaa=[1]), 2: None}, {})[1].lineup, UNKNOWN)

    def test_crossing_an_unknown_stage_comes_before_the_time(self):
        wins = table(aaaa=[1, 3], bbbb=[3, 4])
        secs = {3: {A: 41, B: 40}}  # two lineups either way; the one that crosses stage 2 is a second slower
        self.assertEqual(cover([1, 2, 3, 4], wins, secs), [push.Segment(A, 1, 3, (2,)), push.Segment(B, 4, 4)])
        self.assertEqual(short(cover([1, 2, 3, 4], wins, secs, 5)), [(A, 1, 1), (UNKNOWN, 2, 2), (B, 3, 4)])
        # never at the price of one more lineup
        wins = table(bbbb=[1, 2], aaaa=[2, 4], cccc=[4, 5])
        self.assertEqual(short(cover([1, 2, 3, 4, 5], wins, {})), [(B, 1, 2), (UNKNOWN, 3, 3), (C, 4, 5)])

    def test_a_lineup_with_a_gap_gives_two_candidates(self):
        wins = table(aaaa=[1, 2, 3, 5, 6, 7, 8, 9], bbbb=[4])
        for cost in (None, 0, 10 ** 9):
            self.assertEqual(short(cover(range(1, 10), wins, {}, cost)), [(A, 1, 3), (B, 4, 4), (A, 5, 9)])

    def test_the_fewest_lineups_come_before_the_time(self):
        wins = table(aaaa=[1, 2, 3], bbbb=[1, 2], cccc=[3])
        secs = times(wins, aaaa=80, bbbb=10, cccc=10)
        self.assertEqual(short(cover([1, 2, 3], wins, secs)), [(A, 1, 3)])
        self.assertEqual(short(cover([1, 2, 3], wins, secs, 189)), [(B, 1, 2), (C, 3, 3)])  # 30 + 2c < 240 + c
        self.assertEqual(short(cover([1, 2, 3], wins, secs, 211)), [(A, 1, 3)])

    def test_ties_go_to_the_time_then_the_id(self):
        wins = table(bbbb=[1, 2], aaaa=[1, 2])
        self.assertEqual(short(cover([1, 2], wins, times(wins, aaaa=41, bbbb=40))), [(B, 1, 2)])
        self.assertEqual(short(cover([1, 2], wins, times(wins, aaaa=40, bbbb=40))), [(A, 1, 2)])
        # where to change is a tie in lineups: the time decides
        wins = table(aaaa=[1, 2], bbbb=[2, 3])
        self.assertEqual(short(cover([1, 2, 3], wins, times(wins, aaaa=50, bbbb=40))), [(A, 1, 1), (B, 2, 3)])
        self.assertEqual(short(cover([1, 2, 3], wins, times(wins, aaaa=40, bbbb=50))), [(A, 1, 2), (B, 3, 3)])

    def test_times_that_do_not_add_exactly_are_still_a_tie(self):
        wins = table(aaaa=[1, 2, 3], bbbb=[1, 2, 3])
        secs = {1: {A: 0.1, B: 0.3}, 2: {A: 0.2, B: 0.2}, 3: {A: 0.3, B: 0.1}}
        self.assertNotEqual((0.1 + 0.2) + 0.3, (0.3 + 0.2) + 0.1)
        self.assertEqual(short(cover([1, 2, 3], wins, secs)), [(A, 1, 3)])

    def test_a_missing_time_counts_as_the_limit(self):
        wins = table(aaaa=[1], bbbb=[1])
        self.assertEqual(push.LIMIT_SECS, 90)
        for missing in ({}, {1: {}}, {1: {A: None}}):
            secs = {1: {**missing.get(1, {}), B: 89}}
            self.assertEqual(short(cover([1], wins, secs)), [(B, 1, 1)])
            self.assertEqual(short(cover([1], wins, {1: {**missing.get(1, {}), B: 90}})), [(A, 1, 1)])

    def test_cost_0_is_the_fastest_of_each_stage(self):
        wins = {s: {A: True, B: True, C: s != 3} for s in range(1, 7)}
        secs = {1: {A: 30, B: 20, C: 40}, 2: {A: 30, B: 20, C: 40}, 3: {A: 30, B: 31, C: 1},
                4: {A: 30, B: 20, C: 10}, 5: {A: 5.5, B: 5.25, C: 7}, 6: {A: 1, B: 2, C: 3}}
        got = cover(range(1, 7), wins, secs, 0)
        self.assertEqual(short(got), [(B, 1, 2), (A, 3, 3), (C, 4, 4), (B, 5, 5), (A, 6, 6)])

    def test_a_very_large_cost_is_the_fewest_lineups(self):
        cells = ({A: True}, {B: True}, {A: True, B: True}, {A: False}, None)
        secs = {s: {A: 10 * s + 0.1, B: 45 - 7 * s} for s in range(1, 5)}
        for rows in itertools.product(cells, repeat=4):
            wins = {s: r for s, r in enumerate(rows, 1) if r is not None}
            for cost in (10 ** 30, 1e30):
                got, fewest = cover(range(1, 5), wins, secs, cost), cover(range(1, 5), wins, secs)
                if None not in rows:
                    self.assertEqual(got, fewest)
                # with an unsearched stage only the count is the same: the time comes before crossing it
                self.assertEqual(*(sum(s.lineup in (A, B) for s in x) for x in (got, fewest)))

    def test_equals_the_best_of_every_plan(self):
        """Every table of 4 stages with 2 lineups (unknown stages too), against an enumeration of the plans."""
        stages = [10, 11, 20, 35]
        cells = ({A: True, B: False}, {A: False, B: True}, {A: True, B: True}, {}, None)
        secs = {10: {A: 20, B: 30}, 11: {A: 44, B: 12}, 20: {B: 25}, 35: {A: 31, B: 31}}
        for rows in itertools.product(cells, repeat=4):
            wins = {s: r for s, r in zip(stages, rows) if r is not None}
            prices = [price(p, stages, secs) for p in every_plan(stages, wins)]
            for cost in (None, 0, 15, 40):
                def key(p):
                    return p if cost is None else (p[2] + cost * p[0], p[0], p[1])
                got = cover(stages, wins, secs, cost)
                at = [(None if s.lineup in (OPEN, UNKNOWN) else s.lineup, stages.index(s.first), stages.index(s.last))
                      for s in got]
                self.assertIn(at, list(every_plan(stages, wins)))
                self.assertEqual(key(price(at, stages, secs)), min(map(key, prices)), (rows, cost))

    def test_the_greedy_furthest_reach_gives_as_few(self):
        for sets in itertools.product([(1, 2), (2, 3, 4), (1, 2, 3), (4, 5), (3, 5), (1, 5)], repeat=3):
            wins = {s: {} for s in range(1, 6)}
            for s, row in table(**dict(zip((A, B, C), sets))).items():
                wins[s] = row
            count, s = 0, 1
            while s <= 5:
                reach = [next((e for e in range(s, 7) if not wins.get(e, {}).get(x)), 7) for x in (A, B, C)]
                count, s = (count + 1, max(reach)) if max(reach) > s else (count, s + 1)
            got = cover(range(1, 6), wins, {})
            self.assertEqual(sum(x.lineup != OPEN for x in got), count, sets)

    def test_a_bad_cost_raises(self):
        for cost in (-1, -0.5, float("nan"), float("inf"), float("-inf"), "5", True, [], 1j):
            with self.assertRaises(ValueError, msg=repr(cost)):
                cover([1], table(aaaa=[1]), {}, cost)

    def test_bad_input_raises(self):
        for secs in ({1: {A: -1}}, {1: {A: float("nan")}}, {1: {A: "9"}}):
            with self.assertRaises(ValueError):
                cover([1], table(aaaa=[1]), secs)
        with self.assertRaises(ValueError):
            cover([1, 2, 1], table(aaaa=[1, 2]), {})
        for won in (2, 1, None):  # the engine's result 2 is a loss
            with self.assertRaises(ValueError):
                cover([1], {1: {A: won}}, {})

    def test_the_same_input_gives_the_same_output(self):
        wins = {s: {x: (s + i) % 4 != 0 for i, x in enumerate((A, B, C))} for s in range(1, 12) if s != 6}
        secs = {s: {x: 20 + (s * 7 + i * 5) % 11 for i, x in enumerate((A, B, C))} for s in wins}
        turned = {s: dict(reversed(list(wins[s].items()))) for s in reversed(list(wins))}
        before = copy.deepcopy((wins, secs))
        for cost in (None, 0, 8):
            got = cover(range(1, 12), wins, secs, cost)
            self.assertEqual(cover(range(1, 12), wins, secs, cost), got)
            self.assertEqual(cover(range(1, 12), turned, secs, cost), got)  # the order of the rows does not count
        self.assertEqual((wins, secs), before)

    def test_stage_ids_that_are_not_consecutive(self):
        stages = [900, 1001, 1002, 4000]
        self.assertEqual(short(cover(stages, table(aaaa=stages[:3], bbbb=stages[2:]), {})),
                         [(A, 900, 1002), (B, 4000, 4000)])
        self.assertEqual(short(cover([1, 3], table(aaaa=[1, 3]), {})), [(A, 1, 3)])  # 2 is not in the list

    def test_a_played_loss_replaces_the_stored_win(self):
        wins = table(aaaa=[1, 2, 3], bbbb=[2, 3])
        self.assertEqual(short(cover([1, 2, 3], wins, {})), [(A, 1, 3)])
        self.assertEqual(short(cover([1, 2, 3], wins, {}, played={2: {A: False}})), [(A, 1, 1), (B, 2, 3)])
        self.assertEqual(short(cover([1, 2, 3], wins, {}, played={2: {A: False, B: False}})),
                         [(A, 1, 1), (OPEN, 2, 2), (A, 3, 3)])

    def test_a_played_result_on_an_unknown_stage(self):
        wins = table(aaaa=[1, 3], bbbb=[1, 3])
        self.assertEqual(cover([1, 2, 3], wins, {}), [push.Segment(A, 1, 3, (2,))])
        self.assertEqual(cover([1, 2, 3], wins, {}, played={2: {A: True}}), [push.Segment(A, 1, 3)])
        self.assertEqual(cover([1, 2, 3], wins, {}, played={2: {A: False}}), [push.Segment(B, 1, 3, (2,))])
        self.assertEqual(short(cover([1, 2, 3], wins, {}, played={2: {A: False, B: False}})),
                         [(A, 1, 1), (UNKNOWN, 2, 2), (A, 3, 3)])
        self.assertEqual(short(cover([1, 2], table(aaaa=[1]), {}, played={2: {A: True}})), [(A, 1, 2)])


# ---- the plan file ---------------------------------------------------------------------------------------------

INPUTS = {"acct": "tester", "uid": 55555555, "state": "s1", "login_ms": 1000, "pack_hash": "p", "engine_digest": "e",
          "code_digest": "c", "ults": "backstage", "played_at": 1700000000}


def lineup(hero):
    units = [["hero", hero, 3], ["sub", 9200001, 7, hero]]
    return {"id": push.ID_PREFIX + push.lineup_id(units, ART), "source": "carried", "group": 400, "teams": 1,
            "units": units, "artifact": ART, "copy_wins": None, "copy_tries": None, "control": None}


L1, L2 = sorted((lineup(9100001), lineup(9100002)), key=lambda r: r["id"])
ONE, TWO = L1["id"], L2["id"]


def pair(who, stage, results=(1, 1, 1), held=(1,), stored=None):
    def rows(first, got):
        return [{"seed": first + i, "result": r, "damage": 5, "ms": None if r is None else 41000,
                 "secs": None if r is None else 41} for i, r in enumerate(got)]
    return {"lineup": who, "stage": stage, "battles": rows(11, results), "held_out": rows(21, held), "stored": stored}


def line(segments, stages=(101, 102, 103, 104, 105), first=1):
    return {"line": 2, "kind": "Main line", "position": first, "buff": [1, 2, 3], "seeds": [11, 12, 13],
            "held_out": [21], "stages": [(s, first + i, "1a" * 8) for i, s in enumerate(stages)], "segments": segments}


def doc(segments=None, played=None, **more):
    segments = segments or [push.Segment(ONE, 101, 103, (102,)), push.Segment(OPEN, 104, 104),
                            push.Segment(TWO, 105, 105, (), "carried")]
    played = [pair(TWO, 105), pair(ONE, 104, (1, 0, 1)), pair(ONE, 101, stored={"result": 1, "damage": 5, "secs": 41})
              ] if played is None else played
    return push.plan_doc(INPUTS, [line(segments)], [L2, L1], played, **more)


class DocTest(unittest.TestCase):
    def test_the_file_reads_back_as_it_was_written(self):
        d = doc(change_cost=12.5)
        self.assertEqual(json.loads(json.dumps(d)), d)
        self.assertIs(push.check_doc(d), d)
        self.assertEqual(tuple(d), push.DOC_KEYS)
        self.assertEqual(d["change_cost"], 12.5)
        self.assertEqual([r["id"] for r in d["lineups"]], [ONE, TWO])
        self.assertEqual(tuple(d["lineups"][0]), push.LINEUP_KEYS)
        self.assertEqual([(p["stage"], p["lineup"]) for p in d["played"]], [(101, ONE), (104, ONE), (105, TWO)])
        self.assertEqual(d["lines"][0]["segments"], [
            {"status": "covered", "lineup": ONE, "source": "stored", "first": 101, "last": 103, "unverified": [102]},
            {"status": "open", "lineup": None, "source": None, "first": 104, "last": 104, "unverified": []},
            {"status": "covered", "lineup": TWO, "source": "carried", "first": 105, "last": 105, "unverified": []}])
        self.assertEqual(d["lines"][0]["stages"][1], {"stage": 102, "number": 2, "played": "1a" * 8})

    def test_takes_what_cover_returns(self):
        stages = [101, 102, 103, 104, 105]
        wins = {101: {ONE: True}, 103: {ONE: True, TWO: True}, 104: {}}
        d = doc(cover(stages, wins, {}), [])
        self.assertEqual([s["status"] for s in d["lines"][0]["segments"]], ["covered", "open", "unknown"])

    def test_a_plan_of_nothing(self):
        self.assertEqual(push.plan_doc(INPUTS, [], [], [])["lines"], [])
        self.assertEqual(push.plan_doc(INPUTS, [line([], ())], [], [])["lines"][0]["segments"], [])

    def test_the_same_input_gives_the_same_file(self):
        self.assertEqual(json.dumps(doc()), json.dumps(doc()))

    def test_a_held_out_loss_and_error_stay_in_a_segment(self):
        for r in (0, None):
            self.assertEqual(doc(played=[pair(ONE, 101, held=(r,))])["played"][0]["held_out"][0]["result"], r)

    def test_a_lost_stage_is_in_no_segment_of_its_lineup(self):
        for r in (0, 2, None):  # a host error is never a win
            with self.assertRaisesRegex(ValueError, "did not win"):
                doc(played=[pair(ONE, 102, (1, r, 1))])

    def test_check_doc_refuses(self):
        def seg(i, **kw):
            return lambda d: d["lines"][0]["segments"][i].update(kw)

        def ln(**kw):
            return lambda d: d["lines"][0].update(kw)

        def first_pair(**kw):
            return lambda d: d["played"][0].update(kw)

        def battle(**kw):
            return lambda d: d["played"][0]["battles"][0].update(kw)

        bad = {
            "version": lambda d: d.update(version=2),
            "version true": lambda d: d.update(version=True),
            "change_cost": lambda d: d.update(change_cost=-1),
            "change_cost nan": lambda d: d.update(change_cost=float("nan")),
            "login": lambda d: d["inputs"].update(login_ms="1000"),
            "lineup id": lambda d: d["lineups"][0].update(artifact=ART + 1),
            "lineup twice": lambda d: d["lineups"].append(d["lineups"][0]),
            "lineup missing": lambda d: d["lineups"].pop(1),
            "units": lambda d: d["lineups"][0].update(units=[5]),
            "units none": lambda d: d["lineups"][0].update(units=None),
            "gap": lambda d: d["lines"][0]["segments"].pop(1),
            "end missing": lambda d: d["lines"][0]["segments"].pop(),
            "overlap": seg(0, last=104),
            "backwards": seg(2, last=101),
            "outside": seg(2, last=999),
            "status": seg(0, status="won"),
            "status list": seg(0, status=[]),
            "open with a lineup": seg(1, lineup=ONE),
            "covered by none": seg(0, lineup=None),
            "source": seg(0, source="guess"),
            "unverified end": seg(0, unverified=[103]),
            "segments": ln(segments=None),
            "seed held out": ln(held_out=[11]),
            "seed twice": ln(seeds=[11, 11]),
            "seeds text": ln(seeds="11"),
            "digest": lambda d: d["lines"][0]["stages"][0].update(played=None),
            "stage twice": lambda d: d["lines"].append(d["lines"][0]),
            "pair twice": lambda d: d["played"].append(d["played"][0]),
            "pair of no stage": first_pair(stage=999),
            "pair of no lineup": first_pair(lineup="push:0"),
            "stored": first_pair(stored={"result": 1}),
            "stored text": first_pair(stored={"result": 1, "damage": "5", "secs": 1}),
            "seed of no line": battle(seed=99),
            "seed played twice": battle(seed=12),
            "result": battle(result="1"),
            "time": battle(ms="41000"),
        }
        for name, change in bad.items():
            with self.subTest(name):
                d = copy.deepcopy(doc())
                change(d)
                with self.assertRaises(ValueError):
                    push.check_doc(d)

    def test_check_doc_refuses_a_number_that_is_not_finite_or_not_plausible(self):
        def battle(d):
            return d["played"][0]["battles"][0]
        big = 10 ** 400  # JSON holds it, a float does not
        for name, change in {
                "secs": lambda d, x: battle(d).update(secs=x), "ms": lambda d, x: battle(d).update(ms=x),
                "damage": lambda d, x: battle(d).update(damage=x),
                "stored secs": lambda d, x: d["played"][0]["stored"].update(secs=x),
                "stored damage": lambda d, x: d["played"][0]["stored"].update(damage=x),
                "change_cost": lambda d, x: d.update(change_cost=x), "uid": lambda d, x: d["inputs"].update(uid=x),
                "login": lambda d, x: d["inputs"].update(login_ms=x), "line": lambda d, x: d["lines"][0].update(line=x),
                "number": lambda d, x: d["lines"][0]["stages"][0].update(number=x)}.items():
            for x in (big, -big, float("inf"), float("nan")):
                with self.subTest(name, x=str(x)[:5]):
                    d = doc()
                    change(d, x)
                    with self.assertRaises(ValueError):
                        push.check_doc(json.loads(json.dumps(d)))
        for key, x in (("secs", -1), ("secs", 3601), ("ms", -1), ("ms", 3_600_001), ("damage", 2 ** 63)):
            with self.subTest(key, x=x):
                d = doc()
                battle(d)[key] = x
                with self.assertRaises(ValueError):
                    push.check_doc(d)
        d = doc(change_cost=1e30)  # a cost may be as large as a float
        battle(d).update(secs=90.5, ms=90500, damage=2 ** 63 - 1)
        self.assertIs(push.check_doc(d), d)

    def test_check_doc_refuses_a_missing_key_anywhere(self):
        def parts(d):
            ln = d["lines"][0]
            return [d, d["inputs"], ln, ln["stages"][0], ln["segments"][0], d["lineups"][0], d["played"][0],
                    d["played"][0]["battles"][0], d["played"][0]["stored"]]
        for i, part in enumerate(parts(doc())):
            for key in part:
                with self.subTest(part=i, key=key):
                    d = doc()
                    del parts(d)[i][key]
                    with self.assertRaises(ValueError):
                        push.check_doc(d)

    def test_check_doc_refuses_what_is_no_object(self):
        for x in (None, [], "x", 1, {}):
            with self.assertRaises(ValueError):
                push.check_doc(x)

    def test_a_refusal_names_no_id(self):
        with self.assertRaises(ValueError) as e:
            doc(played=[pair(ONE, 102, (0,))])
        self.assertNotRegex(str(e.exception), r"\d{3}")


class SharedTest(unittest.TestCase):
    """What the command and the site both read a plan with."""

    def test_runs_are_cut_where_the_numbers_are_not_consecutive(self):
        ids = [STAGE + i for i in (1, 2, 5, 6, 7, 8)]
        stages = list(zip(ids, (5, 6, 7, 9, 12, 13)))  # the numbers count, not the ids
        for first, last, want in ((ids[0], ids[5], [stages[:3], stages[3:4], stages[4:]]), (ids[0], ids[2], [stages[:3]]),
                                  (ids[1], ids[3], [stages[1:3], stages[3:4]]), (ids[3], ids[3], [stages[3:4]])):
            self.assertEqual(push.runs(push.Segment(ONE, first, last), stages), want)

    def test_covered_by_counts_a_stage_with_a_battle_on_every_seed(self):
        segments = [push.Segment(ONE, 101, 103), push.Segment(OPEN, 104, 104), push.Segment(TWO, 105, 105)]
        d = doc(segments, [pair(ONE, 101), pair(ONE, 102, (1, 1)), pair(TWO, 103), pair(ONE, 104)])
        self.assertEqual(push.covered_by(d), {101: ONE})  # 102: a seed is missing, 103: another lineup, 105: not played
        self.assertEqual(push.covered_by(doc()), {101: ONE, 105: TWO})
        self.assertEqual(push.covered_by(doc(played=[])), {})


if __name__ == "__main__":
    unittest.main()
