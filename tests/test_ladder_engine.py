"""OPT-66 step 1: the engine side of tools.ladder and its `check` command, on fakes (no game data).

`frontier.load_context` and `records._setup` are replaced by hand-made ones, `lineup._init` by one that fills
`lineup._W` with the fake Lua and host of tests/test_lineup_history.py, and the process pool by one that runs a task
in this process. `lineup._play` is the real one unless a test needs a battle that fails before the host runs. Every
id, level and square is made up.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.paths import REPO_ROOT
from tests import test_lineup_history as tlh
from tools import accounts, frontier, history, ladder, lineup, records

CELLS13 = {i: (i, 0) for i in range(1, 14)}
FREE13 = [i for i in range(1, 14) if i != 7]
TEAM_SQ = (8, 10, 4, 5, 12)
DAY = 86400
NOW = 100 * DAY
STAGE, GROUP, RULE, LINE = 104, 7, 2, 1
TPL_ART = 30  # the artifact of tlh.make_team()


def hero_units(*heroes, squares=TEAM_SQ):
    return [["hero", h, s, None] for h, s in zip(heroes, squares)]


def form(id_, units, teams=1, artifact=None, wins=3, tries=4, source="list", group=GROUP):
    return {"id": id_, "source": source, "group": group, "teams": teams, "units": units, "copy_wins": wins,
            "copy_tries": tries, "control": 2, "artifact": artifact}


def plain_tpl(subs=None, pets=False):
    return {"hero_slots": list(TEAM_SQ), "subs": subs or {}, "pet_start": (1, 2) if pets else None,
            "self": {"fairies": [{"fairyID": TPL_ART}]}}


def sub_unit(hero, tid, square):
    return {"slotID": square, "unitKey": {"subordinate": {"uid": 5, "tid": tid, "superior": {"player": {"uid": 5, "hid": hero}}}}}


class World:
    """A `records.World` by hand: one single-field group with one stage."""
    ults = "backstage"

    def __init__(self, tpl=None, pets_of=None, free=None, meta=None, seeds=(7, 8)):
        self.smap = {GROUP: [(STAGE, RULE, LINE, 1)], 8: [(900, RULE, LINE, 2)]}
        self.roster = {x: tlh.Hero(tid=x, level=3).SerializeToString() for x in range(1, 8)}
        self.owned = {x: 3 for x in range(1, 8)}
        self.tpl, self.pets_of, self.free, self.seeds = tpl, pets_of, free, list(seeds)
        self.meta = meta or {"uid": 5, "account_state": "st", "login_ms": 11}
        self.staged = []

    def stage(self, row, forms):
        self.staged.append((row, list(forms)))
        out = {"tpl": self.tpl or tlh.make_team(), "cells": CELLS13, "free": self.free or FREE13,
               "data": tlh.make_data().SerializeToString(), "seeds": list(self.seeds), "meta": lambda: dict(self.meta)}
        if self.pets_of is not None:
            out["pets_of"] = self.pets_of
        return out


class Host(tlh.FakeHost):
    """The fake host with a battle time: `secs` seconds and `ms` (default `secs * 1000`) in one round."""
    secs, ms = 33, None

    def __init__(self):
        super().__init__()
        self.calls = 0

    def run(self, lua, msg, ults=None):
        self.calls += 1
        out = super().run(lua, msg, ults)
        out["rounds"] = [{"battleMs": self.secs * 1000 + 250 if self.ms is None else self.ms}]
        return out


class EngineBase(unittest.TestCase):
    """`lineup._W` and the pool's globals put back; `fake_init` stands in for `lineup._init`."""
    host_class = Host

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = Path(self._t.name).resolve()
        for p in (mock.patch.dict(os.environ), mock.patch.dict(lineup._W, clear=True),
                  mock.patch.dict(ladder._POOL, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lineup._close_log)
        os.environ["GAMELAB_ENGINE_STDOUT"] = "1"  # `_worker_init` leaves this process's fd 1 alone
        self.hosts, self.inits = [], []
        p = mock.patch.object(lineup, "_init", self.fake_init)
        p.start()
        self.addCleanup(p.stop)
        ladder._POOL.update(work="w", roster=World().roster, ults="backstage", log=None)

    def fake_init(self, work, data, team, roster, ults, log):
        self.inits.append((work, ults, log))
        host = self.host_class()
        self.hosts.append(host)
        lineup._W.clear()
        lineup._W.update(lua=tlh.FakeLua(), host=host, data=tlh.BtData.FromString(data), hero=tlh.Hero, team=team,
                         roster=roster, look=None, ults=ults, site="team", log=None)
        if log:
            lineup._open_log(log)

    def task(self, *ids, seeds=(7, 8)):
        return {"stage": STAGE, "group": 1, "rule": RULE, "data": tlh.make_data().SerializeToString(),
                "tpl": tlh.make_team(), "seeds": list(seeds),
                "formations": [{"id": i, "team": (1, 2, 3, 4, 5), "slots": TEAM_SQ, "play": None} for i in ids]}


class TimedHostTest(unittest.TestCase):
    def test_forwards_keeps_the_last_result_and_holds_none_after_a_failure(self):
        host = Host()
        timed = ladder.TimedHost(host)
        self.assertEqual(timed.lua_shape(SimpleNamespace(seed=9)), {"seed": 9})  # the host's own
        self.assertIsInstance(timed.new_runtime(), tlh.FakeLua)
        self.assertEqual(host.runtimes, 1)
        self.assertIsNone(timed.out)
        out = timed.run(None, {"data": {"seed": 7}}, ults="backstage")
        self.assertEqual(out["damage"], 107)
        self.assertIs(timed.out, out)
        out2 = timed.run(None, {"data": {"seed": 8}}, ults="backstage")
        self.assertIs(timed.out, out2)
        host.fail = True
        with self.assertRaises(RuntimeError):
            timed.run(None, {"data": {"seed": 9}}, ults="backstage")
        self.assertIsNone(timed.out)

    def test_battle_row(self):
        out = {"result": 1, "damage": 5, "battleSecs": 40.0, "rounds": [{"battleMs": 30000.0}, {"battleMs": 10250}, {}]}
        self.assertEqual(ladder.battle_row(7, (1, (1,), 7, 1, 5), out),
                         {"seed": 7, "result": 1, "damage": 5, "ms": 40250, "secs": 40})
        self.assertIsInstance(ladder.battle_row(7, (1, (1,), 7, 1, 5), out)["ms"], int)
        failed = {"seed": 7, "result": None, "damage": 0, "ms": None, "secs": None}
        self.assertEqual(ladder.battle_row(7, (1, (1,), 7, None, 0), out), failed)  # a stale output is not read
        self.assertEqual(ladder.battle_row(7, (1, (1,), 7, None, 0), None), failed)
        self.assertEqual(ladder.battle_row(7, (1, (1,), 7, 2, 9), None)["ms"], None)


class PlayStage(EngineBase):
    def test_plays_every_formation_on_every_seed_with_its_time(self):
        stage, got = ladder._play_stage(self.task("a", "b"))
        self.assertEqual(stage, STAGE)
        self.assertEqual(list(got), ["a", "b"])
        self.assertEqual(got["a"], [{"seed": 7, "result": 1, "damage": 107, "ms": 33250, "secs": 33},
                                    {"seed": 8, "result": 1, "damage": 108, "ms": 33250, "secs": 33}])
        self.assertEqual(self.inits, [("w", "backstage", None)])
        self.assertEqual(self.hosts[0].calls, 4)
        self.assertEqual(lineup._W["site"], "team")  # the site `transfer` is left again

    def test_a_host_error_is_a_battle_without_time_and_the_stage_goes_on(self):
        class Breaks(Host):
            def run(self, lua, msg, ults=None):
                self.fail = self.calls == 1  # the second battle only
                return super().run(lua, msg, ults)
        self.host_class = Breaks
        _, got = ladder._play_stage(self.task("a", "b"))
        self.assertEqual([b["result"] for b in got["a"]], [1, None])
        self.assertEqual(got["a"][1], {"seed": 8, "result": None, "damage": 0, "ms": None, "secs": None})
        self.assertEqual([b["result"] for b in got["b"]], [1, 1])  # the stage did not stop
        self.assertEqual(self.hosts[0].runtimes, 1)  # `_play` asked the wrapped host for a new runtime

    def test_a_battle_that_fails_before_the_host_runs_has_no_time(self):
        seen = []

        def play(task):
            seen.append(task)
            if len(seen) == 2:
                return task[0], task[3], task[4], None, 0  # as `_play` on a field it cannot read: no host.run
            out = lineup._W["host"].run(None, {"data": {"seed": task[4]}}, ults="backstage")
            return task[0], task[3], task[4], out["result"], out["damage"]
        with mock.patch.object(lineup, "_play", play):
            _, got = ladder._play_stage(self.task("a", seeds=(7, 8, 9)))
        self.assertEqual([(b["result"], b["ms"], b["secs"]) for b in got["a"]],
                         [(1, 33250, 33), (None, None, None), (1, 33250, 33)])
        self.assertEqual(seen[0], (STAGE, 1, RULE, (1, 2, 3, 4, 5), 7, None, TEAM_SQ))

    def test_the_artifact_of_the_task_reaches_play(self):
        seen = []

        def play(task):
            seen.append(task[5])
            return task[0], task[3], task[4], 1, 1
        t = self.task("a", "b", seeds=(7,))
        t["formations"][1]["play"] = (31, 9)
        with mock.patch.object(lineup, "_play", play):
            ladder._play_stage(t)
        self.assertEqual(seen, [None, (31, 9)])

    def test_record_id_is_set_for_each_formation_when_a_log_is_open(self):
        hist = self.root / "history"
        ladder._POOL["log"] = {"dir": str(hist), "run_id": "ab12", "source": "transfer"}
        ladder._play_stage(self.task("a", "b"))
        self.assertIsNone(lineup._W["log"])  # closed
        lines = [json.loads(x) for f in sorted((hist / "spool").glob("*.jsonl"))
                 for x in f.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(x["source"], x["site"], x["record_id"]) for x in lines if x["k"] == "battle"],
                         [("transfer", "transfer", "a")] * 2 + [("transfer", "transfer", "b")] * 2)

    def test_the_site_is_the_tasks_own_and_transfer_without_one(self):
        hist = self.root / "history"
        ladder._POOL["log"] = {"dir": str(hist), "run_id": "ab12", "source": "transfer"}
        ladder._play_stage(self.task("a", seeds=(7,)))
        ladder._play_stage({**self.task("b", seeds=(7,)), "site": "push"})
        lines = [json.loads(x) for f in sorted((hist / "spool").glob("*.jsonl"))
                 for x in f.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted((x["record_id"], x["source"], x["site"]) for x in lines if x["k"] == "battle"),
                         [("a", "transfer", "transfer"), ("b", "transfer", "push")])
        self.assertEqual(lineup._W["site"], "team")  # left again

    def test_no_log_no_record_id_and_nothing_written(self):
        _, got = ladder._play_stage(self.task("a"))
        self.assertEqual(len(got["a"]), 2)
        self.assertIsNone(lineup._W.get("log"))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_the_log_is_closed_when_a_battle_raises(self):
        hist = self.root / "history"
        ladder._POOL["log"] = {"dir": str(hist), "run_id": "ab12", "source": "transfer"}
        spools = []

        def play(task):
            spools.append(lineup._W["log"])
            raise ValueError("a square is used twice")
        with mock.patch.object(lineup, "_play", play), self.assertRaises(ValueError):
            ladder._play_stage(self.task("a"))
        self.assertIsNotNone(spools[0])
        self.assertEqual(spools[0].record_id, "a")
        self.assertIsNone(lineup._W["log"])

    def test_the_log_is_closed_when_init_raises(self):
        closed = []
        with mock.patch.object(lineup, "_init", side_effect=RuntimeError("no pack")), \
                mock.patch.object(lineup, "_close_log", lambda: closed.append(1)), self.assertRaises(RuntimeError):
            ladder._play_stage(self.task("a"))
        self.assertEqual(closed, [1])


