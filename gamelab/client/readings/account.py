"""Batch `account` (OPT-77): the login's own requests, mail, heroes, the story, help between players, and every module that
no other batch names.

Read in WORK/decompiled (hot-update 1463096). "Sent alone" is used as in batch `pve`.

**Codes, tokens and uploads are `credential`** and are never sent, also where the client only reads the reply: the code that
moves the account to another platform, the address to upload a file to, and what the platform's library reports about the
device.
"""
from gamelab.client.readings import Args, Source
from gamelab.client.screens import Row

PAGE, PAGES = 10, 5   # the mails the view asks for at once (MailView._queryNextPage), and the pages asked here
CHOICES = 20          # the choices of the story whose numbers are asked for
HELPED = 10           # the players who ask for help

# The event's sender takes the module's name from a field that its constructor sets.
REVIVAL = 'ed.RevivalProxy.protoName = "revivalSvr"'


def _mails(ctx):
    out = []
    for reply in ctx.replies(("mail", "openPanel")):
        held = {m.id for m in reply.mails}
        ids = [i for i in reply.ids if i not in held]
        out += [Args((ids[at:at + PAGE],), label=f"mails {at + 1}-{min(at + PAGE, len(ids))}") for at in range(0, len(ids), PAGE)]
    return out


def _language(ctx):
    """LoginModel.GetSvrLang: the client's language when a server language has its name, else the mixed one."""
    languages = ctx.enum("SvrLang")
    names = {number: name.removeprefix("Lang_").upper() for name, number in ctx.enum("Lang").items()}
    lang = languages.get("SvrLang_" + names.get(ctx.login.user.base.lang, ""), languages["SvrLang_Mixed"])
    return [Args((lang,), label="own roles")]


def _kitchens(ctx):
    drawn = set(ctx.table("HomesteadCardDrawBuildDisplay"))
    built = {b.buildID for h in ctx.login.user.homestead.hsEconomy for b in h.econBuildings if b.level}
    return [Args(({"buildingId": i},), label=f"building {i}") for i in sorted(drawn & built)]


def _story_lines(ctx):
    lines = [n for n in ctx.login.user.expl.lines if n.task.isFinished and n.chosenTaskIDs]
    return [Args((n.lineID,), label=f"line {i}") for i, n in enumerate(lines, 1)]


def _plot_choices(ctx):
    guide = ctx.login.user.guide
    ids = dict.fromkeys(c.choiceID for c in (*guide.plotChoices, *guide.hisPlotChoices) if c.choiceID)
    return [Args((i,), label=f"choice {n}") for n, i in enumerate(ids, 1)]


def _achievements(ctx):
    return [Args((ctx.uid, g.groupID), label=f"group {g.groupID}") for g in ctx.login.user.achv.achvGroups]


def _codes(ctx):
    codes = [t.code for t in ctx.login.user.homestead.templateEntries if t.code]
    return [Args((codes,), label="own templates")] if codes else []


def _camps(ctx):
    return [Args((), label="camps")] if ctx.login.user.reputation.campPoints else []


def _calls(ctx):
    """The own calls for help; a stage's has the id 0 (BoostModel.ReqQueryBoost)."""
    stage = ctx.enum("BoostType")["BoostType_Stage"]
    keys = dict.fromkeys((0 if r.key.type == stage else r.key.id, r.key.type) for r in ctx.login.boost.selfRequests)
    return [Args(k, label=f"own call {n}") for n, k in enumerate(keys, 1)]


def _next_stages(ctx):
    """The two lines the player climbs in the running season, from the stage he is at (BoostModel.ReqStageRecords): the base
    lines until their points reach the phase's StageLimit, then the phase's endless ones (IdleUtils.IsInSeasonEndless)."""
    season, types = ctx.login.user.base.currentSeason, ctx.enum("StageLineType")
    lines = {i.type: i for s in ctx.login.user.stages if s.season == season for i in s.stageLineInfos}
    pair = [types["StageLineType_EpBaseNormal"], types["StageLineType_EpBaseSpecial"]]
    # shortcut: the points of the base lines alone; the client may count the endless ones of an earlier phase too
    points = sum(lines[t].point for t in pair if t in lines)
    for n, phase in ctx.table("SeasonPhase").get(season, {}).items():
        if phase["OpenTs"] <= ctx.now <= phase["CloseTs"] and points >= phase["StageLimit"]:
            pair = [types.get(f"StageLineType_EpEndless{kind}_{n}") for kind in ("Normal", "Special")]
    return [Args((pair, [lines[t].curStageID for t in pair]), label="own stages")] if all(t in lines for t in pair) else []


