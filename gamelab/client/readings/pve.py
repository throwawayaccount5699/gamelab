"""Batch `pve` (OPT-77): stages, towers, bosses, dungeons and the map's raids.

Read in WORK/decompiled (hot-update 1463096). "Sent alone" means that the client's caller goes on to the request named, and
that no caller runs here: only the request itself reaches the server. No push and no exit request belongs to a panel that is
`read-only` here; where a module has one (`crisisIncident.exitRange`, `vacuityBoss.quitRoom`), it pairs with the
request that enters.
"""
from gamelab.client.readings import Args, Source
from gamelab.client.screens import Row


def _open(name, prime=""):
    """One argument set per open schedule of that type: its ParamID. With `prime`, the sender reads it from a field."""
    def expand(ctx):
        ids = sorted({r["ParamID"] for r in ctx.schedules(name)})
        return [Args(() if prime else (i,), label=f"{name} {i}", prime=prime.format(i, uid=ctx.uid)) for i in ids]
    return expand


def _activity(name):
    """The same for a sender that takes the `Activity` row and looks the schedule up itself."""
    def expand(ctx):
        open_ids = {r["ID"]: r["ParamID"] for r in ctx.schedules(name)}
        return [Args((i,), label=f"{name} {open_ids[r['ScheduleID']]}") for i, r in sorted(ctx.table("Activity").items())
                if r.get("ScheduleID") in open_ids]
    return expand


BELOW, ABOVE = 3, 5   # READ IN CODE: the floors the client asks for around the next one (upvalues of both models)


def _tower_floors(ctx):
    out, config = [], ctx.table("TowerFloor")
    for reply in ctx.replies(("tower", "openPanel")):
        season = config.get(reply.seasonType, {})
        for entry in reply.towerEntries:
            floors, passed = season.get(entry.tower.typ, {}), entry.tower.level
            top = min(max(floors, default=0), passed + 1)
            # shortcut: a condition other than "true" needs the client to evaluate it, so such a floor is left out
            ask = [n for n in range(max(1, top - BELOW), min(max(floors, default=0), top + ABOVE) + 1)
                   if n <= passed or floors[n]["UnlockCondition"] == "true"]
            if entry.isOpen and ask:
                out.append(Args((entry.tower.typ, ask), label=f"tower {entry.tower.typ} floors {ask[0]}-{ask[-1]}"))
    return out


def _abyss_floors(ctx):
    out, last = [], max(ctx.table("Abyss"), default=0)
    for reply in ctx.replies(("abyss", "openPanel")):
        top = min(last, reply.abyssLevel.passedLevel + 1)
        # shortcut: the client goes on to five floors above, as far as its own unlock rule says; that rule is not run here
        ask = list(range(max(1, top - BELOW), top + 1))
        if ask and top:
            out.append(Args((ask,), label=f"abyss floors {ask[0]}-{ask[-1]}"))
    return out


def _raid_members(ctx):
    return [Args((m.uid, reply.towerRaid.id), label=f"member {i} of the raid team")
            for reply in ctx.replies(("towerRaid", "openPanel")) for i, m in enumerate(reply.team.members, 1)]


def _mega_bosses(ctx):
    ids = sorted({r["ParamID"] for r in ctx.schedules("MegaBoss")})
    return [Args((ids,), label=f"{len(ids)} bosses")] if ids else []


def _harvest(prime, args=lambda bar, uid: ()):
    def expand(ctx):
        client = ctx.enum("ScheduleClientType")["ScheduleClientType_HarvestGod"]
        bars = sorted({r["ParamID"] for r in ctx.schedules("ProgressionBar") if r.get("ScheduleClientType") == client})
        out = []
        for bar in bars:
            boss = ctx.table("HarvestGodMiscS")[ctx.table("ProgressionBar")[bar]["TypeParam"]]["BossID"]
            out.append(Args(args(bar, ctx.uid), label=f"bar {bar}", prime=prime.format(bar=bar, boss=boss, uid=ctx.uid)))
        return out
    return expand


def _dungeon_groups(ctx):
    config = ctx.table("Dungeon")
    groups = sorted({config[i]["Group"] for i in ctx.login.user.dungeon.enteredDgIDs if i in config})
    return [Args((g,), label=f"dungeon group {g}") for g in groups]


def _dungeons(ctx):
    return [Args((i,), label=f"dungeon {i}")
            for i in sorted({r.curId for r in ctx.replies(("dungeon", "openPanel")) if r.curId})]


def _stages(ctx):
    points = {c.point for r in ctx.replies(("stage", "openPanel")) for c in r.pointCnts if c.cnt}
    return [Args((p,), label=f"stage {p}") for p in sorted(points, reverse=True)]


