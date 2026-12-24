"""Run a long command quietly and print only its tail and its exit code (ENV-4).

Why: agents piped long commands through `| tail` or `| grep`, which hides the command's exit code and prints more
than needed. This runs the command without a shell, writes everything it prints (stdout and stderr together) to a
log under WORK/logs/, and prints a few lines, then `exit C in S s; log: PATH`. It exits with the command's code.

    .venv/bin/python scripts/q.py [--name N] [--keep REGEX] [--tail K] -- CMD [ARG...]

--keep REGEX searches the full text of each line and prints the matching lines (at most 20, then `+K matches not
shown`; only the printed text is shortened) instead of the last K lines (K
defaults to 5). A printed line is cut at 300 characters, and a line rewritten with carriage returns (a progress bar)
shows only its last piece.
Exit codes: the command's own; 127 command not found; 128+n a command killed by signal n; 2 bad use or a log folder
inside the repository (gamelab.paths.ensure_outside_repo). SIGINT, SIGTERM and SIGHUP sent to q.py are passed to the command (SIGKILL to q.py cannot be: it leaves the command running);
the log is kept: the command runs in its own process group, so a Ctrl-C at the terminal reaches it once, through
q.py. The output is streamed to the file and read back line by line, so it is never held in memory.
"""
import collections
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gamelab import paths  # noqa: E402

MAX_KEEP = 20
DEFAULT_TAIL = 5
LINE_CAP = 300
CHUNK = 65536  # a longer line is read as several, so one huge line is not held whole


def parse(argv):
    """Return (opts, cmd) or None on bad use. Options come before the first `--`."""
    if "--" not in argv:
        return None
    i = argv.index("--")
    head, cmd = argv[:i], argv[i + 1:]
    opts = {"name": "q", "keep": None, "tail": DEFAULT_TAIL}
    it = iter(head)
    for a in it:
        try:
            if a == "--name":
                opts["name"] = next(it)
            elif a == "--keep":
                opts["keep"] = next(it)
            elif a == "--tail":
                opts["tail"] = int(next(it))
            else:
                return None
        except (StopIteration, ValueError):
            return None
    if not cmd or opts["tail"] < 0 or not re.fullmatch(r"[\w.-]+", opts["name"]):
        return None
    return opts, cmd


def new_log(logdir, name):
    """Create a log file that did not exist: UTC time to the microsecond, plus a counter on a clash."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    for n in range(1000):
        path = logdir / f"{name}-{stamp}{'' if n == 0 else f'-{n}'}.log"
        try:
            return path, open(path, "xb")
        except FileExistsError:
            continue
    raise OSError("no free log name")


def clean(text):
    """One output line as a terminal would show it: the last piece after carriage returns, cut at LINE_CAP."""
    pieces = [p for p in text.rstrip("\n").split("\r") if p]
    text = pieces[-1] if pieces else ""
    return text if len(text) <= LINE_CAP else text[:LINE_CAP - 3] + "..."


def lines_of(path, show=True):
    with open(path, "rb") as f:
        while True:
            chunk = f.readline(CHUNK)
            if not chunk:
                return
            text = chunk.decode("utf-8", errors="replace")
            yield clean(text) if show else text.rstrip("\r\n")


def summary(path, keep, tail):
    """The lines to print: the first MAX_KEEP matching `keep` and a count of the rest, else the last `tail`."""
    if keep is not None:
        rx = re.compile(keep)
        out, dropped = [], 0
        for line in lines_of(path, show=False):  # search the full text, shorten only what is printed
            if rx.search(line):
                if len(out) < MAX_KEEP:
                    out.append(clean(line))
                else:
                    dropped += 1
        return out + ([f"+{dropped} matches not shown"] if dropped else [])
    if tail == 0:
        return []
    return list(collections.deque(lines_of(path), maxlen=tail))


def code_of(returncode):
    return 128 - returncode if returncode < 0 else returncode


def main(argv, logdir=None, out=None):
    out = out or sys.stdout
    parsed = parse(argv[1:])
    if parsed is None:
        print("usage: q.py [--name N] [--keep REGEX] [--tail K] -- CMD [ARG...]", file=out)
        return 2
    opts, cmd = parsed
    if opts["keep"] is not None:
        try:
            re.compile(opts["keep"])
        except re.error as e:
            print(f"bad --keep regex: {e}", file=out)
            return 2
    try:
        logdir = paths.ensure_outside_repo(logdir if logdir is not None else paths.work_dir("logs"))
    except paths.InsideRepoError as e:
        print(str(e), file=out)
        return 2
    logdir.mkdir(parents=True, exist_ok=True)
    path, log = new_log(logdir, opts["name"])
    start = time.monotonic()
    proc = None
    old = {}
    try:
        try:
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    process_group=0)
        except OSError as e:
            log.write(f"{cmd[0]}: {e}\n".encode())
            code = 127
        else:
            def forward(signum, _frame):
                try:
                    os.killpg(proc.pid, signum)  # the command's own group: it and what it started, once
                except (ProcessLookupError, PermissionError):  # the command has ended (macOS: PermissionError)
                    pass
            for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                old[s] = signal.signal(s, forward)
            code = code_of(proc.wait())
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        log.close()
    for line in summary(path, opts["keep"], opts["tail"]):
        print(line, file=out)
    print(f"exit {code} in {time.monotonic() - start:.1f} s; log: {path}", file=out)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
