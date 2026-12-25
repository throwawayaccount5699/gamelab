"""OPT-69: the plan (`gamelab.upgrade.Planner`, `tools.upgrades plan`) and its check (`gamelab.upgrade_verify`) on invented
tables, prices and results. The gates of `Gates` come from the real `tools.levers` on the hand-made rules of
tests/test_levers.py. No game data, no battle."""
import ast
import contextlib
import copy
import io
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab import upgrade as up
from gamelab import upgrade_verify
from tests import test_levers as tl
from tools import upgrades
from tools.upgrade_records import NO_PET, NO_RULE

CAT, VES, MAT = 11, 12, 21  # made-up item ids
C, V, M, CUR = (1, CAT), (1, VES), (1, MAT), (1001, 7)
P1, P2, P3, P4, P5 = (("pet", n) for n in range(1, 6))
X, Y = ("artifact", 801), ("artifact", 802)
TODAY = {"uid": 1, "login_ms": 50, "pack_hash": "ab", "state": "s"}
STAMP = upgrades.stamp_of(TODAY)
PET_ROWS = {1: [1, CAT, 10], 2: [1, CAT, 10], 3: [1, CAT, 10], 4: [1, CAT, 5, 1, VES, 2], 5: [1, CAT, 20], 6: [1, CAT, 20],
            7: [1, CAT, 15, 1, VES, 3]}
AT = {P1: 3, P2: 0, P3: 0, P4: 0, P5: 0}


def tables(vestiges=(4, 46)):
    """Pets: three plain levels of 10, an advance (5 and 2 V), two of 20, an advance and cap (15 and 3 V). Artifact X (801)
    costs 5, 6, 7, 8 from level 1, Y (802) 8 for its one level."""
    return up.Tables(7, {1: (2, [1, CAT, 30], []), 2: (5, [1, CAT, 40, *CUR, 9], []), 3: (9, [1, CAT, 50], [])},
                     {10: [1, CAT, 20]}, {1: {n: ([1, VES, a], "true") for n, a in enumerate(vestiges, 1)}},
                     {c: dict(PET_ROWS) for c in range(1, 6)}, {c: {l: l in (4, 7) for l in PET_ROWS} for c in range(1, 6)},
                     {801: (5, [], [1, 5]), 802: (2, [], [1])},
                     {801: {1: [1, MAT, 1], 2: [1, MAT, 5], 3: [1, MAT, 6], 4: [1, MAT, 7], 5: [1, MAT, 8]},
                      802: {1: [1, MAT, 1], 2: [1, MAT, 8]}}, (2, 3))


def offers(tb, gates=None, unresolved=()):
    """`offer` over the tables; the state is {target: level}. `gates` {(target, level): gate}."""
    def offer(state, t):
        level = state[t] + 1
        table = tb.pet_costs[t[1]] if t[0] == "pet" else tb.artifact_costs[t[1]]
        if level not in table:
            return state, None
        bad = ["level has no cost row"] if (t, level) in unresolved else []
        return {**state, t: level}, up.Priced((gates or {}).get((t, level), "open"),
                                              {} if bad else dict(up.assets(table[level], "x")), bad)
    return offer


def front(name, *sources, kind="pet", top=None):
    return up.Front(name, kind, [up.Source(n, fresh, counts) for n, fresh, counts in sources], top)


ALL = [front(f"tower {t[1]}", ("trial", False, {t: 5}), top=t) for t in AT]  # every pet is fielded somewhere
ON_X = [front("stage lines", ("push", False, {X: 6}), ("winners", False, {X: 8, Y: 1}), kind="artifact", top=X)]


def row(target, to, flips=1, advanced=0):
    return {"target": target, "to": to, "flips": flips, "advanced": advanced}


def reach_of(at=0, today=0, earlier=0):
    return [{"kind": up.TOWER, "name": "tower 1", "tower": 1, "at": at, "today": today, "earlier": earlier, "stop": "x",
             "files": ["c"], "earlier_files": ["d"], "base": 0}]


def make(levels, held, tb=None, fronts=ALL, valued=(), gates=None, unresolved=(), reaches=(), resonance=None, points=0,
         clean=True):
    """(plan, plan file, what `verify` says). `clean`: assert that it finds nothing."""
    tb = tb or tables()
    login = up.Login(1, points, (1, 0), 8, {}, {t[1]: l for t, l in levels.items() if t[0] == "pet"},
                     {t[1]: l for t, l in levels.items() if t[0] == "artifact"})
    plan = upgrades.build_plan(tb, login, dict(levels), held, offers(tb, gates, unresolved), lambda c: c == "true",
                               list(reaches), valued, fronts, resonance)
    doc = json.loads(json.dumps(upgrades.plain(plan)))
    checked = check(doc, tb, login, held, confirmed(valued, levels))
    if clean:
        assert checked["fails"] == [], checked["fails"]
        assert checked["ok"] == checked["buys"] == checked["safe"] + checked["valued"]
    return plan, doc, checked


def confirmed(valued, levels):
    """The pairs of a `valued.json` that say what the rows `valued` say."""
    return [{"lever": f"{r['target'][0]}:{r['target'][1]}=+{r['to'] - levels[r['target']]}", "verdict": "confirmed", "advanced": 1}
            for r in valued if r["target"] in levels]


def check(doc, tb, login, held, pairs=()):
    return upgrade_verify.verify(doc, tb, login, {f"{k[0]}:{k[1]}": a for k, a in held.items()}, {8: [*CUR, 100], 10: [
        *CUR, 107]}, [8], pairs)


def login_at(levels, points=0):
    return up.Login(1, points, (1, 0), 8, {}, {t[1]: l for t, l in levels.items() if t[0] == "pet"},
                    {t[1]: l for t, l in levels.items() if t[0] == "artifact"})


def text(plan, checked, notes=(), fronts=ALL):
    return "\n".join(upgrades.plan_lines(plan, checked, notes, fronts, lambda f: "none", lambda t: f"{t[0]} {t[1]}",
                                         lambda k: f"m{k[1]}", 9))


def ends(plan):
    return {t: l for t, l in plan["after"].items() if l != plan["levels"][t]}


def runs(plan, kind="pet"):
    return next(r["runs"][kind] for r in plan["rounds"] if r["runs"])


def spend(held_cat, held_ves=0):
    return {C: held_cat, V: held_ves}


