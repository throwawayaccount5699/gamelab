"""What the account's daily and weekly counters hold, from the replies on disk and the client's own rule (OPT-67).

    .venv/bin/python -m tools.today check --acct NAME [FOLDER ...]
    .venv/bin/python -m tools.today list --acct NAME [--at TIME] [--out FILE] [FOLDER ...]
    .venv/bin/python -m tools.today sheet --acct NAME [--days 2] [--at TIME] [--out FILE] [--verify] [FOLDER ...]
    .venv/bin/python -m tools.today at --acct NAME UNIT=FLOOR [UNIT=FLOOR ...] [--lower]

Why: a list of what is left to do today is only worth reading when its numbers are the client's. `check` tests that on
every counter state on disk; `list` prints the open free counters. Both read the work folder only and send nothing.

How:
- The counters (`msg.CD`) are read from every reply and push of the account's folders: the capture folders given (else
  every folder of `WORK/captures/streams` and the live sessions of `WORK/snapshot/streams`) plus the fetch sessions and mode states beside them
  (`tools.lineup.account_folders`, `auto`), cut to the account by `tools.modes.account_dirs`.
- The count, the maximum, the refill and the next refresh are computed by the client's `ed.CdManager` (READ IN CODE,
  `WORK/decompiled/hu_game_common3.lua` 33837-34948) in the hosted runtime of `tools.info.load`.
- The maximum depends on the account: the manager adds the effects of `ed.EffectManager`, and the one feed of that
  manager is the vault, from the login's `vaultEntries` (READ IN CODE, `hu_game_common2.lua` 294117-294124: the only
  `AddEffect` call on it in the decoded `hu_*.lua` files). Which column of a vault row counts depends on the season the
  client is in, which is the login's `base.currentSeason` (READ IN CODE, `hu_game_common1.lua` 331612-331624); without
  one it is the main season (`hu_game_common2.lua` 44112-44123).
- A monthly counter is counted, not evaluated: the client computes it with two native date helpers that the hosted
  runtime lacks.

`check` prints:
1. `NAME: S counter states in M messages of F folders (K left out); N names: single A, per-entity B; not evaluated:
   monthly Q, no rule row Z` (M: the messages that hold a counter; A, B, Q, Z: names; `, client error E` when E > 0)
2. `stamp is a period start: X of Y` (and `; unstamped U`)
3. `stored count within the client's maximum: X of Y`
4. `later count not above the prediction: X of Y (equal E, lower L)`
5. up to 3 lines, only when a count is short: the counter and its states
What each counts is in `tools.today_rows.check_counts`.

`list` prints one screen (at most 40 lines) from the newest state of every counter, whichever reply or push carried it:
1. `NAME: now <UTC> (<clock>); daily reset in <h min>, weekly in <d h>`. The clock is the machine's, or `--at`
   (`YYYY-MM-DD`, 00:00 UTC, or `YYYY-MM-DDTHH:MM`, UTC), or the newest state's time when the machine is up to 300 s
   behind it. Every reset is the client's own next refresh of a listed counter.
2. the age of the newest login and state, how many rows were seen since their last reset, the later states ignored
3. a line per listed counter: `seen`, `refilled` or `at most` (`tools.today_rows`), what the reset takes away, and
   `mode closes <MM-DD HH:MM>` when the mode's last battle time (its debrief, else its close) is within 48 h. Rows that
   end in `open now: not read` come last: what opens their mode was not read in the client's code, or the login cannot
   tell. `(before the start day)` or `(past the debrief day)` after it: the mode's schedule is open but outside its
   battle days, and the client was not read to refuse the mode both before and after them
4. `rows that lose something at the next daily reset: K of R` (left out when no daily counter is listed)
5. `not listed: ...`: the other names seen, by reason. A name that fits several is counted once: no rule row, then
   per-entity, then monthly, then cooldown (interval), then its role, then `closed`: a free counter of a mode whose
   schedule is not in the login or is over, or that the client refuses before its start day and past its debrief day
6. `roles read in code: R of S names`, S the single daily and weekly names that evaluate; `open state read: K of R
   rows`, the listed rows whose mode is known to be open
7. `closing within 48 h: N schedules`, by their close time as `tools.info schedules`; left out when the login has none
8. `N states above their maximum`, when there are any; `detail: <file>`
The login (schedules, account effects) is the newest at or before now. The detail file is `--out`, else
`<main work>/today/<name>.json`: `tools.today_rows.detail_doc`, every counter seen, listed or not.

`sheet` prints what there is to play and with which saved team, in at most 30 lines, and writes the file that the site's
`/today` page draws:
1. the first two lines of `list`
2. a line per mode (per open tower of Legend Trial; Stellar Ascent while a raid is open) and day for `--days` days (1 to 7) from the clock's, resolved by `tools/today_sheet.py` from the newest
   login at or before the clock and the newest panel replies, joined to the results of `WORK/modes/NAME`
   (`gamelab/web/today.py`). A target that cannot be read (no panel reply, a date the calendar does not hold, a
   standard-level row the client does not display) is `not resolved`, with the reason. The panel replies have no time
   limit: with `--at` in the past a reply may be newer than the time asked for
3. up to 8 of the events that end within 7 days, and `events closing within 7 days: E`. They come from a child,
   `tools.almanac list --days 7`, which also writes its own detail file; one that fails is `not read (exit C)`
4. `battle rows: R of M resolved; with a saved team for the day's target: T of R`, over the first day. A mode of
   floors counts by the next floor, and one at its cap has no target, so it has no team
5. `open targets ready: N of M today, N of M tomorrow`, then the others by their state (`gamelab/web/today.py`, "The state of a row")
6. `detail: <file>`: `--out`, else `<main work>/today/<name>-sheet.json`, or `<name>-sheet-at.json` with `--at`, which the
   site does not read (`tools.today_sheet.sheet_doc`): ids, listed
   counters, reset times and events. It names no team, because the page joins them when it is asked for
Progress in a tower is the newest of the login's, the panel reply's and the floor stated with `at`; stated floors that are
older or of another season, and a file of them that cannot be read, are named on stderr and not used.
`--verify` then runs `tools.modes dream-realm`, `dura`, `dream-hunt` and `legend-trial` with `--show`, and `tools.raid show`, for the first day (which plays nothing)
and prints `targets equal to the mode commands' own: K of M`; both sides use the newest login and 00:00 UTC of that day.
Stated floors are left out of both sides. The battle groups of the floors are not in what `--show` prints, so those are not compared.

`at` keeps floors the maintainer states (`<main work>/today/<name>-progress.json`), for the hours since the newest login. It reads the
sheet file and no reply. A unit is a tower (`legend-N`, `dura-N`) or a phase of a raid (`ascent-RAID-PHASE`); the card on `/today` names it. A floor above the last open one is
refused, one below the known one without `--lower` too, and then nothing is written. `/today` leaves the passed floors out at once.

`plan` reads the sheet file, joins it to the saved results of now, and says which open target gets a run on the PC (`tools/today_plan.py`):
the line of 5, a line for each open target without a run, and `runs: R planned, next NAME; open targets without a recipe: Z`. It writes
`<main work>/today/<name>-plan.json` and starts nothing. How a mode is searched and what that may cost are the recipes in
`<name>-daily.json`, which no tool writes; what was tried is in `<name>-ledger.json`.
Exit codes: 1 no sheet, or one of an earlier day; 2 settings or a ledger that cannot be read.

Every time printed is UTC.

Exit codes: 0 every count is full, or the list or the sheet was printed; 1 no login of the account, no counter state (`list`: none
at or before now), no capture folder, no decoded pack, no request key, a runtime that cannot take the account's
effects, or a machine clock more than 300 s behind the newest state; 2 usage, a FOLDER that is not a directory, an
`--out` inside the repository, two accounts in the folders and no `--acct`, an unknown account or a bad registry file;
25 (`check`) a count is short, or the client's code raised on a state. `sheet --verify` exits 1 when a target differs, a
command printed no target, or one tried to play a battle, and `sheet` when the events were not read (the file is
written all the same).
"""
import argparse
import contextlib
import io
import json
import re
import sys
import time
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import accounts as registry  # noqa: E402
from gamelab.paths import InsideRepoError, ensure_outside_repo  # noqa: E402
from gamelab.web import data  # noqa: E402
from gamelab.web import modes as saved  # noqa: E402
from gamelab.web import today as web_today  # noqa: E402
from tools import accounts, capture_coverage, frontier, info, lineup, modes, share_starts, today_plan, today_roster, today_rows, today_sheet  # noqa: E402
from tools.today_rows import Eval, Sighting  # noqa: E402

