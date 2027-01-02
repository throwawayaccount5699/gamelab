"""`tools.lineup --search-order` and `--search-budget` (SIM-23) on the fakes of tests.test_lineup_main: eight heroes, 56 teams.
The fake battle is won by the 20 teams with heroes 7 and 8 (`first`), which the order of the pool plays late."""
import argparse
import contextlib
import io
import itertools
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.learn import budget, rank
from gamelab.sim import host
from gamelab.web.data import saved_entries
from tools import learn, lineup, nearby, phase_buff, stage_pngs
from tests import test_lineup_main as base
from tests.test_hard_search import hired
from tests.test_lineup_main import fake_run, norm_doc, run

POOL = range(1, 9)
TEAMS = list(itertools.combinations(POOL, 5))
ARGS = ("--pool", ",".join(map(str, POOL)), "--seed-from", "none", "--place", "0", "--artifacts", "none", "--top", "5")
PLAIN = [s for s in range(5, 200) if not budget.audited(s)][:2]
AUDITED = next(s for s in range(5, 200) if budget.audited(s))


def hids(msg):
    units = msg["input"]["rounds"][0]["self"]["slotUnits"]
    return sorted(u["unitKey"]["player"]["hid"] for u in units if "player" in u["unitKey"])


def first(lua, msg, ults=None):
    return {**fake_run(lua, msg, ults), "result": 1 if {7, 8} <= set(hids(msg)) else 2}


def lost(lua, msg, ults=None):
    return {**fake_run(lua, msg, ults), "result": 2}


def flat(lua, msg, ults=None):
    """Every team is equal: only the order of the pool ranks them."""
    return {**fake_run(lua, msg, ults), "result": 2, "damage": 5}


def other_way(lua, msg, ults=None):
    """Won by one team alone, which never won in the history."""
    return {**fake_run(lua, msg, ults), "result": 1 if hids(msg) == [3, 4, 5, 6, 8] else 2}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        argv = base.base_argv  # without its own `--stage 1`
        patch = mock.patch.object(base, "base_argv", lambda out: argv(out)[:1] + argv(out)[3:])
        patch.start()
        self.addCleanup(patch.stop)

    def play(self, stage, *argv, battle=first, patches=()):
        """(battles of phase 1 and 2 as (stage, team) in the order played, output, document)."""
        played, real = [], lineup._battle

        def seen(task):
            played.append((task[0], tuple(task[3])))
            return real(task)
        rc, out, doc = run(["--stage", str(stage), *ARGS, *argv], env={"GAMELAB_HISTORY_DIR": str(self.dir)},
                           patches=[(host, "run", battle), (lineup, "_battle", seen),
                                    (lineup, "captures_digest", lambda *a: "d"), *patches])
        self.assertEqual(rc, 0)
        return played, out, doc

    def learn_from(self, *stages):
        for s in stages:
            self.play(s, "--history", "on")

    def scores(self, stage, values, **more):
        path = self.dir / "scores.json"
        path.write_text(json.dumps({k: v for k, v in {"pool": list(POOL), "size": 5, "scores": {str(stage): values}, "part": None,
                                                      "missing": 0, "seasons": [108], **more}.items() if v != "none"}))
        return str(path)