class Pets(unittest.TestCase):
    """Table A: a chain from 0 needs 90 and 5 V, from 3 it needs 60 and 5 V."""

    def test_two_runs_are_safe_and_the_trade_is_said(self):
        plan, _, checked = make(AT, spend(160, 2))
        self.assertEqual((runs(plan)["k"], runs(plan)["n"], runs(plan)["any"], runs(plan)["pick"]), (2, 4, True, [P2, P3]))
        # one level on each of the two pets left: 80 are held then, and each of their chains needs 80
        self.assertEqual(ends(plan), {P2: 3, P3: 3, P4: 1, P5: 1})
        self.assertIn(P1, [e["target"] for e in plan["held_back"]])
        out = text(plan, checked)
        self.assertTrue(out.startswith("upgrade plan: 8 of 8 steps inside their gate and balance; 8 of 8 leave every "
                                       "contender's whole chain as payable as before; safe runs 2 of 4\n"))
        self.assertIn("safe now: any 2 of the 4 runs pet 2 0 -> 3, pet 3 0 -> 3, pet 4 0 -> 3, pet 5 0 -> 3; the tool's pick: "
                      "pet 2, then pet 3", out)
        self.assertIn("Buying all 4 now would leave 40 m11, 20 short of the 60 that takes one of them to level 7; 2 of them "
                      "can be bought and every one can still reach level 7.", out)
        self.assertIn("pet 1 3 -> 4 (advance): m12 2, m11 5", out)
        self.assertIn("a value round decides (`python -m tools.upgrades value --plan`): pet 1 +1 +3 +4;", out)

    def test_no_vestige_held_changes_no_buy(self):
        plan, _, _ = make(AT, spend(160, 0))
        self.assertEqual((ends(plan), runs(plan)["k"]), ({P2: 3, P3: 3, P4: 1, P5: 1}, 2))
        self.assertEqual({e["target"]: e["short"] for e in plan["blocked"]}[P1], {V: 2})

    def test_a_covered_resonance_step_is_counted_first(self):
        raised = lambda state, to: (state, up.Priced("open", {CUR: 7}, []))  # noqa: E731
        plan, _, _ = make(AT, spend(160, 2) | {CUR: 7}, resonance=raised)
        self.assertEqual((plan["timeline"][0]["kind"], runs(plan)["k"], "trade" in runs(plan)), ("resonance", 4, False))
        self.assertEqual(ends(plan), {P2: 3, P3: 3, P4: 3, P5: 3})

    def test_a_resonance_row_that_needs_saving_is_named_not_counted(self):
        for price, why in ((up.Priced("open", {CUR: 7}, []), "needs saving"), (up.Priced("locked (cap)", {}, []), "locked (cap)")):
            tb = tables()
            tb.points = {}
            plan, _, checked = make(AT, spend(160, 2) | {CUR: 6}, tb=tb, resonance=lambda state, to: (state, price))
            self.assertEqual((plan["timeline"][0]["kind"], runs(plan)["k"]), ("buy", 2))
            self.assertIn(f"the next row that would cover it: resonance level 10 (+2): 20; not counted: {why}",
                          text(plan, checked))

    def test_a_balance_below_the_dearest_chain_buys_nothing(self):
        plan, _, checked = make(AT, spend(80, 2))
        self.assertEqual((plan["timeline"], runs(plan)["k"]), ([], 0))
        out = text(plan, checked)
        self.assertIn("safe now: none of the 4 runs", out)
        self.assertIn("the balance is 10 short of the dearest whole chain already, so none of them can be bought", out)

    def test_wins_of_an_earlier_login_are_named_not_counted(self):
        plan, _, checked = make(AT, spend(160, 2), reaches=reach_of(earlier=1))
        self.assertEqual((ends(plan), plan["floors"]), ({P2: 3, P3: 3, P4: 1, P5: 1}, 0))
        self.assertIn("m12 for that chain: 2 of 5 held; wins of an earlier login would pay 4 (not counted)", text(plan, checked))

    def test_a_phase_lock_ends_a_chain_and_the_runs_are_counted_again(self):
        for gate in ("locked (phase 2)", "not evaluated (Other())"):
            plan, _, checked = make(AT, spend(160, 2), gates={(P3, 4): gate})
            self.assertEqual((plan["rounds"][0]["caps"][P3], runs(plan)["k"], runs(plan)["n"]), (3, 3, 4))
            # not any three: with P3 among them the one left out still needs 90 and 70 are left
            self.assertEqual((runs(plan)["any"], runs(plan)["pick"]), (False, [P2, P4, P5]))
            out = text(plan, checked)
            self.assertIn("safe now: 3 of the 4 runs", out)
            self.assertIn(gate, out)

    def test_a_decided_pet_goes_as_far_as_the_balance_pays(self):
        plan, _, checked = make({**AT, P5: 0}, spend(160, 5), valued=[row(P5, 7)])
        self.assertEqual((ends(plan)[P5], plan["order"]["pet"], checked["valued"], plan["pending"]), (7, [P5], 7, []))

    def test_a_confirmed_lever_that_is_not_covered_whole_is_not_bought_in_part(self):
        plan, _, checked = make(AT, spend(160, 2), valued=[row(P5, 7)])
        self.assertEqual((plan["order"]["pet"], checked["valued"]), ([], 0))
        self.assertEqual(ends(plan), ends(make(AT, spend(160, 2))[0]))  # as without it: every level passed the ordinary test
        self.assertEqual(plan["pending"], [{"target": P5, "to": 7, "short": {V: 3}, "why": "short", "behind": None}])
        self.assertIn("confirmed by a value round, not bought as such: pet 5 1 -> 7: it still needs m12 3", text(plan, checked))

    def test_a_shorter_confirmed_lever_is_bought_when_the_deeper_one_is_not_covered(self):
        plan, _, checked = make(AT, spend(95, 2), valued=[row(P5, 7, 2, 9), row(P2, 3, 1, 5), row(P5, 3, 1, 1)])
        self.assertEqual(([s["to"] for s in plan["timeline"] if s["valued"]], ends(plan)[P5], checked["valued"]), ([1, 2, 3], 3, 3))
        self.assertFalse([s for s in plan["timeline"] if s["valued"] and s["target"] == P2])  # behind it, and it would spend from it
        self.assertEqual([p["to"] for p in plan["pending"] if p["target"] == P5], [7])
        self.assertEqual(next(p for p in plan["pending"] if p["target"] == P2), {  # payable, and it says whom it waits for
            "target": P2, "to": 3, "short": {}, "why": "waits", "behind": P5})
        self.assertIn("pet 2 0 -> 3: it is covered, but would spend what a better one needs: pet 5", text(plan, checked))

    def test_a_row_behind_one_that_is_not_covered_does_not_decide_the_family(self):
        plan, _, checked = make(AT, spend(160, 2), valued=[row(P5, 7, 2, 9), row(P2, 4, 1, 5)])
        self.assertEqual((plan["order"]["pet"], checked["valued"]), ([], 0))
        self.assertEqual(ends(plan), ends(make(AT, spend(160, 2))[0]))
        plan = make(AT, spend(160, 2), valued=[row(P2, 4, 1, 5), row(P5, 7, 1, 1)])[0]  # the other way round it does
        self.assertEqual(plan["order"]["pet"], [P2])
        plan = make(AT, spend(160, 2), valued=[row(P5, 4, 2, 9), row(P2, 4, 1, 5)])[0]  # what the first leaves does not pay it
        self.assertEqual(plan["order"]["pet"], [P5])

    def test_a_confirmed_lever_past_the_end_of_its_chain_is_not_bought_in_part(self):
        plan, _, checked = make(AT, spend(160, 9), valued=[row(P5, 4)], gates={(P5, 4): "locked (phase 2)"})
        self.assertEqual((checked["valued"], plan["order"]["pet"], plan["pending"][0]["why"]), (0, [], "locked (phase 2)"))

    def test_holdings_pay_everything(self):
        plan, _, _ = make(AT, spend(1000, 100))
        self.assertEqual((set(plan["after"].values()), plan["held_back"], plan["blocked"]), ({7}, [], []))

    def test_a_balance_equal_to_the_cost(self):
        one = [front("t", ("trial", True, {P1: 5}), top=P1)]
        self.assertEqual(ends(make({P1: 3}, spend(5, 2), fronts=one)[0]), {P1: 4})
        plan = make({P1: 3}, spend(4, 2), fronts=one)[0]
        self.assertEqual((ends(plan), plan["blocked"][0]["short"]), ({}, {C: 1}))

    def test_an_unresolved_cost_ends_the_chain(self):
        plan, _, _ = make({P1: 3, P2: 3}, spend(1000, 100), unresolved=[(P1, 4)])
        self.assertEqual(ends(plan), {P2: 7})
        self.assertEqual(plan["blocked"][0]["why"], "unresolved cost: level has no cost row")

    def test_a_chain_ends_where_the_season_pays_no_more_of_a_co_material(self):
        plan, _, _ = make({P1: 3}, spend(1000, 2), tb=tables(vestiges=(2,)))
        self.assertEqual((plan["rounds"][0]["caps"][P1], ends(plan)), (6, {P1: 6}))
        self.assertEqual(make({P1: 3}, spend(1000, 2), tb=tables(vestiges=(3,)))[0]["rounds"][0]["caps"][P1], 7)

    def test_the_order_is_own_teams_then_today_then_the_lowest_id(self):
        fr = [front("a", ("w", False, {P4: 9}), top=P4), front("b", ("t", False, {P2: 5})), front("c", ("t", True, {P3: 5})),
              front("d", ("t", False, {P5: 5}))]
        plan, _, _ = make({t: 0 for t in (P2, P3, P4, P5)}, spend(125, 2), fronts=fr)
        self.assertEqual((plan["fielded"]["pet"], runs(plan)["pick"]), ([P4, P3, P2, P5], [P4]))

    def test_no_sources_read_keeps_every_chain_open(self):
        plan, _, checked = make(AT, spend(160, 2), fronts=None)
        self.assertEqual((runs(plan)["k"], plan["why"]["pet"]), (2, up.NOT_READ))
        self.assertIn("pets: undecided (own sources not read); 5 contenders", text(plan, checked, fronts=None))


