"""Login diff, open schedules and boss names: what a login changed, what closes soon, which boss comes (ENV-4 part 2).

    .venv/bin/python -m tools.info diff --acct NAME [--back 1] [FOLDER ...]
    .venv/bin/python -m tools.info schedules --acct NAME [--within 7] [--all] [FOLDER ...]
    .venv/bin/python -m tools.info bosses --acct NAME [--date YYYY-MM-DD] [--days 7] [--db DIR] [FOLDER ...]

Why: "what did the last login change", "which events are open, and until when" and "which boss is it on that day"
were answered by a scratch script per question, written against the captures and then lost. These commands read the
capture folders and answer in at most 15 lines each (`schedules --all` prints every row, `bosses` one row per day
asked). They read the work folder only and send nothing.

How (each READ IN CODE at the named place):
- A login is a `cs_common.Dn_User` with heroes in a reply (`tools.lineup.scan_captures`). The logins come from the
  folders given, else every folder of `<main work>/captures/streams` (`tools.capture_coverage.main_work`, whatever
  `GAMELAB_WORK_DIR` says), plus the fetch sessions and mode states beside them (`tools.lineup.account_folders`,
  `auto`). The account is `gamelab.accounts.pick` over the uids seen. Its logins are ranked by the reply's server time
  (`svrMs`), then by read order; two logins with one `svrMs` are one login (the later read is kept), and a login
  with no server time (0) ranks oldest.
- Config tables are read on the hot-update pack (`tools.mode_smoke.use_hotupdate_pack`, before any runtime exists, as
  the Dream Hunt tools do). In a FOLDER or `--db`, `WORK/` is the main work folder, whatever `GAMELAB_WORK_DIR` says
  (`_work_arg`).
- A schedule's type name is the client's `Schedule` row `Type` (read as `tools.modes.read_hunt_config` reads it)
  looked up in the enum `enumx.ScheduleType`, without the leading `ScheduleType_` when the name has one (MEASURED,
  hot-update pack: every value name has it). An id with no row prints `?`; a type number the enum
  lacks prints `type N`.
- A schedule entry is open at `t` when `openTs <= t` and (`closeTs` is 0 or `t < closeTs`): `closeTs` 0 is no end,
  and an entry that closes exactly at `t` has ended (`tools.modes.hunt_schedule`). `schedules` judges the newest
  login's entries at the time of the run, so an entry that closed after the login counts as ended.
- A hire ends at `ts + RentDurationDays * 86400`, the last record of a hero decides (`tools.accounts`, "hired
  heroes"; the length is `tools.accounts.hire_days`). `(ended)` marks an end before the newer login's time.

`diff` compares the newest login with the one `--back` places before it:
1. `NAME: login of <UTC> against <UTC> (N logins read)`
2. `heroes: A -> B; added X, removed Y, changed Z` (heroes by `tid`)
3. `  changed fields: <name> <count>, ...` when Z > 0: a field counts once per hero whose value differs; by count,
   then name; 10 names, then `+K more`
4. `parts changed: P of M: <field names>`: the top-level fields of the login other than `heroes` and `schedules`, in
   the message's own order; 12 names, then `+K more`
5. `hired: H` and per hire the hero id and its end, or `ends not known` when the hire length cannot be read
6. `schedules: opened X, closed Y`, at most 4 `opened:` and 4 `closed:` lines by id, then `+K more`

"Opened" is a schedule id the newer login lists and the older does not, "closed" the reverse; the times of an entry
both logins list are not compared. MEASURED: every entry of a login is
open at that login's time, so judging by the times gives the same ids.
ASSUMED: the server lists no entry before it opens or after it closes.
shortcut: a value the schema does not name (an unknown field) is not compared.

`schedules` prints one line of counts, then the entries not yet open and the open ones that close within `--within`
days, by close time (12 rows, then `+K more`). `--all` prints every entry: those not yet open first, the rest by close
time with `(ended)` on the ended ones, no end last.

`bosses` names the Dream Realm boss of each of `--days` days from `--date` (default: the day of the run, UTC) and the
Dream Hunt bosses of the week, with the functions `tools.modes dream-realm` and `dream-hunt` resolve them with and the
names the site's `/modes` page shows (each READ IN CODE at the named place):
- The calendar is the account's newest `dreamBoss` `openPanel` reply that has one, in the folders read and the mode
  states beside them (`tools.modes.newest_reply`, `default_state`). A day's group is `tools.modes.pick_group`, its
  levels `read_dream_config` with the reply's season, the level played `pick_level` from the reply's entry of the
  group, as `tools.modes.dream_realm` does it.
- The Dream Hunt week is `tools.modes.hunt_battle` over `read_hunt_config` and the newest login's schedules
  (`hunt_entries`), at 00:00 UTC of `--date`, or at the time of the run without it.
- The names come from the site cache (`site.db` of `--db`, default `gamelab.web.store.site_dir`, opened read-only as
  `tools.show` does): `gamelab.web.modes_pages.boss_label` and `hunt_bosses`.

Its lines, 10 with the default `--days`:
1. `NAME: Dream Realm, calendar of the panel reply of <UTC>`, or `NAME: no Dream Realm panel reply in the folders read`
2. per day `  <date>: <boss name>, <level>`, with `; ASSUMED: cycle` when the date is past the calendar's last entry;
   a day that does not resolve carries the reason (the `ValueError` text of the function that refused it, which may
   name an option of `tools.modes`)
3. `Dream Hunt week W of N: field 1 <name>; ...`, or `Dream Hunt: <the reason>`
4. `unnamed: N` when N of the names printed are not in the cache (or there is no cache): a Dream Realm boss prints as
   `boss id N`, a Dream Hunt field as `unnamed`, a week the cache does not hold as `group N` (counted once)

Every time printed is UTC.

Exit codes: 0; 1 fewer logins of the account than the command needs (the line says how many were read), no capture
folder, no decoded pack, no request key, `bosses` with no day and no Dream Hunt week resolved (its lines are printed);
2 usage (`--back` below 1, `--within` below 0, `--days` outside 1 to 14, a `--date` that is not a YYYY-MM-DD date, a
`--db` inside the repository, a FOLDER that is not a directory), two accounts in the folders and no `--acct`, an
unknown account or a bad registry file.
"""
import argparse
import contextlib
import io
import sqlite3
import sys
import time
import types
from collections import Counter, namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import accounts as registry  # noqa: E402
from gamelab.paths import InsideRepoError  # noqa: E402
from gamelab.web import modes_pages, store  # noqa: E402
from tools import accounts, capture_coverage, lineup, mode_smoke, modes  # noqa: E402

