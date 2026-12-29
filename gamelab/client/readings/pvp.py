"""Batch `pvp` (OPT-77): the arenas, the academy world, duels, drafts, the grid arena and the championship.

Read in WORK/decompiled (hot-update 1463096). "Sent alone" is used as in batch `pve`.

**The two arenas' panels are not sent.** The war zone's hands over a reward (WzArenaDailySummaryView.Close, hu_game_module2.lua
96156-96185) and the server's may hand over a weekly report once (ASSUMED: its effect is unknown). What only
they show, whether a challenge is open or which stage the arena is in, is therefore not at hand.

**The arena's own board.** RankBoardModel.GetRankProxy (hu_game_module5.lua 88371-88387) sends the boards of the server's arena
through this module and not through `rank`; `boards.NOT_ASKED` names them.
"""
from gamelab.client.readings import Args, Source
from gamelab.client.readings.boards import SCENE, SCROLL_DOWN, ZONE
from gamelab.client.screens import Row

FOUGHT = 20          # the last players of the sparring history whose teams are asked for
TOURS = 20           # the last tours of the grid arena
CRYSTALS = 20        # the crystals in the guild's own regions

# The senders send nothing before the panel is there, or outside a room: one stand-in field of the model each.
PANEL = "ed.Mvc.GetProxy(ed.IdleArenaModel).panelSnapshot = {spanID = 1}"
ROOM = "ed.Mvc.GetProxy(ed.BVBModel).joinState = ed.BVBConfig.JoinState.InRoom"

GUILD, WORLD = ("academyWorld", "openGuildPanel"), ("academyWorld", "openWorldPanel")
IDLE, TOP = ("idleArena", "openPanel"), ("localArena", "queryTopScore")


def _matched(label):
    """One request, when the guild's panel says that the guild was matched (AcademyWorldController._checkMatchedTable)."""
    return lambda ctx: [Args((), label=label)] if any(r.isMatched for r in ctx.replies(GUILD)) else []


def _own_regions(ctx):
    gid = ctx.login.guildInfo.gid
    return [r for w in ctx.replies(WORLD) for r in w.regions if gid > 0 and r.gid == gid]


def _crystals(ctx):
    return [Args((c.id,), label=f"crystal {c.id}") for r in _own_regions(ctx) for c in r.crystals]


def _cups(ctx):
    """The cup of the own guild's battle that is not over (AcademyWorldModel.ResolveBenchEntryState, FindGuildRegionBattle)."""
    gid, war = ctx.login.guildInfo.gid, ctx.enum("AcademyWorldRegionState")["AcademyWorldRegionState_War"]
    if gid <= 0 or any(r.canJoinACup for r in ctx.replies(GUILD)):
        return []
    ids = [b.aCupID for w in ctx.replies(WORLD) for r in w.regions if r.state == war
           for b in (r.semifinal1, r.semifinal2, r.final)
           if b.aCupID > 0 and not b.winnerGid and any(g.gid == gid for g in b.campGuilds)]
    return [Args((i,), label=f"cup {n}") for n, i in enumerate(dict.fromkeys(ids), 1)]


def _top_score(ctx):
    board = ctx.enum("RankBoardViewType")["RankBoardViewType_LocalArenaTopScore"]
    return [Args((board, [0]), label="best scores", prime=ZONE % (ctx.svr, ctx.login.user.base.wzID))]


def _top_rest(ctx):
    config = ctx.table("RankBoardView")
    return [a._replace(args=(*a.args, SCROLL_DOWN), label=f"{a.label}, the rest") for a, reply in ctx.asked(TOP)
            if len(reply.rankInfo.entries) < min(reply.rankInfo.cnt, config.get(a.args[0], {}).get("LimitEnd", 0))]


def _span(reply):
    return PANEL.replace("spanID = 1", f"spanID = {reply.spanID}")


def _report(ctx):
    return [Args((), label="the day's report", prime=_span(r)) for r in ctx.replies(IDLE) if r.spanID]


def _hero_stats(ctx):
    levels = sorted({r["RankLevel"] for r in ctx.table("IdleArenaRank").values()})
    return [Args((n,), label=f"rank level {n}", prime=_span(r)) for r in ctx.replies(IDLE) if r.spanID and r.rankLevel
            for n in levels]


def _idle_teams(ctx):
    """The teams of the rank level, in the battle group that is locked, or else the level's own (OpenHistoryView)."""
    ranks, out = {r["RankLevel"]: r for r in ctx.table("IdleArenaRank").values()}, []
    for r in ctx.replies(IDLE):
        rank = ranks.get(r.rankLevel)
        if r.spanID and rank:
            group = r.lockedGroup.battleGroupID or rank["BattleGroupId"]
            out += [Args((group, n), label=f"team {n}", prime=_span(r)) for n in range(1, rank["TeamCnt"] + 1)]
    return out


