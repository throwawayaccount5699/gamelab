"""OPT-77, batch `pve`: its sources on a made-up context, its rows against the client's Lua (skipped without the pack)."""
import unittest
from types import SimpleNamespace as NS

from gamelab.client.readings import pve
from tests.readings_checks import UID, Ctx, OnThePack, expand

HARVEST = dict(schedules={"ProgressionBar": [{"ID": 5, "ParamID": 2, "ScheduleClientType": 14},
                                             {"ID": 6, "ParamID": 3, "ScheduleClientType": 9}]},
               tables={"ProgressionBar": {2: {"TypeParam": 7}}, "HarvestGodMiscS": {7: {"BossID": 40}}},
               enums={"ScheduleClientType": {"ScheduleClientType_HarvestGod": 14}})


def floors(n, locked=()):
    return {i: {"UnlockCondition": "ed.X()" if i in locked else "true"} for i in range(1, n + 1)}


def tower(typ, level, is_open=True):
    return NS(tower=NS(typ=typ, level=level), isOpen=is_open)


class Sources(unittest.TestCase):
    def args(self, module, action, ctx):
        return [a.args for a in expand(pve, (module, action), ctx)]

    def test_tower_floors_around_the_next_one(self):
        ctx = Ctx({"TowerFloor": {108: {1: floors(200, locked=(22,)), 2: floors(10), 3: floors(9), 4: floors(9)}}},
                  replies={("tower", "openPanel"): [NS(seasonType=108, towerEntries=[
                      tower(1, 20), tower(2, 10), tower(3, 0), tower(4, 5, is_open=False)])]})
        self.assertEqual(self.args("tower", "queryTower", ctx),
                         [(1, [18, 19, 20, 21, 23, 24, 25, 26]), (2, [7, 8, 9, 10]), (3, [1, 2, 3, 4, 5, 6])])
        self.assertEqual(self.args("tower", "queryTower", Ctx()), [])

    def test_abyss_floors_up_to_the_next_one(self):
        for passed, want in ((0, [1]), (12, [10, 11, 12, 13]), (150, [147, 148, 149, 150])):
            ctx = Ctx({"Abyss": floors(150)}, replies={("abyss", "openPanel"): [NS(abyssLevel=NS(passedLevel=passed))]})
            self.assertEqual(self.args("abyss", "queryLevel", ctx), [(want,)])
        self.assertEqual(self.args("abyss", "queryLevel", Ctx({"Abyss": floors(150)})), [])

    def test_endless_seasons_and_their_phase(self):
        phases = {108: {1: {"OpenTs": 0, "CloseTs": 899}, 2: {"OpenTs": 900, "CloseTs": 2000}}}
        login = NS(user=NS(stages=[NS(season=1), NS(season=108), NS(season=107)]))
        self.assertEqual(self.args("stage", "openEndLessPanel", Ctx({"SeasonPhase": phases}, login=login)), [(None, 108, 2)])
        ctx = Ctx(schedules={"StageEndless": [{"ID": 52, "ParamID": 0}]}, login=login)
        self.assertEqual(self.args("stage", "openEndLessPanel", ctx), [(None, 1, 0)])

    def test_open_schedules_give_their_param_once(self):
        ctx = Ctx(schedules={"TowerRaid": [{"ID": 1, "ParamID": 9}, {"ID": 2, "ParamID": 8}, {"ID": 3, "ParamID": 9}]})
        self.assertEqual(self.args("towerRaid", "openPanel", ctx), [(8,), (9,)])
        self.assertEqual(self.args("towerRaid", "openPanel", Ctx()), [])

    def test_more_sets_than_the_bound_are_given_for_the_session_to_count(self):
        source, = (s for s in pve.SOURCES if s.key == ("megaBoss", "openPanel"))
        many = [{"ID": i, "ParamID": i} for i in range(source.limit + 5)]
        self.assertEqual(len(expand(pve, source.key, Ctx(schedules={"MegaBoss": many}))), source.limit + 5)

    def test_the_mega_bosses_health_is_one_request(self):
        ctx = Ctx(schedules={"MegaBoss": [{"ID": 6, "ParamID": 2}, {"ID": 7, "ParamID": 1}]})
        self.assertEqual(self.args("megaBoss", "loadBossHp", ctx), [([1, 2],)])
        self.assertEqual(self.args("megaBoss", "loadBossHp", Ctx()), [])

    def test_boss_rush_puts_the_span_where_the_sender_reads_it(self):
        got, = expand(pve, ("bossRush", "openPanel"), Ctx(schedules={"BossRush": [{"ID": 1, "ParamID": 24}]}))
        self.assertEqual((got.args, got.prime.endswith("bossRushSpanID = 24")), ((), True))

    def test_an_activity_is_found_by_its_open_schedule(self):
        ctx = Ctx({"Activity": {70: {"ScheduleID": 3}, 71: {"ScheduleID": 4}, 72: {}}},
                  schedules={"GymChallenge": [{"ID": 4, "ParamID": 25}]})
        self.assertEqual(self.args("gymChallenge", "openPanel", ctx), [(71,)])

    def test_only_the_harvest_gods_bar(self):
        got, = expand(pve, ("harvestGod", "openPanel"), Ctx(**HARVEST))
        self.assertEqual((got.label, got.prime.endswith(f"progressBarId = 2; m.currentVisitUID = {UID}")), ("bar 2", True))
        got, = expand(pve, ("harvestGod", "loadBossHp"), Ctx(**HARVEST))
        self.assertTrue(got.prime.endswith("bossId = 40"))
        self.assertEqual(self.args("harvestGod", "openAchvPanel", Ctx(**HARVEST)), [({"barID": 2, "uid": UID},)])
        self.assertEqual(self.args("crisisIncident", "openPanel", Ctx(**HARVEST)), [(None, True)])
        self.assertEqual(self.args("crisisIncident", "openPanel", Ctx(enums=HARVEST["enums"])), [])

    def test_dungeon_groups_that_were_entered_and_the_dungeon_in_progress(self):
        ctx = Ctx({"Dungeon": {101: {"Group": 1}, 102: {"Group": 1}, 301: {"Group": 3}}},
                  replies={("dungeon", "openPanel"): [NS(curId=0), NS(curId=301)]},
                  login=NS(user=NS(dungeon=NS(enteredDgIDs=[102, 101, 301, 999]))))
        self.assertEqual(self.args("dungeon", "openPanel", ctx), [(1,), (3,)])
        self.assertEqual(self.args("dungeon", "query", ctx), [(301,)])

    def test_stages_with_a_friend_on_them_highest_first(self):
        ctx = Ctx(replies={("stage", "openPanel"): [NS(pointCnts=[NS(point=4, cnt=1), NS(point=9, cnt=2), NS(point=7, cnt=0)])]})
        self.assertEqual(self.args("stage", "openFriendAndGuildPanel", ctx), [(9,), (4,)])

    def test_members_of_the_raid_team_are_labelled_without_their_uid(self):
        ctx = Ctx(replies={("towerRaid", "openPanel"): [NS(towerRaid=NS(id=8), team=NS(members=[NS(uid=UID)]))]})
        self.assertEqual(self.args("towerRaid", "query", ctx), [(UID, 8)])

    def test_own_damage(self):
        self.assertEqual(self.args("disaster", "queryUserInfo", Ctx()), [(UID,)])