def _endless(ctx):
    out = [Args((None, 1, 0), label="endless season 1")] if ctx.schedules("StageEndless") else []
    phases = ctx.table("SeasonPhase")
    for season in sorted({s.season for s in ctx.login.user.stages if s.season != 1}):
        now = [n for n, r in phases.get(season, {}).items() if r["OpenTs"] <= ctx.now <= r["CloseTs"]]
        out += [Args((None, season, n), label=f"season {season} phase {n}") for n in now[:1]]
    return out


HARVEST = ('local m = ed.Mvc.GetProxy(ed.HarvestGodNet).model; m.progressBarId = {bar}; m.currentVisitUID = {uid}')
HARVEST_HP = ('ed.Rpc.GetState = function() return ed.NetworkState.Opened end; '
              'ed.Mvc.GetProxy(ed.HarvestGodNet).model.bossId = {boss}')

SOURCES = (
    Source(("tower", "queryTower"), "floors", "reply", "tower.openPanel's towers and levels, and TowerFloor.UnlockCondition; "
           "the window is TowerModel.GetTowerFloorIDsByTowerType's", 8, 20, _tower_floors, needs=(("tower", "openPanel"),)),
    Source(("abyss", "queryLevel"), "floors", "reply", "abyss.openPanel's abyssLevel.passedLevel and the rows of Abyss; the "
           "window is AbyssModel.GetAbyssFloorIDs's", 1, 20, _abyss_floors, needs=(("abyss", "openPanel"),)),
    Source(("stage", "openEndLessPanel"), "seasons", "login", "user.stages' seasons and the phase that SeasonPhase.OpenTs and "
           "CloseTs give for the server's time (SeasonModel.GetSeasonPhase); season Mn has no phase and is sent with 0", 4,
           20, _endless),
    Source(("stage", "openFriendAndGuildPanel"), "stages", "reply", "the stages stage.openPanel counts a friend or guild "
           "member on (pointCnts)", 20, 20, _stages, needs=(("stage", "openPanel"),)),
    Source(("towerRaid", "openPanel"), "raids", "config", "Schedule.ParamID of the open schedules", 4, 0, _open("TowerRaid")),
    Source(("towerRaid", "query"), "members", "reply", "the uids of the team and the raid's id in towerRaid.openPanel", 8, 20,
           _raid_members, needs=(("towerRaid", "openPanel"),)),
    Source(("megaBoss", "openPanel"), "bosses", "config", "Schedule.ParamID of the open schedules: MegaBossModel.InitBossData "
           "finds a boss's schedule by it", 30, 0, _open("MegaBoss")),
    Source(("megaBoss", "loadBossHp"), "bosses", "config", "the same bosses, all in one request as the client sends them", 1,
           0, _mega_bosses),
    Source(("bossRush", "openPanel"), "spans", "config", "Schedule.ParamID of the open schedules; the sender reads it from "
           "its model", 4, 0, _open("BossRush", "ed.Mvc.GetProxy(ed.BossRushProxy).model.bossRushSpanID = {0}")),
    Source(("gymChallenge", "openPanel"), "activities", "config", "Activity.ScheduleID of the open schedules", 4, 0,
           _activity("GymChallenge")),
    Source(("playLab", "openPanel"), "activities", "config", "Activity.ScheduleID of the open schedules", 4, 0,
           _activity("PlayLab")),
    Source(("iceBlock", "openPanel"), "spans", "config", "Schedule.ParamID of the open schedules", 4, 0, _open("IceBlock")),
    Source(("miniStory", "openPanel"), "groups", "config", "Schedule.ParamID of the open schedules is the group's id: 12 of 12 "
           "groups whose schedule has this type", 8, 20, _open("MiniStory")),
    Source(("harvestGod", "openPanel"), "bars", "config", "Schedule.ParamID of the open harvest god schedule "
           "(HarvestGodModel.InitScheduleData), with the player's own uid", 2, 0, _harvest(HARVEST)),
    Source(("harvestGod", "loadBossHp"), "bosses", "config", "HarvestGodMiscS.BossID of the open bar "
           "(HarvestGodModel.InitHarvestGodData)", 2, 0, _harvest(HARVEST_HP)),
    Source(("harvestGod", "openAchvPanel"), "bars", "config", "the open bar and the player's own uid", 2, 0,
           _harvest("", lambda bar, uid: ({"barID": bar, "uid": uid},))),
    Source(("crisisIncident", "openPanel"), "incident", "config", "the incident belongs to the harvest god's schedule "
           "(HarvestGodMiscS.IncidentID); the client sends the same body after every reconnect", 1, 0,
           _harvest("", lambda bar, uid: (None, True))),
    Source(("disaster", "queryUserInfo"), "own", "login", "the player's own uid (DisasterController.OnShowSelfDamageInfo)", 1,
           0, lambda ctx: [Args((ctx.uid,), label="own damage")]),
    Source(("dungeon", "openPanel"), "groups", "login", "user.dungeon.enteredDgIDs and Dungeon.Group: a group the player has "
           "been in", 14, 0, _dungeon_groups),
    Source(("dungeon", "query"), "current", "reply", "curId of dungeon.openPanel (DungeonModel.GetGroupCurrentDungeonID)", 14, 0,
           _dungeons, needs=(("dungeon", "openPanel"),)),
    Source(("vacuityBoss", "openPanel"), "room", "login", "sent only while a match for the fight runs "
           "(BaseGameplayLogic.StartMatch); no login or panel says so", 0, 0, lambda ctx: []),
)

