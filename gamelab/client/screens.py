"""The read requests the client can send, and which of them were reviewed from its code (OPT-72).

Why: a full account snapshot opens every screen whose request only reads. No message says "this only reads": an empty
body is no proof (`gem.recycle` takes `msg.Empty`), nor is the name `openPanel` (a panel may hand something over once).
So the requests are listed by the schema (`universe`) and each one is sent only when a person has read its client code
and written it down here (`ROWS`). A candidate without a row is "not reviewed", and is not sent.

- **Universe**: every member of `cs.Up`'s oneof `req` times every member of its `Up_Union` (READ IN CODE, igame.pbe).
- **Candidate**: a request whose name starts with a read verb (`CANDIDATE`).
- **Row**: one reviewed candidate. `kind` is `read-only` (sent when a view opens or refreshes, no argument that names a
  thing to take, a handler that only stores or fires a view event, no reward, cost or one-time report), `changes`, or
  `unclear` with the reason in `evidence`. `gate` names what must be open: `enumx.Module` values
  (`ed.UnlockController:CheckModuleUnlocked`) or an `enumx.ScheduleType` value. `others`: the reply holds other
  players' data, their names included. `text`: it holds messages players wrote.
- **Digest**: `gamelab.client.probe.Probe.digest` over the sender and the functions in `code`. A row whose sender, body,
  request type or digest is no longer the pack's is stale (`drift`, `validate`) and is not sent: read it again.
  `code` names every function of the module that a handler calls and that stores or could send. Not covered: the
  client's shared framework (views, toasts, red dots, the player, schedule and unlock models), a controller
  that the probe's client has under no field of `ed` (the evidence names it), and the values of upvalues, so a changed
  local function or table that a covered function only refers to does not make a row stale.

Evidence names functions of WORK/decompiled (hot-update 1463096), and lines where the first rows have them. "Handler" is
the function the client gives to `ed.Rpc:Send`, inside the sender or in the caller named, with all it calls. What it asks
for next counts too: a request that takes or sets something makes the row `unclear`, one that opens another panel is
that panel's own row.
"""
import re
from collections import Counter
from typing import NamedTuple

KINDS = ("read-only", "changes", "unclear")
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
        "The reply has a weeklyReport, which the server may hand over once (ASSUMED; the reason `ArenaSession` stops on "
        "one). READ IN CODE: sender hu_game_module2.lua 64304-64356; gate at hu_game_module2.lua 65680",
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
        digest="8f82228ac6e5c9c8"),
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
        "its own (RewardHubManager.TryGetReward)",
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
)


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


def validate(rows, uni, gate_names):
    """[Problem] of the rows against the schemas; the client code is `drift`'s."""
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
        if not isinstance(r.body, dict) or list(r.body) != [r.action]:
            bad("the body's only key must be the action")
        if r.kind == "read-only":
            for name in ("sender", "gate", "digest"):
                if not getattr(r, name):
                    bad(f"read-only without {name}")
        for g in r.gate:
            if g not in gate_names:
                bad(f"no gate {g}")
        req = uni.get(r.key)
        if req is None:
            bad("no such module" if all(m != r.module for m, _ in uni) else "no such action")
            continue
        if not CANDIDATE.match(r.action):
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
    out = []
    for r in rows:
        if not r.sender:
            continue
        try:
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
