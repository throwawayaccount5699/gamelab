"""Score the next teams of a climb ahead, in worker processes (ENV-12).

    python -m tools.score_pool check --acct NAME [--date YYYY-MM-DD] [--budget B] [--workers N] [--out DIR]
        [--climb dream-realm|dream-hunt|primal|charms ...]

Why: a climb (`tools.team_split.improve`) scores one team after another in one process, so it used one processor of the
machine it ran on. Its next candidates are known, though: until a move is accepted they are the rest of the pass, in a
fixed order. A `Pool` plays their battles in that order while the climb reads them one by one. A battle nobody comes to
read (a move before it was accepted) is waste, never a change: the budget, the cache, the order and every printed number
are the climb's own, so its result is the one of a climb without a pool, at any number of workers.

That rests on a battle giving the same outcome in a worker as in the scorer that has played others before it. MEASURED:
every battle of three real climbs (one per scorer) replayed in fresh processes, in reversed and in mixed order and as a
process's first battle, gave the same score and the same whole engine output. `check` repeats the comparison that
counts: each of the three climbs and the charm study (`tools.charms`) with 1 worker and with N, on the bytes of the result file and on the printed lines, and
prints the seconds of both. It plays battles in bulk, so it belongs on the PC (docs/second-machine.md), as the climbs and
the charm study do. `scripts/pc.py` has a row for it, for the Dream Realm climb, the Dream Hunt search and the charm study, and
its fetch writes the record that these need.

The unit is one battle, a key of plain values the scorer makes (`key(field, team, seed)`) and plays (`run_key`). The
pool holds no more battles than workers in the executor, and the rest in `todo`: `ProcessPoolExecutor` cannot take back
what it has queued, so an accepted move costs at most the battles then running. There are no threads of our own: the
climb waits in `take`, and that is where the next battles are handed out.

- A battle that raises in a worker (a stacked square) is played again in the climb's process, where it raises as ever.
- A worker that dies (memory, a crash in native code) breaks the whole executor, and the battles then running are lost.
  Each of them that the climb asks for is played once more, alone in a fresh process, because playing it here could end the
  climb the same way; everything else goes on in the climb's process. A battle lost a second time counts as a host failure
  (None): the one case where the result can differ from one worker's. It is in the result file (`lost_battles`) and in the
  printed lines, and the command ends with 1. Workers that cannot start at all lose nothing: the climb plays everything.
- Workers ignore Ctrl-C: the climb stops, and `close` waits for the battles then running (one per worker).
"""
import argparse
import datetime
import multiprocessing
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import run_cost  # noqa: E402

CHECK_BUDGET = 30    # of each climb of `check`; scripts/pc.py writes no record for less
MISS = object()      # `take`: the pool does not have this battle, play it here
_SCORER = None       # a worker's scorer


def _start(build, args):
    """A worker's initializer: no Ctrl-C, fd 1 to /dev/null (as `lineup._init_worker`), then its own scorer."""
    global _SCORER
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if not os.environ.get("GAMELAB_ENGINE_STDOUT"):
        fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(fd, 1)
        os.close(fd)
    _SCORER = build(*args)


def _ready():
    """Runs in a worker only when its scorer was built."""
    return True


def _run(key):
    """(True, result) of one battle, or (False, None) when it raised."""
    try:
        return True, _SCORER.run_key(key)
    except Exception:  # noqa: BLE001 - the climb's process plays it again and raises it there
        return False, None