class Deciding(unittest.TestCase):
    def test_unanimous_sources_buy_the_fielded_artifact_level_by_level(self):
        plan, _, checked = make({X: 1, Y: 1}, {M: 14}, fronts=ON_X)
        self.assertEqual((ends(plan), plan["why"]["artifact"]), ({X: 3}, up.AGREE_EARLIER))
        self.assertEqual([(e["target"], e["short"]) for e in plan["blocked"]], [(X, {M: 4})])
        out = text(plan, checked, fronts=ON_X)
        self.assertIn("decided, every source agrees, own teams from an earlier login; the contender: artifact 801 1 to 5", out)
        self.assertIn("artifact 802; the material is held for artifact 801", out)

    def test_the_label_says_whether_the_own_sources_are_of_today(self):
        fr = [front("s", ("push", True, {X: 6}), kind="artifact", top=X)]
        self.assertEqual(up.decide("artifact", fr).why, up.AGREE_NOW)
        self.assertEqual(up.decide("artifact", fr + ON_X).why, up.AGREE_EARLIER)

    def test_one_source_naming_another_or_other_records_leave_it_undecided(self):
        other = [front("t", ("trial", True, {Y: 3}), kind="artifact", top=Y)]
        self.assertEqual((up.decide("artifact", ON_X + other).order, up.decide("artifact", ON_X + other).why), ([], up.SEVERAL))
        records = [ON_X[0]._replace(top=Y)]
        self.assertEqual((up.decide("artifact", records).order, up.decide("artifact", records).why), ([], up.NOT_RECORDS))
        plan, _, _ = make({X: 1, Y: 1}, {M: 14}, fronts=ON_X + other)
        # both contend: X's first level leaves the 8 that Y needs, the second does not
        self.assertEqual((ends(plan), [e["target"] for e in plan["held_back"]]), ({X: 2}, [X, Y]))

    def test_a_source_without_a_pet_names_none(self):
        self.assertIsNone(up.named(up.Source("push", True, {None: 7})))
        self.assertEqual(up.named(up.Source("w", True, {None: 9, P5: 4})), P5)
        self.assertIsNone(up.named(up.Source("w", True, {P5: 4, P1: 4})))
        self.assertIsNone(up.named(up.Source("w", True, {"none": 9, "not named": 4, X: 3})))
        self.assertEqual(up.decide("pet", [front("line", ("push", True, {None: 7}))]).why, up.NO_SOURCE)

    def test_a_valued_plain_run_is_bought_first_and_does_not_decide(self):
        plan, _, checked = make(AT, spend(95, 0), valued=[row(P3, 3)])
        self.assertEqual((ends(plan), plan["order"]["pet"]), ({P3: 3}, []))  # it takes 30 from chains that need 90
        self.assertEqual((checked["valued"], checked["safe"]), (3, 0))
        self.assertIn("; 3 valued, not tested", text(plan, checked))

    def test_past_its_valued_row_a_level_is_tested_again(self):
        plan, _, checked = make(AT, spend(160, 2), valued=[row(P5, 4)])
        self.assertEqual((ends(plan)[P5], checked["valued"]), (6, 4))
        self.assertEqual([s["valued"] for s in plan["timeline"] if s["target"] == P5], [True] * 4 + [False] * 2)

    def test_a_confirmed_row_that_is_locked_does_not_hide_the_next(self):
        rows = [row(P2, 4, 3), row(P3, 3)]
        plan, _, checked = make({P2: 3, P3: 0}, spend(40, 9), valued=rows, gates={(P2, 4): "locked (phase 2)"})
        self.assertEqual((ends(plan), checked["valued"]), ({P3: 4}, 3))  # its last level is safe, not valued
        short = make({P2: 3, P3: 0}, spend(40, 0), valued=rows)[0]  # a row the balance does not pay still comes first
        self.assertFalse(any(s["valued"] for s in short["timeline"]))

    def test_levels_past_a_confirmed_row_of_a_pet_no_team_fields(self):
        fronts = [front("t", ("trial", True, {P1: 5}), top=P1)]
        plan, _, checked = make({P1: 3, P5: 0}, spend(160, 2), fronts=fronts, valued=[row(P5, 4)])
        self.assertEqual((ends(plan)[P5], checked["valued"]), (6, 4))

    def test_a_fielded_artifact_without_levels_is_named_and_decides_nothing(self):
        other = ("artifact", 77)
        fronts = [front("s", ("push", False, {other: 6}), kind="artifact", top=other)]
        plan, doc, checked = make({X: 1, Y: 1}, {M: 14}, fronts=fronts)
        self.assertEqual((plan["fielded"]["artifact"], plan["order"]["artifact"], plan["why"]["artifact"]), ([], [], up.NO_LEVELS))
        self.assertIn("own teams field artifact 77, with no levels to buy this season", text(plan, checked, fronts=fronts))
        self.assertIn("artifact", doc["rounds"][0]["runs"])

    def test_what_the_artifact_steps_close_off(self):
        for held, short, without in ((14, 5, 0), (13, 6, 0), (11, 8, 0), (7, 6, 1)):
            tb = tables()
            tb.artifacts[802] = (2, [], [1, 2])
            plan, _, checked = make({X: 1, Y: 1}, {M: held}, tb=tb, fronts=ON_X)
            e = plan["set_back"]
            self.assertEqual((e["target"], e["to"], e["need"], e["short"], e["without"]), (Y, 2, 8, short, without))
        self.assertIn("close off artifact 802 1 -> 2, the nearest other skill level: it needs m21 8, short 6 after them, "
                      "1 without them", text(plan, checked, fronts=ON_X))
        self.assertIsNone(make({X: 1, Y: 1}, {M: 34}, tb=tb, fronts=ON_X)[0]["set_back"])

    def test_valued_order(self):
        rows = [row(P1, 4, 1, 9), row(P2, 4, 2, 1), row(P4, 4, 1, 9), row(P3, 4, 1, 9), row(P5, 4, 1, 10)]
        got = up.valued_order(rows, lambda r: (2,) if r["target"] == P1 else (1,))
        self.assertEqual([r["target"] for r in got], [P2, P5, P3, P4, P1])

    def test_value_levers_follow_the_trade(self):
        pet = lambda level: upgrades.value_levers(("pet", 1), level, {6, 9, 14}, 14, level)  # noqa: E731
        self.assertEqual((pet(2), pet(5), pet(9)), ([3, 4, 6, 12], [1, 3, 9], [4, 5]))
        self.assertEqual(upgrades.value_levers(X, 3, {3, 8}, 8, 4), [1, 5])