def _asked_help(ctx, stage_only=False):
    stage = ctx.enum("BoostType")["BoostType_Stage"]
    return [r for r in ctx.login.boost.otherRequests if r.uid and (not stage_only or r.key.type == stage)]


def _callers(ctx):
    return [Args((r.uid, {"type": r.key.type, "id": r.key.id}), label=f"call {n}") for n, r in enumerate(_asked_help(ctx), 1)]


def _callers_stage(ctx):
    uids = dict.fromkeys(r.uid for r in _asked_help(ctx, stage_only=True))
    stage = ctx.enum("BoostType")["BoostType_Stage"]
    return [Args((uid, stage, 0), label=f"call {n}") for n, uid in enumerate(uids, 1)]


def _none(ctx):
    return []


SOURCES = (
    Source(("mail", "queryMails"), "pages", "reply", "openPanel: the ids whose mails the reply does not hold, ten at a time "
           "(MailView._queryNextPage)", PAGES, 20, _mails, needs=(("mail", "openPanel"),)),
    Source(("profile", "queryRolesAndSvrIDs"), "own", "login", "user.base.lang, as LoginModel.GetSvrLang makes the server's "
           "language of it", 1, 20, _language),
    Source(("cardDraw", "queryRecord"), "own", "login", "user.homestead.hsEconomy: the buildings that are in "
           "HomesteadCardDrawBuildDisplay", 4, 20, _kitchens),
    Source(("cardDraw", "queryFormulaInfo"), "formulas", "config", "HomesteadCardDrawFormula: which of them are open takes the "
           "client's own rule on the building's level and the schedule, which is not run here", 0, None, _none),
    Source(("voidRent", "openHeroPanel"), "heroes", "config", "VoidRentHero: two lists must lie VoidRent.ListRefreshCDSeconds "
           "apart, longer than the pace of a run", 0, None, _none),
    Source(("expl", "queryTaskChosenStat"), "finished", "login", "user.expl.lines: finished, with a choice of the player's "
           "(TaskModel.GetLineMuilTaskChosenInfo)", CHOICES, None, _story_lines),
    Source(("guide", "queryPlotChoiceIdx"), "made", "login", "user.guide: the choices the player made (plotChoices, "
           "hisPlotChoices)", CHOICES, None, _plot_choices),
    Source(("achv", "openPanel"), "own", "login", "the player's uid and user.achv.achvGroups: groupID", 5, 20, _achievements),
    Source(("accessCode", "queryStats"), "own", "login", "user.homestead.templateEntries: the codes of the player's own "
           "templates, in one request", 1, 20, _codes),
    Source(("gratitude", "queryRequest"), "chat", "reply", "a player's uid and a request's id from a chat message "
           "(ChatRequestBoostCardMsgCell.OnClickBattleInfo)", 0, None, _none),
    Source(("gratitude", "queryGratitudeEntry"), "chat", "reply", "a request's id from a chat message "
           "(ChatRequestBoostCardMsgCell.OnClickReward)", 0, None, _none),
    Source(("reputation", "openPanel"), "camps", "login", "user.reputation.campPoints is not empty", 1, 20, _camps),
    Source(("boost", "queryBattles"), "own", "login", "boost.selfRequests: key (BoostController.OnOpenBoostCheckConfirm)", 3, 0,
           _calls),
    Source(("boost", "queryStageRecords"), "own stages", "login", "user.stages of user.base.currentSeason: point and curStageID "
           "of the normal and the special line; SeasonPhase.StageLimit", 1, 20, _next_stages),
    Source(("boost", "queryUserInfo"), "calls", "login", "boost.otherRequests: uid, key (BoostController.DoEnterPrepare)",
           HELPED, 20, _callers),
    Source(("boost", "queryParam"), "calls", "login", "boost.otherRequests of the type Stage: uid (BoostController."
           "OnOpenStageBoostBattleInfo)", HELPED, 20, _callers_stage),
)

