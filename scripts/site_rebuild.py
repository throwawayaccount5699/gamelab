"""Site rebuild: steps 1 to 5 of the site build in a copy, after an update of the engine code or the pack (WEB-1).

Why: the live cache cannot be rebuilt in place without an empty site, so the build runs in a copy of `WORK/web`. The
order and the arguments matter, and they were typed by hand from docs/web/README.md.

    .venv/bin/python scripts/site_rebuild.py CAPTURES... --acct NAME [--copy DIR] [--dry-run]

WORK is the main work folder; COPY defaults to `WORK/web-next`. The steps:
1. copy `WORK/web` to COPY: `site.db` with SQLite's backup call from a read-only connection (a row that is still in the
   write-ahead log comes along), the other files as they are, without the running site's state file and log;
2. `tools.web build --rebuild --dir COPY`;
3. `tools.web account CAPTURES --acct=NAME --dir COPY`, then a count: `stages`, `enemies`, `heroes` and `account` of the
   copy must all hold rows. That shows only that the copy is not empty (the live rows came along); the proof of the build
   is the exit codes of the steps. The command's exit code 3 is "written, with a remark" and goes on;
4. `tools.card_tables --check`, with the hot-update folder as GAMELAB_WORK_DIR when that is unset (it does not pick it itself);
5. `tools.starts`, which writes `mode_starts.json` in the live folder (in `web` below GAMELAB_WORK_DIR when that is set);
   that file and `battle_facts.json` go to COPY. The last act is the empty file `rebuild-ready` in COPY: a copy without it is
   not finished, whatever else it holds. It is empty so that it is there as a whole or not at all.

The script itself never renames, replaces, moves or deletes anything. When no process has the live database open,
SQLite may leave `site.db-wal` and `site.db-shm` in the live folder, although the script opens it read-only. By hand
afterwards: swap the two folders, `scripts/site_restart.py --force`, `tools.web cards`, `tools.web check`.

Exit codes: 0 COPY is ready (or `--dry-run` found nothing in the way); 1 a step failed: the last line names it, COPY stays
as it is and no later step runs; 2 refused before any work (no `WORK/web/site.db`, COPY exists or lies inside a checkout or
the live folder, a capture folder is missing, NAME is not registered); 130 or 143 stopped by SIGINT or SIGTERM (129 by
SIGHUP, 131 by SIGQUIT): the running child and its own children got the signal too, those that still ran GRACE seconds later
were killed, and the last line names the step. Every outside effect goes through one object (`Outside`), which the tests
replace, as in `scripts/site_restart.py`.
"""
import argparse
import contextlib
import os
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gamelab import accounts, paths  # noqa: E402

DB = "site.db"
READY = "rebuild-ready"  # the last file of a finished copy; the live folder holds it after a swap
NOT_COPIED = {DB, DB + "-wal", DB + "-shm", "serve-site.json", "serve-site.log", READY}  # of the top folder; DB has its own copy
TABLES = ("stages", "enemies", "heroes", "account")  # a site without rows in one of them has empty pages
STARTS, FACTS = "mode_starts.json", "battle_facts.json"
GRACE = 5  # seconds the child and its children have to end after a signal, before they are killed
POLL = 0.05  # seconds between two looks at a group that was asked to end
REMARK = 3  # `tools.web account`: the rows are written, with a remark
LEFT = ("left by hand: swap the two folders, `scripts/site_restart.py --force`, `python -m tools.web cards`, "
        "`python -m tools.web check`")
SIDE_FILES = f"SQLite may leave `{DB}-wal` and `{DB}-shm` in the live folder"


class Stopped(Exception):
    """A signal came while files were copied."""