EXIT_NONE, EXIT_SHORT = 1, 25

# sightings: [Sighting] in read order; untimed: replies with no server time, early: pushes before the first timed reply
# of their stream, unread: streams whose reader raised (nothing of those three is in the sightings)
Read = namedtuple("Read", "sightings untimed early unread")


def _kind(reply):
    """`<module>.<body>` of a `cs.Dn`, `<module>` when the module has no body set, "" when it has no module."""
    module = reply.WhichOneof("reply")
    if module is None:
        return ""
    inner = getattr(reply, module)
    body = inner.WhichOneof("body") if "body" in inner.DESCRIPTOR.oneofs_by_name else None
    return f"{module}.{body}" if body else module


def read_sightings(folders, pool, key, messages=lineup._messages):
    """`Read` of one pass over each `*_dn.bin` of `folders`. A push has no time of its own (READ IN SCHEMA) and takes
    that of the last timed reply before it in its stream."""
    sightings, untimed, early, unread, order = [], 0, 0, 0, 0
    for d in folders:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            got, no_time, no_reply, last = [], 0, 0, None
            try:
                for m in messages(stream, pool, key, "cs.Dn"):
                    order += 1
                    if m.DESCRIPTOR.full_name == "cs.Dn":
                        if not m.svrMs:
                            no_time += 1
                            continue
                        last, kind = m.svrMs, _kind(m)
                    elif last is None:
                        no_reply += 1
                        continue
                    else:
                        kind = today_rows.PUSH_KIND
                    got += [Sighting(last, order, kind, path, cd.name, cd.leftTimes, cd.lastRefreshTs, Path(d).name)
                            for path, cd in today_rows.find_counters(m)]
            except Exception:  # not a gate stream (as `tools.played.read_events`)
                unread += 1
                continue
            sightings += got
            untimed, early = untimed + no_time, early + no_reply
    return Read(sightings, untimed, early, unread)