class Order(Base):
    def test_a_reversed_order_gives_the_same_document(self):
        for battle in (first, lost, flat):
            plain, _, want = self.play(5, battle=battle)
            for values in (list(range(56)), list(range(56, 0, -1))):
                played, _, got = self.play(5, "--search-order", self.scores(5, values), battle=battle)
                self.assertRegex(got["inputs"].pop("search_order"), "^file [0-9a-f]{16}$")
                self.assertEqual(norm_doc(got), norm_doc(want))
                self.assertEqual(sorted(played), sorted(plain))
            five = [t for s, t in played if s == 5]
            best = budget.ROUND - budget.DRAWN
            self.assertEqual(five[:best], TEAMS[:best])

    def test_built_in_orders_play_what_won_on_earlier_stages_first(self):
        self.learn_from(2, 3, 4)
        for name in rank.ORDERS:
            played, _, doc = self.play(5, "--search-order", name)
            five = [t for s, t in played if s == 5][:budget.ROUND - budget.DRAWN]
            self.assertTrue(all({7, 8} <= set(t) for t in five), (name, five))
            self.assertRegex(doc["inputs"]["search_order"], f"^{name} [0-9a-f]{{16}}$")
            self.assertNotIn("searched", doc["stages"]["5"])

    def test_a_team_with_an_ended_hire_does_not_end_the_search(self):
        self.learn_from(2, 3, 4)
        ask = ("--search-order", "speed", "--search-budget", "20")
        self.assertEqual(self.play(PLAIN[0], *ask)[2]["stages"][str(PLAIN[0])]["searched"]["played"], 20)
        doc = self.play(PLAIN[0], *ask, patches=hired(8))[2]  # the winners of `first` have hero 8
        self.assertEqual(doc["stages"][str(PLAIN[0])]["searched"]["played"], 56)
        doc = self.play(PLAIN[0], *ask, "--search-further", "off", patches=hired(8))[2]
        self.assertIn(str(PLAIN[0]), doc["partial"])  # played in part, and no team that can stand there wins

    def test_bad_options(self):
        bad = [("--search-budget", "9"), ("--search-order", "speed", "--search-further", "off"), ("--search-order", "speed", "--search-budget", "0"),
               ("--search-order", str(self.dir / "none.json")),
               ("--search-order", "speed", "--search-budget", "9", "--score", "damage")]  # there every team "wins"
        for argv in bad:
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                self.play(5, *argv)
            self.assertTrue(e.exception.code)
        for argv in (["--battle", "7", "--search-order", "speed"], ["--stage", "1", "--flip", "--team", "1,2,3,4,5", "--search-order", "speed"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                lineup.main(["caps", *argv])
            self.assertEqual(e.exception.code, 2)
            self.assertIn("--search-order", err.getvalue())

    def test_a_file_of_another_pool_stops_before_any_battle(self):
        path = self.dir / "s.json"
        path.write_text(json.dumps({"pool": list(range(2, 10)), "size": 5, "scores": {}, "part": None, "missing": 0, "seasons": [108]}))
        with mock.patch.object(lineup, "_battle") as battle, self.assertRaises(SystemExit) as e:
            self.play(5, "--search-order", str(path))
        self.assertIn("another pool", str(e.exception.code))
        battle.assert_not_called()


    def test_a_file_made_for_judging_or_without_its_keys_stops_before_any_battle(self):
        for more, word in (({"part": "late"}, "made to judge"), ({"missing": 3}, "newest 3 stages"), ({"part": "none"}, "tools.learn_net order"),
                           ({"missing": "none"}, "tools.learn_net order"), ({"seasons": "none"}, "tools.learn order"),
                           ({"seasons": None}, "seasons"), ({"seasons": 8}, "seasons"), ({"seasons": [[108]]}, "seasons")):
            with self.subTest(more=more), mock.patch.object(lineup, "_battle") as battle, self.assertRaises(SystemExit) as e:
                self.play(5, "--search-order", self.scores(5, [0] * 56, **more))
            self.assertIn(word, str(e.exception.code))
            battle.assert_not_called()

    def test_a_stage_of_a_season_that_the_file_lacks_is_played_in_full(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4)
        for seasons, played in (([108], 25), ([107], 56), ([], 56)):
            got = self.play(stage, "--search-order", self.scores(stage, list(range(56)), seasons=seasons), "--search-budget", "25")[2]
            got = got["stages"][str(stage)]["searched"]
            self.assertEqual(got["played"], played, seasons)
        self.assertEqual(got["full"], "its season is not in the file of scores")
        self.assertIsNone(got["order"])


class Phase2(Base):
    def test_a_battle_of_phase_1_is_not_played_again_but_a_failed_one_is(self):
        failed, seeds = [], []

        def once(lua, msg, ults=None):
            seeds.append((tuple(hids(msg)), msg["data"]["seed"]))
            if hids(msg) == [4, 5, 6, 7, 8] and not failed:
                failed.append(1)
                raise RuntimeError("host")
            return first(lua, msg, ults)
        doc = self.play(5, battle=once)[2]["stages"]["5"]
        self.assertEqual(doc["phase1"]["host_errors"], 1)
        self.assertEqual(len(seeds), 56 + 5 * 2)
        self.assertEqual({r["wins"] for r in doc["ranking"]}, {3})
        seeds.clear()
        doc = self.play(5, "--top", "56", battle=once)[2]["stages"]["5"]
        self.assertEqual(len(seeds), 56 * 3)
        failed.clear()
        seeds.clear()
        doc = self.play(5, "--top", "56", battle=once)[2]["stages"]["5"]
        self.assertEqual(len(seeds), 56 * 3 + 1)  # the failed battle again, as before phase 2 took over what phase 1 has
        self.assertEqual({r["wins"] for r in doc["ranking"] if set(r["team"]) >= {7, 8}}, {3})


class Budget(Base):
    ON = ("--search-order", "speed", "--search-budget", "25")

    def teams(self, played, stage):
        return list(dict.fromkeys(t for s, t in played if s == stage))

    def test_a_budget_plays_the_beginning_of_the_order_and_says_so(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4, stage)
        played, out, doc = self.play(stage, *self.ON)
        self.assertEqual(len(self.teams(played, stage)), 25)
        full = [t for s, t in self.play(stage, "--search-order", "speed")[0] if s == stage]
        self.assertEqual(self.teams(played, stage), full[:25])
        got = doc["stages"][str(stage)]["searched"]
        self.assertEqual({k: got[k] for k in ("played", "of", "budget", "audit")},
                         {"played": 25, "of": 56, "budget": 25, "audit": False})
        self.assertRegex(got["order"], "^speed ")
        self.assertRegex(out, rf"stage {stage}: 25 of 56 teams played \(order speed [0-9a-f]+, no audit\): a better team may be among")
        self.assertLess(out.index("no audit"), out.index(f"stage {stage} (line"))
        self.assertEqual(doc["stages"][str(stage)]["phase1"]["battles"], 25)
        self.assertEqual(doc["inputs"]["cost"]["sites"]["team"]["battles"], 25 + 5 * 2)

    def test_the_plan_counts_the_budget(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4, stage)
        plans = []
        real = lineup.make_plan
        with mock.patch.object(lineup, "make_plan", side_effect=lambda *a, **k: plans.append(real(*a, **k)) or plans[-1]):
            self.play(stage, *self.ON, "--plan")
        self.assertEqual(plans[0]["counts"]["team"]["battles"], 25 + 5 * 2)

    def test_no_winner_in_a_part_is_never_a_searched_stage(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4, stage)
        _, out, doc = self.play(stage, *self.ON, "--search-further", "off", battle=lost)
        self.assertEqual(doc["stages"], {})
        self.assertEqual(doc["partial"][str(stage)]["searched"]["played"], 25)
        self.assertIn(f"stage {stage}: a team that wins every seed was not found in 25 of 56 teams", out)
        folder = self.dir / "lineup"
        folder.mkdir()
        (folder / "x.json").write_text(json.dumps(doc))
        # what the site, frontier, rerun, ladder and upgrades read: a file, and no stage in it
        self.assertEqual(saved_entries(folder), ([], 1, 0))

    def test_without_a_winner_it_goes_on_to_the_end_and_is_a_complete_search(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4)
        want = self.play(stage, battle=lost)[2]
        played, out, doc = self.play(stage, *self.ON, "--history", "on", battle=lost)
        self.assertEqual(len(self.teams(played, stage)), 56)
        self.assertEqual(self.teams(played, stage)[:25], self.teams(self.play(stage, *self.ON)[0], stage))
        self.assertNotIn("partial", doc)
        got = doc["stages"][str(stage)].pop("searched")
        self.assertEqual((got["played"], got["of"], got["budget"], got["audit"]), (56, 56, 25, False))
        self.assertIn("no team of a part", got["full"])
        self.assertEqual(doc["stages"], want["stages"])  # the same document as a search without a budget
        self.assertIn(f"stage {stage}: no team wins every seed in 25 of 56 teams, on to 50", out)
        self.assertIn(f"stage {stage}: no team wins every seed in 50 of 56 teams, on to 56", out)
        with contextlib.closing(nearby.open_ro(self.dir / "battles.db")) as db:
            self.assertEqual([s["stage"] for s in learn.read_searches(db, [stage])], [stage])

    def test_it_goes_on_only_until_a_winner_and_says_how_far(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4)
        order = self.teams(self.play(stage, "--search-order", "speed")[0], stage)
        late = sorted(order[30])

        def one(lua, msg, ults=None):
            return {**fake_run(lua, msg, ults), "result": 1 if hids(msg) == late else 2}
        played, _, doc = self.play(stage, *self.ON, battle=one)
        self.assertEqual(self.teams(played, stage), order[:50])
        got = doc["stages"][str(stage)]
        self.assertEqual((got["searched"]["played"], got["searched"]["of"]), (50, 56))
        self.assertNotIn("full", got["searched"])
        self.assertEqual((got["ranking"][0]["team"], got["ranking"][0]["wins"]), (late, 3))

    def test_a_winner_of_one_seed_alone_is_no_winner(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4)
        first_seed = []

        def fluke(lua, msg, ults=None):
            first_seed[:] = first_seed or [msg["data"]["seed"]]
            return {**fake_run(lua, msg, ults), "result": 1 if msg["data"]["seed"] == first_seed[0] else 2}
        _, _, doc = self.play(stage, *self.ON, battle=fluke)
        self.assertEqual(doc["stages"][str(stage)]["searched"]["played"], 56)

    def test_the_plan_says_how_many_battles_it_may_become(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4)
        plans, real = [], lineup.make_plan
        with mock.patch.object(lineup, "make_plan", side_effect=lambda *a, **k: plans.append(real(*a, **k)) or plans[-1]):
            self.play(stage, *self.ON, "--plan")
            self.play(stage, *self.ON, "--search-further", "off", "--plan")
        most = [p["counts"]["team"]["at_most"] - p["counts"]["team"]["battles"] for p in plans]
        self.assertEqual(most, [31 + 2 * 5 * 2, 0])  # the other teams, and the best 5 of two more rounds on the 2 other seeds

    def test_falls_back_to_the_full_search(self):
        stage = PLAIN[1]
        cases = [((), "no stored search"), ((3, 4), "fewer than 3 earlier"), ((3, 4, stage), "fewer than 3 earlier")]
        for stages, why in cases:
            with self.subTest(why=why), tempfile.TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                self.learn_from(*stages)
                played, out, doc = self.play(stage, *self.ON)
                self.assertEqual(len(self.teams(played, stage)), 56)
                got = doc["stages"][str(stage)]["searched"]
                self.assertEqual((got["played"], got["of"], got["audit"]), (56, 56, False))
                self.assertIn(why, got["full"])
                self.assertIn(why, out)

    def test_a_stage_never_searched_is_budgeted_when_its_line_has_history(self):
        self.learn_from(2, 3, 4)
        played, out, doc = self.play(PLAIN[0], *self.ON)
        teams = self.teams(played, PLAIN[0])
        self.assertEqual(len(teams), 25)
        self.assertTrue(all({7, 8} <= set(t) for t in teams[:budget.ROUND - budget.DRAWN]), teams)
        self.assertNotIn("full", doc["stages"][str(PLAIN[0])]["searched"])
        self.assertNotIn("in full", out)
        got = self.play(AUDITED, *self.ON)[2]["stages"][str(AUDITED)]["searched"]  # nor is it left out of the audits
        self.assertEqual((got["played"], got["audit"]), (56, True))

    def test_another_season_is_no_history(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4, stage)
        seasons = [(phase_buff, "stage_season_line", lambda lua, s: (1 + (s == stage), 7))]
        got = self.play(stage, *self.ON, patches=seasons)[2]["stages"][str(stage)]["searched"]
        self.assertEqual(got["played"], 56)
        self.assertIn("fewer than 3 earlier", got["full"])

    def test_the_result_key_names_order_and_budget_only_when_given(self):
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)

        def key(*argv):
            ns = ap.parse_args(list(argv))
            lineup.resolve_effort(ns)
            opts = stage_pngs._opts(ns)
            return {k: v for k, v in opts.items() if k.startswith("search_")}
        self.assertEqual(key(), {})
        some = {"search_order": budget.label("simple"), "search_budget": 9}
        self.assertEqual(key("--search-order", "simple", "--search-budget", "9"), some)
        self.assertEqual(key("--search-order", "simple", "--search-budget", "9", "--search-further", "off"), {**some, "search_further": "off"})


class WithoutAStore(Base):
    """A machine without the history store (`scripts/pc.py`): `tools.learn order` writes there what the store says."""

    def order_file(self, stages, name="speed"):
        out = []
        argv = ["order", "--search-order", name, "--pool", ARGS[1], "--history-dir", str(self.dir), *(x for s in stages for x in ("--stage", str(s)))]
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.dir)}), mock.patch.object(host, "new_runtime"), mock.patch.object(host, "load"), \
                mock.patch.object(phase_buff, "stage_season_line", return_value=(108, 7)), \
                mock.patch.object(lineup, "stage_rows", side_effect=lambda ids, lua=None: {s: (1, 2, 7, "t") for s in ids}):
            return learn.main(argv, out=out.append), out

    def test_the_file_gives_the_same_part_without_the_store(self):
        stage = PLAIN[0]
        self.learn_from(2, 3, 4)
        want = self.play(stage, *Budget.ON)[0]
        rc, out = self.order_file([stage, 3])
        self.assertEqual(rc, 0)
        self.assertIn("stage 3: left out, fewer than 3 earlier searches", "".join(out))
        path = Path(out[-1])
        self.assertEqual(path.parent, self.dir / "learn" / "orders")
        self.assertTrue(budget.label(str(path)).startswith(f"file {path.stem}"))
        learned = self.dir / "learned.json"  # an order file of a model goes the same way and keeps the model's name
        learned.write_text(json.dumps({**json.loads(path.read_text()), "checked": False, "model": "m1"}))
        again = self.order_file([stage], str(learned))[1][-1]
        self.assertEqual(json.loads(Path(again).read_text())["scores"], json.loads(path.read_text())["scores"])
        self.assertTrue(budget.label(again).endswith(" model m1"))
        away = tempfile.TemporaryDirectory()
        self.addCleanup(away.cleanup)
        self.dir = Path(away.name)
        got, _, doc = self.play(stage, "--search-order", str(path), "--search-budget", "25")
        self.assertEqual(got, want)
        self.assertEqual(doc["stages"][str(stage)]["searched"]["played"], 25)
        full = self.play(3, "--search-order", str(path), "--search-budget", "25")[2]["stages"]["3"]["searched"]
        self.assertEqual((full["played"], full["full"]), (56, "no stored search"))

    def test_a_file_that_was_not_checked_against_the_store_gives_no_budget(self):
        got = self.play(PLAIN[0], "--search-order", self.scores(PLAIN[0], [0] * 56), "--search-budget", "25")[2]
        self.assertEqual(got["stages"][str(PLAIN[0])]["searched"]["played"], 56)

    def test_nothing_to_write_is_exit_1(self):
        self.learn_from(2)
        self.assertEqual(self.order_file([5])[0], 1)
        self.assertFalse((self.dir / "learn").exists())