class InlinePool:
    """A ProcessPoolExecutor that runs each task in this process when it is submitted."""
    made = []

    def __init__(self, workers, initializer=None, initargs=()):
        InlinePool.made.append((workers, initargs))
        self.down = None
        initializer(*initargs)

    def submit(self, fn, *args):
        f = Future()
        try:
            f.set_result(fn(*args))
        except Exception as e:  # noqa: BLE001
            f.set_exception(e)
        return f

    def shutdown(self, wait=True, cancel_futures=False):
        self.down = (wait, cancel_futures)


class PlayStages(EngineBase):
    def setUp(self):
        super().setUp()
        InlinePool.made = []
        p = mock.patch.object(ladder, "ProcessPoolExecutor", InlinePool)
        p.start()
        self.addCleanup(p.stop)

    def run_stages(self, tasks, workers=2):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = list(ladder.play_stages(tasks, workers, ("work", World().roster, "auto", None)))
        return got, err.getvalue()

    def test_one_task_a_stage_and_one_progress_line_each(self):
        a, b = self.task("a"), dict(self.task("b"), stage=STAGE + 1)
        got, err = self.run_stages([a, b], workers=3)
        self.assertEqual(sorted(s for s, _, _ in got), [STAGE, STAGE + 1])
        self.assertTrue(all(e is None and len(bt) == 1 for _, bt, e in got))
        self.assertEqual(InlinePool.made[0][0], 3)
        self.assertEqual(ladder._POOL["ults"], "auto")  # the initializer got the pool's arguments
        self.assertEqual(self.inits, [("work", "auto", None)] * 2)  # a new runtime per stage
        self.assertEqual(sorted(err.splitlines()), ["ladder: 1 of 2 stages played", "ladder: 2 of 2 stages played"])

    def test_a_stage_with_no_formation_is_not_sent_to_the_pool(self):
        with mock.patch.object(ladder, "ProcessPoolExecutor", side_effect=AssertionError("no pool")):
            got, err = self.run_stages([self.task(), dict(self.task(), stage=STAGE + 1)])
        self.assertEqual(got, [(STAGE, {}, None), (STAGE + 1, {}, None)])
        self.assertEqual(err, "")
        got, _ = self.run_stages([self.task(), dict(self.task("a"), stage=STAGE + 1)])
        self.assertEqual(got[0], (STAGE, {}, None))
        self.assertEqual(len(InlinePool.made), 1)
        self.assertEqual(self.inits, [("work", "auto", None)])  # one stage played

    def test_a_worker_that_raises_fails_its_stage_only(self):
        real = ladder._play_stage

        def play_stage(task):
            if task["stage"] == STAGE:
                raise ValueError("a square is used twice")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", play_stage):
            got, _ = self.run_stages([self.task("a"), dict(self.task("b"), stage=STAGE + 1)])
        by = {s: (bt, e) for s, bt, e in got}
        self.assertEqual(by[STAGE], (None, "ValueError: a square is used twice"))
        self.assertIsNone(by[STAGE + 1][1])
        self.assertEqual(len(by[STAGE + 1][0]["b"]), 2)

    def test_worker_init_sends_stdout_to_devnull_unless_asked_to_keep_it(self):
        ladder._POOL.clear()
        ladder._worker_init("w", {1: b"x"}, "auto", {"dir": "d"})  # GAMELAB_ENGINE_STDOUT is set: fd 1 stays
        self.assertEqual(ladder._POOL, {"work": "w", "roster": {1: b"x"}, "ults": "auto", "log": {"dir": "d"}})
        self.assertNotEqual(os.fstat(1).st_ino, os.stat(os.devnull).st_ino)
        del os.environ["GAMELAB_ENGINE_STDOUT"]
        keep = os.dup(1)
        try:
            ladder._worker_init("w", {}, "backstage", None)
            self.assertEqual(os.fstat(1).st_ino, os.stat(os.devnull).st_ino)
        finally:
            os.dup2(keep, 1)
            os.close(keep)


