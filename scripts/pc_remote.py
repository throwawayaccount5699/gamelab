"""The PC's half of scripts/pc.py: one file, standard library only, that runs inside the PC's WSL distro (ENV-8).

Why: the run-only PC has no session of its own, so the Mac asks it for facts and hands it work over SSH. pc.py
installs this file as `<root>/staging/helper-<sha12>.py` and starts it once per call; the root is found from the
file's own place, so no path travels on a command line.

The protocol. Standard input: one JSON line `{"verb": V, "args": {...}, "bytes": N, "sha256": H}`, then N bytes as
base64 lines. Standard output: one line `@@pc ` + JSON (ASCII), then a download as base64 lines. The JSON is
`{"ok": true, "data": {...}, "bytes": N, "sha256": H}`, or `{"ok": false, "error": E, "traceback": T}`, with
`"refused": CODE` when a rule said no and not a failure: pc.py exits with that code instead of 3.

Code. The clone is `<root>/afk-simulator`; each run has a tree of its own in it, `.claude/worktrees/run-<name>`. Any
other worktree there belongs to somebody else: nothing here lists, prunes or removes it.

Inputs. `manifest()` describes the files of a scope the same way on both sides. A path is always relative to the
folder that holds afk-work (the root on the PC). What allowed() refuses is in no manifest and is never written: login
keys, the store, the folders with private notes, whatever pattern asks for them.

Runs. `runs/<name>/` holds the ticket, a copy of this file, `before.json.gz` (the work folders when the run began) and
per attempt a log and a record. `python3 pc_remote.py run NAME N` is the runner of one attempt: one process group,
whose leader writes the record. An attempt's lock file is taken once, by its runner or by the stop that came first,
so an attempt begins at most once. A record that is queued and has no `pid` is a reserved attempt: `resume` has
answered, and no runner has shown up yet.

Results. Everything a run wrote falls into the first class of CLASSES that names it. `pack` puts what goes back into
one archive, `chunk` serves it in pieces, `shipped` ends the run: its tree and the archive go, and a file `fetched`
in its folder says so (with the word `dropped` when nobody wanted the results: `drop` moves them to the trash).

The cross-check. When the ticket of a search has `cross` and its module ended with exit 0, the runner plays that many of
the run's battles again in a new process, from a scratch store in the run's folder (cross_check()). It has to happen here
and before the end, because `shipped` removes the run tree. The verb `cross` tells what came out.

The second pass. When the ticket of a search has `twice` and its module ended with exit 0, the runner moves the results of
the run aside, runs the same command again with that many workers and compares every field (second_pass()). It is for a
module that logs no battles. The verb `twice` tells what came out.

Login tokens. `sweep` looks for capture streams that a token may be in: the Mac tells the sha256 of its full files. It
only reads, and follows no link.

Tests (`pc.py test`). The verbs `t_*` run with this file installed in a second root, which has a clone and no work folder
(tests_only()), so nothing they do can touch a run. mark_tests() makes that root before this file is installed there, and
a folder without its mark is left alone. There, `trees/<key>.lock` belongs to one worktree of the Mac and
`slots/` holds one file for each of test_slots() processes; both are held with flock, which ends with its holder. t_run() works
while its caller waits: it writes a line break each second, so that a cut connection
shows, and then ends the tests, those processes too that a test put in a session of their own: they are known by the
TMPDIR of the call.

The cap (`pc.py threads`). `staging/threads` holds how many processors our processes may use, and
`staging/capped-python`, which the Mac's config names as `wsl_python`, starts every python of ours on the first so many
(CPU affinity, which children inherit). So the cap holds whatever pc.py or helper starts a run. threads() moves the
processes that are there already, and answer() refuses a call that runs on more.

One writer at a time. The verbs marked `alone` hold the lock of `staging/pc.lock` from their first check to their last
write, so that what one of them found (no run, inputs in step) still holds when it writes.

POSIX only, ASCII only, Python 3.11 to 3.13. The tests run it on Linux and macOS, so what is read from /proc has a
fallback or is reported as unknown (null).
"""
import base64
import contextlib
import fcntl
import fnmatch
import functools
import gzip
import hashlib
import io
import json
import os
import platform
import posixpath
import re
import shlex
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time
import traceback
from pathlib import Path

MARK = "@@pc "
FOLDERS = ("runs", "staging", "trash")
SPOOL_ONLY = "afk-work/history/SPOOL_ONLY"
CLONE = "afk-simulator"
NAME = r"[a-z0-9][a-z0-9-]{2,40}"
NOT_COMPARABLE = "not comparable"
HOT = "afk-work-hotupdate"
WORK_FOLDERS = ("afk-work", HOT)
KEY_NAMES = ("request.key", "*.uid")  # all that a keys folder may give: a simulation reads them, no login uses them
NEVER_FOLDERS = ("env7", "pc-sync", "pc-runs", "snapshot")  # directly under a work folder; snapshot: other players' data
NEW = ".pc-new-"  # a file on its way into its place
# compared in lower case
NEVER_NAMES = ("*.key", "*.password", "*.email", "accounts.json", "account-values*", "account-seeds*", "personal.list*",
               "personal.candidates*", "pc.json", "*.db", "*.db-*", ".ds_store", NEW + "*",
               "*.pcap", "*.pcapng")  # the captures as recorded, with their login tokens
IMPORTS = "import lupa, lz4, cryptography, google.protobuf"

# Runs in a tree with the tree's own python. The pack is only comparable once the hot-update pack is chosen the way
# the tools choose it, and an empty pack hash means that there is no pack.
DIGESTS = """
import importlib, json
def ask(module, name):
    try:
        f = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError):
        return False, None
    return True, f()
chosen, _ = ask("tools.mode_smoke", "use_hotupdate_pack")
out = {"code": ask("tools.stage_pngs", "code_digest")[1], "engine": ask("tools.history", "engine_digest")[1],
       "pack": ask("tools.lineup", "pack_hash")[1] if chosen else None}
print("\\n" + json.dumps(out))
"""

PACK = "import json\nfrom tools import lineup\nprint('\\n' + json.dumps(lineup.pack_hash()))\n"


# With `start --audit`: a sitecustomize.py that notes each file of the work folders that the run opens to read. One
# output file per process, because workers are forked.
AUDIT = """
import os, sys
OUT = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(OUT)))
WORK = tuple(os.path.join(ROOT, w) + os.sep for w in ("afk-work", "afk-work-hotupdate"))
seen = set()
def note(event, args):
    if event != "open" or not isinstance(args[0], (str, bytes)) or args[0] in seen or (args[2] or 0) & 3:
        return
    path = os.path.abspath(os.fsdecode(args[0]))
    if path.startswith(WORK):
        seen.add(args[0])
        with open(os.path.join(OUT, f"opened-{os.getpid()}.txt"), "a", encoding="utf-8", errors="surrogateescape") as f:
            f.write(os.path.relpath(path, ROOT) + "\\n")
sys.addaudithook(note)
"""
# What happens to a file that a run wrote; the first match wins, and `adopt` has the patterns of the ticket. spool:
# comes with `pc.py spool`; local: belongs to this machine, not counted; never: must not leave it, named; adopt: goes
# to the same place on the Mac; held: comes back, but not into the Mac's work folders.
CLASSES = (
    ("spool", ("afk-work/history/spool/*.jsonl",)),
    ("local", ("**/run_cost/**", "**/logs/**", "**/*.lock", "**/__pycache__/**", "**/.pytest_cache/**", SPOOL_ONLY,
               "afk-work/history/outbox-*/**", "**/share/**/index.json")),  # the index says what this machine drew
    ("never", ("**/keys/**", "**/*.db", "**/*.db-wal", "**/*.db-shm")),
    ("adopt", None),
    ("held", ("**",)))
RUN_FILE = r"run/(attempt-\d+\.log|junit\.xml)"  # the members of an archive that are not files of the work folders
CHUNK = 4 * 1000 * 1000
OUTSIDE = 200  # names of files that a run read outside its scope
SETTLED = 2  # seconds that a file must be unchanged before live() sends it
SWEPT = 200  # names of each kind that sweep() tells
ARCHIVES = (".tar", ".tgz", ".gz", ".zip", ".7z", ".rar", ".xz", ".txz", ".bz2", ".tbz2", ".zst", ".tzst", ".lz4", ".wim",
            ".vhd", ".vhdx")  # sweep() does not look into them
CAPTURES = re.compile(r"\.pcap|\.cap$")  # in a name in lower case: as recorded, with every login token
LOCK_WAIT = 30  # seconds that a writer waits for the one before it
GRACE = 10  # seconds between SIGINT, SIGTERM and SIGKILL
SET_BACK = 60  # seconds: a stamp that is less than this ahead of the clock was made before the clock was set back
CAP, WRAPPER = "staging/threads", "staging/capped-python"
# Its two values: the file of the number, and the python that ran `threads`, which is the one that the Mac's config named
# before the wrapper. Reads the number at every start; without one (or with 0) python runs on every processor.
CAPPED = """#!/bin/sh
n=$(cat %s 2>/dev/null)
case "$n" in ''|*[!0-9]*|0) exec %s "$@";; esac
exec taskset -c 0-$((n-1)) %s "$@"
"""
PASSES = 20  # of one walk over the processes, each over what the one before could not see
LATER = 2  # seconds after which threads() looks again: a call that read the old number may still have been starting
UNUSED = 7 * 86400  # seconds after which the tree of a worktree that tests no more is removed
TREE_KEY = r"[0-9a-f]{12}"
TESTS_MARK = "TESTS_ROOT"  # in a tests root: no other folder is one, and nothing is changed there
LOG_MOST = 20 * 1000 * 1000  # bytes of the end of a test log that go to the Mac
# The two compile lines of scripts/pr_gate.py, made by its own functions in the tree under test.
COMPILE = """
import sys
from scripts import pr_gate as gate
good = []
for part in (lambda: gate.step("compileall", [gate.PY, "-m", "compileall", "-q", *gate.SOURCES]), gate.compile_oldest):
    ok, line = part()
    print(line, flush=True)
    good.append(ok)
sys.exit(not all(good))
"""

# Shows folders to a command, and to all that it starts, read-only at VIEW/<name>: the kernel refuses each write there,
# whatever program makes it, and no other process sees the mounts. Arguments: VIEW, which must be new, the folders, `--`,
# the command. VIEW itself is read-only too, and cannot be renamed. It needs no root, and refuses it: a user namespace
# that maps the user to itself allows the mounts, and the rights that come with it end when the command starts, but for
# root they would not. A failure is one line that names the step and exit 97, without the command and without VIEW.
# It guards VIEW and the paths below it only: the folders stay writable under their own paths, for a link in them too,
# and a folder above VIEW can be renamed.
VIEW = """
import ctypes, errno, os, re, signal, sys
NEWNS, NEWUSER = 0x20000, 0x10000000
RDONLY, REMOUNT, BIND, REC, PRIVATE = 1, 32, 4096, 16384, 1 << 18
DETACH = 2
KEPT = 2 | 4 | 8  # nosuid, nodev, noexec: the same bits in statvfs and mount; a remount may not drop them
view, *rest = sys.argv[1:]
cut = rest.index("--")
folders, command = rest[:cut], rest[cut + 1:]
step, made = "platform", []
def call(name, *args):
    if getattr(libc, name)(*args):
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
def mount(source, target, flags):
    call("mount", source and os.fsencode(source), os.fsencode(target), None, ctypes.c_ulong(flags), None)
def write(path, text):
    with open(path, "w") as f:
        f.write(text)
def seal(place):
    global step
    step = f"read-only {place}"
    mount(None, place, REMOUNT | BIND | RDONLY | os.statvfs(place).f_flag & KEPT)
    step = f"check {place}"
    if not os.statvfs(place).f_flag & RDONLY:  # asked first, so that the write below cannot reach the folder
        raise OSError("the mount is not read-only")
    probe = os.path.join(place, f".pc-view-{os.getpid()}")
    try:
        os.close(os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError as e:
        if e.errno != errno.EROFS:
            raise
    else:
        os.unlink(probe)
        raise OSError("a write went through")
def undo():  # only what this call made, and only empty folders: a mount that is still there makes rmdir fail
    for act, *args in ([call, "umount2", os.fsencode(view), DETACH], *([os.rmdir, f] for f in reversed(made))):
        try:
            act(*args)
        except OSError:
            pass
try:
    if sys.platform != "linux":
        raise OSError("only Linux has mount namespaces")
    step = "user"
    if 0 in (os.getuid(), os.geteuid()):
        raise OSError("root could make the folders writable again")
    step = "folders"
    with open("/proc/self/mountinfo", "rb") as f:
        mounts = [re.sub(rb"\\\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), line.split()[4]) for line in f]
    folders = [f for f in folders if os.path.lexists(f)]
    if not folders:
        raise OSError("none of them exists")
    for folder in folders:
        if os.path.islink(folder):
            raise OSError(f"{folder} is a link")
        below = os.fsencode(os.path.realpath(folder)) + b"/"
        if any(m.startswith(below) for m in mounts):
            raise OSError(f"{folder} holds a mount")
    libc, uid, gid = ctypes.CDLL(None, use_errno=True), os.geteuid(), os.getegid()
    step = "view folder"
    os.mkdir(view)
    made.append(view)
    step = "unshare"
    call("unshare", NEWUSER | NEWNS)
    step = "id maps"
    write("/proc/self/setgroups", "deny")
    write("/proc/self/uid_map", f"{uid} {uid} 1")
    write("/proc/self/gid_map", f"{gid} {gid} 1")
    step = "private mounts"
    mount(None, "/", REC | PRIVATE)
    step = "bind the view folder"
    mount(view, view, BIND)
    for folder in folders:
        place = os.path.join(view, os.path.basename(folder))
        step = f"bind {folder}"
        os.mkdir(place)
        made.append(place)
        mount(folder, place, BIND)
        seal(place)
    seal(view)
    step = "command"
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # by this Python, and the command would inherit it
        signal.signal(ignored, signal.SIG_DFL)
    os.execvp(command[0], command)
except Exception as e:
    if made:
        undo()
    print(f"view: {step}: {e}", file=sys.stderr)
    sys.exit(97)
"""


