"""What a `tools.lineup` run will cost: battle counts per site and a time estimate (OPT-28 step 1).

Why: a run's options decide how many battles it plays, and a default run takes hours; the counts follow from the
options alone, so they can be shown before it starts. Pure functions on numbers; this module never imports
`tools.lineup` or the engine of `gamelab.sim` (the caller measures the shape from the account and the stage maps).

Count rules, each READ IN CODE tools/lineup.py `main` (the phase 1 and phase 2 maps, `to_place`, the artifact map),
`search_squares` (screen, twin placements, starts) and `local_search` (the budget), and MEASURED against the finished
`lineup` runs in the history store (tests/test_run_cost.py, real-data test):

    team      stages x teams x phase1_seeds + stages x min(top, teams) x (seeds - phase1_seeds): phase 2 takes over what phase 1
              has played ("team 502" = 462 x 1 + 20 x 2). Runs before SIM-23 played and logged those battles again ("team 522").
    placed    per stage min(place, top, teams) teams (`ranked2[s][:place]`, `ranked2` has min(top, teams) rows).
    all       per placed team size! x seeds.
    swap      about 25 orders a team x seeds: `optimize.place` is a search, so the count is an estimate, not exact.
    screen    C(free, units) per placed team (`shape["screen"]`, one entry per placed team), one battle each on the
              first seed; plus at most 34 twin placements per team with twins (`shape["twin_teams"]`; 1750 - 1716 = 34
              measured for a team with a subordinate on a stage's 13 squares; a smaller field has fewer: 14 on a
              9-square one, so this is a bound, not a count). With `shape["screen_open"]` (OPT-29, pet stages: a team with no camp
              pet searches every square, known only after phase 2; the upper count also covers a team with a one-unit
              pet, OPT-31) the screen is a range: `battles` = sum(screen),
              `at_most` and `tasks` = sum(screen_open) + twins; without it, as before.
              Under `place_when` "needed" a placement that wins the first seed plays the others too (OPT-82): at_most x seeds.
    lower     (OPT-82) with squares under "needed", `opts["lower"]` (formations of lower stages per stage): at most
              (sum + 1 a stage that has some) x seeds, the 1 being the winner's team on the template's squares.
    confirm   (OPT-82) with squares under "needed": at most 10 (`search_key.HOLD_BATTLES`) for each placement of the sites `record`,
              `record-search`, `lower`, `screen`, `search` and `pet-search`, and no twice. That is every one a full win which does not hold; most
              lose a test seed and play none. So this site is in no total and in no time (`untimed`): with it `--fit` would compare bounds
              of battles that are hardly ever played. They are in no history store (`lineup._log`).
    search    at most (1 + place_top) starts per placed team, each scoring at most place_moves placements of `seeds`
              battles (`local_search` raises BudgetSpent at `budget` scores); the real number is lower (starts can
              coincide, a search stops when nothing improves), so only `at_most` is known and `battles` is None. Workers that
              would be idle play ahead (SIM-23, `search_rounds`): up to as many battles again, in no more time. The same for
              record-search and pet-search.
    pet-screen  (OPT-27) with squares, `pet_search` "squares" and a non-empty `shape["pet_screen"]` (per placed team
              perm(spare squares, pets) - 1), when `pet_top` > 0: at most the sum of `pet_screen`, one battle each on
              the first seed; `battles` None.
    pet-search  same conditions: at most len(pet_screen) x (1 + pet_top) x place_moves x seeds, `battles` None;
              tasks len(pet_screen) x (1 + pet_top) x seeds.
    record    (OPT-26) with squares, `seed_from` "records" and sum(`shape["records"]`) > 0 (candidates per stage): exactly
              sum(records) x seeds battles.
    record-search  same, when `seed_max` > 0: at most sum(min(seed_max, n)) x place_moves x seeds, `battles` None;
              tasks sum(min(seed_max, n)) x seeds.
    record-team  same, with `shape["record_teams"]` (distinct candidate teams per stage): at most sum(record_teams) x
              seeds, `battles` None.
    artifact  placed teams x artifacts x seeds; `at_most` and `tasks` add sum(record_teams) x artifacts x seeds.
    place_when "needed" (OPT-28): placement and artifact battles are 0, or the full N when the team turns out to need
              them: battles 0, at_most N (OPT-82: a stage ends at its first full win, so often far fewer). Absent or "always" plays them.

Each site is `{battles, at_most, tasks}`: `tasks` is how many pool tasks the site hands out at once (a site cannot use
more workers than that). `estimate` divides a site's battles x rate (worker-seconds a battle) by min(workers, tasks).
`REFERENCE_WS` = 1.1 worker-seconds a battle, MEASURED (0.89 to 1.51 over 7 default runs, mean 1.13). Measured rates
live in a JSON file the caller names (outside the repo), keyed by host: a new measurement averages with the old one.

OPT-28 step 4 adds what a run needs while it plays: `default_workers` (cores, capped by memory: MEASURED ~175 MB a
worker, one process with two runtimes peaked at 370 MB, so 256 MiB each out of half the physical memory), `Progress`
(one stderr line every 15 s, clocks injected for tests), sleep detection and `keep_awake`. MEASURED (macOS):
`time.monotonic()` does not advance during sleep, and
a wall clock that runs ahead of it between two ticks is the sleep. A held PreventUserIdleSystemSleep did not stop
clamshell sleep, so the hold covers idle sleep only and the plan says so.
"""
import contextlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from gamelab import luajit
from gamelab.paths import ensure_outside_repo
from gamelab.sim.search_key import HOLD_BATTLES

