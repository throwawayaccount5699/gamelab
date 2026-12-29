"""Keep an account's roster current by itself (WEB-12): when the saved sessions hold a
login newer than the roster snapshot, run the two existing commands for that account in a child process, once per new
login, never two at a time. The server stays offline and loads no lupa: the children are `tools.web roster` (the roster
file `/modes` reads) and, when the site cache is this account's and its login changed, `tools.web account` (the cache's
hero levels). A third one, `tools.today sheet`, writes the day sheet that `/today` draws (SRV-19). All read local files only:
no login, no adb, no network.

How a newer login is noticed (READ IN CODE: `tools.lineup.account_folders` lists these folders): the newest modification
time of any file under `captures/streams/*`, `modes/state/fetch-*`, `records/sessions/*` and `snapshot/streams/*` (the
live sessions of `tools.snapshot`, which all three children read), cached for `CACHE_SECONDS`. It
is a stamp of the material, not of a login. A try records the stamp it started with in `modes/state/refresh-<account>.json`
({stamp, started, status, error, account_login}); the next try needs a stamp newer than that one, so a login saved while a try
runs is read next, and a failed try is not repeated until newer material arrives. While a capture records, the material grows
all the time: a try starts only when the newest material is `QUIET` seconds old and the last try started `MIN_GAP` seconds ago.
A session of the other account makes the stamp newer too: the roster child then reads the same login again (cheap).
The `account` child (the cache's hero levels) runs when the site cache is this account's and its login is older than the roster's,
once per roster login (`account_login` records the one tried), so a cache left behind catches up without a new session.
It gets the captures only: `tools.web account` then reads the folders the roster child reads, by the same function (WEB-17). Its
exit 0 and 3 are both written (3: with a `remark`, which the state and the log keep); only another code is a failure. The state
names the child whose failure is told (`child`) and the start of the server that last ran the account child (`server`). The account
child's failure has a key of its own (`account_error`), which stays whatever else fails until the child has written or the cache
holds the login, whoever wrote it; then it is not told any more. A failed account child is asked once more for the same login
by each new server process, because a restart is when a fix arrives, and by none twice.
The sheet child runs last in every try whose roster child ran well, and in a try of its own when the sheet file is missing,
is of an older version or does not begin with today (UTC), at most every `MIN_GAP`. When it fails the log says so, the page keeps the file it has, and it is not
run again before newer material or another day (`sheet_failed` records the day).

`run(argv, timeout)` -> (exit code, first stderr line) is injectable (tests use a fake).
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from gamelab.web import today

CACHE_SECONDS = 30
QUIET, MIN_GAP = 120, 300
WRITTEN = (0, 3)  # the account child's exit codes after which the cache holds the login (3: with a remark)
ROSTER_TIMEOUT, ACCOUNT_TIMEOUT, SHEET_TIMEOUT = 600, 3600, 600
REPO = Path(__file__).resolve().parents[2]


def default_run(argv, timeout, env=None):
    """Run a child in the repository folder; (exit code, last line of stderr), (124, "") on a timeout. `env`: the child's
    environment (None: ours); `serve` gives one without the GAMELAB_WORK_DIR that `tools.web` set for itself, so the child
    finds the same work folder the server reads (a child that inherited it wrote its roster to the hot-update folder)."""
    try:
        r = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, ""
    lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
    return r.returncode, (lines[-1] if lines else "")


def plain(code, line):
    """The failure as one plain sentence a player reads: no path, no command, no uid. The full text goes to the server log."""
    if code == 124:
        return "it took too long"
    if "no login of the account" in line:
        return "your saved sessions hold no login of this account yet"
    if "no decoded pack" in line:
        return "the game files this needs were not found"
    return "something went wrong while reading it (the server log has the details)"


class Refresher:
    def __init__(self, work, run=default_run, clock=time.time, cache_seconds=CACHE_SECONDS, python=None, site_dir=None,
                 log=lambda m: print(m, file=sys.stderr), today_root=None):
        self.work, self.run, self.clock, self.cache_seconds = Path(work), run, clock, cache_seconds
        self.site_dir, self.log = site_dir, log
        self.today_root = today_root  # the folder of the sheet files; None: no sheet is made
        self.python = python or sys.executable
        self.server = clock()  # when this server process started: a failed account child gets one more try per process
        self._lock = threading.Lock()  # one child chain at a time, for every account
        self._running = None  # the account being refreshed
        self._seen = (None, 0.0)  # (stamp, when it was looked up)
        self._thread = None
        self._cache_login = None  # the site cache's account login (ms), as the last page told us

    # ---- the material
    def folders(self):
        w = self.work
        out = []
        for base, pattern in (("captures/streams", "*"), ("modes/state", "fetch-*"), ("records/sessions", "*"),
                              ("snapshot/streams", "*")):
            d = w / base
            if d.is_dir():
                out += sorted(p for p in d.glob(pattern) if p.is_dir())
        return out

    def stamp(self):
        """The newest modification time (seconds) of any file in the session folders; 0 when there is none."""
        got, at = self._seen
        now = self.clock()
        if got is not None and now - at < self.cache_seconds:
            return got
        newest = 0.0
        for d in self.folders():
            try:
                for f in d.iterdir():
                    if f.is_file():
                        newest = max(newest, f.stat().st_mtime)
            except OSError:
                continue
        self._seen = (newest, now)
        return newest

    # ---- the state files
    def _state_path(self, account):
        return self.work / "modes" / "state" / f"refresh-{account}.json"

    def state(self, account):
        try:
            doc = json.loads(self._state_path(account).read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, account, doc):
        from gamelab.paths import ensure_outside_repo
        path = ensure_outside_repo(self._state_path(account))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)

    def _roster(self, account):
        p = self.work / "modes" / "state" / f"roster-{account}.json"
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("login_ms"), p.stat().st_mtime
        except (OSError, ValueError, AttributeError):
            return None, 0.0

    def _failures(self, st, roster_login):
        """(the child whose failure the state tells or None, the account child's failure that is not settled or None). A state from
        before WEB-17 names neither: its failure is the account child's when that one was tried with the roster's login."""
        if "child" in st:
            return st["child"], st.get("account_error")
        if st.get("status") != "failed":
            return None, None
        return ("account", st.get("error")) if roster_login and st.get("account_login") == roster_login else ("roster", None)

    def _old_format(self, account):
        """True when the roster file lacks what the pages now read: no `progress`, or a Legend Trial progress with no `season`
        (a file written before the pages matched a tower's season to the panel's; they then fold no floor)."""
        p = self.work / "modes" / "state" / f"roster-{account}.json"
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(doc, dict):
            return False
        prog = doc.get("progress")
        if not isinstance(prog, dict):
            return True
        legend = prog.get("legend-trial")
        return isinstance(legend, dict) and "season" not in legend

    def _day(self):
        return datetime.fromtimestamp(self.clock(), timezone.utc).date().isoformat()

    def _no_sheet(self, account):
        """True when a sheet is wanted and the account's file is missing, cannot be read, is of an older version than the page's or was not
        made for today: its first day is another one. A row for today is not enough, because yesterday's sheet has one, with yesterday's counts."""
        if self.today_root is None:
            return False
        try:
            doc = json.loads((Path(self.today_root) / f"{account}-sheet.json").read_text(encoding="utf-8"))
            return doc["version"] < today.VERSION or doc["rows"][0]["date"] != self._day()
        except (OSError, ValueError, LookupError, TypeError):
            return True

    # ---- the question a page asks
    def status(self, account, cache_account=None, cache_login_ms=None):
        """{"state": "idle" | "running" | "failed", "error"}: starts the refresh (a background thread) when there is material
        newer than the last try (and quiet), or when the site cache is this account's and older than the roster; never
        starts a second while one runs."""
        with self._lock:
            if self._running is not None:
                return {"state": "running", "error": None}
            now = self.clock()
            self._cache_login = cache_login_ms
            stamp = self.stamp()
            st = self.state(account)
            roster_login, mtime = self._roster(account)
            base = float(st["stamp"]) if st.get("stamp") is not None else mtime
            # a "running" state with no child of this server is a try that never ended (the server stopped): not done, no gap to wait
            left = st.get("status") == "running"
            gap = left or now - float(st.get("started") or 0) >= MIN_GAP
            fresh = stamp > base and now - stamp >= QUIET and gap
            failed, account_error = self._failures(st, roster_login)
            behind = cache_account == account and roster_login and self._cache_older(roster_login)
            due = behind and gap and (st.get("account_login") != roster_login or self._again(st, account_error))
            # a roster file of an older format is read again once (the try is recorded, so a login with no tower panel is not retried)
            upgrade = (not fresh and not st.get("format_tried") and self._old_format(account)
                       and gap)
            sheet = gap and now - stamp >= QUIET and st.get("sheet_failed") != self._day() and self._no_sheet(account)
            if fresh or due or upgrade or sheet:
                self._running = account
                self._thread = threading.Thread(target=self._chain, args=(account, cache_account, stamp, st, bool(fresh), bool(upgrade),
                                                                          bool(sheet)), daemon=True)
                self._thread.start()
                return {"state": "running", "error": None}
            if st.get("status") == "failed" and st.get("error") and not (failed == "account" and self._holds(account, cache_account)):
                return {"state": "failed", "error": st["error"]}
            return {"state": "idle", "error": None}

    def join(self, timeout=10):
        """Wait for the running refresh (tests)."""
        t = self._thread
        if t is not None:
            t.join(timeout)

    # ---- the children
    def _chain(self, account, cache_account, stamp, st, fresh, upgrade=False, sheet=False):
        sheet_failed, asked = st.get("sheet_failed"), False  # asked: a child whose failure the page tells ran
        error, tried = None, st.get("account_login")
        failed, account_error = self._failures(st, self._roster(account)[0])
        again, server, remark = self._again(st, account_error), st.get("server"), st.get("remark")
        step = child = None  # the child that runs, and the one whose failure `error` is
        format_tried = bool(st.get("format_tried") or upgrade)
        ran = fresh or upgrade  # the roster child runs: the material read is the stamp this try started with
        started = self.clock()
        try:
            # while it runs the old stamp and flags stay: a server that stops now leaves this try not done, and it is made again
            self._write(account, {"stamp": st.get("stamp"), "started": started, "status": "running",
                                  "error": None, "account_login": st.get("account_login"), "format_tried": st.get("format_tried"),
                                  "sheet_failed": sheet_failed, "child": failed, "server": server, "remark": remark,
                                  "account_error": account_error})
            caps = [str(d) for d in sorted((self.work / "captures" / "streams").glob("*")) if d.is_dir()]
            base = [self.python, "-m", "tools.web"]
            if ran:
                asked, step = True, "roster"
                code, line = self.run([*base, "roster", "--acct", account, *caps], ROSTER_TIMEOUT)
                if code:
                    self.log(f"refresh {account}: roster child exit {code}: {line}")
                    error, child = plain(code, line), step
                sheet = not error and self.today_root is not None
            if not error and cache_account == account:
                login, _ = self._roster(account)
                if login and self._cache_older(login) and (tried != login or again):  # the cache's levels are behind the roster
                    argv = [*base, "account", "--acct", account, *caps]
                    if self.site_dir:
                        argv += ["--dir", str(self.site_dir)]
                    asked, step, server, tried = True, "account", self.server, login  # noted before the call: it counts when it raises, too
                    code, line = self.run(argv, ACCOUNT_TIMEOUT)
                    remark, account_error = line if code and code in WRITTEN else None, None
                    if code:
                        self.log(f"refresh {account}: account child exit {code}: {line}")
                    if code not in WRITTEN:
                        error = account_error = plain(code, line)
                        child = step
                elif login and self._cache_older(login) and account_error:
                    error, child = account_error, "account"  # not asked again by this server, and the cache is still behind
            if sheet:
                day, sheet_failed, step = self._day(), None, "sheet"
                code, line = self.run([self.python, "-m", "tools.today", "sheet", "--acct", account], SHEET_TIMEOUT)
                if code:
                    self.log(f"refresh {account}: sheet child exit {code}: {line}")
                    sheet_failed = day
        except Exception as ex:  # noqa: BLE001 - a refresh never breaks the server
            self.log(f"refresh {account}: {type(ex).__name__}: {ex}")
            error, child = "something went wrong while reading it (the server log has the details)", step
            if step == "account":
                account_error = error
        finally:
            if self._holds(account, cache_account):
                account_error = None  # the update has happened since, by hand or by a run that wrote
                failed = None if failed == "account" else failed
            if not asked and not error and failed and st.get("status") == "failed":
                error, child = st.get("error"), failed  # a try of the sheet alone does not settle what failed before it
            try:
                self._write(account, {"stamp": stamp if ran else st.get("stamp"), "started": started,
                                      "status": "failed" if error else "done", "error": error, "account_login": tried,
                                      "format_tried": format_tried, "sheet_failed": sheet_failed,
                                      "child": child if error else None, "server": server, "remark": remark,
                                      "account_error": account_error})
            except Exception:  # noqa: BLE001
                pass
            with self._lock:
                self._running = None
                self._seen = (None, 0.0)

    def _again(self, st, account_error):
        """True when the account child failed and this server process has not tried it yet."""
        return bool(account_error) and st.get("server") != self.server

    def _holds(self, account, cache_account):
        """True when the site cache is this account's and holds the roster's login, as the last page told us."""
        login = self._roster(account)[0]
        return cache_account == account and bool(login) and not self._cache_older(login)

    def _cache_older(self, roster_login):
        return (self._cache_login or 0) < roster_login
