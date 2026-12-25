"""gamelab.server.battle: the campaign battle builders (SRV-16 step 1), on a hand-built schema (tests/stage_schema)."""
import unittest
from unittest import mock

from gamelab.server import battle
from tests.stage_schema import classes
from tools import lineup

cls = classes()
UID = 5


def login(**kw):
    u = cls("cs_common.Dn_User")(uid=UID)
    for tid, lv in ((101, 400), (102, 410), (103, 420)):
        u.heroes.add(tid=tid, level=lv)
    u.jobEquips.add(a=1, b=[611111])
    u.epEquip.jobEquips.add(a=1, b=[8511111])
    u.campTalent.campTalents.add(a=2, b=[1])
    u.campPet.campPets.add(a=1, b=[90])
    u.magicTalent.talents.add(a=1, b=[18, 19])
    u.fairies.add(tid=8005, level=23)
    u.fairies.add(tid=8001, level=21)
    u.avatar.gender = 1
    u.avatar.curSlotID = 2
    u.avatar.slotSets.add(slotID=1).avatars.add(id=99)
    u.avatar.slotSets.add(slotID=2).avatars.add(id=10, params=[0.5])
    for f in kw.get("do", ()):
        f(u)
    return u


def team(slots, fairies=(), uid=0):
    """slots: [(slotID, hid)] player units; a hid of None is a monster unit."""
    t = cls("msg.FormationTeam")(teamID=1)
    for sid, hid in slots:
        s = t.slotUnits.add(slotID=sid)
        if hid is None:
            s.unitKey.monster = 7
        else:
            s.unitKey.player.hid = hid
            s.unitKey.player.uid = uid
    for fid in fairies:
        t.fairies.add(fairyID=fid)
    return t


class PlayerSet(unittest.TestCase):
    def build(self, t, u=None, buffs=()):
        return battle.player_set(cls, u or login(), t, list(buffs))

    def test_heroes_keep_team_order_not_slot_order(self):
        p = self.build(team([(5, 103), (1, 101), (3, 102)]))
        self.assertEqual([h.tid for h in p.heroes], [103, 101, 102])
        self.assertEqual((p.uid, p.isLeader), (UID, True))

    def test_non_player_unit_kept_in_team_adds_no_hero(self):
        t = team([(1, 101), (2, None)])
        p = self.build(t)
        self.assertEqual([h.tid for h in p.heroes], [101])
        self.assertEqual(len(t.slotUnits), 2)

    def test_fairy_the_login_lacks_is_skipped_and_none_works(self):
        p = self.build(team([(1, 101)], fairies=[8005, 9999]))
        self.assertEqual([(f.tid, f.level) for f in p.fairies], [(8005, 23)])
        self.assertEqual(len(self.build(team([(1, 101)])).fairies), 0)

    def test_cur_slot_without_entry_gives_gender_only(self):
        p = self.build(team([(1, 101)]), login(do=[lambda u: setattr(u.avatar, "curSlotID", 7)]))
        self.assertEqual((p.curAvatarSet.gender, len(p.curAvatarSet.curAvatars)), (1, 0))
        p = self.build(team([(1, 101)]))
        self.assertEqual([a.id for a in p.curAvatarSet.curAvatars], [10])

    def test_buffs(self):
        self.assertEqual(len(self.build(team([(1, 101)])).buffs), 0)
        p = self.build(team([(1, 101)]), buffs=[(98, [16]), (99, [1, 2])])
        self.assertEqual([(b.id, list(b.params)) for b in p.buffs], [(98, [16]), (99, [1, 2])])


