"""Run the tests in parts, several pytest processes at a time, and require a status for every collected test (ENV-11).

    .venv/bin/python scripts/pytest_parts.py [--jobs N] [ARG...]   # ARGS choose tests: paths, ids, -k, -m

Why: one pytest process uses one processor however many there are, and the whole suite in it took longer than anyone should
wait for a gate. No single class takes more than a small part of that time, so the tests are collected once, cut into
parts, and the parts run from a queue, the largest first. A file is one part; a file with more than SPLIT_OVER tests is one
part per top-level class and one for its module-level tests. The number of tests is a good enough order: a simulated queue
over the measured times of every test ended no later than one ordered by those times, so no durations are stored.

**The count is by id.** Each child prints `<id> PASSED` and the like (`-v`), and that gives the id its status; FAILED and
ERROR stay (a test can pass and then fail in its teardown). XFAIL and XPASS count as passed, as scripts/pc.py counts them.
A test without a status (its process ended early, its id does not exist) did not report, and the run fails. A selection
without tests fails too: pytest runs the whole folder when its ids file is empty, so no child ever gets an empty one. So
does a run of everything (no ARGS) from which a `-k` or the like in PYTEST_ADDOPTS took tests away, and a part whose junit
file is missing or does not hold each of its tests: that process ended before pytest did. A path or an `--ignore` in
PYTEST_ADDOPTS makes the collection smaller unseen, because pytest tells no "n of m" for it; for a gate on the PC,
scripts/pc.py compares the count with this machine's collection. A file that skips itself as a
whole (`pytest.skip(allow_module_level=True)`, `importorskip`) has no ids, so it is not in the count.

Lines that start with `now: ` go to stderr while it runs: at the start, every 30 s, and when a test fails. None of them
reads like a result line of the gate (`name: PASS`), which scripts/pc.py looks for. The last line on stdout is
`tests: ...`; the logs of the failed parts come before it.

`--junitxml` in PYTEST_ADDOPTS is the caller's: the children do not get it, and the parts' reports are merged into that one
file at the end. All other files of a run are in one temporary folder, removed when everything passed, else kept and named.
SIGINT, SIGTERM, SIGHUP and SIGQUIT end the children first, then the run (`run` in the main thread, so the gate's too).
Exit codes: 0 every collected test passed or was skipped, 1 not so, 2 bad use, 128+n ended by signal n.
"""
import argparse
import collections
import contextlib
import dataclasses
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
SPLIT_OVER = 200  # a file with more tests than this is cut into its classes
GRACE = 5  # seconds a child has to end after SIGINT, before it is killed
BAD = ("FAILED", "ERROR")
STATUS = re.compile(r" (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?= |$)")
JUNIT = ("--junitxml", "--junit-xml")  # pytest's two spellings


class CollectError(Exception):
    """The collection did not give a list of tests that can be trusted; the text says why, in one line."""


@dataclasses.dataclass
class Result:
    collected: list = dataclasses.field(default_factory=list)
    passed: int = 0
    skipped: list = dataclasses.field(default_factory=list)
    failed: list = dataclasses.field(default_factory=list)
    missing: list = dataclasses.field(default_factory=list)  # ids without a status
    parts: int = 0
    jobs: int = 0
    seconds: float = 0.0
    error: str | None = None
    output: str | None = None  # the kept folder
    bad_logs: list = dataclasses.field(default_factory=list)  # the logs of the parts that did not pass

    @property
    def ok(self):
        return bool(self.collected) and not (self.error or self.failed or self.missing)


def now(text):
    print(f"now: {text}", file=sys.stderr, flush=True)


