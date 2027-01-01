"""The account snapshot: open every screen whose request was reviewed as read-only, and keep the replies (OPT-72).

    .venv/bin/python -m tools.snapshot check
    .venv/bin/python -m tools.snapshot index [--todo] [--captured] [--limit N]
    .venv/bin/python -m tools.snapshot plan --acct NAME [--only MODULE.ACTION ...] [--twice] [--with-messages]
                                            [--with-few] [--with-marks] [--with-unseen] [--retry-refused]
                                            [--pace S] [--max-requests N]
    .venv/bin/python -m tools.snapshot run --acct NAME (--to 127.0.0.1:PORT | --live) [the same] [--max-refusals N]
    .venv/bin/python -m tools.snapshot diff FOLDER FOLDER
    .venv/bin/python -m tools.snapshot diff --replies FOLDER
    .venv/bin/python -m tools.snapshot prove [--pack FOLDER]

Why: a snapshot sends only requests that were reviewed from the client's code (`gamelab.client.screens`), and every game
update moves that code and adds requests. `check`, `index`, `plan` and `diff` are offline: they read the schemas and run the
client's Lua on a transport that reaches nothing (`gamelab.client.probe`).

- `check` holds each row of `screens.ROWS` against the schemas, the request its sender makes and the digest of its code.
  It prints one line per problem, then the count line, and exits 1 when a row is stale or invalid. Requests that are not
  reviewed are counted, never an error. Run it after every game update.
- `index` writes, for each candidate, what a review starts from to `WORK/snapshot/index-<schema set>.json`: the request
  and reply types, the reward-like types inside the reply, the functions that hold the action's name, those that send
  exactly this request when called with no argument, the catalog's status, and the kind of its row. It prints counts.
  `--todo` (not reviewed) and `--captured` (the catalog's request row is DECODED) narrow what is printed, one line each;
  `--limit N` prints the first N. The file always holds every candidate.
- `plan` prints how many rows a run would send and how long that takes. `run` does it (`session.SnapshotSession`): two
  logins, then each read-only row whose gate is open in the login, once, or twice with `--twice` (the whole list, then
  the whole list again). `--only` takes read-only rows by name; a row with text players wrote needs `--with-messages`.
  `run` needs `--live` (the official server, on the maintainer's say-so) or `--to 127.0.0.1:PORT`.
- `diff A B` compares the `Dn_Login.user` of two session folders, `diff --replies A` the first and the second reply to
  each row of a `--twice` run (whole `cs.Dn`, without `svrMs` and the two sequence numbers): did opening the screens
  change anything? It prints counts and request names. The field paths go to `WORK/snapshot/diff-A-B.json` or
  `replies-A.json`: names only, never a value. A path has no index and no map key; `items` differs when the number of
  entries does, `items.amount` when that field does in any entry, by position. `#7` is a field the pack's schemas do
  not know. A FOLDER may start with `WORK/`.
  `diff A B` also names the server's marks (`login_marks`: the red-dot flags and the reminders of the login) that are gone
  or new, by type and count, never an id, and the popup flags of `portal.openPanel` when both sessions hold that reply
  (`popup_marks`; no login has them, and otherwise it says "not compared"). Its last line is the verdict: `changed` when a
  field path or a mark differs, else `unchanged`. It says that something differs, not that a row did it: time does too.

**What is sent by default**: the read-only rows that the server's own replies speak for, the same choice as `tools.scrape`
makes, by one definition (`gamelab.client.readings.replies`). Three groups are left out and each has its option: `--with-few`
(one or two stored replies), `--with-marks` (the module has a mark the server may delete), `--with-unseen` (no reply seen yet).
For all three the server may pay out or clear something with the reply: that is not known. What an option adds is named before
the login. `--only` of a row whose group is left out is exit 1.

**One pack.** The pack is the one the client runs, `WORK-hotupdate/igame` (`tools.mode_smoke.use_hotupdate_pack`), for
the Lua and the schemas alike. `plan` and `run` print its number (the `build` of its manifest, else the
folder's name) and refuse (exit 1) a folder without a number, one whose name and manifest differ, a mixed build, any file
that is changed, missing or not in its manifest (every class of file; only names that start with a dot are ignored: the
engine builds no such path), and a process that has read another pack's schemas. They then check the rows against that
pack: a stale row is not sent, and is counted. `prove` replays every captured connection and fetch session through a
pack's Lua and schemas (`tools.fetch_records.check`: requests byte-equal, login pairs rebuilt) and exits 1 on a mismatch;
run it before a new pack is used (one process, no socket). It counts captures and fetch sessions apart:
a connection that broke off after its first login gives a pair that is not complete, and is no mismatch. `--pack` is a
work folder that holds `igame/`, or a name of `gamelab.packs`; the default is the pack in use. MEASURED: the login and
every request of 71 captured connections, 11,893 of 11,893, are byte-equal from the shipped Lua and from hot-update 1463096's.
A folder in which an entry was replaced by its decoded form is refused: that file is not the manifest's. Game.json (gate
hosts, which requests are signed) is in no script pack and comes from WORK/igame.

**Gates** (READ IN CODE hu_game_common1.lua, `ed.UnlockController:CheckModuleUnlocked`): a module is open when the
login's `unlockedModules` has it, or when its `Module` row is absent or unlocked by the client itself. A
`ScheduleType_*` gate is open when the login has an open schedule of that type (`tools.info.judge`).

**Refusals.** A row is skipped only for an error code on a list: those that say one feature is closed
(`session.FEATURE_CODES`) and those that say that what the row asks for is not there (`session.SKIP_CODES`, each with its
reason). Any other code stops the run at once (exit 15), is named, and writes no row down: rate limits, server, login and
account faults, and every code nobody has read. A pack in which a code of the list has changed makes no login (exit 1), nor does one
that lacks a code of the other lists of `session`, which only `tools.scrape` uses: they are read together. A
skipped row is written to `WORK/snapshot/NAME/refused.json`. Later runs leave a row of a closed feature out until
`--retry-refused`, and ask one with another code again once the refusal is 24 hours old (a row that then answers is taken
off the list). Live runs and `--to` runs keep separate lists, so a local server hides nothing from a live run. Two limits
stop a run (exit 3): more than `--max-refusals N` in a row (0 to 50, default 10; a row that answers starts the count again),
and more than `--max-refused N` in all (0 to 100, default 20: a quarter of the 77 read-only rows. Rows of closed features are
not sent in the first place, so a refusal is the exception, and more than that says that something else is wrong. The rows
refused in the stopped runs that a run goes on from count too, so starting again gives no new allowance).

**A change of the account** by a reply, by a push that comes while a request is open, or by one that removes a mark at any
time after the first request stops the run (exit 16) and names the row sent last (for a push only the likely cause; one that
came while a request was open may be late, so the row before it is written down too). The reply is in the stream file by
then. The row is written down as `changed` in `WORK/snapshot/NAME/scrape.db` before the run ends, also when something else
ends it, and no later run of `snapshot` or `tools.scrape` sends it, on any account, `--only` and `--retry-refused` included:
it must be read again, then `tools.scrape lift` takes the block away. A block that cannot be written down is named, kept as a
file, and no run starts before it is in the index. The stop comes after the change: it prevents the next one, not the first.

**After a stop** the next run goes on where the last one ended: the rows it had read, and those a run it went on from had
read, are not asked again (`fetched earlier`), for 6 hours from the first of these runs and on the same pack. The row that
stopped the run is asked again. A run that ends by itself closes the chain, and the next one reads everything. `--only` and
`--twice` runs ask what they name, and neither go on from a run nor are gone on from. When nothing is left to ask, there is
no login, and the last line says what was read and what was not.

**The last line** of `run` says what was read and what was not. `finished` stands there only when nothing is left but rows
that are never sent (`changes`) and features that are not open; with a row left out for any other reason (unclear, not
reviewed, refused, refused earlier, player text, not asked for, stale) it reads `not finished`, with a count per reason.

The stream files of a live run go to `WORK/snapshot/streams/fetch-<UTC>/`, those of a `--to` run to
`WORK/snapshot/local/fetch-<UTC>/`. An empty folder is removed. They hold other players' data (rows marked `others`), and
with `--with-messages` what players wrote, so nothing below `WORK/snapshot` goes to the PC (`scripts/pc_remote.py`,
NEVER_FOLDERS), and no tool reads a session there by itself for an account's state: a reader that needs one is given the
folder (`--account-from`, `--state`). `tools.accounts seeds`, `tools.clean_streams check` and `scripts/check_personal.py`
do look there, for the values that must not leave this machine.
`WORK/snapshot/NAME/<session>.json` says what became of each candidate. Counts and request names are printed. Some lines, error
lines above all, also hold a path, a session's folder name or the account's name: do not paste output in public before
reading it. The output is in the
main work folder unless GAMELAB_WORK_DIR was set by the caller.

Exit codes: 0, 1 (stale or invalid row in `check`; something missing, a mixed pack, an output refused, a folder without
a login or without a row opened twice), 2 bad arguments (also a budget under the plan's count, and folders of two
accounts), and the stop rules' of `tools.fetch_records` (3 refusal ... 10 error,
13 another account, 14 refused by the live guard, 15 an error code that is on no list of codes to skip, 16 a change of the
account).
"""
import argparse
import hashlib
import json
import math
import re
import sqlite3
import sys
import time
from collections import Counter
from typing import NamedTuple

