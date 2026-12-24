"""The game's calendar as its own tables state it, tested on every login on disk (SIM-20, the almanac).

    .venv/bin/python -m tools.almanac check --acct NAME [--pack DIR] [FOLDER ...]
    .venv/bin/python -m tools.almanac list --acct NAME [--days 45] [--at TIME] [--pack DIR] [FOLDER ...]
    .venv/bin/python -m tools.almanac forecast --acct NAME [--days 45] [--at TIME] [--pack DIR] [FOLDER ...]
    .venv/bin/python -m tools.almanac score --acct NAME [--pack DIR] [FOLDER ...]
    .venv/bin/python -m tools.almanac diff OLD NEW

Why: which event opens when is stated in the client's tables, ahead of time. A calendar read from them is only worth
reading when the rules that turn a row into a time are the server's. `check` tests that on every schedule entry of
the account's logins; `list` prints what is ahead; `forecast` writes it down
and `score` tests it on the logins that came later; `diff` says what a newer pack adds (the routine for one is in
docs/emulator.md, "A new script pack"). All read the work folder only and send nothing.

How: the logins, the account and the hosted runtime come from `tools.info.load`; the tables are read through the
client's own config reader (`read_tables`); the rules and the comparison are `tools/almanac_rows.py`. A pack's tables
are read only in a runtime started on that pack, because its array fields resolve against its own shared array table:
`--pack DIR` names the pack's work folder (the one that holds `igame/`), default `GAMELAB_WORK_DIR`, else the
hot-update pack.

`check` prints:
1. `NAME: L logins read`
2. `rows read: R, disabled D`: the rows of `ScheduleOpen`
3. `close time by the rule: X of N (endless E)`: N distinct (schedule id, open time) entries of the logins; `; no
   Schedule row K` when K > 0, and `; newer than the pack K` for those a login of a newer pack explains
4. `open time stated by the pack: S of N (...)`: in the brackets what is not stated, by reason (`no anchor: by user`,
   `anchor not read`, `anchor empty`, `no row`, `contradiction`), and on the next line the stated ones by rule
5. `dated rows in the login window that fired: F of M (pending P, expired unmet U, unexplained X)`: M = F + X
6. `contradictions: C`, and at most 5 of them, one line each

`list` prints at most 40 lines: the time asked for (`--at`, default now) and the newest login at or before it, how many
events that login shows open, then one line per event by time, with the date in UTC and the days from that time:
- an event that opens, and one that closes, inside the days asked for; one that has opened by that login is not listed
  as an opening again. `condition not evaluated` marks an event that also asks something of the account.
  Events of one kind at one time share a line. Of an event that comes back every few days only the next opening is
  printed, with its period; the later ones are counted (`not printed`) and are in the detail file. An event that opened
  between the login and the time asked for prints as `open now by the calendar`;
- an event whose start has passed and that never opened for the account, while it still can: `may still open until
  <time>`, whatever `--days` is;
- a hero's release and its place in the wish list; the end of the login's season and of its phases but the last,
  which runs on to the season's end;
- an item in the bag of that login that ends at a time of its own. One that ends with an event is not listed: its
  event's closing is.
An event has the game's own English name, or our word for its type when it has none, and after ` - ` what it is about:
the hero of a rate-up, the map of a guild raid, the raid, how many of its battle groups are in the pack,
or `parameter N` when that is all that is known. `parameters resolved R of N` counts the schedules whose
parameter has its row, of those that carry one. What opened and closed
again between the login and that time is not seen.
Without a login at or before the time only openings and heroes are listed, and of the openings only those by date.
Then come the heroes in the pack that are not released, a pointer to the boss and counter lists (`tools.info bosses`,
`tools.today list`), the detail file `WORK/almanac/list-NAME.json` (every event with its condition as the table writes
it and a `note`: the level row, or that the type carries no parameter), and `ahead: N rows; parameters resolved R of
N; pack <hash> read <UTC>`: the time is that of the pack's manifest file.

`forecast` appends every event of `list` but those open already to `WORK/almanac/ledger.jsonl`, one JSON line each, with
the account, the pack's hash and the time it was written (`--at`, default now; `clock` is when the command ran). One
that the ledger has from the same pack for the account is not written again, but a back-test (below) does not stop a
forecast that is written ahead of time. One whose time is before the writing time is refused.

`score` judges the account's forecasts (of one pack with `--pack`) by the logins after each was written:
- an opening by date or anchor is `true` only when a login shows an entry of the schedule with that open time. It is
  `false` when a login before its time lists the row, when a login inside its span shows an entry with another open
  time, or when its condition is known to hold and a login inside its span, before its expiry, lists neither the row nor
  an entry. A login that lists only the row shows that it opened, not when: `not observable`, `opened, time not shown`.
  It is `pending` while a login can still show it;
- an occurrence of an event that comes back is `true` when a login inside its span lists that entry, `false` when it
  does not and the condition is known to hold;
- a closing is `true` when the logins give the entry that close time, `false` when they give another, or when a login
  inside its span shows an entry of the schedule with another open time than the forecast one;
- `may still open until` is `true` when a later login lists the row, and never `false`;
- everything else is `not observable`: no login in the span (also when one after the expiry does not list the row, which
  is ASSUMED to be so for an account that did not log in while it was open), a condition that is not evaluated, or the
  time of a hero, a season or an item, which no login field shows (an item that is gone may have been used).
Several rows can open one schedule. An entry that another row of the pack in use explains, or another occurrence of an
event that comes back, makes no forecast false. A ledger line that lacks what `score` reads is counted and left out.
Its last line is `forecasts due D: true T, false F, not observable U; pending P`, D = T + F + U; before it come the
true ones by kind, the reasons, how many forecasts a newer pack moved, and one line per false forecast. The two lines
before the last one split it: `written ahead of time` counts the forecasts written when their time was ahead, and
`back-tests` those that `forecast --at` wrote as of a time already past (`clock` later than `written`). An event that
the ledger has as both is judged once, as the one written ahead of time, and a line says how many records that left out.

`diff` reads two decoded packs, named by their work folders (a leading `WORK/` is the main one), needs no account, and
prints what NEW adds or moves, whichever is older: the enabled dated rows added, with the types of their schedules; the
rows added that are not dated, and the disabled ones, which are no events; the rows whose time or length changed; the
heroes that gained a release time; the seasons; the tables that are new (the files of `igame/Config`, its folders and
`_Index` files left out); and `look-ahead: D days`, from the time NEW was read to its last dated row. Each pack is read
in a process of its own.

Exit codes: 0; 1 a contradiction or an unexplained dated row, a false forecast, or a table `list` describes events
with did not load (named; the list is printed), while `diff` exits 0 whatever it finds; 2 usage, two accounts in the
folders and no `--acct`, an unknown account; 3 nothing to check (no capture folder, no decoded pack, no request key, no
login of the account, a table that did not load, or a pack of `diff` that cannot be read, which is named).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import langdb, names, packs, paths  # noqa: E402
from tools import accounts, almanac_rows, capture_coverage, info, lineup, modes, today  # noqa: E402

EXIT_CONTRADICTION, EXIT_NO_DATA = 1, 3
ROOT = Path(__file__).resolve().parent.parent
CHILD = [sys.executable, "-c", "from tools import almanac; almanac.print_tables()"]


class Login:
    """A login's `Dn_User` with the time its server opened beside it, which `conn.Dn_Login` holds outside the user."""

    def __init__(self, user, opened):
        self._user, self.svrOpenTs = user, opened

    def __getattr__(self, name):
        return getattr(self._user, name)