def _tour(ctx):
    started = any(r.tourStartTs > 0 for r in ctx.replies(("duel", "openOuterPanel")))
    return [Args((), label="the running tour")] if started else []


def _own(ctx):
    return [Args((ctx.uid,), label="own matches")]


def _fought(ctx):
    fights = [h for r in ctx.replies(("sparring", "queryHis")) for h in r.hisList]
    uids = dict.fromkeys(h.oppoUid for h in sorted(fights, key=lambda h: -h.ts))
    return [Args((u,), label=f"player {n} of the history") for n, u in enumerate((u for u in uids if u), 1)]


def _tours(ctx):
    records = [r for m in ctx.replies(("gridArena", "queryRecords")) for r in m.records]
    return [Args((r.tourSeq,), label=f"tour {n}") for n, r in enumerate(sorted(records, key=lambda r: -r.endTs), 1)]


def _none(ctx):
    return []


SOURCES = (
    Source(("bvb", "queryRoomRank"), "in a room", "reply", "the client sends it inside a room (BVBModel.IsRoomActive), and the "
           "way into one is a request that changes something", 0, None, _none, prime=ROOM),
    Source(("wzArena", "queryOppos"), "open challenge", "reply", "isChallenging of wzArena.openPanel, which is not sent (it "
           "hands over a reward)", 0, None, _none),
    Source(("academyCup", "openStatPanel"), "inside a cup", "reply", "0 inside a cup, else an older cup's id from a chat "
           "message", 0, None, _none),
    Source(("academyCup", "openPanel"), "own cup", "reply", "openWorldPanel: aCupID of the own guild's battle that is not over "
           "(AcademyWorldModel.ResolveBenchEntryState); canJoinACup of openGuildPanel", 1, 0, _cups, needs=(GUILD, WORLD)),
    Source(("localArena", "queryOppo"), "open challenge", "reply", "isChallenging of localArena.openPanel, which is not sent "
           "(unknown effect)", 0, None, _none),
    Source(("localArena", "queryHundredthScore"), "not qualified", "reply", "the match stage of localArena.openPanel, which is "
           "not sent (unknown effect)", 0, None, _none),
    Source(("localArena", "openPromotionPanel"), "score stage", "reply", "rankType of localArena.openPanel (ArenaModel."
           "GetArenaType), which is not sent (unknown effect)", 0, None, _none),
    Source(TOP, "best scores", "enum", "enumx.RankBoardViewType_LocalArenaTopScore; the server's id (RankBoardModel."
           "GetCurServerID)", 1, 20, _top_score, prime=SCENE),
    Source(("localArena", "queryTopScoreScroll"), "rest", "reply", "queryTopScore: cnt, up to RankBoardView.LimitEnd, above the "
           "entries given (RankBoardModel.CheckNeedReload)", 1, 20, _top_rest, needs=(TOP,), prime=SCENE),
    Source(WORLD, "matched", "reply", "openGuildPanel: isMatched", 1, 0, _matched("the world"), needs=(GUILD,), prime=SCENE),
    Source(("academyWorld", "openCrystalPanel"), "own regions", "reply", "openWorldPanel: the crystals of the regions the "
           "own guild holds", CRYSTALS, 20, _crystals, needs=(WORLD,), prime=SCENE),
    Source(("academyWorld", "worldRecord"), "matched", "reply", "openGuildPanel: isMatched", 1, 0, _matched("the records"),
           needs=(GUILD,), prime=SCENE),
    Source(("academyWorld", "weeklySettleRecord"), "matched", "reply", "openGuildPanel: isMatched", 1, 20,
           _matched("the last week"), needs=(GUILD,), prime=SCENE),
    Source(("academyWorld", "cupRecord"), "chat", "reply", "a cup's id and its world's from a chat message "
           "(AcademyWorldController.OpenCupRecordFromChat)", 0, None, _none, prime=SCENE),
    Source(("idleArena", "dailyReport"), "panel", "reply", "openPanel: spanID", 1, 0, _report, needs=(IDLE,)),
    Source(("idleArena", "queryHeroStats"), "rank levels", "config", "IdleArenaRank.RankLevel; openPanel: spanID, rankLevel",
           10, 20, _hero_stats, needs=(IDLE,)),
    Source(("idleArena", "queryRecords"), "own teams", "reply", "openPanel: rankLevel, lockedGroup.battleGroupID; "
           "IdleArenaRank.BattleGroupId and TeamCnt (IdleArenaController.OpenHistoryView)", 10, 0, _idle_teams, needs=(IDLE,)),
    Source(("championship", "queryRecord"), "own", "login", "the player's uid (ChampionshipController.OpenHistoryView)", 1, 20,
           _own),
    Source(("duel", "openPanel"), "running tour", "reply", "openOuterPanel: tourStartTs (DuelModel.IsTourStarted)", 1, 0, _tour,
           needs=(("duel", "openOuterPanel"),)),
    Source(("sparring", "queryOppo"), "history", "reply", "queryHis: oppoUid, the newest first", FOUGHT, 20, _fought,
           needs=(("sparring", "queryHis"),)),
    Source(("puzzle_match", "lastTeam"), "after a match", "reply", "the match the player has just been in "
           "(PuzzleMatchModel.curMatchKey), which no reply shows", 0, None, _none),
    Source(("cardGame", "query"), "at a table", "reply", "the client sends it to a player who sits at a table, which no reply "
           "shows", 0, None, _none),
    Source(("gridArena", "queryRecordDetail"), "tours", "reply", "queryRecords: tourSeq, the newest first", TOURS, None, _tours,
           needs=(("gridArena", "queryRecords"),)),
)

