"""When the game's schedules open and close, by the rows of its own tables (SIM-20, the almanac).

Why: the server opens a schedule and the login lists what is open now, but the client's tables state the times ahead.
This module holds the rules that turn a row into times, and the comparison of those rules with what logins showed.

This module is pure: no Lua, no file access, no import from `tools`. `tables` is {table name: {id: {field: value}}} as
`tools.almanac.read_tables` reads it (`TABLES` names the fields), `anchors` is `anchors_of` one login, and every time
is in epoch seconds.

The rules (READ IN CODE, `WORK/decompiled/hu_game_common3.lua` 39014-39180, the client's `GetFakeScheduleTime`, except
where another source is named):
- A `ScheduleOpen` row that is not `IsEnable` is no event (MEASURED: 0 of 141 login entries had only
  such a row).
- Open type 1 (by date) opens at `StartDate`, and with `IntervalDays` > 0 again every so many days.
- Open types 3, 4 and 5 (by server, by war zone, by revival) open `StartDays` days after an anchor: the server's
  opening (`conn.Dn_Login.svrOpenTs`, not rounded, as the client adds it; ASSUMED of the server: no entry of that type
  was seen), the time the user entered the season rounded down to 00:00 UTC (MEASURED, 8 of 8 entries), the
  revival's opening (ASSUMED: no entry of that type was seen).
- Open type 2 (by user) opens when the row's condition is met: no table and no login states the time.
- A schedule closes `EndDays` days after it opened; an endless one has the close time 0 (MEASURED, 141 of 141).
- `scheduleOpenIDs` lists what opened at some time, closed or not (MEASURED), but not for good: 3 rows by revival are
  listed and later are not (MEASURED). It never says when a row opened. An entry has
  `StartDate` as its open time also when it is older than its account (MEASURED, 2 of 2 entries by date). ASSUMED: a
  dated row opens once its condition is met before `ExpireTs`, else never, and `ExpireTs` 0 is no limit. The rule is not
  settled for a row whose `ExpireTs` was past before the account's first login: whether it is listed says neither that
  it opened for the account nor that it did not.
- A dated row that is not listed after its `ExpireTs` is no sign of a wrong date: ASSUMED, a row stays unlisted for an
  account that did not log in while it was open. So `judge_record` calls a missing row false only by a login inside its
  span.
- `scheduleOpenIDs` lists disabled rows too (MEASURED), so it is asked only about enabled ones. What is open now comes
  from the login's `schedules` entries alone.
- A hero is released at `UnitTime.EnableTime` and enters the wish list at `WishHeroTime` (READ IN CODE,
  `hu_game_common1.lua` 391559-391590). A season ends at `Season.CloseTs`, a phase at `SeasonPhase.CloseTs`; the client
  lets the last phase of a season run on (READ IN CODE, `hu_game_common2.lua` 45871-45925: `now <= CloseTs` or the row
  is the last), so the last phase has no end here.
- An item of the bag ends at `Item.FadeParam` when its `FadeType` is 7 (READ IN CODE, `GetFadeTimeFromConfig`,
  `hu_game_common1.lua` 406643-406698). With 3 and 8 the parameter is a schedule and the item ends with it, which the
  schedule's own closing says; the other types state no time. None of these is listed.
- What a schedule is about is the row its `ParamID` names in the table of its type (`PARAM_TABLES`; MEASURED: 853 of
  853 schedules of these types have that row). `Mall` has one row per schedule, under the schedule's own id (139 of
  139). The field `ScheduleID` of those rows is not used: in `HeroUpReward` it is wrong in 6 of 11 rows.

shortcut: a condition is evaluated only when it is the word `true` or `false`; any other text is `None`, not evaluated.
"""
import json
import re
from collections import Counter, namedtuple
from datetime import datetime, timezone

DAY = 86400
BY_DATE, BY_USER, BY_SERVER, BY_WAR_ZONE, BY_REVIVAL = 1, 2, 3, 4, 5  # enumx.ScheduleOpenType

TABLES = {
    "ScheduleOpen": ("IsEnable", "ScheduleType", "StartDate", "IntervalDays", "StartDays", "ExpireTs", "Condition",
                     "ScheduleIDs"),
    "Schedule": ("Type", "EndDays", "IsEndless", "ParamID"),
}
# what `ahead` reads besides
AHEAD_TABLES = {
    **TABLES,
    "Schedule": (*TABLES["Schedule"], "Name"),
    "UnitTime": ("EnableTime", "WishHeroTime"),
    "Unit": ("UnitType", "Enable", "Script"),
    "Season": ("CloseTs",),
    "SeasonPhase": ("CloseTs",),
    "Item": ("FadeType", "FadeParam", "Name"),
}
# how many ids deep a table is, when more than one: {id: {sub id: row}} is read as {(id, sub id): row}
NESTED = {"SeasonPhase": 2, "EliteChallenge": 2, "GymChallengeBattle": 3}
HERO = 1  # Unit.UnitType
DEADLINE = 7  # enumx.FadeType: `FadeParam` is a time

# how a row states an opening
DATE, INTERVAL, ANCHOR = "date", "interval", "anchor"
STATED = (DATE, INTERVAL, ANCHOR)
# why a row states none
DISABLED, NOT_DATED, USER = "disabled", "not dated", "by user"
NOT_READ, EMPTY = "anchor not read", "anchor empty"
# what is left for an entry of a login
NO_ROW, CONTRADICTION = "no row", "contradiction"
# what became of a dated row
FIRED, PENDING, UNMET, UNEXPLAINED = "fired", "pending", "expired unmet", "unexplained"