class Outside:
    """Everything this script does outside its own process. The tests replace `run`."""
    child = None  # the running child
    stopped = None  # the first signal that asked the script to end
    kill_at = None  # when the grace time that began with it is over (time.monotonic)

    @contextlib.contextmanager
    def signals(self):
        """SIGTERM, SIGINT, SIGHUP and SIGQUIT are recorded and passed on to the running child, so that its wait returns. A
        SIGHUP or SIGQUIT that is ignored (nohup, a background shell) stays ignored."""
        before = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT)}
        for s in (signal.SIGHUP, signal.SIGQUIT):
            if before[s] == signal.SIG_IGN:
                del before[s]

        def handler(signum, frame):
            if not self.stopped:
                self.stopped, self.kill_at = signal.Signals(signum), time.monotonic() + GRACE
            self.pass_on(signum)
        try:
            for s in before:
                signal.signal(s, handler)
            yield
        finally:
            for s, old in before.items():
                signal.signal(s, old)

    def pass_on(self, signum):
        """Send a signal to the child's process group: the child and the processes it started."""
        if self.child is not None and self.child.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):  # it has just ended
                os.killpg(self.child.pid, signum)

    def run(self, argv, cwd, env):
        """Run a child to its end in a session of its own, its output on this terminal; its exit code. After a signal the
        child's process group has until `kill_at` to end; what still runs then is killed."""
        self.child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, start_new_session=True)
        if self.stopped:  # the signal came before `child` was set
            self.pass_on(self.stopped)
        while True:
            try:
                code = self.child.wait(1)
                break
            except subprocess.TimeoutExpired:
                if self.stopped and time.monotonic() >= self.kill_at:
                    self.pass_on(signal.SIGKILL)
        if self.stopped:
            self.end_group(self.child.pid)
        self.child = None
        return code

    def end_group(self, group):
        """Wait until the processes that a stopped child left in its group have ended; kill them at `kill_at`. The system
        gives the number of a group to no other process while a member lives."""
        with contextlib.suppress(ProcessLookupError, PermissionError):  # none is left (macOS: or only ended ones)
            while time.monotonic() < self.kill_at:
                os.killpg(group, 0)
                time.sleep(POLL)
            os.killpg(group, signal.SIGKILL)

    def copy_folder(self, src, dst):
        """Copy every file of `src` but NOT_COPIED to the new folder `dst`."""
        top = str(src)

        def copy(a, b):
            if self.stopped:
                raise Stopped
            return shutil.copy2(a, b)
        shutil.copytree(src, dst, copy_function=copy,
                        ignore=lambda folder, names: NOT_COPIED & set(names) if str(folder) == top else ())

    def copy_file(self, src, dst):
        shutil.copyfile(src, dst)

    def mark_ready(self, path):
        path.touch(exist_ok=False)

    def copy_db(self, src, dst):
        """A consistent copy of a database that another process may have open. Not `immutable=1`: that is wrong while another
        process writes. With `mode=ro` SQLite may leave the `-wal` and `-shm` files beside a database that nobody has open."""
        with contextlib.closing(sqlite3.connect(f"{src.as_uri()}?mode=ro", uri=True)) as a, \
                contextlib.closing(sqlite3.connect(dst)) as b:
            a.backup(b)

    def counts(self, path):
        """{table: rows} of TABLES, read-only."""
        with contextlib.closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def holder(path, folders):
    """The first of `folders` that is `path` or holds it, or None. The file system compares, so other letter case and links
    count; parts of `path` that do not exist yet are passed over."""
    path = path.resolve()
    for f in folders:
        if path.is_relative_to(f.resolve()) or any(p.exists() and p.samefile(f) for p in (path, *path.parents)):
            return f
    return None


def refusal(web, copy, captures, acct, keys):
    """Why nothing may start, or None. `keys` is the registry folder that the account step will read."""
    if not acct or acct.startswith("-"):
        return f"--acct {acct!r} is not an account name"
    if not (web / DB).is_file():
        return f"no {web / DB}: run `python -m tools.web build` first"
    if os.path.lexists(copy):
        return f"{copy} exists: move it aside or give another --copy"
    try:
        paths.ensure_outside_repo(copy)
    except paths.InsideRepoError as e:
        return str(e)
    inside = holder(copy, (web, ROOT, paths.main_checkout()))  # in a worktree ROOT is not the main checkout
    if inside:
        return f"{copy} is inside {'the live folder' if inside == web else inside}"
    missing = [str(c) for c in captures if not c.is_dir()]
    if missing:
        return f"no capture folder {missing[0]}"
    try:
        accounts.pick(accounts.load(keys), (), acct)
    except accounts.AccountError as e:  # its texts carry no uid
        return str(e)
    return None