class Refused(Exception):
    """A rule said no: one line for the user, the detail for the log, and pc.py's exit code."""

    def __init__(self, line, detail="", code=6):
        super().__init__(line)
        self.detail, self.code = detail, code


def pid_start(pid):
    """When process `pid` started, as text that is only compared; None if there is no such process, or only its
    exit code is left (a zombie)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            fields = f.read().rpartition(")")[2].split()  # from field 3 on; the name in field 2 may hold spaces
            return None if fields[0] == "Z" else fields[19]
    except FileNotFoundError:
        if os.path.isdir("/proc/self"):
            return None
    p = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(int(pid))], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    state, _, start = p.stdout.strip().partition(" ")
    return None if state.startswith("Z") else start.strip() or None


def last_attempt_number(folder):
    return max((int(m[1]) for p in folder.iterdir() if (m := re.fullmatch(r"attempt-(\d+)\.json", p.name))), default=0)


def process_number(pid):
    """`pid`, for a signal. killpg(1, s) is kill(-1) on Linux and ends every process of the user, so a damaged record must
    never reach it: ValueError for 1 or lower, or no number."""
    if type(pid) is not int or pid <= 1:  # True is an int, and it is 1
        raise ValueError(f"a damaged record names process {pid!r}: no signal is sent to it")
    return pid


def read_record(file):
    """What the record of an attempt holds; ValueError when it is no JSON, or is nested too deeply to be read."""
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except RecursionError as e:
        raise ValueError("nested too deeply") from e  # short: a printed line is cut, and the advice stands behind this


def last_attempt(folder):
    """(number, record) of the run's last attempt that has a record; (0, {}) before the first."""
    n = last_attempt_number(folder)
    return n, read_record(folder / f"attempt-{n}.json") if n else {}


def sound_record(folder, n):
    """The record of attempt `n`; ValueError when it does not say which process the attempt is, how it ended or when."""
    record = read_record(folder / f"attempt-{n}.json")
    if not isinstance(record, dict) or record.get("state") not in (None, "queued", "stopped", "died") \
            or type(record.get("exit", 0)) is not int:
        raise ValueError("not a record")
    if "pid" in record:
        process_number(record["pid"])
        if not isinstance(record.get("start"), str):
            raise ValueError("a process without its start")
    elif "state" not in record:
        raise ValueError("neither a process nor a state")
    if not all(type(record.get(k, 0)) in (int, float) and 0 <= record.get(k, 0) < 1e11 for k in ("began", "ended")):  # nor NaN
        raise ValueError("a time that is none")
    return record


def sound_attempt(folder):
    """last_attempt(), or ValueError when its record is not sound."""
    n = last_attempt_number(folder)
    return n, sound_record(folder, n) if n else {}


def last_run(folder):
    """The record of the last attempt that really ran: the highest number whose record has `began`. None: the run
    never ran, so it owns no file."""
    for n in range(last_attempt(folder)[0], 0, -1):
        file = folder / f"attempt-{n}.json"
        record = read_record(file) if file.is_file() else {}
        if "began" in record:
            return record
    return None


def reserved(record):
    """Whether `resume` wrote this record, for a runner that has not written its own yet."""
    return record.get("state") == "queued" and "pid" not in record


def run_state(folder):
    """The state of one run from its last `attempt-N.json`: queued (also when there is none yet), running, ended,
    died (no exit code and no such process) or stopped."""
    n, record = last_attempt(folder)
    if not n or reserved(record):
        return "queued"
    if record.get("state") in ("stopped", "died"):
        return record["state"]
    if record.get("exit") is not None:
        return "ended"
    start = pid_start(record["pid"])
    alive = start is not None and start == record["start"]
    return record.get("state", "running") if alive else "died"


def open_runs(root):
    """The folders of the runs of pc.py that are not done with: a ticket, and no `fetched` file."""
    runs = root / "runs"
    return [f for f in sorted(runs.iterdir()) if (f / "ticket.json").is_file() and not (f / "fetched").exists()] \
        if runs.is_dir() else []


def run_counts(root):
    """Runs live, queued and still to fetch."""
    counts = {"live": 0, "queued": 0, "to_fetch": 0}
    for folder in open_runs(root):
        counts[{"running": "live", "queued": "queued"}.get(run_state(folder), "to_fetch")] += 1
    return counts


def mem_available():
    """Bytes of memory that can be used without swapping, or None where there is no /proc/meminfo (macOS)."""
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except FileNotFoundError:
        pass
    return None


def cap_of(root):
    """The most processors that our processes may use, as the wrapper reads it, or None without a cap."""
    with contextlib.suppress(FileNotFoundError):
        text = (Path(root) / CAP).read_text(encoding="ascii", errors="replace").strip()
        if re.fullmatch("[0-9]+", text) and int(text):
            return int(text)
    return None


def usable():
    """The processors that this process may use, or None where there is no such question (macOS)."""
    return os.sched_getaffinity(0) if hasattr(os, "sched_getaffinity") else None


def ours(roots, proc="/proc"):
    """The processes of this user that run from one of `roots` (current folder or command line), and all that descend from
    them, this one left out."""
    ends = re.compile("|".join(rf"(?<![\w.-]){re.escape(str(r))}(?![\w.-])" for r in roots))
    parents, found = {}, set()
    for pid in filter(str.isdecimal, os.listdir(proc)):
        with contextlib.suppress(OSError):  # it has ended
            if os.stat(f"{proc}/{pid}").st_uid != os.getuid():
                continue
            with open(f"{proc}/{pid}/stat", encoding="utf-8", errors="replace") as f:
                parents[int(pid)] = int(f.read().rpartition(")")[2].split()[1])
            with open(f"{proc}/{pid}/cmdline", encoding="utf-8", errors="replace") as f:
                text = f.read()
            with contextlib.suppress(OSError):
                text += "\0" + os.readlink(f"{proc}/{pid}/cwd")
            if ends.search(text):
                found.add(int(pid))
    while more := {pid for pid, parent in parents.items() if parent in found} - found:
        found |= more
    return found - {os.getpid()}


def affinities(pid):
    """{thread: its processors} of a process; empty when it has ended."""
    found = {}
    with contextlib.suppress(OSError):
        for thread in map(int, os.listdir(f"/proc/{pid}/task")):
            with contextlib.suppress(OSError):
                found[thread] = os.sched_getaffinity(thread)
    return found


def walk(want, processes):
    """Put every thread of `processes()` on the processors `want`, again until a pass has nothing to change: a child that
    was forked during a pass has its parent's old processors."""
    for _ in range(PASSES):
        moved = False
        for pid in processes():
            for thread, have in affinities(pid).items():
                if have != want:
                    with contextlib.suppress(OSError):  # it has ended
                        os.sched_setaffinity(thread, want)
                        moved = True
        if not moved:
            return


def census(want, processes):
    """[processes with no thread on a processor outside `want`, processes]. One on fewer processors counts as on them: a
    test on the PC that sets a smaller cap of its own is no hole in this one."""
    found = [threads for pid in processes() if (threads := affinities(pid))]
    return [sum(all(have <= want for have in threads.values()) for threads in found), len(found)]


def cap_facts(root, tests):
    """The cap, how many processors this call may use, and the census of our processes; each None where unknown. Without a
    cap they belong on the processors that this call has."""
    cap, mine = cap_of(root), usable()
    want = mine if cap is None or mine is None else set(range(min(cap, os.cpu_count())))
    return {"cap": cap, "usable": mine and len(mine),
            "ours": None if mine is None else census(want, lambda: ours([root, *([tests] if tests else [])]))}


def refuse_uncapped(root):
    """A call on more processors than the cap was not started by the wrapper, and neither would be the run it starts. One
    that began just before the cap was lowered is moved by threads(), so it is asked again."""
    end = time.monotonic() + LATER
    while (cap := cap_of(root)) is not None and (mine := usable()) is not None and not mine <= set(range(cap)):
        if time.monotonic() < end:
            time.sleep(0.2)
            continue
        raise Refused(f"the call runs on {len(mine)} processors, over the cap of {cap}: the PC config (pc.json) needs "
                      f'"wsl_python": "{Path(root) / WRAPPER}"', code=2)


def info(root, args, upload):
    return {"python": platform.python_version(), "processors": os.cpu_count(), "memory_free": mem_available(),
            **cap_facts(root, args.get("tests")),
            "disk_free": shutil.disk_usage(root).free, "load": os.getloadavg()[0], "runs": run_counts(root),
            "tests": slots_used(args.get("tests")), "spool_only": (root / SPOOL_ONLY).is_file()}, b""


def init(root, args, upload):
    """Make the folders and the marker that keeps battle history as spool files (tools/history.py)."""
    made = []
    for name in FOLDERS:
        if not (root / name).is_dir():
            (root / name).mkdir(parents=True)
            made.append(name)
    marker = root / SPOOL_ONLY
    if not marker.exists():
        marker.parent.mkdir(parents=True, exist_ok=True)
        open(marker, "x").close()
        made.append(SPOOL_ONLY)
    return {"made": made}, b""


def echo(root, args, upload):
    """Returns its arguments, and its upload unless `back` is false (the link test times one direction)."""
    return {"args": args}, upload if args.get("back", True) else b""


def blob(root, args, upload):
    return {}, bytes(args["n"])


def command(argv, **k):
    p = subprocess.run([str(a) for a in argv], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", **k)
    return p.returncode, p.stdout, p.stderr


def git(folder, *args):
    code, out, err = command(["git", "-C", folder, *args])
    if code:
        raise RuntimeError(f"git {args[0]} ended with exit {code}\n{err}")
    return out.strip()


def has_commit(clone, commit):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"not a full commit id: {commit!r}")
    return (clone / ".git").exists() and not command(["git", "-C", clone, "cat-file", "-e", commit + "^{commit}"])[0]


def pin(clone, commit):
    """Keep `commit` whatever happens to the branches that hold it now."""
    git(clone, "update-ref", f"refs/mac/{commit[:12]}", commit)


def have(root, args, upload):
    """Which of `commits` the clone lacks (the others are pinned), and the commits its refs name, which a bundle
    can leave out."""
    clone = root / CLONE
    missing = []
    for commit in args["commits"]:
        if has_commit(clone, commit):
            pin(clone, commit)
        else:
            missing.append(commit)
    refs = git(clone, "for-each-ref", "--format=%(objecttype) %(objectname)") if (clone / ".git").exists() else ""
    return {"missing": missing, "tips": sorted({r.split()[1] for r in refs.splitlines() if r.startswith("commit ")})}, b""


def receive(root, args, upload):
    """Fetch the uploaded bundle's `refs` into the clone, made here on first use, and pin `commits`."""
    clone = root / CLONE
    if not (clone / ".git").exists():
        clone.mkdir(exist_ok=True)
        git(clone, "init", "-q", "-b", "main")
    bundle = root / "staging" / f"receive-{os.getpid()}.bundle"
    bundle.write_bytes(upload)
    try:
        git(clone, "fetch", "-q", "--no-tags", bundle, *args["refs"])
    finally:
        bundle.unlink()
    lost = [c for c in args["commits"] if not has_commit(clone, c)]
    if lost:
        raise RuntimeError(f"the bundle did not bring {', '.join(c[:8] for c in lost)}")
    for commit in args["commits"]:
        pin(clone, commit)
    if command(["git", "-C", clone, "rev-parse", "-q", "--verify", "HEAD"])[0]:
        # a new clone: gamelab.paths finds the work folders by the marker file in the clone's own checkout
        git(clone, "checkout", "-q", "--detach", args["commits"][0])
    return {}, b""