class Artifact(unittest.TestCase):
    def test_artifact_for(self):
        levels = {30: 4, 31: 9}
        self.assertEqual(ladder.artifact_for(30, levels, 30), (None, 30, 4, "record"))  # the template's: no swap
        self.assertEqual(ladder.artifact_for(31, levels, 30), ((31, 9), 31, 9, "record"))  # owned: at this level
        self.assertEqual(ladder.artifact_for(32, levels, 30), (None, 30, 4, "template"))  # not owned
        self.assertEqual(ladder.artifact_for(None, levels, 30), (None, 30, 4, "template"))  # a record with none
        self.assertEqual(ladder.artifact_for(0, levels, 30), (None, 30, 4, "template"))
        self.assertEqual(ladder.artifact_for(31, {}, 30), (None, 30, None, "template"))  # `check`: no level known
        self.assertEqual(ladder.artifact_for(31, levels, None), ((31, 9), 31, 9, "record"))
        self.assertEqual(ladder.artifact_for(32, levels, None), (None, None, None, "template"))

    def test_template_artifact(self):
        self.assertEqual(ladder.template_artifact(tlh.make_team()), TPL_ART)
        self.assertIsNone(ladder.template_artifact({"self": {"slotUnits": []}}))
        self.assertIsNone(ladder.template_artifact({"self": {"fairies": []}}))


