"""Batch `pvp` of the readings (OPT-77): what the arenas and the academy world are asked for, on made-up contexts, and the
batch's rows against the client's own Lua. Every number here is made up."""
import unittest
from types import SimpleNamespace as N

from gamelab.client.readings import Args, pvp
from tests.readings_checks import UID, Ctx, OnThePack, expand

ENUMS = {"AcademyWorldRegionState": {"AcademyWorldRegionState_War": 2},
         "RankBoardViewType": {"RankBoardViewType_LocalArenaTopScore": 5}}
RANKS = {"IdleArenaRank": {1: {"RankLevel": 1, "TeamCnt": 2, "BattleGroupId": 40},
                           2: {"RankLevel": 2, "TeamCnt": 3, "BattleGroupId": 41}}}


def ctx(gid=7, **kw):
    login = N(guildInfo=N(gid=gid), user=N(base=N(wzID=5)))
    return Ctx(login=login, enums=ENUMS, **kw)


def args(key, c):
    return [a.args for a in expand(pvp, key, c)]


def battle(cup, winner=0, gids=(7, 8)):
    return N(aCupID=cup, winnerGid=winner, campGuilds=[N(gid=g) for g in gids])


NO_BATTLE = battle(0, gids=())


def region(i, gid=8, state=2, semifinal=NO_BATTLE, final=NO_BATTLE):
    return N(id=i, gid=gid, state=state, crystals=[N(id=i * 10)], semifinal1=semifinal, semifinal2=NO_BATTLE, final=final)


class AcademyWorld(unittest.TestCase):
    MATCHED = (pvp.WORLD, ("academyWorld", "worldRecord"), ("academyWorld", "weeklySettleRecord"))

    def test_the_world_is_asked_for_only_by_a_guild_that_was_matched(self):
        for panels, want in (([N(isMatched=True)], 1), ([N(isMatched=False)], 0), ([], 0)):
            self.assertEqual([len(args(k, ctx(replies={pvp.GUILD: panels}))) for k in self.MATCHED], [want] * 3)

    def test_the_crystals_of_the_own_regions_alone(self):
        world = {pvp.WORLD: [N(regions=[region(1, gid=7), region(2, gid=8), region(3, gid=7)])]}
        key = ("academyWorld", "openCrystalPanel")
        self.assertEqual(args(key, ctx(replies=world)), [(10,), (30,)])
        nobody = {pvp.WORLD: [N(regions=[region(1, gid=0)])]}
        self.assertEqual(args(key, ctx(gid=0, replies=nobody)), [])

    def test_the_cup_is_the_own_guilds_battle_that_is_not_over(self):
        def cups(gid=7, can_join=False, **battles):
            replies = {pvp.WORLD: [N(regions=[region(1, **battles)])], pvp.GUILD: [N(canJoinACup=can_join)]}
            return args(("academyCup", "openPanel"), ctx(gid=gid, replies=replies))
        self.assertEqual(cups(semifinal=battle(31)), [(31,)])
        self.assertEqual(cups(semifinal=battle(31, winner=7), final=battle(32)), [(32,)])
        for kw in ({"semifinal": battle(31, gids=(8, 9))}, {"semifinal": battle(31), "state": 1},
                   {"semifinal": battle(31), "can_join": True}, {"semifinal": battle(31), "gid": 0}, {}):
            with self.subTest(**kw):
                self.assertEqual(cups(**kw), [])


class Arenas(unittest.TestCase):
    def test_the_best_scores_and_the_rest_of_them_when_there_are_more(self):
        first, = expand(pvp, pvp.TOP, ctx())
        self.assertEqual((first.args, first.prime), ((5, [0]), pvp.ZONE % (1, 5)))

        def rest(shown, cnt):
            asked = {pvp.TOP: [(first, N(rankInfo=N(entries=[None] * shown, cnt=cnt)))]}
            return args(("localArena", "queryTopScoreScroll"), ctx(asked=asked, tables={"RankBoardView": {5: {"LimitEnd": 200}}}))
        self.assertEqual([rest(20, 500), rest(20, 20), rest(200, 500)], [[(5, [0], 2)], [], []])

    def test_the_idle_arena_waits_for_its_panel(self):
        panel = N(spanID=6, rankLevel=2, lockedGroup=N(battleGroupID=0))
        keys = [("idleArena", a) for a in ("dailyReport", "queryHeroStats", "queryRecords")]
        c = ctx(tables=RANKS, replies={pvp.IDLE: [panel]})
        self.assertEqual([args(k, c) for k in keys], [[()], [(1,), (2,)], [(41, 1), (41, 2), (41, 3)]])
        self.assertEqual({a.prime for k in keys for a in expand(pvp, k, c)}, {pvp.PANEL.replace("= 1}", "= 6}")})
        panel.lockedGroup.battleGroupID = 50
        self.assertEqual(args(keys[2], c), [(50, 1), (50, 2), (50, 3)])
        for closed in ([], [N(spanID=0, rankLevel=2, lockedGroup=N(battleGroupID=0))]):
            self.assertEqual([args(k, ctx(tables=RANKS, replies={pvp.IDLE: closed})) for k in keys], [[], [], []])