class Verify(unittest.TestCase):
    def case(self):
        plan, doc, _ = make(AT, spend(160, 2))
        return copy.deepcopy(doc)

    def fails(self, doc, levels=AT, held=None, points=0):
        return check(doc, tables(), login_at(levels, points), held or spend(160, 2))["fails"]

    @staticmethod
    def step(t, to, cost):
        return {"kind": "buy", "target": t, "to": to, "cost": cost, "why": "safe", "advance": False, "valued": False}

    def test_a_third_run_is_refused_with_the_contender_and_the_amount(self):
        doc = self.case()
        doc["timeline"] = [self.step(f"pet:{t}", n, {"1:11": 10}) for t in (2, 3, 4) for n in (1, 2, 3)]
        got = self.fails(doc)
        self.assertIn("step 9: pet:4 to 3 leaves pet:5 short 20 of 1:11", got)
        self.assertFalse([x for x in got if x.startswith(("step 7", "step 6"))])

    def test_another_number_of_safe_runs_is_refused(self):
        doc = self.case()
        doc["rounds"][0]["runs"]["pet"]["k"] = 1
        self.assertIn("round at step 1, pets: the file says 1 of 4 runs are safe, found 2 of 4", self.fails(doc))

    def test_a_missing_count_of_runs_is_refused(self):
        doc = self.case()
        doc["rounds"][0]["runs"] = {}
        got = self.fails(doc)
        self.assertIn("step 1: pet:2 is bought in an undecided family, and its round has no count of safe runs", got)
        self.assertIn("pets: undecided, and no round has a count of safe runs", got)

    def test_a_valued_flag_needs_a_confirmed_row(self):
        plan, doc, _ = make(AT, spend(95, 0), valued=[row(P3, 3)])
        login, held = login_at(AT), spend(95, 0)
        said = "step 1: pet:3 to 1 is marked valued, and no confirmed row of valued.json reaches it"
        for pairs in ((), [{"lever": "pet:3=+3", "verdict": "weak"}], [{"lever": "pet:2=+3", "verdict": "confirmed", "advanced": 1}]):
            self.assertIn(said, check(doc, tables(), login, held, pairs)["fails"])
        short = check(doc, tables(), login, held, [{"lever": "pet:3=+2", "verdict": "confirmed", "advanced": 1}])["fails"]
        self.assertEqual([x for x in short if "reaches it" in x], [said.replace("step 1", "step 3").replace("to 1", "to 3")])

    def test_a_part_of_a_confirmed_lever_is_refused(self):
        _, doc, _ = make(AT, spend(95, 0), valued=[row(P3, 3)])
        pairs = [{"lever": "pet:3=+4", "verdict": "confirmed", "advanced": 1}]
        self.assertIn("step 1: pet:3 to 1 is marked valued, and the steps stop at 3, a part of the confirmed lever",
                      check(doc, tables(), login_at(AT), spend(95, 0), pairs)["fails"])

    def test_a_confirmed_row_that_advances_nothing_is_no_reason(self):
        _, doc, _ = make(AT, spend(95, 0), valued=[row(P3, 3)])
        pairs = [{"lever": "pet:3=+3", "verdict": "confirmed", "advanced": 0}]
        self.assertIn("step 1: pet:3 to 1 is marked valued, and no confirmed row of valued.json reaches it",
                      check(doc, tables(), login_at(AT), spend(95, 0), pairs)["fails"])

    def test_a_target_no_team_fields_is_refused(self):
        _, doc, _ = make({X: 1, Y: 1}, {M: 14}, fronts=ON_X)
        doc["timeline"] = [self.step("artifact:802", 2, {"1:21": 8})]
        got = self.fails(doc, {X: 1, Y: 1}, {M: 14})
        self.assertIn("step 1: artifact:802 is fielded by no own team, and artifact:801 is below its cap", got)

    def test_a_file_without_the_claim_fails_at_the_first_buy_that_needs_it(self):
        _, doc, _ = make({P1: 0}, spend(5, 0), points=2)
        self.assertEqual((doc["timeline"][0]["kind"], doc["timeline"][0]["pays"]), ("claim", {"1:11": 30}))
        self.assertEqual(self.fails(doc, {P1: 0}, spend(5, 0), 2), [])
        del doc["timeline"][0]
        self.assertEqual(self.fails(doc, {P1: 0}, spend(5, 0), 2), ["step 1: it is not covered: 1:11 short 5"])

    def test_wrong_cost_level_pay_and_shortfall_are_refused(self):
        doc = self.case()
        doc["timeline"][0]["cost"] = {"1:11": 9}
        self.assertEqual(self.fails(doc), ["step 1: its cost is not the raw row's"])
        doc = self.case()
        doc["timeline"][0]["to"] = 2
        self.assertEqual(self.fails(doc), ["step 1: pet:2 is at 0, not one below 2"])
        _, doc, _ = make({P1: 3}, spend(5, 0))
        doc["blocked"][0]["short"] = {"1:12": 1}
        self.assertIn("blocked pet:1: short {'1:12': 2} by the raw row", self.fails(doc, {P1: 3}, spend(5, 0))[0])
        _, doc, _ = make({P1: 0}, spend(5, 0), points=5)
        self.assertEqual(doc["timeline"][0]["pays"], {"1:11": 70, "1001:7": 9})  # a currency counts too
        doc["timeline"][0]["pays"]["1:11"] = 71
        self.assertIn("by the raw rows", self.fails(doc, {P1: 0}, spend(5, 0), 5)[0])

    def test_a_resonance_step_is_priced_from_the_raw_rows(self):
        raised = lambda state, to: (state, up.Priced("open", {CUR: 7}, []))  # noqa: E731
        held = spend(160, 2) | {CUR: 7}
        _, doc, _ = make(AT, held, resonance=raised)
        doc["timeline"][0]["cost"] = {"1001:7": 6}
        self.assertIn("the resonance step costs", self.fails(doc, held=held)[0])

    def test_it_shares_nothing_with_the_planner(self):
        tree = ast.parse(Path(upgrade_verify.__file__).read_text(encoding="utf-8"))
        self.assertEqual([n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))], [])


class Gates(unittest.TestCase):
    """The real gates of tools.levers on hand-made rules: phases of 10 levels, phase 3 from season phase 2 on."""

    def plan(self, pets, season_phase=2, limit=12, held=10**6):
        rules = tl.make_rules(pet_phases={(c, p): (limit, cond) for c in (1, 2) for p, cond in (
            (1, "true"), (2, "true"), (3, "ed.ConditionX.IsSeasonPhase(2)"))})
        tb = up.Tables(7, {}, {}, {}, {c: {l: [1001, 5, l] for l in range(1, 31)} for c in (1, 2)},
                       {c: {l: l % 10 == 0 for l in range(1, 31)} for c in (1, 2)}, {}, {})
        state = (tl.make_data(pets=tuple(pets.items())), tl.make_ctx(season_phase=season_phase), tl.make_roster())
        login = up.Login(1, pets=pets)
        plan = upgrades.build_plan(tb, login, state, {(1001, 5): held}, upgrades.offerer(rules), lambda c: True, [])
        doc = json.loads(json.dumps(upgrades.plain(plan)))
        self.assertEqual(upgrade_verify.verify(doc, tb, login, {"1001:5": held})["fails"], [])
        again = lambda doc, rules=rules: upgrades.recheck_gates(doc, state, rules, tb, login, {(1001, 5): held}, lambda c: True)  # noqa: E731,E501
        self.assertEqual(again(doc), [])
        return plan, doc, again, rules

    def test_gap_lock_raises_the_lowest_pet_first(self):
        plan = self.plan({1: 20, 2: 8})[0]
        self.assertEqual((plan["rounds"][0]["caps"][P1], plan["after"]), (20, {P1: 30, P2: 30}))
        first = next(n for n, s in enumerate(plan["timeline"]) if s["target"] == P1)
        self.assertGreaterEqual(max(s["to"] for s in plan["timeline"][:first]), 9)

    def test_gap_lock_that_the_balance_cannot_lift_says_locked(self):
        plan = self.plan({1: 20, 2: 8}, held=5)[0]
        self.assertEqual(plan["timeline"], [])
        self.assertIn("locked (step to level 21: gap limit 12 reached (12 above the lowest pet)", plan["blocked"][0]["why"])

    def test_phase_lock_is_listed(self):
        for phase, said in ((1, "locked (step to level 21: phase 3 is not unlocked"), (None, "not evaluated")):
            plan = self.plan({1: 20, 2: 20}, season_phase=phase)[0]
            self.assertEqual(plan["timeline"], [])
            self.assertIn(said, plan["blocked"][0]["why"])

    def test_the_file_is_applied_again(self):
        _, doc, again, rules = self.plan({1: 20, 2: 8})
        bad = copy.deepcopy(doc)
        bad["timeline"][0]["cost"] = {"1001:5": 1}
        bad["rounds"][0]["caps"]["pet:1"] = 30
        got = again(bad)
        self.assertEqual([n for n, _ in got], [None, 0])
        self.assertIn("the chain of pet:1 ends at 20, the file says 30", got[0][1])
        locked = tl.make_rules(pet_phases={k: (12, "ed.ConditionX.IsSeasonPhase(9)") for k in rules.pet_phases})
        self.assertTrue(any(n is not None and "locked" in t for n, t in again(doc, locked)))

    def test_a_chain_that_ends_too_soon_is_refused(self):
        _, doc, again, _ = self.plan({1: 20, 2: 20})
        doc["rounds"][0]["caps"]["pet:2"] -= 1
        self.assertEqual([t for _, t in again(doc)], ["round at step 1: the chain of pet:2 ends at 30, the file says 29"])

    def test_a_chain_ends_by_the_income_that_is_still_open(self):
        """An advance to 10 costs a co-material: 2 held and 3 from an open floor pay it, a locked floor does not."""
        rules = tl.make_rules()
        tb = up.Tables(7, {}, {}, {1: {1: ([1, VES, 3], "open")}},
                       {1: {l: [1, CAT, 1] + ([1, VES, 5] if l == 10 else []) for l in range(1, 13)}},
                       {1: {l: l == 10 for l in range(1, 13)}}, {}, {})
        state, login = (tl.make_data(pets=((1, 8),)), tl.make_ctx(), tl.make_roster()), up.Login(1, pets={1: 8})
        doc = lambda cap: {"timeline": [], "rounds": [{"at": 0, "caps": {"pet:1": cap}}]}  # noqa: E731
        end = lambda cap, open_: upgrades.recheck_gates(doc(cap), state, rules, tb, login, {V: 2, C: 0}, lambda c: open_)  # noqa: E731,E501
        self.assertEqual((end(12, True), end(9, False)), ([], []))
        self.assertIn("ends at 12, the file says 9", end(9, True)[0][1])
        self.assertIn("ends at 9, the file says 12", end(12, False)[0][1])

    def test_a_level_without_a_cost_row_is_unresolved(self):
        rules = tl.make_rules()
        rules.pet_levels[1][11] = (2, [])
        state = (tl.make_data(pets=((1, 10), (2, 10))), tl.make_ctx(), {})
        p = upgrades.offerer(rules)(state, P1)[1]
        self.assertEqual(p.unresolved, ["level 11 has no cost row"])

    def test_artifact_levels_add_up_to_the_last(self):
        offer, t = upgrades.offerer(tl.make_rules()), ("artifact", 30)
        state = (tl.make_data(), tl.make_ctx(fairies={30: 1}), {})
        for _ in range(3):
            state, p = offer(state, t)
            self.assertEqual((p.gate, p.cost), ("open", {(1001, 9): 1}))
        self.assertIsNone(offer(state, t)[1])

    def test_resonance_is_priced_by_the_lever_and_by_the_raw_rows(self):
        rules = tl.make_rules()
        state = (tl.make_data(), tl.make_ctx(), tl.make_roster())
        after, p = upgrades.raise_resonance(rules, state, 702)
        self.assertEqual((p.gate, p.cost, after[1].knight_ep), ("open", {CUR: 5 * (701 + 702)}, 702))
        tb = tables()
        tb.resonance = {702: [1, CAT, 20]}
        login = up.Login(1, resonance=700, pets={1: 0})
        held = {C: 0, CUR: 10**7}
        plan = upgrades.build_plan(tb, login, {P1: 0}, held, offers(tb), lambda c: True, [], (), None,
                                   lambda st, to: (st, upgrades.raise_resonance(rules, state, to)[1]))
        doc = json.loads(json.dumps(upgrades.plain(plan)))
        self.assertEqual([s["kind"] for s in doc["timeline"]], ["resonance", "buy", "buy"])
        self.assertEqual(upgrade_verify.verify(doc, tb, login, {"1:11": 0, "1001:7": 10**7}, rules.ep_total,
                                               [700] * 5)["fails"], [])

    def test_floor_gate_reads_the_active_days(self):
        lua = NS(eval=lambda src: lambda season: 86400 * 10)
        gate = upgrades.floor_gate({"lua": lua, "now": 86400 * 12, "phase": 1}, 7)
        self.assertEqual([gate("true"), gate("ed.ConditionX.EpActiveDays()>=3"), gate("ed.ConditionX.EpActiveDays()>=4"),
                          gate("ed.ConditionX.IsSeasonPhase(2)"), gate("Other()")], [True, True, False, False, None])
        gate = upgrades.floor_gate({"lua": NS(eval=lambda src: lambda season: 0), "now": 1, "phase": None}, 7)
        self.assertEqual([gate("ed.ConditionX.EpActiveDays()>=1"), gate("ed.ConditionX.IsSeasonPhase(2)")], [None, None])