from gamelab.client import screens
from gamelab.client.readings import replies
from gamelab.paths import REPO_ROOT, InsideRepoError, ensure_outside_repo, work_dir

CATALOG = REPO_ROOT / "docs" / "protocol" / "messages.md"
REWARD = re.compile(r"Reward|^Cost|^Assets?$|Asset$")


def reward_types(pool, name):
    """Sorted full names of the reward-like message types inside message `name`, at any depth (itself included)."""
    try:
        todo = [pool.FindMessageTypeByName(name)]
    except KeyError:   # a scalar, or no reply
        return []
    seen = {}
    while todo:
        m = todo.pop()
        if m.full_name not in seen:
            seen[m.full_name] = bool(REWARD.search(m.name))
            todo += [f.message_type for f in m.fields if f.message_type]
    return sorted(n for n, hit in seen.items() if hit)


def catalog_status(text):
    """{ID: status} of the catalog's client-to-server rows."""
    from tools import catalog_doc
    return {r.id: r.status for r in catalog_doc.rows(text) if r.direction == "C→S"}


def build_index(pool, uni, rows, probe, status):
    """[entry] per candidate, in ID order."""
    from gamelab.client.probe import ProbeError
    cand = candidates_in_order(uni)
    holders = probe.holders(sorted({r.action for r in cand}))
    senders = {}   # (module, action) -> names
    for name in sorted({n for names in holders.values() for n in names}):
        try:
            sent = probe.emit(name)
        except ProbeError:   # needs arguments or a view
            continue
        if len(sent) == 1 and sent[0].how != "Notify" and len(sent[0].body) == 1:
            senders.setdefault((sent[0].module, next(iter(sent[0].body))), []).append(name)
    kinds = {r.key: r.kind for r in rows}
    return [{**r._asdict(), "reward_types": reward_types(pool, r.reply), "functions": holders[r.action],
             "senders": senders.get((r.module, r.action), []), "catalog": status.get(r.id, ""),
             "review": kinds.get((r.module, r.action), "")} for r in cand]


