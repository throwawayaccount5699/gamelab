"""Batch `guild` (OPT-77): the guild's hall, chest, merger, bosses, raid, war and votes.

Read in WORK/decompiled (hot-update 1463096). "Sent alone" is used as in batch `pve`.

**Who may open what.** The client asks its own position before it opens a list for those who manage the guild; the login
gives that position (`guildInfo.pos`). For most lists the table `GuildOperation` names the positions of an operation
(GuildModel.IsIHavePermission, hu_game_common1.lua 350059-350116); the merger is the president's alone
(GuildMergerController._canOperateMerge); the war's sign-up is for the positions in `GuildWarSignUpOrder`
(GuildWarModel.IsSignupAdministrator, 157315). A player of another position gives no argument set.

**The panels with an exit.** Seven panels here have a request that leaves them, or push their state while they are open. They
are assumed to change something (their rows are ASSUMED, and they are not sent), so what only they hold is not at hand: a
war's match and round, a raid's paths.
"""
from gamelab.client.readings import Args, Source
from gamelab.client.readings.boards import SCENE
from gamelab.client.screens import Row

DAY = 86400
APPLICANTS = 20      # the first players who signed up for the war whose teams are asked for
WAVES = 3            # the waves of a stage of the talent tower (MagicTalentTowerConfig.WaveCount)

BOX, SIGNUP = ("guild", "enterBox"), ("guildWarSignup", "openManagePanel")


def _pos(ctx):
    """The player's position in his guild, or 0 without one."""
    guild = ctx.login.guildInfo
    return guild.pos if guild.gid > 0 else 0


def _may(ctx, operation):
    """GuildModel.IsIHavePermission."""
    row = ctx.table("GuildOperation").get(ctx.enum("GuildOperation")["GuildOperation_" + operation], {})
    return _pos(ctx) > 0 and _pos(ctx) in row.get("PosList", {}).values()


def _president(ctx):
    return _pos(ctx) == ctx.enum("GuildPos")["GuildPos_President"]


def _signup(ctx):
    return _pos(ctx) in ctx.table("GuildWarSignUpOrder")


def _when(state, label):
    """One request without an argument, when the player's position allows it."""
    return lambda ctx: [Args((), label=label)] if state(ctx) else []


def _alone(ctx):
    return ctx.login.guildInfo.gid <= 0


def _own(args):
    return lambda ctx: [Args(args(ctx.login.guildInfo.gid), label="own guild")] if ctx.login.guildInfo.gid > 0 else []


def _open_ids(ctx):
    """The ids of the schedules that the login names as open now."""
    return {s.id for s in ctx.login.user.schedules if s.openTs <= ctx.now and (not s.closeTs or ctx.now < s.closeTs)}


def _raids(ctx):
    if _alone(ctx):
        return []
    opened, gid = _open_ids(ctx), ctx.login.guildInfo.gid
    return [Args((gid, i), label=f"own guild, raid {i}") for i, r in sorted(ctx.table("GRaid").items())
            if r["ScheduleID"] in opened]


def _exchanges(ctx):
    opened = set() if _alone(ctx) else _open_ids(ctx)
    return [Args((i,), label=f"exchange {i}") for i, r in sorted(ctx.table("GuildExchange").items())
            if r["Type"] == "Schedule" and r["TypeParam"] in opened]


def _assist(ctx):
    """The stage ahead, while help is left and the tower is not finished (MagicTalentTowerController.RequestChallenge). The
    reply holds the last stage passed and its waves (MagicTalentTowerModel._resolveProgress)."""
    stages, out = ctx.table("MagicTalentTowerBattle"), []
    for r in ctx.replies(("magicTalentTower", "openPanel")):
        stage = r.stageID if r.stageID and r.waveID < WAVES else r.stageID + 1
        if stage in stages and r.assistCD.leftTimes > 0:
            out.append(Args((stage,), label=f"stage {stage}"))
    return out


def _chest(ctx):
    if not _may(ctx, "ModifyBoxRule"):
        return []
    return [Args((r.autoBoxRule, r.autoBoxRuleMinExp), label="the rule in use") for r in ctx.replies(BOX) if r.autoBoxRule]