MAX_CONTRADICTIONS = 5

# one schedule entry of a login: the schedule's id, its open time, every close time the logins gave it, and the time of
# the first login that listed it
Sighting = namedtuple("Sighting", "id open closes at")
Judged = namedtuple("Judged", "entries endless closed newer no_schedule how contradictions")


def anchors_of(user):
    """{open type: anchor time} of a login's `cs_common.Dn_User`, 0 for an anchor the login leaves empty. A type whose
    field the message lacks is left out; type 3 needs `svrOpenTs`, which `tools.almanac.with_server` puts beside the
    user record."""
    out = {}
    server = getattr(user, "svrOpenTs", None)
    if server is not None:
        out[BY_SERVER] = server
    entered = getattr(getattr(user, "base", None), "enterSeasonTs", None)
    if entered is not None:
        out[BY_WAR_ZONE] = entered - entered % DAY
    revived = getattr(getattr(user, "revival", None), "openTs", None)
    if revived is not None:
        out[BY_REVIVAL] = revived
    return out


def open_times(row, lo, hi, anchors):
    """([times in `lo`..`hi`, both included, at which the `ScheduleOpen` row opens], why it states none or "")."""
    if not row["IsEnable"]:
        return [], DISABLED
    kind = row["ScheduleType"]
    if kind == BY_DATE:
        start, step = row["StartDate"], row["IntervalDays"] * DAY
        if not start:
            return [], NOT_DATED
        if step > 0:
            first = start + max(0, -((start - lo) // step)) * step
            return list(range(first, hi + 1, step)), ""
    elif kind == BY_USER:
        return [], USER
    elif kind not in anchors:
        return [], NOT_READ
    elif not anchors[kind]:
        return [], EMPTY
    else:
        start = anchors[kind] + row["StartDays"] * DAY
    return ([start] if lo <= start <= hi else []), ""


def close_time(opened, schedule_row):
    """The close time of a schedule that opened at `opened`, 0 when it has no end."""
    return 0 if schedule_row["IsEndless"] else opened + schedule_row["EndDays"] * DAY


def condition_holds(text):
    """True or False for a condition that is evaluated here, None for one that is not (module docstring)."""
    return {"true": True, "false": False}.get(text.strip())


def explain(sighting, tables, anchors):
    """How the pack states the entry's open time: `date`, `interval` or `anchor`; else why it cannot: `by user`,
    `anchor not read`, `anchor empty`, `no row` (no row names the schedule), or `contradiction` (rows name it, and
    none is enabled or gives this time)."""
    rows = [r for r in tables["ScheduleOpen"].values() if sighting.id in r["ScheduleIDs"]]
    if not rows:
        return NO_ROW
    reasons = set()
    for row in rows:
        times, why = open_times(row, sighting.open, sighting.open, anchors)
        if times:
            if row["ScheduleType"] != BY_DATE:
                return ANCHOR
            return DATE if row["StartDate"] == sighting.open else INTERVAL
        reasons.add(why)
    return next((why for why in (USER, NOT_READ, EMPTY) if why in reasons), CONTRADICTION)


def sightings(logins):
    """[(Sighting, anchors of the first login that listed it)] of `logins` [(seconds, Dn_User)] oldest first: each
    distinct (schedule id, `openTs`) once."""
    seen = {}
    for at, user in logins:
        for s in user.schedules:
            first, closes, anchors = seen.setdefault((s.id, s.openTs), (at, [], anchors_of(user)))
            if s.closeTs not in closes:
                closes.append(s.closeTs)
    return [(Sighting(i, opened, tuple(closes), at), anchors)
            for (i, opened), (at, closes, anchors) in seen.items()]


def judge_entries(seen, tables):
    """`Judged` of `sightings`: how many entries, how many of them on an endless row, how many closings the rule
    gives, how many have no `Schedule` row because the login is newer than the pack (first listed at or after the first
    login with a schedule id above all of the pack's), how many have none otherwise, a Counter of `explain`, and
    [(schedule id, text)] of the contradictions."""
    endless = closed = newer = no_schedule = 0
    top = max(tables["Schedule"], default=0)
    since = min((s.at for s, _ in seen if s.id > top), default=0)  # 0: no such login, or one with no time
    how, wrong = Counter(), []
    for s, anchors in seen:
        why = explain(s, tables, anchors)
        how[why] += 1
        if why == CONTRADICTION:
            wrong.append((s.id, f"no enabled row opens it at {s.open}"))
        row = tables["Schedule"].get(s.id)
        if row is None:
            if 0 < since <= s.at:
                newer += 1
            else:
                no_schedule += 1
            continue
        endless += bool(row["IsEndless"])
        want = close_time(s.open, row)
        if s.closes == (want,):
            closed += 1
        else:
            wrong.append((s.id, f"opened {s.open}, closes {', '.join(map(str, s.closes))}, the rule gives {want}"))
    return Judged(len(seen), endless, closed, newer, no_schedule, how, wrong)


def judge_dated(tables, logins):
    """(Counter of `fired`, `pending`, `expired unmet` and `unexplained`, [(row id, text)] of the rows first listed
    after their `ExpireTs`) of the enabled dated rows whose `StartDate` lies between the first and the last login.
    A login with no time (0) is left out."""
    ids = [(at, set(user.scheduleOpenIDs)) for at, user in logins if at]
    what, late = Counter(), []
    if not ids:
        return what, late
    for rid, row in tables["ScheduleOpen"].items():
        start, ends = row["StartDate"], row["ExpireTs"]
        if not row["IsEnable"] or row["ScheduleType"] != BY_DATE or not start or not ids[0][0] <= start <= ids[-1][0]:
            continue
        listed = [(at, rid in have) for at, have in ids if at >= start]
        missed = [at for at, has in listed if not has and ends and at >= ends]
        fired = [at for at, has in listed if has]
        if fired:
            what[FIRED] += 1
            if missed and missed[0] < fired[0]:
                late.append((rid, f"first listed at {fired[0]}, after its ExpireTs {ends}"))
        elif not missed:
            what[PENDING] += 1
        else:
            what[UNEXPLAINED if condition_holds(row["Condition"]) else UNMET] += 1
    return what, late


def check_lines(name, tables, logins, types):
    """(the lines of `tools.almanac check`, True when nothing contradicts the rules). `types` is {schedule id: type
    name}."""
    got = judge_entries(sightings(logins), tables)
    dated, late = judge_dated(tables, logins)
    rows = tables["ScheduleOpen"].values()
    stated = sum(got.how[k] for k in STATED)

    def some(pairs):
        return ", ".join(f"{k} {n}" for k, n in pairs if n)

    missing = "; ".join(t for t in (
        "no anchor: by user %d" % got.how[USER] if got.how[USER] else "",
        some((k, got.how[k]) for k in (NOT_READ, EMPTY, NO_ROW, CONTRADICTION))) if t)
    closing = f"endless {got.endless}" + (f"; newer than the pack {got.newer}" if got.newer else "")
    closing += f"; no Schedule row {got.no_schedule}" if got.no_schedule else ""
    wrong = ([f"{types.get(i, '?')} (schedule {i}): {text}" for i, text in got.contradictions]
             + [f"open row {i}: {text}" for i, text in late])
    lines = [
        f"{name}: {len(logins)} logins read",
        f"rows read: {len(rows)}, disabled {sum(not r['IsEnable'] for r in rows)}",
        f"close time by the rule: {got.closed} of {got.entries} ({closing})",
        f"open time stated by the pack: {stated} of {got.entries}" + (f" ({missing})" if missing else ""),
        "  by rule: " + ", ".join(f"{k} {got.how[k]}" for k in STATED),
        f"dated rows in the login window that fired: {dated[FIRED]} of {dated[FIRED] + dated[UNEXPLAINED]}"
        f" ({PENDING} {dated[PENDING]}, {UNMET} {dated[UNMET]}, {UNEXPLAINED} {dated[UNEXPLAINED]})",
        f"contradictions: {len(wrong)}",
    ]
    lines += [f"  {text}" for text in wrong[:MAX_CONTRADICTIONS]]
    if len(wrong) > MAX_CONTRADICTIONS:
        lines.append(f"  +{len(wrong) - MAX_CONTRADICTIONS} more")
    return lines, not wrong and not dated[UNEXPLAINED]


# --- what is ahead ----------------------------------------------------------------------------------------------------

OPENS, CLOSES, MAY_OPEN, OPENED = "opens", "closes", "may still open", "open now"
RELEASED, WISHED, SEASON_END, PHASE_END = "hero released", "hero in the wish list", "season ends", "phase ends"
EXPIRES = "expires"
# the order of events with one time
KINDS = (OPENED, CLOSES, EXPIRES, SEASON_END, PHASE_END, OPENS, RELEASED, WISHED, MAY_OPEN)
SCHEDULED = (OPENS, CLOSES, OPENED, MAY_OPEN)  # the kinds that are about schedules
NOT_EVALUATED = "condition not evaluated"
MAX_LINES = 40

# our word for a type whose schedules each have a name of their own; for any other type the game's name says it all
WORDS = {
    "BattlePass": "battle pass", "DailyLogin": "login rewards", "Display": "notice", "Exchange": "exchange store",
    "Fund": "growth bundle", "HeroUpReward": "rate-up hero rewards", "Mall": "shop offer", "MiniStory": "side story",
    "PreorderGift": "pre-order gift", "QuestManager": "quests", "SeasonPreview": "season preview", "Shop": "store",
    "TavernPool": "recruitment pool",
}

# {schedule type: the table its `ParamID` is a key of}; `Mall` is keyed by the schedule's own id
PARAM_TABLES = {t: t for t in (
    "BattlePass", "BossRace", "BossRush", "DailyLogin", "Duel", "EliteChallenge", "Exchange", "Fund", "GRaid",
    "GridArena", "GuildVS", "GymChallenge", "HeroUpReward", "HolmesGacha", "IdleArena", "MegaBoss", "QuestManager",
    "SeasonPreview", "TavernPool", "TowerRaid")}
PARAM_TABLES.update(FishMarket="FishMarketConfig", GuildHuntRally="GuildHuntRallyAct", GuildWar="GuildWarSpan",
                    MiniStory="MiniStoryGroup", Shop="ShopSchedule", Mall="MallSchedule")
NO_PARAMETER = ("IdolTower", "Maze", "TavernPoolRerun")
# the fields read from those tables, and the second table some of them need
PARAM_FIELDS = {"HeroUpReward": ("HeroID",), "TavernPool": ("TavernUpHeroID",), "GRaid": ("GRaidMapID", "StdLvID"),
                "BossRush": ("BattleGroupID",), "EliteChallenge": ("BattleGroupID",)}
PARAM_MORE = {"GRaid": {"GRaidMap": ("Name",)}, "GymChallenge": {"GymChallengeBattle": ("BattleGroupID",)}}

# `time` is what the list sorts by (OPENED: the opening, which is past); `id` a schedule, a `ScheduleOpen` row
# (MAY_OPEN), an item (EXPIRES), a hero, a season or (season, phase); `type` the schedule type's name; `rule` one of
# STATED or ""; `detail` holds `row`, `closes`, `condition` and what one kind needs
Event = namedtuple("Event", "kind time id type param rule detail")

# the names for a person: {hero id: name}, {schedule id: name with our word}, {schedule id: what it is about},
# {schedule id: what only the detail file says}, {item id: name}
Labels = namedtuple("Labels", "heroes titles abouts notes items", defaults=({}, {}, {}, {}, {}))


def words(type_name):
    """A schedule type in words: `WORDS`, else its name cut at its capitals."""
    text = WORDS.get(type_name) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", type_name)
    return text[:1].upper() + text[1:].lower()


def title(type_name, name):
    """A schedule's name for a person: the game's `name`, with our word for its type when the type has one; the type
    in words when the game has no English name for it."""
    if not name:
        return words(type_name)
    return f"{name} ({WORDS[type_name]})" if type_name in WORDS else name


def param_spec(type_names):
    """{table: fields} that the parameters of these schedule types are resolved with."""
    out = {}
    for t in type_names:
        if t in PARAM_TABLES:
            out[PARAM_TABLES[t]] = PARAM_FIELDS.get(t, ())
            out.update(PARAM_MORE.get(t, {}))
    return out


def _under(table, key):
    """The rows of `table` under the id `key`, also when the table is nested."""
    return [r for k, r in table.items() if (k[0] if isinstance(k, tuple) else k) == key]


def battle_groups(type_name, param, tables):
    """The battle groups of a schedule's parameter, sorted; [] for a type that names none."""
    table = {"BossRush": "BossRush", "EliteChallenge": "EliteChallenge",
             "GymChallenge": "GymChallengeBattle"}.get(type_name)
    return sorted({r["BattleGroupID"] for r in _under(tables[table], param)}) if table else []


def about(type_name, sid, param, tables, heroes, maps, known):
    """(True when the parameter has its row, False when not, None when the type carries none; what the schedule is
    about, "" when its name says it; what tells a player nothing, for the detail file). `heroes` and
    `maps` are {id: name}, `known` the battle groups in the pack."""
    if type_name in NO_PARAMETER:
        return None, "", "no parameter"
    if type_name not in PARAM_TABLES:
        return False, f"parameter {param}", ""
    rows = _under(tables[PARAM_TABLES[type_name]], sid if type_name == "Mall" else param)
    if not rows:
        return False, f"parameter {param}, not described in the pack", ""
    row, text, note = rows[0], "", ""
    hero = row.get("HeroID") or row.get("TavernUpHeroID")
    if hero:
        text = heroes.get(hero) or f"hero {hero}"
    elif type_name == "GRaid":
        where = row["GRaidMapID"]
        text, note = f"map {maps.get(where) or where}", f"level row {row['StdLvID']}"
    elif type_name == "TowerRaid":
        text = f"raid {param}"
    groups = battle_groups(type_name, param, tables)
    if groups:
        text = f"enemy in the pack: {sum(g in known for g in groups)} of {len(groups)} groups"
    return True, text, note


def is_open(entry, now):
    """A login's schedule entry at `now`: one that closes exactly then has ended, close time 0 is no end."""
    return entry.openTs <= now and (not entry.closeTs or entry.closeTs > now)


def ahead(tables, types, now, days, login=None):
    """[Event] of `now`..`now + days` (both included), by time. `types` is {schedule id: type name}; `login` (seconds,
    Dn_User) is the newest one at `now`: without one nothing is known to have opened, so no closing, no `may still
    open`, no `open now`, no item and no season is listed. A row whose condition is false is left out. `open now` is an
    event that opened after the login by the calendar and has not closed yet."""
    end = now + days * DAY
    param_of = {i: r["ParamID"] for i, r in tables["Schedule"].items()}
    at, user = login or (0, None)
    entries = {(s.id, s.openTs): s for s in user.schedules} if user else {}
    opened = set(user.scheduleOpenIDs) if user else set()
    anchors = anchors_of(user) if user else {}
    schedules = tables["Schedule"]
    events = []

    def add(kind, time, sid, rule="", **detail):
        events.append(Event(kind, time, sid, types.get(sid, "?"), param_of.get(sid), rule, detail))

    for s in entries.values():
        if s.closeTs and now <= s.closeTs <= end:
            add(CLOSES, s.closeTs, s.id, opens=s.openTs)
    for rid, row in tables["ScheduleOpen"].items():
        if not row["IsEnable"] or condition_holds(row["Condition"]) is False:
            continue
        repeats = row["ScheduleType"] == BY_DATE and row["IntervalDays"] > 0
        if rid in opened and not repeats:
            continue
        rule = ANCHOR if row["ScheduleType"] != BY_DATE else INTERVAL if repeats else DATE
        since = open_times(row, at + 1, now - 1, anchors)[0] if user else []
        begun = False
        for time in since + open_times(row, now, end, anchors)[0]:
            for sid in row["ScheduleIDs"]:
                if (sid, time) in entries:
                    continue
                closes = close_time(time, schedules[sid]) if sid in schedules else None
                if time < now and closes is not None and 0 < closes <= now:
                    continue
                begun |= time < now
                add(OPENS if time >= now else OPENED, time, sid, rule, row=rid, closes=closes, expires=row["ExpireTs"],
                    condition=row["Condition"], **({"every": row["IntervalDays"]} if repeats else {}))
                if closes and closes <= end:
                    add(CLOSES, closes, sid, rule, row=rid, opens=time, condition=row["Condition"])
        if user and rule == DATE and not begun and 0 < row["StartDate"] < now < row["ExpireTs"]:
            ids = row["ScheduleIDs"]
            events.append(Event(MAY_OPEN, row["ExpireTs"], rid, types.get(ids[0], "?") if ids else "?", None, rule,
                                {"row": rid, "schedules": ids, "since": row["StartDate"],
                                 "unseen": row["StartDate"] > at, "condition": row["Condition"]}))
    for hero, row in tables["UnitTime"].items():
        if tables["Unit"].get(hero, {}).get("UnitType") == HERO:
            events += [Event(kind, row[field], hero, "", None, "", {})
                       for kind, field in ((RELEASED, "EnableTime"), (WISHED, "WishHeroTime"))
                       if now <= (row[field] or 0) <= end]
    for item in sorted({x.tid for x in user.items if x.amount} if user else ()):
        row = tables["Item"].get(item)
        if row and row["FadeType"] == DEADLINE and now <= row["FadeParam"] <= end:
            events.append(Event(EXPIRES, row["FadeParam"], item, "", None, "", {}))
    season = getattr(getattr(user, "base", None), "currentSeason", None)
    ends = [(SEASON_END, i, r) for i, r in tables["Season"].items() if i == season]
    phases = sorted((i, r) for i, r in tables["SeasonPhase"].items() if i[0] == season)
    ends += [(PHASE_END, i, r) for i, r in phases[:-1]]
    events += [Event(kind, r["CloseTs"], i, "", None, "", {}) for kind, i, r in ends
               if now <= (r["CloseTs"] or 0) <= end]
    return sorted(events, key=lambda e: (e.time, KINDS.index(e.kind), e.id))


def unreleased(tables):
    """The heroes that are in the pack with a script and are not enabled."""
    return sorted(i for i, r in tables["Unit"].items() if r["UnitType"] == HERO and not r["Enable"] and r["Script"])


def schedules_of(events):
    """The schedule ids the events are about, sorted."""
    return sorted({i for e in events if e.kind in SCHEDULED
                   for i in (e.detail["schedules"] if e.kind == MAY_OPEN else (e.id,))})


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def days_from(ts, now):
    """`today`, `tomorrow`, `in N days` or `N days ago`: the difference of the two UTC dates."""
    n = ts // DAY - now // DAY
    return {0: "today", 1: "tomorrow", -1: "yesterday"}.get(n, f"in {n} days" if n > 0 else f"{-n} days ago")


def unsure(event):
    """Whether the event also depends on a condition that is not evaluated here."""
    return "condition" in event.detail and condition_holds(event.detail["condition"]) is None


def _what(sid, type_name, labels):
    name, more = labels.titles.get(sid) or words(type_name), labels.abouts.get(sid)
    return f"{name} - {more}" if more and more not in name else name


def event_text(event, labels=Labels(), ids=()):
    """What happens, in words. `ids` is every schedule the line stands for (default: the event's own)."""
    e, d = event, event.detail
    tail = f" ({NOT_EVALUATED})" if unsure(e) else ""
    which = f"(id {', '.join(map(str, ids or (e.id,)))})"
    if e.kind in (OPENS, OPENED):
        until = "" if d["closes"] is None else f", until {utc(d['closes'])}" if d["closes"] else ", no end"
        if e.kind == OPENED:
            until += "; opened after the login"
        again = f", again every {d['every']} days" if e.kind == OPENS and "every" in d else ""
        head = "opens" if e.kind == OPENS else "open now by the calendar"
        return f"{head}: {_what(e.id, e.type, labels)}{until}{again} {which}{tail}"
    if e.kind == CLOSES:
        return f"closes: {_what(e.id, e.type, labels)} {which}{tail}"
    if e.kind == MAY_OPEN:
        seen = "; it started after the login, so it may be open already" if d["unseen"] else ""
        what = " and ".join(dict.fromkeys(_what(i, e.type, labels) for i in d["schedules"]))
        return (f"may still open until {utc(e.time)}: {what}, back-dated to {utc(d['since'])}{seen} "
                f"(open row {e.id}){tail}")
    if e.kind in (RELEASED, WISHED):
        who = labels.heroes.get(e.id) or f"hero {e.id}"
        return f"{who} is released" if e.kind == RELEASED else f"{who} can be put on the wish list"
    if e.kind == EXPIRES:
        name = labels.items.get(e.id)
        return f"{name} (item {e.id}) expires" if name else f"item {e.id} expires"
    return "the season ends" if e.kind == SEASON_END else f"phase {e.id[1]} of the season ends"


def event_rows(events, now, labels=Labels()):
    """(the lines of the events, how many repeats are left out). Openings or closings that read the same at one time
    are one line with every id. Of an event that comes back every few days the occurrence open now and the next
    opening are printed, with the period."""
    groups, seen, left = {}, set(), 0
    for e in events:
        if e.rule == INTERVAL and e.kind != OPENED:
            if e.kind != OPENS or e.id in seen:
                left += 1
                continue
            seen.add(e.id)
        same = e.kind in (OPENS, CLOSES, OPENED)
        key = (e.time, e.kind, _what(e.id, e.type, labels), e.detail.get("closes"), e.detail.get("every"), unsure(e))
        groups.setdefault(key if same else e[:3], []).append(e)
    return [f"  {utc(g[0].time)}, {days_from(g[0].time, now)}: {event_text(g[0], labels, [e.id for e in g])}"
            for g in groups.values()], left


def list_lines(name, events, now, days, login, labels, waiting, tail):
    """The lines of `tools.almanac list`, at most `MAX_LINES`. `waiting` is how many heroes are not released, `tail`
    (lines before the last one, the text after the count)."""
    if login:
        n = [s for s in login[1].schedules if is_open(s, now)]
        head = [f"{name}: {utc(now)} and the {days} days after it; newest login {utc(login[0])}",
                f"open now by that login: {len(n)} events, {sum(not s.closeTs for s in n)} of them with no end"]
    else:
        head = [f"{name}: {utc(now)} and the {days} days after it; no login at or before that time, so what is open "
                "already is not known"]
    foot = [f"not dated: {waiting} heroes in the pack and not released"]
    rows, left = event_rows(events, now, labels)
    if left:
        foot.append(f"not printed: {left} later openings and closings of the events that come back every few days")
    if any(unsure(e) for e in events):
        foot.append(f"{NOT_EVALUATED}: the event also asks something of the account, such as a stage reached, that is "
                    "not checked here")
    foot += [*tail[0], f"ahead: {len(events)} rows; {tail[1]}"]
    room = MAX_LINES - len(head) - len(foot)
    if len(rows) > room:
        rows = rows[:room - 1] + [f"  +{len(rows) - room + 1} more"]
    return head + rows + foot


# --- the ledger -------------------------------------------------------------------------------------------------------

TRUE, FALSE, UNSEEN, WAITING, LATER = "true", "false", "not observable", "pending", "not due"
NO_LOGIN, NO_FIELD = "no login in its span", "no login field shows it"
NO_TIME, NOT_SHOWN = "opened, time not shown", "a login in its span does not show it"
NO_OPEN_ROW = "its open row is not in the pack that is read"
OTHER, NOT_OPENED = "only another opening of the event shown", "it could open and did not"
FORECAST = (OPENS, CLOSES, MAY_OPEN, EXPIRES, RELEASED, WISHED, SEASON_END, PHASE_END)  # every kind but OPENED


def _key(record):
    """What a ledger record is about: one event of one pack for one account."""
    i = record["id"]
    return (record["acct"], record["pack"], record["kind"], tuple(i) if isinstance(i, (list, tuple)) else i,
            record["time"])


def back_test(record):
    """Whether the command that wrote the record ran after the time it was written as of: what it says of the time
    between was past already. Without `--at` both times are the same."""
    return record["clock"] > record["written"]


def new_records(events, have, written, **stamp):
    """(the ledger records of `events` that `have` (records) lacks, how many it has, how many are refused because their
    time is before `written`). `stamp` holds `acct`, `pack` (hash), `read` (the pack's time) and `clock` (when the
    command ran: later than `written` in a back-test). An event that is open already is no forecast. A back-test in
    `have` does not stop a forecast written ahead of time: only that one counts for the calendar."""
    seen, real = {_key(r) for r in have}, {_key(r) for r in have if not back_test(r)}
    out, known, refused = [], 0, 0
    for e in events:
        if e.kind not in FORECAST:
            continue
        record = {**e._asdict(), "written": written, **stamp}
        if e.time < written:
            refused += 1
        elif _key(record) in (seen if back_test(record) else real):
            known += 1
        else:
            seen.add(_key(record))
            if not back_test(record):
                real.add(_key(record))
            out.append(record)
    return out, known, refused


def _whole(record):
    """Whether a ledger record has everything `score` reads, each of its type. Raises on what is no record at all."""
    def number(v):
        return type(v) is int and 0 <= v < 1 << 36  # a time that `utc` can print

    kind, rule, d = record["kind"], record["rule"], record["detail"]
    need = {OPENS: ("row", "expires"), MAY_OPEN: ("row", "since"),
            CLOSES: ("opens", "row") if rule else ("opens",)}.get(kind, ())
    ids = record["id"] if isinstance(record["id"], list) else [record["id"]]
    return (kind in FORECAST and rule in ("", *STATED) and all(map(number, ids))
            and all(isinstance(record[k], str) for k in ("acct", "pack", "type"))
            and all(number(record[k]) for k in ("time", "written", "clock", "read"))
            and isinstance(d, dict) and all(number(d[k]) for k in need)
            and (kind not in (OPENS, MAY_OPEN) or isinstance(d["condition"], str))
            and (kind != OPENS or d["closes"] is None or number(d["closes"])))


def parse_ledger(text):
    """(the records of the ledger's text, how many lines could not be read or lack what `score` reads)."""
    records, bad = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            good = _whole(record)
        except (KeyError, ValueError, TypeError):
            good = False
        if good:
            records.append(record)
        else:
            bad += 1
    return records, bad


def one_each(records):
    """(the records without a second one of the same event, how many are left out). A forecast written ahead of time
    goes before a back-test, whichever line comes first; else the first line stays."""
    first = {}
    for r in sorted(records, key=back_test):
        first.setdefault(_key(r), r)
    kept = [r for r in records if first[_key(r)] is r]
    return kept, len(records) - len(kept)


def _elsewhere(record, opened, opens, anchors):
    """Whether an entry of the record's schedule that opened at `opened` can belong to another opening than the forecast
    one: that of another row of `opens` which names the schedule, or another occurrence of a row that comes back."""
    row = record["detail"]["row"]
    if record["rule"] == INTERVAL:
        step = opens[row]["IntervalDays"] * DAY if row in opens else 0
        if not step or (opened - record["detail"]["opens"]) % step == 0:
            return True
    others = {"ScheduleOpen": {i: r for i, r in opens.items() if i != row}}
    return explain(Sighting(record["id"], opened, (), 0), others, anchors) not in (NO_ROW, CONTRADICTION)


def _moved(record, inside, opens):
    """The verdict when the logins `inside` the record's span give the forecast opening another time, else None. It is
    `false` only when `opens` has the record's own row: a table without it may lack the row that explains the entry."""
    start = record["detail"]["opens"] if record["kind"] == CLOSES else record["time"]
    times = {s.openTs for _, user in inside for s in user.schedules if s.id == record["id"] and s.openTs != start
             and not _elsewhere(record, s.openTs, opens, anchors_of(user))}
    if not times:
        return None
    if record["detail"]["row"] not in opens:
        return UNSEEN, NO_OPEN_ROW
    return FALSE, f"a login gives the open time {min(times)}"


def judge_record(record, logins, now, opens):
    """(verdict, reason) of a ledger record by the logins [(seconds, Dn_User)] after it was written, oldest first:
    `true`, `false`, `not observable`, `pending` (it can still be settled) or `not due` (its time has not come).
    `opens` is the pack's table `ScheduleOpen`: an entry that another of its rows explains does not make a forecast
    false."""
    kind, time, sid, d = record["kind"], record["time"], record["id"], record["detail"]
    if time > now and kind != MAY_OPEN:
        return LATER, ""
    after = [(at, user) for at, user in logins if at > record["written"]]

    def within(start, *ends):
        return [(at, user) for at, user in after if start <= at and all(not end or at < end for end in ends)]

    if kind == CLOSES:
        ends = {s.closeTs for _, user in after for s in user.schedules if (s.id, s.openTs) == (sid, d["opens"])}
        if ends:
            return (TRUE, "") if ends == {time} else (FALSE, f"a login gives the close time {min(ends - {time})}")
        inside = within(d["opens"], time)
        moved = _moved(record, inside, opens) if record["rule"] else None  # without a rule a login gave the opening
        if moved:
            return moved
        return UNSEEN, NOT_SHOWN if inside else NO_LOGIN
    if kind == MAY_OPEN:  # it says that the row can open, so a row that did not proves nothing wrong
        if any(d["row"] in user.scheduleOpenIDs for _, user in after):
            return TRUE, ""
        return (UNSEEN, NOT_OPENED) if any(at >= time for at, _ in after) else (WAITING, "")
    if kind != OPENS:
        return UNSEEN, NO_FIELD
    holds, closes = condition_holds(d["condition"]), d["closes"]
    over = closes and now >= closes
    if record["rule"] == INTERVAL:
        inside = within(time, closes)
        if any((s.id, s.openTs) == (sid, time) for _, user in inside for s in user.schedules):
            return TRUE, ""
        if not inside:
            return UNSEEN if over else WAITING, NO_LOGIN
        return (FALSE, "a login inside its span does not list it") if holds else (UNSEEN, NOT_EVALUATED)
    if any(d["row"] in user.scheduleOpenIDs for at, user in after if at < time):
        return FALSE, "a login before its time lists the row"
    seen = within(time)
    if any((s.id, s.openTs) == (sid, time) for _, user in seen for s in user.schedules):
        return TRUE, ""
    moved = _moved(record, within(time, closes), opens)
    if moved:
        return moved
    inside = within(time, closes, d["expires"])  # a login after the expiry does not say that the row never opened
    if holds and any(d["row"] not in user.scheduleOpenIDs and all(s.id != sid for s in user.schedules)
                     for _, user in inside):
        return FALSE, "a login inside its span does not list it"
    if any(d["row"] in user.scheduleOpenIDs for _, user in seen):
        return UNSEEN, NO_TIME
    if not over and not (d["expires"] and any(at >= d["expires"] for at, _ in seen)):
        return WAITING, ""
    if not (inside if holds else within(time, closes)):
        return UNSEEN, NO_LOGIN
    return UNSEEN, OTHER if holds else NOT_EVALUATED


def revisions(records):
    """(how many records a newer pack gives another time, how many a newer pack forecasts at all). A pack is newer by
    its time `read`. The occurrences of a row that comes back are left out: its times are many by nature."""
    by = {}
    for r in records:
        if r["rule"] != INTERVAL:
            i, d = r["id"], r["detail"]
            what = (r["acct"], r["kind"], tuple(i) if isinstance(i, list) else i, d.get("row") or d.get("opens"))
            by.setdefault(what, []).append(r)
    moved = both = 0
    for same in by.values():
        for r in same:
            newer = [x["time"] for x in same if x["pack"] != r["pack"] and x["read"] > r["read"]]
            both += bool(newer)
            moved += bool(newer) and r["time"] not in newer
    return moved, both


def score_lines(name, records, bad, logins, now, opens):
    """(the lines of `tools.almanac score`, True when no forecast is false). `opens` as in `judge_record`."""
    records, dropped = one_each(records)
    judged = [(r, *judge_record(r, logins, now, opens)) for r in records]
    n = Counter(verdict for _, verdict, _ in judged)
    why = Counter(reason for _, verdict, reason in judged if verdict == UNSEEN)
    kinds = Counter(r["kind"] for r, verdict, _ in judged if verdict == TRUE)
    moved, both = revisions(records)

    def some(counts):
        return ", ".join(f"{k} {c}" for k, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))) or "none"

    packs = len({r["pack"] for r in records})
    lines = [f"{name}: {len(logins)} logins read; {len(records)} forecasts from {packs} packs, not due yet {n[LATER]}"]
    if bad:
        lines.append(f"ledger lines that could not be read: {bad}")
    if dropped:
        lines.append(f"second records of an event, not counted: {dropped} (a real forecast goes before a back-test)")
    lines += [f"true, by kind: {some(kinds)}", f"not observable, by reason: {some(why)}",
              f"revised by a newer pack: {moved} of {both} that it forecasts too"]
    for r, verdict, reason in judged:
        if verdict == FALSE:
            what = words(r["type"]) if r["type"] else "hero or season"
            lines.append(f"  false: {what} {r['kind']} {utc(r['time'])} (id {r['id']}, open row "
                         f"{r['detail'].get('row', 'none')}, by {r['rule'] or 'the login'}): {reason}")

    def totals(n):
        return (f"due {n[TRUE] + n[FALSE] + n[UNSEEN]}: true {n[TRUE]}, false {n[FALSE]}, not observable {n[UNSEEN]}; "
                f"pending {n[WAITING]}")

    past = Counter(verdict for r, verdict, _ in judged if back_test(r))
    lines += [f"  written ahead of time: {totals(n - past)}, not due yet {n[LATER] - past[LATER]}",
              f"  back-tests: {totals(past)}, not due yet {past[LATER]}", f"forecasts {totals(n)}"]
    return lines, not n[FALSE]


