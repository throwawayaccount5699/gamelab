"""Batch `boards` (OPT-77): rank boards, shared lineups, battle records, other players, friends, message boards and chat.

Read in WORK/decompiled (hot-update 1463096). "Sent alone" is used as in batch `pve`.

**A board's arguments.** The view that opens a board gives its type and its parameters, `{0}` when it names none
(BaseRankBoardView.InitaRankData, GetRankboardParams, hu_game_module5.lua 97326-97673). The sender puts the server's id or
the war zone in front for six types (RankBoardModel.GetSendParams, 88488-88590), out of the client's own models, so their
`prime` sets those two fields. `BOARDS` has every type whose parameters the login, the config or a panel of this run gives;
`NOT_ASKED` has the other types of `RankBoardView`, each with the reason. A view that opens a board is not enough for `BOARDS`:
its class must also send the request, which the base view's `RequestRankDatas` does and one that overrides it may not.

**A shared list's arguments.** A type and the id its mode's rule gives (ShareRankModel.GetShareIdByBattleGroupId and the
six ShareRank...Rule classes, hu_game_common1.lua 223293-225058).
"""
from typing import Callable, NamedTuple

from gamelab.client.readings import Args, Source
from gamelab.client.screens import Row

DAY = 86400
PER_QUERY = 20       # Param.ShareLineup_PageDetailCnt, and the client's own maximum (ShareRankListData.Ctor)
PAGE = 200           # Param.ShareLineup_PageCnt: a page with fewer players is the last one (ShareRankListData.RequestUIDList)
SCROLL_DOWN = 2      # enumx.RankBoardScrollType.Down
USERS = 100          # the most players UserModel._reqUsers asks for at once, when Param names no other number
DISASTER_DAYS = 4    # the days the board of the rotation goes back (upvalue of DisasterModel.GetOnRoundPeriodDay)

# The board's model makes a scene when it is made, which the probe has not; no request holds anything of it.
SCENE = "ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"
# The sender asks its argument for GetBattleGroup(); as a text with that method it can be the group's number alone.
GROUP = SCENE + "; string.GetBattleGroup = tonumber"
ZONE = SCENE + ("; ed.Mvc.GetProxy(ed.RankBoardModel).curServerID = %d"
                "; ed.Mvc.GetProxy(ed.PlayerWarZoneModel).WarZoneID = %d")


# ---- what is open, and in which season ----

def _entry(ctx, row):
    """The login's own entry of an open schedule, or None."""
    return next((s for s in ctx.login.user.schedules if s.id == row["ID"]), None)


def _season(ctx):
    """(type, open time) of the running season that is not Mn, or None: SeasonModel.GetCurrSeasonType, isServerInEp."""
    mn, config = ctx.enum("SeasonType")["SeasonType_Mn"], ctx.table("Season")
    now = [(e.type, e.openTs) for e in ctx.login.epOpenInfoList
           if not e.skipped and e.type != mn and 0 < e.openTs < ctx.now <= config.get(e.type, {}).get("CloseTs", 0)]
    return max(now, key=lambda s: s[1], default=None)


def _in_zone(ctx, row):
    """Whether an open schedule belongs to the war zone: it opened in the running season (SeasonModel.isTsInWz)."""
    season, entry = _season(ctx), _entry(ctx, row)
    return bool(season and entry and entry.openTs >= season[1])


def _params(name):
    return lambda ctx: [(r, r["ParamID"]) for r in sorted(ctx.schedules(name), key=lambda r: r["ID"])]


def _week(ctx, row, entry):
    """BossRaceModel.GetCurrentWeekly: weeks since the start; in the debrief the span's last week."""
    start = entry.modifiedActiveTs or entry.openTs + row["ActiveDays"] * DAY
    debrief = entry.modifiedDebriefTs or (entry.openTs + row["DebriefDays"] * DAY if row["DebriefDays"] else entry.closeTs)
    weeks = ctx.table("BossRaceSchedule").get(row["ParamID"], {})
    if ctx.now < start or not weeks:
        return None
    return max(weeks) if debrief and ctx.now >= debrief else (ctx.now - start) // (7 * DAY) + 1


# ---- the boards: each function gives [(board type without its prefix, parameters)] ----

def _plain(view, zone_view=None):
    """A board without parameters; in a season the war zone's own one, where the client swaps it (rank2WzType)."""
    return lambda ctx: [(zone_view if zone_view and _season(ctx) else view, [0])]


def _in_season(*boards):
    return lambda ctx: [(view, params) for view, params in boards] if _season(ctx) else []


def _scheduled(name, view, zone_view=None, params=lambda param: [param]):
    """One board per open schedule, the war zone's when it opened in the season."""
    def give(ctx):
        return [(zone_view if zone_view and _in_zone(ctx, r) else view, params(p)) for r, p in _params(name)(ctx)]
    return give


def _dream(ctx):
    days = [d for d in range(4) if ctx.now - d * DAY >= ctx.login.svrOpenTs]
    return [(v, [d]) for v in ("DreamBoss",) + (("WzDreamBoss",) if _season(ctx) else ()) for d in days]


def _mega(ctx):
    zone, out = ctx.enum("WzSvrType")["WzSvrType_Wz"], []
    for _, boss in _params("MegaBoss")(ctx):
        wz = "Wz" if ctx.table("MegaBoss").get(boss, {}).get("MegaBossType") == zone else ""
        out += [(wz + "MegaBossNormalRank", [boss]), (wz + "MegaBossMonumentRank", [boss])]
    return out


