"""Site restart: move the local stage browser's site to `origin/main` and restart it (ENV-4).

Why: the site (`tools.web serve`, WEB-1) runs from its own worktree, `.claude/worktrees/site`, on `origin/main`, and
every merge that changes it needs the same hand steps: fetch, stop the old process, move the worktree, start it with
this Mac's Tailscale name, wait until it answers. The scratch `serve-site.sh` did only the start, in a retry loop,
and died with the shell that ran it. This does the whole chore once and leaves the site running in its own session.

    .venv/bin/python scripts/site_restart.py [--port 8765] [--force] [--no-fetch] [--wait 60] [--dry-run]

What it does, in this order: `git fetch origin` in the main checkout; checks that change nothing (the worktree
exists, is detached and clean); finds the one listener on the port and stops it with SIGTERM only when its command
line holds `-m tools.web serve`; `git checkout --detach <sha>` in the worktree, where `<sha>` is the commit the checks
read as `origin/main` (when another session fetches in between, the worktree still lands on the commit that the
`uv sync` decision, the output and the state file name); `uv sync --locked` there when `uv.lock` or `pyproject.toml`
changed or its `.venv` is missing; `scripts/webui_build.py` there, which builds the React bundle when a source changed,
with `--install` first when Node's packages are missing or of another version; waits until the port can be bound (WEB-17: the server does not reuse an address, so
connections that were just closed hold the port for about half a minute, and `lsof` does not list them); starts
`tools.web serve` detached; waits for a 200 from `/lore`, a drawn page; writes
`WORK/web/serve-site.json` (pid, sha, port, started). The site's output goes to `WORK/web/serve-site.log`. When the
state file, the listener, `origin/main` and the worktree already agree and the site answers, it prints
` (already current)` and stops nothing (`--force` restarts anyway).

Allow-host: `GAMELAB_WEB_ALLOW_HOST`, when set (even empty), is passed on unchanged. Else the Tailscale CLI is asked
for this Mac's name, which goes only into the child's environment: this script never prints or stores it.

Output, at most 3 lines: `site worktree: <old7> -> <new7>` (or `<sha7>, unchanged`), `allow-host: ...`,
`site: <sha7> on <port>, pid N`. `--dry-run` prints what it would stop, move and start, and changes nothing (no
fetch either).

Exit codes: 0 the site runs on the new commit (or `--dry-run` found nothing in the way); 1 refused or failed, the
reason in one line; 2 bad use (`--port` outside 1 to 65535, `--wait` below 1).

It never retries, never sends SIGKILL, and never stops a process whose command line is not `-m tools.web serve`.
Every outside effect goes through one object (`Outside`), which the tests replace, as `scripts/land.py` injects `gh`.
"""
import argparse
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import paths  # noqa: E402

DEFAULT_PORT = 8765
ALLOW_ENV = "GAMELAB_WEB_ALLOW_HOST"
SERVE = "-m tools.web serve"  # what the listener's command line must hold before it is stopped
TAILSCALE_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
STOP_WAIT = 20  # seconds for the old process to exit and free the port after SIGTERM
LOG_NAME = "serve-site.log"
STATE_NAME = "serve-site.json"
HEALTH = "http://127.0.0.1:{port}/lore"  # a drawn page: a static file answers without the React bundle too
RUN_TIMEOUT = 600  # one git, uv, lsof, ps or tailscale call


