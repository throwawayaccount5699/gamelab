"""Batch `boards` of the readings (OPT-77): the boards, lists and players its sources ask for, on made-up contexts, and its
rows against the client's own Lua. Every number here is made up."""
import unittest
from types import SimpleNamespace as N

from gamelab.client.readings import Args, boards
from tests.readings_checks import UID, Ctx, OnThePack, expand

DAY, NOW = 86400, 100 * 86400
OPEN = ("rank", "openPanel")
LIST = ("share_lineup", "queryLineup")
VIEWS = [v for b in boards.BOARDS for v in b.views]
ENUMS = {"RankBoardViewType": {f"RankBoardViewType_{v}": n for n, v in enumerate(VIEWS, 1)},
         "SeasonType": {"SeasonType_Mn": 1}, "WzSvrType": {"WzSvrType_Wz": 2}, "HeroVotePhase": {"HeroVotePhase_Finals": 2},
         "RankBoardType": {"RankBoardType_WzEpStagePhase": 70},
         "ShareLineupType": {f"ShareLineupType_{n}": i for i, n in enumerate(
             ("DreamBoss", "Disaster", "MegaBoss", "BossRush", "HarvestGod", "BossRace"), 1)}}


def entry(i, days_ago, close=NOW + 50 * DAY):
    return N(id=i, openTs=NOW - days_ago * DAY, closeTs=close, modifiedActiveTs=0, modifiedDebriefTs=0)


def row(i, param):
    return {"ID": i, "ParamID": param, "ActiveDays": 0, "DebriefDays": 0}


def login(*entries, season=None, **fields):
    seasons = [N(type=1, openTs=1, skipped=False)] + ([N(type=9, openTs=NOW - season * DAY, skipped=False)] if season else [])
    given = dict(epOpenInfoList=seasons, svrOpenTs=NOW - 90 * DAY, friendIDs=[], guildInfo=N(gid=0))
    return N(user=N(schedules=entries, base=N(wzID=5, lang=1)), **{**given, **fields})


def ctx(*entries, season=None, login_fields=None, tables=None, **kw):
    tables = {"Season": {1: {"CloseTs": 0}, 9: {"CloseTs": NOW + 9 * DAY}}, **(tables or {})}
    return Ctx(login=login(*entries, season=season, **(login_fields or {})), enums=ENUMS, now=NOW, tables=tables, **kw)


def asked(c, *views):
    """{view: [params]} of the boards the source asks for, of `views` alone."""
    names, out = {n: v for v, n in zip(VIEWS, range(1, 999))}, {}
    for a in expand(boards, OPEN, c):
        view = names[a.args[0]]
        if view in views:
            out.setdefault(view, []).append(a.args[1])
    return out