# Feeds the account's effects once; returns the reason when it cannot.
_FEED = """function(season, entries)
  if next(ed.EffectManager:GetAllEffect()) ~= nil then return 'the runtime already holds effects' end
  if season == 0 then season = enum.SeasonType.Mn end
  ed.getClientSeasonType = function() return season end
  local ok, err = pcall(function() ed.VaultModel.New(nil):UpdateLoginData(entries) end)
  if not ok then return 'the vault entries do not load: ' .. tostring(err) end
end"""

# {kind, why, left, top, add, next}: the kind as the client's `CalCDUsedTimes` and `CalPeriodsByPeriodType` decide it.
_EVALUATE = """function(name, left, stamp, at)
  ed.getServerTime = function() return at end
  local kind = 'unknown'
  local got = {pcall(function()
    local manager = ed.CdManager.GetInstance()
    local row = manager.cdDatas[name]
    if not row then return 'no rule row' end
    if row.Type == enum.CdType.Interval or row.Type == enum.CdType.PeriodicInterval then kind = 'interval'
    elseif row.TimePeriodType == enum.CdPeriodType.Daily then kind = 'daily'
    elseif row.TimePeriodType == enum.CdPeriodType.Weekly then kind = 'weekly'
    elseif row.TimePeriodType == enum.CdPeriodType.Monthly then kind = 'monthly' return 'monthly' end
    local cd = {name = name, leftTimes = left, lastRefreshTs = stamp}
    local out = {}
    for i, call in ipairs({{'GetCDLeftTimes', cd}, {'GetCDMaxTimes', cd}, {'GetPeriodAdd', row},
                           {'GetNextTime', cd}}) do
      local ok, value = pcall(manager[call[1]], manager, call[2])
      if not ok or type(value) ~= 'number' then return 'client error' end
      out[i] = value
    end
    return '', out[1], out[2], out[3], out[4]
  end)}
  if not got[1] then return {kind, 'client error'} end
  return {kind, got[2], got[3], got[4], got[5], got[6]}
end"""


def client_evaluator(lua, user, pool):
    """`evaluate(name, left, stamp, at)` -> `Eval` by the client's counter manager on the runtime `lua` of
    `tools.info.load`, with the effects of the login `user` (season, vault entries). ValueError when the runtime
    already holds effects (they would count twice) or the entries do not load. `pool` is not needed: the rule table is
    keyed by the counter's enum number and the kinds come from the client's own enums."""
    entries = lua.table_from([lua.table_from({"id": e.id, "completeTs": e.completeTs}) for e in user.vaultEntries])
    with modes.quiet():  # the game's Lua prints to fd 1
        problem = lua.eval(_FEED)(user.base.currentSeason, entries)
    if problem is not None:
        raise ValueError(problem)
    run = lua.eval(_EVALUATE)

    def evaluate(name, left, stamp, at):
        with modes.quiet():
            got = run(name, left, stamp, at)
        if got[2]:
            return Eval(got[1], None, None, None, None, got[2])
        return Eval(got[1], *(int(got[i]) for i in range(3, 7)), "")

    return evaluate


def schedule_days(lua):
    """{schedule id: (ActiveDays, DebriefDays)} of the client's `Schedule` table, which `tools.info.schedule_types` has
    loaded; an empty cell is 0, as the client reads it (READ IN CODE, hu_game_common3.lua 38332-38354)."""
    rows = lua.eval("""function()
      local rows = {}
      for id, r in pairs(ed.getDataTable('Schedule')) do
        rows[#rows + 1] = {id, r.ActiveDays or 0, r.DebriefDays or 0}
      end
      return rows
    end""")()
    return {int(v[1]): (v[2], v[3]) for v in rows.values()}


def _labels(pool):
    """{number: name} of the enum of the counter's `name` field."""
    enum = pool.FindMessageTypeByName(today_rows.COUNTER_TYPE).fields_by_name["name"].enum_type
    return {v.number: v.name for v in enum.values}


