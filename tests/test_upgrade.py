"""OPT-69: the material ledger (`gamelab.upgrade`, `tools.upgrades`) on hand-made tables and logins; the last
class reads the real config and skips when the pack is absent."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab import upgrade as up
from tools import upgrades
from tools.levers import eval_condition

CAT, VES, ART, COMPOSE = 11, 12, 21, 99  # made-up item ids
PHASE2 = "ed.ConditionX.IsSeasonPhase(2)"


def tables():
    """Points pay 30 + 20 catalysts, resonance 50; the tower pays the vestige and the artifact material. Closed."""
    return up.Tables(
        7, {1: (2, [1, CAT, 30], []), 2: (5, [1001, 5, 9], []), 3: (8, [1, CAT, 20], [])},
        {10: [1, CAT, 20], 20: [1, CAT, 30]},
        {1: {1: ([1, ART, 40, 1001, 5, 7], "true"), 2: ([1, VES, 6, 1, ART, 5], PHASE2), 3: ([1, VES, 4], "Other()>=1")}},
        {1: {1: [1, CAT, 40], 2: [1, CAT, 60, 1, VES, 10]}}, {1: {1: False, 2: True}},
        {801: (2, [1, COMPOSE, 1], [1, 2])}, {801: {1: [1, COMPOSE, 1], 2: [1, ART, 45, 1001, 5, 3]}}, (2, 3))


def login(ms=1, points=0, pointer=(1, 0), resonance=0, floors=None, pets=None, artifacts=None, **items):
    return up.Login(ms, points, pointer, resonance, floors or {}, pets or {}, artifacts or {},
                    {{"cat": CAT, "ves": VES, "art": ART}[k]: v for k, v in items.items()})


def gate(phase):
    return lambda cond: eval_condition(cond, phase)


class Rows(unittest.TestCase):
    def test_list_that_is_not_triples_names_table_and_key(self):
        for change, where in ((lambda t: t.points.update({2: (5, [1, CAT], [])}), "StagePointReward 7/2"),
                              (lambda t: t.floors[1].update({3: ([1, VES, 4, 1], "true")}), "TowerFloor 7/1/3"),
                              (lambda t: t.resonance.update({20: [1] * 5}), "KnightEpLevel 20"),
                              (lambda t: t.pet_costs[1].update({2: [1, CAT]}), "CampPetLevel 1/2")):
            t = tables()
            change(t)
            with self.assertRaisesRegex(up.LedgerError, where + ":.*multiple of 3"):
                up.closed(t)

    def test_value_that_is_no_number_is_named(self):
        with self.assertRaisesRegex(up.LedgerError, "X 1: a value"):
            up.triples([1, "nil", 2], "X 1")

    def test_row_paying_two_materials(self):
        row = next(r for r in up.income_rows(tables()) if r.source == up.TOWER and r.at == 2)
        self.assertEqual(row.pays, {VES: 6, ART: 5})
        self.assertEqual(up.triples([1, CAT, 2, 1, CAT, 3], "x"), [(1, CAT, 2), (1, CAT, 3)])
        self.assertEqual(up.items([1, CAT, 2, 1, CAT, 3], "x"), {CAT: 5})

    def test_second_reward_stops_and_is_named(self):
        t = tables()
        t.points[3] = (8, [1, CAT, 20], [1, CAT, 1])
        with self.assertRaisesRegex(up.LedgerError, "StagePointReward 7/3: SecondReward"):
            up.income_rows(t)

    def test_materials_leave_out_the_compose_item_and_currencies(self):
        self.assertEqual(up.materials(tables()), {CAT: "catalyst", VES: "vestige tier 1",
                                                  ART: "artifact material tier 1"})

    def test_closed_and_not_closed(self):
        t = tables()
        self.assertEqual(up.closed(t), {CAT: (100, 100), VES: (10, 10), ART: (45, 45)})
        t.resonance[20] = [1, CAT, 31]
        self.assertEqual(up.closed(t)[CAT], (101, 100))


class Accounts(unittest.TestCase):
    def test_points_below_the_first_row_and_beyond_the_last(self):
        t = tables()
        self.assertEqual([up.reached_id(t, p) for p in (0, 1, 2, 7, 8, 500)], [0, 0, 1, 2, 3, 3])
        cat = up.ledger(t, login(points=1), gate(1))["materials"][0]
        self.assertEqual((cat["earned"], cat["left"], cat["next"][0]["ahead"]), (0, 100, 1))
        cat = up.ledger(t, login(points=500, pointer=(3, 1)), gate(1))["materials"][0]
        self.assertEqual(cat["sources"][up.POINTS]["left"], 0)
        self.assertNotIn(up.POINTS, [n["source"] for n in cat["next"]])

    def test_pointer_above_the_points_is_refused(self):
        with self.assertRaisesRegex(up.LedgerError, "claim pointer 3 is above the point total"):
            up.check_login(tables(), login(points=7, pointer=(3, 1)))
        with self.assertRaisesRegex(up.LedgerError, "names no StagePointReward row"):
            up.check_login(tables(), login(points=99, pointer=(4, 1)))

    def test_pointer_below_the_points_is_a_reward_to_claim(self):
        t, x = tables(), login(points=8, pointer=(1, 1))
        self.assertEqual(up.check_login(t, x), 2)
        self.assertEqual(up.ledger(t, x, gate(1))["materials"][0]["next"][0],
                         {"source": up.POINTS, "tower": None, "at": 8, "ahead": 0, "amount": 20, "gate": "claim now"})
        self.assertEqual(up.claimed_id(login(pointer=(1, 0))), 0)
        self.assertEqual(up.claimed_id(login(pointer=None)), 0)

    def test_floor_past_the_last(self):
        t = tables()
        with self.assertRaisesRegex(up.LedgerError, r"tower 1: finished floor 4 is past the TowerFloor table \(to 3\)"):
            up.ledger(t, login(floors={1: 4}), gate(2))
        ves = up.ledger(t, login(floors={1: 3}), gate(2))["materials"][1]
        self.assertEqual((ves["left"], ves["next"]), (0, []))

    def test_floor_conditions(self):
        t = tables()
        state = lambda floor, phase: up.ledger(t, login(floors={1: floor}), gate(phase))["materials"][1]["next"][0]["gate"]  # noqa: E731
        self.assertEqual([state(1, 1), state(1, 2), state(1, None), state(2, 2)],
                         ["locked", "open", "not evaluated", "not evaluated"])

    def test_resonance_between_milestones_and_at_the_cap(self):
        t = tables()
        for level, earned, ahead in ((9, 0, 1), (15, 20, 5), (20, 50, None), (25, 50, None)):
            cat = up.ledger(t, login(resonance=level), gate(1))["materials"][0]
            nxt = [n["ahead"] for n in cat["next"] if n["source"] == up.RESONANCE]
            self.assertEqual((cat["sources"][up.RESONANCE]["earned"], nxt), (earned, [] if ahead is None else [ahead]))

    def test_ledger_balances(self):
        doc = up.ledger(tables(), login(points=2, pointer=(1, 1), resonance=10, pets={1: 1}, artifacts={801: 1, 5: 9},
                                        cat=13), gate(1))
        cat = doc["materials"][0]
        self.assertEqual((cat["held"], cat["earned"], cat["spent"], cat["other"]), (13, 50, 40, 3))
        self.assertEqual(doc["pets"], {"1": {"level": 1, "next_advance": 2}})
        self.assertEqual(doc["artifacts"], {"801": {"level": 1, "next_skill": 2}})
        json.dumps(doc)

    def test_level_past_the_cost_table_is_named(self):
        with self.assertRaisesRegex(up.LedgerError, "pet camp 1: level 3"):
            up.spent(tables(), login(pets={1: 3}))


class Pairs(unittest.TestCase):
    def test_one_login_gives_no_pair(self):
        doc = upgrades.check_doc(tables(), [login()], {}, 1, 0, 0)
        self.assertEqual(upgrades.check_lines(doc, up.materials(tables()))[0],
                         "closed: 3 of 3 materials; claim pointer: 1 of 1 logins; login pairs explained: 0 of 0")

    def test_income_minus_spend_is_explained(self):
        a = login(points=2, pointer=(1, 1), cat=30)
        b = login(points=8, pointer=(3, 1), resonance=10, floors={1: 2}, pets={1: 1}, cat=30, ves=6, art=45)
        p = up.explain(tables(), a, b)
        self.assertEqual((p["status"], p["moved"]), ("explained", True))
        self.assertEqual(p["materials"][CAT], {"change": 0, "income": 40, "spend": 40, "residual": 0})
        self.assertEqual(up.explain(tables(), b, b)["moved"], False)

    def test_other_income_is_a_residual(self):
        p = up.explain(tables(), login(cat=1), login(cat=6))
        self.assertEqual((p["status"], p["materials"][CAT]["residual"]), ("residual", 5))

    def test_points_not_claimed_are_no_income(self):
        self.assertEqual(up.explain(tables(), login(), login(points=8))["status"], "explained")

    def test_a_pet_level_that_fell_is_a_reset(self):
        logins = [login(pets={1: 2}), login(pets={1: 1})]
        self.assertEqual(up.explain(tables(), *logins)["status"], "reset seen")
        lines = upgrades.check_lines(upgrades.check_doc(tables(), logins, {}, 1, 0, 0), up.materials(tables()))
        self.assertIn("login pairs explained: 0 of 1", lines[0])
        self.assertTrue(any("reset seen 1" in x for x in lines))

    def test_another_count_that_fell_is_not_explained(self):
        self.assertEqual(up.explain(tables(), login(floors={1: 1}), login())["status"], "went back")

    def test_a_refused_login_explains_no_pair(self):
        bad = login(points=1, pointer=(3, 1))
        doc = upgrades.check_doc(tables(), [login(), bad], {}, 1, 0, 0)
        self.assertIn("claim pointer: 1 of 2 logins; login pairs explained: 0 of 1",
                      upgrades.check_lines(doc, up.materials(tables()))[0])
        self.assertTrue(upgrades.failed(doc))


TEXT = ("P\t1\t2\t1,11,30\t\nK\t10\t1,11,20\nT\t1\t1\t1,21,40\ttrue\nC\t1\t1\t1,11,40\t\nC\t1\t2\t1,12,10\t34\n"
        "F\t801\t30\t1,99,1\t1,5\nL\t801\t1\t1,99,1\nS\t2,3")


def user(uid=1, tower_season=7):
    line = lambda t, p: NS(type=t, point=p)  # noqa: E731
    return NS(uid=uid, stages=[NS(season=1, lastRewardID=9, rewardIndex=1, stageLineInfos=[line(1, 50)]),
                               NS(season=7, lastRewardID=1, rewardIndex=1,
                                  stageLineInfos=[line(2, 1), line(3, 1), line(9, 40)])],
              items=[NS(tid=11, amount=30)], knight=NS(epLv=4),
              tower=NS(seasonType=tower_season, towers=[NS(typ=1, level=0)]),
              campPet=NS(campPets=[NS(camp=1, lv=0)]), fairies=[NS(tid=801, level=1)])


class Command(unittest.TestCase):
    def run_main(self, *argv, ctx="default", logins=None, hits="", bad=2):
        if ctx == "default":
            lua = NS(eval=lambda src: (lambda *a: TEXT) if src == upgrades._LUA_TABLES else (lambda *a: (hits, bad)))
            ctx = {"lua": lua, "today": {"login_ms": 5, "pack_hash": "ab"}, "acc": {"user": user()}, "phase": 1}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("tools.frontier.load_context", return_value=ctx), \
                mock.patch("tools.frontier.uid_logins", return_value=logins or [(5, user())]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = upgrades.main([*argv, "--season", "7"])
        return rc, out.getvalue(), err.getvalue()

    def test_parsed_tables_and_login(self):
        t = upgrades.parse_tables(TEXT, 7)
        self.assertEqual((t.lines, t.pet_skills, t.artifacts), ((2, 3), {1: {1: False, 2: True}},
                                                                {801: (30, ["1", "99", "1"], [1, 5])}))
        x = upgrades.login_of(5, user(), t)
        self.assertEqual((x.points, x.pointer, x.floors, x.items), (2, (1, 1), {1: 0}, {11: 30}))
        self.assertEqual(upgrades.login_of(5, user(tower_season=1), t).floors, {})
        t.season = 8
        self.assertEqual((upgrades.login_of(5, user(), t).points, upgrades.login_of(5, user(), t).pointer), (0, None))

    def test_check_prints_the_tables_that_did_not_load(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("gamelab.sim.host.igame_dir", return_value=Path(d)):
            (Path(d) / "Config" / "Sub").mkdir(parents=True)
            for n in ("A", "B", "C", "A_Index", "Sub/D"):
                (Path(d) / "Config" / f"{n}.luae").write_bytes(b"")
            rc, out, _ = self.run_main("check", hits="Mail.Gift=3\nTowerFloor.Rewards=1")
        self.assertIn("tables searched for the materials: 1 of 3, 2 did not load; 1 files in sub-folders", out)
        self.assertIn("fields the ledger does not know: Mail.Gift (3)", out)
        self.assertEqual(rc, 1)  # an income field the ledger does not know, and the made-up tables are not closed

    def test_ledger_writes_into_the_given_folder(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, _ = self.run_main("ledger", "--out", os.path.join(d, "x"))
            doc = json.loads((Path(d) / "x" / "ledger.json").read_text(encoding="utf-8"))
        self.assertEqual((rc, doc["pack_hash"], doc["materials"][0]["held"]), (0, "ab", 30))
        self.assertIn("catalyst: held 30; earned 30 of 50, left 20; spent 0; other +0", out)
        self.assertNotIn("uid", json.dumps(doc))

    def test_no_login_exits_1(self):
        self.assertEqual(self.run_main("check", ctx=None)[0], 1)
        self.assertEqual(self.run_main("ledger", ctx=None)[0], 1)

    def test_a_row_not_understood_exits_1(self):
        lua = NS(eval=lambda src: lambda *a: TEXT.replace("1,11,30", "1,11"))
        rc, _, err = self.run_main("ledger", ctx={"lua": lua, "today": {"login_ms": 5, "pack_hash": ""},
                                                  "acc": {"user": user()}, "phase": 1})
        self.assertEqual(rc, 1)
        self.assertIn("StagePointReward 7/1", err)

    def test_unknown_account_exits_2(self):
        from gamelab import accounts as registry
        from gamelab.sim import host
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool"), \
                mock.patch("tools.check_stage._switch_to_hotupdate"), \
                mock.patch("gamelab.server.codec.request_key", return_value=b"k"), \
                mock.patch("tools.accounts.read_account", side_effect=registry.AccountError("no account nobody")), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as stop:
            upgrades.main(["check", "x", "--acct", "nobody"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("no account nobody", err.getvalue())


class RealConfig(unittest.TestCase):
    """The pack in the work folder: the rows parse and every material's income equals its cost."""

    def test_closed_on_the_pack(self):
        from gamelab.sim import host
        from tools import frontier
        if not host.available():
            self.skipTest("no decoded pack")
        lua = host.new_runtime()
        host.load(lua)
        tb = upgrades.read_tables(lua, frontier.SEASON)
        if not tb.points:
            self.skipTest("the pack has no rows of the season")
        pay = up.closed(tb)
        self.assertTrue(pay)
        self.assertEqual([i for i, (a, b) in pay.items() if a != b], [])
        self.assertTrue(tb.lines)


if __name__ == "__main__":
    unittest.main()