class Builders(unittest.TestCase):
    def test_bt_data_has_oppo_even_if_empty(self):
        p = battle.player_set(cls, login(), team([(1, 101)]), [])
        d = battle.bt_data(cls, 17, 123, 4, 5, UID, p)
        self.assertTrue(d.HasField("oppo"))
        self.assertEqual((d.mode, d.seed, d.groupID, d.attrRuleID, d.realUID), (17, 123, 4, 5, UID))
        self.assertEqual(len(d.self.players), 1)
        self.assertEqual(d.influenceID, 0)

    def test_input_round_sorts_slots_and_takes_config(self):
        t = team([(5, 103), (1, 101), (3, 102)], fairies=[8005])
        cr = cls("msg.BtEndBattleRound")(roundID=1, fieldTid=99, ops=[7, 8], result=1, damage=50)
        r = battle.input_round(cls, cr, t, 11, 22, [31, 32])
        self.assertEqual([s.slotID for s in r.self.slotUnits], [1, 3, 5])
        self.assertEqual([s.slotID for s in t.slotUnits], [5, 1, 3])  # the caller's team is not changed
        self.assertEqual((r.roundID, r.fieldTid, r.sceneID, r.result, r.damage), (1, 11, 22, 1, 50))
        self.assertEqual(list(r.ops), [7, 8])
        self.assertEqual((r.oppo.monster.teamID, list(r.oppo.monster.monsterWaveIDs)), (1, [31, 32]))
        self.assertEqual(r.oppoGs, 0)
        self.assertEqual(len(r.self.fairies), 1)

    def test_bt_msg(self):
        p = battle.player_set(cls, login(), team([(1, 101)]), [])
        d = battle.bt_data(cls, 17, 1, 2, 3, UID, p)
        r = cls("msg.BtInputRound")(roundID=1)
        m = battle.bt_msg(cls, d, [r])
        self.assertEqual(m.data.SerializeToString(), d.SerializeToString())
        self.assertEqual([x.roundID for x in m.input.rounds], [1])

    def test_bt_output_bytes_empty_table_unknown_key(self):
        out = {"result": 1, "damage": 77, "mystery": 5, "items": [{"id": 3, "blob": b"\x00\xff", "x": {}}, {}],
               "ext": {}, "btSvrVersion": 125010, 4: "nonstring"}
        o = battle.bt_output(cls, out, 2)
        self.assertEqual((o.result, o.damage, o.btSvrVersion, o.control), (1, 77, 125010, 2))
        self.assertEqual(o.items[0].blob, b"\x00\xff")


class Pin(unittest.TestCase):
    def test_account_parts_equal_refresh_account(self):
        u = login()
        t = team([(1, 101), (2, 102)], fairies=[8005])
        mine = battle.player_set(cls, u, t, [])
        # a stale template for the same team: other values in every account part
        d = cls("msg.BtData")(seed=7)
        old = d.self.players.add(uid=1, isLeader=True)
        old.jobEquips.add(a=9)
        old.epJobEquips.add(a=9)
        old.campPets.add(a=9)
        old.magicTalents.add(a=9)
        old.curAvatarSet.curAvatars.add(id=1)
        old.fairies.add(tid=8005, level=1)
        new, _ = lineup.refresh_account(d, u)
        theirs = new.self.players[0]
        parts = {"uid": "uid", "curAvatarSet": "curAvatarSet", "jobEquips": "jobEquips",
                 "epJobEquips": "epJobEquips", "campTalents": "campTalents", "campPets": "campPets",
                 "magicTalents": "magicTalents", "fairies": "fairies"}
        self.assertEqual(set(parts), set(lineup.ACCOUNT_PARTS))
        for name in lineup.ACCOUNT_PARTS:
            a, b = getattr(mine, name), getattr(theirs, name)
            if isinstance(a, int):
                pass
            elif hasattr(a, "SerializeToString"):
                a, b = a.SerializeToString(), b.SerializeToString()
            else:
                a, b = [x.SerializeToString() for x in a], [x.SerializeToString() for x in b]
            self.assertEqual(a, b, name)


class Problems(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(battle.formation_problems(login(), team([(1, 101), (2, 102)], uid=UID)), [])

    def test_each_reason(self):
        u = login()
        self.assertEqual(battle.formation_problems(u, team([(1, 555)])), [battle.HERO_NOT_IN_LOGIN])
        self.assertEqual(battle.formation_problems(u, team([(1, 101), (2, 101)])), [battle.HERO_TWICE])
        self.assertEqual(battle.formation_problems(u, team([(1, 101)], uid=UID + 1)), [battle.OTHER_UID])
        self.assertEqual(battle.formation_problems(u, team([(1, None)])), [battle.NO_PLAYER_UNIT])

    def test_empty_team(self):
        self.assertEqual(battle.formation_problems(login(), cls("msg.FormationTeam")()), ["no player unit"])


class EngineHotfix(unittest.TestCase):
    """The hotfix mode an Engine asks the host for (SIM-21); no runtime is started."""

    def modes(self, eng):
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("lupa missing")
        with mock.patch.object(host, "new_runtime", side_effect=lambda **kw: object()) as new, \
                mock.patch.object(host, "load"), mock.patch.object(host, "lua_shape", return_value={}), \
                mock.patch.object(host, "run", side_effect=RuntimeError("boom")):
            eng._runtime()
            eng._runtime()
            with self.assertRaises(battle.EngineError):
                eng.run(object())  # drops the runtime
            eng._runtime()
        return [c.kwargs for c in new.call_args_list]

    def test_default_is_the_hosts(self):
        self.assertEqual(self.modes(battle.Engine()), [{"hotfix": None}] * 2)

    def test_off_also_after_an_error(self):
        self.assertEqual(self.modes(battle.Engine(hotfix="off")), [{"hotfix": "off"}] * 2)


if __name__ == "__main__":
    unittest.main()