def _rush(ctx):
    out, table = [], ctx.table("BossRush")
    for _, span in _params("BossRush")(ctx):
        group = table.get(span, {}).get("GroupID", 0)
        out += [("WzBossRushGroup", [group])] + [("WzBossRushSpan", [i]) for i, r in sorted(table.items())
                                                 if r["GroupID"] == group and i <= span]
    return out


def _race(ctx):
    weeks = [w for r in ctx.schedules("BossRace") if (e := _entry(ctx, r)) and (w := _week(ctx, r, e))]
    return [("WzBossRaceWeekly", [w]) for week in weeks for w in (week, week - 1) if w]


def _disaster_bosses(ctx, row):
    """(the bosses opened so far, newest first; whether all are open): DisasterModel.GetLatestDayBoss, GetDisasterPeriodState."""
    entry, out = _entry(ctx, row), []
    days = {r["Day"]: r["BossID"] for by_group in ctx.table("DisasterRotation").values()
            for g, r in by_group.items() if g == row["ParamID"]}
    if entry is None or not days:
        return [], False
    for day in sorted(days):
        out.insert(0, days[day])
        if entry.openTs + day * DAY > ctx.now:
            break
    return out, ctx.now >= entry.openTs + max(days) * DAY


def _disaster(ctx):
    out = []
    for r in ctx.schedules("Disaster"):
        wz = "Wz" if _in_zone(ctx, r) else ""
        bosses, all_open = _disaster_bosses(ctx, r)
        out += [(wz + "DisasterAllOpen", [0])] if all_open else \
            [(wz + "DisasterRotation", [b]) for b in bosses[:DISASTER_DAYS]]
    return out


def _elite(ctx):
    return [("WzEliteChallenge", [span, level]) for _, span in _params("EliteChallenge")(ctx)
            for level in sorted(ctx.table("EliteChallenge").get(span, {}))]


def _gym(ctx):
    config, zone = ctx.table("GymChallengeStage"), any(_in_zone(ctx, r) for r in ctx.schedules("GymChallenge"))
    return [("WzGymChallenge" if zone else "GymChallenge", [i]) for g in ctx.replies(("gymChallenge", "openPanel"))
            for i, stage in sorted(config.get(g.id, {}).items()) if g.startTs + stage["OpenTime"] < ctx.now]


def _phases(ctx):
    """The phases of the running season that have begun, the newest first (IdleEpRankBoardView.GetRankData)."""
    season = _season(ctx)
    rows = ctx.table("SeasonPhase").get(season[0], {}) if season else {}
    return sorted((n for n, r in rows.items() if r["OpenTs"] <= ctx.now), reverse=True)


def _idle_arena(ctx):
    return [("WzIdleArena", [r.spanID]) for r in ctx.replies(("idleArena", "openPanel")) if r.spanID]


class Board(NamedTuple):
    views: tuple      # enumx.RankBoardViewType, without the prefix
    gate: tuple
    source: str       # the view that opens it, and where the parameters come from
    give: Callable    # (ctx) -> [(view, params)]


