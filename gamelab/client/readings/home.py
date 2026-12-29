"""Batch `home` (OPT-77): the homestead, the events on it, the mine, and the event screens with an id of their own.

Read in WORK/decompiled (hot-update 1463096). "Sent alone" is used as in batch `pve`.

**The player's own homesteads come from the login** (`user.homestead.hsEconomy`: the id and the buildings of each). The client
asks for one before it goes there (HomesteadController.OnCheckHomesteadData, called by OnEnterHomeStead ahead of
`homestead.enter`), so the player need not be on its map. What the client asks only for the homestead he stands in, or only
for somebody else's, is not sent.
"""
from gamelab.client.readings import Args, Source
from gamelab.client.readings.pve import _harvest, _open
from gamelab.client.screens import Row

SITES = 10           # the mine's sites on the map
REVENGES = 5         # the last robberies whose robber is asked for

# The bar's sender sends nothing before the connection is open; the invasion's takes the homestead from the map shown.
OPENED = "ed.Rpc.GetState = function() return ed.NetworkState.Opened end"
ON_MAP = "ed.MapplayManager.GetCurrentMapplay = function() return {GetMapId = function() return %d end} end"

SUMMARY, INVASION = ("homesteadSocial", "queryHSSummaryList"), ("homesteadDarkInvasion", "openPanel")


def _own(ctx):
    return ctx.login.user.homestead.hsEconomy


def _with_building(ctx, kind):
    """The own homesteads with a building of that type (HomesteadModel._getBuildingDatas reads the same economy data)."""
    number = ctx.enum("HSBuildingType")["HSBuildingType_" + kind]
    ids = {i for i, r in ctx.table("HomesteadBuilding").items() if r["HSBuildingType"] == number}
    return [h.id for h in _own(ctx) if any(b.buildID in ids for b in h.econBuildings)]


def _homesteads(ctx):
    return [Args((h.id,), label=f"homestead {h.id}") for h in _own(ctx)]


def _visited(ctx):
    return [Args((i,), label=f"homestead {i}") for i in _with_building(ctx, "MsgBoard")]


def _music(ctx):
    return [Args((), label="music")] if _with_building(ctx, "MusicPlayer") else []


def _summary(ctx):
    return [Args(([ctx.uid],), label="own homesteads")] if _own(ctx) else []


def _invasions(ctx):
    config = ctx.table("Homestead")
    ids = sorted({s.hsID for r in ctx.replies(SUMMARY) for h in r.hsSummaries if h.uid == ctx.uid
                  for s in h.hsSocialList if s.darkInvasionState})
    return [Args((), label=f"homestead {i}", prime=ON_MAP % config[i]["MapID"]) for i in ids if i in config]


def _helped(ctx):
    return [Args((), label="own call for help")] if any(
        r.darkInvasion.requestHelp.requestCnt > 0 for r in ctx.replies(INVASION)) else []


def _histories(ctx):
    return [Args(([h.code],), label=f"template {n}") for n, h in enumerate(ctx.login.user.homestead.templateHistories, 1)]


def _unknown_sites(ctx):
    atk = ctx.login.user.mine.atk
    known = {s.siteID for s in atk.sites}
    return [Args((i,), label=f"site {i}") for i in atk.siteIDs if i not in known] if ctx.schedules("Mine") else []


def _sites(ctx):
    return [Args((i,), label=f"site {i}") for i in ctx.login.user.mine.atk.siteIDs] if ctx.schedules("Mine") else []


def _mine_team(side, field):
    def expand(ctx):
        key = getattr(getattr(ctx.login.user.mine, side), field)
        return [Args((key.uid, key.id), label="own site")] if key.id > 0 and ctx.schedules("Mine") else []
    return expand


def _wishes(ctx):
    out = []
    for name in ("Tycoon", "Deck"):
        config = ctx.table(name)
        ids = {config[r["ParamID"]]["WishHubID"] for r in ctx.schedules(name) if r["ParamID"] in config}
        out += [Args((i,), (f"ScheduleType_{name}",), f"{name} {i}") for i in sorted(ids) if i]
    return out


def _tides(ctx):
    config = ctx.table("SpringFish")
    spans = sorted({r["ParamID"] for r in ctx.schedules("SpringFish")} & set(config))
    items = [v for s in spans for k, v in sorted(config[s]["TypeItem"].items()) if k % 2 == 0]   # pairs: the kind, its item
    return [Args((i,), label=f"tide {n}") for n, i in enumerate(dict.fromkeys(items), 1)]