def candidates_in_order(uni):
    return sorted(screens.candidates(uni).values(), key=lambda r: tuple(map(int, r.id.split("/"))))


def write_index(entries, folder, schema_set):
    folder = ensure_outside_repo(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"index-{schema_set}.json"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"schema_set": schema_set, "candidates": entries}, f, indent=1)
        f.write("\n")
    return path


def print_index(entries, path, args, out=print):
    empty = [e for e in entries if e["request"] == screens.EMPTY]
    out(f"candidates {len(entries)} ({len(empty)} with an empty request); "
        f"with a sender {sum(bool(e['senders']) for e in entries)}; "
        f"reply with a reward type {sum(bool(e['reward_types']) for e in entries)}; captured "
        f"{sum(e['catalog'] == 'DECODED' for e in entries)}; not reviewed {sum(not e['review'] for e in entries)}")
    if args.todo or args.captured or args.limit is not None:
        shown = [e for e in entries
                 if not (args.todo and e["review"]) and not (args.captured and e["catalog"] != "DECODED")]
        for e in shown[:args.limit]:
            out(f"{e['id']} {e['module']}.{e['action']} ({e['request']}): {', '.join(e['senders']) or 'no sender found'}")
        out(f"shown {len(shown[:args.limit])} of {len(shown)}")
    out(f"written: {path.name}")


def check(rows, uni, gate_names, probe, out=print):
    problems = screens.validate(rows, uni, gate_names) + screens.drift(rows, probe)
    for p in problems:
        out(f"{p.kind}: {'.'.join(p.key)}: {p.why}")
    out(screens.summary(rows, uni, problems))
    return 1 if problems else 0


# ---- the pack of a run

class PackError(Exception):
    """The run cannot use this pack: the message says why."""


class Pack(NamedTuple):
    number: str
    pool: object     # the descriptor pool of its igame.pbe
    probe: object    # a `Probe` on its Lua


def pack_number(folder):
    """`N`, or `N-<sha8>` for a second pack of a patch: from the `build` of the manifest, else from the folder's name. The pack
    in use is a link to `igame-hotupdate-N` on one machine and a plain folder `igame` on another. Raises `PackError`."""
    from tools import upgrades
    n, sha8 = upgrades.pack_of(folder)
    m = re.fullmatch(f"(?:igame-hotupdate-)?{upgrades.PACK}", folder.name)
    named = "-".join(filter(None, m.groups())) if m else None
    built = None if n is None else f"{n}-{sha8}" if sha8 else str(n)
    if built and "+" in upgrades.build_of(folder):
        raise PackError(f"the pack in {folder.name}/ is mixed from two packs, by its manifest")
    if built and named and built != named:
        raise PackError(f"the pack in {folder.name}/ is {built} by its manifest: the folder's name says another number")
    if not (built or named):
        raise PackError(f"the pack in {folder.name}/ has no number: a snapshot runs on the hot-update pack in use")
    return built or named


def open_pack(number=None):
    """The pack the hosted runtime loads, with its files compared with its manifest. `number`: what to call it (default:
    `pack_number`). Raises `PackError`."""
    from gamelab.client.hosted import pool_from
    from gamelab.client.probe import Probe
    from gamelab.sim import host
    from tools import packdiff
    if not host.available():
        raise PackError("no decoded pack in the work folder (tools.decode_pkg)")
    folder = host.igame_dir()
    number = number or pack_number(folder)
    try:
        got = packdiff.verify(work_dir(), packdiff.entries_of(work_dir()), left_out=lambda name: False)
    except packdiff.NoPack as e:
        raise PackError(str(e)) from None
    if got["differ"] or got["missing"] or got["unlisted"]:
        raise PackError(f"pack {number} is mixed: {got['differ']} files differ from its manifest, {got['missing']} missing, "
                        f"{got['unlisted']} not in it")
    if [f.SerializeToString() for f in host._files()] != [f.SerializeToString() for f in host._files.__wrapped__()]:
        raise PackError(f"this process has read the schemas of another pack than {number}")
    pool = pool_from(folder / "Pb" / "igame.pbe")
    return Pack(number, pool, Probe(pool))


def gate_reader(pack, clock=time.time):
    """`gates(login)`: the names of the open gates of a `conn.Dn_Login` (module docstring, Gates)."""
    from tools import info
    lua = pack.probe.lua
    unlock = {int(v[1]): int(v[2]) for v in lua.execute("""
        local rows = {}
        for id, r in pairs(ed.getDataTable('Module')) do rows[#rows + 1] = {id, r.UnlockType or 0} end
        return rows""").values()}
    client = int(lua.eval("enum.ModuleUnlockType.Client"))
    modules = {v.name: v.number for v in pack.pool.FindEnumTypeByName("enumx.Module").values if v.number}
    schedules = info.schedule_types(lua, pack.pool)
    return lambda login: open_gates(login, modules, unlock, client, schedules, clock())


