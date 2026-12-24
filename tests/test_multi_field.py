"""tools.multi_field (SIM-16 step 1). Synthetic ids; the real-pack test is skipped on a bare runner."""
import contextlib
import copy
import io
import os
import re
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from tools import multi_field as mf

STUB = """
ed = {}
local data = {
  BattleGroup = {
    [9001] = {Mode = 7, FieldIDs = {501}},
    [9002] = {Mode = 8, FieldIDs = {501, 502, 503}},
  },
  BattleField = {
    [501] = {BattleSceneID = 31, MonsterWaveIDs = {71, 72}},
    [502] = {BattleSceneID = 32, MonsterWaveIDs = {73}},
    [503] = {BattleSceneID = 33, MonsterWaveIDs = {74}},
  },
}
ed.GetBattleSplitIndexMap = function() return {[9001] = true, [9002] = true} end
ed.lookupBattleConfig = function(t, f, id) local r = data[t][id]; return r and r[f] end
"""


def lua_stub():
    from lupa import lua54
    lua = lua54.LuaRuntime()
    lua.execute(STUB)
    return lua


def team(slots=(1, 2), **kw):
    return {"slotUnits": [{"slotID": s, "unitKey": {"player": {"uid": 1, "hid": s}}} for s in slots], **kw}


FIELDS = [(501, 31, [71]), (502, 32, [73]), (503, 33, [74])]


class Fields(unittest.TestCase):
    def test_unknown_group(self):
        with self.assertRaises(ValueError):
            mf.fields(lua_stub(), 1)

    def test_single_field(self):
        mode, fs = mf.fields(lua_stub(), 9001)
        self.assertEqual((mode, fs), (7, [(501, 31, [71, 72])]))

    def test_three_fields(self):
        mode, fs = mf.fields(lua_stub(), 9002)
        self.assertEqual(mode, 8)
        self.assertEqual([f[0] for f in fs], [501, 502, 503])
        self.assertEqual(fs[2], (503, 33, [74]))


class Rounds(unittest.TestCase):
    def test_builds_one_round_per_field(self):
        out = mf.rounds(FIELDS, [team(), team((3,)), team((4,))])
        self.assertEqual([r["roundID"] for r in out], [1, 2, 3])
        self.assertEqual([r["fieldTid"] for r in out], [501, 502, 503])
        self.assertEqual([r["sceneID"] for r in out], [31, 32, 33])
        self.assertEqual([r["self"]["teamID"] for r in out], [1, 2, 3])
        self.assertEqual(out[1]["oppo"], {"monster": {"teamID": 2, "monsterWaveIDs": [73]}})

    def test_rejects(self):
        with self.assertRaisesRegex(ValueError, "2 teams for 3 fields"):
            mf.rounds(FIELDS, [team(), team()])
        with self.assertRaises(ValueError):
            mf.rounds(FIELDS, [])
        with self.assertRaisesRegex(ValueError, "no slotUnits"):
            mf.rounds(FIELDS[:1], [{"slotUnits": []}])
        with self.assertRaisesRegex(ValueError, "no slotUnits"):
            mf.rounds(FIELDS[:1], [{}])
        with self.assertRaisesRegex(ValueError, "slot twice"):
            mf.rounds(FIELDS[:1], [team((1, 1))])
        with self.assertRaisesRegex(ValueError, "teamID 2"):
            mf.rounds(FIELDS[:1], [team(teamID=2)])
        with self.assertRaisesRegex(ValueError, "1 opponents for 3 fields"):
            mf.rounds(FIELDS, [team(), team(), team()], [None])

    def test_accepts_one_hero_in_two_teams_and_one_field(self):
        out = mf.rounds(FIELDS[:2], [team((1,)), team((1,))])
        self.assertEqual(out[0]["self"]["slotUnits"], out[1]["self"]["slotUnits"])
        self.assertEqual(len(mf.rounds(FIELDS[:1], [team(teamID=1)])), 1)

    def test_opponent_replaces_one_round(self):
        opp = {"team": {"teamID": 2, "slotUnits": [{"slotID": 1}]}}
        out = mf.rounds(FIELDS[:2], [team(), team()], [None, opp])
        self.assertIn("monster", out[0]["oppo"])
        self.assertEqual(out[1]["oppo"], opp)

    def test_arguments_unchanged(self):
        teams, opps = [team(), team()], [None, {"team": {"teamID": 2}}]
        before = copy.deepcopy((FIELDS, teams, opps))
        out = mf.rounds(FIELDS[:2], teams, opps)
        out[0]["self"]["slotUnits"].clear()
        out[1]["oppo"]["team"]["teamID"] = 9
        self.assertEqual((FIELDS, teams, opps), before)

    def test_team_units(self):
        self.assertEqual(mf.team_units([{"tid": 5}, {"tid": 6}], uid=2),
                         [{"slotID": 1, "unitKey": {"player": {"uid": 2, "hid": 5}}},
                          {"slotID": 2, "unitKey": {"player": {"uid": 2, "hid": 6}}}])
        self.assertEqual(mf.team_units([{"tid": 5}], slots=[4])[0]["slotID"], 4)


class Command(unittest.TestCase):
    def run_main(self, env):
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        err, out = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                code = mf.main([])
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        return code, out.getvalue(), err.getvalue()

    def test_empty_work_folder_exits_1_with_reason(self):
        with tempfile.TemporaryDirectory() as t:
            code, out, err = self.run_main({"GAMELAB_WORK_DIR": t})
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("no decoded pack", err)


