"""The read requests the client can send, and which of them were reviewed from its code (OPT-72).

Why: a full account snapshot opens every screen whose request only reads. No message says "this only reads": an empty
body is no proof (`gem.recycle` takes `msg.Empty`), nor is the name `openPanel` (a panel may hand something over once).
So the requests are listed by the schema (`universe`) and each one is sent only when a person has read its client code
and written it down here (`ROWS`). A candidate without a row is "not reviewed", and is not sent.

- **Universe**: every member of `cs.Up`'s oneof `req` times every member of its `Up_Union` (READ IN CODE, igame.pbe).
- **Candidate**: a request whose name starts with a read verb (`CANDIDATE`).
- **Row**: one reviewed candidate. `kind` is `read-only` (sent when a view opens or refreshes, no argument that names a
  thing to take, a handler that only stores or fires a view event, no reward, cost or one-time report), `changes`,
  `never` with a `why` of `NEVER_WHY`, or `unclear` with the reason in `evidence`. `gate` names what must be open: `enumx.Module` values
  (`ed.UnlockController:CheckModuleUnlocked`) or an `enumx.ScheduleType` value. `others`: the reply holds other
  players' data, their names included. `text`: it holds messages players wrote.
- **Digest**: `gamelab.client.probe.Probe.digest` over the sender and the functions in `code`. A row whose sender, body,
  request type or digest is no longer the pack's is stale (`drift`, `validate`) and is not sent: read it again.
  `code` names every function of the module that a handler calls and that stores or could send. Not covered: the
  client's shared framework (views, toasts, red dots, the player, schedule and unlock models), a controller
  that the probe's client has under no field of `ed` (the evidence names it), and the values of upvalues, so a changed
  local function or table that a covered function only refers to does not make a row stale.
- **Class** (`classify`, OPT-77): every request of the universe has one, a request without a row by a rule that never says
  `read-only`: the developers' module, a reply without data, or a reward or cost type in the reply (`changes`, by the
  schema alone: a reason not to send, not a reading). What no rule covers is `not classified`. The rows of the review
  batches are in `gamelab.client.readings`.

Evidence names functions of WORK/decompiled (hot-update 1463096), and lines where the first rows have them. "Handler" is
the function the client gives to `ed.Rpc:Send`, inside the sender or in the caller named, with all it calls. What it asks
for next counts too: a request that takes or sets something makes the row `unclear`, one that opens another panel is
that panel's own row.
"""
import re
from collections import Counter
from typing import NamedTuple

KINDS = ("read-only", "changes", "unclear", "never")
NEVER_WHY = ("no sender", "developers", "typed", "credential", "session state")
CLASSES = ("read-only", "changes", "never", "no data", "unclear", "not classified")
UNEXPLAINED = ("unclear", "not classified")
DEVELOPERS = "gm"     # the module of the developers' own commands
ALWAYS = "Always"     # the gate of a request whose view is open to every account
VIEW = re.compile(r"(?<![\w.])[A-Z]\w*(View|Window|Popup|Node)\b")   # a view's class name, not a function's
TAG = re.compile(r"(READ IN CODE|MEASURED|ASSUMED)\b")
CANDIDATE = re.compile(r"(open|query|get|load|show|search|view|list|sync)(?=[A-Z0-9_]|$)")
EMPTY = "msg.Empty"


class Request(NamedTuple):
    module: str     # the field of cs.Up, the name `ed.Rpc:Send` takes
    action: str
    id: str         # "module number/action number"
    request: str    # the full message name, or the scalar type's name
    reply: str      # the same for cs.Dn; "" when the reply union has no such member


class Row(NamedTuple):
    module: str
    action: str
    id: str
    request: str
    body: dict
    kind: str
    evidence: str
    sender: str = ""      # Class.function
    args: tuple = ()
    gate: tuple = ()
    code: tuple = ()      # functions the sender or its handler calls, in the digest beside it
    digest: str = ""
    others: bool = False
    text: bool = False
    why: str = ""         # of a `never` row: one of NEVER_WHY
    prime: str = ""       # Lua that sets stand-in fields on the client's objects, for a sender that reads its argument there

    @property
    def key(self):
        return self.module, self.action


class Problem(NamedTuple):
    key: tuple
    kind: str    # "invalid" (the row is wrong as written) or "stale" (the pack moved on)
    why: str