def default_jobs():
    """Every usable processor on Linux (the PC, a CI runner: nobody sits there), half of them elsewhere."""
    if sys.platform.startswith("linux"):
        return max(1, len(os.sched_getaffinity(0)))
    return max(1, (os.cpu_count() or 1) // 2)


def take_junit(env):
    """(env without the caller's --junitxml in PYTEST_ADDOPTS, the file it named or None)."""
    env, kept, file = dict(env), [], None
    words = iter(shlex.split(env.get("PYTEST_ADDOPTS", "")))
    for word in words:
        name, eq, value = word.partition("=")
        if name in JUNIT:
            file = value if eq else next(words, None)
        else:
            kept.append(word)
    if file is not None:
        env["PYTEST_ADDOPTS"] = shlex.join(kept)
    return env, file


def collect(python, cwd, args, env):
    """The ids pytest collects for `args`, each once, or CollectError."""
    # --verbosity sets the level whatever -v or -q PYTEST_ADDOPTS holds; -1 is one -q
    p = subprocess.run([python, "-m", "pytest", "--collect-only", "--verbosity=-1", "-rfE", "-p", "no:cacheprovider", *args],
                       cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if p.returncode == 5:
        raise CollectError("no tests")
    if p.returncode:
        lines = [x for x in (p.stdout + "\n" + p.stderr).splitlines() if x.strip()]
        why = [x for x in lines if x.startswith("ERROR")] or lines[-1:]
        raise CollectError(f"the collection ended with {ending(p.returncode)}: {'; '.join(why[:8])}")
    ids = []
    for text in p.stdout.splitlines():
        if not text.strip():
            break
        if "::" in text:
            ids.append(text)
    count = re.search(r"^(\d+)(?:/(\d+))? tests? collected", p.stdout, re.M)  # `3/10 tests collected` with -k
    if not count:
        raise CollectError("the collection printed no count")
    if int(count.group(1)) != len(ids):
        raise CollectError(f"the collection counted {count.group(1)} tests and listed {len(ids)}")
    if not args and count.group(2) and int(count.group(1)) < int(count.group(2)):
        raise CollectError(f"only {count.group(1)} of {count.group(2)} tests collected, the others deselected without an "
                           "argument here: look at PYTEST_ADDOPTS")
    twice = [i for i, n in collections.Counter(ids).items() if n > 1]
    if twice:
        raise CollectError(f"collected twice: {twice[0]}")
    return ids


def parts(ids, split_over=SPLIT_OVER):
    """Lists of ids, the largest first; every id is in exactly one."""
    files = {}
    for i in ids:
        files.setdefault(i.partition("::")[0], []).append(i)
    out = []
    for own in files.values():
        if len(own) <= split_over:
            out.append(own)
            continue
        groups = {}
        for i in own:
            names = i.partition("::")[2].partition("[")[0].split("::")  # a parameter may hold `::` too
            groups.setdefault(names[0] if len(names) > 1 else None, []).append(i)
        out += groups.values()
    return sorted(out, key=len, reverse=True)


def ending(code):
    if code >= 0:
        return f"exit {code}"
    try:
        return signal.Signals(-code).name
    except ValueError:
        return f"signal {-code}"


def report_fault(file, ids):
    """Why the junit file of a part does not show that pytest came to its end with every test; None when it does."""
    try:
        cases = {(c.get("classname"), c.get("name")) for c in ElementTree.parse(file).getroot().iter("testcase")}
    except (OSError, ElementTree.ParseError):
        return "left no readable junit file"
    return None if len(cases) == len(ids) else f"has {len(cases)} of its {len(ids)} tests in its junit file"


SIGNALS = signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT


class Signals:
    """SIGNALS while `run` works: the first raises (KeyboardInterrupt, or SystemExit with 128+n), so that the
    `finally` of `run` ends the children; one that comes during that `finally` waits for its end (`closing`)."""

    def __init__(self):
        self.closing, self.got = False, None

    def handle(self, number, frame):
        first, self.got = self.got is None, self.got or number
        if first and not self.closing:
            self.leave()

    def leave(self):
        raise KeyboardInterrupt if self.got == signal.SIGINT else SystemExit(128 + self.got)

    @contextlib.contextmanager
    def installed(self):
        if threading.current_thread() is not threading.main_thread():  # Python sets handlers in the main thread only
            yield self
            return
        old = {s: signal.getsignal(s) for s in SIGNALS}
        # an ignored signal stays ignored (nohup, a background shell); None is a handler Python cannot put back
        old = {s: h for s, h in old.items() if h not in (signal.SIG_IGN, None)}
        try:
            for s in old:
                signal.signal(s, self.handle)
            yield self
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        if self.got:  # it came during the cleanup of a run that was over
            self.leave()


class Runner:
    """The queue of parts, the children that run now, and the status of every id."""

    def __init__(self, todo, folder, python, cwd, env):
        self.queue = collections.deque(enumerate(todo, 1))
        self.folder, self.python, self.cwd = folder, python, cwd
        self.env = {**env, "PYTHONUNBUFFERED": "1"}
        self.lock = threading.Lock()  # over everything below
        self.wake = threading.Event()  # a test failed, or a thread has ended
        self.status, self.live, self.errors, self.bad_logs = {}, set(), [], []
        self.stopped = False

    def work(self):
        """One thread: parts from the queue until it is empty."""
        try:
            while True:
                with self.lock:
                    if self.stopped or not self.queue:
                        return
                    number, ids = self.queue.popleft()
                self.part(number, ids)
        except Exception as e:  # a full disk, a python that is not there: the run must fail, not lose a thread
            with self.lock:
                self.errors.append(f"{type(e).__name__}: {e}")
        finally:
            self.wake.set()

    def part(self, number, ids):
        base = self.folder / f"{number:04}"
        file, log = base.with_suffix(".txt"), base.with_suffix(".log")
        file.write_text("".join(f"{i}\n" for i in ids), encoding="utf-8", newline="\n")
        command = [self.python, "-m", "pytest", "--verbosity=1", "-rfE", "-p", "no:cacheprovider",
                   f"--junitxml={base}.xml", f"--basetemp={base}.tmp", f"@{file}"]
        known = set(ids)
        with open(log, "ab", buffering=0) as out:
            with self.lock:
                if self.stopped:
                    return
                # stderr goes straight to the log, so that it never cuts a status line in two
                child = subprocess.Popen(command, cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=out)
                self.live.add(child)
            with child.stdout:
                for raw in child.stdout:
                    out.write(raw)
                    self.read(raw.decode("utf-8", "replace").rstrip("\r\n"), known)
            code = child.wait()
        fault = report_fault(f"{base}.xml", ids)
        with self.lock:
            self.live.discard(child)
            states = [self.status.get(i) for i in ids]
            failed = any(s in BAD for s in states)
            if code not in (0, 1) or failed != (code == 1):
                self.errors.append(f"the part of {ids[0]} ended with {ending(code)}")
            elif fault:
                self.errors.append(f"the part of {ids[0]} {fault}")
            if code or failed or fault or None in states:
                self.bad_logs.append(str(log))

    def read(self, text, known):
        for m in STATUS.finditer(text):  # a parameter or a skip reason may hold such a word: the id decides
            i = text[:m.start()]
            if i in known:
                with self.lock:
                    if self.status.get(i) not in BAD:
                        self.status[i] = m.group(1)
                if m.group(1) in BAD:
                    self.wake.set()
                return

    def stop(self):
        """End every child that still runs. Does nothing after a run that came to its end."""
        with self.lock:
            self.stopped = True
            live = list(self.live)
        for child in live:
            child.send_signal(signal.SIGINT)  # pytest then runs the teardowns
        end = time.monotonic() + GRACE
        for child in live:
            try:
                child.wait(max(0, end - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def progress(status, total):
    states = collections.Counter(status.values())
    failed = [i for i, s in status.items() if s in BAD]
    text = (f"pytest {len(status)} of {total} done: {len(status) - len(failed) - states['SKIPPED']} passed, "
            f"{states['SKIPPED']} skipped, {len(failed)} failed")
    return text + (f": {named(failed, 3)}" if failed else "")


def named(ids, most):
    return ", ".join(ids[:most]) + (f" +{len(ids) - most} more" if len(ids) > most else "")


def merge(files, target):
    """One junit file with every testcase of `files`. A call and a teardown that both fail are two cases for pytest and one
    test here."""
    suite, count, last = ElementTree.Element("testsuite", name="pytest"), collections.Counter(), None
    for file in files:
        for case in ElementTree.parse(file).getroot().iter("testcase"):
            key = (str(file), case.get("classname"), case.get("name"))
            if last is not None and key == last[0]:
                last[1].extend(list(case))
            else:
                suite.append(case)
                last = key, case
    for case in suite:
        count.update({child.tag for child in case})
    suite.attrib.update(tests=str(len(suite)), failures=str(count["failure"]), errors=str(count["error"]),
                        skipped=str(count["skipped"]), time=f"{sum(float(c.get('time') or 0) for c in suite):.3f}")
    root = ElementTree.Element("testsuites")
    root.append(suite)
    target.parent.mkdir(parents=True, exist_ok=True)
    ElementTree.ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)


def run(args=(), ids=None, jobs=None, python=sys.executable, cwd=ROOT, say=now, env=None, split_over=SPLIT_OVER, every=30):
    """Run the tests that `args` choose, or exactly `ids` (then nothing is collected), and return a Result.

    `say` gets the text of each live line, without its `now: `; `every` is the most seconds between two of them."""
    jobs = default_jobs() if jobs is None else jobs
    if jobs < 1:
        raise ValueError("jobs must be 1 or more")
    with Signals().installed() as signals:
        return run_all(signals, args, ids, jobs, python, cwd, say, env, split_over, every)


def run_all(signals, args, ids, jobs, python, cwd, say, env, split_over, every):
    began, result = time.monotonic(), Result()
    env, junit = take_junit(os.environ if env is None else env)
    if junit is not None:
        junit = Path(cwd, os.path.expandvars(os.path.expanduser(junit)))
        junit.unlink(missing_ok=True)  # an old report must not pass for this run's
    try:
        result.collected = collect(python, cwd, args, env) if ids is None else list(dict.fromkeys(ids))
        if not result.collected:
            raise CollectError("no tests")
    except (CollectError, OSError) as e:
        result.error, result.seconds = str(e), time.monotonic() - began
        return result

    todo = parts(result.collected, split_over)
    result.parts, result.jobs = len(todo), min(jobs, len(todo))
    folder = Path(tempfile.mkdtemp(prefix="pytest_parts_"))
    runner = Runner(todo, folder, python, cwd, env)
    threads = [threading.Thread(target=runner.work, daemon=True) for _ in range(result.jobs)]
    total = len(result.collected)
    try:
        say(f"pytest started: {total} tests in {result.parts} parts, {result.jobs} at a time")
        for t in threads:
            t.start()
        said, failures = time.monotonic(), 0
        while any(t.is_alive() for t in threads):
            # the short wait also sees the end of a thread that set `wake` just before it ended
            runner.wake.wait(min(1, max(0, said + every - time.monotonic())))
            runner.wake.clear()
            with runner.lock:
                status = dict(runner.status)
            failed = sum(s in BAD for s in status.values())
            if failed > failures or time.monotonic() - said >= every:
                say(progress(status, total))
                said, failures = time.monotonic(), failed
                time.sleep(min(1, every))  # many failures at once are one line, not hundreds
        with runner.lock:
            status = dict(runner.status)
        result.failed = [i for i in result.collected if status.get(i) in BAD]
        result.skipped = [i for i in result.collected if status.get(i) == "SKIPPED"]
        result.missing = [i for i in result.collected if i not in status]
        result.passed = total - len(result.failed) - len(result.skipped) - len(result.missing)
        result.bad_logs = sorted(runner.bad_logs)
        if junit is not None:
            try:
                # a part that ended early wrote no file; its error is in the result already
                merge([f for f in sorted(folder.glob("*.xml")) if f.is_file()], junit)
            except (OSError, ElementTree.ParseError) as e:
                runner.errors.append(f"the junit file could not be written: {e}")
        result.error = named(runner.errors, 3) or None
        result.seconds = time.monotonic() - began
    finally:
        signals.closing = True
        runner.stop()
        if result.ok and result.passed + len(result.skipped) == total:
            shutil.rmtree(folder, ignore_errors=True)
        else:
            result.output = str(folder)
            if signals.got:
                say(f"pytest ended by {signal.Signals(signals.got).name}")
            say(f"pytest output kept in {folder}")
    return result


def line(result):
    """The run in one line, for `tests: ` here and `pytest: PASS|FAIL ` in the gate."""
    if not result.parts:
        return result.error or "no tests"
    minutes, seconds = divmod(round(result.seconds), 60)
    text = (f"{result.passed} passed, {len(result.skipped)} skipped, {len(result.failed)} failed of {len(result.collected)} "
            f"in {result.parts} parts, {result.jobs} at a time, {f'{minutes} min ' if minutes else ''}{seconds} s")
    if result.failed:
        text += f"; failed: {named(result.failed, 8)}"
    if result.missing:
        text += f"; {len(result.missing)} did not report: {result.missing[0]}"
    return text + (f"; {result.error}" if result.error else "")


def job_count(text):
    if not re.fullmatch(r"[0-9]+", text) or int(text) == 0:
        raise argparse.ArgumentTypeError("a whole number above 0")
    return int(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False,
                                 usage="pytest_parts.py [-h] [--jobs N] [ARG...]",
                                 epilog="ARGS go to pytest's collection and choose the tests: paths, ids, -k, -m")
    ap.add_argument("--jobs", type=job_count, metavar="N", help="pytest processes at a time (default here: %(default)s)",
                    default=default_jobs())
    a, args = ap.parse_known_args(argv)
    try:
        result = run(args, jobs=a.jobs)
    except KeyboardInterrupt:
        return 128 + signal.SIGINT
    for log in result.bad_logs:
        print(Path(log).read_text(encoding="utf-8", errors="replace"))
    print(f"tests: {line(result)}", flush=True)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