def _fighters(ctx):
    if not _signup(ctx):
        return []
    return [Args((a.member.userInfo.uid,), label=f"player {n} of the sign-up") for r in ctx.replies(SIGNUP)
            for n, a in enumerate((a for a in r.applicants if a.hasTeams), 1)]


def _none(ctx):
    return []


_WAR = "the match and the round are in guildWar.openPanel's reply, which is not sent (unknown effect)"
SOURCES = (
    Source(("guild", "filter"), "without a guild", "login", "guildInfo.gid; no filter is set before the player sets one "
           "(GuildModel.GetFilterParams)", 1, 20, _when(_alone, "guilds to join, no filter")),
    Source(("guild", "openMemberList"), "own guild", "login", "guildInfo.gid (GuildProxy.ReqEnterGuildDetail)", 1, 0,
           _own(lambda gid: (gid,))),
    Source(("guild", "queryGuildSummaries"), "own guild", "login", "guildInfo.gid (GuildModel._revalidateSelfFlagData)", 1, 20,
           _own(lambda gid: ([gid],))),
    Source(("guild", "openApplyList"), "may manage", "login", "guildInfo.pos, in GuildOperation.PosList of HandlerApply", 1, 0,
           _when(lambda ctx: _may(ctx, "HandlerApply"), "requests to join")),
    Source(("guild", "viewAutoBox"), "rule in use", "reply", "enterBox: autoBoxRule and autoBoxRuleMinExp; guildInfo.pos, in "
           "GuildOperation.PosList of ModifyBoxRule", 1, 20, _chest, needs=(BOX,)),
    Source(("guild", "openMergePanel"), "president", "login", "guildInfo.pos (GuildMergerController._canOperateMerge)", 1, 0,
           _when(_president, "merger")),
    Source(("magicTalentTower", "queryAssistHeroes"), "stage ahead", "reply", "openPanel: stageID and waveID (MagicTalentTowerModel."
           "GetCurrentBattleInfo), assistCD.leftTimes; MagicTalentTowerBattle.LevelID", 1, 0, _assist,
           needs=(("magicTalentTower", "openPanel"),)),
    Source(("graid", "openPathPanel"), "paths", "reply", "a path of the raid's map: the client opens it from inside the raid, "
           "and graid.enter is not sent (unknown effect)", 0, None, _none),
    Source(("graid", "openBossDamageRecord"), "own guild", "config", "GRaid.GRaidID of the raids whose ScheduleID the login "
           "names as open (GVEModel.UpdateEnterData); guildInfo.gid", 2, 20, _raids),
    Source(("guildExchange", "openPanel"), "open", "config", "GuildExchange.ID of the rows whose schedule (Type, TypeParam) "
           "the login names as open (GuildExchangeEntrance.OnEntranceClick)", 4, 0, _exchanges),
    Source(("guildWar", "queryTeams"), "teams", "reply", "players and teams of the war's map: " + _WAR, 0, None, _none),
    Source(("guildWar", "queryOtherGuild"), "guilds", "reply", "the guilds of the war's map: " + _WAR, 0, None, _none),
    Source(("guildWar", "queryContrib"), "members", "reply", _WAR, 0, None, _none),
    Source(("guildWar", "openHistoryLive"), "rounds", "reply", _WAR, 0, None, _none),
    Source(("guildWar", "openHistoryRoundReport"), "rounds", "reply", _WAR, 0, None, _none),
    Source(("guildWar", "openHistoryMatchReport"), "matches", "reply", _WAR, 0, None, _none),
    Source(("guildWar", "querySkirmishHis"), "from the skirmish", "reply", "the client opens it from the skirmish view, which "
           "asks for teams set in the war (GuildWarController.OpenSkirmishMainView); guildWar.openPanel holds them and is not "
           "sent (unknown effect)", 0, None, _none),
    Source(("guildWarSignup", "openManagePanel"), "may manage", "login", "guildInfo.pos, a row of GuildWarSignUpOrder", 1, 0,
           _when(_signup, "sign-up")),
    Source(("guildWarSignup", "query"), "may manage", "login", "guildInfo.pos, a row of GuildWarSignUpOrder", 1, 0,
           _when(_signup, "sign-up, the players")),
    Source(("guildWarSignup", "previewTeams"), "players", "reply", "openManagePanel: the applicants with teams", APPLICANTS, 20,
           _fighters, needs=(SIGNUP,)),
)