def _own_player(name):
    return lambda ctx: [Args((ctx.uid,), label="own")] if ctx.schedules(name) and _own(ctx) else []


def _passes(ctx):
    return [Args((p.id,), label=f"pass {p.id}") for p in ctx.login.user.battlePasses]


def _revenges(ctx):
    config = ctx.table("Tycoon")
    days = [config[r["ParamID"]]["RecordExpireDays"] for r in ctx.schedules("Tycoon") if r["ParamID"] in config]
    since = ctx.now - max(days, default=0) * 86400
    fights = [r for p in ctx.replies(("tycoon", "queryRecords")) for r in p.selfRecords
              if r.beRobbed.oppoUID and not r.beRobbed.hasRevenged and r.ts > since]
    return [Args((ctx.uid, r.id), label=f"robbery {n}")
            for n, r in enumerate(sorted(fights, key=lambda r: r.ts, reverse=True), 1)]


def _none(ctx):
    return []


SOURCES = (
    Source(("homestead", "query"), "own", "login", "user.homestead.hsEconomy: id", 4, 20, _homesteads),
    Source(SUMMARY, "own", "login", "the player's uid (HomesteadSocialModel.GetMyHSSummary), when he has a homestead", 1, 20,
           _summary),
    Source(("homesteadSocial", "queryVisitRecords"), "own", "login", "user.homestead.hsEconomy: the homesteads with a message "
           "board (HomesteadController.OnEnterHomeStead asks under that condition); HomesteadBuilding.HSBuildingType", 4, 20,
           _visited),
    Source(("musicPlayer", "openPanel"), "placed", "login", "user.homestead.hsEconomy: a music player stands in a homestead "
           "(MusicPlayerModel.isMusicPlayerBuildingPlaced)", 1, 20, _music),
    Source(("homesteadTemplate", "refreshSelfHis"), "own", "login", "user.homestead.templateHistories: code", 10, 20,
           _histories),
    Source(INVASION, "own", "reply", "queryHSSummaryList: hsSocialList with a darkInvasionState; Homestead.MapID", 4, 20,
           _invasions, needs=(SUMMARY,)),
    Source(("homesteadDarkInvasion", "queryCurHelpedRecords"), "called", "reply", "openPanel: requestHelp.requestCnt "
           "(HomesteadDarkInvasionModel.IsSelfInHelp)", 1, 20, _helped, needs=(INVASION,)),
    Source(("homesteadDarkInvasion", "queryDarkInvasion"), "calls for help", "reply", "another player's homestead, from his "
           "call for help or a visit; the own one comes with openPanel", 0, None, _none),
    Source(("homesteadSocial", "queryHomesteadVisitors"), "the homestead shown", "reply", "sent by a complaint about a visitor "
           "(AccusationConfirmView.GetHomesteadVisitors), from inside the homestead alone", 0, None, _none),
    Source(("homesteadSocial", "queryAggregation"), "the homestead shown", "reply", "sent when a schedule opens while the "
           "player is in the homestead; homestead.query holds the same hsAggregation", 0, None, _none),
    Source(("dailyLogin", "openPanel"), "logins", "config", "Schedule.ParamID of the open schedules", 8, 20,
           _open("DailyLogin")),
    Source(("galaxyFestival", "openPanel"), "festival", "config", "Schedule.ParamID of the open schedules", 2, 20,
           _open("GalaxyFestival")),
    Source(("exchange", "openPanel"), "exchanges", "config", "Schedule.ParamID of the open schedules", 10, 20,
           _open("Exchange")),
    Source(("gachapon", "openPanel"), "machines", "config", "Schedule.ParamID of the open schedules", 2, 20,
           _open("Gachapon")),
    Source(("battlePass", "openPanel"), "passes", "login", "user.battlePasses: id (BattlePassModel.InitBPLoginData)", 8, 20,
           _passes),
    Source(("progressionBar", "queryProgress"), "bars", "config", "the open harvest god's bar, as in batch pve", 2, 0,
           _harvest(OPENED, lambda bar, uid: (bar,))),
    Source(("mine", "queryWaitAtk"), "sites", "login", "user.mine.atk: the siteIDs that `sites` does not hold (MineController."
           "_onMineObjInteract), while the schedule runs", SITES, 20, _unknown_sites),
    Source(("mine", "queryWaitAtkDetail"), "sites", "login", "user.mine.atk.siteIDs, while the schedule runs", SITES, 20,
           _sites),
    Source(("mine", "queryAtk"), "own", "login", "user.mine.atk.atking: uid, id (ActivityMineNode._checkAttackData)", 1, 0,
           _mine_team("atk", "atking")),
    Source(("mine", "queryDef"), "own", "login", "user.mine.def.defing: uid, id (ActivityMineNode._createDefendBanner)", 1, 0,
           _mine_team("def", "defing")),
    Source(("wishHub", "querySlot"), "events", "config", "Tycoon.WishHubID and Deck.WishHubID of the open schedules", 2, 20,
           _wishes),
    Source(("wishHub", "queryHis"), "events", "config", "Tycoon.WishHubID and Deck.WishHubID of the open schedules", 2, 20,
           _wishes),
    Source(("springFish", "queryWaveSlot"), "tides", "config", "SpringFish.TypeItem of the open schedule: the items of "
           "ed.FishTideListConfig", 5, 0, _tides),
    Source(("springFish", "queryUserSlot"), "own", "login", "the player's uid (FishModel.CreateSpringFishSlot), when he has a "
           "homestead and the schedule runs", 1, 0, _own_player("SpringFish")),
    Source(("hsMidAutumn", "query"), "own", "login", "the player's uid, when he has a homestead and the schedule runs", 1, 0,
           _own_player("HSMidautumn")),
    Source(("tycoon", "queryRevengeOppo"), "robberies", "reply", "queryRecords: the player's own beRobbed records without a "
           "revenge, younger than Tycoon.RecordExpireDays (TycoonRecordNode.OnClickGo)", REVENGES, None, _revenges,
           needs=(("tycoon", "queryRecords"),)),
    Source(("fishMarket", "visitMarket"), "shared", "reply", "the uid of a player who shared his market in the chat "
           "(FishMarketModel.GetFishMarketVisitUID)", 0, None, _none),
    Source(("returnInvitation", "openBoundPanel"), "come back", "login", "only the page of a player who has come back sends "
           "it; user.revival has the day it opened, but nothing read says until when the page is there", 0, None, _none),
)

