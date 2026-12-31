"""Which game account a tool works on: the capture-reading wrapper of the registry in `gamelab/accounts.py` (ENV-2).

Why: `lineup.read_account` picks the newest login of whichever account logged in last, so a capture of a second
account silently flips every tool (ENV-2). A tool names its account with
`--acct NAME` instead, and the wrapper here reads the captures, asks `gamelab.accounts.pick` and refuses when two
accounts are in the folders read and none was chosen. Same split as `gamelab/names.py` and `tools/names.py`.

    .venv/bin/python -m tools.accounts list
    .venv/bin/python -m tools.accounts add NAME --from DIR       # writes WORK/keys/NAME.uid (mode 0600)
    .venv/bin/python -m tools.accounts set NAME [--serial HOST:PORT|emulator-N] [--unlabelled]
    .venv/bin/python -m tools.accounts check                     # every capture and session folder holds one account
    .venv/bin/python -m tools.accounts audit                     # tool calls that read an account through the resolver
    .venv/bin/python -m tools.accounts adopt NAME [--dry-run]    # move the one-slot result folders under NAME
    .venv/bin/python -m tools.accounts seeds [--also FILE] [--values FILE] [--shrink]    # the accounts' own strings and numbers

- `read_account` calls `lineup.read_account`, which makes the three calls (`account_folders`, `scan_captures`,
  `choose`) with the refusal between scan and choose (ENV-2 step 10 moved the logic there: the files' digests are in
  the result keys). One scan only, because a scan reads every frame of every folder.
- `folder_uids` attributes a folder from its frames, per connection segment, with three kinds of evidence: the uid
  of the login reply when the first request is `sdkLogin` (`Dn_Login.user`, READ IN CODE work-folder schema
  `cs/conn/conn.proto`) or of the request when it is a reconnect (`Up_Reconnect.uid`); the uid of the connection a
  segment continues from a sibling folder (`continued_uid`); and the uid of its own battles (`battle_uids`). Never
  from a file name. `add` takes the first kind only (`gate_only`), the one that registers an account.
- `seeds` (ENV-7) writes three files for `scripts/check_personal.py`: the accounts' strings to WORK/keys/account-seeds.txt
  (`--seed --seed-from`), and their numbers to a values file, one login per line (its `--values`). What a public line
  repeats is then found by the value, not by the words around it. It prints counts only. The third file,
  WORK/keys/reply-values.txt, holds every long number of every reply, pushes included, except at the paths of
  `SAME_FOR_ALL`: a list of the fields that matter would miss one, so the list names what does not matter. A decimal
  counts with its whole part, a text with the numbers the check would read in it. `--also` keeps its values in
  WORK/keys/account-given.txt, and every later run writes them again; to drop one, edit that file. The three files carry
  the file system's time when the reading began, so a capture that came in meanwhile is newer than they are. The wall
  clock will not do: on Linux a new folder's time can lag it, and a capture made after the stamp was then older than the
  files (MEASURED on Linux; macOS does not show it). A run that read too little
  must not replace good files: without the request key, with no reply or no login at all, or when one of the two files of numbers
  would keep less than 9 of 10 of its count, it writes nothing. `--shrink` lifts the last rule, for captures that were
  deleted on purpose. It prints how many frames it could not read and how many stream folders of the work folder it did
  not look into, by the folder they are in: a new kind of session shows there. The seeds also hold every public server
  address in the name of a stream file, plain and with its parts padded to three digits: such a name goes into a test
  easily, and the generic address pattern of the check does not see an address with a port behind a
  further dot. An IPv6 end is held as the last 32 bits that such a name has. A stream name without a public address is
  held as its two ends with their ports. A stream name with an end that cannot be read, or a folder that cannot be read,
  stops the command.
- Output names accounts, never uids. A uid is read from a folder only to write `WORK/keys/NAME.uid` (`add`).
- Exit codes: 0 done, 1 a refusal or a failed check, 2 usage or an input error.
"""
import argparse
import ast
import contextlib
import functools
import importlib.util
import ipaddress
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, namedtuple
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import accounts as registry  # noqa: E402
from gamelab import paths  # noqa: E402
from gamelab.accounts import AccountError  # noqa: E402

SDK_LOGIN, RECONNECT = "sdkLogin", "reconnect"
PUSH = 0x06
FROZEN = ()  # files whose calls wait for a re-key; none since ENV-2 step 10
EXIT_GUARD = 14   # a live session refused by `live_guard`: the lock is held, the client runs, or adb answered oddly
ADB_TIMEOUT = 10  # seconds per adb call
UNASKED = ("the emulator of {} could not be asked whether the game is open: set GAMELAB_ADB to an adb that reaches it "
           "(docs/emulator.md, Start) and run this again. Other causes: the device is offline or unauthorized, it is closed "
           "and its port is above 5584, or it is registered as host:port and not as emulator-N"
           )  # `client_state`'s `unasked`, also in tools.macro
SHORT_UID = 8  # the commit check guards a value of this many characters or more (scripts/check_no_game_data.py)


# --- the argument -------------------------------------------------------------------------------------------------

def _name_arg(text):
    if not registry.NAME_RE.fullmatch(text) or text in registry.RESERVED:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not an account name: lower case letters and digits, starting with a letter, 2 to 16 "
            f"characters, not one of {', '.join(sorted(registry.RESERVED))}")
    return text


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"{option_string} given twice")
        setattr(namespace, self.dest, values)


def add_argument(ap):
    """Add `--acct NAME` to an argument parser (not `--account`: that means which player-wide parts, tools/lineup.py)."""
    ap.add_argument("--acct", metavar="NAME", type=_name_arg, action=_Once, default=None,
                    help="the registered game account to use (python -m tools.accounts list)")


def area(name, sub):
    """`work_dir(sub)/name`, or `work_dir(sub)` when `name` is None (no registry: paths as before)."""
    base = paths.work_dir(sub)
    return base / name if name else base


# --- reading a folder -----------------------------------------------------------------------------------------------

def _frames(path):
    from gamelab.framing import Framing
    return [body for _, body in Framing("len:u32be").feed(Path(path).read_bytes())]


def _messages(path, pool, key, type_name, pushes=False, skipped=None):
    """The decoded messages of one stream file, lazily; frames that do not decode are skipped, and push frames unless
    `pushes`. `skipped`, a Counter, gets the number of `frames` that did not decode and of `files` that hold no frames."""
    from google.protobuf import message_factory
    from gamelab.server import codec
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName(type_name))
    try:
        frames = _frames(path)
    except ValueError:
        if skipped is not None:
            skipped["files"] += 1
        return
    for body in frames:
        try:
            flag, _, data = codec.open_body(body, key)
            if type_name == "cs.Dn" and flag & PUSH == PUSH and not pushes:
                continue
            yield cls.FromString(data)
        except Exception:  # not a gate frame of this direction
            if skipped is not None:
                skipped["frames"] += 1
            continue


def request_uid(up_msg):
    """(first request kind, uid) of a connection's first cs.Up: ("reconnect", uid), ("sdkLogin", None) or (None, None)."""
    if up_msg.WhichOneof("req") != "conn":
        return None, None
    body = up_msg.conn.WhichOneof("body")
    if body == RECONNECT:
        return RECONNECT, up_msg.conn.reconnect.uid
    return (SDK_LOGIN, None) if body == SDK_LOGIN else (None, None)