class Builders(unittest.TestCase):
    def test_slot_without_slot_id_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "no slotID"):
            mf.rounds(FIELDS[:1], [{"slotUnits": [{"unitKey": {}}]}])

    def test_try_build_none_on_mismatch(self):
        ok = (team(), None)
        self.assertEqual(len(mf.try_build(FIELDS[:2], [ok, ok], lambda x: x)), 2)
        self.assertIsNone(mf.try_build(FIELDS[:2], [ok], lambda x: x))  # field count differs
        self.assertIsNone(mf.try_build(FIELDS[:1], [(team(teamID=2), None)], lambda x: x))  # teamID not its position
        self.assertIsNone(mf.try_build(FIELDS[:1], [({"slotUnits": [{"unitKey": {}}]}, None)], lambda x: x))

    def test_wave_counts_rounds_and_battles(self):
        # a 2-round battle where both rounds send only the first wave: 2 rounds, 1 battle
        two = (73, [([1], [1, 2]), ([3], [3, 4])])
        one = (5, [([1, 2], [1, 2])])
        odd = (5, [([9], [1, 2])])
        c = mf.wave_counts([two, one, odd])
        self.assertEqual((c["monster"], c["whole"], c["other"]), (4, 1, 1))
        self.assertEqual(dict(c["first"]), {73: 2})
        self.assertEqual(c["first_battles"], 1)

    def test_message_data_block_takes_group_not_mode(self):
        from gamelab.sim import host
        with mock.patch.object(host, "build", lambda d: d):
            m = mf.message(lua_stub(), 9002, [{"tid": 1}], [{"slotUnits": mf.team_units([{"tid": 1}])}] * 3, 5)
        self.assertEqual((m["data"]["groupID"], m["data"]["mode"], m["data"]["seed"]), (9002, 8, 5))
        self.assertEqual([r["roundID"] for r in m["input"]["rounds"]], [1, 2, 3])

    def test_scope(self):
        # modes 7 (one single-field group) and 8 (one three-field group; two of its fields have one wave)
        t = mf.scope(lua_stub())
        self.assertEqual(t, (1, 1, 1, 8, 1, 3, 2))
        self.assertIn("modes with only multi-field groups 1", mf.scope_line(t))

    def test_report_lines_hold_counts_and_modes_only(self):
        s = {"battles": 3, "other_pack": 1, "rounds": 4, "not_built": 0, "named_ok": 4, "team_ok": 2,
             "built_rounds": 4, "team_opp": 1, "whole_ok": 3, "differing": __import__("collections").Counter(ops=1),
             "single_whole": 2, "single_total": 3, "ops": 1, "ops_first": 0, "replay_ok": 1, "replay_noops": 1,
             "n_multi": 1, "rebuilt_ok": 1, "alone_ok": 2, "alone_n": 2,
             "waves": mf.wave_counts([(73, [([1], [1, 2])]), (5, [([1], [1])])])}
        lines = mf.report_lines(s)
        self.assertEqual(len(lines), 11)
        for line in lines:  # words, counts and mode numbers: no long ids, no paths
            self.assertIsNone(re.search(r"\d{5,}|/", line), line)
        self.assertIn("(modes 73)", "\n".join(lines))


class CommandRefusals(unittest.TestCase):
    def run_main(self, key, root):
        from gamelab.server import codec
        from gamelab.sim import host
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out), \
                mock.patch("tools.mode_smoke.use_hotupdate_pack"), \
                mock.patch.object(host, "available", lambda: True), \
                mock.patch.object(codec, "request_key", lambda: key):
            code = mf.main(["--root", root])
        return code, out.getvalue(), err.getvalue()

    def test_no_key_exits_1(self):
        with tempfile.TemporaryDirectory() as t:
            code, out, err = self.run_main(None, t)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no request key", err)

    def test_no_captures_exits_1(self):
        with tempfile.TemporaryDirectory() as t:
            code, out, err = self.run_main(b"k", t)
            code2, _, err2 = self.run_main(b"k", str(Path(t) / "absent"))
        self.assertEqual((code, out, code2), (1, "", 1))
        self.assertIn("no official gate connection", err)
        self.assertIn("not a folder of capture folders", err2)


class RealPack(unittest.TestCase):
    def test_single_field_group_equals_host_stage(self):
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack")
        lua = host.new_runtime()
        host.load(lua)
        gid = lua.eval("""function()
          local L = ed.lookupBattleConfig
          for g in pairs(ed.GetBattleSplitIndexMap('BattleGroup')) do
            local f = L('BattleGroup', 'FieldIDs', g)
            if f ~= nil and #f == 1 then return g end
          end end""")()
        heroes = [{"tid": t, "level": 100, "quality": 4} for t in range(1, 4)]
        built = mf.message(lua, gid, heroes, [{"slotUnits": mf.team_units(heroes)}], 5)
        staged = host.stage(lua, gid, heroes, 5)
        self.assertEqual(built["data"], staged["data"])
        self.assertEqual(built["input"], staged["input"])
        r, st = built["input"]["rounds"][0], staged["input"]["rounds"][0]
        self.assertEqual((r["roundID"], r["sceneID"], r["fieldTid"]), (st["roundID"], st["sceneID"], st["fieldTid"]))

if __name__ == "__main__":
    unittest.main()