class Pool:
    """Up to `workers` processes that play battles ahead. With 1 worker nothing is started and every call does nothing.
    `serve` gives it the function that builds a worker's scorer (an object with `run_key`) and its picklable arguments."""

    def __init__(self, workers, err=None):
        self.workers = workers
        self.err = err
        self.build = None
        self.executor = None
        self.on = workers > 1
        self.todo, self.running, self.done, self.used = {}, {}, {}, set()   # todo: keys in order
        self.lost, self.losses = set(), []   # lost with their worker once; keys of the battles lost twice

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _say(self, text):
        print(f"score ahead: {text}", file=self.err or sys.stderr)

    def serve(self, build, *args):
        self.build = (build, args)

    def ahead(self, keys):
        """Play `keys` next, in this order, instead of what was planned before and has not started."""
        if not self.on:
            return
        have = set(self.running.values()) | self.done.keys()
        self.todo = {k: None for k in keys if k not in have}
        self._fill()

    def _fill(self):
        try:
            while self.todo and len(self.running) < self.workers:
                if self.executor is None:
                    # spawn on every system: a fork would copy the climb's own engine into each worker
                    self.executor = ProcessPoolExecutor(self.workers, multiprocessing.get_context("spawn"), _start,
                                                        self.build)
                key = next(iter(self.todo))
                self.running[self.executor.submit(_run, key)] = key
                del self.todo[key]
        except (BrokenProcessPool, OSError):   # OSError: the system would not start one more process
            self._broke()

    def _broke(self):
        self._collect([f for f in self.running if f.done()])
        self.on = False
        self.todo.clear()
        if self.done or self._fresh(_ready):
            self.lost = set(self.running.values())
            self._say("a worker died: its battles are played again, the search goes on in one process")
        else:
            self._say("the workers did not start: the search runs in one process")
        self.running = {}

    def _fresh(self, fn, *args):
        """`fn(*args)` in one new process with its own scorer, or None when that process dies or does not start."""
        ex = ProcessPoolExecutor(1, multiprocessing.get_context("spawn"), _start, self.build)
        try:
            return ex.submit(fn, *args).result()
        except (BrokenProcessPool, OSError):
            return None
        finally:
            ex.shutdown(wait=True)

    def _collect(self, futures):
        """Move finished battles into `done`; True when the executor turned out to be broken."""
        broken = False
        for f in futures:
            if f.exception() is not None:
                broken = True
                continue
            self.done[self.running.pop(f)] = f.result()
        return broken

    def take(self, key):
        """The result of battle `key`, waiting for it when it was announced; `MISS` when it was not, or when it is lost.
        A battle still in `todo` is next in line (the climb reads in the order it announced), so waiting for it keeps
        the workers busy, where playing it here would leave them without new battles for as long."""
        while key in self.todo or key in self.running.values():
            finished = wait(self.running, return_when=FIRST_COMPLETED).done
            if self._collect(finished):
                self._broke()
            else:
                self._fill()
        if key in self.lost:
            self.lost.discard(key)
            again = self._fresh(_run, key)   # (True, None) is an answer: the host fails in this battle anywhere
            self.done[key] = again or (True, None)
            if again is None:
                self.losses.append(key)
                self._say("a battle was lost twice with its process: it counts as failed")
        if key in self.done:
            ok, got = self.done[key]
            if ok:
                self.used.add(key)
                return got
        return MISS

    def lost_doc(self):
        """The battles lost twice, for the result file."""
        return [{"field": field, "heroes": list(team[0]), "squares": list(team[1]), "artifact": team[2], "seed": seed}
                for *_, field, team, seed in self.losses]

    def end(self, code, out):
        """The command's exit code: `code`, or 1 with a printed line when a battle was lost twice."""
        if self.losses:
            out(f"battles lost with their worker, twice: {len(self.losses)}, counted as failed: the result may differ from "
                "a run with one worker")
        return code or int(bool(self.losses))

    def close(self):
        """Stop the workers and say on one stderr line what they played."""
        self.on = False
        self.todo.clear()
        ex, self.executor = self.executor, None
        if ex is None:
            return
        ex.shutdown(wait=True, cancel_futures=True)
        self._collect([f for f in self.running if f.done() and not f.cancelled()])
        self.running = {}
        self._say(f"{len(self.done)} battles played by {self.workers} workers, {len(self.done) - len(self.used)} of them "
                  "not used (not counted in the budget or the result)")


class PooledScorer:
    """What a climb's scorer needs for a `Pool`: `PARTS` names the picklable attributes a worker's copy is built from,
    `_start_engine` starts the engine from them, and `_battle(field, team, seed)` plays one battle and returns plain
    values, None for a host failure. The counters `battles` and `failures` are the caller's (`play`)."""
    PARTS = ()
    pool = None
    battles = failures = 0

    @classmethod
    def in_worker(cls, parts):
        self = cls.__new__(cls)
        self.__dict__.update(parts)
        self._start_engine()
        return self

    def key(self, field, team, seed):
        """Everything that decides a battle and is not one of `PARTS`."""
        return field, team, seed

    def run_key(self, key):
        return self._battle(*key)

    def _outcome(self, field, team, seed):
        """`_battle`'s result, from the pool when it played this battle."""
        got = MISS if self.pool is None else self.pool.take(self.key(field, team, seed))
        return self._battle(field, team, seed) if got is MISS else got


def attach(scorer, pool):
    """None when `pool` is off (one worker; the scorer is not touched). Else the scorer reads its battles from `pool`,
    and the function returned plays teams ahead: `ahead(pairs, seeds=None)`, `pairs` as `team_split.improve` gives them
    ((field from 0, team)), on the scorer's seeds or the given ones."""
    if not pool.on:
        return None
    scorer.pool = pool
    pool.serve(type(scorer).in_worker, {k: getattr(scorer, k) for k in scorer.PARTS})

    def ahead(pairs, seeds=None):
        pool.ahead([scorer.key(f + 1, t, sd) for f, t in pairs for sd in (scorer.seeds if seeds is None else seeds)])
    return ahead


def add_argument(ap, only=""):
    ap.add_argument("--workers", type=int, default=None, metavar="N",
                    help=f"{only}processes that play the next battles ahead; the result does not depend on it "
                         "(default: GAMELAB_WORKERS, else 1 on macOS and the processors, capped by memory, elsewhere)")


