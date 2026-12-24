"""Fetch queue: a batch of fetches as one command, each a child of an existing fetch tool (ENV-4 part 2, step P2-6).

    .venv/bin/python -m tools.fetch_queue plan QUEUE
    .venv/bin/python -m tools.fetch_queue run QUEUE (--live | --to 127.0.0.1:PORT) [--pause 120] [--retry-wait S] [--fresh]

Why: a session that fetched several lists in a row typed one `tools.fetch_records` or `tools.modes fetch` command after
the other, waited between them by hand and lost its place when one stopped. This runs the lines of a queue file in
order, keeps what is done in a state file and stops at the first failure.

**It sends nothing itself.** It builds no request: every item is a child process of `tools.fetch_records plan|run` or
`tools.modes fetch plan|run`, which build each request with the client's own code path. `plan` children touch no
network (READ IN CODE: both tools' docstrings). Each `--live` child takes its account's live guard itself
(`tools.accounts.live_guard`: the lock and the client check, exit 14 when refused). **A `--live` run needs the
maintainer's say-so for the queue file and for the options, `--retry-wait` included**: a queue file is a proposal of
queued runs, and `plan` prints its size. Tests never start a child.

The queue file is a text file outside the repository. Blank lines and lines starting with `#` are skipped. A line is

    NAME | tools.fetch_records ARGS...
    NAME | tools.modes fetch ARGS...

split at the first `|`; the right side is split as a shell would (`shlex.split`), so a later `|` or a quoted space stays
in ARGS. NAME matches `[A-Za-z0-9][A-Za-z0-9_.-]{0,39}` and is unique in the file. ARGS do not start with `plan` or
`run`, hold no `--live` and no `--to` (also not `--to=...`), hold no help word (below), and hold `--acct NAME` (or
`--acct=NAME`) exactly once.
The command adds `plan` or `run` and the destination itself, so the plan form and the run form of a line cannot
differ. No other module is accepted: `tools.arena fetch` has a manual precondition and its own state stops (READ IN
CODE: `tools/arena.py` docstring). Any other line is exit 2 with its line number, before any child starts.
An abbreviated `--live` or `--to` in a line (`--liv`, `--t`: the children's argparse accepts them) is not refused here.
It can only make a child exit 2 or be overridden by the queue's own flag, which comes last, so the queue stops on it
and no run turns live or leaves loopback through it (READ IN CODE: `tools/fetch_records.py` `build_parser`,
`tools/modes.py` `validate_fetch`).
A help word is `--help`, one of its abbreviations `--h`, `--he`, `--hel`, or any word that starts with `-h` (`-h`,
`-hx`). A child given one prints its help and exits 0, so a `run` would mark the item done with nothing fetched
(MEASURED on the parser of `tools.fetch_records` and on one shaped like the `fetch` parser of `tools.modes`, Python
3.12.16: each of these words exits 0). Neither child parser has another option that starts with `--h`, or a short
option besides `-h` (READ IN CODE: `tools/fetch_records.py` `build_parser`, `tools/modes.py` `main`,
`tools/accounts.py` `add_argument`), so these words can mean nothing else. Every ARGS word is compared, wherever it
stands: the quotes are gone after `shlex.split`, so a quoted value cannot be told from an option word, and no child
takes such a word as a value (MEASURED: `--group -h` and `-- -h` exit 2). A value inside a word (`--acct=-h`) is not
refused, and neither is `--help=x`: both make the child exit 2, and the queue stops on it.

A child is `[sys.executable, "-m", MODULE, ("fetch",) "plan" | "run", *ARGS]`, for `run` followed by `--live` or
`--to ADDR`, with the repository root as its directory and the caller's environment. Its output (stdout and stderr)
goes to `WORK/logs/fetch-queue-<UTC>-<NAME>.log`, after a line that holds its command; `<UTC>` is the start of this
command, and a retry is appended to the same file.

`plan` runs every item's plan form and reads its request bound: the first `request upper bound: N`, else the first
`requests: N` or `requests: at most N` (the three forms the two tools print: `tools/fetch_records.py` `main`,
`tools/modes.py` `fetch_named` and `fetch_plan`). All read: one line, `items: N, request bound: R` (R the sum), exit 0.
A child that exits non-zero or prints no bound gets one line with its log, then `items: N, planned: K`, exit 1.
`plan` reads and writes no state file.

`run` takes the items in order and prints one line per item:
- `NAME: done earlier` when the state file holds the item as done by a run of the same kind with the same module and
  ARGS;
- `NAME: exit 0 in S s; <the child's last line, cut at 200 characters>`, and the item is marked done;
- on exit 5 (disconnect) or 8 (reply timeout), only when `--retry-wait S` is given and the item was not retried yet:
  `NAME: exit C; retry in S s`, the wait, one more run. There is no retry without the option (`tools.fetch_records`:
  "no retry" per stop rule);
- any other non-zero exit, or a second failure: `NAME: exit C; queue stopped, K of N done; log: PATH`, and the command
  exits with C.
It waits `--pause` seconds (default 120) between two items that each ran a child. The last line is
`queue: K of N done`.

State: `QUEUE.state.json` beside the queue file, rewritten through a temporary file and `os.replace` after each
finished item. A done mark is kept per kind of run, `live` or `to` (the address of a `--to` run is not compared): a
rehearsal against a local server never hides an item from the live run (`tools/fetch_records.py` has the same rule
for its rows), and never makes a finished live item fetch again. A `--to` run never changes or removes a `live` mark,
and the reverse. `--fresh` ignores the marks of its own kind and keeps the other kind's. A state file that cannot be
read is exit 2 without `--fresh` (it is never guessed).
Ctrl-C: the running child gets SIGINT, the command waits for it and exits 130; the state file is as it was after the
last finished item.

Exit codes: 0 all done; 1 a plan that could not be read; 2 usage or a bad queue (a path inside the repository, a
missing file, no item, a bad line, both or neither of `--live` and `--to`, a `--to` that is not `127.0.0.1:PORT`,
`--pause` or `--retry-wait` negative or not finite, an unreadable state file); 130 interrupted; else the failed
child's code (128 + N for a child ended by signal N).
"""
import argparse
import json
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import paths  # noqa: E402