class AuditRun(Base):
    ON = ("--search-order", "speed", "--search-budget", "25", "--history", "on")
    NEW = [(lineup, "pack_hash", lambda: "q")]  # the fake stages have one group: a battle of the same pack is stored already

    def report(self):
        out = []
        self.assertEqual(learn.main(["audit", "--history-dir", str(self.dir)], out=out.append), 0)
        return "\n".join(out)

    def test_an_audited_stage_is_played_in_full_and_the_report_judges_the_budget(self):
        self.learn_from(2, 3, 4, AUDITED)
        self.assertIn("0 audited", self.report())
        played, out, doc = self.play(AUDITED, *self.ON)
        got = doc["stages"][str(AUDITED)]["searched"]
        self.assertEqual((got["played"], got["of"], got["audit"]), (56, 56, True))
        self.assertIn("audit", out)
        text = self.report()
        self.assertIn("1 audited", text)
        self.assertIn("best team missed in 0 of 1", text)
        self.play(AUDITED, *self.ON, battle=other_way, patches=self.NEW)
        text = self.report()  # the budget goes on until it has that winner
        self.assertIn("2 audited", text)
        self.assertIn("best team missed in 0 of 2", text)
        self.assertIn("no winner found in 0", text)
        with contextlib.closing(nearby.open_ro(self.dir / "battles.db")) as db:
            kept = db.execute("SELECT options FROM runs WHERE options LIKE '%audit%'").fetchall()
        self.assertEqual(len(kept), 2)
        self.assertEqual(sorted(json.loads(kept[0][0])["audit"][str(AUDITED)]), list(range(56)))

    def test_a_budget_that_does_not_go_on_misses_a_late_winner(self):
        self.learn_from(2, 3, 4)
        self.play(AUDITED, *self.ON, "--search-further", "off", battle=other_way, patches=self.NEW)
        text = self.report()
        self.assertIn("best team missed in 1 of 1", text)
        self.assertIn("no winner found in 1", text)

    def test_a_winner_of_the_first_seed_alone_does_not_end_the_budget(self):
        self.learn_from(2, 3, 4)
        order = [t for s, t in self.play(PLAIN[0], "--search-order", "speed")[0] if s == PLAIN[0]]
        early, seeds = sorted(order[0]), []

        def battle(lua, msg, ults=None):
            seeds[:] = seeds or [msg["data"]["seed"]]
            won = hids(msg) == [3, 4, 5, 6, 8] or hids(msg) == early and msg["data"]["seed"] == seeds[0]
            return {**fake_run(lua, msg, ults), "result": 1 if won else 2}
        self.play(AUDITED, *self.ON, battle=battle, patches=self.NEW)
        self.assertIn("best team missed in 0 of 1", self.report())

    def test_one_stage_on_two_engines_is_one_search_of_history_the_stock_one(self):
        jit = [(lineup.luajit, "stamp", lambda: {"engine": "luajit x"})]
        self.play(2, "--history", "on", battle=lost, patches=[*jit, *self.NEW])
        self.learn_from(2, 3)
        self.play(4, "--history", "on", patches=jit)
        with contextlib.closing(nearby.open_ro(self.dir / "battles.db")) as db:
            found = learn.read_searches(db)
            self.assertEqual([(s["stage"], sum(s["win"])) for s in found], [(2, 20), (3, 20), (4, 20)])
            self.assertEqual(len(learn.read_searches(db, every_engine=True)), 4)
        order, why = learn.stage_orders("speed", {4: 7}, POOL, 5, lambda s: 1, self.dir)[4]
        self.assertIn("fewer than 3", why)  # 2 and 3: the second engine is no third search

    def test_the_store_holds_no_path_of_a_file_of_scores(self):
        self.play(5, "--search-order", self.scores(5, [0] * 56), "--history", "on")
        with contextlib.closing(nearby.open_ro(self.dir / "battles.db")) as db:
            (options,), = db.execute("SELECT options FROM runs").fetchall()
        self.assertRegex(json.loads(options)["search_order"], "^file ")


if __name__ == "__main__":
    unittest.main()