REFERENCE_WS = 1.1
SITES = ("team", "record", "record-search", "lower", "screen", "search", "pet-screen", "pet-search", "record-team", "all", "swap",
         "artifact", "confirm")
REFERENCE_RATES = {s: REFERENCE_WS for s in SITES}
TWIN_AT_MOST = 34
SWAP_ORDERS = 25
SWAP_NOTE = f"about {SWAP_ORDERS} orders a team, not exact"
SOURCE_REFERENCE = "reference"
SOURCE_MEASURED = "measured on this machine"


def _site(battles, at_most, tasks, **extra):
    return {"battles": battles, "at_most": at_most, "tasks": tasks, **extra}


def count(shape, opts):
    """Battles per site for a run of `shape` ({stages, teams, screen: [size per placed team], artifacts, twin_teams, pet_screen: [pet placements to screen per placed team,
    optional], stage_teams: [teams of each stage, optional: when a stage plays fewer than `teams`, OPT-70]})
    under `opts` (the result options of tools.lineup `RESULT_OPTIONS`; `place_when` may be absent = "always"; `further`: the most
    battles that a search with a budget goes on with, 0 when absent; `lower`: the formations of lower stages to try per stage,
    OPT-82)."""
    stages, teams = shape["stages"], shape["teams"]
    seeds, p1, top = opts["seeds"], opts["phase1_seeds"], opts["top"]
    place = opts.get("place", 0)
    per_stage = shape.get("stage_teams") or [teams] * stages
    placed = sum(min(place, top, n) for n in per_stage)
    n_team = sum(per_stage) * p1 + sum(min(top, n) for n in per_stage) * max(0, seeds - p1)
    out = {"team": _site(n_team, n_team + opts.get("further", 0), n_team)}
    if placed:
        kind = opts.get("place_search", "squares")
        needed = opts.get("place_when") == "needed"
        if kind == "all":
            n = placed * math.factorial(opts["size"]) * seeds
            out["all"] = _site(n, n, n)
        elif kind == "swap":
            n = placed * SWAP_ORDERS * seeds
            out["swap"] = _site(n, n, placed, note=SWAP_NOTE)
        else:
            recs = shape.get("records", ()) if opts.get("seed_from") == "records" else ()
            if sum(recs) > 0:
                out["record"] = _site(sum(recs) * seeds, sum(recs) * seeds, sum(recs) * seeds)
                seed_max = opts.get("seed_max", 0)
                if seed_max > 0:
                    starts = sum(min(seed_max, n) for n in recs)
                    out["record-search"] = _site(None, starts * opts["place_moves"] * seeds, starts * seeds)
            lower = [n for n in opts.get("lower", ()) if n] if needed else []
            if lower:
                n = (sum(lower) + len(lower)) * seeds  # and the winner's team on the template's squares
                out["lower"] = _site(None, n, n)
            scr = sum(shape["screen"])
            scr_open = sum(shape.get("screen_open") or shape["screen"])
            scr_max = scr_open + TWIN_AT_MOST * shape.get("twin_teams", 0)
            out["screen"] = _site(scr, scr_max * (seeds if needed else 1), scr_max, bound=bool(shape.get("screen_bound")))
            starts = placed * (1 + opts["place_top"])
            out["search"] = _site(None, starts * opts["place_moves"] * seeds, starts * seeds)  # a round plays starts x seeds tasks
            pets = shape.get("pet_screen")
            if opts.get("pet_search") == "squares" and pets:
                top_pet = opts.get("pet_top", 0)
                if top_pet > 0:
                    out["pet-screen"] = _site(None, sum(pets), sum(pets))
                n_start = len(pets) * (1 + top_pet)
                out["pet-search"] = _site(None, n_start * opts["place_moves"] * seeds, n_start * seeds)
        rec_teams = sum(shape.get("record_teams", ())) if "record" in out else 0
        if rec_teams:
            out["record-team"] = _site(None, rec_teams * seeds, rec_teams * seeds)
        n_art = placed * shape["artifacts"] * seeds
        n_rec_art = rec_teams * shape["artifacts"] * seeds
        out["artifact"] = _site(n_art, n_art + n_rec_art, n_art + n_rec_art)
        if needed and kind == "squares":
            n = sum(c["at_most"] for s, c in out.items() if s in ("record", "record-search", "screen", "search", "pet-search")) // seeds
            out["confirm"] = _site(0, (n + sum(lower)) * HOLD_BATTLES, out["screen"]["tasks"], untimed=True,
                                   note="only placements that win every seed play them; their time is not estimated")
        if needed:  # "0, or N": nothing is played unless a team needs it
            for s in out:
                if s != "team":
                    out[s].update(battles=0, at_most=out[s]["at_most"])
    return out