class Boards(unittest.TestCase):
    def test_a_type_is_asked_for_or_has_a_reason_never_both(self):
        self.assertEqual(len(VIEWS), len(set(VIEWS)))
        self.assertEqual(set(VIEWS) & set(boards.NOT_ASKED), set())

    def test_nothing_open_leaves_the_boards_without_a_schedule(self):
        got = {a.label for a in expand(boards, OPEN, ctx())}
        self.assertEqual(got, {"Stage 0", *(f"DreamBoss {d}" for d in range(4))})

    def test_a_new_server_has_no_board_of_the_days_before_it(self):
        self.assertEqual(asked(ctx(login_fields={"svrOpenTs": NOW - DAY}), "DreamBoss"), {"DreamBoss": [[0], [1]]})

    def test_in_a_season_the_war_zones_boards_come_in(self):
        c = ctx(entry(1, 3), season=10, schedules={"Duel": [row(1, 1)], "WzArena": [row(2, 1)]},
                tables={"SeasonPhase": {9: {1: {"OpenTs": 0}, 2: {"OpenTs": NOW - 1}, 3: {"OpenTs": NOW + 1}}}})
        self.assertEqual(asked(c, "Duel", "WzDuel", "WzArena", "WzDreamBoss", "WzEpStagePhase", "WzKnightLv"),
                         {"WzDuel": [[0]], "WzArena": [[0]], "WzDreamBoss": [[0], [1], [2], [3]], "WzEpStagePhase": [[2], [1]],
                          "WzKnightLv": [[0], [1], [2]]})
        top, = expand(boards, ("rank", "getTopUSummaries"), c)
        self.assertEqual(top.args, (70, 1, None, [2]))

    def test_a_season_that_was_closed_is_no_season(self):
        c = ctx(season=10, tables={"Season": {9: {"CloseTs": NOW - 1}}}, schedules={"Duel": [row(1, 1)]})
        self.assertEqual(asked(c, "Duel", "WzDuel"), {"Duel": [[0]]})

    def test_a_schedule_from_before_the_season_keeps_the_servers_board(self):
        for days_ago, view in ((3, "WzCustomTrial"), (20, "CustomTrial")):
            c = ctx(entry(1, days_ago), season=10, schedules={"CustomTrial": [row(1, 4)]})
            self.assertEqual(asked(c, "CustomTrial", "WzCustomTrial"), {view: [[4]]})

    def test_a_mega_boss_has_two_boards_of_its_own_kind(self):
        c = ctx(schedules={"MegaBoss": [row(1, 7), row(2, 8)]},
                tables={"MegaBoss": {7: {"MegaBossType": 1}, 8: {"MegaBossType": 2}}})
        self.assertEqual(asked(c, "MegaBossNormalRank", "MegaBossMonumentRank", "WzMegaBossNormalRank", "WzMegaBossMonumentRank"),
                         {"MegaBossNormalRank": [[7]], "MegaBossMonumentRank": [[7]], "WzMegaBossNormalRank": [[8]],
                          "WzMegaBossMonumentRank": [[8]]})

    def test_the_boss_rush_has_its_groups_board_and_one_for_each_span_begun(self):
        spans = {i: {"GroupID": 3 if i > 1 else 2} for i in range(1, 6)}
        c = ctx(schedules={"BossRush": [row(1, 4)]}, tables={"BossRush": spans})
        self.assertEqual(asked(c, "WzBossRushGroup", "WzBossRushSpan"),
                         {"WzBossRushGroup": [[3]], "WzBossRushSpan": [[2], [3], [4]]})

    def test_the_boss_race_has_this_week_and_the_last(self):
        weeks = {"BossRaceSchedule": {2: {n: {"BattleGroupID": 50 + n} for n in range(1, 5)}}}
        for days_ago, want in ((3, [[1]]), (15, [[3], [2]])):
            c = ctx(entry(1, days_ago), schedules={"BossRace": [row(1, 2)]}, tables=weeks)
            self.assertEqual(asked(c, "WzBossRaceWeekly"), {"WzBossRaceWeekly": want})
        ended = ctx(entry(1, 40, close=NOW - 1), schedules={"BossRace": [row(1, 2)]}, tables=weeks)
        self.assertEqual(asked(ended, "WzBossRaceWeekly"), {"WzBossRaceWeekly": [[4], [3]]})

    def test_the_disaster_has_the_last_four_bosses_and_then_one_board(self):
        rotation = {"DisasterRotation": {d: {6: {"Day": d, "BossID": 30 + d}, 7: {"Day": d, "BossID": 99}}
                                         for d in range(1, 8)}}
        for days_ago, want in ((5.5, {"DisasterRotation": [[36], [35], [34], [33]]}), (8, {"DisasterAllOpen": [[0]]})):
            c = ctx(entry(1, days_ago), schedules={"Disaster": [row(1, 6)]}, tables=rotation)
            self.assertEqual(asked(c, "DisasterRotation", "DisasterAllOpen"), want)

    def test_levels_stages_and_spans_come_from_the_config_and_the_panels(self):
        c = ctx(schedules={"EliteChallenge": [row(1, 2)], "GymChallenge": [row(2, 1)], "IdleArena": [row(3, 1)],
                           "Tournament": [row(4, 2)], "Mine": [row(5, 1), row(6, 1)]},
                tables={"EliteChallenge": {2: {1: {}, 2: {}}},
                        "GymChallengeStage": {3: {1: {"OpenTime": 0}, 2: {"OpenTime": 10 * DAY}}}},
                replies={("gymChallenge", "openPanel"): [N(id=3, startTs=NOW - DAY)], ("idleArena", "openPanel"): [N(spanID=6)]})
        self.assertEqual(asked(c, "WzEliteChallenge", "GymChallenge", "WzIdleArena", "Tournament", "Mine"),
                         {"WzEliteChallenge": [[2, 1], [2, 2]], "GymChallenge": [[1]], "WzIdleArena": [[6]], "Tournament": [[0]],
                          "Mine": [[5]]})

    def test_the_rest_is_asked_only_of_a_board_that_has_more(self):
        def reply(shown, cnt):
            return N(entries=[None] * shown, cnt=cnt)
        a = Args((3, [1]), ("Module_Stage",), "one", "x")
        c = Ctx(tables={"RankBoardView": {3: {"LimitEnd": 200}}},
                asked={OPEN: [(a, reply(20, 500)), (a, reply(20, 20)), (a, reply(200, 500))]})
        self.assertEqual(expand(boards, ("rank", "scroll"), c), [Args((3, [1], 2), ("Module_Stage",), "one, the rest", "x")])