def open_gates(login, modules, unlock, client, schedules, now):
    """`modules` {gate name: number}, `unlock` {number: UnlockType}, `client` the type the client decides itself,
    `schedules` {schedule id: type name without its prefix}."""
    from tools import info
    have = set(login.user.unlockedModules)
    return (frozenset(name for name, n in modules.items() if n in have or unlock.get(n, client) == client)
            | {info.TYPE_PREFIX + schedules[s.id] for s in login.user.schedules
               if s.id in schedules and info.judge(s, now) == info.OPEN})


# ---- what a run sends

REASONS = ("not open", "changes", "unclear", "not reviewed", "refused")   # always printed
EARLIER = "fetched earlier"   # by the stopped run this one goes on from
EXPECTED = frozenset({"changes", "not open"})   # what a finished run may leave out
GO_ON_AGE = 6 * 3600      # seconds
REFUSED_AGE = 24 * 3600   # seconds after which a row refused with a code of its own is asked again
CHANGED = "changed the account"   # in this run or an earlier one of any account: never sent again
OTHER = (EARLIER, CHANGED, *replies.OPTIONS, "refused earlier", "stale", "player text", "not asked for",
         "not reached")   # printed when not 0


def select(rows, uni, problems, *, only=(), with_messages=False, refused=(), earlier=(), changed=(), left_groups=None):
    """(rows to send, {key: reason} of every other candidate). `left_groups`: {key: its group} of the rows left out by group."""
    left_groups = left_groups or {}
    bad = {p.key for p in problems}
    send, left = [], {k: "not reviewed" for k in screens.candidates(uni)}
    for r in rows:
        why = (r.kind if r.kind != "read-only" else "not asked for" if only and r.key not in only
               else "player text" if r.text and not with_messages else "stale" if r.key in bad
               else CHANGED if r.key in changed
               else EARLIER if r.key in earlier else left_groups[r.key] if r.key in left_groups
               else "refused earlier" if r.key in refused else None)
        if why:
            left[r.key] = why
        else:
            left.pop(r.key, None)
            send.append(r)
    return send, left


def results(send, left, out):
    """{key: what became of it} for every candidate after a run (`out`: the session's Outcome)."""
    done = dict(left)
    for r in send:
        done[r.key] = (CHANGED if r.key in out.changed else "fetched" if out.opened.get(r.key)
                       else "refused" if r.key in out.refused
                       else "not open" if r.key in out.closed else "not reached")
    return done


def fetched_line(done):
    n = Counter(done.values())
    asked = n["fetched"] + n["refused"] + n["not reached"]
    return (f"fetched {n['fetched']} of {asked} read-only requests of open features; "
            + ", ".join(f"{r} {n[r]}" for r in REASONS) + "".join(f", {r} {n[r]}" for r in OTHER if n[r]))


def stopped_line(outcome, done):
    if outcome.stop:
        return "stopped: " + (f"{outcome.stop} ({outcome.detail})" if outcome.detail else outcome.stop)
    n = Counter(done.values())
    read = n.pop("fetched", 0) + n.pop(EARLIER, 0)
    word = "finished" if set(n) <= EXPECTED else "not finished"
    rest = ", ".join(f"{why} {n[why]}" for why in sorted(n))
    return f"stopped: no; {word}: read {read}" + (f"; left out: {rest}" if rest else ", nothing left out")


class Before(NamedTuple):
    """What the stopped runs that the next one goes on from had done (module docstring, After a stop)."""
    read: frozenset = frozenset()      # keys that need not be asked again
    refused: frozenset = frozenset()   # keys that count for --max-refused
    since: int | None = None           # when the first of them began


