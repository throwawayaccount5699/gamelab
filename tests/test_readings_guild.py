"""Batch `guild` of the readings (OPT-77): who may open the managers' lists, and what the open modes ask for, on made-up
contexts, and its rows against the client's own Lua. Every number here is made up."""
import unittest
from types import SimpleNamespace as N

from gamelab.client.readings import Args, guild
from tests.readings_checks import Ctx, OnThePack, expand

NOW = 1000
PRESIDENT, VICE, COMMON = 1, 2, 3
ENUMS = {"GuildPos": {"GuildPos_President": PRESIDENT},
         "GuildOperation": {"GuildOperation_HandlerApply": 11, "GuildOperation_ModifyBoxRule": 16}}
TABLES = {"GuildOperation": {11: {"PosList": {1: PRESIDENT, 2: VICE}}, 16: {"PosList": {1: PRESIDENT}}},
          "GuildWarSignUpOrder": {PRESIDENT: {}, VICE: {}},
          "GRaid": {4: {"ScheduleID": 50}, 5: {"ScheduleID": 51}},
          "GuildExchange": {1: {"Type": "Schedule", "TypeParam": 50}, 2: {"Type": "Schedule", "TypeParam": 51},
                            3: {"Type": "Other", "TypeParam": 50}},
          "MagicTalentTowerBattle": {1: {}, 2: {}, 3: {}}}


def ctx(pos=COMMON, gid=7, replies=None, schedules=()):
    login = N(guildInfo=N(gid=gid, pos=pos), user=N(schedules=schedules))
    return Ctx(login=login, enums=ENUMS, tables=TABLES, replies=replies, now=NOW)


def args(key, c):
    return [a.args for a in expand(guild, key, c)]


class Positions(unittest.TestCase):
    KEYS = (("guild", "openApplyList"), ("guild", "openMergePanel"),
            ("guildWarSignup", "openManagePanel"), ("guildWarSignup", "query"))

    def test_each_position_opens_the_lists_the_client_shows_it(self):
        for pos, want in ((PRESIDENT, [1, 1, 1, 1]), (VICE, [1, 0, 1, 1]), (COMMON, [0] * 4), (0, [0] * 4)):
            with self.subTest(pos=pos):
                self.assertEqual([len(args(k, ctx(pos))) for k in self.KEYS], want)

    def test_a_position_left_over_from_a_guild_the_player_left_opens_nothing(self):
        self.assertEqual([len(args(k, ctx(PRESIDENT, gid=0))) for k in self.KEYS], [0] * 4)

    def test_the_chest_rule_in_use_is_previewed_by_the_president_alone(self):
        replies = {guild.BOX: [N(autoBoxRule=2, autoBoxRuleMinExp=30)]}
        key = ("guild", "viewAutoBox")
        self.assertEqual([args(key, ctx(p, replies=replies)) for p in (PRESIDENT, VICE)], [[(2, 30)], []])
        self.assertEqual(args(key, ctx(PRESIDENT)), [])

    def test_the_teams_of_those_who_signed_up_with_teams(self):
        def player(uid, teams):
            return N(member=N(userInfo=N(uid=uid)), hasTeams=teams)
        replies = {guild.SIGNUP: [N(applicants=[player(3, True), player(4, False), player(5, True)])]}
        key = ("guildWarSignup", "previewTeams")
        self.assertEqual([args(key, ctx(p, replies=replies)) for p in (VICE, COMMON)], [[(3,), (5,)], []])