def reply_uid(dn_msg):
    """The uid of a login reply (`Dn_Login.user.uid`), or None when the message is another reply."""
    if dn_msg.WhichOneof("reply") != "conn" or dn_msg.conn.WhichOneof("body") != "login":
        return None
    return dn_msg.conn.login.user.uid or None


# --- connection segments: the evidence of ENV-3 step 1 -------------------------------------------------------------
# A capture folder can hold a later piece of a connection whose login is in another folder (one TCP
# connection can be cut into several folders). Evidence is per connection segment: its login
# or reconnect (`kind`, `gate`), the nearest earlier segment of the same endpoint pair (`continued_uid`), and the
# uid of its own battles (`battle_uids`). `folder_uids` counts all three.

# READ IN CODE (work-folder schemas): 98 reply paths reach a BtData under these four holder types; 14 are observed in
# captures (10 modules). "players[0] is the connection's player" is MEASURED for those 14 and ASSUMED for the other
# 84 (PvP / co-op paths such as duel, sparring or guild war could list an opponent first).
OWN_BATTLE = ("cs_common.Dn_StartBattle", "cs_common.Dn_EndBattle", "cs_common.Dn_AutoBattle",
              "cs_common.Dn_StartBattleRound")
BT_DATA = "msg.BtData"
OPENING = (SDK_LOGIN, RECONNECT)
Segment = namedtuple("Segment", "folder pair kind gate battles t0 t1 c0 c1")
_SIBLINGS = None  # {(parent, id(pool), key): [Segment]} while `account_dirs` reads: every folder asks for the same siblings
_SEGMENTS = {}  # (resolved folder, id(pool), key) -> (pool, signature, [Segment]); one entry per folder


def battle_uids(msg):
    """The uids of the player's own battles in one decoded reply: the first player of every singular `msg.BtData` that
    a `cs_common` start, end, auto or round reply holds (any field name). A `BtData` under another type (`BtRecord`,
    `BtMsg`) is another player's and gives nothing; a `BtData` is not entered. Walks as `lineup._find` does."""
    full = msg.DESCRIPTOR.full_name
    for f, v in msg.ListFields():
        if f.message_type is None or f.message_type.GetOptions().map_entry:
            continue
        if f.message_type.full_name == BT_DATA:
            if full in OWN_BATTLE and f.label != f.LABEL_REPEATED and len(v.self.players):
                uid = v.self.players[0].uid
                if uid:
                    yield uid
            continue
        for x in (v if f.label == f.LABEL_REPEATED else [v]):
            yield from battle_uids(x)


def _signature(folder):
    out = []
    for pattern in ("*_up.bin", "*_dn.bin"):
        for f in sorted(folder.glob(pattern)):
            st = f.stat()
            out.append((f.name, st.st_size, st.st_mtime_ns))
    return sorted(out)


def segments(folder, pool, key):
    """One `Segment` per gate connection file (`*_up.bin`, name order) of `folder` whose first request decodes;
    streams to the offline server are skipped. `pair`: the file name between the first `_` and `_up.bin`. `battles`:
    the sorted distinct `battle_uids` of its replies. `t0`/`t1`: least and greatest non-zero `svrMs` (None when no
    reply has one). `c0`/`c1`: least and greatest `cliSeq` of the requests. Cached per (folder, pool, key) until a
    stream file changes."""
    from gamelab.server import replay
    folder = Path(folder).resolve()
    ck = (str(folder), id(pool), key)
    try:
        sig = _signature(folder)
    except (FileNotFoundError, NotADirectoryError):
        return []
    hit = _SEGMENTS.get(ck)
    if hit and hit[0] is pool and hit[1] == sig:
        return list(hit[2])
    out = []
    for up in sorted(folder.glob("*_up.bin")):
        if any(s in up.name for s in replay.OWN_SERVER):
            continue
        ups = list(_messages(up, pool, key, "cs.Up"))
        if not ups:
            continue
        kind, uid = request_uid(ups[0])
        dn = up.with_name(up.name.replace("_up.bin", "_dn.bin"))
        replies = list(_messages(dn, pool, key, "cs.Dn")) if dn.exists() else []
        gate = uid or None
        if kind == SDK_LOGIN:
            gate = next((u for u in map(reply_uid, replies) if u), None)
        times = [m.svrMs for m in replies if m.svrMs]
        seqs = [m.cliSeq for m in ups]
        out.append(Segment(str(folder), up.name.split("_", 1)[1][:-len("_up.bin")], kind, gate,
                           tuple(sorted({u for m in replies for u in battle_uids(m)})),
                           min(times) if times else None, max(times) if times else None, min(seqs), max(seqs)))
    for old in [k for k in _SEGMENTS if k[0] == ck[0]]:
        del _SEGMENTS[old]  # one entry per folder: a new pool or key replaces the old one
    _SEGMENTS[ck] = (pool, sig, out)
    return list(out)


def continued_uid(seg, segs):
    """The uid of the connection that `seg` continues, or None: the nearest earlier segment of `segs` with the same
    endpoint pair, whose requests and replies end before `seg`'s begin; followed back to a segment that opens a
    connection (its login uid, which may be None). ASSUMED: same pair, later time and later `cliSeq`, with no opening
    in between, is the same connection. A loop, so a long chain cannot overflow the stack."""
    cur = seg
    while True:
        if cur.t0 is None:
            return None
        before = [s for s in segs if s.pair == seg.pair and s.t0 is not None and s.t0 < cur.t0]
        if not before:
            return None
        prev = max(before, key=lambda s: (s.t0, s.folder))
        if not (prev.c1 < cur.c0 and prev.t1 <= cur.t0):
            return None
        if prev.kind in OPENING:
            return prev.gate
        cur = prev


def siblings(folder, pool, key):
    """The segments of every directory beside `folder` (in its resolved parent), in name order."""
    parent = Path(folder).resolve().parent
    at = (str(parent), id(pool), key)
    if _SIBLINGS is not None and at in _SIBLINGS:
        return _SIBLINGS[at]
    try:
        dirs = sorted(p for p in parent.iterdir() if p.is_dir())
    except OSError:
        return []
    out = []
    for d in dirs:
        try:
            out.extend(segments(d, pool, key))
        except OSError:
            continue
    if _SIBLINGS is not None:
        _SIBLINGS[at] = out
    return out


def folder_uids(folder, pool, key, gate_only=False):
    """The uids that one folder's gate connections carry, per connection segment (a list, so a caller can count
    connections; `set()` it for the accounts). Three kinds of evidence, in this order: the uid of its own login reply
    or reconnect (alone); else the sorted union of the uid of the connection it continues from an earlier segment
    (`continued_uid`) and the uid of its own battles (`battle_uids`). `gate_only`: the first kind only. Connections to
    the offline server are not evidence. The sibling folders are read at most once per call, and only for a segment
    that is not an opening and has a time."""
    out, sibs = [], None
    for seg in segments(folder, pool, key):
        if seg.gate:
            out.append(seg.gate)
        elif not gate_only:
            found = set(seg.battles)
            if seg.kind not in OPENING and seg.t0 is not None:
                if sibs is None:
                    sibs = siblings(folder, pool, key)
                found.add(continued_uid(seg, sibs))
            out.extend(sorted(found - {None}))
    return out