def tree_path(root, name):
    if not re.fullmatch(NAME, name):
        raise ValueError(f"bad run name: {name!r}")
    return root / CLONE / ".claude" / "worktrees" / f"run-{name}"


def environment(**more):
    """What everything started in a tree gets: this process's environment without the GAMELAB_* variables, which
    would choose other folders, and `more`."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GAMELAB_")}, **more}


def run_environment(root, ticket):
    """environment() with what the ticket of a run says: its workers, no more than the cap of now, and its pack
    ("hot", or None for a module that chooses by itself; a ticket from before that rule has no pack)."""
    workers = ticket["workers"]
    if ticket.get("kind") != "gate":  # scripts/pytest_parts.py asks for the processors itself
        workers = min((n for n in (workers, cap_of(root)) if n), default=None)
    more = {"GAMELAB_WORKERS": str(workers)} if workers else {}
    if ticket.get("pack") == "hot":
        more["GAMELAB_WORK_DIR"] = str(root / HOT)
    return environment(**more)


def digests(tree):
    """What decides a result in `tree`: the three digests of its own tools and the sha256 of its lockfile."""
    code, out, err = command([tree / ".venv" / "bin" / "python", "-c", DIGESTS], cwd=tree, env=environment())
    if code:
        raise Refused("the digests of the tree could not be computed", out + err)
    found = {k: v or NOT_COMPARABLE for k, v in json.loads(out.splitlines()[-1]).items()}
    return {**found, "lock": hashlib.sha256((tree / "uv.lock").read_bytes()).hexdigest()}


def prepare_venv(tree, uv):
    program = shutil.which(os.path.expanduser(uv))
    if program is None:
        raise Refused("no program at the path the PC config's `uv` gives")
    env = environment(PATH=f"{os.path.dirname(program)}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    code, out, err = command([program, "sync", "--locked"], cwd=tree, env=env)
    if code:
        raise Refused(f"uv sync --locked ended with exit {code} in the run tree", out + err)
    python = tree / ".venv" / "bin" / "python"
    if not python.exists():
        raise Refused("uv sync --locked made no python in the run tree", out + err)
    code, out, err = command([python, "-I", "-c", IMPORTS], cwd=tree, env=environment())
    if code:
        raise Refused("the pinned packages cannot be imported in the run tree", out + err)


def tree(root, args, upload):
    """The run tree of `name` at `commit` with its own .venv, and its digests. A tree made by this call is removed
    again when it turns out not to be usable; one that was there stays."""
    clone, path = root / CLONE, tree_path(root, args["name"])
    if not has_commit(clone, args["commit"]):
        raise Refused(f"the PC does not have the commit {args['commit'][:8]}")
    made = not path.exists()
    if made:
        git(clone, "worktree", "add", "--detach", path, args["commit"])
    elif not (path / ".git").exists() or git(path, "rev-parse", "HEAD") != args["commit"]:
        raise Refused(f"a run tree run-{args['name']} is there with another commit")
    try:
        prepare_venv(path, args["uv"])
        return {"made": made, "digests": digests(path)}, b""
    except BaseException:
        if made:
            git(clone, "worktree", "remove", "--force", path)
        raise


def untree(root, args, upload):
    """Remove the run tree of `name`, with its .venv and whatever the run left in it."""
    path = tree_path(root, args["name"])
    there = path.exists()
    if there:
        git(root / CLONE, "worktree", "remove", "--force", path)
    return {"removed": there}, b""


def safe(rel):
    """A plain relative path below one of the work folders."""
    parts = rel.split("/")
    return parts[0] in WORK_FOLDERS and len(parts) > 1 and "\0" not in rel and not {"", ".", ".."} & set(parts)


def in_scope(rel, patterns):
    """`rel` is named by a pattern or lies below a folder that is. `*` stays inside one path component."""
    parts = rel.split("/")
    for pattern in patterns:
        want = pattern.split("/")
        if len(parts) >= len(want) and all(fnmatch.fnmatchcase(p, w) for p, w in zip(parts, want)):
            return True
    return False


def folder_allowed(rel):
    parts = rel.split("/")
    return len(parts) < 2 or parts[1] not in NEVER_FOLDERS


def in_keys(folder):
    return "keys" in folder.lower().split("/")


def allowed(rel):
    """Whether the file `rel` may go to the PC at all."""
    *folders, name = rel.split("/")
    if in_keys("/".join(folders)):
        return folder_allowed(rel) and any(fnmatch.fnmatchcase(name, k) for k in KEY_NAMES)
    return folder_allowed(rel) and not any(fnmatch.fnmatchcase(name.lower(), n) for n in NEVER_NAMES)


def inside_work(base, real):
    """Whether `real`, a path without links, is one of the work folders of `base` (also without links) or below one."""
    return any(folder in (real, *real.parents) for folder in (base / w for w in WORK_FOLDERS))


def may_hold(base, path):
    """Whether the file `path` below `base` may be written: where its folder really is, links followed, lies inside the
    work folders, and a file of that real name may travel."""
    base, folder = base.resolve(), path.parent.resolve()
    return inside_work(base, folder) and allowed((folder / path.name).relative_to(base).as_posix())


def scope_files(base, patterns):
    """({relative path: path} of the files of the scope that are allowed, [(relative path, why)] of the links left
    out). Links are followed inside the work folders only, and both a file's own path and what it points to must
    be allowed. A link whose own path is allowed and whose target is not is left out by its own name: no name of what
    it leads to is told."""
    base, found, left = Path(base).resolve(), {}, []

    def visit(path, real, rel, above):
        if not inside_work(base, real):
            left.append((rel, "points outside the work folders"))
            return
        real_rel = real.relative_to(base).as_posix()
        if not folder_allowed(rel):
            return
        try:
            mode = os.stat(path).st_mode
        except OSError as e:
            if os.path.islink(path):
                left.append((rel, f"cannot be followed ({type(e).__name__})"))
            return  # else it went away since its folder was read
        if not folder_allowed(real_rel) or stat.S_ISDIR(mode) and in_keys(real_rel) and not in_keys(rel):
            left.append((rel, "points to what never travels"))
            return
        if stat.S_ISREG(mode):
            if allowed(rel) and allowed(real_rel):
                found[rel] = path
            elif allowed(rel):
                left.append((rel, "points to what never travels"))
        elif stat.S_ISDIR(mode):
            if real in above:
                left.append((rel, "is a loop"))
                return
            for name in sorted(os.listdir(path)):
                child = path / name
                visit(child, Path(os.path.realpath(child)) if child.is_symlink() else real / name, f"{rel}/{name}",
                      above | {real})

    for pattern in patterns:
        for path in sorted(base.glob(pattern)):
            visit(path, Path(os.path.realpath(path)), path.relative_to(base).as_posix(), frozenset())
    return found, sorted(set(left))


def manifest(base, patterns, cache=None, rehash=False):
    """({relative path: [size, sha256]}, links left out), in path order. `cache` is a file that keeps each sha256 with
    the size and times it was read at, so that an unchanged file is not read again."""
    found, left = scope_files(base, patterns)
    try:
        old = {} if rehash or cache is None else json.loads(Path(cache).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    files, new = {}, dict(old)
    for rel, path in sorted(found.items()):
        try:
            with open(path, "rb") as f:
                s = os.fstat(f.fileno())
                key = [s.st_size, s.st_mtime_ns, s.st_ctime_ns]
                if rel in old and old[rel][:3] == key:
                    files[rel] = [s.st_size, old[rel][3]]
                    continue
                sha = hashlib.file_digest(f, "sha256").hexdigest()
                size = f.tell()
        except FileNotFoundError:
            continue
        files[rel] = [size, sha]
        s = os.stat(path)
        if key == [s.st_size, s.st_mtime_ns, s.st_ctime_ns]:  # not written to while it was read
            new[rel] = [*key, sha]
    if cache is not None and new != old:
        part = Path(f"{cache}.{os.getpid()}")
        with open(part, "w", encoding="utf-8", newline="\n") as f:
            json.dump(new, f)
        os.replace(part, cache)
    return files, left


def run_outputs(root, rels):
    """Those of `rels` that a run not yet fetched has written: not as its `before.json.gz` ({relative path: [size,
    mtime_ns]}) has them. They are results on their way back, not inputs."""
    out = set()
    for folder in open_runs(root):
        if (folder / "before.json.gz").is_file():
            before = json.loads(gzip.decompress((folder / "before.json.gz").read_bytes()))
            for rel in rels:
                s = os.stat(root / rel)
                if before.get(rel) != [s.st_size, s.st_mtime_ns]:
                    out.add(rel)
    return out


def compare(root, args, upload):
    """The Mac's manifest against this machine's: what is missing here, what differs, what only this side has.
    A file of the class `local` is this machine's own and never an input, so it is not in the last list."""
    mac = json.loads(gzip.decompress(upload))
    (root / "staging").mkdir(exist_ok=True)
    here, _ = manifest(root, args["patterns"], root / "staging" / "manifest-cache.json", args["rehash"])
    results = run_outputs(root, here)
    return {"missing": [r for r in mac if r not in here],
            "differs": [r for r in mac if r in here and r not in results and mac[r] != here[r]],
            "pc_only": [r for r in here if r not in mac and r not in results and classify(r, ()) != "local"],
            "results": len(results & set(mac)), "runs": run_counts(root)}, b""


@contextlib.contextmanager
def locked(root):
    """Hold `staging/pc.lock`. The kernel frees it when its holder dies; the file itself is never removed."""
    (root / "staging").mkdir(exist_ok=True)
    end = time.monotonic() + LOCK_WAIT
    with open(root / "staging" / "pc.lock", "a", encoding="utf-8") as f:  # no child inherits it
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise Refused("another start, push, prune or drop is at work on the PC", code=5) from None
            time.sleep(0.5)
        yield


def alone(verb):
    """`verb` inside locked(), all of it."""
    @functools.wraps(verb)
    def inside(root, args, upload):
        with locked(root):
            return verb(root, args, upload)
    return inside


def refuse_if_busy(root):
    if open_runs(root):
        raise Refused("a run is queued, live or not fetched yet: its inputs stay as they are", code=5)


def named(root, rel, patterns):
    """The path of `rel` under the root; raises unless inputs may name it."""
    if not (safe(rel) and in_scope(rel, patterns) and allowed(rel)):
        raise ValueError(f"not a path of the scope: {rel!r}")
    return root / rel


def target(root, rel, patterns):
    """named(), and its folder is below the root whatever links lead to it."""
    path = named(root, rel, patterns)
    if root.resolve() not in path.parent.resolve().parents:
        raise ValueError(f"leads out of the root: {rel!r}")
    return path


@alone
def apply(root, args, upload):
    """Put the members of the uploaded tar.gz in their places. `members` is {path: [size, sha256]} from the Mac's
    manifest; one that does not agree is not placed, nor is one of `outside`: a link of this machine leads its folder
    to a place that may_hold() refuses. Nothing is written unless every name is acceptable."""
    refuse_if_busy(root)
    members = args["members"]
    places = {rel: named(root, rel, args["patterns"]) for rel in members}
    outside = sorted(rel for rel, path in places.items() if not may_hold(root, path))
    with tarfile.open(fileobj=io.BytesIO(upload), mode="r:gz") as tar:
        inside = tar.getmembers()
        for m in inside:
            if not m.isreg() or m.name not in members:
                raise ValueError(f"not a file that was announced: {m.name!r}")
        good = set()
        for m in inside:
            data = tar.extractfile(m).read()
            if m.name in outside or [len(data), hashlib.sha256(data).hexdigest()] != members[m.name]:
                continue
            path = places[m.name]
            path.parent.mkdir(parents=True, exist_ok=True)
            new = path.parent / f"{NEW}{os.getpid()}"
            try:
                with open(new, "wb", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
                    f.write(data)
                os.utime(new, (m.mtime, m.mtime))
                os.replace(new, path)
            finally:
                new.unlink(missing_ok=True)
            good.add(m.name)
    return {"placed": len(good), "failed": sorted(set(members) - good), "outside": outside}, b""


@alone
def prune(root, args, upload):
    """Move `paths`, files of the scope that only this side has, to a new folder `trash/<n>/`."""
    refuse_if_busy(root)
    places = {rel: target(root, rel, args["patterns"]) for rel in args["paths"]}
    return {"moved": len(places), "n": to_trash(root, places)}, b""


def to_trash(root, places):
    """Move the files of `places` ({relative path: path}) to a new folder `trash/<n>/`; returns n."""
    trash = root / "trash"
    trash.mkdir(exist_ok=True)
    n = max((int(p.name) for p in trash.iterdir() if p.name.isdecimal()), default=0) + 1
    (trash / str(n)).mkdir()
    for rel, path in places.items():
        (trash / str(n) / rel).parent.mkdir(parents=True, exist_ok=True)
        os.rename(path, trash / str(n) / rel)
    return n


def unequal(mac, far):
    """The names of the digests that are not the same on both sides; one that is not comparable is not the same."""
    return [k for k in mac if mac[k] != far.get(k) or mac[k] == NOT_COMPARABLE]


def write_json(path, value):
    part = path.with_name(f"{path.name}.{os.getpid()}")
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, indent=1)
    os.replace(part, path)