class Outside:
    """Everything this script does outside its own process. The tests pass a fake with the same methods."""

    def __init__(self):
        self._children = {}

    def run(self, argv, cwd=None):
        """Run a command to its end: (exit code, its stdout; on a failure its stdout and stderr)."""
        try:
            p = subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", stdin=subprocess.DEVNULL, timeout=RUN_TIMEOUT)
        except FileNotFoundError:
            return 127, f"{Path(str(argv[0])).name} is not installed"
        except subprocess.TimeoutExpired:
            return 124, f"no answer in {RUN_TIMEOUT} s"
        except OSError as e:
            return 126, e.strerror or type(e).__name__
        return p.returncode, p.stdout if p.returncode == 0 else p.stdout + p.stderr

    def spawn(self, argv, cwd, env, log):
        """Start a process in its own session, stdin closed, stdout and stderr to `log` (truncated); its pid."""
        with open(log, "wb") as f:
            child = subprocess.Popen([str(a) for a in argv], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        self._children[child.pid] = child
        return child.pid

    def alive(self, pid):
        child = self._children.get(pid)
        if child is not None:  # our own child stays a zombie until it is reaped: ask the Popen object
            return child.poll() is None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def term(self, pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass  # gone already, or not ours: the wait after it says which

    def get(self, url):
        """The HTTP status of a GET, or None when nothing answered. No proxy: the URL is loopback."""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(url, timeout=3) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (OSError, ValueError, http.client.HTTPException):
            return None

    def can_bind(self, port):
        """Whether the site could listen on the port now: the bind of `gamelab.web.server` itself, on 127.0.0.1 and without reuse."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                return False
        return True

    sleep = staticmethod(time.sleep)
    now = staticmethod(time.time)


def _last(text):
    """The last line of a command's output that says something, cut short."""
    lines = [x.strip() for x in str(text).splitlines() if x.strip()]
    return lines[-1][:160] if lines else "no output"


def listeners(ops, port):
    """(pids listening on the TCP port, None), or (None, why) when lsof itself failed. lsof exits 1 with no
    output when nothing listens."""
    code, text = ops.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fp"], None)
    pids = sorted({int(x[1:]) for x in text.splitlines() if x[:1] == "p" and x[1:].isdigit()})
    if code and not pids and text.strip():
        return None, _last(text)
    return pids, None


def read_state(path):
    """The state file as a dict, or {} when it is missing or not what this script wrote."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def allow_host(ops, env):
    """(name for the child's environment or None, what to print after `allow-host: `). The name is never printed."""
    if ALLOW_ENV in env:
        return None, "from the environment"
    cli = shutil.which("tailscale") or TAILSCALE_APP
    code, text = ops.run([cli, "status", "--json"], None)
    if code:
        return None, "none"
    try:
        name = json.loads(text)["Self"]["DNSName"]
    except (ValueError, KeyError, TypeError):
        return None, "none"
    if not isinstance(name, str):
        return None, "none"
    name = name[:-1] if name.endswith(".") else name
    if not name or any(c.isspace() or c == "," for c in name):
        return None, "none"
    return name, "1 name (tailscale)"


def log_tail(log, env):
    """The log's last line, with any allow-host name in it replaced: this script prints no host name."""
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            line = _last(f.read())
    except OSError:
        return "no log"
    for name in env.get(ALLOW_ENV, "").split(","):
        if name.strip():
            line = line.replace(name.strip(), "<allow-host>")
    return line


def restart(port=DEFAULT_PORT, force=False, fetch=True, wait=60, dry_run=False, ops=None, main=None, work=None,
            env=None, out=None):
    """Do the chore; the exit code. `main` and `work` default to the main checkout and the main work folder,
    `env` to this process's environment."""
    out = out or sys.stdout
    ops = ops or Outside()
    env = dict(os.environ if env is None else env)

    def say(line):
        print(line, file=out)

    def fail(reason):
        say(f"site restart: {reason}")
        return 1

    # 1. paths
    main = Path(main) if main is not None else paths.main_checkout()
    if work is None:
        from tools import capture_coverage  # the main work folder, whatever GAMELAB_WORK_DIR says
        work = capture_coverage.main_work()
    tree = main / ".claude" / "worktrees" / "site"
    try:
        web = paths.ensure_outside_repo(Path(work) / "web")
    except paths.InsideRepoError as e:
        return fail(str(e))
    log, state_path = web / LOG_NAME, web / STATE_NAME
    python = tree / ".venv" / "bin" / "python"
    url = HEALTH.format(port=port)

    # 2. fetch
    if fetch and not dry_run:
        code, text = ops.run(["git", "fetch", "origin", "--quiet"], main)
        if code:
            return fail(f"git fetch origin failed ({_last(text)}); nothing stopped")

    # 3. checks, before anything is changed
    if not tree.is_dir():
        return fail("no site worktree: run `git worktree add --detach .claude/worktrees/site origin/main` in the "
                    "main checkout, then `uv sync` in it")
    if not web.is_dir():
        return fail(f"no site folder {web}: run `.venv/bin/python -m tools.web build` first")
    code, text = ops.run(["git", "symbolic-ref", "-q", "HEAD"], tree)
    if code == 0:
        return fail("the site worktree is on a branch, not detached: run `git checkout --detach origin/main` in it")
    if code != 1:
        return fail(f"cannot read the site worktree's HEAD ({_last(text)})")
    code, text = ops.run(["git", "status", "--porcelain"], tree)
    if code or text.strip():
        return fail("the site worktree has uncommitted changes or git status failed; nothing stopped")
    code, new = ops.run(["git", "rev-parse", "origin/main"], main)
    if code or not new.strip():
        return fail(f"cannot read origin/main ({_last(new)})")
    code, old = ops.run(["git", "rev-parse", "HEAD"], tree)
    if code or not old.strip():
        return fail(f"cannot read the site worktree's HEAD ({_last(old)})")
    new, old = new.strip(), old.strip()

    # 4. the listener
    pids, why = listeners(ops, port)
    if pids is None:
        return fail(f"cannot list the listeners on port {port} ({why}); nothing stopped")
    if len(pids) > 1:
        return fail(f"{len(pids)} processes listen on port {port}; nothing stopped")
    pid = pids[0] if pids else None
    if pid is not None:
        _, command = ops.run(["ps", "-o", "command=", "-p", str(pid)], None)
        if SERVE not in command:
            return fail(f"port {port} is held by pid {pid}, which is not `{SERVE}`; nothing stopped")

    # 5. already current
    if not force and pid is not None and old == new:
        state = read_state(state_path)
        if state.get("pid") == pid and state.get("sha") == new and ops.get(url) == 200:
            say(f"site: {new[:7]} on {port}, pid {pid} (already current)")
            return 0

    sync = False
    if old != new:  # a read: exit 0 means neither file differs
        sync = ops.run(["git", "diff", "--quiet", old, new, "--", "uv.lock", "pyproject.toml"], tree)[0] != 0
    sync = sync or not python.exists()

    if dry_run:
        say(f"dry run: would stop pid {pid} (`{SERVE}` on port {port})" if pid is not None
            else f"dry run: nothing listens on port {port}, nothing to stop")
        moved = f"would move {old[:7]} -> {new[:7]}" if old != new else f"{new[:7]}, unchanged"
        say(f"dry run: site worktree: {moved}" + (", then run `uv sync --locked`" if sync else ""))
        say(f"allow-host: {allow_host(ops, env)[1]}")
        say(f"dry run: would start `.venv/bin/python {SERVE} --port {port}` in the site worktree")
        return 0

    # 6. stop
    if pid is not None:
        ops.term(pid)
        deadline = ops.now() + STOP_WAIT
        while ops.alive(pid) or listeners(ops, port)[0] != []:
            if ops.now() >= deadline:
                return fail(f"pid {pid} did not exit and free port {port} in {STOP_WAIT} s; nothing started")
            ops.sleep(0.5)

    # 7. move, to the commit read in step 3: `origin/main` may have moved since (another session's fetch)
    if old != new:
        code, text = ops.run(["git", "checkout", "--detach", new], tree)
        if code:
            return fail(f"git checkout --detach {new[:7]} failed in the site worktree ({_last(text)}); "
                        "the site is stopped")
        say(f"site worktree: {old[:7]} -> {new[:7]}")
    else:
        say(f"site worktree: {new[:7]}, unchanged")
    if sync:
        code, text = ops.run(["uv", "sync", "--locked"], tree)
        if code:
            return fail(f"uv sync --locked failed in the site worktree ({_last(text)}); the site is stopped")

    build = [str(python), "scripts/webui_build.py"]
    code, text = ops.run(build, tree)
    if code == 3:  # the packages are missing or of another version
        code, text = ops.run([*build, "--install"], tree)
        if not code:
            code, text = ops.run(build, tree)
    if code:
        return fail(f"scripts/webui_build.py failed in the site worktree ({_last(text)}); the site is stopped")

    # 8. allow-host
    name, shown = allow_host(ops, env)
    say(f"allow-host: {shown}")
    child_env = dict(env)
    if name:
        child_env[ALLOW_ENV] = name

    # 9. the port, then the start
    deadline = ops.now() + wait
    while not ops.can_bind(port):
        if ops.now() >= deadline:
            return fail(f"port {port} cannot be bound after {wait} s (connections just closed, or another program); the site worktree is at {new[:7]} and "
                        "the site is stopped")
        ops.sleep(1)
    try:
        child = ops.spawn([str(python), "-m", "tools.web", "serve", "--port", str(port)], tree, child_env, log)
    except OSError as e:
        return fail(f"cannot start the site ({e.strerror or type(e).__name__}); the site is stopped")

    # 10. health
    deadline = ops.now() + wait
    while True:
        if not ops.alive(child):
            return fail(f"the site exited before it answered; log {log}: {log_tail(log, child_env)}")
        if ops.get(url) == 200:
            break
        if ops.now() >= deadline:
            return fail(f"no 200 from port {port} in {wait} s (pid {child} still runs); log {log}: "
                        f"{log_tail(log, child_env)}")
        ops.sleep(1)

    # 11. state
    started = datetime.fromtimestamp(ops.now(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with open(state_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"pid": child, "sha": new, "port": port, "started": started}, f, indent=1)
            f.write("\n")
    except OSError as e:
        return fail(f"the site runs (pid {child}), but {state_path} was not written ({e.strerror})")
    say(f"site: {new[:7]} on {port}, pid {child}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--force", action="store_true", help="restart even when the site is already current")
    ap.add_argument("--no-fetch", action="store_true", help="use origin/main as it is, without `git fetch`")
    ap.add_argument("--wait", type=int, default=60, help="seconds to wait for the port, and again for the first 200 (default 60)")
    ap.add_argument("--dry-run", action="store_true", help="print what would be stopped, moved and started")
    a = ap.parse_args(argv)
    if not 1 <= a.port <= 65535:
        ap.error("--port must be 1 to 65535")
    if a.wait < 1:
        ap.error("--wait must be at least 1")
    return restart(a.port, force=a.force, fetch=not a.no_fetch, wait=a.wait, dry_run=a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