ROWS = (
    Row("tower", "queryTower", "1137/4", "tower.Up_QueryTower", {"queryTower": {"typ": 1, "levels": [1]}}, "read-only",
        "READ IN CODE: sent when TowerMainView opens and for floors it lacks (TowerController.OnShowTowerMain, "
        "TowerModel.UpdateNewTowerFloors); the handler stores the floors and selects the tower "
        "(TowerModel.UpdateEnterTowerData), the reply holds floors and their best players",
        sender="TowerProxy.ReqEnterTower", args=(1, [1]), gate=("Module_Tower",),
        code=("TowerModel.UpdateEnterTowerData", "TowerModel.SetSelectedTowerType", "TowerModel.LoadSelectedTower"),
        digest="564c68372f999f93", others=True),
    Row("abyss", "openPanel", "1158/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: sent alone: the handler stores the level and the rank and goes on to take off the mark of a "
        "new event by a request of its own (AbyssModel.UpdateAbyssOpenPanelData, RedDotNet.RemoveFlag)",
        sender="AbyssProxy.ReqAbyssOpenPanel", gate=("ScheduleType_Abyss",),
        code=("AbyssModel.UpdateAbyssOpenPanelData",), digest="916ffd1cc4307198", others=True),
    Row("abyss", "queryLevel", "1158/4", "abyss.Up_QueryLevel", {"queryLevel": {"levels": [1]}}, "read-only",
        "READ IN CODE: sent alone: the handler stores the floors with their best players and goes on to take off the "
        "mark of a new event (AbyssModel.UpdateEnterAbyssData, RedDotNet.RemoveFlag); sent when AbyssMainView opens "
        "(AbyssController.OnShowAbyssMain)",
        sender="AbyssProxy.ReqEnterAbyss", args=([1],), gate=("ScheduleType_Abyss",),
        code=("AbyssModel.UpdateEnterAbyssData", "AbyssModel.RefreshMaxLevel"), digest="0c4e7edd62ab3053", others=True),
    Row("stage", "openEndLessPanel", "1143/6", "stage.Up_OpenEndLessPanel", {"openEndLessPanel": {"season": 1, "phase":
        0}}, "read-only",
        "READ IN CODE: sent when IdleStageView and the event page open (IdleStageView.UpdateTrigger, "
        "ActivityStageEndlessNode.UpdateSvrData, IdleStageController.OnOpenStageEndlessPanel); the handler stores the "
        "first clears, the rewards already taken and the own rank (StageModel.SetStageEndlessInfo)",
        sender="StageProxy.ReqOpenEndLessPanel", args=(None, 1, 0), gate=("Module_Stage",),
        code=("StageModel.SetStageEndlessInfo", "StageModel.UpdateEndlessSelfRankInfo"), digest="32650747108a5a65",
        others=True),
    Row("stage", "openFriendAndGuildPanel", "1143/5", "stage.Up_OpenFriendAndGuildPanel", {"openFriendAndGuildPanel":
        {"point": 1}}, "read-only",
        "READ IN CODE: sent when the list of players on a stage opens "
        "(StageChallengePlayerListView.ReqAchieveMemberList); the handler stores the players "
        "(StageModel.InitPointFriends)",
        sender="StageProxy.ReqStageOpenFriendsList", args=(1,), gate=("Module_Stage",),
        code=("StageModel.InitPointFriends",), digest="73fb0a4e6cd03f0e", others=True),
    Row("towerRaid", "openPanel", "1047/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the handler hands the raid to its caller, which stores it (TowerRaidController.ReqOpenPanel); "
        "the reply holds the floor reached, the rewards already taken and the team, no reward. Joining and leaving "
        "are requests of the module team",
        sender="TowerRaidNet.ReqOpenPanel", args=(1,), gate=("ScheduleType_TowerRaid",), code=("TowerRaidNet._send",),
        digest="e52d934f734225aa", others=True),
    Row("towerRaid", "query", "1047/3", "tower_raid.Up_Query", {"query": {"id": 1, "uid": 1}}, "read-only",
        "READ IN CODE: the handler hands the highest floor of one player to its caller "
        "(TowerRaidController.RefreshMaxFloor); the reply is the raid and that floor",
        sender="TowerRaidNet.ReqQuery", args=(1, 1), gate=("ScheduleType_TowerRaid",), code=("TowerRaidNet._send",),
        digest="37c2378c9e883346"),
    Row("megaBoss", "openPanel", "1118/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: sent alone: MegaBossManager.Load stores the boss, the ranks and the attempts left "
        "(MegaBossModel.OnOpenPanel); the board goes on to take the reward of a dead boss by a request of its own "
        "when it is closed (MegaBossModel.ReceiveBossReward)",
        sender="MegaBossProxy.ReqOpenMainView", args=(1,), gate=("Module_MegaBoss",),
        code=("MegaBossModel.OnOpenPanel",), digest="ddaa6bab7dba26d0", others=True),
    Row("megaBoss", "loadBossHp", "1118/3", "mega_boss.Up_LoadBossHp", {"loadBossHp": {"bossIDs": [1]}}, "read-only",
        "READ IN CODE: asked on a timer for the bosses alive (MegaBossModel.UpdateHpTimer); the handler stores each "
        "boss's health",
        sender="MegaBossProxy.LoadBossHp", args=([1],), gate=("Module_MegaBoss",),
        code=("MegaBossModel.UpdateHpTimer",), digest="f2ab7a1fe80fa7b7"),
    Row("bossRush", "openPanel", "1124/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: sent when the event opens (BossRushManager.Load); the handler stores the damages, ranks, "
        "rewards already taken and battle ids (BossRushModel.UpdateBossRushOpenPanelData). The sender takes the span "
        "from its model, else from the running schedule",
        sender="BossRushProxy.ReqBossRushOpenPanel", gate=("ScheduleType_BossRush",),
        code=("BossRushModel.UpdateBossRushOpenPanelData", "BossRushModel.GetBossRushSpanID",
        "BossRushModel.UpdateBoostData"), digest="5c2d74d3622a9853", others=True,
        prime="ed.Mvc.GetProxy(ed.BossRushProxy).model.bossRushSpanID = 1"),
    Row("bossRace", "openPanel", "1040/1", "msg.Empty", {"openPanel": {}}, "changes",
        "READ IN CODE: the server deletes the mark BossRace_WeeklyEntry by itself (RedDotFlag.FlagDelType 2), and does so "
        "with this reply (MEASURED: extra.override.flag.rmFlags in 3 of 25 stored replies). The handler only stores "
        "(BossRaceModel.SetOpenPanelData); both callers go on to take a waiting rank reward by a request of its own "
        "(BossRaceController.TryShowLastSettlePopup, RewardHubManager.TryGetReward)",
        sender="BossRaceProxy.ReqOpenPanel", gate=("ScheduleType_BossRace",), code=("BossRaceController.EnterBossRace",
        "BossRaceController.RefreshOpenPanel", "BossRaceController.TryShowEnterPopups",
        "BossRaceController.TryShowLastSettlePopup", "BossRaceController.TryShowWeeklyExchangePopup",
        "BossRaceModel.SetOpenPanelData", "BossRaceModel.RebuildKilledBossIDMap",
        "BossRaceModel.RefreshEntranceRedDot"), digest="d295bc482f2126e6"),
    Row("gymChallenge", "openPanel", "1025/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: sent alone: the handler stores the stages (GymChallengeModel.UpdateGymChallengeOpenPanelData) "
        "and the caller goes on to open the quest panel (ActivityGymChallengeNode.SetData, "
        "RequestOpenMilestonePanel). The argument is the activity, whose schedule gives the ParamID that is sent",
        sender="GymChallengeProxy.ReqGymChallengeOpenPanel", args=(112,), gate=("ScheduleType_GymChallenge",),
        code=("GymChallengeModel.UpdateGymChallengeOpenPanelData",), digest="a5ec49eeef11ce75"),
    Row("playLab", "openPanel", "1080/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: sent alone: the handler stores the groups (PlayLabModel.UpdatePlayLabOpenPanelData) and the "
        "caller goes on to open the quest panel (ActivityPlayLabNode.SetData, RequestOpenMilestonePanel). The "
        "argument is the activity, whose schedule gives the ParamID that is sent",
        sender="PlayLabProxy.ReqPlayLabOpenPanel", args=(155,), gate=("ScheduleType_PlayLab",),
        code=("PlayLabModel.UpdatePlayLabOpenPanelData",), digest="64420c6f4f09e1b3"),
    Row("iceBlock", "openPanel", "1095/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the handler stores the cells (IceBlockModel.InitData) and works out which rows are open; a "
        "reward is taken by recvFinishReward",
        sender="IceBlockNet.OpenPanel", args=(1,), gate=("ScheduleType_IceBlock",), code=("IceBlockModel.InitData",
        "IceBlockModel.UpdateRewardState"), digest="aafcd8f5dcec2232"),
    Row("miniStory", "openPanel", "1160/1", "mini_story.Up_OpenPanel", {"openPanel": {"groupID": 1}}, "read-only",
        "READ IN CODE: sent when the story's entrance is shown (MiniStoryEntrance.ReqOpenPanel); the handler stores "
        "the node reached (MiniStoryModel.UpdateData)",
        sender="MiniStoryNet.OpenPanel", args=(1,), gate=("ScheduleType_MiniStory",), code=("MiniStoryNet._send",
        "MiniStoryModel.UpdateData"), digest="79ff7180850894c3"),
    Row("harvestGod", "openPanel", "1041/1", "harvest_god.Up_OpenPanel", {"openPanel": {"progressionBarID": 1, "uid":
        1}}, "read-only",
        "READ IN CODE: the handler stores the ranks, damages and records (HarvestGodModel.UpdateOpenPanelData). The "
        "bar and the uid come from the model; without a visit the uid is the player's own "
        "(HarvestGodModel.GetCurrentVisitUID)",
        sender="HarvestGodNet.ReqOpenPanel", gate=("ScheduleType_ProgressionBar",), code=("HarvestGodNet._send",
        "HarvestGodModel.UpdateOpenPanelData", "HarvestGodModel.GetProgressBarId",
        "HarvestGodModel.GetCurrentVisitUID"), digest="72720c7f417ddab3", others=True,
        prime="local m = ed.Mvc.GetProxy(ed.HarvestGodNet).model; m.progressBarId = 1; m.currentVisitUID = 1"),
    Row("harvestGod", "loadBossHp", "1041/3", "harvest_god.Up_LoadBossHp", {"loadBossHp": {"bossIDs": [1]}},
        "read-only",
        "READ IN CODE: asked on a timer while the boss is alive (HarvestGodController._tryReqHp); the handler stores "
        "the boss's health (HarvestGodModel.UpdateBossesHp)",
        sender="HarvestGodNet.LoadBossHp", gate=("ScheduleType_ProgressionBar",), code=("HarvestGodModel.GetBossID",
        "HarvestGodModel.UpdateBossesHp"), digest="f9712fbc3521b727",
        prime="ed.Rpc.GetState = function() return ed.NetworkState.Opened end; "
              "ed.Mvc.GetProxy(ed.HarvestGodNet).model.bossId = 1"),
    Row("harvestGod", "openAchvPanel", "1041/6", "harvest_god.Up_OpenAchvPanel", {"openAchvPanel": {"progressionBarID":
        1, "uid": 1}}, "read-only",
        "READ IN CODE: the handler hands the best damage and the contribution to its caller "
        "(HarvestGodController.OpenHarvestGodAchievementView)",
        sender="HarvestGodNet.ReqOpenAchvPanel", args=({"barID": 1, "uid": 1},), gate=("ScheduleType_ProgressionBar",),
        code=("HarvestGodNet._send",), digest="dd0ffb0e7755565a"),
    Row("crisisIncident", "openPanel", "1015/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: sent alone: the handler stores the incident and builds its places on the map, and the map "
        "logic may go on to enterRange (CrisisIncidentProxy.OpenPanel, CrisisIncidentManager._handleEnterRange); "
        "exitRange belongs to enterRange, not to this. Sent after every reconnect without a condition "
        "(CrisisIncidentManager.OnReconnect)",
        sender="CrisisIncidentProxy.OpenPanel", args=(None, True), gate=("ScheduleType_ProgressionBar",),
        code=("CrisisIncidentProxy._sendMsg", "CrisisIncidentModel.CheckAndGetIncidentData",
        "CrisisIncidentModel.TryCreateIncidentData", "CrisisIncidentManager.TryCreateRangesEntities",
        "CrisisIncidentManager.CheckIncidentState", "CrisisIncidentManager.ChangeIncidentState",
        "CrisisIncidentManager._handleEndIncident", "CrisisIncidentManager._checkAgent"), digest="492b992f0f678097"),
    Row("disaster", "queryUserInfo", "1109/4", "int64", {"queryUserInfo": 1}, "read-only",
        "READ IN CODE: the handler hands the damages of one player to the tips "
        "(DisasterRankTips.showDisasterDamageTips)",
        sender="DisasterProxy.ReqUserDamageInfo", args=(1,), gate=("ScheduleType_Disaster",), digest="2980ef22032fe94d"),
    Row("dungeon", "openPanel", "1117/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the argument is a dungeon group; the handler stores teams, ratings and the dungeon in progress "
        "(DungeonModel.AddOpenPanelData). Sent when DungeonListView opens (DungeonController.OpenListView)",
        sender="DungeonNet.OpenPanel", args=(1,), code=("DungeonNet._send", "DungeonModel.AddOpenPanelData"),
        digest="6cac6c9c8b09b858", others=True),
    Row("dungeon", "query", "1117/3", "uint32", {"query": 1}, "read-only",
        "READ IN CODE: the handler stores the dungeon in progress (DungeonModel.AddDungeonData, DungeonData.Update); "
        "entering is a request of its own (DungeonNet.EnterDungeon)",
        sender="DungeonNet.QueryDungeon", args=(1,), code=("DungeonNet._send", "DungeonModel.AddDungeonData",
        "DungeonData.Update"), digest="5915f58889a07236", others=True),
    Row("hunt", "openPanel", "1035/1", "msg.Empty", {"openPanel": {}}, "changes",
        "ASSUMED: the module is deprecated, and no reply to it was seen. "
        "READ IN CODE: sent alone: the handler only calls its caller back, which goes on to take or give up a waiting "
        "reward by requests of their own (HuntController.TryEnterHunt, OpenRewardConfirmTips); the reply holds the "
        "team and which rewards were taken",
        sender="HuntNet.ReqOpenPanel", gate=("Module_Deprecated_Hunt",), code=("HuntNet._send",),
        digest="09031632697c5c77", others=True),
    Row("vacuityBoss", "openPanel", "1020/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the caller stores the room's number (VacuityMatchEditor.OnOpenPanel); the reply is the room, "
        "quitRoom belongs to enterRoom. Sent while a match for the fight runs",
        sender="VacuityProxy.ReqOpenPanel", digest="b8d08bbf79d0ff67", others=True),
    Row("idolTower", "queryTower", "1083/2", "uint32", {"queryTower": 0}, "never",
        "READ IN CODE: no function of the client's Lua sends it: \"queryTower\" is only in the sender of the module "
        "tower",
        why="no sender"),
    Row("impulse", "queryImpulse", "1101/1", "msg.Empty", {"queryImpulse": {}}, "never",
        "READ IN CODE: no function of the client's Lua names or sends it",
        why="no sender"),
    Row("lraid", "detectObject", "1073/30", "cs_mapx.Up_DetectObject", {"detectObject": {}}, "never",
        "READ IN CODE: no function of the client's Lua holds its name, alone or in a \"module.action\" path "
        "(MapxProxy.GetUpField)",
        why="no sender"),
    Row("land", "detectObject", "1135/120", "cs_mapx.Up_DetectObject", {"detectObject": {}}, "never",
        "READ IN CODE: no function of the client's Lua holds its name, alone or in a \"module.action\" path "
        "(MapxProxy.GetUpField)",
        why="no sender"),
    Row("eliteChallenge", "endBattle", "1012/2", "cs_common.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: the report of a battle the client has just played, with its output "
        "(EliteChallengeNet.ReqEndBattle); the server settles the battle by it",
        why="session state"),
    Row("maze", "endBattle", "1013/6", "cs_common.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: the report of a battle the client has just played, with its output "
        "(MazeProxy.ReqMazeEndBattle); the server settles the battle by it",
        why="session state"),
    Row("gymChallenge", "endBattle", "1025/3", "cs_common.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: the report of a battle the client has just played, with its output "
        "(GymChallengeProxy.ReqGymChallengeEndBattle); the server settles the battle by it",
        why="session state"),
    Row("stage", "endBattle", "1143/3", "cs_common.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: the report of a battle the client has just played, with its output "
        "(StageProxy.ReqStageEndBattle); the server settles the battle by it",
        why="session state"),
    Row("lraid", "endNpcBattle", "1073/26", "cs_mapx.Up_EndNpcBattle", {"endNpcBattle": {}}, "never",
        "READ IN CODE: the report of a battle with a character of the map (RaidProxy.ReqMonsterNpcEndBattle, "
        "MapxProxy.ReqMonsterNpcEndBattle)",
        why="session state"),
    Row("land", "endNpcBattle", "1135/117", "cs_mapx.Up_EndNpcBattle", {"endNpcBattle": {}}, "never",
        "READ IN CODE: the report of a battle with a character of the map (ObjectProxy.ReqMonsterNpcEndBattle, "
        "MapxProxy.ReqMonsterNpcEndBattle)",
        why="session state"),
    Row("vacuityBoss", "doAction", "1020/4", "vacuity_boss.DoAction", {"doAction": {}}, "never",
        "READ IN CODE: reports an action inside the running fight (VacuityProxy.ReqDoAction, "
        "VacuityMatchEditor.ReqDoAction)",
        why="session state"),
    Row("vacuityBoss", "playerDamage", "1020/6", "int64", {"playerDamage": 0}, "never",
        "READ IN CODE: reports the damage the player took or dealt inside the running fight, without a handler "
        "(VacuityProxy.ReqPlayerDamage)",
        why="session state"),
    Row("vacuityBoss", "queryFinalData", "1020/5", "int64", {"queryFinalData": 0}, "never",
        "READ IN CODE: the argument is the room of the running fight, sent when the player leaves it "
        "(VacuityMatchEditor.OnReqExit); no room exists outside a fight",
        why="session state", others=True),
    Row("araid", "syncCountdown", "1130/29", "cs_mapx.Up_SyncCountdown", {"syncCountdown": {}}, "never",
        "READ IN CODE: reports how much time has passed on the countdowns of the dungeon the player is in, and the "
        "handler takes over the objects' new state (DungeonCountdownProvider.ReqSyncCountdown)",
        why="session state"),
    Row("dungeon", "vacuityBossSetStamina", "1117/8", "dungeon.Up_VacuityBossSetStamina", {"vacuityBossSetStamina": {}},
        "never",
        "READ IN CODE: reports a team's stamina from inside the dungeon's fight (DungeonNet.VacuityBossSyncStamina)",
        why="session state"),
    Row("crisisIncident", "enterRange", "1015/2", "uint32", {"enterRange": 0}, "changes",
        "READ IN CODE: enters a place of the incident: the server gives the player their own monsters and state "
        "(CrisisIncidentManager._handleEnterRange, SetUCrisisIncident), and exitRange ends it"),
    Row("crisisIncident", "autoBattle", "1015/4", "cs_common.Up_AutoBattle", {"autoBattle": {}}, "changes",
        "READ IN CODE: plays a battle against a monster of the incident (CrisisIncidentProxy.ReqAutoBattle)"),
    Row("crisisIncident", "autoShareBattle", "1015/5", "cs_common.Up_AutoBattle", {"autoShareBattle": {}}, "changes",
        "READ IN CODE: plays a battle against the shared monster of the incident "
        "(CrisisIncidentProxy.ReqAutoShareBattle)"),
    Row("crisisIncident", "refreshEntities", "1015/10", "uint32", {"refreshEntities": 0}, "changes",
        "READ IN CODE: has the server set new monsters for the player: the handler replaces the player's incident "
        "state and creates the monsters (CrisisIncidentAgent.ReqRefreshMonster)"),
    Row("vacuityBoss", "enterRoom", "1020/2", "vacuity_boss.Up_EnterRoom", {"enterRoom": {}}, "changes",
        "READ IN CODE: enters or makes a room for the fight (VacuityMatchEditor.OnStartLogic); quitRoom ends it"),
    Row("dungeon", "create", "1117/2", "dungeon.Up_Create", {"create": {}}, "changes",
        "READ IN CODE: starts a dungeon with the teams given (DungeonNet.CreateDungeon, DungeonModel.AddEnteredID)"),
    Row("dungeon", "enter", "1117/4", "uint32", {"enter": 0}, "changes",
        "READ IN CODE: enters the dungeon (DungeonNet.EnterDungeon)"),
    Row("dungeon", "finish", "1117/5", "uint32", {"finish": 0}, "changes",
        "READ IN CODE: ends the dungeon (DungeonNet.FinishDungeon, DungeonModel.OnDungeonFinished)"),
    Row("dungeon", "useStaminaPotion", "1117/7", "uint32", {"useStaminaPotion": 0}, "changes",
        "READ IN CODE: uses a potion: the handler stores the stamina and the potion's attempts left "
        "(DungeonNet.UseStaminaPotion)"),
    Row("dungeon", "moveCutStamina", "1117/9", "uint32", {"moveCutStamina": 0}, "changes",
        "READ IN CODE: takes stamina from a team for its steps (DungeonNet.ReqMoveCutStamina)"),
    Row("bossRush", "autoBattle", "1124/4", "cs_common.Up_AutoBattle", {"autoBattle": {}}, "changes",
        "READ IN CODE: plays a battle of the event (BossRushProxy.ReqBossRushAutoBattle)"),
    Row("hraid", "move", "1055/1", "cs_mapx.Up_Move", {"move": {}}, "changes",
        "READ IN CODE: moves the player on the map: the steps made since the last one (MoveLogic.Sync, "
        "HRaidObjectLayer.OnMoveSync, MapxProxy.SendMove)"),
    Row("hraid", "finishRace", "1055/13", "cs_mapx.Up_FinishRace", {"finishRace": {}}, "changes",
        "READ IN CODE: finishes the race on the map: the handler takes over the objects' new state "
        "(HRaidProxy.ReqRunnerControlSuccess)"),
    Row("hraid", "bpReset", "1055/14", "cs_mapx.Up_BpReset", {"bpReset": {}}, "changes",
        "READ IN CODE: sets a group of the map's objects back (HRaidProxy.ReqResetBpRangeObj, "
        "MapxProxy.ReqResetBpRangeObj)"),
    Row("hraid", "transport", "1055/16", "cs_mapx.Up_Transport", {"transport": {}}, "changes",
        "READ IN CODE: moves the player to a transport point (HRaidProxy.ReqTransport, MapxProxy.ReqTransport)"),
    Row("hraid", "activateTransport", "1055/17", "cs_mapx.Up_ActivateTransport", {"activateTransport": {}}, "changes",
        "READ IN CODE: switches a transport tower on (HRaidProxy.ReqActivateTransport, "
        "MapxProxy.ReqActivateTransport)"),
    Row("hraid", "exit", "1055/20", "cs_mapx.Up_Exit", {"exit": {}}, "changes",
        "READ IN CODE: leaves the raid (HRaidProxy.ReqExit)"),
    Row("lraid", "move", "1073/1", "cs_mapx.Up_Move", {"move": {}}, "changes",
        "READ IN CODE: moves the player on the map: the steps made since the last one (MoveLogic.Sync, "
        "RaidObjectLayer.OnMoveSync, MapxProxy.SendMove)"),
    Row("lraid", "finishRace", "1073/15", "cs_mapx.Up_FinishRace", {"finishRace": {}}, "changes",
        "READ IN CODE: finishes the race on the map: the handler takes over the objects' new state "
        "(RaidProxy.ReqRunnerControlSuccess)"),
    Row("lraid", "bpReset", "1073/18", "cs_mapx.Up_BpReset", {"bpReset": {}}, "changes",
        "READ IN CODE: sets a group of the map's objects back (RaidProxy.ReqResetBpRangeObj, "
        "MapxProxy.ReqResetBpRangeObj)"),
    Row("lraid", "transport", "1073/23", "cs_mapx.Up_Transport", {"transport": {}}, "changes",
        "READ IN CODE: moves the player to a transport point (RaidProxy.ReqTransport, MapxProxy.ReqTransport)"),
    Row("lraid", "activateTransport", "1073/24", "cs_mapx.Up_ActivateTransport", {"activateTransport": {}}, "changes",
        "READ IN CODE: switches a transport tower on (RaidProxy.ReqActivateTransport, MapxProxy.ReqActivateTransport)"),
    Row("lraid", "exit", "1073/9", "cs_mapx.Up_Exit", {"exit": {}}, "changes",
        "READ IN CODE: leaves the raid (RaidProxy.ReqExitRaid)"),
    Row("araid", "move", "1130/1", "cs_mapx.Up_Move", {"move": {}}, "changes",
        "READ IN CODE: moves the player on the map: the steps made since the last one (MoveLogic.Sync, "
        "ARaidObjectLayer.OnMoveSync, MapxProxy.SendMove)"),
    Row("araid", "finishRace", "1130/15", "cs_mapx.Up_FinishRace", {"finishRace": {}}, "changes",
        "READ IN CODE: finishes the race on the map: the handler takes over the objects' new state "
        "(ARaidProxy.ReqRunnerControlSuccess)"),
    Row("araid", "bpReset", "1130/18", "cs_mapx.Up_BpReset", {"bpReset": {}}, "changes",
        "READ IN CODE: sets a group of the map's objects back (ARaidProxy.ReqResetBpRangeObj, "
        "MapxProxy.ReqResetBpRangeObj)"),
    Row("araid", "transport", "1130/24", "cs_mapx.Up_Transport", {"transport": {}}, "changes",
        "READ IN CODE: moves the player to a transport point (ARaidProxy.ReqTransport, MapxProxy.ReqTransport)"),
    Row("araid", "activateTransport", "1130/25", "cs_mapx.Up_ActivateTransport", {"activateTransport": {}}, "changes",
        "READ IN CODE: switches a transport tower on (ARaidProxy.ReqActivateTransport, "
        "MapxProxy.ReqActivateTransport)"),
    Row("araid", "exit", "1130/9", "cs_mapx.Up_Exit", {"exit": {}}, "changes",
        "READ IN CODE: leaves the raid (ARaidProxy.ReqExitRaid)"),
    Row("land", "move", "1135/1", "cs_mapx.Up_Move", {"move": {}}, "changes",
        "READ IN CODE: moves the player on the map: the steps made since the last one (MoveLogic.Sync, "
        "LandObjectLayer.OnMoveSync, MapxProxy.SendMove)"),
    Row("land", "finishRace", "1135/111", "cs_mapx.Up_FinishRace", {"finishRace": {}}, "changes",
        "READ IN CODE: finishes the race on the map: the handler takes over the objects' new state "
        "(ObjectProxy.ReqRunnerControlSuccess)"),
    Row("land", "bpReset", "1135/13", "cs_mapx.Up_BpReset", {"bpReset": {}}, "changes",
        "READ IN CODE: sets a group of the map's objects back (ObjectProxy.ReqResetBpRangeObj, "
        "MapxProxy.ReqResetBpRangeObj)"),
    Row("land", "transport", "1135/103", "cs_mapx.Up_Transport", {"transport": {}}, "changes",
        "READ IN CODE: moves the player to a transport point (ObjectProxy.ReqTransport, MapxProxy.ReqTransport)"),
    Row("land", "activateTransport", "1135/104", "cs_mapx.Up_ActivateTransport", {"activateTransport": {}}, "changes",
        "READ IN CODE: switches a transport tower on (ObjectProxy.ReqActivateTransport, "
        "MapxProxy.ReqActivateTransport)"),
    Row("lraid", "backMap", "1073/29", "cs_mapx.Up_BackMap", {"backMap": {}}, "changes",
        "READ IN CODE: moves the player to another map (SlgManager.ChangeMapWithMapID, MapxProxy.ReqBackMap)"),
    Row("land", "backMap", "1135/119", "cs_mapx.Up_BackMap", {"backMap": {}}, "changes",
        "READ IN CODE: moves the player to another map (SlgManager.ChangeMapWithMapID, MapxProxy.ReqBackMap)"),
)