def rebuild(captures, acct, copy=None, dry_run=False, ops=None, work=None, env=None, out=None):
    """Do steps 1 to 5; the exit code. `work` defaults to the main work folder, `env` to this process's environment."""
    out = out or sys.stdout
    ops = ops or Outside()
    env = dict(os.environ if env is None else env)
    set_work = env.pop(paths.WORK_DIR_ENV, None)
    if set_work:  # read here once, as `paths._folder` reads it: the children run in another folder than the caller's
        env[paths.WORK_DIR_ENV] = str(Path(set_work).expanduser().resolve())
    if work is None:
        from tools import capture_coverage  # the main work folder, whatever GAMELAB_WORK_DIR says
        work = capture_coverage.main_work()
    work = Path(work).absolute()
    web = work / "web"
    copy = Path(copy).absolute() if copy is not None else work / "web-next"
    captures = [Path(c).absolute() for c in captures]  # the children run in this checkout, not in the caller's folder

    def say(line):
        print(line, file=out, flush=True)  # before the child's own output

    def fail(step, reason=None):
        if ops.stopped:
            with contextlib.suppress(OSError):  # after SIGHUP the terminal may be gone
                say(f"site rebuild: stopped by {ops.stopped.name} in step {step}; {copy} is left as it is")
            return 128 + ops.stopped
        say(f"site rebuild: step {step} failed: {reason}; {copy} is left as it is")
        return 1

    card_env = dict(env)
    hot = paths.hotupdate_work_dir(work)
    if paths.WORK_DIR_ENV not in env and hot.is_dir():
        card_env[paths.WORK_DIR_ENV] = str(hot)
    # `tools.web` picks the same folder as `card_env` by itself, and reads the registry there
    why = refusal(web, copy, captures, acct, Path(card_env.get(paths.WORK_DIR_ENV, work)) / "keys")
    if why:
        say(f"site rebuild: {why}")
        return 2

    # `tools.starts` writes below GAMELAB_WORK_DIR when that is set, else below the main work folder
    starts = Path(env.get(paths.WORK_DIR_ENV, work)) / "web" / STARTS
    children = {
        2: (["-m", "tools.web", "build", "--rebuild", "--dir", str(copy)], env),
        3: (["-m", "tools.web", "account", *map(str, captures), f"--acct={acct}", "--dir", str(copy)], env),
        4: (["-m", "tools.card_tables", "--check"], card_env),
        5: (["-m", "tools.starts"], env)}

    def steps():
        say(f"step 1: copy {web} to {copy}")
        if not dry_run:
            try:
                ops.copy_folder(web, copy)
                ops.copy_db(web / DB, copy / DB)
            except (OSError, sqlite3.Error, Stopped) as e:  # shutil.Error is an OSError
                return fail(1, f"{type(e).__name__}: {str(e)[:300]}")
            if ops.stopped:
                return fail(1)

        for step, (args, child_env) in children.items():
            say(f"step {step}: python {shlex.join(args)}")
            if dry_run:
                continue
            code = ops.run([sys.executable, *args], ROOT, child_env)
            if ops.stopped:
                return fail(step)
            if step == 3 and code == REMARK:
                say("step 3: written, with a remark (above)")
            elif code:
                return fail(step, f"exit code {code}")
            if step == 3:
                try:
                    rows = ops.counts(copy / DB)
                except sqlite3.Error as e:
                    return fail(3, f"cannot count the rows of the copy ({e})")
                empty = [t for t, n in rows.items() if not n]
                if empty:
                    return fail(3, f"no rows in {', '.join(empty)}")
                say(f"the copy is not empty ({', '.join(f'{t} {n:,}' for t, n in rows.items())}); "
                    "the proof of the build is the exit codes of the steps")

        say(f"step 5: copy {STARTS} and {FACTS} to {copy}")
        if dry_run:
            say(f"dry run: nothing was done; {LEFT}")
            return 0
        try:
            ops.copy_file(starts, copy / STARTS)
            if (web / FACTS).is_file():
                ops.copy_file(web / FACTS, copy / FACTS)
            if ops.stopped:
                return fail(5)
            ops.mark_ready(copy / READY)  # the last act: a signal from here on finds a finished copy
        except OSError as e:
            return fail(5, f"{type(e).__name__}: {e}")
        with contextlib.suppress(OSError):  # the copy is finished, also when the terminal is gone
            say(f"site rebuild: {copy} is ready and holds `{READY}`; {SIDE_FILES}; {LEFT}")
        return 0

    with ops.signals():
        return steps()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("captures", nargs="+", help="capture folders holding a login reply and a stage battle of the account")
    ap.add_argument("--acct", required=True, metavar="NAME", help="the account's registered name")
    ap.add_argument("--copy", metavar="DIR", help="the new folder (default: web-next in the main work folder)")
    ap.add_argument("--dry-run", action="store_true", help="check and print the steps, do nothing")
    a = ap.parse_args(argv)
    return rebuild(a.captures, a.acct, copy=a.copy, dry_run=a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