def workers_of(ap, n):
    """`--workers` as a number of 1 or more; a usage error otherwise. When not given: `run_cost.default_workers()`, but 1
    on macOS without GAMELAB_WORKERS, because a search belongs on the PC and must not take over a desk machine."""
    if n is None:
        if sys.platform == "darwin" and not os.environ.get("GAMELAB_WORKERS"):
            return 1
        try:
            return run_cost.default_workers()
        except run_cost.WorkersError as e:
            ap.error(str(e))
    if n < 1:
        ap.error("--workers must be 1 or more")
    return n


# ---- check ----

def climbs(captures, acct, date, budget):
    """{name: the command line of the climb after `python -m`}, without `--workers` and `--out`."""
    acc = [*captures, "--acct", acct, "--date", date]
    who = [*acc, "--budget", str(budget), "--validate", "2"]
    return {"dream-realm": ["tools.modes", "dream-realm", *who, "--search", "climb"],
            "dream-hunt": ["tools.modes", "dream-hunt", *who, "--converge"],   # with the climbs it is made of
            "primal": ["tools.primal", "climb", *who, "--start", "own"],   # `own` needs no history store
            "charms": ["tools.modes", "dream-realm", *acc, "--search", "charms", "--seeds", "1", "--fresh", "1"]}


def one_climb(argv, workers, folder, name, run=subprocess.run):
    """(exit code, result file's bytes or None, printed lines without the path of the result, its team library's bytes or
    None) of one climb; its output is kept beside the file."""
    out = folder / f"{name}-w{workers}.json"
    library = out.with_suffix(".teams.jsonl")
    for old in (out, library):
        old.unlink(missing_ok=True)
    got = run([sys.executable, "-m", *argv, "--workers", str(workers), "--out", str(out)], capture_output=True,
              text=True, encoding="utf-8", cwd=Path(__file__).resolve().parent.parent)
    (folder / f"{name}-w{workers}.log").write_text(got.stdout + "---- stderr\n" + got.stderr, encoding="utf-8",
                                                    newline="\n")
    lines = [x.replace(str(out), "FILE") for x in got.stdout.splitlines()]
    return (got.returncode, out.read_bytes() if out.is_file() else None, lines,
            library.read_bytes() if library.is_file() else None)


def check(args, run=subprocess.run, out=print):
    from gamelab.paths import ensure_outside_repo, work_dir
    folder = Path(ensure_outside_repo(args.out or tempfile.mkdtemp(prefix="score-pool-")))
    folder.mkdir(parents=True, exist_ok=True)
    captures = [str(p) for p in sorted((work_dir("captures") / "streams").glob("*")) if p.is_dir()]
    if not captures:
        out("no capture folders in the work folder: nothing to climb from")
        return 2
    equal, names = 0, climbs(captures, args.acct, args.date, args.budget)
    names = {k: v for k, v in names.items() if not args.climb or k in args.climb}
    for name, argv in names.items():
        t0 = time.monotonic()
        a = one_climb(argv, 1, folder, name, run)
        t1 = time.monotonic()
        b = one_climb(argv, args.workers, folder, name, run)
        out(f"{name}: {t1 - t0:.0f} s with 1 worker, {time.monotonic() - t1:.0f} s with {args.workers}")
        same = a == b and a[0] == 0 and a[1] is not None
        equal += same
        if not same:
            what = [w for w, x, y in zip(("exit code", "result file", "printed lines", "team library"), a, b) if x != y]
            out(f"{name}: " + (f"differs in {', '.join(what)}" if what else f"exit {a[0]}, no result to compare")
                + f" ({folder}/{name}-w*.log)")
    out(f"climbs equal at 1 and {args.workers} workers: {equal} of {len(names)}")
    return 0 if equal == len(names) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.score_pool", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    cp = sub.add_parser("check", help="run the climbs with 1 worker and with N and compare files and output")
    cp.add_argument("--acct", required=True, metavar="NAME", help="the account whose stored captures are used")
    cp.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="UTC date of the climbs (default: today)")
    cp.add_argument("--budget", type=int, default=CHECK_BUDGET, metavar="B",
                    help=f"budget of each climb (default {CHECK_BUDGET}; the charm study has none)")
    cp.add_argument("--workers", type=int, default=4, metavar="N", help="workers of the second run (default 4)")
    cp.add_argument("--out", default=None, metavar="DIR", help="folder for the results and logs (default: a new "
                                                               "temporary folder)")
    cp.add_argument("--climb", action="append", choices=("dream-realm", "dream-hunt", "primal", "charms"),
                    default=None, help="only this climb (repeatable; default: all four)")
    args = ap.parse_args(argv)
    if args.workers < 2:
        ap.error("--workers must be 2 or more: it is compared with 1")
    if args.date is None:
        args.date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    elif not re.fullmatch(r"\d{4}-\d\d-\d\d", args.date):
        ap.error("--date: YYYY-MM-DD")
    return check(args)


if __name__ == "__main__":
    sys.exit(main())
