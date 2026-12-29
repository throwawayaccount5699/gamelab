"""Play the day's plan on the PC, one run after another, without a command typed by anyone (OPT-75).

Why: a day's order was a new shell script each day, with typed dates, floors and names. A search that was cut counted as
done, a refused start was passed over, and a run that somebody had stopped was started again. Here the plan is worked out
anew after every run (`tools.today plan`), and what cannot go on stops the runner and says why.

    .venv/bin/python scripts/daily.py --acct NAME run [--dry]     # the loop; ends on a refusal or a signal
    .venv/bin/python scripts/daily.py --acct NAME run --detach    # the same, as a process that outlives this terminal and session
    .venv/bin/python scripts/daily.py --acct NAME once [--dry]    # one pass: at most one run, then exit
    .venv/bin/python scripts/daily.py --acct NAME check           # would the first run of each recipe start? begins nothing
    .venv/bin/python scripts/daily.py --acct NAME status          # one line; exit 1 when the runner stopped or is gone
    .venv/bin/python scripts/daily.py --acct NAME hold --why TEXT | release    # begin nothing more | go on

`--dry` prints the commands and calls none of them.

A pass: follow the run that is still going, if there is one; the hold; `tools.today sheet` and `plan`; the daily login when
it is due, and the plan again; the next run. The plan is made from the newest login in a folder that goes to the PC. A newer one that
stays here (`WORK/snapshot`) is named and does not stop the day. A login made by hand is seen by the next sheet, sent before the next
run, and the day is planned from it. With nothing to run a pass comes every 15 minutes, and nothing begins in the 15 minutes before
the daily login. docs/second-machine.md, "The daily runner", has the table of what stops it. It never stops or drops a run and skips
no rule of `pc.py`; what runs, how large and from which tree is in the settings, which hold the maintainer's words. A run of the plan
says whose `scripts/pc.py` it is started, followed and fetched with: this checkout's (`"pc": "own"`) or its tree's.

It needs no session. While the PC gives no answer it goes on asking, every 5 minutes after the first half hour, for as long as it
takes; then it leaves one line on the outage and plans again. Whatever ends it leaves one line that begins with ENDED: why, and what a
person has to do.

Files, all WORK/today/NAME-*: it reads `daily.json` (the settings) and `plan.json`; it alone writes `ledger.json` (the runs
it began), `run.json` (its state, drawn on /today), `login-DATE.json` (written before a login is tried, so that a day has
one try), `daily.log` (every line it said) and `daily.hold`. `NAME.nologin` forbids the login.

It loads no account: the login times are the plan's. Of the package it imports `gamelab.paths` only, for the work folder and
for ensure_outside_repo(), which every tool that writes must call.

Exit codes: 0 done (`check`: every line is ok); 1 a run played another login than it was to, or read files that are not kept in step with the PC, or something unexpected;
2 bad use, or settings, a ledger or a plan that cannot be read; 3 the PC gave no answer (`once`: for 12 h; `run` goes on asking), or
none to 12 h of starts; 4 refused, or the account has no login in a folder that goes to the PC and no daily login will come (`once`: it
has not come yet); 5 another runner is at work, or the PC was busy for 12 h (`once`; `check`: the inputs could not be sent because a run is
live); 11 a run failed (`once`), or two in a row; 12 a run was stopped by somebody, or died or did not come up four times; 13 the
login's reply was another account's; 129, 130, 143 a signal. A command that refuses ends the runner with its own code.
"""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gamelab import paths  # noqa: E402

DAY = 86400
MINUTE = 60
REPORT = 30 * MINUTE  # without an answer: from here on the state says so, and the next question comes after SLOW
SLOW = 5 * MINUTE
GIVE_UP = 12 * 3600
IDLE = 15 * MINUTE  # between two passes with nothing to run, or less when the daily login comes first: a pass makes a sheet
OLD = 30 * MINUTE  # a plan of this age is made again before a run is started from it
SESSION = 5 * MINUTE  # the longest wait for a live session of the account
CHECK_EVERY = 3600
RESUMES = 3  # of one run
LOOK_TIMEOUT = 120  # a look that hangs is no answer
WAIT = 600  # seconds of one `pc.py wait`; then it is asked again
PANELS = ("dream-realm", "legend-trial", "dura")
RUN_NAME = r"[a-z0-9][a-z0-9-]{2,40}"
LIVE = ("starting", "running")
LOGIN_LINE = re.compile(r"login of ([^,\n]+), (\d{4}-\d\d-\d\d \d\d:\d\d) UTC")
STATE = re.compile(r"[^:\n]+: attempt (\d+) (queued|running|ended|died|stopped)\b")
ROW = re.compile(rf"({RUN_NAME}): .*; (queued|running|ended, exit \d+|died|stopped)(?=;|$)")  # one line of `pc.py runs`
NO_START = "no answer to its start: "  # a ledger note: pc.py may have stopped the attempt itself, so `stopped` is nobody's decision
DAY_OVER = "its day was over"  # a ledger note
UNCHECKED = "client not checked"  # tools.accounts.live_guard
TODO = {2: "correct what it names", 3: "see that the PC is on and in the network", 5: "see what keeps the PC busy (scripts/pc.py runs)",
        13: "find out which account the login folder belongs to, before any other login"}
PC = "scripts/pc.py"
START = {"--unchecked": False, "--audit": False, "--canary": True, "--needs": True, "--adopt": True}  # all that a plan may give `start`:
# whether it takes a value; tools/today_plan.py has the same table
FIX = re.compile(r"(?:scripts/pc\.py|tools\.\w+) [^);`,\n]*[^);`,\s]")


class Stop(Exception):
    """The runner ends with `code`; `fix` is a command that may help, or None; `todo` what a person has to do."""

    def __init__(self, code, text, fix=None, todo=None):
        super().__init__(text)
        self.code, self.fix = code, fix
        self.todo = todo or (f"run `{fix}`" if fix else TODO.get(code, "look at what it says"))


class Signalled(BaseException):
    def __init__(self, number):
        super().__init__(number)
        self.number = number


