"""OPT-47 step 9c: `lineup.field_npcs` and the NPC units `_play` adds to every battle it builds.

Synthetic: `field_npcs` runs on a real lupa runtime with a hand-written `ed.lookupBattleConfig` (as test_multi_field);
`_play` runs on the fakes of test_lineup_history with `lineup.field_npcs` patched.
"""
import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from tools import history, lineup
from tests import test_history_rebuild as rebuild  # the module, so its test classes are not collected here
from tests.test_lineup_history import Base, make_data

STUB = """
ed = {}
local flags = {NPCNotCount = true, NPCChangeSlot = false}
local function field(list, nc, cs)
  return {BattleSceneID = 1, MonsterWaveIDs = {1}, NPCList = list, NPCNotCount = nc, NPCChangeSlot = cs}
end
local data = {
  BattleGroup = {
    [1] = {FieldIDs = {101}},
    [2] = {FieldIDs = {101, 102}},
    [3] = {FieldIDs = {103}},
    [4] = {FieldIDs = {104}},
    [5] = {FieldIDs = {105}},
    [6] = {FieldIDs = {106}},
    [7] = {FieldIDs = {107}},
    [8] = {FieldIDs = {108}},
    [9] = {FieldIDs = {109}},
  },
  BattleField = {
    [101] = field(nil, nil, nil),
    [102] = field({20, 6, 21, 3}, true, false),
    [103] = field({}, true, false),
    [104] = field({20, 6, 21}, true, false),
    [105] = field({99, 6}, true, false),
    [106] = field({20, 0}, true, false),
    [107] = field({20, 6, 21, 6}, true, false),
    [108] = field({20, 6}, false, false),
    [109] = field({20, 6}, true, true),
  },
  BattleStaticUnit = {[20] = {UnitID = 7020}, [21] = {UnitID = 7021}},
}
ed.EBattlePattern = {Defend = 1}
data.BattleGroup[20] = {PatternType = 1, PatternParam = {5032341, 3, 5}}
data.BattleGroup[21] = {PatternType = 1, PatternParam = {5032341, 3}}
data.BattleGroup[22] = {PatternType = 1}
data.BattleGroup[23] = {PatternType = 7, PatternParam = {9, 9, 5}}
ed.lookupBattleConfig = function(t, f, id) local r = data[t][id]; return r and r[f] end
"""


def lua_stub():
    from lupa import lua54
    lua = lua54.LuaRuntime()
    lua.execute(STUB)
    return lua


class FieldNpcs(unittest.TestCase):
    def test_nil_and_empty_list_give_nothing(self):
        lua = lua_stub()
        self.assertEqual(lineup.field_npcs(lua, 1), ())
        self.assertEqual(lineup.field_npcs(lua, 3), ())

    def test_k_picks_the_kth_field(self):
        lua = lua_stub()
        self.assertEqual(lineup.field_npcs(lua, 2), ())
        self.assertEqual(lineup.field_npcs(lua, 2, 1), ())
        self.assertEqual(lineup.field_npcs(lua, 2, 2), ((20, 7020, 6), (21, 7021, 3)))

    def test_refusals_name_the_field_and_the_cause(self):
        lua = lua_stub()
        for group, cause in ((4, "odd length"), (5, "not in the config"), (6, "square 0"), (7, "two NPCs"),
                             (8, "NPCNotCount"), (9, "NPCChangeSlot")):
            with self.subTest(group=group):
                with self.assertRaises(ValueError) as cm:
                    lineup.field_npcs(lua, group)
                self.assertIn(cause, str(cm.exception))
                self.assertIn(f"BattleGroup {group} field 1", str(cm.exception))


class DefendSquares(unittest.TestCase):
    """OPT-76: the square the engine puts a Defend group's crystal on."""

    def test_a_defend_group_holds_its_square(self):
        self.assertEqual(lineup.defend_squares(lua_stub(), 20), (5,))

    def test_another_pattern_or_none_holds_nothing(self):
        lua = lua_stub()
        self.assertEqual(lineup.defend_squares(lua, 23), ())  # its PatternParam[3] is something else
        self.assertEqual(lineup.defend_squares(lua, 1), ())

    def test_a_defend_group_without_the_parameter_is_refused_by_name(self):
        for group in (21, 22):
            with self.subTest(group=group), self.assertRaisesRegex(ValueError, f"BattleGroup {group}.*PatternParam"):
                lineup.defend_squares(lua_stub(), group)