class StageTask(unittest.TestCase):
    ROW = (STAGE, RULE, LINE, 1)

    def build(self, rows, world=None, **kw):
        world = world or World(plain_tpl())
        kw.setdefault("levels", {30: 4, 31: 9})
        kw.setdefault("template", TPL_ART)
        return ladder.stage_task(world, self.ROW, GROUP, rows, kw.pop("expired", ()), **kw)

    def test_the_task_and_the_facts_of_an_ok_formation(self):
        world = World(plain_tpl())
        task, facts = self.build([form("a", hero_units(1, 2, 3, 4, 5), artifact=30, source="record")], world)
        self.assertEqual({k: task[k] for k in ("stage", "group", "rule", "seeds")},
                         {"stage": STAGE, "group": GROUP, "rule": RULE, "seeds": [7, 8]})
        self.assertEqual(task["data"], tlh.make_data().SerializeToString())
        self.assertEqual(task["tpl"]["hero_slots"], list(TEAM_SQ))
        self.assertEqual(task["formations"], [{"id": "a", "team": (1, 2, 3, 4, 5), "slots": TEAM_SQ, "play": None}])
        self.assertEqual(facts, [{"id": "a", "source": "record", "case": "ok", "copy_wins": 3, "copy_tries": 4,
                                  "control": 2, "team": [1, 2, 3, 4, 5], "squares": list(TEAM_SQ), "pet_squares": [],
                                  "artifact": 30, "artifact_level": 4, "artifact_from": "record", "moved": 0,
                                  "ignored_subs": 0, "exact": True, "hired": [], "hire_ends": None}])
        # `World.stage` got the formations as `records.formations` rows (it reads their units)
        self.assertEqual(world.staged, [(self.ROW, [("a", "record", GROUP, 1, hero_units(1, 2, 3, 4, 5))])])
        import pickle
        self.assertEqual(pickle.loads(pickle.dumps(task)), task)

    def test_the_artifact_of_each_formation(self):
        u = hero_units(1, 2, 3, 4, 5)
        task, facts = self.build([form("same", u, artifact=30), form("owned", u, artifact=31),
                                  form("lacks", u, artifact=32), form("none", u, artifact=None)])
        self.assertEqual([f["play"] for f in task["formations"]], [None, (31, 9), None, None])
        self.assertEqual([(f["artifact"], f["artifact_level"], f["artifact_from"], f["exact"]) for f in facts],
                         [(30, 4, "record", True), (31, 9, "record", True), (30, 4, "template", False),
                          (30, 4, "template", False)])

    def test_no_levels_plays_the_template_artifact_for_every_formation(self):
        u = hero_units(1, 2, 3, 4, 5)
        task, facts = self.build([form("a", u, artifact=30), form("b", u, artifact=31)], levels={})
        self.assertEqual([f["play"] for f in task["formations"]], [None, None])
        self.assertEqual({f["artifact"] for f in facts}, {30})

    def test_hired_heroes(self):
        world = World(plain_tpl())
        del world.owned[4]  # `context` took the expired hire out of the owned set
        task, facts = self.build([form("gone", hero_units(1, 2, 3, 4, 5)), form("lent", hero_units(1, 2, 3, 5, 6)),
                                  form("own", hero_units(1, 2, 3, 6, 7))], world, expired=[4], hired=[5])
        self.assertEqual([f["case"] for f in facts], ["expired_hire", "ok", "ok"])
        self.assertEqual([f["id"] for f in task["formations"]], ["lent", "own"])
        self.assertNotIn("team", facts[0])
        self.assertEqual([f["hired"] for f in facts[1:]], [[5], []])
        self.assertEqual([f["hire_ends"] for f in facts[1:]], [None, None])  # no end was handed in

    def test_hire_ends_is_the_earliest_end_among_the_hired_heroes_a_formation_fields(self):
        ends = {5: 120 * DAY, 6: 110 * DAY, 7: 105 * DAY}
        rows = [form("both", hero_units(1, 2, 3, 5, 6)), form("one", hero_units(1, 2, 3, 4, 5)),
                form("none", hero_units(1, 2, 3, 4, 7))]  # hero 7 is the account's own: its entry does not count
        _, facts = self.build(rows, hired=[5, 6], ends=ends)
        self.assertEqual([(f["hired"], f["hire_ends"]) for f in facts],
                         [([5, 6], 110 * DAY), ([5], 120 * DAY), ([], None)])
        _, facts = self.build(rows[:1], hired=[5, 6], ends={5: 120 * DAY})  # an end known for one of the two
        self.assertEqual(facts[0]["hire_ends"], 120 * DAY)
        _, facts = self.build([form("gone", hero_units(1, 2, 3, 4, 5))], expired=[5], hired=[6], ends=ends)
        self.assertNotIn("hire_ends", facts[0])  # a row that is not played has none of the fit's keys

    def test_only_ok_formations_are_in_the_task(self):
        ok = hero_units(1, 2, 3, 4, 5)
        rows = [form("two", ok, teams=2), form("lacks", hero_units(1, 2, 3, 4, 99)),
                form("twice", hero_units(1, 1, 3, 4, 5)), form("six", hero_units(1, 2, 3, 4, 5, 6, squares=(8, 10, 4, 5, 12, 6))),
                form("off", hero_units(1, 2, 3, 4, 5, squares=(8, 10, 4, 5, 77))), form("ok", ok)]
        task, facts = self.build(rows)
        self.assertEqual([(f["id"], f["case"]) for f in facts],
                         [("two", "multi_team"), ("lacks", "unowned"), ("twice", "bad_units"), ("six", "too_many"),
                          ("off", "bad_squares"), ("ok", "ok")])
        self.assertEqual([f["id"] for f in task["formations"]], ["ok"])
        for f in facts[:5]:
            self.assertEqual(sorted(f), ["case", "control", "copy_tries", "copy_wins", "id", "source"])

    def test_no_ok_formation_gives_a_task_with_nothing_to_play(self):
        task, facts = self.build([form("two", hero_units(1, 2, 3, 4, 5), teams=2)])
        self.assertEqual(task["formations"], [])
        self.assertEqual(len(facts), 1)
        task, facts = self.build([])
        self.assertEqual((task["formations"], facts), ([], []))

    def test_slots_split_into_heroes_extra_units_and_pets(self):
        units = hero_units(1, 2, 3, 4, 5) + [["sub", 901, 6, 1], ["pet", 50, 1, None], ["sub", 51, 2, None]]
        free = list(range(1, 14))
        for pets, want in (((60, 61), [1, 2]), ((60,), [1]), ((), [])):
            world = World(plain_tpl({1: [sub_unit(1, 901, 9)]}), pets_of=lambda team, p=pets: p, free=free)
            task, facts = self.build([form("a", units)], world)
            self.assertEqual(facts[0]["case"], "ok")
            self.assertEqual(facts[0]["squares"], [8, 10, 4, 5, 12, 6])  # 5 heroes, then hero 1's extra unit
            self.assertEqual(facts[0]["pet_squares"], want)
            self.assertEqual(task["formations"][0]["slots"], (8, 10, 4, 5, 12, 6, *want))
        world = World(plain_tpl(), free=free)  # the template has no extra unit for hero 1: the unit is dropped
        task, facts = self.build([form("a", units)], world)
        self.assertEqual((facts[0]["squares"], facts[0]["pet_squares"]), (list(TEAM_SQ), []))
        self.assertEqual((facts[0]["ignored_subs"], facts[0]["exact"]), (1, False))

    def test_a_moved_unit_is_not_an_exact_copy(self):
        world = World(plain_tpl(), free=[i for i in range(1, 14) if i != 12])
        _, facts = self.build([form("a", hero_units(1, 2, 3, 4, 5), artifact=30)], world)
        self.assertEqual((facts[0]["case"], facts[0]["moved"], facts[0]["exact"]), ("ok", 1, False))
        self.assertNotIn(12, facts[0]["squares"])

    HEROES = hero_units(1, 2, 3, 4, 5)
    EXTRA, PET, PET2 = ["sub", 901, 6, 1], ["pet", 50, 1, None], ["sub", 51, 2, None]

    def exact(self, units, subs=True, pets=()):
        """(moved, exact) of a formation with the record's own artifact, on a stage with every square free."""
        world = World(plain_tpl({1: [sub_unit(1, 901, 9)]} if subs else None), pets_of=lambda team: pets,
                      free=list(range(1, 14)))
        _, facts = self.build([form("a", units, artifact=30)], world)
        self.assertEqual((facts[0]["case"], facts[0]["artifact_from"]), ("ok", "record"))
        return facts[0]["moved"], facts[0]["exact"]

    def test_a_played_unit_whose_square_the_record_did_not_give_is_not_an_exact_copy(self):
        self.assertEqual(self.exact(self.HEROES, pets=(60, 61)), (0, False))  # the extra unit and both pets invented
        self.assertEqual(self.exact(self.HEROES), (0, False))  # the extra unit alone
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA], pets=(60,)), (0, False))  # the pet alone
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA, self.PET], pets=(60, 61)), (0, False))  # its second unit

    def test_a_stored_unit_that_is_not_played_is_not_an_exact_copy(self):
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA, self.PET, self.PET2]), (0, False))  # a team with no pets
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA, ["sub", 901, 7, 1]]), (0, False))  # twice the same unit
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA], subs=False), (0, False))  # the template lacks it

    def test_one_unit_invented_and_one_dropped_do_not_cancel_out(self):
        self.assertEqual(self.exact(self.HEROES + [self.PET]), (0, False))  # no extra unit stored, a pet not played

    def test_every_square_given_and_the_records_artifact_is_an_exact_copy(self):
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA, self.PET, self.PET2], pets=(60, 61)), (0, True))
        self.assertEqual(self.exact(self.HEROES + [self.EXTRA]), (0, True))
        self.assertEqual(self.exact(self.HEROES, subs=False), (0, True))