def ticket_of(folder):
    return json.loads((folder / "ticket.json").read_text(encoding="utf-8"))


def run_folder(root, name):
    """The folder of a run of pc.py's; other folders under runs/ are not touched."""
    if not re.fullmatch(NAME, name) or not (root / "runs" / name / "ticket.json").is_file():
        raise Refused(f"there is no run {name} on the PC", code=2)
    return root / "runs" / name


def active_runs(root):
    """The runs that are queued or running: {name: {"after": the run it was chained to, "gate": whether it is one,
    "beside": the runs it was let in beside}}."""
    found = {f.name: ticket_of(f) for f in open_runs(root) if run_state(f) in ("queued", "running")}
    return {name: {"after": t["after"], "gate": t.get("kind") == "gate", "beside": t.get("beside") or []}
            for name, t in found.items()}


def refuse_a_second_run(active, after, gate=False, beside=False):
    """R5. One run at a time: a new one may only wait behind the last of the chain. With `beside` a gate may begin
    at once when no other gate is there. Such a gate is no link of the chain while a run of the chain is active:
    what waited behind it would begin next to that run. Returns the runs that a gate begins beside."""
    extra = [name for name in active if active[name]["gate"] and active[name]["beside"]]
    chain = {name: a["after"] for name, a in active.items() if name not in extra} or \
        {name: a["after"] for name, a in active.items()}
    last = [name for name in chain if name not in chain.values()]
    if gate and extra and len(chain) < len(active) or beside and after not in last and any(
            a["gate"] for a in active.values()):
        raise Refused(f"{', '.join(n for n in active if active[n]['gate'])} is live or queued: one gate at a time", code=5)
    if beside and after not in last:
        return sorted(active)
    if active and after not in last:
        raise Refused(f"{', '.join(sorted(active))} is live or queued; --after {last[0]} puts this run behind it", code=5)
    return []


def same_floors(a, b):
    """Whether two runs may write one file; each is the `floors` of a ticket, or None. `to` is None without an end."""
    return bool(a and b) and a["file"] == b["file"] and all(
        x["to"] is None or y["from"] <= x["to"] for x, y in ((a, b), (b, a)))


def refuse_the_same_floors(root, name, floors):
    """R5 for the run `name`. The runs share the work folders here: it would write over the result of a floor that another
    run has written, or may write yet, and nobody has fetched, and that result would be nowhere."""
    for other in open_runs(root):
        if other.name == name or not same_floors(floors, ticket_of(other).get("floors")):
            continue
        state = run_state(other)
        active = state in ("queued", "running")
        if active or changed_files(root, other):
            raise Refused(f"{other.name} plays the same floors and is {state if active else 'not fetched'}: {name} would "
                          "write over its results; " + (
                              f"wait for {other.name} and fetch it, or stop it, then `fetch --partial` (R5)" if active else
                              f"fetch or drop {other.name} first (R5)"), code=5)


def snapshot(root):
    """{relative path: [size, mtime_ns]} of every file of the work folders."""
    found = {}
    for work in WORK_FOLDERS:
        for folder, _, names in os.walk(root / work):
            for name in names:
                path = os.path.join(folder, name)
                try:
                    s = os.stat(path)
                except FileNotFoundError:
                    continue
                found[os.path.relpath(path, root)] = [s.st_size, s.st_mtime_ns]
    return found


def clock(root, files):
    """The time, but later than every stamp of the runs and of `files`, a snapshot() of now. The clock of WSL can be
    set back, and what came first must have the earlier stamp: otherwise a file that a run wrote just before its end is
    not found to be its own."""
    stamps = [ns / 1e9 for _, ns in files.values()] + [p.stat().st_mtime for p in befores(root)]
    for path in (root / "runs").glob("*/attempt-*.json"):
        try:
            record = read_record(path)
        except (OSError, ValueError):  # another run's damaged record is mend()'s, and no reason to lose the end of this one
            continue
        if isinstance(record, dict):
            stamps += [record[k] for k in ("began", "ended") if type(record.get(k)) in (int, float)]
    now = time.time()
    return max([now, *(s + 0.001 for s in stamps if s < now + SET_BACK)])


def read_before(folder):
    return json.loads(gzip.decompress((folder / "before.json.gz").read_bytes()))


def befores(root):
    return [p for p in (root / "runs").glob("*/before.json.gz") if (p.parent / "ticket.json").is_file()]


def run_end(root, folder):
    """(when the last attempt that ran ended, the folder of the first run that began after it did, or None). One run
    at a time: the end is never later than that next run's snapshot, whatever the record of a run says that was found
    dead only afterwards. A gate beside a search is no next run. No end while the run is running."""
    record = last_run(folder)
    if "ended" not in record and run_state(folder) == "running":
        return float("inf"), None
    after = [(p.stat().st_mtime, p.parent) for p in befores(root)
             if p.parent != folder and p.stat().st_mtime > record["began"] and not beside_a_search(p.parent)]
    end, following = min(after, default=(float("inf"), None))
    return min(end, record.get("ended", float("inf"))), following


def changed_files(root, folder):
    """The files that the run in `folder` wrote: what differs from its `before.json.gz`, was written until run_end(),
    and nobody has written again since. What a gate beside it wrote cannot be told apart: both count it."""
    if not (folder / "before.json.gz").is_file() or last_run(folder) is None:
        return []
    before, now, (end, following) = read_before(folder), snapshot(root), run_end(root, folder)
    changed = [rel for rel in now if now[rel] != before.get(rel) and now[rel][1] <= end * 1e9]
    if following:
        after = read_before(following)
        changed = [rel for rel in changed if now[rel] == after.get(rel)]
    return changed


def ran_since(root, folder, until):
    """The folders of the runs that began after the first attempt of this one, up to `until`, and may have written files
    of the work folders in between. A gate beside a search counts the search's files among its own, so it takes none away."""
    first = (folder / "before.json.gz").stat().st_mtime
    return [p.parent for p in befores(root)
            if p.parent != folder and first < p.stat().st_mtime <= until and not beside_a_search(p.parent)]


def fetch_first(root, folder, others):
    """Raise when one of `others` wrote files and is not fetched or dropped: only then it is written down which files
    are its own."""
    for other in others:
        if not (other / "fetched").exists() and changed_files(root, other):
            raise Refused(f"{folder.name} would own files of {other.name}, which ran after it began: fetch {other.name} "
                          "first", code=5)


def own_files(root, folder):
    """changed_files() without what other runs wrote in between, when this one was resumed after them. `resume` has seen to
    it that those are fetched."""
    own = changed_files(root, folder)
    if not own:
        return []
    others = ran_since(root, folder, last_run(folder)["began"])
    fetch_first(root, folder, others)
    for other in others:
        if (other / "files.json").is_file():
            theirs = json.loads((other / "files.json").read_text(encoding="utf-8"))
            own = [rel for rel in own if theirs.get(rel) != stamp(root, rel)]
    return own


def stamp(root, rel):
    s = os.stat(root / rel)
    return [s.st_size, s.st_mtime_ns]


def matches(rel, pattern):
    """`*` stays inside one path component; `**` stands for any number of them, and at the end for at least one."""
    def step(parts, want):
        if not want:
            return not parts
        if want[0] == "**":
            return bool(parts) if len(want) == 1 else any(step(parts[i:], want[1:]) for i in range(len(parts) + 1))
        return bool(parts) and fnmatch.fnmatchcase(parts[0], want[0]) and step(parts[1:], want[1:])
    return step(rel.split("/"), pattern.split("/"))


def classify(rel, adopt):
    return next(name for name, patterns in CLASSES if any(matches(rel, p) for p in (adopt if patterns is None else patterns)))


def beside_a_search(folder):
    ticket = ticket_of(folder)
    return ticket["kind"] == "gate" and bool(ticket["beside"])


def set_aside_broken(root, folder):
    """Move each .json of the run that does not parse to `broken/`: the tools write results in place, and count a
    unit as saved when its file is there (tools/lineup.py, tools/stage_pngs.py). Not for a gate beside a search:
    the file may be the one that the search is writing."""
    if beside_a_search(folder):
        return
    for rel in changed_files(root, folder):
        if rel.endswith(".json"):
            try:
                json.loads((root / rel).read_bytes())
            except ValueError:
                place = folder / "broken" / rel
                place.parent.mkdir(parents=True, exist_ok=True)
                os.replace(root / rel, place)
            except FileNotFoundError:
                pass  # set aside by another call


def processes_of(root, folder):
    """The live processes whose command line names the run's folder or its tree, for a run whose record names none."""
    code, out, err = command(["ps", "-A", "-ww", "-o", "pid=,args="])
    if code:
        raise RuntimeError(f"ps failed, so it is not known whether {folder.name} is live: {err}")
    places = (f"{folder}/", f"{tree_path(root, folder.name)}/")
    return [int(pid) for pid, *args in map(str.split, out.splitlines()) if any(
        a.startswith(places) or f"/runs/{folder.name}/" in a and os.path.realpath(a).startswith(places) for a in args)]


def mend(root, folder):
    """Write each record of the run that cannot be read again, as that of an attempt that died: that of the last one only
    when no process of the run is live. `resume` saw to it that the attempts before it are over."""
    last = last_attempt_number(folder)
    for n in range(1, last + 1):
        file, before = folder / f"attempt-{n}.json", folder / "before.json.gz"
        if not os.path.lexists(file):
            continue
        try:
            sound_record(folder, n)
            continue
        except (OSError, ValueError):
            pass
        if n == last and (live := processes_of(root, folder)):
            pids = " ".join(map(str, live))
            raise Refused(f"the record of {folder.name} cannot be read, and processes of it are live: {pids}; look at them with "
                          f"`ps -o pid,pgid,lstart,args -p {pids.replace(' ', ',')}`, and end them first (a queued run only "
                          "ends with `kill -KILL`)", code=5)
        take(folder, n)  # an attempt that was only reserved never begins
        try:
            sound_record(folder, n)  # its runner may have written the end and gone between the two looks
            continue
        except (OSError, ValueError):
            record = {"state": "died"}
        if (folder / f"attempt-{n}.log").exists() and before.exists():  # it ran
            record["began"] = max(p.stat().st_mtime for p in (before, folder / f"attempt-{n}.lock"))
            if n < last:  # settle() writes the end of the last one
                record["ended"] = clock(root, snapshot(root))
        if file.is_dir() and not file.is_symlink():  # os.replace() puts no file in the place of a folder
            file.chmod(0o700)  # a folder that is closed cannot be moved
            to_trash(root, {file.relative_to(root): file})
        write_json(file, record)


def settle(root, folder):
    """run_state(); the first time it finds that a run died, the record says so from then on."""
    mend(root, folder)
    state = run_state(folder)
    if state == "died":  # as in live(): the runner may have ended well between the two looks of run_state()
        state = run_state(folder)
    n, record = last_attempt(folder)
    if state == "died" and (record.get("state") != "died" or "ended" not in record):  # without `ended`: from mend()
        set_aside_broken(root, folder)
        ended = clock(root, snapshot(root))
        write_json(folder / f"attempt-{n}.json", {**record, "state": "died", "ended": ended,
                                                  "seconds": ended - record.get("began", ended)})
    return state


def group_size(pgid):
    """How many processes the group has, those that ended and wait to be read by their parent left out."""
    out = command(["ps", "-A", "-o", "pgid=,stat="])[1]
    return sum(1 for line in out.splitlines() if line.split()[0] == str(pgid) and not line.split()[1].startswith("Z"))


def left_of(record):
    """The live processes of the group of an attempt whose leader is gone; none while the leader lives, or when its number
    is another process's now: that group is somebody else's."""
    pid = record.get("pid")
    if pid is None or pid_start(pid) is not None:
        return []
    rows = [line.split() for line in command(["ps", "-A", "-o", "pid=,pgid=,stat="])[1].splitlines()]
    return sorted(int(row[0]) for row in rows if row[1] == str(pid) and not row[2].startswith("Z"))