def estimate(counts, rates, workers):
    """Seconds per site and in total: {"sites": {site: (low, high)}, "total": (low, high)}. low uses `battles` (an
    unknown one counts 0), high `at_most`; a site's seconds = battles x rates[site] / min(workers, tasks), none when `untimed`."""
    sites, lo, hi = {}, 0.0, 0.0
    for s, c in counts.items():
        par = max(1, min(workers, c["tasks"]))
        a = (c["battles"] or 0) * rates[s] / par
        b = (c["at_most"] if c["at_most"] is not None else (c["battles"] or 0)) * rates[s] / par
        if c.get("untimed"):
            a = b = 0.0
        sites[s] = (a, b)
        lo, hi = lo + a, hi + b
    return {"sites": sites, "total": (lo, hi)}


def host_key():
    """Machine key of the rates file: arch, cores and physical memory (GiB, when sysconf gives it). Not the host name:
    on macOS `platform.node()` changes with the network. LuaJIT has a key of its own; one without an engine is the stock engine's (SIM-23)."""
    key = f"{platform.machine()}:{os.cpu_count() or 1}"
    try:
        gib = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30)
    except (AttributeError, ValueError, OSError):
        gib = 0
    return key + (f":{gib}GiB" if gib > 0 else "") + (":luajit" if luajit.selected() else "")


def _read(path):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def load_rates(path, host):
    """(rates, source): the measured rates of `host` from the JSON at `path`, any site it lacks at the reference;
    a missing or corrupt file, or only another host in it, gives the reference rates and source "reference"."""
    mine = _read(path).get(host)
    rates = dict(REFERENCE_RATES)
    if isinstance(mine, dict):
        good = {s: v for s, v in mine.items() if s in rates and isinstance(v, (int, float)) and v > 0}
        if good:
            rates.update(good)
            return rates, SOURCE_MEASURED
    return rates, SOURCE_REFERENCE


def save_rates(path, host, measured):
    """Merge `measured` ({site: worker-seconds a battle}) into the file: a site seen before averages with its old value,
    other hosts stay. Refuses a path inside the repository (`ensure_outside_repo`)."""
    p = ensure_outside_repo(path)
    doc = _read(p)
    mine = doc.get(host) if isinstance(doc.get(host), dict) else {}
    for s, v in measured.items():
        old = mine.get(s)
        mine[s] = (old + v) / 2 if isinstance(old, (int, float)) and old > 0 else v
    doc[host] = mine
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, sort_keys=True, indent=1)
        f.write("\n")