def call(argv, timeout=None):
    """One child: (exit code, what it printed). One that takes longer than `timeout` gave no answer (3)."""
    try:
        p = subprocess.run(argv, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return 3, f"no answer within {timeout} s"
    return p.returncode if p.returncode >= 0 else 128 - p.returncode, p.stdout.decode("utf-8", "replace")


def run_state(text):
    """(state word, attempt) from the first line of `pc.py look` (its state_line()), or (None, 0)."""
    found = STATE.match(text)
    return (found[2], int(found[1])) if found else (None, 0)


def last_lines(text, n=2):
    """The last lines of a command's output as one sentence."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " / ".join(lines[-n:])[:600] or "it printed nothing"


def fix_of(text):
    found = FIX.search(text)
    return found[0] if found else None


def utc(seconds):
    return f"{datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc):%Y-%m-%d %H:%M}"


def read_json(path, what, version=1):
    """The object in `path` with `version`; None when there is no file. Stop 2 when it cannot be used."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Stop(2, f"{what} {path.name} cannot be read ({type(e).__name__})") from None
    if not isinstance(doc, dict) or doc.get("version") != version:
        raise Stop(2, f"{what} {path.name} is not of version {version}")
    return doc


def write_json(path, doc):
    part = path.with_name(f"{path.name}.{os.getpid()}")
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
    os.replace(part, path)


def check_tree(tree, what):
    """Stop 2 for a tree that no run can be started from."""
    if not isinstance(tree, str) or not Path(tree).is_absolute() or not (Path(tree) / PC).is_file():
        raise Stop(2, f"{what} names a tree without a {PC}: {tree}")


def start_options(options):
    """Whether `options` are of START, each with its value."""
    rest = iter(options)
    return isinstance(options, list) and all(
        o in START and (not START[o] or not next(rest, "-").startswith("-")) for o in rest)


def read_settings(path):
    """The settings, as far as the runner reads them; `tools.today plan` checks the recipes."""
    doc = read_json(path, "the settings", 2)
    if doc is None:
        raise Stop(2, f"there are no settings, {path.name}: what may run is the maintainer's decision")
    login = doc.get("login")
    if not isinstance(doc.get("tree"), str) or not doc["tree"] or type(doc.get("workers")) is not int or doc["workers"] < 1:
        raise Stop(2, f"the settings {path.name} need `tree`, a path, and `workers`, a number")
    if login is not None and not (isinstance(login, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", login)):
        raise Stop(2, f"`login` in {path.name} is neither HH:MM nor null")
    starts = doc.get("starts")
    if starts is not None and not (isinstance(starts, dict) and type(starts.get("share")) is int and starts["share"] > 0):
        raise Stop(2, f"`starts` in {path.name} is not {{\"share\": K}} with K of 1 or more")
    if not isinstance(doc.get("recipes"), list) or not all(isinstance(r, dict) for r in doc["recipes"]):
        raise Stop(2, f"the settings {path.name} need `recipes`, a list")
    for tree in dict.fromkeys([doc["tree"], *(str(r["tree"]) for r in doc["recipes"] if "tree" in r)]):
        check_tree(tree, f"the settings {path.name}")
    return {**doc, "login": login, "starts": starts}


def read_plan(path):
    """The plan, or None when there is none yet."""
    doc = read_json(path, "the plan")
    if doc is None:
        return None
    if any(k not in doc for k in ("login_ms", "login_folder", "newest_ms")):
        raise Stop(2, f"the plan {path.name} names no login (login_ms, login_folder, newest_ms): an older tools.today made it")
    try:
        times = all(doc[k] is None or type(doc[k]) is int for k in ("login_ms", "newest_ms"))
        good = times and all(isinstance(t["id"], str) for t in doc["targets"]) and all(
            re.fullmatch(RUN_NAME, r["name"]) and isinstance(r["target"], str) and isinstance(r["kind"], str)
            and r["argv"] and len(r["decided"]) == 2 and all(isinstance(a, str) for a in [*r["argv"], *r["decided"]])
            and all(isinstance(r[k], str) for k in ("recipe", "variant", "tree")) and r["pc"] in ("own", "tree") and type(r["minutes"]) is int and start_options(r["start"])
            and r.get("cut", "resume") in ("resume", "next") and isinstance(r.get("login_folder"), (str, type(None)))
            for r in doc["runs"])
    except (KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise Stop(2, f"the plan {path.name} has an entry that cannot be used")
    return doc


class Runner:
    """One account's runner. `call`, `clock` (seconds) and `sleep` are replaced by the tests."""

    def __init__(self, name, call=call, clock=time.time, sleep=time.sleep, say=print):
        self.name, self.call, self.clock, self.sleep, self.say = name, call, clock, sleep, say
        self.work = paths.work_dir()
        self.folder = paths.ensure_outside_repo(self.work / "today")
        self.once = self.logs = False
        self.waits = {}  # what is waited for: [since when, asked last]
        self.silent = None  # since when the PC gives no answer
        self.planned = None  # when the sheet of the plan was begun
        self.rested = False  # it was made again after a wait, and nothing has begun since: a start that is refused each minute makes no new one each time
        self.remade = False  # the plan was made again for a live session that began after it, and nothing has begun since
        self.told = None  # the newest login that stays here, as it was said last
        self.plan = self.settings = None
        self.needs = {}  # {recipe: the paths beside the usual ones that its start asked for}
        self.checked = None  # when the loop checked last
        self.fresh = None  # the day of a plan that was made after the last run: the next pass need not make it again
        self.doc = {"version": 1, "pid": os.getpid(), "state": "idle", "since": self.ms(), "run": None, "text": "",
                    "fix": None, "check": None, "login": None, "starts": None}

    def file(self, end):
        return self.folder / f"{self.name}{end}"

    def ms(self):
        return int(self.clock() * 1000)

    def day(self):
        return int(self.clock() // DAY)

    # ---- its state

    def tell(self, line):
        """Say it, and keep it in the log. A terminal that is gone or a full disk does not end the runner."""
        with contextlib.suppress(OSError, ValueError):
            self.say(line)
        if self.logs:
            with contextlib.suppress(OSError), open(self.file("-daily.log"), "a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")

    def load(self):
        """The settings, the ledger and an old plan, each of which stops the runner before any child when it is bad."""
        self.settings = read_settings(self.file("-daily.json"))
        self.ledger = read_json(self.file("-ledger.json"), "the ledger") or {"version": 1, "runs": []}
        runs = self.ledger.get("runs")
        if not isinstance(runs, list) or not all(isinstance(r, dict) and re.fullmatch(RUN_NAME, str(r.get("name")))
                                                 and "outcome" in r and "login_ms" in r for r in runs):
            raise Stop(2, f"the ledger {self.name}-ledger.json has an entry that cannot be used")
        self.plan = read_plan(self.file("-plan.json"))

    def last_state(self):
        try:
            return read_json(self.file("-run.json"), "the state") or {}
        except Stop:
            return {}

    def state(self, state, text, run=None, fix=None, since=None):
        old = self.doc
        if since is None:
            since = old["since"] if (old["state"], old["run"]) == (state, run) and old["text"] else self.ms()
        kept = self.last_state()
        check = max((c for c in (old["check"], kept.get("check")) if c), key=lambda c: c["at"], default=None)
        self.doc = {**old, "state": state, "since": since, "run": run, "text": text, "fix": fix, "check": check,
                    "login": old["login"] or kept.get("login")}
        write_json(self.file("-run.json"), self.doc)
        def said(state, text, run, fix):  # a wait is one line, whatever number each answer names
            return state, text.split(":")[0] if state in ("waiting", "no-answer") else text, run, fix
        if said(old["state"], old["text"], old["run"], old["fix"]) != said(state, text, run, fix):
            self.tell(f"{utc(self.clock())} {state}{f' {run}' if run else ''}: {text}")

    def save(self):
        write_json(self.file("-ledger.json"), self.ledger)

    def live(self):
        return [r for r in self.ledger["runs"] if r["outcome"] in LIVE]

    def end(self, entry, outcome):
        entry.update(outcome=outcome, ended=self.ms())
        self.save()

    def note(self, entry, text=None):
        """The ledger's note on a run; None takes it away."""
        if entry.get("note") != text:
            entry.pop("note", None)
            entry.update({"note": text} if text else {})
            self.save()

    def held(self):
        """Why nothing may begin, or None."""
        try:
            text = self.file("-daily.hold").read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        try:
            return str(json.loads(text)["why"])
        except (ValueError, KeyError, TypeError):
            return "a hold without a reason"

    # ---- the children

    def pc_argv(self, verb, *args, of=None):
        """`of`: the run of the plan, or the entry of the ledger, that the command is for."""
        return [sys.executable, self.script(of), verb, *args]

    @staticmethod
    def script(of):
        """The `pc.py` of a run: its tree's, when that has a row or a rule that this checkout has not; an entry has the same one."""
        if of is None or of.get("pc", "own") == "own":
            return PC
        check_tree(of.get("tree"), f"the run {of['name']}")
        return f"{of['tree']}/{PC}"

    def tree(self, of):
        return of.get("tree") or self.settings["tree"]

    def push_argv(self, *runs):
        """`inputs --push`, with the paths that a start of these runs reads beside the usual ones, by the `pc.py` they are started with:
        another one may not know of a file that it sends."""
        more = [p for run in runs for p in (*(v for o, v in zip(run["start"], run["start"][1:]) if o == "--needs"), *self.needs.get(run["recipe"], ()))]
        return self.pc_argv("inputs", "--push", *(a for p in dict.fromkeys(more) for a in ("--needs", p)), of=runs[0] if runs else None)

    def learn(self, run, text):
        """Keep the paths that a refusal of R10 names; whether there was a new one."""
        found = re.search(r"\(R10; scripts/pc\.py inputs([^)]*)\)", text)
        try:
            words = shlex.split(found[1]) if found else []
        except ValueError:
            words = []
        had = self.needs.setdefault(run["recipe"], [])
        new = [v for o, v in zip(words, words[1:]) if o == "--needs" and not v.startswith("-") and v not in had]
        had += new
        return bool(new)

    def tool_argv(self, *args):
        return [sys.executable, "-m", *args, "--acct", self.name]

    def start_argv(self, run, *options):
        words, day = run["decided"]
        return self.pc_argv("start", run["name"], *options, *run["start"], "--tree", run["tree"], "--workers",
                            str(self.settings["workers"]), "--decided", words, "--decided-on", day, "--", *run["argv"], of=run)

    def login_argv(self):
        return self.tool_argv("tools.modes", "fetch", "run", *(a for p in PANELS for a in ("--panel", p)), "--live")

    def pause(self, what, code, text, fix=None, later=None):
        """Wait before `what` is asked again: each minute, after REPORT every 5 (`code` 3, no answer) or 15 (5, busy). `once` ends after
        GIVE_UP; `run` goes on, but for a PC that answers and gives no answer to a start. What was not asked for OLD (a hold, another
        run) is waited for anew. `later` is another time than these 5 or 15 minutes."""
        now = self.clock()
        since, last = self.waits.get(what, (now, now))
        since = now if now - last > OLD + SLOW else since
        self.waits[what] = [since, now]
        took = now - since
        if took >= GIVE_UP and (self.once or code == 3 and what in ("start", "resume")):
            raise Stop(code, f"{what}: {'no answer from' if code == 3 else 'busy:'} the PC since {utc(since)} UTC: "
                             f"{last_lines(text, 1)}", fix)
        if code == 3 and took >= REPORT:
            self.state("no-answer", f"the PC has not answered `{what}` since {utc(since)} UTC: {last_lines(text, 1)}",
                       self.doc["run"], since=int(since * 1000))
        elif code == 5:
            self.state("waiting", f"{'the inputs change' if what == 'files' else 'the PC is busy'}: {last_lines(text, 1)}", self.doc["run"], fix, since=int(since * 1000))
        self.sleep(MINUTE if took < REPORT else later or (SLOW if code == 3 else IDLE))

    def ask(self, argv, timeout=None):
        """One `pc.py` command, once. The first answer after a silence leaves one line on it."""
        code, text = self.call(argv, timeout)
        now = self.clock()
        if code == 3:
            self.silent = self.silent or now
        elif self.silent is not None:
            since, self.silent = self.silent, None
            if now - since >= REPORT:
                minutes = int(now - since) // MINUTE
                self.tell(f"OUTAGE: the PC gave no answer from {utc(since)} to {utc(now)} UTC ({minutes // 60} h {minutes % 60:02} min)")
                self.state("running", "the PC answers again", self.doc["run"])
        return code, text

    def pc(self, argv, timeout=None):
        """One `pc.py` command, asked again while the PC gives no answer. Not for a `start` or a `resume`, which may have
        been carried out: their exit 3 is the caller's."""
        verb = argv[2]
        while True:
            code, text = self.ask(argv, timeout)
            if code != 3 or verb in ("start", "resume"):
                break
            self.pause(verb, 3, text)
        if code != 3:
            self.waits.pop(verb, None)
        return code, text

    def busy(self, text):
        """The PC is busy. When it keeps the inputs as they are for a run that is over and not fetched, name that run. It may be another
        session's, so it is waited for, and only a person fetches it."""
        if "not fetched" not in text:
            return self.pause("busy", 5, text)
        code, rows = self.pc(self.pc_argv("runs"), LOOK_TIMEOUT)
        found = [m.groups() for m in map(ROW.match, rows.splitlines()) if m] if code == 0 else []
        over = [(name, state) for name, state in found if state not in ("queued", "running")]
        if over and len(over) == len(found):
            name, state = over[0]
            ours = next((r for r in self.ledger["runs"] if r["name"] == name), None)
            return self.pause("busy", 5, f"{name} is over ({state}) and nobody has fetched it", self.fetch_hint(
                ours, "" if state == "ended, exit 0" else " --partial") if ours else f"scripts/pc.py fetch {name}")
        self.pause("busy", 5, text)

    def refused(self, text, code, of=None):
        fix = fix_of(text)
        return Stop(code or 1, last_lines(text), fix and fix.replace(PC, self.script(of)))

    # ---- one run

    def follow(self, entry):
        """See a run of the ledger through to its fetch: "over". "unknown": the PC has no such run. "cut": its start was
        cut before it began, and the same start may be given again. "held": it died, and a hold keeps it from being resumed."""
        name, asked = entry["name"], 0
        while True:
            code, text = self.pc(self.pc_argv("look", name, of=entry), LOOK_TIMEOUT)
            word, attempt = run_state(text)
            if code == 2 and "there is no run" in text:
                return "unknown"
            if word is None:
                raise self.refused(text, code, entry)
            if word == "queued" and entry["outcome"] == "starting":  # this runner chains no run, so its runner is late or never came
                if asked:
                    return "cut"
                asked = 1
                self.sleep(MINUTE)
                continue
            if word in ("queued", "running"):
                if entry["outcome"] != "running":
                    entry["outcome"] = "running"
                    self.save()
                self.note(entry)
                self.state("running", f"{entry['target']} is played on the PC", name)
                code = 10
                while code == 10:
                    code, text = self.pc(self.pc_argv("wait", name, "--every", "30", "--max", str(WAIT), of=entry), WAIT + 300)
                if code == 12:
                    continue  # died or stopped: look says which
                if code not in (0, 11):
                    raise self.refused(text, code, entry)
            if word == "stopped" and not entry.get("note", "").startswith(NO_START):
                self.end(entry, "stopped")
                raise Stop(12, f"{name} was stopped by somebody, so it is not resumed", self.fetch_hint(entry))
            if word in ("died", "stopped") and entry.get("cut") == "next":  # also under a hold: it is over, and nothing begins by this
                self.finish(entry, 12)
                return "over"
            if word in ("died", "stopped"):
                if self.held() is not None:  # who holds the runner may have restarted the PC
                    return "held"
                if not self.day_over(entry):
                    self.revive(entry, attempt)
                    continue
                self.finish(entry, 11, DAY_OVER)
                return "over"
            self.finish(entry, code)
            return "over"

    def fetch_hint(self, of, partial=" --partial"):
        return f"{shlex.quote(self.script(of))} fetch {of['name']} --tree {shlex.quote(self.tree(of))}{partial}"

    def day_over(self, entry):
        """Whether a run that died is of a day that is over: what is left is planned anew instead of resumed."""
        if (entry.get("started") or 0) // 1000 // DAY == self.day():
            return False
        if self.planned is None or self.planned // DAY != self.day():
            self.refresh(settle=False)
        return entry["target"] not in {t["id"] for t in self.plan["targets"]}

    def revive(self, entry, attempt):
        """Resume a run that died, or whose start or resume got no answer and was taken back by pc.py itself."""
        name, note = entry["name"], entry.get("note", "")
        why = note if note.startswith(NO_START) else "the run had died"
        if attempt > RESUMES:
            self.end(entry, "failed")
            raise Stop(12, f"{name}: {attempt} attempts died or did not come up; the last: {why}", self.fetch_hint(entry))
        code, text = self.pc(self.pc_argv("resume", name, of=entry))
        if code == 3:
            self.no_start(entry, text)
        elif code == 5:
            self.pause("resume", 5, text)
        elif code:
            raise self.refused(text, code, entry)
        else:
            self.waits.pop("resume", None)
            self.note(entry)
            self.state("running", f"{entry['target']}: {why}; it is resumed", name)

    def no_start(self, entry, text, what="resume"):
        """A `start` or a `resume` without an answer: it may have begun, or pc.py has stopped it. The caller looks next."""
        self.note(entry, f"{NO_START}{last_lines(text, 1)}")
        self.tell(f"{utc(self.clock())} {entry['name']}: {entry['note']}")
        self.pause(what, 3, text)

    def finish(self, entry, code, note=None):
        """Fetch a run that ended with exit 0 (`code` 0) or another (11), or that died and goes on as a new run (12), and see which login
        it played and whether it read what the PC may have in an older state. With DAY_OVER, or as a `cut` one, it is no failure in a row."""
        name, partial = entry["name"], ["--partial"] if code else []
        got, text = self.pc(self.pc_argv("fetch", name, "--tree", self.tree(entry), *partial, of=entry))
        before = [r["outcome"] for r in self.ledger["runs"] if r["outcome"] not in (*LIVE, "cut") and r.get("note") != DAY_OVER]
        cut, folder = code and entry.get("cut") == "next", self.work / "pc-runs" / name
        self.note(entry, note)
        self.end(entry, "cut" if cut else "failed" if code or got else "done")
        if got and not (partial and got == 1):  # a partial fetch says 1 when it is through, too
            raise Stop(got, f"the results of {name} are not here: {last_lines(text)}", self.fetch_hint(entry, "".join(
                f" {p}" for p in partial)))
        wrong = [why for why in (self.other_login(entry, folder / "log.txt", note), self.read_outside(entry, folder / "read-outside.txt")) if why]
        if wrong:
            raise Stop(1, f"{name} {', and '.join(wrong)}")
        if code and not cut and before[-1:] == ["failed"] and note is None:
            raise Stop(11, f"two runs in a row failed, the last is {name}: read pc-runs/{name}/log.txt")
        self.state("running", f"{name} " + ("was cut and goes on as a new run; what it finished" if cut else
                                            "failed; what it finished" if code else "is over and") + " is here")

    def other_login(self, entry, log, note):
        """What is wrong with the login that a run's log names, None when nothing is. A run that was given a session folder must name that
        folder and no other, however old it is; for the rest the times are compared with the plan's login."""
        try:
            found = set(LOGIN_LINE.findall(log.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            found = set()
        names, played, planned = {n for n, _at in found}, {at for _n, at in found}, utc((entry["login_ms"] or 0) / 1000)
        given = Path(entry["login_folder"]).name if entry.get("login_folder") else None
        if not found:
            self.note(entry, note or "login not checked")
        elif given and names != {given}:
            self.note(entry, f"it played another login than its own, of {', '.join(sorted(names))}")
            return f"played the login of {', '.join(sorted(names))}, it was given {given}"
        elif played == {planned}:
            entry["checked"] = True  # the page gives this login to a result that names none
            self.save()
        elif given:  # an older one on purpose, and `login_ms` is the plan's
            pass
        elif len(played) == 1 and min(played) > planned:  # one made after the plan, and sent with the inputs: the next plan is of it
            newer = f"it played a newer login than the plan's, of {min(played)} UTC"
            self.note(entry, note or newer)
            self.tell(f"{utc(self.clock())} {entry['name']}: {newer}")
        else:
            self.note(entry, f"it played another login than the plan's, of {', '.join(sorted(played))} UTC")  # so nobody takes it for the plan's
            return f"played the login of {', '.join(sorted(played))} UTC, the plan is for {planned} UTC"
        return None

    def read_outside(self, entry, file):
        """What is wrong when a run with --audit read files that are not kept in step with the PC: `pc.py fetch` lists them in `file`."""
        try:
            entry["outside"] = len(file.read_text(encoding="utf-8", errors="replace").splitlines())
        except FileNotFoundError:
            return None
        entry.pop("checked", None)  # or /today would use its results: a result that names no login gets one by this mark
        self.save()
        return (f"read files that are not kept in step with the PC, {entry['outside']} in pc-runs/{entry['name']}/{file.name}: its results may "
                "rest on old ones")

    def outdated(self, day):
        """Whether nothing may begin from the plan as it is: a hold, a new day, a plan of long ago, a daily login that is due or comes within
        IDLE, or a live session of the account, which makes a newer login. For a session the plan is made again once: a long one would keep the PC idle."""
        if self.held() is not None or self.day() != day or self.clock() - self.planned >= OLD or self.login_near():
            return True
        if self.remade or not self.in_session():
            return False
        self.remade = True
        return True

    def begin(self, run, entry, cut):
        """Start `run`; its ledger entry, or None when the plan is not to be used any more. `entry`: the one it has already."""
        name, day, stale, waited = run["name"], int(self.planned // DAY), False, False
        while True:
            old = self.outdated(day)
            if not cut and not old:  # a start that was cut has frozen the inputs
                pushed = self.clock()
                code, text = self.ask(self.push_argv(run))
                if code == 3:  # not waited for in pc(): a new day, its login or a hold comes meanwhile
                    self.pause("inputs", 3, text)
                    waited = True
                    continue
                if code == 5:
                    self.busy(text)
                    waited = True
                    continue
                if code not in (0, 6):  # 6: a file changed meanwhile; the start sees that and says it better
                    raise self.refused(text, code)
                self.rested = self.rested or waited
                old = waited or self.outdated(day)  # a push takes minutes, and while it waited another run may have played the target
            if old:
                if entry and not cut:  # the PC does not know it: nothing to look for
                    self.ledger["runs"].remove(entry)
                    self.save()
                return None
            if entry is None:
                entry = {"name": name, "target": run["target"], "after": None, "outcome": "starting", "ended": None}
                self.ledger["runs"].append(entry)
            target = next((t for t in self.plan["targets"] if t["id"] == run["target"]), {})
            entry.update(login_ms=self.plan["login_ms"], before=[target.get("state"), target.get("stop")], started=self.ms(),
                         roster_key=self.plan.get("roster_key"), **{k: run[k] for k in ("recipe", "variant", "tree", "pc", "minutes")},
                         cut=run.get("cut", "resume"), login_folder=run.get("login_folder"),
                         pinned=run.get("login_folder") not in (None, self.plan["login_folder"]))
            self.save()
            if "busy" not in self.waits:  # else it is one wait, and one line
                self.state("running", f"{run['target']} is being started", name)
            code, text = self.pc(self.start_argv(run))
            if code == 0:
                self.waits.clear()
                self.remade = self.rested = False
                entry["outcome"] = "running"
                self.save()
                return entry
            if code == 3:  # it may have begun
                self.no_start(entry, text, "start")
                if self.pc(self.pc_argv("look", name, of=entry), LOOK_TIMEOUT)[0] != 2:
                    return entry
                self.note(entry)
                waited = waited or not self.rested
            elif code == 5:
                self.busy(text)
                waited = waited or not self.rested
            elif code == 6 and "(R10" in text and not cut and (self.learn(run, text) or not stale):
                stale = True
            elif code == 6 and "(R16; scripts/pc.py inputs --push)" in text and not cut and not stale:
                stale = True  # the history store changed after the push, which writes its file of the record formations anew
            elif code == 6 and "(R10" in text and not cut and self.login_files() > pushed:  # a long session is being written
                self.pause("files", 5, f"login files change between the push and the start. {last_lines(text, 1)}", later=MINUTE)
                waited = waited or not self.rested
            else:
                raise self.refused(text, code, run)

    # ---- the plan and the login

    def login_files(self):
        """When a file of any login changed last (seconds): what the live sessions of every account write, which is all sent."""
        newest = 0
        for part in ("records/sessions", "modes/state"):
            for file in (self.work / part).glob("**/*.bin"):
                with contextlib.suppress(OSError):
                    newest = max(newest, file.stat().st_mtime)
        return newest

    def in_session(self):
        """Whether a live session of this account is going on: it holds the lock of `tools.accounts.live_guard` until it is over. A
        session of another account has its own lock and is no reason to wait."""
        try:
            with open((self.work / "keys").resolve().parent / "locks" / f"live-{self.name}.lock", "rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return False

    def still(self):
        """Wait until the account's live session is over, SESSION at most: its login is complete then. The login comes first in a
        session, so a long one is not waited for to its end."""
        since = self.clock()
        while self.in_session() and self.clock() - since < SESSION:
            self.state("waiting", f"a live session of {self.name} is going on; its login is awaited, {SESSION // MINUTE} minutes at most")
            self.sleep(MINUTE // 4)
        waited = int(self.clock() - since)
        if waited:
            self.tell(f"{utc(self.clock())} waited {waited // MINUTE}:{waited % MINUTE:02} min for the live session of {self.name}"
                      + ("; it goes on, and so does the day" if self.in_session() else ""))

    def refresh(self, settle=True):
        """The sheet and the plan, made anew. `settle`: write what became of the runs that are over, and plan once more."""
        for again in (True, False):
            if settle:  # not for a check by hand
                self.still()
            self.planned = self.clock()
            day, sheet = self.day(), self.file("-sheet.json")
            before = sheet.stat().st_mtime_ns if sheet.is_file() else None
            code, text = self.call(self.tool_argv("tools.today", "sheet"), None)
            if code and (not sheet.is_file() or sheet.stat().st_mtime_ns == before):  # 1 with a new sheet: no list of events
                raise Stop(code, f"tools.today sheet: {last_lines(text)}")
            self.write_starts()
            code, text = self.call(self.tool_argv("tools.today", "plan"), None)
            if code == 1 and again and self.day() != day:
                continue  # the day turned between the two
            break
        self.take_plan(code, text)
        if not settle:
            return
        state = {t["id"]: [t.get("state"), t.get("stop")] for t in self.plan["targets"]}
        new = [r for r in self.ledger["runs"] if r["outcome"] not in LIVE and r.get("after") is None
               and self.same_roster(r) and r["target"] in state]
        if new:
            for r in new:
                r["after"] = state[r["target"]]
            self.save()
            self.take_plan(*self.call(self.tool_argv("tools.today", "plan"), None))

    def starts_argv(self):
        return self.tool_argv("tools.starts", "write", "--share", str(self.settings["starts"]["share"]))

    def write_starts(self):
        """The start files from the stored shared lineups, when the settings ask for them. Without them the plan has fewer runs, so a call
        that fails only leaves its sentence in the state."""
        why = None
        if self.settings["starts"]:
            code, text = self.call(self.starts_argv(), None)
            why = f"no start files from shared lineups (exit {code}): {last_lines(text, 1)}" if code else None
        if why and why != self.doc["starts"]:
            self.tell(f"{utc(self.clock())} {why}")
        self.doc["starts"] = why  # `state` writes it

    def same_roster(self, entry):
        """Whether the plan is of the account as the run had it: the rule of tools/today_plan.py. A run with a login of its own was not
        made for the plan's, so that one makes no difference."""
        key = self.plan.get("roster_key")
        return entry.get("pinned", False) or entry["login_ms"] == self.plan["login_ms"] or bool(key) and entry.get("roster_key") == key

    def take_plan(self, code, text):
        if code:
            raise Stop(code, f"tools.today plan: {last_lines(text)}", fix_of(text))
        self.plan = read_plan(self.file("-plan.json"))
        if self.plan is None:
            raise Stop(2, "tools.today plan wrote no plan")

    def newest_stays(self):
        """What to say of a newest login that cannot be played on the PC, or None: it is in a folder that never travels."""
        login, newest = self.plan["login_ms"], self.plan["newest_ms"]
        if (newest or 0) <= (login or 0):
            return None
        return (f"the newest login, {utc(newest / 1000)} UTC, is in a folder that never goes to the PC; "
                + (f"the day is played with the one of {utc(login / 1000)} UTC" if login else "there is none that does"))

    def marker(self):
        return self.file(f"-login-{utc(self.clock())[:10]}.json")

    def next_login(self):
        """When the daily login comes next (seconds; it may be past), or None when none will. One a game day, at the time of the
        settings, and none on a day that has a login that travels already."""
        at, reset = self.settings["login"], self.day() * DAY
        if at is None or self.file(".nologin").exists():
            return None
        had = self.marker().exists() or (self.plan["login_ms"] or 0) >= reset * 1000
        return reset + had * DAY + int(at[:2]) * 3600 + int(at[3:]) * 60

    def login_near(self):
        """Whether the daily login is due or comes within IDLE: a run that begins now would keep it waiting."""
        at = self.next_login()
        return at is not None and at - self.clock() <= IDLE

    def login_due(self):
        at = self.next_login()
        return at is not None and self.clock() >= at

    def login(self):
        """The daily login; False when another process had the day's try. The marker comes first."""
        marker, at = self.marker(), self.ms()
        try:
            with open(marker, "x", encoding="utf-8", newline="\n") as f:
                json.dump({"at": at, "ok": None, "text": "tried"}, f)
        except FileExistsError:
            return False
        self.state("running", "the daily login")
        code, text = self.call(self.login_argv(), None)
        self.doc["login"] = {"at": at, "ok": code == 0, "text": "the daily login is done" if code == 0 else
                             f"the daily login failed (exit {code}), the day goes on with the older data: {last_lines(text, 1)}"}
        if UNCHECKED in text:
            self.doc["login"]["text"] += f" ({UNCHECKED})"
            self.tell(f"{utc(self.clock())} login: {UNCHECKED}: nobody knows whether the game was open on its device")
        write_json(marker, self.doc["login"])
        self.state("running", self.doc["login"]["text"])
        if code == 13:
            raise Stop(13, f"the login's reply was another account's: {last_lines(text, 1)}")
        return True

    # ---- the verbs

    def one_pass(self):
        """"ran", "failed" (a run that did), "held", "idle", "waits" (for the daily login), or "again": nothing was begun, and the
        plan is old."""
        self.settings = read_settings(self.file("-daily.json"))  # it may have been changed since the last pass
        pending, cut = None, False
        for entry in self.live():
            how = self.follow(entry)
            if how == "over":
                return self.over(entry)
            if how == "held":
                self.state("held", f"{self.held() or 'the hold was just released'}; {entry['name']} died and is not resumed meanwhile",
                           entry["name"])
                return "held"
            pending, cut = entry, how == "cut"
        why, fresh, self.fresh = self.held(), self.fresh, None
        if why is not None:
            self.state("held", why)
            return "held"
        if fresh != self.day():
            self.refresh()
        if self.login_due() and self.login():  # before the newest login is judged: after it, that is one that travels
            self.refresh()
        why, at = self.newest_stays(), self.next_login()
        if why and why != self.told:
            self.tell(f"{utc(self.clock())} {why}")
        self.told = why
        if self.plan["login_ms"] is None and at is None:
            raise Stop(4, why or "the account has no login", todo="make a login into a folder that goes to the PC (tools.modes fetch run), "
                                                                  "when the maintainer agrees")
        if self.plan["login_ms"] is None or self.login_near():
            if at - self.clock() > IDLE:
                self.hourly()
            self.state("waiting", f"nothing begins before the daily login, {utc(at)} UTC{f'; {why}' if why else ''}")
            return "waits"
        run = next(iter(self.plan["runs"]), None)
        if pending and (run is None or run["name"] != pending["name"]):
            if cut:
                raise Stop(5, f"the start of {pending['name']} was cut and the plan has it no more: it is in the way on the PC",
                           f"{shlex.quote(self.script(pending))} stop {pending['name']}")
            self.ledger["runs"].remove(pending)  # never began
            self.save()
            pending = None
        if run is None:
            self.remade = False
            if not self.hourly():
                return "idle"
            self.state("idle", f"nothing to run now{f'; {why}' if why else ''}")
            return "idle"
        entry = self.begin(run, pending, cut)
        if entry is None:
            return "again"
        how = self.follow(entry)
        return self.over(entry) if how == "over" else "again"

    def over(self, entry):
        day = self.day()
        self.refresh()
        self.fresh = day  # a sheet takes minutes
        return "failed" if entry["outcome"] == "failed" and entry.get("note") != DAY_OVER else "ran"

    def hourly(self):
        """A check once an hour while nothing runs, so that a refusal is known before a run is wanted. False when the PC gives no answer:
        the next pass asks again, and a daily login does not wait for it."""
        if self.checked is None or self.clock() - self.checked >= CHECK_EVERY:
            try:
                self.check()
            except Stop as e:
                if e.code != 3:
                    raise
                self.state("no-answer", f"the PC gives no answer, and nothing is to run: {e}", since=int(self.silent * 1000))
                return False
            self.checked = self.clock()
        return True

    def loop(self, once):
        self.once = once
        while True:
            how = self.one_pass()
            if once and how != "again":
                said = {"ran": "its run is over", "failed": "its run failed", "idle": self.doc["text"]}.get(
                    how, f"{self.doc['state']}: {self.doc['text']}")
                self.doc["pid"] = None  # this process ends here, so its state is not `held` or `waiting`, and nobody misses it
                self.state("idle", f"one pass is done: {said}")
                return {"failed": 11, "waits": 4}.get(how, 0)
            if how in ("idle", "held", "waits"):
                self.sleep(MINUTE if how == "held" else self.idle())

    def idle(self):
        at = self.next_login()
        return IDLE if at is None else max(1, min(IDLE, at - self.clock()))

    def check(self):
        """`pc.py start --dry` for the first planned run of each recipe and tree. Returns the exit code. With no run planned only the inputs
        are sent: whether a start would pass is not known then."""
        ask = self.ask
        lines, good, unsent, live = [], True, False, {}
        firsts = {}
        for run in self.plan["runs"]:
            firsts.setdefault((run["recipe"], run["tree"]), run)
        for entry in self.live():
            name = entry["name"]
            code, text = ask(self.pc_argv("look", name, of=entry), LOOK_TIMEOUT)
            if code == 3:
                raise Stop(3, last_lines(text, 1))
            if code != 2 or "there is no run" not in text:  # a start that never reached the PC is in nobody's way
                live[name] = run_state(text)[0]
        why = self.newest_stays()
        if why or self.plan["login_ms"] is None:
            good = self.plan["login_ms"] is not None
            lines.append(f"login: {why or 'the account has none'}")
        if live:
            unsent = True
            lines += [f"inputs: not sent, {name} is {word}" for name, word in list(live.items())[:1]]
        else:
            scripts = {}
            for run in firsts.values():
                scripts.setdefault(self.script(run), []).append(run)
            for runs in scripts.values() or [[]]:
                code, text = ask(self.push_argv(*runs), None)
                if code == 3:
                    raise Stop(3, last_lines(text, 1))
                if code == 5:
                    unsent = True
                    lines.append(f"inputs: not sent, {last_lines(text, 1)}")
                    break
                if code not in (0, 6):
                    good = False
                    lines.append(f"inputs: {last_lines(text)}")
        stale = False
        for (recipe, tree), run in firsts.items():
            what = f"{recipe} in {Path(tree).name}"
            if run["name"] in live:
                lines.append(f"{what}: ok, {run['name']} is {live[run['name']]}")
                continue
            code, text = ask(self.start_argv(run, "--dry"), None)
            if code == 2 and "unrecognized arguments: --dry" in text:
                lines.append(f"{what}: not checked (its pc.py has no --dry)")
                continue
            if code == 6 and self.learn(run, text) and not unsent and ask(self.push_argv(run), None)[0] == 0:
                code, text = ask(self.start_argv(run, "--dry"), None)
            behind = re.search(rf"--after ({RUN_NAME}) puts this run behind it", text)
            if code == 5 and behind:  # a dry start behind the run that is live sees the other rules
                code, text = ask(self.start_argv(run, "--dry", "--after", behind[1]), None)
            good, stale = good and code == 0, stale or code != 0 and "(R10" in text
            lines.append(f"{what}: {last_lines(text) if code else 'ok'}")
        if not firsts:
            lines.append("no run is planned, so no start was tried")
        self.doc["check"] = {"at": self.ms(), "ok": good, "lines": lines}
        for line in lines:
            self.tell(line)
        return 0 if good else 5 if unsent and stale else 1

    def dry(self):
        """Print what a pass would call, from the files as they are."""
        for entry in self.live()[:1]:
            self.say(shlex.join(self.pc_argv("look", entry["name"], of=entry)))
            return 0
        if (why := self.held()) is not None:
            self.say(f"held: {why}")
            return 0
        self.say(shlex.join(self.tool_argv("tools.today", "sheet")))
        if self.settings["starts"]:
            self.say(shlex.join(self.starts_argv()))
        self.say(shlex.join(self.tool_argv("tools.today", "plan")))
        if self.plan is None:
            self.say("there is no plan yet: its first run would follow")
            return 0
        if self.login_due():
            self.say(shlex.join(self.login_argv()))
        for run in self.plan["runs"][:1]:
            self.say(shlex.join(self.push_argv(run)))
            self.say(shlex.join(self.start_argv(run)))
        return 0

    def status(self):
        doc = self.last_state()
        if not doc:
            self.say(f"{self.name}: no runner has run yet")
            return 1
        gone = ""
        if doc["state"] != "stopped" and not self.at_work():
            gone = "; the runner is gone"
            if doc["pid"] is not None:  # `once` ends without one; this is of a runner that was killed, or this computer restarted
                gone, was = "", f"{doc['state']}: {doc['text']}"
                doc = {**doc, "state": "stopped", "since": self.ms(), "text": f"the runner is gone and left no word. It was {was}. To do: "
                       f"start it again with `{self.again()}`; it finds its run"}
                write_json(self.file("-run.json"), doc)
        run, fix = f", {doc['run']}" if doc["run"] else "", f"; try: {doc['fix']}" if doc["fix"] else ""
        self.say(f"{self.name}: {doc['state']} since {utc(doc['since'] / 1000)} UTC{run}: {doc['text']}{fix}{gone}")
        if UNCHECKED in ((doc.get("login") or {}).get("text") or ""):
            self.say(f"last login: {UNCHECKED}")
        return int(bool(gone) or doc["state"] in ("stopped", "no-answer"))

    def at_work(self):
        """Whether a runner holds the lock. The number in the state says nothing: it can be another process's by now."""
        with open(self.file("-daily.lock"), "a", encoding="utf-8") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                return True
        return False

    def again(self):
        return f"scripts/daily.py --acct {self.name} run --detach"

    def ended(self, code, why, fix=None, todo=None):
        """The last state and the last line of a runner that ends before its work is done."""
        todo = f"To do: {f'{todo}, then ' if todo else ''}start it again with `{self.again()}`"
        with contextlib.suppress(OSError):
            self.state("stopped", f"{why}. {todo}", self.doc["run"], fix)
        self.tell(f"ENDED (exit {code}) {utc(self.clock())} UTC: {why}. {todo}")
        return code

    def hold(self, why):
        try:
            with open(self.file("-daily.hold"), "x", encoding="utf-8", newline="\n") as f:
                json.dump({"why": why, "at": self.ms()}, f, ensure_ascii=False)
        except FileExistsError:
            pass
        self.say(f"held: {self.held()}")
        return 0

    def release(self):
        self.file("-daily.hold").unlink(missing_ok=True)
        self.say("no hold")
        return 0


@contextlib.contextmanager
def signals():
    """A signal ends the runner as an exception, wherever it is; the run on the PC goes on. Gives a function that ends the listening."""
    old = {n: signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    if old[signal.SIGHUP] == signal.SIG_IGN:  # under nohup
        del old[signal.SIGHUP]

    def deaf():  # the state is still to be written
        for n in old:
            signal.signal(n, signal.SIG_IGN)

    def leave(number, frame):
        deaf()
        raise Signalled(number)
    for n in old:
        signal.signal(n, leave)
    try:
        yield deaf
    finally:
        for n, handler in old.items():
            signal.signal(n, handler)


def play(runner, once):
    """`run` and `once`, under the lock."""
    with open(runner.file("-daily.lock"), "a", encoding="utf-8") as lock:
        for more in (True, True, False):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if more:
                    time.sleep(0.1)  # a `status` holds it for a moment
        else:
            runner.say(f"another runner of {runner.name} is at work, pid {runner.last_state().get('pid')}")
            return 5
        runner.logs = True
        with signals() as deaf:
            try:
                try:
                    runner.state("waiting", "the runner has begun; the plan comes first")
                    runner.load()
                    return runner.loop(once)
                finally:
                    deaf()
            except Stop as e:
                return runner.ended(e.code, str(e), e.fix, e.todo)
            except Signalled as e:
                return runner.ended(128 + e.number, f"ended by a signal ({signal.Signals(e.number).name}); a run on the PC goes on")
            except Exception as e:
                runner.ended(1, f"the runner failed: {type(e).__name__}: {e}", todo="give the traceback to whoever repairs it")
                raise


def detach(runner):
    """`run` as a process of its own session, which no terminal and no agent session takes along when it ends."""
    runner.load()
    log = runner.file("-daily.log")
    with open(log, "a", encoding="utf-8") as f:  # what the child says is in the log anyway; this is for a traceback
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--acct", runner.name, "run"], cwd=ROOT,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=f, start_new_session=True)
    try:
        code = child.wait(3)
    except subprocess.TimeoutExpired:
        runner.say(f"the runner of {runner.name} is at work, pid {child.pid}; its lines: {log}")
        return 0
    runner.say(f"the runner ended at once, exit {code}: " + ("another one is at work" if code == 5 else f"see {log}"))
    return code or 1


def check_now(runner):
    """`check` by hand. The runner alone writes run.json, but for the lines of a check."""
    runner.load()
    runner.refresh(settle=False)
    code = runner.check()
    kept = runner.last_state() or {**runner.doc, "pid": None, "text": "no runner has run yet"}
    write_json(runner.file("-run.json"), {**kept, "check": runner.doc["check"]})
    return code


def main(argv=None, **parts):
    ap = argparse.ArgumentParser(prog="daily.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--acct", required=True, metavar="NAME")
    verbs = ap.add_subparsers(dest="verb", required=True)
    for verb, text in (("run", "the loop"), ("once", "one pass: at most one run")):
        how = verbs.add_parser(verb, help=text).add_mutually_exclusive_group()
        how.add_argument("--dry", action="store_true", help="print the commands, call none")
        if verb == "run":
            how.add_argument("--detach", action="store_true", help="as a process that outlives this terminal and session")
    verbs.add_parser("check", help="would the first run of each recipe start?")
    verbs.add_parser("status", help="the runner's state")
    verbs.add_parser("hold", help="begin nothing more").add_argument("--why", required=True, metavar="TEXT")
    verbs.add_parser("release", help="end the hold")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.acct):
        ap.error("--acct is the registered name of an account")
    if args.verb == "hold" and not args.why.strip():
        ap.error("--why says why")
    runner = Runner(args.acct, **{"say": lambda line: print(line, flush=True), **parts})
    try:
        if args.verb == "status":
            return runner.status()
        if getattr(args, "dry", False):
            runner.load()
            return runner.dry()
        runner.folder.mkdir(parents=True, exist_ok=True)
        if getattr(args, "detach", False):
            return detach(runner)
        if args.verb == "hold":
            return runner.hold(args.why.strip())
        if args.verb == "release":
            return runner.release()
        return check_now(runner) if args.verb == "check" else play(runner, args.verb == "once")
    except Stop as e:
        runner.say(f"{args.verb}: {e}{f'; try: {e.fix}' if e.fix else ''}")
        return e.code


if __name__ == "__main__":
    sys.exit(main())