def split_folders(dirs, uid, pool, key):
    """(mine, no evidence, others): the folders of `dirs` whose connections all carry `uid`, the ones with no evidence
    (no login, reconnect, continued connection or own battle), and the ones that carry another uid (alone or beside
    `uid`), by the three kinds of evidence of `folder_uids`."""
    mine, none, others = [], [], []
    for d in dirs:
        seen = set(folder_uids(d, pool, key))
        (none if not seen else mine if seen == {uid} else others).append(d)
    return mine, none, others


def account_dirs(dirs, uid, pool, key, out=print):
    """The folders of `dirs` that belong to account `uid`: those whose connections all carry `uid` (`split_folders`).
    Folders with no evidence of the three kinds (login or reconnect, continued connection, own battle) are kept only
    when the folders read hold no account but `uid` (`held <= {uid}`), and are counted in a printed line otherwise; a
    folder of another uid, or a mixed one, is left
    out. `uid` None: all. The one rule of `tools.modes` and `tools.arena`."""
    global _SIBLINGS
    if uid is None:
        return list(dirs)
    _SIBLINGS = {}  # for this one reading: the next one sees a new login
    try:
        seen = [(d, set(folder_uids(d, pool, key))) for d in dirs]
    finally:
        _SIBLINGS = None
    mine, none = [d for d, uids in seen if uids == {uid}], [d for d, uids in seen if not uids]
    held = set().union(*(uids for _d, uids in seen))
    if held <= {uid}:
        return [d for d in dirs if d in mine or d in none]
    if none:
        why = ("the folders read hold only another account" if uid not in held and len(held) == 1
               else "the folders read hold more than one account")
        out(f"{len(none)} folders with no account evidence left out ({why})")
    return mine


# --- the wrapper --------------------------------------------------------------------------------------------------

def read_account(dirs, pool, key, acct=None, uid=None, account_from="auto", table=None):
    """`tools.lineup.read_account`'s dict, which holds `name` (the registered name, or None) and a uid-free `note`.

    The logic is `lineup.read_account`'s (ENV-2 step 10: the re-key); this is the one name every tool calls it by, so
    `audit` can count them. Raises AccountError: two accounts in the folders read and none chosen, a name or uid with
    no login in them, no login."""
    from tools import lineup
    return lineup.read_account(dirs, pool, key, uid=uid, account_from=account_from, acct=acct, table=table)


# --- hired heroes -------------------------------------------------------------------------------------------------
# A hero another player lent (`Dn_User.voidRent.heroes`: heroID, ts, uid, hasThanked) is also listed in
# `Dn_User.heroes`. The client keeps a record's hero usable until ts + RentDurationDays * 86400 < server time, then
# locks its card (a text that says the hire has run out). READ IN CODE: `ed.HeroRentData.IsExpired` (hu_game_common1.lua
# 282948-282962: `ts` is the START, the end is `ts + ed.HeroRentConfig.configRentDurationDays`, strictly before now),
# the length from the `VoidRent` row 1 `RentDurationDays` (30; `_LoadVoidRentConfig`, hu_game_common1.lua 283196-283215,
# which multiplies by 86400), `ed.CheckIsExpiredRentHeroByUnitKey` / `ByHeroData` (hu_game_module1.lua 45887-46070,
# for the player's own uid, in no mode check) and `GetBattleFormationNoExpiredRent` (hu_game_common2.lua 213168-213215,
# which strips the expired hero from a saved formation of any type). ASSUMED: an active hire is usable in every mode
# (the client's check names no mode); a hero with a record counts as hired even if the account also owns it.

HIRE_DAY_SECONDS = 86400


def hire_days(cfg):
    """RentDurationDays of the `VoidRent` config row 1 through the client's tables on runtime `cfg`; None when it
    cannot be read."""
    try:
        f = cfg.eval("""function()
          pcall(function() ed.ConfigMgr:LoadConfigFile('VoidRent') end)
          local r = ed.lookupDataTable('VoidRent', nil, 1)
          return r and r.RentDurationDays or false
        end""")
        d = f()
        return int(d) if d else None
    except Exception:  # noqa: BLE001 - any failure to read the config means "unknown": every hire is then unusable
        return None


def expired_hires(user, now, days):
    """The hero ids of `user.voidRent.heroes` whose hire has ended at `now` (seconds): `ts + days * 86400 < now`. A hero
    with two records counts by its last one (READ IN CODE, hu_game_common1.lua 283250-283338: the client keeps one
    `HeroRentData` per hero id and `UpdateHeroRecord` overwrites it with each record in list order). With `days` None
    (the length is unknown) every hired hero counts as expired (ASSUMED)."""
    last = {}
    for r in getattr(getattr(user, "voidRent", None), "heroes", ()):
        last[int(r.heroID)] = r
    return [h for h, r in last.items() if days is None or r.ts + days * HIRE_DAY_SECONDS < now]