def with_server(got):
    """[(seconds, login)] of `got.logins`: a `Login` where a `conn.Dn_Login` reply with that time and uid is in the
    folders `tools.info.load` read, else the `Dn_User` as it is."""
    opened = {}
    for d in (*got.folders, *lineup.account_folders(got.folders, "auto")):
        for stream in sorted(Path(d).glob("*_dn.bin")):
            for m in lineup._messages(stream, got.pool, got.key, "cs.Dn"):
                if m.DESCRIPTOR.full_name == "cs.Dn" and m.WhichOneof("reply") == "conn":
                    opened.update({(m.svrMs, x.user.uid): x.svrOpenTs for x in lineup._find(m, "conn.Dn_Login")})
    return [(ms // 1000, Login(user, opened[ms, user.uid]) if (ms, getattr(user, "uid", None)) in opened else user)
            for ms, user in got.logins]


def read_tables(cfg, spec=almanac_rows.TABLES, lacking=None):
    """{table: {id: {field: value}}} of the tables and fields `spec` names, read through the client's tables on the
    loaded runtime `cfg` (as `tools.info.schedule_types`); an array field is a tuple, and a table of
    `almanac_rows.NESTED` has (id, sub id, ...) for id. A table that gives no row did not load: its name is appended to
    the list `lacking` when there is one, else `info.Stop` names it."""
    f = cfg.eval("""function(name, depth)
      pcall(function() ed.ConfigMgr:LoadConfigFile(name) end)
      local ids, rows = {}, {}
      local function walk(t, path)
        for id, r in pairs(t) do
          local key = {table.unpack(path)}
          key[#key + 1] = id
          if #key < depth then walk(r, key) else ids[#ids + 1], rows[#rows + 1] = key, r end
        end
      end
      walk(ed.getDataTable(name) or {}, {})
      return ids, rows
    end""")

    def plain(v):
        return tuple(v[i] for i in range(1, len(v) + 1)) if hasattr(v, "values") else v

    out = {}
    for name, fields in spec.items():
        with modes.quiet():
            depth = almanac_rows.NESTED.get(name, 1)
            ids, rows = f(name, depth)
            keys = [plain(ids[i]) for i in range(1, len(ids) + 1)]
            out[name] = {(k if depth > 1 else k[0]): {x: plain(rows[i][x]) for x in fields}
                         for i, k in enumerate(keys, 1)}
        if not out[name] and lacking is not None:
            lacking.append(name)
        elif not out[name]:
            raise info.Stop(EXIT_NO_DATA, f"the table {name} of the pack did not load")
    return out


def _types(got):
    with modes.quiet():
        return info.schedule_types(got.cfg, got.pool)


def cmd_check(args, got, now, out=print):
    tables = read_tables(got.cfg)
    lines, good = almanac_rows.check_lines(got.name, tables, with_server(got), _types(got))
    for line in lines:
        out(line)
    return 0 if good else EXIT_CONTRADICTION


def hero_names():
    """{hero id: name} of `WORK/hero_names.json` (`tools.hero_names`), {} without the file."""
    try:
        text = (capture_coverage.main_work() / "hero_names.json").read_text(encoding="utf-8")
    except OSError:
        return {}
    return {int(k): v for k, v in json.loads(text).items()}


def _english():
    """The game's own English for a text of its tables, "" when it has none (`gamelab.names.Text.en`)."""
    try:
        text = names.Text(names.load_table())
    except langdb.LangDbError as e:
        raise info.Stop(EXIT_NO_DATA, f"the language table is damaged: {e}") from None
    return text.en


def describe(cfg, tables, types, events):
    """(`almanac_rows.Labels` for the events, how many of their schedules have their parameter's row, how many carry a
    parameter, the tables that did not load)."""
    en, heroes, lacking = _english(), hero_names(), []
    ids = [i for i in almanac_rows.schedules_of(events) if i in tables["Schedule"]]
    rows = read_tables(cfg, almanac_rows.param_spec({types.get(i, "?") for i in ids}), lacking)
    maps = {i: en(r["Name"]) for i, r in rows.get("GRaidMap", {}).items()}
    params = {i: tables["Schedule"][i]["ParamID"] for i in ids}
    groups = {g for i in ids for g in almanac_rows.battle_groups(types.get(i, "?"), params[i], rows)}
    look = cfg.eval("function(g) return ed.lookupBattleConfig('BattleGroup', 'FieldIDs', g) ~= nil end")
    with modes.quiet():
        known = {g for g in groups if look(g)}
    got = {i: almanac_rows.about(types.get(i, "?"), i, params[i], rows, heroes, maps, known) for i in ids}
    titles = {i: almanac_rows.title(types.get(i, "?"), en(tables["Schedule"][i]["Name"])) for i in ids}
    states = [state for state, *_ in got.values() if state is not None]
    items = {e.id: en(tables["Item"][e.id]["Name"]) for e in events if e.kind == almanac_rows.EXPIRES}
    labels = almanac_rows.Labels(heroes, titles, {i: x[1] for i, x in got.items()}, {i: x[2] for i, x in got.items()},
                                 items)
    return labels, sum(states), len(states), lacking


def read_time(folder):
    """When the pack in the work folder `folder` was decoded: the time of its manifest file, None without one."""
    manifest = folder / "igame" / "manifest.json"
    return int(manifest.stat().st_mtime) if manifest.is_file() else None


def pack_text(folder=None):
    """`pack <hash> read <UTC>` of the pack in `folder`, default the one in use."""
    folder = folder or paths.work_dir()
    read = read_time(folder)
    return (f"pack {packs.manifest_hash(folder) or 'with no manifest'} read "
            f"{'at a time not known' if read is None else almanac_rows.utc(read)}")


def _ahead(args, got, now):
    """(tables, types, the events ahead, the login they start from) of `now`."""
    login = next(((at, user) for at, user in reversed(with_server(got)) if 0 < at <= now), None)
    tables = read_tables(got.cfg, almanac_rows.AHEAD_TABLES)
    types = _types(got)
    return tables, types, almanac_rows.ahead(tables, types, now, args.days, login), login


def _out_path(name):
    """`WORK/almanac/<name>` in the main work folder, its folder made."""
    path = paths.ensure_outside_repo(capture_coverage.main_work() / "almanac" / name)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def cmd_list(args, got, now, out=print):
    now = now if args.at is None else args.at
    tables, types, events, login = _ahead(args, got, now)
    labels, resolved, carried, lacking = describe(got.cfg, tables, types, events)
    pack = f"parameters resolved {resolved} of {carried}; {pack_text()}"
    path = _out_path(f"list-{today._file_name(got.name)}")
    doc = {"at": now, "days": args.days, "login": login and login[0], "pack": pack,
           "events": [{**e._asdict(), "utc": almanac_rows.utc(e.time), "text": almanac_rows.event_text(e, labels),
                       "note": "" if e.kind not in almanac_rows.SCHEDULED else ", ".join(filter(None, dict.fromkeys(
                           labels.notes.get(i) for i in almanac_rows.schedules_of([e]))))}
                      for e in events]}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    acct = f" --acct {args.acct}" if args.acct else ""
    notes = [f"bosses by day: python -m tools.info bosses{acct}; counters: python -m tools.today list{acct}",
             f"detail: {today._shown(path)}"]
    for line in almanac_rows.list_lines(got.name, events, now, args.days, login, labels,
                                        len(almanac_rows.unreleased(tables)), (notes, pack)):
        out(line)
    if lacking:
        print(f"almanac: did not load, so what it describes is not resolved: {', '.join(sorted(lacking))}",
              file=sys.stderr)
        return EXIT_CONTRADICTION
    return 0


def _ledger(path):
    """(records, lines that could not be read) of the ledger file; none without one."""
    return almanac_rows.parse_ledger(path.read_text(encoding="utf-8", errors="replace") if path.is_file() else "")


def cmd_forecast(args, got, now, out=print):
    written = now if args.at is None else args.at
    _tables, _names, events, _login = _ahead(args, got, written)
    path, folder = _out_path("ledger.jsonl"), paths.work_dir()
    read = read_time(folder)
    if read is None:
        raise info.Stop(EXIT_NO_DATA, "the pack has no manifest, so its forecasts could not be told from another's")
    have, bad = _ledger(path)
    new, known, refused = almanac_rows.new_records(
        events, have, written, acct=got.name, pack=packs.manifest_hash(folder), read=read, clock=now)
    if new:
        cut = path.is_file() and path.stat().st_size and not path.read_bytes().endswith(b"\n")
        with open(path, "a", encoding="utf-8", newline="\n") as f:  # a line cut off mid-write stays a line of its own
            f.write(("\n" if cut else "") + "".join(json.dumps(r, sort_keys=True) + "\n" for r in new))
    if bad:
        out(f"ledger lines that could not be read: {bad}")
    out(f"{got.name}: {len(new)} forecasts written as of {almanac_rows.utc(written)} for {args.days} days, {known} in "
        f"the ledger already, {refused} refused; {pack_text()}")
    return 0


def cmd_score(args, got, now, out=print):
    records, bad = _ledger(_out_path("ledger.jsonl"))
    mine = [r for r in records if r["acct"] == got.name]
    if args.pack is not None:
        mine = [r for r in mine if r["pack"] == packs.manifest_hash(paths.work_dir())]
    logins = [(ms // 1000, user) for ms, user in got.logins if ms]
    opens = read_tables(got.cfg, {"ScheduleOpen": almanac_rows.TABLES["ScheduleOpen"]})["ScheduleOpen"]
    lines, good = almanac_rows.score_lines(got.name, mine, bad, logins, now, opens)
    for line in lines:
        out(line)
    return 0 if good else EXIT_CONTRADICTION


def print_tables():
    """The child of `read_pack`: the tables and schedule types of the pack in `GAMELAB_WORK_DIR` as one JSON line."""
    from gamelab.sim import host
    if not host.available():
        sys.exit(EXIT_NO_DATA)
    with modes.quiet():
        cfg = host.new_runtime()
        host.load(cfg)
        types = info.schedule_types(cfg, host.pool())
    tables = read_tables(cfg, almanac_rows.AHEAD_TABLES)
    print(json.dumps([{name: list(rows.items()) for name, rows in tables.items()}, list(types.items())]))


def read_pack(folder):
    """(tables, schedule types) of the decoded pack in the work folder `folder`, read in a process of its own: an array
    field resolves against the shared array table of the pack that the process has loaded."""
    if not (folder / "igame").is_dir():
        raise info.Stop(EXIT_NO_DATA, f"no decoded pack in {folder}")
    p = subprocess.run(CHILD, cwd=ROOT, env={**os.environ, "GAMELAB_WORK_DIR": str(folder.resolve())}, text=True,
                       capture_output=True)
    if p.returncode == EXIT_NO_DATA:
        raise info.Stop(EXIT_NO_DATA, f"no decoded pack in {folder}")
    if p.returncode:
        raise info.Stop(EXIT_NO_DATA, f"the pack in {folder} could not be read: "
                                      f"{(p.stderr.strip().splitlines() or ['no message'])[-1]}")
    tables, types = json.loads(p.stdout)
    return {name: {tuple(k) if isinstance(k, list) else k: row for k, row in rows}
            for name, rows in tables.items()}, dict(types)


def table_files(folder):
    """The names of the pack's tables, without the `_Index` files."""
    return {p.stem for p in (folder / "igame" / "Config").glob("*.luae") if not p.stem.endswith("_Index")}


def cmd_diff(args, out=print):
    (old, _), (new, types) = read_pack(args.old), read_pack(args.new)
    out(f"OLD: {pack_text(args.old)}")
    out(f"NEW: {pack_text(args.new)}")
    for line in almanac_rows.diff_lines(old, new, types, table_files(args.old), table_files(args.new),
                                        read_time(args.new)):
        out(line)
    return 0


def _days_arg(text):
    if not text.isascii() or not text.isdigit() or int(text) > 400:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of days from 0 to 400")
    return int(text)


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m tools.almanac", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name, run, text):
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(run=run)
        accounts.add_argument(p)
        p.add_argument("--pack", metavar="DIR", type=Path,
                       help="the work folder of the decoded pack to read (default: the hot-update pack)")
        p.add_argument("folders", metavar="FOLDER", nargs="*", type=info._work_arg,
                       help="capture folders with *_dn.bin streams (default: every folder of WORK/captures/streams)")
        return p

    command("check", cmd_check, "test the calendar's rules on every schedule entry of the account's logins")
    for name, run, text in (("list", cmd_list, "what opens, closes and ends in the coming days"),
                            ("forecast", cmd_forecast, "write what is ahead to the ledger, once per pack")):
        p = command(name, run, text)
        p.add_argument("--days", type=_days_arg, default=45, metavar="N", help="how many days, 0 to 400 (default 45)")
        p.add_argument("--at", metavar="TIME", type=today._time_arg, action=accounts._Once,
                       help=f"{name} as of this time, YYYY-MM-DD or YYYY-MM-DDTHH:MM in UTC (default: now)")
    command("score", cmd_score, "test the ledger's forecasts on the logins that came after them")
    p = sub.add_parser("diff", help="what a newer pack adds to the calendar or moves")
    for name in ("old", "new"):
        p.add_argument(name, metavar=name.upper(), type=info._work_arg, help="the work folder of a decoded pack")
    return ap


def main(argv=None, now=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    for d in getattr(args, "folders", ()):
        if not d.is_dir():
            ap.error(f"{d} is not a directory")
    try:
        if args.command == "diff":
            return cmd_diff(args)
        if args.pack is not None:
            if not (args.pack / "igame").is_dir():
                raise info.Stop(EXIT_NO_DATA, f"no decoded pack in {args.pack}")
            os.environ["GAMELAB_WORK_DIR"] = str(args.pack.resolve())  # before any runtime exists
        got = info.load(args)
        if not got.logins:
            raise info.Stop(EXIT_NO_DATA, f"{got.name or 'no account'}: no login read")
        return args.run(args, got, int(time.time()) if now is None else now)
    except info.Stop as e:
        print(f"almanac: {e}", file=sys.stderr)
        return EXIT_NO_DATA if e.code == info.EXIT_NONE else e.code


if __name__ == "__main__":
    sys.exit(main())
