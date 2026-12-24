"""What a game route reads from a capture, and the client's own counter rule (ENV-4 part 3, step 14a)

    .venv/bin/python -m tools.macro_stream seen FOLDER [FOLDER ...] --acct NAME [--mode 94]
    .venv/bin/python -m tools.macro_stream check
    .venv/bin/python -m tools.macro_stream shown CD LEFT STAMP NOW

Why: a route (`gamelab.macro`, `tools.macro run`) may tap the Battle button only when the capture says so: the login
in it is the account's, and the newest Dream Hunt panel reply, newer than the last battle, still shows a free attempt.
That is data, not a picture, so it is read here from the stream folders of a capture (a finished one, or a
`tools.emu capture peek` of a running one). It reads the work folder only and sends nothing; it never prints a uid.

How (each READ IN CODE at the named place):
- `read`: the logins are `tools.accounts.folder_uids(..., gate_only=True)` (the login reply or reconnect of each gate
  connection); the panel replies and battles are those of `tools.played.read_events`, kept when their account is the
  one asked for. A panel reply carries no account: it has its stream's (`tools.played`), so one of a stream with no
  login and no own battle is not counted.
- The count a panel reply shows is not its `battleCD.leftTimes`: that is the count as of `battleCD.lastRefreshTs`
  (docs/sim/rules.md, "Dream Hunt attempts"; a reply before the day's first battle carries an earlier
  day's stamp). The client shows `ed.CdManager:GetCDLeftTimes(cd)` (decompiled client Lua in WORK,
  `hu_game_common3.lua`: `GetCDLeftTimes` → `GetCDUsedTimes` → `CalCDUsedTimes` → `CalPeriodsByPeriodType`, which
  read the clock through `ed.getServerTime()` at call time; the counter's row is `cdDatas[cd.name]`, and
  `battleCD.name` is the `ParamCD` number of the row). So there is no Python copy of the rule here: `client_rule` builds
  the hosted runtime (`gamelab.sim.host`) on the hot-update pack and calls the client's function, with
  `ed.getServerTime` replaced for that one call by the panel reply's own time (`svrMs // 1000`).
- A fresh runtime holds no account effects (`GetVipExtraCount` adds nothing), so the count is a lower bound of what
  the client shows. ASSUMED: no effect lowers a count.
- `client_shown` runs the rule in a child (`shown`), because the runtime must be on the hot-update pack
  (`tools.mode_smoke.use_hotupdate_pack` sets `GAMELAB_WORK_DIR` for the process) while a route's own tools read the
  main work folder. The child's answer names the pack it ran on. `check` runs one runtime in its own process for
  every recorded panel reply.

`seen` prints at most 4 lines: `login in the capture: NAME` (or `none`, or the other account's name);
`panel replies of NAME: P; battles of mode M: B`; `battles of mode M of another account: N` when there are any; and,
with a panel reply, `newest panel reply <UTC time>: free attempts shown by the client's rule: S of M (stored L)`.

`check` reads every folder of `WORK/captures/streams` (the main work folder) and prints
`panel replies: P in F of G folders; the client's rule gives a count for C of P; stored count shown: A (stamp of the
reply's day); maximum shown: B (older stamp); other: O`. A, B and O split the C replies with a count: A has the stamp
at 00:00 UTC of the reply's day and shows `leftTimes`; B has an older stamp and shows the maximum; O is the rest. One
line per reply without a count or in O goes to stderr.

Schema and key: as `tools.played` (`played._pool_key`); `check` reads them after it has chosen the hot-update pack,
so its schema set and its runtime are the same pack's.

Exit codes: 0; 1 no request key, decoded pack or capture folders, the rule gave no count (`shown`, and the panel line
of `seen`), or `check` with C below P or O above 0; 2 usage, a folder that is not a directory or is inside the
repository, `--acct` missing or unknown; 13 a login or a battle of another account (`seen`). `gate` returns 22 with
its reason; it exits nothing.
"""
import argparse
import json
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import accounts as registry  # noqa: E402
from gamelab import paths  # noqa: E402
from tools import accounts, capture_coverage, modes, played  # noqa: E402