class Play(Base):
    def play(self, npcs=None, **task):
        seen = []
        lineup._W["npcs"] = {}  # a fresh cache per play: the lookup is cached per (group, field)
        self.host.run = lambda lua, msg, ults=None: (seen.append(msg), {"result": 1, "damage": 1, "battleSecs": 1})[1]
        if npcs is None:
            lineup._play(self.task(**task))
        else:
            with mock.patch.object(lineup, "field_npcs", return_value=npcs):
                lineup._play(self.task(**task))
        return seen

    def test_no_list_equals_field_npcs_patched_to_nothing(self):
        plain = self.play()  # the fake runtime answers "no NPCList"
        self.assertEqual(plain, self.play(npcs=()))
        self.assertFalse(any("staticUnitID" in str(u) for u in plain[0]["input"]["rounds"][0]["self"]["slotUnits"]))

    def test_one_npc_and_two_npcs_follow_every_other_unit(self):
        base = self.play()[0]["input"]["rounds"][0]["self"]["slotUnits"]
        one = self.play(npcs=((20, 7020, 6),))[0]["input"]["rounds"][0]["self"]["slotUnits"]
        self.assertEqual(one, base + [{"slotID": 6, "unitKey": {"staticUnitID": 20}}])
        two = self.play(npcs=((20, 7020, 6), (21, 7021, 3)))[0]["input"]["rounds"][0]["self"]["slotUnits"]
        self.assertEqual(two, base + [{"slotID": 6, "unitKey": {"staticUnitID": 20}},
                                      {"slotID": 3, "unitKey": {"staticUnitID": 21}}])

    def refused(self, npcs, **task):
        ran = []
        lineup._W["npcs"] = {}
        self.host.run = lambda *a, **k: ran.append(1)
        with mock.patch.object(lineup, "field_npcs", return_value=npcs):
            with self.assertRaises(ValueError):
                lineup._play(self.task(**task))
        self.assertEqual(ran, [])

    def test_hero_square_on_an_npc_square_raises_before_any_battle(self):
        self.refused(((20, 7020, 8),))  # the template's first hero is on square 8

    def test_pet_square_on_an_npc_square_raises_before_any_battle(self):
        self.refused(((20, 7020, 7),))  # the template's pet starts on square 7

    def test_subordinate_square_on_an_npc_square_raises_before_any_battle(self):
        sub = {"slotID": 13, "unitKey": {"subordinate": {"uid": 1, "tid": 77, "superior": {"player": {"uid": 1, "hid": 1}}}}}
        self.set_w(subs={1: [sub]})
        self.refused(((20, 7020, 13),))

    def test_a_unit_on_the_crystals_square_raises_before_any_battle(self):
        sub = {"slotID": 13, "unitKey": {"subordinate": {"uid": 1, "tid": 77, "superior": {"player": {"uid": 1, "hid": 1}}}}}
        self.set_w(subs={1: [sub]})
        for square in (8, 7, 13):  # the first hero's, the pet's, the second unit's
            with self.subTest(square=square), mock.patch.object(lineup, "defend_squares", return_value=(square,)):
                self.refused(())

    def test_the_crystal_is_not_sent_as_a_unit(self):
        plain = self.play()
        with mock.patch.object(lineup, "defend_squares", return_value=(6,)):
            self.assertEqual(self.play(), plain)  # the engine adds it itself

    def test_a_failed_npc_lookup_is_a_failed_battle_not_a_raise(self):
        ran = []
        lineup._W["npcs"] = {}
        self.host.run = lambda *a, **k: ran.append(1)
        with mock.patch.object(lineup, "field_npcs", side_effect=ValueError("BattleGroup 1 field 1: odd length")):
            res = lineup._play(self.task())
        self.assertIsNone(res[3])
        self.assertEqual((res[4], ran), (0, []))

    def test_cache_is_per_group_and_field_and_cleared_by_init(self):
        calls = []
        with mock.patch.object(lineup, "field_npcs", side_effect=lambda lua, g, k: calls.append((g, k)) or ()):
            self.host.run = lambda *a, **k: {"result": 1, "damage": 1, "battleSecs": 1}
            lineup._play(self.task(group=1))
            lineup._play(self.task(group=1, seed=8))
            lineup._play(self.task(group=2))
            lineup._W["team"]["field"] = 2
            lineup._play(self.task(group=2))
            self.assertEqual(calls, [(1, 1), (2, 1), (2, 2)])
            # `_init` builds a new runtime and clears the cache (its heavy parts replaced by fakes)
            with mock.patch("gamelab.sim.host.new_runtime", return_value=object()), \
                    mock.patch("gamelab.sim.host.load"), mock.patch("gamelab.sim.host.pool") as pool, \
                    mock.patch("google.protobuf.message_factory.GetMessageClass"), \
                    mock.patch.dict(os.environ):  # `_init` sets GAMELAB_WORK_DIR; do not leak it to later tests
                lineup._init("/nonexistent", b"", lineup._W["team"], {})
            self.assertEqual(lineup._W["npcs"], {})


class History(Base):
    run_log, merged = rebuild.Rebuild.run_log, rebuild.Rebuild.merged

    def setUp(self):
        super().setUp()
        self.hist = Path(self._tmp.name) / "hist"

    def test_row_units_hold_no_npc_and_the_rebuilt_battle_has_the_logged_hash(self):
        npcs = ((20, 7020, 6),)
        self.host.run = lambda lua, msg, ults=None: {"result": 1, "damage": 1, "battleSecs": 1}
        with mock.patch.object(lineup, "field_npcs", return_value=npcs):
            (key,), _ = self.merged(lambda: lineup._play(self.task()))
            with history.Store(self.hist) as st:
                units, logged = st.db.execute("SELECT units, input_hash FROM battles").fetchone()
                r = history.rebuild(st, key)
            self.assertNotIn("20", units)
            self.assertEqual(len(__import__("json").loads(units)), 6)  # five heroes and the pet, no NPC
            lineup._close_log()
            lineup._W.update(data=type(make_data()).FromString(r["data"]), team=r["team"], roster=r["roster"],
                             ults=r["ults"], npcs={})
            self.hist = Path(self._tmp.name) / "hist2"
            self.merged(lambda: lineup._play(r["task"]))
        with history.Store(self.hist) as st:
            (again,), = st.db.execute("SELECT input_hash FROM battles").fetchall()
        self.assertEqual(again, logged)