class Guilds(unittest.TestCase):
    def test_a_player_without_a_guild_gets_the_list_and_one_with_a_guild_his_own(self):
        keys = [("guild", a) for a in ("filter", "openMemberList", "queryGuildSummaries")]
        self.assertEqual([args(k, ctx(gid=0)) for k in keys], [[()], [], []])
        self.assertEqual([args(k, ctx(gid=7)) for k in keys], [[], [(7,)], [([7],)]])

    def test_the_raids_and_exchanges_that_are_open_now(self):
        entries = [N(id=50, openTs=1, closeTs=NOW + 1), N(id=51, openTs=1, closeTs=NOW)]
        raid, exchange = ("graid", "openBossDamageRecord"), ("guildExchange", "openPanel")
        self.assertEqual([args(k, ctx(schedules=entries)) for k in (raid, exchange)], [[(7, 4)], [(1,)]])
        self.assertEqual([args(k, ctx(gid=0, schedules=entries)) for k in (raid, exchange)], [[], []])
        self.assertEqual([args(k, ctx()) for k in (raid, exchange)], [[], []])

    def test_the_tower_asks_for_the_stage_ahead_while_help_is_left(self):
        for stage, wave, left, want in ((0, 0, 1, [(1,)]), (2, 1, 1, [(2,)]), (2, 3, 1, [(3,)]), (3, 3, 1, []), (2, 1, 0, [])):
            with self.subTest(stage=stage, wave=wave, left=left):
                panel = N(stageID=stage, waveID=wave, assistCD=N(leftTimes=left))
                c = ctx(replies={("magicTalentTower", "openPanel"): [panel]})
                self.assertEqual(args(("magicTalentTower", "queryAssistHeroes"), c), want)


class Pack(OnThePack, unittest.TestCase):
    batch, module = "guild", guild
    samples = {
        (("guild", "filter"), "without a guild"): [Args((), prime=guild.SCENE)],
        (("guild", "openMemberList"), "own guild"): [Args((7,))], (("guild", "queryGuildSummaries"), "own guild"): [Args(([7],))],
        (("guild", "openApplyList"), "may manage"): [Args(())], (("guild", "viewAutoBox"), "rule in use"): [Args((2, 30))],
        (("guild", "openMergePanel"), "president"): [Args(())],
        (("magicTalentTower", "queryAssistHeroes"), "stage ahead"): [Args((2,))],
        (("graid", "openBossDamageRecord"), "own guild"): [Args((7, 4))], (("guildExchange", "openPanel"), "open"): [Args((1,))],
        (("guildWarSignup", "openManagePanel"), "may manage"): [Args((), prime=guild.SCENE)],
        (("guildWarSignup", "query"), "may manage"): [Args((), prime=guild.SCENE)],
        (("guildWarSignup", "previewTeams"), "players"): [Args((3,), prime=guild.SCENE)]}

    def test_no_opener_of_a_module_with_an_exit_request_is_sent(self):
        """The panels that a request of the same module leaves: none of their openers may be sent as read-only."""
        openers = {"guild": "enterHall", "graid": "enter", "guildVs": "openBossPanel"}
        rows = {r.key: r for r in guild.ROWS}
        left = {m for m, a in self.uni if a.startswith("exit") and m in guild_modules() and (m, a) != ("guild", "exit")}
        self.assertEqual(left, {"guild", "guildBoss", "guildVs", "graid", "guildWar", "guildHuntRally", "guildVault"})
        for m in left:
            key = (m, openers.get(m, "openPanel"))
            self.assertEqual((rows[key].kind, rows[key].evidence[:8]), ("changes", "ASSUMED:"))

    def test_the_tables_of_the_positions_are_as_read(self):
        from gamelab.sim import host
        got = host.to_py(self.probe.lua.execute(
            "local o = {} for _, n in ipairs{'HandlerApply', 'ModifyBoxRule'} do "
            "o[n] = #ed.lookupDataTable('GuildOperation', 'PosList', enum.GuildOperation[n]) end "
            "o.waves = ed.MagicTalentTowerConfig.WaveCount return o"))
        self.assertTrue(got["HandlerApply"] and got["ModifyBoxRule"])
        self.assertEqual(got["waves"], guild.WAVES)


def guild_modules():
    from gamelab.client.readings import BATCHES
    return BATCHES["guild"]


if __name__ == "__main__":
    unittest.main()
