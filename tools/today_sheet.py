"""Which battles a day has: the targets of the day sheet, resolved as the search commands resolve them (SRV-19).

Why: "what do I play today, and with which team" needs the boss, the week and the open floors of a date, and the
standard level a search was run at. `tools.modes` works them out for one mode at a time, on the way to a search. These
functions give the same as data, and `tools.today sheet` prints them with the saved teams (`gamelab.web.today.join`).

How: `realm`, `hunt` and `dura` call the helpers that `tools.modes.dream_realm`, `dream_hunt` and `dura` call, in the same
order (READ IN CODE there and in `tools.info.realm_rows`, `hunt_line`), and turn each `ValueError` into the row's `why`.
Nothing here is a second rule: `--verify` runs the three commands with `--show` and compares the keys they print.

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
from tools import almanac_rows, info, modes, today_rows

MODES = ("dream-realm", "dura", "dream-hunt")
REPO = Path(__file__).resolve().parent.parent
CHILD_TIMEOUT = 600
VERSION = 1
EVENT_DAYS, MAX_EVENTS, MAX_LINES = 7, 8, 30
ENDS = (almanac_rows.CLOSES, almanac_rows.EXPIRES, almanac_rows.SEASON_END, almanac_rows.PHASE_END)
# the counter of a mode's free attempts; Dura's Trials has none
ATTEMPTS = {"dream-realm": "ParamCD_DreamBossDailyTicket", "dream-hunt": "ParamCD_BossRaceBattleCD"}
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
                "note": how if how.startswith("ASSUMED") else "", "source_ms": ms}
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
                "source_ms": login_ms}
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


def dura(user, reply, cfg, when, login_ms=0):
    """The row of Dura's Trials at `when`: the day's tower, the floors to sweep (`sweep`: [first, last] or None) and the open
    floors above both those and the finished one. The progress is the newer of the login (`login_ms`) and the panel `reply`. At the cap `floors` is empty and `next_unlock` is the date of the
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
        infos, ms = user.idolTower.baseInfos, login_ms
        if reply and reply[1] > login_ms:
            infos, ms = reply[0].trialBaseInfos, reply[1]
        done = next((b.maxFinishedFloor for b in infos if b.id == tower), 0)
        limit = read_sweep(cfg).get(day, 0)
        first, last, _notes = modes.pick_range(max(done, limit), cap, max(rows), None, None, tower, rows)
        later = modes.next_unlock(rows, day) if first > last else None
        return {"tower": tower, "schedule": sid, "day": day, "done": done, "cap": cap, "source_ms": ms,
                "sweep": [done + 1, limit] if limit > done else None,
                "floors": [[n, rows[n][0]] for n in range(first, last + 1)],
                "next_unlock": later and (_day(when) + timedelta(days=later - day)).isoformat()}
    return _row("dura", _day(when), build)


def targets(got, login, replies, when, days):
    """The rows of `days` days from `when` (seconds): the first day as of `when`, each later one as of its 00:00 UTC. `login` is
    (svrMs, Dn_User), `replies` {`dream-realm`, `dura`: `newest_reply`'s result}."""
    ms, user = login
    rows = []
    for k in range(days):
        date = _day(when) + timedelta(days=k)
        at = modes.day_ts(date) if k else when
        rows += [realm(replies["dream-realm"], got.cfg, user, date), dura(user, replies["dura"], got.cfg, at, ms),
                 hunt(user, got.cfg, at, ms)]
    return rows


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