ROWS = (
    Row("bvb", "queryRoomRank", "1000/5", "msg.Empty", {"queryRoomRank": {}}, "read-only",
        "READ IN CODE: the ranks of the room the player is in (BVBController.OpenRoomRank); the handler stores them "
        "(BVBModel.ApplyRankBoard). The sender sends nothing outside a room, so prime stands in for one",
        sender="BVBProxy.ReqQueryRoomRank", gate=("ScheduleType_BVB",), code=("BVBModel.IsRoomActive",
        "BVBModel.IsExitFlowActive", "BVBModel.ApplyRankBoard"), digest="891b8cc7c3821ee1",
        prime="ed.Mvc.GetProxy(ed.BVBModel).joinState = ed.BVBConfig.JoinState.InRoom"),
    Row("wzArena", "openPanel", "1010/1", "msg.Empty", {"openPanel": {}}, "changes",
        "READ IN CODE: hands over the reward of the day before when one waits: WzArenaDailySummaryView.Close adds the "
        "reply's dailyReward.reward to the player, and no request in between takes it",
        others=True),
    Row("wzArena", "refreshOppo", "1010/2", "msg.Empty", {"refreshOppo": {}}, "changes",
        "READ IN CODE: draws new opponents and starts a challenge: the reply holds the tickets left "
        "(WzArenaModel.InitOppoData marks the player as challenging)"),
    Row("wzArena", "setDefence", "1010/6", "wz_arena.Up_SetDefence", {"setDefence": {}}, "changes",
        "READ IN CODE: sets the defending teams; the handler stores the wait for the next change "
        "(WzArenaModel.SetDefenceCD)"),
    Row("wzArena", "queryOppos", "1010/8", "msg.Empty", {"queryOppos": {}}, "read-only",
        "READ IN CODE: the opponents of the challenge that is open, asked again by the start button "
        "(WzArenaMainView.HandleStartBtnClick, while the panel says isChallenging); the handler stores them "
        "(WzArenaModel.InitOppoData). New ones are drawn by refreshOppo, a request of its own",
        sender="WzArenaProxy.ReqGetOppoData", gate=("ScheduleType_WzArena",), code=("WzArenaModel.InitOppoData",
        "WzArenaMainView.HandleStartBtnClick"), digest="4d08f2f5439799f2", others=True),
    Row("wzArena", "setDailyReward", "1010/9", "enumx.WzArenaDailySetting", {"setDailyReward": {}}, "changes",
        "READ IN CODE: chooses how the day is settled (WzArenaSettlementEditView._onDropDownValueChanged); the "
        "handler stores the choice"),
    Row("academyCup", "openStatPanel", "1011/10", "int64", {"openStatPanel": 0}, "read-only",
        "READ IN CODE: the numbers of a cup (AcademyCupController._onRequestOpenStatPanel, OpenSettleView, "
        "AcademyWorldController.OpenCupRecordFromChat); the handler hands them to the view",
        sender="AcademyCupProxy.ReqOpenStatPanel", args=(0,), gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        digest="cac8bc8806dcd9e7", others=True),
    Row("academyCup", "openPanel", "1011/11", "int64", {"openPanel": 1}, "read-only",
        "READ IN CODE: the teams and the time of a cup, for the way into it "
        "(AcademyWorldModel.ResolveBenchEntryState); the handler hands them to its caller. The player goes in by the "
        "map, not by this request: the reply says hasEverEntered",
        sender="AcademyCupProxy.ReqOpenPanel", args=(1,), gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        digest="370ca2a437ce940c", others=True),
    Row("squad", "squadSet", "1016/1", "squad.Up_SquadSet", {"squadSet": {}}, "changes",
        "READ IN CODE: sets the heroes shown on the map; the handler stores them (SquadModel.SetSquadHeroes)"),
    Row("localArena", "openPanel", "1032/1", "msg.Empty", {"openPanel": {}}, "changes",
        "ASSUMED: the reply has a weeklyReport, which the server may hand over once: the client keeps the first one "
        "it gets (ArenaModel.InitData), and tools.arena stops on one. The handler only stores",
        others=True),
    Row("localArena", "refreshOppo", "1032/2", "msg.Empty", {"refreshOppo": {}}, "changes",
        "READ IN CODE: draws new opponents and takes a ticket: the reply holds the tickets left "
        "(ArenaModel.InitOppoData)"),
    Row("localArena", "setDefence", "1032/6", "local_arena.Up_SetDefence", {"setDefence": {}}, "changes",
        "READ IN CODE: sets the defending teams; the handler stores the wait for the next change"),
    Row("localArena", "queryOppo", "1032/8", "msg.Empty", {"queryOppo": {}}, "read-only",
        "READ IN CODE: the opponents of the challenge that is open, asked again by the start button "
        "(ArenaMainView.HandleStartBtnClick, while the panel says isChallenging; tools.arena sends it under that "
        "condition); the handler stores them (ArenaModel.InitOppoData). New ones are drawn by refreshOppo, a request "
        "of its own",
        sender="ArenaProxy.ReqGetOppoData", gate=("Module_LocalArena",), code=("ArenaModel.InitOppoData",
        "ArenaMainView.HandleStartBtnClick"), digest="1ec9beaf93b57eba", others=True),
    Row("localArena", "queryHundredthScore", "1032/10", "msg.Empty", {"queryHundredthScore": {}}, "read-only",
        "READ IN CODE: the score of the hundredth player, for one who did not qualify "
        "(ArenaMainView.HandlePreTipsBtnClick); the handler shows it in a dialog",
        sender="ArenaProxy.ReqQueryHundredthScore", gate=("Module_LocalArena",),
        code=("ArenaMainView.HandlePreTipsBtnClick",), digest="692828944bfd966d"),
    Row("localArena", "openPromotionPanel", "1032/11", "cs_common.Up_RankOpenPanel", {"openPromotionPanel": {"typ": 1,
        "params": [1, 0]}}, "read-only",
        "READ IN CODE: the board of the arena's score stage (ArenaRankBoardView.InitData; RankBoardModel.GetRankProxy "
        "sends it through this module); the handler hands the ranks to RankBoardModel.InitStepData. prime sets the "
        "server's id, which the sender puts in front",
        sender="ArenaProxy.ReqOpenRankBoard", args=(1, [0]), gate=("Module_LocalArena",),
        code=("RankBoardModel.GetRankProxy", "RankBoardModel.InitStepData", "ArenaRankBoardView.InitData"),
        digest="bc3e99276e4722cf", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}; "
              "ed.Mvc.GetProxy(ed.RankBoardModel).curServerID = 1; ed.Mvc.GetProxy(ed.PlayerWarZoneModel).WarZoneID = "
              "1"),
    Row("localArena", "queryTopScore", "1032/12", "local_arena.Up_QueryTopScore", {"queryTopScore": {"svrID": 1}},
        "read-only",
        "READ IN CODE: the arena's best scores (ArenaController.OnOpenRankBoard; RankBoardModel.GetRankProxy sends "
        "this board through this module); the handler stores the count and hands the ranks to "
        "RankBoardModel.InitStepData. prime sets the server's id, the argument",
        sender="ArenaProxy.ReqOpenRankBoard", args=(5, [0]), gate=("Module_LocalArena",),
        code=("RankBoardModel.GetRankProxy", "RankBoardModel.InitStepData", "ArenaModel.SetTopScoreCnt"),
        digest="7fe21092182a8f72", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}; "
              "ed.Mvc.GetProxy(ed.RankBoardModel).curServerID = 1; ed.Mvc.GetProxy(ed.PlayerWarZoneModel).WarZoneID = "
              "1"),
    Row("localArena", "queryTopScoreScroll", "1032/13", "local_arena.Up_QueryTopScoreScroll", {"queryTopScoreScroll":
        {"svrID": 1, "type": 2}}, "read-only",
        "READ IN CODE: the rest of that board (RankBoardModel.ReqAllData); the handler stores the count and the ranks "
        "(RankBoardModel.ReloadStepData). prime sets the server's id, the argument",
        sender="ArenaProxy.ReqGetAllRankBoardData", args=(5, [0], 2), gate=("Module_LocalArena",),
        code=("RankBoardModel.ReqAllData", "RankBoardModel.ReloadStepData", "ArenaModel.SetTopScoreCnt"),
        digest="2ee9393e194bb1a3", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}; "
              "ed.Mvc.GetProxy(ed.RankBoardModel).curServerID = 1; ed.Mvc.GetProxy(ed.PlayerWarZoneModel).WarZoneID = "
              "1"),
    Row("deck", "matchBattle", "1050/4", "deck.Up_MatchBattle", {"matchBattle": {}}, "changes",
        "READ IN CODE: looks for an opponent and starts a match (DeckMatchView.Send); the handler stores the room "
        "(DeckModel.SetRoomData)"),
    Row("deck", "endBattle", "1050/6", "cs_common.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: reports the result of a battle that has been fought (DeckController._onHandleDeckEndBattle)",
        why="session state"),
    Row("academyWorld", "openGuildPanel", "1067/1", "msg.Empty", {"openGuildPanel": {}}, "read-only",
        "READ IN CODE: sent when a view needs the guild's data, for a player in a guild "
        "(AcademyWorldController._requestGuildPanelData); the handler stores the panel and two amounts of coins "
        "(AcademyWorldModel.SetGuildPanelData), and the reply has no reward field. prime stands in for the scene its "
        "model makes",
        sender="AcademyWorldProxy.ReqOpenGuildPanel", gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        code=("AcademyWorldModel.SetGuildPanelData",), digest="f45ab372b96381d7", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "voteTimeSlot", "1067/2", "uint32", {"voteTimeSlot": 0}, "changes",
        "READ IN CODE: votes for the guild's time (AcademyWorldController.VoteTimeSlot); the handler stores the votes"),
    Row("academyWorld", "help", "1067/4", "int64", {"help": 0}, "changes",
        "READ IN CODE: lends the player's teams to a member (AcademyWorldController.HelpMember); the handler stores "
        "the squads"),
    Row("academyWorld", "openWorldPanel", "1067/5", "msg.Empty", {"openWorldPanel": {}}, "read-only",
        "READ IN CODE: the guilds and the regions of the academy world (AcademyWorldController.RequestWorldPanelData, "
        "which asks for a guild that was matched); the handler stores them (AcademyWorldModel.SetWorldPanelData)",
        sender="AcademyWorldProxy.ReqOpenWorldPanel", gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        code=("AcademyWorldModel.SetWorldPanelData",), digest="889c55a74771882c", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "openCrystalPanel", "1067/6", "uint32", {"openCrystalPanel": 1}, "read-only",
        "READ IN CODE: the defenders of a crystal (AcademyWorldController.EnsureCrystalPanelData); the handler stores "
        "the crystal (AcademyWorldModel.SetCrystalData). Taking it is a battle, a request of its own",
        sender="AcademyWorldProxy.ReqOpenCrystalPanel", args=(1,), gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        code=("AcademyWorldModel.SetCrystalData",), digest="71e8fe0e39ac48c0", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "worldRecord", "1067/10", "msg.Empty", {"worldRecord": {}}, "read-only",
        "READ IN CODE: what the guilds did in the academy world (AcademyWorldMessageView._requestRecords); the "
        "handler hands the list to the view",
        sender="AcademyWorldProxy.ReqWorldRecord", gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        code=("AcademyWorldMessageView._requestRecords",), digest="d34fefb18ae156c6", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "weeklySettleRecord", "1067/12", "msg.Empty", {"weeklySettleRecord": {}}, "read-only",
        "READ IN CODE: the last week's result of the guilds (AcademyWorldController.RequestWeeklySettleRecord); the "
        "handler stores it (AcademyWorldModel.SetSettlementData). Sent alone: the notice's caller takes a red dot off "
        "by a request of its own (_removeWeeklySettleFlag)",
        sender="AcademyWorldProxy.ReqWeeklySettleRecord", gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        code=("AcademyWorldModel.SetSettlementData",), digest="5c1837adcad75cd0", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "spanSettleRecord", "1067/13", "msg.Empty", {"spanSettleRecord": {}}, "never",
        "READ IN CODE: no function of the client sends it; its result comes by a push",
        why="no sender"),
    Row("academyWorld", "honorRecord", "1067/16", "int64", {"honorRecord": 0}, "read-only",
        "READ IN CODE: the honours of a player in past academy worlds, without an argument the player's own "
        "(AcademyWorldController.OpenHistoryHonorView); the handler hands them to the view",
        sender="AcademyWorldProxy.ReqHonorRecord", gate=("ScheduleType_AcademyWorld",), digest="54998ee4cb4a1b99",
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "cupRecord", "1067/17", "academy_world.Up_CupRecord", {"cupRecord": {"academyCupID": 1,
        "academyWorldID": 1}}, "read-only",
        "READ IN CODE: the record of a cup (AcademyWorldController.EnsureCupRecordData, from a message in the chat); "
        "the handler hands it to the view",
        sender="AcademyWorldProxy.ReqCupRecord", args=(1, 1), gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        digest="740de43c6c168503", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("academyWorld", "setSquads", "1067/22", "academy_world.Up_SetSquads", {"setSquads": {}}, "changes",
        "READ IN CODE: saves the guild's squads (AcademyWorldController.SaveGuildSquads); the handler stores them"),
    Row("academyWorld", "declareWar", "1067/23", "academy_world.Up_DeclareWar", {"declareWar": {}}, "changes",
        "READ IN CODE: declares war on a region (AcademyWorldController.DeclareWar); the handler stores the guilds "
        "now at war there (AcademyWorldModel.SetRegionWarGids)"),
    Row("academyWorld", "cancelWar", "1067/24", "uint32", {"cancelWar": 0}, "changes",
        "READ IN CODE: takes a declaration of war back (AcademyWorldController.CancelWar); the handler stores the "
        "guilds now at war there (AcademyWorldModel.SetRegionWarGids)"),
    Row("academyWorld", "replaceWarSquad", "1067/25", "academy_world.Up_ReplaceWarSquad", {"replaceWarSquad": {}},
        "changes",
        "READ IN CODE: sends another squad to a war (AcademyWorldController.ReplaceWarSquad); the handler stores the "
        "guilds now at war there (AcademyWorldModel.SetRegionWarGids)"),
    Row("academyWorld", "setGarrison", "1067/26", "academy_world.Up_SetGarrison", {"setGarrison": {}}, "changes",
        "READ IN CODE: sends a squad to defend a region (AcademyWorldController.SetGarrison); the handler stores the "
        "guilds now at war there (AcademyWorldModel.SetRegionWarGids)"),
    Row("academyWorld", "cancelGarrison", "1067/28", "uint32", {"cancelGarrison": 0}, "changes",
        "READ IN CODE: calls a squad back (AcademyWorldController.CancelGarrison); the handler stores the guilds now "
        "at war there (AcademyWorldModel.SetRegionWarGids)"),
    Row("academyWorld", "replaceGarrisonSquad", "1067/29", "academy_world.Up_ReplaceGarrisonSquad",
        {"replaceGarrisonSquad": {}}, "changes",
        "READ IN CODE: sends another squad to defend a region (AcademyWorldController.ReplaceGarrisonSquad); the "
        "handler stores the guilds now at war there (AcademyWorldModel.SetRegionWarGids)"),
    Row("teamBattle", "reconnect", "1068/4", "msg.Empty", {"reconnect": {}}, "changes",
        "ASSUMED: puts the player back into a team battle he was in (TeamBattleController.PlayerReconnect); the "
        "server may show him to the others as present. The handler only hands the battle to its caller"),
    Row("idleArena", "openPanel", "1069/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the handler stores the panel (IdleArenaModel.ApplyPanelSnapshot). Sent alone: on the event it "
        "fires the client asks for the welcome, which moves the time of the last visit, by a request of its own "
        "(IdleArenaController.TryRequestWelcome)",
        sender="IdleArenaProxy.ReqOpenPanel", gate=("ScheduleType_IdleArena",),
        code=("IdleArenaModel.ApplyPanelSnapshot", "IdleArenaController.TryRequestWelcome"), digest="0a5f262b3f29933d",
        others=True),
    Row("idleArena", "welcome", "1069/2", "msg.Empty", {"welcome": {}}, "changes",
        "READ IN CODE: tells what happened since the last visit and counts as the visit: the handler sets lastEnterTs "
        "and the last score and rank to now (IdleArenaModel.ApplyWelcome)"),
    Row("idleArena", "dailyReport", "1069/3", "msg.Empty", {"dailyReport": {}}, "read-only",
        "READ IN CODE: the numbers of the day's battles (IdleArenaController.RequestDailyReport, from the history and "
        "the welcome); the handler stores them (IdleArenaModel.ApplyDailyReport). The sender waits for the panel, so "
        "prime stands in for its span",
        sender="IdleArenaProxy.ReqDailyReport", gate=("ScheduleType_IdleArena",),
        code=("IdleArenaModel.ApplyDailyReport", "IdleArenaModel.GetSpanID"), digest="a796c4017f2e6356",
        prime="ed.Mvc.GetProxy(ed.IdleArenaModel).panelSnapshot = {spanID = 1}"),
    Row("idleArena", "queryHeroStats", "1069/4", "uint32", {"queryHeroStats": 1}, "read-only",
        "READ IN CODE: how often the heroes of a rank level win (IdleArenaController.RequestHeroStats); the handler "
        "stores it (IdleArenaModel.ApplyHeroStats). The sender waits for the panel, so prime stands in for its span",
        sender="IdleArenaProxy.ReqHeroStats", args=(1,), gate=("ScheduleType_IdleArena",),
        code=("IdleArenaModel.ApplyHeroStats", "IdleArenaModel.GetSpanID"), digest="c46085a3e37f9861",
        prime="ed.Mvc.GetProxy(ed.IdleArenaModel).panelSnapshot = {spanID = 1}"),
    Row("idleArena", "queryRecords", "1069/5", "idle_arena.Up_QueryRecords", {"queryRecords": {"battleGroupID": 1,
        "teamIdx": 1}}, "read-only",
        "READ IN CODE: the battles of one of the player's teams (IdleArenaController.OpenHistoryView, "
        "RequestRecords); the handler stores them (IdleArenaModel.ApplyRecords). The sender waits for the panel, so "
        "prime stands in for its span",
        sender="IdleArenaProxy.ReqRecords", args=(1, 1), gate=("ScheduleType_IdleArena",),
        code=("IdleArenaModel.ApplyRecords", "IdleArenaModel.GetSpanID", "IdleArenaController.OpenHistoryView"),
        digest="3f38858898c1d855", others=True,
        prime="ed.Mvc.GetProxy(ed.IdleArenaModel).panelSnapshot = {spanID = 1}"),
    Row("fightPit", "queryOppo", "1078/1", "uint32", {"queryOppo": 0}, "changes",
        "ASSUMED: the reply is an opponent and the battle that follows names the pit alone (msg.BtArg.fightPit), so "
        "this request may draw the opponent and keep him. The handler only stores him (FightPitModel.InitOppoData)",
        others=True),
    Row("fightPit", "betOpenPanel", "1078/5", "msg.Empty", {"betOpenPanel": {}}, "read-only",
        "READ IN CODE: the bets of the fight pit and what the player chose (ActivityFightPitNode.OnBettingClick); the "
        "handler stores them (FightPitModel.SetBettingData), and the rewards of won bets are taken in the reward hub",
        sender="FightPitProxy.ReqBettingData", gate=("ScheduleType_FightPit",), code=("FightPitModel.SetBettingData",),
        digest="3f8bfd681413bb69"),
    Row("championship", "queryRecord", "1081/3", "int64", {"queryRecord": 1}, "read-only",
        "READ IN CODE: the matches of a player in the championship, his own in the history "
        "(ChampionshipController.OpenHistoryView); the handler hands them to its caller",
        sender="ChampionshipNet.ReqQueryRecord", args=(1,), gate=("Module_Championship",), digest="c26a53fd9a60f00b",
        others=True),
    Row("duel", "openPanel", "1089/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the tour that is running; the handler stores it (DuelModel.InitData, SetEnemySummary). Sent "
        "alone: a caller goes on to end a finished tour by a request of its own (DuelController._endTour)",
        sender="DuelNet.OpenPanel", gate=("Module_Duel", "ScheduleType_Duel"), code=("DuelModel.InitData",
        "DuelModel.SetEnemySummary", "DuelModel.IsTourStarted"), digest="2284f6c4574b6940", others=True),
    Row("duel", "endTour", "1089/3", "msg.Empty", {"endTour": {}}, "changes",
        "READ IN CODE: ends the tour that is running (DuelController._endTour); the handler stores the result "
        "(DuelModel.EndTour)"),
    Row("duel", "exchangeArtifact", "1089/7", "duel.Up_ExchangeArtifact", {"exchangeArtifact": {}}, "changes",
        "READ IN CODE: moves an artifact from one hero to another (DuelController._editEquip); the handler stores "
        "both heroes"),
    Row("duel", "matchBattle", "1089/16", "msg.Empty", {"matchBattle": {}}, "changes",
        "READ IN CODE: looks for an opponent and opens a room (DuelController.OnTryMatch); the handler stores the "
        "room (DuelModel.SetRoomData)"),
    Row("sparring", "challenge", "1092/2", "cs_common.Up_AutoBattle", {"challenge": {}}, "changes",
        "READ IN CODE: fights a player (SparringController.HandleSparringStartBattle); the server keeps the result in "
        "both players' history"),
    Row("sparring", "setDefence", "1092/3", "sparring.Up_SetDefence", {"setDefence": {}}, "changes",
        "READ IN CODE: sets the defending teams; the handler stores the wait for the next change"),
    Row("sparring", "queryOppo", "1092/5", "int64", {"queryOppo": 1}, "read-only",
        "READ IN CODE: the defending teams of a player, for the preparation of a sparring match "
        "(CommonPlayerCardView.OnBattleOtherClick, SparringController.EnterPrepare); the handler stores them "
        "(SparringModel.InitOppoData). Sent alone: the battle is challenge, a request of its own that names the "
        "player",
        sender="SparringProxy.ReqGetOppoData", args=(1,), gate=("Module_Sparring",),
        code=("SparringModel.InitOppoData",), digest="f523d35473c5eeb5", others=True),
    Row("puzzle_match", "startMatch", "1108/1", "uint32", {"startMatch": 0}, "changes",
        "READ IN CODE: starts to look for a team (PuzzleMatchManager.StartMatch); the handler stores the team "
        "(PuzzleMatchModel.OnStartMatch)"),
    Row("puzzle_match", "lastTeam", "1108/3", "uint32", {"lastTeam": 1}, "read-only",
        "READ IN CODE: the team last formed and its room, when the push with the room did not come "
        "(PuzzleMatchMainView.GotoMiniPlay); the handler stores them (PuzzleMatchModel.OnRefreshMatchTeam)",
        sender="PuzzleMatchProxy.ReqLastMatchTeam", args=(1,), code=("PuzzleMatchModel.OnRefreshMatchTeam",
        "PuzzleMatchMainView.GotoMiniPlay"), digest="73f38cf9f8bc47f6"),
    Row("tournament", "endMatch", "1111/3", "msg.Empty", {"endMatch": {}}, "changes",
        "READ IN CODE: ends the match that is running (TournamentController.OnMatchGiveUp, OpenSettleView); the "
        "handler stores the result (TournamentModel.UpdateMatchHistoryData)"),
    Row("cardGame", "query", "1122/2", "card_game.Up_Query", {"query": {"typ": 1}}, "read-only",
        "READ IN CODE: the state of the card game the player sits in (BoardCardPlayFacade.SendQuery, with the "
        "constant CardRemove); the handler stores it (BoardCardPlayModel.UpdateBasicCardPlayData)",
        sender="BoardCardPlayNet.ReqQuery", args=(1,), code=("BoardCardPlayFacade.SendQuery",
        "BoardCardPlayModel.UpdateBasicCardPlayData"), digest="4b61feb92cecaeab", others=True),
    Row("cardGame", "cardRemoveCheat", "1122/16", "card_game.Up_CardRemoveCheat", {"cardRemoveCheat": {}}, "changes",
        "READ IN CODE: puts other cards into the player's hand (BoardCardPlayFacade.SendChangeCards, "
        "BoardCardPlayMainView.OnClickChange)"),
    Row("gridArena", "startTour", "1162/2", "msg.Empty", {"startTour": {}}, "changes",
        "READ IN CODE: starts a tour and uses up a challenge: the reply holds the challenges left "
        "(GridArenaModel.ApplyStartTour)"),
    Row("gridArena", "chooseSupply", "1162/4", "enumx.GridArenaSupplyCategory", {"chooseSupply": {}}, "changes",
        "READ IN CODE: chooses the kind of a supply (GridArenaController.ChooseSupply); the handler stores the draw "
        "(GridArenaModel.ApplySupply)"),
    Row("gridArena", "pickSupply", "1162/5", "uint32", {"pickSupply": 0}, "changes",
        "READ IN CODE: takes one of the supplies (GridArenaController.PickSupply); the handler stores the rest "
        "(GridArenaModel.ApplySupply)"),
    Row("gridArena", "recruit", "1162/6", "uint32", {"recruit": 0}, "changes",
        "READ IN CODE: takes heroes into the tour (GridArenaController.Recruit); the handler stores them "
        "(GridArenaModel.ApplyRecruit)"),
    Row("gridArena", "placePiece", "1162/7", "msg.GridArenaPiece", {"placePiece": {}}, "changes",
        "READ IN CODE: puts a piece on the board (GridArenaController.PlacePiece); the handler stores the board "
        "(GridArenaModel.ApplyBoard)"),
    Row("gridArena", "recallPiece", "1162/8", "msg.GridArenaPiece", {"recallPiece": {}}, "changes",
        "READ IN CODE: takes a piece off the board (GridArenaController.RecallBoardPiece); the handler stores the "
        "board (GridArenaModel.ApplyBoard)"),
    Row("gridArena", "match", "1162/9", "msg.Empty", {"match": {}}, "changes",
        "READ IN CODE: looks for an opponent (GridArenaController.Match); the handler stores him "
        "(GridArenaModel.ApplyOpponent)"),
    Row("gridArena", "recallAll", "1162/13", "msg.Empty", {"recallAll": {}}, "changes",
        "READ IN CODE: takes every piece off the board (GridArenaController.RecallAllBoardPieces); the handler stores "
        "the board (GridArenaModel.ApplyBoard)"),
    Row("gridArena", "queryRecordDetail", "1162/12", "uint32", {"queryRecordDetail": 1}, "read-only",
        "READ IN CODE: the rounds of a past tour (GridArenaController.OpenRecordBagView, OpenSettleView); the handler "
        "hands them to the view",
        sender="GridArenaProxy.ReqQueryRecordDetail", args=(1,), gate=("ScheduleType_GridArena",),
        code=("GridArenaController.OpenRecordBagView",), digest="dfd2767ba8b17247", others=True),
)