def ending_hires(user, now, days):
    """[(hero id, end time)] of the hires still active at `now` that end before the next 00:00 UTC (`ts + days * 86400`,
    the last record of a hero decides). A run with `--date` judges the hires at 00:00 UTC of that date, so these still
    count although they end later that day. Sorted by end, then id. Empty when `days` is None."""
    if days is None:
        return []
    last = {}
    for r in getattr(getattr(user, "voidRent", None), "heroes", ()):
        last[int(r.heroID)] = r
    edge = (int(now) // HIRE_DAY_SECONDS + 1) * HIRE_DAY_SECONDS
    return sorted(((h, r.ts + days * HIRE_DAY_SECONDS) for h, r in last.items()
                   if now <= r.ts + days * HIRE_DAY_SECONDS < edge), key=lambda x: (x[1], x[0]))


def leave_out_expired_hires(acc, now, days=None, cfg=None):
    """Remove the heroes of `acc["user"]` whose hire has expired and return their ids (sorted). Nothing is read or
    started for an account with no hired heroes. `days`: the hire length, else read from runtime `cfg` (`hire_days`),
    else from a new one; unreadable counts as unknown (every hire expired). Sets `acc["hired_left_out"]` and
    `acc["hired_ending"]` (`ending_hires`: the hires that end later on the day of `now`)."""
    user = acc["user"]
    ids = []
    acc["hired_ending"] = []
    acc["hired_removed"] = []
    acc["hired_now"] = int(now)
    if len(getattr(getattr(user, "voidRent", None), "heroes", ())):
        if days is None:
            if cfg is None:
                try:
                    from gamelab.sim import host
                    cfg = host.new_runtime()
                    host.load(cfg)
                except Exception:  # noqa: BLE001
                    cfg = None
            days = hire_days(cfg) if cfg is not None else None
        ids = sorted(set(expired_hires(user, now, days)))
        acc["hired_ending"] = [(h, t) for h, t in ending_hires(user, now, days) if h not in ids]
        if ids:
            acc["hired_removed"] = [h for h in user.heroes if h.tid in ids]
            keep = [h for h in user.heroes if h.tid not in ids]
            del user.heroes[:]
            user.heroes.extend(keep)
    acc["hired_left_out"] = ids
    return ids


def hired_ending_lines(acc, dated=True):
    """One line per hire that ends later on the day the run is judged at. With a `--date` (`dated`) the run is judged at
    00:00 UTC of that date, where the hire still counts; without one, at the time of the run."""
    import datetime
    out = []
    when = datetime.datetime.fromtimestamp(acc.get("hired_now", 0), datetime.timezone.utc).strftime("%H:%M")
    judged = "00:00 UTC" if dated else f"the time of the run ({when} UTC)"
    for h, t in acc.get("hired_ending", ()):
        at = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%H:%M")
        out.append(f"hired hero {h}: the hire ends at {at} UTC later on the run's day; it is judged at {judged} "
                   "and still counts")
    return out


def hired_line(ids):
    """One line saying how many hired heroes were left out, or None when none."""
    if not ids:
        return None
    return f"{len(ids)} hired hero{'es' if len(ids) != 1 else ''} left out: the hire has expired"


# --- live sessions ------------------------------------------------------------------------------------------------

class GuardError(Exception):
    """A live session must not start (exit `EXIT_GUARD`). The message names the account, never a uid or a serial."""


def resolve(ap, acct):
    """(name, uid) of a required `--acct`; `ap.error` (exit 2) when it is missing, unknown or the registry is bad."""
    if acct is None:
        ap.error("--acct NAME is required (python -m tools.accounts list)")
    try:
        table = registry.load()
        return acct, registry.pick(table, [], acct=acct)
    except AccountError as e:
        ap.error(str(e))


def emu_package():
    """The game's Android package name (tools.emu.PACKAGE)."""
    from tools import emu
    return emu.PACKAGE


def _adb_binary():
    """The adb of tools.emu, by its rules (`emu.adb_path`); None when there is none. GuardError when there is one, or
    a setting for one, that cannot be used: the game may be open, and nothing here could see it."""
    from tools import emu
    try:
        return emu.adb_path()
    except emu.AdbRefused as e:
        raise GuardError(f"cannot check the game client: {e}") from None
    except SystemExit:
        return None


def _run(argv):
    """(exit code, what it printed); a failed call that printed nothing gives its error text."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=ADB_TIMEOUT)
    return r.returncode, r.stdout.strip() or (r.stderr.strip() if r.returncode else "")


def _linux_program(name):
    """Whether the program `name` is one of Linux itself (ELF), or cannot be read to find out."""
    try:
        with open(shutil.which(name), "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return True


def client_state(serial, run=_run, adb=None, package=None):
    """"unreachable" | "unasked" | "running" | "stopped" | "unexpected": the game client on the emulator at `serial`.

    Only `adb connect` (for a `host:port`) or `start-server` and `wait-for-device` (for an `emulator-N`), `get-state` and
    `shell pidof` are issued: nothing starts or stops an emulator or the client. An `emulator-N` gets no `connect`:
    LDPlayer's helper makes adb root there, which restarts the device's adbd, and adb calls an open emulator missing then.
    A `host:port` is unreachable when there is no adb that can be used, or `get-state` fails, times out or does not say
    `device`; on Linux, where that helper is used, all this is `unasked`. An `emulator-N` is unreachable (closed) only
    when adb says that this device is not there, before and after a wait for it that lasted the whole time limit; any
    other failure to ask is `unasked`, because the game may be open.
    That includes N above 5584, which adb does not look for by itself, an adb server that only just started, and on
    Linux a GAMELAB_ADB that is unset or names a program of Linux: Linux's own adb calls an open LDPlayer missing.
    shortcut: a script around such an adb is believed (docs/emulator.md); ask adb for its version if one appears.
    Once the device answers, anything but a pid list or an empty `pidof` result is unexpected. An empty one counts as
    stopped only when `pidof` does find `system_server`, which always runs: without root it may be that it cannot see
    other programs (ASSUMED: where it can, it finds `system_server` without root too)."""
    from tools import emu
    named = serial.startswith("emulator-")
    silent = "unasked" if named or sys.platform.startswith("linux") else "unreachable"
    if adb is None:
        setting = os.environ.get("GAMELAB_ADB")
        if named and sys.platform.startswith("linux") and not setting:
            return silent
        try:
            adb = _adb_binary()
        except GuardError:
            pass
        if adb is None or named and sys.platform.startswith("linux") and _linux_program(adb):
            return silent

    def ask():
        return run([adb, "-s", serial, "get-state"])

    def missing(answer):
        return answer[0] != 0 and f"device '{serial}' not found" in answer[1] and "daemon" not in answer[1]
    waited = False
    try:
        if not named:
            run([adb, "connect", serial])
        elif run([adb, "start-server"])[0] != 0:  # its start must not use up the wait
            return silent
        answer = ask()
        if named and missing(answer):
            try:
                if run([adb, "-s", serial, "wait-for-device"])[0] != 0:
                    return silent
            except subprocess.TimeoutExpired as e:
                waited = "daemon" not in f"{e.stdout}{e.stderr}"
            answer = ask()
    except (OSError, subprocess.TimeoutExpired):
        return silent
    if answer != (0, "device"):
        closed = waited and int(serial.removeprefix("emulator-")) <= 5584 and missing(answer)
        return "unreachable" if closed else silent

    def pidof(program):
        code, text = run([adb, "-s", serial, "shell", "pidof", program])
        if code == 0 and text and all(w.isdigit() for w in text.split()):
            return "running"
        return "stopped" if code == 1 and not text else "unexpected"
    try:
        state = pidof(package or emu.PACKAGE)
        return "unexpected" if state == "stopped" and pidof("system_server") != "running" else state
    except (OSError, subprocess.TimeoutExpired):
        return "unexpected"


@contextlib.contextmanager
def live_guard(name, run=_run, out=print, adb=None):
    """One live session per account (ENV-2): an exclusive lock `locks/live-<name>.lock` beside `keys/`, then, when the account
    has a `serial` in `accounts.json`, an adb check that its game client is not running (a running client and a fetch
    on one login would kick each other out). Raises GuardError when the lock is held, the client runs, adb answers
    anything unexpected, an emulator cannot be asked (`unasked`), GAMELAB_ADB names no program or the only adb is a refused one
    of Windows. Prints `client not checked` and proceeds when no serial is set or the device is unreachable, and a note
    when `fcntl` is missing (no lock). The lock is released on exit, an exception included."""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    handle = None
    try:
        if fcntl is None:
            out("no fcntl on this platform: the live lock is not taken")
        else:
            # beside the registry, so both work folders (the hot-update one links `keys`) share one lock
            folder = paths.ensure_outside_repo(paths.work_dir("keys").resolve().parent / "locks")
            folder.mkdir(parents=True, exist_ok=True)
            handle = open(folder / f"live-{name}.lock", "a")
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise GuardError(f"another live session of {name} holds its lock") from None
        serial = registry.settings().get(name, {}).get("serial")
        if serial and adb is None:
            _adb_binary()  # an adb that is set and cannot be used is refused with its own reason
        state = client_state(serial, run=run, adb=adb) if serial else "unreachable"
        if state == "unasked":
            raise GuardError(UNASKED.format(name))
        if state == "running":
            raise GuardError(f"the game client of {name} is running on its emulator: close it first")
        if state == "unexpected":
            raise GuardError(f"adb answered something unexpected for {name}: not starting a live session")
        out("client not running" if state == "stopped" else "client not checked")
        yield
    finally:
        if handle is not None:
            handle.close()   # closing the file drops the flock


def guarded(live, name, fn):
    """`fn()`, under `live_guard(name)` when `live`. A refusal prints its reason on stderr and gives `EXIT_GUARD`; a
    bad registry gives 2. `--to` runs (`live` false) take no lock and no adb check."""
    if not live:
        return fn()
    try:
        with live_guard(name):
            return fn()
    except GuardError as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_GUARD
    except AccountError as e:
        print(e, file=sys.stderr)
        return 2


# --- commands -----------------------------------------------------------------------------------------------------

def _folder_arg(text):
    p = Path(text)
    return paths.work_dir().joinpath(*p.parts[1:]) if p.parts and p.parts[0] == "WORK" else p


def _keys_dir():
    return paths.work_dir("keys")


def _pool_key():
    from gamelab.server import codec
    from gamelab.sim import host
    return host.pool(), codec.request_key()


def cmd_list(args):
    table, conf = registry.load(), registry.settings()
    print(f"registered accounts: {len(table)}")
    for name in sorted(table):
        flags = [k for k in registry.SETTING_KEYS if conf.get(name, {}).get(k)]
        print(f"  {name}" + (f" ({', '.join(flags)})" if flags else ""))
    return 0


def cmd_add(args):
    table = registry.load()
    folder = _folder_arg(args.source)
    if not folder.is_dir():
        print(f"{args.source}: not a folder", file=sys.stderr)
        return 2
    uids = set(folder_uids(folder, *_pool_key(), gate_only=True))
    if not uids:
        print(f"{folder.name}: no login or reconnect of an account in it", file=sys.stderr)
        return 1
    if len(uids) > 1:
        print(f"{folder.name}: {len(uids)} accounts in one folder, choose a folder of one", file=sys.stderr)
        return 1
    uid = uids.pop()
    if table.get(args.name) == uid:
        print(f"{args.name}: already registered")
        return 0
    if args.name in table:
        print(f"{args.name}: the name is taken by another account", file=sys.stderr)
        return 1
    if registry.name_of(table, uid):
        print(f"that account is already registered as {registry.name_of(table, uid)}", file=sys.stderr)
        return 1
    keys = _keys_dir()
    keys.mkdir(parents=True, exist_ok=True)
    fd = os.open(keys / f"{args.name}.uid", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{uid}\n")
    print(f"registered {args.name} from {folder.name}")
    if len(str(uid)) < SHORT_UID:
        print(f"warning: the uid has fewer than {SHORT_UID} digits, so the commit check cannot guard it", file=sys.stderr)
    return 0


def cmd_set(args):
    table = registry.load()
    if args.name not in table:
        print(f"unknown account {args.name!r}: registered accounts: {', '.join(sorted(table)) or 'none'}",
              file=sys.stderr)
        return 2
    if args.serial is None and not args.unlabelled:
        print("nothing to set: give --serial HOST:PORT|emulator-N and/or --unlabelled", file=sys.stderr)
        return 2
    conf = registry.settings()
    entry = dict(conf.get(args.name, {}))
    if args.serial is not None:
        entry["serial"] = args.serial
    if args.unlabelled:
        held = [n for n, e in conf.items() if e.get("unlabelled") and n != args.name]
        if held:
            print(f"unlabelled is already set on {held[0]}", file=sys.stderr)
            return 1
        entry["unlabelled"] = True
    conf[args.name] = entry
    path = _keys_dir() / "accounts.json"
    old = path.read_bytes() if path.is_file() else None
    path.write_text(json.dumps(conf, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    try:
        registry.settings()
    except AccountError as e:
        path.write_bytes(old) if old is not None else path.unlink()
        print(e, file=sys.stderr)
        return 2
    print(f"set {args.name}: " + ", ".join(sorted(entry)))
    return 0


def _all_folders():
    from tools import lineup
    streams = paths.work_dir("captures") / "streams"
    caps = sorted(p for p in streams.iterdir() if p.is_dir()) if streams.is_dir() else []
    return caps, lineup.account_folders(caps, "auto")


def cmd_check(args):
    try:
        table = registry.load()
        registry.settings()
    except AccountError as e:
        print(f"registry: {e}", file=sys.stderr)
        return 1
    pool, key = _pool_key()
    caps, sessions = _all_folders()
    folders = caps + sessions
    ok = no_evidence = 0
    mixed, unreg = [], []
    for d in folders:
        seen = set(folder_uids(d, pool, key))
        if not seen:
            no_evidence += 1
        elif len(seen) > 1:
            mixed.append(d.name)
        elif next(iter(seen)) not in table.values():
            unreg.append(d.name)
        else:
            ok += 1
    print(f"folders with exactly one registered account: {ok} of {len(folders)} "
          f"(no account evidence {no_evidence}, mixed {len(mixed)}, unregistered {len(unreg)})")
    print(f"  capture folders {len(caps)}, session folders {len(sessions)}")
    login = cont = own = agree = both = held = 0
    for d in folders:
        segs = siblings(d, pool, key)
        for seg in segments(d, pool, key):
            uid = seg.gate
            held += bool(seg.battles)
            if uid:
                login += 1
            else:
                uid = None if seg.kind in OPENING else continued_uid(seg, segs)
                if uid:
                    cont += 1
                elif seg.battles:
                    own += 1
            if seg.battles and uid:
                both += 1
                agree += seg.battles == (uid,)
    print(f"  connections with evidence: login or reconnect {login}, continued {cont}, own battle only {own}")
    print(f"  connections where two kinds of evidence agree: {agree} of {both}")
    for label, names in (("mixed", mixed), ("unregistered", unreg)):
        for n in names:
            print(f"  {label}: {n}")
    unchecked = both == 0 and held > 0 and login + cont > 0
    if unchecked:
        print("  no connection could be checked: own battles are held but no connection has both kinds of evidence")
    return 1 if mixed or unreg or agree != both or unchecked else 0


def _adopt_plan(work, names):
    """[(source, destination)] for the work folder `work`: `share/<digits>/` to `share/NAME/<digits>`, every entry of
    `frontier/` that is not an account folder (a folder named by a registered account) to `frontier/NAME/`, and the
    `modes/*.json` files to `modes/NAME/`. Loose files in `share/` and the `modes/state/` folder stay."""
    return registry.flat_items(work, names)


def cmd_adopt(args):
    from tools import history
    table = registry.load()
    if args.name not in table:
        print(f"unknown account {args.name!r}: registered accounts: {', '.join(sorted(table)) or 'none'}",
              file=sys.stderr)
        return 2
    work = paths.work_dir()
    spool = history.history_dir(cli=True) / "spool"
    live = [p.name for p in sorted(spool.glob("*.lock")) if history._lock_state(p) == "held"] if spool.is_dir() else []
    if live and not args.dry_run:
        print(f"refused: {len(live)} history run(s) hold their lock; nothing moved", file=sys.stderr)
        return 1
    plan = _adopt_plan(work, set(table))
    moved = {k: 0 for k in plan}
    conflicts = 0
    for kind, sources in plan.items():
        for src in sources:
            dest = work / kind / args.name / src.name
            if dest.exists():
                conflicts += 1
                continue
            moved[kind] += 1
            if not args.dry_run:
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.rename(src, dest)
    verb = "would move" if args.dry_run else "moved"
    print(f"adopt {args.name}: {verb} share {moved['share']} stage folders, frontier {moved['frontier']} entries, "
          f"modes {moved['modes']} files; conflicts {conflicts}")
    if live:
        print(f"note: {len(live)} history run(s) hold their lock; a real move would be refused")
    return 1 if conflicts else 0


def _uid_is_set(call, guarded):
    """Whether the `uid=` of a `newest_login` call cannot be None: not the literal None, and a plain name only when
    its function compares it `is None` (the guard that stops the run before the call)."""
    value = next(k.value for k in call.keywords if k.arg == "uid")
    if isinstance(value, ast.Constant):
        return value.value is not None
    if isinstance(value, ast.Name):
        return value.id in guarded
    return True


def _audit_calls(tree, rel):
    """(resolved, total) of the calls in one parsed file that read an account (see the module docstring)."""
    done = total = 0
    guarded = {}  # id(call) -> the names its function compares `is None` (a guard before the call)
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = {c.left.id for c in ast.walk(fn) if isinstance(c, ast.Compare) and isinstance(c.left, ast.Name)
                     and len(c.ops) == 1 and isinstance(c.ops[0], ast.Is)
                     and isinstance(c.comparators[0], ast.Constant) and c.comparators[0].value is None}
            for call in ast.walk(fn):
                if isinstance(call, ast.Call):
                    guarded.setdefault(id(call), set()).update(names)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
        has_uid = any(k.arg == "uid" for k in node.keywords)
        if name == "read_account":
            total += 1
            done += owner == "accounts"
        elif name == "newest_login":
            total += 1
            done += has_uid and _uid_is_set(node, guarded.get(id(node), ()))
        elif name == "template" and (owner == "fetch_records" or (owner is None and rel == "tools/fetch_records.py")):
            total += 1
            done += has_uid
    return done, total


def audit(root=None):
    """(resolved, total, unresolved in frozen files): the calls of `lineup.read_account`, `arena.newest_login` and
    `fetch_records.template` outside this file. `read_account` is resolved when called as `accounts.read_account`
    (this wrapper); the other two when they pass `uid=`."""
    root = Path(root) if root else Path(__file__).resolve().parent.parent
    done = total = frozen = 0
    for sub in ("gamelab", "tools", "scripts"):
        for p in sorted((root / sub).rglob("*.py")):
            rel = p.relative_to(root).as_posix()
            if rel == "tools/accounts.py":
                continue
            d, t = _audit_calls(ast.parse(p.read_text(encoding="utf-8"), filename=rel), rel)
            done, total = done + d, total + t
            if rel in FROZEN:
                frozen += t - d
    return done, total, frozen


def cmd_audit(args):
    done, total, frozen = audit()
    tail = f" ({frozen} in files frozen until the re-key step)" if frozen else ""
    print(f"account reads through the resolver: {done} of {total}{tail}")
    return 0


# --- the accounts' values as entries of the local list (ENV-7) ------------------------------------------------------

SEEDS_FILE = "account-seeds.txt"
VALUES_FILE = "account-values.txt"
REPLY_FILE = "reply-values.txt"
MIN_KEPT = 0.9   # `seeds` refuses to write a file of numbers with a smaller part of its old count
GIVEN_FILE = "account-given.txt"  # what --also gave, kept for every later run
MIN_NAME = 4     # the list takes no shorter text (scripts/check_personal.py MIN_LITERAL)
MIN_FOLDER = 8   # a shorter folder name is an ordinary word
MIN_DIGITS = 3   # a shorter number says nothing about whose it is
BARE_TIME = re.compile(r"[0-9]{1,2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?")


def as_number(value):
    """A number as the values file holds it: digits only; None for any other text (a decimal too)."""
    text = str(value).strip()
    return text.replace(",", "").replace("_", "") if re.fullmatch("[0-9]+(?:[,_][0-9]+)*", text) else None


def seed_entry(value):
    """The list entry of one string: plain, `word:` when it is all digits; None when it is too short or a bare time of
    day, which matches unrelated times all over the tree."""
    text = " ".join(str(value).split())
    if len(text) < MIN_NAME or BARE_TIME.fullmatch(text):
        return None
    return f"word:{text}" if re.fullmatch("[0-9]+", text) else text


def user_numbers(user):
    """The numbers of one login (a Dn_User) that say how far the account is: positions, levels, records and balances.
    Ids of the game's own tables (heroes, gear, gems, skins) are the same for every player and are left out."""
    from tools import what_if
    seen = what_if.account_context(user)
    yield from (seen.floor, seen.knight_ep or 0, user.knight.lv, *seen.balances.values())
    for season in user.stages:
        for line in season.stageLineInfos:
            # `point` stages are done; the client shows the current one as number point + 1 (tools.frontier)
            yield from (line.curStageID, line.point, line.point + 1)
    for h in user.heroes:
        yield from (h.level, h.epLevel, h.quality, h.exclusiveLevel, h.awakenLevel, h.masteryLevel)
        yield from (h.gs, h.epGs, h.magicTalentGs)  # the hero's power as the login gives it; none is computed
    yield from (t.level for t in user.tower.towers)
    yield from (b.maxFinishedFloor for b in user.idolTower.baseInfos)
    yield from (b.amount for b in user.bests)
    yield from (f.level for f in user.fairies)
    yield from (p.lv for p in user.campPet.campPets)
    yield from (user.abyss.curPassedMaxLevel.passedLevel, user.seasonBook.point, user.localArena.lastWeeklyRankID,
                user.magicTalentTower.stageID, user.magicTalentTower.waveID)


def _paths(tail, *heads):
    return tuple(f"{head}.{tail}" for head in heads)


# {field path from the reply's root: why its values are the same for every player}. `reply_numbers` leaves them out.
# Only a value that shows nothing an account owns, wears, is offered or has reached may stand here: the id of a config row
# does show it (a worn charm, an item, a shop's goods). A test fails for a path that no reply holds.
SAME_FOR_ALL = dict.fromkeys(_paths(
    "output.btSvrVersion", "bossRace.autoBattle.autoBattle", "btrecord.queryBtRecord", "dreamBoss.autoBattle.reply",
    "graid.startAreaAutoBattle.reply", "idolTower.endBattle.endBattle", "localArena.challenge.reply",
    "magicTalentTower.autoBattle.battle", "maze.endBattle.endBattle", "megaBoss.autoBattle.reply",
    "stage.endBattle.endBattle", "tower.endBattle.endBattle"),
    "the version of the server's battle code, which every player's battle of that day carries")


INTEGERS = (1, 2, 3, 4)  # FieldDescriptor.CPPTYPE_INT32, INT64, UINT32 and UINT64
DECIMALS = (5, 6)        # CPPTYPE_DOUBLE and FLOAT
TEXT = 9                 # CPPTYPE_STRING, bytes too


@functools.cache
def _checker():
    """scripts/check_personal.py: how it reads a number in a text is how one is read here."""
    path = Path(__file__).resolve().parent.parent / "scripts" / "check_personal.py"
    spec = importlib.util.spec_from_file_location("check_personal", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def field_numbers(kind, value):
    """The whole numbers in one value of a field of the C++ type `kind`; an enum and a bool have none."""
    if kind in INTEGERS:
        return [value]
    if kind in DECIMALS:
        return [int(value)] if math.isfinite(value) else []
    if kind == TEXT and isinstance(value, str):
        check = _checker()
        return [int(n) for m in check.NUMBER.finditer(value) for n in check.numbers_in(m) if check.long_number(n)]
    return []


def numbers(msg, prefix=""):
    """(field path, number) of every number in the fields set in `msg`, map keys (`path.key`) and map values
    (`path.value`) included."""
    for f, v in msg.ListFields():
        path, inner = prefix + f.name, f.message_type
        if inner is not None and inner.GetOptions().map_entry:
            key, value = inner.fields_by_name["key"], inner.fields_by_name["value"]
            for k in v:
                yield from ((path + ".key", n) for n in field_numbers(key.cpp_type, k))
                if value.message_type is not None:
                    yield from numbers(v[k], path + ".value.")
                else:
                    yield from ((path + ".value", n) for n in field_numbers(value.cpp_type, v[k]))
        else:
            for x in (v if f.label == f.LABEL_REPEATED else [v]):
                if inner is not None:
                    yield from numbers(x, path + ".")
                else:
                    yield from ((path, n) for n in field_numbers(f.cpp_type, x))


def is_long(n):
    """The rule `account value` of scripts/check_personal.py: 5 or more digits, 4 or more before the trailing zeros."""
    text = str(n)
    return n > 0 and len(text) >= 5 and len(text.rstrip("0")) >= 4


def reply_numbers(folders, pool, key, skipped=None):
    """(the long numbers, the count of replies, every field path with a number) of all `cs.Dn` replies of `folders`, pushes
    included. A number that stands at a path of `SAME_FOR_ALL` only is left out. A folder is read once, whichever
    accounts are in it. `skipped`: as in `_messages`."""
    found, replies, seen = set(), 0, set()
    for folder in dict.fromkeys(Path(d).resolve() for d in folders):
        for dn in sorted(folder.glob("*_dn.bin")):
            for m in _messages(dn, pool, key, "cs.Dn", True, skipped):
                replies += 1
                for path, n in numbers(m):
                    seen.add(path)
                    if path not in SAME_FOR_ALL and is_long(n):
                        found.add(n)
    return found, replies, seen


def read_values(folders, uids, pool, key):
    """({folder: logins}, names, ids, the numbers of each login) of the accounts `uids` in the login replies of
    `folders`."""
    from tools import lineup
    logins, names, ids, numbers, guilds = {}, set(), set(), [], {}
    own_guilds = set()
    for d in folders:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            server, mine, here = None, False, []
            for m in _messages(dn, pool, key, "cs.Dn"):
                kind = m.WhichOneof("reply")
                body = m.conn.WhichOneof("body") if kind == "conn" else None
                if body == SDK_LOGIN:
                    server = m.conn.sdkLogin.svrID
                elif body == "login" and m.conn.login.user.uid in uids:
                    mine = True
                    own_guilds.add(m.conn.login.guildInfo.gid)
                elif kind == "guild":
                    guilds.update({g.gid: g.name for g in m.guild.queryGuildSummaries.gSummaries})
                for user in lineup._find(m, "cs_common.Dn_User"):
                    if user.uid in uids and len(user.heroes):
                        logins[str(d)] = logins.get(str(d), 0) + 1
                        ids.add(user.uid)
                        names.add(user.profile.nameCard.name)
                        here.append(set(user_numbers(user)))
            if mine and server:
                for login in here:
                    login.add(server)
            numbers += here
    own_guilds.discard(0)
    names.update(guilds[g] for g in own_guilds if g in guilds)
    return logins, names, ids | own_guilds, numbers


def folder_names(work):
    """The names of the capture and session folders of the work folder."""
    parents = [p for top in sorted(work.glob("captures*")) if top.is_dir() for p in (top, top / "streams")]
    parents.append(work / "records" / "sessions")
    return {d.name for p in parents if p.is_dir() for d in p.iterdir() if d.is_dir() and len(d.name) >= MIN_FOLDER}


STREAM_FILE = re.compile(r".*_(?:up|dn)\.bin|[0-9]{3}(?:\.[0-9]{3}){3}\.[0-9]{5}-.*")  # pcap_streams' names, tcpflow's
PORT = r"\.[0-9]{1,5}"
END = re.compile(rf"(?:.*_)?(?P<a>[0-9a-f.:]+?)(?P<ap>{PORT})-(?P<b>[0-9a-f.:]+?)(?P<bp>{PORT})(?:_(?:up|dn)\.bin)?")
V6_TAIL = re.compile("[0-9a-f]{8}")  # how pcap_streams names an IPv6 end: the last 32 bits, no dot


def stream_end(text):
    """The end `text` of a stream name as an address, as a V6_TAIL string, or None when it is neither."""
    if V6_TAIL.fullmatch(text):
        return text
    try:
        parts = text.split(".")
        return ipaddress.ip_address(bytes(map(int, parts)) if len(parts) == 4 else text)
    except ValueError:
        return None


def server_addresses(work):
    """(values, names) of the stream files below `work`: the public addresses in their names, an IPv4 one plain and with
    every part padded to three digits, an IPv6 one short and in full, the last 32 bits of one as the name has them and with
    a colon; and how many names have an end that could not be read. The addresses that the check lets stand everywhere (its
    IP_OK) are left out. A name without a public address (an emulator and its host) gives its two ends with their ports.
    A folder that cannot be read raises: its names would be missing from the list."""
    def stop(error):
        raise error

    found, unread, ok = set(), 0, _checker().IP_OK
    for _, _, names in os.walk(work, onerror=stop):
        for name in filter(STREAM_FILE.fullmatch, names):
            m = END.fullmatch(name)
            ends = [stream_end(m["a"]), stream_end(m["b"])] if m else [None]
            if None in ends:
                unread += 1
                continue
            public = False
            for end in ends:
                if isinstance(end, str):
                    public = True
                    if int(end, 16) > 0xffff:  # below it is `::1` and the like, which name nobody
                        found |= {end, f"{int(end[:4], 16):x}:{int(end[4:], 16):x}"}
                elif end.is_global:
                    public = True
                    if str(end) not in ok:
                        found |= {str(end), end.exploded if end.version == 6 else
                                  ".".join(part.zfill(3) for part in str(end).split("."))}
            if not public:
                found.add(f"{m['a']}{m['ap']}-{m['b']}{m['bp']}")
    return found, unread


def other_sessions():
    """The folders with the accounts' replies that `_all_folders` does not list: the arena's fetches, the streams of
    recorded routes and the live account snapshots."""
    from tools import lineup
    work = paths.work_dir()
    found = [*work.glob("arena/sessions/*"), *work.glob("macros/shots/*/streams/*"), *work.glob("snapshot/streams/*")]
    return sorted(d for d in found if d.is_dir() and not lineup.is_offline_run(d))


def unread_sessions(read):
    """({top folder of the work folder: stream folders below it that are not in `read`}, how many more hold a run against
    the offline server)."""
    from tools import lineup
    work, known = paths.work_dir(), {Path(d).resolve() for d in read}
    unread, offline = Counter(), 0
    for top, _, names in os.walk(work):
        folder = Path(top).resolve()
        if folder not in known and any(n.endswith("_dn.bin") for n in names):
            if lineup.is_offline_run(folder):
                offline += 1
            else:
                unread[folder.relative_to(work).parts[0] if folder != work else "."] += 1
    return unread, offline


def count_numbers(path):
    """How many different numbers a file of numbers holds; 0 when there is none."""
    try:
        return len(set(path.read_text(encoding="utf-8").split()))
    except FileNotFoundError:
        return 0


STAMP_UNDER = 1000  # ns: the check compares times as floats, which near today's date are about 240 ns apart
STAMP_WAIT = 1.0  # seconds: a session folder dated in the future is not waited for


def reading_began():
    """The time (ns) for the files of a reading that begins now, by the clock that dates the session folders: a probe
    file's, less STAMP_UNDER, so that a folder made in the same tick is newer. It waits until that is later than the
    newest folder there is, which is about to be read."""
    probe = paths.work_dir("keys") / f"reading-began.{os.getpid()}.part"
    newest = int((_checker().newest_session() or 0) * 1e9)
    end = time.monotonic() + STAMP_WAIT
    while True:
        probe.unlink(missing_ok=True)
        try:
            probe.touch(mode=0o600, exist_ok=False)
            stamp = probe.stat().st_mtime_ns - STAMP_UNDER
        finally:
            probe.unlink(missing_ok=True)
        if stamp >= newest + STAMP_UNDER or time.monotonic() >= end:  # the margin again: `newest` was a float
            return stamp
        time.sleep(0.001)


def write_private(path, lines, when=None):
    """Replace `path` by `lines`, readable by this user only from the first byte; `when` is its time in ns. The part
    file has this process's name: two sessions can start, and refresh the files, at the same moment."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8",
                   newline="\n") as f:
        f.write("".join(f"{line}\n" for line in lines))
    if when is not None:
        os.utime(part, ns=(when, when))
    os.replace(part, path)


def cmd_seeds(args):
    table = registry.load()
    if not table:
        print("no registered account: nothing to read (tools.accounts add)", file=sys.stderr)
        return 2
    began = reading_began()
    given_path = paths.work_dir("keys") / GIVEN_FILE
    given_files = [Path(args.also)] if args.also is not None else []
    given_files += [given_path] if given_path.exists() else []
    also = {v.strip() for f in given_files for v in f.read_text(encoding="utf-8").split("\n")} - {""}
    values_path = paths.ensure_outside_repo(args.values or paths.work_dir("keys") / VALUES_FILE)
    try:
        servers, unparsed = server_addresses(paths.work_dir())
    except OSError as e:
        print(f"a folder of the work folder cannot be read ({type(e).__name__}): nothing written", file=sys.stderr)
        return 1
    if unparsed:
        print(f"stream names whose addresses could not be read: {unparsed}. Nothing written", file=sys.stderr)
        return 1
    caps, sessions = _all_folders()
    folders = caps + sessions + other_sessions()
    pool, key = _pool_key()
    if key is None:
        print("no request key (WORK/keys/request.key), so no reply can be read: nothing written", file=sys.stderr)
        return 2
    logins, names, ids, login_numbers = read_values(folders, set(table.values()), pool, key)
    unusable = Counter()
    replied, replies, _ = reply_numbers(folders, pool, key, unusable)
    given = {v for v in also if as_number(v)}
    groups = [("folder names", folder_names(paths.work_dir())), ("names", names), ("ids", ids),
              ("server addresses", servers), ("given values", also - given)]
    entries, counts, skipped = {}, [], 0
    for group, values in groups:
        before = len(entries)
        for value in sorted(values, key=str):
            # An id is matched wherever it stands, but the list takes a plain number of 6 digits or more only.
            entry = str(value) if group == "ids" and len(str(value)) >= 6 else seed_entry(value)
            if entry is None:
                skipped += 1
            else:
                entries[entry] = None
        counts.append(f"{group} {len(entries) - before}")
    lines = {}
    for login in [*login_numbers, {as_number(v) for v in given}]:
        line = " ".join(sorted((str(n) for n in login if len(str(n)) >= MIN_DIGITS), key=lambda n: (len(n), n)))
        if line:
            lines[line] = None
    reply_path = paths.work_dir("keys") / REPLY_FILE
    print(f"frames skipped: {unusable['frames']}, and {unusable['files']} files without frames")
    unread, offline = unread_sessions(folders)
    kinds = f" ({', '.join(f'{k} {n}' for k, n in sorted(unread.items()))})" if unread else ""
    print(f"stream folders not read: {sum(unread.values())}{kinds}; {offline} of the offline server")
    if not replies:
        print(f"0 replies in {len(folders)} folders: nothing written", file=sys.stderr)
        return 1
    if not lines:
        print("no login of a registered account and no given number: nothing written (--shrink does not lift this: the "
              "check refuses a file without a login)", file=sys.stderr)
        return 1
    for path, new in ((values_path, len({n for line in lines for n in line.split()})), (reply_path, len(replied))):
        old = count_numbers(path)
        if new < old * MIN_KEPT and not args.shrink:
            print(f"{path.name} would go from {old} numbers to {new}: nothing written. If captures were deleted on "
                  "purpose, add --shrink", file=sys.stderr)
            return 1
    if args.also is not None:
        write_private(given_path, sorted(also))
    write_private(paths.work_dir("keys") / SEEDS_FILE, entries, began)
    write_private(values_path, lines, began)
    write_private(reply_path, sorted(replied), began)
    print(f"logins read: {sum(logins.values())} in {len(logins)} of {len(folders)} folders")
    print(f"seeds: {len(entries)} entries ({', '.join(counts)}); {skipped} too short or a bare time, skipped")
    print(f"values: {len({n for line in lines for n in line.split()})} numbers in {len(lines)} lines")
    print(f"reply values: {len(replied)} numbers of {replies} replies, {len(SAME_FOR_ALL)} paths in the ledger")
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the registered account names")
    p = sub.add_parser("add", help="register an account from a folder that holds its login")
    p.add_argument("name", type=_name_arg)
    p.add_argument("--from", dest="source", required=True, metavar="DIR", help="a capture or session folder")
    p = sub.add_parser("set", help="set an account's emulator serial or mark it the owner of unlabelled results")
    p.add_argument("name", type=_name_arg)
    p.add_argument("--serial", metavar="HOST:PORT|emulator-N")
    p.add_argument("--unlabelled", action="store_true")
    sub.add_parser("check", help="every capture and session folder holds exactly one registered account")
    sub.add_parser("audit", help="count the tool calls that read an account through this resolver")
    p = sub.add_parser("adopt", help="move the share, frontier and modes results of the one-slot layout under NAME")
    p.add_argument("name", type=_name_arg)
    p.add_argument("--dry-run", action="store_true", help="count what would move, change nothing")
    p = sub.add_parser("seeds", help="write the accounts' own strings and numbers; prints counts only")
    p.add_argument("--also", metavar="FILE", help=f"more values, one per line; kept in keys/{GIVEN_FILE}")
    p.add_argument("--values", metavar="FILE", help=f"where the numbers go (default: keys/{VALUES_FILE})")
    p.add_argument("--shrink", action="store_true", help="write the files also when they lose more than a tenth")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return {"list": cmd_list, "add": cmd_add, "set": cmd_set, "check": cmd_check, "audit": cmd_audit,
                "adopt": cmd_adopt, "seeds": cmd_seeds}[args.cmd](args)
    except AccountError as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