class Fights(unittest.TestCase):
    def test_the_duels_panel_only_in_a_tour(self):
        for started, want in ((5, 1), (0, 0)):
            c = ctx(replies={("duel", "openOuterPanel"): [N(tourStartTs=started)]})
            self.assertEqual(len(args(("duel", "openPanel"), c)), want)

    def test_the_players_fought_once_each_the_newest_first(self):
        fights = [N(oppoUid=3, ts=1), N(oppoUid=4, ts=9), N(oppoUid=3, ts=5), N(oppoUid=0, ts=7)]
        c = ctx(replies={("sparring", "queryHis"): [N(hisList=fights)]})
        self.assertEqual(args(("sparring", "queryOppo"), c), [(4,), (3,)])

    def test_the_tours_the_newest_first_and_the_own_matches(self):
        c = ctx(replies={("gridArena", "queryRecords"): [N(records=[N(tourSeq=1, endTs=5), N(tourSeq=2, endTs=6)])]})
        self.assertEqual(args(("gridArena", "queryRecordDetail"), c), [(2,), (1,)])
        self.assertEqual(args(("championship", "queryRecord"), c), [(UID,)])


# IdleArenaProxy._send drops a request while the same one of that span waits for its reply: a span no other test sends.
PANEL = pvp.PANEL.replace("= 1}", "= 6}")


class Pack(OnThePack, unittest.TestCase):
    batch, module = "pvp", pvp
    samples = {
        (("academyCup", "openPanel"), "own cup"): [Args((3,))],
        (pvp.TOP, "best scores"): [Args((5, [0]), prime=pvp.ZONE % (11, 5))],
        (("localArena", "queryTopScoreScroll"), "rest"): [Args((5, [0], 2), prime=pvp.ZONE % (11, 5))],
        (pvp.WORLD, "matched"): [Args((), prime=pvp.SCENE)],
        (("academyWorld", "openCrystalPanel"), "own regions"): [Args((3,), prime=pvp.SCENE)],
        (("academyWorld", "worldRecord"), "matched"): [Args((), prime=pvp.SCENE)],
        (("academyWorld", "weeklySettleRecord"), "matched"): [Args((), prime=pvp.SCENE)],
        (("idleArena", "dailyReport"), "panel"): [Args((), prime=PANEL)],
        (("idleArena", "queryHeroStats"), "rank levels"): [Args((2,), prime=PANEL)],
        (("idleArena", "queryRecords"), "own teams"): [Args((41, 1), prime=PANEL)],
        (("championship", "queryRecord"), "own"): [Args((UID,))], (("duel", "openPanel"), "running tour"): [Args(())],
        (("sparring", "queryOppo"), "history"): [Args((3,))], (("gridArena", "queryRecordDetail"), "tours"): [Args((2,))]}

    def test_the_best_scores_are_asked_with_the_servers_id(self):
        from gamelab.sim import host
        host.trusted(self.probe.lua, pvp.ZONE % (11, 5))
        sent, = self.probe.emit("ArenaProxy.ReqOpenRankBoard", (5, [0]))
        self.assertEqual(sent.body, {"queryTopScore": {"svrID": 11}})

    def test_the_arena_panels_are_no_reading(self):
        rows = {r.key: r for r in pvp.ROWS}
        self.assertEqual(rows["localArena", "openPanel"].evidence[:8], "ASSUMED:")
        self.assertEqual((rows["wzArena", "openPanel"].kind, rows["wzArena", "openPanel"].evidence[:12]), ("changes", "READ IN CODE"))
        for key in (("localArena", "openPanel"), ("teamBattle", "reconnect"), ("fightPit", "queryOppo")):
            self.assertEqual((rows[key].kind, rows[key].evidence[:8]), ("changes", "ASSUMED:"))


if __name__ == "__main__":
    unittest.main()