# --- two packs --------------------------------------------------------------------------------------------------------

# the fields of a `ScheduleOpen` row that make its times
TIMES = ("ScheduleType", "StartDate", "IntervalDays", "StartDays", "ExpireTs")
MAX_NAMES = 25


def _times(row, schedules):
    return (*(row[f] for f in TIMES), *((i, close_time(0, schedules[i])) for i in row["ScheduleIDs"] if i in schedules))


def releases(tables):
    """{hero: release time} of the heroes that have one."""
    return {i: r["EnableTime"] for i, r in tables["UnitTime"].items()
            if r["EnableTime"] and tables["Unit"].get(i, {}).get("UnitType") == HERO}


def last_dated(tables):
    """The last `StartDate` of the enabled rows that open once by date and whose condition is not false, 0 without one.
    A row that comes back every few days never ends, so it says nothing of how far a pack looks ahead."""
    return max((r["StartDate"] for r in tables["ScheduleOpen"].values()
                if r["IsEnable"] and r["ScheduleType"] == BY_DATE and not r["IntervalDays"]
                and condition_holds(r["Condition"]) is not False), default=0)


def diff_lines(old, new, types, old_files, new_files, read):
    """The lines of `tools.almanac diff` after the two packs': what the tables `new` add to `old` or move. `types` is
    {schedule id: type name} of the new pack, the files are the names of the packs' tables, `read` the time the new
    pack was read or None."""
    a, b = old["ScheduleOpen"], new["ScheduleOpen"]
    added = [b[i] for i in sorted(b.keys() - a.keys())]
    enabled = [r for r in added if r["IsEnable"]]
    dated = [r for r in enabled if r["ScheduleType"] == BY_DATE and r["StartDate"]]
    both = sorted(a.keys() & b.keys())
    moved = [i for i in both if a[i]["IsEnable"] and b[i]["IsEnable"]
             and _times(a[i], old["Schedule"]) != _times(b[i], new["Schedule"])]
    lines = [f"open rows: {len(a)} -> {len(b)}; added {len(added)}, gone {len(a.keys() - b.keys())}",
             f"dated rows added: {len(dated)}" + (f", from {utc(min(r['StartDate'] for r in dated))} to "
                                                  f"{utc(max(r['StartDate'] for r in dated))}" if dated else "")]
    kinds = Counter(types.get(i, "?") for r in dated for i in r["ScheduleIDs"])
    if kinds:
        lines.append("  their schedules by type: " + ", ".join(
            f"{k} {n}" for k, n in sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))))
    on = sum(b[i]["IsEnable"] and not a[i]["IsEnable"] for i in both)
    off = sum(a[i]["IsEnable"] and not b[i]["IsEnable"] for i in both)
    lines += [f"other rows added: not dated {len(enabled) - len(dated)}, disabled {len(added) - len(enabled)}",
              f"rows switched on: {on}, off: {off}", f"rows whose time changed: {len(moved)}"]
    for i in moved[:MAX_CONTRADICTIONS]:
        what = [f"{f} {a[i][f]} -> {b[i][f]}" for f in TIMES if a[i][f] != b[i][f]]
        lines.append(f"  open row {i}: " + (", ".join(what) or "its schedules or their length"))
    if len(moved) > MAX_CONTRADICTIONS:
        lines.append(f"  +{len(moved) - MAX_CONTRADICTIONS} more")
    was, now = releases(old), releases(new)
    gained = sorted(now.keys() - was.keys())
    lines.append(f"heroes that gained a release time: {len(gained)}"
                 + (f" ({', '.join(map(str, gained))})" if gained else "")
                 + f"; release time moved: {sum(was[i] != now[i] for i in was.keys() & now.keys())}")
    ends = [(old[t].get(i), r) for t in ("Season", "SeasonPhase") for i, r in new[t].items()]
    lines.append(f"seasons and phases added: {sum(r is None for r, _ in ends)}; end moved: "
                 f"{sum(r is not None and r['CloseTs'] != x['CloseTs'] for r, x in ends)}")
    fresh = sorted(new_files - old_files)
    more = [f"+{len(fresh) - MAX_NAMES} more"] if len(fresh) > MAX_NAMES else []
    lines.append(f"tables that are new: {len(fresh)}" + (f": {', '.join(fresh[:MAX_NAMES] + more)}" if fresh else ""))
    last = last_dated(new)
    if read is None:
        lines.append("look-ahead: not known, the new pack has no manifest")
    elif last <= read:
        lines.append("look-ahead: 0 days, no dated row starts after the new pack was read")
    else:
        lines.append(f"look-ahead: {last // DAY - read // DAY} days, from when the new pack was read to its last dated "
                     f"row, {utc(last)}")
    return lines