A = pve.Args


class Pack(OnThePack, unittest.TestCase):
    batch, module = "pve", pve
    samples = {
        (("tower", "queryTower"), "floors"): [A((2, [4, 5, 6]))], (("abyss", "queryLevel"), "floors"): [A(([7, 8],))],
        (("stage", "openEndLessPanel"), "seasons"): [A((None, 1, 0)), A((None, 108, 2))],
        (("stage", "openFriendAndGuildPanel"), "stages"): [A((900,))], (("towerRaid", "openPanel"), "raids"): [A((9,))],
        (("towerRaid", "query"), "members"): [A((UID, 9))], (("megaBoss", "openPanel"), "bosses"): [A((3,))],
        (("megaBoss", "loadBossHp"), "bosses"): [A(([3, 4],))],
        (("bossRush", "openPanel"), "spans"): expand(pve, ("bossRush", "openPanel"),
                                                     Ctx(schedules={"BossRush": [{"ID": 1, "ParamID": 24}]})),
        (("gymChallenge", "openPanel"), "activities"): [A(next(r for r in pve.ROWS if r.module == "gymChallenge").args)],
        (("playLab", "openPanel"), "activities"): [A(next(r for r in pve.ROWS if r.module == "playLab").args)],
        (("iceBlock", "openPanel"), "spans"): [A((1,))], (("miniStory", "openPanel"), "groups"): [A((24,))],
        (("harvestGod", "openPanel"), "bars"): expand(pve, ("harvestGod", "openPanel"), Ctx(**HARVEST)),
        (("harvestGod", "loadBossHp"), "bosses"): expand(pve, ("harvestGod", "loadBossHp"), Ctx(**HARVEST)),
        (("harvestGod", "openAchvPanel"), "bars"): expand(pve, ("harvestGod", "openAchvPanel"), Ctx(**HARVEST)),
        (("crisisIncident", "openPanel"), "incident"): [A((None, True))], (("disaster", "queryUserInfo"), "own"): [A((UID,))],
        (("dungeon", "openPanel"), "groups"): [A((3,))], (("dungeon", "query"), "current"): [A((7,))]}


if __name__ == "__main__":
    unittest.main()