EXIT_NONE, EXIT_USAGE = 1, 2
DAY = 86400
TYPE_ENUM, TYPE_PREFIX = "enumx.ScheduleType", "ScheduleType_"
NOT_HERO_PARTS = ("heroes", "schedules")
MAX_FIELDS, MAX_PARTS, MAX_EACH, MAX_ROWS = 10, 12, 4, 12
OPEN, LATER, ENDED = "open", "not yet open", "ended"

# name: the account's name for a line; logins: [(svrMs, Dn_User)] oldest first, one per svrMs; cfg: a loaded runtime;
# folders, key: the capture folders read and the request key they were read with (`bosses` reads them once more)
# sources: [(svrMs, folder)] of every login of the account that was read
Loaded = namedtuple("Loaded", "name logins cfg pool folders key sources", defaults=((), None, ()))


class Stop(Exception):
    """`load` cannot go on: `code` is the exit code, the text the line for stderr."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# --- reading ----------------------------------------------------------------------------------------------------------

def default_folders():
    """Every folder of `<main work>/captures/streams`, sorted."""
    streams = capture_coverage.main_work() / "captures" / "streams"
    return sorted(p for p in streams.iterdir() if p.is_dir()) if streams.is_dir() else []


def own_logins(rows, table, acct=None):
    """(name, [(svrMs, Dn_User)]) of `tools.lineup.scan_captures` login rows: the account is
    `gamelab.accounts.pick(table, <uids seen>, acct)` (AccountError: an unknown name, or two accounts and no name), its
    logins sorted by (`svrMs`, read order), one per `svrMs` (the later read). The name is `acct`, else the registered
    name of the one account seen, else "an unregistered account"; None when there is no login and no name."""
    uid = registry.pick(table, sorted({r[3].uid for r in rows}), acct, None)
    by_ms = {}
    for ms, _n, _d, user in sorted((r for r in rows if r[3].uid == uid), key=lambda r: (r[0], r[1])):
        by_ms[ms] = user
    name = acct or (registry.label(table, uid) if uid is not None else None)
    return name, list(by_ms.items())


def scan_logins(dirs, pool, key):
    """The logins of `tools.lineup.scan_captures`, without its search for battles, which takes most of its time. Here and not an option
    there: every change of tools/lineup.py makes the saved stage results count as made by older code (`tools.stage_pngs.code_digest`)."""
    out, n = [], 0
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                n += 1
                for u in lineup._find(m, "cs_common.Dn_User") if m.DESCRIPTOR.full_name == "cs.Dn" else ():
                    if len(u.heroes):
                        out.append((m.svrMs, n, str(d), u))
    return out


def load(args):
    """`Loaded` for the parsed arguments (`folders`, `acct`): the folders, the hot-update pack, the schema pool and the
    request key, the account's logins, and one loaded runtime. Raises `Stop` (module docstring, exit codes)."""
    folders = list(args.folders) or default_folders()
    if not folders:
        raise Stop(EXIT_NONE, "no capture folder in the work folder (captures/streams)")
    mode_smoke.use_hotupdate_pack()
    from gamelab.server import codec
    from gamelab.sim import host
    if not host.available():
        raise Stop(EXIT_NONE, "no decoded pack in the work folder (python -m tools.decode_pkg)")
    pool, key = host.pool(), codec.request_key()
    if key is None:
        raise Stop(EXIT_NONE, "no request key in the work folder (keys/request.key)")
    try:
        table = registry.load()
        if args.acct is not None:
            registry.pick(table, [], args.acct, None)  # an unknown name stops before the folders are read
        rows = scan_logins(folders, pool, key)
        extra = lineup.account_folders(folders, "auto")
        if extra:  # the read order goes on after the captures', as `tools.lineup.read_account`
            n0 = max((r[1] for r in rows), default=0)
            rows += [(ms, n0 + n, d, u) for ms, n, d, u in scan_logins(extra, pool, key)]
        name, logins = own_logins(rows, table, args.acct)
    except registry.AccountError as e:
        raise Stop(EXIT_USAGE, str(e)) from None
    with modes.quiet():
        cfg = host.new_runtime()
        host.load(cfg)
    mine = {user.uid for _ms, user in logins}
    return Loaded(name, logins, cfg, pool, folders, key, [(ms, d) for ms, _n, d, user in rows if user.uid in mine])