EXIT_NONE, EXIT_OTHER = 1, 13
DATA = 22            # `gamelab.macro.DATA`: a data stop of a route
CHILD_SECONDS = 120  # the limit of one `shown` child
DAY = 86400

Seen = namedtuple("Seen", "logins panels battles others")

# One call of the client's rule. `false, reason` for a counter with no row or a Lua error; else the two counts.
RULE = """
(function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('ParamCD') end)
  return function(name, left, stamp, now)
    local rows = ed.getDataTable('ParamCD')
    if not (rows and rows[name]) then
      return false, 'no ParamCD row for counter ' .. tostring(name)
    end
    local keep = ed.getServerTime
    ed.getServerTime = function() return now end
    local ok, shown, most = pcall(function()
      local m = ed.CdManager.GetInstance()
      local cd = {name = name, leftTimes = left, lastRefreshTs = stamp}
      return m:GetCDLeftTimes(cd), m:GetCDMaxTimes(cd)
    end)
    ed.getServerTime = keep
    if not ok then
      return false, tostring(shown)
    end
    return shown, most
  end
end)()
"""


def _when(event):
    return event.ms, event.order


def read(folders, pool, key, mode, uid):
    """`Seen` of the capture folders for the account `uid`: `logins`, the uid of every gate connection's login reply
    or reconnect (`tools.accounts.folder_uids`, `gate_only`), any account's; `panels`, the `tools.played.Panel`s
    whose stream is `uid`'s, in `(ms, order)` order; `battles`, the own `Battle`s of `mode` with that uid, in the same
    order; `others`, the count of own battles of `mode` with another uid."""
    logins = [u for d in folders for u in accounts.folder_uids(d, pool, key, gate_only=True)]
    battles, panels, _ = played.read_events(folders, pool, key, mode)
    return Seen(logins, sorted((p for p in panels if p.uid == uid), key=_when),
                sorted((b for b in battles if b.uid == uid), key=_when), sum(b.uid != uid for b in battles))