ROWS = (
    Row("conn", "sdkLogin", "11/1", "conn.Up_SDKLogin", {"sdkLogin": {}}, "never",
        "READ IN CODE: logs in with the platform's token (LoginController.HandleSdkLogin); the reply holds the token "
        "of the session",
        why="credential"),
    Row("conn", "heartbeat", "11/11", "conn.Up_Heartbeat", {"heartbeat": {}}, "never",
        "READ IN CODE: keeps the connection open and reports how fast it was (RpcHeart.SendHeart)",
        why="session state"),
    Row("mail", "queryMails", "1001/2", "mail.Up_QueryMails", {"queryMails": {"ids": [1]}}, "read-only",
        "READ IN CODE: the mails of some ids (MailController._query, for the next page of MailView); the handler "
        "stores them (MailModel.AppendMails). Reading a mail and taking what it holds are requests of their own",
        sender="MailNet.Query", args=([1],), gate=("Module_Mail",), code=("MailController._query",
        "MailModel.AppendMails", "MailView._queryNextPage"), digest="5f9073c7344b5f84", others=True, text=True),
    Row("slgMap", "enter", "1004/1", "slg_map.Up_Enter", {"enter": {}}, "changes",
        "READ IN CODE: puts the player on a map he shares with others (HomesteadController.OnEnterHomeStead, "
        "AcademyCupController.OnEnterSlgMap); the handler stores the map he is on"),
    Row("slgMap", "move", "1004/2", "slg_map.Up_Move", {"move": {}}, "changes",
        "READ IN CODE: moves the player on such a map (SlgMoveLogic.SyncMove)"),
    Row("cardDraw", "queryRecord", "1006/1", "uint32", {"queryRecord": 1}, "read-only",
        "READ IN CODE: the last draw in a building of the homestead "
        "(HomesteadCardDrawController._onOpenCardDrawMainView); the handler stores it "
        "(HomesteadCardDrawModel.SetRecordData)",
        sender="HomesteadCardDrawNet.ReqQueryRecord", args=({"buildingId": 1},), gate=("Module_Homestead",),
        code=("HomesteadCardDrawModel.SetRecordData",), digest="25193bc162d775aa", others=True),
    Row("cardDraw", "upgrade", "1006/4", "uint32", {"upgrade": 0}, "changes",
        "READ IN CODE: raises a card (HomesteadCardDrawCardUpgradeView._onClickLevelUpBtn); the handler stores its "
        "level"),
    Row("cardDraw", "queryFormulaInfo", "1006/5", "uint32", {"queryFormulaInfo": 1}, "read-only",
        "READ IN CODE: the cards kept for a formula (HomesteadCardDrawCardGroupTipView._onConfirmDialogCheck). Sent "
        "alone: the caller goes on to save other cards by a request of its own",
        sender="HomesteadCardDrawNet.ReqQueryFormulaInfo", args=(1,), gate=("Module_Homestead",),
        code=("HomesteadCardDrawCardGroupTipView._onConfirmDialogCheck",), digest="e6ef18abe3d45cb8"),
    Row("profile", "setSignature", "1017/3", "string", {"setSignature": ""}, "never",
        "READ IN CODE: sets the text the player types about himself (PlayerController.OnSubmitSignature)",
        why="typed"),
    Row("profile", "queryRolesAndSvrIDs", "1017/11", "enumx.SvrLang", {"queryRolesAndSvrIDs": 1}, "read-only",
        "READ IN CODE: the roles of the account on all servers of a language (ChangePlayerView.Show); the handler "
        "stores them. Choosing another role is a login of its own",
        sender="PlayerProxy.QueryRolesAndSvr", args=(1,), gate=("Always",), code=("ChangePlayerView.Show",
        "LoginModel.GetSvrLang"), digest="f1d5f7cddf9cf1fa", others=True),
    Row("profile", "reviewCustomPicture", "1017/12", "string", {"reviewCustomPicture": ""}, "never",
        "READ IN CODE: sends the address of a picture the player has uploaded (PlayerProxy.CropImage)",
        why="credential"),
    Row("formation", "createPreset", "1033/1", "formation.Up_CreatePreset", {"createPreset": {}}, "changes",
        "READ IN CODE: saves a formation (PresetFormationModel.EditFormation)"),
    Row("formation", "updatePreset", "1033/2", "formation.Up_UpdatePreset", {"updatePreset": {}}, "changes",
        "READ IN CODE: saves a formation over another (PresetFormationModel.EditFormation)"),
    Row("formation", "setPresetName", "1033/3", "formation.Up_SetPresetName", {"setPresetName": {}}, "never",
        "READ IN CODE: gives a saved formation a name the player types (PresetFormationModel.ShowChangeNameInput)",
        why="typed"),
    Row("formation", "topPreset", "1033/4", "formation.Up_TopPreset", {"topPreset": {}}, "changes",
        "READ IN CODE: moves a saved formation to the top (PresetFormationCell.OnClickTop)"),
    Row("formation", "presetGenCode", "1033/6", "formation.Up_PresetGenCode", {"presetGenCode": {}}, "changes",
        "READ IN CODE: makes the code under which others find a saved formation "
        "(PresetFormationPreview.OnClickGenerateCode)"),
    Row("collab", "wearBuff", "1034/9", "collab.Up_WearBuff", {"wearBuff": {}}, "changes",
        "READ IN CODE: puts a buff into a slot (CollabBuffView.OnTryClickBuff)"),
    Row("collab", "enjoyCuisine", "1034/10", "collab.Up_EnjoyCuisine", {"enjoyCuisine": {}}, "changes",
        "READ IN CODE: feeds the team and pays for it (CollabController.OnClickFeed)"),
    Row("collab", "soulLinkTrainRefresh", "1034/12", "collab.Up_SoulLinkTrainRefresh", {"soulLinkTrainRefresh": {}},
        "changes",
        "READ IN CODE: draws a partner's training anew (CollabController.OnSoulLinkTrainRefreshRequest)"),
    Row("collab", "soulLinkPotentialPick", "1034/14", "collab.Up_SoulLinkPotentialPick", {"soulLinkPotentialPick": {}},
        "changes",
        "READ IN CODE: picks a partner's skill (CollabController.OnSoulLinkPotentialPickRequest)"),
    Row("bingo", "uncover", "1046/2", "uint32", {"uncover": 0}, "changes",
        "READ IN CODE: uncovers a field (MidAutumnBingoController._reqUncover): the reply holds the wait for the next"),
    Row("bingo", "oneKeyUncover", "1046/3", "msg.Empty", {"oneKeyUncover": {}}, "changes",
        "READ IN CODE: uncovers the fields that are left (ActivityBingoNode._quickPlay)"),
    Row("voidRent", "openHeroPanel", "1052/1", "uint32", {"openHeroPanel": 1}, "read-only",
        "READ IN CODE: the players who lend a hero (HeroRentController._openRentApplyView); the handler hands the "
        "list to the view. Asking one of them is a request of its own",
        sender="HeroRentProxy.OpenHeroPanel", args=(1,), code=("HeroRentController._openRentApplyView",),
        digest="9f127b802ad995b8", others=True),
    Row("voidRent", "openLendPanel", "1052/5", "msg.Empty", {"openLendPanel": {}}, "read-only",
        "READ IN CODE: who has asked for the player's heroes (HeroRentController._openRentOutView, for "
        "HeroRentLendView); the handler hands the list to the view. Sent alone: the view goes on to take off the "
        "marks of new applications by a request of its own (HeroRentLendView.SetData)",
        sender="HeroRentProxy.OpenLendPanel", gate=("Always",), code=("HeroRentController._openRentOutView",),
        digest="ba9c80cbd9821d3a", others=True),
    Row("schedule", "openPanel", "1053/1", "msg.Empty", {"openPanel": {}}, "never",
        "READ IN CODE: no function of the client's Lua sends it; the login has the schedules",
        why="no sender"),
    Row("hero", "knightExchange", "1057/2", "hero.Up_KnightExchange", {"knightExchange": {}}, "changes",
        "READ IN CODE: puts another hero into the leading team; the handler stores the team and the heroes "
        "(HeroModel.UpdateKnightInfo)"),
    Row("hero", "clickHeroAddTrust", "1057/8", "uint32", {"clickHeroAddTrust": 0}, "changes",
        "READ IN CODE: raises a hero's trust once a day (TrustController._clickHero): the reply holds the wait for "
        "the next"),
    Row("hero", "unlockGloryWing", "1057/19", "uint32", {"unlockGloryWing": 0}, "changes",
        "READ IN CODE: gives a hero his wing; the handler stores the hero"),
    Row("hero", "setPinned", "1057/20", "hero.Up_SetPinned", {"setPinned": {}}, "changes",
        "READ IN CODE: pins a hero in the list; the handler stores the hero"),
    Row("dualCapture", "queryLikeInfo", "1060/5", "msg.Empty", {"queryLikeInfo": {}}, "read-only",
        "READ IN CODE: how many players liked the player's own picture (PlayerInfoMainView.UpdateLikePart, "
        "CommonPlayerCardView.InitLikeBtn); the handler shows the number",
        sender="DualCaptureNet.QueryLikeInfo", gate=("Always",), digest="460f422a8708f000"),
    Row("expl", "queryTaskChosenStat", "1062/2", "uint32", {"queryTaskChosenStat": 1}, "read-only",
        "READ IN CODE: how often the players took each way through a line of the story "
        "(TaskModel.GetLineMuilTaskChosenInfo, for a finished line); the handler stores the numbers",
        sender="TaskProxy.ReqLineMuilTaskChosenInfo", args=(1,), code=("TaskModel.GetLineMuilTaskChosenInfo",
        "TaskModel.CheckLineIsHasMultipleTask"), digest="d6c46648088bccfc"),
    Row("expl", "skipExpl", "1062/4", "uint32", {"skipExpl": 0}, "changes",
        "READ IN CODE: skips a part of the story (TaskMainMissionNode.CommitSkipExpl); the handler moves the player "
        "to its end"),
    Row("guide", "queryPlotChoiceIdx", "1074/7", "uint32", {"queryPlotChoiceIdx": 1}, "read-only",
        "READ IN CODE: how often the players took each answer of a choice in the story "
        "(TaskHistoryPlotSelectionView.Awake); the handler stores the numbers",
        sender="PlotModel.GetPlotChoiceIndexInfo", args=(1,), digest="8bd90c6295efd186"),
    Row("spellMatrix", "stockSpellBook", "1077/2", "spell_matrix.Up_StockSpellBook", {"stockSpellBook": {}}, "changes",
        "READ IN CODE: puts books up for sale (SpellMatrixController.RequestStockSpellBook); the handler stores the "
        "slots"),
    Row("spellMatrix", "end", "1077/13", "uint32", {"end": 0}, "changes",
        "READ IN CODE: ends the making of a book (SpellMatrixController.EndBuild): the reply is the book"),
    Row("achv", "openPanel", "1094/1", "achv.Up_OpenPanel", {"openPanel": {"uid": 1, "groupID": 1}}, "read-only",
        "READ IN CODE: the achievements of a group and their counters (AchievementController.RequestGroupViewData); "
        "the handler stores them (AchievementModel.ApplyGroupSnapshot). Taking a reward is a request of its own",
        sender="AchievementProxy.ReqOpenPanel", args=(1, 1), code=("AchievementController.RequestGroupViewData",
        "AchievementModel.ApplyGroupSnapshot"), digest="1e3d2a5ce8d48003"),
    Row("accessCode", "queryStats", "1097/1", "access_code.Up_QueryStats", {"queryStats": {"codes": ["x"]}},
        "read-only",
        "READ IN CODE: how often the templates behind some codes were seen, liked and copied "
        "(HomesteadTemplateManager.ReqShareCodeStats); the handler hands the numbers to its caller",
        sender="AccessCode.ReqCodeStats", args=(["x"],), gate=("Module_Homestead",),
        code=("HomesteadTemplateManager.ReqShareCodeStats",), digest="5e28abdf9e87cba3"),
    Row("accessCode", "queryCode", "1097/2", "string", {"queryCode": ""}, "never",
        "READ IN CODE: looks up a code the player types or pastes (AccessCode.GetAccessCode)",
        why="typed", others=True),
    Row("mercenary", "request", "1105/1", "msg.MercenaryKey", {"request": {}}, "changes",
        "READ IN CODE: asks others for a hero (MercenaryController.OnRequestMercenaryByMode): the reply holds the "
        "wait for the next"),
    Row("mercenary", "cancel", "1105/2", "msg.MercenaryKey", {"cancel": {}}, "changes",
        "READ IN CODE: takes that back (MercenaryController.OnCancelMercenaryByMode)"),
    Row("gratitude", "queryRequest", "1115/2", "gratitude.Up_QueryRequest", {"queryRequest": {"uid": 1, "requestID":
        1}}, "read-only",
        "READ IN CODE: whether a call for help still stands (ChatRequestBoostCardMsgCell.OnClickBattleInfo); the "
        "handler hands the answer to its caller",
        sender="AidCardProxy.ReqQuery", args=(1, 1), gate=("Module_Boost",), digest="a68a6f8053685e2f", others=True),
    Row("gratitude", "queryGratitudeEntry", "1115/3", "uint32", {"queryGratitudeEntry": 1}, "read-only",
        "READ IN CODE: whether the player has thanked for a help (ChatRequestBoostCardMsgCell.OnClickReward); the "
        "handler hands the answer to its caller",
        sender="AidCardProxy.ReqRewardState", args=(1,), gate=("Module_Boost",), digest="1d5dda2bfc28eaa8", others=True),
    Row("gratitude", "donate", "1115/5", "uint32", {"donate": 0}, "changes",
        "READ IN CODE: thanks a helper with a gift (ChatResponsePlugin.OnCoinBtnClicked); the handler stores the "
        "gifts left today"),
    Row("mix", "translate", "1119/1", "mix.Up_Translate", {"translate": {}}, "never",
        "READ IN CODE: translates a text that players wrote (ChatTitleSubView.OnTranslate)",
        why="typed"),
    Row("mix", "queryVersions", "1119/2", "msg.Empty", {"queryVersions": {}}, "read-only",
        "READ IN CODE: the versions of the server and its data, for a dialog of the settings "
        "(SettingModel.OnClickServerVersion, from a button of SettingMainView); the handler shows them",
        sender="PlayerProxy.ReqServerVersion", gate=("Always",), code=("SettingModel.OnClickServerVersion",),
        digest="8589bf27305a3713"),
    Row("mix", "queryPrivateDomain", "1119/6", "msg.Empty", {"queryPrivateDomain": {}}, "changes",
        "ASSUMED: the reply holds links with a trace id, which the server may make for this request "
        "(ActivityFollowPrivateNode.SetData). The handler stores them (FollowPrivateModel.SetPrivateDomainLink)"),
    Row("mix", "whisper", "1119/9", "mix.Up_Whisper", {"whisper": {}}, "never",
        "READ IN CODE: says something on the map, a ready text or one the player types "
        "(WhisperController.TrySendCustom)",
        why="typed"),
    Row("mix", "queryFAUURL", "1119/10", "mix.Up_QueryFAUURL", {"queryFAUURL": {}}, "never",
        "READ IN CODE: gets the address and the signed fields to upload a file with; the sender goes on to upload it "
        "(PlayerProxy.UploadFile)",
        why="credential"),
    Row("mix", "queryTransferCode", "1119/11", "msg.Empty", {"queryTransferCode": {}}, "never",
        "READ IN CODE: gets the code that moves the account to another platform (TransferController.OnLoadingDone)",
        why="credential"),
    Row("mix", "queryTransferCodeRoles", "1119/12", "string", {"queryTransferCodeRoles": ""}, "never",
        "READ IN CODE: looks up such a code, which the player types (TransferInView.OnConfirmBtnClicked)",
        why="credential", others=True),
    Row("mix", "callScript", "1119/15", "int64", {"callScript": 0}, "never",
        "READ IN CODE: no function of the client's Lua sends it",
        why="no sender"),
    Row("team", "openTeam", "1120/1", "msg.Empty", {"openTeam": {}}, "changes",
        "ASSUMED: the module is deprecated, and the client's code does not show that this only reads. "
        "READ IN CODE: the team the player is in (HuntController.TryOpenTeam, HuntNet.ReqOpenTeam); the handler "
        "stores it (HuntModel.UpdateHuntTeamData)",
        sender="TeamProxy.ReqOpenTeam", code=("HuntNet.ReqOpenTeam", "HuntNet.ReplyOpenTeam",
        "HuntModel.UpdateHuntTeamData"), digest="9dd7a75eba2f59cf", others=True),
    Row("team", "createTeam", "1120/2", "team.Up_CreateTeam", {"createTeam": {}}, "changes",
        "READ IN CODE: makes a team (TeamController.CreateTeam)"),
    Row("team", "queryLastPartners", "1120/9", "msg.Empty", {"queryLastPartners": {}}, "changes",
        "ASSUMED: the module is deprecated, and no reply to it was seen. "
        "READ IN CODE: the players of the last team, to invite them (CommonRotateRect.SetNearestTeammateData); the "
        "handler hands them to its caller",
        sender="TeamProxy.ReqLastPartners", gate=("Module_Deprecated_Hunt",), code=("HuntNet.ReqLastPartners",),
        digest="d3e20d75d0eaa3d3", others=True),
    Row("team", "setAutoMatch", "1120/12", "bool", {"setAutoMatch": 0}, "changes",
        "READ IN CODE: lets the team be filled with players who look for one (TeamController.SetAutoMatch)"),
    Row("dance_party", "doBehaviour", "1121/1", "uint32", {"doBehaviour": 0}, "never",
        "READ IN CODE: does something at a dance party and scores for it (DancePartyPuzzleView.AddScore)",
        why="session state"),
    Row("dance_party", "sendDanmaku", "1121/5", "uint32", {"sendDanmaku": 0}, "never",
        "READ IN CODE: calls a ready text across a dance party (DancePartyDanmakuCell.OnBtnClick)",
        why="session state"),
    Row("gm", "viewCrowdUser", "1138/133", "int64", {"viewCrowdUser": 0}, "never",
        "READ IN CODE: a command of the developers; no function of the client's Lua sends it",
        why="developers"),
    Row("gm", "queryGlobalBtRecordRecommend", "1138/153", "uint32", {"queryGlobalBtRecordRecommend": 0}, "never",
        "READ IN CODE: a command of the developers; no function of the client's Lua sends it",
        why="developers", others=True),
    Row("retro", "choseRetro", "1141/2", "enumx.SeasonType", {"choseRetro": {}}, "changes",
        "READ IN CODE: moves the player to another season's world (RetroScapeController.OnRetroScapeChanged)"),
    Row("boost", "request", "1145/1", "msg.BoostKeyParam", {"request": {}}, "changes",
        "READ IN CODE: calls for help (BoostController.OnRequestBoost)"),
    Row("boost", "queryBattles", "1145/2", "msg.BoostKey", {"queryBattles": {"id": 0, "type": 1}}, "read-only",
        "READ IN CODE: how many players answered the own call for help (BoostController.OnOpenBoostCheckConfirm, "
        "before it asks whether to take the call back); the handler hands the number to its caller",
        sender="BoostProxy.ReqQueryBoost", args=(0, 1), gate=("Module_Boost",),
        code=("BoostController.OnOpenBoostCheckConfirm", "BoostModel.ReqQueryBoost"), digest="cdcbc4935288c803"),
    Row("boost", "queryStageRecords", "1145/9", "boost.Up_QueryStageRecords", {"queryStageRecords": {"params":
        [{"fromID": 1, "type": 1}]}}, "read-only",
        "READ IN CODE: which stages other players helped with, from the player's own stage on "
        "(BoostController.OnOpenStageBoostRecord); its caller sorts the records",
        sender="BoostProxy.ReqStageRecords", args=([1], [1]), gate=("Module_Boost",),
        code=("BoostModel.ReqStageRecords", "BoostController.OnOpenStageBoostRecord", "StageModel.GetCurrStageId"),
        digest="6820321cdcf6257d", others=True),
    Row("boost", "queryUserInfo", "1145/5", "boost.Up_QueryUserInfo", {"queryUserInfo": {"uid": 1, "key": {"id": 1,
        "type": 1}}}, "read-only",
        "READ IN CODE: the heroes of a player who calls for help, for the preparation of the battle "
        "(BoostController.DoEnterPrepare); its caller opens the preparation. Sent alone: the battle is a request of "
        "its own (boost.startBattle)",
        sender="BoostProxy.ReqQueryUserInfo", args=(1, {"type": 1, "id": 1}), gate=("Module_Boost",),
        code=("BoostController.DoEnterPrepare",), digest="528b70dedf5dd732", others=True),
    Row("boost", "endBattle", "1145/8", "boost.Up_EndBattle", {"endBattle": {}}, "never",
        "READ IN CODE: reports the end of a battle fought for another player (BoostModel.ReqEndBattle)",
        why="session state"),
    Row("boost", "queryParam", "1145/10", "boost.Up_QueryParam", {"queryParam": {"uid": 1, "key": {"id": 0, "type":
        1}}}, "read-only",
        "READ IN CODE: at which stage a player calls for help (BoostController.OnOpenStageBoostBattleInfo); the "
        "handler hands it to its caller",
        sender="BoostProxy.ReqQueryParam", args=(1, 1, 0), gate=("Module_Boost",),
        code=("BoostController.OnOpenStageBoostBattleInfo",), digest="cbc81fa83bc5f062", others=True),
    Row("tavern", "openPanel", "1146/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the pools, the wishes and the draws so far; its caller stores them. Sent alone: for a wish "
        "list the reply lacks the caller goes on to set the default one by a request of its own "
        "(TavernController._requestOpenPanel, TavernNet.ReqSetWish)",
        sender="TavernNet.ReqOpenPanel", gate=("Module_Tavern",), digest="8350d7746eb4f37b", others=True),
    Row("revivalSvr", "openPanel", "1147/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the server chosen in the event and the wait (RevivalController.OnOpenRevivalClamView); the "
        "handler stores them (RevivalModel.InitRevivalSvr). Sent alone: one caller goes on to take off the mark of a "
        "new event by a request of its own. prime sets the module's name, which the constructor sets in the client",
        sender="RevivalProxy.ReqOpenPanel", gate=("ScheduleType_RevivalSvr",), code=("RevivalModel.InitRevivalSvr",),
        digest="383b8582ec62c5bf",
        prime="ed.RevivalProxy.protoName = \"revivalSvr\""),
    Row("revivalSvr", "querySvrs", "1147/2", "msg.Empty", {"querySvrs": {}}, "read-only",
        "READ IN CODE: the servers to choose from (RevivalController.OnOpenRevivalEditView); the handler stores them "
        "(RevivalModel.InitRevivalSeverList). choose takes one. prime sets the module's name, which the constructor "
        "sets in the client",
        sender="RevivalProxy.ReqQuerySevers", gate=("ScheduleType_RevivalSvr",),
        code=("RevivalModel.InitRevivalSeverList",), digest="db1c10199904b1b5",
        prime="ed.RevivalProxy.protoName = \"revivalSvr\""),
    Row("reputation", "openPanel", "1151/1", "msg.Empty", {"openPanel": {}}, "read-only",
        "READ IN CODE: the player's standing with the camps; the handler stores it (ReputationModel.UpdateData). Sent "
        "alone: the view goes on to take off its red dots by a request of its own (ReputationMainView.UpdateData, "
        "ReputationModel.RemoveLockRedDot)",
        sender="ReputationProxy.ReqOpen", code=("ReputationModel.UpdateData", "ReputationMainView.UpdateData"),
        digest="92e662ccd6724cd9"),
    Row("risk", "queryYiDunConfig", "1153/1", "string", {"queryYiDunConfig": ""}, "never",
        "READ IN CODE: passes what the platform's library says about the device on, for a token that is reported next "
        "(LoginController.ReportYiDun)",
        why="credential"),
    Row("anniversaryCelebration", "writeLetter", "1155/3", "msg.AnniversaryCelebrationLetter", {"writeLetter": {}},
        "never",
        "READ IN CODE: saves a letter the player types, with a picture (AnniversaryLetterEditView.HandleInput)",
        why="typed"),
    Row("anniversaryCelebration", "startDanceParty", "1155/5", "uint32", {"startDanceParty": 0}, "never",
        "READ IN CODE: begins a dance party the player stands in (DancePartyLogic.InitMessage)",
        why="session state"),
    Row("ep", "oneKeyUpgrade", "1156/1", "msg.Empty", {"oneKeyUpgrade": {}}, "changes",
        "READ IN CODE: raises the heroes and the stages to those of the season "
        "(SeasonForceSetLevelView.OnClickUpgrade)"),
    Row("ep", "enterEp", "1156/2", "msg.Empty", {"enterEp": {}}, "changes",
        "READ IN CODE: moves the player into the new season (SeasonController.EnterEp)"),
)
