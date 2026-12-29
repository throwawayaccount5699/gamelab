"""Which battles a day has: the targets of the day sheet, resolved as the search commands resolve them (SRV-19).

Why: "what do I play today, and with which team" needs the boss, the week and the open floors of a date, and the
standard level a search was run at. `tools.modes` works them out for one mode at a time, on the way to a search. These
functions give the same as data, and `tools.today sheet` prints them with the saved teams (`gamelab.web.today.join`).

How: `realm`, `hunt` and `dura` call the helpers that `tools.modes.dream_realm`, `dream_hunt` and `dura` call, in the same
order (READ IN CODE there and in `tools.info.realm_rows`, `hunt_line`), and turn each `ValueError` into the row's `why`.
Nothing here is a second rule: `--verify` runs the commands with `--show` and compares the keys they print.
`legend` gives a row per season tower that is open on the date, with the helpers of `tools.modes.legend_trial`. The server
says which are open today (`openTypes` of a login, `isOpen` of the panel reply); for a day without either the weekdays of the
tower's own rule text decide (`Tower.DisplayRule`, READ IN CONFIG), and a text that names none gives a `why`, never a guess.

`ascent` gives the floors of the Stellar Ascent phase of the date by `tools.raid.pick_day`, and no row when no raid is open. Its
finished floor is in the mode's own panel reply only (READ IN CODE `GetFinishedFloorIndex`, hu_game_module8.lua 146903-146931: a
floor of an earlier phase counts as none); without one the row starts at floor 1 and `source` is empty.

`lord` gives the Primal Lord that is open by `tools.primal.open_boss`; its end is the last fighting day that rule gives (ASSUMED there).

Progress (`_progress`): a tower's finished floor is the newest of the login's, the panel reply's and the one the maintainer
stated with `tools.today at`; at equal times the higher. `source` names it, `source_ms` is its time.

A row is a dict of ids and times without a uid: `mode`, `date` (ISO), `source_ms` (the server time of the login or panel
reply it was read from), the key of its battle (`gamelab/web/today.py`) and what the screen says beside it; or `mode`, `date`,
`step` (which part refused) and `why`. `closed` marks a mode with no schedule open on that day: it is no gap in the sheet,
but it is not resolved either.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gamelab.no_battle import VARIABLE as NO_BATTLE
from gamelab.paths import ensure_outside_repo
from gamelab.web import modes as saved
from gamelab.web import today as web_today
from tools import almanac_rows, frontier, info, modes, phase_buff, primal, raid, stage_lines, today_rows

MODES = ("dream-realm", "dura", "dream-hunt")  # a row each day; the rows of `legend` come after them
REPO = Path(__file__).resolve().parent.parent
CHILD_TIMEOUT = 600
VERSION = web_today.VERSION
EVENT_DAYS, MAX_EVENTS, MAX_LINES = 7, 8, 30
ENDS = (almanac_rows.CLOSES, almanac_rows.EXPIRES, almanac_rows.SEASON_END, almanac_rows.PHASE_END)
# the counter of a mode's free attempts; Dura's Trials has none
ATTEMPTS = {"dream-realm": "ParamCD_DreamBossDailyTicket", "dream-hunt": "ParamCD_BossRaceBattleCD",
            "primal-lord": "ParamCD_MegaBossDailyTicket"}
COUNTER_KEYS = ("name", "mode", "noun", "role", "kind", "state", "left", "max", "lost", "seen_ms", "next_refresh", "open",
                "mode_closes")


class _Refused(Exception):
    """A helper refused: `step` names the part, the text is the helper's."""

    def __init__(self, step, text):
        super().__init__(text)
        self.step = step


def _ask(step, helper, *args):
    try:
        return helper(*args)
    except ValueError as e:
        raise _Refused(step, str(e)) from None


def _row(mode, date, build):
    """The row of `build()`, or the one that says why there is none."""
    row = {"mode": mode, "date": date.isoformat()}
    try:
        return {**row, **build()}
    except _Refused as e:
        return {**row, "step": e.step, "why": str(e), **({"closed": True} if e.step == "closed" else {})}


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).date()


def _open(ids, user, when):
    """Whether the login has an open schedule entry of one of `ids` at `when`."""
    return any(s.id in ids and info.judge(s, when) == info.OPEN for s in user.schedules)


def realm(reply, cfg, user, date):
    """The Dream Realm row of `date`: `reply` is `tools.modes.newest_reply`'s (message, svrMs, folder) or None."""
    def build():
        if reply is None:
            raise _Refused("panel", "no Dream Realm panel reply in the folders read")
        panel, ms, _folder = reply
        group, how = _ask("calendar", modes.pick_group, [(c.startTs, c.bossGroup) for c in panel.bossCalendars], date)
        season = panel.dreamBoss.seasonType
        bosses, std_rows = modes.read_dream_config(cfg, group, season)
        if bosses is None:
            raise _Refused("config", f"BossGroup {group} is not in the game's DreamBoss config")
        entry = next((g for g in panel.dreamBoss.groups if g.bossGroup == group), None)
        level, _server, _why = _ask("level", modes.pick_level, entry.level if entry else None,
                                    entry.recvdDamageRewardIDs if entry else (), [r for _, r in bosses], len(bosses))
        opened = user.base.enterSeasonTs
        if not opened:
            raise _Refused("season", "the login has no season open time")
        if not season:
            raise _Refused("season", "the panel reply names no season")
        std, _n = _ask("standard", modes.pick_std_level, std_rows, modes.day_number(opened, modes.day_ts(date)), season)
        return {"boss": bosses[level - 1][0], "std_level": std, "level": level, "levels": len(bosses), "group": group,
                "note": how if how.startswith("ASSUMED") else "", "source_ms": ms,
                # a kill opens the level above (docs/sim/optimizer.md, Dream Realm brief, field 1)
                "next": {"boss": bosses[level][0], "std_level": std, "level": level + 1} if level < len(bosses) else None}
    return _row("dream-realm", date, build)