class StoreRows(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = Path(self._t.name).resolve()
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ[history.HISTORY_ENV] = str(self.root / "history")

    def fill(self, lineups=(), recs=()):
        with records.open_store(self.root / "history") as st:
            for bt_id, grp, units, teams, wins, tries, art in lineups:
                st.db.execute("INSERT INTO lineups (bt_id, grp, create_ts, control, win_count, total_count, teams, "
                              "units, artifact_id) VALUES (?,?,?,?,?,?,?,?,?)",
                              (bt_id, grp, 5, 2, wins, tries, teams, history.canon(units), art))
            for rid, grp, units, art in recs:
                st.db.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (rid, 99, 100, 1, 17, grp, 3, 4, 1, 0, history.canon(units), art, 1, 5, 30, "x"))
            st.db.commit()

    def test_joined_with_the_list_counts_and_the_record_artifact(self):
        u = hero_units(1, 2, 3, 4, 5)
        self.fill(lineups=[("a", 7, u, 1, 3, 4, 31), ("b", 7, u, 2, 1, 9, 31), ("z", 8, u, 1, 0, 0, 33)],
                  recs=[("a", 7, u, 32), ("r", 7, u, None)])
        rows = ladder.store_rows([7])
        self.assertEqual([(r["id"], r["source"], r["group"], r["teams"], r["copy_wins"], r["copy_tries"],
                           r["control"], r["artifact"]) for r in rows],
                         [("a", "record", 7, 1, 3, 4, 2, 32), ("b", "list", 7, 2, 1, 9, 2, 31),
                          ("r", "record", 7, 1, None, None, None, None)])
        self.assertEqual(rows[0]["units"], u)
        self.assertEqual([r["id"] for r in ladder.store_rows([8])], ["z"])
        self.assertEqual([r["id"] for r in ladder.store_rows([8, 7])], ["a", "b", "r", "z"])  # by group, then id
        self.assertEqual(ladder.store_rows([]), [])
        self.assertEqual(ladder.store_rows([99]), [])

    def test_no_store_gives_nothing_and_creates_nothing(self):
        self.assertEqual(ladder.store_rows([7]), [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_a_store_without_the_record_tables_gives_nothing(self):
        import sqlite3
        (self.root / "history").mkdir()
        con = sqlite3.connect(str(self.root / "history" / "battles.db"))
        con.execute("CREATE TABLE other (x)")
        con.commit()
        con.close()
        self.assertEqual(ladder.store_rows([7]), [])

    def test_the_store_is_opened_read_only(self):
        self.fill(lineups=[("a", 7, hero_units(1, 2, 3, 4, 5), 1, 3, 4, 31)])
        seen = []
        import sqlite3
        real = sqlite3.connect
        with mock.patch.object(ladder.sqlite3, "connect", lambda *a, **k: seen.append((a, k)) or real(*a, **k)):
            ladder.store_rows([7])
        self.assertIn("mode=ro", seen[0][0][0])
        self.assertTrue(seen[0][1].get("uri"))


class FormsDigest(unittest.TestCase):
    """Step 3b: the digest covers what decides the battles (id, source, teams, units, artifact), not the copy counts."""

    def rows(self):
        return [form("a", hero_units(1, 2, 3, 4, 5), artifact=31, source="record"),
                form("b", hero_units(1, 2, 3, 6, 7), artifact=30)]

    def test_two_reads_that_differ_only_in_copy_counts_or_control_are_equal(self):
        base = ladder.forms_digest(self.rows())
        self.assertRegex(base, r"^[0-9a-f]{16}$")
        self.assertEqual(ladder.forms_digest(self.rows()[::-1]), base)  # in any order
        for change in ({"copy_wins": 99}, {"copy_tries": 999}, {"copy_wins": None, "copy_tries": None},
                       {"control": 7}, {"control": None}, {"copy_wins": 0, "copy_tries": 0, "control": 0}):
            rows = self.rows()
            rows[0].update(change)
            self.assertEqual(ladder.forms_digest(rows), base, change)

    def test_a_new_id_other_units_or_another_artifact_differ(self):
        base = ladder.forms_digest(self.rows())
        moved = hero_units(1, 2, 3, 4, 5, squares=(8, 10, 4, 5, 13))
        changes = {"a new id": lambda r: r.append(form("c", hero_units(1, 2, 3, 4, 5), artifact=31)),
                   "one id fewer": lambda r: r.pop(),
                   "another id": lambda r: r[0].update(id="z"),
                   "another hero": lambda r: r[0].update(units=hero_units(1, 2, 3, 4, 6)),
                   "another square": lambda r: r[0].update(units=moved),
                   "one more unit": lambda r: r[0].update(units=r[0]["units"] + [["pet", 50, 1, None]]),
                   "another artifact": lambda r: r[0].update(artifact=32),
                   "no artifact": lambda r: r[0].update(artifact=None),
                   "another number of teams": lambda r: r[0].update(teams=2),
                   "another source": lambda r: r[0].update(source="list")}
        seen = {base}
        for name, change in changes.items():
            rows = self.rows()
            change(rows)
            seen.add(ladder.forms_digest(rows))
            self.assertNotEqual(ladder.forms_digest(rows), base, name)
        self.assertEqual(len(seen), len(changes) + 1)


class PlayedDigest(unittest.TestCase):
    """Step 3c: the digest covers what the stage's worker gets and its file shows, not the copy counts."""

    def rows(self):
        return [form("a", hero_units(1, 2, 3, 4, 5), artifact=31), form("b", hero_units(1, 2, 3, 6, 7), artifact=30, wins=1),
                form("m", hero_units(1, 2, 3, 4, 5), teams=2, wins=0)]

    def digest(self, rows=None, world=None):
        """As `gather` computes it: the rows in play order, everything built anew."""
        world = world or World(plain_tpl())
        task, facts = ladder.stage_task(world, StageTask.ROW, GROUP, ladder.gl.play_order(rows or self.rows()), (),
                                        levels={30: 4, 31: 9}, template=TPL_ART)
        return ladder.played_digest(task, facts, world.roster)

    def test_computed_twice_from_newly_built_inputs_is_equal(self):
        self.assertRegex(self.digest(), r"^[0-9a-f]{16}$")
        self.assertEqual(self.digest(), self.digest())

    def test_copy_counts_control_and_the_order_of_the_stored_rows_are_not_in_it(self):
        base = self.digest()
        self.assertEqual(self.digest(self.rows()[::-1]), base)
        for change in ({"copy_wins": 4}, {"control": 7}, {"control": None}, {"copy_wins": 300, "copy_tries": 400},
                       {"copy_wins": 0}, {"copy_wins": None, "copy_tries": None}):  # the last two: `b` plays first
            rows = self.rows()
            rows[0].update(change)
            self.assertEqual(self.digest(rows), base, change)

    def test_a_swap_in_play_order_is_not_in_it_and_another_set_of_formations_is(self):
        base, swapped = self.digest(), self.rows()
        swapped[0].update(copy_wins=1)
        swapped[1].update(copy_wins=3)
        order = [[r["id"] for r in ladder.gl.play_order(rows)] for rows in (self.rows(), swapped)]
        self.assertEqual(order, [["a", "b", "m"], ["b", "a", "m"]])
        self.assertEqual(self.digest(swapped), base)
        fewer = self.rows()
        fewer[1].update(teams=2)  # `b` is stored still, and no longer in the task
        self.assertNotEqual(self.digest(fewer), base)
        self.assertNotEqual(self.digest(self.rows()[:1]), base)

    def test_equal_in_processes_with_different_hash_seeds(self):
        code = "from tests import test_ladder_engine as t; print(t.PlayedDigest().digest())"
        got = [subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, env={**os.environ, "PYTHONHASHSEED": seed},
                              capture_output=True, text=True, check=True, timeout=120).stdout.strip()
               for seed in ("1", "2")]
        self.assertEqual(got, [self.digest()] * 2)

    def test_a_played_heros_record_is_in_it_and_no_other(self):
        base = self.digest([self.rows()[0]])
        for hero, equal in ((1, False), (5, False), (6, True)):
            world = World(plain_tpl())
            world.roster[hero] = tlh.Hero(tid=hero, level=4).SerializeToString()
            self.assertEqual(self.digest([self.rows()[0]], world) == base, equal, hero)

    def test_a_stage_with_no_task_has_a_digest_of_its_rows(self):
        facts = [{"id": "a", "source": "list", "case": "multi_field", "copy_wins": 1, "copy_tries": 2, "control": 0}]
        base = ladder.played_digest(None, facts, {})
        self.assertRegex(base, r"^[0-9a-f]{16}$")
        self.assertEqual(ladder.played_digest(None, [dict(facts[0], copy_wins=9, control=3)], {1: b"x"}), base)
        self.assertNotEqual(ladder.played_digest(None, [dict(facts[0], case="unowned")], {}), base)


class HireEnds(unittest.TestCase):
    def user(self, *hires):
        return SimpleNamespace(voidRent=SimpleNamespace(heroes=[SimpleNamespace(heroID=h, ts=ts) for h, ts in hires]))

    def test_the_end_is_the_last_record_of_a_hero_plus_the_hire_days(self):
        user = self.user((4, 50 * DAY), (5, 90 * DAY), (4, 10 * DAY), (6, 1), (6, 85 * DAY))
        ends = ladder.hire_ends(user, 30)
        self.assertEqual(ends, {4: 40 * DAY, 5: 120 * DAY, 6: 115 * DAY})  # hero 4: its last record, not its latest
        self.assertEqual(ladder.hire_ends(user, 7)[5], 97 * DAY)
        # the rule of `accounts.expired_hires`: expired at `now` exactly when the end is below `now`
        for now in (40 * DAY, 40 * DAY + 1, NOW, 115 * DAY, 115 * DAY + 1, 120 * DAY, 120 * DAY + 1):
            self.assertEqual(sorted(h for h, end in ends.items() if end < now),
                             sorted(accounts.expired_hires(user, now, 30)), now)

    def test_an_unknown_length_or_no_hire_gives_no_end(self):
        self.assertEqual(ladder.hire_ends(self.user((4, 0), (5, 90 * DAY)), None), {})
        self.assertEqual(ladder.hire_ends(self.user(), 30), {})
        self.assertEqual(ladder.hire_ends(SimpleNamespace(), 30), {})

    def test_the_clock_is_the_contexts_or_this_computers(self):
        self.assertEqual(ladder.clock({"now": NOW}), NOW)
        with mock.patch.object(ladder.time, "time", return_value=1234.9):
            self.assertEqual((ladder.clock(), ladder.clock({}), ladder.clock({"now": None})), (1234, 1234, 1234))


def fake_ctx(state="st", cur=STAGE, point=4, hires=((4, 0), (5, 90 * DAY))):
    user = SimpleNamespace(
        voidRent=SimpleNamespace(heroes=[SimpleNamespace(heroID=h, ts=ts) for h, ts in hires]),
        fairies=[SimpleNamespace(tid=30, level=4), SimpleNamespace(tid=31, level=9)])
    line = {"line": LINE, "first": 100, "last": 199, "category": 1, "caps": {}, "phases": [], "kind": "AFK stages"}
    return {"today": {"uid": 5, "state": state, "login_ms": 11, "pack_hash": "p"}, "uid": 5,
            "progress": {LINE: {"cur": cur, "point": point}} if point else {}, "catalog": {"lines": [line]},
            "phase": None, "acc": {"user": user}, "dirs": [Path("cap-a"), Path("cap-b")], "lua": object(), "now": NOW}


class CliBase(EngineBase):
    """`main` on fakes: a registry with one account, a history store in a temporary folder, the inline pool."""

    def setUp(self):
        super().setUp()
        work = self.root / "work"
        (work / "keys").mkdir(parents=True)
        (work / "keys" / "acct1.uid").write_text("12345\n", encoding="utf-8", newline="\n")
        os.environ["GAMELAB_WORK_DIR"] = str(work)
        os.environ[history.HISTORY_ENV] = str(self.root / "history")
        self.world, self.ctx = World(), fake_ctx()
        InlinePool.made = []
        self.setups = []
        for p in (mock.patch.object(frontier, "load_context", lambda args, err: self.load(args, err)),
                  mock.patch.object(records, "_setup", lambda args: self.setups.append(args.captures) or self.world),
                  mock.patch.object(accounts, "hire_days", lambda lua: 30),
                  mock.patch.object(ladder, "ProcessPoolExecutor", InlinePool),
                  mock.patch.object(lineup, "history_run", side_effect=AssertionError("check opens no history run")),
                  mock.patch.object(history, "start_run", side_effect=AssertionError("check opens no history run"))):
            p.start()
            self.addCleanup(p.stop)

    def load(self, args, err):
        self.loaded = args
        return self.ctx

    def fill(self, *ids, group=GROUP):
        with records.open_store(self.root / "history") as st:
            for i in ids:
                st.db.execute("INSERT INTO lineups (bt_id, grp, create_ts, control, win_count, total_count, teams, "
                              "units, artifact_id) VALUES (?,?,?,?,?,?,?,?,?)",
                              (i, group, 5, 2, 3, 4, 1, history.canon(hero_units(1, 2, 3, 6, 7)), 31))
            st.db.commit()

    def go(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = ladder.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()


class Context(CliBase):
    def args(self):
        return ladder.build_parser().parse_args(["check", "--acct", "acct1"])

    def test_one_account_read_twice(self):
        args = self.args()
        acc = ladder.context(args)
        self.assertIs(acc.ctx, self.ctx)
        self.assertIs(acc.world, self.world)
        self.assertEqual(self.setups, [self.ctx["dirs"]])  # the battles read the folders the position was read from
        self.assertEqual((args.uid, args.account), (None, "newest"))
        self.assertEqual((acc.expired, acc.hired), ([4], [5]))  # hero 4's 30 days ended, hero 5's did not
        self.assertEqual(acc.ends, {5: 120 * DAY})  # the active hire's end; the expired one has none
        self.assertNotIn(4, self.world.owned)
        self.assertIn(5, self.world.owned)
        self.assertEqual(acc.levels, {30: 4, 31: 9})
        self.assertEqual(acc.template, TPL_ART)
        self.assertEqual(self.world.staged, [((STAGE, RULE, LINE, 1), [])])  # the first stage in scope
        self.assertEqual(tuple(acc), (acc.ctx, acc.world, acc.expired, acc.hired, acc.levels, acc.template,
                                      acc.ends))

    def test_exits_1_when_the_two_reads_differ(self):
        for key, value, word in (("account_state", "zz9", "account state"), ("uid", 6, "uid"),
                                 ("login_ms", 12, "login time")):
            self.world = World(meta={"uid": 5, "account_state": "st", "login_ms": 11, key: value})
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                ladder.context(self.args())
            self.assertEqual(cm.exception.code, 1)
            self.assertIn(f"({word} differ)", err.getvalue())
            self.assertNotIn("zz9", err.getvalue())  # which part differs, never its value

    def test_an_unknown_hire_length_leaves_every_hired_hero_out(self):
        with mock.patch.object(accounts, "hire_days", lambda lua: None):
            acc = ladder.context(self.args())
        self.assertEqual((acc.expired, acc.hired), ([4, 5], []))
        self.assertEqual(acc.ends, {})  # so no played row can name a hired hero or an end

    def test_the_last_hire_record_of_a_hero_decides_and_the_clock_is_strict(self):
        # hero 4 was hired again (its last record is active); hero 5's last record is the earlier one
        self.ctx = fake_ctx(hires=((4, 0), (5, 90 * DAY), (4, 95 * DAY), (5, 70 * DAY)))
        acc = ladder.context(self.args())
        self.assertEqual((acc.expired, acc.hired, acc.ends), ([], [4, 5], {4: 125 * DAY, 5: 100 * DAY}))
        self.ctx["now"] = NOW + 1  # hero 5's hire ended at NOW: expired only once the clock is past it
        acc = ladder.context(self.args())
        self.assertEqual((acc.expired, acc.hired, acc.ends), ([5], [4], {4: 125 * DAY}))

    def test_no_stage_in_scope_reads_no_template(self):
        self.ctx = fake_ctx(point=0)
        acc = ladder.context(self.args())
        self.assertIsNone(acc.template)
        self.assertEqual(self.world.staged, [])
        acc = ladder.context(self.args(), first=lambda ctx: STAGE)  # a later step names its own first stage
        self.assertEqual(acc.template, TPL_ART)

    def test_position_and_stage_row(self):
        self.assertEqual(ladder.position_stage(self.ctx)[0], STAGE)
        self.assertEqual(ladder.position_stage(fake_ctx(cur=5, point=7))[0], 107)  # off the line: first + point
        self.assertEqual(ladder.position_stage(fake_ctx(point=0)), (None, None))
        self.assertEqual(ladder.stage_row(self.world, STAGE), (GROUP, (STAGE, RULE, LINE, 1)))
        self.assertEqual(ladder.stage_row(self.world, 5), (None, None))


class Usage(CliBase):
    def test_seeds_and_workers_below_1_exit_2(self):
        for extra in (("--seeds", "0"), ("--workers", "0"), ("--seeds", "-1"), ("--ults", "taps"),
                      ("--history", "maybe")):
            rc, _, err = self.go("check", "--acct", "acct1", *extra)
            self.assertEqual(rc, 2, extra)
            self.assertIn(extra[0], err)
        self.assertEqual(self.setups, [])

    def test_no_account_exits_2(self):
        rc, _, err = self.go("check")
        self.assertEqual(rc, 2)
        self.assertIn("--acct NAME is required", err)

    def test_an_unknown_account_exits_2_through_the_registry(self):
        rc, _, err = self.go("check", "--acct", "nobody")
        self.assertEqual(rc, 2)
        self.assertIn("unknown account 'nobody'", err)
        self.assertEqual(self.setups, [])

    def test_no_command_and_no_uid_option_exit_2(self):
        self.assertEqual(self.go()[0], 2)
        self.assertEqual(self.go("check", "--acct", "acct1", "--uid", "5")[0], 2)

    def test_what_the_game_load_lacks_exits_1_with_the_reason(self):
        for reason in ("no decoded pack in X: run tools.decode_pkg", "no request key in the work folder's keys/ (LD-9)",
                       "need a login reply (Dn_User) in the captures", "no stage.startBattleRound: no template"):
            def load(args, err, reason=reason):
                err(reason)
                return None
            self.load = load
            rc, out, err = self.go("check", "--acct", "acct1")
            self.assertEqual(rc, 1)
            self.assertIn(reason, err)
            self.assertEqual(out, "")
        self.assertEqual(self.setups, [])

    def test_the_setup_exit_keeps_its_reason(self):
        def setup(args):
            raise SystemExit("no stage.startBattleRound of the account in the captures")
        with mock.patch.object(records, "_setup", setup):
            rc, _, _ = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, "no stage.startBattleRound of the account in the captures")  # exit status 1, on stderr

    def test_options_reach_both_reads(self):
        self.fill("a")
        self.go("check", "--acct", "acct1", "--seeds", "2", "--ults", "auto", "--buff-date", "now", "--when",
                "2026-01-02", "--season", "9", "--account-from", "none", "--captures", "x", "y")
        a = self.loaded
        self.assertEqual((a.acct, a.seeds, a.ults, a.buff_date, a.when, a.season, a.account_from, a.uid, a.account),
                         ("acct1", 2, "auto", "now", "2026-01-02", 9, ["none"], None, "newest"))
        self.assertEqual(self.setups, [self.ctx["dirs"]])


class Check(CliBase):
    def test_equal_plays_exit_0_and_nothing_is_logged(self):
        self.fill("a", "b")
        rc, out, err = self.go("check", "--acct", "acct1", "--history", "on")
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[-3:], [
            "stage 5 of the line AFK stages: stored formations 2 (ok 2), 2 seeds",
            "pool = in-process: 2 of 2 formations; timed battles: 4 of 4",
            "formations winning every test battle: 2 of 2"])
        self.assertEqual(self.loaded.history, "off")  # forced: `--history on` does not log a check
        self.assertEqual([i[2] for i in self.inits], [None, None])  # the pooled play and the in-process one: no log
        self.assertEqual(InlinePool.made[0][0], ladder.CHECK_WORKERS)
        self.assertEqual(sum(h.calls for h in self.hosts), 8)  # 2 formations x 2 seeds, twice
        self.assertEqual(sorted(p.name for p in (self.root / "history").iterdir()), ["battles.db"])  # no spool
        self.assertNotIn(str(STAGE), out + err)  # line-relative numbers only
        self.assertNotIn("12345", out + err)

    def test_the_template_artifact_plays_for_every_formation(self):
        self.fill("a")  # its stored artifact (31) is owned and is not the template's
        seen = []
        real = lineup._play

        def play(task):
            seen.append(task[5])
            return real(task)
        with mock.patch.object(lineup, "_play", play):
            rc, _, _ = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 0)
        # the pooled side's two battles; `records.play_formations` (bound to the real `_play`) always sends None
        self.assertEqual(seen, [None] * 2)

    def test_an_expired_hire_is_played_by_neither_side(self):
        self.fill("a")
        with records.open_store(self.root / "history") as st:
            st.db.execute("INSERT INTO lineups (bt_id, grp, create_ts, control, win_count, total_count, teams, units, "
                          "artifact_id) VALUES (?,?,?,?,?,?,?,?,?)",
                          ("gone", GROUP, 5, 2, 3, 4, 1, history.canon(hero_units(1, 2, 3, 4, 6)), 31))
            st.db.commit()
        rc, out, _ = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 0)
        self.assertIn("stored formations 2 (expired_hire 1; ok 1)", out)
        self.assertIn("pool = in-process: 1 of 1 formations; timed battles: 2 of 2", out)

    def test_different_damage_exits_1(self):
        class Drifts(Host):
            total = 0

            def run(self, lua, msg, ults=None):
                out = super().run(lua, msg, ults)
                Drifts.total += 1
                out["damage"] += Drifts.total
                return out
        self.host_class = Drifts
        self.fill("a", "b")
        rc, out, _ = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 1)
        self.assertIn("pool = in-process: 0 of 2 formations; timed battles: 4 of 4", out)

    def test_a_time_that_is_not_the_battle_time_exits_1(self):
        for ms, timed in ((0, 0), (33000 + 1001, 0), (33000 - 1000, 4)):
            class Off(Host):
                pass
            Off.ms = ms
            self.host_class = Off
            if not (self.root / "history").exists():
                self.fill("a", "b")
            rc, out, _ = self.go("check", "--acct", "acct1")
            self.assertEqual(rc, 0 if timed else 1, ms)
            self.assertIn(f"pool = in-process: 2 of 2 formations; timed battles: {timed} of 4", out)

    def test_a_host_error_is_not_a_timed_battle(self):
        class Breaks(Host):
            def run(self, lua, msg, ults=None):
                self.fail = self.calls == 1
                return super().run(lua, msg, ults)
        self.host_class = Breaks
        self.fill("a")
        rc, out, _ = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 1)
        self.assertIn("pool = in-process: 1 of 1 formations; timed battles: 1 of 2", out)  # equal, but one failed
        self.assertIn("formations winning every test battle: 0 of 1", out)

    def test_no_stored_formation_exits_1_and_plays_nothing(self):
        for fill in ((), ("a",)):
            if fill:
                self.fill(*fill, group=8)  # another group's formation
            rc, out, err = self.go("check", "--acct", "acct1")
            self.assertEqual(rc, 1)
            self.assertIn("no stored formation for stage 5 of the line AFK stages", err)
            self.assertEqual(out, "")
        self.assertEqual(self.inits, [])
        self.assertEqual(InlinePool.made, [])

    def test_no_formation_that_fits_exits_1(self):
        self.world.owned = {1: 3}
        self.fill("a")
        rc, out, _ = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 1)
        self.assertIn("stored formations 1 (unowned 1)", out)
        self.assertIn("pool = in-process: 0 of 0 formations; timed battles: 0 of 0", out)
        self.assertEqual(InlinePool.made, [])  # nothing to play: the pool is not started

    def test_no_line_in_progress_exits_1(self):
        self.ctx = fake_ctx(point=0)
        rc, _, err = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 1)
        self.assertIn("no line in progress", err)

    def test_a_stage_that_is_not_single_field_exits_1(self):
        self.world.smap = {GROUP: [(STAGE, RULE, LINE, 2)]}
        rc, _, err = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 1)
        self.assertIn("not a single-field stage", err)
        self.world.smap = {}
        self.assertEqual(self.go("check", "--acct", "acct1")[0], 1)

    def test_a_failed_pooled_stage_exits_1(self):
        self.fill("a")
        with mock.patch.object(ladder, "_play_stage", side_effect=RuntimeError("hero 6101 broke")):
            rc, out, err = self.go("check", "--acct", "acct1")
        self.assertEqual(rc, 1)
        self.assertIn("the pooled stage failed: RuntimeError\n", err)  # the type, not the text
        self.assertNotIn("6101", out + err)
        self.assertNotIn("pool =", out)

    def test_compare_counts_a_formation_only_one_side_played(self):
        b = {"seed": 7, "result": 1, "damage": 10, "ms": 33000, "secs": 33}
        c = ladder.compare({"a": [b, b], "x": [b, dict(b, result=2)]}, {"a": (2, 20), "y": (2, 20)}, 2)
        self.assertEqual(c, {"equal": 1, "formations": 3, "timed": 4, "battles": 4, "every": 1})


if __name__ == "__main__":
    unittest.main()