BOARDS = (
    Board(("Stage",), ("Module_Stage",), "LinerRewardCell.OnClick; none", _plain("Stage")),
    Board(("StageEndless",), ("ScheduleType_StageEndless",), "ActivityStageEndlessNode.OnRankboardClick; none",
          _plain("StageEndless")),
    Board(("WzEpStagePhase",), ("Module_Stage",), "IdleEpRankBoardView.GetRankData; the phase, SeasonPhase.OpenTs",
          lambda ctx: [("WzEpStagePhase", [n]) for n in _phases(ctx)]),
    Board(("WzKnightLv",), (), "ActivityGrowthRankBoardView.GetRankData; the constants 0, 1 and 2",
          _in_season(*(("WzKnightLv", [i]) for i in range(3)))),
    Board(("AbyssRank",), ("ScheduleType_Abyss",), "AbyssMainView.OnClickRank; none", _plain("AbyssRank")),
    Board(("Duel", "WzDuel"), ("ScheduleType_Duel",), "DuelController._showRankBoard; none", _plain("Duel", "WzDuel")),
    Board(("WzArena",), ("ScheduleType_WzArena",), "WzArenaMainView.HandleRankBtnClick; the server's war zone",
          _in_season(("WzArena", [0]))),
    Board(("DreamBoss", "WzDreamBoss"), ("Module_DreamBoss",), "DreamBossRankBoardView.GetRankData; the server or the war "
          "zone, then 0 for today to 3 days ago", _dream),
    Board(("MegaBossNormalRank", "MegaBossMonumentRank", "WzMegaBossNormalRank", "WzMegaBossMonumentRank"),
          ("Module_MegaBoss",), "MegaBossMainView.OnClickRankBoard, MegaBossController.OpenMegaBossLeaderBoard; the boss, "
          "Schedule.ParamID; MegaBoss.MegaBossType", _mega),
    Board(("WzBossRushGroup", "WzBossRushSpan"), ("ScheduleType_BossRush",), "BossRushRankBoardView.GetRankData; "
          "BossRush.GroupID and the group's spans", _rush),
    Board(("WzBossRaceWeekly",), ("ScheduleType_BossRace",), "BossRaceController.OpenRankBoard; this week and the last one",
          _race),
    Board(("DisasterRotation", "WzDisasterRotation", "DisasterAllOpen", "WzDisasterAllOpen"), ("ScheduleType_Disaster",),
          "DisasterRankBoardView.GetRankData; DisasterRotation.BossID of the days begun, none when all are open", _disaster),
    Board(("WzEliteChallenge",), ("ScheduleType_EliteChallenge",), "EliteChallengeController.OpenRankBoard; Schedule.ParamID "
          "and the levels of EliteChallenge", _elite),
    Board(("GymChallenge", "WzGymChallenge"), ("ScheduleType_GymChallenge",), "ActivityGymChallengeNode.OnRankBoardClick; the "
          "open stages of gymChallenge.openPanel", _gym),
    Board(("CustomTrial", "WzCustomTrial"), ("ScheduleType_CustomTrial",), "CustomTrialRankBoardView.GetRankData; "
          "Schedule.ParamID", _scheduled("CustomTrial", "CustomTrial", "WzCustomTrial")),
    Board(("Tournament", "WzTournament"), ("ScheduleType_Tournament",), "TournamentController.OpenRankBoard; none",
          _scheduled("Tournament", "Tournament", "WzTournament", lambda param: [0])),
    Board(("Mine", "WzMine"), ("ScheduleType_Mine",), "MineRankBoardView.GetRankData; the schedule's own id",
          lambda ctx: [("WzMine" if _in_zone(ctx, r) else "Mine", [r["ID"]]) for r, _ in _params("Mine")(ctx)[:1]]),
    Board(("WzIdleArena",), ("ScheduleType_IdleArena",), "IdleArenaController.OpenRankBoard; spanID of idleArena.openPanel",
          _idle_arena),
)
_GUILD, _OLD = "a guild's board: its ids are in the panels of batch guild", "no view of the client opens it"
NOT_ASKED = {
    "MagicTalentTower": "the client builds it itself and asks the server for nothing (MagicTalentTowerRankView.RequestRankDatas, "
                        "hu_game_module11.lua 183598-183655, from MagicTalentTowerModel.CreateRankBoardSnapshot, "
                        "hu_game_common3.lua 339989): its content is in magicTalentTower.openPanel. The server refuses it",
    "LocalArenaTopScore": "RankBoardModel.GetRankProxy sends it through localArena.queryTopScore, of batch pvp",
    **dict.fromkeys(("GRaidGuildProgress", "WzGRaidGuildProgress", "GuildBoss", "GuildBossMember", "GuildBossMemberDamage",
                     "WzGuildBoss", "WzGuildBossMember", "GuildWar", "GuildWarMember", "GuildWarMemberSkirmish", "GuildOrder",
                     "GuildExchange", "GuildVaultMemberPrice", "GuildVaultPrice", "GuildVSBossDamageWeekly",
                     "GuildVSAllContribWeekly", "GuildVSDreamContribDaily", "GuildVSStageContribDaily", "GuildVSAllContribDaily",
                     "GuildCoopBossMemberDamage", "WzGuildHarvestGod",
                     "WzProgressionBarGuildContribution"), _GUILD),
    **dict.fromkeys(("ChampionshipPoint", "ChampionshipQualificationR1",
                     "ChampionshipQualificationR2", "ChampionshipKnockout", "ChampionshipGuesser", "DraftWzScore", "DraftScore",
                     "DraftWzBet", "DraftBet", "DraftBetDaily", "AcademyWorldGuild", "AcademyWorldHonor"),
                    "its span or phase is in the panels of batch pvp"),
    **dict.fromkeys(("LocalArenaScore", "LocalArenaTopScorePromotion"),
                    "which of the two the player sees depends on the arena's panel (ArenaModel.GetArenaType), of batch pvp"),
    **dict.fromkeys(("WzHarvestGod", "WzProgressionBarContribution"),
                    "a stage of the harvest god, which HarvestGodModel works out from its panel and the bar's points"),
    **dict.fromkeys(("CatchMatch", "WzCatchMatch", "HSCardDrawScore", "KnowledgeContest",
                     "WzKnowledgeContest", "PackMaster", "WzPackMaster", "CardMaster", "WzCardMaster", "FlowerCeremony",
                     "WzFlowerCeremony"), "its schedule or group is in the panels of batch home"),
    **dict.fromkeys(("MazeMarchRank", "WzMazeMarch"), "the maze's span (MazeUIController.HandlerShowRankBoard), which no reply read so far gives"),
    **dict.fromkeys(("WzStagePoint", "WzTower"), _OLD),
}


def _boards(ctx):
    types, prefix, out = ctx.enum("RankBoardViewType"), "RankBoardViewType_", []
    prime = ZONE % (ctx.svr, ctx.login.user.base.wzID)
    for board in BOARDS:
        if board.gate[:1] and board.gate[0].startswith("ScheduleType_") and not ctx.schedules(board.gate[0][13:]):
            continue
        for view, params in board.give(ctx):
            out.append(Args((types[prefix + view], params), gate=board.gate, prime=prime,
                            label=f"{view} {' '.join(map(str, params))}"))
    return out


def _scrolls(ctx):
    """The rest of each board that has more ranks than its first reply gave: the client sends `Down` once and then holds the
    board to be complete (RankBoardModel.CheckNeedReload, RankStepData.NeedReload)."""
    config, out = ctx.table("RankBoardView"), []
    for a, reply in ctx.asked(("rank", "openPanel")):
        if len(reply.entries) < min(reply.cnt, config.get(a.args[0], {}).get("LimitEnd", 0)):
            out.append(a._replace(args=(*a.args, SCROLL_DOWN), label=f"{a.label}, the rest"))
    return out


# ---- shared lineups ----