def _account_sightings(got, out):
    """(sightings, folders read, folders left out) of the account of `got`; no sightings, and a line that says why,
    when it has no login or its folders hold no counter."""
    if not got.logins:
        out(f"{got.name or 'no account'}: 0 logins read")
        return [], 0, 0
    dirs = list(got.folders) + lineup.account_folders(got.folders, "auto")
    with contextlib.redirect_stdout(io.StringIO()):  # its line about folders left out: line 1 counts them
        mine = modes.account_dirs(dirs, got.pool, got.key, got.logins[-1][1].uid)
    sightings = read_sightings(mine, got.pool, got.key).sightings
    left_out = len(dirs) - len(mine)
    if not sightings:
        out(f"{got.name}: no counter state in {len(mine)} folders ({left_out} left out)")
    return sightings, len(mine), left_out


def cmd_check(args, got, machine, out=print):
    sightings, folders, left_out = _account_sightings(got, out)
    if not sightings:
        return EXIT_NONE
    user = got.logins[-1][1]
    try:
        evaluate = client_evaluator(got.cfg, user, got.pool)
    except ValueError as e:
        print(f"today: {e}", file=sys.stderr)
        return EXIT_NONE
    counts = today_rows.check_counts(sightings, evaluate)
    for line in today_rows.check_lines(got.name, counts, folders, left_out, _labels(got.pool)):
        out(line)
    return 0 if today_rows.check_passes(counts) else EXIT_SHORT


def _file_name(name):
    """The detail file's name: the registered account's, or `account`."""
    return f"{name}.json" if name and registry.NAME_RE.fullmatch(name) else "account.json"


def _sheet_name(name, at=None):
    """The sheet's name. One of another time (`--at`) gets its own, so it never replaces the file the site draws."""
    return _file_name(name).replace(".json", "-sheet.json" if at is None else "-sheet-at.json")


def _shown(path):
    """`path` as `WORK/...` when it is in the main work folder."""
    work = capture_coverage.main_work().resolve()
    return f"WORK/{path.relative_to(work).as_posix()}" if path.is_relative_to(work) else str(path)


def _board(got, user, kept, sightings, evaluate, now):
    """The `Board` at `now` of the sightings `kept` (those up to `now`), with the schedules of the login `user`."""
    schedules = []
    if len(user.schedules):
        with modes.quiet():  # the game's Lua prints to fd 1
            types = info.schedule_types(got.cfg, got.pool)
            days = schedule_days(got.cfg)
        schedules = [today_rows.schedule_at(types.get(s.id, "?"), s, days.get(s.id), now) for s in user.schedules]
    return today_rows.build_board(kept, evaluate, now, _labels(got.pool), single=today_rows.single_names(sightings),
                                  schedules=schedules)