def schedule_types(cfg, pool):
    """{schedule id: type name} of the client's `Schedule` table on runtime `cfg` (`Type`, through the client's tables
    as `tools.modes.read_hunt_config`), named by the enum `enumx.ScheduleType` of `pool` without a leading
    `ScheduleType_`; `type N` for a number the enum lacks (or when the pool has no such enum)."""
    f = cfg.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('Schedule') end)
      local rows = {}
      for id, r in pairs(ed.getDataTable('Schedule')) do rows[#rows + 1] = {id, r.Type or 0} end
      return rows
    end""")
    try:
        names = {v.number: v.name for v in pool.FindEnumTypeByName(TYPE_ENUM).values}
    except KeyError:
        names = {}
    out = {}
    for v in f().values():
        number = int(v[2])
        name = names.get(number)
        out[int(v[1])] = f"type {number}" if name is None else name.removeprefix(TYPE_PREFIX)
    return out


def _config(got):
    """(schedule types, hire days) of the loaded runtime; the game's Lua prints, so fd 1 is closed meanwhile."""
    with modes.quiet():
        return schedule_types(got.cfg, got.pool), accounts.hire_days(got.cfg)


# --- lines ------------------------------------------------------------------------------------------------------------

def _utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if ts else "time not known"


def _date(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else "time not known"


def _value(m, f):
    """Field `f` of message `m` as a value that compares with `==`."""
    v = getattr(m, f.name)
    if f.message_type is not None and f.message_type.GetOptions().map_entry:
        return dict(v)
    return list(v) if f.label == f.LABEL_REPEATED else v


def _differing(a, b, skip=()):
    """The names of the fields of message `b`'s type whose values differ between `a` and `b`, in the type's order."""
    return [f.name for f in b.DESCRIPTOR.fields if f.name not in skip and _value(a, f) != _value(b, f)]


def _capped(items, cap):
    return ", ".join(items[:cap] + ([f"+{len(items) - cap} more"] if len(items) > cap else []))


def _kind(types, sid):
    return f"{types.get(sid, '?')} (id {sid})"


def hired_line(user, login_ts, days):
    """`hired: H` and, per hired hero of `user.voidRent.heroes` (the last record of a hero decides), its id and its
    end `ts + days * 86400`, with `(ended)` when the end is before `login_ts`; `ends not known` when `days` is None."""
    last = {}
    for r in getattr(getattr(user, "voidRent", None), "heroes", ()):
        last[int(r.heroID)] = r
    if not last:
        return "hired: 0"
    if days is None:
        return f"hired: {len(last)}: " + ", ".join(f"hero {h}" for h in sorted(last)) + "; ends not known"
    ends = sorted((r.ts + days * accounts.HIRE_DAY_SECONDS, h) for h, r in last.items())
    return f"hired: {len(last)}: " + "; ".join(
        f"hero {h} ends {_utc(end)}" + (" (ended)" if end < login_ts else "") for end, h in ends)


def diff_lines(name, logins, back, types, days):
    """The lines of `diff` (module docstring) for `logins` [(svrMs, Dn_User)] oldest first, which holds more than
    `back` entries: the last against the one `back` places before it."""
    (new_ms, new), (old_ms, old) = logins[-1], logins[-1 - back]
    lines = [f"{name}: login of {_utc(new_ms // 1000)} against {_utc(old_ms // 1000)} ({len(logins)} logins read)"]
    a, b = {h.tid: h for h in old.heroes}, {h.tid: h for h in new.heroes}
    counts, changed = Counter(), 0
    for tid in sorted(a.keys() & b.keys()):
        names = _differing(a[tid], b[tid])
        changed += bool(names)
        counts.update(names)
    lines.append(f"heroes: {len(a)} -> {len(b)}; added {len(b.keys() - a.keys())}, "
                 f"removed {len(a.keys() - b.keys())}, changed {changed}")
    if changed:
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        lines.append("  changed fields: " + _capped([f"{n} {c}" for n, c in ranked], MAX_FIELDS))
    total = sum(1 for f in new.DESCRIPTOR.fields if f.name not in NOT_HERO_PARTS)
    parts = _differing(old, new, NOT_HERO_PARTS)
    lines.append(f"parts changed: {len(parts)} of {total}" + (": " + _capped(parts, MAX_PARTS) if parts else ""))
    lines.append(hired_line(new, new_ms // 1000, days))
    was, now = {s.id: s for s in old.schedules}, {s.id: s for s in new.schedules}
    opened, closed = sorted(now.keys() - was.keys()), sorted(was.keys() - now.keys())
    lines.append(f"schedules: opened {len(opened)}, closed {len(closed)}")
    for sid in opened[:MAX_EACH]:
        close = now[sid].closeTs
        lines.append(f"  opened: {_kind(types, sid)}, closes {_utc(close) if close else 'no end'}")
    lines += [f"  closed: {_kind(types, sid)}" for sid in closed[:MAX_EACH]]
    more = max(0, len(opened) - MAX_EACH) + max(0, len(closed) - MAX_EACH)
    if more:
        lines.append(f"  +{more} more")
    return lines


def judge(entry, now):
    """`ended`, `not yet open` or `open` for a schedule entry at `now` (seconds): `closeTs` 0 is no end, and an entry
    that closes exactly at `now` has ended."""
    if entry.closeTs and entry.closeTs <= now:
        return ENDED
    return LATER if entry.openTs > now else OPEN


def schedule_lines(name, login, now, types, within=7, every=False):
    """The lines of `schedules` (module docstring) for `login` (svrMs, Dn_User), judged at `now` (seconds)."""
    ms, user = login
    state = {s.id: judge(s, now) for s in user.schedules}
    entries = {s.id: s for s in user.schedules}
    n = Counter(state.values())
    no_end = sum(1 for i, s in entries.items() if state[i] == OPEN and not s.closeTs)
    age = f"{max(0, now - ms // 1000) // 3600} h old" if ms else "age not known"
    lines = [f"{name}: login of {_utc(ms // 1000)} ({age}): {len(entries)} schedules; open {n[OPEN]} (no end "
             f"{no_end}), not yet open {n[LATER]}, ended since the login {n[ENDED]}"]

    def by_close(i):  # no end last
        return (not entries[i].closeTs, entries[i].closeTs, i)

    later = sorted((i for i in entries if state[i] == LATER), key=by_close)
    if every:
        rest = sorted((i for i in entries if state[i] != LATER), key=by_close)
    else:
        edge = now + within * DAY
        rest = sorted((i for i in entries if state[i] == OPEN and entries[i].closeTs
                       and entries[i].closeTs <= edge), key=by_close)
    rows = []
    for i in later + rest:
        s = entries[i]
        close = _utc(s.closeTs) if s.closeTs else "no end"
        tail = {LATER: f"not yet open, opens {_utc(s.openTs)}", OPEN: f"opened {_date(s.openTs)}",
                ENDED: f"opened {_date(s.openTs)} (ended)"}[state[i]]
        rows.append(f"  {close:<20}  {_kind(types, i)}, {tail}")
    if every or len(rows) <= MAX_ROWS:
        return lines + rows
    return lines + rows[:MAX_ROWS] + [f"  +{len(rows) - MAX_ROWS} more (--all lists every row)"]


# --- bosses -----------------------------------------------------------------------------------------------------------

def _named(look, app, doc, key, none=None):
    """`look(app, doc, key)` of `gamelab/web/modes_pages.py`; `none` with no cache, or one that cannot be read."""
    if app is None:
        return none
    try:
        return look(app, doc, key)
    except sqlite3.Error:
        return none


def realm_rows(panel, cfg, first, days):
    """[(date, BossID or None, note)] of `days` days from `first` for a `dreamBoss` `openPanel` reply: the group, its
    levels and the level played as `tools.modes.dream_realm` resolves them. The note is `ASSUMED: cycle` when
    `pick_group` says so, or the reason (a `ValueError` text) when the BossID is None."""
    calendar = [(c.startTs, c.bossGroup) for c in panel.bossCalendars]
    rows = []
    for k in range(days):
        day = first + timedelta(days=k)
        try:
            group, how = modes.pick_group(calendar, day)
            bosses, _std = modes.read_dream_config(cfg, group, panel.dreamBoss.seasonType)
            if bosses is None:
                raise ValueError(f"BossGroup {group} is not in the game's DreamBoss config")
            entry = next((g for g in panel.dreamBoss.groups if g.bossGroup == group), None)
            level, _server, _why = modes.pick_level(entry.level if entry else None,
                                                    entry.recvdDamageRewardIDs if entry else (),
                                                    [r for _, r in bosses], len(bosses))
            rows.append((day, bosses[level - 1][0], how if how.startswith("ASSUMED") else ""))
        except ValueError as e:
            rows.append((day, None, str(e)))
    return rows


def hunt_line(user, cfg, when, app, doc):
    """(the Dream Hunt line, 1 when the week resolved else 0, names the cache lacks) for the login `user` at `when`
    (seconds): `tools.modes.hunt_battle` as `tools.modes.dream_hunt` calls it, the names `modes_pages.hunt_bosses`."""
    try:
        rows, weeks = modes.read_hunt_config(cfg)
        _sid, span, week, group, _std = modes.hunt_battle(rows, weeks, modes.hunt_entries(user), when)
    except ValueError as e:
        return f"Dream Hunt: {e}", 0, 0
    head = f"Dream Hunt week {week} of {max(weeks[span])}: "
    names = _named(modes_pages.hunt_bosses, app, doc, group, [])
    if not names:
        return head + f"group {group}", 1, 1
    return (head + "; ".join(f"field {k} {n or 'unnamed'}" for k, n in enumerate(names, 1)), 1,
            sum(1 for n in names if not n))


def boss_lines(name, reply, user, cfg, first, days, when, db=None):
    """(the lines of `bosses` (module docstring), how many day rows and Dream Hunt weeks resolved). `reply` is
    `tools.modes.newest_reply`'s result or None, `user` the newest login, `db` the open site cache or None."""
    app = None if db is None else types.SimpleNamespace(db=db)
    doc = modes_pages.names_doc(app) if app else {}
    found = unnamed = 0
    if reply is None:
        lines = [f"{name}: no Dream Realm panel reply in the folders read"]
    else:
        lines = [f"{name}: Dream Realm, calendar of the panel reply of {_utc(reply[1] // 1000)}"]
        for day, boss, note in realm_rows(reply[0], cfg, first, days):
            if boss is None:
                lines.append(f"  {day}: {note}")
                continue
            label = _named(modes_pages.boss_label, app, doc, boss)
            found, unnamed = found + 1, unnamed + (label is None)
            lines.append(f"  {day}: {label or f'boss id {boss}'}" + (f"; {note}" if note else ""))
    line, week, lacking = hunt_line(user, cfg, when, app, doc)
    lines.append(line)
    if unnamed + lacking:
        lines.append(f"unnamed: {unnamed + lacking}")
    return lines, found + week


# --- the commands -----------------------------------------------------------------------------------------------------

def _count(n):
    return f"{n} login{'' if n == 1 else 's'} read"


def cmd_diff(args, got, now, out=print):
    need = args.back + 1
    if len(got.logins) < need:
        out(f"{got.name or 'no account'}: {_count(len(got.logins))}, --back {args.back} needs {need}")
        return EXIT_NONE
    types, days = _config(got)
    for line in diff_lines(got.name, got.logins, args.back, types, days):
        out(line)
    return 0


def cmd_schedules(args, got, now, out=print):
    if not got.logins:
        out(f"{got.name or 'no account'}: {_count(0)}")
        return EXIT_NONE
    types, _days = _config(got)
    for line in schedule_lines(got.name, got.logins[-1], now, types, args.within, args.all):
        out(line)
    return 0


def cmd_bosses(args, got, now, out=print):
    if not got.logins:
        out(f"{got.name or 'no account'}: {_count(0)}")
        return EXIT_NONE
    user = got.logins[-1][1]
    first = args.date or datetime.fromtimestamp(now, timezone.utc).date()
    when = modes.day_ts(args.date) if args.date else now
    folders = [str(d) for d in got.folders]
    db = sqlite3.connect(f"{args.cache.as_uri()}?mode=ro", uri=True) if args.cache.is_file() else None
    try:
        # the game's Lua prints to fd 1 and `newest_reply` prints a line about the folders it leaves out: neither is
        # a line of this command
        with modes.quiet(), contextlib.redirect_stdout(io.StringIO()):
            reply = modes.newest_reply(folders + [str(s) for s in modes.default_state(folders)], "dreamBoss",
                                       "openPanel", got.pool, got.key,
                                       usable=lambda r: len(r.bossCalendars) > 0, uid=user.uid)
            lines, found = boss_lines(got.name, reply, user, got.cfg, first, args.days, when, db)
    finally:
        if db is not None:
            db.close()
    for line in lines:
        out(line)
    return 0 if found else EXIT_NONE


def _work_arg(text):
    """`text` as a path. A leading `WORK/` is the main work folder (`tools.capture_coverage.main_work`), whatever
    `GAMELAB_WORK_DIR` says: with the variable on the hot-update pack, `tools.accounts._folder_arg` names the pack.
    shortcut: one copy each in this module, tools/played.py and tools/show.py;
    `_folder_arg` keeps its meaning for the tools that use it."""
    p = Path(text)
    return capture_coverage.main_work().joinpath(*p.parts[1:]) if p.parts and p.parts[0] == "WORK" else p


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m tools.info", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name, run, text):  # every command reads the same folders and names its account the same way
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(run=run)
        accounts.add_argument(p)
        p.add_argument("folders", metavar="FOLDER", nargs="*", type=_work_arg,
                       help="capture folders with *_dn.bin streams (default: every folder of "
                            "WORK/captures/streams)")
        return p

    p = command("diff", cmd_diff, "what changed between the newest login and an earlier one")
    p.add_argument("--back", type=int, default=1, metavar="N",
                   help="compare with the login N places before the newest (default 1)")
    p = command("schedules", cmd_schedules, "the schedules of the newest login: not yet open, and closing soon")
    p.add_argument("--within", type=int, default=7, metavar="DAYS",
                   help="list the open schedules that close within this many days (default 7)")
    p.add_argument("--all", action="store_true", help="list every schedule of the login")
    p = command("bosses", cmd_bosses, "the Dream Realm boss of each coming day and the Dream Hunt bosses of the week")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="the first day (default: the day of the run, UTC)")
    p.add_argument("--days", type=int, default=7, metavar="N", help="how many days to name, 1 to 14 (default 7)")
    p.add_argument("--db", metavar="DIR", type=_work_arg,
                   help="the folder of site.db (default: web/ in the main work folder)")
    return ap


def main(argv=None, now=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if getattr(args, "back", 1) < 1:
        ap.error("--back must be 1 or more")
    if getattr(args, "within", 0) < 0:
        ap.error("--within must be 0 or more")
    if not 1 <= getattr(args, "days", 1) <= 14:
        ap.error("--days must be 1 to 14")
    if getattr(args, "date", None) is not None:
        try:
            args.date = modes.parse_date(args.date)
        except ValueError as e:
            ap.error(str(e))
    if args.command == "bosses":  # the cache's place is settled before the pack is switched, as the folders are
        try:
            args.cache = store.site_dir(args.db) / "site.db"
        except InsideRepoError:
            ap.error("--db must be outside the repository (docs/data-policy.md)")
    for d in args.folders:
        if not d.is_dir():
            ap.error(f"{d} is not a directory")
    try:
        got = load(args)
    except Stop as e:
        print(f"info: {e}", file=sys.stderr)
        return e.code
    return args.run(args, got, int(time.time()) if now is None else now)


if __name__ == "__main__":
    sys.exit(main())