ROWS = (
    Row("dreamBoss", "openPanel", "1129/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sender hu_game_module7.lua 2572-2600; sent when the season data is refreshed and before the rank "
        "board (hu_game_common1.lua 119525-119560, hu_game_module2.lua 25405-25437); each handler calls "
        "DreamBossModel.InitData (hu_game_common3.lua 31862-31980), which stores; gate at hu_game_common1.lua 119525",
        sender="DreamBossNet.ReqOpenPanel", gate=("Module_DreamBoss",),
        code=("DreamBossNet._send", "DreamBossModel.InitData", "DreamBossModel.GetBossTable",
              "DreamBossModel.SetCurrentBoss", "DreamBossModel.GetCurrentTimeBoss"),
        digest="88f72dd48471feed", others=True),
    Row("tower", "openPanel", "1137/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sender hu_game_common2.lua; sent when TowerEntranceView opens; the "
        "handler calls TowerModel.UpdateTowerOpenPanelData (16435-16458), which stores; gate at 16163",
        sender="TowerProxy.ReqTowerOpenPanel", gate=("Module_Tower",),
        code=("TowerModel.UpdateTowerOpenPanelData", "TowerModel.SetTowerSeasonType",
              "TowerModel.SetTowerSeasonReward", "TowerModel.GetTowerSeasonType", "TowerModel.AddTower"),
        digest="9241cf8984e8340a", others=True),
    Row("idolTower", "openPanel", "1083/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sender hu_game_common2.lua; sent when IdolTowerNewMainView opens; the "
        "handler calls IdolTowerModel.UpdateIdolTowerOpenPanelData, which stores; the view opens only with "
        "the data of the open IdolTower schedule (20244-20254, 21677-21712)",
        sender="IdolTowerProxy.ReqIdolTowerOpenPanel", gate=("ScheduleType_IdolTower",),
        code=("IdolTowerModel.UpdateIdolTowerOpenPanelData", "IdolTowerModel.UpdateIdolTowerTrialBaseInfo",
              "IdolTowerModel.UpdateEnteredTrialData", "IdolTowerModel.UpdateCanChallengedLimit",
              "IdolTowerTrialData.UpdateIdolTowerTrialBaseInfo", "IdolTowerTrialData.UpdateIdolTowerFloorsData",
              "IdolTowerTrialData.UpdateCanOverwhelmFloorIDs"),
        digest="777676b985c00819"),
    Row("gem", "openPanel", "1084/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sender hu_game_common1.lua 208564-208604 through _send 209196-209238; sent when a hero's charms "
        "are shown (hu_game_common2.lua 107563-107580); the handler calls HeroGemModel.InitGems (207950-207987), which "
        "stores; gate at hu_game_common2.lua 107573",
        sender="HeroGemProxy.OpenPanel", gate=("Module_Gem",),
        code=("HeroGemProxy._send", "HeroGemModel.InitGems", "HeroGemModel._setHeroGemAmount"),
        digest="8e30afdfd5bf3a2b"),
    Row("localArena", "openPanel", "1032/1", EMPTY, {"openPanel": {}}, "unclear",
        "The reply has a weeklyReport, which the server hands over once and pays the weekly reward with (MEASURED, 1 "
        "reply; the reason `ArenaSession` stops on one). READ IN CODE: sender hu_game_module2.lua 64304-64356; gate at hu_game_module2.lua 65680",
        sender="ArenaProxy.ReqOpenArenaMainView", gate=("Module_LocalArena",), digest="8620d6c56dde2cd7", others=True),
    Row("mail", "openPanel", "1001/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the mail view opens or its list is refreshed (MailController._openMailView, "
        "_refreshMailList); the handler gives the reply to the caller, which stores the ids, mails and collections in "
        "MailModel. A mail's attachment is what it holds; read, recvOneReward and recvAllReward are requests of their own",
        sender="MailNet.Open", gate=("Module_Mail",),
        code=("MailNet._send", "MailController._openMailView", "MailController._refreshMailList", "MailModel.SetIds",
              "MailModel.SetMails", "MailModel.SetCollectIds", "MailModel.SetCollectMails",
              "MailData.SetMailCollected"),
        digest="c7f5448e68b81dd1", others=True, text=True),
    Row("maze", "openPanel", "1013/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the maze entrance opens (MazeEntranceManager.ProcessProxyTask); the handler stores the "
        "state of the run (MazeModel.UpdateMazeStartData) and fires EnterMazeEntranceReply. The rewards of rooms and "
        "challenges are what a room offers; of summary, which has firstPassRewards, the handler reads only "
        "battleFailedTimes: those rewards are taken from the reply to endMaze (MazeModel.UpdateEndMazeReply)",
        sender="MazeProxy.EnterMazeEntrance", gate=("Module_Maze",),
        code=("MazeEntranceManager.ProcessProxyTask", "MazeModel.UpdateEnterMazeEntranceReply",
              "MazeModel.UpdateOpenPanelData", "MazeModel.UpdateMazeRedDotData", "MazeModel.UpdateMazeStartData",
              "MazeModel.UpdateNewRoomData", "MazeModel.UpdateHeirloomAtStart", "MazeModel.UpdateSeriesHeirloomData",
              "MazeModel.UpdateSuitAtStart", "MazeModel.UpdateMazeItemsData", "MazeModel.GetTotalGsPlus",
              "MazeModel.InitRoomConfigData", "MazeModel.SetMazePoint", "MazeModel.SetMazeStdLvID",
              "MazeModel.SetMazeIsRefreshed", "MazeModel.SetDoorSelectCanShow", "MazeModel.SetDoorSelectState",
              "MazeModel.AfterMazeEnd"),
        digest="8f82228ac6e5c9c8", others=True),
    Row("guild", "openChallengePanel", "1014/27", EMPTY, {"openChallengePanel": {}}, "read-only",
        "READ IN CODE: sent when the guild challenge view opens (GuildUIController.OnShowGuildChallengeView); the handler "
        "stores the challenges. isRewardRecvd is a flag; recvChallengeReward takes the reward",
        sender="GuildProxy.ReqOpenChallengePanel", gate=("Module_Guild",),
        code=("GuildUIController.OnShowGuildChallengeView", "GuildModel.RefreshChallengeData", "GuildModel.SortGuildChallengeData",
              "GuildChallengeData.Update", "GuildChallengeData.CheckIsGuildFinish"),
        digest="c7cbddcee1f54f4f", others=True),
    Row("crisisIncident", "openPanel", "1015/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler (CrisisIncidentProxy.OpenPanel) does more than store: it can dispose the incident, "
        "creates the entities of the ranges on the map and changes the state machine "
        "(CrisisIncidentManager.TryCreateRangesEntities, CheckIncidentState), and a state runs code of its own, "
        "which may send. Sent when the map opens and after a reconnect, and only while the client knows an open incident "
        "(no module or schedule gate)",
        sender="CrisisIncidentProxy.OpenPanel", args=(None, True),
        code=("CrisisIncidentProxy._sendMsg", "CrisisIncidentModel.CheckAndGetIncidentData",
              "CrisisIncidentModel.TryCreateIncidentData", "CrisisIncidentManager.TryCreateRangesEntities",
              "CrisisIncidentManager.CheckIncidentState", "CrisisIncidentManager.ChangeIncidentState",
              "CrisisIncidentManager._handleEndIncident", "CrisisIncidentManager._checkAgent"),
        digest="492b992f0f678097"),
    Row("bossRace", "openPanel", "1040/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores (BossRaceModel.SetOpenPanelData) and the reply has no reward field, but both "
        "callers go on to BossRaceController.TryShowLastSettlePopup, which takes a waiting rank reward by a request of "
        "its own (RewardHubManager.TryGetReward). The reply can remove the flag BossRace_WeeklyEntry (MEASURED)",
        sender="BossRaceProxy.ReqOpenPanel", gate=("ScheduleType_BossRace",),
        code=("BossRaceController.EnterBossRace", "BossRaceController.RefreshOpenPanel",
              "BossRaceController.TryShowEnterPopups", "BossRaceController.TryShowLastSettlePopup",
              "BossRaceController.TryShowWeeklyExchangePopup", "BossRaceModel.SetOpenPanelData",
              "BossRaceModel.RebuildKilledBossIDMap", "BossRaceModel.RefreshEntranceRedDot"),
        digest="d295bc482f2126e6"),
    Row("mall", "openPanel", "1044/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the mall opens and when another view needs the goods (MallView._initTab, OnWeekFresh); "
        "the handler (MallNet.OnResponse) stores the goods in three models. changedAssets is what a good holds when it "
        "differs from the config; buy and multiBuy are requests of their own. MallModel.InitGoods also reports the "
        "recommended goods to the publisher's analytics (EventReporter.SendEvent), which is no game request",
        sender="MallNet.ReqGoods", gate=("Module_Mall",),
        code=("MallNet.OnResponse", "MallNet._lock", "MallNet._unlock", "MallGoodsModel.SetGoods",
              "MallModel.InitGoods", "MallModel.CheckGoodsUnlocked", "MallModel.IsNewbieGiftValid",
              "MallModel.IsAllChargeGiftSoldOut", "MallModel.SortGoods", "MallModel.ResetGoodRed",
              "MallGoodsData.Reset", "MallSelectModel.UpdateMallSelectGoods", "MallSelectModel.CreateGoodsState",
              "MallSelectModel.SetSelectedEntries", "MallSelectModel.CopySavedToDraft"),
        digest="027dcba75b49f5ef"),
    Row("magicTalentTower", "openPanel", "1056/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the tower's data is refreshed, for a player in a guild "
        "(MagicTalentTowerController.RefreshActivityData); the handler stores and fires DataUpdated, and asks again only "
        "for the same panel and for the names of its players (_loadMissingPlayerInfo). assistRewardCount counts what "
        "waits; recvAssistRewards takes it",
        sender="MagicTalentTowerProxy.ReqOpenPanel", gate=("Module_MagicTalentTower", "Module_Guild"),
        code=("MagicTalentTowerProxy._send", "MagicTalentTowerController.RefreshActivityData",
              "MagicTalentTowerController._requestActivityData", "MagicTalentTowerController._loadViewSummaries",
              "MagicTalentTowerController._loadMissingPlayerInfo", "MagicTalentTowerController._showMainView",
              "MagicTalentTowerModel.ApplyOpenPanel", "MagicTalentTowerModel._normalizePassedProgress",
              "MagicTalentTowerModel._resolveProgress", "MagicTalentTowerModel._buildAchievedInspirationTier",
              "MagicTalentTowerModel._buildMapData"),
        digest="069e687b5e29db17", others=True),
    Row("guildVs", "openBossPanel", "1065/1", EMPTY, {"openBossPanel": {}}, "unclear",
        "READ IN CODE: the handler stores (GuildVSModel.RefreshBossPanel) and fires BossDataUpdated, but the client sends "
        "exitBossPanel when it leaves (GuildVSController.OnExitGuildVS) and gets pushes of the boss's damage "
        "(GuildVSModel._onPushData): the server may keep the player as present from this request on (ASSUMED)",
        sender="GuildVSProxy.ReqOpenBossPanel", gate=("ScheduleType_GuildVS", "Module_Guild"),
        code=("GuildVSProxy._send", "GuildVSProxy._getResponse", "GuildVSProxy.ReqExitBossPanel",
              "GuildVSModel.RefreshBossPanel", "GuildVSModel._refreshSummaries",
              "GuildVSModel._updateUnlockedByRewardDamage", "GuildVSBossData.RefreshFromPanel",
              "GuildVSBossData.SetRewardUnlocked"),
        digest="3fe62cbbcb8b12f6", others=True),
    Row("academyWorld", "openGuildPanel", "1067/1", EMPTY, {"openGuildPanel": {}}, "unclear",
        "READ IN CODE: by the code it only reads: sent when a view needs the guild's data, for a player in a guild "
        "(AcademyWorldController._requestGuildPanelData); the handler (AcademyWorldProxy.ReqOpenGuildPanel, "
        "AcademyWorldModel.SetGuildPanelData) stores the panel and two coin amounts, rebuilds the time state and fires "
        "GuildPanelUpdated, and the reply has no reward field. Unclear because the pack cannot be checked against it: "
        "the sender asks AcademyWorldModel first, which the probe cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_AcademyWorld", "Module_Guild"), others=True),
    Row("chat", "queryEmojis", "1087/3", EMPTY, {"queryEmojis": {}}, "read-only",
        "READ IN CODE: sent when the chat starts and when its emoji tab opens (ChatInputEmoji.OnToggleChange); the "
        "handler stores the ids of the emojis the player has (ChatModel.UpdateMemeData)",
        sender="ChatNet.QueryChatEmoji", gate=("Module_ChannelChat",),
        code=("ChatNet._send", "ChatModel.UpdateMemeData"),
        digest="2401732cb56effc5"),
    Row("idle", "queryIdle", "1093/1", EMPTY, {"queryIdle": {}}, "read-only",
        "READ IN CODE: sent when the game is entered and when the idle view asks (IdleIncomeController.OnGameEnter, "
        "ReqQueryIdle); the handler (IdleNet.Dispatch) stores and fires QueryIdle. bagAssets is what has piled up so far; "
        "drawIdle and the quickIdle requests take it, and Dispatch's reward branches run only for their replies",
        sender="IdleNet.QueryIdle", gate=("Module_Idle",),
        code=("IdleNet.Dispatch", "IdleModel.InitQueryIdle", "IdleModel.InitLastRewardTs", "IdleModel.InitIdleAssets",
              "IdleModel.InitQuickIdleCd", "IdleModel.InitHisQuickIdleEntry"),
        digest="fc8fc274c67201d4"),
    Row("guildHuntRally", "openPanel", "1110/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores (GuildHuntRallyModel.ApplySnapshot), but its caller "
        "(GuildHuntRallyController.RefreshSnapshot) goes on to TryShowNextResult, which shows the waiting reports and takes their rewards by a request of its own "
        "(ClaimDisplayedReports); the client also sends exitPanel when it leaves, so the server may keep the player as "
        "present from this request on (ASSUMED)",
        sender="GuildHuntRallyProxy.ReqOpenPanel", gate=("Module_GuildHuntRally", "ScheduleType_GuildHuntRally"),
        code=("GuildHuntRallyProxy._request", "GuildHuntRallyProxy._send", "GuildHuntRallyProxy._getResponse",
              "GuildHuntRallyModel.ApplySnapshot", "GuildHuntRallyModel.SetPoint"),
        digest="c8a544c98184aa54", others=True),
    Row("stage", "openPanel", "1143/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the stage view opens (StageLoadManager._showMainView, "
        "IdleStageController.OnReqFriendOpenPanel); the handler stores how many players stand at each point and their "
        "pictures (StageModel.InitPointCnts)",
        sender="StageProxy.ReqStageOpenPanel", gate=("Module_Stage",),
        code=("IdleStageView.UpdateSocialView", "StageModel.InitPointCnts"),
        digest="1071492f4e962ce8", others=True),
    Row("tavern", "openPanel", "1146/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler gives the reply to the caller, which stores it, and for every wish set the reply "
        "lacks goes on to set the default wishes by a request of its own (TavernController._requestOpenPanel, "
        "TavernNet.ReqSetWish)",
        sender="TavernNet.ReqOpenPanel", gate=("Module_Tavern",),
        code=("TavernNet._send", "TavernNet.ReqSetWish", "TavernModel.InitPoolDrawCnts", "TavernModel.SetTavernUps",
              "TavernModel.InitPoolData", "TavernModel.SortPool", "TavernModel.InitWishes",
              "TavernModel.SetGachaRecord", "TavernModel.SetDefaultWishes", "TavernModel.UpdateGuarantees",
              "TavernModel.CalculateGuarantees", "TavernModel.SetGuarantees", "StargazerModel.InitWishes",
              "StargazerModel.SetWishHero"),
        digest="90fda392d664f744"),
    Row("holmesGacha", "openPanel", "1161/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity or its round preview opens (HolmesGachaController.OpenRoundPreview); the "
        "handler stores the round and its counts (HolmesGachaModel.SetPanel) and fires PanelUpdated. results is a "
        "record of past rounds; draw, which costs and gives, is a request of its own",
        sender="HolmesGachaProxy.OpenPanel", gate=("ScheduleType_HolmesGacha",),
        code=("HolmesGachaController.OpenRoundPreview", "HolmesGachaModel.SetPanel"),
        digest="acd70c31857dedf7"),
    Row("gridArena", "openPanel", "1162/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity opens or refreshes (GridArenaController._requestPanel); the handler stores "
        "the player's tour and three counters (GridArenaModel.ApplyPanel) and fires TourUpdated; without a tour the "
        "caller clears its own state (CancelChallenge sends nothing). dailyBonusCD is a counter, no reward",
        sender="GridArenaProxy.ReqOpenPanel", gate=("ScheduleType_GridArena",),
        code=("GridArenaProxy._send", "GridArenaController._requestPanel", "GridArenaController.BindActivitySchedule",
              "GridArenaController.OnScheduleUpdated", "GridArenaController.CloseMainPlayView",
              "GridArenaController.CancelChallenge", "GridArenaController._finishChallengeFlow",
              "GridArenaController._unlockDrawRematch", "GridArenaModel.ClearBattleResult",
              "GridArenaModel.BindSchedule", "GridArenaModel.IsCurrentRound", "GridArenaModel.ApplyPanel",
              "GridArenaModel.ApplyTour"),
        digest="a0c9a3048b513515", others=True),
    Row("bvb", "queryRoomRank", "1000/5", EMPTY, {"queryRoomRank": {}}, "unclear",
        "READ IN CODE: by the code it only reads (BVBProxy.ReqQueryRoomRank, BVBModel.ApplyRankBoard), but "
        "the client sends it only while the player is in a room (BVBModel.IsRoomActive) and no gate says so; "
        "the sender returns without sending outside one, so the row has no digest",
        gate=("ScheduleType_BVB",)),
    Row("homesteadDarkInvasion", "openShield", "1005/4", EMPTY, {"openShield": {}}, "changes",
        "READ IN CODE: opens the shield and pays for it: the handler takes the reply's cost from the player "
        "(PlayerModel.ConsumeCost) and stores the start of the shield",
        sender="HomesteadDarkInvasionNet.OpenShield", gate=("Module_Homestead",),
        code=("HomesteadDarkInvasionData.SetShieldStartTs", "HomesteadDarkInvasionNet._send"),
        digest="a9dfaac66e339e5d"),
    Row("homesteadDarkInvasion", "queryAllHelpedRecords", "1005/9", EMPTY, {"queryAllHelpedRecords": {}}, "read-only",
        "READ IN CODE: sent when the help view opens (HomesteadDarkInvasionController.OpenHelpView); the "
        "handler stores who helped and when (SetAllHelpMeHistoryData). Asking for help is requestHelp, a "
        "request of its own; the homestead's gate is read in HomesteadEnterTutorialTask.Check",
        sender="HomesteadDarkInvasionNet.RequestAllMyHelpHistory", gate=("Module_Homestead",),
        code=("HomesteadDarkInvasionModel.SetAllHelpMeHistoryData", "HomesteadDarkInvasionNet._send"),
        digest="9c835ca8fafd35c0", others=True),
    Row("homesteadDarkInvasion", "queryCurHelpedRecords", "1005/10", EMPTY, {"queryCurHelpedRecords": {}}, "unclear",
        "READ IN CODE: the handler stores (SetCurHelpMeHistoryData), but the client sends it only while the "
        "player's own call for help runs (HomesteadDarkInvasionController.OpenMyHelpView asks IsSelfInHelp "
        "first), and no gate says so",
        sender="HomesteadDarkInvasionNet.RequestMyHelpHistory", gate=("Module_Homestead",),
        code=("HomesteadDarkInvasionModel.SetCurHelpMeHistoryData", "HomesteadDarkInvasionNet._send"),
        digest="17f33341ac33c2e0", others=True),
    Row("wzArena", "openPanel", "1010/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler (WzArenaModel.InitData) goes on to CheckSelfRefreshRank, which asks for "
        "new opponents by a request of its own (WzArenaProxy.ReqRefreshOppo) when the rank has changed; the "
        "reply also has a daily reward",
        sender="WzArenaProxy.ReqOpenArenaMainView", gate=("ScheduleType_WzArena",),
        code=("WzArenaModel.InitData", "WzArenaModel.UpdateTicketNum", "WzArenaModel.SetSettlementMode",
              "WzArenaModel.GetScheduleID", "WzArenaModel.UpdateSettlementSetting", "WzArenaProxy.ReqRefreshOppo",
              "WzArenaModel.InitOppoData"),
        digest="0a8c9319db73bc8f", others=True),
    Row("wzArena", "queryHis", "1010/7", EMPTY, {"queryHis": {}}, "read-only",
        "READ IN CODE: sent from the arena's view for its battle history; the handler stores the list "
        "(WzArenaModel.SetHistoryInfo) and fires OpenWzArenaHistoryView; gate in WzArenaManager.IsIllegal",
        sender="WzArenaProxy.ReqHisList", gate=("ScheduleType_WzArena",),
        code=("WzArenaModel.SetHistoryInfo",),
        digest="f10ba4cf5bf2608c", others=True),
    Row("wzArena", "queryOppos", "1010/8", EMPTY, {"queryOppos": {}}, "unclear",
        "READ IN CODE: the client sends it only in a challenge that has begun "
        "(WzArenaProxy.ReqWzArenaChallenge, after a refusal), and WzArenaModel.InitOppoData marks the player "
        "as challenging: whether the server draws opponents for a player without a challenge the code does "
        "not say",
        sender="WzArenaProxy.ReqGetOppoData", gate=("ScheduleType_WzArena",),
        code=("WzArenaModel.InitOppoData", "WzArenaModel.UpdateTicketNum", "WzArenaModel.GetScheduleID"),
        digest="b7e4636b075c3e98", others=True),
    Row("guild", "openApplyList", "1014/11", EMPTY, {"openApplyList": {}}, "unclear",
        "READ IN CODE: the handler stores the applicants (GuildModel.UpdateOpenApplyList), but it is the list "
        "for those who manage the guild (GuildInformationView.HandleApply, "
        "GuildController.OpenApplyListReplyFromGuildManageCell), and no gate says who does",
        sender="GuildProxy.ReqOpenApplyList", gate=("Module_Guild",),
        code=("GuildModel.UpdateOpenApplyList",),
        digest="55e9ff0b27afa652", others=True),
    Row("guild", "openMergePanel", "1014/35", EMPTY, {"openMergePanel": {}}, "unclear",
        "READ IN CODE: the handler stores (GuildMergerModel.SetMergePanelData), but the client sends it only "
        "for the president (GuildMergerController._canOperateMerge), and no gate says so",
        sender="GuildMergerProxy.ReqOpenMergePanel", gate=("Module_Guild",),
        code=("GuildMergerModel.SetMergePanelData", "GuildMergerProxy._send",
              "GuildMergerModel.ClearRosterMemberCache"),
        digest="5556f75ee4c51a9d", others=True),
    Row("vacuityBoss", "openPanel", "1020/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler takes over the room the player is in (VacuityMatchEditor.OnOpenPanel, "
        "SetMatchRoomeId); no module or schedule gate was found in the client's code, so the login does not "
        "say when it is open",
        sender="VacuityProxy.ReqOpenPanel",
        digest="b8d08bbf79d0ff67", others=True),
    Row("guildCoopBoss", "openPanel", "1022/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent while the activity runs, for a player in a guild "
        "(GuildCoopBossController.RequestPanel); the handler stores the vote, the damage and the battle ids. "
        "settleRewards is what the settlement shows: the rewards are taken from the reward hub by a request "
        "of its own (GuildCoopBossSettleHandler._recvSettleRewards), which red dot flags start, not this "
        "reply",
        sender="GuildCoopBossProxy.ReqOpenPanel", gate=("ScheduleType_GuildCoopBoss", "Module_Guild"),
        code=("GuildCoopBossProxy._request", "GuildCoopBossModel.ApplyPanel", "GuildCoopBossProxy._send",
              "GuildCoopBossStartWindow.SetData", "GuildCoopBossStartWindow._refreshCountdown"),
        digest="fd1b0cf2ba9cb7f1", others=True),
    Row("mine", "queryWaitDef", "1029/3", EMPTY, {"queryWaitDef": {}}, "read-only",
        "READ IN CODE: sent when the choice of a site opens and at the day change "
        "(MineController._openSelectView, _onCrossDay); the handler stores the sites "
        "(MineModel.SetCanDefendSites) and fires OnQueryWaitDefendSites. New sites are drawn by "
        "refreshWaitDef, a defence starts with startDef; gate in MineController._onEnterGame",
        sender="MineNet.QueryWaitDefendSites", gate=("ScheduleType_Mine",),
        code=("MineModel.SetCanDefendSites", "MineNet._send"),
        digest="68451853c9eb1bf3", others=True),
    Row("localArena", "queryHis", "1032/7", EMPTY, {"queryHis": {}}, "read-only",
        "READ IN CODE: sent from the arena's view for its battle history; the handler stores the list "
        "(ArenaModel.SetHistoryInfo) and fires arena_history_view_show; gate in "
        "ArenaController.OnModuleUnlock",
        sender="ArenaProxy.ReqHisList", gate=("Module_LocalArena",),
        code=("ArenaModel.SetHistoryInfo",),
        digest="8ef466a3f2199ee1", others=True),
    Row("localArena", "queryOppo", "1032/8", EMPTY, {"queryOppo": {}}, "unclear",
        "READ IN CODE: the handler stores and marks the player as challenging (ArenaModel.InitOppoData); the "
        "client sends it only when the panel says a challenge is open (isChallenging), which no gate says; "
        "tools.arena sends it under that condition",
        sender="ArenaProxy.ReqGetOppoData", gate=("Module_LocalArena",),
        code=("ArenaModel.InitOppoData", "ArenaModel.UpdateTicketNum"),
        digest="afdd804894682a1b", others=True),
    Row("localArena", "queryHundredthScore", "1032/10", EMPTY, {"queryHundredthScore": {}}, "unclear",
        "READ IN CODE: the handler only shows the score in a dialog, but the client sends it only to a player "
        "who has not qualified in the match stage (ArenaMainView.HandlePreTipsBtnClick), and no gate says so",
        sender="ArenaProxy.ReqQueryHundredthScore", gate=("Module_LocalArena",),
        digest="1bbd63001846aa4e"),
    Row("collab", "openPanel", "1034/6", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity's view opens (ActivityCollabNode.OnOpenMainView, "
        "ed.scheduleType2OpenPanel); the handler stores the state of the event "
        "(CollabModel.UpdateOpenPanelData, CollabSoulLinkModel.UpdateSoulLink) and the reply has no reward "
        "field",
        sender="CollabProxy.ReqOpenPanel", gate=("ScheduleType_Collab",),
        code=("CollabModel.UpdateOpenPanelData", "CollabModel._initMaps", "CollabModel._initBuffs",
              "CollabModel._initBuffSlots", "CollabSoulLinkModel.UpdateSoulLink", "CollabModel._initAttr",
              "CollabSoulLinkModel.InitSoulLink", "CollabModel._initAttrBuff", "CollabSoulLinkModel._reset",
              "CollabSoulLinkModel._rebuildTrainTaskPreviewCache",
              "CollabSoulLinkModel._rebuildPartnerTrainTaskPreviewCache",
              "CollabSoulLinkModel._buildTrainSlotPreview"),
        digest="10bfb504507324ab"),
    Row("collab", "queryIdle", "1034/7", EMPTY, {"queryIdle": {}}, "read-only",
        "READ IN CODE: sent when the idle reward's button is pressed (CollabMainView.OnIdleClick); the "
        "handler gives the list to the view (OpenIdleView). assets is what has piled up; recvIdleReward takes "
        "it",
        sender="CollabProxy.ReqQueryIdle", gate=("ScheduleType_Collab",),
        digest="b0d285cabeb6b417"),
    Row("hunt", "openPanel", "1035/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler of HuntNet.ReqOpenPanel stores nothing; its callers go on to take or give "
        "up a waiting reward by requests of their own (HuntController.OpenRewardConfirmTips), and send it "
        "only with OpenNormalHunt, which this pack sets to false (HuntController)",
        sender="HuntNet.ReqOpenPanel", gate=("Module_Deprecated_Hunt",),
        code=("HuntNet._send",),
        digest="09031632697c5c77", others=True),
    Row("seasonBook", "openSeasonPanel", "1036/6", EMPTY, {"openSeasonPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the past seasons (SeasonBookModel.UpdateOpenPanelData), but its "
        "caller goes on to take off the mark of a season's end by a request of its own "
        "(SeasonBookSettlement.OnSelect, RedDotNet.RemoveFlag); no module or schedule gate was found in the "
        "client's code, so the login does not say when it is open",
        sender="SeasonBookNet.OpenSeasonBookPanel",
        code=("SeasonBookModel.UpdateOpenPanelData", "SeasonBookNet._send"),
        digest="ba6931f6ed3d5bac"),
    Row("oceanTrade", "openPanel", "1042/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity's view opens (OceanTradeController.ShowMainView); the handler "
        "stores the state of the trade (OceanTradeModel.UpdateOpenPanelData) and the reply has no reward "
        "field. ChangeDriver, which it fires, only redraws (OceanTradeDriverEditor.OnDriverChanged)",
        sender="OceanTradeProxy.OpenPanel", gate=("ScheduleType_OceanTrade",),
        code=("OceanTradeProxy._lock", "OceanTradeProxy._unlock", "OceanTradeProxy.ErrorCodeHandle",
              "OceanTradeModel.UpdateOpenPanelData", "OceanTradeModel.BindTaskRedDot",
              "OceanTradeModel.InitForwardCityRoute", "OceanTradeModel.SetCity", "OceanTradeModel.SetCoin",
              "OceanTradeModel.SetEnergy", "OceanTradeModel.SetPackageDatas", "OceanTradeModel.UpdateDriver",
              "OceanTradeModel.GetTradeRouteData", "OceanTradeModel.GetCurOceanTradeID"),
        digest="5b1ad6c5770ac0b5"),
    Row("oceanTrade", "openRoundHisPanel", "1042/15", EMPTY, {"openRoundHisPanel": {}}, "read-only",
        "READ IN CODE: sent when the team's record is built (OceanTradeMerchantRecord.Ctor, "
        "OceanTradeTeamDetail.Ctor); the handler stores the income and cost of each round "
        "(OceanTradeModel.UpdateTradeHistory) and fires OnRoundHistoryUpdated",
        sender="OceanTradeProxy.OpenRoundHisPanel", gate=("ScheduleType_OceanTrade",),
        code=("OceanTradeProxy._lock", "OceanTradeProxy._unlock", "OceanTradeModel.UpdateTradeHistory"),
        digest="1b28dd27056ae29d"),
    Row("oceanTrade", "queryAllRequests", "1042/16", EMPTY, {"queryAllRequests": {}}, "read-only",
        "READ IN CODE: sent when the list of requests opens (OceanTradeController.ShowAllHelpView); the "
        "handler gives the list to the view. cost is what a request asks for; finishRequest pays it",
        sender="OceanTradeProxy.ReqAllRequest", gate=("ScheduleType_OceanTrade",),
        code=("OceanTradeController.ShowAllHelpView", "OceanTradeProxy._lock", "OceanTradeProxy._unlock",
              "OceanTradeProxy.ErrorCodeHandle", "OceanTradeController._loadStep"),
        digest="1252c9fde8cbe85a"),
    Row("oceanTrade", "queryPriceDiscovery", "1042/18", EMPTY, {"queryPriceDiscovery": {}}, "changes",
        "READ IN CODE: hands over the reward for the likes received: the handler adds likedReward to the "
        "player (OceanTradeModel.UpdatePriceDiscovery, PlayerModel.AddReward), and no other request takes it",
        sender="OceanTradeProxy.ReqPriceDiscovery", gate=("ScheduleType_OceanTrade",),
        code=("OceanTradeProxy.ErrorCodeHandle", "OceanTradeModel.UpdatePriceDiscovery"),
        digest="f4bef3220980d3fe", others=True),
    Row("friend", "openManagePanel", "1043/2", EMPTY, {"openManagePanel": {}}, "unclear",
        "READ IN CODE: the handler stores the applicants and the player recommended "
        "(FriendModel.InitOpenManageData), but the client sends no request of its own that takes off the "
        "server's mark Friend_Apply: it only reads the mark (FriendModel.InitRedDot) and answers its coming "
        "and going (FriendController.UpdateRedDot, RemoveRedDot). So this request, sent when the page of "
        "applications opens, may be what clears it (ASSUMED); gate in ed.MainView.UpdateBlock",
        sender="FriendProxy.ReqEnterFriendManage", gate=("Module_Friend",),
        code=("FriendModel.InitOpenManageData", "FriendModel.UpdateRecommendData", "FriendData.SetIsApplied",
              "FriendModel.UpdateRecommendIsApplied"),
        digest="8f6d4c819637bf0a", others=True),
    Row("friend", "openBlacklistPanel", "1043/10", EMPTY, {"openBlacklistPanel": {}}, "read-only",
        "READ IN CODE: sent when the blacklist's tab opens (FriendBlacklistComponent.UpdateContent); the "
        "handler stores the list (FriendModel.InitOpenBlacklistData) and fires OpenBlacklistPanel; gate in "
        "ed.MainView.UpdateBlock",
        sender="FriendProxy.ReqOpenBlackList", gate=("Module_Friend",),
        code=("FriendModel.InitOpenBlacklistData",),
        digest="8d17ef2e1ea5d110", others=True),
    Row("guildBoss", "openPanel", "1045/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores (GuildBossModel.RefreshEntryData), but the module has an exitPanel "
        "and pushes the boss's state (GuildBossModel.RefreshPushData): the server may keep the player as "
        "present from this request on (ASSUMED)",
        sender="GuildBossProxy.ReqOpenGuildBoss", gate=("ScheduleType_GuildBoss", "Module_Guild"),
        code=("GuildBossModel.RefreshEntryData", "GuildBossModel._refreshEntryBossData",
              "GuildBossModel._refreshPointData", "GuildBossModel._calculateCurrentState",
              "GuildBossModel._updateBossData", "GuildBossModel._calculateCurrentUnlockedBossID"),
        digest="2a479a8f59091573", others=True),
    Row("guildBoss", "openQuestPanel", "1045/5", EMPTY, {"openQuestPanel": {}}, "read-only",
        "READ IN CODE: sent when the daily tasks open (GuildBossController.OpenDailyTask, "
        "GuildBossTaskView.OnEnable); the handler stores who has finished which task "
        "(GuildBossModel.RefreshQuestData); gate in GuildBossModel.GetCurrentSpanID",
        sender="GuildBossProxy.ReqOpenQuestPanel", gate=("ScheduleType_GuildBoss", "Module_Guild"),
        code=("GuildBossModel.RefreshQuestData",),
        digest="0dbf2b12a4007797", others=True),
    Row("guildBoss", "openReportPanel", "1045/6", EMPTY, {"openReportPanel": {}}, "read-only",
        "READ IN CODE: sent when the summary opens from its button (GuildBossController.OpenIntegralSummary); "
        "the handler stores yesterday's points and asks for the names of the players "
        "(GuildBossModel.RefreshReportData, QueryMemberInfo)",
        sender="GuildBossProxy.ReqOpenReportPanel", gate=("ScheduleType_GuildBoss", "Module_Guild"),
        code=("GuildBossModel.RefreshReportData", "GuildBossModel.QueryMemberInfo",
              "GuildBossModel.RefreshYesterdayReports", "GuildBossModel.CalculateTotalPoint",
              "GuildBossModel.CalculateSinglePoint"),
        digest="b16c97711aa60132", others=True),
    Row("guildBoss", "openRewardPanel", "1045/7", EMPTY, {"openRewardPanel": {}}, "read-only",
        "READ IN CODE: sent when the reward details open (GuildBossController.OpenRewardDetail); the handler "
        "stores which rewards were taken and the rank (GuildBossModel.RefreshOpenRewardData). recvReward and "
        "recvDailyReward take them",
        sender="GuildBossProxy.ReqOpenRewardPanel", gate=("ScheduleType_GuildBoss", "Module_Guild"),
        code=("GuildBossModel.RefreshOpenRewardData",),
        digest="46e5fb2dde866acb"),
    Row("bingo", "openPanel", "1046/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity opens and at the day change "
        "(MidAutumnBingoController._reqOpenPanel, _onCrossDay), by a second activity also at the login "
        "(CollabMatchFlipProxy.RequestLoginOpenPanel); the handler stores the grid and the numbers "
        "(MidAutumnBingoModel.SetData) and fires OnOpenPanel. recvRewards and matchFlipRecvReward take the "
        "rewards; gate in MidAutumnBingoModel.GetActiveScheduleID",
        sender="MidAutumnBingoNet.ReqOpenPanel", gate=("ScheduleType_Bingo",),
        code=("MidAutumnBingoModel.SetData", "MidAutumnBingoModel._updateGuessNumber",
              "MidAutumnBingoModel.SplitNumber"),
        digest="6552db0682312795", others=True),
    Row("guildOrder", "openPanel", "1048/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: by the code it only reads: sent when the view opens, and every 7 seconds while it is "
        "open (GuildOrderController.OpenMainView, StartTimeCounter); the handler stores the counts and the "
        "top members (GuildOrderModel.UpdateOpenPanelData). recvReward takes the rewards; gate in "
        "GuildOrderUtils.GetScheduleID. The sender reads the module's name from a field its constructor sets, "
        "which the probe cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_GuildOrder", "Module_Guild"),
        others=True),
    Row("deck", "openPanel", "1050/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened (ed.ActivityOpenPanel, activity ed.DeckActivityID, "
        "whose schedule is of the type Deck); the handler stores the cards and the ids of the rewards taken "
        "(DeckModel.InitData). recvCollectionReward and recvQualityReward take them",
        sender="DeckNet.OpenPanel", gate=("ScheduleType_Deck",),
        code=("DeckModel.InitData", "DeckModel.Clear", "DeckModel.AddCard", "DeckModel.UpdateRedDot",
              "DeckCardData.AddAmount", "DeckModel.GetDeckConfig", "DeckCardData.SetAmount",
              "DeckModel.GetTargetGroupId"),
        digest="ca2ae5d4c4cd987a"),
    Row("deck", "queryHis", "1050/7", EMPTY, {"queryHis": {}}, "read-only",
        "READ IN CODE: sent when the battle record opens (DeckController._onBattleRecord); the handler stores "
        "the list (DeckModel.SetHistoryData); gate as for deck.openPanel",
        sender="DeckNet.ReqHistory", gate=("ScheduleType_Deck",),
        code=("DeckModel.SetHistoryData",),
        digest="cee94031d75aea72", others=True),
    Row("voidRent", "openLendPanel", "1052/5", EMPTY, {"openLendPanel": {}}, "unclear",
        "READ IN CODE: the handler gives the list to the caller, whose view takes off the marks of new "
        "applications by a request of its own (HeroRentLendView.SetData, RedDotNet.RemoveFlag), in both "
        "callers (HeroRentController._openRentOutView, _refreshLendInfoView); no module or schedule gate was "
        "found in the client's code, so the login does not say when it is open",
        sender="HeroRentProxy.OpenLendPanel",
        code=("HeroRentProxy._send",),
        digest="d95dd481e69a3e2b", others=True),
    Row("schedule", "openPanel", "1053/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: no function of the client's Lua names or sends it, so what it does cannot be read; the "
        "login has the schedules"),
    Row("dualCapture", "queryLikeInfo", "1060/5", EMPTY, {"queryLikeInfo": {}}, "unclear",
        "READ IN CODE: the handler only shows how many players liked the picture "
        "(PlayerInfoMainView.UpdateLikePart, CommonPlayerCardView.InitLikeBtn); no module or schedule gate "
        "was found in the client's code, so the login does not say when it is open",
        sender="DualCaptureNet.QueryLikeInfo",
        code=("DualCaptureNet._send",),
        digest="0084cbe4c08d052b"),
    Row("guildVs", "openQuestPanel", "1065/4", EMPTY, {"openQuestPanel": {}}, "read-only",
        "READ IN CODE: sent when the task tab opens (GuildVSTaskView.OnSelect); the handler stores the shared "
        "tasks (GuildVSModel.RefreshQuestPanel) and fires QuestDataUpdated, on which the view redraws. The "
        "milestone's rewards on the same tab are requests of another module; gate in "
        "GuildVSModel.InitSchedule",
        sender="GuildVSProxy.ReqOpenQuestPanel", gate=("ScheduleType_GuildVS", "Module_Guild"),
        code=("GuildVSModel.RefreshQuestPanel", "GuildVSProxy._send"),
        digest="7a4534ee7a88e7d0"),
    Row("guildVs", "openReportPanel", "1065/5", EMPTY, {"openReportPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the last day's report (GuildVSModel.RefreshReportPanel), but the "
        "summary also opens by itself on the server's flag popupPioneerResult "
        "(GuildVSModel.RefreshPortalData): the client clears only its own copy and then sends this "
        "(GuildVSController._tryShowLoginPopups, _onOpenSummary), so this request may be what clears the "
        "server's (ASSUMED)",
        sender="GuildVSProxy.ReqOpenReportPanel", gate=("ScheduleType_GuildVS", "Module_Guild"),
        code=("GuildVSModel.RefreshReportPanel", "GuildVSProxy._send", "GuildVSModel._refreshSummaries"),
        digest="b1491a69abf7d4a9", others=True),
    Row("guildVs", "openPioneerPanel", "1065/7", EMPTY, {"openPioneerPanel": {}}, "read-only",
        "READ IN CODE: sent when the view, the officers' teams or the battle tab opens "
        "(GuildVSController._onTryOpenMainView, OpenOfficerTeamList, GuildVSBattleView._refreshData); the "
        "handler stores both sides, asks for the names of the players (GuildVSModel.RefreshPioneerPanel) and "
        "fires PioneerDataUpdated. setPioneer and setTeams change them",
        sender="GuildVSProxy.ReqOpenPioneerPanel", gate=("ScheduleType_GuildVS", "Module_Guild"),
        code=("GuildVSModel.RefreshPioneerPanel", "GuildVSProxy._send", "GuildVSModel._refreshSummaries",
              "GuildVSModel._prefetchPioneerUserSummaries"),
        digest="ee5c8fb050119fc7", others=True),
    Row("guildVs", "openFinalReport", "1065/9", EMPTY, {"openFinalReport": {}}, "unclear",
        "READ IN CODE: the handler stores (GuildVSModel.RefreshFinalReport), but hasReport may mean a report "
        "handed over once (ASSUMED), and a caller goes on to the popup that takes the week's reward "
        "(GuildVSController._showWeekSettlement, GuildVSWeekRewardPopup)",
        sender="GuildVSProxy.ReqOpenFinalReport", gate=("ScheduleType_GuildVS", "Module_Guild"),
        code=("GuildVSModel.RefreshFinalReport", "GuildVSProxy._send", "GuildVSReportData.SetFinalReport",
              "GuildVSReportData.SetWeekSettlement"),
        digest="ed065b3b1e3cfb5e", others=True),
    Row("guildVs", "openDailyContribPanel", "1065/11", EMPTY, {"openDailyContribPanel": {}}, "read-only",
        "READ IN CODE: sent when the contribution tab opens (GuildVSAchievementView.OnSelect); the handler "
        "gives the reply to the view, which draws it",
        sender="GuildVSProxy.ReqOpenDailyContribPanel", gate=("ScheduleType_GuildVS", "Module_Guild"),
        code=("GuildVSProxy._send",),
        digest="598eb9640eb02878", others=True),
    Row("academyWorld", "openWorldPanel", "1067/5", EMPTY, {"openWorldPanel": {}}, "unclear",
        "READ IN CODE: by the code it only reads (AcademyWorldController.RequestWorldPanelData, "
        "AcademyWorldModel.SetWorldPanelData). Unclear because the pack cannot be checked against it: the "
        "sender asks AcademyWorldModel first, which the probe cannot build without a UI, so the row has no "
        "digest",
        gate=("ScheduleType_AcademyWorld", "Module_Guild"),
        others=True),
    Row("idleArena", "openPanel", "1069/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores (IdleArenaModel.ApplyPanelSnapshot) and fires PanelSnapshotUpdated, "
        "on which the client goes on to ask for the welcome and the daily report by requests of their own "
        "(IdleArenaController._onPanelSnapshotUpdated, TryRequestWelcome), and the welcome's reward is taken "
        "after it (_onWelcomeShown)",
        sender="IdleArenaProxy.ReqOpenPanel", gate=("ScheduleType_IdleArena",),
        code=("IdleArenaModel.ApplyPanelSnapshot", "IdleArenaProxy._send", "IdleArenaModel.ResetSpanCache",
              "IdleArenaProxy._handleError", "IdleArenaModel.ClearPanelSnapshot"),
        digest="c54c00cfae900656", others=True),
    Row("zoneGroup", "queryFriendsMaxZone", "1070/4", EMPTY, {"queryFriendsMaxZone": {}}, "unclear",
        "READ IN CODE: the handler only gives the friends' zones to the map "
        "(MapFuzzySelectModel.GetUnlockCountByZone), but the client sends it only to a player who has friends "
        "or a guild (GetUnlockZoneMemberCount asks HasAcquaintance); no module or schedule gate was found in "
        "the client's code, so the login does not say when it is open",
        sender="PlayerProxy.GetUnlockZoneMemberInfo",
        digest="ebd57d7fe62b9480", others=True),
    Row("gallery", "queryHero", "1076/1", EMPTY, {"queryHero": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openHeroGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedHeroes) and fires a view event; "
        "gate in HeroPackageView._initView",
        sender="GalleryNet.QueryHero", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="561c1599072646b8"),
    Row("gallery", "queryMonster", "1076/2", EMPTY, {"queryMonster": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openMonsterGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedMonsters) and fires a view event; "
        "gate in HeroPackageView._initView",
        sender="GalleryNet.QueryMonster", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="2f90d0a60eba2d0d"),
    Row("gallery", "queryMechanic", "1076/3", EMPTY, {"queryMechanic": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openMechanicGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedMechanics) and fires a view "
        "event; gate in HeroPackageView._initView",
        sender="GalleryNet.QueryMechanic", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="cd247f4994c869a9"),
    Row("gallery", "queryArchives", "1076/5", EMPTY, {"queryArchives": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openStoryGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedStories) and fires a view event. "
        "addArchivesID, which adds one, is a request of its own; gate in HeroPackageView._initView",
        sender="GalleryNet.QueryStory", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="44341c7de7cfd485"),
    Row("gallery", "queryItem", "1076/6", EMPTY, {"queryItem": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openStoryGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedItems) and fires a view event; "
        "gate in HeroPackageView._initView",
        sender="GalleryNet.QueryItem", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="ca12f3c57aaa7c85"),
    Row("gallery", "queryDecoration", "1076/7", EMPTY, {"queryDecoration": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openDecorationGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedDecorations) and fires a view "
        "event. recvDecorationSuitReward and recvAllDecorationCntReward take the rewards; gate in "
        "HeroPackageView._initView",
        sender="GalleryNet.QueryDecoration", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="9059ce327aecda09"),
    Row("gallery", "queryClue", "1076/9", EMPTY, {"queryClue": {}}, "read-only",
        "READ IN CODE: sent when a gallery page opens (GalleryController._openReasoningGallery); the handler "
        "(GalleryNet.Dispatch) stores the ids found (GalleryModel.SetFoundedClues) and fires a view event; "
        "gate in HeroPackageView._initView",
        sender="GalleryNet.QueryReasoning", gate=("Module_Gallery",),
        code=("GalleryNet.Dispatch", "GalleryModel.SetFoundedHeroes", "GalleryModel.SetFoundedMonsters",
              "GalleryModel.SetFoundedMechanics", "GalleryModel.SetFoundedStories", "GalleryModel.SetFoundedItems",
              "GalleryModel.SetFoundedDecorations", "GalleryModel.SetFoundedDecorationGroups",
              "GalleryModel.SetFoundedDecortaionRecRewardCnt", "GalleryModel.SetFoundedClues"),
        digest="5227bc5a9e9b1bd4"),
    Row("spellMatrix", "openMarket", "1077/1", EMPTY, {"openMarket": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened (SpellMatrixController.RequestOpenMarket, "
        "ed.scheduleType2OpenPanel); the handler stores the market (SpellMatrixModel.SetMarketData) and fires "
        "MarketDataUpdated. leftAssetFloats is what has piled up; recvIdleReward takes it; gate in "
        "SpellMatrixModel._resolveSpellMatrixId",
        sender="SpellMatrixNet.OpenMarket", gate=("ScheduleType_SpellMatrix",),
        code=("SpellMatrixModel.SetMarketData", "SpellMatrixNet._send", "SpellMatrixModel._updateShowCoinHistories"),
        digest="0eedb0aa533f46e8"),
    Row("spellMatrix", "queryFavoriteHSFormula", "1077/5", EMPTY, {"queryFavoriteHSFormula": {}}, "read-only",
        "READ IN CODE: sent when the crop view opens (SpellMatrixController.OpenCropMainView, "
        "RequestQueryFavoriteFormula); the handler gives the ids to the caller, which stores them "
        "(SpellMatrixModel.SetFavoritedItems)",
        sender="SpellMatrixNet.QueryFavoriteFormula", gate=("ScheduleType_SpellMatrix",),
        code=("SpellMatrixNet._send", "SpellMatrixModel.SetFavoritedItems"),
        digest="dd9826c2a4aa3b30"),
    Row("spellMatrix", "query", "1077/10", EMPTY, {"query": {}}, "read-only",
        "READ IN CODE: sent when the crop view opens (SpellMatrixController.OpenCropMainView, "
        "RequestQueryBook); the handler stores the books (SpellMatrixModel.SetBookData, "
        "SetCollectedCronItems) and fires BookDataUpdated",
        sender="SpellMatrixNet.QueryBook", gate=("ScheduleType_SpellMatrix",),
        code=("SpellMatrixModel.SetCollectedCronItems", "SpellMatrixModel.SetBookData", "SpellMatrixNet._send"),
        digest="b63d912858593b6e"),
    Row("fightPit", "queryRecords", "1078/4", EMPTY, {"queryRecords": {}}, "read-only",
        "READ IN CODE: sent when the battle history opens (ActivityFightPitNode.OnBattleHistoryClick); the "
        "handler stores the list and asks for the names of the players (FightPitModel.SetHistoryInfo). "
        "allRewards is what a past battle gave: the handler adds nothing to the player; gate in "
        "FightPitModel.GetScheduleData",
        sender="FightPitProxy.ReqHisList", gate=("ScheduleType_FightPit",),
        code=("FightPitModel.SetHistoryInfo", "FightPitModel.AfterSetHistoryInfo"),
        digest="22952dc0ed413285", others=True),
    Row("championship", "openPanel", "1081/1", EMPTY, {"openPanel": {}}, "changes",
        "READ IN CODE: hands over a reward when one waits: the caller adds the reply's reward to the player "
        "(ChampionshipModel.UpdateOpenPanelData, PlayerModel.AddReward)",
        sender="ChampionshipNet.ReqOpenPanel", gate=("Module_Championship",),
        code=("ChampionshipFacade.ReqOpenPanel", "ChampionshipModel.UpdateOpenPanelData",
              "ChampionshipModel.ClearData", "ChampionshipStageData.UpdateFromPanelData",
              "ChampionshipStageRecordData.UpdateFromProto", "ChampionshipModel._initData",
              "ChampionshipStageData._parseQualificationR1", "ChampionshipStageData._parseQualificationR2",
              "ChampionshipStageData._mergeKnockout", "ChampionshipGroupData.UpdateFromQualGroup",
              "ChampionshipGroupData.UpdateFromMatch"),
        digest="005000be006cb52d", others=True),
    Row("workshop", "openPanel", "1085/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened (ed.scheduleClientType2OpenPanel) and after a restart "
        "(ActivityWorkshopNode._restartGame); the handler stores the running game "
        "(ActivityWorkshopModel.InitData) and fires GameUpdated. startRound, openReward, chooseReward and "
        "restart change the game",
        sender="ActivityWorkshopNet.OpenPanel", gate=("ScheduleType_Workshop",),
        code=("ActivityWorkshopModel.InitData",),
        digest="a475da795f4874c8"),
    Row("workshop", "openReward", "1085/3", EMPTY, {"openReward": {}}, "changes",
        "READ IN CODE: ends a round: sent by the button that draws the round's reward "
        "(ActivityWorkshopNode.OnOpenRewardClick); the reply is the settled game or the rewards to choose "
        "from",
        sender="ActivityWorkshopNet.OpenReward", gate=("ScheduleType_Workshop",),
        code=("ActivityWorkshopModel.InitData", "ActivityWorkshopNet._extractSettleQuestRewards",
              "ActivityWorkshopModel.SetSettle", "ActivityWorkshopModel.FireChooseReady"),
        digest="f23d2068430e096e"),
    Row("duel", "openPanel", "1089/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the running tour (DuelModel.InitData), but the client sends it only "
        "in a tour that has begun, which no gate says, and a caller goes on to end the tour by a request of "
        "its own (DuelController._startGame, _endTour)",
        sender="DuelNet.OpenPanel", gate=("Module_Duel", "ScheduleType_Duel"),
        code=("DuelModel.InitData", "DuelModel.SetEnemySummary", "DuelModel.InitHeroes", "DuelModel.SetRoomData",
              "DuelModel.InitCards", "DuelModel.AddHero", "DuelModel.GetFormationSize", "DuelModel.AddDuelHeroCard",
              "DuelModel.AddHeroCard"),
        digest="aee5710ee71ae7c8", others=True),
    Row("duel", "openOuterPanel", "1089/4", EMPTY, {"openOuterPanel": {}}, "read-only",
        "READ IN CODE: sent when the duel's main view opens (DuelController._enter); the handler stores the "
        "counts, the score and the rank (DuelModel.SetOuterPanelInfo) and fires OnOpenOuterPanel; gate in "
        "DuelUtils.IsModuleUnlock and IsScheduleOpen",
        sender="DuelNet.OpenOuterPanel", gate=("Module_Duel", "ScheduleType_Duel"),
        code=("DuelModel.SetOuterPanelInfo",),
        digest="10fa1ddf6a08a206"),
    Row("duel", "queryHistory", "1089/14", EMPTY, {"queryHistory": {}}, "read-only",
        "READ IN CODE: sent when the history opens (DuelController._showHistories); the handler gives the "
        "past tours to the view; gate as for duel.openOuterPanel",
        sender="DuelNet.QueryHistory", gate=("Module_Duel", "ScheduleType_Duel"),
        code=("DuelController._showHistories", "DuelController._loadStep"),
        digest="cb50938f9432c3ec"),
    Row("grid_reward", "openPanel", "1090/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the page opens, when one comes back to it and at the week's end "
        "(TaskNavigationView.ShowJumpToGridReward, GridRewardView.OnBackFromTask, TryNextWeek); the handler "
        "stores the grid (GridRewardModel.InitData). The assets are what the grid holds: usePoint opens a "
        "field, openLastReward and recvLastReward are for the last week's; gate in TaskNavigationView.Init",
        sender="GridRewardProxy.OpenPanel", gate=("Module_GridReward",),
        code=("GridRewardModel.InitData", "GridRewardModel.AddCard", "GridRewardModel.CheckMaxRefreshCnt",
              "GridRewardModel.UpdateRedDot", "GridRewardModel.GetLevelMaxPoint"),
        digest="d826de863b619f58"),
    Row("grid_reward", "openLastReward", "1090/5", EMPTY, {"openLastReward": {}}, "changes",
        "READ IN CODE: draws the last week's reward: sent by the draw button "
        "(GridRewardView._onBtnDrawClick); the handler stores what was drawn (GridRewardModel.UpdateLast) and "
        "shows the result (ShowLastResult)",
        sender="GridRewardProxy.OpenWeek", gate=("Module_GridReward",),
        code=("GridRewardModel.UpdateLast", "GridRewardModel.AddCard"),
        digest="ea055104cbebf059"),
    Row("grid_reward", "queryGuildPointList", "1090/8", EMPTY, {"queryGuildPointList": {}}, "read-only",
        "READ IN CODE: sent when the guild's points open (GridRewardController._showGuildPoints); the handler "
        "stores the points of the members (GridRewardModel.SetGuildPointList)",
        sender="GridRewardProxy.GetGuildPoints", gate=("Module_GridReward", "Module_Guild"),
        code=("GridRewardModel.SetGuildPointList",),
        digest="5b4b06e41eec8504", others=True),
    Row("fishMarket", "openMarket", "1091/1", EMPTY, {"openMarket": {}}, "read-only",
        "READ IN CODE: sent when the market opens and when the sold amount is refreshed "
        "(FishMarketController.OnShowFishMarketMain, FishMarketSellView.OnSelect); the handler stores the "
        "price and the sales (FishMarketModel.UpdateFishMarketOpenPanelData). leftMarketBonus is an amount; "
        "queryRecordsAndRecvBonus takes the bonus; gate in FishMarketModel.GetFishMarketOpenScheduleID",
        sender="FishMarketProxy.ReqFishMarketOpenPanel", gate=("ScheduleType_FishMarket",),
        code=("FishMarketModel.UpdateFishMarketOpenPanelData", "FishMarketModel.ClearConfigCache"),
        digest="073c04d49f55b429", others=True),
    Row("fishMarket", "queryRecordsAndRecvBonus", "1091/4", EMPTY, {"queryRecordsAndRecvBonus": {}}, "changes",
        "READ IN CODE: takes the market bonus: the handler adds the reply's reward to the player and shows it "
        "(FishMarketModel.UpdateFishMarketCheckSaleRecords, PlayerModel.AddReward, ed.showReward)",
        sender="FishMarketProxy.ReqFishMarketCheckSaleRecords", gate=("ScheduleType_FishMarket",),
        code=("FishMarketModel.UpdateFishMarketCheckSaleRecords", "FishMarketModel.SetFishMarketRecordBlock",
              "FishMarketController.RefreshRedDot", "FishMarketModel.GetQuestData",
              "FishMarketModel.GetCurrFishMarketConfig", "FishMarketModel.SortQuests"),
        digest="8d88596fd79ca3fe", others=True),
    Row("sparring", "openPanel", "1092/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the defence view opens (SparringController.OpenDefenceView); the handler "
        "stores the counts (SparringModel.InitData, RefreshStdLevelID). The defence itself is set by a "
        "request of its own; gate Module.Sparring",
        sender="SparringProxy.ReqOpenDefenceView", gate=("Module_Sparring",),
        code=("SparringModel.InitData", "SparringModel.RefreshStdLevelID", "SparringModel.UpdateCD"),
        digest="f94741c3c54c06d1"),
    Row("sparring", "queryHis", "1092/4", EMPTY, {"queryHis": {}}, "read-only",
        "READ IN CODE: sent when the history opens (SparringDefendView.OpenHistory); the handler stores the "
        "list (SparringModel.SetHistoryInfo) and fires sparring_history_view_show; gate Module.Sparring",
        sender="SparringProxy.ReqHisList", gate=("Module_Sparring",),
        code=("SparringModel.SetHistoryInfo",),
        digest="9a37c7e731bd58ed", others=True),
    Row("heroTrial", "openPanel", "1096/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity's page is filled (ActivityHeroTrialNode.SetData); the handler "
        "stores the floors done (HeroTrialModel.SetHeroTrialGroup) and fires OnReqOpenHeroTrialSuccess, on "
        "which the page redraws; gate in ActivityModel.TryFillExtraRedDots",
        sender="HeroTrialNet.ReqHeroTrialOpenPanel", gate=("ScheduleType_HeroTrial",),
        code=("HeroTrialModel.SetHeroTrialGroup",),
        digest="8ba5a26f7eb5314c"),
    Row("guildWar", "openPanel", "1098/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores and starts the live view (GuildWarModel.UpdateOpenPanelData, "
        "GuildWarLiveController.Initialize), but the module has an exitPanel and pushes the war's state "
        "(GuildWarModel.UpdatePushData): the server may keep the player as present from this request on "
        "(ASSUMED). The sender reads the module's name from a field its constructor sets, which the probe "
        "cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_GuildWar", "Module_Guild"),
        others=True, text=True),
    Row("guildWar", "openSkirmishPanel", "1098/20", EMPTY, {"openSkirmishPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the opponents (GuildWarModel.UpdateSkirmishOpenPanelData), but the "
        "client sends it only from inside the war and to a player with teams set "
        "(GuildWarController.OpenSkirmishMainView asks CheckTeamEditNumber), which no gate says, and whether "
        "the first opening draws the opponents the code does not say. The sender reads the module's name from "
        "a field its constructor sets, which the probe cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_GuildWar", "Module_Guild"),
        others=True),
    Row("guildWar", "querySkirmishHis", "1098/24", EMPTY, {"querySkirmishHis": {}}, "unclear",
        "READ IN CODE: the handler only gives the list to the view "
        "(GuildWarController.OpenSkirmishHistoryView), but it opens only from the skirmish view, whose "
        "condition no gate says (guildWar.openSkirmishPanel). The sender reads the module's name from a field "
        "its constructor sets, which the probe cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_GuildWar", "Module_Guild"),
        others=True),
    Row("guildWarSignup", "openPanel", "1100/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the war's entrance opens (GuildWarController.OpenSignupEntranceView) and "
        "before the views of the generals; the handler stores whether the guild has signed up, its members "
        "and teams (GuildWarModel.UpdateSignupOpenPanelData) and fires SignupOpenPanelUpdated. apply and "
        "setCombat are requests of their own; gate in GuildWarUtils.HasGuildWarActivityInPeriod",
        sender="GuildWarProxy.ReqGuildWarSignupOpenPanel", gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.UpdateSignupOpenPanelData",),
        digest="ea5b2869eb0c1ff4", others=True),
    Row("guildWarSignup", "openManagePanel", "1100/2", EMPTY, {"openManagePanel": {}}, "unclear",
        "READ IN CODE: the handler stores the applicants (GuildWarModel.SetSignupPlayerList, "
        "SetAutoApprovalPriority), but it opens the review of those who manage the guild "
        "(GuildWarSignupBtnGroupSubView._reqManagePanelAndOpenReview), and no gate says who does",
        sender="GuildWarProxy.ReqGuildWarSignupOpenManagePanel", gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.SetSignupPlayerList", "GuildWarModel.SetAutoApprovalPriority"),
        digest="a72bbd36aac69731", others=True),
    Row("guildWarSignup", "query", "1100/4", EMPTY, {"query": {}}, "unclear",
        "READ IN CODE: the handler stores the applicants (GuildWarModel.SetSignupPlayerList), but the client "
        "sends it only in the review of those who manage the guild, after it has set the fighters "
        "(GuildWarSignupReviewView, GuildWarSignupQuicksetView), and no gate says who does",
        sender="GuildWarProxy.ReqGuildWarSignupQuery", gate=("ScheduleType_GuildWar", "Module_Guild"),
        code=("GuildWarModel.SetSignupPlayerList",),
        digest="c3b9cef5b5456564", others=True),
    Row("impulse", "queryImpulse", "1101/1", EMPTY, {"queryImpulse": {}}, "unclear",
        "READ IN CODE: no function of the client's Lua names or sends it, so what it does cannot be read; the "
        "reply has assets",
        gate=("Module_Impulse",)),
    Row("homesteadSocial", "queryVisit", "1104/3", EMPTY, {"queryVisit": {}}, "read-only",
        "READ IN CODE: sent when the visits are shown (HomesteadController.OnReqQueryVisit); the caller "
        "stores the applications, the visits and the likes (HomesteadModel.InitSocialVisitData) and fires "
        "OnVisitDataChanged. acceptVisit and applyVisit are requests of their own",
        sender="HomesteadProxy.ReqQueryVisit", gate=("Module_Homestead",),
        code=("HomesteadModel.InitSocialVisitData",),
        digest="5cc8699faf17fe49", others=True),
    Row("disaster", "openPanel", "1109/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the mode loads and when its activity page is filled (DisasterManager.Load, "
        "ActivityDisasterNode.SetRankButtonInfo); the handler stores the bosses, the rank and the ids of the "
        "rewards taken (DisasterModel.UpdateDisasterEnterData); the reply has no reward field; gate in "
        "DisasterController.OnDisasterEnterBtnClicked",
        sender="DisasterProxy.ReqEnterDisaster", gate=("ScheduleType_Disaster",),
        code=("DisasterModel.UpdateDisasterEnterData", "DisasterModel.SetRankChange", "DisasterModel.SetLevelChange",
              "DisasterModel.InitDisasterPeriodState", "DisasterModel.SetPeriodChange"),
        digest="164fc21fcc02e8a0", others=True),
    Row("guildHuntRally", "openRecordPanel", "1110/6", EMPTY, {"openRecordPanel": {}}, "read-only",
        "READ IN CODE: sent when the record opens (GuildHuntRallyController.OpenRecordView, _requestRecords); "
        "the caller stores the records and asks for the names of the players (RequestRecordSummaries). "
        "hasReward and isRecvd are flags; the rewards are taken by a request of its own "
        "(ClaimDisplayedReports, not called here)",
        sender="GuildHuntRallyProxy.ReqOpenRecordPanel",
        gate=("Module_GuildHuntRally", "ScheduleType_GuildHuntRally"),
        code=("GuildHuntRallyProxy._request", "GuildHuntRallyModel.SetRecords", "GuildHuntRallyProxy._send",
              "GuildHuntRallyModel.EnsureSummaryAccount", "GuildHuntRallyModel.ApplyUserSummaries"),
        digest="7ee3ab2281297fa1", others=True),
    Row("tournament", "openPanel", "1111/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the mode loads or its activity is opened "
        "(TournamentManager.OpenPanelRequest, ed.ActivityOpenPanel); the handler stores the match, the record "
        "and the points (TournamentModel.UpdateOpenPanelData); the reply has no reward field; gate in "
        "TournamentUtils.GetScheduleID",
        sender="TournamentProxy.ReqOpenMainPanel", gate=("ScheduleType_Tournament",),
        code=("TournamentModel.UpdateOpenPanelData", "TournamentProxy.Send", "TournamentModel.InitConfigData",
              "TournamentModel.InitCurrentMatchData", "TournamentModel.InitHistoryRecord",
              "TournamentModel.InitDanmaku", "TournamentModel.UpdatePoint", "TournamentModel.UpdatePassedDifficulty",
              "TournamentModel.InitNewbieChapterDic", "TournamentMatchData.OnInitCurrentMatch",
              "TournamentModel.InitChallengeFinishInfo", "TournamentModel.TryUpdateCurrentOppoSelect",
              "TournamentModel.TryUpdateBattleSelectItems", "TournamentMatchData.OnInitHistoryMatch",
              "TournamentMatchData.UpdateOppoDataDic", "TournamentMatchData.UpdateHeroesUseTimes",
              "TournamentMatchData.UpdateItems", "TournamentModel.SetBattleArg",
              "TournamentUtils.GenerateBattleItemArg", "TournamentModel.TryAddHistoryItem",
              "TournamentModel.NoCurrentData"),
        digest="f2087b696060f66c", others=True),
    Row("draft", "search", "1113/1", EMPTY, {"search": {}}, "changes",
        "READ IN CODE: starts the search for an opponent: sent by the matching view when it opens "
        "(DraftMatchView._send)",
        sender="DraftNet.ReqSearch", gate=("ScheduleType_Draft",),
        code=("DraftNet._send",),
        digest="e653006c1d3853e6"),
    Row("draft", "openPanel", "1113/6", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity or the invitation opens (ed.scheduleType2OpenPanel, "
        "DraftController.OpenFriendBattleShareView); the handler stores the score, the coins and the record "
        "(DraftModel.UpdateOpenPanelData) and fires DataUpdated. The assets are those of past bets; gate in "
        "DraftModel.InitData",
        sender="DraftNet.ReqOpenPanel", gate=("ScheduleType_Draft",),
        code=("DraftModel.UpdateOpenPanelData", "DraftNet._send", "DraftModel.SetEloScore", "DraftModel.SetBetCoin",
              "DraftModel.SetKingLevel", "DraftModel.RefreshBetRedDot", "DraftModel.GetKingLevel"),
        digest="18ad232586a53337", others=True),
    Row("mix", "queryVersions", "1119/2", EMPTY, {"queryVersions": {}}, "unclear",
        "READ IN CODE: the handler only shows the server's versions in a dialog of the settings "
        "(SettingModel.OnClickServerVersion); no module or schedule gate was found in the client's code, so "
        "the login does not say when it is open",
        sender="PlayerProxy.ReqServerVersion",
        digest="321bdc1459f2882d"),
    Row("mix", "queryPrivateDomain", "1119/6", EMPTY, {"queryPrivateDomain": {}}, "unclear",
        "READ IN CODE: the handler stores links with a trace id (FollowPrivateModel.SetPrivateDomainLink), "
        "which the server may make for this request (ASSUMED); its activity's schedule is of the type "
        "Display, which many activities share, so no gate says when it is open",
        sender="PlayerProxy.RepQueryPrivateDomain",
        digest="2d2c495fbefb35e1"),
    Row("mix", "queryTransferCode", "1119/11", EMPTY, {"queryTransferCode": {}}, "unclear",
        "READ IN CODE: asks for the code that moves the account to another platform, which the server may "
        "make for this request (ASSUMED); the client sends it only on one shop's build "
        "(TransferController.OnLoadingDone). The code is a credential: it must not be kept",
        sender="TransferProxy.QueryTransferCode",
        digest="3172a9c743f9cd83"),
    Row("team", "openTeam", "1120/1", EMPTY, {"openTeam": {}}, "unclear",
        "READ IN CODE: the handler gives the player's team to the hunt (HuntNet.ReqOpenTeam, "
        "HuntController.TryOpenTeam); the client sends it only there, and no module or schedule gate was "
        "found in the client's code, so the login does not say when it is open",
        sender="TeamProxy.ReqOpenTeam",
        code=("TeamProxy._send",),
        digest="398b4eb45b34d055", others=True),
    Row("team", "queryLastPartners", "1120/9", EMPTY, {"queryLastPartners": {}}, "unclear",
        "READ IN CODE: the handler gives the last team mates to the hunt's invitation "
        "(HuntNet.ReqLastPartners); the client sends it only there, and no module or schedule gate was found "
        "in the client's code, so the login does not say when it is open",
        sender="TeamProxy.ReqLastPartners",
        code=("TeamProxy._send",),
        digest="cdbdf5661cbf47fc", others=True),
    Row("homesteadEnvelope", "queryEnvelopes", "1123/3", EMPTY, {"queryEnvelopes": {}}, "unclear",
        "READ IN CODE: no function of the client's Lua names or sends it, so what it does cannot be read",
        gate=("Module_Homestead",),
        others=True),
    Row("returnInvitation", "openInvitePanel", "1126/1", EMPTY, {"openInvitePanel": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened and after an invitation "
        "(ReturnInvitationController.OpenInvitePanel, _onInviteSuccess); the handler stores the code and the "
        "players invited (ReturnInvitationModel.UpdateInviteData) and fires InviteDataUpdated. The reward is "
        "taken from the reward hub before a refresh, not after this reply (ReceiveReward); gate in "
        "ReturnInvitationController._initRedDotTree",
        sender="ReturnInvitationProxy.ReqOpenInvitePanel", gate=("ScheduleType_ReturnInvitation",),
        code=("ReturnInvitationModel.UpdateInviteData", "ReturnInvitationProxy._send"),
        digest="61cce2f490d3385e", others=True),
    Row("returnInvitation", "openBoundPanel", "1126/2", EMPTY, {"openBoundPanel": {}}, "unclear",
        "READ IN CODE: the handler stores who invited the player (ReturnInvitationModel.UpdateBoundData), but "
        "the client sends it only from the page of a player who has come back "
        "(ReturnInvitationController._onRevivalGoToBindCode, RevivalBindCodeView.OnShow), and no gate says so",
        sender="ReturnInvitationProxy.ReqOpenBoundPanel", gate=("ScheduleType_ReturnInvitation",),
        code=("ReturnInvitationModel.UpdateBoundData", "ReturnInvitationProxy._send"),
        digest="6f6cd6dd93072a56", others=True),
    Row("guildVault", "openPanel", "1132/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the caller stores the map (GuildVaultController.OpenMapMainView), but the module has "
        "an exitPanel: the server may keep the player as present from this request on (ASSUMED)",
        sender="GuildVaultNet.ReqOpenPanel", gate=("ScheduleType_GuildVault", "Module_Guild"),
        code=("GuildVaultNet._send",),
        digest="4b48970db65f5245", others=True),
    Row("guildVault", "openNotePanel", "1132/12", EMPTY, {"openNotePanel": {}}, "read-only",
        "READ IN CODE: sent when the activity or the music collection opens (ed.ActivityOpenPanel for a "
        "player in a guild, GuildVaultController.OnOpenMusicCollectView); the handler stores the number of "
        "notes and the ids of the rewards taken (GuildVaultPlayModel.UpdateOpenNotePanelData). recvNoteReward "
        "takes them",
        sender="GuildVaultNet.ReqOpenNotePanel", gate=("ScheduleType_GuildVault", "Module_Guild"),
        code=("GuildVaultPlayModel.UpdateOpenNotePanelData", "GuildVaultNet._send"),
        digest="0cf1f22d90f16ab3"),
    Row("guildVault", "openShopPanel", "1132/13", EMPTY, {"openShopPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity or the shop opens (ed.ActivityOpenPanel, "
        "GuildVaultController._openShopView); the handler stores the goods and the number of notes "
        "(GuildVaultPlayModel.UpdateOpenShopPanelData). sellItem sells",
        sender="GuildVaultNet.ReqOpenShopPanel", gate=("ScheduleType_GuildVault",),
        code=("GuildVaultPlayModel.UpdateOpenShopPanelData", "GuildVaultNet._send",
              "GuildVaultPlayModel._initStackedItems", "GuildVaultPlayModel._addItemToStack"),
        digest="93f4988198634426"),
    Row("tycoon", "openPanel", "1133/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened and after a reconnect (ed.ActivityOpenPanel, "
        "TycoonController._reconnect); the handler stores the board, the dice and the bosses "
        "(TycoonModel.InitData) and fires UpdateCoin. rentItem is what a square holds; roll moves; gate in "
        "TycoonModel.InitSchedule",
        sender="TycoonNet.OpenPanel", gate=("ScheduleType_Tycoon",),
        code=("TycoonModel.InitData", "TycoonModel.SetTycoonCoin", "TycoonModel.InitCoinData",
              "TycoonModel.InitDiceData", "TycoonModel.UpdateCD", "TycoonModel.UpdateDiceRate",
              "TycoonModel.InitBuild", "TycoonModel.InitExtraItemQuest", "TycoonModel.GetTycoonConfig",
              "TycoonModel.UpdateDiceRates", "TycoonModel.UpdateBuild", "TycoonModel.UpdateBuildGroup",
              "TycoonModel.UpdateBuildInc", "TycoonModel.UpdateBuildReward"),
        digest="8b343437615a1277", others=True),
    Row("tycoon", "queryRecords", "1133/4", EMPTY, {"queryRecords": {}}, "read-only",
        "READ IN CODE: sent when the record opens and after a revenge (TycoonController._showRecordView, "
        "TycoonRecordView.RequestData); the handler stores the lists (TycoonModel.SetRecords). hasRecvd is a "
        "flag; recvRentDividend takes the share. The view also takes off its red dot by a request of its own "
        "when it opens, not on this reply",
        sender="TycoonNet.TryRecords", gate=("ScheduleType_Tycoon",),
        code=("TycoonModel.SetRecords",),
        digest="7396d2a0fb706688", others=True),
    Row("hero_vote", "openPanel", "1134/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the vote loads and on its timer (HeroVoteManager.ReqNetData, "
        "OnProcessViewRefresh); the handler stores the votes and the ids of the gifts taken "
        "(HeroVoteModel.SetVoteInfos); gate Schedule type HeroVote in HeroVoteModel",
        sender="HeroVoteNet.ReqOpenPanel", gate=("ScheduleType_HeroVote",),
        code=("HeroVoteModel.SetVoteInfos", "HeroVoteNet._send", "HeroVoteModel.MergeVoteRecords"),
        digest="acfc91b3f91378e4"),
    Row("hero_vote", "queryAcquaintance", "1134/4", EMPTY, {"queryAcquaintance": {}}, "unclear",
        "READ IN CODE: the handler stores the friends' votes (HeroVoteModel.SetAcquaintanceVoteInfos), but "
        "the client sends it only in the vote's final phase (HeroVoteNet.ReqAcquaintanceVoteInfo), which no "
        "gate says; outside it the sender returns without sending, so the row has no digest",
        gate=("ScheduleType_HeroVote",),
        others=True),
    Row("hsMidAutumn", "openPanel", "1140/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened (ed.scheduleType2OpenPanel); the handler stores the "
        "messages, the rating and the rewards already received (HSMidAutumnModel.UpdateOpenPanelData); "
        "nothing is added to the player; gate in HSMidAutumnModel.InitData",
        sender="HSMidAutumnNet.OpenPanel", gate=("ScheduleType_HSMidautumn",),
        code=("HSMidAutumnModel.UpdateOpenPanelData", "HSMidAutumnNet._send"),
        digest="c0300dbc301a3d49", others=True),
    Row("musicPlayer", "openPanel", "1142/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the music unlocked (MusicPlayerModel.UpdateOpenPanelData) and the "
        "caller only opens the view (MusicPlayerController.OnOpenMusicPlayerMainView); no module or schedule "
        "gate was found in the client's code, so the login does not say when it is open (it opens from an "
        "object on the map)",
        sender="MusicPlayerProxy.ReqOpenPanel",
        code=("MusicPlayerModel.UpdateOpenPanelData",),
        digest="7a10c34756adbf32"),
    Row("revivalSvr", "openPanel", "1147/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: by the code it only reads: sent when one of the event's views opens "
        "(RevivalController.OnOpenRevivalClamView, OnOpenRevivalIntroView); the handler stores the server "
        "chosen and the wait (RevivalModel.InitRevivalSvr). The caller for the introduction also takes off "
        "the mark of a new event by a request of its own; the other caller sends nothing more. choose and "
        "giveUp change the choice. The sender reads the module's name from a field its constructor sets, "
        "which the probe cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_RevivalSvr",)),
    Row("revivalSvr", "querySvrs", "1147/2", EMPTY, {"querySvrs": {}}, "unclear",
        "READ IN CODE: by the code it only reads: sent when the choice of a server opens "
        "(RevivalController.OnOpenRevivalEditView); the handler stores the range of servers and the one "
        "recommended (RevivalModel.InitRevivalSeverList). choose takes one; gate in "
        "RevivalModel.InitRevivalSvr. The sender reads the module's name from a field its constructor sets, "
        "which the probe cannot build without a UI, so the row has no digest",
        gate=("ScheduleType_RevivalSvr",)),
    Row("customTrial", "openPanel", "1149/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity's page is filled (ActivityCustomTrialNode.SetData); the handler "
        "stores the floors done and the rank (CustomTrialModel.UpdateCustomTrialOpenPanelData); its argument "
        "is the activity's id, which it does not send; gate in CustomTrialModel.InitLoginData",
        sender="CustomTrialProxy.ReqCustomTrialOpenPanel", gate=("ScheduleType_CustomTrial",),
        code=("CustomTrialModel.UpdateCustomTrialOpenPanelData",),
        digest="0cbd23c66e5ce7a4", others=True),
    Row("reputation", "openPanel", "1151/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the camps (ReputationModel.UpdateData) and fires OpenPanel, on "
        "which the view takes off its red dots by a request of its own (ReputationMainView.UpdateData, "
        "ReputationModel.RemoveLockRedDot); no module or schedule gate was found in the client's code, so the "
        "login does not say when it is open",
        sender="ReputationProxy.ReqOpen",
        code=("ReputationModel.UpdateData",),
        digest="4ac8bba0c009e03d"),
    Row("anniversaryCelebration", "openPanel", "1155/1", EMPTY, {"openPanel": {}}, "read-only",
        "READ IN CODE: sent when the activity is opened, on its last day and when the letter is edited "
        "(ed.ActivityOpenPanel, AnniversaryController.ShowPictureEdit); the handler stores the player's own "
        "letter and whether a reward was taken (AnniversaryModel.SetOpenPanelData). text: the letter's "
        "message is the player's own",
        sender="AnniversaryProxy.OpenPanel", gate=("ScheduleType_AnniversaryCelebration",),
        code=("AnniversaryModel.SetOpenPanelData", "AnniversaryProxy._send", "AnniversaryModel.SetLetterID",
              "AnniversaryModel.SetLetterUrl", "AnniversaryModel.SetLetterMsg",
              "AnniversaryModel.SetLetterReviewUrl", "AnniversaryModel.SetLetterCD",
              "AnniversaryModel.SetMsgReviewState"),
        digest="07361bc8662c57d0", text=True),
    Row("abyss", "openPanel", "1158/1", EMPTY, {"openPanel": {}}, "unclear",
        "READ IN CODE: the handler stores the level and the rank, and itself takes off the mark of a new "
        "event by a request of its own (AbyssModel.UpdateAbyssOpenPanelData, RedDotNet.RemoveFlag)",
        sender="AbyssProxy.ReqAbyssOpenPanel", gate=("ScheduleType_Abyss",),
        code=("AbyssModel.UpdateAbyssOpenPanelData",),
        digest="916ffd1cc4307198", others=True),
    Row("abyss", "openFirstPassPanel", "1158/5", EMPTY, {"openFirstPassPanel": {}}, "read-only",
        "READ IN CODE: sent when the first-pass rewards or a floor's battle details open "
        "(ActivityAbyssFirstPassRewardView.InitView, AbyssCell.OnClickBattleInfo); the handler stores who "
        "passed first and which rewards were taken (AbyssModel.UpdateAbyssOpenFirstPassRewardPanelData). "
        "recvFirstPassReward takes them; gate in AbyssModel.OnLoginAfterScheduleModelInit",
        sender="AbyssProxy.ReqAbyssOpenFirstPassRewardPanel", gate=("ScheduleType_Abyss",),
        code=("AbyssModel.UpdateAbyssOpenFirstPassRewardPanelData",),
        digest="79a22192b9e3c116", others=True),
    Row("gridArena", "queryRecords", "1162/11", EMPTY, {"queryRecords": {}}, "read-only",
        "READ IN CODE: sent when the history opens (GridArenaController.OpenHistoryView); the handler gives "
        "the records to the view, which draws them; the rewards in them are those of past tours, and nothing "
        "is added to the player",
        sender="GridArenaProxy.ReqQueryRecords", gate=("ScheduleType_GridArena",),
        code=("GridArenaController.OpenHistoryView", "GridArenaProxy._send", "GridArenaController._loadStep"),
        digest="36b0458f59f9d1b7"),
    Row("friend", "openPanel", "1043/1", "enumx.FriendListSortType", {"openPanel": 1}, "read-only",
        "READ IN CODE: the argument is the constant enum.FriendListSortType.State, which the sender puts in "
        "itself when it gets none; sent when the friends view opens (FriendController.OpenFriendMainView). "
        "The handler stores friends and gifts (FriendModel.InitOpenMainData) and fires FriendOrderUpdated; "
        "gifts are taken and sent by requests of their own; gate in ed.MainView.UpdateBlock",
        sender="FriendProxy.ReqEnterFriendMain", args=(None, 1), gate=("Module_Friend",),
        code=("FriendModel.InitOpenMainData", "FriendModel.ResetSummaryLoading", "FriendModel.MergeFriendSummaries",
              "FriendModel.UpdateGiftState", "FriendModel.UpdateGiftData"),
        digest="f9d7c3a47a86e311", others=True),
    Row("guildVote", "openPanel", "1139/1", "guild_vote.Up_OpenPanel", {"openPanel": {"voteType": 2}}, "read-only",
        "READ IN CODE: the argument is the constant GuildCoopBossConfig.Const.VOTE_TYPE "
        "(enum.GuildVoteType.CoopBossTimeSlot); sent when the vote's window opens, for a player in a guild "
        "(GuildCoopBossController.OpenVotePopup, GuildVoteController.RequestVotePanel). The caller stores the "
        "votes (GuildVoteModel.ApplyVotePanel); voting is a request of its own. The other type, "
        "AcademyWorldTimeSlot, is not covered",
        sender="GuildVoteProxy.ReqOpenPanel", args=(2,), gate=("ScheduleType_GuildCoopBoss", "Module_Guild"),
        code=("GuildVoteProxy._request", "GuildVoteController.RequestVotePanel", "GuildVoteModel.ApplyVotePanel"),
        digest="b6768e423bb3e622", others=True),
    Row("shop", "queryShop", "1027/1", "enumx.ShopType", {"queryShop": 2}, "read-only",
        "READ IN CODE: the argument is the constant enum.ShopType.LocalArenaShop, the shop "
        "ArenaMainView.HandleShopBtnClick opens; the other shops are not covered, each has an UnlockCondition "
        "of its own in the config Shop, here that LocalArena is unlocked. The handler stores the goods "
        "(ShopModel.UpdateShopData); the reply's assets are what is for sale. Buying and refreshing are "
        "requests of their own (ShopProxy.RequestBuyGoods, RequestRefreshShop)",
        sender="ShopProxy.RequestShopData", args=(2,), gate=("Module_Shop", "Module_LocalArena"),
        code=("ShopModel.UpdateShopData", "ShopModel.CreateGoodList"),
        digest="89c9eb2623db4fac"),
    Row("questManager", "openPanel", "1024/1", "uint32", {"openPanel": 142}, "read-only",
        "READ IN CODE: the argument is the constant 142 of "
        "HomesteadController.OnOpenHomesteadTemplateCreatorView, sent when the homestead's template creator "
        "opens; the other quest groups are not covered. The handler stores the points and the ids of the "
        "rewards taken (MilestoneModel.UpdateMilestoneOpenPanel); recvReward takes them. For a group with a "
        "rank type it also asks for the first of the board, which 142 has not",
        sender="MilestoneProxy.RequestOpenMilestonePanel", args=(142,), gate=("Module_Homestead",),
        code=("MilestoneModel.UpdateMilestoneOpenPanel", "MilestoneModel.UpdateSingleMilestoneInfo",
              "MilestoneModel.TryGetScheduleIDByMilestoneID", "MilestoneModel.UpdateMilestoneReddot",
              "MilestoneModel._clearMilestoneReddot"),
        digest="b7160cf7b65a2855"),
    Row("share_lineup", "queryHistory", "1116/5", "share_lineup.Up_Key",
        {"queryHistory": {"id": 0, "type": 1}}, "read-only",
        "READ IN CODE: the argument is the constant enum.ShareLineupType.DreamBoss, which the dream boss "
        "gives to its record view (BossChallengeRecordView.ShowBossInfo); the sender adds id 0. The handler "
        "stores the player's own shared lineups (ShareRankModel.SetSelfShareHistoryList). The other types are "
        "not covered",
        sender="ShareRankNet.ReqSelfShareRank", args=(1,), gate=("Module_DreamBoss",),
        code=("ShareRankModel.SetSelfShareHistoryList", "ShareRankNet._send", "ShareRankModel.FormatLineup"),
        digest="5cbd28c21a8a1428", others=True),
    Row("portal", "openPanel", "1099/1", "portal.Up_OpenPanel", {"openPanel": {"ids": [5]}}, "read-only",
        "READ IN CODE: the argument is the constant enum.Module.Tower of CommonTipsNew.GetTowerInfo, which "
        "asks only when the module is unlocked; the sender turns it into the ids of the config Portal "
        "(PortalModel.GetIdListByModules). The handler hands the reply to the tip, which shows it. The other "
        "modules and schedules are not covered",
        sender="PortalProxy.ReqOpenPanelByModule", args=([38],), gate=("Module_Tower",),
        code=("PortalModel.GetIdListByModules",),
        digest="02762f5855e221a9"),
    Row("dungeon", "openPanel", "1117/1", "uint32", {"openPanel": 2}, "unclear",
        "READ IN CODE: the argument is the constant DungeonConfig.ActivityGroup "
        "(DungeonController.OpenListView) and the handler stores (DungeonModel.AddOpenPanelData), but no "
        "module or schedule gate was found in the client's code, so the login does not say when it is open",
        sender="DungeonNet.OpenPanel", args=(2,),
        digest="9755ef5723680002", others=True),
    Row("msgBoard", "querySelf", "1154/3", "msg_board.Up_QuerySelf", {"querySelf": {"pageSize": 20}}, "unclear",
        "READ IN CODE: the arguments are the constant page size 20 and no start (MsgBoardMineView.InitView) "
        "and the handler stores the player's own messages (MsgBoardModel.SetMyMsg), but no module or schedule "
        "gate was found in the client's code, so the login does not say when it is open",
        sender="MsgBoardProxy.ReqSelfMessages", args=(20,),
        digest="e0942ee84b84e6bb", text=True),
    Row("academyCup", "openStatPanel", "1011/10", "int64", {"openStatPanel": 0}, "unclear",
        "READ IN CODE: the argument is the constant 0 (AcademyCupController._onRequestOpenStatPanel, "
        "OpenSettleView), an older cup's id from the chat; the handler hands the reply to the view, but the "
        "client sends it only from inside a cup, and no gate says so",
        sender="AcademyCupProxy.ReqOpenStatPanel", args=(0,),
        digest="cac8bc8806dcd9e7", others=True),
    Row("social", "queryLike", "1152/8", "enumx.SocialLikeMode", {"queryLike": 1}, "unclear",
        "READ IN CODE: the sender puts in the constant enum.SocialLikeMode.DualCapture; the handler hands the "
        "list to the result view of a dark invasion (HomesteadDarkInvasionResultView._showPlayers), but the "
        "client sends it only after such a battle, and no gate says so",
        sender="PlayerProxy.ReqQueryUserLikeInfo",
        digest="0416971a1a5d3ece", others=True),
    Row("social", "queryLikeRecords", "1152/10", "enumx.SocialLikeMode", {"queryLikeRecords": 1}, "unclear",
        "READ IN CODE: the argument is the constant enum.SocialLikeMode.DualCapture "
        "(PlayerLikeRecordView.SetData) and the handler only hands the list to the view, but no module or "
        "schedule gate was found in the client's code, so the login does not say when it is open",
        sender="SocialBehaviorModel.ReqQueryLikeRecords", args=(1,),
        digest="2a28b641f2d0cfe4", others=True),
    Row("cardGame", "query", "1122/2", "card_game.Up_Query", {"query": {"typ": 1}}, "unclear",
        "READ IN CODE: the argument is the constant enum.CardGameType.CardRemove "
        "(BoardCardPlayFacade.SendQuery), but the reply is the state of the card game the player is in, and "
        "no gate says that there is one",
        sender="BoardCardPlayNet.ReqQuery", args=(1,),
        digest="6e8d67699d5d316e", others=True),
    Row("exchange", "openPanel", "1082/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the id of an exchange, a constant of the view that opens it or a config "
        "value (ExchangeView.ShowView, TycoonController.ShowCollectView); the caller stores the goods "
        "(ExchangeModel.ReqOpenPanel), but no gate says which exchange is open",
        sender="ExchangeProxy.ReqOpenPanel", args=(1,),
        digest="a472000af57c7185"),
    Row("springFish", "queryWaveSlot", "1075/4", "uint32", {"queryWaveSlot": 1}, "unclear",
        "READ IN CODE: argument: the tide chosen in FishTideListView, at first a literal id that carries a "
        "date; the handler hands the list to the view, but no gate says that this tide still runs",
        sender="FishProxy.RepQueryTideList", args=(1,),
        digest="59463379faa9203c", others=True),
    Row("wishHub", "openPanel", "1049/1", "uint32", {"openPanel": 1}, "changes",
        "READ IN CODE: hands over the slots others have filled: the handler adds the reply's reward to the "
        "player (WishHubModel.InitWishHubData, PlayerModel.AddReward). The argument is the WishHubID of the "
        "event's config (TycoonModel.GetWishHubID, DeckModel.GetWishHubID)",
        sender="WishHubProxy.ReqWishHubData", args=(1,),
        digest="0939a58e16d678b7", others=True),
    Row("graid", "openGacha", "1079/9", "graid.Up_OpenGacha", {"openGacha": {"id": 1}}, "changes",
        "READ IN CODE: opens treasures and pays for them: the handler takes the cost and adds the reward "
        "(GVEModel.UpdateReqRecvPersonalTreasure). The arguments are the treasure's id and the amount",
        sender="GVEProxy.ReqRecvPersonalTreasure", args=(1,),
        digest="3a7d8a4a7b5d2ffa"),
    Row("guildVault", "openTreasure", "1132/5", "guild_vault.MapEvent", {"openTreasure": {"mapInsID": 1}}, "changes",
        "READ IN CODE: opens a treasure on the vault's map: the reply holds the reward "
        "(GuildVaultController._onRequestOpenTreasure). The arguments are the place on the map",
        sender="GuildVaultNet.ReqOpenTreasure", args=(1,),
        digest="a902de26de49e199"),
    Row("tycoon", "searchBoss", "1133/10", "uint32", {"searchBoss": 1}, "changes",
        "READ IN CODE: searches for a boss and pays for it: the handler books the reply's cost "
        "(PlayerModel.HandleCostAndReward) and adds the boss found (TycoonModel.AddBossData)",
        sender="TycoonNet.ReqMatchChallenge", args=(1,),
        digest="8d34e974f15c4ebb", others=True),
    Row("harvestGod", "showKilled", "1041/4", "uint32", {"showKilled": 0}, "changes",
        "READ IN CODE: tells the server that the boss's death was shown: sent when the player finishes the "
        "dead boss on the map (HarvestGodController.KillBoss), and the handler marks it as shown "
        "(HarvestGodModel.UpdateShowKilled). The argument is that boss's id"),
    Row("megaBoss", "showKilled", "1118/5", "uint32", {"showKilled": 1}, "changes",
        "READ IN CODE: tells the server that the boss's death was shown: sent when the player finishes the "
        "dead boss on the map (MegaBossController.OverwhelmBoss), which then marks it as finished "
        "(MegaBossModel.SetBossOverwhelmed). The argument is that boss's id",
        sender="MegaBossProxy.OverwhelmBoss", args=(1,),
        digest="3887b67b7627b772"),
    Row("team", "searchEnterTeam", "1120/11", "team.Up_SearchEnterTeam", {"searchEnterTeam": {"id": 1}}, "changes",
        "READ IN CODE: joins a team: sent again and again while the player looks for one "
        "(TowerRaidController.JoinTeam), and a reply with a team id is stored as the player's own team "
        "(TeamController.SearchEnterTeam)",
        sender="TeamProxy.ReqSearchEnterTeam", args=(1,),
        digest="0b3dc4139277971c", others=True),
    Row("araid", "syncCountdown", "1130/29", "cs_mapx.Up_SyncCountdown", {"syncCountdown": {"entries": 1}}, "unclear",
        "READ IN CODE: argument: the countdowns that run in the dungeon the player is in "
        "(DungeonCountdownProvider.OnUpdate); the request reports how much time has passed, and the reply's "
        "objects are the dungeon's new state, so it may change it. The body's values only stand in for it",
        sender="ARaidProxy.ReqDungeonSyncCountdown", args=(1,),
        digest="3b4eeed5cf10ce45"),
    Row("mix", "queryFAUURL", "1119/10", "mix.Up_QueryFAUURL", {"queryFAUURL": {}}, "unclear",
        "READ IN CODE: argument: the name of a file the player uploads (PlayerProxy.UploadFile); the reply is "
        "an address to upload to, and the sender goes on to upload the file"),
    Row("mix", "queryTransferCodeRoles", "1119/12", "string", {"queryTransferCodeRoles": 1}, "unclear",
        "READ IN CODE: argument: a transfer code the player types (TransferInView.OnConfirmBtnClicked); the "
        "reply starts a waiting time for the next query (PlayerModel.SetTransferCodeQueryCD). The body's "
        "values only stand in for it",
        sender="TransferProxy.QueryTransferCodeRoles", args=(1,),
        digest="637477ca54d8ac7a", others=True),
    Row("risk", "queryYiDunConfig", "1153/1", "string", {"queryYiDunConfig": 1}, "unclear",
        "READ IN CODE: argument: a text the platform's own library gives (LoginController.ReportYiDun); the "
        "handler hands the reply to that library, and the caller goes on to report its token. The body's "
        "values only stand in for it",
        sender="RiskProxy.SetConfigData", args=(1,),
        digest="4ee4f438ae70c4ba"),
    Row("abyss", "queryLevel", "1158/4", "abyss.Up_QueryLevel", {"queryLevel": {"levels": 1}}, "unclear",
        "READ IN CODE: argument: the floors around the highest one passed (AbyssModel.GetAbyssFloorIDs), from "
        "the reply to openPanel; the handler takes off red-dot flags by a request of their own "
        "(AbyssModel.UpdateEnterAbyssData, RedDotNet.RemoveFlag). The body's values only stand in for it",
        sender="AbyssProxy.ReqEnterAbyss", args=(1,),
        digest="fdb83efb99c2e853", others=True),
    Row("vacuityBoss", "queryFinalData", "1020/5", "int64", {"queryFinalData": 1}, "unclear",
        "READ IN CODE: argument: the id of the room the player is in (VacuityMatchEditor.OnReqExit); sent "
        "when the player leaves a room that has ended. The body's values only stand in for it",
        sender="VacuityProxy.ReqEnd", args=(1,),
        digest="40bcbe5ba5bf98ef", others=True),
    Row("magicTalentTower", "queryAssistHeroes", "1056/2", "uint32", {"queryAssistHeroes": 0}, "unclear",
        "READ IN CODE: argument: no function of the client sends this request, so neither its argument nor "
        "its handler can be read",
        others=True),
    Row("idolTower", "queryTower", "1083/2", "uint32", {"queryTower": 0}, "unclear",
        "READ IN CODE: argument: no function of the client sends this request, so neither its argument nor "
        "its handler can be read"),
    Row("social", "queryUAndHSSummaryList", "1152/11", "social.Up_QueryUAndHSSummaryList",
        {"queryUAndHSSummaryList": {}}, "unclear",
        "READ IN CODE: argument: no function of the client sends this request, so neither its argument nor "
        "its handler can be read",
        others=True),
    Row("gm", "viewCrowdUser", "1138/133", "int64", {"viewCrowdUser": 0}, "unclear",
        "READ IN CODE: argument: no function of the client sends this request, so neither its argument nor "
        "its handler can be read (the module is the developers' own)"),
    Row("gm", "queryGlobalBtRecordRecommend", "1138/153", "uint32", {"queryGlobalBtRecordRecommend": 0}, "unclear",
        "READ IN CODE: argument: no function of the client sends this request, so neither its argument nor "
        "its handler can be read (the module is the developers' own)",
        others=True),
    Row("mail", "queryMails", "1001/2", "mail.Up_QueryMails", {"queryMails": {"ids": [1]}}, "unclear",
        "READ IN CODE: argument: ids of mails, from the reply to mail.openPanel or a push "
        "(MailController._query); the handler stores the mails (MailModel.AppendMails). The body's values "
        "only stand in for it",
        sender="MailNet.Query", args=([1],),
        digest="b78b0a9a0622732d", others=True, text=True),
    Row("homesteadDarkInvasion", "openPanel", "1005/1", "uint32", {"openPanel": 0}, "unclear",
        "READ IN CODE: argument: the homestead's id, from the map the player is on "
        "(HomesteadUtil.GetHomesteadIdByMapId); the handler stores (HomesteadDarkInvasionModel.InitData)",
        others=True),
    Row("homesteadDarkInvasion", "queryDarkInvasion", "1005/3", "homestead_dark_invasion.Up_QueryDarkInvasion",
        {"queryDarkInvasion": {"hsID": 1, "targetUID": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid and homestead, from the list of those who ask for help "
        "(HomesteadDarkInvasionPlayerHelpCell.OnClickGo); the handler stores the monsters. The body's values "
        "only stand in for it",
        sender="HomesteadDarkInvasionNet.QueryDarkInvasion", args=(1, 1),
        digest="31f15407c820debc", others=True),
    Row("cardDraw", "queryRecord", "1006/1", "uint32", {"queryRecord": 1}, "unclear",
        "READ IN CODE: argument: the id of a building of the homestead the player is in "
        "(HomesteadCardDrawController._onOpenCardDrawMainView); the handler stores the record "
        "(HomesteadCardDrawModel.SetRecordData). The body's values only stand in for it",
        sender="HomesteadCardDrawNet.ReqQueryRecord", args=({"buildingId": 1},),
        digest="7cba15185874c16c", others=True),
    Row("cardDraw", "queryFormulaInfo", "1006/5", "uint32", {"queryFormulaInfo": 1}, "unclear",
        "READ IN CODE: argument: the formula chosen in the view "
        "(HomesteadCardDrawCardGroupTipView._onConfirmDialogCheck); the caller goes on to save the cards by a "
        "request of its own. The body's values only stand in for it",
        sender="HomesteadCardDrawNet.ReqQueryFormulaInfo", args=(1,),
        digest="212b068f98815421"),
    Row("academyCup", "openPanel", "1011/11", "int64", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the cup's id, from the state of the academy world "
        "(AcademyWorldModel.ResolveBenchEntryState); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="AcademyCupProxy.ReqOpenPanel", args=(1,),
        digest="370ca2a437ce940c", others=True),
    Row("guild", "search", "1014/4", "string", {"search": "x"}, "unclear",
        "READ IN CODE: argument: a text the player types (GuildListView.OnSearchBtnClick); the handler only "
        "stores or hands the reply to its caller. The body's values only stand in for it",
        sender="GuildProxy.ReqSearchGuild", args=("x",),
        digest="c034154d537d49ba", others=True),
    Row("guild", "openMemberList", "1014/6", "int64", {"openMemberList": 1}, "unclear",
        "READ IN CODE: argument: the player's own guild id, from the login or guild data (GuildModel.gid), or "
        "another guild's; the handler stores the members (GuildModel.UpdateOpenMemberList), but some callers "
        "can go on to requests that change something. The body's values only stand in for it",
        sender="GuildProxy.ReqOpenGuildMemberList", args=(1,),
        digest="d012ad780212e880", others=True, text=True),
    Row("guild", "queryGuildSummaries", "1014/10", "guild.Up_QueryGuildSummaries",
        {"queryGuildSummaries": {"gids": [1]}}, "unclear",
        "READ IN CODE: argument: guild ids, the player's own or those of a list shown before "
        "(GuildProxy.ReqQueryGuildSummary); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="GuildProxy.ReqQueryGuildSummary", args=([1],),
        digest="36bda17d7087881d", others=True),
    Row("guild", "viewAutoBox", "1014/31", "guild.Up_ViewAutoBox", {"viewAutoBox": {"allocRule": 1}}, "unclear",
        "READ IN CODE: argument: the rule and the least contribution the president chooses in the view "
        "(GuildChestSettingView.OnPreviewBtnClicked); the handler stores the preview "
        "(GuildModel.UpdateChestListData). The body's values only stand in for it",
        sender="GuildProxy.ReqPreviewChest", args=(1,),
        digest="22c75fe4672aa96e", others=True),
    Row("profile", "queryRolesAndSvrIDs", "1017/11", "enumx.SvrLang", {"queryRolesAndSvrIDs": 1}, "unclear",
        "READ IN CODE: argument: the server language, from the client's language setting "
        "(LoginModel.GetSvrLang); the handler stores the account's roles. The body's values only stand in for "
        "it",
        sender="PlayerProxy.QueryRolesAndSvr", args=(1,),
        digest="cd873c409572a984"),
    Row("btrecord", "queryBtRecord", "1019/1", "string", {"queryBtRecord": "x"}, "unclear",
        "READ IN CODE: argument: the id of a battle, from a history or a record list "
        "(BattleRecordController.ReqBattleRecordData); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="BattleRecordProxy.ReqBattleRecordData", args=("x",),
        digest="8e868ae2ec3e9ecb", others=True),
    Row("btrecord", "queryLineup", "1019/5", "btrecord.Up_QueryLineup",
        {"queryLineup": {"btIDs": ["x"], "typ": 1}}, "unclear",
        "READ IN CODE: argument: a constant type and ids of battles, from the panel of the mode "
        "(BossChallengeRecordView.ShowBossInfo); the handler only stores or hands the reply to its caller. "
        "The body's values only stand in for it",
        sender="BattleRecordProxy.ReqChallengeRecord", args=(1, ["x"]),
        digest="7c565cb876e04a64", others=True),
    Row("btrecord", "queryLineups", "1019/6", "btrecord.Up_QueryLineups", {"queryLineups": {}}, "unclear",
        "READ IN CODE: argument: a constant type and battles, from the records of the view shown; the handler "
        "only stores or hands the reply to its caller",
        args=(1, [{"x": 1}]),
        others=True),
    Row("gymChallenge", "openPanel", "1025/1", "uint32", {"openPanel": 0}, "unclear",
        "READ IN CODE: argument: the ParamID the config Schedule holds for the running schedule "
        "(GymChallengeProxy.ReqGymChallengeOpenPanel); the handler stores "
        "(GymChallengeModel.UpdateGymChallengeOpenPanelData), and its caller opens the quest panel"),
    Row("dailyLogin", "openPanel", "1028/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the ParamID the config Schedule holds for the running schedule "
        "(DailyLoginModel.ReqOpenPanel); the handler only stores or hands the reply to its caller. The body's "
        "values only stand in for it",
        sender="DailyLoginProxy.ReqOpenPanel", args=(1,),
        digest="05d944d8f346408c"),
    Row("mine", "queryWaitAtk", "1029/1", "uint32", {"queryWaitAtk": 1}, "unclear",
        "READ IN CODE: argument: the id of a site on the map (MineModel.GetRuntimeObjectSiteID); the handler "
        "stores the site. The body's values only stand in for it",
        sender="MineNet.QueryWaitAttackSiteSimple", args=(1,),
        digest="bd3f740b7c600efe", others=True),
    Row("mine", "queryWaitAtkDetail", "1029/2", "uint32", {"queryWaitAtkDetail": 1}, "unclear",
        "READ IN CODE: argument: the id of a site on the map (MineModel.GetRuntimeObjectSiteID); the handler "
        "stores the site. The body's values only stand in for it",
        sender="MineNet.QueryWaitAttackSiteDetail", args=(1,),
        digest="10803d5b95335b9a", others=True),
    Row("mine", "queryAtk", "1029/6", "mine.Up_MineKey", {"queryAtk": {"mineID": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid and a site's id, from the reply to the mine's panel or an "
        "invitation (ActivityMineNode._checkAttackData); the handler stores the site "
        "(MineModel.SetAttackingSiteData). The body's values only stand in for it",
        sender="MineNet.QueryAttackingSite", args=(1, 1),
        digest="10e751c7df37f82e", others=True),
    Row("mine", "queryDef", "1029/9", "mine.Up_MineKey", {"queryDef": {"mineID": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid and a site's id, from the reply to the mine's panel or an "
        "invitation (ActivityMineNode._createDefendBanner); the handler stores the site "
        "(MineModel.SetDefendingSiteData). The body's values only stand in for it",
        sender="MineNet.QueryDefendingSite", args=(1, 1),
        digest="ab2c5103bfac9eaa", others=True),
    Row("localArena", "openPromotionPanel", "1032/11", "cs_common.Up_RankOpenPanel",
        {"openPromotionPanel": {}}, "unclear",
        "READ IN CODE: argument: the server's id, from the login (RankBoardModel.GetCurServerID), and the "
        "board's parameters; the handler hands the board to its caller",
        others=True),
    Row("localArena", "queryTopScore", "1032/12", "local_arena.Up_QueryTopScore", {"queryTopScore": {}}, "unclear",
        "READ IN CODE: argument: the server's id, from the login (RankBoardModel.GetCurServerID); the handler "
        "stores the count of the board (ArenaModel.SetTopScoreCnt)",
        others=True),
    Row("localArena", "queryTopScoreScroll", "1032/13", "local_arena.Up_QueryTopScoreScroll",
        {"queryTopScoreScroll": {}}, "unclear",
        "READ IN CODE: argument: the server's id, from the login (RankBoardModel.GetCurServerID), and the way "
        "the board is scrolled; the handler stores the count of the board (ArenaModel.SetTopScoreCnt)",
        others=True),
    Row("progressionBar", "queryProgress", "1037/1", "uint32", {"queryProgress": 0}, "unclear",
        "READ IN CODE: argument: the bar's id, from the harvest god's state "
        "(HarvestGodModel.GetProgressBarId); the handler stores (ProgressionBarModel.UpdateProgressBar)"),
    Row("galaxyFestival", "openPanel", "1038/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the festival's id, from the activity's node "
        "(ActivityGalaxyFestivalNode.SetData); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="GalaxyFestivalProxy.ReqOpenPanel", args=(1,),
        digest="2fb35582e5a8ff36"),
    Row("galaxyFestival", "openPanelPuzzle", "1038/10", "galaxy_festival.Up_OpenPanelPuzzle",
        {"openPanelPuzzle": {"id": 1, "roundID": 1}}, "unclear",
        "READ IN CODE: argument: the festival's id and round (GalaxyFestivalModel.GetPuzzleInfoByType); the "
        "handler fires OpenPuzzle, on which a puzzle begins. The body's values only stand in for it",
        sender="GalaxyFestivalProxy.ReqOpenPuzzle", args=(1, 1),
        digest="08db519e40176d0e", others=True, text=True),
    Row("harvestGod", "openPanel", "1041/1", "harvest_god.Up_OpenPanel", {"openPanel": {}}, "unclear",
        "READ IN CODE: argument: the bar's id and the uid of the player visited, from the harvest god's state "
        "(HarvestGodModel.GetProgressBarId, GetCurrentVisitUID); the handler stores "
        "(HarvestGodModel.UpdateOpenPanelData)",
        others=True),
    Row("harvestGod", "loadBossHp", "1041/3", "harvest_god.Up_LoadBossHp", {"loadBossHp": {}}, "unclear",
        "READ IN CODE: argument: the ids of the bosses, from the harvest god's state "
        "(HarvestGodModel.GetBossID); the handler stores (HarvestGodModel.UpdateBossesHp)"),
    Row("harvestGod", "openAchvPanel", "1041/6", "harvest_god.Up_OpenAchvPanel",
        {"openAchvPanel": {"progressionBarID": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: the bar's id and a player's uid "
        "(HarvestGodController.OpenHarvestGodAchievementView); the handler only stores or hands the reply to "
        "its caller. The body's values only stand in for it",
        sender="HarvestGodNet.ReqOpenAchvPanel", args=({"barID": 1, "uid": 1},),
        digest="90a196ca829f6d6e"),
    Row("friend", "searchUser", "1043/5", "string", {"searchUser": "x"}, "unclear",
        "READ IN CODE: argument: a text the player types (FriendSearchComponent.OnSearchBtnClick); the "
        "handler stores what was found (FriendModel.InitSearchData). The body's values only stand in for it",
        sender="FriendProxy.ReqSearchFriend", args=("x",),
        digest="d4470b230815ae33", others=True),
    Row("towerRaid", "openPanel", "1047/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the ParamID the config Schedule holds for the running schedule "
        "(TowerRaidController.ReqOpenPanel); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="TowerRaidNet.ReqOpenPanel", args=(1,),
        digest="2691bd2ee11593aa", others=True),
    Row("towerRaid", "query", "1047/3", "tower_raid.Up_Query", {"query": {"id": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: the uid of a member of the player's team and the raid's id "
        "(TowerRaidController.RefreshMaxFloor); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="TowerRaidNet.ReqQuery", args=(1, 1),
        digest="46bd3270ebae77f5"),
    Row("wishHub", "querySlot", "1049/4", "uint32", {"querySlot": 1}, "unclear",
        "READ IN CODE: argument: the WishHubID of the event's config (TycoonModel.GetWishHubID, "
        "DeckModel.GetWishHubID); the handler stores the wishes shared (WishHubModel.InitWishHubShareData). "
        "The body's values only stand in for it",
        sender="WishHubProxy.ReqShareData", args=(1,),
        digest="417e9e27eedae1fc", others=True),
    Row("wishHub", "queryHis", "1049/5", "uint32", {"queryHis": 1}, "unclear",
        "READ IN CODE: argument: the WishHubID of the event's config (TycoonModel.GetWishHubID, "
        "DeckModel.GetWishHubID); the handler stores the history (WishHubModel.InitWishHubRecordData). The "
        "body's values only stand in for it",
        sender="WishHubProxy.ReqWishHubRecordData", args=(1,),
        digest="b8c28e808cac71fd", others=True),
    Row("voidRent", "openHeroPanel", "1052/1", "uint32", {"openHeroPanel": 1}, "unclear",
        "READ IN CODE: argument: the hero chosen in the view (HeroRentController._openRentApplyView); the "
        "handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="HeroRentProxy.OpenHeroPanel", args=(1,),
        digest="9c69f6c63b46f33b", others=True),
    Row("expl", "queryTaskChosenStat", "1062/2", "uint32", {"queryTaskChosenStat": 1}, "unclear",
        "READ IN CODE: argument: a line of tasks, from the chapter shown "
        "(TaskModel.GetLineMuilTaskChosenInfo); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="TaskProxy.ReqLineMuilTaskChosenInfo", args=(1,),
        digest="f7180e7260956581"),
    Row("academyWorld", "openCrystalPanel", "1067/6", "uint32", {"openCrystalPanel": 0}, "unclear",
        "READ IN CODE: argument: the id of a crystal on the map "
        "(AcademyWorldController._openMapCrystalDetail); the handler stores the crystal "
        "(AcademyWorldModel.SetCrystalData)",
        others=True),
    Row("idleArena", "queryHeroStats", "1069/4", "uint32", {"queryHeroStats": 0}, "unclear",
        "READ IN CODE: argument: a rank level chosen in the view, once the panel is there "
        "(IdleArenaModel.GetSpanID); the handler stores (IdleArenaModel.ApplyHeroStats)"),
    Row("idleArena", "queryRecords", "1069/5", "idle_arena.Up_QueryRecords", {"queryRecords": {}}, "unclear",
        "READ IN CODE: argument: a battle group and a team, once the panel is there "
        "(IdleArenaModel.GetSpanID); the handler stores (IdleArenaModel.ApplyRecords)",
        others=True),
    Row("gachapon", "openPanel", "1072/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the id of the machine, from the running activity "
        "(GachaponUtils.GetGachaponIDByActivityID); the handler stores (GachaponModel.SetGachaponData). The "
        "body's values only stand in for it",
        sender="GachaponProxy.OpenPanel", args=(1,),
        digest="8af722440585c416"),
    Row("guide", "queryPlotChoiceIdx", "1074/7", "uint32", {"queryPlotChoiceIdx": 1}, "unclear",
        "READ IN CODE: argument: a choice of the plot shown (TaskHistoryPlotSelectionView.Awake); the handler "
        "stores how others chose. The body's values only stand in for it",
        sender="PlotModel.GetPlotChoiceIndexInfo", args=(1,),
        digest="8bd90c6295efd186"),
    Row("springFish", "queryUserSlot", "1075/5", "int64", {"queryUserSlot": 1}, "unclear",
        "READ IN CODE: argument: the uid of the owner of the homestead the player is in "
        "(FishModel.CreateSpringFishSlot); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="FishProxy.ReqQueryUserSlot", args=(1,),
        digest="12e1659677e32c4b", others=True),
    Row("fightPit", "queryOppo", "1078/1", "uint32", {"queryOppo": 1}, "unclear",
        "READ IN CODE: argument: the battle group the player chooses (FightPitController.EnterPrepare); the "
        "handler stores the opponent (FightPitModel.InitOppoData), and a battle's preparation begins. The "
        "body's values only stand in for it",
        sender="FightPitProxy.ReqGetOppoData", args=(1,),
        digest="fb579d457ec8369e", others=True),
    Row("graid", "openPathPanel", "1079/4", "uint32", {"openPathPanel": 1}, "unclear",
        "READ IN CODE: argument: a path of the raid's map (GVEUIController.OnGvePathClicked); the handler "
        "stores (GVEModel.UpdateOpenPathPanel). The body's values only stand in for it",
        sender="GVEProxy.ReqOpenPathPanel", args=(1,),
        digest="81b1ed04d6b684bc", others=True),
    Row("graid", "openBossDamageRecord", "1079/11", "graid.Up_OpenBossDamageRecord",
        {"openBossDamageRecord": {"gid": 1, "graidID": 1}}, "unclear",
        "READ IN CODE: argument: a guild's id and the raid's id, from the board shown "
        "(GVERankInfoView.UpdateMembersList); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="GVEProxy.ReqBossDamageRecord", args=(1, 1),
        digest="b602c17f28a30c4d", others=True),
    Row("playLab", "openPanel", "1080/1", "uint32", {"openPanel": 0}, "unclear",
        "READ IN CODE: argument: the ParamID the config Schedule holds for the running schedule "
        "(PlayLabProxy.ReqPlayLabOpenPanel); the handler stores (PlayLabModel.UpdatePlayLabOpenPanelData), "
        "and its caller opens the quest panel"),
    Row("championship", "queryRecord", "1081/3", "int64", {"queryRecord": 1}, "unclear",
        "READ IN CODE: argument: a player's uid, the player's own from the login "
        "(ChampionshipController.OpenHistoryView); the handler only stores or hands the reply to its caller. "
        "The body's values only stand in for it",
        sender="ChampionshipNet.ReqQueryRecord", args=(1,),
        digest="c26a53fd9a60f00b", others=True),
    Row("chat", "queryChatChannels", "1087/1", "chat.Up_QueryChatChannels",
        {"queryChatChannels": {"langs": [1]}}, "unclear",
        "READ IN CODE: argument: channel languages, from the client's language settings "
        "(ChatController._queryGlobalChannels); the caller stores the channels "
        "(ChatModel.InitGlobalChannels). The body's values only stand in for it",
        sender="ChatNet.QueryGlobalChannels", args=([1],),
        digest="b10a976878217b5c"),
    Row("guildExchange", "openPanel", "1088/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the exchange's id, from the running activity "
        "(GuildExchangeModel.GetGuildExchangeID); the handler stores "
        "(GuildExchangeModel.UpdateOpenPanelData), and a caller takes off a red dot. The body's values only "
        "stand in for it",
        sender="GuildExchangeProxy.ReqOpenPanel", args=(1,),
        digest="3dc67091a67bfb14", others=True),
    Row("sparring", "queryOppo", "1092/5", "int64", {"queryOppo": 1}, "unclear",
        "READ IN CODE: argument: the uid of the opponent chosen (SparringController.EnterPrepare); the "
        "handler stores the opponent (SparringModel.InitOppoData), and a battle's preparation begins. The "
        "body's values only stand in for it",
        sender="SparringProxy.ReqGetOppoData", args=(1,),
        digest="ff340c86f4c166bd", others=True),
    Row("achv", "openPanel", "1094/1", "achv.Up_OpenPanel", {"openPanel": {"groupID": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid, the player's own from the login, and a group of achievements "
        "(AchievementController.RequestGroupViewData); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="AchievementProxy.ReqOpenPanel", args=(1, 1),
        digest="a07891a4e6772fb7"),
    Row("iceBlock", "openPanel", "1095/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the ParamID the config Schedule holds for the running schedule "
        "(IceBlockNet.OpenPanel); the handler stores (IceBlockModel.InitData). The body's values only stand "
        "in for it",
        sender="IceBlockNet.OpenPanel", args=(1,),
        digest="042370e7944a4ae5"),
    Row("accessCode", "queryStats", "1097/1", "access_code.Up_QueryStats", {"queryStats": {"codes": ["x"]}}, "unclear",
        "READ IN CODE: argument: share codes, from the template shown "
        "(HomesteadTemplateManager.ReqShareCodeStats); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="AccessCode.ReqCodeStats", args=(["x"],),
        digest="6ff471039037879a"),
    Row("accessCode", "queryCode", "1097/2", "string", {"queryCode": "x"}, "unclear",
        "READ IN CODE: argument: a share code the player types (AccessCode.GetAccessCode); the handler only "
        "stores or hands the reply to its caller. The body's values only stand in for it",
        sender="AccessCode.GetCodeDetailByServer", args=("x",),
        digest="f68dec417b726cd2", others=True),
    Row("guildWar", "queryTeams", "1098/7", "guild_war.Up_QueryTeams", {"queryTeams": {}}, "unclear",
        "READ IN CODE: argument: players of the guild war's teams (GuildWarModel.CheckTeamUserQueryList) "
        "(GuildWarProxy sends under a field its constructor sets, which the probe cannot build without a UI, "
        "so no digest); the handler stores",
        others=True),
    Row("guildWar", "queryOtherGuild", "1098/12", "int64", {"queryOtherGuild": 0}, "unclear",
        "READ IN CODE: argument: the id of a guild on the war's map (GuildWarFortress.OnNodeClicked) "
        "(GuildWarProxy sends under a field its constructor sets, which the probe cannot build without a UI, "
        "so no digest); the handler only stores or hands the reply to its caller",
        others=True),
    Row("guildWar", "queryContrib", "1098/14", "guild_war.Up_QueryContrib", {"queryContrib": {}}, "unclear",
        "READ IN CODE: argument: a match, a round and a player of the board shown "
        "(RankBoardGuildWarMember.OnClickContrib) (GuildWarProxy sends under a field its constructor sets, "
        "which the probe cannot build without a UI, so no digest); the handler only stores or hands the reply "
        "to its caller",
        others=True),
    Row("guildWar", "openHistoryLive", "1098/16", "guild_war.Up_OpenHistory", {"openHistoryLive": {}}, "unclear",
        "READ IN CODE: argument: a match and a round chosen in the view "
        "(GuildWarLiveRecordView.OnRoundToggleChanged) (GuildWarProxy sends under a field its constructor "
        "sets, which the probe cannot build without a UI, so no digest); the handler stores "
        "(GuildWarModel.UpdateOpenPanelData) and may ask for the skirmish panel",
        others=True),
    Row("guildWar", "openHistoryRoundReport", "1098/18", "guild_war.Up_OpenHistory",
        {"openHistoryRoundReport": {}}, "unclear",
        "READ IN CODE: argument: a match and a round chosen in the view "
        "(GuildWarLiveRecordView.OnClickRoundSummary) (GuildWarProxy sends under a field its constructor "
        "sets, which the probe cannot build without a UI, so no digest); the handler stores"),
    Row("guildWar", "openHistoryMatchReport", "1098/19", "uint32", {"openHistoryMatchReport": 0}, "unclear",
        "READ IN CODE: argument: a match chosen in the view (GuildWarLiveRecordView.OnClickMatchRecord) "
        "(GuildWarProxy sends under a field its constructor sets, which the probe cannot build without a UI, "
        "so no digest); the handler stores"),
    Row("homesteadSocial", "queryHSSummaryList", "1104/10", "homestead_social.Up_QueryHSSummaryList",
        {"queryHSSummaryList": {"uids": [1]}}, "unclear",
        "READ IN CODE: argument: uids, the player's own or those of a list shown before "
        "(HomesteadSocialModel._reqHSSummaries); the handler only stores or hands the reply to its caller. "
        "The body's values only stand in for it",
        sender="HomesteadProxy.ReqQueryHSSummaryList", args=([1],),
        digest="9be2337839c1b05e", others=True),
    Row("homesteadSocial", "queryVisitRecords", "1104/12", "uint32", {"queryVisitRecords": 1}, "unclear",
        "READ IN CODE: argument: the homestead's id, from the map the player is on "
        "(HomesteadModel.RequestVisitData); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="HomesteadProxy.ReqVisitRecords", args=(1,),
        digest="3fd499b1208b0c42", others=True),
    Row("homesteadSocial", "queryHomesteadVisitors", "1104/13", "homestead_social.Up_HSSocialBase",
        {"queryHomesteadVisitors": {"hsID": 1, "targetUID": 1}}, "unclear",
        "READ IN CODE: argument: the uid and the homestead the player is in (ChatModel.GetHomesteadVisitors); "
        "the handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="HomesteadProxy.ReqHomesteadVisitors", args=(1, 1),
        digest="472d4c0c2cbd562b", others=True),
    Row("homesteadSocial", "queryAggregation", "1104/14", "homestead_social.Up_QueryAggregation",
        {"queryAggregation": {"base": {"hsID": 1, "targetUID": 1}, "scheduleID": 1}}, "unclear",
        "READ IN CODE: argument: the uid and the homestead the player is in, and a schedule "
        "(HomesteadController.OnCheckNewScheduleOpen); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="HomesteadProxy.ReqQueryAggregation", args=(1, 1, 1),
        digest="202dd6eb1e2bbd6c", others=True),
    Row("disaster", "queryUserInfo", "1109/4", "int64", {"queryUserInfo": 1}, "unclear",
        "READ IN CODE: argument: a player's uid, the player's own from the login (ed.showDisasterDamageTips); "
        "the handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="DisasterProxy.ReqUserDamageInfo", args=(1,),
        digest="2980ef22032fe94d"),
    Row("rank", "openPanel", "1112/1", "cs_common.Up_RankOpenPanel", {"openPanel": {}}, "unclear",
        "READ IN CODE: argument: the board, a constant of the view that opens it, and its parameters, most "
        "often the season or span of a panel's reply (RankProxy.ReqOpenRankBoard, "
        "RankBoardModel.GetSendParams); the handler only stores or hands the reply to its caller",
        others=True),
    Row("rank", "queryRankSummaryList", "1112/3", "rank.Up_QueryRankSummaryList",
        {"queryRankSummaryList": {"uids": [1]}}, "unclear",
        "READ IN CODE: argument: uids of the board shown (GVERankBoardView.RefreshTopAvatarSetData); the "
        "handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="RankProxy.ReqUSummeryList", args=([1],),
        digest="cc65c566ee143a68", others=True),
    Row("rank", "getTopUSummaries", "1112/4", "rank.Up_GetTopUSummaries",
        {"getTopUSummaries": {"params": [1], "topCnt": 1, "typ": 1}}, "unclear",
        "READ IN CODE: argument: the board, a constant of the view that opens it, and its parameters, most "
        "often the season or span of a panel's reply (IdleStageController.HanldeReqRankTop, "
        "ChampionshipMainView._refreshGambleRankHead); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="RankProxy.ReqGetTopUSummaries", args=(1, 1, None, [1]),
        digest="7ef3b5f53e7e00b4", others=True),
    Row("rank", "openMemberPanel", "1112/5", "cs_common.Up_RankOpenPanel",
        {"openMemberPanel": {"params": [1], "typ": 1}}, "unclear",
        "READ IN CODE: argument: the board, a constant of the view that opens it, and its parameters, most "
        "often the season or span of a panel's reply (RankProxy.ReqOpenMemberPanel); the handler hands the "
        "board to its caller; one caller, the guild boss's settlement, goes on to take a reward. The body's "
        "values only stand in for it",
        sender="RankProxy.ReqOpenMemberPanel", args=(1, [1]),
        digest="2c0b688d9a8dc967", others=True),
    Row("rank", "querySelf", "1112/6", "cs_common.Up_RankQuerySelf", {"querySelf": {}}, "unclear",
        "READ IN CODE: argument: the board, a constant of the view that opens it, and its parameters, most "
        "often the season or span of a panel's reply (ChampionshipRankRewardView._reqGuessRank); the handler "
        "only stores or hands the reply to its caller"),
    Row("gratitude", "queryRequest", "1115/2", "gratitude.Up_QueryRequest",
        {"queryRequest": {"requestID": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid and the id of a request, from a chat message "
        "(ChatRequestBoostCardMsgCell.OnClickBattleInfo); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="AidCardProxy.ReqQuery", args=(1, 1),
        digest="a68a6f8053685e2f"),
    Row("gratitude", "queryGratitudeEntry", "1115/3", "uint32", {"queryGratitudeEntry": 1}, "unclear",
        "READ IN CODE: argument: the id of a request, from a chat message "
        "(ChatRequestBoostCardMsgCell.OnClickReward); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="AidCardProxy.ReqRewardState", args=(1,),
        digest="1d5dda2bfc28eaa8"),
    Row("share_lineup", "queryLineup", "1116/2", "share_lineup.Up_QueryLineup",
        {"queryLineup": {"excludeHeroIDs": {}, "id": 1, "includeHeroIDs": {}, "orderByMatchDegree": False,
                         "pageID": 1, "type": 1}}, "unclear",
        "READ IN CODE: argument: a type and the id of a stage or boss, with filters and a page "
        "(ShareRankController._getShareRankList); the handler only stores or hands the reply to its caller. "
        "The body's values only stand in for it",
        sender="ShareRankNet.ReqShareRankList", args=(1, 1, None, None, 1, False),
        digest="c940734ac1829985", others=True),
    Row("share_lineup", "queryByUIDs", "1116/6", "share_lineup.Up_QueryByUIDs",
        {"queryByUIDs": {"id": 1, "type": 1, "uids": [1]}}, "unclear",
        "READ IN CODE: argument: a type, an id and uids (ShareRankController._queryShareListByUIDs); the "
        "handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="ShareRankNet.ReqQueryShareListByUIDs", args=(1, 1, [1]),
        digest="3eba1f2c801896f2", others=True),
    Row("dungeon", "query", "1117/3", "uint32", {"query": 1}, "unclear",
        "READ IN CODE: argument: the id of a dungeon, from the group's panel "
        "(DungeonModel.GetGroupCurrentDungeonID); the handler stores (DungeonModel.AddDungeonData). The "
        "body's values only stand in for it",
        sender="DungeonNet.QueryDungeon", args=(1,),
        digest="d5869cc08c616080", others=True),
    Row("megaBoss", "openPanel", "1118/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the id of a boss on the map (MegaBossModel.GetBossIdByMapObjectId); the "
        "handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="MegaBossProxy.ReqOpenMainView", args=(1,),
        digest="83d3526ea073a7dc", others=True),
    Row("megaBoss", "loadBossHp", "1118/3", "mega_boss.Up_LoadBossHp", {"loadBossHp": {"bossIDs": [1]}}, "unclear",
        "READ IN CODE: argument: the ids of the bosses alive on the map (MegaBossModel.UpdateHpTimer); the "
        "handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="MegaBossProxy.LoadBossHp", args=([1],),
        digest="73e3f5f7b35a0b85"),
    Row("bossRush", "openPanel", "1124/1", "uint32", {"openPanel": 0}, "unclear",
        "READ IN CODE: argument: the ParamID the config Schedule holds for the running schedule, or the span "
        "of an earlier reply (BossRushProxy.ReqBossRushOpenPanel, BossRushModel.GetBossRushSpanID); the "
        "handler stores (BossRushModel.UpdateBossRushOpenPanelData)",
        others=True),
    Row("firstPass", "openPanel", "1128/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the group of the board shown "
        "(RankBoardController.OnShowFirstPassRewardView); the handler stores "
        "(RankBoardFirstPassRewardModel.UpdateOpenPanelData). The body's values only stand in for it",
        sender="RankBoardFirstPassRewardProxy.ReqOpenPanel", args=(1,),
        digest="a71399caf617e050", others=True),
    Row("tycoon", "queryRevengeOppo", "1133/5", "tycoon.Up_QueryRevengeOppo",
        {"queryRevengeOppo": {"recordID": 1, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid and the id of a record, from the records or a chat message "
        "(TycoonRecordNode.OnClickGo); the handler fires TryBattle, with which a battle's preparation begins. "
        "The body's values only stand in for it",
        sender="TycoonNet.TryBattle", args=(1, 1),
        digest="3ac196a680a2907b", others=True),
    Row("tower", "queryTower", "1137/4", "tower.Up_QueryTower", {"queryTower": {"levels": [1], "typ": 1}}, "unclear",
        "READ IN CODE: argument: a tower and the floors around the highest one passed, from the reply to "
        "tower.openPanel (TowerModel.GetTowerFloorIDsByTowerType); the handler stores the floors "
        "(TowerModel.UpdateEnterTowerData). The body's values only stand in for it",
        sender="TowerProxy.ReqEnterTower", args=(1, [1]),
        digest="a5d9a373620f8a74", others=True),
    Row("hsMidAutumn", "query", "1140/2", "int64", {"query": 1}, "unclear",
        "READ IN CODE: argument: the uid of the owner of the homestead shown "
        "(HSMidAutumnModel.GetCurrentHSUID); the handler stores (HSMidAutumnModel.OnQueryResponse). The "
        "body's values only stand in for it",
        sender="HSMidAutumnNet.Query", args=(1,),
        digest="20208d106efe1315", others=True, text=True),
    Row("stage", "openFriendAndGuildPanel", "1143/5", "stage.Up_OpenFriendAndGuildPanel",
        {"openFriendAndGuildPanel": {"point": 1}}, "unclear",
        "READ IN CODE: argument: a stage shown in the view "
        "(StageChallengePlayerListView.ReqAchieveMemberList); the handler stores "
        "(StageModel.InitPointFriends). The body's values only stand in for it",
        sender="StageProxy.ReqStageOpenFriendsList", args=(1,),
        digest="2d8b51b27dfcf700", others=True),
    Row("stage", "openEndLessPanel", "1143/6", "stage.Up_OpenEndLessPanel",
        {"openEndLessPanel": {"phase": 1, "season": 1}}, "unclear",
        "READ IN CODE: argument: the season type and the phase of the season "
        "(ActivityStageEndlessNode.UpdateSvrData, IdleUtils.GetSeasonPhase); the handler stores "
        "(StageModel.SetStageEndlessInfo). The body's values only stand in for it",
        sender="StageProxy.ReqOpenEndLessPanel", args=(None, 1, 1),
        digest="6a893cbd4949751a", others=True),
    Row("boost", "queryBattles", "1145/2", "msg.BoostKey", {"queryBattles": {"id": 0, "type": 1}}, "unclear",
        "READ IN CODE: argument: the type and the id of a boost, from the view that asks for help "
        "(BoostModel.ReqQueryBoost); the handler only stores or hands the reply to its caller. The body's "
        "values only stand in for it",
        sender="BoostProxy.ReqQueryBoost", args=(0, 1),
        digest="0c77a10687c15f5a"),
    Row("boost", "queryUserInfo", "1145/5", "boost.Up_QueryUserInfo",
        {"queryUserInfo": {"key": {"type": 1, "id": 1}, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid and the key of a boost, from a request for help "
        "(BoostController.DoEnterPrepare); the handler only stores or hands the reply to its caller. The "
        "body's values only stand in for it",
        sender="BoostProxy.ReqQueryUserInfo", args=(1, {"type": 1, "id": 1}),
        digest="7c4a7c919d667b45", others=True),
    Row("boost", "queryStageRecords", "1145/9", "boost.Up_QueryStageRecords",
        {"queryStageRecords": {"params": [{"type": 1, "fromID": 1}]}}, "unclear",
        "READ IN CODE: argument: the two lines of stages and the player's highest stage in each "
        "(BoostModel.ReqStageRecords); the caller sorts the records. The body's values only stand in for it",
        sender="BoostProxy.ReqStageRecords", args=([1], [1]),
        digest="aebb518b110c760e", others=True),
    Row("boost", "queryParam", "1145/10", "boost.Up_QueryParam",
        {"queryParam": {"key": {"type": 1, "id": 0}, "uid": 1}}, "unclear",
        "READ IN CODE: argument: a player's uid, with a constant type "
        "(BoostController.OnOpenStageBoostBattleInfo); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="BoostProxy.ReqQueryParam", args=(1, 1, 0),
        digest="058a6eaa1942b615"),
    Row("social", "openUserDetailPanel", "1152/1", "int64", {"openUserDetailPanel": 1}, "unclear",
        "READ IN CODE: argument: a player's uid (PlayerController.OpenPlayerCardView); the handler fires "
        "OnQueryUserInfo; whether the other player sees the visit the code does not say. The body's values "
        "only stand in for it",
        sender="PlayerProxy.ReqQueryUserInfo", args=(1,),
        digest="c77934f6d9f6637c", others=True, text=True),
    Row("social", "queryUSummaryList", "1152/2", "social.Up_QueryUSummaryList",
        {"queryUSummaryList": {"uids": [1]}}, "unclear",
        "READ IN CODE: argument: uids of a list shown before (UserModel._reqUsers); the handler stores the "
        "players (UserModel.ReceiveUsers). The body's values only stand in for it",
        sender="PlayerProxy.ReqUser", args=([1],),
        digest="3f2c5eced9c9aa92", others=True),
    Row("msgBoard", "queryMessages", "1154/1", "msg_board.Up_QueryMessage",
        {"queryMessages": {"pageSize": 20, "typ": {"hsUid": 1}}}, "unclear",
        "READ IN CODE: argument: a board and the owner of the homestead, with a page "
        "(MsgBoardModel.RequestMsgBoardMessage); the handler only stores or hands the reply to its caller. "
        "The body's values only stand in for it",
        sender="MsgBoardProxy.ReqMessages", args=(1, 1, 20),
        digest="97385bb86fb495c1", text=True),
    Row("msgBoard", "queryTopic", "1154/2", "msg_board.TopicType", {"queryTopic": {"hsUid": 1}}, "unclear",
        "READ IN CODE: argument: a board and the owner of the homestead (MsgBoardModel.RequestMsgBoardInfo); "
        "the handler only stores or hands the reply to its caller. The body's values only stand in for it",
        sender="MsgBoardProxy.ReqTopic", args=(1, False, 1),
        digest="50e60224ae5b7289", text=True),
    Row("homestead", "query", "1157/3", "uint32", {"query": 1}, "unclear",
        "READ IN CODE: argument: the homestead the player enters (HomesteadController.OnEnterHomeStead); the "
        "caller loads the homestead with it. The body's values only stand in for it",
        sender="HomesteadProxy.QueryEntities", args=(1,),
        digest="876317d173564445", others=True),
    Row("battlePass", "openPanel", "1159/1", "uint32", {"openPanel": 1}, "unclear",
        "READ IN CODE: argument: the pass with the highest priority among the running ones "
        "(BattlePassManager.Load); the handler stores (BattlePassModel.UpdateOpenPanelData). The body's "
        "values only stand in for it",
        sender="BattlePassProxy.ReqEnterBattlePass", args=(1,),
        digest="44da7cfd06f30d59"),
    Row("miniStory", "openPanel", "1160/1", "mini_story.Up_OpenPanel", {"openPanel": {"groupID": 1}}, "unclear",
        "READ IN CODE: argument: the group of a story, from the activity that shows it "
        "(MiniStoryEntrance.ReqOpenPanel); the handler stores (MiniStoryModel.UpdateData). The body's values "
        "only stand in for it",
        sender="MiniStoryNet.OpenPanel", args=(1,),
        digest="1ef4b916c24b96a0"),
    Row("gridArena", "queryRecordDetail", "1162/12", "uint32", {"queryRecordDetail": 1}, "unclear",
        "READ IN CODE: argument: the number of a tour, from the reply to gridArena.queryRecords or a "
        "settlement (GridArenaController.OpenSettleView); the handler only stores or hands the reply to its "
        "caller. The body's values only stand in for it",
        sender="GridArenaProxy.ReqQueryRecordDetail", args=(1,),
        digest="d3fa774a89d4ecb5", others=True),
)
# For a module that builds rows of its own from these when it is imported: made here, so that a test that swaps `ROWS`
# for a few rows cannot change what that module gets.
BY_KEY = {r.key: r for r in ROWS}


def _type(f):
    return f.message_type.full_name if f.message_type else \
        f.enum_type.full_name if f.enum_type else _SCALARS.get(f.type, f"type {f.type}")


_SCALARS = {1: "double", 2: "float", 3: "int64", 4: "uint64", 5: "int32", 6: "fixed64", 7: "fixed32", 8: "bool",
            9: "string", 12: "bytes", 13: "uint32", 15: "sfixed32", 16: "sfixed64", 17: "sint32", 18: "sint64"}


def universe(pool):
    """{(module, action): Request} of every request the schemas know."""
    replies = {f.name: f.message_type for f in pool.FindMessageTypeByName("cs.Dn").fields if f.message_type}
    out = {}
    for mod in pool.FindMessageTypeByName("cs.Up").oneofs_by_name["req"].fields:
        reply = replies.get(mod.name)
        for act in mod.message_type.fields:
            back = reply.fields_by_name.get(act.name) if reply else None
            out[mod.name, act.name] = Request(mod.name, act.name, f"{mod.number}/{act.number}", _type(act),
                                              _type(back) if back else "")
    return out


def candidates(uni):
    return {k: r for k, r in uni.items() if CANDIDATE.match(r.action)}


def gates(pool):
    """The names a row's gate may use."""
    return frozenset(v.name for e in ("enumx.Module", "enumx.ScheduleType")
                     for v in pool.FindEnumTypeByName(e).values if v.number)


def _tag(row):
    m = TAG.match(row.evidence)
    return m[1] if m else ""


def classify(uni, pool, rows):
    """{key: (class of CLASSES, evidence tag)} of every request: its row's kind, else the class rules."""
    from tools.snapshot import reward_types
    kinds = {r.key: (r.kind, r.why or _tag(r)) for r in rows}
    out = {}
    for key, r in uni.items():
        if key in kinds:
            out[key] = kinds[key]
        elif r.module == DEVELOPERS:
            out[key] = "never", "developers"
        elif CANDIDATE.match(r.action):   # a person reads these, whatever the reply holds
            out[key] = "not classified", ""
        elif r.reply in ("", EMPTY):
            out[key] = "no data", "schema"
        elif reward_types(pool, r.reply):
            out[key] = "changes", "schema"
        else:
            out[key] = "not classified", ""
    return out


def validate(rows, uni, gate_names, readings=(), sourced=()):
    """[Problem] of the rows against the schemas; the client code is `drift`'s. `readings`: the keys of rows from a
    readings module, the only ones that may be for a request without a read verb. `sourced`: the keys of rows that a source feeds; the
    source gives an argument set only when its state holds, so such a row may have no gate of its own."""
    out, seen = [], Counter(r.key for r in rows)
    for key, n in seen.items():
        if n > 1:
            out.append(Problem(key, "invalid", f"{n} rows"))
    for r in rows:
        def bad(why, kind="invalid", key=r.key):
            out.append(Problem(key, kind, why))
        if r.kind not in KINDS:
            bad(f"kind {r.kind!r}")
        if not r.evidence:
            bad("no evidence")
        elif r.kind == "changes" and _tag(r) not in ("READ IN CODE", "ASSUMED"):
            bad("the evidence of a changes row starts with READ IN CODE or ASSUMED")
        elif r.kind == "read-only" and _tag(r) not in ("READ IN CODE", "MEASURED"):
            bad("the evidence of a read-only row starts with READ IN CODE or MEASURED")
        if r.kind == "never" and r.why not in NEVER_WHY:
            bad(f"never with why {r.why!r}")
        if r.kind != "never" and r.why:
            bad(f"why {r.why!r} on a {r.kind} row")
        if not isinstance(r.body, dict) or list(r.body) != [r.action]:
            bad("the body's only key must be the action")
        if r.kind == "read-only":
            for name in ("sender", "gate", "digest"):
                if not getattr(r, name) and not (name == "gate" and r.key in sourced):
                    bad(f"read-only without {name}")
        for g in r.gate:
            if g == ALWAYS:
                if len(r.gate) > 1 or not VIEW.search(r.evidence):
                    bad("the gate Always stands alone, on a row whose evidence names the view it opens from")
            elif g not in gate_names:
                bad(f"no gate {g}")
        req = uni.get(r.key)
        if req is None:
            bad("no such module" if all(m != r.module for m, _ in uni) else "no such action")
            continue
        if not CANDIDATE.match(r.action) and r.key not in readings:
            bad("not a candidate (no read verb)")
        if req.id != r.id:
            bad(f"ID {r.id}, the schemas say {req.id}")
        if req.request != r.request:
            bad(f"request type {r.request}, the schemas say {req.request}", "stale")
    return out


def drift(rows, probe):
    """[Problem] ("stale") of the rows whose client code no longer does what the row says. A row without a sender
    (never a read-only one, `validate`) has nothing to compare."""
    from gamelab.client.probe import ProbeError
    from gamelab.sim import host
    out = []
    for r in rows:
        if not r.sender:
            continue
        try:
            if r.prime:
                host.trusted(probe.lua, r.prime)
            sent = probe.emit(r.sender, r.args)
            if len(sent) != 1 or sent[0].how == "Notify" or (sent[0].module, sent[0].body) != (r.module, r.body):
                out.append(Problem(r.key, "stale", f"{r.sender} sends something else"))
            digest = probe.digest((r.sender, *r.code))
            if digest != r.digest:
                out.append(Problem(r.key, "stale", f"digest {r.digest or 'none'}, the pack's code gives {digest}"))
        except ProbeError as e:
            out.append(Problem(r.key, "stale", str(e)))
    return out


def summary(rows, uni, problems):
    """The count line. A row counts once, as its kind, whether or not it is stale."""
    cand = candidates(uni)
    kinds = Counter({r.key: r.kind for r in rows if r.key in cand}.values())
    n, stale = sum(kinds.values()), len({p.key for p in problems if p.kind == "stale"})
    return (f"candidates {len(cand)}; reviewed {n} (read-only {kinds['read-only']}, changes {kinds['changes']}, "
            f"unclear {kinds['unclear']}); not reviewed {len(cand) - n}; stale {stale}")