def fetched(folder):
    """None while the run is open, else `fetched` or `dropped`."""
    marker = folder / "fetched"
    return (marker.read_text(encoding="utf-8").strip() or "fetched") if marker.exists() else None


def runs(root, args, upload):
    """One entry per run, in the order in which they began (those that did not come last)."""
    found = []
    for path in (root / "runs").glob("*/ticket.json"):
        folder, ticket = path.parent, ticket_of(path.parent)
        state = settle(root, folder)
        n, record = last_attempt(folder)
        found.append({"name": folder.name, "state": state, "attempt": n, "fetched": fetched(folder),
                      **{k: record.get(k) for k in ("began", "ended", "exit")},
                      **{k: ticket.get(k) for k in ("kind", "after", "decided", "decided_on", "unchecked", "suspect",
                                             "beside")}})
    found.sort(key=lambda r: (r["began"] is None, r["began"] or 0, r["name"]))
    return {"runs": found, "active": active_runs(root)}, b""


@alone
def prepare(root, args, upload):
    """Everything a run needs, up to its ticket, which is written last. The same call again finds it done. The upload
    is the Mac's manifest of the ticket's patterns: under the lock the inputs are compared once more, because another
    session may have changed them since the Mac did."""
    ticket = args["ticket"]
    name, folder = ticket["name"], root / "runs" / ticket["name"]
    if folder.exists():
        same = (folder / "ticket.json").is_file() and \
            {k: v for k, v in ticket_of(folder).items() if k not in ("inputs", "digests", "beside")} == \
            {k: v for k, v in ticket.items() if k not in ("inputs", "digests", "beside")}
        if same and not last_attempt(folder)[0]:
            return {"digests": ticket_of(folder)["digests"]}, b""
        raise Refused(f"the name {name} is used on the PC", code=4)
    gate = ticket.get("kind") == "gate"
    beside = refuse_a_second_run(active_runs(root), ticket["after"], gate, gate and ticket["beside"] is not None)
    refuse_the_same_floors(root, name, ticket.get("floors"))
    for rel in json.loads(gzip.decompress(upload)).keys():
        named(root, rel, ticket["patterns"])
    now = compare(root, {"patterns": ticket["patterns"], "rehash": False}, upload)[0]
    send = len(now["missing"]) + len(now["differs"])
    if send or now["pc_only"]:
        raise Refused(f"the inputs changed since they were compared: {send} to send, "
                      f"{len(now['pc_only'])} pc-only (R10)")
    if ticket.get("pack") == "hot" and not (root / HOT / "igame" / "manifest.json").is_file():
        raise Refused("the PC has no hot-update pack")
    made = tree(root, {"name": name, "commit": ticket["commit"], "uv": ticket["uv"]}, b"")[0]
    differ, why, detail = unequal(ticket["digests"]["mac"], made["digests"]), "", ""
    if differ:
        why = f"the digests of the run tree are not the Mac's: {', '.join(differ)}"
    elif ticket.get("pack") == "hot":
        # asked the way the module will find it: in the run's environment, without use_hotupdate_pack()
        run_tree = tree_path(root, name)
        code, out, err = command([run_tree / ".venv" / "bin" / "python", "-c", PACK], cwd=run_tree,
                                 env=run_environment(root, ticket))
        if code or json.loads(out.splitlines()[-1]) != made["digests"]["pack"]:
            why, detail = "the run's environment plays another pack", out + err
    if why:
        if made["made"]:
            untree(root, {"name": name}, b"")
        raise Refused(why, detail)
    ticket["digests"]["pc"] = made["digests"]
    if gate:
        ticket["beside"] = beside
    new = root / "staging" / f"run-{name}.{os.getpid()}"
    (new / "tmp").mkdir(parents=True)
    shutil.copyfile(os.path.abspath(__file__), new / "pc_remote.py")
    if ticket["audit"]:
        (new / "audit").mkdir()
        (new / "audit" / "sitecustomize.py").write_text(AUDIT, encoding="utf-8")
    write_json(new / "ticket.json", ticket)
    folder.parent.mkdir(exist_ok=True)
    os.rename(new, folder)
    for other in beside:
        path = root / "runs" / other
        write_json(path / "ticket.json", {**ticket_of(path), "beside": [name]})
    return {"digests": ticket["digests"], **({"beside": beside} if gate else {})}, b""