def result(name, stage, wins, login_ms=50, seeds=3, **inputs):
    r = {"team": [1, 2], "wins": wins, "seeds": seeds, "damage": 5}
    return {"file": name, "stage": stage, "doc": {"ranking": [r], "placed": [], "artifacts": []},
            "inputs": {"account": {"uid": 1, "state": "s", "login_ms": login_ms}, "pack_hash": "ab",
                       "seed_list": list(range(seeds)), "buff": {"id": None, "level": None, "mode": "none"}, **inputs}}


CTX = {"uid": 1, "unlabelled": None, "today": TODAY}


class Income(unittest.TestCase):
    def test_reach_ends_at_a_gap_a_loss_and_an_earlier_login(self):
        W, S, L = (True, True, "f"), (True, False, "f"), (False, True, "f")
        def ends(got, last=9, **kw):
            r = up.reach(3, last, got, **kw)
            return r["today"], r["earlier"], r["stop"]
        self.assertEqual(ends({4: W, 5: W, 7: W}), (5, 5, "no result"))
        self.assertEqual(ends({4: W, 5: S, 6: W, 7: L}), (4, 6, "earlier login, needs a fresh run"))
        self.assertEqual(ends({4: L}), (3, 3, "lost"))
        self.assertEqual(ends({4: W, 5: W}, last=5), (5, 5, "end"))
        self.assertEqual(ends({4: W, 5: W}, is_open=lambda n: n < 5), (4, 4, "locked"))
        self.assertEqual(ends({}), (3, 3, "no result"))

    def test_tower_files_need_every_seed_and_todays_inputs(self):
        name = "legend-trial-2026-01-{}-t1-f{}.json".format
        got, dates = upgrades.tower_proofs([
            result(name("02", 5), 900, 3), result(name("02", 6), 901, 2), result(name("01", 7), 902, 3, login_ms=40),
            result(name("02", 8), 903, 3, what_if=["x"]), result("other.json", 904, 3)], CTX)
        self.assertEqual({f: v[:2] for f, v in got[1].items()}, {5: (True, True), 6: (False, True), 7: (True, False)})
        self.assertEqual(dates, {"2026-01-02": True, "2026-01-01": False})

    def test_a_result_of_today_overrules_an_earlier_win(self):
        got = upgrades.proofs([result("a", 5, 3, login_ms=40), result("b", 5, 0)], lambda e: e["stage"],
                              lambda e: e["doc"]["ranking"][0]["wins"], CTX, lambda s: (None, None, "none"))
        self.assertEqual(got, {5: (False, True, "b")})

    def test_wins_of_today_pay_for_the_buys_behind_them(self):
        lines = [{"kind": up.POINTS, "name": "line", "tower": None, "at": 100, "today": 105, "earlier": 109, "stop": "x",
                  "files": ["a"], "earlier_files": ["b"], "base": 90}]
        one = [front("t", ("trial", True, {P1: 5}), top=P1)]
        plan, _, checked = make({P1: 3}, {}, fronts=one, reaches=lines + reach_of(today=1, earlier=2))
        self.assertEqual([s["kind"] for s in plan["timeline"]][:2], ["play", "play"])
        self.assertEqual([s["pays"] for s in plan["timeline"][:2]], [{C: 70, CUR: 9}, {V: 4}])
        self.assertEqual((plan["stages"], plan["floors"], ends(plan)), (5, 1, {P1: 6}))
        self.assertIn("1. play line 11 to 15: pays m11 70; won on today's inputs (1 files)", text(plan, checked))
        self.assertIn("not counted, earlier login or pack, needs a fresh run: line 16 to 19: would pay m11 50", text(plan, checked))

    def test_no_win_of_today_is_no_income(self):
        plan, _, checked = make({P1: 3}, {}, reaches=reach_of(earlier=2))
        self.assertEqual((plan["timeline"], plan["stages"], plan["floors"]), ([], 0, 0))
        out = text(plan, checked)
        self.assertIn("income counted: 0 stages and 0 floors on today's inputs", out)
        self.assertIn("reach is not known on today's inputs", out)
        self.assertIn("nearest tower 1 floor 1 (+1, open): 4, won on an earlier login or pack, needs a fresh run", out)

    def test_unclaimed_rewards_come_first_and_cost_nothing(self):
        plan, _, checked = make({P1: 0}, spend(0), points=5)
        self.assertEqual(plan["timeline"][0], {"kind": "claim", "rows": [1, 2], "pays": {C: 70, CUR: 9}})
        self.assertEqual(ends(plan), {P1: 3})
        self.assertIn("1. claim it: 2 stage point rewards reached and not claimed; costs nothing, pays m11 70", text(plan, checked))


def used(teams):
    return {"teams": teams, "levels": [1, 2, 3], "no_level": 0}


POPULAR = {"own": {
    "own push plan (the newest login and this pack)": {"teams": 6, "pets": {NO_PET: 2, NO_RULE: 4}, "artifacts": {"801": 6}},
    "own saved winners ahead on 2 lines (3 of today's inputs)": {"teams": 3, "pets": {"One": 3}, "artifacts": {"801": 2, "5": 1}},
    "own Legend Trial winners (2026-01-02, 4 floors read)": {"teams": 4, "pets": {"One": 3, "Two": 1},
                                                             "artifacts": {"none": 4}}}, "modes": {
        "stages": {"teams": 10, "with_pet": 10, "pets": {"Two": used(9), "One": used(1)},
                   "artifacts": {"801": used(2), "5": used(1)}},
        "Legend Trial": {"teams": 1, "with_pet": 1, "pets": {"One": used(1)}, "artifacts": {}}},
    "artifact_names": {"801": "X", "5": "X"}}