class Lists(unittest.TestCase):
    def test_each_open_mode_gives_its_id(self):
        c = ctx(entry(5, 9), entry(6, 1.5),
                schedules={"MegaBoss": [row(1, 7)], "BossRush": [row(2, 4)], "BossRace": [row(5, 2)], "Disaster": [row(6, 6)]},
                tables={"BossRaceSchedule": {2: {1: {"BattleGroupID": 51}, 2: {"BattleGroupID": 52}}},
                        "BossRaceShare": {8: {"BattleGroupID": 51}, 9: {"BattleGroupID": 52}},
                        "DisasterRotation": {d: {6: {"Day": d, "BossID": 30 + d}} for d in range(1, 4)}},
                replies={("dreamBoss", "openPanel"): [N(bossCalendars=[N(bossGroup=70, startTs=0, endTs=NOW),
                                                                       N(bossGroup=71, startTs=NOW, endTs=NOW + 1)])],
                         ("harvestGod", "openPanel"): [N(bossID=1)]})
        got = [a.args[:2] for a in expand(boards, ("share_lineup", "topX"), c)]
        self.assertEqual(sorted(got), [(1, 71), (2, 31), (2, 32), (3, 7), (4, 4), (5, 1), (6, 9)])
        self.assertEqual({a.args[2:] == ([], [], 1, False) for a in expand(boards, LIST, c, "lists")}, {True})

    def test_a_race_battle_with_two_shared_lists_gives_none(self):
        c = ctx(entry(5, 1), schedules={"BossRace": [row(5, 2)]},
                tables={"BossRaceSchedule": {2: {1: {"BattleGroupID": 51}}},
                        "BossRaceShare": {8: {"BattleGroupID": 51}, 9: {"BattleGroupID": 51}}})
        self.assertEqual(expand(boards, LIST, c, "lists"), [])

    def test_the_next_page_follows_a_full_one_and_no_other(self):
        def page(n, i, size):
            return Args((6, i, [], [], n, False), (), f"list {i}"), N(lineups=[None] * 20, uids=[1] * (size - 20))
        c = Ctx(asked={LIST: [page(1, 1, 200), page(2, 1, 200), page(1, 2, 199)]})
        got, = expand(boards, LIST, c, "pages")
        self.assertEqual((got.args, got.label), ((6, 1, [], [], 3, False), "list 1, page 3"))

    def test_players_are_asked_for_in_twenties_without_the_own_uid(self):
        a = Args((6, 1, [], [], 1, False), ("ScheduleType_BossRace",), "list 1")
        got = expand(boards, ("share_lineup", "queryByUIDs"), Ctx(asked={LIST: [(a, N(lineups=[], uids=[*range(41), UID]))]}))
        self.assertEqual([len(g.args[2]) for g in got], [20, 20, 1])
        self.assertEqual((got[0].args[:2], got[0].gate), ((6, 1), a.gate))
        self.assertNotIn(UID, [u for g in got for u in g.args[2]])