def cmd_list(args, got, machine, out=print):
    sightings, _folders, _left_out = _account_sightings(got, out)
    if not sightings:
        return EXIT_NONE
    try:
        clock = today_rows.pick_clock(machine, max(s.ms for s in sightings) // 1000, args.at)
        path = args.out or ensure_outside_repo(capture_coverage.main_work() / "today" / _file_name(got.name))
        kept = [s for s in sightings if s.ms // 1000 <= clock.now]
        logins = [(ms // 1000, user) for ms, user in got.logins if ms // 1000 <= clock.now]
        for what, found in (("counter state", kept), ("login", logins)):
            if not found:
                out(f"{got.name}: no {what} at or before "
                    f"{datetime.fromtimestamp(clock.now, timezone.utc):%Y-%m-%d %H:%M} UTC")
                return EXIT_NONE
        login, user = logins[-1]
        evaluate = client_evaluator(got.cfg, user, got.pool)
    except ValueError as e:  # the clock, or a runtime that cannot take the effects
        print(f"today: {e}", file=sys.stderr)
        return EXIT_NONE
    board = _board(got, user, kept, sightings, evaluate, clock.now)
    closing = None
    if len(user.schedules):
        closing = sum(1 for s in user.schedules if info.judge(s, clock.now) == info.OPEN and s.closeTs
                      and s.closeTs <= clock.now + today_rows.CLOSING)
    facts = (clock, login, max(s.ms for s in kept) // 1000, len(sightings) - len(kept), closing)
    doc = today_rows.detail_doc(got.name, board, *facts)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    for line in today_rows.list_lines(got.name, board, *facts, _shown(path)):
        out(line)
    return 0


def _panel_replies(got, user):
    """{mode: `tools.modes.newest_reply`'s result} of the panels a target is read from, over the folders `tools.modes` reads."""
    dirs = [str(d) for d in got.folders]
    dirs += [str(d) for d in modes.default_state(dirs)]
    with modes.quiet(), contextlib.redirect_stdout(io.StringIO()):  # it prints a line about the folders it leaves out
        found = modes.newest_replies(dirs, {"dreamBoss": ("openPanel", lambda r: len(r.bossCalendars) > 0), "idolTower": ("openPanel", None),
                                            "tower": ("openPanel", None), "towerRaid": ("openPanel", None)}, got.pool, got.key, user.uid)
    return {"dream-realm": found["dreamBoss"], "dura": found["idolTower"], "legend-trial": found["tower"],
            "stellar-ascent": found["towerRaid"]}


def _targets(*args):
    with modes.quiet(), contextlib.redirect_stdout(io.StringIO()):  # the game's Lua prints to fd 1
        return today_sheet.targets(*args)


def _saved_teams(name, login, since=None):
    """(results, roster, newest login in ms) of the account's saved teams, not ranked yet, the roster file the site checks them
    by, and the later of `login` (seconds) and the results' own. `since`: `gamelab.web.today.since_block`'s."""
    root = capture_coverage.main_work() / "modes"
    roster = saved.read_roster(root, name)
    if roster is None:
        print("today: no roster file (python -m tools.web roster), so a team is not checked against the account's heroes",
              file=sys.stderr)
    results, newest = web_today.read_results(root, name, login, since)
    return results, roster, newest


def _others(got, user, now, days):
    with modes.quiet():
        try:
            season = modes.read_legend_config(got.cfg)[0]
        except ValueError:
            season = frontier.SEASON
        lines = today_sheet.line_notes(user, today_sheet.read_or_why(today_sheet.read_lines, got.cfg, season), season, now)
        starts = today_sheet.battle_starts(got.cfg, user)
        names = today_sheet.schedule_names(got.cfg, got.pool)
    return today_sheet.others(user, names, lambda: today_sheet.newer_names(capture_coverage.main_work()), now, lines, days, starts)


def _line_tries(uid):
    """`gamelab.web.today.line_tries` of the account's stage results, in the folders `tools.frontier report` reads."""
    unlabelled = next((registry.load().get(n) for n, e in registry.settings().items() if e.get("unlabelled")), None)
    entries = [x for d in frontier.lineup_dirs(capture_coverage.main_work()) for x in data.saved_entries(d)[0]]
    return web_today.line_tries([x for x in entries if registry.result_is_of(
        (x["inputs"] if isinstance(x["inputs"], dict) else {}).get("account"), uid, unlabelled)],
                                saved.read_crystals(capture_coverage.main_work() / "web" / saved.STARTS_FILE))


def cmd_sheet(args, got, machine, out=print):
    if not got.logins:
        out(f"{got.name or 'no account'}: 0 logins read")
        return EXIT_NONE
    sightings, _folders, _left_out = _account_sightings(got, out)  # none: the sheet has targets and no counters
    try:
        path = args.out or ensure_outside_repo(capture_coverage.main_work() / "today" / _sheet_name(got.name, args.at))
        clock = today_rows.pick_clock(machine, max([got.logins[-1][0], *(s.ms for s in sightings)]) // 1000, args.at)
        logins = [x for x in got.logins if x[0] // 1000 <= clock.now]
        if not logins:
            out(f"{got.name}: no login at or before "
                f"{datetime.fromtimestamp(clock.now, timezone.utc):%Y-%m-%d %H:%M} UTC")
            return EXIT_NONE
        ms, user = logins[-1]
        replies = _panel_replies(got, user)
        stated, why = _stated(got.name, clock.now)
        rows = _targets(got, logins[-1], replies, clock.now, args.days, stated)
        with modes.quiet():
            units = today_sheet.units(got, logins[-1], replies, clock.now, stated)
        others = _others(got, user, clock.now, args.days)
        kept = [s for s in sightings if s.ms // 1000 <= clock.now]
        board = _board(got, user, kept, sightings, client_evaluator(got.cfg, user, got.pool), clock.now)
    except ValueError as e:  # the clock, or a runtime that cannot take the effects
        print(f"today: {e}", file=sys.stderr)
        return EXIT_NONE
    facts = (clock, ms // 1000, max((s.ms for s in kept), default=0) // 1000, len(sightings) - len(kept), None)
    counters = today_rows.detail_doc(got.name, board, *facts)
    events = today_sheet.read_events(args.folders, args.acct, args.at,
                                     capture_coverage.main_work() / "almanac" / f"list-{_file_name(got.name)}")
    doc = today_sheet.sheet_doc(got.name, rows, counters, events, args.days, units, others,
                                today_sheet.login_facts(got.sources, clock.now, capture_coverage.main_work().parent), today_roster.since(logins))
    today_sheet.write(path, doc)
    results, roster, newest = _saved_teams(got.name, ms // 1000, web_today.since_block(doc))
    joined = web_today.join(doc["rows"], results, roster, clock.now, newest, tries=_line_tries(user.uid), since=web_today.since_block(doc, newest))
    head = today_rows.list_lines(got.name, board, *facts, "")[:2]
    for line in today_sheet.sheet_lines(head, joined, events, _shown(path), clock.now, ms // 1000):
        out(line)
    unused = [f"{unit} ({floor}, {_minute(at)})" for unit, (at, floor, _season) in sorted(stated.items())
              if (units.get(unit, {}).get("source"), units.get(unit, {}).get("source_ms")) != ("stated", at)]
    for text in (why, f"stated floors not used, older than the game's own or of another season: {', '.join(unused)}" if unused else ""):
        if text:
            print(f"today: {text}", file=sys.stderr)
    good = events["read"]
    if args.verify:
        midnight = clock.now // today_rows.DAY * today_rows.DAY
        lines, equal = today_sheet.verify(_targets(got, got.logins[-1], replies, midnight, 1), got.folders, args.acct)
        for line in lines:
            out(line)
        good = good and equal
    return 0 if good else EXIT_NONE


def _start_file(path):
    """Whether a result file can be a start (`--teams`): teams with their heroes. How many a mode takes, its own tool says."""
    try:
        teams = json.loads(path.read_text(encoding="utf-8"))["teams"]
        return isinstance(teams, list) and bool(teams) and all(t["heroes"] and all(type(h) is int for h in t["heroes"]) for t in teams)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _start_files(pattern):
    """The files below the work folder that a pattern of a recipe finds, in name order. `{out_root}` makes one absolute."""
    work = capture_coverage.main_work()
    if Path(pattern).is_absolute():
        if not Path(pattern).is_relative_to(work):
            return []
        pattern = str(Path(pattern).relative_to(work))
    work = work.resolve()
    return [str(p) for p in sorted(work.glob(pattern)) if p.is_file() and p.resolve().is_relative_to(work)]


def _session(folder):
    """(the whole path of a session folder below the work folder, what is wrong with it as a login for the PC or "")."""
    path = capture_coverage.main_work() / folder
    if not path.is_dir():
        return str(path), "is not there"
    if not web_today.FETCH.search(path.as_posix()):
        return str(path), "is no session folder (fetch-<time>Z)"
    travels = today_sheet.login_facts([(0, path)], 0, capture_coverage.main_work().parent)["login_folder"]
    return str(path), "" if travels else "is in a folder that does not go to the PC"


def _tickets(root):
    """([{name, module, arguments, fetched}] of the runs that `scripts/pc.py` started from this machine, the names of those that cannot be read)."""
    found, bad = [], []
    for path in sorted(root.glob("*/ticket.json")):
        try:
            doc, done = json.loads(path.read_text(encoding="utf-8")), path.with_name("fetched")
            if not isinstance(doc["module"], str) or not isinstance(doc["arguments"], list) or not all(isinstance(a, str) for a in doc["arguments"]):
                raise ValueError("another shape")
            word = done.read_text(encoding="utf-8").strip() if done.exists() else None
            if word == "fetched" and json.loads(path.with_name("fetch.json").read_text(encoding="utf-8")).get("code") != 0:
                word = "partial"  # it failed, was cut, or its results are not all here
            found.append({"name": path.parent.name, "module": doc["module"], "arguments": doc["arguments"],
                          "fetched": word})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            bad.append(path.parent.name)
    return found, bad


def _same_start(file, path):
    """Whether two start files hold the same start. `path` is as a ticket has it, relative to a tree that may be gone: what counts is its
    part below the work folder."""
    work = capture_coverage.main_work().resolve()
    _, below, rest = path.partition(f"{work.name}/")
    there = (work / rest).resolve()
    if not below or not there.is_relative_to(work):
        return False
    start = share_starts.there(there)
    return start is not None and start == share_starts.there(Path(file))


def cmd_plan(args, now, out=print):
    """`plan`: which open target gets which run (`tools.today_plan`), from the sheet file. It loads no runtime and starts nothing."""
    root, again = _today_root(), f"python -m tools.today sheet --acct {args.acct}"
    try:
        uid = registry.load().get(args.acct)
        if uid is None:
            raise registry.AccountError(f"{args.acct} is not registered: python -m tools.accounts list")
        settings, ledger = today_plan.read_settings(root / f"{args.acct}-daily.json"), today_plan.read_ledger(root / f"{args.acct}-ledger.json")
    except ValueError as e:  # AccountError is one
        print(f"today: {e}", file=sys.stderr)
        return 2
    doc, why = web_today.load(root, args.acct)
    if doc is None or doc["now"] < now // today_rows.DAY * today_rows.DAY:
        print(f"today: {why or 'the sheet is of an earlier day'}: {again}", file=sys.stderr)
        return EXIT_NONE
    if doc["version"] != web_today.VERSION or "newest_ms" not in doc:
        print(f"today: the sheet is of an older version: {again}", file=sys.stderr)
        return EXIT_NONE
    # A run plays the newest login that goes to the PC. Against a newer one that stays here no result would ever be new.
    results, roster, newest = _saved_teams(args.acct, doc["newest_login"] if doc["login_ms"] is None else doc["login_ms"] // 1000,
                                           web_today.since_block(doc))
    if doc["login_ms"] is not None:
        newest = doc["login_ms"] // 1000 * 1000
    stated, _why = _stated(args.acct, now)
    rows = web_today.join(doc["rows"], results, roster, now, newest, stated, _line_tries(uid), web_today.since_block(doc, newest))
    folder = capture_coverage.main_work() / "modes" / args.acct
    tickets, bad = _tickets(capture_coverage.main_work() / "pc-runs")
    made = today_plan.plan(rows, settings, ledger, now, args.acct, (doc["login_ms"], doc["login_folder"], doc["newest_ms"]), str(folder),
                           lambda file: _start_file(folder / file), _start_files, (doc.get("roster") or {}).get("key"), _session, tickets, _same_start)
    made["lines"] = today_plan.lines(made)
    if (doc["newest_ms"] or 0) > (doc["login_ms"] or 0):
        used = f"the login of {_minute(doc['login_ms'])}" if doc["login_ms"] else "no login"
        made["lines"].insert(0, f"planned from {used}: the newest, "
                                f"{_minute(doc['newest_ms'])}, is in a folder that does not go to the PC")
    if bad:
        made["lines"].insert(0, f"tickets of runs that cannot be read, so not compared: {', '.join(bad)}")
    made["lines"].insert(0, today_sheet.ready_line(rows))
    today_sheet.write(args.out or root / f"{args.acct}-plan.json", made)
    for line in made["lines"]:
        out(line)
    return 0


def _today_root():
    return capture_coverage.main_work() / "today"


def _stated(name, now):
    """({unit: (ms, floor, season)}, why) of the floors stated up to `now` (`gamelab.web.today.read_progress`)."""
    units, why = web_today.read_progress(_today_root(), name)
    return {k: v for k, v in units.items() if v[0] // 1000 <= now}, why


def _minute(ms):
    return f"{datetime.fromtimestamp(ms // 1000, timezone.utc):%Y-%m-%d %H:%M} UTC"


def _stated_floors(items, units, lower):
    """{unit: floor} of the `UNIT=FLOOR` arguments; ValueError for one that cannot be taken, and then none is."""
    got = {}
    for item in items:
        unit, _, text = item.partition("=")
        if unit not in units:
            raise ValueError(f"{unit!r} is not one of: {', '.join(sorted(units))}")
        if unit in got:
            raise ValueError(f"{unit} is given twice")
        if not re.fullmatch(r"-?[0-9]{1,6}", text):
            raise ValueError(f"{item!r} is not UNIT=FLOOR")
        floor, have = int(text), units[unit]
        if not 0 <= floor <= have["cap"]:
            raise ValueError(f"{unit}: floor {floor} is not one of 0 to {have['cap']}, the last open one")
        if have["done"] is not None and floor < have["done"] and not lower:
            raise ValueError(f"{unit}: floor {floor} is below the finished floor {have['done']} ({have['source']}, "
                             f"{_minute(have['source_ms'])}); --lower if that is meant")
        got[unit] = floor
    return got


def cmd_at(args, now, out=print):
    """`at`: keep the floors the maintainer states. Reads the account's sheet file and no reply, so it answers at once."""
    try:
        if args.acct not in registry.load():
            raise registry.AccountError(f"{args.acct} is not registered: python -m tools.accounts list")
    except registry.AccountError as e:
        print(f"today: {e}", file=sys.stderr)
        return 2
    root = _today_root()
    doc, why = web_today.load(root, args.acct)
    if doc is None or not doc.get("units") or any("season" not in v for v in doc["units"].values()):
        print(f"today: {why or 'a sheet without towers, or of an older version'}: python -m tools.today sheet --acct {args.acct}", file=sys.stderr)
        return EXIT_NONE
    kept, why = web_today.read_progress(root, args.acct)
    if why:
        print(f"today: {why}: it is written anew", file=sys.stderr)
    units = {k: {**v, **({"done": kept[k][1], "source": "stated", "source_ms": kept[k][0]}
                         if k in kept and kept[k][2] == v["season"] and kept[k][0] > v["source_ms"] else {})} for k, v in doc["units"].items()}
    try:
        floors = _stated_floors(args.units, units, args.lower)
    except ValueError as e:
        print(f"today: {e}", file=sys.stderr)
        return 2
    kept.update({unit: (now * 1000, floor, units[unit]["season"]) for unit, floor in floors.items()})
    today_sheet.write(root / f"{args.acct}-progress.json",
                      {"version": 1, "units": {k: {"ms": ms, "floor": floor, "season": season} for k, (ms, floor, season) in kept.items()}})
    for unit, floor in floors.items():
        out(f"{unit}: finished floor {floor} (was {units[unit]['done']})")
    if any(floor < (doc["units"][unit]["done"] or 0) for unit, floor in floors.items()):
        out(f"/today shows a lower floor after: python -m tools.today sheet --acct {args.acct}")
    return 0


def default_folders():
    """The folders read when none is given: the captures and the live sessions of `tools.snapshot`, which are no default of the
    readers (`tools.lineup.account_folders`) but hold logins and panels of their own. [] without a capture folder."""
    captures = info.default_folders()
    streams = capture_coverage.main_work() / "snapshot" / "streams"
    live = sorted(p for p in streams.iterdir() if p.is_dir() and not lineup.is_offline_run(p)) if streams.is_dir() else []
    return captures + live if captures else []


def _time_arg(text):
    """`--at` as seconds: `YYYY-MM-DD` (00:00) or `YYYY-MM-DDTHH:MM`, UTC."""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(T[0-9]{2}:[0-9]{2})?", text):
        try:
            return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(f"{text!r} is not YYYY-MM-DD or YYYY-MM-DDTHH:MM (UTC)")


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m tools.today", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name, run, text):  # both read the same folders and name their account the same way
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(run=run)
        accounts.add_argument(p)
        p.add_argument("folders", metavar="FOLDER", nargs="*", type=info._work_arg,
                       help="capture folders with *_dn.bin streams (default: every folder of WORK/captures/streams "
                            "and WORK/snapshot/streams)")
        return p

    command("check", cmd_check, "compare every counter state on disk with the client's own counter rule")
    p = command("list", cmd_list, "the open free daily and weekly counters, and what the next reset takes away")
    p.add_argument("--at", metavar="TIME", type=_time_arg, action=accounts._Once,
                   help="list as of this time, YYYY-MM-DD or YYYY-MM-DDTHH:MM in UTC (default: now)")
    p.add_argument("--out", metavar="FILE", type=info._work_arg,
                   help="the detail file (default: WORK/today/NAME.json)")
    p = command("sheet", cmd_sheet, "the battles of each day and the best saved team for each")
    p.add_argument("--days", type=int, default=2, metavar="N", help="how many days, 1 to 7 (default 2)")
    p.add_argument("--at", metavar="TIME", type=_time_arg, action=accounts._Once,
                   help="the sheet as of this time, YYYY-MM-DD or YYYY-MM-DDTHH:MM in UTC (default: now)")
    p.add_argument("--out", metavar="FILE", type=info._work_arg,
                   help="the sheet file (default: WORK/today/NAME-sheet.json, with --at NAME-sheet-at.json)")
    p.add_argument("--verify", action="store_true", help="compare the first day's targets with those of tools.modes")
    text = "state how far the account is in a tower, when it has played on since its newest saved login"
    p = sub.add_parser("at", help=text, description=text)
    accounts.add_argument(p)
    p.add_argument("units", metavar="UNIT=FLOOR", nargs="+", help="the last finished floor of a tower, such as legend-1=5 (its card on /today names it)")
    p.add_argument("--lower", action="store_true", help="take a floor below the one that is known")
    text = "which open targets of the sheet get a run on the PC, in their order; it starts none"
    p = sub.add_parser("plan", help=text, description=text)
    accounts.add_argument(p)
    p.add_argument("--out", metavar="FILE", type=info._work_arg, help="the plan file (default: WORK/today/NAME-plan.json)")
    return ap


def main(argv=None, now=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.command == "at":
        if args.acct is None:
            ap.error("at needs --acct NAME")
        return cmd_at(args, int(time.time()) if now is None else now)
    if args.command == "plan" and args.acct is None:
        ap.error("plan needs --acct NAME")
    if not 1 <= getattr(args, "days", 1) <= 7:
        ap.error("--days must be 1 to 7")
    for d in getattr(args, "folders", ()):
        if not d.is_dir():
            ap.error(f"{d} is not a directory")
    if getattr(args, "out", None) is not None:
        try:
            args.out = ensure_outside_repo(args.out)
        except InsideRepoError:
            ap.error("--out must be outside the repository (docs/data-policy.md)")
        if args.out.is_dir():
            ap.error(f"--out {args.out} is a directory")
    if args.command == "plan":
        return cmd_plan(args, int(time.time()) if now is None else now)
    args.folders = args.folders or default_folders()
    try:
        got = info.load(args)
    except info.Stop as e:
        print(f"today: {e}", file=sys.stderr)
        return e.code
    return args.run(args, got, int(time.time()) if now is None else now)


if __name__ == "__main__":
    sys.exit(main())