class Files(unittest.TestCase):
    def test_fronts_of_the_counts(self):
        fr = upgrades.fronts_of(POPULAR, lambda d: d == "2026-01-02", "line", [1, 2, 3], {"One": 1, "Two": 2})
        self.assertEqual([(f.name, f.kind) for f in fr], [("line", "pet"), ("tower 1", "pet"), ("tower 2", "pet"),
                                                          ("stage lines", "artifact"), ("Legend Trial", "artifact")])
        self.assertEqual([(s.fresh, s.counts) for s in fr[0].sources], [(True, {None: 2}), (True, {P1: 3})])
        self.assertEqual(fr[2].sources[0].counts, {P2: 1})
        self.assertEqual([f.top for f in fr], [P2, P1, None, X, None])
        self.assertEqual([s.counts for s in fr[3].sources], [{X: 6}, {X: 2, ("artifact", 5): 1}])
        self.assertEqual(fr[4].sources[0].counts, {"none": 4})

    def test_records_of_two_artifacts_of_one_name(self):
        r = {"teams": 3, "levels": [1, 2, 3], "no_level": 0}
        doc = {"artifact_names": {"801": "X", "5": "X"},
               "modes": {"stages": {"artifacts": {"801": r, "5": {**r, "teams": 2}}, "teams": 5}}}
        self.assertEqual(upgrades.benchmark(doc, up.Front("stage lines", "artifact", [], None), {}, {X: 4}),
                         "X 3 of 5 (level quartiles 1/2/3, ours 4); X 2 of 5 (level quartiles 1/2/3)")

    def test_a_newer_pack_in_the_work_folder_is_said(self):
        with tempfile.TemporaryDirectory() as d:
            def manifest(folder, build):
                (Path(d) / folder).mkdir(parents=True)
                (Path(d) / folder / "manifest.json").write_text(json.dumps({"build": build}), encoding="utf-8")
            manifest("igame-hotupdate-100", "hotupdate-100")
            manifest("igame-hotupdate-20300101", "ios")  # named after a date
            (Path(d) / "android" / "hotupdate-300").mkdir(parents=True)  # pulled nothing
            now = Path(d) / "igame-hotupdate-100"
            self.assertIsNone(upgrades.newer_pack(now, d))
            (Path(d) / "igame-hotupdate-20300102" / "Pb").mkdir(parents=True)
            self.assertIsNone(upgrades.newer_pack(now, d))
            manifest("packscope/200/igame", "hotupdate-200")
            self.assertIn("holds hot-update 200 (decoded), this run reads 100", upgrades.newer_pack(now, d))
            (Path(d) / "android" / "hotupdate-300" / "igame.pkg").write_bytes(b"x")
            self.assertIn("holds hot-update 300 (raw)", upgrades.newer_pack(now, d))
            (Path(d) / "igame-hotupdate-300" / "Pb").mkdir(parents=True)
            self.assertIn("holds hot-update 300 (raw and decoded)", upgrades.newer_pack(now, d))
            self.assertIn("a pack without a hot-update number", upgrades.newer_pack(Path(d) / "x", d))

    def test_the_tables_of_a_newer_pack_are_compared_where_it_is_decoded(self):
        with tempfile.TemporaryDirectory() as d:
            new, digest = Path(d) / "packscope" / "9" / "igame", {}
            new.mkdir(parents=True)
            (new / "manifest.json").write_text(json.dumps({"build": "hotupdate-9"}), encoding="utf-8")

            def child(argv, **kw):
                got = digest.get(argv[-2])
                return NS(returncode=int(got is None), stdout=f"chatter\n{got}\n" if got else "")
            with mock.patch.object(upgrades.subprocess, "run", child):
                ask = lambda: upgrades.newer_tables("used", d, 7)  # noqa: E731
                digest.update({"used": "a", str(new): "a"})
                self.assertEqual(ask(), "unknown")  # only parts of the pack are decoded: no tables
                (new / "Config").mkdir()
                self.assertEqual(ask(), "equal")
                digest[str(new)] = "b"
                self.assertEqual(ask(), "differ")
                del digest[str(new)]
                self.assertEqual(ask(), "unknown")  # the newer pack cannot be read

    def two_packs(self, d, patch, used):
        """A work folder with two packs of `patch`, both decoded and one also raw, and the folder of the pack in use."""
        for folder, build in {f"igame-hotupdate-{used}": f"hotupdate-{used}", f"igame-hotupdate-{patch}": f"hotupdate-{patch}",
                              "packscope/second/igame": f"hotupdate-{patch}-0a1b2c3d"}.items():
            (Path(d) / folder / "Config").mkdir(parents=True, exist_ok=True)
            (Path(d) / folder / "manifest.json").write_text(json.dumps({"build": build}), encoding="utf-8")
        raw = Path(d) / "android" / f"hotupdate-{patch}-0a1b2c3d"
        raw.mkdir(parents=True)
        (raw / "igame.pkg").write_bytes(b"x")
        return Path(d) / f"igame-hotupdate-{used}"

    def test_two_packs_of_the_newest_patch_are_said_and_not_compared(self):
        same = mock.Mock(return_value=NS(returncode=0, stdout="a\n"))  # the tables would be equal
        for used, said in ((200, "holds 2 packs of hot-update 200, which this run reads"),
                           (100, "holds hot-update 200 (raw and decoded, 2 packs), this run reads 100")):
            with tempfile.TemporaryDirectory() as d, mock.patch.object(upgrades.subprocess, "run", same):
                now = self.two_packs(d, 200, used)
                self.assertIn(said, upgrades.newer_pack(now, d))
                self.assertEqual(upgrades.newer_tables(now, d, 7), "unknown")

    def test_a_second_pack_that_is_only_pulled_is_seen(self):
        with tempfile.TemporaryDirectory() as d:
            now = Path(d) / "igame-hotupdate-200"
            now.mkdir()
            (now / "manifest.json").write_text(json.dumps({"build": "hotupdate-200"}), encoding="utf-8")
            for name in ("hotupdate-200", "hotupdate-200-0a1b2c3d.rejected", "hotupdate-200-0a1b2c3d"):
                self.assertIsNone(upgrades.newer_pack(now, d))
                (Path(d) / "android" / name).mkdir(parents=True)
                (Path(d) / "android" / name / "igame.pkg").write_bytes(b"x")
            self.assertIn("holds 2 packs of hot-update 200", upgrades.newer_pack(now, d))
            self.assertEqual(upgrades.newer_tables(now, d, 7), "unknown")

    def test_the_pack_of_a_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            for build, want in (("hotupdate-200", (200, "")), ("hotupdate-200-0a1b2c3d", (200, "0a1b2c3d")),
                                ("hotupdate-200+x", (200, "")), ("hotupdate-200-0a1b2c3d+x", (200, "0a1b2c3d")),
                                ("hotupdate-200-0a1b", (None, "")), ("hotupdate-200-0A1B2C3D", (None, "")), ("ios", (None, ""))):
                (Path(d) / "manifest.json").write_text(json.dumps({"build": build}), encoding="utf-8")
                self.assertEqual((upgrades.pack_of(d), upgrades.patch_of(d)), (want, want[0]), build)

    def test_the_digest_of_the_tables_sees_a_changed_row_and_not_the_order(self):
        from gamelab.sim import host

        def digest(tb, limits=((1, 4), (2, 7)), phases=((0, 9, 1),), other=1, gap=1, opened=5):
            rules = NS(phases={7: list(phases), 8: [other]}, ep_total={}, knight_max_ep={}, knight_gap=gap, pet_levels=dict(limits),
                       pet_phases={}, fairy_info={801: 1, 999: other}, fairy_levels={})
            with mock.patch.object(host, "igame_dir"), mock.patch.object(host, "new_runtime"), mock.patch.object(host, "load"), \
                    mock.patch.object(upgrades, "read_tables", lambda lua, s: tb), \
                    mock.patch("tools.levers.load_rules", lambda lua: rules), \
                    mock.patch("tools.modes.read_season_open", lambda lua, s: opened):
                return upgrades.tables_digest("x", 7)
        base = digest(tables())
        self.assertEqual(base, digest(tables(), limits=((2, 7), (1, 4)), other=2))  # another season, an artifact nobody plans
        for changed in (digest(tables((4, 47))), digest(tables(), limits=((1, 4), (2, 8))), digest(tables(), phases=((0, 8, 1),)),
                        digest(tables(), gap=2), digest(tables(), opened=6)):
            self.assertNotEqual(base, changed)

    def test_labels_that_do_not_say_today_are_not_fresh(self):
        doc = {"own": {"own push plan (an earlier login or another pack)": {"teams": 1},
                       "own saved winners ahead on 2 lines (2 of today's inputs)": {"teams": 3},
                       "own Legend Trial winners (no files, 0 floors read)": {"teams": 1},
                       "own push plan (no file)": {"teams": 0}}}
        self.assertEqual([s[1] for s in upgrades.own_sources(doc, lambda d: True)], [False, False, False])

    def test_stamped_files(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            self.assertEqual(upgrades.read_stamped(p, TODAY), (None, "missing"))
            for text in ("{", "[]", "{}", json.dumps({"stamp": {**STAMP, "login_ms": 1}}),
                         json.dumps({"stamp": {**STAMP, "state": "t"}})):
                p.write_text(text, encoding="utf-8")
                self.assertIsNone(upgrades.read_stamped(p, TODAY)[0], text)
            p.write_text(json.dumps({"stamp": STAMP}), encoding="utf-8")
            self.assertEqual(upgrades.read_stamped(p, TODAY), ({"stamp": STAMP}, None))

    def test_valued_rows(self):
        pair = lambda lever, verdict="confirmed", n=1: {"lever": lever, "verdict": verdict, "advanced": n}  # noqa: E731
        got = upgrades.valued_rows([pair("pet:2=+4", n=3), pair("pet:2=+4", n=2), pair("artifact:801=+2"),
                                    pair("pet:3=+4", "weak"), pair("resonance=+4"), pair("none"), pair("pet:9=+1")],
                                   AT | {X: 1}, tables())
        self.assertEqual(got, [row(P2, 4, 2, 5), row(X, 3, 1, 1)])
        self.assertEqual(upgrades.valued_rows([pair("pet:2=+4", n=0)], AT, tables()), [])  # an earlier blocker still stands
        for bad in ({}, {"verdict": "confirmed"}, pair("pet:1"), pair("pet:1=+1", n=None)):
            with self.assertRaises(up.LedgerError):
                upgrades.valued_rows([bad], AT, tables())
        for lever, said in (("pet:2=+8", "pet:2 to level 8: level 8 "), ("artifact:801=+6", "artifact:801 to level 7: level 6 ")):
            with self.assertRaisesRegex(up.LedgerError, f"valued.json: {said}is not in the cost table"):
                upgrades.valued_rows([pair(lever)], AT | {X: 1}, tables())


@contextlib.contextmanager
def digests():
    with mock.patch("tools.history.engine_digest", return_value="e"), mock.patch("tools.stage_pngs.code_digest",
                                                                               return_value="c"), \
            mock.patch("tools.frontier.sha", return_value="f" * 64):
        yield


INPUTS = {**TODAY, "engine": "e", "code": "c", "levers_py": "f" * 16, "frontier_py": "f" * 16, "season": 7, "phase": 1,
          "buffs": {"100": {"id": 3, "level": 2, "mode": "computed"}}}
PAIRS = [{"front": "line", "stage": 100, "lever": "pet:2=+4", "flipped": True, "advanced": 3, "verdict": "confirmed"}]


class Valued(unittest.TestCase):
    """`valued.json` carries the `inputs` of rank-levers.json (docs/sim/optimizer.md, "Explicit levers")."""

    def read(self, doc):
        with tempfile.TemporaryDirectory() as d, digests():
            path = Path(d) / "valued.json"
            if doc is not None:
                path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
            return upgrades.read_valued(path, {"today": TODAY, "phase": 1, "buff_for": lambda s: (3, 2, "computed")}, 7)

    def test_todays_inputs_are_read(self):
        self.assertEqual(self.read({"inputs": INPUTS, "pairs": PAIRS}), (PAIRS, None))
        self.assertEqual(self.read(None), ([], None))

    def test_each_other_input_is_ignored_and_named(self):
        for k in ("uid", "state", "login_ms", "pack_hash", "engine", "code", "levers_py", "frontier_py", "season", "phase"):
            self.assertEqual(self.read({"inputs": {**INPUTS, k: "other"}, "pairs": PAIRS}),
                             ([], f"valued.json is of other inputs ({k}): its rows are ignored"))
        buffs = {"100": {"id": 4, "level": 2, "mode": "computed"}}
        self.assertIn("(buffs)", self.read({"inputs": {**INPUTS, "buffs": buffs}, "pairs": PAIRS})[1])

    def test_a_bad_file_is_said(self):
        for doc in ("{", "[]", {}, {"inputs": INPUTS}, {"inputs": {**INPUTS, "buffs": {"100": {}}}, "pairs": []}):
            pairs, note = self.read(doc)
            self.assertEqual(pairs, [])
            self.assertIn("not readable", note)


class Players(list):
    def add(self):
        self.append(tl.Msg(campPets=[], fairies=[]))
        return self[-1]


class Template(tl.Msg):
    def __init__(self, **kw):
        super().__init__(self=tl.Msg(players=Players()), **kw)


def saved(ranking=(), placed=(), artifacts=(), stage=100, **inputs):
    """A saved result of one stage; each argument is the wins of its rows on 3 seeds. A placed team is not in the ranking."""
    team = lambda n, w: {"team": [n], "order": [n], "wins": w, "seeds": 3, "damage": 1}  # noqa: E731
    doc = {"ranking": [team(n, w) for n, w in enumerate(ranking)], "placed": [team(9 + n, w) for n, w in enumerate(placed)],
           "artifacts": [{"order": [9], "ranking": [{"artifact": 5, "level": 1, "wins": w, "damage": 1} for w in artifacts]}]}
    return {"file": "f", "stage": stage, "doc": doc, "inputs": {"seed_list": [1, 2, 3], "account": {"uid": 1}, **inputs}}


class SavedWins(unittest.TestCase):
    """A stage can be won by a team that is only in `placed`: a record's formation with its squares."""

    def test_most_wins_reads_every_place(self):
        for doc, want in ((saved([0, 2]), 2), (saved([0], [3]), 3), (saved([0], [1], [2]), 2), (saved(), 0), (saved([1], [0]), 1)):
            self.assertEqual(upgrades.most_wins(doc["doc"]), want)
        self.assertEqual(upgrades.most_wins({"ranking": [{"team": [1], "wins": 1, "seeds": 3, "damage": 1}]}), 1)  # an older file has no other place

    def patches(self, *entries):
        stack = contextlib.ExitStack()
        for k, v in {"tools.frontier.lineup_dirs": lambda: ["d"], "gamelab.web.data.saved_entries": lambda d: (
                list(entries) if d == "d" else [], 1, 0), "tools.frontier.is_fresh": lambda *a: True,
                "gamelab.accounts.result_is_of": lambda *a: True}.items():
            stack.enter_context(mock.patch(k, v))
        return stack

    def test_beaten_counts_a_placed_team(self):
        ctx = {"uid": 1, "unlabelled": None, "today": TODAY, "buff_for": None}
        for entry, want in ((saved([0], [3]), {100}), (saved([0], [2]), set()), (saved([3]), {100}), (saved([0], [0], [3]), {100})):
            with self.patches(entry):
                self.assertEqual(upgrades.beaten(ctx, {100}), want)

    def test_the_reach_counts_a_placed_team(self):
        line = {"line": 2, "kind": "line", "first": 100, "last": 103, "caps": {}}
        ctx = {"uid": 1, "unlabelled": None, "today": TODAY, "buff_for": None, "progress": {}, "catalog": {}, "phase": 1, "name": "a"}
        with self.patches(saved([0], [1]), saved([1], stage=101), saved([0], [0], stage=102)), \
                mock.patch("tools.frontier.classify_lines", return_value=([(line, 100, 0)], [], [])):
            got = upgrades.read_reach(ctx, tables(), login_at(AT), lambda c: True)[0][0]
        self.assertEqual((got["at"], got["today"], got["stop"]), (99, 101, "lost"))


class Command(unittest.TestCase):
    """`plan` from the context to the files, with the account, the tables and the gates replaced."""

    def run_plan(self, files=(), command="plan", newer=None, more=(), swap=(), wrote="plan.json", clock=None):
        data = Template()
        data.self.players.add().campPets.extend(tl.Msg(camp=c, lv=0) for c in (1, 2, 3))
        ctx = {"lua": None, "today": TODAY, "acc": {"user": NS(heroes=[])}, "data": data, "unlabelled": None, "phase": 1, "now": 100,
               "progress": {}, "catalog": {"lines": []}, "name": "acctx", "uid": 1, "buff_for": lambda s: (3, 2, "computed")}
        tb, levels = tables(), {P1: 0, P2: 0, P3: 0}
        rules = NS(phases={7: [(0, 90, 1), (91, 100 + 3 * 86400, 2)]}, ep_total={})
        lctx = NS(balances=spend(130, 2), knight_heroes=())
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as d, digests():
            for name, doc in files:
                (Path(d) / name).write_text(json.dumps(doc), encoding="utf-8")

            def load(args, err):
                args.area_name = "acctx"
                return {**ctx, **clock(args.when)} if clock else ctx
            patches = {"tools.frontier.load_context": load, "tools.levers.load_rules": lambda lua: rules,
                       "tools.levers.context_of": lambda *a: lctx, "tools.records.stage_map": lambda lua: {},
                       "tools.upgrade_records._names": lambda: str}
            own = {"read_tables": lambda lua, s: tb, "login_of": lambda *a: up.Login(50, pets={1: 0, 2: 0, 3: 0}),
                   "newer_pack": lambda *a: newer, "newer_tables": lambda *a: "equal", "read_reach": lambda *a: ([], lambda d: True),
                   "offerer": lambda rules: (lambda state, t: offers(tb)(levels if isinstance(state, tuple) else state, t)),
                   "raise_resonance": lambda rules, state, to: (state, up.Priced("locked (cap)", {}, [])),
                   "recheck_gates": lambda *a: [], "game_names": lambda *a: {"1:11": "Dust"}}
            with contextlib.ExitStack() as stack:
                for k, v in patches.items():
                    stack.enter_context(mock.patch(k, v))
                for k, v in own.items():
                    stack.enter_context(mock.patch.object(upgrades, k, v))
                stack.enter_context(contextlib.redirect_stdout(out))
                stack.enter_context(contextlib.redirect_stderr(err))
                for k, v in dict(swap).items():
                    stack.enter_context(mock.patch(k, v))
                rc = upgrades.main([command, "--out", d, "--season", "7", *more])
            path = Path(d) / wrote
            return rc, out.getvalue(), json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def test_popular_missing_or_of_another_login(self):
        old = {**POPULAR, "stamp": {**STAMP, "login_ms": 1}}
        for files, said in (((), "popular.json is missing"), ((("popular.json", old),), "popular.json is of another login")):
            rc, out, doc = self.run_plan(files)
            self.assertEqual((rc, doc["why"]["pet"], doc["order"]["pet"]), (0, up.NOT_READ, []))
            self.assertIn(said, out)
        self.assertEqual((doc["stamp"], doc["acct"], doc["days_left"], doc["checked"]["fails"]), (STAMP, "acctx", 3, []))
        self.assertNotIn("uid", json.dumps(doc))

    def test_valued_rows_of_other_inputs_are_ignored_and_said(self):
        rc, out, doc = self.run_plan([("valued.json", {"inputs": {**INPUTS, "state": "t"}, "pairs": PAIRS})])
        self.assertEqual((rc, doc["order"]["pet"]), (0, []))
        self.assertIn("valued.json is of other inputs (state): its rows are ignored", out)
        rc, out, doc = self.run_plan([("valued.json", {"inputs": INPUTS, "pairs": PAIRS})])
        self.assertEqual((rc, doc["order"]["pet"], doc["timeline"][0]["target"], doc["checked"]["valued"]),
                         (0, ["pet:2"], "pet:2", 4))

    def test_a_lever_past_the_table_stops_the_plan_by_name(self):
        err = io.StringIO()
        with mock.patch("tests.test_upgrade_plan.contextlib.redirect_stderr", lambda _: contextlib.nullcontext()), \
                mock.patch("sys.stderr", err):
            rc, _, doc = self.run_plan([("valued.json", {"inputs": INPUTS, "pairs": [{**PAIRS[0], "lever": "pet:2=+8"}]})])
        self.assertEqual((rc, doc), (1, None))
        self.assertIn("pet:2 to level 8", err.getvalue())

    def test_a_blocker_beaten_after_the_round_does_not_steer_the_plan(self):
        files = [("valued.json", {"inputs": INPUTS, "pairs": PAIRS})]
        rc, out, doc = self.run_plan(files, swap={"tools.upgrades.beaten": lambda ctx, stages: stages & {100}})
        self.assertEqual((rc, doc["order"]["pet"], doc["checked"]["valued"]), (0, [], 0))
        self.assertEqual([(p["verdict"], p["advanced"]) for p in doc["valued"]], [(up.OUT_OF_DATE, 0)])
        self.assertIn("valued.json: a later search beat line stage 100 on every seed, so its rows are out of date", out)

    def test_a_malformed_row_of_valued_json_is_refused_by_field(self):
        err = io.StringIO()
        with mock.patch.object(upgrades, "beaten", return_value=set()), mock.patch("sys.stderr", err):
            for field in ("front", "stage", "lever", "verdict", "advanced"):
                with self.assertRaisesRegex(up.LedgerError, f"valued.json: pair 1: `{field}`"):
                    upgrades.still_open([{k: v for k, v in PAIRS[0].items() if k != field}], {})

    def test_a_newer_pack_is_the_first_line(self):
        rc, out, doc = self.run_plan(newer="NEWER PACK: text")
        self.assertEqual((rc, out.splitlines()[0], doc["newer_pack"], doc["stamp"]), (0, "NEWER PACK: text",
                                                                                      "NEWER PACK: text", STAMP))
        self.assertEqual((doc["newer_tables"], doc["season_span"]), ("equal", [0, 100 + 3 * 86400]))
        self.assertIn("newer pack: the tables this plan reads are the same in it", out)
        out, doc = self.run_plan(newer="NEWER PACK: text", swap={"tools.upgrades.newer_tables": lambda *a: "differ"})[1:]
        self.assertEqual(doc["newer_tables"], "differ")
        self.assertIn("are NOT the same in it", out)
        self.assertIsNone(self.run_plan()[2]["newer_tables"])

    def test_counts_of_today_are_read(self):
        said = json.dumps({**POPULAR, "stamp": STAMP}).replace("One", "Lightbearer").replace("Two", "Wilder")
        rc, out, doc = self.run_plan([("popular.json", json.loads(said))])
        self.assertEqual(rc, 0)
        self.assertNotIn("note:", out)
        self.assertEqual([f["name"] for f in doc["fronts"]][:2], ["stage lines", "tower 1"])

    def test_the_file_holds_what_the_page_needs(self):
        said = json.dumps({**POPULAR, "stamp": STAMP}).replace("One", "Lightbearer").replace("Two", "Wilder")
        doc = self.run_plan([("popular.json", json.loads(said)), ("valued.json", {"inputs": INPUTS, "pairs": PAIRS})])[2]
        self.assertEqual((doc["version"], doc["called"]["1:11"], doc["valued"]), (1, "Dust", PAIRS))
        self.assertLessEqual({"artifact:801", "artifact:802"}, set(doc["called"]))
        rows = [r for f in doc["fronts"] for r in f["rows"] or ()]
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(set(r), {"target", "name", "teams", "of", "levels", "own"})
            self.assertRegex(str(r["target"]), r"^(pet|artifact):\d+$")

    def test_names_come_from_the_games_tables(self):
        rows = {("Item/Item_Main", 11): "blue", ("AssetCurrency", 7): "coins", ("Unit", 901): "ash"}
        lua = NS(eval=lambda code: (lambda c: 900 + c) if "CampPet" in code else (lambda table, i: rows.get((table, i))))
        words = NS(en=lambda t: {"blue": "Blue Dust", "coins": "Coins", "ash": "Ashling"}.get(t, ""))
        with mock.patch("gamelab.names.Text", return_value=words), mock.patch("gamelab.names.load_table"), \
                mock.patch("gamelab.names.ignored"):
            got = upgrades.game_names(lua, NS(pet_costs={1: {}, 2: {}}), [C, V, CUR, (5, 5)])
        self.assertEqual(got, {"1:11": "Blue Dust", "1001:7": "Coins", "pet:1": "Ashling (Lightbearer)"})  # no name: left out

    def test_a_failed_check_is_printed_and_exits_1(self):
        with mock.patch.object(upgrade_verify, "verify", return_value={"buys": 1, "ok": 0, "safe": 0, "valued": 0,
                                                                       "fails": ["step 1: x"]}):
            rc, out, _ = self.run_plan()
        self.assertEqual(rc, 1)
        self.assertIn("CHECK FAILED: step 1: x", out)

    def test_all_runs_in_order_and_stops_on_a_failed_check(self):
        for failed, want in ((0, ["ledger", "check", "records", "plan"]), (1, ["ledger", "check"])):
            seen = []
            step = lambda n, rc=0: lambda *a: seen.append(n) or rc  # noqa: E731
            with mock.patch("tools.frontier.load_context", return_value={"lua": None}), \
                    mock.patch.object(upgrades, "read_tables"), mock.patch.object(upgrades, "cmd_ledger", step("ledger")), \
                    mock.patch.object(upgrades, "cmd_check", step("check", failed)), \
                    mock.patch.object(upgrades, "cmd_records", step("records")), \
                    mock.patch.object(upgrades, "cmd_plan", step("plan")), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(upgrades.main(["all"]), failed)
            self.assertEqual(seen, want)

    def test_records_file_gets_todays_stamp(self):
        def count(argv):
            Path(argv[argv.index("--json") + 1]).write_text('{"own": {}}', encoding="utf-8")
            print("records read: 1 of 1, 0 unreadable\nmore")
            return 0
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            args = NS(out=d, captures=[], season=7, when="now", acct="acctx", account_from=None)
            with mock.patch("tools.upgrade_records.main", count):
                upgrades.cmd_records(args, {"today": TODAY, "uid": 1})
            doc = json.loads((Path(d) / "popular.json").read_text(encoding="utf-8"))
            with mock.patch("tools.upgrade_records.main", return_value=1):
                upgrades.cmd_records(args, {"today": TODAY, "uid": 1})
        self.assertEqual(doc, {"own": {}, "stamp": STAMP})
        self.assertEqual(out.getvalue(), "records read: 1 of 1, 0 unreadable\nrecords: not counted (exit 1)\n")


if __name__ == "__main__":
    unittest.main()