ROWS = (
    Row("homesteadDarkInvasion", "openPanel", "1005/1", "uint32", {"openPanel": 2}, "read-only",
        "READ IN CODE: the threat, the monsters and the call for help of the own homestead "
        "(HomesteadDarkInvasionController.InitDarkInvasionData); the handler stores them "
        "(HomesteadDarkInvasionModel.InitData). The sender takes the homestead from the map shown, so prime stands in "
        "for that map",
        sender="HomesteadDarkInvasionNet.OpenPanel", gate=("Module_Homestead",),
        code=("HomesteadDarkInvasionModel.InitData", "HomesteadDarkInvasionController.InitDarkInvasionData"),
        digest="615f6858ee0a5374", others=True,
        prime="ed.MapplayManager.GetCurrentMapplay = function() return {GetMapId = function() return 3003 end} end"),
    Row("homesteadDarkInvasion", "autoBattle", "1005/2", "homestead_dark_invasion.Up_AutoBattle", {"autoBattle": {}},
        "changes",
        "READ IN CODE: fights a monster of the invasion; the caller plays the battle and keeps its result"),
    Row("homesteadDarkInvasion", "queryDarkInvasion", "1005/3", "homestead_dark_invasion.Up_QueryDarkInvasion",
        {"queryDarkInvasion": {"hsID": 1, "targetUID": 1}}, "read-only",
        "READ IN CODE: the monsters in the homestead of another player "
        "(HomesteadDarkInvasionPlayerHelpCell.OnClickGo); the handler stores them "
        "(HomesteadDarkInvasionModel.UpdateMonster)",
        sender="HomesteadDarkInvasionNet.QueryDarkInvasion", args=(1, 1), gate=("Module_Homestead",),
        code=("HomesteadDarkInvasionModel.UpdateMonster",), digest="072f21635155f590", others=True),
    Row("homesteadDarkInvasion", "requestHelp", "1005/8", "msg.Empty", {"requestHelp": {}}, "changes",
        "READ IN CODE: calls for help (HomesteadDarkInvasionController.TryRequestHelp): the reply holds the count of "
        "the calls and the wait for the next"),
    Row("homesteadDarkInvasion", "queryCurHelpedRecords", "1005/10", "msg.Empty", {"queryCurHelpedRecords": {}},
        "read-only",
        "READ IN CODE: who helped, while the own call for help runs (HomesteadDarkInvasionController.OpenMyHelpView); "
        "the handler stores the records (HomesteadDarkInvasionModel.SetCurHelpMeHistoryData)",
        sender="HomesteadDarkInvasionNet.RequestMyHelpHistory", gate=("Module_Homestead",),
        code=("HomesteadDarkInvasionModel.SetCurHelpMeHistoryData", "HomesteadDarkInvasionController.OpenMyHelpView",
        "HomesteadDarkInvasionModel.IsSelfInHelp"), digest="24069093bfe53068", others=True),
    Row("homesteadTemplate", "createTemplate", "1023/1", "homestead_template.Up_CreateTemplate", {"createTemplate": {}},
        "never",
        "READ IN CODE: saves a homestead as a template under a name the player types, with its picture",
        why="typed"),
    Row("homesteadTemplate", "setTemplateName", "1023/2", "homestead_template.Up_SetTemplateName", {"setTemplateName":
        {}}, "never",
        "READ IN CODE: gives a template a name the player types (HomesteadTemplateMoreTip.OnRenameConfirm)",
        why="typed"),
    Row("homesteadTemplate", "addViews", "1023/5", "string", {"addViews": ""}, "never",
        "READ IN CODE: no function of the client's Lua sends it",
        why="no sender"),
    Row("homesteadTemplate", "addLike", "1023/6", "string", {"addLike": ""}, "never",
        "READ IN CODE: no function of the client's Lua sends it",
        why="no sender"),
    Row("homesteadTemplate", "refreshSelfHis", "1023/8", "homestead_template.Up_RefreshSelfHis", {"refreshSelfHis":
        {"codes": ["1"]}}, "read-only",
        "READ IN CODE: how often the player's own shared templates were seen, liked and copied "
        "(HomesteadController.OnRefreshTemplateHistory, one code at a time); the handler stores the counts "
        "(HomesteadModel.UpdateTemplateHistories)",
        sender="HomesteadProxy.ReqRefreshSelfTemplateHis", args=(["1"],), gate=("Module_Homestead",),
        code=("HomesteadModel.UpdateTemplateHistories",), digest="94cf86f85981229f"),
    Row("dailyLogin", "openPanel", "1028/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the days and the rewards already received of a login event (DailyLoginModel.ReqOpenPanel); the "
        "handler stores them. recvReward and recvAccReward take the rewards",
        sender="DailyLoginProxy.ReqOpenPanel", args=(1,), gate=("ScheduleType_DailyLogin",),
        code=("DailyLoginModel.ReqOpenPanel",), digest="850b83a9e492e3d0"),
    Row("mine", "queryWaitAtk", "1029/1", "uint32", {"queryWaitAtk": 1}, "read-only",
        "READ IN CODE: a site on the map that the login did not describe (MineController._onMineObjInteract); the "
        "handler stores it (MineModel.AddWaitAttackSiteSimpleData). startAtk begins the attack",
        sender="MineNet.QueryWaitAttackSiteSimple", args=(1,), gate=("ScheduleType_Mine",),
        code=("MineModel.AddWaitAttackSiteSimpleData", "MineController._onMineObjInteract"), digest="439625ab298c23b3",
        others=True),
    Row("mine", "queryWaitAtkDetail", "1029/2", "uint32", {"queryWaitAtkDetail": 1}, "read-only",
        "READ IN CODE: the defenders of a site on the map (MineController._onMineObjInteract); the handler stores "
        "them (MineModel.AddWaitAttackSiteDetailData). startAtk begins the attack",
        sender="MineNet.QueryWaitAttackSiteDetail", args=(1,), gate=("ScheduleType_Mine",),
        code=("MineModel.AddWaitAttackSiteDetailData", "MineController._onMineObjInteract"), digest="6852acd27d4a9ed7",
        others=True),
    Row("mine", "refreshWaitDef", "1029/4", "msg.Empty", {"refreshWaitDef": {}}, "changes",
        "READ IN CODE: draws new sites to defend (MineController._refreshDefend): the reply holds the wait for the "
        "next draw"),
    Row("mine", "startAtk", "1029/5", "uint32", {"startAtk": 0}, "changes",
        "READ IN CODE: begins the attack on a site (MineController._doStartAttack): the reply holds the attack and "
        "the wait for the next"),
    Row("mine", "queryAtk", "1029/6", "mine.Up_MineKey", {"queryAtk": {"uid": 1, "mineID": 1}}, "read-only",
        "READ IN CODE: the site the player attacks (ActivityMineNode._checkAttackData, with the uid and the id the "
        "login gives); the handler stores it (MineModel.SetAttackingSiteData)",
        sender="MineNet.QueryAttackingSite", args=(1, 1), gate=("ScheduleType_Mine",),
        code=("MineModel.SetAttackingSiteData", "ActivityMineNode._checkAttackData"), digest="5fcb3cf23db081ce",
        others=True),
    Row("mine", "startDef", "1029/8", "uint32", {"startDef": 0}, "changes",
        "READ IN CODE: begins the defence of a site (MineController._confirmDefend): the reply holds the defence and "
        "the wait for the next"),
    Row("mine", "queryDef", "1029/9", "mine.Up_MineKey", {"queryDef": {"uid": 1, "mineID": 1}}, "read-only",
        "READ IN CODE: the site the player defends (ActivityMineNode._createDefendBanner, with the uid and the id the "
        "login gives); the handler stores it (MineModel.SetDefendingSiteData)",
        sender="MineNet.QueryDefendingSite", args=(1, 1), gate=("ScheduleType_Mine",),
        code=("MineModel.SetDefendingSiteData", "ActivityMineNode._createDefendBanner"), digest="745ea74e3d6a7134",
        others=True),
    Row("mine", "assistDef", "1029/10", "mine.Up_MineKey", {"assistDef": {}}, "changes",
        "READ IN CODE: joins the defence of another player's site (MineController._confirmAssistDefend): the reply "
        "holds the defence and the wait for the next"),
    Row("mine", "endBattle", "1029/14", "cs_common.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: reports the end of a battle in the mine (MineController.HandleMineEndBattle)",
        why="session state"),
    Row("mine", "endCoreBattle", "1029/21", "cs_common.Up_EndBattle", {"endCoreBattle": {}}, "never",
        "READ IN CODE: reports the end of the battle at a site's core (MineController.HandleMineEndBattle)",
        why="session state"),
    Row("mine", "confirmCoreBattle", "1029/22", "msg.Empty", {"confirmCoreBattle": {}}, "never",
        "READ IN CODE: closes the result of the battle at a site's core (BattleResultView.DoClose)",
        why="session state"),
    Row("homesteadOrder", "refreshOrders", "1030/2", "msg.Empty", {"refreshOrders": {}}, "changes",
        "READ IN CODE: draws new orders (HomesteadOrderController.RequestRefreshOrder); the handler stores them"),
    Row("homesteadOrder", "giveUpOrder", "1030/3", "homestead_order.Up_GiveOrder", {"giveUpOrder": {}}, "changes",
        "READ IN CODE: gives an order up for another (HomesteadOrderController.RequestGiveUpOrder); the handler "
        "stores the new one"),
    Row("seasonBook", "openSeasonPanel", "1036/6", "msg.Empty", {"openSeasonPanel": {}}, "read-only",
        "READ IN CODE: the player's past seasons (SeasonBookSettlement.OnShow); the handler stores them "
        "(SeasonBookModel.UpdateOpenPanelData). Sent alone: the caller goes on to take off the mark of a season's end "
        "by a request of its own (RedDotNet.RemoveFlag). It opens from the season book (SeasonBookNavigationView), "
        "which is there for every player while a season other than the first runs",
        sender="SeasonBookNet.OpenSeasonBookPanel", gate=("Always",), code=("SeasonBookModel.UpdateOpenPanelData",
        "SeasonBookSettlement.OnShow", "SeasonBookModel.IsSeasonBookOpen"), digest="c51e04246fc507f3"),
    Row("progressionBar", "queryProgress", "1037/1", "uint32", {"queryProgress": 1}, "read-only",
        "READ IN CODE: how far all players have brought a bar (HarvestGodNet.QueryProgress); the handler stores it "
        "(ProgressionBarModel.UpdateProgressBar). The sender waits for the connection, so prime stands in for it",
        sender="ProgressionBarNet.QueryProgress", args=(1,), gate=("ScheduleType_ProgressionBar",),
        code=("ProgressionBarModel.UpdateProgressBar", "HarvestGodNet.QueryProgress"), digest="a8746926ad86b008",
        prime="ed.Rpc.GetState = function() return ed.NetworkState.Opened end"),
    Row("galaxyFestival", "openPanel", "1038/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the points, the rounds and the rewards already received of the festival "
        "(ActivityGalaxyFestivalNode.SetData); its caller stores them (GalaxyFestivalModel.ReqOpenPanel). recvReward "
        "takes the rewards",
        sender="GalaxyFestivalProxy.ReqOpenPanel", args=(1,), gate=("ScheduleType_GalaxyFestival",),
        code=("GalaxyFestivalModel.ReqOpenPanel", "ActivityGalaxyFestivalNode.SetData"), digest="02be7188e83897f1"),
    Row("galaxyFestival", "openPanelPuzzle", "1038/10", "galaxy_festival.Up_OpenPanelPuzzle", {"openPanelPuzzle": {}},
        "changes",
        "ASSUMED: begins a round of the festival (BaseMasterLogic.StartLogic): the reply says whether the player has "
        "joined, and the server may count him as joined from here on. The handler only fires OpenPuzzle",
        others=True, text=True),
    Row("galaxyFestival", "knowledgeContestAnswer", "1038/11", "galaxy_festival.Up_KnowledgeContestAnswer",
        {"knowledgeContestAnswer": {}}, "never",
        "READ IN CODE: reports an answer in the contest (KnowledgeContestLogic.ChangeStatus)",
        why="session state"),
    Row("galaxyFestival", "knowledgeContestPreAnswer", "1038/12", "galaxy_festival.Up_KnowledgeContestPreAnswer",
        {"knowledgeContestPreAnswer": {}}, "never",
        "READ IN CODE: reports the choice of an answer in the contest (KnowledgeContestLogic.OnTick)",
        why="session state"),
    Row("galaxyFestival", "miniPlayFinishLevel", "1038/13", "galaxy_festival.Up_MiniPlayFinishLevel",
        {"miniPlayFinishLevel": {}}, "never",
        "READ IN CODE: reports a level solved in a round (BaseMasterLogic.AfterSmallGamePlayEnd)",
        why="session state"),
    Row("galaxyFestival", "miniPlayStartLevel", "1038/15", "galaxy_festival.Up_MiniPlayStartLevel",
        {"miniPlayStartLevel": {}}, "never",
        "READ IN CODE: reports the start of a level in a round (BaseMasterLogic.ReqMiniPlayStartLevel)",
        why="session state"),
    Row("oceanTrade", "nextRound", "1042/3", "msg.Empty", {"nextRound": {}}, "changes",
        "READ IN CODE: ends the round of the trade (OceanTradeRunningBusinessView.OnClickEndRound); the handler "
        "stores the next one (OceanTradeModel.UpdateOpenPanelData)"),
    Row("oceanTrade", "like", "1042/19", "ocean_trade.Up_Like", {"like": {}}, "changes",
        "READ IN CODE: likes other players (OceanTradePrizeOverviewView.OnClickUpvote); the handler stores who was "
        "liked"),
    Row("wishHub", "querySlot", "1049/4", "uint32", {"querySlot": 1}, "read-only",
        "READ IN CODE: the wishes the player's friends share (TycoonController.ShowShareView, "
        "DeckController.OnShowDeckShareView); the handler stores them (WishHubModel.InitWishHubShareData). "
        "presentGift gives",
        sender="WishHubProxy.ReqShareData", args=(1,), code=("WishHubModel.InitWishHubShareData",
        "TycoonModel.GetWishHubID", "DeckModel.GetWishHubID"), digest="38c6f2f1e264aa7e", others=True),
    Row("wishHub", "queryHis", "1049/5", "uint32", {"queryHis": 1}, "read-only",
        "READ IN CODE: the gifts given and received (TycoonController.OnShowDeckRecordView, "
        "DeckController.OnShowDeckRecordView); the handler stores them (WishHubModel.InitWishHubRecordData)",
        sender="WishHubProxy.ReqWishHubRecordData", args=(1,), code=("WishHubModel.InitWishHubRecordData",
        "TycoonModel.GetWishHubID", "DeckModel.GetWishHubID"), digest="6e3a6750d46f4242", others=True),
    Row("puzzle", "startMiniPlay", "1054/1", "uint32", {"startMiniPlay": 0}, "never",
        "READ IN CODE: the start of a puzzle that the story or an object on the map runs (EventXData.C_StartMiniPlay)",
        why="session state"),
    Row("gachapon", "openPanel", "1072/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the machine's wait and the rewards already drawn; the handler stores them "
        "(GachaponModel.SetGachaponData). draw draws",
        sender="GachaponProxy.OpenPanel", args=(1,), gate=("ScheduleType_Gachapon",),
        code=("GachaponModel.SetGachaponData",), digest="7861ec7e7a63c13f"),
    Row("springFish", "queryWaveSlot", "1075/4", "uint32", {"queryWaveSlot": 1}, "read-only",
        "READ IN CODE: the homesteads where a tide runs (FishTideListView._refresh); the handler hands the list to "
        "the view",
        sender="FishProxy.RepQueryTideList", args=(1,), gate=("ScheduleType_SpringFish",),
        code=("FishSpringModel.RepQueryTideList", "FishTideListView._refresh"), digest="703531314f2a0769", others=True),
    Row("springFish", "queryUserSlot", "1075/5", "int64", {"queryUserSlot": 1}, "read-only",
        "READ IN CODE: the tide that runs in a homestead (FishModel.CreateSpringFishSlot, by its owner's uid); the "
        "handler stores it (FishSpringModel.ReqQueryUserSlot)",
        sender="FishProxy.ReqQueryUserSlot", args=(1,), gate=("ScheduleType_SpringFish",),
        code=("FishSpringModel.ReqQueryUserSlot", "FishModel.CreateSpringFishSlot"), digest="bcf0e9779c36c847",
        others=True),
    Row("exchange", "openPanel", "1082/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the goods of an exchange and how many were bought (ExchangeView.ShowView); its caller stores "
        "them (ExchangeModel.ReqOpenPanel). buy buys",
        sender="ExchangeProxy.ReqOpenPanel", args=(1,), gate=("ScheduleType_Exchange",),
        code=("ExchangeModel.ReqOpenPanel",), digest="d7da8ca0153460cd"),
    Row("fishMarket", "visitMarket", "1091/3", "int64", {"visitMarket": 1}, "read-only",
        "READ IN CODE: the price and the sales in the market of another player "
        "(FishMarketController.OnShowFishMarketMain); the handler stores them "
        "(FishMarketModel.UpdateFishMarketVisitMarket). sellPearl sells",
        sender="FishMarketProxy.ReqFishMarketVisitMarket", args=(1,), gate=("ScheduleType_FishMarket",),
        code=("FishMarketModel.UpdateFishMarketVisitMarket",), digest="376d8ad8ddcb6347"),
    Row("homesteadSocial", "queryHSSummaryList", "1104/10", "homestead_social.Up_QueryHSSummaryList",
        {"queryHSSummaryList": {"uids": [1]}}, "read-only",
        "READ IN CODE: the level and the state of the homesteads of some players, among them the player's own "
        "(HomesteadSocialModel.GetMyHSSummary, _reqHSSummaries); the handler hands them to its caller",
        sender="HomesteadProxy.ReqQueryHSSummaryList", args=([1],), gate=("Module_Homestead",),
        code=("HomesteadSocialModel.GetMyHSSummary",), digest="33dd2b1a6043dbc8", others=True),
    Row("homesteadSocial", "queryVisitRecords", "1104/12", "uint32", {"queryVisitRecords": 1}, "read-only",
        "READ IN CODE: who visited the own homestead (HomesteadModel.RequestVisitData, when the player enters it); "
        "its caller stores the list",
        sender="HomesteadProxy.ReqVisitRecords", args=(1,), gate=("Module_Homestead",),
        code=("HomesteadModel.RequestVisitData",), digest="7caa918f8a7f220b", others=True),
    Row("homesteadSocial", "queryHomesteadVisitors", "1104/13", "homestead_social.Up_HSSocialBase",
        {"queryHomesteadVisitors": {"hsID": 1, "targetUID": 1}}, "read-only",
        "READ IN CODE: who is in the homestead shown, for a complaint (AccusationConfirmView.GetHomesteadVisitors); "
        "the handler hands the uids to its caller",
        sender="HomesteadProxy.ReqHomesteadVisitors", args=(1, 1), gate=("Module_Homestead",),
        digest="472d4c0c2cbd562b", others=True),
    Row("homesteadSocial", "queryAggregation", "1104/14", "homestead_social.Up_QueryAggregation", {"queryAggregation":
        {"base": {"hsID": 1, "targetUID": 1}, "scheduleID": 1}}, "read-only",
        "READ IN CODE: the events in the homestead shown, when a schedule opens "
        "(HomesteadController.OnCheckNewScheduleOpen); the caller shows them",
        sender="HomesteadProxy.ReqQueryAggregation", args=(1, 1, 1), gate=("Module_Homestead",),
        digest="202dd6eb1e2bbd6c", others=True),
    Row("homesteadEnvelope", "rollEnvelope", "1123/1", "homestead_envelope.Up_Envelope", {"rollEnvelope": {}},
        "changes",
        "READ IN CODE: throws the dice for the guild's lucky box (HomesteadController.OnRollEnvelope)"),
    Row("homesteadEnvelope", "accEnvelope", "1123/2", "homestead_envelope.Up_Envelope", {"accEnvelope": {}}, "changes",
        "READ IN CODE: speeds the guild's lucky box up (HomesteadController.OnAccelerateEnvelope)"),
    Row("homesteadEnvelope", "queryEnvelopes", "1123/3", "msg.Empty", {"queryEnvelopes": {}}, "never",
        "READ IN CODE: no function of the client's Lua sends it",
        why="no sender", others=True),
    Row("returnInvitation", "openBoundPanel", "1126/2", "msg.Empty", {"openBoundPanel": {}}, "read-only",
        "READ IN CODE: who invited the player (ReturnInvitationController._onRevivalGoToBindCode, "
        "RevivalBindCodeView.OnShow); the handler stores it (ReturnInvitationModel.UpdateBoundData)",
        sender="ReturnInvitationProxy.ReqOpenBoundPanel", gate=("ScheduleType_ReturnInvitation",),
        code=("ReturnInvitationModel.UpdateBoundData", "ReturnInvitationController._onRevivalGoToBindCode"),
        digest="29b5ffdae7045906", others=True),
    Row("fish", "startFishing", "1127/1", "fish.Up_StartFishing", {"startFishing": {}}, "changes",
        "READ IN CODE: casts the line (FishModel.ReqCreateFish): the server draws the fish, and catchFish lands it"),
    Row("tycoon", "queryRevengeOppo", "1133/5", "tycoon.Up_QueryRevengeOppo", {"queryRevengeOppo": {"uid": 1,
        "recordID": 1}}, "read-only",
        "READ IN CODE: the teams of a player who robbed the own board, for the preparation of a revenge "
        "(TycoonRecordNode.OnClickGo); the handler fires TryBattle, which opens the preparation. Sent alone: "
        "autoRevengeBattle, a request of its own with the same record, fights and uses the revenge up",
        sender="TycoonNet.TryBattle", args=(1, 1), gate=("ScheduleType_Tycoon",), code=("TycoonRecordNode.OnClickGo",),
        digest="92627ae56e9b9168", others=True),
    Row("tycoon", "recvRentDividend", "1133/7", "tycoon.Up_RecvRentDividend", {"recvRentDividend": {}}, "changes",
        "READ IN CODE: takes the share of a rent: the handler adds the coins (TycoonModel.AddTycoonCoin) and marks "
        "the records"),
    Row("hsMidAutumn", "query", "1140/2", "int64", {"query": 1}, "read-only",
        "READ IN CODE: the tea table in a homestead, by its owner's uid (HSMidAutumnController._openMainView); the "
        "handler stores it (HSMidAutumnModel.OnQueryResponse)",
        sender="HSMidAutumnNet.Query", args=(1,), gate=("ScheduleType_HSMidautumn",),
        code=("HSMidAutumnModel.OnQueryResponse",), digest="f6321dde90f4c016", others=True, text=True),
    Row("musicPlayer", "openPanel", "1142/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the music unlocked and the list chosen (MusicPlayerController.OnOpenMusicPlayerMainView); the "
        "handler stores them (MusicPlayerModel.UpdateOpenPanelData)",
        sender="MusicPlayerProxy.ReqOpenPanel", gate=("Module_Homestead",),
        code=("MusicPlayerModel.UpdateOpenPanelData",), digest="7a10c34756adbf32"),
    Row("homestead", "query", "1157/3", "uint32", {"query": 1}, "read-only",
        "READ IN CODE: the map, the buildings and the stores of an own homestead, asked before the player goes there "
        "(HomesteadController.OnCheckHomesteadData); the caller stores them (HomesteadModel.InitEnterData). Sent "
        "alone: homestead.enter, the request that moves the player, follows by itself",
        sender="HomesteadProxy.QueryEntities", args=(1,), gate=("Module_Homestead",),
        code=("HomesteadModel.InitEnterData",), digest="7716aceb220a8e15", others=True),
    Row("homestead", "edit", "1157/4", "homestead.Up_EditEntity", {"edit": {}}, "changes",
        "READ IN CODE: saves how the homestead is furnished (HomesteadEditManager._saveEditDataToServer)"),
    Row("battlePass", "openPanel", "1159/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the level and the rewards already received of a pass (BattlePassManager.Load); the handler "
        "stores them (BattlePassModel.UpdateOpenPanelData). recvOneReward and recvAllReward take the rewards",
        sender="BattlePassProxy.ReqEnterBattlePass", args=(1,), gate=("ScheduleType_BattlePass",),
        code=("BattlePassModel.UpdateOpenPanelData", "BattlePassModel.InitBPLoginData"), digest="eb899ad570df6026"),
)
