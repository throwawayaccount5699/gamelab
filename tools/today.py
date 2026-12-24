"""What the account's daily and weekly counters hold, from the replies on disk and the client's own rule (OPT-67).

    .venv/bin/python -m tools.today check --acct NAME [FOLDER ...]
    .venv/bin/python -m tools.today list --acct NAME [--at TIME] [--out FILE] [FOLDER ...]

Why: a list of what is left to do today is only worth reading when its numbers are the client's. `check` tests that on
every counter state on disk; `list` prints the open free counters. Both read the work folder only and send nothing.

How:
- The counters (`msg.CD`) are read from every reply and push of the account's folders: the capture folders given (else
  every folder of `WORK/captures/streams`) plus the fetch sessions and mode states beside them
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

Every time printed is UTC.

Exit codes: 0 every count is full, or the list was printed; 1 no login of the account, no counter state (`list`: none
at or before now), no capture folder, no decoded pack, no request key, a runtime that cannot take the account's
effects, or a machine clock more than 300 s behind the newest state; 2 usage, a FOLDER that is not a directory, an
`--out` inside the repository, two accounts in the folders and no `--acct`, an unknown account or a bad registry file;
25 (`check`) a count is short, or the client's code raised on a state.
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
from tools import accounts, capture_coverage, info, lineup, modes, today_rows  # noqa: E402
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


def _shown(path):
    """`path` as `WORK/...` when it is in the main work folder."""
    work = capture_coverage.main_work().resolve()
    return f"WORK/{path.relative_to(work).as_posix()}" if path.is_relative_to(work) else str(path)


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
    schedules = []
    if len(user.schedules):
        with modes.quiet():  # the game's Lua prints to fd 1
            types = info.schedule_types(got.cfg, got.pool)
            days = schedule_days(got.cfg)
        schedules = [today_rows.schedule_at(types.get(s.id, "?"), s, days.get(s.id), clock.now) for s in user.schedules]
    board = today_rows.build_board(kept, evaluate, clock.now, _labels(got.pool),
                                   single=today_rows.single_names(sightings), schedules=schedules)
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
                       help="capture folders with *_dn.bin streams (default: every folder of WORK/captures/streams)")
        return p

    command("check", cmd_check, "compare every counter state on disk with the client's own counter rule")
    p = command("list", cmd_list, "the open free daily and weekly counters, and what the next reset takes away")
    p.add_argument("--at", metavar="TIME", type=_time_arg, action=accounts._Once,
                   help="list as of this time, YYYY-MM-DD or YYYY-MM-DDTHH:MM in UTC (default: now)")
    p.add_argument("--out", metavar="FILE", type=info._work_arg,
                   help="the detail file (default: WORK/today/NAME.json)")
    return ap


def main(argv=None, now=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    for d in args.folders:
        if not d.is_dir():
            ap.error(f"{d} is not a directory")
    if getattr(args, "out", None) is not None:
        try:
            args.out = ensure_outside_repo(args.out)
        except InsideRepoError:
            ap.error("--out must be outside the repository (docs/data-policy.md)")
        if args.out.is_dir():
            ap.error(f"--out {args.out} is a directory")
    try:
        got = info.load(args)
    except info.Stop as e:
        print(f"today: {e}", file=sys.stderr)
        return e.code
    return args.run(args, got, int(time.time()) if now is None else now)


if __name__ == "__main__":
    sys.exit(main())
