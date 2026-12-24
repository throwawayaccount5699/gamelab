"""tools.mode_smoke, the pure core (SIM-15 step 1). Synthetic inputs only; no engine, no game files."""
import contextlib
import copy
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import mode_smoke as ms


def out(enemy=1, own=1, secs=5, damage=1):
    unit = {"stat": {"damage": damage}}
    d = {"rounds": [{"oppoDyns": [unit] * enemy, "selfDyns": [unit] * own}]}
    if secs is not None:
        d["battleSecs"] = secs
    return d


def wave_msg():
    units = [{"slotID": s, "unitKey": {"player": {"uid": 1, "hid": s}}} for s in (1, 2)]
    return {"data": {"mode": 7, "seed": 9, "groupID": 3,
                     "self": {"players": [{"uid": 1, "isLeader": True, "heroes": [{"tid": 1}, {"tid": 2}]}]}},
            "input": {"rounds": [{"roundID": 1, "fieldTid": 11, "sceneID": 12,
                                  "self": {"teamID": 1, "slotUnits": units},
                                  "oppo": {"monster": {"teamID": 1, "monsterWaveIDs": [5]}}}]}}


class Sample(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(ms.sample([], 3), [])

    def test_one_id(self):
        self.assertEqual(ms.sample([4], 3), [4])
        self.assertEqual(ms.sample([4], 1), [4])

    def test_n_over_four_ids(self):
        ids = [10, 20, 30, 40]
        self.assertEqual(ms.sample(ids, 1), [10])
        self.assertEqual(ms.sample(ids, 2), [10, 40])
        self.assertEqual(ms.sample(ids, 3), [10, 20, 40])

    def test_n_above_length_and_none(self):
        self.assertEqual(ms.sample([2, 1], 9), [1, 2])
        self.assertEqual(ms.sample([2, 1], None), [1, 2])

    def test_unsorted_repeated(self):
        self.assertEqual(ms.sample([40, 10, 10, 30, 20, 40], 2), [10, 40])


class Classify(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(ms.classify(out()), "fight")
        self.assertEqual(ms.classify(out(enemy=0)), "no enemy")
        self.assertEqual(ms.classify(out(secs=0)), "ended at 0 s")
        self.assertEqual(ms.classify(out(own=0)), "no own unit")
        self.assertEqual(ms.classify(out(damage=0)), "stalled")
        self.assertEqual(ms.classify({}), "no output")

    def test_stalled_needs_no_damage_from_either_side(self):
        one_side = {"battleSecs": 9, "rounds": [{"oppoDyns": [{"stat": {"damage": 0}}],
                                                 "selfDyns": [{"stat": {"damage": 4}}]}]}
        self.assertEqual(ms.classify(one_side), "fight")  # the sum over both sides
        no_stat = {"battleSecs": 9, "rounds": [{"oppoDyns": [{}], "selfDyns": [{}]}]}
        self.assertEqual(ms.classify(no_stat), "stalled")
        self.assertEqual(ms.classify(out(damage=0, secs=0)), "ended at 0 s")  # the earlier causes keep priority

    def test_none_empty_rounds_missing_secs(self):
        self.assertEqual(ms.classify(None), "no output")
        self.assertEqual(ms.classify({"rounds": [], "battleSecs": 3}), "no output")
        self.assertEqual(ms.classify(out(secs=None)), "ended at 0 s")


class Cause(unittest.TestCase):
    def test_cause(self):
        self.assertEqual(ms.cause("bad id 123 in 45; other 6"), "bad id N in N")
        self.assertEqual(len(ms.cause("x" * 500)), ms.CAUSE_MAX)


class TeamDict(unittest.TestCase):
    def test_input_unchanged(self):
        m = wave_msg()
        before = copy.deepcopy(m)
        ms.team_dict(m)
        self.assertEqual(m, before)

    def test_no_monster_opponent_and_copied_fields(self):
        r = ms.team_dict(wave_msg())
        rnd = r["input"]["rounds"][0]
        self.assertNotIn("monster", rnd["oppo"])
        self.assertEqual(len(rnd["oppo"]["team"]["slotUnits"]), 2)
        self.assertEqual((r["data"]["mode"], r["data"]["seed"], r["data"]["groupID"]), (7, 9, 3))
        self.assertEqual((rnd["fieldTid"], rnd["sceneID"]), (11, 12))

    def test_uids_differ(self):
        r = ms.team_dict(wave_msg(), uid=5)
        own, foe = r["data"]["self"]["players"][0], r["data"]["oppo"]["players"][0]
        self.assertEqual((own["uid"], foe["uid"]), (1, 5))
        rnd = r["input"]["rounds"][0]
        self.assertEqual({s["unitKey"]["player"]["uid"] for s in rnd["self"]["slotUnits"]}, {1})
        self.assertEqual({s["unitKey"]["player"]["uid"] for s in rnd["oppo"]["team"]["slotUnits"]}, {5})
        self.assertEqual([s["slotID"] for s in rnd["self"]["slotUnits"]],
                         [s["slotID"] for s in rnd["oppo"]["team"]["slotUnits"]])


class NeedsTeam(unittest.TestCase):
    def test_cases(self):
        self.assertTrue(ms.needs_team("no enemy", False))
        self.assertTrue(ms.needs_team("error: x", True))
        self.assertFalse(ms.needs_team("error: x", False))
        self.assertFalse(ms.needs_team("ended at 0 s", True))
        self.assertFalse(ms.needs_team("fight", True))


class Verdicts(unittest.TestCase):
    def test_group(self):
        self.assertEqual(ms.group_verdict("fight", None), ("waves", None))
        self.assertEqual(ms.group_verdict("no enemy", "fight"), ("team", None))
        self.assertEqual(ms.group_verdict("ended at 0 s", None), ("none", "ended at 0 s"))
        k, c = ms.group_verdict("no enemy", "error: x")
        self.assertEqual(k, "none")
        self.assertIn("no enemy", c)
        self.assertIn("error: x", c)

    def test_mode(self):
        self.assertEqual(ms.mode_verdict(["waves", "waves"]), "waves")
        self.assertEqual(ms.mode_verdict(["team", "team"]), "team")
        self.assertEqual(ms.mode_verdict(["waves", "team"]), "mixed")
        self.assertEqual(ms.mode_verdict(["waves", "none", "waves"]), "mixed")
        self.assertEqual(ms.mode_verdict(["none", "none"]), "none")
        with self.assertRaises(ValueError):
            ms.mode_verdict([])


class Summary(unittest.TestCase):
    def test_counts_add_up(self):
        results = {
            1: [(10, "waves", None), (11, "waves", None)],
            2: [(20, "team", None)],
            3: [(30, "waves", None), (31, "none", "no enemy")],
            4: [(40, "none", "ended at N s"), (41, "none", "ended at N s")],
        }
        lines = ms.summary(results)
        self.assertTrue(lines[0].startswith("fight: 2 of 4 single-field modes, every sampled group with one opponent "
                                            "kind (waves 1, team 1); mixed 1 ("))
        self.assertIn("none 1 (no group fights)", lines[0])
        self.assertEqual(lines[1], "with pending host rules: 2 of 4")
        self.assertEqual(lines[2], "groups: 4 of 7 sampled fight")
        self.assertEqual(len(lines), 3 + 3)  # modes 2, 3 and 4 get a line, mode 1 does not
        self.assertTrue(any(l.startswith("mode 4: none 2 (0 of 2 fight)") and "2 x ended at N s" in l for l in lines))
        self.assertFalse(any(l.startswith("mode 1:") for l in lines))

    def test_mixed_line_names_the_kinds(self):
        lines = ms.summary({17: [(1, "waves", None), (2, "waves", None), (3, "team", None)]})
        self.assertEqual(lines[3], "mode 17: waves 2, team 1 (3 of 3 fight)")
        self.assertEqual(lines[0].split(";")[1].strip()[:7], "mixed 1")

    def test_pending_line_apart_from_strict(self):
        results = {98: [(1, "none", "error: x", "waves"), (2, "none", "error: x", "none")]}
        lines = ms.summary(results)
        self.assertIn("none 1 (no group fights)", lines[0])
        self.assertEqual(lines[1], "with pending host rules: 0 of 1")  # one group of two is not the whole mode
        self.assertEqual(lines[2], "groups: 0 of 2 sampled fight; with pending host rules 1 of 2")
        self.assertIn("with pending host rules 1 of 2 fight", lines[3])
        full = ms.summary({98: [(1, "none", "error: x", "waves"), (2, "none", "error: x", "waves")]})
        self.assertEqual(full[1], "with pending host rules: 1 of 1")
        self.assertIn("none 1 (no group fights)", full[0])


class RunnerTests(unittest.TestCase):
    def test_fresh_runtime_after_error_only(self):
        made = []
        r = ms.Runner(lambda: made.append(1) or object())
        self.assertEqual(r.play(lambda lua: out()), "fight")
        self.assertEqual(len(made), 1)
        first = r.lua
        res = r.play(lambda lua: (_ for _ in ()).throw(RuntimeError("boom 12; more")))
        self.assertEqual(res, "error: boom N")
        self.assertEqual((len(made), r.fresh), (2, 1))
        self.assertIsNot(r.lua, first)

    def test_engine_prints_suppressed(self):
        r = ms.Runner(object)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r.play(lambda lua: print("noise") or out())
        self.assertEqual(buf.getvalue(), "")


class EvaluateGroup(unittest.TestCase):
    def setUp(self):
        self.runner = ms.Runner(object)
        self.calls = []

    def go(self, a, b, mless):
        def fa(lua, g, s):
            self.calls.append("a")
            return a() if callable(a) else a

        def fb(lua, g, s):
            self.calls.append("b")
            return b() if callable(b) else b
        return ms.evaluate_group(self.runner, 1, 5, lambda lua, g: mless, fa, fb)

    def boom(self, text):
        def f():
            raise RuntimeError(text)
        return f

    def test_waves_fight_skips_b(self):
        self.assertEqual(self.go(out(), out(), False), ("waves", None, "waves"))
        self.assertEqual(self.calls, ["a"])

    def test_no_enemy_then_team(self):
        self.assertEqual(self.go(out(enemy=0), out(), True), ("team", None, "team"))
        self.assertEqual(self.calls, ["a", "b"])

    def test_error_with_monsters_not_given_b(self):
        kind, c, _ = self.go(self.boom("bad"), out(), False)
        self.assertEqual((kind, self.calls), ("none", ["a"]))
        self.assertEqual(c, "error: bad")
        self.assertEqual(self.runner.fresh, 1)

    def test_error_monsterless_gets_b_and_both_reported(self):
        kind, c, _ = self.go(self.boom("first"), self.boom("second"), True)
        self.assertEqual((kind, self.calls), ("none", ["a", "b"]))
        self.assertIn("error: first", c)
        self.assertIn("error: second", c)
        self.assertEqual(self.runner.fresh, 2)


KEY = next(iter(ms.PENDING))


class Pending(unittest.TestCase):
    def test_dict_identical_after_context_and_after_raise(self):
        d = {"other": "x"}
        before = dict(d)
        with ms.pending_rules(d):
            self.assertIn(KEY, d)
        self.assertEqual(d, before)
        with self.assertRaises(ValueError):
            with ms.pending_rules(d):
                raise ValueError
        self.assertEqual(d, before)

    def test_existing_key_not_removed(self):
        d = {KEY: "mine"}
        with ms.pending_rules(d):
            pass
        self.assertEqual(d, {KEY: "mine"})

    def test_real_host_table_restored(self):
        from gamelab.sim import host
        before = dict(host.ENGINE_HANDLED)
        with ms.pending_rules():
            self.assertIn(KEY, host.ENGINE_HANDLED)
        self.assertEqual(host.ENGINE_HANDLED, before)

    def test_all_pending(self):
        self.assertTrue(ms.all_pending(f"E [x]  {KEY}; E {KEY}"))
        self.assertFalse(ms.all_pending(f"E {KEY}; E something else"))
        self.assertFalse(ms.all_pending(None))
        self.assertFalse(ms.all_pending(KEY + "Extra"))  # a longer script name must not match
        self.assertFalse(ms.all_pending(KEY.replace("hero ", "hero x")))

    def _pending_b(self, a_fn):
        runner = ms.Runner(object)
        from gamelab.sim import host

        def b(lua, g, s):
            if KEY in host.ENGINE_HANDLED:
                return out()
            raise RuntimeError(f"E {KEY}")
        return ms.evaluate_group(runner, 1, 5, lambda lua, g: True, a_fn, b)

    def test_attempt_b_pending_path_own_waves_no_enemy(self):
        kind, why, pend = self._pending_b(lambda lua, g, s: out(enemy=0))
        self.assertEqual(kind, "none")
        self.assertIn("no enemy", why)
        self.assertEqual(pend, "team")

    def test_attempt_b_runs_for_pending_only_when_pending_a_has_no_enemy(self):
        from gamelab.sim import host

        def a(lua, g, s):  # strict: the pending error; pending: no enemy, so only the pending side needs B
            if KEY in host.ENGINE_HANDLED:
                return out(enemy=0)
            raise RuntimeError(f"E {KEY}")
        runner, calls = ms.Runner(object), []

        def b(lua, g, s):
            calls.append(KEY in host.ENGINE_HANDLED)
            return out()
        res = ms.evaluate_group(runner, 1, 5, lambda lua, g: False, a, b)
        self.assertEqual(res[0], "none")
        self.assertEqual(res[2], "team")
        self.assertEqual(calls, [False])  # played once, as the strict mirror, not with the pending rule

    def _group(self, pending=True, other=False):
        runner = ms.Runner(object)
        state = {"on": False, "calls": 0}

        def a(lua, g, s):
            state["calls"] += 1
            from gamelab.sim import host
            if KEY in host.ENGINE_HANDLED:
                return out()
            raise RuntimeError(f"E {KEY}" + ("; E other" if other else ""))
        res = ms.evaluate_group(runner, 1, 5, lambda lua, g: False, a, a, pending=pending)
        return res, state["calls"]

    def test_pending_fight_counts_only_on_pending_side(self):
        res, calls = self._group()
        self.assertEqual(res[0], "none")
        self.assertEqual(res[2], "waves")
        self.assertEqual(calls, 2)

    def test_error_with_another_part_not_replayed(self):
        res, calls = self._group(other=True)
        self.assertEqual((res[0], res[2], calls), ("none", "none", 1))

    def test_no_pending_flag(self):
        res, calls = self._group(pending=False)
        self.assertEqual((res[0], res[2], calls), ("none", "none", 1))

    def test_strict_summary_never_counts_pending_fight(self):
        res, _ = self._group()
        lines = ms.summary({98: [(1, *res)]})
        self.assertIn("none 1 (no group fights)", lines[0])
        self.assertEqual(lines[1], "with pending host rules: 1 of 1")


class Args(unittest.TestCase):
    def run_main(self, *argv, modes=None, available=True):
        err, ran = io.StringIO(), []
        modes = modes or {1: [10, 11]}
        from gamelab.sim import host
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(ms, "use_hotupdate_pack"), \
                mock.patch.object(ms, "new_loaded", lambda: object()), \
                mock.patch.object(ms, "groups_by_mode", lambda lua: modes), \
                mock.patch.object(ms, "run_modes", lambda r, chosen, seed, pending=True: ran.append(chosen) or {}), \
                mock.patch.object(ms, "summary", lambda r: []), \
                mock.patch.object(host, "available", lambda: available), \
                mock.patch.object(host, "igame_dir", lambda: Path("nowhere")), \
                mock.patch("gamelab.packs.manifest_hash", lambda f: "h"), \
                mock.patch("gamelab.paths.work_dir", lambda *a: Path("w")):
            try:
                rc = ms.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, err.getvalue(), ran

    def test_refusals_exit_2_before_any_battle(self):
        repo_file = str(Path(ms.__file__).resolve().parent / "x.json")
        for argv, text in [(["--per-mode", "0"], "--per-mode"),
                           (["--per-mode", "2", "--all"], "--all"),
                           (["--mode", "99"], "99"),
                           (["--seed", "-1"], "--seed"),
                           (["--seed", "4294967296"], "--seed"),
                           (["--json", repo_file], "refusing")]:
            rc, err, ran = self.run_main(*argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn(text, err)
            self.assertEqual(ran, [], argv)

    def test_repeated_mode_counts_once(self):
        rc, _, ran = self.run_main("--mode", "1", "--mode", "1", "--all")
        self.assertEqual(rc, 0)
        self.assertEqual(ran, [{1: [10, 11]}])

    def test_no_decoded_pack(self):
        rc, _, ran = self.run_main(available=False)
        self.assertIn("no decoded pack", str(rc))
        self.assertEqual(ran, [])

    def test_json_outside_repo_written(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "o.json"
            rc, _, _ = self.run_main("--json", str(p))
            self.assertEqual(rc, 0)
            self.assertTrue(p.is_file())


class MultiFields(unittest.TestCase):
    """SIM-16 step 2: `--fields multi`, with a stub config and made-up ids."""
    STUB = """
    ed = {}
    local groups = {[1] = {Mode = 87, FieldIDs = {501}}, [2] = {Mode = 87, FieldIDs = {501, 502}},
                    [3] = {Mode = 5, FieldIDs = {501}}}
    local fields = {[501] = {BattleSceneID = 3, MonsterWaveIDs = {71}}, [502] = {BattleSceneID = 4, MonsterWaveIDs = {72}}}
    local waves = {[71] = {MonsterIDList = {0, 0}}, [72] = {MonsterIDList = {0, 9}}}
    ed.GetBattleSplitIndexMap = function() return {[1] = true, [2] = true, [3] = true} end
    ed.lookupBattleConfig = function(t, f, id)
      local r = ({BattleGroup = groups, BattleField = fields, BattleMonsterWave = waves})[t][id]
      return r and r[f]
    end
    """

    def lua(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.execute(self.STUB)
        return lua

    def test_mode_87_under_both_values_with_different_groups(self):
        lua = self.lua()
        self.assertEqual(ms.groups_by_mode(lua), {5: [3], 87: [1]})
        self.assertEqual(ms.multi_groups_by_mode(lua), {87: [2]})

    def test_monsterless_looks_at_every_field(self):
        lua = self.lua()
        self.assertTrue(ms.monsterless(lua, 1))
        self.assertFalse(ms.monsterless(lua, 2))

    def test_classify_rounds(self):
        def rnd(enemy=1, ms_=5000, damage=1):
            u = {"stat": {"damage": damage}}
            return {"oppoDyns": [u] * enemy, "selfDyns": [u], "battleMs": ms_}
        self.assertEqual(ms.classify({"rounds": [rnd(), rnd(), rnd()]}), "fight")
        self.assertEqual(ms.classify({"rounds": [rnd(), rnd(enemy=0), rnd()]}), "round 2: no enemy")
        self.assertEqual(ms.classify({"rounds": [rnd(), rnd(), rnd(damage=0)]}), "round 3: stalled")
        self.assertEqual(ms.classify({"rounds": [rnd(ms_=500)] * 2}), "round 1: ended at 0 s")
        self.assertEqual(ms.classify(out()), "fight")

    def test_needs_team_accepts_round_no_enemy(self):
        self.assertTrue(ms.needs_team("round 2: no enemy", False))
        self.assertFalse(ms.needs_team("round 2: stalled", False))

    def test_team_dict_three_rounds(self):
        m = wave_msg()
        base = m["input"]["rounds"][0]
        m["input"]["rounds"] = [dict(copy.deepcopy(base), roundID=i) for i in (1, 2, 3)]
        before = copy.deepcopy(m)
        r = ms.team_dict(m, uid=7)
        self.assertEqual(m, before)
        rs = r["input"]["rounds"]
        self.assertEqual([x["roundID"] for x in rs], [1, 2, 3])
        for x in rs:
            self.assertNotIn("monster", x["oppo"])
            self.assertEqual({s["unitKey"]["player"]["uid"] for s in x["oppo"]["team"]["slotUnits"]}, {7})

    def test_message_rejects_what_rounds_rejects(self):
        from tools import multi_field
        lua = self.lua()
        team = {"slotUnits": multi_field.team_units([{"tid": 1}])}
        with self.assertRaisesRegex(ValueError, "1 teams for 2 fields"):
            multi_field.message(lua, 2, [{"tid": 1}], [team], 5)
        with self.assertRaises(ValueError):
            multi_field.message(lua, 2, [{"tid": 1}], [], 5)

    def test_attempt_a_multi_rejects_a_wrong_round_count(self):
        from gamelab.sim import host
        lua = self.lua()
        wrong = {"rounds": [{"oppoDyns": [1], "selfDyns": [1]}]}
        with mock.patch.object(host, "default_ults", lambda l, g: (None, None)), \
                mock.patch.object(host, "build", lambda d: d), \
                mock.patch.object(host, "run", lambda l, m, ults=None: wrong):
            with self.assertRaisesRegex(ValueError, "rounds: 1 of 2 played"):
                ms.attempt_a_multi(lua, 2, 5)

    def test_attempt_b_multi_rejects_a_wrong_round_count(self):
        from gamelab.sim import host
        lua = self.lua()
        wrong = {"rounds": [{"oppoDyns": [1], "selfDyns": [1]}]}
        with mock.patch.object(host, "default_ults", lambda l, g: (None, None)), \
                mock.patch.object(host, "build", lambda d: d), \
                mock.patch.object(host, "run", lambda l, m, ults=None: wrong):
            with self.assertRaisesRegex(ValueError, "rounds: 1 of 2 played"):
                ms.attempt_b_multi(lua, 2, 5)

    def run_main(self, *argv):
        err, out_, seen = io.StringIO(), io.StringIO(), []
        from gamelab.sim import host

        def fake_run(r, chosen, seed, pending=True, **kw):
            seen.append((chosen, sorted(kw)))
            return {m: [(g, "waves", None, "waves") for g in gs] for m, gs in chosen.items()}
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out_), \
                mock.patch.object(ms, "use_hotupdate_pack"), \
                mock.patch.object(ms, "new_loaded", lambda: object()), \
                mock.patch.object(ms, "groups_by_mode", lambda lua: {1: [10]}), \
                mock.patch.object(ms, "multi_groups_by_mode", lambda lua: {87: [20, 21]}), \
                mock.patch.object(ms, "run_modes", fake_run), \
                mock.patch.object(host, "available", lambda: True), \
                mock.patch("gamelab.packs.manifest_hash", lambda f: "h"):
            try:
                rc = ms.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, err.getvalue(), out_.getvalue(), seen

    def test_fields_value_and_unknown_mode(self):
        self.assertEqual(self.run_main("--fields", "both")[0], 2)
        rc, err, _, seen = self.run_main("--fields", "multi", "--mode", "1")
        self.assertEqual(rc, 2)
        self.assertIn("no multi-field group for mode 1", err)
        self.assertEqual(seen, [])

    def test_multi_uses_multi_attempts_and_label(self):
        rc, _, out_, seen = self.run_main("--fields", "multi")
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0][1], ["a", "b"])
        self.assertIn("multi-field modes", out_)

    def test_single_makes_todays_call(self):
        rc, _, out_, seen = self.run_main()
        self.assertEqual((rc, seen[0][1]), (0, []))
        self.assertIn("single-field modes", out_)

    def test_json_shape(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "r.json"
            rc, *_ = self.run_main("--fields", "multi", "--json", str(path))
            import json
            d = json.loads(path.read_text())
        self.assertEqual((rc, sorted(d)), (0, ["lines", "results"]))
        self.assertEqual(list(d["results"]), ["87"])


class RealPack(unittest.TestCase):
    """The first mode whose sampled group has monsters fights its own waves; the first mode whose groups all have
    none fights a team. Skipped without the decoded pack."""

    @classmethod
    def setUpClass(cls):
        # the process's own pack, not the hot-update switch: host caches (the schema pool) are per process, so
        # switching packs here breaks any test that ran before on the other one
        try:
            from gamelab.sim import host
            if not host.available():
                raise unittest.SkipTest("no decoded pack")
            cls.runner = ms.Runner(ms.new_loaded)
        except (ImportError, OSError) as e:
            raise unittest.SkipTest(str(e))
        cls.modes = ms.groups_by_mode(cls.runner.lua)

    def test_waves_and_team_modes(self):
        lua = self.runner.lua
        waves = next((m, gs[0]) for m, gs in self.modes.items() if not ms.monsterless(lua, gs[0]))
        team = next(m for m, gs in self.modes.items() if all(ms.monsterless(lua, g) for g in gs))
        res = ms.run_modes(self.runner, {waves[0]: [waves[1]], team: ms.sample(self.modes[team], 2)}, 12345)
        self.assertEqual(ms.mode_verdict(r[1] for r in res[waves[0]]), "waves", res[waves[0]])
        self.assertEqual(ms.mode_verdict(r[1] for r in res[team]), "team", res[team])


if __name__ == "__main__":
    unittest.main()