class Players(unittest.TestCase):
    def test_only_the_players_own_page_is_opened(self):
        self.assertEqual([a.args for a in expand(boards, ("social", "openUserDetailPanel"), ctx())], [(UID,)])

    def test_friends_in_hundreds_and_their_zones_only_with_friends_or_a_guild(self):
        zones = ("zoneGroup", "queryFriendsMaxZone")
        many = ctx(login_fields={"friendIDs": range(150)})
        self.assertEqual([len(a.args[0]) for a in expand(boards, ("social", "queryUSummaryList"), many)], [100, 50])
        self.assertEqual([len(expand(boards, zones, c)) for c in (ctx(), many, ctx(login_fields={"guildInfo": N(gid=3)}))], [0, 1, 1])

    def test_own_battles_of_the_boss_panels(self):
        c = ctx(replies={("megaBoss", "openPanel"): [N(btIDs=["a", "b"]), N(btIDs=[])],
                         ("bossRush", "openPanel"): [N(btIDs=[N(btID="c")])]})
        self.assertEqual([a.args for a in expand(boards, ("btrecord", "queryLineup"), c)], [(3, ["a", "b"]), (4, ["c"])])

    def test_the_vote_is_asked_in_the_final_phase_after_its_lock(self):
        config = {"HeroVotePhase": {1: {1: {"Phase": 1, "Days": 5}, 2: {"Phase": 2, "Days": 5}}}, "HeroVote": {1: {"SwitchTime": 600}}}
        got = [len(expand(boards, ("hero_vote", "queryAcquaintance"),
                          ctx(entry(1, d), schedules={"HeroVote": [row(1, 1)]}, tables=config))) for d in (4, 5, 6, 11)]
        self.assertEqual(got, [0, 0, 1, 0])

    def test_the_first_pass_group_follows_the_season(self):
        for season, want in ((None, 1), (10, 2)):
            c = ctx(entry(1, 3), season=season, schedules={"Tournament": [row(1, 1)]})
            self.assertEqual([a.args for a in expand(boards, ("firstPass", "openPanel"), c)], [(want,)])

    def test_the_channels_of_a_language_the_config_has(self):
        channels = ("chat", "queryChatChannels")
        self.assertEqual([a.args for a in expand(boards, channels, ctx(tables={"ChatChannelLanguage": {1: {"LanguageChannel": 2}}}))],
                         [([2],)])
        self.assertEqual(expand(boards, channels, ctx()), [])


PRIME = boards.ZONE % (11, 5)