def _lists(ctx):
    """[(share type, id, gate, label)] of the open modes."""
    types, out = ctx.enum("ShareLineupType"), []

    def add(name, i, gate):
        if i:
            out.append((types["ShareLineupType_" + name], i, gate, f"{name} {i}"))
    for reply in ctx.replies(("dreamBoss", "openPanel")):
        for c in reply.bossCalendars:
            if c.startTs <= ctx.now < c.endTs:
                add("DreamBoss", c.bossGroup, ("Module_DreamBoss",))
    for _, boss in _params("MegaBoss")(ctx):
        add("MegaBoss", boss, ("Module_MegaBoss",))
    for _, span in _params("BossRush")(ctx):
        add("BossRush", span, ("ScheduleType_BossRush",))
    for r in ctx.schedules("Disaster"):
        for boss in _disaster_bosses(ctx, r)[0]:
            add("Disaster", boss, ("ScheduleType_Disaster",))
    for r in ctx.schedules("BossRace"):
        entry = _entry(ctx, r)
        week = entry and _week(ctx, r, entry)
        group = ctx.table("BossRaceSchedule").get(r["ParamID"], {}).get(week, {}).get("BattleGroupID")
        ids = [i for i, s in ctx.table("BossRaceShare").items() if group and s["BattleGroupID"] == group]
        if len(ids) == 1:   # of more than one the client takes the first in table order, which is not defined
            add("BossRace", ids[0], ("ScheduleType_BossRace",))
    for reply in ctx.replies(("harvestGod", "openPanel")):
        add("HarvestGod", reply.bossID, ("ScheduleType_ProgressionBar",))
    return out


def _first_pages(ctx):
    return [Args((t, i, [], [], 1, False), gate, f"shared {label}") for t, i, gate, label in _lists(ctx)]


def _next_pages(ctx):
    """The page after each full one that was not asked for yet."""
    got = ctx.asked(("share_lineup", "queryLineup"))
    asked = {a.args[:2] + (a.args[4],) for a, _ in got}
    return [a._replace(args=(*a.args[:4], a.args[4] + 1, *a.args[5:]), label=f"{a.label.split(', ')[0]}, page {a.args[4] + 1}")
            for a, r in got if len(r.lineups) + len(r.uids) >= PAGE and a.args[:2] + (a.args[4] + 1,) not in asked]


def _tops(ctx):
    return [Args((t, i), gate, f"top of {label}") for t, i, gate, label in _lists(ctx)]


def _chunks(uids, size):
    return [uids[i:i + size] for i in range(0, len(uids), size)]


def _by_uids(ctx):
    out = []
    for a, reply in ctx.asked(("share_lineup", "queryLineup")):
        for n, part in enumerate(_chunks([u for u in reply.uids if u != ctx.uid], PER_QUERY), 1):
            out.append(Args((*a.args[:2], part), a.gate, f"{a.label}, players part {n}"))
    return out


# ---- the player's own battles, other players, chat ----

def _own_battles(ctx):
    types, out = ctx.enum("ShareLineupType"), []
    for name, module, gate, bt in (("MegaBoss", "megaBoss", "Module_MegaBoss", str),
                                   ("BossRush", "bossRush", "ScheduleType_BossRush", lambda b: b.btID),
                                   ("HarvestGod", "harvestGod", "ScheduleType_ProgressionBar", str)):
        for n, reply in enumerate(ctx.replies((module, "openPanel")), 1):
            ids = [bt(b) for b in reply.btIDs]
            if ids:
                out.append(Args((types["ShareLineupType_" + name], ids), (gate,), f"own battles of {name}, panel {n}"))
    return out


def _friends(ctx):
    return [Args((part,), label=f"friends part {n}") for n, part in enumerate(_chunks(list(ctx.login.friendIDs), USERS), 1)]


def _self(ctx):
    return [Args((ctx.uid,), label="the player's own page")]


def _friends_zones(ctx):
    known = bool(ctx.login.friendIDs) or bool(ctx.login.guildInfo.gid)
    return [Args((), label="friends' zones")] if known else []


def _vote_final(ctx):
    """HeroVoteNet.ReqAcquaintanceVoteInfo sends in the final phase only, and not in the lock time at its start."""
    final, out = ctx.enum("HeroVotePhase")["HeroVotePhase_Finals"], []
    for r in ctx.schedules("HeroVote"):
        entry = _entry(ctx, r)
        start = entry and (entry.modifiedActiveTs or entry.openTs + r["ActiveDays"] * DAY)
        for _, phase in sorted(ctx.table("HeroVotePhase").get(r["ParamID"], {}).items()) if entry else ():
            end = start + phase["Days"] * DAY
            lock = ctx.table("HeroVote").get(r["ParamID"], {}).get("SwitchTime", 0)
            if phase["Phase"] == final and start + lock < ctx.now < end:
                out.append(Args((), label="hero vote, final phase", prime=VOTE))
            start = end
    return out


VOTE = ("local n = ed.Mvc.GetProxy(ed.HeroVoteNet); n.model = {IsInDebriefPeriod = function() return false end, "
        "IsInLockPeriod = function() return false end, GetCurrentPhase = function() return enum.HeroVotePhase.Finals end}")


def _channels(ctx):
    row = ctx.table("ChatChannelLanguage").get(ctx.login.user.base.lang)
    return [Args(([row["LanguageChannel"]],), label="channels of the account's language")] if row else []


def _tops_of_phase(ctx):
    typ = ctx.enum("RankBoardType")["RankBoardType_WzEpStagePhase"]
    return [Args((typ, 1, None, [n]), label=f"best player of phase {n}") for n in _phases(ctx)[:1]]


def _first_pass(ctx):
    """Group 1 is the server's and 2 the war zone's (TournamentRankBoardView.OnClickReward)."""
    return [Args((g,), label=f"first pass group {g}")
            for g in sorted({2 if _in_zone(ctx, r) else 1 for r in ctx.schedules("Tournament")})]


def _none(ctx):
    return []