def take(folder, n):
    """Take attempt `n` for good; False if somebody has it."""
    try:
        os.close(os.open(folder / f"attempt-{n}.lock", os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except FileExistsError:
        return False


def waits(root, ticket):
    """Whether a run that this one stands behind, directly or not, is still queued or running."""
    name, state = ticket["after"], None
    while name and (root / "runs" / name / "ticket.json").is_file():
        folder = root / "runs" / name
        state = settle(root, folder)
        if state in ("queued", "running"):
            return True
        name = ticket_of(folder)["after"]
    return False


def set_base(clone, base):
    """Make origin/main the gate's base. pr_gate.py runs `git fetch origin` before it replays on origin/main, so
    origin becomes the clone itself, with one refspec: that fetch can only write the base again."""
    git(clone, "config", "--replace-all", "remote.origin.url", clone)
    git(clone, "config", "--replace-all", "remote.origin.fetch", "+refs/mac/gate-base:refs/remotes/origin/main")
    for ref in ("refs/mac/gate-base", "refs/remotes/origin/main"):
        git(clone, "update-ref", ref, base)


def battle_lines(path):
    """The battle records of a spool file. A line that is cut or is no JSON is left out; the sweep counts those."""
    with open(path, "rb") as f:
        for line in f:
            if b'"battle"' in line:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("k") == "battle":
                    yield record


def sample(store, size):
    """The keys of `size` battles of a store, by key. Up to a quarter of them are battles that ended with an error, which
    are rare: one that has a result when it is played again is a difference too. Fewer results leave room for more."""
    db = sqlite3.connect(f"{(store / 'battles.db').as_uri()}?mode=ro", uri=True)
    try:
        failed, played = ([key for key, in db.execute(f"SELECT battle_key FROM battles WHERE result IS {word} "
                                                      "ORDER BY battle_key LIMIT ?", (size,))]
                          for word in ("NULL", "NOT NULL"))
    finally:
        db.close()
    first = max(size // 4, size - len(played))
    return (failed[:first] + played)[:size]


def cross_check(root, folder, n, ticket, env):
    """Play ticket["cross"] battles of the run again in a new process (ENV-12), from a scratch store. The store gets the
    history runs of all attempts, by run id, until that many battles with a result are in it; also those that `spooled`
    moved away, which nothing has checked yet when the run was resumed. The output is `cross-<n>.log`. Returns {"exit": of the
    program that failed, or of the replay, "battles": how many were found}; None after a `stop`. 0 battles only when no
    file of the run holds one."""
    store, run_tree, found = folder / f"cross-{n}", tree_path(root, ticket["name"]), 0
    with open(folder / f"cross-{n}.log", "w", encoding="utf-8") as log:
        def play(*arguments):
            if (folder / f"stop-{n}").exists():
                return None
            code = subprocess.run([str(run_tree / ".venv" / "bin" / "python"), "-u", "-m", arguments[0], "--dir", str(store),
                                   *arguments[1:]], cwd=run_tree, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=subprocess.STDOUT).returncode
            return 128 - code if code < 0 else code
        try:
            files = [root / rel for rel in own_files(root, folder) if classify(rel, ticket["adopt"]) == "spool"]
            history_runs = {}
            for path in files + sorted((root / "afk-work" / "history" / f"outbox-{folder.name}").glob("*.jsonl")):
                history_runs.setdefault(path.name.rpartition("-")[0], []).append(path)
            results = set()
            (store / "spool").mkdir(parents=True)
            for run_id in sorted(history_runs):
                begun = any(path.name == f"{run_id}-0.jsonl" for path in history_runs[run_id])
                for path in history_runs[run_id]:
                    for record in battle_lines(path):
                        found += 1
                        if begun and record.get("result") is not None:
                            results.add(record.get("input_hash"))
                    if begun:  # without its first file nobody knows the pack of a run
                        shutil.copyfile(path, store / "spool" / path.name)
                if len(results) >= ticket["cross"]:
                    break
            if not found:
                return {"exit": 0, "battles": 0}
            code = play("tools.history", "sweep")
            if code == 0:
                keys = sample(store, ticket["cross"]) if (store / "battles.db").is_file() else []
                if not keys:
                    raise ValueError(f"the sweep merged none of {found} battles")
                code = play("tools.history_replay", *(word for key in keys for word in ("--key", key)))
            return None if code is None else {"exit": code, "battles": found}
        except Exception:  # the module's own end stays as it is
            log.write(traceback.format_exc())
            return {"exit": 125, "battles": found}
        finally:
            shutil.rmtree(store, ignore_errors=True)


def leaves(value, path=()):
    """Every value that holds no other one, by its path, as text that tells 1 from 1.0 and from true."""
    if isinstance(value, (dict, list)) and value:
        inside = value.items() if isinstance(value, dict) else enumerate(value)
        return {k: v for name, below in inside for k, v in leaves(below, (*path, str(name))).items()}
    return {path: repr(value)}


def unlike(documents, machine):
    """Two JSON documents without the fields of `machine`, which name the machine or the clock: (how many fields they have
    together, the paths of those that differ, how many of `machine` were there)."""
    ignored = set()
    for document in documents:
        for field in machine:
            *above, last = field.split("/")
            holder = document
            for k in above:
                holder = holder.get(k) if isinstance(holder, dict) else None
            if isinstance(holder, dict) and last in holder:
                del holder[last]
                ignored.add(field)
    far, near = map(leaves, documents)
    fields = sorted(far.keys() | near.keys())
    return len(fields), ["/".join(f) for f in fields if far.get(f) != near.get(f)], len(ignored)


def set_results_aside(root, folder, ticket, place):
    """Move the results of the run, the classes adopt and held, to `place` in its folder; their names."""
    own = [rel for rel in own_files(root, folder) if classify(rel, ticket["adopt"]) in ("adopt", "held")]
    for rel in own:
        (folder / place / rel).parent.mkdir(parents=True, exist_ok=True)
        os.replace(root / rel, folder / place / rel)
    return own


def second_pass(root, folder, n, ticket, env, argv):
    """Run the module's command again with another number of workers than the first pass had, ticket["twice"] or one less,
    and compare its results with those of the first pass, which are kept in `first-<n>/`. What was there before the run stays
    in its place for both. The output is `twice-<n>.log`; `twice-<n>.json` says how it ended, the workers of both passes and
    what was equal. After a `stop` there is none."""
    found = {"exit": 125, "files": 0, "fields": 0, "equal": 0, "differ": [], "workers": []}
    with open(folder / f"twice-{n}.log", "w", encoding="utf-8") as log:
        try:
            tree = tree_path(root, ticket["name"])
            asked = subprocess.run([argv[0], "-c", "from tools import run_cost; print(run_cost.default_workers())"], cwd=tree,
                                   env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, text=True, check=True)
            before = int(asked.stdout.split()[-1])
            workers = ticket["twice"] - (before == ticket["twice"])
            found["workers"] = [before, workers]
            first = set(set_results_aside(root, folder, ticket, f"first-{n}"))
            code = subprocess.run(argv, cwd=tree, env={**env, "GAMELAB_WORKERS": str(workers)}, stdin=subprocess.DEVNULL,
                                  stdout=log, stderr=subprocess.STDOUT).returncode
            if code == 0:
                again = {rel for rel in own_files(root, folder) if classify(rel, ticket["adopt"]) in ("adopt", "held")}
                differ = []
                for rel in sorted(first | again):
                    name = posixpath.basename(rel)
                    if rel not in first or rel not in again:
                        fields, off = 1, [f"{name} (only in the {'first' if rel in first else 'second'} pass)"]
                    elif rel.endswith(".json"):
                        fields, off, _ = unlike([json.loads((p / rel).read_bytes()) for p in (folder / f"first-{n}", root)],
                                                ticket["machine"])
                        off = [f"{name} {field}" for field in off]
                    else:
                        same = (folder / f"first-{n}" / rel).read_bytes() == (root / rel).read_bytes()
                        fields, off = 1, [] if same else [name]
                    found["fields"] += fields
                    found["equal"] += fields - len(off)
                    differ += off
                found.update(files=len(first | again), differ=differ[:3])
            found["exit"] = 128 - code if code < 0 else code
        except Exception:  # the module's own end stays as it is
            log.write(traceback.format_exc())
    if not (folder / f"stop-{n}").exists():
        write_json(folder / f"twice-{n}.json", found)


def attempt(root, folder, n):
    """The life of attempt `n`, in the process that leads its group. Signals to the group are for the run; the leader
    stays to write down how it ended."""
    ticket, record_file, stop_file = ticket_of(folder), folder / f"attempt-{n}.json", folder / f"stop-{n}"
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, lambda *_: None)  # a handler, not SIG_IGN, which the run would inherit
    record = {"pid": os.getpid(), "start": pid_start(os.getpid()), "state": "queued"}
    write_json(record_file, record)
    while waits(root, ticket) and not stop_file.exists():
        time.sleep(1)
    if stop_file.exists():
        write_json(record_file, {**record, "state": "stopped"})
        return
    del record["state"]
    record["began"] = time.time()
    try:
        files = snapshot(root)
        record["began"] = clock(root, files)
        if not (folder / "before.json.gz").exists():
            part = folder / "before.part"
            part.write_bytes(gzip.compress(json.dumps(files).encode("ascii")))
            os.utime(part, (record["began"],) * 2)
            os.replace(part, folder / "before.json.gz")
        if ticket.get("twice"):  # both passes play everything: nothing of an earlier attempt is reused
            set_results_aside(root, folder, ticket, f"earlier-{n}")
        uv = shutil.which(os.path.expanduser(ticket["uv"])) or ""
        env = {**run_environment(root, ticket), "PYTHONUTF8": "1", "TMPDIR": str(folder / "tmp"),
               "PATH": f"{os.path.dirname(uv)}{os.pathsep}{os.environ.get('PATH', os.defpath)}"}
        if ticket["audit"]:
            env["PYTHONPATH"] = str(folder / "audit")
        run_tree = tree_path(root, ticket["name"])
        argv = [str(run_tree / ".venv" / "bin" / "python"), "-u", "-m", ticket["module"], *ticket["arguments"]]
        if ticket["kind"] == "gate":
            set_base(root / CLONE, ticket["base"])
            argv[2:4] = [ticket["module"]]
            (folder / "junit.xml").unlink(missing_ok=True)  # of an earlier attempt
            # The options of pr_gate.py's own pytest command line win over these.
            env["PYTEST_ADDOPTS"] = f"-rs {shlex.quote(f'--junitxml={folder}/junit.xml')} -p no:cacheprovider"
        with open(folder / f"attempt-{n}.log", "wb") as log:
            child = subprocess.Popen(argv, cwd=run_tree, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT)
            write_json(record_file, record)
            code = child.wait()
        record["exit"] = 128 - code if code < 0 else code
        if code == 0 and ticket.get("cross"):  # a ticket from before ENV-12 has none
            record["cross"] = cross_check(root, folder, n, ticket, env)
        if code == 0 and ticket.get("twice"):
            second_pass(root, folder, n, ticket, env, argv)
    except Exception:  # nobody reads this process's output
        with open(folder / f"attempt-{n}.log", "a", encoding="utf-8") as log:
            log.write(traceback.format_exc())
        record["exit"] = 125
    ended = clock(root, snapshot(root))
    record.update(ended=ended, seconds=ended - record["began"])
    if stop_file.exists():
        record["state"] = "stopped"
        record.pop("cross", None)
    write_json(record_file, record)


def runner(name, n):
    folder = Path(__file__).resolve().parent
    if folder.name != name or not take(folder, n):
        return 1
    try:
        os.setsid()
    except PermissionError:
        pass  # it leads a group already
    attempt(folder.parent.parent, folder, n)
    return 0


def look(root, args, upload):
    folder = run_folder(root, args["name"])
    ticket, state = ticket_of(folder), settle(root, folder)
    n, record = last_attempt(folder)
    own = changed_files(root, folder)
    out = {"state": state, "attempt": n, "runner": "pid" in record, "after": ticket["after"],
           "exit": record.get("exit"), "log": [],
           "seconds": record.get("seconds", max(0, time.time() - record.get("began", time.time()))),
           "processes": group_size(record["pid"]) if state in ("queued", "running") and "pid" in record else 0,
           "new_files": len(own)}
    log = folder / f"attempt-{n}.log"
    if log.is_file():
        with open(log, "rb") as f:
            f.seek(max(0, log.stat().st_size - 65536))
            out["log"] = [x[:2000] for x in f.read().decode("utf-8", "replace").rstrip("\n").split("\n")[-5:]]
    return {**out, **audited(folder, ticket, own)}, b""


def cross(root, args, upload):
    """The record of the last attempt, and the end of what the programs of cross_check() printed."""
    folder = run_folder(root, args["name"])
    n, record = last_attempt(folder)
    log = folder / f"cross-{n}.log"
    return {"record": record, "log": log.read_text(encoding="utf-8", errors="replace")[-65536:] if log.is_file() else ""}, b""


def twice(root, args, upload):
    """What second_pass() of the last attempt found, None without one, and the end of what the second pass printed."""
    folder = run_folder(root, args["name"])
    file, log = (folder / f"twice-{last_attempt(folder)[0]}.{kind}" for kind in ("json", "log"))
    return {"record": json.loads(file.read_text(encoding="utf-8")) if file.is_file() else None,
            "log": log.read_text(encoding="utf-8", errors="replace")[-65536:] if log.is_file() else ""}, b""


def audited(folder, ticket, own):
    """With --audit: {"read": [files of the work folders that the run read, those that are inputs of its scope],
    "outside": [how many are neither those nor the run's `own`, spool or local files, the first OUTSIDE names]}."""
    if not ticket["audit"]:
        return {}
    read = {line for p in (folder / "audit").glob("opened-*.txt")
            for line in p.read_text(encoding="utf-8", errors="surrogateescape").splitlines()}
    others = read.difference(own)
    inputs = {r for r in others if in_scope(r, ticket["patterns"])}
    outside = sorted(r for r in others - inputs if classify(r, ticket["adopt"]) not in ("spool", "local"))
    return {"read": [len(read), len(inputs)], "outside": [len(outside), outside[:OUTSIDE]]}


def over(root, name):
    """The folder of a run that is not queued or running."""
    folder = run_folder(root, name)
    state = settle(root, folder)
    if state in ("queued", "running"):
        raise Refused(f"{name} is {state}", code=5)
    return folder


def archive_path(root, name, what):
    return root / "staging" / f"pack-{name}-{what}.tar.gz"


def pack(root, args, upload):
    """Archive what goes back of a run: with `what` "spool" its spool files, with "results" its logs and, for a
    search, the classes adopt and held. The record is kept, so the same call again gives the same archive; `again`
    makes a new one. With `plan` only the sizes are told."""
    name, what = args["name"], args["what"]
    folder = over(root, name)
    ticket, (n, _) = ticket_of(folder), last_attempt(folder)
    record_file, archive = folder / f"pack-{what}.json", archive_path(root, name, what)
    if record_file.is_file() and not args.get("again") and not args.get("plan"):
        record = json.loads(record_file.read_text(encoding="utf-8"))
        if record["attempt"] == n and (archive.is_file() or fetched(folder) or record.get("spooled")):
            return record, b""
    if what == "results" and fetched(folder):
        raise Refused(f"{name} is {fetched(folder)}: its archive is gone", code=4)
    own = {rel: classify(rel, ticket["adopt"]) for rel in own_files(root, folder)}
    spool = [rel for rel in own if own[rel] == "spool"]
    record = {"attempt": n, "spool": [len(spool), sum(stamp(root, rel)[0] for rel in spool)]}
    if args.get("plan"):
        return record, b""
    back = spool if what == "spool" else [r for r in own if own[r] in ("adopt", "held")] if ticket["kind"] == "search" else []
    folders = {}
    for rel in own:
        if own[rel] != "local":
            top = "/".join(rel.split("/")[:2])
            folders[top] = folders.get(top, 0) + 1
    members = {}
    with tarfile.open(archive, mode="w:gz", compresslevel=6) as tar:
        def add(name, path):
            data = path.read_bytes()
            member = tarfile.TarInfo(name)
            member.size, member.mtime = len(data), path.stat().st_mtime
            tar.addfile(member, io.BytesIO(data))
            return [len(data), hashlib.sha256(data).hexdigest()]
        for rel in sorted(back):
            members[rel] = add(rel, root / rel)
        for path in sorted(folder.glob("attempt-*.log")) + [folder / "junit.xml"] if what == "results" else []:
            if path.is_file():
                add(f"run/{path.name}", path)
    with open(archive, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    aside = (p.relative_to(folder / "broken") for p in (folder / "broken").rglob("*") if p.is_file())
    record.update(sha256=sha, size=archive.stat().st_size, members=members, folders=folders,
                  aside=sum(not (root / rel).exists() for rel in aside),  # set_aside_broken(), and not written again
                  never=sorted(rel for rel in own if own[rel] == "never"), **audited(folder, ticket, own))
    if what == "results":
        write_json(folder / "files.json", {rel: stamp(root, rel) for rel in own})
    write_json(record_file, record)
    return record, b""


def file_stamp(path):
    s = path.stat()
    return [s.st_size, s.st_mtime_ns, s.st_ino]


def finished(path, stamp):
    """The bytes of a .json file that nobody is writing any more, else None; `stamp` is its file_stamp(). The tools
    write results in place, and no piece of a JSON object that lacks its end parses."""
    if time.time() - stamp[1] / 1e9 < SETTLED:
        return None
    data = path.read_bytes()
    if file_stamp(path) != stamp or len(data) != stamp[0]:
        return None
    try:
        json.loads(data)
    except ValueError:
        return None
    return data


def live(root, args, upload):
    """The finished results (class adopt, .json) of a run that is not fetched, while it is running too. The upload is
    {relative path: [sha256, file_stamp() or None]} of what the Mac has seen of them: a file with that stamp is not read
    again. `files`: [path, size, sha256, mtime, stamp] of the others, up to `limit` bytes and at least one, their bytes
    one after the other in the download (gzip); `known`: {path: stamp} of those that were read and have the sha256 the
    Mac knows; `left`: how many more are ready; `writing`: how many are not finished(). No lock, and nothing is written,
    so a call that is cut costs nothing."""
    folder = run_folder(root, args["name"])
    if fetched(folder):
        raise Refused(f"{folder.name} is {fetched(folder)}", code=4)
    seen, ticket, state = json.loads(gzip.decompress(upload)), ticket_of(folder), run_state(folder)
    if state == "died":  # its runner may have written the exit code and gone after run_state() had read the record
        state = run_state(folder)
    n, record = last_attempt(folder)
    files, parts, known, size, left, writing = [], [], {}, 0, 0, 0
    for rel in sorted(own_files(root, folder)):
        if not rel.endswith(".json") or classify(rel, ticket["adopt"]) != "adopt":
            continue
        sha_there, stamp_there = seen.get(rel, (None, None))
        try:
            stamp_now = file_stamp(root / rel)
            if stamp_now == stamp_there:
                continue
            data = finished(root / rel, stamp_now)
            mtime = (root / rel).stat().st_mtime
        except FileNotFoundError:  # it went away since the folders were read
            continue
        if data is None:
            writing += 1
            continue
        sha = hashlib.sha256(data).hexdigest()
        if sha == sha_there:
            known[rel] = stamp_now
            continue
        if left or files and size + len(data) > args["limit"]:
            left += 1
            continue
        files.append([rel, len(data), sha, mtime, stamp_now])
        parts.append(data)
        size += len(data)
    return {"state": state, "attempt": n, "exit": record.get("exit"), "files": files, "known": known, "left": left,
            "writing": writing}, gzip.compress(b"".join(parts))


def chunk(root, args, upload):
    run_folder(root, args["name"])
    with open(archive_path(root, args["name"], args["what"]), "rb") as f:
        f.seek(args["n"] * CHUNK)
        return {}, f.read(CHUNK)


def rewritten(root, folder):
    """What the run wrote and somebody wrote again after its end. Told by the snapshot of the first run that began
    later; without one, every file that changed after the end counts."""
    if not (folder / "before.json.gz").is_file() or last_run(folder) is None:
        return []
    before, now, (end, following) = read_before(folder), snapshot(root), run_end(root, folder)
    if not following:
        return [rel for rel in now if now[rel] != before.get(rel) and now[rel][1] > end * 1e9]
    after = read_before(following)
    return [rel for rel, s in after.items()
            if s != before.get(rel) and s[1] <= end * 1e9 and rel in now and now[rel] != s]


def discard(root, folder):
    """Move what the run wrote and nobody has written since to the trash, logs and other local files aside, with the
    folders that this leaves empty. {"moved": files, "n": trash folder, "kept": files that changed since}. Nothing
    for a gate beside a search: the files may be the search's."""
    if beside_a_search(folder):
        return {"moved": 0, "n": None, "kept": 0}
    adopt = ticket_of(folder)["adopt"]
    own, again = ([rel for rel in rels if classify(rel, adopt) in ("spool", "adopt", "held")]
                  for rels in (own_files(root, folder), rewritten(root, folder)))
    n = to_trash(root, {rel: root / rel for rel in own}) if own else None
    for rel in own:
        for parent in list(Path(rel).parents)[:-2]:  # not the work folder, nor the root
            try:
                (root / parent).rmdir()
            except OSError:  # something is in it, or it is gone
                break
    return {"moved": len(own), "n": n, "kept": len(again)}


def close(root, folder, word):
    for what in ("results",) if word == "fetched" else ("results", "spool"):
        archive_path(root, folder.name, what).unlink(missing_ok=True)
    untree(root, {"name": folder.name}, b"")
    (folder / "fetched").write_text(word + "\n", encoding="utf-8")


@alone
def shipped(root, args, upload):
    """The Mac has verified every file of `attempt`: the run is done with, unless it was resumed since. What an overlap
    canary wrote is only a copy of what the Mac has, so it goes to the trash; the same call again tells the same."""
    folder = over(root, args["name"])
    done = folder / "discarded.json"
    if not fetched(folder):
        if last_attempt(folder)[0] != args["attempt"]:
            raise Refused(f"{folder.name} was resumed since attempt {args['attempt']} was packed", code=5)
        if (ticket_of(folder).get("canary") or "").startswith("overlap="):
            write_json(done, discard(root, folder))
        close(root, folder, "fetched")
    return json.loads(done.read_text(encoding="utf-8")) if done.is_file() else {}, b""


@alone
def drop(root, args, upload):
    """End a run whose results nobody wants. discard() moves what it wrote to the trash."""
    folder, gone = over(root, args["name"]), {}
    if not fetched(folder):
        write_json(folder / "files.json", {rel: stamp(root, rel) for rel in own_files(root, folder)})
        gone = discard(root, folder)
        close(root, folder, "dropped")
    return {"fetched": fetched(folder), **gone}, b""


def spooled(root, args, upload):
    """The Mac has the spool files of the run: move them out of the spool, where a later run would find them."""
    folder = over(root, args["name"])
    record_file = folder / "pack-spool.json"
    record = json.loads(record_file.read_text(encoding="utf-8"))
    out = root / "afk-work" / "history" / f"outbox-{folder.name}"
    out.mkdir(exist_ok=True)
    for rel in record["members"]:
        if (root / rel).is_file():
            os.replace(root / rel, out / Path(rel).name)
    write_json(record_file, {**record, "spooled": True})
    archive_path(root, folder.name, "spool").unlink(missing_ok=True)
    return {}, b""


def suspect(root, args, upload):
    """A battle of the run came out differently when it was played again: say so in the ticket, for `runs`."""
    folder = over(root, args["name"])
    write_json(folder / "ticket.json", {**ticket_of(folder), "suspect": True})
    return {}, b""


def stop(root, args, upload):
    """End attempt `attempt` (default: the last) with everything it started. One that has not begun never will. Of one that
    is over, `left` has the processes that outlived its leader: they are named and not ended, because the leader's number
    may have been another process's meanwhile."""
    folder = run_folder(root, args["name"])
    try:
        last, _ = sound_attempt(folder)
    except (OSError, ValueError) as e:  # pc.py on the PC itself has looked before, and says how to find the process
        raise ValueError(f"the record of {folder.name} cannot be read ({e}), so nothing was stopped; leave it as it is: "
                         f"`drop {folder.name} --keep` ends the run, and names what is live of it and must be ended first; do "
                         "not resume it") from e
    n = args.get("attempt") or last or 1
    record_file = folder / f"attempt-{n}.json"

    def no_runner():
        return not record_file.exists() or reserved(read_record(record_file))
    if no_runner():
        if take(folder, n):
            write_json(record_file, {"state": "stopped"})
            return {"stopped": True}, b""
        for _ in range(50):  # its runner has just begun
            if not no_runner():
                break
            time.sleep(0.1)
        else:  # taken, and gone before it could write
            write_json(record_file, {"state": "stopped"})
            return {"stopped": True}, b""
    if "pid" in (record := last_attempt(folder)[1]):
        process_number(record["pid"])  # before anything says that the run is over
    if settle(root, folder) not in ("queued", "running"):
        return {"stopped": False, "left": left_of(last_attempt(folder)[1])}, b""
    (folder / f"stop-{n}").touch()
    pid = last_attempt(folder)[1]["pid"]
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process_number(pid), s)
        except (ProcessLookupError, PermissionError):  # it is gone (macOS: PermissionError for a zombie)
            pass
        end = time.monotonic() + GRACE
        while group_size(pid) and time.monotonic() < end:
            time.sleep(0.1)
        if not group_size(pid):
            break
    else:
        raise RuntimeError(f"{group_size(pid)} processes are left after SIGKILL")
    record = last_attempt(folder)[1]
    record.setdefault("ended", clock(root, snapshot(root)))
    if "began" in record:
        record.setdefault("seconds", record["ended"] - record["began"])
    write_json(record_file, {**record, "state": "stopped"})
    set_aside_broken(root, folder)
    return {"stopped": True}, b""


@alone
def resume(root, args, upload):
    """The number of the next attempt, if the run may have one. Its record is written here, without a `pid`, so that
    the run is active before its runner is there. The same call again finds that attempt until a runner took it."""
    folder = run_folder(root, args["name"])
    state, (n, record) = settle(root, folder), last_attempt(folder)
    if reserved(record) and not (folder / f"attempt-{n}.lock").exists():
        return {"attempt": n}, b""
    if state in ("queued", "running"):
        raise Refused(f"{folder.name} is {state}", code=5)
    if state == "ended" and record["exit"] == 0:
        raise Refused(f"{folder.name} ended with exit 0: there is nothing to resume", code=4)
    if (folder / "fetched").exists():
        raise Refused(f"{folder.name} is fetched: its tree is gone", code=4)
    refuse_a_second_run(active_runs(root), None)
    refuse_the_same_floors(root, folder.name, ticket_of(folder).get("floors"))
    if (folder / "before.json.gz").is_file():  # it ran before
        fetch_first(root, folder, ran_since(root, folder, float("inf")))
    write_json(folder / f"attempt-{n + 1}.json", {"state": "queued"})
    return {"attempt": n + 1}, b""


@alone
def threads(root, args, upload):
    """Hold everything of ours to `n` processors, live processes too; 0 lifts the cap. Returns what info() says of it."""
    n, processors = args["n"], os.cpu_count()
    if usable() is None:
        raise Refused(f"processors cannot be capped on {sys.platform}: it takes a Linux helper", code=2)
    if not 0 <= n <= processors:
        raise Refused(f"{n} is not from 1 to {processors}, the PC's processors (0 lifts the cap)", code=2)
    if n and not shutil.which("taskset"):
        raise Refused("the PC has no `taskset` (package util-linux)", code=2)
    if not n:
        (root / CAP).unlink(missing_ok=True)
    python = shlex.quote(sys.executable)
    wrapper = CAPPED % (shlex.quote(str(root / CAP)), python, python)
    for rel, text, mode in ((WRAPPER, wrapper, 0o755), *([(CAP, f"{n}\n", 0o644)] if n else [])):
        part = root / f"{rel}.{os.getpid()}"
        with open(part, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        part.chmod(mode)
        os.replace(part, root / rel)
    want = set(range(n or processors))
    os.sched_setaffinity(0, want)  # this call began under the cap before
    for wait in (0, LATER):
        time.sleep(wait)
        walk(want, lambda: ours([root, args["tests"]]))
    return {"processors": processors, **cap_facts(root, args["tests"])}, b""


def sweep(root, args, upload):
    """Where captures are that the Mac would not send as they are, below the root and `roots` (absolute paths). The
    upload has `full`, {sha256: size} of the Mac's files that travel as other bytes, and `streams`, the entries of the
    streams in its manifest. Counts, and the first SWEPT names of each: `full`, files with such a sha256 under any
    name, and those that CAPTURES finds by name; `outside`, other files with the name of a stream (in any case) that are not an
    input in step, without empty ones, which hold no token; `archives`, by their suffix, without `before.json.gz` of a run, which attempt() writes: names, sizes and
    times; `unread`, folders and files that cannot be read."""
    told = json.loads(gzip.decompress(upload))
    full, streams, sizes = told["full"], told["streams"], set(told["full"].values())
    found = {kind: [] for kind in ("full", "outside", "archives", "unread")}
    root = root.resolve()

    def name(path):
        return os.path.relpath(path, root) if Path(path).is_relative_to(root) else str(path)
    tops = {root, *(Path(r).resolve() for r in args["roots"])}
    for top in sorted(t for t in tops if not tops & set(t.parents)):  # one inside another is walked with it
        for folder, _, files in os.walk(top, onerror=lambda e: found["unread"].append(name(e.filename))):
            for file in files:
                path = os.path.join(folder, file)
                rel, lower = name(path), file.lower()
                stream = lower.endswith(("_up.bin", "_dn.bin"))
                try:
                    s = os.lstat(path)
                    if not stat.S_ISREG(s.st_mode):
                        continue
                    sha = None
                    if stream or s.st_size in sizes:
                        with open(path, "rb") as f:
                            sha = hashlib.file_digest(f, "sha256").hexdigest()
                except FileNotFoundError:  # it went away since its folder was read
                    continue
                except OSError:
                    found["unread"].append(rel)
                    continue
                if sha in full or CAPTURES.search(lower):
                    found["full"].append(rel)
                elif stream and s.st_size and streams.get(rel) != [s.st_size, sha]:
                    found["outside"].append(rel)
                elif lower.endswith(ARCHIVES) and not fnmatch.fnmatchcase(rel, "runs/*/before.json.gz"):
                    found["archives"].append(rel)
    return {kind: [len(names), sorted(names)[:SWEPT]] for kind, names in found.items()}, b""


def slots_used(tests_root):
    """How many test processes the calls of `pc.py test` hold now, from outside: only reads."""
    used = 0
    for file in Path(tests_root).glob("slots/*") if tests_root else ():
        with open(file, encoding="utf-8") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                used += 1
    return used


@contextlib.contextmanager
def held(files, n, wait, busy):
    """Hold the flock of `n` of `files`, or of none: Refused with `busy` after `wait` seconds."""
    end = time.monotonic() + wait
    while True:
        got = []
        try:
            for file in files:
                f = open(file, "a", encoding="utf-8")  # no child inherits it
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    got.append(f)
                except BlockingIOError:
                    f.close()
                if len(got) == n:
                    yield
                    return
        finally:
            for f in got:
                f.close()
        if time.monotonic() >= end:
            raise Refused(busy, code=5)
        time.sleep(0.5)


def apart(root, run_root):
    """Tests run in a root of their own without work folders, where they skip what needs game data, as in CI. Nor may a
    link lead from a place of this root to another one."""
    run = Path(run_root).resolve()
    if root == run or run in root.parents or root in run.parents:
        raise Refused("the tests root is the run root, inside it or around it", code=2)
    for name in WORK_FOLDERS:
        if (root / name).exists():
            raise Refused(f"{root / name} lies beside the clone of the tests root, where tests must find no work folder: "
                          "look what it holds (a test may have made it) and move it away on the PC, or name another "
                          "`tests_root` in the PC config", code=2)
    clone = root / CLONE
    places = [root / "staging", root / "trees", root / "slots", root / "tmp", clone / ".git",
              clone / ".claude" / "worktrees"]
    for place in [*places, *(root / "tmp").glob("*"), *(clone / ".claude" / "worktrees").glob("*")]:
        if place.resolve() != place or (place == clone / ".git" and place.is_file()):  # a .git file names another place
            raise Refused(f"{place} leads out of its place in the tests root", code=2)


def mark_tests(root, run_root):
    """Make `root`, new or empty, a tests root: the mark is written before anything else is. pc.py runs this before the
    helper is there, so it is no verb."""
    root = root.resolve()
    apart(root, run_root)
    if (root / TESTS_MARK).is_file():
        return
    if root.exists() and (not root.is_dir() or any(root.iterdir())) \
            and not (root / TESTS_MARK).is_file():  # looked for again: another first call may have written it just now
        raise Refused("the tests root is not empty and was not made by pc.py test: name a new or empty folder as "
                      "`tests_root` in the PC config", code=2)
    root.mkdir(parents=True, exist_ok=True)
    (root / TESTS_MARK).write_text("made by scripts/pc.py test, which may remove what is in this folder\n",
                                   encoding="ascii")


def tests_only(root, run_root):
    """What each verb `t_*` asks first."""
    if not (root / TESTS_MARK).is_file():
        raise Refused("the folder has not the mark of a tests root: name a new or empty folder as `tests_root` in the "
                      "PC config", code=2)
    apart(root.resolve(), run_root)


def t_have(root, args, upload):
    """have(), and the commits that the snapshots here were made on: the Mac keeps no snapshot, so only these help it
    to send less."""
    tests_only(root, args["run_root"])
    reply, _ = have(root, args, upload)
    if (root / CLONE / ".git").exists():
        reply["tips"] += git(root / CLONE, "for-each-ref", "--format=%(parent)", "refs/tests").split()
    return reply, b""


@alone
def t_receive(root, args, upload):
    tests_only(root, args["run_root"])
    return receive(root, args, upload)


def test_tree(root, key):
    if not re.fullmatch(TREE_KEY, key):
        raise ValueError(f"bad key of a test tree: {key!r}")
    return root / CLONE / ".claude" / "worktrees" / f"test-{key}"


def test_tmp(root, key):
    """TMPDIR of a call, which no other tree and no run has."""
    return root / "tmp" / key / "t"


def tree_locks(root):
    return sorted(p for p in (root / "trees").glob("*.lock") if re.fullmatch(TREE_KEY, p.stem))


def check_out(root, key, commit):
    """Bring the tree of `key` to `commit`; ignored files (.venv) stay. One ref for each tree holds what it needs, so the
    pins of old snapshots do not pile up."""
    clone, path = root / CLONE, test_tree(root, key)
    try:
        if not (path / ".git").exists():
            raise RuntimeError("no tree yet")
        git(path, "checkout", "-q", "--detach", "--force", commit)
        git(path, "clean", "-ffdq")
    except RuntimeError:  # none yet, or a call that was cut left it unusable
        shutil.rmtree(path, ignore_errors=True)
        git(clone, "worktree", "prune")
        git(clone, "worktree", "add", "-q", "--detach", path, commit)
    git(clone, "update-ref", f"refs/tests/{key}", commit)
    git(clone, "update-ref", "-d", f"refs/mac/{commit[:12]}")


def remove_unused(root):
    """Remove the test trees that no call used for UNUSED seconds: [name, bytes] of each. The caller has asked
    tests_only(), so they are ours; one whose lock is held is in use."""
    gone = []
    for lock in tree_locks(root):
        path = test_tree(root, lock.stem)
        if not path.exists():
            continue
        with contextlib.suppress(Refused), held([lock], 1, 0, "in use"):
            if lock.stat().st_mtime > time.time() - UNUSED:
                continue
            size = sum(os.lstat(os.path.join(folder, f)).st_size for folder, _, files in os.walk(path) for f in files)
            shutil.rmtree(path, ignore_errors=True)
            shutil.rmtree(root / "tmp" / lock.stem, ignore_errors=True)
            git(root / CLONE, "worktree", "prune")
            git(root / CLONE, "update-ref", "-d", f"refs/tests/{lock.stem}")
            if not path.exists():
                gone.append([path.name, size])
    return gone


def end_group(pid, reap=lambda: None):
    """End what is left of the process group `pid`. `reap` reads the exit code of a leader that is our child."""
    process_number(pid)  # also when no such group is found
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
        reap()
        if not group_size(pid):
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):  # it is gone (macOS: PermissionError for a zombie)
            os.killpg(process_number(pid), s)
        end = time.monotonic() + GRACE
        while group_size(pid) and time.monotonic() < end:
            reap()
            time.sleep(0.1)


def with_tmpdir(folder, proc="/proc"):
    """The processes that were started with `folder`, a test_tmp(), or a folder below it as TMPDIR, this one left out. A
    test that starts runs gives each a TMPDIR of its own, below the call's."""
    folder = Path(folder)
    root = folder.parent.parent.parent  # not parents[2], which a short path has not
    if not (re.fullmatch(TREE_KEY, folder.parent.name) and folder == test_tmp(root, folder.parent.name)
            and (root / TESTS_MARK).is_file()):
        raise ValueError(f"not the TMPDIR of a test call: {str(folder)!r}")
    want, found = f"TMPDIR={folder}".encode(), []
    if os.path.isdir(f"{proc}/self"):
        for pid in filter(str.isdecimal, os.listdir(proc)):
            with contextlib.suppress(OSError):  # another user's, or it has ended
                with open(f"{proc}/{pid}/environ", "rb") as f:
                    if any(v == want or v.startswith(want + b"/") for v in f.read().split(b"\0")):
                        found.append(int(pid))
    else:  # macOS, for the tests: the variables stand behind the command, a space between two
        out = subprocess.run(["ps", "-A", "-ww", "-E", "-o", "pid=,command="], capture_output=True,
                             stdin=subprocess.DEVNULL).stdout
        found = [int(line.split()[0]) for line in out.splitlines()
                 if b" " + want + b" " in line + b" " or b" " + want + b"/" in line]
    return [pid for pid in found if pid != os.getpid()]


def end_strays(folder):
    """End what the tests of a call left in sessions of their own: end_group() does not reach it."""
    end = time.monotonic() + GRACE
    while (left := with_tmpdir(folder)) and time.monotonic() < end:  # again: one may have started another
        for pid in left:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(process_number(pid), signal.SIGKILL)
        time.sleep(0.1)


def end_left(root, key):
    """End what a killed call of the tree `key` left. The caller holds the tree's lock, so no call is at work there."""
    record = root / "trees" / f"{key}.json"
    if record.exists():
        left = json.loads(record.read_text(encoding="utf-8"))
        if left["start"] and pid_start(left["pid"]) == left["start"]:  # the number may belong to another process now
            end_group(left["pid"])
    end_strays(test_tmp(root, key))
    record.unlink(missing_ok=True)


SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def leave(number, frame):
    """The first signal ends the call through every `finally`; the ones after it change nothing."""
    for s in SIGNALS:
        signal.signal(s, signal.SIG_IGN)
    sys.exit(128 + number)


def guarded(argv, tree, env, log, record, end):
    """Run `argv` as a process group: its exit code, or None when it had to be ended at `end`. Nothing that it started
    is left, however this ends; `record` names the group for the next call, should this process be killed."""
    child = subprocess.Popen([str(a) for a in argv], cwd=tree, env=env, stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)
    try:
        write_json(record, {"pid": child.pid, "start": pid_start(child.pid)})
        while time.monotonic() < end:
            with contextlib.suppress(subprocess.TimeoutExpired):
                return child.wait(max(0, min(1, end - time.monotonic())))
            sys.stdout.buffer.write(b"\n")  # fails when the connection is cut
            sys.stdout.buffer.flush()
        return None
    finally:
        before = [signal.signal(s, signal.SIG_IGN) for s in SIGNALS]  # nothing may cut this short
        try:
            end_group(child.pid, child.poll)
            end_strays(env["TMPDIR"])  # fails when a test took the mark of the tests root away
        finally:
            record.unlink(missing_ok=True)
            for s, handler in zip(SIGNALS, before):
                signal.signal(s, handler)


def view_argv(run_root, folder, argv):
    """`argv` started by VIEW: it finds the work folders of `run_root` read-only in `folder`, which must not exist yet."""
    return [sys.executable, "-I", "-c", VIEW, str(folder), *(str(Path(run_root) / name) for name in WORK_FOLDERS), "--",
            *map(str, argv)]


def test_slots(run_root):
    """How many test processes all `pc.py test` calls may have together: the cap (`pc.py threads`), else every processor."""
    return min(cap_of(run_root) or os.cpu_count(), os.cpu_count())


def test_jobs(asked, slots):
    """The processes of one call: what it asks for, at most all; without a number half of them, so that two calls fit."""
    return min(asked, slots) if asked else max(1, slots // 2)


def t_run(root, args, upload):
    """Test `commit` in the tree of `key`: the compile lines, then scripts/pytest_parts.py with `select`. The download is
    gzip JSON: the log, and the junit file or null."""
    tests_only(root, args["run_root"])
    for s in SIGNALS:
        signal.signal(s, leave)
    key, most, tree = args["key"], test_slots(args["run_root"]), test_tree(root, args["key"])
    jobs = test_jobs(args["jobs"], most)
    for name in ("trees", "slots"):
        (root / name).mkdir(exist_ok=True)
    lock, record, tmp = root / "trees" / f"{key}.lock", root / "trees" / f"{key}.json", root / "tmp" / key
    slots = [root / "slots" / f"{n:02}" for n in range(most)]
    for other in tree_locks(root):  # a killed call gave its slots back, but its tests may go on
        if (root / "trees" / f"{other.stem}.json").exists():
            with contextlib.suppress(Refused), held([other], 1, 0, "in use"):
                end_left(root, other.stem)
    with held([lock], 1, args["wait"], "another test call of this worktree is at work on the PC"):
        os.utime(lock)
        end_left(root, key)
        with locked(root):
            try:
                removed = remove_unused(root)
                check_out(root, key, args["commit"])
            except RuntimeError as e:
                raise Refused("the test tree could not be prepared on the PC", str(e)) from None
        prepare_venv(tree, args["uv"])
        shutil.rmtree(tmp, ignore_errors=True)
        test_tmp(root, key).mkdir(parents=True)
        uv, junit = shutil.which(os.path.expanduser(args["uv"])), tmp / "junit.xml"
        python = tree / ".venv" / "bin" / "python"
        env = environment(PATH=f"{os.path.dirname(uv)}{os.pathsep}{os.environ.get('PATH', os.defpath)}", PYTHONUTF8="1",
                          TMPDIR=str(test_tmp(root, key)),
                          PYTEST_ADDOPTS=shlex.join([f"--junitxml={junit}", *args["options"]]))
        with held(slots, jobs, args["wait"], f"no room for {jobs} more test processes on the PC, which takes {most}"), \
                open(tmp / "log.txt", "wb") as log:
            began = time.monotonic()
            codes = []
            for argv in ([python, "-c", COMPILE],
                         [python, "-u", "scripts/pytest_parts.py", "--jobs", jobs, *args["select"]]):
                codes.append(guarded(argv, tree, env, log, record, began + args["max"]))
                if codes[-1] is None:
                    break
            seconds = time.monotonic() - began
    with open(tmp / "log.txt", "rb") as f:
        f.seek(max(0, f.seek(0, os.SEEK_END) - LOG_MOST))
        text = f.read().decode("utf-8", "replace")
    found = {"log": text, "junit": junit.read_text(encoding="utf-8") if junit.is_file() else None}
    return {"codes": codes, "seconds": seconds, "removed": removed}, gzip.compress(json.dumps(found).encode("ascii"))


VERBS = {"info": info, "init": init, "echo": echo, "blob": blob, "have": have, "receive": receive, "tree": tree,
         "untree": untree, "compare": compare, "apply": apply, "prune": prune, "runs": runs, "prepare": prepare,
         "look": look, "cross": cross, "twice": twice, "live": live, "stop": stop, "resume": resume, "pack": pack,
         "chunk": chunk, "shipped": shipped, "drop": drop, "spooled": spooled, "suspect": suspect, "sweep": sweep,
         "threads": threads, "t_have": t_have, "t_receive": t_receive, "t_run": t_run}


def answer(root, stdin):
    """Read one request and return (reply, download)."""
    request = json.loads(stdin.readline())
    upload = base64.b64decode(stdin.read())
    if len(upload) != request["bytes"] or hashlib.sha256(upload).hexdigest() != request["sha256"]:
        raise ValueError(f"the upload arrived damaged: {len(upload)} of {request['bytes']} bytes, or another sha256")
    if request["verb"] not in ("info", "threads"):
        refuse_uncapped(request["args"].get("run_root") or root)
    data, download = VERBS[request["verb"]](root, request["args"], upload)
    return {"ok": True, "data": data, "bytes": len(download),
            "sha256": hashlib.sha256(download).hexdigest()}, download


def respond(work):
    """Write what `work` returns, (reply, download), or how it failed."""
    try:
        reply, download = work()
    except Refused as e:
        reply, download = {"ok": False, "refused": e.code, "error": str(e), "traceback": e.detail}, b""
    except Exception as e:  # everything is reported to the Mac, which logs the traceback
        reply, download = {"ok": False, "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()}, b""
    sys.stdout.buffer.write((MARK + json.dumps(reply, ensure_ascii=True) + "\n").encode("ascii"))
    sys.stdout.buffer.write(base64.encodebytes(download))
    sys.stdout.buffer.flush()
    return 0 if reply["ok"] else 1


def main():
    if sys.argv[1:2] == ["run"]:
        return runner(sys.argv[2], int(sys.argv[3]))
    root = Path(__file__).resolve().parent.parent
    return respond(lambda: answer(root, sys.stdin.buffer))


if __name__ == "__main__":
    sys.exit(main())