ROWS = (
    Row("guild", "enterHall", "1014/1", "guild.Up_EnterHall", {"enterHall": {}}, "changes",
        "ASSUMED: the player enters the guild hall and leaves it with exitHall, which sends his place; the server may "
        "show him to the others from this request on. The handler only stores the hall (GuildModel.UpdateEnterGuild)"),
    Row("guild", "recommend", "1014/3", "msg.Empty", {"recommend": {}}, "changes",
        "ASSUMED: by its name and its button it replaces the list the server offers. "
        "READ IN CODE: the guilds offered to a player without one, asked again by the list's button "
        "(GuildListView.OnRefreshClick, OnEmptyBtnClick); the handler stores the list "
        "(GuildModel.UpdateRefreshRecommendGuildList)",
        sender="GuildProxy.ReqRefreshRecommendGuildList", gate=("Module_Guild",),
        code=("GuildModel.UpdateRefreshRecommendGuildList", "GuildModel.UpdateGuildList"), digest="39e5546eed51056e"),
    Row("guild", "search", "1014/4", "string", {"search": ""}, "never",
        "READ IN CODE: the text is what the player types (GuildListView.OnSearchBtnClick, "
        "GuildMergerMainView._onSearchClick)",
        why="typed", others=True),
    Row("guild", "filter", "1014/5", "guild.Up_Filter", {"filter": {}}, "read-only",
        "READ IN CODE: the same list by the filters set in the view, none at first (GuildListView.OnFilterChanged, "
        "GuildModel.GetFilterParams); the handler stores it as the list of recommend",
        sender="GuildProxy.ReqFilterGuildList", gate=("Module_Guild",), code=("GuildModel.GetFilterParams",
        "GuildModel.UpdateRefreshRecommendGuildList"), digest="0e171f6d474287dd",
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guild", "openMemberList", "1014/6", "int64", {"openMemberList": 1}, "read-only",
        "READ IN CODE: the page and the members of a guild. Sent alone: the function used here hands the reply to its "
        "caller (GuildProxy.ReqGuildMemberList); GuildProxy.ReqEnterGuildDetail and ReqOpenGuildMemberList store it",
        sender="GuildProxy.ReqGuildMemberList", args=(1,), gate=("Module_Guild",),
        code=("GuildProxy.ReqEnterGuildDetail", "GuildProxy.ReqOpenGuildMemberList", "GuildModel.UpdateOpenMemberList"),
        digest="b857aafe5ee18e06", others=True, text=True),
    Row("guild", "apply", "1014/8", "int64", {"apply": 0}, "changes",
        "READ IN CODE: asks to join a guild; the handler puts the player in it or books the request "
        "(GuildModel.UpdateApplyGuild)"),
    Row("guild", "queryGuildSummaries", "1014/10", "guild.Up_QueryGuildSummaries", {"queryGuildSummaries": {"gids":
        [1]}}, "read-only",
        "READ IN CODE: name, level and president of guilds by id; the handler hands them to its caller "
        "(GuildProxy.ReqQueryGuildSummary, RankProxy.ReqGSummeryList)",
        sender="GuildProxy.ReqQueryGuildSummary", args=([1],), gate=("Module_Guild",),
        code=("RankProxy.ReqGSummeryList",), digest="c50f6f7b2e414e26", others=True),
    Row("guild", "openApplyList", "1014/11", "msg.Empty", {"openApplyList": {}}, "read-only",
        "READ IN CODE: the players who asked to join; the handler stores them (GuildModel.UpdateOpenApplyList). An "
        "answer is approveApply or rejectApply. Only those who manage the guild open it "
        "(GuildInformationView.OnViewMoreShow)",
        sender="GuildProxy.ReqOpenApplyList", gate=("Module_Guild",), code=("GuildModel.UpdateOpenApplyList",
        "GuildModel.IsIHavePermission"), digest="3ec60b8551c8aff1", others=True),
    Row("guild", "approveApply", "1014/12", "int64", {"approveApply": 0}, "changes",
        "READ IN CODE: takes a player into the guild; the handler takes him off the list of requests "
        "(GuildModel.UpdateApproveApply)"),
    Row("guild", "sendMail", "1014/24", "guild.Up_SendMail", {"sendMail": {}}, "never",
        "READ IN CODE: title and text are what the player types (GuildInformationView.OnMailConfirm, "
        "GuildManageCell.OnMailConfirm)",
        why="typed"),
    Row("guild", "enterBox", "1014/29", "msg.Empty", {"enterBox": {}}, "read-only",
        "READ IN CODE: the guild's chest and how it is shared out (GuildController.EnterGuildChestView); the handler "
        "stores it (GuildModel.UpdateChestDataOnOpen), and the reward is taken by recvBoxReward, a request of its "
        "own, from the view shown while isBoxRewardRecvd is false (GuildController.CheckGuildChestPrepared)",
        sender="GuildProxy.ReqOpenChestView", gate=("Module_Guild",), code=("GuildModel.UpdateChestDataOnOpen",
        "GuildModel.UpdateChestListData"), digest="a0171fb941f38fe1"),
    Row("guild", "modifyBoxRule", "1014/30", "guild.Up_ModifyBoxRule", {"modifyBoxRule": {}}, "changes",
        "READ IN CODE: saves the rule by which the chest is shared out (GuildChestSettingView.OnSaveBtnClicked)"),
    Row("guild", "viewAutoBox", "1014/31", "guild.Up_ViewAutoBox", {"viewAutoBox": {"minExp": 0, "allocRule": 1}},
        "read-only",
        "READ IN CODE: how the chest would be shared out by a rule and a least contribution "
        "(GuildChestSettingView.OnPreviewBtnClicked); the handler stores the preview "
        "(GuildModel.UpdateChestListData). The rule is saved by modifyBoxRule, a request of its own. Only those who "
        "manage the guild open it",
        sender="GuildProxy.ReqPreviewChest", args=(1, 0), gate=("Module_Guild",),
        code=("GuildModel.UpdateChestListData", "GuildModel.IsIHavePermission"), digest="5b9270ceaaa6111f", others=True),
    Row("guild", "openMergePanel", "1014/35", "msg.Empty", {"openMergePanel": {}}, "read-only",
        "READ IN CODE: the guilds to merge with and the invitations; the handler stores them "
        "(GuildMergerModel.SetMergePanelData). The president alone opens it (GuildMergerController._canOperateMerge)",
        sender="GuildMergerProxy.ReqOpenMergePanel", gate=("Module_Guild",), code=("GuildMergerModel.SetMergePanelData",
        "GuildMergerController._canOperateMerge"), digest="3f8ae98663e20b95", others=True),
    Row("guild", "refreshMergeRecommend", "1014/36", "msg.Empty", {"refreshMergeRecommend": {}}, "changes",
        "ASSUMED: by its name it replaces the list the server recommends. "
        "READ IN CODE: the guilds to merge with once more (GuildMergerController.RefreshRecommend, without a price or "
        "a wait); the handler stores them (GuildMergerModel.SetRecommendList). The president alone sends it",
        sender="GuildMergerProxy.ReqRefreshRecommend", gate=("Module_Guild",),
        code=("GuildMergerModel.SetRecommendList", "GuildMergerController.RefreshRecommend",
        "GuildMergerController._canOperateMerge"), digest="952559871f9592a9"),
    Row("guild", "inviteMerge", "1014/37", "guild.Up_InviteMerge", {"inviteMerge": {}}, "changes",
        "READ IN CODE: invites guilds to merge; the handler adds the invitations sent "
        "(GuildMergerModel.UpdateSentInvites)"),
    Row("guild", "createGroup", "1014/41", "guild.Up_CreateGroup", {"createGroup": {}}, "never",
        "READ IN CODE: the group's name is what the player types (GuildController._onGroupCreateReq)",
        why="typed"),
    Row("guildBoss", "openPanel", "1045/1", "msg.Empty", {"openPanel": {}}, "changes",
        "ASSUMED: the module has an exitPanel and pushes the boss's state (GuildBossModel.RefreshPushData): the "
        "server may keep the player as present from this request on. The handler only stores "
        "(GuildBossModel.RefreshEntryData)",
        others=True),
    Row("guildBoss", "autoBattle", "1045/3", "cs_common.Up_AutoBattle", {"autoBattle": {}}, "changes",
        "READ IN CODE: fights the guild boss and uses up an attempt; the handler hands the result to the view "
        "(GuildBossProxy.ReqAutoBattle)"),
    Row("guildOrder", "openPanel", "1048/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the view opens, and every 7 seconds while it is open "
        "(GuildOrderController.OpenMainView, StartTimeCounter); the handler stores the counts and the top members "
        "(GuildOrderModel.UpdateOpenPanelData). A reward is taken by recvReward, a request of its own. prime stands "
        "in for the scene its proxy makes when it is made",
        sender="GuildOrderProxy.ReqOpenMainPanel", gate=("ScheduleType_GuildOrder", "Module_Guild"),
        code=("GuildOrderProxy.Send", "GuildOrderModel.UpdateOpenPanelData"), digest="6eab17cd1117e4b9", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("magicTalentTower", "queryAssistHeroes", "1056/2", "uint32", {"queryAssistHeroes": 1}, "read-only",
        "READ IN CODE: the heroes that members lend for a stage, asked before the battle is prepared "
        "(MagicTalentTowerController.RequestChallenge). Sent alone: its caller opens the preparation, and the attempt "
        "is taken by autoBattle",
        sender="MagicTalentTowerProxy.ReqQueryAssistHeroes", args=(1,), gate=("Module_MagicTalentTower",
        "Module_Guild"), code=("MagicTalentTowerProxy._send", "MagicTalentTowerController.RequestChallenge",
        "MagicTalentTowerController.EnterPrepareNext", "MagicTalentTowerModel.GetAssistLeftTimes"),
        digest="ecfc84cda2e1a473", others=True),
    Row("guildVs", "openBossPanel", "1065/1", "msg.Empty", {"openBossPanel": {}}, "changes",
        "ASSUMED: the client sends exitBossPanel when it leaves (GuildVSController.OnExitGuildVS) and gets pushes of "
        "the boss's damage (GuildVSModel._onPushData): the server may keep the player as present from this request "
        "on. The handler only stores (GuildVSModel.RefreshBossPanel)",
        others=True),
    Row("guildVs", "openReportPanel", "1065/5", "msg.Empty", {"openReportPanel": {}}, "changes",
        "ASSUMED: the summary also opens by itself on the server's flag popupPioneerResult "
        "(GuildVSModel.RefreshPortalData): the client clears only its own copy and then sends this "
        "(GuildVSController._tryShowLoginPopups, _onOpenSummary), so this request may be what clears the server's. "
        "The handler only stores (GuildVSModel.RefreshReportPanel)",
        others=True),
    Row("guildVs", "openFinalReport", "1065/9", "msg.Empty", {"openFinalReport": {}}, "changes",
        "ASSUMED: hasReport may mean a report handed over once. The handler only stores "
        "(GuildVSModel.RefreshFinalReport); the week's reward is a request of its own "
        "(GuildVSController._showWeekSettlement)",
        others=True),
    Row("graid", "enter", "1079/1", "msg.Empty", {"enter": {}}, "changes",
        "ASSUMED: the player goes into the raid and leaves it with exit; the module pushes the raid's state, so the "
        "server may keep the player as present from this request on. The handler only stores "
        "(GVEModel.UpdateEnterData, SetInGVE)"),
    Row("graid", "chooseBase", "1079/3", "uint32", {"chooseBase": 0}, "changes",
        "READ IN CODE: joins the players of a base (GVEFortressView.OnClickJoin); the handler moves the player there "
        "(GVEModel.UpdateChooseBase)"),
    Row("graid", "openPathPanel", "1079/4", "uint32", {"openPathPanel": 1}, "read-only",
        "READ IN CODE: the monsters of a path on the raid's map (GVEUIController.OnGvePathClicked); the handler "
        "stores them (GVEModel.UpdateOpenPathPanel)",
        sender="GVEProxy.ReqOpenPathPanel", args=(1,), gate=("ScheduleType_GRaid", "Module_Guild"),
        code=("GVEModel.UpdateOpenPathPanel", "GVEUIController.OnGvePathClicked"), digest="d0bfc27a8ee4bcdc",
        others=True),
    Row("graid", "openBossDamageRecord", "1079/11", "graid.Up_OpenBossDamageRecord", {"openBossDamageRecord":
        {"graidID": 1, "gid": 1}}, "read-only",
        "READ IN CODE: the damage each member of a guild did in a raid (GVERankInfoView.UpdateMembersList); the "
        "handler hands it to the view",
        sender="GVEProxy.ReqBossDamageRecord", args=(1, 1), gate=("ScheduleType_GRaid", "Module_Guild"),
        code=("GVERankInfoView.UpdateMembersList",), digest="9789849ba4bf10fb", others=True),
    Row("guildExchange", "openPanel", "1088/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the guild's collection (GuildExchangeController.OnOpenGuildExchangeMainView, which sends it "
        "only with a guild); the handler stores it (GuildExchangeModel.UpdateOpenPanelData). buy and donate are "
        "requests of their own",
        sender="GuildExchangeProxy.ReqOpenPanel", args=(1,), gate=("ScheduleType_GuildExchange", "Module_Guild"),
        code=("GuildExchangeModel.UpdateOpenPanelData",), digest="1bb3132ec5bc8b8a", others=True),
    Row("guildWar", "openPanel", "1098/1", "msg.Empty", {"openPanel": {}}, "changes",
        "ASSUMED: the module has an exitPanel and pushes the war's state (GuildWarModel.UpdatePushData): the server "
        "may keep the player as present from this request on. The handler only stores and starts the live view "
        "(GuildWarModel.UpdateOpenPanelData, GuildWarLiveController.Initialize)",
        others=True, text=True),
    Row("guildWar", "queryTeams", "1098/7", "guild_war.Up_QueryTeams", {"queryTeams": {"users": [{"teamIDs": [1], "uid":
        1}]}}, "read-only",
        "READ IN CODE: the teams of players in the war, for those whose teams are not known yet "
        "(GuildWarModel.ReqTeamGS, GuildWarController.OpenGuildWarAreaDeployment); the handler stores them",
        sender="GuildWarProxy.ReqQueryTeamsUser", args=([{"uid": 1, "teamIDs": [1]}],), gate=("ScheduleType_GuildWar",
        "Module_Guild"), code=("GuildWarModel.ReqTeamGS",), digest="af58b0a70f56b8ac", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWar", "queryOtherGuild", "1098/12", "int64", {"queryOtherGuild": 1}, "read-only",
        "READ IN CODE: the members of another guild on the war's map (GuildWarController.OpenBaseCampView); the "
        "handler hands them to the view",
        sender="GuildWarProxy.ReqOpenOtherGuildMember", args=(1,), gate=("ScheduleType_GuildWar", "Module_Guild"),
        digest="ce34f7e904f77a3f", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWar", "queryContrib", "1098/14", "guild_war.Up_QueryContrib", {"queryContrib": {"roundID": 1, "matchID":
        1, "uid": 1}}, "read-only",
        "READ IN CODE: what a member did in a round (RankBoardGuildWarMember.OnClickContrib); the handler hands it to "
        "its caller, which fires OpenQueryContribView",
        sender="GuildWarProxy.ReqQueryContrib", args=(1, 1, 1), gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("RankBoardGuildWarMember.OnClickContrib",), digest="6f2e1c1e55baa63d", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWar", "openHistoryLive", "1098/16", "guild_war.Up_OpenHistory", {"openHistoryLive": {"roundID": 1,
        "matchID": 1}}, "read-only",
        "READ IN CODE: a past round of the war (GuildWarLiveRecordView.OnRoundToggleChanged); the handler stores it "
        "as the panel shown (GuildWarModel.UpdateOpenPanelData). Sent alone: that model may ask for openSkirmishPanel "
        "next",
        sender="GuildWarProxy.ReqOpenReportsPanel", args=(1, 1), gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.UpdateOpenPanelData",), digest="12d1d65d36e5c1b0", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWar", "openHistoryRoundReport", "1098/18", "guild_war.Up_OpenHistory", {"openHistoryRoundReport":
        {"roundID": 1, "matchID": 1}}, "read-only",
        "READ IN CODE: the summary of a past round (GuildWarLiveRecordView.OnClickRoundSummary); the handler stores "
        "it (GuildWarModel.UpdateRoundReportsPanelData)",
        sender="GuildWarProxy.ReqOpenRoundReportsPanel", args=(1, 1), gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.UpdateRoundReportsPanelData",), digest="f3ebdd2dbbbf2e10", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWar", "openHistoryMatchReport", "1098/19", "uint32", {"openHistoryMatchReport": 1}, "read-only",
        "READ IN CODE: the summary of a past match (GuildWarLiveRecordView.OnClickMatchRecord); the handler stores it "
        "(GuildWarModel.UpdateMatchReportsPanelData)",
        sender="GuildWarProxy.ReqOpenMatchReportsPanel", args=(1,), gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.UpdateMatchReportsPanelData",), digest="74569d4763239f57", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWar", "openSkirmishPanel", "1098/20", "msg.Empty", {"openSkirmishPanel": {}}, "changes",
        "ASSUMED: the reply holds the opponents and the time of their last draw, so the first opening may draw them. "
        "The handler only stores them (GuildWarModel.UpdateSkirmishOpenPanelData)",
        others=True),
    Row("guildWar", "setNemesisGuild", "1098/21", "int64", {"setNemesisGuild": 0}, "changes",
        "READ IN CODE: chooses the rival guild (GuildWarSkirmishChoseCell.OnClick); the handler stores the choice "
        "(GuildWarModel.UpdateSetNemesisGuildData)"),
    Row("guildWar", "querySkirmishHis", "1098/24", "msg.Empty", {"querySkirmishHis": {}}, "read-only",
        "READ IN CODE: the skirmishes fought (GuildWarController.OpenSkirmishHistoryView); the handler hands the list "
        "to the view",
        sender="GuildWarProxy.ReqQuerySkirmishHistory", gate=("ScheduleType_GuildWar", "Module_Guild"),
        digest="c6264cce0fb5dcb2", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWarSignup", "openManagePanel", "1100/2", "msg.Empty", {"openManagePanel": {}}, "read-only",
        "READ IN CODE: the players who signed up for the war; the handler stores them "
        "(GuildWarModel.SetSignupPlayerList, SetAutoApprovalPriority). The fighters are chosen by setCombat. Only "
        "those who manage the guild open it (GuildWarModel.IsSignupAdministrator)",
        sender="GuildWarProxy.ReqGuildWarSignupOpenManagePanel", gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.SetSignupPlayerList", "GuildWarModel.SetAutoApprovalPriority",
        "GuildWarModel.IsSignupAdministrator"), digest="fc4e52b012593517", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWarSignup", "query", "1100/4", "msg.Empty", {"query": {}}, "read-only",
        "READ IN CODE: the same players once more, after the fighters were set (GuildWarSignupReviewView._doSave); "
        "the handler stores them (GuildWarModel.SetSignupPlayerList). Only those who manage the guild open it",
        sender="GuildWarProxy.ReqGuildWarSignupQuery", gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.SetSignupPlayerList", "GuildWarModel.IsSignupAdministrator"), digest="a842a7bb462ecbfd",
        others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildWarSignup", "previewTeams", "1100/6", "int64", {"previewTeams": 1}, "read-only",
        "READ IN CODE: the teams of a player who signed up (GuildWarSignupPlayerCell._onTeamClick); the handler hands "
        "them to the view",
        sender="GuildWarProxy.ReqGuildWarSignupPreviewTeams", args=(1,), gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarSignupPlayerCell._onTeamClick", "GuildWarModel.IsSignupAdministrator"),
        digest="2dab4236781f9c2f", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("guildHuntRally", "openPanel", "1110/1", "msg.Empty", {"openPanel": {}}, "changes",
        "ASSUMED: the client sends exitPanel when it leaves, so the server may keep the player as present from this "
        "request on. The handler only stores (GuildHuntRallyModel.ApplySnapshot); the caller goes on to take the "
        "rewards of the reports shown (ClaimDisplayedReports)",
        others=True),
    Row("guildHuntRally", "joinRally", "1110/5", "uint32", {"joinRally": 0}, "changes",
        "READ IN CODE: joins a rally (GuildHuntRallyController.CommitJoinRally); the reply holds the rally with the "
        "player and the wait for the next reward"),
    Row("guildVault", "openPanel", "1132/1", "msg.Empty", {"openPanel": {}}, "changes",
        "ASSUMED: the module has an exitPanel: the server may keep the player as present from this request on. The "
        "caller only stores the map (GuildVaultController.OpenMapMainView)",
        others=True),
    Row("guildVote", "vote", "1139/2", "guild_vote.Up_Vote", {"vote": {}}, "changes",
        "READ IN CODE: votes in the guild (GuildVoteController.SubmitVote); the reply holds the vote as counted"),
)