SHARED, SHARE_LIST = ("dreamBoss", "openPanel"), ("share_lineup", "queryLineup")
_HELD = (("harvestGod", "openPanel"), SHARED)
SOURCES = (
    Source(("rank", "openPanel"), "boards", "config", "the boards of BOARDS that are open, with the parameters each view "
           "gives; the server's id and user.base.wzID for the six types GetSendParams adds one to", 80, 20, _boards,
           needs=(("gymChallenge", "openPanel"), ("idleArena", "openPanel")), prime=SCENE),
    Source(("rank", "scroll"), "rest", "reply", "the boards asked whose cnt, up to RankBoardView.LimitEnd, is above the entries "
           "given", 80, 20, _scrolls, needs=(("rank", "openPanel"),), prime=SCENE),
    Source(("rank", "getTopUSummaries"), "phase", "config", "the constant type WzEpStagePhase and the running phase of "
           "SeasonPhase (IdleStageController.HanldeReqRankTop)", 1, 20, _tops_of_phase),
    Source(("rank", "queryRankSummaryList"), "presidents", "reply", "the presidents of the first guilds of a guild board "
           "(GVERankBoardView.RefreshTopAvatarSetData), and no guild board is asked here (NOT_ASKED)", 0, 20, _none),
    Source(("rank", "openMemberPanel"), "guild boards", "reply", "a guild board's type and its match or span, from the panels "
           "of batch guild", 0, 20, _none),
    Source(("rank", "querySelf"), "guesser", "reply", "the span of the championship, and only for a player who takes part in "
           "its guessing (ChampionshipRankRewardView._reqGuessRank): from the panel of batch pvp", 0, 20, _none),
    Source(SHARE_LIST, "lists", "config", "the share type and id of each open mode: the calendar of dreamBoss.openPanel, "
           "Schedule.ParamID, DisasterRotation, BossRaceShare, harvestGod.openPanel's bossID", 30, 20, _first_pages, needs=_HELD),
    Source(SHARE_LIST, "pages", "reply", "the next page of a list whose last page was full", 20, 20, _next_pages,
           needs=(SHARE_LIST,)),
    Source(("share_lineup", "topX"), "lists", "config", "the same types and ids", 30, 20, _tops, needs=_HELD),
    Source(("share_lineup", "queryByUIDs"), "players", "reply", "the uids that share_lineup.queryLineup names without a lineup, "
           "without the player's own, 20 at a time", 100, 20, _by_uids, needs=(SHARE_LIST,)),
    Source(("btrecord", "queryLineup"), "own battles", "reply", "btIDs of the panels of the bosses, with their share type",
           12, 20, _own_battles, needs=(("megaBoss", "openPanel"), ("bossRush", "openPanel"), ("harvestGod", "openPanel"))),
    Source(("btrecord", "queryLineups"), "broadcast", "reply", "the battles an academy cup broadcast shows "
           "(ACupBroadcastComp.RequestAndApplyLineups): from the panels of batch pvp", 0, None, _none),
    Source(("btrecord", "queryBtRecord"), "listed ids", "reply", "the battle ids of the lists; which of them are stored already "
           "only the records store knows, so its session gives them", 0, None, _none),
    Source(("btrecord", "recommendBtRecord"), "groups", "config", "the battle groups whose records button the client shows; "
           "tools.fetch_records resolves them", 0, 20, _none),
    Source(("firstPass", "openPanel"), "groups", "config", "TournamentConfig's two groups, by whether the tournament opened in "
           "the season", 2, 20, _first_pass),
    Source(("social", "openUserDetailPanel"), "own page", "login", "the player's own uid", 1, 20, _self),
    Source(("social", "queryUSummaryList"), "friends", "login", "friendIDs, at most 100 at a time", 4, 20, _friends),
    Source(("zoneGroup", "queryFriendsMaxZone"), "friends", "login", "friendIDs or the player's guild: without either the "
           "client does not send it (GetUnlockZoneMemberCount)", 1, 20, _friends_zones),
    Source(("hero_vote", "queryAcquaintance"), "final phase", "config", "HeroVotePhase.Days from the start of the open vote, "
           "and HeroVote.SwitchTime", 1, 20, _vote_final),
    Source(("chat", "queryChatChannels"), "language", "login", "user.base.lang through ChatChannelLanguage.LanguageChannel; the "
           "client adds the second languages of its own settings, which the login does not hold", 1, 20, _channels),
    Source(("social", "queryLike"), "after a battle", "reply", "sent for the result of a dark invasion only, and no reply shows "
           "that one was fought", 0, 20, _none),
    Source(("msgBoard", "queryTopic"), "boards", "reply", "a message board on the map the player opens, or the owner of the "
           "homestead visited", 0, 20, _none),
    Source(("msgBoard", "queryMessages"), "pages", "reply", "the board that is open, and its last message", 0, 20, _none),
)