def before_a_stop(folder, live, pack, now):
    """`Before` of the newest run of this account; an empty one when that run did not stop, or is of another kind."""
    newest = None
    for path in folder.glob("fetch-*.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        if r["live"] == bool(live) and r.get("since") is not None and (newest is None or r["at"] >= newest["at"]):
            newest = r
    if newest is None or newest["stop"] is None or newest["pack"] != pack or not 0 <= now - newest["since"] < GO_ON_AGE:
        return Before()
    return Before(frozenset(tuple(k.split(".")) for k, v in newest["rows"].items() if v["result"] in ("fetched", EARLIER)),
                  frozenset(tuple(k.split(".")) for k in newest.get("refused", ())), newest["since"])


def left_out(refused, now):
    """The entries of the refused list that a run at `now` does not ask (module docstring, Refusals)."""
    from gamelab.client.session import FEATURE_CODES
    return {k: e for k, e in refused.items() if e["code"] in FEATURE_CODES or now - e.get("at", 0) < REFUSED_AGE}


def read_refused(path, live):
    """{(module, action): entry} of the refused rows of live runs, or of `--to` runs."""
    if not path.is_file():
        return {}
    return {tuple(k.split(".")): v for k, v in json.loads(path.read_text(encoding="utf-8")).get(_side(live), {}).items()}


def _side(live):
    return "live" if live else "local"


def write_refused(path, live, entries):
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    data[_side(live)] = {".".join(k): v for k, v in sorted(entries.items())}
    _write_json(path, data)


def _write_json(path, data):
    path = ensure_outside_repo(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1)
        f.write("\n")


def validate_fetch(ap, args):
    """Argument errors of `plan` and `run` exit 2 before any file or socket is touched."""
    from tools import fetch_records
    rows = {".".join(r.key): r for r in screens.ROWS}
    for name in args.only:
        if name not in rows:
            ap.error(f"--only {name}: no such reviewed request")
        if rows[name].kind != "read-only":
            ap.error(f"--only {name}: it is {rows[name].kind}, not read-only")
    args.only = {rows[n].key for n in args.only}
    if not math.isfinite(args.pace) or args.pace < fetch_records.PACE_FLOOR:
        ap.error(f"--pace must be at least {fetch_records.PACE_FLOOR:g} seconds")
    if not 1 <= args.max_requests <= fetch_records.MAX_REQUESTS:
        ap.error(f"--max-requests must be from 1 to {fetch_records.MAX_REQUESTS}")
    if args.cmd == "plan":
        return
    if not 0 <= args.max_refusals <= 50:
        ap.error("--max-refusals is 0 to 50")
    if not 0 <= args.max_refused <= 100:
        ap.error("--max-refused is 0 to 100")
    if bool(args.live) == bool(args.to):
        ap.error("give exactly one of --to 127.0.0.1:PORT and --live")
    if args.to:
        host_, _, port = args.to.rpartition(":")
        if host_ not in fetch_records.LOOPBACK:
            ap.error("--to takes only 127.0.0.1:PORT; use --live for the official server")
        if not port.isdigit() or not 0 < int(port) < 65536:
            ap.error("--to needs a port: 127.0.0.1:PORT")


def prepare(args, pack, refused, groups, earlier=(), changed=()):
    """(rows to send, {key: reason} of the rest, requests at most) after the offline check of the rows."""
    uni = screens.universe(pack.pool)
    problems = screens.validate(screens.ROWS, uni, screens.gates(pack.pool)) + screens.drift(screens.ROWS, pack.probe)
    send, left = select(screens.ROWS, uni, problems, only=args.only, with_messages=args.with_messages,
                        refused=() if args.retry_refused else left_out(refused, time.time()), earlier=earlier, changed=changed,
                        left_groups={k: g for k, g in groups.items() if g in replies.off(args)})
    return send, left, 2 + len(send) * (2 if args.twice else 1)


def print_plan(args, pack, send, left, need, groups, out=print):
    n = Counter(left.values())
    out(f"pack {pack.number}")
    out(f"rows: {len(send)} read-only; requests: at most {need}; at {args.pace:g} s: {need * args.pace:.0f} s "
        f"({need * args.pace / 60:.1f} min)")
    for line in replies.added([r.key for r in send], groups):
        out(line)
    rest = [f"{r} {n[r]}" for r in OTHER if n[r]]
    if rest:
        out("left out: " + ", ".join(rest))


def run(args, pack, gates_of, rk, sk, cfg, roots, state, folder, *, uid, skip, groups, changed=(), out=print):
    """The `run` command after its arguments and inputs are read; returns the exit code. `state` is where the session
    folder goes, `folder` the account's folder under WORK/snapshot, `skip` the codes of `session.skip_codes`, `changed`
    `ledger.changed`'s, `groups` `replies.groups`'."""
    from gamelab.client import ledger, scrape, session as sess
    from tools import fetch_records
    path = folder / "refused.json"
    refused = read_refused(path, args.live)
    whole = not args.only and not args.twice   # only such runs go on from one another
    now = int(time.time())
    before = before_a_stop(folder, args.live, pack.number, now) if whole else Before()
    send, left, need = prepare(args, pack, refused, groups, before.read, changed)
    print_plan(args, pack, send, left, need, groups, out)
    if need > args.max_requests:
        print(f"--max-requests {args.max_requests} is under the plan's {need}", file=sys.stderr)
        return 2
    if not send:
        out("nothing to send: no login")
        out(stopped_line(sess.Outcome(), left))
        return 0
    try:
        tpl = fetch_records.template(roots, rk, pack.pool, uid=uid)
    except fetch_records.Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    gate = fetch_records.first_gate(cfg, rk, sk, pack.pool) if args.live else args.to
    cfg = {**cfg, "host": {**cfg["host"], "gate": [gate], "aoi": []}}
    streams = fetch_records.session_folder(state)
    transport = fetch_records.make_transport(streams, args.live, sess.snapshot_wire_ids(send), rk)

    def on_change(row, code):
        job = scrape.Job(row.module, row.action, ledger.body_sha(row.body), row.body, "", "snapshot")
        with ledger.Index(folder / "scrape.db", args.live) as index:
            index.record(streams.name, job, int(time.time()), "changed", code=code)
    session = sess.SnapshotSession(transport, rk, sk, cfg, tpl, send, gates_of=gates_of, twice=args.twice,
                                   max_refusals=args.max_refusals, max_refused=args.max_refused,
                                   refused_before=before.refused, skip=skip, on_change=on_change,
                                   on_unwritten=lambda row: ledger.keep(folder, args.live, row.module, row.action),
                                   pool=pack.pool, pace=args.pace, max_requests=args.max_requests,
                                   expect_uid=uid if args.live else None)
    outcome = session.run()
    if outcome.unwritten:   # said first: what comes below needs the same disk
        print(f"stopped: {outcome.stop} ({outcome.detail})", file=sys.stderr)
        return outcome.code
    if outcome.stop == "server":
        code = pack.pool.FindEnumTypeByName("errorx.Code").values_by_number.get(session.refusal_code)
        outcome.detail += f" {code.name}" if code else ", a code the schemas do not hold"
    if not any(streams.iterdir()):
        streams.rmdir()
    done = results(send, left, outcome)
    kept = {k: v for k, v in refused.items() if k not in outcome.opened}
    kept.update({k: {"code": code, "session": streams.name, "pack": pack.number, "at": int(time.time())}
                for k, code in outcome.refused.items()})
    if kept != refused:
        write_refused(path, args.live, kept)
    _write_json(folder / f"{streams.name}.json", {
        "session": streams.name, "pack": pack.number, "live": bool(args.live), "stop": outcome.stop, "detail": outcome.detail,
        "at": int(time.time()), "since": (before.since or now) if whole else None,
        "refused": sorted(".".join(k) for k in (before.refused | set(outcome.refused)) - set(outcome.opened)),
        "requests": outcome.requests, "gates_read": outcome.gates_read,
        "rows": {".".join(k): {"result": v, "opened": outcome.opened.get(k, 0)} for k, v in sorted(done.items())}})
    out(f"requests sent: {outcome.requests} of {args.max_requests}")
    out(fetched_line(done))
    out(stopped_line(outcome, done))
    return outcome.code


def fetch_command(ap, args):
    """`plan` and `run`: the arguments, then what lies in the caller's work folder, then the pack in use."""
    from gamelab.client import ledger, session as sess
    from tools import accounts, fetch_records, mode_smoke
    validate_fetch(ap, args)
    name, uid = accounts.resolve(ap, args.acct)
    try:
        folder = work_dir("snapshot") / name
        state = work_dir("snapshot") / ("streams" if args.cmd == "run" and args.live else "local")
        # before the pack is chosen: the keys, the captures and Game.json are in the main work folder only
        got = fetch_records.inputs(need_keys=True) if args.cmd == "run" else None
        mode_smoke.use_hotupdate_pack()
        pack = open_pack()
        skip = sess.skip_codes(pack.probe.lua, pack.pool) if args.cmd == "run" else None
        groups = replies.groups([r.key for r in screens.ROWS], pack.probe.lua, pack.pool,
                                {m for m, _ in screens.universe(pack.pool)})
        held = sorted({groups[k] for k in args.only} & replies.off(args))
        if held:
            raise ValueError("--only names a request that is left out: " + ", ".join(held))
        if args.cmd == "run":
            ledger.settle(ensure_outside_repo(folder), args.live, int(time.time()))
        changed = ledger.changed(sorted(folder.parent.glob("*/scrape.db")), args.cmd == "plan" or args.live)
    except (InsideRepoError, PackError, ValueError, OSError, sqlite3.Error) as e:
        print(f"cannot {args.cmd}: {e}", file=sys.stderr)
        return 1
    except fetch_records.Missing as e:
        print(f"cannot {args.cmd}, missing: {e}", file=sys.stderr)
        return 1
    if args.cmd == "plan":
        whole = not args.only and not args.twice
        earlier = before_a_stop(folder, True, pack.number, time.time()).read if whole else ()
        send, left, need = prepare(args, pack, read_refused(folder / "refused.json", True), groups, earlier, changed)
        print_plan(args, pack, send, left, need, groups)
        if need > args.max_requests:
            print(f"--max-requests {args.max_requests} is under the plan's {need}", file=sys.stderr)
            return 2
        return 0
    return accounts.guarded(args.live, name,
                            lambda: run(args, pack, gate_reader(pack), *got, state, folder, uid=uid, skip=skip, groups=groups,
                                        changed=changed))


# ---- prove

def prove_command(ap, args):
    import os
    from tools import fetch_records, mode_smoke, packtrace
    label = None
    if args.pack is not None:
        pack = packtrace.pack_folder(args.pack)
        if not packtrace.decoded(pack):
            ap.error(f"--pack {args.pack}: no decoded pack there (igame/ with its manifest)")
        label = pack.name
    try:
        rk, sk, cfg, roots = fetch_records.inputs(need_keys=True)
        sessions = fetch_records.session_roots()   # both from the main work folder, before the pack is chosen
        if args.pack is None:
            mode_smoke.use_hotupdate_pack()
        else:
            os.environ["GAMELAB_WORK_DIR"] = str(pack)
        pack = open_pack(label)
        print(f"pack {pack.number}")
        c = fetch_records.check(roots, rk, sk, cfg, session_roots=sessions, pool=pack.pool)
    except (fetch_records.Missing, PackError) as e:
        print(f"cannot prove: {e}", file=sys.stderr)
        return 1
    s = c.session
    bad = len(c.diffs) + len(s.diffs)
    print(f"login pairs: captures {c.pairs_ok} of {c.pairs}, fetch sessions {s.pairs_ok} of {s.pairs}")
    print(f"requests not sent: captures {c.not_sent}, fetch sessions {s.not_sent}; "
          f"down streams that ended early: captures {c.ended_early}, fetch sessions {s.ended_early}")
    print(f"proved: {c.identical + s.identical} of {c.requests + s.requests} requests byte-equal, mismatches {bad}")
    return 1 if bad else 0


# ---- diff

ENVELOPE = ("cliSeq", "svrSeq", "svrMs")


def field_values(msg, path="", at=(), out=None):
    """{field path: [(position, value)]} of every field set in `msg`, at any depth (module docstring, `diff`)."""
    from google.protobuf.unknown_fields import UnknownFieldSet
    out = {} if out is None else out

    def put(name, value, where=at):
        out.setdefault(name, []).append((where, value))
    for f, v in msg.ListFields():
        name = f"{path}.{f.name}" if path else f.name
        if f.message_type and f.message_type.GetOptions().map_entry:
            put(name, sorted(v))
            for k in sorted(v):
                if f.message_type.fields_by_name["value"].message_type:
                    field_values(v[k], name, (*at, k), out)
                else:
                    put(f"{name}.value", v[k], (*at, k))
        elif f.label == f.LABEL_REPEATED and f.message_type:
            put(name, len(v))
            for i, x in enumerate(v):
                field_values(x, name, (*at, i), out)
        elif f.label == f.LABEL_REPEATED:
            put(name, list(v))
        elif f.message_type:
            put(name, "set")
            field_values(v, name, at, out)
        else:
            put(name, v)
    for u in UnknownFieldSet(msg):
        put(f"{path}.#{u.field_number}" if path else f"#{u.field_number}", _unknown(u.data))
    return out


def _unknown(data):
    """An unknown field's data as a comparable value (a group is a set of unknown fields)."""
    return data if isinstance(data, (int, bytes)) else [(u.field_number, _unknown(u.data)) for u in data]


def differing(a, b, skip=()):
    """(sorted paths whose values differ, number of paths in either) of two messages."""
    a, b = field_values(a), field_values(b)
    paths = [p for p in {**a, **b} if p not in skip]
    return sorted(p for p in paths if a.get(p) != b.get(p)), len(paths)


def read_session(folder, pool, key):
    """(the first `Dn_Login` or None, {request ID: [its replies as cs.Dn, in the order asked]}) of a session folder.
    An error reply is no reply here."""
    from google.protobuf import message_factory
    from gamelab.server import codec
    from tools import fetch_records
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Dn"))
    login, replies = None, {}
    for up in sorted(folder.glob("*_up.bin")):
        answers = {}
        for body in fetch_records.frames(up.with_name(up.name.replace("_up.bin", "_dn.bin"))):
            if body[0] & 0x0E == 0x04:   # a reply: no push, no control frame
                dn = cls.FromString(codec.open_body(body, key)[2])
                answers.setdefault(dn.cliSeq, dn)
        for body in fetch_records.frames(up):
            req = codec.decode_request(body, key)
            dn = answers.get(req["cliSeq"])
            if dn is None or dn.HasField("error"):
                continue
            if req["id"] == fetch_records.LOGIN and login is None:
                login = dn.conn.login
            if not req["id"].startswith("11/"):
                replies.setdefault(req["id"], []).append(dn)
    return login, replies


def diff_logins(a, b, out=print):
    paths, n = differing(a.user, b.user)
    out(f"user field paths that differ: {len(paths)} of {n}")
    return {"differ": paths, "paths": n}


PORTAL = "1099/1"   # portal.openPanel


def login_marks(user):
    """{(name, id)} of the marks the server keeps for the account: `flags` (msg.Flag, what ed.RedDotModel holds and
    flag.rmFlag takes off) by the name of its type, and the reminders. The ids tell two marks apart and are never shown."""
    out = set()
    for f in user.flags:
        kind = f.key.DESCRIPTOR.fields_by_name["type"].enum_type.values_by_number.get(f.key.type)
        out.add((kind.name if kind else f"FlagType #{f.key.type}", f.key.id))
    return out | {("clientRemind", r.id) for r in user.clientRemind.reminds}


def popup_marks(replies):
    """The popup flags set in a session's first `portal.openPanel` reply with the guild war of the day (READ IN CODE,
    GuildVSModel.RefreshPortalData), or None when it has no such reply."""
    for dn in replies.get(PORTAL, ()):
        if dn.portal.openPanel.HasField("guildVS"):
            return {(f"guildVS.{f.name}", 0) for f, v in dn.portal.openPanel.guildVS.ListFields()
                    if f.name.startswith("popup") and v}
    return None


def diff_marks(a, b, popups=(None, None), out=print):
    """Counts by name of the marks of `a` that `b` has not, and the other way round."""
    read = None not in popups
    if read:
        a, b = a | popups[0], b | popups[1]
    gone, new = (dict(sorted(Counter(name for name, _ in d).items())) for d in (a - b, b - a))
    for word, found in (("gone", gone), ("new", new)):
        out(f"marks {word}: {sum(found.values())}" + "".join(f", {k} {n}" for k, n in found.items()))
    out(f"marks compared: {len(a)} and {len(b)}; popup flags: {'compared' if read else 'not compared'}")
    return {"gone": gone, "new": new, "marks": [len(a), len(b)], "popups": read}


def diff_replies(replies, names, out=print):
    """`names`: {request ID: "module.action"}."""
    twice = {names.get(i, i): r for i, r in replies.items() if len(r) > 1}
    found = {}
    for name, r in twice.items():
        paths, n = differing(r[0], r[1], ENVELOPE)
        if paths:
            found[name] = {"differ": paths, "paths": n}
            out(f"{name}: field paths that differ: {len(paths)} of {n}")
    out(f"rows whose second reply differs: {len(found)} of {len(twice)}")
    return {"rows": len(twice), "differ": found}


def diff_command(ap, args):
    from pathlib import Path
    from tools import mode_smoke
    if len(args.folders) != (1 if args.replies else 2):
        ap.error("diff takes two session folders, or one with --replies")
    folders = [work_dir().joinpath(*Path(f).parts[1:]) if Path(f).parts[:1] == ("WORK",) else Path(f) for f in args.folders]
    for f, given in zip(folders, args.folders):
        if not f.is_dir():
            ap.error(f"no such folder: {given}")
    try:
        target = work_dir("snapshot")
    except InsideRepoError as e:
        print(e, file=sys.stderr)
        return 1
    from gamelab.client.hosted import pool_from
    from gamelab.server import codec
    from gamelab.sim import host
    key = codec.request_key()
    mode_smoke.use_hotupdate_pack()
    if key is None or not host.available():
        print("no request key or no decoded pack in the work folder", file=sys.stderr)
        return 1
    pool = pool_from(host.igame_dir() / "Pb" / "igame.pbe")
    read = [read_session(f, pool, key) for f in folders]
    if args.replies:
        if not any(len(r) > 1 for r in read[0][1].values()):
            print("no row was opened twice in this session (run --twice)", file=sys.stderr)
            return 1
        found = diff_replies(read[0][1], {r.id: f"{r.module}.{r.action}" for r in screens.universe(pool).values()})
        name = f"replies-{folders[0].name}.json"
    else:
        for (login, _), given in zip(read, args.folders):
            if login is None:
                print(f"no login reply in {given}", file=sys.stderr)
                return 1
        a, b = read[0][0], read[1][0]
        if a.user.uid != b.user.uid:
            print("the two folders are logins of different accounts", file=sys.stderr)
            return 2
        found = diff_logins(a, b)
        marks = diff_marks(login_marks(a.user), login_marks(b.user), [popup_marks(r) for _, r in read])
        verdict = "changed" if found["differ"] or marks["gone"] or marks["new"] else "unchanged"
        found |= {"marks": marks, "verdict": verdict}
        print(f"verdict: {verdict}")
        name = f"diff-{folders[0].name}-{folders[1].name}.json"
    _write_json(target / name, found)
    print(f"written: {name}")
    return 0


def main(argv=None):
    from tools import accounts, fetch_records
    ap = argparse.ArgumentParser(prog="tools.snapshot", description="A read-only snapshot of an account's screens")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="are the reviewed rows still what the client's code and schemas say")
    ip = sub.add_parser("index", help="write what a review of each candidate starts from")
    ip.add_argument("--todo", action="store_true", help="print the candidates without a row")
    ip.add_argument("--captured", action="store_true", help="print those the catalog has decoded from a client")
    ip.add_argument("--limit", type=int, default=None, metavar="N", help="print at most N")
    for name, text in (("plan", "how many rows a run would send (no network)"), ("run", "open the read-only screens")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--only", action="append", default=[], metavar="MODULE.ACTION", help="only this row (repeatable)")
        p.add_argument("--twice", action="store_true", help="send the list twice, to compare the replies")
        p.add_argument("--with-messages", action="store_true", help="also rows whose reply holds text players wrote")
        replies.add_options(p)
        p.add_argument("--retry-refused", action="store_true", help="also every row an earlier run was refused")
        p.add_argument("--pace", type=float, default=fetch_records.PACE_FLOOR, help="seconds between requests (at least 2)")
        p.add_argument("--max-requests", type=int, default=fetch_records.MAX_REQUESTS, help="request budget, logins included")
        if name == "run":
            p.add_argument("--max-refusals", type=int, default=10, metavar="N",
                           help="refused rows in a row to skip; one more stops")
            p.add_argument("--max-refused", type=int, default=20, metavar="N", help="the same in all")
            p.add_argument("--to", help="a server on this machine, 127.0.0.1:PORT")
            p.add_argument("--live", action="store_true", help="the official server (the maintainer's decision)")
        accounts.add_argument(p)
    dp = sub.add_parser("diff", help="what differs between two logins, or between the two replies of a --twice run")
    dp.add_argument("folders", nargs="+", metavar="FOLDER", help="session folders (WORK/snapshot/streams/fetch-...)")
    dp.add_argument("--replies", action="store_true", help="compare the two replies to each row of one folder")
    vp = sub.add_parser("prove", help="replay the captured requests through a pack's Lua and compare them (no socket)")
    vp.add_argument("--pack", metavar="FOLDER", default=None, help="a work folder with igame/ (default: the pack in use)")
    args = ap.parse_args(argv)
    if args.cmd == "prove":
        return prove_command(ap, args)
    if args.cmd == "diff":
        return diff_command(ap, args)
    if args.cmd in ("plan", "run"):
        return fetch_command(ap, args)
    if args.cmd == "index" and args.limit is not None and args.limit < 1:
        ap.error("--limit must be 1 or more")
    try:
        folder = work_dir("snapshot")   # before the pack is chosen: the output stays in the caller's work folder
    except InsideRepoError as e:
        print(e, file=sys.stderr)
        return 1
    from tools import mode_smoke
    mode_smoke.use_hotupdate_pack()
    from gamelab.client.hosted import pool_from
    from gamelab.client.probe import Probe
    from gamelab.sim import host
    if not host.available():
        print("no decoded pack in the work folder (tools.decode_pkg)", file=sys.stderr)
        return 1
    pbe = host.igame_dir() / "Pb" / "igame.pbe"
    pool = pool_from(pbe)
    uni, probe = screens.universe(pool), Probe(pool)
    if args.cmd == "check":
        return check(screens.ROWS, uni, screens.gates(pool), probe)
    schema_set = f"{host.igame_dir().name}-{hashlib.sha256(pbe.read_bytes()).hexdigest()[:12]}"
    entries = build_index(pool, uni, screens.ROWS, probe, catalog_status(CATALOG.read_text(encoding="utf-8")))
    print_index(entries, write_index(entries, folder, schema_set), args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
