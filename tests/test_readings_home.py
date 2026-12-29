"""Batch `home` of the readings (OPT-77): the player's own homesteads, his mine and the events, on made-up contexts, and the
batch's rows against the client's own Lua. Every number here is made up."""
import unittest
from types import SimpleNamespace as N

from gamelab.client.readings import Args, home
from tests.readings_checks import UID, Ctx, OnThePack, expand

ENUMS = {"HSBuildingType": {"HSBuildingType_MsgBoard": 16, "HSBuildingType_MusicPlayer": 23}}
TABLES = {"HomesteadBuilding": {4: {"HSBuildingType": 16}, 5: {"HSBuildingType": 23}, 6: {"HSBuildingType": 1}},
          "Homestead": {2: {"MapID": 30}, 3: {"MapID": 31}},
          "Tycoon": {1: {"WishHubID": 0, "RecordExpireDays": 5}, 2: {"WishHubID": 8, "RecordExpireDays": 5}},
          "Deck": {1: {"WishHubID": 9}},
          "SpringFish": {1: {"TypeItem": {1: 50, 2: 60, 3: 51, 4: 61}}}}
HOMES = [N(id=2, econBuildings=[N(buildID=6), N(buildID=4)]), N(id=3, econBuildings=[N(buildID=6)])]
NO_SITE = N(uid=0, id=0)


def ctx(homes=HOMES, histories=(), mine=None, passes=(), **kw):
    user = N(homestead=N(hsEconomy=homes, templateHistories=histories), mine=mine, battlePasses=passes)
    return Ctx(login=N(user=user), enums=ENUMS, tables=TABLES, **kw)


def args(key, c):
    return [a.args for a in expand(home, key, c)]


def running(*names, param=1):
    return {n: [{"ID": 70, "ParamID": param}] for n in names}


class Homestead(unittest.TestCase):
    def test_the_ids_are_those_of_the_players_own_homesteads_from_the_login(self):
        self.assertEqual(args(("homestead", "query"), ctx()), [(2,), (3,)])
        self.assertEqual(args(home.SUMMARY, ctx()), [([UID],)])
        for key in (("homestead", "query"), home.SUMMARY):
            self.assertEqual(args(key, ctx(homes=[])), [])

    def test_a_building_that_is_not_there_is_not_asked_about(self):
        visits, music = ("homesteadSocial", "queryVisitRecords"), ("musicPlayer", "openPanel")
        self.assertEqual([args(k, ctx()) for k in (visits, music)], [[(2,)], []])
        self.assertEqual(args(music, ctx(homes=[N(id=3, econBuildings=[N(buildID=5)])])), [()])

    def test_an_invasion_is_asked_for_on_the_map_of_the_homestead_that_has_one(self):
        def social(uid, *states):
            return N(uid=uid, hsSocialList=[N(hsID=i, darkInvasionState=s) for i, s in states])
        c = ctx(replies={home.SUMMARY: [N(hsSummaries=[social(UID, (2, 0), (3, 1)), social(5, (2, 1))])]})
        self.assertEqual([a.prime for a in expand(home, home.INVASION, c)], [home.ON_MAP % 31])
        self.assertEqual(args(home.INVASION, ctx()), [])

    def test_the_helpers_only_while_the_own_call_runs(self):
        key = ("homesteadDarkInvasion", "queryCurHelpedRecords")
        for calls, want in ((0, []), (1, [()])):
            reply = N(darkInvasion=N(requestHelp=N(requestCnt=calls)))
            self.assertEqual(args(key, ctx(replies={home.INVASION: [reply]})), want)

    def test_the_own_templates_one_at_a_time(self):
        self.assertEqual(args(("homesteadTemplate", "refreshSelfHis"), ctx(histories=[N(code="a"), N(code="b")])),
                         [(["a"],), (["b"],)])


class Mine(unittest.TestCase):
    KEYS = [("mine", a) for a in ("queryWaitAtk", "queryWaitAtkDetail", "queryAtk", "queryDef")]

    def test_the_sites_and_the_own_teams_while_the_schedule_runs(self):
        mine = N(atk=N(siteIDs=[1, 2], sites=[N(siteID=1)], atking=N(uid=7, id=70)), **{"def": N(defing=N(uid=8, id=80))})
        self.assertEqual([args(k, ctx(mine=mine, schedules=running("Mine"))) for k in self.KEYS],
                         [[(2,)], [(1,), (2,)], [(7, 70)], [(8, 80)]])
        self.assertEqual([args(k, ctx(mine=mine)) for k in self.KEYS], [[]] * 4)

    def test_no_team_is_asked_for_when_none_is_out(self):
        mine = N(atk=N(siteIDs=[], sites=[], atking=NO_SITE), **{"def": N(defing=NO_SITE)})
        self.assertEqual([args(k, ctx(mine=mine, schedules=running("Mine"))) for k in self.KEYS], [[]] * 4)