def hunt(user, cfg, when, login_ms=0):
    """The Dream Hunt row at `when` (seconds) for the login `user`."""
    def build():
        rows, weeks = modes.read_hunt_config(cfg)
        # the rule of the mode's counter (`today_rows.OPEN_BY`): the client lets nobody in before the start day or in the debrief
        mine = [(s, rows[s.id][1:]) for s in user.schedules if s.id in rows]
        at = [today_rows.schedule_at("BossRace", s, days, when) for s, days in mine]
        if not any(x.is_open for x in at):
            if any(x.phase == today_rows.PAST_DEBRIEF for x in at):
                raise _Refused("closed", "Dream Hunt is over: it is in its debrief days")
            later = [t for t in (today_rows.schedule_period(s, days)[0] for s, days in mine) if t > when]
            raise _Refused("closed", f"Dream Hunt opens on {_day(min(later))}" if later else "no Dream Hunt schedule is open")
        sid, span, week, group, std = _ask("week", modes.hunt_battle, rows, weeks, modes.hunt_entries(user), when)
        return {"group": group, "std_level": std, "schedule": sid, "span": span, "week": week, "weeks": max(weeks[span]),
                "closes": next(x.close_ts for (s, _days), x in zip(mine, at) if s.id == sid), "source_ms": login_ms}
    return _row("dream-hunt", _day(when), build)