MODULES = {"tools.fetch_records": (), "tools.modes": ("fetch",)}   # module -> the words before plan|run
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
TO_RE = re.compile(r"127\.0\.0\.1:([0-9]{1,5})")
BOUND_RES = (re.compile(r"\brequest upper bound: ([0-9]+)"), re.compile(r"\brequests: (?:at most )?([0-9]+)"))
RETRY_CODES = (5, 8)   # tools.fetch_records stop rules: disconnect, reply timeout
KINDS = ("live", "to")
HELP_WORDS = ("--h", "--he", "--hel", "--help")   # beside every word that starts with `-h`
LAST_LINE_MAX = 200
EXIT_PLAN, EXIT_USAGE, EXIT_INTERRUPTED = 1, 2, 130

Item = namedtuple("Item", "name module args")


class QueueError(ValueError):
    """A queue or state file this command refuses; the message says why."""


# --- the queue file -------------------------------------------------------------------------------------------------

def parse_line(line):
    """The Item of one queue line; QueueError says what is wrong with it."""
    name, bar, right = line.partition("|")
    if not bar:
        raise QueueError("no `|` between the name and the command")
    name = name.strip()
    if not NAME_RE.fullmatch(name):
        raise QueueError("the name must match [A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
    try:
        words = shlex.split(right)
    except ValueError as e:
        raise QueueError(f"the command cannot be split ({e})") from None
    module = words[0] if words else ""
    lead = MODULES.get(module)
    if lead is None or tuple(words[1:1 + len(lead)]) != lead:
        raise QueueError("the command must be `tools.fetch_records ARGS...` or `tools.modes fetch ARGS...`")
    args = words[1 + len(lead):]
    if args and args[0] in ("plan", "run"):
        raise QueueError(f"leave out `{args[0]}`: the queue command adds it")
    for a in args:
        if a in ("--live", "--to") or a.startswith("--to="):
            raise QueueError(f"leave out `{a.split('=')[0]}`: the queue command adds the destination")
        if a in HELP_WORDS or (a.startswith("-h") and not a.startswith("--")):
            raise QueueError(f"leave out `{a}`: the child would print its help and exit 0, with nothing fetched")
    accts = [i for i, a in enumerate(args) if a == "--acct" or a.startswith("--acct=")]
    if len(accts) != 1:
        raise QueueError(f"`--acct NAME` must be given exactly once (found {len(accts)})")
    i = accts[0]
    if args[i] == "--acct=" or (args[i] == "--acct" and i + 1 == len(args)):
        raise QueueError("`--acct` has no name")
    return Item(name, module, tuple(args))


def parse_queue(text):
    """(items, problems): the Items of a queue file's text in order, and `line N: why` for every line refused."""
    items, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            item = parse_line(line)
            if item.name in seen:
                raise QueueError(f"the name `{item.name}` is used twice")
        except QueueError as e:
            problems.append(f"line {n}: {e}")
            continue
        seen.add(item.name)
        items.append(item)
    return items, problems


def read_queue(arg):
    """(resolved path, items) of the queue file `arg`; QueueError for a path inside the repository, a missing or
    unreadable file, a bad line (every one named) or no item."""
    path = Path(arg).expanduser().resolve()
    if paths.repo_root_of(path) is not None:
        raise QueueError(f"the queue file {path} is inside the repository: keep it in the work folder")
    if not path.is_file():
        raise QueueError(f"no queue file {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise QueueError(f"cannot read {path}: {type(e).__name__}") from None
    items, problems = parse_queue(text)
    if problems:
        raise QueueError("\n".join(f"{path.name}: {p}" for p in problems))
    if not items:
        raise QueueError(f"{path.name} holds no item")
    return path, items


# --- children -------------------------------------------------------------------------------------------------------

def child_argv(item, form, dest=()):
    """The child's command line: `form` is `plan` or `run`, `dest` the destination words of a run."""
    return [sys.executable, "-m", item.module, *MODULES[item.module], form, *item.args, *dest]


def run_child(argv, log, popen=subprocess.Popen):
    """Run one child to its end: (exit code, output text). Its stdout and stderr are appended to `log` after one line
    holding the command. On Ctrl-C the child gets SIGINT if it still runs (a terminal has usually sent it one
    already), is waited for, and the KeyboardInterrupt goes up. A child ended by signal N gives 128 + N."""
    with open(log, "ab") as f:
        f.write(("$ " + shlex.join(["python", *argv[1:]]) + "\n").encode("utf-8"))
        f.flush()
        start = f.tell()
        proc = popen(argv, cwd=str(paths.REPO_ROOT), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        try:
            code = proc.wait()
        except KeyboardInterrupt:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            proc.wait()
            raise
    with open(log, "rb") as f:
        f.seek(start)
        text = f.read().decode("utf-8", errors="replace")
    return (code if code >= 0 else 128 - code), text


def bound(text):
    """The request bound a plan child printed, or None: the first `request upper bound: N`, else the first
    `requests: N` or `requests: at most N`."""
    for rx in BOUND_RES:
        m = rx.search(text)
        if m:
            return int(m.group(1))
    return None


def last_line(text):
    """The last line of a child's output that is not blank, cut at LAST_LINE_MAX characters."""
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    return lines[-1][:LAST_LINE_MAX] if lines else "(no output)"


# --- the state file -------------------------------------------------------------------------------------------------

def entry(item):
    """The done mark of an item: what must be equal for `done earlier`."""
    return {"module": item.module, "args": list(item.args)}


def read_state(path):
    """{kind: {name: mark}} of the state file, both KINDS present; empty marks when there is no file. QueueError when
    it cannot be read."""
    state = {k: {} for k in KINDS}
    if not path.exists():
        return state
    try:
        done = json.loads(path.read_text(encoding="utf-8"))["done"]
        for k in KINDS:
            marks = done.get(k, {})
            if not isinstance(marks, dict):
                raise TypeError(k)
            state[k] = marks
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise QueueError(f"cannot read the state file {path} ({type(e).__name__}); --fresh ignores it") from None
    return state


def write_state(path, state):
    paths.ensure_outside_repo(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"done": state}, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


# --- the two commands -----------------------------------------------------------------------------------------------

def plan(items, log_of, run_child, out):
    """Run every item's plan form; the exit code."""
    total = planned = 0
    for item in items:
        log = log_of(item)
        code, text = run_child(child_argv(item, "plan"), log)
        n = bound(text) if code == 0 else None
        if code != 0:
            out(f"{item.name}: exit {code}; log: {log}")
        elif n is None:
            out(f"{item.name}: no request bound in the output; log: {log}")
        else:
            total += n
            planned += 1
    if planned < len(items):
        out(f"items: {len(items)}, planned: {planned}")
        return EXIT_PLAN
    out(f"items: {len(items)}, request bound: {total}")
    return 0


def run(items, dest, state_path, state, pause, retry_wait, log_of, run_child, sleep, clock, out):
    """Run the items in order; the exit code. `state` is the state read; only the marks of this run's kind (`live` for
    `--live`, `to` for `--to`) are read and changed, and the whole of it is rewritten to `state_path` after each item
    that finished."""
    done = state["live" if dest == ("--live",) else "to"]
    count, ran, code = 0, False, 0
    try:
        for item in items:
            if done.get(item.name) == entry(item):
                out(f"{item.name}: done earlier")
                count += 1
                continue
            if ran and pause > 0:
                sleep(pause)
            ran = True
            log, argv, retried = log_of(item), child_argv(item, "run", dest), False
            while True:
                start = clock()
                code, text = run_child(argv, log)
                secs = clock() - start
                if code in RETRY_CODES and retry_wait is not None and not retried:
                    out(f"{item.name}: exit {code}; retry in {retry_wait:g} s")
                    sleep(retry_wait)
                    retried = True
                    continue
                break
            if code != 0:
                out(f"{item.name}: exit {code}; queue stopped, {count} of {len(items)} done; log: {log}")
                break
            out(f"{item.name}: exit 0 in {secs:.0f} s; {last_line(text)}")
            done[item.name] = entry(item)
            write_state(state_path, state)
            count += 1
    except KeyboardInterrupt:
        code = EXIT_INTERRUPTED
    out(f"queue: {count} of {len(items)} done")
    return code


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("plan", help="run every item's plan form and add up the request bounds (no network)")
    pp.add_argument("queue", help="the queue file, outside the repository")
    rp = sub.add_parser("run", help="run the items in order (the maintainer's decision for --live)")
    rp.add_argument("queue", help="the queue file, outside the repository")
    rp.add_argument("--live", action="store_true", help="the official server (the maintainer's decision)")
    rp.add_argument("--to", metavar="127.0.0.1:PORT", help="a server on this machine")
    rp.add_argument("--pause", type=float, default=120.0, metavar="S",
                    help="seconds between two items that each ran a child (default 120)")
    rp.add_argument("--retry-wait", type=float, default=None, metavar="S",
                    help="after exit 5 or 8, wait S seconds and run the item once more (default: no retry)")
    rp.add_argument("--fresh", action="store_true", help="ignore the done marks of this kind of run: run every item")
    return ap


def validate(ap, args):
    """Exit 2 for a bad `run` option; the destination words for the children (none for `plan`)."""
    if args.cmd == "plan":
        return ()
    if args.live and args.to:
        ap.error("--live and --to exclude each other")
    if not args.live and not args.to:
        ap.error("give --to 127.0.0.1:PORT or --live")
    for flag, v in (("--pause", args.pause), ("--retry-wait", args.retry_wait)):
        if v is not None and not (math.isfinite(v) and v >= 0):
            ap.error(f"{flag} must be a finite number of seconds, 0 or more")
    if args.live:
        return ("--live",)
    m = TO_RE.fullmatch(args.to)
    if not m or not 0 < int(m.group(1)) < 65536:
        ap.error("--to takes only 127.0.0.1:PORT; use --live for the official server")
    return ("--to", args.to)


def main(argv=None, *, run_child=run_child, sleep=time.sleep, clock=time.monotonic, now=None, out=print):
    ap = build_parser()
    args = ap.parse_args(argv)
    dest = validate(ap, args)
    try:
        queue, items = read_queue(args.queue)
        state_path = queue.with_name(queue.name + ".state.json")
        state = None
        if args.cmd == "run":
            try:
                state = read_state(state_path)
            except QueueError:
                if not args.fresh:
                    raise
                state = {k: {} for k in KINDS}
            if args.fresh:
                state["live" if args.live else "to"] = {}
        logs = paths.work_dir("logs")
    except (QueueError, paths.InsideRepoError) as e:
        print(e, file=sys.stderr)
        return EXIT_USAGE
    logs.mkdir(parents=True, exist_ok=True)
    stamp = (now() if now else datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")

    def log_of(item):
        return logs / f"fetch-queue-{stamp}-{item.name}.log"

    if args.cmd == "plan":
        try:
            return plan(items, log_of, run_child, out)
        except KeyboardInterrupt:
            return EXIT_INTERRUPTED
    return run(items, dest, state_path, state, args.pause, args.retry_wait, log_of, run_child, sleep, clock, out)


if __name__ == "__main__":
    sys.exit(main())