ROWS = (
    Row("rank", "openPanel", "1112/1", "cs_common.Up_RankOpenPanel", {"openPanel": {"typ": 107, "params": [1]}},
        "read-only",
        "READ IN CODE: sent when a board opens and before it scrolls (RankBoardModel.ReqRankDatas); the handler hands "
        "the ranks to RankBoardModel.InitStepData, which stores them and fires ReLoadRankBoard. The reply holds the "
        "ranks, the player's own rank and the number of ranks, no reward field. The arguments: module docstring",
        sender="RankProxy.ReqOpenRankBoard", args=(107, [1]), code=("RankBoardModel.GetSendParams",
        "RankBoardModel.InitStepData", "BaseRankBoardView.InitaRankData", "BaseRankBoardView.GetRankboardParams"),
        digest="e3891c2b440183eb", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("rank", "scroll", "1112/2", "rank.Up_Scroll", {"scroll": {"typ": 107, "scrollTyp": 2, "params": [1]}},
        "read-only",
        "READ IN CODE: the same board after its first ranks (RankBoardModel.CheckNeedReload, ReqAllData); the handler "
        "hands the ranks to RankBoardModel.ReloadStepData, which stores them; the reply has the fields of openPanel's",
        sender="RankProxy.ReqGetAllRankBoardData", args=(107, [1], 2), code=("RankBoardModel.GetSendParams",
        "RankBoardModel.CheckNeedReload", "RankBoardModel.ReqAllData", "RankBoardModel.ReloadStepData"),
        digest="ec1a3e4e12221228", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("rank", "queryRankSummaryList", "1112/3", "rank.Up_QueryRankSummaryList", {"queryRankSummaryList": {"uids":
        [1]}}, "read-only",
        "READ IN CODE: names the presidents of the first guilds of a board (GVERankBoardView.RefreshTopAvatarSetData) "
        "and the players a board lacks (RankBoardModel.CheckNeedReload); the handler hands them to the view",
        sender="RankProxy.ReqUSummeryList", args=([1],), code=("RankBoardModel.CheckNeedReload",),
        digest="75ef888453d58ddd", others=True),
    Row("rank", "getTopUSummaries", "1112/4", "rank.Up_GetTopUSummaries", {"getTopUSummaries": {"typ": 70, "topCnt": 1,
        "params": [1]}}, "read-only",
        "READ IN CODE: the best player for a banner (IdleStageController.HanldeReqRankTop, "
        "ActivityGrowthDetail.RequestOpenGrowthPanel, ChampionshipMainView._refreshGambleRankHead, "
        "MilestoneProxy.RequestOpenMilestonePanel); each handler stores or shows the players",
        sender="RankProxy.ReqGetTopUSummaries", args=(70, 1, None, [1]), gate=("Module_Stage",),
        code=("StageModel.UpdateStageEndlessTopInfo",), digest="81ceb82458f5b136", others=True),
    Row("rank", "openMemberPanel", "1112/5", "cs_common.Up_RankOpenPanel", {"openMemberPanel": {"typ": 66, "params":
        [1]}}, "read-only",
        "READ IN CODE: sent alone: a guild's board (RankBoardModel.ReqRankDatas for the types of "
        "RankBoardUtils.typeIsLocal, GuildWarPlayerRewardView.InitView); the handler hands the ranks to its caller. "
        "The settlement of the guild's bosses goes on to take a reward by a request of its own "
        "(GuildCoopBossSettleHandler._openSettleView)",
        sender="RankProxy.ReqOpenMemberPanel", args=(66, [1]), code=("RankBoardModel.InitStepData",),
        digest="8715c724a5f0813a", others=True),
    Row("rank", "querySelf", "1112/6", "cs_common.Up_RankQuerySelf", {"querySelf": {"typ": 98, "params": [1]}},
        "read-only",
        "READ IN CODE: the player's own rank among the guessers of a championship "
        "(ChampionshipRankRewardView._reqGuessRank); the handler hands the rank and the points to the view",
        sender="RankProxy.ReqQuerySelf", args=(98, [1]), code=("RankBoardModel.GetSendParams",),
        digest="e2c7416440db891b",
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}"),
    Row("share_lineup", "topX", "1116/1", "share_lineup.Up_Key", {"topX": {"id": 1, "type": 6}}, "read-only",
        "READ IN CODE: the shared lineups shown beside a battle (SharerankTips.RequestTopData, "
        "IdleArenaShareTips._requestTopData); the handler gives each lineup its type and id and hands them to the "
        "view (ShareRankModel.FormatLineup)",
        sender="ShareRankNet.ReqTopShareRank", args=(6, 1), code=("ShareRankNet._send", "ShareRankModel.FormatLineup"),
        digest="2b9fcfa3469c262f", others=True),
    Row("share_lineup", "queryLineup", "1116/2", "share_lineup.Up_QueryLineup", {"queryLineup": {"orderByMatchDegree":
        False, "excludeHeroIDs": {}, "type": 6, "id": 1, "includeHeroIDs": {}, "pageID": 1}}, "read-only",
        "READ IN CODE: one page of the lineups shared for a boss, in full or as uids "
        "(ShareRankListData.RequestUIDList); the handler adds them to the list shown. Sharing is share, a request of "
        "its own",
        sender="ShareRankNet.ReqShareRankList", args=(6, 1, [], [], 1, False), code=("ShareRankNet._send",
        "ShareRankListData.RequestUIDList", "ShareRankListData.AddLineupsToRankList", "ShareRankListData.AddWaitUid"),
        digest="03d0db6fc9fac6d3", others=True),
    Row("share_lineup", "queryByUIDs", "1116/6", "share_lineup.Up_QueryByUIDs", {"queryByUIDs": {"id": 1, "uids": [1],
        "type": 6}}, "read-only",
        "READ IN CODE: the lineups of the players a page names by uid, at most 20 at a time and without the player's "
        "own (ShareRankListData.RequestUIDInfo, AddWaitUid); the handler adds them to the list shown",
        sender="ShareRankNet.ReqQueryShareListByUIDs", args=(6, 1, [1]), code=("ShareRankNet._send",
        "ShareRankListData.RequestUIDInfo", "ShareRankListData.AddWaitUid", "ShareRankListData.AddLineupsToRankList"),
        digest="52fb688248e1f416", others=True),
    Row("share_lineup", "share", "1116/3", "share_lineup.Up_Share", {"share": {}}, "changes",
        "READ IN CODE: shares a lineup of the player with everybody (ShareRankNet.ReqShareRank); the handler adds it "
        "to the player's own shares (ShareRankModel.AddSelfShareLineup)"),
    Row("btrecord", "queryBtRecord", "1019/1", "string", {"queryBtRecord": "x"}, "read-only",
        "READ IN CODE: one recorded battle by its id (BattleRecordProxy.ReqBattleRecordData, "
        "ArenaProxy.ReqOpenDefenceView, ObjectProxy.ReqBattleRecord); every handler hands the record to its caller, "
        "which shows it",
        sender="BattleRecordProxy.ReqBattleRecordData", args=("x",), code=("ObjectProxy.ReqBattleRecord",),
        digest="e4ea5f468a9bdc11", others=True),
    Row("btrecord", "queryLineup", "1019/5", "btrecord.Up_QueryLineup", {"queryLineup": {"typ": 3, "btIDs": ["x"]}},
        "read-only",
        "READ IN CODE: the lineups of battles by their ids (BossChallengeRecordView.ShowBossInfo, "
        "MegaBossChallengeRecordView.GetLintups, GuildCoopBossRecordView._requestLineups); the handler hands them to "
        "the view",
        sender="BattleRecordProxy.ReqChallengeRecord", args=(3, ["x"]), digest="7c565cb876e04a64", others=True),
    Row("btrecord", "queryLineups", "1019/6", "btrecord.Up_QueryLineups", {"queryLineups": {"typ": 7, "entries":
        [{"uid": 1, "btIDs": ["x"]}]}}, "read-only",
        "READ IN CODE: the lineups of several players' battles, for a broadcast "
        "(ACupBroadcastComp.RequestAndApplyLineups); the handler hands them to the view",
        sender="BattleRecordProxy.ReqChallengeRecords", args=(7, [{"uid": 1, "btIDs": ["x"]}]),
        digest="2737f09828823d71", others=True),
    Row("btrecord", "recommendBtRecord", "1019/3", "btrecord.Up_RecBtRecord", {"recommendBtRecord": {"btGroupID": 1,
        "checkOwnedLineup": True}}, "read-only",
        "READ IN CODE: the records recommended for a battle (BattleRecordController.HandleRecordShow, "
        "HandleRecordMapShow, RefreshBattleRecordList); the handler stores the list (BattleRecordModel.InitData). The "
        "sender reads the group from the battle it is given",
        sender="BattleRecordProxy.ReqOpenBattleRecordView", args=("1", None, True),
        code=("BattleRecordModel.InitData",), digest="32d18ba8040f0f47", others=True,
        prime="ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}; string.GetBattleGroup = "
              "tonumber"),
    Row("firstPass", "openPanel", "1128/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: the first players to reach each goal and the rewards already taken "
        "(RankBoardController.OnShowFirstPassRewardView, from TournamentRankBoardView.OnClickReward); the handler "
        "stores them. A reward is taken by recvReward, a request of its own",
        sender="RankBoardFirstPassRewardProxy.ReqOpenPanel", args=(1,), gate=("ScheduleType_Tournament",),
        code=("RankBoardFirstPassRewardModel.UpdateOpenPanelData",), digest="1d17edcf6ea24ed5", others=True),
    Row("hero_vote", "queryAcquaintance", "1134/4", "msg.Empty", {"queryAcquaintance": {}}, "read-only",
        "READ IN CODE: the votes of friends, for the comments that fly by (HeroVoteFinalStage.OnDanmakuInitFinish); "
        "the handler stores them (HeroVoteModel.SetAcquaintanceVoteInfos). The sender does nothing outside the final "
        "phase, so prime stands in for the three answers of its model",
        sender="HeroVoteNet.ReqAcquaintanceVoteInfo", gate=("ScheduleType_HeroVote",), code=("HeroVoteNet._send",
        "HeroVoteModel.SetAcquaintanceVoteInfos", "HeroVoteModel.GetCurrentPhase", "HeroVoteModel.IsInLockPeriod"),
        digest="e2115b30ab98c852", others=True,
        prime="local n = ed.Mvc.GetProxy(ed.HeroVoteNet); n.model = {IsInDebriefPeriod = function() return false end, "
              "IsInLockPeriod = function() return false end, GetCurrentPhase = function() return "
              "enum.HeroVotePhase.Finals end}"),
    Row("social", "openUserDetailPanel", "1152/1", "int64", {"openUserDetailPanel": 1}, "read-only",
        "READ IN CODE: the page of a player (PlayerProxy.ReqShowPlayerInfo, PlayerController.OpenPlayerCardView); the "
        "handler fires OnQueryUserInfo and hands the page to its caller. None of its 24 reply fields and no reply of "
        "social or profile tells of a visitor, and no function of the client reads one; only the player's own page is "
        "asked here",
        sender="PlayerProxy.ReqQueryUserInfo", args=(1,), code=("PlayerProxy.ReqShowPlayerInfo",
        "PlayerController.OpenPlayerCardView"), digest="b840a3f753def34a", others=True, text=True),
    Row("social", "queryUSummaryList", "1152/2", "social.Up_QueryUSummaryList", {"queryUSummaryList": {"uids": [1]}},
        "read-only",
        "READ IN CODE: names and levels of players by uid (UserModel._reqUsers); the handler stores them "
        "(UserModel.ReceiveUsers)",
        sender="PlayerProxy.ReqUser", args=([1],), code=("UserModel._reqUsers", "UserModel.ReceiveUsers"),
        digest="abaa19088164ec4c", others=True),
    Row("social", "queryLike", "1152/8", "enumx.SocialLikeMode", {"queryLike": 1}, "read-only",
        "READ IN CODE: the players liked (HomesteadDarkInvasionResultView._showPlayers); the handler hands their uids "
        "to the view. A like is likeDualCapture, a request of its own",
        sender="PlayerProxy.ReqQueryUserLikeInfo", code=("HomesteadDarkInvasionResultView._showPlayers",),
        digest="71e7ac491480885c", others=True),
    Row("social", "queryLikeRecords", "1152/10", "enumx.SocialLikeMode", {"queryLikeRecords": 1}, "read-only",
        "READ IN CODE: who liked the player, by date (PlayerLikeRecordView.SetData); the handler hands the records to "
        "the view, and no mark belongs to them. Always: the view opens from the player's own page without a condition "
        "(PlayerController.OpenLikeRecordView)",
        sender="SocialBehaviorModel.ReqQueryLikeRecords", args=(1,), gate=("Always",),
        code=("PlayerLikeRecordView.SetData", "PlayerController.OpenLikeRecordView"), digest="603aff4f53667bd5",
        others=True),
    Row("social", "queryUAndHSSummaryList", "1152/11", "social.Up_QueryUAndHSSummaryList", {"queryUAndHSSummaryList":
        {}}, "never",
        "READ IN CODE: no function of the client sends this request",
        why="no sender", others=True),
    Row("zoneGroup", "queryFriendsMaxZone", "1070/4", "msg.Empty", {"queryFriendsMaxZone": {}}, "read-only",
        "READ IN CODE: how far the friends are on the map (MapFuzzySelectModel.GetUnlockCountByZone); the handler "
        "stores the zones. The client sends it only to a player with friends or a guild (GetUnlockZoneMemberCount)",
        sender="PlayerProxy.GetUnlockZoneMemberInfo", code=("MapFuzzySelectModel.GetUnlockCountByZone",
        "MapFuzzySelectModel.GetUnlockZoneMemberCount"), digest="848e85fb8fa5e955", others=True),
    Row("chat", "queryChatChannels", "1087/1", "chat.Up_QueryChatChannels", {"queryChatChannels": {"langs": [1]}},
        "read-only",
        "READ IN CODE: the channels to choose from, by language (ChatTitleSubView._onChangeChannelClicked); the "
        "handler stores them with the player's own (ChatModel.InitGlobalChannels). Changing the channel is a request "
        "of its own",
        sender="ChatNet.QueryGlobalChannels", args=([1],), gate=("Module_ChannelChat",), code=("ChatNet._send",
        "ChatModel.InitGlobalChannels"), digest="0ce53f37afaf0c04"),
    Row("msgBoard", "queryTopic", "1154/2", "msg_board.TopicType", {"queryTopic": {"objId": 1}}, "read-only",
        "READ IN CODE: a message board with its newest and best messages (MsgBoardModel.RequestMsgBoardInfo); the "
        "handler stores it. Likes, messages and reports are requests of their own",
        sender="MsgBoardProxy.ReqTopic", args=(1, False, None), code=("MsgBoardModel.RequestMsgBoardInfo",),
        digest="8380f6d058783fdd", others=True, text=True),
    Row("msgBoard", "queryMessages", "1154/1", "msg_board.Up_QueryMessage", {"queryMessages": {"typ": {"objId": 1},
        "pageSize": 20}}, "read-only",
        "READ IN CODE: the next messages of a board (MsgBoardModel.RequestMsgBoardMessage); the handler stores them",
        sender="MsgBoardProxy.ReqMessages", args=(1, None, 20), code=("MsgBoardModel.RequestMsgBoardMessage",
        "MsgBoardModel.SetMsgBoardMessage"), digest="91e285db0a6ab32a", others=True, text=True),
    Row("msgBoard", "querySelf", "1154/3", "msg_board.Up_QuerySelf", {"querySelf": {}}, "changes",
        "ASSUMED: each own message has a red mark (redPoint) that the client only reads "
        "(MsgBoardModel.CheckMyMsgRedDot, MsgBoardMineCell.SetData), and no request takes it off, so listing the "
        "messages may be what does. READ IN CODE: the handler only stores the messages (MsgBoardModel.SetMyMsg)",
        text=True),
    Row("msgBoard", "edit", "1154/5", "msg_board.Up_EditComment", {"edit": {}}, "never",
        "READ IN CODE: the new text of a message the player types (MsgBoardProxy.ReqEditComment)",
        why="typed"),
    Row("friend", "openManagePanel", "1043/2", "msg.Empty", {"openManagePanel": {}}, "changes",
        "ASSUMED: the client has no request that takes off the server's mark Friend_Apply; it only answers its coming "
        "and going (FriendController.UpdateRedDot, RemoveRedDot), so opening the page of applications may be what "
        "clears it. READ IN CODE: the handler only stores the applicants and the player recommended "
        "(FriendModel.InitOpenManageData)",
        others=True),
    Row("friend", "searchUser", "1043/5", "string", {"searchUser": ""}, "never",
        "READ IN CODE: a text the player types (FriendSearchComponent.OnSearchBtnClick)",
        why="typed", others=True),
    Row("friend", "acceptAllApplies", "1043/8", "msg.Empty", {"acceptAllApplies": {}}, "changes",
        "READ IN CODE: accepts every application (FriendProxy.ReqAcceptAllApplies); the handler adds the friends "
        "(FriendModel.OnAcceptAllApplies)"),
    Row("friend", "recommendFriend", "1043/13", "msg.Empty", {"recommendFriend": {}}, "changes",
        "READ IN CODE: takes the next recommended player and uses up one of a limited number of searches (refreshCD "
        "into FriendModel.recommendTimes, against ParamCD FriendRecommendRefresh in FriendCell.OnRefreshBtnClick)"),
    Row("friend", "receiveGift", "1043/15", "int64", {"receiveGift": 0}, "changes",
        "READ IN CODE: takes a friend's gift and counts it (FriendProxy.ReqReceiveGift)"),
)