class Events(unittest.TestCase):
    def test_the_id_is_the_open_schedules_and_nothing_is_asked_when_none_is_open(self):
        for module, name in (("dailyLogin", "DailyLogin"), ("galaxyFestival", "GalaxyFestival"), ("exchange", "Exchange"),
                             ("gachapon", "Gachapon")):
            with self.subTest(module):
                self.assertEqual(args((module, "openPanel"), ctx(schedules=running(name, param=4))), [(4,)])
                self.assertEqual(args((module, "openPanel"), ctx()), [])

    def test_the_wishes_of_the_events_that_have_some(self):
        for action in ("querySlot", "queryHis"):
            got = [expand(home, ("wishHub", action), ctx(schedules=s)) for s in
                   ({**running("Tycoon", param=2), **running("Deck")}, running("Tycoon"), {})]
            self.assertEqual([[(a.args, a.gate) for a in g] for g in got],
                             [[((8,), ("ScheduleType_Tycoon",)), ((9,), ("ScheduleType_Deck",))], [], []])

    def test_the_tides_and_the_own_homesteads_events(self):
        c = ctx(schedules=running("SpringFish", "HSMidautumn"))
        keys = [("springFish", "queryWaveSlot"), ("springFish", "queryUserSlot"), ("hsMidAutumn", "query")]
        self.assertEqual([args(k, c) for k in keys], [[(60,), (61,)], [(UID,)], [(UID,)]])
        self.assertEqual([args(k, ctx()) for k in keys], [[], [], []])
        self.assertEqual([args(k, ctx(homes=[], schedules=running("SpringFish", "HSMidautumn"))) for k in keys[1:]], [[], []])

    def test_the_passes_the_login_shows(self):
        self.assertEqual(args(("battlePass", "openPanel"), ctx(passes=[N(id=3), N(id=4)])), [(3,), (4,)])

    def test_the_robberies_that_can_still_be_answered_the_newest_first(self):
        now, day = 10_000_000, 86400

        def robbed(i, age, uid=5, done=False):
            return N(id=i, ts=now - age * day, beRobbed=N(oppoUID=uid, hasRevenged=done))
        records = [robbed(1, 3), robbed(2, 1), robbed(3, 6), robbed(4, 1, done=True), robbed(5, 1, uid=0)]
        c = ctx(schedules=running("Tycoon"), replies={("tycoon", "queryRecords"): [N(selfRecords=records)]}, now=now)
        self.assertEqual(args(("tycoon", "queryRevengeOppo"), c), [(UID, 2), (UID, 1)])


class Pack(OnThePack, unittest.TestCase):
    batch, module = "home", home
    samples = {
        (("homestead", "query"), "own"): [Args((2,))], (home.SUMMARY, "own"): [Args(([UID],))],
        (("homesteadSocial", "queryVisitRecords"), "own"): [Args((2,))], (("musicPlayer", "openPanel"), "placed"): [Args(())],
        (("homesteadTemplate", "refreshSelfHis"), "own"): [Args((["a"],))],
        (home.INVASION, "own"): [Args((), prime=home.ON_MAP % 3003)],
        (("homesteadDarkInvasion", "queryCurHelpedRecords"), "called"): [Args(())],
        (("dailyLogin", "openPanel"), "logins"): [Args((1,))], (("galaxyFestival", "openPanel"), "festival"): [Args((1,))],
        (("exchange", "openPanel"), "exchanges"): [Args((1,))], (("gachapon", "openPanel"), "machines"): [Args((1,))],
        (("battlePass", "openPanel"), "passes"): [Args((1,))],
        (("progressionBar", "queryProgress"), "bars"): [Args((1,), prime=home.OPENED)],
        (("mine", "queryWaitAtk"), "sites"): [Args((1,))], (("mine", "queryWaitAtkDetail"), "sites"): [Args((1,))],
        (("mine", "queryAtk"), "own"): [Args((UID, 1))], (("mine", "queryDef"), "own"): [Args((UID, 1))],
        (("wishHub", "querySlot"), "events"): [Args((1,))], (("wishHub", "queryHis"), "events"): [Args((1,))],
        (("springFish", "queryWaveSlot"), "tides"): [Args((1,))], (("springFish", "queryUserSlot"), "own"): [Args((UID,))],
        (("hsMidAutumn", "query"), "own"): [Args((UID,))], (("tycoon", "queryRevengeOppo"), "robberies"): [Args((UID, 1))]}

    def lua(self, code):
        from gamelab.sim import host
        return host.to_py(self.probe.lua.execute(code))

    def test_the_invasion_is_asked_for_with_the_homestead_of_the_map(self):
        from gamelab.sim import host
        maps = dict(self.lua("local o = {} for i, r in pairs(ed.getDataTable('Homestead')) do o[#o+1] = {i, r.MapID} end return o"))
        for hs, map_id in maps.items():
            host.trusted(self.probe.lua, home.ON_MAP % map_id)
            sent, = self.probe.emit("HomesteadDarkInvasionNet.OpenPanel", ())
            self.assertEqual(sent.body, {"openPanel": hs})

    def test_the_tides_are_the_ones_the_list_shows(self):
        items = self.lua("local r, o = ed.getDataTable('SpringFish')[1].TypeItem, {} for i, v in pairs(r) do "
                         "if i % 2 == 0 then o[#o+1] = v end end return o")
        shown = self.lua("local o = {} for _, v in pairs(ed.FishTideListConfig) do o[#o+1] = v.waveItemID end return o")
        self.assertEqual(sorted(items), sorted(shown))

    def test_the_round_of_the_festival_is_not_sent(self):
        row, = (r for r in home.ROWS if r.key == ("galaxyFestival", "openPanelPuzzle"))
        self.assertEqual((row.kind, row.evidence[:8]), ("changes", "ASSUMED:"))


if __name__ == "__main__":
    unittest.main()