def read_sweep(lua):
    """{schedule day: OverwhelmMaxFloor} of IdolTowerPeriod, 0 for an empty cell: every floor above the finished one up to
    that number can be swept, with no battle and no check of power in the client (docs/sim/rules.md, "Dura's sweep")."""
    rows = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('IdolTowerPeriod') end)
      local rows = {}
      for day, r in pairs(ed.getDataTable('IdolTowerPeriod')) do rows[#rows + 1] = {day, r.OverwhelmMaxFloor or 0} end
      return rows
    end""")()
    return {int(v[1]): int(v[2]) for v in rows.values()}


def _progress(unit, season, found, stated, since=0):
    """{`unit`, `season`, `done`, `source`, `source_ms`} of the newest of `found` [(ms, source, floor)] and of the floor `stated`
    {unit: (ms, floor, season)} for this unit; `done` None when nobody says. A stated floor of another season is another floor, and
    one from before `since`, the newest login or reply of this season, is not used even when that does not list the tower."""
    ms, floor, of = stated[unit] if unit in stated else (0, 0, None)
    if of == season and ms >= since:
        found = [*found, (ms, "stated", floor)]
    ms, source, done = web_today.newest_progress(found) or (0, "", None)
    return {"unit": unit, "season": season, "done": done, "source": source, "source_ms": ms}


def _dura_progress(tower, opened, user, reply, login_ms, stated):
    """`_progress` of a tower of Dura's Trials; its season is the time its schedule opened."""
    def of(infos):
        return next((b.maxFinishedFloor for b in infos if b.id == tower), 0)
    found = [(login_ms, "login", of(user.idolTower.baseInfos))]
    if reply:
        found.append((reply[1], "panel", of(reply[0].trialBaseInfos)))
    return _progress(f"dura-{tower}", opened, found, stated)


def dura(user, reply, cfg, when, login_ms=0, stated=()):
    """The row of Dura's Trials at `when`: the day's tower, the floors to sweep (`sweep`: [first, last] or None) and the open
    floors above both those and the finished one (`_progress`). At the cap `floors` is empty and `next_unlock` is the date of the
    next schedule day that opens a floor (None: there is none)."""
    def build():
        period, towers, ids = modes.read_idol_config(cfg)
        if not _open(ids, user, when):
            raise _Refused("closed", "no schedule of Dura's Trials is open")
        sid, opened = _ask("closed", modes.idol_schedule, ids, {s.id: (s.openTs, s.closeTs) for s in user.schedules}, when)
        day = modes.day_of(opened, when)
        if day not in period:
            raise _Refused("tower", f"IdolTowerPeriod has no row for day {day}")
        tower = period[day]
        rows = towers.get(tower)
        if not rows:
            raise _Refused("tower", f"tower {tower} is not in IdolTowerFloor")
        cap = modes.tower_cap(rows, day)
        at = _dura_progress(tower, opened, user, reply, login_ms, stated)
        done = at["done"]
        limit = read_sweep(cfg).get(day, 0)
        first, last, _notes = modes.pick_range(max(done, limit), cap, max(rows), None, None, tower, rows)
        later = modes.next_unlock(rows, day) if first > last else None
        return {**at, "tower": tower, "schedule": sid, "day": day, "cap": cap, "closes": next(s.closeTs for s in user.schedules if s.id == sid),
                "sweep": [done + 1, limit] if limit > done else None,
                "floors": [[n, rows[n][0]] for n in range(first, last + 1)],
                "next_unlock": later and (_day(when) + timedelta(days=later - day)).isoformat()}
    return _row("dura", _day(when), build)


_WEEKDAY = {f"\u5468{c}": n for n, c in enumerate("\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u65e5", 1)} | {"\u5468\u5929": 7}


def weekdays(text):
    """The ISO weekdays (Monday 1) of a `Tower.DisplayRule`, day names joined by `/`; ValueError for any other text."""
    names = [x.strip() for x in str(text or "").split("/")]
    if not all(x in _WEEKDAY for x in names):
        raise ValueError("the tower's rule text names no weekdays that are read here")
    return {_WEEKDAY[x] for x in names}


def read_legend(lua):
    """What `legend` needs of the config, by the readers of `tools.modes.legend_trial`: {`season`, `towers` {tower: {floor:
    (battle group, rule, condition)}}, `phases`, `opened` (the season's open time), `rules` {tower: `Tower.DisplayRule`}}."""
    season, towers, _races, _units = modes.read_legend_config(lua)
    rules = lua.eval("""function(season)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Tower') end)
      local rows = {}
      for tower, r in pairs((ed.getDataTable('Tower') or {})[season] or {}) do rows[#rows + 1] = {tower, r.DisplayRule or ''} end
      return rows
    end""")(season)
    return {"season": season, "towers": towers, "phases": phase_buff.load_config(lua, season)["phases"],
            "opened": modes.read_season_open(lua, season), "rules": {int(v[1]): str(v[2]) for v in rules.values()}}


def _legend_said(user, reply, season, login_ms):
    """[(ms, source, {tower: finished floor}, the open towers)] of the login and the panel reply, each only when it is of
    the config's season: the floors of another season are other floors."""
    out, mine = [], getattr(user, "tower", None)
    if mine is not None and mine.seasonType == season:
        out.append((login_ms, "login", {int(t.typ): t.level for t in mine.towers}, {int(t) for t in mine.openTypes}))
    if reply and reply[0].seasonType == season:
        entries = [(int(x.tower.typ), x.tower.level, x.isOpen) for x in reply[0].towerEntries]
        out.append((reply[1], "panel", {t: n for t, n, _open in entries}, {t for t, _n, is_open in entries if is_open}))
    return out


def _legend_progress(tower, season, said, stated):
    found = [(ms, source, levels[tower]) for ms, source, levels, _open in said if tower in levels]
    return _progress(f"legend-{tower}", season, found, stated, max((x[0] for x in said), default=0))


def _legend_cap(tables, tower, when):
    phase = phase_buff.phase_at(tables["phases"], when)
    if phase is None:
        raise ValueError(f"no phase of season {tables['season']} is open")
    return modes.legend_cap(tables["towers"][tower], phase["phase"], modes.season_days(tables["opened"], when))


def legend(user, reply, tables, when, login_ms=0, stated=()):
    """The rows of Legend Trial at `when`, one per tower that is open on its day, or one that says why there is none.
    `tables` is `read_legend`'s, or the ValueError it raised."""
    if isinstance(tables, ValueError):
        return [_row("legend-trial", _day(when), lambda: _ask("config", _raise, tables))]
    said = _legend_said(user, reply, tables["season"], login_ms)
    # the server's flag of that very day is the rule; the text of the config only tells the days it was not asked on
    flags = max(((ms, is_open) for ms, _s, _l, is_open in said if _day(ms // 1000) == _day(when)), default=None, key=lambda x: x[0])

    def build(tower):
        at = _legend_progress(tower, tables["season"], said, stated)
        if at["done"] is None:
            raise _Refused("progress", f"no login, panel reply or stated floor says how far tower {tower} is")
        floors = tables["towers"][tower]
        cap = _ask("tower", _legend_cap, tables, tower, when)
        return {**at, "tower": tower, "cap": cap, "last": max(floors), "by": "server" if flags else "weekday",
                "group": floors[min(max(at["done"], 1), max(floors))][0], "sweep": None, "next_unlock": None,
                "floors": [[n, floors[n][0]] for n in range(at["done"] + 1, cap + 1)]}

    rows = []
    for tower in sorted(tables["towers"]):
        try:
            is_open = tower in flags[1] if flags else _day(when).isoweekday() in weekdays(tables["rules"].get(tower))
        except ValueError as e:
            rows.append(_row("legend-trial", _day(when), lambda e=e: _ask("days", _raise, e)))
            continue
        if is_open:
            rows.append(_row("legend-trial", _day(when), lambda tower=tower: build(tower)))
    return rows or [_row("legend-trial", _day(when), lambda: _ask("closed", _raise, ValueError("no tower is open")))]


def ascent(user, reply, cfg, when, stated=()):
    """[the row of Stellar Ascent at `when` (seconds)], [] when no raid is open then. `cfg` is `tools.raid.read_raid_config`'s, or the
    ValueError it raised."""
    date = _day(when)
    if isinstance(cfg, ValueError):
        return [_row("stellar-ascent", date, lambda: _ask("config", _raise, cfg))]
    entries = {s.id: (s.openTs, s.closeTs) for s in user.schedules}
    try:
        sid, _raid, opened, closes = raid.raid_schedule(cfg["schedules"], entries, when)
    except ValueError:
        return []
    entries = {sid: (opened // modes.DAY * modes.DAY, closes)}  # `pick_day` looks at 00:00 of the date, and the days count by midnights

    def build():
        pick = _ask("raid", raid.pick_day, cfg, entries, date, 0)
        found, number, phase = [], pick["raid"], pick["phase"]
        if reply and reply[0].towerRaid.id == number:
            row = cfg["raids"][number]["floors"].get(reply[0].towerRaid.finishedFloor)
            found.append((reply[1], "panel", row[1] if row and row[0] >= phase else 0))
        at = _progress(f"ascent-{number}-{phase}", number, found, stated)
        done, last = at["done"] or 0, max(f[0] for f in pick["floors"])
        return {**at, "done": done, "raid": number, "phase": phase, "day": pick["day"], "schedule": pick["schedule"], "cap": last, "last": last,
                "closes": pick["close_ts"], "sweep": None, "next_unlock": None,
                "floors": [[shown, group] for shown, _id, _phase, group in pick["floors"] if shown > done]}
    return [_row("stellar-ascent", date, build)]


def read_lord(lua):
    """What `lord` needs of the config: `tools.primal.read_config`'s, with `units` {boss: the unit id of its name}."""
    conf = primal.read_config(lua)
    return {**conf, "units": {boss: primal.boss_unit(lua, b["group"]) for boss, b in conf["bosses"].items()
                              if boss in {v[0] for v in conf["schedules"].values()}}}


def lord(user, conf, when, login_ms=0):
    """[the row of the Primal Lord at `when` (seconds)], [] when none is open: one boss, the same until it closes. `conf` is `read_lord`'s, or
    the ValueError it raised."""
    if isinstance(conf, ValueError):
        return [_row("primal-lord", _day(when), lambda: _ask("config", _raise, conf))]
    entries = {s.id: (s.openTs, s.closeTs) for s in user.schedules}
    windows = [primal.boss_window(conf["schedules"], entries, b) for b in {v[0] for v in conf["schedules"].values()}]
    if not any(w and w[1] <= when < w[2] for w in windows):
        return []

    def build():
        boss, sid, _start, end = _ask("boss", primal.open_boss, conf["schedules"], entries, when)
        return {"boss": boss, "boss_unit": conf["units"].get(boss), "group": conf["bosses"][boss]["group"], "schedule": sid,
                "closes": end, "source_ms": login_ms}
    return [_row("primal-lord", _day(when), build)]


def read_lines(lua, season):
    """(`tools.stage_lines.load_catalog`, the phases) of the season: what `lines` needs of the config."""
    return stage_lines.load_catalog(season, lua), phase_buff.load_config(lua, season)["phases"]


def lines(user, read, season, when, login_ms=0, stated=()):
    """The rows of the stage lines in progress at `when` by `tools.frontier.classify_lines`: `first` the stage ID of the line's number 1, `done` the
    stages finished, `cap` the last one the phase opens. A regular line that the login does not list says so. `read` is `read_lines`'s, or the
    ValueError it raised."""
    if isinstance(read, ValueError):
        return [{**_row("stage-line", _day(when), lambda: _ask("config", _raise, read)), "kind": ""}]
    catalog, phases = read
    phase = phase_buff.phase_at(phases, when)
    phase, progress = phase and phase["phase"], frontier.read_progress(user, season)
    live, _other, _earlier = frontier.classify_lines(progress, catalog, phase)

    def build(row, cur, point):
        pos, _off = frontier.line_position(row, cur, point)
        cap = min(row["last"], row["caps"].get(phase) or row["last"]) - row["first"] + 1
        at = _progress(f"line-{row['line']}", season, [(login_ms, "login", pos - row["first"])], stated)
        return {**at, "line": row["line"], "kind": _kind(row), "first": row["first"], "cap": cap, "done": min(at["done"], cap)}
    return ([_row("stage-line", _day(when), lambda x=x: build(*x)) for x in live]
            + [{**_row("stage-line", _day(when), lambda: _ask("line", _raise, ValueError("the login does not list this line"))),
                "kind": _kind(r)} for r in catalog["lines"] if r["category"] == 1 and r["first"] is not None and r["line"] not in progress])


def _kind(row):
    return row["kind"].removeprefix("regular ")


def _raise(e):
    raise e


def _legend_tables(cfg):
    return read_or_why(read_legend, cfg)


def read_or_why(reader, *args):
    """What `reader` gives, or the ValueError it raised: one mode's config that cannot be read costs that mode its row, not the sheet."""
    try:
        return reader(*args)
    except ValueError as e:
        return e


def units(got, login, replies, when, stated=()):
    """{unit: {`done`, `cap`, `season`, `source`, `source_ms`}} of every tower, open or not, at `when`: what `tools.today at` checks a
    stated floor against. A tower whose cap cannot be read is left out."""
    ms, user = login
    out, tables = {}, _legend_tables(got.cfg)
    if not isinstance(tables, ValueError):
        said = _legend_said(user, replies.get("legend-trial"), tables["season"], ms)
        for tower in sorted(tables["towers"]):
            try:
                out[f"legend-{tower}"] = {**_legend_progress(tower, tables["season"], said, stated), "cap": _legend_cap(tables, tower, when)}
            except ValueError:
                pass
    _period, towers, ids = modes.read_idol_config(got.cfg)
    try:
        _sid, opened = modes.idol_schedule(ids, {s.id: (s.openTs, s.closeTs) for s in user.schedules}, when)
    except ValueError:
        return out
    for tower, floors in sorted(towers.items()):
        out[f"dura-{tower}"] = {**_dura_progress(tower, opened, user, replies["dura"], ms, stated),
                                "cap": modes.tower_cap(floors, modes.day_of(opened, when))}
    return out


def targets(got, login, replies, when, days, stated=()):
    """The rows of `days` days from `when` (seconds): the first day as of `when`, each later one as of its 00:00 UTC. `login` is
    (svrMs, Dn_User), `replies` {`dream-realm`, `dura`, `legend-trial`, `stellar-ascent`: `newest_reply`'s result}, `stated` {unit: (ms, floor, season)}."""
    ms, user = login
    rows, tables = [], _legend_tables(got.cfg)
    raids, lords = read_or_why(raid.read_raid_config, got.cfg), read_or_why(read_lord, got.cfg)
    season = frontier.SEASON if isinstance(tables, ValueError) else tables["season"]
    catalog = read_or_why(read_lines, got.cfg, season)
    for k in range(days):
        date = _day(when) + timedelta(days=k)
        at = modes.day_ts(date) if k else when
        rows += [realm(replies["dream-realm"], got.cfg, user, date), dura(user, replies["dura"], got.cfg, at, ms, stated),
                 hunt(user, got.cfg, at, ms), *legend(user, replies.get("legend-trial"), tables, at, ms, stated),
                 *ascent(user, replies.get("stellar-ascent"), raids, at, stated), *lord(user, lords, at, ms),
                 *lines(user, catalog, season, at, ms, stated)]
    return rows


# --- the open modes without a row ------------------------------------------------------------------------------------

COVERED = {"BossRace", "IdolTower", "MegaBoss", "TowerRaid"}  # their targets are rows
# Nobody fights in these. READ IN CODE for each but the last: no class of the type's own screens, models or requests in the decoded `hu_game_*.lua` starts a battle.
# MiniStory (`ed.MiniStoryNet:ReqStartBattle`) and GuildVault (`ed.GuildVaultNet:ReqBossStartBattle`) do, so they are listed, as is every type that is not here.
QUIET = {"BattlePass", "DailyLogin", "Display", "Exchange", "Fund", "HeroUpReward", "Mall", "PreorderGift", "QuestManager", "SeasonPreview", "Shop",
         "TavernPool", "TavernPoolRerun", "ChargeGift", "EarlyBirdGift", "Follow", "HeroVote", "Gachapon", "HolmesGacha", "GuildExchange", "GuildOrder",
         "GuildWarSignup", "ReturnInvitation", "RevivalSvr", "WebPay"}  # WebPay has no class there: ASSUMED from its name
TRIAL = "HeroTrial"  # not a schedule type: a page of quests that opens a hero's trial stages (its button by `MilestoneQuestHeroTrial`, or by the
# schedule that `MilestoneQuestHeroTrialQuest` names; `_TryCreateEndlessTrialButton` in hu_game_module1.lua, `GetActivityPathByScheduleID` in hu_game_common3.lua)
PEOPLE = {"WzArena", "Duel", "GuildVS", "GridArena", "GuildWar", "Tournament", "AcademyWorld"}  # ASSUMED: against players or drawn teams
SIMULATED = {"EliteChallenge", "GRaid"}  # Heroic Gauntlet and Battle Drills (OPT-76): `gamelab.web.modes` ranks their results, but no row here joins them
# modes that no schedule entry of a login opens, with the names of `tools.today_rows.MODES`
UNSCHEDULED = (("Arena", "people"), ("Union Campaign", "unsure"))


def schedule_names(cfg, pool):
    """{schedule id: (type, name for a person)} of the pack that `cfg` runs on."""
    from tools import almanac  # it imports tools.today, which imports this module
    types, en = info.schedule_types(cfg, pool), almanac._english()
    tables = almanac.read_tables(cfg, {"Schedule": (*almanac_rows.TABLES["Schedule"], "Name"), "MilestoneQuestHeroTrial": ("UnitID",),
                                       "MilestoneQuestHeroTrialQuest": ("ScheduleID",)}, [])
    trials = {r["ScheduleID"] for r in tables["MilestoneQuestHeroTrialQuest"].values()}

    def kind(i, row):
        got = types.get(i, "?")
        return TRIAL if got == "QuestManager" and (i in trials or row["ParamID"] in tables["MilestoneQuestHeroTrial"]) else got
    return {i: (kind(i, r), almanac_rows.title(types.get(i, "?"), en(r["Name"]))) for i, r in tables["Schedule"].items()}


def print_names():
    """The child of `newer_names`: `schedule_names` of the pack in `GAMELAB_WORK_DIR` as one JSON line."""
    from gamelab.sim import host
    with modes.quiet():
        cfg = host.new_runtime()
        host.load(cfg)
        got = schedule_names(cfg, host.pool())
    print(json.dumps(list(got.items())))


def newer_names(work, run=None):
    """`schedule_names` of the newest decoded pack in `<work>/packscope/`, {} when there is none or it cannot be read. A login can
    list an event that the pack in use does not know."""
    packs = sorted((p.stat().st_mtime, str(p.parent.parent)) for p in Path(work).glob("packscope/*/igame/manifest.json")
                   if (p.parent / "Config" / "Schedule.luae").is_file())
    if not packs:
        return {}
    code, text = (run or run_child)([sys.executable, "-c", "from tools import today_sheet; today_sheet.print_names()"],
                                    {**os.environ, "GAMELAB_WORK_DIR": packs[-1][1]})
    try:
        return {} if code else {i: (kind, name) for i, (kind, name) in json.loads(text)}
    except (ValueError, TypeError):
        return {}


def others(user, names, newer, when, lines=(), days=1, starts=()):
    """{`rows`: [{`name`, `opens` (0: it is open), `closes` (0: no end), `why`}], `quiet`} of what has no row and is open at `when`, or opens before the
    end of the last of `days` days: every schedule entry whose type is not one of `QUIET`, by the name of `names`, else of `newer()`; `lines`
    (`line_notes`'s); and `UNSCHEDULED`. `why`: `none` (no simulation), `modes` (its results are on `/modes` only), `people`, `new` (no pack on disk knows it), `card` (a mode with rows, which starts
    within a day, by `starts` {schedule id: the time its battles start} or its opening), `unsure` or one of `line_notes`. `quiet` counts the open entries left out."""
    end, starts, seen = (when // modes.DAY + days) * modes.DAY, dict(starts), []
    for s in user.schedules:
        at = starts.get(s.id, s.openTs)
        if at < end and info.judge(s, max(at, when)) == info.OPEN:
            seen.append((s, at if at > when else 0))
    if any(s.id not in names for s, _at in seen):
        names = {**newer(), **names}
    rows, quiet = {}, 0
    for s, at in seen:
        kind, name = names.get(s.id, ("", ""))
        if kind in QUIET:
            quiet += not at
        elif kind not in COVERED or at % modes.DAY:  # one that starts at 00:00 has a row on that day
            why = "card" if kind in COVERED else "new" if not name else "people" if kind in PEOPLE else "modes" if kind in SIMULATED else "none"
            rows[name or s.id, at, s.closeTs] = {"name": name, "opens": at, "closes": s.closeTs, "why": why}
    listed = sorted(rows.values(), key=lambda r: (r["opens"], not r["closes"], r["closes"], r["name"]))
    return {"rows": [*listed, *({"name": name, "opens": 0, "closes": 0, "why": why} for name, why in (*lines, *UNSCHEDULED))], "quiet": quiet}


def battle_starts(cfg, user):
    """{schedule id: when its battles start} of the login's Dream Hunt and Primal Lord entries: later than the opening. A config that cannot be read gives none."""
    hunts, conf = read_or_why(modes.read_hunt_config, cfg), read_or_why(read_lord, cfg)
    out = {} if isinstance(hunts, ValueError) else {s.id: today_rows.schedule_period(s, hunts[0][s.id][1:])[0] for s in user.schedules if s.id in hunts[0]}
    if not isinstance(conf, ValueError):
        for s in user.schedules:
            if s.id in conf["schedules"]:
                window = primal.boss_window({s.id: conf["schedules"][s.id]}, {s.id: (s.openTs, s.closeTs)}, conf["schedules"][s.id][0])
                out.update({s.id: window[1]} if window else {})
    return out


def line_notes(user, read, season, when):
    """[(name, why)] of the stage lines that `lines` has no row for: `start` (of the phase at `when`, and the login does not list it or has it at 0
    points), `past` (of an earlier phase, with points) and `line` (not in the catalog of this pack)."""
    if isinstance(read, ValueError):
        return []  # `lines` says so
    catalog, phases = read
    phase, progress = phase_buff.phase_at(phases, when), frontier.read_progress(user, season)
    rows = {r["line"]: r for r in catalog["lines"] if r["first"] is not None}
    _live, _other, earlier = frontier.classify_lines(progress, catalog, phase and phase["phase"])
    return ([(f"{_kind(r)} stages", "start") for r in rows.values() if phase and phase["phase"] in r["phases"]
             and progress.get(r["line"], {"point": 0})["point"] <= 0]
            + [(f"{_kind(rows[n])} stages", "past") for n, _points in earlier] + [(f"Stage line {n}", "line") for n in sorted(progress) if n not in rows])


# --- the file ---------------------------------------------------------------------------------------------------------

def run_child(argv, env):
    """(exit code, stdout) of a child in the repository folder."""
    try:
        r = subprocess.run(argv, cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                           encoding="utf-8", errors="replace", timeout=CHILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, ""
    return r.returncode, r.stdout


def read_events(folders, acct, at, path, run=None):
    """{`read`, `why`, `days`, `rows`} of the events of the next days: `tools.almanac list` in a process of its own (a pack's
    tables are read only in a runtime started on that pack), then the detail file `path` it wrote."""
    argv = [sys.executable, "-m", "tools.almanac", "list", *map(str, folders), "--days", str(EVENT_DAYS)]
    argv += ["--acct", acct] if acct else []
    if at is not None:
        argv += ["--at", f"{datetime.fromtimestamp(at, timezone.utc):%Y-%m-%dT%H:%M}"]
    got = {"read": False, "why": "", "days": EVENT_DAYS, "rows": []}
    code, _text = (run or run_child)(argv, dict(os.environ))
    if code:
        return {**got, "why": f"not read (exit {code})"}
    try:
        with open(path, encoding="utf-8") as f:
            rows = [{k: e[k] for k in ("kind", "time", "type", "id", "text")} for e in json.load(f)["events"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {**got, "why": f"not read ({type(e).__name__})"}
    return {**got, "read": True, "rows": rows}


def login_facts(sources, now, base):
    """{`login_ms`, `login_folder`, `newest_ms`} of the logins `sources` [(ms, folder)] up to `now` (s): the newest one in a folder that the
    PC may get (`scripts/pc_remote.py` `folder_allowed`, asked with the path below `base`, the folder that holds the work folders), its
    folder when that is a live session's (`fetch-<stamp>Z`), and the newest one anywhere."""
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import pc_remote
    finally:
        sys.path.pop(0)
    rows = [(ms, str(d)) for ms, d in sources if ms // 1000 <= now]

    def travels(folder):
        try:
            return pc_remote.folder_allowed(Path(folder).resolve().relative_to(Path(base).resolve()).as_posix())
        except ValueError:
            return False  # outside the work folders
    ms, folder = max((x for x in rows if travels(x[1])), default=(None, ""))
    return {"login_ms": ms, "login_folder": folder if web_today.FETCH.search(folder) else None, "newest_ms": max((x[0] for x in rows), default=None)}


def sheet_doc(account, rows, counters, events, days, units=None, others=None, logins=None, roster=None):
    """The content of the sheet file. `counters` is `tools.today_rows.detail_doc`: its listed rows go in, and the attempts of
    a mode go to the mode's row of the first day, which is the day they were counted for. `units` is the function of that name's; a unit that only a
    row has (a raid) is added. `roster` is `tools.today_roster.since`'s."""
    listed = [{k: r[k] for k in COUNTER_KEYS} for r in counters["rows"] if not r["not_listed"]]
    by_name = {r["name"]: r for r in listed}
    first = rows[0]["date"]
    units = {**{r["unit"]: {k: r[k] for k in ("unit", "season", "done", "cap", "source", "source_ms")} for r in reversed(rows) if "unit" in r}, **(units or {})}
    rows = [{**r, "attempts": {k: by_name[ATTEMPTS[r["mode"]]][k] for k in ("left", "max", "state")}}
            if r["date"] == first and ATTEMPTS.get(r["mode"]) in by_name else r for r in rows]
    return {"version": VERSION, "account": account, "days": days, "rows": rows, "counters": listed, "events": events, "units": units, "others": others, "roster": roster, **(logins or {}),
            **{k: counters[k] for k in ("now", "clock", "clock_behind", "newest_login", "newest_state", "next_daily",
                                        "next_weekly")}}


def write(path, doc):
    """Write `doc` to `path` in one step: a reader sees the old file or the new one."""
    path = ensure_outside_repo(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# --- the lines --------------------------------------------------------------------------------------------------------

def _what(row):
    if row["mode"] == "dream-realm":
        return (f"boss {row['boss']}, level {row['level']} of {row['levels']}, standard level {row['std_level']}"
                + (f" ({row['note']})" if row["note"] else "")
                + (f", then level {row['next']['level']}: boss {row['next']['boss']}" if row.get("next") else ""))
    if row["mode"] == "dream-hunt":
        return f"week {row['week']} of {row['weeks']}, group {row['group']}, standard level {row['std_level']}"
    if row["mode"] == "stage-line":
        return f"{row['kind']}, " + (f"stage {row['done'] + 1} of {row['cap']}" if row["done"] < row["cap"] else "every open stage is finished")
    if row["mode"] == "primal-lord":
        return f"boss {row['boss']}, until {almanac_rows.utc(row['closes'])} (ASSUMED end)"
    if row["mode"] == "stellar-ascent":
        head = f"raid {row['raid']}, phase {row['phase']}, "
        return head + (web_today.floors_text(row["floors"][0][0], row["floors"][-1][0]) if row["floors"] else "every floor is finished")
    swept = f"tower {row['tower']}, sweep {web_today.floors_text(*row['sweep'])} in the game, no battle needed" if row.get("sweep") else ""
    if not row["floors"]:
        later = f"until {row['next_unlock']}" if row["next_unlock"] else "yet" if row["cap"] < row.get("last", 0) else "for good"
        top = row["sweep"][1] if swept else row["done"]
        return f"{swept or 'tower ' + str(row['tower'])}: no open floor above {top} {later}"
    return f"{swept + ', then' if swept else 'tower ' + str(row['tower']) + ','} {web_today.floors_text(row['floors'][0][0], row['floors'][-1][0])}"


def row_line(row, now=0, login=0):
    """The line of a joined row (`gamelab.web.today.join`), with the age of its source when that is older than the last daily
    reset before `now` or than the newest `login` (seconds)."""
    head = f"  {row['date']} {web_today.LABEL[row['mode']]}: "
    if "why" in row:
        return head + ("" if row.get("closed") else "not resolved: ") + row["why"]
    text = head + _what(row)
    left = row.get("attempts")
    if left:
        most = {today_rows.SEEN: "", today_rows.REFILLED: "up to "}.get(left["state"], "at most ")
        text += f"; attempts {most}{left['left']} of {left['max']}"
        text += f" ({web_today.REFILLED})" if left["state"] == today_rows.REFILLED else ""
    if web_today.old_source(row, now, login):
        at = row["source_ms"] // 1000
        text += f"; read from a reply of {almanac_rows.utc(at)} ({almanac_rows.days_from(at, now)})"
    if "teams" in row:
        if not row["teams"]:
            return text
        text += f"; saved teams for {sum(t[2] is not None for t in row['teams'])} of {len(row['teams'])}, the next one"
        text += f" floor {row['teams'][0][0]}"
    if row.get("walk"):
        text += f"; teams up to stage {row['done'] + row['walk']} without a gap, stage {row['done'] + 1}"
    if row["team"] is None:
        return f"{text}: {row['none'][1]}" if row["none"] else text
    return f"{text}: {row['team']['text']}, {row['team']['name']}"


def count_line(rows):
    """The last line, over the joined rows of the sheet's first day."""
    day = [r for r in rows if r["date"] == rows[0]["date"]]
    resolved = [r for r in day if "why" not in r]
    return (f"battle rows: {len(resolved)} of {len(day)} resolved; with a saved team for the day's target: "
            f"{sum(r['team'] is not None for r in resolved)} of {len(resolved)}")


def ready_line(rows):
    """`open targets ready: N of M today, N of M tomorrow`, over the first two days of the joined rows, then the others by state."""
    days = list(dict.fromkeys(r["date"] for r in rows))[:2]
    counts = [web_today.tally([r for r in rows if r["date"] == d]) for d in days]
    text = "open targets ready: " + ", ".join(f"{n} of {m} {name}" for (n, m, _rest), name in zip(counts, ("today", "tomorrow")))
    for state, said in web_today.OPEN_STATES.items():
        names = [f"{r.get('unit', r['mode'])} {r['date'][5:]}" for _n, _m, rest in counts for r in rest.get(state, ())]
        text += f"; {said}: {', '.join(names)}" if names else ""
    return f"{text}; not counted yet: {', '.join(web_today.NOT_COVERED)}"


def sheet_lines(head, rows, events, detail, now=0, login=0):
    """The lines of the sheet, at most `MAX_LINES`: the two `head` lines of `tools.today list`, the joined rows, the events that
    end, the counts and the name of the file. Rows go before events when there is not room for both."""
    room = MAX_LINES - len(head) - 4
    lines = [row_line(r, now, login) for r in rows]
    if len(lines) > room:
        lines = lines[:room - 1] + [f"  +{len(lines) - room + 1} more rows (the detail file has every row)"]
    ends = [e for e in events["rows"] if e["kind"] in ENDS]
    shown = ends[:min(MAX_EVENTS, room - len(lines))]
    lines += [f"  {almanac_rows.utc(e['time'])} {e['text']}" for e in shown]
    more = f" ({len(ends) - len(shown)} not shown)" if len(ends) > len(shown) else ""
    closing = f"{len(ends)}{more}" if events["read"] else events["why"]
    return [*head, *lines, f"events closing within {events['days']} days: {closing}", count_line(rows), ready_line(rows), f"detail: {detail}"]


# --- the test against the mode commands -------------------------------------------------------------------------------

def _numbers(pattern, text):
    m = re.search(pattern, text, re.M)
    return m and tuple(int(x) for x in m.groups())


def shown_key(mode, text):
    """The key that `tools.modes MODE --show` printed, in the order of `row_key`, or None when a part of it is not there."""
    if mode == "dream-realm":
        parts = [_numbers(p, text) for p in (r"^Dream Realm [0-9-]+: group (\d+) ", r"^  server level \S+, level played (\d+) ",
                                             r"^  BossID (\d+)$", r"^  std level (\d+) ")]
    elif mode == "dream-hunt":
        parts = [_numbers(p, text) for p in (r"^Dream Hunt: schedule (\d+), span (\d+), week (\d+) at ",
                                             r"^  group (\d+), std level (\d+),")]
    elif mode == "primal-lord":
        parts = [_numbers(p, text) for p in (r"^Primal Lord: boss (\d+) \(.*\), group (\d+),", r"^  window: .* \(schedule (\d+)\), day ")]
    elif mode == "stellar-ascent":
        parts = [_numbers(r"^Stellar Ascent [0-9-]+: schedule (\d+) \(raid (\d+)\) .*, day (\d+), phase (\d+)$", text),
                 (len(re.findall(r"^  floor \d+ \(", text, re.M)),)]
    elif mode == "legend-trial":
        floors = _numbers(r"^  floors (\d+)-(\d+)$", text)
        if floors is None and re.search(r"^0 floors open: tower ", text, re.M):
            floors = (0, 0)
        parts = [_numbers(r"^Legend Trial [0-9-]+: season (\d+) ", text), _numbers(r"^  tower (\d+) \(.*\): finished floor (\d+), cap (\d+)$", text),
                 floors]
    else:
        floors = _numbers(r"^  floors (\d+)-(\d+)$", text)
        if floors is None and re.search(r"^0 floors open: ", text, re.M):
            floors = (0, 0)
        parts = [_numbers(p, text) for p in (r"^Dura's Trials [0-9-]+: schedule (\d+) opened .*, day (\d+) \(",
                                             r"^  tower (\d+) \(.*\), cap (\d+) floors$", r"^  finished floor (\d+) of tower ")]
        parts.append(floors)
    return None if None in parts else tuple(n for p in parts for n in p)


def row_key(row):
    """The same numbers of a resolved row, None for another."""
    if "why" in row:
        return None
    if row["mode"] == "dream-realm":
        return row["group"], row["level"], row["boss"], row["std_level"]
    if row["mode"] == "dream-hunt":
        return row["schedule"], row["span"], row["week"], row["group"], row["std_level"]
    if row["mode"] == "primal-lord":
        return row["boss"], row["group"], row["schedule"]
    if row["mode"] == "stellar-ascent":
        return row["schedule"], row["raid"], row["day"], row["phase"], row["last"]
    if row["mode"] == "legend-trial":
        return row["season"], row["tower"], row["done"], row["cap"], *((row["floors"][0][0], row["floors"][-1][0]) if row["floors"] else (0, 0))
    if row["mode"] == "stage-line":
        return row["line"], row["first"], row["done"], row["cap"]
    # the command knows no sweep: its range is every open floor above the finished one
    first = row["sweep"][0] if row.get("sweep") else row["floors"][0][0] if row["floors"] else 0
    last = row["floors"][-1][0] if row["floors"] else row["cap"]
    ends = (first, last) if 0 < first <= last else (0, 0)
    return (row["schedule"], row["day"], row["tower"], row["cap"], row["done"], *ends)


def verify(rows, folders, acct, run=None):
    """(lines, whether all is well) of `--verify`: per mode the key of its row in `rows` (one day, as of 00:00 UTC, because the
    commands take a date) against the one `tools.modes MODE --show` prints for the same folders. The children may not play
    a battle: one that tries is named in a file, and that fails the test too. A child's exit code alone does not: with its
    key printed it is compared (`dream-hunt --show` goes on to build a start team, and stops when it has none). A mode that is
    closed is named and not compared: the command prints a week in the debrief too. A row of Legend Trial names only its tower to the
    command, which takes its finished floor from a panel reply alone: a higher one of a login is named, with the command's, and the
    rest is compared; any other difference fails."""
    lines = [f"  {r['mode']}: closed, not compared" for r in rows if r.get("closed")]
    lines += [f"  {r['mode']}: {web_today.floors_text(*r['sweep'])} compared as open, to be swept" for r in rows if r.get("sweep")]
    lines += [f"  {r['mode']}: {r['kind']}, not compared (no command prints it)" for r in rows if r["mode"] == "stage-line"]
    rows, equal, bad = [r for r in rows if not r.get("closed") and r["mode"] != "stage-line"], 0, False
    with tempfile.TemporaryDirectory() as tmp:
        refused = Path(tmp) / "battles"
        for row in rows:
            argv = [sys.executable, "-m", "tools.modes", row["mode"], *map(str, folders), "--date", row["date"], "--show"]
            if row["mode"] in ("stellar-ascent", "primal-lord"):
                argv = [sys.executable, "-m", "tools.raid" if row["mode"] == "stellar-ascent" else "tools.primal", "show", *argv[4:-1]]
            if row["mode"] == "legend-trial" and "tower" in row:
                argv += ["--tower", str(row["tower"])]
            code, text = (run or run_child)(argv + (["--acct", acct] if acct else []), {**os.environ, NO_BATTLE: str(refused)})
            want, have = shown_key(row["mode"], text), row_key(row)
            if want and have and row["mode"] == "legend-trial" and row["source"] == "login" and want[2] < have[2]:
                lines.append(f"  tower {row['tower']}: finished floor {have[2]} of the login, {want[2]} of the command's older reply")
                want, have = (*want[:2], want[3]), (*have[:2], have[3])
            if want is None:
                bad = True
                lines.append(f"  {row['mode']}: not read (exit {code})")
            elif want != have:
                lines.append(f"  {row['mode']}: the sheet has {have or 'no target'}, the command {want}")
            else:
                equal += 1
        tried = refused.read_text(encoding="utf-8").splitlines() if refused.is_file() else []
    if tried:
        lines.append(f"  battles refused: {len(tried)}")
    lines.append(f"targets equal to the mode commands' own: {equal} of {len(rows)}")
    return lines, equal == len(rows) and not bad and not tried