def _whole(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == int(x)


def _last_line(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def client_rule():
    """(rule, pack name): `rule(cd, left, stamp, now) -> (shown, maximum)` is the client's own
    `CdManager:GetCDLeftTimes` and `GetCDMaxTimes` on `{name = cd, leftTimes = left, lastRefreshTs = stamp}` with
    the clock at `now`, in one hosted runtime on the hot-update pack (`GAMELAB_WORK_DIR` is set for this process when
    it was unset). `rule` raises ValueError for a counter with no row, a Lua error or an answer that is no whole
    number. Building raises OSError when the pack is not decoded."""
    from tools.mode_smoke import use_hotupdate_pack
    use_hotupdate_pack()
    from gamelab.sim import host
    with modes.quiet():
        lua = host.new_runtime()
        host.load(lua)
        fn = lua.eval(RULE)

    def rule(cd, left, stamp, now):
        try:
            with modes.quiet():
                shown, most = fn(int(cd), int(left), int(stamp), int(now))
        except Exception as e:  # a Lua error outside the guarded call
            raise ValueError(_last_line(str(e)) or type(e).__name__) from None
        if shown is False:
            raise ValueError(_last_line(str(most)) or "the client's rule failed")
        if not (_whole(shown) and _whole(most)):
            raise ValueError("the client's rule returned no whole number")
        return int(shown), int(most)

    return rule, paths.work_dir().name


def _child(argv, seconds):
    done = subprocess.run(argv, cwd=paths.REPO_ROOT, capture_output=True, text=True, timeout=seconds)
    return done.returncode, done.stdout, done.stderr


def client_shown(cd, left, stamp, now, run=_child):
    """(shown, maximum) of one counter by the client's rule, from a child `python -m tools.macro_stream shown` with a
    120 s limit. ValueError with the child's last line when it fails, prints no count, or gives no answer in time.
    `run(argv, seconds) -> (exit code, stdout, stderr)`."""
    argv = [sys.executable, "-m", "tools.macro_stream", "shown", str(int(cd)), str(int(left)), str(int(stamp)),
            str(int(now))]
    try:
        code, out, err = run(argv, CHILD_SECONDS)
    except subprocess.TimeoutExpired:
        raise ValueError(f"the counter child gave no answer in {CHILD_SECONDS} s") from None
    except OSError as e:
        raise ValueError(f"the counter child did not start: {e}") from None
    if code != 0:
        raise ValueError(_last_line(err) or _last_line(out) or f"the counter child ended with exit {code}")
    try:
        doc = json.loads(_last_line(out))
        shown, most = doc["shown"], doc["max"]
    except (ValueError, TypeError, KeyError):
        raise ValueError(f"the counter child printed no count: {_last_line(out)!r}") from None
    if not (_whole(shown) and _whole(most)):
        raise ValueError(f"the counter child printed no count: {_last_line(out)!r}")
    return int(shown), int(most)


def gate(seen, panels_at_start, shown_fn):
    """((22, reason) or None, shown, maximum): may a route spend an attempt now? It stops when `seen` holds no panel
    reply beyond the `panels_at_start` the route began with; when the newest panel reply is not newer, by
    `(ms, order)`, than the newest battle; when that reply names no counter; when
    `shown_fn(name, left, stamp, now)` raises (`now` is the reply's `ms // 1000`); and when the count it gives is
    below 1. `shown` and `maximum` are None unless `shown_fn` answered."""
    if len(seen.panels) <= panels_at_start:
        return (DATA, "no panel reply since the route began"), None, None
    p = max(seen.panels, key=_when)
    if seen.battles and _when(p) <= max(_when(b) for b in seen.battles):
        return (DATA, "no panel reply after the last battle"), None, None
    if not p.name:
        return (DATA, "the newest panel reply names no counter"), None, None
    try:
        shown, most = shown_fn(p.name, p.left, p.stamp, p.ms // 1000)
    except Exception as e:  # any failure of the rule is a stop: the route must not spend on an unknown count
        return (DATA, f"the client's rule gave no count ({_last_line(str(e)) or type(e).__name__})"), None, None
    if shown < 1:
        return (DATA, f"no free attempt left by the client's rule (shown {shown} of {most})"), shown, most
    return None, shown, most


# --- commands ---------------------------------------------------------------------------------------------------------

def _pool_key():
    """(pool, key) as `tools.played`, or an exit code after the reason is printed."""
    try:
        pool, key = played._pool_key()
    except OSError:
        print("no decoded pack in the work folder (python -m tools.decode_pkg)", file=sys.stderr)
        return EXIT_NONE
    if key is None:
        print("no request key in the work folder (keys/request.key)", file=sys.stderr)
        return EXIT_NONE
    return pool, key


def cmd_seen(ap, args, out=print):
    name, uid = accounts.resolve(ap, args.acct)
    for d in args.folders:
        if paths.repo_root_of(d.resolve()) is not None:
            ap.error(f"{d} is inside the repository: captures live in the work folder")
    for d in args.folders:
        if not d.is_dir():
            ap.error(f"{d} is not a directory")
    got = _pool_key()
    if isinstance(got, int):
        return got
    table = registry.load()
    seen = read(args.folders, *got, args.mode, uid)
    code = 0
    strangers = sorted({registry.label(table, u) for u in seen.logins if u != uid})
    if strangers:
        out(f"login in the capture: {', '.join(strangers)}")
        code = EXIT_OTHER
    else:
        out(f"login in the capture: {name if seen.logins else 'none'}")
    out(f"panel replies of {name}: {len(seen.panels)}; battles of mode {args.mode}: {len(seen.battles)}")
    if seen.others:
        out(f"battles of mode {args.mode} of another account: {seen.others}")
        code = EXIT_OTHER
    if seen.panels:
        p = seen.panels[-1]
        head = f"newest panel reply {played._utc(p.ms)}"
        try:
            if not p.name:
                raise ValueError("the reply names no counter")
            shown, most = client_shown(p.name, p.left, p.stamp, p.ms // 1000)
            out(f"{head}: free attempts shown by the client's rule: {shown} of {most} (stored {p.left})")
        except ValueError as e:
            out(f"{head}: no count by the client's rule ({e}; stored {p.left})")
            code = code or EXIT_NONE
    return code


def cmd_check(ap, args, out=print):
    root = capture_coverage.main_work() / "captures" / "streams"
    if not root.is_dir():
        print("no capture folders in the work folder (captures/streams)", file=sys.stderr)
        return EXIT_NONE
    try:
        rule, _pack = client_rule()
    except OSError:
        print("no decoded hot-update pack (python -m tools.decode_pkg)", file=sys.stderr)
        return EXIT_NONE
    got = _pool_key()
    if isinstance(got, int):
        return got
    folders = sorted(p for p in root.iterdir() if p.is_dir())
    total = holding = counted = stored = full = other = 0
    for d in folders:
        _, panels, _ = played.read_events([d], *got, modes.HUNT_MODE)
        holding += bool(panels)
        for p in sorted(panels, key=_when):
            total += 1
            where = f"  {d.name}, {played._utc(p.ms)}"
            try:
                if not p.name:
                    raise ValueError("the reply names no counter")
                shown, most = rule(p.name, p.left, p.stamp, p.ms // 1000)
            except ValueError as e:
                print(f"{where}: no count ({e})", file=sys.stderr)
                continue
            counted += 1
            day = p.ms // 1000 // DAY * DAY
            if p.stamp == day and shown == p.left:
                stored += 1
            elif p.stamp < day and shown == most:
                full += 1
            else:
                other += 1
                print(f"{where}: stamp {(day - p.stamp) / DAY:g} days before the reply's day, stored {p.left}, "
                      f"shown {shown} of {most}", file=sys.stderr)
    out(f"panel replies: {total} in {holding} of {len(folders)} folders; the client's rule gives a count for "
        f"{counted} of {total}; stored count shown: {stored} (stamp of the reply's day); maximum shown: {full} "
        f"(older stamp); other: {other}")
    return 0 if counted == total and not other else EXIT_NONE


def cmd_shown(ap, args, out=print):
    try:
        rule, pack = client_rule()
        shown, most = rule(args.cd, args.left, args.stamp, args.now)
    except Exception as e:  # no pack, a counter with no row, a Lua error: the reason, one line, and exit 1
        print(_last_line(str(e)) or type(e).__name__, file=sys.stderr)
        return EXIT_NONE
    out(json.dumps({"shown": shown, "max": most, "pack": pack}))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m tools.macro_stream", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    seen = sub.add_parser("seen", help="what the capture folders hold for one account, in at most 4 lines")
    seen.add_argument("folders", metavar="FOLDER", nargs="+", type=played._work_arg,
                      help="capture folders with *_dn.bin streams (WORK/captures/streams/<name>, or a peek folder)")
    accounts.add_argument(seen)
    seen.add_argument("--mode", type=int, default=modes.HUNT_MODE, help="the battle mode (default 94, Dream Hunt)")
    seen.set_defaults(fn=cmd_seen)
    check = sub.add_parser("check", help="the client's counter rule over every recorded panel reply")
    check.set_defaults(fn=cmd_check)
    shown = sub.add_parser("shown", help="the count the client shows for one counter (one JSON line)")
    shown.add_argument("cd", metavar="CD", type=int, help="the counter's ParamCD number (battleCD.name)")
    shown.add_argument("left", metavar="LEFT", type=int, help="battleCD.leftTimes")
    shown.add_argument("stamp", metavar="STAMP", type=int, help="battleCD.lastRefreshTs, seconds")
    shown.add_argument("now", metavar="NOW", type=int, help="the time of the reply, seconds")
    shown.set_defaults(fn=cmd_shown)
    for p in (seen, check, shown):
        p.set_defaults(ap=p)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.fn(args.ap, args)


if __name__ == "__main__":
    sys.exit(main())