def sheet_doc(account, rows, counters, events, days):
    """The content of the sheet file. `counters` is `tools.today_rows.detail_doc`: its listed rows go in, and the attempts of
    a mode go to the mode's row of the first day, which is the day they were counted for."""
    listed = [{k: r[k] for k in COUNTER_KEYS} for r in counters["rows"] if not r["not_listed"]]
    by_name = {r["name"]: r for r in listed}
    first = rows[0]["date"]
    rows = [{**r, "attempts": {k: by_name[ATTEMPTS[r["mode"]]][k] for k in ("left", "max", "state")}}
            if r["date"] == first and ATTEMPTS.get(r["mode"]) in by_name else r for r in rows]
    return {"version": VERSION, "account": account, "days": days, "rows": rows, "counters": listed, "events": events,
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
                + (f" ({row['note']})" if row["note"] else ""))
    if row["mode"] == "dream-hunt":
        return f"week {row['week']} of {row['weeks']}, group {row['group']}, standard level {row['std_level']}"
    swept = f"tower {row['tower']}, sweep {web_today.floors_text(*row['sweep'])} in the game, no battle needed" if row.get("sweep") else ""
    if not row["floors"]:
        later = f"until {row['next_unlock']}" if row["next_unlock"] else "for good"
        top = row["sweep"][1] if swept else row["done"]
        return f"{swept or 'tower ' + str(row['tower'])}: no open floor above {top} {later}"
    return f"{swept + ', then' if swept else 'tower ' + str(row['tower']) + ','} {web_today.floors_text(row['floors'][0][0], row['floors'][-1][0])}"


def row_line(row, now=0, login=0):
    """The line of a joined row (`gamelab.web.today.join`), with the age of its source when that is older than the last daily
    reset before `now` or than the newest `login` (seconds)."""
    head = f"  {row['date']} {saved.LABEL[row['mode']]}: "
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
    if row["team"] is None:
        return f"{text}: {row['none'][1]}"
    return f"{text}: {row['team']['text']}, {row['team']['name']}"


def count_line(rows):
    """The last line, over the joined rows of the sheet's first day."""
    day = [r for r in rows if r["date"] == rows[0]["date"]]
    resolved = [r for r in day if "why" not in r]
    return (f"battle rows: {len(resolved)} of {len(day)} modes resolved; with a saved team for the day's target: "
            f"{sum(r['team'] is not None for r in resolved)} of {len(resolved)}")


def sheet_lines(head, rows, events, detail, now=0, login=0):
    """The lines of the sheet, at most `MAX_LINES`: the two `head` lines of `tools.today list`, the joined rows, the events that
    end, the counts and the name of the file. Rows go before events when there is not room for both."""
    room = MAX_LINES - len(head) - 3
    lines = [row_line(r, now, login) for r in rows]
    if len(lines) > room:
        lines = lines[:room - 1] + [f"  +{len(lines) - room + 1} more rows (the detail file has every row)"]
    ends = [e for e in events["rows"] if e["kind"] in ENDS]
    shown = ends[:min(MAX_EVENTS, room - len(lines))]
    lines += [f"  {almanac_rows.utc(e['time'])} {e['text']}" for e in shown]
    more = f" ({len(ends) - len(shown)} not shown)" if len(ends) > len(shown) else ""
    closing = f"{len(ends)}{more}" if events["read"] else events["why"]
    return [*head, *lines, f"events closing within {events['days']} days: {closing}", count_line(rows), f"detail: {detail}"]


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
    closed is named and not compared: the command prints a week in the debrief too."""
    lines = [f"  {r['mode']}: closed, not compared" for r in rows if r.get("closed")]
    lines += [f"  {r['mode']}: {web_today.floors_text(*r['sweep'])} compared as open, to be swept" for r in rows if r.get("sweep")]
    rows, equal, bad = [r for r in rows if not r.get("closed")], 0, False
    with tempfile.TemporaryDirectory() as tmp:
        refused = Path(tmp) / "battles"
        for row in rows:
            argv = [sys.executable, "-m", "tools.modes", row["mode"], *map(str, folders), "--date", row["date"], "--show"]
            code, text = (run or run_child)(argv + (["--acct", acct] if acct else []), {**os.environ, NO_BATTLE: str(refused)})
            want, have = shown_key(row["mode"], text), row_key(row)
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