def _dur(sec):
    sec = int(round(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}h {m:02d}m" if h else (f"{m}m {s:02d}s" if m else f"{s}s")


def format_plan(counts, seconds, workers, source):
    """The plan as lines: one per site (battles, time), the total, the worker count and where the rates come from."""
    lines = []
    for s, c in counts.items():
        lo, hi = seconds["sites"][s]
        if c["battles"] == 0 and c["at_most"]:
            n = f"0, or {c['at_most']:,}"
        elif c["battles"] is None or c.get("bound"):  # a bound (the screen of mixed teams) is not an exact count
            n = f"at most {c['at_most']:,}"
        elif c["at_most"] != c["battles"]:
            n = f"{c['battles']:,} to {c['at_most']:,}"
        else:
            n = f"{c['battles']:,}"
        t = "no estimate" if c.get("untimed") else _dur(hi) if lo == hi else f"{_dur(lo)} to {_dur(hi)}"
        lines.append(f"{s}: {n} battles, {t}" + (f" ({c['note']})" if c.get("note") else ""))
    lo, hi = seconds["total"]
    lines.append(f"total: {_dur(lo)} to {_dur(hi)} on {workers} workers (rates: {source})")
    return lines


# ---- OPT-28 step 4: workers, progress, sleep ------------------------------------------------------------------------

WORKER_MEMORY = 256 * 1024 * 1024  # per worker, MEASURED ~175 MB (370 MB peak for a process with two runtimes)
SLEEP_GAP = 5.0  # wall seconds beyond monotonic between two ticks that count as a sleep
HOLD_TEXT = "idle sleep is held off while this runs; closing the lid still sleeps the Mac and pauses the run"


class WorkersError(ValueError):
    """GAMELAB_WORKERS is not a positive integer."""


def _workers(env, cpus, sysconf):
    raw = env.get("GAMELAB_WORKERS")
    if raw is not None:
        try:
            n = int(raw)
        except ValueError:
            n = 0
        if n < 1:
            raise WorkersError(f"GAMELAB_WORKERS={raw!r}: need a positive integer")
        return n, "GAMELAB_WORKERS"
    cores = cpus if cpus is not None else (os.cpu_count() or 1)
    mem = None
    try:
        mem = sysconf("SC_PAGE_SIZE") * sysconf("SC_PHYS_PAGES")
    except Exception:  # sysconf missing or the name unknown on this platform: no memory cap
        pass
    if not mem or mem <= 0:
        return cores, f"{cores} cores, no memory cap (physical memory unknown)"
    cap = max(1, int(mem // 2 // WORKER_MEMORY))
    if cap < cores:
        return cap, f"memory: half of {mem / 2**30:.0f} GiB at 256 MiB a worker, under {cores} cores"
    return cores, f"{cores} cores (memory allows {cap})"


def default_workers(env=os.environ, cpus=None, sysconf=getattr(os, "sysconf", None)):
    """GAMELAB_WORKERS if set (WorkersError when it is not a positive integer), else min(cores, half of the physical
    memory / 256 MiB). No `sysconf` (or it fails): no memory cap."""
    return _workers(env, cpus, sysconf)[0]


def workers_why(env=os.environ, cpus=None, sysconf=getattr(os, "sysconf", None)):
    """(workers, how they were chosen) for the plan line."""
    return _workers(env, cpus, sysconf)


def load_warning(cores, getloadavg=getattr(os, "getloadavg", None)):
    """A warning line when the 1-minute load average is over half the cores; None otherwise or without getloadavg."""
    try:
        load = getloadavg()[0]
    except Exception:
        return None
    if load > cores / 2:
        return f"warning: the machine is busy (load {load:.1f} on {cores} cores): times will run longer"
    return None


def mmss(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


class Progress:
    """Progress lines on stderr and the awake-time record of a run. `phase(name, total, later, tasks)` starts a phase
    (the previous one ends); `tick(n)` counts n finished battles (with `site`: battles of another site that are played beside the phase, and get
    their share of its time), writes at most one line every `interval` seconds
    (GAMELAB_PROGRESS_SECS, 0 = off) and looks for sleep: at every tick the wall clock is compared with the monotonic
    one, and wall time that ran more than SLEEP_GAP beyond monotonic since the last tick is one gap (its excess is
    added to `asleep`). Rates and times use the monotonic clock, which excludes sleep. `mono` and `wall` are injected
    in tests. Lines are plain on a stream that is not a terminal."""

    def __init__(self, interval=None, stream=None, mono=time.monotonic, wall=time.time, env=os.environ):
        if interval is None:
            try:
                interval = float(env.get("GAMELAB_PROGRESS_SECS", 15))
            except ValueError:
                interval = 15.0
        self.interval, self.mono, self.wall = interval, mono, wall
        self.stream = stream if stream is not None else sys.stderr
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.asleep, self.gaps, self.phases = 0.0, 0, {}
        self.name = None
        self._m, self._w, self._said, self._note, self._cr = mono(), wall(), mono(), False, False

    def _look(self):
        m, w = self.mono(), self.wall()
        extra = (w - self._w) - (m - self._m)
        if extra > SLEEP_GAP:
            self.asleep += extra
            self.gaps += 1
            self._note = True
        self._m, self._w = m, w
        return m

    def phase(self, name, total, later=0, tasks=None):
        self.end()
        m = self._look()
        self.name, self.total, self.later = name, total, later
        self.tasks = tasks if tasks is not None else total
        self.done, self.beside, self.start, self._said = 0, {}, m, m

    def end(self):
        if self.name is None:
            return
        m = self._look()
        played = {self.name: self.done, **self.beside}
        for name, n in played.items():
            if n:
                old = self.phases.setdefault(name, {"battles": 0, "seconds": 0.0, "tasks": self.tasks})
                old["battles"] += n
                old["seconds"] += (m - self.start) * n / sum(played.values())
        self.name = None
        if self._cr:
            self.stream.write("\n")
            self._cr = False

    def tick(self, n=1, site=None):
        m = self._look()
        if self.name is None:
            return
        if site:
            self.beside[site] = self.beside.get(site, 0) + n
            return
        self.done += n
        if self.interval <= 0 or m - self._said < self.interval:
            return
        self._said = m
        rate = self.done / max(m - self.start, 1e-9)
        left = max(self.total - self.done, 0) / rate
        line = (f"progress: {self.name} {self.done:,} of {self.total:,}, {rate:.1f} battles/s,"
                f" {_dur(left)} left in the phase, {_dur(left + self.later / rate)} in the run")
        if self._note:
            line += f"; the machine slept {mmss(self.asleep)}; times and rates exclude it"
            self._note = False
        if self.tty:
            self.stream.write("\r" + line + "\x1b[K")
            self._cr = True
        else:
            self.stream.write(line + "\n")
        self.stream.flush()

    def over(self, results):
        """Yield `results`, ticking for each (before the yield: a consumer that takes exactly n items never resumes
        the generator after the last one)."""
        for r in results:
            self.tick()
            yield r

    def cost(self):
        """What the run cost: battles and awake seconds per site, and the sleep seen."""
        self.end()
        return {"sites": {k: dict(v) for k, v in self.phases.items()}, "asleep_seconds": round(self.asleep, 1),
                "sleep_gaps": self.gaps}


def measured_rates(cost, workers):
    """{site: worker-seconds a battle} from `Progress.cost()`: awake seconds x min(workers, tasks) / battles."""
    out = {}
    for s, v in cost["sites"].items():
        if v["battles"] > 0 and v["seconds"] > 0:
            out[s] = v["seconds"] * max(1, min(workers, v["tasks"])) / v["battles"]
    return out


def cost_line(cost, seconds):
    """The `run cost:` line: battles and awake time per phase, the estimate made before, the sleep."""
    parts = [f"{s} {v['battles']:,} battles {_dur(v['seconds'])}" for s, v in cost["sites"].items()]
    lo, hi = seconds["total"]
    est = _dur(lo) if round(lo) == round(hi) else f"{_dur(lo)} to {_dur(hi)}"
    return (f"run cost: {', '.join(parts) or 'no battles'}; estimated {est}; asleep {mmss(cost['asleep_seconds'])}"
            f" in {cost['sleep_gaps']} gaps")


def maybe_save(cost, workers, path, host, completed):
    """Save the measured rates unless the run was interrupted (`completed` False) or slept (any gap): sleep makes a
    battle's awake time unreliable. Returns None when saved, else why not (a failed write is that reason too)."""
    if not completed:
        return "the run did not finish"
    if cost["sleep_gaps"]:
        return "the machine slept"
    rates = measured_rates(cost, workers)
    if not rates:
        return "no battles"
    try:
        save_rates(path, host, rates)
    except Exception as e:
        return f"could not write {path}: {type(e).__name__}: {e}"
    return None


_HELD = False  # a keep_awake is active in this process: a nested lineup.main (tools.stage_pngs) starts no second


def keep_awake_off(env=os.environ, platform_name=sys.platform, caffeinate="/usr/bin/caffeinate"):
    """Why the hold cannot start, or None when it can."""
    if env.get("GAMELAB_KEEP_AWAKE") == "0":
        return "GAMELAB_KEEP_AWAKE=0"
    if platform_name != "darwin":
        return "not macOS"
    if not os.path.exists(caffeinate):
        return "no /usr/bin/caffeinate"
    return None


def _sleep_line(why):
    if why is None:
        return f"sleep: {HOLD_TEXT}"
    return f"sleep: idle sleep is not held off ({why}); the Mac may sleep and pause the run"


@contextlib.contextmanager
def keep_awake(env=os.environ, platform_name=sys.platform, caffeinate="/usr/bin/caffeinate", popen=subprocess.Popen):
    """Hold idle sleep off: `caffeinate -i -w <our pid>` for the length of the block. Yields the sleep line of the
    plan: the hold is on, or why not. A failed spawn is ignored; a nested call yields without a second hold. A hold
    that does not end on SIGTERM (it inherited an ignored one) is killed."""
    global _HELD
    if _HELD:
        yield f"sleep: {HOLD_TEXT} (held by the outer run)"
        return
    why = keep_awake_off(env, platform_name, caffeinate)
    proc = None
    if why is None:
        try:
            proc = popen([caffeinate, "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        except Exception as e:
            why = f"caffeinate did not start: {type(e).__name__}"
    if proc is None:
        yield _sleep_line(why)
        return
    _HELD = True
    try:
        yield _sleep_line(None)
    finally:
        _HELD = False
        try:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        except Exception:
            pass


def sleep_line_for_plan(env=os.environ, platform_name=sys.platform, caffeinate="/usr/bin/caffeinate"):
    """The sleep line of a `--plan` (nothing is started): what a real run would do."""
    return _sleep_line(keep_awake_off(env, platform_name, caffeinate))


def total_battles(counts):
    """(low, high) battles of a `count` result: `battles` (None = 0) to `at_most`, without the sites that no time is estimated for."""
    counts = {s: c for s, c in counts.items() if not c.get("untimed")}
    lo = sum(c["battles"] or 0 for c in counts.values())
    hi = sum(c["at_most"] if c["at_most"] is not None else (c["battles"] or 0) for c in counts.values())
    return lo, hi


FIT_CANDIDATES = ("quick", "standard")  # `thorough` is explicit-only: it is today's defaults, its keys never match standard's


def choose(minutes, totals):
    """OPT-28 step 6: (effort, reason) for a time allowance. `totals` maps effort name -> (low_seconds, high_seconds).
    `standard` when its upper estimate fits within `minutes` (0 s when every stage is saved fits), else `quick`; when
    quick does not fit either, `quick` anyway with a reason saying so. `thorough` is never chosen; a name missing
    from `totals` is not a candidate."""
    allow = minutes * 60
    for name in reversed(FIT_CANDIDATES):
        if name in totals and totals[name][1] <= allow:
            return name, f"{name}: its upper estimate {_dur(totals[name][1])} fits within {_dur(allow)}"
    q = totals.get("quick")
    why = f" (its upper estimate is {_dur(q[1])})" if q else ""
    return "quick", f"quick: no effort fits within {_dur(allow)}; quick does not fit either{why}, running it anyway"