class Pack(OnThePack, unittest.TestCase):
    batch, module = "boards", boards
    samples = {
        (OPEN, "boards"): [Args((v, [0]), prime=PRIME) for v in (107, 23)],
        (("rank", "scroll"), "rest"): [Args((107, [1], 2), prime=PRIME)],
        (("rank", "getTopUSummaries"), "phase"): [Args((70, 1, None, [2]))],
        (LIST, "lists"): [Args((6, 1, [], [], 1, False))], (LIST, "pages"): [Args((6, 1, [], [], 2, False))],
        (("share_lineup", "topX"), "lists"): [Args((6, 1))], (("share_lineup", "queryByUIDs"), "players"): [Args((6, 1, [3, 4]))],
        (("btrecord", "queryLineup"), "own battles"): [Args((3, ["a", "b"]))],
        (("firstPass", "openPanel"), "groups"): [Args((1,))], (("social", "openUserDetailPanel"), "own page"): [Args((UID,))],
        (("social", "queryUSummaryList"), "friends"): [Args(([3, 4],))], (("zoneGroup", "queryFriendsMaxZone"), "friends"): [Args(())],
        (("hero_vote", "queryAcquaintance"), "final phase"): [Args((), prime=boards.VOTE)],
        (("chat", "queryChatChannels"), "language"): [Args(([1],))]}

    def lua(self, code):
        from gamelab.sim import host
        return host.to_py(self.probe.lua.execute(code))

    def test_every_board_of_the_config_is_asked_for_or_has_a_reason(self):
        table = self.lua("local o = {} for k in pairs(ed.getDataTable('RankBoardView')) do o[#o+1] = k end return o")
        names = self.lua("local o = {} for k, v in pairs(enum.RankBoardViewType) do o[v] = k end return o")
        prefix = "RankBoardViewType_"
        known = set(VIEWS) | set(boards.NOT_ASKED)
        self.assertEqual({names[i] for i in table} - {prefix + v for v in known}, set())
        self.assertEqual({prefix + v for v in known} - set(names.values()), set())

    def test_no_board_asked_here_goes_through_another_module(self):
        """RankBoardModel.GetRankProxy: the types of `type2Proxy` are sent by their own module, not by `rank`."""
        elsewhere = self.lua("local n, o = {}, {} for k, v in pairs(enum.RankBoardViewType) do n[v] = k end "
                             "for k, v in pairs(ed.RankBoardUtils.type2Proxy) do if v ~= ed.RankProxy then o[#o+1] = n[k] end end "
                             "for _, k in pairs(ed.RankBoardUtils.typeIsLocal) do o[#o+1] = n[k] end return o")
        self.assertTrue(elsewhere)
        self.assertEqual({n.removeprefix("RankBoardViewType_") for n in elsewhere} & set(VIEWS), set())

    def test_every_board_asked_here_is_one_the_client_itself_asks_the_server_for(self):
        """A view that overrides `RequestRankDatas` may build its board without a request. A third class that defines it was not
        read: read it, then change this test."""
        classes = self.lua("local o = {} for k, v in pairs(ed) do if type(v) == 'table' and rawget(v, 'RequestRankDatas') then "
                           "o[#o+1] = k end end return o")
        self.assertEqual(sorted(classes), ["BaseRankBoardView", "MagicTalentTowerRankView"])
        local = {n.removeprefix("RankBoardViewType_") for n in self.lua(
            "local n, o = {}, {} for k, v in pairs(enum.RankBoardViewType) do n[v] = k end "
            "for _, k in pairs(ed.RankBoardUtils.typeIsLocal) do o[#o+1] = n[k] end return o")} | {"MagicTalentTower"}
        asked = set(VIEWS) - local
        print(f"boards asked that the client itself asks the server for: {len(asked)} of {len(VIEWS)}")
        self.assertEqual(asked, set(VIEWS))
        self.assertLessEqual(local, set(boards.NOT_ASKED))

    def test_the_six_types_get_the_server_or_the_war_zone_in_front(self):
        from gamelab.sim import host
        host.trusted(self.probe.lua, PRIME)
        numbers = self.lua("local o = {} for k, v in pairs(enum.RankBoardViewType) do o[k] = v end return o")
        want = {"DreamBoss": [11, 2], "LocalArenaTopScore": [11, 2], "LocalArenaScore": [11, 2],
                "LocalArenaTopScorePromotion": [11, 2], "WzDreamBoss": [5, 2], "Stage": [2]}
        for view, params in want.items():
            with self.subTest(view=view):
                sent, = self.probe.emit("RankProxy.ReqOpenRankBoard", (numbers["RankBoardViewType_" + view], [2]))
                self.assertEqual(sent.body["openPanel"]["params"], params)
        sent, = self.probe.emit("RankProxy.ReqOpenRankBoard", (numbers["RankBoardViewType_WzArena"], [2]))
        zone = self.lua("return {ed.lookupDataTable('ParamServerControl', 'WarZoneID', 11)}")
        self.assertEqual(sent.body["openPanel"]["params"], [*(zone.values() if isinstance(zone, dict) else zone), 2])

    def test_a_request_of_unknown_effect_is_a_change_that_is_assumed(self):
        rows = {f"{r.module}.{r.action}": r for r in boards.ROWS}
        for name in ("friend.openManagePanel", "msgBoard.querySelf"):
            self.assertEqual((rows[name].kind, rows[name].evidence[:8]), ("changes", "ASSUMED:"))


if __name__ == "__main__":
    unittest.main()
